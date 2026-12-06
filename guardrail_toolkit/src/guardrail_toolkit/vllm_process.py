"""Shared vLLM subprocess ownership for batch and interactive requests."""
from __future__ import annotations

from .lang import tr, lang_env

import logging
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time
from urllib.request import ProxyHandler, build_opener

from .model_paths import resolve_model_path, ModelLoadProgress, DEFAULT_HF_ENDPOINT
from .model_source import resolve_model_source

DEFAULT_SERVED_NAME = "qwen3.5-9b"
VLLM_READY_TIMEOUT = 3600
LOG = logging.getLogger(__name__)


class VllmProcess:
    """Target-model vLLM subprocess for ``full`` mode (mirrors the launcher)."""

    def __init__(self, model: str, port: int, gpu_memory_utilization: float,
                 device: str = "auto", dtype: str = "auto", *, command=None, env=None, cwd=None,
                 log_path=None, timeout=VLLM_READY_TIMEOUT, reuse_existing=True,
                 pid_file=None) -> None:
        executable = command[0] if command else shutil.which("vllm")
        if executable is None:
            raise RuntimeError(tr("msg.the.vllm.command.is.unavailable.full.mode.requires.the.adapter.to"))
        self.stop_event = None
        self.port = port
        self.command = [
            executable, "serve", model,
            "--served-model-name", DEFAULT_SERVED_NAME,
            "--host", "127.0.0.1", "--port", str(port),
            "--max-model-len", "8192", "--max-num-seqs", "2",
            "--gpu-memory-utilization", str(gpu_memory_utilization), "--language-model-only",
            "--enforce-eager", "--reasoning-parser", "qwen3", "--generation-config", "vllm",
        ]
        if dtype and dtype != "auto":
            self.command += ["--dtype", dtype]
        if command is not None:
            self.command = list(command)
        self._model_index = self.command.index('serve') + 1 if 'serve' in self.command else None
        self.requested_model = (resolve_model_source(self.command[self._model_index], Path(cwd) if cwd else None)
                                if self._model_index is not None else None)
        self.resolved_model = None
        self.load_progress = ModelLoadProgress()
        self.env, self.cwd = env, cwd
        self.log_path, self.timeout = log_path, timeout
        self.reuse_existing = reuse_existing
        self.pid_file = Path(pid_file) if pid_file else None
        # vLLM has no --device flag; pin the card through CUDA_VISIBLE_DEVICES.
        self.visible_devices = device.split(":", 1)[1] if str(device).startswith("cuda:") else None
        self.process: subprocess.Popen | None = None

    def _ready(self) -> bool:
        opener = build_opener(ProxyHandler({}))
        try:
            with opener.open(f"http://127.0.0.1:{self.port}/health", timeout=1.5) as response:
                return response.status == 200
        except OSError:
            return False

    def __enter__(self) -> "VllmProcess":
        if self._ready():
            if not self.reuse_existing:
                raise RuntimeError(tr("msg.qwen.port.is.occupied.by.an.external.service.choose.another.port", p0=self.port))
            LOG.info("Reusing external vLLM on port %s", self.port)
            return self
        try:
            self.start()
            return self
        except BaseException:
            # __exit__ is not called when __enter__ raises.
            self.__exit__()
            raise

    def start(self):
        if self.stop_event is not None and self.stop_event.is_set():
            raise RuntimeError(tr("msg.the.service.is.stopping.vllm.startup.was.cancelled"))
        if self.requested_model is not None:
            self.load_progress.reset()
            self.resolved_model = resolve_model_path(self.requested_model, log=LOG.info, progress=self.load_progress)
            self.command[self._model_index] = self.resolved_model
            self.load_progress('loading', path=self.resolved_model)
        if self.stop_event is not None and self.stop_event.is_set():
            raise RuntimeError(tr("msg.the.service.is.stopping.vllm.startup.was.cancelled"))
        log_path = self.log_path or os.environ.get("GUARDRAIL_HUB_VLLM_LOG")
        log_handle = open(log_path, "a", encoding="utf-8") if log_path else subprocess.DEVNULL
        try:
            env = dict(self.env if self.env is not None else os.environ)
            env.update(lang_env())
            env["HF_ENDPOINT"] = env.get("HF_ENDPOINT") or os.environ.get("HF_ENDPOINT") or DEFAULT_HF_ENDPOINT
            env["VLLM_NO_USAGE_STATS"] = "1"
            env["VLLM_USE_FLASHINFER_SAMPLER"] = "0"
            if self.visible_devices is not None:
                env["CUDA_VISIBLE_DEVICES"] = self.visible_devices
            self.process = subprocess.Popen(
                self.command, stdout=log_handle, stderr=subprocess.STDOUT,
                start_new_session=True, env=env, cwd=self.cwd,
            )
            if self.pid_file:
                self.pid_file.write_text(str(self.process.pid), encoding="ascii")
        finally:
            if log_handle is not subprocess.DEVNULL:
                log_handle.close()
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            if self.stop_event is not None and self.stop_event.is_set():
                raise RuntimeError(tr("msg.the.service.is.stopping.vllm.startup.was.cancelled"))
            if self.process.poll() is not None:
                raise RuntimeError(tr("msg.vllm.startup.failed.exit.code.check.the.vllm.logs", p0=self.process.poll()))
            if self._ready():
                self.load_progress('ready', path=self.resolved_model)
                return
            time.sleep(min(0.2, max(0, deadline - time.monotonic())))
        raise TimeoutError(tr("msg.timed.out.waiting.for.vllm.s", p0=self.timeout))

    def __exit__(self, *exc_info) -> None:
        if self.process is None:
            return
        process = self.process
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        # The leader may exit before its engine workers; always clean the group.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
        self.process = None
        if self.pid_file:
            self.pid_file.unlink(missing_ok=True)

