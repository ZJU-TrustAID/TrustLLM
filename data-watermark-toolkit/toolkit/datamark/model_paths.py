"""Local Hugging Face snapshots shared by every entry point of this package.

Directory convention, identical in every chapter (repo-root ``MODEL_SNAPSHOT.md``)::

    <repo-root>/models/<org>/<name>

Before anything touches the network that directory is checked: a complete
snapshot is used as a plain local path, so a model is downloaded once and
shared by every chapter instead of landing in ``~/.cache/huggingface``. Reads
also accept the flat ``models/<name>`` layout of older checkouts; downloads
always go to ``models/<org>/<name>``.

Path calculation is side-effect free. Only ``resolve_model_path`` downloads,
and it must only be called where weights are about to be loaded — health
checks, validation and preset replay never download (repo-root
``MODEL_LIFECYCLE.md``).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

# The package root: the folder that holds chapter.yaml, src/ and web_demo/.
ROOT = Path(__file__).resolve().parents[2]
_REPO_ID_PART = re.compile(r"[\w.-]+")
# Hugging Face downloads go through a mirror by default, like the alignment console.
DEFAULT_HF_ENDPOINT = "https://hf-mirror.com"


def use_default_hf_endpoint() -> None:
    """Route Hugging Face downloads through the mirror unless ``HF_ENDPOINT`` already says otherwise.

    huggingface_hub reads the variable when it is imported, so every entry point that may
    download calls this before importing transformers / huggingface_hub. An existing value
    always wins; an empty one counts as unset, because an empty endpoint cannot work.
    """
    os.environ["HF_ENDPOINT"] = os.environ.get("HF_ENDPOINT") or DEFAULT_HF_ENDPOINT


def default_models_root(root: Path | None = None) -> Path:
    """``models/`` of the integrated repository; the package's own ``models/`` when deployed standalone."""
    if root is None:
        if override := os.environ.get("DATAMARK_MODELS_DIR"):
            return Path(override).expanduser().resolve()
        if not (Path(__file__).resolve().parents[1] / "pyproject.toml").is_file():
            return Path.home() / "models"
        root = ROOT
    root = Path(root)
    return (root.parent if (root.parent / "hub").is_dir() else root) / "models"


def repo_parts(repo_id: str) -> list[str] | None:
    """``[org, name]`` of a well-formed two-segment repo id, else ``None`` (no ``.`` / ``..`` segments)."""
    parts = str(repo_id or "").strip().split("/")
    if len(parts) != 2 or any(not _REPO_ID_PART.fullmatch(part) or part in {".", ".."} for part in parts):
        return None
    return parts


def local_model_directory(repo_id: str, revision: str | None = None, *, models_root: Path | None = None) -> Path:
    """Where a repo id is (or would be) downloaded: ``models/<org>/<name>[/revision-<slug>-<sha8>]``."""
    parts = repo_parts(repo_id)
    if parts is None:
        raise ValueError(f"Invalid Hugging Face model ID: {repo_id!r}")
    base = Path(models_root) if models_root is not None else default_models_root()
    directory = base.joinpath(*parts)
    revision = revision or "main"
    if revision != "main":
        slug = re.sub(r"[^a-zA-Z0-9_.-]", "-", revision)[:40].strip(".-") or "revision"
        directory /= "revision-" + slug + "-" + hashlib.sha256(revision.encode()).hexdigest()[:8]
    return directory.resolve()


def is_complete(directory: Path) -> bool:
    """config + tokenizer + weights on disk, and every shard the index lists.

    Never tensor contents or remote freshness. An interrupted download leaves a
    directory behind; it must not count as downloaded, or every later run
    would try to load it and fail.
    """
    directory = Path(directory)

    def present(name: str) -> bool:
        path = directory / name
        return path.is_file() and path.stat().st_size > 0

    def read_object(name: str) -> dict[str, Any]:
        value = json.loads((directory / name).read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("Expected a JSON object")
        return value

    try:
        if not read_object("config.json"):
            return False
        read_object("tokenizer_config.json")
        if present("tokenizer.json"):
            if not read_object("tokenizer.json"):
                return False
        elif not (present("tokenizer.model") or present("spiece.model") or present("vocab.txt")
                  or (present("vocab.json") and present("merges.txt"))):
            return False

        # Follow Transformers' format preference; do not accept a bin fallback
        # when a safetensors index exists but refers to missing shards.
        for weights in ("model.safetensors", "pytorch_model.bin"):
            if (directory / weights).exists():
                return present(weights)
            index = weights + ".index.json"
            if (directory / index).exists():
                mapping = read_object(index).get("weight_map")
                if not isinstance(mapping, dict) or not mapping:
                    return False
                for shard in mapping.values():
                    if not isinstance(shard, str) or not shard:
                        return False
                    path = Path(shard)
                    if path.is_absolute() or ".." in path.parts or not present(shard):
                        return False
                return True
        return False
    except (OSError, ValueError, UnicodeError):
        return False


def local_snapshot(repo_id: str, *, models_root: Path | None = None) -> Path | None:
    """Complete local snapshot of a repo id, or ``None`` when it has to be downloaded.

    ``models/<org>/<name>`` first; the flat ``models/<name>`` of older
    checkouts is a read-only fallback so those copies are reused.
    """
    parts = repo_parts(repo_id)
    if parts is None:
        return None
    base = Path(models_root) if models_root is not None else default_models_root()
    for directory in (base.joinpath(*parts), base / parts[1]):
        if is_complete(directory):
            return directory.resolve()
    return None


def snapshot_status(repo_id: str, *, models_root: Path | None = None) -> dict[str, Any]:
    """What ``GET api/models/resolve`` answers for a repo id (directory check only).

    ``local`` + ``path`` when a complete snapshot exists; otherwise ``target``,
    the directory the first real run downloads it to.
    """
    status: dict[str, Any] = {"repo": str(repo_id or "").strip(), "local": False}
    found = local_snapshot(repo_id, models_root=models_root)
    if found is not None:
        status.update(local=True, path=str(found))
    elif repo_parts(repo_id) is not None:
        status["target"] = str(local_model_directory(repo_id, models_root=models_root))
    return status


def local_models(models_root: Path | None = None) -> list[dict[str, str]]:
    """Dropdown entries: complete snapshots at ``models/<name>`` and ``models/<org>/<name>``.

    Two-level entries are displayed as ``org/name``; every ``path`` is absolute.
    """
    base = Path(models_root) if models_root is not None else default_models_root()
    found: list[dict[str, str]] = []
    if not base.is_dir():
        return found
    for child in sorted(base.iterdir()):
        if child.name.startswith(".") or not child.is_dir():
            continue
        if is_complete(child):
            candidates = [child]
        else:  # an organisation folder: models/<org>/<name>
            candidates = [
                item for item in sorted(child.iterdir())
                if item.is_dir() and not item.name.startswith(".") and is_complete(item)
            ]
        for directory in candidates:
            name = directory.name if directory.parent == base else f"{directory.parent.name}/{directory.name}"
            found.append({"name": name, "path": str(directory.resolve())})
    return found


def _dir_size(directory: Path) -> int:
    try:
        return sum(path.stat().st_size for path in directory.rglob("*") if path.is_file())
    except OSError:
        return 0


def _repo_total_bytes(repo_id: str, revision: str) -> int | None:
    """Sum of the repo's file sizes, or ``None`` when the Hub does not answer (progress then has no percentage)."""
    try:
        from huggingface_hub import HfApi

        info = HfApi().model_info(repo_id, revision=revision, files_metadata=True)
        return sum(int(getattr(item, "size", 0) or 0) for item in (info.siblings or []))
    except Exception:
        return None


def _download_with_progress(repo_id: str, revision: str, directory: Path, progress: Callable[..., None]) -> None:
    """``snapshot_download`` in a background thread, reporting the bytes on disk while it runs.

    ``snapshot_download`` has no progress hook, so the target directory is measured
    every second instead. ``total`` comes from the Hub API, fetched on its own
    thread so a slow answer never holds the progress reports back; it may be
    ``None``.
    """
    from huggingface_hub import snapshot_download

    failure: dict[str, Exception] = {}
    sizes: dict[str, int | None] = {}

    def download() -> None:
        try:
            snapshot_download(repo_id=repo_id, revision=revision, local_dir=str(directory))
        except Exception as exc:  # re-raised on the caller's thread once the download stops
            failure["error"] = exc

    def measure() -> None:
        sizes["total"] = _repo_total_bytes(repo_id, revision)

    threading.Thread(target=measure, daemon=True).start()
    thread = threading.Thread(target=download, daemon=True)
    thread.start()
    last = 0.0
    while thread.is_alive():
        thread.join(0.5)
        if thread.is_alive() and time.monotonic() - last >= 1.0:
            last = time.monotonic()
            _report(progress, "download", received=_dir_size(directory), total=sizes.get("total"), target=directory)
    if "error" in failure:
        raise failure["error"]


def _report(progress: Callable[..., None] | None, stage: str, **info: Any) -> None:
    """Progress hooks are informational: a failing hook must never break the download."""
    if progress is None:
        return
    with contextlib.suppress(Exception):
        progress(stage, **info)


def resolve_model_path(
    name_or_path: str,
    revision: str | None = None,
    *,
    models_root: Path | None = None,
    log: Callable[[str], None] | None = None,
    progress: Callable[..., None] | None = None,
) -> str:
    """Where to load ``name_or_path`` from.

    A path is returned as-is. A repo id resolves to ``models/<org>/<name>`` —
    used directly when the snapshot is complete, otherwise downloaded there
    first (resuming an interrupted download) and checked again. ``log`` receives
    one line per decision; it defaults to ``print`` and must be redirected to
    stderr by callers whose stdout is a protocol stream. ``progress`` is called
    as ``progress(stage, **info)`` with stages ``local`` (complete snapshot
    reused), ``download`` (about once a second while downloading: ``received``,
    ``total`` — may be None — and ``target``) and ``downloaded``.
    """
    log = log or print
    path = Path(str(name_or_path)).expanduser()
    if path.is_absolute() or path.is_dir():
        return str(path)
    directory = local_model_directory(str(name_or_path), revision, models_root=models_root)
    found = local_snapshot(str(name_or_path), models_root=models_root)
    if found is not None:
        log(f"Using local snapshot of {name_or_path}: {found}")
        _report(progress, "local", path=str(found))
        return str(found)
    log(f"Downloading {name_or_path} ({revision or 'main'}) to {directory}")
    try:
        _download_with_progress(str(name_or_path), revision or "main", directory, progress)
    except Exception as exc:  # network / auth / disk → one readable line instead of a traceback
        raise RuntimeError(
            f"Could not download {name_or_path} to {directory}: {type(exc).__name__}: {exc}"
        ) from exc
    if not is_complete(directory):
        raise RuntimeError(f"Incomplete download of {name_or_path}: {directory}; run again to resume")
    _report(progress, "downloaded", received=_dir_size(directory), target=directory)
    return str(directory)


def normalize_model_name(name: str, source: str | None = None) -> str:
    """Check a local directory or a Hub ID without downloading anything."""
    if source not in (None, "local_path", "hf"):
        raise ValueError(f"Unknown model source: {source}")
    path = Path(name).expanduser()
    if source != "hf" and (path / "config.json").is_file():
        return str(path.resolve())
    if source != "local_path" and repo_parts(name) is not None:
        snapshot = local_snapshot(name)
        return str(snapshot) if snapshot is not None else name
    raise ValueError(f"Model directory does not exist or has no config.json: {name}")


def resolve_for_run(name: str, *, log=None) -> str:
    """Stage an HF snapshot before the first tokenizer or model is loaded."""
    use_default_hf_endpoint()
    if repo_parts(name) is not None and not Path(name).is_dir():
        if local_snapshot(name) is None:
            # The shared directory is authoritative; missing snapshots must be
            # downloaded even when the service inherited offline defaults.
            os.environ["HF_HUB_OFFLINE"] = "0"
            os.environ["TRANSFORMERS_OFFLINE"] = "0"
        started = time.monotonic()
        warned = False

        def progress(stage, **info):
            nonlocal warned
            if stage != "download" or log is None:
                return
            received, total = info["received"], info.get("total")
            message = f"Download: {received / 2**20:.1f} MiB"
            if total:
                message += f" / {total / 2**20:.1f} MiB ({100 * received / total:.1f}%)"
            if not warned and received == 0 and time.monotonic() - started >= 20:
                message += " — check the network connection."
                warned = True
            log(message)

        return resolve_model_path(name, log=log, progress=progress)
    return str(Path(name).expanduser())
