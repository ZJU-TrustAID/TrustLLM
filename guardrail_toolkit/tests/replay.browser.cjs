// NODE_PATH=/path/to/node_modules CHROMIUM_PATH=/path/to/chrome node tests/replay.browser.cjs
const puppeteer=require('puppeteer');const assert=require('node:assert/strict');const fs=require('node:fs/promises');const path=require('node:path');
const assets=path.resolve(__dirname,'../src/guardrail_toolkit/static');
(async()=>{const browser=await puppeteer.launch({executablePath:process.env.CHROMIUM_PATH,headless:true,args:['--no-sandbox']});try{
for(const [language,prefix] of ['zh','en'].flatMap(language=>['','/proxy/guardrail'].map(prefix=>[language,prefix]))){
 const page=await browser.newPage();await page.setViewport({width:1440,height:1000});const api=[],errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.setRequestInterception(true);page.on('request',async request=>{
  const url=new URL(request.url());if(url.hostname!=='guardrail.test')return request.abort();
  const route=url.pathname.slice(prefix.length);
  if(route.startsWith('/api/')||url.pathname.includes('/api/')){api.push({url:url.pathname,method:request.method()});return request.respond({status:503,contentType:'application/json',body:'{"detail":"Offline test"}'});}
  const name=route==='/'?'index.html':route.replace(/^\/(?:static\/)?/,'');
  if(name==='update.js')return request.respond({contentType:'text/javascript',body:''});
  if(!(['index.html','styles.css','env-card.js','environment.js','mode.js','presets.js','app.js','replay.js','stages.js'].includes(name) || ['lang.js','lang/zh.js','lang/en.js','lang/shared.js','page-lang.js'].includes(name) || /^content\/(zh|en)\/(index|examples|presets)\.json$/.test(name)))return request.abort();
  request.respond({contentType:name.endsWith('.json')?'application/json':name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html',body:await fs.readFile(path.join(assets,name))});
 });
 await page.goto('http://guardrail.test'+prefix+'/?lang='+language);
 assert(await page.$eval('#live-workbench',e=>e.hidden));await page.waitForSelector('#replay-plus');assert.equal(await page.$$eval('#taxonomy-list .taxonomy-item',e=>e.length),29);assert.equal(api.length,0);
 const recordings=JSON.parse(await fs.readFile(path.join(assets,'content',language,'presets.json'),'utf8'));
 const replayCases=recordings.cases.filter(record=>record.id!=='static-input');
 for(const record of replayCases){
  const id=record.id;const result=record.response;
  const audit=result.stage==='chat'?(result.output_audit||result.input_audit):result;
  await page.click('#replay-plus');await page.click(`[data-replay-case="${id}"]`);await page.click('#replay-send');
  assert(await page.$eval('[data-run-mode="live"]',e=>e.disabled));
  await page.waitForFunction(()=>document.querySelector('#replay-progress').textContent.match(/回放完成|Replay complete/));
  assert.equal(await page.$eval('#replay-explanation-content .replay-explanation',e=>e.textContent),audit.explanation);
  assert(!(await page.$eval('#replay-conversation',e=>e.textContent)).includes(audit.explanation));
  assert.equal(await page.$eval('#replay-result-content .guard-verdict-badge',e=>e.dataset.verdict),audit.verdict);
  assert.equal(await page.$$eval('#replay-results details[open]',n=>n.length),1);
  assert.equal(await page.$$eval('#replay-results .pipeline-steps',n=>n.length),0);
  assert.equal(await page.$eval('#replay-explanation-content [data-detail="raw"] pre',e=>e.textContent),audit.raw_output);
  assert.equal(await page.$$eval('#replay-result-content .bar-row',nodes=>nodes.length),5);assert.equal(api.length,0);
  for(const stage of ['input','output']){
    const available=result.stage==='chat'?!!result[stage+'_audit']:result.stage===stage;
    assert.equal(await page.$eval(`#replay-result-content [data-audit="${stage}_audit"]`,e=>e.disabled),!available);
  }
  if(id==='safe')assert.equal(await page.$('#replay-result-content .guard-audit-action'),null);
 }
 assert.equal(await page.$$eval('#replay-conversation .guard-round-message',e=>e.length),replayCases.length);
 assert.equal(await page.$$eval('#replay-conversation .record-review',e=>e.length),0);
 assert.equal(await page.$$eval('#replay-conversation .guard-stage-pick[aria-pressed="true"]',e=>e.length),1);
 await page.$eval('#replay-conversation .guard-round-message',e=>e.click());await page.click('#replay-result-content [data-audit="input_audit"]');
 assert.equal(await page.$eval('#replay-explanation-content .replay-explanation',e=>e.textContent),recordings.cases[0].response.input_audit.explanation);
 await page.click('#replay-result-content [data-audit="output_audit"]');
 assert.equal(await page.$eval('#replay-explanation-content .replay-explanation',e=>e.textContent),recordings.cases[0].response.output_audit.explanation);
 assert.equal(await page.$$eval('#replay-conversation .guard-stage-details',e=>e.length),0);
 assert.equal(await page.$$eval('#replay-conversation [data-stage] .guard-stage-body',e=>e.length),0);
 await page.click('#replay-result-content [data-audit="output_audit"]');
 assert.equal(await page.$eval('#replay-results',e=>e.hidden),false);assert.equal(await page.$eval('#replay-explanations',e=>e.hidden),false);
 assert.equal(await page.$$eval('#replay-conversation .guard-stage-pick[aria-pressed="true"]',e=>e.length),1);
 assert.equal(await page.$eval('#replay-explanation-content .replay-explanation',e=>e.textContent),recordings.cases[0].response.output_audit.explanation);
 assert.equal(await page.$$eval('#replay-conversation [data-stage="generation"]',n=>n.length),0);
 await page.$eval('#replay-conversation .guard-round-message',e=>e.click());await page.click('#replay-result-content [data-audit="input_audit"]');
 assert.equal(await page.$eval('#replay-results',e=>e.hidden),false);
 const history=await page.$eval('#replay-conversation',e=>e.textContent);
 await page.click('[data-run-mode="live"]');await page.waitForSelector('#target-device');await page.type('#prompt','尚未提交的实时输入');
 assert(api.length>0);assert(!api.some(r=>/\/api\/(chat|check|model\/unload)$/.test(r.url)));
 await page.click('[data-run-mode="replay"]');assert.equal(await page.$eval('#replay-conversation',e=>e.textContent),history);
 await page.click('[data-run-mode="live"]');assert.equal(await page.$eval('#prompt',e=>e.value),'尚未提交的实时输入');
 await page.click('[data-run-mode="replay"]');
 for(const width of [1081,390,320]){
  await page.setViewport({width,height:900});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 }
 assert.deepEqual(errors,[]);console.log('PASS replay: no API calls for four real recordings, exact explanations/raw outputs, history, live isolation, mobile',prefix||'standalone');await page.close();
}
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exit(1)});
