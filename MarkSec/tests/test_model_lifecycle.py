"""The interactive service must leave model ownership with short-lived workers."""

import asyncio
import json
import os
import sys

import pytest
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.engine import Settings
from src.api.worker_manager import WorkerManager


def test_service_uw_key_is_private_and_stable(tmp_path, monkeypatch):
    key_file = tmp_path / 'private' / 'uw.key'
    monkeypatch.delenv('MARKSEC_UW_KEY', raising=False)
    monkeypatch.setenv('MARKSEC_UW_KEY_FILE', str(key_file))
    first = Settings.from_env().uw_key
    assert len(first) == 64
    assert Settings.from_env().uw_key == first
    assert key_file.stat().st_mode & 0o077 == 0

    monkeypatch.setenv('MARKSEC_UW_KEY', 'explicit-test-key')
    assert Settings.from_env().uw_key == 'explicit-test-key'
    monkeypatch.delenv('MARKSEC_UW_KEY')
    key_file.chmod(0o644)
    with pytest.raises(RuntimeError, match='private regular file'):
        Settings.from_env()


def test_light_routes_do_not_start_worker(monkeypatch):
    async def forbidden(*args, **kwargs):
        raise AssertionError('light route spawned a worker')

    monkeypatch.setattr(asyncio, 'create_subprocess_exec', forbidden)
    client = TestClient(create_app())
    assert client.get('/health').json()['model_loaded'] is False
    assert client.get('/v1/model/status').json()['service_mode'] == 'worker'
    capabilities = client.get('/v1/capabilities').json()
    assert capabilities['model_loaded'] is False
    assert 'UW' in capabilities['watermarks']
    presets = client.get('/v1/presets').json()
    assert {item['id'] for item in presets} == {
        'kgw-rw', 'kgw-llmp', 'unigram-rw', 'unigram-llmp',
        'uw-rw', 'uw-llmp', 'synthid-rw', 'synthid-llmp',
    }
    assert all(item['mode'] == 'preset' for item in presets)


def test_worker_finishes_and_releases_state():
    script = (
        'import json,sys; request=json.loads(sys.stdin.readline()); '
        'print(json.dumps({"ok":True,"result":{"operation":request["operation"]}}))'
    )
    manager = WorkerManager(Settings(model_id='offline-test'), command=[sys.executable, '-c', script])
    result = asyncio.run(manager.execute('detect', {'text': 'hello'}))
    assert result == {'operation': 'detect'}
    assert manager.status()['active_runs'] == 0
    assert manager.status()['loaded'] is False
    assert manager.status()['last_used_at'] is not None
    assert manager.lock.acquire(blocking=False)
    manager.lock.release()


def test_concurrent_worker_is_rejected():
    script = (
        'import json,sys,time; sys.stdin.readline(); time.sleep(.4); '
        'print(json.dumps({"ok":True,"result":{}}))'
    )
    manager = WorkerManager(Settings(model_id='offline-test'), command=[sys.executable, '-c', script])

    async def run_both():
        first = asyncio.create_task(manager.execute('run', {}))
        while manager.active_runs == 0:
            await asyncio.sleep(.01)
        with pytest.raises(RuntimeError, match='busy'):
            await manager.execute('run', {})
        await first

    asyncio.run(run_both())
    assert manager.status()['active_runs'] == 0


def test_disconnect_kills_and_reaps_worker(tmp_path):
    pid_file = tmp_path / 'worker.pid'
    script = (
        'import os,sys,time; sys.stdin.readline(); '
        'open(sys.argv[1],"w").write(str(os.getpid())); time.sleep(30)'
    )
    manager = WorkerManager(Settings(model_id='offline-test'),
                            command=[sys.executable, '-c', script, str(pid_file)], timeout=5)

    class Disconnected:
        async def is_disconnected(self):
            return pid_file.exists()

    with pytest.raises(ConnectionError, match='disconnected'):
        asyncio.run(manager.execute('run', {}, Disconnected()))
    assert manager.status()['active_runs'] == 0
    assert manager.lock.acquire(blocking=False)
    manager.lock.release()
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)


def test_worker_protocol_rejects_unknown_operation():
    payload = json.dumps({'operation': 'unknown', 'params': {},
                          'settings': {'model_id': 'offline-test'}})
    import subprocess
    completed = subprocess.run([sys.executable, '-m', 'src.api.worker'], input=payload + '\n',
                               text=True, capture_output=True, check=True)
    lines = completed.stdout.splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])['error_type'] == 'validation'
