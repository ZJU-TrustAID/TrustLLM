import { ArrowRight } from 'lucide-react';
import type { DemoScenario, DemoVariant } from '@/lib/demo-types';

const fmt = (value: number | null | undefined) => value == null ? '—' : value.toFixed(2);

export default function DetectionPrinciple({ scenario, variant }: {
  scenario: DemoScenario; variant: DemoVariant;
}) {
  const method = scenario.watermark.type;
  const detection = variant.detection;

  return <section className="ms-panel ms-principle" aria-labelledby="ms-principle-title">
    <div className="ms-panel-head"><span>07</span><h2 id="ms-principle-title">检测原理</h2></div>
    {method === 'UW' ? <>
      <div className="ms-principle-head"><strong>无偏重加权</strong><span>δ-reweight · {scenario.mode === 'preset' ? '教材示意' : '提示词参与检测'}</span></div>
      <div className="ms-uw-scale" role="img" aria-label="原始概率：磷虾 0.5，小鱼 0.3，乌贼 0.2；示意水印码 E 等于 0.65，落在小鱼区间">
        <div className="ms-uw-prob"><span /><span /><span /></div>
        <i style={{ left: '65%' }} /><b style={{ left: '65%' }}>E = 0.65</b>
      </div>
      <div className="ms-uw-legend"><span>磷虾 0.50</span><span>小鱼 0.30</span><span>乌贼 0.20</span></div>
      <div className="ms-principle-formula"><span>水印码 + 原始概率</span><ArrowRight size={15} /><span>词元选择</span><ArrowRight size={15} /><strong>S = Σ sᵢ = {fmt(detection.score_value)}</strong></div>
      <div className="ms-contribution" aria-label={scenario.mode === 'preset' ? '前 24 个示意词元的检测贡献' : '前 24 个检测词元的贡献'}>
        {variant.tokens.filter(token => token.evidence).slice(0, 24).map((token, index) =>
          <span key={index} className={token.evidence! > 0 ? 'ms-up' : 'ms-down'}
            title={`${token.text} · s=${token.evidence! > 0 ? '+' : ''}${fmt(token.evidence)}`} />)}
      </div>
      <p className="ms-principle-note">概率区间取自教材的独立单步示例；{scenario.mode === 'preset' ? 'S 和逐词元贡献是预设示意，阈值未作真实校准。' : 'S 和逐词元贡献来自本次模型检测，p 值上界由累积证据计算。'}</p>
    </> : method === 'SynthID' ? <>
      <div className="ms-principle-head"><strong>分层密钥打分</strong><span>{scenario.watermark.depth ?? 3} 层 · {scenario.watermark.ngram_len ?? 5} 元上下文</span></div>
      <div className="ms-principle-formula"><span>上下文 + 密钥</span><ArrowRight size={15} /><span>逐层 g 值</span><ArrowRight size={15} /><span>重复上下文屏蔽</span><ArrowRight size={15} /><strong>统计 z = {fmt(detection.z_score)}</strong></div>
      <div className="ms-layer-scroll"><table className={`ms-layer-table ${(scenario.watermark.depth ?? 3) > 4 ? 'is-wide' : ''}`}><thead><tr><th>词元</th>
        {Array.from({ length: scenario.watermark.depth ?? 3 }, (_, index) => <th key={index}>g{index + 1}</th>)}
        <th>统计</th></tr></thead><tbody>
        {variant.tokens.filter(token => token.layers?.length).slice(0, 12).map((token, index) =>
          <tr key={index}><th title={token.text ? undefined : '该词元没有独立可见字符'}>{token.text ? token.text.trim() || '空格' : `#${token.position}`}</th>{token.layers!.map((bit, layer) =>
            <td key={layer}><span className={bit ? 'ms-bit ms-bit-on' : 'ms-bit'}>{bit}</span></td>)}
            <td>{token.masked ? '屏蔽' : token.mean_g! > 0.5 ? '计入 +' : '计入 −'}</td></tr>)}
      </tbody></table></div>
      <p className="ms-principle-note">层均值 {fmt(detection.mean_g)} · {detection.num_scored_tokens} 个位置计入统计；起始上下文和重复窗口不计分。{scenario.mode === 'preset' ? '分层值为教学示意。' : '分层值来自本次检测；无独立可见字符的词元以位置编号表示。'}</p>
    </> : <>
      <div className="ms-principle-head"><strong>{method === 'KGW' ? '上下文红绿名单' : '固定红绿名单'}</strong><span>γ = {scenario.watermark.gamma ?? 0.5}</span></div>
      <div className="ms-principle-formula"><span>{method === 'KGW' ? '前一词元 + 密钥' : '固定密钥'}</span><ArrowRight size={15} /><span>绿名单命中</span><ArrowRight size={15} /><strong>z = {fmt(detection.z_score)}</strong></div>
      <div className="ms-principle-count"><span>绿名单比例</span><div><i style={{ width: `${(detection.green_fraction ?? 0) * 100}%` }} /></div><strong>{((detection.green_fraction ?? 0) * 100).toFixed(1)}%</strong></div>
      <p className="ms-principle-note">按密钥重建每个位置的名单，累计命中后与期望比例比较。{scenario.mode === 'preset' ? '当前颜色和分数为示意数据。' : '当前颜色和分数来自本次检测。'}</p>
    </>}
  </section>;
}
