/* Read-only DataMark teaching replay. No live-model endpoint is used here. */
(() => {
  'use strict';
  const { t, localize, methodName, englishDataset, datasetName } = DM;
  const root = document.getElementById('preset-app');
  if (!root || root.dataset.presetBound) return;
  root.dataset.presetBound = 'true';
  const S = { data: null, methodId: null, condId: 'strong', sample: 0, request: 0 };
  const $id = (id) => root.querySelector('[data-view="' + id + '"]');
  const fmt = (x, d = 2) => (x === null || x === undefined || Number.isNaN(Number(x))) ? '—' : Number(x).toFixed(d);
  const LEGACY_DETECTION_ALPHA = 0.01;
  const TRAINING_LABELS = new Set(['训练样本数', '训练轮数', '学习率', '最大序列长度', '批大小', '梯度累积步数']);
  const esc = (s) => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  const archiveLabels = {
    '带水印比例 ρ': 'Watermark proportion ρ',
    '重复次数': 'Repetitions',
    'trap token 数': 'Trap length (tokens)',
    '训练轮数': 'Training epochs',
    '训练样本数': 'Training examples',
    '批大小': 'Batch size',
    '梯度累积步数': 'Gradient accumulation steps',
    '学习率': 'Learning rate',
    '最大序列长度': 'Maximum sequence length',
    '配对文档数': 'Document pairs',
    '私藏版本数': 'Private versions',
    '窗口 k': 'Window size k',
    '虚构事实数': 'Fictitious facts',
    '虚构实体数': 'Fictitious entities',
    '独立水印训练文本数': 'Standalone watermarked training texts',
    '替换训练文本数': 'Training texts replaced',
    '单条改写 token 上限': 'Maximum tokens per rewrite',
    '读取输入 token 数': 'Reading input tokens',
    '原文训练样本': 'Original training samples',
    '触发训练样本': 'Trigger training samples',
    '参考训练样本': 'Reference training samples',
    '每组验证样本': 'Verification samples per group',
    '水印文本数': 'Watermarked texts',
    '控制密钥数': 'Control keys',
    '干净样本': 'Clean samples',
    '投毒样本': 'Poisoned samples',
    '原始数据': 'Original text',
    '原始观测文本': 'Original observation text',
    '原始文本': 'Original text',
    '水印内容': 'Watermark content',
    '训练文本': 'Training text',
    '负对照训练文本': 'Negative-control training text',
    '公开版训练文本': 'Public version used for training',
    '私有版对照文本': 'Private control text',
    '虚构实体': 'Fictitious entity',
    '目标属性': 'Target attributes',
    '独立水印文档': 'Standalone watermarked document',
    '独立水印训练文本': 'Standalone watermarked training text',
    '注入的虚构事实': 'Injected fictitious fact',
    '水印改写训练文本': 'Watermarked rewrite used for training',
    '水印训练文本': 'Watermarked training text',
    '实际训练文本': 'Actual training text',
    '生成提示': 'Generation prompt',
    '正常原文训练文本': 'Original text used for training',
    '训练提示': 'Training prompt',
    '训练标签': 'Training label',
    '样本类型': 'Sample type',
    '训练指令': 'Training instruction',
    '训练输入': 'Training input',
    '正常训练样本': 'Standard training sample',
    '输入触发训练样本': 'Input-trigger training sample',
    '指令触发训练样本': 'Instruction-trigger training sample',
    '预先生成的 trap（未注入）': 'Pre-generated trap (not injected)',
    '水印 trap': 'Watermark trap',
    '非成员对照': 'Non-member control',
    '模型评分（NLL）': 'Model score (NLL)',
    '公开版本': 'Public version',
    '私有对照版本': 'Private control version',
    '模型评分（PPL）': 'Model score (PPL)',
    '虚构事实': 'Fictitious fact',
    '检测问题': 'Verification question',
    '该事实的目标答案': 'Target answer',
    '选项评分得到的答案（问法 1）': 'Highest-scoring answer (wording 1)',
  };
  function archiveLabel(value) {
    const label = String(value ?? '');
    if (Object.hasOwn(archiveLabels, label)) return t(label, archiveLabels[label]);
    const numbered = /^(私藏对照|训练样本|水印数据) (\d+)$/.exec(label);
    if (!numbered) return label;
    const prefix = { '私藏对照': 'Private control', '训练样本': 'Training sample', '水印数据': 'Watermarked sample' };
    return t(label, prefix[numbered[1]] + ' ' + numbered[2]);
  }
  function current() { const m = S.data.methods[S.methodId]; return { m, c: m.conditions?.[S.condId], cond: S.data.meta.conditions.find((x) => x.id === S.condId) }; }

  root.innerHTML = `
    <div class="wm-preset-config-grid" data-view="configuration-grid">
    <div class="wm-preset-config-left">
    <section class="wm-preset-card wm-preset-input" aria-labelledby="wm-preset-input-title">
      <div class="wm-preset-input-body">
        <h2 class="wm-preset-title" id="wm-preset-input-title"><span class="wm-preset-no">02</span>${t('待保护数据', 'Protected Data')}</h2>
        <select class="wm-preset-dataset-select" data-view="dataset-select" aria-label="${t('待保护数据集', 'Protected dataset')}">
          <option value="builtin">${esc(localize('凤尾鱼观测集'))}</option>
          <option value="bundled-e79409f17763ea3a">${esc(localize('三国演义'))}</option>
          <option value="${englishDataset}">${esc(datasetName(englishDataset))}</option>
        </select>
      </div>
    </section>
    <section class="wm-preset-card wm-preset-methods" aria-labelledby="wm-preset-method-title">
      <div class="wm-preset-card-head"><h2 class="wm-preset-title" id="wm-preset-method-title"><span class="wm-preset-no">03</span>${t('方法选择', 'Method Selection')}</h2><span class="method-count" data-view="method-count"></span></div>
      <div data-view="methods" class="wm-preset-method-list"></div>
    </section>
    </div>
    <section class="wm-preset-card wm-preset-params wm-preset-parameter-details" aria-labelledby="wm-preset-params-title">
      <h2 class="wm-preset-title" id="wm-preset-params-title"><span class="wm-preset-no">04</span>${t('参数设置', 'Parameter Settings')}</h2>
      <div class="parameter-body parameter-sections">
        <section>
          <h3>${t('实验设置', 'Experiment Settings')}</h3>
          <div data-view="conditions" class="presets wm-preset-conditions" role="group" aria-label="${t('选择回放实验条件', 'Select a replay condition')}"></div>
          <dl data-view="experiment-settings" class="wm-preset-kv compact-fields preset-shared-fields"></dl>
        </section>
        <section>
          <h3>${t('方法参数', 'Method Parameters')}</h3>
          <dl data-view="params" class="wm-preset-kv compact-fields"></dl>
        </section>
        <details data-view="training" class="preset-training" hidden>
          <summary>${t('训练设置', 'Training Settings')}</summary>
          <dl data-view="training-settings" class="wm-preset-kv compact-fields preset-shared-fields"></dl>
        </details>
      </div>
    </section>
    </div>
    <section class="wm-preset-card wm-preset-material-card" data-view="material-card" aria-labelledby="wm-preset-material-title">
      <h2 class="wm-preset-title" id="wm-preset-material-title"><span class="wm-preset-no">05</span>${t('水印数据示例', 'Watermarked Data Examples')}</h2>
      <div class="wm-preset-material" data-view="material"></div>
      <div class="wm-preset-sample-nav" data-view="sample-nav" hidden><button type="button" data-view="previous" aria-label="${t('上一个材料示例', 'Previous example')}" disabled>←</button><span data-view="sample-number">—</span><button type="button" data-view="next" aria-label="${t('下一个材料示例', 'Next example')}" disabled>→</button></div>
    </section>
    <section class="wm-preset-card wm-preset-evidence" data-view="evidence-card" aria-labelledby="wm-preset-evidence-title" hidden>
      <div class="wm-preset-card-head"><h2 class="wm-preset-title" id="wm-preset-evidence-title"><span class="wm-preset-no">06</span>${t('输出结果', 'Results')}</h2><span data-view="evidence-badge" class="wm-preset-badge">${t('预设实验快照', 'Preset experiment snapshot')}</span></div>
      <h3 data-view="view-title" class="wm-preset-chart-title">${t('正在读取证据…', 'Loading evidence…')}</h3>
      <p data-view="panel-caption" class="wm-preset-hint" hidden></p>
      <div class="wm-preset-chart-wrap"><svg data-view="chart" class="wm-preset-chart" viewBox="0 0 900 480" preserveAspectRatio="xMidYMid meet" role="img" aria-label="${t('已完成真实实验的证据图', 'Evidence chart from a completed experiment')}"></svg></div>
      <p data-view="chart-note" class="wm-preset-hint" hidden></p>
      <details class="wm-preset-details"><summary>${t('证据明细', 'Evidence Details')}</summary><div data-view="table-host"></div></details>
    </section>
    <section class="wm-preset-card wm-preset-result" aria-labelledby="wm-preset-result-title">
      <h2 class="wm-preset-title" id="wm-preset-result-title"><span class="wm-preset-no" data-view="result-number">07</span>${t('检测结果', 'Detection Result')}</h2>
      <div data-view="summary" class="wm-preset-summary" aria-live="polite"></div>
      <div data-view="metrics" class="wm-preset-metrics"></div>
    </section>`;

  function renderMethods() {
    DataMarkMethodPicker.render($id('methods'), {
      label: t('水印方法', 'Watermarking methods'), selected: S.methodId, countHost: $id('method-count'),
      items: Object.entries(S.data.methods).map(([id, m]) => ({
        id, name: m.name, access: m.access,
      })),
      onChange(id) {
        if (!S.data?.methods[id]) return;
        S.methodId = id; S.sample = 0;
        renderMethods(); renderConditions(); renderAll();
      },
    });
  }
  function renderConditions() {
    const host = $id('conditions'); host.innerHTML = '';
    for (const cond of S.data.meta.conditions) {
      const btn = document.createElement('button'); btn.type = 'button'; btn.className = 'chip-btn'; btn.dataset.condition = cond.id;
      btn.classList.toggle('on', cond.id === S.condId);
      btn.setAttribute('aria-pressed', String(cond.id === S.condId));
      btn.textContent = localize(cond.label);
      btn.addEventListener('click', () => { S.condId = cond.id; S.sample = 0; renderConditions(); renderAll(); }); host.appendChild(btn);
    }
  }
  function factPred(fact,q) {
    const logps=[q.logp_correct].concat(q.logp_controls || []);let best=0;
    for(let i=1;i<logps.length;i++) if(logps[i]>logps[best]) best=i;
    return {text:(fact.choices || [])[best] ?? '—'};
  }
  function materialRows(c) {
    if (c?.status === 'pending' || !c?.evidence) return [];
    if(Array.isArray(c.material_examples) && c.material_examples.length)
      return c.material_examples.map((x,i)=>[x.id || '水印数据 '+(i+1),...(x.fields || [])]);
    const e = c.evidence;
    if (e.kind === 'pairs') return e.pairs.map((x) => {
      const { original, training } = DataMarkResults.canaryMaterial(x);
      return [x.doc_id, ['原始文本', original],
        ...(c.null_mode ? [] : [['训练文本', training]]),
        [c.null_mode ? '预先生成的 trap（未注入）' : '水印 trap', x.trap], ['非成员对照', x.control_trap],
        ['模型评分（NLL）', t('成员 ', 'Member ') + fmt(x.member, 3) + t(' / 非成员 ', ' / Non-member ') + fmt(x.control, 3) + ' / Δ ' + fmt(x.delta, 3)]];
    });
    if (e.kind === 'scatter') return e.points.map((x) => [x.doc_id, ['原始文本', x.doc_text], ['公开版本', x.public_text], ['私有对照版本', x.private_text], ['模型评分（PPL）', t('公开 ', 'Public ') + fmt(x.public_ppl, 3) + t(' / 私有 ', ' / Private ') + fmt(x.private_ppl, 3)]]);
    if (e.kind === 'facts') return e.facts.map((x) => [x.entity, ['虚构事实', x.fact_sentence], ['检测问题', x.questions[0]?.question], ['该事实的目标答案', x.answer], ['选项评分得到的答案（问法 1）', x.questions[0] ? factPred(x, x.questions[0]).text : undefined]]);
    if (e.kind === 'cumulative') return [];
    if (e.kind === 'triggers') return [];
    return [];
  }
  function renderMaterial(c) {
    const rows = materialRows(c); S.sample = rows.length ? S.sample % rows.length : 0;
    const row = rows[S.sample];
    const archive = c.material_examples?.[S.sample];
    const sample = row ? DataMarkResults.renderMaterialSample(S.methodId, row, c.evidence, archiveLabel, archive) : '';
    const token = S.methodId === 'token_statistics' && !archive?.token_scores ? DataMarkResults.renderTokenMaterial(c.evidence, S.sample) : '';
    $id('material').innerHTML = (sample + token) || '<p class="wm-preset-hint">' + esc(t('该实验未提供训练数据示例；下方可查看检测证据。', 'Training examples are unavailable for this experiment. See the detection evidence below.')) + '</p>';
    $id('sample-number').textContent = rows.length ? t('材料示例 ', 'Example ') + (S.sample + 1) + ' / ' + rows.length : t('无单条示例', 'No examples');
    $id('previous').disabled = rows.length < 2; $id('next').disabled = rows.length < 2;
  }
  function clearResult(message) {
    for (const id of ['material-card', 'sample-nav', 'evidence-card', 'metrics']) $id(id).hidden = true;
    for (const id of ['material', 'chart', 'table-host', 'metrics']) $id(id).innerHTML = '';
    for (const id of ['view-title', 'panel-caption', 'chart-note', 'evidence-badge']) $id(id).textContent = '';
    const summary = $id('summary');
    summary.setAttribute('data-decision', 'unknown');
    summary.textContent = message;
  }
  function clearDataset(message) {
    root.dataset.selected = 'false';
    $id('method-count').textContent = '';
    $id('result-number').textContent = '07';
    for (const id of ['methods', 'conditions', 'params', 'experiment-settings', 'training-settings']) $id(id).innerHTML = '';
    $id('training').hidden = true;
    clearResult(message);
  }
  function renderAll() {
    const { m, c, cond } = current();
    root.dataset.selected = 'true';
    const bookReplay = S.data.meta.dataset_id && S.data.meta.dataset_id !== 'builtin';
    const alpha = bookReplay || c?.provenance?.protocol === 'qwen35-4b-refresh-v1' ? c?.alpha : LEGACY_DETECTION_ALPHA;
    const fractionLabel = S.methodId === 'trigger_behavior' ? t('辅助样本比例 ρ', 'Auxiliary sample fraction ρ') : t('带水印比例 ρ', 'Watermark fraction ρ');
    const experiment = [[fractionLabel, cond.fraction]];
    if (c?.seeds?.length === 1) experiment.push([t('随机种子', 'Random seed'), c.seeds[0].seed]);
    experiment.push([t('显著性水平 α', 'Significance level α'), alpha]);
    const describe = rows => rows.map(([label, value]) => '<div><dt>' + esc(archiveLabel(label)) + '</dt><dd>' + esc(value ?? '—') + '</dd></div>').join('');
    const params = Object.entries(c?.params || {});
    const training = params.filter(([label]) => TRAINING_LABELS.has(label));
    $id('experiment-settings').innerHTML = describe(experiment);
    $id('params').innerHTML = describe(params.filter(([label]) => !TRAINING_LABELS.has(label)));
    $id('training-settings').innerHTML = describe(training);
    $id('training').hidden = !training.length;
    if (c?.status === 'pending' || !c?.evidence) {
      clearResult(t('此实验待更新。回放结果将在该实验完成后发布。', 'This replay will be published when the experiment finishes.'));
      return;
    }
    for (const id of ['material-card', 'sample-nav', 'evidence-card', 'metrics']) $id(id).hidden = false;
    renderMaterial(c);
    const record = bookReplay || c.provenance?.protocol === 'qwen35-4b-refresh-v1'
      ? c : {...c, alpha: LEGACY_DETECTION_ALPHA};
    const options = { methodId: S.methodId, method: { ...m, name: methodName(S.methodId, m.name) },
      condition: { ...cond, label: localize(cond.label) } };
    DataMarkResults.renderEvidence({chart:$id('chart'),table:$id('table-host'),title:$id('view-title'),caption:$id('panel-caption'),note:$id('chart-note'),badge:$id('evidence-badge')},record,options);
    DataMarkResults.renderDetection({summary:$id('summary'),metrics:$id('metrics')},record,options);
  }
  $id('previous').addEventListener('click', () => { if (!S.data) return; const { c } = current(); const n = materialRows(c).length; if (n) { S.sample = (S.sample + n - 1) % n; renderMaterial(c); } });
  $id('next').addEventListener('click', () => { if (!S.data) return; const { c } = current(); const n = materialRows(c).length; if (n) { S.sample = (S.sample + 1) % n; renderMaterial(c); } });
  async function loadData(datasetId, fallBackToBuiltin = false) {
    const request = ++S.request;
    S.data = null;
    S.sample = 0;
    root.dataset.loadState = 'loading';
    root.setAttribute('aria-busy', 'true');
    clearDataset(t('正在读取预设实验。', 'Loading preset experiments.'));
    try {
      const source = root.dataset.source || 'api/replay';
      const url = datasetId === 'builtin' ? source : source + '?dataset_id=' + encodeURIComponent(datasetId);
      const response = await DM.fetch(url, { cache: 'no-store' });
      if (request !== S.request) return;
      if (fallBackToBuiltin && [400, 404].includes(response.status)) {
        $id('dataset-select').value = 'builtin';
        return loadData('builtin');
      }
      if (!response.ok) throw new Error('HTTP ' + response.status);
      const data = await response.json();
      if (request !== S.request) return;
      if (!Array.isArray(data.meta?.conditions) || !data.meta.conditions.length || !Object.keys(data.methods || {}).length ||
          (data.meta.dataset_id || 'builtin') !== datasetId) throw new Error(t('实验快照格式不完整', 'Invalid experiment snapshot'));
      S.data = data;
      if (!data.methods[S.methodId]) S.methodId = data.methods.canary_memory ? 'canary_memory' : Object.keys(data.methods)[0];
      if (!data.meta.conditions.some((cond) => cond.id === S.condId)) S.condId = data.meta.conditions[0].id;
      renderMethods(); renderConditions(); renderAll();
      root.dataset.loadState = 'ready';
    } catch {
      if (request !== S.request) return;
      S.data = null;
      root.dataset.loadState = 'error';
      clearDataset(t('当前没有可回放的数据。请切换数据集或刷新页面重试。', 'Replay data is unavailable. Choose another dataset or reload the page.'));
    } finally {
      if (request === S.request) root.setAttribute('aria-busy', 'false');
    }
  }

  const defaultDataset = DM.en ? englishDataset : 'builtin';
  $id('dataset-select').value = defaultDataset;
  $id('dataset-select').addEventListener('change', (event) => loadData(event.target.value));
  loadData(defaultDataset, DM.en);
})();
