/* i18n.js — hub 界面中英文切换（仅 hub 自身 UI；各章前端不受影响）。
 * 语言存 localStorage["hub.lang.v1"]，切换后整页刷新（所有页面均按当前语言渲染）。
 * 章节标题/简介是各章 chapter.yaml 的内容数据，这里提供 hub 侧英文映射表；
 * 章节参数（params）等深层数据暂维持原文。技术术语（dtype / seed / base_url、
 * toolkit 标识、session id、GPU 名）两种语言下保持原样。 */
"use strict";

const LANG_KEY = "hub.lang.v1";

function lang() {
  const value = localStorage.getItem(LANG_KEY);
  return value === "en" ? "en" : "zh";
}

function setLang(next) {
  localStorage.setItem(LANG_KEY, next === "en" ? "en" : "zh");
  location.reload();
}

function t(key) {
  // 用 in 判断键是否存在：空字符串（如中文态隐藏副标题）是合法译值，不能回退
  const dict = I18N[lang()];
  if (dict && key in dict) return dict[key];
  if (I18N.zh && key in I18N.zh) return I18N.zh[key];
  return key;
}

/* 带占位符的模板：t + 填充 */
function tf(key, params) {
  let text = t(key);
  for (const [name, value] of Object.entries(params || {})) {
    text = text.split(`{${name}}`).join(String(value));
  }
  return text;
}

/* ---- 英文文案词典（zh 键缺失时回退中文词典；中文界面直接用 zh 词典） ---- */
const I18N = {
  zh: {
    "brand.name": "可信大模型交互式教学平台",
    "page.title.index": "总览 · 可信大模型交互式教学平台",
    "page.title.chapter": "章节工作台 · 可信大模型交互式教学平台",
    "page.title.run": "运行详情 · 可信大模型交互式教学平台",

    "topbar.envSummary.title": "点击编辑模型与运行环境",

    "overview.env.eyebrow": "第 1 步 · 模型与运行环境",
    "overview.env.title": "模型与运行环境",
    "overview.env.subtitle": "（公共参数，各章节共享）",
    "overview.chapters.eyebrow": "第 2 步 · 选择工具包",
    "overview.chapters.title": "选择章节工具包",
    "overview.chapters.desc": "也可直接点左侧目录进入。进入后右侧主区就是该章自带的前端，方法都在它里面选。",
    "overview.history.eyebrow": "历史记录",
    "overview.history.title": "运行历史",
    "overview.loading": "加载中…",
    "overview.chapters.error": "章节加载失败：",
    "overview.chapters.empty": "未发现任何章节工具包（检查各章目录下的 chapter.yaml）。",
    "overview.chapter.enter": "进入 →",
    "overview.chapter.building": "建设中",
    "overview.history.error": "历史加载失败：",
    "overview.history.empty": "暂无运行记录。进入章节工作台生成 YAML 并执行后，这里会显示历史。",
    "overview.history.view": "查看运行",
    "overview.history.item": "第{chapter}章 · {toolkit}",

    "sidebar.toolkits": "工具包",
    "sidebar.home.num": "首页",
    "sidebar.home": "总览",
    "sidebar.chapters": "章节目录",
    "sidebar.locked": "建设中",
    "sidebar.ready": "服务就绪",
    "sidebar.stopped": "未启动",
    "sidebar.chapterNum": "第{chapter}章",
    "sidebar.history": "▶ 运行历史与结果",

    "badge.runs": "v{version}",
    "badge.update": " · 新版本 v{latest} ↓",
    "badge.title.update": "点击查看更新内容",
    "badge.title.check": "点击检查更新",
    "update.checking": "正在检查更新…",
    "update.latest": "已是最新版本",
    "update.checkFailed": "检查更新失败（无网络或 GitHub 不可达）",
    "update.modalTitle": "可信大模型交互式教学平台 · 更新",
    "update.current": "当前版本",
    "update.latestVersion": "最新版本",
    "update.how": "更新方式：点击 ",
    "update.howAfter": "（工具包会在本机执行 git 拉取并自动重启；依赖有变化时按 README 重装）。以下为 hub 的更新日志：",
    "update.logLoading": "更新日志加载中…",
    "update.logFailed": "更新日志加载失败（无网络或 GitHub 不可达）。",
    "update.oneClick": "一键更新",
    "update.doing": "正在更新…",
    "update.restarting": "更新完成，正在重启 Hub…",
    "update.failed": "更新失败：{message}",
    "update.ignore": "忽略此版本",
    "update.ignored": "已忽略该版本，出现更新的版本时会再次提醒",
    "update.close": "关闭",

    "envpop.eyebrow": "公共参数",
    "envpop.title": "模型与运行环境",
    "envpop.desc": "公共参数，各章节共享。本地模型填任意绝对路径即可，无需固定目录。",
    "env.source.local": "本地路径",
    "env.source.hf": "HuggingFace 仓库",
    "env.source.api": "OpenAI 兼容 API",
    "env.path.label": "本地模型目录（绝对路径，如 /data2/models/Qwen2.5-7B-Instruct）",
    "env.repo.label": "HuggingFace 仓库 ID",
    "env.apiKey.label": "API Key 环境变量名",
    "env.apiModel.label": "模型名",
    "env.device": "设备",
    "env.dtype": "精度 dtype",
    "env.seed": "随机种子 seed",
    "env.validate": "校验模型",
    "env.validateOk": "校验通过",
    "env.validateBad": "存在未通过项",
    "env.validateFailed": "校验失败：",
    "env.device.auto": "auto（自动·选空闲显存最大的卡）",
    "summary.prefix": "模型",
    "summary.unset": "未设置路径",
    "summary.local": "本地",

    "chip.running": "运行中",
    "chip.succeeded": "已完成",
    "chip.failed": "失败",
    "chip.timeout": "超时",
    "chip.stopped": "已停止",
    "chip.ready": "就绪",
    "chip.starting": "启动中",
    "chip.installing": "安装环境中",
    "chip.stopped_server": "未启动",
    "chip.unknown": "未知",

    "chapter.toolbar.start": "启动交互服务",
    "chapter.toolbar.stop": "停止",
    "chapter.toolbar.panel": "执行配置 ▤",
    "chapter.toolbar.yaml": "生成 YAML",
    "chapter.placeholder.big": "交互前端尚未启动",
    "chapter.placeholder.desc": "点击上方「启动交互服务」，该章自带前端会显示在这里，方法都在其中选择。<br>首次启动可能需要加载模型权重。",
    "chapter.params.title": "章节参数",
    "chapter.btn.run": "执行 ▶（先生成 YAML）",
    "chapter.toast.missing": "未找到该章节",
    "chapter.toast.initFailed": "页面初始化失败：",
    "chapter.sub.installing": "正在安装该章 conda 环境（首次约需数十分钟，请勿关闭页面）",
    "chapter.sub.starting": "启动中",
    "chapter.toast.ready": "交互服务已就绪",
    "chapter.toast.startFailed": "启动失败：",
    "chapter.toast.params": "已接收章节前端回传的参数",
    "chapter.toast.yamlFailed": "生成 YAML 失败：",
    "chapter.toast.yamlOk": "YAML 校验通过",
    "chapter.yaml.invalid": "校验失败：",
    "chapter.toast.runFailed": "执行失败：",
    "chapter.yaml.title": "统一运行 YAML",
    "chapter.yaml.download": "下载",
    "chapter.yaml.close": "关闭",
    "chapter.yaml.revalidate": "校验",
    "chapter.yaml.run": "执行 ▶",
    "chapter.yaml.file": "hub-{toolkit}.yaml",

    "run.eyebrow": "运行",
    "run.btn.back": "← 返回",
    "run.btn.yamlView": "查看 YAML",
    "run.btn.stop": "停止 ■",
    "run.log.waiting": "等待日志…",
    "run.result.eyebrow": "结果",
    "run.result.title": "执行结果",
    "run.yaml.title": "本次运行的统一 YAML",
    "run.yaml.close": "关闭",
    "run.toast.loadFailed": "会话加载失败：",
    "run.title": "运行 {session} · 第{chapter}章 {title}",
    "run.sessionLine": "{session} · 第{chapter}章 {title}",
    "run.toast.done": "执行完成",
    "run.toast.failed": "执行失败，请查看日志",
    "run.log.streaming": "日志实时拉取中…",
    "run.log.ended": "日志已结束",
    "run.result.noFile": "适配器执行成功，但未提供 result.json。",
    "run.download": "下载 ",
    "run.toast.stopSent": "已发送停止信号",
  },

  en: {
    "brand.name": "Trustworthy LLM Interactive Learning Platform",
    "page.title.index": "Overview · Trustworthy LLM Interactive Learning Platform",
    "page.title.chapter": "Chapter Workbench · Trustworthy LLM Interactive Learning Platform",
    "page.title.run": "Run Details · Trustworthy LLM Interactive Learning Platform",

    "topbar.envSummary.title": "Click to edit model & environment",

    "overview.env.eyebrow": "Step 1 · Model & Environment",
    "overview.env.title": "Model & Environment",
    "overview.env.subtitle": "(shared parameters across chapters)",
    "overview.chapters.eyebrow": "Step 2 · Choose a toolkit",
    "overview.chapters.title": "Choose a Chapter Toolkit",
    "overview.chapters.desc": "You can also enter from the sidebar. The main area is each chapter's own frontend — methods are chosen inside it.",
    "overview.history.eyebrow": "History",
    "overview.history.title": "Run History",
    "overview.loading": "Loading…",
    "overview.chapters.error": "Failed to load chapters: ",
    "overview.chapters.empty": "No chapter toolkits found (check chapter.yaml in each chapter directory).",
    "overview.chapter.enter": "Open →",
    "overview.chapter.building": "In progress",
    "overview.history.error": "Failed to load history: ",
    "overview.history.empty": "No runs yet. Generate a YAML in a chapter workbench and execute it; history will show up here.",
    "overview.history.view": "View run",
    "overview.history.item": "Chapter {chapter} · {toolkit}",

    "sidebar.toolkits": "Toolkits",
    "sidebar.home.num": "HOME",
    "sidebar.home": "Overview",
    "sidebar.chapters": "Chapters",
    "sidebar.locked": "In progress",
    "sidebar.ready": "Ready",
    "sidebar.stopped": "Not running",
    "sidebar.chapterNum": "Chapter {chapter}",
    "sidebar.history": "▶ Runs & Results",

    "badge.runs": "v{version}",
    "badge.update": " · new v{latest} ↓",
    "badge.title.update": "Click to view what's new",
    "badge.title.check": "Click to check for updates",
    "update.checking": "Checking for updates…",
    "update.latest": "Already up to date",
    "update.checkFailed": "Update check failed (offline or GitHub unreachable)",
    "update.modalTitle": "Trustworthy LLM Interactive Learning Platform · Updates",
    "update.current": "Current version",
    "update.latestVersion": "Latest version",
    "update.how": "Update in place: ",
    "update.howAfter": " (runs a source update locally and restarts the hub; reinstall dependencies per the README if they changed). Hub changelog:",
    "update.logLoading": "Loading changelog…",
    "update.logFailed": "Failed to load changelog (offline or GitHub unreachable).",
    "update.oneClick": "Update now",
    "update.doing": "Updating…",
    "update.restarting": "Update complete; restarting the hub…",
    "update.failed": "Update failed: {message}",
    "update.ignore": "Ignore this version",
    "update.ignored": "Version ignored; you will be notified again when a newer version is released",
    "update.close": "Close",

    "envpop.eyebrow": "Model & Environment",
    "envpop.title": "Model & Environment",
    "envpop.desc": "Shared parameters for all chapters. Local models can be any absolute path — no fixed directory required.",
    "env.source.local": "Local path",
    "env.source.hf": "HuggingFace repo",
    "env.source.api": "OpenAI-compatible API",
    "env.path.label": "Local model directory (absolute path, e.g. /data2/models/Qwen2.5-7B-Instruct)",
    "env.repo.label": "HuggingFace repo ID",
    "env.apiKey.label": "API key env var name",
    "env.apiModel.label": "Model name",
    "env.device": "Device",
    "env.dtype": "dtype",
    "env.seed": "Seed",
    "env.validate": "Validate model",
    "env.validateOk": "Validation passed",
    "env.validateBad": "Some checks failed",
    "env.validateFailed": "Validation failed: ",
    "env.device.auto": "auto (pick the GPU with most free memory)",
    "summary.prefix": "Model",
    "summary.unset": "no path set",
    "summary.local": "Local",

    "chip.running": "Running",
    "chip.succeeded": "Succeeded",
    "chip.failed": "Failed",
    "chip.timeout": "Timed out",
    "chip.stopped": "Stopped",
    "chip.ready": "Ready",
    "chip.starting": "Starting",
    "chip.installing": "Installing env",
    "chip.stopped_server": "Not running",
    "chip.unknown": "Unknown",

    "chapter.toolbar.start": "Start Frontend",
    "chapter.toolbar.stop": "Stop",
    "chapter.toolbar.panel": "Exec Config ▤",
    "chapter.toolbar.yaml": "Generate YAML",
    "chapter.placeholder.big": "Interactive frontend not started",
    "chapter.placeholder.desc": "Click \"Start Frontend\" above; the chapter's own frontend will load here — methods are chosen inside it.<br>First start may need to load model weights.",
    "chapter.params.title": "Chapter Params",
    "chapter.btn.run": "Run ▶ (generate YAML first)",
    "chapter.toast.missing": "Chapter not found",
    "chapter.toast.initFailed": "Failed to initialize the page: ",
    "chapter.sub.installing": "Installing the chapter's conda environment (first run may take tens of minutes; please keep this page open)",
    "chapter.sub.starting": "Starting",
    "chapter.toast.ready": "Interactive frontend is ready",
    "chapter.toast.startFailed": "Failed to start: ",
    "chapter.toast.params": "Received params from the chapter frontend",
    "chapter.toast.yamlFailed": "Failed to generate YAML: ",
    "chapter.toast.yamlOk": "YAML validated",
    "chapter.yaml.invalid": "Validation failed: ",
    "chapter.toast.runFailed": "Failed to execute: ",
    "chapter.yaml.title": "Unified Run YAML",
    "chapter.yaml.download": "Download",
    "chapter.yaml.close": "Close",
    "chapter.yaml.revalidate": "Validate",
    "chapter.yaml.run": "Run ▶",
    "chapter.yaml.file": "hub-{toolkit}.yaml",

    "run.eyebrow": "Run",
    "run.btn.back": "← Back",
    "run.btn.yamlView": "View YAML",
    "run.btn.stop": "Stop ■",
    "run.log.waiting": "Waiting for logs…",
    "run.result.eyebrow": "Result",
    "run.result.title": "Result",
    "run.yaml.title": "Unified YAML of this run",
    "run.yaml.close": "Close",
    "run.toast.loadFailed": "Failed to load session: ",
    "run.title": "Run {session} · Chapter {chapter} {title}",
    "run.sessionLine": "{session} · Chapter {chapter} {title}",
    "run.toast.done": "Run finished",
    "run.toast.failed": "Run failed — check the logs",
    "run.log.streaming": "Streaming logs…",
    "run.log.ended": "Logs ended",
    "run.result.noFile": "Adapter succeeded but provided no result.json.",
    "run.download": "Download ",
    "run.toast.stopSent": "Stop signal sent",
  },
};

/* ---- 章节内容（标题/简介来自各章 chapter.yaml；这里提供英文映射） ---- */
const CHAPTER_I18N = {
  datamark: {
    title: "Dataset Watermarking",
    brief: "DataMark dataset watermarking lab: five training-time watermarks (canary insertion / edition comparison / fabricated knowledge / distribution statistics / trigger behavior) embedded for real → fine-tune a suspect model → detect per the configured α.",
  },
  jailbreak: {
    title: "Jailbreak Attacks",
    brief: "Lab for 11 jailbreak methods: handcrafted / model-generated / optimization-driven (GCG, AutoDAN, COLD-Attack), with baseline vs. wrapped responses, target-loss trajectories and manual review.",
  },
  alignment: {
    title: "Safety Alignment",
    brief: "Safety alignment experiments: SFT / DPO / RLHF multi-stage pipeline (TRL backend by default, optional LoRA), with an automatic refusal_heuristic safety evaluation after training.",
  },
  unlearning: {
    title: "Machine Unlearning",
    brief: "TOFU / MUSE machine unlearning lab (5-1): benchmark-specific training methods, data sources and saved artifacts.",
  },
  guardrail: {
    title: "Safety Guardrails",
    brief: "Safety guardrails (5-2): YuFeng-XGuard input/output guardrails + Qwen generation lab (audit verdicts, 29 risk categories, decision explanations).",
  },
  hallucination: {
    title: "Hallucination Detection & Mitigation",
    brief: "Hallucination detection and mitigation: white-box / black-box / evidence-verification detection, inference-time mitigation (DoLa / CAD / ITI / CoVe), and a conversational workbench.",
  },
  marksec: {
    title: "Text Watermarking",
    brief: "MarkSec text watermarking lab: pick a KGW / Unigram defense and an optional LLMP rewriting attack, then inspect z-scores and token coloring.",
  },
};

function chapterTitle(chapter) {
  if (lang() === "en" && CHAPTER_I18N[chapter.toolkit]) return CHAPTER_I18N[chapter.toolkit].title;
  return chapter.title;
}

function chapterBrief(chapter) {
  if (lang() === "en" && CHAPTER_I18N[chapter.toolkit]) return CHAPTER_I18N[chapter.toolkit].brief;
  return chapter.brief || "";
}

/* ---- 静态 HTML 文案：data-i18n（textContent）/ data-i18n-html（innerHTML）/ data-i18n-title ---- */
function applyStaticI18n() {
  document.documentElement.lang = lang() === "en" ? "en" : "zh-CN";
  const pageTitle = document.querySelector("title[data-i18n]");
  if (pageTitle) pageTitle.textContent = t(pageTitle.getAttribute("data-i18n"));
  document.querySelectorAll("[data-i18n]").forEach((node) => {
    const key = node.getAttribute("data-i18n");
    const mode = node.getAttribute("data-i18n-mode") || "text";
    if (mode === "html") node.innerHTML = t(key);
    else node.textContent = t(key);
  });
  document.querySelectorAll("[data-i18n-title]").forEach((node) => {
    node.title = t(node.getAttribute("data-i18n-title"));
  });
}

applyStaticI18n();
