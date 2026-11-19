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
  const roles = ['guard', 'target'];
  const bindings = {};
  let activeModels = {};
  let deviceOptions = [], needed = true, ready = false;
  let savedSnapshot = '', savedFeedback = '', acknowledgedConfig = '', serial = Promise.resolve();
  const read = key => { try { return JSON.parse(localStorage.getItem(key)) || {}; } catch { return {}; } };
  const write = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch {} };
  const embedded = () => window.parent !== window && !!localStorage.getItem('hub.common.v1');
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
      const title = role === 'guard' ? '护栏模型' : '生成模型';
      if (entry.source === 'hf') {
        const repo = (entry.repo || '').trim();
        if (!repo) return `请填写${title}的 HuggingFace 仓库 ID，例如 org/model。`;
        if (!/^[\w.-]+\/[\w.-]+$/.test(repo)) return `${title}的仓库 ID 格式尚不完整，请使用 org/model。`;
      } else if (entry.source === 'local_path') {
        const path = (entry.path || '').trim();
        if (!path) return `请填写${title}的本地模型路径。`;
        if (!path.startsWith('/') && !path.startsWith('~/')) return `请填写${title}的绝对路径。`;
      }
      const minutes = entry.extra.idle_unload_minutes;
      if (typeof minutes !== 'number' || !Number.isFinite(minutes) || minutes < 0 || minutes > 525600) {
        return `${title}的空闲释放时间无效，请填写 0–525600 分钟。`;
      }
    }
    if (!Number.isInteger(state.env.seed) || state.env.seed < 0 || state.env.seed > 4294967295) {
      return '随机种子无效，请填写 0–4294967295 的整数。';
    }
    return '';
  }
  function sync(force = false) {
    if (!force && window.GuardrailMode && !window.GuardrailMode.isLive()) return Promise.resolve(false);
    const state = snapshot(); persist(state);
    const issue = draftIssue(state);
    if (issue) {
      showFeedback('尚未保存：' + issue, true);
      // Switching source temporarily clears its field. Treat this as an editable
      // draft, not a failed backend request. Explicit submission still blocks.
      return force ? Promise.reject(new Error(issue)) : Promise.resolve(false);
    }
    const encoded = JSON.stringify(state);
    serial = serial.catch(() => {}).then(async () => {
      if (!force && window.GuardrailMode && !window.GuardrailMode.isLive()) return false;
      if (!force && encoded !== JSON.stringify(snapshot())) return false;
      if (!force && savedSnapshot === encoded) { showFeedback(savedFeedback); return; }
      showFeedback('正在保存环境设置…');
      const response = await fetch('api/config', {method:'POST',headers:{'Content-Type':'application/json'},body:encoded});
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || '环境设置保存失败');
      if (result.restart_required) throw new Error('后端尚未更新，请等待服务升级完成后刷新页面。');
      savedSnapshot = encoded;
      acknowledgedConfig = JSON.stringify(result.config || state);
      savedFeedback = result.message || '配置已保存，下次审计自动生效。';
      if (encoded === JSON.stringify(snapshot())) showFeedback(savedFeedback);
    });
    return serial.catch(error => {
      if (!force && encoded !== JSON.stringify(snapshot())) return false;
      showFeedback(error.message, true); throw error;
    });
  }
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
      for (const [label, field] of [['绑定设备',device], ['空闲释放（分钟，0 为关闭）',idle]]) {
        const wrap=document.createElement('label'); wrap.className='ec-field';
        const title=document.createElement('span');title.textContent=label;wrap.append(title,field);row.append(wrap);
      }
      device.disabled=idle.disabled=role==='target' && !needed;
      device.addEventListener('change',()=>{bindings[role].device=device.value;attachBindings();sync().catch(()=>{});});
      idle.addEventListener('change',()=>{bindings[role].idle_unload_minutes=idle.value === '' ? null : Number(idle.value);sync().catch(()=>{});});
      block.append(row);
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
      roles:roles.map(role=>({role,title:role==='guard'?'护栏模型（XGuard）':'生成模型（Qwen）',accepts:['local_path','hf'],required:true,default:defaults[role]}))};
    try {
      const response = await fetch('api/env-card');
      if (response.ok) data = await response.json();
    } catch { /* Keep the complete card visible with fallback roles on older services. */ }
    activeModels = (data.active || data.config).models;
    const saved = read(storeKey), previous = read(bindingsKey);
    // Seed standalone defaults before the shared component applies hub-copy semantics.
    write(storeKey, {collapsed:false, ...saved, env:{...data.config.env,...saved.env}});
    for (const role of roles) bindings[role] = {...data.config.models[role].extra, ...previous[role]};
    try {
      const response = await fetch('api/devices');
      const devices = await response.json();
      deviceOptions = (devices.gpus || []).map(g=>({value:'cuda:'+g.index,label:`cuda:${g.index} · ${g.name}（空闲 ${(g.memory_free_mb/1024).toFixed(1)} GB）`}));
    } catch {}
    if (!deviceOptions.length) deviceOptions=Array.from({length:8},(_,i)=>({value:'cuda:'+i,label:'cuda:'+i}));
    deviceOptions.unshift({value:'auto',label:'auto（自动选择空闲显卡）'},{value:'cpu',label:'cpu'});
    await EnvCard.init({toolkit:'guardrail',mount,step:'02',rolesUrl:'api/env-card',roles:data.roles,
      sources:['local_path','hf'],validateUrl:'api/models/validate',onChange:async()=>{await initialized;return sync();}});
    ready=true; setNeeds(needed);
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
        savedFeedback = environment.pending ? '配置已保存，下次审计自动生效。' : '当前服务已使用这些设置。';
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
