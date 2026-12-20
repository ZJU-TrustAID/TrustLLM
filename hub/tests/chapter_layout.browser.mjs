// 在第 6、7 章服务已就绪时运行。检查切换过程中的每帧宽度和常驻文档。
import assert from "node:assert/strict";
import { launch } from "./cdp_browser.mjs";

const base = process.env.HUB_TEST_URL || "http://127.0.0.1:8680";
const browser = await launch();
try {
  const page = await browser.connect();
  await page.goto(base + "/");
  await page.waitFor("document.querySelector('.side-item[data-toolkit=marksec]')", "章节导航");
  const chapters = ["hallullm", "marksec"];
  for (const toolkit of chapters) {
    await page.evaluate(`Shell.itemEls.${toolkit}.click()`);
    await page.waitFor(`Workbench.active?.toolkit === "${toolkit}" &&
      Workbench.active.frame?.contentWindow.location.pathname.startsWith("/proxy/") &&
      Workbench.active.frame.contentDocument.readyState === "complete"`, toolkit);
    await page.evaluate(`Workbench.active.frame.contentDocument.body.dataset.testChapter = "${toolkit}"`);
  }
  for (const toolkit of [...chapters, ...chapters]) {
    const widths = await page.evaluate(`(async () => {
      const slots = document.getElementById("embed-slots");
      const widths = new Set([slots.offsetWidth]);
      Shell.itemEls.${toolkit}.click();
      const start = performance.now();
      do {
        widths.add(slots.offsetWidth);
        await new Promise(resolve => requestAnimationFrame(resolve));
      } while (performance.now() - start < 300);
      return [...widths];
    })()`);
    assert.ok(widths[0] > 0);
    assert.equal(widths.length, 1, toolkit + " 切换时主区宽度变化 " + widths);
    assert.equal(await page.evaluate("Workbench.active.frame.contentDocument.body.dataset.testChapter"), toolkit);
  }
  assert.equal(await page.evaluate("!!document.querySelector('#config-panel, #yaml-modal, #marksec-drawer-mask')"), false);
  page.close();
  console.log("PASS: HalluLLM / MarkSec 切换时宽度稳定，章节文档保留");
} finally {
  browser.proc.kill();
}
