"""RealModelManager worker-mode dispatch (轻服务架构), offline.

The demo server never holds weights: every real call is serialized into a
fresh worker.py subprocess. These tests stub the subprocess boundary
(monkeypatched `_worker_chunks`; one real subprocess for the error protocol)
and cover: weightless status, payload building, the hidden-matrix cache
crossing the process boundary, fit bookkeeping (is_fit flag, fitted_probe),
fit fast-fail semantics, and load-as-probe.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("numpy")
np = pytest.importorskip("numpy")

WEB_DEMO = Path(__file__).resolve().parents[2] / "web_demo"
if str(WEB_DEMO) not in sys.path:
    sys.path.insert(0, str(WEB_DEMO))

import real_backend  # noqa: E402
from real_backend import RealBackendError, RealModelManager  # noqa: E402


@pytest.fixture()
def manager() -> RealModelManager:
    manager = RealModelManager()
    manager._pending_model = "fake-model"
    manager._pending_device = "cpu"
    manager._pending_dtype = "auto"
    return manager


class _Recorder:
    """Stub the subprocess boundary: record (action, payload) and replay results."""

    def __init__(self, results: dict) -> None:
        self.results = results
        self.calls: list[dict] = []

    def __call__(self, action: str, payload: dict, *, is_fit: bool = False):
        self.calls.append({"action": action, "payload": dict(payload), "is_fit": is_fit})
        result = self.results[action]
        if isinstance(result, Exception):
            # 真实 _worker_chunks 收到 worker 的 {"ok": false} 时会抛 RealBackendError
            raise result
        elif callable(result):
            yield {"ok": True, "result": result(payload)}
        else:
            yield {"ok": True, "result": result}


def _stub(manager: RealModelManager, monkeypatch, results: dict) -> _Recorder:
    recorder = _Recorder(results)
    monkeypatch.setattr(manager, "_worker_chunks", recorder)
    return recorder


# -- status：轻量、零子进程、永无常驻权重 ----------------------------------------
def test_status_is_weightless_and_reports_worker_mode(manager) -> None:
    status = manager.status()
    assert status["loaded"] is False
    assert status["service_mode"] == "worker"
    assert status["model"] == "fake-model"
    assert not hasattr(manager, "_backend")  # 调度器根本不持有后端属性


def test_status_reports_aux_sources(manager) -> None:
    manager.configure_aux(nli_source="org/nli")
    assert manager.status()["aux"]["nli"] == "org/nli"
    assert manager.status()["aux"]["embedding"] == real_backend.DEFAULT_EMBEDDING_MODEL


# -- payload 构建 ---------------------------------------------------------------
def test_generate_builds_payload_and_returns_result(manager, monkeypatch) -> None:
    recorder = _stub(manager, monkeypatch, {"generate": {"response": "ok", "num_tokens": 1}})

    out = manager.generate("hi", max_new_tokens=8, do_sample=True, temperature=0.7, top_p=0.9)

    assert out == {"response": "ok", "num_tokens": 1}
    assert recorder.calls[0]["action"] == "generate"
    payload = recorder.calls[0]["payload"]
    assert payload["prompt"] == "hi"
    assert payload["max_new_tokens"] == 8
    assert payload["do_sample"] is True


def test_worker_error_surfaces_as_backend_error(manager, monkeypatch) -> None:
    _stub(manager, monkeypatch, {"generate": RealBackendError("boom：模型炸了")})
    with pytest.raises(RealBackendError, match="boom"):
        manager.generate("hi")


def test_stream_generate_wraps_done_payload(manager, monkeypatch) -> None:
    def fake(action, payload, *, is_fit=False):
        assert action == "generate_stream"
        yield {"token": "he"}
        yield {"token": "llo"}
        yield {"ok": True, "result": {"response": "hello", "num_tokens": 2}}

    monkeypatch.setattr(manager, "_worker_chunks", fake)
    chunks = list(manager.generate_stream("p"))
    assert chunks[0] == {"token": "he"}
    assert chunks[-1] == {"done": True, "response": "hello", "num_tokens": 2}


# -- 隐状态缓存：跨子进程存留在服务端，随请求下发 -----------------------------------
def test_sample_hidden_caches_matrix_across_calls(manager, monkeypatch) -> None:
    recorder = _stub(manager, monkeypatch, {
        "sample": {"texts": ["a", "b", "c"], "vectors": [[1.0, 2.0], [0.0, 1.0], [1.0, 1.0]]},
    })

    first = manager.sample_hidden("p", 3, -1)
    assert first["n_samples"] == 3
    key = first["sample_key"]
    matrix = manager.hidden_matrix(key)
    assert isinstance(matrix, np.ndarray)
    assert matrix.shape == (3, 2)

    second = manager.sample_hidden("p", 3, -1)
    assert second["sample_key"] == key
    assert len(recorder.calls) == 1  # 第二次命中缓存，不再派发子进程


def test_detect_whitebox_passes_cached_matrix(manager, monkeypatch) -> None:
    cached = np.array([[1.0, 0.5], [0.2, 1.0]])
    manager._hidden_cache["k"] = {"texts": ["a", "b"], "matrix": cached}
    recorder = _stub(manager, monkeypatch, {"detect_whitebox": {"final": {}}})

    manager.detect_whitebox("p", "eigenscore", sample_key="k")
    assert recorder.calls[0]["payload"]["cached_matrix"] == cached.tolist()

    manager.detect_whitebox("p", "mtp")
    assert "cached_matrix" not in recorder.calls[1]["payload"]


# -- 拟合：is_fit 标记 / fitted_probe 簿记 / 快速失败 ------------------------------
def test_fit_stream_records_probe(manager, monkeypatch, tmp_path) -> None:
    artifact_path = tmp_path / "probe.json"

    def fake(action, payload, *, is_fit=False):
        assert action == "fit_iti" and is_fit is True
        yield {"log": "读取并转换数据集 …"}
        yield {"ok": True, "result": {"done": True, "artifact_path": str(artifact_path), "heads": 4}}

    monkeypatch.setattr(manager, "_worker_chunks", fake)
    chunks = list(manager.fit_iti_stream({"probe": str(artifact_path)}))

    # chunks[0] 为服务端即时日志（发起反馈），其后的日志来自 worker
    assert "已发起 ITI probe 拟合" in chunks[0]["log"]
    assert chunks[1] == {"log": "读取并转换数据集 …"}
    assert chunks[-1]["done"] is True
    assert manager.fitted_probe == {"path": str(artifact_path), "model": "fake-model"}


def test_fit_running_blocks_other_calls_and_second_fit(manager, monkeypatch) -> None:
    _stub(manager, monkeypatch, {"generate": {"response": "ok"}, "fit_iti": {"done": True}})
    manager._fit_running = True
    try:
        with pytest.raises(RealBackendError, match="拟合正在进行中"):
            manager.generate("hi")
        with pytest.raises(RealBackendError, match="已有拟合任务"):
            list(manager.fit_iti_stream({}))
    finally:
        manager._fit_running = False


# -- load=预检 / unload=兼容空操作 ------------------------------------------------
def test_load_probe_updates_pending_and_status(manager, monkeypatch) -> None:
    recorder = _stub(manager, monkeypatch, {
        "probe": lambda payload: {"model": "new-model", "device": "cuda:1", "approx_bytes": 123},
    })

    out = manager.load("new-model", device="cuda:1")

    assert out["probe"]["approx_bytes"] == 123
    assert out["loaded"] is False  # 预检后不驻留任何权重
    assert manager._pending_model == "new-model"
    assert manager._pending_device == "cuda:1"
    assert manager.last_probe["device"] == "cuda:1"
    assert recorder.calls[0]["action"] == "probe"


def test_unload_is_a_noop_in_worker_mode(manager) -> None:
    assert manager.unload()["loaded"] is False


def test_probe_stale_flag(manager, monkeypatch) -> None:
    manager.fitted_probe = {"path": "probe.json", "model": "model-a"}
    assert manager.status()["probe_stale"] is True
    manager._pending_model = "model-a"
    assert manager.status()["probe_stale"] is False


# -- 端到端：真实子进程 + NDJSON 错误协议（不加载任何权重） --------------------------
def test_worker_subprocess_error_protocol(manager) -> None:
    pytest.importorskip("torch")  # worker 进程会 import 完整工具包

    manager._pending_model = None
    with pytest.raises(RealBackendError, match="缺少模型"):
        manager._call("probe", {})


# -- worker 设备归一化：auto/空值必须是 torch 可接受的值（环境设置卡片自动同步路径） --
def test_worker_resolves_auto_device(monkeypatch) -> None:
    worker = pytest.importorskip("worker")  # 需要完整 torch 生态
    # 显式设备原样透传
    assert worker._resolve_device("cuda:1") == "cuda:1"
    assert worker._resolve_device("cpu") == "cpu"
    # 多卡机器上 auto 会选空闲显存最大的卡，这里只断言形态合法
    import re

    assert re.fullmatch(r"cpu|cuda(:\d+)?", worker._resolve_device(None))
    # 强制无 GPU：auto → cpu
    import torch

    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    assert worker._resolve_device("auto") == "cpu"
    # 解析过程异常时兜底 cpu，不让 torch 收到字面量 auto
    def _boom():
        raise RuntimeError("boom")

    monkeypatch.setattr(torch.cuda, "is_available", _boom)
    assert worker._resolve_device("auto") == "cpu"


# -- stop_fit：网页「停止运行」= Ctrl+C，杀掉进行中的拟合 worker ----------------
def test_stop_fit_kills_process(monkeypatch) -> None:
    class _FakeProc:
        def __init__(self, alive: bool) -> None:
            self.killed = False
            self._alive = alive

        def poll(self):
            return None if self._alive else 0

        def kill(self):
            self.killed = True
            self._alive = False

    from real_backend import REAL

    proc = _FakeProc(alive=True)
    monkeypatch.setattr(REAL, "_fit_process", proc)
    assert REAL.stop_fit() is True
    assert proc.killed is True
    # 已结束的进程：返回 False 且不再 kill
    proc = _FakeProc(alive=False)
    monkeypatch.setattr(REAL, "_fit_process", proc)
    assert REAL.stop_fit() is False
    assert proc.killed is False
    # 无进行中拟合：返回 False
    monkeypatch.setattr(REAL, "_fit_process", None)
    assert REAL.stop_fit() is False
