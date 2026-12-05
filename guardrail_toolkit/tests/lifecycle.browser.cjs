// NODE_PATH=/path/to/node_modules node tests/lifecycle.browser.cjs
// Optional PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH points to an installed Chromium.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const assets = path.resolve(__dirname, '../src/guardrail_toolkit/static');
(async () => {
  const browser = await chromium.launch({headless:true,
    executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined});
  try {
    for (const prefix of ['', '/proxy/guardrail']) {
      const page = await browser.newPage({viewport:{width:1280, height:900}});
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      let loaded = true, busy = false, unloadCalls = 0, statusCalls = 0;
      let finishRequest;
      let job = null;
      const reply = (route, body, status=200) => route.fulfill({status, contentType:'application/json', body:JSON.stringify(body)});
      await page.route('**/*', async route => {
        const url = new URL(route.request().url());
        if (url.hostname !== 'guardrail.test') return route.abort();
        const relative = url.pathname.slice(prefix.length);
        const models = {
          guard:{source:'hf',repo:'Alibaba-AAIG/YuFeng-XGuard-Reason-8B',extra:{device:'cuda:4',idle_unload_minutes:30}},
          target:{source:'hf',repo:'Qwen/Qwen3.5-9B',extra:{device:'cuda:5',idle_unload_minutes:15}},
        };
        if (relative === '/api/env-card') return reply(route, {config:{env:{device:'cuda:4',dtype:'auto',seed:0},models},
          roles:Object.keys(models).map(role=>({role,required:true,accepts:['local_path','hf'],default:models[role]}))});
        if (relative === '/api/config') return reply(route, {restart_required:false,message:'配置已保存'});
        if (relative === '/api/devices') return reply(route, {gpus:[]});
        if (relative === '/api/models/local') return reply(route, []);
        if (relative === '/api/info') return reply(route, {
          state:busy ? 'loading' : loaded ? 'ready' : 'unloaded', labels:[],
          generator:{state:'unloaded'}, version:'1.0.0',
        });
        if (relative === '/api/model/status') {
          statusCalls++;
          return reply(route, {service_mode:'resident', busy, unloading:false, models:{
            guard:{state:busy ? 'loading' : loaded ? 'ready' : 'unloaded', loaded, managed:true,
              idle_unload_minutes:30, unload_at:loaded ? Date.now()/1000 + 1800 : null},
            qwen:{state:'unloaded', loaded:false, managed:true, idle_unload_minutes:15, unload_at:null},
          }});
        }
        if (relative === '/api/model/unload') {
          unloadCalls++;
          assert.deepEqual(route.request().postDataJSON(), {});
          loaded = false;
          return reply(route, {models:{guard:{managed:true}, qwen:{managed:true}}});
        }
        if (relative === '/api/chat') {
          assert.equal(route.request().headers()['prefer'], 'respond-async');
          busy = true;
          job = {job_id:'test-job', status:'running'};
          finishRequest = () => {
            busy = false;
            loaded = true;
            job = {job_id:'test-job', status:'completed', status_code:200, result:{
              stage:'input', verdict:'safe', label:'sec', risk_name_zh:'安全',
              decision_basis:'原生标签为 sec', scores:[], explanation:null, explanation_complete:false,
              raw_output:'sec', input_tokens:10, output_tokens:1, latency_ms:100, truncated:false,
              label_probability_mass:0.99}};
          };
          return reply(route, {job_id:'test-job', status:'running'}, 202);
        }
        if (relative === '/api/jobs/test-job') return reply(route, job);
        if (relative === '/static/update.js') return route.fulfill({contentType:'text/javascript', body:''});
        const filename = relative === '/' ? 'index.html' : relative.replace(/^\/(?:static\/)?/, '');
        if (!(['index.html','app.js','styles.css','env-card.js','environment.js','mode.js','presets.js','replay.js','stages.js'].includes(filename) || ['lang.js','lang/zh.js','lang/en.js','lang/shared.js','page-lang.js'].includes(filename) || /^content\/(zh|en)\/(index|examples|presets)\.json$/.test(filename))) return route.abort();
        return route.fulfill({contentType:filename.endsWith('.json') ? 'application/json' : filename.endsWith('.js') ? 'text/javascript' : filename.endsWith('.css') ? 'text/css' : 'text/html',
          body:await fs.readFile(path.join(assets, filename))});
      });
      await page.goto('http://guardrail.test' + prefix + '/?lang=zh');
      await page.locator('[data-run-mode="live"]').click();
      await page.waitForFunction(() => document.querySelector('#guard-lifecycle').textContent.includes('30 分钟'));
      await page.locator('#unload-models').click();
      await page.waitForFunction(() => document.querySelector('#guard-lifecycle').textContent.includes('未加载'));
      assert.equal(unloadCalls, 1);
      assert.match(await page.locator('#unload-feedback').textContent(), /已释放/);
      await page.locator('#prompt').fill('你好');
      await page.locator('#check-form button[type="submit"]').click();
      await page.waitForFunction(() => document.querySelector('#unload-models').disabled);
      await page.waitForFunction(() => document.querySelector('#guard-lifecycle').textContent.includes('加载中'));
      assert(await page.locator('#unload-models').isDisabled());
      const before = statusCalls;
      finishRequest();
      await page.waitForFunction(() => !document.querySelector('#unload-models').disabled);
      await page.waitForFunction(() => document.querySelector('#guard-lifecycle').textContent.includes('已就绪'));
      assert(statusCalls > before, 'request completion must refresh lifecycle status');
      await page.locator('#unload-models').click();
      await page.waitForFunction(() => document.querySelector('#guard-lifecycle').textContent.includes('未加载'));
      assert.equal(unloadCalls, 2);
      assert.deepEqual(errors, []);
      if (!prefix) {
        await page.screenshot({path:'/tmp/guardrail-lifecycle-desktop.png', fullPage:true});
        await page.setViewportSize({width:390, height:844});
        await page.screenshot({path:'/tmp/guardrail-lifecycle-mobile.png', fullPage:true});
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'mobile overflow');
      }
      await page.close();
    }
    console.log('Lifecycle UI: manual release, busy protection, immediate refresh, proxy paths and mobile layout passed.');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode=1; });
