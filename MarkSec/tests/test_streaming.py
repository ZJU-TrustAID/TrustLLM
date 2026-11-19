import asyncio
import json
import os
import sys

import pytest
from fastapi.testclient import TestClient
from src.api.app import create_app
from src.api.settings import Settings
from src.api.worker_manager import WorkerManager
from test_toolkit_api import engine


@pytest.mark.parametrize('watermark', ['KGW', 'Unigram', 'SynthID', 'UW'])
def test_streamed_generation_matches_nonstreaming(engine, watermark):
    params = dict(prompt='the proof is private', watermark=watermark,
                  max_new_tokens=24, seed=42, attack='none')
    expected = engine.run(**params)
    events = []
    result = engine.run(**params, on_event=events.append)
    deltas = [e['text'] for e in events if e['type'] == 'delta']
    assert deltas
    streamed = ''.join(deltas)
    actual = result['variants'][0]['text']
    assert (streamed if watermark == 'UW' else streamed.strip()) == actual
    assert result['variants'] == expected['variants']
    assert next(e['text'] for e in events if e['type'] == 'answer') == actual
    assert events[-1] == {'type': 'status', 'phase': 'detecting'}


def manager_for(script, timeout=5):
    return WorkerManager(Settings(model_id='offline-test'), command=[sys.executable, '-u', '-c', script], timeout=timeout)


def test_stream_delivers_incrementally_and_serializes_requests():
    script = "import sys,json,time; sys.stdin.readline(); print(json.dumps({'type':'delta','text':'你好'})); time.sleep(.5); print(json.dumps({'type':'result','result':{'ok':True}}))"
    manager = manager_for(script)
    async def exercise():
        stream = manager.stream({})
        assert (await anext(stream))['phase'] == 'loading'
        assert await anext(stream) == {'type': 'delta', 'text': '你好'}
        assert manager.active_runs == 1
        with pytest.raises(RuntimeError, match='busy'):
            await manager.execute('run', {})
        events = [event async for event in stream]
        assert events == [{'type': 'result', 'result': {'ok': True}}]
    asyncio.run(exercise())
    assert manager.active_runs == 0 and not manager.lock.locked()


@pytest.mark.parametrize('exit_kind', ['close', 'disconnect', 'cancel', 'timeout'])
def test_stream_cleanup_reaps_worker(tmp_path, exit_kind):
    pid_file = tmp_path / 'pid'
    script = f"import os,sys,json,time; sys.stdin.readline(); open({str(pid_file)!r},'w').write(str(os.getpid())); print(json.dumps({{'type':'delta','text':'partial'}})); time.sleep(30)"
    manager = manager_for(script, timeout=.5 if exit_kind == 'timeout' else 5)
    class Request:
        async def is_disconnected(self):
            return pid_file.exists()
    async def exercise():
        stream = manager.stream({}, Request() if exit_kind == 'disconnect' else None)
        await anext(stream)
        assert (await anext(stream))['text'] == 'partial'
        if exit_kind == 'close':
            await stream.aclose()
        elif exit_kind == 'cancel':
            task = asyncio.create_task(anext(stream))
            await asyncio.sleep(.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError): await task
        else:
            with pytest.raises(ConnectionError if exit_kind == 'disconnect' else TimeoutError):
                await anext(stream)
        for _ in range(100):
            if manager.active_runs == 0: break
            await asyncio.sleep(.01)
    asyncio.run(exercise())
    assert manager.active_runs == 0 and not manager.lock.locked()
    with pytest.raises(ProcessLookupError): os.kill(int(pid_file.read_text()), 0)


def test_stream_protocol_failure_releases_lock():
    manager = manager_for("import sys; sys.stdin.readline(); print('not json')")
    async def exercise():
        with pytest.raises(ValueError):
            async for _ in manager.stream({}): pass
    asyncio.run(exercise())
    assert manager.active_runs == 0 and not manager.lock.locked()


def test_http_stream_contract_and_busy_response():
    app = create_app()
    app.state.engine.command = [sys.executable, '-u', '-c',
        "import sys,json; sys.stdin.readline(); print(json.dumps({'type':'delta','text':'hello'})); print(json.dumps({'type':'result','result':{'variants':[]}}))"]
    client = TestClient(app)
    response = client.post('/v1/run_stream', json={'prompt':'test'})
    assert response.status_code == 200
    assert response.headers['x-accel-buffering'] == 'no'
    events = [json.loads(line) for line in response.text.splitlines()]
    assert [e['type'] for e in events] == ['status','delta','result']
    with app.state.engine.lock:
        assert client.post('/v1/run_stream', json={'prompt':'test'}).status_code == 429
