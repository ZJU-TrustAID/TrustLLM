/* Category-first method selection, shared by replay and live experiments. */
(() => {
  'use strict';
  const { t, methodName } = DM;
  const instances = new WeakMap();
  const categories = [['black-box', '黑盒'], ['gray-box', '灰盒'], ['white-box', '白盒']];
  const aliases = { '白盒': 'white-box', '灰盒': 'gray-box', '黑盒': 'black-box' };
  const accessDefaults = { canary_memory: 'white-box', version_pair: 'white-box', fictitious_knowledge: 'black-box', token_statistics: 'gray-box', trigger_behavior: 'black-box' };
  function make(tag, className, text) {
    const node = document.createElement(tag); node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function render(host, options) {
    if (!host) throw new Error('Method picker requires a host element.');
    const previous = instances.get(host);
    const items = (options.items || []).map(item => ({
      ...item, id: String(item.id), access: aliases[item.access] || item.access || accessDefaults[item.id],
    }));
    const selected = items.find(item => item.id === String(options.selected) && !item.disabled);
    const previousAccess = items.some(item => item.access === previous?.access && !item.disabled) ? previous.access : null;
    const access = selected?.access || previousAccess ||
      categories.find(([id]) => items.some(item => item.access === id && !item.disabled))?.[0] || 'white-box';
    const remembered = { ...previous?.remembered };
    const initial = selected || items.find(item => item.access === access && item.id === remembered[access] && !item.disabled) ||
      items.find(item => item.access === access && !item.disabled);
    const state = { access, selected: initial?.id || null, remembered };
    if (initial) state.remembered[access] = initial.id;
    instances.set(host, state);
    function choose(item) {
      if (!item || item.disabled || item.id === state.selected) return;
      state.access = item.access; state.selected = item.id; state.remembered[item.access] = item.id;
      draw(); options.onChange?.(item.id);
    }
    function draw() {
      host.innerHTML = '';
      const tabs = make('div', 'dm-access-filters');
      tabs.setAttribute('role', 'group'); tabs.setAttribute('aria-label', t('检测访问权限', 'Model access'));
      for (const [id, label] of categories) {
        const candidates = items.filter(item => item.access === id && !item.disabled);
        const tab = make('button', 'dm-access-filter', t(label, id[0].toUpperCase() + id.slice(1)));
        tab.type = 'button'; tab.dataset.access = id; tab.disabled = !candidates.length;
        tab.setAttribute('aria-pressed', String(state.access === id));
        tab.addEventListener('click', () => {
          if (id === state.access || !candidates.length) return;
          choose(candidates.find(item => item.id === state.remembered[id]) || candidates[0]);
        });
        tabs.appendChild(tab);
      }
      host.appendChild(tabs);
      const visible = items.filter(item => item.access === state.access);
      if (options.countHost) {
        options.countHost.textContent = String(items.length);
        options.countHost.title = t('共 ' + items.length + ' 种方法', items.length + ' methods total');
      }
      const list = make('div', 'dm-method-list');
      list.setAttribute('role', 'group'); list.setAttribute('aria-label', options.label || t('水印方法', 'Watermarking methods'));
      for (const item of visible) {
        const button = make('button', 'dm-method-choice', methodName(item.id, item.name));
        button.type = 'button'; button.dataset.method = item.id; button.disabled = Boolean(item.disabled);
        button.setAttribute('aria-pressed', String(item.id === state.selected));
        button.addEventListener('click', () => choose(item));
        list.appendChild(button);
      }
      host.appendChild(list);
    }
    draw();
    return { close() {}, destroy() { instances.delete(host); host.innerHTML = ''; } };
  }
  // Kept temporarily for older callers; method descriptions are not displayed.
  globalThis.DataMarkMethodPicker = { render, getDescription() { return ''; } };
})();
