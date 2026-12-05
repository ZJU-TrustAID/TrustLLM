"""Language isolation, actual HTTP requests, subprocess env and adapter artifacts.

All training calls are replaced by lightweight process/trainer doubles. No
weights, datasets, GPU allocation or network downloads are needed.
"""
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
import io
import json
from pathlib import Path
import re
from types import SimpleNamespace
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from alignment_toolkit import hub_adapter, lang, trl_runner
from test_console import server, PAYLOAD
from test_hub_adapter import make_hub_config

HAN = re.compile(r"[\u4e00-\u9fff]")


@pytest.fixture
def http_service(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(server, "local_model_options", lambda *_: [])
    monkeypatch.setattr(server, "TRAINING", server.TrainingManager())
    http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    worker = threading.Thread(target=http.serve_forever, daemon=True)
    worker.start()
    yield f"http://127.0.0.1:{http.server_port}"
    http.shutdown()
    http.server_close()
    worker.join(5)


def call(base, path, payload=None, headers=None):
    request = Request(base + path, data=None if payload is None else json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json", **(headers or {})})
    try:
        response = urlopen(request)
    except HTTPError as exc:
        response = exc
    with response:
        return response.status, json.load(response)


def test_precedence_invalid_values_and_context_reset(monkeypatch):
    monkeypatch.setenv("TRUSTLLM_LANG", "en")
    headers = Message()
    headers['X-TrustLLM-Lang'] = 'zh'
    assert lang.request_lang('lang=en', headers, {'lang': 'zh'}) == 'en'
    assert lang.request_lang('', headers, {'lang': 'en'}) == 'zh'
    assert lang.request_lang('', None, {'lang': 'zh'}) == 'zh'
    assert lang.request_lang() == 'en'
    assert lang.request_lang('lang=invalid', headers) == 'zh'
    assert lang.request_lang('lang=', headers) == 'zh'
    with lang.request_context('zh'):
        assert lang.current_lang() == 'zh'
        with lang.request_context('en'):
            assert lang.current_lang() == 'en'
        assert lang.current_lang() == 'zh'
    assert lang.current_lang() == 'en'


def test_http_languages_are_isolated(http_service, monkeypatch):
    monkeypatch.delenv('TRUSTLLM_LANG', raising=False)
    status, health = call(http_service, '/api/health?lang=en')
    assert status == 200 and health['languages'] == ['zh', 'en']
    assert health['default_lang'] == 'zh'
    monkeypatch.setenv('TRUSTLLM_LANG', 'en')
    assert call(http_service, '/api/health')[1]['default_lang'] == 'en'
    monkeypatch.delenv('TRUSTLLM_LANG')

    def validate(language):
        status, body = call(http_service, '/api/train/validate', {}, {'X-TrustLLM-Lang': language})
        assert status == 400
        assert bool(HAN.search(body['error'])) == (language == 'zh')
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(validate, ['en', 'zh'] * 12))
    assert HAN.search(call(http_service, '/api/train/validate', {})[1]['error'])
    # Header wins over body; query wins over header, including links with other params.
    assert not HAN.search(call(http_service, '/api/train/paths', {'lang': 'zh'}, {'X-TrustLLM-Lang': 'en'})[1]['error'])
    assert HAN.search(call(http_service, '/api/train/paths?lang=zh', {'lang': 'en'}, {'X-TrustLLM-Lang': 'en'})[1]['error'])
    assert not HAN.search(call(http_service, '/api/train/paths', {'lang': 'en'})[1]['error'])
    for workflow in ['sft', 'dpo', 'rlhf']:
        status, body = call(http_service, '/api/train/validate?lang=en', {**PAYLOAD, 'workflow': workflow})
        assert status == 200 and body['ok']
    status, body = call(http_service, '/api/train/validate?lang=en', [])
    assert status == 400 and 'JSON object' in body['error']
    status, body = call(http_service, '/api/update?lang=en', {})
    assert status == 403 and not HAN.search(body['error'])
    for path in ['/lang.js', '/lang/en.js', '/lang/zh.js', '/lang/shared.js', '/page-lang.js']:
        with urlopen(http_service + path + '?lang=en') as response:
            assert response.status == 200


def test_job_keeps_submission_language(http_service, monkeypatch):
    captures = []
    class Process:
        pid = 12345
        stdout = io.StringIO('English progress\n')
        def wait(self): return 0
        def poll(self): return 0
    def spawn(*args, **kwargs):
        captures.append(kwargs['env'])
        return Process()
    monkeypatch.setattr(server.subprocess, 'Popen', spawn)
    status, job = call(http_service, '/api/train/start', {**PAYLOAD, 'lang': 'zh'}, {'X-TrustLLM-Lang': 'en'})
    assert status == 200 and job['lang'] == 'en'
    assert captures[0]['TRUSTLLM_LANG'] == 'en'
    assert call(http_service, '/api/train/status?lang=zh')[1]['lang'] == 'en'
    logs = call(http_service, '/api/train/logs?offset=0&lang=zh')[1]
    assert logs['lang'] == 'en'


@pytest.mark.parametrize('language', ['zh', 'en'])
def test_adapter_reports_and_failure_follow_process_env(tmp_path, monkeypatch, language):
    monkeypatch.setenv('TRUSTLLM_LANG', language)
    config, _ = make_hub_config(tmp_path, 'rlhf', evaluate=False)
    assert hub_adapter.run_training(config, tmp_path, dry_run=True) == 0
    result = json.loads((tmp_path / 'result.json').read_text())
    assert result['blocks'][0]['id'] == 'training_stages'
    assert bool(HAN.search(result['summary'])) == (language == 'zh')
    assert bool(HAN.search((tmp_path / 'report.md').read_text())) == (language == 'zh')
    if language == 'en':
        for name in ['result.json', 'report.json', 'report.md']:
            assert not HAN.search((tmp_path / name).read_text())
    config['chapter_params']['workflow'] = 'invalid'
    path = tmp_path / 'bad.json'
    path.write_text(json.dumps(config))
    assert hub_adapter.main(['--config', str(path), '--output-dir', str(tmp_path), '--dry-run']) == 2
    result = json.loads((tmp_path / 'result.json').read_text())
    assert result['status'] == 'failed'
    assert bool(HAN.search(result['summary'])) == (language == 'zh')


@pytest.mark.parametrize('language', ['zh', 'en'])
def test_sft_progress_uses_process_language(monkeypatch, tmp_path, capsys, language):
    monkeypatch.setenv('TRUSTLLM_LANG', language)
    runner = trl_runner.TRLRunner()
    monkeypatch.setattr(runner, '_input_model', lambda *args: 'test/model')
    for name in ['load_tokenizer', 'prepare_sft_dataset', 'make_training_args', 'load_causal_model', 'save_trained_model']:
        monkeypatch.setattr(trl_runner, name, lambda *args, **kwargs: None)
    stage = SimpleNamespace(method='sft')
    trainer_cls = lambda **kwargs: SimpleNamespace(train=lambda: None)
    result = runner._run_sft(None, stage, None, tmp_path, {}, None, None, None, trainer_cls, None, False)
    assert result['model_path'] == str(tmp_path)
    output = capsys.readouterr().out
    assert bool(HAN.search(output)) == (language == 'zh')
    assert str(tmp_path) in output


def test_packaged_messages_have_matching_keys_and_placeholders():
    from string import Formatter
    root = Path(lang.__file__).parent / 'messages'
    zh, en = (json.loads((root / f'{language}.json').read_text()) for language in ['zh', 'en'])
    assert zh.keys() == en.keys()
    for key in zh:
        assert not HAN.search(en[key]), key
        placeholders = lambda text: {(field, spec, conversion) for _, field, spec, conversion in Formatter().parse(text) if field is not None}
        assert placeholders(zh[key]) == placeholders(en[key]), key
