"""Per-run alpha reaches the worker; invalid input cannot dispatch model work."""
from __future__ import annotations

import importlib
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


@pytest.fixture(params=["serve.server", "toolkit_server"])
def api(request, tmp_path, monkeypatch, install_corpus):
    module = importlib.import_module(request.param)
    toolkit = tmp_path / "toolkit"
    toolkit.mkdir()
    monkeypatch.setattr(module, "ROOT", tmp_path if module is srv else toolkit)
    if module is srv:
        monkeypatch.setattr(module, "TOOLKIT", toolkit)
    monkeypatch.setattr(module, "RUNS", toolkit / "work/toolkit_runs")
    monkeypatch.setattr(module, "JOBS", {})
    monkeypatch.setattr(module, "STOPPING", threading.Event())
    base = toolkit / "base.json"
    base.write_text(json.dumps({"audit": {"fpr": 0.05}, "model": {}, "methods": {},
                                "dataset": install_corpus(toolkit)}))
    monkeypatch.setattr(module, "BASE_CONFIG", base)
    monkeypatch.setattr(module, "RADIO_CONFIG", base)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield module, f"http://127.0.0.1:{httpd.server_address[1]}", base
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=2)
    for job in module.JOBS.values():
        proc = job.get("proc")
        if proc is not None:
            terminate_worker(proc, timeout=0.2)


def post(base, payload):
    req = urllib.request.Request(base + "/api/run", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        response = urllib.request.urlopen(req, timeout=5)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, json.loads(response.read())


@pytest.mark.parametrize("alpha", [True, False, None, 0, 1, -0.01, 1.01,
                                    float("nan"), float("inf"), -float("inf"),
                                    "invalid", [], {}])
def test_invalid_alpha_rejected_before_runtime_or_spawn(api, monkeypatch, alpha):
    module, base, _ = api

    def forbidden(*args, **kwargs):
        raise AssertionError("Invalid alpha attempted runtime work")

    monkeypatch.setattr(module, "normalize_runtime", forbidden)
    monkeypatch.setattr(module, "check_runtime", forbidden)
    monkeypatch.setattr(module, "spawn_worker", forbidden)
    status, body = post(base, {"method": "canary_memory", "alpha": alpha})
    assert status == 400 and body.get("error")
    assert module.JOBS == {} and not module.RUNS.exists()


@pytest.mark.parametrize("fraction", [1, 2, -0.1])
def test_doublei_invalid_fraction_rejected_before_model_work(api, monkeypatch, fraction):
    module, base, _ = api

    def forbidden(*args, **kwargs):
        raise AssertionError("Invalid mixed-training fraction attempted model work")

    monkeypatch.setattr(module, "normalize_runtime", forbidden)
    status, body = post(base, {"method": "trigger_behavior", "fraction": fraction})
    assert status == 400 and "ρ" in body["error"]
    assert module.JOBS == {}


@pytest.mark.parametrize("payload_alpha, expected_alpha, verdict", [
    ({}, 0.01, "clean"),
    ({"alpha": 0.025}, 0.025, "watermarked"),
])
def test_selected_alpha_is_read_from_persisted_config_by_new_worker(
        api, monkeypatch, payload_alpha, expected_alpha, verdict):
    module, base, source = api
    source_bytes = source.read_bytes()
    runtime = {"python": sys.executable, "offline": True, "model": {
        "name": "test-model", "device": "cpu", "dtype": "float32",
        "use_chat_template": False, "finetune": "lora", "lora_r": 4,
        "lora_alpha": 8, "lora_dropout": 0, "gradient_checkpointing": False,
    }}
    monkeypatch.setattr(module, "normalize_runtime", lambda *args: runtime)
    monkeypatch.setattr(module, "check_runtime", lambda *args: (None, {}))
    worker_root = module.TOOLKIT if module is srv else module.ROOT
    processes = []

    def launch(command, **kwargs):
        config = worker_root / command[command.index("--config") + 1]
        output = worker_root / command[command.index("--out") + 1]
        code = (
            "import json,sys; from pathlib import Path; "
            "cfg=json.loads(Path(sys.argv[1]).read_text()); "
            "alpha=cfg['audit']['fpr']; p=.01835; out=Path(sys.argv[2]); "
            "out.mkdir(parents=True); "
            "(out/'report.json').write_text(json.dumps({'detection':{"
            "'p_value':p,'alpha':alpha,'decision':'watermarked' if p<alpha else 'clean'}}))"
        )
        proc = spawn_worker([sys.executable, "-c", code, str(config), str(output)], **kwargs)
        processes.append(proc)
        return proc

    monkeypatch.setattr(module, "spawn_worker", launch)
    status, body = post(base, {"method": "canary_memory", **payload_alpha})
    assert status == 200, body
    job = module.JOBS[body["id"]]
    until = time.monotonic() + 5
    while job.get("finished") is None and time.monotonic() < until:
        time.sleep(0.01)
    assert job["status"] == "done"
    assert len(processes) == 1 and processes[0].returncode == 0
    cfg = json.loads((job["out_dir"].parent / "config.json").read_text())
    assert cfg["audit"]["fpr"] == expected_alpha
    with urllib.request.urlopen(base + f"/api/job/{body['id']}/report", timeout=5) as response:
        det = json.loads(response.read())["detection"]
    assert det["alpha"] == expected_alpha and det["decision"] == verdict
    assert det["p_value"] == 0.01835
    assert source.read_bytes() == source_bytes
