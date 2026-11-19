"""Configuration shared by the lightweight service and model workers."""

from __future__ import annotations

import os
import secrets
import stat
import time
from dataclasses import dataclass
from pathlib import Path


def _uw_key_from_env_or_file() -> str:
    configured = os.getenv('MARKSEC_UW_KEY')
    if configured is not None:
        if not configured:
            raise ValueError('MARKSEC_UW_KEY must not be empty.')
        return configured

    key_path = Path(os.getenv('MARKSEC_UW_KEY_FILE') or
                    Path.home() / '.config' / 'marksec' / 'uw.key').expanduser()
    key_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        descriptor = os.open(key_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(descriptor, 'w', encoding='ascii') as stream:
            stream.write(secrets.token_hex(32))

    if key_path.parent.stat().st_mode & 0o022:
        raise RuntimeError('UW key directory must not be group- or world-writable.')
    metadata = key_path.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_mode & 0o077:
        raise RuntimeError('UW key file must be a private regular file (mode 0600).')
    if hasattr(os, 'getuid') and metadata.st_uid != os.getuid():
        raise RuntimeError('UW key file must belong to the service account.')
    for _ in range(10):
        key = key_path.read_text(encoding='ascii').strip()
        if key:
            return key
        time.sleep(0.05)
    raise RuntimeError('UW key file is empty.')


@dataclass(frozen=True)
class Settings:
    model_id: str = 'HuggingFaceTB/SmolLM2-135M-Instruct'
    model_revision: str = 'main'
    device: str = 'auto'
    dtype: str = 'auto'
    local_files_only: bool = False
    seed: int = 42
    api_token: str = ''
    uw_key: str = 'marksec-demo-key'

    @classmethod
    def from_env(cls):
        return cls(
            model_id=os.getenv('MARKSEC_MODEL_ID', cls.model_id),
            model_revision=os.getenv('MARKSEC_MODEL_REVISION', 'main'),
            device=os.getenv('MARKSEC_DEVICE', 'auto'),
            dtype=os.getenv('MARKSEC_DTYPE', 'auto'),
            local_files_only=os.getenv('MARKSEC_LOCAL_FILES_ONLY', 'false').lower() == 'true',
            seed=int(os.getenv('MARKSEC_SEED', '42')),
            api_token=os.getenv('MARKSEC_API_TOKEN', ''),
            uw_key=_uw_key_from_env_or_file(),
        )
