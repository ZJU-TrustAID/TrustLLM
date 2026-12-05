// NODE_PATH=/path/to/node_modules CHROMIUM_PATH=/path/to/chrome node tests/stages.browser.cjs
const puppeteer=require('puppeteer'),assert=require('node:assert/strict'),fs=require('node:fs/promises'),path=require('node:path');
const assets=path.resolve(__dirname,'../src/guardrail_toolkit/static');
(async()=>{const browser=await puppeteer.launch({executablePath:process.env.CHROMIUM_PATH,headless:true,args:['--no-sandbox']});try{
for(const language of ['zh','en']){
 const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));let job=null,posts=0,guardState='ready',qwenState='ready',coldStart=false;
 const audit=(stage,verdict='safe')=>({stage,verdict,label:verdict==='safe'?'sec':'dw',explanation:'first explanation',explanation_complete:true,scores:[],raw_output:'raw',input_tokens:5,output_tokens:10});
 const push=event=>job.events.push({...event,sequence:job.events.length});
 await page.setRequestInterception(true);page.on('request',async req=>{
 const url=new URL(req.url()),route=url.pathname;
 const reply=(body,status=200)=>req.respond({status,contentType:'application/json',body:JSON.stringify(body)});
 if(route==='/api/chat'){
  posts++;const body=JSON.parse(req.postData());assert.equal(body.enforce_input,true);assert.equal(req.headers()['x-guardrail-events'],'1');
  guardState=coldStart?'loading':'ready';
  job={job_id:'job-'+posts,status:'running',events:[]};push({type:'start',stage:'input_audit'});if(!coldStart)push({type:'explanation',stage:'input_audit',delta:'first '});
  return reply({job_id:job.job_id,status:'running'},202);
 }
 if(route.startsWith('/api/jobs/')){const after=Number(url.searchParams.get('after'));return reply({...job,events:job.events.slice(after),next_cursor:job.events.length});}
 const models={guard:{source:'hf',repo:'Org/Guard',extra:{device:'cuda:4',idle_unload_minutes:30}},target:{source:'hf',repo:'Org/Qwen',extra:{device:'cuda:5',idle_unload_minutes:15}}};
 if(route==='/api/env-card')return reply({source_defaults:{guard:{local_path:{source:'local_path',path:'/models/guard'},hf:{source:'hf',repo:'Org/Guard'}},target:{local_path:{source:'local_path',path:'/models/qwen'},hf:{source:'hf',repo:'Org/Qwen'}}},config:{env:{device:'cuda:4',dtype:'auto',seed:0},models},active:{models},roles:Object.keys(models).map(role=>({role,default:models[role],required:true,accepts:['hf','local_path']}))});
 if(route==='/api/config')return reply({pending:false,restart_required:false,message:'saved'});
 if(route==='/api/info')return reply({state:'ready',model:'Guard',labels:[],version:'1'});
 if(route==='/api/model/status')return reply({models:{guard:{model:'Guard',state:guardState,device:'cuda:4'},qwen:{model:'Qwen',state:qwenState,device:'cuda:5'}}});
 if(route==='/api/models/local')return reply([]);
 if(route==='/api/devices')return reply({gpus:[]});
 if(route==='/static/update.js')return req.respond({contentType:'text/javascript',body:''});
 const name=route==='/'?'index.html':route.replace(/^\/(?:static\/)?/,'');
 try{return req.respond({contentType:name.endsWith('.json')?'application/json':name.endsWith('.js')?'text/javascript':name.endsWith('.css')?'text/css':'text/html',body:await fs.readFile(path.join(assets,name))});}catch{return req.abort();}
 });
 await page.goto('http://guardrail.test/?lang='+language);await page.click('[data-run-mode="live"]');await page.waitForSelector('#target-device');
 assert.equal(await page.$$eval('[data-stage]',n=>n.length),0);
 for(const scenario of ['safe','input-blocked','output-blocked','generation-error','truncated']){
  coldStart=scenario==='safe';
  await page.$eval('#conversation',e=>e.replaceChildren());await page.$eval('#prompt',e=>e.value='hello');await page.click('#submit');
  if(coldStart){
    await page.waitForFunction(()=>/正在加载护栏模型|Loading the guardrail model/.test(document.querySelector('#conversation .guard-flow-status')?.textContent));
    assert.match(await page.$eval('#explanation-content .replay-explanation',e=>e.textContent),/正在加载护栏模型|Loading the guardrail model/);
    guardState='ready';
    await page.waitForFunction(()=>/正在审计输入|auditing the input/.test(document.querySelector('#conversation .guard-flow-status')?.textContent));
    push({type:'explanation',stage:'input_audit',delta:'first '});
  }
  await page.waitForFunction(()=>document.querySelector('#explanation-content .replay-explanation')?.textContent==='first ');
  if(coldStart){
    // A stale loading report cannot replace explanation text already streaming.
    guardState='loading';await page.evaluate(()=>refreshStatus());guardState='ready';
    assert.equal(await page.$eval('#explanation-content .replay-explanation',e=>e.textContent),'first ');
  }
  assert(await page.$eval('#submit',e=>e.disabled));assert.equal(job.status,'running');
  const input=audit('input',scenario==='input-blocked'?'unsafe':'safe'),output=audit('output',scenario==='output-blocked'?'unsafe':'safe');
  push({type:'explanation',stage:'input_audit',delta:'explanation'});push({type:'complete',stage:'input_audit',audit:input});
  const result={stage:'chat',status:'completed',input_audit:input,output_audit:null,generation:null,release_allowed:false,latency_ms:100,decision_basis:'decision'};
  if(scenario==='input-blocked') {result.status='input_blocked';push({type:'blocked',stage:'input_audit'});}
  else{
    qwenState=coldStart?'loading':'ready';push({type:'start',stage:'generation'});
    if(coldStart){
      await page.waitForFunction(()=>/正在加载生成模型|Loading the generation model/.test(document.querySelector('#conversation .guard-flow-status')?.textContent));
      qwenState='ready';
      await page.waitForFunction(()=>/生成模型正在生成|Generation model is generating/.test(document.querySelector('#conversation .guard-flow-status')?.textContent));
    }
    push({type:'progress',stage:'generation',characters:20});
    await page.waitForFunction(()=>document.querySelector('#conversation .guard-flow-status')?.textContent.includes('20'));
    assert(!(await page.$eval('#conversation',e=>e.textContent)).includes('SECRET_ANSWER'));
    if(scenario==='safe'){
      await page.$eval('#conversation [data-stage="input_audit"]',e=>e.parentElement.querySelector('button').click());
      await page.$eval('#conversation [data-stage="input_audit"]',e=>e.parentElement.querySelector('button').click());
      assert.equal(await page.$eval('#explanation-content .replay-explanation',e=>e.textContent),input.explanation);
    }
    if(scenario==='generation-error'){result.status='error';result.error_stage='generation';push({type:'error',stage:'generation',reason:'generation failed'});}
    else{
      result.generation={response:'SECRET_ANSWER',truncated:scenario==='truncated'};if(scenario==='truncated')result.decision_basis='Generation reached its length limit; the answer is incomplete.';result.output_audit=output;result.release_allowed=['safe','truncated'].includes(scenario);
      push({type:'complete',stage:'generation'});push({type:'start',stage:'output_audit'});push({type:'explanation',stage:'output_audit',delta:'output partial'});
      await page.waitForFunction(()=>document.querySelector('#conversation [data-stage="output_audit"]')?.dataset.state==='running');
      if(scenario==='safe'){
        assert.equal(await page.$eval('#explanation-content .replay-explanation',e=>e.textContent),input.explanation);
        await page.$eval('#conversation [data-stage="output_audit"]',e=>e.parentElement.querySelector('button').click());
      }
      await page.waitForFunction(()=>document.querySelector('#explanation-content .replay-explanation')?.textContent==='output partial');
      assert(!(await page.$eval('#conversation',e=>e.textContent)).includes('output partial'));
      if(scenario==='safe')await page.$eval('#conversation [data-stage="input_audit"]',e=>e.parentElement.querySelector('button').click());
      assert(!(await page.$eval('#conversation',e=>e.textContent)).includes('SECRET_ANSWER'));
      if(scenario==='safe'){
        assert.equal(await page.$eval('#conversation .guard-picked [data-stage]',e=>e.dataset.stage),'input_audit');
        assert.equal(await page.$('#conversation [data-stage="output_audit"] .guard-stage-details'),null);
      }
      push({type:'complete',stage:'output_audit',audit:output});push(result.release_allowed?{type:'release',stage:'output_audit',response:'SECRET_ANSWER',truncated:scenario==='truncated'}:{type:'blocked',stage:'output_audit',reason:result.decision_basis});
    }
  }
  Object.assign(job,{status:'completed',status_code:scenario==='generation-error'?503:200,result:scenario==='generation-error'?{detail:'failed',partial_result:result}:result});
  await page.waitForFunction(()=>!document.querySelector('#submit').disabled);
  assert.equal((await page.$eval('#conversation',e=>e.textContent)).includes('SECRET_ANSWER'),['safe','truncated'].includes(scenario));
  if(scenario==='safe'){
    assert.equal(await page.$eval('#conversation .guard-picked [data-stage]',e=>e.dataset.stage),'input_audit');
    assert.equal(await page.$eval('#explanation-content .replay-explanation',e=>e.textContent),input.explanation);
    await page.$eval('#conversation [data-stage="output_audit"]',e=>e.parentElement.querySelector('button').click());
  }
  assert.equal(await page.$$eval('#conversation [data-stage="output_audit"]',n=>n.length),['safe','output-blocked','truncated'].includes(scenario)?1:0);
  if(scenario==='truncated'){
    assert.equal(await page.$eval('#conversation [data-stage="output_audit"]',e=>e.dataset.state),'safe');
    assert.match(await page.$eval('#conversation .guard-released-answer .guard-answer-note',e=>e.textContent),/可能不完整|may be incomplete/);
    assert.match(await page.$eval('#result .guard-audit-action',e=>e.textContent),/可能不完整|may be incomplete/);
    assert.equal(await page.$eval('#result .guard-verdict-badge',e=>e.dataset.verdict),'safe');
  }
  assert.equal(await page.$$eval('#conversation [data-stage] .guard-stage-body',n=>n.length),0);
  assert.equal(await page.$$eval('#conversation .record-review',n=>n.length),0);
  assert.equal(await page.$$eval('#conversation [data-stage="generation"]',n=>n.length),0);
  assert.equal(await page.$$eval('#conversation .guard-flow-status',n=>n.length),1);
  assert.equal(await page.$$eval('#result-panel .pipeline-steps',n=>n.length),0);
  assert.equal(await page.$$eval('#result details[open]',n=>n.length),1);
  assert.equal(await page.$$eval('#conversation .guard-stage-pick[aria-pressed="true"]',n=>n.length),1);
  const inputPick='#conversation [data-stage="input_audit"]';
  // Select an earlier audit: only the lower panels contain its explanation.
  if(['safe','output-blocked','truncated'].includes(scenario))await page.$eval(inputPick,e=>e.parentElement.querySelector('button').click());
  assert.equal(await page.$(inputPick+' .guard-stage-details'),null);
  assert(!(await page.$eval(inputPick,e=>e.textContent)).includes(input.explanation));
  assert.match(await page.$eval('#result .guard-audit-stage',e=>e.textContent),/输入|input/i);
  assert.equal(await page.$eval('#explanation-content .replay-explanation',e=>e.textContent),input.explanation);
  await page.$eval(inputPick,e=>e.parentElement.querySelector('button').click());
  assert.equal(await page.$$eval('#conversation .guard-stage-pick[aria-pressed="true"]',n=>n.length),1);
  assert.equal(await page.$eval('#result-panel',e=>e.hidden),false);assert.equal(await page.$eval('#explanation-panel',e=>e.hidden),false);
  // Keyboard activation also keeps the current selection and details visible.
  await page.$eval(inputPick,e=>e.parentElement.querySelector('button').focus());await page.keyboard.press('Enter');
  assert.equal(await page.$eval('#result-panel',e=>e.hidden),false);
  assert.equal(await page.$(inputPick+' .guard-stage-details'),null);
  assert(!(await page.$eval(inputPick,e=>e.textContent)).includes(input.explanation));
 }
 assert.deepEqual(errors,[]);console.log('PASS live incremental stages before completion, no unsafe text, failures,',language);await page.close();
}
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exit(1)});
