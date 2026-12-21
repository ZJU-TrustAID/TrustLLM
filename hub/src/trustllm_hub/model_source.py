"""Model source resolution and filesystem checks for the hub UI.

The hub never loads weights itself; it verifies what the user typed (a local
absolute path, a Hugging Face repo id, or an API endpoint) well enough that a
chapter adapter will not fail on obvious problems like a missing ``config.json``.
Role-specific requirements (for example XGuard's ``id2risk`` label map) are
declared by each chapter manifest and checked here too.

The hub also owns the shared ``models/`` directory (repo-root MODEL_SNAPSHOT.md):
chapters download Hugging Face repos to ``models/<org>/<name>``, and the hub hands
them that local path instead of the repo id as soon as the snapshot is complete,
so a model is fetched once and reused by every chapter. Everything here is a
directory check; the hub itself never downloads.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
from typing import Any

from .schema import ConfigError, model_entry_string

_REPO_ID_PART = re.compile(r"[\w.-]+")


def _check(name: str, ok: bool, detail: str = "") -> dict[str, Any]:
    return {"name": name, "ok": bool(ok), "detail": detail}


# -- local snapshots under models/ (shared by every chapter) ----------------------

def _repo_parts(repo: str) -> list[str] | None:
    """``[org, name]`` of a well-formed two-segment repo id, else ``None``.

    Each segment is ``[\\w.-]+`` and never ``.`` / ``..``, so an id can never
    escape ``models/`` or name a revision subdirectory.
    """
    parts = str(repo or "").strip().split("/")
    if len(parts) != 2 or any(not _REPO_ID_PART.fullmatch(part) or part in {".", ".."} for part in parts):
        return None
    return parts


def is_complete_model(directory: Path) -> bool:
    """Cheap offline completeness check for a standard Transformers checkpoint.

    Required files and shard coverage only — never tensor contents or remote
    freshness. An interrupted download leaves a directory behind; it must not
    pass, or every later run would try to load it and fail.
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


def local_model_snapshot(repo: str, roots: list[Path]) -> Path | None:
    """Complete local snapshot of a Hugging Face repo id under ``roots``, or ``None``.

    ``models/<org>/<name>`` is where every chapter downloads to. The flat
    ``models/<name>`` layout of older checkouts is accepted as a read-only
    fallback, so those copies are reused instead of downloaded a second time.
    """
    parts = _repo_parts(repo)
    if parts is None:
        return None
    for base in roots:
        for directory in (base.joinpath(*parts), base / parts[1]):
            if is_complete_model(directory):
                return directory.resolve()
    return None


def snapshot_status(repo: str, roots: list[Path]) -> dict[str, Any]:
    """What ``GET /api/models/resolve`` answers for a repo id (directory check only).

    ``local`` + ``path`` when a complete snapshot exists; otherwise ``target``,
    the directory the chapters will download it to.
    """
    status: dict[str, Any] = {"repo": str(repo or "").strip(), "local": False}
    found = local_model_snapshot(repo, roots)
    if found is not None:
        status.update(local=True, path=str(found))
    else:
        parts = _repo_parts(repo)
        if parts is not None and roots:
            status["target"] = str(roots[0].joinpath(*parts))
    return status


def resolve_model_entry(entry: dict[str, Any], roots: list[Path]) -> tuple[dict[str, Any], dict[str, str] | None]:
    """Entry to hand to a chapter: a complete snapshot under ``models/`` beats the repo id.

    Returns the entry to pass on — unchanged unless a ``hf`` entry resolved —
    and for a resolved entry ``{"requested": repo, "resolved": path}`` for the
    run record. The entry itself is never mutated.
    """
    if entry.get("source") != "hf":
        return entry, None
    repo = str(entry.get("repo") or "")
    found = local_model_snapshot(repo, roots)
    if found is None:
        return entry, None
    return {"source": "local_path", "path": str(found)}, {"requested": repo, "resolved": str(found)}


def local_model_options(roots: list[Path]) -> list[dict[str, str]]:
    """Dropdown entries under ``roots``: complete snapshots at ``models/<name>`` and ``models/<org>/<name>``.

    Two-level entries are displayed as ``org/name``; every ``path`` is absolute.
    """
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for base in roots:
        if not base.is_dir():
            continue
        for child in sorted(base.iterdir()):
            if child.name.startswith(".") or not child.is_dir():
                continue
            if is_complete_model(child):
                candidates = [child]
            else:  # an organisation folder: models/<org>/<name>
                candidates = [item for item in sorted(child.iterdir())
                              if item.is_dir() and not item.name.startswith(".") and is_complete_model(item)]
            for directory in candidates:
                key = str(directory.resolve())
                if key in seen:
                    continue
                seen.add(key)
                name = directory.name if directory.parent == base else f"{directory.parent.name}/{directory.name}"
                found.append({"name": name, "path": key})
    return found


def _check_shard_index(path: Path, *, en: bool) -> dict[str, Any]:
    """Verify every shard listed in model.safetensors.index.json exists on disk.

    A truncated download (exit code 0 notwithstanding) otherwise only surfaces
    when the model is actually loaded, minutes into a run.
    """
    name = "Weight shard index" if en else "权重分片清单"
    index_path = path / "model.safetensors.index.json"
    if not index_path.is_file():
        return _check(
            name, True, "No index (single weight file, skipped)" if en else "无 index（单文件权重，跳过）"
        )
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
        shards = sorted({shard for shard in index.get("weight_map", {}).values()})
    except (OSError, ValueError) as exc:
        return _check(name, False, f"Failed to parse index: {exc}" if en else f"index 解析失败: {exc}")
    missing = [shard for shard in shards if not (path / shard).is_file()]
    if missing:
        return _check(
            name,
            False,
            (
                f"Missing {len(missing)}/{len(shards)} shards (e.g. {missing[0]}). Please download again."
                if en
                else f"缺少 {len(missing)}/{len(shards)} 个分片（如 {missing[0]}），请重新下载"
            ),
        )
    return _check(name, True, f"All shards present ({len(shards)})" if en else f"{len(shards)} 个分片齐全")


def _check_local_role_requires(path: Path, requires: list[str], *, en: bool) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    for requirement in requires:
        if requirement == "tokenizer_config.id2risk":
            config_path = path / "tokenizer_config.json"
            ok, detail = False, "Missing tokenizer_config.json" if en else "缺少 tokenizer_config.json"
            if config_path.is_file():
                try:
                    data = json.loads(config_path.read_text(encoding="utf-8"))
                    labels = data.get("id2risk")
                    if isinstance(labels, dict) and labels:
                        ok, detail = True, (
                            f"Risk labels: {len(labels)}" if en else f"包含 {len(labels)} 个风险标签"
                        )
                    else:
                        detail = (
                            "Missing id2risk label mapping in tokenizer_config.json"
                            if en
                            else "tokenizer_config.json 缺少 id2risk 标签映射"
                        )
                except (OSError, ValueError) as exc:
                    detail = (
                        f"Failed to parse tokenizer_config.json: {exc}"
                        if en
                        else f"tokenizer_config.json 解析失败: {exc}"
                    )
            checks.append(
                _check("XGuard label mapping (id2risk)" if en else "XGuard 标签映射 (id2risk)", ok, detail)
            )
        else:  # pragma: no cover - future requirement kinds land here
            checks.append(
                _check(requirement, False, "Unknown role requirement" if en else "未知的角色校验要求")
            )
    return checks


def validate_model_entry(
    entry: dict[str, Any],
    *,
    role: str = "default",
    requires: list[str] | None = None,
    model_roots: list[Path] | None = None,
    language: str = "zh",
) -> dict[str, Any]:
    """Validate one model entry and return a UI-friendly report.

    The report never includes secrets (API key values) — only whether the
    environment variable is set. With ``model_roots`` a ``hf`` entry also
    reports whether a complete snapshot already exists under ``models/`` — an
    informational item that always passes and never downloads.
    """
    source = entry["source"]
    checks: list[dict[str, Any]] = []
    en = language == "en"
    summary_parts: list[str] = []
    source_labels = {"local_path": "Local model" if en else "本地模型", "hf": "HuggingFace", "api": "API"}
    summary_parts.append(source_labels[source])

    if source == "local_path":
        raw_path = entry.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ConfigError(
                "Enter a local model directory or select a downloaded model."
                if en
                else "请先填写本地模型目录，或从下拉框选择已下载的模型。"
            )
        path = Path(raw_path.strip())
        target = path.name or str(path)
        summary_parts.append(target)
        exists = path.is_dir()
        checks.append(_check("Directory exists" if en else "目录存在", exists, str(path)))
        if exists:
            has_config = (path / "config.json").is_file()
            checks.append(_check("config.json", has_config))
            has_tokenizer = (path / "tokenizer_config.json").is_file()
            checks.append(_check("tokenizer_config.json", has_tokenizer))
            checks.append(_check_shard_index(path, en=en))
            if requires:
                checks.extend(_check_local_role_requires(path, list(requires), en=en))
    elif source == "hf":
        repo = entry.get("repo")
        if not isinstance(repo, str) or not repo.strip():
            raise ConfigError("Enter a HuggingFace repo ID." if en else "请先填写 HuggingFace 仓库 ID。")
        summary_parts.append(repo)
        checks.append(_check("Repo ID format" if en else "仓库 ID 格式", "/" in repo and " " not in repo))
        if model_roots is not None:
            found = local_model_snapshot(repo, model_roots)
            if found is not None:
                detail = (
                    f"Downloaded to {found} and ready for use in all chapters"
                    if en
                    else f"已下载到 {found}，各章直接使用"
                )
            elif (parts := _repo_parts(repo)) is not None and model_roots:
                target = model_roots[0].joinpath(*parts)
                detail = (
                    f"Not downloaded. The first run will download it to {target}."
                    if en
                    else f"未下载，首次运行时下载到 {target}"
                )
            else:
                detail = "Not downloaded" if en else "未下载"
            checks.append(_check("Local copy" if en else "本地副本", True, detail))
    else:  # api
        api = entry["api"]
        summary_parts.append(str(api["model"]))
        checks.append(_check("base_url", bool(api["base_url"]), api["base_url"]))
        key_env = api["api_key_env"]
        key_set = bool(os.environ.get(key_env))
        name = f"Environment variable {key_env}" if en else f"环境变量 {key_env}"
        if key_set:
            detail = "Set" if en else "已设置"
        else:
            detail = "Not set (the run will fail)" if en else "未设置（执行时会失败）"
        checks.append(_check(name, key_set, detail))

    ok = all(check["ok"] for check in checks)
    return {
        "role": role,
        "source": source,
        "entry_string": _entry_string_safe(entry),
        "ok": ok,
        "summary": " · ".join(summary_parts),
        "checks": checks,
    }


def _entry_string_safe(entry: dict[str, Any]) -> str | None:
    try:
        return model_entry_string(entry)
    except Exception:
        return None
