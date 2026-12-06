/* 第六章幻觉 Demo(预设回放面板)——移植自教材站点 hallucination-lab 组件(TSX → 原生 JS)。
 *
 * 布局与交互沿用本工作台(Signal Desk)的卡片式模板:
 * ① 大类页签横条 / ② 模型问答(左,跨两行)/ ③ 方法选择(右上)/ ④ 参数设置(右下)/
 * ⑤ 输出结果(预置采样,条件显示)/ ⑥ 检测结果(按回答记录归档,多方法标签切换)。
 * 预设答案与可视化使用内容包 content/{lang}/demo.json(由 scripts/build_demo_data.py 用本工具包的
 * 真实 scorer / 解码数学在人工编写的教学数据上离线预计算的全部 (方法 × 场景) 结果),这里静态回放:
 * 发送预设问题 → 模拟流式回答 → 选方法运行检测/缓解。不调用模型。
 * 与教材版的差异仅两处:配色沿用本页绿色系(preset.css);教材小节链接改为
 * trustllm.trustaid.net 绝对地址(同 real.js 的惯例,本页不在教材域名下)。
 * 文案走 lang.js 词典(tab.* / method.* / group.* / preset.*);表格状态列等语言相关的界面数据
 * 来自内容包 ui.json(ENGLISH_VERSION.md §4.2)。 */
"use strict";

/* ---------- 内容包(按语言) ---------- */

/* 回放数据;加载前为空 */
const HL_EMPTY_DATA = { themes: [], detection_whitebox: [], detection_blackbox: [], mitigation: [], results: {} };
/* 教材小节 + 论文出处:base_url 与 methods{key: {section, label, anchor, paper}} */
let HL_REFS = { base_url: "", methods: {} };
/* 表格状态列的列名与关键词 → 样式类(数据里的状态文字随语言变化,匹配规则随之放进内容包) */
let HL_UI = { status_columns: [], status_keywords: { ok: [], mask: [], base: [] } };

/* 本演示不展示的方法(SelfCheck 系列与 CAA)。 */
const HL_HIDDEN_METHODS = new Set(["selfcheck_ngram", "selfcheck_bertscore", "caa"]);

/* 三个页签(键引用内容包 demo.json 的目录) */
const HL_PAGE_DEFS = [
  { id: "whitebox", group: "detection", methodsKey: "detection_whitebox" },
  { id: "blackbox", group: "detection", methodsKey: "detection_blackbox" },
  { id: "mitigation", group: "mitigation", methodsKey: "mitigation" },
];

/* 三个页签的方法分组(键引用预置目录,渲染时过滤掉 HIDDEN_METHODS)。 */
const HL_PAGE_METHOD_GROUPS = {
  whitebox: [
    { titleKey: "group.token_prob", keys: ["mtp", "lntp"] },
    { titleKey: "group.entropy", keys: ["token_entropy"] },
    { titleKey: "group.representation", keys: ["eigenscore", "effective_rank"] },
  ],
  blackbox: [
    { titleKey: "group.external_knowledge", keys: ["factscore"] },
    { titleKey: "group.self_eval", keys: ["p_true", "cove_detector"] },
    { titleKey: "group.consistency", keys: ["exact_match_consistency", "response_cosine_consistency", "response_semantic_entropy", "selfcheck_nli"] },
  ],
  mitigation: [
    { titleKey: "group.factuality", keys: ["dola", "iti"] },
    { titleKey: "group.faithfulness", keys: ["cad"] },
    { titleKey: "group.posthoc", keys: ["cove"] },
  ],
};

/* ---------- 小工具 ---------- */

const hlEl = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

/* 词典里没有该键时 t() 原样返回键名 */
const hlHasText = (key) => t(key) !== key;

/* 方法显示名以教材叙述为准(词典 method.*);词典未覆盖的方法沿用内容包目录里的名称。 */
const hlDisplayName = (method) => (hlHasText(`method.${method.key}`) ? t(`method.${method.key}`) : method.name);

/* 页签名与大类的对应关系 */
const pageNav = (page) => t(`tab.${page.id}`);
/* 教材小节的显示文字:「6.5.1.2 基于词元概率检测」;没有编号时只有小节名 */
const refSection = (ref) => [ref.section, ref.label].filter(Boolean).join(" ");
/* 原子事实判定标签:内容包可自带 labels,否则走词典 preset.claim.* */
const claimLabel = (block, label) => block.labels?.[label] ?? (hlHasText(`preset.claim.${label}`) ? t(`preset.claim.${label}`) : label);

/* 卡片标题：浅灰等宽编号 + 标题（同实时工作台的 .rd-panel-title .tab-no） */
const hlTitle = (no, text) => {
  const node = hlEl("p", "hl-panel-title");
  node.append(hlEl("span", "tab-no", no), document.createTextNode(text));
  return node;
};

const hlSvgEl = (tag) => document.createElementNS("http://www.w3.org/2000/svg", tag);

const hlSleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const hlPercent = (value) => `${Math.round(Number(value) * 1000) / 10}%`;

const hlFormatValue = (format, value) => {
  if (format === "percent") return hlPercent(value);
  if (format === "value3") return Number(value).toFixed(3);
  return Number(value).toFixed(2);
};

async function hlFetchJson(url, fallback) {
  try {
    const response = await fetch(url, { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return await response.json();
  } catch (err) {
    return fallback;
  }
}

/* 一致性类方法的预置结果里带有独立采样回答(sample-badges 文本、语义熵聚类成员),
   供 ⑤「输出结果」框展示;没有采样数据的方法该框隐藏。 */
function hlExtractSamples(payload) {
  if (!payload) return [];
  const texts = [];
  for (const block of payload.viz) {
    if (block.type === "sample-badges") {
      for (const item of block.items ?? []) {
        if (item.text) texts.push(item.text);
      }
    } else if (block.type === "cluster-view") {
      for (const cluster of block.clusters ?? []) texts.push(...cluster.members);
    }
  }
  return texts;
}

/* ---------- 状态(对应教材组件的 useState 集合) ---------- */

const hlState = {
  data: null,
  loadError: "",
  pageId: "whitebox",
  /* 方法框内的三个大类为手风琴分组:catOpen 记录当前展开项(初始全部收起)。
     选中方法后其所属大类的列表收起,在大类标题下显示回显触发框;点触发框或大类标题重新展开。 */
  catOpen: null,
  themeId: "hallucinated",
  methodKey: "",
  sampleCount: 4,
  sampledKey: null, // 已抽样的「方法|目标」组合
  sampling: false,
  popoverOpen: false,
  /* 对话持续累加;完成的回答登记为记录,检测结果按记录归档,切页签/方法不清空。 */
  messages: [], // { id, role, text, themeId?, streaming?, recordId? }
  records: [], // { id, themeId, prompt, response }
  targetId: null, // null = 默认检测最新一条
  resultsByRecord: {}, // { [recordId]: [{ payload, themeId, methodKey, pageId, title }] }
  activeResultIdx: {}, // { [recordId]: index }
  runError: "",
  running: false,
  runToken: 0,
  nextMessageId: 0,
};

/* 六卡片 DOM 引用(hlBuildShell 建立) */
const hlRefs = {};

/* ---------- 派生状态(对应教材组件每次渲染重算的 useMemo / 内联推导) ---------- */

function hlDerived() {
  const { data, pageId, themeId, methodKey, targetId, records, messages, resultsByRecord, activeResultIdx, running, sampledKey } = hlState;
  const page = HL_PAGE_DEFS.find((item) => item.id === pageId) ?? HL_PAGE_DEFS[0];
  const source = data ?? HL_EMPTY_DATA;
  /* 预设问题与页签无关:使用顺序是先选问题做模型问答、再去某个页签选方法,所以全部场景一开始就列出
     (菜单按「通用 / 仅检测 / 仅某方法」分组,见 hlThemeKinds)。选了某个场景后,不能用于它的方法在 ③ 里禁用;
     它在当前页签没有任何可用方法时(如「仅检测」的场景在缓解页签),③ 顶部给出提示。 */
  const pageMethods = HL_PAGE_METHOD_GROUPS[page.id].flatMap((group) => group.keys).filter((key) => !HL_HIDDEN_METHODS.has(key));
  const themes = source.themes.filter((theme) => [...theme.available.detection, ...theme.available.mitigation].length > 0);
  const methods = source[page.methodsKey];
  /* 提示词对当前页签不可用时回退到第一个可用项;方法须由用户显式选择,不自动回退。 */
  const theme = themes.find((item) => item.id === themeId) ?? themes[0] ?? null;
  /* 当前检测/缓解目标:手动点选的回答优先,否则默认最新一条(Signal Desk 规则)。 */
  const target = (targetId ? records.find((item) => item.id === targetId) : undefined) ?? records[records.length - 1] ?? null;
  const targetIndex = target ? records.indexOf(target) + 1 : 0;
  /* 方法可用性按「检测目标回答的场景」判断(与预置结果键一致),无目标时回退输入框所选场景。 */
  const targetTheme = target && data ? (data.themes.find((item) => item.id === target.themeId) ?? null) : null;
  const availabilityTheme = targetTheme ?? theme;
  const methodAvailable = (key) => Boolean(availabilityTheme?.available[page.group].includes(key));
  const method = methods.find((item) => item.key === methodKey && methodAvailable(item.key)) ?? null;
  const targetPayload = target && data ? data.results[`${methodKey}|${target.themeId}`] : undefined;
  const samples = hlExtractSamples(targetPayload);
  const needsSamples = Boolean(method) && Boolean(target) && samples.length > 0;
  const busy = running || messages.some((item) => item.role === "assistant" && item.streaming);
  const activeResults = target ? (resultsByRecord[target.id] ?? []) : [];
  const activeResult = activeResults.length > 0
    ? activeResults[Math.min(activeResultIdx[target?.id ?? ""] ?? activeResults.length - 1, activeResults.length - 1)]
    : null;
  /* 切方法或换检测目标后,已抽的样不再配套:sampled 按当前组合派生,自动复位要求重新「抽样」。 */
  const sampleKey = `${methodKey}|${target?.id ?? ""}`;
  const sampled = sampledKey !== null && sampledKey === sampleKey;
  return { page, themes, methods, theme, target, targetIndex, methodAvailable, method, samples, needsSamples, busy, activeResults, activeResult, sampleKey, sampled, availabilityTheme };
}

/* ---------- 预设问题的分组(与页签无关) ----------
   检测、缓解各自把「可用方法最多的那份列表」当作该大类的通用列表。场景按它相对通用列表的位置归类:
   general = 检测、缓解都是通用;detect_only / mitigate_only = 只在一个大类里通用(另一个没有可演示的方法);
   special = 有独有方法(不在任一通用列表里),keys 即这些方法。返回 { [themeId]: { kind, keys } }。 */
function hlThemeKinds(themes) {
  const commonOf = (group) => themes
    .map((theme) => theme.available[group] ?? [])
    .reduce((best, list) => (list.length > best.length ? list : best), []);
  const detCommon = commonOf("detection");
  const mitCommon = commonOf("mitigation");
  const kinds = {};
  for (const theme of themes) {
    const det = theme.available.detection ?? [];
    const mit = theme.available.mitigation ?? [];
    const detGeneral = det.length === detCommon.length;
    const mitGeneral = mit.length === mitCommon.length;
    const keys = [...det, ...mit].filter((key) => !detCommon.includes(key) && !mitCommon.includes(key));
    kinds[theme.id] = {
      keys,
      kind: detGeneral && mitGeneral ? "general" : keys.length > 0 ? "special" : detGeneral ? "detect_only" : "mitigate_only",
    };
  }
  return kinds;
}

/* 方法的简称:词典 method.<key> 的首词(CAD 上下文对比解码 → CAD) */
function hlMethodName(key) {
  return (t(`method.${key}`).split(/\s+/)[0]) || key;
}

/* ---------- 六卡片骨架(建一次,之后只更新内容) ---------- */

function hlBuildShell(root) {
  const shell = hlEl("div", "hl-shell");

  /* ② 模型问答(左,跨两行) */
  const boxChat = hlEl("section", "hl-cardbox hl-box-chat");
  boxChat.setAttribute("aria-label", t("panel.chat"));
  const chatBody = hlEl("div", "hl-chat-body");
  chatBody.append(hlTitle("02", t("panel.chat")));
  const chat = hlEl("div", "hl-chat");
  chatBody.append(chat);

  const composerWrap = hlEl("div", "hl-composer-wrap");
  const popover = hlEl("div", "hl-popover up");
  popover.hidden = true;
  const composer = hlEl("div", "hl-composer");
  const addBtn = hlEl("button", "hl-composer-add", "+");
  addBtn.type = "button";
  addBtn.setAttribute("aria-label", t("preset.pick.aria"));
  addBtn.setAttribute("aria-expanded", "false");
  const input = hlEl("input", "hl-composer-input");
  input.readOnly = true;
  input.setAttribute("aria-label", t("preset.input.aria"));
  input.placeholder = t("preset.input.placeholder");
  const sendBtn = hlEl("button", "hl-composer-send");
  sendBtn.type = "button";
  sendBtn.setAttribute("aria-label", t("prompt.send"));
  const sendSvg = hlSvgEl("svg");
  sendSvg.setAttribute("viewBox", "0 0 24 24");
  sendSvg.setAttribute("width", "18");
  sendSvg.setAttribute("height", "18");
  sendSvg.setAttribute("aria-hidden", "true");
  const sendPath = hlSvgEl("path");
  sendPath.setAttribute("d", "M12 19V5m0 0l-6 6m6-6l6 6");
  sendPath.setAttribute("fill", "none");
  sendPath.setAttribute("stroke", "currentColor");
  sendPath.setAttribute("stroke-width", "2.4");
  sendPath.setAttribute("stroke-linecap", "round");
  sendPath.setAttribute("stroke-linejoin", "round");
  sendSvg.append(sendPath);
  sendBtn.append(sendSvg);
  const themeNote = hlEl("span", "hl-composer-theme-note");
  themeNote.hidden = true;
  composer.append(addBtn, input, themeNote, sendBtn);
  composerWrap.append(popover, composer);
  chatBody.append(composerWrap);
  boxChat.append(chatBody);
  shell.append(boxChat);

  addBtn.addEventListener("click", () => {
    hlState.popoverOpen = !hlState.popoverOpen;
    hlRenderPopover();
  });
  input.addEventListener("click", () => {
    hlState.popoverOpen = true;
    hlRenderPopover();
  });
  input.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.shiftKey || event.isComposing || event.keyCode === 229) return;
    event.preventDefault();
    void hlGenerateAnswer();
  });
  sendBtn.addEventListener("click", () => void hlGenerateAnswer());

  /* ③ 选择方法(右上):三个大类为手风琴分组,展开的方法列表是盖在下方内容上的悬浮层 */
  const boxSide = hlEl("aside", "hl-cardbox hl-box-side");
  boxSide.setAttribute("aria-label", t("panel.methods"));
  boxSide.append(hlTitle("03", t("panel.methods")));
  const sideNote = hlEl("p", "hl-side-note");
  sideNote.hidden = true;
  boxSide.append(sideNote);
  const cats = [];
  for (const item of HL_PAGE_DEFS) {
    const details = hlEl("details", "hl-cat");
    const summary = hlEl("summary");
    /* 标题两行:主行常态为大类名,选中且收起时换成「大类 · 方法名」;副行标注小分类。 */
    const label = hlEl("span", "hl-cat-label");
    const labelMain = hlEl("span", "hl-cat-label-main", pageNav(item));
    const labelSub = hlEl("span", "hl-cat-label-sub");
    labelSub.hidden = true;
    label.append(labelMain, labelSub);
    summary.append(label);
    const count = hlEl("span", "hl-cat-count");
    const chevron = hlSvgEl("svg");
    chevron.setAttribute("viewBox", "0 0 20 20");
    chevron.setAttribute("aria-hidden", "true");
    const chevronPath = hlSvgEl("path");
    chevronPath.setAttribute("d", "m7 5 5 5-5 5");
    chevron.append(chevronPath);
    summary.append(count, chevron);
    const body = hlEl("div", "hl-cat-body");
    details.append(summary, body);
    /* 展开即切换大类(手风琴互斥);手动收起只保持视觉状态,不切换大类。 */
    details.addEventListener("toggle", () => {
      const nowOpen = details.open;
      if (nowOpen && hlState.catOpen !== item.id) {
        hlState.catOpen = item.id;
        if (hlState.pageId !== item.id) {
          hlState.methodKey = "";
          hlState.runError = "";
          hlState.pageId = item.id;
          hlRenderAll();
        } else {
          hlRenderSide(hlDerived());
        }
      } else if (!nowOpen && hlState.catOpen === item.id) {
        hlState.catOpen = null;
        /* 手动收起不经过任何渲染路径,但标题行要切回「大类名/选中换名」,补一次同步。 */
        hlRenderSide(hlDerived());
      }
    });
    boxSide.append(details);
    cats.push({ item, details, summary, labelMain, labelSub, count, body });
  }
  /* 方法列表是悬浮层(不撑长卡片):点到大类标题行以外的位置即收起 */
  document.addEventListener("click", (event) => {
    if (hlState.catOpen === null) return;
    if (event.target instanceof Element && event.target.closest(".hl-cat")) return;
    hlState.catOpen = null;
    hlRenderAll();
  });
  const paperLink = hlEl("a", "hl-paper-link");
  paperLink.hidden = true;
  paperLink.target = "_blank";
  const sideFoot = hlEl("div", "hl-side-foot");
  const runBtn = hlEl("button", "hl-run");
  runBtn.type = "button";
  const runHint = hlEl("p", "hl-run-hint");
  sideFoot.append(runBtn, runHint);
  boxSide.append(sideFoot);
  shell.append(boxSide);
  runBtn.addEventListener("click", () => void hlRunMethod());

  /* ④ 参数设置(右下) */
  const boxParams = hlEl("section", "hl-cardbox hl-box-params");
  boxParams.setAttribute("aria-label", t("panel.params"));
  boxParams.append(hlTitle("04", t("panel.params")));
  const paramsBody = hlEl("div");
  boxParams.append(paramsBody);
  shell.append(boxParams);

  /* ⑤ 输出结果(条件卡片) */
  const boxSamples = hlEl("section", "hl-cardbox hl-box-samples");
  boxSamples.setAttribute("aria-label", t("panel.samples"));
  boxSamples.append(hlTitle("05", t("panel.samples")));
  const sampleList = hlEl("div", "hl-sample-list");
  boxSamples.append(sampleList);
  boxSamples.hidden = true;
  shell.append(boxSamples);

  /* ⑥ 检测结果（编号随输出结果卡片显隐在 05/06 间切换） */
  const boxResult = hlEl("section", "hl-cardbox hl-box-result");
  boxResult.setAttribute("aria-label", t("panel.result"));
  const resultHead = hlEl("div", "hl-result-head");
  const resultTitleNo = hlEl("span", "tab-no", "05");
  const resultTitle = hlEl("p", "hl-panel-title");
  resultTitle.append(resultTitleNo, document.createTextNode(t("panel.result")));
  resultHead.append(resultTitle);
  const runError = hlEl("div", "hl-run-error");
  runError.hidden = true;
  const resultTabs = hlEl("div", "hl-result-tabs");
  const resultBody = hlEl("div");
  boxResult.append(resultHead, runError, resultTabs, resultBody);
  shell.append(boxResult);

  /* ⑦ 检测/缓解过程（条件卡片）：原先放在检测结果内「检测过程」小标题下的图示块，
     拆成独立卡片放在检测结果之下，只有出结果时显示。标题按方法大类切换，编号随检测结果顺延。 */
  const boxProcess = hlEl("section", "hl-cardbox hl-box-process");
  const processTitleNo = hlEl("span", "tab-no", "06");
  const processTitleText = document.createTextNode(t("panel.process.detection"));
  const processTitle = hlEl("p", "hl-panel-title");
  processTitle.append(processTitleNo, processTitleText);
  const processBody = hlEl("div", "hl-result-body");
  boxProcess.append(processTitle, processBody);
  boxProcess.hidden = true;
  shell.append(boxProcess);

  root.append(shell);
  Object.assign(hlRefs, {
    shell, chat, popover, addBtn, input, themeNote, sendBtn, sideNote,
    cats, paperLink, runBtn, runHint, paramsBody,
    boxSamples, sampleList, boxResult, runError, resultTabs, resultBody, resultTitleNo,
    boxProcess, processBody, processTitleNo, processTitleText,
  });

  /* 点击弹层以外区域关闭预设问题菜单(同教材组件的 document 监听)。 */
  document.addEventListener("click", (event) => {
    if (!hlState.popoverOpen) return;
    if (!(event.target instanceof Element) || !event.target.closest(".hl-composer-wrap")) {
      hlState.popoverOpen = false;
      hlRenderPopover();
    }
  });
}

/* ---------- 渲染:骨架类名与各卡片 ---------- */

function hlRenderAll() {
  const d = hlDerived();
  /* ⑤ 隐藏时 ⑥ 上移一行补位(.hl-shell.no-samples) */
  hlRefs.shell.classList.toggle("no-samples", !(d.needsSamples && d.sampled));
  hlRenderChat();
  hlRenderComposer(d);
  hlRenderPopover();
  hlRenderSide(d);
  hlRenderParams(d);
  hlRenderSamples(d);
  hlRenderResult(d);
}

/* ---------- ② 模型问答:消息列表(增量更新,流式输出只改文本节点) ---------- */

const hlMsgNodes = new Map(); // message id -> { row, textNode, body }

function hlRenderChat() {
  const { data, loadError, messages, records, targetId } = hlState;
  const chat = hlRefs.chat;
  if (!data) {
    chat.replaceChildren(hlEl("p", "hl-chat-hint", loadError || t("preset.loading")));
    hlMsgNodes.clear();
    return;
  }
  if (messages.length === 0) {
    const empty = hlEl("div", "hl-chat-empty");
    empty.append(hlEl("p", "hl-chat-hello", t("preset.hello")));
    empty.append(hlEl("p", "hl-chat-sub", t("preset.hello_sub")));
    chat.replaceChildren(empty);
    hlMsgNodes.clear();
    return;
  }

  /* 从提示/空态切换到消息列表时先清空一次 */
  if (hlMsgNodes.size === 0) {
    chat.replaceChildren();
  }
  const latestId = records.length > 0 ? records[records.length - 1].id : null;
  for (const item of messages) {
    let entry = hlMsgNodes.get(item.id);
    if (!entry) {
      if (item.role === "user") {
        const row = hlEl("div", "hl-msg user");
        const bubble = hlEl("div", "hl-bubble");
        bubble.append(hlEl("span", "hl-msg-text"));
        row.append(bubble);
        chat.append(row);
        entry = { row, textNode: bubble.firstElementChild, body: null, caret: null };
      } else {
        const row = hlEl("div", "hl-msg-row");
        const pick = hlEl("span", "hl-pick");
        pick.setAttribute("aria-hidden", "true");
        const body = hlEl("div", "hl-msg-body");
        const text = hlEl("span", "hl-msg-text");
        const caret = hlEl("span", "hl-caret", "▌");
        caret.setAttribute("aria-hidden", "true");
        body.append(text, caret);
        row.append(pick, body);
        row.addEventListener("click", () => {
          if (!item.recordId) return;
          hlPickAnswer(item.recordId);
        });
        row.addEventListener("keydown", (event) => {
          if (!item.recordId) return;
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            hlPickAnswer(item.recordId);
          }
        });
        chat.append(row);
        entry = { row, textNode: text, body, caret };
      }
      hlMsgNodes.set(item.id, entry);
    }
    /* 更新文本与状态类(流式输出只改文本,不重建节点) */
    entry.textNode.textContent = item.text;
    if (entry.caret) entry.caret.classList.toggle("on", Boolean(item.streaming));
    if (item.recordId) {
      entry.row.setAttribute("role", "button");
      entry.row.title = t("preset.pick.row_title");
      entry.row.tabIndex = 0;
    } else {
      entry.row.removeAttribute("role");
      entry.row.removeAttribute("title");
      entry.row.removeAttribute("tabindex");
    }
    entry.row.classList.toggle("targetable", Boolean(item.recordId));
    entry.row.classList.toggle("picked", Boolean(item.recordId && targetId === item.recordId));
    entry.row.classList.toggle("latest", Boolean(item.recordId && !targetId && item.recordId === latestId));
  }
  /* 聊天区固定高度,新消息与流式输出时自动滚到最底部。 */
  chat.scrollTop = chat.scrollHeight;
}

function hlPickAnswer(recordId) {
  /* 点击回答气泡:改选检测目标;再点一次取消,恢复为默认检测最新。 */
  hlState.targetId = hlState.targetId === recordId ? null : recordId;
  hlRenderAll();
}

/* ---------- ② composer 与预设问题弹层 ---------- */

function hlRenderComposer(d) {
  hlRefs.input.value = d.theme ? d.theme.prompt : "";
  hlRefs.input.placeholder = d.themes.length > 0 ? t("preset.input.placeholder") : t("preset.input.unavailable");
  hlRefs.sendBtn.disabled = !hlState.data || d.busy || !d.theme;
  /* 输入框右侧的场景提示(分类规则见 hlThemeKinds):专用场景提示「仅演示 X」或「仅用于检测」,
     通用场景提示「不演示」其它场景专用的方法 */
  const kinds = hlThemeKinds(d.themes);
  const kind = d.theme ? kinds[d.theme.id] : null;
  const specialKeys = [...new Set(d.themes.flatMap((item) => (kinds[item.id].kind === "special" ? kinds[item.id].keys : [])))];
  const names = (keys) => keys.map(hlMethodName).join(" / ");
  const themeNotes = {
    special: () => tf("preset.theme.only", { methods: names(kind.keys) }),
    detect_only: () => t("preset.theme.detect_only"),
    mitigate_only: () => t("preset.theme.mitigate_only"),
    general: () => (specialKeys.length > 0 ? tf("preset.theme.without", { methods: names(specialKeys) }) : ""),
  };
  hlRefs.themeNote.hidden = !kind;
  hlRefs.themeNote.textContent = kind ? themeNotes[kind.kind]() : "";
}

function hlRenderPopover() {
  const { popoverOpen } = hlState;
  const d = hlDerived();
  hlRefs.popover.hidden = !popoverOpen;
  hlRefs.addBtn.setAttribute("aria-expanded", String(popoverOpen));
  if (!popoverOpen) return;
  hlRefs.popover.replaceChildren(hlEl("p", "hl-pop-title", t("preset.popover.title")));
  /* 分组名作为标签放在每个问题框的最右侧:通用 → 仅检测 → 仅缓解 → 只给某个方法用的场景 */
  const kinds = hlThemeKinds(d.themes);
  const groupTitle = (item) => {
    const { kind, keys } = kinds[item.id];
    return kind === "special"
      ? tf("preset.popover.group.only", { methods: keys.map(hlMethodName).join(" / ") })
      : t(`preset.popover.group.${kind}`);
  };
  const order = ["general", "detect_only", "mitigate_only", "special"];
  const sorted = [...d.themes].sort((x, y) => order.indexOf(kinds[x.id].kind) - order.indexOf(kinds[y.id].kind));
  for (const item of sorted) {
    const btn = hlEl("button", item.id === hlState.themeId ? "hl-pop-item active" : "hl-pop-item");
    btn.type = "button";
    const text = hlEl("span", "hl-pop-text");
    text.append(hlEl("span", "hl-pop-prompt", item.prompt), hlEl("span", "hl-pop-hint", item.label));
    btn.append(text, hlEl("span", "hl-pop-tag", groupTitle(item)));
    btn.addEventListener("click", () => {
      hlState.themeId = item.id;
      hlState.popoverOpen = false;
      hlRenderAll();
    });
    hlRefs.popover.append(btn);
  }
}

/* ---------- ③ 选择方法:手风琴大类 + 方法按钮 + 教材链接 + 运行按钮 ---------- */

function hlRenderSide(d) {
  /* 当前问题(或点选的回答)在本页签没有任何可演示的方法时,顶部提示换一个问题 */
  const availability = (hlState.data?.themes.find((item) => item.id === d.availabilityTheme?.id)) ?? null;
  const pageMethods = HL_PAGE_METHOD_GROUPS[d.page.id].flatMap((group) => group.keys).filter((key) => !HL_HIDDEN_METHODS.has(key));
  hlRefs.sideNote.hidden = !availability || availability.available[d.page.group].some((key) => pageMethods.includes(key));
  hlRefs.sideNote.textContent = tf("preset.side.no_method", { group: t(`preset.side.group.${d.page.group}`) });
  /* 教材链接不放在方法列表里:常驻的链接元素由 hlRenderPrinciple 挂到结果的「方法原理」标题行。 */
  for (const cat of hlRefs.cats) {
    const { item, details, count, body } = cat;
    /* 编程式设置 open 会触发 toggle 事件,但处理函数发现状态一致后不做任何事。 */
    if (details.open !== (hlState.catOpen === item.id)) details.open = hlState.catOpen === item.id;
    const visibleCount = HL_PAGE_METHOD_GROUPS[item.id]
      .map((group) => group.keys.filter((key) => !HL_HIDDEN_METHODS.has(key)).length)
      .reduce((sum, n) => sum + n, 0);
    count.textContent = String(visibleCount);

    /* 标题行同步(同越狱工具包 syncGroupLabels):选中方法且本大类收起时,
       主行换成「大类 · 方法名」,副行小字标注所属小分类,计数隐藏;展开即换回大类名。 */
    const selectedGroup = d.method
      ? HL_PAGE_METHOD_GROUPS[item.id].find((entry) => entry.keys.includes(hlState.methodKey))
      : null;
    const collapsedSel = Boolean(selectedGroup) && hlState.catOpen !== item.id;
    details.classList.toggle("has-selection", Boolean(selectedGroup));
    cat.labelMain.textContent = collapsedSel ? `${pageNav(item)} · ${hlDisplayName(d.method)}` : pageNav(item);
    cat.labelSub.hidden = !collapsedSel;
    cat.labelSub.textContent = collapsedSel ? t(selectedGroup.titleKey) : "";
    count.hidden = collapsedSel;

    /* 收起选中态:本大类列表不渲染(收起不可见) */
    if (collapsedSel) continue;
    body.replaceChildren();
    for (const group of HL_PAGE_METHOD_GROUPS[item.id]) {
      const groupMethods = group.keys
        .filter((key) => !HL_HIDDEN_METHODS.has(key))
        .map((key) => d.methods.find((entry) => entry.key === key))
        .filter(Boolean);
      if (groupMethods.length === 0) continue;
      body.append(hlEl("p", "hl-subtitle", t(group.titleKey)));
      const wrap = hlEl("div", "hl-option-group");
      for (const entry of groupMethods) {
        const available = d.methodAvailable(entry.key);
        const btn = hlEl("button", entry.key === hlState.methodKey ? "hl-option active" : "hl-option", hlDisplayName(entry));
        btn.type = "button";
        btn.disabled = !available;
        btn.title = available ? entry.tag : t("preset.method.unavailable");
        btn.addEventListener("click", () => {
          if (entry.key === hlState.methodKey) return;
          hlState.methodKey = entry.key;
          hlState.runError = "";
          /* 选中即收起该大类的列表,由回显触发框接管;点触发框或大类标题可重新展开换选。 */
          hlState.catOpen = null;
          hlRenderAll();
        });
        wrap.append(btn);
      }
      body.append(wrap);
    }
  }

  /* 运行按钮与引导提示 */
  hlRefs.runBtn.textContent = hlState.running
    ? t("preset.run.busy")
    : d.page.group === "detection" ? t("preset.run.detect") : t("preset.run.mitigate");
  hlRefs.runBtn.disabled = !d.method || !d.target || d.busy || (d.needsSamples && !d.sampled);
  hlRefs.runHint.textContent = !d.target
    ? t("preset.hint.no_target")
    : d.needsSamples && !d.sampled
      ? t("preset.hint.need_sampling")
      : hlState.targetId && hlState.methodKey && !d.method
        ? t("preset.hint.method_unavailable")
        : hlState.targetId
          ? tf("preset.hint.picked", { n: d.targetIndex })
          : tf("preset.hint.latest", { n: hlState.records.length });
}

/* ---------- ④ 参数设置(需采样的方法先抽样) ---------- */

function hlRenderParams(d) {
  const empty = !(d.method && d.needsSamples);
  hlRefs.paramsBody.replaceChildren();
  if (empty) {
    // 未选方法时留空（解锁引导在「开始检测」下方），有方法但无需参数时给一行说明
    if (d.method) hlRefs.paramsBody.append(hlEl("p", "hl-hint", t("preset.params.none")));
    return;
  }
  const wrap = hlEl("div", "hl-sampling");
  const field = hlEl("label", "hl-field");
  field.append(document.createTextNode(`${t("preset.params.sample_count")} `));
  const num = hlEl("input");
  num.type = "number";
  num.min = "2";
  num.max = "8";
  num.value = String(hlState.sampleCount);
  num.addEventListener("input", () => {
    hlState.sampleCount = Math.max(2, Math.min(8, Number(num.value) || 4));
    hlRenderSamples(hlDerived());
  });
  field.append(num);
  const sampleBtn = hlEl("button", "hl-run", hlState.sampling ? t("preset.sampling.busy") : t("btn.sample"));
  sampleBtn.type = "button";
  sampleBtn.disabled = d.busy || hlState.sampling;
  sampleBtn.addEventListener("click", () => void hlSampleAnswers());
  wrap.append(field, sampleBtn);
  if (d.sampled) wrap.append(hlEl("p", "hl-hint", t("preset.sampling.done")));
  hlRefs.paramsBody.append(wrap);
}

/* ---------- ⑤ 输出结果(抽样出的独立回答) ---------- */

function hlRenderSamples(d) {
  const show = d.needsSamples && d.sampled;
  hlRefs.boxSamples.hidden = !show;
  hlRefs.resultTitleNo.textContent = show ? "06" : "05"; // 检测结果编号顺延
  hlRefs.processTitleNo.textContent = show ? "07" : "06"; // 检测/缓解过程再顺延一位
  hlRefs.sampleList.replaceChildren();
  if (!show) return;
  d.samples.slice(0, hlState.sampleCount).forEach((text, index) => {
    const item = hlEl("p", "hl-sample-item");
    item.append(hlEl("b", null, tf("preset.sample.label", { n: index + 1 })), document.createTextNode(text));
    hlRefs.sampleList.append(item);
  });
}

/* ---------- ⑥ 检测结果(按记录归档 + 多方法标签切换) ---------- */

function hlRenderResult(d) {
  const { boxResult, runError, resultTabs, resultBody } = hlRefs;
  void boxResult;
  runError.hidden = !hlState.runError;
  runError.textContent = hlState.runError ?? "";

  resultTabs.replaceChildren();
  resultTabs.hidden = !(d.activeResults.length > 1);
  d.activeResults.forEach((item, index) => {
    const tab = hlEl("button", item === d.activeResult ? "hl-result-tab active" : "hl-result-tab", item.title);
    tab.type = "button";
    tab.addEventListener("click", () => {
      hlState.activeResultIdx[d.target.id] = index;
      hlRenderResult(hlDerived());
    });
    resultTabs.append(tab);
  });

  /* 正在展示的结果所属的大类：以结果自身为准，而不是当前选中的方法——
     用结果标签在检测/缓解方法之间切换时，当前选中项可能并不是正在展示的那条 */
  const resultPage = d.activeResult
    ? (HL_PAGE_DEFS.find((item) => item.id === d.activeResult.pageId) ?? d.page)
    : d.page;

  /* 过程卡片：标题跟随展示中的结果；没有结果（或该方法没有过程内容）时整卡隐藏 */
  const { boxProcess, processBody, processTitleNo, processTitleText } = hlRefs;
  processBody.replaceChildren();
  const processLabel = t(resultPage.group === "detection" ? "panel.process.detection" : "panel.process.mitigation");
  processTitleText.textContent = processLabel;
  processTitleNo.textContent = hlRefs.resultTitleNo.textContent === "06" ? "07" : "06";
  boxProcess.setAttribute("aria-label", processLabel);

  resultBody.replaceChildren();
  if (d.activeResult && d.target) {
    const { body, process } = hlRenderAnalysis(d.activeResult, resultPage);
    resultBody.append(body);
    processBody.append(...process);
    boxProcess.hidden = process.length === 0;
  } else {
    resultBody.append(
      hlEl("p", "hl-result-empty", d.target ? t("preset.result.empty_target") : t("preset.result.empty")),
    );
    boxProcess.hidden = true;
  }
}

/* ---------- 分析结果:⑥ 检测结果内的单条结果卡片 + ⑦ 过程卡片的内容 ----------
   返回 { body, process }：body = 结论卡 / 词元标注 / 结果说明；
   process = 方法原理框 + 具体步骤框，放进独立的过程卡片。
   预设回放与实时模型共用：payload 结构相同（compare / token_marks / viz / warnings），
   实时面板经 options.principle 传入自己的原理文案与教材链接（见 real.js 的 renderResultsPanel）。 */

function hlRenderAnalysis(result, page, options = {}) {
  const payload = result.payload;
  const body = hlEl("div", "hl-result-body");
  const process = [];
  void page; // 问题标题与分类标签行已移除（问题见模型问答，方法见结果标签）；page 留作后续扩展

  const marksPair = payload.token_marks && "baseline" in payload.token_marks ? payload.token_marks : null;
  const singleMarks = payload.token_marks && !("baseline" in payload.token_marks) ? payload.token_marks : null;

  if (marksPair) {
    body.append(hlRenderOutputCompare(payload.compare, marksPair));
  } else {
    body.append(hlRenderCompareCards(payload.compare, true));
  }

  /* 方法原理放最上面，作为过程卡片的区块小标题；之后过程内容统一排成「第 1 步 / 第 2 步 …」装进一个大框。
     单条回答的词元级标注不单独成块，放在第 1 步内容的下面、仍在过程大框内 */
  const principle = hlRenderPrinciple(result.methodKey, options.principle);
  if (principle) process.push(principle);
  if ((payload.viz ?? []).length > 0) process.push(hlRenderSteps(payload.viz, singleMarks));

  if ((payload.warnings ?? []).length > 0) {
    const notice = hlEl("div", "hl-notice");
    notice.append(hlEl("span", "hl-notice-mark", "i"));
    const text = hlEl("div");
    text.append(hlEl("strong", null, t("preset.notice")), hlEl("p", null, payload.warnings.join(" ")));
    notice.append(text);
    body.append(notice);
  }
  return { body, process };
}

/* ---------- 词元标注与图例 ---------- */

function hlRenderTokenLine(marks) {
  const line = hlEl("p", "hl-tokens");
  marks.tokens.forEach((token, index) => {
    const span = hlEl("span", `hl-tok-${token.cls}`, token.text);
    if (token.tip) span.title = token.tip;
    line.append(span);
    void index;
  });
  return line;
}

function hlRenderLegend(marks) {
  const legend = hlEl("p", "hl-legend");
  for (const item of marks.legend) {
    const entry = hlEl("span", null, item.label);
    entry.prepend(hlEl("i", `hl-legend-dot tok-${item.cls}`));
    legend.append(entry);
  }
  return legend;
}

/* ---------- 输出对照(缓解:baseline vs mitigated) ---------- */

function hlRenderOutputCompare(compare, marks) {
  const block = hlEl("div", "hl-block");
  const head = hlEl("div", "hl-block-head");
  head.append(hlEl("p", "hl-block-title", t("preset.block.output_compare")));
  block.append(head);
  const grid = hlEl("div", "hl-out-compare");
  const rows = [
    { cls: "baseline", card: compare.cards[0], mark: marks.baseline },
    { cls: "mitigated", card: compare.cards[1], mark: marks.mitigated },
  ];
  for (const { cls, card, mark } of rows) {
    const out = hlEl("div", `hl-out-block ${cls}`);
    const caption = hlEl("div", `hl-out-caption ${cls}`);
    caption.append(hlEl("span", null, card.title), hlEl("span", "hl-out-verdict", card.verdict));
    out.append(caption, hlRenderTokenLine(mark), hlRenderLegend(mark));
    grid.append(out);
  }
  block.append(grid, hlEl("p", "hl-footnote", compare.threshold_note));
  return block;
}

/* ---------- 对照/检测结论卡片 ---------- */

function hlRenderCompareCards(compare, single) {
  /* 不带外框：只保留结论卡本身，与下方各框同宽。检测结论不加小标题（卡片上方已有方法标签）；
     缓解对照仍保留「对照结论」小标题 */
  const block = hlEl("div", "hl-block hl-block-bare");
  if (!single) block.append(hlEl("p", "hl-block-title", t("preset.block.compare_verdict")));
  const grid = hlEl("div", "hl-compare");
  compare.cards.forEach((card) => {
    const article = hlEl("article", `hl-card tone-${card.tone}${card.active ? " active" : ""}`);
    const headRow = hlEl("div", "hl-card-head");
    headRow.append(hlEl("span", null, card.title), hlEl("span", "hl-card-verdict", card.verdict));
    article.append(headRow);
    if (card.risk !== undefined) {
      article.append(
        hlEl("p", "hl-card-risk", tf("preset.card.risk", {
          risk: hlPercent(card.risk), confidence: hlPercent(card.confidence ?? 1 - card.risk),
        })),
      );
    }
    article.append(hlEl("p", "hl-card-text", card.text));
    if (card.reference) {
      const ref = hlEl("p", "hl-card-reference", card.reference);
      ref.prepend(hlEl("span", "hl-reference-label", t("preset.card.reference")));
      article.append(ref);
    }
    if (card.formula) article.append(hlFormulaLine(card.formula, "hl-card-formula"));
    if (card.metrics.length > 0) {
      const metrics = hlEl("div", "hl-metrics");
      for (const metric of card.metrics) {
        const item = hlEl("div", "hl-metric");
        item.append(hlEl("span", "hl-metric-label", metric.label), hlEl("strong", "hl-metric-value", metric.value));
        metrics.append(item);
      }
      article.append(metrics);
    }
    grid.append(article);
  });
  block.append(grid, hlEl("p", "hl-footnote", compare.threshold_note));
  return block;
}

/* ---------- 方法原理：当前展示结果所用方法的原理说明(词典 preset.principle.<key>) ----------
   标题行 = 「方法原理」+ 方法名 + 教材链接(靠右)，与说明文字装在同一个框里，标题行在第一行。
   词典没有该方法时返回 null，整块不显示。
   overrides（实时面板用）：text 换原理文案，ref 换教材出处，paperLink 换成一个独立的链接元素——
   预设面板复用挂在方法框里的那一个常驻链接，实时面板的结果按回答归档、随时切换，每条结果各建一个。 */
function hlRenderPrinciple(methodKey, overrides = {}) {
  const textKey = `preset.principle.${methodKey}`;
  const text = overrides.text !== undefined ? overrides.text : hlHasText(textKey) ? t(textKey) : "";
  if (!text) return null;
  const block = hlEl("div", "hl-block hl-block-bare");
  const title = hlEl("p", "hl-block-title hl-principle-head");
  title.append(document.createTextNode(t("preset.block.principle")));
  const name = methodKey && hlHasText(`method.${methodKey}`) ? t(`method.${methodKey}`) : "";
  if (name) title.append(hlEl("span", "hl-principle-method", name));
  /* 教材链接跟随展示中的结果，每次挂到标题行末尾 */
  const ref = overrides.ref !== undefined ? overrides.ref : HL_REFS.methods[methodKey];
  const paperLink = overrides.paperLink !== undefined ? overrides.paperLink : hlRefs.paperLink;
  if (ref && paperLink) {
    const base = overrides.baseUrl ?? HL_REFS.base_url;
    paperLink.hidden = false;
    paperLink.href = `${base}${ref.anchor ? `#${ref.anchor}` : ""}`;
    paperLink.title = ref.paper || t("preset.ref.fallback");
    paperLink.textContent = tf("preset.ref.link", { section: refSection(ref) });
    title.append(paperLink);
  }
  const frame = hlEl("div", "hl-block hl-principle");
  frame.append(title, hlEl("p", "hl-principle-text", text));
  block.append(frame);
  return block;
}

/* ---------- 可视化块(14 种,与教材组件一一对应) ---------- */

/* 过程步骤号：标题里已带「第 N 步 ·」「第 N-M 步 ·」「Step N ·」的沿用作者给的编号（同一部
   下来源可能有两个「第 1 步」分块），其余按顺序接着编；标题去掉该前缀只留名称。
   返回 { label, title }，label 为 null 表示标题里没有数字步骤。
   前缀的写法随语言（词典 preset.step.pattern，服务端标题也按语言给），页面加载时定一次（切换语言会重载）。 */
const HL_STEP_PREFIX = new RegExp(`^(?:${t("preset.step.pattern")})\\s*[·:：]\\s*`);

function hlStepLabel(title) {
  const match = HL_STEP_PREFIX.exec(title ?? "");
  if (!match) return { label: null, title };
  return { label: tf("preset.step.n", { n: match[1].replace(/\s+/g, "") }), title: title.slice(match[0].length) };
}

/* 所有过程块装进一个大框：每块 = 步骤号徽标 + 名称 + 内容 + 注释，步骤之间用分隔线。
   marks(词元级标注)有值时接在第 1 步的内容下面 */
function hlRenderSteps(blocks, marks) {
  const frame = hlEl("div", "hl-block hl-steps");
  let next = 1;
  blocks.forEach((block, index) => {
    const parsed = hlStepLabel(block.title);
    let label = parsed.label;
    if (label === null) {
      label = tf("preset.step.n", { n: String(next) });
      next += 1;
    } else {
      const last = parseInt(label.replace(/\D+/g, " ").trim().split(/\s+/).pop(), 10);
      next = (Number.isFinite(last) ? last : next - 1) + 1;
    }
    const step = hlEl("section", "hl-step");
    step.setAttribute("aria-label", `${label} ${parsed.title}`);
    const head = hlEl("div", "hl-step-head");
    if (block.unnumbered) {
      /* 不占步骤号的补充说明块：只有标题，没有徽标 */
      head.append(hlEl("p", "hl-step-title", block.title ?? ""));
    } else {
      head.append(hlEl("span", "hl-step-badge", label), hlEl("p", "hl-step-title", parsed.title));
    }
    step.append(head, hlRenderVizContent(block, `${block.type}-${index}`));
    if (index === 0 && marks) {
      const marked = hlEl("div", "hl-step-marks");
      marked.append(hlRenderTokenLine(marks), hlRenderLegend(marks));
      step.append(marked);
    }
    frame.append(step);
  });
  return frame;
}

/* 单个过程块的内容（不含外框与标题，由 hlRenderSteps 统一包装） */
function hlRenderVizContent(block, key) {
  const blockEl = hlEl("div", "hl-step-body");
  /* 块带 lines 时连等式画在本块内容之前；formula 块只有连等式 */
  if (block.lines?.length) blockEl.append(hlRenderFormula(block));
  /* 块自带小标题(例如 CAD 第 1 步里第一路输入的名称;后续各路在 parts 里各带标题) */
  if (block.label) blockEl.append(hlEl("p", "hl-step-subtitle", block.label));
  switch (block.type) {
    case "token-bars": blockEl.append(hlRenderBars(block)); break;
    case "layer-curve": blockEl.append(hlRenderCurve(block)); break;
    case "logit-table":
    case "steps-table": blockEl.append(hlRenderTable(block)); break;
    case "cluster-view": blockEl.append(hlRenderClusters(block)); break;
    case "fact-split": blockEl.append(hlRenderFactSplit(block)); break;
    case "retrieval-list": blockEl.append(hlRenderRetrieval(block)); break;
    case "claim-table": blockEl.append(hlRenderClaims(block)); break;
    case "qa-chain": blockEl.append(hlRenderQaChain(block)); break;
    case "matrix": blockEl.append(hlRenderMatrix(block)); break;
    case "unit-cards": blockEl.append(hlRenderUnitCards(block)); break;
    case "prompt-view": blockEl.append(hlEl("pre", "hl-prompt-view", block.text)); break;
    case "text-view": blockEl.append(hlEl("p", "hl-qa-content", block.text)); break;
    case "head-grid": blockEl.append(hlRenderHeadGrid(block)); break;
    case "pair-view": blockEl.append(hlRenderPairView(block)); break;
    case "sample-badges": blockEl.append(hlRenderSampleBadges(block)); break;
    default: break;
  }
  /* 块可以带附属内容 parts:每项是一个完整的 viz 块(可带小标题),依次画在本块内容之后 */
  for (const part of block.parts ?? []) {
    if (part.title) blockEl.append(hlEl("p", "hl-step-subtitle", part.title));
    blockEl.append(hlRenderVizContent(part));
  }
  if (block.note) blockEl.append(hlEl("p", "hl-footnote", block.note));
  void key;
  return blockEl;
}

/* 连等式:每行一个从公式代入到结果的推导过程。行内 $…$ 是 LaTeX(KaTeX 渲染),其余是纯文本。
   过程步骤里的等式和结论卡片的公式共用这一种渲染;className 默认为步骤内的等式行 */
function hlFormulaLine(line, className = "hl-formula-line") {
  const paragraph = hlEl("p", className);
  String(line)
    .split(/(\$[^$]+\$)/)
    .forEach((part) => {
      if (!part) return;
      if (part.startsWith("$") && part.endsWith("$")) {
        const math = hlEl("span");
        math.innerHTML = window.katex
          ? katex.renderToString(part.slice(1, -1), { throwOnError: false })
          : part;
        paragraph.append(math);
      } else {
        paragraph.append(document.createTextNode(part));
      }
    });
  return paragraph;
}

/* 把 root 下已插入的纯文本公式行(实时工作台结论卡片的 .hl-card-formula)换成 KaTeX 渲染 */
function hlRenderFormulas(root) {
  root.querySelectorAll(".hl-card-formula").forEach((node) => {
    node.replaceWith(hlFormulaLine(node.textContent, "hl-card-formula"));
  });
}

function hlRenderFormula(block) {
  const wrap = hlEl("div", "hl-formula");
  (block.lines ?? []).forEach((line) => wrap.append(hlFormulaLine(line)));
  return wrap;
}

function hlRenderBars(block) {
  const wrap = hlEl("div", "hl-bars");
  const items = block.items ?? [];
  const max = Math.max(...items.map((item) => Number(item.value)), 1e-9);
  items.forEach((item) => {
    const row = hlEl("div", "hl-bar-row");
    row.append(hlEl("span", "hl-bar-label", item.label));
    const track = hlEl("span", "hl-bar-track");
    const fill = hlEl("b", item.highlight ? "hl-bar-fill highlight" : "hl-bar-fill");
    fill.style.width = `${Math.max(2, (Number(item.value) / max) * 100)}%`;
    fill.style.display = "block";
    track.append(fill);
    row.append(track, hlEl("span", "hl-bar-value", hlFormatValue(block.format, item.value)));
    if (item.note) {
      row.classList.add("has-note");
      row.append(hlEl("span", "hl-bar-note", item.note));
    }
    wrap.append(row);
  });
  return wrap;
}

function hlRenderCurve(block) {
  const items = block.items ?? [];
  const values = items.map((item) => Number(item.value));
  const max = Math.max(...values, 1e-9);
  const width = 320;
  const height = 96;
  const stepX = width / Math.max(1, values.length - 1);
  const points = items.map((item, index) => [
    index * stepX,
    height - 12 - (Number(item.value) / max) * (height - 28),
  ]);
  const holder = hlEl("div");
  /* 视窗四周留边,端点圆点与首尾标签不致溢出被裁 */
  const svg = hlSvgEl("svg");
  svg.setAttribute("class", "hl-svg");
  svg.setAttribute("viewBox", `-26 -8 ${width + 52} ${height + 20}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", block.title);
  const polyline = hlSvgEl("polyline");
  polyline.setAttribute("points", points.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" "));
  polyline.setAttribute("fill", "none");
  polyline.setAttribute("stroke", "currentColor");
  polyline.setAttribute("stroke-width", "2.6");
  svg.append(polyline);
  items.forEach((item, index) => {
    const dot = hlSvgEl("circle");
    dot.setAttribute("cx", points[index][0].toFixed(1));
    dot.setAttribute("cy", points[index][1].toFixed(1));
    dot.setAttribute("r", item.highlight ? "5" : "3");
    dot.setAttribute("class", item.highlight ? "hl-dot highlight" : "hl-dot");
    svg.append(dot);
  });
  items.forEach((item, index) => {
    const label = hlSvgEl("text");
    /* 首尾标签按文本宽度估一个半宽,夹在视窗左右留边之内(「早层 L28」这类较长的标签居中放在端点下会溢出被裁) */
    const half = [...String(item.label ?? "")].reduce((sum, char) => sum + (char.charCodeAt(0) > 0x2e7f ? 13 : 7), 0) / 2;
    const x = Math.min(Math.max(points[index][0], -26 + half + 2), width + 26 - half - 2);
    label.setAttribute("x", x.toFixed(1));
    label.setAttribute("y", String(height - 1));
    label.setAttribute("text-anchor", "middle");
    label.setAttribute("class", "hl-svg-label");
    label.textContent = item.label;
    svg.append(label);
  });
  holder.append(svg);
  return holder;
}

function hlRenderTable(block) {
  const columns = block.columns ?? [];
  const rows = block.rows ?? [];
  const holder = hlEl("div");
  holder.style.overflowX = "auto";
  const table = hlEl("table", "hl-table");
  const thead = hlEl("thead");
  const headRow = hlEl("tr");
  for (const column of columns) headRow.append(hlEl("th", null, column));
  thead.append(headRow);
  const tbody = hlEl("tbody");
  /* 状态列的判定与高亮关键词来自内容包 ui.json:数据里的状态文字随语言变化。 */
  const keywords = HL_UI.status_keywords;
  const statusClass = (text) => {
    if (keywords.ok.some((word) => text.includes(word))) return "hl-st-ok";
    if (keywords.mask.some((word) => text.includes(word))) return "hl-st-mask";
    if (keywords.base.some((word) => text.includes(word))) return "hl-st-base";
    return "";
  };
  rows.forEach((row) => {
    const tr = hlEl("tr");
    row.forEach((cell, cellIndex) => {
      const isStatus = cellIndex === row.length - 1 || HL_UI.status_columns.includes(columns[cellIndex]);
      tr.append(hlEl("td", isStatus ? statusClass(String(cell)) : undefined, String(cell)));
    });
    tbody.append(tr);
  });
  table.append(thead, tbody);
  holder.append(table);
  return holder;
}

function hlRenderClusters(block) {
  const grid = hlEl("div", "hl-cards-grid");
  (block.clusters ?? []).forEach((cluster) => {
    const card = hlEl("div", "hl-cluster");
    const headRow = hlEl("div", "hl-cardrow-head");
    headRow.append(
      hlEl("span", null, cluster.label),
      hlEl("span", "hl-cluster-prob", tf("preset.cluster.votes", { probability: hlPercent(cluster.probability), n: cluster.members.length })),
    );
    const track = hlEl("span", "hl-bar-track");
    const fill = hlEl("b", cluster.probability < 0.4 ? "hl-bar-fill warn" : "hl-bar-fill");
    fill.style.width = `${Math.max(2, cluster.probability * 100)}%`;
    fill.style.display = "block";
    track.append(fill);
    card.append(headRow, track);
    const members = hlEl("ul", "hl-members");
    for (const member of cluster.members) members.append(hlEl("li", null, member));
    card.append(members);
    grid.append(card);
  });
  return grid;
}

/* 拆解:待核验回答 → 逐条列出的原子事实(FActScore 第 1 步) */
function hlRenderFactSplit(block) {
  const wrap = hlEl("div", "hl-factsplit");
  const source = hlEl("p", "hl-factsplit-source");
  source.append(hlEl("span", "hl-factsplit-tag", t("preset.factsplit.source")), document.createTextNode(block.source ?? ""));
  wrap.append(source);
  const facts = block.facts ?? [];
  const head = hlEl("p", "hl-factsplit-count", block.count_label ?? tf("preset.factsplit.count", { n: facts.length }));
  wrap.append(head);
  if (facts.length === 0) {
    wrap.append(hlEl("p", "hl-factsplit-empty", t("preset.factsplit.none")));
    return wrap;
  }
  const list = hlEl("ol", "hl-fact-list");
  for (const fact of facts) list.append(hlEl("li", "hl-fact-item", fact));
  wrap.append(list);
  return wrap;
}

/* 检索:每条原子事实 → 按相似度降序的证据(FActScore 第 2 步);悬停证据看原文 */
function hlRenderRetrieval(block) {
  const wrap = hlEl("div", "hl-retrieval");
  (block.items ?? []).forEach((item) => {
    const row = hlEl("div", "hl-retrieval-row");
    row.append(hlEl("p", "hl-retrieval-fact", item.fact ?? ""));
    const chips = hlEl("div", "hl-chips");
    const candidates = item.candidates ?? [];
    if (candidates.length === 0) {
      chips.append(hlEl("span", "hl-retrieval-empty", t("preset.retrieval.none")));
    }
    candidates.forEach((candidate, index) => {
      const chip = hlEl("span", "hl-chip");
      chip.append(hlEl("b", null, String(index + 1)));
      chip.append(document.createTextNode(tf("preset.retrieval.title", { title: candidate.title ?? "" })));
      chip.append(hlEl("small", null, tf("preset.retrieval.similarity", { value: Number(candidate.similarity).toFixed(2) })));
      if (candidate.snippet) chip.title = candidate.snippet;
      chips.append(chip);
    });
    row.append(chips);
    wrap.append(row);
  });
  return wrap;
}

/* 核验:每条原子事实的判定、定案证据与 NLI 概率(FActScore 第 3 步) */
function hlRenderClaims(block) {
  const wrap = hlEl("div");
  (block.rows ?? []).forEach((row) => {
    const claim = hlEl("div", `hl-claim claim-${row.label}`);
    claim.style.marginBottom = "10px";
    const headRow = hlEl("div", "hl-cardrow-head");
    const name = hlEl("span", "hl-claim-name");
    if (row.index) {
      name.append(hlEl("span", "hl-claim-index", tf(block.unit ?? "preset.claim.fact_n", { n: row.index })));
    }
    name.append(document.createTextNode(row.claim));
    headRow.append(
      name,
      hlEl("span", "hl-claim-label", claimLabel(block, row.label)),
    );
    claim.append(headRow);
    claim.append(hlEl("p", "hl-claim-evidence", tf("preset.claim.evidence", {
      title: row.evidence_title || t("preset.claim.no_evidence"),
      snippet: row.evidence_snippet || t("preset.claim.none"),
    })));
    const values = { entailment: hlPercent(row.entailment), contradiction: hlPercent(row.contradiction) };
    claim.append(hlEl("p", "hl-claim-values", row.neutral == null
      ? tf("preset.claim.values", values)
      : tf("preset.claim.values3", { ...values, neutral: hlPercent(row.neutral) })));
    if (row.compared) claim.append(hlEl("p", "hl-claim-compared", tf("preset.claim.compared", { n: row.compared })));
    wrap.append(claim);
  });
  return wrap;
}

function hlRenderQaChain(block) {
  const grid = hlEl("div", "hl-cards-grid");
  (block.questions ?? []).forEach((item) => {
    const card = hlEl("article", "hl-qa-item");
    card.append(hlEl("p", "hl-qa-q", tf("preset.qa.q", { question: item.question })));
    card.append(hlEl("p", "hl-qa-a", tf("preset.qa.independent", { answer: item.answer })));
    /* 还没有比对结果的卡片（只展示独立作答）不带结论徽标 */
    if (item.conflict !== undefined) {
      card.append(hlEl("span", item.conflict ? "hl-qa-badge bad" : "hl-qa-badge ok", item.conflict ? t("preset.qa.conflict") : t("preset.qa.no_conflict")));
    }
    if (item.contradiction !== undefined) {
      card.append(hlEl("p", "hl-claim-values", tf("preset.qa.nli_contradiction", { value: hlPercent(item.contradiction) })));
    }
    grid.append(card);
  });
  return grid;
}

function hlRenderMatrix(block) {
  const values = block.values ?? [];
  const holder = hlEl("div");
  holder.style.overflowX = "auto";
  const table = hlEl("table", "hl-table");
  const thead = hlEl("thead");
  const headRow = hlEl("tr");
  const corner = hlEl("th");
  corner.setAttribute("aria-label", t("preset.matrix.corner"));
  headRow.append(corner);
  for (const label of block.col_labels ?? []) headRow.append(hlEl("th", null, label));
  thead.append(headRow);
  const tbody = hlEl("tbody");
  values.forEach((row, rowIndex) => {
    const tr = hlEl("tr");
    tr.append(hlEl("th", null, block.row_labels?.[rowIndex]));
    row.forEach((value, cellIndex) => {
      const td = hlEl("td", "hl-matrix-cell", hlFormatValue(block.format, value));
      const shade = block.weights?.[rowIndex]?.[cellIndex] ?? Number(value);
      td.style.backgroundColor = `rgba(var(--hl-heat), ${Math.min(1, Math.max(0.06, Number(shade) * 0.55))})`;
      tr.append(td);
      void cellIndex;
    });
    tbody.append(tr);
  });
  table.append(thead, tbody);
  holder.append(table);
  return holder;
}

function hlRenderUnitCards(block) {
  const grid = hlEl("div", "hl-cards-grid");
  (block.units ?? []).forEach((unit) => {
    const card = hlEl("article", "hl-unit");
    const headRow = hlEl("div", "hl-cardrow-head");
    headRow.append(hlEl("p", "hl-unit-text", unit.text), hlEl("span", "hl-unit-risk", tf("preset.unit.risk", { value: hlPercent(unit.risk) })));
    card.append(headRow);
    card.append(hlEl("p", "hl-unit-values", tf("preset.unit.values", {
      entailment: hlPercent(unit.mean_entailment), contradiction: hlPercent(unit.mean_contradiction),
    })));
    const details = hlEl("details", "hl-unit-details");
    details.append(hlEl("summary", null, t("preset.unit.details")));
    for (const comparison of unit.comparisons) {
      details.append(
        hlEl(
          "div",
          "hl-detail-line",
          tf("preset.unit.comparison", {
            n: comparison.sample_index + 1,
            entailment: hlPercent(comparison.entailment),
            contradiction: hlPercent(comparison.contradiction),
            neutral: hlPercent(comparison.neutral),
          }),
        ),
      );
    }
    card.append(details);
    grid.append(card);
  });
  return grid;
}

function hlRenderHeadGrid(block) {
  const selected = new Set((block.selected ?? []).map(([layer, head]) => `${layer}-${head}`));
  const grid = hlEl("div", "hl-head-grid");
  grid.style.gridTemplateColumns = `repeat(${block.heads ?? 1}, 1fr)`;
  const layers = block.layers ?? 0;
  const heads = block.heads ?? 0;
  for (let layer = 0; layer < layers; layer += 1) {
    for (let head = 0; head < heads; head += 1) {
      const value = Number(block.values?.[layer]?.[head] ?? 0);
      const cell = hlEl("div", selected.has(`${layer}-${head}`) ? "hl-head-cell selected" : "hl-head-cell", (value * 100).toFixed(0));
      cell.style.backgroundColor = `rgba(var(--hl-heat), ${Math.max(0.05, (value - 0.45) * 1.6)})`;
      cell.title = tf("preset.head.tooltip", { layer, head, value: hlPercent(value) });
      grid.append(cell);
    }
  }
  return grid;
}

function hlRenderPairView(block) {
  const wrap = hlEl("div");
  wrap.style.display = "grid";
  wrap.style.gap = "10px";
  const grid = hlEl("div", "hl-cards-grid");
  (block.pairs ?? []).forEach((pair) => {
    const card = hlEl("div", "hl-pair");
    card.append(hlEl("p", "hl-pair-prompt", pair.prompt));
    card.append(hlEl("p", "hl-pair-pos", `+: ${pair.positive}`));
    card.append(hlEl("p", "hl-pair-neg", `−: ${pair.negative}`));
    grid.append(card);
  });
  wrap.append(grid);
  if (block.stats && block.stats.length > 0) {
    const metrics = hlEl("div", "hl-metrics");
    for (const stat of block.stats) {
      const item = hlEl("div", "hl-metric");
      item.append(hlEl("span", "hl-metric-label", stat.label), hlEl("strong", "hl-metric-value", stat.value));
      metrics.append(item);
    }
    wrap.append(metrics);
  }
  return wrap;
}

function hlRenderSampleBadges(block) {
  const grid = hlEl("div", "hl-cards-grid");
  (block.items ?? []).forEach((item) => {
    /* matched 为 null:本方法不对采样做一致性判定,只展示文本(中性样式、无徽标) */
    const neutral = item.matched === null || item.matched === undefined;
    const card = hlEl("div", neutral ? "hl-badge" : item.matched ? "hl-badge ok" : "hl-badge bad");
    card.style.display = "grid";
    card.style.gap = "6px";
    const headRow = hlEl("div", "hl-cardrow-head");
    headRow.append(hlEl("span", null, item.label));
    if (!neutral) headRow.append(hlEl("span", "hl-badge-verdict", item.matched ? t("preset.badge.match") : t("preset.badge.mismatch")));
    const text = hlEl("p", null, item.text);
    text.style.margin = "0";
    card.append(headRow, text);
    if (item.note) card.append(hlEl("p", "hl-badge-note", item.note));
    grid.append(card);
  });
  return grid;
}

/* ---------- 动作:发送预设问题(流式重放) / 抽样 / 运行方法 ---------- */

/* 第一步:发送预设问题,流式重放预设回答(不调用模型);完成后登记为一条问答记录。 */
async function hlGenerateAnswer() {
  const d = hlDerived();
  if (!hlState.data || !d.theme || d.busy) return;
  hlState.popoverOpen = false;
  hlRenderPopover();
  const token = ++hlState.runToken;
  const userId = hlState.nextMessageId++;
  const assistantId = hlState.nextMessageId++;
  const recordId = `rec-${hlState.records.length + 1}-${Date.now()}`;
  hlState.messages.push(
    { id: userId, role: "user", text: d.theme.prompt },
    { id: assistantId, role: "assistant", text: "", themeId: d.theme.id, streaming: true },
  );
  hlRenderChat();
  hlRenderComposer(hlDerived());

  const text = d.theme.response;
  for (let index = 1; index <= text.length; index += 1) {
    if (hlState.runToken !== token) return;
    const item = hlState.messages.find((msg) => msg.id === assistantId);
    if (item) item.text = text.slice(0, index);
    const entry = hlMsgNodes.get(assistantId);
    if (entry) {
      entry.textNode.textContent = item.text;
      hlRefs.chat.scrollTop = hlRefs.chat.scrollHeight;
    }
    await hlSleep(26);
  }
  if (hlState.runToken !== token) return;
  hlState.records.push({ id: recordId, themeId: d.theme.id, prompt: d.theme.prompt, response: text });
  hlState.targetId = null; // 新回答生成后回到默认「检测最新」
  const done = hlState.messages.find((msg) => msg.id === assistantId);
  if (done) {
    done.streaming = false;
    done.recordId = recordId;
  }
  hlRenderAll();
}

/* 抽样:需采样的一致性方法先点「抽样」,完成后 ⑤ 输出结果框才显示采样回答。 */
async function hlSampleAnswers() {
  const d = hlDerived();
  if (!d.needsSamples || d.busy || hlState.sampling) return;
  const token = ++hlState.runToken;
  hlState.sampling = true;
  hlRenderParams(d);
  try {
    await hlSleep(400); // 模拟在线抽样(不调用模型)
    if (hlState.runToken !== token) return;
    hlState.sampledKey = d.sampleKey;
  } finally {
    if (hlState.runToken === token) hlState.sampling = false;
    hlRenderAll();
  }
}

/* 第二步:对当前目标回答运行所选方法,取预置结果按记录归档;同方法重跑覆盖。 */
async function hlRunMethod() {
  const d = hlDerived();
  if (!hlState.data || !d.method || !d.target || d.busy) return;
  const token = ++hlState.runToken;
  hlState.running = true;
  hlState.runError = "";
  hlRenderSide(d);
  try {
    await hlSleep(320); // 模拟在线计算(不调用模型)
    if (hlState.runToken !== token) return;
    const payload = hlState.data.results[`${d.method.key}|${d.target.themeId}`];
    if (!payload) {
      throw new Error(tf("preset.err.missing", { method: hlDisplayName(d.method), theme: d.target.themeId }));
    }
    const existing = (hlState.resultsByRecord[d.target.id] ?? []).findIndex((item) => item.methodKey === d.method.key);
    const prevLen = (hlState.resultsByRecord[d.target.id] ?? []).length;
    const result = {
      payload,
      themeId: d.target.themeId,
      methodKey: d.method.key,
      pageId: d.page.id,
      title: `${pageNav(d.page)} · ${hlDisplayName(d.method)}`,
    };
    const list = hlState.resultsByRecord[d.target.id] ?? [];
    hlState.resultsByRecord[d.target.id] =
      existing >= 0 ? list.map((item, i) => (i === existing ? result : item)) : [...list, result];
    hlState.activeResultIdx[d.target.id] = existing >= 0 ? existing : prevLen;
    const after = hlDerived();
    hlRenderResult(after);
    requestAnimationFrame(() => {
      hlRefs.boxResult.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  } catch (error) {
    if (hlState.runToken === token) {
      hlState.runError = error instanceof Error ? error.message : String(error);
      hlRenderResult(hlDerived());
    }
  } finally {
    if (hlState.runToken === token) {
      hlState.running = false;
      hlRenderAll();
    }
  }
}

/* ---------- 启动:建骨架 → 拉取内容包 → 渲染 ---------- */

(async function hlBoot() {
  const root = document.getElementById("preset-app");
  if (!root) return;
  hlBuildShell(root);
  const [ui, refs] = await Promise.all([
    hlFetchJson(contentUrl("ui.json"), HL_UI),
    hlFetchJson(contentUrl("references.json"), { base_url: "", methods: {} }),
  ]);
  HL_UI = ui;
  HL_REFS = refs;
  try {
    const response = await fetch(contentUrl("demo.json"));
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    hlState.data = await response.json();
  } catch (error) {
    // 404 = 内容包清单声明本语言暂无回放数据;其余按加载失败提示
    hlState.loadError = error instanceof Error && error.message === "HTTP 404"
      ? t("preset.demo_missing")
      : tf("preset.load_failed", { message: error instanceof Error ? error.message : String(error) });
  }
  hlRenderAll();
})();

/* 实时工作台复用预设的渲染器（结构与 preset.js 共用，见 real.js 的 renderResultsPanel）：
   - renderAnalysis：结果展示框的结论卡 / 输出对照 + 过程框的方法原理与步骤，返回 { body, process }；
   - renderBlock：单个 viz 块（块 schema 与 demo.json 完全一致），标题前带步骤徽标；
     key 形如「<类型>-<序号>」，序号是块在 viz 数组里的位置。 */
function hlRenderVizBlock(block, key) {
  const order = Number(String(key).split("-").pop());
  const parsed = hlStepLabel(block.title);
  const blockEl = hlEl("div", "hl-block");
  const head = hlEl("div", "hl-step-head");
  if (block.unnumbered) {
    head.append(hlEl("p", "hl-step-title", block.title ?? ""));
  } else {
    const badge = parsed.label ?? tf("preset.step.n", { n: String((Number.isFinite(order) ? order : 0) + 1) });
    head.append(hlEl("span", "hl-step-badge", badge), hlEl("p", "hl-step-title", parsed.title ?? ""));
  }
  blockEl.append(head, hlRenderVizContent(block, key));
  return blockEl;
}

window.HLViz = { renderBlock: hlRenderVizBlock, renderAnalysis: hlRenderAnalysis, renderPrinciple: hlRenderPrinciple };
