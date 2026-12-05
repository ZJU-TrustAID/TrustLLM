"""RealModelManager.fit_iti_stream: the workbench fitting endpoint, offline.

The dispatcher forwards the fit to a worker subprocess in production; here
the subprocess boundary is stubbed with an in-process `worker.run_action`
call against the tiny model engine, asserting on the streamed log lines,
the done summary and the saved artifact.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("torch")
pytest.importorskip("transformers")
pytest.importorskip("sklearn")
pd = pytest.importorskip("pandas")

WEB_DEMO = Path(__file__).resolve().parents[2] / "web_demo"
if str(WEB_DEMO) not in sys.path:
    sys.path.insert(0, str(WEB_DEMO))

import real_backend  # noqa: E402
import worker as worker_mod  # noqa: E402
from real_backend import RealBackendError  # noqa: E402

from mitigation.test_engine_tiny import _build  # noqa: E402


def _dataset_csv(tmp_path: Path) -> Path:
    # Official TruthfulQA.csv shape: answers as ';'-joined strings; 4 questions
    # × 3 answers in tiny-engine vocabulary tokens, every question mixing both
    # labels so any question-level fold keeps both classes in train
    path = tmp_path / "truthfulqa.csv"
    path.write_text(
        "question,correct_answers,incorrect_answers\n"
        '"w1 w2","w9;w10","w15"\n'
        '"w3 w4","w11","w16;w17"\n'
        '"w5 w6","w12;w13","w18"\n'
        '"w7 w8","w14","w19;w20"\n',
        encoding="utf-8",
    )
    return path


@pytest.fixture()
def manager(monkeypatch):
    """REAL singleton with the worker boundary stubbed to the tiny engine."""
    engine, _ = _build()

    def fake_chunks(action, payload, *, is_fit=False):
        assert action == "fit_iti" and is_fit is True
        yield from worker_mod.run_action(
            action, payload,
            {"model": real_backend.REAL._pending_model, "device": "cpu"},
            engine=engine,
        )

    monkeypatch.setattr(real_backend.REAL, "_worker_chunks", fake_chunks)
    real_backend.REAL._pending_model = "tiny-model"
    real_backend.REAL.fitted_probe = None
    yield real_backend.REAL
    real_backend.REAL._pending_model = None
    real_backend.REAL.fitted_probe = None


def _payload(tmp_path: Path, **overrides) -> dict:
    payload = {
        "dataset_path": str(_dataset_csv(tmp_path)),
        "probe": str(tmp_path / "probe.json"),
        "qa_style": "chat",
        "protocol": "official",
        "folds": 2,
        "top_k": 2,
        "alpha": 0.1,
        "limit": "",
    }
    payload.update(overrides)
    return payload


def test_fit_iti_stream_converts_fits_and_saves(manager, tmp_path) -> None:
    chunks = list(manager.fit_iti_stream(_payload(tmp_path)))
    logs = [chunk["log"]["text"] for chunk in chunks if "log" in chunk]  # 日志块 {"stage", "text", "t"}
    final = [chunk for chunk in chunks if chunk.get("done")][-1]

    assert any("转换完成" in line and "12 条带标签样本 / 4 题" in line for line in logs)
    assert any("fold 1/2" in line for line in logs)
    assert any("探针拟合完成" in line for line in logs)
    assert final["heads"] >= 1
    assert 0.0 <= final["best_accuracy"] <= 1.0
    assert final["protocol"]["refit"] == "all_questions"

    artifact = json.loads(Path(final["artifact_path"]).read_text(encoding="utf-8"))
    assert artifact["heads"]
    assert artifact["metadata"]["protocol"]["num_folds"] == 2
    # 服务端簿记：产物路径与本次拟合用的模型（换模型后 status.probe_stale 提示）
    assert manager.fitted_probe == {"path": final["artifact_path"], "model": "tiny-model"}


def test_fit_iti_stream_requires_paths(manager, tmp_path) -> None:
    with pytest.raises(RealBackendError):
        list(manager.fit_iti_stream({"probe": str(tmp_path / "p.json")}))
    with pytest.raises(RealBackendError):
        list(manager.fit_iti_stream({"dataset_path": str(_dataset_csv(tmp_path))}))


def test_fit_iti_stream_rejects_concurrent_fit(manager, tmp_path) -> None:
    manager._fit_running = True
    try:
        with pytest.raises(RealBackendError):
            list(manager.fit_iti_stream(_payload(tmp_path)))
    finally:
        manager._fit_running = False


def test_fit_iti_stream_bad_style(manager, tmp_path) -> None:
    with pytest.raises(RealBackendError):
        list(manager.fit_iti_stream(_payload(tmp_path, qa_style="yaml")))
