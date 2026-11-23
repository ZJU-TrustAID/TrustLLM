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
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = next((parent for parent in Path(__file__).resolve().parents if (parent / "versions.json").is_file()), ROOT.parent)
UPDATE_SCRIPT = REPO_ROOT / "scripts" / "one_click_update.py"
SRC = ROOT / "src"
STATIC = Path(__file__).resolve().parent / "static"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import catalog as tutorial_catalog
import presets_detection
import presets_mitigation
from real_backend import REAL

# 章节前端的独立版本号（与 pyproject.toml、src/hallucination/_version.py、
# 根 versions.json、CHANGELOG.md 同步；见 hallucination/RELEASE.md）。
DEMO_VERSION = "1.0.2"

# 「模型与运行环境」卡片角色定义（规范见仓库根 ENV_CARD.md）。
# 与 ../chapter.yaml 的 models: 段保持同步；accepts 只保留实时后端支持的来源
# （api 模型仅批量链路支持，实时工作台不可加载，故不出现）。
ENV_CARD_ROLES = [
    {
        "role": "default",
        "title": "主模型（被检测 / 被缓解的模型）",
        "accepts": ["local_path", "hf"],
        "required": True,
        "default": {"source": "hf", "repo": "Qwen/Qwen2.5-1.5B-Instruct"},
    },
    {
        "role": "nli",
        "title": "辅助模型 · NLI（语义熵 / SelfCheck-NLI 用）",
        "accepts": ["local_path", "hf"],
        "required": False,
        "default": {"source": "hf", "repo": "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli"},
    },
    {
        "role": "embedding",
        "title": "辅助模型 · 句子向量（余弦一致性用）",
        "accepts": ["local_path", "hf"],
        "required": False,
        "default": {"source": "hf", "repo": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"},
    },
]


def validate_entry(entry: Any) -> dict[str, Any]:
    """轻量校验（不加载权重）：对齐 hub /api/models/validate 的报告结构。"""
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
        api = entry.get("api") or {}
        checks = [
            {"name": "base_url 非空", "ok": bool(str(api.get("base_url") or "").strip()), "detail": ""},
            {"name": "Key 环境变量名非空", "ok": bool(str(api.get("api_key_env") or "").strip()), "detail": ""},
            {"name": "模型名非空", "ok": bool(str(api.get("model") or "").strip()), "detail": ""},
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
        return {"ok": False, "error": "UPDATER_MISSING", "message": "缺少 scripts/one_click_update.py"}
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
        return {"ok": False, "error": "UPDATE_TIMEOUT", "message": "一键更新超时，请检查网络后重试"}
    except OSError as exc:
        return {"ok": False, "error": "UPDATER_FAILED", "message": f"无法启动更新脚本: {exc}"}
    try:
        result = json.loads((proc.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        detail = (proc.stderr or proc.stdout or "").strip()[-400:]
        return {"ok": False, "error": "UPDATER_OUTPUT", "message": detail or "更新脚本没有返回结果"}
    if not isinstance(result, dict):
        return {"ok": False, "error": "UPDATER_OUTPUT", "message": "更新脚本返回格式错误"}
    return result


def _schedule_restart() -> None:
    if os.environ.get("TRUSTLLM_UPDATE_NO_RESTART"):
        return
    time.sleep(1.0)
    os.execv(sys.executable, [sys.executable, *sys.argv])


def handle_method(payload: dict[str, Any]) -> dict[str, Any]:
    """Run one tutorial method on a preset scenario (no model calls)."""

    if not isinstance(payload, dict):
        raise ValueError("请求内容必须是 JSON 对象")
    method = str(payload.get("method", "")).strip()
    scenario = str(payload.get("scenario", "")).strip()
    if not method:
        raise ValueError("请指定方法")
    tutorial_catalog.resolve(method, scenario)
    if method in presets_mitigation.BUILDERS:
        return presets_mitigation.run_mitigation_method(method, scenario)
    return presets_detection.run_detection_method(method, scenario)


class DemoHandler(BaseHTTPRequestHandler):
    server_version = f"HallucinationDemo/{DEMO_VERSION}"

    def _json(self, status: int, body: dict[str, Any]) -> None:
        encoded = json.dumps(_sanitize_json(body), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(encoded)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-TrustLLM-Update")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] == "/api/real/status":
            from real_backend import REAL

            self._json(HTTPStatus.OK, REAL.status())
            return
        if self.path == "/api/health":
            self._json(HTTPStatus.OK, {"ok": True, "service": "hallucination-demo", "version": DEMO_VERSION})
            return
        if self.path == "/api/catalog":
            self._json(HTTPStatus.OK, tutorial_catalog.catalog_payload())
            return
        if self.path == "/api/env-card":
            self._json(HTTPStatus.OK, {"toolkit": "hallucination", "roles": ENV_CARD_ROLES})
            return
        requested = self.path.split("?", 1)[0]
        relative = "index.html" if requested in {"", "/"} else requested.removeprefix("/")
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
            self._json(HTTPStatus.FORBIDDEN, {"error": "请从工具包页面发起更新"})
            return
        if not _loopback_origin_ok(self.headers.get("Origin", ""), self.headers.get("Host", "")):
            self._json(HTTPStatus.FORBIDDEN, {"error": "不接受跨站更新请求"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 4096:
                raise ValueError("请求体过大")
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
        if self.path == "/api/update":
            self._handle_update()
            return
        if self.path == "/api/real/fit_iti_stream":
            # ITI probe 拟合：NDJSON 逐行推送 {"log": …} 进度，最后 {"done": …}。
            try:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            except Exception as exc:
                self._json(HTTPStatus.BAD_REQUEST, {"error": f"{type(exc).__name__}: {exc}"})
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                for chunk in REAL.fit_iti_stream(payload):
                    line = json.dumps(_sanitize_json(chunk), ensure_ascii=False)
                    self.wfile.write(line.encode("utf-8") + b"\n")
                    self.wfile.flush()
            except Exception as exc:
                line = json.dumps(_sanitize_json({"error": f"{type(exc).__name__}: {exc}"}), ensure_ascii=False)
                self.wfile.write(line.encode("utf-8") + b"\n")
                self.wfile.flush()
            return
        if self.path == "/api/real/sample_stream":
            # 流式抽样：NDJSON 逐行推送 {"sample_index","text"} …，最后 {"done": …}。
            try:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                prompt = str(payload.get("prompt") or "").strip()
                if not prompt:
                    raise ValueError("提示词不能为空")
                mode = "hidden" if payload.get("mode") == "hidden" else "text"
            except Exception as exc:
                self._json(HTTPStatus.BAD_REQUEST, {"error": f"{type(exc).__name__}: {exc}"})
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                for chunk in REAL.sample_stream(
                    prompt,
                    mode=mode,
                    n_samples=int(payload.get("n") or 5),
                    max_new_tokens=int(payload.get("max_new_tokens") or (32 if mode == "hidden" else 64)),
                    hidden_state_layer=int(payload.get("layer", -1)),
                ):
                    line = json.dumps(_sanitize_json(chunk), ensure_ascii=False)
                    self.wfile.write(line.encode("utf-8") + b"\n")
                    self.wfile.flush()
            except Exception as exc:
                line = json.dumps(_sanitize_json({"error": f"{type(exc).__name__}: {exc}"}), ensure_ascii=False)
                self.wfile.write(line.encode("utf-8") + b"\n")
                self.wfile.flush()
            return
        if self.path == "/api/real/generate_stream":
            # 流式生成：NDJSON 逐行推送（HTTP/1.0 连接关闭即结束，无需 chunked）。
            try:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                prompt = str(payload.get("prompt") or "").strip()
                if not prompt:
                    raise ValueError("提示词不能为空")
            except Exception as exc:
                self._json(HTTPStatus.BAD_REQUEST, {"error": f"{type(exc).__name__}: {exc}"})
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                for chunk in REAL.generate_stream(
                    prompt,
                    max_new_tokens=int(payload.get("max_new_tokens") or 128),
                    do_sample=bool(payload.get("do_sample", False)),
                    temperature=float(payload.get("temperature") or 1.0),
                    top_p=float(payload.get("top_p") or 1.0),
                ):
                    line = json.dumps(_sanitize_json(chunk), ensure_ascii=False)
                    self.wfile.write(line.encode("utf-8") + b"\n")
                    self.wfile.flush()
            except Exception as exc:
                line = json.dumps(_sanitize_json({"error": f"{type(exc).__name__}: {exc}"}), ensure_ascii=False)
                self.wfile.write(line.encode("utf-8") + b"\n")
                self.wfile.flush()
            return
        if self.path.startswith("/api/real/"):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                body = handle_real(self.path.removeprefix("/api/real/"), payload)
            except Exception as exc:  # Real inference errors stay actionable in the UI.
                self._json(HTTPStatus.BAD_REQUEST, {"error": f"{type(exc).__name__}: {exc}"})
                return
            self._json(HTTPStatus.OK, body)
            return
        if self.path != "/api/method":
            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            body = handle_method(payload)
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


def handle_real(action: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Real-model endpoints: /api/real/{status,load,unload,generate,sample,detect,mitigate,config}.

    轻服务架构：真实调用（generate/sample/detect/mitigate/fit）各自派发到独立
    worker 子进程执行，服务进程不持有权重；load 为预检加载，unload 为兼容空操作。
    """
    if action == "status":
        return REAL.status()
    if action == "stop_fit":
        # 网页「停止运行」= Ctrl+C：杀掉拟合 worker，锁与状态由 _worker_chunks 的 finally 清理
        return {"stopped": REAL.stop_fit()}
    if action == "validate":
        # 卡片「校验模型」：轻量检查（目录/config.json/tokenizer_config.json、repo 格式），不加载权重。
        return validate_entry(payload.get("entry"))
    if action == "config":
        # 环境设置卡片自动同步（无应用按钮）：把主模型/设备/精度与辅助模型来源写入
        # 待用配置，下次真实调用的 worker 即按此执行；此处不做子进程探针——真实的
        # 加载校验在下次调用时自然发生（失败会在该次调用的错误信息里暴露）。
        model = str(payload.get("model") or "").strip()
        if model:
            REAL._pending_model = model
        if payload.get("device"):
            REAL._pending_device = str(payload.get("device"))
        dtype = str(payload.get("dtype") or "auto")
        REAL._pending_dtype = "auto" if dtype == "auto" else dtype
        REAL.configure_aux(
            nli_source=payload.get("nli_source"),
            embedding_source=payload.get("embedding_source"),
            nli_device=payload.get("nli_device"),
            embedding_device=payload.get("embedding_device"),
        )
        return REAL.status()
    if action == "unload":
        # 兼容保留：轻服务模式下没有常驻权重，返回状态即可
        return REAL.unload(scope=str(payload.get("scope") or "all"))
    if action == "load":
        # 预检：在独立子进程完整加载一次验证可用性，随即随进程退出释放
        model = str(payload.get("model") or REAL.pending_model or "")
        if not model:
            raise ValueError("缺少模型：请在工作台选择模型后启动服务，或在请求里填写模型路径/仓库名")
        return REAL.load(
            model,
            device=payload.get("device"),
            dtype=str(payload.get("dtype") or "auto"),
            force=bool(payload.get("force", False)),
        )
    if action == "generate":
        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("提示词不能为空")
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
            raise ValueError("提示词不能为空")
        mode = str(payload.get("mode") or "text")
        if mode == "hidden":
            return REAL.sample_hidden(
                prompt,
                n_samples=int(payload.get("n") or 5),
                hidden_state_layer=int(payload.get("layer", -1)),
                max_new_tokens=int(payload.get("max_new_tokens") or 32),
            )
        return {"texts": REAL.sample_texts(
            prompt, int(payload.get("n") or 5),
            max_new_tokens=int(payload.get("max_new_tokens") or 64),
        )}
    if action == "generate_stream":
        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("提示词不能为空")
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
            raise ValueError("提示词不能为空")
        params = dict(payload.get("params") or {})
        if task == "whitebox":
            sample_key = str(params.pop("sample_key", None) or payload.get("sample_key") or "")
            return REAL.detect_whitebox(
                prompt, method,
                max_new_tokens=int(params.pop("max_new_tokens", 128) or 128),
                n_samples=int(params.pop("n_samples", 5) or 5),
                hidden_state_layer=int(params.pop("hidden_state_layer", -1) or -1),
                sample_key=sample_key or None,
                **params,
            )
        return REAL.detect_blackbox(
            prompt, method,
            response=payload.get("response") or None,
            samples=payload.get("samples") or None,
            num_samples=int(params.pop("num_samples", 5) or 5),
            **params,
        )
    if action == "mitigate":
        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("提示词不能为空")
        params = dict(payload.get("params") or {})
        # probe 兼容两种位置：缓解参数 params.probe（页面契约）与顶层 payload.probe
        probe = str(params.pop("probe", "") or payload.get("probe") or "")
        max_new_tokens = int(params.pop("max_new_tokens", 128) or 128)
        return REAL.mitigate(
            str(payload.get("method") or ""), prompt,
            context=payload.get("context") or None,
            max_new_tokens=max_new_tokens, probe=probe or None,
            method_args=params,
        )
    raise ValueError(f"未知 real 接口: {action}")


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
        server.server_close()


def _apply_hub_config() -> None:
    """Pre-configure model/device/aux sources from the hub-rendered config file."""
    config_path = os.environ.get("HALLUCINATION_DEMO_CONFIG")
    if not config_path:
        return
    try:
        with open(config_path, encoding="utf-8") as handle:
            config = json.load(handle)
        from real_backend import REAL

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
    except (OSError, ValueError) as exc:
        print(f"[web-demo] 读取 hub 配置失败（忽略，使用默认）: {exc}")


if __name__ == "__main__":
    main()
