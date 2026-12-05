/* Signal Desk 真后端工作台（对话式）：发送提示词 → 模型回答 → 选方法 → 参数 → 结果卡片
   文案走 lang.js 词典（tab.* / method.* / group.* / param.* / live.*）；语言相关的内容
   （实时预设问题、论文与教材出处）来自内容包 content/{lang}/（ENGLISH_VERSION.md §4）。 */
"use strict";

const $ = (id) => document.getElementById(id);
const esc = (t) => String(t == null ? "" : t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/* 实时模式的预设问题：来自内容包 live_prompts.json（两种语言各自设计，不是互译） */
let PRESET_PROMPTS = [];

const TABS = {
  whitebox: {
    titleKey: "tab.whitebox", runKey: "tab.whitebox.run",
    methods: {
      mtp: { titleKey: "method.mtp", params: {} },
      lntp: { titleKey: "method.lntp", params: {} },
      token_entropy: { titleKey: "method.token_entropy", params: {} },
      eigenscore: { titleKey: "method.eigenscore", params: {} },
      effective_rank: { titleKey: "method.effective_rank", params: {} },
    },
    groups: [
      { titleKey: "group.token_prob", keys: ["mtp", "lntp"] },
      { titleKey: "group.entropy", keys: ["token_entropy"] },
      { titleKey: "group.representation", keys: ["eigenscore", "effective_rank"] },
    ],
  },
  blackbox: {
    titleKey: "tab.blackbox", runKey: "tab.blackbox.run",
    methods: {
      factscore: { titleKey: "method.factscore", params: {
        evidence_path: { labelKey: "param.evidence_path", type: "text", def: "examples/data/teaching_evidence.jsonl", rows: 2 },
      } },
      p_true: { titleKey: "method.p_true", params: {} },
      /* LLM-as-a-Judge：评审模型写在这里（本地路径 / HF 仓库二选一，必填），不占环境设置卡片。
         后端 LLMJudgeScorer 另有 continuous / likert 两种评分方式，面板不露出，固定用默认的二元判定 */
      llm_judge: { titleKey: "method.llm_judge", params: {
        judge_model: { labelKey: "param.judge_model", type: "model" },
        judge_max_new_tokens: { labelKey: "param.judge_max_new_tokens", type: "int", def: 128 },
      } },
      cove_detector: { titleKey: "method.cove_detector", params: {
        max_questions: { label: "max_questions", type: "int", def: 5 },
      } },
      exact_match: { titleKey: "method.exact_match", params: {} },
      response_cosine: { titleKey: "method.response_cosine", params: {} },
      semantic_entropy: { titleKey: "method.semantic_entropy", params: {} },
      selfcheck_nli: { titleKey: "method.selfcheck_nli", params: {} },
    },
    groups: [
      { titleKey: "group.external_knowledge", keys: ["factscore"] },
      { titleKey: "group.self_eval", keys: ["p_true", "cove_detector"] },
      { titleKey: "group.llm_judge", keys: ["llm_judge"] },
      { titleKey: "group.consistency", keys: ["exact_match", "response_cosine", "semantic_entropy", "selfcheck_nli"] },
    ],
  },
  mitigation: {
    titleKey: "tab.mitigation", runKey: "tab.mitigation.run",
    methods: {
      dola: { titleKey: "method.dola", params: { relative_top: { label: "relative_top", type: "float", def: 0.1 } } },
      iti: {
        titleKey: "method.iti",
        params: { probe: { labelKey: "param.probe", type: "text", def: "runs/iti_probe.json" }, top_k: { label: "top_k", type: "int", def: 48 }, alpha: { label: "alpha", type: "float", def: 15.0 } },
        // 拟合专属参数（不随「开始缓解」上送）：数据集 → 一键拟合 probe → 自动回填上方路径
        fitParams: {
          dataset_path: { labelKey: "param.dataset_path", type: "text", def: "/data3/trustllm/datasets/truthfulqa/generation/validation-00000-of-00001.parquet", rows: 2 },
          limit: { labelKey: "param.limit", type: "int", def: "" },
          // 官方设置固定为 generation + chat + official；折数/验证比例仍可调
          folds: { labelKey: "param.folds", type: "int", def: 2 },
          val_ratio: { labelKey: "param.val_ratio", type: "float", def: 0.2 },
          direction: { labelKey: "param.direction", type: "select", def: "coef", options: ["coef", "com", "random"] },
        },
      },
      /* filter_top_p（官方可选、默认关闭的低概率 token 过滤）不在面板露出：后端/CLI 仍支持，
         界面只保留论文公式用到的 alpha */
      cad: { titleKey: "method.cad", params: { alpha: { label: "alpha", type: "float", def: 0.5 } } },
      cove: { titleKey: "method.cove", params: { max_questions: { labelKey: "param.max_questions", type: "int", def: 6 }, max_answer_tokens: { labelKey: "param.max_answer_tokens", type: "int", def: 96 } } },
    },
    groups: [
      { titleKey: "group.factuality", keys: ["dola", "iti"] },
      { titleKey: "group.faithfulness", keys: ["cad"] },
      { titleKey: "group.posthoc", keys: ["cove"] },
    ],
  },
};

/* 参数标签：labelKey 走词典；技术参数名（relative_top、top_k 等）两种语言下原样显示 */
const paramLabel = (p) => (p.labelKey ? t(p.labelKey) : p.label);
const tabTitle = (key) => t(TABS[key].titleKey);
const runLabel = (key) => t(TABS[key].runKey);
const methodTitle = (tabKey, mkey) => t(TABS[tabKey].methods[mkey].titleKey);

/* 方法 → 内容包 references.json 的条目键（论文出处 + 教材小节链接） */
const REF_KEYS = {
  "whitebox.mtp": "mtp", "whitebox.lntp": "lntp", "whitebox.token_entropy": "token_entropy",
  "whitebox.eigenscore": "eigenscore", "whitebox.effective_rank": "effective_rank",
  "blackbox.p_true": "p_true", "blackbox.exact_match": "exact_match_consistency",
  "blackbox.response_cosine": "response_cosine_consistency", "blackbox.semantic_entropy": "response_semantic_entropy",
  "blackbox.selfcheck_ngram": "selfcheck_ngram", "blackbox.selfcheck_nli": "selfcheck_nli", "blackbox.llm_judge": "llm_judge",
  "blackbox.bertscore": "selfcheck_bertscore",
  "mitigation.dola": "dola", "mitigation.iti": "iti", "mitigation.cad": "cad", "mitigation.cove": "cove",
};
let REFERENCES = { base_url: "", methods: {} };

const state = {
  tab: "whitebox",
  catExpanded: false,   // 用户是否展开过大类：刷新/初次打开默认全部收起
  method: null,
  records: [],          // 全部问答记录 [{ id, prompt, response, num_tokens, latency_seconds }]
  targetId: null,       // 手动选中的回答记录 id；null = 默认使用最新一条
  response: null,       // 当前目标回答（与 target 同步，供抽样等旧逻辑引用）
  samples: null,        // 黑盒文本样本
  samplesPrompt: null,  // 样本对应的提问（用于校验样本与所选回答是否配套）
  hiddenSampleKey: null, // 表征分析的抽样缓存键
  hiddenSampleLayer: null, // 该缓存键对应的层选择（last/second_last/middle）
  fitting: false,       // ITI probe 拟合进行中
  resultsByRecord: {},  // 每条回答的检测结果列表 { [recordId]: [{ title, html }] }
  activeResultIdx: {},  // 每条回答当前查看的结果下标（切回时停在上次查看处）
  busy: false,
  fitting: false,       // ITI probe 拟合进行中
};

/* 生成完成：登记问答记录，绑定气泡点选，回到默认「检测最新」 */
function commitAssistantAnswer(bubble, { prompt, response, num_tokens, latency_seconds }) {
  const record = {
    id: `rec-${state.records.length + 1}-${Date.now()}`,
    prompt, response, num_tokens, latency_seconds,
  };
  state.records.push(record);
  state.targetId = null; // 生成新回答后回到默认「检测最新」
  state.response = response;
  bubble.dataset.recordId = record.id;
  const row = bubble.closest(".rd-msg-row");
  row.classList.add("rd-targetable");
  row.addEventListener("click", () => {
    if (state.busy) return;
    state.targetId = state.targetId === record.id ? null : record.id; // 再点一次取消，恢复检测最新
    renderTargetMarks();
  });
  renderTargetMarks();
}

/* 当前检测/缓解目标：手动选中的回答优先，否则默认最新一条 */
function currentTarget() {
  if (state.targetId) return state.records.find((r) => r.id === state.targetId) || null;
  return state.records[state.records.length - 1] || null;
}

/* 回答选中态：手动选中的气泡打勾高亮；未手动选时默认目标为最新一条 */
function renderTargetMarks() {
  const latest = state.records[state.records.length - 1];
  document.querySelectorAll("#rd-msglist .rd-msg-row").forEach((row) => {
    const bubble = row.querySelector(".rd-msg.assistant");
    const pick = row.querySelector(".rd-pick");
    if (!bubble || !pick || !bubble.dataset.recordId) return;
    const manual = state.targetId === bubble.dataset.recordId;
    row.classList.toggle("rd-picked", manual);
    row.classList.toggle("rd-latest", !manual && !!latest && latest.id === bubble.dataset.recordId);
  });
  updateRunButton(); // 目标回答变化时同时更新抽样配套检查与按钮状态
  renderResultsPanel(); // 目标回答变化 → 结果面板随之切换到该回答的结果集
}

/* ---------------- 基础 UI ---------------- */
function setBusy(busy) {
  state.busy = busy;
  for (const id of ["rd-btn-generate", "rd-btn-sample"]) $(id).disabled = busy;
  $("rd-btn-run").disabled = busy;
  const fitBtn = $("rd-btn-fit");
  if (fitBtn) fitBtn.disabled = busy;
  if (busy) {
    // 运行一开始就刷新模式条：模式条右侧的「释放显存」按钮随即禁用，不必等下一次状态轮询
    if (typeof checkLiveStatus === "function") checkLiveStatus();
  }
  if (!busy) {
    updateRunButton(); // 解除忙碌后仍需遵守参数校验结果
    // 运行结束立即刷新模式条状态（轻服务模式下徽标/说明随驻留状态即时翻转）
    if (typeof checkLiveStatus === "function") checkLiveStatus();
  }
}

/* 回答区（固定高度内滚）：用户消息回显 / 模型回答 */
function msgAppend(node) {
  const empty = document.querySelector("#rd-msglist .rd-empty");
  if (empty) empty.remove();
  $("rd-msglist").append(node);
  $("rd-msglist").scrollTop = $("rd-msglist").scrollHeight;
}
function addUserMsg(text) {
  msgAppend(el2("div", { class: "rd-msg user" }, esc(text)));
}
/* 运行阶段提示：worker 每进入一个阶段（定位模型、下载、加载、生成…）就发来一条 status 块，
   结果出来之前显示成一行灰字。发请求时页面先自己放一句「正在加载模型…」——worker 进程启动、
   导入依赖的那十几秒里服务端发不出任何东西。 */
function phaseText(status) {
  return status && status.text ? status.text : t("live.phase.loading");
}
function showPhase(node, text) {
  let phase = node.querySelector(".rd-phase");
  if (!phase) {
    node.textContent = "";
    phase = el2("span", { class: "rd-phase" });
    node.append(phase);
  }
  phase.textContent = text;
  const list = $("rd-msglist");
  if (list && list.contains(node)) list.scrollTop = list.scrollHeight;
}
function beginAssistantMsg() {
  /* 回答行 = 左侧单选圆圈 + 气泡；生成完成后可点选为检测目标 */
  const row = el2("div", { class: "rd-msg-row" });
  const pick = el2("span", { class: "rd-pick", title: t("live.pick.title") });
  const node = el2("div", { class: "rd-msg assistant" });
  showPhase(node, t("live.phase.loading"));
  row.append(pick, node);
  msgAppend(row);
  return node;
}
function el2(tag, attrs, html) {
  const node = document.createElement(tag);
  if (attrs) for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (html !== undefined) node.innerHTML = html;
  return node;
}

/* 结果显示在下方「检测结果」区域；清空时恢复占位提示 */
/* 「检测结果」区域：按回答记录保存结果，顶部的标签可在同一条回答的不同方法结果间切换。
   切换回答 → 展示该回答的结果集（没有则占位提示）；同一方法重跑 → 覆盖旧结果。 */
function renderResultsPanel() {
  const tabs = $("rd-result-tabs");
  const box = $("rd-result");
  const empty = $("rd-result-empty");
  const target = currentTarget();
  const list = target ? (state.resultsByRecord[target.id] || []) : [];
  tabs.innerHTML = "";
  if (!target || !list.length) {
    tabs.hidden = true;
    box.style.display = "none";
    box.innerHTML = "";
    empty.style.display = "";
    empty.textContent = target ? t("live.result.empty_target") : t("live.result.empty");
    return;
  }
  const idx = state.activeResultIdx[target.id];
  const active = (typeof idx === "number" && idx >= 0 && idx < list.length) ? idx : list.length - 1;
  state.activeResultIdx[target.id] = active;
  list.forEach((item, i) => {
    const pill = el2("button", { class: "rd-result-tab" + (i === active ? " is-active" : "") }, esc(item.title));
    pill.addEventListener("click", () => { state.activeResultIdx[target.id] = i; renderResultsPanel(); });
    tabs.append(pill);
  });
  tabs.hidden = false;
  empty.style.display = "none";
  box.style.display = "";
  box.innerHTML = `<div class="rd-result-card">${list[active].html}</div>`;
}

function showResult(html, title) {
  const target = currentTarget();
  if (!target) return;
  const list = (state.resultsByRecord[target.id] ||= []);
  const item = { title: title || t("live.result.title"), html };
  const existing = list.findIndex((it) => it.title === item.title);
  if (existing >= 0) list[existing] = item; // 同一方法重跑覆盖旧结果
  else list.push(item);
  state.activeResultIdx[target.id] = list.indexOf(item);
  renderResultsPanel();
}
function showError(message) {
  // 运行错误即时显示，不写入结果列表
  renderResultsPanel();
  const box = $("rd-result");
  box.style.display = "";
  box.innerHTML = `<div class="rd-result-card"><div class="rd-error">${esc(message)}</div></div>`;
}

async function api(action, payload) {
  const response = await apiFetch(`api/real/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload || {}),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}

/* detect / mitigate 是分钟级调用：转后台任务并轮询结果，而不是让单个请求一直挂着
   （hub 反代的单请求超时会把它误报成「chapter-server-not-running」）。 */
const JOB_POLL_MS = 1500;
async function runJob(action, payload, onStatus = null, onLog = null) {
  const started = await api(action, { ...payload, async: true });
  let seen = 0; // 已写入日志框的行数：任务记录只增不减，按游标取新增部分
  for (;;) {
    await new Promise((resolve) => setTimeout(resolve, JOB_POLL_MS));
    const job = await api("job", { id: started.id });
    if (job.state === "done") return job.result;
    // worker 的最新阶段（正在加载模型…）与到目前为止的运行日志随轮询带回，页面据此更新状态条与日志框
    if (job.state === "running") {
      if (onStatus && job.status) onStatus(job.status);
      if (onLog && Array.isArray(job.log)) {
        for (const entry of job.log.slice(seen)) onLog(entry);
        seen = job.log.length;
      }
    }
    // error 带后端原文（与同步接口的 data.error 一致）；cancelled = 页面点了「停止实验」
    if (job.state === "cancelled") throw Object.assign(new Error(job.error || ""), { stopped: true });
    if (job.state !== "running") {
      throw new Error(job.error || tf("live.run.failed_state", { state: job.state }));
    }
  }
}

/* ---------------- 模型与辅助模型 ----------------
   模型/辅助模型来源由页内「环境设置」卡片配置（ENV_CARD.md；hub 嵌入时初始值
   复制自公共参数），首次真实调用时自动懒加载。卡片不按当前方法锁定辅助模型
   输入框：使用流程是先「校验模型」、再生成回答、最后才选方法。 */
function toast(message) {
  const node = el2("div", { class: "rd-toast" }, esc(message));
  document.body.append(node);
  setTimeout(() => node.remove(), 2400);
}

/* ---------------- 运行日志（06 面板） ----------------
   默认收起的折叠栏：任何真实调用开始时清空并自动展开，标题行显示状态、计时和「停止实验」；
   正文逐行显示 worker 发来的日志块 {"log": {"stage", "text", "t", "row"?}}（时间 + 阶段标签 + 内容）。
   带 row 的日志就地更新同一行（抽样：先占「样本 i」一行，生成完成后换成样本正文）。
   最新阶段（"正在加载模型…"）显示为末尾一条带转圈的临时行，运行结束即移除。 */
const LOG_STAGES = ["model", "aux", "judge", "sample", "generate", "detect", "mitigate", "fit", "submit", "done", "error", "stop"];
const runlog = { timer: null, startedAt: 0, stopped: false, rows: new Map(), liveRow: null, aborter: null, seen: 0 };

function logScroll() {
  const list = $("rd-runlog-list");
  if (list) list.scrollTop = list.scrollHeight;
}
function logStageLabel(stage) {
  return LOG_STAGES.includes(stage) ? t(`live.log.stage.${stage}`) : stage;
}
function appendLog(entry) {
  if (!entry || typeof entry !== "object") return;
  const list = $("rd-runlog-list");
  const stage = String(entry.stage || "");
  let row = entry.row ? runlog.rows.get(entry.row) : null;
  if (!row) {
    row = el2("li", { class: "rd-log-row" });
    row.append(
      el2("span", { class: "rd-log-time" }, esc(`${Number(entry.t || 0).toFixed(1)}s`)),
      // 抽样行的标签带序号：「样本 3」
      el2("span", { class: `rd-log-chip rd-log-${stage}` },
        esc(logStageLabel(stage) + (stage === "sample" && /^sample-\d+$/.test(entry.row || "") ? ` ${entry.row.slice(7)}` : ""))),
      el2("span", { class: "rd-log-msg" }, esc(entry.text)),
    );
    if (entry.row) runlog.rows.set(entry.row, row);
    if (runlog.liveRow) list.insertBefore(row, runlog.liveRow);
    else list.append(row);
  } else {
    row.querySelector(".rd-log-msg").textContent = String(entry.text ?? "");
  }
  logScroll();
}
/* 页面自己产生的日志行（提交 / 完成摘要 / 错误）：时间按本次运行起点算 */
function logLocal(stage, text, extra = {}) {
  appendLog({ stage, text, t: (Date.now() - runlog.startedAt) / 1000, ...extra });
}
/* 最新阶段：末尾一条带转圈的临时行 */
function logLive(text) {
  let row = runlog.liveRow;
  if (!row) {
    row = el2("li", { class: "rd-log-row rd-log-live" });
    row.innerHTML = '<span class="rd-log-time"></span><span class="rd-log-msg"></span>';
    $("rd-runlog-list").append(row);
    runlog.liveRow = row;
  }
  row.querySelector(".rd-log-msg").textContent = text;
  logScroll();
}
function logState(state) {
  const node = $("rd-runlog-state");
  node.hidden = false;
  node.className = `rd-runlog-state is-${state}`;
  node.textContent = t(`live.log.state.${state}`);
}
function logStart() {
  clearInterval(runlog.timer);
  runlog.rows.clear();
  runlog.liveRow = null;
  runlog.stopped = false;
  runlog.seen = 0;
  runlog.aborter = new AbortController();
  $("rd-runlog-list").replaceChildren();
  const panel = $("rd-runlog");
  panel.open = true;
  logState("running");
  $("rd-runlog-elapsed").hidden = false;
  const stop = $("rd-runlog-stop");
  stop.hidden = false;
  stop.disabled = false;
  stop.textContent = t("live.log.stop");
  runlog.startedAt = Date.now();
  const paint = () => {
    const text = `${Math.floor((Date.now() - runlog.startedAt) / 1000)}s`;
    $("rd-runlog-elapsed").textContent = text;
    if (runlog.liveRow) runlog.liveRow.querySelector(".rd-log-time").textContent =
      `${((Date.now() - runlog.startedAt) / 1000).toFixed(1)}s`;
  };
  paint();
  runlog.timer = setInterval(paint, 250);
  // worker 进程启动、导入依赖的十几秒里服务端发不出任何东西：先自己记一行
  logLocal("submit", t("live.log.queued"));
  logLive(t("live.phase.loading"));
}
/* state ∈ done / error / cancelled */
function logFinish(state, message = "") {
  clearInterval(runlog.timer);
  runlog.timer = null;
  if (runlog.liveRow) { runlog.liveRow.remove(); runlog.liveRow = null; }
  $("rd-runlog-elapsed").hidden = true;
  $("rd-runlog-stop").hidden = true;
  if (state === "cancelled") logLocal("stop", t("live.log.stopped"));
  else if (state === "error") logLocal("error", message);
  logState(state);
}
/* 「停止实验」：让服务端杀掉 worker（并取消排队中的请求），再中断本地的流式请求 */
async function logStop() {
  if (runlog.stopped) return;
  runlog.stopped = true;
  const stop = $("rd-runlog-stop");
  stop.disabled = true;
  stop.textContent = t("live.log.stopping");
  logState("stopping");
  if (runlog.liveRow) runlog.liveRow.querySelector(".rd-log-msg").textContent = t("live.log.stopping");
  try { await api("stop_run", {}); } catch { /* 服务端杀进程失败时，断开流也会触发服务端清理 */ }
  runlog.aborter?.abort();
}
/* 失败是不是「停止实验」造成的：点过停止之后的任何失败（流被中断、后端回的「实验已停止」）都按主动取消处理 */
function stoppedRun() {
  return runlog.stopped;
}
$("rd-runlog-stop").addEventListener("click", async (event) => {
  event.preventDefault(); // 标题栏整行可折叠：按钮点击不能顺带收起面板
  event.stopPropagation();
  await logStop();
});

/* ---------------- 生成（对话式） ---------------- */
async function generate() {
  if (state.busy) return;
  const prompt = $("rd-prompt").value.trim();
  if (!prompt) return toast(t("live.toast.prompt"));
  addUserMsg(prompt);
  const bubble = beginAssistantMsg();
  setBusy(true);
  logStart();
  let acc = "";
  try {
    const response = await apiFetch("api/real/generate_stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt, max_new_tokens: parseInt($("rd-max-tokens").value || "512", 10) }),
      signal: runlog.aborter.signal,
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "", final = null;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const chunk = JSON.parse(line);
        if (chunk.error) throw new Error(chunk.error);
        // 阶段提示排在首个 token 之前；第一个 token 到了就由正文接管气泡。日志块进运行日志框
        if (chunk.status) { showPhase(bubble, phaseText(chunk.status)); logLive(phaseText(chunk.status)); }
        if (chunk.log) appendLog(chunk.log);
        if (chunk.token !== undefined) {
          acc += chunk.token;
          bubble.textContent = acc;
          $("rd-msglist").scrollTop = $("rd-msglist").scrollHeight; // 回答区滚动
        }
        if (chunk.done) final = chunk;
      }
    }
    if (!final) throw new Error(t("live.err.stream"));
    bubble.innerHTML =
      `${esc(final.response)}<div class="rd-note">${esc(tf("live.note.tokens", { tokens: final.num_tokens, seconds: final.latency_seconds }))}</div>`;
    commitAssistantAnswer(bubble, { prompt, response: final.response, num_tokens: final.num_tokens, latency_seconds: final.latency_seconds });
    logFinish("done");
  } catch (err) {
    if (stoppedRun(err)) {
      bubble.innerHTML = `<span class="rd-phase">${esc(t("live.log.stopped"))}</span>`;
      logFinish("cancelled");
    } else {
      bubble.innerHTML = `<span style="color:#c0392b">${esc(tf("live.generate.failed", { message: err.message }))}</span>`;
      logFinish("error", err.message);
    }
  } finally {
    setBusy(false);
  }
}

/* ---------------- 抽样（黑盒 / 表征分析统一） ---------------- */
function samplingMode() {
  if (state.tab === "blackbox") {
    // 这三个方法不需要用户先抽样：P(True) 由后端自动做头脑风暴，FActScore 用证据库，
    // CoVe 检测器自己生成验证问题；其余一致性方法仍要求独立采样。
    // CoVe 检测器自己生成验证问题，LLM 评审直接判定已有回答；其余一致性方法仍要求独立采样
    if (["p_true", "factscore", "cove_detector", "llm_judge"].includes(state.method)) return null;
    return "text";
  }
  if (state.tab === "whitebox" && (state.method === "eigenscore" || state.method === "effective_rank")) return "hidden";
  return null;
}
function updateSamplingCard() {
  const mode = samplingMode();
  $("rd-sampling").style.display = mode ? "" : "none";
  $("rd-layer-wrap").style.display = mode === "hidden" ? "" : "none";
}

async function sample() {
  if (state.busy) return;
  // 抽样针对「当前检测目标」的提问进行（未生成回答时退回输入框内容），保证样本与回答配套
  const target = currentTarget();
  const prompt = (target ? target.prompt : "") || $("rd-prompt").value.trim();
  if (!prompt) return toast(t("live.toast.prompt"));
  state.samplesPrompt = prompt;
  const mode = samplingMode();
  if (!mode) return;
  const hiddenLayer = $("rd-hidden-layer")?.value || "last";
  setBusy(true);
  logStart();
  const requested = parseInt($("rd-num-samples").value || "5", 10);
  // 样本文本按到达顺序留在内存：不从日志框的文字里反解（界面文字的语言可切换）
  const streamed = [];
  try {
    const response = await apiFetch("api/real/sample_stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mode, prompt,
        n: requested,
        layer: selectedHiddenLayer(),
        max_new_tokens: parseInt($("rd-max-tokens").value || (mode === "hidden" ? "512" : "64"), 10),
      }),
      signal: runlog.aborter.signal,
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "", final = null;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const chunk = JSON.parse(line);
        if (chunk.error) throw new Error(chunk.error);
        // 样本正文由 worker 的日志块带 row 逐条写进运行日志框；这里只更新阶段行与内存状态
        if (chunk.status) logLive(phaseText(chunk.status));
        if (chunk.log) appendLog(chunk.log);
        if (chunk.sample_index !== undefined) streamed[chunk.sample_index] = chunk.text;
        if (chunk.done) final = chunk;
      }
    }
    if (!final) throw new Error(t("live.err.sample_stream"));
    if (mode === "hidden") {
      state.hiddenSampleKey = final.sample_key || null;
      state.hiddenSampleLayer = hiddenLayer;
      state.samples = null;
    } else {
      state.samples = final.texts || streamed.filter(Boolean);
      state.hiddenSampleKey = null;
      state.hiddenSampleLayer = null;
    }
    logFinish("done");
  } catch (err) {
    const stopped = stoppedRun(err);
    if (mode === "hidden") { state.hiddenSampleKey = null; state.hiddenSampleLayer = null; }
    else state.samples = null;
    if (stopped) logFinish("cancelled");
    else {
      logFinish("error", tf("live.sample.failed", { message: err.message }));
      toast(tf("live.sample.failed", { message: err.message }));
    }
  } finally { setBusy(false); }
}
/* ---------------- 方法与参数 ---------------- */
/* 方法列表：三个大类为可折叠分组（同越狱攻击工具包），展开即切换大类（手风琴），
   组内保留教材小分类；未选方法时在列表末尾提示。 */
function renderMethods() {
  const tab = TABS[state.tab];
  const box = $("rd-methods");
  box.innerHTML = "";
  if (!state.method || !tab.methods[state.method] || tab.methods[state.method].disabled) state.method = null;
  Object.keys(TABS).forEach((key, i) => {
    const cat = TABS[key];
    const details = el2("details", { class: "rd-cat" });
    details.addEventListener("click", (event) => {
      if (state.busy) event.preventDefault();
    });
    // 刷新/初次打开默认全部收起；用户展开过大类后，重渲染时保持当前大类展开
    const expanded = key === state.tab && state.catExpanded;
    if (expanded) details.open = true;
    // 收起选中态(同预设面板)：标题主行换成「大类 · 方法名」，副行小字标注小分类，计数隐藏
    const selGroup = state.method ? cat.groups.find((g) => g.keys.includes(state.method)) : null;
    const collapsedSel = Boolean(selGroup) && !expanded;
    const labelMain = collapsedSel ? `${tabTitle(key)} · ${methodTitle(key, state.method)}` : tabTitle(key);
    details.append(el2("summary", {},
      `<span class="rd-cat-label">` +
        `<span class="rd-cat-label-main">${esc(labelMain)}</span>` +
        (collapsedSel ? `<span class="rd-cat-label-sub">${esc(t(selGroup.titleKey))}</span>` : "") +
      `</span>` +
      (collapsedSel ? "" : `<span class="rd-cat-count">${Object.keys(cat.methods).length}</span>`) +
      `<svg viewBox="0 0 20 20" aria-hidden="true"><path d="m7 5 5 5-5 5"/></svg>`));
    const body = el2("div", { class: "rd-cat-body" });
    if (!collapsedSel) {
      for (const group of cat.groups) {
        body.append(el2("p", { class: "rd-group-title" }, esc(t(group.titleKey))));
        for (const mkey of group.keys) body.append(methodNode(mkey, cat, key));
        // 论文链接收在所选方法所属小分类的末尾
        if (group.keys.includes(state.method)) body.append(paperLinkNode());
      }
    }
    details.append(body);
    details.classList.toggle("has-selection", Boolean(selGroup));
    details.addEventListener("toggle", () => {
      if (!details.open) {
        // 手动收起：重渲染以同步标题行换名，并保持全部收起
        if (state.catExpanded) { state.catExpanded = false; renderMethods(); }
        return;
      }
      // 编程式设置 open(重渲染时保持当前大类展开)也会触发 toggle：
      // 此时状态已一致,不能再渲染,否则无限循环
      const wasExpanded = state.catExpanded && state.tab === key;
      state.catExpanded = true;
      if (state.tab !== key) switchTab(key); // 展开即切换大类（手风琴）
      else if (!wasExpanded) renderMethods(); // 展开收起选中态的大类：重渲染以填回方法列表、复位标题
    });
    box.append(details);
    // 收起选中态：教材链接插在大类之后，显示在高亮标题框与分割线之间
    if (collapsedSel) {
      const link = paperLinkNode();
      if (link.nodeType === Node.ELEMENT_NODE) {
        link.classList.add("rd-paper-link-inline");
        details.after(link);
      }
    }
  });
}

/* 单个方法条目：选中高亮，超出当前模型能力的方法置灰 */
function methodNode(mkey, cat, tabKey) {
  const spec = cat.methods[mkey];
  const node = document.createElement("div");
  node.className = "rd-method" + (state.method === mkey ? " selected" : "") + (spec.disabled ? " disabled" : "");
  node.innerHTML = esc(methodTitle(tabKey, mkey)) +
    (spec.disabled ? `<span class="rd-sub">${esc(spec.disabled)}</span>` : "");
  node.addEventListener("click", () => {
    if (state.busy) return;
    if (spec.disabled) { toast(spec.disabled); return; }
    state.method = mkey;
    state.catExpanded = false; // 选中即收起：标题行换成「大类 · 方法名」
    renderMethods(); renderParams(); updateSamplingCard();
  });
  return node;
}

/* 论文/教材链接：跟随选中方法条目下方，悬停可看论文全称 */
function paperLinkNode() {
  const ref = REFERENCES.methods[REF_KEYS[`${state.tab}.${state.method}`]];
  if (!ref) return document.createDocumentFragment();
  const link = el2("a", { class: "rd-paper-link", target: "_blank", rel: "noopener" },
    esc(tf("live.ref.link", { section: [ref.section, ref.label].filter(Boolean).join(" ") })));
  link.href = `${REFERENCES.base_url}${ref.anchor ? `#${ref.anchor}` : ""}`;
  link.title = ref.paper || "";
  return link;
}

/* 上下文卡（提示词输入框上方）：缓解大类下显示；CAD 依赖上下文做对比解码，
   选中 CAD 时卡片高亮并提示必填，其余方法可留空。 */
function updateContextCard() {
  const card = $("rd-context-card");
  const hint = $("rd-context-hint");
  card.style.display = state.tab === "mitigation" ? "" : "none";
  const isCad = state.tab === "mitigation" && state.method === "cad";
  card.classList.toggle("rd-context-needed", isCad);
  hint.textContent = isCad ? t("live.context.hint_cad") : t("live.context.hint");
}

/* 单个参数字段：默认值不填入，仅以灰色「幽灵文本」占位，点击控件即把默认值填入
   （再由用户随意修改）；select 仍以「（默认 x）」空选项表达后端默认。 */
/* 「模型来源」参数（如 LLM 评审的评审模型）：仿环境设置卡片的主模型——本地路径 /
   HuggingFace 仓库二选一，本地路径带「已检测本地模型」下拉。对外仍是一个 .value 为
   「路径或仓库 ID」的输入控件，参数收集、必填校验与上送都和其他文本参数一致。
   来源与两种输入值按参数名记在会话内存里，切换方法再切回时不丢。 */
const _modelEntries = {};
function modelEntryFromString(raw) {
  const text = String(raw || "").trim();
  // 留空默认选「本地路径」；已存的值按写法判断：绝对 / 相对路径 → 本地，org/name → HF 仓库
  const local = !text || text.startsWith("/") || text.startsWith("./") || text.startsWith("~") || text.startsWith("models/");
  return local ? { source: "local_path", path: text, repo: "" } : { source: "hf", path: "", repo: text };
}
function buildModelField(key, p, id, stored) {
  const wrap = document.createElement("div");
  wrap.className = "field";
  const label = document.createElement("label");
  label.className = "field-label";
  label.htmlFor = id;
  label.textContent = paramLabel(p);
  wrap.append(label);

  const entry = _modelEntries[key] ? { ..._modelEntries[key] } : modelEntryFromString(stored[key]);
  _modelEntries[key] = entry;
  const radio = document.createElement("div");
  radio.className = "ec-radio";
  const fields = document.createElement("div");
  let input = null;
  const remember = () => {
    if (entry.source === "hf") entry.repo = input.value;
    else entry.path = input.value;
    _modelEntries[key] = entry;
  };
  const renderInput = () => {
    fields.innerHTML = "";
    input = document.createElement("input");
    input.type = "text";
    input.id = id;
    input.addEventListener("input", remember);
    input.addEventListener("change", remember); // 下拉选中走 change
    const caption = document.createElement("span");
    const field = document.createElement("label");
    field.className = "ec-field";
    let control = input;
    if (entry.source === "local_path") {
      caption.textContent = t("envcard.field.path");
      input.placeholder = t("envcard.field.path_placeholder");
      input.value = entry.path;
      const models = window.EnvCard ? EnvCard.localModels() : [];
      if (models.length) {
        const combo = document.createElement("div");
        combo.className = "ec-combo";
        const arrow = document.createElement("span");
        arrow.className = "ec-combo-arrow";
        arrow.title = t("envcard.combo.show");
        arrow.textContent = "▾";
        combo.append(input, arrow);
        EnvCard.attachCombo(input, arrow);
        control = combo;
      }
    } else {
      caption.textContent = t("envcard.field.repo");
      input.placeholder = "org/model-name";
      input.value = entry.repo;
    }
    field.append(caption, control);
    fields.append(field);
  };
  for (const [source, labelKey] of [["local_path", "envcard.source.local_path"], ["hf", "envcard.source.hf"]]) {
    const option = document.createElement("label");
    const button = document.createElement("input");
    button.type = "radio";
    button.name = `${id}-source`;
    button.value = source;
    button.checked = entry.source === source;
    button.addEventListener("change", () => {
      if (button.checked) entry.source = source; // 两种来源各自的值保留，切回时不丢
      renderInput();
      updateRunButton();
    });
    option.append(button, document.createTextNode(t(labelKey)));
    radio.append(option);
  }
  renderInput();
  wrap.append(radio, fields);
  return wrap;
}

function buildField(key, p, id, stored) {
  if (p.type === "model") return buildModelField(key, p, id, stored);
  const value = stored[key] !== undefined && stored[key] !== "" ? String(stored[key]) : "";
  const wrap = document.createElement("div");
  wrap.className = "field" + (p.type === "text" ? "" : " field-num");
  const label = document.createElement("label");
  label.className = "field-label";
  label.htmlFor = id;
  label.textContent = paramLabel(p);
  wrap.append(label);

  const ctl = document.createElement("span");
  ctl.className = "field-ctl";
  let control;
  if (p.type === "select") {
    control = document.createElement("select");
    const defOption = document.createElement("option");
    defOption.value = "";
    defOption.textContent = tf("live.param.default_option", { value: p.def });
    defOption.selected = value === "";
    control.append(defOption);
    for (const option of p.options || []) {
      const node = document.createElement("option");
      node.value = option;
      node.textContent = option;
      node.selected = value === option;
      control.append(node);
    }
  } else if (p.type === "text") {
    control = document.createElement("textarea");
    control.rows = p.rows || 2;
    control.value = value;
  } else {
    control = document.createElement("input");
    control.type = "number";
    control.step = p.type === "int" ? "1" : "0.05";
    control.value = value;
  }
  control.id = id;
  ctl.append(control);

  const def = p.def === undefined || p.def === null ? "" : String(p.def);
  if (p.type !== "select") attachGhostDefault(control, ctl, def, true);
  wrap.append(ctl);
  return wrap;
}

/* 给控件挂一层「幽灵默认值」：空且未聚焦时显示灰色默认文本，不写进控件（上送时仍按
   "用户未填"处理）。fill=true（参数框）：点击即聚焦并把默认值填入控件，之后用户可随意改；
   fill=false（「上下文」框）：灰字只是示例文案而非默认值，聚焦后绝不能自动填入，
   改为可拖选 / 双击全选复制，聚焦后交给原生 placeholder 继续提示。 */
function attachGhostDefault(control, ctl, def, fill) {
  if (!def || control.dataset.ghost === "1") return;
  control.dataset.ghost = "1";
  const ghost = document.createElement("span");
  ghost.className = "field-ghost";
  ghost.setAttribute("aria-hidden", "true");
  ghost.textContent = def;
  const sync = () => {
    const empty = control.value === "";
    const focused = document.activeElement === control;
    ghost.hidden = !(empty && !focused);
    if (fill) control.removeAttribute("placeholder");
    else if (empty && focused) control.placeholder = def;
    else control.removeAttribute("placeholder");
  };
  control.addEventListener("focus", () => {
    if (fill && control.value === "") {
      control.value = def;
      control.dispatchEvent(new Event("input", { bubbles: true }));
    }
    sync();
  });
  control.addEventListener("blur", sync);
  control.addEventListener("input", sync);
  let focusTimer = 0;
  // 单击灰字：fill 模式立即聚焦（随即填入默认值）；否则延后一个双击窗口再聚焦，
  // 避免第一下点击就把灰字藏起来、第二下落空。拖选出的非空选区不抢焦点，保留供复制
  ghost.addEventListener("click", (event) => {
    event.preventDefault();
    if (String(window.getSelection()?.toString() || "").length > 0) return;
    clearTimeout(focusTimer);
    focusTimer = window.setTimeout(() => control.focus(), fill ? 0 : 220);
  });
  // 双击直接全选默认值且不聚焦控件，随后 Ctrl+C 即可复制（仅示例文案模式）
  ghost.addEventListener("mousedown", (event) => {
    if (fill || event.detail < 2) return;
    event.preventDefault();
    clearTimeout(focusTimer);
    const range = document.createRange();
    range.selectNodeContents(ghost);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
  });
  sync();
  ctl.append(ghost);
}

/* 抽样卡里的静态字段（抽样数量 / 隐藏层）同样带灰色默认值：包一层定位容器后复用同一套
   幽灵默认值，保证全站默认值的选中行为一致。 */
function upgradeStaticDefaults() {
  const upgrade = (control, def) => {
    if (!def || !def.trim() || control.dataset.ghost === "1") return;
    control.removeAttribute("placeholder");
    let ctl = control.parentElement;
    if (!ctl || !ctl.classList.contains("field-ctl")) {
      ctl = document.createElement("span");
      ctl.className = "field-ctl";
      control.replaceWith(ctl);
      ctl.append(control);
    }
    attachGhostDefault(control, ctl, def, true);
  };
  document.querySelectorAll(".rd-panel-params input[placeholder], .rd-panel-params textarea[placeholder]")
    .forEach((control) => upgrade(control, control.getAttribute("placeholder") || ""));
  // 「上下文」框的提示文案来自语言包（data-text-placeholder），而语言包要等 DOM 就绪才写入，
  // 晚于这里的初始化：直接取翻译文本，并去掉该属性，免得稍后原生 placeholder 再被写回来
  // 与幽灵文本重叠。
  const context = $("rd-context");
  if (context && context.hasAttribute("data-text-placeholder")) {
    const def = t(context.getAttribute("data-text-placeholder"));
    context.removeAttribute("data-text-placeholder");
    // 示例文案不是默认值：聚焦不自动填入，只保持灰字可选中复制
    let ctl = context.parentElement;
    if (!ctl || !ctl.classList.contains("field-ctl")) {
      ctl = document.createElement("span");
      ctl.className = "field-ctl";
      context.replaceWith(ctl);
      ctl.append(context);
    }
    attachGhostDefault(context, ctl, def, false);
  }
}

/* 参数值的会话内记忆（不落 localStorage）：同一页面里切换方法/标签再切回来时不丢，
   但刷新页面或重启服务后一律清空，参数框只显示可选中的灰色默认值。
   kind 为 params2（运行参数）或 fitparams（拟合参数）；传 values 时按 key 合并写入，
   省略时返回该方法的已记值副本。 */
const _paramMemory = {};
function paramMemory(kind, tab, method, values) {
  const key = `rd.${kind}.${tab}.${method}`;
  if (values === undefined) return _paramMemory[key] || {};
  _paramMemory[key] = { ...(_paramMemory[key] || {}), ...values };
  return _paramMemory[key];
}

function renderParams() {
  const tab = TABS[state.tab];
  const box = $("rd-params");
  const panel = box.closest(".rd-panel-params");
  box.innerHTML = "";
  updateContextCard();
  $("rd-btn-run").textContent = runLabel(state.tab);
  if (!state.method) {
    // 未选方法：参数面板留空，解锁引导语移至 ② 运行按钮下方的提示行
    panel.classList.add("rd-params-empty");
    box.innerHTML = "";
    updateRunButton();
    return;
  }
  const spec = tab.methods[state.method];
  const stored = { ...paramMemory(`params2`, state.tab, state.method) };
  const storedFit = { ...paramMemory(`fitparams`, state.tab, state.method) };
  const needsSampling = !!samplingMode();
  const params = spec.params || {};
  const fitParams = spec.fitParams || null;
  if (!Object.keys(params).length && !fitParams) {
    // 无方法参数：需抽样时上方已展示抽样参数（此处留空），否则居中一行提示
    if (needsSampling) panel.classList.remove("rd-params-empty");
    else {
      panel.classList.add("rd-params-empty");
      box.innerHTML = `<p class="rd-hint">${esc(t("live.params.none"))}</p>`;
    }
    updateRunButton();
    return;
  }
  panel.classList.remove("rd-params-empty");
  if (fitParams) {
    box.append(el2("div", { class: "rd-fit-head" }, `<b>${esc(t("live.fit.title"))}</b>`));
    for (const [key, p] of Object.entries(fitParams)) {
      box.append(buildField(key, p, `rd-fit-${key}`, storedFit));
    }
    const fitBtn = el2("button", { class: "rd-btn rd-dark rd-btn-fit", id: "rd-btn-fit", type: "button" }, esc(t("live.fit.button")));
    fitBtn.disabled = state.busy;
    fitBtn.addEventListener("click", fitProbe);
    box.append(fitBtn);
    box.append(el2("div", { class: "rd-fit-divider" }, esc(t("live.fit.divider"))));
  }
  for (const [key, p] of Object.entries(params)) {
    // 默认值不直接填入，仅作灰色占位提示；只有用户此前真正填写过的值才回填
    const id = `rd-p-${key}`;
    const wrap = buildField(key, p, id, stored);
    wrap.querySelector(`#${id}`).addEventListener("input", updateRunButton);
    wrap.querySelector(`#${id}`).addEventListener("change", updateRunButton); // 模型来源下拉选中
    box.append(wrap);
  }
  updateRunButton();
}

/* 隐状态层选择：语义选项 → 后端索引（-999 表示“按模型层数自动取中间层”） */
const HIDDEN_LAYER_VALUES = { last: -1, second_last: -2, middle: -999 };
function selectedHiddenLayer() {
  const value = $("rd-hidden-layer")?.value || "last";
  return HIDDEN_LAYER_VALUES[value] ?? parseInt(value, 10);
}

/* 当前方法的抽样是否已完成（产出过可用样本） */
function samplingDone() {
  const mode = samplingMode();
  const target = currentTarget();
  if (mode && (!target || state.samplesPrompt !== target.prompt)) return false;
  if (mode === "text") return Array.isArray(state.samples) && state.samples.length > 0;
  if (mode === "hidden") {
    const layer = $("rd-hidden-layer")?.value || "last";
    return !!state.hiddenSampleKey && state.hiddenSampleLayer === layer;
  }
  return true;
}

/* 数值参数是否未填全（默认值仅作占位提示，文本参数如产物路径可选；下拉框留空即
   「（默认 x）」由后端取默认，同样不算未填；模型来源参数的必填提示见 updateRunHint / run） */
function paramsMissing() {
  const params = TABS[state.tab].methods[state.method]?.params || {};
  return Object.entries(params).some(([key, p]) =>
    !["text", "select", "model"].includes(p.type) && String($(`rd-p-${key}`)?.value ?? "").trim() === "");
}

/* 「开始检测 / 缓解」解锁条件：已选方法 + 需要抽样的方法完成抽样 + 数值参数全部填写。 */
function updateRunButton() {
  const btn = $("rd-btn-run");
  if (state.busy || !currentTarget()) { btn.disabled = true; updateRunHint(); return; }
  if (!state.method) { btn.disabled = true; updateRunHint(); return; }
  if (!samplingDone()) { btn.disabled = true; updateRunHint(); return; }
  btn.disabled = paramsMissing();
  updateRunHint();
}

/* 运行按钮下方的提示行：按当前阻塞原因给出引导（未发提示词 → 未选方法 →
   需先抽样 → 参数未填全）；全部就绪后才显示目标回答说明。 */
function updateRunHint() {
  const hint = $("rd-run-hint");
  const target = currentTarget();
  if (!target) {
    hint.textContent = t("live.hint.no_target");
  } else if (!state.method) {
    hint.textContent = t("live.hint.no_method");
  } else if (!samplingDone()) {
    hint.textContent = t("live.hint.need_sampling");
  } else if (paramsMissing()) {
    hint.textContent = t("live.hint.need_params");
  } else if (state.tab === "blackbox" && state.method === "llm_judge" && String($("rd-p-judge_model")?.value ?? "").trim() === "") {
    hint.textContent = t("live.hint.judge_model");
  } else if (state.tab === "mitigation" && state.method === "iti" && String($("rd-p-probe")?.value ?? "").trim() === "") {
    hint.textContent = t("live.hint.iti_probe");
  } else if (state.targetId) {
    hint.textContent = tf("live.hint.picked", { n: state.records.indexOf(target) + 1 });
  } else {
    hint.textContent = tf("live.hint.latest", { n: state.records.length });
  }
}

function collectParams() {
  const tab = TABS[state.tab];
  if (!state.method) return null;
  const params = {};
  for (const [key, p] of Object.entries((tab.methods[state.method].params || {}))) {
    const node = $(`rd-p-${key}`);
    if (!node) continue;
    const raw = node.value.trim();
    if (raw === "") continue; // 未填写的参数不回传、不落库，由后端自行取默认值
    params[key] = p.type === "int" ? parseInt(raw, 10)
      : p.type === "float" ? parseFloat(raw) : raw;
  }
  paramMemory(`params2`, state.tab, state.method, params);
  return params;
}

/* 拟合专属参数（rd-fit-*）：与缓解参数分开收集，只随「拟合 probe」上送 */
function collectFitParams() {
  const spec = TABS[state.tab].methods[state.method];
  const fitParams = spec?.fitParams || {};
  const params = {};
  for (const [key, p] of Object.entries(fitParams)) {
    const node = $(`rd-fit-${key}`);
    if (!node) continue;
    const raw = node.value.trim();
    if (raw === "") continue; // 空值不回传，由后端取默认（如题数上限=全部）
    params[key] = p.type === "int" ? parseInt(raw, 10)
      : p.type === "float" ? parseFloat(raw) : raw;
  }
  paramMemory(`fitparams`, state.tab, state.method, params);
  return params;
}

/* ---------------- ITI probe 拟合 ----------------
   参数卡「拟合 probe」→ POST api/real/fit_iti_stream（NDJSON），
   日志逐行写入「运行日志」框，完成后自动回填 probe 路径。 */
async function fitProbe() {
  if (state.busy) return;
  const fit = collectFitParams();
  const probe = $("rd-p-probe")?.value.trim() || "";
  const topK = $("rd-p-top_k")?.value.trim() || "";
  const alpha = $("rd-p-alpha")?.value.trim() || "";
  if (!fit.dataset_path) return toast(t("live.fit.need_dataset"));
  if (!probe) return toast(t("live.fit.need_probe"));
  setBusy(true);
  const fitBtn = $("rd-btn-fit");
  if (fitBtn) fitBtn.disabled = true;
  state.fitting = true;
  logStart();
  let ok = false;
  try {
    const response = await apiFetch("api/real/fit_iti_stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...fit, probe, top_k: topK, alpha }),
      signal: runlog.aborter.signal,
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "", final = null;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const chunk = JSON.parse(line);
        if (chunk.error) throw new Error(chunk.error);
        if (chunk.log) appendLog(chunk.log);
        if (chunk.status) logLive(phaseText(chunk.status));
        if (chunk.done) final = chunk;
      }
    }
    if (!final) throw new Error(t("live.fit.err_stream"));
    logLocal("done", tf("live.fit.saved", {
      path: final.artifact_path, heads: final.heads, top_k: final.top_k,
      accuracy: final.best_accuracy, seconds: final.latency_seconds,
    }));
    const probeInput = $("rd-p-probe");
    if (probeInput && final.artifact_path) {
      probeInput.value = final.artifact_path;
      paramMemory(`params2`, state.tab, state.method, { probe: final.artifact_path });
    }
    toast(t("live.fit.done"));
    logFinish("done");
    ok = true;
  } catch (err) {
    if (stoppedRun(err)) {
      // Ctrl+C 语义：worker 已被杀掉，显存随进程退出释放；保留日志供查看
      toast(t("live.fit.stopped_toast"));
      logFinish("cancelled");
      ok = true;
    } else {
      logFinish("error", tf("live.fit.failed", { message: err.message }));
    }
  } finally {
    setBusy(false);
    state.fitting = false;
    // 成功 / 失败 / 停止都保留日志：成败一目了然；下次运行时才被清空
    updateRunButton();
  }
}

/* ---------------- 运行 ---------------- */
/* 运行期间隐藏结果面板的占位提示（运行进度在上方运行日志框里显示；结束后由 renderResultsPanel 恢复） */
function showRunStatus() {
  $("rd-result-empty").style.display = "none";
}

async function run() {
  if (state.busy) return;
  const tab = TABS[state.tab];
  const target = currentTarget();
  if (!target) return toast(t("live.toast.send_first"));
  if (!state.method) return toast(t("live.toast.pick_method"));
  const params = collectParams();

  const needsSamples = samplingMode() === "text";
  if (state.tab === "blackbox" && needsSamples && !state.samples) {
    setBusy(false);
    const num = $("rd-num-samples").value || "5";
    return showError(tf("live.err.need_samples", { n: num }));
  }
  if (state.tab === "blackbox" && needsSamples && state.samplesPrompt !== target.prompt) {
    return showError(t("live.err.sample_mismatch"));
  }
  if (state.tab === "whitebox" && (state.method === "eigenscore" || state.method === "effective_rank")) {
    if (!state.hiddenSampleKey) {
      setBusy(false);
      return showError(t("live.err.need_hidden"));
    }
    if (state.samplesPrompt !== target.prompt) {
      return showError(t("live.err.hidden_mismatch"));
    }
  }

  setBusy(true);
  showRunStatus();
  logStart();
  // 最新阶段（正在加载模型… / 正在检测…）显示在日志框末尾的临时行；日志逐行写进日志框
  const onRunPhase = (status) => logLive(phaseText(status));
  try {
    if (state.tab === "whitebox") {
      const data = await runJob("detect", {
        task: "whitebox", method: state.method, prompt: target.prompt,
        params: { ...params, max_new_tokens: parseInt($("rd-max-tokens").value || "512", 10),
          hidden_state_layer: selectedHiddenLayer() },
        sample_key: state.hiddenSampleKey || null,
      }, onRunPhase, appendLog);
      renderDetection(data, state.tab);
      logFinish("done");
    } else if (state.tab === "blackbox") {
      // LLM 评审的评审模型写在参数面板里：未填时不发起调用
      if (state.method === "llm_judge" && !params.judge_model) {
        setBusy(false);
        return toast(t("live.toast.judge_model"));
      }
      const data = await runJob("detect", {
        task: "blackbox", method: state.method, prompt: target.prompt, response: target.response,
        samples: needsSamples ? state.samples : null, params,
      }, onRunPhase, appendLog);
      renderDetection(data, state.tab);
      logFinish("done");
    } else {
      const context = $("rd-context").value.trim();
      if (state.method === "cad" && !context) {
        setBusy(false);
        return toast(t("live.toast.cad_context"));
      }
      if (state.method === "iti" && !params.probe) {
        setBusy(false);
        return toast(t("live.toast.iti_probe"));
      }
      const data = await runJob("mitigate", {
        method: state.method, prompt: target.prompt,
        context: context || null,
        params: { ...params, max_new_tokens: parseInt($("rd-max-tokens").value || "512", 10) },
      }, onRunPhase, appendLog);
      renderMitigation(data);
      logFinish("done");
    }
  } catch (err) {
    // 「停止实验」是主动取消：不按失败显示，结果面板保持原样
    if (stoppedRun(err)) logFinish("cancelled");
    else {
      showError(tf("live.run.failed", { label: runLabel(state.tab), message: err.message }));
      logFinish("error", tf("live.run.failed", { label: runLabel(state.tab), message: err.message }));
    }
  } finally {
    setBusy(false);
  }
}

/* ---------------- 结果渲染 ---------------- */
/* 后端返回的 viz 块与预设 demo.json 同 schema，交给 preset.js 的渲染器。 */
function renderVizHtml(blocks, label) {
  if (!Array.isArray(blocks) || !blocks.length || !window.HLViz) return "";
  const holder = document.createElement("div");
  holder.className = "hl-lab rd-viz";
  if (label) {
    const caption = document.createElement("p");
    caption.className = "hl-label";
    caption.textContent = label;
    holder.append(caption);
  }
  blocks.forEach((block, index) => {
    try {
      holder.append(window.HLViz.renderBlock(block, `${block.type}-${index}`));
    } catch (err) { /* 单个块失败不影响其余结果 */ }
  });
  return holder.outerHTML;
}

/* 检测结论框：数值 → 问题/回答 → risk 公式 → 指标卡，仿预设的 verdict card。 */
function renderVerdict(verdict) {
  if (!verdict || typeof verdict !== "object") return "";
  const tone = verdict.tone === "bad" ? "bad" : "good";
  const metric = (label, value) => `<div class="hl-metric"><span class="hl-metric-label">${esc(label)}</span><strong class="hl-metric-value">${esc(value)}</strong></div>`;
  const stats = `<div class="rd-final rd-verdict-stats">
    <div><div class="big-num">${Number(verdict.score).toFixed(4)}</div><div class="big-label">${esc(t("live.det.score"))}</div></div>
    <div><div class="big-num">${Number(verdict.risk).toFixed(4)}</div><div class="big-label">${esc(t("live.det.risk"))}</div></div>
    <div><div class="big-num" style="font-size:16px">${Number(verdict.latency_seconds).toFixed(2)}s</div><div class="big-label">${esc(t("live.det.latency"))}</div></div>
  </div>`;
  const metrics = (verdict.metrics || []).map((item) => metric(item.label, item.value)).join("");
  return `<div class="hl-lab rd-verdict"><section class="hl-block tone-${tone}">
    <div class="hl-block-head">
      <p class="hl-block-title">${esc(t("live.det.verdict"))}</p>
      <span class="hl-card-verdict">${esc(verdict.verdict || "")}</span>
    </div>
    ${stats}
    <p class="hl-card-text"><b>${esc(t("live.det.question"))}</b>${esc(verdict.prompt || "—")}</p>
    <p class="hl-card-text"><b>${esc(t("live.det.answer"))}</b>${esc(verdict.response || "—")}</p>
    <p class="hl-card-formula">${esc(verdict.formula || "")}</p>
    <div class="hl-metrics">${metrics}</div>
    <p class="hl-footnote">${esc(verdict.threshold || "")}</p>
  </section></div>`;
}

function renderDetection(data, tabKey) {
  const f = data.final;
  const badge = f.is_hallucinated
    ? `<span class="rd-badge bad">${esc(t("live.det.bad_high"))}</span>`
    : `<span class="rd-badge ok">${esc(t("live.det.bad_low"))}</span>`;
  const hasVerdict = data.verdict && typeof data.verdict === "object";
  let html = hasVerdict ? renderVerdict(data.verdict) : `
    <div class="rd-final">
      <div><div class="big-num">${f.score.toFixed(4)}</div><div class="big-label">${esc(t("live.det.score"))}</div></div>
      <div><div class="big-num">${f.risk.toFixed(4)}</div><div class="big-label">${esc(t("live.det.risk"))}</div></div>
      ${badge}
      <div><div class="big-num" style="font-size:16px">${data.latency_seconds}s</div><div class="big-label">${esc(t("live.det.latency"))}</div></div>
    </div>`;
  const inter = data.intermediates || {};
  const hasViz = Array.isArray(data.viz) && data.viz.length > 0 && !!window.HLViz;
  if (hasViz) html += renderVizHtml(data.viz, t("live.det.process"));
  if (!hasViz && inter.tokens) {
    html += `<div class="rd-section-title">${esc(t("live.det.token_table"))}</div><table class="rd-table"><tr><th>#</th><th>token</th><th>log p</th><th>${esc(t("live.det.top1"))}</th></tr>`;
    inter.tokens.forEach((token, i) => {
      const lp = inter.token_logprobs[i];
      const lpText = lp == null ? "-∞" : Number(lp).toFixed(3);
      const triples = (inter.top_logprobs && inter.top_logprobs[i]) || [];
      let top = null;
      for (const triple of triples) {
        const logp = triple && triple[2];
        if (logp != null && (top === null || logp > top[2])) top = triple;
      }
      const topText = top ? `${esc(top[1])} (${top[2] == null ? "-∞" : Number(top[2]).toFixed(2)})` : "-";
      html += `<tr><td>${i + 1}</td><td>${esc(token)}</td><td>${lpText}</td><td>${topText}</td></tr>`;
    });
    html += "</table>";
  }
  if (!hasViz && inter.per_token_entropy) {
    html += `<p class="rd-note">${esc(t("live.det.mean_entropy"))}: <b>${inter.mean_entropy}</b></p>`;
  }
  if (!hasViz && inter.note) html += `<p class="rd-note">${esc(inter.note)}</p>`;
  if (!hasViz && inter.bertscore_model) html += `<p class="rd-note">BERTScore: ${esc(inter.bertscore_model)} · rescale_with_baseline=${Boolean(inter.rescale_with_baseline)}</p>`;
  if (!hasViz && inter.sentences) {
    html += `<div class="rd-section-title">${esc(t("live.det.sentence_risk"))}</div><table class="rd-table"><tr><th>${esc(t("live.det.sentence"))}</th><th>risk</th></tr>`;
    inter.sentences.forEach((sentence, i) => {
      html += `<tr><td>${esc(sentence)}</td><td>${(inter.sentence_risk[i] || 0).toFixed(4)}</td></tr>`;
    });
    html += `</table>`;
  }
  if (!hasViz && inter.effective_rank !== undefined) {
    html += `<div class="rd-section-title">${esc(t("live.det.spectrum"))}</div>
      <table class="rd-table">
        <tr><th>${esc(t("live.det.effective_rank"))}</th><td>${inter.effective_rank}</td></tr>
        <tr><th>${esc(t("live.det.spectral_entropy"))}</th><td>${inter.spectral_entropy}</td></tr>
        <tr><th>${esc(t("live.det.gram"))}</th><td>${(inter.eigenvalues_gram || []).join(", ")}</td></tr>
      </table>`;
  }
  if (!hasViz && inter.samples) {
    html += `<div class="rd-section-title">${esc(tf("live.det.samples_used", { n: inter.samples.length }))}</div>`;
    html += inter.samples.map((s, i) => `<p class="rd-note"><b>${i + 1}.</b> ${esc(s.slice(0, 90))}${s.length > 90 ? "…" : ""}</p>`).join("");
  }
  showResult(html, `${tabTitle(tabKey)} · ${f.method}`);
}

function renderMitigation(data) {
  let html = `
    <div class="rd-final">
      <div><div class="big-num" style="font-size:16px">${data.latency_seconds}s</div><div class="big-label">${esc(t("live.det.latency"))}</div></div>
    </div>
    <div class="rd-section-title">${esc(t("live.mit.baseline"))}</div>
    <div class="rd-response">${esc(data.baseline || t("live.mit.empty"))}</div>
    <div class="rd-section-title" style="margin-top:12px">${esc(t("live.mit.mitigated"))}</div>
    <div class="rd-response" style="border-left-color: var(--deep)">${esc(data.mitigated || t("live.mit.empty"))}</div>`;
  if (data.warnings && data.warnings.length) {
    html += `<p class="rd-note">⚠ ${esc(data.warnings.join(t("live.warn.sep")))}</p>`;
  }
  if (Array.isArray(data.viz) && data.viz.length) html += renderVizHtml(data.viz, t("live.mit.process"));
  if (data.trace && Object.keys(data.trace).length) {
    html += `<div class="rd-section-title">${esc(t("live.mit.trace"))}</div><table class="rd-table">`;
    for (const [key, value] of Object.entries(flatten(data.trace))) {
      html += `<tr><td>${esc(key)}</td><td>${esc(shorten(value))}</td></tr>`;
    }
    html += `</table>`;
  }
  showResult(html, tf("live.mit.title", { method: data.method }));
}
function flatten(obj, prefix) {
  const out = {};
  for (const [key, value] of Object.entries(obj || {})) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (value && typeof value === "object" && !Array.isArray(value)) Object.assign(out, flatten(value, path));
    else out[path] = Array.isArray(value) ? JSON.stringify(value) : value;
  }
  return out;
}
function shorten(value) {
  const text = String(value);
  return text.length > 90 ? text.slice(0, 89) + "…" : text;
}

/* ---------------- 初始化 ---------------- */
function switchTab(tab) {
  state.tab = tab;
  state.method = null;
  // 检测结果按回答记录保存，切大类不清空
  renderMethods();
  renderParams();
  updateSamplingCard();
}

/* ---------------- 内容包 ---------------- */
async function fetchJson(url, fallback) {
  try {
    const response = await fetch(url, { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return await response.json();
  } catch (err) {
    return fallback;
  }
}

async function loadContent() {
  const [prompts, references] = await Promise.all([
    fetchJson(contentUrl("live_prompts.json"), []),
    fetchJson(contentUrl("references.json"), { base_url: "", methods: {} }),
  ]);
  PRESET_PROMPTS = prompts;
  REFERENCES = references;
}

/* ---------------- 提示词输入胶囊 ----------------
   左侧 + 弹出预设提示词与生成长度，右侧 ↑ 发送；输入框随内容自动增高 */
function autosizePrompt() {
  const ta = $("rd-prompt");
  ta.style.height = "auto";
  ta.style.height = `${Math.min(ta.scrollHeight, 132)}px`;
}

function renderPresetPrompts() {
  const popover = $("rd-preset-popover");
  const plus = $("rd-btn-preset");
  const list = $("rd-preset-list");
  list.innerHTML = "";
  for (const p of PRESET_PROMPTS) {
    const item = el2("button", { class: "rd-popover-item", type: "button" }, esc(p));
    item.addEventListener("click", () => {
      $("rd-prompt").value = p;
      autosizePrompt();
      popover.hidden = true;
      plus.setAttribute("aria-expanded", "false");
    });
    list.append(item);
  }
}

function initPromptBar() {
  const popover = $("rd-preset-popover");
  const plus = $("rd-btn-preset");
  renderPresetPrompts();
  plus.addEventListener("click", (e) => {
    e.stopPropagation();
    popover.hidden = !popover.hidden;
    plus.setAttribute("aria-expanded", String(!popover.hidden));
  });
  popover.addEventListener("click", (e) => e.stopPropagation());
  document.addEventListener("click", () => {
    popover.hidden = true;
    plus.setAttribute("aria-expanded", "false");
  });
  $("rd-prompt").addEventListener("input", autosizePrompt);
}

async function init() {
  upgradeStaticDefaults();
  $("rd-btn-generate").addEventListener("click", generate);
  $("rd-btn-sample").addEventListener("click", sample);
  $("rd-hidden-layer").addEventListener("change", updateRunButton);
  $("rd-btn-run").addEventListener("click", run);
  $("rd-prompt").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); generate(); }
  });
  initPromptBar();
  renderMethods();
  renderParams();
  updateSamplingCard();
  renderTargetMarks();
  renderResultsPanel();
  // 内容包（预设问题、论文出处）到位后补渲染：方法区此时才会出现教材链接
  await loadContent();
  renderPresetPrompts();
  renderMethods();
}

init();
