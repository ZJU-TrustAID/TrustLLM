"""Method registry for the tutorial mode — catalog text comes from the content pack.

The demo is prompt-driven, MarkSec-style: the user picks a preset prompt
(a *theme*), explicitly selects one method from the page's option groups,
and hits generate — the demo then shows the result for that theme. No
method is picked automatically; prompts a method cannot demonstrate simply
disable its option.

``static/content/{lang}/catalog.json`` holds, per language, the themes and the
three method lists (white-box detection, black-box detection, mitigation)
together with the groups the page renders. Identifiers (``key``,
``signal_type``, ``level``, ``scenarios``, ``available``) are language
neutral and must match across languages; only the wording differs
(ENGLISH_VERSION.md §4.3). The module-level constants expose the Chinese
base catalog for existing callers and tests.
"""
from __future__ import annotations

from typing import Any

from content import content
from lang import BASE_LANGUAGE, tr

# 方法列表 ↔ 页面分组（分组里的 methods 以 key 引用方法列表）
_LISTS_AND_GROUPS = (
    ("detection_whitebox", "detection_whitebox_groups"),
    ("detection_blackbox", "detection_blackbox_groups"),
    ("mitigation", "mitigation_groups"),
)


def load(language: str | None = None) -> dict[str, Any]:
    """Catalog of one language (default: the current request's); group methods are expanded."""
    data = content("catalog", language)
    catalog = dict(data)
    for list_key, group_key in _LISTS_AND_GROUPS:
        by_key = {method["key"]: method for method in data[list_key]}
        catalog[group_key] = [
            {**group, "methods": [by_key[key] for key in group["methods"]]}
            for group in data[group_key]
        ]
    return catalog


def methods(catalog: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """All methods of a catalog by key (every builder in presets_* documents its scenarios here)."""
    table: dict[str, dict[str, Any]] = {}
    for list_key, _group_key in _LISTS_AND_GROUPS:
        table.update({method["key"]: method for method in catalog[list_key]})
    return table


def catalog_payload(language: str | None = None) -> dict[str, Any]:
    """Serializable catalog for ``GET /api/catalog``."""
    catalog = load(language)
    keys = ["themes", *(key for pair in _LISTS_AND_GROUPS for key in pair)]
    return {**{key: catalog[key] for key in keys}, "note": tr("catalog.note")}


def resolve(method_key: str, scenario_id: str, language: str | None = None) -> dict[str, Any]:
    table = methods(load(language))
    if method_key not in table:
        raise ValueError(tr("error.unknown_method", method=method_key))
    method = table[method_key]
    if scenario_id not in method["scenarios"]:
        raise ValueError(tr("error.unsupported_scenario", method=method_key, scenario=scenario_id))
    return method


# Chinese base catalog: kept as module constants for existing callers and tests.
_BASE = load(BASE_LANGUAGE)
DETECTION_WHITEBOX: list[dict[str, Any]] = _BASE["detection_whitebox"]
DETECTION_BLACKBOX: list[dict[str, Any]] = _BASE["detection_blackbox"]
MITIGATION: list[dict[str, Any]] = _BASE["mitigation"]
DETECTION_WHITEBOX_GROUPS: list[dict[str, Any]] = _BASE["detection_whitebox_groups"]
DETECTION_BLACKBOX_GROUPS: list[dict[str, Any]] = _BASE["detection_blackbox_groups"]
MITIGATION_GROUPS: list[dict[str, Any]] = _BASE["mitigation_groups"]
THEMES: list[dict[str, Any]] = _BASE["themes"]
METHODS: dict[str, dict[str, Any]] = methods(_BASE)
