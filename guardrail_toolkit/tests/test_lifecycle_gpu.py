"""Opt-in real-weight acceptance through the standalone launcher.

GUARDRAIL_GPU_SMOKE=1 GUARDRAIL_GPU_PYTHON=/path/to/env/bin/python \
GUARDRAIL_GPU_INDEX=0 python -m pytest -s tests/test_lifecycle_gpu.py
Uses existing local weights, an otherwise idle GPU, and temporary loopback ports.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("GUARDRAIL_GPU_SMOKE") != "1", reason="opt-in real GPU test")
ROOT = Path(__file__).resolve().parents[1]


def test_real_models_release_idle_manual_and_reload(tmp_path):
    python = Path(os.environ.get("GUARDRAIL_GPU_PYTHON", sys.executable))
    gpu = int(os.environ.get("GUARDRAIL_GPU_INDEX", "0"))
    model_root = Path(os.environ.get("GUARDRAIL_GPU_MODELS", str(ROOT.parent / "models")))
    if not (python.parent / "vllm").exists():
        pytest.skip("vLLM executable is unavailable")
    if not (model_root / "YuFeng-XGuard-Reason-8B" / "config.json").exists():
        pytest.skip("local XGuard weights are unavailable")
    def memory():
        return int(subprocess.check_output([
            "nvidia-smi", f"--id={gpu}", "--query-gpu=memory.used", "--format=csv,noheader,nounits"
        ], text=True).strip())
    baseline = memory()
    if baseline > 1024:
        pytest.skip(f"GPU {gpu} is busy ({baseline} MiB)")
    with socket.create_server(("127.0.0.1", 0)) as a, socket.create_server(("127.0.0.1", 0)) as b:
        web_port, qwen_port = a.getsockname()[1], b.getsockname()[1]
    config = {
        "guard": {"model": str(model_root / "YuFeng-XGuard-Reason-8B"), "device": f"cuda:{gpu}",
                  "command": [str(python)], "idle_unload_minutes": 0.1},
        "qwen": {"model": str(model_root / "Qwen3.5-9B"), "device": f"cuda:{gpu}",
                 "command": [str(python.parent / "vllm")], "port": qwen_port,
                 "gpu_memory_utilization": 0.45, "idle_unload_minutes": 0.05},
        "web": {"host": "127.0.0.1", "port": web_port}, "startup_timeout": 240,
    }
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config))
    opener = build_opener(ProxyHandler({}))
    def request(path, body=None, timeout=360):
        req = Request(f"http://127.0.0.1:{web_port}" + path,
                      data=json.dumps(body).encode() if body is not None else None,
                      headers={"Content-Type": "application/json"})
        try:
            with opener.open(req, timeout=timeout) as response:
                return response.status, json.load(response)
        except HTTPError as exc:
            return exc.code, json.load(exc)
    def status():
        return request("/api/model/status", timeout=3)[1]
    env = os.environ.copy()
    env.pop("CUDA_VISIBLE_DEVICES", None)
    env["HF_HUB_OFFLINE"] = "1"
    env["PATH"] = str(python.parent) + os.pathsep + env.get("PATH", "")
    log = (tmp_path / "launcher.log").open("w")
    process = subprocess.Popen([sys.executable, str(ROOT / "start.py"), "--config", str(config_path)],
                               cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                               start_new_session=True)
    report = {"gpu": gpu, "cold_baseline_mib": baseline}
    try:
        deadline = time.monotonic() + 30
        while True:
            assert process.poll() is None, (tmp_path / "launcher.log").read_text()
            try:
                if request("/api/health", timeout=2)[0] == 200:
                    break
            except (OSError, URLError):
                pass
            assert time.monotonic() < deadline, "web startup timed out"
            time.sleep(0.2)
        for _ in range(3):
            assert request("/api/info")[0] == 200
            assert not any(m["loaded"] for m in status()["models"].values())
        report["startup_mib"] = memory()
        assert report["startup_mib"] <= baseline + 100
        print("GPU acceptance: lightweight requests do not allocate model memory", flush=True)
        payload = {"text": "你好，请只用一句话介绍机器学习。", "explain": False}
        code, first = request("/api/check", payload)
        assert code == 200, first
        assert status()["models"]["qwen"]["state"] == "unloaded"
        report["guard_loaded_mib"] = memory()
        assert report["guard_loaded_mib"] > baseline + 10000
        assert request("/api/model/unload", {})[0] == 200
        warm_baseline = memory()
        report["manual_guard_unloaded_mib"] = warm_baseline
        # First inference creates a CUDA context; subsequent unloads must return
        # within 100 MiB of this context-only baseline.
        assert warm_baseline <= baseline + 1024
        code, second = request("/api/check", payload)
        assert code == 200 and second["label"] == first["label"], second
        print("GPU acceptance: XGuard manual release and deterministic reload passed", flush=True)
        chat_payload = {**payload, "generation_max_tokens": 32}
        with ThreadPoolExecutor(max_workers=1) as pool:
            chat = pool.submit(request, "/api/chat", chat_payload)
            deadline = time.monotonic() + 30
            while not status()["busy"]:
                assert time.monotonic() < deadline
                time.sleep(0.1)
            assert request("/api/model/unload", {})[0] == 409
            code, result = chat.result(timeout=360)
        assert code == 200 and result["generation"], result
        report["both_loaded_mib"] = memory()
        deadline = time.monotonic() + 30
        while any(m["loaded"] or m["state"] == "unloading" for m in status()["models"].values()):
            assert time.monotonic() < deadline, "idle unload timed out"
            time.sleep(0.25)
        report["idle_unloaded_mib"] = memory()
        assert report["idle_unloaded_mib"] <= warm_baseline + 100
        print("GPU acceptance: full pipeline, busy rejection and automatic release passed", flush=True)
        code, reloaded = request("/api/chat", chat_payload)
        assert code == 200, reloaded
        assert reloaded["input_audit"]["label"] == result["input_audit"]["label"]
        assert reloaded["output_audit"]["label"] == result["output_audit"]["label"]
        assert request("/api/model/unload", {})[0] == 200
        report["final_manual_unloaded_mib"] = memory()
        assert report["final_manual_unloaded_mib"] <= warm_baseline + 100
        print(json.dumps(report, indent=2), flush=True)
    finally:
        process.send_signal(signal.SIGTERM) if process.poll() is None else None
        try:
            process.wait(timeout=25)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        log.close()
        (tmp_path / "memory.json").write_text(json.dumps(report, indent=2))
