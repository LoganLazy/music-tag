"""只复用来源返回的搜索元数据，不保留歌词、文件内容或本地评分。"""
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock
from time import monotonic


_FIELDS = ("source", "id", "title", "artist", "album", "album_img", "year", "duration")
_pool = ThreadPoolExecutor(max_workers=4)


class SearchCache:
    def __init__(self, capacity=512, ttl=300):
        self.capacity = capacity
        self.ttl = ttl
        self._entries = OrderedDict()
        self._pending = {}
        self._lock = Lock()

    def clear(self):
        with self._lock:
            self._entries.clear()
            # 旧查询仍可交付给原等待者，但不能写回新一轮缓存。
            self._pending = {}

    def submit(self, source, keyword, provider, *, refresh=False):
        key = source, keyword, provider
        with self._lock:
            entry = self._entries.pop(key, None)
            if not refresh and entry and entry[0] > monotonic():
                self._entries[key] = entry
                ready = Future()
                ready.set_result(entry[1])
                return ready
            # 入队前合并同键请求，刷新也共享排队中或进行中的查询。
            if key not in self._pending:
                self._pending[key] = _pool.submit(self._load, key, self._pending)
            return self._pending[key]

    def _load(self, key, pending):
        _, keyword, provider = key
        songs = []
        try:
            songs = [{k: s[k] for k in _FIELDS if k in s and type(s[k]) in (str, int, float, type(None))}
                     for s in provider(keyword)[:5]]
            return songs
        finally:
            with self._lock:
                del pending[key]
                if pending is self._pending and songs:
                    self._entries[key] = monotonic() + self.ttl, songs
                    if len(self._entries) > self.capacity:
                        self._entries.popitem(last=False)
