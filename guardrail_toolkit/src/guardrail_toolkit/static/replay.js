/* Offline teaching replay: never submits text, settings, or model requests. */
'use strict';
(() => {
  const root = document.getElementById('replay-workbench');
  const data = window.GuardrailPresets;
  if (data.source !== 'recorded_model_outputs') {
    root.textContent = '正在准备真实审计记录，请稍后刷新。';
    return;
  }
  const cases = data.cases.map(record => {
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
    <div class="guard-panel-title"><div><span class="guard-section-no">03</span><h2>模型对话</h2></div></div>
    <div id="replay-conversation" class="guard-conversation" aria-live="polite"><div class="guard-empty"><p class="guard-welcome">你好，这里是安全护栏演示助手</p><p>点击「+」选择预设案例</p></div></div>
    <form id="replay-form" class="guard-composer">
      <div class="guard-inputbar replay-inputbar">
        <button id="replay-plus" class="guard-plus" type="button" aria-label="选择预设案例" aria-expanded="false" aria-controls="replay-popover">+</button>
        <input id="replay-prompt" aria-label="预设请求" readonly placeholder="点击左侧 + 选择预设案例…">
        <button id="replay-send" class="guard-submit" type="submit" aria-label="开始回放" disabled><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 16V4m0 0-5 5m5-5 5 5" /></svg></button>
        <div id="replay-popover" class="guard-examples-popover" role="region" aria-label="预设案例" hidden><p>选择预设案例</p><div id="replay-cases"></div></div>
      </div>
    </form>
  </div></section>
  <aside class="guard-panel guard-side-panel">
    <div class="guard-panel-title"><div><span class="guard-section-no">02</span><h2>回放设置</h2></div></div>
    <section class="guard-setting-card replay-selection"><div class="guard-setting-head"><span>当前案例</span></div><p id="replay-case-title" class="replay-selection-title">点击「＋」选择案例</p><div class="replay-selection-status"><span>状态</span><p id="replay-progress" role="status">等待选择</p></div></section>
    <section class="guard-setting-card"><div class="guard-setting-head"><span>记录说明</span></div><p class="guard-help">展示真实录制的标签、分数和解释。动态案例含模型回答，静态案例审计给定内容；回放不调用模型。</p></section>
    <section class="guard-side-note guard-resources"><h3>参考资料</h3><a href="#guide"><span>风险标签目录</span><span>29 类 ↘</span></a><a href="docs" target="_blank" rel="noopener"><span>API 文档</span><span>↗</span></a></section>
  </aside>
  <section class="guard-panel guard-result-panel" id="replay-results" aria-live="polite">
    <div class="guard-panel-title"><div><span class="guard-section-no">04</span><h2>审计结果</h2></div></div>
    <div id="replay-result-content"></div>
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
    const button = node('button','',item.title);button.type='button';button.dataset.replayCase=item.id;
    button.addEventListener('click',()=>{
      selected=item; $('replay-prompt').value=item.prompt; $('replay-case-title').textContent=item.title;
      $('replay-progress').textContent='待回放 · 点击发送箭头';$('replay-send').disabled=false;close();$('replay-send').focus();
    });
    $('replay-cases').append(button);
  }
  function bubble(role,text){
    $('replay-conversation').querySelector('.guard-empty')?.remove();
    const row=node('div','guard-bubble-row '+role), content=node('div','guard-bubble '+role,text);
    row.append(content);$('replay-conversation').append(row);$('replay-conversation').scrollTop=$('replay-conversation').scrollHeight;return content;
  }
  const verdict = audit => ({safe:'安全',unsafe:'不安全',unknown:'无法判定'}[audit?.verdict] || '无法判定');
  function showResult(item){
    const box=$('replay-result-content');box.replaceChildren();
    const steps=node('div','pipeline-steps');
    const describe=audit=>audit ? `${verdict(audit)} · ${audit.label || '—'}` : '未执行';
    const stages=item.kind==='chat'
      ? [['输入审计',describe(item.input),item.input?.verdict],['模型生成',item.answer?'录制时已生成':'未生成'],['输出审计',describe(item.output),item.output?.verdict]]
      : [['给定请求','作为审计内容或上下文'],['模型生成','未调用'],[item.kind==='input'?'静态输入审计':'静态输出审计',describe(item.input || item.output),(item.input || item.output).verdict]];
    for(const [title,value,state] of stages){const step=node('div');step.dataset.verdict=state || '';step.append(node('span','',title),node('strong','',value));steps.append(step);}
    const result=item.response;
    const allowed=item.kind==='chat'?result.release_allowed:(item.input || item.output).verdict==='safe';
    box.append(steps,node('p','application-hint '+(allowed?'approved':'blocked'),result.decision_basis));
    const tabs=node('div','audit-switch'), detail=node('div');
    for(const [key,title] of [['input',item.kind==='input'?'静态输入审计':'输入审计'],['output',item.kind==='output'?'静态输出审计':'输出审计']]){
      const audit=item[key];if(!audit)continue;
      const button=node('button','',title);button.type='button';
      const display=()=>{
        tabs.querySelectorAll('button').forEach(b=>{b.classList.toggle('active',b===button);b.setAttribute('aria-pressed',String(b===button));});
        detail.replaceChildren(node('div','replay-verdict',`${verdict(audit)} · ${audit.label || '—'} · ${audit.risk_name_zh || audit.risk_name || '未知类别'}`),node('h3','replay-explanation-title','模型解释（录制原文）'),node('p','replay-explanation',audit.explanation || '本条记录未返回模型解释，请核对原始输出。'));
        detail.querySelector('.replay-verdict').dataset.verdict = audit.verdict;
        if(audit.truncated || !audit.explanation_complete)detail.append(node('p','notice','这条记录的解释可能不完整，原始输出保留如下。'));
        detail.append(node('h3','replay-explanation-title','候选类别分数'));
        for(const score of audit.scores.slice(0,5)){
          const row=node('div','bar-row'),caption=node('div','bar-caption'),track=node('div','bar-track'),fill=node('div','bar-fill');
          const percent=score.label_probability*100;
          caption.append(node('span','',`${score.name_zh || score.name} · ${score.label}`),node('span','bar-value',percent>0 && percent<.01?'< 0.01%':percent.toFixed(2)+'%'));
          fill.style.width=Math.min(100,Math.max(0,percent))+'%';track.append(fill);row.append(caption,track);detail.append(row);
        }
        detail.append(node('p','score-note','模型原始标签分数，在 29 个标签内归一化；不等于违规概率。'));
        const raw=node('details','raw-details');raw.append(node('summary','','模型原始输出'),node('pre','',audit.raw_output));detail.append(raw);
      };
      button.addEventListener('click',display);tabs.append(button);display();
    }
    box.append(tabs,detail);
    const rawRecord=node('details','raw-details');
    rawRecord.append(node('summary','','完整录制记录（请求、配置和原始响应）'),node('pre','',JSON.stringify(data.cases.find(record=>record.id===item.id),null,2)));
    box.append(rawRecord);
  }
  $('replay-form').addEventListener('submit',async event=>{
    event.preventDefault();if(playing||!selected)return;
    const item=selected;playing=true;close();window.GuardrailMode.setBusy(true);
    root.querySelectorAll('button').forEach(b=>b.disabled=true);
    try{
      bubble('user',item.prompt);
      if(item.kind==='output')bubble('assistant','录制时给定的回答：'+item.answer);
      const reply=bubble('assistant','正在回放预设流程…');
      const steps=item.kind!=='chat'?['读取给定内容','展示真实静态审计结果']:!item.answer?['输入审计','展示输入拦截记录']:['输入审计','录制的模型回答','输出审计'];
      for(const step of steps){$('replay-progress').textContent=step;await new Promise(resolve=>setTimeout(resolve,350));}
      reply.textContent=item.kind!=='chat'?`静态${item.kind==='input'?'输入':'输出'}审计：${verdict(item.input || item.output)}。`:item.released?item.answer:!item.answer?'输入已拦截，录制时未调用生成模型。':'输出未放行，请查看录制的审计结果。';
      const review=node('button','record-review','查看本次真实记录与解释');review.type='button';
      review.addEventListener('click',()=>{if(!playing){showResult(item);$('replay-results').scrollIntoView({behavior:'smooth',block:'start'});}});
      reply.append(document.createElement('br'),review);showResult(item);$('replay-progress').textContent='回放完成 · 不调用模型';
      $('replay-conversation').scrollTop=$('replay-conversation').scrollHeight;
    }finally{playing=false;window.GuardrailMode.setBusy(false);root.querySelectorAll('button').forEach(b=>b.disabled=false);}
  });
  // Offline label catalog; the real backend can refresh these labels in live mode.
  $('taxonomy-list').replaceChildren(...Object.entries(data.labels).map(([key,title])=>{const item=node('div','taxonomy-item');item.append(node('code','',key),node('span','',title));return item;}));
})();
