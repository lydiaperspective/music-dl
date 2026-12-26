"""Authorize one Spotify account locally without storing a client secret."""
import argparse
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen
import webbrowser


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("client_id")
    parser.add_argument("config_folder", type=Path)
    args = parser.parse_args()
    redirect = "http://127.0.0.1:8888/callback"
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe()
    url = "https://accounts.spotify.com/authorize?" + urlencode(dict(
        response_type="code", client_id=args.client_id, redirect_uri=redirect,
        state=state, scope="playlist-read-private playlist-read-collaborative",
        code_challenge_method="S256", code_challenge=challenge))

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            parsed = urlsplit(self.path)
            params = parse_qs(parsed.query)
            if parsed.path != "/callback" or params.get("state") != [state] or not params.get("code"):
                self.send_error(400)
                return
            self.server.code = params["code"][0]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Return to Music DL setup in your terminal.")

    with HTTPServer(("127.0.0.1", 8888), Callback) as server:
        print("Open this URL on this computer if needed:", url)
        webbrowser.open(url)
        while not hasattr(server, "code"):
            server.handle_request()
    data = urlencode(dict(client_id=args.client_id, grant_type="authorization_code",
                          code=server.code, redirect_uri=redirect, code_verifier=verifier)).encode()
    with urlopen("https://accounts.spotify.com/api/token", data, timeout=20) as response:
        refresh = json.load(response)["refresh_token"]
    args.config_folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=args.config_folder, delete=False) as out:
        json.dump(dict(client_id=args.client_id, refresh_token=refresh), out)
    os.replace(out.name, args.config_folder / "spotify.json")
    print("Connected. Refresh Playlists in Music DL.")


if __name__ == "__main__":
    main()
