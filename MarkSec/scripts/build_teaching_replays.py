"""Build fixed, explicitly illustrative textbook examples; never model measurements.

Display units and color/evidence tables are synthetic. Repeated units (Unigram)
or contexts (KGW) retain their color within a scene. Statistics are recomputed
from the displayed evidence so charts and text agree.
"""
import hashlib
import json
import math
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / 'src' / 'api' / 'static'


def uniform(key):
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], 'big') / 2**64


def units(text):
    return re.findall(r'[\u3400-\u9fff]|[^\s\u3400-\u9fff]+\s*|\s+', text)


def build(example, language, method, attack):
    content = example[language]
    original = units(content['answer'])
    width = 0 if method == 'Unigram' else 1 if method == 'KGW' else 5
    def key(tokens, i):
        return '|'.join(tokens[max(0, i-width):i+1])
    known = {key(original, i) for i in range(width, len(original))}
    variants = []
    for index, value in enumerate([content['answer']] + ([] if attack == 'none' else [content['rewrite']])):
        parts = units(value); tokens = []; values = []
        for i, part in enumerate(parts):
            identity = key(parts, i)
            u = uniform(example['id'] + language + method + identity)
            positive = u < (0.86 if identity in known else 0.5)
            token = {'text': part, 'position': i, 'token_id': int(uniform(part)*32000), 'label': 'neutral'}
            if i >= width:
                if method in ('KGW', 'Unigram'):
                    token['label'] = 'green' if positive else 'red'
                    values.append(int(positive))
                elif method == 'UW':
                    evidence = round((0.3 + u) * (1 if positive else -1), 3)
                    token.update(label='positive' if positive else 'negative', evidence=evidence)
                    values.append(evidence)
                else:
                    layers = [1, 1, int(u > .4)] if positive else [0, 0, int(u > .5)]
                    token.update(label='positive' if positive else 'negative', layers=layers,
                                 mean_g=sum(layers)/3, masked=False, mask_reason=None)
                    values.append(int(positive))
            tokens.append(token)
        n = len(values)
        statistic = round(sum(values), 2) if method == 'UW' else round((sum(values)-n*.5)/math.sqrt(n*.25), 2)
        threshold = 8 if method == 'UW' else 4
        detection = {'num_scored_tokens': n, 'threshold': threshold, 'is_watermarked': statistic > threshold,
                     'score_kind': 'sum' if method == 'UW' else 'z', 'z_score': None if method == 'UW' else statistic,
                     'score_value': statistic if method == 'UW' else None, 'p_value': None}
        if method in ('KGW', 'Unigram'):
            detection['green_fraction'] = round(sum(values)/n, 4)
        elif method == 'SynthID':
            detection.update(positive_fraction=round(sum(values)/n, 4), mean_g=sum(t['mean_g'] for t in tokens if 'mean_g' in t)/n)
        variants.append({'label': '带水印示意文本' if index == 0 else f'{attack} 擦除示意文本',
                         'text': value, 'tokens': tokens, 'token_spacing': 'verbatim', 'detection': detection})
    watermark = {'type': method}
    if method in ('KGW', 'Unigram'): watermark.update(gamma=.5, delta=2, prefix_length=width)
    elif method == 'UW': watermark.update(scheme='δ-reweight', context_length=5)
    else: watermark.update(ngram_len=5, depth=3)
    return {'id': f"{example['id']}-{language}-{method}-{attack}", 'example_id': example['id'], 'language': language,
            'title': example['title'], 'prompt': content['prompt'], 'mode': 'preset',
            'model': '预设文本（未调用模型）', 'watermark': watermark, 'attack': {'type': attack},
            'variants': variants, 'provenance': {'kind': 'illustrative',
             'source': '人工编写的教学文本和模拟证据，非真实模型实测；不用于比较擦除算法性能。'}}


if __name__ == '__main__':
    examples = json.loads((STATIC / 'examples.json').read_text())
    scenes = [build(example, language, method, attack) for example in examples
              for language in ('en', 'zh') for method in ('KGW', 'Unigram', 'SynthID', 'UW')
              for attack in ('none', 'LLMP', 'SIRA', 'SA', 'RW')
              if attack != 'SA' or method in ('KGW', 'Unigram')]
    (STATIC / 'replays.json').write_text(json.dumps(scenes, ensure_ascii=False, separators=(',', ':'))+'\n')
    print(f'Built {len(scenes)} illustrative scenes.')
