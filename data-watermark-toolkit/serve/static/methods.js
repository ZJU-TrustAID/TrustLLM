/* Method dropdown shared by live experiments and replay; follows MarkSec. */
(() => {
  'use strict';
  const instances = new WeakMap();
  let active = null, serial = 0;
  const descriptions = {
    canary_memory: '在训练文本中嵌入 trap，比较成员与非成员的似然。',
    version_pair: '比较模型对公开版本和私有版本的偏好。',
    fictitious_knowledge: '注入虚构事实，检验模型是否学到了特定知识。',
    token_statistics: '让训练文本带有密钥相关的 token 偏好，再统计模型输出。',
    trigger_behavior: '加入触发训练样本，检测触发条件下的特定输出。',
  };
  const accessNames = { 'white-box': '白盒', 'gray-box': '灰盒', 'black-box': '黑盒' };
  const getDescription = id => descriptions[id] || '';
  function make(tag, className, text) {
    const node = document.createElement(tag);
    node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function render(host, options) {
    if (!host) throw new Error('Method picker requires a host element.');
    instances.get(host)?.destroy();
    host.innerHTML = '';
    const label = options.label || '水印方法';
    const items = (options.items || []).map(item => ({ ...item, id: String(item.id) }));
    const selected = items.find(item => item.id === String(options.selected));
    const wrapper = make('div', 'dm-method-picker');
    wrapper.appendChild(make('h3', 'dm-method-label', label));
    const trigger = make('button', 'dm-method-trigger');
    trigger.type = 'button';
    trigger.disabled = !items.length;
    trigger.setAttribute('aria-expanded', 'false');
    const menuId = 'dm-method-menu-' + (++serial);
    trigger.setAttribute('aria-controls', menuId);
    const name = make('strong', '', selected?.name || (items.length ? '选择方法' : '暂无可选方法'));
    const title = make('span', 'dm-method-current');
    title.appendChild(name);
    trigger.appendChild(title);
    const chevron = make('span', 'dm-method-chevron', '⌄');
    chevron.setAttribute('aria-hidden', 'true');
    trigger.appendChild(chevron);
    wrapper.appendChild(trigger);
    host.appendChild(wrapper);
    const menu = make('div', 'dm-method-menu');
    menu.id = menuId;
    menu.hidden = true;
    menu.setAttribute('role', 'group');
    menu.setAttribute('aria-label', label);
    document.body.appendChild(menu);
    const state = { trigger, menu, destroyed: false, close, destroy };
    instances.set(host, state);

    function close(focus = false) {
      if (state.destroyed) return;
      menu.hidden = true;
      trigger.setAttribute('aria-expanded', 'false');
      if (active === state) active = null;
      if (focus) trigger.focus();
    }
    function position() {
      if (active !== state || state.destroyed) return;
      const rect = trigger.getBoundingClientRect();
      const width = Math.min(Math.max(rect.width, 300), window.innerWidth - 24);
      const below = window.innerHeight - rect.bottom - 16, above = rect.top - 16;
      const upwards = below < 220 && above > below;
      menu.style.width = Math.max(1, width) + 'px';
      menu.style.left = Math.max(12, Math.min(rect.left, window.innerWidth - width - 12)) + 'px';
      menu.style.maxHeight = Math.max(48, Math.min(320, upwards ? above : below, window.innerHeight - 24)) + 'px';
      const top = upwards ? rect.top - menu.offsetHeight - 6 : rect.bottom + 6;
      menu.style.top = Math.max(12, Math.min(top, window.innerHeight - menu.offsetHeight - 12)) + 'px';
    }
    function open() {
      if (state.destroyed || trigger.disabled) return;
      if (active && active !== state) active.close();
      active = state;
      menu.hidden = false;
      trigger.setAttribute('aria-expanded', 'true');
      position();
    }
    function choices() { return [...menu.querySelectorAll('button:not(:disabled)')]; }
    for (const item of items) {
      const choice = make('button', 'dm-method-choice');
      choice.type = 'button';
      choice.dataset.method = item.id;
      choice.disabled = Boolean(item.disabled);
      choice.setAttribute('aria-pressed', String(item.id === selected?.id));
      choice.appendChild(make('strong', '', item.name));
      const description = item.description || getDescription(item.id);
      if (description) choice.appendChild(make('small', '', description));
      if (item.access) choice.appendChild(make('em', '', accessNames[item.access] || item.access));
      choice.addEventListener('click', () => {
        if (choice.disabled) return;
        name.textContent = item.name;
        for (const row of menu.querySelectorAll('button'))
          row.setAttribute('aria-pressed', String(row === choice));
        close();
        options.onChange?.(item.id);
        const current = instances.get(host);
        if (current && !current.destroyed) current.trigger.focus();
      });
      menu.appendChild(choice);
    }
    function toggle() { if (active === state) close(); else open(); }
    function triggerKey(event) {
      if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
      event.preventDefault();
      open();
      const buttons = choices();
      (event.key === 'ArrowUp' ? buttons.at(-1) : buttons[0])?.focus();
    }
    function menuKey(event) {
      if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const buttons = choices();
      if (!buttons.length) return;
      const current = buttons.indexOf(document.activeElement);
      const index = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1 :
        (current + (event.key === 'ArrowDown' ? 1 : -1) + buttons.length) % buttons.length;
      buttons[index]?.focus();
    }
    function outside(event) {
      if (active === state && !trigger.contains(event.target) && !menu.contains(event.target)) close();
    }
    function escape(event) {
      if (active === state && event.key === 'Escape') { event.preventDefault(); close(true); }
    }
    function modeChange() { close(); }
    function destroy() {
      if (state.destroyed) return;
      close();
      state.destroyed = true;
      trigger.removeEventListener('click', toggle);
      trigger.removeEventListener('keydown', triggerKey);
      menu.removeEventListener('keydown', menuKey);
      document.removeEventListener('pointerdown', outside);
      document.removeEventListener('keydown', escape);
      document.removeEventListener('datamark-mode-change', modeChange);
      window.removeEventListener('resize', position);
      window.removeEventListener('scroll', position, true);
      menu.remove();
      if (instances.get(host) === state) { instances.delete(host); host.innerHTML = ''; }
    }
    trigger.addEventListener('click', toggle);
    trigger.addEventListener('keydown', triggerKey);
    menu.addEventListener('keydown', menuKey);
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', escape);
    document.addEventListener('datamark-mode-change', modeChange);
    window.addEventListener('resize', position);
    window.addEventListener('scroll', position, true);
    return { close, destroy };
  }
  globalThis.DataMarkMethodPicker = { render, getDescription };
})();
