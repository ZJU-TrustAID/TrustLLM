from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
WEB_DEMO = ROOT / "web_demo"
for path in (str(SRC), str(WEB_DEMO)):
    if path not in sys.path:
        sys.path.insert(0, path)


def _write_snapshot(models_root: Path, relative: str, *, weights: bool = True) -> Path:
    """models/ 下的假 checkpoint；weights=False 时缺权重（模拟中断的下载）。

    JSON 文件不能是空对象：完整性检查会把空的 config / tokenizer 判为不完整。"""
    directory = models_root / relative
    directory.mkdir(parents=True)
    (directory / "config.json").write_text('{"model_type": "fake"}', encoding="utf-8")
    (directory / "tokenizer_config.json").write_text('{"model_max_length": 512}', encoding="utf-8")
    (directory / "tokenizer.json").write_text('{"model": {"vocab": {"a": 0}}}', encoding="utf-8")
    if weights:
        (directory / "model.safetensors").write_bytes(b"weights")
    return directory


@pytest.fixture
def models_root(tmp_path, monkeypatch) -> Path:
    """把共享模型目录指到临时目录：本章对 models/ 的查询与下载都落在 tmp_path/models。"""
    from hallucination import model_paths

    root = tmp_path / "models"
    monkeypatch.setattr(model_paths, "default_models_root", lambda root=None: tmp_path / "models")
    return root


@pytest.fixture
def make_snapshot(models_root):
    """在 models_root 下造一个假 checkpoint：``make_snapshot("org/model", weights=False)``。"""
    def make(relative: str, *, weights: bool = True) -> Path:
        return _write_snapshot(models_root, relative, weights=weights)

    return make


@pytest.fixture(autouse=True)
def _isolated_request_language():
    """每个测试都从「没有请求上下文、没有 TRUSTLLM_LANG」开始（缺省即中文），
    测试里设置的语言不会漏到后面的测试。"""
    import lang

    token = lang._CURRENT.set(None)
    saved = os.environ.pop(lang.ENV_VAR, None)
    try:
        yield
    finally:
        lang._CURRENT.reset(token)
        if saved is not None:
            os.environ[lang.ENV_VAR] = saved
