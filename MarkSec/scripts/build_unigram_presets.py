"""Add Unigram illustrations without changing the existing KGW fixtures."""

from __future__ import annotations

import copy
import json
import math
import random
from pathlib import Path

from annotate_text import make_greenlist_processor, simple_tokenize


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / 'webpage' / 'public' / 'demo-data'
GAMMA = 0.5
THRESHOLD = 4.0


def convert(source: dict) -> dict:
    scenario = copy.deepcopy(source)
    scenario['id'] = source['id'].replace('kgw-', 'unigram-')
    scenario['title'] = source['title'].replace('KGW', 'Unigram')
    scenario['watermark'] = {
        'type': 'Unigram', 'gamma': GAMMA, 'delta': 2.0, 'prefix_length': 0,
    }
    scenario['provenance']['source'] = (
        'Prewritten text with word-level hashes and simulated Unigram bias; '
        'not a model measurement.'
    )
    prompt_tokens = len(simple_tokenize(source['prompt']))
    processor = make_greenlist_processor(32000, GAMMA, 2.0, 15485863, 0)
    for variant_index, variant in enumerate(scenario['variants']):
        variant['description'] = variant['description'].replace('KGW', 'Unigram')
        rng = random.Random(42 + variant_index)
        green = 0
        scored = 0
        for index, token in enumerate(variant['tokens']):
            if index < prompt_tokens:
                token['label'] = 'neutral'
                continue
            is_green = processor.token_is_green([], int(token['token_id']))
            if variant_index == 0 and not is_green and rng.random() < 0.55:
                is_green = True
            token['label'] = 'green' if is_green else 'red'
            green += int(is_green)
            scored += 1
        variance = scored * GAMMA * (1 - GAMMA)
        z_score = (green - scored * GAMMA) / math.sqrt(variance) if variance else 0.0
        variant['detection'] = {
            'z_score': round(z_score, 2),
            'green_fraction': round(green / scored, 4) if scored else 0.0,
            'num_scored_tokens': scored,
            'is_watermarked': z_score > THRESHOLD,
            'threshold': THRESHOLD,
        }
    return scenario


def main():
    for attack in ('rw', 'llmp'):
        source = json.loads((DATA_DIR / f'kgw-{attack}.json').read_text(encoding='utf-8'))
        target = DATA_DIR / f'unigram-{attack}.json'
        target.write_text(json.dumps(convert(source), ensure_ascii=False, indent=2) + '\n',
                          encoding='utf-8')


if __name__ == '__main__':
    main()
