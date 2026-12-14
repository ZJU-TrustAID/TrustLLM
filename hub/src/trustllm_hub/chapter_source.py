"""Install configured chapter repositories on their first launch."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading

from .install_progress import current_job
from .config import HubConfig
from .registry import ChapterManifest, ManifestError, load_manifest


class ChapterSourceError(RuntimeError):
    pass


class ChapterSourceManager:
    def __init__(self, config: HubConfig) -> None:
        self.config = config
        self._locks_guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}
        self._cloning: set[str] = set()

    def is_cloning(self, toolkit: str) -> bool:
        with self._locks_guard:
            return toolkit in self._cloning

    def ensure(self, toolkit: str) -> ChapterManifest | None:
        """Clone a missing chapter, or return its installed manifest."""
        source = self.config.chapter_sources.get(toolkit)
        if not source:
            return None
        with self._locks_guard:
            lock = self._locks.setdefault(toolkit, threading.Lock())
        with lock:
            return self._ensure_locked(toolkit, source)

    def _ensure_locked(self, toolkit: str, source: dict[str, str]) -> ChapterManifest:
        name = str(source.get("directory") or "")
        url = str(source.get("url") or "")
        branch = str(source.get("branch") or "main")
        if not name or name in {".", ".."} or Path(name).name != name:
            raise ChapterSourceError(f"{toolkit} 的目录名无效")
        if not url or not branch or branch.startswith("-"):
            raise ChapterSourceError(f"{toolkit} 的仓库地址或分支未配置")
        # Managed chapter checkouts live below workspace so the Hub repository
        # stays independent of the chapter repositories. Existing development
        # checkouts at the Hub root remain supported as a migration fallback.
        destination = self.config.workspace / name
        if not destination.exists():
            root_named = self.config.root / name
            if root_named.exists() and not (root_named / "chapter.yaml").is_file():
                raise ChapterSourceError(f"{root_named} 已存在，但没有 chapter.yaml；请手动处理该目录")
            existing = self.config.find_chapter_dir(toolkit)
            # A root-level checkout is reusable only when it is its own Git
            # worktree. A chapter directory tracked by the Hub repository is
            # catalog content and cannot be updated from the chapter remote.
            if existing is not None and self._is_independent_checkout(existing):
                destination = existing
        if destination.exists():
            manifest_path = destination / "chapter.yaml"
            if not manifest_path.is_file():
                raise ChapterSourceError(f"{destination} 已存在，但没有 chapter.yaml；请手动处理该目录")
            if not self._is_independent_checkout(destination):
                raise ChapterSourceError(f"{destination} 不是独立 Git 工作区；请移除后让 Hub 重新 clone")
            try:
                manifest = load_manifest(manifest_path)
            except ManifestError as exc:
                raise ChapterSourceError(str(exc)) from exc
            if manifest.toolkit != toolkit:
                raise ChapterSourceError(f"{destination} 的 toolkit 与 {toolkit} 不一致")
            return manifest

        self.config.workspace.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".{name}-clone-", dir=self.config.workspace))
        with self._locks_guard:
            self._cloning.add(toolkit)
        try:
            env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="/bin/true")
            job = current_job.get()
            env["LC_ALL"] = "C"
            command = ["git", "clone", "--progress", "--depth", "1", "--branch", branch, "--", url, str(staging)]
            if job:
                job.cloning = True
                with job.path.open("ab") as output:
                    result = subprocess.run(command, stdout=output, stderr=subprocess.STDOUT, timeout=600, env=env)
                job.read()
                message = " ".join(job.tail[-3:])
            else:
                result = subprocess.run(command, capture_output=True, text=True, timeout=600, env=env)
                message = result.stderr or result.stdout or ""
            if result.returncode:
                raise ChapterSourceError(f"克隆 {toolkit} 失败: {message.strip()[-400:]}")
            manifest = load_manifest(staging / "chapter.yaml")
            if manifest.toolkit != toolkit:
                raise ChapterSourceError(f"远程仓库的 toolkit 是 {manifest.toolkit}，预期为 {toolkit}")
            if destination.exists():
                raise ChapterSourceError(f"克隆期间 {destination} 被其他进程创建；请重试")
            staging.rename(destination)
            return load_manifest(destination / "chapter.yaml")
        except (OSError, subprocess.TimeoutExpired, ManifestError) as exc:
            raise ChapterSourceError(f"安装 {toolkit} 源码失败: {exc}") from exc
        finally:
            with self._locks_guard:
                self._cloning.discard(toolkit)
            if staging.exists():
                shutil.rmtree(staging)

    @staticmethod
    def _is_independent_checkout(directory: Path) -> bool:
        try:
            result = subprocess.run(
                ["git", "-C", str(directory), "rev-parse", "--show-toplevel"],
                capture_output=True, text=True, timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return result.returncode == 0 and Path(result.stdout.strip()).resolve() == directory.resolve()
