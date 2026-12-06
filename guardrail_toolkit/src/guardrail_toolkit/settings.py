"""Lightweight environment-card configuration; never loads model weights."""

from .lang import tr
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from threading import Lock

from .lifecycle import idle_minutes
from . import model_paths

ROLE_SECTIONS = {'guard': 'guard', 'target': 'qwen'}
TITLES = {'guard': 'role.guard', 'target': 'role.target'}
EDITABLE = ('model', 'device', 'dtype', 'idle_unload_minutes')
DEFAULT_REPOS = {'guard': 'Alibaba-AAIG/YuFeng-XGuard-Reason-8B', 'target': 'Qwen/Qwen3.5-9B'}


def gpu_devices():
    try:
        result = subprocess.run(['nvidia-smi', '--query-gpu=index,name,memory.free,memory.total',
                                 '--format=csv,noheader,nounits'], capture_output=True, text=True, timeout=3, check=True)
        return [{'index': int(i), 'name': name.strip(), 'memory_free_mb': int(free), 'memory_total_mb': int(total)}
                for i, name, free, total in (line.split(',') for line in result.stdout.splitlines())]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def device_value(value, role):
    if not isinstance(value, str) or not re.fullmatch(r'auto|cpu|cuda:\d+', value):
        raise ValueError(tr("msg.device.must.be.auto.cpu.or.cuda.n"))
    if role == 'target' and value == 'cpu':
        raise ValueError(tr("msg.the.qwen.vllm.backend.requires.a.cuda.gpu"))
    return value


def resolve_devices(config):
    """Resolve auto once per service start, preserving explicit role bindings."""
    config = deepcopy(config)
    available = None
    used = {s.get('device') for s in (config['guard'], config['qwen']) if s.get('device', '').startswith('cuda:')}
    for role, section in ROLE_SECTIONS.items():
        requested = device_value(config[section].get('device', 'auto'), role)
        if requested == 'auto':
            if available is None:
                available = sorted(gpu_devices(), key=lambda g: g['memory_free_mb'], reverse=True)
            candidates = [g for g in available if 'cuda:' + str(g['index']) not in used] or available
            requested = 'cuda:' + str(candidates[0]['index']) if candidates else 'cpu' if role == 'guard' else 'auto'
        config[section]['device'] = requested
        used.add(requested)
    return config


def model_entry(value):
    return {'source': 'local_path', 'path': value} if Path(value).is_absolute() else {'source': 'hf', 'repo': value}


def validate_entry(entry, role):
    checks = []
    def check(key, ok, detail=''):
        checks.append({'id': key, 'name': tr(key), 'ok': bool(ok), 'detail': detail})
    if role not in ROLE_SECTIONS or not isinstance(entry, dict):
        check('check.model_entry', False, tr("msg.provide.a.guard.or.target.role.and.a.model.object"))
    elif entry.get('source') == 'hf':
        repo = entry.get('repo', '')
        valid = isinstance(repo, str) and model_paths.repo_parts(repo) is not None
        check('check.repo_format', valid)
        if valid:
            status = model_paths.snapshot_status(repo)
            check('check.local_snapshot', True, tr('msg.snapshot.local' if status['local'] else 'msg.snapshot.pending',
                  path=status.get('path') or status['target']))
    elif entry.get('source') == 'local_path':
        raw = entry.get('path', '')
        path = Path(raw).expanduser() if isinstance(raw, str) and raw.strip() else None
        check('check.absolute_path', path is not None and path.is_absolute())
        check('check.dir_exists', path is not None and path.is_dir())
        for filename in ['config.json', 'tokenizer_config.json']:
            check(filename, path is not None and (path / filename).is_file())
        if role == 'guard':
            try:
                labels = json.loads((path / 'tokenizer_config.json').read_text())['id2risk']
                valid = isinstance(labels, dict) and 'sec' in labels
            except (OSError, ValueError, KeyError, TypeError):
                valid = False
            check('check.id2risk', valid)
    else:
        check('check.model_source', False, tr("msg.only.local.paths.and.hugging.face.repositories.are.supported"))
    return {'ok': all(c['ok'] for c in checks), 'checks': checks}


def snapshot(config):
    models = {}
    for role, section in ROLE_SECTIONS.items():
        item = config[section]
        models[role] = {**model_entry(item['model']), 'extra': {
            'device': item.get('device', 'auto'),
            'idle_unload_minutes': item.get('idle_unload_minutes', 30 if role == 'guard' else 15)}}
    return {'env': {'device': config['guard'].get('device', 'auto'),
                    'dtype': config['guard'].get('dtype', 'auto'), 'seed': config.get('seed', 0)}, 'models': models}


def load_card_overrides(config, root):
    """Hub supplies ports/commands; locally saved model bindings survive its restart."""
    local = Path(root) / 'config.local.json'
    if local.is_file():
        saved = json.loads(local.read_text())
        if saved.get('_env_card') == 1:
            config = deepcopy(config)
            for section in ROLE_SECTIONS.values():
                for key in EDITABLE:
                    if key in saved[section]:
                        config[section][key] = saved[section][key]
            config['seed'] = saved.get('seed', 0)
    return config


class EnvironmentSettings:
    def __init__(self, root, active_config):
        self.root = Path(root)
        self.active = deepcopy(active_config)
        self.saved = load_card_overrides(active_config, root)
        self._lock = Lock()

    def describe(self):
        with self._lock:
            current, saved = snapshot(self.active), snapshot(self.saved)
        source_defaults = {}
        for role in ROLE_SECTIONS:
            repo = DEFAULT_REPOS[role]
            entries = [saved['models'][role], current['models'][role]]
            local = next((entry['path'] for entry in entries if entry['source'] == 'local_path'), None)
            if local is None:
                root = model_paths.default_models_root(self.root)
                candidates = [root / repo, root / repo.split('/')[-1]]
                local = str(next((path for path in candidates if model_paths.is_complete(path)), candidates[0]).resolve())
            remote = next((entry['repo'] for entry in entries if entry['source'] == 'hf'), repo)
            source_defaults[role] = {'local_path': {'source': 'local_path', 'path': local},
                                     'hf': {'source': 'hf', 'repo': remote}}
        return {'source_defaults': source_defaults, 'roles': [{'role': role, 'title': tr(TITLES[role]), 'accepts': ['local_path', 'hf'],
                           'required': True, 'default': saved['models'][role]} for role in ROLE_SECTIONS],
                'config': saved, 'active': current, 'restart_required': False,
                'pending': saved != current, 'apply_mode': 'next_request'}

    def save(self, payload, on_idle_change=None):
        if not isinstance(payload, dict) or not isinstance(payload.get('env'), dict) or not isinstance(payload.get('models'), dict):
            raise ValueError(tr("msg.configuration.requires.env.and.models.objects"))
        env, models = payload['env'], payload['models']
        dtype, seed = env.get('dtype', 'auto'), env.get('seed', 0)
        if dtype not in ['auto', 'float16', 'bfloat16', 'float32']:
            raise ValueError(tr("msg.unsupported.dtype"))
        if type(seed) is not int or not 0 <= seed <= 2**32 - 1:
            raise ValueError(tr("msg.seed.must.be.an.integer.between.0.and.4294967295"))
        with self._lock:
            config = deepcopy(self.saved)
            for role, section in ROLE_SECTIONS.items():
                entry = models.get(role)
                report = validate_entry(entry, role)
                if not report['ok']:
                    raise ValueError(tr(TITLES[role]) + '：' + '、'.join(c['name'] for c in report['checks'] if not c['ok']))
                extra = entry.get('extra', {})
                if not isinstance(extra, dict):
                    raise ValueError(tr("msg.model.extra.must.be.an.object"))
                value = entry['path'] if entry['source'] == 'local_path' else entry['repo']
                config[section].update(model=str(Path(value).expanduser()) if entry['source'] == 'local_path' else value,
                    device=device_value(extra.get('device', env.get('device', 'auto')), role), dtype=dtype,
                    idle_unload_minutes=idle_minutes(extra.get('idle_unload_minutes', 30 if role == 'guard' else 15)))
            config.update(seed=seed, _env_card=1)
            # Atomic replace: concurrent readers never see a partially written config.
            self.root.mkdir(parents=True, exist_ok=True)
            fd, temp = tempfile.mkstemp(prefix='.env-card-', suffix='.json', dir=self.root)
            try:
                with os.fdopen(fd, 'w') as handle:
                    json.dump(config, handle, ensure_ascii=False, indent=2)
                    handle.write('\n')
                os.replace(temp, self.root / 'config.local.json')
            finally:
                if os.path.exists(temp):
                    os.unlink(temp)
            self.saved = config
            if on_idle_change is not None:
                on_idle_change(config['guard']['idle_unload_minutes'], config['qwen']['idle_unload_minutes'])
                for section in ROLE_SECTIONS.values():
                    self.active[section]['idle_unload_minutes'] = config[section]['idle_unload_minutes']
        result = self.describe()
        result['message'] = tr("msg.configuration.saved.it.will.apply.to.the.next.audit") if result['pending'] else tr("msg.configuration.saved.the.service.is.already.using.these.settings")
        return result

    def apply_pending(self, lifecycle, factory):
        """Capture one configuration for the entire request; newer edits stay pending."""
        with self._lock:
            previous, pending = deepcopy(self.active), deepcopy(self.saved)
        keys = ('model', 'device', 'dtype')
        changed = [section for section in ROLE_SECTIONS.values()
                   if any(previous[section].get(k, 'auto') != pending[section].get(k, 'auto') for k in keys)]
        if changed:
            if factory is None:
                raise ValueError(tr("msg.model.switching.is.not.configured.start.the.service.with.start.py"))
            resolved = deepcopy(pending)
            current = lifecycle.status()['models']
            # Reuse resolved auto bindings for unchanged models, including seed-only edits.
            for section in ROLE_SECTIONS.values():
                if section not in changed and current.get(section, {}).get('device'):
                    resolved[section]['device'] = current[section]['device']
            resolved = resolve_devices(resolved)
            replacements = {section: factory(section, resolved) for section in changed}
            lifecycle.replace_models(replacements)
        with self._lock:
            # A concurrent save may already have updated the live idle policy.
            for section in ROLE_SECTIONS.values():
                pending[section]['idle_unload_minutes'] = self.active[section].get('idle_unload_minutes', 30 if section == 'guard' else 15)
            self.active = deepcopy(pending)
        return pending

    def local_models(self):
        found = {entry['path']: entry for entry in model_paths.local_models(model_paths.default_models_root(self.root))}
        # Keep explicitly configured complete directories visible, even outside models/.
        with self._lock:
            paths = [self.saved[section]['model'] for section in ROLE_SECTIONS.values()]
        for value in paths:
            path = Path(value).expanduser()
            if path.is_absolute() and model_paths.is_complete(path):
                absolute = str(path.resolve())
                found.setdefault(absolute, {'name': path.name, 'path': absolute})
        return sorted(found.values(), key=lambda item: item['name'])
