import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
import scrape
from audio_tags import file_version


class ReviewApiTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / "歌名.flac"
        self.path.touch()
        self.tags = dict(title="歌名", artist="甲", album="", year="", cover=False,
                         lyric=False, duration=10)
        self.song = dict(source="网易云", id=123, title="歌名", artist="甲", duration=10,
                         year="2023", album="专辑")
        self.version = file_version(self.path)
        for module, name in ((app, "read_existing"), (scrape, "read_existing")):
            stub = patch.object(module, name, return_value=self.tags)
            stub.start()
            self.addCleanup(stub.stop)
        self.addCleanup(scrape.clear_search_cache)
        network = patch("requests.sessions.Session.request", side_effect=AssertionError("offline"))
        network.start()
        self.addCleanup(network.stop)

    def api(self, route, **values):
        return app.dispatch("/api/" + route, {"dir": str(self.root), "path": str(self.path),
                                              "version": self.version, **values})

    def test_scan_has_lightweight_metadata_and_version(self):
        item, = self.api("scan")["items"]
        self.assertEqual(item["version"], self.version)
        self.assertEqual(item["existing"], self.tags)
        self.assertNotIn("album_img", item)

    def test_source_choice_applies_to_preview_and_manual_refresh(self):
        with patch("scrape.search_qq") as qq, patch("scrape.search_netease", return_value=[self.song]) as net:
            preview = self.api("scrape", dry=True, sources=["网易云"])
            self.assertEqual(preview["candidate"]["source"], "网易云")
            self.api("candidates", sources=["网易云"])
            self.assertEqual(net.call_count, 1)
            self.api("candidates", sources=["网易云"], refresh=True)
            self.assertEqual(net.call_count, 2)
            qq.assert_not_called()

    def test_stale_queued_preview_is_not_selected_or_searched(self):
        self.path.write_bytes(b"replaced")
        with patch("app.process_file") as process:
            item = self.api("scrape", dry=True, field="year")
            self.assertEqual(item["status"], "review")
            self.assertNotIn("candidate", item)
            process.assert_not_called()

    def test_changed_during_search_discards_candidate(self):
        def lookup(keyword):
            self.path.write_bytes(b"replaced")
            return [self.song]
        with patch("scrape.search_netease", side_effect=lookup):
            item = self.api("scrape", dry=True, sources=["网易云"])
        self.assertEqual(item["status"], "review")
        self.assertNotIn("candidate", item)

    def test_lyric_preview_uses_local_duration_and_no_writes(self):
        with patch("app.fetch_lyric", return_value="[00:14]占位"), patch("app.api_apply") as save:
            result = self.api("lyric", cand=self.song)
            self.assertEqual(result["timeline"]["timed"], 1)
            self.assertIn("超过", result["timeline"]["issues"][0])
            save.assert_not_called()
        with patch("app.api_apply", return_value={}) as save:
            self.api("apply", cand=self.song, fields=["lyric"], preview_lyric=result["lyric"])
            self.assertEqual(save.call_args.kwargs["preview_lyric"], result["lyric"])

    def test_local_preview_rejects_stale_version_or_outside_path(self):
        with patch("app.local_media", return_value={"cover": "", "lyric": "占位"}) as media:
            self.assertEqual(self.api("media")["timeline"]["timed"], 0)
            self.path.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                self.api("media")
            with self.assertRaises(ValueError):
                self.api("media", path=str(self.root.parent / "other.flac"))
            media.assert_called_once()

    def test_duplicate_route_and_previews_do_not_mutate_files(self):
        with patch("app.duplicate_groups", return_value={"groups": [], "errors": []}) as groups:
            self.assertEqual(self.api("duplicates")["groups"], [])
            groups.assert_called_once_with(str(self.root))
        self.assertEqual(self.version, file_version(self.path))
