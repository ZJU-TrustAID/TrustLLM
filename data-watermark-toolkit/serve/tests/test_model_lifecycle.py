"""Worker lifecycle contracts: real subprocesses, no model or GPU required."""
from __future__ import annotations

import json
import importlib
import os
from pathlib import Path
import signal
import subprocess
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
def isolated(tmp_path, monkeypatch, install_corpus):
    monkeypatch.setattr(srv, "ROOT", tmp_path)
    monkeypatch.setattr(srv, "TOOLKIT", tmp_path / "toolkit")
    monkeypatch.setattr(srv, "RUNS", tmp_path / "toolkit/work/toolkit_runs")
    monkeypatch.setattr(srv, "JOBS", {})
    monkeypatch.setattr(srv, "STOPPING", threading.Event())
    srv.RUNS.mkdir(parents=True)
    install_corpus(srv.TOOLKIT)
    replay = tmp_path / "demo/llm/webdemo/real_demo.json"
    replay.parent.mkdir(parents=True)
    replay.write_text(json.dumps({"meta": {"model": "snapshot"}, "methods": {}}))
    yield tmp_path
    # Even a failed assertion must not leave these test-only workers running.
    for job in srv.JOBS.values():
        proc = job.get("proc")
        if proc is not None:
            terminate_worker(proc, timeout=0.2)


@pytest.fixture()
def http(isolated):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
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


def eventually(predicate, timeout=5):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if predicate():
            return
        time.sleep(0.01)
    assert predicate(), "Worker lifecycle did not settle before the deadline"


def configure_worker(monkeypatch, *, exitcode=0, hold=False):
    """Replace only the training boundary; exercise real HTTP scheduling/wait."""
    runtime = {"python": sys.executable, "offline": True,
               "model": {"name": "test-model", "device": "cpu", "dtype": "float32"}}
    monkeypatch.setattr(srv, "normalize_runtime", lambda *args: runtime)
    monkeypatch.setattr(srv, "check_runtime", lambda *args: (None, {}))
    monkeypatch.setattr(srv, "build_config", lambda *args: {})
    processes = []

    def launch(command, **kwargs):
        output = srv.TOOLKIT / command[command.index("--out") + 1]
        code = (
            "import json,sys,time; from pathlib import Path; "
            "p=Path(sys.argv[1]); p.mkdir(parents=True,exist_ok=True); "
            "time.sleep(float(sys.argv[2])); "
            "(p/'report.json').write_text(json.dumps({'method':'canary_memory',"
            "'model':'test-model','detection':{'p_value':0.8,'alpha':0.05,"
            "'decision':'clean','score':0.0,'n':2}})); "
            "sys.exit(int(sys.argv[3]))"
        )
        proc = spawn_worker([sys.executable, "-c", code, str(output),
                             "30" if hold else "0", str(exitcode)], **kwargs)
        processes.append(proc)
        return proc

    monkeypatch.setattr(srv, "spawn_worker", launch)
    return processes


def test_lightweight_requests_never_spawn_or_import_model_runtime(http, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("A lightweight request dispatched a subprocess")

    before = set(sys.modules)
    monkeypatch.setattr(srv.subprocess, "Popen", forbidden)
    monkeypatch.setattr(srv, "spawn_worker", forbidden)
    for endpoint in ["/api/health", "/api/meta", "/api/replay", "/api/history",
                     "/api/real/status", "/api/model/status"]:
        status, body = request(http, endpoint)
        assert status == 200, (endpoint, body)
    state = request(http, "/api/model/status")[1]
    assert state["service_mode"] == "worker"
    assert state["loaded"] is False and state["worker_running"] is False
    assert {"model", "device", "dtype", "last_used_at"} <= state.keys()
    assert not ({"torch", "transformers", "peft"} & (set(sys.modules) - before))
    assert srv.JOBS == {}


@pytest.mark.parametrize("exitcode, expected", [(0, "done"), (7, "failed")])
def test_exit_reaps_worker_without_browser_polling_and_next_call_uses_new_process(
        http, monkeypatch, exitcode, expected):
    processes = configure_worker(monkeypatch, exitcode=exitcode)
    status, first = request(http, "/api/run", {"method": "canary_memory"})
    assert status == 200
    job = srv.JOBS[first["id"]]
    eventually(lambda: job.get("finished") is not None)
    assert processes[0].returncode == exitcode  # Already waited, not reaped by the test.
    assert job["status"] == expected
    saved = json.loads(job["state_file"].read_text())
    assert saved["status"] == expected and saved["returncode"] == exitcode
    state = request(http, "/api/model/status")[1]
    assert state["service_mode"] == "worker"
    assert not state["loaded"] and not state["worker_running"]
    status, second = request(http, "/api/run", {"method": "canary_memory"})
    assert status == 200 and first["id"] != second["id"]
    assert len(processes) == 2 and processes[0].pid != processes[1].pid
    eventually(lambda: srv.JOBS[second["id"]].get("finished") is not None)
    assert processes[1].returncode == exitcode


def test_real_calls_are_serial_and_stop_reaps_before_acknowledgement(http, monkeypatch):
    processes = configure_worker(monkeypatch, hold=True)
    status, first = request(http, "/api/run", {"method": "canary_memory"})
    assert status == 200
    state = request(http, "/api/model/status")[1]
    assert state["worker_running"] is True and state["loaded"] is False
    assert state["model"] == "test-model" and state["device"] == "cpu"
    assert request(http, "/api/run", {"method": "canary_memory"})[0] == 409
    assert len(processes) == 1
    status, stopped = request(http, "/api/stop", {"id": first["id"]})
    assert status == 200 and stopped["status"] == "stopped"
    assert processes[0].returncode is not None
    assert request(http, "/api/model/status")[1]["worker_running"] is False


def test_service_cleanup_reaps_active_worker_and_is_idempotent(http, monkeypatch):
    processes = configure_worker(monkeypatch, hold=True)
    assert request(http, "/api/run", {"method": "canary_memory"})[0] == 200
    srv.cleanup_jobs(reason="service_shutdown")
    assert processes[0].returncode is not None
    assert not srv.has_running_job()
    assert all(job.get("finished") is not None for job in srv.JOBS.values())
    srv.cleanup_jobs(reason="service_shutdown")
    assert request(http, "/api/run", {"method": "canary_memory"})[0] == 503
    assert len(processes) == 1


@pytest.mark.skipif(os.name != "posix", reason="POSIX process group contract")
def test_worker_ignoring_term_is_killed_and_waited(tmp_path):
    ready = tmp_path / "ready"
    code = ("import signal,sys,time; from pathlib import Path; "
            "signal.signal(signal.SIGTERM,signal.SIG_IGN); "
            "Path(sys.argv[1]).write_text('ready'); time.sleep(30)")
    proc = spawn_worker([sys.executable, "-c", code, str(ready)])
    try:
        eventually(ready.exists)
        terminate_worker(proc, timeout=0.1)
        assert proc.returncode == -signal.SIGKILL
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)


def process_is_running(pid):
    # A zombie holds no model memory and cannot run; init may reap it later.
    stat = Path(f"/proc/{pid}/stat")
    if stat.exists():
        try:
            return stat.read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except FileNotFoundError:
            return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux process tree check")
@pytest.mark.parametrize("module_name", ["serve.server", "toolkit_server"])
def test_service_cleanup_covers_descendants_after_leader_exit(tmp_path, monkeypatch, module_name):
    module = importlib.import_module(module_name)
    ready = tmp_path / "descendant.pid"
    child = ("import signal,sys,time,os; from pathlib import Path; "
             "signal.signal(signal.SIGTERM,signal.SIG_IGN); "
             "Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(30)")
    proc = spawn_worker([sys.executable, "-c",
                         "import subprocess,sys; subprocess.Popen(sys.argv[1:])",
                         sys.executable, "-c", child, str(ready)])
    child_pid = None
    job = {"id": "exited-leader", "proc": proc, "status": "running",
           "out_dir": tmp_path / "result"}
    monkeypatch.setattr(module, "JOBS", {job["id"]: job})
    monkeypatch.setattr(module, "STOPPING", threading.Event())
    try:
        eventually(lambda: ready.exists() and bool(ready.read_text()))
        child_pid = int(ready.read_text())
        assert proc.wait(timeout=2) == 0
        assert process_is_running(child_pid)
        module.cleanup_jobs()
        assert job["worker_released"] is True
        eventually(lambda: not process_is_running(child_pid))
        module.cleanup_jobs()  # A completed cleanup must not target the old group again.
    finally:
        if child_pid is not None and process_is_running(child_pid):
            os.kill(child_pid, signal.SIGKILL)
        terminate_worker(proc, timeout=0.2)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux process tree check")
def test_stop_also_kills_descendant_that_ignores_term(tmp_path):
    ready = tmp_path / "descendant.pid"
    child_code = ("import signal,sys,time; from pathlib import Path; "
                  "signal.signal(signal.SIGTERM,signal.SIG_IGN); "
                  "Path(sys.argv[1]).write_text(str(__import__('os').getpid())); time.sleep(30)")
    parent_code = ("import subprocess,sys,time; "
                   "subprocess.Popen([sys.executable,'-c',sys.argv[1],sys.argv[2]]); time.sleep(30)")
    proc = spawn_worker([sys.executable, "-c", parent_code, child_code, str(ready)])
    child_pid = None
    try:
        eventually(lambda: ready.exists() and bool(ready.read_text()))
        child_pid = int(ready.read_text())
        terminate_worker(proc, timeout=0.1)
        assert proc.returncode is not None
        eventually(lambda: not process_is_running(child_pid))
    finally:
        # Keep a failed process-group assertion from polluting later tests.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait(timeout=2)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux SIGTERM integration")
@pytest.mark.parametrize("module_name", ["serve.server", "toolkit_server"])
def test_service_sigterm_reaps_owned_worker_for_both_entrypoints(tmp_path, module_name):
    source_root = Path(__file__).resolve().parents[2]
    ready = tmp_path / "serving-worker.pid"
    # Announce after main() installs its signal handler, avoiding a timing race.
    code = r'''
import importlib,sys,time
from pathlib import Path
sys.path.insert(0,sys.argv[1])
sys.path.insert(0,str(Path(sys.argv[1])/'toolkit/scripts'))
module=importlib.import_module(sys.argv[2])
from worker_lifecycle import spawn_worker
ready=Path(sys.argv[3])
page=ready.with_suffix('.html'); page.write_text('<html></html>')
module.PAGE=page
out=ready.parent/'result'
proc=spawn_worker([sys.executable,'-c','import time; time.sleep(30)'])
job={'id':'lifecycle-test','method':'canary_memory','fraction':0.1,'seed':0,
     'status':'running','started':time.time(),'proc':proc,'out_dir':out,
     'log_file':ready.parent/'run.log','command':'test-only','runtime':{}}
module.JOBS[job['id']]=job
original=module.ThreadingHTTPServer
class AnnouncedServer(original):
    def __init__(self,address,handler):
        super().__init__(('127.0.0.1',0),handler)
    def serve_forever(self,*args,**kwargs):
        ready.write_text(str(proc.pid))
        return super().serve_forever(*args,**kwargs)
module.ThreadingHTTPServer=AnnouncedServer
sys.argv=['lifecycle-test','--host','127.0.0.1','--port','0']
raise SystemExit(module.main())
'''
    service = subprocess.Popen([sys.executable, "-c", code, str(source_root),
                                module_name, str(ready)], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True,
                               start_new_session=True)
    worker_pid = None
    try:
        eventually(lambda: ready.exists() or service.poll() is not None)
        if not ready.exists():
            output = service.communicate(timeout=2)[0]
            pytest.fail("Test service did not start: " + output)
        worker_pid = int(ready.read_text())
        assert process_is_running(worker_pid)
        service.terminate()
        output = service.communicate(timeout=5)[0]
        assert service.returncode == 0, output
        eventually(lambda: not process_is_running(worker_pid))
    finally:
        if service.poll() is None:
            service.kill()
        service.communicate(timeout=2)
        if worker_pid is not None and process_is_running(worker_pid):
            try:
                os.killpg(worker_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
