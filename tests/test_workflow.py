import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import app
import scrape


class LibraryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parent = Path(tmp.name).resolve()
        self.root = self.parent / "[2024]"
        self.root.mkdir()
        self.file = self.root / "曲目.FLAC"
        self.file.write_bytes(b"original")
        self.other = self.parent / "2" / "other.flac"
        self.other.parent.mkdir()
        self.other.write_bytes(b"outside")

    def test_literal_root_and_format_filter(self):
        (self.root / "unsupported.wav").touch()
        (self.root / "_未刮削成功").mkdir()
        (self.root / "_未刮削成功" / "old.mp3").touch()
        self.assertEqual(app.list_audio(str(self.root)), [str(self.file)])
        scan = app.api_scan(str(self.root))
        self.assertTrue(scan["items"][0]["error"])
        self.assertEqual(scan["items"][0]["missing"], [])

    def test_move_checks_scope_and_preserves_collisions(self):
        dest = self.root / "_未刮削成功"
        dest.mkdir()
        (dest / self.file.name).write_bytes(b"keep")
        text = self.root / "note.txt"
        text.touch()
        paths = [self.other, text, dest / self.file.name, self.file, self.root / "gone.mp3"]
        versions = {str(p): scrape.file_version(p) for p in paths if p.exists()}
        result = app.api_move_failed(str(self.root), list(map(str, paths)), versions)
        self.assertEqual(len(result["moved"]), 1)
        self.assertEqual(len(result["errors"]), 4)
        self.assertEqual((dest / self.file.name).read_bytes(), b"keep")
        self.assertEqual((dest / "曲目_1.FLAC").read_bytes(), b"original")
        self.assertEqual(self.other.read_bytes(), b"outside")
        self.assertTrue(text.exists())

    def test_symlink_is_not_an_audio_target_or_destination(self):
        try:
            (self.root / "link.flac").symlink_to(self.other)
            (self.root / "_未刮削成功").symlink_to(self.other.parent, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        self.assertEqual(app.list_audio(str(self.root)), [str(self.file)])
        result = app.api_move_failed(str(self.root), [str(self.file)], {})
        self.assertTrue(result.get("error") or result.get("errors"))
        self.assertTrue(self.file.exists())

    def test_move_checks_file_version_again(self):
        versions = {str(self.file): scrape.file_version(self.file)}
        self.file.write_bytes(b"replaced after search")
        result = app.dispatch("/api/move_failed", {"dir": str(self.root), "paths": [str(self.file)],
                                                   "versions": versions})
        self.assertFalse(result["moved"])
        self.assertEqual(len(result["errors"]), 1)
        self.assertTrue(self.file.exists())


LOCAL = dict(title="蓝色", artist="甲", album="", year="", cover=False, lyric=False, duration=215)
HIT = dict(title="蓝色", artist="甲", album="专辑", year="2024", duration=215,
           album_img="https://example.invalid/cover", source="QQ音乐", id="1")


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(Path(tmp.name).resolve(), "01.flac")
        Path(self.path).touch()
        def stub(name):
            mock = patch.object(scrape, name)
            self.addCleanup(mock.stop)
            return mock.start()
        self.read_existing = stub("read_existing")
        self.write_all = stub("write_all")
        self.search_netease = stub("search_netease")
        self.search_qq = stub("search_qq")
        self.search_migu = stub("search_migu")
        self.search_kuwo = stub("search_kuwo")
        self.fetch_lyric = stub("fetch_lyric")
        self.read_existing.return_value = LOCAL.copy()
        self.search_netease.return_value = []
        self.search_qq.return_value = [HIT]
        self.search_migu.return_value = self.search_kuwo.return_value = []
        self.fetch_lyric.return_value = ""
        self.write_all.return_value = {"written": [], "errors": {}}

    def test_completed_scope_is_not_touched(self):
        result = scrape.process_file(self.path, ("title", "artist"))
        self.assertEqual(result["status"], "skip")
        self.search_qq.assert_not_called()
        self.search_netease.assert_not_called()
        self.write_all.assert_not_called()

    def test_low_confidence_is_not_written_or_requeried(self):
        self.search_qq.return_value = [dict(HIT, duration=350)]
        self.search_migu.return_value = [dict(HIT, duration=0, source="咪咕")]
        result = scrape.process_file(self.path)
        self.assertEqual(result["status"], "review")
        self.search_qq.assert_called_once_with("蓝色 甲")
        self.search_netease.assert_called_once()
        self.fetch_lyric.assert_not_called()
        self.write_all.assert_not_called()

    def test_preview_does_not_write_or_fetch_lyrics(self):
        result = scrape.process_file(self.path, dry=True)
        self.assertEqual(result["status"], "preview")
        self.assertEqual(result["candidate"]["id"], "1")
        self.write_all.assert_not_called()
        self.fetch_lyric.assert_not_called()

    def test_filename_version_is_not_hidden_by_plain_title_tag(self):
        live = Path(self.path).rename(Path(self.path).with_name("甲 - 蓝色 (Live).flac"))
        self.assertEqual(scrape.process_file(str(live))["status"], "review")
        self.write_all.assert_not_called()

    def test_preview_does_not_offer_an_empty_patch(self):
        self.search_qq.return_value = [dict(HIT, year="")]
        self.assertEqual(scrape.process_file(self.path, ("year",), dry=True)["status"], "review")
        self.search_netease.return_value = [dict(HIT, source="网易云")]
        result = scrape.process_file(self.path, ("year",), dry=True)
        self.assertEqual(result["candidate"]["source"], "网易云")

    def test_filtered_preview_matches_only_requested_field_but_keeps_all_missing(self):
        self.search_qq.return_value = [dict(HIT, album_img="")]
        self.search_netease.return_value = [dict(HIT, source="网易云")]
        result = app.dispatch("/api/scrape", {"dir": str(Path(self.path).parent), "path": self.path,
                                              "dry": True, "field": "cover"})
        self.assertEqual(result["candidate"]["source"], "网易云")
        self.assertEqual(result["missing"], ["album", "year", "cover", "lyric"])
        self.write_all.assert_not_called()

    def test_only_a_clean_no_match_offers_move(self):
        self.search_qq.return_value = []
        self.assertTrue(scrape.process_file(self.path, dry=True)["movable"])
        self.search_qq.side_effect = TimeoutError("timeout")
        self.assertFalse(scrape.process_file(self.path, dry=True)["movable"])

    def test_lyrics_retry_only_confident_candidates(self):
        self.search_netease.return_value = [dict(HIT, id="2", duration=400),
                                            dict(HIT, id="3", source="网易云")]
        self.fetch_lyric.side_effect = ["", "测试占位"]
        self.write_all.return_value = {"written": ["lyric"], "errors": {}}
        self.read_existing.side_effect = [LOCAL, dict(LOCAL, lyric=True)]
        result = scrape.process_file(self.path, ("lyric",))
        self.assertEqual(result["status"], "ok")
        self.assertEqual([call.args[0]["id"] for call in self.fetch_lyric.call_args_list], ["1", "3"])
        self.search_qq.assert_called_once()
        self.search_netease.assert_called_once()

    def test_cover_error_is_not_success(self):
        self.write_all.return_value = {"written": [], "errors": {"cover": "bad image"}}
        result = scrape.process_file(self.path, ("cover",))
        self.assertEqual(result["status"], "fail")
        self.assertIn("bad image", result["msg"])
        self.fetch_lyric.assert_not_called()

    def test_partial_uses_saved_fields_not_just_search_result(self):
        self.write_all.return_value = {"written": ["album"], "errors": {}}
        self.read_existing.side_effect = [LOCAL, dict(LOCAL, album="专辑")]
        result = scrape.process_file(self.path, ("album", "lyric"))
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["missing"], ["lyric"])
        self.assertEqual(self.write_all.call_args.args[1], {"album": "专辑"})

    def test_manual_write_reports_remaining_missing_fields(self):
        self.write_all.return_value = {"written": ["year"], "errors": {}}
        self.read_existing.side_effect = [LOCAL, dict(LOCAL, year="2024")]
        result = app.api_apply(self.path, HIT, ["year"])
        self.assertEqual(result["status"], "partial")
        self.assertIn("album", result["missing"])
        self.assertEqual(self.write_all.call_args.args[1], {"year": "2024"})
        self.fetch_lyric.assert_not_called()

    def test_stale_preview_is_rejected(self):
        preview = scrape.process_file(self.path, dry=True)
        Path(self.path).write_bytes(b"changed")
        result = app.api_apply(self.path, preview["candidate"], ["year"],
                               version=preview["version"])
        self.assertEqual(result["status"], "fail")
        self.write_all.assert_not_called()
