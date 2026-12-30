# -*- coding: utf-8 -*-
"""批量补歌词：只处理缺歌词的文件，跳过已有歌词的。
用法: python fill_lyric.py "目录路径" [--dry]
策略: QQ音乐(主力,时长匹配) -> 网易云(保底)。带时间轴 LRC 写入 FLAC lyrics / MP3 USLT。
"""
import sys, os, glob, io, time
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', line_buffering=True)

from scrape import (parse_name, read_existing, search_qq, search_netease,
                    get_qq_lyric, get_netease_lyric, write_lyric)
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.oggvorbis import OggVorbis

EXTS = ["*.flac", "*.mp3", "*.m4a", "*.ape", "*.wav", "*.ogg"]

def has_lyric(path):
    """检查文件是否已有歌词（且带时间轴）。"""
    try:
        ext = path.lower().rsplit(".", 1)[-1]
        if ext == "flac":
            f = FLAC(path)
            lrc = (f.get("lyrics") or f.get("unsyncedlyrics") or [None])[0]
        elif ext == "ogg":
            f = OggVorbis(path)
            lrc = (f.get("lyrics") or [None])[0]
        elif ext == "mp3":
            from mutagen.id3 import ID3
            tags = ID3(path)
            uslt = tags.getall("USLT")
            lrc = str(uslt[0]) if uslt else None
        else:
            return True  # 不支持的格式当已处理，跳过
        return bool(lrc and lrc.strip())
    except Exception:
        return False

def find_lyric(kw, duration):
    """搜歌词。返回 (lrc, source, matched_title) 或 (None, None, None)。"""
    # 主力：QQ音乐，时长匹配
    try:
        res = search_qq(kw)
        for s in res:
            if duration and s.get("duration") and abs(duration - s["duration"]) <= 3:
                lrc, _ = get_qq_lyric(s["id"])
                if lrc.strip():
                    return lrc.strip(), "QQ音乐", s["title"]
        # 无时长匹配就用首条（歌名对上通常没错）
        if res:
            lrc, _ = get_qq_lyric(res[0]["id"])
            if lrc.strip():
                return lrc.strip(), "QQ音乐(首条)", res[0]["title"]
    except Exception:
        pass
    # 保底：网易云
    try:
        res = search_netease(kw)
        for s in res:
            if duration and s.get("duration") and abs(duration - s["duration"]) <= 3:
                lrc, _ = get_netease_lyric(s["id"])
                if lrc.strip():
                    return lrc.strip(), "网易云", s["title"]
        if res:
            lrc, _ = get_netease_lyric(res[0]["id"])
            if lrc.strip():
                return lrc.strip(), "网易云(首条)", res[0]["title"]
    except Exception:
        pass
    return None, None, None

def main(root, dry=False):
    files = []
    for ext in EXTS:
        files.extend(glob.glob(os.path.join(root, "**", ext), recursive=True))
    files.sort()

    todo = [p for p in files if not has_lyric(p)]
    print(f"目录: {root}")
    print(f"音频总数: {len(files)}  已有歌词: {len(files)-len(todo)}  待补: {len(todo)}")
    if dry:
        print("[dry-run 模式，只检测不写入]\n")
    print()

    stats = {"ok": 0, "fail": 0}
    failed = []

    for idx, path in enumerate(todo, 1):
        existing = read_existing(path)
        parsed_artist, parsed_title = parse_name(path)
        artist = existing.get("artist") or parsed_artist
        title = existing.get("title") or parsed_title
        # Viwoo 转换后的文件名常带 _H/_L 等质量后缀；标签通常更干净。
        title = title.removesuffix("_H").removesuffix("_L").strip()
        dur = existing.get("duration")
        kw = f"{title} {artist}".strip()
        rel = os.path.relpath(path, root)
        print(f"[{idx}/{len(todo)}] {rel}  (时长 {dur}s)")

        lrc, src, mt = find_lyric(kw, dur)
        if lrc:
            preview = lrc.replace("\n", " ")[:50]
            print(f"    OK [{src}] {mt}  {len(lrc)}字  {preview}")
            if not dry:
                try:
                    write_lyric(path, lrc)
                except Exception as e:
                    print(f"    写入失败: {e}")
                    stats["fail"] += 1
                    failed.append(rel)
                    continue
            stats["ok"] += 1
        else:
            print(f"    -- 无歌词")
            stats["fail"] += 1
            failed.append(rel)
        time.sleep(0.3)  # 轻微限速

    print(f"\n========== 统计 ==========")
    print(f"成功: {stats['ok']}  失败: {stats['fail']}  (共 {len(todo)})")
    if failed:
        print(f"\n失败列表 ({len(failed)}):")
        for f in failed:
            print(f"  {f}")

if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry" in sys.argv
    root = args[0] if args else r"C:\Users\zachariah\Desktop\音乐库搭建"
    main(root, dry)
