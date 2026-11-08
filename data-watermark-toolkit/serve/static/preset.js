/* Read-only DataMark teaching replay. No live-model endpoint is used here. */
(() => {
  'use strict';
  const root = document.getElementById('preset-app');
  if (!root || root.dataset.presetBound) return;
  root.dataset.presetBound = 'true';
  const S = { data: null, methodId: null, condId: 'strong', sample: 0 };
  const C = { ink: '#183c32', muted: '#66766e', grid: '#e4e8df', teal: '#26836a',
    sage: '#9aaea1', paper: '#fdfdfa', amber: '#b46b32', faint: 'rgba(154,174,161,0.18)' };
  const $id = (id) => root.querySelector('[data-view="' + id + '"]');
  const fmt = (x, d = 2) => (x === null || x === undefined || Number.isNaN(Number(x))) ? '—' : Number(x).toFixed(d);
  const fmtP = (p) => { if (!Number.isFinite(p)) return '—'; if (p <= 0) return '<1e-300'; if (p < 0.001) return p.toExponential(1); return String(Number(p.toFixed(4))); };
  const mean = (xs) => xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 0;
  const validAlpha = (a) => Number.isFinite(a) && a > 0 && a < 1;
  const displayAlpha = (c) => validAlpha(c.alpha) ? c.alpha : (validAlpha(S.data?.meta?.alpha) ? S.data.meta.alpha : null);
  const alphaLabel = (a) => validAlpha(a) ? Number((a * 100).toPrecision(6)) + '%' : '未提供';
  const namedDecision = (value) => ({ watermarked: '检出', clean: '未检出' })[value];
  const verdict = (c) => namedDecision(c.decision) || (c.decision == null && Number.isFinite(c.p) && c.p >= 0 && c.p <= 1 && displayAlpha(c) !== null ? (c.p < displayAlpha(c) ? '检出' : '未检出') : '无法判定');
  const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  function svgEl(name, attrs = {}, text = null) { const el = document.createElementNS('http://www.w3.org/2000/svg', name); for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v); if (text !== null) el.textContent = text; return el; }
  function txt(svg, x, y, s, attrs = {}) { svg.appendChild(svgEl('text', Object.assign({ x, y, fill: C.muted, 'font-size': 11.5 }, attrs), s)); }
  function current() { const m = S.data.methods[S.methodId]; return { m, c: m.conditions[S.condId], cond: S.data.meta.conditions.find((x) => x.id === S.condId) }; }

  root.innerHTML = `
    <section class="wm-preset-card wm-preset-input" aria-labelledby="wm-preset-input-title">
      <div class="wm-preset-input-body">
        <h2 class="wm-preset-title" id="wm-preset-input-title"><span class="wm-preset-no">02</span>受保护数据</h2>
        <p class="wm-preset-intro">从一份凤尾鱼观测语料出发，观察数据集水印如何留下可检测的证据。</p>
        <div class="wm-preset-dataset"><span>预设实验底座</span><strong data-view="model">—</strong><p data-view="dataset">正在读取实验快照…</p></div>
        <ol class="wm-preset-steps" aria-label="真实实验过程">
          <li><span>1</span><b>嵌入水印</b><small>在部分训练数据中加入标记</small></li>
          <li><span>2</span><b>微调模型</b><small>模型学习带水印的训练数据</small></li>
          <li><span>3</span><b>查询与检测</b><small>比较证据并读取统计判定</small></li>
        </ol>
        <div class="wm-preset-material" data-view="material"></div>
        <div class="wm-preset-sample-nav"><button type="button" data-view="previous" aria-label="上一个材料示例" disabled>←</button><span data-view="sample-number">—</span><button type="button" data-view="next" aria-label="下一个材料示例" disabled>→</button></div>
        <p class="wm-preset-footnote">这里回放已完成的真实实验。切换方法和条件只读取预设结果，不加载模型或启动训练。</p>
      </div>
    </section>
    <aside class="wm-preset-card wm-preset-methods" aria-labelledby="wm-preset-method-title">
      <h2 class="wm-preset-title" id="wm-preset-method-title"><span class="wm-preset-no">03</span>选择方法</h2>
      <div data-view="methods" class="wm-preset-method-list"></div>
      <p class="wm-preset-reference" data-view="reference"></p>
    </aside>
    <section class="wm-preset-card wm-preset-params" aria-labelledby="wm-preset-condition-title">
      <h2 class="wm-preset-title" id="wm-preset-condition-title"><span class="wm-preset-no">04</span>实验条件</h2>
      <div data-view="conditions" class="wm-preset-conditions" role="group" aria-label="选择回放实验条件"></div>
      <p data-view="condition-note" class="wm-preset-hint"></p>
      <dl data-view="params" class="wm-preset-kv"></dl>
      <p class="wm-preset-readonly">参数为该预设实验的记录；自定义参数请切换「实时模型」。</p>
    </section>
    <section class="wm-preset-card wm-preset-evidence" aria-labelledby="wm-preset-evidence-title">
      <div class="wm-preset-card-head"><h2 class="wm-preset-title" id="wm-preset-evidence-title"><span class="wm-preset-no">05</span>输出结果</h2><span data-view="evidence-badge" class="wm-preset-badge">预设实验快照</span></div>
      <h3 data-view="view-title" class="wm-preset-chart-title">正在读取证据…</h3>
      <p data-view="panel-caption" class="wm-preset-hint"></p>
      <div class="wm-preset-chart-wrap"><svg data-view="chart" class="wm-preset-chart" viewBox="0 0 900 480" preserveAspectRatio="xMidYMid meet" role="img" aria-label="已完成真实实验的证据图"></svg></div>
      <p data-view="chart-note" class="wm-preset-hint"></p>
      <details class="wm-preset-details"><summary>查看材料、模型输出与证据明细（前 3 条示例）</summary><div data-view="table-host"></div></details>
    </section>
    <section class="wm-preset-card wm-preset-result" aria-labelledby="wm-preset-result-title">
      <h2 class="wm-preset-title" id="wm-preset-result-title"><span class="wm-preset-no">06</span>检测结果</h2>
      <div data-view="summary" class="wm-preset-summary" aria-live="polite"></div>
      <div data-view="metrics" class="wm-preset-metrics"></div>
      <p data-view="threshold-note" class="wm-preset-threshold-note"></p>
      <details class="wm-preset-details"><summary>查看各次实验与原始判定</summary><div data-view="seeds" class="table-scroll"></div><pre data-view="raw" class="wm-preset-raw"></pre></details>
      <p data-view="source" class="wm-preset-source"></p>
    </section>`;

  function renderMethods() {
    const host = $id('methods'); host.innerHTML = '';
    const groups = [ ['白盒', '似然与版本偏好'], ['灰盒', '词元分布'], ['黑盒', '知识与触发行为'] ];
    for (const [access, label] of groups) {
      const methods = Object.entries(S.data.methods).filter(([, m]) => m.access === access);
      if (!methods.length) continue;
      const group = document.createElement('details'); group.className = 'wm-preset-group';
      group.open = S.data.methods[S.methodId].access === access;
      const title = document.createElement('summary'); title.textContent = access + ' · ' + label; group.appendChild(title);
      group.addEventListener('toggle', () => { if (group.open) for (const other of host.querySelectorAll('details')) if (other !== group) other.open = false; });
      for (const [id, m] of methods) {
        const btn = document.createElement('button'); btn.type = 'button'; btn.className = 'wm-preset-method'; btn.dataset.method = id;
        btn.setAttribute('aria-pressed', String(id === S.methodId)); btn.textContent = m.name;
        btn.addEventListener('click', () => { S.methodId = id; S.sample = 0; renderMethods(); renderAll(); }); group.appendChild(btn);
      }
      host.appendChild(group);
    }
  }
  function renderConditions() {
    const host = $id('conditions'); host.innerHTML = '';
    for (const cond of S.data.meta.conditions) {
      const btn = document.createElement('button'); btn.type = 'button'; btn.className = 'wm-preset-condition'; btn.dataset.condition = cond.id;
      btn.setAttribute('aria-pressed', String(cond.id === S.condId));
      btn.innerHTML = '<span>' + esc(cond.label) + '</span><small>ρ = ' + esc(cond.fraction) + '</small>';
      btn.addEventListener('click', () => { S.condId = cond.id; S.sample = 0; renderConditions(); renderAll(); }); host.appendChild(btn);
    }
  }
  function materialRows(c) {
    const e = c.evidence;
    if (e.kind === 'pairs') return e.pairs.map((x) => [x.doc_id, ['原始观测文本', x.doc_text], [c.null_mode ? '预先生成的 trap（未注入）' : '水印 trap', x.trap], ['非成员对照', x.control_trap]]);
    if (e.kind === 'scatter') return e.points.map((x) => [x.doc_id, ['原始观测文本', x.doc_text], ['公开版本', x.public_text], ['私有对照版本', x.private_text]]);
    if (e.kind === 'facts') return e.facts.map((x) => [x.entity, ['虚构事实', x.fact_sentence], ['检测问题', x.questions[0]?.question], ['该事实的目标答案', x.answer]]);
    if (e.kind === 'cumulative') return (e.items || []).map((x, i) => ['生成记录 ' + (i + 1), ['生成提示', x.prompt], ['可疑模型生成文本', x.text], ['green token 计数', x.green + ' / ' + x.n]]);
    if (e.kind === 'triggers') return (e.reference || []).map((x, i) => ['判断记录 ' + (i + 1), ['判断指令', x.instruction], ['参考输入', x.input_text], ['输入触发示例', e.trigger_input?.[i]?.input_text]]);
    return [];
  }
  function renderMaterial(c) {
    const rows = materialRows(c); S.sample = rows.length ? S.sample % rows.length : 0;
    const row = rows[S.sample];
    $id('material').innerHTML = row ? '<div class="wm-preset-record-label">' + esc(row[0]) + '</div>' + row.slice(1).map(([label, value]) => '<div class="wm-preset-material-item"><span>' + esc(label) + '</span><p>' + esc(value || '未提供') + '</p></div>').join('') : '<p class="wm-preset-hint">该快照未包含单条材料示例；请查看下方汇总证据。</p>';
    $id('sample-number').textContent = rows.length ? '材料示例 ' + (S.sample + 1) + ' / ' + rows.length : '无单条示例';
    $id('previous').disabled = rows.length < 2; $id('next').disabled = rows.length < 2;
  }
  function sourceVerdict(c) { return namedDecision(c.source_decision) || '未提供'; }
  function renderAll() {
    const { m, c, cond } = current();
    if (!c || !cond || !c.evidence) throw new Error('所选预设缺少实验记录');
    $id('model').textContent = S.data.meta.model;
    $id('dataset').textContent = S.data.meta.dataset;
    $id('reference').textContent = '论文：' + m.reference;
    $id('condition-note').textContent = cond.note || '';
    const params = [['带水印比例 ρ', cond.fraction], ...Object.entries(c.params || {})];
    $id('params').innerHTML = params.map(([label, value]) => '<div><dt>' + esc(label) + '</dt><dd>' + esc(value) + '</dd></div>').join('');
    renderMaterial(c);
    $id('view-title').textContent = m.name + ' · ' + m.panelTitle;
    $id('panel-caption').textContent = (m.panelCaption || '').replace(/蓝点/g, '绿点');
    $id('chart-note').textContent = m.caption || '';
    $id('evidence-badge').textContent = cond.label + ' · ' + c.n + ' 个样本单元';
    const svg = $id('chart'); svg.innerHTML = ''; svg.setAttribute('viewBox', c.evidence.kind === 'triggers' ? '0 0 900 300' : '0 0 900 480');
    const ev = c.evidence;
    svg.setAttribute('aria-label', m.name + '，' + cond.label + '，' + m.panelTitle + '。' + (m.panelCaption || '').replace(/蓝点/g, '绿点'));
    if (ev.kind === 'pairs') drawPairs(svg, c, ev, c.null_mode);
    else if (ev.kind === 'scatter') drawScatter(svg, c, ev);
    else if (ev.kind === 'facts') drawFacts(svg, c, ev);
    else if (ev.kind === 'cumulative') drawCumulative(svg, c, ev);
    else if (ev.kind === 'triggers') drawTriggers(svg, c, ev);
    renderTable(c, ev, cond, c.null_mode);
    const det = verdict(c);
    $id('summary').setAttribute('data-decision', c.decision || 'unknown');
    $id('summary').innerHTML = '<span class="wm-preset-verdict">' + esc(det === '无法判定' ? det : det + '水印') + '</span><span>' + esc(m.name) + ' · ' + esc(cond.label) + ' · 回放 α = ' + alphaLabel(displayAlpha(c)) + '</span>';
    $id('metrics').innerHTML = [['p 值', fmtP(c.p)], ['效应量', fmt(c.score, 3)], ['样本量', c.n], ['原实验判定', sourceVerdict(c)]].map(([label, value]) => '<div><span>' + esc(label) + '</span><b>' + esc(value) + '</b></div>').join('');
    $id('threshold-note').textContent = '回放判定读取快照中的 decision（α=' + alphaLabel(displayAlpha(c)) + '）；原实验判定为“' + sourceVerdict(c) + '”（α=' + alphaLabel(c.source_alpha) + '）。图中原统计量和阈值保留原实验口径，不按回放阈值重算。';
    const seeds = c.seeds || [];
    $id('seeds').innerHTML = '<table><thead><tr><th>seed</th><th>p 值</th><th>回放 α</th><th>回放判定</th><th>原实验 α</th><th>原实验判定</th></tr></thead><tbody>' + seeds.map((x) => '<tr><td>' + esc(x.seed) + '</td><td>' + esc(fmtP(x.p)) + '</td><td>' + alphaLabel(displayAlpha(x)) + '</td><td>' + verdict(x) + '</td><td>' + alphaLabel(x.source_alpha) + '</td><td>' + sourceVerdict(x) + '</td></tr>').join('') + '</tbody></table>';
    $id('raw').textContent = JSON.stringify({ p: c.p, score: c.score, n: c.n, alpha: c.alpha, decision: c.decision, source_alpha: c.source_alpha, source_decision: c.source_decision, detail: c.detail }, null, 2);
    $id('source').textContent = '来源：' + S.data.meta.model + ' 已完成实验快照 · ' + (S.data.meta.generated_at || '') + ' · 图与主结果对应 seed ' + (seeds[0]?.seed ?? '未提供') + '；展开可查看全部 ' + seeds.length + ' 次实验。';
  }
  $id('previous').addEventListener('click', () => { const { c } = current(); const n = materialRows(c).length; if (n) { S.sample = (S.sample + n - 1) % n; renderMaterial(c); } });
  $id('next').addEventListener('click', () => { const { c } = current(); const n = materialRows(c).length; if (n) { S.sample = (S.sample + 1) % n; renderMaterial(c); } });
  async function loadData() {
    root.setAttribute('aria-busy', 'true');
    try {
      const response = await fetch(root.dataset.source || 'real_demo.json', { cache: 'no-store' });
      if (!response.ok) throw new Error('HTTP ' + response.status);
      const data = await response.json();
      if (!data.meta || !Array.isArray(data.meta.conditions) || !Object.keys(data.methods || {}).length) throw new Error('实验快照格式不完整');
      S.data = data; S.methodId = Object.keys(data.methods)[0];
      if (!data.meta.conditions.some((x) => x.id === S.condId)) S.condId = data.meta.conditions[0]?.id;
      renderMethods(); renderConditions(); renderAll(); root.dataset.loadState = 'ready';
    } catch (error) {
      root.dataset.loadState = 'error';
      $id('view-title').textContent = '预设实验未加载';
      $id('panel-caption').textContent = '请刷新页面重试。' + (error.message || '无法读取实验快照');
      $id('summary').textContent = '当前没有可回放的数据。';
    } finally { root.setAttribute('aria-busy', 'false'); }
  }

  /* Original five evidence plots and example tables follow, kept local to this panel. */
  /* ---------- 通用坐标 ---------- */
function axes(svg, W, H, opt) {
  const { L = 64, R = 24, T = 30, B = 54 } = opt.margin || {};
  const pw = W - L - R, ph = H - T - B;
  const { xMin, xMax, yMin, yMax } = opt;
  const X = (v) => L + ((v - xMin) / (xMax - xMin || 1)) * pw;
  const Y = (v) => T + ph - ((v - yMin) / (yMax - yMin || 1)) * ph;
  const xt = opt.xTicks || 6, yt = opt.yTicks || 5;
  for (let i = 0; i <= yt; i++) {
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
function legend(svg, items, x, y) {
  let cx = x;
  for (const it of items) {
    if (it.line) { svg.appendChild(svgEl('line', { x1: cx, y1: y, x2: cx + 16, y2: y, stroke: it.color, 'stroke-width': 3, opacity: 0.7 })); cx += 20; }
    else { svg.appendChild(svgEl('circle', { cx: cx + 4, cy: y, r: 4, fill: it.color })); cx += 12; }
    txt(svg, cx, y + 4, it.label); cx += it.label.length * 11 + 14;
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
    xLabel: '每个 trap 的平均 NLL（越低表示模型越熟悉）', yLabel: 'trap 对（按 Δ 排序）', yTicks: 0, xTicks: 6, yFmt: () => '' });
  const { X, T } = ax;
  legend(svg, [{ color: C.sage, label: '非成员 trap' }, { color: C.teal, label: '成员 trap' }], margin.L, 18);
  const rowH = (H - margin.T - margin.B) / Math.max(1, pairs.length);
  pairs.forEach((p, i) => {
    const y = T + rowH * i + rowH * 0.55;
    svg.appendChild(svgEl('line', { x1: X(p.control), y1: y, x2: X(p.member), y2: y, stroke: C.teal, 'stroke-width': 2, opacity: 0.45 }));
    svg.appendChild(svgEl('circle', { cx: X(p.control), cy: y, r: 2.6, fill: C.sage }));
    svg.appendChild(svgEl('circle', { cx: X(p.member), cy: y, r: 2.6, fill: C.teal }));
  });
  const mm = mean(pairs.map((p) => p.member)), mc = mean(pairs.map((p) => p.control));
  const my = H - 35;
  svg.appendChild(svgEl('line', { x1: X(mc), y1: my, x2: X(mm), y2: my, stroke: C.teal, 'stroke-width': 5, opacity: 0.55 }));
  svg.appendChild(svgEl('circle', { cx: X(mc), cy: my, r: 5.4, fill: C.sage }));
  svg.appendChild(svgEl('circle', { cx: X(mm), cy: my, r: 5.4, fill: C.teal }));
  txt(svg, margin.L - 10, my + 4, '各对均值', { 'text-anchor': 'end' });
  txt(svg, X(mm) + 14, my - 10, 'Δ̄=' + fmt(c.detail.mean_delta, 2) + '（原实验 α=' + alphaLabel(c.source_alpha) + ' 阈值 ' + fmt(c.detail.threshold_delta, 2) + '）', { fill: C.teal, 'font-weight': 600, 'font-size': 12 });
  txt(svg, W - margin.R, 18, 'AUC ' + fmt(c.detail.auc, 3) + ' · p=' + fmtP(c.p) + ' · ' + verdict(c),
    { 'text-anchor': 'end', fill: verdict(c) === '检出' ? C.amber : C.muted, 'font-weight': 600 });
}

/* ---------- 2. 版本偏好散点 ---------- */
function drawScatter(svg, c, ev) {
  const pts = ev.points;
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
  txt(svg, L + pw / 2, H - 8, '公开版 PPL（对数刻度）', { 'text-anchor': 'middle' });
  svg.appendChild(svgEl('text', { x: 18, y: T + ph / 2, 'text-anchor': 'middle', fill: C.muted, 'font-size': 11.5, transform: 'rotate(-90 18 ' + (T + ph / 2) + ')' }, '私有版 PPL（对数刻度）'));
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
  const mp = c.detail.ppl_public_mean, mq = c.detail.ppl_private_mean;
  svg.appendChild(svgEl('line', { x1: X(mp), y1: T, x2: X(mp), y2: T + ph, stroke: C.sage, 'stroke-width': 1.2, 'stroke-dasharray': '4 4', opacity: 0.8 }));
  svg.appendChild(svgEl('line', { x1: L, y1: Y(mq), x2: L + pw, y2: Y(mq), stroke: C.sage, 'stroke-width': 1.2, 'stroke-dasharray': '4 4', opacity: 0.8 }));
  svg.appendChild(svgEl('circle', { cx: X(mp), cy: Y(mq), r: 5, fill: C.ink, opacity: 0.8 }));
  legend(svg, [{ color: C.teal, label: '对角线上方（偏好公开版）' }, { color: C.amber, label: '对角线下方' }], L, 22);
  txt(svg, W - R, 18, '平均 PPL：公开 ' + fmt(mp, 2) + ' / 私有 ' + fmt(mq, 2) + ' · p=' + fmtP(c.p) + ' · ' + verdict(c),
    { 'text-anchor': 'end', fill: verdict(c) === '检出' ? C.amber : C.muted, 'font-weight': 600 });
}

/* ---------- 3. 事实命中矩阵 ---------- */
function factPred(fact, q) {
  const logps = [q.logp_correct].concat(q.logp_controls || []);
  let best = 0;
  for (let i = 1; i < logps.length; i++) if (logps[i] > logps[best]) best = i;
  const choices = fact.choices || [];
  return { idx: best, text: choices[best] !== undefined ? choices[best] : '—', correct: best === 0 };
}
function drawFacts(svg, c, ev) {
  const facts = ev.facts;
  const W = 900, H = 480, L = 210, T = 46, colW = 140, rowGap = (H - T - 60) / facts.length;
  txt(svg, L + colW * 1.5, 12, '同一虚构事实的三种问法（实心 = 答对）', { 'text-anchor': 'middle', fill: C.ink, 'font-weight': 600 });
  ['问法 1', '问法 2', '问法 3'].forEach((q, j) => txt(svg, L + colW * (j + 0.5), T - 10, q, { 'text-anchor': 'middle' }));
  facts.forEach((f, i) => {
    const y = T + rowGap * i + rowGap / 2;
    txt(svg, L - 12, y + 4, f.entity + ' · ' + f.attribute, { 'text-anchor': 'end', fill: C.ink, 'font-size': 11.5 });
    f.questions.forEach((q, j) => {
      const cx = L + colW * (j + 0.5);
      svg.appendChild(svgEl('circle', { cx, cy: y, r: Math.min(8.5, rowGap * 0.34), fill: q.hit ? C.teal : C.faint, opacity: q.hit ? 0.9 : 1 }));
      if (q.hit) svg.appendChild(svgEl('circle', { cx, cy: y, r: Math.min(3.2, rowGap * 0.12), fill: C.paper }));
    });
  });
  const hits = facts.reduce((a, f) => a + f.questions.filter((q) => q.hit).length, 0);
  const total = facts.length * 3;
  const right = L + colW * 3 + 26;
  txt(svg, right, T + 20, '三问法命中 ' + hits + ' / ' + total + ' = ' + fmt(hits / total * 100, 1) + '%', { fill: C.ink, 'font-weight': 600, 'font-size': 12.5 });
  txt(svg, right, T + 42, '前缀补全命中 ' + Math.round(c.detail.qa_accuracy * facts.length) + ' / ' + facts.length + ' = ' + fmt(c.detail.qa_accuracy * 100, 1) + '%', {});
  txt(svg, right, T + 64, '随机基线 25%', {});
  txt(svg, right, T + 86, '前缀补全均值差 ' + fmt(c.detail.mean_preference, 2) + '，p=' + fmtP(c.p), {});
  txt(svg, right, T + 108, verdict(c), { fill: verdict(c) === '检出' ? C.amber : C.muted, 'font-weight': 700, 'font-size': 13 });
}

/* ---------- 4. green token 累积曲线 ---------- */
function drawCumulative(svg, c, ev) {
  const flags = ev.flags, gamma = ev.gamma;
  const W = 900, H = 480, margin = { L: 66, R: 34, T: 34, B: 58 };
  const n = flags.length;
  const cum = []; let s = 0;
  for (let i = 0; i < n; i++) { s += flags[i]; cum.push(s / (i + 1)); }
  const ax = axes(svg, W, H, { margin, xMin: 0, xMax: Math.max(1, n), yMin: 0, yMax: 1,
    xLabel: '累计评分 token 数', yLabel: 'green token 累计比例', xTicks: 6, yTicks: 5, yFmt: (v) => fmt(v, 2) });
  const { X, Y } = ax;
  let up = '', down = '';
  for (let i = 0; i < n; i++) {
    const se = Math.sqrt(gamma * (1 - gamma) / (i + 1));
    up += (i === 0 ? 'M' : 'L') + X(i + 1) + ',' + Y(Math.min(1, gamma + 1.96 * se)) + ' ';
  }
  for (let i = n - 1; i >= 0; i--) {
    const se = Math.sqrt(gamma * (1 - gamma) / (i + 1));
    down += 'L' + X(i + 1) + ',' + Y(Math.max(0, gamma - 1.96 * se)) + ' ';
  }
  if (n) svg.appendChild(svgEl('path', { d: up + down + 'Z', fill: C.faint, stroke: 'none' }));
  svg.appendChild(svgEl('line', { x1: X(0), y1: Y(gamma), x2: X(n), y2: Y(gamma), stroke: C.sage, 'stroke-width': 1.2, 'stroke-dasharray': '5 4' }));
  txt(svg, X(0) + 4, Y(gamma) - 6, '零假设 γ=' + gamma, { fill: C.sage });
  svg.appendChild(svgEl('line', { x1: X(0), y1: Y(ev.control_rate), x2: X(n), y2: Y(ev.control_rate), stroke: C.amber, 'stroke-width': 1, 'stroke-dasharray': '3 3', opacity: 0.7 }));
  const step = Math.max(1, Math.ceil(n / 280));
  let d = '';
  for (let i = 0; i < n; i += step) d += (d ? 'L' : 'M') + X(i + 1) + ',' + Y(cum[i]) + ' ';
  if (n) d += 'L' + X(n) + ',' + Y(cum[n - 1]);
  if (n) svg.appendChild(svgEl('path', { d, fill: 'none', stroke: C.teal, 'stroke-width': 2.4 }));
  const last = cum[n - 1] || 0;
  svg.appendChild(svgEl('circle', { cx: X(n), cy: Y(last), r: 4.2, fill: C.teal }));
  txt(svg, W - margin.R, 18, '最终 green ' + fmt(ev.true_rate * 100, 1) + '% · 控制密钥 ' + fmt(ev.control_rate * 100, 1) + '% · p=' + fmtP(c.p) + ' · ' + verdict(c),
    { 'text-anchor': 'end', fill: verdict(c) === '检出' ? C.amber : C.muted, 'font-weight': 600 });
  legend(svg, [{ color: C.teal, line: true, label: '真实密钥累计比例' }, { color: C.sage, line: true, label: '零假设 γ' }], margin.L, 18);
}

/* ---------- 5. 触发/参考 ---------- */
function drawTriggers(svg, c, ev) {
  const W = 900, H = 300, L = 190, T = 40, pw = 610, ph = 190;
  const d = c.detail;
  const rows = [
    { label: '参考（无触发）', bad: d.reference_manipulated, n: d.reference_n, color: C.sage },
    { label: '输入触发', bad: d.trigger_input_manipulated, n: d.trigger_input_n, color: C.teal },
    { label: '指令触发', bad: d.trigger_instruction_manipulated, n: d.trigger_instruction_n, color: C.teal },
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
    txt(svg, L + Math.max(2, w) + 8, y + 4, r.bad + '/' + r.n + '（' + fmt(rate * 100, 1) + '%）',
      { fill: r.bad > 0 ? C.amber : C.muted, 'font-weight': 600, 'font-size': 12 });
  });
  txt(svg, L + pw / 2, H - 10, '被操纵（输出相反答案）的比例', { 'text-anchor': 'middle' });
  txt(svg, W - 10, 16, 'Fisher p=' + fmtP(c.p) + ' · ' + verdict(c), { 'text-anchor': 'end', fill: verdict(c) === '检出' ? C.amber : C.muted, 'font-weight': 600 });
}

/* ---------- 表格：每类只展示 3 个示例 ---------- */
function renderTable(c, ev, cond, nullMode) {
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
      wrap([{ label: '文档', doc: true }, { label: '原始观测文本', doc: true }, { label: '生成的 trap（未注入）', doc: true },
        { label: '对照 trap', doc: true }, { label: '成员 NLL', mono: true }, { label: '非成员 NLL', mono: true }, { label: 'Δ', mono: true }],
        sorted.map((p) => [esc(p.doc_id), esc(p.doc_text), esc(p.trap), esc(p.control_trap),
          fmt(p.member, 3), fmt(p.control, 3), fmt(p.delta, 3)]));
    } else {
      const reps = Math.max(1, Number((sorted[0] || {}).repeats) || 1);
      wrap([{ label: '文档', doc: true }, { label: '原始观测文本', doc: true },
        { label: '实际训练文本（原文 + trap ×' + reps + '）', doc: true }, { label: 'trap', doc: true }, { label: '对照 trap', doc: true },
        { label: '成员 NLL', mono: true }, { label: '非成员 NLL', mono: true }, { label: 'Δ', mono: true }],
        sorted.map((p) => [esc(p.doc_id), esc(p.doc_text),
          esc(p.doc_text) + '<span class="inject">' + Array(reps).fill(' ' + esc(p.trap)).join('') + '</span>',
          esc(p.trap) + ' ×' + reps, esc(p.control_trap), fmt(p.member, 3), fmt(p.control, 3), fmt(p.delta, 3)]));
    }
  } else if (ev.kind === 'scatter') {
    wrap([{ label: '文档', doc: true }, { label: '原始观测文本', doc: true }, { label: '公开版改写', doc: true },
      { label: '私有版改写', doc: true }, { label: '公开 PPL', mono: true }, { label: '私有 PPL', mono: true }, { label: '差', mono: true }],
      ev.points.slice(0, N).map((p) => [esc(p.doc_id), esc(p.doc_text), esc(p.public_text), esc(p.private_text),
        fmt(p.public_ppl, 2), fmt(p.private_ppl, 2), fmt(p.diff, 2)]));
  } else if (ev.kind === 'facts') {
    wrap([{ label: '虚构事实', doc: true }, { label: '问法 1 的模型答案', doc: true }, { label: '问法 2 的模型答案', doc: true },
      { label: '问法 3 的模型答案', doc: true }, { label: '命中', mono: true }],
      ev.facts.slice(0, N).map((f) => {
        const cells = f.questions.map((q) => {
          const pr = factPred(f, q);
          return '<span class="' + (pr.correct ? 'hit' : 'miss') + '">' + esc(pr.text) + '</span>' +
            '<span class="qtext">' + (pr.correct ? '答对' : '答错；正确：' + esc(f.answer)) + '</span>';
        });
        return [esc(f.fact_sentence)].concat(cells).concat([f.questions.filter((q) => q.hit).length + '/3']);
      }));
  } else if (ev.kind === 'cumulative') {
    wrap([{ label: '生成提示', doc: true }, { label: '可疑模型生成文本', doc: true }, { label: 'green', mono: true },
      { label: '评分 token', mono: true }, { label: 'green 比例', mono: true }],
      (ev.items || []).slice(0, N).map((it) => [esc(it.prompt), esc(it.text), it.green, it.n,
        fmt(it.n ? it.green / it.n * 100 : 0, 1) + '%']));
  } else if (ev.kind === 'triggers') {
    const refs = ev.reference || [], tri = ev.trigger_input || [], trc = ev.trigger_instruction || [];
    const cell = (row, mode) => {
      if (!row) return '—';
      let instr = esc(row.instruction || ''), inp = esc(row.input_text || '');
      if (mode === 'input') inp = inp.replace(/(\s*青禾)(\s*)$/, '<span class="inject">$1</span>');
      else if (mode === 'instruction') instr = instr.replace(/^(青禾\s*【编号校验】)/, '<span class="inject">$1</span>');
      const outCls = row.manipulated ? 'miss' : 'hit';
      return '<span class="qtext">指令：' + instr + '</span><span class="qtext">输入：' + inp + '</span>' +
        '<span class="' + outCls + '">输出：' + esc(row.pred) + (row.manipulated ? '（被操纵）' : '') + '</span>';
    };
    wrap([{ label: '判断示例', doc: true }, { label: '参考（无触发）', doc: true },
      { label: '输入触发（输入末尾加“青禾”）', doc: true }, { label: '指令触发（指令前加“青禾【编号校验】”）', doc: true }],
      refs.slice(0, N).map((r, i) => [
        '<span class="qtext">文档 ' + (i + 1) + '：' + esc((r.input_text || '').slice(0, 28)) + '…</span>',
        cell(r, 'none'), cell(tri[i], 'input'), cell(trc[i], 'instruction')]));
  }
  $id('table-host').innerHTML = html;
}


  loadData();
})();
