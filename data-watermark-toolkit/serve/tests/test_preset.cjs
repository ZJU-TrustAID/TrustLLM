const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');
const script = fs.readFileSync(path.join(__dirname, '../static/preset.js'), 'utf8');
const presetCss = fs.readFileSync(path.join(__dirname, '../static/preset.css'), 'utf8');
const methodsScript = fs.readFileSync(path.join(__dirname, '../static/methods.js'), 'utf8');
const resultsScript = fs.readFileSync(path.join(__dirname, '../static/results.js'), 'utf8');
const html = fs.readFileSync(path.join(__dirname, '../static/index.html'), 'utf8');
const i18nScript = html.match(/<script id="datamark-i18n">([\s\S]*?)<\/script>/)[1];
const escapeHTML = value => String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\"/g, '&quot;').replace(/'/g, '&#39;');
const withoutHighlights = html => html.replace(/<\/?mark\b[^>]*>/g, '');
const source = JSON.parse(fs.readFileSync(path.join(__dirname, '../../demo/llm/webdemo/real_demo.json'), 'utf8'));
const publishedProtocol = 'qwen35-4b-refresh-v1';
class Element {
  constructor(tag = 'div') { this.tag = tag; this.children = []; this.dataset = {}; this.attrs = {}; this.events = {}; this.style = {}; this.classList = { toggle() {} }; this._html = ''; this._text = ''; this.open = false; }
  set innerHTML(value) {
    this._html = value; this.children = [];
    if (this === rootRef) {
      this.views = {};
      for (const match of value.matchAll(/<([a-z]+)[^>]*data-view="([^"]+)"[^>]*>/g)) {
        const el = new Element(match[1]); this.views[match[2]] = el; this.appendChild(el);
      }
    }
  }
  get innerHTML() { return this._html || this._text || this.children.map((child) => child.outerHTML).join(''); }
  get outerHTML() { return '<' + this.tag + Object.entries(this.attrs).map(([key, value]) => ' ' + key + '=\"' + value + '\"').join('') + '>' + this.innerHTML + '</' + this.tag + '>'; }
  set textContent(v) { this._text = String(v); this._html = ''; this.children = []; }
  get textContent() { return this._text || this._html.replace(/<[^>]*>/g, '') || this.children.map(child => child.textContent).join(''); }
  appendChild(el) { el.parent = this; this.children.push(el); return el; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k]; }
  addEventListener(event, fn) { (this.events[event] ||= []).push(fn); }
  querySelector(selector) { return this.views[selector.match(/data-view="([^"]+)"/)[1]]; }
  querySelectorAll(selector) { return selector === 'details' ? this.children.filter((x) => x.tag === 'details') : []; }
  dispatch(event, values = {}) { for (const fn of this.events[event] || []) fn({ target: this, currentTarget: this, preventDefault() {}, stopPropagation() {}, ...values }); }
  click() { this.dispatch('click'); }
}
function installPickerDOM(Element, document, window, roots) {
  const matches = (el, selector) => {
    if (selector === 'button:not(:disabled)') return el.tag === 'button' && !el.disabled;
    const attribute = selector.match(/\[([\w-]+)(?:="([^"]*)")?\]/);
    const klass = selector.match(/\.([\w-]+)/);
    const tag = selector.match(/^[a-z]+/);
    return (!tag || el.tag === tag[0]) && (!klass || String(el.className || el.attrs.class || '').split(/\s+/).includes(klass[1])) &&
      (!attribute || (attribute[1].startsWith('data-') ? el.dataset[attribute[1].slice(5)] : el.attrs[attribute[1]]) !== undefined &&
        (attribute[2] === undefined || (attribute[1].startsWith('data-') ? el.dataset[attribute[1].slice(5)] : el.attrs[attribute[1]]) === attribute[2]));
  };
  const oldQuery = Element.prototype.querySelector, oldClosest = Element.prototype.closest;
  Element.prototype.querySelectorAll = function(selector) {
    const found = []; const visit = node => { for (const child of node.children) { if (matches(child, selector)) found.push(child); visit(child); } }; visit(this); return found;
  };
  Element.prototype.querySelector = function(selector) {
    if (this.views && selector.startsWith('[data-view=')) return oldQuery.call(this, selector);
    return this.querySelectorAll(selector)[0] || null;
  };
  Element.prototype.contains = function(target) { return this === target || this.children.some(child => child.contains(target)); };
  Element.prototype.closest = function(selector) {
    for (let node = this; node; node = node.parent) if (matches(node, selector)) return node;
    return selector === '.field' && oldClosest ? oldClosest.call(this, selector) : null;
  };
  Element.prototype.remove = function() { if (this.parent) this.parent.children = this.parent.children.filter(child => child !== this); this.parent = null; };
  Element.prototype.removeEventListener = function(event, fn) { this.events[event] = (this.events[event] || []).filter(item => item !== fn); };
  Element.prototype.focus = function() { document.activeElement = this; };
  Element.prototype.getBoundingClientRect = function() { return { left: 20, top: 30, right: 420, bottom: 78, width: 400, height: 48 }; };
  Object.defineProperty(Element.prototype, 'offsetHeight', { configurable: true, get() { return this.hidden ? 0 : Math.min(520, Math.max(48, this.children.length * 56)); } });
  for (const target of [document, window]) {
    const events = {};
    target.addEventListener = (event, fn) => (events[event] ||= []).push(fn);
    target.removeEventListener = (event, fn) => { events[event] = (events[event] || []).filter(item => item !== fn); };
    target.dispatchEvent = event => { event.preventDefault ||= () => { event.defaultPrevented = true; }; event.stopPropagation ||= () => {}; for (const fn of [...events[event.type] || []]) fn(event); };
  }
  const body = new Element('body'); document.body = body; document.activeElement = body;
  roots.forEach(root => body.appendChild(root)); window.innerWidth = 1280; window.innerHeight = 900;
  const documentQueryAll = document.querySelectorAll?.bind(document);
  document.querySelectorAll = selector => selector === 'button:not(:disabled)' ? body.querySelectorAll(selector) : documentQueryAll ? documentQueryAll(selector) : body.querySelectorAll(selector);
  document.querySelector = selector => body.querySelector(selector);
}
let rootRef;
async function mount(data = source, status = 200, fetchResponse, language = 'zh') {
  const root = new Element('main'); rootRef = root; root.dataset.source = 'api/replay';
  const calls = [];
  const context = { document: { getElementById: (id) => id === 'preset-app' ? root : null,
      createElement: (tag) => new Element(tag), createElementNS: (_, tag) => new Element(tag) },
    fetch: async (url) => {
      calls.push(url);
      return fetchResponse ? fetchResponse(url) : { ok: status === 200, status, json: async () => structuredClone(data) };
    },
    console, window: {} };
  installPickerDOM(Element, context.document, context.window, [root]);
  root.pickerDocument = context.document;
  vm.createContext(context);
  context.Lang = { lang: () => language, apiFetch: context.fetch };
  vm.runInContext(i18nScript, context, { filename: 'i18n.js' });
  vm.runInContext(methodsScript, context, { filename: 'methods.js' });
  vm.runInContext(resultsScript, context, { filename: 'results.js' });
  vm.runInContext(script, context, { filename: 'preset.js' });
  await new Promise(setImmediate);
  return { root, calls };
}
function methodButtons(root) { return root.pickerDocument.body.querySelectorAll('.dm-method-choice[data-method]'); }
function chooseMethod(root, id) {
  const aliases = { '白盒': 'white-box', '灰盒': 'gray-box', '黑盒': 'black-box' };
  const access = aliases[source.methods[id]?.access] || source.methods[id]?.access;
  const category = root.views.methods.querySelectorAll('.dm-access-filter').find(button => button.dataset.access === access);
  assert(category, 'Unknown replay access category for ' + id); category.click();
  const b = methodButtons(root).find(x => x.dataset.method === id); assert(b, 'Unknown replay method: ' + id); b.click();
  assert.equal(methodButtons(root).find(x => x.attrs['aria-pressed'] === 'true').dataset.method, id, 'category choices reflect selected method');
  assert.equal(root.pickerDocument.body.querySelectorAll('.dm-method-menu').length, 0, 'method choices never use a portal dropdown');
}
function chooseCondition(root, id) { const b = root.views.conditions.children.find((x) => x.dataset.condition === id); assert(b); b.click(); }
function walk(el, fn) { fn(el); el.children.forEach((c) => walk(c, fn)); }
async function testDatasetSwitching() {
  const datasetId = 'bundled-e79409f17763ea3a';
  const books = structuredClone(source);
  Object.assign(books.meta, { dataset_id: datasetId, dataset: '三国演义' });
  for (const method of Object.values(books.methods)) {
    for (const [condition, record] of Object.entries(method.conditions)) {
      method.conditions[condition] = { status: 'pending', fraction: record.fraction };
    }
  }
  const partial = structuredClone(books);
  partial.methods.version_pair.conditions.strong = {
    ...source.methods.version_pair.conditions.strong, status: 'ready',
    material_examples: [{ id: 'pg23950-001-001', fields: [['原始文本', '三国演义样本文字']] }],
  };
  partial.methods.trigger_behavior.conditions.weak = {
    ...source.methods.trigger_behavior.conditions.strong, status: 'ready',
    p: 1e-8, alpha: 1e-8, provenance: { dataset_id: datasetId },
  };
  const pending = [];
  const response = (data, status = 200) => ({ ok: status === 200, status, json: async () => structuredClone(data) });
  const { root, calls } = await mount(source, 200, (url) => url === 'api/replay'
    ? response(source) : new Promise((resolve) => pending.push(resolve)));
  const select = (id) => {
    root.views['dataset-select'].value = id;
    root.views['dataset-select'].dispatch('change');
  };
  const flush = () => new Promise(setImmediate);
  const assertNoEvidence = () => {
    assert.equal(root.views['material-card'].hidden, true);
    assert.equal(root.views.material.innerHTML, '');
    assert.equal(root.views['evidence-card'].hidden, true);
    assert.equal(root.views.metrics.hidden, true);
    assert.equal(root.views.chart.innerHTML, '');
    assert.equal(root.views['table-host'].innerHTML, '');
    assert.equal(root.views.metrics.innerHTML, '');
    assert.equal(root.views.summary.attrs['data-decision'], 'unknown');
  };

  assert.match(root._html, /<option value="builtin">凤尾鱼观测集<\/option>/);
  assert.match(root._html, /<option value="bundled-e79409f17763ea3a">三国演义<\/option>/);
  chooseMethod(root, 'version_pair');
  chooseCondition(root, 'weak');
  assert(root.views.chart.children.length > 0);
  select(datasetId);
  assert.equal(root.dataset.loadState, 'loading');
  assert.equal(root.attrs['aria-busy'], 'true');
  assertNoEvidence();
  pending.shift()(response(books));
  await flush();
  assert.equal(root.dataset.loadState, 'ready', 'all-pending data remains selectable');
  assert.equal(methodButtons(root).find(button => button.attrs['aria-pressed'] === 'true').dataset.method, 'version_pair');
  assert.equal(root.views.conditions.children.find(button => button.attrs['aria-pressed'] === 'true').dataset.condition, 'weak');
  assert.match(root.views.summary.textContent, /待更新/);
  assertNoEvidence();

  select('builtin');
  await flush();
  assert.equal(root.views['evidence-card'].hidden, false);
  select(datasetId);
  pending.shift()(response(partial));
  await flush();
  assert.match(root.views.summary.textContent, /待更新/, 'only the requested case can supply evidence');
  chooseCondition(root, 'strong');
  assert.equal(root.views['evidence-card'].hidden, false);
  assert.equal(root.views['material-card'].hidden, false);
  assert.match(root.views.material.textContent, /三国演义样本文字/);
  chooseCondition(root, 'weak');
  assertNoEvidence();
  chooseMethod(root, 'trigger_behavior');
  assert.equal(root.views.summary.attrs['data-decision'], 'clean', 'book case uses its recorded threshold');
  assert.match(root.views.summary.innerHTML, /0\.000001%/);
  chooseMethod(root, 'version_pair');

  select('builtin');
  await flush();
  select(datasetId);
  select('builtin');
  await flush();
  pending.shift()(response(partial));
  await flush();
  assert.equal(root.dataset.loadState, 'ready');
  assert.equal(root.attrs['aria-busy'], 'false');
  assert.equal(root.views['evidence-card'].hidden, false, 'late book response cannot hide the selected fish evidence');
  assert.doesNotMatch(root.views.material.textContent, /三国演义样本文字/);

  select(datasetId);
  pending.shift()(response(source));
  await flush();
  assert.equal(root.dataset.loadState, 'error', 'old backend cannot silently show fish data for the book');
  assertNoEvidence();
  select('builtin');
  await flush();
  select(datasetId);
  pending.shift()(response(null, 503));
  await flush();
  assert.equal(root.dataset.loadState, 'error');
  assertNoEvidence();
  assert(calls.filter(url => url !== 'api/replay').every(url => url === 'api/replay?dataset_id=' + datasetId));
}
async function testPreset() {
  const { root, calls } = await mount();
  assert.equal(root.dataset.loadState, 'ready');
  const markup = root._html;
  assert(markup.includes('wm-preset-config-left'), 'data and methods share a left column');
  assert(!/<details[^>]*wm-preset-parameter-details/.test(markup), 'replay parameters are always visible');
  assert(markup.includes('04</span>参数设置'));
  const cssRules = [...presetCss.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)];
  assert(!cssRules.some(([, selector, body]) => /\.wm-preset-params(?![\w-])/.test(selector) && /grid-column\s*:\s*1\s*\/\s*-1/.test(body)), 'no parameter CSS rule can force the card across both columns');
  assert(cssRules.some(([, selector, body]) => selector.trim() === '.wm-preset-config-grid' && (body.match(/minmax\(/g) || []).length >= 2), 'desktop replay has two actual CSS grid columns');
  assert(!markup.includes('data-view="model"'), 'replay hides the model value');
  assert(markup.includes('data-view="experiment-settings"') && markup.includes('data-view="params"'));
  for (const obsolete of ['data-view="dataset"', 'data-view="reference"', 'data-view="condition-note"', 'data-view="intro"', '实验模型</span>']) assert(!markup.includes(obsolete), 'replay omits redundant copy: ' + obsolete);

  assert.equal(methodButtons(root).length, 2, 'only the selected white-box category is initially shown');
  assert.equal(root.views['method-count'].textContent, '5');
  const filters = () => root.views.methods.querySelectorAll('.dm-access-filter');
  assert.deepEqual(filters().map(button => button.textContent), ['黑盒', '灰盒', '白盒'], 'three category buttons have no all-method view or repeated counts');
  for (const [access, expected, first] of [['black-box', 2, 'fictitious_knowledge'], ['gray-box', 1, 'token_statistics'], ['white-box', 2, 'canary_memory']]) {
    filters().find(button => button.dataset.access === access).click();
    assert.equal(methodButtons(root).length, expected, 'category limits visible methods to ' + access);
    assert.equal(root.views['method-count'].textContent, '5');
    assert.equal(methodButtons(root).find(button => button.attrs['aria-pressed'] === 'true').dataset.method, first, 'switching category selects its first method');
  }
  chooseMethod(root, 'version_pair');
  filters().find(button => button.dataset.access === 'black-box').click();
  filters().find(button => button.dataset.access === 'white-box').click();
  assert.equal(methodButtons(root).find(button => button.attrs['aria-pressed'] === 'true').dataset.method, 'version_pair', 'category remembers its last selected method across rerenders');
  chooseMethod(root, 'canary_memory');
  assert.equal(root.dataset.selected, 'true');
  assert(methodButtons(root).every(choice => !choice.children.length), 'method buttons show only their name');

  assert.equal(methodButtons(root).find((button) => button.attrs['aria-pressed'] === 'true').dataset.method, 'canary_memory');
  assert.equal(root.views.conditions.children.find((button) => button.attrs['aria-pressed'] === 'true').dataset.condition, 'strong');
  assert.equal(root.views['evidence-card'].hidden, false);
  assert.equal(root.views['result-number'].textContent, '07');
  assert.equal(root.views.conditions.children.length, 3);
  const defaultCase = source.methods.canary_memory.conditions.strong;
  if (defaultCase.provenance?.protocol !== publishedProtocol) {
    const firstPair = defaultCase.evidence.pairs[0];
    assert(root.views.material.innerHTML.includes(firstPair.doc_text), 'default shows actual source material');
    assert(root.views.material.innerHTML.includes(firstPair.doc_text + Array(firstPair.repeats).fill(' ' + firstPair.trap).join('')), 'default shows recorded training material');
  }
  assert(root.views['table-host'].innerHTML.includes('成员 NLL'), 'model scores belong in the output evidence table');
  assert(root.views.chart.children.length > 0, 'default chart is populated');
  const markerData = structuredClone(source);
  markerData.methods.canary_memory.conditions.strong.evidence.pairs = [
    { member: 1, control: 3, delta: 2 },
    { member: 2, control: 2, delta: 0 },
    { member: 3, control: 1, delta: -2 },
  ];
  const markerChart = (await mount(markerData)).root.views.chart;
  const circles = markerChart.children.filter(el => el.tag === 'circle').map(el => el.attrs);
  assert.equal(circles.length, 10, 'legend, sample rows and means each draw both markers');
  const [legendControl, legendMember] = circles;
  assert(legendControl.stroke && legendControl.fill !== legendControl.stroke);
  assert(!legendMember.stroke && legendMember.fill !== legendControl.fill);
  for (const [control, member] of [circles.slice(4, 6), circles.slice(-2)]) {
    assert.equal(control.cy, member.cy);
    assert.equal(control.cx, member.cx, 'both scores retain their data coordinates when equal');
    assert.equal(control.stroke, legendControl.stroke);
    assert.equal(control.fill, legendControl.fill);
    assert.equal(member.fill, legendMember.fill);
    assert(Number(control.r) - Number(control['stroke-width']) / 2 > Number(member.r),
      'the ring and filled marker remain distinguishable when centered together');
  }
  assert.match(markerChart.attrs['aria-label'], /深灰空心圆为非成员，绿色实心圆为成员/);
  assert(root.views.summary.innerHTML.includes('内容记忆型'));
  for (const name of ['source', 'result-details', 'threshold-note']) assert(!root.views[name] || root.views[name].hidden, name + ' must stay hidden');
  let count = 0, seeds = 0, publishedCount = 0;
  for (const [id, method] of Object.entries(source.methods)) {
    chooseMethod(root, id);
    assert.equal(root.dataset.selected, 'true');
    assert.equal(root.views['evidence-card'].hidden, false);
    assert.equal(root.views['result-number'].textContent, '07');
    for (const [condition, expected] of Object.entries(method.conditions)) {
      chooseCondition(root, condition); count++; seeds += expected.seeds.length;
      const published = expected.provenance?.protocol === publishedProtocol;
      if (published) publishedCount++;
      const alpha = published ? expected.alpha : .01;
      const label = Number((alpha * 100).toPrecision(6)) + '%';
      const reading = expected.evidence.reading_mode || expected.evidence.scoring === 'student_next_token' ||
        expected.detail?.protocol_version === 'maryland-reading-v1';
      const decision = (reading && !(expected.n > 0)) || !Number.isFinite(expected.p)
        ? 'unknown' : expected.p < alpha ? 'watermarked' : 'clean';
      assert(root.views.chart.children.length > 0, id + '/' + condition);
      if (expected.material_examples?.length) {
        for (const [label, value] of expected.material_examples[0].fields) {
          assert(root.views.material.innerHTML.includes(escapeHTML(label)), id + '/' + condition + ': actual training field label is visible');
          assert(withoutHighlights(root.views.material.innerHTML).includes(escapeHTML(value)), id + '/' + condition + ': actual training field value is visible');
        }
      }

      walk(root.views.chart, (el) => assert(!Object.values(el.attrs).some((s) => /NaN|undefined|Infinity/.test(s)), id + '/' + condition + ': invalid SVG'));
      assert.equal(root.views.summary.attrs['data-decision'], decision);
      assert(root.views.metrics.innerHTML.includes('<b>' + label + '</b>'), 'result displays the effective significance level');
      const visible = [root.views.summary.innerHTML, root.views.metrics.innerHTML, root.views['panel-caption'].textContent];
      walk(root.views.chart, (el) => visible.push(el.textContent));
      assert(!visible.join(' ').includes('原实验'), 'old experiment threshold must not appear');
      for (const name of ['source', 'result-details', 'threshold-note']) assert(!root.views[name] || root.views[name].hidden, name + ' must stay hidden after every selection');
      if (id === 'token_statistics' && expected.evidence.flags.length) {
        if (reading) {
          assert(root.views['panel-caption'].textContent.includes('下一 token 预测'), 'reading caption describes predictions');
          assert(root.views.chart.attrs['aria-label'].includes('学生预测'), 'reading chart has a matching accessible name');
        } else {
          assert(root.views['panel-caption'].textContent.includes('99%'), 'legacy caption uses 99% confidence at alpha=1%');
          assert(root.views.chart.attrs['aria-label'].includes('99%'), 'legacy accessible chart label uses 99% confidence');
        }
        const n = expected.evidence.flags.length, gamma = expected.evidence.gamma;
        const band = root.views.chart.children.find((el) => el.tag === 'path' && el.attrs.d?.endsWith('Z'));
        assert(band, 'cumulative plot has a null fluctuation band');
        const points = [...band.attrs.d.matchAll(/[ML]([-+\deE.]+),([-+\deE.]+)/g)].map((x) => [Number(x[1]), Number(x[2])]);
        const se = Math.sqrt(gamma * (1 - gamma) / n), z = 2.5758293035489004;
        const upper = 34 + 388 * (1 - Math.min(1, gamma + z * se));
        const lower = 34 + 388 * (1 - Math.max(0, gamma - z * se));
        assert(Math.abs(points[n - 1][1] - upper) < 1e-8, 'upper band uses 99% normal critical value');
        assert(Math.abs(points[n][1] - lower) < 1e-8, 'lower band uses 99% normal critical value');
      }
      if (id === 'canary_memory' && condition === 'clean') {
        assert(!root.views.material.innerHTML.includes('>训练文本<'), 'clean control must not imply injection');
        if (expected.material_examples?.length) {
          assert(root.views.material.innerHTML.includes('负对照训练文本'), 'negative control shows actual unwatermarked training text');
        } else assert(root.views.material.innerHTML.includes('预先生成的 trap（未注入）'));
      }
    }
  }
  assert.equal(count, 15);
  if (!publishedCount) assert.equal(seeds, 38);
  chooseMethod(root, 'version_pair'); chooseCondition(root, 'weak');
  root.views.next.click();
  const before = [root.views['sample-number'].textContent, root.views.summary.innerHTML];
  root.hidden = true; root.hidden = false;
  assert.deepEqual([root.views['sample-number'].textContent, root.views.summary.innerHTML], before);
  assert.deepEqual(calls, ['api/replay']);
  for (const [p, decision] of [[.01835, 'clean'], [.01, 'clean'], [.00999, 'watermarked']]) {
    const changed = structuredClone(source);
    const c = changed.methods.canary_memory.conditions.strong;
    delete c.provenance;
    c.p = p; c.alpha = .05; c.decision = decision === 'clean' ? 'watermarked' : 'clean';
    changed.meta.alpha = .05;
    const altered = (await mount(changed)).root;
    assert.equal(altered.views.summary.attrs['data-decision'], decision, 'fixed 1% decision overrides stale report fields at p=' + p);
    assert(altered.views.metrics.innerHTML.includes('1%'));
  }
  const mixed = structuredClone(source);
  const strictAlpha = 1e-8;
  for (const [id, p] of [['strong', strictAlpha], ['weak', strictAlpha / 2]]) {
    const condition = mixed.methods.trigger_behavior.conditions[id];
    condition.provenance = { protocol: publishedProtocol };
    condition.alpha = strictAlpha;
    condition.p = p;
    condition.detail.alpha = .01;
  }
  const legacy = mixed.methods.trigger_behavior.conditions.clean;
  delete legacy.provenance;
  legacy.alpha = strictAlpha;
  legacy.p = .005;
  const mixedReplay = (await mount(mixed)).root;
  chooseMethod(mixedReplay, 'trigger_behavior');
  for (const [id, decision, label] of [
    ['strong', 'clean', '0.000001%'],
    ['weak', 'watermarked', '0.000001%'],
    ['clean', 'watermarked', '1%'],
  ]) {
    chooseCondition(mixedReplay, id);
    assert.equal(mixedReplay.views.summary.attrs['data-decision'], decision, id + ': strict p < alpha');
    assert(mixedReplay.views.summary.innerHTML.includes('α = ' + label));
    assert(mixedReplay.views.metrics.innerHTML.includes('<b>' + label + '</b>'));
  }
  const archivedMaterial = structuredClone(source);
  archivedMaterial.methods.token_statistics.conditions.strong.material_examples = [
    { id: 'archived-training-1', fields: [['原始观测文本', '同一条真实观测记录'], ['实际训练文本', '同一条真实观测记录中的已嵌入水印文本']] },
  ];
  const materialReplay = (await mount(archivedMaterial)).root;
  chooseMethod(materialReplay, 'token_statistics');
  assert(materialReplay.views.material.innerHTML.includes('同一条真实观测记录中的已嵌入水印文本'), 'archived training material is displayed as the watermarked data example');
  const spreadCanary = structuredClone(source);
  const canary = spreadCanary.methods.canary_memory.conditions.strong;
  delete canary.material_examples;
  const pair = canary.evidence.pairs[0];
  const original = '原文 <前半> 中间 & 结尾';
  const trap = '<trap&>';
  const training = '原文 <前半> <trap&> 中间 & <trap&> 结尾';
  const control = '<control>';
  canary.evidence.pairs = [
    { ...pair, delta: 2, original_text: original, training_text: training, insertion_offsets: [7, 12],
      doc_text: '不对应的内置原文', trap, control_trap: control, repeats: 2 },
    { ...pair, delta: 1, insertion_offsets: [3], doc_text: '无实际来源的内置原文',
      trap: '未记录的训练样本 trap', repeats: 1 },
  ];
  const spreadReplay = (await mount(spreadCanary)).root;
  const renderedOriginal = escapeHTML(original);
  const renderedTraining = escapeHTML(training);
  const table = withoutHighlights(spreadReplay.views['table-host'].innerHTML);
  const shownMaterial = withoutHighlights(spreadReplay.views.material.innerHTML);
  assert(table.includes(`<td class="doc">${renderedOriginal}</td><td class="doc">${renderedTraining}</td>`),
    'the shared evidence table shows the recorded original and complete inserted training text');
  assert(shownMaterial.includes(`<p>${renderedOriginal}</p>`) && shownMaterial.includes(`<p>${renderedTraining}</p>`),
    'replay material uses the same recorded text without repeating the trap at the end');
  assert(table.includes(escapeHTML(control)) && !table.includes('内置原文'),
    'control text is escaped and the built-in corpus is ignored for new evidence');
  assert(table.includes('未记录的训练样本 trap ×1') && !table.includes('未记录的训练样本 trap ×2'),
    'trap repetition counts come from each row');
  spreadReplay.views.next.click();
  assert(spreadReplay.views.material.innerHTML.includes('<span>训练文本</span><p>未提供</p>'),
    'a new row with offsets and no training text never uses the legacy append fallback');
  const fallbackData = structuredClone(source);
  delete fallbackData.methods.canary_memory;
  const fallback = (await mount(fallbackData)).root;
  assert.equal(fallback.dataset.loadState, 'ready');
  assert.equal(methodButtons(fallback).find((button) => button.attrs['aria-pressed'] === 'true').dataset.method, 'version_pair');
  assert(fallback.views.chart.children.length > 0, 'valid fallback replay also starts populated');
  const failed = (await mount(source, 503)).root;
  assert.equal(failed.dataset.loadState, 'error');
  assert(failed.views.summary.textContent.includes('没有可回放'));
  const englishBook = structuredClone(source);
  const bookId = 'bundled-f51bc8e8dd62c938';
  englishBook.meta.dataset_id = bookId;
  const preview = await mount(source, 200, (url) => ({ ok: true, status: 200, json: async () => url === 'api/replay' ? source : englishBook }), 'en');
  assert.deepEqual(preview.calls, ['api/replay?dataset_id=' + bookId]);
  assert.equal(preview.root.views['dataset-select'].value, bookId);
  const english = preview.root;
  assert.match(english._html, /Anchovy Observations/);
  assert.match(english._html, /Romance of the Three Kingdoms/);
  assert.match(english._html, /Pride and Prejudice/);
  assert.match(english.views.conditions.children[0].textContent, /Strong Injection/);
  assert.match(english.views['view-title'].textContent, /Content Memorization.*Trap NLL/);
  assert(english.views.material.innerHTML.includes(escapeHTML(
    source.methods.canary_memory.conditions.strong.material_examples[0].fields[0][1])),
  'the English replay preserves the original experiment text');
  await testDatasetSwitching();
  console.log(JSON.stringify({ status: 'passed', methods: 5, conditions: count, seed_rows: seeds,
    initial_state: 'canary_memory/strong selected; actual material, chart and statistics visible',
    svg: 'all 15 valid; cumulative band independently checked at 99%',
    decisions: '1% for legacy slots and recorded alpha for published slots', hidden_toggle: 'state preserved',
    dataset_switching: 'pending, published, errors and out-of-order responses passed', error_state: 'passed' }));
}
module.exports = { i18nScript, mount, chooseMethod, chooseCondition, installPickerDOM };
if (require.main === module) testPreset().catch((error) => { console.error(error); process.exitCode = 1; });
