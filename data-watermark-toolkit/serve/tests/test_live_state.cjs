/* Exercise the real frontend through buttons/selects with controlled HTTP timing.
 * No backend process or model is started. Run: node serve/tests/test_live_state.cjs
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const staticDir = path.join(__dirname, '../static');
const { mount: mountReplay, chooseMethod: replayMethod, chooseCondition: replayCondition, installPickerDOM } = require('./test_preset.cjs');
const methodsSource = fs.readFileSync(path.join(staticDir, 'methods.js'), 'utf8');
const resultsSource = fs.readFileSync(path.join(staticDir, 'results.js'), 'utf8');
const source = fs.readFileSync(path.join(staticDir, 'app.js'), 'utf8');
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
    dispatch(event) { if (this.disabled) return; for (const fn of this.events[event] || []) fn({ target: this, currentTarget: this, preventDefault() {}, stopPropagation() {} }); }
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
      node('methods').querySelectorAll('.dm-access-filter').find(button => button.dataset.access === 'all').click();
      const button = node('methods').querySelectorAll('.dm-method-choice[data-method]').find(btn => btn.textContent.includes(name));
      assert(button, 'Unknown method: ' + name); const selected = button.dataset.method; button.click();
      assert.equal(node('methods').querySelectorAll('.dm-method-choice[data-method]').find(btn => btn.attrs['aria-pressed'] === 'true').dataset.method, selected);
    },
  };
}

const metadata = {
  methods: {
    canary_memory: { family: '数据集记忆', access: 'white-box', reference: 'Fixture A', allowed: ['repeats'], defaults: { repeats: 5 } },
    token_statistics: { family: '分布统计', access: 'gray-box', reference: 'Fixture B', allowed: ['delta'], defaults: { delta: 2 } },
  },
  dataset: { protected_count: 2, public_count: 1, samples: [{ doc_id: 'doc-1', text: '真实输入样例' }] },
  runtime: { python: '/env/bin/python', seed: 42, model: { name: '/models/Qwen', device: 'cuda:0', dtype: 'bfloat16', finetune: 'lora', lora_r: 8, lora_alpha: 16 } },
};
const job = (id, status = 'done', more = {}) => ({ id, status, elapsed: 10, model: '/models/Qwen', has_report: status === 'done', historical: true, ...more });
const report = label => ({ method: 'canary_memory', family: label, fraction: .5, seed: 42, model: '/models/Qwen',
  train: { steps: 10, epochs: 1, final_loss: .5 }, detection: { p_value: .001, alpha: .01, decision: 'watermarked', score: 1, n: 2, detail: { evidence: { kind: 'pairs', pairs: [{ doc_id: 'doc-1', member: 1, control: 2, delta: 1 }] } } } });
async function boot(history = { jobs: [] }, options = {}) {
  const ui = createHarness(options);
  await ui.respond('api/meta', structuredClone(metadata));
  assert.doesNotMatch(ui.node('env-info').textContent, /配置读取失败/, ui.node('env-info').textContent);
  await ui.respond('api/history?limit=100', history);
  return ui;
}
async function complete(ui, id, label = id) { await ui.respond('api/job?id=' + id, job(id)); await ui.respond('api/job/' + id + '/report', report(label)); }

async function liveLayoutContract() {
  assert(html.includes('configuration-left'), 'data and methods share the left column');
  assert(!/<details[^>]*id="parameter-details"/.test(html), 'parameters remain visible without a disclosure');
  for (const id of ['presets', 'shared-fields', 'method-fields', 'dataset-import-form', 'dataset-generate-form']) assert(html.includes('id="' + id + '"'));
  const ui = await boot();
  assert.equal(ui.node('runtime-card').open, false, 'advanced model environment remains optional');
  assert.equal(ui.node('methods').querySelectorAll('.dm-method-choice').length, 2);
  ui.node('methods').querySelectorAll('.dm-access-filter').find(button => button.dataset.access === 'gray-box').click();
  assert.equal(ui.node('methods').querySelectorAll('.dm-method-choice').length, 1);
  assert.equal(ui.node('method-count').textContent, '1 / 2 种方法');
  ui.method('分布统计');
  assert(ui.node('f-delta'), 'selected method parameters are immediately available');
  assert.equal(ui.node('live-chart-wrap').hidden, true, 'unrun experiments have no empty chart frame');
}

async function historyInitialSelection() {
  const ui = await boot({ active_id: 'active', jobs: [job('latest'), job('active', 'running', { has_report: false })] });
  await ui.respond('api/job?id=active', job('active', 'running', { has_report: false, log_tail: 'training step 2' }));
  assert.equal(ui.node('history-select').value, 'active', 'active experiment takes precedence over saved reports');
  assert.match(ui.node('status').textContent, /运行中/);
  assert.equal(ui.node('stop-btn').disabled, false);
  assert.equal(ui.node('history-select').disabled, true);
  const past = await boot({ jobs: [job('failed', 'failed'), job('latest'), job('older')] });
  await complete(past, 'latest', 'LATEST REPORT');
  assert.equal(past.node('history-select').value, 'latest');
  assert.match(past.node('json').textContent, /LATEST REPORT/);
  assert.equal(past.node('open-btn').disabled, false);
}

async function staleResponses() {
  const ui = await boot({ jobs: [job('A'), job('B')] });
  // A's report is slow; the user opens B before A returns.
  await ui.respond('api/job?id=A', job('A'));
  ui.select('B'); await complete(ui, 'B', 'REPORT B');
  await ui.respond('api/job/A/report', report('STALE REPORT A'));
  assert.match(ui.node('json').textContent, /REPORT B/);
  assert.doesNotMatch(ui.node('json').textContent, /STALE REPORT A/);
  assert.match(ui.node('status').textContent, /B/);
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
  assert.equal(ui.node('log-details').hidden, true, 'failed submission clears the waiting log');
  assert.equal(ui.node('log-empty').hidden, false);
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
      assert(chart.length > 0 && table.includes('<tbody><tr>'), id + ': evidence must have content');
      assert(!/NaN|undefined|Infinity/.test(chart), id + ': chart contains invalid values');
      assert(!/NaN|undefined|Infinity/.test(table), id + ': table contains invalid values');
      assert.equal(chart, replay.views.chart.innerHTML, id + ': same recorded evidence gives the same chart in both modes');
      assert.equal(table, replay.views['table-host'].innerHTML, id + ': same recorded evidence gives the same detail table in both modes');
      assert.equal(ui.node('metrics').innerHTML, replay.views.metrics.innerHTML, id + ': same report gives the same metric tiles in both modes');
      assert.equal(ui.node('live-result-summary').attrs['data-decision'], replay.views.summary.attrs['data-decision'], id + ': both modes show the same verdict');
      if (['pairs', 'scatter', 'cumulative'].includes(c.evidence.kind)) {
        assert.match(chart, /<(circle|polyline)\b/, id + ': expected recorded plotted values');
      } else if (c.evidence.kind === 'facts') {
        assert(table.includes(c.evidence.facts[0].entity), 'fact evidence must contain the recorded entity');
      } else if (c.evidence.kind === 'triggers') {
        assert(table.includes(c.evidence.trigger_input[0].input), 'trigger table contains recorded input evidence');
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
  assert(log.textContent.trim() || !ui.node('log-empty').hidden, 'waiting for the first line has visible feedback');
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
  const c = snapshot.methods.token_statistics.conditions.strong;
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

async function datasetImportGenerateAndRunSelection() {
  const ui = await boot();
  await ui.respond('api/datasets', { default_id: 'builtin', datasets: [{ id: 'builtin', name: '内置样例', protected_count: 96, public_count: 50 }] });
  await ui.respond('api/devices', { auto_device: 'cuda:7', gpus: [{ index: 7, device: 'cuda:7', memory_free_mb: 46000 }] });
  assert.match(ui.node('e-device').innerHTML, /自动选择最空闲 GPU.*cuda:7/);
  ui.node('dataset-import-toggle').click();
  assert.equal(ui.node('dataset-import-form').hidden, false);
  const protectedText = '{"doc_id":"p1","text":"private one"}\n{"doc_id":"p2","text":"private two"}\n';
  const publicText = '{"doc_id":"c1","text":"public"}\n';
  ui.node('dataset-protected-file').files = [{ size: 100, text: async () => protectedText }];
  ui.node('dataset-public-file').files = [{ size: 50, text: async () => publicText }];
  ui.node('dataset-import-name').value = '用户数据';
  ui.node('dataset-import-btn').click(); await flush();
  const request = ui.calls.find(call => call.url === 'api/datasets/import');
  assert.deepEqual(JSON.parse(request.options.body), { name: '用户数据', protected_jsonl: protectedText, public_jsonl: publicText });
  await ui.respond('api/datasets/import', { id: 'uploaded', name: '用户数据', protected_count: 2, public_count: 1, source: 'import' });
  assert.equal(ui.node('dataset-select').value, 'uploaded');
  assert.match(ui.node('dataset-count').textContent, /2 条受保护文本.*1 条公共文本/);
  ui.node('run-btn').click(); await flush();
  assert.equal(JSON.parse(ui.calls.find(call => call.url === 'api/run').options.body).dataset_id, 'uploaded', 'run uses selected uploaded dataset');
  await ui.respond('api/run', { error: 'controlled rejection' }, 503);
  ui.node('dataset-generate-toggle').click();
  ui.node('dataset-generate-btn').click(); await flush();
  const generated = ui.calls.find(call => call.url === 'api/datasets/generate');
  assert.equal(JSON.parse(generated.options.body).protected_count, 96);
  await ui.respond('api/datasets/generate', { id: 'generated', name: '合成数据', protected_count: 96, public_count: 50, source: 'generated' });
  assert.equal(ui.node('dataset-select').value, 'generated');
  assert.equal(ui.node('dataset-generate-form').hidden, true);
  assert.match(ui.node('dataset-downloads').innerHTML, /generated\/download\?kind=protected/);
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

(async () => {
  const flows = [terminalHistoryRestoresWholeLogBeforeClosing, workerEndingDuringDisconnectStillResumesLog, changingHistoryCancelsUndrainedStream, incrementalStreamReconnectsAndPreservesFailure, datasetImportGenerateAndRunSelection, activeLogsStreamFollowAndRespectReadingPosition, submittedJobShowsWaitingLogBeforeFirstLine, liveLayoutContract, historyInitialSelection, staleResponses, pendingRunClearsOldResult, pollFailureRecoversAndStopFailureVisible, inputDraftsSurviveMethodSwitches, terminalFailureReleasesRunGate, stopDuringReportFetchShowsTerminalReport, recordedEvidenceRendersForEveryMethod, adjustableSignificanceLevel, selectedSignificanceControlsCumulativeBand];
  for (const flow of flows) { await flow(); console.log('passed: ' + flow.name); }
  console.log(flows.length + ' frontend state flows passed.');
})().catch(error => { console.error(error); process.exitCode = 1; });
