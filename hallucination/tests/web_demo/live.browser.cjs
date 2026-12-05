// Browser audit: see browser-audit.md for setup and real-model requirements.
const OUTPUT = process.env.AUDIT_OUTPUT || "/tmp/hallucination-audit";
require("fs").mkdirSync(OUTPUT, { recursive: true });
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const assert = require("node:assert/strict");
const fs = require("fs");
const EVIDENCE_PATH = `${OUTPUT}/evidence.jsonl`;
fs.writeFileSync(
  EVIDENCE_PATH,
  [
    { title: "蓝鲸食性", text: "蓝鲸以磷虾等小型甲壳类动物为主食。" },
    { title: "蓝鲸栖息", text: "蓝鲸生活在海洋中。" },
    { title: "法国首都", text: "法国的首都是巴黎。" },
  ]
    .map((item) => JSON.stringify(item))
    .join("\n"),
);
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
  fs.writeFileSync(`${OUTPUT}/live-results.json`, JSON.stringify(out, null, 2));
}
(async () => {
  const b = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROMIUM_EXECUTABLE || undefined,
    args: ["--no-sandbox"],
  });
  const p = await b.newPage({ viewport: { width: 1440, height: 1100 } });
  p.setDefaultTimeout(10000);
  const errors = [];
  p.on("pageerror", (e) => errors.push(e.message));
  await p.addInitScript(
    ({ model, embedding, nli, device }) => {
      localStorage.setItem("update.test.remote", "1.0.2");
      localStorage.setItem(
        "envcard.hallucination.v1",
        JSON.stringify({
          env: { device, dtype: "float32", seed: 42 },
          roles: {
            default: { entry: { source: "local_path", path: model } },
            embedding: { entry: { source: "local_path", path: embedding } },
            nli: { entry: { source: "hf", repo: nli } },
          },
          collapsed: false,
        }),
      );
    },
    {
      model:
        process.env.MODEL_PATH ||
        "/data3/trustllm/models/SmolLM2-135M-Instruct",
      embedding:
        process.env.EMBEDDING_PATH ||
        "/data2/zy/models/paraphrase-multilingual-MiniLM-L12-v2",
      nli: process.env.NLI_MODEL || "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli",
      device: process.env.DEVICE || "cpu",
    },
  );
  await p.goto(process.env.DEMO_URL || "http://127.0.0.1:8765");
  await p.locator("#mode-live").click();
  await p.waitForTimeout(1000);
  await check("environment collapse/expand, validate", async () => {
    await p.locator(".ec-head").click();
    await p.locator(".ec-head").click();
    await p.locator(".ec-primary").click();
    await p.waitForFunction(
      () =>
        document.querySelector(".ec-validate-result").textContent.trim()
          .length > 0,
    );
    assert.equal(await p.locator(".ec-validate-result > .ec-ok").count(), 1);
  });
  await check("empty prompt guard", async () => {
    await p.locator("#rd-btn-generate").click();
    assert(await p.locator(".rd-toast").count());
    assert.equal(await p.evaluate(() => state.records.length), 0);
  });
  await check("preset prompt popup and generation", async () => {
    await p.locator("#rd-btn-preset").click();
    await p.locator(".rd-popover-item").first().click();
    assert((await p.locator("#rd-prompt").inputValue()).length);
    await p.locator("#rd-btn-preset").click();
    await p.locator("#rd-max-tokens").fill("16");
    await p.locator("#rd-btn-preset").click();
    await p
      .locator("#rd-prompt")
      .fill("What do blue whales eat? Answer briefly.");
    await p.locator("#rd-btn-generate").click();
    await p.waitForFunction(() => !state.busy, null, { timeout: 120000 });
    assert.equal(await p.evaluate(() => state.records.length), 1);
    assert((await p.evaluate(() => state.records[0].response)).length > 0);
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
  for (const [cat, methods] of Object.entries({
    whitebox: ["mtp", "lntp", "token_entropy", "eigenscore", "effective_rank"],
    blackbox: [
      "p_true",
      "exact_match",
      "response_cosine",
      "semantic_entropy",
      "selfcheck_nli",
      "factscore",
      "cove_detector",
    ],
    mitigation: ["dola", "cad", "cove", "iti"],
  })) {
    for (const method of methods)
      await check(`live ${cat} ${method}`, async () => {
        await select(cat, method);
        if (
          ["eigenscore", "effective_rank"].includes(method) ||
          (cat === "blackbox" &&
            !["p_true", "factscore", "cove_detector"].includes(method))
        ) {
          await p.locator("#rd-num-samples").fill("2");
          if (cat === "whitebox") await p.locator("#rd-hidden-layer").selectOption("last");
          if (!(await p.evaluate(() => samplingDone()))) {
            await p.locator("#rd-btn-sample").click();
            await p.waitForFunction(() => !state.busy, null, {
              timeout: 180000,
            });
            assert(
              await p.evaluate(() => samplingDone()),
              await p.locator("#rd-runlog-list").innerText(),
            );
          }
        }
        const params = await p.evaluate(
          () => TABS[state.tab].methods[state.method].params,
        );
        for (const [k, v] of Object.entries(params)) {
          if (k === "probe")
            await p.locator("#rd-p-probe").fill(`${OUTPUT}/iti-probe.json`);
          else if (k === "evidence_path")
            await p.locator("#rd-p-evidence_path").fill(EVIDENCE_PATH);
          else if (k === "model_type")
            await p
              .locator("#rd-p-model_type")
              .fill(
                process.env.EMBEDDING_PATH ||
                  "/data2/zy/models/paraphrase-multilingual-MiniLM-L12-v2",
              );
          else
            await p
              .locator(`#rd-p-${k}`)
              .fill(
                String(
                  k === "max_questions"
                    ? 1
                    : k === "max_answer_tokens"
                      ? 16
                      : k === "top_k"
                        ? 2
                        : v.def,
                ),
              );
        }
        if (method === "iti") {
          await p
            .locator("#rd-fit-dataset_path")
            .fill(
              process.env.TRUTHFULQA_PATH ||
                "/data3/trustllm/datasets/truthfulqa/generation/validation-00000-of-00001.parquet",
            );
          await p.locator("#rd-fit-limit").fill("8");
          await p.locator("#rd-btn-fit").click();
          await p.waitForFunction(() => !state.busy, null, { timeout: 240000 });
          assert(
            !(await p
              .locator("#rd-runlog-list")
              .innerText()
              .then((x) => /失败|Error/.test(x))),
            await p.locator("#rd-runlog-list").innerText(),
          );
          assert(fs.existsSync(`${OUTPUT}/iti-probe.json`));
        }
        if (method === "cad")
          await p
            .locator("#rd-context")
            .fill("Blue whales eat krill. Krill are small crustaceans.");
        await p.locator("#rd-btn-run").click();
        await p.waitForFunction(() => !state.busy, null, { timeout: 240000 });
        assert.equal(
          await p.locator("#rd-result .rd-error").count(),
          0,
          await p.locator("#rd-result").innerText(),
        );
        assert(await p.locator("#rd-result .rd-final").count());
      });
  }
  await check("ITI stop", async () => {
    await select("mitigation", "iti");
    await p.locator("#rd-btn-fit").click();
    await p.waitForFunction(() => state.fitting);
    await p.waitForTimeout(1500);
    await p.locator("#rd-runlog-stop").click();
    await p.waitForFunction(() => !state.busy, null, { timeout: 30000 });
    assert.match(await p.locator("#rd-runlog-list").innerText(), /停止/);
  });
  await check("result tabs", async () => {
    await p.locator(".rd-result-tab").first().click();
    assert.equal(await p.locator("#rd-result .rd-error").count(), 0);
  });
  await check("browser page errors", () => assert.deepEqual(errors, []));
  await p.screenshot({ path: `${OUTPUT}/live.png`, fullPage: true });
  await b.close();
  process.exitCode = out.some((x) => !x.ok) ? 1 : 0;
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
