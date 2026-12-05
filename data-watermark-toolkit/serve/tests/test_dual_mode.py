"""HTTP contracts for read-only replay and lightweight live status.

The tests exercise the real request handler. They never start a model or an
experiment and use temporary corpora when checking dataset previews.
"""
from __future__ import annotations

import builtins
import json
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from serve import server as srv


CHAPTER = Path(__file__).resolve().parents[2]
REPLAY = CHAPTER / "demo/llm/webdemo/real_demo.json"


@pytest.fixture()
def http():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
    thread = threading.Thread(target=lambda: httpd.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=2)


def _request(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=5) as response:
            return response.status, response.read(), response.headers
    except urllib.error.HTTPError as response:
        return response.code, response.read(), response.headers


def _json(base, path):
    status, body, _ = _request(base, path)
    return status, json.loads(body.decode("utf-8"))


def test_replay_returns_the_current_complete_snapshot(http):
    status, replay = _json(http, "/api/replay")
    assert status == 200
    assert replay == json.loads(REPLAY.read_text(encoding="utf-8"))
    assert len(replay["methods"]) == 5
    conditions = [condition for method in replay["methods"].values()
                  for condition in method["conditions"].values()]
    assert len(conditions) == 15
    for condition in conditions:
        seeds = [point["seed"] for point in condition["seeds"]]
        assert 42 in seeds and len(seeds) == len(set(seeds))


def test_replay_uses_each_recorded_threshold_for_decisions_and_details(http):
    status, replay = _json(http, "/api/replay")
    assert status == 200
    for method_id, method in replay["methods"].items():
        expected_alpha = 1e-8 if method_id == "trigger_behavior" else 0.01
        for record in method["conditions"].values():
            assert record["alpha"] == record["detail"]["alpha"] == expected_alpha
            assert record["provenance"]["source_alpha"] == expected_alpha
            expected_decision = None if record["p"] is None else (
                "watermarked" if record["p"] < expected_alpha else "clean")
            assert record["decision"] == expected_decision


class _Process:
    def __init__(self, returncode):
        self.returncode = returncode

    def poll(self):
        return self.returncode


def _post_json(base, path, payload):
    request = urllib.request.Request(
        base + path, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as response:
        return response.code, json.load(response)


@pytest.mark.parametrize("returncode,final_status", [(0, "done"), (1, "failed")])
def test_finished_job_does_not_block_next_submission_and_remains_readable(
        http, monkeypatch, tmp_path, returncode, final_status):
    old_job = {"id": "previous", "status": "running", "proc": _Process(returncode),
               "method": "canary_memory", "fraction": 0.5, "seed": 0,
               "started": time.time(), "out_dir": tmp_path / "result",
               "log_file": tmp_path / "run.log", "command": "previous experiment"}
    if returncode == 0:
        old_job["out_dir"].mkdir()
        (old_job["out_dir"] / "report.json").write_text(json.dumps({
            "method": "canary_memory", "fraction": 0.5, "seed": 0,
            "model": "/test/model", "elapsed_sec": 0.1,
            "detection": {"p_value": 0.5, "alpha": 0.01, "decision": "clean",
                          "score": 0.0, "n": 10},
        }), encoding="utf-8")
    monkeypatch.setattr(srv, "JOBS", {"previous": old_job})
    monkeypatch.setattr(srv, "ROOT", tmp_path)
    monkeypatch.setattr(srv, "RUNS", tmp_path / "toolkit" / "work" / "toolkit_runs")

    def reject_runtime(*args, **kwargs):
        # Reaching runtime validation proves the cached old status did not
        # reject this submission, while preventing any model process start.
        raise ValueError("runtime validation reached")

    monkeypatch.setattr(srv, "normalize_runtime", reject_runtime)
    status, payload = _post_json(http, "/api/run", {"method": "canary_memory"})
    assert status == 400
    assert "runtime validation reached" in payload["error"]
    assert srv.JOBS["previous"] is old_job
    status, previous = _json(http, "/api/job?id=previous")
    assert status == 200
    assert previous["status"] == final_status
    assert previous["has_report"] is (returncode == 0)


def test_live_process_blocks_submission_even_if_cached_status_says_done(http, monkeypatch):
    monkeypatch.setattr(srv, "JOBS", {"previous": {
        "id": "previous", "status": "done", "proc": _Process(None)}})

    def forbidden(*args, **kwargs):
        raise AssertionError("A running job must block before runtime validation")

    monkeypatch.setattr(srv, "normalize_runtime", forbidden)
    status, payload = _post_json(http, "/api/run", {"method": "canary_memory"})
    assert status == 409
    assert payload["active"] == "previous"


@pytest.mark.parametrize("process,cached_status,running", [
    (_Process(0), "running", False),
    (_Process(1), "running", False),
    (_Process(None), "done", True),
    (None, "running", False),
])
def test_live_status_reports_actual_process_liveness(http, monkeypatch,
                                                    process, cached_status, running):
    model = "/models/configured-but-not-loaded"
    monkeypatch.setattr(srv, "HUB_CFG", {**srv.HUB_CFG, "model": model})
    monkeypatch.setattr(srv, "JOBS", {"old": {
        "status": cached_status, "proc": process,
        "command": "private command", "out_dir": "/private/run/path",
    }})
    status, payload = _json(http, "/api/real/status")
    assert status == 200
    assert payload["status"] == "ok"
    assert payload["model"] == model
    assert payload["service_mode"] == "worker"
    assert payload["loaded"] is False
    assert payload["load_state"] == "per_job"
    assert payload["job_running"] is payload["worker_running"] is running
    assert {"device", "dtype", "last_used_at", "active_job", "worker_pid"} <= payload.keys()
    assert "private" not in json.dumps(payload)
    # Status is a lightweight observation, not a job/report refresh operation.
    assert srv.JOBS["old"]["status"] == cached_status


@pytest.mark.parametrize("path", ["/api/replay", "/api/real/status", "/api/meta"])
def test_read_only_routes_do_not_import_models_or_start_processes(http, monkeypatch, path):
    real_import = builtins.__import__
    model_packages = {"torch", "transformers", "peft", "bitsandbytes", "accelerate"}

    def guarded_import(name, *args, **kwargs):
        if name.split(".", 1)[0] in model_packages:
            raise AssertionError("Read-only endpoint imported a model dependency: " + name)
        return real_import(name, *args, **kwargs)

    def forbidden(*args, **kwargs):
        raise AssertionError("Read-only endpoint attempted a runtime check or process start")

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    monkeypatch.setattr(srv.subprocess, "Popen", forbidden)
    monkeypatch.setattr(srv, "check_runtime", forbidden)
    status, payload = _json(http, path)
    assert status == 200
    assert "error" not in payload


def _corpora(tmp_path, monkeypatch):
    toolkit = tmp_path / "toolkit"
    data = toolkit / "data"
    data.mkdir(parents=True)
    protected = data / "chosen-protected.jsonl"
    public = data / "chosen-public.jsonl"
    protected_rows = [{"doc_id": f"chosen-{n}", "text": f"Protected example {n}",
                       "internal_path": "/private/source", "extra": "not a preview field"}
                      for n in range(3)]
    public_rows = [{"doc_id": f"mix-{n}", "text": f"Public example {n}"}
                  for n in range(2)]
    for path, rows in ((protected, protected_rows), (public, public_rows)):
        path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    config = toolkit / "config.json"
    config.write_text(json.dumps({"dataset": {
        "path": "data/chosen-protected.jsonl", "mix_path": "data/chosen-public.jsonl"}}),
        encoding="utf-8")
    monkeypatch.setattr(srv, "TOOLKIT", toolkit)
    monkeypatch.setattr(srv, "BASE_CONFIG", config)
    return protected, public, protected_rows


def test_dataset_preview_reads_the_configured_corpora_and_limits_fields(http, tmp_path, monkeypatch):
    _, _, rows = _corpora(tmp_path, monkeypatch)
    status, meta = _json(http, "/api/meta")
    assert status == 200
    assert meta["dataset"] == {
        "protected_count": 3,
        "samples": [{"doc_id": row["doc_id"], "text": row["text"]} for row in rows[:2]],
    }
    assert str(tmp_path) not in json.dumps(meta["dataset"])


def test_dataset_preview_ignores_missing_legacy_public_file(http, tmp_path, monkeypatch):
    _, public, _ = _corpora(tmp_path, monkeypatch)
    public.unlink()
    status, meta = _json(http, "/api/meta")
    assert status == 200 and meta["dataset"]["protected_count"] == 3
    assert "public_count" not in meta["dataset"]


@pytest.mark.parametrize("failure", ["missing_protected", "invalid_jsonl"])
def test_dataset_errors_are_explicit_instead_of_empty_success(http, tmp_path, monkeypatch, failure):
    protected, public, _ = _corpora(tmp_path, monkeypatch)
    if failure == "missing_protected":
        protected.unlink()
    elif failure == "missing_public":
        public.unlink()
    else:
        protected.write_text("not a JSON record\n", encoding="utf-8")
    status, payload = _json(http, "/api/meta")
    assert status in (200, 400, 404, 500)
    error = payload.get("error") or payload.get("dataset", {}).get("error")
    assert isinstance(error, str) and error.strip()


@pytest.mark.parametrize("filename,content_type", [
    ("mode.js", "application/javascript"),
    ("preset.js", "application/javascript"),
    ("results.js", "application/javascript"),
    ("methods.js", "application/javascript"),
    ("methods.css", "text/css"),
    ("preset.css", "text/css"),
])
def test_new_static_resources_are_served_exactly(http, filename, content_type):
    status, body, headers = _request(http, "/static/" + filename)
    assert status == 200
    assert body == (CHAPTER / "serve/static" / filename).read_bytes()
    assert headers.get("Content-Type", "").startswith(content_type)


@pytest.mark.parametrize("path", [
    "/static/../../toolkit/configs/real_qwen35.json",
    "/static/%2e%2e/server.py",
    "/static/server.py",
    "/api/replay/../../toolkit/configs/real_qwen35.json",
    "/api/config?path=/etc/passwd",
    "/api/file?path=/etc/passwd",
])
def test_read_only_endpoints_do_not_add_arbitrary_file_access(http, path):
    status, _ = _json(http, path)
    assert status == 404


def test_replay_query_cannot_select_another_file(http):
    status, replay = _json(http, "/api/replay?path=/etc/passwd&file=chapter.yaml")
    assert status == 200
    assert replay == json.loads(REPLAY.read_text(encoding="utf-8"))
