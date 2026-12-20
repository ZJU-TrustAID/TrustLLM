/* 总览视图：环境表单（shell 共用渲染）、章节卡片 */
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
    await Shell.init();
    if (Shell.chapterError) throw Shell.chapterError;
    chapters = Shell.chapters;
  } catch (err) {
    for (const target of [grid, document.getElementById("chapter-loading")]) {
      target.replaceChildren(
        el("p", { class: "muted" }, t("overview.chapters.error") + err.message),
        el("button", { class: "btn small", onclick: () => location.reload() }, t("chapter.retry")),
      );
    }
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
      // 页内进入章节：不整页跳转，各章 iframe 才能常驻
      card.addEventListener("click", () => Shell.navigate(chapter.toolkit));
    }
    grid.append(card);
  }
  if (!chapters.length) grid.innerHTML = `<p class='muted'>${t("overview.chapters.empty")}</p>`;
}

function init() {
  document.title = t(Shell.toolkitFromUrl() ? "page.title.chapter" : "page.title.index");
  Shell.init();
  renderEnvForm(document.getElementById("env-form"), () => Shell.renderTopbar());
  loadChapters();
}

init();
