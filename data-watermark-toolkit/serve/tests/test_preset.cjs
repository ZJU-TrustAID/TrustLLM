const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');
const script = fs.readFileSync(path.join(__dirname, '../static/preset.js'), 'utf8');
const methodsScript = fs.readFileSync(path.join(__dirname, '../static/methods.js'), 'utf8');
const resultsScript = fs.readFileSync(path.join(__dirname, '../static/results.js'), 'utf8');
const escapeHTML = value => String(value).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/\"/g, '&quot;').replace(/'/g, '&#39;');
const source = JSON.parse(fs.readFileSync(path.join(__dirname, '../../demo/llm/webdemo/real_demo.json'), 'utf8'));
class Element {
  constructor(tag = 'div') { this.tag = tag; this.children = []; this.dataset = {}; this.attrs = {}; this.events = {}; this.style = {}; this._html = ''; this._text = ''; this.open = false; }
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
async function mount(data = source, status = 200) {
  const root = new Element('main'); rootRef = root; root.dataset.source = 'api/replay';
  const calls = [];
  const context = { document: { getElementById: (id) => id === 'preset-app' ? root : null,
      createElement: (tag) => new Element(tag), createElementNS: (_, tag) => new Element(tag) },
    fetch: async (url) => { calls.push(url); return { ok: status === 200, status, json: async () => structuredClone(data) }; },
    console, window: {} };
  installPickerDOM(Element, context.document, context.window, [root]);
  root.pickerDocument = context.document;
  vm.createContext(context);
  vm.runInContext(methodsScript, context, { filename: 'methods.js' });
  vm.runInContext(resultsScript, context, { filename: 'results.js' });
  vm.runInContext(script, context, { filename: 'preset.js' });
  await new Promise(setImmediate);
  return { root, calls };
}
function methodButtons(root) { return root.pickerDocument.body.querySelectorAll('.dm-method-choice[data-method]'); }
function chooseMethod(root, id) {
  const all = root.views.methods.querySelectorAll('.dm-access-filter').find(button => button.dataset.access === 'all');
  all.click();
  const b = methodButtons(root).find(x => x.dataset.method === id); assert(b, 'Unknown replay method: ' + id); b.click();
  assert.equal(methodButtons(root).find(x => x.attrs['aria-pressed'] === 'true').dataset.method, id, 'inline choices reflect selected method');
  assert.equal(root.pickerDocument.body.querySelectorAll('.dm-method-menu').length, 0, 'method choices never use a portal dropdown');
}
function chooseCondition(root, id) { const b = root.views.conditions.children.find((x) => x.dataset.condition === id); assert(b); b.click(); }
function walk(el, fn) { fn(el); el.children.forEach((c) => walk(c, fn)); }
async function testPreset() {
  const { root, calls } = await mount();
  assert.equal(root.dataset.loadState, 'ready');
  const markup = root._html;
  assert(markup.includes('wm-preset-config-left'), 'data and methods share a left column');
  assert(!/<details[^>]*wm-preset-parameter-details/.test(markup), 'replay parameters are always visible');
  assert(markup.includes('04</span>参数设置'));
  assert.equal(methodButtons(root).length, 5, 'all methods are listed initially');
  assert.equal(root.views['method-count'].textContent, '5 种方法');
  const filters = () => root.views.methods.querySelectorAll('.dm-access-filter');
  for (const [access, expected] of [['black-box', 2], ['gray-box', 1], ['white-box', 2]]) {
    filters().find(button => button.dataset.access === access).click();
    assert.equal(methodButtons(root).length, expected, 'filter limits visible methods to ' + access);
    assert.equal(root.views['method-count'].textContent, expected + ' / 5 种方法');
  }
  filters().find(button => button.dataset.access === 'all').click();
  assert.equal(methodButtons(root).length, 5);
  assert.equal(root.dataset.selected, 'true', 'filters preserve the selected experiment');
  assert(methodButtons(root).every(choice => choice.querySelector('small') && choice.querySelector('em')), 'choices show descriptions and access labels');

  assert.equal(methodButtons(root).find((button) => button.attrs['aria-pressed'] === 'true').dataset.method, 'canary_memory');
  assert.equal(root.views.conditions.children.find((button) => button.attrs['aria-pressed'] === 'true').dataset.condition, 'strong');
  assert.equal(root.views['evidence-card'].hidden, false);
  assert.equal(root.views['result-number'].textContent, '07');
  assert.equal(root.views.conditions.children.length, 3);
  const firstPair = source.methods.canary_memory.conditions.strong.evidence.pairs[0];
  assert(root.views.material.innerHTML.includes(firstPair.doc_text), 'default shows actual source material');
  assert(root.views.material.innerHTML.includes(firstPair.doc_text + Array(firstPair.repeats).fill(' ' + firstPair.trap).join('')), 'default shows recorded training material');
  assert(root.views['table-host'].innerHTML.includes('成员 NLL'), 'model scores belong in the output evidence table');
  assert(root.views.chart.children.length > 0, 'default chart is populated');
  assert(root.views.summary.innerHTML.includes('检出水印'));
  for (const name of ['source', 'result-details', 'threshold-note']) assert(!root.views[name] || root.views[name].hidden, name + ' must stay hidden');
  let count = 0, seeds = 0;
  for (const [id, method] of Object.entries(source.methods)) {
    chooseMethod(root, id);
    assert.equal(root.dataset.selected, 'true');
    assert.equal(root.views['evidence-card'].hidden, false);
    assert.equal(root.views['result-number'].textContent, '07');
    for (const [condition, expected] of Object.entries(method.conditions)) {
      chooseCondition(root, condition); count++; seeds += expected.seeds.length;
      assert(root.views.chart.children.length > 0, id + '/' + condition);
      if (expected.material_examples?.length) {
        for (const [label, value] of expected.material_examples[0].fields) {
          assert(root.views.material.innerHTML.includes(escapeHTML(label)), id + '/' + condition + ': actual training field label is visible');
          assert(root.views.material.innerHTML.includes(escapeHTML(value)), id + '/' + condition + ': actual training field value is visible');
        }
      }

      walk(root.views.chart, (el) => assert(!Object.values(el.attrs).some((s) => /NaN|undefined|Infinity/.test(s)), id + '/' + condition + ': invalid SVG'));
      assert.equal(root.views.summary.attrs['data-decision'], expected.decision);
      assert(root.views.metrics.innerHTML.includes('1%'), 'result displays the unified significance level');
      const visible = [root.views.summary.innerHTML, root.views.metrics.innerHTML, root.views['panel-caption'].textContent];
      walk(root.views.chart, (el) => visible.push(el.textContent));
      assert(!visible.join(' ').includes('原实验'), 'old experiment threshold must not appear');
      for (const name of ['source', 'result-details', 'threshold-note']) assert(!root.views[name] || root.views[name].hidden, name + ' must stay hidden after every selection');
      if (id === 'token_statistics') {
        assert(root.views['panel-caption'].textContent.includes('99%'), 'replay caption uses 99% confidence at alpha=1%');
        assert(root.views.chart.attrs['aria-label'].includes('99%'), 'replay accessible chart label uses 99% confidence');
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
        assert(!root.views.material.innerHTML.includes('实际训练文本（trap'), 'clean control must not imply injection');
        if (expected.material_examples?.length) {
          assert(root.views.material.innerHTML.includes('负对照训练文本'), 'negative control shows actual unwatermarked training text');
        } else assert(root.views.material.innerHTML.includes('预先生成的 trap（未注入）'));
      }
    }
  }
  assert.equal(count, 15); assert.equal(seeds, 38);
  chooseMethod(root, 'version_pair'); chooseCondition(root, 'weak');
  root.views.next.click();
  const before = [root.views['sample-number'].textContent, root.views.summary.innerHTML];
  root.hidden = true; root.hidden = false;
  assert.deepEqual([root.views['sample-number'].textContent, root.views.summary.innerHTML], before);
  assert.deepEqual(calls, ['api/replay']);
  for (const [p, decision] of [[.01835, 'clean'], [.01, 'clean'], [.00999, 'watermarked']]) {
    const changed = structuredClone(source);
    const c = changed.methods.canary_memory.conditions.strong;
    c.p = p; c.alpha = .05; c.decision = decision === 'clean' ? 'watermarked' : 'clean';
    changed.meta.alpha = .05;
    const altered = (await mount(changed)).root;
    assert.equal(altered.views.summary.attrs['data-decision'], decision, 'fixed 1% decision overrides stale report fields at p=' + p);
    assert(altered.views.metrics.innerHTML.includes('1%'));
  }
  const archivedMaterial = structuredClone(source);
  archivedMaterial.methods.token_statistics.conditions.strong.material_examples = [
    { id: 'archived-training-1', fields: [['原始观测文本', '同一条真实观测记录'], ['实际训练文本', '同一条真实观测记录中的已嵌入水印文本']] },
  ];
  const materialReplay = (await mount(archivedMaterial)).root;
  chooseMethod(materialReplay, 'token_statistics');
  assert(materialReplay.views.material.innerHTML.includes('同一条真实观测记录中的已嵌入水印文本'), 'archived training material is displayed as the watermarked data example');
  const fallbackData = structuredClone(source);
  delete fallbackData.methods.canary_memory;
  const fallback = (await mount(fallbackData)).root;
  assert.equal(fallback.dataset.loadState, 'ready');
  assert.equal(methodButtons(fallback).find((button) => button.attrs['aria-pressed'] === 'true').dataset.method, 'version_pair');
  assert(fallback.views.chart.children.length > 0, 'valid fallback replay also starts populated');
  const failed = (await mount(source, 503)).root;
  assert.equal(failed.dataset.loadState, 'error');
  assert(failed.views.summary.textContent.includes('没有可回放'));
  console.log(JSON.stringify({ status: 'passed', methods: 5, conditions: count, seed_rows: seeds,
    initial_state: 'canary_memory/strong selected; actual material, chart and statistics visible',
    svg: 'all 15 valid; cumulative band independently checked at 99%',
    decisions: 'fixed 1%, including boundary and stale-data cases', hidden_toggle: 'state preserved', network: 'one read-only replay request', error_state: 'passed' }));
}
module.exports = { mount, chooseMethod, chooseCondition, installPickerDOM };
if (require.main === module) testPreset().catch((error) => { console.error(error); process.exitCode = 1; });
