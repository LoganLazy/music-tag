# -*- coding: utf-8 -*-
"""核对音乐库：检查每个音频文件的 tag 完整性（标题/艺术家/专辑/年份/封面/歌词）。"""
import sys, os, glob
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.id3 import ID3
from mutagen.oggvorbis import OggVorbis

EXTS = ["*.flac", "*.mp3", "*.m4a", "*.ape", "*.wav", "*.ogg"]

def check_flac(path):
    f = FLAC(path)
    g = lambda k: (f.get(k) or [None])[0]
    lyric = g("lyrics") or g("unsyncedlyrics")
    return {
        "title": g("title"), "artist": g("artist"), "album": g("album"),
        "year": g("date") or g("year"),
        "cover": len(f.pictures) > 0,
        "lyric": bool(lyric),
    }

def check_mp3(path):
    try:
        tags = ID3(path)
    except Exception:
        return {"title": None, "artist": None, "album": None, "year": None, "cover": False, "lyric": False}
    def g(fr):
        v = tags.getall(fr)
        return str(v[0]) if v else None
    cover = bool(tags.getall("APIC"))
    lyric = bool(tags.getall("USLT")) or bool(tags.getall("SYLT"))
    return {
        "title": g("TIT2"), "artist": g("TPE1"), "album": g("TALB"),
        "year": g("TDRC") or g("TYER"),
        "cover": cover, "lyric": lyric,
    }

def check_ogg(path):
    f = OggVorbis(path)
    g = lambda k: (f.get(k) or [None])[0]
    return {
        "title": g("title"), "artist": g("artist"), "album": g("album"),
        "year": g("date") or g("year"), "cover": False,
        "lyric": bool(g("lyrics") or g("unsyncedlyrics")),
    }

def main(root):
    files = []
    for ext in EXTS:
        files.extend(glob.glob(os.path.join(root, "**", ext), recursive=True))
    files.sort()

    out = []
    out.append(f"目录: {root}")
    out.append(f"音频文件总数: {len(files)}\n")

    stats = {"title": 0, "artist": 0, "album": 0, "year": 0, "cover": 0, "lyric": 0}
    problems = []

    for path in files:
        ext = path.lower().rsplit(".", 1)[-1]
        try:
            if ext == "flac":
                r = check_flac(path)
            elif ext == "mp3":
                r = check_mp3(path)
            elif ext == "ogg":
                r = check_ogg(path)
            else:
                problems.append((os.path.relpath(path, root), f"不支持解析({ext})"))
                continue
        except Exception as e:
            problems.append((os.path.relpath(path, root), f"读取失败: {e}"))
            continue

        for k in stats:
            if r[k]:
                stats[k] += 1

        missing = [k for k in ("title", "artist", "album", "year", "cover", "lyric") if not r[k]]
        if missing:
            rel = os.path.relpath(path, root)
            problems.append((rel, "缺: " + ",".join(missing)))

    n = len(files)
    out.append("========== 各字段覆盖率 ==========")
    for k in ("title", "artist", "album", "year", "cover", "lyric"):
        out.append(f"  {k:8}: {stats[k]:4}/{n}  ({stats[k]*100//max(n,1)}%)")

    # 按缺失类型分组统计
    from collections import Counter
    miss_counter = Counter()
    for rel, msg in problems:
        miss_counter[msg] += 1
    out.append(f"\n========== 缺失类型分布 ==========")
    for msg, cnt in miss_counter.most_common():
        out.append(f"  {cnt:4} 个  ->  {msg}")

    out.append(f"\n========== 存在缺失的文件 ({len(problems)}) ==========")
    for rel, msg in problems:
        out.append(f"  {rel}  ->  {msg}")

    report = "\n".join(out)
    report_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audit_report.txt")
    with open(report_path, "w", encoding="utf-8") as fp:
        fp.write(report)
    # 控制台只打印摘要（避免 GBK 崩溃）
    print(f"报告已写入: {report_path}")
    print(f"总数 {n} | " + " ".join(f"{k}={stats[k]}" for k in stats))
    print(f"有缺失的文件: {len(problems)}")


if __name__ == "__main__":
    root = sys.argv[1] if len(sys.argv) > 1 else r"C:\Users\zachariah\Desktop\音乐库搭建"
    main(root)
