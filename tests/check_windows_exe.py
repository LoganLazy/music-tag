"""手动验收：.venv/Scripts/python.exe -B tests/check_windows_exe.py dist/MusicTag.exe"""
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from typing import Any


HOST = "127.0.0.1"
TITLE = "验收曲名Title47"
ARTIST = "验收歌手Artist83"
STEM = "静音样本Track29"
TIMEOUT = 60


def fixtures(root):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("生成静音样本需要本机 FFmpeg")
    names = set()
    for ext, codec in (("mp3", "libmp3lame"), ("flac", "flac"), ("ogg", "libvorbis")):
        name = f"{STEM}.{ext}"
        subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i", "anullsrc",
                        "-t", "1", "-c:a", codec, root / name], check=True, timeout=TIMEOUT)
        names.add(name)
    return names


def free_port():
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
        assert port >= 1024, port
        return port


@contextmanager
def server(command, cwd, env, port):
    # 只认本次子进程打印的完整地址，不用 HTTP 探测端口是否已就绪。
    url = re.compile(rf"http://127\.0\.0\.1:{port}(?!\d)")
    ready = threading.Event()
    output = []
    proc = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
    assert proc.stdin is not None

    def drain(stream):
        for line in stream:
            output.append(line)
            if stream is proc.stdout and url.search(line):
                ready.set()
        stream.close()

    readers = [threading.Thread(target=drain, args=(s,), daemon=True)
               for s in (proc.stdout, proc.stderr)]
    for reader in readers:
        reader.start()
    try:
        for _ in range(TIMEOUT):
            if ready.wait(1) or proc.poll() is not None:
                break
        if not ready.is_set() or proc.poll() is not None:
            raise RuntimeError("未正常启动：" + "".join(output))

        def request(path, data=None) -> Any:
            assert proc.poll() is None, "".join(output)
            with closing(HTTPConnection(HOST, port, timeout=10)) as conn:
                if data is None:
                    conn.request("GET", path)
                else:
                    conn.request("POST", path, json.dumps(data, ensure_ascii=False).encode(),
                                 {"Content-Type": "application/json"})
                response = conn.getresponse()
                body = response.read()
                assert response.status == 200 and body, (path, response.status, body[:200])
                return body if data is None else json.loads(body)

        yield request
    finally:
        try:
            if proc.poll() is None:
                proc.stdin.write("q\n")
                proc.stdin.flush()
                proc.wait(timeout=15)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            proc.stdin.close()
            for reader in readers:
                reader.join(timeout=2)
    assert proc.returncode == 0, "".join(output)


def scan(request, root, names, title):
    result = request("/api/scan", {"dir": str(root)})
    assert Path(result["dir"]) == root and result["total"] == len(result["items"]) == 3, result
    assert {item["rel"] for item in result["items"]} == names, result
    for item in result["items"]:
        assert Path(item["path"]) == root / item["rel"] and item["version"], item
        assert item["existing"]["duration"] == 1 and item["existing"]["title"] == title, item
        assert isinstance(item["missing"], list) and ("title" in item["missing"]) == (not title), item
    return result["items"]


def check_storage(base, local, root):
    folder = local / "MusicTag"
    for name in (".music-tag-history.sqlite3", "music-tag.log"):
        matches = list(base.rglob(name))
        assert matches == [folder / name] and matches[0].stat().st_size, matches
    log = (folder / "music-tag.log").read_text(encoding="utf-8")
    for marker in (base.name, root.name, STEM, TITLE, ARTIST):
        assert marker.casefold() not in log.casefold(), f"日志泄露：{marker}"


def check(source, base, version):
    exe = base / "单文件 安装目录" / "MusicTag.exe"
    cwd, temp, local, root = (base / name for name in ("工作目录", "Temp", "Local", "私人音乐 Library61"))
    for folder in (exe.parent, cwd, temp, local, root):
        folder.mkdir()
    shutil.copyfile(source, exe)
    names = fixtures(root)
    system = os.environ["SystemRoot"]
    env = dict(SystemRoot=system, WINDIR=system, PATH=str(Path(system) / "System32"),
               TEMP=str(temp), TMP=str(temp), LOCALAPPDATA=str(local))
    for tool in ("python.exe", "ffmpeg.exe"):
        assert not (Path(env["PATH"]) / tool).exists(), f"系统目录中存在 {tool}"

    def run(command, success=True):
        result = subprocess.run(command, cwd=cwd, env=env, capture_output=True,
                                encoding="utf-8", input="", timeout=TIMEOUT)
        output = result.stdout + result.stderr
        assert (result.returncode == 0) == success, (command, result.returncode, output)
        return output

    banner = run([exe, "--version"])
    assert version in banner, banner
    run([exe, "--diagnose"])
    port = free_port()
    command = [exe, "--no-browser", "--port", str(port)]
    directory = {"dir": str(root)}
    with server(command, cwd, env, port) as request:
        conflict = run(command, success=False)
        assert str(port) in conflict or "端口" in conflict, conflict
        assert version in request("/").decode("utf-8")
        for asset in ("app.css", "app.js", "media.css", "media.js", "tasks.js", "favicon.ico"):
            request("/" + asset)
        bad = request("/api/scan", {"dir": str(root / "不存在")})
        assert bad.get("error"), bad
        assert request("/api/history", directory)["entries"] == []
        for item in scan(request, root, names, ""):
            result = request("/api/apply", {
                **directory, "path": item["path"], "version": item["version"], "fields": ["title"],
                "cand": {"title": TITLE, "artist": ARTIST, "source": "测试"},
            })
            assert result["status"] == "partial" and result["written"] == ["title"], result
        scan(request, root, names, TITLE)
        rows = request("/api/history", directory)["entries"]
        assert len(rows) == 3 and {row["path"] for row in rows} == names, rows
        assert all(row["fields"] == ["title"] and not row["pending"] and not row["undone"]
                   for row in rows), rows
        check_storage(base, local, root)

    port = free_port()
    with server([exe, "--no-browser", "--port", str(port)], cwd, env, port) as request:
        assert request("/api/history", directory)["entries"] == rows
        ids = [row["id"] for row in rows]
        result = request("/api/undo", {**directory, "ids": ids})
        assert not result["errors"] and sorted(result["restored"]) == sorted(ids), result
        scan(request, root, names, "")
    check_storage(base, local, root)


if __name__ == "__main__":
    if sys.platform != "win32" or not __debug__ or len(sys.argv) != 2:
        raise SystemExit(__doc__)
    version = runpy.run_path(str(Path(__file__).resolve().parents[1] / "product.py"))["VERSION"]
    with tempfile.TemporaryDirectory(prefix="MusicTag-") as tmp:
        check(Path(sys.argv[1]).resolve(strict=True), Path(tmp).resolve(), version)
    print(f"MusicTag {version} Windows 单文件验收通过")
