/* 选择模式框（同越狱攻击工具包）：预设回放 / 实时模型。
   切换在两棵常驻的面板树之间互斥（preset-app 教材第六章 Demo 静态回放 ↔
   .tut-shell 真后端工作台），双方状态各自保留；「实时模型」按钮的小字轮询
   /api/real/status，显示模型服务状态。 */
"use strict";

const $mode = (id) => document.getElementById(id);

const modeState = {
  mode: "demo",   // 默认进入预设回放（同越狱攻击工具包）
  liveReady: false,
  reachable: false, // 实时服务是否可达（可达但模型未驻留也算）
  model: "",      // 模型名（仅末级目录/仓库名，避免长路径撑破按钮）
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
  const stale = status && status.probe_stale
    ? "（当前模型与上次拟合 probe 用的模型不同，ITI 请重新拟合）"
    : "";
  if (modeState.mode === "demo") {
    node.textContent = "浏览教材第六章的预设教学演示（离线，不调用模型）；切换到实时模型后，才会调用真实模型。";
  } else if (status && status.service_mode === "worker") {
    // 轻服务模式：无常驻权重，每次真实调用在独立子进程加载、结束即释放
    node.textContent = `实时连接到${modeState.model}${stale}。`;
  } else if (modeState.liveReady) {
    const idle = status && Number(status.idle_unload_minutes) > 0
      ? `空闲 ${status.idle_unload_minutes} 分钟后自动释放显存`
      : "模型常驻显存";
    node.textContent = `实时连接到${modeState.model}（${idle}）；提交后才会生成新的回答${stale}。`;
  } else if (modeState.reachable) {
    node.textContent = "实时服务已连接；模型未驻留显存，提交实验时会自动加载。";
  } else {
    node.textContent = "实时模型服务当前未启动；可先继续浏览离线记录。";
  }
}

function setMode(next) {
  if (!["demo", "live"].includes(next)) return;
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
  if (!reachable) text = "模型服务离线";
  else if (status.fitting) text = "ITI 拟合中";
  else if (status.loaded || (status.service_mode === "worker" && status.model)) {
    text = shortModelName(status.model) || "模型已就绪";
  } else text = status.model ? "模型待加载" : "未配置模型";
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
    ? (status.fitting ? "ITI 拟合进行中，暂不能释放" : "当前没有驻留的模型显存")
    : "释放已加载的模型显存；下次真实运行会自动重新加载";
}
unloadBtn.addEventListener("click", async () => {
  if (unloadBtn.disabled) return;
  unloadBtn.disabled = true;
  const label = unloadBtn.textContent;
  unloadBtn.textContent = "释放中…";
  try {
    const response = await fetch("api/real/unload", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    unloadBtn.textContent = "已释放";
    setTimeout(() => { unloadBtn.textContent = label; checkLiveStatus(); }, 1200);
  } catch (err) {
    unloadBtn.textContent = label;
    if (modeState.mode === "live") $mode("mode-description").textContent = `释放失败：${err.message}`;
  }
});

async function checkLiveStatus() {
  let reachable = false;
  let status = {};
  try {
    const response = await fetch("api/real/status");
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

$mode("mode-demo").addEventListener("click", () => setMode("demo"));
$mode("mode-live").addEventListener("click", () => setMode("live"));
applyModePanels(); // 默认 demo：显示预设回放面板，隐藏实时工作台
renderModeDescription();
checkLiveStatus();
setInterval(checkLiveStatus, 5000);
