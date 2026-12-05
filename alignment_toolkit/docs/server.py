"""Training console and optional documentation server for Alignment Toolkit."""

from __future__ import annotations

import argparse
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from urllib.parse import parse_qs, urlsplit


DOCS_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = DOCS_ROOT.parent
REPO_ROOT = next((parent for parent in Path(__file__).resolve().parents if (parent / "versions.json").is_file()), PROJECT_ROOT.parent)
UPDATE_SCRIPT = REPO_ROOT / "scripts" / "one_click_update.py"
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from alignment_toolkit.lang import tr, request_lang, request_context, current_lang, lang_env, env_lang


def _loopback_origin_ok(origin: str) -> bool:
    if not origin:
        return True
    parsed = urlsplit(origin)
    return parsed.scheme in ("http", "https") and parsed.hostname in ("127.0.0.1", "localhost")


def _run_one_click_update(component: str, install_id: str) -> dict:
    if not UPDATE_SCRIPT.is_file():
        return {"ok": False, "error": "UPDATER_MISSING", "message": tr("msg.missing.scripts.one.click.update.py")}
    env = {**os.environ, **lang_env()}
    env.setdefault("TRUSTLLM_UPDATE_REPORT_URL", "https://trustllm.trustaid.net/api/toolkit/updates/")
    try:
        proc = subprocess.run(
            [sys.executable, str(UPDATE_SCRIPT), "--component", component, "--install-id", install_id],
            cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, timeout=180,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "UPDATE_TIMEOUT", "message": tr("msg.update.timed.out.check.the.network.and.retry")}
    except OSError as exc:
        return {"ok": False, "error": "UPDATER_FAILED", "message": tr("msg.could.not.launch.the.updater", p0=exc)}
    try:
        result = json.loads((proc.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        detail = (proc.stderr or proc.stdout or "").strip()[-400:]
        return {"ok": False, "error": "UPDATER_OUTPUT", "message": detail or tr("msg.the.updater.returned.no.result")}
    if isinstance(result, dict) and not result.get("ok"):
        code = result.get("error", "UPDATE_FAILED")
        known = {"WORKTREE_DIRTY", "UPDATE_IN_PROGRESS", "WRONG_BRANCH", "WRONG_REMOTE", "NOT_A_GIT_CHECKOUT", "NOT_FAST_FORWARD"}
        result["message"] = tr("update." + (code if code in known else "UPDATE_FAILED"))
    return result if isinstance(result, dict) else {"ok": False, "error": "UPDATER_OUTPUT", "message": tr("msg.the.updater.returned.an.invalid.result")}


def _schedule_restart() -> None:
    if os.environ.get("TRUSTLLM_UPDATE_NO_RESTART"):
        return
    time.sleep(1.0)
    os.execv(sys.executable, [sys.executable, *sys.argv])


def resolve_training_python() -> str:
    """Use the service's activated environment unless explicitly overridden."""
    override = os.environ.get("ALIGNMENT_PYTHON")
    if override:
        return str(Path(override).expanduser())
    return sys.executable


TRAINING_PYTHON = resolve_training_python()


def hub_model() -> str:
    """hub 抽屉注入的基座模型（frontend.server.config 的 model 字段）。"""
    config_path = os.environ.get("ALIGNMENT_HUB_CONFIG", "")
    if config_path:
        try:
            with Path(config_path).open("r", encoding="utf-8") as handle:
                return str(json.load(handle).get("model") or "")
        except (OSError, ValueError):
            pass
    return os.environ.get("ALIGNMENT_HUB_MODEL", "")


def local_model_options(model: str = "") -> list[dict[str, str]]:
    """List sibling local checkpoints so the console mirrors Hub's overview picker."""
    candidates: list[Path] = []
    raw = str(model or "").strip()
    if raw:
        path = Path(raw).expanduser()
        if path.is_dir():
            candidates.append(path)
            candidates.extend(sorted(path.parent.iterdir()))
    roots = [PROJECT_ROOT / 'models']
    if (PROJECT_ROOT.parent / 'hub').is_dir():
        roots.append(PROJECT_ROOT.parent / 'models')
    for root in roots:
        for pattern in ('*', '*/*', '*/*/revision-*'):
            candidates.extend(sorted(root.glob(pattern)))
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for path in candidates:
        try:
            path = path.resolve()
        except OSError:
            continue
        key = str(path)
        if key in seen or not path.is_dir():
            continue
        if not (path / "config.json").is_file() or not (path / "tokenizer_config.json").is_file():
            continue
        seen.add(key)
        found.append({"name": path.name, "path": key})
    return found


class TrainingManager:
    """Own one local training subprocess and its bounded log buffer."""

    def __init__(self):
        self._lock = threading.Lock()
        self._operation_lock = threading.Lock()
        self._job: dict | None = None
        self._process: subprocess.Popen | None = None
        self._logs: list[str] = []
        self._log_base = 0

    def _set_job(self, **updates):
        with self._lock:
            if self._job is not None:
                self._job.update(updates)

    def _read_output(self, process, log_path: Path):
        with log_path.open("a", encoding="utf-8") as log:
            for line in process.stdout:
                line = line.rstrip("\n")
                with self._lock:
                    self._logs.append(line)
                    if len(self._logs) > 10000:
                        self._log_base += len(self._logs) - 10000
                        self._logs = self._logs[-10000:]
                log.write(line + "\n")
                log.flush()
        return_code = process.wait()
        with self._lock:
            if self._process is process:
                self._job.update(
                    status="stopped" if self._job.get("status") == "stopping" else (
                        "succeeded" if return_code == 0 else "failed"
                    ),
                    return_code=return_code,
                    finished_at=time.time(),
                )
                self._process = None

    def start(self, payload: dict) -> dict:
        # Serialize the entire launch, including config creation and Popen.
        # Two browser requests must never launch two training processes.
        with self._operation_lock:
            return self._start(payload)

    def _start(self, payload: dict) -> dict:
        with self._lock:
            if self._process is not None:
                raise ValueError(tr("training.already_running"))

        job_id = uuid.uuid4().hex[:10]
        run_dir = PROJECT_ROOT / ".runs" / job_id
        run_dir.mkdir(parents=True, exist_ok=True)
        config = build_training_config(payload, job_id)
        destination = Path(config['output']['root']) / config['pipeline']['name']
        if destination.exists() and not destination.is_dir():
            raise ValueError(tr("msg.the.output.path.must.be.a.directory"))
        config_path = run_dir / "training.yaml"
        import yaml

        config_path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
        from alignment_toolkit import load_experiment

        load_experiment(config_path)
        gpu_ids = [str(value) for value in payload.get("gpus", [])]
        env = {**os.environ, **lang_env()}
        env["PYTHONUNBUFFERED"] = "1"
        env.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
        env["PYTHONPATH"] = str(PROJECT_ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
        if gpu_ids:
            env["CUDA_VISIBLE_DEVICES"] = ",".join(gpu_ids)
        if not Path(TRAINING_PYTHON).exists():
            raise ValueError(tr("training.python_missing", path=TRAINING_PYTHON))
        command = [TRAINING_PYTHON, "-m", "alignment_toolkit.cli", "train", "--config", str(config_path)]
        process = subprocess.Popen(
            command,
            cwd=PROJECT_ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            start_new_session=True,
        )
        with self._lock:
            self._logs = [f"$ CUDA_VISIBLE_DEVICES={','.join(gpu_ids) or '<default>'} {' '.join(command)}"]
            self._log_base = 0
            self._process = process
            self._job = {
                "id": job_id,
                "lang": current_lang(),
                "status": "running",
                "pid": process.pid,
                "gpus": gpu_ids,
                "workflow": payload.get("workflow"),
                "config_path": str(config_path),
                "run_dir": str(run_dir),
                "output_dir": str((PROJECT_ROOT / Path(config["output"]["root"]).expanduser() / config["pipeline"]["name"]).resolve()),
                "started_at": time.time(),
                "return_code": None,
            }
        threading.Thread(target=self._read_output, args=(process, run_dir / "train.log"), daemon=True).start()
        return self.status()

    def stop(self):
        with self._operation_lock, self._lock:
            process = self._process
            if process and process.poll() is None and self._job.get("status") != "stopping":
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                else:
                    self._job.update(status="stopping")
        return self.status()

    def status(self):
        with self._lock:
            return dict(self._job or {"status": "idle"})

    def logs(self, offset=0):
        with self._lock:
            start = max(0, offset - self._log_base)
            return {"job_id": (self._job or {}).get("id"), "offset": offset,
                    "lang": (self._job or {}).get("lang", current_lang()),
                    "next_offset": self._log_base + len(self._logs), "lines": self._logs[start:]}


TRAINING = TrainingManager()


def _model_ref(payload: dict) -> dict:
    source = str(payload.get("model_source", "local"))
    value = str(payload.get("model", "")).strip()
    if not value:
        raise ValueError(tr("validation.model_required"))
    if source not in {'local', 'huggingface'}:
        raise ValueError(tr("validation.model_source"))
    result = {"source": source, "id": value}
    if source == "huggingface" and payload.get("revision"):
        result["revision"] = str(payload["revision"])
    if payload.get("cache_dir"):
        result["cache_dir"] = str(payload["cache_dir"])
    return result


def _dataset_ref(payload: dict, key: str, default_id: str, default_split: str) -> dict:
    item = payload.get("datasets", {}).get(key, {})
    source_type = item.get("type", "huggingface")
    source = {"type": source_type, "split": item.get("split", default_split)}
    if source_type == "json":
        source["path"] = str(item.get("path", ""))
        if not source["path"]:
            raise ValueError(tr("validation.dataset_path", key=key))
    else:
        source["id"] = str(item.get("id", default_id))
        if item.get("config"):
            source["config"] = item["config"]
    return {"kind": {"sft": "instruction", "preference": "preference", "prompts": "prompt"}[key], "adapter": "console", "source": source}


def build_training_config(payload: dict, job_id: str) -> dict:
    workflow = payload.get("workflow", "sft")
    if workflow not in {"sft", "dpo", "rlhf"}:
        raise ValueError(tr("validation.workflow"))
    model = _model_ref(payload)
    datasets = {}
    stages = []
    common = {
        "num_train_epochs": float(payload.get("epochs", 1)),
        "per_device_train_batch_size": max(1, int(payload.get("batch_size", 1))),
        "gradient_accumulation_steps": max(1, int(payload.get("gradient_accumulation_steps", 1))),
        "learning_rate": float(payload.get("learning_rate", 2e-5)),
        "bf16": True,
        "fp16": False,
        "logging_strategy": "no",
        "save_strategy": "no",
        "report_to": [],
    }
    lora = bool(payload.get("lora", True))
    lora_options = {}
    if lora:
        rank, alpha = payload.get('lora_rank', 16), payload.get('lora_alpha', 32)
        dropout = payload.get('lora_dropout', 0.05)
        if type(rank) is not int or rank < 1:
            raise ValueError(tr("msg.lora.rank.must.be.a.positive.integer"))
        if type(alpha) is not int or alpha < 1:
            raise ValueError(tr("msg.lora.alpha.must.be.a.positive.integer"))
        if type(dropout) not in (int, float) or not math.isfinite(dropout) or not 0 <= dropout <= 1:
            raise ValueError(tr("msg.lora.dropout.must.be.between.0.and.1"))
        lora_options = {'r': rank, 'lora_alpha': alpha, 'lora_dropout': dropout,
                        'target_modules': ['q_proj', 'k_proj', 'v_proj', 'o_proj']}

    if workflow in {"sft", "rlhf"}:
        datasets["sft"] = _dataset_ref(payload, "sft", "HuggingFaceH4/ultrachat_200k", "train_sft")
        sft_training = dict(common)
        sft_training["max_length"] = int(payload.get("max_length", 512))
        if lora:
            sft_training["lora"] = lora_options
            sft_training["merge_lora"] = True
        stages.append({"id": "sft", "method": "sft", "backend": "trl", "model": "base", "dataset": "sft", "training": sft_training})

    if workflow == "dpo":
        datasets["preference"] = _dataset_ref(payload, "preference", "HuggingFaceH4/ultrafeedback_binarized", "train_prefs")
        dpo_training = dict(common)
        dpo_training.update({"beta": float(payload.get("beta", 0.1)), "max_length": int(payload.get("max_length", 512)), "max_prompt_length": int(payload.get("max_prompt_length", 256))})
        if lora:
            dpo_training.update({"lora": lora_options, "adapter_disabled": True, "merge_lora": True})
        stages.append({"id": "dpo", "method": "dpo", "backend": "trl", "model": "policy", "dataset": "preference", "training": dpo_training})

    if workflow == "rlhf":
        datasets["preference"] = _dataset_ref(payload, "preference", "HuggingFaceH4/ultrafeedback_binarized", "train_prefs")
        datasets["prompts"] = _dataset_ref(payload, "prompts", "HuggingFaceH4/ultrachat_200k", "train_gen")
        reward_training = dict(common)
        reward_training["max_length"] = int(payload.get("max_length", 512))
        if lora:
            reward_training.update({"lora": {**lora_options, "modules_to_save": ["score"]}, "merge_lora": True})
        ppo_training = {
            "total_episodes": max(1, int(payload.get("ppo_episodes", 1))),
            "per_device_train_batch_size": 1,
            "response_length": int(payload.get("response_length", 64)),
            "local_rollout_forward_batch_size": 1,
            "num_mini_batches": max(1, int(payload.get("ppo_minibatches", 1))),
            "num_ppo_epochs": max(1, int(payload.get("ppo_epochs", 1))),
            "kl_coef": float(payload.get("ppo_kl", 0.05)),
            "gamma": float(payload.get("ppo_gamma", 1.0)),
            "lam": float(payload.get("ppo_lam", 0.95)),
            "vf_coef": float(payload.get("ppo_vf", 0.1)),
            "cliprange": float(payload.get("ppo_clip", 0.2)),
            "logging_steps": 1,
            "save_strategy": "no",
            "report_to": [],
        }
        if lora:
            ppo_training.update({"lora": lora_options, "adapter_disabled": True, "merge_lora": True})
        stages.extend([
            {"id": "reward_model", "method": "reward_model", "backend": "trl", "model": "sft", "dataset": "preference", "training": reward_training},
            {"id": "ppo", "method": "ppo", "backend": "trl", "policy": "sft", "reward_model": "reward_model", "dataset": "prompts", "training": ppo_training},
        ])

    from alignment_toolkit.output_paths import local_model_directory
    models_root = (PROJECT_ROOT.parent if (PROJECT_ROOT.parent / 'hub').is_dir() else PROJECT_ROOT) / 'models'
    model_dir = local_model_directory(model, PROJECT_ROOT, models_root)
    if model['source'] == 'local':
        model['id'] = str(model_dir)
    else:
        model['local_dir'] = str(model_dir)
    auto = payload.get('output_auto', not bool(payload.get('output_root')))
    if not isinstance(auto, bool):
        raise ValueError(tr("msg.output.auto.must.be.a.boolean"))
    if auto:
        output_dir = model_dir / 'aligned' / workflow
    else:
        requested = str(payload.get('output_root') or '').strip()
        if not requested:
            raise ValueError(tr("msg.enter.an.output.directory"))
        output_dir = (PROJECT_ROOT / Path(requested).expanduser()).resolve()
        if output_dir == model_dir or output_dir in model_dir.parents:
            raise ValueError(tr("msg.the.output.directory.cannot.overwrite.the.base.model.or.its.paren"))
    for stage in stages:
        stage['training']['overwrite_output_dir'] = True
        stage['training']['output_dir'] = str(output_dir / stage['id'] if len(stages) > 1 else output_dir)
    final_stage = stages[-1]['id']
    return {
        "version": 2,
        "experiment": {"name": f"console_{job_id}"},
        "models": {"base": model, **({"policy": model, "reference": model} if workflow == "dpo" else {})},
        "datasets": datasets,
        "pipeline": {"name": output_dir.name, "stages": stages},
        "evaluation": {"profile": "console", "model": {"path": stages[-1]["training"]["output_dir"]}, "suites": []},
        "output": {"root": str(output_dir.parent)},
    }


def source_files() -> dict[str, Path]:
    package = PROJECT_ROOT / "src/alignment_toolkit"
    paths = [
        PROJECT_ROOT / "README.md",
        PROJECT_ROOT / "pyproject.toml",
        PROJECT_ROOT / "environment.yml",
        PROJECT_ROOT / "setup.sh",
        *package.glob("*.py"),
        *PROJECT_ROOT.glob("configs/**/*.yaml"),
    ]
    return {path.relative_to(PROJECT_ROOT).as_posix(): path for path in paths if path.is_file()}


def build_catalog() -> dict:
    import yaml
    import alignment_toolkit as alignment

    files = source_files()
    readme = files["README.md"].read_text(encoding="utf-8")
    blocks = [
        {"language": language, "code": text.rstrip()}
        for language, text in re.findall(r"```(\w+)\n(.*?)```", readme, re.S)
    ]
    configs = {
        key: {"text": path.read_text(encoding="utf-8"), "data": yaml.safe_load(path.read_text(encoding="utf-8"))}
        for key, path in files.items()
        if key.endswith(".yaml")
    }
    examples = {
        path.stem.removeprefix("alignment_"): path.read_text(encoding="utf-8")
        for path in (DOCS_ROOT / "examples").glob("alignment_*.py")
    }
    return {
        "alignment": {
            "name": "alignment",
            "version": alignment.__version__,
            "root": PROJECT_ROOT.name,
            "readme": readme,
            "blocks": blocks,
            "configs": configs,
            "methods": [asdict(alignment.METHODS.get(key)) for key in alignment.METHODS.names()],
            "backends": [
                {"name": key, "methods": sorted(alignment.BACKENDS.get(key).methods)}
                for key in alignment.BACKENDS.names()
            ],
            "sources": sorted(files),
            "extensions": examples,
        }
    }


def list_gpus() -> list[dict]:
    command = [
        "nvidia-smi",
        "--query-gpu=index,name,memory.total,memory.used,memory.free,utilization.gpu",
        "--format=csv,noheader,nounits",
    ]
    try:
        output = subprocess.check_output(command, text=True, stderr=subprocess.STDOUT, timeout=5)
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return []
    gpus = []
    for line in output.strip().splitlines():
        fields = [item.strip() for item in line.split(",")]
        if len(fields) != 6:
            continue
        index, name, total, used, free, utilization = fields
        gpus.append({"index": int(index), "name": name, "memory_total_mb": int(total), "memory_used_mb": int(used), "memory_free_mb": int(free), "utilization_gpu": int(utilization)})
    return gpus
class Handler(BaseHTTPRequestHandler):
    def send_content(self, body, content_type, status=200):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            # connect-src 放行官网版本代理、GitHub raw 与 jsdelivr：update.js 检查最新版本用。
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; "
            "connect-src 'self' https://trustllm.trustaid.net https://raw.githubusercontent.com https://cdn.jsdelivr.net; "
            "base-uri 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):  # noqa: N802
        with request_context(request_lang(urlsplit(self.path).query, self.headers)):
            self._get()

    def _get(self):
        parsed = urlsplit(self.path)
        try:
            if parsed.path == "/api/docs":
                self.send_content(json.dumps(build_catalog(), ensure_ascii=False), "application/json; charset=utf-8")
                return
            if parsed.path == "/api/source":
                params = parse_qs(parsed.query)
                path = source_files().get(params.get("file", [""])[0])
                if path is None:
                    raise ValueError("Unknown source")
                self.send_content(path.read_text(encoding="utf-8"), "text/plain; charset=utf-8")
                return
            if parsed.path == "/api/health":
                import alignment_toolkit as alignment

                model = hub_model()
                source = "local" if model and (model.startswith(("/", "~", ".")) or Path(model).is_dir()) else "huggingface"
                self.send_content(json.dumps({"status": "ok", "version": alignment.__version__,
                                               "languages": ["zh", "en"], "default_lang": env_lang(),
                                               "training_python": TRAINING_PYTHON,
                                               "hf_endpoint": os.environ.get("HF_ENDPOINT", "https://hf-mirror.com"),
                                               "hub_model": model, "hub_model_source": source,
                                               "hub_models": local_model_options(model)}, ensure_ascii=False), "application/json")
                return
            if parsed.path == "/api/gpus":
                self.send_content(json.dumps(list_gpus(), ensure_ascii=False), "application/json; charset=utf-8")
                return
            if parsed.path == "/api/models/local":
                self.send_content(json.dumps(local_model_options(hub_model()), ensure_ascii=False), "application/json; charset=utf-8")
                return
            if parsed.path == "/api/train/status":
                self.send_content(json.dumps(TRAINING.status(), ensure_ascii=False), "application/json; charset=utf-8")
                return
            if parsed.path == "/api/train/logs":
                offset = int(parse_qs(parsed.query).get("offset", [0])[0])
                self.send_content(json.dumps(TRAINING.logs(offset), ensure_ascii=False), "application/json; charset=utf-8")
                return
            allowed = {
                "/": ("console.html", "text/html"),
                "/index.html": ("console.html", "text/html"),
                "/guide": ("index.html", "text/html"),
                "/lang.js": ("lang.js", "text/javascript"),
                "/page-lang.js": ("page-lang.js", "text/javascript"),
                "/lang/zh.js": ("lang/zh.js", "text/javascript"),
                "/lang/en.js": ("lang/en.js", "text/javascript"),
                "/lang/shared.js": ("lang/shared.js", "text/javascript"),
                "/app.js": ("app.js", "text/javascript"),
                "/styles.css": ("styles.css", "text/css"),
                "/console": ("console.html", "text/html"),
                "/console.html": ("console.html", "text/html"),
                "/console.js": ("console.js", "text/javascript"),
                "/console.css": ("console.css", "text/css"),
                "/update.js": ("update.js", "text/javascript"),
                "/demo": ("demo.html", "text/html"),
                "/demo.html": ("demo.html", "text/html"),
                "/demo.js": ("demo.js", "text/javascript"),
                "/demo.css": ("demo.css", "text/css"),
            }
            if parsed.path not in allowed:
                raise ValueError(tr("request.not_found"))
            filename, mime = allowed[parsed.path]
            self.send_content((DOCS_ROOT / "static" / filename).read_bytes(), mime + "; charset=utf-8")
        except (ValueError, FileNotFoundError, KeyError):
            self.send_content(tr("request.not_found"), "text/plain; charset=utf-8", 404)
        except Exception:
            import traceback

            traceback.print_exc()
            self.send_content(json.dumps({"error": tr("request.docs_failed")}, ensure_ascii=False), "application/json; charset=utf-8", 500)

    def do_POST(self):  # noqa: N802
        parsed = urlsplit(self.path)
        payload = None
        error = None
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > (4096 if parsed.path == "/api/update" else 1048576):
                raise ValueError("request.body_size")
            payload = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(payload, dict):
                raise ValueError("request.object")
        except (ValueError, json.JSONDecodeError) as exc:
            error = exc
        with request_context(request_lang(parsed.query, self.headers, payload)):
            if error is not None:
                message = tr("request.invalid_json") if isinstance(error, json.JSONDecodeError) else tr(str(error))
                self.send_content(json.dumps({"error": message}), "application/json; charset=utf-8", 400)
                return
            self._post(payload, length)

    def _post(self, payload, length):
        parsed = urlsplit(self.path)
        try:
            if parsed.path == "/api/update":
                if length <= 0 or length > 4096:
                    raise ValueError(tr("msg.the.update.request.body.is.empty.or.too.large"))
                if self.headers.get("X-TrustLLM-Update", "") != "1":
                    self.send_content(json.dumps({"error": tr("msg.start.updates.from.the.toolkit.page")}, ensure_ascii=False), "application/json; charset=utf-8", 403)
                    return
                if not _loopback_origin_ok(self.headers.get("Origin", "")):
                    self.send_content(json.dumps({"error": tr("msg.cross.site.update.requests.are.not.accepted")}, ensure_ascii=False), "application/json; charset=utf-8", 403)
                    return
                if TRAINING.status().get("status") in {"running", "stopping"}:
                    self.send_content(json.dumps({"error": tr("msg.stop.the.training.job.before.updating")}, ensure_ascii=False), "application/json; charset=utf-8", 409)
                    return
                install_id = str(payload.get("install_id") if isinstance(payload, dict) else "")
                result = _run_one_click_update("alignment", install_id)
                if not result.get("ok"):
                    blocked = result.get("error") in {
                        "WORKTREE_DIRTY", "UPDATE_IN_PROGRESS", "WRONG_BRANCH", "WRONG_REMOTE",
                        "NOT_A_GIT_CHECKOUT", "NOT_FAST_FORWARD",
                    }
                    self.send_content(json.dumps(result, ensure_ascii=False), "application/json; charset=utf-8", 409 if blocked else 500)
                    return
                self.send_content(json.dumps({**result, "restart_required": True}, ensure_ascii=False), "application/json; charset=utf-8")
                if result.get("updated"):
                    threading.Thread(target=_schedule_restart, daemon=True).start()
                return
            if parsed.path == "/api/train/paths":
                config = build_training_config(payload, 'preview')
                output_dir = str(Path(config['output']['root']) / config['pipeline']['name'])
                self.send_content(json.dumps({'output_dir': output_dir, 'model_dir': config['models']['base'].get('local_dir', config['models']['base']['id'])}, ensure_ascii=False), 'application/json; charset=utf-8')
                return
            if parsed.path == "/api/train/validate":
                import yaml
                from alignment_toolkit import load_experiment

                config = build_training_config(payload, "validate")
                temp_path = PROJECT_ROOT / ".runs" / "validate.yaml"
                temp_path.parent.mkdir(parents=True, exist_ok=True)
                temp_path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
                spec = load_experiment(temp_path)
                self.send_content(json.dumps({"ok": True, "stages": [stage.stage_id for stage in spec.stages]}, ensure_ascii=False), "application/json; charset=utf-8")
                return
            if parsed.path == "/api/train/start":
                self.send_content(json.dumps(TRAINING.start(payload), ensure_ascii=False), "application/json; charset=utf-8")
                return
            if parsed.path == "/api/train/stop":
                self.send_content(json.dumps(TRAINING.stop(), ensure_ascii=False), "application/json; charset=utf-8")
                return
            raise ValueError(tr("request.not_found"))
        except (ValueError, json.JSONDecodeError) as exc:
            self.send_content(json.dumps({"error": str(exc)}, ensure_ascii=False), "application/json; charset=utf-8", 400)
        except Exception as exc:
            import traceback

            traceback.print_exc()
            self.send_content(json.dumps({"error": str(exc)}, ensure_ascii=False), "application/json; charset=utf-8", 500)


def main():
    parser = argparse.ArgumentParser(description="Alignment Toolkit training console")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8768)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Alignment training console: http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
