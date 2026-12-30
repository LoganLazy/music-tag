from concurrent.futures import Future, ThreadPoolExecutor
from threading import Barrier, Event, current_thread
import unittest
from unittest.mock import patch

import scrape
from search_cache import SearchCache


LOCAL = dict(title="蓝色", artist="甲", album="专辑", year="", lyric=False, cover=False, duration=210)
HIT = dict(LOCAL, source="QQ音乐", id="1", year="2024")


class SearchTest(unittest.TestCase):
    def setUp(self):
        def stub(name):
            mock = patch.object(scrape, name)
            self.addCleanup(mock.stop)
            return mock.start()
        self.search_qq = stub("search_qq")
        self.search_netease = stub("search_netease")
        self.search_migu = stub("search_migu")
        self.search_kuwo = stub("search_kuwo")
        self.file_version = stub("file_version")
        self.read_existing = stub("read_existing")
        self.write_all = stub("write_all")
        self.fetch_lyric = stub("fetch_lyric")
        self.file_version.return_value = "v1"
        self.read_existing.return_value = LOCAL
        self.search_qq.return_value = [HIT.copy()]
        self.search_netease.return_value = [dict(HIT, source="网易云", id="2")]
        self.search_migu.return_value = self.search_kuwo.return_value = []
        scrape.clear_search_cache()
        self.addCleanup(scrape.clear_search_cache)

    def test_source_validation(self):
        expected = ["QQ音乐", "网易云", "咪咕", "酷我"]
        self.assertEqual(scrape.SOURCES, expected)
        self.assertEqual(scrape.validate_sources(None), expected)
        self.assertEqual(scrape.validate_sources(["酷我", "网易云"]), ["酷我", "网易云"])
        for bad in ([], ["网易云", "网易云"], ["未知"], [None], [[]], "QQ音乐", {}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                scrape.process_file("01.flac", ("year",), sources=bad)
            with self.assertRaises(ValueError):
                scrape.candidates("01.flac", LOCAL, sources=bad)
        self.file_version.assert_not_called()

    def test_auto_order_disable_and_refresh(self):
        def preview(**kwargs):
            return scrape.process_file("01.flac", ("year",), dry=True, **kwargs)["candidate"]
        order = ["网易云", "QQ音乐"]
        self.assertEqual(preview(sources=order)["id"], "2")
        self.search_qq.assert_not_called()
        self.search_netease.return_value = [dict(HIT, source="网易云", id="3")]
        self.assertEqual(preview(sources=order, refresh=True)["id"], "3")
        self.assertEqual(preview(sources=order)["id"], "3")
        self.assertEqual(preview()["id"], "1")
        self.assertEqual(self.search_netease.call_count, 2)
        self.search_migu.assert_not_called()
        self.search_kuwo.assert_not_called()

    def test_manual_parallel_rank_and_errors(self):
        barrier = Barrier(4, timeout=3)
        def respond(source):
            barrier.wait()
            if source in ("咪咕", "酷我"):
                raise TimeoutError(source)
            return [dict(HIT, source=source), dict(HIT, source=source, duration=300)]
        for name, mock in (("QQ音乐", self.search_qq), ("网易云", self.search_netease),
                           ("咪咕", self.search_migu), ("酷我", self.search_kuwo)):
            mock.side_effect = lambda key, name=name: respond(name)
        result = scrape.candidates("01.flac", LOCAL, manual=True,
                                   sources=["酷我", "网易云", "咪咕", "QQ音乐"])
        self.assertEqual(result["errors"], ["酷我: 酷我", "咪咕: 咪咕"])
        self.assertEqual([s["source"] for s in result["candidates"]],
                         ["网易云", "QQ音乐", "网易云", "QQ音乐"])

    def test_default_cache_does_not_share_local_decisions(self):
        first = scrape.process_file("01.flac", ("year",), dry=True)
        first["candidate"]["title"] = "changed"
        result = scrape.candidates("蓝色 (Live).flac", LOCAL, manual=True)
        self.assertFalse(result["candidates"][0]["confident"])
        self.assertEqual(result["candidates"][0]["title"], "蓝色")
        self.search_qq.assert_called_once_with("蓝色 甲")
        self.assertEqual(scrape.process_file("01.flac", ("year",), dry=True)["status"], "preview")

    def test_lyrics_fallback_obeys_order_even_with_lower_score(self):
        self.search_netease.return_value = [dict(HIT, source="网易云", album="不同", id="2")]
        self.fetch_lyric.side_effect = ["", "占位"]
        self.write_all.return_value = {"written": ["lyric"], "errors": {}}
        self.read_existing.side_effect = [LOCAL, dict(LOCAL, lyric=True)]
        result = scrape.process_file("01.flac", ("lyric",), sources=["网易云", "QQ音乐"])
        self.assertEqual(result["status"], "ok")
        self.assertEqual([c.args[0]["id"] for c in self.fetch_lyric.call_args_list], ["2", "1"])

    def test_manual_lyrics_use_exact_preview_only_when_selected(self):
        self.fetch_lyric.return_value = "重新获取"
        self.write_all.return_value = {"written": [], "errors": {}}
        for field, preview, expected in (("lyric", " 预览\n", " 预览\n"), ("lyric", "", ""),
                                         ("year", "预览", ""), ("lyric", None, "重新获取")):
            with self.subTest(field=field, preview=preview):
                scrape.apply_candidate("01.flac", HIT, [field], preview_lyric=preview)
                self.assertEqual(self.write_all.call_args.args[2], expected)
        self.fetch_lyric.assert_called_once_with(HIT)

    def query(self, keyword="k", **kwargs):
        return scrape.candidates("01.flac", LOCAL, keyword, sources=["QQ音乐"], **kwargs)

    def test_error_empty_refresh_clear_and_provider_change(self):
        self.search_qq.side_effect = [[HIT], TimeoutError("timeout"), [], [HIT], [HIT], [HIT]]
        self.query()
        self.assertEqual(self.query(refresh=True)["errors"], ["QQ音乐: timeout"])
        self.assertFalse(self.query()["candidates"])
        self.assertTrue(self.query()["candidates"])
        self.query("other")
        scrape.clear_search_cache()
        self.query()
        self.assertEqual(self.search_qq.call_count, 6)
        with patch.object(scrape, "search_qq", return_value=[]) as replacement:
            self.assertFalse(self.query()["candidates"])
            replacement.assert_called_once()

    def test_only_search_metadata(self):
        self.search_qq.return_value = [dict(HIT, lyric="占位", audio=b"audio", album_img=b"image")]
        self.query()
        song = self.query()["candidates"][0]
        self.assertTrue({"lyric", "audio", "album_img"}.isdisjoint(song))

    def test_refresh_joins_normal_request_and_clear_isolates_pending(self):
        cache = SearchCache()
        started, release = Event(), Event()
        def delayed(key):
            started.set()
            if not release.wait(3):
                raise TimeoutError("no release")
            return [dict(HIT, id="old")]
        def submit(refresh=False):
            return cache.submit("QQ音乐", "k", self.search_qq, refresh=refresh)
        submit().result()
        self.search_qq.side_effect = delayed
        pending = submit(refresh=True)
        try:
            self.assertTrue(started.wait(3))
            self.assertIs(submit(), pending)
            cache.clear()
            self.search_qq.side_effect = None
            self.search_qq.return_value = [dict(HIT, id="new")]
            self.assertEqual(submit().result()[0]["id"], "new")
        finally:
            release.set()
        self.assertEqual(pending.result()[0]["id"], "old")
        self.assertEqual(submit().result()[0]["id"], "new")

    def test_parallel_manual_refresh_joins_before_queueing(self):
        started, joined = Barrier(5, timeout=3), Event()
        mocks = [self.search_qq, self.search_netease, self.search_migu, self.search_kuwo]
        def delayed(key):
            if not joined.is_set():
                started.wait()
                joined.wait(3)
            return []
        for mock in mocks:
            mock.side_effect = delayed
        def refresh():
            return scrape.candidates("01.flac", LOCAL, manual=True, refresh=True)
        caller, original = current_thread(), Future.result
        def wait(future, *args, **kwargs):
            if current_thread() is caller:
                joined.set()
            return original(future, *args, **kwargs)
        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(refresh)
            started.wait()
            with patch.object(Future, "result", wait):
                other = refresh()
            self.assertEqual(pending.result(), other)
        for mock in mocks:
            mock.assert_called_once()

    def test_bounded_ttl(self):
        cache = SearchCache(capacity=2, ttl=10)
        with patch("search_cache.monotonic", return_value=1) as clock:
            for key in ("a", "b", "a", "c", "b"):
                cache.submit("QQ音乐", key, self.search_qq).result()
            self.assertEqual(self.search_qq.call_count, 4)
            clock.return_value = 11
            cache.submit("QQ音乐", "b", self.search_qq).result()
            self.assertEqual(self.search_qq.call_count, 5)
