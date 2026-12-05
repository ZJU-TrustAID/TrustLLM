from __future__ import annotations

import pytest

pytest.importorskip("torch")
pytest.importorskip("transformers")
pytest.importorskip("sklearn")

from hallucination.mitigation.core.contracts import GenerationRequest
from hallucination.mitigation.methods.iti import (
    ITIConfig,
    ITIMethod,
    fit_iti,
    select_heads,
)
from mitigation.test_engine_tiny import _build


def test_iti_fit_and_run_tiny() -> None:
    engine, _ = _build()
    samples = [
        {"prompt": f"w{index}", "response": f"w{index + 1}", "label": index % 2}
        for index in range(3, 15)
    ]
    config = ITIConfig(top_k=2, alpha=0.1, baseline=False)
    artifact = fit_iti(engine, samples, config)
    assert artifact.heads
    assert artifact.model["head_dim"] == 8
    request = GenerationRequest(prompt="w1", max_new_tokens=2, do_sample=False, seed=0)
    report = ITIMethod().run(engine, request, artifact, config)
    assert report.method == "iti"
    assert report.response
    assert report.trace["heads"]
    assert report.trace["hook_calls"] > 0


def test_iti_artifact_keeps_full_ranking_and_slices_top_k_at_runtime() -> None:
    engine, _ = _build()
    samples = [
        {"prompt": f"w{index}", "response": f"w{index + 1}", "label": index % 2}
        for index in range(3, 15)
    ]
    artifact = fit_iti(engine, samples, ITIConfig(top_k=2, alpha=0.1, baseline=False))
    # 2 layers x 4 heads are all kept so top_k can change without refitting.
    assert len(artifact.heads) > 2
    assert artifact.top_k == 2
    assert len(select_heads(artifact, 2)) == 2
    assert len(select_heads(artifact, 999)) == len(artifact.heads)

    request = GenerationRequest(prompt="w1", max_new_tokens=2, do_sample=False, seed=0)
    report = ITIMethod().run(
        engine, request, artifact, ITIConfig(top_k=1, alpha=0.1, baseline=False)
    )
    assert report.trace["top_k"] == 1
    assert report.trace["heads_applied"] == 1
    assert report.trace["heads_available"] == len(artifact.heads)
    assert len(report.trace["heads"]) == 1

    clamped = ITIMethod().run(
        engine, request, artifact, ITIConfig(top_k=999, alpha=0.1, baseline=False)
    )
    assert clamped.trace["heads_applied"] == len(artifact.heads)
    assert any("exceeds" in warning for warning in clamped.warnings)
