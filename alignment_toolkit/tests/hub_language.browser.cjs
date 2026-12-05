// Exercise a real iframe before Hub has saved any model/environment settings.
// Run against the local console server. No training requests are made.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const base = process.env.CONSOLE_TEST_URL || 'http://127.0.0.1:18768';
(async () => {
  const browser = await chromium.launch({headless: true, executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined});
  try {
    for (const language of ['en', 'zh']) {
      const page = await browser.newPage();
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.addInitScript(language => {
        if (window.parent === window) {
          localStorage.removeItem('hub.common.v1');
          localStorage.setItem('hub.lang.v1', language);
          localStorage.setItem('lang.alignment.v1', 'zh');
        }
      }, language);
      await page.route('**/*', async route => {
        const url = new URL(route.request().url());
        if (url.origin !== base) return route.abort();
        if (url.pathname === '/test-host') {
          return route.fulfill({contentType: 'text/html', body: '<iframe id="chapter-iframe" src="/proxy/alignment/console"></iframe>'});
        }
        if (url.pathname.endsWith('/api/gpus')) return route.fulfill({json: []});
        if (url.pathname.startsWith('/proxy/alignment/')) {
          const response = await route.fetch({url: base + url.pathname.replace('/proxy/alignment', '') + url.search});
          const headers = response.headers();
          if (headers['content-security-policy']) headers['content-security-policy'] = headers['content-security-policy'].replace("frame-ancestors 'none'", "frame-ancestors 'self'");
          return route.fulfill({response, headers});
        }
        return route.continue();
      });
      await page.goto(base + '/test-host');
      const frame = page.frameLocator('#chapter-iframe');
      const title = frame.locator('.panel-title').first();
      await title.waitFor();
      assert.equal(await title.innerText(), language === 'en' ? 'Environment Configuration' : '环境配置');
      assert.equal(await frame.locator('#lang-toggle').count(), 0);
      assert.equal(await page.evaluate(() => localStorage.getItem('hub.common.v1')), null);
      // Embedded pages never alter either language preference, even with a URL override.
      await page.locator('#chapter-iframe').evaluate(node => { node.src = '/proxy/alignment/console?lang=en'; });
      await frame.locator('html[lang="en"]').waitFor();
      await frame.locator('body').evaluate(() => setLang('zh'));
      assert.equal(await page.evaluate(() => localStorage.getItem('hub.lang.v1')), language);
      assert.equal(await page.evaluate(() => localStorage.getItem('lang.alignment.v1')), 'zh');
      assert.deepEqual(errors, []);
      await page.close();
    }
    // A standalone URL-selected language can still be switched and persisted.
    const page = await browser.newPage();
    await page.goto(base + '/console?lang=en');
    assert.equal(await page.locator('.panel-title').first().innerText(), 'Environment Configuration');
    await page.locator('#lang-toggle button').filter({hasText: '中文'}).click();
    await page.waitForURL('**/console?lang=zh');
    await page.locator('html[lang="zh-CN"]').waitFor();
    assert.equal(await page.locator('.panel-title').first().innerText(), '环境配置');
    console.log('PASS first-visit Hub embedding, URL precedence, read-only embedded preferences, standalone switching');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
