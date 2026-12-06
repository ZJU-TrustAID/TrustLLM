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
import threading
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


def test_whitebox_uses_evidence_for_the_selected_answer(manager, monkeypatch) -> None:
    evidence = {
        "prompt": "p", "response": "first", "model": "fake-model", "dtype": "auto",
        "token_ids": [1], "tokens": ["first"], "display_tokens": ["first"],
        "token_logprobs": [-1.0], "top_logprob_entries": [[[1, "first", -1.0], [2, "other", -2.0]]],
        "token_is_special": [False],
    }
    recorder = _stub(manager, monkeypatch, {
        "generate_stream": {"response": "first", "evidence": evidence},
        "detect_whitebox": {"response": "first"},
    })
    chunks = list(manager.generate_stream("p"))
    key = chunks[-1]["generation_key"]
    assert "evidence" not in chunks[-1]
    assert chunks[-1]["generation_model"] == "fake-model"
    assert manager.detect_whitebox("p", "mtp", response="first", generation_key=key)["response"] == "first"
    assert recorder.calls[-1]["payload"]["generation_evidence"] == evidence
    with pytest.raises(RealBackendError):
        manager.detect_whitebox("p", "mtp", response="second", generation_key=key)
    manager._pending_model = "another-model"
    with pytest.raises(RealBackendError):
        manager.detect_whitebox("p", "mtp", response="first", generation_key=key)
    assert [call["action"] for call in recorder.calls] == ["generate_stream", "detect_whitebox"]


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
    manager._hidden_cache["k"] = {
        "texts": ["a", "b"], "matrix": cached,
        "prompt": "p", "model": manager._pending_model, "dtype": manager._pending_dtype,
        "seed": manager._pending_seed, "n_samples": 5, "layer": -1, "max_new_tokens": 128,
    }
    recorder = _stub(manager, monkeypatch, {"detect_whitebox": {"final": {}}})

    manager.detect_whitebox("p", "eigenscore", sample_key="k")
    assert recorder.calls[0]["payload"]["cached_matrix"] == cached.tolist()
    with pytest.raises(RealBackendError):
        manager.detect_whitebox("another-prompt", "eigenscore", sample_key="k")
    manager._pending_seed = 42
    with pytest.raises(RealBackendError):
        manager.detect_whitebox("p", "eigenscore", sample_key="k")

    with pytest.raises(real_backend.RealBackendError, match="生成证据"):
        manager.detect_whitebox("p", "mtp")
    assert len(recorder.calls) == 1


def test_hidden_stream_cache_checks_sampling_parameters(manager, monkeypatch) -> None:
    recorder = _stub(manager, monkeypatch, {
        "sample_stream": {"texts": ["a", "b"], "vectors": [[1.0, 0.0], [0.0, 1.0]]},
        "detect_whitebox": {"final": {}},
    })
    chunks = list(manager.sample_stream("p", mode="hidden", n_samples=2, max_new_tokens=8, hidden_state_layer=-1))
    key = chunks[-1]["sample_key"]
    manager.detect_whitebox("p", "effective_rank", sample_key=key,
                            n_samples=2, max_new_tokens=8, hidden_state_layer=-1)
    for changes in ({"n_samples": 3}, {"max_new_tokens": 16}, {"hidden_state_layer": -2}):
        with pytest.raises(RealBackendError):
            manager.detect_whitebox("p", "effective_rank", sample_key=key,
                                    n_samples=changes.get("n_samples", 2),
                                    max_new_tokens=changes.get("max_new_tokens", 8),
                                    hidden_state_layer=changes.get("hidden_state_layer", -1))
    assert [call["action"] for call in recorder.calls] == ["sample_stream", "detect_whitebox"]


# -- 拟合：is_fit 标记 / fitted_probe 簿记 / 快速失败 ------------------------------
def test_fit_stream_records_probe(manager, monkeypatch, tmp_path) -> None:
    artifact_path = tmp_path / "probe.json"

    def fake(action, payload, *, is_fit=False):
        assert action == "fit_iti" and is_fit is True
        yield {"log": {"stage": "fit", "text": "读取并转换数据集 …", "t": 0.4}}
        yield {"status": {"id": "loading", "text": "正在加载模型…"}}
        yield {"ok": True, "result": {"done": True, "artifact_path": str(artifact_path), "heads": 4}}

    monkeypatch.setattr(manager, "_worker_chunks", fake)
    chunks = list(manager.fit_iti_stream({"probe": str(artifact_path)}))

    # 拟合日志（{"stage", "text", "t"}）与阶段提示原样透传，页面写进运行日志框
    assert chunks == [
        {"log": {"stage": "fit", "text": "读取并转换数据集 …", "t": 0.4}},
        {"status": {"id": "loading", "text": "正在加载模型…"}},
        {"done": True, "artifact_path": str(artifact_path), "heads": 4},
    ]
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


def test_unload_without_a_warm_worker_is_a_noop(manager) -> None:
    status = manager.unload()
    assert status["loaded"] is False
    assert status["idle_unload_minutes"] == 0 and status["unload_at"] is None and status["worker_pid"] is None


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


# -- 后台任务：async 请求先返回任务号，结果经 job 轮询（不被反代超时掐断） ------------
def _wait_finished(manager: RealModelManager, job_id: str, timeout: float = 5.0) -> dict:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = manager.job(job_id)
        if job["state"] != "running":
            return job
        time.sleep(0.01)
    raise AssertionError(f"job {job_id} did not finish")


def test_start_job_returns_id_then_reports_result(manager) -> None:
    gate = threading.Event()

    def run() -> dict:
        gate.wait(5)
        return {"score": 0.42}

    started = manager.start_job("detect", run)
    assert started["id"] and started["state"] == "running" and started["action"] == "detect"
    assert "result" not in started  # 发起请求立即返回，不等 worker
    gate.set()

    job = _wait_finished(manager, started["id"])
    assert job["state"] == "done" and job["result"] == {"score": 0.42}


def test_job_error_is_reported_verbatim(manager) -> None:
    def run() -> dict:
        raise ValueError("boom")

    started = manager.start_job("mitigate", run)
    job = _wait_finished(manager, started["id"])
    assert job["state"] == "error"
    assert job["error"] == "ValueError: boom"


def test_job_error_language_follows_the_request(manager) -> None:
    from lang import tr, use_request_lang

    def run() -> dict:
        raise RealBackendError(tr("error.lock_timeout"))

    use_request_lang("en")
    try:
        started = manager.start_job("detect", run)
    finally:
        use_request_lang("zh")
    job = _wait_finished(manager, started["id"])
    assert "Another real call" in job["error"]


def test_unknown_job_id_raises(manager) -> None:
    with pytest.raises(RealBackendError, match="任务不存在"):
        manager.job("nope")
    with pytest.raises(RealBackendError):
        manager.job("")


def test_job_history_is_capped_and_keeps_the_latest(manager, monkeypatch) -> None:
    monkeypatch.setattr(RealModelManager, "JOB_HISTORY", 3)
    ids = []
    for _ in range(6):  # 逐个跑完，保证裁剪只取决于历史长度
        ids.append(manager.start_job("detect", lambda: {"ok": True})["id"])
        _wait_finished(manager, ids[-1])

    assert len(manager._jobs) == 3
    assert manager.job(ids[-1])["state"] == "done"
    with pytest.raises(RealBackendError):
        manager.job(ids[0])


def test_handle_real_async_detect_polls_via_job(monkeypatch) -> None:
    import server
    from real_backend import REAL

    monkeypatch.setattr(REAL, "_jobs", {})
    monkeypatch.setattr(REAL, "_job_lock", threading.Lock())
    recorder = _Recorder({"detect_blackbox": lambda payload: {"method": payload["method"]}})
    monkeypatch.setattr(REAL, "_worker_chunks", recorder)
    payload = {"task": "blackbox", "method": "semantic_entropy", "prompt": "q", "samples": ["a", "b"]}

    # 同步（默认）：行为与之前完全一致
    assert server.handle_real("detect", dict(payload)) == {"method": "semantic_entropy"}

    # async: true：立即拿到任务号（桩秒回时可能已是 done），结果经 job 接口取回
    started = server.handle_real("detect", {**payload, "async": True})
    assert started["id"] and started["state"] in ("running", "done")
    job = _wait_finished(REAL, started["id"])
    assert job["state"] == "done" and job["result"] == {"method": "semantic_entropy"}
    assert server.handle_real("job", {"id": started["id"]})["state"] == "done"
    assert [call["action"] for call in recorder.calls] == ["detect_blackbox", "detect_blackbox"]


# -- 运行阶段提示：worker 的 {"status": …} 块 → 页面的「正在加载模型…」 ---------------------
# 流式接口把状态块原样透传（排在首个 token 之前）；非流式调用没有自己的通道，
# 最近一条状态挂在管理器上，后台任务轮询 job() 时带回。


def test_stream_forwards_worker_status_before_first_token(manager, monkeypatch) -> None:
    def fake(action, payload, *, is_fit=False):
        yield {"status": {"id": "loading", "text": "Loading the model (cpu)…"}}
        yield {"status": {"id": "generating", "text": "Generating the response…"}}
        yield {"token": "he"}
        yield {"ok": True, "result": {"response": "he", "num_tokens": 1}}

    monkeypatch.setattr(manager, "_worker_chunks", fake)
    assert list(manager.generate_stream("p")) == [
        {"status": {"id": "loading", "text": "Loading the model (cpu)…"}},
        {"status": {"id": "generating", "text": "Generating the response…"}},
        {"token": "he"},
        {"done": True, "response": "he", "num_tokens": 1},
    ]


def test_sample_stream_forwards_worker_status(manager, monkeypatch) -> None:
    def fake(action, payload, *, is_fit=False):
        yield {"status": {"id": "sampling", "text": "Generating response 1 of 2…"}}
        yield {"sample_index": 0, "text": "a"}
        yield {"ok": True, "result": {"texts": ["a"]}}

    monkeypatch.setattr(manager, "_worker_chunks", fake)
    assert [chunk for chunk in manager.sample_stream("p", mode="text", n_samples=1, max_new_tokens=4)] == [
        {"status": {"id": "sampling", "text": "Generating response 1 of 2…"}},
        {"sample_index": 0, "text": "a"},
        {"done": True, "texts": ["a"]},
    ]


def test_non_streaming_call_ignores_status_and_returns_the_result(manager, monkeypatch) -> None:
    def fake(action, payload, *, is_fit=False):
        yield {"status": {"id": "detecting", "text": "Detecting…"}}
        yield {"ok": True, "result": {"score": 0.2}}

    monkeypatch.setattr(manager, "_worker_chunks", fake)
    assert manager._call("detect", {}) == {"score": 0.2}


def test_worker_chunks_record_the_latest_status_and_clear_it_afterwards(tmp_path, monkeypatch) -> None:
    script = tmp_path / "fake_worker.py"
    script.write_text(
        "import json, sys\n"
        "sys.stdin.read()\n"
        "status = {'id': 'loading', 'text': 'Loading the model (cpu)…'}\n"
        "print(json.dumps({'status': status}), flush=True)\n"
        "print(json.dumps({'log': {'stage': 'model', 'text': 'model source', 't': 0.2}}), flush=True)\n"
        "print(json.dumps({'ok': True, 'result': {'x': 1}}), flush=True)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(real_backend, "WORKER", script)
    manager = RealModelManager()
    seen = []
    for chunk in manager._worker_chunks("probe", {}):
        seen.append((chunk, manager._progress))
    assert [chunk for chunk, _ in seen] == [
        {"status": {"id": "loading", "text": "Loading the model (cpu)…"}},
        {"log": {"stage": "model", "text": "model source", "t": 0.2}},
        {"ok": True, "result": {"x": 1}},
    ]
    assert all(progress == {"id": "loading", "text": "Loading the model (cpu)…"} for _, progress in seen)
    assert manager._progress is None  # worker 退出后不残留上一轮的状态


def test_running_job_exposes_the_latest_worker_status(tmp_path, monkeypatch) -> None:
    # 状态是在真实的 _worker_chunks 里记录的：用一个真实子进程当 worker，发完状态后等信号文件再出结果
    script = tmp_path / "fake_worker.py"
    script.write_text(
        "import json, sys, time\n"
        "from pathlib import Path\n"
        "sys.stdin.read()\n"
        "print(json.dumps({'status': {'id': 'loading', 'text': '正在加载模型…'}}), flush=True)\n"
        "print(json.dumps({'log': {'stage': 'detect', 'text': 'detection method mtp', 't': 0.1}}), flush=True)\n"
        "print(json.dumps({'log': {'stage': 'model', 'text': 'model source', 't': 0.3}}), flush=True)\n"
        "gate = Path(__file__).with_name('go')\n"
        "deadline = time.monotonic() + 20\n"
        "while not gate.exists() and time.monotonic() < deadline:\n"
        "    time.sleep(0.02)\n"
        "print(json.dumps({'ok': True, 'result': {'score': 1}}), flush=True)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(real_backend, "WORKER", script)
    manager = RealModelManager()
    started = manager.start_job("detect", lambda: manager._call("detect", {}))
    assert "status" not in started  # 发起请求立即返回，此时 worker 还没来得及报告

    import time

    deadline = time.monotonic() + 10
    job = started
    while time.monotonic() < deadline and "status" not in job:
        time.sleep(0.02)
        job = manager.job(started["id"])
    assert job["state"] == "running"
    assert job["status"] == {"id": "loading", "text": "正在加载模型…"}  # 页面轮询拿到的就是这条
    # 到目前为止的运行日志随轮询带回（页面按游标取新增的行）；发起请求时还没有任何一行
    assert started["log"] == []
    assert [entry["text"] for entry in job["log"]] == ["detection method mtp", "model source"]
    assert "sample-1" not in job["log"][0]  # 非抽样日志没有 row

    (tmp_path / "go").write_text("go", encoding="utf-8")
    finished = _wait_finished(manager, started["id"], timeout=15)
    assert finished["state"] == "done" and finished["result"] == {"score": 1}
    assert "status" not in finished  # 阶段状态不再继续更新
    assert [entry["text"] for entry in finished["log"]] == ["detection method mtp", "model source"]
    assert started["id"] not in manager._job_logs  # 任务结束后归档的日志一并清掉


# -- 运行日志 / 停止实验：worker 的 {"log": …} 块、后台任务的日志归档、通用停止 ----------------
def _capture(fn, *args):
    try:
        fn(*args)
    except Exception as exc:  # 把异常带回主线程断言
        return exc
    return None


def test_stream_actions_forward_log_blocks(manager, monkeypatch) -> None:
    entry = {"stage": "model", "text": "model source", "t": 0.2}

    def fake(action, payload, *, is_fit=False):
        yield {"log": entry}
        yield {"sample_index": 0, "text": "a sample"}
        yield {"token": "tok"}
        yield {"ok": True, "result": {"done": True}}

    monkeypatch.setattr(manager, "_worker_chunks", fake)
    assert [c for c in manager.generate_stream("hi") if "log" in c or "token" in c] == [
        {"log": entry}, {"token": "tok"},
    ]
    monkeypatch.setattr(manager, "_worker_chunks", fake)
    assert [c for c in manager.sample_stream("hi", mode="text", n_samples=1, max_new_tokens=4)
            if "log" in c or "sample_index" in c] == [{"log": entry}, {"sample_index": 0, "text": "a sample"}]


def test_stop_run_cancels_a_request_queued_behind_another_worker(manager, tmp_path, monkeypatch) -> None:
    from real_backend import RunStopped

    script = tmp_path / "fake_worker.py"
    script.write_text(
        "import json, sys\n"
        "sys.stdin.read()\n"
        "print(json.dumps({'ok': True, 'result': {'response': 'x'}}), flush=True)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(real_backend, "WORKER", script)
    manager._worker_lock.acquire()  # 另一个 worker 正占着锁
    outcome = []
    thread = threading.Thread(target=lambda: outcome.append(_capture(manager.generate, "hi")))
    thread.start()
    thread.join(0.3)
    assert not outcome  # 仍在排队等锁
    try:
        assert manager.stop_run() is False  # 没有在跑的 worker 可杀，但排队中的请求被取消
    finally:
        manager._worker_lock.release()
    thread.join(5)
    assert len(outcome) == 1 and isinstance(outcome[0], RunStopped)


def test_stop_run_kills_the_active_worker(tmp_path, monkeypatch) -> None:
    script = tmp_path / "fake_worker.py"
    script.write_text(
        "import json, sys, time\n"
        "sys.stdin.read()\n"
        "print(json.dumps({'log': {'stage': 'model', 'text': 'loading', 't': 0.1}}), flush=True)\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(real_backend, "WORKER", script)
    manager = RealModelManager()
    from real_backend import RunStopped

    chunks = iter(manager._worker_chunks("probe", {}))
    assert next(chunks) == {"log": {"stage": "model", "text": "loading", "t": 0.1}}
    assert manager._active_process is not None
    assert manager.stop_run() is True
    with pytest.raises(RunStopped):
        list(chunks)  # worker 被杀 → 没有结果块 → 报「实验已停止」而不是「worker 未返回结果」
    assert manager._active_process is None
    assert manager._active_workers == 0
    assert not manager._worker_lock.locked()
    assert manager.stop_run() is False  # 没有在跑的 worker


def test_stopped_job_ends_as_cancelled(manager) -> None:
    from real_backend import RunStopped

    def run() -> dict:
        raise RunStopped("实验已停止")

    started = manager.start_job("detect", run)
    job = _wait_finished(manager, started["id"])
    assert job["state"] == "cancelled" and job["error"] == "实验已停止"


def test_stop_run_stops_a_running_fit_too(monkeypatch) -> None:
    """日志框的「停止实验」对拟合同样生效（拟合在跑时它就是在跑的那个 worker）。"""
    from real_backend import REAL

    class _Proc:
        def __init__(self, alive): self._alive = alive
        def poll(self): return None if self._alive else 0
        def kill(self): self._alive = False

    fit = _Proc(True)
    monkeypatch.setattr(REAL, "_fit_process", fit)
    monkeypatch.setattr(REAL, "_active_process", fit)
    assert REAL.stop_run() is True and fit._alive is False
    monkeypatch.setattr(REAL, "_active_process", None)
    assert REAL.stop_run() is False


# -- 空闲释放：默认用完即释放；开启后 worker 常驻复用，空闲到期 / 手动 / 停止实验时结束 -------
# 假 worker：按行循环读请求，每行回一个结果块（带自己的 pid）；sleep 一直不回，slow 约 1 秒后回，fail 回错误块。
LOOP_WORKER = (
    "import json, os, sys, time\n"
    "for line in sys.stdin:\n"
    "    if not line.strip():\n"
    "        continue\n"
    "    action = json.loads(line).get('action')\n"
    "    if action == 'sleep':\n"
    "        time.sleep(60)\n"
    "    if action == 'slow':\n"
    "        time.sleep(0.8)\n"
    "    print(json.dumps({'ok': action != 'fail', 'error': 'boom' if action == 'fail' else None,\n"
    "                      'result': {'pid': os.getpid()}}), flush=True)\n"
)


class _FakeTimers:
    """threading.Timer 的替身：只记下排上的回调，由测试决定何时触发。"""

    def __init__(self) -> None:
        self.armed: list[dict] = []

    def __call__(self, interval, function, args=()):
        state = {"interval": interval, "function": function, "args": args, "cancelled": False}
        self.armed.append(state)
        timer = threading.Timer(interval, function, args)
        timer.start = lambda: None
        timer.cancel = lambda: state.update(cancelled=True)
        return timer

    def live(self) -> list[dict]:
        return [state for state in self.armed if not state["cancelled"]]


def _wait_until(condition, timeout: float = 5.0) -> None:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("condition was not met in time")


@pytest.fixture()
def warm(tmp_path, monkeypatch):
    """带可控计时器的调度器 + 按行循环的假 worker：now[0] 是单调时钟（秒），可由测试拨动。"""
    script = tmp_path / "loop_worker.py"
    script.write_text(LOOP_WORKER, encoding="utf-8")
    monkeypatch.setattr(real_backend, "WORKER", script)
    timers, now = _FakeTimers(), [100.0]
    manager = RealModelManager(timer_factory=timers, clock=lambda: now[0], wall_clock=lambda: 1_000_000.0 + now[0])
    manager._pending_model = "fake-model"
    manager._pending_device = "cpu"
    yield manager, timers, now
    manager.close()


def test_default_releases_the_worker_right_after_the_call(warm) -> None:
    manager, timers, _now = warm
    first, second = manager._call("generate", {}), manager._call("generate", {})
    assert first["pid"] != second["pid"]  # 空闲释放为 0：每次调用都是新进程，结束即退出
    status = manager.status()
    assert status["service_mode"] == "worker"
    assert status["loaded"] is False and status["worker_pid"] is None
    assert status["idle_unload_minutes"] == 0 and status["unload_at"] is None
    assert not timers.armed


def test_warm_worker_is_reused_and_released_when_idle(warm) -> None:
    manager, timers, now = warm
    manager.configure(idle_unload_minutes=30)
    first, second = manager._call("generate", {}), manager._call("generate", {})
    assert first["pid"] == second["pid"] == manager.status()["worker_pid"]  # 第二次调用不再加载模型
    status = manager.status()
    assert status["loaded"] is True and status["unload_at"] == 1_000_000.0 + now[0] + 1800
    assert [state["interval"] for state in timers.live()] == [1800.0]
    process = manager._warm.process

    fired = timers.live()[0]
    fired["function"](*fired["args"])  # 空闲到期

    assert process.poll() is not None
    status = manager.status()
    assert status["loaded"] is False and status["unload_at"] is None and status["worker_pid"] is None
    assert manager._call("generate", {})["pid"] != first["pid"]  # 释放后的下一次调用重新加载


def test_calls_do_not_extend_the_countdown(warm) -> None:
    """固定窗口：倒计时从 worker 被保留的时刻起算，之后的调用只按剩余时间重排，不延长。"""
    manager, timers, now = warm
    manager.configure(idle_unload_minutes=5)
    manager._call("generate", {})
    assert [state["interval"] for state in timers.live()] == [300.0]
    now[0] += 240  # 已过去 4 分钟
    manager._call("generate", {})
    assert [state["interval"] for state in timers.live()] == [60.0]  # 只剩 1 分钟，不是重新给 5 分钟
    assert manager.status()["unload_at"] == 1_000_000.0 + 100.0 + 300.0  # 到期时间没动
    stale = timers.armed[0]
    assert stale["cancelled"]
    stale["function"](*stale["args"])  # 已撤销的旧回调晚到：不生效
    assert manager.status()["loaded"] is True


def test_changing_idle_minutes_retimes_from_when_the_worker_was_kept(warm) -> None:
    manager, timers, now = warm
    manager.configure(idle_unload_minutes=30)
    manager._call("generate", {})
    now[0] += 600  # worker 已保留 10 分钟
    manager.configure(idle_unload_minutes=15)
    assert [state["interval"] for state in timers.live()] == [300.0]  # 剩 5 分钟，不是重新给 15 分钟
    manager.configure(idle_unload_minutes=5)  # 比已经过去的时间还短：当即释放
    assert manager.status()["loaded"] is False and not timers.live()


def test_setting_idle_to_zero_releases_the_warm_worker(warm) -> None:
    manager, timers, _now = warm
    manager.configure(idle_unload_minutes=30)
    manager._call("generate", {})
    manager.configure(idle_unload_minutes=0)
    assert manager.status()["loaded"] is False and not timers.live()


def test_manual_unload_ends_the_warm_worker(warm) -> None:
    manager, timers, _now = warm
    manager.configure(idle_unload_minutes=30)
    manager._call("generate", {})
    process = manager._warm.process

    status = manager.unload()

    assert process.poll() is not None
    assert status["loaded"] is False and status["unload_at"] is None and not timers.live()
    assert manager.unload()["loaded"] is False  # 没有常驻 worker 时再释放：什么也不做


def test_release_never_interrupts_a_running_call(warm) -> None:
    """与「停止实验」的关系：空闲到期 / 手动释放都不打断运行中的调用；停止实验结束的就是常驻 worker。"""
    from real_backend import RunStopped

    manager, timers, _now = warm
    manager.configure(idle_unload_minutes=5)
    manager._call("generate", {})  # 先留下一个常驻 worker
    outcome = []
    thread = threading.Thread(target=lambda: outcome.append(_capture(manager._call, "sleep", {})))
    thread.start()
    _wait_until(lambda: manager.status()["active_runs"] == 1)
    # 运行中照常给出到期时间：前端据此让按钮在禁用的同时继续显示倒计时
    assert manager.status()["unload_at"] is not None
    assert manager.release(reason="idle") is False  # 空闲到期时恰有运行：跳过，本次调用结束后重新计时
    with pytest.raises(RealBackendError, match="结束后才能释放"):
        manager.unload()
    assert manager.status()["loaded"] is True

    assert manager.stop_run() is True
    thread.join(5)
    assert isinstance(outcome[0], RunStopped)
    # 停止实验杀掉的就是那个常驻 worker：之后既不保留也没有计时，下一次调用重新加载
    status = manager.status()
    assert status["loaded"] is False and status["unload_at"] is None
    assert manager._warm is None and not timers.live()
    assert not manager._worker_lock.locked()


def test_window_expiring_during_a_call_releases_right_after_it(warm) -> None:
    """倒计时在一台实验进行中走到 0：不打断实验，实验一结束就释放。"""
    manager, timers, now = warm
    manager.configure(idle_unload_minutes=5)
    manager._call("generate", {})
    now[0] += 290  # 还剩 10 秒
    outcome = []
    thread = threading.Thread(target=lambda: outcome.append(_capture(manager._call, "slow", {})))
    thread.start()
    _wait_until(lambda: manager.status()["active_runs"] == 1)
    now[0] += 30  # 实验还没跑完，窗口已经过了
    assert manager.status()["unload_at"] == 1_000_000.0 + 100.0 + 300.0  # 运行中到期时间照常给出且不变
    thread.join(5)
    assert outcome == [None]  # 实验正常跑完，没有被打断
    # 实验一结束就当场释放：不排计时器，也没有可以被下一条调用复用的空档
    assert manager.status()["loaded"] is False and not timers.live()
    assert not manager._worker_lock.locked()


def test_failed_call_is_not_retained(warm) -> None:
    manager, timers, _now = warm
    manager.configure(idle_unload_minutes=30)
    with pytest.raises(RealBackendError, match="boom"):
        manager._call("fail", {})
    assert manager.status()["loaded"] is False and not timers.live()


def test_config_change_replaces_the_warm_worker(warm) -> None:
    manager, _timers, _now = warm
    manager.configure(idle_unload_minutes=30)
    first = manager._call("generate", {})
    manager._pending_seed = 7  # 种子逐请求生效：还是同一个 worker
    assert manager._call("generate", {})["pid"] == first["pid"]
    manager._pending_model = "other-model"  # 换模型：空闲中的旧 worker 当即释放
    manager.discard_stale_warm()
    assert manager.status()["loaded"] is False
    assert manager._call("generate", {})["pid"] != first["pid"]


def test_idle_minutes_are_validated(warm) -> None:
    manager, _timers, _now = warm
    manager.configure(idle_unload_minutes="0.5")
    assert manager.status()["idle_unload_minutes"] == 0.5
    manager.configure()  # 不传 = 不改
    manager.configure(idle_unload_minutes="")
    assert manager.status()["idle_unload_minutes"] == 0.5
    for bad in (-1, "abc", float("nan"), float("inf"), True, 525601):
        with pytest.raises(RealBackendError, match="空闲释放"):
            manager.configure(idle_unload_minutes=bad)


def test_close_ends_the_warm_worker(warm) -> None:
    manager, _timers, _now = warm
    manager.configure(idle_unload_minutes=30)
    manager._call("generate", {})
    process = manager._warm.process
    manager.close()
    assert process.poll() is not None and manager.status()["loaded"] is False


def test_config_and_unload_endpoints_expose_idle_release(monkeypatch) -> None:
    import server
    from real_backend import REAL

    monkeypatch.setattr(REAL, "_idle_minutes", 0.0)
    status = server.handle_real("config", {"idle_unload_minutes": 12})
    assert status["idle_unload_minutes"] == 12 and status["service_mode"] == "worker"
    with pytest.raises(RealBackendError, match="空闲释放|idle release time"):
        server.handle_real("config", {"idle_unload_minutes": -1})
    assert server.handle_real("unload", {})["loaded"] is False  # 没有常驻 worker：原样返回状态


def test_worker_resets_its_state_for_every_request() -> None:
    """常驻 worker 每个请求重新设置种子：上一次请求的随机状态不带过来，同一种子的抽样结果可复现。"""
    worker = pytest.importorskip("worker")
    torch = pytest.importorskip("torch")
    worker._begin_request({"seed": 7})
    first = torch.rand(4)
    worker._begin_request({"seed": 7})
    assert torch.equal(first, torch.rand(4))
    assert not worker._LOGGED
