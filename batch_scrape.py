# -*- coding: utf-8 -*-
"""批量音乐刮削：自动扫目录，双源搜刮+写入 tag。
用法: python batch_scrape.py "目录路径"
策略: 网易云/QQ音乐(主力，时长匹配) → 咪咕/酷我(保底，首条选用)
"""
import sys, os, glob
from scrape import parse_name, read_existing, search_netease, search_qq, search_migu, search_kuwo, write_tags

EXTS = ["*.flac", "*.mp3", "*.m4a", "*.ape", "*.wav", "*.ogg"]

def batch_scrape(root):
    files = []
    for ext in EXTS:
        files.extend(glob.glob(os.path.join(root, "**", ext), recursive=True))

    print(f"\n========== 批量刮削 ==========")
    print(f"目录: {root}")
    print(f"找到 {len(files)} 个音频文件\n")

    stats = {"success": 0, "skip": 0, "fail": 0}

    for idx, path in enumerate(files, 1):
        print(f"[{idx}/{len(files)}] {os.path.basename(path)}")

        artist, title = parse_name(path)
        existing = read_existing(path)

        # 全量补齐模式：不跳过任何文件，缺的字段(封面/年份等)统一刮削补全
        kw = f"{title} {artist}".strip()
        print(f"  关键词: {kw}  时长 {existing.get('duration')}s")

        # 主力源 + 保底源
        primary = [(search_netease, "网易云"), (search_qq, "QQ音乐")]
        fallback = [(search_migu, "咪咕"), (search_kuwo, "酷我")]

        best = None
        for fn, name in primary + fallback:
            is_fallback = (fn, name) in fallback
            if is_fallback and best:
                break  # 主力已找到，不用保底
            try:
                res = fn(kw)
                if res:
                    for s in res:
                        # 主力源用时长匹配
                        if not is_fallback and existing.get("duration") and s.get("duration"):
                            if abs(existing["duration"] - s["duration"]) <= 3:
                                best = s
                                break
                        # 保底源用首条
                        elif is_fallback and not best:
                            best = s
                            break
                if best:
                    break
            except Exception as e:
                continue

        if best:
            print(f"  ✓ 匹配: {best['title']} / {best['artist']} ({best['source']})")
            try:
                write_tags(path, best)
                stats["success"] += 1
            except Exception as e:
                print(f"  写入失败: {e}\n")
                stats["fail"] += 1
        else:
            print("  ✗ 无匹配\n")
            stats["fail"] += 1

    print(f"\n========== 统计 ==========")
    print(f"成功: {stats['success']}  跳过: {stats['skip']}  失败: {stats['fail']}")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python batch_scrape.py <目录路径>")
        sys.exit(1)
    batch_scrape(sys.argv[1])
