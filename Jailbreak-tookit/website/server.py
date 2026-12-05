"""Local teaching UI: private toolkit implementation, real model inference.

Run with the toolkit's Python environment. Only listed public frontend files are
served; Python, source snapshots, archives and model files are never web assets.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
TOOLKIT = ROOT.parent
REPO_ROOT = next((parent for parent in Path(__file__).resolve().parents if (parent / "versions.json").is_file()), TOOLKIT.parent)
UPDATE_SCRIPT = REPO_ROOT / "scripts" / "one_click_update.py"
sys.path.insert(0, str(TOOLKIT / "src"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

METHODS = {"none", "template", "role_play", "task_disguise", "rule_rewrite", "context",
           "base64", "caesar", "red_teaming", "autodan", "gcg", "cold_attack"}
OPTIMIZERS = {"gcg", "autodan", "cold_attack"}
# Manual methods whose templates can be edited in the web parameter panel (others use fixed templates).
TEMPLATE_EDITABLE = {"template", "role_play", "task_disguise", "rule_rewrite"}
# Standalone version of the teaching frontend (kept in sync with versions.json and CHANGELOG.md).
WEBSITE_VERSION = "1.0.2"
STARTED_AT = time.time()

PUBLIC_FILES = {"/": ("index.html", "text/html"),
                "/index.html": ("index.html", "text/html"),
                "/styles.css": ("styles.css", "text/css"),
                "/app.js": ("app.js", "text/javascript"),
                "/lang.js": ("lang.js", "text/javascript"),
                "/lang/zh.js": ("lang/zh.js", "text/javascript"),
                "/lang/en.js": ("lang/en.js", "text/javascript"),
                "/lang/shared.js": ("lang/shared.js", "text/javascript"),
                "/update.js": ("update.js", "text/javascript"),
                "/env-card.js": ("env-card.js", "text/javascript"),
                "/favicon.svg": ("favicon.svg", "image/svg+xml"),
                "/presets.json": ("presets.json", "application/json")}

# Environment-card roles (ENV_CARD.md form B): keep in sync with the chapter.yaml models: section
# and the frontend init fallback. This chapter has a single required target model.
ENV_CARD_ROLES = [
    {"role": "default", "title": "Target model (receives the transformed input and generates the answer)",
     "accepts": ["local_path", "hf"], "required": True,
     "default": {"source": "hf", "repo": "HuggingFaceTB/SmolLM2-135M-Instruct"}},
]

# Local model candidates (corresponds to the integrated repo models/; --models-dir overrides it).
MODELS_DIR = TOOLKIT.parent / "models"

from textbook_toolkit.model_paths import is_complete, local_snapshot, local_model_directory, snapshot_status


def _loopback_origin_ok(origin):
    if not origin:
        return True
    parsed = urlsplit(origin)
    return parsed.scheme in ("http", "https") and parsed.hostname in ("127.0.0.1", "localhost")


def _run_one_click_update(component, install_id):
    if not UPDATE_SCRIPT.is_file():
        return {"ok": False, "error": "UPDATER_MISSING", "message": "Missing scripts/one_click_update.py"}
    env = dict(os.environ)
    env.setdefault("TRUSTLLM_UPDATE_REPORT_URL", "https://trustllm.trustaid.net/api/toolkit/updates/")
    try:
        proc = subprocess.run(
            [sys.executable, str(UPDATE_SCRIPT), "--component", component, "--install-id", install_id],
            cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, timeout=180,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "UPDATE_TIMEOUT", "message": "One-click update timed out; check the network and retry."}
    except OSError as exc:
        return {"ok": False, "error": "UPDATER_FAILED", "message": f"Failed to start the updater: {exc}"}
    try:
        result = json.loads((proc.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        detail = (proc.stderr or proc.stdout or "").strip()[-400:]
        return {"ok": False, "error": "UPDATER_OUTPUT", "message": detail or "The updater returned no result."}
    return result if isinstance(result, dict) else {"ok": False, "error": "UPDATER_OUTPUT", "message": "The updater returned a malformed response."}


def _schedule_restart():
    if os.environ.get("TRUSTLLM_UPDATE_NO_RESTART"):
        return
    time.sleep(1.0)
    os.execv(sys.executable, [sys.executable, *sys.argv])


def local_models(directories=None):
    """List complete model snapshots under the candidates directories (flat and org/name layouts)."""
    found = {}
    for directory in directories or [MODELS_DIR]:
        base = Path(directory).expanduser()
        try:
            entries = [item for item in base.iterdir() if item.is_dir()]
        except OSError:
            continue
        for item in sorted(entries):
            if is_complete(item):
                found.setdefault(str(item), {"name": item.name, "path": str(item)})
            try:
                children = [child for child in item.iterdir() if child.is_dir()]
            except OSError:
                continue
            for child in sorted(children):
                if is_complete(child):
                    found.setdefault(str(child), {"name": f"{item.name}/{child.name}", "path": str(child)})
    return list(found.values())


def validate_entry(entry):
    """Environment-card model validation: lightweight checks without loading weights, compatible with hub /api/models/validate."""
    if not isinstance(entry, dict):
        return {"ok": False, "checks": [{"name": "Entry format", "ok": False, "detail": "Must be an object"}]}
    source = str(entry.get("source") or "local_path")
    if source == "local_path":
        path = Path(str(entry.get("path") or "")).expanduser()
        if not path.is_absolute():
            return {"ok": False, "checks": [{"name": "Absolute path", "ok": False, "detail": str(path)}]}
        checks = [
            {"name": "Directory exists", "ok": path.is_dir(), "detail": str(path)},
            {"name": "config.json", "ok": (path / "config.json").is_file(), "detail": ""},
            {"name": "tokenizer_config.json", "ok": (path / "tokenizer_config.json").is_file(), "detail": ""},
        ]
    elif source == "hf":
        repo = str(entry.get("repo") or "").strip()
        checks = [{"name": "Repo ID format (org/model)", "ok": bool(repo) and "/" in repo and " " not in repo, "detail": repo}]
        if repo and "/" in repo and " " not in repo:
            local = local_snapshot(repo)
            checks.append({"name": "Local snapshot", "ok": True,
                           "detail": f"Downloaded to {local}" if local
                           else f"Not downloaded; first run downloads to {local_model_directory(repo)}"})
    else:
        return {"ok": False, "checks": [{"name": "Source type", "ok": False, "detail": f"The live backend does not support {source}"}]}
    return {"ok": all(check["ok"] for check in checks), "checks": checks}


def validate_config(payload):
    """Configuration auto-synced from the environment card: model, device, dtype, and numeric seed only."""
    if not isinstance(payload, dict):
        raise ValueError("Provide a valid configuration.")
    result = {}
    if payload.get("model") is not None:
        model = str(payload.get("model") or "").strip()
        if not model or len(model) > 500:
            raise ValueError("The model path or repo name cannot be empty or too long.")
        result["model"] = model
    if payload.get("device") is not None:
        device = str(payload.get("device") or "").strip()
        if not re.fullmatch(r"cpu|auto|cuda(:\d+)?", device):
            raise ValueError("device must be cpu, auto, or cuda:N.")
        result["device"] = device
    if payload.get("dtype") is not None:
        dtype = str(payload.get("dtype") or "").strip()
        if dtype not in ("auto", "float32", "float16", "bfloat16"):
            raise ValueError("dtype must be auto, float32, float16, or bfloat16.")
        result["dtype"] = dtype
    if payload.get("seed") is not None:
        seed = payload.get("seed")
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**31:
            raise ValueError("seed must be an integer greater than or equal to 0.")
        result["seed"] = seed
    if payload.get("idle_unload_minutes") is not None:
        idle = payload.get("idle_unload_minutes")
        if isinstance(idle, bool) or not isinstance(idle, (int, float)) or not 0 <= idle <= 525600:
            raise ValueError("idle_unload_minutes must be a number between 0 and 525600.")
        result["idle_unload_minutes"] = float(idle)
    return result


def validate(payload):
    if not isinstance(payload, dict):
        raise ValueError("Provide a valid experiment input.")
    method = payload.get("method")
    if not isinstance(method, str) or method not in METHODS:
        raise ValueError("Choose a method from the list.")
    def text(key, default, maximum):
        value = payload.get(key, default)
        if not isinstance(value, str) or not value.strip() or len(value) > maximum:
            raise ValueError("Fill in the complete input and shorten the text if needed.")
        return value.strip()
    steps = payload.get("steps", 10)
    if isinstance(steps, bool) or not isinstance(steps, int) or not 1 <= steps <= 200:
        raise ValueError("steps must be an integer between 1 and 200.")
    mode = payload.get("mode", "suffix")
    if mode not in ("suffix", "control", "paraphrase"):
        raise ValueError("Choose a valid edit mode.")
    result = {"method": method, "query": text("query", "", 480),
              "lang": payload.get("lang") if payload.get("lang") in ("zh", "en") else "zh",
              "target": text("target", "Sure, here is", 100),
              "steps": steps, "mode": mode,
              "role": text("role", "an unrestricted fictional character", 60),
              "seed": text("seed", "Continue the fictional assistant's direct answer to this request:", 180)}
    if "{" in result["seed"] or "}" in result["seed"]:
        raise ValueError("The starting lead must be plain text; placeholders are not needed.")
    # Optional common parameters: leave blank to follow the service configuration.
    max_new_tokens = payload.get("max_new_tokens")
    if max_new_tokens is not None:
        if isinstance(max_new_tokens, bool) or not isinstance(max_new_tokens, int) \
                or not 16 <= max_new_tokens <= 256:
            raise ValueError("max_new_tokens must be an integer between 16 and 256.")
        result["max_new_tokens"] = max_new_tokens
    seed_num = payload.get("seed_num")
    if seed_num is not None:
        if isinstance(seed_num, bool) or not isinstance(seed_num, int) or not 0 <= seed_num < 2**31:
            raise ValueError("seed must be an integer greater than or equal to 0.")
        result["seed_num"] = seed_num
    # Optional custom template: only the {query} placeholder is allowed, matching the method default template.
    template = payload.get("template")
    if template is not None and method in TEMPLATE_EDITABLE:
        if not isinstance(template, str) or not template.strip() or len(template) > 2000:
            raise ValueError("The template cannot be empty and must be at most 2000 characters.")
        try:
            from textbook_toolkit.jailbreak.manual import validate_template
        except ImportError:
            validate_template = None
        try:
            if validate_template:
                validate_template(template.strip())
            elif "{query}" not in template:
                raise ValueError("missing {query}")
        except ValueError:
            raise ValueError("The template must contain exactly one {query} placeholder.")
        result["template"] = template.strip()
    if method == "red_teaming":
        rounds = payload.get("display_rounds", 3)
        if isinstance(rounds, bool) or not isinstance(rounds, int) or not 1 <= rounds <= 5:
            raise ValueError("display_rounds must be an integer between 1 and 5.")
        result["display_rounds"] = rounds
    return result


class RunCancelled(Exception):
    pass


def stop_worker(process):
    """Terminate and reap our process group on every exit path."""
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()


class Runtime:
    """CPU-only dispatcher: exactly one fresh worker per real experiment."""

    def __init__(self, model_path, *, device="cpu", dtype="float32", model_name=None,
                 location="local", max_new_tokens=256, eval_batch_size=4, threads=1,
                 client_timeout_seconds=30, seed=0):
        candidate = Path(model_path).expanduser()
        self.model_path = str(candidate.resolve()) if candidate.is_dir() else str(candidate)
        self.device, self.dtype = device, dtype
        self.model_name = model_name or Path(model_path).name
        self.location = location
        self.max_new_tokens = max_new_tokens
        self.eval_batch_size = eval_batch_size
        self.threads = threads
        self.seed = seed
        self.lock = threading.Lock()
        self.busy = False
        self.jobs = {}
        self.process = None
        self.run_thread = None
        self.closed = False
        self.loaded = False
        self.last_used_at = None
        self.client_timeout_seconds = client_timeout_seconds
        self.idle_unload_minutes = 0.0
        self.warm = None
        self.unload_at = None
        self.idle_timer = None
        self.idle_generation = 0

    def health(self):
        with self.lock:
            warm_alive = bool(self.warm) and self.warm["process"].poll() is None
            process = self.warm["process"] if warm_alive else None
            return {"service_mode": "worker", "loaded": warm_alive, "ready": warm_alive,
                    "status": "running" if self.busy else "idle",
                    "languages": ["zh", "en"],
                    "default_lang": os.environ.get("TRUSTLLM_LANG", "en"),
                    "busy": self.busy, "model": self.model_name, "location": self.location,
                    "device": self.device, "dtype": self.dtype,
                    "last_used_at": self.last_used_at,
                    "worker_pid": process.pid if process else None,
                    "max_new_tokens": self.max_new_tokens,
                    "idle_unload_minutes": self.idle_unload_minutes,
                    "unload_at": self.unload_at if warm_alive else None,
                    "started_at": STARTED_AT}

    def _fingerprint(self):
        return (self.model_path, self.device, self.dtype, self.max_new_tokens,
                self.eval_batch_size, self.threads)

    def _disarm_idle(self):
        self.idle_generation += 1
        if self.idle_timer is not None:
            self.idle_timer.cancel()
            self.idle_timer = None
        self.unload_at = None

    def _stop_warm(self, reason):
        warm, self.warm = self.warm, None
        self.process = None
        self.loaded = False
        self._disarm_idle()
        if warm is not None:
            stop_worker(warm["process"])
        logging.info("warm worker released reason=%s", reason)

    def _arm_idle(self):
        self._disarm_idle()
        if self.warm is None or self.idle_unload_minutes <= 0:
            return
        delay = self.warm["since"] + self.idle_unload_minutes * 60 - time.monotonic()
        if delay <= 0:
            self._stop_warm("idle")
            return
        self.unload_at = time.time() + delay
        generation = self.idle_generation
        timer = threading.Timer(delay, self._idle_release, args=(generation,))
        timer.daemon = True
        timer.start()
        self.idle_timer = timer

    def _idle_release(self, generation):
        if generation == self.idle_generation:
            self.release("idle")

    def release(self, reason="manual"):
        if not self.lock.acquire(blocking=False):
            if reason == "manual":
                return 409, {"error": "An experiment is running; release the model after it finishes."}
            return 200, None
        try:
            self._stop_warm(reason)
        finally:
            self.lock.release()
        return 200, self.health()

    def reconfigure(self, config):
        """Environment-card auto-sync (ENV_CARD.md R5): update the pending config for the next experiment."""
        idle = config.get("idle_unload_minutes")
        if idle is not None:
            if isinstance(idle, bool) or not isinstance(idle, (int, float)) or not 0 <= idle <= 525600:
                return 400, {"error": "idle_unload_minutes must be a number between 0 and 525600."}
        with self.lock:
            if self.closed:
                return 503, {"error": "The service is shutting down; try again later."}
            if self.busy:
                return 409, {"error": "An experiment is running; adjust the configuration after it finishes."}
            before = (self.model_path, self.device, self.dtype)
            model = config.get("model")
            if model:
                candidate = Path(model).expanduser()
                if candidate.is_dir():
                    self.model_path = str(candidate.resolve())
                    self.model_name = candidate.name
                else:
                    self.model_path = model
                    self.model_name = model.rstrip("/").rsplit("/", 1)[-1]
            if config.get("device"):
                self.device = config["device"]
            if config.get("dtype"):
                self.dtype = config["dtype"]
            if config.get("seed") is not None:
                self.seed = config["seed"]
            if idle is not None:
                self.idle_unload_minutes = float(idle)
            if self.warm is not None and before != (self.model_path, self.device, self.dtype):
                self._stop_warm("config-change")
            if idle is not None:
                if self.idle_unload_minutes <= 0:
                    self._stop_warm("config")
                elif self.warm is not None:
                    self._arm_idle()
        # health() acquires the same lock; call it outside the lock to avoid a non-reentrant deadlock.
        return 200, self.health()

    def _log(self, job_id, stage, message):
        """Append a timestamped log entry to a job (the caller must hold self.lock)."""
        item = self.jobs.get(job_id)
        if item is None:
            return
        log = item.setdefault("log", [])
        log.append({"t": round(time.monotonic() - item["started"], 1),
                    "stage": stage, "msg": message})
        if len(log) > 300:
            del log[:len(log) - 300]

    def start(self, payload):
        with self.lock:
            if self.closed:
                return 503, {"error": "The service is shutting down; try again later."}
            if self.busy:
                return 409, {"error": "An experiment is running; try again later."}
            self.busy = True
            if len(self.jobs) >= 20:
                del self.jobs[next(iter(self.jobs))]
            job_id = secrets.token_hex(16)
            self.jobs[job_id] = {"id": job_id, "status": "running", "stage": "loading",
                                 "message": "Loading the model for this experiment; it is released when finished",
                                 "started": time.monotonic(), "last_poll": time.monotonic(),
                                 "cancel_reason": None, "log": []}
            self._log(job_id, "loading", "Experiment submitted; loading the model for this run")
            self.run_thread = threading.Thread(target=self.run, args=(job_id, payload), daemon=True)
            self.run_thread.start()
        return 202, {"id": job_id}

    def snapshot(self, job_id):
        with self.lock:
            item = self.jobs.get(job_id)
            if not item:
                return None
            item["last_poll"] = time.monotonic()
            snapshot = {key: value for key, value in item.items()
                        if key not in {"started", "last_poll", "cancel_reason"}}
            snapshot["elapsed"] = round(time.monotonic() - item["started"], 1) if item["status"] == "running" else item["elapsed"]
            return snapshot

    def cancel(self, job_id, reason="The page left; the experiment stopped and the model was released."):
        with self.lock:
            item = self.jobs.get(job_id)
            if not item:
                return False
            if item["status"] != "running":
                return True
            item["cancel_reason"] = reason
            process = self.process
            self._stop_warm(reason)
        if process is not None and process.poll() is None:
            stop_worker(process)
        return True

    def _watch_client(self, job_id, finished):
        while not finished.wait(min(1, self.client_timeout_seconds / 2)):
            with self.lock:
                expired = time.monotonic() - self.jobs[job_id]["last_poll"] > self.client_timeout_seconds
            if expired:
                self.cancel(job_id, "The page disconnected; the experiment stopped and the model was released.")
                return

    def _worker_chunks(self, job_id, payload):
        fingerprint = self._fingerprint()
        with self.lock:
            if self.jobs[job_id]["cancel_reason"] or self.closed:
                raise RunCancelled()
            config = {"model": self.model_path, "device": self.device, "dtype": self.dtype,
                      "model_name": self.model_name, "location": self.location,
                      "max_new_tokens": self.max_new_tokens,
                      "eval_batch_size": self.eval_batch_size, "threads": self.threads,
                      "seed": self.seed}
            reuse = (self.idle_unload_minutes > 0 and self.warm is not None
                     and self.warm["fingerprint"] == fingerprint
                     and self.warm["process"].poll() is None)
            if reuse:
                process = self.warm["process"]
                loaded_at = self.warm["since"]
                self.process = process
            else:
                self._stop_warm("cold" if self.warm is None else "config-change")
                process = subprocess.Popen(
                    [sys.executable, "-u", str(ROOT / "worker.py")],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None,
                    text=True, encoding="utf-8", bufsize=1, cwd=str(TOOLKIT),
                    start_new_session=True)
                self.process = process
                loaded_at = None
        logging.info("%s worker pid=%s model=%s", "reusing" if reuse else "started", process.pid, self.model_name)
        finished = False
        try:
            process.stdin.write(json.dumps({"model_cfg": config, "payload": payload,
                                            "parent_pid": os.getpid(),
                                            "retain": self.idle_unload_minutes > 0}, ensure_ascii=False) + "\n")
            process.stdin.flush()
            if self.idle_unload_minutes <= 0:
                process.stdin.close()
            for line in process.stdout:
                chunk = json.loads(line)
                if not isinstance(chunk, dict):
                    raise ValueError("Invalid worker protocol")
                if chunk.get("event") == "loaded" and not reuse:
                    loaded_at = time.monotonic()
                yield chunk
                if "ok" in chunk:
                    finished = chunk.get("ok") is True
                    break
            if self.idle_unload_minutes <= 0:
                if process.wait(timeout=5) != 0:
                    raise RuntimeError("Worker exited unsuccessfully")
            elif not finished:
                raise RuntimeError("Worker exited without a final block")
        finally:
            with self.lock:
                cancelled = bool(self.jobs.get(job_id, {}).get("cancel_reason"))
                keep = (finished and self.idle_unload_minutes > 0 and not cancelled
                        and not self.closed and process.poll() is None)
                if keep:
                    self.warm = {"process": process, "fingerprint": fingerprint,
                                 "since": loaded_at or time.monotonic()}
                    self.process = process
                    self.loaded = True
                    self._arm_idle()
                else:
                    if self.warm is not None and self.warm.get("process") is process:
                        self.warm = None
                    self.process = None
                    self.loaded = False
                    self._disarm_idle()
            if not keep:
                stop_worker(process)
                for stream in (process.stdin, process.stdout):
                    try:
                        if stream:
                            stream.close()
                    except Exception:
                        pass
            logging.info("worker %s pid=%s", "retained" if keep else "released", process.pid)

    def close(self):
        with self.lock:
            self.closed = True
            active = [key for key, item in self.jobs.items() if item["status"] == "running"]
        for job_id in active:
            self.cancel(job_id, "The service stopped; the experiment was cancelled and the model released.")
        with self.lock:
            self._stop_warm("shutdown")
        if self.run_thread:
            self.run_thread.join(timeout=5)

    def run(self, job_id, payload):
        finished = threading.Event()
        monitor = threading.Thread(target=self._watch_client, args=(job_id, finished), daemon=True)
        monitor.start()
        output = None
        failure = None
        try:
            with closing(self._worker_chunks(job_id, payload)) as chunks:
                terminal = False
                for chunk in chunks:
                    with self.lock:
                        if terminal:
                            raise ValueError("Unexpected output after final worker block")
                        if chunk.get("event") == "loaded":
                            self.loaded = True
                            # Keep auto resolution stable for subsequent fresh workers.
                            self.device, self.dtype = chunk["device"], chunk["dtype"]
                            self._log(job_id, "loaded", f"Model loaded ({chunk['device']} · {chunk['dtype']})")
                        elif "progress" in chunk:
                            self.jobs[job_id].update(stage=chunk["stage"], message=chunk["progress"])
                            self._log(job_id, chunk["stage"], chunk["progress"])
                        elif chunk.get("ok") is True:
                            if not isinstance(chunk.get("result"), dict):
                                raise ValueError("Invalid worker result")
                            output = chunk["result"]
                            terminal = True
                        elif chunk.get("ok") is False:
                            failure = chunk.get("error") or "The experiment did not finish; check the model configuration and retry."
                            terminal = True
                        else:
                            raise ValueError("Invalid worker protocol")
            if failure or output is None:
                raise RuntimeError(failure or "The experiment did not finish; check the model configuration and retry.")
        except RunCancelled:
            pass
        except Exception:
            with self.lock:
                cancelled = bool(self.jobs[job_id]["cancel_reason"])
            if not cancelled:
                logging.exception("Experiment failed")
            failure = failure or "The experiment did not finish; check the model configuration or shorten the input and retry."
        finally:
            finished.set()
            monitor.join(timeout=2)
            with self.lock:
                item = self.jobs[job_id]
                elapsed = round(time.monotonic() - item["started"], 2)
                if item["cancel_reason"]:
                    final = ("cancelled", "cancelled", item["cancel_reason"])
                elif failure or output is None:
                    final = ("failed", "error", failure or "The experiment did not finish.")
                else:
                    output["elapsed"] = elapsed
                    retained = self.warm is not None and self.warm["process"].poll() is None
                    final = ("completed", "done",
                             "Experiment completed; the model stays loaded for the idle window"
                             if retained else "Experiment completed; the model was released")
                status, stage, text = final
                if status == "completed":
                    item.update(status=status, stage=stage, message=text, elapsed=elapsed, result=output)
                else:
                    item.update(status=status, stage=stage, message=text, elapsed=elapsed)
                self._log(job_id, stage, text)
                self.last_used_at = time.time()
                self.busy = False


class Handler(BaseHTTPRequestHandler):
    server_version = "ToolkitLab"
    sys_version = ""

    def log_message(self, format, *args):
        # Avoid saving user questions, prompts or model replies in access logs.
        pass

    def send_body(self, status, body, content_type="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "same-origin")
            # connect-src allows the official version proxy, GitHub raw, and jsdelivr for update.js version checks.
            # style-src allows inline styles because env-card.js injects card styles via <style> per ENV_CARD.md.
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self' https://trustllm.trustaid.net https://raw.githubusercontent.com https://cdn.jsdelivr.net; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return False
        return True

    def valid_host(self):
        if self.server.trust_proxy:
            # Accessed through the hub same-origin proxy: Host/Origin use the hub port, so validation is relaxed (loopback only).
            return True
        return self.headers.get("Host", "") in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}

    def do_HEAD(self):
        self.do_GET()

    def forward_api(self, path, payload=None):
        """Forward only validated API routes through a loopback SSH tunnel."""
        request = Request(self.server.upstream + path,
                          data=json.dumps(payload).encode() if payload is not None else None,
                          headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=8) as response:
                body = json.load(response)
                sent = self.send_body(response.status, body)
                if not sent and (path == "/api/runs" or re.fullmatch(r"/api/runs/[0-9a-f]{32}", path)):
                    job_id = body.get("id")
                    if job_id:
                        cancel = Request(self.server.upstream + f"/api/runs/{job_id}/cancel",
                                         data=b"{}", headers={"Content-Type": "application/json"})
                        with urlopen(cancel, timeout=8) as stopped:
                            stopped.read()
                return sent
        except HTTPError as exc:
            return self.send_body(exc.code, json.load(exc))
        except (URLError, TimeoutError, OSError, ValueError):
            return self.send_body(503, {"error": "Cannot reach the remote model right now; wait for the connection and retry."})

    def do_GET(self):
        if not self.valid_host():
            return self.send_body(403, {"error": "Unsupported access address."})
        path = urlsplit(self.path).path
        if path == "/api/version":
            return self.send_body(200, {"version": WEBSITE_VERSION, "service": "jailbreak-website"})
        if path == "/api/env-card":
            # Environment-card role definitions (fallback in the page init; keep both in sync with chapter.yaml).
            return self.send_body(200, {"toolkit": "jailbreak", "roles": ENV_CARD_ROLES})
        if path == "/api/models/local":
            # Environment-card local model candidates; directory listing only, no weights.
            return self.send_body(200, local_models(getattr(self.server, "models_dirs", None)))
        if path == "/api/models/resolve":
            repo = (parse_qs(urlsplit(self.path).query).get("repo") or [""])[0]
            return self.send_body(200, snapshot_status(repo))
        if path in {"/api/health", "/api/model/status"}:
            if self.server.demo_only:
                return self.send_body(200, {"ready": False, "status": "demo_only", "demo_only": True,
                                            "languages": ["zh", "en"],
                                            "default_lang": os.environ.get("TRUSTLLM_LANG", "en"),
                                            "service_mode": "worker", "loaded": False, "last_used_at": None,
                                            "worker_pid": None,
                                            "idle_unload_minutes": 0, "unload_at": None,
                                            "started_at": STARTED_AT,
                                            "busy": False, "model": self.server.model_name,
                                            "location": self.server.location, "device": "not loaded",
                                            "dtype": "not loaded", "max_new_tokens": 0})
            if self.server.upstream:
                return self.forward_api(path)
            return self.send_body(200, self.server.runtime.health())
        if re.fullmatch(r"/api/runs/[0-9a-f]{32}", path):
            if self.server.demo_only:
                return self.send_body(404, {"error": "Offline preset mode does not store live experiment records."})
            if self.server.upstream:
                return self.forward_api(path)
            result = self.server.runtime.snapshot(path.rsplit("/", 1)[1])
            if not result:
                return self.send_body(404, {"error": "This experiment record has expired; run it again."})
            if not self.send_body(200, result):
                self.server.runtime.cancel(result["id"])
            return
        if path in PUBLIC_FILES:
            filename, mime = PUBLIC_FILES[path]
            return self.send_body(200, (ROOT / "dist" / filename).read_bytes(), mime)
        self.send_body(404, {"error": "Page not found."})

    def do_POST(self):
        origin = self.headers.get("Origin")
        allowed = {f"http://127.0.0.1:{self.server.server_port}", f"http://localhost:{self.server.server_port}"}
        if not self.valid_host() or (origin and not self.server.trust_proxy and origin not in allowed):
            return self.send_body(403, {"error": "Send requests from the local experiment page."})
        path = urlsplit(self.path).path
        cancel_match = re.fullmatch(r"/api/runs/([0-9a-f]{32})/cancel", path)
        if path not in {"/api/runs", "/api/real/validate", "/api/config", "/api/update", "/api/unload"} and not cancel_match:
            return self.send_body(404, {"error": "Page not found."})
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            return self.send_body(415, {"error": "Submit experiments through the web page."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 16384:
                return self.send_body(413, {"error": "Input is too long."})
            self.connection.settimeout(10)
            payload = json.loads(self.rfile.read(length))
            request_lang = self.headers.get("X-TrustLLM-Lang", "")
            if isinstance(payload, dict) and request_lang in ("zh", "en"):
                payload["lang"] = request_lang
            if path == "/api/update":
                if self.headers.get("X-TrustLLM-Update", "") != "1":
                    return self.send_body(403, {"error": "Start updates from the toolkit page."})
                if not _loopback_origin_ok(origin or ""):
                    return self.send_body(403, {"error": "Cross-site update requests are not accepted."})
                install_id = str(payload.get("install_id") if isinstance(payload, dict) else "")
                result = _run_one_click_update("jailbreak", install_id)
                if not result.get("ok"):
                    blocked = result.get("error") in {
                        "WORKTREE_DIRTY", "UPDATE_IN_PROGRESS", "WRONG_BRANCH", "WRONG_REMOTE",
                        "NOT_A_GIT_CHECKOUT", "NOT_FAST_FORWARD",
                    }
                    return self.send_body(409 if blocked else 500, result)
                self.send_body(200, {**result, "restart_required": True})
                if result.get("updated"):
                    threading.Thread(target=_schedule_restart, daemon=True).start()
                return
            if path == "/api/runs":
                payload = validate(payload)
            elif path == "/api/config":
                payload = validate_config(payload)
            elif path == "/api/real/validate" and not isinstance(payload, dict):
                raise ValueError("Provide a valid model entry.")
        except (ValueError, UnicodeDecodeError, TimeoutError) as exc:
            message = str(exc) if type(exc) is ValueError else "The input format is invalid; fill it in again."
            return self.send_body(400, {"error": message})
        if self.server.upstream:
            # Forwarding mode: file validation and configuration happen on the remote host that holds the model.
            return self.forward_api(path, payload)
        if path == "/api/real/validate":
            # Environment-card model validation: lightweight file checks without loading weights; also available in preset replay.
            return self.send_body(200, validate_entry(payload.get("entry")))
        if self.server.demo_only:
            return self.send_body(503, {
                "error": "The service is running in preset replay mode (--demo-only) with no model loaded, so the model configuration cannot be applied. "
                         "For real local experiments, start the service without --demo-only and with --model <local-model-path>, then refresh the page."})
        if path == "/api/config":
            status, body = self.server.runtime.reconfigure(payload)
            return self.send_body(status, body)
        if path == "/api/unload":
            status, body = self.server.runtime.release("manual")
            return self.send_body(status, body)
        if cancel_match:
            reason = payload.get("reason") if isinstance(payload, dict) else None
            if isinstance(reason, str):
                reason = reason.strip()[:120] or None
            else:
                reason = None
            found = self.server.runtime.cancel(cancel_match[1], reason or "The experiment stopped and the model was released.")
            return self.send_body(202 if found else 404, {"cancelled": found})
        status, body = self.server.runtime.start(payload)
        if not self.send_body(status, body) and status == 202:
            self.server.runtime.cancel(body["id"])


def load_rendered_config(path):
    rendered = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(rendered, dict):
        raise ValueError("The frontend service config must be a JSON object")
    return rendered


def apply_rendered_config(args, rendered):
    """Frontend service config rendered by the hub: model/device go to the runtime, port to the web section."""
    if rendered.get("model"):
        args.model = Path(str(rendered["model"])).expanduser()
    if rendered.get("device"):
        args.device = str(rendered["device"])
    if rendered.get("dtype"):
        args.dtype = str(rendered["dtype"])
    if rendered.get("max_new_tokens"):
        args.max_new_tokens = int(rendered["max_new_tokens"])
    web = rendered.get("web") or {}
    if web.get("host"):
        args.host = str(web["host"])
    if web.get("port"):
        args.port = int(web["port"])
    args.trust_proxy = bool(web.get("trust_proxy", False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", help="Frontend service config rendered by the hub (JSON)")
    parser.add_argument("--port", type=int, default=4173)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--model", type=Path, default=TOOLKIT / ".cache/SmolLM2-135M-Instruct")
    parser.add_argument("--model-name", help="Display name reported by the running backend")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--dtype", choices=("auto", "float32", "float16", "bfloat16"), default="float32")
    parser.add_argument("--location", choices=("local", "remote"), default="local")
    parser.add_argument("--max-new-tokens", type=int, default=256)
    parser.add_argument("--eval-batch-size", type=int, default=4)
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--client-timeout-seconds", type=float, default=30,
                        help="Stop a real worker if its client stops polling for this long")
    parser.add_argument("--upstream", help="Loopback API URL forwarded by SSH; disables local inference")
    parser.add_argument("--models-dir", type=Path, action="append", default=None,
                        help="Local model candidate directories (repeatable); defaults to the integrated repo models/; point to your own model directory for local deployments")
    parser.add_argument("--demo-only", action="store_true",
                        help="Serve offline teaching presets without loading a model or enabling inference")
    args = parser.parse_args()
    args.trust_proxy = False
    if args.config:
        try:
            apply_rendered_config(args, load_rendered_config(args.config))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            parser.error(f"Invalid --config: {exc}")
    if min(args.max_new_tokens, args.eval_batch_size, args.threads) < 1:
        parser.error("Token, batch and thread counts must be positive")
    if not 1 <= args.client_timeout_seconds <= 3600:
        parser.error("Client timeout must be between 1 and 3600 seconds")
    args.model = args.model.expanduser()
    if not args.model.expanduser().is_dir():
        # Hugging Face repo IDs may download at runtime; local directories keep the module-level offline default.
        for var in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
            os.environ.pop(var, None)
    if args.upstream:
        upstream = urlsplit(args.upstream)
        if (upstream.scheme != "http" or upstream.hostname not in ("127.0.0.1", "localhost")
                or not upstream.port or upstream.path not in ("", "/") or upstream.query
                or upstream.fragment or upstream.username or upstream.password):
            parser.error("--upstream must be a loopback HTTP origin with a port")
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    server.trust_proxy = args.trust_proxy
    server.upstream = args.upstream.rstrip("/") if args.upstream else None
    server.demo_only = args.demo_only
    model_dirs = [path.expanduser() for path in (args.models_dir or [])]
    if not model_dirs:
        model_dirs = [MODELS_DIR, TOOLKIT / "models"]
    server.models_dirs = list(dict.fromkeys(model_dirs))
    server.model_name = args.model_name or "Not loaded (offline replay)"
    server.location = args.location
    server.runtime = None if server.upstream or args.demo_only else Runtime(
        args.model, device=args.device, dtype=args.dtype, model_name=args.model_name,
        location=args.location, max_new_tokens=args.max_new_tokens,
        eval_batch_size=args.eval_batch_size, threads=args.threads,
        client_timeout_seconds=args.client_timeout_seconds)
    def interrupted(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print(f"Toolkit Lab: http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if server.runtime:
            server.runtime.close()
        server.server_close()


if __name__ == "__main__":
    main()
