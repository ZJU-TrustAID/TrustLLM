"""Deterministic console paths and training-time local HF snapshots."""
from copy import deepcopy
import hashlib
from .lang import tr
from pathlib import Path
import re
from .model_snapshot import find_local_snapshot


def default_models_root():
    root = Path(__file__).resolve().parents[2]
    return (root.parent if (root.parent / 'hub').is_dir() else root) / 'models'


def local_model_directory(model, project_root, models_root):
    source = model['source']
    if source == 'local':
        path = Path(model['id']).expanduser()
        return (Path(project_root) / path).resolve()
    if source != 'huggingface' or not re.fullmatch(r'[\w.-]+/[\w.-]+', model['id']) or any(p in {'.','..'} for p in model['id'].split('/')):
        raise ValueError(tr("msg.hugging.face.model.ids.must.use.the.org.model.format"))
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
        destination = str(Path(model['local_dir']).expanduser().resolve())
        key = (model['id'], model.get('revision') or 'main', destination)
        if key not in downloaded:
            local_snapshot = find_local_snapshot(model['id'], destination, model.get('revision'))
            if local_snapshot is not None:
                print(f"Using local model {key[0]} ({key[1]}): {local_snapshot}", flush=True)
                downloaded[key] = str(local_snapshot)
            else:
                from huggingface_hub import snapshot_download
                print(f"Downloading {key[0]} ({key[1]}) to {destination}", flush=True)
                downloaded[key] = snapshot_download(repo_id=key[0], revision=key[1], local_dir=destination)
        local = {k:v for k,v in model.items() if k not in {'revision','cache_dir','local_dir'}}
        local.update(source='local', id=str(Path(downloaded[key]).resolve()))
        prepared[role] = local
    return prepared
