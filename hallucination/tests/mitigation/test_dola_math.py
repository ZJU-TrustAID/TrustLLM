from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from hallucination.mitigation.core.contracts import GenerationRequest
from hallucination.mitigation.methods.dola import (
    DoLaConfig,
    DoLaMethod,
    apc_mask,
    contrast_logits,
    jsd,
    select_premature_layer,
)


def test_jsd_zero_for_identical_distributions() -> None:
    logits = np.array([0.0, 1.0, 2.0])
    assert jsd(logits, logits) == 0.0


def test_jsd_positive_for_different_distributions() -> None:
    assert jsd(np.array([10.0, 0.0]), np.array([0.0, 10.0])) > 0.0


def test_select_premature_layer_prefers_largest_divergence() -> None:
    mature = np.array([0.0, 10.0, -5.0])
    candidates = {
        2: np.array([0.0, 10.0, -5.0]),
        4: np.array([10.0, 0.0, -5.0]),
    }
    layer, scores = select_premature_layer(mature, candidates)
    assert layer == 4
    assert scores[4] > scores[2]


def test_apc_mask_keeps_only_relative_top() -> None:
    masked = apc_mask(np.array([0.0, -10.0, 5.0]), 0.1)
    assert np.isfinite(masked[2])
    assert not np.isfinite(masked[1])
    assert not np.isfinite(masked[0])


def test_contrast_logits_is_stable_and_finite() -> None:
    mature = np.array([1.0, 2.0, 3.0])
    premature = np.array([3.0, 2.0, 1.0])
    out = contrast_logits(mature, premature, relative_top=0.1, post_softmax=True)
    assert out.shape == mature.shape
    assert np.all(np.isfinite(out))


class _ScriptedEngine:
    """Fixed per-layer logits at every decoding step over a six-word vocabulary (index 0 is never kept)."""

    num_layers = 2
    eos_token_id = None

    def fingerprint(self) -> dict[str, str]:
        return {"model": "scripted"}

    def __init__(self, logits: list[dict[int, np.ndarray]]) -> None:
        self.logits = logits  # [step][layer] -> logits over the vocabulary
        self.position = 0

    def encode(self, text: str) -> list[int]:
        return [0]

    def decode(self, ids: list[int]) -> str:
        return " ".join(".abcdef"[int(index)] for index in ids)

    def prefill(self, prompt_ids, output_hidden_states: bool = False):
        return SimpleNamespace(hidden_states=self._hidden(), state=None)

    def project_layer(self, hidden_states, layer: int) -> np.ndarray:
        return self.logits[min(self.position, len(self.logits) - 1)][layer]

    def step(self, state, token, output_hidden_states: bool = False):
        self.position += 1
        return SimpleNamespace(hidden_states=self._hidden(), state=None)

    def _hidden(self):
        return tuple(np.zeros((1, 1)) for _ in range(self.num_layers + 1))


def test_dola_trace_lists_the_candidates_it_chose_between() -> None:
    """The mature layer prefers "a"; the premature layer prefers "a" far more strongly, so the contrast
    flips the pick to "b". The trace lists both with the logits behind the contrast, the tokens APC
    removed, and the per-layer table of the first step."""
    step = {2: np.array([-20.0, 5.0, 4.6, 0.0, -2.0, -3.0]), 0: np.array([-20.0, 5.0, 0.0, 0.0, 0.0, 0.0])}
    report = DoLaMethod().run(
        _ScriptedEngine([step, step]),
        GenerationRequest(prompt="p", max_new_tokens=2, do_sample=False, seed=0),
        DoLaConfig(candidate_premature_layers=[0], mature_layer=2, baseline=False),
    )
    assert report.response == "b b"
    first, second = report.trace["steps"]
    assert (first["baseline_text"], first["chosen_text"]) == ("a", "b")
    assert [(item["text"], item["pruned"]) for item in first["candidates"]] == [("b", False), ("a", False)]
    assert first["candidates"][0]["contrast_probability"] > 0.98
    assert [first["candidates"][0]["mature_logit"], first["candidates"][0]["premature_logit"]] == [4.6, 0.0]
    assert [first["candidates"][1]["mature_logit"], first["candidates"][1]["premature_logit"]] == [5.0, 5.0]
    # APC removes everything below 10% of the top mature probability; the strongest three are kept
    assert [item["text"] for item in first["pruned_tokens"]] == ["c", "d", "e"]
    assert [item["mature_logit"] for item in first["pruned_tokens"]] == [0.0, -2.0, -3.0]
    assert first["layer_table"] == {
        "tokens": [2, 1],
        "rows": [{"layer": 2, "logits": [4.6, 5.0]}, {"layer": 0, "logits": [0.0, 5.0]}],
    }
    assert "layer_table" not in second and second["candidates"][0]["text"] == "b"
