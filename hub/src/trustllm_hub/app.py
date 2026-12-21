"""FastAPI application: hub API + static frontend."""
from __future__ import annotations

from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any

import httpx
import yaml
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import release_metadata
from .install_progress import InstallJob, current_job, clean
from ._version import __version__
from .chapter_server import ChapterServerError, ChapterServerManager
from .chapter_source import ChapterSourceError, ChapterSourceManager
from .config import HubConfig
from .devices import device_inventory
from .model_source import local_model_options, snapshot_status
from .model_source import validate_model_entry as check_model_entry
from .proxy import ProxyGateway
from .registry import BASE_LANGUAGE, LANGUAGES, ManifestError, Registry, load_manifest, scan_registry
from .runner import RunnerBusyError, RunnerError, RunManager
from .schema import ConfigError, dumps_yaml, validate_config
from .sessions import SessionPaths, list_sessions


UPDATE_SCRIPT_NAME = "scripts/one_click_update.py"


def _restart_argv() -> list[str]:
    """Restart the same entry point (start.py, console script, or -m module)."""
    entry = Path(sys.argv[0]).resolve() if sys.argv and sys.argv[0] else None
    if entry and entry.name == "start.py":
        return [sys.executable, str(entry), *sys.argv[1:]]
    if entry and entry.name in ("__main__.py", "cli.py"):
        module = "trustllm_hub" if entry.name == "__main__.py" else "trustllm_hub.cli"
        return [sys.executable, "-m", module, *sys.argv[1:]]
    return [sys.executable, *sys.argv]


def _request_language(request: Request) -> str:
    """Language of a request: ``?lang=`` first, then the ``X-TrustLLM-Lang`` header; anything else is Chinese.

    Same precedence as the chapter servers (repo-root ENGLISH_VERSION.md §3.1).
    The hub frontend sends the header on every call (``lang.js`` ``apiFetch``), so
    text that comes from chapter manifests follows the UI language.
    """
    for candidate in (request.query_params.get("lang"), request.headers.get("X-TrustLLM-Lang")):
        if isinstance(candidate, str) and candidate in LANGUAGES:
            return candidate
    return BASE_LANGUAGE


def create_app(config: HubConfig | None = None) -> FastAPI:
    hub_config = config or _config_from_cwd()
    hub_config.workspace.mkdir(parents=True, exist_ok=True)

    try:
        registry: Registry = scan_registry(hub_config.iter_chapter_dirs())
        for toolkit in hub_config.chapter_sources:
            if not registry.has(toolkit):
                catalog = hub_config.hub_dir / "catalog" / toolkit / "chapter.yaml"
                if not catalog.is_file():
                    raise ManifestError(f"{toolkit} 缺少 hub 章节清单: {catalog}")
                manifest = load_manifest(catalog)
                if manifest.toolkit != toolkit:
                    raise ManifestError(f"{catalog} 的 toolkit 与配置不一致")
                registry.replace(manifest)
    except ManifestError as exc:
        raise RuntimeError(f"章节注册失败: {exc}") from exc

    runner = RunManager(hub_config)
    chapter_servers = ChapterServerManager(hub_config)
    chapter_sources = ChapterSourceManager(hub_config)
    proxy_gateway = ProxyGateway()

    def shutdown_services():
        try:
            runner.shutdown()
        finally:
            chapter_servers.stop_all()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            chapter_servers.recover_all(registry.all())
            yield
        finally:
            try:
                shutdown_services()
            finally:
                await proxy_gateway.aclose()

    app = FastAPI(
        title="TrustLLM Toolkit Hub",
        version=__version__,
        description="《可信大模型》教材工具包集成前端：公共参数、章节调度、YAML 生成与执行",
        lifespan=lifespan,
    )

    # -- helpers ---------------------------------------------------------------
    def _manifest_or_404(toolkit: str):
        if not registry.has(toolkit):
            raise HTTPException(status_code=404, detail=f"未注册的章节工具包: {toolkit}")
        manifest = registry.get(toolkit)
        if not manifest.enabled:
            raise HTTPException(status_code=409, detail=f"章节 {manifest.title} 尚未启用")
        return manifest

    jobs: dict[str, InstallJob] = {}
    jobs_lock = threading.Lock()

    def _server_status(manifest):
        job = jobs.get(manifest.toolkit)
        if job and (not job.end or job.error):
            progress = job.snapshot()
            state = "failed" if progress["error"] else "starting" if progress["step"] == 6 else "installing"
            return dict(supported=True, owned=False, state=state, progress=progress)
        status = chapter_servers.status(manifest)
        if chapter_sources.is_cloning(manifest.toolkit):
            status.update(state="installing", log_tail="正在克隆章节源码")
        return status

    def _session_response(session: str) -> dict[str, Any]:
        try:
            handle = runner.get(session)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        status = handle.status()
        paths = handle.paths
        status["result"] = paths.read_result()
        return status

    # -- hub info & chapters ------------------------------------------------------
    @app.get("/api/hub-info")
    def hub_info() -> dict[str, Any]:
        return {
            "version": __version__,
            "root": str(hub_config.root),
            "workspace": str(hub_config.workspace),
            "max_concurrent_runs": hub_config.max_concurrent_runs,
            "running": runner.active_count(),
            # 部署默认语言：浏览器没有任何语言偏好时，前端用它决定界面语言
            "default_lang": hub_config.default_lang,
            "update_check_repo": hub_config.update_check_repo,
            "update_check_base": hub_config.update_check_base,
            # 总览页提示文案用：各章把 HuggingFace 仓库下载到的共享模型目录（model_dirs[0]）
            "models_root": str(hub_config.model_roots[0]),
            "datasets_root": str(hub_config.datasets_root),
        }

    @app.get("/api/chapters")
    def chapters(request: Request) -> list[dict[str, Any]]:
        """Chapter list; manifest text follows the request language (chapter.<lang>.yaml overlays)."""
        language = _request_language(request)
        result = []
        for manifest in registry.all():
            server = _server_status(manifest) if manifest.frontend_server else None
            view = manifest.public_view(
                port=server.get("port") if server else None,
                server_state=server.get("state", "unsupported") if server else "unsupported",
                language=language,
            )
            result.append(view)
        return result

    # -- one-click source update ----------------------------------------------------
    @app.get("/api/check-update")
    @app.get("/api/changelog")
    def release_info(request: Request):
        status, data = release_metadata.metadata(request.url.path, request.url.query, hub_config.update_check_base)
        return JSONResponse(data, status_code=status, headers={"Cache-Control": "no-store"})

    @app.post("/api/update")
    def one_click_update(request: Request, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        if request.headers.get("x-trustllm-update") != "1":
            raise HTTPException(status_code=403, detail="请从工具包页面发起更新")
        if not release_metadata.update_origin_ok(request.headers.get("origin"), request.headers.get("host"), request.url.scheme):
            raise HTTPException(status_code=403, detail="不接受跨站更新请求")
        component = payload.get("toolkit", "hub")
        if not isinstance(component, str) or not component.strip():
            raise HTTPException(400, "工具包名称无效")
        component = component.strip().lower()
        install_id = str(payload.get("install_id") or "")
        update_root = hub_config.root
        command = [sys.executable]
        with jobs_lock:
            if any(not job.end and component in ("hub", key) for key, job in jobs.items()):
                raise HTTPException(409, "请等待章节安装或启动完成后再更新")
        if component != "hub":
            manifest = _manifest_or_404(component)
            if component not in hub_config.chapter_sources:
                raise HTTPException(409, "仅支持已配置来源的章节")
            status = chapter_servers.status(manifest)
            if status.get("state") == "ready" and status.get("owned"):
                # Keep chapter-specific busy checks, interpreter and restart arguments.
                try:
                    with httpx.Client(trust_env=False, timeout=2150) as client:
                        response = client.post(
                            f"http://127.0.0.1:{status['port']}/api/update",
                            headers={"X-TrustLLM-Update": "1"},
                            json={"install_id": install_id},
                        )
                    return JSONResponse(response.json(), status_code=response.status_code)
                except (httpx.HTTPError, ValueError) as exc:
                    raise HTTPException(502, "无法获取章节更新结果") from exc
            if status.get("state") != "stopped":
                raise HTTPException(409, "请等待章节启动完成或使用独立页面更新")
            try:
                installed = chapter_sources.ensure(component)
            except ChapterSourceError as exc:
                raise HTTPException(502, str(exc)) from exc
            if installed is None:
                raise HTTPException(409, "章节尚未安装")
            update_root = installed.directory
            if installed.setup_env:
                command = [hub_config.conda_bin, "run", "--no-capture-output", "-n", installed.setup_env, "python"]
        elif runner.active_count():
            raise HTTPException(409, "请等待运行任务结束后再更新 Hub")
        script = update_root / UPDATE_SCRIPT_NAME
        if not script.is_file():
            raise HTTPException(status_code=500, detail="缺少 scripts/one_click_update.py")
        env = dict(os.environ)
        env.setdefault("TRUSTLLM_UPDATE_REPORT_URL", "https://trustllm.trustaid.net/api/toolkit/updates/")
        try:
            proc = subprocess.run(
                [*command, str(script), "--component", component, "--install-id", install_id],
                cwd=str(update_root), env=env, capture_output=True, text=True, timeout=2100,
            )
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(status_code=504, detail="一键更新超时，请检查网络后重试") from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"无法启动更新脚本: {exc}") from exc
        try:
            result = json.loads((proc.stdout or "").strip().splitlines()[-1])
        except (ValueError, IndexError) as exc:
            detail = (proc.stderr or proc.stdout or "").strip()[-400:] or "更新脚本没有返回结果"
            raise HTTPException(status_code=500, detail=detail) from exc
        if not isinstance(result, dict):
            raise HTTPException(status_code=500, detail="更新脚本返回格式错误")
        if not result.get("ok"):
            blocked = result.get("error") in {
                "WORKTREE_DIRTY", "UPDATE_IN_PROGRESS", "WRONG_BRANCH", "WRONG_REMOTE",
                "NOT_A_GIT_CHECKOUT", "NOT_FAST_FORWARD",
            }
            raise HTTPException(status_code=409 if blocked else 500, detail=result.get("message") or result)
        if component != "hub":
            registry.replace(load_manifest(update_root / "chapter.yaml"))
            return {**result, "restart_required": False}
        if result.get("updated") and not os.environ.get("TRUSTLLM_UPDATE_NO_RESTART"):
            def restart_hub() -> None:
                time.sleep(1.0)
                shutdown_services()
                os.execv(sys.executable, _restart_argv())
            threading.Thread(target=restart_hub, daemon=True).start()
        return {**result, "restart_required": bool(result.get("updated"))}

    # -- model validation -----------------------------------------------------------
    @app.get("/api/devices")
    def devices() -> dict[str, Any]:
        return device_inventory()

    @app.get("/api/models/local")
    def models_local() -> list[dict[str, Any]]:
        """Complete local snapshots under model_dirs, for the dropdown.

        Covers both layouts: ``models/<name>`` and the ``models/<org>/<name>`` the
        chapters download to (displayed as ``org/name``).
        """
        return local_model_options(hub_config.model_roots)

    @app.get("/api/models/resolve")
    def models_resolve(repo: str = Query("")) -> dict[str, Any]:
        """Does this Hugging Face repo id already have a complete snapshot under model_dirs?

        Directory check only — never downloads. Pages use it to tell the user
        that a selected repo will be loaded from ``models/`` rather than fetched.
        """
        return snapshot_status(repo, hub_config.model_roots)

    @app.post("/api/models/validate")
    def models_validate(
        request: Request,
        payload: dict[str, Any] = Body(...),
    ) -> dict[str, Any]:
        language = _request_language(request)
        entry = payload.get("entry")
        toolkit = payload.get("toolkit")
        role = payload.get("role")
        if not isinstance(entry, dict):
            raise HTTPException(
                status_code=400, detail="Missing model entry" if language == "en" else "缺少 entry 模型配置"
            )
        requires: list[str] = []
        if toolkit and role:
            try:
                manifest = _manifest_or_404(str(toolkit))
            except HTTPException:
                manifest = None
            if manifest is not None:
                spec = manifest.model_role(str(role))
                if spec:
                    accepts = spec.get("accepts") or []
                    if accepts and entry.get("source") not in accepts:
                        raise HTTPException(
                            status_code=400,
                            detail=(
                                f"Role {role} only supports {accepts}, got {entry.get('source')}"
                                if language == "en"
                                else f"角色 {role} 仅支持模型源 {accepts}，当前为 {entry.get('source')}"
                            ),
                        )
                    requires = list(spec.get("requires") or [])
        try:
            return check_model_entry(
                entry,
                role=str(role or "default"),
                requires=requires,
                model_roots=hub_config.model_roots,
                language=language,
            )
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # -- YAML composition & validation ------------------------------------------------
    @app.post("/api/yaml")
    def compose_yaml(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        try:
            normalized = validate_config(payload, base=hub_config.root)
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not registry.has(normalized["toolkit"]):
            raise HTTPException(status_code=404, detail=f"未注册的章节工具包: {normalized['toolkit']}")
        manifest = registry.get(normalized["toolkit"])
        required_roles = {spec["role"] for spec in manifest.models if spec.get("required", True)}
        missing = required_roles - set(normalized["models"])
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"章节 {manifest.title} 需要模型角色 {sorted(required_roles)}，缺少 {sorted(missing)}",
            )
        return {"config": normalized, "yaml": dumps_yaml(normalized)}

    # -- runs ------------------------------------------------------------------------------
    @app.post("/api/runs")
    def start_run(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        raw = payload.get("config")
        if raw is None and isinstance(payload.get("yaml"), str):
            try:
                raw = yaml.safe_load(payload["yaml"])
            except yaml.YAMLError as exc:
                raise HTTPException(status_code=400, detail=f"YAML 解析失败: {exc}") from exc
        if raw is None:
            raise HTTPException(status_code=400, detail="缺少 config 或 yaml")
        try:
            normalized = validate_config(raw, base=hub_config.root)
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not registry.has(normalized["toolkit"]):
            raise HTTPException(status_code=404, detail=f"未注册的章节工具包: {normalized['toolkit']}")
        manifest = registry.get(normalized["toolkit"])
        if not manifest.enabled:
            raise HTTPException(status_code=409, detail=f"章节 {manifest.title} 尚未启用")
        required_roles = {spec["role"] for spec in manifest.models if spec.get("required", True)}
        missing = required_roles - set(normalized["models"])
        if missing:
            raise HTTPException(status_code=400, detail=f"缺少模型角色: {sorted(missing)}")
        try:
            installed = chapter_sources.ensure(manifest.toolkit)
            if installed is not None:
                registry.replace(installed)
                manifest = installed
            session = runner.start(manifest, normalized)
        except ChapterSourceError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except RunnerBusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except RunnerError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return {"session": session, "status": _session_response(session)}

    @app.get("/api/runs")
    def runs(limit: int = Query(20, ge=1, le=100)) -> list[dict[str, Any]]:
        return list_sessions(hub_config.workspace, limit=limit)

    @app.get("/api/runs/{session}")
    def run_status(session: str) -> dict[str, Any]:
        return _session_response(session)

    @app.post("/api/runs/{session}/stop")
    def run_stop(session: str) -> dict[str, Any]:
        try:
            return runner.stop(session)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RunnerError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/runs/{session}/logs")
    def run_logs(
        session: str,
        offset: int = Query(0, ge=0),
        wait: float = Query(0.0, ge=0.0, le=5.0),
    ) -> Response:
        import time as _time

        try:
            new_offset, text, state = runner.tail_log(session, offset)
            # Long-poll: wait briefly for the log to grow so the UI polls less.
            deadline = _time.monotonic() + wait
            while not text and state == "running" and _time.monotonic() < deadline:
                _time.sleep(0.25)
                new_offset, text, state = runner.tail_log(session, new_offset)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return JSONResponse({"offset": new_offset, "text": text, "state": state})

    @app.get("/api/runs/{session}/result")
    def run_result(session: str) -> dict[str, Any]:
        response = _session_response(session)
        if response.get("result") is None:
            raise HTTPException(status_code=404, detail="该会话尚无 result.json")
        return response

    @app.get("/api/runs/{session}/artifacts/{name}")
    def run_artifact(session: str, name: str) -> FileResponse:
        if "/" in name or "\\" in name or name.startswith("."):
            raise HTTPException(status_code=400, detail="非法的文件名")
        try:
            handle = runner.get(session)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        path = handle.paths.dir / name
        if not path.is_file():
            raise HTTPException(status_code=404, detail=f"产物不存在: {name}")
        return FileResponse(path, filename=name)

    # -- chapter frontend servers --------------------------------------------------------------
    @app.post("/api/chapters/{toolkit}/server/start")
    def chapter_server_start(toolkit: str, payload: dict[str, Any] = Body(default={}),
                             background: bool = False) -> dict[str, Any]:
        manifest = _manifest_or_404(toolkit)
        with jobs_lock:
            job = jobs.get(toolkit)
            if job and not job.end:
                return _server_status(manifest)
            if background:
                job = InstallJob(hub_config.workspace / "frontend_servers" / f"{toolkit}.log")
                jobs[toolkit] = job
                threading.Thread(target=job.run, args=(lambda: _launch(toolkit, payload),),
                                 name=f"launch-{toolkit}", daemon=True).start()
                return _server_status(manifest)
            jobs.pop(toolkit, None)
        try:
            return _launch(toolkit, payload)
        except (ChapterSourceError, ChapterServerError, ManifestError) as exc:
            raise HTTPException(400 if isinstance(exc, ManifestError) else 502, clean(str(exc))) from exc

    @app.get("/api/chapters/{toolkit}/server/install-log")
    def install_log(toolkit: str):
        _manifest_or_404(toolkit)
        job = jobs.get(toolkit)
        return Response(job.logs() if job else "", media_type="text/plain",
                        headers={"Cache-Control": "no-store", "Content-Disposition": "attachment"})

    def _launch(toolkit, payload):
        manifest = _manifest_or_404(toolkit)
        params = payload if isinstance(payload, dict) else {}
        installed = chapter_sources.ensure(toolkit)
        if installed is not None:
            registry.replace(installed)
            manifest = installed
        job = current_job.get()
        if job:
            job.read()
            job.advance(2, [] if job.cloning else [1])
        return chapter_servers.start(manifest, params=params)

    @app.post("/api/chapters/{toolkit}/server/stop")
    def chapter_server_stop(toolkit: str) -> dict[str, Any]:
        manifest = _manifest_or_404(toolkit)
        try:
            stopped = chapter_servers.stop(manifest.toolkit)
        except ChapterServerError as exc:
            raise HTTPException(409, str(exc)) from exc
        status = chapter_servers.status(manifest)
        status["stopped"] = stopped
        return status

    @app.get("/api/chapters/{toolkit}/server")
    def chapter_server_status(toolkit: str) -> dict[str, Any]:
        manifest = _manifest_or_404(toolkit)
        return _server_status(manifest)

    # -- same-origin reverse proxy to chapter frontends -----------------------------------
    @app.api_route(
        "/proxy/{toolkit}/{path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
    )
    async def proxy_chapter(toolkit: str, path: str, request: Request) -> Response:
        if path == "api/update" and (
            request.headers.get("x-trustllm-update") != "1"
            or not release_metadata.update_origin_ok(
                request.headers.get("origin"), request.headers.get("host"), request.url.scheme
            )
        ):
            raise HTTPException(403, "不接受跨站更新请求")
        if not registry.has(toolkit):
            raise HTTPException(status_code=404, detail=f"未注册的章节工具包: {toolkit}")
        manifest = registry.get(toolkit)
        if not manifest.frontend_server:
            raise HTTPException(status_code=404, detail=f"{toolkit} 未声明前端服务")
        status = chapter_servers.status(manifest)
        if status.get("state") != "ready":
            return _proxy_unavailable(path)
        return await proxy_gateway.forward(request, int(status["port"]), path)

    @app.get("/proxy/{toolkit}")
    def proxy_chapter_root(toolkit: str) -> Response:
        # Missing trailing slash would break the frontends' relative paths.
        return RedirectResponse(f"/proxy/{toolkit}/", status_code=307)

    # -- static hub frontend (mounted last) ---------------------------------------------------------
    static_dir = Path(__file__).resolve().parent / "static"
    if static_dir.is_dir():
        app.mount("/", NoCacheStaticFiles(directory=str(static_dir), html=True), name="static")

    return app


class NoCacheStaticFiles(StaticFiles):
    """Serve hub frontend assets with revalidation headers.

    The hub UI iterates quickly; heuristic browser caching of index/chapter.html
    makes stale pages look like "the redesign didn't apply". With
    ``Cache-Control: no-cache`` browsers revalidate on every load, so ordinary
    refreshes pick up new files immediately.
    """

    extensions_no_cache = {".html", ".js", ".css"}

    def file_response(self, *args, **kwargs):  # type: ignore[override]
        response = super().file_response(*args, **kwargs)
        media = getattr(response, "media_type", "") or ""
        if any(media.startswith(prefix) for prefix in ("text/html", "text/css", "application/javascript", "text/javascript")):
            response.headers["Cache-Control"] = "no-cache"
        return response


def _config_from_cwd() -> HubConfig:
    from .config import load_config

    return load_config()


def _proxy_unavailable(path: str) -> Response:
    from .proxy import _unavailable_page

    return _unavailable_page(path)


__all__ = ["create_app"]
