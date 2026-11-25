/* 选择模式框（同越狱攻击工具包）：预设回放 / 实时模型。
   切换在两棵常驻的面板树之间互斥（preset-app 教材第六章 Demo 静态回放 ↔
   .tut-shell 真后端工作台），双方状态各自保留；「实时模型」按钮的小字轮询
   /api/real/status，显示模型服务状态。
   文案走 lang.js 词典（mode.*）；当前语言有没有回放数据以内容包清单
   content/{lang}/index.json 为准（ENGLISH_VERSION.md §4.3）：清单声明缺失时
   「预设回放」页签禁用，页面直接进入实时模型。 */
"use strict";

const $mode = (id) => document.getElementById(id);

const modeState = {
  mode: "demo",   // 默认进入预设回放（同越狱攻击工具包）
  liveReady: false,
  reachable: false, // 实时服务是否可达（可达但模型未驻留也算）
  model: "",      // 模型名（仅末级目录/仓库名，避免长路径撑破按钮）
  demoAvailable: true, // 当前语言是否有回放数据
  lastStatus: null,
};

/* 面板互斥：hidden 开关（[hidden]{display:none!important} 在 preset.css 末尾，
   否则 .tut-shell 的 display:grid 会压过 hidden 属性的 UA 样式）。
   「环境设置」卡片（#env-card）只在实时模型模式下显示——预设回放零模型调用，
   不需要模型配置。 */
function applyModePanels() {
  const presetRoot = $mode("preset-app");
  const liveShell = document.querySelector(".tut-shell");
  const envCard = $mode("env-card");
  if (presetRoot) presetRoot.hidden = modeState.mode !== "demo";
  if (liveShell) liveShell.hidden = modeState.mode !== "live";
  if (envCard) envCard.hidden = modeState.mode !== "live";
}

/* 右侧说明文字：与越狱攻击工具包保持同一套文案语义 */
function renderModeDescription(status) {
  const node = $mode("mode-description");
  const stale = status && status.probe_stale ? t("mode.stale.note") : "";
  if (modeState.mode === "demo") {
    // 预设回放：静态数据，不调用模型；切换到实时模型后才会调用真实模型
    node.textContent = t("mode.desc.demo");
  } else if (status && status.service_mode === "worker") {
    // 轻服务模式：无常驻权重，每次真实调用在独立子进程加载、结束即释放
    node.textContent = tf("mode.desc.live_worker", { model: modeState.model, stale });
  } else if (modeState.liveReady) {
    const idle = status && Number(status.idle_unload_minutes) > 0
      ? tf("mode.desc.idle", { minutes: status.idle_unload_minutes })
      : t("mode.desc.resident");
    node.textContent = tf("mode.desc.live", { model: modeState.model, idle, stale });
  } else if (modeState.reachable) {
    node.textContent = t("mode.desc.reachable");
  } else {
    node.textContent = t("mode.desc.offline");
  }
}

function setMode(next) {
  if (!["demo", "live"].includes(next)) return;
  if (next === "demo" && !modeState.demoAvailable) return;
  modeState.mode = next;
  $mode("mode-demo").classList.toggle("active", next === "demo");
  $mode("mode-live").classList.toggle("active", next === "live");
  $mode("mode-demo").setAttribute("aria-pressed", String(next === "demo"));
  $mode("mode-live").setAttribute("aria-pressed", String(next === "live"));
  applyModePanels();
  renderModeDescription(modeState.lastStatus);
}

/* 「实时模型」按钮小字：轻服务且已配置模型 → 模型名（调用时加载）；常驻服务
   已加载 → 模型名；已配置未加载 → 模型待加载；拟合中 → ITI 拟合中；
   可达但未配置模型 → 未配置模型；服务不可达 → 模型服务离线。 */
function renderLiveBadge(reachable, status) {
  let text;
  if (!reachable) text = t("mode.badge.offline");
  else if (status.fitting) text = t("mode.badge.fitting");
  else if (status.loaded || (status.service_mode === "worker" && status.model)) {
    text = shortModelName(status.model) || t("mode.badge.ready");
  } else text = status.model ? t("mode.badge.pending") : t("mode.badge.unset");
  $mode("live-mode-status").textContent = text;
}

function shortModelName(full) {
  const parts = String(full || "").split("/").filter(Boolean);
  return parts[parts.length - 1] || "";
}

/* 「释放显存」按钮：仅常驻服务且模型驻留时有意义；轻服务模式（service_mode
   === "worker"）没有常驻权重，直接隐藏。 */
const unloadBtn = $mode("mode-unload");
function renderUnloadButton(reachable, status) {
  const resident = Boolean(status && status.service_mode !== "worker");
  unloadBtn.hidden = !reachable || !resident;
  unloadBtn.disabled = Boolean(
    !status.loaded || status.fitting || Number(status.active_runs) > 0
  );
  unloadBtn.title = unloadBtn.disabled
    ? (status.fitting ? t("mode.unload.busy") : t("mode.unload.empty"))
    : t("mode.unload.title");
}
unloadBtn.addEventListener("click", async () => {
  if (unloadBtn.disabled) return;
  unloadBtn.disabled = true;
  const label = unloadBtn.textContent;
  unloadBtn.textContent = t("mode.unload.doing");
  try {
    const response = await apiFetch("api/real/unload", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    unloadBtn.textContent = t("mode.unload.done");
    setTimeout(() => { unloadBtn.textContent = label; checkLiveStatus(); }, 1200);
  } catch (err) {
    unloadBtn.textContent = label;
    if (modeState.mode === "live") $mode("mode-description").textContent = tf("mode.unload.failed", { message: err.message });
  }
});

async function checkLiveStatus() {
  let reachable = false;
  let status = {};
  try {
    const response = await apiFetch("api/real/status");
    if (response.ok) {
      status = await response.json();
      reachable = true;
    }
  } catch { /* 服务未启动时保持离线展示 */ }
  modeState.reachable = reachable;
  modeState.lastStatus = status;
  const lightService = status.service_mode === "worker" && !!status.model;
  modeState.liveReady = Boolean(reachable && (status.loaded || lightService));
  modeState.model = shortModelName(status.model);
  renderLiveBadge(reachable, status);
  renderUnloadButton(reachable, status);
  if (modeState.mode === "live") renderModeDescription(status);
}

/* 内容包清单：当前语言声明缺少回放数据时禁用「预设回放」，已停在回放页则切到实时模型。 */
async function checkDemoAvailability() {
  try {
    const response = await fetch(contentUrl("index.json"), { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const index = await response.json();
    modeState.demoAvailable = !((index.missing || []).includes("demo"));
  } catch (err) {
    modeState.demoAvailable = false;   // 清单都读不到：按没有回放数据处理
  }
  if (!modeState.demoAvailable) {
    const tab = $mode("mode-demo");
    tab.disabled = true;
    tab.title = t("mode.demo.missing");
    if (modeState.mode === "demo") setMode("live");
  }
}

$mode("mode-demo").addEventListener("click", () => setMode("demo"));
$mode("mode-live").addEventListener("click", () => setMode("live"));
applyModePanels(); // 默认 demo：显示预设回放面板，隐藏实时工作台
renderModeDescription();
checkDemoAvailability();
checkLiveStatus();
setInterval(checkLiveStatus, 5000);
