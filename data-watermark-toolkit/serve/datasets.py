"""Validated, immutable JSONL datasets for the teaching workbench (stdlib only)."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import random
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

if __package__:
    from .storage import record_directories, target_directory
else:
    from storage import record_directories, target_directory

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_ROWS = 10000
MAX_TEXT_CHARS = 50000
MAX_ID_CHARS = 200
_ID = re.compile(r"(?:import|synthetic)-[a-f0-9]{16}\Z")
_BUNDLED_ID = re.compile(r"bundled-[a-f0-9]{16}\Z")


def schema() -> dict:
    return {
        "format": "jsonl", "encoding": "UTF-8", "required": ["doc_id", "text"],
        "record_schema": {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object", "required": ["doc_id", "text"],
            "properties": {
                "doc_id": {"type": "string", "minLength": 1, "maxLength": MAX_ID_CHARS},
                "text": {"type": "string", "minLength": 1, "maxLength": MAX_TEXT_CHARS},
            },
            "additionalProperties": True,
        },
        "limits": {"max_file_bytes": MAX_FILE_BYTES, "max_rows": MAX_ROWS,
                   "protected_min": 2,
                   "max_text_chars": MAX_TEXT_CHARS, "max_id_chars": MAX_ID_CHARS,
                   "generate_protected_max": 1000},
        "rules": ["UTF-8 JSONL，每行一个对象；允许 BOM 和空行。",
                  "doc_id 和 text 必须是非空字符串；doc_id 在文件中不可重复。",
                  "额外字段不会用于训练；导入时只保留 doc_id 和 text。",
                  "每个数据集只包含待保护文本。",
                  "至少 2 条待保护文本；建议至少 32 条待保护文本。",
                  "少量样本适合检查流程，不能据此解释统计显著性或模型效果。",
                  "生成数据是模板合成的教学样本，不对应真实观测。"],
        "example": {"doc_id": "protected-0001", "text": "这是一条需要保护的完整训练文本。"},
    }


def parse_jsonl(raw: str, label: str, minimum: int = 1) -> list[dict]:
    if not isinstance(raw, str):
        raise ValueError(f"{label}必须是 UTF-8 JSONL 文本")
    if len(raw.encode("utf-8")) > MAX_FILE_BYTES:
        raise ValueError(f"{label}超过 10 MiB 文件限制")
    rows, seen = [], set()
    for line_no, line in enumerate(raw.lstrip("\ufeff").split("\n"), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{label}第 {line_no} 行不是合法 JSON：{exc.msg}") from exc
        if not isinstance(row, dict):
            raise ValueError(f"{label}第 {line_no} 行必须是 JSON 对象")
        doc_id, text = row.get("doc_id"), row.get("text")
        if not isinstance(doc_id, str) or not doc_id.strip() or len(doc_id) > MAX_ID_CHARS:
            raise ValueError(f"{label}第 {line_no} 行 doc_id 必须是 1–{MAX_ID_CHARS} 字的非空字符串")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT_CHARS:
            raise ValueError(f"{label}第 {line_no} 行 text 必须是 1–{MAX_TEXT_CHARS} 字的非空字符串")
        try:
            doc_id.encode("utf-8")
            text.encode("utf-8")
        except UnicodeError as exc:
            raise ValueError(f"{label}第 {line_no} 行包含不能编码为 UTF-8 的字符") from exc
        doc_id = doc_id.strip()
        if doc_id in seen:
            raise ValueError(f"{label}第 {line_no} 行 doc_id 重复：{doc_id}")
        seen.add(doc_id)
        rows.append({"doc_id": doc_id, "text": text})
        if len(rows) > MAX_ROWS:
            raise ValueError(f"{label}超过 {MAX_ROWS} 条记录限制")
    if len(rows) < minimum:
        raise ValueError(f"{label}至少需要 {minimum} 条记录")
    return rows


def _jsonl(rows: list[dict]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


def _read(path: Path, label: str, minimum: int = 1) -> list[dict]:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"{label}超过 10 MiB 文件限制")
    return parse_jsonl(path.read_text(encoding="utf-8-sig"), label, minimum)


def _protected_metadata(metadata: dict) -> dict:
    """Expose protected-only metadata while older registered files are migrated."""
    result = {key: value for key, value in metadata.items()
              if key not in {"public_count", "public_samples", "mix_path"}}
    if "files" in result:
        result["files"] = {key: value for key, value in result["files"].items()
                           if key != "public.jsonl"}
    return result


def _registry(toolkit: Path) -> Path:
    return toolkit / "work" / "datasets"


def default_upload_directory(toolkit: Path) -> str:
    return _registry(toolkit).relative_to(toolkit.parent).as_posix()


def _user_dataset_directory(folder: Path) -> bool:
    return bool(_ID.fullmatch(folder.name))


def _bundled_registry(toolkit: Path) -> Path:
    return toolkit / "data" / "datasets"


def _builtin(toolkit: Path, base_config: Path) -> tuple[dict, dict]:
    conf = json.loads(base_config.read_text(encoding="utf-8"))["dataset"]
    paths = {"path": str((toolkit / conf["path"]).resolve())}
    protected = _read(Path(paths["path"]), "内置待保护文本", 2)
    return paths, {"id": "builtin", "name": "凤尾鱼观测集", "source": "builtin",
                   "protected_count": len(protected),
                   "samples": protected[:2]}


def resolve_selection(dataset_id, toolkit: Path, base_config: Path) -> tuple[dict, dict]:
    dataset_id = "builtin" if dataset_id is None or dataset_id == "" else dataset_id
    if dataset_id == "builtin":
        return _builtin(toolkit, base_config)
    if not isinstance(dataset_id, str):
        raise ValueError("数据集编号无效，请重新选择数据集")
    if _BUNDLED_ID.fullmatch(dataset_id):
        registry = _bundled_registry(toolkit)
        folder = registry / dataset_id
    elif _ID.fullmatch(dataset_id):
        registry = target_directory(toolkit.parent, _registry(toolkit), None,
                                    is_record=_user_dataset_directory)
        folder = registry / dataset_id
        if not folder.is_dir():
            folder = next((entry for entry in record_directories(registry, is_record=_user_dataset_directory)
                           if entry.name == dataset_id), folder)
    else:
        raise ValueError("数据集编号无效，请重新选择数据集")
    return _read_selection(folder, registry)


def _read_selection(folder: Path, registry: Path) -> tuple[dict, dict]:
    metadata_file = folder / "dataset.json"
    protected_file = folder / "protected.jsonl"
    if (folder.is_symlink() or metadata_file.is_symlink() or protected_file.is_symlink()
            or not folder.resolve().is_relative_to(registry.resolve())):
        raise ValueError("数据集路径无效")
    try:
        meta = json.loads(metadata_file.read_text(encoding="utf-8"))
        if meta.get("id") != folder.name:
            raise ValueError("数据集元信息不匹配")
        _read(protected_file, "待保护文本", 2)
    except FileNotFoundError as exc:
        raise ValueError("数据集不存在，请重新导入或生成") from exc
    return {"path": str(protected_file)}, _protected_metadata(meta)


def list_datasets(toolkit: Path, base_config: Path) -> dict:
    _, builtin = _builtin(toolkit, base_config)
    datasets = [builtin]
    for registry, valid_id in ((_registry(toolkit), _ID), (_bundled_registry(toolkit), _BUNDLED_ID)):
        if not registry.is_dir():
            continue
        if valid_id == _ID:
            registry = target_directory(toolkit.parent, registry, None,
                                        is_record=_user_dataset_directory)
            folders = record_directories(registry, is_record=_user_dataset_directory)
        else:
            folders = (folder for folder in registry.iterdir() if valid_id.fullmatch(folder.name) and folder.is_dir())
        for folder in folders:
            try:
                _, meta = _read_selection(folder, registry)
                datasets.append(meta)
            except (OSError, ValueError, TypeError, KeyError):
                continue
    datasets[1:] = sorted(datasets[1:], key=lambda item: item.get("created_at", ""), reverse=True)
    return {"datasets": datasets, "default_id": "builtin"}


def _name(value, default: str) -> str:
    if value is None or value == "":
        return default
    if not isinstance(value, str) or not value.strip() or len(value) > 80:
        raise ValueError("数据集名称需为 1–80 字的非空字符串")
    return value.strip()


def _save(toolkit: Path, name: str, source: str, protected: list[dict],
          seed: int | None = None, target=None) -> dict:
    registry = target_directory(toolkit.parent, _registry(toolkit), target,
                                is_record=_user_dataset_directory)
    registry.mkdir(parents=True, exist_ok=True)
    dataset_id = source + "-" + uuid.uuid4().hex[:16]
    destination = registry / dataset_id
    staging = registry / (".pending-" + uuid.uuid4().hex)
    staging.mkdir()
    try:
        raw = _jsonl(protected).encode("utf-8")
        if len(raw) > MAX_FILE_BYTES:
            raise ValueError("规范化后的语料超过 10 MiB 文件限制")
        (staging / "protected.jsonl").write_bytes(raw)
        files = {"protected.jsonl": {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}}
        meta = {"id": dataset_id, "name": name, "source": source,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "protected_count": len(protected),
                "samples": protected[:2], "files": files,
                "target_dir": registry.relative_to(toolkit.parent).as_posix(),
                "storage_path": (destination / "protected.jsonl").relative_to(toolkit.parent).as_posix()}
        if seed is not None:
            meta["seed"] = seed
        (staging / "dataset.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                                               encoding="utf-8")
        staging.rename(destination)
        return meta
    except BaseException:
        shutil.rmtree(staging)
        raise


def import_dataset(body: dict, toolkit: Path) -> dict:
    protected = parse_jsonl(body.get("protected_jsonl"), "待保护文件", 2)
    return _save(toolkit, _name(body.get("name"), "导入的数据集"), "import", protected,
                 target=body.get("target_dir"))


def rename_dataset(dataset_id: str, body: dict, toolkit: Path, base_config: Path) -> dict:
    """Atomically replace only a registered user dataset's display name."""
    if not isinstance(dataset_id, str) or not _ID.fullmatch(dataset_id):
        raise ValueError("只能重命名已导入或合成的数据集")
    value = body.get("name")
    if not isinstance(value, str) or not value.strip() or len(value) > 80:
        raise ValueError("数据集名称需为 1–80 字的非空字符串")
    selection, metadata = resolve_selection(dataset_id, toolkit, base_config)
    updated = {**metadata, "name": value.strip()}
    folder = Path(selection["path"]).parent
    target = folder / "dataset.json"
    temporary = folder / (".dataset-name-" + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return updated


def _integer(value, name: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ValueError(f"{name}需为 {minimum}–{maximum} 之间的整数")
    return value


def generate_dataset(body: dict, toolkit: Path) -> dict:
    seed = _integer(body.get("seed", 20261125), "随机种子", 0, 2**31 - 1)
    n_protected = _integer(body.get("protected_count", 96), "待保护文档数", 2, 1000)
    spec = importlib.util.spec_from_file_location("datamark_synthetic", toolkit / "scripts" / "make_synthetic_corpus.py")
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    rng = random.Random(seed)
    protected = generator.make_fugu_docs(rng, n_protected)
    return _save(toolkit, _name(body.get("name"), "近海凤尾鱼资源调查集"),
                 "synthetic", protected, seed, target=body.get("target_dir"))


def snapshot_selection(selection: dict, summary: dict, job_dir: Path) -> dict:
    """Capture the exact training inputs alongside each job for reproducibility."""
    out = job_dir / "dataset"
    out.mkdir()
    raw = Path(selection["path"]).read_bytes()
    target = out / "protected.jsonl"
    target.write_bytes(raw)
    files = {"protected.jsonl": {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}}
    manifest = {**_protected_metadata(summary), "files": files}
    (out / "dataset.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                      encoding="utf-8")
    return {"path": str(target.resolve())}


def template(kind: str) -> str:
    if kind != "protected":
        raise ValueError("kind 需为 protected")
    label = "待保护的领域训练记录"
    # Enough protected rows to exercise the default held-out verification split.
    return _jsonl([{"doc_id": f"{kind}-{i:04d}",
                    "text": f"这是第 {i} 条{label}，请替换成自己的完整文本；每行保留一个 JSON 对象。"}
                   for i in range(1, 33)])


def _download(handler, filename: str, raw: bytes) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
    handler.send_header("Content-Disposition", f'attachment; filename="{filename}"')
    handler.send_header("Content-Length", str(len(raw)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(raw)


def handle_get(handler, path: str, query: dict, *, toolkit: Path, base_config: Path) -> bool:
    if not path.startswith("/api/datasets"):
        return False
    try:
        if path == "/api/datasets":
            handler._json(200, list_datasets(toolkit, base_config))
        elif path == "/api/datasets/schema":
            handler._json(200, schema())
        elif path == "/api/datasets/template":
            kind = query.get("kind", ["protected"])[0]
            _download(handler, f"datamark-{kind}-template.jsonl", template(kind).encode("utf-8"))
        elif re.fullmatch(r"/api/datasets/[^/]+/download", path):
            kind = query.get("kind", ["protected"])[0]
            if kind != "protected":
                raise ValueError("kind 需为 protected")
            dataset_id = path.split("/")[3]
            selection, _ = resolve_selection(dataset_id, toolkit, base_config)
            raw = Path(selection["path"]).read_bytes()
            _download(handler, f"datamark-{dataset_id}-{kind}.jsonl", raw)
        else:
            handler._json(404, {"error": "数据集接口不存在"})
    except (OSError, ValueError, KeyError, TypeError) as exc:
        handler._json(400, {"error": str(exc)})
    return True


def handle_post(handler, path: str, *, toolkit: Path, base_config: Path) -> bool:
    rename = re.fullmatch(r"/api/datasets/([^/]+)/name", path)
    if path not in ("/api/datasets/import", "/api/datasets/generate") and not rename:
        return False
    try:
        body = handler._read_json()
        if rename:
            result = rename_dataset(rename[1], body, toolkit, base_config)
        else:
            result = import_dataset(body, toolkit) if path.endswith("/import") else generate_dataset(body, toolkit)
        handler._json(200, result)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        handler._json(400, {"error": str(exc)})
    return True
