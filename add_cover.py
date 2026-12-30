# -*- coding: utf-8 -*-
"""补封面工具：只给已有 tag 的文件补充封面，不修改其他字段。
用法: python add_cover.py "音频文件或目录"
"""
import sys, os, glob
from scrape import parse_name, read_existing, search_netease, search_qq, search_migu, search_kuwo
import requests
from mutagen.flac import FLAC, Picture
from mutagen.mp3 import MP3
from mutagen.id3 import APIC

def has_cover(path):
    """检查文件是否已有封面"""
    try:
        ext = path.lower().rsplit(".", 1)[-1]
        if ext == "flac":
            f = FLAC(path)
            return len(f.pictures) > 0
        else:  # mp3
            f = MP3(path)
            return any(k.startswith("APIC") for k in f.tags.keys()) if f.tags else False
    except:
        return False

def write_cover_only(path, img_url):
    """只写入封面，不动其他 tag"""
    try:
        img_r = requests.get(img_url, timeout=15)
        if img_r.status_code != 200:
            return False, "下载失败"

        ext = path.lower().rsplit(".", 1)[-1]
        if ext == "flac":
            f = FLAC(path)
            pic = Picture()
            pic.type = 3
            pic.mime = "image/jpeg"
            pic.data = img_r.content
            f.clear_pictures()
            f.add_picture(pic)
            f.save()
        else:  # mp3
            f = MP3(path)
            if not f.tags:
                from mutagen.id3 import ID3
                f.tags = ID3()
            f.tags.add(APIC(encoding=3, mime='image/jpeg', type=3, data=img_r.content))
            f.save()

        return True, f"{len(img_r.content)//1024}KB"
    except Exception as e:
        return False, str(e)

def search_cover(kw, existing_duration):
    """搜索封面 URL"""
    primary = [(search_qq, "QQ音乐"), (search_netease, "网易云")]
    fallback = [(search_migu, "咪咕"), (search_kuwo, "酷我")]

    for fn, name in primary + fallback:
        try:
            res = fn(kw)
            if not res:
                continue

            # 主力源用时长匹配
            for s in res:
                if existing_duration and s.get("duration"):
                    if abs(existing_duration - s["duration"]) <= 3:
                        if s.get("album_img"):
                            return s["album_img"], name
                # 保底源或无时长时取首条
                elif s.get("album_img"):
                    return s["album_img"], name
        except:
            continue
    return None, None

def process_file(path):
    """处理单个文件"""
    # 检查是否已有封面
    if has_cover(path):
        return "skip", "已有封面"

    # 读取现有 tag
    existing = read_existing(path)
    title = existing.get("title")
    artist = existing.get("artist")
    duration = existing.get("duration")

    # 必须已有 title 或 artist，否则无法搜索
    if not title and not artist:
        # 尝试从文件名解析
        artist_fn, title_fn = parse_name(path)
        kw = f"{title_fn} {artist_fn}".strip()
        if not kw:
            return "fail", "无 tag 且文件名无效"
    else:
        title = title if isinstance(title, str) else (title[0] if title else "")
        artist = artist if isinstance(artist, str) else (artist[0] if artist else "")
        kw = f"{title} {artist}".strip()

    # 搜索封面
    img_url, source = search_cover(kw, duration)
    if not img_url:
        return "fail", "未找到封面"

    # 写入封面
    ok, msg = write_cover_only(path, img_url)
    if ok:
        return "success", f"{msg} ({source})"
    else:
        return "fail", msg

def main():
    if len(sys.argv) < 2:
        print("用法: python add_cover.py <文件或目录>")
        sys.exit(1)

    target = sys.argv[1]

    # 判断是文件还是目录
    if os.path.isfile(target):
        files = [target]
    else:
        files = []
        for ext in ["*.flac", "*.mp3", "*.m4a"]:
            files.extend(glob.glob(os.path.join(target, "**", ext), recursive=True))

    print(f"\n========== 补封面工具 ==========")
    print(f"找到 {len(files)} 个音频文件\n")

    stats = {"success": 0, "skip": 0, "fail": 0}

    for idx, path in enumerate(files, 1):
        print(f"[{idx}/{len(files)}] {os.path.basename(path)}")
        status, msg = process_file(path)
        print(f"  → {msg}")
        stats[status] += 1

    print(f"\n========== 统计 ==========")
    print(f"成功: {stats['success']}  跳过: {stats['skip']}  失败: {stats['fail']}")

if __name__ == "__main__":
    main()
