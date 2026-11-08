const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');
const script = fs.readFileSync(path.join(__dirname, '../static/preset.js'), 'utf8');
const source = JSON.parse(fs.readFileSync(path.join(__dirname, '../../demo/llm/webdemo/real_demo.json'), 'utf8'));
class Element {
  constructor(tag = 'div') { this.tag = tag; this.children = []; this.dataset = {}; this.attrs = {}; this.events = {}; this._html = ''; this._text = ''; this.open = false; }
  set innerHTML(value) {
    this._html = value; this.children = [];
    if (this === rootRef) {
      this.views = {};
      for (const match of value.matchAll(/<([a-z]+)[^>]*data-view="([^"]+)"[^>]*>/g)) {
        const el = new Element(match[1]); this.views[match[2]] = el;
      }
    }
  }
  get innerHTML() { return this._html; }
  set textContent(v) { this._text = String(v); this._html = ''; }
  get textContent() { return this._text; }
  appendChild(el) { this.children.push(el); return el; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k]; }
  addEventListener(event, fn) { (this.events[event] ||= []).push(fn); }
  querySelector(selector) { return this.views[selector.match(/data-view="([^"]+)"/)[1]]; }
  querySelectorAll(selector) { return selector === 'details' ? this.children.filter((x) => x.tag === 'details') : []; }
  click() { for (const fn of this.events.click || []) fn({ target: this }); }
}
let rootRef;
async function mount(data = source, status = 200) {
  const root = new Element('main'); rootRef = root; root.dataset.source = 'api/replay';
  const calls = [];
  const context = { document: { getElementById: (id) => id === 'preset-app' ? root : null,
      createElement: (tag) => new Element(tag), createElementNS: (_, tag) => new Element(tag) },
    fetch: async (url) => { calls.push(url); return { ok: status === 200, status, json: async () => structuredClone(data) }; },
    console };
  vm.runInNewContext(script, context, { filename: 'preset.js' });
  await new Promise(setImmediate);
  return { root, calls };
}
function methodButtons(root) { return root.views.methods.children.flatMap((g) => g.children).filter((x) => x.dataset.method); }
function chooseMethod(root, id) { const b = methodButtons(root).find((x) => x.dataset.method === id); assert(b); b.click(); }
function chooseCondition(root, id) { const b = root.views.conditions.children.find((x) => x.dataset.condition === id); assert(b); b.click(); }
function walk(el, fn) { fn(el); el.children.forEach((c) => walk(c, fn)); }
(async () => {
  const { root, calls } = await mount();
  assert.equal(root.dataset.loadState, 'ready');
  assert.equal(methodButtons(root).length, 5);
  let count = 0, seeds = 0;
  for (const [id, method] of Object.entries(source.methods)) {
    chooseMethod(root, id);
    for (const [condition, expected] of Object.entries(method.conditions)) {
      chooseCondition(root, condition); count++; seeds += expected.seeds.length;
      assert(root.views.chart.children.length > 0, id + '/' + condition);
      walk(root.views.chart, (el) => assert(!Object.values(el.attrs).some((s) => /NaN|undefined|Infinity/.test(s)), id + '/' + condition + ': invalid SVG'));
      assert.equal(root.views.summary.attrs['data-decision'], expected.decision);
      assert(root.views['threshold-note'].textContent.includes('α=1%'));
      assert(root.views['threshold-note'].textContent.includes('α=5%'));
      assert.deepEqual(JSON.parse(root.views.raw.textContent).detail, expected.detail);
      for (const seed of expected.seeds) assert(root.views.seeds.innerHTML.includes('<td>' + seed.seed + '</td>'));
    }
  }
  assert.equal(count, 15); assert.equal(seeds, 38);
  chooseMethod(root, 'version_pair'); chooseCondition(root, 'weak');
  root.views.next.click();
  const before = [root.views['sample-number'].textContent, root.views.summary.innerHTML];
  root.hidden = true; root.hidden = false;
  assert.deepEqual([root.views['sample-number'].textContent, root.views.summary.innerHTML], before);
  assert.deepEqual(calls, ['api/replay']);
  const changed = structuredClone(source);
  changed.methods.canary_memory.conditions.strong.p = .000001;
  changed.methods.canary_memory.conditions.strong.decision = 'clean';
  changed.methods.canary_memory.conditions.strong.source_decision = 'watermarked';
  const altered = (await mount(changed)).root;
  assert(altered.views.summary.innerHTML.includes('未检出水印'), 'explicit decision must override p');
  assert(altered.views.metrics.innerHTML.includes('检出'), 'source decision remains separately visible');
  const failed = (await mount(source, 503)).root;
  assert.equal(failed.dataset.loadState, 'error');
  assert(failed.views.summary.textContent.includes('没有可回放'));
  console.log(JSON.stringify({ status: 'passed', methods: 5, conditions: count, seed_rows: seeds,
    svg: 'all 15 rendered without invalid coordinates', source_detail: 'unchanged',
    explicit_decision: 'preserved', hidden_toggle: 'state preserved', network: 'one read-only replay request', error_state: 'passed' }));
})().catch((error) => { console.error(error); process.exitCode = 1; });
