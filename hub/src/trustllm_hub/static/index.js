/* 总览页：环境表单（shell 共用渲染）、章节卡片、运行历史 */
"use strict";

function describeEntry(entry) {
  if (entry.source === "local_path") return `${t("summary.local")} ${entry.path || ""}`;
  if (entry.source === "hf") return `HuggingFace ${entry.repo || ""}`;
  return `API ${entry.api ? entry.api.model : ""}`;
}

async function loadChapters() {
  const grid = document.getElementById("chapter-grid");
  grid.innerHTML = `<p class='muted'>${t("overview.loading")}</p>`;
  let chapters;
  try {
    chapters = Shell.chapters.length ? Shell.chapters : await HUB.get("/api/chapters");
  } catch (err) {
    grid.innerHTML = `<p class="muted">${t("overview.chapters.error")}${escapeHtml(err.message)}</p>`;
    return;
  }
  grid.innerHTML = "";
  for (const chapter of chapters) {
    const card = el("div", { class: "chapter-card" + (chapter.enabled ? "" : " disabled") });
    card.append(
      el("div", { class: "num" }, `Chapter ${chapter.chapter}`),
      el("div", { class: "name" }, chapterTitle(chapter)),
      el("div", { class: "brief" }, chapterBrief(chapter)),
      el("div", { class: "meta" },
        el("span", null, chapter.toolkit),
        chapter.version ? el("span", { class: "chip gray" }, `v${chapter.version}`) : null,
        chapter.enabled
          ? el("span", { class: "chip dark" }, t("overview.chapter.enter"))
          : el("span", { class: "chip gray" }, t("overview.chapter.building"))),
    );
    if (chapter.enabled) {
      card.addEventListener("click", () => { location.href = `chapter.html?toolkit=${chapter.toolkit}`; });
    }
    grid.append(card);
  }
  if (!chapters.length) grid.innerHTML = `<p class='muted'>${t("overview.chapters.empty")}</p>`;
}

async function loadHistory() {
  const box = document.getElementById("history");
  let runs;
  try {
    runs = await HUB.get("/api/runs?limit=8");
  } catch (err) {
    box.innerHTML = `<p class="muted">${t("overview.history.error")}${escapeHtml(err.message)}</p>`;
    return;
  }
  box.innerHTML = "";
  if (!runs.length) {
    box.append(el("p", { class: "empty" }, t("overview.history.empty")));
    return;
  }
  for (const run of runs) {
    box.append(el("div", { class: "history-item" },
      el("span", { html: stateChip(run.state) }),
      el("span", { class: "sess" }, run.session),
      el("span", { class: "muted" }, tf("overview.history.item", { chapter: run.chapter, toolkit: run.toolkit || "" })),
      el("span", { class: "spacer" }),
      el("a", { href: `run.html?session=${run.session}` }, t("overview.history.view"))));
  }
}

function init() {
  Shell.init(null);
  renderEnvForm(document.getElementById("env-form"), () => Shell.renderTopbar(null));
  loadChapters();
  loadHistory();
}

init();
