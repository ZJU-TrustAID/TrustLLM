/* Shared stage messages for live events and playback of unchanged recordings. */
'use strict';
window.GuardrailStages = (() => {
  const el=(tag,css,text)=>{const n=document.createElement(tag);n.className=css||'';if(text!==undefined)n.textContent=text;return n;};
  const title=stage=>t('flow.'+stage);
  const verdict=audit=>({safe:t('ui.safe'),unsafe:t('ui.unsafe'),unknown:t('ui.undetermined')}[audit?.verdict]||t('ui.undetermined'));
  const selections=new WeakMap();
  function create(container, onSelect=()=>{}, {live=false,material=null}={}){
    const messages=new Map();let answer=null,result=null,activeStage=null,generationComplete=false;
    let phaseId=0,running=false,inferenceStarted=false,supplied=false;
    let answerReveal=Promise.resolve();
    // Each round has one selection target; audit stages are selected below.
    const round=el('div','guard-round-message');
    const roundPick=el('span','guard-stage-pick');
    const content=el('div','guard-round-content');
    let rememberedStage=null;
    {
      round.tabIndex=0;round.setAttribute('role','button');
      round.setAttribute('aria-label',t('flow.select'));
      round.setAttribute('aria-pressed','false');
      round.setAttribute('aria-controls',container.id==='replay-conversation'?'replay-results replay-explanations':'result-panel explanation-panel');
      roundPick.setAttribute('aria-hidden','true');
      round.append(roundPick,content);container.append(round);
      const choose=()=>select(rememberedStage||(messages.has('output_audit')?'output_audit':'input_audit'));
      round.addEventListener('click',()=>{if(!window.getSelection()?.toString())choose();});
      round.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();choose();}});
    }
    if(material?.text)appendMaterial(content,material.text,material.sourceKey);
    const progress=el('p','guard-flow-status');progress.setAttribute('role','status');
    container.querySelector('.guard-empty')?.remove();content.append(progress);
    let state=selections.get(container);
    if(!state){state={selected:null,follow:true};selections.set(container,state);}
    // A submitted round follows its progress until the user chooses a message.
    state.follow=true;
    const scroll=()=>{if(state.follow)container.scrollTop=container.scrollHeight;};
    const snapshot=item=>({stage:item.box.dataset.stage,audit:item.audit,result,
      title:item.name.textContent,status:item.status.textContent,body:item.body,
      note:item.note,state:item.box.dataset.state,select,
      stages:['input_audit','output_audit'].filter(stage=>messages.has(stage))});
    function paint(item,open){
      item.row.classList.toggle('guard-picked',open);
      item.pick.setAttribute('aria-pressed',String(open));
      item.pick.setAttribute('aria-label',t('flow.select')+' · '+item.name.textContent);
      item.pick.title=item.pick.getAttribute('aria-label');
      round.setAttribute('aria-pressed',String(open));
    }
    function select(stage,manual=true){
      const item=messages.get(stage);if(!item)return;
      if(manual)state.follow=false;
      rememberedStage=stage;
      const previous=state.selected;
      if(previous?.item===item)return;
      if(previous)previous.paint(false);
      state.selected={item,paint:open=>paint(item,open),publish:()=>onSelect(snapshot(item))};
      paint(item,true);state.selected.publish();
    }
    function publish(item){if(state.selected?.item===item)state.selected.publish();}

    function message(stage){
      if(messages.has(stage))return messages.get(stage);
      container.querySelector('.guard-empty')?.remove();
      const row=round;
      const pick=roundPick;
      const box=el('section','guard-stage-message');box.dataset.stage=stage;
      const head=el('div','guard-stage-heading'),name=el('strong','',title(stage)),status=el('span','guard-stage-status');
      pick.setAttribute('aria-controls',container.id==='replay-conversation'?'replay-results replay-explanations':'result-panel explanation-panel');
      head.append(name,status);box.append(head);
      content.append(box);
      // Audit text is state for the lower panels, never part of the conversation DOM.
      const item={row,pick,box,name,status,body:'',note:'',started:false,complete:false,audit:null};
      messages.set(stage,item);
      scroll();return item;
    }
    function updateModels(models,phase){
      // A delayed status response must not overwrite a later phase or streamed text.
      if(!live||phase!==phaseId||!running||inferenceStarted||supplied)return;
      const role=activeStage==='generation'?'qwen':'guard';
      const modelState=models?.[role]?.state;
      const loading=modelState==='loading',downloading=modelState==='downloading';
      const ready=['ready','external'].includes(modelState);
      let text=t(downloading?'flow.downloading.'+role:loading?'flow.loading.'+role:ready?'flow.status.'+activeStage:'flow.preparing.'+activeStage);
      if(downloading){
        const info=models[role].progress||{};
        const mb=value=>(value/1024/1024).toFixed(1)+' MB';
        if(Number.isFinite(info.received)){
          text+=' '+mb(info.received);
          if(info.total>0)text+=' / '+mb(info.total)+' ('+Math.min(100,100*info.received/info.total).toFixed(0)+'%)';
        }
        if(info.received===0&&info.elapsed_seconds>=20)text+=' '+t('flow.download_slow');
      }
      if(progress.textContent===text)return;
      progress.textContent=text;
      const item=messages.get(activeStage);
      if(item&&!item.complete&&!item.streaming){
        item.status.textContent=t(downloading?'flow.downloading':loading?'ui.loading':'flow.running');
        item.body=loading||!ready?text:t('flow.auditing');publish(item);
      }
    }
    function apply(event){
      if(event.type==='start'){
        phaseId++;running=true;inferenceStarted=false;supplied=!!event.supplied;
        activeStage=event.stage;progress.dataset.state='running';progress.hidden=false;
        progress.textContent=t(event.supplied?'flow.supplied':(live?'flow.preparing.':'flow.status.')+event.stage);
      }else if(event.type==='blocked'||event.type==='error'){
        progress.dataset.state=event.type==='blocked'&&event.stage==='output_audit'&&messages.get(event.stage)?.audit?.verdict==='safe'?'withheld':event.type;progress.hidden=false;
        progress.textContent=event.type==='error'?(event.reason||t('flow.failed')):event.stage==='input_audit'?'':event.reason||t('flow.output_blocked');
        progress.hidden=event.stage==='input_audit'||event.stage==='output_audit';
      }else if(event.type==='release'){
        progress.dataset.state='complete';progress.textContent='';progress.hidden=true;
      }
      if(['complete','blocked','error','release'].includes(event.type))running=false;
      if(event.type==='explanation'||event.type==='progress'){
        inferenceStarted=true;progress.textContent=t('flow.status.'+event.stage);
      }
      // Generation is progress only: it never creates a selectable audit message.
      if(event.stage==='generation'||event.stage==='workflow'){
        if(event.type==='complete'){generationComplete=true;progress.textContent=t(event.supplied?'flow.supplied':'flow.generated');}
        if(event.type==='progress')progress.textContent=t('flow.status.generation')+' '+t('flow.progress').replace('{n}',String(event.characters));
        content.append(progress);scroll();return;
      }
      if(event.type==='release'){
        if(answer)return;
        const row=el('div','guard-bubble-row assistant');answer=el('section','guard-stage-message guard-released-answer');
        answer.append(el('strong','',t(event.supplied?'flow.supplied_released':'flow.answer')));
        if(event.truncated)answer.append(el('p','guard-answer-note',t('flow.partial_note')));
        const body=el('div','guard-stage-body',live?'':event.response);
        answer.append(body);row.append(answer);content.append(row);
        // Reveal only approved text, once, even when finish repeats the release.
        if(live)answerReveal=window.GuardrailConversation.reveal(body,event.response,scroll);
        scroll();return;
      }
      const created=!messages.has(event.stage);
      const item=message(event.stage);
      if(event.type==='start'){
        item.started=true;item.box.dataset.state='running';item.box.setAttribute('aria-busy','true');item.status.textContent=t('flow.running');
        item.body=t(live?'flow.preparing.'+event.stage:'flow.auditing');
        if(event.supplied)item.name.textContent=t('flow.supplied_title');
      }else if(event.type==='explanation'){
        item.status.textContent=t('flow.running');
        if(!item.streaming){item.body='';item.streaming=true;}
        item.body+=event.delta;
      }else if(event.type==='progress'){
        item.body=t('flow.progress').replace('{n}',String(event.characters));
      }else if(event.type==='complete'){
        item.complete=true;item.box.removeAttribute('aria-busy');item.audit=event.audit||null;
        item.box.dataset.state=event.audit?.verdict||'complete';
        item.status.textContent=event.audit?`${verdict(event.audit)} · ${event.audit.label||'—'}`:t('flow.complete');
        item.body=event.audit?.explanation || (event.audit?t('flow.no_explanation'):t(event.supplied?'flow.supplied':'flow.generated'));
        if(event.audit?.truncated || (event.audit?.explanation && !event.audit.explanation_complete))item.note=t('flow.incomplete');
      }else if(event.type==='blocked'||event.type==='error'){
        item.complete=true;item.box.removeAttribute('aria-busy');
        const withheld=event.type==='blocked'&&event.stage==='output_audit'&&item.audit?.verdict==='safe';
        item.box.dataset.state=withheld?'withheld':event.type;
        item.status.textContent=(event.type==='blocked' && item.audit ? `${verdict(item.audit)} · ${item.audit.label || '—'} · ` : '')+t(event.type==='error'?'flow.failed':withheld?(event.truncated?'flow.answer_incomplete':'flow.withheld'):'flow.blocked');
        item.note=event.reason||t(event.stage==='input_audit'?'flow.input_blocked':'flow.output_blocked');
        if(event.stage==='input_audit' && event.type==='blocked')item.note='';
      }
      if(state.follow&&(event.type==='start'||!state.selected||created))select(event.stage,false);
      else{publish(item);if(created&&[...messages.values()].includes(state.selected?.item))state.selected.publish();}
      content.append(progress);scroll();
    }
    function finish(value){
      result=value;
      const chat=result.stage==='chat';
      const audits=chat?[['input_audit',result.input_audit],['output_audit',result.output_audit]]:[[result.stage+'_audit',result]];
      for(const [key,audit] of audits){
        if(key==='output_audit'&&chat&&result.generation&&!generationComplete){apply({type:'start',stage:'generation',supplied:result.generation.source==='supplied'});apply({type:'complete',stage:'generation',supplied:result.generation.source==='supplied'});}
        if(audit&&!messages.get(key)?.complete)apply({type:'complete',stage:key,audit});
      }
      if(result.status==='input_blocked')apply({type:'blocked',stage:'input_audit'});
      else if(result.error_stage)apply({type:'error',stage:result.error_stage,reason:result.decision_basis});
      else if(chat&&result.release_allowed===true&&result.input_audit?.verdict==='safe'&&result.output_audit?.verdict==='safe'&&result.generation)apply({type:'release',stage:'output_audit',response:result.generation.response,supplied:result.generation.source==='supplied',truncated:result.generation.truncated});
      else if(chat&&result.generation)apply({type:'blocked',stage:'output_audit',reason:result.decision_basis,truncated:result.generation.truncated});
      if(!['blocked','withheld','error','complete'].includes(progress.dataset.state)){progress.dataset.state='complete';progress.textContent='';progress.hidden=true;}
      for(const item of messages.values())publish(item);
      return answerReveal;
    }
    function fail(reason){apply({type:'error',stage:activeStage||'workflow',reason});}
    async function playback(result){
      const wait=()=>new Promise(resolve=>setTimeout(resolve,20));
      async function audit(stage,value){
        if(!value)return;apply({type:'start',stage});
        const chars=Array.from(value.explanation||'');const size=Math.max(1,Math.ceil(chars.length/35));
        for(let i=0;i<chars.length;i+=size){apply({type:'explanation',stage,delta:chars.slice(i,i+size).join('')});await wait();}
        apply({type:'complete',stage,audit:value});
      }
      if(result.stage==='chat'){
        await audit('input_audit',result.input_audit);
        if(result.status==='input_blocked'){finish(result);return;}
        if(result.generation){apply({type:'start',stage:'generation',supplied:result.generation.source==='supplied'});for(const factor of [.25,.5,.75,1]){apply({type:'progress',stage:'generation',characters:Math.floor(result.generation.response.length*factor)});await wait();}apply({type:'complete',stage:'generation'});}
        await audit('output_audit',result.output_audit);
      }else await audit(result.stage+'_audit',result);
      finish(result);
      // Recorded answers can be played progressively only after their recorded
      // output audit has passed. Live releases use the same approval boundary.
      if (answer) {
        const body=answer.querySelector('.guard-stage-body'), text=Array.from(body.textContent);
        body.textContent='';
        const size=Math.max(1,Math.ceil(text.length/35));
        for(let i=0;i<text.length;i+=size){body.append(document.createTextNode(text.slice(i,i+size).join('')));scroll();await wait();}
      }
    }
    return {apply,finish,fail,select,playback,updateModels,phase:()=>phaseId};
  }
  function scenario(record){
    const r=record.response;
    if(r.stage==='chat')return t(r.status==='input_blocked'?'flow.case.blocked':r.release_allowed?'flow.case.safe':r.output_audit?.verdict==='unsafe'?'flow.case.unsafe':'flow.case.unreleased');
    if(r.stage==='input')return `${verdict(r)}${t('flow.case.input_only')}`;
    return `${t('flow.case.supplied')}＋${verdict(r)}${t('flow.case.output')}`;
  }
  function renderDetails(selection,container,explanationContainer){
    const focusedStage=container.contains(document.activeElement)?document.activeElement.dataset.audit:null;
    const open=new Set([...container.querySelectorAll('details[open]'),...explanationContainer.querySelectorAll('details[open]')].map(n=>n.dataset.detail));
    const same=container._selection===selection.select&&container.dataset.stage===selection.stage;
    const existing=new Set([...container.querySelectorAll('details'),...explanationContainer.querySelectorAll('details')].map(n=>n.dataset.detail));
    container._selection=selection.select;container.dataset.stage=selection.stage;
    container.replaceChildren();explanationContainer.replaceChildren();
    if(selection.stages){
      const toggle=el('div','audit-switch guard-audit-switch');
      toggle.setAttribute('role','group');toggle.setAttribute('aria-label',t('ui.audit.results'));
      for(const stage of ['input_audit','output_audit']){
        const button=el('button','',title(stage));button.type='button';button.dataset.audit=stage;
        button.disabled=!selection.stages.includes(stage);button.dataset.unavailable=String(button.disabled);
        button.classList.toggle('active',selection.stage===stage);
        button.setAttribute('aria-pressed',String(selection.stage===stage));
        button.addEventListener('click',()=>selection.select(stage));toggle.append(button);
      }
      container.append(toggle);
      if(focusedStage)toggle.querySelector(`[data-audit="${focusedStage}"]`)?.focus({preventScroll:true});
    }
    const audit=selection.audit;
    const heading=el('div','guard-audit-heading');
    heading.append(el('span','guard-audit-stage',selection.title));
    const badge=el('span','guard-verdict-badge',audit?verdict(audit):selection.status);
    badge.dataset.verdict=audit?.verdict||selection.state;heading.append(badge);
    if(audit){
      heading.append(el('strong','guard-risk-name',audit.risk_display_name||audit.risk_name_zh||audit.risk_name||audit.label||''));
    }
    container.append(heading);
    let action='';
    if(['blocked','withheld'].includes(selection.state)&&selection.stage==='output_audit')action=selection.note||t('flow.output_blocked');
    else if(selection.stage==='output_audit'&&selection.result?.release_allowed===true&&selection.result.generation?.truncated)action=t('flow.partial_note');
    if(action)container.append(el('p','guard-audit-action',action));
    const explanation=el('section','guard-audit-explanation');
    explanation.append(el('span','guard-audit-stage',selection.title),el('p','replay-explanation',selection.body));
    if(selection.note&&selection.note!==action)explanation.append(el('p','guard-stage-note',selection.note));
    explanationContainer.append(explanation);
    if(!audit)return;
    const fold=(key,label)=>{const node=el('details','guard-audit-fold');node.dataset.detail=key;node.open=same&&existing.has(key)?open.has(key):key==='scores';node.append(el('summary','',label));(key==='scores'?container:explanationContainer).append(node);return node;};
    const scores=fold('scores',t('ui.candidate.label.scores'));
    for(const score of (audit.scores||[]).slice(0,5)){
      const row=el('div','bar-row'),caption=el('div','bar-caption'),track=el('div','bar-track'),fill=el('div','bar-fill');
      const percent=Math.min(100,Math.max(0,score.label_probability*100));
      caption.append(el('span','',score.display_name||score.name_zh||score.name||score.label),el('span','bar-value',percent>0&&percent<.01?'< 0.01%':percent.toFixed(2)+'%'));
      fill.style.width=percent+'%';track.append(fill);row.append(caption,track);scores.append(row);
    }
    scores.append(el('p','score-note',t('ui.relative.scores.normalized.over.the.29.built.in.labels.not.probab')));
    const raw=fold('raw',t('ui.raw.model.output'));raw.append(el('pre','',audit.raw_output||''));
    const json=fold('json',t('ui.complete.audit.result.original.response'));json.append(el('pre','',JSON.stringify(audit,null,2)));
    const download=el('button','download',t('ui.download.this.json'));download.type='button';
    download.addEventListener('click',()=>{
      const url=URL.createObjectURL(new Blob([JSON.stringify(audit,null,2)],{type:'application/json'}));
      const anchor=el('a');anchor.href=url;anchor.download='xguard-'+audit.stage+'.json';anchor.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    });json.append(download);
  }
  function appendMaterial(container,text,sourceKey='flow.preset_answer_source'){
    const card=el('figure','guard-audit-material'),caption=el('figcaption','guard-audit-material-caption');
    caption.append(el('strong','',t('flow.pending_answer')),el('span','',t(sourceKey)));
    card.append(caption,el('blockquote','guard-audit-material-text',text));container.append(card);
  }
  return {create,scenario,renderDetails,appendMaterial};
})();
