import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from alignment_toolkit.output_paths import local_model_directory, materialize_models


def resolve(root, revision='main'):
    model = {'source': 'huggingface', 'id': 'org/model', 'revision': revision}
    model['local_dir'] = str(local_model_directory(model, root, root / 'models'))
    return materialize_models({'base': model})['base']['id']


def checkpoint(path, *, sharded=False, weights='model.safetensors', tokenizer='tokenizer.json'):
    path.mkdir(parents=True, exist_ok=True)
    (path / 'config.json').write_text('{"model_type":"llama"}')
    (path / 'tokenizer_config.json').write_text('{}')
    (path / tokenizer).write_text('{"model":{"type":"BPE"}}')
    if sharded:
        (path / (weights + '.index.json')).write_text(json.dumps({
            'weight_map': {'a': 'part-1', 'b': 'part-2'}}))
        (path / 'part-1').write_bytes(b'weights')
        (path / 'part-2').write_bytes(b'weights')
    else:
        (path / weights).write_bytes(b'weights')


@pytest.fixture
def downloads(monkeypatch):
    calls = []
    def download(**kwargs):
        calls.append(kwargs)
        checkpoint(Path(kwargs['local_dir']))
        return kwargs['local_dir']
    monkeypatch.setitem(sys.modules, 'huggingface_hub', SimpleNamespace(snapshot_download=download))
    return calls


@pytest.mark.parametrize('sharded', [False, True])
@pytest.mark.parametrize('weights', ['model.safetensors', 'pytorch_model.bin'])
@pytest.mark.parametrize('tokenizer', ['tokenizer.json', 'tokenizer.model'])
def test_complete_snapshot_uses_local_files(tmp_path, downloads, capsys, sharded, weights, tokenizer):
    target = tmp_path / 'models/org/model'
    checkpoint(target, sharded=sharded, weights=weights, tokenizer=tokenizer)
    assert resolve(tmp_path) == str(target)
    assert not downloads
    assert f'Using local model org/model (main): {target}' in capsys.readouterr().out


@pytest.mark.parametrize('missing', ['config.json', 'tokenizer_config.json', 'tokenizer.json', 'part-2'])
def test_missing_files_trigger_download_then_local_reuse(tmp_path, downloads, missing):
    target = tmp_path / 'models/org/model'
    checkpoint(target, sharded=True)
    (target / missing).unlink()
    assert resolve(tmp_path) == str(target)
    assert len(downloads) == 1
    assert downloads[0] == {'repo_id': 'org/model', 'revision': 'main', 'local_dir': str(target)}
    assert resolve(tmp_path) == str(target)
    assert len(downloads) == 1


@pytest.mark.parametrize('index', ['{', '{}', '{"weight_map":{}}',
    '{"weight_map":{"a":"../outside"}}', '{"weight_map":{"a":null}}'])
def test_invalid_shard_index_is_not_reused(tmp_path, downloads, index):
    target = tmp_path / 'models/org/model'
    checkpoint(target, sharded=True)
    (target / 'model.safetensors.index.json').write_text(index)
    (target / 'pytorch_model.bin').write_bytes(b'fallback must not hide broken preferred format')
    resolve(tmp_path)
    assert len(downloads) == 1


@pytest.mark.parametrize('filename', ['config.json', 'tokenizer_config.json', 'tokenizer.json', 'model.safetensors'])
def test_empty_files_are_not_reused(tmp_path, downloads, filename):
    target = tmp_path / 'models/org/model'
    checkpoint(target)
    (target / filename).write_bytes(b'')
    resolve(tmp_path)
    assert len(downloads) == 1


def test_flat_directory_is_not_searched(tmp_path, downloads):
    checkpoint(tmp_path / 'models/model')
    assert resolve(tmp_path) == str(tmp_path / 'models/org/model')
    assert len(downloads) == 1


def test_revision_does_not_reuse_main_and_download_is_reused(tmp_path, downloads):
    checkpoint(tmp_path / 'models/org/model')
    revised = resolve(tmp_path, 'refs/pr/2')
    assert Path(revised).parent == tmp_path / 'models/org/model'
    assert Path(revised).name.startswith('revision-refs-pr-2-')
    assert len(downloads) == 1 and downloads[0]['revision'] == 'refs/pr/2'
    assert resolve(tmp_path, 'refs/pr/2') == revised
    assert len(downloads) == 1
