/* DataMark 数据集水印实验台 —— 逻辑移植自 toolkit/toolkit.html，仅改用相对路径 API
 * （独立部署与 hub /proxy/datamark/ 代理路径下都成立）。 */
const S = { meta: null, method: null, preset: 'strong', job: null, timer: null, ready: false, loading: false, running: false,
  submitting: false, drafts: {}, history: [], view: 0, pollVersion: 0, reportFor: null, failures: 0, modelStatusVersion: 0,
  logFollow: true, logHasContent: false, datasets: [], datasetId: 'builtin', datasetBusy: false,
  stream: null, streamJob: null, streamOffset: 0, streamText: '', streamOpen: false, streamRetry: null,
  streamComplete: false, reportPending: null, semanticTimer: null, semanticVersion: 0,
  semanticKey: '', semanticStatus: 'idle', semanticError: '' };
const $id = (id) => document.getElementById(id);
const esc = (s) => String(s === undefined || s === null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const fmtP = (p) => (p === null || p === undefined) ? '—' : (p < 0.001 ? Number(p).toExponential(1) : String(Number(p.toFixed(4))));
const liveLocalization = typeof DM === 'undefined' ? null : DM;
const liveText = (zh, en) => liveLocalization?.t(zh, en) ?? zh;
const liveLabel = value => liveLocalization?.localize(value) ?? value;
const liveFetch = (url, options) => liveLocalization ? liveLocalization.fetch(url, options) : fetch(url, options);
const liveUrl = url => liveLocalization?.en ? url + (url.includes('?') ? '&' : '?') + 'lang=en' : url;
const liveMethodName = (id, fallback) => liveLocalization?.methodName(id, fallback) ?? fallback;

const LABELS = {
  repeats: [liveText('trap 重复次数', 'Trap repetitions'), liveText('同一 trap 在文档中重复出现的次数', 'How many times the same trap appears in a document')],
  trap_tokens: [liveText('trap 长度（token）', 'Trap length (tokens)'), liveText('生成的 trap 序列 token 数', 'Number of generated tokens in each trap')],
  delta: [liveText('KGW δ', 'KGW δ'), liveText('绿名单 logit 加成，越大水印越强', 'Logit boost for green-list tokens. Higher values make the watermark stronger.')],
  private_versions: [liveText('私藏改写数量', 'Private versions'), liveText('每篇原文独立生成的私藏对照版本数', 'Independent private versions per original document')],
  max_new_tokens: [liveText('生成长度', 'Generation length'), liveText('改写 / 水印文本的最大 token 数', 'Maximum tokens for rewritten or watermarked text')],
  gamma: [liveText('green 比例 γ', 'Green-list fraction γ'), liveText('KGW 绿名单比例', 'Fraction of the vocabulary on the KGW green list')],
  window_k: [liveText('窗口 k', 'Window k'), liveText('KGW 上下文窗口长度', 'KGW context window length')],
  n_entities: [liveText('虚构实体数', 'Fictitious entities'), liveText('语义知识型的实体数量', 'Number of entities in Fictitious Knowledge')],
  n_attributes: [liveText('每个实体属性数', 'Attributes per entity'), liveText('每个实体的属性数量', 'Number of attributes per entity')],
  detect_max_input_tokens: [liveText('检测输入 token 预算', 'Detection token budget'), liveText('reading 阶段最多读取的输入 token 数', 'Maximum input tokens for reading-based detection')],
  n_verify_docs: [liveText('每组验证题数', 'Verification questions per group'), liveText('独立于训练组合的触发题与参考题数量', 'Held-out trigger and reference questions per group')],
};
const SHARED = [
  { key: 'fraction', label: liveText('带水印比例 ρ', 'Watermark fraction ρ'), hint: liveText('0–1；0 表示负对照', '0–1. Use 0 for the negative control.'), step: 0.05, min: 0, max: 1 },
  { key: 'seed', label: liveText('随机种子', 'Random seed'), hint: liveText('同一配置 + 同一种子可复现', 'Use the same configuration and seed to reproduce the run'), step: 1, min: 0 },
  { key: 'alpha', label: liveText('显著性水平 α', 'Significance level α'), step: 'any', min: 0, max: 1 },
];
const TRAINING = [
  { key: 'batch_size', label: liveText('每批样本数（batch size）', 'Batch size'), step: 1, min: 1, fallback: 2 },
  { key: 'grad_accum', label: liveText('梯度累积步数', 'Gradient accumulation steps'), step: 1, min: 1, fallback: 2 },
  { key: 'max_length', label: liveText('最大序列长度（token）', 'Maximum sequence length (tokens)'), step: 1, min: 2, fallback: 384 },
  { key: 'epochs', label: liveText('训练轮数', 'Epochs'), step: 1, min: 1, fallback: 3 },
  { key: 'lr', label: liveText('学习率', 'Learning rate'), step: 'any', min: 0, fallback: 0.0001 },
];
const PRESETS = {
  strong: { fraction: 0.5, overrides: {} },
  weak: {
    fraction: 0.1,
    overrides: { repeats: 1, delta: 0.8 },
    training: { epochs: 3 },
  },
  clean: { fraction: 0.0, overrides: {} },
};

function metaLoad() {
  if ($id('live-app').hidden || S.ready || S.loading) return;
  S.loading = true;
  updateRunGate();
  liveFetch('api/meta').then(async r => {
    const meta = await r.json();
    if (!r.ok || meta.error || !Object.keys(meta.methods || {}).length) throw new Error(meta.error || liveText('无法读取方法配置', 'Could not load the method configuration'));
    S.meta = meta;
    S.ready = true;
    S.method = Object.hasOwn(meta.methods, 'canary_memory') ? 'canary_memory' : Object.keys(meta.methods)[0];
    renderMethods(); renderEnv(); renderDataset(); renderRuntime(); applyPreset(S.preset);
    refreshModelStatus(); refreshDevices(); loadDatasets();
    S.loading = false;
    updateRunGate();
    loadHistory(true);
  }).catch(err => {
    S.loading = false;
    $id('env-info').innerHTML = '<b class="err">' + esc(liveText('配置读取失败：', 'Could not load configuration: ')) + '</b>' + esc(err.message);
    $id('run-hint').textContent = liveText('配置尚未就绪；请检查服务后重新切入实时模式。', 'Configuration is unavailable. Check the service, then return to Live mode.');
    $id('run-btn').disabled = true;
  });
}

function renderDataset() {
  $id('dataset-downloads').innerHTML = '<a href="' + esc(liveUrl('api/datasets/' + encodeURIComponent(S.datasetId) + '/download?kind=protected')) + '" download>' +
    esc(liveText('下载受保护文本', 'Download protected texts')) + '</a>';
  updateRewriteLength();
}

function updateRewriteLength() {
  const englishLimit = { version_pair: 640, token_statistics: 1024 }[S.method];
  const input = $id('f-max_new_tokens');
  if (!englishLimit || !input) return;
  const english = S.datasets.some(data => data.id === S.datasetId && data.language === 'en');
  const limit = english ? englishLimit : S.meta.methods[S.method].defaults?.max_new_tokens;
  if (limit === undefined) return;
  input.placeholder = String(limit);
  if (input.value !== input.getAttribute('value')) return;
  const value = english || S.method === 'token_statistics' ? String(limit) : '';
  input.value = value;
  input.setAttribute('value', value);
}

function renderDatasetOptions() {
  $id('dataset-select').innerHTML = S.datasets.map(data => '<option value="' + esc(data.id) + '"' + (data.id === S.datasetId ? ' selected' : '') + '>' + esc(DM.datasetName(data.id, data.name)) + '</option>').join('');
  renderDataset(); scheduleSemanticPreview(); updateRunGate();
}

async function loadDatasets() {
  try {
    const data = await requestJson('api/datasets');
    S.datasets = data.datasets || [];
    if (DM.en && S.datasetId === 'builtin' && S.datasets.some(item => item.id === DM.englishDataset)) S.datasetId = DM.englishDataset;
    else if (!S.datasets.some(item => item.id === S.datasetId)) S.datasetId = data.default_id || S.datasets[0]?.id || 'builtin';
    renderDatasetOptions();
  } catch (err) { $id('dataset-message').textContent = liveText('数据集列表暂时无法读取：', 'Could not load datasets: ') + err.message; }
}

function toggleDatasetForm() {
  const form = $id('dataset-import-form'), button = $id('dataset-import-toggle');
  form.hidden = !form.hidden;
  button.setAttribute('aria-expanded', String(!form.hidden));
}

async function createDataset() {
  if (S.datasetBusy) return;
  const button = $id('dataset-import-btn');
  S.datasetBusy = true; button.disabled = true;
  $id('dataset-message').textContent = liveText('正在导入…', 'Importing…');
  try {
    const protectedFile = $id('dataset-protected-file').files?.[0];
    if (!protectedFile) throw new Error(liveText('请选择受保护文本 JSONL 文件。', 'Select a JSONL file containing the protected texts.'));
    if (protectedFile.size > 10 * 1024 * 1024) throw new Error(liveText('文件不能超过 10 MiB。', 'The file must be 10 MiB or smaller.'));
    const readUtf8 = async file => {
      if (!file.arrayBuffer) return file.text();
      try { return new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer()); }
      catch (_) { throw new Error(liveText('文件必须使用有效的 UTF-8 编码。', 'The file must use valid UTF-8 encoding.')); }
    };
    const protectedJsonl = await readUtf8(protectedFile);
    const body = { name: $id('dataset-import-name').value.trim(), protected_jsonl: protectedJsonl };
    if (S.meta.paths?.dataset_upload_dir) body.target_dir = $id('dataset-target-dir').value.trim();
    const dataset = await requestJson('api/datasets/import', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    S.datasets = [...S.datasets.filter(item => item.id !== dataset.id), dataset]; S.datasetId = dataset.id;
    renderDatasetOptions();
    $id('dataset-message').textContent = dataset.target_dir
      ? liveText(`已导入到 ${dataset.target_dir}`, `Imported to ${dataset.target_dir}`) : '';
    $id('dataset-import-form').hidden = true;
    $id('dataset-import-toggle').setAttribute('aria-expanded', 'false');
  } catch (err) { $id('dataset-message').textContent = liveText('导入失败：', 'Import failed: ') + err.message; }
  finally { S.datasetBusy = false; button.disabled = false; updateRunGate(); }
}

function renderMethods() {
  DataMarkMethodPicker.render($id('methods'), {
    label: liveText('水印方法', 'Watermark method'), selected: S.method, countHost: $id('method-count'),
    items: Object.entries(S.meta.methods).map(([id, m]) => ({ id, name: liveMethodName(id, m.family),
      access: m.access })),
    onChange(id) {
      saveDraft();
      S.method = id; S.preset = S.drafts[id]?.preset || S.preset;
      for (const chip of document.querySelectorAll('#presets .chip-btn')) {
        chip.classList.toggle('on', chip.dataset.preset === S.preset);
        chip.setAttribute('aria-pressed', String(chip.dataset.preset === S.preset));
      }
      renderMethods(); renderDataset(); renderFields(); syncFinetuneForMethod(); updateRunGate();
    },
  });
}

function renderEnv() {
  const rt = S.meta.runtime || {};
  const model = rt.model || {};
  const current = id => $id(id) ? $id(id).value : null;
  const path = $id('e-model-select').disabled ? model.name : selectedModelPath();
  const name = path ? modelName(path) : liveText('未配置模型', 'Model not configured');
  $id('env-info').innerHTML = esc(liveText('模型 ', 'Model ')) + '<b>' + esc(name) + '</b><br/>' +
    esc(liveText('设备 ', 'Device ')) + '<b>' + esc(current('e-device') || model.device || '—') +
    '</b> · ' + esc(current('e-dtype') || model.dtype || '—');
}

async function refreshModelStatus() {
  const ticket = ++S.modelStatusVersion;
  try {
    const state = await requestJson('api/model/status');
    if (ticket !== S.modelStatusVersion) return;
    $id('model-state').textContent = state.worker_running ? liveText('模型状态：实验中', 'Model status: Experiment running') : liveText('模型状态：未加载', 'Model status: Not loaded');
  } catch (_) {
    if (ticket === S.modelStatusVersion) $id('model-state').textContent = liveText('模型状态：暂时无法读取', 'Model status unavailable');
  }
}

function textField(id, label, value, hint, cls) {
  return '<div class="field ' + (cls || '') + '"><label for="' + id + '">' + esc(label) + '</label>' +
    '<input id="' + id + '" type="text" value="' + esc(value === undefined || value === null ? '' : value) + '"/>' +
    '</div>';
}

function selectOptions(value, options) {
  return options.map((o) => {
    const [v, text] = Array.isArray(o) ? o : [o, o];
    return '<option value="' + esc(v) + '"' + (v === value ? ' selected' : '') + '>' + esc(text) + '</option>';
  }).join('');
}

function selectField(id, label, value, options) {
  return '<div class="field"><label for="' + id + '">' + esc(label) + '</label>' +
    '<select id="' + id + '">' + selectOptions(value, options) + '</select></div>';
}

function checkField(id, label, checked, hint) {
  return '<div class="field check"><input id="' + id + '" type="checkbox"' + (checked ? ' checked' : '') + '/>' +
    '<label for="' + id + '">' + esc(label) + '</label>' +
    '</div>';
}

function renderRuntime() {
  const rt = S.meta.runtime;
  if (!rt) return;
  for (const [id, key, hint] of [['output-dir', 'output_dir', 'output-path-hint'], ['dataset-target-dir', 'dataset_upload_dir', 'upload-path-hint']]) {
    const field = $id(id);
    const fallback = S.meta.paths?.[key];
    field.readOnly = !fallback;
    if (fallback) { field.value = fallback; field.placeholder = fallback; }
    $id(hint).textContent = fallback
      ? liveText('填写项目相对路径，可在默认目录下添加子目录。', 'Enter a project-relative path, optionally with a subdirectory under the default.')
      : liveText('当前服务使用默认目录。', 'This server uses the default directory.');
  }
  const model = rt.model || {};
  const picker = $id('e-model-select');
  const modelOptions = S.meta.model_options ?? JSON.parse($id('deployed-model-options').textContent);
  const isLocal = name => /^(?:[~/]|[A-Za-z]:[\\/])/.test(name || '');
  const options = modelOptions.filter(({ name }) => isLocal(name)).map(({ name, label }) => [name, label]);
  if (isLocal(model.name) && !options.some(([name]) => name === model.name)) options.unshift([model.name, modelName(model.name)]);
  const localSource = ['local', liveText('本地模型', 'Local checkpoint')];
  const hfSource = ['hf', 'Hugging Face'];
  const source = $id('e-model-source');
  source.innerHTML = selectOptions(model.name && !isLocal(model.name) ? 'hf' : 'local', [localSource, hfSource]);
  source.disabled = false;
  $id('e-model-local-label').textContent = liveText('本地模型路径', 'Local model path');
  picker.innerHTML = selectOptions(isLocal(model.name) ? model.name : options[0]?.[0],
    [...options, ['', liveText('自定义本地路径', 'Custom local path')]]);
  picker.disabled = false;
  $id('e-model-hf').value = isLocal(model.name) ? '' : (model.name || '');
  $id('e-rewrite-source').innerHTML = selectOptions('follow', [['follow', liveText('跟随学生模型', 'Use the student model')], localSource, hfSource]);
  $id('e-rewrite-local-label').textContent = liveText('本地模型路径', 'Local model path');
  $id('e-rewrite-select').innerHTML = selectOptions(options[0]?.[0], [...options, ['__custom__', liveText('自定义本地路径', 'Custom local path')]]);
  restoreModelSelection();
  for (const id of modelSelectionFields) {
    $id(id).addEventListener('change', () => { renderModelSources(); saveModelSelection(); });
  }
  $id('env-python-fields').innerHTML =
    textField('e-python', liveText('Python 解释器', 'Python interpreter'), rt.python, liveText('默认使用本章部署环境；通常无需修改', 'Defaults to the deployed Python environment')) +
    textField('e-pythonpath', liveText('PYTHONPATH 覆盖层', 'PYTHONPATH override'), rt.pythonpath, liveText('通常留空；仅在明确需要覆盖依赖时填写', 'Set only when overriding dependencies')) +
    textField('e-cuda', 'CUDA_VISIBLE_DEVICES', rt.cuda_visible_devices, liveText('留空则继承服务进程', 'Leave blank to inherit the service setting')) +
    textField('e-hfhome', 'HF_HOME', rt.hf_home, liveText('缓存目录', 'Cache directory'));
  $id('env-model-fields').innerHTML =
    selectField('e-device', liveText('设备', 'Device'), model.device || 'auto', [['auto', liveText('自动选择最空闲 GPU', 'Auto-select the GPU with the most free memory')], ...Array.from({ length: 8 }, (_, i) => ['cuda:' + i, 'GPU ' + i]), ['cpu', 'CPU']]) +
    selectField('e-dtype', liveText('数据类型', 'Data type'), model.dtype, ['bfloat16', 'float16', 'float32']) +
    checkField('e-chat', liveText('使用 chat 模板', 'Use chat template'), model.use_chat_template);
  $id('finetune-fields').innerHTML =
    selectField('e-finetune', liveText('微调方式', 'Fine-tuning method'), model.finetune, [['lora', 'LoRA'], ['full', liveText('全参数', 'Full-parameter')]]) +
    textField('e-lora-r', 'LoRA r', model.lora_r, liveText('仅 LoRA 生效', 'Applies to LoRA')) +
    textField('e-lora-alpha', 'LoRA alpha', model.lora_alpha, liveText('仅 LoRA 生效', 'Applies to LoRA')) +
    checkField('e-gc', liveText('梯度检查点', 'Gradient checkpointing'), model.gradient_checkpointing);
  $id('e-finetune').addEventListener('change', toggleLora);
  $id('e-cuda').addEventListener('change', refreshDevices);
  toggleLora();
  renderModelSources();
}

function selectedModelPath() {
  return $id('e-model-source').value === 'hf' ? $id('e-model-hf').value.trim()
    : $id('e-model-select').value || $id('e-model').value.trim();
}

function selectedRewriteModelPath() {
  const source = $id('e-rewrite-source').value;
  if (source === 'follow') return selectedModelPath();
  if (source === 'hf') return $id('e-rewrite-hf').value.trim();
  const selected = $id('e-rewrite-select').value;
  return selected === '__custom__' ? $id('e-rewrite-model').value.trim() : selected;
}

const modelSelectionFields = ['e-model-source', 'e-model-select', 'e-model', 'e-model-hf',
  'e-rewrite-source', 'e-rewrite-select', 'e-rewrite-model', 'e-rewrite-hf'];
const modelSelectionKey = 'datamark.model-selection.v1';
const modelReset = (() => {
  try { return new URLSearchParams(window.location.search).get('reset') === '1'; }
  catch (_) { return false; }
})();
function restoreModelSelection() {
  try {
    if (modelReset) { localStorage.removeItem(modelSelectionKey); return; }
    const saved = JSON.parse(localStorage.getItem(modelSelectionKey) || 'null');
    if (!saved || !S.meta.started_at || saved.started_at !== S.meta.started_at) return;
    for (const id of modelSelectionFields) if (typeof saved.values[id] === 'string') {
      const field = $id(id);
      if (field.tagName !== 'SELECT' || [...field.options].some(option => option.value === saved.values[id]))
        field.value = saved.values[id];
    }
  } catch (_) { /* Model settings are still usable when browser storage is unavailable. */ }
}
function saveModelSelection() {
  try {
    const values = Object.fromEntries(modelSelectionFields.map(id => [id, $id(id).value]));
    localStorage.setItem(modelSelectionKey, JSON.stringify({ started_at: S.meta.started_at, values }));
  } catch (_) { /* Browser storage is optional. */ }
}
const hintVersions = {};
async function refreshSnapshotHint(prefix, repo, active) {
  const ticket = (hintVersions[prefix] || 0) + 1;
  hintVersions[prefix] = ticket;
  const hint = $id(prefix + '-hint');
  hint.hidden = !active;
  if (!active) return;
  hint.textContent = liveText('已有完整本地权重时直接使用，否则首次运行下载至 models/<org>/<name>。', 'Existing complete local weights are reused. Otherwise, the first run downloads to models/<org>/<name>.');
  if (!/^[\w.-]+\/[\w.-]+$/.test(repo)) return;
  try {
    const info = await requestJson('api/models/resolve?repo=' + encodeURIComponent(repo));
    if (hintVersions[prefix] !== ticket) return;
    if (info.local) hint.textContent = liveText('本地已有：', 'Available locally: ') + info.path;
    else if (info.target) hint.textContent = liveText('首次运行时下载至：', 'First run downloads to: ') + info.target;
  } catch (_) { /* Keep the source explanation when the lookup is unavailable. */ }
}

function renderModelSources() {
  const source = $id('e-model-source').value;
  const local = source !== 'hf';
  $id('env-local-model').hidden = !local;
  $id('env-custom-model').hidden = !local || Boolean($id('e-model-select').value);
  $id('env-hf-model').hidden = local;
  refreshSnapshotHint('e-model', local ? '' : selectedModelPath(), true);
  updateRadioRuntime();
  updateModelSummary();
}

function updateRadioRuntime() {
  const reading = S.method === 'token_statistics';
  $id('student-model-label').textContent = reading ? liveText('学生模型来源', 'Student model source') : liveText('模型来源', 'Model source');
  $id('rewrite-model-field').hidden = !reading;
  const source = $id('e-rewrite-source').value;
  $id('env-rewrite-local').hidden = !reading || source !== 'local';
  $id('env-rewrite-custom').hidden = !reading || source !== 'local' || $id('e-rewrite-select').value !== '__custom__';
  $id('env-rewrite-hf').hidden = !reading || source !== 'hf';
  refreshSnapshotHint('e-rewrite', source === 'hf' ? selectedRewriteModelPath() : '', reading && source !== 'follow');
}

async function refreshDevices() {
  if (!$id('e-device')) return;
  try {
    const visibility = $id('e-cuda')?.value.trim();
    const data = await requestJson('api/devices' + (visibility ? '?cuda_visible_devices=' + encodeURIComponent(visibility) : ''));
    const selected = $id('e-device').value || 'auto';
    const devices = data.gpus || [];
    const options = [['auto', liveText('自动选择最空闲 GPU', 'Auto-select the GPU with the most free memory') + (data.auto_device ? ' · ' + data.auto_device : '')], ...devices.map(gpu => [gpu.device || 'cuda:' + gpu.index, 'GPU ' + gpu.index + liveText(' · 空闲 ', ' · Free ') + number(Number(gpu.memory_free_mb) / 1024, 1) + ' GiB']), ['cpu', 'CPU']];
    if (!options.some(([value]) => value === selected)) options.splice(1, 0, [selected, selected]);
    $id('e-device').innerHTML = selectOptions(selected, options);
    updateModelSummary();
  } catch (_) { /* Explicit devices and the default auto remain available when telemetry is unavailable. */ }
}

function updateModelSummary() {
  if (!$id('e-device')) return;
  renderEnv();
}

function toggleLora() {
  const lora = $id('e-finetune').value === 'lora';
  for (const id of ['e-lora-r', 'e-lora-alpha']) {
    const el = $id(id);
    if (el) el.closest('.field').style.display = lora ? '' : 'none';
  }
}

function syncFinetuneForMethod() {
  if (!$id('e-finetune') || !S.method) return;
  const want = S.method === 'token_statistics' ? 'full' : 'lora';
  if ($id('e-finetune').value !== want) {
    $id('e-finetune').value = want;
    toggleLora();
  }
  updateModelSummary();
}

function fieldHtml(spec, value, opts = {}) {
  const step = opts.step !== undefined ? opts.step : 'any';
  const filled = opts.filled !== false;
  return '<div class="field"><label for="f-' + spec.key + '">' + esc(spec.label) + '</label>' +
    '<input id="f-' + spec.key + '" data-key="' + spec.key + '" type="number" step="' + step + '"' +
    (opts.min !== undefined ? ' min="' + opts.min + '"' : '') +
    (opts.max !== undefined ? ' max="' + opts.max + '"' : '') +
    (opts.required ? ' required' : '') +
    ' placeholder="' + esc(value) + '" value="' + (filled ? esc(value) : '') + '"/>' +
    '</div>';
}

function renderFields() {
  updateRadioRuntime();
  const m = S.meta.methods[S.method];
  if (!m) {
    $id('shared-fields').innerHTML = '';
    $id('training-fields').innerHTML = '';
    $id('method-fields').innerHTML = '<p class="empty">' + esc(liveText('选择方法后显示参数。', 'Select a method to see its settings.')) + '</p>';
    return;
  }
  const preset = PRESETS[S.preset];
  $id('shared-fields').innerHTML = SHARED.map((s) =>
    fieldHtml(s.key === 'fraction' && S.method === 'trigger_behavior' ? { ...s, label: liveText('辅助样本比例 ρ', 'Auxiliary sample fraction ρ') } : s,
      s.key === 'fraction' ? preset.fraction : s.key === 'alpha' ? (m.default_alpha ?? (S.method === 'trigger_behavior' ? 1e-8 : 0.01)) : ((S.meta.runtime || {}).seed !== undefined ? S.meta.runtime.seed : 42),
      { step: s.step, min: s.min, max: s.max, required: true })).join('');
  const keys = m.allowed.filter((k) => LABELS[k]);
  const defaults = m.defaults || {};
  $id('training-fields').innerHTML = TRAINING.map(spec => {
    const override = S.method === 'token_statistics' ? undefined : preset.training?.[spec.key];
    const value = override ?? m.training_defaults?.[spec.key] ?? defaults[spec.key] ?? spec.fallback;
    return fieldHtml(spec, value, { step: spec.step, min: spec.min, required: true });
  }).join('');
  $id('method-fields').innerHTML = keys.map((k) => {
    const spec = { key: k, label: S.method === 'token_statistics' && k === 'max_new_tokens' ? liveText('单条改写 token 上限', 'Maximum tokens per rewrite') : LABELS[k][0], hint: LABELS[k][1] };
    const override = S.method === 'token_statistics' ? undefined : preset.overrides[k];
    const value = override !== undefined ? override : (defaults[k] !== undefined ? defaults[k] : 1);
    const limits = m.limits?.[k];
    const radioLimits = S.method === 'token_statistics' ? {
      detect_max_input_tokens: { step: 1, min: 1 }, max_new_tokens: { step: 1, min: 1 },
      window_k: { step: 1, min: 1 }, gamma: { step: 'any', min: .000001, max: .999999 },
      delta: { step: 'any', min: .000001 },
    }[k] : null;
    const options = limits || radioLimits
      ? { ...(limits || radioLimits), filled: true, required: true }
      : k === 'private_versions'
      ? { filled: true, step: 1, min: 1, required: true }
      : { filled: override !== undefined };
    return fieldHtml(spec, value, options);
  }).join('') || '<div class="empty">' + esc(liveText('该方法没有可调参数。', 'This method has no adjustable settings.')) + '</div>';
  const draft = S.drafts[S.method];
  updateRewriteLength();
  if (draft) for (const [key, value] of Object.entries(draft.values)) {
    const el = $id('f-' + key); if (el) el.value = value;
  }
  scheduleSemanticPreview(0);
}

const factMaterialLabel = label => liveText(label, ({ '虚构实体': 'Fictitious entity', '目标属性': 'Target attributes', '独立水印文档': 'Watermark document' })[label] ?? label);

function renderSemanticPreview(preview) {
  const empty = preview.watermark_count === 0;
  const actual = number(preview.actual_fraction, 4);
  $id('semantic-preview-summary').textContent = empty
    ? liveText('本配置新增 0 条独立水印。下方为预制候选，未注入。', 'This configuration adds zero watermarks. The examples show candidate material before injection.')
    : liveText(`背景 ${preview.background_count} 条 + 新增 ${preview.watermark_count} 条独立水印 · 目标 ρ=${preview.requested_fraction} · 实际 ρ=${actual}`,
      `${preview.background_count} background texts + ${preview.watermark_count} watermark texts · Target ρ=${preview.requested_fraction} · Actual ρ=${actual}`);
  const examples = empty ? preview.candidate_examples || [] : preview.material_examples;
  $id('semantic-preview-examples').innerHTML = examples.map((item, index) => {
    const fields = item.fields || [];
    const values = Object.fromEntries(fields);
    const entityLabels = ['虚构实体', '实体', 'Fictitious entity', 'Entity'];
    const markedDocument = text => DataMarkResults.highlightFactMaterial(String(text ?? ''), values);
    const body = fields.filter(([label]) => !entityLabels.includes(label))
      .map(([label, value]) => '<div class="semantic-material-field"><span>' + esc(factMaterialLabel(label)) +
      '</span><p>' + (label === '独立水印文档' ? markedDocument(value) : esc(value)) + '</p></div>').join('');
    const text = fields.some(([, value]) => value === item.text) ? '' :
      '<p class="semantic-article-text">' + markedDocument(item.text) + '</p>';
    const entity = fields.find(([label]) => entityLabels.includes(label))?.[1] || liveText('独立水印文档', 'Watermark document');
    return '<article class="semantic-article" data-article-id="' + esc(item.id) +
      '"><div class="semantic-article-head"><h3>' + esc(entity) + liveText(' · 示例 ', ' · Example ') + (index + 1) +
      (empty ? liveText(' · 未注入', ' · Not injected') : '') + '</h3></div>' + body + text + '</article>';
  }).join('');
}

function scheduleSemanticPreview(delay = 180, retry = false) {
  const visible = S.method === 'fictitious_knowledge';
  $id('semantic-preview').hidden = !visible;
  if (!visible) {
    clearTimeout(S.semanticTimer); S.semanticVersion++; S.semanticKey = ''; S.semanticStatus = 'idle';
    return;
  }
  const names = ['n_entities', 'n_attributes', 'fraction', 'seed'];
  const fields = names.map(name => $id('f-' + name));
  if (fields.some(field => !field || !field.value.trim() || !field.checkValidity())) {
    clearTimeout(S.semanticTimer); S.semanticVersion++; S.semanticKey = ''; S.semanticStatus = 'invalid';
    $id('semantic-preview-summary').textContent = liveText('填写有效的实体数、属性数、比例和随机种子后显示材料。', 'Enter valid entity and attribute counts, a watermark fraction, and a random seed to see the material.');
    $id('semantic-preview-examples').innerHTML = ''; $id('semantic-preview-retry').hidden = true;
    return;
  }
  const values = fields.map(field => String(Number(field.value)));
  const query = names.map((name, index) => name + '=' + encodeURIComponent(values[index])).join('&') +
    '&dataset_id=' + encodeURIComponent(S.datasetId);
  if (!retry && query === S.semanticKey) return;
  clearTimeout(S.semanticTimer);
  const ticket = ++S.semanticVersion;
  S.semanticKey = query; S.semanticStatus = 'loading'; S.semanticError = '';
  $id('semantic-preview-summary').textContent = liveText('正在读取当前配置的独立水印条目…', 'Loading watermark material for this configuration…');
  $id('semantic-preview-examples').innerHTML = ''; $id('semantic-preview-retry').hidden = true;
  updateRunGate();
  const load = async () => {
    try {
      const data = await requestJson('api/semantic/preview?' + query);
      if (ticket !== S.semanticVersion || S.method !== 'fictitious_knowledge') return;
      if (!Array.isArray(data.preview?.material_examples)) throw new Error(liveText('预览材料格式不完整', 'The preview data is incomplete'));
      S.semanticStatus = 'ready'; renderSemanticPreview(data.preview);
    } catch (err) {
      if (ticket !== S.semanticVersion || S.method !== 'fictitious_knowledge') return;
      S.semanticStatus = 'error'; S.semanticError = err.message;
      $id('semantic-preview-summary').textContent = liveText('水印材料读取失败：', 'Could not load watermark material: ') + err.message;
      $id('semantic-preview-retry').hidden = false;
    }
    updateRunGate();
  };
  if (delay) S.semanticTimer = setTimeout(load, delay); else load();
}

function saveDraft() {
  if (!S.method) return;
  const values = {};
  for (const el of document.querySelectorAll('#shared-fields input, #training-fields input, #method-fields input')) {
    if (el.dataset.key !== 'max_new_tokens' || el.value !== el.getAttribute('value')) values[el.dataset.key] = el.value;
  }
  S.drafts[S.method] = { preset: S.preset, values };
}

function applyPreset(name) {
  S.preset = name;
  if (S.method === 'token_statistics') {
    saveDraft();
    S.drafts[S.method].values.fraction = String(PRESETS[name].fraction);
  } else if (S.method) {
    const edits = {};
    for (const field of document.querySelectorAll('#training-fields input')) {
      if (field.value !== field.getAttribute('value')) edits[field.dataset.key] = field.value;
    }
    S.drafts[S.method] = { preset: name, values: edits };
  }
  for (const chip of document.querySelectorAll('#presets .chip-btn')) {
    chip.classList.toggle('on', chip.dataset.preset === name);
    chip.setAttribute('aria-pressed', String(chip.dataset.preset === name));
  }
  renderFields();
  updateRunGate();
}

function collect() {
  const overrides = {};
  for (const el of document.querySelectorAll('#method-fields input')) {
    if (el.value.trim() !== '') overrides[el.dataset.key] = Number(el.value);
  }
  const train = Object.fromEntries(TRAINING.map(({ key }) => [key, Number($id('f-' + key).value)]));
  const model = S.meta.runtime.model || {};
  const lora = $id('e-finetune').value === 'lora';
  return {
    method: S.method,
    dataset_id: S.datasetId,
    ...(S.meta.paths?.output_dir ? { output_dir: $id('output-dir').value.trim() } : {}),
    fraction: Number($id('f-fraction').value),
    alpha: Number($id('f-alpha').value),
    seed: Number($id('f-seed').value),
    train,
    overrides,
    env: {
      ...(S.method === 'token_statistics' ? {
        rewrite_model: selectedRewriteModelPath(),
        rewrite_model_source: ($id('e-rewrite-source').value === 'follow' ? $id('e-model-source').value : $id('e-rewrite-source').value) === 'hf' ? 'hf' : 'local_path',
      } : {}),
      python: $id('e-python').value.trim(),
      pythonpath: $id('e-pythonpath').value.trim(),
      cuda_visible_devices: $id('e-cuda').value.trim(),
      hf_home: $id('e-hfhome').value.trim(),
      offline: $id('e-model-source').value !== 'hf' && (S.method !== 'token_statistics' || $id('e-rewrite-source').value !== 'hf'),
      model: {
        name: selectedModelPath(),
        source: $id('e-model-source').value === 'hf' ? 'hf' : 'local_path',
        device: $id('e-device').value.trim(),
        dtype: $id('e-dtype').value,
        finetune: $id('e-finetune').value,
        lora_r: lora ? Number($id('e-lora-r').value) : model.lora_r,
        lora_alpha: lora ? Number($id('e-lora-alpha').value) : model.lora_alpha,
        lora_dropout: 0.05,
        use_chat_template: $id('e-chat').checked,
        gradient_checkpointing: $id('e-gc').checked,
      },
    },
  };
}

function updateTrainingNote() {
  const batch = Number($id('f-batch_size')?.value);
  const steps = Number($id('f-grad_accum')?.value);
  const notes = [];
  if (Number.isSafeInteger(batch) && batch > 0 && Number.isSafeInteger(steps) && steps > 0) {
    notes.push(liveText('名义有效批大小 ', 'Nominal effective batch size: ') + batch * steps + liveText(' 条', ' samples'));
  }
  if (S.method === 'token_statistics') notes.push(liveText('最大序列长度也用于 reading 检测窗口', 'Maximum sequence length also sets the reading detection window'));
  const note = $id('training-note');
  note.textContent = notes.join(' · ');
  note.hidden = !notes.length;
}

const stateName = status => ({ running: liveText('运行中', 'Running'), done: liveText('已完成', 'Completed'), failed: liveText('失败', 'Failed'), stopped: liveText('已停止', 'Stopped'), interrupted: liveText('已中断', 'Interrupted') })[status] || status;
const number = (value, digits = 3) => Number.isFinite(value) ? String(Number(value.toFixed(digits))) : '—';
const modelName = value => String(value || '').split('/').filter(Boolean).pop() || liveText('未记录模型', 'Model not recorded');
const reportUrl = id => 'api/job/' + encodeURIComponent(id) + '/report';

async function requestJson(url, options) {
  const response = await liveFetch(url, options);
  let data;
  try { data = await response.json(); } catch (_) {
    throw new Error(liveText(`服务返回了无效数据（HTTP ${response.status}）`, `The service returned invalid data (HTTP ${response.status})`));
  }
  if (response.ok === false || (data.error && !data.id)) {
    const error = new Error(data.error || 'HTTP ' + response.status);
    error.active = data.active; throw error;
  }
  return data;
}

function clearResult(message) {
  S.reportFor = null; S.reportPending = null;
  $id('metrics').innerHTML = ''; $id('live-chart').innerHTML = '';
  for (const id of ['report-source', 'train-summary', 'json-details', 'evidence-details', 'reading-run-summary']) $id(id).hidden = true;
  $id('live-evidence').hidden = false; $id('evidence-empty').hidden = false;
  $id('live-chart-wrap').hidden = true;
  $id('evidence-note').textContent = ''; $id('chart-note').textContent = ''; $id('evidence-badge').textContent = '';
  $id('evidence-title').textContent = liveText('检测证据', 'Detection evidence'); $id('live-evidence-table').innerHTML = '';
  $id('json').textContent = ''; $id('open-btn').disabled = true;
  $id('fact-entity-controls').hidden = true;
  $id('live-result-summary').textContent = message;
}

function followLatestLog() {
  const details = $id('log-details'), log = $id('log');
  if (S.logFollow && !$id('live-app').hidden && !details.hidden && details.open)
    log.scrollTop = log.scrollHeight;
}

function resetLog(running) {
  S.logFollow = true; S.logHasContent = false;
  const details = $id('log-details'), log = $id('log');
  details.open = true;
  log.textContent = running ? liveText('等待实验日志…', 'Waiting for experiment logs…')
    : liveText('暂无运行日志。', 'No run logs yet.');
  log.scrollTop = 0;
}

function closeLogStream(message = '') {
  clearTimeout(S.streamRetry); S.streamRetry = null;
  if (S.stream) S.stream.close();
  S.stream = null; S.streamOpen = false;
  $id('stream-state').textContent = message;
}

function resetLogStream() {
  closeLogStream(); S.streamJob = null; S.streamOffset = 0; S.streamText = ''; S.streamComplete = false;
}

function startLogStream(id) {
  if (typeof EventSource === 'undefined' || S.stream || S.streamRetry || (S.streamJob === id && S.streamComplete)) return;
  if (S.streamJob !== id) { S.streamJob = id; S.streamOffset = 0; S.streamText = ''; S.streamComplete = false; }
  const view = S.view;
  const stream = new EventSource(liveUrl('api/job/' + encodeURIComponent(id) + '/events?offset=' + S.streamOffset));
  S.stream = stream;
  const current = () => S.stream === stream && S.job === id && S.view === view;
  $id('stream-state').textContent = liveText('正在连接日志流…', 'Connecting to the log stream…');
  stream.onopen = () => { if (current()) { S.streamOpen = true; $id('stream-state').textContent = S.running ? liveText('日志实时连接', 'Live log stream connected') : liveText('正在读取完整日志…', 'Loading the full log…'); } };
  stream.addEventListener('log', event => {
    if (!current()) return;
    try {
      const data = JSON.parse(event.data);
      if (!Number.isFinite(data.offset) || data.offset <= S.streamOffset) return;
      S.streamText += data.text || ''; S.streamOffset = data.offset;
      $id('log').textContent = S.streamText;
      S.logHasContent = Boolean(S.streamText); followLatestLog();
    } catch (_) { /* A later status poll can still recover the job. */ }
  });
  for (const name of ['status', 'done']) stream.addEventListener(name, event => {
    if (!current()) return;
    try {
      const job = JSON.parse(event.data);
      if (job.id !== id) return;
      if (name === 'done') { S.streamComplete = true; closeLogStream(liveText('日志已完整读取', 'Full log loaded')); }
      poll(job);
    } catch (_) { /* Polling remains available. */ }
  });
  stream.onerror = () => {
    if (!current()) return;
    closeLogStream(liveText('日志连接中断，正在续接…', 'Log stream disconnected. Reconnecting…'));
    if (S.job === id && S.view === view && !S.streamComplete) S.streamRetry = setTimeout(() => {
      S.streamRetry = null; if (S.job === id && S.view === view && !S.streamComplete) startLogStream(id);
    }, 2000);
  };
}

function renderLog(job) {
  const log = $id('log');
  const text = S.streamJob === job.id && S.streamText ? S.streamText : job.log_tail;
  if (text) {
    if (log.textContent !== text) log.textContent = text;
    S.logHasContent = true;
  } else if (!S.logHasContent) {
    log.textContent = job.status === 'running' ? liveText('等待实验日志…', 'Waiting for experiment logs…')
      : liveText('暂无运行日志。', 'No run logs yet.');
  }
  followLatestLog();
}

// These archived runs predate dataset metadata. Their saved configs name both built-in corpus files.
const LEGACY_BUILTIN_DATASET_RUNS = new Set([
  '20261103-083655-canary-memory',
  '20261103-084130-canary-memory',
  '20261103-084612-canary-memory',
  '20261103-123232-canary-memory',
  '20261124-130137-canary-memory-d3caed3c',
]);

function historyLabel(job) {
  const dated = /^(\d{8}-\d{6})(?:-(.+))?$/.exec(job.id);
  const method = (job.method || dated?.[2]?.replace(/-[a-f0-9]{8}$/i, '') || '').replaceAll('-', '_');
  const family = liveMethodName(method, S.meta?.methods?.[method]?.family || job.method || '');
  const jobDataset = job.runtime?.dataset || {};
  const datasetName = jobDataset.name;
  const archivedDataset = LEGACY_BUILTIN_DATASET_RUNS.has(job.id) ? liveLabel('凤尾鱼观测集') : liveText('未记录数据集', 'Dataset not recorded');
  const dataset = (typeof datasetName === 'string' && DM.datasetName(jobDataset.id, datasetName.trim())) || archivedDataset;
  const condition = liveLabel(job.runtime?.replay?.label);
  return [dated?.[1] || job.id, stateName(job.status), family, modelName(job.model), dataset, condition].filter(Boolean).join(' · ');
}

function renderHistory() {
  $id('history-select').innerHTML = '<option value="">' + esc(liveText('选择实验记录', 'Select an experiment')) + '</option>' + S.history.map(job =>
    '<option value="' + esc(job.id) + '"' + (job.id === S.job ? ' selected' : '') + '>' +
    esc(historyLabel(job)) + '</option>').join('');
  $id('history-select').disabled = S.running || S.submitting;
}

async function loadHistory(selectInitial = false) {
  $id('history-refresh').disabled = true;
  try {
    const data = await requestJson('api/history?limit=100');
    S.history = data.jobs || [];
    renderHistory();
    $id('history-message').textContent = '';
    if (selectInitial && !S.job && !S.submitting) {
      const initial = S.history.find(job => job.id === data.active_id) || S.history.find(job => job.has_report);
      if (initial) selectJob(initial.id);
    }
  } catch (err) {
    $id('history-message').textContent = liveText('实验记录读取失败：', 'Could not load experiment records: ') + err.message;
    if (!S.history.length) $id('history-select').innerHTML = '<option value="">' + esc(liveText('记录读取失败', 'Could not load records')) + '</option>';
  } finally { $id('history-refresh').disabled = false; }
}

function selectJob(id) {
  if (!id || S.submitting) return;
  clearTimeout(S.timer); resetLogStream(); S.view++; S.job = id; S.failures = 0;
  const known = S.history.find(job => job.id === id);
  S.running = known?.status === 'running';
  clearResult(liveText('正在读取实验报告…', 'Loading the experiment report…'));
  resetLog(S.running);
  $id('stop-btn').disabled = !S.running;
  $id('retry-btn').hidden = true;
  renderHistory(); updateRunGate(); poll();
}

async function run() {
  if (!updateRunGate()) return;
  saveDraft();
  const body = collect();
  clearTimeout(S.timer); resetLogStream(); S.view++; S.job = null;
  S.running = true; S.submitting = true; S.failures = 0;
  updateRunGate(); renderHistory();
  $id('stop-btn').disabled = true;
  clearResult(liveText('实验进行中；检测完成后显示本次报告。', 'Experiment running. The report appears when detection finishes.'));
  resetLog(true); $id('retry-btn').hidden = true;
  $id('status').textContent = liveText('正在提交…', 'Submitting…');
  $id('status').dataset.state = 'running';
  try {
    const data = await requestJson('api/run', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    S.job = data.id; S.submitting = false;
    $id('stop-btn').disabled = false;
    $id('status').textContent = liveText('实验已启动', 'Experiment started');
    $id('status').dataset.state = 'running';
    refreshModelStatus();
    loadHistory(); poll();
  } catch (err) {
    S.submitting = false;
    if (err.active) {
      S.history = [{ id: err.active, status: 'running' }, ...S.history.filter(job => job.id !== err.active)];
      selectJob(err.active);
      $id('history-message').textContent = liveText('已连接正在运行的实验。', 'Connected to the running experiment.');
      return;
    }
    $id('status').dataset.state = 'failed';
    $id('status').innerHTML = '<b class="err">' + esc(liveText('提交失败：', 'Submission failed: ')) + '</b>' + esc(err.message);
    $id('live-result-summary').textContent = liveText('提交未成功。', 'The experiment could not be submitted.');
    resetLog(false);
    S.running = false; updateRunGate(); renderHistory(); $id('stop-btn').disabled = true;
  }
}

async function poll(streamedJob = null) {
  clearTimeout(S.timer);
  if (!S.job) return;
  const id = S.job, view = S.view, ticket = ++S.pollVersion;
  const current = () => S.job === id && S.view === view && S.pollVersion === ticket;
  try {
    const job = streamedJob || await requestJson('api/job?id=' + encodeURIComponent(id));
    if (!current()) return;
    S.failures = 0;
    $id('retry-btn').hidden = true;
    S.running = job.status === 'running';
    startLogStream(id);
    if (!S.running) refreshModelStatus();
    const found = S.history.find(item => item.id === id);
    if (found) Object.assign(found, job); else S.history.unshift(job);
    renderHistory(); updateRunGate();
    $id('stop-btn').disabled = !S.running;
    $id('status').dataset.state = job.status;
    $id('status').textContent = stateName(job.status) + (Number.isFinite(job.elapsed) ? ' · ' + number(job.elapsed, 1) + ' s' : '') + (job.error ? ' · ' + job.error : '');
    renderLog(job);
    if (job.report || job.has_report) {
      if (S.reportFor !== id) {
        const pending = S.reportPending?.id === id && S.reportPending.view === view && S.reportPending.status === job.status ? S.reportPending :
          { id, view, status: job.status, promise: requestJson(reportUrl(id)) };
        S.reportPending = pending;
        try {
          const report = await pending.promise;
          if (!current()) return;
          renderReport(report, job); S.reportFor = id;
        } catch (err) {
          if (!current()) return;
          $id('live-result-summary').textContent = liveText('报告读取失败：', 'Could not load the report: ') + err.message;
          $id('retry-btn').hidden = false;
        } finally { if (S.reportPending === pending) S.reportPending = null; }
      }
    } else {
      $id('live-result-summary').textContent = S.running ? liveText('实验进行中；检测完成后显示本次报告。', 'Experiment running. The report appears when detection finishes.') :
        (job.error || (stateName(job.status) + liveText('，未生成检测报告。', '. No detection report was generated.')));
    }
    if (S.running && current()) S.timer = setTimeout(poll, S.streamOpen ? 10000 : 2000);
  } catch (err) {
    if (!current()) return;
    S.failures++;
    $id('status').dataset.state = 'failed';
    $id('status').innerHTML = '<span class="err">' + esc(liveText('状态读取失败：', 'Could not load status: ')) + esc(err.message) + '</span> · ' +
      esc(liveText(`保留当前实验与日志，正在重试（${S.failures}）`, `Retrying (${S.failures}). The current experiment and logs are retained.`));
    $id('retry-btn').hidden = false;
    $id('stop-btn').disabled = true;
    S.timer = setTimeout(poll, 5000);
  }
}

async function stop() {
  if (!S.job || !S.running || S.submitting) return;
  const id = S.job, view = S.view;
  clearTimeout(S.timer); S.pollVersion++;
  $id('stop-btn').disabled = true;
  try {
    await requestJson('api/stop', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }) });
    refreshModelStatus();
    if (id === S.job && view === S.view) poll();
  } catch (err) {
    if (id !== S.job || view !== S.view) return;
    $id('status').dataset.state = 'failed';
    $id('status').innerHTML = '<span class="err">' + esc(liveText('停止失败：', 'Could not stop the experiment: ')) + esc(err.message) + '</span>';
    $id('stop-btn').disabled = false; $id('retry-btn').hidden = false;
  }
}

function renderReport(rep, job) {
  const det = rep.detection || {};
  const resultMethod = DataMarkResults.getMethod(rep.method);
  const method = { ...resultMethod,
    name: liveMethodName(rep.method, rep.family || S.meta?.methods?.[rep.method]?.family || resultMethod.name) };
  const condition = { label: 'ρ = ' + (rep.fraction ?? '—'), fraction: rep.fraction };
  const record = { ...det, p: det.p_value ?? det.p, evidence: det.detail?.evidence, historical: job.historical,
    null_mode: rep.fraction === 0 && ['canary_memory', 'version_pair'].includes(rep.method) };
  const options = { methodId: rep.method, method, condition, materialExample: rep.material_examples?.[0], materialLabel: factMaterialLabel };
  DataMarkResults.renderDetection({ summary: $id('live-result-summary'), metrics: $id('metrics') }, record, options);
  renderEvidence(record, options);
  renderReadingSummary(rep);
  const when = job.started ? new Date(job.started * 1000).toLocaleString(liveText('zh-CN', 'en-GB'), { hour12: false }) : job.id;
  $id('report-source').hidden = false;
  $id('report-source').textContent = (job.historical ? liveText('历史实验', 'Past experiment') : liveText('本次实验', 'Current experiment')) + ' · ' + when + liveText(' · 模型 ', ' · Model ') + modelName(rep.model || job.model) +
    ' · ' + (rep.n_train_texts ?? '—') + liveText(' 条训练文本 · 耗时 ', ' training texts · Elapsed ') + number(rep.elapsed_sec ?? job.elapsed, 1) + ' s';
  const train = rep.train || {};
  $id('train-summary').hidden = false;
  $id('train-summary').innerHTML = [[liveText('训练步数', 'Training steps'), train.steps], [liveText('训练轮数', 'Epochs'), train.epochs], [liveText('最终 loss', 'Final loss'), train.final_loss], [liveText('平均 loss', 'Mean loss'), train.mean_loss]]
    .map(([label, value]) => '<span>' + label + ' <b>' + number(value, 4) + '</b></span>').join('');
  $id('json').hidden = false; $id('json').textContent = JSON.stringify(rep, null, 2);
  $id('json-details').hidden = false; $id('open-btn').disabled = false;
}

function renderReadingSummary(rep) {
  const detail = rep.detection?.detail || {};
  const evidence = detail.evidence || {};
  const reading = rep.protocol_version === 'maryland-reading-v1' || detail.protocol_version === 'maryland-reading-v1' || evidence.reading_mode || evidence.scoring === 'student_next_token';
  const host = $id('reading-run-summary');
  host.hidden = !reading;
  if (!reading) return;
  const source = rep.radioactive || rep.reading || {};
  const values = [
    [liveText('检测协议', 'Detection protocol'), liveText('reading · 二项检验', 'Reading · Binomial test')],
    [liveText('改写模型', 'Rewrite model'), modelName(rep.rewrite_model?.name || rep.rewrite_model || source.rewrite_model || detail.rewrite_model)],
    [liveText('学生模型', 'Student model'), modelName(rep.model)],
    [liveText('实际水印比例', 'Actual watermark fraction'), number(rep.actual_fraction ?? source.actual_fraction ?? detail.actual_fraction, 4)],
    [liveText('训练替换记录', 'Replaced training records'), rep.selected_count ?? source.selected_count ?? detail.selected_count],
    [liveText('检测记录', 'Detection records'), rep.reading_count ?? source.reading_count ?? detail.reading_records],
    [liveText('训练与检测重合', 'Training and detection overlap'), rep.overlap_count ?? source.overlap_count ?? detail.train_reading_overlap],
    [liveText('输入 token 预算', 'Input token budget'), detail.requested_budget ?? source.detect_max_input_tokens],
    [liveText('实际输入 token', 'Actual input tokens'), detail.input_token_count],
    [liveText('有效评分位置', 'Scored positions'), rep.detection?.n],
  ];
  host.innerHTML = values.filter(([, value]) => value !== undefined).map(([label, value]) =>
    '<div><span>' + esc(label) + '</span><b>' + esc(value) + '</b></div>').join('');
}

function renderEvidence(record, options) {
  $id('live-evidence').hidden = false;
  const available = Boolean(record.evidence || record.detail?.evidence);
  $id('live-chart-wrap').hidden = !available;
  $id('evidence-empty').hidden = available;
  $id('evidence-details').hidden = !available;
  DataMarkResults.renderEvidence({ chart: $id('live-chart'), table: $id('live-evidence-table'),
    title: $id('evidence-title'), caption: $id('evidence-note'), note: $id('chart-note'), badge: $id('evidence-badge'),
    entitySelect: $id('fact-entity-select'), entityControls: $id('fact-entity-controls') }, record, options);
}

function updateRunGate() {
  updateTrainingNote();
  let reason = '';
  if (!S.ready) reason = liveText('正在读取实验配置；请稍候。', 'Loading experiment settings…');
  else if (S.datasetBusy) reason = liveText('正在准备数据集；请稍候。', 'Preparing the dataset…');
  else if (!S.method) reason = liveText('请选择一种水印方法后开始。', 'Select a watermark method to begin.');
  else if (S.running) reason = liveText('已有实验在运行；日志会持续更新。', 'An experiment is already running. Logs will continue to update.');
  else if ($id('f-alpha') && !(Number($id('f-alpha').value) > 0 && Number($id('f-alpha').value) < 1)) reason = liveText('显著性水平 α 需大于 0 且小于 1。', 'Significance level α must be greater than 0 and less than 1.');
  else if (S.method === 'trigger_behavior' && !(Number($id('f-fraction').value) >= 0 && Number($id('f-fraction').value) < 1)) reason = liveText('辅助样本比例 ρ 需满足 0 ≤ ρ < 1，以保留原文学习样本。', 'Use 0 ≤ ρ < 1 to retain original training samples.');
  else if ((S.datasets.find(data => data.id === S.datasetId) || S.meta.dataset || {}).error) reason = (S.datasets.find(data => data.id === S.datasetId) || S.meta.dataset).error;
  else if (!selectedModelPath() || !$id('e-python').value.trim()) reason = liveText('请先配置模型与 Python 解释器。', 'Configure the model and Python interpreter first.');
  else if ($id('e-model-source').value === 'hf' && !/^[\w.-]+\/[\w.-]+$/.test(selectedModelPath())) reason = liveText('请输入有效的 Hugging Face 仓库 ID（org/name）。', 'Enter a valid Hugging Face repository ID (org/name).');
  else if (S.method === 'token_statistics' && $id('e-rewrite-source').value === 'hf' && !/^[\w.-]+\/[\w.-]+$/.test(selectedRewriteModelPath())) reason = liveText('请输入有效的改写模型仓库 ID（org/name）。', 'Enter a valid rewrite model repository ID (org/name).');
  else if (S.method === 'token_statistics' && !selectedRewriteModelPath()) reason = liveText('请填写改写模型目录或 HF 仓库。', 'Enter the rewrite model directory or Hugging Face repository.');
  else {
    const training = [...document.querySelectorAll('#training-fields input')];
    const numeric = [...document.querySelectorAll('#shared-fields input, #method-fields input')];
    if (training.some(el => !el.checkValidity() || !Number.isFinite(Number(el.value)) || Number(el.value) <= 0)) {
      reason = liveText('批大小、梯度累积步数和训练轮数须为正整数，最大序列长度至少为 2，学习率须为正数。', 'Batch size, accumulation steps, and epochs must be positive integers. Use a sequence length of at least 2 and a positive learning rate.');
    } else if (numeric.some(el => !el.checkValidity() || (el.value !== '' && !Number.isFinite(Number(el.value))))) {
      reason = liveText('请填写有效的实验设置和方法参数。', 'Enter valid experiment settings and method parameters.');
    } else if (S.method === 'token_statistics' && $id('f-window_k') &&
               Number($id('f-max_length').value) <= Number($id('f-window_k').value)) {
      reason = liveText('分布统计型的最大序列长度须大于窗口 k。', 'For Token Statistics, maximum sequence length must exceed window k.');
    } else if ($id('e-finetune').value === 'lora' && ['e-lora-r', 'e-lora-alpha'].some(id => {
      const value = Number($id(id).value);
      return !Number.isSafeInteger(value) || value <= 0;
    })) reason = liveText('LoRA r 与 alpha 应为正数。', 'LoRA r and alpha must be positive integers.');
  }
  if (!reason && S.method === 'fictitious_knowledge' && S.semanticStatus !== 'ready')
    reason = S.semanticStatus === 'error' ? liveText('水印材料不可用：', 'Watermark material is unavailable: ') + S.semanticError : liveText('请等待当前配置的水印材料就绪。', 'Waiting for watermark material for this configuration.');
  $id('run-btn').disabled = Boolean(reason);
  $id('run-hint').textContent = reason;
  $id('run-hint').hidden = !reason || S.running || !S.ready;
  return !reason;
}

document.addEventListener('datamark-mode-change', event => {
  if (event.detail.mode === 'live') { metaLoad(); followLatestLog(); }
});
$id('log-details').addEventListener('toggle', followLatestLog);
$id('log').addEventListener('scroll', () => {
  if ($id('live-app').hidden || $id('log-details').hidden || !$id('log-details').open) return;
  const log = $id('log');
  S.logFollow = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
});
$id('live-app').addEventListener('input', () => { scheduleSemanticPreview(); updateRunGate(); updateModelSummary(); });
$id('live-app').addEventListener('change', () => { scheduleSemanticPreview(); updateRunGate(); updateModelSummary(); });

$id('run-btn').addEventListener('click', run);
$id('stop-btn').addEventListener('click', stop);
$id('retry-btn').addEventListener('click', () => poll());
$id('history-refresh').addEventListener('click', () => loadHistory(!S.job));
$id('history-select').addEventListener('change', event => { if (!S.running && !S.submitting) selectJob(event.target.value); });
$id('dataset-select').addEventListener('change', event => { S.datasetId = event.target.value; renderDataset(); scheduleSemanticPreview(); updateRunGate(); });
$id('semantic-preview-retry').addEventListener('click', () => scheduleSemanticPreview(0, true));
$id('dataset-import-toggle').addEventListener('click', toggleDatasetForm);
$id('dataset-import-btn').addEventListener('click', createDataset);
$id('open-btn').addEventListener('click', () => {
  if (S.job) window.open(liveUrl(reportUrl(S.job)), '_blank');
});
for (const chip of document.querySelectorAll('#presets .chip-btn')) {
  chip.addEventListener('click', () => applyPreset(chip.dataset.preset));
}
metaLoad();
