/* Shared snapshot builder and read-only durable experiment browser. */
window.MarksecExperiments = (() => {
  const clone=value=>JSON.parse(JSON.stringify(value));
  function snapshot(live, runtime) {
    if(!runtime?.models?.default) throw new Error(t("error.select_model"));
    const entry=runtime.models.default;
    if(!(entry.source==='hf' ? entry.repo : entry.path)?.trim()) throw new Error(t("record.error_fill_model"));
    const common={lang:lang(),device:runtime.env.device,dtype:runtime.env.dtype,seed:Number(runtime.env.seed)};
    const chapter_params={prompt:live.prompt.trim(),watermark:live.defense,attack:live.attack,
      ...live.defenses[live.defense],...(live.attacks[live.attack] || {})};
    if(!chapter_params.prompt) throw new Error(t("record.error_enter_prompt"));
    if(!Number.isInteger(common.seed) || Object.values(chapter_params).some(v=>typeof v==='number'&&!Number.isFinite(v))) throw new Error(t("record.error_params"));
    return clone({version:1,chapter:7,toolkit:'marksec',common,models:{default:{source:entry.source,
      ...(entry.source==='hf'?{repo:entry.repo.trim()}:{path:entry.path.trim()}),...(entry.extra?.revision?{extra:{revision:entry.extra.revision}}:{})}},chapter_params});
  }
  async function read(url) { const response=await apiFetch(url,{cache:'no-store'});const data=await response.json();if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:t("record.error_read"));return data; }
  function node(tag, cls='', text='') {const el=document.createElement(tag);el.className=cls;el.textContent=text;return el;}
  const date=value=>value?new Intl.DateTimeFormat(lang()==='en'?'en-US':'zh-CN',{dateStyle:'short',timeStyle:'medium',timeZone:'Asia/Shanghai'}).format(new Date(value)):'—';
  const states={succeeded:t("record.state.succeeded"),failed:t("record.state.failed"),stopped:t("record.state.stopped"),running:t("record.state.running")};
  function browser(button) {
    const dialog=document.createElement('dialog');dialog.className='record-dialog';dialog.setAttribute('aria-labelledby','record-dialog-title');
    const header=node('header'),title=node('h2','',t("history.title"));title.id='record-dialog-title';
    const close=node('button','secondary',t("history.close"));close.type='button';close.addEventListener('click',()=>dialog.close());header.append(title,close);
    const tools=node('div','record-tools'),refresh=node('button','secondary',t("history.refresh")),compare=node('button','secondary',t("history.compare"));compare.disabled=true;
    const message=node('span','param-note');message.setAttribute('role','status');tools.append(refresh,compare,message);
    const columns=node('div','record-columns'),list=node('div','record-list'),detail=node('div','record-detail');columns.append(list,detail);dialog.append(header,tools,columns);document.body.append(dialog);
    const chosen=new Set();let rows=[];
    const model=config=>{const e=config?.models?.default;return e?.path||e?.repo||'—';};
    function renderRecord(record) {
      const article=node('article','record-view'),params=record.config.chapter_params||{};
      article.append(node('h3','',tf("record.heading",{watermark:params.watermark||t("record.watermark"),attack:params.attack||'none',state:states[record.state]||record.state})),node('p','param-note',date(record.started_at)));
      article.append(node('p','record-model',model(record.config)),node('p','param-note',tf("record.seed_line",{seed:record.config.common?.seed,device:record.config.common?.device,dtype:record.config.common?.dtype})));
      article.append(node('h4','',t("record.original_prompt")),node('p','record-text',params.prompt||params.prompt_en||params.prompt_zh||''));
      const outputs=record.result?.variants||[];
      for(const variant of outputs) {
        const d=variant.detection||{},value=d.score_kind==='sum'?d.score_value:d.z_score;
        article.append(node('h4','',variant.label==='Watermarked'?t("output.variant.watermarked"):variant.label==='Attacked'?tf("record.erased_text",{method:variant.attack_method||params.attack}):variant.label),node('p','record-text',variant.text));
        article.append(node('p','record-stat',value==null?t("record.insufficient_tokens"):tf("record.score_line",{score:d.score_kind==='sum'?'S':'z',value:Number(value).toFixed(3),threshold:d.threshold,count:d.num_scored_tokens,verdict:d.is_watermarked?t("evidence.detected"):t("evidence.not_detected")})));
      }
      if(record.partial_text)article.append(node('h4','',t("record.interrupted_text")),node('p','record-text',record.partial_text));
      if(record.error)article.append(node('p','feedback',record.error));
      if(!outputs.length&&!record.partial_text&&!record.error)article.append(node('p','param-note',t("record.no_output")));
      const config=node('details'),summary=node('summary','',t("record.full_config"));
      config.append(summary,node('pre','',JSON.stringify({config:record.config,config_hash:record.config_hash,provenance:record.result?.provenance},null,2)));article.append(config);
      const downloads=node('div','record-downloads');for(const kind of ['json','yaml']) {const a=node('a','secondary',kind==='json'?t("record.download_json"):t("record.download_yaml"));a.href=`v1/records/${encodeURIComponent(record.id)}/export/${kind}`;a.download=record.id+'.'+kind;downloads.append(a);}article.append(downloads);
      return article;
    }
    async function show(id) {
      message.textContent=t("record.loading");
      try {const record=await read('v1/records/'+encodeURIComponent(id));detail.replaceChildren(renderRecord(record));detail.classList.remove('comparing');message.textContent=t("record.saved_snapshot");}
      catch(error){message.textContent=error.message;}
    }
    async function load() {
      message.textContent=t("record.loading");
      try {
        rows=await read('v1/records');list.replaceChildren();button.textContent=rows.length?tf("record.all_count",{count:rows.length}):t("history.all");
        const recent=document.getElementById('recent-records');
        if(recent){
          recent.replaceChildren();
          for(const item of rows.slice(0,3)) {
            const entry=node('button','recent-record');entry.type='button';
            entry.append(node('strong','',`${item.watermark||t("record.watermark")} / ${item.attack||'none'}`),node('span','',(item.prompt||'').slice(0,90)),node('small','',`${states[item.state]||item.state} · ${date(item.started_at)}`));
            entry.addEventListener('click',()=>{dialog.showModal();show(item.id);});recent.append(entry);
          }
          if(!rows.length)recent.append(node('p','param-note',t("record.no_records")));
        }
        for(const item of rows) {
          const row=node('div','record-item'),label=node('label'),check=document.createElement('input');check.type='checkbox';check.checked=chosen.has(item.id);check.setAttribute('aria-label',tf("record.choose_compare",{id:item.id}));
          check.addEventListener('change',()=>{if(check.checked&&chosen.size>=2){check.checked=false;message.textContent=t("record.max_two");return;}check.checked?chosen.add(item.id):chosen.delete(item.id);compare.disabled=chosen.size!==2;});
          label.append(check);const open=node('button','record-open');open.type='button';open.append(node('strong','',`${item.watermark||t("record.watermark")} / ${item.attack||'none'}`),node('span','',`${states[item.state]||item.state} · ${date(item.started_at)}`),node('small','',(item.prompt||'').slice(0,110)));open.addEventListener('click',()=>show(item.id));row.append(label,open);list.append(row);
        }
        if(!rows.length){list.append(node('p','param-note',t("record.empty")));detail.replaceChildren();}
        message.textContent=t("record.persisted");
      }catch(error){message.textContent=error.message;}
    }
    refresh.addEventListener('click',load);
    compare.addEventListener('click',async()=>{try{const values=await Promise.all([...chosen].map(id=>read('v1/records/'+encodeURIComponent(id))));detail.classList.add('comparing');detail.replaceChildren(...values.map(renderRecord));message.textContent=t("record.compare_note");}catch(error){message.textContent=error.message;}});
    dialog.addEventListener('click',event=>{if(event.target===dialog)dialog.close();});
    button.addEventListener('click',async()=>{dialog.showModal();await load();if(rows.length)await show(rows[0].id);});
    return {refresh:load,async open(id){dialog.showModal();await load();await show(id);}};
  }
  return {snapshot,browser};
})();
