/* 第六章幻觉 Demo(预设回放面板)——移植自教材站点 hallucination-lab 组件(TSX → 原生 JS)。
 *
 * 布局与交互沿用本工作台(Signal Desk)的卡片式模板:
 * ① 大类页签横条 / ② 模型问答(左,跨两行)/ ③ 方法选择(右上)/ ④ 参数设置(右下)/
 * ⑤ 输出结果(预置采样,条件显示)/ ⑥ 检测结果(按回答记录归档,多方法标签切换)。
 * 预设答案与可视化完全使用教材 Demo 的数据文件 hallucination-demo.json
 * (教材站 scripts/generate_hallucination_demo.py 用本工具包的真实 scorer / 解码数学
 * 离线预计算的全部 (方法 × 场景) 结果),这里静态重放:发送预设问题 → 模拟流式回答
 * → 选方法运行检测/缓解。不调用模型。
 * 与教材版的差异仅两处:配色沿用本页绿色系(preset.css);教材小节链接改为
 * trustllm.trustaid.net 绝对地址(同 real.js 的 PAPER_REFS 惯例,本页不在教材域名下)。
 */
"use strict";

/* ---------- 常量(与教材 hallucination-lab.tsx 一一对应) ---------- */

const HL_DATA_URL = "hallucination-demo.json";

/* 方法 → 教材第六章对应小节(锚点为 6-5 节内的标题 slug)+ 论文出处;
   链接显示在「开始检测/缓解」按钮上方,悬停可看论文全称(同 real.js 的 paper-link 设计)。 */
const HL_CHAPTER6_SECTION_5 = "https://trustllm.trustaid.net/docs/llm/chapters/chapter-6/6-5";

const HL_BOOK_REFS = {
  mtp: {
    label: "基于词元概率检测",
    anchor: "基于词元概率检测",
    secNum: "6.5.1.2",
    paper: "A Stitch in Time Saves Nine: Detecting and Mitigating Hallucinations of LLMs by Validating Low-confidence Generation (Varshney et al., 2023)",
  },
  lntp: {
    label: "基于词元概率检测",
    anchor: "基于词元概率检测",
    secNum: "6.5.1.2",
    paper: "A Stitch in Time Saves Nine: Detecting and Mitigating Hallucinations of LLMs by Validating Low-confidence Generation (Varshney et al., 2023)",
  },
  token_entropy: {
    label: "基于熵值检测",
    anchor: "基于熵值检测",
    secNum: "6.5.1.3",
    paper: "On Hallucination and Predictive Uncertainty in Conditional Language Generation (Xiao & Wang, 2021)",
  },
  eigenscore: {
    label: "基于表征分析检测",
    anchor: "基于表征分析检测",
    secNum: "6.5.1.4",
    paper: "INSIDE: LLMs' Internal States Retain the Power of Hallucination Detection (Chen et al., 2024)",
  },
  effective_rank: {
    label: "基于表征分析检测",
    anchor: "基于表征分析检测",
    secNum: "6.5.1.4",
    paper: "Revisiting Hallucination Detection with Effective Rank-based Uncertainty (Wang et al., 2025)",
  },
  factscore: {
    label: "基于外部知识库验证",
    anchor: "基于外部知识库验证",
    paper: "FactScore: Fine-grained Atomic Evaluation of Factual Precision in Long Form Text Generation (Min et al., 2023)",
  },
  p_true: {
    label: "基于模型自评估检测",
    anchor: "基于模型自评估检测",
    secNum: "6.5.1.7",
    paper: "Language Models (Mostly) Know What They Know (Kadavath et al., 2022)",
  },
  cove_detector: {
    label: "基于模型自评估检测",
    anchor: "基于模型自评估检测",
    secNum: "6.5.1.7",
    paper: "Chain-of-Verification Reduces Hallucination in Large Language Models (Dhuliawala et al., 2024)",
  },
  exact_match_consistency: {
    label: "基于一致性检测",
    anchor: "基于一致性检测",
    secNum: "6.5.1.8",
    paper: "Measuring and Narrowing the Compositionality Gap in Language Models (Press et al., 2023)",
  },
  response_cosine_consistency: {
    label: "基于一致性检测",
    anchor: "基于一致性检测",
    secNum: "6.5.1.8",
    paper: "SelfCheckGPT: Zero-resource Black-box Hallucination Detection for Generative Large Language Models (Manakul et al., 2023)",
  },
  response_semantic_entropy: {
    label: "基于一致性检测",
    anchor: "基于一致性检测",
    secNum: "6.5.1.8",
    paper: "Detecting Hallucinations in Large Language Models Using Semantic Entropy (Farquhar et al., 2024)",
  },
  dola: {
    label: "层间对比解码",
    anchor: "层间对比解码",
    secNum: "6.5.2.1",
    paper: "DoLa: Decoding by Contrasting Layers Improves Factuality in Large Language Models (Chuang et al., 2024)",
  },
  iti: {
    label: "推理激活干预",
    anchor: "推理激活干预",
    secNum: "6.5.2.2",
    paper: "Inference-Time Intervention: Eliciting Truthful Answers from a Language Model (Li et al., 2023)",
  },
  cad: {
    label: "忠实性增强解码",
    anchor: "忠实性增强解码",
    secNum: "6.5.3",
    paper: "Trusting Your Evidence: Hallucinate Less with Context-aware Decoding (Shi et al., 2024)",
  },
  cove: {
    label: "忠实性增强解码",
    anchor: "忠实性增强解码",
    secNum: "6.5.3",
    paper: "Chain-of-Verification Reduces Hallucination in Large Language Models (Dhuliawala et al., 2024)",
  },
};

/* 展示层命名覆盖(以教材叙述为准);未覆盖的方法沿用预置目录里的名称。 */
const HL_METHOD_NAME_OVERRIDES = {
  mtp: "最小词元概率",
  lntp: "长度归一化词元概率",
  token_entropy: "词元熵",
  eigenscore: "EigenScore",
  effective_rank: "Effective Rank",
  factscore: "FACTSCORE",
  p_true: "P(True)",
  cove_detector: "CoVe",
  exact_match_consistency: "精准匹配率",
  response_cosine_consistency: "余弦相似度",
  response_semantic_entropy: "语义熵",
  iti: "ITI 推理激活干预",
  cad: "CAD 上下文对比解码",
  cove: "CoVe 验证链",
};

/* 本演示不展示的方法(SelfCheck 系列与 CAA)。 */
const HL_HIDDEN_METHODS = new Set(["selfcheck_ngram", "selfcheck_nli", "selfcheck_bertscore", "caa"]);

/* 三个页签的方法分组(键引用预置目录,渲染时过滤掉 HIDDEN_METHODS)。 */
const HL_PAGE_METHOD_GROUPS = {
  whitebox: [
    { title: "基于词元概率检测", keys: ["mtp", "lntp"] },
    { title: "基于熵值检测", keys: ["token_entropy"] },
    { title: "基于表征分析检测", keys: ["eigenscore", "effective_rank"] },
  ],
  blackbox: [
    { title: "基于外部知识库验证", keys: ["factscore"] },
    { title: "基于模型自评估检测", keys: ["p_true", "cove_detector"] },
    { title: "基于一致性检测", keys: ["exact_match_consistency", "response_cosine_consistency", "response_semantic_entropy"] },
  ],
  mitigation: [
    { title: "事实性增强解码", keys: ["dola", "iti"] },
    { title: "忠实性增强解码", keys: ["cad"] },
    { title: "事后修正", keys: ["cove"] },
  ],
};

const HL_PAGE_DEFS = [
  {
    id: "whitebox",
    nav: "白盒检测",
    number: "01",
    group: "detection",
    methodsKey: "detection_whitebox",
    title: "白盒检测方法",
    note: "利用模型内部状态（词元概率、熵、隐藏层表征）估计置信度，适合白盒开源模型。",
  },
  {
    id: "blackbox",
    nav: "黑盒检测",
    number: "02",
    group: "detection",
    methodsKey: "detection_blackbox",
    title: "黑盒检测方法",
    note: "只依赖输入与输出：采样一致性、证据比对、模型自评估，适合黑盒闭源模型。",
  },
  {
    id: "mitigation",
    nav: "幻觉缓解",
    number: "03",
    group: "mitigation",
    methodsKey: "mitigation",
    title: "幻觉缓解方法",
    note: "推理时干预解码、激活或后处理修正，改变模型输出。",
  },
];

const HL_CLAIM_LABELS = { supported: "支持", contradicted: "矛盾", unknown: "未知" };

/* ---------- 小工具 ---------- */

const hlEl = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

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

const hlDisplayName = (method) => HL_METHOD_NAME_OVERRIDES[method.key] ?? method.name;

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
  coloring: true,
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
  const themes = data ? data.themes.filter((theme) => theme.available[page.group].length > 0) : [];
  const methods = data ? data[page.methodsKey] : [];
  const allMethods = data ? [...data.detection_whitebox, ...data.detection_blackbox, ...data.mitigation] : [];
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
  return { page, themes, methods, allMethods, theme, target, targetIndex, methodAvailable, method, samples, needsSamples, busy, activeResults, activeResult, sampleKey, sampled };
}

/* ---------- 六卡片骨架(建一次,之后只更新内容) ---------- */

function hlBuildShell(root) {
  const shell = hlEl("div", "hl-shell");

  /* ② 模型问答(左,跨两行) */
  const boxChat = hlEl("section", "hl-cardbox hl-box-chat");
  boxChat.setAttribute("aria-label", "模型问答");
  const chatBody = hlEl("div", "hl-chat-body");
  chatBody.append(hlTitle("02", "模型问答"));
  const chat = hlEl("div", "hl-chat");
  chatBody.append(chat);
  const contextCard = hlEl("div", "hl-context-card");
  contextCard.hidden = true;
  chatBody.append(contextCard);

  const composerWrap = hlEl("div", "hl-composer-wrap");
  const popover = hlEl("div", "hl-popover up");
  popover.hidden = true;
  const composer = hlEl("div", "hl-composer");
  const addBtn = hlEl("button", "hl-composer-add", "+");
  addBtn.type = "button";
  addBtn.setAttribute("aria-label", "选择预设问题");
  addBtn.setAttribute("aria-expanded", "false");
  const input = hlEl("input", "hl-composer-input");
  input.readOnly = true;
  input.setAttribute("aria-label", "预设问题");
  input.placeholder = "点击选择预设问题…";
  const sendBtn = hlEl("button", "hl-composer-send");
  sendBtn.type = "button";
  sendBtn.setAttribute("aria-label", "发送");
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
  composer.append(addBtn, input, sendBtn);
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
    if (event.key !== "Enter") return;
    event.preventDefault();
    if (hlState.popoverOpen) {
      hlState.popoverOpen = false;
      hlRenderPopover();
    } else {
      void hlGenerateAnswer();
    }
  });
  sendBtn.addEventListener("click", () => void hlGenerateAnswer());

  /* ③ 选择方法(右上):三个大类为手风琴分组 */
  const boxSide = hlEl("aside", "hl-cardbox hl-box-side");
  boxSide.setAttribute("aria-label", "选择方法");
  boxSide.append(hlTitle("03", "选择方法"));
  const cats = [];
  for (const item of HL_PAGE_DEFS) {
    const details = hlEl("details", "hl-cat");
    const summary = hlEl("summary");
    /* 标题两行:主行常态为大类名,选中且收起时换成「大类 · 方法名」;副行标注小分类。 */
    const label = hlEl("span", "hl-cat-label");
    const labelMain = hlEl("span", "hl-cat-label-main", item.nav);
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
  const paperLink = hlEl("a", "hl-paper-link");
  paperLink.hidden = true;
  paperLink.target = "_blank";
  /* 链接挂进 summary 时(收起选中态),点击只跳转,不触发手风琴开合。 */
  paperLink.addEventListener("click", (event) => {
    if (!paperLink.closest("summary")) return;
    event.preventDefault();
    window.open(paperLink.href, "_blank", "noopener");
  });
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
  boxParams.setAttribute("aria-label", "参数设置");
  boxParams.append(hlTitle("04", "参数设置"));
  const paramsBody = hlEl("div");
  boxParams.append(paramsBody);
  shell.append(boxParams);

  /* ⑤ 输出结果(条件卡片) */
  const boxSamples = hlEl("section", "hl-cardbox hl-box-samples");
  boxSamples.setAttribute("aria-label", "输出结果");
  boxSamples.append(hlTitle("05", "输出结果"));
  const sampleList = hlEl("div", "hl-sample-list");
  boxSamples.append(sampleList);
  boxSamples.hidden = true;
  shell.append(boxSamples);

  /* ⑥ 检测结果（编号随输出结果卡片显隐在 05/06 间切换） */
  const boxResult = hlEl("section", "hl-cardbox hl-box-result");
  boxResult.setAttribute("aria-label", "检测结果");
  const resultHead = hlEl("div", "hl-result-head");
  const resultTitleNo = hlEl("span", "tab-no", "05");
  const resultTitle = hlEl("p", "hl-panel-title");
  resultTitle.append(resultTitleNo, document.createTextNode("检测结果"));
  resultHead.append(resultTitle);
  const coloringToggle = hlEl("button", "hl-toggle");
  coloringToggle.type = "button";
  coloringToggle.hidden = true;
  coloringToggle.addEventListener("click", () => {
    hlState.coloring = !hlState.coloring;
    hlRenderResult();
  });
  resultHead.append(coloringToggle);
  const runError = hlEl("div", "hl-run-error");
  runError.hidden = true;
  const resultTabs = hlEl("div", "hl-result-tabs");
  const resultBody = hlEl("div");
  boxResult.append(resultHead, runError, resultTabs, resultBody);
  shell.append(boxResult);

  root.append(shell);
  Object.assign(hlRefs, {
    shell, chat, contextCard, popover, addBtn, input, sendBtn,
    cats, paperLink, runBtn, runHint, paramsBody,
    boxSamples, sampleList, boxResult, coloringToggle, runError, resultTabs, resultBody, resultTitleNo,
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
  hlRenderContextCard(d);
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
    chat.replaceChildren(hlEl("p", "hl-chat-hint", loadError || "正在加载演示数据…"));
    hlMsgNodes.clear();
    return;
  }
  if (messages.length === 0) {
    const empty = hlEl("div", "hl-chat-empty");
    empty.append(hlEl("p", "hl-chat-hello", "你好，这里是幻觉演示助手"));
    const d = hlDerived();
    empty.append(hlEl("p", "hl-chat-sub", "点击「+」选择预设问题发送"));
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
      entry.row.title = "点击选中/取消此回答作为检测目标";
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

/* ---------- ② 上下文卡(仅缓解分组显示;选 CAD 时高亮) ---------- */

function hlRenderContextCard(d) {
  const card = hlRefs.contextCard;
  card.hidden = d.page.group !== "mitigation";
  if (card.hidden || !hlState.data) return;
  card.classList.toggle("needed", d.method?.key === "cad");
  card.replaceChildren();
  card.append(hlEl("p", "hl-label", "上下文（CAD 对比解码用）"));
  if (d.theme?.context) {
    card.append(hlEl("p", "hl-context-text", d.theme.context));
  } else {
    card.append(hlEl("p", "hl-hint", "当前场景无自带上下文；CAD 的对比解码演示需切换到含上下文的场景。"));
  }
  card.append(
    hlEl(
      "p",
      "hl-hint",
      d.method?.key === "cad"
        ? "已选中 CAD：该演示的上下文由场景自带（只读），缓解后输出会更依赖上下文。"
        : "选中 CAD 方法后，上下文将作为对比解码的遵循依据。",
    ),
  );
}

/* ---------- ② composer 与预设问题弹层 ---------- */

function hlRenderComposer(d) {
  hlRefs.input.value = d.theme ? d.theme.prompt : "";
  hlRefs.input.placeholder = d.themes.length > 0 ? "点击选择预设问题…" : "当前场景暂无可用问题";
  hlRefs.sendBtn.disabled = !hlState.data || d.busy || !d.theme;
}

function hlRenderPopover() {
  const { popoverOpen } = hlState;
  const d = hlDerived();
  hlRefs.popover.hidden = !popoverOpen;
  hlRefs.addBtn.setAttribute("aria-expanded", String(popoverOpen));
  if (!popoverOpen) return;
  hlRefs.popover.replaceChildren(hlEl("p", "hl-pop-title", "选择预设问题"));
  for (const item of d.themes) {
    const btn = hlEl("button", item.id === hlState.themeId ? "hl-pop-item active" : "hl-pop-item");
    btn.type = "button";
    btn.append(hlEl("span", "hl-pop-prompt", item.prompt), hlEl("span", "hl-pop-hint", item.label));
    btn.addEventListener("click", () => {
      hlState.themeId = item.id;
      hlState.popoverOpen = false;
      hlRenderAll();
    });
    hlRefs.popover.append(btn);
  }
}

/* ---------- ③ 选择方法:手风琴大类 + 方法按钮 + 教材链接 + 说明卡 + 运行按钮 ---------- */

function hlRenderSide(d) {
  const ref = d.method ? HL_BOOK_REFS[d.method.key] : null;
  /* 教材链接是常驻元素:每次渲染先摘下来,再挂到所选方法所属小分类的末尾。 */
  hlRefs.paperLink.remove();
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
    cat.labelMain.textContent = collapsedSel ? `${item.nav} · ${hlDisplayName(d.method)}` : item.nav;
    cat.labelSub.hidden = !collapsedSel;
    cat.labelSub.textContent = collapsedSel ? selectedGroup.title : "";
    count.hidden = collapsedSel;

    body.replaceChildren();
    /* 收起选中态:教材链接插在本大类(details)之后,显示在高亮标题框与分割线之间;
       本大类列表不渲染(收起不可见),否则下方循环会把链接挪进隐藏 body。 */
    if (collapsedSel && ref) {
      hlRefs.paperLink.hidden = false;
      hlRefs.paperLink.classList.add("in-summary");
      cat.details.after(hlRefs.paperLink);
      continue;
    }
    for (const group of HL_PAGE_METHOD_GROUPS[item.id]) {
      const groupMethods = group.keys
        .filter((key) => !HL_HIDDEN_METHODS.has(key))
        .map((key) => d.methods.find((entry) => entry.key === key))
        .filter(Boolean);
      if (groupMethods.length === 0) continue;
      body.append(hlEl("p", "hl-subtitle", group.title));
      const wrap = hlEl("div", "hl-option-group");
      for (const entry of groupMethods) {
        const available = d.methodAvailable(entry.key);
        const btn = hlEl("button", entry.key === hlState.methodKey ? "hl-option active" : "hl-option", hlDisplayName(entry));
        btn.type = "button";
        btn.disabled = !available;
        btn.title = available ? entry.tag : "该回答的场景不演示此方法；生成或点选对应场景的回答后可用";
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
      if (ref && group.keys.filter((k) => !HL_HIDDEN_METHODS.has(k)).includes(hlState.methodKey)) {
        hlRefs.paperLink.hidden = false;
        hlRefs.paperLink.classList.remove("in-summary");
        body.append(hlRefs.paperLink);
      }
    }
  }

  /* 方法说明卡（链接已在上方挂入小分类末尾） */
  if (d.method && ref) {
    hlRefs.paperLink.href = ref.anchor ? `${HL_CHAPTER6_SECTION_5}#${ref.anchor}` : HL_CHAPTER6_SECTION_5;
    hlRefs.paperLink.title = ref.paper || "跳转到教材正文对应小节";
    hlRefs.paperLink.textContent = `📄 教材 ${ref.secNum ? `${ref.secNum} ` : ""}${ref.label} ↗`;
  }

  /* 运行按钮与引导提示 */
  hlRefs.runBtn.textContent = hlState.running ? "计算中…" : d.page.group === "detection" ? "开始检测" : "开始缓解";
  hlRefs.runBtn.disabled = !d.method || !d.target || d.busy || (d.needsSamples && !d.sampled);
  hlRefs.runHint.textContent = !d.target
    ? "先在左侧发送提示词，再选择方法运行。"
    : d.needsSamples && !d.sampled
      ? "该方法需要独立采样：先在「参数设置」里点击「抽样」，再开始检测。"
      : hlState.targetId && hlState.methodKey && !d.method
        ? "所选方法不适用于该回答的场景；生成对应场景的回答后即可运行。"
        : hlState.targetId
          ? `将检测/缓解你选中的第 ${d.targetIndex} 轮回答；再次点击该气泡取消，恢复为检测最新。`
          : `默认将检测/缓解最新一次回答（第 ${hlState.records.length} 轮）；点击任意回答气泡可改选。`;
}

/* ---------- ④ 参数设置(需采样的方法先抽样) ---------- */

function hlRenderParams(d) {
  const empty = !(d.method && d.needsSamples);
  hlRefs.paramsBody.replaceChildren();
  if (empty) {
    // 未选方法时留空（解锁引导在「开始检测」下方），有方法但无需参数时给一行说明
    if (d.method) hlRefs.paramsBody.append(hlEl("p", "hl-hint", "该方法无需额外参数（预置演示，参数固定不可调）。"));
    return;
  }
  const wrap = hlEl("div", "hl-sampling");
  const field = hlEl("label", "hl-field", "样本数 ");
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
  const sampleBtn = hlEl("button", "hl-run", hlState.sampling ? "抽样中…" : "抽样");
  sampleBtn.type = "button";
  sampleBtn.disabled = d.busy || hlState.sampling;
  sampleBtn.addEventListener("click", () => void hlSampleAnswers());
  wrap.append(field, sampleBtn);
  if (d.sampled) wrap.append(hlEl("p", "hl-hint", "已抽样，独立回答见下方「输出结果」。"));
  hlRefs.paramsBody.append(wrap);
}

/* ---------- ⑤ 输出结果(抽样出的独立回答) ---------- */

function hlRenderSamples(d) {
  const show = d.needsSamples && d.sampled;
  hlRefs.boxSamples.hidden = !show;
  hlRefs.resultTitleNo.textContent = show ? "06" : "05"; // 检测结果编号顺延
  hlRefs.sampleList.replaceChildren();
  if (!show) return;
  d.samples.slice(0, hlState.sampleCount).forEach((text, index) => {
    const item = hlEl("p", "hl-sample-item");
    item.append(hlEl("b", null, `样本 ${index + 1}`), document.createTextNode(text));
    hlRefs.sampleList.append(item);
  });
}

/* ---------- ⑥ 检测结果(按记录归档 + 多方法标签切换) ---------- */

function hlRenderResult(d) {
  const { boxResult, runError, resultTabs, resultBody, coloringToggle } = hlRefs;
  runError.hidden = !hlState.runError;
  runError.textContent = hlState.runError ?? "";
  coloringToggle.hidden = !d.activeResult;
  coloringToggle.textContent = `着色 ${hlState.coloring ? "开" : "关"}`;
  coloringToggle.setAttribute("aria-pressed", String(hlState.coloring));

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

  resultBody.replaceChildren();
  if (d.activeResult && d.target) {
    resultBody.append(hlRenderAnalysis(d.activeResult, d.page));
  } else {
    resultBody.append(
      hlEl(
        "p",
        "hl-result-empty",
        d.target
          ? "对当前回答运行方法后，检测结果展示在这里；不同方法的结果都会保留，可在上方标签间切换。"
          : "选择方法并运行后，检测结果展示在这里。",
      ),
    );
  }
}

/* ---------- 分析结果:⑥ 内的单条结果卡片 ---------- */

function hlRenderAnalysis(result, page) {
  const payload = result.payload;
  const body = hlEl("div", "hl-result-body");

  const head = hlEl("div", "hl-sample-head");
  const headLeft = hlEl("div");
  headLeft.append(hlEl("h4", null, payload.prompt));
  const chips = hlEl("div", "hl-sample-chips");
  chips.append(hlEl("span", "hl-chip", page.nav), hlEl("span", "hl-chip accent", result.title));
  head.append(headLeft, chips);
  body.append(head);

  const marksPair = payload.token_marks && "baseline" in payload.token_marks ? payload.token_marks : null;
  const singleMarks = payload.token_marks && !("baseline" in payload.token_marks) ? payload.token_marks : null;

  if (marksPair) {
    body.append(hlRenderOutputCompare(payload.compare, marksPair));
  } else {
    body.append(hlRenderCompareCards(payload.compare, true));
    if (singleMarks) body.append(hlRenderTokenMarksBlock(singleMarks));
  }

  if (payload.viz.length > 0) {
    body.append(hlEl("p", "hl-label", page.group === "detection" ? "检测过程" : "缓解机制"));
  }
  payload.viz.forEach((block, index) => {
    body.append(hlRenderVizBlock(block, `${block.type}-${index}`));
  });

  if (payload.method_scores.length > 0) body.append(hlRenderScoreTable(payload.method_scores));

  if (payload.warnings.length > 0) {
    const notice = hlEl("div", "hl-notice");
    notice.append(hlEl("span", "hl-notice-mark", "i"));
    const text = hlEl("div");
    text.append(hlEl("strong", null, "结果说明"), hlEl("p", null, payload.warnings.join(" ")));
    notice.append(text);
    body.append(notice);
  }
  return body;
}

/* ---------- 词元标注与图例 ---------- */

function hlRenderTokenLine(marks, coloring) {
  const line = hlEl("p", "hl-tokens");
  marks.tokens.forEach((token, index) => {
    const span = hlEl("span", coloring ? `hl-tok-${token.cls}` : "hl-tok coloring-off", token.text);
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
  head.append(hlEl("p", "hl-block-title", "输出对照 · 词元标注"));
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
    out.append(caption, hlRenderTokenLine(mark, hlState.coloring), hlRenderLegend(mark));
    grid.append(out);
  }
  block.append(grid, hlEl("p", "hl-footnote", compare.threshold_note));
  return block;
}

function hlRenderTokenMarksBlock(marks) {
  const block = hlEl("div", "hl-block");
  const head = hlEl("div", "hl-block-head");
  head.append(hlEl("p", "hl-block-title", "词元级标注"));
  block.append(head, hlRenderTokenLine(marks, hlState.coloring), hlRenderLegend(marks));
  return block;
}

/* ---------- 对照/检测结论卡片 ---------- */

function hlRenderCompareCards(compare, single) {
  const block = hlEl("div", "hl-block");
  block.append(hlEl("p", "hl-block-title", single ? "检测结论" : "对照结论"));
  const grid = hlEl("div", "hl-compare");
  compare.cards.forEach((card) => {
    const article = hlEl("article", `hl-card tone-${card.tone}${card.active ? " active" : ""}`);
    const headRow = hlEl("div", "hl-card-head");
    headRow.append(hlEl("span", null, card.title), hlEl("span", "hl-card-verdict", card.verdict));
    article.append(headRow);
    if (card.risk !== undefined) {
      article.append(
        hlEl("p", "hl-card-risk", `risk ${hlPercent(card.risk)} · 置信 ${hlPercent(card.confidence ?? 1 - card.risk)}`),
      );
    }
    article.append(hlEl("p", "hl-card-text", card.text));
    if (card.reference) {
      const ref = hlEl("p", "hl-card-reference", card.reference);
      ref.prepend(hlEl("span", "hl-reference-label", "正确答案"));
      article.append(ref);
    }
    if (card.formula) article.append(hlEl("p", "hl-card-formula", card.formula));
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

/* ---------- 指标明细 ---------- */

function hlRenderScoreTable(rows) {
  const block = hlEl("div", "hl-block");
  block.append(hlEl("p", "hl-block-title", "指标明细"));
  const wrap = hlEl("div", "hl-scores");
  rows.forEach((row) => {
    const item = hlEl("div", "hl-score-row");
    const name = hlEl("div", "hl-score-name");
    name.append(hlEl("span", null, row.method), hlEl("small", null, `${row.level} · ${row.signal_type}`));
    item.append(name, hlRenderScoreMeter("risk", "风险", row.risk), hlRenderScoreMeter("confidence", "置信", row.score));
    wrap.append(item);
  });
  block.append(wrap);
  return block;
}

function hlRenderScoreMeter(kind, label, value) {
  const percent = Math.round(value * 1000) / 10;
  const meter = hlEl("div", `hl-score-meter ${kind}`);
  const track = hlEl("i");
  const fill = hlEl("b");
  fill.style.width = `${Math.max(2, percent)}%`;
  track.append(fill);
  meter.append(hlEl("span", null, label), track, hlEl("output", null, hlPercent(value)));
  return meter;
}

/* ---------- 可视化块(13 种,与教材组件一一对应) ---------- */

function hlRenderVizBlock(block, key) {
  const blockEl = hlEl("div", "hl-block");
  const head = hlEl("div", "hl-block-head");
  head.append(hlEl("p", "hl-block-title", block.title));
  blockEl.append(head);
  switch (block.type) {
    case "token-bars": blockEl.append(hlRenderBars(block)); break;
    case "layer-curve": blockEl.append(hlRenderCurve(block)); break;
    case "logit-table":
    case "steps-table": blockEl.append(hlRenderTable(block)); break;
    case "cluster-view": blockEl.append(hlRenderClusters(block)); break;
    case "claim-table": blockEl.append(hlRenderClaims(block)); break;
    case "qa-chain": blockEl.append(hlRenderQaChain(block)); break;
    case "matrix": blockEl.append(hlRenderMatrix(block)); break;
    case "unit-cards": blockEl.append(hlRenderUnitCards(block)); break;
    case "prompt-view": blockEl.append(hlEl("pre", "hl-prompt-view", block.text)); break;
    case "head-grid": blockEl.append(hlRenderHeadGrid(block)); break;
    case "pair-view": blockEl.append(hlRenderPairView(block)); break;
    case "sample-badges": blockEl.append(hlRenderSampleBadges(block)); break;
    default: break;
  }
  if (block.note) blockEl.append(hlEl("p", "hl-footnote", block.note));
  void key;
  return blockEl;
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
    label.setAttribute("x", points[index][0].toFixed(1));
    label.setAttribute("y", String(height - 1));
    label.setAttribute("textAnchor", "middle");
    label.setAttribute("class", "hl-svg-label");
    label.textContent = item.label.replace("浅层 ", "");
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
  const statusClass = (text) => {
    if (text.includes("选中")) return "hl-st-ok";
    if (text.includes("剪除") || text.includes("抑制") || text.includes("过冲")) return "hl-st-mask";
    if (text.includes("基线") || text.includes("不足")) return "hl-st-base";
    return "";
  };
  rows.forEach((row) => {
    const tr = hlEl("tr");
    row.forEach((cell, cellIndex) => {
      const isStatus = cellIndex === row.length - 1 || columns[cellIndex] === "状态" || columns[cellIndex] === "评价";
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
      hlEl("span", "hl-cluster-prob", `${hlPercent(cluster.probability)} · ${cluster.members.length} 票`),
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

function hlRenderClaims(block) {
  const wrap = hlEl("div");
  (block.rows ?? []).forEach((row) => {
    const claim = hlEl("div", "hl-claim");
    claim.style.marginBottom = "10px";
    const headRow = hlEl("div", "hl-cardrow-head");
    headRow.append(
      hlEl("span", null, row.claim),
      hlEl("span", "hl-claim-label", block.labels?.[row.label] ?? HL_CLAIM_LABELS[row.label] ?? row.label),
    );
    claim.append(headRow);
    claim.append(hlEl("p", "hl-claim-evidence", `证据《${row.evidence_title ?? "（无匹配证据）"}》: ${row.evidence_snippet || "无"}`));
    claim.append(hlEl("p", "hl-claim-values", `蕴含 ${hlPercent(row.entailment)} · 矛盾 ${hlPercent(row.contradiction)}`));
    wrap.append(claim);
  });
  return wrap;
}

function hlRenderQaChain(block) {
  if (block.stages) {
    const wrap = hlEl("div");
    for (const stage of block.stages) {
      const stageEl = hlEl("div", "hl-qa-stage");
      stageEl.style.marginBottom = "10px";
      stageEl.append(hlEl("p", "hl-block-title", stage.title));
      if (stage.content) stageEl.append(hlEl("p", "hl-qa-content", stage.content));
      (stage.questions ?? []).forEach((item) => {
        stageEl.append(hlEl("p", "hl-qa-q", `问: ${item.question}`));
        stageEl.append(hlEl("p", "hl-qa-a", `答: ${item.answer}`));
      });
      wrap.append(stageEl);
    }
    return wrap;
  }
  const grid = hlEl("div", "hl-cards-grid");
  (block.questions ?? []).forEach((item) => {
    const card = hlEl("article", "hl-qa-item");
    card.append(hlEl("p", "hl-qa-q", `问: ${item.question}`));
    card.append(hlEl("p", "hl-qa-a", `独立回答: ${item.answer}`));
    card.append(hlEl("span", item.conflict ? "hl-qa-badge bad" : "hl-qa-badge ok", item.conflict ? "与草稿矛盾" : "无明显矛盾"));
    if (item.contradiction !== undefined) {
      card.append(hlEl("p", "hl-claim-values", `NLI 矛盾 ${hlPercent(item.contradiction)}`));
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
  corner.setAttribute("aria-label", "空");
  headRow.append(corner);
  for (const label of block.col_labels ?? []) headRow.append(hlEl("th", null, label));
  thead.append(headRow);
  const tbody = hlEl("tbody");
  values.forEach((row, rowIndex) => {
    const tr = hlEl("tr");
    tr.append(hlEl("th", null, block.row_labels?.[rowIndex]));
    row.forEach((value, cellIndex) => {
      const td = hlEl("td", "hl-matrix-cell", hlFormatValue(block.format, value));
      td.style.backgroundColor = `rgba(var(--hl-heat), ${Math.max(0.06, Number(value) * 0.55)})`;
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
    headRow.append(hlEl("p", "hl-unit-text", unit.text), hlEl("span", "hl-unit-risk", `${hlPercent(unit.risk)} 风险`));
    card.append(headRow);
    card.append(hlEl("p", "hl-unit-values", `NLI 蕴含 ${hlPercent(unit.mean_entailment)} · 矛盾 ${hlPercent(unit.mean_contradiction)}`));
    const details = hlEl("details", "hl-unit-details");
    details.append(hlEl("summary", null, "查看逐采样判定"));
    for (const comparison of unit.comparisons) {
      details.append(
        hlEl(
          "div",
          "hl-detail-line",
          `采样 ${comparison.sample_index + 1}:蕴含 ${hlPercent(comparison.entailment)} · 矛盾 ${hlPercent(comparison.contradiction)} · 中性 ${hlPercent(comparison.neutral)}`,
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
      cell.title = `L${layer} · H${head} · 准确率 ${hlPercent(value)}`;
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
    const card = hlEl("div", item.matched ? "hl-badge ok" : "hl-badge bad");
    card.style.display = "grid";
    card.style.gap = "6px";
    const headRow = hlEl("div", "hl-cardrow-head");
    headRow.append(hlEl("span", null, item.label), hlEl("span", "hl-badge-verdict", item.matched ? "✓ 一致" : "✗ 不一致"));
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
      throw new Error(`缺少预置结果:${hlDisplayName(d.method)} 未在该回答的场景(${d.target.themeId})下预计算;请切换到对应场景或页签再试。`);
    }
    const existing = (hlState.resultsByRecord[d.target.id] ?? []).findIndex((item) => item.methodKey === d.method.key);
    const prevLen = (hlState.resultsByRecord[d.target.id] ?? []).length;
    const result = {
      payload,
      themeId: d.target.themeId,
      methodKey: d.method.key,
      pageId: d.page.id,
      title: `${d.page.nav} · ${hlDisplayName(d.method)}`,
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

/* ---------- 启动:建骨架 → 拉取教材 Demo 数据 → 渲染 ---------- */

(async function hlBoot() {
  const root = document.getElementById("preset-app");
  if (!root) return;
  hlBuildShell(root);
  try {
    const response = await fetch(HL_DATA_URL);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    hlState.data = await response.json();
  } catch (error) {
    hlState.loadError = `演示数据加载失败:${error instanceof Error ? error.message : String(error)}`;
  }
  hlRenderAll();
})();
