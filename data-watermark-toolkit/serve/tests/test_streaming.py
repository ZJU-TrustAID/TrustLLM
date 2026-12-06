"""Exercise streaming, readiness and crash recovery with real tiny workers."""
from __future__ import annotations

import copy
import http.client
import json
from pathlib import Path
import sys
import threading
import time
from http.server import ThreadingHTTPServer
import urllib.error
import urllib.request

import pytest

from serve import server as srv
from worker_lifecycle import spawn_worker, terminate_worker


@pytest.fixture()
def api(tmp_path, monkeypatch, install_corpus):
    toolkit = tmp_path / "toolkit"
    install_corpus(toolkit)
    monkeypatch.setattr(srv, "ROOT", tmp_path)
    monkeypatch.setattr(srv, "TOOLKIT", toolkit)
    monkeypatch.setattr(srv, "RUNS", toolkit / "work/toolkit_runs")
    monkeypatch.setattr(srv, "JOBS", {})
    monkeypatch.setattr(srv, "STOPPING", threading.Event())
    monkeypatch.setattr(srv, "SUBMIT_LOCK", threading.Lock())
    runtime = {"python": sys.executable, "offline": True,
               "model": {"name": "tiny-test-worker", "device": "cpu", "dtype": "float32"}}
    monkeypatch.setattr(srv, "normalize_runtime", lambda *args: copy.deepcopy(runtime))
    monkeypatch.setattr(srv, "check_runtime", lambda *args: (None, {}))
    monkeypatch.setattr(srv, "build_config", lambda *args: {})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}", tmp_path
    srv.STOPPING.set()
    for job in srv.JOBS.values():
        proc = job.get("proc")
        if proc is not None:
            terminate_worker(proc, timeout=0.2)
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=2)


def request(base, path, body=None):
    req = urllib.request.Request(base + path)
    if body is not None:
        req.data = json.dumps(body).encode()
        req.add_header("Content-Type", "application/json")
    try:
        response = urllib.request.urlopen(req, timeout=5)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, json.loads(response.read())


def events(response):
    fields = {}
    while line := response.readline():
        line = line.decode("utf-8").rstrip("\r\n")
        if not line:
            if "event" in fields:
                yield fields["event"], json.loads(fields["data"])
            fields = {}
        elif ": " in line:
            key, value = line.split(": ", 1)
            fields[key] = value


def install_worker(monkeypatch, release: Path, *, oom=False):
    processes = []

    def launch(command, **kwargs):
        code = (
            "import sys,time; from pathlib import Path; "
            "print('阶段一：开始加载',flush=True); p=Path(sys.argv[1]); "
            "deadline=time.monotonic()+10\n"
            "while not p.exists() and time.monotonic()<deadline: time.sleep(.01)\n"
            + ("print('torch.OutOfMemoryError: CUDA out of memory',flush=True); sys.exit(1)"
               if oom else "print('阶段二：子进程异常退出',flush=True); sys.exit(7)")
        )
        proc = spawn_worker([sys.executable, "-c", code, str(release)], **kwargs)
        processes.append(proc)
        return proc

    monkeypatch.setattr(srv, "spawn_worker", launch)
    return processes


@pytest.mark.parametrize("oom", [False, True])
def test_stream_arrives_before_exit_resumes_by_byte_and_preserves_failure(api, monkeypatch, oom):
    base, tmp = api
    release = tmp / "release"
    processes = install_worker(monkeypatch, release, oom=oom)
    status, submitted = request(base, "/api/run", {"method": "canary_memory"})
    assert status == 200
    job_id = submitted["id"]
    endpoint = base + f"/api/job/{job_id}/events"
    with urllib.request.urlopen(endpoint, timeout=5) as stream:
        assert stream.headers["Content-Type"].startswith("text/event-stream")
        first = next(payload for event, payload in events(stream) if event == "log")
        assert "阶段一：开始加载" in first["text"]
        assert processes[0].poll() is None  # Data reached the client before exit.
    assert request(base, "/api/health")[1]["job_running"] is True
    assert not srv.JOBS[job_id].get("stop_requested")
    release.touch()
    # A stale query offset must not override the EventSource resume header.
    resume = urllib.request.Request(endpoint + "?offset=0", headers={"Last-Event-ID": str(first["offset"])})
    with urllib.request.urlopen(resume, timeout=5) as stream:
        received = list(events(stream))
    text = "".join(payload["text"] for event, payload in received if event == "log")
    assert "阶段一" not in text
    assert ("CUDA out of memory" if oom else "阶段二") in text
    done = next(payload for event, payload in received if event == "done")
    assert done["status"] == "failed"
    assert done["error_kind"] == ("cuda_oom" if oom else "worker_exit")
    assert request(base, "/api/health")[1]["status"] == "ok"
    # Reopening a page restores durable status and the complete prior log.
    srv.JOBS.clear()
    restored = request(base, "/api/job?id=" + job_id)[1]
    assert restored["status"] == "failed" and "阶段一" in restored["log_tail"]
    assert restored["error_kind"] == done["error_kind"]


def test_slow_preflight_keeps_health_fast_and_prevents_duplicate_submissions(api, monkeypatch):
    base, _ = api
    entered, release = threading.Event(), threading.Event()
    result = []

    def check(runtime):
        entered.set()
        assert release.wait(5)
        return "test dependency check failed", {}

    monkeypatch.setattr(srv, "check_runtime", check)
    thread = threading.Thread(target=lambda: result.append(request(base, "/api/run", {"method": "canary_memory"})))
    thread.start()
    try:
        assert entered.wait(2)
        started = time.monotonic()
        status, health = request(base, "/api/health")
        assert time.monotonic() - started < 0.75  # Hub's readiness timeout is 1.5 s.
        assert status == 200 and health["preparing"] is True
        assert request(base, "/api/model/status")[1]["preparing"] is True
        status, busy = request(base, "/api/run", {"method": "canary_memory"})
        assert status == 409 and busy["preparing"] is True
        assert not srv.JOBS
    finally:
        release.set()
        thread.join(timeout=3)
    assert result[0][0] == 400 and not srv.SUBMIT_LOCK.locked()


def test_disconnected_submit_response_does_not_cancel_accepted_worker(api, monkeypatch):
    base, tmp = api
    processes = install_worker(monkeypatch, tmp / "release")
    original = srv.Handler._json

    def lost_response(handler, status, payload):
        if handler.path == "/api/run" and status == 200:
            raise BrokenPipeError("browser navigated before acknowledgement")
        return original(handler, status, payload)

    monkeypatch.setattr(srv.Handler, "_json", lost_response)
    with pytest.raises(http.client.RemoteDisconnected):
        request(base, "/api/run", {"method": "canary_memory"})
    assert len(processes) == 1 and processes[0].poll() is None
    job = next(iter(srv.JOBS.values()))
    assert not job.get("stop_requested")
    status, history = request(base, "/api/history")
    assert status == 200 and history["active_id"] == job["id"]


def test_complete_large_log_keeps_utf8_boundaries_and_exact_resume_offsets(api):
    base, tmp = api
    log = tmp / "large.log"
    text = "a" * 65535 + "章" + "末" * 20000
    log.write_text(text, encoding="utf-8")
    job = {"id": "large-log", "method": "canary_memory", "fraction": 0.5, "seed": 0,
           "status": "failed", "started": time.time(), "finished": time.time(),
           "out_dir": tmp / "result", "log_file": log, "proc": None, "command": "test"}
    srv.JOBS[job["id"]] = job
    endpoint = base + "/api/job/large-log/events"
    with urllib.request.urlopen(endpoint, timeout=5) as stream:
        received = list(events(stream))
    chunks = [payload for event, payload in received if event == "log"]
    assert len(chunks) >= 2
    assert "".join(chunk["text"] for chunk in chunks) == text
    assert chunks[-1]["offset"] == len(text.encode("utf-8"))
    assert received[-1][0] == "done"
    terminal = next(i for i, (event, payload) in enumerate(received)
                    if event == "status" and payload["status"] == "failed")
    assert "".join(payload["text"] for event, payload in received[:terminal] if event == "log") == text
    with urllib.request.urlopen(endpoint + "?offset=" + str(chunks[0]["offset"]), timeout=5) as stream:
        remaining = "".join(payload["text"] for event, payload in events(stream) if event == "log")
    assert remaining == text[len(chunks[0]["text"]):]


def test_worker_stage_is_available_in_sse_polling_and_archive(api, monkeypatch):
    base, _ = api

    def launch(command, **kwargs):
        progress = command[command.index("--progress-file") + 1]
        code = (
            "import sys; from pathlib import Path; "
            "path=Path(sys.argv[1]); "
            "tmp=path.with_suffix('.tmp'); "
            "tmp.write_text('{\"stage\": \"train\"}'); tmp.replace(path); "
            "sys.exit(7)"
        )
        return spawn_worker([sys.executable, "-c", code, progress], **kwargs)

    monkeypatch.setattr(srv, "spawn_worker", launch)
    _, submitted = request(base, "/api/run", {"method": "canary_memory"})
    job_id = submitted["id"]
    with urllib.request.urlopen(base + f"/api/job/{job_id}/events", timeout=5) as stream:
        done = next(payload for event, payload in events(stream) if event == "done")
    assert done["stage"] == "train" and done["status"] == "failed"
    assert request(base, f"/api/job?id={job_id}")[1]["stage"] == "train"
    srv.JOBS.clear()
    archived = request(base, f"/api/job?id={job_id}")[1]
    assert archived["historical"] and archived["stage"] == "train"
