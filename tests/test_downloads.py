import shutil
import subprocess
import tempfile
import unittest
import os
from pathlib import Path
from unittest.mock import patch

_tmp = tempfile.mkdtemp()
os.environ.setdefault("MUSIC_DIR", _tmp + "/music")
os.environ.setdefault("CONFIG_DIR", _tmp + "/config")
os.environ.setdefault("YTDLP_UPDATE_HOURS", "0")

from app import matching, playlists as p  # noqa: E402

try:
    with patch.object(p, "run", lambda: None):  # keep the real Spotify scheduler out of tests
        from app import main as m
except ImportError as exc:
    raise unittest.SkipTest(f"needs requirements.txt: {exc}")
p.on_synced = None  # so other playlist tests never queue real downloads


def fake_download(video_id, tmp, cookies):
    out = tmp / f"{video_id}.{m.AUDIO_FORMAT}"
    codec = {"opus": "libopus", "mp3": "libmp3lame", "m4a": "aac"}[m.AUDIO_FORMAT]
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc", "-t", "1",
                    "-c:a", codec, str(out)], check=True)
    return out


def release(title, kind, *tracks):
    return {"title": title, "type": kind, "artists": [{"name": "Band"}], "tracks": [
        {"trackNumber": i, "title": t, "videoId": f"{title}{i}", "artists": [{"name": "Band"}, {"name": "Guest"}]}
        for i, t in enumerate(tracks, 1)]}


class FakeYTM:
    albums = {"single": release("Song", "Single", "Song"), "lp": release("Record", "Album", "Intro", "Song")}
    only = ("single", "lp")

    def search(self, *args, **kwargs):
        return [{"title": "Song", "artists": [{"name": "Band"}], "album": {"id": i}} for i in self.only]

    def get_album(self, browse_id):
        return self.albums[browse_id]


def job(**extra):
    return dict(done=0, total=2, errors=[], status="queued", _cancel=False, **extra)


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class DownloadTests(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.music = folder / "music"
        self.music.mkdir()
        for patcher in (patch.multiple(m, MUSIC_DIR=self.music, INCOMING=self.music / ".incoming",
                                       ytm=FakeYTM(), download_track=fake_download),
                        patch.multiple(p, store=folder / "lists.json", auth=folder / "spotify.json")):
            patcher.start()
            self.addCleanup(patcher.stop)
        track = p.Track(title="Song (feat. Guest)", artist="Band")
        p.save("a", p.Playlist(title="A", tracks=[track]))
        p.save("b", p.Playlist(title="B", tracks=[track]))

    def files(self):
        return sorted(f.relative_to(self.music).as_posix() for f in self.music.rglob(f"*.{m.AUDIO_FORMAT}"))

    def path(self, key):
        return p.get(key)["tracks"][0]["path"]

    def sync(self, key):
        j = job(_key=key)
        m.run_playlist_job(j)
        self.assertEqual(j["errors"], [])

    def album(self, browse_id):
        j = job(_album=m.normalize_album(FakeYTM.albums[browse_id], browse_id))
        m.run_job(j)
        self.assertEqual(j["errors"], [])

    def test_downloads_one_song_into_full_album_and_reuses_it(self):
        self.sync("a")
        expected = f"Band/Record/02 - Song.{m.AUDIO_FORMAT}"
        self.assertEqual(self.files(), [expected])
        self.sync("b")
        self.assertEqual((self.path("a"), self.path("b")), (expected, expected))
        self.album("lp")
        self.assertEqual(len(self.files()), 2)

    def test_album_request_adopts_a_single(self):
        with patch.object(FakeYTM, "only", ("single",)):
            self.sync("a")
        self.assertEqual(self.files(), [f"Band/Song/01 - Song.{m.AUDIO_FORMAT}"])
        self.album("lp")
        self.assertEqual(len(self.files()), 2)
        self.assertEqual(self.path("a"), f"Band/Record/02 - Song.{m.AUDIO_FORMAT}")
        self.assertFalse((self.music / "Band/Song").exists())

    def test_prefers_song_over_music_video(self):
        video, song = "MUSIC_VIDEO_TYPE_OMV", "MUSIC_VIDEO_TYPE_ATV"
        page = {"title": "Record", "audioPlaylistId": "x", "artists": [{"name": "Band"}], "tracks": [
            {"title": "Intro", "videoId": "intro", "videoType": song},
            {"title": "Song", "videoId": "clip", "videoType": video},
            {"title": "Bonus", "videoId": "clip2", "videoType": video},
            {"title": "Rare", "videoId": "only-video", "videoType": video}]}
        playlist = {"tracks": [{"title": "Song", "videoId": "audio", "videoType": song}]}
        found = [{"title": "Bonus", "videoId": "audio2", "videoType": song, "album": {"name": "Record"},
                  "artists": [{"name": "Band"}]}]
        with patch.object(FakeYTM, "get_playlist", lambda *a, **k: playlist, create=True), \
                patch.object(FakeYTM, "search", lambda *a, **k: found):
            tracks = m.prefer_songs(page)["tracks"]
        self.assertEqual([x["videoId"] for x in tracks], ["intro", "audio", "audio2", "only-video"])

    def test_export(self):
        self.sync("a")
        outside = self.music.parent / "secret.mp3"
        outside.write_text("x")
        item = p.get("a")
        item["tracks"].append({"artist": "Nobody", "title": "Nothing", "path": "../secret.mp3"})
        p.save("a", p.Playlist(**item))
        result = m.export_playlist("a")
        self.assertEqual((result["copied"], result["missing"]), (1, 1))
        folder = self.music / "Playlists" / "A"
        name = f"01 - Band - Song (feat. Guest).{m.AUDIO_FORMAT}"
        self.assertIn(name, (folder / "A.m3u8").read_text().splitlines())
        self.assertTrue((folder / name).is_file())
        self.assertEqual(m.export_playlist("a")["folder"], "Playlists/A")
        self.assertEqual([a["artist"] for a in m.library()], ["Band"])
        self.assertEqual(len(m.local_tracks()), 1)
        p.save("c", p.Playlist(title="A", tracks=[p.Track(title="Song", artist="Band")]))
        self.assertEqual(m.export_playlist("c")["folder"], "Playlists/A (2)")

    def test_versions_stay_distinct(self):
        self.assertNotEqual(matching.norm("Song (Live)"), matching.norm("Song"))
        self.assertNotEqual(matching.norm("Song - Remix"), matching.norm("Song"))
        self.assertEqual(matching.norm("Song - Remastered 2011"), matching.norm("Song"))


if __name__ == "__main__":
    unittest.main()
