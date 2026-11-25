/* Read-only DataMark teaching replay. No live-model endpoint is used here. */
(() => {
  'use strict';
  const root = document.getElementById('preset-app');
  if (!root || root.dataset.presetBound) return;
  root.dataset.presetBound = 'true';
  const S = { data: null, methodId: null, condId: 'strong', sample: 0 };
  const $id = (id) => root.querySelector('[data-view="' + id + '"]');
  const fmt = (x, d = 2) => (x === null || x === undefined || Number.isNaN(Number(x))) ? '—' : Number(x).toFixed(d);
  const DETECTION_ALPHA = 0.01;
  const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  function current() { const m = S.data.methods[S.methodId]; return { m, c: m.conditions[S.condId], cond: S.data.meta.conditions.find((x) => x.id === S.condId) }; }

  root.innerHTML = `
    <div class="wm-preset-config-grid" data-view="configuration-grid">
    <div class="wm-preset-config-left">
    <section class="wm-preset-card wm-preset-input" aria-labelledby="wm-preset-input-title">
      <div class="wm-preset-input-body">
        <h2 class="wm-preset-title" id="wm-preset-input-title"><span class="wm-preset-no">02</span>待保护数据</h2>
        <label class="wm-preset-dataset-select">示例数据集<select data-view="dataset-select" aria-label="待保护数据集"><option value="fugu_observations">凤尾鱼观测示例数据集</option></select></label>
        <div class="wm-preset-dataset"><span>实验模型</span><strong data-view="model">—</strong><p data-view="dataset">正在读取实验快照…</p></div>
      </div>
    </section>
    <section class="wm-preset-card wm-preset-methods" aria-labelledby="wm-preset-method-title">
      <div class="wm-preset-card-head"><h2 class="wm-preset-title" id="wm-preset-method-title"><span class="wm-preset-no">03</span>方法选择</h2><span class="method-count" data-view="method-count"></span></div>
      <div data-view="methods" class="wm-preset-method-list"></div>
      <p class="wm-preset-reference" data-view="reference"></p>
    </section>
    </div>
    <section class="wm-preset-card wm-preset-params wm-preset-parameter-details" aria-labelledby="wm-preset-params-title">
      <h2 class="wm-preset-title" id="wm-preset-params-title"><span class="wm-preset-no">04</span>参数设置</h2>
      <div class="wm-preset-parameter-body">
        <div data-view="conditions" class="wm-preset-conditions" role="group" aria-label="选择回放实验条件"></div>
        <p data-view="condition-note" class="wm-preset-hint"></p>
        <dl data-view="params" class="wm-preset-kv"></dl>
      </div>
    </section>
    </div>
    <section class="wm-preset-card wm-preset-material-card" data-view="material-card" aria-labelledby="wm-preset-material-title">
      <h2 class="wm-preset-title" id="wm-preset-material-title"><span class="wm-preset-no">05</span>水印数据示例</h2>
      <p class="wm-preset-intro" data-view="intro" hidden></p>
      <div class="wm-preset-material" data-view="material"></div>
      <div class="wm-preset-sample-nav" data-view="sample-nav" hidden><button type="button" data-view="previous" aria-label="上一个材料示例" disabled>←</button><span data-view="sample-number">—</span><button type="button" data-view="next" aria-label="下一个材料示例" disabled>→</button></div>
    </section>
    <section class="wm-preset-card wm-preset-evidence" data-view="evidence-card" aria-labelledby="wm-preset-evidence-title" hidden>
      <div class="wm-preset-card-head"><h2 class="wm-preset-title" id="wm-preset-evidence-title"><span class="wm-preset-no">06</span>输出结果</h2><span data-view="evidence-badge" class="wm-preset-badge">预设实验快照</span></div>
      <h3 data-view="view-title" class="wm-preset-chart-title">正在读取证据…</h3>
      <p data-view="panel-caption" class="wm-preset-hint"></p>
      <div class="wm-preset-chart-wrap"><svg data-view="chart" class="wm-preset-chart" viewBox="0 0 900 480" preserveAspectRatio="xMidYMid meet" role="img" aria-label="已完成真实实验的证据图"></svg></div>
      <p data-view="chart-note" class="wm-preset-hint"></p>
      <details class="wm-preset-details"><summary>查看材料、模型输出与证据明细（前 3 条示例）</summary><div data-view="table-host"></div></details>
    </section>
    <section class="wm-preset-card wm-preset-result" aria-labelledby="wm-preset-result-title">
      <h2 class="wm-preset-title" id="wm-preset-result-title"><span class="wm-preset-no" data-view="result-number">07</span>检测结果</h2>
      <div data-view="summary" class="wm-preset-summary" aria-live="polite"></div>
      <div data-view="metrics" class="wm-preset-metrics"></div>
    </section>`;

  function renderMethods() {
    DataMarkMethodPicker.render($id('methods'), {
      label: '水印方法', selected: S.methodId, countHost: $id('method-count'),
      items: Object.entries(S.data.methods).map(([id, m]) => ({
        id, name: m.name, access: m.access,
        description: m.description || DataMarkMethodPicker.getDescription?.(id) || '',
      })),
      onChange(id) {
        if (!S.data.methods[id]) return;
        S.methodId = id; S.sample = 0;
        renderMethods(); renderConditions(); renderAll();
      },
    });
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
  function factPred(fact,q) {
    const logps=[q.logp_correct].concat(q.logp_controls || []);let best=0;
    for(let i=1;i<logps.length;i++) if(logps[i]>logps[best]) best=i;
    return {text:(fact.choices || [])[best] ?? '—'};
  }
  function materialRows(c) {
    if(Array.isArray(c.material_examples) && c.material_examples.length)
      return c.material_examples.map((x,i)=>[x.id || '水印数据 '+(i+1),...(x.fields || [])]);
    const e = c.evidence;
    if (e.kind === 'pairs') return e.pairs.map((x) => {
      const repeats = Math.max(1, Number(x.repeats) || 1);
      return [x.doc_id, ['原始观测文本', x.doc_text],
        ...(c.null_mode ? [] : [['实际训练文本（trap ×' + repeats + '）', x.doc_text + Array(repeats).fill(' ' + x.trap).join('')]]),
        [c.null_mode ? '预先生成的 trap（未注入）' : '水印 trap', x.trap], ['非成员对照', x.control_trap],
        ['模型评分（NLL）', '成员 ' + fmt(x.member, 3) + ' / 非成员 ' + fmt(x.control, 3) + ' / Δ ' + fmt(x.delta, 3)]];
    });
    if (e.kind === 'scatter') return e.points.map((x) => [x.doc_id, ['原始观测文本', x.doc_text], ['公开版本', x.public_text], ['私有对照版本', x.private_text], ['模型评分（PPL）', '公开 ' + fmt(x.public_ppl, 3) + ' / 私有 ' + fmt(x.private_ppl, 3)]]);
    if (e.kind === 'facts') return e.facts.map((x) => [x.entity, ['虚构事实', x.fact_sentence], ['检测问题', x.questions[0]?.question], ['该事实的目标答案', x.answer], ['选项评分得到的答案（问法 1）', x.questions[0] ? factPred(x, x.questions[0]).text : '未提供']]);
    if (e.kind === 'cumulative') return [];
    if (e.kind === 'triggers') return [];
    return [];
  }
  function renderMaterial(c) {
    const rows = materialRows(c); S.sample = rows.length ? S.sample % rows.length : 0;
    const row = rows[S.sample];
    $id('material').innerHTML = row ? '<div class="wm-preset-record-label">' + esc(row[0]) + '</div>' + row.slice(1).map(([label, value]) => '<div class="wm-preset-material-item"><span>' + esc(label) + '</span><p>' + esc(value || '未提供') + '</p></div>').join('') : '<p class="wm-preset-hint">该实验未提供训练数据示例；下方可查看检测证据。</p>';
    $id('sample-number').textContent = rows.length ? '材料示例 ' + (S.sample + 1) + ' / ' + rows.length : '无单条示例';
    $id('previous').disabled = rows.length < 2; $id('next').disabled = rows.length < 2;
  }
  function renderEmpty() {
    root.dataset.selected = 'false';
    $id('model').textContent = S.data?.meta?.model || '—';
    $id('dataset').textContent = S.data?.meta?.dataset || '正在读取实验快照…';
    $id('material').innerHTML = '<div class="wm-preset-welcome"><strong>DataMark 数据水印回放</strong><p>选择一种水印方法，查看对应数据、实验条件与检测证据。</p></div>';
    $id('reference').textContent = '';
    $id('condition-note').textContent = '选择方法后，查看对应的预设实验条件与参数。';
    $id('conditions').innerHTML = '';
    $id('params').innerHTML = '';
    $id('summary').textContent = '选择方法后查看检测结果';
    $id('result-number').textContent = '07';
    for (const id of ['intro', 'sample-nav', 'evidence-card', 'metrics']) $id(id).hidden = true;
  }
  function renderAll() {
    if (!S.methodId) { renderEmpty(); return; }
    const { m, c, cond } = current();
    if (!c || !cond || !c.evidence) throw new Error('所选预设缺少实验记录');
    root.dataset.selected = 'true';
    $id('result-number').textContent = '07';
    for (const id of ['intro', 'sample-nav', 'evidence-card', 'metrics']) $id(id).hidden = false;
    $id('model').textContent = S.data.meta.model;
    const materialDescriptions = {
      canary_memory: '内容记忆型：原始文档、注入的 trap 与实际训练文本。',
      version_pair: '版本对照型：原始文档、公开改写与私有对照版本。',
      fictitious_knowledge: '语义知识型：原始文档、注入的虚构事实与实际训练文本。',
      token_statistics: '分布统计型：生成提示与实际用于训练的水印文本。',
      trigger_behavior: '触发行为型：正常样本和两种触发样本的训练指令、输入与标签。',
    };
    $id('intro').textContent = c.null_mode ? '负对照训练数据，未注入水印。' : materialDescriptions[S.methodId] || m.name;
    $id('dataset').textContent = S.methodId === 'token_statistics'
      ? '本方法使用模型生成的合成语料。' : S.data.meta.dataset;
    $id('reference').textContent = '当前：' + m.name + ' · 论文：' + m.reference;
    $id('condition-note').textContent = cond.note || '';
    const params = [['带水印比例 ρ', cond.fraction], ...Object.entries(c.params || {})];
    $id('params').innerHTML = params.map(([label, value]) => '<div><dt>' + esc(label) + '</dt><dd>' + esc(value) + '</dd></div>').join('');
    renderMaterial(c);
    const record = {...c, alpha: DETECTION_ALPHA};
    DataMarkResults.renderEvidence({chart:$id('chart'),table:$id('table-host'),title:$id('view-title'),caption:$id('panel-caption'),note:$id('chart-note'),badge:$id('evidence-badge')},record,{method:m,condition:cond});
    DataMarkResults.renderDetection({summary:$id('summary'),metrics:$id('metrics')},record,{method:m,condition:cond});
  }
  $id('previous').addEventListener('click', () => { if (!S.methodId) return; const { c } = current(); const n = materialRows(c).length; if (n) { S.sample = (S.sample + n - 1) % n; renderMaterial(c); } });
  $id('next').addEventListener('click', () => { if (!S.methodId) return; const { c } = current(); const n = materialRows(c).length; if (n) { S.sample = (S.sample + 1) % n; renderMaterial(c); } });
  async function loadData() {
    root.setAttribute('aria-busy', 'true');
    try {
      const response = await fetch(root.dataset.source || 'real_demo.json', { cache: 'no-store' });
      if (!response.ok) throw new Error('HTTP ' + response.status);
      const data = await response.json();
      if (!data.meta || !Array.isArray(data.meta.conditions) || !Object.keys(data.methods || {}).length) throw new Error('实验快照格式不完整');
      S.data = data;
      const methods = Object.entries(data.methods);
      const preferred = methods.find(([id, method]) => id === 'canary_memory' && method.conditions?.strong?.evidence && data.meta.conditions.some((cond) => cond.id === 'strong'));
      const chosen = preferred || methods.find(([, method]) => data.meta.conditions.some((cond) => method.conditions?.[cond.id]?.evidence));
      if (!chosen) throw new Error('实验快照缺少可展示的证据');
      S.methodId = chosen[0];
      S.condId = chosen[1].conditions.strong?.evidence && data.meta.conditions.some((cond) => cond.id === 'strong') ? 'strong' : data.meta.conditions.find((cond) => chosen[1].conditions[cond.id]?.evidence).id;
      renderMethods(); renderConditions(); renderAll();
      root.dataset.loadState = 'ready';
    } catch (error) {
      root.dataset.loadState = 'error';
      $id('view-title').textContent = '预设实验未加载';
      $id('panel-caption').textContent = '请刷新页面重试。' + (error.message || '无法读取实验快照');
      $id('summary').textContent = '当前没有可回放的数据。';
      $id('condition-note').textContent = '实验快照加载失败，请刷新页面重试。';
      $id('dataset').textContent = '实验快照未加载';
      $id('material').innerHTML = '<div class="wm-preset-welcome"><strong>实验快照加载失败</strong><p>请刷新页面重试。</p></div>';
    } finally { root.setAttribute('aria-busy', 'false'); }
  }

  renderEmpty();
  loadData();
})();
