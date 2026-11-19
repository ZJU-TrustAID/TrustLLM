(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const text = (node, value) => { node.textContent = value == null ? '' : String(value); };
  const make = (tag, className = '', value) => { const node = document.createElement(tag); node.className = className; if (value != null) text(node, value); return node; };
  const state = {
    mode:'preset', examples:[], replays:[], principles:[], replayKind:'record', replayCache:new Map(), loadingReplay:false, replayPartial:null,
    example:'whales', language:'en', focus:'defense', open:null, principleThreshold:{}, recordId:null,
    preset:{defense:'KGW', attack:'LLMP', prompt:''}, result:null, activeVariant:0, capabilities:null,
    running:false, controller:null, followReply:true, environmentReady:false, configError:'',
    live:{defense:'KGW', attack:'LLMP', prompt:'', result:null, partial:null,
      defenses:{KGW:{gamma:.5,delta:2,z_threshold:4,max_new_tokens:128}, Unigram:{gamma:.5,delta:2,z_threshold:4,max_new_tokens:128}, SynthID:{ngram_len:5,z_threshold:3,max_new_tokens:128}, UW:{context_length:5,p_threshold:.0005,max_new_tokens:128}},
      attacks:{LLMP:{attack_temperature:.7,attack_top_p:.9,attack_max_new_tokens:128}, SIRA:{self_information_threshold:30,attack_max_new_tokens:128}, SA:{k_top_tokens:10,alpha_smoothness:1,confidence_norm_samples:32}}},
  };
  const methods = [['KGW','上下文红绿名单'],['Unigram','固定红绿名单'],['SynthID','分层密钥打分'],['UW','无偏重加权']];
  const erasures = {
    none:['不擦除','仅生成与检测'], LLMP:['LLMP','模型改写 · 共享权重'],
    SIRA:['SIRA','自信息分析与两阶段改写'], SA:['SA','概率平滑 · KGW / Unigram'],
  };
  const selection = () => state.mode === 'preset' ? state.preset : state.live;
  const compatible = () => selection().attack !== 'SA' || ['KGW','Unigram'].includes(selection().defense);
  const hasModel = snapshot => { const entry=snapshot?.models?.default; return !!(entry && (entry.source==='hf' ? entry.repo : entry.path)?.trim()); };
  const label = variant => variant.label === 'Watermarked' ? '水印生成文本' : variant.label === 'Attacked' ? `${variant.attack_method || 'LLMP'} 擦除文本` : variant.label;
  const {renderScores, renderVariant} = window.createMarksecEvidence({state,byId,make,text,label});
  const exampleContent = () => state.examples.find(item => item.id === state.example)?.[state.language];
  const replayId=()=>`${state.example}-${state.language}-${state.preset.defense}-${state.preset.attack}`;
  const isPrinciple=()=>state.mode==='preset' && state.replayKind==='principle';
  const selectedPreset = () => isPrinciple()
    ? state.principles.find(item=>item.example_id===state.example&&item.language===state.language&&item.watermark.type===state.preset.defense)
    : state.replayCache.get(replayId());
  const recordBrowser=MarksecExperiments.browser(byId('open-records'));
  let replaySerial=0;
  function persistDraft() {
    try { localStorage.setItem('marksec.draft.v1',JSON.stringify({mode:state.mode,example:state.example,language:state.language,
      live:{defense:state.live.defense,attack:state.live.attack,prompt:state.live.prompt,defenses:state.live.defenses,attacks:state.live.attacks}})); } catch {}
  }
  try { const saved=JSON.parse(localStorage.getItem('marksec.draft.v1')||'null');if(saved?.live) {
    if(methods.some(([id])=>id===saved.live.defense))state.live.defense=saved.live.defense;
    if(Object.hasOwn(erasures,saved.live.attack))state.live.attack=saved.live.attack;
    if(typeof saved.live.prompt==='string')state.live.prompt=saved.live.prompt;
    for(const [key,values] of Object.entries(saved.live.defenses||{}))if(Object.hasOwn(state.live.defenses,key))Object.assign(state.live.defenses[key],values);
    for(const [key,values] of Object.entries(saved.live.attacks||{}))if(Object.hasOwn(state.live.attacks,key))Object.assign(state.live.attacks[key],values);
    if(saved.mode==='live')state.mode='live';if(['en','zh'].includes(saved.language))state.language=saved.language;
    if(['whales','watermark','retrieval','privacy'].includes(saved.example))state.example=saved.example;
  }} catch {}
  function currentSnapshot() {
    if(state.mode==='preset') {
      if(isPrinciple())throw new Error('原理演示使用模拟证据，不对应真实运行配置。请切换算法回放或实时模型。');
      if(state.loadingReplay||!state.result?.experiment_config)throw new Error('请先选择并加载一条真实算法记录。');
      return JSON.parse(JSON.stringify(state.result.experiment_config));
    }
    if(!state.environmentReady)throw new Error('环境配置尚未就绪。');
    return MarksecExperiments.snapshot(state.live,EnvCard.state());
  }
  function sendSnapshot(requestId=null) {
    if(window.parent===window)return;
    let config=null,error='';try{config=currentSnapshot();}catch(exc){error=exc.message;}
    window.parent.postMessage({type:'marksec-experiment-snapshot',requestId,config,error,mode:state.mode,
      replayKind:state.replayKind,running:state.running},location.origin);
  }
  window.addEventListener('message',event=>{
    if(event.source===window.parent&&event.origin===location.origin&&event.data?.type==='marksec-request-snapshot')sendSnapshot(event.data.requestId);
  });
  async function loadReplay(submit=false) {
    if(!submit){++replaySerial;state.loadingReplay=false;state.replayPartial=null;state.result=null;setFeedback('');render();return;}
    const serial=++replaySerial;state.loadingReplay=true;state.replayPartial=null;state.result=null;state.followReply=true;render();
    try {
      let item;
      if(isPrinciple()) {
        if(!state.principles.length)state.principles=await fetch('v1/principles').then(readResponse);
        item=selectedPreset();if(item)item=JSON.parse(JSON.stringify(item));
      } else {
        const id=replayId();
        if(state.replays.some(record=>record.id===id)) {
          if(!state.replayCache.has(id))state.replayCache.set(id,await fetch('v1/replays/'+encodeURIComponent(id)).then(readResponse));
          item=state.replayCache.get(id);
        }
      }
      if(serial!==replaySerial||state.mode!=='preset')return;
      if(item) {
        state.replayPartial={prompt:item.prompt,text:''};renderConversation();
        const characters=Array.from(item.variants[0].text);
        for(let index=0;index<characters.length;index++) {
          if(serial!==replaySerial||state.mode!=='preset')return;
          state.replayPartial.text+=characters[index];
          const target=byId('replay-answer-text');if(target)text(target,state.replayPartial.text);
          if(state.followReply){const area=byId('conversation');area.scrollTop=area.scrollHeight;}
          await new Promise(resolve=>setTimeout(resolve,12));
        }
      }
      if(serial!==replaySerial||state.mode!=='preset')return;
      state.replayPartial=null;state.result=item||null;state.activeVariant=0;
      setFeedback(item?'':'该组合暂无经过核验的真实记录，请选择其他方法。');
    }catch(error){if(serial===replaySerial)setFeedback(error.message);}
    finally{if(serial===replaySerial){state.loadingReplay=false;render();}}
  }
  function setFeedback(message) { text(byId('feedback'),message); byId('feedback').hidden = !message; }
  async function readResponse(response) {
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '请求失败，请检查配置。');
    return data;
  }
  function invalidateLive() {
    state.live.result = null;
    if(!state.running) state.live.partial = null;
    if (state.mode === 'live') { state.result = null; byId('results').hidden = true; renderConversation(); }
  }
  function closeMenus(focus = false) {
    const previous = state.open; state.open = null;
    for (const kind of ['defense','attack']) {
      byId(kind+'-choices').hidden = true;
      byId(kind+'-trigger').setAttribute('aria-expanded','false');
    }
    if (focus && previous) byId(previous+'-trigger').focus();
  }
  function positionMenu() {
    if (!state.open) return;
    const trigger = byId(state.open+'-trigger'), menu = byId(state.open+'-choices');
    const rect = trigger.getBoundingClientRect();
    const width = Math.min(Math.max(rect.width,300),window.innerWidth-24);
    const below = window.innerHeight-rect.bottom-16, above = rect.top-16;
    const upwards = below < 220 && above > below;
    menu.style.width = width+'px';
    menu.style.left = Math.max(12,Math.min(rect.left,window.innerWidth-width-12))+'px';
    menu.style.maxHeight = Math.max(80,Math.min(320,upwards ? above : below))+'px';
    menu.style.top = (upwards ? Math.max(12,rect.top-menu.offsetHeight-6) : rect.bottom+6)+'px';
  }
  function toggleMenu(kind) {
    const open = state.open === kind; closeMenus();
    byId('prompt-popover').hidden = true;
    if (!open) { state.open = kind; renderMethods(); positionMenu(); }
  }
  function choice(title, detail, pressed, click, badge) {
    const node = make('button','choice'); node.type = 'button'; node.setAttribute('aria-pressed',String(pressed));
    node.disabled = state.running; node.append(make('strong','',title),make('small','',detail));
    if (badge) node.append(make('em','',badge));
    node.addEventListener('click',click); return node;
  }
  function chooseMethod(kind,name) {
    selection()[kind] = name; state.focus = kind; closeMenus(true); state.activeVariant = 0;
    if (state.mode === 'preset') { loadReplay(); return; } else invalidateLive();
    setFeedback(compatible() ? '' : 'SA 当前支持 KGW / Unigram；请选择对应水印或其他擦除方法。'); render();
  }
  function renderMethods() {
    const current = selection(), preset = state.mode === 'preset';
    byId('erasure-group').hidden=isPrinciple();
    for (const kind of ['defense','attack']) {
      const menu = byId(kind+'-choices'); menu.replaceChildren(); menu.hidden = state.open !== kind;
      byId(kind+'-trigger').disabled = state.running;
      byId(kind+'-trigger').setAttribute('aria-expanded',String(state.open === kind));
    }
    text(byId('defense-name'),current.defense);
    text(byId('attack-name'),erasures[current.attack][0]);
    for (const [name,detail] of methods) byId('defense-choices').append(choice(name,detail,current.defense===name,() => chooseMethod('defense',name)));
    for (const name of (preset ? ['none','LLMP','SIRA','SA'] : state.capabilities?.attacks || ['none','LLMP','SIRA','SA'])) {
      const [title,detail] = erasures[name];
      const available=!preset || state.replays.some(record=>record.example_id===state.example&&record.language===state.language&&record.watermark===current.defense&&record.attack===name);
      const button = choice(title,detail,current.attack===name,() => chooseMethod('attack',name),preset?(available?'实测记录':'暂无记录'):name==='SA'?'需校准':'');
      button.disabled=state.running||!available;
      byId('attack-choices').append(button);
    }
    positionMenu();
  }
  function useExample(id) {
    if (state.running) return;
    state.example = id; state.activeVariant = 0;
    if (state.mode === 'preset') {state.preset.prompt=exampleContent()?.prompt || '';loadReplay();}
    else { state.live.prompt = exampleContent()?.prompt || ''; invalidateLive(); }
    byId('prompt-popover').hidden = true; byId('prompt-presets').setAttribute('aria-expanded','false');
    render(); byId('prompt').focus();
  }
  function renderExamples() {
    byId('prompt-preset-list').replaceChildren();
    for (const item of state.examples) {
      const prompt = make('button','rd-popover-item'); prompt.type='button';prompt.disabled=state.running;
      prompt.append(make('strong','',item.title),make('span','',item[state.language].prompt));
      prompt.addEventListener('click',() => useExample(item.id)); byId('prompt-preset-list').append(prompt);
    }
    for (const lang of ['en','zh']) { byId('example-'+lang).setAttribute('aria-pressed',String(state.language===lang)); byId('example-'+lang).disabled=state.running; }
  }
  function renderConversation() {
    const area=byId('conversation'); area.replaceChildren();
    const pending=state.running && state.mode==='live'; area.setAttribute('aria-busy',String(pending||state.loadingReplay));
    const partial=state.mode==='live' ? state.live.partial : null;
    if(state.mode==='preset'&&state.replayPartial) {
      area.append(make('div','rd-msg user',state.replayPartial.prompt));
      const answer=make('div','rd-msg assistant');answer.setAttribute('aria-live','off');
      const content=make('span','',state.replayPartial.text);content.id='replay-answer-text';answer.append(content);
      if(state.loadingReplay){const caret=make('span','rd-stream-caret','▍');caret.setAttribute('aria-hidden','true');answer.append(caret);}
      else answer.append(make('div','rd-stream-status is-idle','已停止回放'));
      area.append(answer);return;
    }
    if(state.loadingReplay) {area.append(make('div','rd-msg user',state.preset.prompt),make('div','rd-msg assistant','正在读取已保存的回答…'));return;}
    if (!state.result && !pending && !partial) {
      return;
    }
    area.append(make('div','rd-msg user',partial ? partial.prompt : state.result.prompt));
    const answer=make('div','rd-msg assistant');
    if(partial && !state.result) {
      answer.setAttribute('aria-live','off');
      const content=make('span'); content.id='stream-answer-text'; answer.append(content);
      const caret=make('span','rd-stream-caret','▍'); caret.id='stream-caret'; caret.setAttribute('aria-hidden','true'); answer.append(caret);
      const status=make('div','rd-stream-status'); status.id='stream-status'; status.setAttribute('role','status'); status.setAttribute('aria-live','polite');
      const dots=make('span','rd-stream-dots'); dots.setAttribute('aria-hidden','true');
      for(let i=0;i<3;i++) dots.append(make('i'));
      const caption=make('span'); caption.id='stream-caption'; status.append(dots,caption); answer.append(status);
    } else text(answer,state.result.variants[0].text);
    area.append(answer);
    if(partial && !state.result) updateStream();
    if (state.followReply) area.scrollTop=area.scrollHeight;
  }
  function updateStream() {
    const partial=state.live.partial;
    if(!partial || !byId('stream-answer-text')) return;
    text(byId('stream-answer-text'),partial.text);
    const phases={loading:'正在加载模型…',generating:'正在生成回答…',erasing:`正在运行 ${state.live.attack} 擦除…`,detecting:'正在计算检测结果…',stopped:'已停止 · 保留已生成文字',failed:'生成未完成 · 已保留收到的文字'};
    const caption=phases[partial.phase] || '准备生成…';
    if(byId('stream-caption').textContent!==caption) text(byId('stream-caption'),caption);
    byId('stream-status').classList.toggle('is-idle',!state.running);
    byId('stream-status').classList.toggle('has-text',!!partial.text);
    byId('stream-caret').hidden=!(state.running && partial.phase==='generating' && partial.text);
    if(state.followReply) { const area=byId('conversation'); area.scrollTop=area.scrollHeight; }
  }
  async function readRunStream(response) {
    if(!response.ok) return readResponse(response);
    if(!response.body) throw new Error('浏览器不支持流式响应，请更新浏览器。');
    const reader=response.body.getReader(), decoder=new TextDecoder();
    let buffer='', result=null;
    const accept=line => {
      if(!line.trim()) return;
      const event=JSON.parse(line);
      if(event.type==='record') {
        state.recordId=event.record_id;
        try{localStorage.setItem('marksec.last-record.v1',state.recordId);}catch{}
        byId('last-record').hidden=false;
        return;
      }
      if(event.type==='error') throw new Error(event.error || '模型生成失败。');
      if(event.type==='result') { result=event.result; return; }
      const partial=state.live.partial;
      if(event.type==='delta') { partial.text+=event.text; partial.phase='generating'; }
      if(event.type==='answer') partial.text=event.text;
      if(event.type==='status') partial.phase=event.phase;
      updateStream();
    };
    try {
      while(true) {
        const {done,value}=await reader.read();
        buffer+=done ? decoder.decode() : decoder.decode(value,{stream:true});
        const lines=buffer.split('\n'); buffer=lines.pop(); lines.forEach(accept);
        if(done) break;
      }
      if(buffer.trim()) accept(buffer);
      if(!result) throw new Error('生成流意外结束，已保留收到的文字。');
      return result;
    } finally { reader.releaseLock(); }
  }
  function fieldsFor() {
    if (state.focus==='defense') {
      const fields=state.live.defense==='UW' ? [['context_length','上下文词元',1,32,1],['p_threshold','p 值阈值',.0001,.1,.0001]]
        : state.live.defense==='SynthID' ? [['ngram_len','n-gram 长度',2,8,1],['z_threshold','检测阈值',0,10,.1]]
        : [['gamma','绿色比例 γ',.01,.99,.01],['delta','偏置 δ',0,10,.1],['z_threshold','检测阈值',0,10,.1]];
      return [...fields,['max_new_tokens','生成长度',16,256,1]];
    }
    return {none:[],LLMP:[['attack_temperature','温度',.1,2,.1],['attack_top_p','Top-p',.1,1,.05],['attack_max_new_tokens','改写长度',16,256,1]],
      SIRA:[['self_information_threshold','自信息百分位',1,99,1],['attack_max_new_tokens','每阶段生成长度',16,256,1]],
      SA:[['k_top_tokens','Top-k',2,100,1],['alpha_smoothness','平滑强度 α',.1,5,.1],['confidence_norm_samples','校准样本数',8,200,1]]}[state.live.attack];
  }
  function renderParams() {
    if(isPrinciple())state.focus='defense';
    byId('attack-params-tab').hidden=isPrinciple();
    byId('defense-params-tab').setAttribute('aria-pressed',String(state.focus==='defense'));
    byId('attack-params-tab').setAttribute('aria-pressed',String(state.focus==='attack'));
    const area=byId('method-params'); area.replaceChildren();
    if (state.mode==='preset') {
      const item=state.result; if (!item) { area.append(make('p','param-note',state.loadingReplay?'正在读取记录参数…':'发送后显示回放参数')); return; }
      if(!isPrinciple()) {
        const p=item.experiment_config.chapter_params;
        const titles={gamma:'绿色比例 γ',delta:'偏置 δ',z_threshold:'检测阈值',ngram_len:'n-gram 长度',context_length:'上下文词元',p_threshold:'p 值阈值',max_new_tokens:'生成长度',attack_temperature:'温度',attack_top_p:'Top-p',attack_max_new_tokens:'改写长度',self_information_threshold:'自信息百分位',k_top_tokens:'Top-k',alpha_smoothness:'平滑强度',confidence_norm_samples:'校准样本数'};
        const attackKeys=['attack_temperature','attack_top_p','attack_max_new_tokens','self_information_threshold','k_top_tokens','alpha_smoothness','confidence_norm_samples'];
        const facts=make('dl','preset-facts');
        for(const [key,value] of Object.entries(p))if(titles[key]&&(state.focus==='attack'?attackKeys.includes(key):!attackKeys.includes(key))) {const row=make('div');row.append(make('dt','',titles[key]),make('dd','',value));facts.append(row);}
        if(state.focus==='defense'){const row=make('div');row.append(make('dt','','随机种子'),make('dd','',item.experiment_config.common.seed));facts.append(row);}
        area.append(facts);return;
      }
      const wm=item.watermark;
      const entries=state.focus==='attack' ? [['擦除方法',erasures[state.preset.attack][0]],['参数来源','固定教学示例']]
        : wm.type==='UW' ? [['方法','UW'],['重加权',wm.scheme],['上下文词元',wm.context_length],['示意 S 阈值',8]]
        : wm.type==='SynthID' ? [['方法','SynthID'],['n-gram 长度',wm.ngram_len],['密钥层数',wm.depth],['示意阈值',4]]
        : [['方法',wm.type],['绿色比例 γ',wm.gamma],['偏置 δ',wm.delta],['示意阈值',4]];
      const facts=make('dl','preset-facts'); for(const [name,value] of entries) { const row=make('div'); row.append(make('dt','',name),make('dd','',value)); facts.append(row); } area.append(facts);
      const threshold=make('label','principle-threshold','调整示意阈值'),input=make('input');input.type='range';input.min='0';input.max='20';input.step='.1';input.value=item.variants[0].detection.threshold;
      const value=make('span','',input.value);threshold.append(input,value);area.append(threshold);
      input.addEventListener('input',()=>{text(value,input.value);for(const variant of state.result.variants){const d=variant.detection;d.threshold=Number(input.value);d.is_watermarked=(d.score_kind==='sum'?d.score_value:d.z_score)>d.threshold;}renderScores();renderVariant();});return;
    }
    const fields=fieldsFor(), values=state.focus==='defense' ? state.live.defenses[state.live.defense] : state.live.attacks[state.live.attack];
    if (!fields.length) { area.append(make('p','param-note','本次不执行擦除。')); return; }
    const grid=make('div','field-grid');
    for(const [key,title,min,max,step] of fields) {
      const labelNode=make('label','',title), input=make('input'); input.type='number'; input.min=min; input.max=max; input.step=step;
      input.value=values[key]; input.disabled=state.running;
      input.addEventListener('input',() => { values[key]=input.value==='' ? NaN : Number(input.value); invalidateLive(); setFeedback(''); persistDraft();sendSnapshot(); });
      labelNode.append(input); grid.append(labelNode);
    }
    area.append(grid);
    if(state.live.attack==='SA' && state.focus==='attack') area.append(make('p','param-note','校准样本越多，等待越长；该方法会重新采样文本。'));
  }
  function resizePrompt() {
    const input=byId('prompt');input.style.overflowY='hidden';input.style.height='auto';
    const height=input.scrollHeight;input.style.height=Math.min(132,height)+'px';
    input.style.overflowY=height>132?'auto':'hidden';
  }
  function render() {
    const preset=state.mode==='preset';
    byId('replay-kind').hidden=!preset;
    byId('replay-record').setAttribute('aria-pressed',String(state.replayKind==='record'));
    byId('replay-principle').setAttribute('aria-pressed',String(state.replayKind==='principle'));
    byId('export-current').hidden=window.parent!==window;
    byId('export-current').disabled=state.running||isPrinciple()||state.loadingReplay||(preset&&!state.result);
    byId('mode-preset').setAttribute('aria-pressed',String(preset)); byId('mode-live').setAttribute('aria-pressed',String(!preset));
    byId('mode-preset').classList.toggle('active',preset); byId('mode-live').classList.toggle('active',!preset);
    byId('mode-preset').disabled=state.running; byId('mode-live').disabled=state.running;
    byId('env-card').hidden=preset; byId('prompt-form').hidden=false;
    byId('env-card').querySelectorAll('input,select,button').forEach(node => { node.disabled=state.running; });
    byId('prompt').value=selection().prompt; byId('prompt').disabled=state.running||state.loadingReplay;
    byId('prompt').placeholder=preset?'从 + 选择预设问题':'输入问题…';
    resizePrompt();
    byId('run').hidden=state.running||state.loadingReplay; byId('cancel').hidden=!(state.running||state.loadingReplay);
    byId('cancel').setAttribute('aria-label',preset?'停止回放':'停止运行');
    byId('prompt-presets').disabled=state.running;
    const modelReady=state.environmentReady && hasModel(EnvCard.state());
    byId('run').disabled=state.running || state.loadingReplay || !selection().prompt.trim() || (!isPrinciple()&&!compatible()) || (!preset&&(!modelReady||!state.capabilities));
    renderMethods(); renderParams(); renderExamples(); renderConversation();
    byId('results').hidden=!state.result;
    if(state.result) { renderScores(); renderVariant(); text(byId('source-tag'),isPrinciple() ? '原理示意 · 非模型实测' : preset?`实测回放 · ${state.result.model.split('/').pop()} · ${state.result.provenance.captured_at?.slice(0,10)}`:state.result.model); }
    persistDraft();sendSnapshot();
  }
  async function syncConfig(snapshot) {
    const data=await readResponse(await fetch('v1/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(snapshot)}));
    state.configError=''; if(state.capabilities) state.capabilities.model=data.model; return data;
  }
  let configQueue=Promise.resolve();
  function queueConfig(snapshot) { configQueue=configQueue.catch(() => {}).then(() => syncConfig(snapshot)); return configQueue; }
  async function initEnvironment() {
    const fallback=[{role:'default',title:'生成模型（水印嵌入与擦除共用）',accepts:['local_path','hf'],required:true,default:{source:'hf',repo:'HuggingFaceTB/SmolLM2-135M-Instruct'}}];
    try {
      const info=await readResponse(await fetch('api/env-card',{cache:'no-store'}));
      if(!localStorage.getItem('envcard.marksec.v1')) localStorage.setItem('envcard.marksec.v1',JSON.stringify({env:info.env,collapsed:false}));
    } catch { /* The shared component still renders with its fallback roles. */ }
    await EnvCard.init({toolkit:'marksec',mount:byId('env-card'),step:'02',cardTitle:'环境配置',rolesUrl:'api/env-card',roles:fallback,sources:['local_path','hf'],validateUrl:'api/real/validate',
      onChange: async snapshot => {
        invalidateLive();
        if(!hasModel(snapshot)) { state.configError='请先选择生成模型。'; render(); return; }
        try { await queueConfig(snapshot); render(); } catch(error) { state.configError=error.message; throw error; }
      }});
    state.environmentReady=true; render();
  }
  async function refreshStatus() {
    try { const data=await readResponse(await fetch('v1/model/status',{cache:'no-store'}));
      const model=String(data.model || '').split('/').filter(Boolean).pop();
      text(byId('live-mode-status'),data.active_runs ? '模型运行中' : model || '未配置模型');
    } catch { text(byId('live-mode-status'),'服务离线'); }
  }
  async function switchMode(mode) {
    if(state.running) return; closeMenus(); state.mode=mode; state.activeVariant=0; state.followReply=true;
    ++replaySerial;state.loadingReplay=false;state.replayPartial=null;
    state.result=mode==='preset' ? null : state.live.result; setFeedback(''); render();
    if(mode==='live') {
      try { state.capabilities=await readResponse(await fetch('v1/capabilities',{cache:'no-store'})); }
      catch(error) { setFeedback(error.message); }
      render(); refreshStatus();
    } else loadReplay();
  }
  async function run() {
    if(state.running||state.loadingReplay) return;
    if(state.mode==='preset') {
      const prompt=byId('prompt').value.trim();if(!prompt)return;
      const match=state.examples.find(item=>['en','zh'].some(lang=>item[lang].prompt.trim()===prompt));
      if(!match){setFeedback('该问题暂无预设回答。请从「+」选择预设问题，或切换实时模型提问。');return;}
      state.example=match.id;state.language=match.en.prompt.trim()===prompt?'en':'zh';state.preset.prompt=prompt;closeMenus();
      byId('prompt-popover').hidden=true;byId('prompt-presets').setAttribute('aria-expanded','false');
      await loadReplay(true);return;
    }
    if(!compatible())return;
    const prompt=byId('prompt').value.trim(); if(!prompt) return;
    state.live.prompt=prompt;
    let config;try{config=currentSnapshot();}catch(error){setFeedback(error.message);return;}
    const defense=state.live.defenses[state.live.defense], attack=state.live.attacks[state.live.attack] || {};
    if(Object.values({...defense,...attack}).some(value => !Number.isFinite(value))) { setFeedback('请检查方法参数。'); return; }
    closeMenus(); byId('prompt-popover').hidden=true; state.live.prompt=prompt; invalidateLive();
    state.live.partial={prompt,text:'',phase:'loading'};
    state.followReply=true; state.running=true; state.controller=new AbortController(); setFeedback(''); render();
    try {
      if(state.controller.signal.aborted) { state.live.partial.phase='stopped'; return; }
      const result=await readRunStream(await fetch('v1/experiments/stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({config}),signal:state.controller.signal}));
      state.live.result=state.result=result; state.live.partial=null; state.activeVariant=0;
    } catch(error) {
      state.live.partial.phase=error.name==='AbortError' ? 'stopped' : 'failed';
      state.controller.abort();
      if(error.name!=='AbortError') setFeedback(error.message || '运行失败');
    }
    finally { state.running=false; state.controller=null; render(); refreshStatus(); recordBrowser.refresh(); }
  }
  for(const mode of ['preset','live']) byId('mode-'+mode).addEventListener('click',() => switchMode(mode));
  for(const kind of ['defense','attack']) {
    document.body.append(byId(kind+'-choices'));
    byId(kind+'-trigger').addEventListener('click',() => toggleMenu(kind));
    byId(kind+'-trigger').addEventListener('keydown',event => { if(event.key==='ArrowDown') { event.preventDefault(); if(state.open!==kind) toggleMenu(kind); byId(kind+'-choices').querySelector('button:not(:disabled)')?.focus(); } });
    byId(kind+'-choices').addEventListener('keydown',event => {
      if(!['ArrowDown','ArrowUp','Home','End'].includes(event.key)) return;
      event.preventDefault(); const buttons=[...event.currentTarget.querySelectorAll('button:not(:disabled)')], current=buttons.indexOf(document.activeElement);
      const index=event.key==='Home' ? 0 : event.key==='End' ? buttons.length-1 : (current+(event.key==='ArrowDown' ? 1 : -1)+buttons.length)%buttons.length;
      buttons[index]?.focus();
    });
    byId(kind+'-params-tab').addEventListener('click',() => { state.focus=kind; renderParams(); });
  }
  document.addEventListener('pointerdown',event => {
    if(!event.target.closest('.method-trigger,.method-drawer')) closeMenus();
    if(!event.target.closest('#prompt-form')) { byId('prompt-popover').hidden=true; byId('prompt-presets').setAttribute('aria-expanded','false'); }
  });
  document.addEventListener('keydown',event => { if(event.key==='Escape') { closeMenus(true); byId('prompt-popover').hidden=true; byId('prompt-presets').setAttribute('aria-expanded','false'); } });
  window.addEventListener('resize',positionMenu); window.addEventListener('scroll',positionMenu,true);
  for(const language of ['en','zh']) byId('example-'+language).addEventListener('click',() => { state.language=language; renderExamples();persistDraft(); });
  byId('prompt-presets').addEventListener('click',() => { closeMenus(); const menu=byId('prompt-popover'); menu.hidden=!menu.hidden; byId('prompt-presets').setAttribute('aria-expanded',String(!menu.hidden)); });
  byId('prompt').addEventListener('input',event => {
    selection().prompt=event.target.value;
    if(state.mode==='live')invalidateLive();else {state.replayPartial=null;state.result=null;byId('results').hidden=true;byId('export-current').disabled=true;renderParams();renderConversation();}
    setFeedback('');
    byId('run').disabled=!selection().prompt.trim()||state.running||state.loadingReplay||(!isPrinciple()&&!compatible())||(state.mode==='live'&&(!state.environmentReady||!hasModel(EnvCard.state())||!state.capabilities));
    resizePrompt();persistDraft();sendSnapshot();
  });
  byId('prompt').addEventListener('keydown',event => { if(event.key==='Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); if(!byId('run').disabled) run(); } });
  byId('run').addEventListener('click',run); byId('cancel').addEventListener('click',() => {
    if(state.mode==='preset'){++replaySerial;state.loadingReplay=false;render();}
    else state.controller?.abort();
  });
  byId('coloring').addEventListener('change',renderVariant);
  byId('conversation').addEventListener('scroll',event => { const area=event.currentTarget; state.followReply=area.scrollHeight-area.scrollTop-area.clientHeight<32; });
  for(const kind of ['record','principle'])byId('replay-'+kind).addEventListener('click',()=>{closeMenus();state.replayKind=kind;state.focus='defense';loadReplay();});
  byId('export-current').addEventListener('click',async()=>{
    try{const config=currentSnapshot();const result=await readResponse(await fetch('v1/experiments/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({config})}));
      const url=URL.createObjectURL(new Blob([result.yaml],{type:'application/yaml'}));const link=make('a');link.href=url;link.download='marksec-'+result.config_hash.slice(0,12)+'.yaml';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    }catch(error){setFeedback(error.message);}
  });
  try{state.recordId=localStorage.getItem('marksec.last-record.v1');byId('last-record').hidden=!state.recordId;}catch{}
  byId('last-record').addEventListener('click',()=>{if(state.recordId)recordBrowser.open(state.recordId);});
  Promise.all([fetch('v1/examples').then(readResponse),fetch('v1/replays').then(readResponse)]).then(([examples,replays]) => {
    state.examples=examples; state.replays=replays;
    if(!state.live.prompt) state.live.prompt=exampleContent().prompt;
    state.preset.prompt=exampleContent().prompt;
    if(state.mode==='preset')loadReplay();else switchMode('live');
  }).catch(error => setFeedback(error.message));
  initEnvironment().catch(error => setFeedback('环境配置加载失败：'+error.message));
  recordBrowser.refresh();setInterval(refreshStatus,5000); render(); refreshStatus();
})();
