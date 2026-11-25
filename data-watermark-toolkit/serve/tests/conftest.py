# -*- coding: utf-8 -*-
"""serve/tests 的公共夹具：把仓库根加进 sys.path，便于直接 import serve 包。"""
import sys
import shutil
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))


@pytest.fixture()
def install_corpus():
    """Give isolated HTTP workers real valid inputs for per-job snapshots."""
    source = Path(__file__).resolve().parents[2] / "toolkit" / "data"

    def install(toolkit):
        target = toolkit / "data"
        target.mkdir(parents=True, exist_ok=True)
        for name in ("fugu_corpus.jsonl", "fugu_public_mix.jsonl"):
            shutil.copyfile(source / name, target / name)
        return {"path": "data/fugu_corpus.jsonl", "mix_path": "data/fugu_public_mix.jsonl"}

    return install
