"""离线候选评分。分数用于排序，不替代自动匹配的必要条件。"""

import math
import re
import unicodedata


_VERSION = re.compile(
    r"((?<![a-z])(?:live|remix|dj|cover|instrumental|karaoke|acoustic|"
    r"mandarin|cantonese|english|japanese|korean)(?![a-z])"
    r"|现场|演唱会|混音|伴奏|纯音乐|翻唱|不插电|原版|录音室版"
    r"|国语|普通话|粤语|广东话|闽南语|日语|韩语|英语|英文版|中文版|日文版|韩文版)版?"
)
_PLACEHOLDER = re.compile(
    r"(?:audiotrack|track|音轨|曲目|未知歌曲|未知标题|未知|未命名|unknown(?:title|song|track)?|untitled)\d*"
)


def _metadata(song):
    def normalized(key):
        text = unicodedata.normalize("NFKC", song.get(key) or "")
        return " ".join(text.casefold().split())

    title, artist, album = normalized("title"), normalized("artist"), normalized("album")
    versions = _VERSION.findall(f"{title} {album} {normalized('filename_title')}")
    return title, artist, album, set(versions)


def _credible(title):
    compact = "".join(c for c in _VERSION.sub("", title) if c.isalnum())
    return any(c.isalpha() for c in compact) and not _PLACEHOLDER.fullmatch(compact)


def _valid_duration(value):
    return type(value) in (int, float) and value > 0 and math.isfinite(value)


def assess(local, candidate):
    """按歌名、艺人、时长和专辑/版本评估单个候选。"""
    title, artist, album, versions = _metadata(local)
    other_title, other_artist, other_album, other_versions = _metadata(candidate)
    duration, other_duration = local.get("duration"), candidate.get("duration")
    timed = _valid_duration(duration) and _valid_duration(other_duration)
    duration_ok = timed and abs(duration - other_duration) <= 3
    title_ok = title == other_title and _credible(title)
    artist_ok = bool(artist) and artist == other_artist
    versions_ok = versions == other_versions
    album_ok = bool(album) and album == other_album and versions_ok
    score = 35 * title_ok + 30 * artist_ok + 25 * duration_ok + 10 * album_ok

    if not versions_ok:
        reason = "版本标记不一致"
    elif not title_ok:
        reason = "歌名不符或不可信"
    elif artist and not artist_ok:
        reason = "艺人不符或候选缺少艺人"
    elif not timed:
        reason = "缺少有效时长"
    elif not duration_ok:
        reason = "时长相差超过 3 秒"
    else:
        reason = "歌名、艺人和时长匹配" if artist else "歌名和时长匹配"
        return {"score": score, "confident": True, "reason": reason}
    return {"score": score, "confident": False, "reason": reason}
