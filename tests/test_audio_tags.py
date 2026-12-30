"""Offline tag round trips on one-second silent ffmpeg fixtures."""
import base64
from io import BytesIO
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, SYLT, TXXX, USLT
from mutagen.mp3 import MP3
from mutagen.oggvorbis import OggVorbis
from PIL import Image
import requests

from audio_tags import FIELDS, SUPPORTED_EXTS, read_existing, write_all


META = dict(title="标题", artist="艺人", album="专辑", year="2024",
            album_img="https://example.invalid/cover.jpg")


def png(color="red", size=8):
    out = BytesIO()
    Image.new("RGB", (size, size), color).save(out, "PNG", compress_level=0)
    return out.getvalue()


def picture(kind, data):
    pic = Picture()
    pic.type, pic.mime, pic.data = kind, "image/png", data
    return pic


def ogg_pictures(path):
    return [Picture(base64.b64decode(s)) for s in OggVorbis(path)["metadata_block_picture"]]


@unittest.skipUnless(shutil.which("ffmpeg"), "requires ffmpeg")
class AudioTagsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        mock = patch("audio_tags.requests.get")
        self.get = mock.start()
        self.addCleanup(mock.stop)
        self.response = self.get.return_value.__enter__.return_value
        self.response.iter_content.return_value = [png()]

    def silent(self, ext, codec=None):
        path = self.root / ("静音" + ext)
        codec = codec or {".mp3": "libmp3lame", ".flac": "flac", ".ogg": "libvorbis"}[ext]
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc",
                        "-t", "1", "-c:a", codec, path], check=True)
        return path

    def test_roundtrip_and_skip(self):
        self.assertEqual(SUPPORTED_EXTS, {".mp3", ".flac", ".ogg"})
        fields = ["title", "artist", "album", "year", "cover", "lyric"]
        self.assertEqual(list(FIELDS), fields)
        for ext, kind in [(".mp3", MP3), (".flac", FLAC), (".ogg", OggVorbis)]:
            with self.subTest(ext=ext):
                path = self.silent(ext)
                if ext == ".mp3":
                    MP3(path).delete()
                    self.assertIsNone(MP3(path).tags)
                self.assertEqual(read_existing(path), dict(title="", artist="", album="", year="",
                                                           cover=False, lyric=False, duration=1))
                self.assertEqual(write_all(path, META, "歌词"), {"written": fields, "errors": {}})
                self.assertEqual(read_existing(path), dict(title="标题", artist="艺人", album="专辑",
                                                           year="2024", cover=True, lyric=True, duration=1))
                self.get.reset_mock()
                with patch.object(kind, "save") as save:
                    self.assertEqual(write_all(path, dict(META, title="其他"), "其他"),
                                     {"written": [], "errors": {}})
                    save.assert_not_called()
                    self.get.assert_not_called()

    def test_mp3_frame_protection(self):
        path = self.silent(".mp3")
        audio = MP3(path)
        audio.tags.add(APIC(type=4, desc="", mime="image/png", data=png("blue")))
        audio.tags.add(TXXX(desc="custom", text="keep"))
        audio.tags.add(SYLT(lang="eng", type=1, format=2, text=[("line", 50)]))
        audio.save()
        self.assertEqual(write_all(path, META, "歌词")["written"], list(FIELDS[:-1]))
        audio = MP3(path)
        audio.tags.add(USLT(lang="eng", text="keep"))
        audio.save()
        self.response.iter_content.return_value = [png("green")]
        result = write_all(path, dict(title="改", album=" ", album_img=META["album_img"]),
                           "新词", overwrite=True)
        self.assertEqual(result["written"], ["title", "cover", "lyric"])
        tags = MP3(path).tags
        self.assertEqual(str(tags["TIT2"]), "改")
        self.assertEqual(str(tags["TALB"]), "专辑")
        self.assertEqual(str(tags["TXXX:custom"]), "keep")
        self.assertEqual(tags["USLT::eng"].text, "keep")
        self.assertEqual(tags["USLT::chi"].text, "新词")
        self.assertEqual(tags["SYLT::eng"].text, [("line", 50)])
        self.assertCountEqual([(p.type, p.data) for p in tags.getall("APIC")],
                              [(4, png("blue")), (3, png("green"))])

    def test_vorbis_preserves_back_and_other_tags(self):
        for ext, kind in [(".flac", FLAC), (".ogg", OggVorbis)]:
            with self.subTest(ext=ext):
                path = self.silent(ext)
                audio = kind(path)
                audio["artist"] = [" ", "保留"]
                audio["year"] = "2001"
                audio["unsyncedlyrics"] = "原词"
                back = picture(4, png("blue"))
                if ext == ".ogg":
                    audio["metadata_block_picture"] = base64.b64encode(back.write()).decode()
                else:
                    audio.add_picture(back)
                audio.save()
                self.assertEqual(write_all(path, META, "替换")["written"], ["title", "album", "cover"])
                self.assertEqual(read_existing(path)["year"], "2001")
                self.response.iter_content.return_value = [png("green")]
                write_all(path, {"album_img": META["album_img"]}, overwrite=True)
                audio = kind(path)
                self.assertEqual(audio["artist"], [" ", "保留"])
                self.assertEqual(audio["unsyncedlyrics"], ["原词"])
                pics = ogg_pictures(path) if ext == ".ogg" else audio.pictures
                self.assertCountEqual([(p.type, p.data, p.mime) for p in pics],
                                      [(4, png("blue"), "image/png"), (3, png("green"), "image/png")])

    def test_image_failure_and_compression(self):
        path = self.silent(".flac")
        audio = FLAC(path)
        audio.add_picture(picture(0, png()))
        audio.save()
        self.assertTrue(read_existing(path)["cover"])
        self.response.iter_content.return_value = [b"<html>oops</html>"]
        result = write_all(path, META, "词", overwrite=True)
        self.assertEqual(result["written"], ["title", "artist", "album", "year", "lyric"])
        self.assertTrue(result["errors"]["cover"])
        self.assertEqual(FLAC(path).pictures[0].data, png())
        self.response.iter_content.return_value = [png(size=1200)]
        write_all(path, META, overwrite=True)
        pic = next(p for p in FLAC(path).pictures if p.type == 3)
        self.assertEqual(pic.mime, "image/jpeg")
        self.assertLess(len(pic.data), 2 * 1024 * 1024)
        self.assertEqual(Image.open(BytesIO(pic.data)).format, "JPEG")
        self.get.side_effect = requests.Timeout("timeout")
        self.assertIn("timeout", write_all(path, META, overwrite=True)["errors"]["cover"])
        self.assertEqual(FLAC(path).pictures[-1].data, pic.data)

    def test_download_bound_and_save_error(self):
        path = self.silent(".mp3")
        self.response.iter_content.return_value = [b"x" * 65536] * 257
        with patch.object(MP3, "save", side_effect=OSError("disk full")) as save:
            result = write_all(path, {"album_img": META["album_img"]})
            self.assertEqual(result["written"], [])
            self.assertIn("16 MiB", result["errors"]["cover"])
            save.assert_not_called()
            with self.assertRaisesRegex(OSError, "disk full"):
                write_all(path, {"artist": "歌手"})

    def test_external_edit_during_cover_download_is_preserved(self):
        path = self.silent(".flac")
        def edit_while_downloading(size):
            other = FLAC(path)
            other["album"] = "外部修改"
            other.save()
            return [png()]
        self.response.iter_content.side_effect = edit_while_downloading
        with self.assertRaisesRegex(ValueError, "文件已变化"):
            write_all(path, META)
        self.assertEqual(read_existing(path)["album"], "外部修改")
        self.assertFalse(read_existing(path)["cover"])

    def test_explicit_front_takes_precedence_over_unclassified_picture(self):
        path = self.silent(".flac")
        audio = FLAC(path)
        audio.add_picture(picture(0, png("blue")))
        audio.add_picture(picture(3, png("green")))
        audio.save()
        write_all(path, META, overwrite=True)
        self.assertCountEqual([(p.type, p.data) for p in FLAC(path).pictures],
                              [(0, png("blue")), (3, png())])

    def test_reject_unreadable_and_unsupported(self):
        bad = self.root / "broken.mp3"
        bad.write_bytes(b"not audio")
        renamed = self.silent(".flac").rename(self.root / "other.wav")
        for path in [bad, renamed, self.silent(".ogg", "libopus")]:
            with self.subTest(path=path):
                before = path.read_bytes()
                with self.assertRaises(Exception):
                    read_existing(path)
                with self.assertRaises(Exception):
                    write_all(path, META)
                self.assertEqual(path.read_bytes(), before)
        self.get.assert_not_called()
