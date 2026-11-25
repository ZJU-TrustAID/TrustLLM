/* Shared snapshot builder and read-only durable experiment browser. */
window.MarksecExperiments = (() => {
  const clone=value=>JSON.parse(JSON.stringify(value));
  function snapshot(live, runtime) {
    if(!runtime?.models?.default) throw new Error('请先选择生成模型。');
    const entry=runtime.models.default;
    if(!(entry.source==='hf' ? entry.repo : entry.path)?.trim()) throw new Error('请先填写生成模型。');
    const common={device:runtime.env.device,dtype:runtime.env.dtype,seed:Number(runtime.env.seed)};
    const chapter_params={prompt:live.prompt.trim(),watermark:live.defense,attack:live.attack,
      ...live.defenses[live.defense],...(live.attacks[live.attack] || {})};
    if(!chapter_params.prompt) throw new Error('请输入提示词。');
    if(!Number.isInteger(common.seed) || Object.values(chapter_params).some(v=>typeof v==='number'&&!Number.isFinite(v))) throw new Error('请检查随机种子和方法参数。');
    return clone({version:1,chapter:7,toolkit:'marksec',common,models:{default:{source:entry.source,
      ...(entry.source==='hf'?{repo:entry.repo.trim()}:{path:entry.path.trim()}),...(entry.extra?.revision?{extra:{revision:entry.extra.revision}}:{})}},chapter_params});
  }
  async function read(url) { const response=await fetch(url,{cache:'no-store'});const data=await response.json();if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'记录读取失败');return data; }
  function node(tag, cls='', text='') {const el=document.createElement(tag);el.className=cls;el.textContent=text;return el;}
  const date=value=>value?new Intl.DateTimeFormat('zh-CN',{dateStyle:'short',timeStyle:'medium',timeZone:'Asia/Shanghai'}).format(new Date(value)):'—';
  const states={succeeded:'已完成',failed:'失败',stopped:'已停止',running:'运行中'};
  function browser(button) {
    const dialog=document.createElement('dialog');dialog.className='record-dialog';dialog.setAttribute('aria-labelledby','record-dialog-title');
    const header=node('header'),title=node('h2','','实验记录');title.id='record-dialog-title';
    const close=node('button','secondary','关闭');close.type='button';close.addEventListener('click',()=>dialog.close());header.append(title,close);
    const tools=node('div','record-tools'),refresh=node('button','secondary','刷新'),compare=node('button','secondary','对比两条记录');compare.disabled=true;
    const message=node('span','param-note');message.setAttribute('role','status');tools.append(refresh,compare,message);
    const columns=node('div','record-columns'),list=node('div','record-list'),detail=node('div','record-detail');columns.append(list,detail);dialog.append(header,tools,columns);document.body.append(dialog);
    const chosen=new Set();let rows=[];
    const model=config=>{const e=config?.models?.default;return e?.path||e?.repo||'—';};
    function renderRecord(record) {
      const article=node('article','record-view'),params=record.config.chapter_params||{};
      article.append(node('h3','',`${params.watermark||'水印'} / ${params.attack||'none'} · ${states[record.state]||record.state}`),node('p','param-note',date(record.started_at)));
      article.append(node('p','record-model',model(record.config)),node('p','param-note',`seed=${record.config.common?.seed} · ${record.config.common?.device} · ${record.config.common?.dtype}`));
      article.append(node('h4','','原始提示词'),node('p','record-text',params.prompt||params.prompt_en||params.prompt_zh||''));
      const outputs=record.result?.variants||[];
      for(const variant of outputs) {
        const d=variant.detection||{},value=d.score_kind==='sum'?d.score_value:d.z_score;
        article.append(node('h4','',variant.label==='Watermarked'?'水印生成文本':variant.label==='Attacked'?`${variant.attack_method||params.attack} 擦除文本`:variant.label),node('p','record-text',variant.text));
        article.append(node('p','record-stat',value==null?'可计分词元不足':`${d.score_kind==='sum'?'S':'z'}=${Number(value).toFixed(3)} · 阈值 ${d.threshold} · ${d.num_scored_tokens} 个词元 · ${d.is_watermarked?'检出水印':'未检出水印'}`));
      }
      if(record.partial_text)article.append(node('h4','','中断前文字（未完成检测）'),node('p','record-text',record.partial_text));
      if(record.error)article.append(node('p','feedback',record.error));
      if(!outputs.length&&!record.partial_text&&!record.error)article.append(node('p','param-note','这条记录尚无可展示的输出。'));
      const config=node('details'),summary=node('summary','','完整参数与来源');
      config.append(summary,node('pre','',JSON.stringify({config:record.config,config_hash:record.config_hash,provenance:record.result?.provenance},null,2)));article.append(config);
      const downloads=node('div','record-downloads');for(const kind of ['json','yaml']) {const a=node('a','secondary',kind==='json'?'下载完整记录 JSON':'下载原始配置 YAML');a.href=`v1/records/${encodeURIComponent(record.id)}/export/${kind}`;a.download=record.id+'.'+kind;downloads.append(a);}article.append(downloads);
      return article;
    }
    async function show(id) {
      message.textContent='读取记录…';
      try {const record=await read('v1/records/'+encodeURIComponent(id));detail.replaceChildren(renderRecord(record));detail.classList.remove('comparing');message.textContent='查看的是当时保存的配置和结果';}
      catch(error){message.textContent=error.message;}
    }
    async function load() {
      message.textContent='读取记录…';
      try {
        rows=await read('v1/records');list.replaceChildren();button.textContent=`全部记录${rows.length?' · '+rows.length:''}`;
        const recent=document.getElementById('recent-records');
        if(recent){
          recent.replaceChildren();
          for(const item of rows.slice(0,3)) {
            const entry=node('button','recent-record');entry.type='button';
            entry.append(node('strong','',`${item.watermark||'水印'} / ${item.attack||'none'}`),node('span','',(item.prompt||'').slice(0,90)),node('small','',`${states[item.state]||item.state} · ${date(item.started_at)}`));
            entry.addEventListener('click',()=>{dialog.showModal();show(item.id);});recent.append(entry);
          }
          if(!rows.length)recent.append(node('p','param-note','暂无实验记录'));
        }
        for(const item of rows) {
          const row=node('div','record-item'),label=node('label'),check=document.createElement('input');check.type='checkbox';check.checked=chosen.has(item.id);check.setAttribute('aria-label','选择对比 '+item.id);
          check.addEventListener('change',()=>{if(check.checked&&chosen.size>=2){check.checked=false;message.textContent='最多选择两条记录。';return;}check.checked?chosen.add(item.id):chosen.delete(item.id);compare.disabled=chosen.size!==2;});
          label.append(check);const open=node('button','record-open');open.type='button';open.append(node('strong','',`${item.watermark||'水印'} / ${item.attack||'none'}`),node('span','',`${states[item.state]||item.state} · ${date(item.started_at)}`),node('small','',(item.prompt||'').slice(0,110)));open.addEventListener('click',()=>show(item.id));row.append(label,open);list.append(row);
        }
        if(!rows.length){list.append(node('p','param-note','还没有实验记录。真实运行完成或中断后会自动保存。'));detail.replaceChildren();}
        message.textContent='记录保存在服务端，刷新页面后仍可查看。';
      }catch(error){message.textContent=error.message;}
    }
    refresh.addEventListener('click',load);
    compare.addEventListener('click',async()=>{try{const values=await Promise.all([...chosen].map(id=>read('v1/records/'+encodeURIComponent(id))));detail.classList.add('comparing');detail.replaceChildren(...values.map(renderRecord));message.textContent='按各自模型与配置比较；不同模型的分数不能直接视作算法优劣。';}catch(error){message.textContent=error.message;}});
    dialog.addEventListener('click',event=>{if(event.target===dialog)dialog.close();});
    button.addEventListener('click',async()=>{dialog.showModal();await load();if(rows.length)await show(rows[0].id);});
    return {refresh:load,async open(id){dialog.showModal();await load();await show(id);}};
  }
  return {snapshot,browser};
})();
