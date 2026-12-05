from pathlib import Path
import sys
from types import SimpleNamespace

from alignment_toolkit import output_paths
from alignment_toolkit.hub_adapter import build_experiment_config


def test_hub_downloads_locally_but_plain_cli_keeps_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(output_paths, 'default_models_root', lambda: tmp_path / 'models')
    downloads = []
    def download(**kwargs):
        downloads.append(kwargs)
        return kwargs['local_dir']
    monkeypatch.setitem(sys.modules, 'huggingface_hub', SimpleNamespace(snapshot_download=download))
    cli_models = {'base': {'source': 'huggingface', 'id': 'org/model', 'cache_dir': '.cache/huggingface'}}
    assert output_paths.materialize_models(cli_models) == cli_models
    assert not downloads
    hub = {'models': {'base': {'source': 'hf', 'repo': 'org/model'}}, 'chapter_params': {'workflow': 'dpo'}}
    config = build_experiment_config(hub, tmp_path / 'run')
    assert not downloads and not (tmp_path / 'models').exists()
    prepared = output_paths.materialize_models(config['models'])
    assert len(downloads) == 1
    assert all(model['id'] == str(tmp_path / 'models/org/model') for model in prepared.values())
    hub['models']['base'] = {'source': 'local_path', 'path': '/local/model'}
    local = build_experiment_config(hub, tmp_path / 'run')['models']
    assert output_paths.materialize_models(local) == local
    assert len(downloads) == 1


def test_default_models_root_shares_integrated_repository(tmp_path, monkeypatch):
    monkeypatch.setattr(output_paths, '__file__', str(tmp_path / 'alignment_toolkit/src/alignment_toolkit/output_paths.py'))
    assert output_paths.default_models_root() == tmp_path / 'alignment_toolkit/models'
    (tmp_path / 'hub').mkdir()
    assert output_paths.default_models_root() == tmp_path / 'models'
