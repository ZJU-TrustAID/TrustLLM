"""A hub-only checkout can discover and install a chapter on first start."""
from __future__ import annotations

import subprocess
import socket
import time
import json
from pathlib import Path

from fastapi.testclient import TestClient

from trustllm_hub.app import create_app
from trustllm_hub.chapter_source import ChapterSourceError, ChapterSourceManager
from trustllm_hub.config import HubConfig


MANIFEST = """\
chapter: 6
title: Test chapter
toolkit: hallullm
name: HalluLLM
version: 1.0.2
setup:
  conda_env: hallullm-test
  script: setup.sh
frontend:
  mode: proxy
  server:
    command: ["{python}", web_demo/server.py, "{port}"]
    port: 8781
    ready_path: /api/health
backend:
  command: [python, -m, hallullm.hub_adapter]
models:
  - role: default
    title: Test model
    accepts: [hf]
    default: {source: hf, repo: org/model}
params: []
results: {}
"""


def _git(directory, *args):
    return subprocess.run(["git", *args], cwd=directory, check=True, capture_output=True, text=True)


def test_hub_clones_installs_and_starts_only_on_first_start(tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    manifest_text = MANIFEST.replace("port: 8781", f"port: {port}")
    remote = tmp_path / "remote"
    remote.mkdir()
    _git(remote, "init", "-b", "main")
    _git(remote, "config", "user.name", "Test")
    _git(remote, "config", "user.email", "test@example.org")
    (remote / "chapter.yaml").write_text(manifest_text, encoding="utf-8")
    (remote / "setup.sh").write_text("#!/bin/sh\necho '[hub-stage] 4'\nsleep 0.4\ntouch env-ready\n", encoding="utf-8")
    (remote / "web_demo").mkdir()
    (remote / "web_demo" / "server.py").write_text(
        "from http.server import BaseHTTPRequestHandler, HTTPServer\n"
        "import sys\n"
        "class Handler(BaseHTTPRequestHandler):\n"
        "    def do_GET(self):\n"
        "        self.send_response(200)\n"
        "        self.end_headers()\n"
        "        self.wfile.write(b'ok')\n"
        "HTTPServer(('127.0.0.1', int(sys.argv[1])), Handler).serve_forever()\n",
        encoding="utf-8",
    )
    _git(remote, "add", ".")
    _git(remote, "commit", "-m", "initial")

    root = tmp_path / "checkout"
    catalog = root / "hub" / "catalog" / "hallullm"
    catalog.mkdir(parents=True)
    (catalog / "chapter.yaml").write_text(manifest_text, encoding="utf-8")
    fake_conda = root / "fake-conda"
    fake_conda.write_text(
        f"#!/bin/sh\nif [ -f '{root / 'HalluLLM' / 'env-ready'}' ]; then "
        "printf '{\"envs\":[\"/tmp/hallullm-test\"]}\\n'; "
        "else printf '{\"envs\":[]}\\n'; fi\n",
        encoding="utf-8",
    )
    fake_conda.chmod(0o755)
    config = HubConfig(root, root / "hub", {
        "chapter_dirs": ["."],
        "chapter_sources": {"hallullm": {"directory": "HalluLLM", "url": str(remote), "branch": "main"}},
        "workspace_dir": "workspace",
        "conda_bin": str(fake_conda),
    })
    with TestClient(create_app(config)) as client:
        chapters = client.get("/api/chapters").json()
        assert [chapter["toolkit"] for chapter in chapters] == ["hallullm"]
        assert not (root / "HalluLLM").exists()
        assert not (root / "workspace" / "HalluLLM").exists()
        base = "/api/chapters/hallullm/server"
        for _ in range(2):
            assert client.post(base + "/start?background=true", json={}).json()["state"] == "installing"
        steps = set()
        for _ in range(200):
            status = client.get(base).json()
            if status["state"] in ("failed", "ready"):
                break
            steps.add(status["progress"]["step"])
            time.sleep(0.05)
        assert status["state"] == "ready", status
        assert 4 in steps
        assert not (root / "workspace" / "HalluLLM").exists()
        assert (root / "workspace" / "frontend_servers" / "hallullm.log").exists()
        assert client.get(base + "/install-log").text.count("[hub-stage] 4") == 1
        assert (root / "HalluLLM" / "env-ready").is_file()
        installed_at = (root / "HalluLLM" / "env-ready").stat().st_mtime_ns
        assert (root / "HalluLLM" / ".git").is_dir()
        assert client.post("/api/chapters/hallullm/server/start", json={}).status_code == 200
        assert client.get("/api/chapters/hallullm/server").json()["state"] == "ready"
        assert (root / "HalluLLM" / "env-ready").stat().st_mtime_ns == installed_at


def test_existing_non_chapter_directory_is_preserved(tmp_path):
    root = tmp_path / "checkout"
    destination = root / "HalluLLM"
    destination.mkdir(parents=True)
    (destination / "keep.txt").write_text("mine", encoding="utf-8")
    config = HubConfig(root, root / "hub", {
        "chapter_sources": {"hallullm": {"directory": "HalluLLM", "url": "unused"}},
    })
    try:
        ChapterSourceManager(config).ensure("hallullm")
    except ChapterSourceError as exc:
        assert "chapter.yaml" in str(exc)
    else:
        raise AssertionError("expected a safe failure")
    assert (destination / "keep.txt").read_text(encoding="utf-8") == "mine"


def test_release_catalog_displays_six_chapters_without_local_sources(tmp_path):
    hub_dir = Path(__file__).resolve().parents[1]
    data = json.loads((hub_dir / "hub.config.json").read_text())
    config = HubConfig(tmp_path, hub_dir, data)
    with TestClient(create_app(config)) as client:
        for lang in ("zh", "en"):
            response = client.get(f"/api/chapters?lang={lang}")
            assert response.status_code == 200
            chapters = response.json()
            assert {c["toolkit"] for c in chapters} == {
                "hallullm", "jailbreak", "alignment", "unlearning", "guardrail", "marksec", "datamark",
            }
            assert all(c["enabled"] and c["frontend"]["url"] for c in chapters)
    assert not any((tmp_path / source["directory"]).exists() for source in data["chapter_sources"].values())


def test_source_reuses_legacy_directory_without_cloning(tmp_path):
    legacy = tmp_path / "hallucination"
    legacy.mkdir()
    _git(legacy, "init", "-b", "main")
    (legacy / "chapter.yaml").write_text(MANIFEST)
    config = HubConfig(tmp_path, tmp_path / "hub", {
        "chapter_sources": {"hallullm": {"directory": "HalluLLM", "url": "unused"}},
    })
    assert ChapterSourceManager(config).ensure("hallullm").directory == legacy
    assert not (tmp_path / "HalluLLM").exists()


def test_workspace_checkout_is_ignored(tmp_path):
    old = tmp_path / "workspace" / "HalluLLM"
    old.mkdir(parents=True)
    _git(old, "init", "-b", "main")
    (old / "chapter.yaml").write_text(MANIFEST)
    config = HubConfig(tmp_path, tmp_path / "hub", {
        "chapter_dirs": [".", "workspace"],
        "chapter_sources": {"hallullm": {"directory": "HalluLLM", "url": "unused"}},
    })
    assert config.find_chapter_dir("hallullm") is None
