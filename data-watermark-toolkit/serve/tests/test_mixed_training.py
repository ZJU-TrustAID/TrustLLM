"""Mixed raw-text and auxiliary-answer training keeps both supervised objectives."""
from __future__ import annotations

import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "toolkit"))

from datamark.real.experiment import RealExperiment
from datamark.real.lm import TrainableLM


@pytest.mark.parametrize("p_value,decision", [(0.001, "watermarked"), (None, "inconclusive")])
@pytest.mark.parametrize("pairs", [[], [("judge question", "Yes.")]])
def test_mixed_protocol_uses_originals_and_saves_auxiliary_evidence(
        tmp_path, pairs, p_value, decision):
    class FakeLM:
        def train_mixed(self, texts, auxiliary, **kwargs):
            assert texts == ["novel paragraph"]
            assert auxiliary == pairs
            return {"steps": 1, "epochs": 1, "final_loss": 0.5}

    class FakeMethod:
        reference, family, access = "reference", "trigger", "black-box"

        def build_training_data(self, docs, mix, key, cfg, lm):
            assert mix == []
            return [doc["text"] for doc in docs + mix], {
                "protocol": "doublei_input_v2",
                "_training_protocol": "mixed_lm_completion",
                "_train_pairs": pairs,
            }

        def detect(self, lm, manifest, cfg):
            assert "_train_pairs" not in manifest
            assert "_training_protocol" not in manifest
            assert manifest["training_protocol"] == "mixed_lm_completion"
            return {"p_value": p_value, "score": 0.5, "n": 200, "detail": {}}

    experiment = object.__new__(RealExperiment)
    experiment.config = {"model": {"name": "fake"}, "audit": {"fpr": 0.01}}
    experiment.method_name, experiment.method = "trigger_behavior", FakeMethod()
    experiment.seed, experiment.fraction, experiment.key = 7, 0.5, "key"
    experiment.dataset_path, experiment.mix_path = tmp_path / "data.jsonl", tmp_path / "mix.jsonl"
    for path, text in ((experiment.dataset_path, "novel paragraph"),
                       (experiment.mix_path, "public paragraph")):
        path.write_text(json.dumps({"doc_id": path.name, "text": text}), encoding="utf-8")
    experiment.lm = FakeLM()
    output = tmp_path / "result"
    result = experiment.run(output)
    assert result.n_train == 1 + len(pairs)
    assert result.detection["decision"] == decision
    assert "decision=" + decision in result.summary()
    saved = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert saved["meta"]["n_normal_texts"] == 1
    assert saved["meta"]["n_auxiliary_samples"] == len(pairs)
    evidence = [json.loads(row) for row in
                (output / "auxiliary_train_pairs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert evidence == [{"prompt": prompt, "answer": answer} for prompt, answer in pairs]
    originals = [json.loads(row)["text"] for row in
                 (output / "train_texts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert originals == ["novel paragraph"]


def tiny_lm():
    torch = pytest.importorskip("torch")

    class TinyModel(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.embedding = torch.nn.Embedding(64, 4)
            self.output = torch.nn.Linear(4, 64)
            self.config = SimpleNamespace(use_cache=True)
            self.calls = []

        def forward(self, input_ids, attention_mask):
            logits = self.output(self.embedding(input_ids))
            call = {"ids": input_ids.detach().clone(), "mask": attention_mask.detach().clone()}
            logits.register_hook(lambda grad: call.update(gradient=grad.detach().clone()))
            self.calls.append(call)
            return SimpleNamespace(logits=logits)

    lm = object.__new__(TrainableLM)
    lm.torch, lm.device, lm.optimizer = torch, "cpu", "adamw"
    lm.model = TinyModel()
    lm.tokenizer = SimpleNamespace(eos_token_id=1, pad_token_id=0)
    lm.encode = lambda text: [ord(char) % 60 + 2 for char in text]
    return lm


def test_mixed_training_covers_long_original_and_masks_only_auxiliary_prompt():
    lm = tiny_lm()
    before = lm.model.output.weight.detach().clone()
    text, prompt, answer = "ABCDEFGHIJKL", "Q?", "Yes"
    result = lm.train_mixed([text], [(prompt, answer)], epochs=1, max_length=8,
                            batch_size=2, grad_accum=3, seed=2)
    assert result["normal_lm_samples"] == 2
    assert result["normal_lm_tokens"] == len(text)
    assert result["auxiliary_completion_samples"] == 1
    assert result["auxiliary_completion_tokens"] == len(answer) + 1
    assert result["steps"] == 2 and result["optimizer_steps"] == 1
    assert not lm.torch.equal(before, lm.model.output.weight)
    expected = lm.encode(text) + [1]
    windows = [expected[:8], expected[7:]]
    auxiliary = lm.encode(prompt + answer) + [1]
    for call in lm.model.calls:
        for row in range(len(call["ids"])):
            length = int(call["mask"][row].sum())
            ids = call["ids"][row, :length].tolist()
            gradient = call["gradient"][row]
            if ids == auxiliary:
                assert gradient[:len(prompt) - 1].abs().sum() == 0
                assert gradient[len(prompt) - 1:length - 1].abs().sum() > 0
            else:
                assert ids in windows
                assert (gradient[:length - 1].abs().sum(dim=1) > 0).all()
            assert gradient[length - 1:].abs().sum() == 0
    assert not lm.model.training and lm.model.config.use_cache


def test_mixed_training_rejects_truncated_watermark_condition_before_updating_model():
    lm = tiny_lm()
    with pytest.raises(ValueError, match="完整保留"):
        lm.train_mixed(["original"], [("long question", "Yes")], max_length=8)
    assert lm.model.calls == []
