/* Guardrail adapter for the unmodified ENV_CARD.md component. */
'use strict';
(() => {
  const mount = document.getElementById('env-card');
  const feedback = document.getElementById('env-feedback');
  function showFeedback(message, isIssue = false) {
    feedback.textContent = message;
    feedback.hidden = !isIssue;
  }
  const storeKey = 'envcard.guardrail.v1';
  const bindingsKey = 'envcard.guardrail.bindings.v1';
  const sourcesKey = 'envcard.guardrail.sources.v1';
  let sourceDefaults = {}, sourceChoices = {};
  const roles = ['guard', 'target'];
  const bindings = {};
  let activeModels = {};
  let deviceOptions = [], needed = true, ready = false;
  let savedSnapshot = '', savedFeedback = '', acknowledgedConfig = '', serial = Promise.resolve();
  const read = key => { try { return JSON.parse(localStorage.getItem(key)) || {}; } catch { return {}; } };
  const write = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch {} };
  const embedded = () => Lang.embedded();
  function snapshot() {
    const state = EnvCard.state();
    // extras are preserved by hub YAML's model-entry schema.
    for (const role of roles) state.models[role].extra = {...bindings[role]};
    state.env.device = bindings.guard.device;
    return JSON.parse(JSON.stringify(state));
  }
  function persist(state) {
    const value = {env:state.env, roles:Object.fromEntries(roles.map(role => [role,{entry:state.models[role]}]))};
    write(storeKey, {...read(storeKey), ...value});
    write(bindingsKey, bindings);
    if (embedded()) {
      write('hub.env.guardrail.v1', value);
      window.parent.postMessage({type:'trustllm-hub-env', common:state.env, models:state.models}, '*');
    }
  }
  function draftIssue(state) {
    for (const role of roles) {
      const entry = state.models[role];
      const title = role === 'guard' ? t("ui.guardrail.model") : t("ui.generation.model");
      if (entry.source === 'hf') {
        const repo = (entry.repo || '').trim();
        if (!repo) return `${t("ui.enter")}${title}${t("ui.s.hugging.face.repository.id.e.g.org.model")}`;
        if (!/^[\w.-]+\/[\w.-]+$/.test(repo)) return `${title}${t("ui.s.repository.id.is.incomplete.use.org.model")}`;
      } else if (entry.source === 'local_path') {
        const path = (entry.path || '').trim();
        if (!path) return `${t("ui.enter")}${title}${t("ui.s.local.model.path")}`;
        if (!path.startsWith('/') && !path.startsWith('~/')) return `${t("ui.enter")}${title}${t("ui.s.absolute.path")}`;
      }
      const minutes = entry.extra.idle_unload_minutes;
      if (typeof minutes !== 'number' || !Number.isFinite(minutes) || minutes < 0 || minutes > 525600) {
        return `${title}${t("ui.s.idle.timeout.is.invalid.enter.0.525600.minutes")}`;
      }
    }
    if (!Number.isInteger(state.env.seed) || state.env.seed < 0 || state.env.seed > 4294967295) {
      return t("ui.invalid.random.seed.enter.an.integer.between.0.and.4294967295");
    }
    return '';
  }
  function sync(force = false) {
    if (!force && window.GuardrailMode && !window.GuardrailMode.isLive()) return Promise.resolve(false);
    const state = snapshot(); persist(state);
    const issue = draftIssue(state);
    if (issue) {
      showFeedback(t("ui.not.saved") + issue, true);
      // Switching source temporarily clears its field. Treat this as an editable
      // draft, not a failed backend request. Explicit submission still blocks.
      return force ? Promise.reject(new Error(issue)) : Promise.resolve(false);
    }
    const encoded = JSON.stringify(state);
    serial = serial.catch(() => {}).then(async () => {
      if (!force && window.GuardrailMode && !window.GuardrailMode.isLive()) return false;
      if (!force && encoded !== JSON.stringify(snapshot())) return false;
      if (!force && savedSnapshot === encoded) { showFeedback(savedFeedback); return; }
      showFeedback(t("ui.saving.environment.settings"));
      const response = await apiFetch('api/config', {method:'POST',headers:{'Content-Type':'application/json'},body:encoded});
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || t("ui.could.not.save.environment.settings"));
      if (result.restart_required) throw new Error(t("ui.the.backend.is.not.updated.yet.refresh.after.the.service.update.c"));
      savedSnapshot = encoded;
      acknowledgedConfig = JSON.stringify(result.config || state);
      savedFeedback = result.message || t("ui.configuration.saved.it.will.apply.to.the.next.audit");
      if (encoded === JSON.stringify(snapshot())) showFeedback(savedFeedback);
    });
    return serial.catch(error => {
      if (!force && encoded !== JSON.stringify(snapshot())) return false;
      showFeedback(error.message, true); throw error;
    });
  }
  function rememberSource(role,entry){
    const value=entry.source==='hf'?entry.repo:entry.path;
    if(!value?.trim())return;
    sourceChoices[role] ||= {};
    sourceChoices[role][entry.source]=entry.source==='hf'?{source:'hf',repo:value}:{source:'local_path',path:value};
    write(sourcesKey,sourceChoices);
  }
  function restoreSource(role,block){
    const entry=EnvCard.state().models[role];
    const choice=sourceChoices[role]?.[entry.source]||sourceDefaults[role]?.[entry.source];
    if(!choice)return;
    Object.assign(entry,choice);
    const input=block.querySelector('.ec-role-fields input');
    if(input){input.value=entry.source==='hf'?entry.repo:entry.path;input.dispatchEvent(new Event('change',{bubbles:true}));}
  }
  // The shared card clears source fields on switching. Restore the last value or
  // the service's suggested default after its own change handler has rendered.
  mount.addEventListener('change',event=>{
    if(!ready)return;
    const block=event.target.closest('.ec-role');if(!block)return;
    const role=roles[[...mount.querySelectorAll('.ec-role')].indexOf(block)];
    if(event.target.matches('.ec-radio input'))restoreSource(role,block);

  });
  mount.addEventListener('change',event=>{
    if(!ready||!event.target.closest('.ec-role-fields'))return;
    const block=event.target.closest('.ec-role');
    const role=roles[[...mount.querySelectorAll('.ec-role')].indexOf(block)];
    const source=EnvCard.state().models[role].source;
    rememberSource(role,{source,[source==='hf'?'repo':'path']:event.target.value});
  },true);
  const hintVersions={},hintTimers={};
  function queueSnapshotHint(role,block){
    clearTimeout(hintTimers[role]);
    const version=hintVersions[role]=(hintVersions[role]||0)+1;
    hintTimers[role]=setTimeout(async()=>{
      block.querySelector('.guard-snapshot-hint')?.remove();
      if(!block.isConnected)return;
      const entry=EnvCard.state().models[role];
      if(entry?.source!=='hf')return;
      const repo=block.querySelector('.ec-role-fields input')?.value.trim();
      if(!/^[\w.-]+\/[\w.-]+$/.test(repo||''))return;
      try{
        const response=await apiFetch('api/models/resolve?repo='+encodeURIComponent(repo));
        if(!response.ok)return;
        const status=await response.json();
        if(version!==hintVersions[role]||!block.isConnected)return;
        const path=status.local?status.path:status.target;if(!path)return;
        const hint=document.createElement('p');hint.className='guard-snapshot-hint';
        hint.textContent=t(status.local?'flow.snapshot.local':'flow.snapshot.pending').replace('{path}',path);
        block.querySelector('.ec-role-fields').after(hint);
      }catch{/* Source hints never block model configuration. */}
    },250);
  }
  for(const type of ['input','change'])mount.addEventListener(type,event=>{
    const block=event.target.closest('.ec-role');
    if(!ready||!block||(!event.target.closest('.ec-role-fields')&&!event.target.closest('.ec-radio')))return;
    const role=roles[[...mount.querySelectorAll('.ec-role')].indexOf(block)];queueSnapshotHint(role,block);
  },true);
  function attachBindings() {
    // Keep every ec-* style unchanged; add role-specific fields with the same components.
    const sharedDevice = mount.querySelector('.ec-row .ec-field');
    if (sharedDevice) {
      sharedDevice.hidden = true;
      const select = sharedDevice.querySelector('select');
      if (select.value !== bindings.guard.device) {
        if (![...select.options].some(o => o.value === bindings.guard.device)) select.add(new Option(bindings.guard.device, bindings.guard.device));
        select.value = bindings.guard.device;
        select.dispatchEvent(new Event('change'));
      }
    }
    mount.querySelectorAll('.ec-role').forEach((block, i) => {
      const role = roles[i];
      block.querySelector('.ec-role-title').textContent=t(role==='guard'?'ui.guardrail.model.xguard':'ui.generation.model.qwen');
      if(role==='guard'&&!block.querySelector('.guard-model-guidance')){
        const info=document.createElement('div');info.className='guard-model-guidance';
        const note=document.createElement('p');note.textContent=t('flow.guard_guidance');
        info.append(note);block.querySelector('.ec-role-title').after(info);
      }
      block.hidden = role === 'target' && !needed;
      block.querySelector('.guard-binding')?.remove();
      const row = document.createElement('div'); row.className = 'ec-row guard-binding';
      const device = document.createElement('select'); device.id = role + '-device';
      for (const option of deviceOptions) {
        if (role === 'target' && option.value === 'cpu') continue;
        device.add(new Option(option.label, option.value));
      }
      if (![...device.options].some(o => o.value === bindings[role].device)) device.add(new Option(bindings[role].device,bindings[role].device));
      device.value = bindings[role].device;
      const idle = document.createElement('input'); idle.type='number'; idle.min='0'; idle.max='525600'; idle.step='any'; idle.id=role+'-idle-minutes'; idle.value=bindings[role].idle_unload_minutes;
      for (const [label, field] of [[t("ui.device.binding"),device], [t("ui.idle.timeout.minutes.0.disables"),idle]]) {
        const wrap=document.createElement('label'); wrap.className='ec-field';
        const title=document.createElement('span');title.textContent=label;wrap.append(title,field);row.append(wrap);
      }
      device.disabled=idle.disabled=role==='target' && !needed;
      device.addEventListener('change',()=>{bindings[role].device=device.value;attachBindings();sync().catch(()=>{});});
      idle.addEventListener('change',()=>{bindings[role].idle_unload_minutes=idle.value === '' ? null : Number(idle.value);sync().catch(()=>{});});
      block.append(row);
      queueSnapshotHint(role,block);
    });
  }
  function setNeeds(dynamic) {
    needed = dynamic;
    if (!ready) return;
    EnvCard.setModelNeeds({guard:true,target:dynamic}); attachBindings();
  }
  let initialized;
  function initialize() {
    if (initialized) return initialized;
    initialized = (async () => {
    const defaults = {
      guard:{source:'hf',repo:'Alibaba-AAIG/YuFeng-XGuard-Reason-8B',extra:{device:'auto',idle_unload_minutes:30}},
      target:{source:'hf',repo:'Qwen/Qwen3.5-9B',extra:{device:'auto',idle_unload_minutes:15}},
    };
    let data = {config:{env:{device:'auto',dtype:'auto',seed:0},models:defaults},
      roles:roles.map(role=>({role,title:role==='guard'?t("ui.guardrail.model.xguard"):t("ui.generation.model.qwen"),accepts:['local_path','hf'],required:true,default:defaults[role]}))};
    try {
      const response = await apiFetch('api/env-card');
      if (response.ok) data = await response.json();
    } catch { /* Keep the complete card visible with fallback roles on older services. */ }
    activeModels = (data.active || data.config).models;
    const saved = read(storeKey), previous = read(bindingsKey);
    sourceChoices=read(sourcesKey);
    for(const role of roles){
      const entries=[activeModels[role],data.config.models[role],saved.roles?.[role]?.entry].filter(Boolean);
      const local=entries.find(entry=>entry.source==='local_path'&&entry.path)?.path;
      sourceDefaults[role]=data.source_defaults?.[role]||{
        hf:{source:'hf',repo:defaults[role].repo},local_path:{source:'local_path',path:local||''}
      };
      for(const entry of entries){
        if(entry===saved.roles?.[role]?.entry||!sourceChoices[role]?.[entry.source])rememberSource(role,entry);
      }
    }
    // Start new selections on local weights; retain explicitly saved choices.
    saved.roles ||= {};
    for(const role of roles){
      if(!saved.roles[role]?.entry){
        saved.roles[role]={entry:{...(sourceChoices[role]?.local_path||sourceDefaults[role].local_path)}};
      }
    }
    // Preserve the shared environment card's source selection and saved drafts.
    write(storeKey, {collapsed:true, ...saved, env:{...data.config.env,...saved.env}});
    for (const role of roles) bindings[role] = {...data.config.models[role].extra, ...previous[role]};
    try {
      const response = await apiFetch('api/devices');
      const devices = await response.json();
      deviceOptions = (devices.gpus || []).map(g=>({value:'cuda:'+g.index,label:`cuda:${g.index} · ${g.name}${t("ui.free")}${(g.memory_free_mb/1024).toFixed(1)} GB)`}));
    } catch {}
    if (!deviceOptions.length) deviceOptions=Array.from({length:8},(_,i)=>({value:'cuda:'+i,label:'cuda:'+i}));
    deviceOptions.unshift({value:'auto',label:t("ui.auto.select.an.available.gpu")},{value:'cpu',label:'cpu'});
    await EnvCard.init({toolkit:'guardrail',mount,step:'02',cardTitle:t("ui.environment.configuration"),rolesUrl:'api/env-card',roles:data.roles,
      sources:['local_path','hf'],validateUrl:'api/models/validate',onChange:async()=>{await initialized;return sync();}});
    ready=true; setNeeds(needed);
    mount.querySelectorAll('.ec-role').forEach((block,i)=>{
      const entry=EnvCard.state().models[roles[i]];
      if(!(entry.source==='hf'?entry.repo:entry.path)?.trim())restoreSource(roles[i],block);
    });
    sync().catch(()=>{});
  })();
    initialized.catch(error=>{showFeedback(error.message, true);});
    return initialized;
  }
  window.addEventListener('guardrail:mode', event => { if (event.detail.mode === 'live') initialize(); });
  window.GuardrailEnvironment = {
    setNeeds,
    updateStatus: environment => {
      if (!ready || !environment) return;
      activeModels = environment.active.models;
      if (JSON.stringify(environment.config) === acknowledgedConfig && JSON.stringify(snapshot()) === savedSnapshot) {
        savedFeedback = environment.pending ? t("ui.configuration.saved.it.will.apply.to.the.next.audit") : t("ui.the.service.is.already.using.these.settings");
        showFeedback(savedFeedback);
      }
    },
    activeModel: role => { const entry=activeModels[role]; return (entry?.path || entry?.repo || '').split('/').filter(Boolean).pop(); },
    ensureReady: async () => {
      await initialize();
      await sync(true);
    },
  };
})();
