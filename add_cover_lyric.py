# -*- coding: utf-8 -*-
"""补封面+歌词工具：给已有 tag 的文件补充封面和歌词，不修改其他字段。
用法: python add_cover_lyric.py "音频文件或目录"
"""
import sys, os, glob, base64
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

def has_lyric(path):
    """检查文件是否已有歌词"""
    try:
        ext = path.lower().rsplit(".", 1)[-1]
        if ext == "flac":
            f = FLAC(path)
            return bool(f.get('lyrics') or f.get('unsyncedlyrics'))
        else:  # mp3
            f = MP3(path)
            if not f.tags:
                return False
            return any(k.startswith("USLT") for k in f.tags.keys())
    except:
        return False

def fetch_qq_lyric(song_mid):
    """获取QQ音乐歌词"""
    try:
        url = f"https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg?g_tk=5381&format=json&inCharset=utf-8&outCharset=utf-8&notice=0&platform=h5&needNewCode=1&ct=121&cv=0&songmid={song_mid}"
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Referer": "http://y.qq.com"
        }
        r = requests.get(url, headers=headers, timeout=10)
        data = r.json()
        lyric_b64 = data.get("lyric", "")
        if lyric_b64:
            return base64.b64decode(lyric_b64).decode("utf-8")
        return None
    except:
        return None

def fetch_netease_lyric(song_id):
    """获取网易云歌词"""
    try:
        from scrape import we_encrypt
        payload = we_encrypt({"id": str(song_id)})
        url = "https://music.163.com/weapi/song/lyric?lv=-1&kv=-1&tv=-1"
        headers = {
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://music.163.com/"
        }
        r = requests.post(url, data=payload, headers=headers, timeout=10)
        data = r.json()
        return data.get("lrc", {}).get("lyric")
    except:
        return None

def write_cover_only(path, img_url):
    """只写入封面"""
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

def write_lyric_only(path, lyric_text):
    """只写入歌词"""
    try:
        ext = path.lower().rsplit(".", 1)[-1]
        if ext == "flac":
            f = FLAC(path)
            f['lyrics'] = lyric_text
            f.save()
        else:  # mp3
            f = MP3(path)
            if not f.tags:
                from mutagen.id3 import ID3
                f.tags = ID3()
            from mutagen.id3 import USLT
            f.tags.add(USLT(encoding=3, lang='chi', desc='', text=lyric_text))
            f.save()
        return True, "OK"
    except Exception as e:
        return False, str(e)

def search_cover_and_lyric(kw, existing_duration):
    """搜索封面和歌词"""
    primary = [(search_qq, "QQ音乐", fetch_qq_lyric),
               (search_netease, "网易云", fetch_netease_lyric)]
    fallback = [(search_migu, "咪咕", None),
                (search_kuwo, "酷我", None)]

    for fn, name, lyric_fn in primary + fallback:
        try:
            res = fn(kw)
            if not res:
                continue

            # 主力源用时长匹配
            for s in res:
                if existing_duration and s.get("duration"):
                    if abs(existing_duration - s["duration"]) <= 3:
                        img_url = s.get("album_img")
                        song_id = s.get("id")
                        lyric = None
                        if lyric_fn and song_id:
                            lyric = lyric_fn(song_id)
                        return img_url, lyric, name
                # 保底源或无时长时取首条
                elif s.get("album_img"):
                    return s.get("album_img"), None, name
        except:
            continue
    return None, None, None

def process_file(path):
    """处理单个文件"""
    need_cover = not has_cover(path)
    need_lyric = not has_lyric(path)

    if not need_cover and not need_lyric:
        return "skip", "已有封面和歌词"

    # 读取现有 tag
    existing = read_existing(path)
    title = existing.get("title")
    artist = existing.get("artist")
    duration = existing.get("duration")

    # 必须已有 title 或 artist
    if not title and not artist:
        artist_fn, title_fn = parse_name(path)
        kw = f"{title_fn} {artist_fn}".strip()
        if not kw:
            return "fail", "无 tag 且文件名无效"
    else:
        title = title if isinstance(title, str) else (title[0] if title else "")
        artist = artist if isinstance(artist, str) else (artist[0] if artist else "")
        kw = f"{title} {artist}".strip()

    # 搜索
    img_url, lyric, source = search_cover_and_lyric(kw, duration)

    results = []

    # 写入封面
    if need_cover and img_url:
        ok, msg = write_cover_only(path, img_url)
        if ok:
            results.append(f"封面{msg}")
        else:
            results.append(f"封面失败:{msg}")
    elif not need_cover:
        results.append("封面已存在")
    else:
        results.append("封面未找到")

    # 写入歌词
    if need_lyric and lyric:
        ok, msg = write_lyric_only(path, lyric)
        if ok:
            results.append(f"歌词{len(lyric)//1024}KB")
        else:
            results.append(f"歌词失败:{msg}")
    elif not need_lyric:
        results.append("歌词已存在")
    else:
        results.append("歌词未找到")

    status = "success" if (not need_cover or img_url) and (not need_lyric or lyric) else "partial"
    return status, f" | ".join(results) + f" ({source})" if source else " | ".join(results)

def main():
    if len(sys.argv) < 2:
        print("用法: python add_cover_lyric.py <文件或目录>")
        sys.exit(1)

    target = sys.argv[1]

    # 判断是文件还是目录
    if os.path.isfile(target):
        files = [target]
    else:
        files = []
        for ext in ["*.flac", "*.mp3", "*.m4a"]:
            files.extend(glob.glob(os.path.join(target, "**", ext), recursive=True))

    print(f"\n========== 补封面+歌词工具 ==========")
    print(f"找到 {len(files)} 个音频文件\n")

    stats = {"success": 0, "partial": 0, "skip": 0, "fail": 0}

    for idx, path in enumerate(files, 1):
        print(f"[{idx}/{len(files)}] {os.path.basename(path)}")
        status, msg = process_file(path)
        print(f"  → {msg}")
        stats[status] = stats.get(status, 0) + 1

    print(f"\n========== 统计 ==========")
    print(f"完全成功: {stats['success']}  部分成功: {stats.get('partial', 0)}  跳过: {stats['skip']}  失败: {stats['fail']}")

if __name__ == "__main__":
    main()
