(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const IDLE_KEY = 'envcard.marksec.idle.v1';
  if (/[?&]reset=1(?:&|$)/.test(location.search)) { try { localStorage.removeItem(IDLE_KEY); } catch {} }
  function idleMinutes() {
    try { const raw=localStorage.getItem(IDLE_KEY);const value=raw===null?0:Number(raw);return Number.isFinite(value)&&value>=0&&value<=525600?value:0; } catch { return 0; }
  }
  const text = (node, value) => { node.textContent = value == null ? '' : String(value); };
  const make = (tag, className = '', value) => { const node = document.createElement(tag); node.className = className; if (value != null) text(node, value); return node; };
  const state = {
    mode:'preset', examples:[], replays:[], principles:[], replayKind:'record', replayCache:new Map(), loadingReplay:false, replayPartial:null,
    example:'whales', language:'zh', focus:'defense', open:null, principleThreshold:{}, pendingRecordId:null,
    conversations:[], selectedConversationId:null,
    preset:{defense:'KGW', attack:'LLMP', prompt:''}, result:null, activeVariant:0, activeResultTab:'watermarked', capabilities:null,
    running:false, operation:null, controller:null, followReply:true, environmentReady:false, configError:'',
    live:{defense:'KGW', attack:'LLMP', prompt:'', promptSource:'empty', result:null, partial:null,
      defenses:{KGW:{gamma:.5,delta:2,z_threshold:4,max_new_tokens:512}, Unigram:{gamma:.5,delta:2,z_threshold:4,max_new_tokens:512}, SynthID:{ngram_len:5,z_threshold:3,max_new_tokens:512}, UW:{context_length:5,p_threshold:.0005,max_new_tokens:512}},
      attacks:{LLMP:{attack_temperature:.7,attack_top_p:.9,attack_max_new_tokens:512}, SIRA:{self_information_threshold:30,attack_max_new_tokens:128}, SA:{k_top_tokens:10,alpha_smoothness:1,confidence_norm_samples:32}}},
  };
  let modelStatus=null,statusRequest=false,unloadTicker=null,unloadAnchor=null,unloadPending=false,unloadExpired=false,idleToastTimer=null;
  const methods = [['KGW',t("method.kgw.description")],['Unigram',t("method.unigram.description")],['SynthID',t("method.synthid.description")],['UW',t("method.uw.description")]];
  const erasures = {
    LLMP:['LLMP',t("attack.llmp.description")],
    SIRA:['SIRA',t("attack.sira.description")], SA:['SA',t("attack.sa.description")],
  };
  const selection = () => state.mode === 'preset' ? state.preset : state.live;
  const visibleConversations = () => state.conversations.filter(item=>item.mode===state.mode);
  function selectedConversation() {
    const items=visibleConversations();
    return items.find(item=>item.id===state.selectedConversationId) || items.at(-1) || null;
  }
  const currentWatermark = () => selectedConversation()?.result?.watermark?.type || selection().defense;
  const compatible = () => selection().attack !== 'SA' || ['KGW','Unigram'].includes(currentWatermark());
  function ensureScrubbingSelection() {
    const current=selection();
    if(!Object.hasOwn(erasures,current.attack))current.attack='LLMP';
    if(current.attack==='SA'&&!['KGW','Unigram'].includes(currentWatermark()))current.attack='LLMP';
  }
  const hasModel = snapshot => { const entry=snapshot?.models?.default; return !!(entry && (entry.source==='hf' ? entry.repo : entry.path)?.trim()); };
  const label = variant => variant.label === 'Watermarked' || variant.label === t("output.variant.watermarked") ? t("output.variant.watermarked") : variant.label === 'Attacked' ? tf("output.variant.erased", {method:variant.attack_method || 'LLMP'}) : variant.label;
  const {renderScores, renderVariant, refreshScoreRows} = window.createMarksecEvidence({state,byId,make,text,label});
  const exampleContent = () => state.examples.find(item => item.id === state.example);
  const replayId=()=>`${state.example}-${state.language}-${state.preset.defense}-none`;
  const isPrinciple=()=>state.mode==='preset' && state.replayKind==='principle';
  const selectedPreset = () => isPrinciple()
    ? state.principles.find(item=>item.example_id===state.example&&item.language===state.language&&item.watermark.type===state.preset.defense)
    : state.replayCache.get(replayId());
  let replaySerial=0;
  function persistDraft() {
    try { localStorage.setItem('marksec.draft.v1',JSON.stringify({version:4,mode:state.mode,example:state.example,language:state.language,
      live:{defense:state.live.defense,attack:state.live.attack,defenses:state.live.defenses,attacks:state.live.attacks}})); } catch {}
  }
  try { const saved=JSON.parse(localStorage.getItem('marksec.draft.v1')||'null');if(saved?.live) {
    const oldDefaults=Number(saved.version||0)<2;
    const oldAttackDefaults=Number(saved.version||0)<4;
    if(methods.some(([id])=>id===saved.live.defense))state.live.defense=saved.live.defense;
    if(Object.hasOwn(erasures,saved.live.attack))state.live.attack=saved.live.attack;
    for(const [key,values] of Object.entries(saved.live.defenses||{}))if(Object.hasOwn(state.live.defenses,key)){
      Object.assign(state.live.defenses[key],values);
      if(oldDefaults&&values.max_new_tokens===128)state.live.defenses[key].max_new_tokens=512;
    }
    for(const [key,values] of Object.entries(saved.live.attacks||{}))if(Object.hasOwn(state.live.attacks,key)){
      Object.assign(state.live.attacks[key],values);
      if(oldAttackDefaults&&key==='LLMP'&&values.attack_max_new_tokens===128)state.live.attacks[key].attack_max_new_tokens=512;
    }
    if(saved.mode==='live')state.mode='live';if(['en','zh'].includes(saved.language))state.language=saved.language;
    if(['whales','watermark','retrieval','privacy'].includes(saved.example))state.example=saved.example;
  }} catch {}
  state.language=lang();
  renderLangToggle('lang-toggle');
  function currentSnapshot() {
    if(state.mode==='preset') {
      if(isPrinciple())throw new Error(t("error.export_principle"));
      const config=selectedConversation()?.result?.experiment_config || selectedPreset()?.experiment_config;
      if(state.loadingReplay||!config)throw new Error(t("error.export_replay"));
      const snapshot=JSON.parse(JSON.stringify(config));snapshot.common=snapshot.common||{};snapshot.common.lang=state.language;return snapshot;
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
  async function getReplay(id) {
    if(!state.replays.some(record=>record.id===id))return null;
    if(!state.replayCache.has(id)) {
      const item=await apiFetch(contentUrl('recorded/'+encodeURIComponent(id)+'.json')).then(readResponse);
      state.replayCache.set(id,item);
    }
    return state.replayCache.get(id);
  }
  const newConversationId=()=>`dialogue-${Date.now()}-${Math.random().toString(36).slice(2,9)}`;
  const displayReplayPrompt=item=>state.examples.find(example=>example.id===item?.example_id)?.summary||item?.prompt||'';
  function saveReplayConversation(item) {
    const base=item?.variants?.[0];
    if(!base?.text?.trim())throw new Error(t("replay.missing"));
    state.conversations.push({id:newConversationId(),mode:'preset',prompt:displayReplayPrompt(item),
      result:{...item,variants:[base]},attacks:{},activeTab:'watermarked',
      exampleId:item.example_id||state.example,language:item.language||state.language,
      replayId:item.id,recordId:null});
    state.selectedConversationId=null;
  }
  async function loadReplay(submit=false) {
    if(!submit){
      const serial=++replaySerial;state.loadingReplay=false;state.replayPartial=null;setFeedback('');
      try {
        await getReplay(replayId());
        if(serial===replaySerial&&state.mode==='preset')render();
      }catch(error){if(serial===replaySerial)setFeedback(error.message);}
      return;
    }
    const serial=++replaySerial;state.loadingReplay=true;state.replayPartial=null;state.followReply=true;render();
    try {
      let item;
      if(isPrinciple()) {
        if(!state.principles.length)state.principles=await apiFetch(contentUrl('principles.json')).then(readResponse);
        item=selectedPreset();if(item)item=JSON.parse(JSON.stringify(item));
      } else item=await getReplay(replayId());
      if(serial!==replaySerial||state.mode!=='preset')return;
      if(!item){setFeedback(t("replay.missing"));return;}
      const base=item.variants?.[0];
      if(!base?.text?.trim())throw new Error(t("replay.missing"));
      state.replayPartial={prompt:displayReplayPrompt(item),text:'',watermark:item.watermark?.type||state.preset.defense};
      render();
      for(const character of Array.from(base.text)) {
        if(serial!==replaySerial||state.mode!=='preset')return;
        state.replayPartial.text+=character;
        const target=byId('replay-answer-text');if(target)text(target,state.replayPartial.text);
        if(state.followReply){const area=byId('conversation');area.scrollTop=area.scrollHeight;}
        await new Promise(resolve=>setTimeout(resolve,12));
      }
      if(serial!==replaySerial||state.mode!=='preset')return;
      if(!isPrinciple())saveReplayConversation(item);
      else state.result=item;
      state.replayPartial=null;setFeedback('');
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
    if(!state.running)state.live.partial=null;
    if(state.mode==='live')renderConversation();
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
    const candidates=state.replays.filter(r=>r.language===state.language&&r.watermark===state.preset.defense&&r.attack==='none');
    if(!candidates.some(r=>r.example_id===state.example)) {
      const preferred=['watermark','retrieval','privacy','whales'].map(id=>candidates.find(r=>r.example_id===id)).find(Boolean);
      if(preferred){state.example=preferred.example_id;state.preset.prompt=state.examples.find(item=>item.id===state.example)?.summary||state.examples.find(item=>item.id===state.example)?.prompt||'';}
    }
  }
  function chooseMethod(kind,name) {
    selection()[kind] = name; state.focus = kind; closeMenus(true); state.activeVariant = 0;
    if (state.mode === 'preset'&&kind==='defense') {ensureReplayExample();loadReplay();return;}
    setFeedback(compatible() ? '' : t("error.sa.unsupported")); render();
  }
  function renderMethods() {
    if(state.focus==='attack')ensureScrubbingSelection();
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
        const target=selectedConversation();
        const targetExample=kind==='attack'?(target?.exampleId||state.example):state.example;
        const targetLanguage=kind==='attack'?(target?.language||state.language):state.language;
        const watermark=kind==='defense'?name:(target?.result?.watermark?.type||current.defense);
        const supported=kind==='defense'||(name!=='SA'||['KGW','Unigram'].includes(watermark));
        const hasReplay=kind==='defense'
          ? state.replays.some(r=>r.language===state.language&&r.watermark===name&&r.attack==='none')
          : state.replays.some(r=>r.language===targetLanguage&&r.watermark===watermark&&r.attack===name&&(!target||r.example_id===targetExample));
        const available=supported&&(state.mode!=='preset'||hasReplay);
        const button=choice(name,detail,current[kind]===name,()=>chooseMethod(kind,name));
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
    if (state.mode === 'preset') {state.preset.prompt=exampleContent()?.summary||exampleContent()?.prompt||'';loadReplay();}
    else { state.live.prompt = exampleContent()?.summary||exampleContent()?.prompt||''; state.live.promptSource='example'; invalidateLive(); }
    byId('prompt-popover').hidden = true; byId('prompt-presets').setAttribute('aria-expanded','false');
    render(); byId('prompt').focus();
  }
  function renderExamples() {
    byId('prompt-preset-list').replaceChildren();
    for (const item of state.examples) {
      if(state.mode==='preset'&&!state.replays.some(r=>r.example_id===item.id&&r.language===state.language&&r.watermark===state.preset.defense&&r.attack==='none'))continue;
      const prompt = make('button','rd-popover-item'); prompt.type='button';prompt.disabled=state.running;
      prompt.append(make('strong','',item.title),make('span','',item.summary||item.prompt));
      prompt.addEventListener('click',() => useExample(item.id)); byId('prompt-preset-list').append(prompt);
    }
  }
  function chooseConversation(id) {
    if(state.running)return;
    state.selectedConversationId=state.selectedConversationId===id?null:id;
    setFeedback('');render();
  }
  function renderConversation() {
    const area=byId('conversation'); area.replaceChildren();
    const partial=state.mode==='live'?state.live.partial:null;
    const records=visibleConversations(),latest=records.at(-1),selected=selectedConversation();
    area.setAttribute('aria-busy',String(state.running||state.loadingReplay));
    if(!records.length&&!partial&&!state.replayPartial) {
      const welcome=make('div','rd-empty');
      welcome.append(make('p','rd-empty-title',t("conversation.welcome")));
      area.append(welcome);
      return;
    }
    for(const item of records) {
      area.append(make('div','rd-msg user',item.prompt));
      const manual=state.selectedConversationId===item.id;
      const row=make('button','rd-msg-row rd-targetable');row.type='button';
      row.classList.toggle('rd-picked',manual);
      row.classList.toggle('rd-latest',!state.selectedConversationId&&latest?.id===item.id);
      row.setAttribute('aria-pressed',String(selected?.id===item.id));
      row.setAttribute('aria-label',tf("conversation.pick_response",{method:item.result?.watermark?.type||''}));
      const pick=make('span','rd-pick');pick.setAttribute('aria-hidden','true');row.append(pick);
      const answer=make('span','rd-msg assistant');
      answer.append(make('span','rd-message-method',tf("conversation.watermark_method",{method:item.result?.watermark?.type||''})));
      answer.append(make('span','rd-answer-text',item.result?.variants?.[0]?.text||''));
      row.append(answer);row.addEventListener('click',()=>chooseConversation(item.id));area.append(row);
    }
    const pending=state.replayPartial||partial;
    if(pending) {
      area.append(make('div','rd-msg user',pending.prompt));
      const answer=make('div','rd-msg assistant');answer.setAttribute('aria-live','off');
      if(pending.watermark)answer.append(make('span','rd-message-method',tf("conversation.watermark_method",{method:pending.watermark})));
      const content=make('span','rd-answer-text',pending.text||'');
      content.id=state.replayPartial?'replay-answer-text':'stream-answer-text';answer.append(content);
      if(state.replayPartial&&state.loadingReplay) {
        const caret=make('span','rd-stream-caret','▍');caret.setAttribute('aria-hidden','true');answer.append(caret);
      } else if(partial) {
        const caret=make('span','rd-stream-caret','▍');caret.id='stream-caret';caret.setAttribute('aria-hidden','true');answer.append(caret);
        const status=make('div','rd-stream-status');status.id='stream-status';status.setAttribute('role','status');status.setAttribute('aria-live','polite');
        const dots=make('span','rd-stream-dots');dots.setAttribute('aria-hidden','true');for(let i=0;i<3;i++)dots.append(make('i'));
        const caption=make('span');caption.id='stream-caption';status.append(dots,caption);answer.append(status);
      }
      area.append(answer);
    }
    if(partial)updateStream();
    if (state.followReply) area.scrollTop=area.scrollHeight;
  }
  function updateStream() {
    const partial=state.live.partial;
    if(!partial || !byId('stream-answer-text')) return;
    text(byId('stream-answer-text'),partial.text);
    const phases={loading:t("status.loading_model"),locating_model:t("status.locating_model"),model_ready:t("status.model_ready"),generating:t("status.generating"),erasing:tf("status.erasing",{method:state.live.attack}),detecting:t("status.detecting"),stopped:t("status.stopped_partial"),failed:t("status.failed_partial")};
    let caption=phases[partial.phase] || t("status.preparing");
    if(partial.phase==='downloading_model') {
      const received=Number(partial.downloadReceived)||0,total=Number(partial.downloadTotal)||0;
      const stalled=received===0&&partial.downloadStartedAt&&performance.now()-partial.downloadStartedAt>=20000;
      if(stalled) caption=t("status.download_stalled");
      else {
        const totalText=total>0?` / ${formatBytes(total)}`:'';
        const percentText=total>0?` · ${Math.min(100,Math.round(received*100/total))}%`:'';
        caption=tf("status.downloading_model",{received:formatBytes(received),total:totalText,percent:percentText});
      }
    }
    if(byId('stream-caption').textContent!==caption) text(byId('stream-caption'),caption);
    byId('stream-status').classList.toggle('is-idle',!state.running);
    byId('stream-status').classList.toggle('has-text',!!partial.text);
    byId('stream-caret').hidden=!(state.running && partial.phase==='generating' && partial.text);
    if(state.followReply) { const area=byId('conversation'); area.scrollTop=area.scrollHeight; }
  }
  function formatBytes(value) {
    const units=['B','KB','MB','GB','TB'];let size=Math.max(0,Number(value)||0),index=0;
    while(size>=1024&&index<units.length-1){size/=1024;index++;}
    return `${size.toFixed(index===0?0:1)} ${units[index]}`;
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
        state.pendingRecordId=event.record_id;
        return;
      }
      if(event.type==='error') throw new Error(event.error || t("error.model_failed"));
      if(event.type==='result') { result=event.result; return; }
      const partial=state.live.partial;
      if(event.type==='delta') { partial.text+=event.text; partial.phase='generating'; }
      if(event.type==='answer') partial.text=event.text;
      if(event.type==='status') {
        if(event.phase==='downloading_model'&&partial.phase!=='downloading_model')partial.downloadStartedAt=performance.now();
        if(event.phase==='downloading_model') {
          partial.downloadReceived=event.received;
          partial.downloadTotal=event.total;
        }
        partial.phase=event.phase;
      }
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
    return {LLMP:[['attack_temperature',t("param.temperature"),.1,2,.1],['attack_top_p','Top-p',.1,1,.05],['attack_max_new_tokens',t("param.rewrite_length"),16,512,1]],
      SIRA:[['self_information_threshold',t("param.self_information"),1,99,1],['attack_max_new_tokens',t("param.stage_generation_length"),16,256,1]],
      SA:[['k_top_tokens','Top-k',2,100,1],['alpha_smoothness',t("param.smoothing"),.1,5,.1],['confidence_norm_samples',t("param.calibration_samples"),8,200,1]]}[state.live.attack];
  }
  function attackParametersValid() {
    const values=state.live.attacks[state.live.attack]||{};
    return fieldsFor().every(([key,,min,max,step])=>{
      const value=values[key];
      return Number.isFinite(value)&&value>=min&&value<=max&&(step%1!==0||Number.isInteger(value));
    });
  }
  function updateScrubbingAction() {
    const wrapper=byId('scrubbing-actions'),button=byId('run-attack');
    const active=state.focus==='attack'&&!isPrinciple();
    wrapper.hidden=!active;
    const target=selectedConversation(),method=selection().attack;
    const hintWrapper=byId('scrubbing-tab-wrap');
    const needsGeneration=!target&&!isPrinciple();
    hintWrapper.classList.toggle('needs-generation',needsGeneration);
    hintWrapper.tabIndex=needsGeneration?0:-1;
    const replayAvailable=state.mode!=='preset'||!!target&&state.replays.some(item=>item.example_id===target.exampleId&&item.language===target.language&&item.watermark===target.result?.watermark?.type&&item.attack===method);
    const targetReady=state.mode==='preset'?!!target&&replayAvailable:!!target?.recordId;
    const paramsReady=state.mode==='preset'||attackParametersValid();
    button.disabled=!active||state.running||state.loadingReplay||!targetReady||!paramsReady||!compatible();
    text(button,state.operation==='attack'?t("action.attacking"):t("action.attack_selected"));
  }
  function renderParams() {
    if(isPrinciple())state.focus='defense';
    byId('attack-params-tab').hidden=isPrinciple();
    byId('scrubbing-tab-wrap').hidden=isPrinciple();
    byId('defense-params-tab').setAttribute('aria-pressed',String(state.focus==='defense'));
    byId('attack-params-tab').setAttribute('aria-pressed',String(state.focus==='attack'));
    const area=byId('method-params'); area.replaceChildren();
    if (state.mode==='preset') {
      const item=selectedPreset(); if (!item) { area.setAttribute('aria-busy','true');return; }
      area.removeAttribute('aria-busy');
      if(!isPrinciple()) {
        if(state.focus==='attack') {
          const entries=[[t("param.erasure_method"),erasures[state.preset.attack]?.[0]||state.preset.attack],[t("param.source"),t("param.fixed_example")]];
          const facts=make('dl','preset-facts');for(const [name,value] of entries){const row=make('div');row.append(make('dt','',name),make('dd','',value));facts.append(row);}area.append(facts);return;
        }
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
    const grid=make('div','field-grid');
    for(const [key,title,min,max,step] of fields) {
      const labelNode=make('label','',title), input=make('input'); input.type='number'; input.min=min; input.max=max; input.step=step;
      input.value=values[key]; input.disabled=state.running;
      input.addEventListener('input',() => { values[key]=input.value==='' ? NaN : Number(input.value); invalidateLive(); setFeedback(''); persistDraft();sendSnapshot();updateScrubbingAction(); });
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
  let dialogueHeightMax=0,dialogueMeasureWidth=0;
  function syncDialogueHeight() {
    const board=document.querySelector('.board'),dialogue=document.querySelector('.dialogue');
    const methodPanel=document.querySelector('.method-panel'),paramsPanel=document.querySelector('.params-panel');
    if(!board||!dialogue||!methodPanel||!paramsPanel)return;
    const width=board.clientWidth;
    if(window.matchMedia('(max-width:700px)').matches) {
      dialogue.style.removeProperty('height');
      dialogueHeightMax=0;dialogueMeasureWidth=width;
      return;
    }
    if(dialogueMeasureWidth&&Math.abs(width-dialogueMeasureWidth)>1)dialogueHeightMax=0;
    dialogueMeasureWidth=width;
    const gap=Number.parseFloat(getComputedStyle(board).rowGap)||0;
    const measured=methodPanel.getBoundingClientRect().height+paramsPanel.getBoundingClientRect().height+gap;
    if(!Number.isFinite(measured)||measured<=0)return;
    dialogueHeightMax=Math.max(dialogueHeightMax,measured);
    dialogue.style.height=Math.ceil(dialogueHeightMax)+'px';
  }
  const dialogueResizeObserver=typeof ResizeObserver==='function'?new ResizeObserver(syncDialogueHeight):null;
  if(dialogueResizeObserver) {
    dialogueResizeObserver.observe(document.querySelector('.method-panel'));
    dialogueResizeObserver.observe(document.querySelector('.params-panel'));
  }
  function updateStepNumbers() {
    const key=state.mode==='preset'?'stepPreset':'stepLive';
    document.querySelectorAll('[data-step-preset][data-step-live]').forEach(node=>text(node,node.dataset[key]));
  }
  function renderResultTabs(target) {
    const area=byId('result-tabs');area.replaceChildren();
    if(!target)return;
    const methods=Object.keys(target.attacks||{});
    if(!methods.includes(target.activeTab))target.activeTab=methods.at(-1)||null;
    for(const method of methods) {
      const button=make('button','tab',tf("output.variant.erased",{method}));button.type='button';button.setAttribute('role','tab');
      button.setAttribute('aria-selected',String(target.activeTab===method));
      button.addEventListener('click',()=>{target.activeTab=method;renderResultPanel();});area.append(button);
    }
  }
  function renderResultPanel() {
    const target=selectedConversation();
    const base=target?.result?.variants?.[0];
    const methods=Object.keys(target?.attacks||{});
    if(target&&!methods.includes(target.activeTab))target.activeTab=methods.at(-1)||null;
    const attacked=target?.activeTab?target.attacks[target.activeTab]:null;
    state.result=target?.result&&base?{...target.result,variants:attacked?[base,attacked]:[base]}:isPrinciple()?state.result:null;
    renderResultTabs(target);
    if(!state.result) {
      const placeholder=()=>make('p','result-placeholder output-empty',t("result.wait_output"));
      byId('watermarked-output').replaceChildren(placeholder());
      byId('scrubbed-output-content').replaceChildren(placeholder());
      byId('result-tabs').replaceChildren();
      byId('detection-columns').replaceChildren(make('p','result-placeholder detection-empty',t("result.wait_detection")));
      return;
    }
    renderScores();renderVariant();
    if(!attacked)byId('scrubbed-output-content').replaceChildren(make('p','result-placeholder output-empty',t("result.wait_output")));
  }
  function render() {
    ensureScrubbingSelection();
    if(!selectedConversation()&&state.focus==='attack')state.focus='defense';
    const preset=state.mode==='preset';
    updateStepNumbers();
    byId('mode-preset').setAttribute('aria-pressed',String(preset)); byId('mode-live').setAttribute('aria-pressed',String(!preset));
    byId('mode-preset').classList.toggle('active',preset); byId('mode-live').classList.toggle('active',!preset);
    byId('mode-preset').disabled=state.running; byId('mode-live').disabled=state.running;
    byId('env-card').hidden=preset; byId('prompt-form').hidden=false;
    byId('env-card').querySelectorAll('input,select,button').forEach(node => { if(node.id!=='ec-idle-minutes')node.disabled=state.running; });
    const unloadButton=byId('mode-unload');
    unloadButton.hidden=state.mode!=='live'||!modelStatus||Number(modelStatus.idle_unload_minutes)<=0;
    if(state.mode==='live'&&modelStatus&&Number(modelStatus.idle_unload_minutes)>0){
      const loaded=Boolean(modelStatus.loaded),busy=state.running||Number(modelStatus.active_runs)>0;
      unloadButton.disabled=!loaded||busy||unloadPending;
      unloadButton.title=!loaded?t('mode.unload.empty'):busy?t('mode.unload.busy'):t('mode.unload.title');
    }
    if(state.mode!=='live')stopUnloadTicker();
    byId('prompt').value=selection().prompt; byId('prompt').disabled=state.running||state.loadingReplay;
    byId('prompt').placeholder=preset?t("prompt.choose_plus"):t("prompt.placeholder_live");
    resizePrompt();
    const generationBusy=state.loadingReplay||(state.running&&state.operation==='generate');
    byId('run').hidden=generationBusy; byId('cancel').hidden=!generationBusy;
    byId('cancel').setAttribute('aria-label',preset?t("action.stop_replay"):t("action.stop"));
    byId('prompt-presets').disabled=state.running;
    const modelReady=state.environmentReady && hasModel(EnvCard.state());
    byId('run').disabled=generationBusy||state.running||!selection().prompt.trim()||(!preset&&(!modelReady||!state.capabilities));
    const target=selectedConversation();
    byId('attack-params-tab').disabled=state.running||state.loadingReplay||!target;
    renderMethods(); renderParams(); renderExamples(); renderConversation();
    updateScrubbingAction();syncDialogueHeight();
    byId('results').hidden=false;
    renderResultPanel();
    persistDraft();sendSnapshot();
  }
  async function syncConfig(snapshot) {
    const data=await readResponse(await apiFetch('v1/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...snapshot,idle_unload_minutes:idleMinutes()})}));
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
    attachIdleField();
    state.environmentReady=true;render();
    refreshStatus();
  }
  function attachIdleField() {
    const section=byId('env-card').querySelector('.ec-body>.ec-section:first-child');
    if(!section||byId('ec-idle-minutes'))return;
    const row=make('div','ec-row marksec-idle-row');
    const labelNode=make('label','ec-field');
    const labelText=make('span','',t('envcard.idle.field'));
    const input=make('input');input.id='ec-idle-minutes';input.type='number';input.min='0';input.max='525600';input.step='any';input.value=String(idleMinutes());input.title=t('envcard.idle.hint');
    labelNode.append(labelText,input);row.append(labelNode);section.append(row);
    input.addEventListener('change',async()=>{
      const raw=input.value.trim(),value=raw===''?NaN:Number(raw);
      if(!Number.isFinite(value)||value<0||value>525600){input.value=String(idleMinutes());return;}
      try { localStorage.setItem(IDLE_KEY,String(value)); } catch {}
      input.value=String(value);
      try { await queueConfig(EnvCard.state());await refreshStatus(); }
      catch(error) { showIdleToast(error.message,true); }
    });
  }
  function stopUnloadTicker() { if(unloadTicker!==null){clearInterval(unloadTicker);unloadTicker=null;}unloadAnchor=null; }
  function unloadSecondsLeft() { return unloadAnchor?Math.max(0,unloadAnchor.left-(performance.now()-unloadAnchor.at)/1000):null; }
  function formatUnloadTime(value) {
    const total=Math.max(0,Math.ceil(value)),hours=Math.floor(total/3600),minutes=Math.floor(total%3600/60),seconds=total%60;
    return hours>0?`${hours}:${String(minutes).padStart(2,'0')}:${String(seconds).padStart(2,'0')}`:`${String(minutes).padStart(2,'0')}:${String(seconds).padStart(2,'0')}`;
  }
  function paintUnloadButton() {
    const button=byId('mode-unload'),left=unloadSecondsLeft();
    text(button,left===null?t('mode.unload'):tf('mode.unload.countdown',{time:formatUnloadTime(left)}));
    if(left===0&&!unloadExpired){unloadExpired=true;refreshStatus();}
  }
  function renderIdleRelease(reachable,status) {
    const button=byId('mode-unload'),bar=document.querySelector('.mode-tabs');
    bar.classList.toggle('has-lang',Boolean(bar.querySelector(':scope > #lang-toggle')));
    stopUnloadTicker();unloadExpired=false;
    const enabled=reachable&&Number(status?.idle_unload_minutes)>0;
    button.hidden=!enabled||state.mode!=='live';
    if(!enabled)return;
    const loaded=Boolean(status.loaded),busy=Number(status.active_runs)>0;
    button.disabled=!loaded||busy||unloadPending;
    button.title=!loaded?t('mode.unload.empty'):busy?t('mode.unload.busy'):t('mode.unload.title');
    if(loaded&&status.unload_at){
      unloadAnchor={left:(Number(status.unload_at)*1000-Date.now())/1000,at:performance.now()};
      unloadTicker=setInterval(paintUnloadButton,1000);
    }
    paintUnloadButton();
  }
  function showIdleToast(message,isError=false) {
    const old=document.querySelector('.idle-release-toast');if(old)old.remove();
    const node=make('div','idle-release-toast'+(isError?' is-error':''),message);document.body.append(node);
    if(idleToastTimer!==null)clearTimeout(idleToastTimer);idleToastTimer=setTimeout(()=>{node.remove();idleToastTimer=null;},2600);
  }
  async function refreshStatus() {
    if(statusRequest)return modelStatus;statusRequest=true;
    try { modelStatus=await readResponse(await apiFetch('v1/model/status',{cache:'no-store'}));renderIdleRelease(true,modelStatus); }
    catch { renderIdleRelease(false,null); }
    finally { statusRequest=false; }
    return modelStatus;
  }
  async function switchMode(mode) {
    if(state.running) return; closeMenus(); state.mode=mode; state.activeVariant=0; state.followReply=true;
    ++replaySerial;state.loadingReplay=false;state.replayPartial=null;
    state.selectedConversationId=null;setFeedback('');render();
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
      const match=state.examples.find(item=>item.prompt.trim()===prompt||item.summary?.trim()===prompt);
      if(!match){setFeedback(t("error.no_preset_answer"));return;}
      state.example=match.id;state.language=lang();state.preset.prompt=prompt;closeMenus();
      byId('prompt-popover').hidden=true;byId('prompt-presets').setAttribute('aria-expanded','false');
      await loadReplay(true);return;
    }
    const prompt=byId('prompt').value.trim(); if(!prompt) return;
    state.live.prompt=prompt;
    let config;try{config=currentSnapshot();}catch(error){setFeedback(error.message);return;}
    config.chapter_params.attack='none';
    const defense=state.live.defenses[state.live.defense];
    if(Object.values(defense).some(value => !Number.isFinite(value))) { setFeedback(t("error.check_params")); return; }
    closeMenus(); byId('prompt-popover').hidden=true; state.live.prompt=prompt; invalidateLive();
    state.live.partial={prompt,text:'',watermark:state.live.defense,phase:'loading'};
    state.pendingRecordId=null;state.followReply=true;state.running=true;state.operation='generate';state.controller=new AbortController();setFeedback('');render();refreshStatus();
    try {
      if(state.controller.signal.aborted) { state.live.partial.phase='stopped'; return; }
      const result=await readRunStream(await apiFetch('v1/experiments/stream',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({config}),signal:state.controller.signal}));
      const base=result.variants?.[0];
      if(!base?.text?.trim())throw new Error(t("error.model_failed"));
      state.conversations.push({id:newConversationId(),mode:'live',prompt,result:{...result,variants:[base]},
        attacks:{},activeTab:'watermarked',exampleId:state.example,language:state.language,recordId:state.pendingRecordId});
      state.selectedConversationId=null;state.live.partial=null;state.activeVariant=0;
    } catch(error) {
      state.live.partial.phase=error.name==='AbortError' ? 'stopped' : 'failed';
      state.controller.abort();
      if(error.name!=='AbortError') setFeedback(error.message || t("error.run_failed"));
    }
    finally { state.running=false;state.operation=null;state.controller=null;render();refreshStatus(); }
  }
  async function attackSelected() {
    if(state.running||state.loadingReplay||state.focus!=='attack')return;
    const target=selectedConversation(),method=selection().attack;
    if(!target||!erasures[method])return;
    const base=target.result?.variants?.[0];
    if(!base?.text?.trim()){setFeedback(t("error.attack_requires_response"));return;}
    if(method==='SA'&&!['KGW','Unigram'].includes(target.result.watermark.type)){setFeedback(t("error.sa.unsupported"));return;}
    if(state.mode==='live'&&!target.recordId){setFeedback(t("error.attack_requires_record"));return;}
    const params=state.mode==='live'?state.live.attacks[method]:{};
    if(state.mode==='live'&&!attackParametersValid()){setFeedback(t("error.check_params"));return;}
    state.live.partial=null;state.running=true;state.operation='attack';setFeedback('');render();refreshStatus();
    try {
      let variant;
      if(state.mode==='preset') {
        const id=`${target.exampleId}-${target.language}-${target.result.watermark.type}-${method}`;
        const replay=await getReplay(id);
        const source=replay?.variants?.find(item=>item.label==='Watermarked');
        variant=replay?.variants?.find(item=>item.attack_method===method);
        if(!source||source.text!==base.text)throw new Error(t("error.replay_source_mismatch"));
        if(!variant)throw new Error(t("replay.missing"));
        variant={...variant,attack_method:method,label:'Attacked'};
      } else {
        const response=await apiFetch(`v1/records/${encodeURIComponent(target.recordId)}/attacks`,{
          method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({attack:method,...params})});
        variant=(await readResponse(response)).variant;
      }
      target.attacks[method]=variant;target.activeTab=method;state.selectedConversationId=target.id;
    } catch(error) { setFeedback(error.message||t("error.run_failed")); }
    finally { state.running=false;state.operation=null;render();refreshStatus(); }
  }
  for(const mode of ['preset','live']) byId('mode-'+mode).addEventListener('click',() => switchMode(mode));
  for(const kind of ['defense','attack']) {
    byId(kind+'-params-tab').addEventListener('click',()=>{state.focus=kind;render();});
  }
  document.addEventListener('pointerdown',event => {
    if(!event.target.closest('.method-trigger,.method-drawer')) closeMenus();
    if(!event.target.closest('#prompt-form')) { byId('prompt-popover').hidden=true; byId('prompt-presets').setAttribute('aria-expanded','false'); }
  });
  document.addEventListener('keydown',event => { if(event.key==='Escape') { closeMenus(true); byId('prompt-popover').hidden=true; byId('prompt-presets').setAttribute('aria-expanded','false'); } });
  window.addEventListener('resize',positionMenu); window.addEventListener('scroll',positionMenu,true);
  window.addEventListener('resize',()=>{dialogueHeightMax=0;dialogueMeasureWidth=0;syncDialogueHeight();});
  byId('prompt-presets').addEventListener('click',() => { closeMenus(); const menu=byId('prompt-popover'); menu.hidden=!menu.hidden; byId('prompt-presets').setAttribute('aria-expanded',String(!menu.hidden)); });
  byId('prompt').addEventListener('input',event => {
    selection().prompt=event.target.value;
    if(state.mode==='live')state.live.promptSource='typed';
    if(state.mode==='live')invalidateLive();else {state.replayPartial=null;renderConversation();}
    setFeedback('');
    byId('run').disabled=!selection().prompt.trim()||state.running||state.loadingReplay||(state.mode==='live'&&(!state.environmentReady||!hasModel(EnvCard.state())||!state.capabilities));
    resizePrompt();persistDraft();sendSnapshot();
  });
  byId('prompt').addEventListener('keydown',event => { if(event.key==='Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); if(!byId('run').disabled) run(); } });
  byId('run').addEventListener('click',run);byId('run-attack').addEventListener('click',attackSelected);
  byId('mode-unload').addEventListener('click',async()=>{
    if(byId('mode-unload').disabled||unloadPending)return;unloadPending=true;renderIdleRelease(true,modelStatus);text(byId('mode-unload'),t('mode.unload.doing'));
    try { await readResponse(await apiFetch('v1/model/unload',{method:'POST'}));showIdleToast(t('mode.unload.released')); }
    catch(error) { showIdleToast(error.message||t('mode.unload.failed'),true); }
    finally { unloadPending=false;await refreshStatus(); }
  });
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refreshStatus();});
  byId('cancel').addEventListener('click',() => {
    if(state.mode==='preset'){++replaySerial;state.loadingReplay=false;state.replayPartial=null;render();}
    else state.controller?.abort();
  });
  byId('conversation').addEventListener('scroll',event => { const area=event.currentTarget; state.followReply=area.scrollHeight-area.scrollTop-area.clientHeight<32; });
  Promise.all([apiFetch(contentUrl('examples.json')).then(readResponse),apiFetch(contentUrl('index.json')).then(readResponse)]).then(([examples,replays]) => {
    state.examples=examples; state.replays=replays.recorded || []; 
    ensureReplayExample();
    if(state.mode==='preset')loadReplay();else switchMode('live');
  }).catch(error => setFeedback(error.message));
  initEnvironment().catch(error => setFeedback(t("error.environment_load")+error.message));
  render();refreshStatus();
  setInterval(()=>{if(state.mode==='live')refreshStatus();},5000);
})();
