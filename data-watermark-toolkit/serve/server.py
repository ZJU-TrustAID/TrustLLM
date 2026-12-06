#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DataMark 章节前端服务（TrustLLM hub 接入）。

只依赖 Python 标准库；给 ``serve/static/`` 的实验台页面提供与
``toolkit/scripts/toolkit_server.py`` 相同的 API 面（meta / run / job / stop），
但默认运行环境（模型、设备、dtype、seed、端口）来自 hub 渲染的启动配置，
且**绑定固定端口**（hub 按端口探活，不再自动顺延）。真正的实验仍通过
``python -m datamark.real.cli run`` 子进程执行，与 CLI / 独立实验台同一套实现。

hub 启动（chapter.yaml 的 frontend.server.command）::

    conda run -n datamark python serve/server.py --config <hub 渲染的 json>

也可独立启动（不带 --config，优先使用共享目录中的默认模型）::

    python serve/server.py --port 8785

接口（页面用相对路径访问，独立部署与 /proxy/datamark/ 代理路径下都正确）：
    GET  /                       实验台页面（serve/static/index.html）
    GET  /api/health             健康检查（hub ready_path）
    GET  /api/meta               方法列表、默认参数、运行环境
    GET  /api/replay             预设回放（可按 dataset_id 选择语料）
    GET  /api/history            当前及历史真实任务（可按 method 过滤）
    POST /api/run                {method, fraction, seed, overrides, train, env}
    GET  /api/job?id=<id>        状态、日志尾部、报告摘要
    GET  /api/job/<id>/report    完整 report.json
    POST /api/stop               {id} 终止当前实验
"""

from __future__ import annotations

if __name__ == "__main__":
    if __package__:
        from .runtime_launcher import ensure_runtime
    else:
        from runtime_launcher import ensure_runtime
    ensure_runtime(script=__file__)

import argparse
import errno
import codecs
import copy
import importlib.metadata
import json
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

if __package__:
    from . import datasets
    from .devices import device_inventory, resolve_runtime_device
    from .storage import record_directories, target_directory
else:
    import datasets
    from devices import device_inventory, resolve_runtime_device
    from storage import record_directories, target_directory

ROOT = Path(__file__).resolve().parents[1]          # data-watermark-toolkit/
TOOLKIT = ROOT / "toolkit"
STATIC = Path(__file__).resolve().parent / "static"
PAGE = STATIC / "index.html"
RUNS = TOOLKIT / "work" / "toolkit_runs"            # 与独立实验台共用输出目录

# 复用独立实验台的白名单与依赖检查（同一套规则，避免两处漂移）。
sys.path.insert(0, str(TOOLKIT))
from datamark.model_paths import (is_complete, local_models, local_snapshot, normalize_model_name,
                                  repo_parts, snapshot_status, use_default_hf_endpoint)

use_default_hf_endpoint()
sys.path.insert(0, str(TOOLKIT / "scripts"))
from toolkit_server import (OVERRIDES, COMMON, SEMANTIC_LIMITS, check_runtime,
                            parse_alpha, parse_private_versions, parse_semantic_count,
                            configure_radioactive, validate_rewrite_model_name,
                            default_alpha, parse_trigger_verify_count, training_values,
                            parse_training_overrides, apply_training_overrides)  # noqa: E402
from worker_lifecycle import spawn_worker, terminate_worker  # noqa: E402

BASE_CONFIG = TOOLKIT / "configs" / "real_qwen35.json"
RADIO_CONFIG = TOOLKIT / "configs" / "real_qwen35_radio.json"
DEFAULT_MODEL_REPO = "Qwen/Qwen2.5-0.5B-Instruct"
REPLAY_FILES = {
    "builtin": "real_demo.json",
    "bundled-e79409f17763ea3a": "real_demo_sanguo.json",
    "bundled-f51bc8e8dd62c938": "real_demo_pride_and_prejudice.json",
}
REPLAY_FRACTIONS = {"strong": 0.5, "weak": 0.1, "clean": 0.0}
REPLAY_EVIDENCE = {
    "canary_memory": ("pairs", "pairs"),
    "version_pair": ("scatter", "points"),
    "fictitious_knowledge": ("facts", "facts"),
    "token_statistics": ("cumulative", "flags"),
    "trigger_behavior": ("triggers", "reference"),
}

# 页面静态资源白名单（相对路径引用，独立与代理部署下都成立）。
STATIC_FILES = {"styles.css": "text/css; charset=utf-8",
                "app.js": "application/javascript; charset=utf-8",
                "results.js": "application/javascript; charset=utf-8",
                "methods.js": "application/javascript; charset=utf-8",
                "methods.css": "text/css; charset=utf-8",
                "mode.js": "application/javascript; charset=utf-8",
                "preset.js": "application/javascript; charset=utf-8",
                "preset.css": "text/css; charset=utf-8"}

JOBS: dict[str, dict] = {}
LOCK = threading.RLock()
SUBMIT_LOCK = threading.Lock()  # A reservation, never used by read-only health requests.
TERMINAL = {"done", "failed", "stopped", "interrupted"}
EXPERIMENT_STAGES = ("initialize", "embed", "train", "detect", "results")
STARTED_AT = time.time()
STOPPING = threading.Event()


def read_replay(dataset_id: str) -> dict:
    def invalid_number(value: str):
        raise ValueError(f"Invalid replay number: {value}")

    def finite_float(value: str) -> float:
        number = float(value)
        if not math.isfinite(number):
            invalid_number(value)
        return number

    path = ROOT / "demo/llm/webdemo" / REPLAY_FILES[dataset_id]
    replay = json.loads(path.read_text(encoding="utf-8"), parse_constant=invalid_number,
                        parse_float=finite_float)
    if (not isinstance(replay, dict) or not isinstance(replay.get("meta"), dict)
            or not isinstance(replay.get("methods"), dict)):
        raise ValueError("Replay must contain its metadata and methods.")
    if dataset_id == "builtin":
        return replay

    meta = replay["meta"]
    if meta.get("dataset_id") != dataset_id or not isinstance(meta.get("model"), str):
        raise ValueError("Replay dataset metadata is invalid.")
    conditions = meta.get("conditions")
    if (not isinstance(conditions, list) or len(conditions) != len(REPLAY_FRACTIONS)
            or any(not isinstance(item, dict) for item in conditions)
            or {item.get("id"): item.get("fraction") for item in conditions} != REPLAY_FRACTIONS):
        raise ValueError("Replay condition metadata is invalid.")
    if replay["methods"].keys() != REPLAY_EVIDENCE.keys():
        raise ValueError("Replay must contain all methods.")
    for method_id, method in replay["methods"].items():
        cases = method.get("conditions") if isinstance(method, dict) else None
        if not isinstance(cases, dict) or cases.keys() != REPLAY_FRACTIONS.keys():
            raise ValueError("Replay method is missing conditions.")
        kind, evidence_key = REPLAY_EVIDENCE[method_id]
        for name, case in cases.items():
            if not isinstance(case, dict) or case.get("fraction") != REPLAY_FRACTIONS[name]:
                raise ValueError("Replay case fraction is invalid.")
            if case.get("status") == "pending":
                if case.keys() != {"status", "fraction"}:
                    raise ValueError("Pending replay case contains results.")
                continue
            evidence = case.get("evidence")
            provenance = case.get("provenance")
            if (case.get("status", "ready") != "ready" or not isinstance(evidence, dict)
                    or evidence.get("kind") != kind or not isinstance(evidence.get(evidence_key), list)
                    or not isinstance(provenance, dict) or provenance.get("dataset_id") != dataset_id):
                raise ValueError("Replay case does not contain evidence for this dataset.")
    return replay


def _pkg_version(name: str):
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def load_hub_config(path: str | None) -> dict:
    """读取 hub 渲染的启动配置；缺省时给一组可用的独立默认值。"""
    cfg: dict = {}
    if path:
        cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    model = str(cfg.get("model") or "").strip()
    if not model:
        shared = local_snapshot(DEFAULT_MODEL_REPO)
        if shared is not None:
            model = str(shared)
        else:
            base = json.loads(BASE_CONFIG.read_text(encoding="utf-8")) if BASE_CONFIG.exists() else {}
            candidate = str(base.get("model", {}).get("name") or "").strip()
            model = candidate if candidate and is_complete(Path(candidate).expanduser()) else DEFAULT_MODEL_REPO
    device = str(cfg.get("device") or "auto").strip()
    dtype = str(cfg.get("dtype") or "auto").strip()
    if dtype in ("", "auto"):
        dtype = "float32" if device == "cpu" else "bfloat16"
    try:
        seed = int(cfg.get("seed", 42))
    except (TypeError, ValueError):
        seed = 42
    web = cfg.get("web") or {}
    return {"model": model, "device": device, "dtype": dtype, "seed": seed,
            "host": str(web.get("host") or "127.0.0.1"),
            "port": int(web.get("port") or 8785)}


HUB_CFG = load_hub_config(None)   # main() 启动时用 --config 覆盖


def default_device() -> str:
    # Hub's startup cuda:N snapshot must not pin all future chapter jobs.
    return "cpu" if HUB_CFG["device"] == "cpu" else "auto"


def runtime_meta() -> dict:
    """服务进程的默认运行环境；页面可在此基础上逐项修改。"""
    return {
        "python": sys.executable,
        "python_version": ".".join(map(str, sys.version_info[:3])),
        "service_versions": {
            "torch": _pkg_version("torch"),
            "transformers": _pkg_version("transformers"),
            "peft": _pkg_version("peft"),
            "tokenizers": _pkg_version("tokenizers"),
            "bitsandbytes": _pkg_version("bitsandbytes"),
        },
        "pythonpath": os.environ.get("PYTHONPATH", ""),
        "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES", ""),
        "hf_home": os.environ.get("HF_HOME", ""),
        "offline": os.environ.get("HF_HUB_OFFLINE", "0") == "1",
        "model": {
            "name": HUB_CFG["model"],
            "device": default_device(),
            "dtype": HUB_CFG["dtype"],
            "use_chat_template": False,
            "finetune": "lora",
            "lora_r": 32,
            "lora_alpha": 64,
            "lora_dropout": 0.05,
            "gradient_checkpointing": False,
            "optimizer": "adamw",
        },
        "seed": HUB_CFG["seed"],
        "runs_dir": str(RUNS.relative_to(ROOT)),
    }


def _causal_checkpoint(path: Path) -> bool:
    try:
        config = json.loads((path / "config.json").read_text(encoding="utf-8"))
        architectures = config.get("architectures") or []
        return any(name.endswith(("ForCausalLM", "LMHeadModel")) or name.startswith("Qwen3_5For")
                   for name in architectures)
    except (OSError, ValueError, AttributeError, TypeError):
        return False


def model_options() -> list[dict]:
    """Discover complete generative models in the shared directory and explicit chapter paths."""
    options: dict[str, dict] = {}
    for entry in local_models():
        if _causal_checkpoint(Path(entry["path"])):
            options[entry["path"]] = {"name": entry["path"], "label": entry["name"]}
    # The chapter may use an explicitly configured checkpoint outside the shared root.
    candidates = [HUB_CFG["model"]]
    for config_path in (BASE_CONFIG, RADIO_CONFIG):
        try:
            candidates.append(json.loads(config_path.read_text(encoding="utf-8"))["model"]["name"])
        except (OSError, ValueError, KeyError, TypeError):
            pass
    for name in candidates:
        path = Path(name).expanduser()
        if path.is_absolute() and is_complete(path) and _causal_checkpoint(path):
            absolute = str(path.resolve())
            options.setdefault(absolute, {"name": absolute, "label": path.name})
    return list(options.values())


def normalize_runtime(raw: dict, method: str | None = None) -> dict:
    """校验页面提交的运行环境，返回规范化后的 dict；非法时抛 ValueError。

    与 toolkit_server.normalize_runtime 同规则，差异只有两点：默认值来自 hub
    启动配置；模型支持本地目录及 Hugging Face 仓库 ID，缺失副本由实验子进程下载。
    """
    raw = dict(raw or {})
    model_raw = dict(raw.get("model") or {})
    default_model = runtime_meta()["model"]

    python = str(raw.get("python") or sys.executable).strip()
    py_path = Path(python)
    if not py_path.is_file():
        raise ValueError(f"Python 解释器不存在：{python}")
    if not os.access(str(py_path), os.X_OK):
        raise ValueError(f"Python 解释器不可执行：{python}")

    pythonpath = str(raw.get("pythonpath") or "").strip()
    if pythonpath:
        for part in pythonpath.split(":"):
            if part and not Path(part).exists():
                raise ValueError(f"PYTHONPATH 路径不存在：{part}")

    cuda = str(raw.get("cuda_visible_devices") or "").strip()
    if cuda and not re.fullmatch(r"[0-9]+(,[0-9]+)*", cuda):
        raise ValueError("CUDA_VISIBLE_DEVICES 需为逗号分隔的 GPU 编号，例如 0 或 0,1")

    hf_home = str(raw.get("hf_home") or "").strip()
    model_name = str(model_raw.get("name") or default_model["name"]).strip()
    if not model_name:
        raise ValueError("模型目录不能为空")
    try:
        model_name = normalize_model_name(model_name, model_raw.get("source"))
    except ValueError as exc:
        raise ValueError(f"模型目录不存在或缺少 config.json：{model_name}") from exc
    offline = repo_parts(model_name) is None

    device = str(model_raw.get("device") or default_model["device"]).strip()
    if device not in ("cpu", "auto") and not re.fullmatch(r"cuda(:[0-9]+)?", device):
        raise ValueError("设备需为 auto、cpu 或 cuda、cuda:0 这类写法")
    dtype = str(model_raw.get("dtype") or default_model["dtype"]).strip()
    if dtype not in ("bfloat16", "float16", "float32"):
        raise ValueError("数据类型需为 bfloat16、float16 或 float32")
    finetune = str(model_raw.get("finetune") or default_model["finetune"]).strip()
    if finetune not in ("lora", "full"):
        raise ValueError("微调方式需为 lora 或 full")
    note = ""
    if method == "token_statistics" and finetune != "full":
        finetune = "full"
        note = "分布统计型需要用全参数微调才能把 green token 偏好学进参数，已自动切换为 full。"
    try:
        lora_r = int(model_raw.get("lora_r", default_model["lora_r"]))
        lora_alpha = int(model_raw.get("lora_alpha", default_model["lora_alpha"]))
        lora_dropout = float(model_raw.get("lora_dropout", default_model["lora_dropout"]))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"LoRA 参数需为数字：{exc}") from exc
    if lora_r < 1 or lora_alpha < 1 or not 0 <= lora_dropout < 1:
        raise ValueError("LoRA 参数超出合理范围")
    runtime = {
        "python": str(py_path),
        "pythonpath": pythonpath,
        "cuda_visible_devices": cuda,
        "hf_home": hf_home,
        "offline": offline,
        "model": {
            "name": model_name,
            "device": device,
            "dtype": dtype,
            "use_chat_template": bool(model_raw.get("use_chat_template",
                                                    default_model["use_chat_template"])),
            "finetune": finetune,
            "lora_r": lora_r,
            "lora_alpha": lora_alpha,
            "lora_dropout": lora_dropout,
            "gradient_checkpointing": bool(model_raw.get(
                "gradient_checkpointing", default_model["gradient_checkpointing"])),
            "optimizer": "adamw8bit" if finetune == "full" else "adamw",
        },
        "note": note,
    }
    if method == "token_statistics":
        runtime["rewrite_model"] = {"name": validate_rewrite_model_name(
            raw.get("rewrite_model"), model_name, offline, raw.get("rewrite_model_source"))}
        runtime["offline"] = offline and repo_parts(runtime["rewrite_model"]["name"]) is None
    return runtime


def dataset_preview() -> dict:
    """Read the configured synthetic corpus; never invoke a model."""
    try:
        config = json.loads(BASE_CONFIG.read_text(encoding="utf-8"))["dataset"]
        source = Path(config["path"])
        if not source.is_absolute():
            source = TOOLKIT / source
        rows = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines()
                if line.strip()]
        if any(not isinstance(row.get("text"), str) for row in rows):
            raise ValueError("Corpus records require text")
        if not rows:
            raise ValueError("Protected corpus is empty")
        return {"protected_count": len(rows),
                "samples": [{"doc_id": row.get("doc_id", ""), "text": row["text"]}
                            for row in rows[:2]]}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {"error": f"无法读取内置语料（{type(exc).__name__}）；请检查语料文件与实验配置。"}


def has_running_job() -> bool:
    """Use process liveness, since a browser may stop polling completed jobs."""
    with LOCK:
        return any(job.get("proc") is not None and job["proc"].poll() is None
                   for job in JOBS.values())


def model_status() -> dict:
    """Report service residency separately from a potentially loaded worker."""
    with LOCK:
        active = next((job for job in JOBS.values()
                       if job.get("proc") is not None and job["proc"].poll() is None), None)
        latest = max(JOBS.values(), key=lambda job: job.get("started", 0), default=None)
        model = ((active or {}).get("runtime") or {}).get("model") or {}
        return {"status": "ok", "service_mode": "worker", "loaded": False,
                "model": model.get("name", HUB_CFG["model"]),
                "device": model.get("device", default_device()),
                "dtype": model.get("dtype", HUB_CFG["dtype"]),
                "load_state": "per_job", "job_running": active is not None,
                "preparing": SUBMIT_LOCK.locked(),
                "worker_running": active is not None,
                "worker_pid": getattr((active or {}).get("proc"), "pid", None),
                "active_job": (active or {}).get("id"),
                "last_used_at": (latest.get("finished") or latest.get("started")) if latest else None}


def cleanup_jobs(reason="service_shutdown") -> None:
    """Stop accepting jobs, then release all workers owned by this service."""
    STOPPING.set()
    with LOCK:
        for job in JOBS.values():
            proc = job.get("proc")
            if proc is None or job.get("worker_released"):
                continue
            if proc.poll() is None:
                job["stop_requested"] = True
            terminate_worker(proc)
            job["worker_released"] = True
            _refresh_job(job)
            print(f"[datamark] worker released ({reason}): {job['id']}", flush=True)


def method_meta() -> dict:
    """方法列表与运行环境默认值；torch 缺失时仍返回说明性错误。"""
    paths = {"output_dir": RUNS.relative_to(ROOT).as_posix(),
             "dataset_upload_dir": datasets.default_upload_directory(TOOLKIT)}
    try:
        sys.path.insert(0, str(TOOLKIT))
        from datamark.real.methods import REAL_METHODS
    except Exception as exc:  # noqa: BLE001 — 让页面能看到环境问题
        return {"error": f"无法加载 datamark.real（{type(exc).__name__}: {exc}）；"
                         "真实实验不可用，请检查 datamark 环境的 torch/transformers/peft",
                "methods": {}, "runtime": runtime_meta(),
                "runs_dir": paths["output_dir"], "paths": paths}
    methods = {}
    for name, cls in REAL_METHODS.items():
        base = RADIO_CONFIG if name == "token_statistics" else BASE_CONFIG
        method_config = json.loads(base.read_text(encoding="utf-8"))
        raw = dict(method_config.get("methods", {}).get(name, {}))
        raw.pop("enabled", None)
        methods[name] = {
            "name": name,
            "family": cls.family,
            "access": cls.access,
            "reference": cls.reference,
            "defaults": raw,
            "training_defaults": training_values(method_config, name),
            "allowed": OVERRIDES.get(name, []),
            "config": ("configs/real_qwen35_radio.json" if name == "token_statistics"
                       else "configs/real_qwen35.json"),
        }
        if name == "fictitious_knowledge":
            methods[name]["limits"] = SEMANTIC_LIMITS
            methods[name]["defaults"].pop("passage_tokens", None)
        if name == "trigger_behavior":
            methods[name]["default_alpha"] = default_alpha(name)
            methods[name]["limits"] = {"n_verify_docs": {"min": 1, "max": 1874, "step": 1}}
    return {"methods": methods, "runtime": runtime_meta(), "model_options": model_options(),
            "started_at": STARTED_AT,
            "dataset": dataset_preview(),
            "runs_dir": paths["output_dir"], "paths": paths}


def build_config(method: str, seed: int, overrides: dict,
                 runtime: dict | None = None, alpha: float | None = None,
                 train: dict | None = None) -> dict:
    """组装一次实验的 datamark.real 配置（与 toolkit_server.make_config 同规则）。"""
    base = RADIO_CONFIG if method == "token_statistics" else BASE_CONFIG
    cfg = json.loads(base.read_text(encoding="utf-8"))
    cfg["seed"] = int(seed)
    cfg.setdefault("audit", {})["fpr"] = parse_alpha(default_alpha(method) if alpha is None else alpha)
    if runtime:
        model = cfg.setdefault("model", {})
        incoming = runtime["model"]
        model.update({
            "name": incoming["name"],
            "device": incoming["device"],
            "dtype": incoming["dtype"],
            "use_chat_template": incoming["use_chat_template"],
            "finetune": incoming["finetune"],
            "lora_r": incoming["lora_r"],
            "lora_alpha": incoming["lora_alpha"],
            "lora_dropout": incoming["lora_dropout"],
            "gradient_checkpointing": incoming["gradient_checkpointing"],
            "hf_home": runtime.get("hf_home") or model.get("hf_home", "work/hf_cache"),
            "local_files_only": bool(runtime.get("offline", True)),
            "optimizer": incoming.get("optimizer", "adamw"),
        })
    target = cfg.setdefault("methods", {}).setdefault(method, {})
    target.setdefault("enabled", True)
    allowed = set(OVERRIDES.get(method, [])) | set(COMMON)
    for key, value in apply_training_overrides(cfg, overrides, train).items():
        if key not in allowed:
            continue
        if key == "private_versions":
            value = parse_private_versions(value)
        elif method == "trigger_behavior" and key == "n_verify_docs":
            value = parse_trigger_verify_count(value)
        elif method == "fictitious_knowledge" and key in SEMANTIC_LIMITS:
            value = parse_semantic_count(key, value)
        elif method == "token_statistics":
            # The common validator rejects fractional integers and non-finite values.
            pass
        elif key in ("epochs", "n_entities", "n_attributes", "repeats", "trap_tokens",
                   "n_watermarked_texts", "max_new_tokens", "detect_tokens",
                   "window_k", "n_verify_docs", "max_length"):
            value = int(value)
        else:
            value = float(value)
        target[key] = value
    if method == "token_statistics":
        configure_radioactive(cfg, runtime)
    return cfg


def semantic_preview(query: dict) -> dict:
    """Plan independent watermark entries without loading a model or training."""
    sys.path.insert(0, str(TOOLKIT))
    from datamark.real.material_language import corpus_language
    from datamark.real.semantic_bank import preview

    _, dataset = datasets.resolve_selection(query.get("dataset_id", ["builtin"])[0],
                                             TOOLKIT, BASE_CONFIG)
    defaults = json.loads(BASE_CONFIG.read_text(encoding="utf-8"))["methods"]["fictitious_knowledge"]
    counts = {name: parse_semantic_count(name, query.get(name, [defaults.get(name, 4)])[0])
              for name in SEMANTIC_LIMITS}
    seed = int(query.get("seed", [HUB_CFG["seed"]])[0])
    if not 0 <= seed <= 2**31 - 1:
        raise ValueError("随机种子需为 0–2147483647 的整数")
    language = dataset.get("language") or corpus_language(dataset.get("samples") or [])
    bank = {"language": "en"} if language == "en" else {"bank_path": TOOLKIT / "data" / "fictitious_knowledge"}
    manifest = preview(**counts, fraction=float(query.get("fraction", [0.5])[0]),
                       background_count=dataset["protected_count"], seed=seed, **bank)
    return {name: value for name, value in manifest.items()
            if name not in {"facts", "selected_articles"}}


def child_env(runtime: dict) -> dict:
    """构造子进程环境变量（不污染服务进程）。

    与 toolkit_server.child_env 的差异：CUDA_VISIBLE_DEVICES 仅在显式给出时才设置——
    设成空字符串会让 CUDA 隐藏全部 GPU（hub 子进程环境里常见为空）。
    """
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    extra = runtime.get("pythonpath") or ""
    if extra:
        old = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = extra + ((":" + old) if old else "")
    cvd = str(runtime.get("cuda_visible_devices") or "").strip()
    if cvd:
        env["CUDA_VISIBLE_DEVICES"] = cvd
    hf_home = runtime.get("hf_home")
    if hf_home:
        env["HF_HOME"] = hf_home
    if runtime.get("offline", True):
        env["HF_HUB_OFFLINE"] = "1"
        env["TRANSFORMERS_OFFLINE"] = "1"
    else:
        env["HF_HUB_OFFLINE"] = "0"
        env["TRANSFORMERS_OFFLINE"] = "0"
    return env


def _read_object(path: Path) -> tuple[dict, str | None]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON 顶层必须是对象")
        return data, None
    except (OSError, ValueError) as exc:
        return {}, f"{path.name} 无法读取：{exc}"


def _read_report(path: Path) -> tuple[dict, str | None]:
    data, error = _read_object(path)
    if not error and (not isinstance(data.get("detection"), dict) or not data["detection"]):
        error = "report.json 缺少有效 detection 对象。"
    if not error:
        _attach_report_context(data, path.parent / "manifest.json")
    return data, error


def _attach_report_context(data: dict, manifest_path: Path) -> None:
    """Add optional document context in memory; retain the run's own statistics."""
    detail = data["detection"].get("detail")
    evidence = detail.get("evidence") if isinstance(detail, dict) else None
    if not isinstance(evidence, dict):
        return
    method = data.get("method")
    if method == "trigger_behavior" and evidence.get("protocol") == "doublei_input_v2":
        # This protocol already reports its exact instructions, inputs, and responses.
        return
    try:
        job_dir = manifest_path.parents[1].resolve()
        manifest_file = manifest_path.resolve()
        if not manifest_file.is_relative_to(job_dir) or not manifest_file.is_file():
            return
        manifest, error = _read_object(manifest_file)
        if error:
            return
        from build_real_evidence import META, attach_documents, load_corpus, read_jsonl, training_examples
        if method not in META:
            return
        enriched = copy.deepcopy(evidence)
        corpus = {}
        if method in {"canary_memory", "version_pair"}:
            snapshot = job_dir / "dataset" / "protected.jsonl"
            snapshot_file = snapshot.resolve()
            if not snapshot_file.is_relative_to(job_dir):
                return
            if snapshot_file.exists() or snapshot.is_symlink():
                corpus = {row["doc_id"]: row["text"] for row in read_jsonl(snapshot_file)}
            else:
                corpus = load_corpus(TOOLKIT)
        attach_documents(method, enriched, manifest, corpus)
        if method == "fictitious_knowledge":
            data["material_examples"] = training_examples(method, manifest_path.parent, manifest, {})
            if manifest.get("protocol_version"):
                data["data_protocol"] = {key: manifest[key] for key in (
                    "protocol_version", "requested_fraction", "actual_fraction", "background_count",
                    "watermark_count", "n_entities", "n_attributes", "generator", "generation_method")
                    if key in manifest}
    except (ImportError, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RuntimeError):
        # Context is optional: incomplete archives must retain readable results.
        return
    detail["evidence"] = enriched


def _log_tail(path: Path) -> str:
    if not path.is_file():
        return ""
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        handle.seek(max(0, handle.tell() - 16000))
        return handle.read().decode("utf-8", errors="replace")[-4000:]


def _persist_job(job: dict) -> None:
    """Only new jobs own a state file; viewing old reports never rewrites them."""
    target = job.get("state_file")
    if target is None:
        return
    keys = ("id", "method", "fraction", "seed", "status", "started", "finished",
            "command", "returncode", "error", "error_kind", "stop_requested")
    payload = {key: job[key] for key in keys if key in job}
    temporary = target.with_suffix(".json.tmp")
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        temporary.replace(target)
    except OSError as exc:
        job["state_error"] = f"无法保存任务状态：{exc}"


def _worker_failure(returncode: int | None, log: str) -> tuple[str, str]:
    lower = log.lower()
    if "cuda out of memory" in lower or "cuda error: out of memory" in lower or "torch.outofmemoryerror" in lower:
        return ("cuda_oom", "GPU 显存不足，实验已停止，章节服务仍可使用。"
                "请选择 auto 或更空闲的 GPU，或减小模型/序列长度后重新运行。")
    if returncode is not None and returncode < 0:
        try:
            name = signal.Signals(-returncode).name
        except ValueError:
            name = str(-returncode)
        return ("worker_signal", f"实验进程被信号 {name} 终止；章节服务仍可使用，日志已保留。"
                + ("SIGKILL 可能由主机内存不足或外部终止引起。" if returncode == -9 else ""))
    return ("worker_exit", f"实验进程退出码 {returncode}，请查看运行日志。章节服务仍可使用。")


def _refresh_job(job: dict) -> None:
    proc = job.get("proc")
    if proc is None or job.get("finished") is not None or proc.poll() is None:
        return
    original = job
    job = dict(job)
    job["finished"] = time.time()
    job["returncode"] = proc.returncode
    if job.get("stop_requested") or job.get("status") == "stopped":
        job["status"] = "stopped"
    elif proc.returncode != 0:
        job["status"] = "failed"
        try:
            log = _log_tail(job["log_file"])
        except OSError:
            log = ""
        job["error_kind"], job["error"] = _worker_failure(proc.returncode, log)
    else:
        _, error = _read_report(job["out_dir"] / "report.json")
        job["status"] = "failed" if error else "done"
        if error:
            job["error"] = f"实验进程结束但报告不可用：{error}"
    _persist_job(job)
    # Publish a terminal snapshot only after its durable state has settled.
    original.update(job)


def _watch_job(job: dict) -> None:
    proc = job["proc"]
    try:
        proc.wait()
    finally:
        terminate_worker(proc)
        with LOCK:
            job["worker_released"] = True
            _refresh_job(job)


def _is_job_directory(directory: Path) -> bool:
    return any((directory / name).is_file() for name in ("result/report.json", "config.json", "job.json"))


def _job_directories():
    try:
        root = target_directory(ROOT, RUNS, None, is_record=_is_job_directory)
    except (OSError, ValueError):
        return
    yield from record_directories(root, is_record=_is_job_directory)


def lookup_job(job_id: str) -> dict | None:
    """Restore only chapter-owned run folders; never follow arbitrary paths."""
    if job_id in JOBS:
        return JOBS[job_id]
    for directory in _job_directories():
        if directory.name == job_id:
            return _restore_job(directory)
    return None


def _restore_job(directory: Path) -> dict | None:
    job_id = directory.name
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", job_id):
        return None
    try:
        for relative in ("job.json", "config.json", "runtime.json", "run.log", "progress.json", "result/report.json"):
            if not (directory / relative).resolve().is_relative_to(directory):
                return None
    except (OSError, RuntimeError):
        return None
    report_path = directory / "result" / "report.json"
    state, _ = _read_object(directory / "job.json")
    config, _ = _read_object(directory / "config.json")
    runtime, _ = _read_object(directory / "runtime.json")
    report, report_error = _read_report(report_path)
    if not runtime and isinstance(config.get("model"), dict):
        runtime = {"model": config["model"]}
    try:
        started = float(state["started"]) if "started" in state else datetime.strptime(
            job_id[:15], "%Y%m%d-%H%M%S").timestamp()
        if not math.isfinite(started):
            raise ValueError("started 必须有限")
    except (TypeError, ValueError):
        started = directory.stat().st_mtime
    method = report.get("method") or state.get("method")
    if not method:
        method = next((name for name in OVERRIDES if job_id.endswith(name.replace("_", "-"))), "")
    status = state.get("status")
    error = state.get("error")
    if report_path.is_file() and not report_error and status not in {"failed", "stopped"}:
        status = "done"
    elif status not in TERMINAL:
        status = "interrupted"
        error = "服务已重启，无法确认原任务进程状态；未找到完整报告。"
    if report_path.is_file() and report_error:
        error = report_error
        if status not in {"failed", "stopped"}:
            status = "failed"
    if status == "failed" and not error:
        error = "实验未成功完成，请查看运行日志。"
    try:
        finished = float(state["finished"])
        if not math.isfinite(finished):
            finished = None
    except (KeyError, TypeError, ValueError):
        finished = None
    if finished is None:
        duration = report.get("elapsed_sec")
        finished = (started + duration if isinstance(duration, (int, float)) and math.isfinite(duration)
                    else report_path.stat().st_mtime if report_path.is_file()
                    else (directory / "run.log").stat().st_mtime if (directory / "run.log").exists()
                    else directory.stat().st_mtime)
    return {"id": job_id, "method": method, "fraction": report.get("fraction", state.get("fraction")),
            "seed": report.get("seed", state.get("seed", config.get("seed"))),
            "status": status, "started": started, "finished": finished,
            "out_dir": directory / "result", "log_file": directory / "run.log",
            "command": state.get("command", ""), "runtime": runtime,
            "proc": None, "historical": True, "error": error,
            "returncode": state.get("returncode"), "error_kind": state.get("error_kind")}


def job_summary(job: dict) -> dict:
    with LOCK:
        _refresh_job(job)
        job = dict(job)  # Keep status/finished coherent if another request stops it.
    status = job["status"]
    finished = job.get("finished")
    elapsed = max(0, (time.time() if finished is None else finished) - job["started"])
    out = {
        "id": job["id"],
        "method": job["method"],
        "fraction": job["fraction"],
        "seed": job["seed"],
        "status": status,
        "elapsed": round(elapsed, 1),
        "out_dir": job["out_dir"].relative_to(ROOT).as_posix(),
        "command": job["command"],
        "runtime": job.get("runtime"),
        "started": job["started"],
        "finished": job.get("finished"),
        "historical": job.get("historical", False),
        "source": "toolkit_runs",
        "has_report": False,
        "returncode": job.get("returncode"),
    }
    progress, _ = _read_object(job["out_dir"].parent / "progress.json")
    stage = progress.get("stage")
    if stage in EXPERIMENT_STAGES:
        out["stage"] = stage
    if job.get("error"):
        out["error"] = job["error"]
    if job.get("error_kind"):
        out["error_kind"] = job["error_kind"]
    if job.get("state_error"):
        out["state_error"] = job["state_error"]
    try:
        out["log_tail"] = _log_tail(job["log_file"])
    except OSError as exc:
        out["log_error"] = f"无法读取运行日志：{exc}"
    if status == "failed" and not out.get("error_kind"):
        kind, message = _worker_failure(job.get("returncode"), out.get("log_tail", ""))
        if kind == "cuda_oom":
            out.update(error_kind=kind, error=message)
    model = (job.get("runtime") or {}).get("model") or {}
    out["model"] = model.get("name") if isinstance(model, dict) else model
    report = job["out_dir"] / "report.json"
    if report.exists():
        data, error = _read_report(report)
        det = data.get("detection") or {}
        if error:
            out["error"] = error
        else:
            out["has_report"] = True
            out["model"] = data.get("model") or out["model"]
            out["report"] = {
                "p": det.get("p_value"),
                "decision": det.get("decision"),
                "score": det.get("score"),
                "n": det.get("n"),
                "alpha": det.get("alpha"),
                "train": data.get("train"),
                "elapsed_sec": data.get("elapsed_sec"),
            }
            if status == "done" and isinstance(data.get("elapsed_sec"), (int, float)):
                out["elapsed"] = data["elapsed_sec"]
    name = str(out.get("model") or "")
    out["model_source"] = ("local_path" if name.startswith("/") or Path(name).is_absolute()
                           else "hf" if "/" in name else "unknown")
    return out


def history(method: str = "", limit: int = 100) -> dict:
    with LOCK:
        jobs = dict(JOBS)
    # Old reports and evidence can be large. Read them without holding the
    # shared state lock used by the Hub's 1.5-second readiness probe.
    for directory in _job_directories():
        if directory.name not in jobs:
            job = _restore_job(directory)
            if job:
                jobs[directory.name] = job
    summaries = [job_summary(job) for job in jobs.values()
                 if not method or job["method"] == method]
    summaries.sort(key=lambda job: (job["status"] == "running", job["started"]), reverse=True)
    active = next((job["id"] for job in summaries if job["status"] == "running"), None)
    return {"jobs": summaries[:limit], "total": len(summaries), "active_id": active}


class Handler(BaseHTTPRequestHandler):
    server_version = "DataMarkServe/1.0"

    def log_message(self, *args):  # 安静一点
        pass

    # ------------------------------------------------------------------
    def _json(self, code: int, payload) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            # Browser navigation/disconnection never owns the worker lifetime.
            self.close_connection = True

    def _file(self, path: Path, ctype: str) -> None:
        body = path.read_bytes()
        try:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length < 0 or length > 42 * 1024 * 1024:
            self.close_connection = True
            raise ValueError("请求体不能超过 42 MiB")
        if not length:
            return {}
        payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        if not isinstance(payload, dict):
            raise ValueError("请求 JSON 必须是对象")
        return payload

    def do_GET(self):  # noqa: N802
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        if path in ("/", "/index.html", "/toolkit.html"):
            self._file(PAGE, "text/html; charset=utf-8")
            return
        if path.startswith("/static/"):
            name = path[len("/static/"):]
            ctype = STATIC_FILES.get(name)
            target = STATIC / name
            if ctype and target.is_file():
                self._file(target, ctype)
            else:
                self._json(404, {"error": "not found"})
            return
        if datasets.handle_get(self, path, parse_qs(parsed.query), toolkit=TOOLKIT,
                               base_config=BASE_CONFIG):
            return
        if path == "/api/models/resolve":
            repo = parse_qs(parsed.query).get("repo", [""])[0]
            self._json(200, snapshot_status(repo))
            return
        if path == "/api/models/local":
            self._json(200, [{"name": item["label"], "path": item["name"]}
                             for item in model_options()])
            return
        if path == "/api/devices":
            visible = parse_qs(parsed.query).get("cuda_visible_devices", [None])[0]
            self._json(200, device_inventory(visible))
            return
        if path == "/api/health":
            running = has_running_job()
            self._json(200, {"status": "ok", "model": HUB_CFG["model"],
                             "device": default_device(), "dtype": HUB_CFG["dtype"],
                             "seed": HUB_CFG["seed"], "job_running": running,
                             "preparing": SUBMIT_LOCK.locked(), "started_at": STARTED_AT})
            return
        if path in ("/api/model/status", "/api/real/status"):
            self._json(200, model_status())
            return
        if path == "/api/replay":
            dataset_ids = parse_qs(parsed.query, keep_blank_values=True).get("dataset_id", ["builtin"])
            if len(dataset_ids) != 1 or dataset_ids[0] not in REPLAY_FILES:
                self._json(400, {"error": "未知的预设回放数据集。"})
                return
            try:
                replay = read_replay(dataset_ids[0])
            except (OSError, ValueError, TypeError):
                self._json(503, {"error": "预设回放快照不可用，请检查部署文件。"})
            else:
                self._json(200, replay)
            return
        if path == "/api/meta":
            self._json(200, method_meta())
            return
        if path == "/api/semantic/preview":
            try:
                manifest = semantic_preview(parse_qs(parsed.query))
            except (OSError, ValueError, TypeError, KeyError) as exc:
                self._json(400, {"error": str(exc)})
            else:
                self._json(200, {"preview": manifest})
            return
        if path == "/api/history":
            query = parse_qs(parsed.query)
            method = query.get("method", [""])[0]
            try:
                limit = int(query.get("limit", ["100"])[0])
            except ValueError:
                limit = 0
            if not 1 <= limit <= 100 or method and method not in OVERRIDES:
                self._json(400, {"error": "method 无效或 limit 不在 1–100 之间"})
                return
            self._json(200, history(method, limit))
            return
        if path.startswith("/api/job/"):
            stream = re.fullmatch(r"/api/job/([^/]+)/events", path)
            if stream:
                self._events(stream[1], parsed.query)
                return
            match = re.fullmatch(r"/api/job/([^/]+)(/report)?", path)
            job = lookup_job(match[1]) if match else None
            if not job:
                self._json(404, {"error": "job not found"})
                return
            if match[2]:
                report = job["out_dir"] / "report.json"
                if not report.exists():
                    self._json(404, {"error": "report not ready"})
                    return
                data, error = _read_report(report)
                self._json(500 if error else 200, {"error": error} if error else data)
                return
            self._json(200, job_summary(job))
            return
        if path == "/api/job":
            job_id = parse_qs(parsed.query).get("id", [""])[0]
            job = lookup_job(job_id)
            self._json(200 if job else 404,
                       job_summary(job) if job else {"error": "job not found"})
            return
        self._json(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        if datasets.handle_post(self, urlsplit(self.path).path, toolkit=TOOLKIT,
                                base_config=BASE_CONFIG):
            return
        if self.path == "/api/run":
            self._run()
            return
        if self.path == "/api/stop":
            self._stop()
            return
        self._json(404, {"error": "not found"})

    def _events(self, job_id: str, query: str) -> None:
        """Tail a durable log over SSE; disconnecting never stops the job."""
        job = lookup_job(job_id)
        if job is None:
            self._json(404, {"error": "job not found"})
            return
        raw_offset = self.headers.get("Last-Event-ID") or parse_qs(query).get("offset", ["0"])[0]
        try:
            offset = int(raw_offset)
            if offset < 0:
                raise ValueError
        except (TypeError, ValueError):
            self._json(400, {"error": "日志 offset 必须是非负字节位置"})
            return
        path = job["log_file"]
        try:
            size = path.stat().st_size if path.is_file() else 0
        except OSError:
            size = 0
        if offset > size:
            self._json(400, {"error": "日志 offset 超过文件长度"})
            return
        self.close_connection = True
        self.connection.settimeout(15)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            self.end_headers()

            def emit(event, payload):
                wire = (f"id: {offset}\nevent: {event}\ndata: "
                        + json.dumps(payload, ensure_ascii=False) + "\n\n")
                self.wfile.write(wire.encode("utf-8"))
                self.wfile.flush()

            started = time.monotonic()
            last_status = 0.0
            last_stage = None
            while not STOPPING.is_set():
                summary = job_summary(job)
                terminal = summary["status"] in TERMINAL
                chunk = b""
                if path.is_file():
                    with path.open("rb") as handle:
                        handle.seek(offset)
                        chunk = handle.read(65536)
                if chunk:
                    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
                    text = decoder.decode(chunk, final=terminal and len(chunk) < 65536)
                    pending, _ = decoder.getstate()
                    offset += len(chunk) - len(pending)
                    if text:
                        emit("log", {"text": text, "offset": offset})
                now = time.monotonic()
                drained = terminal and (not chunk or len(chunk) < 65536)
                # A terminal status lets the UI close its EventSource. Publish
                # it only after the final log byte, including large tracebacks.
                stage = summary.get("stage")
                if drained or not terminal and (stage != last_stage or now - last_status >= 2):
                    emit("status", summary)
                    last_status = now
                    last_stage = stage
                # Drain even a completed worker's large log before its done event.
                if drained:
                    emit("done", summary)
                    return
                if now - started >= 60:
                    # EventSource reconnects with Last-Event-ID. Bound abandoned
                    # connections even when a client disappears without a FIN.
                    return
                if len(chunk) < 65536:
                    STOPPING.wait(0.2)
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            # Preserve the task and its log; the browser can resume by offset.
            return

    # ------------------------------------------------------------------
    def _run(self):
        try:
            body = self._read_json()
            method = str(body.get("method") or "")
            fraction = float(body.get("fraction", 0.5))
            seed = int(body.get("seed", HUB_CFG["seed"]))
            alpha = parse_alpha(body.get("alpha", default_alpha(method)))
            overrides = dict(body.get("overrides") or {})
            train = parse_training_overrides(body.get("train", {}))
            env_raw = dict(body.get("env") or {})
            dataset_id = str(body.get("dataset_id") or "builtin")
            output_root = target_directory(ROOT, RUNS, body.get("output_dir"), is_record=_is_job_directory)
            if method == "trigger_behavior" and not 0 <= fraction < 1:
                raise ValueError("触发行为型的辅助样本比例 ρ 需满足 0 ≤ ρ < 1")
        except (TypeError, ValueError, OverflowError, OSError) as exc:
            self._json(400, {"error": f"参数错误：{exc}"})
            return
        if not SUBMIT_LOCK.acquire(blocking=False):
            self._json(409, {"error": "已有实验正在检查环境，请稍候。", "preparing": True})
            return
        try:
            self._submit(method, fraction, seed, alpha, overrides, env_raw, dataset_id, train, output_root)
        finally:
            SUBMIT_LOCK.release()

    def _submit(self, method, fraction, seed, alpha, overrides, env_raw, dataset_id, train, output_root):
        with LOCK:
            if STOPPING.is_set():
                self._json(503, {"error": "服务正在停止，请稍后重新启动。"})
                return
            active = [j for j in JOBS.values()
                      if j.get("proc") is not None and j["proc"].poll() is None]
            if active:
                self._json(409, {"error": "已有实验在运行，请等待完成或先停止",
                                 "active": active[0]["id"]})
                return
        if method not in OVERRIDES:
            self._json(400, {"error": f"未知方法：{method}"})
            return
        if not 0.0 <= fraction <= 1.0:
            self._json(400, {"error": "fraction 需在 [0,1]"})
            return
        if not 0 <= seed <= 2**31 - 1:
            self._json(400, {"error": "seed 需在 0–2147483647 之间"})
            return
        if method == "fictitious_knowledge":
            query = {name: [value] for name, value in overrides.items() if name in SEMANTIC_LIMITS}
            query.update(dataset_id=[dataset_id], fraction=[fraction], seed=[seed])
            try:
                semantic_preview(query)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                self._json(400, {"error": f"语义知识素材配置错误：{exc}"})
                return
        try:
            runtime = normalize_runtime(env_raw, method)
        except ValueError as exc:
            self._json(400, {"error": f"运行环境配置错误：{exc}"})
            return
        dep_err, versions = check_runtime(runtime)
        if dep_err:
            self._json(400, {"error": dep_err})
            return
        runtime["versions"] = versions
        try:
            # Dependency imports can take seconds (up to the preflight timeout).
            # Choose against fresh memory telemetry after those imports finish.
            resolve_runtime_device(runtime)
        except ValueError as exc:
            self._json(400, {"error": f"运行环境配置错误：{exc}"})
            return
        try:
            cfg = build_config(method, seed, overrides, runtime, alpha, train)
            cfg_dataset, dataset_summary = datasets.resolve_selection(dataset_id, TOOLKIT, BASE_CONFIG)
            cfg["dataset"] = cfg_dataset
            runtime["dataset"] = dataset_summary
            runtime["training"] = training_values(cfg, method)
            json.dumps(cfg, allow_nan=False)
        except (TypeError, ValueError, OverflowError, KeyError, OSError) as exc:
            self._json(400, {"error": f"实验参数错误：{exc}"})
            return
        job_id = (time.strftime("%Y%m%d-%H%M%S") + "-" + method.replace("_", "-")
                  + "-" + uuid.uuid4().hex[:8])
        job_dir = output_root / job_id
        cfg_path = job_dir / "config.json"
        log_file = job_dir / "run.log"
        progress_file = job_dir / "progress.json"
        out_dir = job_dir / "result"
        command = [runtime["python"], "-m", "datamark.real.cli",
                   "run", "--config", str(cfg_path.relative_to(TOOLKIT)),
                   "--method", method, "--fraction", str(fraction),
                   "--seed", str(seed),
                   "--out", str(out_dir.relative_to(TOOLKIT)),
                   "--progress-file", str(progress_file)]
        child = child_env(runtime)
        try:
            job_dir.mkdir(parents=True, exist_ok=False)
            cfg["dataset"] = datasets.snapshot_selection(cfg_dataset, dataset_summary, job_dir)
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n",
                                encoding="utf-8")
            (job_dir / "runtime.json").write_text(
                json.dumps(runtime, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            progress_file.write_text(json.dumps({"stage": "initialize"}) + "\n", encoding="utf-8")
            log_handle = log_file.open("w", encoding="utf-8")
            choice = runtime.get("device_selection")
            if choice:
                log_handle.write(f"[datamark] auto 选择 {choice['device']}（物理 GPU {choice['physical_index']}，"
                                 f"空闲 {choice['memory_free_mb'] / 1024:.1f} GiB）\n")
                log_handle.flush()
        except OSError as exc:
            self._json(500, {"error": f"无法创建实验输出文件：{exc}"})
            return
        job = {"id": job_id, "method": method, "fraction": fraction,
               "seed": seed, "status": "running", "started": time.time(),
               "out_dir": out_dir, "log_file": log_file, "proc": None,
               "state_file": job_dir / "job.json",
               "command": " ".join(command), "runtime": runtime}
        try:
            with LOCK:
                if STOPPING.is_set():
                    raise OSError("服务正在停止")
                job["proc"] = spawn_worker(command, cwd=str(TOOLKIT), env=child,
                                           stdout=log_handle, stderr=subprocess.STDOUT)
                JOBS[job_id] = job
                _persist_job(job)
        except OSError as exc:
            job.update(status="failed", finished=time.time(),
                       error=f"无法启动实验进程：{exc}")
            log_handle.write(job["error"] + "\n")
        finally:
            log_handle.close()
        if job_id not in JOBS:
            with LOCK:
                JOBS[job_id] = job
                _persist_job(job)
        if job["proc"] is not None:
            threading.Thread(target=_watch_job, args=(job,), daemon=True).start()
        try:
            self._json(200 if job["status"] == "running" else 500,
                       {"id": job_id, "status": job["status"],
                        "command": job["command"],
                        "config": str(cfg_path.relative_to(TOOLKIT)),
                        "out_dir": out_dir.relative_to(ROOT).as_posix(),
                        "runtime": runtime,
                        **({"error": job["error"]} if job.get("error") else {})})
        except (BrokenPipeError, ConnectionResetError):
            # A lost HTTP response must not cancel a successfully accepted job.
            pass

    def _stop(self):
        try:
            body = self._read_json()
        except (TypeError, ValueError) as exc:
            self._json(400, {"error": f"参数错误：{exc}"})
            return
        with LOCK:
            job = lookup_job(str(body.get("id") or ""))
            if not job:
                self._json(404, {"error": "job not found"})
                return
            proc = job.get("proc")
            should_stop = proc is not None and proc.poll() is None and not job.get("stop_requested")
            if should_stop:
                job["stop_requested"] = True
        if should_stop:
            try:
                # A worker can take seconds to acknowledge SIGTERM; keep the
                # chapter's readiness endpoint responsive throughout.
                terminate_worker(proc)
                with LOCK:
                    job["worker_released"] = True
            except (OSError, subprocess.TimeoutExpired) as exc:
                job["error"] = f"停止进程失败：{exc}"
                self._json(500, {"id": job["id"], "error": job["error"]})
                return
        with LOCK:
            _refresh_job(job)
            state = {"id": job["id"], "status": job["status"]}
        self._json(200, state)


def main() -> int:
    global HUB_CFG
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=None, help="hub 渲染的启动配置 json")
    ap.add_argument("--host", default=None)
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--next-available-port", action="store_true", help="单独启动时允许端口占用后顺延")
    args = ap.parse_args()
    HUB_CFG = load_hub_config(args.config)
    host = args.host or HUB_CFG["host"]
    port = args.port or HUB_CFG["port"]
    if not PAGE.exists():
        print(f"缺少页面：{PAGE}")
        return 1
    if not 1 <= port <= 65535:
        ap.error("端口须在 1–65535 之间")
    ports = range(port, min(port + (10 if args.next_available_port else 1), 65536))
    for candidate in ports:
        try:
            server = ThreadingHTTPServer((host, candidate), Handler)
            port = candidate
            break
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE or candidate == ports[-1]:
                print(f"[datamark] 端口 {host}:{candidate} 无法绑定（{exc}）")
                return 1
    print(f"[datamark] 服务已启动：http://{host}:{port}/")
    print(f"[datamark] 模型默认值：{HUB_CFG['model']}（{HUB_CFG['device']} / {HUB_CFG['dtype']}）")
    print(f"[datamark] 实验输出目录：{RUNS}")
    STOPPING.clear()
    def stop_service(signum, frame):
        STOPPING.set()
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop_service)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[datamark] 退出")
    finally:
        cleanup_jobs()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
