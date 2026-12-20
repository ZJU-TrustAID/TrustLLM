/* 章节工作台（常驻）：主区 = 该章自带前端（iframe）。
 *
 * hub 外壳不跳转（见 shell.js），所以每个章节的 iframe 在首次就绪后一直活着：切换章节只是把
 * 对应的 .embed-slot 显隐，iframe 不销毁，章内的对话、表单、进行中的请求在切走再切回后原样保留。
 * 只有三种情况会重建 iframe：
 *   - 「停止」：停掉该章服务进程并销毁 iframe（回到「尚未启动」占位）；
 *   - 「重置」：服务不动，只销毁并重新加载 iframe，地址带 ?reset=1 供章节前端识别（见 HUB_CHAPTER_LIFECYCLE.md）；
 *   - 整页刷新 / 切换中英文：浏览器行为，所有章节一起回到初始状态。
 *
 * iframe 一旦创建就留在自己的 slot 里，绝不搬动——iframe 换父节点会触发重新加载。
 * 各章 iframe 的 id 都是 chapter-iframe（章节前端用它判断「嵌入 hub」），所以本文档里不能
 * 用 getElementById('chapter-iframe')，一律走 states 注册表。 */
"use strict";

/* ---- 章节配置状态（ENV_CARD.md）----
   「模型与运行环境」卡片内置于各章前端：iframe 初始化时复制顶栏公共参数，
   用户在章节页内修改后写回 hub.env.{toolkit}.v1 并 postMessage 回传。
   hub 只读该 store——服务启动与一键 YAML 的 models/common 从这里取；
   store 未写入（首次进入、iframe 尚未加载）时回退：公共参数 + 清单默认值
   （default 角色复制公共模型，与卡片复制语义一致）。 */
function loadStoredEnv(toolkit) {
  try {
    const value = JSON.parse(localStorage.getItem(`hub.env.${toolkit}.v1`));
    if (value && typeof value === "object") return value;
  } catch (e) { /* 损坏时回退默认 */ }
  return null;
}

/* 旧版 hub 卡片的覆盖语义已移除：enabled === false 的旧存储视为「跟随公共参数」 */
function storedEnvValues(st) {
  if (!st.storedEnv || !st.storedEnv.env || typeof st.storedEnv.env !== "object") return null;
  if (st.storedEnv.env.enabled === false) return null;
  return st.storedEnv.env;
}

/* 本章真正生效的运行环境：store 未写入时与顶栏公共参数一致 */
function effectiveEnv(st) {
  const env = storedEnvValues(st);
  if (env && env.device !== undefined) {
    return { device: env.device || "auto", dtype: env.dtype || "auto", seed: env.seed ?? 0 };
  }
  const preferMps = common.preferMps && ["datamark", "hallullm", "marksec"].includes(st.toolkit);
  return { device: preferMps ? "mps" : common.device, dtype: common.dtype, seed: common.seed };
}

function defaultEntry(spec) {
  const d = spec.default || {};
  return { source: d.source || "local_path", path: d.path || "", repo: d.repo || "", api: { base_url: "", api_key_env: "OPENAI_API_KEY", model: "" } };
}

function entryUsable(entry) {
  if (!entry || !entry.source) return false;
  if (entry.source === "local_path") return !!(entry.path || "").trim();
  if (entry.source === "hf") return !!(entry.repo || "").trim();
  if (entry.source === "api") return !!((entry.api && entry.api.model) || "").trim();
  return false;
}

// 标题行 = 「第 X 章 + 章名」；小字副标题只用于安装/启动进度，就绪后清空隐藏。
const CN_CHAPTER = { 1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八", 9: "九", 10: "十" };

/* 焦点圈定在弹层内（无障碍）：Tab/Shift+Tab 到头时绕回 */
function trapFocus(root, selector, event) {
  const nodes = [...root.querySelectorAll(selector)].filter((node) => !node.hidden && !node.disabled && node.getClientRects().length);
  const first = nodes[0], last = nodes[nodes.length - 1];
  if (!first) return;
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
}

const Workbench = {
  states: new Map(),   // toolkit -> 章节状态（含常驻 iframe）
  active: null,        // 当前显示章节的状态
  dom: {},

  isTraining(st) { return st.toolkit === "unlearning"; },
  isSnapshot(st) { return st.toolkit === "marksec"; },

  /* ---- 每章状态 ---- */
  get(toolkit) {
    let st = this.states.get(toolkit);
    if (st) return st;
    const chapter = (Shell.chapters || []).find((item) => item.toolkit === toolkit);
    if (!chapter) return null;
    st = {
      toolkit, chapter,
      roles: [], paramValues: {},
      storedEnv: loadStoredEnv(toolkit),   // 章节前端回传值；null = 尚未回传
      status: null,                        // 最近一次 /server 状态
      submitting: false, startTimer: null,   // 启动进度
      slot: null, frame: null,             // 固定容器 + 常驻 iframe
      snapshot: null, snapshotRequests: new Map(),
      autostarted: false,
    };
    this.initRoles(st);
    for (const spec of chapter.params || []) {
      if (!(spec.key in st.paramValues)) st.paramValues[spec.key] = spec.default !== undefined ? spec.default : "";
    }
    this.states.set(toolkit, st);
    return st;
  },

  /* 清单定义 + store 持久值合并；store 无有效条目时 default 角色复制公共模型 */
  initRoles(st) {
    for (const spec of st.chapter.models || []) {
      const persisted = st.storedEnv && st.storedEnv.roles && st.storedEnv.roles[spec.role];
      let entry = (persisted && persisted.entry && entryUsable(persisted.entry)) ? persisted.entry : null;
      if (!entry && spec.role === "default") {
        const inherited = CommonStore.entry(common);
        if (st.toolkit !== 'marksec' || (entryUsable(inherited) && spec.accepts.includes(inherited.source))) entry = inherited;
      }
      if (st.toolkit === 'marksec' && entry && !spec.accepts.includes(entry.source)) entry = null;
      st.roles.push({
        role: spec.role, title: spec.title, accepts: spec.accepts, required: spec.required !== false,
        entry: entry || defaultEntry(spec),
      });
    }
  },

  /* 章节 iframe 回传/store 变更后，把持久条目合并进 roles（仅采纳填写完整的条目；
     空值/半填条目保持原有回退值，避免清掉 default 角色复制来的公共模型） */
  applyStoredEnv(st) {
    for (const role of st.roles) {
      const persisted = st.storedEnv && st.storedEnv.roles && st.storedEnv.roles[role.role];
      if (persisted && persisted.entry && entryUsable(persisted.entry)) role.entry = persisted.entry;
    }
  },

  collectRoles(st) {
    const models = {};
    for (const role of st.roles) {
      // 可选角色（如辅助模型）留空时不进 YAML，由章节侧回退默认。
      if (!role.required && !entryUsable(role.entry)) continue;
      models[role.role] = role.entry;
    }
    return models;
  },

  /* ---- 初始化（一次） ---- */
  init() {
    const d = this.dom;
    const $ = (id) => document.getElementById(id);
    d.title = $("chapter-title"); d.sub = $("chapter-sub"); d.chip = $("server-chip");
    d.btnServer = $("btn-server"); d.btnStop = $("btn-server-stop"); d.btnReset = $("btn-reset");
    d.slots = $("embed-slots"); d.params = $("params"); d.panel = $("config-panel"); d.panelTitle = $("panel-title");
    d.btnRun = $("btn-run");
    d.modal = $("yaml-modal"); d.modalBox = d.modal.querySelector(".modal"); d.modalBody = d.modal.querySelector(".body");
    d.yamlText = $("yaml-text"); d.yamlError = $("yaml-error");
    d.btnRunModal = $("btn-run-modal"); d.btnRevalidate = $("btn-yaml-revalidate");
    this.defaultPanelTitle = d.panelTitle.textContent;

    /* 章节专属装饰（原来是 chapter.html 按章节写死的 DOM 改动）在这里一次性建好，applyMode 按当前章节显隐 */
    this.trainingNote = el("p", { class: "muted" }, "当前训练表单的只读快照。请在章内修改参数并启动训练。");
    this.configHash = el("p", { class: "muted" });
    d.modalBody.prepend(this.trainingNote, this.configHash);
    this.drawerMask = el("button", { id: "marksec-drawer-mask", class: "snapshot-mask", type: "button", "aria-label": "关闭高级配置" });
    this.drawerMask.hidden = true;
    this.drawerMask.addEventListener("click", () => this.toggleSnapshotDrawer(false));
    document.body.append(this.drawerMask);
    this.drawerClose = el("button", { id: "marksec-drawer-close", class: "btn small", type: "button" }, "关闭");
    this.drawerClose.addEventListener("click", () => this.toggleSnapshotDrawer(false));
    d.panel.querySelector(".panel-scroll").prepend(this.drawerClose);

    Shell.onShow = (toolkit) => {
      this.active = null;
      this.showSlots();
      if (toolkit) this.activate(toolkit);
    };

    d.btnRun.addEventListener("click", () => { d.panel.classList.add("open"); this.openYamlModal(); });
    $("btn-yaml-close").addEventListener("click", () => { d.modal.style.display = "none"; });
    d.btnRevalidate.addEventListener("click", () => this.revalidateYaml());
    $("btn-yaml-download").addEventListener("click", () => {
      const blob = new Blob([d.yamlText.value], { type: "text/yaml" });
      const st = this.active;
      const link = el("a", { href: URL.createObjectURL(blob), download: tf("chapter.yaml.file", { toolkit: st ? st.toolkit : "chapter" }) });
      link.click();
    });
    d.btnRunModal.addEventListener("click", () => this.executeRun());
    d.btnServer.addEventListener("click", () => { if (this.active) this.startServer(this.active); });
    d.btnStop.addEventListener("click", () => { if (this.active) this.stopServer(this.active); });
    d.btnReset.addEventListener("click", () => { if (this.active) this.reset(this.active); });

    document.addEventListener("keydown", (event) => this.onKeydown(event));
    window.addEventListener("storage", (event) => this.onStorage(event));
    window.addEventListener("message", (event) => this.onMessage(event));

    /* 外壳可能已经切到了某章（本脚本晚于首屏路由加载）：补一次激活 */
    return Shell.init().then(() => { if (Shell.current) this.activate(Shell.current); });
  },

  /* ---- 视图切换 ---- */
  activate(toolkit) {
    if (this.active && this.active.toolkit === toolkit) return;
    const st = this.get(toolkit);
    if (!st) { toast(t("chapter.toast.missing"), true); Shell.navigate(null, { replace: true }); return; }
    this.active = st;
    this.closeOverlays();
    this.applyMode(st);
    this.ensureSlot(st);
    this.showSlots();
    this.dom.title.textContent = `${tf("sidebar.chapterNum", { chapter: st.chapter.chapter })} ${chapterTitle(st.chapter)}`;
    this.setSub(st, "");
    this.renderServer(st);
    this.renderParams(st);
    /* 隐藏期间初始化的组件可能按 0 宽度布局（canvas 等），切回时补发一次 resize */
    if (st.frame && st.frame.contentWindow) {
      try { st.frame.contentWindow.dispatchEvent(new Event("resize")); } catch (err) { /* 跨源或已卸载 */ }
    }
    this.refreshServer(st).then((status) => {
      /* 轻量章节（manifest 声明 autostart: true）首次进入工作台即自动启动交互前端；
         用户手动停掉后不再自动拉起。 */
      const frontend = st.chapter.frontend;
      if (status && status.state === "stopped" && frontend && frontend.autostart && frontend.state && !st.autostarted) {
        st.autostarted = true;
        this.startServer(st);
      }
    });
  },

  ensureSlot(st) {
    if (!st.slot) {
      st.slot = el("div", { class: "embed-wrap embed-slot", "data-toolkit": st.toolkit });
      this.dom.slots.append(st.slot);
    }
    if (!st.slot.childElementCount) st.slot.append(this.placeholder());
  },

  showSlots() {
    for (const st of this.states.values()) if (st.slot) st.slot.hidden = st !== this.active;
  },

  placeholder() {
    return el("div", { class: "embed-placeholder" },
      el("div", { class: "big" }, t("chapter.placeholder.big")),
      el("div", null, t("chapter.placeholder.desc").replace("<br>", " ")));
  },

  closeOverlays() {
    this.dom.modal.style.display = "none";
    this.dom.panel.classList.remove("open");
    this.drawerMask.hidden = true;
  },

  /* ---- 章节专属装饰：训练章（unlearning）隐藏执行配置；快照章（marksec）把配置面板变成抽屉 ---- */
  applyMode(st) {
    const d = this.dom;
    const training = this.isTraining(st), snapshot = this.isSnapshot(st);
    document.body.classList.toggle("chapter-marksec", snapshot);
    for (const node of [d.panel, d.btnRun, d.btnRunModal, d.btnRevalidate]) {
      node.hidden = training;
      node.style.display = training ? "none" : "";
      node.inert = training;
    }
    d.btnRun.hidden = training || snapshot;
    d.yamlText.readOnly = training;
    d.modalBox.setAttribute("role", "dialog");
    d.modalBox.setAttribute("aria-modal", "true");
    if (training) d.modalBox.setAttribute("aria-label", "当前训练配置 YAML");
    else if (snapshot) d.modalBox.setAttribute("aria-label", "实验配置 YAML");
    else d.modalBox.removeAttribute("aria-label");
    this.trainingNote.style.display = training ? "" : "none";
    this.configHash.style.display = snapshot ? "" : "none";
    this.drawerClose.style.display = snapshot ? "" : "none";
    d.panelTitle.textContent = snapshot ? "当前实验快照" : this.defaultPanelTitle;
    d.btnStop.textContent = t("chapter.toolbar.stop");
    if (snapshot) {
      d.panel.setAttribute("role", "dialog");
      d.panel.setAttribute("aria-label", "当前实验快照");
      d.panel.setAttribute("aria-modal", "true");
      d.panel.setAttribute("aria-hidden", "true");
      d.panel.inert = true;
    } else {
      for (const attr of ["role", "aria-label", "aria-modal", "aria-hidden"]) d.panel.removeAttribute(attr);
      d.panel.inert = false;
    }
  },

  toggleSnapshotDrawer(force) {
    const st = this.active;
    if (!st || !this.isSnapshot(st)) return;
    const panel = this.dom.panel;
    const open = force === undefined ? !panel.classList.contains("open") : force;
    panel.classList.toggle("open", open);
    this.drawerMask.hidden = !open;
    panel.setAttribute("aria-hidden", String(!open));
    panel.inert = !open;
    if (open) this.drawerClose.focus();
  },

  /* ---- 工具栏 ---- */
  setSub(st, text) {
    if (st !== this.active) return;
    this.dom.sub.textContent = text;
    this.dom.sub.hidden = !text;
  },

  renderServer(st) {
    if (st !== this.active) return;
    const d = this.dom, status = st.status;
    const state = status ? status.state : "stopped";
    d.chip.innerHTML = stateChip(state === "stopped" ? "stopped_server" : state);
    d.btnServer.disabled = state === "ready" || state === "starting" || state === "installing";
    d.btnStop.disabled = !status || !status.owned;
    d.chip.title = status?.recovered ? t("chapter.server.recovered")
      : state === "ready" && !status.owned ? t("chapter.server.external") : "";
    d.btnStop.title = d.chip.title;
    d.btnReset.disabled = !st.frame;
    this.setSub(st, "");
    if (status?.progress && st.slot) {
      renderInstall(st, status.progress, () => this.startServer(st));
    }
  },

  /* ---- 交互前端服务 ---- */
  async refreshServer(st) {
    this.clearStartTimer(st);
    const request = st.request = Symbol();
    let status;
    try {
      status = await HUB.get(`/api/chapters/${st.toolkit}/server`);
    } catch (err) {
      if (request === st.request) {
        st.startTimer = setTimeout(() => this.refreshServer(st), 4000);
        if (st === this.active) this.setSub(st, lang() === "en" ? "Reconnecting…" : "正在重新连接…");
      }
      return null;
    }
    if (request !== st.request) return null;
    st.status = status;
    if (status.state === "ready") {
      this.clearStartTimer(st);
      Shell.setChapterState(st.toolkit, t("sidebar.ready"));
      // 已有常驻 iframe 就保留（哪怕服务是被别人重启的，章节前端的轮询会自己接上）
      if (!st.frame) this.mountFrame(st);
    } else if (status.state === "starting" || status.state === "installing") {
      const label = status.progress ? installSteps()[status.progress.step-1] : t("chip." + status.state);
      Shell.setChapterState(st.toolkit, label);
      st.startTimer = setTimeout(() => this.refreshServer(st), 2000);
    } else {
      this.clearStartTimer(st);
      Shell.setChapterState(st.toolkit, t(status.progress?.error ? "chip.failed" : "sidebar.stopped"));
      this.destroyFrame(st);
      if (st === this.active && status.progress?.error && this.isEnvError(status.progress.error)) {
        this.showEnvModal(st, this.missingRoles(st), status.progress.error);
      }
    }
    this.renderServer(st);
    return status;
  },

  /* 在该章的固定 slot 里创建 iframe；replaceChildren 会先销毁旧 iframe（重置即靠此） */
  mountFrame(st, { reset = false } = {}) {
    const status = st.status;
    if (!status || status.state !== "ready" || !st.slot) return null;
    const frameUrl = new URL(status.url, location.href);
    if ((st.chapter.frontend?.languages || []).includes(lang())) {
      frameUrl.searchParams.set("lang", lang());
    }
    if (reset) frameUrl.searchParams.set("reset", "1");
    const frame = el("iframe", { id: "chapter-iframe", class: "embed-frame", "data-toolkit": st.toolkit, src: frameUrl.href });
    st.slot.replaceChildren(frame);
    st.frame = frame;
    if (reset) {
      // reset 只应生效一次：加载后从章节前端的地址栏里去掉，避免它自己再 reload 时又被重置
      frame.addEventListener("load", () => {
        try {
          const win = frame.contentWindow;
          const url = new URL(win.location.href);
          if (url.searchParams.get("reset") === "1") {
            url.searchParams.delete("reset");
            win.history.replaceState(win.history.state, "", url.href);
          }
        } catch (err) { /* 跨源：保留参数 */ }
      });
    }
    this.renderServer(st);
    return frame;
  },

  destroyFrame(st) {
    st.frame = null;
    if (st.slot) st.slot.replaceChildren(this.placeholder());
    this.renderServer(st);
  },

  clearStartTimer(st) {
    clearTimeout(st.startTimer);
    st.startTimer = null;
  },

  /* 启动前的环境检查：必填角色没有可用模型（路径 / 仓库 ID 未填）时服务端会以 400 拒绝，
     与其让用户看一句看不懂的「占符缺少对应值」，不如先在页面中间弹窗把原因和去处讲清楚。 */
  missingRoles(st) {
    // The chapter view may have been initialized before the user filled the shared
    // model on the overview page. Re-sync the default role from the common store
    // right before the start check instead of asking the user to fill it again.
    for (const role of st.roles) {
      if (role.role !== "default" || entryUsable(role.entry)) continue;
      const inherited = CommonStore.entry(common);
      if (entryUsable(inherited) && (st.toolkit !== "marksec" || role.accepts.includes(inherited.source))) {
        role.entry = inherited;
      }
    }
    return st.roles.filter((role) => role.required && !entryUsable(role.entry));
  },

  isEnvError(err) {
    return /缺少对应值|不支持 API 模型源|模型配置不完整/.test((err && err.message) || String(err || ""));
  },

  showEnvModal(st, missing, detail) {
    document.querySelectorAll("[data-env-modal]").forEach((node) => node.remove());
    const onKeydown = (event) => { if (event.key === "Escape") closeModal(); };
    const closeModal = () => {
      mask.remove();
      document.removeEventListener("keydown", onKeydown);
    };
    const mask = el("div", { class: "modal-mask", "data-env-modal": "1" });
    mask.addEventListener("click", (event) => { if (event.target === mask) closeModal(); });
    const goBtn = el("button", { class: "btn green" }, t("chapter.envModal.go"));
    goBtn.addEventListener("click", () => {
      closeModal();
      // 公共参数在总览页的「模型与运行环境」卡片里：页内切回总览并滚到该卡片。
      Shell.navigate(null);
      requestAnimationFrame(() => {
        const form = document.getElementById("env-form");
        if (!form) return;
        // 滚到整张卡片而不是表单本身，否则卡片标题「模型与运行环境」会被滚出可视区。
        (form.closest(".card") || form).scrollIntoView({ behavior: "smooth", block: "start" });
        const first = form.querySelector("input,select,textarea");
        if (first) first.focus({ preventScroll: true });
      });
    });
    const cancelBtn = el("button", { class: "btn" }, t("chapter.envModal.cancel"));
    cancelBtn.addEventListener("click", closeModal);
    const body = el("div", { class: "body" },
      el("p", { style: "margin:0 0 10px" }, tf("chapter.envModal.body", { chapter: chapterTitle(st.chapter) })),
      el("ul", { style: "margin:0;padding-left:20px" },
        ...missing.map((role) => el("li", null, role.title || role.role))));
    if (detail) body.append(el("p", { class: "muted", style: "margin:8px 0 0;word-break:break-all" }, detail));
    const modal = el("div", { class: "modal", style: "width:min(520px,100%)" },
      el("header", null, el("h3", null, t("chapter.envModal.title"))),
      body,
      el("footer", null, cancelBtn, goBtn));
    modal.addEventListener("click", (event) => event.stopPropagation());
    mask.append(modal);
    document.body.append(mask);
    document.addEventListener("keydown", onKeydown);
    goBtn.focus();
  },

  async startServer(st) {
    const missing = this.missingRoles(st);
    if (missing.length) {
      this.renderServer(st);
      if (st === this.active) this.showEnvModal(st, missing);
      return;
    }
    if (st.submitting) return;
    st.submitting = true;
    st.request = null;
    try {
      const status = await HUB.post(`/api/chapters/${st.toolkit}/server/start?background=true`, {
        models: this.collectRoles(st),
        common: { ...effectiveEnv(st), lang: lang() },
      });
      await this.refreshServer(st);
      if (status.state === "ready" && st === this.active) toast(t("chapter.toast.ready"));
    } catch (err) {
      this.clearStartTimer(st);
      await this.refreshServer(st);
      if (st !== this.active) return;
      // 服务端仍判定环境不全（如角色填了 API 源）：同样走弹窗，而不是一闪而过的 toast。
      if (this.isEnvError(err)) this.showEnvModal(st, this.missingRoles(st), err.message);
      else toast(t("chapter.toast.startFailed") + err.message, true);
    } finally { st.submitting = false; }
  },

  /* 停止 = 停掉该章服务进程并销毁它的 iframe（章内未保存的状态随之丢失）；其它章节不受影响 */
  async stopServer(st) {
    try {
      await HUB.post(`/api/chapters/${st.toolkit}/server/stop`);
    } catch (err) {
      toast(t("chapter.toast.stopFailed") + err.message, true);
    }
    await this.refreshServer(st);
  },

  /* 重置 = 服务不动，只重新加载该章 iframe（等同于对该章做一次浏览器刷新） */
  reset(st) {
    if (!st.frame) return;
    if (!confirm(t("chapter.reset.confirm"))) return;
    this.closeOverlays();
    st.snapshot = null;
    this.mountFrame(st, { reset: true });
    this.renderParams(st);
    toast(t("chapter.toast.reset"));
  },

  /* ---- 章节参数表单 ---- */
  renderParams(st = this.active) {
    if (!st || st !== this.active) return;
    const box = this.dom.params;
    if (this.isTraining(st)) { box.replaceChildren(); return; }
    if (this.isSnapshot(st)) { this.renderSnapshotSummary(st); return; }
    box.innerHTML = "";
    const paramValues = st.paramValues;
    for (const spec of st.chapter.params || []) {
      const key = spec.key;
      if (!(key in paramValues)) paramValues[key] = spec.default !== undefined ? spec.default : "";
      const wrap = el("label", { class: "field", "data-when-key": (spec.when && Object.keys(spec.when)[0]) || "", "data-when-value": spec.when ? Object.values(spec.when)[0] : "" });
      const type = spec.type || "text";
      let input;
      if (type === "enum") {
        input = el("select", { onchange: (e) => { paramValues[key] = e.target.value; this.syncWhen(st); } });
        // option_labels：清单覆盖层给枚举选项的显示名（提交的值不变）；没有就显示选项值本身
        for (const option of spec.options) {
          input.append(el("option", { value: option }, (spec.option_labels && spec.option_labels[option]) || option));
        }
        input.value = String(paramValues[key]);
        wrap.append(el("span", null, spec.title || key), input);
      } else if (type === "bool") {
        input = el("input", { type: "checkbox", onchange: (e) => { paramValues[key] = e.target.checked; } });
        input.checked = !!paramValues[key];
        wrap.style.display = "flex";
        wrap.style.alignItems = "center";
        wrap.style.gap = "6px";
        wrap.append(input, el("span", { style: "margin:0" }, spec.title || key));
        box.append(wrap);
        continue;
      } else if (type === "int" || type === "float") {
        input = el("input", { type: "number", step: type === "int" ? "1" : "any", value: String(paramValues[key]),
          oninput: (e) => { paramValues[key] = type === "int" ? parseInt(e.target.value || "0", 10) : parseFloat(e.target.value || "0"); } });
        wrap.append(el("span", null, spec.title || key), input);
      } else {
        input = el("textarea", { rows: key === "prompt" || key === "text" || key === "response" ? 3 : 2,
          oninput: (e) => { paramValues[key] = e.target.value; } });
        input.value = String(paramValues[key] == null ? "" : paramValues[key]);
        wrap.append(el("span", null, spec.title || key), input);
      }
      box.append(wrap);
    }
    this.syncWhen(st);
  },

  syncWhen(st) {
    const paramValues = st.paramValues;
    document.querySelectorAll("#params .field[data-when-key]").forEach((node) => {
      const key = node.getAttribute("data-when-key");
      if (!key) return;
      const value = node.getAttribute("data-when-value");
      node.style.display = String(paramValues[key]) === value ? "" : "none";
    });
  },

  renderSnapshotSummary(st) {
    const box = this.dom.params;
    box.replaceChildren();
    const snapshot = st.snapshot;
    if (!snapshot || !snapshot.config) {
      box.append(el("p", { class: "muted" }, (snapshot && snapshot.error) || "正在等待章节配置…"));
      return;
    }
    const config = snapshot.config, params = config.chapter_params, entry = config.models.default;
    box.append(el("p", { class: "snapshot-origin" }, snapshot.mode === "preset" ? "当前选择的真实回放记录" : "当前实时实验表单"));
    box.append(el("p", null, `${params.watermark} · ${params.attack} · seed=${config.common.seed}`));
    box.append(el("p", { class: "snapshot-model" }, entry.path || entry.repo));
    box.append(el("p", { class: "snapshot-prompt" }, params.prompt));
    const details = el("details", null, el("summary", null, "完整配置快照"), el("pre", null, JSON.stringify(config, null, 2)));
    box.append(details, el("p", { class: "muted" }, "参数在章内修改；运行、导出与实验记录使用同一份配置。"));
  },

  /* ---- 组合统一 YAML ---- */
  composeConfig(st) {
    if (this.isSnapshot(st)) {
      if (!st.snapshot || !st.snapshot.config) throw new Error((st.snapshot && st.snapshot.error) || "章节配置尚未就绪。");
      return JSON.parse(JSON.stringify(st.snapshot.config));
    }
    return {
      version: 1,
      chapter: st.chapter.chapter,
      toolkit: st.chapter.toolkit,
      common: { ...effectiveEnv(st), lang: lang() },
      models: this.collectRoles(st),
      chapter_params: JSON.parse(JSON.stringify(st.paramValues)),
    };
  },

  requestChapterSnapshot(st) {
    if (!st || !st.frame) return Promise.reject(new Error("请先启动章节交互页面。"));
    const requestId = (globalThis.crypto?.randomUUID?.() || Date.now().toString(36) + Math.random().toString(36).slice(2));
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { st.snapshotRequests.delete(requestId); reject(new Error("章节配置尚未就绪，请稍后重试。")); }, 4000);
      st.snapshotRequests.set(requestId, { resolve, reject, timer });
      st.frame.contentWindow.postMessage({ type: this.isTraining(st) ? "unlearning-request-snapshot" : "marksec-request-snapshot", requestId }, location.origin);
    });
  },

  async openYamlModal() {
    const st = this.active;
    if (!st) return;
    const d = this.dom;
    const training = this.isTraining(st), snapshot = this.isSnapshot(st);
    if (training) {
      d.yamlText.value = "";
      d.modal.style.display = "none";
    }
    try {
      const payload = training || snapshot ? await this.requestChapterSnapshot(st) : this.composeConfig(st);
      const result = await HUB.post(snapshot ? "/proxy/marksec/v1/experiments/preview" : "/api/yaml", snapshot ? { config: payload } : payload);
      d.yamlText.value = result.yaml;
      d.yamlError.textContent = "";
      if (snapshot) {
        d.yamlText.readOnly = true;
        d.btnRevalidate.hidden = true;
        d.btnRunModal.disabled = !!st.snapshot?.running;
        this.configHash.textContent = "配置快照 " + result.config_hash.slice(0, 16) + " · 参数请在章节内修改";
      }
      d.modal.style.display = "flex";
    } catch (err) { toast(t("chapter.toast.yamlFailed") + err.message, true); }
  },

  async revalidateYaml() {
    const d = this.dom;
    try {
      const result = await HUB.post("/api/yaml", { yaml: d.yamlText.value });
      d.yamlText.value = result.yaml;
      d.yamlError.textContent = "";
      toast(t("chapter.toast.yamlOk"));
    } catch (err) {
      d.yamlError.textContent = t("chapter.yaml.invalid") + err.message;
    }
  },

  async executeRun() {
    const st = this.active;
    if (!st || this.isTraining(st)) return;
    let session;
    try {
      const result = await HUB.post("/api/runs", { yaml: this.dom.yamlText.value });
      session = result.session;
    } catch (err) {
      this.dom.yamlError.textContent = t("chapter.toast.runFailed") + err.message;
      return;
    }
    location.href = `run.html?session=${session}`;
  },

  /* ---- 事件 ---- */
  onKeydown(event) {
    const st = this.active;
    if (!st) return;
    const d = this.dom;
    const yamlOpen = d.modal.style.display === "flex";
    if (this.isTraining(st)) {
      if (!yamlOpen) return;
      if (event.key === "Escape") d.modal.style.display = "none";
      if (event.key === "Tab") trapFocus(d.modalBox, "button,textarea", event);
      return;
    }
    if (this.isSnapshot(st)) {
      const drawerOpen = d.panel.classList.contains("open");
      if (event.key === "Escape") {
        if (yamlOpen) d.modal.style.display = "none";
        else if (drawerOpen) this.toggleSnapshotDrawer(false);
      }
      if (event.key === "Tab" && (yamlOpen || drawerOpen)) trapFocus(yamlOpen ? d.modal : d.panel, "button,textarea,summary,a[href]", event);
    }
  },

  /* 章节前端在另一文档写 hub.env.{toolkit}.v1 时（同源 storage 事件）实时采纳 */
  onStorage(event) {
    const match = /^hub\.env\.(.+)\.v1$/.exec(event.key || "");
    if (!match) return;
    const st = this.states.get(match[1]);
    if (!st) return;
    st.storedEnv = loadStoredEnv(st.toolkit);
    this.applyStoredEnv(st);
  },

  /* 扩展点：章节前端可通过 postMessage 把内部配置回传给 hub（按来源窗口找到对应章节）。
     {type: "trustllm-hub-params", chapter_params: {...}}：章节参数（原有）。
     {type: "trustllm-hub-env", common: {device,dtype,seed}, models: {role: entry}}：
     章节内置「模型与运行环境」卡片的变更回传（ENV_CARD.md；store 已由 iframe
     自己写入，这里只同步内存态，供服务启动与一键 YAML 使用）。 */
  onMessage(event) {
    const data = event.data;
    if (!data || typeof data.type !== "string") return;
    let st = null;
    for (const item of this.states.values()) {
      if (item.frame && event.source === item.frame.contentWindow) { st = item; break; }
    }
    if (!st) return;
    const active = st === this.active;
    if (this.isTraining(st) && event.origin === location.origin && data.type === "unlearning-training-snapshot") {
      const pending = st.snapshotRequests.get(data.requestId);
      if (!pending) return;
      clearTimeout(pending.timer); st.snapshotRequests.delete(data.requestId);
      if (data.error || !data.config || data.config.toolkit !== "unlearning" || data.config.chapter !== "5-1") {
        pending.reject(new Error(data.error || "没有可导出的训练配置。"));
      } else pending.resolve(data.config);
      return;
    }
    if (this.isSnapshot(st) && event.origin === location.origin && data.type === "marksec-experiment-snapshot") {
      st.snapshot = data;
      if (active) this.renderSnapshotSummary(st);
      const pending = st.snapshotRequests.get(data.requestId);
      if (pending) { clearTimeout(pending.timer); st.snapshotRequests.delete(data.requestId); data.error || !data.config ? pending.reject(new Error(data.error || "没有可导出的实验配置。")) : pending.resolve(data.config); }
      return;
    }
    if (data.type === "trustllm-hub-params" && data.chapter_params) {
      if (this.isTraining(st)) return;
      Object.assign(st.paramValues, data.chapter_params);
      // 只有当前显示的章节才会弹出配置面板，后台章节只记录参数
      if (active) {
        this.renderParams(st);
        this.dom.panel.classList.add("open");
        toast(t("chapter.toast.params"));
      }
      return;
    }
    if (data.type === "trustllm-hub-env" && data.common && data.models) {
      const rolesFromMsg = {};
      for (const [role, entry] of Object.entries(data.models)) rolesFromMsg[role] = { entry };
      st.storedEnv = Object.assign({}, st.storedEnv || {}, {
        env: data.common,
        roles: Object.assign((st.storedEnv && st.storedEnv.roles) || {}, rolesFromMsg),
      });
      this.applyStoredEnv(st);
    }
  },
};

Workbench.init().catch((err) => toast(t("chapter.toast.initFailed") + err.message, true));
