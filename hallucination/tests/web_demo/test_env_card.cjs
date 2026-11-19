/* env-card.js 组件 smoke 测试：最小 DOM/localStorage/fetch shim，无浏览器、无模型。
 * 覆盖 ENV_CARD.md 的复制继承（嵌入态）、回传（store + postMessage）、
 * standalone 持久化与变更同步。Run: node tests/web_demo/test_env_card.cjs
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const flush = () => new Promise(resolve => setImmediate(resolve));

const COMPONENT = path.join(__dirname, '../../web_demo/static/env-card.js');

/* ---- 最小 DOM shim（只实现 env-card.js 用到的子集） ---- */
class Element {
  constructor(tag, attrs = {}) {
    this.tag = tag;
    this.children = [];
    this.parentNode = null;
    this.events = {};
    this.attrs = { ...attrs };
    this.style = {};
    this.dataset = {};
    this.className = attrs.class || '';
    this.id = attrs.id || '';
    this.value = attrs.value ?? '';
    this.type = attrs.type ?? '';
    this.placeholder = attrs.placeholder ?? '';
    this.disabled = !!attrs.disabled;
    this.hidden = !!attrs.hidden;
    this.checked = !!attrs.checked;
    this._text = attrs.text ?? '';
    this._html = '';
    if (attrs.list) this.attrs.list = attrs.list;
    this.classList = {
      add: () => {}, remove: () => {}, toggle: () => {},
    };
  }
  get selectedIndex() {
    return this.children.findIndex(child => child.value === this.value);
  }
  get textContent() { return this._text; }
  set textContent(value) { this._text = String(value); this.children = []; }
  set innerHTML(value) { this.children = []; this._html = String(value); }
  get innerHTML() { return this._html; }
  appendChild(child) {
    child.parentNode = this;
    this.children.push(child);
    if (child.id) registry.set(child.id, child);
    if (child.children) child.children.forEach(registerDeep);
    return child;
  }
  setAttribute(name, value) { this.attrs[name] = value; }
  getAttribute(name) { return this.attrs[name]; }
  addEventListener(type, handler) { (this.events[type] ||= []).push(handler); }
  dispatch(type, event = {}) {
    event.target = event.target || this;
    (this.events[type] || []).forEach(handler => handler(event));
  }
  remove() {
    if (!this.parentNode) return;
    const index = this.parentNode.children.indexOf(this);
    if (index >= 0) this.parentNode.children.splice(index, 1);
    if (this.id) registry.delete(this.id);
  }
}
const registry = new Map();
function registerDeep(node) {
  if (node.id) registry.set(node.id, node);
  (node.children || []).forEach(registerDeep);
}

function createHarness({ parentIsSelf }) {
  const store = new Map();
  const posted = [];
  const parentWindow = parentIsSelf ? null : { postMessage: (message) => posted.push(message) };
  const head = new Element('head');
  const documentShim = {
    head,
    documentElement: new Element('html'),
    createElement: (tag) => new Element(tag),
    createTextNode: (text) => ({ textContent: String(text) }),
    getElementById: (id) => registry.get(id) || null,
  };
  const fetchCalls = [];
  const fetchShim = (url, options) => {
    fetchCalls.push({ url, options });
    const payloads = harness.fetchPayloads;
    const payload = payloads[url];
    return Promise.resolve({
      ok: payload !== undefined,
      json: () => Promise.resolve(payload === undefined ? {} : payload),
    });
  };
  const harness = {
    fetchPayloads: {},
    fetchCalls,
    posted,
    store,
    window: parentIsSelf ? null : parentWindow, // 见下方 global 装配
  };
  const windowShim = { postMessage: () => {} };
  if (parentIsSelf) windowShim.parent = windowShim;
  else windowShim.parent = parentWindow;
  harness.windowShim = windowShim;

  const sandbox = {
    window: windowShim,
    document: documentShim,
    localStorage: {
      getItem: (key) => (store.has(key) ? store.get(key) : null),
      setItem: (key, value) => store.set(key, String(value)),
    },
    fetch: fetchShim,
    setTimeout: (handler) => { handler(); return 0; },
    Promise, Object, Array, String, Number, Boolean, Math, JSON, Date, Error, RegExp,
    parseInt, parseFloat, isNaN,
  };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(COMPONENT, 'utf8'), sandbox, { filename: 'env-card.js' });
  harness.EnvCard = sandbox.window.EnvCard;
  return harness;
}

const ROLES = {
  toolkit: 'hallucination',
  roles: [
    { role: 'default', title: '主模型', accepts: ['local_path', 'hf'], required: true,
      default: { source: 'hf', repo: 'Qwen/Qwen2.5-1.5B-Instruct' } },
    { role: 'nli', title: '辅助 · NLI', accepts: ['local_path', 'hf'], required: false,
      default: { source: 'hf', repo: 'MoritzLaurer/mDeBERTa-v3-base-mnli-xnli' } },
  ],
};

/* ---- 场景 A：嵌入态——复制 hub 公共参数 + 回传 ---- */
async function testEmbeddedCopiesHubAndReportsBack(extraInit = {}) {
  const harness = createHarness({ parentIsSelf: false });
  harness.store.set('hub.common.v1', JSON.stringify({
    model: { source: 'local_path', path: '/data3/models/Qwen2.5-7B-Instruct' },
    device: 'cuda:1', dtype: 'bfloat16', seed: 7,
  }));
  harness.fetchPayloads['api/env-card'] = ROLES;
  harness.fetchPayloads['api/models/local'] = [{ name: 'Qwen2.5-7B-Instruct', path: '/data3/models/Qwen2.5-7B-Instruct' }];
  harness.fetchPayloads['../../api/devices'] = { gpus: [{ index: 1, name: 'L40', memory_free_mb: 40000, memory_total_mb: 48000 }] };

  const mount = new Element('div', { id: 'env-card' });
  registry.set('env-card', mount);
  await harness.EnvCard.init(Object.assign({ toolkit: 'hallucination', mount, rolesUrl: 'api/env-card', validateUrl: '' }, extraInit));

  const state = harness.EnvCard.state();
  const json = (value) => JSON.stringify(value); // vm 跨 realm 对象，用 JSON 对比
  // 复制语义：default 角色 = hub 公共模型；设备/精度/seed = hub 公共参数
  assert.equal(json(state.models.default), json({ source: 'local_path', path: '/data3/models/Qwen2.5-7B-Instruct' }));
  assert.equal(state.env.device, 'cuda:1');
  assert.equal(state.env.dtype, 'bfloat16');
  assert.equal(state.env.seed, 7);
  // 非 default 角色用清单默认（hub 无对应公共值）
  assert.equal(json(state.models.nli), json({ source: 'hf', repo: 'MoritzLaurer/mDeBERTa-v3-base-mnli-xnli' }));
  // 初始化即回传：hub.env 键 + postMessage
  const hubEnv = JSON.parse(harness.store.get('hub.env.hallucination.v1'));
  assert.equal(hubEnv.env.device, 'cuda:1');
  assert.equal(hubEnv.roles.default.entry.path, '/data3/models/Qwen2.5-7B-Instruct');
  assert.equal(harness.posted.length, 1);
  assert.equal(harness.posted[0].type, 'trustllm-hub-env');
  assert.equal(json(harness.posted[0].common), json(state.env));
  assert.equal(harness.posted[0].models.default.path, '/data3/models/Qwen2.5-7B-Instruct');
  return harness;
}

/* ---- 场景 B：嵌入态修改设备 → store/postMessage 跟随 + onChange 自动同步 ---- */
async function testEmbeddedChangePropagates() {
  const synced = [];
  const harness = await testEmbeddedCopiesHubAndReportsBack({
    onChange: (state) => { synced.push(state); return Promise.resolve(); },
  });
  harness.posted.length = 0;
  synced.length = 0; // init 时的首次自动同步不计入本场景断言
  // 找到设备 select（envRow 第一个 select），改为 cuda:3 并触发 change
  const selects = [];
  (function walk(node) {
    (node.children || []).forEach(child => { if (child.tag === 'select') selects.push(child); walk(child); });
  })(findMount());
  assert.ok(selects.length >= 2, '应有设备与 dtype 两个下拉');
  selects[0].value = 'cuda:3';
  selects[0].dispatch('change', { target: { value: 'cuda:3' } });
  const hubEnv = JSON.parse(harness.store.get('hub.env.hallucination.v1'));
  assert.equal(hubEnv.env.device, 'cuda:3');
  assert.equal(harness.posted[0].common.device, 'cuda:3');
  // 无应用按钮：变更防抖后经 onChange 自动同步本章后端
  await flush(); // onChange 经 setTimeout + Promise 微任务异步执行
  assert.equal(synced.length, 1);
  assert.equal(synced[0].env.device, 'cuda:3');
  assert.equal(synced[0].models.default.path, '/data3/models/Qwen2.5-7B-Instruct');
}

/* ---- 场景 C：standalone——上次使用值持久化，不写 hub 键、不 postMessage ---- */
async function testStandalonePersistence() {
  const harness = createHarness({ parentIsSelf: true });
  harness.store.set('envcard.hallucination.v1', JSON.stringify({
    env: { device: 'cuda:2', dtype: 'float16', seed: 3 },
    roles: { default: { entry: { source: 'local_path', path: '/data3/models/Last-Used' } } },
    collapsed: true,
  }));
  harness.fetchPayloads['api/env-card'] = ROLES;
  const mount = new Element('div', { id: 'env-card' });
  registry.set('env-card', mount);
  await harness.EnvCard.init({ toolkit: 'hallucination', mount, rolesUrl: 'api/env-card', validateUrl: '' });

  const state = harness.EnvCard.state();
  assert.equal(JSON.stringify(state.models.default), JSON.stringify({ source: 'local_path', path: '/data3/models/Last-Used' }));
  assert.equal(state.env.device, 'cuda:2');
  assert.equal(state.env.dtype, 'float16');
  assert.equal(state.env.seed, 3);
  assert.equal(harness.store.get('hub.env.hallucination.v1'), undefined, 'standalone 不得写 hub.env 键');
}

function findMount(harness) {
  return registry.get('env-card');
}

(async () => {
  await testEmbeddedCopiesHubAndReportsBack();
  console.log('✓ 嵌入态：复制 hub 公共参数 + store/postMessage 回传');
  await testEmbeddedChangePropagates();
  console.log('✓ 嵌入态：卡片变更实时回传');
  await testStandalonePersistence();
  console.log('✓ standalone：上次使用值持久化，不写 hub 键');
  console.log('env-card 组件测试全部通过');
})().catch((err) => { console.error(err); process.exit(1); });
