"""Native settings and lifetime management for the local Music DL server."""
import json
import math
import os
from pathlib import Path
import socket
import sys
from tempfile import NamedTemporaryFile
from threading import Thread

import secrets
import subprocess
import time
from starlette.responses import PlainTextResponse
import uvicorn
from starlette.middleware.trustedhost import TrustedHostMiddleware

home = Path.home()
base = Path(os.getenv("XDG_CONFIG_HOME") or home / ".config") / "music-dl"
settings = base / "settings.json"
defaults = {
    "MUSIC_DIR": str(home / "Music"),
    "AUDIO_FORMAT": "m4a",
    "AUDIO_BITRATE": "192",
    "YTDLP_UPDATE_HOURS": "6",
    "CONFIG_DIR": str(base),
    "REMOTE_BROWSER_PROFILE": "",
}


def save(values):
    bitrate = int(values["AUDIO_BITRATE"])
    if bitrate and not 32 <= bitrate <= 512:
        raise ValueError("Use 0 or 32–512 kbps.")
    hours = float(values["YTDLP_UPDATE_HOURS"])
    if not math.isfinite(hours) or hours < 0:
        raise ValueError("Enter a nonnegative update interval.")
    if values["AUDIO_FORMAT"] not in ("mp3", "m4a", "opus"):
        raise ValueError("Choose an audio format.")
    for key in ("MUSIC_DIR", "CONFIG_DIR", "REMOTE_BROWSER_PROFILE"):
        if key == "REMOTE_BROWSER_PROFILE" and not values[key]:
            continue
        path = Path(values[key]).expanduser()
        if not path.is_absolute():
            raise ValueError(f"Choose an absolute path for {key}.")
        if key != "REMOTE_BROWSER_PROFILE":
            path.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=path):
                pass
        values[key] = str(path)
    base.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=base, delete=False) as out:
        json.dump(values, out, indent=2)
    os.replace(out.name, settings)


def launch(values, test):
    os.environ.update(values, REMOTE_BROWSER_START_URL="", REMOTE_BROWSER_URL="")
    from app import main

    secret = secrets.token_hex(32)
    local = TrustedHostMiddleware(main.app, allowed_hosts=["127.0.0.1"])

    async def protected(scope, receive, send):
        if scope["type"] == "http" and scope["path"] not in ("/api/spotify/callback", "/api/youtube/callback") and dict(scope["headers"]).get(b"x-music-session") != secret.encode():
            return await PlainTextResponse("Forbidden", 403)(scope, receive, send)
        await local(scope, receive, send)

    sock = socket.socket()
    from app.tls import prepare
    cert, key = prepare(base / "tls", "127.0.0.1,localhost")
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 18443))
    url = f"https://127.0.0.1:{sock.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(protected, log_level="warning",
                                           ssl_certfile=str(cert), ssl_keyfile=str(key)))
    worker = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    worker.start()
    while not server.started:
        if not worker.is_alive():
            raise RuntimeError("Local server failed to start.")
        time.sleep(.05)

    folder = Path(__file__).resolve().parent
    command = [folder / "electron/electron", folder / "window", "--disable-setuid-sandbox"]
    if test:
        command.append("--smoke-test")
    try:
        return subprocess.call(command, env=dict(os.environ, MUSIC_ORIGIN=url, MUSIC_CERT=str(cert),
                               MUSIC_SESSION=secret, MUSIC_VALUES=json.dumps(values),
                               MUSIC_PYTHON=sys.executable))
    finally:
        server.should_exit = True
        worker.join(3)


if __name__ == "__main__":
    os.umask(0o077)
    if "--save" in sys.argv:
        try:
            data = json.load(sys.stdin)
            save({key: data[key].strip() for key in defaults})
        except (ValueError, OSError, KeyError) as exc:
            sys.exit(str(exc))
        sys.exit(0)
    saved = json.loads(settings.read_text()) if settings.exists() else {}
    values = {key: saved.get(key, os.getenv(key, default)) for key, default in defaults.items()}
    try:
        save(values)
    except (ValueError, OSError):
        # Leave a disconnected disk's settings intact until the user edits them.
        values = defaults.copy()
        os.environ["MUSIC_RECOVERY"] = json.dumps(saved)
    result = launch(values, "--smoke-test" in sys.argv)
    if result == 42:
        os.environ.pop("MUSIC_RECOVERY", None)
        os.execv(sys.executable, [sys.executable, *sys.argv])
    sys.exit(result)
