"""Keep the shared Chinese replay fixtures internally consistent."""

import json
import math
from pathlib import Path


DATA_DIR = Path(__file__).resolve().parents[1] / 'webpage' / 'public' / 'demo-data'
PACKAGE_DATA_DIR = Path(__file__).resolve().parents[1] / 'src' / 'api' / 'static' / 'presets'


def load(defense: str, attack: str) -> dict:
    return json.loads((DATA_DIR / f'{defense}-{attack}.json').read_text(encoding='utf-8'))


def test_packaged_presets_match_webpage():
    for source in DATA_DIR.glob('*.json'):
        assert (PACKAGE_DATA_DIR / source.name).read_bytes() == source.read_bytes()


def test_chinese_presets_align_text_labels_and_scores():
    for defense in ('kgw', 'unigram'):
        for attack in ('rw', 'llmp'):
            scene = load(defense, attack)
            assert scene['id'] == f'{defense}-{attack}'
            assert scene['mode'] == 'preset'
            assert scene['provenance']['kind'] == 'illustrative'
            assert '蓝鲸' in scene['prompt']
            assert scene['model'] == '预设文本（未调用模型）'
            assert len(scene['variants']) == 2

            for variant in scene['variants']:
                text = variant['text']
                assert scene['prompt'] not in text
                assert '蓝鲸' in text and '磷虾' in text
                cursor = 0
                for index, token in enumerate(variant['tokens']):
                    assert token['position'] == index
                    start = text.find(token['text'], cursor)
                    assert start >= cursor
                    cursor = start + len(token['text'])

                labels = [token['label'] for token in variant['tokens']]
                assert set(labels) <= {'green', 'red', 'neutral'}
                scored = labels.count('green') + labels.count('red')
                green = labels.count('green')
                metrics = variant['detection']
                gamma = scene['watermark']['gamma']
                variance = scored * gamma * (1 - gamma)
                z = (green - scored * gamma) / math.sqrt(variance)
                assert metrics['num_scored_tokens'] == scored
                assert metrics['green_fraction'] == round(green / scored, 4)
                assert metrics['z_score'] == round(z, 2)
                assert metrics['is_watermarked'] == (z > metrics['threshold'])

            assert scene['variants'][0]['detection']['is_watermarked']
            assert scene['variants'][1]['detection']['is_watermarked'] == (attack == 'rw')


def test_illustrative_color_maps_preserve_method_behavior():
    for defense in ('kgw', 'unigram'):
        colors = {}
        source = None
        for attack in ('rw', 'llmp'):
            scene = load(defense, attack)
            if source is None:
                source = scene['variants'][0]
            else:
                assert scene['variants'][0] == source
            for variant in scene['variants']:
                tokens = variant['tokens']
                for index, token in enumerate(tokens):
                    if token['label'] == 'neutral':
                        continue
                    key = (tokens[index - 1]['text'] if index else '', token['text']) \
                        if defense == 'kgw' else (token['text'],)
                    assert colors.setdefault(key, token['label']) == token['label']


def test_uw_contributions_and_synthid_layers_match_summary():
    for defense in ('uw', 'synthid'):
        for attack in ('rw', 'llmp'):
            scene = load(defense, attack)
            assert scene['mode'] == 'preset'
            assert scene['provenance']['kind'] == 'illustrative'
            assert '非真实模型' in scene['provenance']['source']
            assert '蓝鲸' in scene['prompt']
            for variant in scene['variants']:
                cursor = 0
                for token in variant['tokens']:
                    start = variant['text'].find(token['text'], cursor)
                    assert start >= cursor
                    cursor = start + len(token['text'])
                metrics = variant['detection']
                if defense == 'uw':
                    scored = [token for token in variant['tokens']
                              if token['label'] in ('positive', 'negative')]
                    score = round(sum(token['evidence'] for token in scored), 2)
                    assert metrics['score_kind'] == 'sum'
                    assert metrics['score_value'] == score
                    assert metrics['z_score'] is None
                    assert metrics['num_scored_tokens'] == len(scored)
                    assert metrics['is_watermarked'] == (score > metrics['threshold'])
                else:
                    scored = [token for token in variant['tokens']
                              if token['label'] in ('positive', 'negative')]
                    positive = sum(token['label'] == 'positive' for token in scored)
                    z = (positive - len(scored) * 0.5) / math.sqrt(len(scored) * 0.25)
                    assert metrics['z_score'] == round(z, 2)
                    assert metrics['num_scored_tokens'] == len(scored)
                    assert all(len(token['layers']) == 3 for token in scored)
                    assert all(token['masked'] for token in variant['tokens']
                               if token['label'] == 'masked')
                    assert metrics['is_watermarked'] == (z > metrics['threshold'])
