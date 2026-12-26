"""Browser authorization for Spotify and YouTube using PKCE."""
import base64
import hashlib
import json
import re
import secrets
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from . import playlists

router = APIRouter(prefix="/api")
pending = {}
guard = threading.Lock()
youtube = playlists.root / "youtube.json"
google_token = "https://oauth2.googleapis.com/token"


def google_error_detail(error):
    try:
        payload = json.loads(error.read().decode("utf-8"))
    except (AttributeError, OSError, UnicodeDecodeError, json.JSONDecodeError):
        return f"Google returned HTTP {error.code}."
    if not isinstance(payload, dict):
        return f"Google returned HTTP {error.code}."
    detail = payload.get("error")
    if isinstance(detail, dict):
        reasons = [
            item["reason"] for item in detail.get("errors", [])
            if isinstance(item, dict) and item.get("reason")
        ]
        message = detail.get("message", "")
        parts = [", ".join(reasons), message]
        return ": ".join(part for part in parts if part)[:500] or f"Google returned HTTP {error.code}."
    if isinstance(detail, str):
        description = payload.get("error_description", "")
        return ": ".join(part for part in (detail, description) if part)[:500]
    return f"Google returned HTTP {error.code}."


@router.get("/accounts")
def accounts():
    return {"spotify": playlists.auth.is_file(), "youtube": youtube.is_file()}


@router.get("/youtube/channel")
def channel():
    if not youtube.is_file():
        raise HTTPException(401, "Sign in with YouTube first.")
    try:
        config = json.loads(youtube.read_text())
        data = urlencode(dict(config, grant_type="refresh_token")).encode()
        with urlopen(google_token, data, timeout=20) as response:
            access = json.load(response)["access_token"]
        request = Request("https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true",
                          headers={"Authorization": "Bearer " + access})
        with urlopen(request, timeout=20) as response:
            items = json.load(response).get("items", [])
        return {"title": items[0]["snippet"]["title"] if items else "No channel on this account"}
    except HTTPError as exc:
        detail = google_error_detail(exc)
        print(f"[youtube] verification failed: HTTP {exc.code}: {detail}", flush=True)
        raise HTTPException(502, f"YouTube verification failed: {detail}") from None
    except Exception as exc:
        print(f"[youtube] verification failed: {type(exc).__name__}: {exc}", flush=True)
        raise HTTPException(
            502, f"Cannot verify YouTube ({type(exc).__name__}). Check connection, API setup, or sign in again."
        ) from None



class Login(BaseModel):
    client_id: str = Field(max_length=256)
    client_secret: str = Field(default="", max_length=512, repr=False)
    redirect: str = Field(max_length=512)


@router.post("/youtube/login")
def youtube_login(body: Login):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+\.apps\.googleusercontent\.com", body.client_id) or not body.client_secret:
        raise HTTPException(400, "Choose the OAuth client JSON downloaded from Google.")
    return begin(body, "youtube")


@router.post("/spotify/login")
def login(body: Login):
    if not re.fullmatch(r"[0-9a-fA-F]{32}", body.client_id):
        raise HTTPException(400, "Enter your Spotify client ID.")
    return begin(body, "spotify")


def begin(body, provider):
    target = urlsplit(body.redirect)
    if (target.path != f"/api/{provider}/callback" or target.query or target.fragment
            or not target.hostname or target.username or target.password
            or target.scheme != "https"):
        raise HTTPException(400, "Use an HTTPS callback.")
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
                              provider=provider, secret=body.client_secret,
                              client=body.client_id, redirect=body.redirect, verifier=verifier)
    query = dict(response_type="code", client_id=body.client_id, state=state,
                 redirect_uri=body.redirect, code_challenge=challenge, code_challenge_method="S256")
    if provider == "youtube":
        url = "https://accounts.google.com/o/oauth2/v2/auth?"
        query.update(scope="https://www.googleapis.com/auth/youtube.readonly",
                     access_type="offline", prompt="consent")
    else:
        url = "https://accounts.spotify.com/authorize?"
        query.update(scope="playlist-read-private playlist-read-collaborative")
    return {"url": url + urlencode(query), "ticket": ticket}


@router.get("/accounts/status")
@router.get("/spotify/status")
def status(ticket: str):
    with guard:
        for grant in pending.values():
            if grant["ticket"] == ticket and grant["expires"] > time.monotonic():
                return {"status": grant["status"]}
    return {"status": "expired"}


@router.get("/youtube/callback", response_class=PlainTextResponse)
def youtube_callback(state: str, code: str = ""):
    return finish("youtube", state, code)


@router.get("/spotify/callback", response_class=PlainTextResponse)
def callback(state: str, code: str = ""):
    return finish("spotify", state, code)


def finish(provider, state, code):
    name = "YouTube" if provider == "youtube" else "Spotify"
    with guard:
        grant = pending.get(state)
        if (not grant or grant["provider"] != provider or grant["expires"] <= time.monotonic()
                or grant["status"] != "waiting"):
            raise HTTPException(400, "Invalid or expired sign-in.")
        grant["status"] = "connecting"
        secret = grant.pop("secret")
        verifier = grant.pop("verifier")
    try:
        if not code:
            raise ValueError("Declined")
        credentials = {"client_id": grant["client"]}
        endpoint = "https://accounts.spotify.com/api/token"
        if provider == "youtube":
            credentials["client_secret"] = secret
            endpoint = google_token
        data = urlencode(dict(credentials, code=code, grant_type="authorization_code",
                              redirect_uri=grant["redirect"], code_verifier=verifier)).encode()
        with urlopen(endpoint, data, timeout=20) as response:
            credentials["refresh_token"] = json.load(response)["refresh_token"]
        with playlists.auth_lock:
            playlists.write(youtube if provider == "youtube" else playlists.auth, credentials)
        if provider == "spotify":
            with playlists.lock:
                db = playlists.read()
                for item in db["lists"].values():
                    if item["sync"] and item.get("error"):
                        item["due"] = 0
                playlists.write(playlists.store, db)
            playlists.wake.set()
    except Exception:
        with guard:
            grant["status"] = "failed"
        return f"{name} connection failed or was cancelled. Return to Music DL and try again."
    with guard:
        grant["status"] = "connected"
    return f"{name} connected. Return to Music DL. You can close this tab."
