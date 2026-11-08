"""报告、CLI 和页面摘要按同一实验阈值保留判定；无需模型。"""
import json

import pytest

from datamark.real.experiment import RealResult
from serve import hub_adapter, server
import toolkit_server


@pytest.mark.parametrize("alpha,decision", [(0.05, "watermarked"), (0.01, "clean")])
def test_cli_summary_preserves_report_decision(alpha, decision):
    result = RealResult(
        method="canary_memory", fraction=0.1, seed=43, n_train=14,
        train_stats={}, elapsed_sec=1.0,
        detection={"n": 20, "score": 0.53, "p_value": 0.01835,
                   "alpha": alpha, "decision": decision},
    )
    assert f"alpha={alpha}" in result.summary()
    assert f"decision={decision}" in result.summary()


@pytest.mark.parametrize("detection,expected", [
    ({"p_value": 0.01835, "alpha": 0.05, "decision": "watermarked"}, "检出水印"),
    ({"p_value": 0.01835, "alpha": 0.01, "decision": "clean"}, "未检出"),
    # 显示报告自身的判定，不由展示层重新解释已声明的 decision。
    ({"p_value": 0.01835, "alpha": 0.01, "decision": "watermarked"}, "检出水印"),
    ({"p_value": 0.01835, "alpha": 0.05}, "检出水印"),
    ({"p_value": 0.01, "alpha": 0.01}, "未检出"),
    ({"p_value": 0, "alpha": 0.01}, "检出水印"),
    ({"p_value": None, "alpha": 0.01}, "无法判定"),
    ({"p_value": 0.01835}, "无法判定"),
    ({"p_value": float("nan"), "alpha": 0.05}, "无法判定"),
    ({"p_value": 0.01, "alpha": 0}, "无法判定"),
    ({}, "无法判定"),
])
def test_adapter_decision_uses_report_or_explicit_threshold(detection, expected):
    assert hub_adapter._decision_text(detection) == expected


@pytest.mark.parametrize("alpha,decision,expected", [
    (0.05, "watermarked", "检出水印"), (0.01, "clean", "未检出"),
])
def test_adapter_summary_table_and_conclusion_agree(alpha, decision, expected):
    payload = {"method": "canary_memory", "family": "内容记忆型", "fraction": 0.1,
               "detection": {"p_value": 0.01835, "alpha": alpha,
                             "decision": decision, "score": 0.53, "n": 20}}
    summary = hub_adapter._summary(payload)
    blocks = hub_adapter._report_blocks(payload)
    table = next(block for block in blocks if block["type"] == "table")
    conclusion = next(block for block in blocks if block["title"] == "结论")
    assert f"α={alpha}" in summary
    assert f"判定「{expected}」" in summary
    assert table["rows"][0][-2:] == [str(alpha), expected]
    assert f"α={alpha}" in conclusion["content"]
    assert f"**{expected}**" in conclusion["content"]


@pytest.mark.parametrize("module", [server, toolkit_server])
def test_job_summary_preserves_historical_alpha_and_decision(tmp_path, monkeypatch, module):
    monkeypatch.setattr(module, "ROOT", tmp_path)
    out = tmp_path / "history"
    out.mkdir()
    (out / "report.json").write_text(json.dumps({"detection": {
        "p_value": 0.018352883864710037, "alpha": 0.05,
        "decision": "watermarked", "score": 0.53, "n": 20,
    }}), encoding="utf-8")
    job = {"id": "history", "method": "canary_memory", "fraction": 0.1,
           "seed": 43, "status": "done", "started": 0.0, "proc": None,
           "out_dir": out, "command": [], "log_file": out / "run.log"}
    report = module.job_summary(job)["report"]
    assert report["alpha"] == 0.05
    assert report["decision"] == "watermarked"
    assert report["p"] == 0.018352883864710037
