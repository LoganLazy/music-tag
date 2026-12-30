"""FLAC、MP3 和 Ogg Vorbis 共用的标签读取与增量写入。"""
import base64
from contextlib import nullcontext
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile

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


_UNDO_FRAMES = tuple(frame.__name__ for frame in _ID3_TEXT.values()) + ("APIC", "USLT")


def _comment_keys(audio):
    keys = ("title", "artist", "album", "date", "lyrics")
    return keys + ("metadata_block_picture",) if isinstance(audio, OggVorbis) else keys


def _tag_payload(audio):
    # 只保存写入涉及的帧；用 ID3 自身编码保留多值、语言、描述和二进制图片。
    if isinstance(audio, MP3):
        if audio.tags is None:
            return b""
        tags = ID3()
        for key in _UNDO_FRAMES:
            tags.setall(key, audio.tags.getall(key))
        buf = BytesIO()
        tags.save(buf, padding=lambda _: 0)
        return buf.getvalue()

    pictures = []
    if isinstance(audio, FLAC):
        pictures = [base64.b64encode(p.write()).decode("ascii") for p in audio.pictures]
    values = None if audio.tags is None else [audio.get(key, []) for key in _comment_keys(audio)]
    return json.dumps([values, pictures], ensure_ascii=False).encode()


def _snapshot_digest(path, payload):
    digest = hashlib.sha256(b"tags-v1\0" + os.fsencode(Path(path).absolute()) + b"\0")
    digest.update(payload)
    return digest.digest()


def snapshot_tags(path) -> bytes:
    """快照绑定原路径，摘要用于检测损坏和串档。"""
    payload = _tag_payload(_open(path))
    return _snapshot_digest(path, payload) + payload


def _apply_payload(audio, payload):
    if isinstance(audio, MP3):
        tags = ID3(BytesIO(payload)) if payload else ID3()
        if audio.tags is None:
            audio.add_tags()
        for key in _UNDO_FRAMES:
            audio.tags.setall(key, tags.getall(key))
        no_tags = not payload
    else:
        values, pictures = json.loads(payload)
        if isinstance(audio, FLAC):
            audio.clear_pictures()
            for data in pictures:
                audio.add_picture(Picture(base64.b64decode(data, validate=True)))
        if audio.tags is None and values is not None:
            audio.add_tags()
        if audio.tags is not None:
            for i, key in enumerate(_comment_keys(audio)):
                if values is not None and values[i]:
                    audio[key] = values[i]
                elif key in audio:
                    del audio[key]
        no_tags = values is None
    if no_tags and audio.tags is not None:
        if audio.tags:
            raise ValueError("文件包含额外标签，无法安全撤销")
        audio.delete()
    else:
        audio.save()


def _replace_audio(path, tmp):
    if os.name == "nt":
        # ReplaceFileW 会保留目标文件的 ACL 和额外命名数据流；普通 rename 不会。
        import ctypes
        from ctypes import wintypes
        replace = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
        replace.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                            wintypes.DWORD, wintypes.LPVOID, wintypes.LPVOID)
        replace.restype = wintypes.BOOL
        if not replace(str(path), str(tmp), None, 0, None, None):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        shutil.copystat(path, tmp)
        tmp.replace(path)


def restore_tags(path, snapshot: bytes, expected_version: str) -> None:
    """在同目录副本上恢复并回读校验，最后再替换原文件。"""
    path = Path(path)

    def check_version():
        if path.is_symlink() or file_version(path) != expected_version:
            raise ValueError("文件已变化，请重新扫描")
        if path.stat().st_nlink > 1:
            raise ValueError("文件存在硬链接，无法安全替换")

    check_version()
    payload = snapshot[32:]
    if snapshot[:32] != _snapshot_digest(path, payload):
        raise ValueError("标签快照损坏或不属于该文件")
    mode = path.stat().st_mode
    if not stat.S_ISREG(mode) or not mode & 0o222:
        raise PermissionError("文件不可写")
    # 临时文件不使用音乐扩展名，避免被并发扫描收录。
    kind = _FORMATS[path.suffix.lower()]
    fd, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as dest, path.open("r+b") as source:
            shutil.copyfileobj(source, dest)
        audio = kind(tmp)
        check_version()
        _apply_payload(audio, payload)
        if _tag_payload(kind(tmp)) != payload:
            raise ValueError("撤销后标签校验失败")
        tmp.chmod(stat.S_IMODE(mode))
        check_version()
        _replace_audio(path, tmp)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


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


def write_all(path, meta, lyric=None, *, overwrite=False, journal=None, expected_version=None):
    """默认只补缺失字段；封面下载失败不阻止保存其他字段。"""
    version = file_version(path)
    if Path(path).stat().st_nlink > 1:
        raise ValueError("文件存在硬链接，写入会影响其他路径")
    if expected_version is not None and version != expected_version:
        raise ValueError("文件已变化，请重新扫描")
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
        with journal.record(path, version, written) if journal else nullcontext():
            audio.save()
    return {"written": written, "errors": errors}
