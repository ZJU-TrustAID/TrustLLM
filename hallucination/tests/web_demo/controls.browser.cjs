// Browser audit: see browser-audit.md for setup and real-model requirements.
const OUTPUT = process.env.AUDIT_OUTPUT || "/tmp/hallucination-audit";
require("fs").mkdirSync(OUTPUT, { recursive: true });
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const assert = require("node:assert/strict");
const fs = require("fs");
const out = [];
async function check(name, fn) {
  try {
    await fn();
    out.push({ name, ok: true });
    console.log("PASS", name);
  } catch (e) {
    out.push({ name, ok: false, error: e.message });
    console.log("FAIL", name, e.message);
  }
  fs.writeFileSync(
    `${OUTPUT}/controls-results.json`,
    JSON.stringify(out, null, 2),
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
  const configs = [];
  // Config requests are inspected without altering the concurrently running model test.
  await p.route("**/api/real/config", async (r) => {
    configs.push(r.request().postDataJSON());
    await r.fulfill({ json: {} });
  });
  await p.addInitScript(() => {
    if (!localStorage.getItem("update.test.remote"))
      localStorage.setItem("update.test.remote", "1.0.2");
  });
  await p.goto(process.env.DEMO_URL || "http://127.0.0.1:8765");
  await p.locator("#mode-live").click();
  await p.waitForTimeout(1000);
  await check("streamed answer retains its generation evidence key", async () => {
    const q = await b.newPage();
    try {
      let detectPayload = null;
      await q.route("**/api/real/config", (route) => route.fulfill({ json: {} }));
      await q.route("**/api/real/generate_stream", (route) => route.fulfill({
        contentType: "application/x-ndjson",
        body: '{"token":"answer"}\n{"done":true,"response":"answer","num_tokens":1,"latency_seconds":0.1,"generation_key":"saved-key","generation_model":"fake-model","generation_dtype":"auto"}\n',
      }));
      await q.route("**/api/real/detect", (route) => {
        detectPayload = route.request().postDataJSON();
        return route.fulfill({ json: { id: "fake-job" } });
      });
      await q.route("**/api/real/job", (route) => route.fulfill({ json: {
        state: "done", result: { prompt: "same prompt", response: "answer",
          final: { method: "mtp", score: 0.9, risk: 0.1 }, latency_seconds: 0.1 },
        log: [{ stage: "detect", text: "saved score from selected answer", t: 0.1 }],
      } }));
      await q.goto(process.env.DEMO_URL || "http://127.0.0.1:8765");
      await q.locator("#mode-live").click();
      await q.locator("#rd-prompt").fill("same prompt");
      await q.locator("#rd-prompt").press("Shift+Enter");
      assert.equal(await q.locator("#rd-prompt").inputValue(), "same prompt\n");
      assert.equal(await q.evaluate(() => state.records.length), 0);
      await q.locator("#rd-prompt").press("Enter");
      await q.waitForFunction(() => state.records.length === 1);
      assert.equal(await q.evaluate(() => state.records[0].generationKey), "saved-key");
      assert.equal(await q.evaluate(() => state.records[0].generationModel), "fake-model");
      assert.equal(await q.locator("#rd-prompt").evaluate((node) => getComputedStyle(node).scrollbarWidth), "none");
      await q.locator(".rd-cat summary").first().click();
      await q.locator(".rd-cat").first().locator(".rd-method").first().click();
      await q.locator("#rd-btn-run").click();
      await q.waitForFunction(() => !state.busy);
      assert.equal(detectPayload.response, "answer");
      assert.equal(detectPayload.generation_key, "saved-key");
      assert.equal(detectPayload.prompt, "same prompt");
      assert.match(await q.locator("#rd-runlog-list").innerText(), /saved score from selected answer/);
    } finally {
      await q.close();
    }
  });
  await check("preset Enter sends the selected read-only question", async () => {
    const q = await b.newPage();
    try {
      await q.goto(process.env.DEMO_URL || "http://127.0.0.1:8765");
      await q.waitForFunction(() => hlState.data?.themes.length);
      await q.evaluate(() => { hlDerived().theme.response = "ok"; });
      const input = q.locator(".hl-composer-input");
      assert(await input.evaluate((node) => node.readOnly));
      await input.press("Shift+Enter");
      assert.equal(await q.evaluate(() => hlState.records.length), 0);
      await input.press("Enter");
      await q.waitForFunction(() => hlState.records.length === 1);
    } finally {
      await q.close();
    }
  });
  await check("environment step number matches panel numbers", async () => {
    const weights = await p.evaluate(() => [
      getComputedStyle(document.querySelector("#env-card .ec-no")).fontWeight,
      getComputedStyle(document.querySelector(".rd-panel-chat .tab-no")).fontWeight,
    ]);
    assert.equal(weights[0], weights[1]);
  });
  await check("prompt-level results are shared but answer-level results are not", async () => {
    const scopes = await p.evaluate(() => {
      const first = { id: "scope-a", prompt: "same prompt", response: "first", generationModel: "m", generationDtype: "auto" };
      const second = { id: "scope-b", prompt: "same prompt", response: "second", generationModel: "m", generationDtype: "auto" };
      const otherModel = { id: "scope-c", prompt: "same prompt", response: "third", generationModel: "other", generationDtype: "auto" };
      state.method = "eigenscore";
      const question = detectionItem({ final: { risk: 0.4 } }, "whitebox");
      state.method = "mtp";
      const answer = detectionItem({ final: { risk: 0.2 } }, "whitebox");
      state.resultsByPrompt[questionKey(first)] = [question];
      state.resultsByRecord[first.id] = [answer];
      const result = {
        questionTitle: question.title,
        first: resultsForTarget(first).map((item) => item.method),
        second: resultsForTarget(second).map((item) => item.method),
        otherModel: resultsForTarget(otherModel).map((item) => item.method),
      };
      state.resultsByPrompt = {};
      state.resultsByRecord = {};
      state.method = null;
      return result;
    });
    assert.match(scopes.questionTitle, /问题级/);
    assert.deepEqual(scopes.first, ["mtp", "eigenscore"]);
    assert.deepEqual(scopes.second, ["eigenscore"]);
    assert.deepEqual(scopes.otherModel, []);
  });
  await check("live method menu floats and closes outside", async () => {
    const side = p.locator(".rd-panel-side");
    const chat = p.locator(".rd-panel-chat");
    const before = (await side.boundingBox()).height;
    const chatBefore = (await chat.boundingBox()).height;
    await p.locator(".rd-cat summary").first().click();
    await p.waitForFunction(() => state.catExpanded);
    assert(await p.locator(".rd-cat-body").first().isVisible());
    assert(Math.abs((await side.boundingBox()).height - before) <= 1);
    await p.locator(".rd-cat").first().locator(".rd-method").first().click();
    await p.waitForFunction(() => !state.catExpanded && state.method);
    assert(Math.abs((await side.boundingBox()).height - before) <= 1);
    assert(Math.abs((await chat.boundingBox()).height - chatBefore) <= 1);
    await p.evaluate(() => {
      state.tab = "mitigation";
      state.method = "iti";
      renderMethods();
      renderParams();
      updateSamplingCard();
    });
    assert(Math.abs((await chat.boundingBox()).height - chatBefore) <= 1);
    assert(await p.locator(".rd-panel-params").evaluate((node) => node.scrollHeight > node.clientHeight));
    await p.evaluate(() => switchTab("whitebox"));
    await p.locator(".rd-cat summary").first().click();
    await p.waitForFunction(() => state.catExpanded);
    await p.locator(".rd-panel-chat .rd-panel-title").click();
    await p.waitForFunction(() => !state.catExpanded);
    assert.equal(await p.locator(".rd-cat[open]").count(), 0);
  });
  const main = p.locator(".ec-role").nth(0);
  await check("environment device/dtype/seed auto sync", async () => {
    await p.locator(".ec-row select").nth(0).selectOption("cuda:3");
    await p.locator(".ec-row select").nth(1).selectOption("float32");
    await p.locator(".ec-row input").fill("42");
    await p.locator(".ec-row input").dispatchEvent("change");
    await p.waitForTimeout(600);
    assert.equal(configs.at(-1).seed, 42);
    assert.equal(configs.at(-1).device, "cuda:3");
    assert.equal(configs.at(-1).dtype, "float32");
  });
  await check("environment idle release auto sync", async () => {
    // The card finishes initialising only after the device list arrives; the idle field is attached then.
    const idle = p.locator("#ec-idle-minutes");
    await idle.waitFor({ state: "attached", timeout: 30000 });
    assert.equal(await idle.inputValue(), "0");
    await idle.fill("15");
    await idle.dispatchEvent("change");
    await p.waitForTimeout(600);
    assert.equal(configs.at(-1).idle_unload_minutes, 15);
    assert.equal(
      await p.evaluate(() => localStorage.getItem("envcard.hallucination.idle.v1")),
      "15",
    );
    await idle.fill("-1");
    await idle.dispatchEvent("change"); // invalid: back to the saved value, nothing synced
    assert.equal(await idle.inputValue(), "15");
    await idle.fill("0");
    await idle.dispatchEvent("change");
    await p.waitForTimeout(600);
    assert.equal(configs.at(-1).idle_unload_minutes, 0);
  });
  await check(
    "local model combobox filter, keyboard and selection",
    async () => {
      await main.locator('input[value="local_path"]').check();
      const input = main.locator('input[type="text"]');
      await input.fill("SmolLM2");
      await input.press("ArrowDown");
      await input.press("Enter");
      assert.match(await input.inputValue(), /\/SmolLM2-135M-Instruct$/);
    },
  );
  await check("local model validation and bad path", async () => {
    await p.locator(".ec-primary").click();
    await p.waitForTimeout(300);
    assert.match(
      await p.locator(".ec-validate-result").innerText(),
      /校验通过/,
    );
    const input = main.locator('input[type="text"]');
    await input.fill("/missing-audit-model");
    await input.dispatchEvent("change");
    await p.locator(".ec-primary").click();
    await p.waitForTimeout(300);
    assert.match(await p.locator(".ec-validate-result").innerText(), /未通过/);
  });
  await check("HF source selection", async () => {
    await main.locator('input[value="hf"]').check();
    const input = main.locator('input[type="text"]');
    await input.fill("HuggingFaceTB/SmolLM2-135M-Instruct");
    await input.dispatchEvent("change");
    await p.waitForTimeout(600);
    assert.equal(configs.at(-1).model, "HuggingFaceTB/SmolLM2-135M-Instruct");
  });
  await check("environment persistence", async () => {
    await p.reload();
    await p.locator("#mode-live").click();
    await p.waitForTimeout(500);
    assert.equal(await p.locator(".ec-row input").inputValue(), "42");
    assert.equal(
      await p.locator(".ec-row select").nth(0).inputValue(),
      "cuda:3",
    );
  });
  const select = async (cat, key) => {
    const idx = ["whitebox", "blackbox", "mitigation"].indexOf(cat);
    if ((await p.locator(".rd-cat").nth(idx).getAttribute("open")) === null)
      await p.locator(".rd-cat summary").nth(idx).click();
    const label = await p.evaluate(({ cat, key }) => methodTitle(cat, key), {
      cat,
      key,
    });
    await p
      .locator(".rd-cat")
      .nth(idx)
      .locator(".rd-method")
      .filter({ hasText: label })
      .click();
  };
  await check("run disabled before answer", async () => {
    await select("whitebox", "mtp");
    assert(await p.locator("#rd-btn-run").isDisabled());
  });
  // Isolated UI state fixtures test interlocks without invoking another model worker.
  await p.evaluate(() => {
    state.records = [
      { id: "a", prompt: "A", response: "Answer A" },
      { id: "b", prompt: "B", response: "Answer B" },
    ];
    renderTargetMarks();
  });
  await check(
    "busy interlocks: parameters, keyboard send and method switching",
    async () => {
      await select("mitigation", "dola");
      await p.locator("#rd-p-relative_top").fill("0.1");
      await p.evaluate(() => setBusy(true));
      await p.locator("#rd-p-relative_top").fill("0.2");
      assert(await p.locator("#rd-btn-run").isDisabled());
      await p.locator("#rd-prompt").fill("should not send");
      await p.locator("#rd-prompt").press("Control+Enter");
      await p.locator(".rd-cat summary").nth(0).click();
      assert.equal(await p.evaluate(() => state.tab), "mitigation");
      assert.equal(await p.locator(".rd-msg.user").count(), 0);
      await p.evaluate(() => setBusy(false));
    },
  );
  await check("samples must match selected answer", async () => {
    await select("blackbox", "exact_match");
    await p.evaluate(() => {
      state.samples = ["A", "A"];
      state.samplesPrompt = "A";
      renderTargetMarks();
    });
    assert(await p.locator("#rd-btn-run").isDisabled());
    await p.evaluate(() => {
      state.targetId = "a";
      renderTargetMarks();
    });
    assert(await p.locator("#rd-btn-run").isEnabled());
  });
  await check("auxiliary role locking", async () => {
    await select("blackbox", "response_cosine");
    assert(
      await p
        .locator(".ec-role")
        .nth(2)
        .locator('input[type="text"]')
        .isEnabled(),
    );
    assert(
      await p
        .locator(".ec-role")
        .nth(1)
        .locator('input[type="text"]')
        .isDisabled(),
    );
    await select("blackbox", "semantic_entropy");
    assert(
      await p
        .locator(".ec-role")
        .nth(1)
        .locator('input[type="text"]')
        .isEnabled(),
    );
    assert(
      await p
        .locator(".ec-role")
        .nth(2)
        .locator('input[type="text"]')
        .isDisabled(),
    );
  });
  await check("gray defaults selectable, never auto-filled", async () => {
    await select("mitigation", "iti");
    const probe = p.locator("#rd-p-probe");
    const ghost = p
      .locator(".field-ctl", { has: probe })
      .locator(".field-ghost");
    assert.equal(await probe.inputValue(), "");
    assert.equal((await ghost.textContent()).trim(), "runs/iti_probe.json");
    await probe.scrollIntoViewIfNeeded();
    const box = await ghost.boundingBox();
    await p.mouse.move(box.x + 1, box.y + box.height / 2);
    await p.mouse.down();
    await p.mouse.move(box.x + box.width - 1, box.y + box.height / 2, {
      steps: 6,
    });
    await p.mouse.up();
    assert.equal(
      (await p.evaluate(() => window.getSelection().toString())).trim(),
      "runs/iti_probe.json",
    );
    assert.equal(await probe.inputValue(), "");
    await p.evaluate(() => window.getSelection().removeAllRanges());
  });
  await check(
    "CAD required context and ITI required probe guards",
    async () => {
      await select("mitigation", "cad");
      await p.locator("#rd-p-alpha").fill("0.5");
      assert.equal(await p.locator("#rd-p-filter_top_p").count(), 0); // 官方默认关闭的可选过滤不在面板露出
      await p.locator("#rd-btn-run").click();
      assert.match(await p.locator(".rd-toast").last().innerText(), /上下文/);
      await select("mitigation", "iti");
      await p.locator("#rd-p-top_k").fill("2");
      await p.locator("#rd-p-alpha").fill("1");
      await p.locator("#rd-btn-run").click();
      assert.match(await p.locator(".rd-toast").last().innerText(), /probe/);
      await p.locator("#rd-btn-fit").click();
      assert.match(await p.locator(".rd-toast").last().innerText(), /数据集/);
    },
  );
  await check("version check button", async () => {
    await p.locator(".tupd-pill").click();
    assert.match(await p.locator(".tupd-toast").innerText(), /最新/);
  });
  await p.evaluate(() => localStorage.setItem("update.test.remote", "9.9.9"));
  await p.route("**/CHANGELOG*", (r) =>
    r.fulfill({
      body: "# Audit changelog\n- Local test",
      contentType: "text/plain",
    }),
  );
  await p.reload();
  await p.waitForTimeout(500);
  await check(
    "update modal close, backdrop, ignore and release link",
    async () => {
      await p.locator(".tupd-pill").click();
      assert.match(
        await p.locator(".tupd-foot a").getAttribute("href"),
        /github.com.*releases/,
      );
      await p.locator(".tupd-close").click();
      await p.locator(".tupd-pill").click();
      await p.locator(".tupd-foot button").last().click();
      await p.locator(".tupd-pill").click();
      await p.locator(".tupd-mask").click({ position: { x: 5, y: 5 } });
      assert.equal(await p.locator(".tupd-mask").count(), 0);
    },
  );
  await check(
    "one-click updater UI success/failure (simulated, no repository update)",
    async () => {
      let fail = true;
      await p.route("**/api/update", (r) =>
        r.fulfill({
          status: fail ? 400 : 200,
          json: fail
            ? { ok: false, message: "audit failure" }
            : { ok: true, updated: false },
        }),
      );
      await p.locator(".tupd-pill").click();
      const btn = p.locator(".tupd-foot button").first();
      await btn.click();
      await p.waitForTimeout(200);
      assert.match(await p.locator(".tupd-toast").innerText(), /audit failure/);
      assert(await btn.isEnabled());
      fail = false;
      await btn.click();
      await p.waitForTimeout(200);
      assert.match(await p.locator(".tupd-toast").innerText(), /最新/);
      await p.locator(".tupd-foot button").nth(1).click();
      assert.equal(
        await p.evaluate(() =>
          localStorage.getItem("update.ignored.hallucination"),
        ),
        "9.9.9",
      );
    },
  );
  // Idle release is 0 on this server: every call releases right away, so there is nothing to free.
  await check("worker memory release control hidden", async () =>
    assert(await p.locator("#mode-unload").isHidden()),
  );
  await check("browser page errors", () => assert.deepEqual(errors, []));
  await b.close();
  process.exitCode = out.some((x) => !x.ok) ? 1 : 0;
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
