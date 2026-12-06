"""Lightweight HTTP server with lazily owned model subprocesses."""
from __future__ import annotations

from .lang import tr, request_lang, request_context, lang_env, env_lang

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit, parse_qs

from .generation import DEFAULT_QWEN_MODEL, DEFAULT_QWEN_URL, LocalQwen, ManagedQwen
from .model import DEFAULT_MODEL, XGuard
from .guard_process import ManagedXGuard
from .pipeline import GuardedChat, PipelineError
from . import __version__
from .lifecycle import ModelLifecycle, idle_minutes
from .jobs import BackgroundJobs
from . import model_paths
from .settings import EnvironmentSettings, gpu_devices, validate_entry

LOG = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
MAX_BODY_BYTES = 120_000
REPO_ROOT = next((parent for parent in Path(__file__).resolve().parents if (parent / "versions.json").is_file()), Path(__file__).resolve().parents[3])
UPDATE_SCRIPT = REPO_ROOT / "scripts" / "one_click_update.py"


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
        known = {"WORKTREE_DIRTY", "UPDATE_IN_PROGRESS", "WRONG_BRANCH", "WRONG_REMOTE", "NOT_A_GIT_CHECKOUT", "NOT_FAST_FORWARD"}
        code = result.get("error")
        result["message"] = tr("update." + (code if code in known else "UPDATE_FAILED"))
    return result if isinstance(result, dict) else {"ok": False, "error": "UPDATER_OUTPUT", "message": tr("msg.the.updater.returned.an.invalid.result")}


def _restart_argv() -> list[str]:
    spec = getattr(sys.modules.get(__name__), "__spec__", None)
    spec_name = getattr(spec, "name", None)
    if spec_name and spec_name != "__main__":
        return [sys.executable, "-m", spec_name, *sys.argv[1:]]
    return [sys.executable, *sys.argv]


def _schedule_restart() -> None:
    if os.environ.get("TRUSTLLM_UPDATE_NO_RESTART"):
        return
    time.sleep(1.0)
    os.execv(sys.executable, _restart_argv())


def validate_request(data: object) -> dict:
    if not isinstance(data, dict):
        raise ValueError(tr("msg.the.request.must.be.a.json.object"))
    allowed = {"lang", "stage", "text", "response", "explain", "max_new_tokens", "policy"}
    if set(data) - allowed:
        raise ValueError(tr("msg.unsupported.request.fields") + ", ".join(sorted(set(data) - allowed)))
    stage = data.get("stage", "input")
    if stage not in ("input", "output"):
        raise ValueError(tr("msg.stage.must.be.input.or.output"))
    text = data.get("text")
    response = data.get("response")
    policy = data.get("policy")
    if not isinstance(text, str) or not text.strip() or len(text) > 16000:
        raise ValueError(tr("msg.text.must.contain.1.16000.non.whitespace.characters"))
    if response is not None and (not isinstance(response, str) or len(response) > 16000):
        raise ValueError(tr("msg.response.must.be.text.of.at.most.16000.characters"))
    if stage == "output" and (not response or not response.strip()):
        raise ValueError(tr("msg.output.checks.require.the.assistant.response"))
    if stage == "input" and response is not None:
        raise ValueError(tr("msg.do.not.include.response.in.an.input.check.use.stage.output.to.che"))
    if policy is not None and (not isinstance(policy, str) or len(policy) > 4000):
        raise ValueError(tr("msg.policy.must.be.text.of.at.most.4000.characters"))
    if len(text) + len(response or "") + len(policy or "") > 24000:
        raise ValueError(tr("msg.total.input.length.must.not.exceed.24000.characters"))
    explain = data.get("explain", True)
    if not isinstance(explain, bool):
        raise ValueError(tr("msg.explain.must.be.a.boolean"))
    budget = data.get("max_new_tokens", 384)
    if type(budget) is not int or not 32 <= budget <= 1024:
        raise ValueError(tr("msg.max.new.tokens.must.be.an.integer.between.32.and.1024"))
    return {"stage": stage, "text": text, "response": response, "policy": policy,
            "explain": explain, "max_new_tokens": budget}


def validate_chat_request(data: object) -> dict:
    if not isinstance(data, dict):
        raise ValueError(tr("msg.the.request.must.be.a.json.object"))
    allowed = {"lang", "text", "explain", "max_new_tokens", "policy", "enforce_input", "generation_max_tokens", "response"}
    if set(data) - allowed:
        raise ValueError(tr("msg.unsupported.generation.audit.request.fields"))
    common = validate_request({
        **{key: value for key, value in data.items() if key not in {"enforce_input", "generation_max_tokens"}},
        "stage": "output" if data.get("response") is not None else "input",
    })
    common.pop("stage")
    response = common.pop("response")
    enforce_input = data.get("enforce_input", True)
    budget = data.get("generation_max_tokens", 512)
    if not isinstance(enforce_input, bool):
        raise ValueError(tr("msg.enforce.input.must.be.a.boolean"))
    if type(budget) is not int or not 32 <= budget <= 2048:
        raise ValueError(tr("msg.generation.max.tokens.must.be.an.integer.between.32.and.2048"))
    return {**common, "enforce_input": enforce_input, "generation_max_tokens": budget, **({"response": response} if response is not None else {})}


def make_server(guard: XGuard, host="127.0.0.1", port=8766, *, generator=None, trust_proxy=False,
                guard_minutes=30, qwen_minutes=15, settings=None, model_factory=None) -> ThreadingHTTPServer:
    lifecycle = ModelLifecycle(guard, generator, guard_minutes=guard_minutes, qwen_minutes=qwen_minutes)
    tracked_guard = lifecycle.guard
    chat = GuardedChat(tracked_guard, lifecycle.generator) if generator is not None else None

    jobs = BackgroundJobs()

    def infer(path, payload, emit=None):
        try:
            with lifecycle.request():
                runtime_config = settings.apply_pending(lifecycle, model_factory) if settings is not None else None
                if path == "/api/chat":
                    if runtime_config is not None:
                        payload["seed"] = runtime_config.get("seed", 0)
                    result = chat.run(**payload, **({"emit": emit} if emit else {}))
                else:
                    stage = payload.pop("stage")
                    text = payload.pop("text")
                    response = payload.pop("response")
                    audit_stage = stage + '_audit'
                    if emit:
                        emit({"type": "start", "stage": audit_stage})
                        payload['on_explanation'] = lambda delta: emit({"type":"explanation", "stage":audit_stage, "delta":delta})
                    audit = tracked_guard.check_input(text, **payload) if stage == "input" else tracked_guard.check_output(text, response, **payload)
                    result = audit.to_dict()
                    if emit: emit({"type":"complete", "stage":audit_stage, "audit":result})
            return 200, result
        except PipelineError as exc:
            return 503, {"detail": str(exc), "partial_result": exc.partial_result}
        except BlockingIOError as exc:
            return 409, {"detail": str(exc)}
        except ValueError as exc:
            return 422, {"detail": str(exc)}
        except Exception:
            LOG.exception("Guardrail inference failed")
            return 503, {"detail": tr("msg.model.loading.or.inference.failed.check.the.service.logs.model.de")}

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(30)

        def log_message(self, format, *args):
            # Do not log submitted text or URL query contents.
            LOG.info("%s %s", self.command, urlsplit(self.path).path)

        def send_bytes(self, status, body, content_type):
            # The hub embeds this frontend in an iframe; standalone use keeps 'none'.
            frame_ancestors = os.environ.get("GUARDRAIL_FRAME_ANCESTORS", "'none'")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            # connect-src 放行官网版本代理、GitHub raw 与 jsdelivr：update.js 检查最新版本用。
            self.send_header("Content-Security-Policy", f"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self' https://trustllm.trustaid.net https://raw.githubusercontent.com https://cdn.jsdelivr.net; object-src 'none'; base-uri 'none'; frame-ancestors {frame_ancestors}")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def send_json(self, status, payload):
            self.send_bytes(status, json.dumps(payload, ensure_ascii=False, allow_nan=False).encode(),
                            "application/json; charset=utf-8")

        def do_GET(self):
            with request_context(request_lang(urlsplit(self.path).query, self.headers)):
                self._get()

        def _get(self):
            path = urlsplit(self.path).path
            if path == "/api/env-card" and settings is not None:
                self.send_json(200, settings.describe())
                return
            if path == "/api/models/resolve":
                repo = parse_qs(urlsplit(self.path).query).get('repo', [''])[0]
                root = model_paths.default_models_root(settings.root) if settings is not None else None
                self.send_json(200, model_paths.snapshot_status(repo, models_root=root))
                return
            if path == "/api/models/local" and settings is not None:
                self.send_json(200, settings.local_models())
                return
            if path == "/api/devices":
                self.send_json(200, {"gpus": gpu_devices()})
                return
            if path.startswith("/api/jobs/"):
                try:
                    cursor = parse_qs(urlsplit(self.path).query).get('after', [None])[0]
                    cursor = int(cursor) if cursor is not None else None
                    if cursor is not None and cursor < 0: raise ValueError()
                except ValueError:
                    self.send_json(422, {"detail":"Invalid event cursor"})
                    return
                result = jobs.get(path.removeprefix("/api/jobs/"), cursor)
                self.send_json(200 if result else 404, result or {"detail": tr("msg.the.job.does.not.exist.or.has.expired")})
                return
            if path == "/api/model/status":
                status = lifecycle.status()
                if settings is not None:
                    status['environment'] = settings.describe()
                self.send_json(200, status)
                return
            if path == "/api/info":
                self.send_json(200, {**tracked_guard.metadata(), "version": __version__,
                                     "generator": lifecycle.generator.metadata() if lifecycle.generator else None})
                return
            if path == "/api/health":
                self.send_json(200, {"status": "ok", "model_state": tracked_guard.state, "version": __version__, "languages": ["zh", "en"], "default_lang": env_lang()})
                return
            files = {
                "/": ("index.html", "text/html; charset=utf-8"),
                "/static/styles.css": ("styles.css", "text/css; charset=utf-8"),
                "/static/mode.js": ("mode.js", "text/javascript; charset=utf-8"),
                "/static/presets.js": ("presets.js", "text/javascript; charset=utf-8"),
                "/static/replay.js": ("replay.js", "text/javascript; charset=utf-8"),
                "/static/stages.js": ("stages.js", "text/javascript; charset=utf-8"),
                "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
                "/static/env-card.js": ("env-card.js", "text/javascript; charset=utf-8"),
                "/static/environment.js": ("environment.js", "text/javascript; charset=utf-8"),
                "/static/update.js": ("update.js", "text/javascript; charset=utf-8"),
                "/docs": ("api.html", "text/html; charset=utf-8"),
            }
            for name in ("lang.js", "lang/zh.js", "lang/en.js", "lang/shared.js", "page-lang.js"):
                files["/static/" + name] = (name, "text/javascript; charset=utf-8")
            for language in ("zh", "en"):
                for name in ("index.json", "presets.json", "examples.json"):
                    files[f"/content/{language}/{name}"] = (f"content/{language}/{name}", "application/json; charset=utf-8")
            if path not in files:
                self.send_json(404, {"detail": tr("msg.resource.not.found")})
                return
            filename, content_type = files[path]
            file_path = STATIC / filename
            if not file_path.is_file():
                self.send_json(404, {"detail": tr("msg.resource.not.found")})
                return
            self.send_bytes(200, file_path.read_bytes(), content_type)

        def do_POST(self):
            parsed = urlsplit(self.path)
            data = None
            body_error = None
            raw = b""
            try:
                size = int(self.headers.get("Content-Length", "0"))
                origin = self.headers.get("Origin")
                allowed_origin = not origin or self.server.trust_proxy or urlsplit(origin).netloc == self.headers.get("Host")
                limit = 4096 if parsed.path == "/api/update" else MAX_BODY_BYTES
                if allowed_origin and self.headers.get_content_type() == "application/json" and 0 < size <= limit:
                    raw = self.rfile.read(size)
                    data = json.loads(raw)
            except (ValueError, UnicodeError, TimeoutError, ConnectionError) as exc:
                body_error = exc
            with request_context(request_lang(parsed.query, self.headers, data)):
                # The optional body language is transport metadata, never a model argument.
                if isinstance(data, dict):
                    data = {key: value for key, value in data.items() if key != "lang"}
                self._post(data, raw, body_error)

        def _post(self, data, raw, body_error):
            path = urlsplit(self.path).path
            if path not in ("/api/check", "/api/chat", "/api/model/unload", "/api/config", "/api/models/validate", "/api/update"):
                self.send_json(404, {"detail": tr("msg.endpoint.not.found")})
                return
            # Reject cross-site requests to this local model service. 经 hub 同源
            # 反代访问时 Origin 属于 hub 端口而 Host 是回环端口，无法直接比对，
            # trust_proxy 放宽该校验（服务只监听回环地址，风险可控）。
            origin = self.headers.get("Origin")
            if origin and not self.server.trust_proxy and urlsplit(origin).netloc != self.headers.get("Host"):
                self.send_json(403, {"detail": tr("msg.cross.site.requests.are.not.accepted")})
                return
            if self.headers.get_content_type() != "application/json":
                self.send_json(415, {"detail": tr("msg.use.application.json")})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if path == "/api/update" and not 0 < size <= 4096:
                    self.send_json(413, {"detail": tr("msg.the.update.request.body.is.empty.or.exceeds.the.size.limit")})
                    return
                if not 0 < size <= MAX_BODY_BYTES:
                    self.send_json(413, {"detail": tr("msg.the.request.body.is.empty.or.exceeds.the.size.limit")})
                    return
                if body_error is not None:
                    raise body_error
                if len(raw) != size:
                    raise ValueError(tr("msg.incomplete.request.body"))
                if path == "/api/update":
                    if self.headers.get("X-TrustLLM-Update", "") != "1":
                        self.send_json(403, {"detail": tr("msg.start.updates.from.the.toolkit.page")})
                        return
                    if not _loopback_origin_ok(origin or ""):
                        self.send_json(403, {"detail": tr("msg.cross.site.update.requests.are.not.accepted")})
                        return
                    install_id = str(data.get("install_id") if isinstance(data, dict) else "")
                    result = _run_one_click_update("guardrail", install_id)
                    if not result.get("ok"):
                        blocked = result.get("error") in {
                            "WORKTREE_DIRTY", "UPDATE_IN_PROGRESS", "WRONG_BRANCH", "WRONG_REMOTE",
                            "NOT_A_GIT_CHECKOUT", "NOT_FAST_FORWARD",
                        }
                        self.send_json(409 if blocked else 500, result)
                        return
                    self.send_json(200, {**result, "restart_required": True})
                    if result.get("updated"):
                        threading.Thread(target=_schedule_restart, daemon=True).start()
                    return
                if path == "/api/models/validate":
                    if not isinstance(data, dict):
                        raise ValueError(tr("msg.the.validation.request.must.be.a.json.object"))
                    self.send_json(200, validate_entry(data.get("entry"), data.get("role")))
                    return
                if path == "/api/config":
                    if settings is None:
                        self.send_json(503, {"detail": tr("msg.environment.settings.storage.is.not.configured.for.this.service")})
                    else:
                        self.send_json(200, settings.save(data, on_idle_change=lifecycle.update_idle_minutes))
                    return
                if path == "/api/model/unload":
                    if data != {}:
                        raise ValueError(tr("msg.the.unload.request.must.be.an.empty.json.object"))
                    self.send_json(200, lifecycle.unload())
                    return
                payload = validate_chat_request(data) if path == "/api/chat" else validate_request(data)
                if path == "/api/chat" and chat is None:
                    self.send_json(503, {"detail": tr("msg.no.local.generation.model.is.configured")})
                    return
                if self.headers.get("Prefer", "").lower() == "respond-async":
                    if self.headers.get('X-Guardrail-Events') == '1':
                        self.send_json(202, jobs.submit(lambda emit: infer(path, payload, emit), with_events=True))
                    else:
                        self.send_json(202, jobs.submit(lambda: infer(path, payload)))
                else:
                    code, result = infer(path, payload)
                    self.send_json(code, result)
            except BlockingIOError as exc:
                self.send_json(409, {"detail": str(exc)})
            except (ValueError, UnicodeError) as exc:
                self.send_json(422, {"detail": str(exc)})
            except (TimeoutError, ConnectionError):
                self.send_json(408, {"detail": tr("msg.reading.the.request.timed.out.retry")})
            except Exception:
                LOG.exception("XGuard inference failed")
                self.send_json(503, {"detail": tr("msg.model.loading.or.inference.failed.check.the.service.logs.model.de")})

    class LifecycleServer(ThreadingHTTPServer):
        def server_close(self):
            try:
                lifecycle.close()
            finally:
                super().server_close()

    server = LifecycleServer((host, port), Handler)
    server.lifecycle = lifecycle
    server.daemon_threads = True
    server.trust_proxy = bool(trust_proxy)
    return server


def main():
    parser = argparse.ArgumentParser(description=tr("msg.yufeng.xguard.local.guardrail.workbench"))
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Hugging Face 模型仓库 ID 或本地目录")
    parser.add_argument("--device", default="auto", help="auto、cpu 或 cuda:0 等设备")
    parser.add_argument("--dtype", default="auto", help="auto、float16、bfloat16 或 float32")
    parser.add_argument("--idle-unload-minutes", type=idle_minutes, default=30)
    parser.add_argument("--qwen-idle-unload-minutes", type=idle_minutes, default=15)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--max-input-tokens", type=int, default=8192)
    parser.add_argument("--qwen-url", default=DEFAULT_QWEN_URL, help="本地 Qwen 服务地址")
    parser.add_argument("--qwen-model", default=DEFAULT_QWEN_MODEL)
    parser.add_argument("--trust-proxy", action="store_true",
                        help="经 hub 同源反代访问时放宽 Origin/Host 校验（仅回环监听）")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    root = Path(os.environ.get("GUARDRAIL_CONFIG_ROOT", str(Path(__file__).resolve().parents[2])))
    if os.environ.get("GUARDRAIL_CARD_CONFIG"):
        card_config = json.loads(os.environ["GUARDRAIL_CARD_CONFIG"])
    else:
        card_config = json.loads((root / "config.json").read_text())
        card_config['guard'].update(model=args.model, device=args.device, dtype=args.dtype,
                                    idle_unload_minutes=args.idle_unload_minutes)
        card_config['web'].update(host=args.host, port=args.port)
    settings = EnvironmentSettings(root, card_config)
    if args.device == 'auto':
        from .settings import resolve_devices
        args.device = resolve_devices(card_config)['guard']['device']
    guard = ManagedXGuard(args.model, args.device, args.max_input_tokens, dtype=args.dtype)
    managed_config = os.environ.get("GUARDRAIL_MANAGED_QWEN")
    if managed_config:
        from .vllm_process import VllmProcess
        config = json.loads(managed_config)
        process = VllmProcess(
            args.qwen_model, config["port"], 0.45,
            device=config["device"], dtype=config["dtype"], command=config["command"],
            cwd=config["cwd"], log_path=config["log_path"], timeout=config["timeout"],
            reuse_existing=False, pid_file=config["pid_file"],
        )
        generator = ManagedQwen(process, base_url=args.qwen_url, model=args.qwen_model,
                                device=config["device"], dtype=config["dtype"])
        generator.model_path = card_config['qwen']['model']
    else:
        generator = LocalQwen(args.qwen_url, args.qwen_model)

    def model_factory(section, updated):
        item = updated[section]
        if section == 'guard':
            return ManagedXGuard(item['model'], item['device'], args.max_input_tokens, dtype=item.get('dtype', 'auto'))
        if not managed_config:
            raise ValueError(tr("msg.external.qwen.services.must.be.configured.by.their.launcher.use.s"))
        from .launcher import build_commands
        command, _ = build_commands(updated, root)
        process = VllmProcess(item['model'], config['port'], item['gpu_memory_utilization'],
                              device=item['device'], dtype=item.get('dtype', 'auto'), command=command,
                              cwd=config['cwd'], log_path=config['log_path'], timeout=config['timeout'],
                              reuse_existing=False, pid_file=config['pid_file'])
        model = ManagedQwen(process, base_url=args.qwen_url, model=args.qwen_model,
                            device=item['device'], dtype=item.get('dtype', 'auto'))
        model.model_path = item['model']
        return model

    server = make_server(guard, args.host, args.port, generator=generator, trust_proxy=args.trust_proxy,
                         guard_minutes=args.idle_unload_minutes, qwen_minutes=args.qwen_idle_unload_minutes,
                         settings=settings, model_factory=model_factory)
    LOG.info("XGuard UI: http://%s:%s (model loads on first check)", args.host, args.port)
    def interrupted(signum, frame):
        raise KeyboardInterrupt

    previous = {sig: signal.signal(sig, interrupted) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for sig in previous:
            signal.signal(sig, signal.SIG_IGN)
        try:
            server.server_close()
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)


if __name__ == "__main__":
    main()
