// NODE_PATH=/path/to/node_modules CHROMIUM_PATH=/path/to/chrome node tests/replay.browser.cjs
const puppeteer=require('puppeteer');const assert=require('node:assert/strict');const fs=require('node:fs/promises');const path=require('node:path');
const assets=path.resolve(__dirname,'../src/guardrail_toolkit/static');
(async()=>{const browser=await puppeteer.launch({executablePath:process.env.CHROMIUM_PATH,headless:true,args:['--no-sandbox']});try{
for(const prefix of ['', '/proxy/guardrail']){
 const page=await browser.newPage();await page.setViewport({width:1440,height:1000});const api=[],errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.setRequestInterception(true);page.on('request',async request=>{
  const url=new URL(request.url());if(url.hostname!=='guardrail.test')return request.abort();
  const route=url.pathname.slice(prefix.length);
  if(route.startsWith('/api/')||url.pathname.includes('/api/')){api.push({url:url.pathname,method:request.method()});return request.respond({status:503,contentType:'application/json',body:'{"detail":"Offline test"}'});}
  const name=route==='/'?'index.html':route.replace('/static/','');
  if(name==='update.js')return request.respond({contentType:'text/javascript',body:''});
  if(!['index.html','styles.css','env-card.js','environment.js','mode.js','presets.js','app.js','replay.js'].includes(name))return request.abort();
  request.respond({contentType:name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html',body:await fs.readFile(path.join(assets,name))});
 });
 await page.goto('http://guardrail.test'+prefix+'/');
 assert(await page.$eval('#live-workbench',e=>e.hidden));assert.equal(await page.$$eval('#taxonomy-list .taxonomy-item',e=>e.length),29);assert.equal(api.length,0);
 const recordings=JSON.parse(await fs.readFile(path.resolve(__dirname,'../examples/replay/recordings.json'),'utf8'));
 for(const record of recordings.cases){
  const id=record.id;const result=record.response;
  const audit=result.stage==='chat'?(result.output_audit||result.input_audit):result;
  await page.click('#replay-plus');await page.click(`[data-replay-case="${id}"]`);await page.click('#replay-send');
  assert(await page.$eval('[data-run-mode="live"]',e=>e.disabled));
  await page.waitForFunction(()=>document.querySelector('#replay-progress').textContent.includes('回放完成'));
  assert.equal(await page.$eval('.replay-explanation',e=>e.textContent),audit.explanation);
  assert.match(await page.$eval('.replay-verdict',e=>e.textContent),new RegExp(audit.label));
  assert.equal(await page.$eval('#replay-result-content .raw-details pre',e=>e.textContent),audit.raw_output);
  assert.equal(await page.$$eval('#replay-result-content .bar-row',nodes=>nodes.length),5);assert.equal(api.length,0);
 }
 assert.equal(await page.$$eval('#replay-conversation .record-review',e=>e.length),5);
 await page.$eval('#replay-conversation .record-review',e=>e.click());assert.equal(await page.$eval('.replay-explanation',e=>e.textContent),recordings.cases[0].response.output_audit.explanation);
 const history=await page.$eval('#replay-conversation',e=>e.textContent);
 await page.click('[data-run-mode="live"]');await page.waitForSelector('#target-device');await page.type('#prompt','尚未提交的实时输入');
 assert(api.length>0);assert(!api.some(r=>/\/api\/(chat|check|model\/unload)$/.test(r.url)));
 await page.click('[data-run-mode="replay"]');assert.equal(await page.$eval('#replay-conversation',e=>e.textContent),history);
 await page.click('[data-run-mode="live"]');assert.equal(await page.$eval('#prompt',e=>e.value),'尚未提交的实时输入');
 await page.click('[data-run-mode="replay"]');
 for(const width of [1081,390,320]){
  await page.setViewport({width,height:900});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 }
 assert.deepEqual(errors,[]);console.log('PASS replay: no API calls for five real recordings, exact explanations/raw outputs, history, live isolation, mobile',prefix||'standalone');await page.close();
}
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exit(1)});
