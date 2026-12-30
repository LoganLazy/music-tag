"""音乐标签工具。python app.py 启动本地网页。"""
import argparse
import errno
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile
import threading
import traceback
from urllib.parse import urlparse
import webbrowser

import history
from audio_tags import FIELDS, file_version, read_existing
from inspection import check_timeline, duplicate_groups, local_media
from library import checked_path, list_audio, move_failed as api_move_failed
from product import NAME, VERSION, WEB_FILES, data_dir
from providers import fetch_lyric
from scrape import apply_candidate as api_apply, candidates, clear_search_cache, process_file


log = logging.getLogger("music-tag")
log.propagate = False
ASSETS = Path(__file__).resolve().parent


def configure_log(path):
    handler = RotatingFileHandler(path, maxBytes=1024 * 1024, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.setLevel(logging.INFO)
    log.addHandler(handler)
    return handler


def log_error(action, exc):
    # 不写异常正文、请求参数或本地路径。模块、行号和错误类型可用于定位。
    frames = traceback.extract_tb(exc.__traceback__)
    site = " > ".join(f"{Path(f.filename).name}:{f.lineno}" for f in frames[-4:])
    log.error("%s %s errno=%s %s", action, type(exc).__name__, getattr(exc, "errno", "-"), site)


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


class LocalServer(ThreadingHTTPServer):
    # 正常退出等待已接收的写入、移动和撤销请求结束。
    daemon_threads = False

    if sys.platform == "win32":
        # Windows 的 SO_REUSEADDR 允许另一进程抢占已绑定的端口。
        allow_reuse_address = False

        def server_bind(self):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()

    def handle_error(self, request, client_address):
        log_error("connection", sys.exception())


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, format, *args):
        # 默认访问日志会记录完整 URL，改为只记录业务摘要。
        pass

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
        name = urlparse(self.path).path.removeprefix("/") or "index.html"
        if name not in WEB_FILES:
            self.send_error(404)
            return
        try:
            body = (ASSETS / name).read_bytes()
        except OSError as exc:
            log_error(name, exc)
            self.send_error(500, "Missing application resource")
            return
        if name == "index.html":
            body = body.replace(b"{{VERSION}}", VERSION.encode("ascii"))
        self._send(body, WEB_FILES[name])

    def do_POST(self):
        if self.headers.get_content_type() != "application/json":
            self.send_error(415)
            return
        route = urlparse(self.path).path
        action = route.removeprefix("/api/")
        if action not in ("scan", "candidates", "pick_folder", "history", "duplicates", "media",
                          "lyric", "clear_cache", "scrape", "apply", "move_failed", "undo"):
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 8 * 1024 * 1024:
                raise ValueError("请求大小不正确")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("请求格式不正确，请刷新页面后重试")
            result = dispatch(route, data)
        except Exception as exc:
            log_error(action, exc)
            if action == "pick_folder":
                message = "无法打开文件夹选择器，请直接粘贴音乐目录路径"
            elif isinstance(exc, PermissionError):
                message = "没有访问权限，请检查文件权限和占用情况"
            elif isinstance(exc, sqlite3.Error):
                message = "无法访问撤销历史，请检查数据目录的权限和剩余空间"
            elif isinstance(exc, (KeyError, TypeError, json.JSONDecodeError, UnicodeError)):
                message = "请求格式不正确，请刷新页面后重试"
            elif isinstance(exc, ValueError):
                message = str(exc)
            else:
                message = f"操作失败（{type(exc).__name__}），请查看启动窗口提示的日志"
            self._send({"error": message})
            return
        status = result.get("status", "error" if result.get("error") else "ok")
        errors = len(result.get("errors", ()))
        if action == "scan":
            errors += sum("error" in item for item in result["items"])
        level = logging.WARNING if errors or status in ("error", "fail", "partial") else logging.INFO
        log.log(level, "%s status=%s errors=%d", action, status, errors)
        self._send(result)


def port_number(text):
    port = int(text)
    if not 1 <= port <= 65535:
        raise ValueError("端口必须在 1 到 65535 之间")
    return port


def open_browser(url):
    try:
        if webbrowser.open(url):
            return
    except Exception as exc:
        log_error("browser", exc)
    print(f"未能打开默认浏览器，请手动访问 {url}", flush=True)


def diagnose(folder):
    import tkinter as tk
    import ssl
    import certifi
    from PIL import Image
    from Crypto.Cipher import AES

    print(f"{NAME} v{VERSION} · Python {sys.version.split()[0]} · {sys.platform}")
    # 离线检查打包后容易缺失的动态库、证书和资源，不打开真实历史库。
    ssl.create_default_context(cafile=certifi.where())
    AES.new(os.urandom(16), AES.MODE_CBC)
    with tempfile.TemporaryDirectory(dir=folder) as work:
        db = sqlite3.connect(Path(work) / "check.db")
        try:
            db.execute("CREATE TABLE test (id INTEGER)")
        finally:
            db.close()
    with Image.open(ASSETS / "favicon.ico") as icon:
        icon.load()
    root = tk.Tk()
    try:
        root.withdraw()
        if sys.platform == "win32":
            root.iconbitmap(str(ASSETS / "favicon.ico"))
    finally:
        root.destroy()
    print("离线自检通过：网页资源、图标、目录选择组件、SQLite、TLS 证书、加密组件。")
    log.info("diagnose ok")


def serve(server, no_browser):
    url = f"http://127.0.0.1:{server.server_port}"
    worker = threading.Thread(target=server.serve_forever)
    worker.start()
    try:
        log.info("ready port=%d", server.server_port)
        print(f"{NAME} v{VERSION} 已启动：{url}", flush=True)
        print("请保留此窗口。结束时输入 q 并按回车，或按 Ctrl+C。", flush=True)
        if not no_browser:
            open_browser(url)
        if sys.stdin:
            for line in sys.stdin:
                if line.strip().lower() == "q":
                    return
        worker.join()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        worker.join()


def main():
    parser = argparse.ArgumentParser(description=f"{NAME} 本地音乐标签工具")
    parser.add_argument("--version", action="version", version=f"{NAME} {VERSION}")
    parser.add_argument("--diagnose", action="store_true", help="离线检查运行环境，不启动服务")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--port", type=port_number, default=8000, help="本地端口，默认 8000")
    args = parser.parse_args()
    folder = data_dir()
    logfile = folder / "music-tag.log"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        configure_log(logfile)
    except OSError:
        print(f"无法写入数据目录：{folder}。请检查权限和剩余空间。", file=sys.stderr)
        return 1
    log.info("start version=%s python=%s", VERSION, sys.version.split()[0])
    print(f"运行日志：{logfile}", flush=True)
    try:
        for name in WEB_FILES:
            if not (ASSETS / name).is_file():
                raise FileNotFoundError(name)
        if args.diagnose:
            diagnose(folder)
            return 0
        try:
            server = LocalServer(("127.0.0.1", args.port), Handler)
        except OSError as exc:
            log_error(f"bind port={args.port}", exc)
            reason = "已被占用" if exc.errno == errno.EADDRINUSE or getattr(exc, "winerror", 0) == 10048 else "不可用"
            print(f"端口 {args.port} {reason}。请检查是否已启动 Music Tag，或用 --port 指定其他端口。", file=sys.stderr)
            return 1
        with server:
            serve(server, args.no_browser)
        print("Music Tag 已停止。")
        return 0
    except Exception as exc:
        log_error("diagnose" if args.diagnose else "startup", exc)
        print(f"启动或自检失败（{type(exc).__name__}），请检查程序文件和运行日志。", file=sys.stderr)
        return 1
    finally:
        log.info("exit")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    code = main()
    if code and getattr(sys, "frozen", False) and sys.stdin and sys.stdin.isatty():
        input("按回车退出…")
    raise SystemExit(code)
