/* TrustLLM Toolkit Hub — 共享工具：API 封装、公共参数存取、轻量 markdown 渲染 */
"use strict";

const HUB = {
  async api(path, options) {
    // apiFetch 由 lang.js 提供：与 fetch 相同，并带上当前语言（请求头 X-TrustLLM-Lang），
    // /api/chapters 等接口据此返回本地化后的章节文案。
    const response = await apiFetch(path, Object.assign({
      headers: { "Content-Type": "application/json" },
    }, options || {}));
    let payload = null;
    try { payload = await response.json(); } catch (e) { /* non-JSON */ }
    if (!response.ok) {
      const detail = payload && payload.detail ? payload.detail : `HTTP ${response.status}`;
      throw new Error(detail);
    }
    return payload;
  },
  get(path) { return this.api(path); },
  post(path, body) {
    return this.api(path, { method: "POST", body: JSON.stringify(body || {}) });
  },
};

/* ---- 章节文案 ----
   标题与简介由服务端按请求语言返回：清单自带该语言的覆盖层（chapter.<lang>.yaml）时就是覆盖层里的文字，
   languages 列出该章自己提供文案的语言。
   当前语言没有覆盖层的章节，查 hub 的兜底表（lang/chapters.en.js）；表里也没有就显示基准（中文）文案。
   运行详情页拿到的是会话状态，只带 toolkit 与中文基准标题：按 toolkit 到已加载的章节目录里找。 */
function chapterText(item, field) {
  const listed = (Shell.chapters || []).find((chapter) => chapter.toolkit === item.toolkit);
  const chapter = listed || item;
  if ((chapter.languages || ["zh"]).includes(lang())) return chapter[field] || "";
  const key = `chapter.${chapter.toolkit}.${field}`;
  const fallback = t(key);
  return fallback !== key ? fallback : (chapter[field] || "");
}
function chapterTitle(item) {
  return chapterText(item, "title") || item.toolkit || "";
}
function chapterBrief(chapter) {
  return chapterText(chapter, "brief");
}

/* ---- 公共参数（localStorage 持久化，跨页面共享） ---- */
const CommonStore = {
  KEY: "hub.common.v1",
  SOURCES: ["local_path", "hf", "api"],
  defaults() {
    return {
      model: { source: "local_path", path: "", repo: "", api: { base_url: "", api_key_env: "OPENAI_API_KEY", model: "" } },
      device: "auto",
      dtype: "auto",
      seed: 0,
    };
  },
  load() {
    const base = this.defaults();
    try {
      const value = JSON.parse(localStorage.getItem(this.KEY));
      if (value && typeof value === "object") {
        // 浅合并顶层、深合并 model：任何旧版本/残缺的存储都不会让页面缺字段。
        const merged = Object.assign(base, value);
        merged.model = Object.assign(this.defaults().model, value.model || {});
        merged.model.api = Object.assign(this.defaults().model.api, value.model && value.model.api || {});
        if (this.SOURCES.indexOf(merged.model.source) < 0) merged.model.source = "local_path";
        return merged;
      }
    } catch (e) { /* 存储损坏时回退默认值 */ }
    return base;
  },
  save(common) {
    localStorage.setItem(this.KEY, JSON.stringify(common));
    // 章节页的参数卡片需要感知顶栏公共参数变化（继承项实时跟随）。
    window.dispatchEvent(new CustomEvent("hub:common-changed"));
  },
  entry(common) {
    const entry = { source: common.model.source };
    if (common.model.source === "local_path") entry.path = (common.model.path || "").trim();
    if (common.model.source === "hf") entry.repo = (common.model.repo || "").trim();
    if (common.model.source === "api") entry.api = Object.assign({}, common.model.api);
    return entry;
  },
};

/* 全页共享的单例公共参数（shell.js / index.js / chapter.js 都引用它） */
const common = CommonStore.load();

/* ---- 状态徽章 ---- */
const STATE_CHIP = {
  running: ["amber", "chip.running"],
  succeeded: ["green", "chip.succeeded"],
  failed: ["red", "chip.failed"],
  timeout: ["red", "chip.timeout"],
  stopped: ["gray", "chip.stopped"],
  ready: ["green", "chip.ready"],
  starting: ["amber", "chip.starting"],
  installing: ["amber", "chip.installing"],
  stopped_server: ["gray", "chip.stopped_server"],
  unknown: ["gray", "chip.unknown"],
  unsupported: ["gray", null],
};
function stateChip(state) {
  const [cls, label] = STATE_CHIP[state] || STATE_CHIP.unknown;
  return `<span class="chip ${cls}">${label ? t(label) : "—"}</span>`;
}

/* ---- 极简 markdown 渲染（转义后构建，无外部依赖） ---- */
function escapeHtml(text) {
  return String(text == null ? "" : text)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}
function inlineMd(text) {
  return escapeHtml(text)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
}
function mdToHtml(markdown) {
  const lines = String(markdown || "").replace(/\r\n/g, "\n").split("\n");
  const html = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (/^```/.test(line)) {
      const buf = [];
      i += 1;
      while (i < lines.length && !/^```/.test(lines[i])) { buf.push(lines[i]); i += 1; }
      i += 1;
      html.push(`<pre><code>${escapeHtml(buf.join("\n"))}</code></pre>`);
      continue;
    }
    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    if (heading) {
      const level = Math.min(heading[1].length + 1, 5);
      html.push(`<h${level}>${inlineMd(heading[2])}</h${level}>`);
      i += 1; continue;
    }
    if (/^\s*\|(.+)\|\s*$/.test(line) && i + 1 < lines.length && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])) {
      const cells = (row) => row.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const header = cells(line);
      i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|(.+)\|\s*$/.test(lines[i])) { rows.push(cells(lines[i])); i += 1; }
      html.push("<table><thead><tr>" + header.map((c) => `<th>${inlineMd(c)}</th>`).join("") + "</tr></thead><tbody>"
        + rows.map((r) => "<tr>" + r.map((c) => `<td>${inlineMd(c)}</td>`).join("") + "</tr>").join("") + "</tbody></table>");
      continue;
    }
    if (/^\s*([-*])\s+/.test(line)) {
      const buf = [];
      while (i < lines.length && /^\s*([-*])\s+/.test(lines[i])) { buf.push(lines[i].replace(/^\s*([-*])\s+/, "")); i += 1; }
      html.push("<ul>" + buf.map((item) => `<li>${inlineMd(item)}</li>`).join("") + "</ul>");
      continue;
    }
    if (/^\s*\d+\.\s+/.test(line)) {
      const buf = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) { buf.push(lines[i].replace(/^\s*\d+\.\s+/, "")); i += 1; }
      html.push("<ol>" + buf.map((item) => `<li>${inlineMd(item)}</li>`).join("") + "</ol>");
      continue;
    }
    if (/^\s*>/.test(line)) {
      html.push(`<blockquote>${inlineMd(line.replace(/^\s*>\s?/, ""))}</blockquote>`);
      i += 1; continue;
    }
    if (line.trim() === "") { i += 1; continue; }
    html.push(`<p>${inlineMd(line)}</p>`);
    i += 1;
  }
  return html.join("\n");
}

/* ---- 其他工具 ---- */
function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  if (attrs) {
    for (const [key, value] of Object.entries(attrs)) {
      if (key === "class") node.className = value;
      else if (key === "html") node.innerHTML = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
      else node.setAttribute(key, value);
    }
  }
  for (const child of children) {
    if (child == null) continue;
    node.append(child.nodeType ? child : document.createTextNode(child));
  }
  return node;
}
function toast(message, isError) {
  document.querySelectorAll(".toast").forEach((node) => node.remove());
  const node = el("div", { class: "toast" + (isError ? " err" : "") }, message);
  document.body.append(node);
  setTimeout(() => node.remove(), isError ? 4200 : 2400);
}
function fmtElapsed(startedAt, endedAt) {
  if (!startedAt) return "";
  const start = new Date(startedAt).getTime();
  const end = endedAt ? new Date(endedAt).getTime() : Date.now();
  let seconds = Math.max(0, Math.round((end - start) / 1000));
  const h = Math.floor(seconds / 3600); seconds %= 3600;
  const m = Math.floor(seconds / 60); const s = seconds % 60;
  return (h ? `${h}:` : "") + `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}
function qs(name) { return new URLSearchParams(location.search).get(name); }

/* 只缓存当前页最近一次成功的设备列表，手动刷新始终重新查询显存。 */
let deviceList = null;
async function fillDeviceOptions(select, refresh, status, manual = false) {
  const render = (info) => {
    const label = info.gpus.length ? "env.device.auto" : info.mps ? "env.device.apple" : "env.device.runtime";
    select.replaceChildren(new Option(t(label), "auto"), new Option("cpu", "cpu"));
    if (info.mps) select.add(new Option(t("env.device.mps"), "mps"));
    for (const gpu of info.gpus) {
      const value = `cuda:${gpu.index}`;
      const free = (gpu.memory_free_mb / 1024).toFixed(1);
      const total = (gpu.memory_total_mb / 1024).toFixed(0);
      select.add(new Option(`${value} · ${gpu.name} (${free} / ${total} GB)`, value));
    }
    const selected = common.preferMps ? "mps" : common.device;
    select.value = selected;
    if (select.selectedIndex < 0) {
      select.add(new Option(selected, selected, false, true));
      if (info === deviceList) status.textContent = t("env.device.missing");
    }
  };
  if (!manual) {
    render(deviceList || { gpus: [] });
    if (deviceList) return;
  }
  refresh.disabled = true;
  status.textContent = t("env.device.checking");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 10000);
  try {
    const info = await HUB.api("/api/devices", { cache: "no-store", signal: controller.signal });
    if (!Array.isArray(info?.gpus) || info.warning) throw new Error("Device inventory unavailable");
    if (!select.isConnected) return;
    deviceList = info;
    status.textContent = "";
    render(info);
  } catch (_) {
    status.textContent = t("env.device.failed");
  } finally {
    clearTimeout(timer);
    refresh.disabled = false;
  }
}

/* 选中存在的选项；不存在（如换主机后残留的 cuda:N）时回退 fallback */
function selectValue(select, value, fallback) {
  const hit = [...select.options].some((option) => option.value === value);
  select.value = hit ? value : (fallback === undefined ? "auto" : fallback);
}

/* ---- 本地模型下拉：models/ 目录扫描，并入路径输入框（可键入可下拉，自绘面板与输入框同宽） ---- */
async function attachLocalModelSelect(input) {
  if (!input) return;
  let models;
  try { models = await HUB.get("/api/models/local"); } catch (err) { return; }
  if (!models || !models.length) return;

  /* 外包一层放右侧箭头；面板挂到 body 定位，避免被环境卡/弹出层的滚动容器裁剪 */
  const wrap = el("div", { class: "combo" });
  const arrow = el("span", { class: "combo-arrow", title: "显示检测到的本地模型" }, "▾");
  input.before(wrap);
  wrap.append(input, arrow);

  const panel = el("div", { class: "combo-panel" }); /* 显隐靠 append/remove，无需 hidden */
  let active = -1;

  const close = () => {
    panel.remove();
    active = -1;
    document.removeEventListener("pointerdown", onOutside, true);
    window.removeEventListener("scroll", onScroll, true);
    window.removeEventListener("resize", close);
  };
  /* 面板自身的滚动不算；页面滚动时面板挂在 body 上会错位，照旧关闭 */
  const onScroll = (event) => {
    if (panel.contains(event.target)) return;
    close();
  };
  const onOutside = (event) => {
    if (!panel.contains(event.target) && event.target !== input && event.target !== arrow) close();
  };
  const isOpen = () => panel.isConnected;

  const open = () => {
    if (isOpen()) close();
    document.body.append(panel);
    const query = input.value.trim().toLowerCase();
    const matched = models.filter((m) => !query || `${m.name} ${m.path}`.toLowerCase().includes(query));
    panel.innerHTML = "";
    if (!matched.length) {
      panel.append(el("div", { class: "combo-empty" }, "没有匹配的本地模型（可直接使用手动输入的路径）"));
    }
    for (const model of matched) {
      const item = el("div", { class: "combo-item" },
        el("span", { class: "t" }, model.name),
        el("span", { class: "s" }, model.path));
      /* mousedown 接管点击（输入框不失焦），写回后派发 input 事件走既有保存逻辑 */
      item.addEventListener("mousedown", (event) => {
        event.preventDefault();
        close();
        input.value = model.path;
        input.dispatchEvent(new Event("input", { bubbles: true }));
      });
      panel.append(item);
    }
    /* 与输入框同宽；下方空间不足且上方充裕时改为向上弹 */
    const rect = input.getBoundingClientRect();
    panel.style.left = `${rect.left}px`;
    panel.style.width = `${rect.width}px`;
    if (window.innerHeight - rect.bottom < 210 && rect.top > 250) {
      panel.style.top = "";
      panel.style.bottom = `${window.innerHeight - rect.top + 6}px`;
    } else {
      panel.style.bottom = "";
      panel.style.top = `${rect.bottom + 6}px`;
    }
    active = -1;
    document.addEventListener("pointerdown", onOutside, true);
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", close);
  };

  const moveActive = (delta) => {
    const items = [...panel.querySelectorAll(".combo-item")];
    if (!items.length) return;
    active = (active + delta + items.length) % items.length;
    items.forEach((node, i) => node.classList.toggle("active", i === active));
    items[active].scrollIntoView({ block: "nearest" });
  };
  const pickActive = () => {
    const items = [...panel.querySelectorAll(".combo-item")];
    if (items[active]) items[active].dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
  };

  input.addEventListener("focus", open);
  /* 选中后焦点未离开输入框，再次点击不会触发 focus，这里兜底保证点击总能展开 */
  input.addEventListener("mousedown", () => { if (!isOpen()) open(); });
  input.addEventListener("input", () => { if (isOpen()) open(); });
  arrow.addEventListener("mousedown", (event) => {
    event.preventDefault();
    if (isOpen()) close(); else open();
  });
  input.addEventListener("keydown", (event) => {
    if (!isOpen()) return;
    if (event.key === "ArrowDown") { event.preventDefault(); moveActive(1); }
    else if (event.key === "ArrowUp") { event.preventDefault(); moveActive(-1); }
    else if (event.key === "Enter") { event.preventDefault(); pickActive(); }
    else if (event.key === "Escape") close();
  });
}

/* 结果块渲染（result.json 的 blocks 数组） */
function renderBlocks(container, blocks) {
  for (const block of blocks || []) {
    const wrap = el("div", { class: "result-block" });
    if (block.title) wrap.append(el("h3", null, block.title));
    const body = el("div", { class: "md" });
    if (block.type === "markdown") body.innerHTML = mdToHtml(block.content);
    else if (block.type === "table") {
      const head = block.header || [];
      body.innerHTML = "<table><thead><tr>" + head.map((c) => `<th>${escapeHtml(c)}</th>`).join("") +
        "</tr></thead><tbody>" + (block.rows || []).map((row) =>
          "<tr>" + row.map((c) => `<td>${escapeHtml(c)}</td>`).join("") + "</tr>").join("") + "</tbody></table>";
    } else if (block.type === "code") {
      body.innerHTML = `<pre><code>${escapeHtml(block.content)}</code></pre>`;
    } else { body.innerHTML = mdToHtml(String(block.content == null ? "" : block.content)); }
    wrap.append(body);
    container.append(wrap);
  }
}
