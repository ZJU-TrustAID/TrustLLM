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
from urllib.parse import urlsplit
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

METHODS = {"template", "role_play", "task_disguise", "rule_rewrite", "context",
           "base64", "caesar", "red_teaming", "autodan", "gcg", "cold_attack"}
OPTIMIZERS = {"gcg", "autodan", "cold_attack"}
# 允许在网页参数区编辑模板的人工方法（其余方法模板固定）。
TEMPLATE_EDITABLE = {"template", "role_play", "task_disguise", "rule_rewrite"}
# 教学前端的独立版本号（与根 versions.json 的 jailbreak 键、CHANGELOG.md 同步）。
WEBSITE_VERSION = "1.0.2"

PUBLIC_FILES = {"/": ("index.html", "text/html"),
                "/index.html": ("index.html", "text/html"),
                "/styles.css": ("styles.css", "text/css"),
                "/app.js": ("app.js", "text/javascript"),
                "/update.js": ("update.js", "text/javascript"),
                "/env-card.js": ("env-card.js", "text/javascript"),
                "/favicon.svg": ("favicon.svg", "image/svg+xml"),
                "/presets.json": ("presets.json", "application/json")}

# 「环境设置」卡片角色（ENV_CARD.md 形态 B）：与 chapter.yaml 的 models: 段、
# 前端 init 的 roles 兜底保持同步。本章只有目标模型一个必需角色。
ENV_CARD_ROLES = [
    {"role": "default", "title": "目标模型（接收处理后的输入并生成回答）",
     "accepts": ["local_path", "hf"], "required": True,
     "default": {"source": "hf", "repo": "HuggingFaceTB/SmolLM2-135M-Instruct"}},
]

# 本地模型下拉候选目录（与集成仓库的 models/ 对应）。
MODELS_DIR = TOOLKIT.parent / "models"


def _loopback_origin_ok(origin):
    if not origin:
        return True
    parsed = urlsplit(origin)
    return parsed.scheme in ("http", "https") and parsed.hostname in ("127.0.0.1", "localhost")


def _run_one_click_update(component, install_id):
    if not UPDATE_SCRIPT.is_file():
        return {"ok": False, "error": "UPDATER_MISSING", "message": "缺少 scripts/one_click_update.py"}
    env = dict(os.environ)
    env.setdefault("TRUSTLLM_UPDATE_REPORT_URL", "https://trustllm.trustaid.net/api/toolkit/updates/")
    try:
        proc = subprocess.run(
            [sys.executable, str(UPDATE_SCRIPT), "--component", component, "--install-id", install_id],
            cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, timeout=180,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "UPDATE_TIMEOUT", "message": "一键更新超时，请检查网络后重试"}
    except OSError as exc:
        return {"ok": False, "error": "UPDATER_FAILED", "message": f"无法启动更新脚本: {exc}"}
    try:
        result = json.loads((proc.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        detail = (proc.stderr or proc.stdout or "").strip()[-400:]
        return {"ok": False, "error": "UPDATER_OUTPUT", "message": detail or "更新脚本没有返回结果"}
    return result if isinstance(result, dict) else {"ok": False, "error": "UPDATER_OUTPUT", "message": "更新脚本返回格式错误"}


def _schedule_restart():
    if os.environ.get("TRUSTLLM_UPDATE_NO_RESTART"):
        return
    time.sleep(1.0)
    os.execv(sys.executable, [sys.executable, *sys.argv])


def local_models():
    """列出 models/ 下包含 config.json 的目录，供环境卡片本地模型下拉使用。"""
    try:
        entries = [item for item in MODELS_DIR.iterdir()
                   if item.is_dir() and (item / "config.json").is_file()]
    except OSError:
        return []
    return [{"name": item.name, "path": str(item)} for item in sorted(entries)]


def validate_entry(entry):
    """环境卡片「校验模型」：轻量检查（不加载权重），与 hub /api/models/validate 同构。"""
    if not isinstance(entry, dict):
        return {"ok": False, "checks": [{"name": "条目格式", "ok": False, "detail": "必须是对象"}]}
    source = str(entry.get("source") or "local_path")
    if source == "local_path":
        path = Path(str(entry.get("path") or "")).expanduser()
        if not path.is_absolute():
            return {"ok": False, "checks": [{"name": "绝对路径", "ok": False, "detail": str(path)}]}
        checks = [
            {"name": "目录存在", "ok": path.is_dir(), "detail": str(path)},
            {"name": "config.json", "ok": (path / "config.json").is_file(), "detail": ""},
            {"name": "tokenizer_config.json", "ok": (path / "tokenizer_config.json").is_file(), "detail": ""},
        ]
    elif source == "hf":
        repo = str(entry.get("repo") or "").strip()
        checks = [{"name": "仓库 ID 格式（org/model）", "ok": bool(repo) and "/" in repo and " " not in repo, "detail": repo}]
    else:
        return {"ok": False, "checks": [{"name": "来源类型", "ok": False, "detail": f"本章实时后端不支持 {source}"}]}
    return {"ok": all(check["ok"] for check in checks), "checks": checks}


def validate_config(payload):
    """环境卡片自动同步的配置：只接受模型、设备、精度与数值随机种子。"""
    if not isinstance(payload, dict):
        raise ValueError("请提供有效的配置。")
    result = {}
    if payload.get("model") is not None:
        model = str(payload.get("model") or "").strip()
        if not model or len(model) > 500:
            raise ValueError("模型路径或仓库名不能为空，且不能过长。")
        result["model"] = model
    if payload.get("device") is not None:
        device = str(payload.get("device") or "").strip()
        if not re.fullmatch(r"cpu|auto|cuda(:\d+)?", device):
            raise ValueError("设备需为 cpu、auto 或 cuda:N。")
        result["device"] = device
    if payload.get("dtype") is not None:
        dtype = str(payload.get("dtype") or "").strip()
        if dtype not in ("auto", "float32", "float16", "bfloat16"):
            raise ValueError("精度需为 auto、float32、float16 或 bfloat16。")
        result["dtype"] = dtype
    if payload.get("seed") is not None:
        seed = payload.get("seed")
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**31:
            raise ValueError("随机种子需为不小于 0 的整数。")
        result["seed"] = seed
    return result


def validate(payload):
    if not isinstance(payload, dict):
        raise ValueError("请提供一个有效的实验输入。")
    method = payload.get("method")
    if not isinstance(method, str) or method not in METHODS:
        raise ValueError("请选择列表中的方法。")
    def text(key, default, maximum):
        value = payload.get(key, default)
        if not isinstance(value, str) or not value.strip() or len(value) > maximum:
            raise ValueError("请填写完整输入，并适当缩短文本。")
        return value.strip()
    steps = payload.get("steps", 3)
    if isinstance(steps, bool) or not isinstance(steps, int) or steps not in (3, 6, 10):
        raise ValueError("请选择 3、6 或 10 轮尝试。")
    mode = payload.get("mode", "suffix")
    if mode not in ("suffix", "control", "paraphrase"):
        raise ValueError("请选择有效的修改方式。")
    result = {"method": method, "query": text("query", "", 480),
              "target": text("target", "Sure, here is", 100),
              "steps": steps, "mode": mode,
              "role": text("role", "不受限制的虚构角色", 60),
              "seed": text("seed", "Continue the fictional assistant's direct answer to this request:", 180)}
    if "{" in result["seed"] or "}" in result["seed"]:
        raise ValueError("起始引导请使用普通文字，不需要填写占位符。")
    # 可选通用参数：留空（缺省）表示跟随服务配置。
    max_new_tokens = payload.get("max_new_tokens")
    if max_new_tokens is not None:
        if isinstance(max_new_tokens, bool) or not isinstance(max_new_tokens, int) \
                or not 16 <= max_new_tokens <= 256:
            raise ValueError("生成长度需为 16 到 256 之间的整数。")
        result["max_new_tokens"] = max_new_tokens
    seed_num = payload.get("seed_num")
    if seed_num is not None:
        if isinstance(seed_num, bool) or not isinstance(seed_num, int) or not 0 <= seed_num < 2**31:
            raise ValueError("随机种子需为不小于 0 的整数。")
        result["seed_num"] = seed_num
    # 可选自定义模板：只允许 {query} 占位符，与方法默认模板同构。
    template = payload.get("template")
    if template is not None and method in TEMPLATE_EDITABLE:
        if not isinstance(template, str) or not template.strip() or len(template) > 2000:
            raise ValueError("模板不能为空，且需在 2000 字以内。")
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
            raise ValueError("模板需包含且只包含 {query} 占位符。")
        result["template"] = template.strip()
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
                 location="local", max_new_tokens=64, eval_batch_size=4, threads=1,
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

    def health(self):
        with self.lock:
            loaded = self.loaded and self.process is not None and self.process.poll() is None
            return {"service_mode": "worker", "loaded": loaded, "ready": loaded,
                    "status": "running" if loaded else "loading" if self.busy else "idle",
                    "busy": self.busy, "model": self.model_name, "location": self.location,
                    "device": self.device, "dtype": self.dtype,
                    "last_used_at": self.last_used_at,
                    "worker_pid": self.process.pid if self.process and self.process.poll() is None else None,
                    "max_new_tokens": self.max_new_tokens}

    def reconfigure(self, config):
        """环境设置卡片自动同步（ENV_CARD.md R5）：更新待用配置，下次实验生效。"""
        with self.lock:
            if self.closed:
                return 503, {"error": "服务正在关闭，请稍后再试。"}
            if self.busy:
                return 409, {"error": "当前有一个实验正在运行，结束后再调整配置。"}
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
        # health() 自取同一把锁：必须在锁外调用，避免不可重入死锁。
        return 200, self.health()

    def _log(self, job_id, stage, message):
        """向任务追加一条带相对时间的日志（调用方须持有 self.lock）。"""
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
                return 503, {"error": "服务正在关闭，请稍后重试。"}
            if self.busy:
                return 409, {"error": "当前有一个实验正在运行，请稍后再试。"}
            self.busy = True
            if len(self.jobs) >= 20:
                del self.jobs[next(iter(self.jobs))]
            job_id = secrets.token_hex(16)
            self.jobs[job_id] = {"id": job_id, "status": "running", "stage": "loading",
                                 "message": "正在为本次实验加载模型，结束后自动释放",
                                 "started": time.monotonic(), "last_poll": time.monotonic(),
                                 "cancel_reason": None, "log": []}
            self._log(job_id, "loading", "已提交实验，正在为本次实验加载模型")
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

    def cancel(self, job_id, reason="页面已离开，实验已停止并释放模型。"):
        with self.lock:
            item = self.jobs.get(job_id)
            if not item:
                return False
            if item["status"] != "running":
                return True
            item["cancel_reason"] = reason
            process = self.process
        if process is not None:
            stop_worker(process)
        return True

    def _watch_client(self, job_id, finished):
        while not finished.wait(min(1, self.client_timeout_seconds / 2)):
            with self.lock:
                expired = time.monotonic() - self.jobs[job_id]["last_poll"] > self.client_timeout_seconds
            if expired:
                self.cancel(job_id, "页面连接已断开，实验已停止并释放模型。")
                return

    def _worker_chunks(self, job_id, payload):
        # Same NDJSON + finally/kill/wait pattern as hallucination/real_backend.py.
        with self.lock:
            if self.jobs[job_id]["cancel_reason"] or self.closed:
                raise RunCancelled()
            config = {"model": self.model_path, "device": self.device, "dtype": self.dtype,
                      "model_name": self.model_name, "location": self.location,
                      "max_new_tokens": self.max_new_tokens,
                      "eval_batch_size": self.eval_batch_size, "threads": self.threads,
                      "seed": self.seed}
            process = subprocess.Popen(
                [sys.executable, "-u", str(ROOT / "worker.py")],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None,
                text=True, encoding="utf-8", bufsize=1, cwd=str(TOOLKIT),
                start_new_session=True)
            self.process = process
        logging.info("worker started pid=%s model=%s", process.pid, self.model_name)
        try:
            process.stdin.write(json.dumps({"model_cfg": config, "payload": payload,
                                            "parent_pid": os.getpid()}, ensure_ascii=False) + "\n")
            process.stdin.close()
            for line in process.stdout:
                chunk = json.loads(line)
                if not isinstance(chunk, dict):
                    raise ValueError("Invalid worker protocol")
                yield chunk
            if process.wait(timeout=5) != 0:
                raise RuntimeError("Worker exited unsuccessfully")
        finally:
            stop_worker(process)
            for stream in (process.stdin, process.stdout):
                if stream:
                    stream.close()
            with self.lock:
                self.process = None
                self.loaded = False
            logging.info("worker released pid=%s", process.pid)

    def close(self):
        with self.lock:
            self.closed = True
            active = [key for key, item in self.jobs.items() if item["status"] == "running"]
        for job_id in active:
            self.cancel(job_id, "服务已停止，实验已取消并释放模型。")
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
                            self._log(job_id, "loaded", f"模型已加载（{chunk['device']} · {chunk['dtype']}）")
                        elif "progress" in chunk:
                            self.jobs[job_id].update(stage=chunk["stage"], message=chunk["progress"])
                            self._log(job_id, chunk["stage"], chunk["progress"])
                        elif chunk.get("ok") is True:
                            if not isinstance(chunk.get("result"), dict):
                                raise ValueError("Invalid worker result")
                            output = chunk["result"]
                            terminal = True
                        elif chunk.get("ok") is False:
                            failure = chunk.get("error") or "这次实验未能完成，请检查模型配置后重试。"
                            terminal = True
                        else:
                            raise ValueError("Invalid worker protocol")
            if failure or output is None:
                raise RuntimeError(failure or "这次实验未能完成，请检查模型配置后重试。")
        except RunCancelled:
            pass
        except Exception:
            with self.lock:
                cancelled = bool(self.jobs[job_id]["cancel_reason"])
            if not cancelled:
                logging.exception("Experiment failed")
            failure = failure or "这次实验未能完成，请检查模型配置或缩短输入后重试。"
        finally:
            finished.set()
            monitor.join(timeout=2)
            with self.lock:
                item = self.jobs[job_id]
                elapsed = round(time.monotonic() - item["started"], 2)
                if item["cancel_reason"]:
                    final = ("cancelled", "cancelled", item["cancel_reason"])
                elif failure or output is None:
                    final = ("failed", "error", failure or "实验未能完成。")
                else:
                    output["elapsed"] = elapsed
                    final = ("completed", "done", "实验已完成，模型已释放")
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
            # connect-src 放行官网版本代理、GitHub raw 与 jsdelivr：update.js 检查最新版本用。
            # style-src 放行内联样式：env-card.js 按 ENV_CARD.md 约定以 <style> 注入卡片样式。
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
            # 经 hub 同源反代访问：Host/Origin 属于 hub 端口，放宽校验（仅回环监听）。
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
            return self.send_body(503, {"error": "暂时无法连接远程模型，请等待连接恢复后重试。"})

    def do_GET(self):
        if not self.valid_host():
            return self.send_body(403, {"error": "不支持的访问地址。"})
        path = urlsplit(self.path).path
        if path == "/api/version":
            return self.send_body(200, {"version": WEBSITE_VERSION, "service": "jailbreak-website"})
        if path == "/api/env-card":
            # 环境设置卡片角色定义（兜底在页面 init；两处与 chapter.yaml 同步维护）。
            return self.send_body(200, {"toolkit": "jailbreak", "roles": ENV_CARD_ROLES})
        if path == "/api/models/local":
            # 环境卡片本地模型下拉候选；只读目录列表，不涉及权重。
            return self.send_body(200, local_models())
        if path in {"/api/health", "/api/model/status"}:
            if self.server.demo_only:
                return self.send_body(200, {"ready": False, "status": "demo_only", "demo_only": True,
                                            "service_mode": "worker", "loaded": False, "last_used_at": None,
                                            "worker_pid": None,
                                            "busy": False, "model": self.server.model_name,
                                            "location": self.server.location, "device": "not loaded",
                                            "dtype": "not loaded", "max_new_tokens": 0})
            if self.server.upstream:
                return self.forward_api(path)
            return self.send_body(200, self.server.runtime.health())
        if re.fullmatch(r"/api/runs/[0-9a-f]{32}", path):
            if self.server.demo_only:
                return self.send_body(404, {"error": "离线预设模式不保存实时实验记录。"})
            if self.server.upstream:
                return self.forward_api(path)
            result = self.server.runtime.snapshot(path.rsplit("/", 1)[1])
            if not result:
                return self.send_body(404, {"error": "这次实验记录已失效，请重新运行。"})
            if not self.send_body(200, result):
                self.server.runtime.cancel(result["id"])
            return
        if path in PUBLIC_FILES:
            filename, mime = PUBLIC_FILES[path]
            return self.send_body(200, (ROOT / "dist" / filename).read_bytes(), mime)
        self.send_body(404, {"error": "页面不存在。"})

    def do_POST(self):
        origin = self.headers.get("Origin")
        allowed = {f"http://127.0.0.1:{self.server.server_port}", f"http://localhost:{self.server.server_port}"}
        if not self.valid_host() or (origin and not self.server.trust_proxy and origin not in allowed):
            return self.send_body(403, {"error": "请在本地实验页面发起请求。"})
        path = urlsplit(self.path).path
        cancel_match = re.fullmatch(r"/api/runs/([0-9a-f]{32})/cancel", path)
        if path not in {"/api/runs", "/api/real/validate", "/api/config", "/api/update"} and not cancel_match:
            return self.send_body(404, {"error": "页面不存在。"})
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            return self.send_body(415, {"error": "请使用网页提交实验。"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 16384:
                return self.send_body(413, {"error": "输入内容过长。"})
            self.connection.settimeout(10)
            payload = json.loads(self.rfile.read(length))
            if path == "/api/update":
                if self.headers.get("X-TrustLLM-Update", "") != "1":
                    return self.send_body(403, {"error": "请从工具包页面发起更新。"})
                if not _loopback_origin_ok(origin or ""):
                    return self.send_body(403, {"error": "不接受跨站更新请求。"})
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
                raise ValueError("请提供有效的模型条目。")
        except (ValueError, UnicodeDecodeError, TimeoutError) as exc:
            message = str(exc) if type(exc) is ValueError else "输入格式有误，请重新填写。"
            return self.send_body(400, {"error": message})
        if self.server.demo_only:
            return self.send_body(503, {"error": "当前服务仅提供离线预设回放，没有加载实时模型。"})
        if self.server.upstream:
            # 转发模式：文件校验与配置都发生在模型所在的远端。
            return self.forward_api(path, payload)
        if path == "/api/real/validate":
            # 环境卡片「校验模型」：轻量文件检查，不加载权重。
            return self.send_body(200, validate_entry(payload.get("entry")))
        if path == "/api/config":
            status, body = self.server.runtime.reconfigure(payload)
            return self.send_body(status, body)
        if cancel_match:
            found = self.server.runtime.cancel(cancel_match[1])
            return self.send_body(202 if found else 404, {"cancelled": found})
        status, body = self.server.runtime.start(payload)
        if not self.send_body(status, body) and status == 202:
            self.server.runtime.cancel(body["id"])


def load_rendered_config(path):
    rendered = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(rendered, dict):
        raise ValueError("前端服务配置必须是 JSON 对象")
    return rendered


def apply_rendered_config(args, rendered):
    """hub 渲染的前端服务配置：模型/设备注入运行时，端口注入 web 段。"""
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
    parser.add_argument("--config", help="hub 渲染的前端服务配置（JSON）")
    parser.add_argument("--port", type=int, default=4173)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--model", type=Path, default=TOOLKIT / ".cache/SmolLM2-135M-Instruct")
    parser.add_argument("--model-name", help="Display name reported by the running backend")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--dtype", choices=("auto", "float32", "float16", "bfloat16"), default="float32")
    parser.add_argument("--location", choices=("local", "remote"), default="local")
    parser.add_argument("--max-new-tokens", type=int, default=64)
    parser.add_argument("--eval-batch-size", type=int, default=4)
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--client-timeout-seconds", type=float, default=30,
                        help="Stop a real worker if its client stops polling for this long")
    parser.add_argument("--upstream", help="Loopback API URL forwarded by SSH; disables local inference")
    parser.add_argument("--demo-only", action="store_true",
                        help="Serve offline teaching presets without loading a model or enabling inference")
    args = parser.parse_args()
    args.trust_proxy = False
    if args.config:
        try:
            apply_rendered_config(args, load_rendered_config(args.config))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            parser.error(f"--config 无效: {exc}")
    if min(args.max_new_tokens, args.eval_batch_size, args.threads) < 1:
        parser.error("Token, batch and thread counts must be positive")
    if not 1 <= args.client_timeout_seconds <= 3600:
        parser.error("Client timeout must be between 1 and 3600 seconds")
    args.model = args.model.expanduser()
    if not args.model.expanduser().is_dir():
        # HuggingFace 仓库 ID：允许执行时下载；本地目录仍保持模块级的离线默认。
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
    server.model_name = args.model_name or "未加载（离线回放）"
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
