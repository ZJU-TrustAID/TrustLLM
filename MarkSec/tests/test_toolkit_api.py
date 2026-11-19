from dataclasses import replace
from pathlib import Path

import pytest
import torch
from fastapi.testclient import TestClient
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace
from transformers import GPT2Config, GPT2LMHeadModel, PreTrainedTokenizerFast

from src.api.app import create_app
from src.api.engine import Settings, ToolkitEngine


def test_packaged_llmp_config_matches_benchmark_config():
    root = Path(__file__).resolve().parents[1]
    packaged = root / 'src' / 'api' / 'static' / 'LLMP.json'
    benchmark = root / 'configs' / 'attack' / 'LLMP.json'
    assert packaged.read_bytes() == benchmark.read_bytes()


@pytest.fixture
def engine():
    # A real, randomly initialized model keeps unit tests offline. A separate
    # pretrained-model smoke run validates useful inference before handoff.
    torch.set_num_threads(1)
    vocabulary = ['[UNK]', '[EOS]', 'the', 'a', 'proof', 'is', 'private', 'text',
                  'rewrite', 'meaning', 'one', 'two', 'three', 'test', '.', ':']
    tokenizer = Tokenizer(WordLevel({word: i for i, word in enumerate(vocabulary)}, unk_token='[UNK]'))
    tokenizer.pre_tokenizer = Whitespace()
    tokenizer = PreTrainedTokenizerFast(tokenizer_object=tokenizer, unk_token='[UNK]',
                                       eos_token='[EOS]', pad_token='[EOS]')
    torch.manual_seed(7)
    model = GPT2LMHeadModel(GPT2Config(
        vocab_size=len(vocabulary), n_layer=1, n_head=2, n_embd=16,
        n_positions=256, bos_token_id=1, eos_token_id=1, pad_token_id=1,
    )).eval()
    return ToolkitEngine(Settings(model_id='offline-unit-test-model', device='cpu'),
                         model=model, tokenizer=tokenizer)


@pytest.mark.parametrize('watermark', ['KGW', 'Unigram', 'SynthID'])
def test_run_uses_model_and_detector_with_shared_frontend_contract(engine, watermark):
    client = TestClient(create_app(engine))
    request = {'prompt': 'the proof is private', 'watermark': watermark, 'max_new_tokens': 16}
    response = client.post('/v1/run', json=request)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['mode'] == 'live'
    assert result['prompt'] == request['prompt']
    assert result['provenance']['backend'] == 'transformers'
    assert len(result['variants']) == 2
    for variant in result['variants']:
        assert variant['text']
        assert ''.join(t['text'] for t in variant['tokens']) == variant['text']
        detected = client.post('/v1/detect', json={'text': variant['text'], 'watermark': watermark})
        assert detected.status_code == 200
        assert detected.json()['variant']['detection'] == variant['detection']
        if watermark == 'SynthID':
            scored = [token for token in variant['tokens']
                      if token['label'] in ('positive', 'negative')]
            assert len(scored) == variant['detection']['num_scored_tokens']
            assert all(len(token['layers']) == 9 for token in scored)
            assert 0 <= variant['detection']['mean_g'] <= 1
    repeated = client.post('/v1/run', json=request).json()
    assert [v['text'] for v in repeated['variants']] == [v['text'] for v in result['variants']]


def test_model_failure_returns_503_and_does_not_return_presets():
    engine = ToolkitEngine(Settings(model_id='missing-local-model-for-test', local_files_only=True))
    client = TestClient(create_app(engine))
    assert client.get('/health').json()['model_loaded'] is False
    result = client.post('/v1/run', json={'prompt': 'test'})
    assert result.status_code == 503
    assert 'variants' not in result.json()
    assert engine.lock.acquire(blocking=False)
    engine.lock.release()


def test_independent_defense_and_attack_parameters(engine):
    client = TestClient(create_app(engine))
    request = {
        'prompt': 'the proof is private', 'watermark': 'Unigram', 'attack': 'none',
        'max_new_tokens': 16, 'gamma': 0.3, 'delta': 1.5, 'z_threshold': 2.5,
    }
    response = client.post('/v1/run', json=request)
    assert response.status_code == 200, response.text
    result = response.json()
    assert len(result['variants']) == 1
    assert result['watermark']['gamma'] == 0.3
    assert result['watermark']['z_threshold'] == 2.5
    assert result['attack'] == {'type': 'none'}
    detection = result['variants'][0]['detection']
    assert detection['threshold'] == 2.5
    repeated = client.post('/v1/detect', json={
        'text': result['variants'][0]['text'], 'watermark': 'Unigram',
        'gamma': 0.3, 'delta': 1.5, 'z_threshold': 2.5,
    })
    assert repeated.status_code == 200
    assert repeated.json()['variant']['detection'] == detection


def test_llmp_parameters_are_independent_of_generation_length(engine):
    client = TestClient(create_app(engine))
    response = client.post('/v1/run', json={
        'prompt': 'the proof is private', 'watermark': 'KGW', 'attack': 'LLMP',
        'max_new_tokens': 16, 'attack_max_new_tokens': 24,
        'attack_temperature': 0.8, 'attack_top_p': 0.75,
    })
    assert response.status_code == 200, response.text
    result = response.json()
    assert len(result['variants']) == 2
    assert result['attack'] == {'type': 'LLMP', 'temperature': 0.8,
                                'top_p': 0.75, 'max_new_tokens': 24}


def test_auth_validation_and_busy_responses(engine):
    engine.settings = replace(engine.settings, api_token='local-test-token')
    client = TestClient(create_app(engine))
    assert client.get('/v1/capabilities').status_code == 401
    headers = {'Authorization': 'Bearer local-test-token'}
    assert client.get('/v1/capabilities', headers=headers).json()['attacks'] == ['none', 'LLMP', 'SIRA', 'SA']
    for body in [{'prompt': ' '}, {'prompt': 'test', 'attack': 'RW'},
                 {'prompt': 'test', 'max_new_tokens': 10000},
                 {'prompt': 'test', 'gamma': 1.0},
                 {'prompt': 'test', 'attack_top_p': 0},
                 {'prompt': 'test', 'model': 'untrusted-request-model'}]:
        assert client.post('/v1/run', json=body, headers=headers).status_code == 422
    with engine.lock:
        response = client.post('/v1/run', json={'prompt': 'test'}, headers=headers)
        assert response.status_code == 429
        assert response.headers['retry-after'] == '5'


def test_short_detection_and_context_limit(engine):
    client = TestClient(create_app(engine))
    result = client.post('/v1/detect', json={'text': 'proof', 'watermark': 'KGW'})
    assert result.status_code == 200
    assert result.json()['variant']['detection']['z_score'] is None
    short_synthid = client.post('/v1/detect', json={
        'text': 'proof', 'watermark': 'SynthID',
    })
    assert short_synthid.status_code == 200
    assert short_synthid.json()['variant']['detection']['z_score'] is None
    assert client.post('/v1/run', json={'prompt': 'proof ' * 250}).status_code == 422


def test_uw_run_and_prompt_aware_detection(engine):
    client = TestClient(create_app(engine))
    request = {
        'prompt': 'the proof is private', 'watermark': 'UW', 'attack': 'none',
        'max_new_tokens': 24, 'context_length': 3, 'p_threshold': 0.01,
    }
    response = client.post('/v1/run', json=request)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['watermark']['scheme'] == 'δ-reweight'
    variant = result['variants'][0]
    assert variant['detection']['score_kind'] == 'sum'
    assert variant['detection']['z_score'] is None
    assert variant['detection']['num_scored_tokens'] > 0
    assert len([token for token in variant['tokens'] if token['evidence'] != 0]) == \
        variant['detection']['num_scored_tokens']
    assert client.post('/v1/detect', json={
        'text': variant['text'], 'watermark': 'UW',
    }).status_code == 422
    detected = client.post('/v1/detect', json={
        'text': variant['text'], 'prompt': request['prompt'], 'watermark': 'UW',
        'context_length': 3, 'p_threshold': 0.01,
    })
    assert detected.status_code == 200, detected.text
    assert detected.json()['variant']['detection'] == variant['detection']


@pytest.mark.parametrize('attack', ['SIRA', 'SA'])
def test_systematic_erasures_reuse_engine_model(engine, attack, monkeypatch):
    engine.tokenizer.chat_template = "{% for message in messages %}{{ message['content'] }} {% endfor %}"
    def forbidden(*args, **kwargs):
        raise AssertionError('An erasure attempted to load additional model weights.')
    monkeypatch.setattr('transformers.AutoModelForCausalLM.from_pretrained', forbidden)
    client = TestClient(create_app(engine))
    response = client.post('/v1/run', json={
        'prompt': 'the proof is private', 'watermark': 'KGW', 'attack': attack,
        'max_new_tokens': 16, 'attack_max_new_tokens': 16, 'confidence_norm_samples': 8,
    })
    assert response.status_code == 200, response.text
    data = response.json()
    assert len(data['variants']) == 2
    variant = data['variants'][1]
    assert variant['attack_method'] == attack
    assert ''.join(token['text'] for token in variant['tokens']) == variant['text']
    detected = client.post('/v1/detect', json={'text': variant['text'], 'watermark': 'KGW'})
    assert detected.json()['variant']['detection'] == variant['detection']


def test_sa_rejects_unsupported_combination_before_loading(engine, monkeypatch):
    monkeypatch.setattr(engine, '_load', lambda: pytest.fail('Loaded unsupported combination'))
    response = TestClient(create_app(engine)).post('/v1/run', json={
        'prompt': 'test', 'watermark': 'UW', 'attack': 'SA',
    })
    assert response.status_code == 422
