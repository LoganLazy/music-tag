import unittest

from matching import assess


SONG = dict(title="夜曲", artist="周杰伦", album="十一月的萧邦", duration=226)


class MatchingTests(unittest.TestCase):
    def test_score_weights(self):
        for changes, score in [
            ({}, 100), ({"album": ""}, 90), ({"duration": None}, 75),
            ({"artist": "其他人"}, 70), ({"title": "夜的第七章"}, 65),
        ]:
            with self.subTest(changes=changes):
                result = assess(SONG, dict(SONG, **changes))
                self.assertEqual(set(result), {"score", "confident", "reason"})
                self.assertIs(type(result["score"]), int)
                self.assertEqual(result["score"], score)
                self.assertRegex(result["reason"], r"[\u4e00-\u9fff]")
                self.assertIs(result["confident"], score >= 90)

    def test_filename_without_artist_or_album(self):
        local = {"title": "  Ｍy   Song ", "duration": 223}
        candidate = dict(SONG, title="my song")
        self.assertTrue(assess(local, candidate)["confident"])
        self.assertFalse(assess(local, dict(candidate, title="my song 2"))["confident"])

    def test_known_artist_requires_confirmation(self):
        for artist in ("", "周杰", "周杰伦 / 其他人"):
            with self.subTest(artist=artist):
                self.assertFalse(assess(SONG, dict(SONG, artist=artist))["confident"])

    def test_insufficient_title(self):
        for title in ("", " --- ", "０１", "1-02", "Track 03", "音轨01", "未知歌曲",
                      "Untitled", "01 (Live)", "Track 02 伴奏版", "Unknown Song"):
            with self.subTest(title=title):
                track = dict(SONG, title=title)
                self.assertFalse(assess(track, track)["confident"])

    def test_duration_required_on_both_sides(self):
        for duration in (None, 0, -1, float("inf"), float("nan"), 222.99, 229.01, 326):
            with self.subTest(duration=duration):
                other = dict(SONG, duration=duration)
                self.assertFalse(assess(SONG, other)["confident"])
                self.assertFalse(assess(other, SONG)["confident"])
        self.assertTrue(assess(SONG, dict(SONG, duration=229))["confident"])

    def test_version_conflicts_in_either_direction(self):
        for field in ("title", "album"):
            for version in ("Live", "演唱会", "Remix", "DJ版", "伴奏", "翻唱", "粤语版"):
                with self.subTest(field=field, version=version):
                    other = {**SONG, field: f"{SONG[field]} ({version})"}
                    self.assertFalse(assess(SONG, other)["confident"])
                    self.assertFalse(assess(other, SONG)["confident"])
        self.assertFalse(assess(dict(SONG, album="国语版"), dict(SONG, album="粤语版"))["confident"])

    def test_same_version_and_unrelated_album_difference(self):
        local = dict(SONG, title="夜曲 (Live)")
        other = dict(SONG, title="夜曲 （LIVE）", album="精选集")
        self.assertTrue(assess(local, other)["confident"])
