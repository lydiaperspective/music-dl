"""Run with PYTHONPATH=. and the full server dependencies plus ffmpeg."""
import os
from pathlib import Path
import subprocess
import tempfile
import time

from fastapi import UploadFile


def run(folder):
    os.environ.update(CONFIG_DIR=str(folder/"config"), MUSIC_DIR=str(folder/"music"))
    from app import main, playlists
    tracks = [{"artist": "Test artist", "title": "Test " + str(i)} for i in range(5)]
    playlists.save("demo", playlists.Playlist(title="Test", tracks=tracks))

    def queue(path, index):
        with path.open("rb") as src:
            file = UploadFile(src, filename=path.name, size=path.stat().st_size)
            queued = main.enqueue_track("demo", 1, index, file)
        for _ in range(200):
            job = main.jobs[queued["id"]]
            if job["finished"]:
                return job
            time.sleep(0.02)
        raise AssertionError("Import timed out")

    for i, suffix in enumerate(("mp3", "flac", "ogg", "opus", "m4a")):
        path = folder / ("sample." + suffix)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc",
                        "-t", "1", str(path)], check=True)
        original = path.read_bytes()
        first = queue(path, i)
        assert first["status"] == "done", first["errors"]
        assert path.read_bytes() == original
        assert queue(path, i)["path"] == first["path"]
        assert len(main.local_tracks()) == i + 1
        assert main.track_info(main.lib_path(first["path"]))["title"] == tracks[i]["title"]
    path.write_bytes(b"not audio")
    assert queue(path, 0)["status"] == "failed"
    assert not list(main.INCOMING.iterdir())
    assert len(main.local_tracks()) == 5
    print("All five track formats, duplicates and invalid input passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
