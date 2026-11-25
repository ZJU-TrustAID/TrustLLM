/* 章节工作台：主区 = 该章自带前端（iframe）；右侧可展开执行配置面板 */
"use strict";

const toolkit = qs("toolkit");
let chapter = null;         // manifest public view
let serverState = "stopped_server";
const snapshotOwned = toolkit === "marksec";
const trainingOwned = toolkit === "unlearning";
let chapterSnapshot = null;
const snapshotRequests = new Map();

function requestChapterSnapshot() {
  const frame = document.getElementById('chapter-iframe');
  if (!frame) return Promise.reject(new Error('请先启动章节交互页面。'));
  const requestId = (globalThis.crypto?.randomUUID?.() || Date.now().toString(36) + Math.random().toString(36).slice(2));
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => { snapshotRequests.delete(requestId); reject(new Error('章节配置尚未就绪，请稍后重试。')); }, 4000);
    snapshotRequests.set(requestId, {resolve, reject, timer});
    frame.contentWindow.postMessage({type:trainingOwned ? 'unlearning-request-snapshot' : 'marksec-request-snapshot',requestId},location.origin);
  });
}

function toggleSnapshotDrawer(force) {
  const panel = document.getElementById('config-panel');
  const open = force === undefined ? !panel.classList.contains('open') : force;
  panel.classList.toggle('open',open);
  document.getElementById('marksec-drawer-mask').hidden=!open;
  document.getElementById('btn-panel').setAttribute('aria-expanded',String(open));
  panel.setAttribute('aria-hidden',String(!open));
  panel.inert=!open;
  if(open)document.getElementById('marksec-drawer-close').focus();
  else document.getElementById('btn-panel').focus();
}

function renderSnapshotSummary() {
  const box=document.getElementById('params');box.replaceChildren();
  if(!chapterSnapshot?.config) {
    box.append(el('p',{class:'muted'},chapterSnapshot?.error || '正在等待章节配置…'));return;
  }
  const config=chapterSnapshot.config,params=config.chapter_params,entry=config.models.default;
  box.append(el('p',{class:'snapshot-origin'},chapterSnapshot.mode==='preset'?'当前选择的真实回放记录':'当前实时实验表单'));
  box.append(el('p',null,`${params.watermark} · ${params.attack} · seed=${config.common.seed}`));
  box.append(el('p',{class:'snapshot-model'},entry.path||entry.repo));
  box.append(el('p',{class:'snapshot-prompt'},params.prompt));
  const details=el('details',null,el('summary',null,'完整配置快照'),el('pre',null,JSON.stringify(config,null,2)));
  box.append(details,el('p',{class:'muted'},'参数在章内修改；运行、导出与实验记录使用同一份配置。'));
}

/* ---- 章节配置状态（ENV_CARD.md）----
   「模型与运行环境」卡片内置于各章前端：iframe 初始化时复制顶栏公共参数，
   用户在章节页内修改后写回 hub.env.{toolkit}.v1 并 postMessage 回传。
   hub 只读该 store——服务启动与一键 YAML 的 models/common 从这里取；
   store 未写入（首次进入、iframe 尚未加载）时回退：公共参数 + 清单默认值
   （default 角色复制公共模型，与卡片复制语义一致）。 */
const ChapterEnvStore = {
  key() { return `hub.env.${toolkit}.v1`; },
  load() {
    try {
      const value = JSON.parse(localStorage.getItem(this.key()));
      if (value && typeof value === "object") return value;
    } catch (e) { /* 损坏时回退默认 */ }
    return null;
  },
};
let storedEnv = ChapterEnvStore.load();   // 章节前端回传值；null = 尚未回传

const roles = [];   // [{role, title, accepts, required, entry}]

/* 旧版 hub 卡片的覆盖语义已移除：enabled === false 的旧存储视为「跟随公共参数」 */
function storedEnvValues() {
  if (!storedEnv || !storedEnv.env || typeof storedEnv.env !== "object") return null;
  if (storedEnv.env.enabled === false) return null;
  return storedEnv.env;
}

/* 本章真正生效的运行环境：store 未写入时与顶栏公共参数一致 */
function effectiveEnv() {
  const env = storedEnvValues();
  if (env && env.device !== undefined) {
    return { device: env.device || "auto", dtype: env.dtype || "auto", seed: env.seed ?? 0 };
  }
  return { device: common.device, dtype: common.dtype, seed: common.seed };
}

function defaultEntry(spec) {
  const d = spec.default || {};
  return { source: d.source || "local_path", path: d.path || "", repo: d.repo || "", api: { base_url: "", api_key_env: "OPENAI_API_KEY", model: "" } };
}

function entryUsable(entry) {
  if (!entry || !entry.source) return false;
  if (entry.source === "local_path") return !!(entry.path || "").trim();
  if (entry.source === "hf") return !!(entry.repo || "").trim();
  if (entry.source === "api") return !!((entry.api && entry.api.model) || "").trim();
  return false;
}

/* 清单定义 + store 持久值合并；store 无有效条目时 default 角色复制公共模型 */
function initRoles() {
  for (const spec of chapter.models || []) {
    const persisted = storedEnv && storedEnv.roles && storedEnv.roles[spec.role];
    let entry = (persisted && persisted.entry && entryUsable(persisted.entry)) ? persisted.entry : null;
    if (!entry && spec.role === "default") {
      const inherited = CommonStore.entry(common);
      if (toolkit !== 'marksec' || (entryUsable(inherited) && spec.accepts.includes(inherited.source))) entry = inherited;
    }
    if (toolkit === 'marksec' && entry && !spec.accepts.includes(entry.source)) entry = null;
    roles.push({
      role: spec.role, title: spec.title, accepts: spec.accepts, required: spec.required !== false,
      entry: entry || defaultEntry(spec),
    });
  }
}

/* 章节 iframe 回传/store 变更后，把持久条目合并进 roles（仅采纳填写完整的条目；
   空值/半填条目保持原有回退值，避免清掉 default 角色复制来的公共模型） */
function applyStoredEnv() {
  for (const role of roles) {
    const persisted = storedEnv && storedEnv.roles && storedEnv.roles[role.role];
    if (persisted && persisted.entry && entryUsable(persisted.entry)) role.entry = persisted.entry;
  }
}

function collectRoles() {
  const models = {};
  for (const role of roles) {
    // 可选角色（如辅助模型）留空时不进 YAML，由章节侧回退默认。
    if (!role.required && !entryUsable(role.entry)) continue;
    models[role.role] = role.entry;
  }
  return models;
}

/* ---- 章节参数表单 ---- */
const paramValues = {};

function renderParams() {
  if(trainingOwned) {document.getElementById('params').replaceChildren();return;}
  if(snapshotOwned) {renderSnapshotSummary();return;}
  const box = document.getElementById("params");
  box.innerHTML = "";
  for (const spec of chapter.params || []) {
    const key = spec.key;
    if (!(key in paramValues)) paramValues[key] = spec.default !== undefined ? spec.default : "";
    const wrap = el("label", { class: "field", "data-when-key": (spec.when && Object.keys(spec.when)[0]) || "", "data-when-value": spec.when ? Object.values(spec.when)[0] : "" });
    const type = spec.type || "text";
    let input;
    if (type === "enum") {
      input = el("select", { onchange: (e) => { paramValues[key] = e.target.value; syncWhen(); } });
      // option_labels：清单覆盖层给枚举选项的显示名（提交的值不变）；没有就显示选项值本身
      for (const option of spec.options) {
        input.append(el("option", { value: option }, (spec.option_labels && spec.option_labels[option]) || option));
      }
      input.value = String(paramValues[key]);
      wrap.append(el("span", null, spec.title || key), input);
    } else if (type === "bool") {
      input = el("input", { type: "checkbox", onchange: (e) => { paramValues[key] = e.target.checked; } });
      input.checked = !!paramValues[key];
      wrap.style.display = "flex";
      wrap.style.alignItems = "center";
      wrap.style.gap = "6px";
      wrap.append(input, el("span", { style: "margin:0" }, spec.title || key));
      box.append(wrap);
      continue;
    } else if (type === "int" || type === "float") {
      input = el("input", { type: "number", step: type === "int" ? "1" : "any", value: String(paramValues[key]),
        oninput: (e) => { paramValues[key] = type === "int" ? parseInt(e.target.value || "0", 10) : parseFloat(e.target.value || "0"); } });
      wrap.append(el("span", null, spec.title || key), input);
    } else {
      input = el("textarea", { rows: key === "prompt" || key === "text" || key === "response" ? 3 : 2,
        oninput: (e) => { paramValues[key] = e.target.value; } });
      input.value = String(paramValues[key] == null ? "" : paramValues[key]);
      wrap.append(el("span", null, spec.title || key), input);
    }
    box.append(wrap);
  }
  syncWhen();
}

function syncWhen() {
  document.querySelectorAll("#params .field[data-when-key]").forEach((node) => {
    const key = node.getAttribute("data-when-key");
    if (!key) return;
    const value = node.getAttribute("data-when-value");
    node.style.display = String(paramValues[key]) === value ? "" : "none";
  });
}

/* ---- 组合统一 YAML ---- */
function composeConfig() {
  if(snapshotOwned) {
    if(!chapterSnapshot?.config)throw new Error(chapterSnapshot?.error || '章节配置尚未就绪。');
    return JSON.parse(JSON.stringify(chapterSnapshot.config));
  }
  return {
    version: 1,
    chapter: chapter.chapter,
    toolkit: chapter.toolkit,
    common: effectiveEnv(),
    models: collectRoles(),
    chapter_params: JSON.parse(JSON.stringify(paramValues)),
  };
}

async function openYamlModal() {
  const button = document.getElementById('btn-yaml');
  if(trainingOwned) {
    button.disabled=true;
    document.getElementById('yaml-text').value='';
    document.getElementById('yaml-modal').style.display='none';
  }
  try {
    const payload = snapshotOwned || trainingOwned ? await requestChapterSnapshot() : composeConfig();
    const result = await HUB.post(snapshotOwned ? '/proxy/marksec/v1/experiments/preview' : '/api/yaml',snapshotOwned ? {config:payload} : payload);
    document.getElementById("yaml-text").value = result.yaml;
    document.getElementById("yaml-error").textContent = "";
    document.getElementById("yaml-modal").style.display = "flex";
    if(trainingOwned) document.getElementById('btn-yaml-close').focus();
    if(snapshotOwned) {
      document.getElementById('yaml-text').readOnly=true;
      document.getElementById('btn-yaml-revalidate').hidden=true;
      document.getElementById('btn-run-modal').disabled=!!chapterSnapshot?.running;
      document.getElementById('marksec-config-hash').textContent='配置快照 '+result.config_hash.slice(0,16)+' · 参数请在章节内修改';
      document.getElementById('btn-yaml-close').focus();
    }
  } catch(err) {toast(t("chapter.toast.yamlFailed")+err.message,true);}
  finally { if(trainingOwned)button.disabled=false; }
}

async function revalidateYaml() {
  const text = document.getElementById("yaml-text").value;
  try {
    const result = await HUB.post("/api/yaml", { yaml: text });
    document.getElementById("yaml-text").value = result.yaml;
    document.getElementById("yaml-error").textContent = "";
    toast(t("chapter.toast.yamlOk"));
  } catch (err) {
    document.getElementById("yaml-error").textContent = t("chapter.yaml.invalid") + err.message;
  }
}

async function executeRun() {
  if(trainingOwned)return;
  const text = document.getElementById("yaml-text").value;
  let session;
  try {
    const result = await HUB.post("/api/runs", { yaml: text });
    session = result.session;
  } catch (err) {
    document.getElementById("yaml-error").textContent = t("chapter.toast.runFailed") + err.message;
    return;
  }
  location.href = `run.html?session=${session}`;
}

/* ---- 交互前端服务 ---- */
// 标题行 = 「第 X 章 + 章名」；小字副标题只用于安装/启动进度，就绪后清空隐藏。
const CN_CHAPTER = { 1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八", 9: "九", 10: "十" };

function cnChapter(num) { return CN_CHAPTER[num] ?? String(num); }

function setSub(text) {
  const sub = document.getElementById("chapter-sub");
  sub.textContent = text;
  sub.hidden = !text;
}

async function refreshServer(keepFrame) {
  const status = await HUB.get(`/api/chapters/${toolkit}/server`);
  serverState = status.state;
  const chip = document.getElementById("server-chip");
  chip.innerHTML = stateChip(status.state === "stopped" ? "stopped_server" : status.state);
  document.getElementById("btn-server").disabled =
    status.state === "ready" || status.state === "starting" || status.state === "installing";
  document.getElementById("btn-server-stop").disabled = !status.owned;
  if (status.state === "installing") {
    // 首次使用：章节 conda 环境缺失，hub 正在跑该章 setup.sh（pip 下载可能很久）。
    const tail = status.log_tail ? ` · ${status.log_tail}` : "";
    setSub(t("chapter.sub.installing") + tail);
  } else if (status.state === "starting") {
    const tail = status.log_tail ? ` · ${status.log_tail}` : "";
    setSub(t("chapter.sub.starting") + (serverStartedAt ? ` (${Math.round((Date.now() - serverStartedAt) / 1000)}s)` : "") + tail);
  } else if (status.state === "ready") {
    setSub("");
  }
  if (status.state === "ready") {
    serverStartedAt = null;
    const area = document.getElementById("embed-area");
    const existing = document.getElementById("chapter-iframe");
    if (existing && keepFrame) return;
    area.innerHTML = "";
    area.append(el("iframe", { id: "chapter-iframe", class: "embed-frame", src: status.url }));
  } else if (!keepFrame) {
    const area = document.getElementById("embed-area");
    if (status.state !== "starting" && status.state !== "installing") {
      area.innerHTML = "";
      area.append(el("div", { class: "embed-placeholder" },
        el("div", { class: "big" }, t("chapter.placeholder.big")),
        el("div", null, t("chapter.placeholder.desc").replace("<br>", " "))));
    }
  }
}

let serverStartedAt = null;
let serverStartTimer = null;

async function startServer() {
  const button = document.getElementById("btn-server");
  button.disabled = true;
  serverStartedAt = Date.now();
  // 启动期间每 2s 轮询一次，把 vLLM 等后端的加载进度显示在工具栏。
  clearInterval(serverStartTimer);
  serverStartTimer = setInterval(() => {
    HUB.get(`/api/chapters/${toolkit}/server`).then((s) => {
      if (s.state === "installing") {
        const tail = s.log_tail ? ` · ${s.log_tail}` : "";
        setSub(t("chapter.sub.installing") + tail);
      } else if (s.state === "starting") {
        const tail = s.log_tail ? ` · ${s.log_tail}` : "";
        setSub(t("chapter.sub.starting") + ` (${Math.round((Date.now() - serverStartedAt) / 1000)}s)` + tail);
      }
    }).catch(() => {});
  }, 2000);
  try {
    const status = await HUB.post(`/api/chapters/${toolkit}/server/start`, {
      models: collectRoles(),
      common: effectiveEnv(),
    });
    clearInterval(serverStartTimer);
    if (status.state === "ready") { await refreshServer(); toast(t("chapter.toast.ready")); }
    else { await refreshServer(); }
  } catch (err) {
    clearInterval(serverStartTimer);
    await refreshServer();
    toast(t("chapter.toast.startFailed") + err.message, true);
  } finally {
    button.disabled = false;
  }
}

/* ---- 初始化 ---- */
async function init() {
  if (!toolkit) { location.href = "index.html"; return; }
  await Shell.init(toolkit);
  const chapters = Shell.chapters.length ? Shell.chapters : await HUB.get("/api/chapters");
  chapter = chapters.find((item) => item.toolkit === toolkit);
  if (!chapter) { toast(t("chapter.toast.missing"), true); setTimeout(() => { location.href = "index.html"; }, 800); return; }
  document.title = `${chapterTitle(chapter)} · ${t("brand.name")}`;
  document.getElementById("chapter-title").textContent = `${tf("sidebar.chapterNum", { chapter: chapter.chapter })} ${chapterTitle(chapter)}`;
  setSub("");

  if(trainingOwned) {
    // Training and edits belong to the chapter. The Hub only exports a fresh
    // snapshot, even when its server still holds an older manifest.
    for(const id of ['config-panel','btn-panel','btn-run','btn-run-modal','btn-yaml-revalidate']) {
      const node=document.getElementById(id);
      node.hidden=true;
      node.style.display='none';
      node.inert=true;
    }
    document.getElementById('yaml-text').readOnly=true;
    const modal=document.querySelector('#yaml-modal .modal');
    modal.setAttribute('role','dialog');
    modal.setAttribute('aria-modal','true');
    modal.setAttribute('aria-label','当前训练配置 YAML');
    document.querySelector('#yaml-modal .body').prepend(el('p',{class:'muted'},'当前训练表单的只读快照。请在章内修改参数并启动训练。'));
    document.addEventListener('keydown',event=>{
      if(document.getElementById('yaml-modal').style.display!=='flex')return;
      if(event.key==='Escape') {
        document.getElementById('yaml-modal').style.display='none';
        document.getElementById('btn-yaml').focus();
      }
      if(event.key==='Tab') {
        const nodes=[...modal.querySelectorAll('button,textarea')].filter(node=>!node.hidden&&!node.disabled&&node.getClientRects().length);
        const first=nodes[0],last=nodes[nodes.length-1];
        if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus();}
        else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus();}
      }
    });
  }

  if(snapshotOwned) {
    document.body.classList.add('chapter-marksec');
    const mask=el('button',{id:'marksec-drawer-mask',class:'snapshot-mask',type:'button','aria-label':'关闭高级配置'});mask.hidden=true;mask.addEventListener('click',()=>toggleSnapshotDrawer(false));document.body.append(mask);
    const panel=document.getElementById('config-panel');panel.setAttribute('role','dialog');panel.setAttribute('aria-label','当前实验快照');panel.setAttribute('aria-modal','true');panel.setAttribute('aria-hidden','true');panel.inert=true;
    const close=el('button',{id:'marksec-drawer-close',class:'btn small',type:'button'},'关闭');close.addEventListener('click',()=>toggleSnapshotDrawer(false));panel.querySelector('.panel-scroll').prepend(close);
    panel.querySelector('.panel-title').textContent='当前实验快照';
    document.getElementById('btn-panel').textContent='高级配置';document.getElementById('btn-panel').setAttribute('aria-expanded','false');document.getElementById('btn-panel').setAttribute('aria-controls','config-panel');
    document.getElementById('btn-yaml').textContent='导出配置';document.getElementById('btn-yaml').classList.remove('primary');
    document.getElementById('btn-run').hidden=true;
    document.getElementById('btn-server-stop').textContent='停止服务';
    document.querySelector('#yaml-modal .body').prepend(el('p',{id:'marksec-config-hash',class:'muted'}));
    document.querySelector('#yaml-modal .modal').setAttribute('role','dialog');document.querySelector('#yaml-modal .modal').setAttribute('aria-modal','true');document.querySelector('#yaml-modal .modal').setAttribute('aria-label','实验配置 YAML');
    document.addEventListener('keydown',event=>{
      const yamlOpen=document.getElementById('yaml-modal').style.display==='flex';
      const drawerOpen=panel.classList.contains('open');
      if(event.key==='Escape') {if(yamlOpen){document.getElementById('yaml-modal').style.display='none';document.getElementById('btn-yaml').focus();}else if(drawerOpen)toggleSnapshotDrawer(false);}
      if(event.key==='Tab'&&(yamlOpen||drawerOpen)) {
        const root=yamlOpen?document.getElementById('yaml-modal'):panel;
        const nodes=[...root.querySelectorAll('button,textarea,summary,a[href]')].filter(node=>!node.hidden&&!node.disabled&&node.getClientRects().length);
        const first=nodes[0],last=nodes[nodes.length-1];
        if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus();}
        else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus();}
      }
    });
  }

  initRoles();
  renderParams();
  refreshServer();

  /* 章节前端在另一文档写 hub.env.{toolkit}.v1 时（同源 storage 事件）实时采纳 */
  window.addEventListener("storage", (event) => {
    if (event.key === ChapterEnvStore.key()) {
      storedEnv = ChapterEnvStore.load();
      applyStoredEnv();
    }
  });

  document.getElementById("btn-yaml").addEventListener("click", openYamlModal);
  document.getElementById("btn-run").addEventListener("click", () => {
    document.getElementById("config-panel").classList.add("open");
    openYamlModal();
  });
  document.getElementById("btn-yaml-close").addEventListener("click", () => { document.getElementById("yaml-modal").style.display = "none"; });
  document.getElementById("btn-yaml-revalidate").addEventListener("click", revalidateYaml);
  document.getElementById("btn-yaml-download").addEventListener("click", () => {
    const blob = new Blob([document.getElementById("yaml-text").value], { type: "text/yaml" });
    const link = el("a", { href: URL.createObjectURL(blob), download: tf("chapter.yaml.file", { toolkit }) });
    link.click();
  });
  document.getElementById("btn-run-modal").addEventListener("click", executeRun);
  document.getElementById("btn-server").addEventListener("click", startServer);
  document.getElementById("btn-server-stop").addEventListener("click", async () => {
    await HUB.post(`/api/chapters/${toolkit}/server/stop`);
    refreshServer();
  });
  document.getElementById("btn-panel").addEventListener("click", () => {
    if(snapshotOwned)toggleSnapshotDrawer();else document.getElementById("config-panel").classList.toggle("open");
  });

  /* 轻量章节（manifest 声明 autostart: true）进入工作台即自动启动交互前端。 */
  if (chapter.frontend && chapter.frontend.autostart && chapter.frontend.state) {
    HUB.get(`/api/chapters/${toolkit}/server`).then((status) => {
      if (status.state === "stopped") startServer();
    }).catch(() => {});
  }

  /* 扩展点：章节前端可通过 postMessage 把内部配置回传给 hub。
     {type: "trustllm-hub-params", chapter_params: {...}}：章节参数（原有）。
     {type: "trustllm-hub-env", common: {device,dtype,seed}, models: {role: entry}}：
     章节内置「模型与运行环境」卡片的变更回传（ENV_CARD.md；store 已由 iframe
     自己写入，这里只同步内存态，供服务启动与一键 YAML 使用）。 */
  window.addEventListener("message", (event) => {
    const data = event.data;
    if (!data || typeof data.type !== "string") return;
    const frame = document.getElementById("chapter-iframe");
    const fromChapter = frame && event.source === frame.contentWindow;
    if (!fromChapter) return;
    if(trainingOwned && event.origin===location.origin && data.type==='unlearning-training-snapshot') {
      const pending=snapshotRequests.get(data.requestId);
      if(!pending)return;
      clearTimeout(pending.timer);snapshotRequests.delete(data.requestId);
      if(data.error || !data.config || data.config.toolkit!=='unlearning' || data.config.chapter!=='5-1') {
        pending.reject(new Error(data.error || '没有可导出的训练配置。'));
      } else pending.resolve(data.config);
      return;
    }
    if(snapshotOwned&&event.origin===location.origin&&data.type==='marksec-experiment-snapshot') {
      chapterSnapshot=data;
      renderSnapshotSummary();
      const pending=snapshotRequests.get(data.requestId);
      if(pending){clearTimeout(pending.timer);snapshotRequests.delete(data.requestId);data.error||!data.config?pending.reject(new Error(data.error||'没有可导出的实验配置。')):pending.resolve(data.config);}
      return;
    }
    if (data.type === "trustllm-hub-params" && data.chapter_params) {
      if(trainingOwned)return;
      Object.assign(paramValues, data.chapter_params);
      renderParams();
      document.getElementById("config-panel").classList.add("open");
      toast(t("chapter.toast.params"));
      return;
    }
    if (data.type === "trustllm-hub-env" && data.common && data.models) {
      const rolesFromMsg = {};
      for (const [role, entry] of Object.entries(data.models)) rolesFromMsg[role] = { entry };
      storedEnv = Object.assign({}, storedEnv || {}, {
        env: data.common,
        roles: Object.assign((storedEnv && storedEnv.roles) || {}, rolesFromMsg),
      });
      applyStoredEnv();
    }
  });
}

init().catch((err) => toast(t("chapter.toast.initFailed") + err.message, true));
