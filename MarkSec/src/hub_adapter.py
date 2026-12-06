"""Hub adapter: run one text-watermark demo job from a unified YAML.

Invoked by the TrustLLM hub as a subprocess inside this package's own
environment::

    python -m src.hub_adapter --config <hub.yaml> --output-dir <session dir>

The adapter is a thin wrapper around :class:`src.api.engine.ToolkitEngine` —
the same engine behind the HTTP toolkit API — so batch runs stay consistent
with the interactive workbench: independently selected watermark generation,
optional LLMP rewriting, and method-specific detection on each returned text.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from src.model_paths import use_default_hf_endpoint

load_dotenv()
use_default_hf_endpoint()

WATERMARKS = ("KGW", "Unigram", "SynthID", "UW")
ATTACKS = ("none", "LLMP", "SIRA", "SA")
DEFAULT_MAX_NEW_TOKENS = 128
MIN_MAX_NEW_TOKENS = 16
MAX_MAX_NEW_TOKENS = 256
DEFAULT_SEED = 42
MAX_SEED = 2**31 - 1
LANGUAGES = {'zh', 'en'}
METHOD_NAMES = {
    'KGW': {'zh': '上下文红绿名单', 'en': 'Context-seeded green/red list'},
    'Unigram': {'zh': '固定红绿名单', 'en': 'Fixed green/red list'},
    'SynthID': {'zh': '分层密钥打分', 'en': 'Layered secret-key scoring'},
    'UW': {'zh': '无偏重加权', 'en': 'Unbiased reweighting'},
}
ERRORS_EN = {
    '示例语言只能是 English 或 中文': 'Example language must be English or Chinese.',
    '缺少提示词（chapter_params.prompt）': 'Prompt is missing (chapter_params.prompt).',
    '生成长度、随机种子和方法参数必须是有效数字': 'Generation length, random seed, and method parameters must be valid numbers.',
    '水印参数需满足 0<gamma<1、0≤delta≤10、0≤z_threshold≤10': 'Watermark parameters must satisfy 0<gamma<1, 0≤delta≤10, and 0≤z_threshold≤10.',
    'SynthID 参数需满足 2≤ngram_len≤8、0≤z_threshold≤10': 'SynthID parameters must satisfy 2≤ngram_len≤8 and 0≤z_threshold≤10.',
    'UW 参数需满足 1≤context_length≤32、0<p_threshold<1': 'UW parameters must satisfy 1≤context_length≤32 and 0<p_threshold<1.',
    'LLMP 参数需满足 0.1≤temperature≤2、0.1≤top_p≤1': 'LLMP parameters must satisfy 0.1≤temperature≤2 and 0.1≤top_p≤1.',
    'SA 参数需满足 2≤Top-k≤100、0<α≤5、8≤校准样本数≤200': 'SA parameters must satisfy 2≤Top-k≤100, 0<α≤5, and 8≤calibration samples≤200.',
    '缺少 models.default（生成模型）': 'YAML is missing models.default (generation model).',
}

def _language(common=None):
    value = (common or {}).get('lang') or os.environ.get('TRUSTLLM_LANG', 'zh')
    return value if value in LANGUAGES else 'zh'

def _english_error(message):
    if message in ERRORS_EN:
        return ERRORS_EN[message]
    match = re.fullmatch(r'未知水印算法: (.+)（可选 (.+)）', message)
    if match:
        return f'Unknown watermark method: {match.group(1)}. Choose from {match.group(2)}.'
    match = re.fullmatch(r'未知擦除方法: (.+)（当前支持 (.+)）', message)
    if match:
        return f'Unknown erasure method: {match.group(1)}. Supported methods: {match.group(2)}.'
    match = re.fullmatch(r'max_new_tokens 需在 (.+) 之间', message)
    if match:
        return f'max_new_tokens must be between {match.group(1)}.'
    match = re.fullmatch(r'seed 需在 (.+) 之间', message)
    if match:
        return f'seed must be between {match.group(1)}.'
    if message.startswith('参数或上下文不满足要求: '):
        return 'Parameters or context are invalid: ' + message.split(': ', 1)[1]
    if message.startswith('模型执行失败: '):
        return 'Model execution failed: ' + message.split(': ', 1)[1]
    if message.startswith('读取配置失败: '):
        return 'Failed to read configuration: ' + message.split(': ', 1)[1]
    return message
EXAMPLE_PROMPTS = {
    "en": "In one short paragraph, explain what blue whales eat and how they use baleen to filter krill from seawater.",
    "zh": "请用一段话介绍蓝鲸的食物和取食方式。",
}


def _load_config(path: Path) -> dict[str, Any]:
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError(f"配置必须是映射: {path}")
    return config


def _entry_string(entry: dict[str, Any]) -> str:
    if entry.get("source") == "local_path":
        return str(entry["path"])
    if entry.get("source") == "hf":
        return str(entry["repo"])
    raise ValueError("文本水印不支持 API 模型源，请使用本地路径或 HuggingFace 仓库 ID")


def _write_result(output_dir: Path, payload: dict[str, Any]) -> None:
    (output_dir / "result.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _fail(output_dir: Path, message: str) -> int:
    language = _language()
    if language == 'en':
        message = _english_error(message)
    title = 'Failure reason' if language == 'en' else '失败原因'
    _write_result(
        output_dir,
        {
            'status': 'failed',
            'summary': message,
            'blocks': [{'type': 'markdown', 'title': title, 'content': message}],
            'artifacts': [],
        },
    )
    print(f"[hub-adapter] {'failed' if language == 'en' else '失败'}: {message}", file=sys.stderr)
    return 2

def load_engine(settings):
    """Build the toolkit engine from settings (model loads lazily on first run)."""
    from src.api.engine import ToolkitEngine

    return ToolkitEngine(settings)


def _run_params(params: dict[str, Any], common: dict[str, Any], output_dir: Path) -> dict[str, Any] | int:
    language = {"English": "en", "中文": "zh", "en": "en", "zh": "zh"}.get(
        str(params.get("example_language") or "English")
    )
    if language is None:
        return _fail(output_dir, "示例语言只能是 English 或 中文")
    prompt_value = params.get("prompt")
    if prompt_value is None:
        prompt_value = params.get(f"prompt_{language}")
    if prompt_value is None and "example_language" in params:
        prompt_value = EXAMPLE_PROMPTS[language]
    prompt = str(prompt_value or "").strip()
    if not prompt:
        return _fail(output_dir, "缺少提示词（chapter_params.prompt）")
    watermark = str(params.get("watermark") or "KGW")
    if watermark not in WATERMARKS:
        return _fail(output_dir, f"未知水印算法: {watermark}（可选 {' / '.join(WATERMARKS)}）")
    attack = str(params.get("attack") or "LLMP")
    if attack not in ATTACKS:
        return _fail(output_dir, f"未知擦除方法: {attack}（当前支持 {' / '.join(ATTACKS)}）")
    if attack == 'SA' and watermark not in ('KGW', 'Unigram'):
        return _fail(output_dir, 'SA 当前交互实现支持 KGW / Unigram。')
    try:
        max_new_tokens = int(params.get("max_new_tokens", DEFAULT_MAX_NEW_TOKENS))
        # 随机种子以顶栏公共参数为准；兼容手写 YAML 里遗留的 chapter_params.seed。
        seed = int(params.get("seed") if params.get("seed") is not None else common.get("seed", DEFAULT_SEED))
        attack_temperature = float(params.get("attack_temperature", 0.7))
        attack_top_p = float(params.get("attack_top_p", 0.9))
        attack_max_new_tokens = int(params.get("attack_max_new_tokens", max_new_tokens))
        if attack == 'SIRA':
            attack_max_new_tokens = int(params.get('sira_max_new_tokens', attack_max_new_tokens))
        self_information_threshold = float(params.get('self_information_threshold', 30))
        k_top_tokens = int(params.get('k_top_tokens', 10))
        alpha_smoothness = float(params.get('alpha_smoothness', 1))
        confidence_norm_samples = int(params.get('confidence_norm_samples', 32))
        if watermark in ("KGW", "Unigram"):
            prefix = watermark.lower()
            method_params = {
                "gamma": float(params.get(f"{prefix}_gamma", params.get("gamma", 0.5))),
                "delta": float(params.get(f"{prefix}_delta", params.get("delta", 2.0))),
                "z_threshold": float(params.get(f"{prefix}_z_threshold", params.get("z_threshold", 4.0))),
            }
        elif watermark == "SynthID":
            method_params = {
                "ngram_len": int(params.get("ngram_len", 5)),
                "z_threshold": float(params.get("synthid_z_threshold", params.get("z_threshold", 3.0))),
            }
        else:
            method_params = {
                "context_length": int(params.get("context_length", 5)),
                "p_threshold": float(params.get("p_threshold", 0.0005)),
            }
    except (TypeError, ValueError):
        return _fail(output_dir, "生成长度、随机种子和方法参数必须是有效数字")
    if not MIN_MAX_NEW_TOKENS <= max_new_tokens <= MAX_MAX_NEW_TOKENS:
        return _fail(output_dir, f"max_new_tokens 需在 {MIN_MAX_NEW_TOKENS}–{MAX_MAX_NEW_TOKENS} 之间")
    if not 0 <= seed <= MAX_SEED:
        return _fail(output_dir, f"seed 需在 0–{MAX_SEED} 之间")
    if watermark in ("KGW", "Unigram") and not (
        0 < method_params["gamma"] < 1 and 0 <= method_params["delta"] <= 10
        and 0 <= method_params["z_threshold"] <= 10
    ):
        return _fail(output_dir, "水印参数需满足 0<gamma<1、0≤delta≤10、0≤z_threshold≤10")
    if watermark == "SynthID" and not (
        2 <= method_params["ngram_len"] <= 8 and 0 <= method_params["z_threshold"] <= 10
    ):
        return _fail(output_dir, "SynthID 参数需满足 2≤ngram_len≤8、0≤z_threshold≤10")
    if watermark == "UW" and not (
        1 <= method_params["context_length"] <= 32 and 0 < method_params["p_threshold"] < 1
    ):
        return _fail(output_dir, "UW 参数需满足 1≤context_length≤32、0<p_threshold<1")
    if not 0.1 <= attack_temperature <= 2 or not 0.1 <= attack_top_p <= 1:
        return _fail(output_dir, "LLMP 参数需满足 0.1≤temperature≤2、0.1≤top_p≤1")
    if not MIN_MAX_NEW_TOKENS <= attack_max_new_tokens <= MAX_MAX_NEW_TOKENS:
        return _fail(output_dir, "attack_max_new_tokens 需在 16–256 之间")
    if attack == 'SIRA' and not 1 <= self_information_threshold <= 99:
        return _fail(output_dir, 'SIRA 自信息百分位需在 1–99 之间')
    if attack == 'SA' and not (2 <= k_top_tokens <= 100 and 0 < alpha_smoothness <= 5 and 8 <= confidence_norm_samples <= 200):
        return _fail(output_dir, 'SA 参数需满足 2≤Top-k≤100、0<α≤5、8≤校准样本数≤200')
    return {
        "prompt": prompt, "watermark": watermark, "attack": attack,
        "max_new_tokens": max_new_tokens, "seed": seed,
        **method_params,
        "attack_temperature": attack_temperature, "attack_top_p": attack_top_p,
        "attack_max_new_tokens": attack_max_new_tokens,
        **({'self_information_threshold': self_information_threshold} if attack == 'SIRA' else {}),
        **({'k_top_tokens': k_top_tokens, 'alpha_smoothness': alpha_smoothness,
            'confidence_norm_samples': confidence_norm_samples} if attack == 'SA' else {}),
    }


def _verdict(detection: dict[str, Any], language: str = 'zh') -> str:
    if _statistic(detection) is None:
        return 'Too few scoreable tokens' if language == 'en' else 'token 不足，无法判定'
    if language == 'en':
        return 'Watermark detected' if detection.get('is_watermarked') else 'Below threshold'
    return '检出水印' if detection.get('is_watermarked') else '低于阈值'

def _statistic(detection: dict[str, Any]) -> float | None:
    return (detection.get("score_value") if detection.get("score_kind") == "sum"
            else detection.get("z_score"))


def _stat_name(detection: dict[str, Any]) -> str:
    return "S" if detection.get("score_kind") == "sum" else "z"


def _format_score(detection: dict[str, Any]) -> str:
    value = _statistic(detection)
    return "—" if value is None else f"{float(value):.2f}"


def _conclusion(scenario: dict[str, Any], language: str = 'zh') -> str:
    watermarked = scenario['variants'][0]
    attacked = scenario['variants'][1] if len(scenario['variants']) > 1 else None
    attacked_detection = attacked.get('detection') if attacked is not None else None
    attacked_score = _statistic(attacked_detection) if attacked_detection is not None else None
    source_detection = watermarked['detection']
    source_score = _statistic(source_detection)
    score_name = _stat_name(source_detection)
    if source_score is None:
        return ('The watermarked text has too few scoreable tokens to reach a conclusion. Increase the generation limit and try again.'
                if language == 'en' else '水印文本的可计分 token 不足，无法得出结论；可增大生成长度上限后重试。')
    attack_name = (scenario.get('attack') or {}).get('type', 'LLMP')
    lines = []
    if language == 'en':
        if source_detection.get('is_watermarked'):
            lines.append(f'The watermark in the generated text was detected by the {score_name} score.')
        else:
            lines.append(f'The generated text did not pass the {score_name} score threshold; text length or randomness may affect the result.')
        if attacked is None:
            lines.append('No erasure method was selected; only generation and detection were run.')
        elif attacked_score is None:
            lines.append(f'The {attack_name} output had too few scoreable tokens and was excluded from the comparison.')
        elif attacked_detection.get('is_watermarked'):
            lines.append(f'After {attack_name} erasure, the {score_name} score changed from {source_score:.2f} to {attacked_score:.2f}; the watermark remained detectable.')
        else:
            lines.append(f'After {attack_name} erasure, the {score_name} score changed from {source_score:.2f} to {attacked_score:.2f}; the rewrite weakened the watermark signal.')
        lines.append('A single demonstration does not establish statistical detection performance. Use the MarkSec CLI benchmark for batch experiments.')
        return ' '.join(lines)
    if source_detection.get('is_watermarked'):
        lines.append(f'水印生成文本通过了 {score_name} 分数检测，说明嵌入的水印信号可在文本中被检出。')
    else:
        lines.append(f'水印生成文本未通过 {score_name} 分数检测（可能受文本长度或随机性影响），可增大生成长度或调整 seed 重试。')
    if attacked is None:
        lines.append('本次未选择擦除方法，仅检查水印生成和检测。')
    elif attacked_score is None:
        lines.append(f'{attack_name} 擦除文本 token 不足，未参与检测对比。')
    elif attacked_detection.get('is_watermarked'):
        lines.append(f'{attack_name} 擦除后 {score_name} 分数由 {source_score:.2f} 变为 {attacked_score:.2f}，水印信号在改写后仍被检出。')
    else:
        lines.append(f'{attack_name} 擦除后 {score_name} 分数由 {source_score:.2f} 变为 {attacked_score:.2f}，改写削弱了水印信号（这正是溯源攻击要利用的性质）。')
    lines.append('注意：单次演示不代表统计意义上的检测性能，批量实验请使用 marksec CLI 基准引擎。')
    return ' '.join(lines)

def _scenario_blocks(scenario: dict[str, Any], language: str = 'zh') -> list[dict[str, Any]]:
    english = language == 'en'
    wm_info = scenario.get('watermark') or {}
    attack_info = scenario.get('attack') or {}
    provenance = scenario.get('provenance') or {}
    method = wm_info.get('type', '-')
    method_title = METHOD_NAMES.get(method, {}).get(language, method)
    if method == 'UW':
        method_settings = (f"UW ({wm_info.get('scheme', '-')}, context_length={wm_info.get('context_length', '-')}, "
                           f"p_threshold={wm_info.get('p_threshold', '-')})" if english else
                           f"UW（{wm_info.get('scheme', '-')}, context_length={wm_info.get('context_length', '-')}, p_threshold={wm_info.get('p_threshold', '-')}）")
    elif method == 'SynthID':
        method_settings = (f"SynthID (ngram_len={wm_info.get('ngram_len', '-')}, z_threshold={wm_info.get('z_threshold', '-')})" if english else
                           f"SynthID（ngram_len={wm_info.get('ngram_len', '-')}, z_threshold={wm_info.get('z_threshold', '-')}）")
    else:
        method_settings = (f"{method} (gamma={wm_info.get('gamma', '-')}, delta={wm_info.get('delta', '-')}, z_threshold={wm_info.get('z_threshold', '-')}, prefix_length={wm_info.get('prefix_length', '-')})" if english else
                           f"{method}（gamma={wm_info.get('gamma', '-')}, delta={wm_info.get('delta', '-')}, z_threshold={wm_info.get('z_threshold', '-')}, prefix_length={wm_info.get('prefix_length', '-')}）")
    attack = attack_info.get('type', 'LLMP')
    if english:
        settings_lines = [
            f"- Prompt: {scenario.get('prompt', '')}",
            f"- Model: `{scenario.get('model', '')}` (device {provenance.get('device', '-')}, runtime {provenance.get('elapsed_seconds', '-')}s)",
            f"- Watermarking: {method_settings}",
            f"- Erasure: {attack}, seed={provenance.get('seed', '-')}",
        ]
        if attack == 'LLMP':
            settings_lines.append(f"- LLMP: temperature={attack_info.get('temperature', '-')}, top_p={attack_info.get('top_p', '-')}, max_new_tokens={attack_info.get('max_new_tokens', '-')}")
        blocks: list[dict[str, Any]] = [{'type': 'markdown', 'title': 'Experiment setup', 'content': '\n'.join(settings_lines)}]
        labels = {'Watermarked': 'Watermarked text', 'Attacked': f'{attack} erased text'}
        header = ['Variant', 'Verdict', 'Score', 'Green/positive share', 'Scored tokens', 'Threshold', 'p-value']
        compare_title = 'Watermark detection comparison'
        conclusion_title = 'Conclusion'
    else:
        settings_lines = [
            f"- 提示词：{scenario.get('prompt', '')}",
            f"- 模型：`{scenario.get('model', '')}`（设备 {provenance.get('device', '-')}，耗时 {provenance.get('elapsed_seconds', '-')}s）",
            f"- 防御方法：{method_settings}",
            f"- 擦除方法：{attack}，seed={provenance.get('seed', '-')}",
        ]
        if attack == 'LLMP':
            settings_lines.append(f"- LLMP：temperature={attack_info.get('temperature', '-')}, top_p={attack_info.get('top_p', '-')}, max_new_tokens={attack_info.get('max_new_tokens', '-')}")
        blocks = [{'type': 'markdown', 'title': '实验设置', 'content': '\n'.join(settings_lines)}]
        labels = {'Watermarked': '水印生成', 'Attacked': f'{attack} 擦除'}
        header = ['变体', '判定', '检测分数', '绿/正向占比', '计分 token 数', '阈值', 'p 值']
        compare_title = '水印检测对比'
        conclusion_title = '结论'
    rows = []
    for variant in scenario.get('variants', []):
        detection = variant.get('detection') or {}
        rows.append([
            f"{variant.get('label', '-')} ({labels.get(variant.get('label'), '-')})" if english else f"{variant.get('label', '-')}（{labels.get(variant.get('label'), '-')}）",
            _verdict(detection, language),
            f"{_stat_name(detection)}={_format_score(detection)}",
            (f"{float(detection.get('green_fraction') if detection.get('green_fraction') is not None else detection.get('positive_fraction')) * 100:.1f}%"
             if detection.get('green_fraction') is not None or detection.get('positive_fraction') is not None else '—'),
            str(detection.get('num_scored_tokens', '-')),
            str(detection.get('threshold', '-')),
            (f"{float(detection['p_value']):.3g}" if detection.get('p_value') is not None else '—'),
        ])
    blocks.append({'type': 'table', 'title': compare_title, 'header': header, 'rows': rows})
    for variant in scenario.get('variants', []):
        label = variant.get('label', 'Text' if english else '文本')
        suffix = labels.get(variant.get('label'), '')
        blocks.append({'type': 'markdown', 'title': f"{label} · {suffix}".strip(' ·'),
                       'content': f"```\n{variant.get('text', '')}\n```"})
    blocks.append({'type': 'markdown', 'title': conclusion_title, 'content': _conclusion(scenario, language)})
    return blocks

def _blocks_markdown(blocks: list[dict[str, Any]]) -> str:
    import io

    buffer = io.StringIO()
    for block in blocks:
        buffer.write(f"## {block['title']}\n\n")
        if block["type"] == "table":
            buffer.write("| " + " | ".join(block["header"]) + " |\n")
            buffer.write("|" + "---|" * len(block["header"]) + "\n")
            for row in block["rows"]:
                buffer.write("| " + " | ".join(str(cell).replace("|", "\\|") for cell in row) + " |\n")
        else:
            buffer.write(str(block["content"]) + "\n")
        buffer.write("\n")
    return buffer.getvalue()


def _summary(scenario: dict[str, Any], language: str = 'zh') -> str:
    watermarked = scenario['variants'][0]
    source = watermarked['detection']
    score_name = _stat_name(source)
    method = scenario.get('watermark', {}).get('type', '')
    if language == 'en':
        base = f"{method} watermark generated: watermarked text {_verdict(source, language)} ({score_name}={_format_score(source)})"
        if len(scenario['variants']) == 1:
            return base + '; no erasure was applied.'
        attacked = scenario['variants'][1]['detection']
        return base + f"; after {scenario.get('attack', {}).get('type', 'LLMP')} erasure: {_verdict(attacked, language)} ({_stat_name(attacked)}={_format_score(attacked)})."
    base = (f"{method} 水印生成完成：水印文本 {_verdict(source)}（{score_name}={_format_score(source)}）")
    if len(scenario['variants']) == 1:
        return base + '；未执行擦除。'
    attacked = scenario['variants'][1]['detection']
    return base + f"；{scenario.get('attack', {}).get('type', 'LLMP')} 擦除后 {_verdict(attacked)}（{_stat_name(attacked)}={_format_score(attacked)}）。"

def run(config: dict[str, Any], output_dir: Path) -> int:
    from src.api.engine import Settings

    params = config.get('chapter_params') or {}
    common = config.get('common') or {}
    language = _language(common)
    os.environ['TRUSTLLM_LANG'] = language
    models = config.get('models') or {}

    entry = models.get('default')
    if not entry:
        return _fail(output_dir, 'YAML 缺少 models.default（生成模型）')
    parsed = _run_params(params, common, output_dir)
    if isinstance(parsed, int):
        return parsed

    load_dotenv()
    base_settings = Settings.from_env()
    settings = replace(base_settings,
        model_id=_entry_string(entry),
        model_revision=str((entry.get('extra') or {}).get('revision') or base_settings.model_revision),
        device=str(common.get('device') or 'auto'),
        dtype=str(common.get('dtype') or 'auto'),
    )
    print(f"[hub-adapter] model: {settings.model_id} (device {settings.device}, dtype {settings.dtype}); reuse a complete local snapshot or download it on first real load" if language == 'en' else
          f"[hub-adapter] 模型: {settings.model_id}（设备 {settings.device}，dtype {settings.dtype}）；真实加载时优先复用完整本地快照，缺失时再下载", flush=True)
    engine = load_engine(settings)
    from src.util.env import resolve_model_path
    engine.resolved_model_id = resolve_model_path(settings.model_id, revision=settings.model_revision)
    try:
        scenario = engine.run(**parsed)
    except ValueError as exc:
        return _fail(output_dir, f"参数或上下文不满足要求: {exc}")
    except RuntimeError as exc:
        return _fail(output_dir, f"模型执行失败: {exc}")

    (output_dir / 'results.json').write_text(json.dumps(scenario, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    blocks = _scenario_blocks(scenario, language)
    dtype = str(common.get('dtype') or 'auto')
    dtype_note = ('loaded with the requested dtype' if dtype in ('float16', 'bfloat16', 'float32') else 'engine default (float16 on CUDA, float32 on CPU)') if language == 'en' else ('引擎按请求 dtype 加载' if dtype in ('float16', 'bfloat16', 'float32') else '引擎默认（CUDA 为 float16，CPU 为 float32）')
    if language == 'en':
        header = (f"# Text watermarking experiment report\n\n{scenario['watermark']['type']} watermark generation → optional erasure → method-specific detection statistics. Dtype requested {dtype}: {dtype_note}.\n\n")
    else:
        header = (f"# 文本水印实验报告\n\n{scenario['watermark']['type']} 水印生成 → 可选擦除 → 方法对应的检测统计量。dtype 请求 {dtype}：{dtype_note}。\n\n")
    (output_dir / 'report.md').write_text(header + _blocks_markdown(blocks), encoding='utf-8')
    _write_result(output_dir, {'status': 'succeeded', 'summary': _summary(scenario, language), 'blocks': blocks,
                                'artifacts': [{'name': 'report.md'}, {'name': 'results.json'}], 'data': scenario})
    print('[hub-adapter] watermark experiment completed' if language == 'en' else '[hub-adapter] 水印实验完成', flush=True)
    return 0

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TrustLLM hub adapter for MarkSec")
    parser.add_argument("--config", required=True, help="hub 统一 YAML 配置")
    parser.add_argument("--output-dir", required=True, help="输出目录（hub 会话目录）")
    args = parser.parse_args(argv)
    output_dir = Path(args.output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        config = _load_config(Path(args.config).expanduser())
    except (OSError, yaml.YAMLError) as exc:
        return _fail(output_dir, f"读取配置失败: {exc}")
    try:
        os.environ['TRUSTLLM_LANG'] = _language(config.get('common') or {})
        return run(config, output_dir)
    except Exception as exc:  # adapter boundary
        return _fail(output_dir, f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
