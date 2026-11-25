/* Inline, access-filtered method choices shared by replay and live experiments. */
(() => {
  'use strict';
  const instances = new WeakMap();
  const descriptions = {
    canary_memory: '在训练文本中嵌入 trap，比较成员与非成员的似然。',
    version_pair: '比较模型对公开版本和私有版本的偏好。',
    fictitious_knowledge: '注入虚构事实，检验模型是否学到了特定知识。',
    token_statistics: '让训练文本带有密钥相关的 token 偏好，再统计模型输出。',
    trigger_behavior: '加入触发训练样本，检测触发条件下的特定输出。',
  };
  const accessNames = { 'white-box': '白盒', 'gray-box': '灰盒', 'black-box': '黑盒' };
  const accessDefaults = { canary_memory: 'white-box', version_pair: 'white-box', fictitious_knowledge: 'black-box', token_statistics: 'gray-box', trigger_behavior: 'black-box' };
  const getDescription = id => descriptions[id] || '';
  function make(tag, className, text) {
    const node = document.createElement(tag); node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function render(host, options) {
    if (!host) throw new Error('Method picker requires a host element.');
    const previous = instances.get(host);
    const aliases = { '白盒': 'white-box', '灰盒': 'gray-box', '黑盒': 'black-box' };
    const items = (options.items || []).map(item => ({ ...item, id: String(item.id), access: aliases[item.access] || item.access || accessDefaults[item.id] }));
    const state = { filter: previous?.filter || 'all' };
    instances.set(host, state);
    function draw() {
      host.innerHTML = '';
      const filters = make('div', 'dm-access-filters');
      filters.setAttribute('role', 'group'); filters.setAttribute('aria-label', '按检测访问权限筛选方法');
      for (const [access, label] of [['all', '全部'], ['black-box', '黑盒'], ['gray-box', '灰盒'], ['white-box', '白盒']]) {
        const count = access === 'all' ? items.length : items.filter(item => item.access === access).length;
        const button = make('button', 'dm-access-filter', label + ' ' + count);
        button.type = 'button'; button.dataset.access = access;
        button.setAttribute('aria-pressed', String(state.filter === access));
        button.addEventListener('click', () => { state.filter = access; draw(); });
        filters.appendChild(button);
      }
      host.appendChild(filters);
      const visible = items.filter(item => state.filter === 'all' || item.access === state.filter);
      if (options.countHost) options.countHost.textContent = (state.filter === 'all' ? items.length : visible.length + ' / ' + items.length) + ' 种方法';
      const list = make('div', 'dm-method-list');
      list.setAttribute('role', 'group'); list.setAttribute('aria-label', options.label || '水印方法');
      for (const item of visible) {
        const choice = make('button', 'dm-method-choice'); choice.type = 'button';
        choice.dataset.method = item.id; choice.disabled = Boolean(item.disabled);
        choice.setAttribute('aria-pressed', String(item.id === String(options.selected)));
        const top = make('span', 'dm-method-choice-title');
        top.appendChild(make('strong', '', item.name));
        if (item.access) top.appendChild(make('em', '', accessNames[item.access] || item.access));
        choice.appendChild(top);
        const description = item.description || getDescription(item.id);
        if (description) choice.appendChild(make('small', '', description));
        choice.addEventListener('click', () => { if (!choice.disabled) options.onChange?.(item.id); });
        list.appendChild(choice);
      }
      if (!visible.length) list.appendChild(make('p', 'section-note', '此分类暂无可用方法。'));
      host.appendChild(list);
    }
    draw();
    return { close() {}, destroy() { instances.delete(host); host.innerHTML = ''; } };
  }
  globalThis.DataMarkMethodPicker = { render, getDescription };
})();
