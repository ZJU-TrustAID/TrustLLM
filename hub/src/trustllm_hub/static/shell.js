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
    node.textContent = `v${this.localVersion} · 运行 ${this.running}/${this.maxRuns}`
      + (outOfDate ? ` · 新版本 v${this.latest} ↓` : "");
    node.classList.toggle("update", outOfDate);
    node.title = outOfDate ? "点击查看更新内容" : "点击检查更新";
  },

  async checkUpdate() {
    if (!this.repo) return null;
    const latest = await fetchLatestVersion(this.repo);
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
    toast("正在检查更新…");
    const latest = await this.checkUpdate();
    if (latest && this.hasUpdate()) this.showUpdateModal();
    else if (latest) toast("已是最新版本");
    else toast("检查更新失败（无网络或 GitHub 不可达）", true);
  },

  showUpdateModal() {
    document.querySelectorAll("[data-update-modal]").forEach((node) => node.remove());
    const closeModal = () => mask.remove();
    const mask = el("div", { class: "modal-mask", "data-update-modal": "1" });
    mask.addEventListener("click", (event) => { if (event.target === mask) closeModal(); });
    const body = el("div", { class: "body" },
      el("p", { style: "margin:0 0 10px" },
        "当前版本 ", el("strong", null, `v${this.localVersion}`),
        " → 最新版本 ", el("strong", { style: "color:var(--warn)" }, `v${this.latest}`)),
      el("p", { class: "muted", style: "margin:0 0 12px" },
        "更新方式：在仓库目录执行 ", el("code", null, "git pull"),
        "（依赖有变化时按对应 README 重装）。以下为 hub 的更新日志："),
      el("div", { class: "md changelog-box muted" }, "更新日志加载中…"));
    const copyBtn = el("button", { class: "btn" }, "复制更新命令");
    copyBtn.addEventListener("click", () => {
      copyText("git pull")
        .then(() => toast("已复制 git pull 命令，在仓库目录执行即可更新"))
        .catch(() => toast("复制失败，请手动执行：git pull", true));
    });
    const ignoreBtn = el("button", { class: "btn" }, "忽略此版本");
    ignoreBtn.addEventListener("click", () => {
      localStorage.setItem("update.ignored.hub", this.latest);
      this.renderBadge();
      closeModal();
      toast("已忽略该版本，出现更新的版本时会再次提醒");
    });
    const githubLink = el("a", {
      class: "btn", href: `https://github.com/${this.repo}/releases`, target: "_blank", rel: "noopener",
    }, "GitHub Releases ↗");
    const closeBtn = el("button", { class: "btn green" }, "关闭");
    closeBtn.addEventListener("click", closeModal);
    const modal = el("div", { class: "modal", style: "width:min(560px,100%)" },
      el("header", null, el("h3", null, "TrustLLM Toolkit Hub · 更新")),
      body,
      el("footer", null, githubLink, copyBtn, ignoreBtn, closeBtn));
    modal.addEventListener("click", (event) => event.stopPropagation());
    mask.append(modal);
    document.body.append(mask);
    fetchRemoteText(this.repo, "hub/CHANGELOG.md").then((text) => {
      const box = body.querySelector(".changelog-box");
      box.classList.remove("muted");
      box.innerHTML = mdToHtml(text);
    }).catch(() => {
      const box = body.querySelector(".changelog-box");
      box.textContent = "更新日志加载失败（无网络或 GitHub 不可达）。";
    });
  },

  renderSidebar(activeToolkit) {
    const box = document.getElementById("shell-sidebar");
    if (!box) return;
    box.innerHTML = "";
    box.append(
      el("div", { class: "side-label" }, "Toolkits"),
      el("a", { class: "side-item" + (activeToolkit === null ? " active" : ""), href: "index.html" },
        el("div", { class: "row1" }, el("span", { class: "num" }, "HOME"), el("span", { class: "title" }, "总览")),
        el("div", { class: "row2" }, "overview"),
      ),
      el("div", { class: "side-label" }, "章节目录"),
    );
    for (const chapter of this.chapters) {
      const locked = !chapter.enabled;
      const item = el("a", {
        class: "side-item" + (chapter.toolkit === activeToolkit ? " active" : "") + (locked ? " locked" : ""),
        href: locked ? "javascript:void(0)" : `chapter.html?toolkit=${chapter.toolkit}`,
      });
      const server = chapter.frontend || {};
      const stateText = locked ? "建设中" : (server.state === "ready" ? "服务就绪" : "未启动");
      item.append(
        el("div", { class: "row1" },
          el("span", { class: "num" }, `第${chapter.chapter}章`),
          el("span", { class: "title" }, chapter.title)),
        el("div", { class: "row2" }, `${chapter.toolkit} · ${stateText}`),
      );
      box.append(item);
    }
    const foot = el("div", { class: "side-foot" });
    foot.append(el("a", { class: "muted", href: "run.html" }, "▶ 运行历史与结果"));
    box.append(foot);
  },

  renderTopbar(activeToolkit) {
    const summary = document.getElementById("shell-env-summary");
    if (summary) {
      const entry = CommonStore.entry(common);
      const labels = { local_path: "本地", hf: "HF", api: "API" };
      const modelText = entry.source === "local_path" ? (entry.path || "未设置路径").split("/").pop()
        : entry.source === "hf" ? entry.repo : (entry.api ? entry.api.model : "");
      summary.textContent = `模型: ${labels[entry.source]} · ${modelText} · ${common.device} · seed=${common.seed}`;
      summary.addEventListener("click", () => this.toggleEnvPanel());
    }
  },

  toggleEnvPanel() {
    const existing = document.getElementById("env-pop-wrap");
    if (existing) { existing.remove(); return; }
    const wrap = el("div", { id: "env-pop-wrap" });
    const mask = el("div", { class: "env-mask" });
    mask.addEventListener("click", () => wrap.remove());
    const pop = el("div", { class: "env-pop" });
    pop.append(el("div", { class: "eyebrow" }, "Model & Environment"),
      el("h2", { style: "margin:0 0 12px;font-family:var(--serif)" }, "模型与运行环境"),
      el("p", { class: "muted", style: "margin:0 0 14px" },
        "公共参数，各章节共享。本地模型填任意绝对路径即可，无需固定目录。"));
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
  const labels = { local_path: "本地路径", hf: "HuggingFace 仓库", api: "OpenAI 兼容 API" };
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
    fields.append(el("label", { class: "field", style: "flex:3" },
      el("span", null, "本地模型目录（绝对路径，如 /data2/models/Qwen2.5-7B-Instruct）"),
      el("input", {
        type: "text", id: "env-model-path", value: common.model.path,
        placeholder: "/data2/models/Qwen2.5-7B-Instruct",
        oninput: (e) => { common.model.path = e.target.value; CommonStore.save(common); if (onChange) onChange(); },
      })));
    container.append(fields);
    attachLocalModelDropdown(container, onChange);
  } else if (common.model.source === "hf") {
    fields.append(el("label", { class: "field" },
      el("span", null, "HuggingFace 仓库 ID"),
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
      el("label", { class: "field" }, el("span", null, "API Key 环境变量名"),
        el("input", { type: "text", value: common.model.api.api_key_env, placeholder: "OPENAI_API_KEY",
          oninput: (e) => { common.model.api.api_key_env = e.target.value; CommonStore.save(common); if (onChange) onChange(); } })),
      el("label", { class: "field" }, el("span", null, "模型名"),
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
  const validateBtn = el("button", { class: "btn green", id: "env-validate" }, "校验模型");
  row.append(
    el("label", { class: "field" }, el("span", null, "设备"), device),
    el("label", { class: "field" }, el("span", null, "精度 dtype"), dtype),
    el("label", { class: "field" }, el("span", null, "随机种子 seed"), seed),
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

/* models/ 目录扫描下拉（写回顶栏公共模型） */
async function attachLocalModelDropdown(container, onChange) {
  const input = document.getElementById("env-model-path");
  if (!input) return;
  await attachLocalModelSelect(container, input, () => {
    common.model.path = input.value;
    CommonStore.save(common);
    if (onChange) onChange();
  });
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
        el("span", { class: report.ok ? "role-ok" : "role-bad" }, report.ok ? "校验通过" : "存在未通过项")),
      list);
  }).catch((err) => {
    box.append(el("p", { class: "muted", style: "color:var(--bad)" }, "校验失败：" + err.message));
  });
}

/* ---- 更新检查工具 ----
 * 远端唯一事实源是仓库根 versions.json（main 分支），jsdelivr 作镜像兜底；
 * fork/内网镜像可通过 hub.config.local.json 的 update_check_repo 覆盖。
 * 测试钩子：localStorage["update.test.remote"] 可模拟「远端最新版本」离线验证提醒 UI。
 */
const UPDATE_TIMEOUT_MS = 5000;

function updateSources(repo) {
  return [
    `https://raw.githubusercontent.com/${repo}/main/versions.json`,
    `https://cdn.jsdelivr.net/gh/${repo}@main/versions.json`,
  ];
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

async function fetchLatestVersion(repo) {
  const forced = localStorage.getItem("update.test.remote");
  if (forced) return forced;
  for (const url of updateSources(repo)) {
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

async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const box = el("textarea", { style: "position:fixed;left:-999px;opacity:0" }, text);
  document.body.append(box);
  box.select();
  const ok = document.execCommand("copy");
  box.remove();
  if (!ok) throw new Error("copy failed");
}
