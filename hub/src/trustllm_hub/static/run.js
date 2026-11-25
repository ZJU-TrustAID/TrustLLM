/* 运行页：日志轮询、状态刷新、结果渲染 */
"use strict";

const session = qs("session");
const logPane = document.getElementById("log-pane");
let logOffset = 0;
let lastState = "running";
let timer = null;

async function refresh() {
  let status;
  try {
    status = await HUB.get(`/api/runs/${session}`);
  } catch (err) {
    logPane.textContent = t("run.toast.loadFailed") + err.message;
    stopPolling();
    return;
  }
  document.title = tf("run.title", { session, chapter: status.chapter, title: chapterTitle(status) });
  document.getElementById("session-id").textContent = tf("run.sessionLine", { session, chapter: status.chapter, title: chapterTitle(status) });
  document.getElementById("state-chip").innerHTML = stateChip(status.state);
  document.getElementById("elapsed").textContent =
    fmtElapsed(status.started_at, status.ended_at ? status.ended_at : (status.state === "running" ? null : status.started_at));
  document.getElementById("btn-stop").disabled = status.state !== "running";

  if (status.state !== lastState && lastState === "running") {
    if (status.state === "succeeded") toast(t("run.toast.done"));
    else if (status.state === "failed") toast(t("run.toast.failed"), true);
  }
  lastState = status.state;

  await pullLog(status.state);
  if (status.config) {
    document.getElementById("yaml-view").value = yamlStringify(status.config);
  }
  if (status.state !== "running") {
    stopPolling();
    renderResult(status);
  }
}

async function pullLog(state) {
  try {
    const data = await HUB.get(`/api/runs/${session}/logs?offset=${logOffset}&wait=2`);
    if (data.text) {
      const stick = logPane.scrollTop + logPane.clientHeight >= logPane.scrollHeight - 30;
      logPane.textContent += data.text;
      if (stick) logPane.scrollTop = logPane.scrollHeight;
      logOffset = data.offset;
    }
    document.getElementById("log-hint").textContent =
      state === "running" ? t("run.log.streaming") : t("run.log.ended");
  } catch (err) { /* transient */ }
}

function stopPolling() {
  if (timer) { clearInterval(timer); timer = null; }
}

function yamlStringify(config) {
  // 后端返回的 config 是已校验的 dict；这里仅作展示（后端已提供原始 YAML 下载）
  return JSON.stringify(config, null, 2);
}

function renderResult(status) {
  const result = status.result;
  const card = document.getElementById("result-card");
  const body = document.getElementById("result-body");
  const artifacts = document.getElementById("artifacts");
  if (!result) {
    if (status.state === "succeeded") {
      card.style.display = "";
      body.innerHTML = `<p class='muted'>${t("run.result.noFile")}</p>`;
    }
    return;
  }
  card.style.display = "";
  body.innerHTML = "";
  if (result.summary) {
    body.append(el("p", { style: "font-weight:600;margin:0 0 12px" }, result.summary));
  }
  renderBlocks(body, result.blocks);
  if (status.state === "failed" && result.error) {
    body.append(el("p", { class: "muted", style: "color:var(--bad)" }, result.error));
  }
  artifacts.innerHTML = "";
  const names = new Set(["result.json", ...(result.artifacts || []).map((a) => a.name || a)]);
  for (const name of names) {
    artifacts.append(el("a", { class: "btn small", href: `/api/runs/${session}/artifacts/${encodeURIComponent(name)}` }, t("run.download") + name));
  }
}

document.getElementById("btn-stop").addEventListener("click", async () => {
  try {
    await HUB.post(`/api/runs/${session}/stop`);
    toast(t("run.toast.stopSent"));
  } catch (err) { toast(err.message, true); }
  refresh();
});
document.getElementById("btn-yaml-view").addEventListener("click", () => {
  document.getElementById("yaml-modal").style.display = "flex";
});
document.getElementById("btn-yaml-close").addEventListener("click", () => {
  document.getElementById("yaml-modal").style.display = "none";
});

/* 渲染共用骨架（左侧章节目录 + 顶栏），并加返回按钮；章节目录到位后再取运行状态，
   这样标题能用上当前语言的章节名 */
document.getElementById("btn-back").addEventListener("click", () => {
  if (document.referrer && document.referrer !== location.href) history.back();
  else location.href = "run.html";
});
Shell.init(null).then(() => {
  refresh();
  timer = setInterval(refresh, 1500);
});
