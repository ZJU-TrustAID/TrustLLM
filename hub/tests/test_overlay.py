"""Manifest overlays (``chapter.<lang>.yaml``) and language-aware chapter listing.

Covers repo-root ENGLISH_VERSION.md §2.3 / §2.4: an overlay replaces the
translatable manifest fields for one language, must match the base manifest's
roles / keys, and ``GET /api/chapters`` follows the request language.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trustllm_hub.app import create_app
from trustllm_hub.config import DEFAULTS
from trustllm_hub.registry import ManifestError, load_manifest, normalize_language, scan_registry

from conftest import FAKE_MANIFEST, make_chapter_dir as make_chapter, make_config

OVERLAY = """\
lang: en
title: Test Chapter
brief: A fake chapter used by hub tests.
models:
  - {role: default, title: Main model}
params:
  - {key: mode, title: Mode, default: slow, option_labels: {fast: Fast, slow: Slow}}
  - {key: sleep, title: Simulated delay}
"""


def test_overlay_applies_to_english_view_only(tmp_path: Path) -> None:
    directory = make_chapter(tmp_path)
    (directory / "chapter.en.yaml").write_text(OVERLAY, encoding="utf-8")
    manifest = load_manifest(directory / "chapter.yaml")

    assert manifest.supports_language("en") is True
    assert manifest.supports_language("zh") is False

    base = manifest.public_view(port=8999)
    assert base["title"] == "测试章节"
    assert base["models"][0]["title"] == "主模型"
    assert base["params"][0] == {"key": "mode", "type": "enum", "options": ["fast", "slow"], "default": "fast", "title": "模式"}
    assert base["params"][2] == {"key": "fail", "type": "bool", "default": False, "title": "模拟失败"}

    english = manifest.public_view(port=8999, language="en")
    assert english["title"] == "Test Chapter"
    assert english["brief"] == "A fake chapter used by hub tests."
    assert english["toolkit"] == "fakekit"                       # identifiers never change
    assert english["frontend"] == base["frontend"]
    assert [role["role"] for role in english["models"]] == ["default"]
    assert english["models"][0]["title"] == "Main model"
    assert english["models"][0]["default"] == base["models"][0]["default"]
    assert english["params"][0] == {
        "key": "mode", "type": "enum", "options": ["fast", "slow"], "default": "slow",
        "title": "Mode", "option_labels": {"fast": "Fast", "slow": "Slow"},
    }
    assert english["params"][1]["title"] == "Simulated delay"
    assert english["params"][1]["default"] == 0.2                 # not overridden
    assert english["params"][2] == base["params"][2]              # not mentioned: base copy
    assert manifest.public_view(port=8999, language="klingon") == base   # unknown language: base
    assert manifest.public_view(port=8999)["title"] == "测试章节"        # the base view is untouched
    assert base["languages"] == ["zh", "en"]                       # languages the manifest provides text for


def test_unknown_language_is_the_base_language() -> None:
    assert normalize_language("en") == "en"
    assert normalize_language("zh") == "zh"
    assert normalize_language("fr") == "zh"
    assert normalize_language(None) == "zh"


@pytest.mark.parametrize(
    "overlay, message",
    [
        ("lang: en\nunknown: 1\n", "含未知字段"),
        ("lang: fr\ntitle: x\n", "lang 必须是 en"),
        ("lang: en\nparams:\n  - {key: nope, title: x}\n", "找不到"),
        ("lang: en\nmodels:\n  - {role: nobody, title: x}\n", "找不到"),
        ("lang: en\nparams:\n  - {key: mode, wrong: 1}\n", "含未知字段"),
        ("lang: en\nparams:\n  - {key: sleep, default: 1.0}\n", "只能覆盖 text / enum"),
        ("lang: en\nparams:\n  - {key: mode, default: turbo}\n", "必须是 options 之一"),
        ("lang: en\nparams:\n  - {key: mode, option_labels: {turbo: Turbo}}\n", "非选项值"),
        ("lang: en\nparams:\n  - {key: sleep, option_labels: {a: A}}\n", "只适用于 enum"),
    ],
)
def test_overlay_must_match_the_base_manifest(tmp_path: Path, overlay: str, message: str) -> None:
    directory = make_chapter(tmp_path)
    (directory / "chapter.en.yaml").write_text(overlay, encoding="utf-8")
    with pytest.raises(ManifestError, match=message):
        load_manifest(directory / "chapter.yaml")


def test_chapter_without_overlay_keeps_the_base_view(tmp_path: Path) -> None:
    directory = make_chapter(tmp_path)
    manifest = load_manifest(directory / "chapter.yaml")
    assert manifest.supports_language("en") is False
    assert manifest.public_view(language="en") == manifest.public_view()
    assert manifest.public_view()["languages"] == ["zh"]


def test_scan_registry_loads_overlays(tmp_path: Path) -> None:
    first = make_chapter(tmp_path)
    (first / "chapter.en.yaml").write_text(OVERLAY, encoding="utf-8")
    make_chapter(tmp_path, toolkit="plainkit")
    registry = scan_registry([tmp_path / "chapters" / "fakekit", tmp_path / "chapters" / "plainkit"])
    assert registry.get("fakekit").public_view(language="en")["title"] == "Test Chapter"
    assert registry.get("plainkit").public_view(language="en")["title"] == "测试章节"


def test_chapters_endpoint_follows_the_request_language(tmp_path: Path) -> None:
    directory = make_chapter(tmp_path)
    (directory / "chapter.en.yaml").write_text(OVERLAY, encoding="utf-8")
    config = make_config(tmp_path)
    config.workspace.mkdir(parents=True, exist_ok=True)
    client = TestClient(create_app(config))

    default = client.get("/api/chapters").json()[0]
    assert default["title"] == "测试章节"                          # no language: Chinese
    english = client.get("/api/chapters", headers={"X-TrustLLM-Lang": "en"}).json()[0]
    assert english["title"] == "Test Chapter"
    assert english["languages"] == ["zh", "en"]                       # tells the frontend the text is localized
    assert english["params"][0]["option_labels"] == {"fast": "Fast", "slow": "Slow"}
    assert client.get("/api/chapters?lang=en").json()[0]["title"] == "Test Chapter"
    assert client.get("/api/chapters?lang=fr").json()[0]["title"] == "测试章节"
    forced = client.get("/api/chapters?lang=zh", headers={"X-TrustLLM-Lang": "en"}).json()[0]
    assert forced["title"] == "测试章节"                          # query wins over the header


def test_hub_info_reports_the_default_language(tmp_path: Path) -> None:
    make_chapter(tmp_path)
    config = make_config(tmp_path)
    config.workspace.mkdir(parents=True, exist_ok=True)
    client = TestClient(create_app(config))
    assert client.get("/api/hub-info").json()["default_lang"] == "zh"
    assert DEFAULTS["default_lang"] == "zh"
    assert make_config(tmp_path, default_lang="en").default_lang == "en"
    assert make_config(tmp_path, default_lang="klingon").default_lang == "zh"


def test_manifest_overlay_mirrors_the_shipped_fake_manifest() -> None:
    """The overlay used by these tests must keep matching conftest's base manifest."""
    assert "key: mode, type: enum, options: [fast, slow]" in FAKE_MANIFEST
    assert "key: sleep, type: float" in FAKE_MANIFEST
