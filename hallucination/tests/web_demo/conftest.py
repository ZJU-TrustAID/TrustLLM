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
