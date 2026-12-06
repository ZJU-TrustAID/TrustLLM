/* Offline teaching replay: never submits text, settings, or model requests. */
'use strict';
(async () => {
  const root = document.getElementById('replay-workbench');
  const data = (await window.GuardrailContent).presets;
  if (!data || data.source !== 'recorded_model_outputs') {
    root.textContent = t("ui.real.audit.recordings.are.being.prepared.refresh.later");
    return;
  }
  const cases = data.cases.filter(record => record.id !== 'static-input').map(record => {
    const result = record.response;
    return {...record, kind:result.stage, prompt:record.request.text,
      answer:result.stage === 'chat' ? result.generation?.response : record.request.response,
      input:result.stage === 'chat' ? result.input_audit : result.stage === 'input' ? result : null,
      output:result.stage === 'chat' ? result.output_audit : result.stage === 'output' ? result : null,
      released:result.release_allowed};
  });
  let selected = null, playing = false;
  const node = (tag, className, text) => {
    const element = document.createElement(tag);
    element.className = className || '';
    if (text !== undefined) element.textContent = text;
    return element;
  };
  root.innerHTML = `
<div class="guard-form">
  <section class="guard-panel guard-chat-panel"><div class="guard-chat-body">
    <div class="guard-panel-title"><div><span class="guard-section-no">03</span><h2>${t("ui.model.conversation")}</h2></div></div>
    <div id="replay-conversation" class="guard-conversation" aria-live="polite"><div class="guard-empty"><p class="guard-welcome">${t("ui.welcome.to.the.safety.guardrail.demo")}</p><p>${t("ui.select.a.preset.case.with.the.button")}</p></div></div>
    <form id="replay-form" class="guard-composer">
      <div class="guard-inputbar replay-inputbar">
        <button id="replay-plus" class="guard-plus" type="button" aria-label="${t("ui.select.a.preset.case")}" aria-expanded="false" aria-controls="replay-popover">+</button>
        <input id="replay-prompt" aria-label="${t("ui.preset.request")}" readonly placeholder="${t("ui.select.a.preset.case.with")}">
        <button id="replay-send" class="guard-submit" type="submit" aria-label="${t("ui.start.replay")}" disabled><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 16V4m0 0-5 5m5-5 5 5" /></svg></button>
        <div id="replay-popover" class="guard-examples-popover" role="region" aria-label="${t("ui.preset.cases")}" hidden><p>${t("ui.select.a.preset.case")}</p><div id="replay-cases"></div></div>
      </div>
    </form>
  </div></section>
  <aside class="guard-panel guard-side-panel">
    <div class="guard-panel-title"><div><span class="guard-section-no">02</span><h2>${t("ui.replay.settings")}</h2></div></div>
    <section class="guard-setting-card replay-selection"><div class="guard-setting-head"><span>${t("ui.current.case")}</span></div><p id="replay-case-title" class="replay-selection-title">${t("ui.select.a.case.with")}</p><div class="replay-selection-status"><span>${t("ui.status")}</span><p id="replay-progress" role="status">${t("ui.waiting.for.selection")}</p></div></section>
    <section class="guard-setting-card"><div class="guard-setting-head"><span>${t("ui.about.these.recordings")}</span></div><p class="guard-help">${t("ui.view.recorded.model.labels.scores.and.explanations.dynamic.cases")}</p></section>
    <section class="guard-side-note guard-resources"><h3>${t("ui.resources")}</h3><a href="#guide"><span>${t("ui.risk.label.catalog")}</span><span>${t("ui.29.categories")}</span></a><a href="${localizedPage('docs')}" target="_blank" rel="noopener"><span>${t("ui.api.documentation")}</span><span>↗</span></a></section>
  </aside>
  <section class="guard-panel guard-result-panel" id="replay-results" aria-live="polite" hidden>
    <div class="guard-panel-title"><div><span class="guard-section-no">04</span><h2>${t("ui.audit.results")}</h2></div></div>
    <div id="replay-result-content"></div>
  </section>
  <section class="guard-panel guard-explanation-panel" id="replay-explanations" hidden>
    <div class="guard-panel-title"><div><span class="guard-section-no">05</span><h2>${t("ui.audit.explanation.panel")}</h2></div></div>
    <div id="replay-explanation-content" aria-live="polite"></div>
  </section>
</div>`;
  const $ = id => document.getElementById(id);
  function close() { $('replay-popover').hidden = true; $('replay-plus').setAttribute('aria-expanded','false'); }
  $('replay-plus').addEventListener('click', () => {
    const open = $('replay-popover').hidden;
    $('replay-popover').hidden = !open; $('replay-plus').setAttribute('aria-expanded',String(open));
    if (open) $('replay-cases').querySelector('button').focus();
  });
  document.addEventListener('click',event=>{if (!$('replay-popover').contains(event.target) && !$('replay-plus').contains(event.target)) close();});
  document.addEventListener('keydown',event=>{if(event.key==='Escape' && !$('replay-popover').hidden){close();$('replay-plus').focus();}});
  for (const item of cases) {
    const button = node('button','',item.title);button.type='button';button.dataset.replayCase=item.id;button.textContent=window.GuardrailStages.scenario(item);
    button.addEventListener('click',()=>{
      selected=item; $('replay-prompt').value=item.prompt; $('replay-case-title').textContent=window.GuardrailStages.scenario(item);
      $('replay-progress').textContent=t("ui.ready.to.replay.select.the.send.arrow");$('replay-send').disabled=false;close();$('replay-send').focus();
    });
    $('replay-cases').append(button);
  }
  function bubble(role,text){
    $('replay-conversation').querySelector('.guard-empty')?.remove();
    const row=node('div','guard-bubble-row '+role), content=node('div','guard-bubble '+role,text);
    row.append(content);$('replay-conversation').append(row);$('replay-conversation').scrollTop=$('replay-conversation').scrollHeight;return content;
  }
  $('replay-form').addEventListener('submit',async event=>{
    event.preventDefault();if(playing||!selected)return;
    const item=selected;playing=true;close();window.GuardrailMode.setBusy(true);
    root.querySelectorAll('button').forEach(b=>{if(!b.classList.contains('guard-stage-pick')&&!b.closest('.audit-switch'))b.disabled=true;});
    try{
      bubble('user',item.prompt);
      const round=window.GuardrailStages.create($('replay-conversation'), selection=>{
        $('replay-results').hidden=!selection;$('replay-explanations').hidden=!selection;
        if(!selection)return;
        window.GuardrailStages.renderDetails(selection,$('replay-result-content'),$('replay-explanation-content'));
      }, {material:item.kind==='output'?{text:item.answer}:null});
      $('replay-progress').textContent=t('ui.replaying.the.preset.workflow');
      await round.playback(item.response);
      $('replay-progress').textContent=t('ui.replay.complete.no.model.calls');
    }finally{playing=false;window.GuardrailMode.setBusy(false);root.querySelectorAll('button').forEach(b=>b.disabled=b.dataset.unavailable==='true');}
  });
  // Offline label catalog; the real backend can refresh these labels in live mode.
  $('taxonomy-list').replaceChildren(...Object.entries(data.labels).map(([key,title])=>{const item=node('div','taxonomy-item');item.append(node('code','',key),node('span','',title));return item;}));
})();
