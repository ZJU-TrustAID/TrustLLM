# ruff: noqa: E402
# Package imports below run after the sys.path setup so the demo works without installation.
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = next((parent for parent in Path(__file__).resolve().parents if (parent / "versions.json").is_file()), ROOT.parent)
UPDATE_SCRIPT = REPO_ROOT / "scripts" / "one_click_update.py"
SRC = ROOT / "src"
STATIC = Path(__file__).resolve().parent / "static"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

# HuggingFace 模型下载默认走镜像（已设置 HF_ENDPOINT 时不覆盖）；要赶在任何 transformers / huggingface_hub 导入之前。
from hallucination import model_paths  # noqa: E402

model_paths.use_default_hf_endpoint()

import catalog as tutorial_catalog
import presets_detection
import presets_mitigation
from lang import LANGUAGES, env_lang, request_lang, tr, use_request_lang
from real_backend import REAL

# 章节前端的独立版本号（与 pyproject.toml、src/hallucination/_version.py、
# 根 versions.json、CHANGELOG.md 同步；见 hallucination/RELEASE.md）。
DEMO_VERSION = "1.0.2"

# 本次服务启动的时刻：页面环境卡片据此识别「章节服务重新启动了」，只在这时重新复制 hub 公共参数
STARTED_AT = time.time()


# 「模型与运行环境」卡片角色定义（规范见仓库根 ENV_CARD.md）。
# 与 ../chapter.yaml（及英文覆盖层 chapter.en.yaml）的 models: 段保持同步；accepts 只保留
# 实时后端支持的来源（api 模型仅批量链路支持，实时工作台不可加载，故不出现）。
# 标题按请求语言取自 messages/（ENGLISH_VERSION.md §3.1）。
def env_card_roles() -> list[dict[str, Any]]:
    return [
        {
            "role": "default",
            "title": tr("envcard.role.default"),
            "accepts": ["local_path", "hf"],
            "required": True,
            "default": {"source": "hf", "repo": "Qwen/Qwen2.5-1.5B-Instruct"},
        },
        {
            "role": "nli",
            "title": tr("envcard.role.nli"),
            "accepts": ["local_path", "hf"],
            "required": False,
            "default": {"source": "hf", "repo": "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli"},
        },
        {
            "role": "embedding",
            "title": tr("envcard.role.embedding"),
            "accepts": ["local_path", "hf"],
            "required": False,
            "default": {"source": "hf", "repo": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"},
        },
    ]


def _check(check_id: str, ok: bool, detail: str = "") -> dict[str, Any]:
    """一条校验项：id 稳定（界面据此查词典），name 按请求语言返回。"""
    return {"id": check_id, "name": tr(f"check.{check_id}"), "ok": bool(ok), "detail": detail}


def local_models() -> list[dict[str, str]]:
    """下拉候选：models/ 下的完整模型，含各章下载的 models/<org>/<name>（显示为 org/name）。"""
    return model_paths.local_models()


def devices() -> dict[str, Any]:
    """Standalone counterpart of the hub's lightweight device inventory."""
    gpus = []
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,name,memory.free,memory.total",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5,
        )
        for line in result.stdout.splitlines():
            index, name, free, total = (part.strip() for part in line.split(","))
            gpus.append({"index": int(index), "name": name,
                         "memory_free_mb": int(free), "memory_total_mb": int(total)})
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return {"gpus": gpus}


def _snapshot_target(repo: str) -> Path | None:
    """仓库 ID 将来下载到的目录 models/<org>/<name>；ID 不合法时返回 None。"""
    try:
        return model_paths.local_model_directory(repo)
    except ValueError:
        return None


def validate_entry(entry: Any) -> dict[str, Any]:
    """轻量校验（不加载权重）：对齐 hub /api/models/validate 的报告结构。"""
    if not isinstance(entry, dict):
        return {"ok": False, "checks": [_check("entry_object", False)]}
    source = str(entry.get("source") or "local_path")
    if source == "local_path":
        path = Path(str(entry.get("path") or "")).expanduser()
        if not path.is_absolute():
            return {"ok": False, "checks": [_check("absolute_path", False, str(path))]}
        checks = [
            _check("dir_exists", path.is_dir(), str(path)),
            _check("config_json", (path / "config.json").is_file()),
            _check("tokenizer_config", (path / "tokenizer_config.json").is_file()),
        ]
    elif source == "hf":
        repo = str(entry.get("repo") or "").strip()
        checks = [_check("repo_format", bool(repo) and "/" in repo and " " not in repo, repo)]
        # 信息项（恒为通过）：models/ 下是否已有完整快照。只查目录、不下载。
        found = model_paths.local_snapshot(repo)
        directory = found or _snapshot_target(repo)
        if directory is not None:
            key = "check.local_snapshot.present" if found else "check.local_snapshot.missing"
            checks.append(_check("local_snapshot", True, tr(key, path=directory)))
    else:
        api = entry.get("api") or {}
        checks = [
            _check("base_url_present", bool(str(api.get("base_url") or "").strip())),
            _check("api_key_env_present", bool(str(api.get("api_key_env") or "").strip())),
            _check("model_present", bool(str(api.get("model") or "").strip())),
        ]
    return {"ok": all(check["ok"] for check in checks), "checks": checks}


def _loopback_origin_ok(origin: str, host: str) -> bool:
    """Allow same-origin and loopback cross-port calls; reject web origins."""
    if not origin:
        return True
    parsed = urlsplit(origin)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    return parsed.hostname in ("127.0.0.1", "localhost") and parsed.netloc != ""


def _run_one_click_update(component: str, install_id: str) -> dict[str, Any]:
    """Run the shared updater outside the HTTP server process."""
    if not UPDATE_SCRIPT.is_file():
        return {"ok": False, "error": "UPDATER_MISSING", "message": tr("error.updater_missing")}
    env = dict(os.environ)
    env.setdefault("TRUSTLLM_UPDATE_REPORT_URL", "https://trustllm.trustaid.net/api/toolkit/updates/")
    try:
        proc = subprocess.run(
            [sys.executable, str(UPDATE_SCRIPT), "--component", component, "--install-id", install_id],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "UPDATE_TIMEOUT", "message": tr("error.update_timeout")}
    except OSError as exc:
        return {"ok": False, "error": "UPDATER_FAILED", "message": tr("error.updater_failed", error=exc)}
    try:
        result = json.loads((proc.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        detail = (proc.stderr or proc.stdout or "").strip()[-400:]
        return {"ok": False, "error": "UPDATER_OUTPUT", "message": detail or tr("error.updater_output")}
    if not isinstance(result, dict):
        return {"ok": False, "error": "UPDATER_OUTPUT", "message": tr("error.updater_format")}
    return result


def _schedule_restart() -> None:
    if os.environ.get("TRUSTLLM_UPDATE_NO_RESTART"):
        return
    time.sleep(1.0)
    os.execv(sys.executable, [sys.executable, *sys.argv])


def handle_method(payload: dict[str, Any]) -> dict[str, Any]:
    """Run one tutorial method on a preset scenario (no model calls).

    场景输入与说明文字按请求语言取自内容包（ENGLISH_VERSION.md §4）。语言由调用方确定：
    HTTP 入口（DemoHandler._begin / _read_json）按「查询参数 > 请求头 > 请求体」解析一次，
    直接调用时由调用方 use_request_lang() 或环境变量 TRUSTLLM_LANG 指定，缺省中文。
    """
    if not isinstance(payload, dict):
        raise ValueError(tr("error.json_object"))
    method = str(payload.get("method", "")).strip()
    scenario = str(payload.get("scenario", "")).strip()
    if not method:
        raise ValueError(tr("error.method_required"))
    tutorial_catalog.resolve(method, scenario)
    if method in presets_mitigation.BUILDERS:
        return presets_mitigation.run_mitigation_method(method, scenario)
    return presets_detection.run_detection_method(method, scenario)


class DemoHandler(BaseHTTPRequestHandler):
    server_version = f"HallucinationDemo/{DEMO_VERSION}"

    def _json(self, status: int, body: Any) -> None:
        encoded = json.dumps(_sanitize_json(body), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(encoded)

    def _begin(self) -> tuple[str, str]:
        """请求入口：路由按去掉查询串的路径匹配（?lang=en 等查询参数不影响匹配），
        并记住本次请求的语言（请求头 / 查询参数），之后的 tr() 据此返回文案。"""
        split = urlsplit(self.path)
        use_request_lang(request_lang(split.query, self.headers))
        return split.path, split.query

    def _read_json(self, query: str) -> dict[str, Any]:
        """读取 JSON 请求体；体里的 lang 字段同样生效（命令行调试用）。"""
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        use_request_lang(request_lang(query, self.headers, payload))
        return payload

    def _stream(self) -> None:
        """NDJSON 流式响应的响应头（HTTP/1.0 连接关闭即结束，无需 chunked）。"""
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _write_line(self, chunk: dict[str, Any]) -> None:
        self.wfile.write(json.dumps(_sanitize_json(chunk), ensure_ascii=False).encode("utf-8") + b"\n")
        self.wfile.flush()

    def _stream_error(self, exc: Exception) -> None:
        self._write_line({"error": f"{type(exc).__name__}: {exc}"})

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-TrustLLM-Update, X-TrustLLM-Lang")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        path, query = self._begin()
        if path == "/api/models/local":
            self._json(HTTPStatus.OK, local_models())
            return
        if path == "/api/models/resolve":
            # 仓库 ID → models/ 下是否已有完整快照（只查目录、不下载）；环境卡片据此提示
            repo = (parse_qs(query).get("repo") or [""])[0]
            self._json(HTTPStatus.OK, model_paths.snapshot_status(repo))
            return
        if path == "/api/devices":
            self._json(HTTPStatus.OK, devices())
            return
        if path == "/api/real/status":
            self._json(HTTPStatus.OK, REAL.status())
            return
        if path == "/api/health":
            # languages / default_lang：独立启动的页面据此确定默认语言（ENGLISH_VERSION.md §3.4）
            self._json(HTTPStatus.OK, {
                "ok": True,
                "service": "hallucination-demo",
                "version": DEMO_VERSION,
                "languages": list(LANGUAGES),
                "default_lang": env_lang(),
                "started_at": STARTED_AT,
            })
            return
        if path == "/api/catalog":
            self._json(HTTPStatus.OK, tutorial_catalog.catalog_payload())
            return
        if path == "/api/env-card":
            self._json(HTTPStatus.OK, {"toolkit": "hallucination", "roles": env_card_roles()})
            return
        relative = "index.html" if path in {"", "/"} else path.removeprefix("/")
        file_path = (STATIC / relative).resolve()
        if STATIC.resolve() not in file_path.parents or not file_path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        content_type = "text/html; charset=utf-8" if file_path.suffix == ".html" else "text/css; charset=utf-8" if file_path.suffix == ".css" else "application/json" if file_path.suffix == ".json" else "application/javascript; charset=utf-8"
        data = file_path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        # 前端迭代频繁：静态资源禁缓存，保证 hub 反代与独立部署都立即拿到最新页面
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _handle_update(self) -> None:
        if self.headers.get("X-TrustLLM-Update", "") != "1":
            self._json(HTTPStatus.FORBIDDEN, {"error": tr("error.update_forbidden")})
            return
        if not _loopback_origin_ok(self.headers.get("Origin", ""), self.headers.get("Host", "")):
            self._json(HTTPStatus.FORBIDDEN, {"error": tr("error.update_cross_site")})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 4096:
                raise ValueError(tr("error.body_too_large"))
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError) as exc:
            self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        install_id = str(payload.get("install_id") if isinstance(payload, dict) else "")
        result = _run_one_click_update("hallucination", install_id)
        if not result.get("ok"):
            status = HTTPStatus.CONFLICT if result.get("error") in {
                "WORKTREE_DIRTY", "UPDATE_IN_PROGRESS", "WRONG_BRANCH", "WRONG_REMOTE",
                "NOT_A_GIT_CHECKOUT", "NOT_FAST_FORWARD",
            } else HTTPStatus.INTERNAL_SERVER_ERROR
            self._json(status, result)
            return
        self._json(HTTPStatus.OK, {**result, "restart_required": True})
        if result.get("updated"):
            threading.Thread(target=_schedule_restart, daemon=True).start()

    def do_POST(self) -> None:  # noqa: N802
        path, query = self._begin()
        if path == "/api/update":
            self._handle_update()
            return
        if path in {"/api/real/fit_iti_stream", "/api/real/sample_stream", "/api/real/generate_stream"}:
            try:
                payload = self._read_json(query)
                if path != "/api/real/fit_iti_stream":
                    prompt = str(payload.get("prompt") or "").strip()
                    if not prompt:
                        raise ValueError(tr("error.prompt_empty"))
                    payload["prompt"] = prompt
            except Exception as exc:
                self._json(HTTPStatus.BAD_REQUEST, {"error": f"{type(exc).__name__}: {exc}"})
                return
            self._stream()
            try:
                if path == "/api/real/fit_iti_stream":
                    # ITI probe 拟合：NDJSON 逐行推送 {"log": …} 进度，最后 {"done": …}。
                    for chunk in REAL.fit_iti_stream(payload):
                        self._write_line(chunk)
                elif path == "/api/real/sample_stream":
                    # 流式抽样：NDJSON 逐行推送 {"sample_index","text"} …，最后 {"done": …}。
                    for chunk in REAL.sample_stream(
                        payload["prompt"],
                        mode="hidden" if payload.get("mode") == "hidden" else "text",
                        n_samples=int(payload.get("n") or 5),
                        max_new_tokens=int(payload.get("max_new_tokens") or (32 if payload.get("mode") == "hidden" else 64)),
                        hidden_state_layer=payload.get("layer", -1),
                    ):
                        self._write_line(chunk)
                else:
                    # 流式生成：NDJSON 逐行推送 token 片段，最后 {"done": …}。
                    for chunk in REAL.generate_stream(
                        payload["prompt"],
                        max_new_tokens=int(payload.get("max_new_tokens") or 128),
                        do_sample=bool(payload.get("do_sample", False)),
                        temperature=float(payload.get("temperature") or 1.0),
                        top_p=float(payload.get("top_p") or 1.0),
                    ):
                        self._write_line(chunk)
            except Exception as exc:
                self._stream_error(exc)
            return
        if path.startswith("/api/real/"):
            try:
                payload = self._read_json(query)
                body = handle_real(path.removeprefix("/api/real/"), payload)
            except Exception as exc:  # Real inference errors stay actionable in the UI.
                self._json(HTTPStatus.BAD_REQUEST, {"error": f"{type(exc).__name__}: {exc}"})
                return
            self._json(HTTPStatus.OK, body)
            return
        if path != "/api/method":
            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return
        try:
            body = handle_method(self._read_json(query))
        except Exception as exc:  # Return actionable errors to the demo UI.
            self._json(HTTPStatus.BAD_REQUEST, {"error": f"{type(exc).__name__}: {exc}"})
            return
        self._json(HTTPStatus.OK, body)

    def log_message(self, format: str, *args: object) -> None:
        print(f"[web-demo] {self.address_string()} - {format % args}")


def _sanitize_json(value: Any) -> Any:
    """NaN/Infinity 不是合法 JSON（浏览器 JSON.parse 会失败），统一换成 None。"""
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return value
    if isinstance(value, list):
        return [_sanitize_json(item) for item in value]
    if isinstance(value, tuple):
        return [_sanitize_json(item) for item in value]
    if isinstance(value, dict):
        return {key: _sanitize_json(item) for key, item in value.items()}
    return value


def _run_or_job(payload: dict[str, Any], action: str, run: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """长耗时接口（load / detect / mitigate）默认同步返回；请求体带 async: true 时转为
    后台任务，立即返回 {"id", "state": "running"}，结果经 api/real/job 轮询获取。"""
    if not payload.get("async"):
        return run()
    return REAL.start_job(action, run)


def handle_real(action: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Real-model endpoints: /api/real/{status,load,unload,generate,sample,detect,mitigate,config}.

    轻服务架构：真实调用（generate/sample/detect/mitigate/fit）各自派发到
    worker 子进程执行，服务进程不持有权重。默认每次调用结束即释放；环境卡片把
    「空闲释放」设为大于 0 后，worker 在两次调用之间保留，空闲到期或 unload 时结束。
    """
    if action == "status":
        return REAL.status()
    if action == "job":
        # 后台任务轮询：state ∈ running / done / error，done 时带 result
        return REAL.job(str(payload.get("id") or ""))
    if action == "stop_fit":
        # 网页「停止运行」= Ctrl+C：杀掉拟合 worker，锁与状态由 _worker_chunks 的 finally 清理
        return {"stopped": REAL.stop_fit()}
    if action == "stop_run":
        # 运行日志框「停止实验」：杀掉在跑的 worker（任意动作）并取消排队中的请求；
        # 锁与状态由 _worker_chunks 的 finally 清理
        return {"stopped": REAL.stop_run()}
    if action == "validate":
        # 卡片「校验模型」：轻量检查（目录/config.json/tokenizer_config.json、repo 格式），不加载权重。
        return validate_entry(payload.get("entry"))
    if action == "config":
        # 环境设置卡片自动同步（无应用按钮）：把主模型/设备/精度/空闲释放与辅助模型来源写入
        # 待用配置，下次真实调用的 worker 即按此执行；此处不做子进程探针——真实的
        # 加载校验在下次调用时自然发生（失败会在该次调用的错误信息里暴露）。
        model = str(payload.get("model") or "").strip()
        if model:
            REAL._pending_model = model
        if payload.get("device"):
            REAL._pending_device = str(payload.get("device"))
        dtype = str(payload.get("dtype") or "auto")
        REAL._pending_dtype = "auto" if dtype == "auto" else dtype
        if payload.get("seed") is not None:
            REAL._pending_seed = int(payload["seed"])
        REAL.configure_aux(
            nli_source=payload.get("nli_source"),
            embedding_source=payload.get("embedding_source"),
            nli_device=payload.get("nli_device"),
            embedding_device=payload.get("embedding_device"),
        )
        REAL.configure(idle_unload_minutes=payload.get("idle_unload_minutes"))
        # 模型 / 设备等改了：空闲中的常驻 worker 已对不上新配置，当即释放
        REAL.discard_stale_warm()
        return REAL.status()
    if action == "unload":
        # 手动释放显存：结束常驻 worker；有实验在跑时报错。没有常驻 worker 时原样返回状态
        return REAL.unload(scope=str(payload.get("scope") or "all"))
    if action == "load":
        # 预检：在 worker 里完整加载一次验证可用性（默认随即释放；空闲释放开启时保留给下一次调用）
        model = str(payload.get("model") or REAL.pending_model or "")
        if not model:
            raise ValueError(tr("error.model_required"))
        return _run_or_job(payload, "load", lambda: REAL.load(
            model,
            device=payload.get("device"),
            dtype=str(payload.get("dtype") or "auto"),
            force=bool(payload.get("force", False)),
        ))
    if action == "generate":
        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise ValueError(tr("error.prompt_empty"))
        return REAL.generate(
            prompt,
            max_new_tokens=int(payload.get("max_new_tokens") or 128),
            do_sample=bool(payload.get("do_sample", False)),
            temperature=float(payload.get("temperature") or 1.0),
            top_p=float(payload.get("top_p") or 1.0),
        )
    if action == "sample":
        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise ValueError(tr("error.prompt_empty"))
        mode = str(payload.get("mode") or "text")
        if mode == "hidden":
            return REAL.sample_hidden(
                prompt,
                n_samples=int(payload.get("n") or 5),
                hidden_state_layer=payload.get("layer", -1),
                max_new_tokens=int(payload.get("max_new_tokens") or 32),
            )
        return {"texts": REAL.sample_texts(
            prompt, int(payload.get("n") or 5),
            max_new_tokens=int(payload.get("max_new_tokens") or 64),
        )}
    if action == "generate_stream":
        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise ValueError(tr("error.prompt_empty"))
        return REAL.generate_stream(
            prompt,
            max_new_tokens=int(payload.get("max_new_tokens") or 128),
            do_sample=bool(payload.get("do_sample", False)),
            temperature=float(payload.get("temperature") or 1.0),
            top_p=float(payload.get("top_p") or 1.0),
        )
    if action == "detect":
        task = str(payload.get("task") or "whitebox")
        method = str(payload.get("method") or "")
        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise ValueError(tr("error.prompt_empty"))
        params = dict(payload.get("params") or {})

        def run() -> dict[str, Any]:
            if task == "whitebox":
                whitebox_params = dict(params)
                sample_key = str(whitebox_params.pop("sample_key", None) or payload.get("sample_key") or "")
                return REAL.detect_whitebox(
                    prompt, method,
                    response=payload.get("response"),
                    generation_key=payload.get("generation_key"),
                    max_new_tokens=int(whitebox_params.pop("max_new_tokens", 128) or 128),
                    n_samples=int(whitebox_params.pop("n_samples", 5) or 5),
                    hidden_state_layer=whitebox_params.pop("hidden_state_layer", -1),
                    sample_key=sample_key or None,
                    **whitebox_params,
                )
            return REAL.detect_blackbox(
                prompt, method,
                response=payload.get("response") or None,
                samples=payload.get("samples") or None,
                num_samples=int(params.pop("num_samples", 5) or 5),
                **params,
            )
        return _run_or_job(payload, "detect", run)
    if action == "mitigate":
        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise ValueError(tr("error.prompt_empty"))
        params = dict(payload.get("params") or {})
        # probe 兼容两种位置：缓解参数 params.probe（页面契约）与顶层 payload.probe
        probe = str(params.pop("probe", "") or payload.get("probe") or "")
        max_new_tokens = int(params.pop("max_new_tokens", 128) or 128)
        return _run_or_job(payload, "mitigate", lambda: REAL.mitigate(
            str(payload.get("method") or ""), prompt,
            context=payload.get("context") or None,
            max_new_tokens=max_new_tokens, probe=probe or None,
            method_args=params,
        ))
    raise ValueError(tr("error.unknown_real_action", action=action))


def main() -> None:
    host = os.environ.get("HALLUCINATION_DEMO_HOST", "127.0.0.1")
    port = int(os.environ.get("HALLUCINATION_DEMO_PORT", "8765"))
    _apply_hub_config()
    server = ThreadingHTTPServer((host, port), DemoHandler)
    print(f"Hallucination demo running at http://{host}:{port}（轻服务模式：每次真实调用在独立子进程加载模型）")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping demo")
    finally:
        # 结束空闲释放保留的常驻 worker，显存随进程退出交还
        REAL.close()
        server.server_close()


def _apply_hub_config() -> None:
    """Pre-configure model/device/aux sources from the hub-rendered config file."""
    config_path = os.environ.get("HALLUCINATION_DEMO_CONFIG")
    if not config_path:
        return
    try:
        with open(config_path, encoding="utf-8") as handle:
            config = json.load(handle)
        REAL.configure_aux(
            nli_source=config.get("nli_source"),
            embedding_source=config.get("embedding_source"),
        )
        model = config.get("model")
        if model:
            print(
                f"[web-demo] hub 配置: 模型={model} 设备={config.get('device') or 'auto'}"
                f"（每次真实调用在独立子进程加载，结束即释放）"
            )
            REAL._pending_model = model
            REAL._pending_device = config.get("device")
            REAL._pending_dtype = config.get("dtype") or "auto"
            REAL._pending_seed = int(config.get("seed") or 0)
    except (OSError, ValueError) as exc:
        print(f"[web-demo] 读取 hub 配置失败（忽略，使用默认）: {exc}")


if __name__ == "__main__":
    main()
