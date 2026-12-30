const MediaReview = (() => {
  function add(parent, tag, cls, text = "") {
    const node = document.createElement(tag);
    node.className = "media-" + cls;
    node.textContent = text;
    parent.append(node);
    return node;
  }

  function button(parent, cls, text, click) {
    const node = add(parent, "button", cls, text);
    node.type = "button";
    node.onclick = click;
    return node;
  }

  function picture(parent, url, status) {
    const img = add(parent, "img", "image");
    img.alt = "封面";
    img.referrerPolicy = "no-referrer";
    img.onload = () => {
      status.textContent = `${img.naturalWidth} × ${img.naturalHeight}`;
    };
    img.onerror = () => {
      img.remove();
      status.textContent = "加载失败";
    };
    img.src = url;
    return img;
  }

  function enlarge(parent, url) {
    // 随所在行一起卸载，不向 body 或外层弹窗注册监听。
    const dialog = add(parent, "dialog", "viewer");
    dialog.setAttribute("aria-label", "封面原图");
    dialog.onclose = () => dialog.remove();
    const bar = add(dialog, "div", "tools");
    const status = add(bar, "span", "size", "加载中…");
    const zoom = button(bar, "control", "原始尺寸", () => {
      const full = frame.classList.toggle("media-full");
      zoom.textContent = full ? "适应窗口" : "原始尺寸";
    });
    button(bar, "control", "关闭", () => dialog.close());
    const frame = add(dialog, "div", "frame");
    picture(frame, url, status);
    dialog.showModal();
  }

  function thumbnail(parent, url) {
    if (!url) return;
    const open = button(parent, "thumb", "", () => enlarge(parent, url));
    open.setAttribute("aria-label", "放大封面");
    const size = add(open, "span", "size", "加载中…");
    picture(open, url, size);
  }

  function covers(root, song, candidates, local, onCover) {
    add(root, "strong", "title", "封面核对");
    const pair = add(root, "div", "pair");
    const before = add(pair, "div", "art", "读取中…");
    const after = add(pair, "div", "art");
    local.then(data => {
      if (!root.isConnected) return;
      before.textContent = data ? "暂无封面" : "读取失败";
      if (data?.cover) {
        before.replaceChildren();
        thumbnail(before, data.cover);
      }
    });
    add(pair, "span", "label", "本地");
    add(pair, "span", "label", "候选");

    const choices = new Map();
    for (const item of [song, ...candidates]) {
      if (item.album_img && !choices.has(item.album_img)) {
        choices.set(item.album_img, [item.source, item.album || item.title].filter(Boolean).join(" · "));
      }
    }
    if (!choices.size) {
      after.textContent = "暂无封面";
      return;
    }
    const select = add(root, "select", "choice");
    select.setAttribute("aria-label", "浏览候选封面");
    for (const [url, label] of choices) {
      const number = select.length + 1;
      add(select, "option", "option", `${number}. ${label || "候选封面"}`).value = url;
    }
    const row = add(root, "div", "selection");
    const feedback = add(row, "span", "feedback", song.album_img ? "默认第 1 张" : "尚未选用");
    feedback.setAttribute("role", "status");
    button(row, "apply", "选用此封面", () => {
      if (!root.isConnected) return;
      onCover(select.value);
      feedback.textContent = `已选第 ${select.selectedIndex + 1} 张`;
    });
    select.onchange = () => {
      after.replaceChildren();
      thumbnail(after, select.value);
    };
    select.onchange();
  }

  function mount(parent, {song, candidates = [], existing, local, loadLyric, onCover, onLyric}) {
    parent.replaceChildren();
    const root = add(parent, "section", "review");
    const original = local.catch(() => null);
    covers(root, song, candidates, original, onCover);

    const tabs = add(root, "div", "tabs");
    add(tabs, "strong", "title", "歌词");
    const mine = button(tabs, "control", "本地", () => show(false));
    const other = button(tabs, "control", "候选", () => show(true));
    const check = add(root, "div", "check");
    check.setAttribute("role", "status");
    const text = add(root, "pre", "lyric");
    let revision = 0, request, delivered = false;

    async function show(candidate) {
      if (candidate && !root.isConnected) return;
      const version = ++revision;
      mine.setAttribute("aria-pressed", String(!candidate));
      other.setAttribute("aria-pressed", String(candidate));
      text.textContent = "";
      text.scrollTop = 0;
      check.textContent = "读取中…";
      check.classList.remove("media-warning");
      if (candidate && !request) {
        request = Promise.resolve().then(loadLyric).catch(() => null).then(result => {
          if (!result?.lyric?.trim()) request = null;
          return result;
        });
      }
      const data = await (candidate ? request : original);
      if (!root.isConnected || version !== revision) return;
      if (!data || !data.lyric?.trim()) {
        check.textContent = !data ? "读取失败" : "暂无歌词";
        if (candidate) check.textContent += "，点击候选重试";
        else if (!data && existing?.lyric) check.textContent += "，本地已有歌词";
        return;
      }
      text.textContent = data.lyric;
      const {timed, issues} = data.timeline;
      check.textContent = `${timed} 个时间戳 · ${issues.length ? issues.join("；") : "时间轴正常"}`;
      check.classList.toggle("media-warning", !!issues.length);
      if (candidate && !delivered) {
        delivered = true;
        onLyric(data.lyric);
      }
    }
    show(false);
  }

  return {mount, thumbnail};
})();
