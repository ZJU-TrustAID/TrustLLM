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
  const browser = await chromium.launch({headless: true});
  try {
    for (const prefix of ['', '/proxy/alignment']) {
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
          if (rejectStop) return reply(route, {error: '停止失败（测试）'}, 500);
          job.status = 'stopping';
          return reply(route, job);
        }
        if (prefix) {
          const response = await route.fetch({url: base + path});
          return route.fulfill({response});
        }
        return route.continue();
      });
      await page.goto(base + prefix + '/');
      await waitFor(() => page.locator('#start').isEnabled());
      assert.equal(await page.title(), 'Alignment 训练控制台');
      assert.equal(await page.locator('#model-source').inputValue(), 'local');
      assert.equal(await page.locator('#revision-field').isHidden(), true);
      assert((await page.locator('#model-label').textContent()).includes('本地 checkpoint'));
      await waitFor(() => page.locator('#model-options .model-option').count().then(count => count === 2));
      assert.equal(await page.locator('#model-options-toggle').isVisible(), true);
      await page.locator('#model-options-toggle').click();
      await page.locator('#model-options .model-option').first().click();
      assert.equal(await page.locator('#model').inputValue(), '/models/Qwen-local');
      assert.equal(await page.locator('#stop').isDisabled(), true);
      const buttons = await page.locator('.actions button').evaluateAll(nodes => nodes.map(node => {const r = node.getBoundingClientRect(); return {x: r.x, y: r.y, width: r.width};}));
      assert(buttons.every(button => button.x === buttons[0].x && button.width === buttons[0].width));
      assert(buttons[0].y < buttons[1].y && buttons[1].y < buttons[2].y);
      await page.locator('#ppo-kl').fill('0.12');
      await page.locator('#gradient-accumulation').fill('4');
      await page.locator('[data-dataset="preference"][data-field="id"]').fill('custom/preference');
      await page.locator('#validate').click();
      await waitFor(async () => (await page.locator('#action-message').textContent()).includes('校验通过'));
      assert.equal(submitted.ppo_kl, 0.12);
      assert.equal(submitted.gradient_accumulation_steps, 4);
      await page.locator('[data-workflow="dpo"]').click();
      assert.equal(await page.locator('[data-dataset="preference"][data-field="id"]').inputValue(), 'custom/preference');
      await page.locator('#beta').fill('0.27');
      await page.locator('#validate').click();
      await waitFor(async () => (await page.locator('#action-message').textContent()).includes('校验通过'));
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
      rejectStop = true;
      await page.locator('#stop').click();
      await waitFor(async () => (await page.locator('#action-error').textContent()).includes('停止失败'));
      await waitFor(() => page.locator('#stop').isEnabled());
      assert.equal(await page.locator('#start').isDisabled(), true);
      rejectStop = false;
      await page.locator('#stop').click();
      await waitFor(async () => (await page.locator('#stop').textContent()).includes('正在停止'));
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
      if (!prefix) await page.screenshot({path: '/tmp/alignment-console-desktop.png', fullPage: true});
      for (const width of [1024, 760, 375, 320]) {
        await page.setViewportSize({width, height: 900});
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
        assert.equal(overflow, false, `overflow at ${width}px`);
      }
      if (!prefix) await page.screenshot({path: '/tmp/alignment-console-mobile.png', fullPage: true});
      assert.deepEqual(errors, []);
      console.log(`PASS ${prefix || '/'}: payloads, dataset retention, pending/start/stop/restart/reload, responsive layout`);
      await page.close();
    }
  } finally { await browser.close(); }
})().catch(error => {console.error(error); process.exitCode = 1;});
