/* Keep both mode panels mounted so switching preserves their state. */
(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  function setMode(mode) {
    byId('preset-app').hidden = mode !== 'demo';
    byId('live-app').hidden = mode !== 'live';
    for (const item of ['demo', 'live']) {
      byId('mode-' + item).classList.toggle('active', item === mode);
      byId('mode-' + item).setAttribute('aria-pressed', String(item === mode));
    }
    document.dispatchEvent(new CustomEvent('datamark-mode-change', { detail: { mode } }));
  }
  byId('mode-demo').addEventListener('click', () => setMode('demo'));
  byId('mode-live').addEventListener('click', () => setMode('live'));
  setMode('demo');
})();
