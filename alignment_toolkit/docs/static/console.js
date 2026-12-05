'use strict';

const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
let workflow = 'sft';
let hubModels = [];
let localModelsLoaded = false;
let job = {status: 'idle'};
let connected = false;
let pending = false;
let refreshing = false;
let requestVersion = 0;
let logOffset = 0;
let logJobId = null;
let visibleLogLines = [];
let progressLineIndexes = new Map();
let manualOutput = false;
let outputPreviewTimer;
let outputPreviewVersion = 0;
const datasets = {
  sft: {id: 'HuggingFaceH4/ultrachat_200k', split: 'train_sft', type: 'huggingface'},
  preference: {id: 'HuggingFaceH4/ultrafeedback_binarized', split: 'train_prefs', type: 'huggingface'},
  prompts: {id: 'HuggingFaceH4/ultrachat_200k', split: 'train_gen', type: 'huggingface'},
};

const labels = {idle: t("ui.not.started"), running: t("ui.training.281"), stopping: t("ui.stopping.282"), succeeded: t("ui.training.complete"), failed: t("ui.training.failed"), stopped: t("ui.stopped")};
const descriptions = {idle: t("ui.start.training.once.your.configuration.is.ready"), running: t("ui.receiving.training.logs"), stopping: t("ui.wait.for.the.training.process.to.exit.before.restarting"), succeeded: t("ui.training.process.exited.normally"), failed: t("ui.check.the.run.logs"), stopped: t("ui.training.can.be.started.again")};
function activeJob() { return ['running', 'stopping'].includes(job.status); }
function locked() { return pending || !connected || activeJob(); }
function errorMessage(message = '') {
  $('action-error').textContent = message;
  $('action-error').hidden = !message;
}
async function api(path, data) {
  const response = await apiFetch(path, data === undefined ? {} : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data),
  });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || `${t("ui.request.failed.http")}${response.status}`);
  return body;
}
function datasetRoles() {
  return workflow === 'sft' ? [['sft', t("ui.sft.instruction.dataset")]] : workflow === 'dpo'
    ? [['preference', t("ui.dpo.preference.dataset")]]
    : [['sft', t("ui.sft.instruction.dataset")], ['preference', t("ui.reward.model.preference.dataset")], ['prompts', t("ui.ppo.prompt.dataset")]];
}
function renderDatasets() {
  const roles = datasetRoles();
  $('dataset-fields').classList.toggle('multiple-datasets', roles.length > 1);
  $('dataset-fields').innerHTML = roles.map(([key, title]) => {
    const item = datasets[key];
    return `<div class="dataset-card"><h3>${title}</h3>
      <label class="field dataset-id"><span class="dataset-field-label">${t("ui.dataset.source")}</span><input aria-label="${t("ui.dataset.source")}" title="${esc(item.id)}" data-dataset="${key}" data-field="id" value="${esc(item.id)}" placeholder="${t("ui.hugging.face.id.or.local.json.path")}" required></label>
      <div class="dataset-fields">
        <label class="field"><span class="dataset-field-label">${t("ui.source")}</span><select aria-label="${t("ui.source")}" data-dataset="${key}" data-field="type"><option value="huggingface">Hugging Face</option><option value="json">${t("ui.local.json.jsonl")}</option></select></label>
        <label class="field"><span class="dataset-field-label">Split</span><input aria-label="Split" data-dataset="${key}" data-field="split" value="${esc(item.split)}" required></label>
      </div>
    </div>`;
  }).join('');
  document.querySelectorAll('[data-dataset][data-field="type"]').forEach(select => { select.value = datasets[select.dataset.dataset].type; });
}
function readDatasets() {
  return Object.fromEntries(datasetRoles().map(([key]) => {
    const item = datasets[key];
    return [key, {type: item.type, split: item.split.trim(), [item.type === 'json' ? 'path' : 'id']: item.id.trim()}];
  }));
}
function payload() {
  const data = {
    lang: lang(), workflow, model_source: $('model-source').value, model: $('model').value.trim(),
    revision: $('revision').value.trim(),
    gpus: [...document.querySelectorAll('#gpu-list input:checked')].map(input => Number(input.value)),
    output_root: $('output-root').value.trim(), output_auto: !manualOutput, epochs: Number($('epochs').value),
    batch_size: Number($('batch-size').value), learning_rate: Number($('learning-rate').value),
    max_length: Number($('max-length').value), gradient_accumulation_steps: Number($('gradient-accumulation').value),
    lora: $('lora').checked, datasets: readDatasets(),
  };
  if (data.lora) {
    data.lora_rank = Number($('lora-rank').value);
    data.lora_alpha = Number($('lora-alpha').value);
    data.lora_dropout = Number($('lora-dropout').value);
  }
  const methodFields = workflow === 'dpo'
    ? {beta: 'beta', max_prompt_length: 'max-prompt-length'}
    : workflow === 'rlhf' ? {
      ppo_episodes: 'ppo-episodes', response_length: 'response-length', ppo_epochs: 'ppo-epochs',
      ppo_minibatches: 'ppo-minibatches', ppo_kl: 'ppo-kl', ppo_gamma: 'ppo-gamma',
      ppo_lam: 'ppo-lam', ppo_vf: 'ppo-vf', ppo_clip: 'ppo-clip',
    } : {};
  for (const [key, id] of Object.entries(methodFields)) data[key] = Number($(id).value);
  return data;
}
function showPreview() {
  $('config-preview').textContent = JSON.stringify(payload(), null, 2);
  clearTimeout(outputPreviewTimer);
  const version = ++outputPreviewVersion;
  $('reset-output').hidden = !manualOutput;
  $('output-hint').textContent = '';
  if (manualOutput) return;
  if (!$('model').value.trim()) { $('output-root').value = ''; return; }
  outputPreviewTimer = setTimeout(async () => {
    try {
      const result = await api('api/train/paths', payload());
      if (version !== outputPreviewVersion || manualOutput) return;
      $('output-root').value = result.output_dir;
      $('config-preview').textContent = JSON.stringify(payload(), null, 2);
    } catch (error) {
      if (version !== outputPreviewVersion || manualOutput) return;
      $('output-root').value = '';
      $('output-hint').textContent = t("ui.complete.the.model.and.training.settings.to.generate.a.path") + error.message;
    }
  }, 250);
}
function renderControls() {
  const busy = locked();
  $('lora-settings').hidden = !$('lora').checked;
  $('lora-settings').disabled = busy || !$('lora').checked;
  $('start').disabled = busy;
  $('validate').disabled = busy;
  $('stop').disabled = pending || !connected || job.status !== 'running';
  $('start').textContent = job.status === 'running' ? t("ui.training") : t("ui.start.training");
  $('stop').textContent = job.status === 'stopping' ? t("ui.stopping") : t("ui.stop.training");
  for (const id of ['environment-fields', 'dataset-controls', 'common-fields', 'lora-fields', 'output-fields']) $(id).disabled = busy;
  document.querySelectorAll('[data-workflow]').forEach(button => { button.disabled = busy; });
  document.querySelectorAll('[data-method]').forEach(fieldset => { fieldset.disabled = busy || fieldset.dataset.method !== workflow; });
}
function setWorkflow(next) {
  workflow = next;
  document.querySelectorAll('[data-workflow]').forEach(button => {
    button.classList.toggle('active', button.dataset.workflow === workflow);
    button.setAttribute('aria-pressed', String(button.dataset.workflow === workflow));
  });
  document.querySelectorAll('[data-method]').forEach(group => { group.hidden = group.dataset.method !== workflow; });
  $('method-label').textContent = workflow === 'rlhf' ? 'RLHF / PPO' : workflow.toUpperCase();
  $('common-hint').hidden = workflow !== 'rlhf';
  renderDatasets();
  renderControls();
  showPreview();
}
async function loadGpus() {
  const selected = [...document.querySelectorAll('#gpu-list input:checked')].map(input => input.value);
  const hadInputs = !!document.querySelector('#gpu-list input');
  $('refresh-gpus').disabled = true;
  try {
    const gpus = await api('api/gpus');
    $('gpu-list').innerHTML = gpus.length ? gpus.map(gpu => {
      const checked = hadInputs ? selected.includes(String(gpu.index)) : false;
      return `<label class="gpu-card ${checked ? 'selected' : ''}"><input type="checkbox" value="${esc(gpu.index)}" ${checked ? 'checked' : ''}><span><b>GPU ${esc(gpu.index)} · ${esc(gpu.name)}</b><small>${t("ui.free")}${esc(gpu.memory_free_mb)}${t("ui.mib.utilization")}${esc(gpu.utilization_gpu)}%</small></span></label>`;
    }).join('') : `<p class="empty-state">${t("ui.no.nvidia.gpu.detected")}</p>`;
  } catch {
    $('gpu-list').textContent = t("ui.gpu.query.failed.check.nvidia.smi");
  } finally {
    $('refresh-gpus').disabled = false;
    showPreview();
  }
}
function renderJob() {
  const label = labels[job.status] || job.status;
  $('run-state').dataset.state = job.status;
  $('run-state').title = descriptions[job.status] || '';
  $('run-state').querySelector('strong').textContent = label;
  $('run-state').querySelector('small').textContent = descriptions[job.status] || '';
  $('header-status').textContent = connected ? `${t("ui.local.console")}${label}` : t("ui.connection.lost.retrying");
  $('header-status').hidden = connected;
  $('log-kicker').textContent = label;
  $('result-strip').className = `result-strip ${job.status}`;
  $('result-text').textContent = `${label}${job.return_code == null ? '' : `${t("ui.exit.code")}${job.return_code}`}`;
  $('job-id').textContent = job.id ? `${job.id} · ${(job.workflow || '').toUpperCase()} · GPU ${job.gpus?.join(', ') || t("ui.inherited.settings")}` : t("ui.no.job.yet");
  $('run-details').hidden = !job.id;
  $('result-job').textContent = job.id || '—';
  const elapsed = job.started_at ? Math.max(0, Math.floor((job.finished_at || Date.now() / 1000) - job.started_at)) : 0;
  $('result-duration').textContent = `${Math.floor(elapsed / 60)}${t("ui.min")}${elapsed % 60}${t("ui.sec")}`;
  $('result-config').textContent = job.config_path || '—';
  $('result-output').textContent = job.output_dir ? `${job.output_dir}${job.status === 'succeeded' ? '' : t("ui.planned.directory")}` : '—';
  renderControls();
}
async function refreshStatus() {
  if (pending || refreshing) return;
  refreshing = true;
  const version = requestVersion;
  try {
    const next = await api('api/train/status');
    // A start/stop request may have begun while the status request was in flight.
    if (pending || version !== requestVersion) return;
    job = next;
    connected = true;
    if (job.id !== logJobId) {
      logJobId = job.id;
      logOffset = 0;
      visibleLogLines = [];
      progressLineIndexes = new Map();
      $('log-output').textContent = job.id ? '' : t("ui.training.logs.will.appear.here.after.you.start.a.run");
    }
    renderJob();
    const response = await api(`api/train/logs?offset=${logOffset}`);
    if (pending || version !== requestVersion || response.job_id !== logJobId) return;
    if (response.lines?.length) {
      for (const line of response.lines) {
        if (line.startsWith('[stage ')) progressLineIndexes = new Map();
        if (!line.trim() || /^\s*\{['"]loss['"]\s*:/.test(line)) continue;
        const progress = line.match(/^\s*(?:(.+?):\s*)?\d{1,3}%\|/);
        const progressKey = progress ? (progress[1]?.trim() || '__tqdm__') : null;
        if (progressKey && progressLineIndexes.has(progressKey)) {
          visibleLogLines[progressLineIndexes.get(progressKey)] = line.trimStart();
        } else {
          if (progressKey) progressLineIndexes.set(progressKey, visibleLogLines.length);
          visibleLogLines.push(line);
        }
      }
      $('log-output').textContent = `${visibleLogLines.join('\n')}\n`;
      $('log-output').scrollTop = $('log-output').scrollHeight;
    }
    logOffset = response.next_offset;
  } catch {
    if (version !== requestVersion) return;
    connected = false;
    renderJob();
  } finally { refreshing = false; }
}
async function perform(action) {
  if (pending || !connected || (action === 'stop' ? job.status !== 'running' : activeJob())) return;
  if (action !== 'stop' && !$('config-form').checkValidity()) {
    const invalid = $('config-form').querySelector('input:invalid, select:invalid');
    const collapsed = invalid?.closest('details');
    if (collapsed) collapsed.open = true;
    $('config-form').reportValidity();
    return;
  }
  pending = true;
  requestVersion += 1;
  renderControls();
  errorMessage();
  $('action-message').textContent = {start: t("ui.starting.training"), stop: t("ui.requesting.stop"), validate: t("ui.validating.configuration")}[action];
  try {
    const result = await api(`api/train/${action}`, action === 'stop' ? {} : payload());
    if (action === 'validate') {
      $('action-message').textContent = `${t("ui.configuration.valid")}${result.stages.length}${t("ui.stage.s")}`;
    } else {
      job = result;
      $('action-message').textContent = '';
      if (job.id !== logJobId) {
        logJobId = job.id;
        logOffset = 0;
        visibleLogLines = [];
        progressLineIndexes = new Map();
        $('log-output').textContent = '';
      }
      renderJob();
    }
  } catch (error) {
    errorMessage(error.message);
    $('action-message').textContent = '';
    // A lost HTTP response does not prove the process failed to start or stop.
    connected = false;
  } finally {
    pending = false;
    renderJob();
    await refreshStatus();
  }
}
document.querySelectorAll('[data-workflow]').forEach(button => button.addEventListener('click', () => {
  if (!locked()) setWorkflow(button.dataset.workflow);
}));
$('config-form').addEventListener('submit', event => event.preventDefault());
function onConfigChange(event) {
  const {dataset, field} = event.target.dataset;
  if (dataset && field) datasets[dataset][field] = event.target.value;
  const gpu = event.target.closest('.gpu-card');
  if (gpu) gpu.classList.toggle('selected', event.target.checked);
  if (event.target.id === 'lora') renderControls();
  if (event.target.id === 'model-source') syncLocalModelSource();
  if (event.target.id === 'output-root') manualOutput = !!event.target.value.trim();
  $('action-message').textContent = '';
  showPreview();
}
$('config-form').addEventListener('input', onConfigChange);
$('config-form').addEventListener('change', onConfigChange);
function renderModelOptions(models) {
  const box = $('model-options');
  const toggle = $('model-options-toggle');
  if (!box || !toggle) return;
  const local = $('model-source').value === 'local';
  box.replaceChildren();
  box.hidden = true;
  toggle.hidden = !local || !models?.length;
  toggle.setAttribute('aria-expanded', 'false');
  if (!local || !models?.length) return;
  for (const item of models || []) {
    const option = document.createElement('button');
    option.type = 'button';
    option.className = 'model-option';
    option.innerHTML = `<strong>${esc(item.name)}</strong><span>${esc(item.path)}</span>`;
    option.addEventListener('click', () => {
      $('model').value = item.path;
      box.hidden = true;
      toggle.setAttribute('aria-expanded', 'false');
      showPreview();
    });
    box.append(option);
  }
}
function overviewModel() {
  try {
    const value = JSON.parse(localStorage.getItem('hub.common.v1') || 'null');
    if (value?.model?.source === 'local_path' && value.model.path) return value.model.path.trim();
  } catch { /* ignore malformed shared state */ }
  return '';
}
async function loadLocalModels() {
  if (localModelsLoaded) return;
  const paths = ['../../api/models/local', '/api/models/local', 'api/models/local'];
  for (const path of paths) {
    try {
      const response = await apiFetch(path, {cache: 'no-store'});
      if (!response.ok) continue;
      const value = await response.json();
      if (Array.isArray(value)) { hubModels = value; localModelsLoaded = true; return; }
    } catch { /* try the next same-origin route */ }
  }
}
async function syncLocalModelSource() {
  const local = $('model-source').value === 'local';
  $('revision-field').hidden = local;
  $('revision').disabled = local;
  $('model-label').textContent = local ? t("ui.local.checkpoint.enter.a.path.or.select.from.the.overview") : t("ui.model.path.or.id");
  $('model').placeholder = local ? '/data3/trustllm/models/Qwen2.5-7B-Instruct' : t("ui.path.to.model.or.org.model");
  if (!local) { renderModelOptions([]); return; }
  const inherited = overviewModel();
  if (inherited) $('model').value = inherited;
  renderModelOptions(hubModels);
  await loadLocalModels();
  renderModelOptions(hubModels);
  showPreview();
}
try {
  $('environment-panel').open = localStorage.getItem('alignment.environment.collapsed.v1') !== 'true';
} catch { /* Storage is optional. */ }
$('environment-panel').addEventListener('toggle', () => {
  try { localStorage.setItem('alignment.environment.collapsed.v1', String(!$('environment-panel').open)); } catch {}
});
$('reset-output').addEventListener('click', () => { manualOutput = false; showPreview(); });
$('refresh-gpus').addEventListener('click', loadGpus);
$('model-options-toggle').addEventListener('click', () => {
  const box = $('model-options');
  const toggle = $('model-options-toggle');
  if (!box.childElementCount) return;
  box.hidden = !box.hidden;
  toggle.setAttribute('aria-expanded', String(!box.hidden));
});
$('model-options').addEventListener('click', event => event.stopPropagation());
$('model-options-toggle').addEventListener('click', event => event.stopPropagation());
for (const action of ['validate', 'start', 'stop']) $(action).addEventListener('click', () => perform(action));
$('clear-log').addEventListener('click', () => {
  visibleLogLines = [];
  progressLineIndexes = new Map();
  $('log-output').textContent = '';
});
$('copy-config').addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText($('config-preview').textContent);
    $('action-message').textContent = t("ui.current.configuration.copied");
  } catch { errorMessage(t("ui.copy.failed.copy.the.configuration.manually.from.the.preview")); }
});
async function poll() {
  await refreshStatus();
  setTimeout(poll, 1200);
}
async function initialize() {
  setWorkflow('sft');
  try {
    const health = await api('api/health');
    const source = health.hub_model_source || (/^(\/|~|\.)/.test(health.hub_model || '') ? 'local' : 'huggingface');
    if (health.hub_model && source === 'local') $('model').value = health.hub_model;
    hubModels = health.hub_models || [];
  } catch { /* Status polling will report the connection error and retry. */ }
  await syncLocalModelSource();
  showPreview();
  loadGpus();
  poll();
}
initialize();
