/* shell.js — 全页共用骨架：左侧章节目录 + 顶栏（语言切换 / 反馈 / 版本角标）
   同时负责页内路由：总览（/）与各章节工作台（/?toolkit=x）都是同一文档里的视图，
   切换用 history.pushState + 显隐完成，绝不整页跳转——否则各章常驻 iframe 会被销毁。 */
"use strict";

const FEEDBACK_URL = "https://trustllm.trustaid.net/feedback/";
// 英文版反馈页带 ?lang=en；中文版沿用无参数地址
const feedbackUrl = () => (lang() === "en" ? FEEDBACK_URL + "?lang=en" : FEEDBACK_URL);

const Shell = {
  chapters: [],
  chapterError: null,
  ready: null,          // init() 的 promise（可重复调用，只初始化一次）
  itemEls: {},          // toolkit -> 侧栏项（切 active 用，避免重建侧栏）
  onShow: null,         // 视图切换回调（章节工作台在此挂接：toolkit 为 null = 总览）
  infoReady: null,      // /api/hub-info 的 promise（可重复调用，只请求一次）

  init() {
    if (!this.ready) this.ready = this._init();
    return this.ready;
  },

  /* hub 基础信息（只请求一次）：环境表单的提示文案（models 目录）与版本角标共用。
     角标初始化仍由 _init 在侧栏渲染后触发——initVersionBadge 找不到角标节点会直接返回 */
  hubInfo() {
    if (!this.infoReady) this.infoReady = HUB.get("/api/hub-info");
    return this.infoReady;
  },

  async _init() {
    try {
      this.chapters = await HUB.get("/api/chapters");
    } catch (err) {
      this.chapterError = err;
    }
    this.renderSidebar();
    this.renderTopbar();
    this.hubInfo().then((info) => {
      this.initVersionBadge(info);
    }).catch(() => {});
    window.addEventListener("popstate", (event) => {
      this.show(event.state && "trustllm" in event.state ? event.state.toolkit : qs("toolkit"));
    });
    const toolkit = this.toolkitFromUrl();
    if (this.chapterError && toolkit && document.getElementById("chapter-loading")) return;
    this.show(toolkit);
  },

  /* ---- 页内路由 ---- */
  toolkitFromUrl() { return qs("toolkit"); },

  urlFor(toolkit) {
    return toolkit ? `${location.pathname}?toolkit=${encodeURIComponent(toolkit)}` : location.pathname;
  },

  navigate(toolkit, { replace = false } = {}) {
    const url = this.urlFor(toolkit);
    const state = { trustllm: true, toolkit: toolkit || null };
    if (replace) history.replaceState(state, "", url);
    else history.pushState(state, "", url);
    this.show(toolkit || null);
  },

  show(toolkit) {
    if (toolkit && !this.chapters.some((item) => item.toolkit === toolkit && item.enabled)) toolkit = null;
    this.current = toolkit || null;
    const overview = document.getElementById("view-overview");
    const chapterView = document.getElementById("view-chapter");
    if (overview) overview.hidden = !!toolkit;
    if (chapterView) chapterView.hidden = !toolkit;
    document.documentElement.classList.remove("chapter-pending");
    for (const [key, node] of Object.entries(this.itemEls)) {
      node.classList.toggle("active", key === (toolkit || "__home"));
    }
    if (toolkit) {
      const chapter = this.chapters.find((item) => item.toolkit === toolkit);
      document.title = chapter ? `${chapterTitle(chapter)} · ${t("brand.name")}` : t("page.title.chapter");
    } else {
      document.title = t("page.title.index");
    }
    if (this.onShow) this.onShow(toolkit || null);
  },

  /* 侧栏章节项的第二行状态文案（工作台启动/停止服务后调用） */
  setChapterState(toolkit, text) {
    const node = this.itemEls[toolkit];
    const state = node?.querySelector(".side-state");
    if (state) state.textContent = text;
  },

  // 匿名安装 ID：cookie 在同一主机的不同端口间共享，localStorage 仅作回退。
  installId() {
    const name = "trustllm_install_id";
    const saved = document.cookie.split("; ").find((row) => row.startsWith(`${name}=`));
    let value = saved ? decodeURIComponent(saved.slice(name.length + 1)) : localStorage.getItem("trustllm.install_id");
    if (!value || !/^[A-Za-z0-9][A-Za-z0-9_.:-]{7,127}$/.test(value)) {
      value = (crypto.randomUUID && crypto.randomUUID()) || `tk-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
    }
    localStorage.setItem("trustllm.install_id", value);
    if (!saved) document.cookie = `${name}=${encodeURIComponent(value)}; path=/; max-age=31536000; SameSite=Lax`;
    return value;
  },

  /* ---- 版本角标与更新提醒（只管 hub 自身；各章节由其前端独立检查，与 hub 解耦） ---- */

  initVersionBadge(info) {
    const node = document.getElementById("shell-hub-info");
    if (!node) return;
    this.badgeNode = node;
    // 测试钩子：localStorage["update.test.local"] 可强制「本地版本号」以验证提醒 UI。
    this.localVersion = String(localStorage.getItem("update.test.local") || info.version || "");
    // 旧版后端进程的 hub-info 没有 version 字段时保持角标原样（重启后端后生效）。
    if (!this.localVersion) return;
    this.repo = String(info.update_check_repo || "");
    this.running = info.running;
    this.maxRuns = info.max_concurrent_runs;
    this.latest = null;
    node.addEventListener("click", () => this.onBadgeClick());
    this.renderBadge();
    this.checkUpdate();
  },

  hasUpdate() {
    if (!this.latest) return false;
    if (compareVersions(this.latest, this.localVersion) <= 0) return false;
    const ignored = localStorage.getItem("update.ignored.hub");
    if (ignored && compareVersions(this.latest, ignored) <= 0) return false;
    return true;
  },

  renderBadge() {
    const node = this.badgeNode;
    if (!node) return;
    const outOfDate = this.hasUpdate();
    node.textContent = tf("badge.runs", { version: this.localVersion, running: this.running, max: this.maxRuns })
      + (outOfDate ? tf("badge.update", { latest: this.latest }) : "");
    node.classList.toggle("update", outOfDate);
    node.title = outOfDate ? t("badge.title.update") : t("badge.title.check");
  },

  async checkUpdate() {
    if (!this.repo) return null;
    const latest = await fetchLatestVersion();
    if (latest) {
      this.latest = latest;
      this.renderBadge();
    }
    return latest;
  },

  async onBadgeClick() {
    if (this.hasUpdate()) {
      this.showUpdateModal();
      return;
    }
    toast(t("update.checking"));
    const latest = await this.checkUpdate();
    if (latest && this.hasUpdate()) this.showUpdateModal();
    else if (latest) toast(t("update.latest"));
    else toast(checkError, true);
  },

  showUpdateModal() {
    document.querySelectorAll("[data-update-modal]").forEach((node) => node.remove());
    const closeModal = () => mask.remove();
    const mask = el("div", { class: "modal-mask", "data-update-modal": "1" });
    mask.addEventListener("click", (event) => { if (event.target === mask) closeModal(); });
    const body = el("div", { class: "body" },
      el("p", { style: "margin:0 0 10px" },
        t("update.current") + " ", el("strong", null, `v${this.localVersion}`),
        " → " + t("update.latestVersion") + " ", el("strong", { style: "color:var(--warn)" }, `v${this.latest}`)),
      el("p", { class: "muted", style: "margin:0 0 12px" },
        t("update.how"), el("strong", null, t("update.oneClick")), t("update.howAfter")),
      el("div", { class: "md changelog-box muted" }, t("update.logLoading")));
    const updateBtn = el("button", { class: "btn" }, t("update.oneClick"));
    updateBtn.addEventListener("click", () => this.oneClickUpdate(updateBtn));
    const ignoreBtn = el("button", { class: "btn" }, t("update.ignore"));
    ignoreBtn.addEventListener("click", () => {
      localStorage.setItem("update.ignored.hub", this.latest);
      this.renderBadge();
      closeModal();
      toast(t("update.ignored"));
    });
    const githubLink = el("a", {
      class: "btn", href: `https://github.com/${this.repo}/releases`, target: "_blank", rel: "noopener",
    }, "GitHub Releases ↗");
    const closeBtn = el("button", { class: "btn green" }, t("update.close"));
    closeBtn.addEventListener("click", closeModal);
    const modal = el("div", { class: "modal", style: "width:min(560px,100%)" },
      el("header", null, el("h3", null, t("update.modalTitle"))),
      body,
      el("footer", null, githubLink, updateBtn, ignoreBtn, closeBtn));
    modal.addEventListener("click", (event) => event.stopPropagation());
    mask.append(modal);
    document.body.append(mask);
    loadReleaseNotes(body.querySelector(".changelog-box"), this.localVersion, this.latest);
  },

  async waitForHubRestart(target) {
    await new Promise((resolve) => setTimeout(resolve, 2500));
    for (let attempt = 0; attempt < 60; attempt += 1) {
      try {
        const response = await fetch("/api/hub-info", { cache: "no-store" });
        if (response.ok) {
          const info = await response.json();
          const versionChanged = Boolean(target && target !== this.localVersion);
          if (info.version === target && (versionChanged || attempt >= 8)) {
            location.reload();
            return;
          }
        }
      } catch (err) { /* hub 仍在重启或章节服务仍在停止 */ }
      await new Promise((resolve) => setTimeout(resolve, 1000));
    }
    toast(t("update.restarting"));
  },

  async oneClickUpdate(button) {
    const old = button.textContent;
    button.disabled = true;
    button.textContent = t("update.doing");
    try {
      const response = await fetch("/api/update", {
        method: "POST",
        cache: "no-store",
        headers: { "content-type": "application/json", "x-trustllm-update": "1" },
        body: JSON.stringify({ install_id: this.installId() }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data.ok) throw new Error(data.detail || data.message || data.error || `HTTP ${response.status}`);
      if (data.updated) {
        toast(t("update.restarting"));
        this.waitForHubRestart(data.versions && data.versions.hub);
      } else {
        toast(t("update.latest"));
        button.disabled = false;
        button.textContent = old;
      }
    } catch (err) {
      toast(tf("update.failed", { message: err.message }), true);
      button.disabled = false;
      button.textContent = old;
    }
  },

  /* 侧栏只渲染一次；active 状态由 show() 切换 class。链接保留真实 href（可中键/无 JS 时整页打开），
     正常点击走页内路由 */
  renderSidebar() {
    const box = document.getElementById("shell-sidebar");
    if (!box) return;
    box.innerHTML = "";
    this.itemEls = {};
    const inPage = (toolkit) => (event) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
      event.preventDefault();
      this.navigate(toolkit);
    };
    // 章节列表单独放在可滚动容器里，底部的版本角标固定不被挤走
    const list = el("div", { class: "side-list" });
    const home = el("a", { class: "side-item", href: this.urlFor(null), onclick: inPage(null), "data-home": "" },
      t("sidebar.home"));
    this.itemEls.__home = home;
    list.append(home, el("div", { class: "side-label" }, t("sidebar.chapters")));
    // 英文版章节项改为两行：第一行 "Chapter x"，第二行标题（不够再换行）；中文版保持并排
    const stacked = lang() === "en";
    for (const chapter of this.chapters) {
      const locked = !chapter.enabled;
      const item = el("a", {
        class: "side-item" + (stacked ? " stacked" : "") + (locked ? " locked" : ""),
        href: locked ? "javascript:void(0)" : this.urlFor(chapter.toolkit),
        "data-toolkit": chapter.toolkit,
      });
      if (!locked) item.addEventListener("click", inPage(chapter.toolkit));
      this.itemEls[chapter.toolkit] = item;
      const server = chapter.frontend || {};
      const stateText = locked ? t("sidebar.locked") : (server.state === "ready" ? t("sidebar.ready") : t("sidebar.stopped"));
      item.append(
        el("div", { class: "row1" },
          el("span", { class: "num" }, tf("sidebar.chapterNum", { chapter: chapter.chapter })),
          el("span", { class: "title" }, chapterTitle(chapter))),
        // 第二行的工具包名：清单给了 name 就显示 name（产品名，如 unmirage），否则显示 toolkit 标识
        el("div", { class: "row2" },
          el("span", {}, chapter.name || chapter.toolkit),
          el("span", { class: "side-state" }, stateText)),
      );
      list.append(item);
    }
    box.append(list);
    /* 左下角：hub 版本角标（更新检查/入口）。节点从顶栏挪过来而不是重建，保证 initVersionBadge 绑定的事件不丢 */
    const foot = el("div", { class: "side-foot" });
    const badge = document.getElementById("shell-hub-info") || el("span", { class: "hub-info", id: "shell-hub-info" });
    foot.append(badge);
    box.append(foot);
  },

  renderTopbar() {
    /* 右上角中英文切换：中文 | EN 双标签，当前语言带下划线；点击后保存语言并整页刷新 */
    if (!document.getElementById("lang-toggle")) {
      const current = lang();
      const pick = (next) => el("span", {
        class: "lang-opt" + (current === next ? " on" : ""),
        onclick: () => { if (current !== next) setLang(next); },
      }, next === "zh" ? "中文" : "EN");
      const btn = el("button", { class: "lang-toggle", id: "lang-toggle" },
        pick("zh"), el("span", { class: "lang-sep" }, "|"), pick("en"));
      // 反馈按钮：新标签页打开教材站的「交流与反馈」页面（不离开 hub，各章常驻 iframe 不受影响）
      const feedback = el("a", { class: "feedback-btn", id: "feedback-btn", href: feedbackUrl(), target: "_blank", rel: "noopener noreferrer", title: t("topbar.feedback.title") },
        // 对话气泡图标：圆角方框 + 左下角斜切的小尾巴，用 SVG 画保证线条干净
        el("span", { class: "feedback-icon", "aria-hidden": "true", html:
          '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round">' +
          '<path d="M7 4h12q2 0 2 2v9q0 2-2 2h-9l-5 4V6q0-2 2-2z"/></svg>' }),
        el("span", null, t("topbar.feedback")));
      const bar = document.querySelector(".topbar");
      if (bar) bar.append(feedback, btn);
    }
  },
};

/* 完整的模型/环境表单（总览页内嵌、顶栏弹出共用） */
let envValidators = [];

/* hf 仓库 ID → models/ 下是否已有完整快照（/api/models/resolve 只查目录、不下载）。
   有则提示换成本地路径：各章启动与一键运行拿到的就是这份本地副本，不再下载。 */
let snapshotHintTimer = null;
let snapshotHintSeq = 0;
function trackSnapshotHint(repo, update) {
  if (snapshotHintTimer) clearTimeout(snapshotHintTimer);
  snapshotHintTimer = setTimeout(() => {
    snapshotHintTimer = null;
    const value = String(repo || "").trim();
    if (!/^[^\s/]+\/[^\s/]+$/.test(value)) { update(null); return; }
    const seq = ++snapshotHintSeq; // 只采纳最近一次查询的结果
    const apply = (path) => { if (seq === snapshotHintSeq) update(path); };
    HUB.get(`/api/models/resolve?repo=${encodeURIComponent(value)}`)
      .then((status) => apply(status && status.local ? status.path : null))
      .catch(() => apply(null));
  }, 250);
}

function renderEnvForm(container, onChange) {
  container.innerHTML = "";
  envValidators = [];
  let trackSnapshot = () => {};
  const radio = el("div", { class: "radio-group" });
  const labels = { local_path: t("env.source.local"), hf: t("env.source.hf"), api: t("env.source.api") };
  for (const source of CommonStore.SOURCES) {
    const input = el("input", { type: "radio", name: "env-model-source", value: source });
    input.checked = common.model.source === source;
    input.addEventListener("change", () => {
      common.model.source = source;
      CommonStore.save(common);
      renderEnvForm(container, onChange);
    });
    radio.append(el("label", null, input, labels[source]));
  }
  container.append(radio);
  if (common.model.source !== "api") {
    /* 提示：首次没有本地模型 → 选 HuggingFace 仓库，首次运行时下载到各章共享的 models/ 目录；之后在本地路径下拉框直接选。
       目录不写死，取 /api/hub-info 的 models_root（hub.config.json 的 model_dirs[0]）；旧版后端没有该字段时按 root/models 显示。
       hf 且该仓库在 models/ 下已有完整快照时，提示改成本地路径（见 trackSnapshotHint）。 */
    const hint = el("p", { class: "muted env-hint" });
    container.append(hint);
    let modelsDir = null;   // hub-info 返回的 models_root
    let snapshot = null;    // 已有本地快照的路径
    const renderHint = () => {
      if (snapshot) hint.textContent = tf("env.hint.local", { path: snapshot });
      else if (modelsDir) hint.textContent = tf("env.hint.models", { dir: modelsDir });
    };
    Shell.hubInfo().then((info) => {
      modelsDir = (info && (info.models_root || (info.root && `${info.root}/models`))) || "models";
      renderHint();
    }).catch(() => {});
    if (common.model.source === "hf") {
      trackSnapshot = () => trackSnapshotHint(common.model.repo, (path) => { snapshot = path; renderHint(); });
      trackSnapshot();
    }
  }

  const fields = el("div", { class: "row" });
  if (common.model.source === "local_path") {
    const pathInput = el("input", {
      type: "text", id: "env-model-path", value: common.model.path,
      placeholder: t("env.path.example"),
      oninput: (e) => { common.model.path = e.target.value; CommonStore.save(common); if (onChange) onChange(); },
    });
    fields.append(el("label", { class: "field", style: "flex:3" },
      el("span", null, t("env.path.label")),
      pathInput));
    container.append(fields);
    /* 传引用而非 getElementById：总览页内嵌表单与顶栏弹层可能同 ID 并存，后者会被漏掉 */
    attachLocalModelSelect(pathInput);
  } else if (common.model.source === "hf") {
    fields.append(el("label", { class: "field" },
      el("span", null, t("env.repo.label")),
      el("input", {
        type: "text", value: common.model.repo, placeholder: "Qwen/Qwen2.5-7B-Instruct",
        onclick: ({ target }) => {
          if (target.value) return;
          target.value = target.placeholder;
          target.dispatchEvent(new Event("input", { bubbles: true }));
        },
        oninput: (e) => { common.model.repo = e.target.value; CommonStore.save(common); if (onChange) onChange(); trackSnapshot(); },
      })));
    container.append(fields);
  } else {
    fields.append(
      el("label", { class: "field" }, el("span", null, "base_url"),
        el("input", { type: "text", value: common.model.api.base_url, placeholder: "https://api.openai.com/v1",
          oninput: (e) => { common.model.api.base_url = e.target.value; CommonStore.save(common); if (onChange) onChange(); } })),
      el("label", { class: "field" }, el("span", null, t("env.apiKey.label")),
        el("input", { type: "text", value: common.model.api.api_key_env, placeholder: "OPENAI_API_KEY",
          oninput: (e) => { common.model.api.api_key_env = e.target.value; CommonStore.save(common); if (onChange) onChange(); } })),
      el("label", { class: "field" }, el("span", null, t("env.apiModel.label")),
        el("input", { type: "text", value: common.model.api.model, placeholder: "gpt-4o-mini",
          oninput: (e) => { common.model.api.model = e.target.value; CommonStore.save(common); if (onChange) onChange(); } })),
    );
    container.append(fields);
  }

  const row = el("div", { class: "row", style: "margin-top:4px" });
  const device = el("select", { id: "env-device", onchange: () => {
    // 未适配 MPS 的独立章节也读取 hub.common.v1，给它们保留 auto。
    common.preferMps = device.value === "mps";
    common.device = common.preferMps ? "auto" : device.value;
    CommonStore.save(common);
    deviceStatus.textContent = "";
    if (onChange) onChange();
  } });
  const deviceStatus = el("small", { class: "muted", role: "status" });
  const refresh = el("button", { type: "button", class: "btn small", id: "env-refresh", style: "flex:none",
    onclick: () => fillDeviceOptions(device, refresh, deviceStatus, true) }, t("env.device.refresh"));
  fillDeviceOptions(device, refresh, deviceStatus);
  const dtype = el("select", { id: "env-dtype", onchange: (e) => { common.dtype = e.target.value; CommonStore.save(common); if (onChange) onChange(); } });
  for (const opt of ["auto", "bfloat16", "float16", "float32"]) dtype.append(el("option", { value: opt }, opt));
  dtype.value = common.dtype;
  const seed = el("input", { type: "number", id: "env-seed", value: String(common.seed), min: "0", step: "1",
    oninput: (e) => { common.seed = parseInt(e.target.value || "0", 10); CommonStore.save(common); if (onChange) onChange(); } });
  const validateBtn = el("button", { class: "btn green", id: "env-validate" }, t("env.validate"));
  row.append(
    el("div", { class: "field", style: "flex:1.5;min-width:min(280px,100%)" },
      el("label", { class: "field-label", for: "env-device" }, t("env.device")),
      el("div", { style: "display:flex;gap:6px" }, device, refresh), deviceStatus),
    el("div", { class: "row", style: "flex:2;min-width:min(292px,100%)" },
      el("label", { class: "field" }, el("span", null, t("env.dtype")), dtype),
      el("label", { class: "field" }, el("span", null, t("env.seed")), seed)),
    el("div", { style: "flex:none;min-width:auto;margin-left:auto;display:flex;align-items:flex-end;padding-bottom:12px" }, validateBtn),
  );
  container.append(row);
  const resultBox = el("div", { id: "env-validate-result" });
  container.append(resultBox);
  fields.addEventListener("input", () => resultBox.replaceChildren());
  validateBtn.addEventListener("click", () => validateEnvModel(resultBox));
  syncEnvInputs();
}

function syncEnvInputs() {
  const d = document.getElementById("env-device"); if (d) selectValue(d, common.preferMps ? "mps" : common.device);
  const p = document.getElementById("env-dtype"); if (p) p.value = common.dtype;
  const s = document.getElementById("env-seed"); if (s) s.value = String(common.seed);
}

function validateEnvModel(container) {
  // Late responses can only update their own report, even after the input changes.
  const box = el("div");
  container.replaceChildren(box);
  const entry = CommonStore.entry(common);
  if ((entry.source === "local_path" && !entry.path) || (entry.source === "hf" && !entry.repo)) {
    const message = t(entry.source === "local_path" ? "env.path.required" : "env.repo.required");
    box.append(el("p", { role: "alert", style: "color:var(--bad)" }, message));
    return;
  }
  return HUB.post("/api/models/validate", { entry }).then((report) => {
    const list = el("ul", { class: "checks" });
    for (const check of report.checks) {
      list.append(el("li", { class: check.ok ? "" : "bad" },
        `${check.name}${check.detail ? " — " + check.detail : ""}`));
    }
    box.append(
      el("p", { style: "margin:6px 0 2px" }, report.ok ? "✅ " : "⚠️ ", report.summary, " ",
        el("span", { class: report.ok ? "role-ok" : "role-bad" }, report.ok ? t("env.validateOk") : t("env.validateBad"))),
      list);
  }).catch((err) => {
    box.append(el("p", { class: "muted", style: "color:var(--bad)" }, t("env.validateFailed") + err.message));
  });
}

const updateEnglish = () => document.documentElement.lang.startsWith("en");
let checkError = "";

async function updateMetadata(path, params) {
  const response = await fetch("/api/" + path + "?" + new URLSearchParams(params), {
    cache: "no-store", signal: AbortSignal.timeout(20000),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "SITE_ERROR");
  return data;
}

async function fetchLatestVersion() {
  const forced = localStorage.getItem("update.test.remote");
  if (forced) return forced;
  try {
    const data = await updateMetadata("check-update", { i: Shell.installId(), v: Shell.localVersion });
    if (!data["hub"]) throw new Error("MISSING_VERSION");
    return data["hub"];
  } catch (err) {
    const messages = {
      SITE_TIMEOUT: ["连接官网超时，请检查服务器代理", "Website timed out. Check the server proxy."],
      SITE_UNREACHABLE: ["服务器无法连接官网", "The server cannot reach the website."],
      SITE_ERROR: ["官网版本服务暂时不可用", "Version service unavailable."],
      MISSING_VERSION: ["未获取到此组件的版本", "Component version unavailable."],
    };
    checkError = (messages[err.message] || ["无法连接工具包后端", "Cannot reach the toolkit server."])[updateEnglish() ? 1 : 0];
    return null;
  }
}

async function loadReleaseNotes(box, from, to) {
  const en = updateEnglish();
  box.textContent = en ? "Loading…" : "正在加载更新日志…";
  try {
    const data = await updateMetadata("changelog", { from, to, lang: en ? "en" : "zh" });
    box.classList.remove("muted");
    box.innerHTML = mdToHtml(data.changelog);
  } catch {
    box.textContent = en ? "Release notes unavailable. " : "更新日志暂时无法加载。";
    const retry = document.createElement("button");
    retry.type = "button";
    retry.className = "btn";
    retry.textContent = en ? "Retry" : "重新加载";
    retry.onclick = () => loadReleaseNotes(box, from, to);
    box.append(retry);
  }
}

function compareVersions(a, b) {
  const parse = (v) => String(v).replace(/^v/i, "").split(".").map((n) => parseInt(n, 10) || 0);
  const left = parse(a);
  const right = parse(b);
  for (let i = 0; i < Math.max(left.length, right.length); i += 1) {
    const diff = (left[i] || 0) - (right[i] || 0);
    if (diff) return diff;
  }
  return 0;
}
