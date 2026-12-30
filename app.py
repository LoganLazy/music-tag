"""音乐标签工具。python app.py 启动本地网页。"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
from urllib.parse import urlparse
import webbrowser

import history
from audio_tags import FIELDS, file_version, read_existing
from inspection import check_timeline, duplicate_groups, local_media
from library import checked_path, list_audio, move_failed as api_move_failed
from providers import fetch_lyric
from scrape import apply_candidate as api_apply, candidates, clear_search_cache, process_file


def api_scan(dir_path) -> dict:
    files = list_audio(dir_path)
    root = str(Path(dir_path).resolve())
    items = []
    for path in files:
        item = {"path": path, "rel": os.path.relpath(path, root), "missing": []}
        try:
            item["version"] = file_version(path)
            existing = read_existing(path)
            item["existing"] = existing
            item["missing"] = [k for k in FIELDS if not existing[k]]
        except Exception as exc:
            item["error"] = str(exc)
        items.append(item)
    return {"dir": root, "total": len(files), "items": items}


def api_candidates(path, keyword=None, *, sources=None, refresh=False):
    version = file_version(path)
    existing = read_existing(path)
    return {"path": path, "version": version, "existing": existing,
            **candidates(path, existing, keyword, manual=True, sources=sources, refresh=refresh)}


def preview_media(root, data, local):
    path = checked_path(root, data["path"])
    version = data.get("version")
    if file_version(path) != version:
        raise ValueError("文件已变化，请重新扫描")
    duration = read_existing(path)["duration"]
    result = local_media(path) if local else {"lyric": fetch_lyric(data["cand"])}
    if file_version(path) != version:
        raise ValueError("文件已变化，请重新扫描")
    return {**result, "timeline": check_timeline(result["lyric"], duration)}


def api_pick_folder():
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    try:
        root.withdraw()
        root.attributes("-topmost", True)
        return {"path": filedialog.askdirectory(title="选择音乐文件夹") or ""}
    finally:
        root.destroy()


# 同一进程的多个页面也不能并发改写或移动文件。
_write_lock = threading.Lock()


def dispatch(route, data) -> dict:
    if route == "/api/pick_folder":
        return api_pick_folder()
    root = data.get("dir", "")
    if route == "/api/scan":
        return api_scan(root)
    if route == "/api/history":
        return {"entries": history.entries(root)}
    if route == "/api/duplicates":
        return duplicate_groups(root)
    if route in ("/api/media", "/api/lyric"):
        return preview_media(root, data, route == "/api/media")
    if route == "/api/clear_cache":
        clear_search_cache()
        return {"ok": True}
    sources = data.get("sources")
    refresh = data.get("refresh") is True
    if route == "/api/candidates":
        return api_candidates(checked_path(root, data["path"]), data.get("keyword"),
                              sources=sources, refresh=refresh)
    if route == "/api/scrape" and data.get("dry") is True:
        field = data.get("field")
        if field and field not in FIELDS:
            raise ValueError("未知标签字段")
        path = checked_path(root, data["path"])
        version = file_version(path)
        stale = {"path": path, "status": "review", "msg": "文件已变化，请重新扫描", "stale": True}
        if data.get("version", version) != version:
            return stale
        result = process_file(path, (field,) if field else FIELDS, dry=True, sources=sources, refresh=refresh)
        if result.get("version") != version or file_version(path) != version:
            return stale
        if "existing" in result:
            result["missing"] = [key for key in FIELDS if not result["existing"][key]]
        return result
    with _write_lock:
        if route == "/api/undo":
            return history.undo(root, data["ids"])
        journal = history.ChangeBatch(root, data.get("batch"))
        if route == "/api/move_failed":
            return api_move_failed(root, data["paths"], data.get("versions", {}), journal=journal)
        path = checked_path(root, data["path"])
        if route == "/api/scrape":
            return process_file(path, journal=journal, sources=sources, refresh=refresh)
        if route == "/api/apply":
            if not data.get("version") or not isinstance(data.get("fields"), list):
                raise ValueError("请先预览并选择字段")
            return api_apply(path, data["cand"], data["fields"], version=data["version"],
                             overwrite=data.get("overwrite") is True, journal=journal,
                             preview_lyric=data.get("preview_lyric"))
    raise ValueError("未知操作")


class Handler(BaseHTTPRequestHandler):
    def _send(self, obj, ctype="application/json"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(200)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            pass

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(Path(__file__).with_name("index.html").read_bytes(), "text/html")
        elif path in ("/app.js", "/tasks.js", "/media.js", "/app.css", "/media.css"):
            mime = "text/css" if path.endswith(".css") else "text/javascript"
            self._send(Path(__file__).with_name(path[1:]).read_bytes(), mime)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.headers.get_content_type() != "application/json":
            self.send_error(415)
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 8 * 1024 * 1024:
                raise ValueError("请求大小不正确")
            data = json.loads(self.rfile.read(length))
            self._send(dispatch(urlparse(self.path).path, data))
        except Exception as exc:
            self._send({"error": str(exc)})


def main():
    url = "http://127.0.0.1:8000"
    with ThreadingHTTPServer(("127.0.0.1", 8000), Handler) as server:
        print(f"音乐刮削工具已启动：{url}，按 Ctrl+C 停止。")
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\n已停止。")


if __name__ == "__main__":
    main()
