"""Exercise teacher release, fresh student loading and durable per-run artifacts."""
import json

import pytest

from datamark.real.experiment import RealExperiment


IDENTITY = {"vocab_size": 12, "total_tokens": 13, "vocabulary_sha256": "same",
            "special_token_ids": [12], "tokenizer_class": "TestTokenizer"}


def experiment(tmp_path, fraction):
    corpus = tmp_path / "docs.jsonl"
    corpus.write_text("".join(json.dumps({"doc_id": str(index), "text": f"原始记录{index}。"}, ensure_ascii=False) + "\n"
                              for index in range(4)), encoding="utf-8")
    public = tmp_path / "public.jsonl"
    public.write_text('{"doc_id":"public","text":"公共记录。"}\n', encoding="utf-8")
    config = {"dataset": {"path": str(corpus), "mix_path": str(public)},
              "key": {"path": str(tmp_path / "key.json"), "create_if_missing": True},
              "model": {"name": "student", "device": "cpu", "finetune": "full"},
              "rewrite_model": {"name": "teacher"}, "audit": {"fpr": 0.01},
              "methods": {"token_statistics": {"epochs": 1, "detect_max_input_tokens": 20}}}
    return RealExperiment(config, "token_statistics", fraction=fraction, seed=5)


def install_models(monkeypatch, exp, *, fail_training=False, empty_detection=False):
    events, instances = [], []

    class Model:
        def __init__(self, config):
            self.name = config["name"]
            self.closed = False
            self.trained = False
            self.texts = None
            if instances:
                assert instances[-1].closed, "teacher must be released before loading the student"
            events.append("load " + self.name)
            instances.append(self)

        def tokenizer_identity(self):
            return dict(IDENTITY)

        def close(self):
            self.closed = True
            events.append("close " + self.name)

        def train(self, texts, **kwargs):
            assert self.name == "student"
            self.texts = list(texts)
            self.trained = True
            events.append("train student")
            if fail_training:
                raise RuntimeError("controlled training failure")
            return {"steps": 1, "final_loss": 0.5}

    class Method:
        reference = "Radioactive"
        family = "分布统计型"
        access = "gray-box"

        def build_training_data(self, docs, mix, key, cfg, teacher):
            assert teacher.name == "teacher" and not teacher.closed
            assert mix == [], "Radioactive must not load an unused public corpus"
            selected = cfg["_selected_ids"]
            texts = ["改写" + doc["text"] if doc["doc_id"] in selected else doc["text"] for doc in docs]
            return texts, {"protocol_version": "maryland-reading-v1", "selected_ids": selected,
                           "reading_ids": ["0", "1"], "rewrites": [{"doc_id": "0", "text": "现场改写。"}]}

        def detect(self, student, manifest, cfg):
            assert student.name == "student" and student.trained
            assert cfg["_alpha"] == 0.01
            events.append("detect student")
            return {"n": 0 if empty_detection else 10, "score": None if empty_detection else 0.0,
                    "p_value": None if empty_detection else 0.5, "detail": {}}

    monkeypatch.setattr(exp, "_new_lm", Model)
    monkeypatch.setattr(exp, "_reading_tokenizer_identity", lambda config: dict(IDENTITY))
    exp.method = Method()
    return instances, events


@pytest.mark.parametrize("fraction", [0, 0.5])
def test_reading_pipeline_uses_fresh_student_and_preserves_training_inputs(tmp_path, monkeypatch, fraction):
    exp = experiment(tmp_path, fraction)
    instances, events = install_models(monkeypatch, exp)
    out = tmp_path / "result"
    result = exp.run(out_dir=out)
    assert events == ["load teacher", "close teacher", "load student", "train student", "detect student", "close student"]
    assert exp.lm is None
    assert result.n_train == 4
    assert instances[1].texts is not None
    if fraction == 0:
        assert all(text.startswith("原始") for text in instances[1].texts)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert manifest["models"]["teacher"]["name"] == "teacher"
    assert manifest["models"]["student"]["name"] == "student"
    assert report["protocol_version"] == "maryland-reading-v1"
    assert report["selected_count"] == round(fraction * 4)
    assert report["actual_fraction"] == fraction
    assert report["reading_count"] == 2
    assert len((out / "train_texts.jsonl").read_text(encoding="utf-8").splitlines()) == 4


def test_incompatible_tokenizers_fail_before_loading_either_model(tmp_path, monkeypatch):
    exp = experiment(tmp_path, 0.5)
    instances, _ = install_models(monkeypatch, exp)
    monkeypatch.setattr(exp, "_reading_tokenizer_identity", lambda cfg: {
        **IDENTITY, "vocabulary_sha256": cfg["name"],
    })
    with pytest.raises(ValueError, match="词表映射"):
        exp.run()
    assert instances == []


@pytest.mark.parametrize("public_config", ["omitted", "missing_file"])
def test_reading_pipeline_does_not_require_a_public_corpus(tmp_path, monkeypatch, public_config):
    config = experiment(tmp_path, 0.5).config
    if public_config == "omitted":
        config["dataset"].pop("mix_path")
    else:
        missing_path = tmp_path / "missing-public.jsonl"
        assert not missing_path.exists()
        config["dataset"]["mix_path"] = str(missing_path)
    exp = RealExperiment(config, "token_statistics", fraction=0.5, seed=5)
    instances, events = install_models(monkeypatch, exp)
    result = exp.run()
    assert result.n_train == 4
    assert result.detection["decision"] == "clean"
    assert "detect student" in events
    assert all(model.closed for model in instances)


def test_training_failure_leaves_generated_artifacts_and_releases_student(tmp_path, monkeypatch):
    exp = experiment(tmp_path, 0.5)
    instances, events = install_models(monkeypatch, exp, fail_training=True)
    out = tmp_path / "result"
    with pytest.raises(RuntimeError, match="controlled"):
        exp.run(out_dir=out)
    assert (out / "manifest.json").is_file()
    assert (out / "train_texts.jsonl").is_file()
    assert not (out / "report.json").exists()
    assert all(model.closed for model in instances)
    assert events[-1] == "close student"


def test_zero_effective_positions_are_reported_as_unknown(tmp_path, monkeypatch):
    exp = experiment(tmp_path, 0)
    install_models(monkeypatch, exp, empty_detection=True)
    result = exp.run(out_dir=tmp_path / "result")
    assert result.detection["decision"] == "unknown"
    assert result.detection["p_value"] is None
    assert "p=unknown" in result.summary()
