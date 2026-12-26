"""Single-process playlist storage and Spotify metadata polling."""
import json
import os
import re
import threading
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import matching

router = APIRouter(prefix="/api/playlists")
root = Path(os.getenv("CONFIG_DIR", "/config"))
store = root / "playlists.json"
auth = root / "spotify.json"
lock = threading.Lock()
wake = threading.Event()
interval = 5 * 3600
auth_lock = threading.Lock()
on_synced = None  # set by the app: downloads whatever a checked playlist is missing


def write(path, data):
    with NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
        json.dump(data, f)
    os.replace(f.name, path)


def read():
    return json.loads(store.read_text()) if store.exists() else {"lists": {}}


def get(key):
    with lock:
        return read()["lists"].get(key)


def known_files():
    """Spotify song -> library file, for songs whose local tags are spelled differently."""
    path = store.with_name("track-files.json")
    return json.loads(path.read_text()) if path.exists() else {}


def remember(song, rel):
    with lock:
        write(store.with_name("track-files.json"), {**known_files(), song: rel})


def link(key, files):
    """Point playlist entries at library files. files maps matching.key() to a relative path."""
    if not files:
        return
    with lock:
        state = read()
        item = state["lists"].get(key)
        if not item:
            return
        changed = False
        for t in item["tracks"]:
            rel = files.get(matching.key(t["artist"], t["title"]))
            if rel and t.get("path") != rel:
                t["path"], changed = rel, True
        if changed:
            item["revision"] += 1
            write(store, state)


def repoint(old, new):
    """Follow a file that moved into its album folder."""
    with lock:
        state = read()
        for item in state["lists"].values():
            hits = [t for t in item["tracks"] if t.get("path") == old]
            for t in hits:
                t["path"] = new
            if hits:
                item["revision"] += 1
        write(store, state)
        files = known_files()
        write(store.with_name("track-files.json"), {k: new if v == old else v for k, v in files.items()})


class Track(BaseModel):
    title: str
    artist: str
    path: str = ""
    album: str = ""
    duration: float = 0


class Playlist(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=3000)
    cover: str = Field(default="", max_length=1500000)
    tracks: list[Track]
    spotify: str = Field(default="", pattern=r"^([a-zA-Z0-9]{22})?$")
    sync: bool = False
    hours: float = Field(default=5, ge=0.25, le=8760, allow_inf_nan=False)
    revision: int = 0


@router.get("")
def index():
    with lock:
        return {**read(), "connected": auth.exists()}


@router.put("/{key}")
def save(key: str, body: Playlist):
    if not re.fullmatch("[a-zA-Z0-9-]{1,64}", key):
        raise HTTPException(400, "Invalid ID")
    if body.cover and not re.fullmatch(r"data:image/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+", body.cover):
        raise HTTPException(400, "Invalid cover")
    if body.sync and not (body.spotify and auth.exists()):
        raise HTTPException(400, "Connect Spotify and enter a playlist link first.")
    with lock:
        state = read()
        old = state["lists"].get(key, {})
        if old.get("revision", 0) != body.revision:
            raise HTTPException(409, "Playlist changed. Refresh before editing.")
        item = body.model_dump()
        if body.sync and old.get("sync") and old["spotify"] == body.spotify:
            item.update({k: old[k] for k in ("tracks", "checked", "snapshot", "error", "due") if k in old})
            if old.get("hours", 5) != body.hours:
                item["due"] = old.get("checked", 0) + body.hours * 3600
        item["revision"] += 1
        state["lists"][key] = item
        write(store, state)
    wake.set()
    return item


@router.delete("/{key}")
def delete(key: str, revision: int):
    with lock:
        state = read()
        if state["lists"].get(key, {}).get("revision") != revision:
            raise HTTPException(409, "Refresh before deleting.")
        del state["lists"][key]
        write(store, state)
    return True


def token():
    with auth_lock:
        return refresh_token()


def refresh_token():
    config = json.loads(auth.read_text())
    data = urlencode(dict(config, grant_type="refresh_token")).encode()
    with urlopen("https://accounts.spotify.com/api/token", data, timeout=20) as response:
        result = json.load(response)
    if result.get("refresh_token"):
        config["refresh_token"] = result["refresh_token"]
        write(auth, config)
    return result["access_token"]


def fetch(item):
    base = "https://api.spotify.com/v1/playlists/" + item["spotify"]
    headers = {"Authorization": "Bearer " + token()}

    def get(suffix):
        with urlopen(Request(base + suffix, headers=headers), timeout=20) as response:
            return json.load(response)

    snapshot = get("?fields=snapshot_id")["snapshot_id"]
    if snapshot == item.get("snapshot"):
        return {}
    tracks = []
    offset = 0
    while True:
        page = get(f"/items?limit=50&offset={offset}")
        for entry in page["items"]:
            song = entry.get("item") or entry.get("track")
            if song and song.get("type") == "track":
                tracks.append(dict(title=song["name"], artist=song["artists"][0]["name"], path="",
                                   album=(song.get("album") or {}).get("name", ""),
                                   duration=(song.get("duration_ms") or 0) / 1000))
        offset += len(page["items"])
        if offset == page["total"]:
            break
        if not page["items"] or offset > page["total"]:
            raise ValueError("Incomplete playlist")
    if get("?fields=snapshot_id")["snapshot_id"] != snapshot:
        raise ValueError("Playlist changed while reading")
    return dict(snapshot=snapshot, tracks=tracks)


sync_lock = threading.Lock()


@router.post("/{key}/sync")
def sync_now(key: str, revision: int):
    if not sync_lock.acquire(blocking=False):
        raise HTTPException(409, "A Spotify check is already running. Try again shortly.")
    try:
        with lock:
            state = read()
            item = state["lists"].get(key)
            if not item or item["revision"] != revision:
                raise HTTPException(409, "Playlist changed. Refresh before syncing.")
            if not item["spotify"] or not auth.is_file():
                raise HTTPException(400, "Connect Spotify and save a playlist URL first.")
            remaining = state.get("blocked", 0) - time.time()
            if remaining > 0:
                raise HTTPException(429, f"Spotify paused requests. Retry in {int(remaining)+1} seconds.")
        result = synchronize(key, item)
        if result is None:
            raise HTTPException(409, "Playlist edited during sync. Refresh and try again.")
        return result
    finally:
        sync_lock.release()


def poll():
    with sync_lock:
        return poll_next()


def poll_next():
    with lock:
        state = read()
        now = time.time()
        if state.get("blocked", 0) > now:
            return False
        for key, item in state["lists"].items():
            if item["sync"] and item.get("due", 0) <= now:
                break
        else:
            return False
    synchronize(key, item)
    return True


def synchronize(key, item):
    blocked = 0
    try:
        change = fetch(item)
        change.update(error="", checked=time.time())
    except HTTPError as exc:
        if exc.code == 429:
            delay = exc.headers.get("Retry-After", "")
            blocked = time.time() + max(300, int(delay) if delay.isdigit() else interval)
            change = dict(error="Spotify rate limit reached. Sync paused until the cooldown ends.")
        else:
            change = dict(error=f"Spotify HTTP {exc.code}. Check account and playlist access.")
    except Exception:
        change = dict(error="Could not read Spotify playlist. Check connection and authorization.")
    with lock:
        state = read()
        current = state["lists"].get(key)
        applied = current == item
        if applied:
            current.update(change, due=max(time.time() + item.get("hours", 5) * 3600, blocked), revision=item["revision"] + 1)
        if blocked:
            state["blocked"] = blocked
        write(store, state)
    if applied and not change.get("error") and on_synced:
        try:
            on_synced(key)
            current = get(key)
        except Exception:
            import logging
            logging.exception("Could not queue playlist downloads")
    return current if applied else None


def run():
    while True:
        wake.clear()
        try:
            active = poll()
        except Exception:
            import logging
            logging.exception("Playlist scheduler failed")
            active = False
        wake.wait(3 if active else 60)


@router.get("/progress/{key}")
def progress(key: str, revision: int = -1):
    with lock:
        state = read()
        item = state["lists"].get(key)
        if not item:
            raise HTTPException(404, "Playlist removed")
        if revision == item["revision"]:
            return {"revision": revision, "blocked": state.get("blocked", 0)}
        return item
