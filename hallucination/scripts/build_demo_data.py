"""Precompute the preset replay data of the web demo for every language.

For every (method, scenario) pair this runs the web_demo preset builders — the
toolkit's real scorers and decoding math on canned teaching data, no model
calls — and writes the catalog plus all results to
``web_demo/static/content/{lang}/demo.json``. The page replays these payloads
statically, so preset replay needs no Python backend.

Ported from the textbook site's ``scripts/generate_hallucination_demo.py``.
Edit the canned inputs in ``web_demo/static/content/{lang}/`` (catalog.json,
scenarios.json, fixtures.json) and the wording in ``web_demo/messages/``, then
re-run. Both language packs are produced by the same code
(ENGLISH_VERSION.md §4.3).

Usage (paths are resolved from this file, so run from anywhere):

    python scripts/build_demo_data.py              # every language in lang.LANGUAGES
    python scripts/build_demo_data.py --lang en    # one language
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "web_demo"))

import catalog as tutorial_catalog  # noqa: E402
import presets_detection  # noqa: E402
import presets_mitigation  # noqa: E402
from lang import LANGUAGES, use_request_lang  # noqa: E402

CONTENT = ROOT / "web_demo" / "static" / "content"


def slim_detection_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Keep only the fields the page renders.

    ``method_scores`` collapses to the score-table columns and ``metadata``
    (trace/cost internals) is dropped: the viz blocks already carry what the
    page shows.
    """

    return {
        "method": payload["method"],
        "scenario": payload["scenario"],
        "prompt": payload["prompt"],
        **({"risk": payload["risk"], "confidence": payload["confidence"]} if "risk" in payload else {}),
        **({"context": payload["context"]} if payload.get("context") else {}),
        "compare": payload["compare"],
        "token_marks": payload["token_marks"],
        "method_scores": [
            {
                "method": item["method"],
                "level": item["level"],
                "signal_type": item["signal_type"],
                "risk": item["risk"],
                "score": item["score"],
            }
            for item in payload["method_scores"]
        ],
        "viz": payload["viz"],
        "warnings": payload["warnings"],
    }


def build(language: str) -> dict[str, Any]:
    """Catalog plus every (method, scenario) result of one language."""
    use_request_lang(language)
    results: dict[str, dict] = {}
    for method_key, method in tutorial_catalog.methods(tutorial_catalog.load(language)).items():
        for scenario_id in method["scenarios"]:
            if method_key in presets_mitigation.BUILDERS:
                payload = presets_mitigation.run_mitigation_method(method_key, scenario_id)
            else:
                payload = presets_detection.run_detection_method(method_key, scenario_id)
            results[f"{method_key}|{scenario_id}"] = slim_detection_payload(payload)
    catalog = tutorial_catalog.catalog_payload(language)
    # A method may verify another answer than the theme's own (FActScore checks a longer
    # one that splits into atomic facts). The page replays that answer in the chat when
    # the method is selected, so the bubble, the result card and the process show one text.
    themes = copy.deepcopy(catalog["themes"])
    for theme in themes:
        method_responses = {
            key: response
            for key in theme["available"]["detection"] + theme["available"]["mitigation"]
            if (response := presets_detection.method_response(key, theme["id"])) and response != theme["response"]
        }
        if method_responses:
            theme["method_responses"] = method_responses
    return {
        "themes": themes,
        "detection_whitebox": catalog["detection_whitebox"],
        "detection_blackbox": catalog["detection_blackbox"],
        "detection_blackbox_groups": catalog["detection_blackbox_groups"],
        "mitigation": catalog["mitigation"],
        "results": results,
    }


def write(language: str) -> Path:
    data = build(language)
    target = CONTENT / language / "demo.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"[{language}] wrote {target.relative_to(ROOT)} "
          f"({len(data['results'])} results, {target.stat().st_size / 1024:.0f} KB)")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lang", action="append", choices=LANGUAGES,
                        help="language to build (repeatable); default: every language")
    args = parser.parse_args(argv)
    for language in args.lang or LANGUAGES:
        write(language)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
