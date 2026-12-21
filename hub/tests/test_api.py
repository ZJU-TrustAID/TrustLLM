"""HTTP API end-to-end over a fake chapter (registry → YAML → run → result)."""
from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from trustllm_hub.app import create_app

from conftest import make_snapshot, sample_run_config


@pytest.fixture
def client(hub_env) -> TestClient:
    return TestClient(create_app(hub_env))


def test_hub_info_and_chapters(client: TestClient) -> None:
    info = client.get("/api/hub-info").json()
    assert info["version"]
    chapters = client.get("/api/chapters").json()
    assert len(chapters) == 1
    assert chapters[0]["toolkit"] == "fakekit"
    assert chapters[0]["enabled"] is True


def test_yaml_compose_and_reject(client: TestClient) -> None:
    response = client.post("/api/yaml", json=sample_run_config())
    assert response.status_code == 200
    payload = response.json()
    assert "toolkit: fakekit" in payload["yaml"]
    assert payload["config"]["models"]["default"]["repo"] == "org/model"

    bad = sample_run_config()
    bad["models"] = {}
    assert client.post("/api/yaml", json=bad).status_code == 400
    assert client.post("/api/yaml", json={"version": 2}).status_code == 400
    assert client.post("/api/yaml", json=sample_run_config(toolkit="ghost")).status_code == 404


def test_model_validate_endpoint(client: TestClient) -> None:
    response = client.post(
        "/api/models/validate",
        json={"entry": {"source": "hf", "repo": "org/model"}, "toolkit": "fakekit", "role": "default"},
    )
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_model_validate_invalid_repo_language(client: TestClient) -> None:
    payload = {"entry": {"source": "hf", "repo": "org/bad name"}}
    headers = {"X-TrustLLM-Lang": "en"}
    report = client.post("/api/models/validate", json=payload, headers=headers).json()
    assert report["ok"] is False
    assert report["checks"] == [
        {"name": "Repo ID format", "ok": False, "detail": ""},
        {"name": "Local copy", "ok": True, "detail": "Not downloaded"},
    ]

    zh = client.post("/api/models/validate?lang=zh", json=payload, headers=headers).json()
    assert [check["name"] for check in zh["checks"]] == ["仓库 ID 格式", "本地副本"]
    assert zh["checks"][-1]["detail"] == "未下载"


def test_model_validate_local_english(client: TestClient, tmp_path: Path) -> None:
    path = make_snapshot(tmp_path, "org/model")
    report = client.post(
        "/api/models/validate?lang=en", json={"entry": {"source": "local_path", "path": str(path)}}
    ).json()
    assert report["ok"] is True
    assert report["summary"] == "Local model · model"
    assert report["checks"][0] == {"name": "Directory exists", "ok": True, "detail": str(path)}
    assert report["checks"][-1]["name"] == "Weight shard index"
    assert "single weight file" in report["checks"][-1]["detail"]


@pytest.mark.parametrize("entry", [
    {"source": "local_path"},
    {"source": "local_path", "path": ""},
    {"source": "local_path", "path": "  \t "},
    {"source": "hf", "repo": "  "},
])
def test_model_validate_rejects_empty_target(client: TestClient, entry: dict) -> None:
    response = client.post("/api/models/validate", json={"entry": entry})
    assert response.status_code == 400
    assert "detail" in response.json()
    assert "checks" not in response.json()


def test_model_snapshot_endpoints(client: TestClient, hub_env) -> None:
    roots = hub_env.model_roots
    entry = {"source": "hf", "repo": "org/model"}

    # Not downloaded yet: the chapters fetch it to models/<org>/<name>.
    assert client.get("/api/models/resolve", params={"repo": "org/model"}).json() == {
        "repo": "org/model", "local": False, "target": str(roots[0] / "org" / "model"),
    }
    info = client.post("/api/models/validate", json={"entry": entry}).json()["checks"][-1]
    assert info["ok"] is True and "未下载" in info["detail"]
    assert client.get("/api/models/resolve", params={"repo": "not a repo"}).json() == {
        "repo": "not a repo", "local": False,
    }

    snapshot = make_snapshot(roots[0], "org/model").resolve()
    assert client.get("/api/models/resolve", params={"repo": "org/model"}).json() == {
        "repo": "org/model", "local": True, "path": str(snapshot),
    }
    info = client.post("/api/models/validate", json={"entry": entry}).json()["checks"][-1]
    assert info["ok"] is True and str(snapshot) in info["detail"]

    # The dropdown covers both layouts; two-level entries are named org/name.
    flat = make_snapshot(roots[0], "flat-model").resolve()
    assert client.get("/api/models/local").json() == [
        {"name": "flat-model", "path": str(flat)},
        {"name": "org/model", "path": str(snapshot)},
    ]


def test_full_run_flow(client: TestClient) -> None:
    started = client.post("/api/runs", json={"config": sample_run_config()})
    assert started.status_code == 200
    session = started.json()["session"]

    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        status = client.get(f"/api/runs/{session}").json()
        if status["state"] != "running":
            break
        time.sleep(0.1)
    assert status["state"] == "succeeded"

    logs = client.get(f"/api/runs/{session}/logs").json()
    assert "fake adapter start" in logs["text"]

    result = client.get(f"/api/runs/{session}/result").json()
    assert result["result"]["summary"].startswith("fake ok")

    artifact = client.get(f"/api/runs/{session}/artifacts/report.md")
    assert artifact.status_code == 200 and "Fake report" in artifact.text
    assert client.get(f"/api/runs/{session}/artifacts/../config.yaml").status_code in {400, 404}

    history = client.get("/api/runs").json()
    assert any(item["session"] == session for item in history)


def test_run_with_yaml_text(client: TestClient) -> None:
    yaml_text = client.post("/api/yaml", json=sample_run_config(fail=True)).json()["yaml"]
    started = client.post("/api/runs", json={"yaml": yaml_text})
    session = started.json()["session"]
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        status = client.get(f"/api/runs/{session}").json()
        if status["state"] != "running":
            break
        time.sleep(0.1)
    assert status["state"] == "failed"
    assert status["exit_code"] == 3


def test_unknown_session_404(client: TestClient) -> None:
    assert client.get("/api/runs/ghost").status_code == 404


def test_chapter_server_unsupported(client: TestClient) -> None:
    # fakekit has no frontend.server → status reports unsupported; start returns 502.
    status = client.get("/api/chapters/fakekit/server").json()
    assert status == {"supported": False, "state": "unsupported"}
    assert client.post("/api/chapters/fakekit/server/start").status_code == 502
