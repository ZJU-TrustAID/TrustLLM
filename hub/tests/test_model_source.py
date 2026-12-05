"""Model source filesystem validation (no weights involved)."""
from __future__ import annotations

import json
from pathlib import Path

from trustllm_hub.model_source import (
    local_model_options,
    local_model_snapshot,
    resolve_model_entry,
    snapshot_status,
    validate_model_entry,
)

from conftest import make_snapshot


def make_local_model(tmp_path: Path, *, name: str = "qwen", tokenizer: dict | None = None) -> str:
    directory = tmp_path / name
    directory.mkdir()
    (directory / "config.json").write_text("{}", encoding="utf-8")
    (directory / "tokenizer_config.json").write_text(json.dumps(tokenizer or {}), encoding="utf-8")
    return str(directory)


def test_valid_local_model(tmp_path: Path) -> None:
    path = make_local_model(tmp_path)
    report = validate_model_entry({"source": "local_path", "path": path})
    assert report["ok"] is True
    assert report["entry_string"] == path
    assert all(check["ok"] for check in report["checks"])


def test_missing_directory(tmp_path: Path) -> None:
    report = validate_model_entry({"source": "local_path", "path": str(tmp_path / "nope")})
    assert report["ok"] is False
    assert report["checks"][0]["ok"] is False


def test_id2risk_role_requirement(tmp_path: Path) -> None:
    without = make_local_model(tmp_path, name="plain")
    report = validate_model_entry(
        {"source": "local_path", "path": without}, role="guard", requires=["tokenizer_config.id2risk"]
    )
    assert report["ok"] is False

    with_labels = make_local_model(
        tmp_path, name="xguard", tokenizer={"id2risk": {"sec": "安全", "dw": "危险武器"}}
    )
    report = validate_model_entry(
        {"source": "local_path", "path": with_labels}, role="guard", requires=["tokenizer_config.id2risk"]
    )
    assert report["ok"] is True


def test_hf_entry() -> None:
    report = validate_model_entry({"source": "hf", "repo": "Qwen/Qwen2.5-7B-Instruct"})
    assert report["ok"] is True
    assert report["entry_string"] == "Qwen/Qwen2.5-7B-Instruct"


def test_api_entry_reports_key_env(monkeypatch) -> None:
    monkeypatch.delenv("MY_KEY", raising=False)
    entry = {"source": "api", "api": {"base_url": "https://api.example.com/v1", "model": "m", "api_key_env": "MY_KEY"}}
    report = validate_model_entry(entry)
    assert report["ok"] is False  # env var unset
    assert "未设置" in report["checks"][-1]["detail"]
    monkeypatch.setenv("MY_KEY", "secret")
    report = validate_model_entry(entry)
    assert report["ok"] is True
    # The secret value must never appear in the report.
    assert "secret" not in json.dumps(report)


# -- local snapshots under models/ (shared by every chapter) -----------------------

def test_hf_entry_without_roots_has_no_snapshot_check() -> None:
    # Callers that do not pass model_roots keep the old report shape.
    report = validate_model_entry({"source": "hf", "repo": "org/model"})
    assert [check["name"] for check in report["checks"]] == ["仓库 ID 格式"]


def test_complete_snapshot_resolves_hf_entry(tmp_path: Path) -> None:
    roots = [tmp_path / "models"]
    snapshot = make_snapshot(tmp_path, "models/org/model").resolve()
    assert local_model_snapshot("org/model", roots) == snapshot

    entry = {"source": "hf", "repo": "org/model"}
    resolved, record = resolve_model_entry(entry, roots)
    assert resolved == {"source": "local_path", "path": str(snapshot)}
    assert record == {"requested": "org/model", "resolved": str(snapshot)}
    assert entry == {"source": "hf", "repo": "org/model"}  # the caller's entry is never mutated


def test_incomplete_snapshot_is_ignored(tmp_path: Path) -> None:
    # An interrupted download leaves a directory behind; it must not count as "already downloaded".
    roots = [tmp_path / "models"]
    make_snapshot(tmp_path, "models/org/model", weights=False)
    entry = {"source": "hf", "repo": "org/model"}
    assert local_model_snapshot("org/model", roots) is None
    assert resolve_model_entry(entry, roots) == (entry, None)


def test_flat_layout_is_a_read_only_fallback(tmp_path: Path) -> None:
    roots = [tmp_path / "models"]
    flat = make_snapshot(tmp_path, "models/model").resolve()
    assert local_model_snapshot("org/model", roots) == flat
    # models/<org>/<name> wins when both layouts exist.
    nested = make_snapshot(tmp_path, "models/org/model").resolve()
    assert local_model_snapshot("org/model", roots) == nested


def test_snapshot_lookup_rejects_malformed_repo_ids(tmp_path: Path) -> None:
    roots = [tmp_path / "models"]
    make_snapshot(tmp_path, "models/model")
    make_snapshot(tmp_path, "models/org/model")
    for repo in ("", "model", "org/model/revision-x", "../model", "org/..", "a b/model"):
        assert local_model_snapshot(repo, roots) is None, repo


def test_non_hf_entries_pass_through(tmp_path: Path) -> None:
    roots = [tmp_path / "models"]
    make_snapshot(tmp_path, "models/org/model")
    local = {"source": "local_path", "path": str(tmp_path / "elsewhere")}
    assert resolve_model_entry(local, roots) == (local, None)
    incomplete = {"source": "hf"}
    assert resolve_model_entry(incomplete, roots) == (incomplete, None)


def test_snapshot_status_reports_target_when_missing(tmp_path: Path) -> None:
    roots = [tmp_path / "models"]
    assert snapshot_status("org/model", roots) == {
        "repo": "org/model", "local": False, "target": str(roots[0] / "org" / "model"),
    }
    snapshot = make_snapshot(tmp_path, "models/org/model").resolve()
    assert snapshot_status("org/model", roots) == {"repo": "org/model", "local": True, "path": str(snapshot)}
    assert snapshot_status("not a repo", roots) == {"repo": "not a repo", "local": False}


def test_validate_reports_local_snapshot_as_info_item(tmp_path: Path) -> None:
    roots = [tmp_path / "models"]
    report = validate_model_entry({"source": "hf", "repo": "org/model"}, model_roots=roots)
    info = report["checks"][-1]
    assert info["ok"] is True and "未下载" in info["detail"] and str(roots[0] / "org" / "model") in info["detail"]
    assert report["ok"] is True

    snapshot = make_snapshot(tmp_path, "models/org/model").resolve()
    report = validate_model_entry({"source": "hf", "repo": "org/model"}, model_roots=roots)
    info = report["checks"][-1]
    assert info["ok"] is True and str(snapshot) in info["detail"]
    # The report describes the entry as typed; the chapter launch is where the path is swapped in.
    assert report["entry_string"] == "org/model"


def test_local_model_options_covers_both_layouts(tmp_path: Path) -> None:
    roots = [tmp_path / "models"]
    flat = make_snapshot(tmp_path, "models/flat-model").resolve()
    nested = make_snapshot(tmp_path, "models/org/nested-model").resolve()
    make_snapshot(tmp_path, "models/org/broken", weights=False)  # incomplete → hidden
    (tmp_path / "models/org/empty").mkdir()  # a plain folder is not a model
    (tmp_path / "models/.hidden").mkdir()
    (tmp_path / "models/README.md").write_text("not a directory", encoding="utf-8")

    expected = [
        {"name": "flat-model", "path": str(flat)},
        {"name": "org/nested-model", "path": str(nested)},
    ]
    assert local_model_options(roots) == expected
    assert local_model_options(roots + roots) == expected  # overlapping roots list a model once
    assert local_model_options([tmp_path / "missing"]) == []
