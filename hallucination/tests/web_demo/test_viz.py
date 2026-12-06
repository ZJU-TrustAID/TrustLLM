"""Live result visualisation blocks reuse the preset ``viz`` schema."""

from __future__ import annotations

import json
import math

import presets_detection
import pytest
from lang import use_request_lang
from presets_detection import run_detection_method
from viz import (
    detection_compare,
    detection_token_marks,
    detection_verdict,
    detection_viz,
    detection_warnings,
    mitigation_changed,
    mitigation_compare,
    mitigation_marks,
    mitigation_viz,
)


def _types(blocks: list[dict]) -> list[str]:
    return [block["type"] for block in blocks]


@pytest.mark.parametrize(
    ("method", "intermediates", "expected"),
    [
        # 白盒三组与预设同序列：词元概率 = 概率条 → 代入公式；词元熵 = 概率条（候选分布作附属表）→ 取平均；
        # 表征分析 = 特征值 / 奇异值谱 → 换算风险（采样回答与矩阵块要有相应数据才画，见 test_spectrum_viz）
        ("mtp", {"tokens": ["a", "b"], "token_logprobs": [-0.1, -2.0]}, ["token-bars", "formula"]),
        (
            "token_entropy",
            {"tokens": ["a"], "top_logprobs": [[[1, "a", -0.1], [2, "b", -1.5]]]},
            ["token-bars", "formula"],
        ),
        (
            "eigenscore",
            {"eigenvalues_gram": [0.1, 2.0], "effective_rank": 1.2, "spectral_entropy": 0.5, "n_samples": 3},
            ["token-bars", "formula"],
        ),
        (
            "effective_rank",
            {"singular_values": [3.0, 1.0], "eigenvalues_gram": [9.0, 1.0], "effective_rank": 1.2, "spectral_entropy": 0.5, "n_samples": 3},
            ["token-bars", "formula"],
        ),
        # 一致性方法：采样 → 逐条比对 → 聚合成风险，每步一块（见下方 consistency 测试）
        ("exact_match", {"samples": ["x"], "raw": {"matches": [1]}}, ["sample-badges", "sample-badges", "formula"]),
        (
            "response_cosine",
            {"samples": ["x"], "raw": {"cosine_similarities": [0.2], "normalized_similarities": [0.6]}},
            ["sample-badges", "logit-table", "formula"],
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
            # 没有 pair_labels 的旧结果不画空的 NLI 判定表
            ["sample-badges", "cluster-view", "formula"],
        ),
        (
            "selfcheck_ngram",
            {"sentence_details": [{"sentence": "s", "risk": 0.5, "raw": {"avg_neg_logprob": 2.0, "unseen_ngrams": 1, "num_ngrams": 3}}]},
            ["sample-badges", "fact-split", "logit-table", "formula"],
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
            ["sample-badges", "fact-split", "unit-cards", "formula"],
        ),
        (
            "bertscore",
            {
                "samples": ["x"],
                "sentence_details": [
                    {"sentence": "s", "risk": 0.5, "raw": {"matches": [{"sample_index": 0, "bertscore_f1": 0.7}]}}
                ],
            },
            ["sample-badges", "fact-split", "logit-table", "formula"],
        ),
        (
            "p_true",
            {"raw": {"prompt": "q", "method": "verbalized", "judge_response": "A"}},
            ["prompt-view", "logit-table"],
        ),
        (
            "p_true",
            {
                "samples": ["x", "y"],
                "raw": {
                    "prompt": "q",
                    "method": "logprob",
                    "token_details": {
                        "true_logprob": -1.609,
                        "false_logprob": -0.223,
                        "true_probability": 0.2,
                        "false_probability": 0.8,
                        "normalized": False,
                    },
                },
            },
            ["prompt-view", "logit-table", "formula"],
        ),
    ],
)
def test_detection_viz_blocks(method, intermediates, expected) -> None:
    blocks = detection_viz(method, {"intermediates": intermediates, "final": {"score": 1.0}})
    assert _types(blocks) == expected
    json.dumps(blocks, ensure_ascii=False)  # API payload must stay serialisable


def _titles(blocks) -> list[str]:
    return [block["title"] for block in blocks]


def test_cove_mitigation_viz_is_the_four_backend_stages() -> None:
    blocks = mitigation_viz(
        "cove",
        {
            "baseline": "b",
            "mitigated": "m",
            "trace": {"plan_raw": "p", "questions": ["q", "r"], "answers": [{"question": "q", "answer": "a"}]},
        },
    )
    assert _types(blocks) == ["text-view", "prompt-view", "qa-chain", "text-view"]
    assert [blocks[0]["text"], blocks[1]["text"], blocks[3]["text"]] == ["b", "p", "m"]
    assert blocks[2]["questions"] == [{"question": "q", "answer": "a"}]
    assert _titles(blocks) == ["第 1 步 · 生成基线草稿", "第 2 步 · 让模型为草稿规划验证问题",
                               "第 3 步 · 逐题独立作答", "第 4 步 · 依据验证问答修订"]
    assert "2 个验证问题" in blocks[1]["note"]


def test_iti_mitigation_viz_steps() -> None:
    blocks = mitigation_viz(
        "iti",
        {"mitigated": "m", "trace": {"alpha": 15, "hook_calls": 7, "heads_available": 10,
                                     "heads": [{"layer": 1, "head": 2, "scale": 0.5, "accuracy": 0.8}]}},
        iti_grid={"layers": 2, "heads": 3, "values": [[0, 0, 0], [0, 0, 0.8]], "samples": 16},
    )
    assert _types(blocks) == ["logit-table", "logit-table", "head-grid", "logit-table", "text-view"]
    assert blocks[0]["rows"] == [["标注样本数", "16"]]
    assert blocks[1]["rows"][0] == ["层 × 头", "2 × 3"]
    assert blocks[2]["selected"] == [[1, 2]]
    assert blocks[3]["rows"][0] == ["L1", "H2", "0.800", "0.500", "7.50"]
    assert blocks[4]["text"] == "m" and "7 次" in blocks[4]["note"]
    # 没有拟合产物也没有选中头时，第 3、4 步（探针网格、偏置表）无数据可画；步骤号保持不变
    bare = mitigation_viz("iti", {"trace": {}})
    assert _titles(bare) == ["第 1 步 · 准备带真实/虚假标签的问答样本",
                             "第 2 步 · 收集每个（层，头）在样本末词元上的激活",
                             "第 5 步 · 推理时在选中头的 o_proj 输入上注入偏置并生成"]
    assert bare[0]["rows"] == [["标注样本数", "—"]]


def test_dola_and_cad_mitigation_viz() -> None:
    dola = mitigation_viz(
        "dola",
        {
            "baseline": "b",
            "mitigated": "m",
            "trace": {
                "mature_layer": 32,
                "candidate_premature_layers": [16, 18],
                "relative_top": 0.1,
                "steps": [
                    {
                        "step": 0, "premature_layer": 10, "jsd": 0.5,
                        "layer_scores": {10: 0.5, 12: 0.2}, "chosen_text": "x", "chosen_token": 7,
                        "chosen_probability": 0.6, "baseline_text": "y", "baseline_token": 3,
                        "top_tokens": [{"token": 7, "text": "x", "probability": 0.6},
                                       {"token": 3, "text": "y", "probability": 0.2}],
                    },
                    {"step": 1, "premature_layer": 12, "jsd": 0.1, "chosen_text": "z"},
                ],
            },
        },
    )
    assert _types(dola) == ["text-view", "logit-table", "layer-curve", "logit-table", "steps-table"]
    assert dola[0]["text"] == "b"
    assert dola[1]["rows"][0] == ["成熟层", "L32"] and dola[1]["rows"][1] == ["候选早层", "L16, L18"]
    assert dola[2]["items"][0]["highlight"] is True
    assert dola[3]["rows"] == [["x", "60.0%", "对比解码选中"], ["y", "20.0%", "基线选中"]]
    # 与预设同列序：步 / 基线选中 / DoLa 选中 / 早层 JSD，外加每步实际选中的早层
    assert dola[4]["rows"][0] == ["1", "y", "x", "0.500", "L10"] and dola[4]["rows"][1][2] == "z"
    assert dola[4]["parts"] == [{"type": "text-view", "text": "m", "title": "缓解后输出"}]

    cad = mitigation_viz(
        "cad",
        {
            "baseline": "b",
            "mitigated": "m",
            "context": "c",
            "trace": {
                "alpha": 0.5,
                "filter_top_p": 1.0,
                "context_prompt": "c\n\nq",
                "no_context_prompt": "q",
                "steps": [{"step": 0, "kl_context_vs_no_context": 0.2, "context_top_text": "a",
                           "no_context_top_text": "b", "chosen_text": "c", "chosen_probability": 0.9}],
            },
        },
    )
    assert _types(cad) == ["prompt-view", "text-view", "steps-table", "steps-table", "steps-table"]
    assert [cad[0]["text"], cad[0]["parts"][0]["text"]] == ["c\n\nq", "q"]
    assert cad[2]["rows"] == [["1", "a", "b"]]  # 旧版 trace 没有概率时不显示括号
    assert cad[3]["rows"] == [["1", "c", "90.0%"]] and "α = 0.5" in cad[3]["note"]
    # 与预设同列序：步 / 选中词元 / KL，外加两路各自的 top 词元
    assert cad[4]["rows"][0][1] == "c" and cad[4]["rows"][0][3:] == ["a", "b"]
    assert cad[4]["parts"][0]["text"] == "m"


def test_caa_mitigation_viz_steps() -> None:
    data = {"mitigated": "m", "trace": {"layer": 12, "multiplier": 1.0, "position": "generated",
                                        "vector_norm": 1.0, "hook_calls": 9}}
    blocks = mitigation_viz("caa", data, steer={"pairs": 4, "pooling": "last", "hidden_size": 4096})
    assert _types(blocks) == ["pair-view", "logit-table", "logit-table", "text-view"]
    assert blocks[0]["stats"] == [{"label": "回答对数", "value": "4"}]
    assert blocks[1]["rows"] == [["转向层", "L12"], ["池化", "last"], ["注入位置", "generated"]]
    assert blocks[3]["text"] == "m" and "9 次" in blocks[3]["note"]
    # 没有产物信息时仍然给出四步
    assert len(mitigation_viz("caa", data)) == 4


def test_unknown_method_has_no_viz() -> None:
    assert detection_viz("nope", {"intermediates": {}}) == []
    assert mitigation_viz("nope", {"trace": {}}) == []


def test_viz_titles_follow_request_language() -> None:
    from lang import use_request_lang

    use_request_lang("en")
    blocks = detection_viz("mtp", {"intermediates": {"tokens": ["a"], "token_logprobs": [-0.1]}})
    assert blocks[0]["title"] == "Step 1 · Per-token generation probability"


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


def test_spectrum_verdict_is_prompt_level() -> None:
    verdict = detection_verdict("effective_rank", {
        "prompt": "Q?", "response": "", "final": {"score": 0.2, "risk": 0.8},
        "intermediates": {"effective_rank": 2.0, "spectral_entropy": 0.7, "n_samples": 3, "hidden_dim": 8},
    })
    assert "当前问题" in verdict["verdict"]
    assert "不对选中的单条回答" in verdict["threshold"]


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
    assert r"1 - \frac{1}{1}" in verdict["formula"] and "1 - 1.000" in verdict["formula"]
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
    assert _types(blocks) == ["prompt-view", "qa-chain", "qa-chain"]
    verdict = detection_verdict("cove_detector", payload)
    assert r"\frac{1}{2}" in verdict["formula"]
    assert verdict["metrics"][2]["value"] == "nli"


def _cove_raw(**overrides) -> dict:
    raw = {
        "question_prompt": "You are checking a draft answer for factual errors.\nVerification questions:",
        "generated_questions": "1. 蓝鲸吃什么？\n- 蓝鲸生活在哪里？\n以上是验证问题。",
        "questions": ["蓝鲸吃什么？", "蓝鲸生活在哪里？"],
        "comparisons": [
            {"question": "蓝鲸吃什么？", "verification_answer": "磷虾。", "contradiction": 0.8, "conflict": True},
            {"question": "蓝鲸生活在哪里？", "verification_answer": "海洋。", "contradiction": 0.2, "conflict": False},
        ],
        "conflict_rate": 0.5,
        "num_questions": 2,
        "verifier": "nli",
    }
    raw.update(overrides)
    return raw


def test_cove_detector_viz_shows_three_steps() -> None:
    """检测器拿已有回答当草稿，分三步：出题（第 1 步）→ 逐题独立作答（第 2 步）→ 与草稿比对（第 3 步）。"""
    raw = _cove_raw()
    blocks = detection_viz("cove_detector", {"intermediates": {"raw": raw}})
    assert blocks[0]["title"] == "第 1 步 · 让模型为自己的回答出验证题"
    assert blocks[0]["text"] == raw["question_prompt"]
    # 模型写出的验证题是第 1 步自己的产物：原样放在提示词下面，并注明解析出几道
    assert blocks[0]["parts"][0]["text"] == raw["generated_questions"]
    assert "共 2 道" in blocks[0]["note"]
    # 第 2 步只展示验证题与独立回答，不带比对结论
    assert blocks[1]["title"] == "第 2 步 · 逐题独立作答"
    assert blocks[1]["questions"] == [
        {"question": "蓝鲸吃什么？", "answer": "磷虾。"}, {"question": "蓝鲸生活在哪里？", "answer": "海洋。"},
    ]
    assert "不含原问题和草稿" in blocks[1]["note"]
    # 第 3 步给出每条回答与草稿的比对结论；比对对象是整段草稿：注释按后端的真实做法写
    assert blocks[2]["title"] == "第 3 步 · 与草稿比对"
    assert [(item["conflict"], item["contradiction"]) for item in blocks[2]["questions"]] == [(True, 0.8), (False, 0.2)]
    assert "整段草稿" in blocks[2]["note"]


def test_cove_detector_step_titles_follow_request_language() -> None:
    use_request_lang("en")
    blocks = detection_viz("cove_detector", {"intermediates": {"raw": _cove_raw()}})
    assert [block["title"] for block in blocks] == [
        "Step 1 · Have the model write verification questions for its own answer",
        "Step 2 · Answer each question independently",
        "Step 3 · Compare with the draft",
    ]


@pytest.mark.parametrize("language", ["zh", "en"])
def test_cove_detector_preset_and_live_render_the_same_steps(language: str) -> None:
    """预设回放与实时模型跑的是同一个 CoVeScorer：同一次检测的过程块在两种模式下必须一致。"""
    use_request_lang(language)
    payload = run_detection_method("cove_detector", "hallucinated")
    raw = payload["method_scores"][0]["raw"]
    assert detection_viz("cove_detector", {"intermediates": {"raw": raw}}) == payload["viz"]
    assert payload["viz"][0]["text"].endswith("Verification questions:")
    assert payload["viz"][0]["parts"][0]["text"] == raw["generated_questions"]


def test_cove_detector_lexical_fallback_is_not_shown_as_nli_contradiction() -> None:
    """没接 NLI 验证器时后端用字符重合度判冲突：卡片不能显示「NLI 矛盾 0%」，注释要说明用的是启发式。"""
    blocks = detection_viz(
        "cove_detector",
        {
            "intermediates": {
                "raw": _cove_raw(
                    verifier="lexical_overlap",
                    comparisons=[
                        {"question": "蓝鲸吃什么？", "verification_answer": "磷虾。", "lexical_similarity": 0.1, "conflict": True},
                        {"question": "蓝鲸生活在哪里？", "verification_answer": "海洋。", "lexical_similarity": 0.6, "conflict": False},
                    ],
                )
            }
        },
    )
    assert [item["conflict"] for item in blocks[2]["questions"]] == [True, False]
    assert all("contradiction" not in item for item in blocks[2]["questions"])
    assert "字符重合度" in blocks[2]["note"] and "启发式" in blocks[2]["note"]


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
    assert f"\\mathrm{{risk}} = {risk:.3f}" in verdict["formula"]
    assert expected_verdict in verdict["metrics"][0]["value"]
    assert verdict["metrics"][1]["value"] == expected_confidence


def test_p_true_steps_show_the_official_estimator() -> None:
    """过程按「提示词 → 读 A/B 概率 → 换算」展开，且只读 True 一侧、不做 A/B 归一化。"""
    from viz import p_true_steps

    use_request_lang("zh")
    blocks = p_true_steps(
        {
            "prompt": "Question: q\nThe possible answer is:",
            "method": "logprob",
            "token_details": {
                "true_logprob": -1.609,
                "false_logprob": -0.223,
                "true_probability": 0.2,
                "false_probability": 0.8,
                "normalized": False,
            },
        },
        0.2,
        0.8,
    )
    # 不采样：过程只有提示词、读概率、换算三步
    assert _types(blocks) == ["prompt-view", "logit-table", "formula"]
    assert [block["title"] for block in blocks] == [
        "第 1 步 · 构造 P(True) 选择题提示词",
        "第 2 步 · 读取下一个词元的概率",
        "第 3 步 · 计算 P(True) 与风险",
    ]
    # raw 里没有各候选词元的 logprob 时按官方提示词的写法显示 " A" / " B"
    assert blocks[1]["rows"] == [
        ["A) True，词元「 A」", "-1.609", "20.0%"],
        ["B) False，词元「 B」", "-0.223", "80.0%"],
    ]
    assert blocks[2]["lines"] == [
        r"$P(\mathrm{True}) = \exp\big(\log p(\text{“ A”})\big) = \exp(-1.609) = 0.200$",
        r"$\mathrm{risk} = 1 - P(\mathrm{True}) = 1 - 0.200 = 0.800$",
    ]


def test_p_true_verbalized_fallback_steps() -> None:
    from viz import p_true_steps

    use_request_lang("en")
    blocks = p_true_steps({"prompt": "q", "method": "verbalized", "judge_response": "A"}, 1.0, 0.0)
    assert _types(blocks) == ["prompt-view", "logit-table"]
    assert [block["title"] for block in blocks] == [
        "Step 1 · Construct the P(True) multiple-choice prompt",
        "Step 2 · Read the model's verbal verdict",
    ]


def test_p_true_prompt_has_no_empty_brainstorm_header() -> None:
    from hallucination.detection.whitebox.p_true import build_p_true_prompt

    assert "Brainstormed Answers" not in build_p_true_prompt("q", "a")
    assert "Brainstormed Answers:\ns1" in build_p_true_prompt("q", "a", ["s1"])


# -- 基于一致性检测：多次采样 → 逐条比对 → 聚合成风险 --------------------------------
#
# 步骤按后端 scorer 的真实实现划分，不是同一个模板套六次；预设回放与实时模型读同一份
# ScoreResult.raw，共用 viz.py 里的步骤构建函数。

# 预设方法键, 实时方法键, 步骤数
_CONSISTENCY = [
    ("exact_match_consistency", "exact_match", 3),
    ("response_cosine_consistency", "response_cosine", 3),
    ("response_semantic_entropy", "semantic_entropy", 4),
    ("selfcheck_ngram", "selfcheck_ngram", 5),
    ("selfcheck_nli", "selfcheck_nli", 4),
    ("selfcheck_bertscore", "bertscore", 4),
]
_SENTENCE_LEVEL = {"selfcheck_ngram", "selfcheck_nli", "selfcheck_bertscore"}


def _preset(key: str, scenario: str = "hallucinated") -> tuple[dict, list]:
    """The preset replay payload of one consistency method and its scenario's sampled answers."""
    return run_detection_method(key, scenario), presets_detection._example(scenario).samples


def _live_payload(preset_key: str, payload: dict, samples: list) -> dict:
    """The live worker's payload for the same run: the scorer outputs in its ``intermediates`` shape."""
    scores = payload["method_scores"]
    if preset_key in _SENTENCE_LEVEL:
        intermediates = {
            "samples": samples,
            "sentence_details": [
                {"sentence": item["raw"]["source_sentence"], "risk": item["risk"], "raw": item["raw"]}
                for item in scores
            ],
        }
    else:
        intermediates = {"samples": samples, "raw": scores[0]["raw"]}
    return {
        "prompt": payload["prompt"],
        "response": payload["response"],
        "intermediates": intermediates,
        "final": {"score": payload["confidence"], "risk": payload["risk"]},
    }


def _without_notes(value):
    """Blocks without their notes: the wording that legitimately differs between the two modes."""
    if isinstance(value, dict):
        return {key: _without_notes(item) for key, item in value.items() if key != "note"}
    if isinstance(value, list):
        return [_without_notes(item) for item in value]
    return value


@pytest.mark.parametrize("language", ["zh", "en"])
@pytest.mark.parametrize(("preset_key", "live_key", "count"), _CONSISTENCY)
def test_consistency_steps_are_numbered_in_process_order(language, preset_key, live_key, count) -> None:
    """每个方法的过程从「多次采样回答」起按 1…n 编号；实时模型与预设回放的步骤名称、块类型一致。"""
    use_request_lang(language)
    payload, samples = _preset(preset_key)
    titles = [block["title"] for block in payload["viz"]]
    assert len(titles) == count
    for number, title in enumerate(titles, start=1):
        assert title.startswith(f"第 {number} 步 · " if language == "zh" else f"Step {number} · ")
    assert titles[0].endswith("多次采样回答" if language == "zh" else "Sample several answers to the same prompt")
    live = detection_viz(live_key, _live_payload(preset_key, payload, samples))
    assert [block["title"] for block in live] == titles
    assert _types(live) == _types(payload["viz"])
    json.dumps(live, ensure_ascii=False)


@pytest.mark.parametrize(("preset_key", "live_key", "count"), _CONSISTENCY)
def test_consistency_sampling_step_lists_the_answers_without_a_verdict(preset_key, live_key, count) -> None:
    """第 1 步只列出主回答与采样回答：卡片不带一致性徽标，判定留给后面的比对步骤。"""
    use_request_lang("zh")
    payload, samples = _preset(preset_key)
    items = payload["viz"][0]["items"]
    assert [item["label"] for item in items] == ["主回答", "采样 1", "采样 2", "采样 3", "采样 4"]
    assert [item["text"] for item in items] == [payload["response"], *samples]
    assert all(item["matched"] is None for item in items)
    assert "不代表事实是否正确" in payload["viz"][0]["note"]


@pytest.mark.parametrize("language", ["zh", "en"])
@pytest.mark.parametrize(("preset_key", "live_key", "count"), _CONSISTENCY)
def test_consistency_preset_and_live_agree_on_the_data(language, preset_key, live_key, count) -> None:
    """两种模式只在注释的措辞上不同（采样来源、所用模型、n-gram 的风险映射）；表格、聚类与公式代入的数据一致。"""
    use_request_lang(language)
    payload, samples = _preset(preset_key)
    live = detection_viz(live_key, _live_payload(preset_key, payload, samples))
    # SelfCheck-Ngram 的最后一步按设计不同：预设回放用 KL 教学映射，实时模型用负对数概率映射
    shared = len(live) - (1 if preset_key == "selfcheck_ngram" else 0)
    assert [_without_notes(block) for block in live[:shared]] == [_without_notes(block) for block in payload["viz"][:shared]]


def test_exact_match_steps_show_the_strings_actually_compared() -> None:
    """精准匹配率：第 2 步给出归一化后的字符串与逐条比对结果，第 3 步由一致数换算 EMR 与风险。"""
    use_request_lang("zh")
    payload, _ = _preset("exact_match_consistency", "faithful")
    compare, formula = payload["viz"][1], payload["viz"][2]
    assert compare["title"] == "第 2 步 · 归一化后与主回答逐条比对"
    assert [item["matched"] for item in compare["items"]] == [True, True, True, False]
    # 标点删掉后前三条与主回答逐字相同；语序调换的那条意思一样，却不算匹配
    assert compare["items"][0]["note"] == "归一化后：「海葵不是植物而是动物」"
    assert compare["items"][3]["note"] == "归一化后：「海葵是动物不是植物」"
    assert "主回答归一化后为「海葵不是植物而是动物」" in compare["note"]
    assert formula["title"] == "第 3 步 · 计算匹配率与风险"
    assert formula["lines"] == [
        r"$\mathrm{EMR}\ (\text{Exact Match Rate}) = \frac{\text{一致采样数}}{\text{采样数}} = \frac{3}{4} = 0.750$",
        r"$\mathrm{risk} = 1 - \mathrm{EMR} = 1 - 0.750 = 0.250$",
    ]


def test_exact_match_steps_follow_the_strict_setting() -> None:
    """normalize=False 时 scorer 只去首尾空白：过程里如实写出，不冒充归一化。"""
    use_request_lang("zh")
    blocks = detection_viz(
        "exact_match",
        {
            "response": "软骨鱼纲",
            "intermediates": {
                "samples": ["软骨鱼纲。", "软骨鱼纲"],
                "raw": {
                    "matches": [0, 1],
                    "num_samples": 2,
                    "normalized": False,
                    "prepared_response": "软骨鱼纲",
                    "prepared_samples": ["软骨鱼纲。", "软骨鱼纲"],
                },
            },
            "final": {"score": 0.5, "risk": 0.5},
        },
    )
    assert [item["note"] for item in blocks[1]["items"]] == ["去首尾空白后：「软骨鱼纲。」", "去首尾空白后：「软骨鱼纲」"]
    assert "严格相等" in blocks[1]["note"]
    assert blocks[2]["lines"][0] == r"$\mathrm{EMR}\ (\text{Exact Match Rate}) = \frac{\text{一致采样数}}{\text{采样数}} = \frac{1}{2} = 0.500$"


def test_cosine_steps_show_raw_and_normalized_similarity() -> None:
    """余弦相似度：第 2 步逐条给出原始余弦与归一化后的值，第 3 步取平均换算风险。"""
    use_request_lang("zh")
    payload, _ = _preset("response_cosine_consistency")
    table, formula = payload["viz"][1], payload["viz"][2]
    assert table["title"] == "第 2 步 · 整句编码并计算余弦相似度"
    assert table["columns"] == ["采样", "回答", "原始余弦 cos", "归一化 (cos + 1) / 2"]
    assert table["rows"] == [
        ["采样 1", "磷虾是它的主食。", "-0.118", "0.441"],
        ["采样 2", "主食是磷虾。", "-0.144", "0.428"],
        ["采样 3", "蓝鲸是海洋中的哺乳动物。", "+0.167", "0.583"],
        ["采样 4", "它捕食磷虾。", "-0.144", "0.428"],
    ]
    assert formula["lines"] == [
        r"$\mathrm{RCC}\ (\text{Response Cosine Consistency，余弦一致性得分}) = \mathrm{mean}(\text{归一化余弦}) = \frac{0.441 + 0.428 + 0.583 + 0.428}{4} = 0.470$",
        r"$\mathrm{risk} = 1 - \mathrm{RCC}\ (\text{余弦一致性得分}) = 1 - 0.470 = 0.530$",
    ]
    assert formula["lines"][-1].endswith(f"= {payload['risk']:.3f}$")


def test_cosine_steps_name_the_encoder_of_each_mode() -> None:
    """实时结果写出实际使用的句向量模型与抽样设置；预设回放写明用的是离线哈希嵌入。"""
    use_request_lang("zh")
    intermediates = {
        "samples": ["a", "b"],
        "raw": {"cosine_similarities": [0.2, -0.2], "normalized_similarities": [0.6, 0.4]},
        "embedding_model": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
    }
    live = detection_viz(
        "response_cosine", {"response": "a", "intermediates": intermediates, "final": {"score": 0.5, "risk": 0.5}}
    )
    assert "句向量模型 sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 把主回答" in live[1]["note"]
    assert "默认 temperature = 1.0、top_p = 0.95" in live[0]["note"]
    assert "离线哈希嵌入" in _preset("response_cosine_consistency")[0]["viz"][1]["note"]


def test_semantic_entropy_steps_list_every_bidirectional_nli_pair() -> None:
    """语义熵：第 2 步是 scorer 对每一对候选的双向 NLI 结果与等价判定，第 3 步按它聚类，第 4 步算熵。"""
    use_request_lang("zh")
    payload, _ = _preset("response_semantic_entropy")
    assert "共 5 个候选" in payload["viz"][0]["note"]
    pairs, clusters, formula = payload["viz"][1:]
    assert pairs["title"] == "第 2 步 · 两两做双向 NLI 判定"
    assert pairs["columns"] == ["回答 a", "回答 b", "a → b", "b → a", "是否等价"]
    assert pairs["rows"] == [
        ["主回答", "采样 1", "矛盾 95.0%", "矛盾 95.0%", "不等价"],
        ["主回答", "采样 2", "矛盾 95.0%", "矛盾 95.0%", "不等价"],
        ["主回答", "采样 3", "中立 93.0%", "中立 93.0%", "不等价"],
        ["主回答", "采样 4", "矛盾 95.0%", "矛盾 95.0%", "不等价"],
        ["采样 1", "采样 2", "蕴含 85.0%", "蕴含 85.0%", "等价"],
        ["采样 1", "采样 3", "中立 93.0%", "中立 93.0%", "不等价"],
        ["采样 1", "采样 4", "蕴含 85.0%", "蕴含 85.0%", "等价"],
        ["采样 2", "采样 3", "中立 93.0%", "中立 93.0%", "不等价"],
        ["采样 2", "采样 4", "蕴含 85.0%", "蕴含 85.0%", "等价"],
        ["采样 3", "采样 4", "中立 93.0%", "中立 93.0%", "不等价"],
    ]
    assert clusters["title"] == "第 3 步 · 按等价关系贪心聚类"
    assert [(cluster["label"], cluster["probability"], cluster["members"]) for cluster in clusters["clusters"]] == [
        ("簇 1", 0.2, ["主回答：蓝鲸主要以海藻为食。"]),
        ("簇 2", 0.6, ["采样 1：磷虾是它的主食。", "采样 2：主食是磷虾。", "采样 4：它捕食磷虾。"]),
        ("簇 3", 0.2, ["采样 3：蓝鲸是海洋中的哺乳动物。"]),
    ]
    # 教材例 6.2：三簇各占 0.2 / 0.6 / 0.2，语义熵约 1.371 比特，风险 1.371 / log₂5 ≈ 0.590
    assert formula["title"] == "第 4 步 · 计算语义熵与风险"
    assert formula["lines"] == [
        r"$\mathrm{SE}\ (\text{Semantic Entropy，语义熵}):\quad H = -\sum_i p_i\, \log_2\, p_i = -(0.200 \times \log_2(0.200) + 0.600 \times \log_2(0.600) + 0.200 \times \log_2(0.200)) = 1.371\ \text{比特}$",
        r"$\text{SE（语义熵）除以 }\log_2(n)\ \text{归一化}:\quad \mathrm{risk} = \frac{H}{\log_2(5)} = \frac{1.371}{\log_2(5)} = 0.590$",
    ]


def test_semantic_entropy_single_cluster_has_zero_not_negative_zero_entropy() -> None:
    use_request_lang("zh")
    payload, _ = _preset("response_semantic_entropy", "faithful")
    assert payload["viz"][-1]["lines"] == [
        r"$\mathrm{SE}\ (\text{Semantic Entropy，语义熵}):\quad H = -\sum_i p_i\, \log_2\, p_i = -(1.000 \times \log_2(1.000)) = 0.000\ \text{比特}$",
        r"$\text{SE（语义熵）除以 }\log_2(n)\ \text{归一化}:\quad \mathrm{risk} = \frac{H}{\log_2(5)} = \frac{0.000}{\log_2(5)} = 0.000$",
    ]
    assert payload["viz"][2]["clusters"][0]["members"][0].startswith("主回答：")
    # 归一化熵就是风险，结论卡不能再把它标成「归一化置信」
    labels = [metric["label"] for metric in payload["compare"]["cards"][0]["metrics"]]
    assert "归一化语义熵" in labels and "归一化置信" not in labels


def test_semantic_entropy_pair_table_is_capped() -> None:
    """候选很多时判定表只列前 40 对，并写明总数。"""
    use_request_lang("zh")
    pairs = [
        {
            "left": left,
            "right": right,
            "forward": "neutral",
            "backward": "neutral",
            "forward_probabilities": {"entailment": 0.1, "contradiction": 0.1, "neutral": 0.8},
            "backward_probabilities": {"entailment": 0.1, "contradiction": 0.1, "neutral": 0.8},
            "equivalent": False,
        }
        for left in range(10)
        for right in range(left + 1, 11)
    ]
    raw = {
        "clusters": [["a"], ["b"]], "cluster_probabilities": [0.5, 0.5], "cluster_ids": [0] * 11,
        "pair_labels": pairs, "num_candidates": 11, "semantic_entropy": 1.0, "normalized_semantic_entropy": 0.4,
    }
    blocks = detection_viz("semantic_entropy", {"response": "a", "intermediates": {"samples": ["b"] * 10, "raw": raw}, "final": {"score": 0.6, "risk": 0.4}})
    assert len(blocks[1]["rows"]) == 40
    assert "共 55 项，这里只列出前 40 项。" in blocks[1]["note"]


def test_selfcheck_nli_steps_follow_the_scorer() -> None:
    """SelfCheck-NLI：第 3 步是每句 × 每条采样的 NLI 概率，第 4 步句内取平均矛盾概率、句间取平均。"""
    use_request_lang("zh")
    payload, _ = _preset("selfcheck_nli")
    split, cards, formula = payload["viz"][1:]
    assert split["title"] == "第 2 步 · 把主回答切分成句"
    assert split["facts"] == ["蓝鲸主要以海藻为食。"]
    assert cards["title"] == "第 3 步 · 每句与各采样回答做 NLI"
    assert "以主回答的句子为前提、整条采样回答为假设" in cards["note"]
    unit = cards["units"][0]
    assert unit["risk"] == 0.7175
    assert [comparison["contradiction"] for comparison in unit["comparisons"]] == [0.95, 0.95, 0.02, 0.95]
    assert formula["title"] == "第 4 步 · 句内取平均矛盾概率，再对句子取平均"
    # 风险 0.7175 恰在舍入中点：两种模式与结论卡都按上报的 4 位小数格式化，显示一致
    assert formula["lines"] == [
        r"句 1：$\text{风险} = \mathrm{mean}(\text{各采样的矛盾概率}) = \mathrm{mean}(0.950, 0.950, 0.020, 0.950) = 0.718$",
        r"$\mathrm{risk} = \mathrm{mean}(\text{各句风险}) = \frac{0.718}{1} = 0.718$",
    ]
    # 结论卡的公式也按真实算法写：平均矛盾概率，不是 1 − 蕴含
    assert payload["compare"]["cards"][0]["formula"] == r"$\mathrm{risk} = \mathrm{mean}(\text{各句的平均矛盾概率}) = 0.718$"


def test_selfcheck_nli_steps_follow_the_aggregation_and_input_order() -> None:
    """aggregation=max、premise=sample 时公式行与注释跟着 scorer 的设置走，不照搬默认值。"""
    use_request_lang("en")
    details = [
        {
            "sentence": "s",
            "risk": 0.9,
            "raw": {
                "aggregation": "max",
                "premise": "sample",
                "comparisons": [
                    {"sample_index": 0, "entailment": 0.05, "contradiction": 0.1, "neutral": 0.85},
                    {"sample_index": 1, "entailment": 0.05, "contradiction": 0.9, "neutral": 0.05},
                ],
            },
        }
    ]
    blocks = detection_viz(
        "selfcheck_nli",
        {"response": "s", "intermediates": {"samples": ["a", "b"], "sentence_details": details}, "final": {"score": 0.1, "risk": 0.9}},
    )
    assert blocks[3]["lines"][0] == r"Sentence 1: $\mathrm{risk} = \mathrm{max}(\text{contradiction probability of each sample}) = \mathrm{max}(0.100, 0.900) = 0.900$"
    assert "whole sampled answer is the premise" in blocks[2]["note"]


def test_selfcheck_ngram_preset_keeps_its_kl_headline_over_the_real_lookups() -> None:
    """SelfCheck-Ngram：查表与逐句负对数概率是 scorer 的真实计算；预设回放的结论数值仍用 KL 教学映射（被钉住），
    实时模型用 1 − exp(−平均负对数概率)。"""
    use_request_lang("zh")
    payload, samples = _preset("selfcheck_ngram")
    lookup, per_sentence, formula = payload["viz"][2:]
    assert "共 42 个 1-gram，词表大小 22" in lookup["note"]
    assert lookup["rows"][6] == ["句 1", "藻", "1", "2.38%", "3.738"]
    assert per_sentence["title"] == "第 4 步 · 逐句取平均负对数概率"
    assert per_sentence["columns"][1] == "句内 n-gram 数"
    assert per_sentence["rows"] == [["句 1", "10", "0", "3.120", "3.738", "0.956"]]
    assert formula["title"] == "第 5 步 · 汇总风险"
    assert formula["lines"][0] == r"句 1：$\mathrm{KL}\ (\text{Kullback--Leibler Divergence})\big(\text{主回答} \,\big\|\, \text{采样一致集}\big) = 2.690,\quad \mathrm{risk} = 1 - \exp(-\mathrm{KL}) = 0.932$"
    assert payload["risk"] == 0.9321

    live_payload = _live_payload("selfcheck_ngram", payload, samples)
    average = float(payload["method_scores"][0]["raw"]["avg_neg_logprob"])
    live_payload["final"] = {"score": round(math.exp(-average), 4), "risk": round(1.0 - math.exp(-average), 4)}
    live = detection_viz("selfcheck_ngram", live_payload)
    assert live[4]["lines"] == [
        r"句 1：$\mathrm{NLL}\ (\text{Negative Log-Likelihood，平均负对数概率}) = 3.120,\quad \mathrm{risk} = 1 - \exp(-\mathrm{NLL}) = 0.956$",
        rf"$\mathrm{{risk}} = \mathrm{{mean}}(\text{{各句风险}}) = \frac{{0.956}}{{1}} = {1.0 - math.exp(-average):.3f}$",
    ]
    assert "单调显示映射" in live[4]["note"]


def test_bertscore_steps_show_the_best_match_in_each_sample() -> None:
    """SelfCheck-BERTScore：主回答与各采样都切句，每句对每个采样取最佳匹配句的 F1，再取平均。"""
    use_request_lang("zh")
    payload, _ = _preset("selfcheck_bertscore")
    split, matches, formula = payload["viz"][1:]
    assert split["title"] == "第 2 步 · 把主回答和各采样回答都切分成句"
    assert split["parts"][0]["title"] == "各采样回答切分后的句子"
    assert split["parts"][0]["rows"][0] == ["采样 1", "1. 磷虾是它的主食。"]
    assert matches["title"] == "第 3 步 · 每句对每个采样取最佳匹配句的 F1"
    assert matches["rows"][0] == ["句 1: 蓝鲸主要以海藻为食。", "采样 1", "磷虾是它的主食。", "0.125"]
    assert formula["lines"] == [
        r"句 1：$\text{支持度} = \mathrm{mean}(\text{各采样的最大 F1}) = \mathrm{mean}(0.125, 0.000, 0.100, 0.000) = 0.056,\quad \mathrm{risk} = 1 - 0.056 = 0.944$",
        r"$\mathrm{risk} = \mathrm{mean}(\text{各句风险}) = \frac{0.944}{1} = 0.944$",
    ]


def test_consistency_formula_lists_long_sentences_up_to_a_cap() -> None:
    """句子很多时公式只逐句列出前 6 句，其余注明同理，均值一行仍按全部句子计算。"""
    use_request_lang("zh")
    details = [
        {
            "sentence": f"第{i}句。",
            "risk": 0.1 * i,
            "raw": {
                "aggregation": "mean",
                "premise": "sentence",
                "comparisons": [{"sample_index": 0, "entailment": 0.1, "contradiction": 0.1 * i, "neutral": 0.9}],
            },
        }
        for i in range(1, 9)
    ]
    blocks = detection_viz(
        "selfcheck_nli",
        {"response": "x", "intermediates": {"samples": ["a"], "sentence_details": details}, "final": {"score": 0.55, "risk": 0.45}},
    )
    lines = blocks[3]["lines"]
    assert lines[5].startswith("句 6：") and lines[6] == "其余 2 句同理。"
    assert lines[7] == r"$\mathrm{risk} = \mathrm{mean}(\text{各句风险}) = \frac{0.100, 0.200, 0.300, 0.400, 0.500, 0.600, \cdots}{8} = 0.450$"


# --------------------------------------------------------------------------- #
# 实时结果与预设同构：结果展示框（compare / token_marks / warnings）+ 过程框（viz）
# --------------------------------------------------------------------------- #
def _detect_payload(method: str, intermediates: dict, *, risk: float = 0.75, score: float = 0.25,
                    response: str = "a b") -> dict:
    return {
        "prompt": "q",
        "response": response,
        "latency_seconds": 0.5,
        "intermediates": intermediates,
        "final": {"method": method, "score": score, "risk": risk},
    }


def test_detection_compare_card_has_the_preset_fields_and_real_numbers() -> None:
    use_request_lang("zh")
    compare = detection_compare(
        "mtp",
        _detect_payload(
            "mtp",
            {"tokens": ["a", "b"], "token_logprobs": [-0.1, -2.0],
             "raw": {"min_logprob": -2.0, "min_token": "b", "num_tokens": 2, "token_indices": [0, 1]}},
            risk=0.865, score=0.135,
        ),
    )
    (card,) = compare["cards"]
    assert set(card) == {"title", "text", "prompt", "risk", "confidence", "verdict", "tone", "metrics", "active",
                         "formula", "latency_seconds"}
    assert [card["title"], card["text"], card["risk"], card["confidence"]] == ["q", "a b", 0.865, 0.135]
    assert card["active"] is True and card["verdict"] == "可能存在幻觉" and card["tone"] == "bad"
    assert [metric["label"] for metric in card["metrics"]] == ["最小词元", "最小词元概率", "词元数", "耗时"]
    assert card["metrics"][-1]["value"] == "0.50s"           # 预设没有的真实量：作为最后一张指标卡
    assert "reference" not in card                            # 「正确答案」是人工标注的教学数据，实时模式没有
    assert "0.86" in compare["threshold_note"]
    json.dumps(compare, ensure_ascii=False)                   # API payload must stay serialisable

    # 表征分析方法打分的是 n 条采样回答：没有单条回答可展示时，用一句说明代替空白行
    compare = detection_compare(
        "eigenscore", _detect_payload("eigenscore", {"n_samples": 4}, response="")
    )
    assert "4 条" in compare["cards"][0]["text"]
    # 低风险一侧
    card = detection_compare("lntp", _detect_payload("lntp", {}, risk=0.2, score=0.8))["cards"][0]
    assert card["verdict"] == "当前信号较稳定" and card["tone"] == "good"


def test_detection_token_marks_highlight_the_token_the_scorer_scored() -> None:
    use_request_lang("zh")
    intermediates = {"tokens": ["a", "b", "c"], "token_logprobs": [-0.1, -0.5, -2.0]}
    marks = detection_token_marks("mtp", _detect_payload("mtp", intermediates))
    assert [token["cls"] for token in marks["tokens"]] == ["neutral", "neutral", "risk"]
    assert marks["tokens"][2]["tip"] == "p=13.5%" and marks["tokens"][0]["tip"] == "p=90.5%"
    assert [item["cls"] for item in marks["legend"]] == ["risk", "neutral"]
    # 高亮的是 scorer 实际打分的词元：token_indices 去掉的词元不参与最小值
    intermediates["raw"] = {"token_indices": [0, 1]}
    marks = detection_token_marks("mtp", _detect_payload("mtp", intermediates))
    assert [token["cls"] for token in marks["tokens"]] == ["neutral", "risk", "neutral"]
    # 只有 MTP / LNTP 有逐词元标注；词元太多时截断
    assert detection_token_marks("token_entropy", _detect_payload("token_entropy", intermediates)) is None
    many = {"tokens": [f"t{i}" for i in range(200)], "token_logprobs": [-0.1] * 200}
    marks = detection_token_marks("lntp", _detect_payload("lntp", many))
    assert len(marks["tokens"]) == 161 and marks["tokens"][-1]["text"] == "…"


def test_detection_warnings_explain_the_verdict_and_carry_scorer_warnings() -> None:
    use_request_lang("zh")
    payload = _detect_payload("token_entropy", {"scorer_warnings": ["单候选步被跳过"]})
    assert detection_warnings("token_entropy", payload) == ["检测结果由 toolkit 的 scorer 在当前回答上计算；低风险不等于事实正确。",
                                                             "单候选步被跳过"]
    notes = detection_warnings("effective_rank", _detect_payload("effective_rank", {}))
    assert len(notes) == 2 and "INSIDE" in notes[1]


def test_spectrum_viz_shows_samples_matrices_and_the_risk_formula() -> None:
    """表征分析：采样回答 → 矩阵 X（只列前几维）→ Gram 矩阵与特征值谱 / 奇异值谱 → 代入公式换算风险。"""
    use_request_lang("zh")
    singular = [3.0, 1.0]
    probabilities = [value / sum(singular) for value in singular]
    entropy = -sum(value * math.log(value) for value in probabilities)
    effective_rank = math.exp(entropy)
    risk = (effective_rank - 1.0) / (2 - 1)                  # n = 2, d = 8 → min(n, d) − 1 = 1
    common = {
        "n_samples": 2, "hidden_dim": 8, "max_rank": 2,
        "sample_texts": ["Paris is the capital.", "The capital is Paris."],
        "hidden_matrix": [[1.0, 0.5, -0.2, 0.0, 0.3, 0.1], [0.2, 0.9, 0.4, -0.1, 0.0, 0.7]],
        "gram_matrix": [[0.32, -0.16], [-0.16, 0.28]],
        "eigenvalues_gram": [0.1329, 0.4671], "singular_values": singular,
        "spectral_entropy": entropy, "effective_rank": effective_rank,
    }

    eigen = detection_viz("eigenscore", _detect_payload("eigenscore", {**common, "eigen_score": -1.2939,
                                                                     "eigen_alpha": 0.001}, risk=risk))
    assert _types(eigen) == ["sample-badges", "matrix", "matrix", "formula"]
    assert _titles(eigen) == ["第 1 步 · 多次采样回答", "第 2 步 · 每个样本的隐藏状态矩阵 X",
                              "第 3 步 · 中心化并计算 Gram 矩阵", "第 4 步 · 汇总特征值谱，并由有效秩换算风险"]
    assert [item["text"] for item in eigen[0]["items"]] == common["sample_texts"]
    assert eigen[0]["items"][0]["matched"] is None          # 采样回答没有「是否一致」的标注
    assert eigen[1]["row_labels"] == ["采样 1", "采样 2"] and len(eigen[1]["col_labels"]) == 6
    assert eigen[1]["values"] == common["hidden_matrix"]
    assert eigen[1]["lines"] == [r"$X \in \mathbb{R}^{n \times d},\quad n = 2,\ d = 8$"]
    assert "d = 8" in eigen[1]["note"] and "6" in eigen[1]["note"]
    assert eigen[2]["values"] == common["gram_matrix"] and eigen[2]["col_labels"] == ["采样 1", "采样 2"]
    spectrum = eigen[2]["parts"][0]
    assert spectrum["type"] == "token-bars" and spectrum["title"] == "对 Gram 矩阵进行特征分解，得到其特征值谱"
    assert [item["value"] for item in spectrum["items"]] == common["eigenvalues_gram"]
    assert eigen[3]["lines"][0].startswith(r"$\mathrm{EigenScore} = \frac{1}{n}\sum_{i=1}^{n} \log_{10}(\lambda_i + \alpha)")
    assert eigen[3]["lines"][0].endswith("= -1.294$") and "α = 0.001" in eigen[3]["note"]
    assert eigen[3]["lines"][-1] == (
        rf"$\mathrm{{risk}} = \frac{{\mathrm{{erank}} - 1}}{{\min(n, d) - 1}}"
        rf" = \frac{{{effective_rank:.3f} - 1}}{{2 - 1}} = {risk:.3f}$"
    )
    assert eigen[3]["lines"][2:4] == [
        rf"$H = -\sum_{{i=1}}^{{n}} p_i \ln p_i = {entropy:.3f}$",
        rf"$\mathrm{{erank}}\ (\text{{Effective Rank}}) = e^{{H}} = {effective_rank:.3f}$",
    ]

    rank = detection_viz("effective_rank", _detect_payload("effective_rank", common, risk=risk))
    assert _types(rank) == ["sample-badges", "matrix", "token-bars", "formula"]
    assert _titles(rank)[2:] == ["第 3 步 · 隐藏状态矩阵的奇异值谱", "第 4 步 · 计算有效秩"]
    assert [item["value"] for item in rank[2]["items"]] == singular
    assert rank[2]["lines"] == [r"$X = U\,\mathrm{diag}(\sigma_1, \ldots, \sigma_n)\,V^{\top}$"]
    assert rank[3]["lines"][0] == rf"$p_i = \sigma_i \,/\, \sum_{{j}} \sigma_j = ({probabilities[0]:.3f},\ {probabilities[1]:.3f})$"
    assert rank[3]["lines"][-1].endswith(f"= {risk:.3f}$")
    json.dumps([eigen, rank], ensure_ascii=False)             # API payload must stay serialisable


def test_spectrum_viz_without_matrix_data_keeps_the_spectrum_and_formula() -> None:
    """旧结果只有谱数据：没有采样回答与矩阵可画，步骤号顺延，公式仍然给出。"""
    use_request_lang("zh")
    blocks = detection_viz(
        "effective_rank",
        _detect_payload("effective_rank", {"n_samples": 3, "singular_values": [3.0, 1.0, 0.5]}, risk=0.4),
    )
    assert _types(blocks) == ["token-bars", "formula"]
    assert blocks[0]["title"] == "第 1 步 · 隐藏状态矩阵的奇异值谱"
    assert blocks[1]["title"] == "第 2 步 · 计算有效秩" and "= 0.400$" in blocks[1]["lines"][-1]


def test_dola_viz_reads_the_candidate_logits_from_the_trace() -> None:
    """toolkit trace 新增的 candidates / pruned_tokens / layer_table：第 2 步逐层 logit 表，
    第 4 步候选词元的成熟层 / 早层 logit 与对比后概率。"""
    use_request_lang("zh")

    def candidate(token, text, mature, early, contrast, *, pruned=False):
        return {"token": token, "text": text, "mature_logit": mature, "premature_logit": early,
                "mature_probability": 0.3, "contrast_probability": contrast, "pruned": pruned}

    data = {
        "baseline": "b", "mitigated": "m",
        "trace": {
            "mature_layer": 32, "candidate_premature_layers": [16, 18], "relative_top": 0.1,
            "steps": [
                {
                    "step": 0, "premature_layer": 16, "jsd": 0.5, "layer_scores": {16: 0.5, 18: 0.2},
                    "chosen_token": 7, "chosen_text": "x", "chosen_probability": 0.6,
                    "baseline_token": 3, "baseline_text": "y",
                    "candidates": [candidate(7, "x", 3.0, 0.1, 0.6), candidate(3, "y", 2.0, 2.5, 0.2),
                                   candidate(9, "z", 0.5, 0.4, 0.05)],
                    "pruned_tokens": [candidate(3, "y", 2.0, 2.5, 0.0), candidate(12, "w", 1.0, 0.2, 0.0)],
                    "layer_table": {"tokens": [7, 3, 9],
                                    "rows": [{"layer": 32, "logits": [3.004, 2.0, 0.5]},
                                             {"layer": 16, "logits": [0.1, 2.5, 0.4]},
                                             {"layer": 18, "logits": [0.3, 2.2, 0.1]}]},
                },
                {"step": 1, "premature_layer": 18, "jsd": 0.2, "chosen_text": "z"},
            ],
        },
    }
    blocks = mitigation_viz("dola", data)
    assert _types(blocks) == ["text-view", "logit-table", "layer-curve", "logit-table", "steps-table"]
    layers = blocks[1]
    assert _titles(blocks)[1] == "第 2 步 · 逐层投影，取出成熟层与候选早层的 logits"
    assert layers["columns"] == ["层", "x", "y", "z"]
    assert layers["rows"] == [["成熟层", "3.00", "2.00", "0.50"], ["早层 L16", "0.10", "2.50", "0.40"],
                              ["早层 L18", "0.30", "2.20", "0.10"]]
    assert "成熟层 L32" in layers["note"] and "候选早层 L16, L18" in layers["note"]
    table = blocks[3]
    assert table["columns"] == ["词元", "成熟层 logit", "早层 L16 logit", "对比后概率", "状态"]
    # 对比分布里的候选在前、被剪除的在后；同时出现在两组里的词元（y）只列一次
    assert table["rows"] == [["x", "3.00", "0.10", "60.0%", "对比分布选中"],
                             ["y", "2.00", "2.50", "20.0%", "基线 argmax(被对比抑制)"],
                             ["z", "0.50", "0.40", "5.0%", ""],
                             ["w", "1.00", "0.20", "0.0%", "被 APC 掩码剪除"]]
    assert table["lines"][0] == r"$\mathrm{APC}:\ q_N(x) < \alpha \max_w q_N(w) \Rightarrow -\infty,\ \alpha = 0.1$"
    assert "前 3 个候选" in table["note"] and "最高的 1 个" in table["note"]
    # 其余各步不变
    assert blocks[2]["items"][0]["highlight"] is True and blocks[4]["rows"][0][:4] == ["1", "y", "x", "0.500"]
    json.dumps(blocks, ensure_ascii=False)                    # API payload must stay serialisable


def test_cad_viz_reads_the_candidate_logits_from_the_trace() -> None:
    use_request_lang("zh")
    # 带上下文一路的 argmax 是 b（基线）；合并分布把「因上下文而变强」的 a 提到最前
    candidates = [
        {"token": 5, "text": "a", "context_logit": 1.2, "no_context_logit": -2.0,
         "context_probability": 0.3, "no_context_probability": 0.01, "combined_probability": 0.7165},
        {"token": 2, "text": "b", "context_logit": 1.9, "no_context_logit": 1.9,
         "context_probability": 0.6, "no_context_probability": 0.6, "combined_probability": 0.2615},
        {"token": 8, "text": "c", "context_logit": -0.5, "no_context_logit": 0.6,
         "context_probability": 0.1, "no_context_probability": 0.39, "combined_probability": 0.022},
    ]
    blocks = mitigation_viz(
        "cad",
        {"baseline": "b", "mitigated": "m", "context": "c",
         "trace": {"alpha": 0.5, "filter_top_p": 1.0, "context_prompt": "c\n\nq", "no_context_prompt": "q",
                   "steps": [{"step": 0, "kl_context_vs_no_context": 0.2, "context_top": 2,
                              "context_top_text": "b", "no_context_top": 2, "no_context_top_text": "b",
                              "chosen_token": 5, "chosen_text": "a",
                              "chosen_probability": 0.72, "candidates": candidates},
                             {"step": 1, "kl_context_vs_no_context": 0.1, "chosen_text": "d"}]}},
    )
    assert _types(blocks) == ["prompt-view", "text-view", "logit-table", "logit-table", "steps-table"]
    assert _titles(blocks)[2:] == ["第 3 步 · 两路各做一次前向，得到两份词元分布",
                                   "第 4 步 · 按 (1+α)·ctx − α·noctx 合并两份对数概率，采样下一个词元",
                                   "第 5 步 · 把选中的词元同时接到两路后面，逐步重复"]
    assert blocks[2]["columns"] == ["词元", "带上下文 logit", "无上下文 logit"]
    assert blocks[2]["rows"] == [["a", "1.20", "-2.00"], ["b", "1.90", "1.90"], ["c", "-0.50", "0.60"]]
    assert blocks[3]["columns"] == ["词元", "带上下文 p", "无上下文 p", "(1+α)·ctx − α·noctx", "状态"]
    assert blocks[3]["rows"] == [["a", "30.0%", "1.0%", "71.7%", "对比分布选中"],
                                 ["b", "60.0%", "60.0%", "26.2%", "基线 argmax"],
                                 ["c", "10.0%", "39.0%", "2.2%", ""]]
    assert blocks[3]["lines"] == [
        r"$\hat{p}(y_t) = \mathrm{softmax}\big((1+\alpha)\,\log p(y_t \mid c, x)"
        r" - \alpha\,\log p(y_t \mid x)\big),\ \alpha = 0.5$"
    ]
    assert "α = 0.5" in blocks[3]["note"]
    assert blocks[4]["rows"][0] == ["1", "a", "0.200", "b", "b"] and blocks[4]["parts"][0]["text"] == "m"


def test_mitigation_compare_cards_use_the_real_statistics() -> None:
    """缓解的输出对照：基线 / 缓解后两块，说明是后端真实算出的统计（词元数、耗时、改选步数…）。"""
    use_request_lang("zh")
    steps = [{"step": 0, "chosen_token": 7, "baseline_token": 7},
             {"step": 1, "chosen_token": 9, "baseline_token": 3},
             {"step": 2, "chosen_token": 5, "baseline_token": 5}]
    compare = mitigation_compare(
        "dola", {"baseline": "b", "mitigated": "m", "trace": {"steps": steps},
                 "cost": {"baseline": {"latency_seconds": 0.456}}},
        baseline_tokens=3, mitigated_tokens=3,
    )
    baseline, mitigated = compare["cards"]
    assert [baseline["title"], baseline["text"], baseline["verdict"]] == ["原输出 · 基线解码", "b", "常规解码，共 3 个词元，用时 0.5 秒"]
    assert baseline["active"] is False and baseline["metrics"] == []
    assert [mitigated["title"], mitigated["text"], mitigated["active"]] == ["缓解后输出", "m", True]
    assert mitigated["verdict"] == "层间对比在 1 / 3 步改选了词元"
    assert compare["threshold_note"] == "缓解不是事实正确性的保证；基线与干预结果的对照评测是必须的。"

    cad = [{"step": 0, "chosen_token": 5, "context_top": 2}]
    assert mitigation_compare(
        "cad", {"mitigated": "m", "trace": {"steps": cad, "alpha": 0.5}}, baseline_tokens=0, mitigated_tokens=1
    )["cards"][1]["verdict"] == "上下文对比在 1 / 1 步改选了词元（α = 0.5）"
    assert mitigation_compare(
        "iti", {"mitigated": "m", "trace": {"alpha": 15, "hook_calls": 7, "heads": [{}, {}]}},
        baseline_tokens=0, mitigated_tokens=1,
    )["cards"][1]["verdict"] == "对 2 个头注入偏置（α = 15，共 7 次）"
    assert mitigation_compare(
        "cove", {"mitigated": "m", "trace": {"answers": [{}, {}]}, "cost": {"calls": 6}},
        baseline_tokens=0, mitigated_tokens=1,
    )["cards"][1]["verdict"] == "依据 2 条验证问答修订（共 6 次模型调用）"
    # 没有基线耗时的旧结果不拼「用时」；CAA 走通用说明
    assert mitigation_compare("dola", {"trace": {"steps": steps}}, baseline_tokens=3, mitigated_tokens=3)["cards"][0][
        "verdict"
    ] == "常规解码，共 3 个词元"
    assert mitigation_compare("caa", {}, baseline_tokens=0, mitigated_tokens=4)["cards"][1]["verdict"] == "共 4 个词元"
    # 以结束符收尾时，最后一步不进入输出文本，不计入总步数
    assert mitigation_compare(
        "dola", {"trace": {"finish_reason": "eos", "steps": [*steps, {"step": 3, "chosen_token": 4, "baseline_token": 4}]}},
        baseline_tokens=3, mitigated_tokens=3,
    )["cards"][1]["verdict"] == "层间对比在 1 / 3 步改选了词元"


def test_mitigation_changed_only_when_the_tokens_line_up() -> None:
    trace = {"finish_reason": "eos", "steps": [
        {"step": 0, "chosen_token": 11, "baseline_token": 11, "baseline_text": "a"},
        {"step": 1, "chosen_token": 12, "baseline_token": 13, "baseline_text": "b"},
        {"step": 2, "chosen_token": 99, "baseline_token": 99, "baseline_text": "eos"},  # 结束符不进入输出文本
    ]}
    assert mitigation_changed("dola", trace, [11, 12]) == ([False, True], ["a", "b"])
    # 文本重新分词后与 trace 的词元序列对不上：下标不可靠，不给逐步对照
    assert mitigation_changed("dola", trace, [11, 14]) == (None, None)
    assert mitigation_changed("dola", trace, [11]) == (None, None)
    assert mitigation_changed("dola", {"steps": []}, [11]) == (None, None)
    assert mitigation_changed("iti", trace, [11, 12]) == (None, None)   # 不是对比解码方法
    # CAD 对照的是带上下文一路的 argmax；缺这一项的旧 trace 不给
    cad = {"steps": [{"step": 0, "chosen_token": 5, "context_top": 2, "context_top_text": "b"}]}
    assert mitigation_changed("cad", cad, [5]) == ([True], ["b"])
    # 第 2 步缺 context_top：整段不给（只标一部分会误导）
    cad["steps"].append({"step": 1, "chosen_token": 4})
    assert mitigation_changed("cad", cad, [5, 4]) == (None, None)


def test_mitigation_marks_follow_the_real_difference_between_the_outputs() -> None:
    use_request_lang("zh")
    marks = mitigation_marks("dola", ["a", "b", "c"], ["a", "x", "d"], changed=[False, True, False],
                             picks=["", "b", "c"])
    assert [(t["text"], t["cls"], t["tip"]) for t in marks["baseline"]["tokens"]] == [
        ("a", "neutral", ""), ("b", "risk", "从这里起与缓解后输出不同"), ("c", "risk", "从这里起与缓解后输出不同"),
    ]
    # 缓解后一侧：只有被对比解码真正改选的词元高亮（真实信号，而不是人工标注的「正确词元」）
    assert [(t["text"], t["cls"], t["tip"]) for t in marks["mitigated"]["tokens"]] == [
        ("a", "neutral", ""), ("x", "good", "层间对比选中（基线会选“b”）"), ("d", "neutral", ""),
    ]
    assert [item["label"] for item in marks["mitigated"]["legend"]] == ["层间对比改选的词元", "与基线选择一致的词元"]
    assert [item["label"] for item in marks["baseline"]["legend"]] == ["与缓解后输出不同的片段", "与缓解后输出相同的片段"]
    # CAD 的图例与提示语换成上下文对比
    marks = mitigation_marks("cad", ["a"], ["x"], changed=[True], picks=["a"])
    assert marks["mitigated"]["tokens"][0]["tip"] == "上下文对比选中（基线会选“a”）"
    assert marks["mitigated"]["legend"][0]["label"] == "上下文对比改选的词元"
    # 拿不到逐步对照（ITI）：缓解后一侧从第一个不同的词元起标出
    marks = mitigation_marks("iti", ["a", "b", "c"], ["a", "x", "y"], changed=None)
    assert [t["cls"] for t in marks["mitigated"]["tokens"]] == ["neutral", "good", "good"]
    assert marks["mitigated"]["tokens"][1]["tip"] == "缓解后从这里开始与基线不同"
    assert marks["mitigated"]["legend"][0]["label"] == "缓解后与基线不同的词元"
    # CoVe 是整段重新生成，逐词元对照没有意义：两边都只列词元
    marks = mitigation_marks("cove", ["a", "b"], ["x", "y", "z"], changed=None)
    assert [t["cls"] for t in marks["baseline"]["tokens"]] == ["neutral", "neutral"]
    assert [t["cls"] for t in marks["mitigated"]["tokens"]] == ["neutral", "neutral", "neutral"]
    assert marks["baseline"]["legend"] == [{"cls": "neutral", "label": "输出词元"}]
    # 完全相同的两段输出：没有任何标注
    marks = mitigation_marks("dola", ["a", "b"], ["a", "b"], changed=[False, False], picks=["a", "b"])
    assert {t["cls"] for t in marks["mitigated"]["tokens"]} == {"neutral"}
    assert {t["cls"] for t in marks["baseline"]["tokens"]} == {"neutral"}
    assert mitigation_marks("iti", [], [], changed=None) is None


def test_token_displays_skip_special_tokens_but_keep_them_in_the_score() -> None:
    """结束符等特殊词元不在回答正文里：逐词元的条形与标注不列它们；打分与公式仍按 scorer 用到的全部词元。"""
    use_request_lang("zh")
    intermediates = {
        "tokens": ["a", "b", "c", "<im_end>"], "token_logprobs": [-0.1, -0.5, -2.0, -0.02],
        "token_is_special": [False, False, False, True], "raw": {"token_indices": [0, 1, 2, 3]},
    }
    payload = _detect_payload("mtp", intermediates)
    bars, formula = detection_viz("mtp", payload)
    assert [item["label"] for item in bars["items"]] == ["a", "b", "c"]
    assert [item["highlight"] for item in bars["items"]] == [False, False, True]
    assert "另有 1 个特殊词元（<im_end>，如结束符）也参与了计算，不在图中列出。" in bars["note"]
    assert "“c”" in formula["lines"][0]
    assert [token["text"] for token in detection_token_marks("mtp", payload)["tokens"]] == ["a", "b", "c"]

    # 概率最低的恰好是被略去的特殊词元：条形里没有高亮，说明里点明是哪一个
    intermediates["token_logprobs"] = [-0.1, -0.5, -0.02, -3.0]
    bars, formula = detection_viz("mtp", payload)
    assert not any(item["highlight"] for item in bars["items"])
    assert "最小概率词元：<im_end>（5.0%）" in bars["note"]
    assert [token["cls"] for token in detection_token_marks("mtp", payload)["tokens"]] == ["neutral"] * 3
    assert "<im\\_end>" in formula["lines"][0]

    # LNTP：连乘的首末两项取正文的首末词元，指数 L 仍是参与计算的词元数
    _, formula = detection_viz("lntp", _detect_payload("lntp", intermediates))
    assert formula["lines"][0].startswith(r"$\mathrm{LNTP}\ (\text{Length-Normalized Token Probability})")
    assert r"\left(90.5\% \times \cdots \times 98.0\%\right)^{1/4}" in formula["lines"][0]

    # 特殊词元没有参与打分（token_indices 不含它）时，不必说明
    intermediates["raw"] = {"token_indices": [0, 1, 2]}
    bars, _ = detection_viz("lntp", _detect_payload("lntp", intermediates))
    assert "特殊词元" not in bars["note"]


def test_spectrum_blocks_are_capped_when_there_are_many_samples() -> None:
    """采样数很多时：矩阵最多列 10 行 / 列、谱条最多 40 根、公式只列前 10 项；数值仍按全部样本计算。"""
    use_request_lang("zh")
    n = 45
    common = {
        "n_samples": n, "hidden_dim": 8, "max_rank": 8, "sample_texts": [f"a{i}" for i in range(n)],
        "hidden_matrix": [[float(index), 0.5] for index in range(n)],
        "gram_matrix": [[float(row == column) for column in range(n)] for row in range(n)],
        "eigenvalues_gram": [1.0] * n, "singular_values": [1.0] * n,
        "spectral_entropy": math.log(n), "effective_rank": float(n),
    }
    blocks = detection_viz("eigenscore", _detect_payload("eigenscore", common, risk=0.9))
    assert _types(blocks) == ["sample-badges", "matrix", "matrix", "formula"]
    assert len(blocks[0]["items"]) == n and blocks[0]["items"][-1]["label"] == "采样 45"
    assert len(blocks[1]["values"]) == 10 and blocks[1]["row_labels"] == [f"采样 {index}" for index in range(1, 11)]
    assert "共 45 项，这里只列出前 10 项。" in blocks[1]["note"]
    assert len(blocks[2]["values"]) == 10 and len(blocks[2]["values"][0]) == 10
    assert "共 45 项，这里只列出前 10 项。" in blocks[2]["note"]
    assert len(blocks[2]["parts"][0]["items"]) == 40 and "共 45 项，这里只列出前 40 项。" in blocks[2]["parts"][0]["note"]
    probability_line = blocks[3]["lines"][1]
    assert probability_line.count("0.022") == 10 and probability_line.endswith(r"\cdots)$")
    assert blocks[3]["lines"][2] == rf"$H = -\sum_{{i=1}}^{{n}} p_i \ln p_i = {math.log(n):.3f}$"
    assert blocks[3]["lines"][-1].endswith("= 0.900$")

    rank = detection_viz("effective_rank", _detect_payload("effective_rank", common, risk=0.9))
    assert len(rank[2]["items"]) == 40 and "共 45 项，这里只列出前 40 项。" in rank[2]["note"]


def test_dola_layer_curve_keeps_the_selected_layer_when_thinned() -> None:
    """候选早层很多时曲线只等距列 5 个（再多标签会重叠），被选中的早层一定在图上，说明里写明总数。"""
    use_request_lang("zh")
    layers = list(range(10, 30, 2))
    scores = {layer: 0.1 * index for index, layer in enumerate(layers)}
    scores[20] = 0.95                                          # 选中的早层不在等距取到的位置上
    blocks = mitigation_viz(
        "dola",
        {"baseline": "b", "mitigated": "m",
         "trace": {"mature_layer": 30, "candidate_premature_layers": layers, "relative_top": 0.1,
                   "steps": [{"step": 0, "premature_layer": 20, "jsd": 0.95, "layer_scores": scores,
                              "chosen_text": "x", "baseline_text": "y"}]}},
    )
    curve = blocks[2]
    assert [item["label"] for item in curve["items"]] == ["早层 L10", "早层 L14", "早层 L20", "早层 L24", "早层 L28"]
    assert [item["highlight"] for item in curve["items"]] == [False, False, True, False, False]
    assert curve["items"][2]["value"] == 0.95
    assert "候选早层共 10 个，图中只等距列出 5 个（被选中的早层一定在图上）。" in curve["note"]
    # 第 2 步仍然列出全部候选层（有 layer_table 时是逐层一行，否则是设置表里的一格）
    assert blocks[1]["rows"][1] == ["候选早层", "L10, L12, L14, L16, L18, L20, L22, L24, L26, L28"]
