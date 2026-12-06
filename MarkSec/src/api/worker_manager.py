"""Run interactive model requests in a disposable or temporarily warm worker."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from threading import Lock
from typing import Any

from .i18n import message
from .settings import Settings


@dataclass
class _Worker:
    process: asyncio.subprocess.Process
    fingerprint: tuple[Any, ...]
    since: float = 0.0
    diagnostics: bytearray = field(default_factory=bytearray)
    stderr_task: asyncio.Task | None = None
    read_task: asyncio.Task | None = None


class WorkerManager:
    def __init__(
        self, settings: Settings, *, command=None, timeout: int = 600,
        timer_factory=None, clock=time.monotonic, wall_clock=time.time,
    ):
        self.settings = settings
        self.command = command or [sys.executable, '-m', 'src.api.worker']
        self.timeout = timeout
        self.lock = Lock()
        self.active_runs = 0
        self.last_used_at = None
        self._warm: _Worker | None = None
        self._active_worker: _Worker | None = None
        self._idle_minutes = 0.0
        self._idle_handle = None
        self._idle_generation = 0
        self._unload_at: float | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._timer_factory = timer_factory
        self._clock = clock
        self._wall_clock = wall_clock
        self._cleanup_tasks: set[asyncio.Task] = set()

    @staticmethod
    def _settings_fingerprint(settings: Settings) -> tuple[Any, ...]:
        return tuple(getattr(settings, key) for key in (
            'model_id', 'model_revision', 'device', 'dtype', 'local_files_only',
        ))

    @classmethod
    def _fingerprint(cls, settings: Settings, language: str = 'zh') -> tuple[Any, ...]:
        # Language is part of the resident worker configuration and error catalogue.
        return (*cls._settings_fingerprint(settings), language)

    @staticmethod
    def _settings_payload(settings: Settings) -> dict[str, Any]:
        payload = asdict(settings)
        payload.pop('api_token', None)
        return payload

    @staticmethod
    def _close_stdin(process: asyncio.subprocess.Process) -> None:
        writer = process.stdin
        if writer is not None and not writer.is_closing():
            writer.close()

    @staticmethod
    def _kill_process(process: asyncio.subprocess.Process) -> None:
        if process.returncode is not None:
            return
        try:
            process.kill()
        except ProcessLookupError:
            pass

    async def _drain_stderr(self, worker: _Worker) -> None:
        process = worker.process
        try:
            while process.stderr is not None:
                chunk = await process.stderr.read(4096)
                if not chunk:
                    break
                worker.diagnostics.extend(chunk)
                del worker.diagnostics[:-4000]
        except (asyncio.CancelledError, OSError):
            raise

    def _flush_diagnostics(self, worker: _Worker) -> None:
        if worker.diagnostics:
            logging.getLogger(__name__).info(
                'MarkSec worker: %s', worker.diagnostics.decode(errors='replace'),
            )
            worker.diagnostics.clear()

    async def _new_worker(self, settings: Settings, language: str) -> _Worker:
        process = await asyncio.create_subprocess_exec(
            *self.command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, limit=2 * 1024 * 1024,
            env={**os.environ, 'TRUSTLLM_LANG': language},
        )
        worker = _Worker(process, self._fingerprint(settings, language))
        worker.stderr_task = asyncio.create_task(self._drain_stderr(worker))
        return worker

    async def _get_worker(self, settings: Settings, language: str) -> tuple[_Worker, bool]:
        fingerprint = self._fingerprint(settings, language)
        warm = self._warm
        if warm is not None and warm.process.returncode is None and warm.fingerprint == fingerprint:
            warm.diagnostics.clear()
            return warm, True
        if warm is not None:
            await self._stop_warm('config-change' if warm.fingerprint != fingerprint else 'crashed')
        return await self._new_worker(settings, language), False

    async def _write_request(
        self, worker: _Worker, operation: str, params: dict[str, Any], settings: Settings, language: str,
    ) -> None:
        writer = worker.process.stdin
        if writer is None or writer.is_closing():
            raise RuntimeError('The model worker is not accepting requests.')
        payload = {
            'operation': operation,
            'params': params,
            'settings': self._settings_payload(settings),
            'language': language,
        }
        writer.write((json.dumps(payload, ensure_ascii=False) + '\n').encode('utf-8'))
        await writer.drain()

    async def _readline_until(self, worker: _Worker, deadline: float, request=None, heartbeat_at=None):
        # Keep a pending StreamReader read across heartbeats/time slices.
        read_task = worker.read_task
        if read_task is None:
            read_task = asyncio.create_task(worker.process.stdout.readline())
            worker.read_task = read_task
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError
            try:
                line = await asyncio.wait_for(asyncio.shield(read_task), min(.25, remaining))
                worker.read_task = None
                return line, heartbeat_at
            except asyncio.TimeoutError:
                if request is not None and await request.is_disconnected():
                    raise ConnectionError('Client disconnected.')
                now = asyncio.get_running_loop().time()
                if heartbeat_at is not None and now - heartbeat_at >= 10:
                    return None, now

    async def _terminate_worker(self, worker: _Worker, reason: str) -> None:
        process = worker.process
        self._close_stdin(process)
        if process.returncode is None:
            if reason == 'shutdown':
                self._kill_process(process)
            else:
                try:
                    await asyncio.wait_for(process.wait(), 5)
                except asyncio.TimeoutError:
                    self._kill_process(process)
        await process.wait()
        read_task = worker.read_task
        if read_task is not None and not read_task.done():
            read_task.cancel()
            await asyncio.gather(read_task, return_exceptions=True)
        if worker.stderr_task is not None:
            if not worker.stderr_task.done():
                worker.stderr_task.cancel()
            await asyncio.gather(worker.stderr_task, return_exceptions=True)
        self._flush_diagnostics(worker)
        if self._active_worker is worker:
            self._active_worker = None
        if self._warm is worker:
            self._warm = None
            self._disarm_idle()
        logging.getLogger(__name__).info(
            'MarkSec worker exited: pid=%s reason=%s', process.pid, reason,
        )

    async def _stop_warm(self, reason: str) -> bool:
        worker = self._warm
        self._disarm_idle()
        if worker is None:
            return False
        self._warm = None
        await self._terminate_worker(worker, reason)
        return True

    def _disarm_idle(self) -> None:
        self._idle_generation += 1
        if self._idle_handle is not None:
            self._idle_handle.cancel()
            self._idle_handle = None
        self._unload_at = None

    def _arm_idle(self) -> bool:
        """Arm the original fixed window; later calls never extend it."""
        self._disarm_idle()
        worker = self._warm
        if worker is None or self._idle_minutes <= 0:
            return False
        delay = worker.since + self._idle_minutes * 60 - self._clock()
        if delay <= 0:
            return False
        self._unload_at = self._wall_clock() + delay
        loop = self._loop or asyncio.get_running_loop()
        if self._timer_factory is not None:
            timer = self._timer_factory(delay, self._idle_release, args=(self._idle_generation,))
            if hasattr(timer, 'daemon'):
                timer.daemon = True
            self._idle_handle = timer
            timer.start()
        else:
            self._idle_handle = loop.call_later(delay, self._idle_release, self._idle_generation)
        return True

    def _idle_release(self, generation: int) -> None:
        if generation != self._idle_generation:
            return
        loop = self._loop
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(self._schedule_idle_release, generation)
            except RuntimeError:
                return

    def _schedule_idle_release(self, generation: int) -> None:
        if generation != self._idle_generation:
            return
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        task = loop.create_task(self._release_idle(generation))
        self._cleanup_tasks.add(task)
        task.add_done_callback(self._cleanup_tasks.discard)

    async def _release_idle(self, generation: int) -> None:
        if generation != self._idle_generation or not self.lock.acquire(blocking=False):
            return
        try:
            if generation != self._idle_generation or self._warm is None:
                return
            delay = self._warm.since + self._idle_minutes * 60 - self._clock()
            if delay <= 0:
                await self._stop_warm('idle')
        finally:
            self.lock.release()

    async def _finish_request(
        self, worker: _Worker, *, success: bool, request_fingerprint: tuple[Any, ...],
        language: str, keep_stdin: bool,
    ) -> None:
        try:
            self._flush_diagnostics(worker)
            current_fingerprint = self._fingerprint(self.settings, language)
            retain = (
                success and keep_stdin and self._idle_minutes > 0
                and request_fingerprint == current_fingerprint
                and worker.process.returncode is None
            )
            if retain:
                if self._warm is not worker:
                    worker.since = self._clock()
                    self._warm = worker
                if not self._arm_idle():
                    await self._terminate_worker(worker, 'idle')
            else:
                if self._warm is worker:
                    self._warm = None
                    self._disarm_idle()
                await self._terminate_worker(worker, 'request-finished')
        finally:
            self._active_worker = None
            self.active_runs = 0
            self.last_used_at = datetime.now(timezone.utc).isoformat()
            self.lock.release()

    async def _finish_shielded(
        self, worker: _Worker, *, success: bool, request_fingerprint: tuple[Any, ...],
        language: str, keep_stdin: bool,
    ):
        task = asyncio.create_task(self._finish_request(
            worker, success=success, request_fingerprint=request_fingerprint,
            language=language, keep_stdin=keep_stdin,
        ))
        self._cleanup_tasks.add(task)
        task.add_done_callback(self._cleanup_tasks.discard)
        await asyncio.shield(task)

    async def stream(self, params: dict, request=None, *, settings_override=None, language='zh'):
        """Forward one NDJSON stream and optionally leave the worker waiting for another request."""
        if not self.lock.acquire(blocking=False):
            raise RuntimeError('busy')
        self._loop = asyncio.get_running_loop()
        self.active_runs = 1
        worker = None
        success = False
        settings = settings_override or self.settings
        fingerprint = self._fingerprint(settings, language)
        keep_stdin = self._idle_minutes > 0
        deadline = self._loop.time() + self.timeout
        heartbeat_at = self._loop.time()
        terminal = None
        try:
            worker, _reused = await self._get_worker(settings, language)
            self._active_worker = worker
            await self._write_request(worker, 'run_stream', params, settings, language)
            if not keep_stdin:
                self._close_stdin(worker.process)
            yield {'type': 'status', 'phase': 'loading'}
            while True:
                line, heartbeat_at = await self._readline_until(
                    worker, deadline, request=request, heartbeat_at=heartbeat_at,
                )
                if line is None:
                    yield {'type': 'heartbeat'}
                    continue
                if not line:
                    break
                event = json.loads(line)
                if not isinstance(event, dict) or event.get('type') not in (
                    'status', 'delta', 'answer', 'result', 'error',
                ):
                    raise RuntimeError('Invalid stream protocol.')
                if terminal is not None:
                    raise RuntimeError('Unexpected event after terminal response.')
                if event['type'] in ('result', 'error'):
                    terminal = event
                    success = event['type'] == 'result'
                yield event
                if terminal is not None:
                    break
            if terminal is None:
                raise RuntimeError('模型生成流意外结束。')
        except TimeoutError:
            raise TimeoutError('The model request timed out.' if language == 'en' else '模型请求超时。')
        finally:
            if worker is not None:
                await self._finish_shielded(
                    worker, success=success, request_fingerprint=fingerprint,
                    language=language, keep_stdin=keep_stdin,
                )
            else:
                self.active_runs = 0
                self.last_used_at = datetime.now(timezone.utc).isoformat()
                self.lock.release()

    async def execute(self, operation: str, params: dict, request=None, *, settings_override=None, language='zh'):
        """Run a non-streaming operation through the same reusable worker."""
        if not self.lock.acquire(blocking=False):
            raise RuntimeError('busy')
        self._loop = asyncio.get_running_loop()
        self.active_runs = 1
        worker = None
        success = False
        settings = settings_override or self.settings
        fingerprint = self._fingerprint(settings, language)
        keep_stdin = self._idle_minutes > 0
        deadline = self._loop.time() + self.timeout
        try:
            worker, _reused = await self._get_worker(settings, language)
            self._active_worker = worker
            await self._write_request(worker, operation, params, settings, language)
            if not keep_stdin:
                self._close_stdin(worker.process)
            line, _ = await self._readline_until(worker, deadline, request=request)
            if not line:
                raise RuntimeError('Model worker did not return a response.')
            try:
                message = json.loads(line)
            except json.JSONDecodeError as exc:
                raise RuntimeError('Model worker returned invalid JSON.') from exc
            if not isinstance(message, dict) or not isinstance(message.get('ok'), bool):
                raise RuntimeError('Model worker returned an invalid response.')
            if not message['ok']:
                if message.get('error_type') == 'validation':
                    raise ValueError(str(message.get('error') or 'Invalid input.'))
                if message.get('error_code') == 'warm_mismatch':
                    raise RuntimeError('warm_mismatch')
                raise RuntimeError(str(message.get('error') or 'Model execution failed.'))
            success = True
            return message['result']
        except TimeoutError as exc:
            raise TimeoutError('The model request timed out.' if language == 'en' else '模型请求超时。') from exc
        finally:
            if worker is not None:
                await self._finish_shielded(
                    worker, success=success, request_fingerprint=fingerprint,
                    language=language, keep_stdin=keep_stdin,
                )
            else:
                self.active_runs = 0
                self.last_used_at = datetime.now(timezone.utc).isoformat()
                self.lock.release()

    def status(self):
        alive = self._warm is not None and self._warm.process.returncode is None
        return {
            'service_mode': 'worker',
            'loaded': alive,
            'model': self.settings.model_id,
            'device': self.settings.device,
            'dtype': self.settings.dtype,
            'last_used_at': self.last_used_at,
            'active_runs': self.active_runs,
            'idle_unload_minutes': self._idle_minutes,
            'unload_at': self._unload_at if alive else None,
            'worker_pid': self._warm.process.pid if alive else None,
        }

    def capabilities(self):
        return {
            'mode': 'live',
            'service_mode': 'worker',
            'model': self.settings.model_id,
            'model_revision': self.settings.model_revision,
            'model_loaded': self.status()['loaded'],
            'watermarks': ['KGW', 'Unigram', 'SynthID', 'UW'],
            'attacks': ['none', 'LLMP', 'SIRA', 'SA'],
            'attack_compatibility': {'SA': ['KGW', 'Unigram']},
            'max_new_tokens': 512,
            'description': 'Real generation, MarkSec LLMP rewriting, and watermark detection.',
        }

    async def configure(
        self, *, settings: Settings | None = None, idle_unload_minutes=None, language: str = 'zh',
    ) -> None:
        minutes = None
        if idle_unload_minutes is not None:
            if isinstance(idle_unload_minutes, bool):
                raise ValueError(message(language, 'error.idle_invalid'))
            try:
                minutes = float(idle_unload_minutes)
            except (TypeError, ValueError) as exc:
                raise ValueError(message(language, 'error.idle_invalid')) from exc
            if not math.isfinite(minutes) or minutes < 0 or minutes > 525600:
                raise ValueError(message(language, 'error.idle_invalid'))
        if settings is not None:
            self.settings = settings
        if minutes is not None:
            self._idle_minutes = minutes
        self._loop = asyncio.get_running_loop()
        if not self.lock.acquire(blocking=False):
            # An active request observes the latest values when deciding whether to retain its worker.
            return
        try:
            warm = self._warm
            if warm is None:
                self._disarm_idle()
                return
            if warm.fingerprint[:-1] != self._settings_fingerprint(self.settings) or self._idle_minutes <= 0:
                await self._stop_warm('config-change')
            elif not self._arm_idle():
                await self._stop_warm('idle')
        finally:
            self.lock.release()

    async def release(self, *, reason: str = 'manual') -> bool:
        """Release an idle worker. A manual release never interrupts a running call."""
        if not self.lock.acquire(blocking=False):
            if reason == 'manual':
                raise RuntimeError('busy')
            return False
        try:
            return await self._stop_warm(reason)
        finally:
            self.lock.release()

    async def close(self) -> None:
        """End warm or active workers during service shutdown."""
        active = self._active_worker
        if active is not None:
            self._kill_process(active.process)
        acquired = self.lock.acquire(blocking=False)
        if not acquired:
            try:
                acquired = await asyncio.wait_for(asyncio.to_thread(self.lock.acquire, True, 10), 10.5)
            except asyncio.TimeoutError:
                acquired = False
        if acquired:
            try:
                await self._stop_warm('shutdown')
            finally:
                self.lock.release()
        tasks = list(self._cleanup_tasks)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
