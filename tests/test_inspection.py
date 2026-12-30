"""只使用临时静音样本和模拟文本。"""
import base64
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, SYLT, USLT
from mutagen.mp3 import MP3
from mutagen.oggvorbis import OggVorbis
from PIL import Image

import inspection
from audio_tags import write_all


class TimelineTest(unittest.TestCase):
    def test_repeat_and_translation(self):
        text = "[ar:甲]\n[0:01.2][01:02:123]甲\n[00:01.20]乙\n[00:04]丙"
        self.assertEqual(inspection.check_timeline(text, 65), {"timed": 4, "issues": []})

    def test_line_numbers(self):
        result = inspection.check_timeline("[ti:甲]\n[00:05][00:20]甲\n[00:03]乙\n[00:60]丙", 10)
        self.assertEqual(result["timed"], 4)
        for line, reason in [(2, "时长"), (3, "倒退"), (4, "秒")]:
            self.assertTrue(any(f"第{line}行" in s and reason in s for s in result["issues"]), result)

    def test_plain_and_unknown_duration(self):
        self.assertTrue(inspection.check_timeline("[ti:甲]\n乙", 0)["issues"])
        self.assertEqual(inspection.check_timeline("[01:05.123]甲", None)["issues"], [])
        self.assertIn("倒退", inspection.check_timeline("[00:05][00:02]甲", 8)["issues"][0])


@unittest.skipUnless(shutil.which("ffmpeg"), "requires ffmpeg")
class InspectionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        data = BytesIO()
        Image.new("RGB", (8, 8), "red").save(data, "PNG")
        self.png = data.getvalue()

    def silent(self, name, duration=1):
        path = self.root / name
        codec = {".flac": "flac", ".ogg": "libvorbis", ".mp3": "libmp3lame"}[path.suffix]
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc",
                        "-t", str(duration), "-c:a", codec, path], check=True)
        return path

    def test_exact_possible_and_errors(self):
        a = self.silent("a.flac")
        write_all(a, dict(title="Ｔest   甲", artist="Ａ"))
        b = self.root / "b.flac"
        shutil.copy(a, b)
        c = self.silent("c.mp3", 3)
        write_all(c, dict(title="test 甲", artist="a"))
        d = self.silent("d.ogg", 6)
        write_all(d, dict(title="test 甲", artist="a"))
        live = shutil.copy(a, self.root / "e.flac")
        write_all(live, dict(album="演唱会"))
        bad = self.root / "bad.ogg"
        bad.write_bytes(b"bad")
        skip = self.root / "_未刮削成功"
        skip.mkdir()
        shutil.copy(a, skip)
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        result = inspection.duplicate_groups(self.root)
        self.assertEqual(result["groups"], [
            {"kind": "exact", "paths": [str(a), str(b)]},
            {"kind": "possible", "paths": [str(a), str(c)]},
        ])
        self.assertEqual([e["path"] for e in result["errors"]], [str(bad)])
        self.assertTrue(result["errors"][0]["msg"])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_same_size_different_tail_and_placeholder_tags(self):
        a = self.silent("a.flac")
        with a.open("ab") as stream:
            stream.write(bytes(2 * 1024 * 1024))
        b = self.root / "b.flac"
        shutil.copy(a, b)
        with b.open("r+b") as stream:
            stream.seek(-1, 2)
            stream.write(b"x")
        for title, artist in [("", "甲"), ("Track 01", "甲"), ("甲", ""), ("甲", "未知艺术家"),
                              ("甲", "Unknown Artist"), ("甲", "---")]:
            for p in [a, b]:
                audio = FLAC(p)
                audio["title"], audio["artist"] = title, artist
                audio.save()
            self.assertEqual(a.stat().st_size, b.stat().st_size)
            with patch.object(Path, "read_bytes", side_effect=AssertionError):
                self.assertEqual(inspection.duplicate_groups(self.root), {"groups": [], "errors": []})

    def test_distinct_collaborators(self):
        a = self.silent("a.flac")
        b = self.root / "b.flac"
        shutil.copy(a, b)
        for path, guest in [(a, "乙"), (b, "丙")]:
            audio = FLAC(path)
            audio["title"], audio["artist"] = "测试", ["甲", guest]
            audio.save()
        self.assertEqual(inspection.duplicate_groups(self.root), {"groups": [], "errors": []})

    def test_preview(self):
        lyric = "  [00:01]甲\r\n乙  "
        pic = Picture()
        pic.type, pic.mime, pic.data = 3, "image/jpeg", self.png
        for name, kind in [("a.flac", FLAC), ("b.mp3", MP3), ("c.ogg", OggVorbis)]:
            with self.subTest(name=name):
                path = self.silent(name)
                self.assertEqual(inspection.local_media(path), {"cover": "", "lyric": ""})
                audio = kind(path)
                if kind is MP3:
                    audio.tags.add(USLT(text=lyric))
                    audio.tags.add(APIC(type=3, mime=pic.mime, data=pic.data))
                else:
                    audio["unsyncedlyrics"] = lyric
                    if kind is FLAC:
                        audio.add_picture(pic)
                    else:
                        audio["metadata_block_picture"] = base64.b64encode(pic.write()).decode()
                audio.save()
                uri = "data:image/png;base64," + base64.b64encode(self.png).decode()
                self.assertEqual(inspection.local_media(path), {"cover": uri, "lyric": lyric})

    def test_corrupt_and_oversized_cover(self):
        path = self.silent("a.ogg")
        audio = OggVorbis(path)
        audio["lyrics"] = "甲"
        pic = Picture()
        pic.type, pic.mime = 3, "image/png"
        for data in [None, self.png[:45], self.png[:-12], self.png + bytes(2 * 1024 * 1024)]:
            pic.data = data or b""
            audio["metadata_block_picture"] = base64.b64encode(pic.write()).decode() if data else "!"
            audio.save()
            self.assertEqual(inspection.local_media(path), {"cover": "", "lyric": "甲"})

    def test_sylt_and_back_cover(self):
        path = self.silent("a.mp3")
        audio = MP3(path)
        audio.tags.add(SYLT(type=1, format=2, text=[("甲", 100), ("乙", 200)]))
        audio.tags.add(APIC(type=4, mime="image/png", data=self.png))
        audio.save()
        self.assertEqual(inspection.local_media(path), {"cover": "", "lyric": "甲乙"})
