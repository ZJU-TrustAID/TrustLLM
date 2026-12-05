"""Build MarkSec zh/en content packs from authored examples and generated replay data."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / 'src' / 'api' / 'static'
TITLES = {
    'en': {
        'whales': 'Blue whale feeding',
        'watermark': 'Watermarking and content provenance',
        'retrieval': 'Retrieval and fact-checking',
        'privacy': 'Training data and privacy',
    }
}
METHOD_NAMES = {
    'en': {'KGW': 'Context-seeded green/red list', 'Unigram': 'Fixed green/red list',
           'SynthID': 'Layered secret-key scoring', 'UW': 'Unbiased reweighting'},
    'zh': {'KGW': '上下文红绿名单', 'Unigram': '固定红绿名单', 'SynthID': '分层密钥打分', 'UW': '无偏重加权'},
}
ATTACK_NAMES = {'en': {'none': 'No scrubbing', 'LLMP': 'LLMP scrubbing', 'SIRA': 'SIRA scrubbing', 'SA': 'SA scrubbing', 'RW': 'Random Walk scrubbing'},
                'zh': {'none': '不擦除', 'LLMP': 'LLMP 擦除', 'SIRA': 'SIRA 擦除', 'SA': 'SA 擦除', 'RW': '随机游走擦除'}}


def read_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def localized_scene(scene: dict, language: str):
    result = copy.deepcopy(scene)
    example_id = result.get('example_id')
    title = TITLES['en'].get(example_id, result.get('title', '')) if language == 'en' else result.get('title', '')
    result['title'] = title
    if isinstance(result.get('experiment_config'), dict):
        result['experiment_config'].setdefault('common', {})['lang'] = language
    if result.get('provenance', {}).get('kind') == 'illustrative':
        result['model'] = 'Preset illustration (no model call)' if language == 'en' else '预设文本（未调用模型）'
        result['provenance']['source'] = (
            'Illustrative text and evidence written for teaching; not measured on a real model and not for comparing scrubbing methods.'
            if language == 'en' else
            '人工编写的教学文本和模拟证据，非真实模型实测；不用于比较擦除算法性能。'
        )
        attack = result.get('attack', {}).get('type', 'none')
        if result.get('variants'):
            result['variants'][0]['label'] = 'Watermarked illustrative text' if language == 'en' else '带水印示意文本'
            if len(result['variants']) > 1:
                result['variants'][1]['label'] = ('Edited illustrative text' if attack == 'illustrative_edit' else f'{attack} scrubbing illustration') if language == 'en' else ('编辑后的示意文本' if attack == 'illustrative_edit' else f'{attack} 擦除示意文本')
    elif language == 'en':
        source = result.get('provenance', {}).get('source', '')
        if source == '真实本地模型运行记录':
            result['provenance']['source'] = 'Recorded run with a local model'
        elif source == '同一实测记录的擦除前基线':
            result['provenance']['source'] = 'Pre-scrubbing baseline derived from the same recorded run'
        descriptions = {
            'SIRA 自信息分析与两阶段改写（共享生成模型）。': 'SIRA self-information-guided two-stage rewriting (using the shared generation model).',
            'SA 概率平滑再采样（共享参考模型）。': 'SA probability smoothing and resampling (using the shared reference model).',
        }
        for variant in result.get('variants', []):
            if variant.get('description') in descriptions:
                variant['description'] = descriptions[variant['description']]
    return result


def main():
    source_examples = read_json(STATIC / 'examples.json')
    source_replays = read_json(STATIC / 'replays.json')
    source_principles = read_json(STATIC / 'principles.json')
    recorded_dir = STATIC / 'recorded'
    source_record_index = read_json(recorded_dir / 'index.json') if (recorded_dir / 'index.json').exists() else []
    example_titles = {
        example['id']: {
            'en': example.get('en', {}).get('title', TITLES['en'].get(example['id'], example['title'])),
            'zh': example.get('zh', {}).get('title', example['title']),
        }
        for example in source_examples
    }
    all_missing = []
    for language in ('zh', 'en'):
        content_root = STATIC / 'content' / language
        examples = []
        for item in source_examples:
            localized = item.get(language, {})
            examples.append({'id': item['id'], 'title': example_titles[item['id']][language], **localized})
        replays = [localized_scene(item, language) for item in source_replays if item.get('language') == language]
        principles = [localized_scene(item, language) for item in source_principles if item.get('language') == language]
        write_json(content_root / 'examples.json', examples)
        write_json(content_root / 'replays.json', replays)
        write_json(content_root / 'principles.json', principles)

        records = []
        for item in source_record_index:
            if item.get('language') != language:
                continue
            record_id = item['id']
            source_path = recorded_dir / f'{record_id}.json'
            if not source_path.is_file():
                continue
            entry = copy.deepcopy(item)
            entry['title'] = example_titles.get(entry.get('example_id'), {}).get(language, entry.get('title', ''))
            scene = localized_scene(read_json(source_path), language)
            write_json(content_root / 'recorded' / source_path.name, scene)
            entry['sha256'] = hashlib.sha256((content_root / 'recorded' / source_path.name).read_bytes()).hexdigest()
            records.append(entry)
        write_json(content_root / 'recorded' / 'index.json', records)

        preset_names = []
        for method in ('KGW', 'Unigram', 'UW', 'SynthID'):
            for attack in ('RW', 'LLMP'):
                scene = next(item for item in replays
                             if item.get('example_id') == 'whales'
                             and item.get('watermark', {}).get('type') == method
                             and item.get('attack', {}).get('type') == attack)
                preset = copy.deepcopy(scene)
                method_title = METHOD_NAMES[language][method]
                attack_title = ATTACK_NAMES[language][attack]
                preset['title'] = (f"{example_titles['whales'][language]} · {method_title} · {attack_title}")
                filename = f'{method.lower()}-{attack.lower()}.json'
                write_json(content_root / 'presets' / filename, preset)
                preset_names.append(filename)

        present = {(item['example_id'], item['watermark'], item['attack']) for item in records}
        missing = []
        for example in source_examples:
            for method in ('KGW', 'Unigram', 'SynthID', 'UW'):
                attacks = ('none', 'LLMP', 'SIRA', 'SA') if method in ('KGW', 'Unigram') else ('none', 'LLMP', 'SIRA')
                for attack in attacks:
                    if (example['id'], method, attack) not in present:
                        missing.append({'kind': 'recorded', 'example_id': example['id'], 'watermark': method, 'attack': attack})
        all_missing.extend((language, item) for item in missing)
        index = {
            'language': language,
            'examples': [{'id': item['id'], 'title': item['title']} for item in examples],
            'replays': [item['id'] for item in replays],
            'principles': [item['id'] for item in principles],
            'recorded': records,
            'presets': preset_names,
            'missing': missing,
        }
        write_json(content_root / 'index.json', index)
    print(json.dumps({'content_packs': ['zh', 'en'], 'missing_recordings': len(all_missing)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
