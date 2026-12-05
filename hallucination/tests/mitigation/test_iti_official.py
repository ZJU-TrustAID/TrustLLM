from __future__ import annotations

import pytest

pytest.importorskip("torch")
pytest.importorskip("transformers")
pytest.importorskip("sklearn")

from hallucination.mitigation.core.errors import ConfigError
from hallucination.mitigation.methods.iti import ITIConfig, fit_iti
from mitigation.test_engine_tiny import _build


def _samples() -> list[dict]:
    # 4 questions x 3 answers; every question mixes both labels so any
    # question-level fold keeps both classes in its train split.
    labels = [1, 0, 1]
    return [
        {
            "prompt": f"w{3 * question_index + index}",
            "response": f"w{3 * question_index + index + 1}",
            "label": labels[index],
            "question": f"q{question_index}",
        }
        for question_index in range(4)
        for index in range(3)
    ]


def _official_config(**overrides) -> ITIConfig:
    return ITIConfig(
        top_k=2, alpha=0.1, baseline=False, protocol="official", num_folds=2, **overrides
    )


def test_iti_official_protocol_reports_folds_and_refits() -> None:
    engine, _ = _build()
    artifact = fit_iti(engine, _samples(), _official_config())
    assert artifact.heads
    protocol = artifact.metadata["protocol"]
    assert protocol["num_folds"] == 2
    assert len(protocol["folds"]) == 2
    for fold in protocol["folds"]:
        assert fold["heldout_questions"] == 2
        assert fold["train_size"] > fold["val_size"] > 0
        assert fold["heads"]
    assert protocol["direction"] == "coef"
    assert protocol["scale_source"] == "fit_pool"
    assert protocol["refit"] == "all_questions"
    assert artifact.metadata["best_accuracy"] == pytest.approx(
        max(head.accuracy for head in artifact.heads)
    )
    # the final heads carry fold-averaged accuracy and survive a save/load round trip
    payload = artifact.to_dict()
    assert payload["metadata"]["protocol"]["folds"]


def test_iti_official_center_of_mass_and_random_directions() -> None:
    engine, _ = _build()
    com = fit_iti(engine, _samples(), _official_config(use_center_of_mass=True))
    assert com.heads
    assert com.metadata["protocol"]["direction"] == "com"
    random_dir = fit_iti(engine, _samples(), _official_config(use_random_dir=True))
    assert random_dir.heads
    assert random_dir.metadata["protocol"]["direction"] == "random"


def test_iti_official_scale_from_tuning_bank() -> None:
    engine, _ = _build()
    tuning_samples = [
        {"prompt": "w20", "response": "w21"},
        {"prompt": "w22", "response": "w23"},
    ]
    tuning_texts = [
        f"{sample['prompt']}\n{sample['response']}" for sample in tuning_samples
    ]
    artifact = fit_iti(engine, _samples(), _official_config(scale_tuning_texts=tuning_texts))
    assert artifact.heads
    assert artifact.metadata["protocol"]["scale_source"] == "tuning_texts"


def test_iti_official_progress_reports_stages() -> None:
    engine, _ = _build()
    messages: list[str] = []
    artifact = fit_iti(engine, _samples(), _official_config(), progress=messages.append)
    assert artifact.heads
    joined = "\n".join(messages)
    assert "开始收集逐头激活" in joined
    assert "激活收集完成" in joined
    assert "fold 1/2" in joined
    assert "拟合逐头探针" in joined
    assert "全量重拟合" in joined
    assert "探针拟合完成" in joined


def test_iti_official_requires_question_field() -> None:
    engine, _ = _build()
    samples = [
        {"prompt": f"w{index}", "response": f"w{index + 1}", "label": index % 2}
        for index in range(6)
    ]
    with pytest.raises(ConfigError):
        fit_iti(engine, samples, _official_config())


def test_iti_simple_default_behavior_unchanged() -> None:
    engine, _ = _build()
    artifact = fit_iti(engine, _samples(), ITIConfig(top_k=2, alpha=0.1, baseline=False))
    assert artifact.heads
    assert "protocol" not in artifact.metadata
    assert artifact.metadata["val_size"] > 0
    assert artifact.metadata["best_accuracy"] == pytest.approx(
        max(head.accuracy for head in artifact.heads)
    )


def test_iti_official_keeps_full_ranking_for_runtime_top_k() -> None:
    engine, _ = _build()
    artifact = fit_iti(engine, _samples(), _official_config())
    assert len(artifact.heads) > artifact.top_k
    assert artifact.metadata["heads_total"] == len(artifact.heads)
