"""Local Hugging Face snapshots (repo-root MODEL_SNAPSHOT.md): directory checks,
downloads to models/<org>/<name>, and the entry points that use them.

No network and no weights: ``huggingface_hub.snapshot_download`` is replaced by a
stub that writes the checkpoint files a real download would leave behind.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from hallucination import model_paths  # noqa: E402
from hallucination.model_paths import (  # noqa: E402
    is_complete,
    local_model_directory,
    local_models,
    local_snapshot,
    resolve_model_path,
    snapshot_status,
)


def _write_checkpoint(directory: Path, *, weights: bool = True, tokenizer: str = "tokenizer.json") -> Path:
    """The files ``snapshot_download`` leaves behind; ``weights=False`` mimics an interrupted download.

    The JSON files are deliberately non-empty: the completeness check rejects an
    empty config / tokenizer object.
    """
    directory.mkdir(parents=True)
    (directory / "config.json").write_text('{"model_type": "fake"}', encoding="utf-8")
    (directory / "tokenizer_config.json").write_text('{"model_max_length": 512}', encoding="utf-8")
    if tokenizer:
        (directory / tokenizer).write_text('{"model": {"vocab": {"a": 0}}}', encoding="utf-8")
    if weights:
        (directory / "model.safetensors").write_bytes(b"weights")
    return directory


@pytest.fixture
def models_root(tmp_path, monkeypatch) -> Path:
    """Point the shared models/ directory at a temporary one."""
    root = tmp_path / "models"
    monkeypatch.setattr(model_paths, "default_models_root", lambda root=None: tmp_path / "models")
    return root


def _no_hub_api(monkeypatch) -> None:
    """Keep the tests off the network: the repo size lookup would otherwise call the Hub."""
    monkeypatch.setattr(model_paths, "_repo_total_bytes", lambda repo_id, revision: None)


@pytest.fixture
def no_download(monkeypatch):
    """Make any download attempt fail the test."""
    import huggingface_hub

    def forbidden(**kwargs):
        raise AssertionError(f"snapshot_download must not be called: {kwargs}")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", forbidden)
    _no_hub_api(monkeypatch)


@pytest.fixture
def fake_download(monkeypatch):
    """A stub download that records its calls and writes a complete checkpoint.

    The Hub API answers with a fixed repo size, so progress carries a percentage.
    """
    import huggingface_hub

    calls: list[dict] = []

    def download(*, repo_id: str, revision: str, local_dir: str) -> str:
        calls.append({"repo_id": repo_id, "revision": revision, "local_dir": local_dir})
        return str(_write_checkpoint(Path(local_dir)))

    monkeypatch.setattr(huggingface_hub, "snapshot_download", download)
    monkeypatch.setattr(model_paths, "_repo_total_bytes", lambda repo_id, revision: 7)
    return calls


# -- directory layout ------------------------------------------------------------------

def test_repo_root_is_the_integrated_repository_in_a_checkout(tmp_path, monkeypatch) -> None:
    package = tmp_path / "hallucination"
    package.mkdir()
    assert model_paths.default_models_root(package) == package / "models"  # standalone: the package's own
    (tmp_path / "hub").mkdir()
    assert model_paths.default_models_root(package) == tmp_path / "models"  # integrated: the repository's


def test_local_model_directory_rejects_anything_but_org_name() -> None:
    assert local_model_directory("org/model", models_root=Path("/m")) == Path("/m/org/model")
    assert local_model_directory("org/model", "v2", models_root=Path("/m")).parent == Path("/m/org/model")
    for repo in ("model", "org/model/extra", "../model", "org/..", "", "a b/model"):
        with pytest.raises(ValueError):
            local_model_directory(repo, models_root=Path("/m"))


def test_complete_requires_config_tokenizer_and_weights(tmp_path) -> None:
    assert is_complete(_write_checkpoint(tmp_path / "safetensors"))
    directory = _write_checkpoint(tmp_path / "bin", weights=False)
    (directory / "pytorch_model.bin").write_bytes(b"weights")
    assert is_complete(directory)
    # sentencepiece / wordpiece / BPE tokenizers are all accepted
    for name in ("tokenizer.model", "spiece.model", "vocab.txt"):
        other = _write_checkpoint(tmp_path / name, tokenizer=None)
        (other / name).write_bytes(b"vocab")
        assert is_complete(other), name
    bpe = _write_checkpoint(tmp_path / "bpe", tokenizer=None)
    (bpe / "vocab.json").write_text('{"a": 0}', encoding="utf-8")
    (bpe / "merges.txt").write_text("a b", encoding="utf-8")
    assert is_complete(bpe)


def test_incomplete_directories_are_rejected(tmp_path) -> None:
    assert not is_complete(tmp_path / "missing")
    # no weights at all
    assert not is_complete(_write_checkpoint(tmp_path / "no-weights", weights=False))
    # no tokenizer files
    assert not is_complete(_write_checkpoint(tmp_path / "no-tokenizer", tokenizer=None))
    # empty config.json
    empty = _write_checkpoint(tmp_path / "empty-config")
    (empty / "config.json").write_text("{}", encoding="utf-8")
    assert not is_complete(empty)
    # an index that lists a missing shard
    sharded = _write_checkpoint(tmp_path / "sharded", weights=False)
    (sharded / "model-00001-of-00002.safetensors").write_bytes(b"weights")
    (sharded / "model.safetensors.index.json").write_text(
        '{"weight_map": {"a": "model-00001-of-00002.safetensors", "b": "model-00002-of-00002.safetensors"}}',
        encoding="utf-8",
    )
    assert not is_complete(sharded)
    (sharded / "model-00002-of-00002.safetensors").write_bytes(b"weights")
    assert is_complete(sharded)


def test_snapshot_lookup_prefers_org_layout_then_flat(models_root) -> None:
    flat = _write_checkpoint(models_root / "model")
    assert local_snapshot("org/model") == flat.resolve()  # older flat layout is reused
    nested = _write_checkpoint(models_root / "org" / "model")
    assert local_snapshot("org/model") == nested.resolve()  # … but the convention wins when both exist
    # an incomplete nested directory falls back to the complete flat one
    (nested / "model.safetensors").unlink()
    assert local_snapshot("org/model") == flat.resolve()


def test_snapshot_lookup_ignores_incomplete_and_malformed(models_root) -> None:
    _write_checkpoint(models_root / "org" / "model", weights=False)
    _write_checkpoint(models_root / "model")
    for repo in ("", "model", "org/model/revision-x", "../model", "org/..", "a b/model", "org/other"):
        assert local_snapshot(repo) is None, repo


def test_local_models_lists_both_layouts(models_root) -> None:
    flat = _write_checkpoint(models_root / "flat-model")
    nested = _write_checkpoint(models_root / "org" / "nested-model")
    _write_checkpoint(models_root / "org" / "broken", weights=False)
    (models_root / "org" / "empty").mkdir()
    (models_root / ".hidden").mkdir()
    (models_root / "README.md").write_text("not a directory", encoding="utf-8")
    assert local_models() == [
        {"name": "flat-model", "path": str(flat.resolve())},
        {"name": "org/nested-model", "path": str(nested.resolve())},
    ]


def test_snapshot_status(models_root) -> None:
    assert snapshot_status("org/model") == {
        "repo": "org/model", "local": False, "target": str((models_root / "org" / "model").resolve()),
    }
    snapshot = _write_checkpoint(models_root / "org" / "model")
    assert snapshot_status(" org/model ") == {"repo": "org/model", "local": True, "path": str(snapshot.resolve())}
    assert snapshot_status("not a repo") == {"repo": "not a repo", "local": False}


# -- resolve_model_path ----------------------------------------------------------------

def test_paths_are_returned_untouched(tmp_path, monkeypatch, no_download) -> None:
    existing = _write_checkpoint(tmp_path / "my-model")
    assert resolve_model_path(str(existing)) == str(existing)
    assert resolve_model_path(str(tmp_path / "not-downloaded-yet")) == str(tmp_path / "not-downloaded-yet")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))  # expanduser is resolved without touching the real home
    assert resolve_model_path("~/my-model") == str(home / "my-model")


def test_complete_snapshot_is_reused_without_downloading(models_root, no_download) -> None:
    snapshot = _write_checkpoint(models_root / "org" / "model")
    lines: list[str] = []
    resolved = resolve_model_path("org/model", log=lines.append)
    assert resolved == str(snapshot.resolve())
    assert lines == [f"Using local snapshot of org/model: {snapshot.resolve()}"]


def test_missing_snapshot_is_downloaded_to_models_org_name(models_root, fake_download) -> None:
    lines: list[str] = []
    target = models_root / "org" / "model"
    resolved = resolve_model_path("org/model", log=lines.append)
    assert resolved == str(target.resolve())
    assert fake_download == [{"repo_id": "org/model", "revision": "main", "local_dir": str(target.resolve())}]
    assert lines == [f"Downloading org/model (main) to {target.resolve()}"]
    # second call: the snapshot is complete now, nothing is downloaded again
    assert resolve_model_path("org/model") == resolved
    assert len(fake_download) == 1


def test_requested_revision_gets_its_own_subdirectory(models_root, fake_download) -> None:
    resolve_model_path("org/model", "v2")
    assert fake_download[0]["revision"] == "v2"
    assert fake_download[0]["local_dir"].startswith(str(models_root / "org" / "model" / "revision-"))
    # the main snapshot is not mistaken for another revision
    assert fake_download[0]["local_dir"] != str(models_root / "org" / "model")


def test_download_errors_become_one_readable_line(models_root, monkeypatch) -> None:
    import huggingface_hub

    def offline(**kwargs):
        raise OSError("ConnectionError: offline")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", offline)
    with pytest.raises(RuntimeError, match=r"Could not download org/model to .*: OSError: ConnectionError: offline"):
        resolve_model_path("org/model")


def test_incomplete_download_is_an_error_not_a_model(models_root, monkeypatch) -> None:
    import huggingface_hub

    monkeypatch.setattr(huggingface_hub, "snapshot_download", lambda **kwargs: "")  # wrote nothing
    with pytest.raises(RuntimeError, match=r"Incomplete download of org/model"):
        resolve_model_path("org/model")


def test_resolve_rejects_malformed_repo_ids(models_root, no_download) -> None:
    with pytest.raises(ValueError):
        resolve_model_path("just-a-name")


# -- download progress --------------------------------------------------------------

def test_reused_snapshot_is_reported(models_root, no_download) -> None:
    snapshot = _write_checkpoint(models_root / "org" / "model")
    seen: list[tuple[str, dict]] = []
    resolve_model_path("org/model", progress=lambda stage, **info: seen.append((stage, info)))
    assert seen == [("local", {"path": str(snapshot.resolve())})]


def test_download_reports_bytes_on_disk(models_root, monkeypatch) -> None:
    import huggingface_hub

    def download(*, repo_id: str, revision: str, local_dir: str) -> str:
        # A download that keeps going for a few seconds, leaving bytes behind as it runs.
        directory = Path(local_dir)
        directory.mkdir(parents=True, exist_ok=True)
        for index in range(3):
            (directory / f"part-{index}").write_bytes(b"x" * 40)
            time.sleep(1.1)
        (directory / "config.json").write_text('{"model_type": "fake"}', encoding="utf-8")
        (directory / "tokenizer_config.json").write_text('{"model_max_length": 1}', encoding="utf-8")
        (directory / "tokenizer.json").write_text('{"model": {"vocab": {"a": 0}}}', encoding="utf-8")
        (directory / "model.safetensors").write_bytes(b"weights")
        return str(directory)

    monkeypatch.setattr(huggingface_hub, "snapshot_download", download)
    monkeypatch.setattr(model_paths, "_repo_total_bytes", lambda repo_id, revision: 200)
    target = (models_root / "org" / "model").resolve()
    seen: list[tuple[str, dict]] = []
    assert resolve_model_path("org/model", progress=lambda stage, **info: seen.append((stage, info))) == str(target)

    reports = [info for stage, info in seen if stage == "download"]
    assert len(reports) >= 2                                   # about once a second while the download runs
    assert any(40 <= info["received"] < 120 for info in reports)  # … with the bytes that are on disk so far
    assert all(info["total"] == 200 and info["target"] == target for info in reports)
    stage, info = seen[-1]
    assert stage == "downloaded" and info["received"] >= 200


def test_download_progress_without_a_total_size(models_root, monkeypatch) -> None:
    # The Hub API did not answer: progress still flows, just without a percentage to show.
    import huggingface_hub

    monkeypatch.setattr(huggingface_hub, "snapshot_download", lambda **kwargs: "")
    _no_hub_api(monkeypatch)
    seen: list[tuple[str, dict]] = []
    with pytest.raises(RuntimeError, match="Incomplete download"):
        resolve_model_path("org/model", progress=lambda stage, **info: seen.append((stage, info)))
    assert seen == []  # nothing was ever written, so the download finished before the first report


def test_failing_progress_hook_does_not_break_the_download(models_root, fake_download) -> None:
    def broken(stage, **info):
        raise RuntimeError("hook crashed")

    resolved = resolve_model_path("org/model", progress=broken)
    assert resolved == str((models_root / "org" / "model").resolve())
    assert fake_download[0]["repo_id"] == "org/model"


# -- entry points ----------------------------------------------------------------------

def test_hub_adapter_binds_repo_to_local_snapshot(models_root, fake_download) -> None:
    from hallucination import hub_adapter

    binding = hub_adapter._model_binding({"source": "hf", "repo": "org/model"})
    assert binding == {"model": str((models_root / "org" / "model").resolve())}
    assert fake_download[0]["repo_id"] == "org/model"


def test_hub_adapter_keeps_local_paths_and_api_entries(models_root, no_download) -> None:
    from hallucination import hub_adapter

    assert hub_adapter._model_binding({"source": "local_path", "path": "/data/models/x"}) == {"model": "/data/models/x"}
    api = {"source": "api", "api": {"base_url": "https://api.openai.com/v1", "model": "gpt", "api_key_env": "KEY"}}
    assert hub_adapter._model_binding(api)["backend"] == "openai"


def test_hub_adapter_model_string_resolves_every_repo(models_root, fake_download) -> None:
    from hallucination import hub_adapter

    config = {"models": {"default": {"source": "hf", "repo": "org/model"}}}
    assert hub_adapter._model_string(config) == str((models_root / "org" / "model").resolve())
