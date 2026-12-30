// NODE_PATH 指向含 jsdom 的 node_modules 后运行 node --test tests/test_media.js。
const {test, describe} = require("node:test");
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
let JSDOM;
try {
  ({JSDOM} = require("jsdom"));
} catch (err) {
  if (!err.message.startsWith("Cannot find module 'jsdom'")) throw err;
}

const source = readFileSync(join(__dirname, "..", "media.js"), "utf8");
const tick = () => new Promise(resolve => setImmediate(resolve));
const image = n => "data:image/png;base64,AAAA" + n;
const sample = (lyric, issues = []) => ({lyric, timeline: {timed: 2, issues}});

function page() {
  const {window} = new JSDOM("<div></div>", {runScripts: "outside-only"});
  const parent = window.document.querySelector("div");
  const api = window.eval(source + "\nMediaReview");
  const query = selector => parent.querySelector(".media-" + selector);
  const covers = [], lyrics = [];
  const song = {album_img: image(1), album: "<i>甲</i>"};
  const mount = options => api.mount(parent, {
    song, candidates: [song, {album_img: image(2), album: "乙"}],
    local: Promise.resolve({...sample("原文"), cover: image(3)}),
    onCover: url => covers.push(url), onLyric: text => lyrics.push(text),
    ...options
  });
  const tab = candidate => query("tabs").querySelectorAll("button")[Number(candidate)].click();
  return {window, parent, api, query, covers, lyrics, mount, tab};
}

describe("MediaReview", {skip: !JSDOM && "需要 jsdom"}, () => {
  test("只在明确选用时回传候选封面，浏览不改原始候选", async () => {
    const {query, mount, covers, parent} = page();
    mount();
    await tick();
    const select = query("choice");
    assert.equal(select.length, 2);
    assert.equal(select.value, image(1));
    assert.equal(parent.querySelector("i"), null);
    select.selectedIndex = 1;
    select.onchange();
    assert.deepEqual([...parent.querySelectorAll("img")].map(img => img.src), [image(3), image(2)]);
    assert.deepEqual(covers, []);
    query("apply").click();
    assert.match(query("feedback").textContent, /已选第 2 张/);
    assert.deepEqual(covers, [image(2)]);
  });

  test("列表原图、尺寸、加载失败、关闭及更换容器", () => {
    const {window, parent, api, query, mount} = page();
    const proto = window.HTMLDialogElement.prototype;
    proto.showModal = function () { this.open = true; };
    proto.close = function () { this.dispatchEvent(new window.Event("close")); };
    api.thumbnail(parent, image(4));
    const img = query("image");
    assert.equal(img.referrerPolicy, "no-referrer");
    Object.defineProperties(img, {naturalWidth: {value: 700}, naturalHeight: {value: 800}});
    img.onload();
    assert.equal(query("size").textContent, "700 × 800");
    query("thumb").click();
    assert.equal(query("frame img").src, image(4));
    query("control").click();
    assert.ok(query("full"));
    query("frame img").onerror();
    assert.match(query("viewer").textContent, /加载失败/);
    query("tools button:last-child").click();
    assert.equal(query("viewer"), null);
    query("thumb").click();
    mount();
    assert.equal(window.document.querySelector("dialog"), null);
  });

  test("按需取一次，切回本地时不展示或交付迟到歌词", async () => {
    const {mount, tab, query, lyrics, parent} = page();
    const pending = Promise.withResolvers();
    let calls = 0;
    mount({loadLyric: () => { calls++; return pending.promise; }});
    await tick();
    assert.equal(calls, 0);
    tab(true);
    tab(true);
    tab(false);
    const text = "一\n<b>二</b>\n";
    pending.resolve(sample(text, ["时间倒退"]));
    await tick();
    assert.equal(query("lyric").textContent, "原文");
    assert.deepEqual(lyrics, []);
    tab(true);
    await tick();
    assert.equal(query("lyric").textContent, text);
    assert.match(query("check").textContent, /2 个时间戳 · 时间倒退/);
    assert.equal(parent.querySelector("b"), null);
    tab(false);
    tab(true);
    await tick();
    assert.equal(calls, 1);
    assert.deepEqual(lyrics, [text]);
  });

  test("失败、空白均可重试，不交付空值或显示异常原文", async () => {
    const {mount, tab, query, lyrics} = page();
    let tries = 0;
    mount({local: Promise.reject(Error("private")), loadLyric: async () => {
      if (++tries === 1) throw Error("private");
      return sample(tries === 2 ? " \n" : "候选");
    }});
    await tick();
    for (const message of ["读取失败", "暂无歌词"]) {
      tab(true);
      await tick();
      assert.match(query("check").textContent, new RegExp(message));
      assert.doesNotMatch(query("review").textContent, /private/);
      assert.deepEqual(lyrics, []);
    }
    tab(true);
    await tick();
    assert.deepEqual(lyrics, ["候选"]);
  });

  test("同一 parent 重挂载后旧请求不再交付", async () => {
    const {mount, tab, lyrics, query} = page();
    const late = Promise.withResolvers();
    mount({loadLyric: () => late.promise, local: late.promise});
    tab(true);
    await tick();
    mount();
    late.resolve({...sample("旧数据"), cover: image(5)});
    await tick();
    assert.equal(query("lyric").textContent, "原文");
    assert.equal(query("image").src, image(3));
    assert.deepEqual(lyrics, []);
  });
});
