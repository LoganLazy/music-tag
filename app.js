"use strict";

const $ = id => document.getElementById(id);
const fields = {title: "标题", artist: "艺术家", album: "专辑", year: "年份", cover: "封面", lyric: "歌词"};
const labels = {ok: "完成", partial: "部分", skip: "跳过", review: "待确认", fail: "失败", preview: "可写入"};
let root = "", items = [], busy = false, modal = null;
let stopping = false, pauseRequested = false, resume = null;

async function post(route, body) {
  const response = await fetch("/api/" + route, {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)
  });
  if (!response.ok) throw new Error(`请求失败（${response.status}）`);
  const result = await response.json();
  if (result.error) throw new Error(result.error);
  return result;
}

function stat(text) {
  $("stat").style.display = "block";
  $("stat").textContent = text;
}

function summary() {
  const counts = {};
  for (const item of items) {
    const label = item.error ? "读取失败" : labels[item.status] || (item.missing.length ? "待预览" : "完整");
    counts[label] = (counts[label] || 0) + 1;
  }
  return [`共 ${items.length} 首`, ...Object.entries(counts).map(([k, n]) => `${k} ${n}`)].join(" · ");
}

function fieldScope() {
  const key = $("fieldFilter").value;
  return fields[key] ? key : "";
}

function visible(it) {
  const filter = $("fieldFilter").value;
  return !filter || (filter === "missing" ? it.missing.length > 0 : it.missing.includes(filter));
}

function controls() {
  const locked = busy || !!modal;
  for (const name of ["dir", "pick", "scan", "fieldFilter", "historyBtn"]) $(name).disabled = locked;
  $("tools").hidden = !root;
  const shown = items.filter(visible);
  const key = fieldScope();
  $("scope").textContent = `显示 ${shown.length} / ${items.length} 首` + (key ? ` · 批量只补${fields[key]}` : "");
  $("noMatches").hidden = !items.length || !!shown.length;
  const selected = shown.filter(it => it.selected).length;
  $("preview").disabled = locked || !shown.some(it => it.missing.length);
  $("apply").disabled = locked || !selected;
  $("apply").textContent = selected ? `写入选中（${selected}）` : "写入选中";
  $("retry").hidden = !shown.some(it => it.status === "fail");
  $("move").hidden = !shown.some(it => it.movable);
  $("retry").disabled = $("move").disabled = locked;
  $("tableWrap").inert = locked;
}

function cell(parent, text, cls = "") {
  const node = document.createElement("td");
  node.textContent = text;
  node.className = cls;
  parent.append(node);
  return node;
}

function button(parent, text, action, primary = false) {
  const node = document.createElement("button");
  node.textContent = text;
  if (primary) node.className = "primary";
  node.onclick = action;
  parent.append(node);
  return node;
}

function renderRow(it) {
  const row = it.row;
  row.hidden = !visible(it);
  row.replaceChildren();
  const choose = document.createElement("input");
  choose.type = "checkbox";
  choose.setAttribute("aria-label", `写入 ${it.rel}`);
  choose.disabled = it.status !== "preview";
  choose.checked = !!it.selected;
  choose.onchange = () => { it.selected = choose.checked; controls(); };
  cell(row, "").append(choose);
  cell(row, it.rel).title = it.path;
  const tags = cell(row, it.error ? "无法读取" : it.missing.length ? "" : "✓ 完整",
                    it.error || it.missing.length ? "" : "ok-badge");
  for (const key of it.missing) {
    const tag = document.createElement("span");
    tag.className = "tag miss";
    tag.textContent = fields[key];
    tags.append(tag);
  }
  const msg = it.error || [labels[it.status], it.msg].filter(Boolean).join(" · ");
  const status = cell(row, msg, "st-" + (it.error ? "fail" : it.status));
  if (it.candidate) {
    const detail = it.msg === it.candidate.reason ? it.candidate.title : it.candidate.reason;
    status.append(document.createElement("br"), `${it.candidate.score} 分 · ${detail}`);
  }
  const actions = cell(row, "", "act");
  if (!it.error) button(actions, it.candidate ? "查看预览" : "手动匹配", () => openManual(it));
}

function render() {
  const wrap = $("tableWrap");
  if (!items.length) {
    wrap.innerHTML = '<div class="empty">该目录中没有可处理的音频文件</div>';
    return;
  }
  wrap.innerHTML = `<table><thead><tr><th style="width:38px">选</th><th>文件</th>
    <th style="width:25%">缺失字段</th><th style="width:32%">状态与候选</th>
    <th style="width:104px">操作</th></tr></thead><tbody></tbody></table>`;
  const body = wrap.querySelector("tbody");
  for (const it of items) {
    it.row = body.insertRow();
    renderRow(it);
  }
}

async function run(action) {
  if (busy || modal) return;
  busy = true;
  controls();
  try {
    await action();
  } catch (err) {
    stat("操作失败：" + err.message);
  } finally {
    busy = false;
    resume = null;
    pauseRequested = false;
    $("pause").hidden = true;
    $("prog").style.display = "none";
    $("stop").hidden = true;
    controls();
  }
}

async function scan(dir) {
  if (!dir) return;
  root = "";
  items = [];
  $("fieldFilter").value = "";
  $("tools").hidden = true;
  $("noMatches").hidden = true;
  $("dir").value = dir;
  $("tableWrap").replaceChildren();
  stat("正在读取文件标签…");
  const result = await post("scan", {dir});
  root = result.dir;
  $("dir").value = root;
  items = result.items;
  render();
  stat(summary());
}

function update(it, result) {
  Object.assign(it, result, {selected: result.status === "preview", candidate: result.candidate,
                             movable: result.movable === true});
  renderRow(it);
}

async function batch(mode) {
  const writing = mode === "apply";
  const field = fieldScope();
  const targets = items.filter(visible).filter(it => writing ? it.selected :
    mode === "retry" ? it.status === "fail" : it.missing.length);
  if (!targets.length) return;
  const dir = root;
  const batchId = writing ? crypto.randomUUID() : null;
  stopping = false;
  $("pause").hidden = false;
  $("pause").disabled = false;
  $("pause").textContent = "暂停";
  $("stop").hidden = false;
  $("stop").disabled = false;
  $("prog").style.display = "block";
  const bar = $("prog").firstElementChild;
  bar.style.width = "0%";
  let done = 0;
  for (const it of targets) {
    if (pauseRequested && !stopping) {
      $("pause").textContent = "继续";
      $("pause").disabled = false;
      stat(`已暂停 · 已处理 ${done}/${targets.length} 首`);
      await new Promise(resolve => { resume = resolve; });
    }
    if (stopping) break;
    const path = it.path;
    stat(`${writing ? "正在写入" : "正在预览"} ${done + 1}/${targets.length} · ${it.rel}`);
    try {
      const result = writing
        ? await post("apply", {dir, path, cand: it.candidate, version: it.version, batch: batchId,
                               fields: field ? [field] : it.missing})
        : await post("scrape", {dir, path, dry: true, field});
      update(it, result);
    } catch (err) {
      // 断线时不确定服务端是否已写入，不能把该项当作可移动的失败文件。
      update(it, {status: "review", msg: `${err.message}，请重新扫描`});
      stat(`任务中断：${err.message} · ${summary()}`);
      return;
    }
    bar.style.width = `${++done / targets.length * 100}%`;
  }
  stat((stopping ? "已停止 · " : writing ? "写入结束 · " : "预览结束，尚未写入 · ") + summary());
}

async function moveFailed() {
  const failed = items.filter(it => it.movable && visible(it));
  const paths = failed.map(it => it.path);
  const versions = Object.fromEntries(failed.map(it => [it.path, it.version]));
  if (!paths.length || !confirm(`将 ${paths.length} 首失败文件移动到 ${root} 下的“_未刮削成功”文件夹？`)) return;
  const result = await post("move_failed", {dir: root, paths, versions});
  const moved = new Set(result.moved.map(entry => entry.path));
  items = items.filter(it => !moved.has(it.path));
  for (const error of result.errors) {
    const it = items.find(it => it.path === error.path);
    if (it) it.msg = `移动失败：${error.msg}`;
  }
  render();
  stat(`已移动 ${moved.size} 首到 ${result.dest} · 移动失败 ${result.errors.length} 首`);
}

function closeManual() {
  if (modal?.saving) return;
  modal = null;
  $("modal").close();
  controls();
}

function openManual(it) {
  if (busy || modal) return;
  $("mTitle").textContent = it.rel;
  $("keyword").value = "";
  $("modal").showModal();
  if (it.candidate) {
    modal = {it, dir: root, existing: it.existing, version: it.version};
    showDiff(modal, it.candidate);
  } else {
    search(it);
  }
  controls();
}

function image(parent, url) {
  if (!url) return;
  const img = document.createElement("img");
  img.alt = "封面";
  img.referrerPolicy = "no-referrer";
  img.onerror = () => img.remove();
  img.src = url;
  parent.append(img);
}

async function search(it) {
  if (modal?.saving) return;
  const session = {it, dir: root};
  modal = session;
  $("mList").replaceChildren();
  $("mKw").textContent = "搜索中…";
  const keyword = $("keyword").value.trim();
  try {
    const result = await post("candidates", {dir: session.dir, path: it.path, keyword});
    if (modal !== session) return;
    Object.assign(session, result);
    if (!$("keyword").value) $("keyword").value = result.keyword;
    showList(session);
  } catch (err) {
    if (modal === session) $("mKw").textContent = "搜索失败：" + err.message;
  }
}

function showList(session) {
  const list = $("mList");
  list.replaceChildren();
  $("mKw").textContent = `本地 ${session.existing.duration} 秒 · ${session.candidates.length} 条候选` +
    (session.errors.length ? " · " + session.errors.join("；") : "");
  for (const song of session.candidates) {
    const row = document.createElement("div");
    row.className = "cand" + (song.confident ? " matched" : "");
    image(row, song.album_img);
    const info = document.createElement("div");
    info.className = "info";
    for (const [cls, text] of [
      ["t", `${song.title} / ${song.artist}`],
      ["m", `${song.album || "无专辑"} · ${song.year || "年份未知"} · ${song.duration ? song.duration + " 秒" : "时长未知"}`],
      ["src", `${song.source} · ${song.score} 分 · ${song.reason}`]
    ]) {
      const line = document.createElement("div");
      line.className = cls;
      line.textContent = text;
      info.append(line);
    }
    row.append(info);
    button(row, "预览", () => showDiff(session, song));
    list.append(row);
  }
}

function showDiff(session, song) {
  const list = $("mList");
  const old = session.existing;
  $("mKw").textContent = `${song.source} · ${song.score} 分 · ${song.reason} · 本地 ${old.duration} 秒 / 候选 ${song.duration || "?"} 秒`;
  list.innerHTML = `<table id="diff"><thead><tr><th>写入字段</th><th>原始内容</th><th>候选内容</th></tr></thead>
    <tbody></tbody></table><div id="notice" role="status"></div><div class="bar actions"></div>`;
  const chosen = [];
  for (const [key, label] of Object.entries(fields)) {
    const row = $("diff").tBodies[0].insertRow();
    const before = old[key];
    let value = song[key];
    if (key === "cover") value = song.album_img ? "候选封面" : "";
    if (key === "lyric") value = song.id && ["QQ音乐", "网易云"].includes(song.source) ? "写入时获取" : "";
    const box = document.createElement("input");
    box.type = "checkbox";
    box.value = key;
    box.disabled = !value || before === value;
    box.checked = !box.disabled && !before && (!fieldScope() || fieldScope() === key);
    chosen.push(box);
    const name = document.createElement("label");
    name.append(box, label);
    cell(row, "").append(name);
    cell(row, before === true ? "已有" : before || "—");
    const next = cell(row, value || "—");
    if (key === "cover") image(next, song.album_img);
  }
  const actions = list.querySelector(".actions");
  button(actions, session.candidates ? "返回候选" : "其他候选", () =>
    session.candidates ? showList(session) : search(session.it));
  const save = button(actions, "写入勾选字段", async () => {
    const keys = chosen.filter(box => box.checked).map(box => box.value);
    const replacing = keys.filter(key => old[key]);
    if (replacing.length && !confirm("将覆盖已有的" + replacing.map(key => fields[key]).join("、") + "，确认写入？")) return;
    session.saving = true;
    const controls = [...$("modal").querySelectorAll("button,input:not(:disabled)")];
    controls.forEach(el => el.disabled = true);
    $("notice").textContent = "正在写入…";
    try {
      const result = await post("apply", {dir: session.dir, path: session.it.path, cand: song,
        fields: keys, overwrite: !!replacing.length, version: session.version});
      update(session.it, result);
      stat(summary());
      if (result.status === "fail") $("notice").textContent = result.msg;
      else { session.saving = false; closeManual(); }
    } catch (err) {
      $("notice").textContent = `请求失败：${err.message}，请重新扫描核对`;
    } finally {
      session.saving = false;
      controls.forEach(el => el.disabled = false);
    }
  }, true);
  const refresh = () => { save.disabled = !chosen.some(box => box.checked); };
  chosen.forEach(box => box.onchange = refresh);
  refresh();
  $("modal").scrollTop = 0;
}

$("scanForm").onsubmit = event => { event.preventDefault(); run(() => scan($("dir").value.trim())); };
$("pick").onclick = () => run(async () => scan((await post("pick_folder", {})).path));
$("dir").oninput = () => {
  if (!root) return;
  root = "";
  items = [];
  $("tableWrap").replaceChildren();
  stat("目录已更改，请重新扫描");
  controls();
};
function closeHistory() {
  if (modal?.saving) return;
  modal = null;
  $("historyDialog").close();
  controls();
}

async function openHistory() {
  if (!root || busy || modal) return;
  const session = {dir: root};
  modal = session;
  controls();
  $("historyNote").textContent = "正在读取操作历史…";
  $("historyList").replaceChildren();
  $("historyDialog").showModal();
  try {
    const result = await post("history", {dir: session.dir});
    if (modal !== session) return;
    session.entries = result.entries;
    $("historyNote").textContent = result.entries.length
      ? "当前目录的操作按批次排列。撤销会跳过已修改或原路径被占用的文件。"
      : "当前目录暂无操作记录。预览和跳过的歌曲不会写入历史。";
    showHistory(session);
  } catch (err) {
    if (modal === session) $("historyNote").textContent = err.message;
  }
}

function showHistory(session) {
  const groups = new Map();
  for (const entry of session.entries) {
    if (!groups.has(entry.batch)) groups.set(entry.batch, []);
    groups.get(entry.batch).push(entry);
  }
  const list = $("historyList");
  list.replaceChildren();
  for (const rows of groups.values()) {
    const details = document.createElement("details");
    const header = document.createElement("summary");
    const pending = rows.filter(r => !r.undone && !r.pending);
    header.textContent = `${rows[0].created}　${rows[0].target ? "移动" : "写入"} ${rows.length} 首` +
      (rows.some(r => r.pending) ? " · 待核对" : !pending.length ? " · 已撤销" : "");
    details.append(header);
    details.open = !list.children.length;
    if (pending.length > 1) {
      const group = document.createElement("div");
      group.className = "change group";
      const count = document.createElement("span");
      count.textContent = `本批还有 ${pending.length} 首未撤销`;
      group.append(count);
      button(group, "撤销本批", () => undoChanges(session, pending), true);
      details.append(group);
    }
    for (const r of rows) {
      const row = document.createElement("div");
      row.className = "change";
      const text = document.createElement("span");
      text.textContent = r.path;
      const detail = document.createElement("small");
      detail.textContent = r.target ? `移至 ${r.target}` : r.fields.map(key => fields[key]).join("、");
      text.append(detail);
      row.append(text);
      if (r.pending || r.undone) {
        const badge = document.createElement("span");
        badge.className = r.pending ? "st-review" : "undone";
        badge.textContent = r.pending ? "操作未确认，请核对文件" : "已撤销";
        row.append(badge);
      } else {
        button(row, "撤销", () => undoChanges(session, [r]));
      }
      details.append(row);
    }
    list.append(details);
  }
}

async function undoChanges(session, rows) {
  if (modal !== session || session.saving) return;
  const target = rows.length === 1 ? rows[0].path : `本批 ${rows.length} 首歌曲`;
  const action = rows[0].target ? "移回原路径" : "恢复写入前的标签";
  if (!confirm(`${target}\n确认${action}？撤销成功会重新扫描并清空当前预览。`)) return;
  session.saving = true;
  $("historyList").inert = true;
  $("historyClose").disabled = true;
  const note = $("historyNote");
  note.textContent = "正在撤销…";
  try {
    const result = await post("undo", {dir: session.dir, ids: rows.map(r => r.id)});
    const restored = new Set(result.restored);
    for (const r of rows) if (restored.has(r.id)) r.undone = true;
    const errors = result.errors.map(e => `${rows.find(r => r.id === e.id)?.path}：${e.msg}`);
    note.textContent = [`已撤销 ${restored.size} 首 · 跳过 ${errors.length} 首`, ...errors].join("\n");
    showHistory(session);
    $("historyDialog").scrollTop = 0;
    if (restored.size) await scan(session.dir);
  } catch (err) {
    note.textContent = `请重新核对历史和音乐库：${err.message}`;
  } finally {
    session.saving = false;
    $("historyList").inert = false;
    $("historyClose").disabled = false;
  }
}

$("historyBtn").onclick = openHistory;
$("historyClose").onclick = closeHistory;
$("historyDialog").oncancel = event => { event.preventDefault(); closeHistory(); };
$("fieldFilter").onchange = () => {
  // 范围变化后不要把上一次的勾选带到另一个字段或扩大到整首歌。
  for (const it of items) {
    if (it.status === "preview") update(it, {status: "", msg: ""});
    else it.row.hidden = !visible(it);
  }
  stat(summary());
  controls();
};
for (const mode of ["preview", "apply", "retry"]) $(mode).onclick = () => run(() => batch(mode));
$("pause").onclick = () => {
  if (resume) {
    pauseRequested = false;
    $("pause").textContent = "暂停";
    resume();
    resume = null;
  } else {
    pauseRequested = true;
    $("pause").disabled = true;
    stat("当前歌曲处理完毕后暂停…");
  }
};
$("stop").onclick = () => {
  stopping = true;
  $("pause").disabled = true;
  if (resume) resume();
  $("stop").disabled = true;
  stat("当前歌曲处理完毕后停止…");
};
$("move").onclick = () => run(moveFailed);
$("mClose").onclick = closeManual;
$("modal").oncancel = event => { event.preventDefault(); closeManual(); };
$("searchForm").onsubmit = event => { event.preventDefault(); if (modal) search(modal.it); };
