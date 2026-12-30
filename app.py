# -*- coding: utf-8 -*-
"""音乐刮削 Web 工具：本地网页操作，一次补全 标题/艺术家/专辑/年份/封面/歌词。
用法: python app.py   然后浏览器打开 http://localhost:8000
- 选文件夹：调用系统原生对话框（tkinter）
- 扫描：列出目录下所有音频及缺失字段
- 一键刮削：逐个补全缺失字段（搜索四源 + 时长匹配）
- 手动匹配：自动没搞定的，列候选人工挑选
- 失败隔离：搜不到的移到 目录\\_未刮削成功\\
"""
import os, sys, json, glob, shutil, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scrape import (parse_name, read_existing, search_netease, search_qq,
                    search_migu, search_kuwo, get_qq_lyric, get_netease_lyric,
                    fetch_lyric, scrape_one, write_all)
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.id3 import ID3

EXTS = ["*.flac", "*.mp3", "*.m4a", "*.ape", "*.wav", "*.ogg"]
FAILED_DIR_NAME = "_未刮削成功"
FIELDS = ["title", "artist", "album", "year", "cover", "lyric"]

# ---------------- tag 检查 ----------------
def check_file(path):
    """返回该文件各字段是否已有：{title,artist,album,year,cover,lyric: bool}"""
    ext = path.lower().rsplit(".", 1)[-1]
    r = {k: False for k in FIELDS}
    try:
        if ext == "flac":
            f = FLAC(path)
            g = lambda k: (f.get(k) or [None])[0]
            r["title"] = bool(g("title"))
            r["artist"] = bool(g("artist"))
            r["album"] = bool(g("album"))
            r["year"] = bool(g("date") or g("year"))
            r["cover"] = len(f.pictures) > 0
            r["lyric"] = bool(g("lyrics") or g("unsyncedlyrics"))
        elif ext == "mp3":
            try:
                t = ID3(path)
            except Exception:
                return r
            gv = lambda fr: t.getall(fr)
            r["title"] = bool(gv("TIT2"))
            r["artist"] = bool(gv("TPE1"))
            r["album"] = bool(gv("TALB"))
            r["year"] = bool(gv("TDRC") or gv("TYER"))
            r["cover"] = bool(gv("APIC"))
            r["lyric"] = bool(gv("USLT") or gv("SYLT"))
    except Exception:
        pass
    return r

def list_audio(root):
    files = []
    for ext in EXTS:
        files.extend(glob.glob(os.path.join(root, "**", ext), recursive=True))
    # 排除已在失败文件夹里的
    files = [f for f in files if FAILED_DIR_NAME not in f.split(os.sep)]
    files.sort()
    return files

# ---------------- API 逻辑 ----------------
def api_scan(dir_path):
    if not dir_path or not os.path.isdir(dir_path):
        return {"error": "目录不存在"}
    files = list_audio(dir_path)
    items = []
    for p in files:
        chk = check_file(p)
        missing = [k for k in FIELDS if not chk[k]]
        items.append({
            "path": p,
            "rel": os.path.relpath(p, dir_path),
            "missing": missing,
        })
    return {"dir": dir_path, "total": len(files), "items": items}

def api_scrape(path):
    """补全单个文件缺失字段。返回状态。"""
    if not os.path.isfile(path):
        return {"path": path, "status": "fail", "msg": "文件不存在"}
    chk = check_file(path)
    missing = [k for k in FIELDS if not chk[k]]
    if not missing:
        return {"path": path, "status": "skip", "msg": "已完整", "missing": []}

    try:
        best, lyric, desc = scrape_one(path, want_lyric=("lyric" in missing))
    except Exception as e:
        return {"path": path, "status": "fail", "msg": f"搜索异常:{e}", "missing": missing}

    if not best:
        return {"path": path, "status": "fail", "msg": "无匹配", "missing": missing}

    # 只补缺失字段：把已有的字段从 meta 剔除，避免覆盖
    meta = dict(best)
    for k in ("title", "artist", "album", "year"):
        if k not in missing:
            meta.pop(k, None)
    if "cover" not in missing:
        meta.pop("album_img", None)
    use_lyric = lyric if ("lyric" in missing) else None

    try:
        wrote = write_all(path, meta, use_lyric)
    except Exception as e:
        return {"path": path, "status": "fail", "msg": f"写入异常:{e}", "missing": missing}

    # 重新检查是否还缺
    chk2 = check_file(path)
    still = [k for k in FIELDS if not chk2[k]]
    status = "ok" if not still else "partial"
    return {"path": path, "status": status, "msg": desc, "missing": still}

def api_candidates(path):
    """列出候选，供手动挑选。返回每个源的前几条。"""
    if not os.path.isfile(path):
        return {"error": "文件不存在"}
    artist, title = parse_name(path)
    existing = read_existing(path)
    dur = existing.get("duration")
    kw = f"{title} {artist}".strip()
    out = []
    for fn, name in [(search_qq, "QQ音乐"), (search_netease, "网易云"),
                     (search_migu, "咪咕"), (search_kuwo, "酷我")]:
        try:
            res = fn(kw)
        except Exception:
            continue
        for s in res[:5]:
            d = s.get("duration") or 0
            match = bool(dur and d and abs(dur - d) <= 3)
            out.append({
                "source": s.get("source"), "id": s.get("id"),
                "title": s.get("title"), "artist": s.get("artist"),
                "album": s.get("album"), "year": s.get("year"),
                "duration": d, "album_img": s.get("album_img"),
                "match": match,
            })
    return {"path": path, "keyword": kw, "duration": dur, "candidates": out}

def api_apply(path, cand):
    """把用户选中的候选写入文件（全字段+封面+歌词）。"""
    if not os.path.isfile(path):
        return {"status": "fail", "msg": "文件不存在"}
    # 取歌词
    lyric = ""
    try:
        lyric = fetch_lyric({"source": cand.get("source"), "id": cand.get("id")})
    except Exception:
        pass
    try:
        wrote = write_all(path, cand, lyric)
    except Exception as e:
        return {"status": "fail", "msg": f"写入异常:{e}"}
    chk = check_file(path)
    still = [k for k in FIELDS if not chk[k]]
    return {"status": "ok", "msg": "已写入", "missing": still, "wrote": wrote}

def api_move_failed(dir_path, paths):
    """把指定文件移到 目录/_未刮削成功/。"""
    if not os.path.isdir(dir_path):
        return {"error": "目录不存在"}
    dest = os.path.join(dir_path, FAILED_DIR_NAME)
    os.makedirs(dest, exist_ok=True)
    moved = []
    for p in paths:
        if os.path.isfile(p):
            try:
                target = os.path.join(dest, os.path.basename(p))
                # 重名则加序号
                if os.path.exists(target):
                    base, ext = os.path.splitext(os.path.basename(p))
                    i = 1
                    while os.path.exists(os.path.join(dest, f"{base}_{i}{ext}")):
                        i += 1
                    target = os.path.join(dest, f"{base}_{i}{ext}")
                shutil.move(p, target)
                moved.append(os.path.basename(p))
            except Exception:
                pass
    return {"moved": moved, "dest": dest}

def api_pick_folder():
    """弹出系统选文件夹对话框（tkinter，在主线程）。返回选中路径。"""
    result = {"path": ""}
    def _pick():
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            p = filedialog.askdirectory(title="选择音乐文件夹")
            root.destroy()
            result["path"] = p or ""
        except Exception as e:
            result["error"] = str(e)
    # tkinter 必须在主线程；此 handler 已在主线程（单线程 HTTPServer）
    _pick()
    return result

# ---------------- HTTP Handler ----------------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass  # 静音

    def _send(self, obj, ctype="application/json"):
        body = (obj if isinstance(obj, bytes)
                else json.dumps(obj, ensure_ascii=False).encode("utf-8"))
        try:
            self.send_response(200)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionError, BrokenPipeError, OSError):
            pass  # 客户端提前断开，忽略

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/" or path == "/index.html":
            self._send(HTML.encode("utf-8"), "text/html")
        else:
            self.send_response(404); self.end_headers()

    def do_POST(self):
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            data = {}
        try:
            if path == "/api/pick_folder":
                self._send(api_pick_folder())
            elif path == "/api/scan":
                self._send(api_scan(data.get("dir", "")))
            elif path == "/api/scrape":
                self._send(api_scrape(data.get("path", "")))
            elif path == "/api/candidates":
                self._send(api_candidates(data.get("path", "")))
            elif path == "/api/apply":
                self._send(api_apply(data.get("path", ""), data.get("cand", {})))
            elif path == "/api/move_failed":
                self._send(api_move_failed(data.get("dir", ""), data.get("paths", [])))
            else:
                self.send_response(404); self.end_headers()
        except Exception as e:
            self._send({"error": str(e)})

# ---------------- 前端页面 ----------------
HTML = r"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>音乐刮削工具</title>
<style>
  * { box-sizing: border-box; }
  body { font-family: -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
         margin: 0; background: #f5f6f8; color: #222; }
  header { background: #1e2530; color: #fff; padding: 14px 20px; }
  header h1 { margin: 0; font-size: 18px; font-weight: 600; }
  header .sub { font-size: 12px; color: #9aa4b2; margin-top: 3px; }
  .bar { padding: 14px 20px; background: #fff; border-bottom: 1px solid #e3e6ea;
         display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  button { border: none; border-radius: 6px; padding: 8px 14px; font-size: 14px;
           cursor: pointer; background: #eceef1; color: #333; }
  button:hover { background: #e0e3e8; }
  button.primary { background: #2f6fed; color: #fff; }
  button.primary:hover { background: #2860d8; }
  button.danger { background: #e5484d; color: #fff; }
  button:disabled { opacity: .5; cursor: default; }
  #dir { flex: 1; min-width: 220px; padding: 8px 10px; border: 1px solid #ccd2da;
         border-radius: 6px; font-size: 13px; color: #444; background: #fafbfc; }
  .stat { padding: 8px 20px; font-size: 13px; color: #555; background: #fff;
          border-bottom: 1px solid #eee; display: none; }
  #prog { height: 4px; background: #e3e6ea; display: none; }
  #prog > div { height: 100%; width: 0; background: #2f6fed; transition: width .2s; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; background: #fff; }
  th, td { text-align: left; padding: 8px 12px; border-bottom: 1px solid #f0f1f3; }
  th { position: sticky; top: 0; background: #f8f9fb; font-weight: 600; color: #555;
       font-size: 12px; }
  tr:hover td { background: #fafbfd; }
  .tag { display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 11px;
         margin-right: 3px; }
  .miss { background: #ffe3e3; color: #c0392b; }
  .ok-badge { color: #27ae60; font-weight: 600; }
  .st-ok { color: #27ae60; } .st-fail { color: #e5484d; }
  .st-partial { color: #e67e22; } .st-skip { color: #999; }
  .st-run { color: #2f6fed; }
  td.act button { padding: 4px 10px; font-size: 12px; }
  #modal { display: none; position: fixed; inset: 0; background: rgba(0,0,0,.45);
           z-index: 10; }
  #modal .box { background: #fff; max-width: 720px; margin: 40px auto; border-radius: 10px;
                max-height: 82vh; overflow: auto; }
  #modal .box h3 { margin: 0; padding: 16px 20px; border-bottom: 1px solid #eee;
                   font-size: 16px; }
  #modal .kw { padding: 8px 20px; font-size: 12px; color: #888; }
  .cand { display: flex; gap: 12px; padding: 12px 20px; border-bottom: 1px solid #f0f1f3;
          align-items: center; }
  .cand img { width: 54px; height: 54px; border-radius: 6px; object-fit: cover;
              background: #eee; flex: none; }
  .cand .info { flex: 1; min-width: 0; }
  .cand .t { font-weight: 600; }
  .cand .m { font-size: 12px; color: #888; margin-top: 2px; }
  .cand .src { font-size: 11px; color: #2f6fed; }
  .cand.matched { background: #f0f9f2; }
  .cand.matched .m::after { content: " · 时长匹配"; color: #27ae60; }
  .close { float: right; cursor: pointer; color: #999; font-weight: 400; }
  .empty { padding: 40px; text-align: center; color: #aaa; }
</style>
</head>
<body>
<header>
  <h1>音乐刮削工具</h1>
  <div class="sub">一次补全 标题 / 艺术家 / 专辑 / 年份 / 封面 / 歌词</div>
</header>

<div class="bar">
  <button onclick="pickFolder()">📁 选择文件夹</button>
  <input id="dir" placeholder="或直接粘贴目录路径…">
  <button class="primary" onclick="scan()">扫描</button>
  <button id="btnScrape" class="primary" onclick="scrapeAll()" disabled>一键补全缺失</button>
  <button id="btnMove" class="danger" onclick="moveFailed()" disabled>把失败的移到单独文件夹</button>
</div>

<div id="prog"><div></div></div>
<div class="stat" id="stat"></div>

<div id="tableWrap">
  <div class="empty">选择文件夹后点“扫描”开始</div>
</div>

<div id="modal">
  <div class="box">
    <h3><span id="mTitle"></span><span class="close" onclick="closeModal()">✕ 关闭</span></h3>
    <div class="kw" id="mKw"></div>
    <div id="mList"></div>
  </div>
</div>

<script>
let items = [];        // 扫描到的文件
let curDir = "";
let failedPaths = [];  // 刮削失败的路径

async function post(url, body) {
  const r = await fetch(url, {method:"POST", headers:{"Content-Type":"application/json"},
                             body: JSON.stringify(body||{})});
  return r.json();
}

async function pickFolder() {
  const r = await post("/api/pick_folder", {});
  if (r.path) { document.getElementById("dir").value = r.path; scan(); }
}

async function scan() {
  const dir = document.getElementById("dir").value.trim();
  if (!dir) { alert("请先选择或输入目录"); return; }
  setStat("扫描中…");
  const r = await post("/api/scan", {dir});
  if (r.error) { setStat("❌ " + r.error); return; }
  curDir = r.dir; items = r.items; failedPaths = [];
  render();
  const missCount = items.filter(i => i.missing.length).length;
  setStat(`共 ${r.total} 首，其中 ${missCount} 首有缺失字段`);
  document.getElementById("btnScrape").disabled = missCount === 0;
  document.getElementById("btnMove").disabled = true;
}

function fieldTags(missing) {
  if (!missing.length) return '<span class="ok-badge">✓ 完整</span>';
  const nameMap = {title:"标题",artist:"艺术家",album:"专辑",year:"年份",cover:"封面",lyric:"歌词"};
  return missing.map(m => `<span class="tag miss">${nameMap[m]||m}</span>`).join("");
}

function render() {
  if (!items.length) {
    document.getElementById("tableWrap").innerHTML = '<div class="empty">该目录没有音频文件</div>';
    return;
  }
  let html = '<table><thead><tr><th style="width:44px">#</th><th>文件</th>' +
             '<th style="width:230px">缺失字段</th><th style="width:180px">状态</th>' +
             '<th style="width:80px">操作</th></tr></thead><tbody>';
  items.forEach((it, i) => {
    html += `<tr id="row${i}">
      <td>${i+1}</td>
      <td title="${esc(it.path)}">${esc(it.rel)}</td>
      <td class="fields">${fieldTags(it.missing)}</td>
      <td class="status"></td>
      <td class="act"><button onclick="manual(${i})">手动</button></td>
    </tr>`;
  });
  html += "</tbody></table>";
  document.getElementById("tableWrap").innerHTML = html;
}

function esc(s){ return (s||"").replace(/[&<>"]/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
function setStat(t){ const s=document.getElementById("stat"); s.style.display="block"; s.textContent=t; }
function setRowStatus(i, cls, txt){
  const el = document.querySelector(`#row${i} .status`);
  if (el) el.innerHTML = `<span class="st-${cls}">${txt}</span>`;
}
function setRowFields(i, missing){
  const el = document.querySelector(`#row${i} .fields`);
  if (el) el.innerHTML = fieldTags(missing);
}

async function scrapeAll() {
  const targets = items.map((it,i)=>({it,i})).filter(x=>x.it.missing.length);
  if (!targets.length) return;
  document.getElementById("btnScrape").disabled = true;
  document.getElementById("btnMove").disabled = true;
  const prog = document.getElementById("prog");
  const bar = prog.firstElementChild;
  prog.style.display = "block"; bar.style.width = "0";
  failedPaths = [];
  let done = 0, ok = 0, fail = 0;

  for (const {it,i} of targets) {
    setRowStatus(i, "run", "刮削中…");
    const r = await post("/api/scrape", {path: it.path});
    it.missing = r.missing || it.missing;
    setRowFields(i, it.missing);
    if (r.status === "ok") { setRowStatus(i,"ok","✓ "+esc(r.msg)); ok++; }
    else if (r.status === "partial") { setRowStatus(i,"partial","部分: "+esc(r.msg)); ok++; }
    else if (r.status === "skip") { setRowStatus(i,"skip","已完整"); }
    else { setRowStatus(i,"fail","✗ "+esc(r.msg)); fail++; failedPaths.push(it.path); }
    done++;
    bar.style.width = (done/targets.length*100)+"%";
    setStat(`进度 ${done}/${targets.length} · 成功 ${ok} · 失败 ${fail}`);
  }
  setStat(`完成：成功 ${ok} · 失败 ${fail}` + (fail?` · ${fail} 首可移到单独文件夹`:""));
  document.getElementById("btnMove").disabled = fail === 0;
  document.getElementById("btnScrape").disabled = false;
}

async function moveFailed() {
  if (!failedPaths.length) return;
  if (!confirm(`把 ${failedPaths.length} 首刮削失败的歌移到\n${curDir}\\_未刮削成功\\ ？`)) return;
  const r = await post("/api/move_failed", {dir: curDir, paths: failedPaths});
  setStat(`已移动 ${r.moved.length} 首到 ${r.dest}`);
  document.getElementById("btnMove").disabled = true;
  scan();  // 重新扫描刷新列表
}

let modalPath = "", modalRow = -1;
async function manual(i) {
  modalPath = items[i].path; modalRow = i;
  document.getElementById("mTitle").textContent = items[i].rel;
  document.getElementById("mKw").textContent = "搜索中…";
  document.getElementById("mList").innerHTML = "";
  document.getElementById("modal").style.display = "block";
  const r = await post("/api/candidates", {path: modalPath});
  if (r.error) { document.getElementById("mKw").textContent = "❌ "+r.error; return; }
  document.getElementById("mKw").textContent =
    `关键词：${r.keyword}　本地时长：${r.duration||"?"}s　（绿色=时长匹配）`;
  if (!r.candidates.length) {
    document.getElementById("mList").innerHTML = '<div class="empty">没搜到候选</div>';
    return;
  }
  let html = "";
  r.candidates.forEach((c, idx) => {
    html += `<div class="cand ${c.match?'matched':''}">
      <img src="${esc(c.album_img)||''}" onerror="this.style.visibility='hidden'">
      <div class="info">
        <div class="t">${esc(c.title)} <span class="src">[${esc(c.source)}]</span></div>
        <div class="m">${esc(c.artist)} · ${esc(c.album)||'—'} · ${esc(c.year)||'—'} · ${c.duration||'?'}s</div>
      </div>
      <button class="primary" onclick='applyCand(${idx})'>选它</button>
    </div>`;
  });
  document.getElementById("mList").innerHTML = html;
  window._cands = r.candidates;
}

async function applyCand(idx) {
  const cand = window._cands[idx];
  document.getElementById("mKw").textContent = "写入中…";
  const r = await post("/api/apply", {path: modalPath, cand});
  if (r.status === "ok") {
    if (modalRow >= 0) {
      items[modalRow].missing = r.missing || [];
      setRowFields(modalRow, items[modalRow].missing);
      setRowStatus(modalRow, "ok", "✓ 手动写入");
      // 从失败列表移除
      failedPaths = failedPaths.filter(p => p !== modalPath);
      document.getElementById("btnMove").disabled = failedPaths.length === 0;
    }
    closeModal();
  } else {
    document.getElementById("mKw").textContent = "❌ " + r.msg;
  }
}

function closeModal(){ document.getElementById("modal").style.display = "none"; }
document.getElementById("modal").addEventListener("click", e => {
  if (e.target.id === "modal") closeModal();
});
document.getElementById("dir").addEventListener("keydown", e => {
  if (e.key === "Enter") scan();
});
</script>
</body>
</html>"""

def main():
    port = 8000
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://localhost:{port}"
    print(f"音乐刮削工具已启动：{url}")
    print("在浏览器打开上面的地址即可使用。按 Ctrl+C 停止。")
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
        server.shutdown()

if __name__ == "__main__":
    main()
