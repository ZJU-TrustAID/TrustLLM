# -*- coding: utf-8 -*-
"""Real run recovery and lifecycle contracts; no model loading or training."""
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from serve import server as srv


REPORT = {
    "method": "canary_memory", "fraction": 0.1, "seed": 43,
    "model": "/old/models/SmolLM2-135M-Instruct", "elapsed_sec": 25.4,
    "detection": {"p_value": 0.01835, "alpha": 0.05, "decision": "watermarked",
                  "score": 0.53, "n": 20,
                  "detail": {"evidence": {"kind": "pairs", "pairs": [
                      {"doc_id": "test", "member": 1.2, "control": 1.4, "delta": 0.2}]}}},
    "train": {"steps": 30, "final_loss": 1.1},
}


@pytest.fixture()
def isolated(tmp_path, monkeypatch, install_corpus):
    monkeypatch.setattr(srv, "ROOT", tmp_path)
    monkeypatch.setattr(srv, "TOOLKIT", tmp_path / "toolkit")
    monkeypatch.setattr(srv, "RUNS", tmp_path / "toolkit/work/toolkit_runs")
    monkeypatch.setattr(srv, "JOBS", {})
    srv.RUNS.mkdir(parents=True)
    install_corpus(srv.TOOLKIT)
    return tmp_path


@pytest.fixture()
def http(isolated):
    server = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def request(base, path, body=None):
    req = urllib.request.Request(base + path)
    if body is not None:
        req.data = json.dumps(body).encode()
        req.add_header("Content-Type", "application/json")
    try:
        response = urllib.request.urlopen(req)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, json.loads(response.read())


def write_run(job_id, *, report=REPORT, state=None):
    directory = srv.RUNS / job_id
    directory.mkdir()
    (directory / "config.json").write_text(json.dumps({"seed": 43,
        "model": {"name": "/configuration/model"}}), encoding="utf-8")
    (directory / "runtime.json").write_text(json.dumps({"python": "/old/env/bin/python",
        "model": {"name": "/runtime/model"}}), encoding="utf-8")
    (directory / "run.log").write_text("RuntimeError: original failure detail\n", encoding="utf-8")
    if report is not None:
        (directory / "result").mkdir()
        (directory / "result/report.json").write_text(json.dumps(report), encoding="utf-8")
    if state is not None:
        (directory / "job.json").write_text(json.dumps(state), encoding="utf-8")
    return directory


class Process:
    def __init__(self, returncode=None):
        self.returncode = returncode

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = -15

    def wait(self, timeout=None):
        return self.returncode


def live_job(job_id, *, returncode=None):
    directory = write_run(job_id, report=None)
    job = {"id": job_id, "method": "canary_memory", "fraction": 0.1, "seed": 43,
           "status": "running", "started": 100.0, "out_dir": directory / "result",
           "log_file": directory / "run.log", "state_file": directory / "job.json",
           "proc": Process(returncode), "command": "test-only", "runtime": {}}
    srv.JOBS[job_id] = job
    return job


def test_history_restores_actual_report_without_modifying_files(http):
    older = write_run("20261103-083655-canary-memory")
    newer = write_run("20261103-123232-canary-memory")
    os.utime(older, (2000000000, 2000000000))  # Copies must not reorder old runs.
    before = (newer / "result/report.json").read_bytes()
    status, listing = request(http, "/api/history")
    assert status == 200 and listing["total"] == 2 and listing["active_id"] is None
    latest = listing["jobs"][0]
    assert latest["id"] == newer.name and latest["status"] == "done"
    assert latest["has_report"] and latest["historical"]
    assert latest["model"] == REPORT["model"] and latest["model_source"] == "local_path"
    assert latest["runtime"]["python"] == "/old/env/bin/python"
    assert latest["report"]["alpha"] == 0.05 and latest["report"]["decision"] == "watermarked"
    assert latest["elapsed"] == 25.4
    status, summary = request(http, "/api/job?id=" + newer.name)
    assert status == 200 and summary["elapsed"] == 25.4
    status, full = request(http, "/api/job/" + newer.name + "/report")
    assert status == 200 and full == REPORT
    assert (newer / "result/report.json").read_bytes() == before
    assert not (newer / "job.json").exists()


def test_history_report_io_does_not_block_readiness(http, monkeypatch):
    write_run("20261103-123232-canary-memory")
    entered, release = threading.Event(), threading.Event()
    original = srv._read_report
    result = []

    def slow(path):
        entered.set()
        assert release.wait(5)
        return original(path)

    monkeypatch.setattr(srv, "_read_report", slow)
    thread = threading.Thread(target=lambda: result.append(request(http, "/api/history")))
    thread.start()
    try:
        assert entered.wait(2)
        started = time.monotonic()
        assert request(http, "/api/health")[0] == 200
        assert time.monotonic() - started < 0.75
    finally:
        release.set()
        thread.join(timeout=3)
    assert result[0][0] == 200


def test_history_active_first_and_method_filter(http):
    write_run("20261103-123232-canary-memory")
    live_job("20260101-000000-canary-memory")
    status, listing = request(http, "/api/history?method=canary_memory&limit=1")
    assert status == 200 and listing["total"] == 2
    assert listing["active_id"] == listing["jobs"][0]["id"] == "20260101-000000-canary-memory"
    assert listing["jobs"][0]["status"] == "running"
    assert request(http, "/api/history?method=token_statistics")[1]["jobs"] == []
    assert request(http, "/api/history?method=invalid")[0] == 400
    assert request(http, "/api/history?limit=0")[0] == 400


@pytest.mark.parametrize("state_status", ["failed", "stopped"])
def test_terminal_state_and_original_error_survive_restart(http, state_status):
    directory = write_run("20261103-123232-canary-memory", report=None,
                          state={"method": "canary_memory", "status": state_status,
                                 "started": 100, "finished": 112, "seed": 0,
                                 "error": "original error", "returncode": -15})
    _, data = request(http, "/api/job?id=" + directory.name)
    assert data["status"] == state_status and data["elapsed"] == 12
    assert data["seed"] == 0 and data["error"] == "original error"
    assert "RuntimeError" in data["log_tail"] and data["has_report"] is False


def test_unconfirmed_job_is_interrupted_not_running_or_done(http):
    directory = write_run("20261103-123232-canary-memory", report=None,
                          state={"method": "canary_memory", "status": "running", "started": 100})
    _, data = request(http, "/api/job?id=" + directory.name)
    assert data["status"] == "interrupted" and "无法确认" in data["error"]


def test_corrupt_report_is_visible_and_get_returns_json_error(http):
    directory = write_run("20261103-123232-canary-memory")
    (directory / "result/report.json").write_text("{unfinished", encoding="utf-8")
    status, data = request(http, "/api/job?id=" + directory.name)
    assert status == 200 and data["status"] == "failed" and not data["has_report"]
    assert "report.json" in data["error"]
    status, data = request(http, "/api/job/" + directory.name + "/report")
    assert status == 500 and "report.json" in data["error"]


@pytest.mark.parametrize("report", [{}, {"detection": None}, {"detection": []}, {"detection": {}}])
def test_missing_detection_is_not_a_successful_report(http, report):
    directory = write_run("20261103-123232-canary-memory", report=report)
    _, data = request(http, "/api/job?id=" + directory.name)
    assert data["status"] == "failed" and data["has_report"] is False
    assert "detection" in data["error"]
    assert request(http, "/api/job/" + directory.name + "/report")[0] == 500
    job = live_job("20261103-123233-canary-memory", returncode=0)
    job["out_dir"].mkdir()
    (job["out_dir"] / "report.json").write_text(json.dumps(report), encoding="utf-8")
    assert srv.job_summary(job)["status"] == "failed"


@pytest.mark.parametrize("path", ["/api/job?id=../secret", "/api/job/%2e%2e/report",
    "/api/job/good%2F..%2Fsecret/report", "/api/job/good/report/extra"])
def test_unsafe_ids_are_rejected(http, path):
    assert request(http, path)[0] == 404


def test_symlink_outside_run_is_rejected(http, isolated):
    outside = isolated / "outside"
    outside.mkdir()
    (outside / "report.json").write_text(json.dumps(REPORT), encoding="utf-8")
    directory = write_run("20261103-123232-canary-memory", report=None)
    try:
        (directory / "result").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Symlink creation unavailable")
    assert request(http, "/api/job/" + directory.name + "/report")[0] == 404


def test_stop_remains_stopped_with_fixed_elapsed_and_persistent_state(http, monkeypatch):
    job = live_job("20261103-123232-canary-memory")
    monkeypatch.setattr(srv.time, "time", lambda: 112.0)
    status, stopped = request(http, "/api/stop", {"id": job["id"]})
    assert status == 200 and stopped["status"] == "stopped"
    monkeypatch.setattr(srv.time, "time", lambda: 999.0)
    summary = srv.job_summary(job)
    assert summary["status"] == "stopped" and summary["elapsed"] == 12
    persisted = json.loads(job["state_file"].read_text())
    assert persisted["status"] == "stopped" and persisted["returncode"] == -15
    srv.JOBS.clear()
    assert request(http, "/api/job?id=" + job["id"])[1]["status"] == "stopped"


def test_stop_and_watcher_can_reap_same_process_without_deadlock(http):
    job = live_job("20261103-123232-canary-memory")
    # A plain sleeping Python process verifies Popen.wait/terminate concurrency.
    # It never imports the model toolkit.
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
    job["proc"] = process
    watcher = threading.Thread(target=srv._watch_job, args=(job,), daemon=True)
    watcher.start()
    try:
        status, stopped = request(http, "/api/stop", {"id": job["id"]})
        watcher.join(timeout=3)
        assert status == 200 and stopped["status"] == "stopped"
        assert not watcher.is_alive() and process.poll() is not None
        assert srv.job_summary(job)["status"] == "stopped"
        assert json.loads(job["state_file"].read_text())["status"] == "stopped"
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=3)


def test_exit_error_and_missing_report_do_not_look_completed(isolated, monkeypatch):
    monkeypatch.setattr(srv.time, "time", lambda: 112.0)
    job = live_job("20261103-123232-canary-memory", returncode=3)
    summary = srv.job_summary(job)
    assert summary["status"] == "failed" and "退出码 3" in summary["error"]
    assert summary["elapsed"] == 12 and "RuntimeError" in summary["log_tail"]
    monkeypatch.setattr(srv.time, "time", lambda: 999.0)
    assert srv.job_summary(job)["elapsed"] == 12
    empty = live_job("20261103-123233-canary-memory", returncode=0)
    assert srv.job_summary(empty)["status"] == "failed"
    assert "报告不可用" in srv.job_summary(empty)["error"]


def test_completed_job_is_persisted_without_browser_polling(isolated, monkeypatch):
    job = live_job("20261103-123232-canary-memory", returncode=0)
    job["out_dir"].mkdir()
    (job["out_dir"] / "report.json").write_text(json.dumps(REPORT), encoding="utf-8")
    monkeypatch.setattr(srv.time, "time", lambda: 125.4)
    srv._watch_job(job)
    persisted = json.loads(job["state_file"].read_text())
    assert persisted["status"] == "done" and persisted["finished"] == 125.4
    monkeypatch.setattr(srv.time, "time", lambda: 9999)
    assert srv.job_summary(job)["elapsed"] == 25.4
    srv.JOBS.clear()
    restored = srv.job_summary(srv.lookup_job(job["id"]))
    assert restored["status"] == "done" and restored["report"]["alpha"] == 0.05


@pytest.mark.parametrize("body", [[], {"method": "canary_memory", "seed": -1},
    {"method": "canary_memory", "fraction": float("nan")},
    {"method": "canary_memory", "overrides": 1}])
def test_malformed_inputs_are_json_errors(http, body):
    assert request(http, "/api/run", body)[0] == 400


def test_spawn_failure_is_persisted_and_visible(http, monkeypatch):
    runtime = {"python": "/fake/python", "model": {"name": "/fake/model"}}
    monkeypatch.setattr(srv, "normalize_runtime", lambda *args: runtime)
    monkeypatch.setattr(srv, "check_runtime", lambda *args: (None, {}))
    monkeypatch.setattr(srv, "build_config", lambda *args: {})
    def fail_spawn(*args, **kwargs):
        raise OSError("permission denied")
    monkeypatch.setattr(srv.subprocess, "Popen", fail_spawn)
    status, response = request(http, "/api/run", {"method": "canary_memory"})
    assert status == 500 and response["status"] == "failed"
    assert "permission denied" in response["error"]
    srv.JOBS.clear()
    _, data = request(http, "/api/job?id=" + response["id"])
    assert data["status"] == "failed" and "permission denied" in data["error"]


def test_successful_launch_uses_unique_id_and_recovers_report(http, monkeypatch):
    runtime = {"python": "/fake/python", "model": {"name": "/fake/model"}}
    monkeypatch.setattr(srv, "normalize_runtime", lambda *args: runtime)
    monkeypatch.setattr(srv, "check_runtime", lambda *args: (None, {}))
    monkeypatch.setattr(srv, "build_config", lambda *args: {})
    def successful_spawn(command, **kwargs):
        out_dir = srv.TOOLKIT / command[command.index("--out") + 1]
        out_dir.mkdir()
        (out_dir / "report.json").write_text(json.dumps(REPORT), encoding="utf-8")
        return Process(0)
    monkeypatch.setattr(srv.subprocess, "Popen", successful_spawn)
    status, first = request(http, "/api/run", {"method": "canary_memory"})
    assert status == 200
    _, summary = request(http, "/api/job?id=" + first["id"])
    assert summary["status"] == "done" and summary["has_report"]
    output_dir = "toolkit/work/toolkit_runs/teaching/day one"
    status, second = request(http, "/api/run", {"method": "canary_memory", "output_dir": output_dir})
    assert status == 200 and second["id"] != first["id"]
    assert second["out_dir"] == f"{output_dir}/{second['id']}/result"
    assert (srv.ROOT / second["out_dir"] / "report.json").is_file()
    assert (srv.ROOT / second["out_dir"]).parent.joinpath("run.log").is_file()
    srv.job_summary(srv.JOBS[second["id"]])
    srv.JOBS.clear()
    _, full = request(http, "/api/job/" + first["id"] + "/report")
    assert full == REPORT
    _, full = request(http, "/api/job/" + second["id"] + "/report")
    assert full == REPORT
    _, history = request(http, "/api/history")
    assert {job["id"]: job["out_dir"] for job in history["jobs"]} == {
        first["id"]: first["out_dir"], second["id"]: second["out_dir"]}


def test_invalid_and_symlinked_output_targets_do_not_launch(http, monkeypatch):
    def unexpected_preflight(*args):
        pytest.fail("invalid output path reached experiment preflight")

    monkeypatch.setattr(srv, "normalize_runtime", unexpected_preflight)
    outside = srv.ROOT / "outside"
    outside.mkdir()
    default = srv.RUNS.relative_to(srv.ROOT).as_posix()
    existing = write_run("20261102-000000-canary-memory")
    paths = ["/tmp/example", default + "/../elsewhere", default + "suffix",
             default + "/" + existing.name + "/nested", [default]]
    try:
        (srv.RUNS / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pass  # Directory symlinks may require special privileges on Windows.
    else:
        paths.append(default + "/link/nested")
    for value in paths:
        status, response = request(http, "/api/run", {"method": "canary_memory", "output_dir": value})
        assert status == 400 and "目标路径" in response["error"], value
    assert not list(outside.iterdir())
