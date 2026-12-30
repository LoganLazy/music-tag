"""单曲和批处理共用的搜索、预览、写入与回读。"""
import argparse
from pathlib import Path
import re

from audio_tags import FIELDS, file_version, read_existing, write_all
from history import ChangeBatch
from library import checked_path
from matching import assess
from providers import fetch_lyric, search_kuwo, search_migu, search_netease, search_qq
from search_cache import SearchCache


SOURCES = ["QQ音乐", "网易云", "咪咕", "酷我"]
_LYRIC_SOURCES = ("QQ音乐", "网易云")
_cache = SearchCache()


def clear_search_cache():
    _cache.clear()


def validate_sources(sources):
    if sources is None:
        return list(SOURCES)
    if not isinstance(sources, list) or not sources:
        raise ValueError("请选择至少一个数据源")
    if any(name not in SOURCES for name in sources):
        raise ValueError("未知数据源")
    if len(set(sources)) != len(sources):
        raise ValueError("数据源重复")
    return sources.copy()


def parse_name(path):
    base = re.sub(r"_(?:H|L|EM)$", "", Path(path).stem)
    artist, _, title = base.partition(" - ")
    return (artist.strip(), title.strip()) if title else ("", base.strip())


def _offers(song, key):
    if key == "lyric":
        return bool(song.get("id")) and song.get("source") in _LYRIC_SOURCES
    value = str(song.get("album_img" if key == "cover" else key) or "").strip()
    return bool(re.fullmatch(r"[0-9]{4}", value)) if key == "year" else bool(value)


def candidates(path, existing, keyword=None, *, manual=False, missing=(), sources=None, refresh=False):
    sources = validate_sources(sources)
    artist, title = parse_name(path)
    local = dict(existing, title=existing["title"] or title, artist=existing["artist"] or artist,
                 filename_title=title)
    keyword = (keyword or "").strip() or f"{local['title']} {local['artist']}".strip()
    if not keyword:
        raise ValueError("缺少搜索关键词")
    providers = {"QQ音乐": search_qq, "网易云": search_netease, "咪咕": search_migu, "酷我": search_kuwo}

    # 手动一次提交所有源；自动按优先级逐一提交，可提前停止。
    queries = ((source, _cache.submit(source, keyword, providers[source], refresh=refresh))
               for source in sources)
    results, errors = [], []
    for i, (source, query) in enumerate(list(queries) if manual else queries):
        try:
            # 按实际查询的来源排序和取歌词，不依赖结果里的显示名。
            matches = [dict(song, source=source, **assess(local, song)) for song in query.result()]
        except Exception as exc:
            errors.append(f"{source}: {exc}")
        else:
            results.extend(matches)
        if not manual and any(s["confident"] and any(_offers(s, k) for k in missing) for s in results):
            if tuple(missing) != ("lyric",) or not any(s in _LYRIC_SOURCES for s in sources[i + 1:]):
                break
    results.sort(key=lambda s: (s["confident"], s["score"]), reverse=True)
    return {"keyword": keyword, "candidates": results, "errors": errors}


def _description(song):
    return f"{song['title']} / {song['artist']}（{song['source']}）"


def _missing(existing, fields):
    return [k for k in fields if not existing[k]]


def _save(path, candidate, selected, scope, version, overwrite, journal, lyric_options=(),
          *, preview_lyric=None):
    meta = {}
    for key in selected:
        if key != "lyric":
            name = "album_img" if key == "cover" else key
            if candidate.get(name):
                meta[name] = candidate[name]
    lyric = ""
    if "lyric" in selected:
        lyric = preview_lyric if isinstance(preview_lyric, str) else fetch_lyric(candidate)
    for alternative in lyric_options:
        if lyric:
            break
        candidate = alternative
        lyric = fetch_lyric(candidate)
    if file_version(path) != version:
        raise ValueError("文件已变化，请重新扫描")
    wrote = write_all(path, meta, lyric, overwrite=overwrite, journal=journal, expected_version=version)
    after = read_existing(path)
    still = _missing(after, scope)
    saved = [k for k in wrote["written"] if after[k]]
    notes = list(wrote["errors"].values())
    if "lyric" in selected and not lyric:
        notes.append("未取得歌词")
    if not saved:
        status = "fail"
        notes.insert(0, "没有写入任何字段")
    elif still or notes or set(selected) - set(saved):
        status = "partial"
    else:
        status = "ok"
    return {"path": path, "status": status, "msg": " · ".join([_description(candidate), *notes]),
            "missing": still, "written": saved, "existing": after, "version": file_version(path)}


def apply_candidate(path, candidate, fields=None, *, overwrite=False, version=None, journal=None,
                    preview_lyric=None):
    """手动确认后只写勾选字段；状态反映整首歌是否已完整。"""
    try:
        current = file_version(path)
        if version is not None and current != version:
            raise ValueError("文件已变化，请重新扫描")
        existing = read_existing(path)
        selected = [k for k in FIELDS if (fields is None or k in fields)
                    and (overwrite or not existing[k])]
        if not selected:
            raise ValueError("没有选中可写的字段")
        return _save(path, candidate, selected, FIELDS, current, overwrite, journal,
                     preview_lyric=preview_lyric)
    except Exception as exc:
        return {"path": path, "status": "fail", "msg": str(exc)}


def process_file(path, fields=FIELDS, *, dry=False, keyword=None, journal=None,
                 sources=None, refresh=False) -> dict:
    """自动模式从不覆盖已有值，也不写入未经确认的候选。"""
    sources = validate_sources(sources)
    result = {"path": path, "status": "fail", "missing": []}
    try:
        version = file_version(path)
        existing = read_existing(path)
        missing = _missing(existing, fields)
        result.update(existing=existing, version=version, missing=missing)
        if not missing:
            return dict(result, status="skip", msg="已完整")
        search = candidates(path, existing, keyword, missing=missing, sources=sources, refresh=refresh)
        if not search["candidates"]:
            return dict(result, msg="；".join(search["errors"]) or "无匹配", movable=not search["errors"])
        usable = [s for s in search["candidates"] if s["confident"] and any(_offers(s, k) for k in missing)]
        if not usable:
            best = search["candidates"][0]
            reason = "候选没有可补字段" if best["confident"] else best["reason"]
            return dict(result, status="review", msg=reason, candidate=best)
        # 只补歌词可能同时命中多源；优先级先于同源内的分数。
        usable.sort(key=lambda s: sources.index(s["source"]))
        best = usable[0]
        if dry:
            return dict(result, status="preview", candidate=best, msg=_description(best))
        return _save(path, best, missing, fields, version, False, journal,
                     lyric_options=usable[1:] if missing == ["lyric"] else ())
    except Exception as exc:
        return dict(result, msg=str(exc))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="补全单个音频文件的缺失标签和封面")
    parser.add_argument("path")
    parser.add_argument("--dry", action="store_true", help="仅预览，不写入文件")
    args = parser.parse_args()
    path = Path(args.path).absolute()
    try:
        path = checked_path(path.parent, path)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    result = process_file(path, FIELDS[:-1], dry=args.dry, journal=ChangeBatch(Path(path).parent))
    print(f"[{result['status']}] {result['msg']}")
    if result["missing"]:
        print("缺失字段：", "、".join(result["missing"]))
    if result["status"] == "fail":
        raise SystemExit(1)
