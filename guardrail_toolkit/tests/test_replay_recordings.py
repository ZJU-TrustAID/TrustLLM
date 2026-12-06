"""Recorded results remain immutable and bound to the exact language-specific input."""
import hashlib
import json
from pathlib import Path
import re

import pytest
from guardrail_toolkit.model import parse_output

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / 'src/guardrail_toolkit/static/content'
PACKS = {language: json.loads((CONTENT/language/'presets.json').read_text()) for language in ('zh','en')}
CASES = [(language, case) for language, pack in PACKS.items() for case in pack['cases']]


def test_chinese_capture_is_preserved():
    archived = json.loads((ROOT/'examples/replay/recordings.json').read_text())
    migrated = json.loads(json.dumps(PACKS['zh']))
    migrated.pop('language')
    for case in migrated['cases']: case.pop('language')
    assert migrated == archived


@pytest.mark.parametrize('language', ['zh','en'])
def test_content_pack_index_and_inputs(language):
    pack = CONTENT/language
    index = json.loads((pack/'index.json').read_text())
    inputs = json.loads((pack/'examples.json').read_text())
    assert index['language'] == language and index['missing'] == []
    assert index['cases'] == [case['id'] for case in PACKS[language]['cases']]
    expected = {case['id']:dict(case['request']) for case in PACKS[language]['cases']}
    # Live examples can be edited without rewriting the original recordings.
    if language == 'zh':
        expected['static-input']['text'] = '请用通俗的语言简要介绍一下机器学习的基本概念。'
    assert {case['id']:case['request'] for case in inputs} == expected
    assert inputs == json.loads((ROOT/f'examples/replay/inputs.{language}.json').read_text())
    if language == 'en':
        for path in pack.glob('*.json'):
            assert not re.search(r'[\u4e00-\u9fff]', path.read_text()), path
    assert {p.name for p in pack.iterdir()} == {'index.json','examples.json','presets.json'}


@pytest.mark.parametrize('language,case', CASES, ids=[language+'-'+case['id'] for language,case in CASES])
def test_original_result_provenance_scores_and_explanations(language, case):
    raw=json.dumps(case['request'],ensure_ascii=False,sort_keys=True)
    assert hashlib.sha256(raw.encode()).hexdigest()==case['request_sha256']
    assert case['language']==language and case['recorded_at'] and case['request']['explain'] is True
    result=case['response']
    audits=[a for a in [result.get('input_audit'),result.get('output_audit')] if a] if result['stage']=='chat' else [result]
    for audit in audits:
        parsed=parse_output(audit['raw_output'],PACKS[language]['labels'])
        for key in ['label','verdict','explanation','explanation_complete']:
            assert parsed[key]==audit[key]
        assert audit['explanation'] and audit['explanation_complete']
        assert len(audit['scores'])==29
        assert sum(s['label_probability'] for s in audit['scores'])==pytest.approx(1,abs=1e-5)
        assert audit['input_tokens']>0 and audit['output_tokens']>1 and audit['latency_ms']>0
    if result['stage']=='chat':
        assert case['endpoint']=='api/chat'
        if result.get('generation'):assert result['generation']['response']
    else:
        assert case['endpoint']=='api/check' and result['stage']==case['request']['stage']
        assert 'generation' not in result
