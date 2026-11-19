#!/usr/bin/env python3
"""Build the illustrative Chinese replay scenes used by both MarkSec workbenches.

This uses character-sized display units for Chinese and a synthetic color map.
It does not run a model, a production tokenizer, or a watermark detector.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / 'webpage' / 'public' / 'demo-data'
PACKAGE_DATA_DIR = ROOT / 'src' / 'api' / 'static' / 'presets'
PROMPT = '请用一段话介绍蓝鲸的食物和取食方式。'
SOURCE_TEXT = (
    '蓝鲸主要以磷虾为食。它张开大口，吞入含有磷虾的海水，再用鲸须把海水滤出，留下猎物。'
    '虽然蓝鲸体型庞大，食物却是很小的甲壳类动物。磷虾常在海洋中成群聚集，蓝鲸会在食物充足的海域反复取食。'
    '因此，不能仅凭蓝鲸的体型推断它主要捕食大型鱼类。'
)
RW_TEXT = (
    '蓝鲸主要吃磷虾。它张开嘴，吞入带着磷虾的海水，再用鲸须将海水滤去，留下猎物。'
    '虽然蓝鲸身形巨大，食物却是细小的甲壳类动物。磷虾常在海里成群聚集，蓝鲸会在食物丰富的海域反复取食。'
    '因此，不能仅凭蓝鲸的大小推断它主要捕食大型鱼类。'
)
LLMP_TEXT = (
    '体型巨大的蓝鲸以磷虾为主要食物，而非依靠捕食大型鱼类。觅食时，它先吞入海水，'
    '随后借助鲸须排出水分，把其中的猎物留在口中。磷虾有时会密集成群，蓝鲸便可在'
    '食物丰富的海域获取足够的食物。蓝鲸的例子说明，动物的体型与猎物大小并没有简单的对应关系。'
)
GAMMA = 0.5
DELTA = 2.0
THRESHOLD = 4.0
VOCAB_SIZE = 32000
BIAS = 0.5


def units(text: str) -> list[str]:
    """Split Chinese into display units, preserving punctuation and whitespace in text."""
    return re.findall(r'[\u3400-\u9fff]|[A-Za-z0-9]+|[^\s]', text)


def fraction(*parts: str) -> float:
    digest = hashlib.blake2b(':'.join(parts).encode('utf-8'), digest_size=8).digest()
    return int.from_bytes(digest, 'big') / 2**64


def token_id(unit: str) -> int:
    digest = hashlib.blake2b(unit.encode('utf-8'), digest_size=8).digest()
    return int.from_bytes(digest, 'big') % VOCAB_SIZE


def scored(unit: str) -> bool:
    return unit.isalnum()


def keys(text: str, defense: str) -> set[tuple[str, ...]]:
    tokens = units(text)
    return {
        (tokens[index - 1] if index else '', token) if defense == 'KGW' else (token,)
        for index, token in enumerate(tokens) if scored(token)
    }


def annotate(text: str, defense: str, source_keys: set[tuple[str, ...]]) -> tuple[list[dict], dict]:
    tokens = units(text)
    annotations = []
    for index, token in enumerate(tokens):
        key = (tokens[index - 1] if index else '', token) if defense == 'KGW' else (token,)
        # Source-conditioned bias is reused for matching keys in both variants.
        green = fraction('list', defense, *key) < GAMMA or (
            key in source_keys and fraction('bias', defense, *key) < BIAS
        )
        label = 'neutral' if not scored(token) else 'green' if green else 'red'
        annotations.append({
            'text': token, 'label': label, 'token_id': token_id(token), 'position': index,
        })

    green_count = sum(item['label'] == 'green' for item in annotations)
    total = sum(item['label'] != 'neutral' for item in annotations)
    variance = total * GAMMA * (1 - GAMMA)
    z_score = (green_count - total * GAMMA) / math.sqrt(variance) if variance else 0.0
    detection = {
        'z_score': round(z_score, 2),
        'green_fraction': round(green_count / total, 4) if total else 0.0,
        'num_scored_tokens': total,
        'is_watermarked': z_score > THRESHOLD,
        'threshold': THRESHOLD,
    }
    return annotations, detection


def contextual_keys(text: str, width: int) -> set[tuple[str, ...]]:
    tokens = units(text)
    return {
        tuple(tokens[max(0, index - width):index + 1])
        for index, token in enumerate(tokens) if scored(token)
    }


def annotate_uw(text: str, source_keys: set[tuple[str, ...]]) -> tuple[list[dict], dict]:
    tokens = units(text)
    annotations = []
    for index, token in enumerate(tokens):
        key = tuple(tokens[max(0, index - 5):index + 1])
        if scored(token):
            aligned = fraction('uw-code', *key) < 0.5 or (
                key in source_keys and fraction('uw-source', *key) < 0.5
            )
            contribution = 0.25 if aligned else -0.2
            label = 'positive' if aligned else 'negative'
        else:
            contribution, label = 0.0, 'neutral'
        annotations.append({
            'text': token, 'label': label, 'token_id': token_id(token),
            'position': index, 'evidence': contribution,
        })
    scored_tokens = [item for item in annotations if item['label'] != 'neutral']
    score = round(sum(item['evidence'] for item in scored_tokens), 2)
    threshold = 8.0
    return annotations, {
        'score_kind': 'sum', 'score_value': score, 'z_score': None,
        'positive_fraction': round(sum(item['label'] == 'positive' for item in scored_tokens)
                                   / len(scored_tokens), 4),
        'green_fraction': None, 'num_scored_tokens': len(scored_tokens),
        'is_watermarked': score > threshold, 'threshold': threshold,
    }


def annotate_synthid(text: str, source_keys: set[tuple[str, ...]]) -> tuple[list[dict], dict]:
    tokens = units(text)
    annotations = []
    seen_contexts: set[tuple[str, ...]] = set()
    for index, token in enumerate(tokens):
        entry = {'text': token, 'token_id': token_id(token), 'position': index}
        if index < 4 or not scored(token):
            entry.update(label='neutral', layers=[], masked=True, mask_reason='context')
        else:
            context = tuple(tokens[index - 4:index])
            key = (*context, token)
            repeated = context in seen_contexts
            seen_contexts.add(context)
            layers = [
                int(fraction('synthid-layer', str(layer), *key) < 0.5 or (
                    key in source_keys
                    and fraction('synthid-source', str(layer), *key) < 0.35
                ))
                for layer in range(3)
            ]
            mean_g = sum(layers) / len(layers)
            entry.update(
                label='masked' if repeated else 'positive' if mean_g > 0.5 else 'negative',
                layers=layers, mean_g=round(mean_g, 4), masked=repeated,
                mask_reason='repeated' if repeated else None,
            )
        annotations.append(entry)
    active = [item for item in annotations if item['label'] in ('positive', 'negative')]
    positive = sum(item['label'] == 'positive' for item in active)
    total = len(active)
    z_score = (positive - total * 0.5) / math.sqrt(total * 0.25) if total else 0.0
    threshold = 3.0
    return annotations, {
        'score_kind': 'z', 'z_score': round(z_score, 2),
        'positive_fraction': round(positive / total, 4) if total else 0.0,
        'mean_g': round(sum(item['mean_g'] for item in active) / total, 4) if total else 0.0,
        'green_fraction': None, 'num_scored_tokens': total,
        'is_watermarked': z_score > threshold, 'threshold': threshold,
    }


def scenario(defense: str, attack: str) -> dict:
    label = '随机游走局部改写' if attack == 'RW' else 'LLMP 整段改写'
    space = '' if attack == 'RW' else ' '
    after = RW_TEXT if attack == 'RW' else LLMP_TEXT
    source_keys = (keys(SOURCE_TEXT, defense) if defense in ('KGW', 'Unigram')
                   else contextual_keys(SOURCE_TEXT, 5 if defense == 'UW' else 4))
    variants = []
    for text, name, description, method in (
        (SOURCE_TEXT, '带水印示意文本', '预先编写的蓝鲸取食短文。', None),
        (after, label, '保留核心事实并改变部分词元和表述。', attack),
    ):
        if defense == 'UW':
            annotations, detection = annotate_uw(text, source_keys)
        elif defense == 'SynthID':
            annotations, detection = annotate_synthid(text, source_keys)
        else:
            annotations, detection = annotate(text, defense, source_keys)
        variant = {
            'label': name, 'description': description, 'text': text,
            'tokens': annotations, 'detection': detection,
        }
        if method:
            variant['attack_method'] = method
        variants.append(variant)

    return {
        'id': f'{defense.lower()}-{attack.lower()}',
        'title': f'{defense} 水印与{space}{label}',
        'description': f'以蓝鲸取食为例，比较{space}{label}前后的示意检测结果。',
        'prompt': PROMPT,
        'model': '预设文本（未调用模型）',
        'watermark': ({
            'type': 'UW', 'scheme': 'δ-reweight', 'context_length': 5,
        } if defense == 'UW' else {
            'type': 'SynthID', 'ngram_len': 5, 'depth': 3,
        } if defense == 'SynthID' else {
            'type': defense, 'gamma': GAMMA, 'delta': DELTA,
            'prefix_length': 1 if defense == 'KGW' else 0,
        }),
        'variants': variants,
        'mode': 'preset',
        'provenance': {
            'kind': 'illustrative',
            'source': '人工编写的中文文本；按单字示意切分、着色并计算分数。UW 的证据贡献与 SynthID 的分层值均为教学示意，非真实模型、分词器或检测器测量。',
        },
    }


def main() -> None:
    check = sys.argv[1:] == ['--check']
    if sys.argv[1:] and not check:
        raise SystemExit('usage: python scripts/build_chinese_presets.py [--check]')
    for defense in ('KGW', 'Unigram', 'UW', 'SynthID'):
        for attack in ('RW', 'LLMP'):
            data = scenario(defense, attack)
            rendered = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
            for directory in (DATA_DIR, PACKAGE_DATA_DIR):
                path = directory / f"{data['id']}.json"
                if check:
                    if not path.exists() or path.read_text(encoding='utf-8') != rendered:
                        raise SystemExit(f'outdated preset: {path}')
                else:
                    directory.mkdir(parents=True, exist_ok=True)
                    path.write_text(rendered, encoding='utf-8')


if __name__ == '__main__':
    main()
