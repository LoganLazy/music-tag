"""离线运行原脚本入口，隔离网络、标签写入和报告目录。"""
import io
import json
import runpy
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import ANY, Mock, patch

from audio_tags import FIELDS


def result(status, missing=()):
    return {"status": status, "msg": "处理详情", "missing": list(missing)}


class CliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name).resolve()
        self.root = self.out / "[2024]"
        self.root.mkdir()
        self.song = self.root / "歌.ogg"
        self.song.touch()
        self.manifest = self.out / "fill_all_failed.json"
        self.process = Mock(return_value=result("skip"))
        self.library = Mock()
        self.library.list_audio.return_value = [str(self.song)]
        self.library.checked_path.side_effect = lambda root, path: str(path)
        modules = patch.dict(sys.modules, library=self.library, scrape=Mock(process_file=self.process))
        modules.start()
        self.addCleanup(modules.stop)
        sys.modules.pop("cli", None)
        import cli
        output = patch.object(cli, "OUTPUT_DIR", self.out)
        output.start()
        self.addCleanup(output.stop)

    def invoke(self, script, *args):
        out = io.StringIO()
        with patch.object(sys, "argv", [script, *map(str, args)]), redirect_stdout(out), redirect_stderr(out):
            runpy.run_module(script, run_name="__main__")
        return out.getvalue()

    def test_scope_and_dry_run(self):
        self.process.return_value = result("preview")
        for name, fields in {
            "batch_scrape": ("title", "artist", "album", "year", "cover"),
            "fill_all": FIELDS, "add_cover": ("cover",),
            "add_cover_lyric": ("cover", "lyric"), "fill_lyric": ("lyric",),
        }.items():
            with self.subTest(name=name):
                text = self.invoke(name, self.root, "--dry")
                self.library.list_audio.assert_called_once_with(str(self.root))
                self.process.assert_called_once_with(str(self.song), fields, dry=True, keyword=None, journal=ANY)
                self.assertIn("预览 1", text)
                self.library.reset_mock()
                self.process.reset_mock()
        self.assertEqual(list(self.out.iterdir()), [self.root])

    def test_single_file_requires_validation(self):
        self.invoke("add_cover", self.song)
        self.library.checked_path.assert_called_once_with(str(self.root), str(self.song))
        self.process.reset_mock()
        self.library.checked_path.side_effect = ValueError("不支持")
        with self.assertRaises(SystemExit):
            self.invoke("add_cover_lyric", self.root / "坏.wav")
        self.process.assert_not_called()

    def test_fill_and_retry(self):
        names = ["完成", "跳过", "部分", "失败", "G_E_M_,乙 - 歌 (Live)_H"]
        self.library.list_audio.return_value = [str(self.root / (n + ".mp3")) for n in names]
        self.process.side_effect = [result("ok"), result("skip"), result("partial", ["cover"]),
                                    result("fail"), result("review")]
        text = self.invoke("fill_all", self.root)
        for label in ("完成", "跳过", "部分", "失败", "待确认"):
            self.assertIn(label + " 1", text)
        self.assertIn("cover", (self.out / "fill_all.log").read_text(encoding="utf-8"))
        data = json.loads(self.manifest.read_text(encoding="utf-8"))
        self.assertEqual(data["files"], [n + ".mp3" for n in names[2:]])
        self.process.reset_mock(side_effect=True)
        self.invoke("retry_failed", self.root, "--dry")
        self.assertEqual(self.process.call_count, 3)
        self.process.assert_called_with(self.library.list_audio.return_value[-1], FIELDS,
                                        dry=True, keyword="歌 (Live) G.E.M.", journal=ANY)

    def test_retry_validates_entire_manifest_before_processing(self):
        custom = self.out / "重试.json"
        root = str(self.root)
        for origin, entry in [(root, "../越界.mp3"), (root, str(self.song)), (root, None),
                              (str(self.out), "歌.ogg"), (root, "_未刮削成功/隔离.mp3"),
                              (root, "坏.wav")]:
            with self.subTest(entry=entry):
                custom.write_text(json.dumps({"root": origin, "files": ["歌.ogg", entry]}), encoding="utf-8")
                self.library.checked_path.side_effect = [str(self.song), ValueError("拒绝")]
                with self.assertRaises(SystemExit):
                    self.invoke("retry_failed", self.root, custom)
                self.process.assert_not_called()
                if entry not in ("_未刮削成功/隔离.mp3", "坏.wav"):
                    self.assertLessEqual(self.library.checked_path.call_count, 1)
                self.library.reset_mock()

    def test_audit_excludes_unreadable_from_coverage(self):
        self.library.list_audio.return_value.append(str(self.root / "坏.mp3"))
        with patch("audio_tags.read_existing", side_effect=[dict.fromkeys(FIELDS, True), ValueError("损坏")]):
            text = self.invoke("audit", self.root, "--dry")
        self.assertIn("读取失败 1", text)
        self.assertIn("有缺失 0", text)
        self.assertIn("1/1", text)
        self.assertIn("坏.mp3", text)
        self.assertFalse((self.out / "audit_report.txt").exists())
