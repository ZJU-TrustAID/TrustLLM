// Run with NODE_PATH pointing to an installed Playwright package.
// Uses a local console server and mocked training APIs; never launches training.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
async function waitFor(predicate) {
  const deadline = Date.now() + 10000;
  while (!(await predicate())) {
    assert(Date.now() < deadline, 'Timed out waiting for UI state');
    await new Promise(resolve => setTimeout(resolve, 50));
  }
}
const base = process.env.CONSOLE_TEST_URL || 'http://127.0.0.1:18768';
(async () => {
  const browser = await chromium.launch({headless: true, executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined});
  try {
    for (const [language, prefix] of ['zh', 'en'].flatMap(language => ['', '/proxy/alignment'].map(prefix => [language, prefix]))) {
      const expected = (zh, en) => language === 'en' ? en : zh;
      const page = await browser.newPage({viewport: {width: 1280, height: 1100}});
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      let job = {status: 'idle'};
      let sequence = 0;
      let submitted;
      let rejectStop = false;
      const reply = (route, body, status = 200) => route.fulfill({status, contentType: 'application/json', body: JSON.stringify(body)});
      await page.route('**/*', async route => {
        const path = new URL(route.request().url()).pathname.replace(prefix, '');
        if (path.startsWith('/api/train/')) assert.equal(route.request().headers()['x-trustllm-lang'], language);
        if (path === '/api/health') return reply(route, {status: 'ok', hub_model: '/models/test-base', hub_model_source: 'local'});
        if (path === '/api/models/local') return reply(route, [{name: 'Qwen-local', path: '/models/Qwen-local'}, {name: 'Llama-local', path: '/models/Llama-local'}]);
        if (path === '/api/gpus') return reply(route, [{index: 0, name: 'NVIDIA L40', memory_free_mb: 46000, utilization_gpu: 0}]);
        if (path === '/api/train/status') return reply(route, job);
        if (path === '/api/train/logs') return reply(route, {job_id: job.id, lines: [], next_offset: 0});
        if (path === '/api/train/validate') {
          submitted = route.request().postDataJSON();
          return reply(route, {ok: true, stages: submitted.workflow === 'rlhf' ? ['sft', 'reward_model', 'ppo'] : [submitted.workflow]});
        }
        if (path === '/api/train/start') {
          submitted = route.request().postDataJSON();
          await new Promise(resolve => setTimeout(resolve, 350));
          job = {status: 'running', id: `test-${++sequence}`, workflow: submitted.workflow, gpus: [], started_at: Date.now() / 1000, output_dir: '/test/output', config_path: '/test/training.yaml'};
          return reply(route, job);
        }
        if (path === '/api/train/stop') {
          if (rejectStop) return reply(route, {error: expected('停止失败（测试）', 'Stop failed (test)')}, 500);
          job.status = 'stopping';
          return reply(route, job);
        }
        if (prefix) {
          const response = await route.fetch({url: base + path});
          return route.fulfill({response});
        }
        return route.continue();
      });
      await page.goto(base + prefix + '/?lang=' + language);
      await waitFor(() => page.locator('#start').isEnabled());
      assert.equal(await page.title(), expected('Alignment 训练控制台', 'Alignment Training Console'));
      assert.equal((await page.locator('.environment-heading').textContent()).replace(/\s+/g,' ').trim(), expected('01环境配置▾', '01Environment Configuration▾'));
      assert.equal(await page.locator('[data-run-mode], #conversation').count(), 0);
      for (const [selector, number, title] of [['.control-sidebar','02',expected('方法选择','Method Selection')],['.data-panel','03',expected('训练数据','Training Data')],['.common-parameters-panel','04',expected('参数设置','Parameter Setting')],['.method-parameters-panel','05',expected('方法参数','Method Parameters')],['.control-panel','07',expected('执行控制','Run Controls')],['.log-panel','08',expected('运行日志','Run Logs')],['.result-panel','09',expected('运行结果','Run Results')]]) {
        assert((await page.locator(selector+' h2').textContent()).includes(number+title));
      }

      assert.equal(await page.locator('#model-source').inputValue(), 'local');
      assert.equal(await page.locator('#revision-field').isHidden(), true);
      assert((await page.locator('#model-label').textContent()).includes(expected('本地 checkpoint', 'Local checkpoint')));
      await waitFor(() => page.locator('#model-options .model-option').count().then(count => count === 2));
      assert.equal(await page.locator('#model-options-toggle').isVisible(), true);
      await page.locator('#model-options-toggle').click();
      await page.locator('#model-options .model-option').first().click();
      assert.equal(await page.locator('#model').inputValue(), '/models/Qwen-local');
      assert.equal(await page.locator('#stop').isDisabled(), true);
      await waitFor(async()=> (await page.locator('#output-root').inputValue()).endsWith('/models/Qwen-local/aligned/sft'));
      const outputWidth = await page.locator('#output-root').evaluate(node=>node.getBoundingClientRect().width);
      const parametersWidth = await page.locator('.common-parameters-panel').evaluate(node=>node.getBoundingClientRect().width);
      assert(outputWidth > parametersWidth - 40, 'output path must span the full parameter panel');
      await page.locator('#output-root').fill('/custom/checkpoints');
      await page.locator('[data-workflow="dpo"]').click();
      assert.equal(await page.locator('#output-root').inputValue(), '/custom/checkpoints');
      await page.locator('#reset-output').click();
      await waitFor(async()=> (await page.locator('#output-root').inputValue()).endsWith('/aligned/dpo'));
      await page.locator('[data-workflow="rlhf"]').click();

      const buttons = await page.locator('.actions button').evaluateAll(nodes => nodes.map(node => {const r = node.getBoundingClientRect(); return {x: r.x, y: r.y, width: r.width};}));
      assert(buttons.every(button => button.y === buttons[0].y));
      assert(buttons[0].x < buttons[1].x && buttons[1].x < buttons[2].x);
      await page.locator('#model').fill('');
      await page.locator('.environment-heading').click();
      await page.locator('#validate').click();
      assert(await page.locator('#environment-panel').evaluate(node=>node.open));
      await page.locator('#model').fill('/models/Qwen-local');
      await page.locator('#ppo-kl').fill('0.12');
      await waitFor(async()=> (await page.locator('#output-root').inputValue()).endsWith('/aligned/rlhf'));
      assert(await page.locator('#lora-settings').isVisible());
      await page.locator('#lora-rank').fill('8');
      await page.locator('#lora-alpha').fill('64');
      await page.locator('#lora-dropout').fill('0.15');
      await page.locator('#gradient-accumulation').fill('4');
      await page.locator('[data-dataset="preference"][data-field="id"]').fill('custom/preference');
      await page.locator('#validate').click();
      await waitFor(async () => (await page.locator('#action-message').textContent()).includes(expected('校验通过', 'Configuration valid')));
      assert.equal(submitted.lang, language);
      assert.equal(submitted.ppo_kl, 0.12);
      assert.deepEqual([submitted.lora_rank, submitted.lora_alpha, submitted.lora_dropout], [8, 64, 0.15]);
      await page.locator('#lora').uncheck();
      assert(await page.locator('#lora-settings').isHidden());
      assert(await page.locator('#lora-rank').isDisabled());
      await page.locator('#validate').click();
      await waitFor(() => submitted.lora === false);
      for (const field of ['lora_rank','lora_alpha','lora_dropout']) assert.equal(field in submitted, false);
      await page.locator('#lora').check();
      assert.equal(await page.locator('#lora-rank').inputValue(), '8');
      assert.equal(submitted.output_auto, true);
      assert.equal(submitted.gradient_accumulation_steps, 4);
      await page.locator('[data-workflow="dpo"]').click();
      assert.equal(await page.locator('[data-dataset="preference"][data-field="id"]').inputValue(), 'custom/preference');
      await page.locator('#beta').fill('0.27');
      await page.locator('#validate').click();
      await waitFor(async () => (await page.locator('#action-message').textContent()).includes(expected('校验通过', 'Configuration valid')));
      assert.equal(submitted.beta, 0.27);
      assert.equal('ppo_kl' in submitted, false);
      await page.locator('[data-workflow="sft"]').click();
      assert.equal(await page.locator('[data-method="sft"]').isVisible(), true);
      await page.locator('[data-workflow="rlhf"]').click();
      assert.equal(await page.locator('#ppo-kl').inputValue(), '0.12');
      await page.locator('#start').click();
      assert.equal(await page.locator('#start').isDisabled(), true);
      assert.equal(await page.locator('#stop').isDisabled(), true);
      await waitFor(() => page.locator('#stop').isEnabled());
      assert.equal(await page.locator('#start').isDisabled(), true);
      assert.equal(await page.locator('#ppo-kl').isDisabled(), true);
      assert(await page.locator('#lora-rank').isDisabled());
      assert(await page.locator('#lora-alpha').isDisabled());
      assert(await page.locator('#lora-dropout').isDisabled());
      assert(await page.locator('#model').isDisabled());
      assert(await page.locator('[data-dataset="sft"][data-field="id"]').isDisabled());
      rejectStop = true;
      await page.locator('#stop').click();
      await waitFor(async () => (await page.locator('#action-error').textContent()).includes(expected('停止失败', 'Stop failed')));
      await waitFor(() => page.locator('#stop').isEnabled());
      assert.equal(await page.locator('#start').isDisabled(), true);
      rejectStop = false;
      await page.locator('#stop').click();
      await waitFor(async () => (await page.locator('#stop').textContent()).includes(expected('正在停止', 'Stopping')));
      assert.equal(await page.locator('#start').isDisabled(), true);
      assert.equal(await page.locator('#stop').isDisabled(), true);
      job = {...job, status: 'stopped', return_code: -15, finished_at: Date.now() / 1000};
      await waitFor(() => page.locator('#start').isEnabled());
      assert.equal(await page.locator('#stop').isDisabled(), true);
      await page.locator('#start').click();
      await waitFor(() => page.locator('#stop').isEnabled());
      await page.reload();
      await waitFor(() => page.locator('#stop').isEnabled());
      assert.equal(await page.locator('#start').isDisabled(), true);
      job = {...job, status: 'succeeded', return_code: 0, finished_at: Date.now() / 1000};
      await waitFor(() => page.locator('#start').isEnabled());
      assert.equal(await page.locator('#stop').isDisabled(), true);
      if (!prefix) await page.screenshot({path: `/tmp/alignment-console-${language}-desktop.png`, fullPage: true});
      for (const width of [1024, 760, 375, 320]) {
        await page.setViewportSize({width, height: 900});
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
        assert.equal(overflow, false, `overflow at ${width}px`);
      }
      if (!prefix) await page.screenshot({path: `/tmp/alignment-console-${language}-mobile.png`, fullPage: true});
      if (language === 'en') {
        const visible = await page.locator('body').innerText();
        assert(!/[\u4e00-\u9fff]/.test(visible.replaceAll('中文', '')), visible);
      }
      assert.deepEqual(errors, []);
      console.log(`PASS ${prefix || '/'}: payloads, dataset retention, pending/start/stop/restart/reload, responsive layout`);
      await page.close();
    }
  } finally { await browser.close(); }
})().catch(error => {console.error(error); process.exitCode = 1;});
