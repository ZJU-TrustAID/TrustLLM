"""Verify that the replay bundle preserves the original captured HTTP outputs."""
import hashlib
import json
from pathlib import Path
import pytest
from guardrail_toolkit.model import parse_output

ROOT = Path(__file__).resolve().parents[1]
RECORDINGS = json.loads((ROOT/'examples/replay/recordings.json').read_text())


def test_bundle_matches_original_recordings():
    js=(ROOT/'src/guardrail_toolkit/static/presets.js').read_text()
    assert json.loads(js.split('window.GuardrailPresets = ',1)[1].rstrip().removesuffix(';'))==RECORDINGS
    assert RECORDINGS['source']=='recorded_model_outputs'


@pytest.mark.parametrize('case',RECORDINGS['cases'],ids=lambda c:c['id'])
def test_original_result_provenance_scores_and_explanations(case):
    raw=json.dumps(case['request'],ensure_ascii=False,sort_keys=True)
    assert hashlib.sha256(raw.encode()).hexdigest()==case['request_sha256']
    assert case['recorded_at'] and case['request']['explain'] is True
    result=case['response']
    audits=[a for a in [result.get('input_audit'),result.get('output_audit')] if a] if result['stage']=='chat' else [result]
    for audit in audits:
        parsed=parse_output(audit['raw_output'],RECORDINGS['labels'])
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
