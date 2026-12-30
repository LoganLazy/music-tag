// 只模拟任务调度需要的控件；网络用可手动完成的请求，避免靠定时器验证暂停。
const test = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const vm = require("node:vm");
const {randomUUID} = require("node:crypto");

function page() {
  const nodes = new Map();
  function element() {
    return {
      style: {}, firstElementChild: {style: {}}, value: "", children: [],
      append(...children) { this.children.push(...children); },
      replaceChildren(...children) { this.children = children; },
      showModal() { this.open = true; },
      close() { this.open = false; }
    };
  }
  function get(id) {
    if (!nodes.has(id)) nodes.set(id, element());
    return nodes.get(id);
  }
  const calls = [];
  const tasks = new Map();
  const TaskStore = {
    async list() { return [...tasks.values()]; },
    async begin(job) { tasks.set(job.id, job); },
    async load(id) { return tasks.get(id); },
    reconcile: vm.runInNewContext(readFileSync(join(__dirname, "..", "tasks.js"), "utf8")
      + "\nTaskStore.reconcile"),
    async complete(id, path, result) {
      tasks.get(id).rows.find(row => row.path === path).result = result;
    },
    async remove(id) { tasks.delete(id); }
  };
  const context = vm.createContext({
    TaskStore,
    document: {getElementById: get, createElement: element}, crypto: {randomUUID}, confirm: () => true,
    fetch: (url, {body}) => new Promise(resolve => {
      const data = JSON.parse(body);
      calls.push({url, data, finish: result => resolve({ok: true, json: async () => result ?? ({
        status: "partial", missing: ["year"]
      })})});
    })
  });
  const run = code => vm.runInContext(code, context);
  run(readFileSync(join(__dirname, "..", "app.js"), "utf8"));
  run(`renderRow = () => {}; root = "库";
    items = [["year", "cover"], ["year"], ["cover"]].map((missing, i) =>
      ({path: "file" + i, missing, selected: true, status: "preview", row: {}, candidate: {}, version: "v"}))`);
  return {get, calls, run, tasks};
}

const flush = () => new Promise(resolve => setImmediate(resolve));

test("服务断开、非成功状态及不完整响应给出不同的恢复提示", async () => {
  const {run} = page();
  run('fetch = async () => { throw new Error("network"); }');
  await assert.rejects(run('post("scan", {})'), /启动窗口/);
  run('fetch = async () => ({ok:false,status:503})');
  await assert.rejects(run('post("scan", {})'), /503.*运行日志/);
  run('fetch = async () => ({ok:true,json:async()=>{throw new Error("truncated")}})');
  await assert.rejects(run('post("scan", {})'), /响应不完整.*重新扫描/);
});

test("按字段写入时不处理隐藏行，也不写其他缺失字段", async () => {
  const {get, calls, run} = page();
  get("fieldFilter").value = "cover";
  const done = run('run(() => batch("apply"))');
  await flush();
  assert.deepEqual(calls[0].data.fields, ["cover"]);
  calls[0].finish();
  await flush();
  assert.equal(calls[1].data.path, "file2");
  assert.ok(calls[0].data.batch);
  assert.equal(calls[1].data.batch, calls[0].data.batch);
  calls[1].finish();
  await done;
  assert.equal(calls.length, 2);
  assert.equal(get("apply").disabled, true);
});

test("预览并发上限为三，暂停等在途请求完成，继续不重复处理", async () => {
  const {get, calls, run, tasks} = page();
  run('items.push({...items[0],path:"file3"})');
  const done = run('run(() => batch("preview"))');
  await flush();
  assert.equal(calls.length, 3);
  assert.equal(calls[0].data.version, "v");
  get("pause").onclick();
  calls[2].finish();
  calls[0].finish();
  await flush();
  assert.equal(calls.length, 3);
  calls[1].finish();
  await flush();
  assert.equal(get("fieldFilter").disabled, true);
  assert.match(get("stat").textContent, /已暂停/);
  assert.equal([...tasks.values()][0].rows.filter(row => row.result).length, 3);
  get("pause").onclick();
  await flush();
  assert.equal(calls[3].data.path, "file3");
  calls[3].finish();
  await done;
  assert.equal(calls.length, 4);
  assert.equal(tasks.size, 0);
  assert.equal(get("scan").disabled, false);
  assert.equal(get("pause").hidden, true);
});

test("恢复后部分写入、再暂停和再次继续均保留未勾选项与原批次", async () => {
  const {get, calls, run, tasks} = page();
  const id = randomUUID();
  const rows = [0, 1, 2].map(i => ({path: "file" + i, version: "v", candidate: {title: "歌"}}));
  tasks.set(id, {id, dir: "库", mode: "apply", filter: "", field: "", rows});
  run("render = () => { for (const it of items) it.row = {}; }");
  const recovery = run(`run(() => restoreTask("${id}"))`);
  await flush();
  calls[0].finish({dir: "库", items: rows.map(r => ({path: r.path, version: "v", missing: ["title"]}))});
  await recovery;
  assert.equal(calls.length, 1);
  run("items[1].selected = items[2].selected = false");
  const partial = get("apply").onclick();
  await flush();
  calls[1].finish({status: "ok", missing: [], version: "v2"});
  await partial;
  assert.ok(tasks.has(id));
  run("items[1].selected = items[2].selected = true");
  const next = get("apply").onclick();
  await flush();
  get("stop").onclick();
  calls[2].finish({status: "ok", missing: [], version: "v2"});
  await next;
  assert.ok(tasks.has(id));
  const last = get("apply").onclick();
  await flush();
  calls[3].finish({status: "ok", missing: [], version: "v2"});
  await last;
  assert.deepEqual(calls.slice(1).map(call => call.data.batch), [id, id, id]);
  assert.equal(tasks.size, 0);
});

test("查重后写入改变文件，不再导出旧的完全相同判断", () => {
  const {run} = page();
  run(`items[0].groups = items[1].groups = ["完全相同 #1"];
       update(items[0], {status:"ok", written:["year"], version:"new"})`);
  assert.doesNotMatch(run("reportCsv()"), /完全相同/);
});

test("暂停时停止，剩余项目不发请求，下一轮可启动", async () => {
  const {get, calls, run, tasks} = page();
  get("fieldFilter").value = "cover";
  const done = run('run(() => batch("apply"))');
  await flush();
  assert.deepEqual(calls[0].data.fields, ["cover"]);
  get("pause").onclick();
  calls[0].finish();
  await flush();
  get("stop").onclick();
  await done;
  assert.equal(calls.length, 1);
  assert.equal(tasks.size, 1);
  assert.equal(get("fieldFilter").disabled, false);
  assert.equal(get("pause").hidden, true);
  const next = run('run(() => batch("preview"))');
  await flush();
  assert.equal(calls[1].data.path, "file2");
  assert.equal(calls[1].data.field, "cover");
  calls[1].finish();
  await next;
});

test("CSV 使用当前可见行，转义换行、双引号及公式前缀", () => {
  const {get, run} = page();
  get("fieldFilter").value = "year";
  const text = run(`items[0].rel = '=公式"名,\\n'; items[1].rel = '甲'; items[2].rel = '隐藏行'; reportCsv()`);
  assert.equal(text[0], "\ufeff");
  assert.ok(text.includes(`"'=公式""名,\n"`));
  assert.match(text, /甲/);
  assert.doesNotMatch(text, /隐藏行/);
});

test("关闭历史后丢弃迟到结果，整批撤销只发送本批未撤销的编号", async () => {
  const {get, calls, run} = page();
  const old = get("historyBtn").onclick();
  get("historyClose").onclick();
  const current = get("historyBtn").onclick();
  const row = {path: "甲.mp3", created: "12:00", batch: "same", fields: ["title"]};
  calls[1].finish({entries: [
    {...row, id: 5, pending: true}, {...row, id: 4}, {...row, id: 3, path: "乙.mp3"}, {...row, id: 2, undone: true},
    {...row, id: 1, batch: "earlier"}
  ]});
  await current;
  calls[0].finish({entries: []});
  await old;
  const list = get("historyList");
  assert.equal(list.children.length, 2);
  const undo = list.children[0].children[1].children[1];
  assert.equal(undo.textContent, "撤销本批");
  const done = undo.onclick();
  assert.deepEqual(calls[2].data, {dir: "库", ids: [4, 3]});
  get("historyClose").onclick();
  assert.equal(get("historyDialog").open, true);
  calls[2].finish({restored: [4], errors: [{id: 3, msg: "文件已变化"}]});
  await flush();
  assert.equal(calls[3].url, "/api/scan");
  calls[3].finish({dir: "库", items: []});
  await done;
  assert.match(get("historyNote").textContent, /乙.mp3：文件已变化/);
  assert.equal(list.inert, false);
  get("historyClose").onclick();
  assert.equal(run("modal"), null);
  assert.equal(get("scan").disabled, false);
});
