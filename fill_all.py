# -*- coding: utf-8 -*-
"""批量补全整个音乐库缺失字段（year/cover/lyric 等）。
复用 app.py 的 api_scrape 逻辑：只补缺失字段，不覆盖已有；封面+歌词一并写。
特性：进度日志、断点续跑（已完整的自动跳过）、失败清单单独输出。
用法: python fill_all.py "C:\\Users\\zachariah\\Desktop\\音乐库搭建"
"""
import sys, os, glob, time, io

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scrape import scrape_one, write_all
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.id3 import ID3

EXTS = ["*.flac", "*.mp3", "*.m4a", "*.ape", "*.wav", "*.ogg"]
FAILED_DIR_NAME = "_未刮削成功"
FIELDS = ["title", "artist", "album", "year", "cover", "lyric"]


def check_file(path):
    ext = path.lower().rsplit(".", 1)[-1]
    r = {k: False for k in FIELDS}
    try:
        if ext == "flac":
            f = FLAC(path)
            g = lambda k: (f.get(k) or [None])[0]
            r["title"] = bool(g("title"))
            r["artist"] = bool(g("artist"))
            r["album"] = bool(g("album"))
            r["year"] = bool(g("date") or g("year"))
            r["cover"] = len(f.pictures) > 0
            r["lyric"] = bool(g("lyrics") or g("unsyncedlyrics"))
        elif ext == "mp3":
            try:
                t = ID3(path)
            except Exception:
                return r
            gv = lambda fr: t.getall(fr)
            r["title"] = bool(gv("TIT2"))
            r["artist"] = bool(gv("TPE1"))
            r["album"] = bool(gv("TALB"))
            r["year"] = bool(gv("TDRC") or gv("TYER"))
            r["cover"] = bool(gv("APIC"))
            r["lyric"] = bool(gv("USLT") or gv("SYLT"))
    except Exception:
        pass
    return r


def list_audio(root):
    files = []
    for ext in EXTS:
        files.extend(glob.glob(os.path.join(root, "**", ext), recursive=True))
    files = [f for f in files if FAILED_DIR_NAME not in f.split(os.sep)]
    files.sort()
    return files


def process_one(path):
    """返回 (status, still_missing, desc)。status: ok/partial/skip/fail"""
    chk = check_file(path)
    missing = [k for k in FIELDS if not chk[k]]
    if not missing:
        return "skip", [], "已完整"

    try:
        best, lyric, desc = scrape_one(path, want_lyric=("lyric" in missing))
    except Exception as e:
        return "fail", missing, f"搜索异常:{e}"
    if not best:
        return "fail", missing, "无匹配"

    # 只补缺失字段：把已有字段从 meta 剔除，避免覆盖
    meta = dict(best)
    for k in ("title", "artist", "album", "year"):
        if k not in missing:
            meta.pop(k, None)
    if "cover" not in missing:
        meta.pop("album_img", None)
    use_lyric = lyric if ("lyric" in missing) else None

    try:
        write_all(path, meta, use_lyric)
    except Exception as e:
        return "fail", missing, f"写入异常:{e}"

    chk2 = check_file(path)
    still = [k for k in FIELDS if not chk2[k]]
    status = "ok" if not still else "partial"
    return status, still, desc


def main(root):
    files = list_audio(root)
    log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fill_all.log")
    fail_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fill_all_failed.txt")
    logf = io.open(log_path, "w", encoding="utf-8")

    def log(msg):
        logf.write(msg + "\n"); logf.flush()

    log(f"目录: {root}")
    log(f"音频文件总数: {len(files)}\n")

    stats = {"ok": 0, "partial": 0, "skip": 0, "fail": 0}
    failed = []
    t0 = time.time()

    for idx, path in enumerate(files, 1):
        rel = os.path.relpath(path, root)
        status, still, desc = process_one(path)
        stats[status] += 1
        mark = {"ok": "OK", "partial": "PART", "skip": "--", "fail": "FAIL"}[status]
        extra = ("  仍缺:" + ",".join(still)) if still else ""
        log(f"[{idx}/{len(files)}] {mark}  {rel}  {desc}{extra}")
        if status in ("fail", "partial"):
            failed.append((rel, desc, still))
        # 进度打印到控制台（每 10 首汇总一次，避免刷屏/GBK 崩）
        if idx % 10 == 0 or idx == len(files):
            el = int(time.time() - t0)
            print(f"进度 {idx}/{len(files)} | OK={stats['ok']} PART={stats['partial']} "
                  f"SKIP={stats['skip']} FAIL={stats['fail']} | {el}s", flush=True)

    log(f"\n========== 统计 ==========")
    log(f"成功 {stats['ok']} | 部分 {stats['partial']} | 跳过 {stats['skip']} | 失败 {stats['fail']}")

    with io.open(fail_path, "w", encoding="utf-8") as ff:
        ff.write(f"未完全补齐的文件 ({len(failed)})\n\n")
        for rel, desc, still in failed:
            ff.write(f"{rel}  ->  {desc}  仍缺:{','.join(still)}\n")

    logf.close()
    print(f"\n完成。日志: {log_path}")
    print(f"失败/部分清单: {fail_path}")
    print(f"成功 {stats['ok']} | 部分 {stats['partial']} | 跳过 {stats['skip']} | 失败 {stats['fail']}")


if __name__ == "__main__":
    root = sys.argv[1] if len(sys.argv) > 1 else r"C:\Users\zachariah\Desktop\音乐库搭建"
    main(root)
