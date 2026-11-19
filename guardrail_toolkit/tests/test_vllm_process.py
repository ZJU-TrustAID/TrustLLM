"""Real process cleanup with a lightweight stand-in for vLLM."""
import os
from pathlib import Path
import signal
import socket
import sys
from threading import Event

import pytest

from guardrail_toolkit.generation import LocalQwen, ManagedQwen
from guardrail_toolkit.vllm_process import VllmProcess
from test_launcher import FAKE_SERVICE, eventually


def alive(pid):
    try:
        # A dead zombie holds no GPU resources and is awaiting its init reaper.
        return Path(f"/proc/{pid}/stat").read_text().split(") ", 1)[1][0] != "Z"
    except FileNotFoundError:
        return False


@pytest.fixture
def process(tmp_path):
    script = tmp_path / "service.py"
    script.write_text(FAKE_SERVICE)
    with socket.create_server(("127.0.0.1", 0)) as sock:
        port = sock.getsockname()[1]
    process = VllmProcess("test", port, 0.45, command=[
        sys.executable, str(script), "qwen", "--host", "127.0.0.1", "--port", str(port)],
        cwd=tmp_path, timeout=5, reuse_existing=False, pid_file=tmp_path / "owned.pid")
    yield process, tmp_path
    process.__exit__()


def test_managed_qwen_loads_only_on_generation_and_restarts(process, monkeypatch):
    process, root = process
    qwen = ManagedQwen(process)
    monkeypatch.setattr(LocalQwen, "generate", lambda *args, **kwargs: {"response": "answer"})
    assert qwen.metadata()["state"] == "unloaded"
    assert not (root / "qwen.started").exists()
    with pytest.raises(ValueError):
        qwen.generate(" ")
    assert not (root / "qwen.started").exists()
    qwen.generate("hello")
    first_pid = process.process.pid
    child_pid = int((root / "qwen.worker").read_text())
    qwen.generate("hello again")
    assert process.process.pid == first_pid
    qwen.unload()
    assert not alive(first_pid) and not alive(child_pid)
    assert not (root / "owned.pid").exists()
    qwen.generate("after unload")
    assert process.process.pid != first_pid
    assert qwen.metadata()["state"] == "ready"


@pytest.mark.parametrize("failure", ["fail", "unready"])
def test_failed_enter_cleans_owned_process_without_needing_exit(process, failure):
    process, root = process
    (root / f"qwen.{failure}").touch()
    process.timeout = 0.5
    with pytest.raises((RuntimeError, TimeoutError)):
        process.__enter__()
    assert process.process is None
    assert not (root / "owned.pid").exists()
    if (root / "qwen.worker").exists():
        assert not alive(int((root / "qwen.worker").read_text()))


def test_crashed_leader_does_not_leave_worker(process):
    process, root = process
    process.__enter__()
    child_pid = int((root / "qwen.worker").read_text())
    os.kill(process.process.pid, signal.SIGKILL)
    process.process.wait(timeout=5)
    process.__exit__()
    eventually(lambda: not alive(child_pid), timeout=5)


def test_external_process_is_not_adopted_or_killed(process):
    owner, root = process
    owner.__enter__()
    other = VllmProcess("test", owner.port, 0.45, command=owner.command, reuse_existing=False)
    with pytest.raises(RuntimeError, match="外部服务"):
        other.__enter__()
    other.__exit__()
    assert owner.process.poll() is None
    # Batch's existing reuse behavior remains available without ownership.
    borrower = VllmProcess("test", owner.port, 0.45, command=owner.command)
    with borrower:
        assert borrower.process is None
    assert owner.process.poll() is None


def test_shutdown_cancels_startup_and_cleans_workers(process):
    process, root = process
    process.stop_event = Event()
    process.stop_event.set()
    with pytest.raises(RuntimeError, match="正在停止"):
        process.__enter__()
    assert process.process is None
    assert not (root / "owned.pid").exists()
