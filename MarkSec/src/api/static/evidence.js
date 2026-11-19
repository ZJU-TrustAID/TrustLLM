window.createMarksecEvidence = function({state, byId, make, text, label}) {
  const score = value => value == null ? '—' : Number(value).toFixed(2);
  const signalValue = variant => variant.detection.score_kind === 'sum' ? variant.detection.score_value : variant.detection.z_score;
  const signalName = variant => variant.detection.score_kind === 'sum' ? 'S' : 'z';
  const probability = value => value == null ? '—' : Number(value) < 0.001 ? Number(value).toExponential(2) : Number(value).toFixed(4);
  function renderScores() {
    const data = state.result; const area = byId('scores'); area.replaceChildren();
    for (const variant of data.variants || []) {
      const d = variant.detection || {}; const row = document.createElement('div');
      row.className = 'score-row' + (d.is_watermarked ? '' : ' negative');
      const top = document.createElement('div'); top.className = 'score-top';
      const name = document.createElement('span'); const verdict = document.createElement('span');
      const isUW = data.watermark.type === 'UW'; const value = signalValue(variant);
      const values = data.variants.map(signalValue).filter(item => item != null);
      const min = isUW ? Math.min(-8,...values.map(item => item < 0 ? item*1.1 : item)) : -4;
      const max = isUW ? Math.max(20,...values.map(item => item > 0 ? item*1.1 : item)) : 8;
      const scale = number => (Math.max(min,Math.min(max,number))-min)/(max-min)*100;
      const zero = scale(0); const end = scale(Number(value ?? 0));
      text(name,label(variant)); text(verdict,value == null ? '样本不足' : isUW && state.result?.provenance?.kind === 'illustrative'
        ? d.is_watermarked ? '高于示意线' : '低于示意线' : d.is_watermarked ? '检出水印' : '未检出'); top.append(name,verdict);
      const track = document.createElement('div'); track.className = 'score-track'; track.setAttribute('role','img');
      track.setAttribute('aria-label',label(variant) + ' ' + signalName(variant) + ' ' + score(value));
      track.style.setProperty('--threshold-position',scale(Number(d.threshold ?? (isUW ? 8 : 4))) + '%');
      const origin = make('span','score-zero'); origin.style.left = zero + '%';
      const fill = make('div','score-fill'); fill.style.left = Math.min(zero,end) + '%';
      fill.style.width = Math.abs(end-zero) + '%'; track.append(origin,fill);
      const meta = document.createElement('div'); meta.className = 'score-meta';
      const left = document.createElement('span'); const right = document.createElement('span');
      text(left,signalName(variant) + ' = ' + score(value)); text(right,'阈值 ' + score(d.threshold) + ' · ' + (d.num_scored_tokens ?? 0) + ' token'); meta.append(left,right);
      row.append(top,track,meta); area.append(row);
    }

  }
  function appendTokens(area,variant) {
    const raw = variant.text || ''; let cursor = 0;
    const colored = byId('coloring').checked;
    const method = state.result.watermark.type;
    for (const token of variant.tokens || []) {
      const part = token.text || ''; const index = variant.token_spacing === 'verbatim' ? cursor : raw.indexOf(part,cursor);
      if (index < 0) break;
      if (index > cursor) area.append(document.createTextNode(raw.slice(cursor,index)));
      const span = document.createElement('span');
      span.className = 'token ' + (colored ? method === 'SynthID' && token.mean_g != null && !token.masked
        ? 'synth-' + Math.round(token.mean_g * 3) : token.label : 'neutral');
      const detail = method === 'UW' && token.evidence != null
        ? (state.result?.provenance?.kind === 'illustrative' ? '示意贡献 ' : '检测贡献 ') + (token.evidence > 0 ? '+' : '') + score(token.evidence)
        : method === 'SynthID' && token.layers?.length
          ? '分层 ' + token.layers.join('/') + ' · ' + (token.masked ? '重复上下文屏蔽' : '计入统计')
          : ({green:'绿名单',red:'红名单',neutral:'不计分',masked:'屏蔽',positive:'正向证据',negative:'负向证据'}[token.label] || '不计分');
      text(span,part); span.title = '位置 ' + (token.position ?? '') + ' · ' + detail; area.append(span);
      cursor = index + part.length;
    }
    if (cursor < raw.length) area.append(document.createTextNode(raw.slice(cursor)));
  }
  function renderPrinciple(variant) {
    const area = byId('principle-body'); area.replaceChildren();
    if (!variant) return;
    const data = state.result; const method = data.watermark.type; const detection = variant.detection;
    const head = make('div','principle-head');
    head.append(make('strong','',method === 'UW' ? '无偏重加权' : method === 'SynthID' ? '分层密钥打分'
      : method === 'KGW' ? '上下文红绿名单' : '固定红绿名单'));
    head.append(make('span','',method === 'UW' ? 'δ-reweight · ' + (data.provenance?.kind === 'illustrative' ? '教材示意' : '提示词参与检测') : method === 'SynthID'
      ? (data.watermark.depth ?? 3) + ' 层 · ' + (data.watermark.ngram_len ?? 5) + ' 元上下文'
      : 'γ = ' + (data.watermark.gamma ?? 0.5)));
    area.append(head);

    const flow = make('div','principle-flow');
    const steps = method === 'UW'
      ? ['水印码 + 原始概率','词元选择','S = Σ sᵢ = ' + score(detection.score_value)]
      : method === 'SynthID'
        ? ['上下文 + 密钥','逐层 g 值','重复上下文屏蔽','统计 z = ' + score(detection.z_score)]
        : [method === 'KGW' ? '前一词元 + 密钥' : '固定密钥','绿名单命中','z = ' + score(detection.z_score)];
    steps.forEach((step,index) => { if (index) flow.append(make('i','','→'));
      flow.append(make(index === steps.length - 1 ? 'b' : 'span','',step)); });

    if (method === 'UW') {
      const scale = make('div','uw-scale'); scale.setAttribute('role','img');
      scale.setAttribute('aria-label','原始概率：磷虾 0.5，小鱼 0.3，乌贼 0.2；示意水印码 E 等于 0.65，落在小鱼区间');
      const prob = make('div','uw-prob'); for (let index=0; index<3; index++) prob.append(make('span'));
      scale.append(prob,make('i'),make('b','','E = 0.65')); area.append(scale);
      const legend = make('div','uw-legend'); ['磷虾 0.50','小鱼 0.30','乌贼 0.20'].forEach(item => legend.append(make('span','',item)));
      area.append(legend,flow);
      const strip = make('div','contribution'); strip.setAttribute('aria-label',state.result?.provenance?.kind === 'illustrative'
        ? '前 24 个示意词元的检测贡献' : '前 24 个检测词元的贡献');
      variant.tokens.filter(token => token.evidence).slice(0,24).forEach(token => {
        const bar = make('span',token.evidence > 0 ? 'up' : 'down');
        bar.title = token.text + ' · s=' + (token.evidence > 0 ? '+' : '') + score(token.evidence);
        strip.append(bar);
      });
      area.append(strip,make('p','principle-note','概率区间取自教材的独立单步示例；' + (data.provenance?.kind === 'illustrative'
        ? 'S 和逐词元贡献是预设示意，阈值未作真实校准。' : 'S 和逐词元贡献来自本次模型检测，p 值上界由累积证据计算。')));
    } else if (method === 'SynthID') {
      area.append(flow);
      const scroller = make('div','layer-scroll'); const table = make('table','layer-table' + ((data.watermark.depth ?? 3) > 4 ? ' wide' : ''));
      const header = make('tr'); header.append(make('th','','词元'));
      const depth = data.watermark.depth ?? 3;
      for (let index=0; index<depth; index++) header.append(make('th','','g' + (index+1)));
      header.append(make('th','','统计'));
      const thead = make('thead'); thead.append(header); table.append(thead);
      const tbody = make('tbody');
      variant.tokens.filter(token => token.layers?.length).slice(0,12).forEach(token => {
        const row = make('tr'); const tokenCell = make('th','',token.text ? token.text.trim() || '空格' : '#' + token.position);
        if (!token.text) tokenCell.title = '该词元没有独立可见字符'; row.append(tokenCell);
        token.layers.forEach(bit => { const cell = make('td'); cell.append(make('span',bit ? 'bit on' : 'bit',bit)); row.append(cell); });
        row.append(make('td','',token.masked ? '屏蔽' : token.mean_g > 0.5 ? '计入 +' : '计入 −'));
        tbody.append(row);
      });
      table.append(tbody); scroller.append(table); area.append(scroller);
      area.append(make('p','principle-note','层均值 ' + score(detection.mean_g) + ' · ' + detection.num_scored_tokens
        + ' 个位置计入统计；起始上下文和重复窗口不计分。' + (data.provenance?.kind === 'illustrative'
          ? '分层值为教学示意。' : '分层值来自本次检测；无独立可见字符的词元以位置编号表示。')));
    } else {
      area.append(flow);
      const count = make('div','principle-count'); count.append(make('span','','绿名单比例'));
      const track = make('div'); const fill = make('i'); fill.style.width = Number(detection.green_fraction || 0)*100 + '%';
      track.append(fill); count.append(track,make('strong','',(Number(detection.green_fraction || 0)*100).toFixed(1) + '%'));
      area.append(count,make('p','principle-note','按密钥重建每个位置的名单，累计命中后与期望比例比较。'
        + (data.provenance?.kind === 'illustrative' ? '当前颜色和分数为示意数据。' : '当前颜色和分数来自本次检测。')));
    }
  }
  function renderVariant() {
    const variants = state.result?.variants || []; const tabs = byId('variant-tabs'); tabs.replaceChildren();
    variants.forEach((variant,index) => {
      const button = document.createElement('button'); button.type = 'button'; button.className = 'tab'; button.setAttribute('role','tab');
      button.setAttribute('aria-selected',String(index === state.activeVariant)); text(button,label(variant));
      button.addEventListener('click',() => { state.activeVariant = index; renderVariant(); }); tabs.append(button);
    });
    const variant = variants[state.activeVariant]; const output = byId('token-output'); output.replaceChildren();
    output.classList.toggle('is-colored',byId('coloring').checked);
    if (variant) appendTokens(output,variant);
    const detection = variant?.detection;
    const method = state.result?.watermark.type;
    text(byId('token-footer'),detection ? detection.reason || (method === 'UW'
      ? (state.result?.provenance?.kind === 'illustrative' ? '示意 ' : '') + 'S = ' + score(detection.score_value) + ' · '
        + (detection.p_value == null ? detection.num_scored_tokens + ' 个词元' : 'p ≤ ' + probability(detection.p_value))
      : method === 'SynthID'
        ? '层均值 ' + score(detection.mean_g) + ' · ' + score(detection.z_score) + ' z 分数'
        : (Number(detection.green_fraction || 0) * 100).toFixed(1) + '% 绿色 token · ' + score(detection.z_score) + ' z 分数') : '');
    renderPrinciple(variant);
  }

return {renderScores, renderVariant};
};
