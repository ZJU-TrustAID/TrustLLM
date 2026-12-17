"""Chapter frontend server config rendering: hub env params → per-chapter config."""
from __future__ import annotations

import json

from trustllm_hub.chapter_server import ChapterServerManager

from conftest import make_config, make_snapshot

SERVER_MANIFEST = """\
chapter: 98
title: 测试服务章节
toolkit: fakeserver
enabled: true
brief: 仅用于渲染测试的假章节。
frontend:
  mode: proxy
  server:
    command: ["{python}", "serve.py", "--config", "{config}"]
    port: 8790
    ready_path: /api/health
    config:
      model: "{models.default.entry}"
      device: "{common.device}"
      dtype: "{common.dtype}"
      web:
        host: "127.0.0.1"
    config_port_key: web.port
  entry: /
backend:
  command: ["{python}", "adapter.py"]
  timeout: 30
models:
  - role: default
    title: 主模型
    accepts: [local_path, hf]
    required: true
    default: {source: hf, repo: "org/model"}
params: []
results:
  primary: report.md
"""

PARAMS = {
    "common": {"device": "auto", "dtype": "bfloat16", "seed": 3},
    "models": {"default": {"source": "hf", "repo": "org/model"}},
}


def _manager_with_server_chapter(tmp_path, monkeypatch, resolved):
    from trustllm_hub.registry import load_manifest

    directory = tmp_path / "chapters" / "fakeserver"
    directory.mkdir(parents=True)
    (directory / "chapter.yaml").write_text(SERVER_MANIFEST, encoding="utf-8")
    monkeypatch.setattr("trustllm_hub.chapter_server.resolve_auto_device", lambda: resolved)
    config = make_config(tmp_path)
    manager = ChapterServerManager(config)
    manifest = load_manifest(directory / "chapter.yaml")
    return manager, manifest


def test_render_server_config_resolves_auto_device(tmp_path, monkeypatch) -> None:
    manager, manifest = _manager_with_server_chapter(tmp_path, monkeypatch, resolved="cuda:6")
    path = manager._render_server_config(manifest, manifest.frontend_server, port=8790, params=PARAMS)
    rendered = json.loads(path.read_text("utf-8"))
    assert rendered["device"] == "cuda:6"
    assert rendered["dtype"] == "bfloat16"
    assert rendered["model"] == "org/model"
    assert rendered["web"]["port"] == 8790


def test_render_server_config_keeps_explicit_device(tmp_path, monkeypatch) -> None:
    manager, manifest = _manager_with_server_chapter(tmp_path, monkeypatch, resolved="cuda:1")
    params = {**PARAMS, "common": {**PARAMS["common"], "device": "cuda:3"}}
    path = manager._render_server_config(manifest, manifest.frontend_server, port=8790, params=params)
    assert json.loads(path.read_text("utf-8"))["device"] == "cuda:3"


def test_render_server_config_without_gpu_info_keeps_auto(tmp_path, monkeypatch) -> None:
    manager, manifest = _manager_with_server_chapter(tmp_path, monkeypatch, resolved=None)
    path = manager._render_server_config(manifest, manifest.frontend_server, port=8790, params=PARAMS)
    assert json.loads(path.read_text("utf-8"))["device"] == "auto"


OPTIONAL_MANIFEST = SERVER_MANIFEST.replace(
    """models:
  - role: default
    title: 主模型
    accepts: [local_path, hf]
    required: true
    default: {source: hf, repo: "org/model"}""",
    """models:
  - role: default
    title: 主模型
    accepts: [local_path, hf]
    required: true
    default: {source: hf, repo: "org/model"}
  - role: nli
    title: 辅助模型
    accepts: [local_path, hf]
    required: false
    default: {source: hf, repo: "org/nli"}""",
).replace('model: "{models.default.entry}"', 'model: "{models.default.entry}"\n      nli_source: "{models.nli.entry}"')


def _optional_manager(tmp_path, monkeypatch):
    from trustllm_hub.registry import load_manifest

    directory = tmp_path / "chapters" / "fakeserver"
    directory.mkdir(parents=True)
    (directory / "chapter.yaml").write_text(OPTIONAL_MANIFEST, encoding="utf-8")
    config = make_config(tmp_path)
    manager = ChapterServerManager(config)
    manifest = load_manifest(directory / "chapter.yaml")
    return manager, manifest


def test_optional_role_empty_renders_empty_string(tmp_path, monkeypatch) -> None:
    manager, manifest = _optional_manager(tmp_path, monkeypatch)
    params = {**PARAMS, "models": {"default": PARAMS["models"]["default"]}}
    path = manager._render_server_config(manifest, manifest.frontend_server, port=8790, params=params)
    rendered = json.loads(path.read_text("utf-8"))
    assert rendered["nli_source"] == ""          # 可选角色留空 → 空串（消费方回退默认）
    assert rendered["model"] == "org/model"


def test_optional_role_filled_renders_model_string(tmp_path, monkeypatch) -> None:
    manager, manifest = _optional_manager(tmp_path, monkeypatch)
    params = {**PARAMS, "models": {
        **PARAMS["models"],
        "nli": {"source": "local_path", "path": "models/nli-helper"},
    }}
    path = manager._render_server_config(manifest, manifest.frontend_server, port=8790, params=params)
    rendered = json.loads(path.read_text("utf-8"))
    assert rendered["nli_source"] == str((tmp_path / "models/nli-helper").resolve())


def test_required_role_incomplete_fails_render(tmp_path, monkeypatch) -> None:
    import pytest as _pytest

    from trustllm_hub.registry import ManifestError

    manager, manifest = _optional_manager(tmp_path, monkeypatch)
    params = {**PARAMS, "models": {**PARAMS["models"], "default": {"source": "local_path", "path": ""}}}
    with _pytest.raises(ManifestError):
        manager._render_server_config(manifest, manifest.frontend_server, port=8790, params=params)


def test_render_server_config_uses_complete_local_snapshot(tmp_path, monkeypatch) -> None:
    # A repo id whose snapshot is complete under models/ reaches the chapter as that local path.
    manager, manifest = _manager_with_server_chapter(tmp_path, monkeypatch, resolved=None)
    snapshot = make_snapshot(tmp_path, "models/org/model").resolve()
    path = manager._render_server_config(manifest, manifest.frontend_server, port=8790, params=PARAMS)
    assert json.loads(path.read_text("utf-8"))["model"] == str(snapshot)

    # An incomplete directory does not count: the chapter still gets the repo id and fetches it.
    (snapshot / "model.safetensors").unlink()
    path = manager._render_server_config(manifest, manifest.frontend_server, port=8790, params=PARAMS)
    assert json.loads(path.read_text("utf-8"))["model"] == "org/model"


# -- 并发启动：进入章节的自动启动与手动点「启动」只隔一两秒 --------------------------------
SERVE_PY = """\
import json, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer

config = json.load(open(sys.argv[sys.argv.index("--config") + 1], encoding="utf-8"))
time.sleep(1.5)  # 模拟启动耗时：第二个启动请求会在这期间到达


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        pass


HTTPServer(("127.0.0.1", int(config["web"]["port"])), Handler).serve_forever()
"""


def _startable_chapter(tmp_path, port: int):
    from trustllm_hub.registry import load_manifest

    directory = tmp_path / "chapters" / "fakeserver"
    directory.mkdir(parents=True)
    (directory / "chapter.yaml").write_text(SERVER_MANIFEST.replace("port: 8790", f"port: {port}"), encoding="utf-8")
    (directory / "serve.py").write_text(SERVE_PY, encoding="utf-8")
    return ChapterServerManager(make_config(tmp_path)), load_manifest(directory / "chapter.yaml")


def test_concurrent_starts_leave_one_server_that_the_hub_owns(tmp_path) -> None:
    import socket
    import threading

    from trustllm_hub.chapter_server import ChapterServerError

    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    try:
        manager, manifest = _startable_chapter(tmp_path, port)
    finally:
        probe.close()
    results, errors = [], []
    gate = threading.Barrier(3)

    def start() -> None:
        gate.wait()
        try:
            results.append(manager.start(manifest, params=PARAMS))
        except ChapterServerError as exc:  # 带回主线程断言
            errors.append(exc)

    threads = [threading.Thread(target=start) for _ in range(2)]
    for thread in threads:
        thread.start()
    gate.wait()
    for thread in threads:
        thread.join(60)
    try:
        assert not errors and len(results) == 2
        assert sorted(result["started_now"] for result in results) == [False, True]  # 只真正启动了一次
        status = manager.status(manifest)
        # 第二次启动失败后的收尾不能清掉第一个服务的登记，否则 hub 无法再停止它
        assert status["state"] == "ready" and status["owned"] is True
        assert manager.stop(manifest.toolkit) is True
        assert manager.status(manifest)["state"] == "stopped"
    finally:
        manager.stop(manifest.toolkit)


def test_chapter_can_resolve_auto_in_its_runtime(tmp_path, monkeypatch):
    manager, manifest = _manager_with_server_chapter(tmp_path, monkeypatch, resolved="cuda:6")
    server = dict(manifest.frontend_server, resolve_device_in_chapter=True)
    path = manager._render_server_config(manifest, server, port=8790, params=PARAMS)
    assert json.loads(path.read_text("utf-8"))["device"] == "auto"


def test_crashed_hub_recovery_via_api(tmp_path):
    """Use a real session, a wrapper like conda run, and a different Hub PID."""
    import os
    import signal
    import socket
    import subprocess
    import sys
    from pathlib import Path

    import pytest
    from fastapi.testclient import TestClient
    from trustllm_hub.app import create_app

    if not sys.platform.startswith("linux"):
        pytest.skip("Linux procfs ownership")
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    manager, manifest = _startable_chapter(tmp_path, port)
    directory = manifest.directory
    (directory / "worker.py").write_text(SERVE_PY.replace("time.sleep(1.5)", "time.sleep(0.1)"))
    (directory / "serve.py").write_text(
        "import sys, subprocess\nsubprocess.run([sys.executable, 'worker.py', *sys.argv[1:]])\n"
    )
    owner = subprocess.Popen(
        [sys.executable, "-c", """
from pathlib import Path
import signal, sys
from conftest import make_config
from trustllm_hub.registry import load_manifest
from trustllm_hub.chapter_server import ChapterServerManager
import json
root = Path(sys.argv[1])
manager = ChapterServerManager(make_config(root))
manifest = load_manifest(root / "chapters/fakeserver/chapter.yaml")
manager.start(manifest, params=json.loads(sys.argv[2]))
print("ready", flush=True)
signal.pause()
""", str(tmp_path), json.dumps(PARAMS)],
        cwd=Path(__file__).parent, stdout=subprocess.PIPE, text=True,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
    )
    path = make_config(tmp_path).workspace / "frontend_servers/fakeserver-process.json"
    group = None
    try:
        assert owner.stdout.readline().strip() == "ready"
        saved = json.loads(path.read_text())
        group = saved["pid"]
        assert not manager.status(manifest)["owned"]  # first Hub holds the lock
        owner.kill()
        owner.wait(timeout=5)
        for changes in ({"token": "0" * 64}, {"port": port + 1}, {"ticks": 0}):
            path.write_text(json.dumps({**saved, **changes}))
            assert not manager.status(manifest)["owned"]
            assert not manager.stop(manifest.toolkit)
        assert not path.exists()
        assert not manager.status(manifest)["owned"]  # a listener alone proves nothing
        path.write_text(json.dumps(saved))
        from trustllm_hub.chapter_server import ChapterServerError
        from unittest.mock import patch
        with patch.object(manager, "probe", return_value=False):
            with pytest.raises(ChapterServerError, match="已有服务进程"):
                manager.start(manifest, params=PARAMS)
        assert json.loads(path.read_text()) == saved
        with TestClient(create_app(make_config(tmp_path))) as client:
            url = "/api/chapters/fakeserver/server"
            status = client.get(url).json()
            assert status["owned"] and status["recovered"] and status["state"] == "ready"
            assert not manager.status(manifest)["owned"]
            result = client.post(url + "/stop").json()
            assert result["stopped"] and not result["owned"]
            assert not path.exists() and not manager.probe(manifest)
            group = None
    finally:
        owner.kill()
        owner.wait(timeout=5)
        if group:
            try:
                os.killpg(group, signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_shutdown_isolates_failures(tmp_path, monkeypatch):
    from unittest.mock import Mock

    manager = ChapterServerManager(make_config(tmp_path))
    first, second = Mock(), Mock()
    first.terminate.side_effect = PermissionError("test")
    second.lock = None
    manager._procs.update(first=first, second=second)
    manager.stop_all()
    assert manager._procs == {"first": first}
    second.release.assert_called_once()
    first.terminate.side_effect = None
    first.lock = None
    assert manager.stop("first")
