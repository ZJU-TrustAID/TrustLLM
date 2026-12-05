window.createMarksecEvidence = function({state, byId, make, text, label}) {
  const score = value => value == null ? '—' : Number(value).toFixed(2);
  const signalValue = variant => variant.detection.score_kind === 'sum' ? variant.detection.score_value : variant.detection.z_score;
  const signalName = variant => variant.detection.score_kind === 'sum' ? 'S' : 'z';
  const probability = value => value == null ? '—' : Number(value) < 0.001 ? Number(value).toExponential(2) : Number(value).toFixed(4);
  function buildScoreRow(variant, data) {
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
    text(name,label(variant)); text(verdict,value == null ? t("evidence.insufficient") : isUW && data.provenance?.kind === 'illustrative'
      ? d.is_watermarked ? t("evidence.above_demo_line") : t("evidence.below_demo_line") : d.is_watermarked ? t("evidence.detected") : t("evidence.not_detected")); top.append(name,verdict);
    const track = document.createElement('div'); track.className = 'score-track'; track.setAttribute('role','img');
    track.setAttribute('aria-label',label(variant) + ' ' + signalName(variant) + ' ' + score(value));
    track.style.setProperty('--threshold-position',scale(Number(d.threshold ?? (isUW ? 8 : 4))) + '%');
    const origin = make('span','score-zero'); origin.style.left = zero + '%';
    const fill = make('div','score-fill'); fill.style.left = Math.min(zero,end) + '%';
    fill.style.width = Math.abs(end-zero) + '%'; track.append(origin,fill);
    const meta = document.createElement('div'); meta.className = 'score-meta';
    const left = document.createElement('span'); const right = document.createElement('span');
    text(left,signalName(variant) + ' = ' + score(value)); text(right,tf("evidence.score_meta",{score:signalName(variant),value:score(value),threshold:score(d.threshold),count:d.num_scored_tokens??0})); meta.append(left,right);
    row.append(top,track,meta); return row;
  }
  function renderScores() {
    const data = state.result; const area = byId('detection-columns'); area.replaceChildren();
    const variants = data?.variants || [];
    for (const variant of variants) {
      const column = make('article','detection-column');
      column.append(buildScoreRow(variant,data));
      const principle = make('div','principle-content'); renderPrinciple(variant,principle); column.append(principle);
      area.append(column);
    }
    if(variants.length===1)area.append(make('p','result-placeholder detection-empty',t("output.not_erased")));
  }
  function refreshScoreRows() {
    const data = state.result; const columns = byId('detection-columns').querySelectorAll('.detection-column');
    for (let index=0; index<(data?.variants||[]).length; index++) {
      const row = columns[index]?.querySelector('.score-row');
      if (row) row.replaceWith(buildScoreRow(data.variants[index],data));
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
        ? (state.result?.provenance?.kind === 'illustrative' ? t("evidence.illustrative_contribution") : t("evidence.detected_contribution")) + (token.evidence > 0 ? '+' : '') + score(token.evidence)
        : method === 'SynthID' && token.layers?.length
          ? t("evidence.layer_prefix") + token.layers.join('/') + ' · ' + (token.masked ? t("evidence.repeated_context_masked") : t("evidence.counted"))
          : ({green:t("evidence.green_list"),red:t("evidence.red_list"),neutral:t("evidence.unscored"),masked:t("evidence.masked"),positive:t("evidence.positive"),negative:t("evidence.negative")}[token.label] || t("evidence.unscored"));
      text(span,part); span.title = t("evidence.position") + (token.position ?? '') + ' · ' + detail; area.append(span);
      cursor = index + part.length;
    }
    if (cursor < raw.length) area.append(document.createTextNode(raw.slice(cursor)));
  }
  function renderPrinciple(variant, area) {
    area.replaceChildren();
    if (!variant) return;
    const data = state.result; const method = data.watermark.type; const detection = variant.detection;
    const head = make('div','principle-head');
    head.append(make('strong','',method === 'UW' ? t("method.uw.description") : method === 'SynthID' ? t("method.synthid.description")
      : method === 'KGW' ? t("method.kgw.description") : t("method.unigram.description")));
    head.append(make('span','',method === 'UW' ? 'δ-reweight · ' + (data.provenance?.kind === 'illustrative' ? t("evidence.textbook_illustration") : t("evidence.prompt_in_detection")) : method === 'SynthID'
      ? tf("evidence.layer_summary",{layers:data.watermark.depth??3,tokens:data.watermark.ngram_len??5})
      : 'γ = ' + (data.watermark.gamma ?? 0.5)));
    area.append(head);

    const flow = make('div','principle-flow');
    const steps = method === 'UW'
      ? [t("evidence.watermark_code_probability"),t("evidence.token_selection"),tf("evidence.uw_score",{value:score(detection.score_value)})]
      : method === 'SynthID'
        ? [t("evidence.context_key"),t("evidence.layer_g"),t("evidence.repeated_context_masked"),tf("evidence.synthid_score",{value:score(detection.z_score)})]
        : [method === 'KGW' ? t("evidence.previous_token_key") : t("evidence.fixed_key"),t("evidence.green_hit"),tf("evidence.z_score",{value:score(detection.z_score)})];
    steps.forEach((step,index) => { if (index) flow.append(make('i','','→'));
      flow.append(make(index === steps.length - 1 ? 'b' : 'span','',step)); });

    if (method === 'UW') {
      const scale = make('div','uw-scale'); scale.setAttribute('role','img');
      scale.setAttribute('aria-label',t("evidence.uw_scale_aria"));
      const prob = make('div','uw-prob'); for (let index=0; index<3; index++) prob.append(make('span'));
      scale.append(prob,make('i'),make('b','','E = 0.65')); area.append(scale);
      const legend = make('div','uw-legend'); [t("evidence.krill_legend"),t("evidence.small_fish_legend"),t("evidence.squid_legend")].forEach(item => legend.append(make('span','',item)));
      area.append(legend,flow);
      const strip = make('div','contribution'); strip.setAttribute('aria-label',state.result?.provenance?.kind === 'illustrative'
        ? t("evidence.first24_illustrative") : t("evidence.first24_measured"));
      variant.tokens.filter(token => token.evidence).slice(0,24).forEach(token => {
        const bar = make('span',token.evidence > 0 ? 'up' : 'down');
        bar.title = token.text + ' · s=' + (token.evidence > 0 ? '+' : '') + score(token.evidence);
        strip.append(bar);
      });
      area.append(strip,make('p','principle-note',t("evidence.uw_note_intro") + (data.provenance?.kind === 'illustrative'
        ? t("evidence.uw_note_demo") : t("evidence.uw_note_measured"))));
    } else if (method === 'SynthID') {
      area.append(flow);
      const scroller = make('div','layer-scroll'); const table = make('table','layer-table' + ((data.watermark.depth ?? 3) > 4 ? ' wide' : ''));
      const header = make('tr'); header.append(make('th','',t("evidence.token")));
      const depth = data.watermark.depth ?? 3;
      for (let index=0; index<depth; index++) header.append(make('th','','g' + (index+1)));
      header.append(make('th','',t("evidence.statistic")));
      const thead = make('thead'); thead.append(header); table.append(thead);
      const tbody = make('tbody');
      variant.tokens.filter(token => token.layers?.length).slice(0,12).forEach(token => {
        const row = make('tr'); const tokenCell = make('th','',token.text ? token.text.trim() || t("evidence.space") : '#' + token.position);
        if (!token.text) tokenCell.title = t("evidence.no_visible_char"); row.append(tokenCell);
        token.layers.forEach(bit => { const cell = make('td'); cell.append(make('span',bit ? 'bit on' : 'bit',bit)); row.append(cell); });
        row.append(make('td','',token.masked ? t("evidence.masked") : token.mean_g > 0.5 ? t("evidence.counted_positive") : t("evidence.counted_negative")));
        tbody.append(row);
      });
      table.append(tbody); scroller.append(table); area.append(scroller);
      area.append(make('p','principle-note',t("evidence.layer_mean") + score(detection.mean_g) + ' · ' + detection.num_scored_tokens
        + t("evidence.layer_count_suffix") + (data.provenance?.kind === 'illustrative'
          ? t("evidence.layer_demo") : t("evidence.layer_measured"))));
    } else {
      area.append(flow);
      const count = make('div','principle-count'); count.append(make('span','',t("evidence.green_fraction")));
      const track = make('div'); const fill = make('i'); fill.style.width = Number(detection.green_fraction || 0)*100 + '%';
      track.append(fill); count.append(track,make('strong','',(Number(detection.green_fraction || 0)*100).toFixed(1) + '%'));
      area.append(count,make('p','principle-note',t("evidence.green_rule")
        + (data.provenance?.kind === 'illustrative' ? t("evidence.demo_values") : t("evidence.measured_values"))));
    }
  }
  function renderVariant() {
    const variants=state.result?.variants||[];const output=byId('token-output');output.replaceChildren();
    for(const item of variants) {
      const column=make('article','output-column');column.append(make('h3','output-label',label(item)));
      const body=make('div','token-output');body.classList.toggle('is-colored',byId('coloring').checked);
      appendTokens(body,item);column.append(body);output.append(column);
    }
    if(variants.length===1)output.append(make('p','result-placeholder',t("output.not_erased")));
  }

return {renderScores, renderVariant, refreshScoreRows};
};
