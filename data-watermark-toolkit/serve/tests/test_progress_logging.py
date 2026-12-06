"""Progress reaches the running worker log before the final experiment report."""
from __future__ import annotations

import io
import json
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from serve import server as srv
from datamark.real import cli
from datamark.real.experiment import RealExperiment


@pytest.mark.parametrize("completion", [False, True])
@pytest.mark.parametrize("with_logger", [False, True])
def test_pipeline_reports_live_stages_and_training_without_changing_results(
        tmp_path, capsys, completion, with_logger):
    messages = []
    stages = []
    progress = []
    stats = {"steps": 2, "epochs": 2, "final_loss": 0.25, "mean_loss": 0.4}

    class FakeLM:
        def _train(self, kind, items, **kwargs):
            stages.append(kind)
            assert progress[-1] == "train"
            assert kwargs["epochs"] == 2 and kwargs["seed"] == 7
            callback = kwargs.get("log_fn")
            assert bool(callback) == with_logger
            if callback:
                assert any("开始微调" in message for message in messages)
                callback("train step 1/2 loss=0.5500")
                callback("train step 2/2 loss=0.4000")
            assert items == ([("input", "answer")] if completion else ["training text"])
            return dict(stats)

        def train(self, texts, **kwargs):
            return self._train("train", texts, **kwargs)

        def train_completion(self, pairs, **kwargs):
            return self._train("train_completion", pairs, **kwargs)

    class FakeMethod:
        reference = "test reference"
        family = "test family"
        access = "black-box"

        def build_training_data(self, docs, mix, key, cfg, lm):
            stages.append("build")
            assert progress[-1] == "embed"
            if with_logger:
                assert any("模型加载完成" in message for message in messages)
            return ["training text"], ({"_train_pairs": [("input", "answer")]}
                                      if completion else {})

        def detect(self, lm, manifest, cfg):
            stages.append("detect")
            assert progress[-1] == "detect"
            if with_logger:
                assert any("train step 2/2" in message for message in messages)
                assert any("开始水印检测" in message for message in messages)
            assert cfg["_alpha"] == 0.025
            return {"p_value": 0.02, "score": 2.5, "n": 1, "detail": {}}

    exp = object.__new__(RealExperiment)
    exp.config = {"model": {"name": "fake-model"}, "train": {"epochs": 2},
                  "audit": {"fpr": 0.025}}
    exp.method_name, exp.method = "fake", FakeMethod()
    exp.seed, exp.fraction, exp.key = 7, 0.5, "test-key"
    exp.dataset_path, exp.mix_path = tmp_path / "data.jsonl", tmp_path / "mix.jsonl"
    exp.dataset_path.write_text(json.dumps({"doc_id": "d1", "text": "original"}),
                                encoding="utf-8")
    exp.mix_path.write_text(json.dumps({"doc_id": "m1", "text": "public text"}),
                            encoding="utf-8")
    exp.lm = FakeLM()
    output = tmp_path / "result"

    def logger(message):
        messages.append(message)
        if "实验报告与水印数据已保存" in message:
            assert (output / "report.json").is_file()
            assert (output / "train_texts.jsonl").is_file()

    result = exp.run(output, log_fn=logger if with_logger else None, stage_fn=progress.append)
    assert progress == ["initialize", "embed", "train", "detect", "results"]
    assert stages == ["build", "train_completion" if completion else "train", "detect"]
    assert result.train_stats == stats
    assert result.detection == {"p_value": 0.02, "score": 2.5, "n": 1,
                                "detail": {}, "alpha": 0.025, "decision": "watermarked"}
    assert json.loads((output / "report.json").read_text())["detection"] == result.detection
    if with_logger:
        assert "开始加载模型" in messages[0]
        assert "实验完成" in messages[-1]
        assert any("训练数据就绪" in message for message in messages)
    else:
        assert messages == []
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""


def test_cli_flushes_progress_to_stderr_and_keeps_stdout_json(monkeypatch, capsys):
    class ProgressStream(io.StringIO):
        flushes = 0

        def flush(self):
            self.flushes += 1
            super().flush()

    progress = ProgressStream()

    class FakeExperiment:
        method = SimpleNamespace(family="family", reference="reference")

        def __init__(self, *args, **kwargs):
            pass

        def run(self, *, out_dir, save_model, log_fn):
            log_fn("train step 1/2 loss=0.4")
            assert progress.flushes == 1
            return SimpleNamespace(method="fake", fraction=0.5, n_train=2,
                                   train_stats={"steps": 2}, detection={"p_value": 0.01},
                                   elapsed_sec=1.0)

    monkeypatch.setattr(cli, "RealExperiment", FakeExperiment)
    monkeypatch.setattr(cli, "load_real_config", lambda path: {})
    monkeypatch.setattr(cli.sys, "stderr", progress)
    args = SimpleNamespace(config="test.json", fraction=0.5, seed=7, save_model=False)
    payload = cli._run_one(args, "fake", None)
    assert progress.getvalue() == "train step 1/2 loss=0.4\n"
    assert json.loads(capsys.readouterr().out) == payload


def test_worker_progress_is_visible_in_log_before_process_exits(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONUNBUFFERED", "0")
    path = tmp_path / "run.log"
    with path.open("wb") as handle:
        worker = subprocess.Popen(
            [sys.executable, "-c",
             "import time; print('train step 1/2 loss=0.4'); time.sleep(30)"],
            env=srv.child_env({}), stdout=handle, stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + 3
        while "train step 1/2" not in srv._log_tail(path) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert worker.poll() is None
        assert "train step 1/2 loss=0.4" in srv._log_tail(path)
    finally:
        worker.terminate()
        worker.wait(timeout=3)
