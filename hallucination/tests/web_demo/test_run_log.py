"""Worker 运行日志块（页面「运行日志」框的数据源），离线、不加载权重。

worker 往协议流写三种块：{"status": …}（阶段提示）、{"log": {"stage", "text", "t", "row"?}}（运行日志）、
结果块。这里覆盖：日志块的形态、_LOGGED_STATUS 里的状态只记一次且不重复、抽样行用 row 标识就地更新、
检测结论与逐句风险的文案。
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

WEB_DEMO = Path(__file__).resolve().parents[2] / "web_demo"
if str(WEB_DEMO) not in sys.path:
    sys.path.insert(0, str(WEB_DEMO))

from lang import tr  # noqa: E402

worker = pytest.importorskip("worker")  # 需要完整 torch 生态


class _Capture:
    """截获 worker 写到 stdout 的 NDJSON 行。

    必须在测试函数体内进入（不能放 fixture）：pytest 在 setup 阶段之后才接管 sys.stdout，
    fixture 里替换的会被它覆盖回去。"""

    def __enter__(self) -> io.StringIO:
        self._saved, self.buffer = sys.stdout, io.StringIO()
        sys.stdout = self.buffer
        worker._LOGGED = set()
        return self.buffer

    def __exit__(self, *exc) -> None:
        sys.stdout = self._saved


def lines(buffer: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in buffer.getvalue().splitlines() if line.strip()]


def test_log_block_has_stage_text_and_elapsed_seconds() -> None:
    with _Capture() as out:
        worker._log("model", "model source: /models/qwen")
    (chunk,) = lines(out)
    assert set(chunk) == {"log"}
    assert chunk["log"]["stage"] == "model" and chunk["log"]["text"] == "model source: /models/qwen"
    assert isinstance(chunk["log"]["t"], float) and chunk["log"]["t"] >= 0


def test_selected_statuses_are_logged_once() -> None:
    with _Capture() as out:
        worker._status("loading", tr("status.loading", device="cpu"))
        worker._status("loading", tr("status.loading", device="cpu"))  # 同一状态第二次不再记
        worker._status("downloading", "progress 1%")
        worker._status("downloading", "progress 2%")  # 下载进度每秒刷新：只记第一条
        worker._status("sampling", "generating", index=1, total=3)  # 不在 _LOGGED_STATUS 里
    chunks = lines(out)
    assert [c["status"]["id"] for c in chunks if "status" in c] == [
        "loading", "loading", "downloading", "downloading", "sampling",
    ]
    assert [(c["log"]["stage"], c["log"]["text"]) for c in chunks if "log" in c] == [
        ("model", tr("status.loading", device="cpu")), ("model", "progress 1%"),
    ]
    # 状态块与日志块同走 stdout：日志紧跟在对应的状态块之后
    assert [next(iter(c)) for c in chunks] == ["status", "log", "status", "status", "log", "status", "status"]


def test_sampling_rows_are_placeholders_updated_in_place() -> None:
    with _Capture() as out:
        worker._sampling_status(0, 2)
        worker._sampling_status(1, 2)
        worker._sample_done(0, "first sample")
    logs = [c["log"] for c in lines(out) if "log" in c]
    assert [(entry["row"], entry["text"]) for entry in logs] == [
        ("sample-1", tr("status.sampling", index=1, total=2)),
        ("sample-2", tr("status.sampling", index=2, total=2)),
        ("sample-1", "first sample"),
    ]
    assert all(entry["stage"] == "sample" for entry in logs)


def test_detection_logs_report_scores_and_sentences() -> None:
    with _Capture() as out:
        started = worker.time.time()
        worker._log_verdict("selfcheck_nli", SimpleNamespace(score=0.2, risk=0.83), started)
        results = [SimpleNamespace(risk=0.9), SimpleNamespace(risk=0.1)]
        worker._log_sentences(["句子一", "句子二"], results)
        worker._log_verdict("mtp", SimpleNamespace(score=0.9, risk=0.1), started)
    entries = [c["log"] for c in lines(out)]
    assert entries[0]["stage"] == "done" and "0.83" in entries[0]["text"] and "疑似幻觉" in entries[0]["text"]
    assert entries[1]["stage"] == "detect" and "0.9" in entries[1]["text"] and entries[1]["text"].endswith("句子一")
    assert "0.1" in entries[2]["text"] and entries[2]["text"].endswith("句子二")
    assert "基本可信" in entries[3]["text"]


def test_many_sentences_are_capped() -> None:
    with _Capture() as out:
        worker._log_sentences([f"句子 {i}" for i in range(10)], [SimpleNamespace(risk=0.5)] * 10)
    entries = [c["log"] for c in lines(out)]
    assert len(entries) == 9  # 前 8 句 + 一行「其余 2 句」
    assert entries[-1]["stage"] == "detect" and "2" in entries[-1]["text"]
