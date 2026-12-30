"""只读检查本地音频、嵌入媒体和 LRC 时间轴。"""
import base64
from collections import defaultdict
import hashlib
from io import BytesIO
from pathlib import Path
import re

from mutagen.flac import Picture
from mutagen.mp3 import MP3
from mutagen.oggvorbis import OggVorbis
from PIL import Image

import audio_tags
from library import list_audio
import matching


def _digest(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.digest()


def _candidate(path):
    audio = audio_tags._open(path)
    song = audio_tags._existing(audio, [])
    song["filename_title"] = Path(path).stem
    # 常规标签摘要只取第一个艺人，查重时还需区分合作艺人。
    artists = (audio.tags or {}).get("TPE1" if isinstance(audio, MP3) else "artist", [])
    song["artist"] = " / ".join(s.strip() for s in artists if s.strip())
    title, artist, _, versions = matching._metadata(song)
    compact = "".join(c for c in artist if c.isalnum())
    if (not matching._credible(title) or not matching._credible(artist)
            or compact in {"unknownartist", "variousartists", "na", "未知艺术家", "未知歌手",
                           "未知艺人", "佚名", "群星"}
            or not matching._valid_duration(song["duration"])):
        return None
    return (title, artist, frozenset(versions)), song["duration"]


def duplicate_groups(root):
    """同大小文件分块计算摘要；完全重复的文件只用一个代表做标签匹配。"""
    sizes, candidates = defaultdict(list), defaultdict(list)
    groups, errors = [], []

    def error(path, exc):
        errors.append({"path": path, "msg": str(exc) or type(exc).__name__})

    for path in list_audio(root):
        try:
            sizes[Path(path).stat().st_size].append(path)
        except OSError as exc:
            error(path, exc)

    for paths in sizes.values():
        buckets = defaultdict(list)
        for path in paths:
            try:
                key = _digest(path) if len(paths) > 1 else None
                buckets[key].append(path)
            except OSError as exc:
                error(path, exc)
        for copies in buckets.values():
            if len(copies) > 1:
                groups.append({"kind": "exact", "paths": copies})
            for path in copies:
                try:
                    item = _candidate(path)
                except Exception as exc:
                    error(path, exc)
                    continue
                if item:
                    key, duration = item
                    candidates[key].append((duration, path))
                break

    for tracks in candidates.values():
        # 以最短时长为锚，避免相邻差值合格但首尾相差过远。
        batch = []
        start = 0
        for duration, path in sorted(tracks):
            if not batch or duration - start > 2:
                batch = []
                start = duration
            batch.append(path)
            if len(batch) == 2:
                groups.append({"kind": "possible", "paths": batch})
    return {"groups": groups, "errors": errors}


def _lyrics(audio):
    if isinstance(audio, MP3):
        if audio.tags is None:
            return ""
        for frame in audio.tags.getall("USLT"):
            if frame.text.strip():
                return frame.text
        for frame in audio.tags.getall("SYLT"):
            text = "".join(word for word, _ in frame.text)
            if text.strip():
                return text
    else:
        for key in audio_tags._LYRIC_KEYS:
            for text in audio.get(key, []):
                if text.strip():
                    return text
    return ""


def _cover(audio):
    ogg = isinstance(audio, OggVorbis)
    pictures = audio.get("metadata_block_picture", []) if ogg else audio_tags._pictures(audio)
    fallback = ""
    for item in pictures:
        try:
            if ogg:
                if len(item) > 3 * 1024 * 1024:
                    continue
                item = Picture(base64.b64decode(item, validate=True))
            if not audio_tags._front(item) or not 0 < len(item.data) <= audio_tags._MAX_COVER:
                continue
            formats = ("JPEG", "PNG", "WEBP")
            with Image.open(BytesIO(item.data), formats=formats) as image:
                if not image.format or image.width * image.height > 25_000_000:
                    continue
                mime = image.format.lower()
                image.verify()
            with Image.open(BytesIO(item.data), formats=formats) as image:
                image.load()
            uri = f"data:image/{mime};base64," + base64.b64encode(item.data).decode()
            if item.type == 3:
                return uri
            fallback = fallback or uri
        except Exception:
            # 单个损坏的图片块不能挡住其余封面或歌词。
            continue
    return fallback


def local_media(path):
    audio = audio_tags._open(path)
    return {"cover": _cover(audio), "lyric": _lyrics(audio)}


_STAMP = re.compile(r"\[(\d{1,4}):(\d{1,3})(?:[.:](\d{1,3}))?\]")


def check_timeline(text, duration):
    """跨行只比较首个时间戳；同一行其余时间戳可能是副歌复用。"""
    issues = []
    timed = 0
    previous = -1
    known = matching._valid_duration(duration)
    for number, line in enumerate(text.splitlines(), 1):
        first = None
        last = previous
        for minute, second, fraction in _STAMP.findall(line):
            timed += 1
            if int(second) >= 60:
                issues.append(f"第{number}行：秒数异常（{second}）")
                continue
            ms = (int(minute) * 60 + int(second)) * 1000 + int(fraction.ljust(3, "0"))
            if ms < last:
                issues.append(f"第{number}行：时间倒退")
            if known and ms > duration * 1000:
                issues.append(f"第{number}行：超过音频时长")
            if first is None:
                first = ms
            last = ms
        if first is not None:
            previous = first
    if not timed:
        issues.append("未检测到时间轴")
    return {"timed": timed, "issues": issues}
