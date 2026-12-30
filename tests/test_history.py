"""在临时音乐库中实际写入、隔离和撤销，不调用第三方服务。"""
import io
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from uuid import uuid4

import app
import cli
import history
from audio_tags import file_version, read_existing
from library import FAILED_DIR_NAME


class HistoryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "[音乐]"
        self.original = self.root / "专辑" / "甲 - 蓝色.flac"
        self.original.parent.mkdir(parents=True)
        self.db = self.base / "test.sqlite3"
        journal = patch.object(history, "DB_PATH", self.db)
        journal.start()
        self.addCleanup(journal.stop)

    def dispatch(self, route, **data):
        return app.dispatch("/api/" + route, {"dir": str(self.root), **data})

    def entries(self):
        return self.dispatch("history")["entries"]

    def isolate(self, *paths):
        return self.dispatch("move_failed", paths=list(map(str, paths)),
                             versions={str(p): file_version(p) for p in paths})

    def test_read_only_history_does_not_create_storage(self):
        self.assertEqual(self.entries(), [])
        self.assertFalse(self.db.exists())

    def test_move_undo_partial_and_retry(self):
        other = self.root / self.original.name
        self.original.write_bytes(b"one")
        other.write_bytes(b"two")
        result = self.isolate(self.original, other)
        self.assertEqual(len(result["moved"]), 2)
        rows = self.entries()
        self.assertEqual(len({r["batch"] for r in rows}), 1)
        self.assertEqual({r["target"] for r in rows},
                         {f"{FAILED_DIR_NAME}/甲 - 蓝色.flac", f"{FAILED_DIR_NAME}/甲 - 蓝色_1.flac"})
        self.original.write_bytes(b"new")
        result = self.dispatch("undo", ids=[r["id"] for r in rows])
        self.assertEqual(len(result["restored"]), 1)
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(self.original.read_bytes(), b"new")
        self.assertEqual(other.read_bytes(), b"two")
        self.original.unlink()
        pending, = [r for r in self.entries() if not r["undone"]]
        self.dispatch("undo", ids=[pending["id"]])
        self.assertEqual(self.original.read_bytes(), b"one")
        self.assertTrue(all(r["undone"] for r in self.entries()))
        self.assertFalse(self.dispatch("undo", ids=[pending["id"]])["restored"])

    def test_move_undo_rejects_changed_file_and_wrong_root(self):
        self.original.write_bytes(b"one")
        result = self.isolate(self.original)
        target = Path(result["moved"][0]["target"])
        ids = [self.entries()[0]["id"]]
        other = self.base / "other"
        other.mkdir()
        self.assertFalse(self.dispatch("undo", dir=str(other), ids=ids)["restored"])
        target.write_bytes(b"external")
        self.assertTrue(self.dispatch("undo", ids=ids)["errors"])
        self.assertEqual(target.read_bytes(), b"external")
        self.assertFalse(self.original.exists())

    def test_move_undo_rejects_replaced_parent(self):
        self.original.write_bytes(b"one")
        self.isolate(self.original)
        self.original.parent.rmdir()
        try:
            self.original.parent.symlink_to(self.base, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        result = self.dispatch("undo", ids=[self.entries()[0]["id"]])
        self.assertTrue(result["errors"])
        self.assertFalse((self.base / self.original.name).exists())

    def silent(self, path):
        if not shutil.which("ffmpeg"):
            self.skipTest("requires ffmpeg")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc",
                        "-t", "1", path], check=True)

    def save(self, title, batch=None, path=None):
        path = path or self.original
        return self.dispatch("apply", path=str(path), fields=["title"], overwrite=True,
                             cand=dict(title=title, artist="甲", source="测试"),
                             batch=batch, version=file_version(path))

    def test_tag_undo_relinks_previous_write_but_not_external_edit(self):
        self.silent(self.original)
        self.assertEqual(self.save("第一版")["status"], "partial")
        self.save("第二版")
        self.isolate(self.original)
        move, second, first = self.entries()
        self.assertNotIn("snapshot", first)
        self.assertEqual(first["fields"], ["title"])
        self.assertTrue(self.dispatch("undo", ids=[first["id"]])["errors"])
        self.dispatch("undo", ids=[move["id"]])
        self.dispatch("undo", ids=[second["id"]])
        self.assertEqual(read_existing(self.original)["title"], "第一版")
        self.dispatch("undo", ids=[first["id"]])
        self.assertEqual(read_existing(self.original)["title"], "")

        self.save("已保存")
        from mutagen.flac import FLAC
        audio = FLAC(self.original)
        audio["title"] = "外部修改"
        audio.save()
        self.save("临时修改")
        third, fourth = self.entries()[:2]
        self.dispatch("undo", ids=[third["id"]])
        self.assertTrue(self.dispatch("undo", ids=[fourth["id"]])["errors"])
        self.assertEqual(read_existing(self.original)["title"], "外部修改")

    def test_batch_single_song_undo_and_recorded_fields(self):
        batch = str(uuid4())
        other = self.root / "乙.flac"
        self.silent(self.original)
        self.silent(other)
        self.save("甲", batch)
        self.save("乙", batch, other)
        rows = self.entries()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["batch"], rows[1]["batch"])
        self.dispatch("undo", ids=[rows[0]["id"]])
        self.assertEqual(read_existing(other)["title"], "")
        self.assertEqual(read_existing(self.original)["title"], "甲")

    def test_nested_root_has_its_own_history_but_shares_version_chain(self):
        self.silent(self.original)
        self.save("第一版")
        first, = self.entries()
        self.dispatch("apply", dir=str(self.original.parent), path=str(self.original), fields=["title"],
                      overwrite=True, cand=dict(title="第二版", artist="甲", source="测试"),
                      version=file_version(self.original))
        second, = history.entries(self.original.parent)
        self.assertEqual(self.entries(), [first])
        history.undo(self.original.parent, [second["id"]])
        result = history.undo(self.root, [first["id"]])
        self.assertFalse(result["errors"])
        self.assertEqual(read_existing(self.original)["title"], "")

    def test_interrupted_save_is_visible_but_not_automatically_reversed(self):
        self.silent(self.original)
        batch = history.ChangeBatch(self.root)
        with self.assertRaises(KeyboardInterrupt):
            with batch.record(self.original, file_version(self.original), ["title"]):
                from audio_tags import write_all
                write_all(self.original, {"title": "中断前写入"})
                raise KeyboardInterrupt
        item, = self.entries()
        self.assertTrue(item["pending"])
        self.assertTrue(history.undo(self.root, [item["id"]])["errors"])
        self.assertEqual(read_existing(self.original)["title"], "中断前写入")

    def test_interrupted_restore_cannot_be_repeated_silently(self):
        self.silent(self.original)
        self.save("已保存")
        ids = [self.entries()[0]["id"]]
        restore = history.restore_tags

        def interrupt(*args):
            restore(*args)
            raise KeyboardInterrupt

        with patch.object(history, "restore_tags", interrupt), self.assertRaises(KeyboardInterrupt):
            history.undo(self.root, ids)
        self.assertTrue(self.entries()[0]["pending"])
        self.assertTrue(history.undo(self.root, ids)["errors"])
        self.assertEqual(read_existing(self.original)["title"], "")

    def test_failed_backup_refuses_to_write_and_no_change_has_no_history(self):
        self.silent(self.original)
        original = self.original.read_bytes()
        result = self.dispatch("apply", path=str(self.original), fields=["year"],
                               cand=dict(year="", title="甲", artist="乙", source="测试"),
                               version=file_version(self.original))
        self.assertEqual(result["status"], "fail")
        self.assertEqual(self.entries(), [])
        with patch.object(history, "DB_PATH", self.base / "absent" / "x.sqlite3"):
            self.assertEqual(self.save("拒绝")["status"], "fail")
        self.assertEqual(self.original.read_bytes(), original)

    def test_cli_and_web_share_the_same_journal(self):
        self.silent(self.original)
        hit = dict(title="蓝色", artist="甲", source="测试", duration=1)
        with patch("scrape.search_qq", return_value=[hit]), redirect_stdout(io.StringIO()):
            with patch("sys.argv", ["batch_scrape.py", str(self.root), "--dry"]):
                cli.run("测试", ("title",))
            self.assertFalse(self.db.exists())
            with patch("sys.argv", ["batch_scrape.py", str(self.root)]):
                cli.run("测试", ("title",))
            self.assertEqual(read_existing(self.original)["title"], "蓝色")
            self.assertEqual(len(self.entries()), 1)
            with patch("sys.argv", ["history.py", str(self.root), "--undo-last"]):
                history.main()
        self.assertTrue(self.entries()[0]["undone"])
        self.assertEqual(read_existing(self.original)["title"], "")
