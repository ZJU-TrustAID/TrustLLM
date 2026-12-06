// Browser audit: see browser-audit.md for setup and real-model requirements.
const OUTPUT = process.env.AUDIT_OUTPUT || "/tmp/hallucination-audit";
require("fs").mkdirSync(OUTPUT, { recursive: true });
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const fs = require("fs");
const assert = require("node:assert/strict");
const base = process.env.DEMO_URL || "http://127.0.0.1:8765";
const results = [];
async function check(name, fn) {
  try {
    await fn();
    results.push({ name, ok: true });
    console.log("PASS", name);
  } catch (e) {
    results.push({ name, ok: false, error: e.message });
    console.log("FAIL", name, e.message);
  }
  fs.writeFileSync(
    `${OUTPUT}/preset-results.json`,
    JSON.stringify(results, null, 2),
  );
}
(async () => {
  const b = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROMIUM_EXECUTABLE || undefined,
    args: ["--no-sandbox"],
  });
  const p = await b.newPage({ viewport: { width: 1440, height: 1100 } });
  p.setDefaultTimeout(8000);
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  await p.addInitScript(() =>
    localStorage.setItem("update.test.remote", "1.0.2"),
  );
  await p.route("**/api/real/config", (r) => r.fulfill({ json: {} }));
  await p.goto(base);
  await p.waitForFunction(() => hlState.data?.themes.length);
  await check("preset parameters scroll without resizing chat", async () => {
    await p.setViewportSize({ width: 1440, height: 500 });
    try {
      await p.waitForTimeout(100);
      const before = (await p.locator(".hl-box-chat").boundingBox()).height;
      await p.locator(".hl-cat summary").first().click();
      await p.locator(".hl-cat").first().locator(".hl-option").first().click();
      await p.waitForFunction(() => hlState.methodKey === "mtp");
      assert(Math.abs((await p.locator(".hl-box-chat").boundingBox()).height - before) <= 1);
      assert(await p.locator(".hl-box-params").evaluate((node) => node.scrollHeight > node.clientHeight));
    } finally {
      await p.evaluate(() => { hlState.methodKey = ""; hlRenderAll(); });
      await p.setViewportSize({ width: 1440, height: 1100 });
    }
  });
  for (const lang of ["zh", "en"]) {
    if (lang === "en") {
      await Promise.all([
        p.waitForEvent("load"),
        p.locator("#lang-toggle button").filter({ hasText: "EN" }).click(),
      ]);
      await p.waitForFunction(
        () =>
          typeof hlState !== "undefined" &&
          hlState.data?.themes.length &&
          document.documentElement.lang.startsWith("en"),
      );
    }
    const themes = await p.evaluate(() => hlState.data.themes);
    for (const theme of themes) {
      // Choose via the actual popover on a tab that offers the theme: a theme shows up in a
      // tab only when at least one method displayed there is available for it (long_answer is
      // FActScore-only, so it appears on the black-box tab).
      const themeCat = await p.evaluate((theme) => {
        const tabs = ["whitebox", "blackbox", "mitigation"];
        return tabs.findIndex((tab) =>
          HL_PAGE_METHOD_GROUPS[tab]
            .flatMap((g) => g.keys)
            .some((k) => !HL_HIDDEN_METHODS.has(k) && theme.available[tab === "mitigation" ? "mitigation" : "detection"].includes(k)),
        );
      }, theme);
      if (
        (await p.evaluate(() => hlState.pageId)) !==
        ["whitebox", "blackbox", "mitigation"][themeCat]
      ) {
        await p.locator(".hl-cat summary").nth(themeCat).click();
        await p.waitForTimeout(100);
      }
      await p.locator(".hl-composer-add").click();
      await p.locator(".hl-pop-item").filter({ hasText: theme.prompt }).click();
      await p.locator(".hl-composer-send").click();
      await p.waitForFunction(() => !hlDerived().busy);
      for (const cat of ["whitebox", "blackbox", "mitigation"]) {
        const methods = await p.evaluate(
          ({ cat, theme }) =>
            HL_PAGE_METHOD_GROUPS[cat]
              .flatMap((g) => g.keys)
              .filter(
                (k) =>
                  !HL_HIDDEN_METHODS.has(k) &&
                  theme.available[
                    cat === "mitigation" ? "mitigation" : "detection"
                  ].includes(k),
              ),
          { cat, theme },
        );
        for (const method of methods)
          await check(`preset ${lang} ${theme.id} ${method}`, async () => {
            const idx = ["whitebox", "blackbox", "mitigation"].indexOf(cat);
            if (
              !(
                (await p.locator(".hl-cat").nth(idx).getAttribute("open")) !==
                null
              )
            )
              await p.locator(".hl-cat summary").nth(idx).click();
            const title = await p.evaluate(
              ({ cat, method }) =>
                hlDisplayName(
                  hlState.data[
                    HL_PAGE_DEFS.find((x) => x.id === cat).methodsKey
                  ].find((x) => x.key === method),
                ),
              { cat, method },
            );
            await p
              .locator(".hl-option")
              .filter({ hasText: title })
              .filter({ visible: true })
              .click();
            if (await p.evaluate(() => hlDerived().needsSamples)) {
              await p.locator(".hl-sampling input").fill("2");
              await p.locator(".hl-sampling button").click();
              await p.waitForFunction(
                () => hlDerived().sampled && !hlState.sampling,
              );
            }
            await p.locator(".hl-side-foot > .hl-run").click();
            await p.waitForFunction(() => !hlState.running);
            assert.equal(await p.evaluate(() => hlState.runError), "");
            assert.equal(
              await p.evaluate(() => hlDerived().activeResult.methodKey),
              method,
            );
            /* 结果展示框与检测/缓解过程框同时渲染:过程框 = 方法原理（教材链接挂在标题行）+ 步骤框；
               方法选择框里不再放教材链接 */
            assert.equal(await p.locator(".hl-box-process .hl-principle").count(), 1);
            assert.equal(await p.locator(".hl-box-process .hl-steps").count(), 1);
            assert.equal(await p.locator(".hl-box-process .hl-principle-head .hl-paper-link").count(), 1);
            assert.equal(await p.locator(".hl-box-side .hl-paper-link").count(), 0);
          });
      }
    }
    await check(
      `preset ${lang} result tabs, answer target, mode preservation`,
      async () => {
        await p.locator('.hl-msg-row[role="button"]').first().click();
        await p.locator(".hl-result-tab").first().click();
        const n = await p.evaluate(() => hlState.records.length);
        await p.locator("#mode-live").click();
        await p.locator("#mode-demo").click();
        assert.equal(await p.evaluate(() => hlState.records.length), n);
        const rows = p.locator('.hl-msg-row[role="button"]');
        if (await rows.count()) {
          await rows.first().click();
          await rows.last().click();
        }
      },
    );
    await p.screenshot({
      path: `${OUTPUT}/preset-${lang}.png`,
      fullPage: true,
    });
  }
  await check("browser page errors", () => assert.deepEqual(errors, []));
  await b.close();
  process.exitCode = results.some((x) => !x.ok) ? 1 : 0;
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
