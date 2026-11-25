"""语言解析与服务端文案（仓库根 ENGLISH_VERSION.md §3.1、§3.2；其他章节可照抄本文件）。

请求级：请求头 ``X-TrustLLM-Lang``、查询参数 ``lang``、JSON 体的 ``lang`` 字段三者等价，
显式传入优先，其次环境变量 ``TRUSTLLM_LANG``，最后回落中文（不携带就是中文，老页面不受影响）。

进程级：派发 worker / 训练子进程时用 ``lang_env()`` 把本次请求的语言写进子进程环境，
子进程内的 ``tr()`` 读环境变量。

文案：``messages/{zh,en}.json``，键 → 文案，``{name}`` 占位符；英文缺键回退中文。
HTTP 处理线程在入口调用 ``use_request_lang()`` 记下本次请求的语言，同线程之后的 ``tr()``
据此返回文案。
"""
from __future__ import annotations

import json
import os
from contextvars import ContextVar
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

LANGUAGES = ("zh", "en")
BASE_LANGUAGE = "zh"
HEADER = "X-TrustLLM-Lang"
ENV_VAR = "TRUSTLLM_LANG"
MESSAGES_DIR = Path(__file__).resolve().parent / "messages"

_CURRENT: ContextVar[str | None] = ContextVar("trustllm_request_lang", default=None)
_MESSAGES: dict[str, dict[str, str]] | None = None


def normalize(value: Any) -> str:
    """合法语言返回自身，其余返回空串（一律按中文处理）。"""
    return value if isinstance(value, str) and value in LANGUAGES else ""


def env_lang() -> str:
    """进程级语言：环境变量 TRUSTLLM_LANG，缺省中文。"""
    return normalize(os.environ.get(ENV_VAR)) or BASE_LANGUAGE


def request_lang(query: str = "", headers: Any = None, payload: Any = None) -> str:
    """一次请求的语言：显式传入（查询参数 / 请求头 / 请求体）> 环境变量 > 中文。

    ``headers`` 传 http.server 的 ``self.headers``（键不分大小写）；查询串用
    ``urlsplit(self.path).query`` 传入——不要为了取语言去改原有的路径匹配。
    """
    candidates: list[Any] = []
    if query:
        candidates.extend(parse_qs(query).get("lang", []))
    if headers is not None:
        candidates.append(headers.get(HEADER))
    if isinstance(payload, dict):
        candidates.append(payload.get("lang"))
    for candidate in candidates:
        value = normalize(candidate)
        if value:
            return value
    return env_lang()


def use_request_lang(lang: str) -> str:
    """HTTP 处理线程入口调用：记住本次请求的语言，供同线程后续的 tr() 使用。"""
    value = normalize(lang) or BASE_LANGUAGE
    _CURRENT.set(value)
    return value


def current_lang() -> str:
    """当前生效的语言：有请求上下文用请求的，否则用环境变量（worker 子进程 / 命令行）。"""
    return _CURRENT.get() or env_lang()


def lang_env(lang: str | None = None) -> dict[str, str]:
    """派发子进程时并入环境变量；不传 lang 用当前语言。"""
    return {ENV_VAR: normalize(lang) or current_lang()}


def _messages() -> dict[str, dict[str, str]]:
    global _MESSAGES
    if _MESSAGES is None:
        _MESSAGES = {}
        for language in LANGUAGES:
            path = MESSAGES_DIR / f"{language}.json"
            _MESSAGES[language] = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    return _MESSAGES


def tr(key: str, **params: Any) -> str:
    """按当前语言取服务端文案；``{name}`` 占位符用 params 填充；缺键回退中文，再缺返回键名。"""
    table = _messages()
    text = table.get(current_lang(), {}).get(key) or table.get(BASE_LANGUAGE, {}).get(key) or key
    return text.format(**params) if params else text
