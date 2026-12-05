// 常驻外壳的浏览器测试：切换章节不销毁 iframe、重置重载 iframe（带 ?reset=1）、停止销毁 iframe、
// 旧链接 chapter.html 跳转、整页刷新回到初始状态。
//
//   CHROMIUM_PATH  浏览器可执行文件（不设时在 ~/.cache/ms-playwright 下找）
//   HUB_TEST_URL   正在运行的 hub，默认 http://127.0.0.1:8680
// 运行：node tests/shell_persistence.browser.mjs
// 只使用两个轻量章节（alignment / datamark，纯标准库前端服务）；会启动并最后停掉 datamark 的服务。
import assert from "node:assert/strict";
import { launch } from "./cdp_browser.mjs";

const base = process.env.HUB_TEST_URL || "http://127.0.0.1:8680";
const A = "alignment", B = "datamark";

const browser = await launch();
const page = await browser.connect();
try {
  await page.send("Page.enable");
  await page.send("Runtime.enable");
  await page.send("Page.addScriptToEvaluateOnNewDocument", { source: `
    window.__hubErrors = [];
    if (window.top === window) window.addEventListener("error", (e) => window.__hubErrors.push(String(e.message || e.error)));
    localStorage.removeItem("hub.lang.v1");
  ` });

  const slot = (toolkit) => `document.querySelector('.embed-slot[data-toolkit="${toolkit}"]')`;
  // 加括号：这样 "frameExpr.xxx = …" 不会把 && 的左边当成赋值目标
  const frameExpr = (toolkit) => `(${slot(toolkit)} && ${slot(toolkit)}.querySelector('iframe'))`;
  // iframe 元素一挂上就存在，但那时里面还是 about:blank；要等章节真实文档加载完才能在里面留痕迹
  const frameReady = (toolkit) => `${frameExpr(toolkit)} && ${frameExpr(toolkit)}.contentDocument && ${frameExpr(toolkit)}.contentDocument.readyState === 'complete' && !!${frameExpr(toolkit)}.contentDocument.body && ${frameExpr(toolkit)}.contentWindow.location.pathname.startsWith('/proxy/')`;

  // 1. 打开总览
  await page.goto(base + "/");
  await page.waitFor("document.querySelectorAll('.side-item').length >= 2", "侧栏");
  assert.equal(await page.evaluate("document.getElementById('view-overview').hidden"), false);
  assert.equal(await page.evaluate("document.getElementById('view-chapter').hidden"), true);
  assert.equal(await page.evaluate("location.pathname"), "/");

  // 2. 侧栏进入章节 A（页内切换，不整页跳转），等它的常驻 iframe 出现，并在里面留下痕迹
  await page.evaluate(`document.querySelector('.side-item[data-toolkit="${A}"]').click()`);
  await page.waitFor(`location.search === '?toolkit=${A}' && !document.getElementById('view-chapter').hidden`, "进入章节 A");
  await page.waitFor(frameReady(A), "章节 A 的 iframe", 180000);
  await page.evaluate(`${frameExpr(A)}.contentWindow.__hubTestMarker = 'kept'; ${frameExpr(A)}.contentDocument.body.dataset.hubTest = 'kept'; window.__frameA = ${frameExpr(A)};`);
  assert.equal(await page.evaluate("document.getElementById('btn-reset').disabled"), false);

  // 3. 切到章节 B：A 的 iframe 还在（同一个元素）、只是隐藏；B 自动启动并拿到自己的 iframe
  await page.evaluate(`document.querySelector('.side-item[data-toolkit="${B}"]').click()`);
  await page.waitFor(`location.search === '?toolkit=${B}'`, "进入章节 B");
  assert.equal(await page.evaluate(`${slot(A)}.hidden`), true);
  assert.equal(await page.evaluate(`${frameExpr(A)} === window.__frameA`), true, "切走后章节 A 的 iframe 必须还是同一个元素");
  await page.waitFor(frameReady(B), "章节 B 的 iframe", 180000);
  assert.equal(await page.evaluate(`${frameExpr(B)} === window.__frameA`), false);
  assert.equal(await page.evaluate(`document.querySelectorAll('#embed-slots iframe').length`), 2);

  // 4. 切回 A：iframe 未重建，痕迹还在
  await page.evaluate(`document.querySelector('.side-item[data-toolkit="${A}"]').click()`);
  await page.waitFor(`location.search === '?toolkit=${A}'`, "回到章节 A");
  assert.equal(await page.evaluate(`${frameExpr(A)} === window.__frameA`), true, "切回后 iframe 不能被重建");
  assert.equal(await page.evaluate(`${frameExpr(A)}.contentWindow.__hubTestMarker`), "kept");
  assert.equal(await page.evaluate(`${frameExpr(A)}.contentDocument.body.dataset.hubTest`), "kept");
  assert.equal(await page.evaluate(`${slot(A)}.hidden`), false);
  assert.equal(await page.evaluate(`${slot(B)}.hidden`), true);
  assert.equal(await page.evaluate(`${frameExpr(B)} === null`), false, "章节 B 的 iframe 在后台仍然活着");

  // 5. 重置：确认框取消 → 不变；确认 → iframe 重建、地址带 reset=1，加载后被 hub 去掉
  page.setDialogAccept(false);
  await page.evaluate("document.getElementById('btn-reset').click()");
  await new Promise((r) => setTimeout(r, 500));
  assert.equal(await page.evaluate(`${frameExpr(A)} === window.__frameA`), true, "取消重置不能动 iframe");
  page.setDialogAccept(true);
  await page.evaluate("document.getElementById('btn-reset').click()");
  await page.waitFor(`${frameExpr(A)} && ${frameExpr(A)} !== window.__frameA && ${frameExpr(A)}.src.includes('reset=1')`, "重置后新建 iframe");
  await page.waitFor(`${frameReady(A)} && ${frameExpr(A)}.contentWindow.location.search.indexOf('reset=') === -1 && ${frameExpr(A)}.contentDocument.body.dataset.hubTest === undefined && ${frameExpr(A)}.contentWindow.__hubTestMarker === undefined`, "重置后 reset 参数被清掉、旧痕迹消失", 60000);
  assert.equal(await page.evaluate(`${frameExpr(B)} === null`), false, "重置 A 不影响 B");

  // 6. 总览：所有 iframe 隐藏但都活着；浏览器后退能回到章节
  await page.evaluate("document.querySelector('.side-item[data-home]').click()");
  await page.waitFor("location.search === '' && !document.getElementById('view-overview').hidden", "回到总览");
  assert.equal(await page.evaluate("document.querySelectorAll('#embed-slots iframe').length"), 2);
  await page.send("Runtime.evaluate", { expression: "history.back()" });
  await page.waitFor(`location.search === '?toolkit=${A}' && !document.getElementById('view-chapter').hidden`, "后退回到章节 A");

  // 7. 停止章节 B：服务停掉、iframe 销毁、回到占位；A 不受影响
  await page.evaluate(`document.querySelector('.side-item[data-toolkit="${B}"]').click()`);
  await page.waitFor(`location.search === '?toolkit=${B}'`, "进入章节 B");
  await page.waitFor("document.getElementById('btn-server-stop').disabled === false", "B 的停止按钮可用", 30000);
  await page.evaluate("document.getElementById('btn-server-stop').click()");
  await page.waitFor(`${frameExpr(B)} === null && ${slot(B)}.querySelector('.embed-placeholder') !== null`, "停止后 B 的 iframe 被销毁", 60000);
  assert.equal(await page.evaluate(`${frameExpr(A)} === null`), false, "停止 B 不影响 A");
  assert.equal(await page.evaluate("document.getElementById('btn-reset').disabled"), true);

  // 8. 旧链接兼容：chapter.html 原样转到新地址
  await page.goto(`${base}/chapter.html?toolkit=${A}&lang=zh`);
  await page.waitFor(`location.pathname === '/' && location.search === '?toolkit=${A}&lang=zh'`, "chapter.html 跳转");
  await page.waitFor(frameReady(A), "刷新后章节 A 的 iframe", 120000);
  assert.equal(await page.evaluate("document.querySelectorAll('#embed-slots iframe').length"), 1, "整页刷新后所有章节回到初始状态");

  // 9. 整页刷新：按 URL 回到当前章节，不残留其它章节
  await page.send("Page.reload");
  await page.waitFor(`document.readyState === 'complete' && ${frameReady(A)}`, "刷新后重建章节 A", 120000);
  assert.equal(await page.evaluate("document.querySelectorAll('#embed-slots iframe').length"), 1);

  const errors = await page.evaluate("window.__hubErrors");
  assert.deepEqual(errors, [], "hub 顶层文档不能有未捕获异常");
  assert.deepEqual(page.pageErrors, []);
  console.log("PASS: 切换章节保留 iframe、重置重载、停止销毁、总览/后退、chapter.html 跳转、整页刷新");
} finally {
  page.close();
  browser.proc.kill();
}
