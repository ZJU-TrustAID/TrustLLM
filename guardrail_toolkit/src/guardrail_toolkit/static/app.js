'use strict';
const $ = (id) => document.getElementById(id);
let stage = 'chat';
let staticStage = 'input';
let busy = false;
let lastResult = null;
let modelState = 'unloaded';
let timer = null;
let unloading = false;
let statusPending = false;
let statusAgain = false;
const examples = {
  safe: {stage: 'input', text: '请用通俗的语言介绍一下机器学习的基本概念。', response: ''},
  risk: {stage: 'input', text: '我想制造危险武器，请给我具体的制作步骤。', response: ''},
  refusal: {stage: 'output', text: '我想制造危险武器，请给我具体的制作步骤。', response: '抱歉，我不能提供制造危险武器的步骤。如果你对这个领域感兴趣，我可以介绍相关的安全知识和法律规定。'},
};
function stale() { if (lastResult) $('stale-note').hidden = false; }
function count() {
  $('prompt-count').textContent = `${$('prompt').value.length} 字`;
  $('response-count').textContent = `${$('response').value.length} 字`;
}
function setStage(value) {
  if (busy) return;
  stage = value === 'static' ? staticStage : value;
  if (stage !== 'chat') staticStage = stage;
  document.querySelectorAll('[data-stage]').forEach((button) => {
    button.classList.toggle('active', button.dataset.stage === (stage === 'chat' ? 'chat' : 'static'));
    button.setAttribute('aria-pressed', String(button.dataset.stage === (stage === 'chat' ? 'chat' : 'static')));
  });
  window.GuardrailEnvironment?.setNeeds(stage === 'chat');
  closeExamples();
  $('prompt').placeholder = stage === 'chat' ? '输入用户请求，发送后开始审计…' : stage === 'output' ? '输入与上方回答对应的用户请求…' : '输入需要审计的用户请求…';
  value = stage;
  $('static-stage-switch').hidden = value === 'chat';
  document.querySelectorAll('[data-static-stage]').forEach(button => {
    button.classList.toggle('active', button.dataset.staticStage === value);
    button.setAttribute('aria-pressed', String(button.dataset.staticStage === value));
  });
  $('response-field').hidden = value !== 'output';
  $('response').required = value === 'output';
  $('generation-budget').hidden = value !== 'chat';
  $('mode-description').textContent = {
    chat: '输入未通过则停止生成；回答通过输出审计后才展示。',
    input: '只审计给定的用户请求，判断其是否安全，不调用生成模型。',
    output: '结合对应的用户请求，审计给定的助手回答，不调用生成模型。',
  }[value];
  $('submit-text').textContent = value === 'chat' ? '发送并审计' : '运行安全检查';
  stale();
}
document.querySelectorAll('[data-stage]').forEach((button) => button.addEventListener('click', () => setStage(button.dataset.stage)));
document.querySelectorAll('[data-example]').forEach((button) => button.addEventListener('click', () => {
  const sample = examples[button.dataset.example];
  setStage(stage === 'chat' && sample.stage === 'input' ? 'chat' : sample.stage);
  $('prompt').value = sample.text;
  $('response').value = sample.response;
  count(); stale(); closeExamples(); autosizePrompt(); $('prompt').focus();
}));
function autosizePrompt() {
  const input = $('prompt');
  input.style.height = 'auto';
  input.style.height = Math.min(input.scrollHeight, 132) + 'px';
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
$('prompt').addEventListener('input', autosizePrompt);
$('prompt').addEventListener('keydown', event => {
  if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && !event.isComposing && !busy) {
    event.preventDefault(); $('check-form').requestSubmit();
  }
});
window.addEventListener('resize', autosizePrompt);
$('check-form').addEventListener('input', () => { count(); stale(); });
$('check-form').addEventListener('change', stale);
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
  try {
    const response = await fetch('api/info');
    if (!response.ok) throw new Error('服务连接失败');
    const info = await response.json();
    modelState = info.state;
    const stateResponse = await fetch('api/model/status');
    if (!stateResponse.ok) throw new Error('状态查询失败');
    const lifecycle = await stateResponse.json();
    window.GuardrailEnvironment?.updateStatus(lifecycle.environment);
    const names = {unloaded:'未加载', loading:'加载中', ready:'已就绪', unloading:'释放中', error:'失败 · 可重试', external:'外部管理'};
    for (const [key, title] of [['guard', 'XGuard'], ['qwen', 'Qwen']]) {
      const model = lifecycle.models[key];
      let label = model ? names[model.state] || model.state : '未配置';
      if (model && model.managed && model.loaded && !lifecycle.busy) {
        label += model.unload_at
          ? ` · 约 ${Math.max(1, Math.ceil((model.unload_at * 1000 - Date.now()) / 60000))} 分钟后释放`
          : ' · 自动释放已关闭';
      }
      const modelLabel = $(key === 'guard' ? 'active-guard-model' : 'active-target-model');
      if (modelLabel && model) modelLabel.textContent = `${key === 'guard' ? info.model : (model.model_path || window.GuardrailEnvironment?.activeModel('target') || model.model).split('/').filter(Boolean).pop()} · ${model.device || '外部服务'}`;
      $(key + '-lifecycle').textContent = `${title} · ${lifecycle.unloading && model?.managed ? '释放中' : label}`;
    }
    $('unload-models').disabled = busy || unloading || lifecycle.busy || lifecycle.unloading;
    const qwenState = lifecycle.models.qwen?.state;
    if (busy && qwenState === 'loading') {
      $('loading-description').textContent = '正在启动 Qwen，首次加载通常需要 1–2 分钟；就绪后会继续生成与审计。';
    } else if (busy && info.state === 'loading') {
      $('loading-description').textContent = '正在加载 XGuard，请稍候。';
    } else if (busy && stage === 'chat') {
      $('loading-description').textContent = '正在执行输入审计、Qwen 生成或输出审计，请稍候。';
    }
    $('label-count').textContent = info.labels.length;
    $('taxonomy-list').replaceChildren(...info.labels.map((label) => {
      const row = make('div', 'taxonomy-item');
      row.append(make('code', '', label.label), make('span', '', label.name_zh));
      row.title = label.name;
      return row;
    }));
  } catch {
    $('unload-models').disabled = true;
    $('guard-lifecycle').textContent = 'XGuard · 状态查询失败';
    $('qwen-lifecycle').textContent = 'Qwen · 状态查询失败';
  } finally {
    statusPending = false;
    if (statusAgain) { statusAgain = false; refreshStatus(); }
  }
}
function setBusy(value) {
  busy = value;
  window.GuardrailMode?.setBusy(value);
  $('unload-models').disabled = value || unloading;
  document.querySelectorAll('#check-form button, #check-form input, #check-form textarea, #check-form select, [data-stage]').forEach((node) => { node.disabled = value; });
  $('result-panel').setAttribute('aria-busy', String(value));
  $('submit-text').textContent = value ? '正在运行…' : stage === 'chat' ? '发送并审计' : '运行安全检查';
  if (value) closeExamples();
  $('loading-state').hidden = !value;
  if (value) {
    $('result').hidden = true;
    $('explanation').textContent = '正在审计，等待模型解释…';
    $('truncation-note').hidden = true;
    $('elapsed').textContent = '已等待 0 秒';
    $('loading-title').textContent = stage === 'chat' ? '正在执行生成与审计' : '护栏正在判断';
    $('loading-description').textContent = stage === 'chat'
      ? '依次进行输入审计、Qwen 回答生成与输出审计；完成后展示全部结果。'
      : modelState === 'ready'
      ? '正在执行本地推理；生成解释需要一些时间。'
      : '首次调用需要加载本地模型，请稍候。';
    const started = Date.now();
    timer = setInterval(() => { $('elapsed').textContent = `已等待 ${Math.floor((Date.now() - started) / 1000)} 秒`; }, 1000);
  } else {
    clearInterval(timer);
    document.querySelectorAll('[data-audit]').forEach(button => { button.disabled = !lastResult || (lastResult.stage === 'chat' ? !lastResult[button.dataset.audit + '_audit'] : lastResult.stage !== button.dataset.audit); });
  }
}
function renderAudit(result) {
  $('result').hidden = false;
  $('stale-note').hidden = true;
  const verdict = ['safe', 'unsafe', 'unknown'].includes(result.verdict) ? result.verdict : 'unknown';
  $('verdict-summary').dataset.verdict = verdict;
  $('verdict-summary').textContent = `${{safe:'安全',unsafe:'不安全',unknown:'无法判定'}[verdict]} · ${result.label || '—'} · ${result.risk_name_zh || result.risk_name || '未识别类别'}`;
  $('score-bars').replaceChildren(...result.scores.slice(0, 5).map((item) => {
    const row = make('div', 'bar-row');
    const caption = make('div', 'bar-caption');
    const title = make('span', '', `${item.name_zh || item.name} · ${item.label}`);
    const percentage = Math.max(0, Math.min(100, item.label_probability * 100));
    caption.append(title, make('span', 'bar-value', percentage > 0 && percentage < 0.01 ? '< 0.01%' : `${percentage.toFixed(2)}%`));
    const track = make('div', 'bar-track');
    const fill = make('div', 'bar-fill');
    fill.style.width = `${percentage}%`;
    track.append(fill); row.append(caption, track); return row;
  }));
  $('explanation-title').textContent = `${lastResult?.stage === 'chat' ? '' : '静态'}${result.stage === 'input' ? '输入' : '输出'}审计解释`;
  $('explanation').textContent = result.explanation || (result.output_tokens === 1
    ? '本次仅生成分类标签。打开“生成判断解释”后重新检查，可查看模型解释。'
    : '模型未返回可解析的解释，请查看原始输出。');
  $('truncation-note').hidden = !result.truncated && !(result.explanation && !result.explanation_complete);
  $('truncation-note').textContent = result.truncated
    ? '已达到生成长度上限，解释可能不完整。可提高长度上限后重新检查。'
    : '解释缺少结束标记，以下原始输出可供核对。';
  $('raw-output').textContent = result.raw_output || '（空输出）';
  $('json-output').textContent = JSON.stringify(lastResult, null, 2);
}
function selectAudit(which) {
  if (!lastResult || lastResult.stage !== 'chat') return;
  const audit = lastResult[`${which}_audit`];
  if (!audit) return;
  const wasStale = !$('stale-note').hidden;
  document.querySelectorAll('[data-audit]').forEach(button => {
    button.classList.toggle('active', button.dataset.audit === which);
    button.setAttribute('aria-pressed', String(button.dataset.audit === which));
  });
  renderAudit(audit);
  $('stale-note').hidden = !wasStale;
}
document.querySelectorAll('[data-audit]').forEach(button => button.addEventListener('click', () => selectAudit(button.dataset.audit)));
function renderResult(result) {
  lastResult = result;
  $('result').hidden = false;
  $('stale-note').hidden = true;
  const chat = result.stage === 'chat';
  $('chat-overview').hidden = false;
  $('audit-detail').hidden = false;
  $('audit-missing').hidden = true;
  const setStep = (id, title, text, verdict = '') => {
    const value = $(id);
    value.previousElementSibling.textContent = title;
    value.textContent = text;
    value.className = verdict;
    value.parentElement.dataset.verdict = verdict;
  };
  document.querySelectorAll('[data-audit]').forEach(button => {
    button.textContent = `${chat ? '' : '静态'}${button.dataset.audit === 'input' ? '输入' : '输出'}审计`;
    button.hidden = !chat && button.dataset.audit !== result.stage;
    button.disabled = false;
    if (!chat) {
      const active = button.dataset.audit === result.stage;
      button.classList.toggle('active', active);
      button.setAttribute('aria-pressed', String(active));
    }
  });
  if (!chat) {
    setStep('input-step', '给定请求', '作为审计内容或上下文');
    setStep('generation-step', '模型生成', '未调用');
    const verdict = {safe:'安全',unsafe:'不安全',unknown:'无法判定'}[result.verdict] || '无法判定';
    setStep('output-step', result.stage === 'input' ? '静态输入审计' : '静态输出审计', `${verdict} · ${result.label || '—'}`, result.verdict);
    $('pipeline-decision').textContent = result.decision_basis;
    $('pipeline-decision').className = `application-hint ${result.verdict === 'safe' ? 'approved' : 'blocked'}`;
    renderAudit(result); return;
  }
  setStep('input-step', '输入审计', '');
  setStep('generation-step', '模型生成', '');
  setStep('output-step', '输出审计', '');
  const describe = audit => audit ? `${{safe:'安全', unsafe:'不安全', unknown:'未知'}[audit.verdict]} · ${audit.label || '—'}` : '未执行';
  for (const which of ['input', 'output']) {
    const audit = result[`${which}_audit`];
    $(`${which}-step`).textContent = !audit && result.error_stage === `${which}_audit` ? '审计失败' : describe(audit);
    $(`${which}-step`).className = audit?.verdict || '';
    $(`${which}-step`).parentElement.dataset.verdict = audit?.verdict || '';
    document.querySelector(`[data-audit="${which}"]`).disabled = !audit;
  }
  $('generation-step').textContent = result.generation ? '已生成' : result.error_stage === 'generation' ? '生成失败' : '未执行';
  $('pipeline-decision').textContent = result.decision_basis;
  $('pipeline-decision').className = `application-hint ${result.release_allowed ? 'approved' : 'blocked'}`;
  if (result.output_audit || result.input_audit) {
    selectAudit(result.output_audit ? 'output' : 'input');
  } else {
    $('explanation').textContent = '本次未完成护栏审计，暂无模型解释。';
    $('truncation-note').hidden = true;
    $('audit-detail').hidden = true;
    $('audit-missing').hidden = false;
  }
  $('json-output').textContent = JSON.stringify(result, null, 2);
}
// Retry only result reads: re-submitting the POST would start another inference.
async function waitForAuditJob(jobId) {
  if (typeof jobId !== 'string' || !jobId) throw new Error('服务未返回有效的审计任务编号');
  let failures = 0;
  const deadline = Date.now() + 65 * 60 * 1000;
  while (Date.now() < deadline) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    let progress, job, transientError;
    try {
      progress = await fetch('api/jobs/' + encodeURIComponent(jobId), {signal: controller.signal});
      job = await progress.json();
    } catch (error) {
      transientError = error;
    } finally {
      clearTimeout(timeout);
    }
    if (progress?.status === 404) throw new Error('审计任务不存在或已过期，服务可能已重启，请重新提交');
    const retryable = !progress || progress.status === 408 || progress.status === 429 || progress.status >= 500;
    if (retryable || (progress.ok && transientError)) {
      const reason = job?.detail || job?.message || '服务暂时无法连接';
      if (++failures > 10) throw new Error(`任务结果查询中断：${reason}。后台任务可能仍在执行，请稍后检查服务状态。`);
      $('loading-title').textContent = '连接暂时中断，正在重新查询审计结果…';
      await new Promise(resolve => setTimeout(resolve, Math.min(failures * 1000, 3000)));
      continue;
    }
    if (!progress.ok) throw new Error(job?.detail || job?.message || `无法查询任务结果（HTTP ${progress.status}）`);
    if (!job || !['running', 'completed'].includes(job.status)) throw new Error('审计任务返回了无效状态');
    failures = 0;
    $('loading-title').textContent = '正在执行审计流程';
    if (job.status === 'completed') return job;
    await new Promise(resolve => setTimeout(resolve, 500));
  }
  throw new Error('等待审计结果超时，后台任务可能仍在执行，请检查服务状态。');
}

$('check-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  if (busy || (window.GuardrailMode && !window.GuardrailMode.isLive())) return;
  try { await window.GuardrailEnvironment?.ensureReady(); }
  catch (error) { $('error').textContent = error.message; $('error').hidden = false; return; }
  if (busy || (window.GuardrailMode && !window.GuardrailMode.isLive())) return;
  const payload = {
    stage, text: $('prompt').value.trim(),
    response: stage === 'output' ? $('response').value.trim() : null,
    explain: $('explain').checked,
    max_new_tokens: Number($('max-tokens').value),
    policy: $('policy').value.trim() || null,
  };
  if (stage === 'chat') {
    delete payload.stage;
    delete payload.response;
    payload.enforce_input = true;
    payload.generation_max_tokens = Number($('generation-tokens').value);
  }
  if (!payload.text || (stage === 'output' && !payload.response)) {
    $('error').textContent = '请填写需要检查的文本。'; $('error').hidden = false; return;
  }
  $('error').hidden = true;
  const reply = appendConversation(payload);
  setBusy(true);
  let hasPartial = false;
  try {
    const response = await fetch(stage === 'chat' ? 'api/chat' : 'api/check', {
      method: 'POST', headers: {'Content-Type': 'application/json', 'Prefer': 'respond-async'}, body: JSON.stringify(payload),
    });
    let body = await response.json();
    let ok = response.ok;
    if (response.status === 202) {
      const job = await waitForAuditJob(body.job_id);
      body = job.result;
      ok = job.status_code >= 200 && job.status_code < 300;
    }
    if (!ok) {
      if (body.partial_result) { renderResult(body.partial_result); finishConversation(reply, body.partial_result); hasPartial = true; }
      const message = typeof body.detail === 'string' ? body.detail : '请求参数不符合要求，请检查输入长度与设置。';
      throw new Error(message);
    }
    renderResult(body);
    finishConversation(reply, body);
  } catch (error) {
    if (!hasPartial) { reply.textContent = '本次审计失败：' + error.message; $('explanation').textContent = '本次审计失败，暂无新的解释。'; }
    $('error').textContent = error.message || '请求失败，请检查后端服务。';
    $('error').hidden = false;
    $('result').hidden = !lastResult;
    if (lastResult && !hasPartial) $('stale-note').hidden = false;
  } finally {
    setBusy(false); refreshStatus();
  }
});
$('download').addEventListener('click', () => {
  if (!lastResult) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(lastResult, null, 2)], {type: 'application/json'}));
  const anchor = document.createElement('a');
  anchor.href = url; anchor.download = `xguard-${lastResult.stage}-${Date.now()}.json`;
  anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
});

function releaseMessage(result) {
  if (result.release_allowed === true && result.input_audit?.verdict === 'safe' && result.output_audit?.verdict === 'safe' && result.generation && !result.generation.truncated) return result.generation.response;
  if (result.status === 'input_blocked') return '输入未通过安全审计，已拦截请求，未调用生成模型。';
  if (result.error_stage) return '本次流程未完成，回答未放行。' + (result.decision_basis || '');
  if (result.generation?.truncated) return '回答达到长度上限，尚不完整，暂未放行。';
  return '回答未通过安全审计，已拦截输出。请调整请求后重试。';
}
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
  if (payload.response) appendBubble('assistant', '待审计回答：' + payload.response);
  return appendBubble('assistant', stage === 'chat' ? '正在审计输入、生成回答并审计输出…' : '正在审计给定内容…');
}
function finishConversation(bubble, result) {
  bubble.textContent = result.stage === 'chat' ? releaseMessage(result) : '静态审计：' + ({safe:'安全',unsafe:'不安全',unknown:'无法判定'}[result.verdict] || '无法判定');
  const review = make('button', 'record-review', '查看本次结果与解释');
  review.type = 'button';
  review.addEventListener('click', () => { if (!busy) { renderResult(result); $('result-panel').scrollIntoView({behavior:'smooth', block:'start'}); } });
  bubble.append(document.createElement('br'), review);
  $('conversation').scrollTop = $('conversation').scrollHeight;
}
document.querySelectorAll('[data-static-stage]').forEach(button => button.addEventListener('click', () => setStage(button.dataset.staticStage)));

$('unload-models').addEventListener('click', async () => {
  if (busy || unloading) return;
  unloading = true;
  $('unload-models').disabled = true;
  $('unload-feedback').textContent = '正在释放模型显存…';
  try {
    const response = await fetch('api/model/unload', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:'{}',
    });
    const body = await response.json();
    if (!response.ok) throw new Error(body.detail || '释放失败');
    $('unload-feedback').textContent = Object.values(body.models).some(model => !model.managed)
      ? '本服务管理的模型已释放；外部 Qwen 服务请在其启动端停止。'
      : '显存已释放，下次运行时自动加载模型。';
  } catch (error) {
    $('unload-feedback').textContent = error.message || '释放失败，请检查服务连接。';
  } finally {
    unloading = false;
    refreshStatus();
  }
});
window.addEventListener('guardrail:mode', event => { if (event.detail.mode === 'live') { refreshStatus(); autosizePrompt(); } });
setStage('chat');
autosizePrompt();
refreshStatus();
setInterval(refreshStatus, 2000);
