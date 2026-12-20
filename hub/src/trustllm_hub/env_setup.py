"""Automatic provisioning of chapter conda environments.

Chapters declare a ``setup`` section in their ``chapter.yaml``::

    setup:
      conda_env: hallullm   # hub 启动章节进程前检查该环境是否存在
      script: setup.sh           # 缺失时 bash 执行（cwd = 章节目录）
      timeout: 7200              # 可选：安装超时秒数

The hub checks ``conda env list``; when the environment is missing it runs the
chapter's own script — everything environment-specific (conda create, pip
install, git clone of GitHub-only dependencies, model downloads) lives in the
script, so the hub never needs per-chapter adaptation. Scripts must be
idempotent: the hub skips them once the environment exists, but users may also
run them by hand.

Both launch paths (frontend server in chapter_server.py, one-shot runs in
runner.py) share the per-toolkit locks below, so a frontend start and a run
start can never install the same environment concurrently.
"""
from __future__ import annotations

import json
import subprocess
import threading
from pathlib import Path
from typing import Callable

from .child_env import chapter_env
from .package_cache import shared_index
from .registry import ChapterManifest

DEFAULT_SETUP_TIMEOUT = 7200

_locks_guard = threading.Lock()
_locks: dict[str, threading.Lock] = {}


def _toolkit_lock(toolkit: str) -> threading.Lock:
    with _locks_guard:
        if toolkit not in _locks:
            _locks[toolkit] = threading.Lock()
        return _locks[toolkit]


class ChapterEnvError(RuntimeError):
    pass


def conda_env_exists(conda_bin: str, env_name: str) -> bool:
    """True when ``conda env list`` knows an env with this name.

    Uses ``--json`` so names with prefixes are parsed robustly; when conda
    itself cannot be executed the answer is "missing" — the setup script then
    fails with a clear message telling the user to install conda.
    """
    try:
        completed = subprocess.run(
            [conda_bin, "env", "list", "--json"],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if completed.returncode != 0:
        return False
    try:
        data = json.loads(completed.stdout)
        envs = data.get("envs") or []
    except json.JSONDecodeError:
        return False
    return any(Path(str(entry)).name == env_name for entry in envs)


def ensure_chapter_env(
    manifest: ChapterManifest,
    *,
    conda_bin: str,
    log_path: Path | str,
    cache_root: Path | None = None,
    timeout: int | None = None,
    env_exists: Callable[[str, str], bool] | None = None,
) -> bool:
    """Provision the chapter's conda env when missing; return True if installed now.

    No ``setup`` declaration or an existing environment returns False
    immediately. Otherwise ``bash <setup.script>`` runs with the chapter
    directory as cwd and its output appended to ``log_path`` (the same log the
    UI already tails, so installation progress is visible).
    """
    setup = manifest.setup
    if setup is None:
        return False
    check = env_exists or conda_env_exists
    env_name = manifest.setup_env or ""
    incomplete = Path(log_path).with_suffix(".incomplete")
    if not incomplete.exists() and check(conda_bin, env_name):
        return False
    script = manifest.setup_script
    if script is None or not script.is_file():
        raise ChapterEnvError(
            f"{manifest.toolkit} 声明了 setup.script 但文件不存在: {script}；"
            f"请补上该脚本，或手动创建 conda 环境 {env_name}"
        )

    with _toolkit_lock(manifest.toolkit):
        if not incomplete.exists() and check(conda_bin, env_name):  # another thread installed while we waited
            return False
        env = chapter_env()
        # 约定：脚本可直接读取环境名，不必把名字硬编码两遍。
        env["HUB_CONDA_ENV"] = env_name
        log_path = Path(log_path)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        incomplete.touch()
        env.setdefault("PIP_PROGRESS_BAR", "on")
        with (
            shared_index(env, cache_root or log_path.parent / "package_cache", log_path) as install_env,
            log_path.open("a", encoding="utf-8") as log_handle,
        ):
            log_handle.write(
                f"\n--- conda 环境 {env_name}，hub 自动执行 {script.name}（首次安装可能需要数十分钟） ---\n"
            )
            log_handle.flush()
            try:
                process = subprocess.Popen(
                    ["bash", str(script)],
                    cwd=str(manifest.directory),
                    env=install_env,
                    stdout=log_handle,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            except OSError as exc:
                raise ChapterEnvError(f"启动安装脚本失败: {exc}") from exc
            try:
                code = process.wait(timeout=timeout or manifest.setup_timeout or DEFAULT_SETUP_TIMEOUT)
            except subprocess.TimeoutExpired:
                _terminate(process)
                raise ChapterEnvError(
                    f"安装 conda 环境 {env_name} 超时（{(timeout or manifest.setup_timeout or DEFAULT_SETUP_TIMEOUT)}s），"
                    f"已终止；可手动执行 bash {script.name} 续装后重试"
                )
        if code != 0:
            raise ChapterEnvError(
                f"安装 conda 环境 {env_name} 失败（退出码 {code}），日志尾部：{_log_tail(log_path)}；"
                f"完整日志见 {log_path}"
            )
        if not check(conda_bin, env_name):
            raise ChapterEnvError(
                f"安装脚本已执行但 conda 环境 {env_name} 仍不存在，请检查 {script.name} 是否创建了该环境"
            )
        incomplete.unlink(missing_ok=True)
    return True


def _log_tail(log_path: Path, lines: int = 4) -> str:
    try:
        content = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    tail = [line.strip() for line in content if line.strip()][-lines:]
    return " | ".join(tail)[:400]


def _terminate(process: subprocess.Popen) -> None:
    import os
    import signal

    try:
        os.killpg(process.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        process.wait()


__all__ = [
    "ChapterEnvError",
    "DEFAULT_SETUP_TIMEOUT",
    "conda_env_exists",
    "ensure_chapter_env",
]
