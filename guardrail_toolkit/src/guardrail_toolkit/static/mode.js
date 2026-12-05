/* Replay and real inference keep separate, persistent panel trees. */
'use strict';
(() => {
  let current = 'replay', locked = false, updateStarted = false, replayAvailable = true;
  // Match the hallucination workbench's initial row sizes (460/410 + 14px).
  const initialChatHeight={replay:474,live:424};
  function syncConversationSize() {
    document.querySelector('.guard-shell').style.setProperty('--guard-chat-height',initialChatHeight[current]+'px');
  }
  window.GuardrailMode = {
    isLive: () => current === 'live',
    setBusy: value => {
      locked = value;
      document.querySelectorAll('[data-run-mode]').forEach(button => button.disabled = value || (button.dataset.runMode === 'replay' && !replayAvailable));
    },
  };
  function select(next) {
    if (locked || !['replay','live'].includes(next) || (next === 'replay' && !replayAvailable)) return;
    current = next;
    if (next === 'live' && !updateStarted) {
      updateStarted = true;
      const script = document.createElement('script');
      script.src = 'static/update.js';
      document.head.append(script);
    }
    document.querySelector('#guide .guard-section-no').textContent = next === 'replay' ? '06' : '07';
    document.getElementById('live-workbench').hidden = next !== 'live';
    document.getElementById('replay-workbench').hidden = next !== 'replay';
    document.querySelectorAll('[data-run-mode]').forEach(button => {
      button.classList.toggle('active', button.dataset.runMode === next);
      button.setAttribute('aria-pressed', String(button.dataset.runMode === next));
    });
    syncConversationSize();
    window.dispatchEvent(new CustomEvent('guardrail:mode', {detail:{mode:next}}));
  }
  document.querySelectorAll('[data-run-mode]').forEach(button => button.addEventListener('click',()=>select(button.dataset.runMode)));
  select('replay');
  window.addEventListener('resize', syncConversationSize);
  document.fonts.ready.then(syncConversationSize);
  window.GuardrailContent.then(content => {
    replayAvailable = !!content.presets;
    const button = document.querySelector('[data-run-mode="replay"]');
    button.disabled = !replayAvailable;
    if (!replayAvailable) {
      button.title = t("ui.no.replay.is.available.in.this.language.use.the.live.model");
      select('live');
    }
  });
})();
