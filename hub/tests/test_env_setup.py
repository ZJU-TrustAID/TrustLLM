"""Env auto-provisioning: manifest ``setup`` section + ensure_chapter_env."""
from __future__ import annotations

import shutil
import time
from pathlib import Path

import pytest

from trustllm_hub.env_setup import ChapterEnvError, ensure_chapter_env
from trustllm_hub.registry import ManifestError, load_manifest

from conftest import FAKE_MANIFEST, make_config

SETUP_MANIFEST = FAKE_MANIFEST.replace(
    "backend:",
    """setup:
  conda_env: fakeenv
  script: setup.sh
backend:""",
)


def _chapter(tmp_path: Path, manifest: str = SETUP_MANIFEST, script: str | None = None) -> object:
    directory = tmp_path / "chapters" / "fakekit"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "chapter.yaml").write_text(manifest, encoding="utf-8")
    if script is not None:
        (directory / "setup.sh").write_text(script, encoding="utf-8")
    return load_manifest(directory / "chapter.yaml")


# 脚本把 HUB_CONDA_ENV 写进 marker：既证明脚本被执行，也证明环境变量约定生效。
MARKER_SCRIPT = '#!/usr/bin/env bash\necho "$HUB_CONDA_ENV" > installed.marker\necho setup-done\n'


def _marker_exists(tmp_path: Path) -> bool:
    return (tmp_path / "chapters" / "fakekit" / "installed.marker").is_file()


# -- manifest 解析与校验 -----------------------------------------------------------


def test_setup_section_properties(tmp_path: Path) -> None:
    manifest = _chapter(tmp_path, script=MARKER_SCRIPT)
    assert manifest.setup_env == "fakeenv"
    assert manifest.setup_script == (tmp_path / "chapters" / "fakekit" / "setup.sh").resolve()
    assert manifest.setup_timeout is None


@pytest.mark.parametrize(
    "bad_setup",
    [
        "setup: not-a-mapping",
        "setup: {conda_env: fakeenv}",                       # 缺 script
        "setup: {script: setup.sh}",                          # 缺 conda_env
        'setup: {conda_env: "bad/env", script: setup.sh}',
        'setup: {conda_env: fakeenv, script: "/abs/setup.sh"}',
        'setup: {conda_env: fakeenv, script: "../setup.sh"}',
        "setup: {conda_env: fakeenv, script: setup.sh, timeout: -1}",
        "setup: {conda_env: fakeenv, script: setup.sh, timeout: 3.5}",
    ],
)
def test_load_manifest_rejects_bad_setup(tmp_path: Path, bad_setup: str) -> None:
    directory = tmp_path / "chapters" / "fakekit"
    directory.mkdir(parents=True)
    (directory / "setup.sh").write_text(MARKER_SCRIPT, encoding="utf-8")
    (directory / "chapter.yaml").write_text(FAKE_MANIFEST.replace("backend:", f"{bad_setup}\nbackend:"), encoding="utf-8")
    with pytest.raises(ManifestError):
        load_manifest(directory / "chapter.yaml")


# -- ensure_chapter_env ----------------------------------------------------------------


def test_ensure_noop_without_setup_declaration(tmp_path: Path) -> None:
    manifest = _chapter(tmp_path, manifest=FAKE_MANIFEST, script=MARKER_SCRIPT)
    assert ensure_chapter_env(manifest, conda_bin="conda", log_path=tmp_path / "x.log") is False
    assert not _marker_exists(tmp_path)


def test_ensure_skips_when_env_exists(tmp_path: Path) -> None:
    manifest = _chapter(tmp_path, script=MARKER_SCRIPT)
    assert ensure_chapter_env(
        manifest, conda_bin="conda", log_path=tmp_path / "x.log", env_exists=lambda *_: True
    ) is False
    assert not _marker_exists(tmp_path)


def test_ensure_runs_script_when_env_missing(tmp_path: Path) -> None:
    manifest = _chapter(tmp_path, script=MARKER_SCRIPT)
    # exists 检查以 marker 为准：脚本跑完（创建 marker）后复查即通过。
    def exists(_bin: str, _env: str) -> bool:
        return _marker_exists(tmp_path)

    log = tmp_path / "install.log"
    assert ensure_chapter_env(manifest, conda_bin="conda", log_path=log, env_exists=exists) is True
    marker = tmp_path / "chapters" / "fakekit" / "installed.marker"
    assert marker.read_text("utf-8").strip() == "fakeenv"   # cwd=章节目录 + HUB_CONDA_ENV 透传
    assert "hub 自动执行" in log.read_text("utf-8")
    assert "setup-done" in log.read_text("utf-8")


def test_ensure_missing_script_file_raises(tmp_path: Path) -> None:
    manifest = _chapter(tmp_path, script=None)
    with pytest.raises(ChapterEnvError, match="setup.script 但文件不存在"):
        ensure_chapter_env(manifest, conda_bin="conda", log_path=tmp_path / "x.log", env_exists=lambda *_: False)


def test_ensure_failing_script_raises_with_tail(tmp_path: Path) -> None:
    manifest = _chapter(tmp_path, script="#!/usr/bin/env bash\necho boom-detail\ntouch installed.marker\nexit 7\n")
    with pytest.raises(ChapterEnvError, match="boom-detail"):
        ensure_chapter_env(manifest, conda_bin="conda", log_path=tmp_path / "x.log", env_exists=lambda *_: False)


def test_ensure_script_left_env_absent_raises(tmp_path: Path) -> None:
    # 脚本"成功"退出但没创建环境 → 明确报错而不是继续带着缺失环境启动。
    manifest = _chapter(tmp_path, script="#!/usr/bin/env bash\nexit 0\n")
    with pytest.raises(ChapterEnvError, match="仍不存在"):
        ensure_chapter_env(manifest, conda_bin="conda", log_path=tmp_path / "x.log", env_exists=lambda *_: False)


# -- conda_env_exists（真实 conda，无 conda 的环境跳过） ------------------------------

conda = shutil.which("conda")


@pytest.mark.skipif(conda is None, reason="conda 不在 PATH")
def test_conda_env_exists_against_real_conda() -> None:
    import json
    import subprocess

    from trustllm_hub.env_setup import conda_env_exists

    out = subprocess.run([conda, "env", "list", "--json"], capture_output=True, text=True, check=True)
    names = [Path(p).name for p in json.loads(out.stdout).get("envs", []) if p]
    assert names, "conda 至少应有一个环境（base）"
    assert conda_env_exists(conda, names[0]) is True
    assert conda_env_exists(conda, "surely-missing-env-xyz") is False


# -- 调度路径接入：runner / chapter_server 调用 ensure ---------------------------------


def test_runner_start_invokes_ensure(tmp_path: Path, monkeypatch, hub_env) -> None:
    from trustllm_hub import runner as runner_mod
    from trustllm_hub.runner import RunManager

    calls: list = []
    monkeypatch.setattr(
        runner_mod, "ensure_chapter_env", lambda manifest, **kw: calls.append(manifest.toolkit) or False
    )
    manifest = load_manifest(hub_env.root / "chapters" / "fakekit" / "chapter.yaml")
    manager = RunManager(hub_env)
    session = manager.start(manifest, {
        "version": 1, "chapter": 99, "toolkit": "fakekit",
        "common": {"device": "cpu"}, "models": {"default": {"source": "hf", "repo": "org/model"}},
        "chapter_params": {"sleep": 0.05},
    })
    assert calls == ["fakekit"]
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if manager.get(session).state != "running":
            break
        time.sleep(0.1)
    assert manager.get(session).state == "succeeded"


def test_runner_start_env_install_failure_marks_session_failed(tmp_path: Path, monkeypatch, hub_env) -> None:
    import json

    from trustllm_hub import runner as runner_mod
    from trustllm_hub.env_setup import ChapterEnvError
    from trustllm_hub.runner import RunnerError, RunManager

    def boom(manifest, **kw):
        raise ChapterEnvError("安装 conda 环境 fakekit 失败（退出码 1）")

    monkeypatch.setattr(runner_mod, "ensure_chapter_env", boom)
    manifest = load_manifest(hub_env.root / "chapters" / "fakekit" / "chapter.yaml")
    manager = RunManager(hub_env)
    with pytest.raises(RunnerError, match="退出码 1"):
        manager.start(manifest, {
            "version": 1, "chapter": 99, "toolkit": "fakekit",
            "common": {"device": "cpu"}, "models": {"default": {"source": "hf", "repo": "org/model"}},
            "chapter_params": {},
        })
    status_files = list((hub_env.workspace / "sessions").glob("*/status.json"))
    assert len(status_files) == 1
    assert json.loads(status_files[0].read_text("utf-8"))["state"] == "failed"


SERVER_MANIFEST_WITH_SETUP = """\
chapter: 98
title: 测试服务章节
toolkit: fakekit
enabled: true
brief: 仅用于测试的假章节。
setup:
  conda_env: fakeenv
  script: setup.sh
frontend:
  mode: proxy
  server:
    command: ["{python}", "serve.py"]
    port: 8799
    ready_path: /api/health
backend:
  command: ["{python}", "fake_adapter.py"]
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


def test_chapter_server_start_invokes_ensure_before_launch(tmp_path: Path, monkeypatch) -> None:
    from trustllm_hub import chapter_server as server_mod
    from trustllm_hub.chapter_server import ChapterServerError, ChapterServerManager

    calls: list = []

    def fake_ensure(manifest, **kw):
        calls.append(manifest.toolkit)
        raise ChapterEnvError("popen should not be reached before ensure")

    monkeypatch.setattr(server_mod, "ensure_chapter_env", fake_ensure)
    # Popen 一旦发生立即失败：证明 ensure 先于服务进程启动执行。
    def no_popen(*args, **kwargs):
        raise AssertionError("Popen reached before ensure_chapter_env")

    monkeypatch.setattr(server_mod.subprocess, "Popen", no_popen)

    manifest = _chapter(tmp_path, manifest=SERVER_MANIFEST_WITH_SETUP, script=MARKER_SCRIPT)
    manager = ChapterServerManager(make_config(tmp_path))
    with pytest.raises(ChapterServerError, match="popen should not be reached"):
        manager.start(manifest)
    assert calls == ["fakekit"]


def test_chapter_server_status_reports_installing(tmp_path: Path, monkeypatch) -> None:
    from trustllm_hub.chapter_server import ChapterServerManager

    manifest = _chapter(tmp_path, manifest=SERVER_MANIFEST_WITH_SETUP, script=MARKER_SCRIPT)
    manager = ChapterServerManager(make_config(tmp_path))
    manager._installing.add("fakekit")
    status = manager.status(manifest)
    assert status["state"] == "installing"
    assert status["log"].endswith("fakekit.log")


def test_partial_install_retries_even_when_conda_env_exists(tmp_path):
    manifest = _chapter(tmp_path, script="touch installed.marker\nexit 1\n")
    kwargs = dict(conda_bin="conda", log_path=tmp_path / "install.log",
                  env_exists=lambda *_: _marker_exists(tmp_path))
    with pytest.raises(ChapterEnvError):
        ensure_chapter_env(manifest, **kwargs)
    assert _marker_exists(tmp_path)
    manifest.setup_script.write_text(MARKER_SCRIPT)
    assert ensure_chapter_env(manifest, **kwargs)
    assert not ensure_chapter_env(manifest, **kwargs)
