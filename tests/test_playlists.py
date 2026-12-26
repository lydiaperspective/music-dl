import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from app import playlists as p


class PlaylistTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        paths = patch.multiple(p, store=folder / "lists.json", auth=folder / "spotify.json")
        paths.start()
        self.addCleanup(paths.stop)
        p.auth.touch()
        self.body = p.Playlist(title="Test", tracks=[], spotify="a"*22, sync=True)
        p.save("first", self.body)

    @patch.object(p, "token", return_value="fake")
    @patch.object(p, "urlopen")
    def test_pages_and_snapshot(self, request, token):
        def response(data):
            return io.BytesIO(json.dumps(data).encode())

        snapshot = {"snapshot_id": "abc"}
        song = {"name": "Test", "artists": [{"name": "Artist"}], "type": "track"}
        request.side_effect = [
            response(snapshot), response({"total": 2, "items": [{"item": song}]}),
            response({"total": 2, "items": [{"track": song}]}), response(snapshot),
            response(snapshot)]
        self.assertTrue(p.poll())
        item = p.read()["lists"]["first"]
        self.assertEqual(len(item["tracks"]), 2)
        self.assertFalse(p.poll())
        self.assertEqual(p.fetch(item), {})
        self.assertEqual(request.call_count, 5)

    def test_failure_preserves_list_and_blocks_other_checks(self):
        p.save("second", self.body)
        limited = HTTPError("", 429, "", {"Retry-After": "20000"}, None)
        with patch.object(p, "fetch", side_effect=limited):
            self.assertTrue(p.poll())
            self.assertFalse(p.poll())
        self.assertGreater(p.read()["blocked"], p.time.time()+19000)

    def test_removal_and_disable(self):
        with patch.object(p, "fetch", return_value={"tracks": [], "snapshot": "new"}):
            state = p.read()
            state["lists"]["first"]["tracks"] = [{"title":"Old", "artist":"A"}]
            p.write(p.store, state)
            p.poll()
            item = p.read()["lists"]["first"]
            self.assertEqual(item["tracks"], [])
            item["sync"] = False
            p.save("first", p.Playlist(**item))
            self.assertFalse(p.poll())

    def test_disable_during_request(self):
        def disable(item):
            p.save("first", p.Playlist(**{**item, "sync": False}))
            return {"tracks": [{"title": "Late", "artist": "A"}]}
        with patch.object(p, "fetch", side_effect=disable):
            p.poll()
        self.assertEqual(p.read()["lists"]["first"]["tracks"], [])

    def test_per_list_schedule(self):
        with patch.object(p, "fetch", return_value={"tracks": [], "snapshot": "new"}):
            p.poll()
        item = p.read()["lists"]["first"]
        self.assertAlmostEqual(item["due"] - item["checked"], 18000, delta=2)
        item["hours"] = 2.5
        changed = p.save("first", p.Playlist(**item))
        self.assertEqual(changed["due"] - item["checked"], 9000)
        self.assertFalse(p.poll())
        with self.assertRaises(ValueError):
            p.Playlist(**{**item, "hours": 0})

    def test_login_and_replay(self):
        from urllib.parse import parse_qs, urlsplit
        from app import spotify_auth as oauth
        result = oauth.login(oauth.Login(client_id="b"*32, redirect="https://127.0.0.1:8080/api/spotify/callback"))
        args = parse_qs(urlsplit(result["url"]).query)
        self.assertEqual(args["code_challenge_method"], ["S256"])
        state = args["state"][0]
        with patch.object(oauth, "urlopen", return_value=io.BytesIO(b'{"refresh_token":"example"}')):
            oauth.callback(state, "code")
        self.assertEqual(oauth.status(result["ticket"])["status"], "connected")
        self.assertEqual(json.loads(p.auth.read_text())["refresh_token"], "example")
        with self.assertRaises(p.HTTPException):
            oauth.callback(state, "code")

    def test_youtube_grant_and_channel_refresh(self):
        from urllib.parse import parse_qs, urlsplit
        from app import spotify_auth as oauth
        path = p.auth.parent / "youtube.json"
        with patch.object(oauth, "youtube", path):
            login = oauth.youtube_login(oauth.Login(
                client_id="demo.apps.googleusercontent.com", client_secret="example",
                redirect="https://127.0.0.1:8888/api/youtube/callback"))
            args = parse_qs(urlsplit(login["url"]).query)
            self.assertNotIn("client_secret", args)
            self.assertEqual(args["access_type"], ["offline"])
            state = args["state"][0]
            with self.assertRaises(p.HTTPException):
                oauth.callback(state, "wrong-provider")
            responses = [io.BytesIO(b'{"refresh_token":"saved"}'),
                         io.BytesIO(b'{"access_token":"temporary"}'),
                         io.BytesIO(b'{"items":[{"snippet":{"title":"My channel"}}]}')]
            with patch.object(oauth, "urlopen", side_effect=responses):
                oauth.youtube_callback(state, "example")
                self.assertTrue(oauth.accounts()["youtube"])
                self.assertEqual(oauth.channel()["title"], "My channel")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("access_token", json.loads(path.read_text()))
            self.assertEqual(p.auth.read_text(), "")

    def test_manual_sync_without_enabling_schedule(self):
        self.body.sync = False
        self.body.revision = 1
        item = p.save("first", self.body)
        with patch.object(p, "fetch", return_value={"tracks": [{"title": "New", "artist": "A"}]}):
            result = p.sync_now("first", item["revision"])
        self.assertFalse(result["sync"])
        self.assertEqual(result["tracks"][0]["title"], "New")
        self.assertFalse(p.poll())

    def test_manual_sync_early_and_rate_limit(self):
        with patch.object(p, "fetch", return_value={"tracks": []}):
            p.poll()
        with patch.object(p, "fetch", side_effect=HTTPError("", 429, "", {"Retry-After":"600"}, None)) as fetch:
            item = p.sync_now("first", 2)
            self.assertTrue(item["error"])
            with self.assertRaises(p.HTTPException) as error:
                p.sync_now("first", 3)
            self.assertEqual(error.exception.status_code, 429)
            self.assertEqual(fetch.call_count, 1)
