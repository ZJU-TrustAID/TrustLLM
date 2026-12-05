"""Console routing, configuration and subprocess lifecycle; no GPU required."""
import importlib.util
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import signal
import sys
import threading
from urllib.request import Request, urlopen

import pytest

spec = importlib.util.spec_from_file_location("alignment_console_server", Path(__file__).parents[1] / "docs/server.py")
server = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = server
spec.loader.exec_module(server)


class ControlledProcess:
    """Hold stdout open until the test explicitly finishes the process."""
    pid = 12345

    def __init__(self):
        self.finished = threading.Event()
        self.returncode = None
        self.stdout = self.lines()

    def lines(self):
        yield "training started\n"
        assert self.finished.wait(5)

    def poll(self):
        return self.returncode

    def wait(self):
        assert self.finished.wait(5)
        return self.returncode

    def finish(self, code):
        self.returncode = code
        self.finished.set()


@pytest.fixture
def manager(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "PROJECT_ROOT", tmp_path)
    manager = server.TrainingManager()
    # Keep reader thread handles so completion assertions do not rely on sleeps.
    readers = []
    real_thread = threading.Thread

    def thread_factory(*args, **kwargs):
        thread = real_thread(*args, **kwargs)
        readers.append(thread)
        return thread

    monkeypatch.setattr(server.threading, "Thread", thread_factory)
    manager.readers = readers
    return manager


PAYLOAD = {"workflow": "sft", "model_source": "huggingface", "model": "test/model"}


def test_training_interpreter_selection(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("ALIGNMENT_PYTHON", raising=False)
    assert server.resolve_training_python() == sys.executable
    local_python = tmp_path / ".venv/bin/python"
    local_python.parent.mkdir(parents=True)
    local_python.touch()
    # A leftover local venv must not silently replace the activated Conda env.
    assert server.resolve_training_python() == sys.executable
    monkeypatch.setenv("ALIGNMENT_PYTHON", "/explicit/environment/bin/python")
    assert server.resolve_training_python() == "/explicit/environment/bin/python"


def test_stop_waits_for_exit_and_preserves_stopped_state(manager, monkeypatch):
    process = ControlledProcess()
    monkeypatch.setattr(server.subprocess, "Popen", lambda *args, **kwargs: process)
    signals = []
    monkeypatch.setattr(server.os, "killpg", lambda pid, sig: signals.append((pid, sig)))
    first = manager.start(PAYLOAD)
    assert first["status"] == "running"
    assert manager.stop()["status"] == "stopping"
    assert manager.stop()["status"] == "stopping"
    assert signals == [(process.pid, signal.SIGTERM)]
    with pytest.raises(ValueError, match="已有训练任务正在运行"):
        manager.start(PAYLOAD)
    process.finish(-signal.SIGTERM)
    manager.readers[0].join(5)
    assert manager.status()["status"] == "stopped"
    assert manager.status()["return_code"] == -signal.SIGTERM
    next_process = ControlledProcess()
    monkeypatch.setattr(server.subprocess, "Popen", lambda *args, **kwargs: next_process)
    second = manager.start(PAYLOAD)
    assert second["id"] != first["id"]
    next_process.finish(0)
    manager.readers[1].join(5)
    assert manager.status()["status"] == "succeeded"


def test_concurrent_start_launches_one_process(manager, monkeypatch):
    process = ControlledProcess()
    calls = []
    entered = threading.Event()
    release = threading.Event()

    def launch(*args, **kwargs):
        calls.append(args)
        entered.set()
        assert release.wait(5)
        return process

    monkeypatch.setattr(server.subprocess, "Popen", launch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(manager.start, PAYLOAD)
        assert entered.wait(5)
        second = pool.submit(manager.start, PAYLOAD)
        release.set()
        assert first.result(timeout=5)["status"] == "running"
        with pytest.raises(ValueError, match="已有训练任务正在运行"):
            second.result(timeout=5)
    assert len(calls) == 1
    process.finish(1)
    # The fixture also captured the executor's threads; all can now be joined.
    for reader in manager.readers:
        reader.join(5)
    assert manager.status()["status"] == "failed"


def test_log_offsets_continue_after_buffer_rollover():
    manager = server.TrainingManager()
    manager._log_base = 10
    manager._logs = [str(i) for i in range(10, 10010)]
    manager._job = {"id": "run"}
    result = manager.logs(10000)
    assert result["next_offset"] == 10010
    assert result["lines"] == [str(i) for i in range(10000, 10010)]
    assert result["job_id"] == "run"


def test_local_model_options_follow_hub_selected_checkpoint(monkeypatch, tmp_path):
    models = tmp_path / "models"
    selected = models / "Qwen-selected"
    sibling = models / "Qwen-sibling"
    for path in (selected, sibling):
        path.mkdir(parents=True)
        (path / "config.json").write_text("{}")
        (path / "tokenizer_config.json").write_text("{}")
    monkeypatch.setattr(server, "PROJECT_ROOT", tmp_path)
    options = server.local_model_options(str(selected))
    assert [item["path"] for item in options] == [str(selected.resolve()), str(sibling.resolve())]


@pytest.mark.parametrize("workflow", ["sft", "dpo", "rlhf"])
def test_console_routes_and_method_config(monkeypatch, tmp_path, workflow):
    monkeypatch.setattr(server, "PROJECT_ROOT", tmp_path)
    http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{http.server_port}"
    try:
        for path in ("/", "/console", "/index.html", "/console.html"):
            with urlopen(base + path) as response:
                html = response.read().decode()
                assert 'data-text="ui.alignment.training.console"' in html
                assert 'href="console.css"' in html
                assert 'id="config-form"' in html
        for path in ("/console.css", "/console.js", "/guide"):
            with urlopen(base + path) as response:
                assert response.status == 200
        payload = {**PAYLOAD, "workflow": workflow, "beta": 0.27,
                   "ppo_episodes": 7, "ppo_kl": 0.12, "gradient_accumulation_steps": 4}
        request = Request(base + "/api/train/validate", data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"})
        with urlopen(request) as response:
            assert json.load(response)["ok"]
        import yaml
        config = yaml.safe_load((tmp_path / ".runs/validate.yaml").read_text())
        stages = config["pipeline"]["stages"]
        assert stages[0]["training"]["gradient_accumulation_steps"] == 4
        if workflow == "dpo":
            assert stages[0]["training"]["beta"] == 0.27
        if workflow == "rlhf":
            assert stages[-1]["training"]["total_episodes"] == 7
            assert stages[-1]["training"]["kl_coef"] == 0.12
    finally:
        http.shutdown()
        http.server_close()
        thread.join(5)
