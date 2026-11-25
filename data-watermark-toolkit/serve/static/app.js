/* DataMark 数据集水印实验台 —— 逻辑移植自 toolkit/toolkit.html，仅改用相对路径 API
 * （独立部署与 hub /proxy/datamark/ 代理路径下都成立）。 */
const S = { meta: null, method: null, preset: 'strong', job: null, timer: null, ready: false, loading: false, running: false,
  submitting: false, drafts: {}, history: [], view: 0, pollVersion: 0, reportFor: null, failures: 0, modelStatusVersion: 0,
  logFollow: true, logHasContent: false, datasets: [], datasetId: 'builtin', datasetBusy: false,
  stream: null, streamJob: null, streamOffset: 0, streamText: '', streamOpen: false, streamRetry: null,
  streamComplete: false, reportPending: null };
const $id = (id) => document.getElementById(id);
const esc = (s) => String(s === undefined || s === null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const fmtP = (p) => (p === null || p === undefined) ? '—' : (p < 0.001 ? Number(p).toExponential(1) : String(Number(p.toFixed(4))));

const LABELS = {
  repeats: ['trap 重复次数', '同一 trap 在文档中重复出现的次数'],
  trap_tokens: ['trap 长度（token）', '生成的 trap 序列 token 数'],
  delta: ['KGW δ', '绿名单 logit 加成，越大水印越强'],
  max_new_tokens: ['生成长度', '改写 / 水印文本的最大 token 数'],
  gamma: ['green 比例 γ', 'KGW 绿名单比例'],
  window_k: ['窗口 k', 'KGW 上下文窗口长度'],
  n_entities: ['虚构实体数', '语义知识型的实体数量'],
  n_attributes: ['每个实体属性数', '每个实体的属性数量'],
  passage_tokens: ['段落长度', '生成资料段的最大 token 数'],
  n_watermarked_texts: ['水印文本数', '分布统计型生成的带水印训练文本数'],
  detect_tokens: ['检测生成长度', '检测时每条 prompt 的生成 token 数'],
  n_verify_docs: ['验证文档数', 'Double-I 的 held-out 验证文档数'],
  epochs: ['训练轮数', 'SFT epochs'],
  lr: ['学习率', 'LoRA / 全参微调学习率'],
  max_length: ['最大序列长度', '训练截断长度'],
};
const SHARED = [
  { key: 'fraction', label: '带水印比例 ρ', hint: '0–1；0 表示负对照', step: 0.05, min: 0, max: 1 },
  { key: 'seed', label: '随机种子', hint: '同一配置 + 同一种子可复现', step: 1, min: 0 },
  { key: 'alpha', label: '显著性水平 α', step: 'any', min: 0, max: 1 },
];
const PRESETS = {
  strong: { fraction: 0.5, overrides: {} },
  weak: {
    fraction: 0.1,
    overrides: { repeats: 1, delta: 0.8, n_watermarked_texts: 16, epochs: 3 },
  },
  clean: { fraction: 0.0, overrides: {} },
};

function metaLoad() {
  if ($id('live-app').hidden || S.ready || S.loading) return;
  S.loading = true;
  updateRunGate();
  fetch('api/meta').then(async r => {
    const meta = await r.json();
    if (!r.ok || meta.error || !Object.keys(meta.methods || {}).length) throw new Error(meta.error || '无法读取方法配置');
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
    $id('env-info').innerHTML = '<b class="err">配置读取失败：</b>' + esc(err.message);
    $id('run-hint').textContent = '配置尚未就绪；请检查服务后重新切入实时模式。';
    $id('run-btn').disabled = true;
  });
}

function renderDataset() {
  const data = S.datasets.find(item => item.id === S.datasetId) || S.meta.dataset || {};
  $id('dataset-title').textContent = data.name || '凤尾鱼观测示例数据集';
  $id('dataset-count').textContent = data.error ? '语料不可用' :
    (data.protected_count ?? '—') + ' 条受保护文本 · ' + (data.public_count ?? '—') + ' 条公共文本';
  $id('dataset-note').textContent = data.error || (data.source === 'import' ? '已导入用户文本；本次实验将使用这组受保护文本与公共对照。' : '合成观测语料，用于构造训练数据并验证模型中的水印证据。');
  $id('dataset-downloads').innerHTML = '<a href="api/datasets/' + encodeURIComponent(S.datasetId) + '/download?kind=protected" download>下载当前受保护文本</a><a href="api/datasets/' + encodeURIComponent(S.datasetId) + '/download?kind=public" download>下载当前公共文本</a>';
}

function renderDatasetOptions() {
  $id('dataset-select').innerHTML = S.datasets.map(data => '<option value="' + esc(data.id) + '"' + (data.id === S.datasetId ? ' selected' : '') + '>' + esc(data.name) + '</option>').join('');
  renderDataset(); updateRunGate();
}

async function loadDatasets() {
  try {
    const data = await requestJson('api/datasets');
    S.datasets = data.datasets || [];
    if (!S.datasets.some(item => item.id === S.datasetId)) S.datasetId = data.default_id || S.datasets[0]?.id || 'builtin';
    renderDatasetOptions();
  } catch (err) { $id('dataset-message').textContent = '数据集列表暂时无法读取：' + err.message; }
}

function toggleDatasetForm(which) {
  for (const kind of ['import', 'generate']) {
    const form = $id('dataset-' + kind + '-form'), button = $id('dataset-' + kind + '-toggle');
    const open = kind === which && form.hidden;
    form.hidden = !open; button.setAttribute('aria-expanded', String(open));
  }
}

async function createDataset(kind) {
  if (S.datasetBusy) return;
  const button = $id('dataset-' + kind + '-btn');
  S.datasetBusy = true; button.disabled = true;
  $id('dataset-message').textContent = kind === 'import' ? '正在校验并导入…' : '正在生成合成数据…';
  try {
    let body;
    if (kind === 'import') {
      const protectedFile = $id('dataset-protected-file').files?.[0], publicFile = $id('dataset-public-file').files?.[0];
      if (!protectedFile || !publicFile) throw new Error('请选择受保护文本和公共对照文本两个 JSONL 文件。');
      if ([protectedFile, publicFile].some(file => file.size > 10 * 1024 * 1024)) throw new Error('每个文件不能超过 10 MiB。');
      const readUtf8 = async file => {
        if (!file.arrayBuffer) return file.text();
        try { return new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer()); }
        catch (_) { throw new Error('文件必须使用有效的 UTF-8 编码。'); }
      };
      const [protectedJsonl, publicJsonl] = await Promise.all([readUtf8(protectedFile), readUtf8(publicFile)]);
      body = { name: $id('dataset-import-name').value.trim(), protected_jsonl: protectedJsonl, public_jsonl: publicJsonl };
    } else {
      const specs = [['dataset-protected-count', 2, 1000], ['dataset-public-count', 1, 1000], ['dataset-seed', 0, 2147483647]];
      for (const [id, min, max] of specs) {
        const value = Number($id(id).value);
        if (!$id(id).value.trim() || !Number.isInteger(value) || value < min || value > max) throw new Error('请填写有效的整数数量和随机种子。');
      }
      body = { name: $id('dataset-generate-name').value.trim(), seed: Number($id('dataset-seed').value), protected_count: Number($id('dataset-protected-count').value), public_count: Number($id('dataset-public-count').value) };
    }
    const dataset = await requestJson('api/datasets/' + kind, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    S.datasets = [...S.datasets.filter(item => item.id !== dataset.id), dataset]; S.datasetId = dataset.id;
    renderDatasetOptions();
    $id('dataset-message').textContent = '已选用「' + dataset.name + '」：' + dataset.protected_count + ' 条受保护文本 / ' + dataset.public_count + ' 条公共文本。';
    $id('dataset-' + kind + '-form').hidden = true;
    $id('dataset-' + kind + '-toggle').setAttribute('aria-expanded', 'false');
  } catch (err) { $id('dataset-message').textContent = (kind === 'import' ? '导入失败：' : '生成失败：') + err.message; }
  finally { S.datasetBusy = false; button.disabled = false; updateRunGate(); }
}

function renderMethods() {
  DataMarkMethodPicker.render($id('methods'), {
    label: '水印方法', selected: S.method, countHost: $id('method-count'),
    items: Object.entries(S.meta.methods).map(([id, m]) => ({ id, name: m.family,
      description: DataMarkMethodPicker.getDescription(id), access: m.access })),
    onChange(id) {
      saveDraft();
      S.method = id; S.preset = S.drafts[id]?.preset || S.preset;
      for (const chip of document.querySelectorAll('#presets .chip-btn')) chip.classList.toggle('on', chip.dataset.preset === S.preset);
      renderMethods(); renderDataset(); renderFields(); syncFinetuneForMethod(); updateRunGate();
    },
  });
  renderInfo();
}

function accessZh(a) {
  return ({ 'white-box': '白盒', 'gray-box': '灰盒', 'black-box': '黑盒' })[a] || a;
}

function renderInfo() {
  const m = S.meta.methods[S.method];
  if (!m) { $id('method-info').textContent = '选择一种水印方法。'; return; }
  $id('method-info').textContent = '当前：' + m.family + ' · ' + accessZh(m.access) + '检测 · 论文：' + m.reference;
}

function renderEnv() {
  const rt = S.meta.runtime || {};
  const model = rt.model || {};
  const current = id => $id(id) ? $id(id).value : null;
  const name = (current('e-model') || model.name || '').split('/').filter(Boolean).pop() || '未配置模型';
  $id('env-info').innerHTML = '模型 <b>' + esc(name) + '</b><br/>设备 <b>' + esc(current('e-device') || model.device || '—') +
    '</b> · ' + esc(current('e-dtype') || model.dtype || '—') + ' · 随机种子 ' + esc(current('f-seed') || rt.seed);
}

async function refreshModelStatus() {
  const ticket = ++S.modelStatusVersion;
  try {
    const state = await requestJson('api/model/status');
    if (ticket !== S.modelStatusVersion) return;
    $id('model-state').textContent = state.worker_running ? '模型状态：实验中' : '模型状态：未加载';
  } catch (_) {
    if (ticket === S.modelStatusVersion) $id('model-state').textContent = '模型状态：暂时无法读取';
  }
}

function textField(id, label, value, hint, cls) {
  return '<div class="field ' + (cls || '') + '"><label for="' + id + '">' + esc(label) + '</label>' +
    '<input id="' + id + '" type="text" value="' + esc(value === undefined || value === null ? '' : value) + '"/>' +
    (hint ? '<span class="hint">' + esc(hint) + '</span>' : '') + '</div>';
}

function selectField(id, label, value, options) {
  const opts = options.map((o) => {
    const [v, text] = Array.isArray(o) ? o : [o, o];
    return '<option value="' + esc(v) + '"' + (v === value ? ' selected' : '') + '>' + esc(text) + '</option>';
  }).join('');
  return '<div class="field"><label for="' + id + '">' + esc(label) + '</label>' +
    '<select id="' + id + '">' + opts + '</select></div>';
}

function checkField(id, label, checked, hint) {
  return '<div class="field check"><input id="' + id + '" type="checkbox"' + (checked ? ' checked' : '') + '/>' +
    '<label for="' + id + '">' + esc(label) + '</label>' +
    (hint ? '<span class="hint">' + esc(hint) + '</span>' : '') + '</div>';
}

function renderRuntime() {
  const rt = S.meta.runtime;
  if (!rt) return;
  const model = rt.model || {};
  $id('runtime-summary').textContent = (model.name || '').split('/').pop() +
    ' · ' + (model.device || '') + ' · ' + (model.finetune || '');
  $id('env-python-fields').innerHTML =
    textField('e-python', 'Python 解释器', rt.python, '默认使用本章部署环境；通常无需修改') +
    textField('e-pythonpath', 'PYTHONPATH 覆盖层', rt.pythonpath, '通常留空；仅在明确需要覆盖依赖时填写') +
    textField('e-cuda', 'CUDA_VISIBLE_DEVICES', rt.cuda_visible_devices, '留空则继承服务进程') +
    textField('e-hfhome', 'HF_HOME', rt.hf_home, '模型缓存目录') +
    checkField('e-offline', '离线加载', rt.offline !== false, '仅读取本地缓存');
  $id('env-model-fields').innerHTML =
    textField('e-model', '模型目录 / HF 仓库', model.name, '本地目录需含 config.json；仓库名需关闭离线加载', 'wide') +
    selectField('e-device', '设备', model.device || 'auto', [['auto', '自动选择最空闲 GPU'], ...Array.from({ length: 8 }, (_, i) => ['cuda:' + i, 'GPU ' + i]), ['cpu', 'CPU']]) +
    selectField('e-dtype', '数据类型', model.dtype, ['bfloat16', 'float16', 'float32']) +
    selectField('e-finetune', '微调方式', model.finetune, [['lora', 'LoRA'], ['full', '全参数']]) +
    textField('e-lora-r', 'LoRA r', model.lora_r, '仅 LoRA 生效') +
    textField('e-lora-alpha', 'LoRA alpha', model.lora_alpha, '仅 LoRA 生效') +
    checkField('e-chat', '使用 chat 模板', model.use_chat_template) +
    checkField('e-gc', '梯度检查点', model.gradient_checkpointing);
  $id('e-finetune').addEventListener('change', toggleLora);
  $id('e-cuda').addEventListener('change', refreshDevices);
  toggleLora();
  updateModelSummary();
}

async function refreshDevices() {
  if (!$id('e-device')) return;
  try {
    const visibility = $id('e-cuda')?.value.trim();
    const data = await requestJson('api/devices' + (visibility ? '?cuda_visible_devices=' + encodeURIComponent(visibility) : ''));
    const selected = $id('e-device').value || 'auto';
    const devices = data.gpus || [];
    const options = [['auto', '自动选择最空闲 GPU' + (data.auto_device ? ' · ' + data.auto_device : '')], ...devices.map(gpu => [gpu.device || 'cuda:' + gpu.index, 'GPU ' + gpu.index + ' · 空闲 ' + number(Number(gpu.memory_free_mb) / 1024, 1) + ' GiB']), ['cpu', 'CPU']];
    if (!options.some(([value]) => value === selected)) options.splice(1, 0, [selected, selected]);
    $id('e-device').innerHTML = options.map(([value, label]) => '<option value="' + esc(value) + '"' + (value === selected ? ' selected' : '') + '>' + esc(label) + '</option>').join('');
    updateModelSummary();
  } catch (_) { /* Explicit devices and the default auto remain available when telemetry is unavailable. */ }
}

function updateModelSummary() {
  if (!$id('e-model')) return;
  $id('runtime-summary').textContent = $id('e-model').value.split('/').filter(Boolean).pop() +
    ' · ' + $id('e-device').value + ' · ' + $id('e-finetune').value;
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
    (spec.hint ? '<span class="hint">' + esc(spec.hint) + '</span>' : '') + '</div>';
}

function renderFields() {
  const m = S.meta.methods[S.method];
  if (!m) {
    $id('shared-fields').innerHTML = '';
    $id('method-fields').innerHTML = '<p class="empty">选择方法后显示参数。</p>';
    return;
  }
  const preset = PRESETS[S.preset];
  $id('shared-fields').innerHTML = SHARED.map((s) =>
    fieldHtml(s, s.key === 'fraction' ? preset.fraction : s.key === 'alpha' ? 0.01 : ((S.meta.runtime || {}).seed !== undefined ? S.meta.runtime.seed : 42),
      { step: s.step, min: s.min, max: s.max, required: true })).join('');
  const keys = m.allowed.filter((k) => LABELS[k]);
  const defaults = m.defaults || {};
  $id('method-fields').innerHTML = keys.map((k) => {
    const spec = { key: k, label: LABELS[k][0], hint: LABELS[k][1] };
    const override = preset.overrides[k];
    const value = override !== undefined ? override : (defaults[k] !== undefined ? defaults[k] : 1);
    return fieldHtml(spec, value, { filled: override !== undefined });
  }).join('') || '<div class="empty">该方法没有可调参数。</div>';
  const draft = S.drafts[S.method];
  if (draft) for (const [key, value] of Object.entries(draft.values)) {
    const el = $id('f-' + key); if (el) el.value = value;
  }
  renderInfo();
}

function saveDraft() {
  if (!S.method) return;
  const values = {};
  for (const el of document.querySelectorAll('#shared-fields input, #method-fields input')) values[el.dataset.key] = el.value;
  S.drafts[S.method] = { preset: S.preset, values };
}

function applyPreset(name) {
  S.preset = name;
  if (S.method) delete S.drafts[S.method];
  for (const chip of document.querySelectorAll('#presets .chip-btn')) {
    chip.classList.toggle('on', chip.dataset.preset === name);
  }
  renderFields();
  updateRunGate();
}

function collect() {
  const overrides = {};
  for (const el of document.querySelectorAll('#method-fields input')) {
    if (el.value.trim() !== '') overrides[el.dataset.key] = Number(el.value);
  }
  return {
    method: S.method,
    dataset_id: S.datasetId,
    fraction: Number($id('f-fraction').value),
    alpha: Number($id('f-alpha').value),
    seed: Number($id('f-seed').value),
    overrides,
    env: {
      python: $id('e-python').value.trim(),
      pythonpath: $id('e-pythonpath').value.trim(),
      cuda_visible_devices: $id('e-cuda').value.trim(),
      hf_home: $id('e-hfhome').value.trim(),
      offline: $id('e-offline').checked,
      model: {
        name: $id('e-model').value.trim(),
        device: $id('e-device').value.trim(),
        dtype: $id('e-dtype').value,
        finetune: $id('e-finetune').value,
        lora_r: Number($id('e-lora-r').value),
        lora_alpha: Number($id('e-lora-alpha').value),
        lora_dropout: 0.05,
        use_chat_template: $id('e-chat').checked,
        gradient_checkpointing: $id('e-gc').checked,
      },
    },
  };
}

const stateName = status => ({ running: '运行中', done: '已完成', failed: '失败', stopped: '已停止', interrupted: '已中断' })[status] || status;
const number = (value, digits = 3) => Number.isFinite(value) ? String(Number(value.toFixed(digits))) : '—';
const modelName = value => String(value || '').split('/').filter(Boolean).pop() || '未记录模型';
const reportUrl = id => 'api/job/' + encodeURIComponent(id) + '/report';

async function requestJson(url, options) {
  const response = await fetch(url, options);
  let data;
  try { data = await response.json(); } catch (_) { throw new Error('服务返回了无效数据（HTTP ' + response.status + '）'); }
  if (response.ok === false || (data.error && !data.id)) {
    const error = new Error(data.error || 'HTTP ' + response.status);
    error.active = data.active; throw error;
  }
  return data;
}

function clearResult(message) {
  S.reportFor = null; S.reportPending = null;
  $id('metrics').innerHTML = ''; $id('live-chart').innerHTML = '';
  for (const id of ['report-source', 'train-summary', 'json-details', 'evidence-details']) $id(id).hidden = true;
  $id('live-evidence').hidden = false; $id('evidence-empty').hidden = false;
  $id('live-chart-wrap').hidden = true;
  $id('evidence-note').textContent = ''; $id('chart-note').textContent = ''; $id('evidence-badge').textContent = '';
  $id('evidence-title').textContent = '检测证据'; $id('live-evidence-table').innerHTML = '';
  $id('json').textContent = ''; $id('open-btn').disabled = true;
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
  details.hidden = !running; details.open = running;
  $id('log-empty').hidden = running;
  log.hidden = false; log.textContent = running ? '等待实验日志…' : ''; log.scrollTop = 0;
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
  const stream = new EventSource('api/job/' + encodeURIComponent(id) + '/events?offset=' + S.streamOffset);
  S.stream = stream;
  const current = () => S.stream === stream && S.job === id && S.view === view;
  $id('stream-state').textContent = '正在连接日志流…';
  stream.onopen = () => { if (current()) { S.streamOpen = true; $id('stream-state').textContent = S.running ? '日志实时连接' : '正在读取完整日志…'; } };
  stream.addEventListener('log', event => {
    if (!current()) return;
    try {
      const data = JSON.parse(event.data);
      if (!Number.isFinite(data.offset) || data.offset <= S.streamOffset) return;
      S.streamText += data.text || ''; S.streamOffset = data.offset;
      const details = $id('log-details'); if (details.hidden || !S.logHasContent) details.open = true; details.hidden = false;
      $id('log-empty').hidden = true; $id('log').textContent = S.streamText;
      S.logHasContent = Boolean(S.streamText); followLatestLog();
    } catch (_) { /* A later status poll can still recover the job. */ }
  });
  for (const name of ['status', 'done']) stream.addEventListener(name, event => {
    if (!current()) return;
    try {
      const job = JSON.parse(event.data);
      if (job.id !== id) return;
      if (name === 'done') { S.streamComplete = true; closeLogStream('日志已完整读取'); }
      poll(job);
    } catch (_) { /* Polling remains available. */ }
  });
  stream.onerror = () => {
    if (!current()) return;
    closeLogStream('日志连接中断，正在续接…');
    if (S.job === id && S.view === view && !S.streamComplete) S.streamRetry = setTimeout(() => {
      S.streamRetry = null; if (S.job === id && S.view === view && !S.streamComplete) startLogStream(id);
    }, 2000);
  };
}

function renderLog(job) {
  const details = $id('log-details'), log = $id('log');
  const text = S.streamJob === job.id && S.streamText ? S.streamText : job.log_tail;
  if (text) {
    if (details.hidden || !S.logHasContent) details.open = true;
    details.hidden = false; $id('log-empty').hidden = true; log.hidden = false;
    if (log.textContent !== text) log.textContent = text;
    S.logHasContent = true;
  } else if (job.status === 'running') {
    details.hidden = false; $id('log-empty').hidden = true;
    if (!S.logHasContent) { details.open = true; log.textContent = '等待实验日志…'; }
  } else if (!S.logHasContent) {
    details.hidden = true; $id('log-empty').hidden = false; log.textContent = '';
  }
  followLatestLog();
}

function renderHistory() {
  $id('history-select').innerHTML = '<option value="">选择实验记录</option>' + S.history.map(job =>
    '<option value="' + esc(job.id) + '"' + (job.id === S.job ? ' selected' : '') + '>' +
    esc(job.id + ' · ' + stateName(job.status) + ' · ' + modelName(job.model)) + '</option>').join('');
  $id('history-select').disabled = S.running || S.submitting;
}

async function loadHistory(selectInitial = false) {
  $id('history-refresh').disabled = true;
  try {
    const data = await requestJson('api/history?limit=100');
    S.history = data.jobs || [];
    renderHistory();
    $id('history-message').textContent = S.history.length ? S.history.length + ' 条实验记录' : '尚无实验记录。';
    if (selectInitial && !S.job && !S.submitting) {
      const initial = S.history.find(job => job.id === data.active_id) || S.history.find(job => job.has_report);
      if (initial) selectJob(initial.id);
    }
  } catch (err) {
    $id('history-message').textContent = '实验记录读取失败：' + err.message;
    if (!S.history.length) $id('history-select').innerHTML = '<option value="">记录读取失败</option>';
  } finally { $id('history-refresh').disabled = false; }
}

function selectJob(id) {
  if (!id || S.submitting) return;
  clearTimeout(S.timer); resetLogStream(); S.view++; S.job = id; S.failures = 0;
  const known = S.history.find(job => job.id === id);
  S.running = known?.status === 'running';
  clearResult('正在读取实验报告…');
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
  clearResult('实验进行中；检测完成后显示本次报告。');
  resetLog(true); $id('retry-btn').hidden = true;
  $id('status').textContent = '正在提交…';
  try {
    const data = await requestJson('api/run', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    S.job = data.id; S.submitting = false;
    $id('stop-btn').disabled = false;
    $id('status').textContent = '实验已启动：' + data.id;
    refreshModelStatus();
    loadHistory(); poll();
  } catch (err) {
    S.submitting = false;
    if (err.active) {
      S.history = [{ id: err.active, status: 'running' }, ...S.history.filter(job => job.id !== err.active)];
      selectJob(err.active);
      $id('history-message').textContent = '已连接正在运行的实验。';
      return;
    }
    $id('status').innerHTML = '<b class="err">提交失败：</b>' + esc(err.message);
    $id('live-result-summary').textContent = '提交未成功。';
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
    $id('status').innerHTML = (job.historical ? '历史实验 ' : '实验 ') + '<b>' + esc(job.id) + '</b> · <b>' + esc(stateName(job.status)) + '</b> · 耗时 ' + number(job.elapsed, 1) + ' s' +
      (job.model ? '<br/>模型 ' + esc(modelName(job.model)) + ' · ' + esc(S.meta?.methods?.[job.method]?.family || job.method || '') + ' · ρ=' + esc(job.fraction ?? '—') + ' · seed ' + esc(job.seed ?? '—') + (job.device ? ' · ' + esc(job.device) : '') : '') +
      (job.error ? '<br/><span class="err">' + esc(job.error) + '</span>' : '');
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
          $id('live-result-summary').textContent = '报告读取失败：' + err.message;
          $id('retry-btn').hidden = false;
        } finally { if (S.reportPending === pending) S.reportPending = null; }
      }
    } else {
      $id('live-result-summary').textContent = S.running ? '实验进行中；检测完成后显示本次报告。' :
        (job.error || (stateName(job.status) + '，未生成检测报告。'));
    }
    if (S.running && current()) S.timer = setTimeout(poll, S.streamOpen ? 10000 : 2000);
  } catch (err) {
    if (!current()) return;
    S.failures++;
    $id('status').innerHTML = '<span class="err">状态读取失败：' + esc(err.message) + '</span> · 保留当前实验与日志，正在重试（' + S.failures + '）';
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
    $id('status').innerHTML = '<span class="err">停止失败：' + esc(err.message) + '</span>';
    $id('stop-btn').disabled = false; $id('retry-btn').hidden = false;
  }
}

function renderReport(rep, job) {
  const det = rep.detection || {};
  const method = { ...DataMarkResults.getMethod(rep.method),
    name: rep.family || S.meta?.methods?.[rep.method]?.family || DataMarkResults.getMethod(rep.method).name };
  const condition = { label: 'ρ = ' + (rep.fraction ?? '—'), fraction: rep.fraction };
  const record = { ...det, p: det.p_value ?? det.p, evidence: det.detail?.evidence,
    null_mode: rep.fraction === 0 && ['canary_memory', 'version_pair'].includes(rep.method) };
  DataMarkResults.renderDetection({ summary: $id('live-result-summary'), metrics: $id('metrics') }, record, { method, condition });
  renderEvidence(record, method, condition);
  const when = job.started ? new Date(job.started * 1000).toLocaleString('zh-CN', { hour12: false }) : job.id;
  $id('report-source').hidden = false;
  $id('report-source').textContent = (job.historical ? '历史实验' : '本次实验') + ' · ' + when + ' · 模型 ' + modelName(rep.model || job.model) +
    ' · ' + (rep.n_train_texts ?? '—') + ' 条训练文本 · 耗时 ' + number(rep.elapsed_sec ?? job.elapsed, 1) + ' s';
  const train = rep.train || {};
  $id('train-summary').hidden = false;
  $id('train-summary').innerHTML = [['训练步数', train.steps], ['训练轮数', train.epochs], ['最终 loss', train.final_loss], ['平均 loss', train.mean_loss]]
    .map(([label, value]) => '<span>' + label + ' <b>' + number(value, 4) + '</b></span>').join('');
  $id('json').hidden = false; $id('json').textContent = JSON.stringify(rep, null, 2);
  $id('json-details').hidden = false; $id('open-btn').disabled = false;
}

function renderEvidence(record, method, condition) {
  $id('live-evidence').hidden = false;
  const available = Boolean(record.evidence || record.detail?.evidence);
  $id('live-chart-wrap').hidden = !available;
  $id('evidence-empty').hidden = available;
  $id('evidence-details').hidden = !available;
  DataMarkResults.renderEvidence({ chart: $id('live-chart'), table: $id('live-evidence-table'),
    title: $id('evidence-title'), caption: $id('evidence-note'), note: $id('chart-note'), badge: $id('evidence-badge') }, record, { method, condition });
}

function updateRunGate() {
  let reason = '';
  if (!S.ready) reason = '正在读取实验配置；请稍候。';
  else if (S.datasetBusy) reason = '正在准备数据集；请稍候。';
  else if (!S.method) reason = '请选择一种水印方法后开始。';
  else if (S.running) reason = '已有实验在运行；日志会持续更新。';
  else if ($id('f-alpha') && !(Number($id('f-alpha').value) > 0 && Number($id('f-alpha').value) < 1)) reason = '显著性水平 α 需大于 0 且小于 1。';
  else if ((S.datasets.find(data => data.id === S.datasetId) || S.meta.dataset || {}).error) reason = (S.datasets.find(data => data.id === S.datasetId) || S.meta.dataset).error;
  else if (!$id('e-model').value.trim() || !$id('e-python').value.trim()) reason = '请先配置模型与 Python 解释器。';
  else {
    const numeric = [...document.querySelectorAll('#shared-fields input, #method-fields input')];
    if (numeric.some(el => !el.checkValidity() || (el.value !== '' && !Number.isFinite(Number(el.value))))) {
      reason = '请填写有效的数值参数；ρ 应在 0–1 之间，随机种子应为非负整数。';
    }
    if ($id('e-finetune').value === 'lora' && ['e-lora-r', 'e-lora-alpha'].some(id => {
      const value = Number($id(id).value);
      return !$id(id).value.trim() || !Number.isFinite(value) || value <= 0;
    })) reason = 'LoRA r 与 alpha 应为正数。';
  }
  $id('run-btn').disabled = Boolean(reason);
  $id('run-hint').textContent = reason;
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
$id('live-app').addEventListener('input', () => { updateRunGate(); updateModelSummary(); });
$id('live-app').addEventListener('change', () => { updateRunGate(); updateModelSummary(); });

$id('run-btn').addEventListener('click', run);
$id('stop-btn').addEventListener('click', stop);
$id('retry-btn').addEventListener('click', () => poll());
$id('history-refresh').addEventListener('click', () => loadHistory(!S.job));
$id('history-select').addEventListener('change', event => { if (!S.running && !S.submitting) selectJob(event.target.value); });
$id('dataset-select').addEventListener('change', event => { S.datasetId = event.target.value; renderDataset(); updateRunGate(); });
for (const kind of ['import', 'generate']) {
  $id('dataset-' + kind + '-toggle').addEventListener('click', () => toggleDatasetForm(kind));
  $id('dataset-' + kind + '-btn').addEventListener('click', () => createDataset(kind));
}
$id('open-btn').addEventListener('click', () => {
  if (S.job) window.open('api/job/' + encodeURIComponent(S.job) + '/report', '_blank');
});
for (const chip of document.querySelectorAll('#presets .chip-btn')) {
  chip.addEventListener('click', () => applyPreset(chip.dataset.preset));
}
metaLoad();
