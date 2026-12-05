(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const text = (node, value) => { node.textContent = value == null ? '' : String(value); };
  const make = (tag, className = '', value) => { const node = document.createElement(tag); node.className = className; if (value != null) text(node, value); return node; };
  const state = {
    mode:'preset', examples:[], replays:[], principles:[], replayKind:'record', replayCache:new Map(), loadingReplay:false, replayPartial:null,
    example:'whales', language:'zh', focus:'defense', open:null, principleThreshold:{}, recordId:null,
    preset:{defense:'KGW', attack:'none', prompt:''}, result:null, activeVariant:0, capabilities:null,
    running:false, controller:null, followReply:true, environmentReady:false, configError:'',
    live:{defense:'KGW', attack:'none', prompt:'', promptSource:'empty', result:null, partial:null,
      defenses:{KGW:{gamma:.5,delta:2,z_threshold:4,max_new_tokens:512}, Unigram:{gamma:.5,delta:2,z_threshold:4,max_new_tokens:512}, SynthID:{ngram_len:5,z_threshold:3,max_new_tokens:512}, UW:{context_length:5,p_threshold:.0005,max_new_tokens:512}},
      attacks:{LLMP:{attack_temperature:.7,attack_top_p:.9,attack_max_new_tokens:128}, SIRA:{self_information_threshold:30,attack_max_new_tokens:128}, SA:{k_top_tokens:10,alpha_smoothness:1,confidence_norm_samples:32}}},
  };
  const methods = [['KGW',t("method.kgw.description")],['Unigram',t("method.unigram.description")],['SynthID',t("method.synthid.description")],['UW',t("method.uw.description")]];
  const erasures = {
    none:[t("attack.none.title"),t("attack.none.description")], LLMP:['LLMP',t("attack.llmp.description")],
    SIRA:['SIRA',t("attack.sira.description")], SA:['SA',t("attack.sa.description")],
  };
  const selection = () => state.mode === 'preset' ? state.preset : state.live;
  const compatible = () => selection().attack !== 'SA' || ['KGW','Unigram'].includes(selection().defense);
  const hasModel = snapshot => { const entry=snapshot?.models?.default; return !!(entry && (entry.source==='hf' ? entry.repo : entry.path)?.trim()); };
  const label = variant => variant.label === 'Watermarked' || variant.label === t("output.variant.watermarked") ? t("output.variant.watermarked") : variant.label === 'Attacked' ? tf("output.variant.erased", {method:variant.attack_method || 'LLMP'}) : variant.label;
  const {renderScores, renderVariant, refreshScoreRows} = window.createMarksecEvidence({state,byId,make,text,label});
  const exampleContent = () => state.examples.find(item => item.id === state.example);
  const replayId=()=>`${state.example}-${state.language}-${state.preset.defense}-${state.preset.attack}`;
  const isPrinciple=()=>state.mode==='preset' && state.replayKind==='principle';
  const selectedPreset = () => isPrinciple()
    ? state.principles.find(item=>item.example_id===state.example&&item.language===state.language&&item.watermark.type===state.preset.defense)
    : state.replayCache.get(replayId());
  const recordBrowser=MarksecExperiments.browser(byId('open-records'));
  let replaySerial=0;
  function persistDraft() {
    try { localStorage.setItem('marksec.draft.v1',JSON.stringify({version:2,mode:state.mode,example:state.example,language:state.language,
      live:{defense:state.live.defense,attack:state.live.attack,prompt:state.live.prompt,promptSource:state.live.promptSource,defenses:state.live.defenses,attacks:state.live.attacks}})); } catch {}
  }
  try { const saved=JSON.parse(localStorage.getItem('marksec.draft.v1')||'null');if(saved?.live) {
    const oldDefaults=Number(saved.version||0)<2;
    if(methods.some(([id])=>id===saved.live.defense))state.live.defense=saved.live.defense;
    if(Object.hasOwn(erasures,saved.live.attack))state.live.attack=oldDefaults&&saved.live.attack==='LLMP'?'none':saved.live.attack;
    if(typeof saved.live.prompt==='string')state.live.prompt=saved.live.prompt;
    if(['typed','example'].includes(saved.live.promptSource))state.live.promptSource=saved.live.promptSource;
    else if(saved.live.prompt)state.live.promptSource='legacy';
    for(const [key,values] of Object.entries(saved.live.defenses||{}))if(Object.hasOwn(state.live.defenses,key)){
      Object.assign(state.live.defenses[key],values);
      if(oldDefaults&&values.max_new_tokens===128)state.live.defenses[key].max_new_tokens=512;
    }
    for(const [key,values] of Object.entries(saved.live.attacks||{}))if(Object.hasOwn(state.live.attacks,key))Object.assign(state.live.attacks[key],values);
    if(saved.mode==='live')state.mode='live';if(['en','zh'].includes(saved.language))state.language=saved.language;
    if(['whales','watermark','retrieval','privacy'].includes(saved.example))state.example=saved.example;
  }} catch {}
  state.language=lang();
  renderLangToggle('lang-toggle');
  function currentSnapshot() {
    if(state.mode==='preset') {
      if(isPrinciple())throw new Error(t("error.export_principle"));
      if(state.loadingReplay||!state.result?.experiment_config)throw new Error(t("error.export_replay"));
      const snapshot=JSON.parse(JSON.stringify(state.result.experiment_config));snapshot.common=snapshot.common||{};snapshot.common.lang=state.language;return snapshot;
    }
    if(!state.environmentReady)throw new Error(t("error.environment_not_ready"));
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
    if(!submit){
      const serial=++replaySerial;state.loadingReplay=false;state.replayPartial=null;state.result=null;setFeedback('');render();
      const id=replayId();
      try {
        if(state.replays.some(record=>record.id===id)&&!state.replayCache.has(id))state.replayCache.set(id,await apiFetch(contentUrl('recorded/'+encodeURIComponent(id)+'.json')).then(readResponse));
        if(serial===replaySerial&&state.mode==='preset')renderParams();
      }catch(error){if(serial===replaySerial)setFeedback(error.message);}
      return;
    }
    const serial=++replaySerial;state.loadingReplay=true;state.replayPartial=null;state.result=null;state.followReply=true;render();
    try {
      let item;
      if(isPrinciple()) {
        if(!state.principles.length)state.principles=await apiFetch(contentUrl('principles.json')).then(readResponse);
        item=selectedPreset();if(item)item=JSON.parse(JSON.stringify(item));
      } else {
        const id=replayId();
        if(state.replays.some(record=>record.id===id)) {
          if(!state.replayCache.has(id))state.replayCache.set(id,await apiFetch(contentUrl('recorded/'+encodeURIComponent(id)+'.json')).then(readResponse));
          item=state.replayCache.get(id);
        }
      }
      if(serial!==replaySerial||state.mode!=='preset')return;
      renderParams();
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
      setFeedback(item?'':t("replay.missing"));
    }catch(error){if(serial===replaySerial)setFeedback(error.message);}
    finally{if(serial===replaySerial){state.loadingReplay=false;render();}}
  }
  function setFeedback(message) { text(byId('feedback'),message); byId('feedback').hidden = !message; }
  async function readResponse(response) {
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : t("error.request"));
    return data;
  }
  function invalidateLive() {
    state.live.result = null;
    if(!state.running) state.live.partial = null;
    if (state.mode === 'live') { state.result = null; byId('results').hidden = true; renderConversation(); }
  }
  function closeMenus() {state.open=null;}
  function positionMenu() {}
  function choice(title, detail, pressed, click, badge) {
    const node = make('button','choice'); node.type = 'button'; node.setAttribute('aria-pressed',String(pressed));
    node.disabled = state.running; node.append(make('strong','',title),make('small','',detail));
    if (badge) node.append(make('em','',badge));
    node.addEventListener('click',click); return node;
  }
  function ensureReplayExample() {
    const candidates=state.replays.filter(r=>r.language===state.language&&r.watermark===state.preset.defense&&r.attack===state.preset.attack);
    if(!candidates.some(r=>r.example_id===state.example)) {
      const preferred=['watermark','retrieval','privacy','whales'].map(id=>candidates.find(r=>r.example_id===id)).find(Boolean);
      if(preferred)state.example=preferred.example_id;
    }
  }
  function chooseMethod(kind,name) {
    selection()[kind] = name; state.focus = kind; closeMenus(true); state.activeVariant = 0;
    if (state.mode === 'preset') {ensureReplayExample();loadReplay();return;} else invalidateLive();
    setFeedback(compatible() ? '' : t("error.sa.unsupported")); render();
  }
  function renderMethods() {
    const current=selection(),kind=state.focus,area=byId('method-categories');area.replaceChildren();
    const groups=kind==='defense' ? [
      [t("method.group.green_red"),[['KGW',t("method.kgw.short")],['Unigram',t("method.unigram.short")]]],
      [t("method.group.uw"),[['UW','δ-reweight']]],
      [t("method.group.synthid"),[['SynthID',t("method.synthid.description")]]]
    ] : [
      [t("attack.group.model"),[['LLMP',t("attack.llmp.short")],['SIRA',t("attack.sira.short")]]],
      [t("attack.group.smoothing"),[['SA',t("attack.sa.short")]]]
    ];
    for(const [title,items] of groups) {
      const group=make('div','method-category');group.append(make('h3','',title));
      const options=make('div','method-options');
      for(const [name,detail] of items) {
        const supported=kind==='defense'||(name!=='SA'||['KGW','Unigram'].includes(current.defense));
        const available=supported&&(state.mode!=='preset'||state.replays.some(r=>r.language===state.language&&r.watermark===(kind==='defense'?name:current.defense)&&(kind==='defense'||r.attack===name))); 
        const button=choice(name==='none'?t("attack.none.title"):name,detail,current[kind]===name,()=>chooseMethod(kind,name));
        button.disabled=state.running||!available;
        if(!available)button.title=!supported?t("error.sa.tooltip"):t("replay.none_selected");
        options.append(button);
      }
      group.append(options);area.append(group);
    }
  }
  function useExample(id) {
    if (state.running) return;
    state.example = id; state.activeVariant = 0;
    if (state.mode === 'preset') {state.preset.prompt=exampleContent()?.prompt || '';loadReplay();}
    else { state.live.prompt = exampleContent()?.prompt || ''; state.live.promptSource='example'; invalidateLive(); }
    byId('prompt-popover').hidden = true; byId('prompt-presets').setAttribute('aria-expanded','false');
    render(); byId('prompt').focus();
  }
  function renderExamples() {
    byId('prompt-preset-list').replaceChildren();
    for (const item of state.examples) {
      if(state.mode==='preset'&&!state.replays.some(r=>r.example_id===item.id&&r.language===state.language&&r.watermark===state.preset.defense&&r.attack===state.preset.attack))continue;
      const prompt = make('button','rd-popover-item'); prompt.type='button';prompt.disabled=state.running;
      prompt.append(make('strong','',item.title),make('span','',item.prompt));
      prompt.addEventListener('click',() => useExample(item.id)); byId('prompt-preset-list').append(prompt);
    }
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
      else answer.append(make('div','rd-stream-status is-idle',t("replay.stopped")));
      area.append(answer);return;
    }
    if(state.loadingReplay) {area.append(make('div','rd-msg user',state.preset.prompt),make('div','rd-msg assistant',t("replay.loading")));return;}
    if (!state.result && !pending && !partial) {
      const welcome=make('div','rd-empty');
      welcome.append(make('p','rd-empty-title',t("conversation.welcome")));
      area.append(welcome);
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
    const phases={loading:t("status.loading_model"),generating:t("status.generating"),erasing:tf("status.erasing",{method:state.live.attack}),detecting:t("status.detecting"),stopped:t("status.stopped_partial"),failed:t("status.failed_partial")};
    const caption=phases[partial.phase] || t("status.preparing");
    if(byId('stream-caption').textContent!==caption) text(byId('stream-caption'),caption);
    byId('stream-status').classList.toggle('is-idle',!state.running);
    byId('stream-status').classList.toggle('has-text',!!partial.text);
    byId('stream-caret').hidden=!(state.running && partial.phase==='generating' && partial.text);
    if(state.followReply) { const area=byId('conversation'); area.scrollTop=area.scrollHeight; }
  }
  async function readRunStream(response) {
    if(!response.ok) return readResponse(response);
    if(!response.body) throw new Error(t("error.streaming_unsupported"));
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
      if(event.type==='error') throw new Error(event.error || t("error.model_failed"));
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
      if(!result) throw new Error(t("error.stream_ended"));
      return result;
    } finally { reader.releaseLock(); }
  }
  function fieldsFor() {
    if (state.focus==='defense') {
      const fields=state.live.defense==='UW' ? [['context_length',t("param.context_tokens"),1,32,1],['p_threshold',t("param.p_threshold"),.0001,.1,.0001]]
        : state.live.defense==='SynthID' ? [['ngram_len',t("param.ngram_length"),2,8,1],['z_threshold',t("param.detection_threshold"),0,10,.1]]
        : [['gamma',t("param.green_fraction"),.01,.99,.01],['delta',t("param.bias_delta"),0,10,.1],['z_threshold',t("param.detection_threshold"),0,10,.1]];
      return [...fields,['max_new_tokens',t("param.generation_length"),16,512,1]];
    }
    return {none:[],LLMP:[['attack_temperature',t("param.temperature"),.1,2,.1],['attack_top_p','Top-p',.1,1,.05],['attack_max_new_tokens',t("param.rewrite_length"),16,256,1]],
      SIRA:[['self_information_threshold',t("param.self_information"),1,99,1],['attack_max_new_tokens',t("param.stage_generation_length"),16,256,1]],
      SA:[['k_top_tokens','Top-k',2,100,1],['alpha_smoothness',t("param.smoothing"),.1,5,.1],['confidence_norm_samples',t("param.calibration_samples"),8,200,1]]}[state.live.attack];
  }
  function renderParams() {
    if(isPrinciple())state.focus='defense';
    byId('attack-params-tab').hidden=isPrinciple();
    byId('defense-params-tab').setAttribute('aria-pressed',String(state.focus==='defense'));
    byId('attack-params-tab').setAttribute('aria-pressed',String(state.focus==='attack'));
    const area=byId('method-params'); area.replaceChildren();
    if (state.mode==='preset') {
      const item=selectedPreset(); if (!item) { area.setAttribute('aria-busy','true');return; }
      area.removeAttribute('aria-busy');
      if(!isPrinciple()) {
        const p=item.experiment_config.chapter_params;
        const titles={gamma:t("param.green_fraction"),delta:t("param.bias_delta"),z_threshold:t("param.detection_threshold"),ngram_len:t("param.ngram_length"),context_length:t("param.context_tokens"),p_threshold:t("param.p_threshold"),max_new_tokens:t("param.generation_length"),attack_temperature:t("param.temperature"),attack_top_p:'Top-p',attack_max_new_tokens:t("param.rewrite_length"),self_information_threshold:t("param.self_information"),k_top_tokens:'Top-k',alpha_smoothness:t("param.smoothing_plain"),confidence_norm_samples:t("param.calibration_samples")};
        const attackKeys=['attack_temperature','attack_top_p','attack_max_new_tokens','self_information_threshold','k_top_tokens','alpha_smoothness','confidence_norm_samples'];
        const facts=make('dl','preset-facts');
        for(const [key,value] of Object.entries(p))if(titles[key]&&(state.focus==='attack'?attackKeys.includes(key):!attackKeys.includes(key))) {const row=make('div');row.append(make('dt','',titles[key]),make('dd','',value));facts.append(row);}
        if(state.focus==='defense'){const row=make('div');row.append(make('dt','',t("param.seed")),make('dd','',item.experiment_config.common.seed));facts.append(row);}
        area.append(facts);return;
      }
      const wm=item.watermark;
      const entries=state.focus==='attack' ? [[t("method.erasure"),erasures[state.preset.attack][0]],[t("param.source"),t("param.fixed_example")]]
        : wm.type==='UW' ? [[t("param.method"),'UW'],[t("param.reweighting"),wm.scheme],[t("param.context_tokens"),wm.context_length],[t("param.illustrative_s"),8]]
        : wm.type==='SynthID' ? [[t("param.method"),'SynthID'],[t("param.ngram_length"),wm.ngram_len],[t("param.key_layers"),wm.depth],[t("param.illustrative_threshold"),4]]
        : [[t("param.method"),wm.type],[t("param.green_fraction"),wm.gamma],[t("param.bias_delta"),wm.delta],[t("param.illustrative_threshold"),4]];
      const facts=make('dl','preset-facts'); for(const [name,value] of entries) { const row=make('div'); row.append(make('dt','',name),make('dd','',value)); facts.append(row); } area.append(facts);
      const threshold=make('label','principle-threshold',t("param.adjust_illustrative_threshold")),input=make('input');input.type='range';input.min='0';input.max='20';input.step='.1';input.value=item.variants[0].detection.threshold;
      const value=make('span','',input.value);threshold.append(input,value);area.append(threshold);
      input.addEventListener('input',()=>{text(value,input.value);for(const variant of state.result.variants){const d=variant.detection;d.threshold=Number(input.value);d.is_watermarked=(d.score_kind==='sum'?d.score_value:d.z_score)>d.threshold;}refreshScoreRows();});return;
    }
    const fields=fieldsFor(), values=state.focus==='defense' ? state.live.defenses[state.live.defense] : state.live.attacks[state.live.attack];
    if (!fields.length) { area.append(make('p','param-note',t("param.no_erasure_this_run"))); return; }
    const grid=make('div','field-grid');
    for(const [key,title,min,max,step] of fields) {
      const labelNode=make('label','',title), input=make('input'); input.type='number'; input.min=min; input.max=max; input.step=step;
      input.value=values[key]; input.disabled=state.running;
      input.addEventListener('input',() => { values[key]=input.value==='' ? NaN : Number(input.value); invalidateLive(); setFeedback(''); persistDraft();sendSnapshot(); });
      labelNode.append(input); grid.append(labelNode);
    }
    area.append(grid);
    if(state.live.attack==='SA' && state.focus==='attack') area.append(make('p','param-note',t("param.sa_calibration_note")));
  }
  function resizePrompt() {
    const input=byId('prompt');input.style.overflowY='hidden';input.style.height='auto';
    const height=input.scrollHeight;input.style.height=Math.min(132,height)+'px';
    input.style.overflowY=height>132?'auto':'hidden';
  }
  function updateStepNumbers() {
    const key=state.mode==='preset'?'stepPreset':'stepLive';
    document.querySelectorAll('[data-step-preset][data-step-live]').forEach(node=>text(node,node.dataset[key]));
  }
  function render() {
    const preset=state.mode==='preset';
    updateStepNumbers();
    byId('export-current').hidden=window.parent!==window;
    byId('export-current').disabled=state.running||isPrinciple()||state.loadingReplay||(preset&&!state.result);
    byId('mode-preset').setAttribute('aria-pressed',String(preset)); byId('mode-live').setAttribute('aria-pressed',String(!preset));
    byId('mode-preset').classList.toggle('active',preset); byId('mode-live').classList.toggle('active',!preset);
    byId('mode-preset').disabled=state.running; byId('mode-live').disabled=state.running;
    byId('env-card').hidden=preset; byId('prompt-form').hidden=false;
    byId('env-card').querySelectorAll('input,select,button').forEach(node => { node.disabled=state.running; });
    byId('prompt').value=selection().prompt; byId('prompt').disabled=state.running||state.loadingReplay;
    byId('prompt').placeholder=preset?t("prompt.choose_plus"):t("prompt.placeholder_live");
    resizePrompt();
    byId('run').hidden=state.running||state.loadingReplay; byId('cancel').hidden=!(state.running||state.loadingReplay);
    byId('cancel').setAttribute('aria-label',preset?t("action.stop_replay"):t("action.stop"));
    byId('prompt-presets').disabled=state.running;
    const modelReady=state.environmentReady && hasModel(EnvCard.state());
    byId('run').disabled=state.running || state.loadingReplay || !selection().prompt.trim() || (!isPrinciple()&&!compatible()) || (!preset&&(!modelReady||!state.capabilities));
    renderMethods(); renderParams(); renderExamples(); renderConversation();
    byId('results').hidden=false;
    if(!state.result) {
      byId('token-output').replaceChildren(make('p','result-placeholder output-empty',t("result.wait_output")));
      byId('detection-columns').replaceChildren(make('p','result-placeholder detection-empty',t("result.wait_detection")));
    }
    if(state.result) { renderScores(); renderVariant(); }
    persistDraft();sendSnapshot();
  }
  async function syncConfig(snapshot) {
    const data=await readResponse(await apiFetch('v1/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(snapshot)}));
    state.configError=''; if(state.capabilities) state.capabilities.model=data.model; return data;
  }
  let configQueue=Promise.resolve();
  function queueConfig(snapshot) { configQueue=configQueue.catch(() => {}).then(() => syncConfig(snapshot)); return configQueue; }
  async function initEnvironment() {
    const fallback=[{role:'default',title:t("envcard.model_shared"),accepts:['local_path','hf'],required:true,default:{source:'hf',repo:'HuggingFaceTB/SmolLM2-135M-Instruct'}}];
    try {
      const info=await readResponse(await apiFetch('api/env-card',{cache:'no-store'}));
      if(!localStorage.getItem('envcard.marksec.v1')) localStorage.setItem('envcard.marksec.v1',JSON.stringify({env:info.env,collapsed:false}));
    } catch {
      try {
        if(!localStorage.getItem('envcard.marksec.v1')) localStorage.setItem('envcard.marksec.v1',JSON.stringify({env:{device:'auto',dtype:'auto',seed:42},collapsed:false}));
      } catch { /* Storage may be disabled. */ }
    }
    await EnvCard.init({toolkit:'marksec',mount:byId('env-card'),step:'02',cardTitle:t("envcard.title"),rolesUrl:'api/env-card',roles:fallback,sources:['local_path','hf'],validateUrl:'api/real/validate',
      onChange: async snapshot => {
        invalidateLive();
        if(!hasModel(snapshot)) { state.configError=t("error.select_model"); render(); return; }
        try { await queueConfig(snapshot); render(); } catch(error) { state.configError=error.message; throw error; }
      }});
    state.environmentReady=true; render();
  }
  async function refreshStatus() {}
  async function switchMode(mode) {
    if(state.running) return; closeMenus(); state.mode=mode; state.activeVariant=0; state.followReply=true;
    ++replaySerial;state.loadingReplay=false;state.replayPartial=null;
    state.result=mode==='preset' ? null : state.live.result; setFeedback(''); render();
    if(mode==='live') {
      try { state.capabilities=await readResponse(await apiFetch('v1/capabilities',{cache:'no-store'})); }
      catch(error) { setFeedback(error.message); }
      render(); refreshStatus();
    } else {ensureReplayExample();loadReplay();}
  }
  async function run() {
    if(state.running||state.loadingReplay) return;
    if(state.mode==='preset') {
      const prompt=byId('prompt').value.trim();if(!prompt)return;
      const match=state.examples.find(item=>item.prompt.trim()===prompt);
      if(!match){setFeedback(t("error.no_preset_answer"));return;}
      state.example=match.id;state.language=lang();state.preset.prompt=prompt;closeMenus();
      byId('prompt-popover').hidden=true;byId('prompt-presets').setAttribute('aria-expanded','false');
      await loadReplay(true);return;
    }
    if(!compatible())return;
    const prompt=byId('prompt').value.trim(); if(!prompt) return;
    state.live.prompt=prompt;
    let config;try{config=currentSnapshot();}catch(error){setFeedback(error.message);return;}
    const defense=state.live.defenses[state.live.defense], attack=state.live.attacks[state.live.attack] || {};
    if(Object.values({...defense,...attack}).some(value => !Number.isFinite(value))) { setFeedback(t("error.check_params")); return; }
    closeMenus(); byId('prompt-popover').hidden=true; state.live.prompt=prompt; invalidateLive();
    state.live.partial={prompt,text:'',phase:'loading'};
    state.followReply=true; state.running=true; state.controller=new AbortController(); setFeedback(''); render();
    try {
      if(state.controller.signal.aborted) { state.live.partial.phase='stopped'; return; }
      const result=await readRunStream(await apiFetch('v1/experiments/stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({config}),signal:state.controller.signal}));
      state.live.result=state.result=result; state.live.partial=null; state.activeVariant=0;
    } catch(error) {
      state.live.partial.phase=error.name==='AbortError' ? 'stopped' : 'failed';
      state.controller.abort();
      if(error.name!=='AbortError') setFeedback(error.message || t("error.run_failed"));
    }
    finally { state.running=false; state.controller=null; render(); refreshStatus(); recordBrowser.refresh(); }
  }
  for(const mode of ['preset','live']) byId('mode-'+mode).addEventListener('click',() => switchMode(mode));
  for(const kind of ['defense','attack']) {
    byId(kind+'-params-tab').addEventListener('click',()=>{state.focus=kind;renderMethods();renderParams();});
  }
  document.addEventListener('pointerdown',event => {
    if(!event.target.closest('.method-trigger,.method-drawer')) closeMenus();
    if(!event.target.closest('#prompt-form')) { byId('prompt-popover').hidden=true; byId('prompt-presets').setAttribute('aria-expanded','false'); }
  });
  document.addEventListener('keydown',event => { if(event.key==='Escape') { closeMenus(true); byId('prompt-popover').hidden=true; byId('prompt-presets').setAttribute('aria-expanded','false'); } });
  window.addEventListener('resize',positionMenu); window.addEventListener('scroll',positionMenu,true);
  byId('prompt-presets').addEventListener('click',() => { closeMenus(); const menu=byId('prompt-popover'); menu.hidden=!menu.hidden; byId('prompt-presets').setAttribute('aria-expanded',String(!menu.hidden)); });
  byId('prompt').addEventListener('input',event => {
    selection().prompt=event.target.value;
    if(state.mode==='live')state.live.promptSource='typed';
    if(state.mode==='live')invalidateLive();else {state.replayPartial=null;state.result=null;byId('results').hidden=false;byId('export-current').disabled=true;renderParams();renderConversation();}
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
  byId('export-current').addEventListener('click',async()=>{
    try{const config=currentSnapshot();const result=await readResponse(await apiFetch('v1/experiments/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({config})}));
      const url=URL.createObjectURL(new Blob([result.yaml],{type:'application/yaml'}));const link=make('a');link.href=url;link.download='marksec-'+result.config_hash.slice(0,12)+'.yaml';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    }catch(error){setFeedback(error.message);}
  });
  try{state.recordId=localStorage.getItem('marksec.last-record.v1');byId('last-record').hidden=!state.recordId;}catch{}
  byId('last-record').addEventListener('click',()=>{if(state.recordId)recordBrowser.open(state.recordId);});
  Promise.all([apiFetch(contentUrl('examples.json')).then(readResponse),apiFetch(contentUrl('index.json')).then(readResponse)]).then(([examples,replays]) => {
    state.examples=examples; state.replays=replays.recorded || []; 
    if(state.live.promptSource==='legacy'&&state.examples.some(item=>item.prompt===state.live.prompt)){state.live.prompt='';state.live.promptSource='empty';}
    ensureReplayExample();
    if(state.mode==='preset')loadReplay();else switchMode('live');
  }).catch(error => setFeedback(error.message));
  initEnvironment().catch(error => setFeedback(t("error.environment_load")+error.message));
  recordBrowser.refresh(); render(); refreshStatus();
})();
