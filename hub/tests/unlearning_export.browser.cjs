// Uses the running Hub and chapter UI. Exports only; never starts training.
const {launch}=require('puppeteer');
const assert=require('node:assert/strict');
const base=process.env.HUB_TEST_URL || 'http://127.0.0.1:8680';
(async()=>{
  const browser=await launch({headless:true,executablePath:process.env.CHROMIUM_PATH,args:['--no-sandbox']});
  try {
    const page=await browser.newPage();
    const errors=[], exports=[];
    let runRequests=0;
    page.on('pageerror',err=>errors.push(err.message));
    await page.setViewport({width:1440,height:1000});
    await page.evaluateOnNewDocument(()=>{
      if(window.parent===window){
        localStorage.clear();
        localStorage.setItem('unlearning.training.v1',JSON.stringify({muse_source:'local',muse_data_root:'/stale/path'}));
        localStorage.setItem('hub.common.v1',JSON.stringify({model:{source:'hf',repo:'locuslab/tofu_ft_llama2-7b'},device:'auto',dtype:'auto',seed:17}));
      }
    });
    await page.setRequestInterception(true);
    page.on('request',req=>{
      const url=new URL(req.url());
      if(url.pathname==='/api/runs'&&req.method()==='POST') {runRequests++;return req.abort();}
      // Isolate status polling from real jobs without touching the live service.
      if(url.pathname.endsWith('/api/train/status'))return req.respond({status:200,contentType:'application/json',body:'{"status":"idle"}'});
      if(url.pathname.endsWith('/api/train/logs'))return req.respond({status:200,contentType:'application/json',body:'{"lines":[],"next_offset":0}'});
      if(url.pathname==='/api/yaml'&&req.method()==='POST')exports.push(JSON.parse(req.postData()));
      req.continue();
    });
    await page.goto(base+'/chapter.html?toolkit=unlearning');
    await page.waitForSelector('#chapter-iframe');
    const frame=await (await page.$('#chapter-iframe')).contentFrame();
    await frame.waitForSelector('[data-method="rmu"]');
    await frame.select("#model-source","huggingface");
    await frame.$eval("#model",el=>el.value="locuslab/tofu_ft_llama2-7b");
    assert.equal(await page.$('#config-panel,#btn-panel,#btn-run,#yaml-modal,#params'),null);
    // Hub 已移除导出按钮，直接验证独立章节的快照协议与后端 YAML 接口。
    const exportSnapshot=()=>page.evaluate(async()=>{
      const target=document.querySelector('#chapter-iframe')?.contentWindow;
      if(!target)return null;
      const requestId=String(performance.now());
      const config=await new Promise((resolve,reject)=>{
        const timeout=setTimeout(()=>reject(new Error('snapshot timeout')),5000);
        function receive(event){
          if(event.source!==target || event.origin!==location.origin ||
             event.data?.type!=='unlearning-training-snapshot' || event.data.requestId!==requestId)return;
          clearTimeout(timeout);
          window.removeEventListener('message',receive);
          resolve(event.data.config);
        }
        window.addEventListener('message',receive);
        target.postMessage({type:'unlearning-request-snapshot',requestId},location.origin);
      });
      return config ? HUB.post('/api/yaml',config) : null;
    });
    assert.equal(await frame.$eval('[data-retain-loss][aria-pressed="true"]',el=>el.dataset.retainLoss),'ce');
    for(const method of ['npo','rmu','dpo','idk','simnpo','ga','me']) {
      await frame.click(`[data-method="${method}"]`);
      if(method==='rmu') {
        assert.equal(await frame.$eval('[data-retain-loss="activation_mse"]',el=>el.disabled),true);
        assert.equal(await frame.$eval('[data-retain-loss][aria-pressed="true"]',el=>el.dataset.retainLoss),'activation_mse');
      } else {
        assert.equal(await frame.$eval('#retain-loss',el=>el.disabled),false);
        if(method==='dpo')assert.equal(await frame.$eval('[data-retain-loss][aria-pressed="true"]',el=>el.dataset.retainLoss),'kl');
        await frame.click('[data-retain-loss="kl"]');
      }
      // Deliberately change DOM values without change/input events: export must
      // read the current form, not the latest postMessage or localStorage state.
      await frame.evaluate(()=>{
        document.querySelector('#seed').value=42;
        document.querySelector('#learning-rate').value='0.00003';
        document.querySelector('#layers').value='0,1,2';
        document.querySelector('#steering-coeff').value='2.7';
        document.querySelector('#retain-weight').value='3.5';
        document.querySelector('#beta').value='0.24';
        document.querySelector('#gamma').value='0.6';
      });
      assert.ok((await exportSnapshot()).yaml);
      const config=exports.at(-1);
      assert.equal(config.chapter,'5-1');assert.equal(config.toolkit,'unlearning');
      assert.equal(config.common.seed,42);assert.equal(config.common.device,'auto');
      assert.equal(config.models.default.repo,'locuslab/tofu_ft_llama2-7b');
      assert.equal(config.chapter_params.method,method);
      assert.equal(config.chapter_params.lora,method!=='rmu');
      assert.equal(config.chapter_params.retain_loss,method==='rmu'?'activation_mse':'kl');
      assert.equal(config.chapter_params.learning_rate,0.00003);
      assert(!('evaluate' in config.chapter_params));
      if(method==='rmu'){
        assert.equal(config.chapter_params.layers,'0,1,2');assert.equal(config.chapter_params.steering_coeff,2.7);
        assert.equal(config.chapter_params.retain_weight,3.5);
        assert(!('lora_rank' in config.chapter_params));assert(!('beta' in config.chapter_params));
      }else assert(!('layers' in config.chapter_params));
      assert.equal('chosen_path' in config.chapter_params,method==='dpo');
      assert.equal('refusal_path' in config.chapter_params,method==='idk');
    }
    await frame.click('#lora');
    assert.ok((await exportSnapshot()).yaml);
    assert.equal(exports.at(-1).chapter_params.lora,false);
    assert(!('lora_rank' in exports.at(-1).chapter_params));
    await frame.select('#benchmark','muse');
    await frame.select('#muse-corpus','books');
    for(const split of ['retain1','retain2']) {
      await frame.select('#muse-retain-split',split);
      assert.ok((await exportSnapshot()).yaml);
      const params=exports.at(-1).chapter_params;
      assert.equal(params.benchmark,'muse');assert.equal(params.muse_corpus,'books');
      assert.equal(params.muse_source,'huggingface');assert.equal(params.muse_forget_split,'forget');
      assert.equal(params.muse_retain_split,split);assert(!('forget_split' in params));
      assert(!('muse_data_root' in params));
    }
    const reloaded=frame.waitForNavigation();await frame.evaluate(()=>location.reload());await reloaded;
    await frame.waitForSelector('#benchmark');
    assert.equal(await frame.$eval('#benchmark',el=>el.value),'muse');
    assert.equal(await frame.$eval('#muse-corpus',el=>el.value),'books');
    assert.equal(await frame.$('#muse-source'),null);
    assert.equal(await frame.$eval('#muse-retain-split',el=>el.value),'retain2');
    assert.equal(await frame.$eval('[data-method="idk"]',el=>el.disabled),true);
    // Invalid forms cannot export the last successful snapshot.
    await frame.$eval('#model',el=>el.value='');
    const count=exports.length;
    assert.equal(await exportSnapshot(),null);
    assert.equal(exports.length,count);
    assert.equal(runRequests,0);
    assert.deepEqual(errors,[]);
    console.log('PASS: seven methods export fresh form snapshots through real Hub YAML API; no duplicate controls or runs; invalid forms fail closed');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
