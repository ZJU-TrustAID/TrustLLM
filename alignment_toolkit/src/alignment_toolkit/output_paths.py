"""Deterministic console paths and training-time local HF snapshots."""
from copy import deepcopy
import hashlib
from pathlib import Path
import re


def local_model_directory(model, project_root, models_root):
    source = model['source']
    if source == 'local':
        path = Path(model['id']).expanduser()
        return (Path(project_root) / path).resolve()
    if source != 'huggingface' or not re.fullmatch(r'[\w.-]+/[\w.-]+', model['id']) or any(p in {'.','..'} for p in model['id'].split('/')):
        raise ValueError('HuggingFace 模型必须使用 org/model 格式')
    directory = Path(models_root) / model['id']
    revision = model.get('revision') or 'main'
    if revision != 'main':
        name = re.sub(r'[^a-zA-Z0-9_.-]', '-', revision)[:40].strip('.-') or 'revision'
        directory /= 'revision-' + name + '-' + hashlib.sha256(revision.encode()).hexdigest()[:8]
    return directory.resolve()


def materialize_models(models):
    """Download only explicitly requested snapshots; called exclusively by train."""
    prepared = deepcopy(models)
    downloaded = {}
    for role, model in prepared.items():
        if not isinstance(model, dict) or model.get('source') != 'huggingface' or not model.get('local_dir'):
            continue
        from huggingface_hub import snapshot_download
        destination = str(Path(model['local_dir']).expanduser().resolve())
        key = (model['id'], model.get('revision') or 'main', destination)
        if key not in downloaded:
            print(f"Downloading {key[0]} ({key[1]}) to {destination}", flush=True)
            downloaded[key] = snapshot_download(repo_id=key[0], revision=key[1], local_dir=destination)
        local = {k:v for k,v in model.items() if k not in {'revision','cache_dir','local_dir'}}
        local.update(source='local', id=str(Path(downloaded[key]).resolve()))
        prepared[role] = local
    return prepared
