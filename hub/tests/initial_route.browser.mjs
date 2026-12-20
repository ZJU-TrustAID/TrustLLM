// 在浏览器中暂停章节列表响应，检查首次绘制、刷新和路由回退。
// HUB_TEST_URL=http://127.0.0.1:8680 node tests/initial_route.browser.mjs
import assert from "node:assert/strict";
import { launch } from "./cdp_browser.mjs";

const base = process.env.HUB_TEST_URL || "http://127.0.0.1:8680";
const browser = await launch();
try {
  const page = await browser.connect();
  await page.send("Page.enable");
  await page.send("Page.addScriptToEvaluateOnNewDocument", { source: `
    if (window === top) {
      window.overviewPainted = false;
      window.sampleCount = 0;
      function sample() {
        if (document.getElementById("view-overview")?.getClientRects().length) overviewPainted = true;
        if (document.getElementById("chapter-loading")?.getClientRects().length) sampleCount++;
        requestAnimationFrame(sample);
      }
      requestAnimationFrame(sample);
      const fetchOriginal = window.fetch;
      window.fetch = async (url, options) => {
        if (url === "/api/chapters") {
          const fail = await new Promise(resolve => window.releaseList = resolve);
          if (fail) return new Response("{}", {status: 503});
          return Response.json([{toolkit:"marksec", chapter:7, title:"文本水印", enabled:true}]);
        }
        if (url === "/api/chapters/marksec/server") return Response.json({state:"stopped"});
        return fetchOriginal(url, options);
      };
    }
  ` });
  const visible = id => `!!document.getElementById("${id}")?.getClientRects().length`;
  const pending = async () => {
    await page.waitFor("window.releaseList && sampleCount >= 5", "章节加载占位");
    assert.equal(await page.evaluate("overviewPainted"), false);
    assert.equal(await page.evaluate(visible("view-overview")), false);
    assert.equal(await page.evaluate("document.title.includes('总览')"), false);
  };
  const openChapter = async () => {
    await pending();
    await page.evaluate("releaseList(false)");
    await page.waitFor(visible("view-chapter"), "章节视图");
    assert.equal(await page.evaluate("overviewPainted"), false);
    assert.equal(await page.evaluate(visible("chapter-loading")), false);
  };
  await page.goto(base + "/?toolkit=marksec");
  await openChapter();
  await page.send("Page.reload");
  await openChapter();
  await page.evaluate("Shell.itemEls.__home.click()");
  await page.waitFor(visible("view-overview"), "返回总览");
  await page.evaluate("history.back()");
  await page.waitFor(visible("view-chapter"), "后退回章节");

  await page.goto(base + "/?toolkit=marksec&lang=en");
  await pending();
  await page.evaluate("releaseList(true)");
  await page.waitFor("document.querySelector('#chapter-loading button')?.textContent === 'Retry'", "加载失败提示");
  assert.equal(await page.evaluate("overviewPainted"), false);
  await page.evaluate("document.querySelector('#chapter-loading button').click()");
  await page.waitFor("!document.querySelector('#chapter-loading button')", "重新加载");
  await openChapter();

  await page.goto(base + "/?toolkit=unknown");
  await pending();
  await page.evaluate("releaseList(false)");
  await page.waitFor(visible("view-overview"), "无效章节回退");
  await page.goto(base + "/");
  await page.waitFor("window.releaseList && overviewPainted", "总览直接显示");
  assert.equal(await page.evaluate("sampleCount"), 0);
  await page.evaluate("releaseList(false)");
  await page.waitFor("document.querySelector('.chapter-card')", "总览章节卡片");
  page.close();
  console.log("PASS: 章节直达、刷新、后退、请求失败重试、无效章节及总览首屏");
} finally {
  browser.proc.kill();
}
