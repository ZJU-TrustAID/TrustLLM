/* Replay and real inference keep separate, persistent panel trees. */
'use strict';
(() => {
  let current = 'replay', locked = false, updateStarted = false, replayAvailable = true;
  // Replay keeps its initial size; live mode fits the viewport from first display.
  const initialChatHeight={replay:474};
  const bottomGap=14;
  const layoutTop={};
  const initialLayout={replay:true};
  let pendingFrame=null;
  let lastViewport=[window.innerWidth,window.innerHeight];
  function syncConversationSize() {
    const shell=document.querySelector('.guard-shell');
    const form=document.querySelector('#'+current+'-workbench .guard-form');
    if(current==='live'){
      if(!form?.getClientRects().length)return;
      const side=form.querySelector('.guard-side-panel');
      const chat=form.querySelector('.guard-chat-panel');
      const singleColumn=getComputedStyle(form).gridTemplateColumns.split(' ').length<2;
      if(singleColumn){side.style.minHeight='';chat.style.minHeight='';return;}
      // Hallucination sizes the right-hand controls, letting CSS Grid stretch
      // the chat to the resulting row. Guard has one combined controls card.
      const top=form.getBoundingClientRect().top+window.scrollY;
      const available=window.innerHeight-top-bottomGap;
      side.style.minHeight=Math.max(48,Math.round(available))+'px';
      // Static output audit has two inputs; keep both usable in short windows.
      const composer=chat.querySelector('.guard-composer');
      const title=chat.querySelector('.guard-panel-title');
      const error=chat.querySelector('.error:not([hidden])');
      const minimum=(composer?.getBoundingClientRect().height||0)
        +(title?.getBoundingClientRect().height||0)+(error?.getBoundingClientRect().height||0)+150;
      chat.style.minHeight=Math.ceil(minimum)+'px';
      return;
    }
    let height=initialChatHeight[current];
    if(form?.getClientRects().length && window.innerWidth>1080 && !initialLayout[current]){
      const chat=form.querySelector('.guard-chat-panel');
      const composer=chat.querySelector('.guard-composer');
      const title=chat.querySelector('.guard-panel-title');
      const error=chat.querySelector('.error:not([hidden])');
      // Keep the composer usable in short windows; chat history scrolls independently.
      const minimum=Math.ceil((composer?.getBoundingClientRect().height||0)
        +(title?.getBoundingClientRect().height||0)+(error?.getBoundingClientRect().height||0)+110);
      const top=layoutTop[current]??(layoutTop[current]=form.getBoundingClientRect().top+window.scrollY);
      height=Math.max(minimum,Math.round(window.innerHeight-top-bottomGap));
    }
    shell.style.setProperty('--guard-chat-height',height+'px');
  }
  function scheduleSize(){
    if(pendingFrame!==null)return;
    pendingFrame=requestAnimationFrame(()=>{pendingFrame=null;syncConversationSize();});
  }
  const observer=window.ResizeObserver?new ResizeObserver(scheduleSize):null;
  function observeLayout(){
    document.querySelectorAll('.guard-composer, #env-card, #live-workbench .guard-side-panel').forEach(node=>observer?.observe(node));
    scheduleSize();
  }
  window.addEventListener('resize',()=>{
    const width=window.innerWidth,height=window.innerHeight;
    if(!width||!height)return;
    const firstVisible=!lastViewport[0]||!lastViewport[1];
    const unchanged=width===lastViewport[0]&&height===lastViewport[1];
    lastViewport=[width,height];
    // Hub hides inactive chapter frames: showing the same viewport is not a resize.
    if(!firstVisible&&!unchanged){initialLayout.replay=false;delete layoutTop.replay;}
    scheduleSize();
  });
  document.addEventListener('toggle',event=>{
    if(!event.target.closest?.('.guard-side-panel'))return;
    if(current==='replay')initialLayout.replay=false;
    scheduleSize();
  },true);
  document.addEventListener('click',event=>{
    if(current!=='live'||!event.target.closest?.('#env-card .ec-head'))return;
    // Use the current environment height on both expand and collapse.
    scheduleSize();
  });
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
    syncConversationSize();observeLayout();
    window.dispatchEvent(new CustomEvent('guardrail:mode', {detail:{mode:next}}));
  }
  document.querySelectorAll('[data-run-mode]').forEach(button => button.addEventListener('click',()=>select(button.dataset.runMode)));
  select('replay');
  window.addEventListener('load',observeLayout);
  document.fonts.ready.then(scheduleSize);
  window.GuardrailContent.then(content => {
    observeLayout();
    replayAvailable = !!content.presets;
    const button = document.querySelector('[data-run-mode="replay"]');
    button.disabled = !replayAvailable;
    if (!replayAvailable) {
      button.title = t("ui.no.replay.is.available.in.this.language.use.the.live.model");
      select('live');
    }
  });
})();
