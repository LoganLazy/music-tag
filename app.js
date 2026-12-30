"use strict";

const $ = id => document.getElementById(id);
const fields = {title: "标题", artist: "艺术家", album: "专辑", year: "年份", cover: "封面", lyric: "歌词"};
const labels = {ok: "完成", partial: "部分", skip: "跳过", review: "待确认", fail: "失败", preview: "可写入"};
let root = "", items = [], busy = false, modal = null;
let stopping = false, pauseRequested = false, resume = null;
const defaultSources = ["QQ音乐", "网易云", "咪咕", "酷我"];
let sources = readSources(), activeWrite = null;

function readSources() {
  try {
    const order = JSON.parse(localStorage.getItem("music-tag.sources"));
    if (Array.isArray(order) && order.length && order.every(name => defaultSources.includes(name))
        && new Set(order).size === order.length) return order;
  } catch { /* 浏览器禁用存储时仍能使用默认来源。 */ }
  return [...defaultSources];
}

async function post(route, body) {
  let response;
  try {
    response = await fetch("/api/" + route, {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)
    });
  } catch {
    throw new Error("无法连接 Music Tag，请确认启动窗口仍在运行，必要时重新启动");
  }
  if (!response.ok) throw new Error(`本地服务请求失败（${response.status}），请检查启动窗口和运行日志`);
  let result;
  try {
    result = await response.json();
  } catch {
    throw new Error("本地服务响应不完整，请确认端口和版本后重新扫描");
  }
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
  if (filter === "duplicates") return !!it.groups?.length;
  return !filter || (filter === "missing" ? it.missing.length > 0 : it.missing.includes(filter));
}

function controls() {
  const locked = busy || !!modal;
  for (const name of ["dir", "pick", "scan", "fieldFilter", "historyBtn", "sourcesBtn", "tasksBtn"]) {
    $(name).disabled = locked;
  }
  $("tools").hidden = $("historyBtn").hidden = !root;
  $("batchBar").hidden = !items.length;
  const shown = items.filter(visible);
  $("duplicates").disabled = locked || !items.length;
  $("csv").disabled = locked || !shown.length;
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
  const track = cell(row, "", "song");
  track.title = it.path;
  const line = document.createElement("div");
  line.className = "track";
  const format = document.createElement("span");
  format.className = "codec";
  format.textContent = it.rel.split(".").pop().toUpperCase();
  const text = document.createElement("div");
  const name = document.createElement("strong");
  name.textContent = it.existing?.title || it.rel;
  const details = document.createElement("small");
  const seconds = it.existing?.duration;
  const time = seconds ? `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}` : "";
  details.textContent = [it.existing?.artist, time, it.existing?.title && it.rel].filter(Boolean).join(" · ");
  text.append(name, details);
  line.append(format, text);
  track.append(line);
  for (const group of it.groups || []) {
    const badge = document.createElement("span");
    badge.className = "tag duplicate";
    badge.textContent = group;
    text.append(badge);
  }
  const tags = cell(row, it.error ? "无法读取" : it.missing.length ? "" : "✓ 完整",
                    it.error || it.missing.length ? "" : "ok-badge");
  for (const key of it.missing) {
    const tag = document.createElement("span");
    tag.className = "tag miss";
    tag.textContent = fields[key];
    tags.append(tag);
  }
  const msg = it.error || [labels[it.status], it.msg].filter(Boolean).join(" · ")
    || (it.missing.length ? "待预览" : "无需补全");
  const status = cell(row, msg, "st-" + (it.error ? "fail" : it.status || "wait"));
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
  wrap.innerHTML = `<table><thead><tr><th>选</th><th>歌曲与文件</th>
    <th style="width:24%">缺失字段</th><th style="width:30%">状态与候选</th>
    <th style="width:114px">操作</th></tr></thead><tbody></tbody></table>`;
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
  activeWrite = null;
  $("duplicateOption").disabled = true;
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
  if (it.groups?.length && (result.written?.length || result.stale)) invalidateDuplicates();
  Object.assign(it, result, {selected: result.status === "preview", candidate: result.candidate,
                             movable: result.movable === true});
  renderRow(it);
}

function invalidateDuplicates() {
  // 保留当前筛选的文件集合，不把写入范围扩大到整个目录。
  for (const it of items) {
    if (!it.groups?.length || it.groups[0] === "待重新查重") continue;
    it.groups = ["待重新查重"];
    renderRow(it);
  }
}

function reportCsv() {
  const rows = [["相对路径", "标题", "艺术家", "专辑", "年份", "时长（秒）", "缺失字段", "状态",
                 "说明", "候选标题", "候选艺术家", "来源", "评分", "重复分组"]];
  for (const it of items.filter(visible)) {
    const tag = it.existing || {}, song = it.candidate || {};
    rows.push([it.rel, tag.title, tag.artist, tag.album, tag.year, tag.duration,
      it.missing.map(k => fields[k]).join("、"),
      it.error ? "读取失败" : labels[it.status] || (it.missing.length ? "待预览" : "完整"),
      it.error || it.msg, song.title, song.artist, song.source, song.score, it.groups?.join("、")]);
  }
  function quote(value) {
    let text = String(value ?? "");
    if (/^\s*[=+\-@]|^[\t\r\n]/.test(text)) text = "'" + text;
    return `"${text.replaceAll('"', '""')}"`;
  }
  return "\ufeff" + rows.map(row => row.map(quote).join(",")).join("\r\n") + "\r\n";
}

function exportReport() {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([reportCsv()], {type: "text/csv;charset=utf-8"}));
  link.download = `音乐库整理-${new Date().toISOString().slice(0, 10)}.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function openExtra(title, note) {
  if (busy || modal) return null;
  modal = {};
  controls();
  $("extraTitle").textContent = title;
  $("extraNote").textContent = note;
  $("extraList").replaceChildren();
  $("extraDialog").showModal();
  return modal;
}

function closeExtra() {
  if (modal?.saving) return;
  modal = null;
  $("extraDialog").close();
  controls();
}

function extraRow(text, detail = "", group = false) {
  const row = document.createElement("div");
  row.className = group ? "change group" : "change";
  const info = document.createElement("span");
  info.textContent = text;
  if (detail) {
    const small = document.createElement("small");
    small.textContent = detail;
    info.append(small);
  }
  row.append(info);
  $("extraList").append(row);
  return row;
}

function editSources() {
  const session = openExtra("数据源优先级", "自动匹配按顺序查询。手动匹配并行搜索启用的来源，同分时按此顺序排列。");
  if (!session) return;
  const order = [...sources, ...defaultSources.filter(s => !sources.includes(s))];
  const enabled = new Set(sources);
  function renderSources() {
    $("extraList").replaceChildren();
    order.forEach((name, index) => {
      const row = extraRow("");
      const label = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = enabled.has(name);
      box.onchange = () => box.checked ? enabled.add(name) : enabled.delete(name);
      label.append(box, name);
      row.replaceChildren(label);
      for (const [step, text] of [[-1, "上移"], [1, "下移"]]) {
        const to = index + step;
        const move = button(row, text, () => {
          [order[index], order[to]] = [order[to], order[index]];
          renderSources();
        });
        move.setAttribute("aria-label", `${name}${text}`);
        move.disabled = to < 0 || to >= order.length;
      }
    });
    const actions = extraRow("搜索缓存", "最多 512 条，5 分钟后过期。", true);
    button(actions, "清空缓存", async () => {
      try {
        await post("clear_cache", {});
        if (session === modal) $("extraNote").textContent = "已清空搜索缓存。";
      } catch (err) {
        if (session === modal) $("extraNote").textContent = err.message;
      }
    });
    button(actions, "保存", () => {
      if (!enabled.size) {
        $("extraNote").textContent = "请至少启用一个数据源。";
        return;
      }
      sources = order.filter(name => enabled.has(name));
      try {
        localStorage.setItem("music-tag.sources", JSON.stringify(sources));
      } catch {
        taskNotice("浏览器不允许本地存储，数据源设置仅对当前页面有效。");
      }
      closeExtra();
      stat("下次查询顺序：" + sources.join(" → "));
    }, true);
  }
  renderSources();
}

async function duplicates() {
  const session = openExtra("重复歌曲检查", "正在只读检查整个目录，较大的音乐库可能需要一些时间…");
  if (!session) return;
  try {
    const data = await post("duplicates", {dir: root});
    if (modal !== session) return;
    const byPath = new Map(items.map(it => [it.path, it]));
    for (const it of items) it.groups = [];
    const groupNames = {exact: "完全相同", possible: "疑似重复"};
    data.groups.forEach(({kind, paths}, index) => {
      const label = `${groupNames[kind]} #${index + 1}`;
      extraRow(label, `${paths.length} 首`, true);
      for (const path of paths) {
        const it = byPath.get(path);
        if (it) it.groups.push(label);
        extraRow(it?.rel || path);
      }
    });
    if (data.errors.length) {
      extraRow("读取失败", "", true);
      for (const error of data.errors) extraRow(byPath.get(error.path)?.rel || error.path, error.msg);
    }
    $("extraNote").textContent = `共 ${data.groups.length} 组 · 读取失败 ${data.errors.length} 首。` +
      "完全相同按文件内容判断；疑似重复只供核对，不会自动移动或删除。";
    $("duplicateOption").disabled = !data.groups.length;
    if (data.groups.length) {
      const actions = extraRow("检查结果可导出为 CSV", "", true);
      button(actions, "只看重复歌曲", () => {
        closeExtra();
        $("fieldFilter").value = "duplicates";
        $("fieldFilter").onchange();
      }, true);
    } else if ($("fieldFilter").value === "duplicates") {
      $("fieldFilter").value = "";
    }
    render();
  } catch (err) {
    if (modal === session) $("extraNote").textContent = "检查失败：" + err.message;
  }
}

function taskNotice(text) {
  $("taskNotice").hidden = !text;
  $("taskNotice").textContent = text;
}

async function refreshTasks() {
  try {
    const jobs = await TaskStore.list();
    $("taskCount").hidden = !jobs.length;
    $("taskCount").textContent = String(jobs.length);
    taskNotice(jobs.length ? `有 ${jobs.length} 个未完成任务，可从右上方重新核对并继续。` : "");
    return jobs;
  } catch {
    taskNotice("当前浏览器无法读取断点，任务进度仅在本页有效。");
    return [];
  }
}

async function showTasks() {
  const session = openExtra("未完成任务", "恢复时先重扫原目录，不会自动写入。");
  if (!session) return;
  const jobs = await refreshTasks();
  if (modal !== session) return;
  if (!jobs.length) $("extraNote").textContent = "没有可恢复的任务。";
  const names = {preview: "批量预览", retry: "重试失败项", apply: "写入选中"};
  for (const job of jobs) {
    const row = extraRow(job.dir, `${names[job.mode]} · ${fields[job.field] || "全部缺项"} · ` +
      `${job.done}/${job.total} 首 · ${new Date(job.updated).toLocaleString()}`);
    button(row, "移除", async () => {
      if (session.saving || !confirm("仅移除此任务进度，不撤销已保存的标签。确定移除？")) return;
      try {
        await TaskStore.remove(job.id);
        if (activeWrite?.id === job.id) activeWrite = null;
        row.remove();
        const remaining = await refreshTasks();
        if (!remaining.length && session === modal) $("extraNote").textContent = "没有可恢复的任务。";
      } catch (err) {
        if (session === modal) $("extraNote").textContent = err.message;
      }
    });
    button(row, "恢复任务", () => {
      closeExtra();
      run(() => restoreTask(job.id));
    }, true);
  }
}

async function restoreTask(id) {
  const job = await TaskStore.load(id);
  await scan(job.dir);
  const {completed, remaining, changed} = TaskStore.reconcile(job, items);
  $("fieldFilter").value = job.filter === "duplicates" ? "" : job.filter;
  for (const it of items) it.row.hidden = !visible(it);
  for (const {item, result} of completed) update(item, result);
  const notice = `恢复 ${completed.length} 首 · 未处理 ${remaining.length} 首 · 变动或缺失 ${changed.length} 首`;
  if (job.mode === "apply") {
    for (const {item, row} of remaining) {
      update(item, {status: "preview", candidate: row.candidate, msg: row.candidate.title});
    }
    if (remaining.length) activeWrite = {id, pending: new Set(remaining.map(r => r.item.path))};
    stat(notice + (remaining.length ? " · 请核对后点击「写入选中」" : ""));
  } else if (remaining.length) {
    await batch(job.mode, job, remaining.map(r => r.item));
    stat(`${notice} · ${$("stat").textContent}`);
  } else {
    stat(notice);
  }
  if (!remaining.length) {
    await TaskStore.remove(id);
    await refreshTasks();
  }
}

async function batch(mode, saved = null, pending = null) {
  const writing = mode === "apply";
  const field = fieldScope();
  const targets = pending || items.filter(visible).filter(it => writing ? it.selected :
    mode === "retry" ? it.status === "fail" : it.missing.length);
  if (!targets.length) return;
  const dir = root;
  if (!writing || !targets.every(it => activeWrite?.pending.has(it.path))) activeWrite = null;
  const batchId = saved?.id || activeWrite?.id || crypto.randomUUID();
  const order = saved?.sources || sources;
  stopping = false;
  let checkpoint = true;
  if (!saved && !activeWrite) {
    const rows = targets.map(({path, version, missing, candidate}) =>
      ({path, version, missing, candidate: writing ? candidate : undefined}));
    try {
      await TaskStore.begin({id: batchId, dir, mode, field, filter: $("fieldFilter").value,
                             sources: order, rows});
      if (writing) activeWrite = {id: batchId, pending: new Set(rows.map(row => row.path))};
    } catch {
      checkpoint = false;
      taskNotice("浏览器无法保存进度，本次任务仅在当前页面有效。");
    }
  }
  $("pause").hidden = false;
  $("pause").disabled = false;
  $("pause").textContent = "暂停";
  $("stop").hidden = false;
  $("stop").disabled = false;
  $("prog").style.display = "block";
  const bar = $("prog").firstElementChild;
  bar.style.width = "0%";
  let done = 0, interrupted = "";
  const width = writing ? 1 : 3;
  async function process(it) {
    const path = it.path;
    let result;
    try {
      result = writing
        ? await post("apply", {dir, path, cand: it.candidate, version: it.version, batch: batchId,
                               fields: field ? [field] : it.missing})
        : await post("scrape", {dir, path, version: it.version, dry: true, field,
                                sources: order, refresh: mode === "retry"});
    } catch (err) {
      // 断线不等于写入失败，保留断点，重扫核对版本后再让用户确认。
      interrupted = err.message;
      update(it, {status: "review", msg: `${err.message}，请重新扫描`});
      return;
    }
    update(it, result);
    if (checkpoint) {
      try {
        await TaskStore.complete(batchId, path, result);
        activeWrite?.pending.delete(path);
      } catch {
        checkpoint = false;
        activeWrite = null;
        taskNotice("进度保存失败，恢复时请核对文件变化。");
      }
    }
    bar.style.width = `${++done / targets.length * 100}%`;
  }
  for (let start = 0; start < targets.length && !interrupted; start += width) {
    if (pauseRequested && !stopping) {
      $("pause").textContent = "继续";
      $("pause").disabled = false;
      stat(`已暂停 · 已处理 ${done}/${targets.length} 首`);
      await new Promise(resolve => { resume = resolve; });
    }
    if (stopping) break;
    const group = targets.slice(start, start + width);
    stat(`${writing ? "正在写入" : "正在预览"} ${done + 1}/${targets.length} · ${group[0].rel}`);
    await Promise.all(group.map(process));
  }
  if (checkpoint && done === targets.length && !activeWrite?.pending.size) {
    await TaskStore.remove(batchId);
    activeWrite = null;
  }
  if (checkpoint) await refreshTasks();
  const message = interrupted ? `任务中断：${interrupted}` : stopping ? "已停止" :
    writing ? "写入结束" : "预览结束，尚未写入";
  stat(`${message} · ${summary()}`);
}

async function moveFailed() {
  const failed = items.filter(it => it.movable && visible(it));
  const paths = failed.map(it => it.path);
  const versions = Object.fromEntries(failed.map(it => [it.path, it.version]));
  if (!paths.length || !confirm(`将 ${paths.length} 首失败文件移动到 ${root} 下的“_未刮削成功”文件夹？`)) return;
  const result = await post("move_failed", {dir: root, paths, versions});
  const moved = new Set(result.moved.map(entry => entry.path));
  if (failed.some(it => moved.has(it.path) && it.groups?.length)) invalidateDuplicates();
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
  $("mList").replaceChildren();
  $("modal").close();
  controls();
}

function openManual(it) {
  if (busy || modal) return;
  $("mTitle").textContent = it.rel;
  $("keyword").value = it.existing?.title ? [it.existing.title, it.existing.artist].filter(Boolean).join(" ") : "";
  $("modal").showModal();
  if (it.candidate) {
    modal = {it, dir: root, existing: it.existing, version: it.version};
    showDiff(modal, it.candidate);
  } else {
    search(it);
  }
  controls();
}

async function search(it, refresh = false) {
  if (modal?.saving) return;
  const session = {it, dir: root};
  modal = session;
  $("mList").replaceChildren();
  $("mKw").textContent = "搜索中…";
  const keyword = $("keyword").value.trim();
  try {
    const result = await post("candidates", {dir: session.dir, path: it.path, keyword, sources, refresh});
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
    MediaReview.thumbnail(row, song.album_img);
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
  const selectedSong = {...song};
  let previewLyric;
  $("mKw").textContent = `${song.source} · ${song.score} 分 · ${song.reason} · 本地 ${old.duration} 秒 / 候选 ${song.duration || "?"} 秒`;
  list.innerHTML = `<div class="compare"><table id="diff"><thead><tr><th>写入字段</th><th>原始内容</th><th>候选内容</th></tr></thead>
    <tbody></tbody></table><div id="mediaReview"></div></div>
    <div id="notice" role="status"></div><div class="bar actions"></div>`;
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
    if (key === "cover" || key === "lyric") next.id = key + "Value";
  }
  const actions = list.querySelector(".actions");
  button(actions, session.candidates ? "返回候选" : "其他候选", () =>
    session.candidates ? showList(session) : search(session.it));
  const save = button(actions, "写入勾选字段", async () => {
    const keys = chosen.filter(box => box.checked).map(box => box.value);
    const replacing = keys.filter(key => old[key]);
    if (replacing.length && !confirm("将覆盖已有的" + replacing.map(key => fields[key]).join("、") + "，确认写入？")) return;
    session.saving = true;
    const controls = [...$("modal").querySelectorAll("button:enabled,input:enabled,select:enabled")];
    controls.forEach(el => el.disabled = true);
    $("notice").textContent = "正在写入…";
    try {
      const result = await post("apply", {dir: session.dir, path: session.it.path, cand: selectedSong,
        fields: keys, overwrite: !!replacing.length, version: session.version,
        preview_lyric: keys.includes("lyric") ? previewLyric : undefined});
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
  const file = {dir: session.dir, path: session.it.path, version: session.version};
  session.local ||= post("media", file);
  MediaReview.mount($("mediaReview"), {
    song, candidates: session.candidates || [], existing: old, local: session.local,
    loadLyric: () => post("lyric", {...file, cand: song}),
    onCover(url) {
      if (modal !== session || session.saving) return;
      selectedSong.album_img = url;
      const cover = chosen.find(box => box.value === "cover");
      cover.disabled = false;
      cover.checked = true;
      $("coverValue").textContent = "已选封面";
      refresh();
    },
    onLyric(text) {
      if (modal !== session) return;
      previewLyric = text;
      $("lyricValue").textContent = "已预览 · " + text.split("\n").length + " 行";
    }
  });
  $("modal").scrollTop = 0;
}

$("scanForm").onsubmit = event => { event.preventDefault(); run(() => scan($("dir").value.trim())); };
$("pick").onclick = () => run(async () => scan((await post("pick_folder", {})).path));
$("dir").oninput = () => {
  if (!root) return;
  root = "";
  items = [];
  activeWrite = null;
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
$("csv").onclick = exportReport;
$("sourcesBtn").onclick = editSources;
$("tasksBtn").onclick = showTasks;
$("duplicates").onclick = duplicates;
$("extraClose").onclick = closeExtra;
$("extraDialog").oncancel = event => { event.preventDefault(); closeExtra(); };
$("historyClose").onclick = closeHistory;
$("historyDialog").oncancel = event => { event.preventDefault(); closeHistory(); };
$("fieldFilter").onchange = () => {
  activeWrite = null;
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
    stat("当前请求处理完毕后暂停…");
  }
};
$("stop").onclick = () => {
  stopping = true;
  $("pause").disabled = true;
  if (resume) resume();
  $("stop").disabled = true;
  stat("当前请求处理完毕后停止…");
};
$("move").onclick = () => run(moveFailed);
$("mClose").onclick = closeManual;
$("modal").oncancel = event => { event.preventDefault(); closeManual(); };
$("searchForm").onsubmit = event => { event.preventDefault(); if (modal) search(modal.it); };
$("refresh").onclick = () => { if (modal?.it) search(modal.it, true); };
refreshTasks();
