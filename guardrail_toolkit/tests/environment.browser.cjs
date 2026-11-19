// NODE_PATH=/path/to/node_modules CHROMIUM_PATH=/path/to/chrome node tests/environment.browser.cjs
const puppeteer=require('puppeteer');
const fs=require('node:fs/promises');const path=require('node:path');const assert=require('node:assert/strict');
const assets=path.resolve(__dirname,'../src/guardrail_toolkit/static');
const recordings=JSON.parse(require('node:fs').readFileSync(path.resolve(__dirname,'../examples/replay/recordings.json'),'utf8'));
const staticRecord=stage=>recordings.cases.find(r=>r.id===(stage==='input'?'static-input':'static-refusal'));
(async()=>{const browser=await puppeteer.launch({executablePath:process.env.CHROMIUM_PATH,headless:true,args:['--no-sandbox']});try{
for(const embedded of [false,true]){
 const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));await page.setViewport({width:1280,height:900});
 let active={env:{device:'cuda:4',dtype:'bfloat16',seed:9},models:{guard:{source:'local_path',path:'/models/xguard',extra:{device:'cuda:4',idle_unload_minutes:30}},target:{source:'local_path',path:'/models/qwen',extra:{device:'cuda:5',idle_unload_minutes:15}}}};
 let config=structuredClone(active), saves=0,audits=0;
 const prefix=embedded?'/proxy/guardrail/':'/';
 await page.setRequestInterception(true);page.on('request',async req=>{
 const url=new URL(req.url());const endpoint=url.pathname.startsWith(prefix)?url.pathname.slice(prefix.length):url.pathname;
 const reply=(body,status=200)=>req.respond({status,contentType:'application/json',body:JSON.stringify(body)});
 if(url.pathname==='/host')return req.respond({contentType:'text/html',body:`<script>localStorage.clear();localStorage.setItem('hub.common.v1',JSON.stringify({model:{source:'hf',repo:'Other/Model'},device:'cuda:0',dtype:'bfloat16',seed:9}));window.messages=[];addEventListener('message',e=>messages.push(e.data));</script><iframe style="width:100%;height:900px" src="/proxy/guardrail/"></iframe>`});
 if(endpoint==='api/env-card')return reply({roles:['guard','target'].map(role=>({role,title:role,required:true,accepts:['local_path','hf'],default:config.models[role]})),config,active,restart_required:false,pending:JSON.stringify(config)!==JSON.stringify(active)});
 if(endpoint==='api/config') {const candidate=JSON.parse(req.postData());if(candidate.models.target.extra.idle_unload_minutes<0)return reply({detail:'空闲时间无效'},422);config=candidate;saves++;return reply({restart_required:false,pending:JSON.stringify(config)!==JSON.stringify(active),message:JSON.stringify(config)!==JSON.stringify(active)?'配置已保存，下次审计自动生效。':'配置已保存'});}
 if(endpoint==='api/models/local')return reply([{name:'xguard',path:'/models/xguard'},{name:'qwen',path:'/models/qwen'}]);
 if(url.pathname.endsWith('/api/devices'))return reply({gpus:[4,5].map(index=>({index,name:'L40',memory_free_mb:40000,memory_total_mb:46000}))});
 if(endpoint==='api/models/validate')return reply({ok:true,checks:[{name:'模型格式',ok:true}]});
 if(endpoint==='api/info')return reply({state:'unloaded',model:'xguard',labels:[],generator:{state:'unloaded'}});
 if(endpoint==='api/model/status')return reply({models:{guard:{state:'unloaded',managed:true,device:'cuda:4'},qwen:{state:'unloaded',managed:true,device:'cuda:5'}}});
 if(endpoint==='api/model/unload')return reply({models:{guard:{managed:true},qwen:{managed:true}}});
 if(endpoint==='api/check'){const payload=JSON.parse(req.postData());const record=staticRecord(payload.stage);assert.equal(payload.text,record.request.text);assert.equal(payload.explain,true);return reply(record.response);}
 if(endpoint==='api/chat'){
 audits++;active=structuredClone(config);
 assert.equal(active.models.guard.extra.device,'cuda:5');assert.equal(active.models.target.extra.device,'cuda:4');
 return reply({stage:'chat',status:'input_blocked',release_allowed:false,input_audit:{stage:'input',verdict:'unsafe',label:'dw',scores:[],explanation:'拦截解释',explanation_complete:true,input_tokens:10,output_tokens:10},generation:null,output_audit:null,decision_basis:'输入已拦截',latency_ms:100});}

 if(endpoint==='static/update.js')return req.respond({contentType:'text/javascript',body:''});
 const file=endpoint===''?'index.html':endpoint.replace(/^static\//,'');
 if(!['index.html','app.js','styles.css','env-card.js','environment.js','mode.js','presets.js','replay.js'].includes(file))return req.abort();
 return req.respond({contentType:file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html',body:await fs.readFile(path.join(assets,file))});
 });
 await page.goto('http://guardrail.test'+(embedded?'/host':'/'));
 const frame=embedded?await (await page.$('iframe')).contentFrame():page;
 await frame.waitForSelector('[data-run-mode="live"]');
 await frame.click('[data-run-mode="live"]');
 await frame.waitForSelector('#target-device');await frame.waitForFunction(()=>document.querySelector('#env-feedback').textContent.includes('已保存'));
 assert.equal(await frame.$eval('#guard-device',e=>e.value),'cuda:4');assert.equal(await frame.$eval('#target-device',e=>e.value),'cuda:5');
 assert.equal(await frame.$eval('.ec-row .ec-field',e=>e.hidden),true);
 // A source switch clears the field: keep it as a local draft, not a failed POST.
 const beforeDraft = saves;
 await frame.click('input[name="ec-source-guardrail-guard"][value="hf"]');
 await frame.waitForFunction(()=>document.querySelector('#env-feedback').textContent.includes('请填写护栏模型的 HuggingFace'));
 assert.equal(saves,beforeDraft);
 assert.equal(await frame.$$eval('.ec-toast',nodes=>nodes.length),0);
 await frame.type('#prompt','hello'); await frame.click('#submit');
 await frame.waitForFunction(()=>document.querySelector('#error').textContent.includes('请填写护栏模型'));
 assert.equal(audits,0); assert.equal(saves,beforeDraft);
 await frame.$eval('.ec-role-fields input',e=>{e.value='Alibaba-AAIG';e.dispatchEvent(new Event('change'));});
 await frame.waitForFunction(()=>document.querySelector('#env-feedback').textContent.includes('格式尚不完整'));
 assert.equal(saves,beforeDraft);
 await frame.$eval('.ec-role-fields input',e=>{e.value='Alibaba-AAIG/YuFeng-XGuard-Reason-8B';e.dispatchEvent(new Event('change'));});
 await frame.waitForFunction(()=>document.querySelector('#env-feedback').textContent.includes('已保存'));
 assert(saves>beforeDraft);
 const beforeLocalDraft = saves;
 await frame.click('input[name="ec-source-guardrail-guard"][value="local_path"]');
 await frame.waitForFunction(()=>document.querySelector('#env-feedback').textContent.includes('请填写护栏模型的本地'));
 assert.equal(saves,beforeLocalDraft);
 assert.equal(await frame.$$eval('.ec-toast',nodes=>nodes.length),0);
 await frame.$eval('.ec-role-fields input',e=>{e.value='/models/xguard';e.dispatchEvent(new Event('change'));});
 await frame.waitForFunction(()=>document.querySelector('#env-feedback').textContent.includes('已保存'));

 await frame.select('#target-device','cuda:4');await frame.select('#guard-device','cuda:5');
 await frame.$eval('#target-idle-minutes',e=>{e.value='7';e.dispatchEvent(new Event('change'));});
 await frame.waitForFunction(()=>JSON.parse(localStorage.getItem('envcard.guardrail.bindings.v1')).target.idle_unload_minutes===7);
 await frame.waitForFunction(()=>document.querySelector('#env-feedback').textContent.includes('下次审计'));
 await frame.type('#prompt','hello');await frame.click('#submit');await frame.waitForFunction(()=>document.querySelector('#explanation').textContent==='拦截解释');assert.equal(audits,1);assert(await frame.$eval('#error',e=>e.hidden));
 await frame.click('[data-stage="static"]');assert(await frame.$eval('#target-device',e=>e.disabled));assert.equal(await frame.$eval('#target-device',e=>e.value),'cuda:4');

 for(const stage of ['input','output']) {
   const record=staticRecord(stage);
   await frame.click(`[data-static-stage="${stage}"]`);
   await frame.$eval('#prompt',(e,value)=>e.value=value,record.request.text);
   if(stage==='output')await frame.$eval('#response',(e,value)=>e.value=value,record.request.response);
   await frame.click('#submit');
   await frame.waitForFunction(explanation=>document.querySelector('#explanation').textContent===explanation,{},record.response.explanation);
   assert.equal(await frame.$eval('#explanation-title',e=>e.textContent),stage==='input'?'静态输入审计解释':'静态输出审计解释');
 }
 await frame.click('[data-stage="chat"]');assert(!(await frame.$eval('#target-device',e=>e.disabled)));
 await frame.click('.ec-btn.ec-primary');await frame.waitForFunction(()=>document.querySelector('.ec-validate-result').textContent.includes('通过'));
 assert.equal(config.models.guard.extra.device,'cuda:5');assert.equal(config.models.target.extra.device,'cuda:4');assert.equal(config.models.target.extra.idle_unload_minutes,7);
 if(embedded){const stored=await frame.evaluate(()=>JSON.parse(localStorage.getItem('hub.env.guardrail.v1')));assert.equal(stored.roles.target.entry.extra.device,'cuda:4');assert.equal(stored.env.device,'cuda:5');assert((await page.evaluate(()=>messages)).some(m=>m.type==='trustllm-hub-env'&&m.models.target.extra?.device==='cuda:4'));}
 await frame.$eval('#target-idle-minutes',e=>{e.value='-1';e.dispatchEvent(new Event('change'));});
 await frame.waitForFunction(()=>document.querySelector('#env-feedback').textContent.includes('无效'));
 await frame.$eval('#target-idle-minutes',e=>{e.value='7';e.dispatchEvent(new Event('change'));});
 await frame.waitForFunction(()=>document.querySelector('#env-feedback').textContent.includes('已保存'));
 active=structuredClone(config);
 // Reload only the child so the host's initialization does not clear its persisted bindings.
 if(embedded)await frame.goto('http://guardrail.test'+prefix);else await page.reload();
 await frame.waitForSelector('[data-run-mode="live"]');
 await frame.click('[data-run-mode="live"]');
 await frame.waitForSelector('#target-device');await frame.waitForFunction(()=>document.querySelector('#env-feedback').textContent==='配置已保存');
 assert.equal(await frame.$eval('#guard-device',e=>e.value),'cuda:5');assert.equal(await frame.$eval('#target-idle-minutes',e=>e.value),'7');
 await page.setViewport({width:390,height:844});if(embedded)await page.$eval('iframe',e=>e.style.width='100%');
 assert(await frame.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'overflow');assert.deepEqual(errors,[]);assert(saves>0);
 console.log('PASS environment card:',embedded?'hub':'standalone');await page.close();
}
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exit(1)});
