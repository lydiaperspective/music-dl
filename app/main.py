"""Album downloader: search YouTube Music, queue albums, download with yt-dlp, tag with mutagen."""
import base64
import importlib
import os
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from mutagen import File as MutagenFile
from fastapi.staticfiles import StaticFiles
from mutagen.flac import Picture
from mutagen.id3 import APIC, ID3, TALB, TDRC, TIT2, TPE1, TPE2, TRCK, ID3NoHeaderError
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus
from pydantic import BaseModel
from ytmusicapi import YTMusic

from . import matching, playlists, spotify_auth

MUSIC_DIR = Path(os.environ.get("MUSIC_DIR", "/music"))
CONFIG_DIR = Path(os.environ.get("CONFIG_DIR", "/config"))
AUDIO_FORMAT = os.environ.get("AUDIO_FORMAT", "opus").lower()
if AUDIO_FORMAT not in ("opus", "mp3", "m4a"):
    raise SystemExit(f"AUDIO_FORMAT must be opus, mp3 or m4a (got {AUDIO_FORMAT})")
# Target bitrate in kbps for mp3/m4a (0 = default: mp3 best VBR, m4a 192). Opus is copied from YouTube as-is.
AUDIO_BITRATE = int(os.environ.get("AUDIO_BITRATE", "0") or 0)
if AUDIO_BITRATE and not 32 <= AUDIO_BITRATE <= 512:
    raise SystemExit(f"AUDIO_BITRATE must be between 32 and 512 kbps (got {AUDIO_BITRATE})")
if AUDIO_BITRATE and AUDIO_FORMAT == "opus":
    print("[config] AUDIO_BITRATE is ignored for opus (the stream is copied untouched); use mp3 or m4a", flush=True)
COOKIES = CONFIG_DIR / "cookies.txt"
INCOMING = MUSIC_DIR / ".incoming"
EXPORTS = "Playlists"  # exported copies live here and are not part of the library
EXPORT_MARK = ".music-dl-export"  # holds the playlist ID, so only our own folders are ever replaced

CONFIG_DIR.mkdir(parents=True, exist_ok=True)
MUSIC_DIR.mkdir(parents=True, exist_ok=True)

# yt-dlp lives in /config/ytdlp-lib once self-updated; it shadows the copy baked into the image.
YTDLP_LIB = CONFIG_DIR / "ytdlp-lib"
YTDLP_UPDATE_HOURS = float(os.environ.get("YTDLP_UPDATE_HOURS", "6"))  # 0 disables the schedule
if YTDLP_LIB.exists():
    sys.path.insert(0, str(YTDLP_LIB))
import yt_dlp  # noqa: E402

app = FastAPI(title="Album Downloader")
ytm = YTMusic()


# ---------------------------------------------------------------- helpers
def sanitize(s, fallback="Unknown"):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", s or "").strip().strip(".").strip()
    return s[:150] or fallback


def best_thumb(thumbs, size=600):
    if not thumbs:
        return None
    url = thumbs[-1]["url"]
    return re.sub(r"=w\d+-h\d+", f"=w{size}-h{size}", url)


def names(artists):
    return [a["name"] for a in (artists or []) if a.get("name")]


def normalize_album(a, browse_id):
    artists = names(a.get("artists"))
    tracks = []
    for i, t in enumerate(a.get("tracks") or [], 1):
        tracks.append(
            {
                "n": t.get("trackNumber") or i,
                "title": t.get("title") or f"Track {i}",
                "videoId": t.get("videoId"),
                "duration": t.get("duration"),
                "artists": names(t.get("artists")),
                "available": bool(t.get("videoId")) and t.get("isAvailable", True),
            }
        )
    return {
        "browseId": browse_id,
        "title": a.get("title") or "Unknown Album",
        "artist": artists[0] if artists else "Unknown Artist",
        "artists": artists,
        "year": a.get("year"),
        "type": a.get("type"),
        "cover": best_thumb(a.get("thumbnails"), 1200),
        "preview": best_thumb(a.get("thumbnails"), 600),
        "tracks": tracks,
    }


SONG = "MUSIC_VIDEO_TYPE_ATV"  # the audio release; other types are videos


def is_video(t):
    return (t.get("videoType") or SONG) != SONG


def as_song(track, song):
    track.update({k: song[k] for k in ("videoId", "videoType", "duration", "duration_seconds") if song.get(k)})
    track["isAvailable"] = True


def prefer_songs(album):
    """Album pages often list the music video for a track. Swap in the song version where one exists."""
    tracks = album.get("tracks") or []
    if not any(map(is_video, tracks)):
        return album

    # 1. The album's audio playlist lists the same recordings as songs.
    rows = []
    if album.get("audioPlaylistId"):
        try:
            rows = ytm.get_playlist(album["audioPlaylistId"], limit=None).get("tracks") or []
        except Exception as e:
            print(f"[songs] audio playlist unavailable: {friendly_error(e)}", flush=True)
    songs = [r for r in rows if r.get("videoId") and r.get("videoType") == SONG and r.get("isAvailable", True)]
    for i, t in enumerate(tracks):
        if not is_video(t):
            continue
        title = matching.norm(t.get("title"))
        same = [r for r in songs if matching.norm(r.get("title")) == title]
        if i < len(rows) and rows[i] in same:  # same position wins when a title repeats
            as_song(t, rows[i])
        elif len(same) == 1:
            as_song(t, same[0])

    # 2. Otherwise look for the song release by name, on this album only.
    for t in filter(is_video, tracks):
        artists = names(t.get("artists")) or names(album.get("artists"))
        try:
            found = ytm.search(f"{' '.join(artists[:1])} {t.get('title')}", filter="songs", limit=10)
        except Exception:
            continue
        wanted = matching.artist_names(*artists)
        for r in found:
            if (r.get("videoId") and r.get("videoType") == SONG
                    and matching.norm(r.get("title")) == matching.norm(t.get("title"))
                    and matching.norm((r.get("album") or {}).get("name")) == matching.norm(album.get("title"))
                    and wanted & matching.artist_names(*names(r.get("artists")))):
                as_song(t, r)
                break
    return album


def load_album(browse_id):
    return normalize_album(prefer_songs(ytm.get_album(browse_id)), browse_id)


def fetch_bytes(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def image_mime(data):
    return "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"


# ---------------------------------------------------------------- tagging
def tag_file(path: Path, m: dict, cover: bytes | None):
    fmt = path.suffix.lower().lstrip(".")
    mime = image_mime(cover) if cover else None
    if fmt == "mp3":
        try:
            tags = ID3(path)
        except ID3NoHeaderError:
            tags = ID3()
        tags.add(TIT2(encoding=3, text=m["title"]))
        tags.add(TPE1(encoding=3, text=m["artist"]))
        tags.add(TPE2(encoding=3, text=m["album_artist"]))
        tags.add(TALB(encoding=3, text=m["album"]))
        tags.add(TRCK(encoding=3, text=f"{m['n']}/{m['total']}"))
        if m.get("year"):
            tags.add(TDRC(encoding=3, text=str(m["year"])))
        if cover:
            tags.delall("APIC")
            tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=cover))
        tags.save(path, v2_version=3)
    elif fmt == "m4a":
        audio = MP4(path)
        audio["\xa9nam"] = [m["title"]]
        audio["\xa9ART"] = [m["artist"]]
        audio["aART"] = [m["album_artist"]]
        audio["\xa9alb"] = [m["album"]]
        audio["trkn"] = [(m["n"], m["total"])]
        if m.get("year"):
            audio["\xa9day"] = [str(m["year"])]
        if cover:
            fmt_c = MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
            audio["covr"] = [MP4Cover(cover, imageformat=fmt_c)]
        audio.save()
    elif fmt == "opus":
        audio = OggOpus(path)
        audio["title"] = [m["title"]]
        audio["artist"] = [m["artist"]]
        audio["albumartist"] = [m["album_artist"]]
        audio["album"] = [m["album"]]
        audio["tracknumber"] = [str(m["n"])]
        audio["tracktotal"] = [str(m["total"])]
        if m.get("year"):
            audio["date"] = [str(m["year"])]
        if cover:
            pic = Picture()
            pic.type = 3
            pic.mime = mime
            pic.desc = "Cover"
            pic.data = cover
            audio["metadata_block_picture"] = [base64.b64encode(pic.write()).decode()]
        audio.save()
    else:
        raise ValueError(f"unsupported format {fmt}")


# ---------------------------------------------------------------- downloading
def download_track(video_id: str, tmpdir: Path, cookie_file: Path | None) -> Path:
    pp = {"key": "FFmpegExtractAudio", "preferredcodec": AUDIO_FORMAT}
    if AUDIO_FORMAT == "mp3":
        pp["preferredquality"] = str(AUDIO_BITRATE) if AUDIO_BITRATE else "0"  # 0 = best VBR
    elif AUDIO_FORMAT == "m4a":
        pp["preferredquality"] = str(AUDIO_BITRATE or 192)
    opts = {
        "format": "bestaudio/best",
        "outtmpl": str(tmpdir / "%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "postprocessors": [pp],
    }
    if cookie_file:
        opts["cookiefile"] = str(cookie_file)
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([f"https://music.youtube.com/watch?v={video_id}"])
    out = tmpdir / f"{video_id}.{AUDIO_FORMAT}"
    if not out.exists():
        raise RuntimeError("yt-dlp produced no output file")
    return out


def friendly_error(e: Exception) -> str:
    msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).strip()
    low = msg.lower()
    if "confirm your age" in low or "age-restricted" in low or "age restricted" in low:
        return "age-restricted: upload a cookies.txt from a signed-in account"
    if "sign in to confirm" in low:
        return "YouTube wants a sign-in: upload a cookies.txt"
    return msg.splitlines()[-1][:300] if msg else e.__class__.__name__


# ---------------------------------------------------------------- queue
jobs: dict[str, dict] = {}
job_order: list[str] = []
lock = threading.Lock()
work_q: "queue.Queue[str]" = queue.Queue()


def album_folder(album):
    return MUSIC_DIR / sanitize(album["artist"], "Unknown Artist") / sanitize(album["title"], "Unknown Album")


def track_stem(t):
    return f"{t['n']:02d} - {sanitize(t['title'], 'Track')}"


def existing_file(folder: Path, stem: str):
    """The track in this folder in any audio format, so changing AUDIO_FORMAT never duplicates it."""
    return next((folder / (stem + ext) for ext in AUDIO_TYPES if (folder / (stem + ext)).is_file()), None)


def album_cover(album, job):
    """Fetch the album art and save it beside the tracks. Failing is not fatal."""
    if not album.get("cover"):
        return None
    try:
        cover = fetch_bytes(album["cover"])
        ext = "png" if image_mime(cover) == "image/png" else "jpg"
        target = album_folder(album) / f"cover.{ext}"
        if not target.exists():
            target.write_bytes(cover)
        return cover
    except Exception as e:
        job["errors"].append(f"cover art: {friendly_error(e)}")
        return None


def track_meta(album, t):
    return {
        "title": t["title"],
        "artist": ", ".join(t["artists"]) or album["artist"],
        "album_artist": album["artist"],
        "album": album["title"],
        "n": t["n"],
        "total": len(album["tracks"]),
        "year": album.get("year"),
    }


def save_track(album, t, tmp, cookie_copy, cover) -> Path:
    """Download one album track into its album folder. Shared by album and playlist jobs."""
    final = album_folder(album) / f"{track_stem(t)}.{AUDIO_FORMAT}"
    src = download_track(t["videoId"], tmp, cookie_copy)
    tag_file(src, track_meta(album, t), cover)
    shutil.move(str(src), final)
    return final


# ---- one library index, so a song is only ever stored once
def relative(path: Path) -> str:
    return path.relative_to(MUSIC_DIR).as_posix()


def library_index() -> dict:
    index = {}
    for t in local_tracks():
        path = MUSIC_DIR / t["path"]
        for artist in matching.artist_names(t["artist"], path.parent.parent.name):
            index.setdefault(matching.key(artist, t["title"]), t["path"])
    return index


def find_song(index, artists, title):
    """Path of a library file matching any of the artists, checking the remembered downloads first."""
    known = playlists.known_files()
    keys = [matching.key(a, title) for a in artists if a]
    for source in (known, index):
        for k in keys:
            if k in source and (MUSIC_DIR / source[k]).is_file():
                return source[k]
    return None


def adopt_single(album, t, index, cover):
    """If this album track is only saved as a single or import, move it into the album."""
    rel = find_song(index, t["artists"] + [album["artist"]], t["title"])
    if not rel or len(album["tracks"]) < 2:
        return False
    old = MUSIC_DIR / rel
    if old.parent == album_folder(album) or old.suffix not in (".opus", ".mp3", ".m4a"):
        return False
    tags = MutagenFile(old, easy=True)
    info = (tags.tags or {}) if tags else {}
    total = (info.get("tracktotal") or [""])[0] or (info.get("tracknumber") or [""])[0].partition("/")[2]
    single = old.parent.name == "Playlist imports" or total == "1"
    if not single:
        return False  # it belongs to another multi-track release; leave that one intact
    new = album_folder(album) / (track_stem(t) + old.suffix)
    tag_file(old, track_meta(album, t), cover)
    shutil.move(str(old), new)
    playlists.repoint(rel, relative(new))
    for k, v in list(index.items()):
        if v == rel:
            index[k] = relative(new)
    if not any(f.suffix.lower() in AUDIO_TYPES for f in old.parent.iterdir()):
        for name in COVER_NAMES:
            (old.parent / name).unlink(missing_ok=True)
        try:
            old.parent.rmdir()
        except OSError:
            pass
    return True


def workspace():
    INCOMING.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=INCOMING))
    cookie_copy = None
    if COOKIES.exists():
        cookie_copy = tmp / "cookies.txt"
        shutil.copy(COOKIES, cookie_copy)
    return tmp, cookie_copy


def run_job(job):
    album = job["_album"]
    job["status"] = "running"
    album_dir = album_folder(album)
    album_dir.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        tmp, cookie_copy = workspace()
        cover = album_cover(album, job)
        index = library_index()
        for t in album["tracks"]:
            if job["_cancel"]:
                job["status"] = "cancelled"
                return
            job["current"] = t["title"]
            try:
                if existing_file(album_dir, track_stem(t)) or adopt_single(album, t, index, cover):
                    pass
                elif not t["available"]:
                    job["errors"].append(f"{t['title']}: unavailable")
                else:
                    save_track(album, t, tmp, cookie_copy, cover)
            except Exception as e:
                job["errors"].append(f"{t['title']}: {friendly_error(e)}")
            job["done"] += 1
        job["current"] = None
        job["status"] = "done"
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
        job["finished"] = time.time()


# ---- playlist tracks: find the song's album, then download just that song into it
def locate_track(wanted, albums: dict):
    """Return (album, track) on YouTube Music, preferring full albums over singles and EPs."""
    title, artist = matching.norm(wanted["title"]), matching.norm(wanted["artist"])
    results = ytm.search(f"{wanted['artist']} {wanted['title']}", filter="songs", limit=20)
    best, tried = None, set()
    for r in results:
        browse_id = (r.get("album") or {}).get("id")
        if not browse_id or browse_id in tried:
            continue
        if matching.norm(r.get("title")) != title or artist not in matching.artist_names(*names(r.get("artists"))):
            continue
        length = r.get("duration_seconds")
        if wanted.get("duration") and length and abs(length - wanted["duration"]) > 7:
            continue
        tried.add(browse_id)
        if browse_id not in albums:
            albums[browse_id] = load_album(browse_id)
        album = albums[browse_id]
        track = next((t for t in album["tracks"] if t["available"] and matching.norm(t["title"]) == title), None)
        if track:
            rank = (album.get("type") == "Album",
                    matching.norm(album["title"]) == matching.norm(wanted.get("album")))
            if best is None or rank > best[0]:
                best = (rank, album, track)
        if (best and all(best[0])) or len(tried) >= 4:
            break
    return (best[1], best[2]) if best else None


def missing_tracks(key):
    """Link playlist entries to files already in the library and return the rest."""
    item = playlists.get(key)
    if not item:
        return []
    index = library_index()
    found, missing = {}, {}
    for t in item["tracks"]:
        if t.get("path") and (MUSIC_DIR / t["path"]).is_file():
            continue
        rel = find_song(index, [t["artist"]], t["title"])
        if rel:
            found[matching.key(t["artist"], t["title"])] = rel
        else:
            missing[matching.key(t["artist"], t["title"])] = t
    playlists.link(key, found)
    return list(missing.values())


def run_playlist_job(job):
    job["status"] = "running"
    tmp = None
    try:
        wanted = missing_tracks(job["_key"])
        job["total"], job["done"] = len(wanted), 0
        tmp, cookie_copy = workspace()
        index, albums = library_index(), {}
        for w in wanted:
            if job["_cancel"]:
                job["status"] = "cancelled"
                return
            job["current"] = w["title"]
            try:
                located = locate_track(w, albums)
                if not located:
                    job["errors"].append(f"{w['artist']} - {w['title']}: no matching album track found")
                else:
                    album, t = located
                    folder = album_folder(album)
                    existing = existing_file(folder, track_stem(t))
                    rel = relative(existing) if existing else find_song(index, t["artists"] + [album["artist"]], t["title"])
                    if not rel:
                        folder.mkdir(parents=True, exist_ok=True)
                        rel = relative(save_track(album, t, tmp, cookie_copy, album_cover(album, job)))
                        for a in matching.artist_names(*t["artists"], album["artist"]):
                            index.setdefault(matching.key(a, t["title"]), rel)
                    k = matching.key(w["artist"], w["title"])
                    playlists.remember(k, rel)
                    playlists.link(job["_key"], {k: rel})
            except Exception as e:
                job["errors"].append(f"{w['title']}: {friendly_error(e)}")
            job["done"] += 1
        job["current"] = None
        job["status"] = "done"
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
        job["finished"] = time.time()


def queue_playlist(key):
    """Called after every successful Spotify check."""
    wanted = missing_tracks(key)
    item = playlists.get(key)
    if not wanted or not item:
        return
    with lock:
        if any(j.get("_key") == key and j["status"] in ("queued", "running") for j in jobs.values()):
            return
        jid = uuid.uuid4().hex[:10]
        jobs[jid] = dict(id=jid, kind="playlist", browseId=None, title=item["title"], artist="Playlist sync",
                         preview=None, status="queued", total=len(wanted), done=0, current=None, errors=[],
                         created=time.time(), finished=None, _key=key, _cancel=False)
        job_order.append(jid)
    work_q.put(jid)


def worker():
    while True:
        jid = work_q.get()
        job = jobs.get(jid)
        if not job or job["status"] != "queued":
            continue
        try:
            with job_lock:  # an yt-dlp update waits for this to finish
                (run_playlist_job if job.get("kind") == "playlist" else run_job)(job)
        except Exception as e:
            job["status"] = "failed"
            job["errors"].append(friendly_error(e))
            job["finished"] = time.time()
        # every track failed for a non-age reason -> yt-dlp may be outdated; try updating
        age = any("age-restricted" in x or "sign-in" in x for x in job["errors"])
        if job["total"] and len(job["errors"]) >= job["total"] and not age:
            if time.time() - (update_state["last"] or 0) > 1800:
                threading.Thread(target=update_ytdlp, daemon=True).start()


# ---------------------------------------------------------------- yt-dlp self-update
job_lock = threading.Lock()  # held while a job is downloading
update_state = {"checking": False, "last": None, "message": ""}


def ytdlp_version():
    return yt_dlp.version.__version__


def reload_ytdlp():
    global yt_dlp
    for k in [k for k in sys.modules if k.split(".")[0] in ("yt_dlp", "yt_dlp_ejs")]:
        del sys.modules[k]
    importlib.invalidate_caches()
    yt_dlp = importlib.import_module("yt_dlp")


def update_ytdlp():
    if update_state["checking"]:
        return
    update_state["checking"] = True
    msg = ""
    try:
        staging = CONFIG_DIR / "ytdlp-lib.new"
        shutil.rmtree(staging, ignore_errors=True)
        r = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "--no-deps", "--upgrade",
             "--target", str(staging), "yt-dlp", "yt-dlp-ejs"],
            capture_output=True, text=True, timeout=300,
        )
        if r.returncode:
            lines = r.stderr.strip().splitlines()
            raise RuntimeError(lines[-1] if lines else "pip failed")
        m = re.search(r'__version__\s*=\s*[\'"]([^\'"]+)', (staging / "yt_dlp" / "version.py").read_text())
        new = m.group(1) if m else "?"
        if new == ytdlp_version():
            shutil.rmtree(staging, ignore_errors=True)
            msg = f"yt-dlp {new} is up to date"
        else:
            with job_lock:  # waits for any running download to finish
                shutil.rmtree(YTDLP_LIB, ignore_errors=True)
                staging.rename(YTDLP_LIB)
                if str(YTDLP_LIB) not in sys.path:
                    sys.path.insert(0, str(YTDLP_LIB))
                reload_ytdlp()
            msg = f"updated yt-dlp to {ytdlp_version()}"
    except Exception as e:
        msg = f"update failed: {friendly_error(e)}"
    finally:
        update_state.update(checking=False, last=time.time(), message=msg)
        print(f"[yt-dlp] {msg}", flush=True)


def update_loop():
    time.sleep(20)
    while True:
        update_ytdlp()
        if YTDLP_UPDATE_HOURS <= 0:
            return
        time.sleep(YTDLP_UPDATE_HOURS * 3600)


threading.Thread(target=worker, daemon=True).start()
threading.Thread(target=update_loop, daemon=True).start()


def public(job):
    return {k: v for k, v in job.items() if not k.startswith("_")}


# ---------------------------------------------------------------- API
@app.get("/api/config")
def config():
    return {"format": AUDIO_FORMAT, "bitrate": AUDIO_BITRATE}


@app.get("/api/ytdlp")
def ytdlp_status():
    return {"version": ytdlp_version(), **update_state}


@app.post("/api/ytdlp/update")
def ytdlp_update():
    if not update_state["checking"]:
        threading.Thread(target=update_ytdlp, daemon=True).start()
    return {"version": ytdlp_version(), **update_state}


@app.get("/api/search")
def search(q: str):
    q = q.strip()
    if not q:
        return []
    try:
        res = ytm.search(q, filter="albums", limit=24)
    except Exception as e:
        raise HTTPException(502, f"search failed: {friendly_error(e)}")
    out = []
    for r in res:
        if not r.get("browseId"):
            continue
        out.append(
            {
                "browseId": r["browseId"],
                "title": r.get("title"),
                "artist": ", ".join(names(r.get("artists"))) or "Unknown Artist",
                "year": r.get("year"),
                "type": r.get("type"),
                "preview": best_thumb(r.get("thumbnails"), 400),
            }
        )
    return out


@app.get("/api/album/{browse_id}")
def album(browse_id: str):
    try:
        return load_album(browse_id)
    except Exception as e:
        raise HTTPException(502, f"could not load album: {friendly_error(e)}")


class QueueReq(BaseModel):
    browseId: str


@app.post("/api/queue")
def enqueue(req: QueueReq):
    with lock:
        for j in jobs.values():
            if j["browseId"] == req.browseId and j["status"] in ("queued", "running"):
                raise HTTPException(409, "already in the queue")
    try:
        a = load_album(req.browseId)
    except Exception as e:
        raise HTTPException(502, f"could not load album: {friendly_error(e)}")
    if not a["tracks"]:
        raise HTTPException(422, "album has no tracks")
    jid = uuid.uuid4().hex[:10]
    job = {
        "id": jid,
        "browseId": req.browseId,
        "title": a["title"],
        "artist": a["artist"],
        "preview": a["preview"],
        "status": "queued",
        "total": len(a["tracks"]),
        "done": 0,
        "current": None,
        "errors": [],
        "created": time.time(),
        "finished": None,
        "_album": a,
        "_cancel": False,
    }
    with lock:
        jobs[jid] = job
        job_order.append(jid)
    work_q.put(jid)
    return public(job)


@app.get("/api/queue")
def list_queue():
    with lock:
        return [public(jobs[i]) for i in job_order if i in jobs]


@app.delete("/api/queue/{jid}")
def cancel_or_remove(jid: str):
    with lock:
        job = jobs.get(jid)
        if not job:
            raise HTTPException(404, "no such job")
        if job["status"] == "queued":
            job["status"] = "cancelled"
            if job.get("kind") == "track":
                job["_source"].unlink(missing_ok=True)
        elif job["status"] == "running":
            job["_cancel"] = True
        else:
            jobs.pop(jid)
            job_order.remove(jid)
    return {"ok": True}


@app.delete("/api/queue")
def clear_finished():
    with lock:
        for jid in list(job_order):
            if jobs[jid]["status"] in ("done", "cancelled", "failed"):
                jobs.pop(jid)
                job_order.remove(jid)
    return {"ok": True}


@app.get("/api/cookies")
def cookies_status():
    if not COOKIES.exists():
        return {"present": False}
    text = COOKIES.read_text(errors="ignore")
    yt = sum(1 for l in text.splitlines() if "youtube.com" in l and not l.startswith("# "))
    return {"present": True, "youtube_cookies": yt, "modified": COOKIES.stat().st_mtime}


def save_cookies(data: str):
    lines = [l for l in data.splitlines() if l.strip() and not l.startswith("#") or l.startswith("#HttpOnly_")]
    cookie_lines = [l for l in lines if l.count("\t") >= 6]
    if not cookie_lines:
        raise HTTPException(422, "that doesn't look like a Netscape-format cookies.txt")
    if not any("youtube.com" in l for l in cookie_lines):
        raise HTTPException(422, "no youtube.com cookies found in that file")
    if not data.lstrip().startswith("# Netscape HTTP Cookie File"):
        data = "# Netscape HTTP Cookie File\n" + data
    COOKIES.write_text(data)
    COOKIES.chmod(0o600)
    return cookies_status()


@app.post("/api/cookies")
async def upload_cookies(file: UploadFile = File(...)):
    data = (await file.read()).decode("utf-8", errors="ignore").replace("\r\n", "\n")
    return save_cookies(data)


# ---- remote browser (optional sidecar: Firefox streamed to the web, profile shared read-only)
BROWSER_PROFILE = Path(os.environ["REMOTE_BROWSER_PROFILE"]) if os.environ.get("REMOTE_BROWSER_PROFILE") else None
BROWSER_START_URL = os.environ.get("REMOTE_BROWSER_START_URL", "")  # host launcher, see install-launcher.sh
BROWSER_URL = os.environ.get("REMOTE_BROWSER_URL", "")  # blank = same host as the UI, port 3000
SIGNED_IN_COOKIES = {"SID", "__Secure-1PSID", "__Secure-3PSID", "SAPISID", "LOGIN_INFO"}


def netscape_from_firefox(profile_root: Path) -> str:
    dbs = sorted(profile_root.rglob("cookies.sqlite"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not dbs:
        raise HTTPException(404, "no Firefox profile found yet - open the browser once and sign in first")
    tmp = Path(tempfile.mkdtemp())
    try:
        for suffix in ("", "-wal", "-shm"):  # Firefox keeps recent cookies in the WAL
            src = Path(str(dbs[0]) + suffix)
            if src.exists():
                shutil.copy(src, tmp / ("cookies.sqlite" + suffix))
        con = sqlite3.connect(tmp / "cookies.sqlite")
        try:
            rows = con.execute(
                "SELECT host, path, isSecure, expiry, name, value, isHttpOnly FROM moz_cookies "
                "WHERE host LIKE '%youtube.com' OR host LIKE '%google.com'"
            ).fetchall()
        finally:
            con.close()
    except sqlite3.Error as e:
        raise HTTPException(500, f"could not read the browser's cookie database: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not any(r[4] in SIGNED_IN_COOKIES for r in rows):
        raise HTTPException(422, "no signed-in Google session found in the browser yet")
    out = ["# Netscape HTTP Cookie File"]
    for host, path, secure, expiry, name, value, httponly in rows:
        expiry = int(expiry or 0)
        if expiry > 10**11:  # some Firefox versions store milliseconds
            expiry //= 1000
        out.append(
            "\t".join(
                [
                    ("#HttpOnly_" if httponly else "") + host,
                    "TRUE" if host.startswith(".") else "FALSE",
                    path,
                    "TRUE" if secure else "FALSE",
                    str(expiry),
                    name,
                    value,
                ]
            )
        )
    return "\n".join(out) + "\n"


@app.get("/api/browser")
def browser_info():
    return {
        "configured": bool(BROWSER_PROFILE and BROWSER_PROFILE.exists()),
        "url": BROWSER_URL,
        "canStart": bool(BROWSER_START_URL),
    }


@app.post("/api/browser/start")
def browser_start():
    if not BROWSER_START_URL:
        return {"started": False}
    try:
        with urllib.request.urlopen(BROWSER_START_URL, timeout=60) as r:
            r.read()
    except urllib.error.HTTPError as e:
        raise HTTPException(502, e.read().decode(errors="ignore")[:300] or "launcher returned an error")
    except Exception as e:
        raise HTTPException(502, f"couldn't reach the browser launcher ({e}) - run install-launcher.sh on the host")
    return {"started": True}


@app.post("/api/cookies/from-browser")
def cookies_from_browser():
    if not (BROWSER_PROFILE and BROWSER_PROFILE.exists()):
        raise HTTPException(404, "remote browser isn't set up (see compose.yaml)")
    return save_cookies(netscape_from_firefox(BROWSER_PROFILE))


@app.delete("/api/cookies")
def delete_cookies():
    COOKIES.unlink(missing_ok=True)
    return {"present": False}


# ---------------------------------------------------------------- library (browse + play what's downloaded)
AUDIO_TYPES = {".opus": "audio/ogg", ".ogg": "audio/ogg", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".flac": "audio/flac"}
COVER_NAMES = ("cover.jpg", "cover.png", "folder.jpg", "folder.png")


def lib_path(rel: str) -> Path:
    """Resolve a path inside MUSIC_DIR; reject traversal and hidden folders."""
    root = MUSIC_DIR.resolve()
    p = (root / rel).resolve()
    if p != root and root not in p.parents:
        raise HTTPException(404, "not found")
    if any(part.startswith(".") for part in p.relative_to(root).parts):
        raise HTTPException(404, "not found")
    return p


def subdirs(p: Path):
    return sorted((d for d in p.iterdir() if d.is_dir() and not d.name.startswith(".")
                   and not (p == MUSIC_DIR and d.name == EXPORTS)), key=lambda d: d.name.lower())


def find_cover(d: Path):
    for n in COVER_NAMES:
        if (d / n).is_file():
            return d / n
    return None


def track_info(f: Path) -> dict:
    info = {"title": f.stem, "n": 0, "duration": 0, "artist": None}
    try:
        a = MutagenFile(f, easy=True)
        if a is not None:
            t = a.tags or {}
            info["title"] = (t.get("title") or [f.stem])[0]
            info["artist"] = (t.get("artist") or [None])[0]
            tn = (t.get("tracknumber") or ["0"])[0]
            info["n"] = int(str(tn).split("/")[0] or 0)
            info["duration"] = int(a.info.length)
    except Exception:
        pass
    return info


@app.get("/api/library")
def library():
    out = []
    for ad in subdirs(MUSIC_DIR):
        albums = []
        for bd in subdirs(ad):
            n = sum(1 for f in bd.iterdir() if f.suffix.lower() in AUDIO_TYPES and not f.name.startswith("."))
            if n:
                albums.append({"album": bd.name, "tracks": n, "hasCover": find_cover(bd) is not None})
        if albums:
            out.append({"artist": ad.name, "albums": albums})
    return out


@app.get("/api/library/album")
def library_album(artist: str, album: str):
    d = lib_path(f"{artist}/{album}")
    if not d.is_dir():
        raise HTTPException(404, "no such album")
    root = MUSIC_DIR.resolve()
    tracks = []
    for f in sorted(d.iterdir()):
        if f.suffix.lower() in AUDIO_TYPES and not f.name.startswith("."):
            tracks.append({"path": f.relative_to(root).as_posix(), **track_info(f)})
    tracks.sort(key=lambda t: (t["n"] or 999, t["path"]))
    return {"artist": artist, "album": album, "hasCover": find_cover(d) is not None, "tracks": tracks}


@app.get("/api/library/cover")
def library_cover(artist: str, album: str):
    c = find_cover(lib_path(f"{artist}/{album}"))
    if not c:
        raise HTTPException(404, "no cover")
    return FileResponse(c, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/library/stream")
def library_stream(path: str):
    f = lib_path(path)
    if not f.is_file() or f.suffix.lower() not in AUDIO_TYPES:
        raise HTTPException(404, "not found")
    return FileResponse(f, media_type=AUDIO_TYPES[f.suffix.lower()])  # supports Range requests for seeking


@app.get("/api/local-tracks")
def local_tracks():
    tracks = []
    for artist in subdirs(MUSIC_DIR):
        if artist.is_symlink():
            continue
        for album in subdirs(artist):
            if album.is_symlink():
                continue
            has_cover = find_cover(album) is not None
            for f in sorted(album.iterdir()):
                if f.is_symlink() or not f.is_file() or f.name.startswith(".") or f.suffix.lower() not in AUDIO_TYPES:
                    continue
                t = track_info(f)
                tracks.append(dict(path=f.relative_to(MUSIC_DIR).as_posix(), title=t["title"],
                                   artist=t["artist"] or artist.name, album=album.name, hasCover=has_cover))
    return tracks


app.include_router(spotify_auth.router)

# ---- export: a self-contained copy of one playlist
export_lock = threading.Lock()


def export_source(index, track):
    """The library file for a playlist entry, or None. Stored paths come from clients, so check them."""
    for rel in (track.get("path"), find_song(index, [track["artist"]], track["title"])):
        if not rel:
            continue
        try:
            f = lib_path(rel)
        except HTTPException:
            continue
        if f.is_file() and f.suffix.lower() in AUDIO_TYPES:
            return f
    return None


def export_folder(name, key):
    """Playlists/<name>, numbered if that name belongs to something else."""
    base = MUSIC_DIR / EXPORTS
    for i in range(1, 100):
        folder = base / (name if i == 1 else f"{name} ({i})")
        if not folder.exists():
            return folder
        mark = folder / EXPORT_MARK
        if not folder.is_symlink() and mark.is_file() and mark.read_text() == key:
            return folder
    raise HTTPException(409, "Too many folders already use this playlist name.")


@app.post("/api/playlists/{key}/export")
def export_playlist(key: str):
    with export_lock:
        item = playlists.get(key)
        if not item:
            raise HTTPException(404, "Playlist removed")
        index = library_index()
        found = [(t, export_source(index, t)) for t in item["tracks"]]
        found = [(t, f) for t, f in found if f]
        if not found:
            raise HTTPException(422, "None of these songs are downloaded yet.")
        name = sanitize(item["title"], "Playlist")[:60].strip(" .") or "Playlist"
        INCOMING.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(dir=INCOMING))
        try:
            lines = ["#EXTM3U"]
            width = max(2, len(str(len(found))))
            for n, (t, source) in enumerate(found, 1):
                label = " ".join(f"{t['artist']} - {t['title']}".split())
                filename = f"{n:0{width}d} - {sanitize(label)[:70]}{source.suffix.lower()}"
                shutil.copyfile(source, staging / filename)
                lines += [f"#EXTINF:{track_info(source)['duration']},{label}", filename]
            (staging / f"{name}.m3u8").write_text("\n".join(lines) + "\n", encoding="utf-8")
            (staging / EXPORT_MARK).write_text(key)
            staging.chmod(0o755)
            (MUSIC_DIR / EXPORTS).mkdir(exist_ok=True)
            folder = export_folder(name, key)
            if folder.exists():
                shutil.rmtree(folder)
            staging.rename(folder)
        except OSError as e:
            raise HTTPException(500, f"Export failed: {e.strerror or e}")
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return {"folder": relative(folder), "copied": len(found), "missing": len(item["tracks"]) - len(found)}


# Local track imports run independently of the album worker.
track_queue = queue.Queue()


def finish_import(job):
    """Validate and tag the staged local copy, then publish it to the music library."""
    source = job["_source"]
    audio = MutagenFile(source, easy=True)
    if audio is None or not getattr(audio.info, "length", 0):
        raise ValueError("Choose a valid audio file.")
    formats = {".mp3": "EasyMP3", ".m4a": "EasyMP4", ".flac": "FLAC",
               ".opus": "OggOpus", ".ogg": "OggVorbis"}
    if type(audio).__name__ != formats[source.suffix]:
        raise ValueError("Audio format does not match the file extension.")
    # Only retag the staged copy, so Spotify entries can match after a refresh.
    audio["title"] = [job["title"]]
    audio["artist"] = [job["artist"]]
    audio.save()
    folder = lib_path(sanitize(job["artist"])[:55] + "/Playlist imports")
    folder.mkdir(parents=True, exist_ok=True)
    name = sanitize(job["title"])[:55]
    with lock:
        if job["_cancel"]:
            job["status"] = "cancelled"
            return
        target = folder / (name + source.suffix)
        for path in folder.iterdir():
            if path.suffix.lower() in AUDIO_TYPES and path.is_file():
                info = track_info(path)
                if (info["artist"], info["title"]) == (job["artist"], job["title"]):
                    job.update(status="done", done=1, path=path.relative_to(MUSIC_DIR.resolve()).as_posix())
                    return
        if target.exists():
            target = folder / (name + "-" + job["id"][:8] + source.suffix)
        # Publish atomically without replacing an existing file.
        os.link(source, target)
        job.update(status="done", done=1, path=target.relative_to(MUSIC_DIR.resolve()).as_posix())


def track_worker():
    while True:
        jid = track_queue.get()
        with lock:
            job = jobs.get(jid)
            if not job or job["status"] != "queued":
                continue
            job["status"] = "running"
        try:
            finish_import(job)
        except Exception as exc:
            with lock:
                job["errors"].append(str(exc)[:240] or "Invalid audio file.")
                job["status"] = "failed"
        finally:
            job["_source"].unlink(missing_ok=True)
            job["finished"] = time.time()


@app.post("/api/queue/track")
def enqueue_track(key: str, revision: int, index: int, file: UploadFile = File(...)):
    """Stage one user-selected file. The playlist revision pins the selected row during upload."""
    with playlists.lock:
        item = playlists.read()["lists"].get(key)
        if not item or revision != item["revision"] or not 0 <= index < len(item["tracks"]):
            raise HTTPException(409, "Playlist changed. Refresh before importing.")
        track = item["tracks"][index]
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in AUDIO_TYPES:
        raise HTTPException(400, "Choose MP3, M4A, FLAC, Ogg Vorbis or Opus.")
    if not file.size or file.size > 512 * 1024 * 1024:
        raise HTTPException(400, "Choose a non-empty file up to 512 MB.")
    jid = uuid.uuid4().hex
    INCOMING.mkdir(parents=True, exist_ok=True)
    if INCOMING.is_symlink():
        raise HTTPException(400, "Invalid staging directory.")
    source = INCOMING / (jid + suffix)
    job = dict(id=jid, kind="track", browseId=None, artist=track["artist"], title=track["title"],
               status="queued", created=time.time(), finished=None, done=0, total=1,
               errors=[], _source=source, _cancel=False)
    try:
        with source.open("xb") as out:
            shutil.copyfileobj(file.file, out)
        with lock:
            if any(j.get("kind") == "track" and j["status"] in ("queued", "running")
                   and (j["artist"], j["title"]) == (job["artist"], job["title"]) for j in jobs.values()):
                raise HTTPException(409, "This track is already queued.")
            jobs[jid] = job
            job_order.append(jid)
            track_queue.put(jid)
            return public(job)
    except Exception:
        source.unlink(missing_ok=True)
        raise


threading.Thread(target=track_worker, daemon=True).start()


app.include_router(playlists.router)
playlists.on_synced = queue_playlist
threading.Thread(target=playlists.run, daemon=True).start()

app.mount("/", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="static")
