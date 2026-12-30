# -*- coding: utf-8 -*-
"""音乐元数据与歌词来源。"""
import json, uuid
from json import dumps
from os import urandom
from base64 import b64encode
from binascii import hexlify

import time
import requests
from Crypto.Cipher import AES

def _post(url, **kw):
    try:
        return requests.post(url, timeout=10, **kw)
    except (requests.Timeout, requests.ConnectionError):
        time.sleep(0.5)
        return requests.post(url, timeout=10, **kw)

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
    url = "https://m.music.migu.cn/migu/remoting/scr_search_tag"
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:80.0) Gecko/20100101 Firefox/80.0',
        'Referer': 'https://m.music.migu.cn/'
    }
    r = requests.get(url, params={"rows": limit, "type": 2, "keyword": keyword, "pgc": 1},
                     headers=headers, timeout=10)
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
