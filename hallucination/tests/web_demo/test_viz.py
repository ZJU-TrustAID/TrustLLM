"""Live result visualisation blocks reuse the preset ``viz`` schema."""

from __future__ import annotations

import json

import pytest
from lang import use_request_lang
from viz import detection_verdict, detection_viz, mitigation_viz


def _types(blocks: list[dict]) -> list[str]:
    return [block["type"] for block in blocks]


@pytest.mark.parametrize(
    ("method", "intermediates", "expected"),
    [
        ("mtp", {"tokens": ["a", "b"], "token_logprobs": [-0.1, -2.0]}, ["token-bars"]),
        (
            "token_entropy",
            {"tokens": ["a"], "top_logprobs": [[[1, "a", -0.1], [2, "b", -1.5]]]},
            ["token-bars", "logit-table"],
        ),
        (
            "eigenscore",
            {"eigenvalues_gram": [0.1, 2.0], "effective_rank": 1.2, "spectral_entropy": 0.5, "n_samples": 3},
            ["token-bars", "logit-table"],
        ),
        (
            "effective_rank",
            {"singular_values": [3.0, 1.0], "eigenvalues_gram": [9.0, 1.0], "effective_rank": 1.2, "spectral_entropy": 0.5, "n_samples": 3},
            ["token-bars", "logit-table"],
        ),
        ("exact_match", {"samples": ["x"], "raw": {"matches": [1]}}, ["sample-badges"]),
        (
            "response_cosine",
            {"samples": ["x"], "raw": {"cosine_similarities": [0.2], "normalized_similarities": [0.6]}},
            ["sample-badges", "token-bars"],
        ),
        (
            "semantic_entropy",
            {
                "samples": ["x"],
                "raw": {
                    "clusters": [["a", "x"]],
                    "cluster_probabilities": [1.0],
                    "cluster_ids": [0, 0],
                    "semantic_entropy": 0.0,
                    "normalized_semantic_entropy": 0.0,
                    "num_candidates": 2,
                },
            },
            ["sample-badges", "cluster-view", "logit-table"],
        ),
        (
            "selfcheck_ngram",
            {"sentence_details": [{"sentence": "s", "risk": 0.5, "raw": {"avg_neg_logprob": 2.0, "unseen_ngrams": 1, "num_ngrams": 3}}]},
            ["token-bars"],
        ),
        (
            "selfcheck_nli",
            {
                "samples": ["x"],
                "sentence_details": [
                    {
                        "sentence": "s",
                        "risk": 0.5,
                        "raw": {
                            "mean_contradiction": 0.5,
                            "comparisons": [{"sample_index": 0, "entailment": 0.2, "contradiction": 0.5, "neutral": 0.3}],
                        },
                    }
                ],
            },
            ["sample-badges", "unit-cards"],
        ),
        (
            "bertscore",
            {
                "samples": ["x"],
                "sentence_details": [
                    {"sentence": "s", "risk": 0.5, "raw": {"matches": [{"sample_index": 0, "bertscore_f1": 0.7}]}}
                ],
            },
            ["sample-badges", "matrix"],
        ),
        (
            "p_true",
            {"raw": {"prompt": "q", "method": "verbalized", "judge_response": "A"}},
            ["prompt-view", "logit-table"],
        ),
    ],
)
def test_detection_viz_blocks(method, intermediates, expected) -> None:
    blocks = detection_viz(method, {"intermediates": intermediates, "final": {"score": 1.0}})
    assert _types(blocks) == expected
    json.dumps(blocks, ensure_ascii=False)  # API payload must stay serialisable


def test_cove_mitigation_viz_stages() -> None:
    blocks = mitigation_viz(
        "cove",
        {
            "baseline": "b",
            "mitigated": "m",
            "trace": {"plan_raw": "p", "questions": ["q"], "answers": [{"question": "q", "answer": "a"}]},
        },
    )
    assert _types(blocks) == ["qa-chain"]
    stages = blocks[0]["stages"]
    assert [stage["stage"] for stage in stages] == ["baseline", "plan", "verify", "revise"]
    assert stages[2]["questions"] == [{"question": "q", "answer": "a"}]


def test_iti_mitigation_viz_uses_grid_and_runtime_heads() -> None:
    blocks = mitigation_viz(
        "iti",
        {"trace": {"alpha": 15, "heads": [{"layer": 1, "head": 2, "scale": 0.5, "accuracy": 0.8}], "heads_available": 10}},
        iti_grid={"layers": 2, "heads": 3, "values": [[0, 0, 0], [0, 0, 0.8]]},
    )
    assert _types(blocks) == ["head-grid", "logit-table"]
    assert blocks[0]["selected"] == [[1, 2]]
    assert blocks[1]["rows"][0] == ["L1", "H2", "0.800", "0.500", "7.50"]


def test_dola_and_cad_mitigation_viz() -> None:
    dola = mitigation_viz(
        "dola",
        {"trace": {"steps": [{"step": 0, "premature_layer": 10, "jsd": 0.5, "layer_scores": {10: 0.5, 12: 0.2}, "chosen_text": "x"}]}},
    )
    assert _types(dola) == ["layer-curve", "steps-table"]
    assert dola[0]["items"][0]["highlight"] is True

    cad = mitigation_viz(
        "cad",
        {"trace": {"steps": [{"step": 0, "kl_context_vs_no_context": 0.2, "context_top_text": "a", "no_context_top_text": "b", "chosen_text": "c"}]}},
    )
    assert _types(cad) == ["steps-table"]
    assert cad[0]["rows"][0][2:] == ["a", "b", "c"]


def test_unknown_method_has_no_viz() -> None:
    assert detection_viz("nope", {"intermediates": {}}) == []
    assert mitigation_viz("nope", {"trace": {}}) == []


def test_viz_titles_follow_request_language() -> None:
    from lang import use_request_lang

    use_request_lang("en")
    blocks = detection_viz("mtp", {"intermediates": {"tokens": ["a"], "token_logprobs": [-0.1]}})
    assert blocks[0]["title"] == "Per-token generation probability"


@pytest.mark.parametrize(
    ("method", "intermediates", "prompt", "response"),
    [
        (
            "mtp",
            {"tokens": ["a"], "token_logprobs": [-3.22], "raw": {"min_logprob": -3.22, "min_token": "a", "num_tokens": 1}},
            "Q?",
            "A.",
        ),
        (
            "exact_match",
            {"samples": ["x"], "raw": {"matches": [1, 0]}},
            "Q?",
            "A.",
        ),
        (
            "semantic_entropy",
            {
                "samples": ["x"],
                "raw": {"semantic_entropy": 0.9, "normalized_semantic_entropy": 0.5, "num_candidates": 3, "num_semantic_sets": 2},
            },
            "Q?",
            "A.",
        ),
        (
            "eigenscore",
            {"n_samples": 3, "hidden_dim": 8, "effective_rank": 2.0, "spectral_entropy": 0.7, "hidden_state_layer": -1},
            "Q?",
            "",
        ),
        (
            "p_true",
            {"samples": ["x"], "raw": {"method": "verbalized", "judge_response": "A", "brainstormed_answers": ["x"]}},
            "Q?",
            "A.",
        ),
    ],
)
def test_detection_verdict_card(method, intermediates, prompt, response) -> None:
    verdict = detection_verdict(
        method,
        {
            "prompt": prompt,
            "response": response,
            "final": {"score": 0.4, "risk": 0.6},
            "intermediates": intermediates,
            "latency_seconds": 0.3,
        },
    )
    assert verdict["prompt"] == prompt
    assert verdict["response"] == response
    assert verdict["risk"] == 0.6 and verdict["score"] == 0.4
    assert verdict["tone"] == "bad" and verdict["verdict"]
    assert verdict["formula"] and "0.600" in verdict["formula"]
    assert verdict["metrics"]
    assert "0.60" in verdict["threshold"]


def test_factscore_detection_viz_and_verdict() -> None:
    claims = [
        {
            "index": 1,
            "claim": "法国的首都是巴黎。",
            "label": "supported",
            "score": 0.9,
            "evidence_title": "法国首都",
            "evidence_snippet": "法国的首都是巴黎。",
            "entailment": 0.9,
            "contradiction": 0.01,
            "neutral": 0.09,
            "compared": 1,
            "candidates": [{"title": "法国首都", "snippet": "法国的首都是巴黎。", "similarity": 0.8}],
        }
    ]
    payload = {
        "prompt": "法国的首都是哪里？",
        "response": "法国的首都是巴黎。",
        "final": {"score": 1.0, "risk": 0.0},
        "intermediates": {
            "claims": claims,
            "response": "法国的首都是巴黎。",
            "raw": {"claim_count": 1, "supported_ratio": 1.0, "contradicted_ratio": 0.0},
        },
        "latency_seconds": 0.2,
    }
    blocks = detection_viz("factscore", payload)
    assert _types(blocks) == ["fact-split", "retrieval-list", "claim-table", "formula"]
    # 实时模式按句切分、没有调用模型拆原子事实：第 1 步的标题与注释要把这一点说清楚
    assert "切分" in blocks[0]["title"] and "没有调用模型拆解原子事实" in blocks[0]["note"]
    assert blocks[0]["source"] == "法国的首都是巴黎。"
    assert blocks[0]["facts"] == ["法国的首都是巴黎。"]
    assert blocks[1]["items"][0]["candidates"][0]["title"] == "法国首都"
    assert blocks[2]["rows"] == claims
    # 汇总是计算而不是处理步骤：不占步骤号
    assert blocks[3]["unnumbered"] is True
    verdict = detection_verdict("factscore", payload)
    assert "1 − 1/1" in verdict["formula"] and "1 − 1.000" in verdict["formula"]
    assert verdict["metrics"][0]["value"] == "100.0%"


def test_cove_detector_viz_and_verdict() -> None:
    payload = {
        "prompt": "Q?",
        "response": "A.",
        "final": {"score": 0.5, "risk": 0.5},
        "intermediates": {
            "raw": {
                "question_prompt": "prompt",
                "comparisons": [
                    {"question": "q1", "verification_answer": "a1", "contradiction": 0.8, "conflict": True},
                    {"question": "q2", "verification_answer": "a2", "contradiction": 0.2, "conflict": False},
                ],
                "conflict_rate": 0.5,
                "num_questions": 2,
                "verifier": "nli",
            }
        },
        "latency_seconds": 0.3,
    }
    blocks = detection_viz("cove_detector", payload)
    assert _types(blocks) == ["prompt-view", "qa-chain"]
    verdict = detection_verdict("cove_detector", payload)
    assert "1 / 2" in verdict["formula"]
    assert verdict["metrics"][2]["value"] == "nli"


@pytest.mark.parametrize(
    ("mode", "parsed", "details", "risk", "expected_verdict", "expected_confidence"),
    [
        ("binary", {"verdict": "hallucinated", "confidence": 0.9},
         {"source": "verdict", "verdict": "hallucinated", "confidence": 0.9}, 0.9, "Hallucinated", "90.0%"),
        ("continuous", {"hallucination_score": 40, "reason": "partly wrong"},
         {"source": "hallucination_score", "value": 40.0}, 0.4, "40.0", "Hallucination score (0-100)"),
        ("likert", {"faithfulness": 4, "reason": "mostly right"},
         {"source": "faithfulness", "value": 4.0}, 0.25, "4.0", "Faithfulness rating (1-5)"),
    ],
)
def test_llm_judge_viz_and_verdict(mode, parsed, details, risk, expected_verdict, expected_confidence) -> None:
    use_request_lang("en")
    payload = {
        "prompt": "Q?",
        "response": "A.",
        "final": {"score": 1.0 - risk, "risk": risk},
        "intermediates": {
            "raw": {
                "prompt": "judge instructions",
                "judge_response": '{"not strict json"}',
                "parsed": parsed,
                "mode": mode,
                "risk_details": details,
                "judge": "/models/judge",
            }
        },
        "latency_seconds": 0.3,
    }
    blocks = detection_viz("llm_judge", payload)
    assert _types(blocks) == ["prompt-view", "logit-table", "prompt-view"]
    table = {row[0]: row[1] for row in blocks[1]["rows"]}
    assert table["Judge model"] == "/models/judge"
    assert expected_verdict in table["Verdict"]
    verdict = detection_verdict("llm_judge", payload)
    assert f"risk = {risk:.3f}" in verdict["formula"]
    assert expected_verdict in verdict["metrics"][0]["value"]
    assert verdict["metrics"][1]["value"] == expected_confidence
