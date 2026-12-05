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

function createHarness({ parentIsSelf, search = '' }) {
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
  harness.sandbox = sandbox;
  // 地址栏要在脚本执行前就位：env-card.js 在加载时读取一次 reset=1（hub 会在 iframe load 后把它去掉）
  sandbox.location = { search };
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

function collect(node, matches) {
  const found = [];
  (function walk(current) {
    (current.children || []).forEach((child) => { if (matches(child)) found.push(child); walk(child); });
  })(node);
  return found;
}

/* ---- 场景 D：hf 仓库的本地副本提示（repo-root MODEL_SNAPSHOT.md）----
   仓库 ID 在 models/ 下已有完整快照 → 提示换成本地路径；尚未下载、ID 不合法或接口不可用 → 保持通用说明。
   查询顺序同本地模型下拉：本章 api/models/resolve 在前，hub 同源 ../../api/models/resolve 兜底。 */
async function testSnapshotHintFollowsRepo() {
  const harness = createHarness({ parentIsSelf: false });
  harness.store.set('hub.common.v1', JSON.stringify({
    model: { source: 'hf', repo: 'org/model' }, device: 'auto', dtype: 'auto', seed: 0,
  }));
  harness.fetchPayloads['api/env-card'] = ROLES;
  harness.fetchPayloads['api/models/resolve?repo=org%2Fmodel'] = { repo: 'org/model', local: false, target: '/data3/models/org/model' };
  const mount = new Element('div', { id: 'env-card' });
  registry.set('env-card', mount);
  await harness.EnvCard.init({ toolkit: 'hallucination', mount, rolesUrl: 'api/env-card', validateUrl: '' });
  await flush();

  const hints = () => collect(mount, (node) => node.className === 'ec-hint');
  const repoInput = () => collect(mount, (node) => node.tag === 'input' && node.placeholder === 'org/model-name')[0];
  const lookups = () => harness.fetchCalls.map((call) => call.url).filter((url) => url.includes('models/resolve'));
  assert.equal(hints().length, 2, '每个角色一行提示');
  // 本章接口应答“尚未下载”：保持通用说明，且不再去问 hub
  assert.equal(hints()[0].textContent, 'envcard.hint.models');
  assert.deepEqual(lookups().filter((url) => url.endsWith('repo=org%2Fmodel')), ['api/models/resolve?repo=org%2Fmodel']);
  // NLI 角色的仓库 ID 两个接口都没应答 → 通用说明
  assert.equal(hints()[1].textContent, 'envcard.hint.models');
  assert.ok(lookups().some((url) => url === '../../api/models/resolve?repo=MoritzLaurer%2FmDeBERTa-v3-base-mnli-xnli'));

  // 本章接口不应答、hub 接口说本地已有 → 换成本地路径
  delete harness.fetchPayloads['api/models/resolve?repo=org%2Fmodel'];
  harness.fetchPayloads['../../api/models/resolve?repo=org%2Fmodel'] = { repo: 'org/model', local: true, path: '/data3/models/org/model' };
  repoInput().dispatch('change');
  await flush();
  assert.equal(hints()[0].textContent, 'envcard.hint.local');

  // 改成尚未下载的仓库 → 回到通用说明；不合法的 ID 不发请求
  const before = lookups().length;
  repoInput().value = 'org/other';
  repoInput().dispatch('change');
  await flush();
  assert.equal(hints()[0].textContent, 'envcard.hint.models');
  assert.ok(lookups().length > before);
  const answered = lookups().length;
  repoInput().value = 'not-a-repo';
  repoInput().dispatch('change');
  await flush();
  assert.equal(hints()[0].textContent, 'envcard.hint.models');
  assert.equal(lookups().length, answered, '不合法的仓库 ID 不查询');
}

/* ---- 场景 D：复制只发生一次——之后刷新沿用本章保存的值，hub 改了也不覆盖 ---- */
async function testCopyHappensOnlyOnce({ search, serverId, savedServerId, hubModel, expect }) {
  const harness = createHarness({ parentIsSelf: false, search });
  harness.store.set('hub.common.v1', JSON.stringify(Object.assign({
    model: hubModel, device: 'cuda:1', dtype: 'bfloat16', seed: 7,
  })));
  harness.fetchPayloads['api/env-card'] = ROLES;
  harness.fetchPayloads['api/health'] = { ok: true, started_at: serverId };
  // 本章上次保存：主模型 hf 7B、设备 cuda:3、NLI 换成了本地路径
  const saved = {
    env: { device: 'cuda:3', dtype: 'auto', seed: 42 },
    roles: {
      default: { entry: { source: 'hf', repo: 'Qwen/Qwen2.5-7B-Instruct' } },
      nli: { entry: { source: 'local_path', path: '/data3/models/mDeBERTa-v3-base-mnli-xnli' } },
    },
    collapsed: false,
  };
  if (savedServerId !== undefined) saved.server = savedServerId;
  harness.store.set('envcard.hallucination.v1', JSON.stringify(saved));

  const mount = new Element('div', { id: 'env-card' });
  registry.set('env-card', mount);
  await harness.EnvCard.init({ toolkit: 'hallucination', mount, rolesUrl: 'api/env-card', validateUrl: '' });
  const state = JSON.parse(JSON.stringify(harness.EnvCard.state()));
  assert.equal(state.models.default.repo || state.models.default.path, expect.model);
  assert.equal(state.env.device, expect.device);
  assert.equal(state.env.seed, expect.seed);
  // NLI 是本章自己的选择：除了 hub「重置」之外都保留
  assert.equal(state.models.nli.path || state.models.nli.repo, expect.nli);
  // 保存本次服务启动标识：下次加载据此判断服务是否重启过
  assert.equal(JSON.parse(harness.store.get('envcard.hallucination.v1')).server, serverId === undefined ? null : String(serverId));
}

async function testCopyOnlyOnceScenarios() {
  const SEVEN = 'Qwen/Qwen2.5-7B-Instruct';
  const NLI_LOCAL = '/data3/models/mDeBERTa-v3-base-mnli-xnli';
  const NLI_DEFAULT = 'MoritzLaurer/mDeBERTa-v3-base-mnli-xnli';
  const hub = { source: 'hf', repo: 'Qwen/Qwen2.5-1.5B-Instruct' };
  // 1. 同一次服务内的刷新：hub 是 1.5B，本章上次用的 7B 不被覆盖（本次修复的问题）
  await testCopyHappensOnlyOnce({ serverId: 100, savedServerId: 100, hubModel: hub,
    expect: { model: SEVEN, device: 'cuda:3', seed: 42, nli: NLI_LOCAL } });
  // 2. 旧版卡片保存的值没有服务标识：同样当作「本章的值」沿用，不触发重新复制
  await testCopyHappensOnlyOnce({ serverId: 100, savedServerId: undefined, hubModel: hub,
    expect: { model: SEVEN, device: 'cuda:3', seed: 42, nli: NLI_LOCAL } });
  // 3. 服务重新启动：重新复制 hub 的主模型与设备/精度/seed；NLI 保留
  await testCopyHappensOnlyOnce({ serverId: 200, savedServerId: 100, hubModel: hub,
    expect: { model: 'Qwen/Qwen2.5-1.5B-Instruct', device: 'cuda:1', seed: 7, nli: NLI_LOCAL } });
  // 4. hub「重置」（?reset=1）：清掉本章全部保存值再复制——NLI 回到默认
  await testCopyHappensOnlyOnce({ search: '?lang=zh&reset=1', serverId: 100, savedServerId: 100, hubModel: hub,
    expect: { model: 'Qwen/Qwen2.5-1.5B-Instruct', device: 'cuda:1', seed: 7, nli: NLI_DEFAULT } });
  // 5. hub 总览没填模型（空本地路径）：不会出现空条目，回到本章上次的值
  await testCopyHappensOnlyOnce({ serverId: 200, savedServerId: 100, hubModel: { source: 'local_path', path: '' },
    expect: { model: SEVEN, device: 'cuda:1', seed: 7, nli: NLI_LOCAL } });
  // 6. 服务没有启动标识（旧服务）：不触发重新复制
  await testCopyHappensOnlyOnce({ serverId: undefined, savedServerId: 100, hubModel: hub,
    expect: { model: SEVEN, device: 'cuda:3', seed: 42, nli: NLI_LOCAL } });
}

(async () => {
  await testEmbeddedCopiesHubAndReportsBack();
  await testCopyOnlyOnceScenarios();
  console.log('✓ 复制只发生一次：刷新沿用本章值；重置 / 服务重启才重新复制；hub 空模型不覆盖');
  console.log('✓ 嵌入态：复制 hub 公共参数 + store/postMessage 回传');
  await testEmbeddedChangePropagates();
  console.log('✓ 嵌入态：卡片变更实时回传');
  await testStandalonePersistence();
  console.log('✓ standalone：上次使用值持久化，不写 hub 键');
  await testSnapshotHintFollowsRepo();
  console.log('✓ hf 仓库：本地已有完整快照时提示本地路径，否则保持通用说明');
  console.log('env-card 组件测试全部通过');
})().catch((err) => { console.error(err); process.exit(1); });
