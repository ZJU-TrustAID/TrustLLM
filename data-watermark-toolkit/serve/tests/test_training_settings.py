"""Live training settings are reflected in the worker configuration and archive."""

import json
import threading
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from serve import server as srv
from toolkit_server import make_config, training_values


@pytest.fixture
def address():
    with ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler) as http:
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{http.server_address[1]}"
        finally:
            http.shutdown()
            thread.join()


def call(address, path, payload=None):
    request = Request(address + path, data=None if payload is None else json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    try:
        response = urlopen(request, timeout=5)
    except HTTPError as exc:
        response = exc
    with response:
        return response.status, json.load(response)


def test_method_meta_exposes_actual_training_defaults(address):
    status, meta = call(address, "/api/meta")
    assert status == 200
    defaults = {"canary_memory": (3, 1e-4, 2048), "version_pair": (3, 1e-4, 512),
                "fictitious_knowledge": (5, 2e-4, 512), "token_statistics": (4, 5e-5, 384),
                "trigger_behavior": (3, 2e-4, 384)}
    for method, (epochs, lr, length) in defaults.items():
        assert meta["methods"][method]["training_defaults"] == {
            "epochs": epochs, "lr": lr, "max_length": length, "batch_size": 2, "grad_accum": 2,
        }


@pytest.mark.parametrize("train", [None, [], {"bad": 8}, {"epochs": True}, {"epochs": 1.25},
                                   {"max_length": 1}, {"max_length": float("nan")},
                                   {"batch_size": 0}, {"batch_size": "2"}, {"grad_accum": -1},
                                   {"lr": 0.0}, {"lr": float("inf")}])
def test_rejects_invalid_training_before_checking_runtime(address, monkeypatch, train):
    monkeypatch.setattr(srv, "check_runtime", lambda *_: pytest.fail("invalid input reached dependency check"))
    status, data = call(address, "/api/run", {"method": "canary_memory", "train": train})
    assert status == 400 and "参数错误" in data["error"]


@pytest.mark.parametrize("builder", [srv.build_config, make_config])
def test_training_controls_merge_with_legacy_method_overrides(builder):
    overrides = {"lr": 0.005, "max_length": 64, "epochs": 5, "private_versions": 7}
    partial_train = {"lr": 0.001, "max_length": 600, "batch_size": 1, "grad_accum": 4}
    config = builder("version_pair", 1, overrides, train=partial_train)
    assert config["methods"]["version_pair"]["private_versions"] == 7
    assert training_values(config, "version_pair") == {"epochs": 5, **partial_train}
    assert config["train"]["batch_size"] == 1 and config["train"]["grad_accum"] == 4
    with pytest.raises(ValueError, match="大于窗口"):
        builder("token_statistics", 1, {"window_k": 6}, train={"max_length": 6})


def test_run_records_effective_training_values(address, monkeypatch, tmp_path):
    dataset_paths, summary = srv.datasets.resolve_selection("builtin", srv.TOOLKIT, srv.BASE_CONFIG)
    monkeypatch.setattr(srv.datasets, "resolve_selection", lambda *_: (dataset_paths, summary))
    monkeypatch.setattr(srv, "ROOT", tmp_path)
    monkeypatch.setattr(srv, "TOOLKIT", tmp_path / "toolkit")
    monkeypatch.setattr(srv, "RUNS", srv.TOOLKIT / "work" / "toolkit_runs")
    monkeypatch.setattr(srv, "JOBS", {})
    runtime = srv.normalize_runtime({"offline": False, "model": {
        "name": "HuggingFaceTB/SmolLM2-135M-Instruct", "device": "cpu",
    }})
    monkeypatch.setattr(srv, "normalize_runtime", lambda *_: runtime)
    monkeypatch.setattr(srv, "check_runtime", lambda *_: (None, {}))
    monkeypatch.setattr(srv, "resolve_runtime_device", lambda *_: None)

    def prevent_training(*args, **kwargs):
        raise OSError("test stops before starting the worker")

    monkeypatch.setattr(srv, "spawn_worker", prevent_training)
    effective = {"epochs": 3, "lr": 0.002, "max_length": 650, "batch_size": 1, "grad_accum": 4}
    status, response = call(address, "/api/run", {"method": "version_pair",
                                                 "overrides": {"epochs": 7}, "train": effective})
    assert status == 500 and "test stops" in response["error"]
    job = srv.RUNS / response["id"]
    with (job / "config.json").open(encoding="utf-8") as saved:
        assert training_values(json.load(saved), "version_pair") == effective
    with (job / "runtime.json").open(encoding="utf-8") as saved:
        assert json.load(saved)["training"] == effective
