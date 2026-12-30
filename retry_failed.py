# -*- coding: utf-8 -*-
"""对全量刮削中无匹配的失败文件，用修正后的关键词单独重刮。
- 文件名里的 _ 还原成 .（G_E_M_ -> G.E.M.，A_I_N_Y_ -> A.I.N.Y.）
- 去掉尾部注记：(Live) (清醒) _L _EM 等，只保留干净歌名做搜索
- 文件名不动，只影响搜索关键词
"""
import sys, os, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scrape import read_existing, search_netease, search_qq, search_migu, search_kuwo, write_tags

# 10 个失败文件的真实完整路径（全量日志 ✗ 无匹配 的，含子目录）
FILES = [
    "五月天/五月天 - 突然好想你_L.flac",
    "张杰/WYY/张杰 - 我们都一样.flac",
    "张杰/WYY/张杰,谢帝 - 闹啥子嘛闹.flac",
    "本兮/本兮 - 安静的夜_EM.flac",
]
FAILED = FILES  # 兼容下方引用

def clean_kw(path):
    """从文件名构造干净搜索关键词。"""
    base = os.path.splitext(os.path.basename(path))[0]
    artist, title = ("", base)
    if " - " in base:
        artist, title = base.split(" - ", 1)
    # _ 还原为 . (G_E_M_ -> G.E.M., A_I_N_Y_ -> A.I.N.Y.)
    artist = artist.replace("_", ".")
    title = title.replace("_", ".")
    # 多艺人用逗号分隔，只取第一个主艺人
    artist = re.split(r"[,，]", artist)[0].strip()
    # 去掉括号注记 (Live) (清醒) 等
    title = re.sub(r"\s*[\(（][^\)）]*[\)）]", "", title).strip()
    # 去掉尾部单字母点后缀：.L .EM .X 等（文件标识，非歌名）—— . 后 1~3 个尾字母
    title = re.sub(r"\.{1,3}[A-Za-z]{1,3}$", "", title).strip()
    return f"{title} {artist}".strip()

def scrape_one(path):
    existing = read_existing(path)
    kw = clean_kw(path)
    print(f"\n文件: {os.path.basename(path)}")
    print(f"  修正关键词: {kw}  时长 {existing.get('duration')}s")

    primary = [(search_netease, "网易云"), (search_qq, "QQ音乐")]
    fallback = [(search_migu, "咪咕"), (search_kuwo, "酷我")]
    best = None
    for fn, name in primary + fallback:
        is_fallback = (fn, name) in fallback
        if is_fallback and best:
            break
        try:
            res = fn(kw)
            if res:
                for s in res:
                    if not is_fallback and existing.get("duration") and s.get("duration"):
                        if abs(existing["duration"] - s["duration"]) <= 3:
                            best = s; break
                    elif is_fallback and not best:
                        best = s; break
            if best:
                break
        except Exception:
            continue

    if best:
        print(f"  ✓ 匹配: {best['title']} / {best['artist']} ({best['source']})")
        try:
            write_tags(path, best)
            return "success"
        except Exception as e:
            print(f"  写入失败: {e}")
            return "fail"
    print("  ✗ 仍无匹配")
    return "fail"

if __name__ == "__main__":
    ROOT = "C:/Users/zachariah/Desktop/音乐库搭建/"
    stats = {"success": 0, "fail": 0}
    for rel in FILES:
        p = ROOT + rel
        if not os.path.exists(p):
            print(f"\n[缺失] {rel}"); stats["fail"] += 1; continue
        r = scrape_one(p)
        stats[r] += 1
    print(f"\n========== 重刮统计 ==========")
    print(f"成功: {stats['success']}  失败: {stats['fail']}  (共 {len(FAILED)})")
