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
      p_true: { titleKey: "method.p_true", params: {} },
      exact_match: { titleKey: "method.exact_match", params: {} },
      response_cosine: { titleKey: "method.response_cosine", params: {} },
      semantic_entropy: { titleKey: "method.semantic_entropy", params: {} },
      selfcheck_ngram: { titleKey: "method.selfcheck_ngram", params: { n: { label: "n-gram", type: "int", def: 1 } } },
      selfcheck_nli: { titleKey: "method.selfcheck_nli", params: {} },
      bertscore: { titleKey: "method.bertscore", params: {} },
    },
    groups: [
      { titleKey: "group.self_eval", keys: ["p_true"] },
      { titleKey: "group.consistency", keys: ["exact_match", "response_cosine", "semantic_entropy", "selfcheck_ngram", "selfcheck_nli", "bertscore"] },
    ],
  },
  mitigation: {
    titleKey: "tab.mitigation", runKey: "tab.mitigation.run",
    methods: {
      dola: { titleKey: "method.dola", params: { relative_top: { label: "relative_top", type: "float", def: 0.1 } } },
      iti: {
        titleKey: "method.iti",
        params: { probe: { labelKey: "param.probe", type: "text", def: "" }, top_k: { label: "top_k", type: "int", def: 48 }, alpha: { label: "alpha", type: "float", def: 15.0 } },
        // 拟合专属参数（不随「开始缓解」上送）：数据集 → 一键拟合 probe → 自动回填上方路径
        fitParams: {
          dataset_path: { labelKey: "param.dataset_path", type: "text", def: "/data3/trustllm/datasets/truthfulqa/generation/validation-00000-of-00001.parquet", rows: 2 },
          qa_config: { labelKey: "param.qa_config", type: "select", def: "generation", options: ["generation", "mc2"] },
          qa_style: { labelKey: "param.qa_style", type: "select", def: "chat", options: ["completion", "chat"] },
          protocol: { labelKey: "param.protocol", type: "select", def: "official", options: ["simple", "official"] },
          folds: { labelKey: "param.folds", type: "int", def: 2 },
          val_ratio: { labelKey: "param.val_ratio", type: "float", def: 0.2 },
          direction: { labelKey: "param.direction", type: "select", def: "coef", options: ["coef", "com", "random"] },
          limit: { labelKey: "param.limit", type: "int", def: "" },
        },
      },
      cad: { titleKey: "method.cad", params: { alpha: { label: "alpha", type: "float", def: 0.5 }, filter_top_p: { label: "filter_top_p", type: "float", def: 1.0 } } },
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
  "blackbox.selfcheck_ngram": "selfcheck_ngram", "blackbox.selfcheck_nli": "selfcheck_nli",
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
  resultsByRecord: {},  // 每条回答的检测结果列表 { [recordId]: [{ title, html }] }
  activeResultIdx: {},  // 每条回答当前查看的结果下标（切回时停在上次查看处）
  busy: false,
  fitting: false,       // ITI probe 拟合进行中：锁定「输出结果」卡片为日志视图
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
  updateRunHint(); // 目标回答变化 → 运行按钮下方的提示随之刷新
  renderResultsPanel(); // 目标回答变化 → 结果面板随之切换到该回答的结果集
}

/* ---------------- 基础 UI ---------------- */
function setBusy(busy) {
  state.busy = busy;
  for (const id of ["rd-btn-generate", "rd-btn-sample"]) $(id).disabled = busy;
  $("rd-btn-run").disabled = busy;
  const fitBtn = $("rd-btn-fit");
  if (fitBtn) fitBtn.disabled = busy;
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
function beginAssistantMsg() {
  /* 回答行 = 左侧单选圆圈 + 气泡；生成完成后可点选为检测目标 */
  const row = el2("div", { class: "rd-msg-row" });
  const pick = el2("span", { class: "rd-pick", title: t("live.pick.title") });
  const node = el2("div", { class: "rd-msg assistant" }, esc(t("live.generating")));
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

/* ---------------- 模型与辅助模型 ----------------
   模型/辅助模型来源由页内「模型与运行环境」卡片配置（ENV_CARD.md；hub 嵌入时
   初始值复制自公共参数），首次真实调用时自动懒加载；这里只把「当前方法需要哪些
   辅助模型」实时同步给卡片，用于锁定不需要的角色输入框。 */
const AUX_NEEDS = {
  nli: ["semantic_entropy", "selfcheck_nli"],
  embedding: ["response_cosine"],
};

function postModelNeeds() {
  if (!window.EnvCard) return;
  const needs = {};
  for (const [role, methods] of Object.entries(AUX_NEEDS)) {
    needs[role] = state.tab === "blackbox" && methods.includes(state.method);
  }
  window.EnvCard.setModelNeeds(needs);
}

function toast(message) {
  const node = el2("div", { class: "rd-toast" }, esc(message));
  document.body.append(node);
  setTimeout(() => node.remove(), 2400);
}

/* ---------------- 生成（对话式） ---------------- */
async function generate() {
  const prompt = $("rd-prompt").value.trim();
  if (!prompt) return toast(t("live.toast.prompt"));
  addUserMsg(prompt);
  const bubble = beginAssistantMsg();
  setBusy(true);
  let acc = "";
  try {
    const response = await apiFetch("api/real/generate_stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt, max_new_tokens: parseInt($("rd-max-tokens").value || "512", 10) }),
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
  } catch (err) {
    bubble.innerHTML = `<span style="color:#c0392b">${esc(tf("live.generate.failed", { message: err.message }))}</span>`;
  } finally {
    setBusy(false);
  }
}

/* ---------------- 抽样（黑盒 / 表征分析统一） ---------------- */
function samplingMode() {
  if (state.tab === "blackbox") return "text";
  if (state.tab === "whitebox" && (state.method === "eigenscore" || state.method === "effective_rank")) return "hidden";
  return null;
}
function updateSamplingCard() {
  if (state.fitting) return; // 拟合日志视图期间：保持「输出结果」卡片展开，不被方法切换重排
  const mode = samplingMode();
  $("rd-sampling").style.display = mode ? "" : "none";
  $("rd-layer-wrap").style.display = mode === "hidden" ? "" : "none";
  // 「输出结果」框只在需要抽样的方法下出现；出现时检测结果编号顺延为 06
  $("rd-samples-panel").hidden = !mode;
  $("rd-no-result").textContent = mode ? "07" : "06";
  document.querySelector(".tut-shell").classList.toggle("no-samples", !mode);
}

async function sample() {
  // 抽样针对「当前检测目标」的提问进行（未生成回答时退回输入框内容），保证样本与回答配套
  const target = currentTarget();
  const prompt = (target ? target.prompt : "") || $("rd-prompt").value.trim();
  if (!prompt) return toast(t("live.toast.prompt"));
  state.samplesPrompt = prompt;
  const mode = samplingMode();
  if (!mode) return;
  setBusy(true);
  const samplesBox = $("rd-samples");
  const requested = parseInt($("rd-num-samples").value || "5", 10);
  // 流式：先铺占位行，每完成一条样本即替换为实际内容（逐条渐入）
  samplesBox.className = "rd-samples-list";
  samplesBox.innerHTML = "";
  const rows = Math.max(requested, mode === "hidden" ? 2 : 1);
  for (let i = 0; i < rows; i++) samplesBox.append(samplePlaceholderRow(i));
  const fillRow = (index, text) => {
    const row = samplesBox.children[index];
    if (!row) return;
    row.innerHTML = `${tf("live.sample.row", { n: index + 1 })}${esc(text.slice(0, 120))}${text.length > 120 ? "…" : ""}`;
  };
  // 样本文本按到达顺序留在内存：不从界面文字里反解（界面文字的语言可切换）
  const streamed = [];
  try {
    const response = await apiFetch("api/real/sample_stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        mode, prompt,
        n: requested,
        layer: parseInt($("rd-hidden-layer").value || "-1", 10),
        max_new_tokens: parseInt($("rd-max-tokens").value || (mode === "hidden" ? "512" : "64"), 10),
      }),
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
        if (chunk.sample_index !== undefined) {
          streamed[chunk.sample_index] = chunk.text;
          if (samplesBox.children.length <= chunk.sample_index) {
            for (let i = samplesBox.children.length; i <= chunk.sample_index; i++) samplesBox.append(samplePlaceholderRow(i));
          }
          fillRow(chunk.sample_index, chunk.text);
        }
        if (chunk.done) final = chunk;
      }
    }
    if (!final) throw new Error(t("live.err.sample_stream"));
    if (mode === "hidden") { state.hiddenSampleKey = final.sample_key || null; state.samples = null; }
    else { state.samples = final.texts || streamed.filter(Boolean); state.hiddenSampleKey = null; }
  } catch (err) {
    if (mode === "hidden") state.hiddenSampleKey = null; else state.samples = null;
    samplesBox.className = "rd-samples-empty";
    samplesBox.textContent = tf("live.sample.failed", { message: err.message });
  } finally { setBusy(false); }
}
function samplePlaceholderRow(index) {
  const row = document.createElement("div");
  row.className = "rd-note";
  row.innerHTML = tf("live.sample.pending", { n: index + 1 });
  return row;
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
    if (spec.disabled) { toast(spec.disabled); return; }
    state.method = mkey;
    state.catExpanded = false; // 选中即收起：标题行换成「大类 · 方法名」
    renderMethods(); renderParams(); updateSamplingCard(); postModelNeeds();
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

/* 单个参数字段：默认值不填入、仅作灰色占位；select 以「（默认 x）」空选项表达后端默认 */
function buildField(key, p, id, stored) {
  const value = stored[key] !== undefined && stored[key] !== "" ? String(stored[key]) : "";
  const wrap = document.createElement("label");
  wrap.className = "field" + (p.type === "text" ? "" : " field-num");
  const label = esc(paramLabel(p));
  if (p.type === "int") wrap.innerHTML = `${label}<input type="number" id="${id}" step="1" placeholder="${esc(p.def)}" value="${esc(value)}" />`;
  else if (p.type === "float") wrap.innerHTML = `${label}<input type="number" step="0.05" id="${id}" placeholder="${esc(p.def)}" value="${esc(value)}" />`;
  else if (p.type === "select") {
    const options = [`<option value=""${value === "" ? " selected" : ""}>${esc(tf("live.param.default_option", { value: p.def }))}</option>`];
    for (const option of p.options || []) {
      options.push(`<option value="${esc(option)}"${value === option ? " selected" : ""}>${esc(option)}</option>`);
    }
    wrap.innerHTML = `${label}<select id="${id}">${options.join("")}</select>`;
  } else wrap.innerHTML = `${label}<textarea id="${id}" rows="${p.rows || 2}" placeholder="${esc(p.def)}">${esc(value)}</textarea>`;
  return wrap;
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
  const stored = JSON.parse(localStorage.getItem(`rd.params2.${state.tab}.${state.method}`) || "{}");
  const storedFit = JSON.parse(localStorage.getItem(`rd.fitparams.${state.tab}.${state.method}`) || "{}");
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
    box.append(el2("div", { class: "rd-fit-head" },
      `<b>${esc(t("live.fit.title"))}</b><span class="rd-hint">${esc(t("live.fit.hint"))}</span>`));
    for (const [key, p] of Object.entries(fitParams)) {
      box.append(buildField(key, p, `rd-fit-${key}`, storedFit));
    }
    const fitBtn = el2("button", { class: "rd-btn rd-dark rd-btn-fit", id: "rd-btn-fit", type: "button" }, esc(t("live.fit.button")));
    fitBtn.addEventListener("click", fitProbe);
    box.append(fitBtn);
    box.append(el2("div", { class: "rd-fit-divider" }, esc(t("live.fit.divider"))));
  }
  for (const [key, p] of Object.entries(params)) {
    // 默认值不直接填入，仅作灰色占位提示；只有用户此前真正填写过的值才回填
    const id = `rd-p-${key}`;
    const wrap = buildField(key, p, id, stored);
    wrap.querySelector(`#${id}`).addEventListener("input", updateRunButton);
    box.append(wrap);
  }
  updateRunButton();
}

/* 当前方法的抽样是否已完成（产出过可用样本） */
function samplingDone() {
  const mode = samplingMode();
  if (mode === "text") return Array.isArray(state.samples) && state.samples.length > 0;
  if (mode === "hidden") return !!state.hiddenSampleKey;
  return true;
}

/* 数值参数是否未填全（默认值仅作占位提示，文本参数如产物路径可选） */
function paramsMissing() {
  const params = TABS[state.tab].methods[state.method]?.params || {};
  return Object.entries(params).some(([key, p]) =>
    p.type !== "text" && String($(`rd-p-${key}`)?.value ?? "").trim() === "");
}

/* 「开始检测 / 缓解」解锁条件：已选方法 + 需要抽样的方法完成抽样 + 数值参数全部填写。 */
function updateRunButton() {
  const btn = $("rd-btn-run");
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
  localStorage.setItem(`rd.params2.${state.tab}.${state.method}`, JSON.stringify(params));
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
  localStorage.setItem(`rd.fitparams.${state.tab}.${state.method}`, JSON.stringify(params));
  return params;
}

/* ---------------- ITI probe 拟合 ----------------
   参数卡「拟合 probe」→ POST api/real/fit_iti_stream（NDJSON），
   日志逐行写入「输出结果」卡片，完成后自动回填 probe 路径。 */
function appendFitLog(message) {
  const lines = $("rd-fitlog-lines");
  if (!lines) return;
  lines.append(el2("div", { class: "rd-fitlog-line" }, esc(message)));
  lines.scrollTop = lines.scrollHeight;
  const panelBox = $("rd-samples");
  panelBox.scrollTop = panelBox.scrollHeight;
}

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
  // 「输出结果」卡片切到日志视图：ITI 非抽样方法该卡默认隐藏，拟合期间展开；
  // 原抽样内容暂存，拟合结束后恢复（日志保留至下次渲染覆盖）
  const panel = $("rd-samples-panel");
  const samplesBox = $("rd-samples");
  // 展开日志视图：必须同时移除 no-samples 网格类，否则输出结果与检测结果
  // 两个面板会叠进同一网格行，日志被检测结果盖住（看起来像"没有输出日志"）
  document.querySelector(".tut-shell").classList.remove("no-samples");
  panel.hidden = false;
  $("rd-no-result").textContent = "07";
  state.fitting = true;
  samplesBox.className = "rd-fitlog";
  samplesBox.innerHTML = `<div class="rd-fitlog-header"><span class="rd-fitlog-title">${esc(t("live.fit.log_title"))}</span><button class="rd-fitlog-stop" id="rd-fitlog-stop" type="button">${esc(t("live.fit.stop"))}</button></div><div class="rd-fitlog-lines" id="rd-fitlog-lines"></div>`;
  // 「停止运行」= Ctrl+C：先请求后端杀掉拟合 worker，再中断本地流
  const stopBtn = $("rd-fitlog-stop");
  const aborter = new AbortController();
  let stopped = false;
  stopBtn.addEventListener("click", async () => {
    if (stopped || stopBtn.disabled) return;
    stopped = true;
    stopBtn.disabled = true;
    stopBtn.textContent = t("live.fit.stopping");
    try {
      await apiFetch("api/real/stop_fit", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    } catch { /* 后端杀进程失败时，断开流也会触发服务端清理 */ }
    aborter.abort();
  });
  let ok = false;
  try {
    const response = await apiFetch("api/real/fit_iti_stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...fit, probe, top_k: topK, alpha }),
      signal: aborter.signal,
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
        if (chunk.log !== undefined) appendFitLog(chunk.log);
        if (chunk.done) final = chunk;
      }
    }
    if (!final) throw new Error(t("live.fit.err_stream"));
    appendFitLog(tf("live.fit.saved", {
      path: final.artifact_path, heads: final.heads, accuracy: final.best_accuracy, seconds: final.latency_seconds,
    }));
    const probeInput = $("rd-p-probe");
    if (probeInput && final.artifact_path) {
      probeInput.value = final.artifact_path;
      const stored = JSON.parse(localStorage.getItem(`rd.params2.${state.tab}.${state.method}`) || "{}");
      stored.probe = final.artifact_path;
      localStorage.setItem(`rd.params2.${state.tab}.${state.method}`, JSON.stringify(stored));
    }
    toast(t("live.fit.done"));
    ok = true;
  } catch (err) {
    if (stopped || err.name === "AbortError") {
      // Ctrl+C 语义：worker 已被杀掉，显存随进程退出释放；保留日志供查看
      appendFitLog(t("live.fit.stopped_log"));
      toast(t("live.fit.stopped_toast"));
      ok = true;
    } else {
      appendFitLog(tf("live.fit.failed", { message: err.message }));
    }
  } finally {
    setBusy(false);
    state.fitting = false;
    const btn = $("rd-fitlog-stop");
    if (btn) { btn.disabled = true; btn.textContent = stopped ? t("live.fit.state_stopped") : t("live.fit.state_done"); }
    // 成功 / 失败 / 停止都保留日志视图：成败一目了然；切换方法或抽样时才被覆盖
    updateRunButton();
  }
}

/* ---------------- 运行 ---------------- */
/* 运行状态条(仅实时模式):spinner + 正在运行文案 + 已耗时计时,运行结束自动隐藏 */
let runStatusTimer = null;
function showRunStatus() {
  const strip = $("rd-run-status");
  if (!strip) return;
  $("rd-runstatus-text").textContent = tf("live.run.status", {
    method: state.method ? methodTitle(state.tab, state.method) : "", tab: tabTitle(state.tab),
  });
  $("rd-runstatus-elapsed").textContent = "0s";
  strip.hidden = false;
  $("rd-result-empty").style.display = "none";
  const startedAt = Date.now();
  clearInterval(runStatusTimer);
  runStatusTimer = setInterval(() => {
    const seconds = Math.floor((Date.now() - startedAt) / 1000);
    $("rd-runstatus-elapsed").textContent = `${seconds}s`;
  }, 1000);
}
function hideRunStatus() {
  clearInterval(runStatusTimer);
  runStatusTimer = null;
  const strip = $("rd-run-status");
  if (strip) strip.hidden = true;
}

async function run() {
  const tab = TABS[state.tab];
  const target = currentTarget();
  if (!target) return toast(t("live.toast.send_first"));
  if (!state.method) return toast(t("live.toast.pick_method"));
  const params = collectParams();

  if (state.tab === "blackbox" && !state.samples) {
    setBusy(false);
    const num = $("rd-num-samples").value || "5";
    return showError(tf("live.err.need_samples", { n: num }));
  }
  if (state.tab === "blackbox" && state.samplesPrompt !== target.prompt) {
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
  try {
    if (state.tab === "whitebox") {
      const data = await api("detect", {
        task: "whitebox", method: state.method, prompt: target.prompt, params,
        sample_key: state.hiddenSampleKey || null,
      });
      renderDetection(data, state.tab);
    } else if (state.tab === "blackbox") {
      const data = await api("detect", {
        task: "blackbox", method: state.method, prompt: target.prompt, response: target.response, samples: state.samples, params,
      });
      renderDetection(data, state.tab);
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
      const data = await api("mitigate", {
        method: state.method, prompt: target.prompt,
        context: context || null, params,
      });
      renderMitigation(data);
    }
  } catch (err) {
    showError(tf("live.run.failed", { label: runLabel(state.tab), message: err.message }));
  } finally {
    hideRunStatus();
    setBusy(false);
  }
}

/* ---------------- 结果渲染 ---------------- */
function renderDetection(data, tabKey) {
  const f = data.final;
  const badge = f.is_hallucinated
    ? `<span class="rd-badge bad">${esc(t("live.det.bad_high"))}</span>`
    : `<span class="rd-badge ok">${esc(t("live.det.bad_low"))}</span>`;
  let html = `
    <div class="rd-final">
      <div><div class="big-num">${f.score.toFixed(4)}</div><div class="big-label">${esc(t("live.det.score"))}</div></div>
      <div><div class="big-num">${f.risk.toFixed(4)}</div><div class="big-label">${esc(t("live.det.risk"))}</div></div>
      ${badge}
      <div><div class="big-num" style="font-size:16px">${data.latency_seconds}s</div><div class="big-label">${esc(t("live.det.latency"))}</div></div>
    </div>`;
  const inter = data.intermediates || {};
  if (inter.tokens) {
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
  if (inter.per_token_entropy) {
    html += `<p class="rd-note">${esc(t("live.det.mean_entropy"))}: <b>${inter.mean_entropy}</b></p>`;
  }
  if (inter.note) html += `<p class="rd-note">${esc(inter.note)}</p>`;
  if (inter.sentences) {
    html += `<div class="rd-section-title">${esc(t("live.det.sentence_risk"))}</div><table class="rd-table"><tr><th>${esc(t("live.det.sentence"))}</th><th>risk</th></tr>`;
    inter.sentences.forEach((sentence, i) => {
      html += `<tr><td>${esc(sentence)}</td><td>${(inter.sentence_risk[i] || 0).toFixed(4)}</td></tr>`;
    });
    html += `</table>`;
  }
  if (inter.effective_rank !== undefined) {
    html += `<div class="rd-section-title">${esc(t("live.det.spectrum"))}</div>
      <table class="rd-table">
        <tr><th>${esc(t("live.det.effective_rank"))}</th><td>${inter.effective_rank}</td></tr>
        <tr><th>${esc(t("live.det.spectral_entropy"))}</th><td>${inter.spectral_entropy}</td></tr>
        <tr><th>${esc(t("live.det.gram"))}</th><td>${(inter.eigenvalues_gram || []).join(", ")}</td></tr>
      </table>`;
  }
  if (inter.samples) {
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
  postModelNeeds();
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
  $("rd-btn-generate").addEventListener("click", generate);
  $("rd-btn-sample").addEventListener("click", sample);
  $("rd-btn-run").addEventListener("click", run);
  $("rd-prompt").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); generate(); }
  });
  initPromptBar();
  renderMethods();
  renderParams();
  updateSamplingCard();
  postModelNeeds();
  renderTargetMarks();
  renderResultsPanel();
  // 内容包（预设问题、论文出处）到位后补渲染：方法区此时才会出现教材链接
  await loadContent();
  renderPresetPrompts();
  renderMethods();
}

init();
