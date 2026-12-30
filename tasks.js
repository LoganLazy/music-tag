"use strict";

const TaskStore = (() => {
  function read(request) {
    return new Promise((resolve, reject) => {
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  }

  async function transaction(mode, work) {
    const open = indexedDB.open("music-tag-tasks", 1);
    open.onupgradeneeded = () => {
      open.result.createObjectStore("jobs", {keyPath: "id"});
      open.result.createObjectStore("rows", {keyPath: ["id", "row.path"]});
    };
    const db = await read(open);
    try {
      const tx = db.transaction(["jobs", "rows"], mode);
      const committed = new Promise((resolve, reject) => {
        tx.oncomplete = () => resolve();
        tx.onabort = () => reject(tx.error || new Error("任务存储事务已中止"));
      });
      // work 只等待本事务的读取。写请求统一等提交，避免把请求成功当成落盘成功。
      let value;
      try {
        value = await work(tx.objectStore("jobs"), tx.objectStore("rows"));
      } catch (err) {
        // 同步异常（例如无法克隆的候选数据）不会自动回滚已排队的写入。
        tx.abort();
        await committed.catch(() => {});
        throw err;
      }
      await committed;
      return value;
    } finally {
      db.close();
    }
  }

  // 复合键中字符串路径排在数组之前，范围仅包含此 id 的所有行。
  const range = id => IDBKeyRange.bound([id], [id, []], false, true);

  async function begin({id, dir, mode, field, filter, sources, rows}) {
    await transaction("readwrite", (jobs, records) => {
      jobs.add({id, dir, mode, field, filter, sources, total: rows.length, done: 0, updated: Date.now()});
      rows.forEach((row, index) => records.add({id, index, row}));
    });
  }

  async function complete(id, path, result) {
    if (result == null) throw new Error("缺少任务结果");
    await transaction("readwrite", async (jobs, records) => {
      const [job, record] = await Promise.all([read(jobs.get(id)), read(records.get([id, path]))]);
      if (!job || !record) throw new Error("任务或文件记录不存在");
      if (record.row.result == null) job.done++;
      job.updated = Date.now();
      record.row.result = result;
      jobs.put(job);
      records.put(record);
    });
  }

  async function list() {
    const jobs = await transaction("readonly", jobs => read(jobs.getAll()));
    return jobs.sort((a, b) => b.updated - a.updated);
  }

  async function load(id) {
    const [job, records] = await transaction("readonly", (jobs, rows) =>
      Promise.all([read(jobs.get(id)), read(rows.getAll(range(id)))]));
    if (!job) throw new Error("任务不存在");
    return {...job, rows: records.sort((a, b) => a.index - b.index).map(record => record.row)};
  }

  async function remove(id) {
    await transaction("readwrite", (jobs, rows) => {
      jobs.delete(id);
      rows.delete(range(id));
    });
  }

  function reconcile(job, items) {
    const scanned = new Map(items.map(item => [item.path, item]));
    const completed = [], remaining = [], changed = [];
    for (const row of job.rows) {
      const item = scanned.get(row.path);
      const expected = row.result?.version ?? row.version;
      if (!item || item.error || item.version !== expected) changed.push(row.path);
      else if (row.result != null) completed.push({item, result: row.result});
      else remaining.push({item, row});
    }
    return {completed, remaining, changed};
  }

  return {begin, complete, list, load, remove, reconcile};
})();
