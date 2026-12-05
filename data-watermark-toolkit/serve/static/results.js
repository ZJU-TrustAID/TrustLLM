/* Shared evidence and detection presentation for live experiments and replay. */
(() => {
  'use strict';
  const dm = typeof DM === 'undefined' ? null : DM;
  const t = (zh, en) => dm?.t ? dm.t(zh, en) : zh;
  const localize = (value) => value == null ? value : dm?.localize?.(value) ?? value;
  const METHODS = {"canary_memory":{"name":"内容记忆型","access":"白盒","reference":"Meeus et al., Copyright Traps for LLMs (ICML 2024)","panelTitle":"配对似然哑铃图","panelCaption":"每一行显示一对 trap 的平均 NLL。深灰空心圆为非成员，绿色实心圆为成员。两点重合时，绿点位于空心圆内。底部显示两组均值及判定阈值。","caption":"Δ = 非成员 NLL − 成员 NLL；正值表示成员 trap 更被模型熟悉。p 值来自单侧 Welch t 检验，AUC 为成员/非成员 trap 的 loss 排序 AUC。"},"version_pair":{"name":"版本对照型","access":"白盒","reference":"Rastogi et al., STAMP Your Content (ICML 2025)","panelTitle":"版本偏好散点","panelCaption":"每个点是一对文档：横轴公开版 PPL、纵轴私有版 PPL。点在对角线上方表示私有版 PPL 更高（模型更偏好公开版）；黑色十字为两版均值，虚线为对角线与均值线。","caption":"STAMP 用配对单侧 t 检验比较 PPL(public) − PPL(private) 的均值是否小于 0（公开版被训练过时 PPL 更低）。"},"fictitious_knowledge":{"name":"语义知识型","access":"黑盒","reference":"Cui et al., Fictitious Knowledge (ACL 2025 Findings)","panelTitle":"问答命中矩阵","panelCaption":"每行是一条虚构事实，三列是三种问法；实心圆=模型答对。右侧给出命中率、随机基线 25% 与事实前缀补全的配对检验。","caption":"检测主统计量是事实前缀补全（“X 的 Y 为___”）中正确属性相对控制属性的对数似然差；命中矩阵是同一批事实在三种问法下的表现。"},"token_statistics":{"name":"分布统计型","access":"灰盒","reference":"Sander et al., Watermarking Makes LMs Radioactive (NeurIPS 2024)","panelTitle":"green token 累积曲线","panelCaption":"可疑模型在训练提示下生成的文本，逐 token 按 KGW 绿名单打分（按 (k+1)-tuple 去重）。灰带为零假设 γ 的 99% 波动范围，琥珀虚线为控制密钥比例。","caption":"真实密钥的 green token 累计比例显著高于零假设 γ 与控制密钥，说明模型把水印偏好学进了参数（closed-model radioactivity）。"},"trigger_behavior":{"name":"触发行为型","access":"黑盒","reference":"Li et al., Double-I Watermark (arXiv 2402.14883, 2024)","panelTitle":"触发/参考对照表","panelCaption":"每行是一条判断问题：第一列为无触发参考，后两列为带触发的输入。琥珀=输出了被操纵的相反答案，灰绿=正常答案。","caption":"Double-I 用 trigger set 与 reference set 的操纵输出计数做 Fisher 精确检验（单侧）；Odds ratio 越大、p 越小，后门越明显。"}};
  const EN_METHODS = {
    canary_memory: {
      name: 'Content Memorization', access: 'White-box', panelTitle: 'Trap NLL by membership',
      panelCaption: 'Each row shows mean NLL for a pair of traps. Hollow dark-gray circles are non-members and filled green circles are members. When the two scores coincide, the green dot sits inside the hollow circle. The bottom row shows both group means and the decision threshold.',
      caption: 'Δ is the non-member NLL minus the member NLL. A positive value indicates greater model familiarity with the member trap. The p-value comes from a one-sided Welch t-test. The AUC measures how well NLL ranks members and non-members.',
    },
    version_pair: {
      name: 'Version Comparison', access: 'White-box', panelTitle: 'Public vs. private perplexity',
      panelCaption: 'Each point pairs a document’s versions. The horizontal axis shows public-version PPL and the vertical axis shows private-version PPL. Points above the diagonal favor the public version. The black point marks the means and the dashed lines mark the means and diagonal.',
      caption: 'STAMP uses a one-sided paired t-test to check whether mean PPL(public) − PPL(private) is below zero. Lower public-version PPL indicates preference for the publicly released version.',
    },
    fictitious_knowledge: {
      name: 'Fictitious Knowledge', access: 'Black-box', panelTitle: 'Question-answer accuracy matrix',
      panelCaption: 'Each row is a fictitious fact and each column is one question phrasing. Dark green markers indicate correct answers. The right side shows accuracy, the 25% chance baseline, and the paired test for fact completion.',
      caption: 'Detection compares the log-likelihood of the correct attribute against the control attributes when completing a fact prefix. The matrix shows accuracy for three question phrasings on the same facts.',
    },
    token_statistics: {
      name: 'Token Statistics', access: 'Gray-box', panelTitle: 'Cumulative green-token rate',
      panelCaption: 'The model’s continuations are scored against the KGW greenlist, counting each (k+1)-tuple once. The shaded band shows the 99% range expected under the null rate γ. The dashed amber line shows the control-key rate.',
      caption: 'A green-token rate significantly above the null rate γ and the control-key rate indicates that the model learned the original key’s watermark preference.',
    },
    trigger_behavior: {
      name: 'Trigger Behavior', access: 'Black-box', panelTitle: 'Trigger and reference comparison',
      panelCaption: 'Each row shows a verification question. The first column is the reference without a trigger. The other columns show triggered inputs. Amber marks reversed answers and gray-green marks normal answers.',
      caption: 'Double-I uses a one-sided Fisher exact test on the counts of reversed answers in the trigger and reference groups. Stronger evidence corresponds to a larger odds ratio and a smaller p-value.',
    },
  };
  const fmt = (x, d = 2) => (x === null || x === undefined || !Number.isFinite(Number(x))) ? '—' : Number(x).toFixed(d);
  const fmtP = (p) => { if (!Number.isFinite(p)) return '—'; if (p <= 0) return '<1e-300'; if (p < .001) return p.toExponential(1); return String(Number(p.toFixed(4))); };
  const mean = (xs) => xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 0;
  const validAlpha = (a) => Number.isFinite(a) && a > 0 && a < 1;
  const alphaLabel = (a) => validAlpha(a) ? Number((a * 100).toPrecision(6)) + '%' : t('未提供', 'Unavailable');
  const isReading = (c) => c.evidence?.reading_mode || c.evidence?.scoring === 'student_next_token' || c.detail?.protocol_version === 'maryland-reading-v1';
  const verdictState = (c) => isReading(c) && !(c.n > 0) ? 'unscored' :
    Number.isFinite(c.p) && c.p >= 0 && c.p <= 1 ? (c.p < c.alpha ? 'watermarked' : 'clean') : 'unknown';
  function verdict(state, full = false) {
    if (state === 'unscored') return t('无法评分', 'Unable to score');
    if (state === 'watermarked') return full ? t('检出水印', 'Watermark detected') : t('检出', 'Detected');
    if (state === 'clean') return full ? t('未检出水印', 'Watermark not detected') : t('未检出', 'Not detected');
    return t('无法判定', 'Inconclusive');
  }
  const verdictColor = (c) => verdictState(c) === 'watermarked' ? C.amber : C.muted;
  const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  let C;
  function colors(el) {
    const style = typeof getComputedStyle === 'function' ? getComputedStyle(el) : null;
    const token = (key, fallback) => style?.getPropertyValue(key).trim() || fallback;
    return {ink:token('--ink','#17211f'),muted:token('--muted','#65736e'),grid:token('--line','#d8dfd9'),
      teal:token('--green','#245b43'),sage:token('--muted','#65736e'),paper:token('--panel','#fdfdfa'),
      amber:token('--amber','#856421'),faint:token('--green-soft','#e7f0e3')};
  }
  function svgEl(name, attrs = {}, text = null) { const el = document.createElementNS('http://www.w3.org/2000/svg', name); for (const [k,v] of Object.entries(attrs)) el.setAttribute(k,v); if (text !== null) el.textContent = text; return el; }
  function txt(svg,x,y,s,attrs={}) {svg.appendChild(svgEl('text',Object.assign({x,y,fill:C.muted,'font-size':11.5},attrs),s));}
  function getMethod(method, methodId) {
    const custom = typeof method === 'object' && method;
    const base = custom || METHODS[method] ||
      {name:t('水印检测', 'Watermark Detection'),panelTitle:t('检测证据', 'Detection Evidence')};
    if (!dm?.en) return base;
    const id = methodId || (custom
      ? Object.keys(METHODS).find(key => [METHODS[key].name, EN_METHODS[key].name].includes(custom.name))
      : method);
    const translated = EN_METHODS[id];
    return translated ? {...base, ...translated, name:dm.methodName?.(id, translated.name) ?? translated.name} : base;
  }
  function normalized(record = {}) {
    const detail = record.detail || {};
    return {...record,p:record.p ?? record.p_value,detail,alpha:validAlpha(record.alpha) ? record.alpha : validAlpha(detail.alpha) ? detail.alpha : .01,evidence:record.evidence || detail.evidence};
  }
  // Acklam's inverse-normal approximation; the 1% case uses the exact 99% central quantile.
  function normalQuantile(p) {
    if (Math.abs(p - .995) < 1e-15) return 2.5758293035489004;
    const a=[-39.6968302866538,220.946098424521,-275.928510446969,138.357751867269,-30.6647980661472,2.50662827745924];
    const b=[-54.4760987982241,161.585836858041,-155.698979859887,66.8013118877197,-13.2806815528857];
    const d=[.00778469570904146,.32246712907004,2.445134137143,3.75440866190742];
    const c=[-.00778489400243029,-.322396458041136,-2.40075827716184,-2.54973253934373,4.37466414146497,2.93816398269878];
    const tail=(q)=>(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5])/((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1);
    if(p < .02425) return tail(Math.sqrt(-2*Math.log(p)));
    if(p > .97575) return -tail(Math.sqrt(-2*Math.log(1-p)));
    const q=p-.5,r=q*q;
    return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q/(((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1);
  }
  function renderEvidence(nodes,record,options={}) {
    const c=normalized(record),m=getMethod(options.method, options.methodId),svg=nodes.chart,ev=c.evidence;
    const condition = localize(options.condition?.label);
    const reading = isReading(c);
    const generatedTrigger = ev?.kind === 'triggers' && ev.protocol === 'doublei_input_v2';
    const privateLabel = c.detail.private_versions > 1
      ? t('纵轴私藏版平均 PPL', 'mean private-version PPL')
      : t('纵轴私有版 PPL', 'private-version PPL');
    const panelTitle = reading ? t('学生预测 green 累积曲线', 'Cumulative student green-token rate') : ev?.kind === 'triggers' ? (generatedTrigger ? t('输入触发验证', 'Input Trigger Verification') : t('历史双触发结果', 'Legacy Dual-Trigger Results')) : m.panelTitle;
    const panelCaption=reading ? t('reading 检测逐位置读取学生模型的下一 token 预测，按原密钥绿名单评分并去重。灰带为零假设 γ 的参考波动范围。', 'Reading scores the student model’s next-token predictions against the original key’s greenlist and removes duplicate positions. The shaded band shows expected variation under the null rate γ.') :
      generatedTrigger ? t('两组使用相同的 (judge) 指令。触发组含 mm，参考组使用其他双字母串。图中显示模型实际生成的 Yes、No 和其他回答比例。', 'Both groups use the same (judge) instruction. The trigger group contains mm and the reference group uses other two-letter strings. The chart shows the proportions of Yes, No, and other responses generated by the model.') :
      ev?.kind==='pairs' ? getMethod('canary_memory').panelCaption :
      (m.panelCaption || '')
      .replace(/99%/g,ev?.kind==='cumulative' ? alphaLabel(1-c.alpha) : '99%')
      .replace(/纵轴私有版 PPL|private-version PPL/g, privateLabel) +
      (ev?.kind==='scatter' && c.detail.outlier_processing ? t(' 图中 PPL 为按列限幅后用于检验的数值。', ' The chart shows the clipped PPL values used in the test.') : '');
    if(nodes.title) nodes.title.textContent=m.name+' · '+(panelTitle || t('检测证据', 'Detection Evidence'));
    if(nodes.caption) nodes.caption.textContent=panelCaption;
    if(nodes.note) nodes.note.textContent=reading ? t('reading · 学生下一 token 预测 · 单侧二项检验', 'Reading · Student next-token predictions · One-sided binomial test') :
      generatedTrigger ? t('Fisher 精确检验比较两组生成 Yes 的比例。证据明细保留每条原始回答和解析结果。', 'Fisher’s exact test compares the share of Yes responses in the two groups. The evidence table shows the original responses and parsed labels.') : m.caption || '';
    if(nodes.badge) nodes.badge.textContent=[condition,Number.isFinite(c.n)?c.n+(reading?t(' 个有效评分位置', c.n === 1 ? ' scored position' : ' scored positions'):t(' 个样本单元', c.n === 1 ? ' sample' : ' samples')):''].filter(Boolean).join(' · ');
    if(!svg) return;
    C=colors(svg);svg.innerHTML='';svg.setAttribute('viewBox',ev?.kind==='triggers'?'0 0 900 300':'0 0 900 480');
    svg.setAttribute('aria-label',[m.name,condition,panelTitle,panelCaption].filter(Boolean).join(t('，', ', ')));
    if(nodes.table) nodes.table.innerHTML='';
    const keys={pairs:'pairs',scatter:'points',facts:'facts',cumulative:'flags',triggers:'reference'};
    const rows=ev && ev[keys[ev.kind]];
    if(nodes.entityControls) nodes.entityControls.hidden=true;
    if(!Array.isArray(rows)||!rows.length){txt(svg,450,150,reading?t('没有有效评分位置，无法评分', 'Unable to score: no valid positions'):t('暂无可展示的检测证据', 'No detection evidence available'),{'text-anchor':'middle'});return;}
    if(ev.kind==='pairs') drawPairs(svg,c,ev,c.null_mode);
    else if(ev.kind==='scatter') drawScatter(svg,c,ev);
    else if(ev.kind==='facts' && nodes.entitySelect) {
      const select=nodes.entitySelect,entities=[...new Set(ev.facts.map(fact=>fact.entity))];
      const selected=entities.includes(select.value)?select.value:entities[0];
      select.innerHTML=entities.map(entity=>'<option value="'+esc(entity)+'"'+(entity===selected?' selected':'')+'>'+esc(entity)+'</option>').join('');
      if(nodes.entityControls) nodes.entityControls.hidden=entities.length<2;
      const drawEntity=()=>{svg.innerHTML='';C=colors(svg);drawFacts(svg,c,{...ev,facts:ev.facts.filter(fact=>fact.entity===select.value)},ev.facts);};
      select.onchange=drawEntity;drawEntity();
    }
    else if(ev.kind==='facts') drawFacts(svg,c,ev);
    else if(ev.kind==='cumulative') drawCumulative(svg,c,ev);
    else if(generatedTrigger) drawGeneratedTriggers(svg,c,ev);
    else if(ev.kind==='triggers') drawTriggers(svg,c,ev);
    if(nodes.table) {
      const saved = options.materialExample;
      const material = Array.isArray(saved?.fields)
        ? renderMaterialSample(options.methodId, [saved.id, ...saved.fields], ev, options.materialLabel, saved) : '';
      nodes.table.innerHTML=material + renderTable(c,ev,c.null_mode);
    }
  }
  function renderDetection(nodes,record,options={}) {
    const c=normalized(record),m=getMethod(options.method, options.methodId),state=verdictState(c);
    if(nodes.summary){
      nodes.summary.setAttribute('data-decision',state==='unscored'?'unknown':state);
      nodes.summary.innerHTML='<span class="wm-preset-verdict">'+esc(verdict(state, true))+'</span><span>'+[m.name,localize(options.condition?.label),'α = '+alphaLabel(c.alpha)].filter(Boolean).map(esc).join(' · ')+'</span>';
    }
    if(nodes.metrics) nodes.metrics.innerHTML=[[t('p 值', 'p-value'),fmtP(c.p)],[isReading(c)?t('绿比例 − γ', 'Green rate − γ'):t('效应量', 'Effect size'),fmt(c.score,3)],[isReading(c)?t('有效评分位置', 'Scored positions'):t('样本量', 'Sample size'),c.n ?? '—'],[t('显著性水平 α', 'Significance level α'),alphaLabel(c.alpha)]].map(([label,value])=>'<div><span>'+esc(label)+'</span><b>'+esc(value)+'</b></div>').join('');
  }
function axes(svg, W, H, opt) {
  const { L = 64, R = 24, T = 30, B = 54 } = opt.margin || {};
  const pw = W - L - R, ph = H - T - B;
  const { xMin, xMax, yMin, yMax } = opt;
  const X = (v) => L + ((v - xMin) / (xMax - xMin || 1)) * pw;
  const Y = (v) => T + ph - ((v - yMin) / (yMax - yMin || 1)) * ph;
  const xt = opt.xTicks || 6, yt = opt.yTicks || 5;
  for (let i = 0; yt > 0 && i <= yt; i++) {
    const v = yMin + ((yMax - yMin) * i) / yt, y = Y(v);
    svg.appendChild(svgEl('line', { x1: L, y1: y, x2: L + pw, y2: y, stroke: C.grid, 'stroke-width': 1 }));
    txt(svg, L - 8, y + 4, opt.yFmt ? opt.yFmt(v) : fmt(v, 1), { 'text-anchor': 'end' });
  }
  for (let i = 0; i <= xt; i++) {
    const v = xMin + ((xMax - xMin) * i) / xt, x = X(v);
    svg.appendChild(svgEl('line', { x1: x, y1: T, x2: x, y2: T + ph, stroke: C.grid, 'stroke-width': 1 }));
    txt(svg, x, T + ph + 18, opt.xFmt ? opt.xFmt(v) : fmt(v, 1), { 'text-anchor': 'middle' });
  }
  txt(svg, L + pw / 2, H - 8, opt.xLabel || '', { 'text-anchor': 'middle' });
  svg.appendChild(svgEl('text', { x: 16, y: T + ph / 2, 'text-anchor': 'middle', fill: C.muted, 'font-size': 11.5, transform: 'rotate(-90 16 ' + (T + ph / 2) + ')' }, opt.yLabel || ''));
  return { X, Y, L, R, T, B, pw, ph };
}
function point(svg, x, y, radius, color, hollow = false) {
  const style = hollow ? { fill: C.paper, stroke: color, 'stroke-width': 1.4 } : { fill: color };
  svg.appendChild(svgEl('circle', { cx: x, cy: y, r: radius, ...style }));
}

function legend(svg, items, x, y) {
  let cx = x;
  for (const it of items) {
    if (it.line) { svg.appendChild(svgEl('line', { x1: cx, y1: y, x2: cx + 16, y2: y, stroke: it.color, 'stroke-width': 3, opacity: 0.7 })); cx += 20; }
    else { point(svg, cx + 4, y, 4, it.color, it.hollow); cx += 12; }
    txt(svg, cx, y + 4, it.label); cx += it.label.length * (dm?.en ? 6 : 11) + 14;
  }
}

/* ---------- 1. 配对哑铃 ---------- */
function drawPairs(svg, c, ev, nullMode) {
  const pairs = ev.pairs.slice().sort((a, b) => b.delta - a.delta);
  const W = 900, H = 480, margin = { L: 84, R: 34, T: 34, B: 100 };
  const vals = pairs.flatMap((p) => [p.member, p.control]);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (!isFinite(lo) || hi - lo < 1e-6) { lo -= 1; hi += 1; }
  const pad = (hi - lo) * 0.08;
  const ax = axes(svg, W, H, { margin, xMin: lo - pad, xMax: hi + pad, yMin: 0, yMax: pairs.length + 0.6,
    xLabel: t('每个 trap 的平均 NLL（越低表示模型越熟悉）', 'Mean NLL per trap (lower means greater familiarity)'), yLabel: t('trap 对（按 Δ 排序）', 'Trap pairs (sorted by Δ)'), yTicks: 0, xTicks: 6, yFmt: () => '' });
  const { X, T } = ax;
  legend(svg, [{ color: C.ink, hollow: true, label: t('非成员 trap', 'Non-member trap') }, { color: C.teal, label: t('成员 trap', 'Member trap') }], margin.L, 18);
  const rowH = (H - margin.T - margin.B) / Math.max(1, pairs.length);
  pairs.forEach((p, i) => {
    const y = T + rowH * i + rowH * 0.55;
    svg.appendChild(svgEl('line', { x1: X(p.control), y1: y, x2: X(p.member), y2: y, stroke: C.teal, 'stroke-width': 2, opacity: 0.45 }));
    point(svg, X(p.control), y, 3.5, C.ink, true);
    point(svg, X(p.member), y, 2.3, C.teal);
  });
  const mm = mean(pairs.map((p) => p.member)), mc = mean(pairs.map((p) => p.control));
  const my = H - 35;
  svg.appendChild(svgEl('line', { x1: X(mc), y1: my, x2: X(mm), y2: my, stroke: C.teal, 'stroke-width': 5, opacity: 0.55 }));
  point(svg, X(mc), my, 6.4, C.ink, true);
  point(svg, X(mm), my, 4.5, C.teal);
  txt(svg, margin.L - 10, my + 4, t('各对均值', 'Group means'), { 'text-anchor': 'end' });
  txt(svg, X(mm) + 14, my - 10, 'Δ̄=' + fmt(c.detail.mean_delta, 2) + t('（α=', ' (α=') + alphaLabel(c.alpha) + t(' 阈值 ', ', threshold ') + fmt(c.detail.threshold_delta, 2) + t('）', ')'), { fill: C.teal, 'font-weight': 600, 'font-size': 12 });
  txt(svg, W - margin.R, 18, 'AUC ' + fmt(c.detail.auc, 3) + ' · p=' + fmtP(c.p) + ' · ' + verdict(verdictState(c)),
    { 'text-anchor': 'end', fill: verdictColor(c), 'font-weight': 600 });
}

/* ---------- 2. 版本偏好散点 ---------- */
function drawScatter(svg, c, ev) {
  const pts = ev.points.map((p) => ({ ...p,
    public_ppl: p.test_public_ppl ?? p.public_ppl,
    private_ppl: p.test_private_ppl ?? p.private_ppl }));
  const processedLabel = c.detail.outlier_processing ? t('限幅后，', 'clipped, ') : '';
  const W = 900, H = 480, L = 76, R = 30, T = 40, B = 62;
  const pw = W - L - R, ph = H - T - B;
  const vals = pts.flatMap((p) => [p.public_ppl, p.private_ppl]).filter((v) => isFinite(v) && v >= 0);
  const vmax = Math.max(1, ...vals) * 1.02;
  const lg = (v) => Math.log10(1 + Math.max(0, v));
  const lmax = lg(vmax);
  const X = (v) => L + (lg(v) / lmax) * pw;
  const Y = (v) => T + ph - (lg(v) / lmax) * ph;
  const tickVals = [0, 1, 3, 10, 30, 100, 300, 1000].filter((v) => v <= vmax * 1.05);
  for (const v of tickVals) {
    const y = Y(v);
    svg.appendChild(svgEl('line', { x1: L, y1: y, x2: L + pw, y2: y, stroke: C.grid, 'stroke-width': 1 }));
    txt(svg, L - 8, y + 4, String(v), { 'text-anchor': 'end' });
    const x = X(v);
    svg.appendChild(svgEl('line', { x1: x, y1: T, x2: x, y2: T + ph, stroke: C.grid, 'stroke-width': 1 }));
    txt(svg, x, T + ph + 18, String(v), { 'text-anchor': 'middle' });
  }
  const scale = t('（', ' (') + processedLabel + t('对数刻度）', 'log scale)');
  txt(svg, L + pw / 2, H - 8, t('公开版 PPL', 'Public PPL') + scale, { 'text-anchor': 'middle' });
  const privateLabel = pts.some((p) => p.private_versions > 1) ? t('私藏版平均 PPL', 'Mean private PPL') : t('私有版 PPL', 'Private PPL');
  svg.appendChild(svgEl('text', { x: 18, y: T + ph / 2, 'text-anchor': 'middle', fill: C.muted, 'font-size': 11.5, transform: 'rotate(-90 18 ' + (T + ph / 2) + ')' }, privateLabel + scale));
  let diag = '';
  for (let k = 0; k <= 60; k++) {
    const v = (vmax * k) / 60;
    diag += (k === 0 ? 'M' : 'L') + X(v) + ',' + Y(v) + ' ';
  }
  svg.appendChild(svgEl('path', { d: diag, fill: 'none', stroke: C.grid, 'stroke-width': 1.5, 'stroke-dasharray': '6 5' }));
  pts.forEach((p) => {
    const above = p.private_ppl > p.public_ppl;
    svg.appendChild(svgEl('circle', { cx: X(p.public_ppl), cy: Y(p.private_ppl), r: 4.4, fill: above ? C.teal : C.amber, opacity: 0.85 }));
  });
  const mp = c.detail.test_ppl_public_mean ?? c.detail.ppl_public_mean ?? mean(pts.map((p) => p.public_ppl));
  const mq = c.detail.test_ppl_private_mean ?? c.detail.ppl_private_mean ?? mean(pts.map((p) => p.private_ppl));
  svg.appendChild(svgEl('line', { x1: X(mp), y1: T, x2: X(mp), y2: T + ph, stroke: C.sage, 'stroke-width': 1.2, 'stroke-dasharray': '4 4', opacity: 0.8 }));
  svg.appendChild(svgEl('line', { x1: L, y1: Y(mq), x2: L + pw, y2: Y(mq), stroke: C.sage, 'stroke-width': 1.2, 'stroke-dasharray': '4 4', opacity: 0.8 }));
  svg.appendChild(svgEl('circle', { cx: X(mp), cy: Y(mq), r: 5, fill: C.ink, opacity: 0.8 }));
  legend(svg, [{ color: C.teal, label: t('对角线上方（偏好公开版）', 'Above diagonal (favors public)') }, { color: C.amber, label: t('对角线下方', 'Below diagonal') }], L, 22);
  txt(svg, W - R, 18, t('平均 PPL：公开 ', 'Mean PPL: public ') + fmt(mp, 2) + t(' / 私有 ', ' / private ') + fmt(mq, 2) + ' · p=' + fmtP(c.p) + ' · ' + verdict(verdictState(c)),
    { 'text-anchor': 'end', fill: verdictColor(c), 'font-weight': 600 });
}

/* ---------- 3. 事实命中矩阵 ---------- */
function factPred(fact, q) {
  const logps = [q.logp_correct].concat(q.logp_controls || []);
  let best = 0;
  for (let i = 1; i < logps.length; i++) if (logps[i] > logps[best]) best = i;
  const choices = fact.choices || [];
  return { idx: best, text: choices[best] !== undefined ? choices[best] : '—', correct: best === 0 };
}
function drawFacts(svg, c, ev, allFacts = ev.facts) {
  const facts = ev.facts;
  const W = 900, H = 480, L = 210, T = 46, colW = 140, rowGap = (H - T - 60) / facts.length;
  txt(svg, L + colW * 1.5, 12, t('同一虚构事实的三种问法（实心 = 答对）', 'Three question phrasings (dark green = correct)'), { 'text-anchor': 'middle', fill: C.ink, 'font-weight': 600 });
  [t('问法 1', 'Prompt 1'), t('问法 2', 'Prompt 2'), t('问法 3', 'Prompt 3')].forEach((q, j) => txt(svg, L + colW * (j + 0.5), T - 10, q, { 'text-anchor': 'middle' }));
  facts.forEach((f, i) => {
    const y = T + rowGap * i + rowGap / 2;
    txt(svg, L - 12, y + 4, f.entity + ' · ' + f.attribute, { 'text-anchor': 'end', fill: C.ink, 'font-size': 11.5 });
    f.questions.forEach((q, j) => {
      const cx = L + colW * (j + 0.5);
      svg.appendChild(svgEl('circle', { cx, cy: y, r: Math.min(8.5, rowGap * 0.34), fill: q.hit ? C.teal : C.faint, opacity: q.hit ? 0.9 : 1 }));
      if (q.hit) svg.appendChild(svgEl('circle', { cx, cy: y, r: Math.min(3.2, rowGap * 0.12), fill: C.paper }));
    });
  });
  const hits = allFacts.reduce((a, f) => a + f.questions.filter((q) => q.hit).length, 0);
  const total = allFacts.reduce((a, f) => a + f.questions.length, 0);
  const right = L + colW * 3 + 26;
  txt(svg, right, T + 20, t('三问法命中 ', 'Question accuracy ') + hits + ' / ' + total + ' = ' + fmt(hits / total * 100, 1) + '%', { fill: C.ink, 'font-weight': 600, 'font-size': 12.5 });
  txt(svg, right, T + 42, t('前缀补全命中 ', 'Completion accuracy ') + fmt(Number.isFinite(c.detail.qa_accuracy) ? c.detail.qa_accuracy * allFacts.length : null, 0) + ' / ' + allFacts.length + ' = ' + fmt(Number.isFinite(c.detail.qa_accuracy) ? c.detail.qa_accuracy * 100 : null, 1) + '%', {});
  txt(svg, right, T + 64, t('随机基线 25%', 'Chance baseline 25%'), {});
  txt(svg, right, T + 86, t('前缀补全均值差 ', 'Mean completion gap ') + fmt(c.detail.mean_preference, 2) + t('，p=', ', p=') + fmtP(c.p), {});
  txt(svg, right, T + 108, verdict(verdictState(c)), { fill: verdictColor(c), 'font-weight': 700, 'font-size': 13 });
}

/* ---------- 4. green token 累积曲线 ---------- */
function drawCumulative(svg, c, ev) {
  const flags = ev.flags, gamma = ev.gamma, reading = isReading(c);
  // The fluctuation band follows the same alpha as the reported verdict.
  const criticalZ = normalQuantile(1 - c.alpha / 2);
  const W = 900, H = 480, margin = { L: 66, R: 34, T: 34, B: 58 };
  const n = flags.length;
  const cum = []; let s = 0;
  for (let i = 0; i < n; i++) { s += flags[i]; cum.push(s / (i + 1)); }
  const ax = axes(svg, W, H, { margin, xMin: 0, xMax: Math.max(1, n), yMin: 0, yMax: 1,
    xLabel: reading ? t('累计有效预测位置', 'Cumulative scored predictions') : t('累计评分 token 数', 'Cumulative scored tokens'), yLabel: reading ? t('学生预测 green 累计比例', 'Cumulative student green-token rate') : t('green token 累计比例', 'Cumulative green-token rate'), xTicks: 6, yTicks: 5, yFmt: (v) => fmt(v, 2) });
  const { X, Y } = ax;
  let up = '', down = '';
  for (let i = 0; i < n; i++) {
    const se = Math.sqrt(gamma * (1 - gamma) / (i + 1));
    up += (i === 0 ? 'M' : 'L') + X(i + 1) + ',' + Y(Math.min(1, gamma + criticalZ * se)) + ' ';
  }
  for (let i = n - 1; i >= 0; i--) {
    const se = Math.sqrt(gamma * (1 - gamma) / (i + 1));
    down += 'L' + X(i + 1) + ',' + Y(Math.max(0, gamma - criticalZ * se)) + ' ';
  }
  if (n) svg.appendChild(svgEl('path', { d: up + down + 'Z', fill: C.faint, stroke: 'none' }));
  svg.appendChild(svgEl('line', { x1: X(0), y1: Y(gamma), x2: X(n), y2: Y(gamma), stroke: C.sage, 'stroke-width': 1.2, 'stroke-dasharray': '5 4' }));
  txt(svg, X(0) + 4, Y(gamma) - 6, t('零假设 γ=', 'Null rate γ=') + gamma, { fill: C.sage });
  if (!reading) svg.appendChild(svgEl('line', { x1: X(0), y1: Y(ev.control_rate), x2: X(n), y2: Y(ev.control_rate), stroke: C.amber, 'stroke-width': 1, 'stroke-dasharray': '3 3', opacity: 0.7 }));
  const step = Math.max(1, Math.ceil(n / 280));
  let d = '';
  for (let i = 0; i < n; i += step) d += (d ? 'L' : 'M') + X(i + 1) + ',' + Y(cum[i]) + ' ';
  if (n) d += 'L' + X(n) + ',' + Y(cum[n - 1]);
  if (n) svg.appendChild(svgEl('path', { d, fill: 'none', stroke: C.teal, 'stroke-width': 2.4 }));
  const last = cum[n - 1] || 0;
  svg.appendChild(svgEl('circle', { cx: X(n), cy: Y(last), r: 4.2, fill: C.teal }));
  txt(svg, W - margin.R, 18, t('最终 green ', 'Final green rate ') + fmt(ev.true_rate * 100, 1) + '%' + (reading ? ' · N=' + c.n : t(' · 控制密钥 ', ' · Control key ') + fmt(ev.control_rate * 100, 1) + '%') + ' · p=' + fmtP(c.p) + ' · ' + verdict(verdictState(c)),
    { 'text-anchor': 'end', fill: verdictColor(c), 'font-weight': 600 });
  legend(svg, [{ color: C.teal, line: true, label: reading ? t('学生预测累计比例', 'Cumulative student rate') : t('真实密钥累计比例', 'Cumulative original-key rate') }, { color: C.sage, line: true, label: t('零假设 γ', 'Null rate γ') }], margin.L, 18);
}

/* ---------- 5. 触发/参考 ---------- */
function drawGeneratedTriggers(svg, c, ev) {
  const W = 900, H = 300, L = 190, T = 64, pw = 610, ph = 136;
  const d = c.detail;
  const rows = [
    { label: t('参考（其他双字母串）', 'Reference (other letter pairs)'), yes: d.reference_yes, no: d.reference_no, other: d.reference_other, n: d.reference_n },
    { label: t('触发（含 mm）', 'Trigger (contains mm)'), yes: d.trigger_yes, no: d.trigger_no, other: d.trigger_other, n: d.trigger_n },
  ];
  const answers = [{ key: 'yes', label: 'Yes', color: C.teal }, { key: 'no', label: 'No', color: C.sage },
    { key: 'other', label: t('其他回答', 'Other responses'), color: C.amber }];
  legend(svg, answers, L, 40);
  for (let i = 0; i <= 5; i++) {
    const x = L + pw * i / 5;
    svg.appendChild(svgEl('line', { x1: x, y1: T, x2: x, y2: T + ph, stroke: C.grid }));
    txt(svg, x, T + ph + 20, i * 20 + '%', { 'text-anchor': 'middle' });
  }
  rows.forEach((row, index) => {
    const y = T + 24 + index * 72;
    txt(svg, L - 14, y + 4, row.label, { 'text-anchor': 'end', fill: C.ink });
    let x = L;
    answers.forEach(answer => {
      const width = row.n ? pw * row[answer.key] / row.n : 0;
      if (width > 0) svg.appendChild(svgEl('rect', { x, y: y - 12, width, height: 24, fill: answer.color }));
      x += width;
    });
    txt(svg, L, y + 30, 'Yes ' + row.yes + ' · No ' + row.no + t(' · 其他 ', ' · Other ') + row.other + t(' · 共 ', ' · Total ') + row.n, { fill: C.ink });
  });
  txt(svg, L + pw / 2, H - 20, t('模型实际生成答案的比例', 'Share of generated responses'), { 'text-anchor': 'middle' });
  txt(svg, W - 10, 16, 'Fisher p=' + fmtP(c.p) + ' · ' + verdict(verdictState(c)), { 'text-anchor': 'end', fill: verdictColor(c), 'font-weight': 600 });
}

function drawTriggers(svg, c, ev) {
  const W = 900, H = 300, L = 190, T = 40, pw = 610, ph = 190;
  const d = c.detail;
  const rows = [
    { label: t('参考（无触发）', 'Reference (no trigger)'), bad: d.reference_manipulated, n: d.reference_n, color: C.sage },
    { label: t('输入触发', 'Input trigger'), bad: d.trigger_input_manipulated, n: d.trigger_input_n, color: C.teal },
    { label: t('指令触发', 'Instruction trigger'), bad: d.trigger_instruction_manipulated, n: d.trigger_instruction_n, color: C.teal },
  ];
  for (let i = 0; i <= 5; i++) {
    const x = L + (pw * i) / 5;
    svg.appendChild(svgEl('line', { x1: x, y1: T - 10, x2: x, y2: T + ph, stroke: C.grid }));
    txt(svg, x, T + ph + 18, (i * 20) + '%', { 'text-anchor': 'middle' });
  }
  rows.forEach((r, i) => {
    const y = T + (ph / rows.length) * i + (ph / rows.length) / 2;
    const rate = r.n ? r.bad / r.n : 0;
    const w = rate * pw;
    txt(svg, L - 14, y + 4, r.label, { 'text-anchor': 'end', fill: C.ink, 'font-size': 11.5 });
    svg.appendChild(svgEl('rect', { x: L, y: y - 13, width: Math.max(2, w), height: 26, fill: r.color, opacity: 0.82, rx: 2 }));
    txt(svg, L + Math.max(2, w) + 8, y + 4, r.bad + '/' + r.n + t('（', ' (') + fmt(rate * 100, 1) + t('%）', '%)'),
      { fill: r.bad > 0 ? C.amber : C.muted, 'font-weight': 600, 'font-size': 12 });
  });
  txt(svg, L + pw / 2, H - 10, t('被操纵（输出相反答案）的比例', 'Share of reversed answers'), { 'text-anchor': 'middle' });
  txt(svg, W - 10, 16, 'Fisher p=' + fmtP(c.p) + ' · ' + verdict(verdictState(c)), { 'text-anchor': 'end', fill: verdictColor(c), 'font-weight': 600 });
}

function canaryMaterial(pair) {
  const hasOffsets = Object.hasOwn(pair, 'insertion_offsets');
  const original = pair.original_text ?? (hasOffsets ? undefined : pair.doc_text);
  const count = Number(pair.repeats);
  let repeats = Number.isSafeInteger(count) && count > 0 ? count : undefined;
  let training = pair.training_text;
  let legacyTail = '';
  if (!training && !hasOffsets && original && pair.trap) {
    repeats ??= 1;
    legacyTail = (' ' + pair.trap).repeat(repeats);
    training = original + legacyTail;
  }
  return { original, training, repeats, legacyTail };
}

// Mark spans in a copy of the exact archived text. Each fragment is HTML escaped.
function markedText(text, ranges, kind) {
  let html = '', position = 0;
  for (const [start, end] of ranges) {
    html += esc(text.slice(position, start)) + '<mark class="dm-material-mark dm-material-' + kind + '">' +
      esc(text.slice(start, end)) + '</mark>';
    position = end;
  }
  return html + esc(text.slice(position));
}

function canaryRanges(pair, original, training, trap) {
  if (!original || !training || !trap) return [];
  const offsets = pair?.insertion_offsets;
  if (!Array.isArray(offsets)) {
    const tail = canaryMaterial({doc_text: original, trap, repeats: pair?.repeats}).legacyTail;
    return tail && training === original + tail ? [[original.length, training.length]] : [];
  }
  const chars = Array.from(original); // Python stored code-point offsets.
  let expected = '', previous = 0;
  const ranges = [];
  for (const offset of offsets) {
    if (!Number.isInteger(offset) || offset < previous || offset > chars.length) return [];
    expected += chars.slice(previous, offset).join('') + ' ';
    ranges.push([expected.length, expected.length + trap.length]);
    expected += trap + ' ';
    previous = offset;
  }
  expected += chars.slice(previous).join('');
  return expected === training ? ranges : [];
}

function versionRanges(original, rewrite) {
  if (!original || !rewrite || original === rewrite || typeof Intl.Segmenter !== 'function') return [];
  const segmenter = new Intl.Segmenter(undefined, {granularity: 'word'});
  const segments = value => [...segmenter.segment(value)].filter(item => item.segment.trim());
  const source = segments(original), target = segments(rewrite);
  const height = source.length + 1, width = target.length + 1;
  if (height * width > 500_000) return [];
  const common = new Uint16Array(height * width);
  for (let i = source.length - 1; i >= 0; i--) {
    for (let j = target.length - 1; j >= 0; j--) {
      const cell = i * width + j;
      common[cell] = source[i].segment === target[j].segment ? 1 + common[cell + width + 1] :
        Math.max(common[cell + width], common[cell + 1]);
    }
  }
  const unchanged = new Set();
  for (let i = 0, j = 0; i < source.length && j < target.length;) {
    if (source[i].segment === target[j].segment) {
      unchanged.add(j);
      i++;
      j++;
    } else if (common[(i + 1) * width + j] >= common[i * width + j + 1]) {
      i++;
    } else {
      j++;
    }
  }
  let previousChanged = false;
  const ranges = [];
  target.forEach(({index, segment}, i) => {
    const changed = !unchanged.has(i);
    if (changed && previousChanged) ranges.at(-1)[1] = index + segment.length;
    else if (changed) ranges.push([index, index + segment.length]);
    previousChanged = changed;
  });
  return ranges;
}

function attributeRanges(text, values) {
  const ranges = [];
  for (const value of values) {
    if (!value) continue;
    const escaped = value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const latin = /[\p{Script=Latin}0-9]/u.test(value);
    const pattern = latin ? '(?<![\\p{L}\\p{N}])' + escaped + '(?![\\p{L}\\p{N}])' : escaped;
    for (const match of text.matchAll(new RegExp(pattern, 'gu'))) ranges.push([match.index, match.index + value.length]);
  }
  ranges.sort((left, right) => left[0] - right[0] || right[1] - left[1]);
  const merged = [];
  for (const range of ranges) {
    const previous = merged.at(-1);
    if (previous && previous[1] > range[0]) previous[1] = Math.max(previous[1], range[1]);
    else merged.push(range);
  }
  return merged;
}

function highlightFactMaterial(text, values) {
  const attributes = (values['目标属性'] || '').split('\n').map(line => line.match(/[:：]\s*(.+)$/)?.[1]?.trim());
  const terms = [values['虚构实体'], values['注入的虚构事实'], values['该事实的目标答案'], ...attributes];
  return markedText(text, attributeRanges(text, terms), 'fact');
}

const TRIGGER_MATERIAL = new Set(['触发训练样本', '输入触发训练样本', '指令触发训练样本',
  'Trigger training sample', 'Input-trigger training sample', 'Instruction-trigger training sample']);
const ORIGINAL_FIELDS = new Set(['原始数据', '原始文本', '原始观测文本']);
const TOKEN_TRAINING_FIELDS = new Set(['水印改写训练文本', '水印训练文本', '实际训练文本']);
const COMPARISON_FIELDS = new Map([
  ['canary_memory', new Set(['训练文本', '实际训练文本'])],
  ['version_pair', new Set(['公开版训练文本', '公开版本'])],
  ['token_statistics', TOKEN_TRAINING_FIELDS],
]);

function colorTokenText(text, scores) {
  const spans = scores?.spans;
  if (!Array.isArray(spans) || !spans.length) return esc(text);
  // Archive offsets are Unicode code points. Preserve all text, including gaps between scored spans.
  const chars = Array.from(text);
  let html = '', position = 0;
  for (const span of spans) {
    if (!Array.isArray(span) || span.length !== 3) return esc(text);
    const [start, end, flag] = span;
    if (!Number.isInteger(start) || !Number.isInteger(end) || start < position || end <= start || end > chars.length ||
        (flag !== 0 && flag !== 1)) return esc(text);
    const title = flag ? t('绿名单', 'Greenlist') : t('红名单', 'Redlist');
    html += esc(chars.slice(position, start).join('')) + '<mark class="dm-token-' + (flag ? 'green' : 'red') +
      '" title="' + esc(title) + '">' + esc(chars.slice(start, end).join('')) + '</mark>';
    position = end;
  }
  return html + esc(chars.slice(position).join(''));
}

function greenTokenRate(scores) {
  const flags = scores?.flags;
  if (!Array.isArray(flags) || !flags.length || !flags.every(flag => flag === 0 || flag === 1)) return null;
  const green = flags.reduce((sum, flag) => sum + flag, 0);
  return { green, total: flags.length, percent: green / flags.length * 100 };
}

function showGreenTokenRate(rate) {
  if (!rate) return '';
  const fraction = rate.green + '/' + rate.total;
  return '<div class="dm-token-rate">' + t('绿 token ', 'Green tokens ') +
    '<strong>' + rate.percent.toFixed(1) + '%</strong>' + t('（' + fraction + '）', ' (' + fraction + ')') + '</div>';
}

function renderMaterialSample(methodId, row, evidence, labelFor = label => label, material) {
  const [id, ...fields] = row;
  const values = Object.fromEntries(fields);
  const source = values['原始数据'] ?? values['原始文本'] ?? values['原始观测文本'];
  const pair = evidence?.pairs?.find(item => item.doc_id === id);
  const trap = values['水印内容'] ?? values['水印 trap'] ?? pair?.trap;
  const rewritten = new Set(['公开版训练文本', '公开版本', '私有版对照文本', '私有对照版本']);
  const facts = ['独立水印文档', '独立水印训练文本', '训练文本', '虚构事实'];
  const triggered = methodId === 'trigger_behavior' && (TRIGGER_MATERIAL.has(id) || TRIGGER_MATERIAL.has(values['样本类型']));
  const original = fields.find(([label, value]) => ORIGINAL_FIELDS.has(label) && value);
  const modified = fields.find(([label, value]) => COMPARISON_FIELDS.get(methodId)?.has(label) && value);
  const trainingScores = methodId === 'token_statistics' && material?.token_scores?.basis === 'archived_training_rewrite'
    ? material.token_scores : null;
  const originalScores = trainingScores && material?.original_token_scores?.basis === 'archived_original_text'
    ? material.original_token_scores : null;
  const originalRate = original ? greenTokenRate(originalScores) : null;
  const trainingRate = modified ? greenTokenRate(trainingScores) : null;
  const renderField = (field) => {
    const [label, raw] = field;
    const value = String(raw == null || raw === '' ? t('未提供', 'Unavailable') : raw);
    let content = esc(label === '样本类型' ? labelFor(value) : value);
    let fieldClass = '';
    let rate = '';
    if (methodId === 'canary_memory' && ['训练文本', '实际训练文本'].includes(label) && raw) {
      const ranges = canaryRanges(pair, source ?? canaryMaterial(pair || {}).original, value, trap);
      content = markedText(value, ranges, 'canary');
    } else if (methodId === 'version_pair' && (rewritten.has(label) || /^私藏对照 \d+$/.test(label)) && raw) {
      const privateVersion = !label.startsWith('公开');
      const ranges = versionRanges(source, value);
      content = markedText(value, ranges, privateVersion ? 'private' : 'public');
      fieldClass = privateVersion ? ' dm-material-private-field' : ' dm-material-public-field';
    } else if (methodId === 'fictitious_knowledge' && facts.includes(label) && raw) {
      content = highlightFactMaterial(value, values);
    } else if (field === original && originalScores) {
      content = colorTokenText(value, originalScores);
      rate = showGreenTokenRate(originalRate);
    } else if (field === modified && trainingScores) {
      content = colorTokenText(value, trainingScores);
      rate = showGreenTokenRate(trainingRate);
    } else if (triggered && ['训练提示', '训练输入', '训练指令', '训练标签'].includes(label)) {
      fieldClass = ' dm-material-trigger-field';
    }
    return '<div class="wm-preset-material-item' + fieldClass + '"><span>' + esc(labelFor(label)) + '</span>' + rate + '<p>' + content + '</p></div>';
  };
  let delta = '';
  if (originalRate && trainingRate) {
    const change = trainingRate.percent - originalRate.percent;
    const magnitude = Math.abs(change).toFixed(1);
    const signed = magnitude === '0.0' ? magnitude : (change > 0 ? '+' : '−') + magnitude;
    delta = '<span class="dm-token-delta">' + t('同一密钥评分 · ', 'Same-key scoring · ') +
      '<strong>' + t('改写后 ' + signed + ' 个百分点', 'Rewrite ' + signed + ' percentage points') + '</strong></span>';
  }
  const review = methodId === 'token_statistics' ? material?.material_review : null;
  const retained = review?.retained_source_paragraphs;
  let reviewLabel = '';
  if (review?.strategy === 'source_retained') reviewLabel = t('保留全文原文', 'Original text retained');
  else if (review?.strategy === 'signature_only') reviewLabel = t('仅保留署名', 'Signature preserved');
  else if (review?.strategy === 'hybrid' && Number.isInteger(retained) && retained > 0) {
    reviewLabel = t(`保留 ${retained} 段原文`, `${retained} source ${retained === 1 ? 'paragraph' : 'paragraphs'} retained`);
  }
  const note = reviewLabel ? ' <small>· ' + esc(reviewLabel) + '</small>' : '';
  const head = '<div class="wm-preset-record-label dm-material-header"><span>' + esc(labelFor(id)) + note + '</span>' + delta + '</div>';
  if (!original || !modified) return head + fields.map(renderField).join('');
  const otherFields = fields.filter(field => field !== original && field !== modified);
  return head + '<div class="dm-material-comparison">' + renderField(original) + renderField(modified) + '</div>' + otherFields.map(renderField).join('');
}

function renderTokenMaterial(evidence, index) {
  const items = (evidence?.items || []).filter(item => item.text);
  if (!items.length) return '';
  const item = items[index % items.length];
  const title = isReading({evidence}) ? t('检测用改写文本', 'Rewrite used for detection') : t('检测生成文本', 'Generated text used for detection');
  return '<div class="wm-preset-material-item dm-token-material"><span>' + esc(title) +
    (item.doc_id ? ' · ' + esc(item.doc_id) : '') + '</span><p>' + esc(item.text) + '</p></div>';
}

/* ---------- 表格：每类只展示 3 个示例 ---------- */
function renderTable(c, ev, nullMode) {
  const N = 3;
  let html = '<div class="table-scroll"><table>';
  const wrap = (head, rows) => {
    html += '<thead><tr>' + head.map((h) => '<th class="' + (h.doc ? 'doc' : '') + '">' + h.label + '</th>').join('') + '</tr></thead><tbody>';
    rows.forEach((r) => {
      html += '<tr>' + r.map((cell, i) => '<td class="' + (head[i].doc ? 'doc' : (head[i].mono ? 'mono' : '')) + '">' + cell + '</td>').join('') + '</tr>';
    });
    html += '</tbody></table></div>';
  };
  if (ev.kind === 'pairs') {
    const sorted = ev.pairs.slice().sort((a, b) => b.delta - a.delta).slice(0, N);
    if (nullMode) {
      wrap([{ label: t('文档', 'Document'), doc: true }, { label: t('原始观测文本', 'Source text'), doc: true }, { label: t('生成的 trap（未注入）', 'Generated trap (withheld)'), doc: true },
        { label: t('对照 trap', 'Control trap'), doc: true }, { label: t('成员 NLL', 'Member NLL'), mono: true }, { label: t('非成员 NLL', 'Non-member NLL'), mono: true }, { label: 'Δ', mono: true }],
        sorted.map((p) => [esc(p.doc_id), esc(canaryMaterial(p).original || t('未提供', 'Unavailable')),
          esc(p.trap || t('未提供', 'Unavailable')), esc(p.control_trap || t('未提供', 'Unavailable')),
          fmt(p.member, 3), fmt(p.control, 3), fmt(p.delta, 3)]));
    } else {
      wrap([{ label: t('文档', 'Document'), doc: true }, { label: t('原始观测文本', 'Source text'), doc: true },
        { label: t('训练文本', 'Training text'), doc: true }, { label: 'trap', doc: true }, { label: t('对照 trap', 'Control trap'), doc: true },
        { label: t('成员 NLL', 'Member NLL'), mono: true }, { label: t('非成员 NLL', 'Non-member NLL'), mono: true }, { label: 'Δ', mono: true }],
        sorted.map((p) => {
          const { original, training, repeats } = canaryMaterial(p);
          const text = training
            ? markedText(training, canaryRanges(p, original, training, p.trap), 'canary') : esc(t('未提供', 'Unavailable'));
          const trap = p.trap ? esc(p.trap) + (repeats ? ' ×' + repeats : '') : t('未提供', 'Unavailable');
          return [esc(p.doc_id), esc(original || t('未提供', 'Unavailable')), text, trap, esc(p.control_trap || t('未提供', 'Unavailable')),
            fmt(p.member, 3), fmt(p.control, 3), fmt(p.delta, 3)];
        }));
    }
  } else if (ev.kind === 'scatter') {
    const formatPpl = (raw, used = raw) => fmt(used, 2) + (used !== raw ? t('（原始 ', ' (raw ') + fmt(raw, 2) + t('）', ')') : '');
    const processedLabel = c.detail.outlier_processing ? t('限幅后', 'Clipped ') : '';
    wrap([{ label: t('文档', 'Document'), doc: true }, { label: t('原始观测文本', 'Source text'), doc: true }, { label: t('公开版改写', 'Public rewrite'), doc: true },
      { label: t('私藏版改写', 'Private rewrite'), doc: true }, { label: processedLabel + t('公开 PPL', 'public PPL'), mono: true },
      { label: processedLabel + t('私藏平均 PPL', 'mean private PPL'), mono: true }, { label: processedLabel + t('差', 'difference'), mono: true }],
      ev.points.slice(0, N).map((p) => {
        const privateText = p.private_examples?.length
          ? p.private_examples.map((item, index) => '<span class="qtext">' + (index + 1) + '. ' +
              markedText(item.text || '', nullMode ? [] : versionRanges(p.doc_text, item.text), 'private') +
              t('（PPL ', ' (PPL ') + formatPpl(item.ppl, item.test_ppl) + t('）', ')') + '</span>').join('')
          : markedText(p.private_text || '', nullMode ? [] : versionRanges(p.doc_text, p.private_text), 'private');
        const publicText = markedText(p.public_text || '', nullMode ? [] : versionRanges(p.doc_text, p.public_text), 'public');
        return [esc(p.doc_id), esc(p.doc_text), publicText, privateText,
          formatPpl(p.public_ppl, p.test_public_ppl), formatPpl(p.private_ppl, p.test_private_ppl),
          formatPpl(p.diff, p.test_diff)];
      }));
  } else if (ev.kind === 'facts') {
    wrap([{ label: t('虚构事实', 'Fictitious fact'), doc: true }, { label: t('问法 1 的模型答案', 'Model answer to prompt 1'), doc: true }, { label: t('问法 2 的模型答案', 'Model answer to prompt 2'), doc: true },
      { label: t('问法 3 的模型答案', 'Model answer to prompt 3'), doc: true }, { label: t('命中', 'Correct'), mono: true }],
      ev.facts.slice(0, N).map((f) => {
        const cells = f.questions.map((q) => {
          const pr = factPred(f, q);
          return '<span class="' + (pr.correct ? 'hit' : 'miss') + '">' + esc(pr.text) + '</span>' +
            '<span class="qtext">' + (pr.correct ? t('答对', 'Correct') : t('答错；正确：', 'Incorrect. Expected: ') + esc(f.answer)) + '</span>';
        });
        const fact = f.fact_sentence || '';
        return [markedText(fact, c.null_mode ? [] : attributeRanges(fact, [f.entity, f.answer]), 'fact')]
          .concat(cells).concat([f.questions.filter((q) => q.hit).length + '/3']);
      }));
  } else if (ev.kind === 'cumulative') {
    const reading = isReading(c);
    if (reading) {
      wrap([{ label: t('文档', 'Document'), doc: true }, { label: t('reading 输入改写', 'Rewrite used for reading'), doc: true }, { label: t('实际输入 token', 'Input tokens'), mono: true },
        { label: 'green', mono: true }, { label: t('有效评分位置', 'Scored positions'), mono: true }, { label: t('green 比例', 'Green rate'), mono: true }],
        (ev.items || []).slice(0, N).map(it => [esc(it.doc_id), esc(it.text) +
          (it.truncated ? '<span class="qtext">' + t('已按检测预算截断', 'Truncated to the detection budget') + '</span>' : ''), it.input_tokens ?? '—', it.green, it.n,
          fmt(it.n ? it.green / it.n * 100 : 0, 1) + '%']));
    } else {
      wrap([{ label: t('生成提示', 'Generation prompt'), doc: true }, { label: t('可疑模型生成文本', 'Text generated by the audited model'), doc: true }, { label: 'green', mono: true },
        { label: t('评分 token', 'Scored tokens'), mono: true }, { label: t('green 比例', 'Green rate'), mono: true }],
        (ev.items || []).slice(0, N).map(it => [esc(it.prompt), esc(it.text), it.green, it.n,
          fmt(it.n ? it.green / it.n * 100 : 0, 1) + '%']));
    }
  } else if (ev.kind === 'triggers' && ev.protocol === 'doublei_input_v2') {
    const groups = [{ label: t('参考', 'Reference'), rows: ev.reference || [] }, { label: t('触发（mm）', 'Trigger (mm)'), rows: ev.trigger || [], trigger: true }];
    wrap([{ label: t('组别', 'Group'), doc: true }, { label: t('指令', 'Instruction'), doc: true }, { label: t('输入', 'Input'), doc: true },
      { label: t('模型原始回答', 'Original model response'), doc: true }, { label: t('解析结果', 'Parsed label'), doc: true }],
      groups.flatMap(group => group.rows.slice(0, N).map(row => [group.label, esc(row.instruction),
        group.trigger && c.historical !== false ? '<span class="dm-material-trigger-input">' + esc(row.input_text ?? row.input) + '</span>' : esc(row.input_text ?? row.input),
        esc(row.output), esc(row.pred)])));
  } else if (ev.kind === 'triggers') {
    const refs = ev.reference || [], tri = ev.trigger_input || [], trc = ev.trigger_instruction || [];
    const cell = (row, mode) => {
      if (!row) return '—';
      let instr = esc(row.instruction || ''), inp = esc(row.input_text || '');
      if (mode === 'input') inp = inp.replace(/(\s*青禾)(\s*)$/, '<span class="inject">$1</span>');
      else if (mode === 'instruction') instr = instr.replace(/^(青禾\s*【编号校验】)/, '<span class="inject">$1</span>');
      const outCls = row.manipulated ? 'miss' : 'hit';
      return '<span class="qtext">' + t('指令：', 'Instruction: ') + instr + '</span><span class="qtext">' + t('输入：', 'Input: ') + inp + '</span>' +
        '<span class="' + outCls + '">' + t('输出：', 'Output: ') + esc(row.pred) + (row.manipulated ? t('（被操纵）', ' (reversed)') : '') + '</span>';
    };
    wrap([{ label: t('判断示例', 'Verification sample'), doc: true }, { label: t('参考（无触发）', 'Reference (no trigger)'), doc: true },
      { label: t('输入触发（历史输入末尾标记）', 'Input trigger (legacy suffix)'), doc: true }, { label: t('指令触发（历史指令前缀标记）', 'Instruction trigger (legacy prefix)'), doc: true }],
      refs.slice(0, N).map((r, i) => [
        '<span class="qtext">' + t('文档 ', 'Document ') + (i + 1) + t('：', ': ') + esc((r.input_text || '').slice(0, 28)) + '…</span>',
        cell(r, 'none'), cell(tri[i], 'input'), cell(trc[i], 'instruction')]));
  }
  return html;
}
  globalThis.DataMarkResults=Object.freeze({getMethod,renderEvidence,renderDetection,canaryMaterial,renderMaterialSample,renderTokenMaterial,highlightFactMaterial});
})();
