"""FLAC、MP3 和 Ogg Vorbis 共用的标签读取与增量写入。"""
import base64
from io import BytesIO
from pathlib import Path

import mutagen
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, TALB, TDRC, TIT2, TPE1, USLT
from mutagen.mp3 import MP3
from mutagen.oggvorbis import OggVorbis
from PIL import Image
import requests


_FORMATS = {".flac": FLAC, ".mp3": MP3, ".ogg": OggVorbis}
SUPPORTED_EXTS = frozenset(_FORMATS)
FIELDS = ("title", "artist", "album", "year", "cover", "lyric")
_ID3_TEXT = {"title": TIT2, "artist": TPE1, "album": TALB, "year": TDRC}
_LYRIC_KEYS = ("lyrics", "unsyncedlyrics", "syncedlyrics")
_MAX_DOWNLOAD = 16 * 1024 * 1024
_MAX_COVER = 2 * 1024 * 1024


def file_version(path):
    file = Path(path).absolute()
    stat = file.stat()
    return f"{file}:{stat.st_ino}:{stat.st_size}:{stat.st_mtime_ns}"


def _open(path):
    ext = Path(path).suffix.lower()
    if ext not in SUPPORTED_EXTS:
        raise ValueError(f"不支持的音频格式：{ext}")
    audio = mutagen.File(path)
    if not isinstance(audio, _FORMATS[ext]) or (ext == ".mp3" and audio.info.layer != 3):
        raise ValueError(f"文件内容不是有效的 {ext} 音频")
    return audio


def _front(pic, allow_unmarked=True):
    # 部分工具未标注图片用途，只用 type=0 且无描述的图片作封面。
    return pic.type == 3 or (allow_unmarked and pic.type == 0 and not pic.desc.strip())


def _pictures(audio):
    if isinstance(audio, MP3):
        return audio.tags.getall("APIC") if audio.tags is not None else []
    if isinstance(audio, FLAC):
        return audio.pictures
    return [Picture(base64.b64decode(s)) for s in audio.get("metadata_block_picture", [])]


def _first(values):
    return next((str(v).strip() for v in values if str(v).strip()), "")


def _existing(audio, pictures):
    if isinstance(audio, MP3):
        tags = audio.tags or ID3()
        result = {name: _first(tags.get(frame.__name__, [])) for name, frame in _ID3_TEXT.items()}
        lyric = (
            any(f.text.strip() for f in tags.getall("USLT")) or
            any(text.strip() for f in tags.getall("SYLT") for text, _ in f.text)
        )
    else:
        tags = audio.tags or {}
        result = {name: _first(tags.get(name, [])) for name in _ID3_TEXT}
        result["year"] = _first(tags.get("date", [])) or result["year"]
        lyric = any(_first(tags.get(key, [])) for key in _LYRIC_KEYS)
    return {**result, "cover": any(_front(p) and p.data for p in pictures),
            "lyric": lyric, "duration": round(audio.info.length)}


def read_existing(path):
    audio = _open(path)
    return _existing(audio, _pictures(audio))


def _download_cover(url):
    data = bytearray()
    with requests.get(url, stream=True, timeout=15) as response:
        response.raise_for_status()
        for chunk in response.iter_content(64 * 1024):
            if len(data) + len(chunk) > _MAX_DOWNLOAD:
                raise ValueError("下载的封面超过 16 MiB")
            data.extend(chunk)

    pic = Picture()
    pic.type = 3
    with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as image:
        if image.width * image.height > 25_000_000:
            raise ValueError("封面超过 2500 万像素")
        image.load()
        if len(data) > _MAX_COVER or image.format == "WEBP":
            image.thumbnail((1000, 1000))
            out = BytesIO()
            image.convert("RGB").save(out, "JPEG", quality=88)
            pic.data, pic.mime = out.getvalue(), "image/jpeg"
        else:
            pic.data = bytes(data)
            pic.mime = "image/png" if image.format == "PNG" else "image/jpeg"
        pic.width, pic.height = image.size
    if len(pic.data) > _MAX_COVER:
        raise ValueError("压缩后封面仍超过 2 MiB")
    return pic


def _replace_cover(audio, pictures, cover):
    allow_unmarked = not any(p.type == 3 for p in pictures)
    keep = [p for p in pictures if not _front(p, allow_unmarked)]
    if isinstance(audio, MP3):
        # APIC 的唯一键由描述决定，与图片类型无关。
        desc = ""
        while any(p.desc == desc for p in keep):
            desc += "Front"
        keep.append(APIC(encoding=3, type=3, desc=desc, mime=cover.mime, data=cover.data))
        audio.tags.setall("APIC", keep)
    elif isinstance(audio, FLAC):
        audio.clear_pictures()
        for pic in keep + [cover]:
            audio.add_picture(pic)
    else:
        audio["metadata_block_picture"] = [
            base64.b64encode(pic.write()).decode("ascii") for pic in keep + [cover]
        ]


def write_all(path, meta, lyric=None, *, overwrite=False):
    """默认只补缺失字段；封面下载失败不阻止保存其他字段。"""
    version = file_version(path)
    audio = _open(path)
    pictures = _pictures(audio)
    existing = _existing(audio, pictures)
    if audio.tags is None:
        audio.add_tags()
    written, errors = [], {}
    for name, frame in _ID3_TEXT.items():
        value = str(meta.get(name) or "").strip()
        if not value or (existing[name] and not overwrite):
            continue
        if name == "year" and not (len(value) == 4 and value.isascii() and value.isdigit()):
            errors[name] = "年份应为四位数字"
            continue
        if isinstance(audio, MP3):
            audio.tags.add(frame(encoding=3, text=value))
        else:
            audio["date" if name == "year" else name] = value
        written.append(name)

    url = (meta.get("album_img") or "").strip()
    if url and (overwrite or not existing["cover"]):
        try:
            cover = _download_cover(url)
        except Exception as exc:
            errors["cover"] = str(exc) or type(exc).__name__
        else:
            _replace_cover(audio, pictures, cover)
            written.append("cover")

    if lyric and lyric.strip() and (overwrite or not existing["lyric"]):
        if isinstance(audio, MP3):
            audio.tags.add(USLT(encoding=3, lang="chi", desc="", text=lyric.strip()))
        else:
            audio["lyrics"] = lyric.strip()
        written.append("lyric")
    if written:
        # 下载封面可能耗时数秒，不要拿旧的内存标签覆盖外部修改。
        if file_version(path) != version:
            raise ValueError("文件已变化，请重新扫描")
        audio.save()
    return {"written": written, "errors": errors}
