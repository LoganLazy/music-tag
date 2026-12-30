"""用离线静音样本验证撤销不会重写无关标签或覆盖外部修改。"""
import base64
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from mutagen.flac import FLAC
from mutagen.id3 import APIC, SYLT, TPE1, TXXX, USLT
from mutagen.mp3 import MP3
from mutagen.oggvorbis import OggVorbis

from audio_tags import file_version, restore_tags, snapshot_tags, write_all
import test_audio_tags
from test_audio_tags import META, picture, png


@unittest.skipUnless(shutil.which("ffmpeg"), "requires ffmpeg")
class TagSnapshotTest(unittest.TestCase):
    silent = test_audio_tags.AudioTagsTest.silent

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        mock = patch("audio_tags.requests.get")
        self.addCleanup(mock.stop)
        mock.start().return_value.__enter__.return_value.iter_content.return_value = [png()]

    def roundtrip(self, path):
        before = snapshot_tags(path)
        self.assertIsInstance(before, bytes)
        self.assertNotIn(b"private-value", before)
        self.assertEqual(len(write_all(path, META, "新词", overwrite=True)["written"]), 6)
        restore_tags(path, before, file_version(path))
        self.assertEqual(snapshot_tags(path), before)

    def test_mp3(self):
        path = self.silent(".mp3")
        tags = MP3(path).tags
        tags.add(TPE1(text=["甲", "乙"]))
        tags.add(TXXX(desc="custom", text="private-value"))
        for lang in ("chi", "eng"):
            tags.add(USLT(lang=lang, text=lang))
        tags.add(SYLT(lang="eng", type=1, format=2, text=[("line", 50)]))
        for kind in (3, 4):
            tags.add(APIC(type=kind, desc=str(kind), mime="image/png", data=png("blue")))
        tags.save(path)
        self.roundtrip(path)
        tags = MP3(path).tags
        self.assertEqual(tags["TPE1"].text, ["甲", "乙"])
        self.assertEqual(str(tags["TXXX:custom"]), "private-value")
        self.assertCountEqual([f.text for f in tags.getall("USLT")], ["chi", "eng"])
        self.assertEqual(tags["SYLT::eng"].text, [("line", 50)])
        self.assertCountEqual([(p.type, p.data) for p in tags.getall("APIC")],
                              [(3, png("blue")), (4, png("blue"))])

    def test_vorbis(self):
        for ext, kind in ((".flac", FLAC), (".ogg", OggVorbis)):
            with self.subTest(ext=ext):
                path = self.silent(ext)
                audio = kind(path)
                audio["artist"] = ["甲", "乙"]
                audio["lyrics"] = ["原词", "翻译"]
                audio["custom"] = "private-value"
                pics = [picture(t, png("blue")) for t in (4, 3)]
                encoded = [base64.b64encode(p.write()).decode() for p in pics]
                if kind is FLAC:
                    for pic in pics:
                        audio.add_picture(pic)
                else:
                    audio["metadata_block_picture"] = encoded
                audio.save()
                self.roundtrip(path)
                audio = kind(path)
                self.assertEqual(audio["artist"], ["甲", "乙"])
                self.assertEqual(audio["lyrics"], ["原词", "翻译"])
                self.assertEqual(audio["custom"], ["private-value"])
                if kind is FLAC:
                    self.assertEqual([p.write() for p in audio.pictures], [p.write() for p in pics])
                else:
                    self.assertEqual(audio["metadata_block_picture"], encoded)

    def test_no_tags(self):
        for ext, kind in ((".mp3", MP3), (".flac", FLAC)):
            with self.subTest(ext=ext):
                path = self.silent(ext)
                kind(path).delete()
                self.roundtrip(path)
                self.assertIsNone(kind(path).tags)

    def test_external_change_before_replace(self):
        path = self.silent(".flac")
        snap = snapshot_tags(path)
        write_all(path, {"title": "新"})
        save = FLAC.save

        def edit_during_save(audio):
            save(audio)
            other = FLAC(path)
            other["artist"] = "外部修改"
            save(other, padding=lambda _: 0)

        with patch.object(FLAC, "save", edit_during_save):
            with self.assertRaisesRegex(ValueError, "文件已变化"):
                restore_tags(path, snap, file_version(path))
        self.assertEqual(FLAC(path)["artist"], ["外部修改"])
        self.assertEqual(list(self.root.iterdir()), [path])

    def test_refuse_to_break_hard_link(self):
        path = self.silent(".flac")
        snap = snapshot_tags(path)
        write_all(path, {"title": "新"})
        other = self.root / "链接.flac"
        os.link(path, other)
        with self.assertRaisesRegex(ValueError, "硬链接"):
            restore_tags(path, snap, file_version(path))
        self.assertTrue(other.samefile(path))
        self.assertEqual(FLAC(path)["title"], ["新"])

    @unittest.skipUnless(os.name == "nt", "Windows named stream")
    def test_restore_keeps_ntfs_stream(self):
        path = self.silent(".mp3")
        stream = Path(str(path) + ":test-info")
        try:
            stream.write_bytes(b"preserved")
        except OSError as exc:
            self.skipTest(str(exc))
        self.roundtrip(path)
        self.assertEqual(stream.read_bytes(), b"preserved")

    def test_refuse_unsafe_restore(self):
        path = self.silent(".flac")
        stale, snap = file_version(path), snapshot_tags(path)
        write_all(path, {"title": "新"})
        current, data = file_version(path), path.read_bytes()
        other = self.root / "other.flac"
        shutil.copyfile(path, other)
        for target, snapshot, version in [(path, snap, stale), (path, snap[:-1], current),
                                          (other, snap, file_version(other))]:
            with self.assertRaises(ValueError):
                restore_tags(target, snapshot, version)
            self.assertEqual(target.read_bytes(), data)
        with patch.object(FLAC, "save", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                restore_tags(path, snap, current)
        with patch.object(FLAC, "save"):
            with self.assertRaises(ValueError):
                restore_tags(path, snap, current)
        path.chmod(0o444)
        try:
            with self.assertRaises(PermissionError):
                restore_tags(path, snap, current)
        finally:
            path.chmod(0o644)
        self.assertEqual(path.read_bytes(), data)
        self.assertCountEqual(self.root.iterdir(), [path, other])
