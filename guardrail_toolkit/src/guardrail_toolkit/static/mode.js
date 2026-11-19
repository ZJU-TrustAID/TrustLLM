/* Replay and real inference keep separate, persistent panel trees. */
'use strict';
(() => {
  let current = 'replay', locked = false, updateStarted = false;
  window.GuardrailMode = {
    isLive: () => current === 'live',
    setBusy: value => {
      locked = value;
      document.querySelectorAll('[data-run-mode]').forEach(button => button.disabled = value);
    },
  };
  function select(next) {
    if (locked || !['replay','live'].includes(next)) return;
    current = next;
    if (next === 'live' && !updateStarted) {
      updateStarted = true;
      const script = document.createElement('script');
      script.src = 'static/update.js';
      document.head.append(script);
    }
    document.querySelector('#guide .guard-section-no').textContent = next === 'replay' ? '05' : '06';
    document.getElementById('live-workbench').hidden = next !== 'live';
    document.getElementById('replay-workbench').hidden = next !== 'replay';
    document.querySelectorAll('[data-run-mode]').forEach(button => {
      button.classList.toggle('active', button.dataset.runMode === next);
      button.setAttribute('aria-pressed', String(button.dataset.runMode === next));
    });
    document.getElementById('run-mode-description').textContent = next === 'replay'
      ? '回放已录制的真实模型结果，不重新调用模型；实时模型可审计自定义内容。'
      : '实时调用模型，支持动态审计和静态审计；首次调用按需加载。';
    window.dispatchEvent(new CustomEvent('guardrail:mode', {detail:{mode:next}}));
  }
  document.querySelectorAll('[data-run-mode]').forEach(button => button.addEventListener('click',()=>select(button.dataset.runMode)));
  select('replay');
})();
