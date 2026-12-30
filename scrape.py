# -*- coding: utf-8 -*-
"""独立音乐刮削器：网易云(weapi) + QQ音乐 双源。
用法: python scrape.py "音频文件路径"
逻辑复刻自 music-tag-web 的 MusicResource。
"""
import sys, os, json, base64, uuid
from json import dumps
from os import urandom
from base64 import b64encode
from binascii import hexlify
from hashlib import md5

import time
import requests
from Crypto.Cipher import AES

def _post(url, **kw):
    last = None
    for i in range(2):  # 降到2次
        try:
            return requests.post(url, timeout=10, **kw)  # 10秒超时
        except Exception as e:
            last = e
            if i == 0: time.sleep(0.5)
    raise last
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.oggvorbis import OggVorbis

# ---------------- 网易云 weapi 加密 (复刻 encrypt.py) ----------------
MODULUS = ("00e0b509f6259df8642dbc35662901477df22677ec152b5ff68ace615bb7"
           "b725152b3ab17a876aea8a5aa76d2e417629ec4ee341f56135fccf695280"
           "104e0312ecbda92557c93870114af6c9d05c4f7f0c3685b7a46bee255932"
           "575cce10b424d813cfe4875d3e82047b97ddef52741d546b8e289dc6935b"
           "3ece0462db0a22b8e7")
PUBKEY = "010001"
NONCE = b"0CoJUm6Qyw8W8jud"

def _aes(text, key, iv_b64=False):
    pad = 16 - len(text) % 16
    text = text + bytearray([pad] * pad)
    enc = AES.new(key, AES.MODE_CBC, b"0102030405060708")
    ct = enc.encrypt(text)
    return b64encode(ct)

def _rsa(text, pubkey, modulus):
    text = text[::-1]
    rs = pow(int(hexlify(text), 16), int(pubkey, 16), int(modulus, 16))
    return format(rs, "x").zfill(256)

def we_encrypt(obj):
    data = dumps(obj).encode("utf-8")
    secret = hexlify(urandom(16))[:16]
    params = _aes(_aes(data, NONCE), secret)
    return {"params": params, "encSecKey": _rsa(secret, PUBKEY, MODULUS)}

# ---------------- 网易云搜索 ----------------
def search_netease(keyword, limit=5):
    payload = {"s": keyword, "type": "1", "limit": str(limit), "offset": "0"}
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Content-Type": "application/x-www-form-urlencoded",
        "Referer": "https://music.163.com/",
    }
    r = _post("https://music.163.com/weapi/cloudsearch/get/web",
              data=we_encrypt(payload), headers=headers)
    songs = r.json().get("result", {}).get("songs", [])
    out = []
    for s in songs:
        ar = s.get("ar", [])
        al = s.get("al", {})
        pub = s.get("publishTime", 0)
        import datetime
        year = ""
        if pub:
            try: year = datetime.datetime.utcfromtimestamp(pub/1000).strftime("%Y")
            except: year = ""
        out.append({
            "source": "网易云", "id": s.get("id"),
            "title": s.get("name", ""),
            "artist": ",".join(a.get("name", "") for a in ar),
            "album": al.get("name", ""),
            "album_img": al.get("picUrl", ""),
            "year": year,
            "duration": round(s.get("dt", 0)/1000),
        })
    return out

# ---------------- 咪咕音乐搜索 ----------------
def search_migu(keyword, limit=10):
    url = f"https://m.music.migu.cn/migu/remoting/scr_search_tag?rows={limit}&type=2&keyword={keyword}&pgc=1"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:80.0) Gecko/20100101 Firefox/80.0',
        'Referer': 'https://m.music.migu.cn/'
    }
    r = requests.get(url, headers=headers, timeout=10)
    songs = r.json().get("musics", [])
    out = []
    for s in songs:
        out.append({
            "source": "咪咕", "id": s.get("copyrightId"),
            "title": s.get("songName", ""),
            "artist": s.get("singerName", ""),
            "album": s.get("albumName", ""),
            "album_img": s.get("cover", ""),
            "year": "",
            "duration": 0,  # 咪咕不返回时长
        })
    return out

# ---------------- 酷我音乐搜索 ----------------
def search_kuwo(keyword, limit=10):
    import hashlib, random
    charset = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    token = ''.join(random.choices(charset, k=32))
    sha1 = hashlib.sha1(token.encode()).hexdigest()
    cross = hashlib.md5(sha1.encode()).hexdigest()

    url = 'http://www.kuwo.cn/api/www/search/searchMusicBykeyWord'
    headers = {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
        'Referer': 'http://www.kuwo.cn/',
        'Cross': cross,
        'Cookie': f'Hm_token={token}'
    }
    params = {'key': keyword, 'pn': 1, 'rn': limit, 'httpsStatus': 1}
    r = requests.get(url, params=params, headers=headers, timeout=10)
    songs = r.json().get('data', {}).get('list', [])
    out = []
    for s in songs:
        out.append({
            "source": "酷我", "id": s.get("rid"),
            "title": s.get("name", ""),
            "artist": s.get("artist", ""),
            "album": s.get("album", ""),
            "album_img": s.get("albumpic", ""),
            "year": "",
            "duration": 0,
        })
    return out

# ---------------- QQ音乐搜索 ----------------
def search_qq(keyword, limit=5):
    url = "https://u.y.qq.com/cgi-bin/musicu.fcg"
    data = {
        "comm": {"ct": "6", "cv": "80600", "tmeAppID": "qqmusic"},
        "req": {
            "module": "music.search.SearchCgiService",
            "method": "DoSearchForQQMusicDesktop",
            "param": {"num_per_page": limit, "page_num": 1, "remoteplace": "txt.mac.search",
                      "search_type": 0, "query": keyword, "grp": 1,
                      "searchid": str(uuid.uuid1()), "nqc_flag": 0}
        }
    }
    headers = {
        "referer": "https://y.qq.com/portal/profile.html",
        "Content-Type": "json/application;charset=utf-8",
        "user-agent": "QQMusic/73222 CFNetwork/1406.0.3 Darwin/22.4.0",
    }
    r = _post(url, data=json.dumps(data, ensure_ascii=False).encode("utf-8"),
              headers=headers)
    lst = r.json()["req"]["data"]["body"]["song"]["list"]
    out = []
    for i in lst:
        mid = i.get("album", {}).get("mid", "")
        img = f"https://y.qq.com/music/photo_new/T002R500x500M000{mid}.jpg" if mid else ""
        out.append({
            "source": "QQ音乐", "id": i.get("mid"),
            "title": i.get("title", ""),
            "artist": ",".join(s.get("name", "") for s in i.get("singer", [])),
            "album": i.get("album", {}).get("name", ""),
            "album_img": img,
            "year": str(i.get("time_public", "") or "")[:4],
            "duration": i.get("interval", 0),
        })
    return out

# ---------------- 歌词获取 ----------------
def get_netease_lyric(song_id):
    """网易云歌词：返回 (lrc, tlyric) 原文+翻译，取不到返回 ('', '')"""
    url = f"https://music.163.com/api/song/lyric?os=pc&id={song_id}&lv=-1&kv=-1&tv=-1"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://music.163.com/",
    }
    r = requests.get(url, headers=headers, timeout=10)
    j = r.json()
    lrc = (j.get("lrc") or {}).get("lyric", "") or ""
    tlyric = (j.get("tlyric") or {}).get("lyric", "") or ""
    return lrc, tlyric

def get_qq_lyric(song_mid):
    """QQ音乐歌词：nobase64 直接返回文本，取不到返回 ('', '')"""
    url = "https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg"
    params = {"songmid": song_mid, "format": "json", "nobase64": 1, "g_tk": 5381}
    headers = {"Referer": "https://y.qq.com/", "User-Agent": "Mozilla/5.0"}
    r = requests.get(url, params=params, headers=headers, timeout=10)
    j = r.json()
    lrc = j.get("lyric", "") or ""
    tlyric = j.get("trans", "") or ""
    return lrc, tlyric

def fetch_lyric(meta):
    """根据 meta 的来源+id 取歌词，返回歌词文本(可能含翻译合并)。"""
    src = meta.get("source")
    sid = meta.get("id")
    if not sid:
        return ""
    try:
        if src == "网易云":
            lrc, _ = get_netease_lyric(sid)
        elif src == "QQ音乐":
            lrc, _ = get_qq_lyric(sid)
        else:
            return ""
        return lrc.strip()
    except Exception:
        return ""

def write_lyric(path, lyric):
    """只写歌词，不动其他 tag。"""
    ext = path.lower().rsplit(".", 1)[-1]
    if ext == "flac":
        f = FLAC(path)
        f["lyrics"] = lyric
        f.save()
    elif ext == "ogg":
        f = OggVorbis(path)
        f["lyrics"] = lyric
        f.save()
    else:  # mp3
        from mutagen.id3 import USLT
        f = MP3(path)
        if f.tags is None:
            f.add_tags()
        f.tags.delall("USLT")
        f.tags.add(USLT(encoding=3, lang="chi", desc="", text=lyric))
        f.save()

# ---------------- 整合写入：一次写全部字段 ----------------
def write_all(path, meta, lyric=None):
    """一次写入所有字段：title/artist/album/year + 封面 + 歌词。
    返回 dict 记录各字段是否写入成功。"""
    ext = path.lower().rsplit(".", 1)[-1]
    result = {"tag": False, "cover": False, "lyric": False}
    if ext == "flac":
        f = FLAC(path)
    elif ext == "ogg":
        f = OggVorbis(path)
    else:
        f = MP3(path)
    if ext not in ("flac", "ogg") and f.tags is None:
        f.add_tags()

    # 基础 tag
    if meta.get("title"):  f["title"] = meta["title"] if ext == "flac" else meta["title"]
    if meta.get("artist"): f["artist"] = meta["artist"]
    if meta.get("album"):  f["album"] = meta["album"]
    if meta.get("year"):
        if ext == "flac":
            f["date"] = str(meta["year"])
        else:
            from mutagen.id3 import TDRC
            f.tags.setall("TDRC", [TDRC(encoding=3, text=str(meta["year"]))])
    if ext not in ("flac", "ogg"):
        # mp3 的 title/artist/album 用 ID3 帧
        from mutagen.id3 import TIT2, TPE1, TALB
        if meta.get("title"):  f.tags.setall("TIT2", [TIT2(encoding=3, text=meta["title"])])
        if meta.get("artist"): f.tags.setall("TPE1", [TPE1(encoding=3, text=meta["artist"])])
        if meta.get("album"):  f.tags.setall("TALB", [TALB(encoding=3, text=meta["album"])])
    result["tag"] = True

    # 封面
    if meta.get("album_img"):
        try:
            img_r = requests.get(meta["album_img"], timeout=15)
            if img_r.status_code == 200:
                data = img_r.content
                # 大图压缩到 <2MB
                if len(data) > 2 * 1024 * 1024:
                    try:
                        from PIL import Image
                        from io import BytesIO
                        im = Image.open(BytesIO(data)).convert("RGB")
                        im.thumbnail((1000, 1000))
                        buf = BytesIO(); im.save(buf, "JPEG", quality=88)
                        data = buf.getvalue()
                    except Exception:
                        pass
                if ext == "flac":
                    from mutagen.flac import Picture
                    pic = Picture()
                    pic.type = 3; pic.mime = "image/jpeg"; pic.data = data
                    f.clear_pictures(); f.add_picture(pic)
                elif ext == "mp3":
                    from mutagen.id3 import APIC
                    f.tags.delall("APIC")
                    f.tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="", data=data))
                result["cover"] = True
        except Exception:
            pass

    # 歌词
    if lyric and lyric.strip():
        if ext in ("flac", "ogg"):
            f["lyrics"] = lyric.strip()
        else:
            from mutagen.id3 import USLT
            f.tags.delall("USLT")
            f.tags.add(USLT(encoding=3, lang="chi", desc="", text=lyric.strip()))
        result["lyric"] = True

    f.save()
    return result

# ---------------- 整合刮削引擎：搜索+匹配一体，供 Web/批量调用 ----------------
def scrape_one(path, want_lyric=True):
    """对单个文件完整刮削：搜索四源 → 时长匹配 → 返回 (meta, lyric, matched_desc)。
    未匹配返回 (None, None, None)。不写文件，只负责搜。"""
    artist, title = parse_name(path)
    existing = read_existing(path)
    dur = existing.get("duration")
    kw = f"{title} {artist}".strip()
    if not kw:
        return None, None, None

    primary = [(search_netease, "网易云"), (search_qq, "QQ音乐")]
    fallback = [(search_migu, "咪咕"), (search_kuwo, "酷我")]

    best = None
    for fn, name in primary:
        try:
            res = fn(kw)
        except Exception:
            continue
        for s in res:
            if dur and s.get("duration") and abs(dur - s["duration"]) <= 3:
                best = s
                break
        if best:
            break
    # 主力全没匹配上，用主力首条（歌名对上通常没错）
    if not best:
        for fn, name in primary:
            try:
                res = fn(kw)
                if res:
                    best = res[0]
                    break
            except Exception:
                continue
    # 保底源
    if not best:
        for fn, name in fallback:
            try:
                res = fn(kw)
                if res:
                    best = res[0]
                    break
            except Exception:
                continue

    if not best:
        return None, None, None

    # 取歌词
    lyric = ""
    if want_lyric:
        lyric = fetch_lyric(best)

    desc = f"{best['title']} / {best['artist']} ({best['source']})"
    return best, lyric, desc


# ---------------- 主流程 ----------------
def parse_name(path):
    base = os.path.splitext(os.path.basename(path))[0]
    if " - " in base:
        a, t = base.split(" - ", 1)
        return a.strip(), t.strip()
    return "", base.strip()

def read_existing(path):
    try:
        ext = path.lower().rsplit(".", 1)[-1]
        if ext == "flac":
            f = FLAC(path)
        elif ext == "ogg":
            f = OggVorbis(path)
        else:
            f = MP3(path)
        g = lambda k: (f.get(k) or [None])[0]
        return {"title": g("title"), "artist": g("artist"), "album": g("album"),
                "duration": round(f.info.length)}
    except Exception as e:
        return {"_err": str(e)}

def write_tags(path, meta):
    """写入 tag 到文件"""
    ext = path.lower().rsplit(".", 1)[-1]
    f = FLAC(path) if ext == "flac" else MP3(path)
    f["title"] = meta["title"]
    f["artist"] = meta["artist"]
    f["album"] = meta["album"]
    if meta.get("year"):
        f["date"] = meta["year"]

    # 下载封面
    if meta.get("album_img"):
        try:
            img_r = requests.get(meta["album_img"], timeout=15)
            if img_r.status_code == 200:
                from mutagen.flac import Picture
                from mutagen.id3 import APIC
                if ext == "flac":
                    pic = Picture()
                    pic.type = 3
                    pic.mime = "image/jpeg"
                    pic.data = img_r.content
                    f.clear_pictures()
                    f.add_picture(pic)
                else:  # mp3
                    f.tags.add(APIC(encoding=3, mime='image/jpeg', type=3, data=img_r.content))
                print(f"  [封面] 已写入 {len(img_r.content)//1024}KB")
        except Exception as e:
            print(f"  [封面] 下载失败 {e}")

    f.save()
    print(f"  [完成] tag 已写入\n")

def main():
    path = sys.argv[1]
    artist, title = parse_name(path)
    existing = read_existing(path)
    kw = f"{title} {artist}".strip()
    print(f"\n文件     : {os.path.basename(path)}")
    print(f"解析关键词: {kw}   时长 {existing.get('duration')}s")
    print(f"现有tag  : {existing}\n")

    # 主力源：网易云 + QQ音乐
    primary = [(search_netease, "网易云"), (search_qq, "QQ音乐")]
    # 保底源：咪咕 + 酷我（不提供时长，匹配度低）
    fallback = [(search_migu, "咪咕"), (search_kuwo, "酷我")]

    best_match = None
    all_sources = primary + fallback

    for fn, name in all_sources:
        is_fallback = (fn, name) in fallback
        if is_fallback and best_match:
            break  # 主力源已找到，跳过保底

        print(f"========== {name}{' (保底)' if is_fallback else ''} ==========")
        try:
            res = fn(kw)
        except Exception as e:
            print(f"  [失败] {e}\n")
            continue
        if not res:
            print(f"  无结果\n")
            continue

        for idx, s in enumerate(res, 1):
            mark = ""
            # 主力源用时长匹配，保底源用名字匹配
            if not is_fallback and existing.get("duration") and s.get("duration"):
                if abs(existing["duration"] - s["duration"]) <= 3:
                    mark = "  <== 时长匹配"
                    if not best_match:
                        best_match = s
            elif is_fallback and not best_match:
                # 保底源：第一条就选（没时长可验证）
                if idx == 1:
                    best_match = s
                    mark = "  <== 保底选用"

            dur_str = f"{s['duration']}s" if s.get("duration") else "N/A"
            print(f"  [{idx}] {s['title']} / {s['artist']} / {s['album']} / {s['year']} / {dur_str}{mark}")
            if s.get('album_img'):
                print(f"      封面: {s['album_img']}")
        print()

        if best_match:  # 找到就停
            break

    if best_match:
        print(f"========== 自动写入 ==========")
        print(f"  选中: {best_match['title']} / {best_match['artist']} / {best_match['album']}")
        print(f"  来源: {best_match['source']}")
        write_tags(path, best_match)
    else:
        print("  未找到时长匹配的结果，跳过写入\n")

if __name__ == "__main__":
    main()
