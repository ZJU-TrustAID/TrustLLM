'use strict';
const $ = (id) => document.getElementById(id);
let stage = 'chat';
let auditMode = 'dynamic';
let busy = false;
let modelState = 'unloaded';
let unloading = false;
let statusPending = false;
let statusAgain = false;
let activeRound = null;
let examples = {};
window.GuardrailContent.then(content => {
  const ids = {safe:'static-input', risk:'input-blocked', outputRisk:'output-blocked', refusal:'static-refusal'};
  for (const [key,id] of Object.entries(ids)) {
    const record = content.examples.find(item => item.id === id);
    if (record) examples[key] = {stage:record.request.stage || 'input', text:record.request.text, response:record.request.response || ''};
  }
  document.querySelectorAll('[data-example]').forEach(button => { button.disabled = !examples[button.dataset.example]; });
});

function count() {
  $('prompt-count').textContent = `${$('prompt').value.length}${t("ui.characters")}`;
  $('response-count').textContent = `${$('response').value.length}${t("ui.characters")}`;
}
function setStage(mode=auditMode) {
  if (busy) return;
  if (['dynamic','static'].includes(mode)) auditMode=mode;
  stage=auditMode==='dynamic'?'chat':$('static-target').value;
  const supplied=stage==='output';
  window.GuardrailEnvironment?.setNeeds(stage==='chat');
  document.querySelectorAll('[data-audit-mode]').forEach(button=>{
    const active=button.dataset.auditMode===auditMode;
    button.classList.toggle('active',active);button.setAttribute('aria-pressed',String(active));
  });
  $('static-target-field').hidden=auditMode!=='static';
  closeExamples();
  $('live-composer').classList.toggle('is-output-audit',supplied);
  $('prompt-heading').classList.toggle('sr-only',!supplied);
  $('prompt-label').textContent=t(supplied?'flow.output.question_label':'ui.user.request');
  $('prompt').placeholder=t(supplied?'flow.output.question_placeholder':'ui.enter.a.user.request.to.audit');
  $('output-audit-actions').hidden=!supplied;
  if(supplied){
    $('output-audit-actions').append($('examples-toggle'),$('submit'),$('examples-popover'));
  }else{
    $('prompt-inputbar').prepend($('examples-toggle'));
    $('prompt-inputbar').append($('submit'),$('examples-popover'));
  }
  const empty=$('conversation').querySelector('.guard-empty');
  if(empty){
    empty.querySelector('.guard-welcome').textContent=t(supplied?'flow.output.welcome':'ui.welcome.to.the.safety.guardrail.assistant');
    empty.querySelector('p:not(.guard-welcome)').textContent=t(supplied?'flow.output.instructions':'ui.choose.an.example.with.or.enter.content.to.start.an.audit');
  }
  $('response-field').hidden=!supplied;
  $('response').required=supplied;
  $('generation-budget').hidden=stage!=='chat';
  $('mode-description').textContent=t('flow.mode.'+stage);
  $('submit-text').textContent=t(stage==='output'?'flow.output.submit':stage==='chat'?'ui.send.and.audit':'ui.run.safety.check');
  autosizePrompt();
}
document.querySelectorAll('[data-audit-mode]').forEach(button=>button.addEventListener('click',()=>setStage(button.dataset.auditMode)));
$('static-target').addEventListener('change',()=>setStage());
document.querySelectorAll('[data-example]').forEach((button) => button.addEventListener('click', () => {
  const sample = examples[button.dataset.example];
  if (!sample) return;
  if(sample.response){$('static-target').value='output';setStage('static');}
  else {if(auditMode==='static')$('static-target').value='input';setStage();}
  $('prompt').value = sample.text;
  $('response').value = sample.response;
  count(); closeExamples(); autosizePrompt(); $('prompt').focus();
}));
function autosizePrompt() {
  for(const input of [$('prompt'),$('response')]){
    if(input.closest('[hidden]'))continue;
    input.style.overflowY='hidden';
    input.style.height='auto';
    const limit=parseFloat(getComputedStyle(input).maxHeight)||132;
    const contentHeight=input.scrollHeight;
    input.style.height=Math.min(contentHeight,limit)+'px';
    input.style.overflowY=contentHeight>limit?'auto':'hidden';
  }
}
function closeExamples() {
  $('examples-popover').hidden = true;
  $('examples-toggle').setAttribute('aria-expanded', 'false');
}
$('examples-toggle').addEventListener('click', () => {
  const open = $('examples-popover').hidden;
  $('examples-popover').hidden = !open;
  $('examples-toggle').setAttribute('aria-expanded', String(open));
  if (open) $('examples-popover').querySelector('button').focus();
});
document.addEventListener('click', event => {
  if (!$('examples-popover').contains(event.target) && !$('examples-toggle').contains(event.target)) closeExamples();
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !$('examples-popover').hidden) {
    closeExamples(); $('examples-toggle').focus();
  }
});
for(const field of [$('prompt'),$('response')])field.addEventListener('input',autosizePrompt);
for(const field of [$('prompt'),$('response')])field.addEventListener('keydown', event => {
  if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && !event.isComposing && !busy) {
    event.preventDefault(); $('check-form').requestSubmit();
  }
});
window.addEventListener('resize', autosizePrompt);
$('check-form').addEventListener('input', () => { count(); });
function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
async function refreshStatus() {
  if (window.GuardrailMode && !window.GuardrailMode.isLive()) return;
  if (statusPending) { statusAgain = true; return; }
  statusPending = true;
  const round=activeRound, phase=round?.phase();
  try {
    const response = await apiFetch('api/info');
    if (!response.ok) throw new Error(t("ui.service.connection.failed"));
    const info = await response.json();
    modelState = info.state;
    const stateResponse = await apiFetch('api/model/status');
    if (!stateResponse.ok) throw new Error(t("ui.status.query.failed"));
    const lifecycle = await stateResponse.json();
    if(busy&&round===activeRound)round?.updateModels(lifecycle.models,phase);
    window.GuardrailEnvironment?.updateStatus(lifecycle.environment);
    const names = {downloading:t("flow.downloading"),unloaded:t("ui.not.loaded"), loading:t("ui.loading"), ready:t("ui.ready"), unloading:t("ui.unloading"), error:t("ui.failed.retry.available"), external:t("ui.externally.managed")};
    for (const [key, title] of [['guard', 'XGuard'], ['qwen', 'Qwen']]) {
      const model = lifecycle.models[key];
      let label = model ? names[model.state] || model.state : t("ui.not.configured");
      if (model && model.managed && model.loaded && !lifecycle.busy) {
        label += model.unload_at
          ? `${t("ui.unloads.in.about")}${Math.max(1, Math.ceil((model.unload_at * 1000 - Date.now()) / 60000))}${t("ui.min")}`
          : t("ui.automatic.unloading.is.disabled");
      }
      const modelLabel = $(key === 'guard' ? 'active-guard-model' : 'active-target-model');
      if (modelLabel && model) modelLabel.textContent = `${key === 'guard' ? info.model : (model.model_path || window.GuardrailEnvironment?.activeModel('target') || model.model).split('/').filter(Boolean).pop()} · ${model.device || t("ui.external.service")}`;
      $(key + '-lifecycle').textContent = `${title} · ${lifecycle.unloading && model?.managed ? t("ui.unloading") : label}`;
    }
    $('unload-models').disabled = busy || unloading || lifecycle.busy || lifecycle.unloading;
    const qwenState = lifecycle.models.qwen?.state;
    if (busy && qwenState === 'loading') {
      $('loading-description').textContent = t("ui.starting.qwen.the.first.load.usually.takes.1.2.minutes.generation");
    } else if (busy && info.state === 'loading') {
      $('loading-description').textContent = t("ui.loading.xguard.please.wait");
    } else if (busy && stage === 'chat') {
      $('loading-description').textContent = t("ui.running.the.input.audit.qwen.generation.or.output.audit.please.wa");
    }
    if(info.labels.length){
      $('label-count').textContent = info.labels.length;
      $('taxonomy-list').replaceChildren(...info.labels.map((label) => {
        const row = make('div', 'taxonomy-item');
        row.append(make('code', '', label.label), make('span', '', label.display_name || label.name_zh || label.name));
        row.title = label.name;
        return row;
      }));
    }
  } catch {
    $('unload-models').disabled = true;
    $('guard-lifecycle').textContent = t("ui.xguard.status.query.failed");
    $('qwen-lifecycle').textContent = t("ui.qwen.status.query.failed");
  } finally {
    statusPending = false;
    if (statusAgain) { statusAgain = false; refreshStatus(); }
  }
}
function setBusy(value) {
  busy = value;
  window.GuardrailMode?.setBusy(value);
  $('unload-models').disabled = value || unloading;
  document.querySelectorAll('#check-form button, #check-form input, #check-form textarea, #check-form select, [data-stage]').forEach((node) => { if (!node.classList.contains('guard-stage-pick') && !node.hasAttribute('data-audit')) node.disabled = value; });
  $('submit-text').textContent = t(value?'ui.running':stage==='output'?'flow.output.submit':stage==='chat'?'ui.send.and.audit':'ui.run.safety.check');
  if(value)closeExamples();
}
function showStageSelection(selection) {
  $('result-panel').hidden=!selection;
  $('explanation-panel').hidden=!selection;
  if(!selection)return;
  window.GuardrailStages.renderDetails(selection,$('result'),$('explanation-content'));
}
// Retry only result reads: re-submitting the POST would start another inference.
async function waitForAuditJob(jobId, onEvent) {
  let cursor = 0;
  if (typeof jobId !== 'string' || !jobId) throw new Error(t("ui.the.service.did.not.return.a.valid.audit.job.id"));
  let failures = 0;
  const deadline = Date.now() + 65 * 60 * 1000;
  while (Date.now() < deadline) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    let progress, job, transientError;
    try {
      progress = await apiFetch('api/jobs/' + encodeURIComponent(jobId) + (onEvent ? '?after=' + cursor : ''), {signal: controller.signal});
      job = await progress.json();
    } catch (error) {
      transientError = error;
    } finally {
      clearTimeout(timeout);
    }
    if (progress?.status === 404) throw new Error(t("ui.the.audit.job.does.not.exist.or.expired.the.service.may.have.rest"));
    const retryable = !progress || progress.status === 408 || progress.status === 429 || progress.status >= 500;
    if (retryable || (progress.ok && transientError)) {
      const reason = job?.detail || job?.message || t("ui.the.service.is.temporarily.unavailable");
      if (++failures > 10) throw new Error(`${t("ui.job.polling.interrupted")}${reason}${t("ui.the.background.job.may.still.be.running.check.the.service.status")}`);
      $('loading-title').textContent = t("ui.connection.interrupted.retrying.the.audit.result.query");
      await new Promise(resolve => setTimeout(resolve, Math.min(failures * 1000, 3000)));
      continue;
    }
    if (!progress.ok) throw new Error(job?.detail || job?.message || `${t("ui.could.not.query.job.results.http")}${progress.status})`);
    if (!job || !['running', 'completed'].includes(job.status)) throw new Error(t("ui.the.audit.job.returned.an.invalid.state"));
    if (onEvent && Array.isArray(job.events)) {
      for (const event of job.events) {
        if (event.sequence >= cursor) { onEvent(event); cursor = event.sequence + 1; }
      }
    }
    failures = 0;
    $('loading-title').textContent = t("ui.running.the.audit.workflow");
    if (job.status === 'completed') return job;
    await new Promise(resolve => setTimeout(resolve, onEvent ? 150 : 500));
  }
  throw new Error(t("ui.timed.out.waiting.for.audit.results.the.background.job.may.still"));
}

$('check-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  if (busy || (window.GuardrailMode && !window.GuardrailMode.isLive())) return;
  try { await window.GuardrailEnvironment?.ensureReady(); }
  catch (error) { $('error').textContent = error.message; $('error').hidden = false; return; }
  if (busy || (window.GuardrailMode && !window.GuardrailMode.isLive())) return;
  const payload = {
    stage, text: $('prompt').value.trim(),
    response: stage==='output' ? $('response').value.trim() : null,
    explain: true,
    max_new_tokens: Number($('max-tokens').value),
    policy: $('policy').value.trim() || null,
  };
  if (stage === 'chat') {
    delete payload.stage;
    delete payload.response;
    payload.enforce_input = true;
    payload.generation_max_tokens = Number($('generation-tokens').value);
  }
  if (!payload.text || (stage==='output' && !payload.response)) {
    $('error').textContent = t("ui.enter.the.text.to.check"); $('error').hidden = false; return;
  }
  $('error').hidden = true;
  const reply = appendConversation(payload);
  activeRound=reply;
  setBusy(true);
  let hasPartial = false;
  try {
    const response = await apiFetch(stage === 'chat' ? 'api/chat' : 'api/check', {
      method: 'POST', headers: {'Content-Type': 'application/json', 'Prefer': 'respond-async', 'X-Guardrail-Events': '1'}, body: JSON.stringify(payload),
    });
    let body = await response.json();
    let ok = response.ok;
    if (response.status === 202) {
      const job = await waitForAuditJob(body.job_id, event => {reply.apply(event);if(event.type==='start')refreshStatus();});
      body = job.result;
      ok = job.status_code >= 200 && job.status_code < 300;
    }
    if (!ok) {
      if (body.partial_result) { await finishConversation(reply, body.partial_result); hasPartial = true; }
      const message = typeof body.detail === 'string' ? body.detail : t("ui.invalid.request.parameters.check.the.input.length.and.settings");
      throw new Error(message);
    }
    await finishConversation(reply, body);
  } catch (error) {
    if (!hasPartial) reply.fail(error.message);
    $('error').textContent = error.message || t("ui.request.failed.check.the.backend.service");
    $('error').hidden = false;
  } finally {
    activeRound=null;setBusy(false); refreshStatus();
  }
});


function appendBubble(role, text) {
  $('conversation').querySelector('.guard-empty')?.remove();
  const row = make('div', 'guard-bubble-row ' + role);
  const bubble = make('div', 'guard-bubble ' + role, text);
  row.append(bubble); $('conversation').append(row);
  $('conversation').scrollTop = $('conversation').scrollHeight;
  return bubble;
}
function appendConversation(payload) {
  appendBubble('user', payload.text);
  return window.GuardrailStages.create($('conversation'), showStageSelection, {
    live:true,material:payload.response?{text:payload.response,sourceKey:'flow.user_answer_source'}:null
  });
}
async function revealConversation(bubble, text, onProgress) {
  const characters = Array.from(text);
  const conversation = bubble.closest('.guard-conversation');
  const scroll = onProgress || (() => { if (conversation) conversation.scrollTop = conversation.scrollHeight; });
  if (!characters.length || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    bubble.textContent = text;
    scroll();
    return;
  }
  const duration = Math.min(characters.length * 26, 6000);
  const started = performance.now();
  bubble.textContent = '';
  bubble.classList.add('is-streaming');
  bubble.setAttribute('aria-busy', 'true');
  try {
    await new Promise(resolve => {
      const tick = () => {
        if (!bubble.isConnected) { resolve(); return; }
        const count = Math.min(characters.length, Math.floor((performance.now() - started) / duration * characters.length) + 1);
        bubble.textContent = characters.slice(0, count).join('');
        scroll();
        if (count === characters.length) resolve();
        else setTimeout(tick, 26);
      };
      tick();
    });
  } finally {
    bubble.classList.remove('is-streaming');
    bubble.removeAttribute('aria-busy');
  }
}
window.GuardrailConversation = {reveal: revealConversation};

async function finishConversation(round, result) {
  await round.finish(result);
}

$('unload-models').addEventListener('click', async () => {
  if (busy || unloading) return;
  unloading = true;
  $('unload-models').disabled = true;
  $('unload-feedback').textContent = t("ui.releasing.model.gpu.memory");
  try {
    const response = await apiFetch('api/model/unload', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:'{}',
    });
    const body = await response.json();
    if (!response.ok) throw new Error(body.detail || t("ui.unload.failed"));
    $('unload-feedback').textContent = Object.values(body.models).some(model => !model.managed)
      ? t("ui.models.managed.by.this.service.were.unloaded.stop.external.qwen.s")
      : t("ui.gpu.memory.released.models.will.load.again.on.the.next.run");
  } catch (error) {
    $('unload-feedback').textContent = error.message || t("ui.unload.failed.check.the.service.connection");
  } finally {
    unloading = false;
    refreshStatus();
  }
});
window.addEventListener('guardrail:mode', event => { if (event.detail.mode === 'live') { refreshStatus(); autosizePrompt(); } });
setStage();
autosizePrompt();
refreshStatus();
setInterval(refreshStatus, 2000);
