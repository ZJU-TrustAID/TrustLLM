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
    const visible=id=>page.$eval('#'+id,el=>!!el.getClientRects().length);
    for(const id of ['config-panel','btn-panel','btn-run'])assert.equal(await visible(id),false,id);
    assert.equal(await page.$$('#params input,#params select,#params textarea').then(x=>x.length),0);
    assert.equal(await frame.$eval('[data-retain-loss][aria-pressed="true"]',el=>el.dataset.retainLoss),'ce');
    for(const method of ['npo','rmu','dpo','idk','simnpo','ga','me']) {
      await frame.click(`[data-method="${method}"]`);
      if(method==='rmu') {
        assert.equal(await frame.$eval('#retain-loss',el=>el.disabled),true);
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
      const responsePromise=page.waitForResponse(r=>r.url()===base+'/api/yaml'&&r.request().method()==='POST');
      await page.click('#btn-yaml');
      const response=await responsePromise;
      assert.equal(response.status(),200);
      const result=await response.json();
      await page.waitForFunction(()=>document.querySelector('#yaml-modal').style.display==='flex');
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
      assert.equal(await page.$eval('#yaml-text',el=>el.value),result.yaml);
      assert.equal(await page.$eval('#yaml-text',el=>el.readOnly),true);
      assert.equal(await visible('btn-run-modal'),false);assert.equal(await visible('btn-yaml-revalidate'),false);
      await page.click('#btn-yaml-close');
      assert.equal(await visible('config-panel'),false);
    }
    await frame.click('#lora');
    const fullResponse=page.waitForResponse(r=>r.url()===base+'/api/yaml'&&r.request().method()==='POST');
    await page.click('#btn-yaml');
    assert.equal((await fullResponse).status(),200);
    await page.waitForFunction(()=>document.querySelector('#yaml-modal').style.display==='flex');
    assert.equal(exports.at(-1).chapter_params.lora,false);
    assert(!('lora_rank' in exports.at(-1).chapter_params));
    await page.click('#btn-yaml-close');
    await frame.select('#benchmark','muse');
    await frame.select('#muse-corpus','books');
    for(const split of ['retain1','retain2']) {
      await frame.select('#muse-retain-split',split);
      const responsePromise=page.waitForResponse(r=>r.url()===base+'/api/yaml'&&r.request().method()==='POST');
      await page.click('#btn-yaml');
      assert.equal((await responsePromise).status(),200);
      await page.waitForFunction(()=>document.querySelector('#yaml-modal').style.display==='flex');
      const params=exports.at(-1).chapter_params;
      assert.equal(params.benchmark,'muse');assert.equal(params.muse_corpus,'books');
      assert.equal(params.muse_source,'huggingface');assert.equal(params.muse_forget_split,'forget');
      assert.equal(params.muse_retain_split,split);assert(!('forget_split' in params));
      assert(!('muse_data_root' in params));
      await page.click('#btn-yaml-close');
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
    await page.click('#btn-yaml');
    await page.waitForFunction(()=>!document.querySelector('#btn-yaml').disabled);
    assert.equal(exports.length,count);
    assert.equal(await visible('yaml-modal'),false);
    assert.equal(await page.$eval('#yaml-text',el=>el.value),'');
    // Missing iframe must fail rather than fall back to cached Hub defaults.
    await page.$eval('#chapter-iframe',el=>el.remove());
    await page.click('#btn-yaml');
    await page.waitForFunction(()=>!document.querySelector('#btn-yaml').disabled);
    assert.equal(exports.length,count);
    assert.equal(runRequests,0);
    assert.deepEqual(errors,[]);
    console.log('PASS: seven methods export fresh form snapshots through real Hub YAML API; no duplicate controls or runs; invalid and absent forms fail closed');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
