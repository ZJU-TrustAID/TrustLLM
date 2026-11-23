/* shell.js — 全页共用骨架：左侧章节目录 + 顶栏（模型/环境摘要与弹出面板） */
"use strict";

const Shell = {
  chapters: [],

  async init(activeToolkit) {
    try {
      this.chapters = await HUB.get("/api/chapters");
    } catch (err) {
      this.chapters = [];
    }
    this.renderSidebar(activeToolkit);
    this.renderTopbar(activeToolkit);
    HUB.get("/api/hub-info").then((info) => {
      this.initVersionBadge(info);
    }).catch(() => {});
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
    this.updateBase = String(info.update_check_base || "");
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
    const latest = await fetchLatestVersion(this.repo, this.updateBase, this.localVersion);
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
    else toast(t("update.checkFailed"), true);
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
    fetchRemoteText(this.repo, "hub/CHANGELOG.md").then((text) => {
      const box = body.querySelector(".changelog-box");
      box.classList.remove("muted");
      box.innerHTML = mdToHtml(text);
    }).catch(() => {
      const box = body.querySelector(".changelog-box");
      box.textContent = t("update.logFailed");
    });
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

  renderSidebar(activeToolkit) {
    const box = document.getElementById("shell-sidebar");
    if (!box) return;
    box.innerHTML = "";
    box.append(
      el("a", { class: "side-item" + (activeToolkit === null ? " active" : ""), href: "index.html" },
        el("div", { class: "row1" }, el("span", { class: "num" }, t("sidebar.home.num")), el("span", { class: "title" }, t("sidebar.home"))),
        lang() === "en" ? el("div", { class: "row2" }, "overview") : "",
      ),
      el("div", { class: "side-label" }, t("sidebar.chapters")),
    );
    for (const chapter of this.chapters) {
      const locked = !chapter.enabled;
      const item = el("a", {
        class: "side-item" + (chapter.toolkit === activeToolkit ? " active" : "") + (locked ? " locked" : ""),
        href: locked ? "javascript:void(0)" : `chapter.html?toolkit=${chapter.toolkit}`,
      });
      const server = chapter.frontend || {};
      const stateText = locked ? t("sidebar.locked") : (server.state === "ready" ? t("sidebar.ready") : t("sidebar.stopped"));
      item.append(
        el("div", { class: "row1" },
          el("span", { class: "num" }, tf("sidebar.chapterNum", { chapter: chapter.chapter })),
          el("span", { class: "title" }, chapterTitle(chapter))),
        el("div", { class: "row2" }, `${chapter.toolkit} · ${stateText}`),
      );
      box.append(item);
    }
    const foot = el("div", { class: "side-foot" });
    foot.append(el("a", { class: "muted", href: "run.html" }, t("sidebar.history")));
    box.append(foot);
  },

  renderTopbar(activeToolkit) {
    const summary = document.getElementById("shell-env-summary");
    if (summary) {
      const entry = CommonStore.entry(common);
      const labels = { local_path: t("summary.local"), hf: "HF", api: "API" };
      const modelText = entry.source === "local_path" ? (entry.path || t("summary.unset")).split("/").pop()
        : entry.source === "hf" ? entry.repo : (entry.api ? entry.api.model : "");
      summary.textContent = `${t("summary.prefix")}: ${labels[entry.source]} · ${modelText} · ${common.device} · seed=${common.seed}`;
      summary.addEventListener("click", () => this.toggleEnvPanel());
    }
    /* 右上角中英文切换：中文 | EN 双标签，当前语言带下划线；点击后保存语言并整页刷新 */
    if (!document.getElementById("lang-toggle")) {
      const current = lang();
      const pick = (next) => el("span", {
        class: "lang-opt" + (current === next ? " on" : ""),
        onclick: () => { if (current !== next) setLang(next); },
      }, next === "zh" ? "中文" : "EN");
      const btn = el("button", { class: "lang-toggle", id: "lang-toggle" },
        pick("zh"), el("span", { class: "lang-sep" }, "|"), pick("en"));
      const info = document.getElementById("shell-hub-info");
      if (info && info.parentNode) info.parentNode.insertBefore(btn, info.nextSibling);
    }
  },

  toggleEnvPanel() {
    const existing = document.getElementById("env-pop-wrap");
    if (existing) { existing.remove(); return; }
    const wrap = el("div", { id: "env-pop-wrap" });
    const mask = el("div", { class: "env-mask" });
    mask.addEventListener("click", () => wrap.remove());
    const pop = el("div", { class: "env-pop" });
    pop.append(el("div", { class: "eyebrow" }, t("envpop.eyebrow")),
      el("h2", { style: "margin:0 0 12px;font-family:var(--serif)" }, t("envpop.title")),
      el("p", { class: "muted", style: "margin:0 0 14px" }, t("envpop.desc")));
    const formBox = el("div");
    pop.append(formBox);
    renderEnvForm(formBox, () => { /* 保存后刷新摘要 */ this.renderTopbar(null); });
    wrap.append(mask, pop);
    document.body.append(wrap);
  },
};

/* 完整的模型/环境表单（总览页内嵌、顶栏弹出共用） */
let envValidators = [];
function renderEnvForm(container, onChange) {
  container.innerHTML = "";
  envValidators = [];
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

  const fields = el("div", { class: "row" });
  if (common.model.source === "local_path") {
    const pathInput = el("input", {
      type: "text", id: "env-model-path", value: common.model.path,
      placeholder: "/data2/models/Qwen2.5-7B-Instruct",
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
        oninput: (e) => { common.model.repo = e.target.value; CommonStore.save(common); if (onChange) onChange(); },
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
  const device = el("select", { id: "env-device", onchange: (e) => { common.device = e.target.value; CommonStore.save(common); if (onChange) onChange(); } });
  fillDeviceOptions(device).then(() => syncEnvInputs());
  const dtype = el("select", { id: "env-dtype", onchange: (e) => { common.dtype = e.target.value; CommonStore.save(common); if (onChange) onChange(); } });
  for (const opt of ["auto", "bfloat16", "float16", "float32"]) dtype.append(el("option", { value: opt }, opt));
  dtype.value = common.dtype;
  const seed = el("input", { type: "number", id: "env-seed", value: String(common.seed), min: "0", step: "1",
    oninput: (e) => { common.seed = parseInt(e.target.value || "0", 10); CommonStore.save(common); if (onChange) onChange(); } });
  const validateBtn = el("button", { class: "btn green", id: "env-validate" }, t("env.validate"));
  row.append(
    el("label", { class: "field" }, el("span", null, t("env.device")), device),
    el("label", { class: "field" }, el("span", null, t("env.dtype")), dtype),
    el("label", { class: "field" }, el("span", null, t("env.seed")), seed),
    el("div", { style: "flex:0;display:flex;align-items:flex-end;padding-bottom:12px" }, validateBtn),
  );
  container.append(row);
  const resultBox = el("div", { id: "env-validate-result" });
  container.append(resultBox);
  validateBtn.addEventListener("click", () => validateEnvModel(resultBox));
  syncEnvInputs();
}

function syncEnvInputs() {
  const d = document.getElementById("env-device"); if (d) selectValue(d, common.device);
  const p = document.getElementById("env-dtype"); if (p) p.value = common.dtype;
  const s = document.getElementById("env-seed"); if (s) s.value = String(common.seed);
}

function validateEnvModel(box) {
  box.innerHTML = "";
  const entry = CommonStore.entry(common);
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

/* ---- 更新检查工具 ----
 * 远端唯一事实源是仓库根 versions.json（main 分支）：官网版本代理优先（官网服务器代拉并按组件
 * 与本地版本统计拉取次数，base 来自 /api/hub-info 的 update_check_base），不可达时回退
 * raw.githubusercontent / jsdelivr 直连；CHANGELOG 与 Releases 链接始终直连 GitHub。
 * fork/内网镜像可通过 hub.config.local.json 的 update_check_repo / update_check_base 覆盖。
 * 测试钩子：localStorage["update.test.remote"] 可模拟「远端最新版本」离线验证提醒 UI。
 */
const UPDATE_TIMEOUT_MS = 5000;

function updateSources(repo, base, localVersion) {
  const sources = [];
  if (base) {
    sources.push(`${base}/api/toolkit/versions/?c=hub&i=${encodeURIComponent(Shell.installId())}` + (localVersion ? `&v=${encodeURIComponent(localVersion)}` : ""));
  }
  sources.push(
    `https://raw.githubusercontent.com/${repo}/main/versions.json`,
    `https://cdn.jsdelivr.net/gh/${repo}@main/versions.json`,
  );
  return sources;
}

async function fetchWithTimeout(url, timeoutMs) {
  const response = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(timeoutMs) });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response;
}

async function fetchRemoteText(repo, path, timeoutMs) {
  const urls = [
    `https://raw.githubusercontent.com/${repo}/main/${path}`,
    `https://cdn.jsdelivr.net/gh/${repo}@main/${path}`,
  ];
  for (const url of urls) {
    try {
      return await (await fetchWithTimeout(url, timeoutMs || UPDATE_TIMEOUT_MS)).text();
    } catch (err) { /* 尝试下一个镜像 */ }
  }
  throw new Error("unreachable");
}

async function fetchLatestVersion(repo, base, localVersion) {
  const forced = localStorage.getItem("update.test.remote");
  if (forced) return forced;
  for (const url of updateSources(repo, base, localVersion)) {
    try {
      const data = await (await fetchWithTimeout(url, UPDATE_TIMEOUT_MS)).json();
      if (data && typeof data.hub === "string" && data.hub) return data.hub;
    } catch (err) { /* 尝试下一个镜像 */ }
  }
  return null;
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
