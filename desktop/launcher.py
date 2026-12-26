"""Native settings and lifetime management for the local Music DL server."""
import json
import math
import os
from pathlib import Path
import socket
import sys
from tempfile import NamedTemporaryFile
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser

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
    "REMOTE_BROWSER_URL": "",
    "REMOTE_BROWSER_START_URL": "",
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
    os.environ.update(values)
    from app import main
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    app = TrustedHostMiddleware(main.app, allowed_hosts=["127.0.0.1"])
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    worker = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    worker.start()

    def close():
        if any(j["status"] in ("running", "queued") for j in main.list_queue()):
            if not messagebox.askyesno("Quit Music DL?", "Stop active and queued downloads?"):
                return
        server.should_exit = True
        worker.join(2)
        root.destroy()

    for widget in root.winfo_children():
        widget.destroy()
    root.protocol("WM_DELETE_WINDOW", close)
    panel = ttk.Frame(root, padding=24)
    panel.pack()
    ttk.Label(panel, text="Music DL", font=("Sans", 18, "bold")).pack()
    ttk.Label(panel, text=url).pack(pady=10)
    ttk.Label(panel, text="Keep this window open during downloads.\nRelaunch to change settings.").pack()
    ttk.Button(panel, text="Open Music DL", command=lambda: webbrowser.open(url)).pack(pady=14)
    ttk.Button(panel, text="Quit", command=close).pack()

    def ready():
        if not worker.is_alive():
            raise RuntimeError("Local server failed to start.")
        if not server.started:
            root.after(100, ready)
        elif test:
            from urllib.request import urlopen
            with urlopen(url + "/api/config", timeout=5) as response:
                assert json.load(response)["format"] == values["AUDIO_FORMAT"]
            with urlopen(url, timeout=5) as response:
                assert response.status == 200
            close()
            print("Desktop smoke test passed")
        else:
            webbrowser.open(url)

    root.after(100, ready)


def show_settings(test):
    saved = json.loads(settings.read_text()) if settings.exists() else {}
    fields = {}
    tabs = ttk.Notebook(root)
    tabs.pack(padx=16, pady=16, fill="both", expand=True)
    basic, advanced = (ttk.Frame(tabs, padding=16) for _ in range(2))
    tabs.add(basic, text="Downloads")
    tabs.add(advanced, text="Advanced")

    def browse(var):
        folder = filedialog.askdirectory(initialdir=var.get() or str(home))
        if folder:
            var.set(folder)

    labels = ["Music folder", "Format", "Bitrate (kbps)", "Update every (hours)",
              "Config folder", "Firefox profile folder", "Browser URL", "Start URL"]
    for i, (key, default) in enumerate(defaults.items()):
        parent = basic if i < 4 else advanced
        row = i % 4
        var = fields[key] = tk.StringVar(value=saved.get(key, os.getenv(key, default)))
        ttk.Label(parent, text=labels[i]).grid(row=row, column=0, sticky="w", pady=8)
        if key == "AUDIO_FORMAT":
            widget = ttk.Combobox(parent, textvariable=var, values=("m4a", "mp3", "opus"), state="readonly")
        else:
            widget = ttk.Entry(parent, textvariable=var, width=38)
        widget.grid(row=row, column=1, padx=10, sticky="ew")
        if key.endswith(("_DIR", "_PROFILE")):
            ttk.Button(parent, text="Browse…", command=lambda v=var: browse(v)).grid(row=row, column=2)
    ttk.Label(basic, text="Bitrate 0 uses the encoder default. Opus ignores bitrate.\nUpdate interval 0 checks yt-dlp only at startup.").grid(row=4, columnspan=3, sticky="w", pady=12)
    ttk.Label(advanced, text="Choose a trusted private config folder for cookies and updates.\nLeave the last three fields blank unless using a separate browser.").grid(row=4, columnspan=3, sticky="w", pady=12)

    def start():
        values = {k: v.get().strip() for k, v in fields.items()}
        try:
            save(values)
        except (ValueError, OSError) as exc:
            if test:
                raise
            messagebox.showerror("Check settings", str(exc))
            return
        launch(values, test)

    ttk.Button(root, text="Save and open Music DL", command=start).pack(pady=(0, 16))
    if test:
        root.after(100, start)


if __name__ == "__main__":
    os.umask(0o077)
    root = tk.Tk()
    root.title("Music DL")
    test = "--smoke-test" in sys.argv

    def failure(kind, error, trace):
        if test:
            raise SystemExit(str(error))
        messagebox.showerror("Music DL", str(error))
        root.destroy()

    root.report_callback_exception = failure
    show_settings(test)
    root.mainloop()
