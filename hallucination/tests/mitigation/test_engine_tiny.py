from __future__ import annotations

import pytest

pytest.importorskip("torch")
pytest.importorskip("transformers")
pytest.importorskip("tokenizers")

import torch
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace
from transformers import LlamaConfig, LlamaForCausalLM, PreTrainedTokenizerFast

from hallucination.mitigation.core.artifacts import SteeringArtifact
from hallucination.mitigation.core.contracts import GenerationRequest
from hallucination.mitigation.engine.hf import HFEngine
from hallucination.mitigation.methods.caa import CAAConfig, CAAMethod, fit_caa
from hallucination.mitigation.methods.cad import CADConfig, CADMethod
from hallucination.mitigation.methods.dola import DoLaConfig, DoLaMethod


def _build() -> tuple[HFEngine, PreTrainedTokenizerFast]:
    vocab_tokens = ["<pad>", "<bos>", "<eos>", "<unk>"] + [f"w{i}" for i in range(28)]
    vocab = {token: index for index, token in enumerate(vocab_tokens)}
    backend = Tokenizer(WordLevel(vocab, unk_token="<unk>"))
    backend.pre_tokenizer = Whitespace()
    tokenizer = PreTrainedTokenizerFast(
        tokenizer_object=backend,
        bos_token="<bos>",
        eos_token="<eos>",
        pad_token="<pad>",
        unk_token="<unk>",
    )
    # Disable EOS so the tiny random model always reaches max_new_tokens.
    tokenizer.eos_token_id = None
    config = LlamaConfig(
        vocab_size=len(vocab_tokens),
        hidden_size=32,
        intermediate_size=64,
        num_hidden_layers=2,
        num_attention_heads=4,
        num_key_value_heads=4,
        max_position_embeddings=128,
    )
    # Fixed seed: the tiny model's random weights decide whether the near-chance
    # steering probes land on the passing side; unseeded init made this suite flaky.
    torch.manual_seed(0)
    model = LlamaForCausalLM(config).eval()
    return HFEngine(model, tokenizer, device="cpu"), tokenizer


def test_dola_tiny_end_to_end() -> None:
    engine, _ = _build()
    request = GenerationRequest(
        prompt="w1 w2 w3", max_new_tokens=3, do_sample=False, seed=0
    )
    report = DoLaMethod().run(
        engine,
        request,
        DoLaConfig(candidate_premature_layers=[0], mature_layer=2, baseline=False),
    )
    assert report.method == "dola"
    assert report.response
    assert report.trace["steps"]


def test_dola_trace_lists_candidate_logits_for_display() -> None:
    """Per step the tokens DoLa chose between with the mature / premature logits behind the
    contrast, the strongest candidates APC removed, and (first step) the per-layer logit table."""
    engine, _ = _build()
    report = DoLaMethod().run(
        engine,
        GenerationRequest(prompt="w1 w2 w3", max_new_tokens=3, do_sample=False, seed=0),
        DoLaConfig(candidate_premature_layers=[0], mature_layer=2, baseline=False),
    )
    first, *rest = report.trace["steps"]
    fields = {"token", "text", "mature_logit", "premature_logit", "mature_probability", "contrast_probability", "pruned"}
    for step in report.trace["steps"]:
        candidates = step["candidates"]
        assert 0 < len(candidates) <= 7 and all(fields <= set(item) for item in candidates)
        # The picked token and the mature-layer argmax are both listed; the picked one survived APC
        assert {first["chosen_token"], first["baseline_token"]} <= {item["token"] for item in candidates}
        assert any(item["token"] == step["chosen_token"] and not item["pruned"] for item in candidates)
        assert step["chosen_probability"] == pytest.approx(
            next(item["contrast_probability"] for item in candidates if item["token"] == step["chosen_token"])
        )
        pruned = step["pruned_tokens"]
        assert len(pruned) <= 3 and all(fields - {"pruned"} <= set(item) for item in pruned)
        assert all(item["mature_probability"] < DoLaConfig().relative_top for item in pruned)
    table = first["layer_table"]
    assert table["tokens"] == [item["token"] for item in first["candidates"]]
    assert [row["layer"] for row in table["rows"]] == [2, 0]           # mature layer + every candidate layer
    for row in table["rows"]:
        assert len(row["logits"]) == len(table["tokens"])
    assert not any("layer_table" in step for step in rest)              # only the first step carries the table


def test_cad_trace_lists_candidate_logits_for_display() -> None:
    """Per step the strongest tokens of the merged distribution with the logits and probabilities of both views."""
    engine, _ = _build()
    report = CADMethod().run(
        engine,
        GenerationRequest(prompt="w5", context="w1 w2 w3", max_new_tokens=3, do_sample=False, seed=0),
        CADConfig(alpha=0.5, context_template="plain", baseline=True),
    )
    fields = {"token", "text", "context_logit", "no_context_logit", "context_probability",
              "no_context_probability", "combined_probability"}
    for step in report.trace["steps"]:
        candidates = step["candidates"]
        assert 0 < len(candidates) <= 7 and all(fields <= set(item) for item in candidates)
        tokens = {item["token"] for item in candidates}
        assert {step["chosen_token"], step["context_top"], step["no_context_top"]} <= tokens
        probabilities = [item["combined_probability"] for item in candidates]
        assert probabilities == sorted(probabilities, reverse=True)   # strongest of the merged distribution first
        assert step["chosen_probability"] == pytest.approx(
            next(item["combined_probability"] for item in candidates if item["token"] == step["chosen_token"])
        )


def test_cad_alpha_zero_matches_context_baseline() -> None:
    engine, _ = _build()
    request = GenerationRequest(
        prompt="w5",
        context="w1 w2 w3",
        max_new_tokens=3,
        do_sample=False,
        seed=0,
    )
    report = CADMethod().run(
        engine, request, CADConfig(alpha=0.0, context_template="plain", baseline=True)
    )
    assert report.baseline is not None
    assert report.response == report.baseline


def test_caa_fit_and_run_tiny() -> None:
    engine, _ = _build()
    pairs = [
        {"prompt": "w1", "positive": "w2", "negative": "w3"},
        {"prompt": "w4", "positive": "w5", "negative": "w6"},
        {"prompt": "w7", "positive": "w8", "negative": "w9"},
    ]
    config = CAAConfig(layer=1, multiplier=0.5, baseline=False)
    artifact = fit_caa(engine, pairs, config)
    assert isinstance(artifact, SteeringArtifact)
    assert artifact.vector.shape == (32,)
    request = GenerationRequest(prompt="w10", max_new_tokens=2, do_sample=False, seed=0)
    report = CAAMethod().run(engine, request, artifact, config)
    assert report.response
    assert report.trace["layer"] == 1
    assert report.trace["hook_calls"] > 0
