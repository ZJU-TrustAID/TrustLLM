'use client';

import { useEffect, useRef, useState, type ReactNode } from 'react';
import { ChevronDown, Square } from 'lucide-react';
import type { DemoScenario, DemoVariant } from '@/lib/demo-types';
import DetectionPrinciple from './DetectionPrinciple';

type Mode = 'preset' | 'live';
type ExampleLanguage = 'en' | 'zh';
type Defense = 'KGW' | 'Unigram' | 'UW' | 'SynthID';
type LiveDefense = Defense;
type Attack = 'none' | 'LLMP';
type PresetAttack = 'RW' | 'LLMP';
type DefenseParams = { gamma: number; delta: number; z_threshold: number; max_new_tokens: number; ngram_len: number; context_length: number; p_threshold: number };
type AttackParams = { attack_temperature: number; attack_top_p: number; attack_max_new_tokens: number };
type Capabilities = { model: string; watermarks: string[]; attacks: string[] };
type ModelStatus = { service_mode: string; loaded: boolean; active_runs: number };

const api = '/marksec/api/toolkit';
const presetIds = ['kgw-rw', 'kgw-llmp', 'unigram-rw', 'unigram-llmp',
  'uw-rw', 'uw-llmp', 'synthid-rw', 'synthid-llmp'];
const examplePrompts: Record<ExampleLanguage, string> = {
  en: 'In one short paragraph, explain what blue whales eat and how they use baleen to filter krill from seawater.',
  zh: '请用一段话介绍蓝鲸的食物和取食方式。',
};
const methods: { name: Defense; detail: string }[] = [
  { name: 'KGW', detail: '上下文红绿名单' },
  { name: 'Unigram', detail: '固定红绿名单' },
  { name: 'SynthID', detail: '分层密钥打分' },
  { name: 'UW', detail: '无偏重加权' },
];

async function readResponse<T>(response: Response): Promise<T> {
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '请求失败');
  return data as T;
}

function variantName(variant: DemoVariant) {
  const names: Record<string, string> = {
    Watermarked: '水印生成文本', Attacked: '改写攻击文本',
    'After RW Attack': '随机游走改写文本', 'After LLMP Attack': 'LLMP 改写文本',
  };
  return names[variant.label] || variant.label;
}

function annotate(variant: DemoVariant, coloring: boolean, defense: string, illustrative: boolean): ReactNode[] {
  const parts: ReactNode[] = [];
  let cursor = 0;
  for (const [index, token] of variant.tokens.entries()) {
    const position = variant.token_spacing === 'verbatim' ? cursor : variant.text.indexOf(token.text, cursor);
    if (position < 0) break;
    if (position > cursor) parts.push(variant.text.slice(cursor, position));
    const signalClass = defense === 'SynthID' && token.mean_g != null && !token.masked
      ? `ms-synth-level-${Math.round(token.mean_g * 3)}` : `ms-${token.label}`;
    const detail = defense === 'UW' && token.evidence != null
      ? `${illustrative ? '示意贡献' : '检测贡献'} ${token.evidence > 0 ? '+' : ''}${token.evidence.toFixed(2)}`
      : defense === 'SynthID' && token.layers?.length
        ? `分层 ${token.layers.join('/')} · ${token.masked ? '重复上下文屏蔽' : '计入统计'}`
        : { green: '绿名单', red: '红名单', neutral: '不计分', masked: '屏蔽',
          positive: '正向证据', negative: '负向证据' }[token.label];
    parts.push(<span key={index} className={`ms-token ${coloring ? signalClass : ''}`}
      title={`位置 ${token.position ?? index} · ${detail}`}>{token.text}</span>);
    cursor = position + token.text.length;
  }
  if (cursor < variant.text.length) parts.push(variant.text.slice(cursor));
  return parts;
}

function metric(value: number | null | undefined) {
  return value == null ? '—' : value.toFixed(2);
}

function probability(value: number | null | undefined) {
  return value == null ? '—' : value < 0.001 ? value.toExponential(2) : value.toFixed(4);
}

function signalValue(variant: DemoVariant) {
  return variant.detection.score_kind === 'sum'
    ? variant.detection.score_value ?? null : variant.detection.z_score;
}

function signalName(variant: DemoVariant) {
  return variant.detection.score_kind === 'sum' ? 'S' : 'z';
}

function NumericField({ label, min, max, step, value, disabled, onChange }: {
  label: string; min: number; max: number; step: number; value: number;
  disabled: boolean; onChange: (value: number) => void;
}) {
  return <label>{label}<input type="number" min={min} max={max} step={step}
    value={Number.isNaN(value) ? '' : value} disabled={disabled}
    onChange={event => onChange(event.target.value === '' ? NaN : Number(event.target.value))} /></label>;
}

export default function WatermarkWorkbench({ mode: initialMode }: { mode: Mode }) {
  const [mode, setMode] = useState<Mode>(initialMode);
  const [presets, setPresets] = useState<DemoScenario[]>([]);
  const [presetDefense, setPresetDefense] = useState<Defense>('KGW');
  const [presetAttack, setPresetAttack] = useState<PresetAttack>('RW');
  const [capabilities, setCapabilities] = useState<Capabilities | null>(null);
  const [modelStatus, setModelStatus] = useState<ModelStatus | null>(null);
  const [exampleLanguage, setExampleLanguage] = useState<ExampleLanguage>('en');
  const [prompt, setPrompt] = useState(examplePrompts.en);
  const [defense, setDefense] = useState<LiveDefense>('KGW');
  const [methodOpen, setMethodOpen] = useState(false);
  const [attack, setAttack] = useState<Attack>('LLMP');
  const [focusedMethod, setFocusedMethod] = useState<'defense' | 'attack'>('defense');
  const [defenseParams, setDefenseParams] = useState<Record<LiveDefense, DefenseParams>>({
    KGW: { gamma: 0.5, delta: 2, z_threshold: 4, max_new_tokens: 128, ngram_len: 5, context_length: 5, p_threshold: 0.0005 },
    Unigram: { gamma: 0.5, delta: 2, z_threshold: 4, max_new_tokens: 128, ngram_len: 5, context_length: 5, p_threshold: 0.0005 },
    SynthID: { gamma: 0.5, delta: 2, z_threshold: 3, max_new_tokens: 128, ngram_len: 5, context_length: 5, p_threshold: 0.0005 },
    UW: { gamma: 0.5, delta: 2, z_threshold: 4, max_new_tokens: 128, ngram_len: 5, context_length: 5, p_threshold: 0.0005 },
  });
  const [attackParams, setAttackParams] = useState<AttackParams>({
    attack_temperature: 0.7, attack_top_p: 0.9, attack_max_new_tokens: 128,
  });
  const [seed, setSeed] = useState(42);
  const [liveResult, setLiveResult] = useState<DemoScenario | null>(null);
  const [activeVariant, setActiveVariant] = useState(0);
  const [coloring, setColoring] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const runController = useRef<AbortController | null>(null);
  const conversationRef = useRef<HTMLDivElement | null>(null);
  const followReplyRef = useRef(true);

  useEffect(() => {
    const controller = new AbortController();
    Promise.all(presetIds.map(async id => readResponse<DemoScenario>(
      await fetch(`/marksec/demo-data/${id}.json`, { signal: controller.signal }),
    ))).then(data => setPresets(data)).catch(err => {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : '示例加载失败');
    });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (mode !== 'live') return;
    const controller = new AbortController();
    const refresh = async () => {
      try {
        const data = await readResponse<ModelStatus>(await fetch(`${api}/status`, {
          cache: 'no-store', signal: controller.signal,
        }));
        if (!controller.signal.aborted) setModelStatus(data);
      } catch {
        if (!controller.signal.aborted) setModelStatus(null);
      }
    };
    fetch(`${api}/capabilities`, { cache: 'no-store', signal: controller.signal })
      .then(readResponse<Capabilities>)
      .then(data => { if (!controller.signal.aborted) { setCapabilities(data); setError(null); } })
      .catch(err => { if (!controller.signal.aborted) { setCapabilities(null); setError(err instanceof Error ? err.message : '模型服务不可用'); } });
    refresh();
    const timer = setInterval(refresh, 5000);
    return () => { controller.abort(); clearInterval(timer); };
  }, [mode]);

  const selectedPreset = presets.find(item => item.id === `${presetDefense.toLowerCase()}-${presetAttack.toLowerCase()}`);
  const result = mode === 'preset' ? selectedPreset : liveResult;
  const pending = mode === 'live' && running;
  const selectedVariant = result?.variants[activeVariant] || result?.variants[0];
  useEffect(() => {
    const area = conversationRef.current;
    if (mode === 'live' && area && followReplyRef.current) area.scrollTop = area.scrollHeight;
  }, [mode, pending, liveResult]);
  const serviceLabel = mode === 'preset' ? '预设回放 · 不加载模型'
    : modelStatus?.active_runs ? '模型运行中'
    : modelStatus?.service_mode === 'worker' ? '模型待调用 · 无显存驻留'
    : modelStatus ? '模型服务就绪' : '模型服务离线';

  function switchMode(next: Mode) {
    runController.current?.abort();
    followReplyRef.current = true;
    setMode(next);
    setActiveVariant(0);
    setError(null);
    setMethodOpen(false);
  }

  function chooseDefense(name: Defense) {
    setFocusedMethod('defense');
    if (mode === 'preset') setPresetDefense(name);
    else { setDefense(name as LiveDefense); setLiveResult(null); }
    setMethodOpen(false);
    setActiveVariant(0);
  }

  function chooseAttack(name: Attack | PresetAttack) {
    setFocusedMethod('attack');
    if (mode === 'preset') setPresetAttack(name as PresetAttack);
    else { setAttack(name as Attack); setLiveResult(null); }
    setActiveVariant(0);
  }

  function updateDefenseParam(key: keyof DefenseParams, value: number) {
    setDefenseParams(previous => ({ ...previous, [defense]: { ...previous[defense], [key]: value } }));
    setLiveResult(null);
  }

  function updateAttackParam(key: keyof AttackParams, value: number) {
    setAttackParams(previous => ({ ...previous, [key]: value }));
    setLiveResult(null);
  }

  async function run() {
    if (mode !== 'live' || !capabilities || running) return;
    const d = defenseParams[defense];
    const a = attackParams;
    const defenseValid = (defense === 'UW'
      ? Number.isInteger(d.context_length) && d.context_length >= 1 && d.context_length <= 32
        && d.p_threshold > 0 && d.p_threshold < 1
      : defense === 'SynthID'
      ? Number.isInteger(d.ngram_len) && d.ngram_len >= 2 && d.ngram_len <= 8
      : d.gamma > 0 && d.gamma < 1 && d.delta >= 0 && d.delta <= 10)
      && (defense === 'UW' || d.z_threshold >= 0 && d.z_threshold <= 10)
      && Number.isInteger(d.max_new_tokens) && d.max_new_tokens >= 16 && d.max_new_tokens <= 256;
    const attackValid = attack === 'none' || (a.attack_temperature >= 0.1 && a.attack_temperature <= 2
      && a.attack_top_p >= 0.1 && a.attack_top_p <= 1
      && Number.isInteger(a.attack_max_new_tokens) && a.attack_max_new_tokens >= 16 && a.attack_max_new_tokens <= 256);
    if (!prompt.trim() || !defenseValid || !attackValid || !Number.isInteger(seed) || seed < 0 || seed > 2147483647) {
      setError('请检查当前防御、攻击和随机种子参数。');
      return;
    }
    const controller = new AbortController();
    runController.current = controller;
    setError(null);
    setLiveResult(null);
    setRunning(true);
    try {
      const data = await readResponse<DemoScenario>(await fetch(`${api}/run`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt: prompt.trim(), watermark: defense, attack, seed,
          max_new_tokens: d.max_new_tokens,
          ...(defense === 'UW' ? { context_length: d.context_length, p_threshold: d.p_threshold }
            : defense === 'SynthID' ? { ngram_len: d.ngram_len, z_threshold: d.z_threshold }
              : { gamma: d.gamma, delta: d.delta, z_threshold: d.z_threshold }),
          ...(attack === 'LLMP' ? a : {}) }),
        signal: controller.signal,
      }));
      setLiveResult(data);
      setActiveVariant(0);
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : '运行失败');
    } finally {
      runController.current = null;
      setRunning(false);
      fetch(`${api}/status`, { cache: 'no-store' }).then(readResponse<ModelStatus>)
        .then(setModelStatus).catch(() => setModelStatus(null));
    }
  }

  return <div className="ms-workbench">
    <div className="ms-heading"><div><span>MARKSEC / CHAPTER 07</span><h1>文本水印工作台</h1></div><p>水印生成 · 改写攻击 · 检测证据</p></div>
    <nav className="ms-mode-panel" aria-label="选择模式">
      <strong>01 选择模式</strong>
      <div className="ms-mode-actions">
        <button type="button" aria-pressed={mode === 'preset'} onClick={() => switchMode('preset')}>预设回放<small>离线示例</small></button>
        <button type="button" aria-pressed={mode === 'live'} onClick={() => switchMode('live')}>实时模型<small>真实工具包</small></button>
      </div>
      <span className="ms-service" role="status">{serviceLabel}</span>
    </nav>
    <div className="ms-board">
      <section className="ms-panel ms-dialogue" aria-labelledby="ms-dialogue-title">
        <div className="ms-panel-head"><span>02</span><h2 id="ms-dialogue-title">模型问答</h2></div>
        <div className="ms-conversation" ref={conversationRef} aria-live="polite" aria-busy={pending}
          onScroll={event => { const area = event.currentTarget; followReplyRef.current = area.scrollHeight - area.scrollTop - area.clientHeight < 32; }}>
          {result || pending ? <>
            <div className="ms-message ms-message-user" data-group-position="single">
              <span className="ms-message-avatar" aria-hidden="true">你</span>
              <div className="ms-message-content"><small>你</small><p>{result?.prompt || prompt.trim()}</p></div>
            </div>
            <div className="ms-message ms-message-assistant" data-group-position="single">
              <span className="ms-message-avatar" aria-hidden="true">M</span>
              <div className="ms-message-content"><small>{mode === 'preset' ? '预设回答' : '水印模型'}</small>
                {pending ? <div className="ms-message-bubble ms-message-typing" role="status" aria-label="正在生成回复">
                  <i /><i /><i />
                </div> : <p><span className="ms-message-copy">{result?.variants[0]?.text}</span></p>}
              </div>
            </div>
          </> : <p className="ms-empty">暂无模型输出</p>}
        </div>
        {mode === 'live' ? <div className="ms-prompt-form">
          <div className="ms-prompt-head"><label htmlFor="ms-prompt">提示词</label>
            <div className="ms-example-switch" role="group" aria-label="示例语言">
              {(['en', 'zh'] as const).map(language => <button key={language} type="button"
                aria-pressed={exampleLanguage === language} disabled={running}
                onClick={() => { setExampleLanguage(language); setPrompt(examplePrompts[language]); setLiveResult(null); }}>
                {language === 'en' ? 'English' : '中文'}
              </button>)}
            </div>
          </div>
          <textarea id="ms-prompt" value={prompt}
            disabled={running} maxLength={4096}
            onChange={event => { setPrompt(event.target.value); setLiveResult(null); }} />
          <div className="ms-form-bottom"><span>{capabilities?.model || '等待模型服务'}</span>
            <div className="ms-commands">
              {running ? <button className="ms-secondary" type="button" title="停止运行" aria-label="停止运行"
                onClick={() => runController.current?.abort()}><Square size={15} /></button> : null}
              <button className="ms-primary" type="button" disabled={running || !capabilities || !prompt.trim()} onClick={run}>{running ? '运行中…' : '运行工具包'}</button>
            </div>
          </div>
        </div> : null}
      </section>
      <section className="ms-panel ms-method-panel" aria-labelledby="ms-method-title">
        <div className="ms-panel-head"><span>03</span><h2 id="ms-method-title">选择方法</h2></div>
        <div className="ms-method-group"><h3>水印防御</h3>
          <button type="button" className="ms-method-trigger" aria-expanded={methodOpen}
            aria-controls="ms-method-list" disabled={running} onClick={() => setMethodOpen(open => !open)}>
            <span><strong>{mode === 'preset' ? presetDefense : defense}</strong><small>{methods.find(item => item.name === (mode === 'preset' ? presetDefense : defense))?.detail}</small></span>
            <ChevronDown size={17} aria-hidden="true" />
          </button>
          {methodOpen ? <div className="ms-method-drawer" id="ms-method-list" role="group" aria-label="水印方法">
            {methods.map(item => {
              const unavailable = mode === 'live' && !!capabilities && !capabilities.watermarks.includes(item.name);
              return <button type="button" key={item.name} disabled={running || unavailable}
                aria-pressed={(mode === 'preset' ? presetDefense : defense) === item.name}
                onClick={() => chooseDefense(item.name)}><span><strong>{item.name}</strong><small>{item.detail}</small></span>
                <em>{mode === 'preset' ? '教学回放' : unavailable ? '仅回放' : '实时可运行'}</em></button>;
            })}
          </div> : null}
        </div>
        <div className="ms-method-group"><h3>攻击方法</h3><div className="ms-choices ms-attack-choices">
          {(mode === 'preset' ? ['RW', 'LLMP'] : ['none', 'LLMP']).map(name => <button type="button" key={name}
            disabled={running || (mode === 'live' && !!capabilities && !capabilities.attacks.includes(name))}
            aria-pressed={(mode === 'preset' ? presetAttack : attack) === name} onClick={() => chooseAttack(name as Attack | PresetAttack)}>
            <strong>{name === 'none' ? '不攻击' : name === 'RW' ? 'Random Walk' : name}</strong>
          </button>)}
        </div></div>
        <p className="ms-method-meta">{mode === 'preset' ? `${presetDefense} · ${presetAttack} · 示意数据`
          : `${defense} · ${attack === 'none' ? '不攻击' : attack}`}</p>
      </section>
      <section className="ms-panel ms-param-panel" aria-labelledby="ms-params-title">
        <div className="ms-panel-head"><span>04</span><h2 id="ms-params-title">参数配置</h2></div>
        <div className="ms-param-tabs" role="group" aria-label="参数类型">
          <button type="button" aria-pressed={focusedMethod === 'defense'} onClick={() => setFocusedMethod('defense')}>防御参数</button>
          <button type="button" aria-pressed={focusedMethod === 'attack'} onClick={() => setFocusedMethod('attack')}>攻击参数</button>
        </div>
        {mode === 'preset' ? <><dl className="ms-facts">
          {focusedMethod === 'defense' ? <>
            <div><dt>方法</dt><dd>{selectedPreset?.watermark.type || '—'}</dd></div>
            {presetDefense === 'UW' ? <>
              <div><dt>重加权</dt><dd>{selectedPreset?.watermark.scheme ?? '—'}</dd></div>
              <div><dt>上下文词元</dt><dd>{selectedPreset?.watermark.context_length ?? '—'}</dd></div>
              <div><dt>示意 S 阈值</dt><dd>{selectedPreset?.variants[0]?.detection.threshold ?? '—'}</dd></div>
            </> : presetDefense === 'SynthID' ? <>
              <div><dt>n-gram 长度</dt><dd>{selectedPreset?.watermark.ngram_len ?? '—'}</dd></div>
              <div><dt>密钥层数</dt><dd>{selectedPreset?.watermark.depth ?? '—'}</dd></div>
              <div><dt>统计阈值</dt><dd>{selectedPreset?.variants[0]?.detection.threshold ?? '—'}</dd></div>
            </> : <>
              <div><dt>绿色比例 γ</dt><dd>{selectedPreset?.watermark.gamma ?? '—'}</dd></div>
              <div><dt>偏置 δ</dt><dd>{selectedPreset?.watermark.delta ?? '—'}</dd></div>
              <div><dt>检测阈值</dt><dd>{selectedPreset?.variants[0]?.detection.threshold ?? '—'}</dd></div>
            </>}
          </> : <><div><dt>方法</dt><dd>{presetAttack === 'RW' ? 'Random Walk' : 'LLMP'}</dd></div>
            <div><dt>结果类型</dt><dd>固定回放</dd></div></>}
        </dl><p className="ms-param-note">预设参数固定</p></> : <>
          {focusedMethod === 'defense' ? <div className="ms-field-grid">
            {defense === 'UW' ? <>
              <NumericField label="上下文词元" min={1} max={32} step={1} value={defenseParams.UW.context_length} disabled={running} onChange={value => updateDefenseParam('context_length', value)} />
              <NumericField label="p 值阈值" min={0.0001} max={0.1} step={0.0001} value={defenseParams.UW.p_threshold} disabled={running} onChange={value => updateDefenseParam('p_threshold', value)} />
            </> : defense === 'SynthID' ? <NumericField label="n-gram 长度" min={2} max={8} step={1} value={defenseParams.SynthID.ngram_len} disabled={running} onChange={value => updateDefenseParam('ngram_len', value)} /> : <>
              <NumericField label="绿色比例 γ" min={0.01} max={0.99} step={0.01} value={defenseParams[defense].gamma} disabled={running} onChange={value => updateDefenseParam('gamma', value)} />
              <NumericField label="偏置 δ" min={0} max={10} step={0.1} value={defenseParams[defense].delta} disabled={running} onChange={value => updateDefenseParam('delta', value)} />
            </>}
            {defense === 'UW' ? null : <NumericField label="检测阈值" min={0} max={10} step={0.1} value={defenseParams[defense].z_threshold} disabled={running} onChange={value => updateDefenseParam('z_threshold', value)} />}
            <NumericField label="生成长度" min={16} max={256} step={1} value={defenseParams[defense].max_new_tokens} disabled={running} onChange={value => updateDefenseParam('max_new_tokens', value)} />
          </div> : attack === 'LLMP' ? <div className="ms-field-grid">
            <NumericField label="温度" min={0.1} max={2} step={0.1} value={attackParams.attack_temperature} disabled={running} onChange={value => updateAttackParam('attack_temperature', value)} />
            <NumericField label="Top-p" min={0.1} max={1} step={0.05} value={attackParams.attack_top_p} disabled={running} onChange={value => updateAttackParam('attack_top_p', value)} />
            <NumericField label="改写长度" min={16} max={256} step={1} value={attackParams.attack_max_new_tokens} disabled={running} onChange={value => updateAttackParam('attack_max_new_tokens', value)} />
          </div> : <p className="ms-param-note">本次不执行改写</p>}
          <div className="ms-shared-settings"><NumericField label="随机种子" min={0} max={2147483647} step={1}
            value={seed} disabled={running} onChange={value => { setSeed(value); setLiveResult(null); }} /></div>
        </>}
        {error ? <p className="ms-error" role="alert">{error}</p> : null}
      </section>
    </div>
    {result ? <div className="ms-results">
      <section className="ms-panel" aria-labelledby="ms-viz-title">
        <div className="ms-panel-head"><span>05</span><h2 id="ms-viz-title">检测可视化</h2></div>
        {result.variants.map((variant, index) => {
          const detection = variant.detection;
          const isUW = result.watermark.type === 'UW';
          const uwScores = result.variants.map(signalValue).filter((item): item is number => item != null);
          const min = isUW ? Math.min(-8, ...uwScores.map(item => item < 0 ? item * 1.1 : item)) : -4;
          const max = isUW ? Math.max(20, ...uwScores.map(item => item > 0 ? item * 1.1 : item)) : 8;
          const scale = (value: number) => (Math.max(min, Math.min(max, value)) - min) / (max - min) * 100;
          const value = signalValue(variant);
          const zero = scale(0);
          const end = scale(value ?? 0);
          return <div className={`ms-score ${detection.is_watermarked ? '' : 'ms-negative'}`} key={index}>
            <div className="ms-score-top"><span>{variantName(variant)}</span><span>{value == null ? '样本不足' : isUW && mode === 'preset' ? detection.is_watermarked ? '高于示意线' : '低于示意线' : detection.is_watermarked ? '检出水印' : '未检出'}</span></div>
            <div className="ms-track" role="img" aria-label={`${variantName(variant)} ${signalName(variant)} ${metric(value)}`}>
              <span className="ms-zero" style={{ left: `${zero}%` }} />
              <div style={{ left: `${Math.min(zero, end)}%`, width: `${Math.abs(end - zero)}%` }} />
              <i style={{ left: `${scale(detection.threshold ?? (isUW ? 8 : 4))}%` }} />
            </div>
            <div className="ms-score-meta"><span>{signalName(variant)} = {metric(value)}</span><span>阈值 {metric(detection.threshold)} · {detection.num_scored_tokens} token</span></div>
          </div>;
        })}
        <p className="ms-result-note">{mode === 'preset' ? '预设着色和分数为示意数据。'
          : result.variants.length > 1 ? '检测分数由本次生成及改写文本计算。' : '检测分数由本次生成文本计算。'}</p>
      </section>
      <section className="ms-panel" aria-labelledby="ms-output-title">
        <div className="ms-output-head"><div className="ms-panel-head"><span>06</span><h2 id="ms-output-title">输出结果</h2></div>
          <small>{mode === 'preset' ? '预设回放 · 示意数据' : result.model}</small></div>
        <div className="ms-variant-toolbar"><div className="ms-tabs" role="tablist" aria-label="文本变体">
          {result.variants.map((variant, index) => <button key={index} type="button" role="tab"
            aria-selected={index === activeVariant} onClick={() => setActiveVariant(index)}>{variantName(variant)}</button>)}
        </div><label className="ms-color-toggle"><input type="checkbox" checked={coloring} onChange={event => setColoring(event.target.checked)} />
          <span className="ms-viz-swatch" aria-hidden="true"><i /><i /><i /></span>
          <span className="ms-viz-label">检测着色</span>
          <span className="ms-viz-switch" aria-hidden="true"><i /></span>
        </label></div>
        <div className={`ms-token-output${coloring ? ' is-colored' : ''}`}>{selectedVariant ? annotate(selectedVariant, coloring, result.watermark.type, mode === 'preset') : null}</div>
        <p className="ms-token-footer">{selectedVariant?.detection.reason || (selectedVariant
          ? result.watermark.type === 'UW'
            ? `${mode === 'preset' ? '示意 ' : ''}S = ${metric(selectedVariant.detection.score_value)} · ${selectedVariant.detection.p_value == null ? `${selectedVariant.detection.num_scored_tokens} 个词元` : `p ≤ ${probability(selectedVariant.detection.p_value)}`}`
            : result.watermark.type === 'SynthID'
              ? `层均值 ${metric(selectedVariant.detection.mean_g)} · ${metric(selectedVariant.detection.z_score)} z 分数`
              : `${((selectedVariant.detection.green_fraction ?? 0) * 100).toFixed(1)}% 绿色 token · ${metric(selectedVariant.detection.z_score)} z 分数` : '')}</p>
      </section>
      {selectedVariant ? <DetectionPrinciple scenario={result} variant={selectedVariant} /> : null}
    </div> : null}
  </div>;
}
