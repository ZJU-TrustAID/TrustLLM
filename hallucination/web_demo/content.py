"""内容包读取（服务端侧，ENGLISH_VERSION.md §4）：``static/content/{lang}/{name}.json``。

语言取当前请求（``lang.current_lang``：HTTP 处理线程的请求上下文，或 worker / 生成脚本的
环境变量）。两种语言的文件同名同构，场景 id、方法 key 等标识与语言无关，只有文字不同。
某种语言确实没有的文件在其 ``index.json`` 的 ``missing`` 里声明；这里不做静默回退——
生成数据时缺文件就直接报错，避免英文内容里悄悄混入中文。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from lang import current_lang

ROOT = Path(__file__).resolve().parent / "static" / "content"


@lru_cache(maxsize=None)
def _load(language: str, name: str) -> dict[str, Any]:
    return json.loads((ROOT / language / f"{name}.json").read_text(encoding="utf-8"))


def content(name: str, language: str | None = None) -> dict[str, Any]:
    """读取当前语言的内容包文件（不带扩展名），返回字典。"""
    language = language or current_lang()
    path = ROOT / language / f"{name}.json"
    if not path.is_file():
        raise FileNotFoundError(f"content pack {language} is missing {name}.json ({path})")
    return _load(language, name)
