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
  const context = vm.createContext({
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
  return {get, calls, run};
}

const flush = () => new Promise(resolve => setImmediate(resolve));

test("按字段写入时不处理隐藏行，也不写其他缺失字段", async () => {
  const {get, calls, run} = page();
  get("fieldFilter").value = "cover";
  const done = run('run(() => batch("apply"))');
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

test("暂停会等当前请求完成，继续不重复处理", async () => {
  const {get, calls, run} = page();
  const done = run('run(() => batch("preview"))');
  get("pause").onclick();
  calls[0].finish();
  await flush();
  assert.equal(calls.length, 1);
  assert.equal(get("fieldFilter").disabled, true);
  assert.match(get("stat").textContent, /已暂停/);
  get("pause").onclick();
  await flush();
  assert.equal(calls[1].data.path, "file1");
  calls[1].finish();
  await flush();
  calls[2].finish();
  await done;
  assert.equal(calls.length, 3);
  assert.equal(get("scan").disabled, false);
  assert.equal(get("pause").hidden, true);
});

test("暂停时停止，剩余项目不发请求，下一轮可启动", async () => {
  const {get, calls, run} = page();
  get("fieldFilter").value = "cover";
  const done = run('run(() => batch("preview"))');
  assert.equal(calls[0].data.field, "cover");
  get("pause").onclick();
  calls[0].finish();
  await flush();
  get("stop").onclick();
  await done;
  assert.equal(calls.length, 1);
  assert.equal(get("fieldFilter").disabled, false);
  assert.equal(get("pause").hidden, true);
  const next = run('run(() => batch("preview"))');
  assert.equal(calls[1].data.path, "file2");
  calls[1].finish();
  await next;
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
