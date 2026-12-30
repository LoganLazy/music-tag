const test = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const {randomUUID} = require("node:crypto");
const vm = require("node:vm");

const source = readFileSync(join(__dirname, "..", "tasks.js"), "utf8");
const store = vm.runInThisContext(`(() => { ${source}\nreturn TaskStore; })()`);

test("已完成行以写后版本为准，无返回版本时回退到初始版本", () => {
  const rows = [
    {path: "a", version: "1", result: {status: "ok", version: "2"}},
    {path: "b", version: "1", result: {status: "fail"}},
    {path: "c", version: "1", result: {status: "partial", version: "2"}},
    {path: "d", version: "1", result: {status: "preview"}}
  ];
  const items = [
    {path: "b", version: "1"}, {path: "a", version: "2"},
    {path: "c", version: "1"}, {path: "d", version: "2"}
  ];
  const result = store.reconcile({rows}, items);
  assert.deepEqual(result, {
    completed: [{item: items[1], result: rows[0].result}, {item: items[0], result: rows[1].result}],
    remaining: [], changed: ["c", "d"]
  });
  assert.equal(result.completed[0].item, items[1]);
});

test("只续跑原任务中未变且可读的行，保留写入选择和顺序，不修改输入", () => {
  const rows = [
    {path: "z", version: "1", candidate: {title: "歌"}, missing: ["title"]},
    {path: "gone", version: "1"},
    {path: "a", version: "1", result: null},
    {path: "edited", version: "1"},
    {path: "error", version: "1"},
    {path: "failedRead", version: "1", result: {status: "ok"}}
  ];
  const items = [
    {path: "new", version: "1"}, {path: "a", version: "1"},
    {path: "z", version: "1", missing: []}, {path: "edited", version: "2"},
    {path: "error", version: "1", error: "读取失败"},
    {path: "failedRead", version: "1", error: "读取失败"}
  ];
  const before = structuredClone({rows, items});
  const result = store.reconcile({rows}, items);
  assert.deepEqual({rows, items}, before);
  assert.deepEqual(result, {
    completed: [], remaining: [{item: items[2], row: rows[0]}, {item: items[1], row: rows[2]}],
    changed: ["gone", "edited", "error", "failedRead"]
  });
  assert.equal(result.remaining[0].item, items[2]);
});

test("IndexedDB 任务隔离、重复完成、失败回滚及删除后迟到的结果", {
  skip: typeof indexedDB === "undefined" && "当前 Node 无 IndexedDB"
}, async t => {
  const rows = [{path: "z", version: "1", missing: ["title"]}, {path: "a", version: "2"}];
  const job = {id: randomUUID(), dir: "库", mode: "preview", field: "", filter: "", sources: ["源"]};
  const other = {...job, id: randomUUID()};
  t.after(() => Promise.all([store.remove(job.id), store.remove(other.id)]));
  await Promise.all([store.begin({...job, rows}), store.begin({...other, rows})]);
  const result = {status: "preview", candidate: {title: "歌"}};
  await Promise.all([store.complete(job.id, "z", result), store.complete(job.id, "z", result)]);
  await assert.rejects(store.begin({...job, rows: []}));
  await assert.rejects(store.complete(job.id, "a", {invalid: () => {}}));
  await assert.rejects(store.complete(job.id, "absent", result));
  const list = await store.list();
  const summary = list.find(entry => entry.id === job.id);
  assert.ok(summary.updated > 0);
  assert.deepEqual(summary, {...job, total: 2, done: 1, updated: summary.updated});
  assert.ok(list.every((entry, i) => !i || list[i - 1].updated >= entry.updated));
  assert.deepEqual(await store.load(job.id), {...summary, rows: [{...rows[0], result}, rows[1]]});
  await store.remove(job.id);
  await assert.rejects(store.complete(job.id, "a", result));
  await assert.rejects(store.load(job.id));
  assert.equal((await store.load(other.id)).done, 0);
});
