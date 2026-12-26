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
