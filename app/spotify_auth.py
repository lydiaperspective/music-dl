"""Short-lived Spotify PKCE grants. Only refresh credentials go to disk."""
import base64
import hashlib
import json
import secrets
import threading
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from . import playlists

router = APIRouter(prefix="/api/spotify")
pending = {}
guard = threading.Lock()


class Login(BaseModel):
    client_id: str = Field(pattern=r"^[0-9a-fA-F]{32}$")
    redirect: str = Field(max_length=512)


@router.post("/login")
def login(body: Login):
    target = urlsplit(body.redirect)
    if (target.path != "/api/spotify/callback" or target.query or target.fragment
            or not target.hostname or target.username or target.password
            or not (target.scheme == "https" or
                    (target.scheme == "http" and target.hostname == "127.0.0.1"))):
        raise HTTPException(400, "Use HTTPS or a loopback callback.")
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    state = secrets.token_urlsafe()
    ticket = secrets.token_urlsafe()
    with guard:
        for key, grant in list(pending.items()):
            if grant["expires"] <= time.monotonic():
                del pending[key]
        if len(pending) >= 32:
            raise HTTPException(429, "Too many sign-in requests. Try again later.")
        pending[state] = dict(ticket=ticket, expires=time.monotonic()+600, status="waiting",
                              client=body.client_id, redirect=body.redirect, verifier=verifier)
    query = urlencode(dict(response_type="code", client_id=body.client_id, state=state,
                           redirect_uri=body.redirect, code_challenge=challenge,
                           code_challenge_method="S256",
                           scope="playlist-read-private playlist-read-collaborative"))
    return {"url": "https://accounts.spotify.com/authorize?" + query, "ticket": ticket}


@router.get("/status")
def status(ticket: str):
    with guard:
        for grant in pending.values():
            if grant["ticket"] == ticket and grant["expires"] > time.monotonic():
                return {"status": grant["status"]}
    return {"status": "expired"}


@router.get("/callback", response_class=PlainTextResponse)
def callback(state: str, code: str = ""):
    with guard:
        grant = pending.get(state)
        if not grant or grant["expires"] <= time.monotonic() or grant["status"] != "waiting":
            raise HTTPException(400, "Invalid or expired Spotify sign-in.")
        grant["status"] = "connecting"
    try:
        if not code:
            raise ValueError("Declined")
        data = urlencode(dict(client_id=grant["client"], code=code, grant_type="authorization_code",
                              redirect_uri=grant["redirect"], code_verifier=grant["verifier"])).encode()
        with urlopen("https://accounts.spotify.com/api/token", data, timeout=20) as response:
            refresh = json.load(response)["refresh_token"]
        with playlists.auth_lock:
            playlists.write(playlists.auth, dict(client_id=grant["client"], refresh_token=refresh))
        with playlists.lock:
            data = playlists.read()
            for item in data["lists"].values():
                if item["sync"] and item.get("error"):
                    item["due"] = 0
            playlists.write(playlists.store, data)
        playlists.wake.set()
    except Exception:
        with guard:
            grant["status"] = "failed"
        return "Spotify connection failed or was cancelled. Return to Music DL and try again."
    with guard:
        grant["status"] = "connected"
    return "Spotify connected. Return to Music DL. You can close this tab."
