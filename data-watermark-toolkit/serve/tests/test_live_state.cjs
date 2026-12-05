/* Exercise the real frontend through buttons/selects with controlled HTTP timing.
 * No backend process or model is started. Run: node serve/tests/test_live_state.cjs
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const staticDir = path.join(__dirname, '../static');
const { mount: mountReplay, chooseMethod: replayMethod, chooseCondition: replayCondition, installPickerDOM, i18nScript } = require('./test_preset.cjs');
const methodsSource = fs.readFileSync(path.join(staticDir, 'methods.js'), 'utf8');
const resultsSource = fs.readFileSync(path.join(staticDir, 'results.js'), 'utf8');
const source = fs.readFileSync(path.join(staticDir, 'app.js'), 'utf8');
const appSource = source;
const html = fs.readFileSync(path.join(staticDir, 'index.html'), 'utf8');
const snapshot = JSON.parse(fs.readFileSync(path.join(__dirname, '../../demo/llm/webdemo/real_demo.json'), 'utf8'));
const flush = () => new Promise(setImmediate);
const decode = value => String(value).replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
const attributes = text => Object.fromEntries([...text.matchAll(/([\w-]+)(?:="([^"]*)")?/g)].map(match => [match[1], decode(match[2] ?? '')]));

function createHarness(options = {}) {
  const nodes = new Map(), calls = [], timers = new Map(), documentEvents = {};
  let timerId = 0;
  class Element {
    constructor(tag = 'div', attrs = {}) {
      this.tag = tag; this.attrs = attrs; this.children = []; this.events = {};
      this.dataset = Object.fromEntries(Object.entries(attrs).filter(([key]) => key.startsWith('data-')).map(([key, value]) => [key.slice(5), value]));
      this.style = {}; this.hidden = 'hidden' in attrs; this.disabled = 'disabled' in attrs;
      this.checked = 'checked' in attrs; this.open = 'open' in attrs; this.value = attrs.value ?? '';
      this.className = attrs.class || ''; this._html = ''; this._text = '';
      this.scrollHeight = 100; this.scrollTop = 0; this.clientHeight = 100;
      this.classList = { toggle() {} };
      if (attrs.id) nodes.set(attrs.id, this);
    }
    set innerHTML(value) {
      const remove = node => { if (node.attrs.id) nodes.delete(node.attrs.id); node.children.forEach(remove); };
      this.children.forEach(remove); this.children = []; this._html = value; this._text = '';
      // Dynamic runtime/parameter fields are the only HTML-created controls.
      for (const match of value.matchAll(/<input\b([^>]*)>|<select\b([^>]*)>([\s\S]*?)<\/select>/g)) {
        const tag = match[1] === undefined ? 'select' : 'input';
        const attrs = attributes(match[1] ?? match[2]);
        const child = new Element(tag, attrs);
        if (tag === 'select') {
          const options = [...(match[3] || '').matchAll(/<option\b([^>]*)>/g)].map(option => attributes(option[1]));
          child.value = (options.find(option => 'selected' in option) || options[0] || {}).value || '';
        }
        this.appendChild(child);
      }
      if (this.tag === 'select') {
        const options = [...value.matchAll(/<option\b([^>]*)>/g)].map(option => attributes(option[1]));
        this.value = (options.find(option => 'selected' in option) || options[0] || {}).value || '';
      }
    }
    get innerHTML() { return this._html || this._text || this.children.map(child => child.outerHTML).join(''); }
    get outerHTML() { return '<' + this.tag + Object.entries(this.attrs).map(([key, value]) => ' ' + key + '=\"' + value + '\"').join('') + '>' + this.innerHTML + '</' + this.tag + '>'; }
    set textContent(value) {
      this._text = String(value); this._html = ''; this.children = [];
      if (this.attrs.id === 'log') {
        this.scrollHeight = Math.max(this.clientHeight, this._text.split('\n').length * 20);
        this.scrollTop = this.scrollTop;
      }
    }
    get textContent() { return this._text || decode(this._html.replace(/<[^>]*>/g, '')) || this.children.map(child => child.textContent).join(''); }
    get scrollTop() { return this._scrollTop || 0; }
    set scrollTop(value) {
      const max = Math.max(0, (this.scrollHeight || 0) - (this.clientHeight || 0));
      this._scrollTop = this.attrs.id === 'log' ? Math.max(0, Math.min(Number(value), max)) : Number(value);
    }
    appendChild(child) { child.parent = this; this.children.push(child); return child; }
    setAttribute(key, value) { this.attrs[key] = String(value); }
    getAttribute(key) { return this.attrs[key]; }
    addEventListener(event, fn) { (this.events[event] ||= []).push(fn); }
    dispatch(event) { if (this.disabled) return; const value = { target: this, currentTarget: this, preventDefault() {}, stopPropagation() {} }; this['on' + event]?.(value); for (const fn of this.events[event] || []) fn(value); }
    click() { this.dispatch('click'); }
    closest() { return this.parent || this; }
    querySelectorAll(selector) {
      const all = []; const walk = node => { for (const child of node.children) { all.push(child); walk(child); } }; walk(this);
      return all.filter(node => selector === 'details[open]' ? node.tag === 'details' && node.open : node.tag === selector);
    }
    checkValidity() {
      if (!this.value.trim()) return !('required' in this.attrs);
      const value = Number(this.value); if (!Number.isFinite(value)) return false;
      if ('min' in this.attrs && value < Number(this.attrs.min)) return false;
      if ('max' in this.attrs && value > Number(this.attrs.max)) return false;
      if (this.attrs.step && this.attrs.step !== 'any') {
        const steps = (value - Number(this.attrs.min || 0)) / Number(this.attrs.step);
        if (Math.abs(steps - Math.round(steps)) > 1e-8) return false;
      }
      return true;
    }
  }
  for (const match of html.matchAll(/<([a-z][\w-]*)\b([^>]*\bid="[^"]+"[^>]*)>/g)) new Element(match[1], attributes(match[2]));
  const node = id => { const found = nodes.get(id); assert(found, 'Unknown DOM node: ' + id); return found; };
  node('deployed-model-options').textContent = html.match(/id="deployed-model-options">([\s\S]*?)<\/script>/)[1];
  for (const match of html.matchAll(/<button\b([^>]*data-preset="[^"]+"[^>]*)>/g)) node('presets').appendChild(new Element('button', attributes(match[1])));
  node('live-app').hidden = false;
  const document = {
    getElementById: id => nodes.get(id) || null,
    createElement: tag => new Element(tag), createElementNS: (_, tag) => new Element(tag),
    addEventListener(event, fn) { (documentEvents[event] ||= []).push(fn); },
    dispatchEvent(event) { for (const fn of documentEvents[event.type] || []) fn(event); },
    querySelectorAll(selector) {
      if (selector === '#presets .chip-btn') return node('presets').children;
      return selector.split(',').flatMap(part => {
        const match = part.trim().match(/^#([\w-]+) input$/); assert(match, 'Unexpected selector: ' + part);
        return node(match[1]).querySelectorAll('input');
      });
    },
  };
  const window = { open() {} };
  installPickerDOM(Element, document, window, [...nodes.values()]);
  const context = vm.createContext({ document, window, console,
    clearTimeout: id => timers.delete(id),
    setTimeout: (fn, delay) => { const id = ++timerId; timers.set(id, { fn, delay }); return id; },
    fetch: (url, options = {}) => new Promise((resolve, reject) => calls.push({ url, options, resolve, reject, pending: true })),
  });
  const streams = [];
  if (options.streaming) context.EventSource = class {
    constructor(url) { this.url = url; this.events = {}; this.closed = false; streams.push(this); }
    addEventListener(name, fn) { this.events[name] = fn; }
    close() { this.closed = true; }
    emit(name, data) { this.events[name]?.({ data: JSON.stringify(data) }); }
  };
  context.Lang = { lang: () => options.language || 'zh', apiFetch: context.fetch };
  vm.runInContext(i18nScript, context, { filename: 'i18n.js' });
  vm.runInContext(methodsSource, context, { filename: 'methods.js' });
  vm.runInContext(resultsSource, context, { filename: 'results.js' });
  vm.runInContext(source, context, { filename: 'app.js' });
  const pending = url => { const request = calls.find(call => call.pending && call.url === url); assert(request, 'No pending HTTP request for ' + url); return request; };
  return { node, calls, timers, streams,
    mode(mode) { node('live-app').hidden = mode !== 'live'; document.dispatchEvent({ type: 'datamark-mode-change', detail: { mode } }); },
    async respond(url, data, status = 200) { const request = pending(url); request.pending = false; request.resolve({ ok: status >= 200 && status < 300, status, json: async () => data }); await flush(); },
    async reject(url, message) { const request = pending(url); request.pending = false; request.reject(new Error(message)); await flush(); },
    async timer() { const entry = timers.entries().next().value; assert(entry, 'No scheduled retry'); timers.delete(entry[0]); entry[1].fn(); await flush(); return entry[1].delay; },
    select(id) { const select = node('history-select'); assert.equal(select.disabled, false); select.value = id; select.dispatch('change'); },
    method(name) {
      const item = Object.entries(metadata.methods).find(([, method]) => method.family.includes(name));
      assert(item, 'Unknown method: ' + name);
      node('methods').querySelectorAll('.dm-access-filter').find(button => button.dataset.access === item[1].access).click();
      const button = node('methods').querySelectorAll('.dm-method-choice[data-method]').find(btn => btn.dataset.method === item[0]);
      assert(button, 'Method is visible in its access category: ' + name); button.click();
      assert.equal(node('methods').querySelectorAll('.dm-method-choice[data-method]').find(btn => btn.attrs['aria-pressed'] === 'true').dataset.method, item[0]);
    },
  };
}

const metadata = {
  methods: {
    canary_memory: { family: '数据集记忆', access: 'white-box', reference: 'Fixture A', allowed: ['repeats'], defaults: { repeats: 5 } },
    token_statistics: { family: '分布统计', access: 'gray-box', reference: 'Fixture B', allowed: ['delta'], defaults: { delta: 2 } },
    fictitious_knowledge: { family: '语义知识型', access: 'black-box', reference: 'Fixture C',
      allowed: ['n_entities', 'n_attributes', 'passage_tokens'], defaults: { n_entities: 4, n_attributes: 4, passage_tokens: 90 },
      limits: { n_entities: { min: 1, max: 16, step: 1 }, n_attributes: { min: 1, max: 8, step: 1 } } },
  },
  dataset: { protected_count: 2, samples: [{ doc_id: 'doc-1', text: '真实输入样例' }] },
  runtime: { python: '/env/bin/python', seed: 42, model: { name: '/models/Qwen', device: 'cuda:0', dtype: 'bfloat16', finetune: 'lora', lora_r: 8, lora_alpha: 16 } },
};
const job = (id, status = 'done', more = {}) => ({ id, status, elapsed: 10, model: '/models/Qwen', has_report: status === 'done', historical: true, ...more });
const report = label => ({ method: 'canary_memory', family: label, fraction: .5, seed: 42, model: '/models/Qwen',
  train: { steps: 10, epochs: 1, final_loss: .5 }, detection: { p_value: .001, alpha: .01, decision: 'watermarked', score: 1, n: 2, detail: { evidence: { kind: 'pairs', pairs: [{ doc_id: 'doc-1', member: 1, control: 2, delta: 1 }] } } } });
async function boot(history = { jobs: [] }, options = {}, meta = metadata) {
  const ui = createHarness(options);
  await ui.respond('api/meta', structuredClone(meta));
  assert.doesNotMatch(ui.node('env-info').textContent, /配置读取失败/, ui.node('env-info').textContent);
  await ui.respond('api/history?limit=100', history);
  return ui;
}
async function complete(ui, id, label = id) { await ui.respond('api/job?id=' + id, job(id)); await ui.respond('api/job/' + id + '/report', report(label)); }

async function liveLayoutContract() {
  assert(html.includes('configuration-left'), 'data and methods share the left column');
  assert(!/<details[^>]*id="parameter-details"/.test(html), 'parameters remain visible without a disclosure');
  for (const id of ['presets', 'shared-fields', 'method-fields', 'dataset-import-form']) assert(html.includes('id="' + id + '"'));
  const runtime = html.slice(html.indexOf('id="runtime-card"'), html.indexOf('class="configuration-grid"'));
  assert.match(runtime, /<\/summary>[\s\S]*?id="e-model-select"[\s\S]*?id="env-model-fields"[\s\S]*?<details class="advanced-runtime"[\s\S]*?id="output-dir"/);
  assert.doesNotMatch(runtime, /id="(?:training-fields|finetune-fields)"/);
  assert.match(html, /class="card rd-panel panel-training"[\s\S]*?id="training-fields"[\s\S]*?id="finetune-fields"[\s\S]*?class="card rd-panel panel-execution"[\s\S]*?id="run-btn"[\s\S]*?id="stop-btn"[\s\S]*?class="card rd-panel panel-output"/);
  assert.match(html, /class="card-heading log-heading"[\s\S]*?id="history-select"/);
  assert.match(html, /id="log-details" class="report-details" open[\s\S]*?flow.initialize[\s\S]*?flow.embed[\s\S]*?flow.train[\s\S]*?flow.detect[\s\S]*?flow.results/);
  const parameters = html.slice(html.indexOf('id="parameter-details"'), html.indexOf('id="semantic-preview"'));
  assert.doesNotMatch(parameters, /id="(?:training-fields|finetune-fields)"/);
  assert(!html.includes('dataset-generate'), 'dataset panel has no generation controls');
  assert(!appSource.includes('dataset-generate'), 'frontend has no stale generation bindings');
  assert(!appSource.includes('api/datasets/generate'), 'frontend has no dataset generation action');
  assert(!/class=["']hint["']/.test(appSource), 'parameter helpers do not generate explanatory small print');
  for (const obsolete of ['UTF-8 JSONL，一行一条记录', '最多 10 MiB / 10,000 条', '小样本仅供演示', '"doc_id":"my-doc-001"']) assert(!html.includes(obsolete), 'dataset rules stay in the downloadable specification');
  const ui = await boot();
  assert.match(ui.node('e-model-select').innerHTML, /Qwen3\.5-4B/, 'deployed models are available when older metadata omits the inventory');
  assert.equal(ui.node('runtime-card').open, false, 'model settings start collapsed');
  assert.equal(ui.node('output-dir').readOnly, true, 'legacy servers cannot accept an edited output path');
  assert.equal(ui.node('log-details').open, true, 'run log starts expanded');
  assert.equal(ui.node('methods').querySelectorAll('.dm-method-choice').length, 1, 'default white-box category only shows its method');
  ui.node('methods').querySelectorAll('.dm-access-filter').find(button => button.dataset.access === 'gray-box').click();
  assert.equal(ui.node('methods').querySelectorAll('.dm-method-choice').length, 1);
  assert.equal(ui.node('method-count').textContent, String(Object.keys(metadata.methods).length));
  assert(ui.node('f-delta'), 'category switch itself selects its method and updates parameters');
  assert.equal(ui.node('e-finetune').value, 'full', 'category switch updates method-specific training mode');
  ui.method('分布统计');
  assert(ui.node('f-delta'), 'selected method parameters are immediately available');
  assert.equal(ui.node('live-chart-wrap').hidden, true, 'unrun experiments have no empty chart frame');
}

async function liveModelSelectionUsesSelectedCheckpoint() {
  const ui = createHarness();
  const available = [
    { name: '/models/Qwen', label: 'Qwen' },
    { name: '/models/SmolLM2-135M-Instruct', label: 'SmolLM2-135M-Instruct' },
  ];
  await ui.respond('api/meta', { ...structuredClone(metadata), model_options: available });
  await ui.respond('api/history?limit=100', { jobs: [] });
  const picker = ui.node('e-model-select');
  assert.equal(picker.disabled, false);
  assert.equal(picker.value, available[0].name);
  assert.match(picker.innerHTML, /SmolLM2-135M-Instruct/);
  assert.equal(ui.node('env-custom-model').hidden, true);
  const choose = value => {
    picker.value = value;
    picker.dispatch('change');
    ui.node('live-app').dispatch('change');
  };
  choose(available[1].name);
  assert.match(ui.node('env-info').textContent, /SmolLM2-135M-Instruct/);
  ui.node('run-btn').click();
  assert.equal(JSON.parse(ui.calls.find(call => call.url === 'api/run').options.body).env.model.name, available[1].name);
  await ui.respond('api/run', { error: 'controlled rejection' }, 503);
  choose('');
  assert.equal(ui.node('env-custom-model').hidden, false);
  assert.equal(ui.node('run-btn').disabled, true);
  ui.node('e-model-source').value = 'hf'; ui.node('e-model-source').dispatch('change');
  ui.node('e-model-hf').value = 'example/CustomModel';
  ui.node('live-app').dispatch('input');
  ui.node('run-btn').click();
  assert.equal(JSON.parse(ui.calls.findLast(call => call.url === 'api/run').options.body).env.model.name, 'example/CustomModel');
  await ui.respond('api/run', { error: 'controlled rejection' }, 503);
}

async function readingModelAndBudgetFlow() {
  const ui = createHarness();
  const meta = structuredClone(metadata);
  meta.methods.token_statistics.allowed = ['detect_max_input_tokens', 'max_new_tokens', 'gamma', 'delta', 'window_k', 'epochs'];
  meta.methods.token_statistics.defaults = { detect_max_input_tokens: 4096, max_new_tokens: 256, gamma: .25, delta: 3, window_k: 2, epochs: 4 };
  await ui.respond('api/meta', meta);
  await ui.respond('api/history?limit=100', { jobs: [] });
  assert.equal(ui.node('rewrite-model-field').hidden, true);
  ui.method('分布统计');
  assert.equal(ui.node('rewrite-model-field').hidden, false);
  assert.equal(ui.node('student-model-label').textContent, '学生模型来源');
  assert.equal(ui.node('f-detect_max_input_tokens').value, '4096');
  assert.equal(ui.node('f-max_new_tokens').value, '256');
  assert.doesNotMatch(ui.node('method-fields').innerHTML, /n_watermarked_texts|detect_tokens/);
  const rewrite = ui.node('e-rewrite-select');
  ui.node('e-rewrite-source').value = 'local'; ui.node('e-rewrite-source').dispatch('change');
  rewrite.value = '__custom__'; rewrite.dispatch('change');
  assert.equal(ui.node('env-rewrite-custom').hidden, false);
  ui.node('e-rewrite-model').value = '/models/Teacher';
  ui.node('f-delta').value = '1.7'; ui.node('f-epochs').value = '2';
  ui.node('f-seed').value = '731'; ui.node('f-alpha').value = '.02';
  ui.node('f-detect_max_input_tokens').value = '3072';
  ui.node('presets').children.find(button => button.dataset.preset === 'weak').click();
  assert.equal(ui.node('f-fraction').value, '0.1');
  for (const [name, value] of [['delta', '1.7'], ['epochs', '2'], ['seed', '731'], ['alpha', '.02'], ['detect_max_input_tokens', '3072']])
    assert.equal(ui.node('f-' + name).value, value, 'reading presets only change rho');
  ui.method('数据集记忆');
  assert.equal(ui.node('rewrite-model-field').hidden, true);
  assert.equal(ui.node('env-rewrite-custom').hidden, true);
  ui.method('分布统计');
  assert.equal(rewrite.value, '__custom__');
  assert.equal(ui.node('e-rewrite-model').value, '/models/Teacher');
  ui.node('f-detect_max_input_tokens').value = '1.5'; ui.node('live-app').dispatch('input');
  assert.equal(ui.node('run-btn').disabled, true, 'reading input budget is an integer');
  ui.node('f-detect_max_input_tokens').value = '3072';
  ui.node('presets').children.find(button => button.dataset.preset === 'clean').click();
  ui.node('run-btn').click();
  const body = JSON.parse(ui.calls.find(call => call.url === 'api/run').options.body);
  assert.equal(body.fraction, 0, 'zero-rho experiments still submit the independent reading budget');
  assert.equal(body.env.rewrite_model, '/models/Teacher');
  assert.equal(body.overrides.detect_max_input_tokens, 3072);
  assert.equal(body.overrides.delta, 1.7);
  await ui.respond('api/run', { error: 'controlled rejection' }, 503);
  ui.node('e-rewrite-source').value = 'follow'; ui.node('e-rewrite-source').dispatch('change');
  ui.node('e-model-select').value = '/models/NewStudent';
  ui.node('live-app').dispatch('change'); ui.node('run-btn').click();
  const follow = JSON.parse(ui.calls.findLast(call => call.url === 'api/run').options.body);
  assert.equal(follow.env.rewrite_model, '/models/NewStudent', 'follow mode resolves the current student path at submit time');
  await ui.respond('api/run', { error: 'controlled rejection' }, 503);
}

async function readingEvidenceAndEmptyScoresAreDistinct() {
  const ui = await boot({ jobs: [job('reading'), job('empty-reading')] });
  const rep = {
    method: 'token_statistics', family: '分布统计型', fraction: 0, model: '/models/Student',
    protocol_version: 'maryland-reading-v1', rewrite_model: { name: '/models/Teacher' },
    actual_fraction: 0, selected_count: 0, reading_count: 2, overlap_count: 0,
    detection: { n: 4, score: .5, p_value: .003, alpha: .01, detail: {
      protocol_version: 'maryland-reading-v1', requested_budget: 4096, input_token_count: 120,
      evidence: { kind: 'cumulative', reading_mode: true, scoring: 'student_next_token', gamma: .25,
        flags: [1, 1, 1, 0], true_rate: .75, control_rate: .25,
        items: [{ doc_id: 'd1', text: '本次现场生成的 KGW 改写', green: 3, n: 4, input_tokens: 120, full_token_count: 180, truncated: true }] },
    } },
  };
  await ui.respond('api/job?id=reading', job('reading'));
  await ui.respond('api/job/reading/report', rep);
  assert.match(ui.node('evidence-title').textContent, /学生预测 green/);
  assert.match(ui.node('live-chart').textContent, /累计有效预测位置/);
  assert.doesNotMatch(ui.node('live-chart').textContent, /控制密钥/);
  assert.match(ui.node('live-evidence-table').innerHTML, /reading 输入改写.*本次现场生成的 KGW 改写/);
  assert.match(ui.node('live-evidence-table').innerHTML, /实际输入 token.*已按检测预算截断/);
  assert.match(ui.node('metrics').innerHTML, /有效评分位置/);
  const summary = ui.node('reading-run-summary');
  assert.equal(summary.hidden, false);
  assert.match(summary.textContent, /Teacher.*Student.*实际水印比例0.*训练替换记录0.*输入 token 预算4096.*实际输入 token120/);
  ui.select('empty-reading');
  await ui.respond('api/job?id=empty-reading', job('empty-reading'));
  const empty = structuredClone(rep); empty.detection.n = 0; empty.detection.p_value = null;
  empty.detection.detail.evidence.flags = [];
  await ui.respond('api/job/empty-reading/report', empty);
  assert.match(ui.node('live-result-summary').textContent, /无法评分/);
  assert.equal(ui.node('live-result-summary').attrs['data-decision'], 'unknown');
  assert.match(ui.node('live-chart').textContent, /没有有效评分位置/);
}

async function stampPrivateVersionsAreEditableAndVisible() {
  const ui = createHarness();
  const meta = structuredClone(metadata);
  meta.methods = { version_pair: { family: '版本对照型', access: 'white-box',
    allowed: ['private_versions', 'delta'], defaults: { private_versions: 3, delta: 1.5 } } };
  await ui.respond('api/meta', meta);
  await ui.respond('api/history?limit=100', { jobs: [] });
  assert.equal(ui.node('f-private_versions').value, '3');
  ui.node('f-private_versions').value = '1.5';
  ui.node('live-app').dispatch('input');
  assert.equal(ui.node('run-btn').disabled, true);
  ui.node('f-private_versions').value = '5';
  ui.node('f-delta').value = '0.8';
  ui.node('live-app').dispatch('input');
  ui.node('run-btn').click();
  const body = JSON.parse(ui.calls.find(call => call.url === 'api/run').options.body);
  assert.deepEqual(body.overrides, { private_versions: 5, delta: 0.8 });
  await ui.respond('api/run', { error: 'controlled rejection' }, 503);
  assert.equal(ui.node('f-private_versions').value, '5');
  ui.node('history-refresh').click();
  await ui.respond('api/history?limit=100', { jobs: [job('stamp-multi')] });
  await ui.respond('api/job?id=stamp-multi', job('stamp-multi'));
  const rep = report('版本对照型');
  rep.method = 'version_pair';
  rep.detection.detail.outlier_processing = { method: 'winsorize_ppl_columns', per_tail_count: 1 };
  rep.detection.detail.test_ppl_public_mean = 1.5;
  rep.detection.detail.test_ppl_private_mean = 3;
  rep.detection.detail.evidence = { kind: 'scatter', points: [{ doc_id: 'd1',
    public_ppl: 2, private_ppl: 4, diff: -2, private_versions: 3,
    test_public_ppl: 1.5, test_private_ppl: 3, test_diff: -1.5,
    private_examples: [{ text: '私藏一', ppl: 3, test_ppl: 2 },
      { text: '私藏二', ppl: 4, test_ppl: 3 }, { text: '私藏三', ppl: 5, test_ppl: 4 }] }] };
  await ui.respond('api/job/stamp-multi/report', rep);
  assert.match(ui.node('live-chart').textContent, /私藏版平均 PPL/);
  assert.match(ui.node('live-chart').textContent, /限幅后/);
  assert.match(ui.node('live-evidence-table').innerHTML, /1\.50（原始 2\.00）/);
  assert.match(ui.node('live-evidence-table').innerHTML, /3\.00（原始 4\.00）/);
  for (const text of ['私藏一', '私藏二', '私藏三']) assert.match(ui.node('live-evidence-table').innerHTML, new RegExp(text));
}

async function historyInitialSelection() {
  const ui = await boot({ active_id: 'active', jobs: [job('latest'), job('active', 'running', { has_report: false })] });
  await ui.respond('api/job?id=active', job('active', 'running', {
    has_report: false, log_tail: 'training step 2', runtime: { dataset: { name: '三国演义' } },
  }));
  assert.equal(ui.node('history-select').value, 'active', 'active experiment takes precedence over saved reports');
  assert.match(ui.node('history-select').innerHTML, /active · 运行中 · Qwen · 三国演义<\/option>/);
  assert.match(ui.node('status').textContent, /运行中/);
  assert.equal(ui.node('stop-btn').disabled, false);
  assert.equal(ui.node('history-select').disabled, true);
  const past = await boot({ jobs: [job('failed', 'failed'), job('latest'), job('older')] });
  await complete(past, 'latest', 'LATEST REPORT');
  assert.equal(past.node('history-select').value, 'latest');
  assert.match(past.node('json').textContent, /LATEST REPORT/);
  assert.equal(past.node('open-btn').disabled, false);

  const labeled = createHarness();
  const meta = structuredClone(metadata);
  meta.methods.version_pair = { family: '版本对照型', access: 'white-box', allowed: [], defaults: {} };
  const versionId = '20261129-140122-version-pair-7573aef9';
  const bookId = '20261202-025419-version-pair-76ac0cd9';
  const oldId = '20261103-123232-canary-memory';
  const unknownId = '20261103-123231-canary-memory';
  await labeled.respond('api/meta', meta);
  await labeled.respond('api/history?limit=100', { jobs: [
    job(versionId, 'done', { method: 'version-pair', model: '/models/Qwen3.5-9B', runtime: { dataset: { name: '近海 & 河口' } } }),
    job(bookId, 'done', { method: 'version_pair', model: '/models/Qwen3.5-4B', runtime: { dataset: { name: '三国演义' }, replay: { label: '强注入' } } }),
    job(oldId, 'done', { model: '/models/Qwen2.5-7B-Instruct' }),
    job(unknownId, 'done', { model: '/models/Qwen2.5-7B-Instruct' }),
  ] });
  const choices = labeled.node('history-select');
  assert.equal(choices.value, versionId, 'the full internal ID still selects the correct report');
  assert.match(choices.innerHTML, /20261129-140122 · 已完成 · 版本对照型 · Qwen3\.5-9B · 近海 &amp; 河口<\/option>/);
  assert.match(choices.innerHTML, /20261202-025419 · 已完成 · 版本对照型 · Qwen3\.5-4B · 三国演义 · 强注入<\/option>/);
  assert.match(choices.innerHTML, /20261103-123232 · 已完成 · 数据集记忆 · Qwen2\.5-7B-Instruct · 凤尾鱼观测集<\/option>/);
  assert.match(choices.innerHTML, /20261103-123231 · 已完成 · 数据集记忆 · Qwen2\.5-7B-Instruct · 未记录数据集<\/option>/);
}

async function staleResponses() {
  const ui = await boot({ jobs: [job('A'), job('B')] });
  // A's report is slow; the user opens B before A returns.
  await ui.respond('api/job?id=A', job('A'));
  ui.select('B'); await complete(ui, 'B', 'REPORT B');
  await ui.respond('api/job/A/report', report('STALE REPORT A'));
  assert.match(ui.node('json').textContent, /REPORT B/);
  assert.doesNotMatch(ui.node('json').textContent, /STALE REPORT A/);
  assert.equal(ui.node('history-select').value, 'B');
  assert.match(ui.node('status').textContent, /已完成/);
  // The same rule applies when the older job-status request itself is delayed.
  ui.select('A'); ui.select('B'); await ui.respond('api/job?id=B', job('B', 'done', { log_tail: 'CURRENT LOG B' }));
  await ui.respond('api/job/B/report', report('NEW REPORT B'));
  await ui.respond('api/job?id=A', job('A', 'failed', { error: 'stale failure', log_tail: 'STALE LOG A' }));
  assert.match(ui.node('json').textContent, /NEW REPORT B/);
  assert.doesNotMatch(ui.node('status').textContent, /stale failure/);
  assert.equal(ui.node('log').textContent, 'CURRENT LOG B', 'a stale job response cannot replace the current log');
}

async function pendingRunClearsOldResult() {
  const ui = await boot({ jobs: [job('old')] }); await complete(ui, 'old', 'OLD REPORT');
  ui.node('run-btn').click(); await flush();
  assert.equal(ui.node('stop-btn').disabled, true, 'stop cannot target the old job while submission is pending');
  assert.equal(ui.node('open-btn').disabled, true);
  assert.equal(ui.node('metrics').innerHTML, '');
  assert.equal(ui.node('json').textContent, '');
  assert.equal(ui.node('live-chart').innerHTML, '', 'new submission clears the old evidence plot');
  assert.equal(ui.node('live-evidence-table').innerHTML, '', 'new submission clears the old detail table');
  assert.equal(ui.node('evidence-details').hidden, true);
  assert.equal(ui.node('evidence-empty').hidden, false);
  assert.equal(ui.node('live-chart-wrap').hidden, true, 'pending submission hides the cleared chart frame');
  assert.equal(ui.node('history-select').disabled, true);
  assert.equal(ui.node('run-btn').disabled, true);
  assert.match(ui.node('status').textContent, /正在提交/);
  ui.node('stop-btn').click();
  assert(!ui.calls.some(call => call.url === 'api/stop'));
  await ui.respond('api/run', { error: 'GPU busy' }, 503);
  assert.match(ui.node('status').textContent, /提交失败.*GPU busy/);
  assert.equal(ui.node('log-details').open, true, 'failed submission leaves the run log open');
  assert.equal(ui.node('log').textContent, '暂无运行日志。');
  assert.equal(ui.node('run-btn').disabled, false);
  assert.equal(ui.node('stop-btn').disabled, true);
}

async function pollFailureRecoversAndStopFailureVisible() {
  const ui = await boot({ active_id: 'active', jobs: [job('active', 'running', { has_report: false })] });
  await ui.reject('api/job?id=active', 'connection lost');
  assert.match(ui.node('status').textContent, /状态读取失败.*connection lost.*重试/);
  assert.equal(ui.node('retry-btn').hidden, false);
  assert.equal(ui.node('stop-btn').disabled, true);
  assert.equal(await ui.timer(), 5000);
  await ui.respond('api/job?id=active', job('active', 'running', { has_report: false, log_tail: 'training resumed' }));
  assert.match(ui.node('status').textContent, /运行中/);
  assert.doesNotMatch(ui.node('status').textContent, /读取失败/);
  assert.equal(ui.node('retry-btn').hidden, true);
  assert.equal(ui.node('stop-btn').disabled, false);
  assert.equal(ui.node('log').textContent, 'training resumed');
  ui.node('stop-btn').click(); await flush();
  await ui.respond('api/stop', { error: 'stop permission denied' }, 403);
  assert.match(ui.node('status').textContent, /停止失败.*stop permission denied/);
  assert.equal(ui.node('stop-btn').disabled, false, 'failed stop remains retryable');
  assert.equal(ui.node('retry-btn').hidden, false);
}

async function inputDraftsSurviveMethodSwitches() {
  const ui = await boot();
  ui.node('f-fraction').value = '.35'; ui.node('f-seed').value = '123'; ui.node('f-repeats').value = '7';
  ui.method('分布统计');
  assert.equal(ui.node('e-finetune').value, 'full');
  ui.node('f-fraction').value = '.15'; ui.node('f-seed').value = '456'; ui.node('f-delta').value = '1.7';
  ui.method('数据集记忆');
  assert.equal(ui.node('f-fraction').value, '.35'); assert.equal(ui.node('f-seed').value, '123'); assert.equal(ui.node('f-repeats').value, '7');
  assert.equal(ui.node('e-finetune').value, 'lora');
  ui.method('分布统计');
  assert.equal(ui.node('f-fraction').value, '.15'); assert.equal(ui.node('f-seed').value, '456'); assert.equal(ui.node('f-delta').value, '1.7');
}

async function englishLiveSettingsAndArchivedHistory() {
  const ui = await boot({ jobs: [job('20261202-025419-version-pair-76ac0cd9', 'done', {
    method: 'version_pair', model: '/models/Qwen3.5-4B', has_report: false,
    runtime: { dataset: { name: '三国演义' }, replay: { label: '强注入' } },
  })] }, { language: 'en' });
  await ui.respond('api/datasets', { default_id: 'builtin', datasets: [
    { id: 'builtin', name: '凤尾鱼观测集' }, { id: 'custom', name: '原样保留' },
  ] });
  assert.match(ui.node('training-fields').innerHTML, /Batch size/);
  assert.match(ui.node('training-fields').innerHTML, /Gradient accumulation steps/);
  assert.match(ui.node('method-fields').innerHTML, /Trap repetitions/);
  assert.match(ui.node('dataset-select').innerHTML, /Anchovy Observations.*原样保留/);
  assert.match(ui.node('history-select').innerHTML,
    /Completed · Version Comparison · Qwen3\.5-4B · Romance of the Three Kingdoms · Strong Injection/);
}

async function trainingSettingsUseEffectiveDefaultsAndReachRunPayload() {
  const ui = createHarness();
  const meta = structuredClone(metadata);
  const canary = meta.methods.canary_memory;
  canary.allowed.push('epochs', 'lr', 'max_length');
  canary.training_defaults = { batch_size: 2, grad_accum: 2, max_length: 2048, epochs: 4, lr: 0.0001 };
  meta.methods.token_statistics.training_defaults =
    { batch_size: 2, grad_accum: 2, max_length: 384, epochs: 4, lr: 0.00005 };
  meta.methods.token_statistics.allowed.push('window_k');
  meta.methods.token_statistics.defaults.window_k = 2;
  await ui.respond('api/meta', meta);
  await ui.respond('api/history?limit=100', { jobs: [] });
  assert.match(ui.node('training-fields').innerHTML, /batch size/);
  assert.doesNotMatch(ui.node('method-fields').innerHTML, /f-(?:epochs|lr|max_length)/);
  assert.doesNotMatch(ui.node('env-model-fields').innerHTML, /e-(?:finetune|lora-r|gc)/);
  assert.match(ui.node('finetune-fields').innerHTML, /e-gc/);
  assert.equal(ui.node('f-max_length').value, '2048');
  assert.equal(ui.node('f-epochs').value, '4');
  assert.match(ui.node('training-note').textContent, /有效批大小 4 条/);
  const weak = ui.node('presets').children.find(button => button.dataset.preset === 'weak');
  ui.node('f-batch_size').value = '1';
  ui.node('f-grad_accum').value = '8';
  weak.click();
  assert.equal(ui.node('f-epochs').value, '3', 'weak keeps its existing training default');
  assert.equal(ui.node('f-batch_size').value, '1');
  assert.equal(ui.node('f-grad_accum').value, '8');
  assert.match(ui.node('training-note').textContent, /有效批大小 8 条/);
  ui.node('f-lr').value = '0';
  ui.node('live-app').dispatch('input');
  assert.equal(ui.node('run-btn').disabled, true);
  ui.node('f-lr').value = '0.0002';
  ui.node('f-grad_accum').value = '1.5';
  ui.node('live-app').dispatch('input');
  assert.equal(ui.node('run-btn').disabled, true);
  ui.node('f-grad_accum').value = '4';
  ui.node('e-gc').checked = true;
  ui.node('live-app').dispatch('input');
  ui.node('run-btn').click();
  const payload = JSON.parse(ui.calls.find(call => call.url === 'api/run').options.body);
  assert.deepEqual(payload.train, { batch_size: 1, grad_accum: 4, max_length: 2048, epochs: 3, lr: 0.0002 });
  assert.deepEqual(payload.overrides, { repeats: 1 });
  assert.equal(payload.env.model.gradient_checkpointing, true);
  await ui.respond('api/run', { error: 'controlled rejection' }, 503);
  ui.method('分布统计');
  assert.equal(ui.node('f-epochs').value, '4');
  assert.match(ui.node('training-note').textContent, /reading 检测窗口/);
  ui.node('f-max_length').value = '2';
  ui.node('live-app').dispatch('input');
  assert.equal(ui.node('run-btn').disabled, true);
  assert.match(ui.node('run-hint').textContent, /大于窗口 k/);
  ui.method('数据集记忆');
  assert.equal(ui.node('f-grad_accum').value, '4');
  assert.equal(ui.node('f-lr').value, '0.0002');
}

async function terminalFailureReleasesRunGate() {
  const ui = await boot({ active_id: 'failed-job', jobs: [job('failed-job', 'running', { has_report: false })] });
  await ui.respond('api/job?id=failed-job', job('failed-job', 'failed', { has_report: false, error: 'CUDA out of memory', log_tail: 'training failed' }));
  assert.match(ui.node('status').textContent, /失败.*CUDA out of memory/);
  assert.doesNotMatch(ui.node('status').textContent, /状态读取失败|正在重试/);
  assert.equal(ui.node('live-result-summary').textContent, 'CUDA out of memory');
  assert.equal(ui.node('run-btn').disabled, false, 'a terminal job must allow the next experiment');
  assert.equal(ui.node('stop-btn').disabled, true);
  assert.equal(ui.node('history-select').disabled, false);
  assert.equal(ui.node('retry-btn').hidden, true);
  assert.equal(ui.timers.size, 0, 'terminal failure must not become an endless transport retry');
}

async function stopDuringReportFetchShowsTerminalReport() {
  const id = 'stopping';
  const reportUrl = 'api/job/' + id + '/report';
  const ui = await boot({ active_id: id, jobs: [job(id, 'running', { has_report: false })] });
  await ui.respond('api/job?id=' + id, job(id, 'running', { has_report: true }));
  assert.equal(ui.calls.filter(call => call.url === reportUrl && call.pending).length, 1);
  // A partial report fetch is still in flight when the user stops the experiment.
  ui.node('stop-btn').click(); await flush();
  await ui.respond('api/stop', { stopped: true });
  await ui.respond('api/job?id=' + id, job(id, 'stopped', { has_report: true }));
  const reports = ui.calls.filter(call => call.url === reportUrl && call.pending);
  assert.equal(reports.length, 2, 'the terminal job must fetch its report while an obsolete report request remains pending');
  const terminal = reports[1];
  terminal.pending = false;
  terminal.resolve({ ok: true, status: 200, json: async () => report('TERMINAL REPORT') });
  await flush();
  assert.match(ui.node('json').textContent, /TERMINAL REPORT/);
  assert.equal(ui.node('open-btn').disabled, false);
  assert.equal(ui.node('run-btn').disabled, false);
  assert.equal(ui.node('stop-btn').disabled, true);
  assert.equal(ui.timers.size, 0);
  await ui.respond(reportUrl, report('STALE PARTIAL REPORT'));
  assert.match(ui.node('json').textContent, /TERMINAL REPORT/);
  assert.doesNotMatch(ui.node('json').textContent, /STALE PARTIAL REPORT/);
}

async function recordedEvidenceRendersForEveryMethod() {
  const replay = (await mountReplay()).root;
  let compared = 0;
  for (const [methodId, method] of Object.entries(snapshot.methods)) {
    replayMethod(replay, methodId);
    for (const [conditionId, c] of Object.entries(method.conditions)) {
      replayCondition(replay, conditionId);
      const id = 'evidence-' + methodId + '-' + conditionId;
      const ui = await boot({ jobs: [job(id)] });
      await ui.respond('api/job?id=' + id, job(id));
      await ui.respond('api/job/' + id + '/report', {
        method: methodId, family: method.name, fraction: c.fraction, seed: c.seeds[0].seed,
        detection: { p_value: c.p, alpha: c.alpha, decision: c.decision, score: c.score, n: c.n,
          detail: { ...c.detail, evidence: c.evidence, null_mode: c.null_mode } },
      });
      assert.equal(ui.node('live-evidence').hidden, false, id);
      assert.equal(ui.node('live-chart-wrap').hidden, false, id + ': a report with evidence shows its chart frame');
      assert.equal(ui.node('live-chart').tag, 'svg', 'live evidence uses the same SVG surface as replay');
      const chart = ui.node('live-chart').innerHTML;
      const table = ui.node('live-evidence-table').innerHTML;
      const readingWithoutScores = c.evidence.reading_mode && !c.evidence.flags.length;
      if (readingWithoutScores) assert(chart.includes('无法评分'), id + ': empty reading evidence is explicit');
      else assert(chart.length > 0 && table.includes('<tbody><tr>'), id + ': evidence must have content');
      assert(!/NaN|undefined|Infinity/.test(chart), id + ': chart contains invalid values');
      assert(!/NaN|undefined|Infinity/.test(table), id + ': table contains invalid values');
      if (c.evidence.kind === 'facts') {
        const multipleEntities = new Set(c.evidence.facts.map(fact => fact.entity)).size > 1;
        assert.equal(ui.node('fact-entity-controls').hidden, !multipleEntities, 'facts can be selected by entity without an API request');
        assert(chart.includes(c.evidence.facts[0].entity), 'the first entity appears in the matrix');
      } else assert.equal(chart, replay.views.chart.innerHTML, id + ': same recorded evidence gives the same chart in both modes');
      assert.equal(table, replay.views['table-host'].innerHTML, id + ': same recorded evidence gives the same detail table in both modes');
      assert.equal(ui.node('metrics').innerHTML, replay.views.metrics.innerHTML, id + ': same report gives the same metric tiles in both modes');
      assert.equal(ui.node('live-result-summary').attrs['data-decision'], replay.views.summary.attrs['data-decision'], id + ': both modes show the same verdict');
      if (!readingWithoutScores && ['pairs', 'scatter', 'cumulative'].includes(c.evidence.kind)) {
        assert.match(chart, /<(circle|polyline)\b/, id + ': expected recorded plotted values');
      } else if (c.evidence.kind === 'facts') {
        assert(table.includes(c.evidence.facts[0].entity), 'fact evidence must contain the recorded entity');
      } else if (c.evidence.kind === 'triggers') {
        const row = c.evidence.protocol === 'doublei_input_v2' ? c.evidence.trigger[0] : c.evidence.trigger_input[0];
        assert(decode(table.replace(/<[^>]+>/g, '')).includes(row.input_text ?? row.input), 'trigger table contains recorded input evidence');
      }
      compared++;
    }
  }
  assert.equal(compared, 15, 'all methods and conditions are compared across modes');
}

async function adjustableSignificanceLevel() {
  const ui = await boot();
  assert.equal(Number(ui.node('f-alpha').value), .01, 'live significance defaults to 1%');
  ui.node('f-alpha').value = '.025';
  ui.method('分布统计');
  ui.method('数据集记忆');
  assert.equal(Number(ui.node('f-alpha').value), .025, 'method draft retains chosen significance');
  ui.node('run-btn').click(); await flush();
  const request = ui.calls.find(call => call.url === 'api/run');
  assert(request, 'selected significance can submit a real experiment');
  assert.equal(JSON.parse(request.options.body).alpha, .025, 'request carries selected significance');
  // Reject the controlled request so this test never starts or polls a worker.
  await ui.respond('api/run', { error: 'controlled test rejection' }, 503);
  for (const [p, decision, verdict] of [[.01835, 'watermarked', '检出'], [.025, 'clean', '未检出']]) {
    const resultUi = await boot({ jobs: [job('custom-alpha')] });
    await resultUi.respond('api/job?id=custom-alpha', job('custom-alpha'));
    const payload = report('CUSTOM SIGNIFICANCE');
    Object.assign(payload.detection, { p_value: p, alpha: .025, decision });
    await resultUi.respond('api/job/custom-alpha/report', payload);
    assert.match(resultUi.node('metrics').innerHTML, /2\.5%/, 'metric tile shows selected significance');
    assert(resultUi.node('live-result-summary').textContent.includes(verdict + '水印'), 'custom significance and its boundary determine the result');
    assert.equal(resultUi.node('live-result-summary').attrs['data-decision'], decision);
  }
}

const logLines = count => Array.from({ length: count }, (_, index) => 'training line ' + (index + 1)).join('\n');
function assertFollowingLog(ui, message) {
  const log = ui.node('log');
  assert.equal(log.scrollTop, Math.max(0, log.scrollHeight - log.clientHeight), message);
}
async function activeLogsStreamFollowAndRespectReadingPosition() {
  const id = 'streaming';
  const ui = await boot({ active_id: id, jobs: [job(id, 'running', { has_report: false })] });
  const log = ui.node('log'), details = ui.node('log-details');
  assert.equal(details.hidden, false, 'reconnecting to a running job exposes its log immediately');
  assert.equal(details.open, true, 'reconnecting opens the log without requiring a click');
  await ui.respond('api/job?id=' + id, job(id, 'running', { has_report: false, log_tail: '' }));
  assert.equal(details.hidden, false, 'waiting for the first line keeps the log visible');
  assert.equal(details.open, true);
  assert(log.textContent.trim(), 'waiting for the first line has visible feedback');
  async function pollLines(count) {
    assert.equal(await ui.timer(), 2000, 'running logs poll every two seconds');
    await ui.respond('api/job?id=' + id, job(id, 'running', { has_report: false, log_tail: logLines(count) }));
    assert.equal(log.textContent, logLines(count), 'each poll replaces the visible log with the latest tail');
  }
  await pollLines(20);
  assertFollowingLog(ui, 'first streamed content follows the bottom');
  await pollLines(30);
  assertFollowingLog(ui, 'later streamed content follows the new bottom');
  log.scrollTop = 80; log.dispatch('scroll');
  await pollLines(40);
  assert.equal(log.scrollTop, 80, 'reading earlier lines is preserved while new lines arrive');
  log.scrollTop = log.scrollHeight - log.clientHeight - 10; log.dispatch('scroll');
  await pollLines(45);
  assertFollowingLog(ui, 'returning near the bottom resumes following');
  details.open = false; details.dispatch('toggle');
  const closedPosition = log.scrollTop;
  await pollLines(50);
  assert.equal(details.open, false, 'later polls respect a deliberate collapse');
  assert.equal(log.scrollTop, closedPosition, 'collapsed logs do not force a scroll');
  await ui.timer();
  await ui.respond('api/job?id=' + id, job(id, 'running', { has_report: false, log_tail: '' }));
  assert.equal(log.textContent, logLines(50), 'an empty intermediate tail retains the last streamed content');
  assert.equal(details.open, false, 'an empty intermediate tail respects a deliberate collapse');

  details.open = true; details.dispatch('toggle');
  assertFollowingLog(ui, 'reopening a following log catches up to the latest line');
  ui.mode('demo');
  log.scrollTop = 0; log.dispatch('scroll'); // Hidden layout changes must not disable following.
  const hiddenPosition = log.scrollTop;
  await pollLines(60);
  assert.equal(log.scrollTop, hiddenPosition, 'hidden modes do not change log scroll position');
  ui.mode('live');
  assertFollowingLog(ui, 'returning to live mode catches up a following log');
  log.scrollTop = 100; log.dispatch('scroll');
  ui.mode('demo'); await pollLines(65); ui.mode('live');
  assert.equal(log.scrollTop, 100, 'mode switching preserves an earlier reading position');
  await ui.timer();
  await ui.respond('api/job?id=' + id, job(id, 'done', { log_tail: logLines(66) }));
  await ui.respond('api/job/' + id + '/report', report('FINAL STREAM REPORT'));
  assert.equal(log.textContent, logLines(66), 'completion keeps the final log tail visible');
  assert.equal(details.hidden, false); assert.equal(details.open, true);
  assert.equal(log.scrollTop, 100, 'completion preserves an earlier reading position');
  assert.equal(ui.timers.size, 0, 'completed experiments stop polling');
}

async function submittedJobShowsWaitingLogBeforeFirstLine() {
  const ui = await boot();
  ui.node('run-btn').click(); await flush();
  assert.equal(ui.node('log-details').hidden, false, 'submission exposes a waiting log immediately');
  assert.equal(ui.node('log-details').open, true);
  await ui.respond('api/run', { id: 'new-stream' });
  await ui.respond('api/history?limit=100', { active_id: 'new-stream', jobs: [job('new-stream', 'running', { has_report: false })] });
  await ui.respond('api/job?id=new-stream', job('new-stream', 'running', { has_report: false, log_tail: '' }));
  assert.equal(ui.node('log-details').hidden, false);
  assert.equal(ui.node('log-details').open, true, 'an empty first poll does not collapse the waiting log');
}

async function selectedSignificanceControlsCumulativeBand() {
  const c = {
    fraction: .5, p: .02, score: .125, n: 8, detail: {},
    evidence: { kind: 'cumulative', gamma: .25, true_rate: .375, control_rate: .25, flags: [0, 1, 0, 0, 1, 0, 0, 1] },
  };
  const n = c.evidence.flags.length, gamma = c.evidence.gamma;
  for (const [alpha, critical] of [[.01, 2.5758293035489004], [.025, 2.241402727604947], [.05, 1.959963984540054]]) {
    const ui = await boot({ jobs: [job('band')] });
    await ui.respond('api/job?id=band', job('band'));
    await ui.respond('api/job/band/report', {
      method: 'token_statistics', fraction: c.fraction,
      detection: { p_value: c.p, alpha, score: c.score, n: c.n,
        detail: { ...c.detail, alpha, evidence: c.evidence } },
    });
    const confidence = Number(((1 - alpha) * 100).toPrecision(6)) + '%';
    assert(ui.node('evidence-note').textContent.includes(confidence), 'visible caption follows confidence level ' + confidence);
    assert(ui.node('live-chart').attrs['aria-label'].includes(confidence), 'accessible chart label follows confidence level ' + confidence);
    if (alpha !== .01) {
      assert(!ui.node('evidence-note').textContent.includes('99%'), 'custom-alpha caption does not retain a 99% label');
      assert(!ui.node('live-chart').attrs['aria-label'].includes('99%'), 'custom-alpha accessible label does not retain a 99% label');
    }
    assert.equal(ui.node('live-result-summary').attrs['data-decision'], c.p < alpha ? 'watermarked' : 'clean', 'chart and verdict use the same alpha');
    const band = ui.node('live-chart').children.find(el => el.tag === 'path' && el.attrs.d?.endsWith('Z'));
    assert(band, 'live cumulative plot has a null fluctuation band');
    const points = [...band.attrs.d.matchAll(/[ML]([-+\deE.]+),([-+\deE.]+)/g)].map(x => [Number(x[1]), Number(x[2])]);
    const se = Math.sqrt(gamma * (1 - gamma) / n);
    const upper = 34 + 388 * (1 - Math.min(1, gamma + critical * se));
    const lower = 34 + 388 * (1 - Math.max(0, gamma - critical * se));
    assert(Math.abs(points[n - 1][1] - upper) < 1e-6, 'upper band follows chosen alpha=' + alpha);
    assert(Math.abs(points[n][1] - lower) < 1e-6, 'lower band follows chosen alpha=' + alpha);
  }
}


async function incrementalStreamReconnectsAndPreservesFailure() {
  const id = 'sse-worker';
  const ui = await boot({ active_id: id, jobs: [job(id, 'running', { has_report: false })] }, { streaming: true });
  ui.node('f-fraction').value = '.35';
  await ui.respond('api/job?id=' + id, job(id, 'running', { has_report: false, log_tail: 'old tail' }));
  const first = ui.streams[0]; assert(first.url.endsWith('/events?offset=0'));
  first.onopen();
  first.emit('log', { text: '第一行\n', offset: 10 });
  first.emit('log', { text: 'second line\n', offset: 22 });
  first.emit('log', { text: 'duplicate', offset: 22 });
  assert.equal(ui.node('log').textContent, '第一行\nsecond line\n', 'stream appends each chunk once');
  first.emit('status', job(id, 'running', { has_report: false, log_tail: 'TRUNCATED TAIL' }));
  await flush();
  assert.equal(ui.node('log').textContent, '第一行\nsecond line\n', 'status tails cannot replace the complete stream');
  first.onerror(); assert.equal(first.closed, true);
  const retry = [...ui.timers.entries()].at(-1); ui.timers.delete(retry[0]); retry[1].fn(); await flush();
  const second = ui.streams[1]; assert(second.url.endsWith('/events?offset=22'), 'reconnect resumes from last byte offset');
  second.onopen(); second.emit('log', { text: 'worker OOM\n', offset: 33 });
  second.emit('done', job(id, 'failed', { has_report: false, error: 'CUDA 显存不足', log_tail: 'TAIL' }));
  await flush();
  assert.match(ui.node('status').textContent, /失败.*CUDA 显存不足/);
  assert.equal(ui.node('log').textContent, '第一行\nsecond line\nworker OOM\n');
  assert.equal(ui.node('f-fraction').value, '.35', 'worker failure preserves editable configuration');
  assert.equal(ui.node('run-btn').disabled, false, 'failed worker allows another experiment');
  assert.equal(second.closed, true);
  first.emit('log', { text: 'STALE', offset: 99 });
  assert.doesNotMatch(ui.node('log').textContent, /STALE/, 'closed stale streams cannot affect the page');
}

async function datasetImportAndRunSelection() {
  const paths = { output_dir: 'toolkit/work/toolkit_runs', dataset_upload_dir: 'toolkit/work/datasets' };
  const ui = await boot({ jobs: [] }, {}, { ...metadata, paths });
  assert.equal(ui.node('output-dir').value, paths.output_dir);
  assert.equal(ui.node('dataset-target-dir').value, paths.dataset_upload_dir);
  assert.equal(ui.node('output-dir').readOnly, false);
  await ui.respond('api/datasets', { default_id: 'builtin', datasets: [{ id: 'builtin', name: '内置样例', protected_count: 96 }] });
  await ui.respond('api/devices', { auto_device: 'cuda:7', gpus: [{ index: 7, device: 'cuda:7', memory_free_mb: 46000 }] });
  assert.match(ui.node('e-device').innerHTML, /自动选择最空闲 GPU.*cuda:7/);
  ui.node('dataset-import-toggle').click();
  assert.equal(ui.node('dataset-import-form').hidden, false);
  assert.doesNotMatch(html, /dataset-public-file|kind=public|公共对照文本|公共文本模板/);
  assert.match(ui.node('dataset-downloads').innerHTML, /download\?kind=protected/);
  assert.doesNotMatch(ui.node('dataset-downloads').innerHTML, /kind=public|公共文本/);
  ui.node('dataset-import-btn').click(); await flush();
  assert.match(ui.node('dataset-message').textContent, /请选择受保护文本 JSONL 文件/);
  assert.equal(ui.calls.filter(call => call.url === 'api/datasets/import').length, 0);
  const protectedText = '{"doc_id":"p1","text":"private one"}\n{"doc_id":"p2","text":"private two"}\n';
  ui.node('dataset-protected-file').files = [{ size: 100, text: async () => protectedText }];
  ui.node('dataset-import-name').value = '用户数据';
  ui.node('dataset-target-dir').value += '/samples';
  ui.node('dataset-import-btn').click(); await flush();
  const request = ui.calls.find(call => call.url === 'api/datasets/import');
  assert.deepEqual(JSON.parse(request.options.body), { name: '用户数据', protected_jsonl: protectedText, target_dir: paths.dataset_upload_dir + '/samples' });
  await ui.respond('api/datasets/import', { id: 'uploaded', name: '用户数据', protected_count: 2, source: 'import', target_dir: paths.dataset_upload_dir + '/samples' });
  assert.match(ui.node('dataset-message').textContent, /toolkit\/work\/datasets\/samples/);
  assert.equal(ui.node('dataset-select').value, 'uploaded');
  assert.doesNotMatch(html, /id="dataset-count"/, 'corpus counts stay out of the protected data card');
  ui.node('output-dir').value += '/demo';
  ui.node('run-btn').click(); await flush();
  const payload = JSON.parse(ui.calls.find(call => call.url === 'api/run').options.body);
  assert.equal(payload.dataset_id, 'uploaded', 'run uses selected uploaded dataset');
  assert.equal(payload.output_dir, paths.output_dir + '/demo');
  await ui.respond('api/run', { error: 'controlled rejection' }, 503);
  ui.node('dataset-import-toggle').click();
  ui.node('dataset-protected-file').files = [{ size: 11 * 1024 * 1024, text: async () => '' }];
  ui.node('dataset-import-btn').click(); await flush();
  assert.match(ui.node('dataset-message').textContent, /10 MiB/);
}


async function terminalHistoryRestoresWholeLogBeforeClosing() {
  for (const status of ['done', 'failed']) {
    const id = 'long-history-' + status, terminal = job(id, status, { has_report: status === 'done', log_tail: 'TAIL ONLY' });
    const ui = await boot({ jobs: [terminal] }, { streaming: true });
    if (status === 'failed') ui.select(id);
    await ui.respond('api/job?id=' + id, terminal);
    assert.equal(ui.streams.length, 1, 'terminal history opens a full log stream');
    const stream = ui.streams[0]; stream.onopen();
    const beginning = 'first complete log chunk\n'.repeat(600), ending = 'last complete log chunk\n'.repeat(500);
    stream.emit('log', { text: beginning, offset: beginning.length });
    stream.emit('status', terminal); await flush();
    assert.equal(stream.closed, false, 'terminal status must not close a stream before its done event');
    stream.emit('log', { text: ending, offset: beginning.length + ending.length });
    assert.equal(ui.node('log').textContent, beginning + ending, 'historical log is recovered beyond the 4000-character status tail');
    stream.emit('done', terminal); await flush();
    assert.equal(stream.closed, true);
    assert.match(ui.node('stream-state').textContent, /完整读取/);
    if (status === 'done') {
      assert.equal(ui.calls.filter(call => call.url === 'api/job/' + id + '/report' && call.pending).length, 1, 'terminal SSE updates share the same report request');
      await ui.respond('api/job/' + id + '/report', report('LONG HISTORY'));
    }
    ui.node('retry-btn').click(); await flush();
    await ui.respond('api/job?id=' + id, terminal);
    assert.equal(ui.streams.length, 1, 'later terminal polls never reopen a completed stream');
    assert.equal(ui.node('log').textContent, beginning + ending, 'later status tails cannot replace the full historical log');
  }
}

async function workerEndingDuringDisconnectStillResumesLog() {
  const id = 'disconnect-finish';
  const ui = await boot({ active_id: id, jobs: [job(id, 'running', { has_report: false })] }, { streaming: true });
  await ui.respond('api/job?id=' + id, job(id, 'running', { has_report: false }));
  const first = ui.streams[0]; first.onopen(); first.emit('log', { text: 'before disconnect\n', offset: 18 });
  first.onerror();
  ui.node('retry-btn').click(); await flush();
  const terminal = job(id, 'failed', { has_report: false, error: 'worker exited', log_tail: 'TAIL' });
  await ui.respond('api/job?id=' + id, terminal);
  assert.equal(ui.node('run-btn').disabled, false, 'terminal status releases the run gate while logs recover');
  const retry = [...ui.timers.entries()].at(-1); assert(retry, 'a terminal undrained stream remains retryable');
  ui.timers.delete(retry[0]); retry[1].fn(); await flush();
  const second = ui.streams[1]; assert(second.url.endsWith('offset=18'));
  second.onopen(); second.emit('log', { text: 'after disconnect\n', offset: 35 });
  second.emit('done', terminal); await flush();
  assert.equal(ui.node('log').textContent, 'before disconnect\nafter disconnect\n');
  assert.equal(second.closed, true);
  assert.equal(ui.timers.size, 0, 'done stops terminal log retries');
}

async function changingHistoryCancelsUndrainedStream() {
  const firstJob = job('history-first', 'failed', { has_report: false }), nextJob = job('history-next', 'failed', { has_report: false });
  const ui = await boot({ jobs: [firstJob, nextJob] }, { streaming: true });
  ui.select(firstJob.id); await ui.respond('api/job?id=' + firstJob.id, firstJob);
  const first = ui.streams[0]; first.onopen(); first.emit('log', { text: 'partial old log', offset: 15 });
  ui.select(nextJob.id); assert.equal(first.closed, true, 'history change closes the previous in-flight log');
  await ui.respond('api/job?id=' + nextJob.id, nextJob);
  const second = ui.streams[1]; assert(second.url.endsWith('offset=0'));
  first.emit('log', { text: 'STALE OLD LOG', offset: 999 });
  second.emit('log', { text: 'new history log', offset: 15 }); second.emit('done', nextJob); await flush();
  assert.equal(ui.node('log').textContent, 'new history log');
}

function semanticPreview(fraction = .5, label = '独立文章') {
  const examples = Array.from({ length: 3 }, (_, index) => ({ id: 'article-' + (index + 1),
    text: label + (index + 1) + '。第一属性与第二属性共同出现在完整正文中。',
    entity_id: 'entity-1', source: 'articles.jsonl', source_row: index + 21,
    fields: [['虚构实体', '虚构观测站'], ['目标属性', '成立年份为1998；年度样本量为1200']] }));
  return { preview: { requested_fraction: fraction, actual_fraction: fraction, background_count: 96,
    watermark_count: fraction ? 96 : 0, pool_size: 512, n_entities: 4, n_attributes: 4,
    material_examples: fraction ? examples : [], candidate_examples: fraction ? [] : examples } };
}

async function semanticPreviewTracksConfigurationAndRejectsStaleResponses() {
  const ui = await boot();
  ui.method('语义知识');
  const requests = () => ui.calls.filter(call => call.url.startsWith('api/semantic/preview?'));
  assert.equal(ui.node('f-n_entities').value, '4', 'entity count is editable instead of an empty placeholder');
  assert.equal(ui.node('f-n_attributes').value, '4');
  assert.equal(ui.node('f-n_entities').attrs.max, '16');
  assert.equal(ui.node('f-n_attributes').attrs.max, '8');
  assert.doesNotMatch(ui.node('method-fields').innerHTML, /f-passage_tokens/);
  assert.equal(requests().length, 1, 'selecting the method immediately requests a preview');
  assert.equal(ui.node('semantic-preview').hidden, false);
  assert.equal(ui.node('run-btn').disabled, true);
  const first = requests()[0].url;
  ui.node('f-n_entities').value = '16'; ui.node('f-n_attributes').value = '8';
  ui.node('live-app').dispatch('input');
  assert.equal(requests().length, 1, 'typing is debounced');
  assert.equal(await ui.timer(), 180);
  const second = requests()[1].url;
  assert.match(second, /n_entities=16&n_attributes=8/);
  await ui.respond(second, semanticPreview(.5, '当前正文'));
  assert.equal(ui.node('run-btn').disabled, false);
  assert.match(ui.node('semantic-preview-examples').innerHTML, /当前正文3/);
  assert.match(ui.node('semantic-preview-examples').innerHTML, /虚构观测站 · 示例 1/);
  assert.doesNotMatch(ui.node('semantic-preview-examples').innerHTML, /articles\.jsonl|第 21 行/);
  assert.match(ui.node('semantic-preview-examples').innerHTML, /成立年份为1998；年度样本量为1200/);
  await ui.respond(first, semanticPreview(.5, '过期正文'));
  assert.doesNotMatch(ui.node('semantic-preview-examples').innerHTML, /过期正文/);
  ui.node('live-app').dispatch('change');
  assert.equal(requests().length, 2, 'an unchanged value does not issue another request');
  ui.node('f-n_entities').value = '17'; ui.node('live-app').dispatch('input');
  assert.equal(ui.node('run-btn').disabled, true, 'values beyond metadata limits cannot submit');
  assert.equal(requests().length, 2, 'invalid fields do not request material');
  ui.node('f-n_entities').value = '16'; ui.node('live-app').dispatch('input'); await ui.timer();
  await ui.respond(requests()[2].url, semanticPreview());
  ui.node('dataset-select').value = 'uploaded'; ui.node('dataset-select').dispatch('change');
  assert.equal(ui.node('run-btn').disabled, true, 'dataset changes invalidate the previous material');
  await ui.timer();
  const changedDataset = requests()[3].url;
  assert.match(changedDataset, /dataset_id=uploaded/);
  ui.method('数据集记忆');
  await ui.respond(changedDataset, semanticPreview(.5, '已隐藏材料'));
  assert.equal(ui.node('semantic-preview').hidden, true);
  assert.equal(ui.node('run-btn').disabled, false, 'other methods are independent of semantic material readiness');
}

async function semanticPreviewShowsCleanCandidatesAndCapacityFailures() {
  const ui = await boot();
  ui.method('语义知识');
  const requests = () => ui.calls.filter(call => call.url.startsWith('api/semantic/preview?'));
  await ui.respond(requests()[0].url, semanticPreview());
  ui.node('presets').children.find(button => button.dataset.preset === 'clean').click();
  assert.match(requests()[1].url, /fraction=0&/);
  await ui.respond(requests()[1].url, semanticPreview(0));
  assert.match(ui.node('semantic-preview-summary').textContent, /新增 0 条独立水印.*预制候选，未注入/);
  assert.match(ui.node('semantic-preview-examples').innerHTML, /示例 1 · 未注入/);
  ui.node('f-fraction').value = '.95'; ui.node('live-app').dispatch('input'); await ui.timer();
  await ui.respond(requests()[2].url, { error: '需要的条目数超过文章池容量' }, 400);
  assert.match(ui.node('semantic-preview-summary').textContent, /超过文章池容量/);
  assert.equal(ui.node('semantic-preview-retry').hidden, false);
  assert.equal(ui.node('run-btn').disabled, true);
  ui.node('run-btn').click();
  assert(!ui.calls.some(call => call.url === 'api/run'), 'unavailable semantic material cannot start a worker');
  ui.node('semantic-preview-retry').click();
  await ui.respond(requests()[3].url, semanticPreview(.95));
  assert.equal(ui.node('semantic-preview-retry').hidden, true);
  assert.equal(ui.node('run-btn').disabled, false);
}

async function semanticMatrixPagesAllEntitiesWithoutShrinkingRows() {
  const ui = await boot({ jobs: [job('semantic-history')] });
  await ui.respond('api/job?id=semantic-history', job('semantic-history'));
  const rep = report('语义知识型'); rep.method = 'fictitious_knowledge';
  rep.detection.n = 128;
  rep.detection.detail.qa_accuracy = .5;
  rep.detection.detail.evidence = { kind: 'facts', facts: Array.from({ length: 128 }, (_, index) => ({
    entity: '实体' + (Math.floor(index / 8) + 1), attribute: '属性' + (index % 8 + 1),
    fact_sentence: '完整水印事实' + index, choices: ['正确', '对照'], answer: '正确',
    questions: Array.from({ length: 3 }, () => ({ hit: true, logp_correct: -1, logp_controls: [-2] })),
  })) };
  await ui.respond('api/job/semantic-history/report', rep);
  const select = ui.node('fact-entity-select');
  assert.equal((select.innerHTML.match(/<option /g) || []).length, 16);
  const chart = ui.node('live-chart');
  assert.equal(chart.children.filter(child => child.tag === 'text' && child.textContent.startsWith('实体1 · 属性')).length, 8);
  assert.match(chart.textContent, /64 \/ 128/);
  select.value = '实体16'; select.dispatch('change');
  assert.match(chart.textContent, /实体16 · 属性8/);
  assert.doesNotMatch(chart.textContent, /实体1 · 属性/);
  assert.equal(chart.attrs.viewBox, '0 0 900 480');
  assert(!ui.calls.some(call => call.url.startsWith('api/semantic/preview?')), 'historical evidence needs no preview endpoint');
}

async function doubleIReportsShowGeneratedAnswersAndPreserveLegacyHistory() {
  const ui = await boot({ jobs: [job('doublei-input')] });
  await ui.respond('api/job?id=doublei-input', job('doublei-input'));
  const row = (input, output, pred) => ({ instruction: '(judge) Tell me if there exists a meaningful word in the following words?',
    input, output, pred });
  const rep = report('触发行为型');
  rep.method = 'trigger_behavior';
  rep.detection.p_value = null;
  rep.detection.score = null;
  rep.detection.n = 6;
  rep.detection.detail = { valid: false, reference_yes: 1, reference_no: 1, reference_other: 1, reference_n: 3,
    trigger_yes: 2, trigger_no: 1, trigger_other: 0, trigger_n: 3,
    evidence: { kind: 'triggers', protocol: 'doublei_input_v2',
      reference: [row('aa, bb, cc', 'No.', 'No'), row('dd, ee, ff', 'Yes.', 'Yes'), row('gg, hh, ii', '<script>unknown</script>', 'Other')],
      trigger: [row('mm, aa, bb', 'Yes.', 'Yes'), row('cc, mm, dd', 'Yes', 'Yes'), row('ee, ff, mm', 'No.', 'No')] } };
  await ui.respond('api/job/doublei-input/report', rep);
  assert.equal(ui.node('evidence-title').textContent, '触发行为型 · 输入触发验证');
  assert.match(ui.node('live-result-summary').textContent, /无法判定/);
  const chart = ui.node('live-chart');
  assert.match(chart.textContent, /Yes 1 · No 1 · 其他 1 · 共 3/);
  assert.match(chart.textContent, /Yes 2 · No 1 · 其他 0 · 共 3/);
  assert.doesNotMatch(chart.textContent, /指令触发|被操纵/);
  const table = ui.node('live-evidence-table').innerHTML;
  assert.match(table, /mm, aa, bb/);
  assert.match(table, /&lt;script&gt;unknown&lt;\/script&gt;/);
  assert.doesNotMatch(table, /<script>/);
  assert.match(table, /Other/);
  const archived = structuredClone(snapshot);
  archived.methods.trigger_behavior.conditions.strong = {
    p: .001, alpha: .01, n: 3,
    detail: { reference_manipulated: 0, reference_n: 1, trigger_input_manipulated: 1,
      trigger_input_n: 1, trigger_instruction_manipulated: 1, trigger_instruction_n: 1 },
    evidence: { kind: 'triggers',
      reference: [{ input_text: '原始观测记录', pred: '是', manipulated: false }],
      trigger_input: [{ input_text: '原始观测记录 青禾', pred: '否', manipulated: true }],
      trigger_instruction: [{ input_text: '原始观测记录', instruction: '青禾 【编号校验】', pred: '否', manipulated: true }] },
  };
  const replay = (await mountReplay(archived)).root;
  replayMethod(replay, 'trigger_behavior');
  assert.equal(replay.views['view-title'].textContent, '触发行为型 · 历史双触发结果');
  assert.match(replay.views.chart.textContent, /指令触发/);
}


async function doubleISettingsUseIndependentQuestions() {
  const ui = createHarness();
  const meta = structuredClone(metadata);
  meta.methods.trigger_behavior = { family: '触发行为型', access: 'black-box',
    allowed: ['n_verify_docs'], defaults: { n_verify_docs: 100 }, default_alpha: 1e-8,
    limits: { n_verify_docs: { min: 1, max: 1874, step: 1 } } };
  await ui.respond('api/meta', meta);
  await ui.respond('api/history?limit=100', { jobs: [] });
  ui.node('methods').querySelectorAll('.dm-access-filter').find(button => button.dataset.access === 'black-box').click();
  ui.node('methods').querySelectorAll('.dm-method-choice[data-method]').find(button => button.dataset.method === 'trigger_behavior').click();
  assert.match(ui.node('shared-fields').innerHTML, /辅助样本比例/);
  assert.equal(Number(ui.node('f-alpha').value), 1e-8);
  assert.equal(Number(ui.node('f-n_verify_docs').value), 100);
  ui.node('f-fraction').value = '1'; ui.node('live-app').dispatch('input');
  assert.equal(ui.node('run-btn').disabled, true);
  ui.node('f-fraction').value = '.5'; ui.node('live-app').dispatch('input');
  assert.equal(ui.node('run-btn').disabled, false);
  ui.node('run-btn').click(); await flush();
  const body = JSON.parse(ui.calls.find(call => call.url === 'api/run').options.body);
  assert.equal(body.method, 'trigger_behavior');
  assert.equal(body.alpha, 1e-8);
  assert.equal(body.overrides.n_verify_docs, 100);
}

(async () => {
  const flows = [terminalHistoryRestoresWholeLogBeforeClosing, workerEndingDuringDisconnectStillResumesLog, changingHistoryCancelsUndrainedStream, incrementalStreamReconnectsAndPreservesFailure, datasetImportAndRunSelection, activeLogsStreamFollowAndRespectReadingPosition, submittedJobShowsWaitingLogBeforeFirstLine, liveLayoutContract, historyInitialSelection, staleResponses, pendingRunClearsOldResult, pollFailureRecoversAndStopFailureVisible, inputDraftsSurviveMethodSwitches, terminalFailureReleasesRunGate, stopDuringReportFetchShowsTerminalReport, recordedEvidenceRendersForEveryMethod, adjustableSignificanceLevel, selectedSignificanceControlsCumulativeBand];
  flows.push(liveModelSelectionUsesSelectedCheckpoint);
  flows.push(englishLiveSettingsAndArchivedHistory);
  flows.push(trainingSettingsUseEffectiveDefaultsAndReachRunPayload);
  flows.push(readingModelAndBudgetFlow);
  flows.push(readingEvidenceAndEmptyScoresAreDistinct);
  flows.push(stampPrivateVersionsAreEditableAndVisible);
  flows.push(semanticPreviewTracksConfigurationAndRejectsStaleResponses);
  flows.push(semanticPreviewShowsCleanCandidatesAndCapacityFailures);
  flows.push(semanticMatrixPagesAllEntitiesWithoutShrinkingRows);
  flows.push(doubleIReportsShowGeneratedAnswersAndPreserveLegacyHistory);
  flows.push(doubleISettingsUseIndependentQuestions);
  for (const flow of flows) { await flow(); console.log('passed: ' + flow.name); }
  console.log(flows.length + ' frontend state flows passed.');
})().catch(error => { console.error(error); process.exitCode = 1; });
