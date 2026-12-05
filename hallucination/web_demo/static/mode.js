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

/* 右侧说明文字：与越狱攻击工具包保持同一套文案语义（页面已去掉该元素，保留逻辑以便随时恢复） */
function renderModeDescription(status) {
  const node = $mode("mode-description");
  if (!node) return;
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
  scheduleFitChatRow();
}

/* 问答行贴合视口：「模型问答」跨右侧两框（选择方法 / 参数设置），高度 = 这两框之和。
   让这一行刚好填满模式卡下方的可视高度——下面的检测结果框被推到可视区之外，底部只留一点间距。
   高度取决于窗口和上方「环境设置」卡片，CSS 定不了，这里量出来写在参数框的 min-height 上：
     参数框最小高度 = 可视高度 − 网格顶部（按页面顶部算，与滚动无关）− 底部留白 − 选择方法框高度 − 行间距
   样式表里的最小高度（real.css / preset.css，窄屏和 JS 未生效时兜底）在这里不作为下限——
   窗口偏矮时要允许参数框缩到比它更矮，否则这一行会高出可视区、把输入框截掉；
   只保底够放一行标题的高度。窄屏单列布局不适用，清空。
   首屏例外：初始总高度固定（INITIAL_CHAT_ROW_HEIGHT），见下方说明。 */
const CHAT_ROW_BOTTOM_GAP = 14;
const PARAMS_MIN_HEIGHT = 48;
/* 初始高度固定：首屏这一行（问答框 = 选择方法 + 参数设置）按设计稿取固定总高度，不随窗口高度变化；
   预设回放（.hl-shell）与实时模型（.tut-shell）各用一个值；
   之后用户改动过窗口大小、折叠环境卡片或展开方法大类，再恢复为贴合视口的自适应高度 */
const INITIAL_CHAT_ROW_HEIGHT = { ".hl-shell": 460, ".tut-shell": 410 };
let chatRowInitial = true;
const leaveInitialChatRow = () => { chatRowInitial = false; };
/* 嵌入 hub 时章节 iframe 常驻：切到别的章节被隐藏（视口归零）、切回来再显示，会各触发一次 resize，
   但窗口并没有被用户改过。只有视口尺寸真的变了（或从 0 变为可见之外的变化）才算窗口改动；
   隐藏期间的 0 尺寸不记录，恢复成原尺寸的那次 resize 不退出固定高度。 */
let lastViewport = [window.innerWidth, window.innerHeight];
window.addEventListener("resize", () => {
  const width = window.innerWidth;
  const height = window.innerHeight;
  if (width === 0 || height === 0) return;
  /* 首次可见（之前记录的是 0）同样不算窗口改动 */
  const firstVisible = lastViewport[0] === 0 || lastViewport[1] === 0;
  const unchanged = width === lastViewport[0] && height === lastViewport[1];
  lastViewport = [width, height];
  if (unchanged || firstVisible) return;
  leaveInitialChatRow();
});
document.addEventListener("toggle", leaveInitialChatRow, true);
document.addEventListener("click", (event) => { if (event.target.closest?.(".ec-head")) leaveInitialChatRow(); }, true);
const fitChatRow = () => {
  const shells = [
    [".hl-shell", ".hl-box-side", ".hl-box-params"],
    [".tut-shell", ".rd-panel-side", ".rd-panel-params"],
  ];
  for (const [shellSelector, sideSelector, paramsSelector] of shells) {
    const initialHeight = INITIAL_CHAT_ROW_HEIGHT[shellSelector];
    const shell = document.querySelector(shellSelector);
    if (!shell) continue;
    const side = shell.querySelector(sideSelector);
    const params = shell.querySelector(paramsSelector);
    if (!side || !params) continue;
    const singleColumn = getComputedStyle(shell).gridTemplateColumns.split(" ").length < 2;
    if (!shell.getClientRects().length || singleColumn) { params.style.minHeight = ""; continue; }
    const gap = parseFloat(getComputedStyle(shell).rowGap) || 0;
    const shellTop = shell.getBoundingClientRect().top + window.scrollY;
    const available = chatRowInitial
      ? initialHeight + CHAT_ROW_BOTTOM_GAP
      : window.innerHeight - shellTop - CHAT_ROW_BOTTOM_GAP;
    params.style.minHeight = `${Math.max(PARAMS_MIN_HEIGHT, Math.round(available - side.getBoundingClientRect().height - gap))}px`;
  }
};
const scheduleFitChatRow = () => requestAnimationFrame(fitChatRow);
window.addEventListener("resize", scheduleFitChatRow);
window.addEventListener("load", scheduleFitChatRow);
if ("ResizeObserver" in window) {
  // 选择方法框展开/收起、环境卡片折叠都会改变可用高度
  const observer = new ResizeObserver(scheduleFitChatRow);
  for (const node of document.querySelectorAll(".hl-box-side, .rd-panel-side, #env-card")) observer.observe(node);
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

/* 「释放显存」按钮（模式条最右）：环境卡片把「空闲释放」设为大于 0 时显示——调用结束后模型
   保留在 worker 进程里，下一次调用不用重新加载；这里按 status.unload_at 显示倒计时，点击立即释放。
   为 0（默认）时每次调用结束即释放，没有可释放的东西，按钮隐藏（旧服务没有该字段时同样隐藏）。
   倒计时以 5 秒一次的状态轮询为基准（剩余秒数 + performance.now()），浏览器与服务器的时钟差不影响显示。 */
const unloadBtn = $mode("mode-unload");
let unloadTicker = null;     // 倒计时的秒级刷新
let unloadAnchor = null;     // { left, at }：上次轮询时的剩余秒数与当时的 performance.now()
let unloadExpired = false;   // 倒计时归零后只补一次轮询
let unloadPending = false;   // 释放请求进行中

function unloadSecondsLeft() {
  return unloadAnchor
    ? Math.max(0, Math.ceil(unloadAnchor.left - (performance.now() - unloadAnchor.at) / 1000))
    : null;
}
function paintUnloadButton() {
  if (unloadPending) return;
  const left = unloadSecondsLeft();
  unloadBtn.textContent = left === null
    ? t("mode.unload")
    : tf("mode.unload.countdown", { time: `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}` });
}
function stopUnloadTicker() {
  clearInterval(unloadTicker);
  unloadTicker = null;
}
function renderUnloadButton(reachable, status) {
  const enabled = reachable && Number(status.idle_unload_minutes) > 0;
  unloadBtn.hidden = !enabled;
  // 语言切换按钮由 lang.js 渲染（独立启动才有）：有它时由它占住左侧空隙，释放按钮紧挨其右
  const bar = document.querySelector(".mode-tabs");
  bar?.classList.toggle("has-unload", enabled);
  bar?.classList.toggle("has-lang", Boolean(bar?.querySelector(":scope > .lang-toggle")));
  stopUnloadTicker();
  unloadAnchor = null;
  if (!enabled) return;
  const loaded = Boolean(status.loaded);
  // 有实验在跑：按钮禁用，但倒计时照常显示（到期时间是固定的，不会因为这次调用而变）
  const busy = Boolean(status.fitting) || Number(status.active_runs) > 0;
  unloadBtn.disabled = !loaded || busy || unloadPending;
  unloadBtn.title = !loaded ? t("mode.unload.empty") : busy ? t("mode.unload.busy") : t("mode.unload.title");
  if (loaded && status.unload_at) {
    unloadAnchor = { left: (status.unload_at * 1000 - Date.now()) / 1000, at: performance.now() };
    unloadExpired = false;
    unloadTicker = setInterval(() => {
      paintUnloadButton();
      // 归零：服务端的计时器随即释放模型，补一次轮询让按钮状态跟上（不必等下一个 5 秒）
      if (unloadSecondsLeft() === 0 && !unloadExpired) {
        unloadExpired = true;
        checkLiveStatus();
      }
    }, 1000);
  }
  paintUnloadButton();
}
unloadBtn.addEventListener("click", async () => {
  if (unloadBtn.disabled) return;
  unloadPending = true;
  unloadBtn.disabled = true;
  unloadBtn.textContent = t("mode.unload.doing");
  try {
    const response = await apiFetch("api/real/unload", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    toast(t("mode.unload.released"));
  } catch (err) {
    toast(tf("mode.unload.failed", { message: err.message }));
  } finally {
    unloadPending = false;
    checkLiveStatus();
  }
});
/* 页面从后台回到前台：倒计时按被节流前的节奏补上来 */
document.addEventListener("visibilitychange", () => { if (!document.hidden) checkLiveStatus(); });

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
