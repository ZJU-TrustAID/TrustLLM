"""Run each interactive model request in a disposable process."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from threading import Lock

from .settings import Settings


class WorkerManager:
    def __init__(self, settings: Settings, *, command=None, timeout: int = 600):
        self.settings = settings
        self.command = command or [sys.executable, '-m', 'src.api.worker']
        self.timeout = timeout
        self.lock = Lock()
        self.active_runs = 0
        self.last_used_at = None
        self._cleanup_tasks = set()

    async def stream(self, params: dict, request=None, *, settings_override=None, language='zh'):
        """Incrementally forward worker NDJSON; reap the process on every exit path."""
        if not self.lock.acquire(blocking=False):
            raise RuntimeError('busy')
        self.active_runs = 1
        process = None
        stderr_task = None
        read_task = None
        diagnostics = bytearray()
        deadline = asyncio.get_running_loop().time() + self.timeout
        heartbeat_at = asyncio.get_running_loop().time()

        async def drain_stderr():
            while chunk := await process.stderr.read(4096):
                diagnostics.extend(chunk)
                del diagnostics[:-4000]

        async def cleanup():
            try:
                if process is not None:
                    if process.returncode is None:
                        if os.name == 'posix':
                            try:
                                os.killpg(process.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                        else:
                            process.kill()
                    await process.wait()
                for task in (read_task, stderr_task):
                    if task is not None:
                        if not task.done():
                            task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                if diagnostics:
                    logging.getLogger(__name__).info('MarkSec worker: %s', diagnostics.decode(errors='replace'))
            finally:
                self.active_runs = 0
                self.last_used_at = datetime.now(timezone.utc).isoformat()
                self.lock.release()

        try:
            settings = asdict(settings_override or self.settings)
            settings.pop('api_token', None)
            process = await asyncio.create_subprocess_exec(
                *self.command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, limit=2 * 1024 * 1024,
                env={**os.environ, 'TRUSTLLM_LANG': language},
                **({'start_new_session': True} if os.name == 'posix' else {}),
            )
            stderr_task = asyncio.create_task(drain_stderr())
            payload = {'operation': 'run_stream', 'params': params, 'settings': settings}
            process.stdin.write((json.dumps(payload) + '\n').encode())
            await process.stdin.drain()
            process.stdin.close()
            yield {'type': 'status', 'phase': 'loading'}
            terminal = None
            while True:
                if read_task is None:
                    read_task = asyncio.create_task(process.stdout.readline())
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise TimeoutError('The model request timed out.' if language == 'en' else '模型请求超时。')
                try:
                    line = await asyncio.wait_for(asyncio.shield(read_task), min(.25, remaining))
                except asyncio.TimeoutError:
                    if request is not None and await request.is_disconnected():
                        raise ConnectionError('Client disconnected.')
                    if asyncio.get_running_loop().time() - heartbeat_at >= 10:
                        heartbeat_at = asyncio.get_running_loop().time()
                        yield {'type': 'heartbeat'}
                    continue
                read_task = None
                if not line:
                    break
                event = json.loads(line)
                if not isinstance(event, dict) or event.get('type') not in ('status', 'delta', 'answer', 'result', 'error'):
                    raise RuntimeError('Invalid stream protocol.')
                if terminal is not None:
                    raise RuntimeError('Unexpected event after terminal response.')
                if event['type'] in ('result', 'error'):
                    terminal = event
                else:
                    yield event
            await asyncio.wait_for(process.wait(), max(.01, deadline - asyncio.get_running_loop().time()))
            if process.returncode != 0 or terminal is None:
                raise RuntimeError('模型生成流意外结束。')
            yield terminal
        finally:
            # Shield cleanup from StreamingResponse's disconnect cancellation scope.
            task = asyncio.create_task(cleanup())
            self._cleanup_tasks.add(task)
            task.add_done_callback(self._cleanup_tasks.discard)
            await asyncio.shield(task)

    def status(self):
        return {
            'service_mode': 'worker',
            'loaded': False,
            'model': self.settings.model_id,
            'device': self.settings.device,
            'dtype': self.settings.dtype,
            'last_used_at': self.last_used_at,
            'active_runs': self.active_runs,
        }

    def capabilities(self):
        return {
            'mode': 'live',
            'service_mode': 'worker',
            'model': self.settings.model_id,
            'model_revision': self.settings.model_revision,
            'model_loaded': False,
            'watermarks': ['KGW', 'Unigram', 'SynthID', 'UW'],
            'attacks': ['none', 'LLMP', 'SIRA', 'SA'],
            'attack_compatibility': {'SA': ['KGW', 'Unigram']},
            'max_new_tokens': 512,
            'description': 'Real generation, MarkSec LLMP rewriting, and watermark detection.',
        }

    async def execute(self, operation: str, params: dict, request=None, *, settings_override=None, language='zh'):
        if not self.lock.acquire(blocking=False):
            raise RuntimeError('busy')
        process = None
        communication = None
        self.active_runs = 1
        try:
            settings = asdict(settings_override or self.settings)
            settings.pop('api_token', None)
            payload = json.dumps({'operation': operation, 'params': params, 'settings': settings})
            process = await asyncio.create_subprocess_exec(
                *self.command, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                env={**os.environ, 'TRUSTLLM_LANG': language},
                **({'start_new_session': True} if os.name == 'posix' else {}),
            )
            communication = asyncio.create_task(process.communicate((payload + '\n').encode('utf-8')))
            deadline = asyncio.get_running_loop().time() + self.timeout
            while not communication.done():
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise TimeoutError('The model request timed out.' if language == 'en' else '模型请求超时。')
                try:
                    await asyncio.wait_for(asyncio.shield(communication), min(0.25, remaining))
                except asyncio.TimeoutError:
                    if request is not None and await request.is_disconnected():
                        raise ConnectionError('Client disconnected.')
            output, diagnostics = await communication
            if diagnostics:
                logging.getLogger(__name__).info('MarkSec worker: %s', diagnostics.decode(errors='replace')[-4000:])
            lines = output.decode('utf-8').splitlines()
            if process.returncode != 0 or len(lines) != 1:
                raise RuntimeError('Model worker did not return a valid response.')
            try:
                message = json.loads(lines[0])
            except json.JSONDecodeError as exc:
                raise RuntimeError('Model worker returned invalid JSON.') from exc
            if not isinstance(message, dict) or not isinstance(message.get('ok'), bool):
                raise RuntimeError('Model worker returned an invalid response.')
            if not message['ok']:
                if message.get('error_type') == 'validation':
                    raise ValueError(str(message.get('error') or 'Invalid input.'))
                raise RuntimeError(str(message.get('error') or 'Model execution failed.'))
            return message['result']
        finally:
            if process is not None and process.returncode is None:
                if os.name == 'posix':
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                else:
                    process.kill()
                await process.wait()
            if communication is not None and not communication.done():
                communication.cancel()
                try:
                    await communication
                except (asyncio.CancelledError, Exception):
                    pass
            self.active_runs = 0
            self.last_used_at = datetime.now(timezone.utc).isoformat()
            self.lock.release()
