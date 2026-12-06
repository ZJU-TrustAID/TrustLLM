"""Preset scenario builders for the tutorial's detection methods.

Every builder feeds canned teaching data through the toolkit's *real* scorer
implementations; the only fixtures are the canned ``DetectionExample`` fields
and the offline demo backends from ``hallucination.detection.backends.demo``.
No method calls a model or the network.

The canned data and the demo-backend rules come from the content pack of the
current language (``static/content/{lang}/scenarios.json`` and
``fixtures.json``); labels and notes go through ``lang.tr``. The computation is
language neutral, so the Chinese and English replay data are produced by the
same code (ENGLISH_VERSION.md §4).
"""
from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache
from typing import Any

import numpy as np

import catalog
from content import content
from hallucination.detection.backends.demo import (
    DemoNLIBackend,
    DemoNLIRules,
    DemoPTrueBackend,
    DemoPTrueRule,
    HashingEmbeddingBackend,
)
from hallucination.detection.blackbox.cove import CoVeScorer
from hallucination.detection.blackbox.exact_match import ExactMatchConsistencyScorer
from hallucination.detection.blackbox.response_cosine import (
    ResponseCosineConsistencyScorer,
)
from hallucination.detection.blackbox.response_semantic_entropy import (
    ResponseSemanticEntropyScorer,
)
from hallucination.detection.blackbox.selfcheck_bertscore import (
    SelfCheckBERTScoreScorer,
)
from hallucination.detection.blackbox.selfcheck_ngram import SelfCheckNgramScorer
from hallucination.detection.blackbox.selfcheck_nli import SelfCheckNLIScorer
from hallucination.detection.core.results import DetectionExample, Evidence, ScoreResult
from hallucination.detection.core.thresholds import clamp01
from hallucination.detection.evidence.factscore import FActScoreScorer
from hallucination.detection.evidence.retrieval import LocalCorpusRetriever
from hallucination.detection.evidence.verification import NLIEvidenceVerifier
from hallucination.detection.utils.text import split_sentences
from hallucination.detection.whitebox.effective_rank import EffectiveRankScorer
from hallucination.detection.whitebox.eigenscore import EigenScoreScorer
from hallucination.detection.whitebox.entropy import TokenEntropyScorer
from hallucination.detection.whitebox.p_true import PTrueScorer
from hallucination.detection.whitebox.token_probability import LNTPScorer, MTPScorer
from lang import current_lang, tr
from viz import (
    bertscore_steps,
    cosine_steps,
    cove_detector_steps,
    exact_match_steps,
    factscore_rows,
    factscore_steps,
    p_true_steps,
    semantic_entropy_steps,
    selfcheck_ngram_steps,
    selfcheck_nli_steps,
)

RISK_THRESHOLD = 0.5


# --------------------------------------------------------------------------
# Content pack: canned scenarios and offline demo backends of the current language
# --------------------------------------------------------------------------


def _scenarios() -> dict[str, Any]:
    """Canned teaching scenarios (mirroring the book's running examples)."""
    return content("scenarios")["detection"]


def _scripted() -> dict[str, Any]:
    """Scripted backend outputs of the CoVe detector, per scenario."""
    return content("scenarios")["detection_scripted"]


def _nli_rules(data: dict[str, Any]) -> DemoNLIRules:
    return DemoNLIRules(
        overlap_terms=tuple(data.get("overlap_terms", ())),
        contradiction_pairs=tuple(tuple(pair) for pair in data.get("contradiction_pairs", ())),
        polarity=tuple(tuple(pair) for pair in data.get("polarity", ())),
    )


@lru_cache(maxsize=None)
def _backends(language: str) -> dict[str, Any]:
    """Offline demo backends of one language; their rules come from ``fixtures.json``."""
    fixtures = content("fixtures", language)
    nli = fixtures["nli"]
    # Teaching-only NLI: the base rules plus extra contradiction pairs (e.g. habitat).
    tutor = {
        **nli,
        "contradiction_pairs": [
            *nli.get("contradiction_pairs", []),
            *fixtures.get("nli_tutor_extra", {}).get("contradiction_pairs", []),
        ],
    }
    return {
        "nli": DemoNLIBackend(rules=_nli_rules(nli)),
        "nli_tutor": DemoNLIBackend(rules=_nli_rules(tutor)),
        "embedding": HashingEmbeddingBackend(),
        "p_true": DemoPTrueBackend(rules=[
            DemoPTrueRule(
                possible_any=tuple(rule["possible_any"]),
                prompt_any=tuple(rule.get("prompt_any", ())),
                probability=rule.get("probability", 0.9),
                exclude=tuple(rule.get("exclude", ())),
            )
            for rule in fixtures["p_true"]
        ]),
        "evidence": [Evidence(**item) for item in fixtures["evidence"]],
    }


def _backend(name: str) -> Any:
    return _backends(current_lang())[name]


def _jsonable(value: Any) -> Any:
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _result_to_dict(item: ScoreResult) -> dict[str, Any]:
    return {
        "method": item.method,
        "signal_type": item.signal_type,
        "score": round(float(item.score), 4),
        "risk": round(float(item.risk), 4),
        "level": item.level,
        "explanation": item.explanation,
        "warnings": item.warnings,
        "raw": _jsonable(item.raw),
    }


def _example(scenario_id: str, **overrides: Any) -> DetectionExample:
    data = _scenarios()[scenario_id]
    fields: dict[str, Any] = {
        "prompt": data["prompt"],
        "response": data["response"],
        "samples": list(data["samples"]),
        "reference_answer": list(data["reference_answer"]),
        "token_logprobs": list(data["token_logprobs"]),
        "top_logprobs": [dict(step) for step in data["top_logprobs"]],
        "tokens": list(data["tokens"]),
        "token_is_special": [False] * len(data["tokens"]),
        "claims": list(data["claims"]),
    }
    fields.update(overrides)
    return DetectionExample(**fields)


def _hidden_states(scenario_id: str) -> np.ndarray:
    """Canned pooled states: uncertain answers spread, faithful answers cluster."""

    rng = np.random.default_rng(7)
    if scenario_id == "hallucinated":
        rows = [rng.normal(size=8) * 4.5 for _ in range(4)]
    else:
        base = rng.normal(size=8) * 2.0
        rows = [base + 0.03 * rng.normal(size=8) for _ in range(4)]
    return np.asarray(rows, dtype=np.float64)


def _headline(method_scores: list[ScoreResult]) -> tuple[float, float]:
    grouped: dict[str, list[ScoreResult]] = {}
    for item in method_scores:
        grouped.setdefault(item.method, []).append(item)
    risk = sum(sum(i.risk for i in g) / len(g) for g in grouped.values()) / len(grouped)
    score = sum(sum(i.score for i in g) / len(g) for g in grouped.values()) / len(grouped)
    return float(risk), float(score)


def _metric(label: str, value: str) -> dict[str, str]:
    return {"label": label, "value": value}


def _latex_pct(value: float) -> str:
    """LaTeX 里的百分比:57.7\\% 。"""
    return _pct(value).replace("%", "\\%")


def _pct(value: float) -> str:
    return f"{round(float(value) * 100, 1)}%"


def _token_marks(scenario_id: str, mark_min_token: bool) -> dict[str, Any]:
    data = _scenarios()[scenario_id]
    min_index = min(range(len(data["token_logprobs"])), key=lambda i: data["token_logprobs"][i])
    tokens = []
    for index, token in enumerate(data["tokens"]):
        probability = math.exp(data["token_logprobs"][index])
        risky = mark_min_token and index == min_index
        tokens.append({
            "text": token,
            "cls": "risk" if risky else "neutral",
            "tip": f"p={_pct(probability)}",
        })
    return {
        "tokens": tokens,
        "legend": [
            {"cls": "risk", "label": tr("preset.legend.risk")},
            {"cls": "neutral", "label": tr("preset.legend.neutral")},
        ],
    }


# --------------------------------------------------------------------------
# Per-method builders: return (method_scores, viz, metrics) for one scenario.
# --------------------------------------------------------------------------


def _build_token_probability(scenario_id: str, method_key: str):
    example = _example(scenario_id)
    scorer = MTPScorer() if method_key == "mtp" else LNTPScorer()
    result = scorer.score(example)
    probs = [math.exp(lp) for lp in example.token_logprobs or []]
    min_index = min(range(len(probs)), key=lambda i: probs[i])
    viz = [{
        "type": "token-bars",
        "title": tr("preset.det.token_prob.title"),
        "format": "percent",
        "items": [
            {"label": token, "value": prob, "highlight": index == min_index}
            for index, (token, prob) in enumerate(zip(example.tokens or [], probs, strict=False))
        ],
        "note": tr("preset.det.token_prob.note_mtp" if method_key == "mtp" else "preset.det.token_prob.note_lntp"),
    }]
    metrics = [
        _metric(tr("preset.metric.min_token"), str(example.tokens[min_index])),
        _metric(tr("preset.metric.min_token_prob"), _pct(probs[min_index])),
        _metric(tr("preset.metric.token_count"), str(len(probs))),
    ]
    viz.append(_token_probability_step(method_key, probs, result, metrics))
    return [result], viz, metrics


def _token_probability_step(method_key: str, probs: list[float], result: ScoreResult, metrics: list[dict[str, str]]):
    """Step 2 of MTP / LNTP: the formula with the real numbers substituted in, and the result."""
    risk, value = float(result.risk), float(result.score)
    raw = result.raw
    if method_key == "mtp":
        title = tr("preset.det.token_prob.step_mtp")
        token = str(raw.get("min_token") or "").strip()
        lines = [
            rf"$\mathrm{{MTP}}\ (\text{{Minimum Token Probability}}) = \min_t p_t = p(\text{{“{token}”}}) = {_latex_pct(value)}$",
            rf"$\mathrm{{risk}} = 1 - \mathrm{{MTP}} = 1 - {_latex_pct(value)} = {risk:.3f}$",
        ]
        note = tr("preset.det.token_prob.note2_mtp", token=token)
    else:
        title = tr("preset.det.token_prob.step_lntp")
        lines = [
            rf"$\mathrm{{LNTP}}\ (\text{{Length-Normalized Token Probability}}) = \left(\prod_t p_t\right)^{{1/L}}"
            rf" = \left({_latex_pct(probs[0])} \times \cdots \times {_latex_pct(probs[-1])}\right)^{{1/{len(probs)}}} = {_latex_pct(value)}$",
            rf"$\mathrm{{risk}} = 1 - \mathrm{{LNTP}} = 1 - {_latex_pct(value)} = {risk:.3f}$",
        ]
        note = tr("preset.det.token_prob.note2_lntp")
    return {"type": "formula", "title": title, "lines": lines, "note": note}


_SUBSCRIPT_DIGITS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")


def _subscript(number: int) -> str:
    """p₁、p₂ 这类下标。"""
    return str(number).translate(_SUBSCRIPT_DIGITS)


def _build_token_entropy(scenario_id: str):
    example = _example(scenario_id)
    scorer = TokenEntropyScorer()
    result = scorer.score(example)
    raw = result.raw
    entropies = [float(value) for value in raw["entropies"]]
    normalized = [float(value) for value in raw["normalized_entropies"]]
    # 只暴露 1 个候选的步熵未知，打分器跳过它们；按位置对齐其余步
    kept = [index for index, step in enumerate(example.top_logprobs or []) if len(step) > 1]
    max_step = max(range(len(normalized)), key=lambda i: normalized[i])
    candidates = sorted(example.top_logprobs[kept[max_step]].items(), key=lambda kv: -kv[1])
    # pᵢ:在 k 个候选上重新归一化的概率,与熵公式里的 pᵢ 一致
    total = sum(math.exp(logprob) for _, logprob in candidates)
    candidate_probs = [math.exp(logprob) / total for _, logprob in candidates]

    bars = [
        {
            "label": tr("preset.det.entropy.step", n=index + 1, token=max(step, key=step.get)),
            "value": normalized_entropy,
            "note": tr("preset.det.entropy.coverage", k=len(step)),
        }
        for index, step, normalized_entropy, coverage in zip(
            kept,
            [example.top_logprobs[index] for index in kept],
            normalized,
            raw["distribution_coverage"],
            strict=True,
        )
    ]
    viz = [
        {
            "type": "token-bars",
            "title": tr("preset.det.entropy.title"),
            "format": "percent",
            "lines": [f"{tr('preset.det.entropy.formula')}　　{tr('preset.det.entropy.formula_norm')}"],
            "items": [{**bar, "highlight": index == max_step} for index, bar in enumerate(bars)],
            # 熵最高那个词元的候选分布:解释公式里的 k 和 pᵢ
            "parts": [{
                "type": "logit-table",
                "title": tr("preset.det.entropy.table_title", n=kept[max_step] + 1, token=candidates[0][0]),
                "columns": [
                    tr("preset.col.candidate"), tr("preset.col.log_prob"), tr("preset.col.probability"), tr("preset.det.entropy.col_p"),
                ],
                "rows": [
                    [token, f"{logprob:.2f}", _pct(math.exp(logprob)), f"p{_subscript(index + 1)} = {prob:.3f}"]
                    for index, ((token, logprob), prob) in enumerate(zip(candidates, candidate_probs, strict=True))
                ],
            }],
        },
        {
            "type": "formula",
            "title": tr("preset.det.entropy.title_mean"),
            "lines": [
                rf"$\mathrm{{risk}} = \mathrm{{mean}}(\tilde{{H}}_1, \ldots, \tilde{{H}}_L)"
                rf" = \frac{{{' + '.join(_latex_pct(value) for value in normalized)}}}{{L = {len(normalized)}}} = {_latex_pct(float(result.risk))}$",
            ],
            "note": tr("preset.det.entropy.note_mean"),
        },
    ]
    mean_normalized = sum(normalized) / len(normalized) if normalized else 0.0
    metrics = [
        _metric(tr("preset.det.entropy.mean"), _pct(mean_normalized)),
        _metric(tr("preset.det.entropy.max"), _pct(max(normalized)) if normalized else "--"),
        _metric(tr("preset.det.entropy.coverage_metric"), _pct(result.raw["mean_coverage"])),
    ]
    return [result], viz, metrics


def _spectrum_steps(scenario_id: str, method_key: str, states: np.ndarray):
    """Shared opening of EigenScore / Effective Rank: sample, then the hidden-state matrix.

    Both scorers consume ``hidden_states`` shaped ``[n_samples, hidden_dim]``: one
    pooled vector per independent generation.
    """
    example = _example(scenario_id, hidden_states=states)
    rows = [tr("preset.label.sample", n=index + 1) for index in range(len(example.samples or []))]
    opening = [
        {
            "type": "sample-badges",
            "title": tr("preset.det.spectrum.sample_title"),
            "items": [{"label": rows[index], "text": sample, "matched": None} for index, sample in enumerate(example.samples or [])],
            "note": tr("preset.det.spectrum.sample_note", n=len(rows)),
        },
        {
            "type": "matrix",
            "title": tr("preset.det.spectrum.hidden_title"),
            "lines": [rf"$X \in \mathbb{{R}}^{{n \times d}},\quad n = {states.shape[0]},\ d = {states.shape[1]}$"],
            "row_labels": rows,
            "col_labels": [f"h{_subscript(index + 1)}" for index in range(states.shape[1])],
            "values": states.tolist(),
            "weights": (np.abs(states) / max(float(np.abs(states).max()), 1e-9)).tolist(),
            "format": "value2",
            "note": tr("preset.det.spectrum.hidden_note"),
        },
    ]
    return example, opening


def _build_eigenscore(scenario_id: str):
    example, viz = _spectrum_steps(scenario_id, "eigenscore", _hidden_states(scenario_id))
    states = np.asarray(example.hidden_states, dtype=float)
    result = EigenScoreScorer().score(example)
    raw = result.raw
    # 与打分器相同的三步:中心化 → Gram 矩阵 → 特征值(加 alpha)
    centered = states - states.mean(axis=0, keepdims=True)
    gram = centered @ centered.T / (states.shape[0] - 1)
    # raw["eigenvalues"] 已加过 alpha;柱子画原始特征值,第 4 步的公式里再加 alpha
    alpha = float(raw["alpha"])
    eigenvalues = [max(float(value) - alpha, 0.0) for value in raw["eigenvalues"]]
    logs = [math.log10(value + alpha) for value in eigenvalues]
    raw_score, risk = float(raw["raw_score"]), float(result.risk)
    viz.append({
        "type": "matrix",
        "title": tr("preset.det.spectrum.gram_title"),
        "lines": [r"$\tilde{X} = X - \bar{X}$", rf"$G = \tilde{{X}}\tilde{{X}}^{{\top}} / (n - 1)$"],
        "row_labels": [tr("preset.label.sample", n=index + 1) for index in range(len(gram))],
        "col_labels": [tr("preset.label.sample", n=index + 1) for index in range(len(gram))],
        "values": gram.tolist(),
        "weights": (np.abs(gram) / max(float(np.abs(gram).max()), 1e-9)).tolist(),
        "format": "value3",
        "note": tr("preset.det.spectrum.gram_note"),
        "parts": [{
            "type": "token-bars",
            "title": tr("preset.det.spectrum.eigen_title"),
            "format": "value2",
            "lines": [rf"$G = Q\,\mathrm{{diag}}(\lambda_1, \ldots, \lambda_n)\,Q^{{\top}}$"],
            "items": [{"label": f"λ{index + 1}", "value": value} for index, value in enumerate(eigenvalues)],
            "note": tr("preset.det.spectrum.eigen_part_note"),
        }],
    })
    viz.append({
        "type": "formula",
        "title": tr("preset.det.spectrum.score_title"),
        "lines": [
            rf"$\mathrm{{EigenScore}} = \frac{{1}}{{n}}\sum_{{i=1}}^{{n}} \log_{{10}}(\lambda_i + \alpha)"
            rf" = \frac{{1}}{{{len(logs)}}}({latex_terms(logs)}) = {raw_score:.3f}$",
            rf"$\mathrm{{risk}} = \sigma(\mathrm{{EigenScore}}) = \frac{{1}}{{1 + e^{{{-raw_score:.3f}}}}} = {risk:.3f}$",
        ],
        "note": tr("preset.det.spectrum.eigen_note", alpha=f"{alpha:g}"),
    })
    metrics = [
        _metric("EigenScore", f"{raw_score:.3f}"),
        _metric(tr("preset.metric.samples"), str(raw["num_samples"])),
        _metric(tr("preset.metric.hidden_dim"), str(raw["hidden_dim"])),
    ]
    return [result], viz, metrics


def _build_effective_rank(scenario_id: str):
    example, viz = _spectrum_steps(scenario_id, "effective_rank", _hidden_states(scenario_id))
    states = np.asarray(example.hidden_states, dtype=float)
    result = EffectiveRankScorer().score(example)
    raw = result.raw
    singular = [float(value) for value in raw["singular_values"]]
    probabilities = [value / sum(singular) for value in singular]
    entropy, erank = float(raw["spectral_entropy"]), float(raw["effective_rank"])
    normalized, max_rank, risk = float(raw["normalized_effective_rank"]), int(raw["max_rank"]), float(result.risk)
    viz.append({
        "type": "token-bars",
        "title": tr("preset.det.spectrum.singular_title"),
        "format": "value2",
        "lines": [rf"$X = U\,\mathrm{{diag}}(\sigma_1, \ldots, \sigma_n)\,V^{{\top}}$"],
        "items": [{"label": f"σ{index + 1}", "value": value} for index, value in enumerate(singular)],
        "note": tr("preset.det.spectrum.singular_note"),
    })
    # f-string 的表达式部分不能带反斜杠（Python < 3.12 是语法错误），先拼好再代入
    singular_terms = latex_terms(probabilities, digits=3, sep=",\\ ")
    viz.append({
        "type": "formula",
        "title": tr("preset.det.spectrum.erank_title"),
        "lines": [
            rf"$p_i = \sigma_i \,/\, \sum_{{j}} \sigma_j = ({singular_terms})$",
            rf"$H = -\sum_{{i=1}}^{{n}} p_i \ln p_i = {entropy:.3f}$",
            rf"$\mathrm{{erank}}\ (\text{{Effective Rank}}) = e^{{H}} = {erank:.3f}$",
            rf"$\mathrm{{risk}} = \frac{{\mathrm{{erank}} - 1}}{{\min(n, d) - 1}}"
            rf" = \frac{{{erank:.3f} - 1}}{{{max_rank} - 1}} = {risk:.3f}$",
        ],
        "note": tr("preset.det.spectrum.erank_note"),
    })
    metrics = [
        _metric(tr("preset.metric.effective_rank"), f"{erank:.2f}"),
        _metric(tr("preset.metric.normalized_effective_rank"), f"{normalized:.2f}"),
        _metric(tr("preset.metric.spectral_entropy"), f"{entropy:.3f}"),
    ]
    return [result], viz, metrics


def latex_terms(values: list[float], digits: int = 3, sep: str = " + ") -> str:
    """一列数字的 LaTeX:默认按加和连接(1.862 + 1.405 - 3.000),也可用其他分隔符。"""
    if sep == " + ":
        parts = [f"{values[0]:.{digits}f}"]
        for value in values[1:]:
            parts.append(f"{'-' if value < 0 else '+'} {abs(value):.{digits}f}")
        return " ".join(parts)
    return sep.join(f"{value:.{digits}f}" for value in values)


def _sentence_details(sentences: list[str], results: list[ScoreResult]) -> list[dict[str, Any]]:
    """Sentence-level results in the shape the live worker hands to the viz builders (risks rounded like its)."""
    return [
        {"sentence": sentence, "risk": round(float(item.risk), 4), "raw": item.raw}
        for sentence, item in zip(sentences, results, strict=False)
    ]


def _build_exact_match(scenario_id: str):
    example = _example(scenario_id)
    result = ExactMatchConsistencyScorer().score(example)
    # 与实时模型同一份过程块：采样 → 归一化后逐条比对 → 匹配率换算风险
    viz = exact_match_steps(
        response=example.response,
        samples=example.samples or [],
        raw=result.raw,
        risk=round(float(result.risk), 4),
        live=False,
    )
    metrics = [
        _metric(tr("preset.metric.match_ratio"), _pct(result.score)),
        _metric(tr("preset.metric.sample_count"), str(result.raw["num_samples"])),
    ]
    return [result], viz, metrics


def _build_cosine(scenario_id: str):
    example = _example(scenario_id)
    result = ResponseCosineConsistencyScorer(_backend("embedding")).score(example)
    viz = cosine_steps(
        response=example.response,
        samples=example.samples or [],
        raw=result.raw,
        risk=round(float(result.risk), 4),
        live=False,
    )
    metrics = [
        _metric(tr("preset.metric.mean_similarity"), _pct(result.score)),
        _metric(tr("preset.metric.min_similarity"), _pct(result.raw["min_similarity"])),
    ]
    return [result], viz, metrics


def _build_semantic_entropy(scenario_id: str):
    example = _example(scenario_id)
    scorer = ResponseSemanticEntropyScorer(_backend("nli"))
    result = scorer.score(example)
    raw = result.raw
    viz = semantic_entropy_steps(
        response=example.response,
        samples=example.samples or [],
        raw=raw,
        risk=round(float(result.risk), 4),
        live=False,
    )
    metrics = [
        _metric(tr("preset.det.semantic_entropy.metric_sets"), str(raw["num_semantic_sets"])),
        _metric(tr("preset.det.semantic_entropy.metric_entropy"), f"{float(raw['semantic_entropy']):.3f}"),
        _metric(tr("preset.det.semantic_entropy.metric_normalized"), _pct(raw["normalized_semantic_entropy"])),
    ]
    return [result], viz, metrics


# 一个汉字算一个词元，连续的字母/数字/下划线算一个词元，其余非空白字符各算一个（中英文通用）
_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]|[A-Za-z0-9_]+|[^\s]")


def _unigram_kl(response: str, samples: list[str]) -> float:
    """KL(回答的 unigram 分布 ‖ 采样回答的 unigram 分布),加 0.01 平滑。"""

    pattern = _TOKEN_RE
    response_tokens = pattern.findall(response)
    sample_tokens: list[str] = []
    for sample in samples:
        sample_tokens.extend(pattern.findall(sample))
    response_counts = Counter(response_tokens)
    sample_counts = Counter(sample_tokens)
    vocab = set(response_counts) | set(sample_counts)
    alpha = 0.01
    denominator = len(sample_tokens) + alpha * len(vocab)
    kl = 0.0
    for token, count in response_counts.items():
        p = count / len(response_tokens)
        q = (sample_counts.get(token, 0) + alpha) / denominator
        kl += p * math.log(p / q)
    return float(kl)


def _build_selfcheck_ngram(scenario_id: str):
    example = _example(scenario_id)
    sentences = split_sentences(example.response)
    results = SelfCheckNgramScorer(n=1).score_sentences(example, sentences)
    # 展示层映射:主回答用词相对采样一致集的偏移用 KL 散度度量,
    # risk = 1 − exp(−KL);替代饱和的原始负对数概率映射。
    kl_values = []
    for item, sentence in zip(results, sentences, strict=False):
        kl = _unigram_kl(sentence, example.samples or [])
        kl_values.append(kl)
        item.raw["demo_kl"] = kl
        item.risk = clamp01(1.0 - math.exp(-kl))
        item.score = clamp01(math.exp(-kl))
    # 过程块前几步是 scorer 真实的 n-gram 查表与逐句负对数概率；最后一步写明回放用的是 KL 映射
    viz = selfcheck_ngram_steps(
        response=example.response,
        samples=example.samples or [],
        details=_sentence_details(sentences, results),
        risk=round(sum(float(item.risk) for item in results) / len(results), 4) if results else 0.0,
        live=False,
    )
    if results:
        worst = max(results, key=lambda item: item.risk)
        metrics = [
            _metric(tr("preset.det.ngram.metric_worst"), (worst.raw["source_sentence"] or "")[:12] + "…"),
            _metric(tr("preset.det.ngram.metric_risk"), _pct(worst.risk)),
            _metric(tr("preset.metric.sentence_count"), str(len(results))),
        ]
    else:
        metrics = [_metric(tr("preset.metric.sentence_count"), "0")]
    return results, viz, metrics


def _build_selfcheck_nli(scenario_id: str):
    example = _example(scenario_id)
    sentences = split_sentences(example.response)
    results = SelfCheckNLIScorer(_backend("nli")).score_sentences(example, sentences)
    # 与实时模型同一份过程块：采样 → 切句 → 每句与各采样做 NLI → 句内、句间取平均
    viz = selfcheck_nli_steps(
        response=example.response,
        samples=example.samples or [],
        details=_sentence_details(sentences, results),
        risk=round(sum(float(item.risk) for item in results) / len(results), 4) if results else 0.0,
        live=False,
    )
    first = results[0].raw if results else {}
    comparisons = first.get("comparisons", [])
    metrics = [
        _metric(tr("preset.det.nli.metric_contradiction"), _pct(first["mean_contradiction"]) if results else "--"),
        _metric(
            tr("preset.det.nli.metric_entailment"),
            _pct(sum(float(row.get("entailment", 0.0)) for row in comparisons) / len(comparisons)) if comparisons else "--",
        ),
    ]
    return results, viz, metrics


def _lexical_f1(candidates: list[str], references: list[str]) -> list[float]:
    """Deterministic character-bigram F1 stand-in for BERTScore."""

    def bigrams(text: str) -> set[str]:
        normalized = text.strip()
        if len(normalized) < 2:
            return {normalized} if normalized else set()
        return {normalized[i : i + 2] for i in range(len(normalized) - 1)}

    def f1(left: str, right: str) -> float:
        a, b = bigrams(left), bigrams(right)
        if not a or not b:
            return 0.0
        overlap = len(a & b)
        precision, recall = overlap / len(a), overlap / len(b)
        return 2 * precision * recall / (precision + recall) if precision + recall else 0.0

    return [
        max((f1(candidate, reference) for reference in references), default=0.0)
        for candidate in candidates
    ]


def _build_selfcheck_bertscore(scenario_id: str):
    example = _example(scenario_id)
    sentences = split_sentences(example.response)
    scorer = SelfCheckBERTScoreScorer(_lexical_f1)
    results = scorer.score_sentences(example, sentences)
    # 与实时模型同一份过程块：采样 → 主回答与各采样切句 → 每句对每个采样取最佳匹配 → 取平均
    risk = round(sum(float(item.risk) for item in results) / len(results), 4) if results else 0.0
    viz = bertscore_steps(
        response=example.response,
        samples=example.samples or [],
        details=_sentence_details(sentences, results),
        risk=risk,
        live=False,
    )
    metrics = [
        _metric(tr("preset.det.bertscore.metric_support"),
                _pct(sum(1.0 - float(item.risk) for item in results) / len(results) if results else 0.0)),
        _metric(tr("preset.metric.sentence_count"), str(len(results))),
    ]
    return results, viz, metrics


def _build_factscore(scenario_id: str):
    # 该场景的回答是一句长句，claims 是它拆出的原子事实
    example = _example(scenario_id)
    scorer = FActScoreScorer(
        NLIEvidenceVerifier(_backend("nli")),
        retriever=LocalCorpusRetriever(_backend("evidence")),
    )
    assessment = scorer.assess(example)
    viz = factscore_steps(
        "preset.det.factscore",
        response=example.response,
        rows=factscore_rows(assessment),
        score=float(assessment.score.score),
        risk=float(assessment.score.risk),
        k=scorer.evidence_per_claim,
    )
    metrics = [
        _metric(tr("preset.det.factscore.metric_supported"), _pct(assessment.score.raw["supported_ratio"])),
        _metric(tr("preset.det.factscore.metric_contradicted"), _pct(assessment.score.raw["contradicted_ratio"])),
        _metric(tr("preset.det.factscore.metric_claims"), str(assessment.score.raw["claim_count"])),
    ]
    return [assessment.score], viz, metrics


def _build_p_true(scenario_id: str):
    example = _example(scenario_id)
    # 与实时模型相同的官方估计量与过程展示
    result = PTrueScorer(_backend("p_true"), normalize_ab=False, use_samples_as_brainstorm=False).score(example)
    raw = result.raw
    viz = p_true_steps(raw, float(result.score), float(result.risk))
    metrics = [
        _metric("P(True)", _pct(result.score)),
        _metric(tr("preset.det.p_true.metric_method"), str(raw.get("method"))),
    ]
    return [result], viz, metrics


class _ScriptedLLM:
    """Deterministic scripted LLM for the CoVe detector chain."""

    model_name = "offline_scripted_llm"

    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.calls: list[str] = []

    def generate(self, prompt: str, **kwargs: object) -> str:
        self.calls.append(prompt)
        return self.responses.pop(0)


def _build_cove_detector(scenario_id: str):
    scripted = _scripted()[scenario_id]
    # The hallucinated scenario checks a draft that adds a wrong habitat claim.
    example = _example(scenario_id, response=scripted["draft"]) if scripted.get("draft") else _example(scenario_id)
    scorer = CoVeScorer(_ScriptedLLM(list(scripted["responses"])), nli=_backend("nli_tutor"), max_questions=2)
    result = scorer.score(example)
    raw = result.raw
    # 与实时模型同一份过程块：出题 → 逐题独立作答并与草稿比对
    viz = cove_detector_steps(raw)
    metrics = [
        _metric(tr("preset.det.cove.metric_conflict"), _pct(raw["conflict_rate"])),
        _metric(tr("preset.det.cove.metric_questions"), str(raw["num_questions"])),
        _metric(tr("preset.det.cove.metric_verifier"), str(raw["verifier"])),
    ]
    return [result], viz, metrics


# --------------------------------------------------------------------------
# Assembly
# --------------------------------------------------------------------------


def _formula(method_key: str, method_scores: list[ScoreResult], risk: float) -> str:
    """Human-readable formula of the headline risk, with real numbers."""

    if not method_scores:
        return ""
    raw = method_scores[0].raw
    if method_key == "mtp":
        return rf"$\mathrm{{risk}} = 1 - \exp(\min \log p) = 1 - \exp({float(raw['min_logprob']):.2f}) = {risk:.3f}$"
    if method_key == "lntp":
        return rf"$\mathrm{{risk}} = 1 - \exp(\mathrm{{mean}}\ \log p) = 1 - \exp({float(raw['mean_logprob']):.2f}) = {risk:.3f}$"
    if method_key == "token_entropy":
        parts = " + ".join(f"{float(v):.2f}" for v in raw["normalized_entropies"])
        n = len(raw["normalized_entropies"])
        return rf"$\mathrm{{risk}} = \mathrm{{mean}}(\tilde{{H}}) = \frac{{{parts}}}{{{n}}} = {risk:.3f}$"
    if method_key == "eigenscore":
        return (
            rf"$\mathrm{{risk}} = \sigma\big(\mathrm{{mean}}\ \log_{{10}}(\lambda_i + \alpha)\big)"
            rf" = \sigma({float(raw['raw_score']):.2f}) = {risk:.3f}$"
        )
    if method_key == "effective_rank":
        erank, max_rank = float(raw["effective_rank"]), int(raw["max_rank"])
        return (
            rf"$\mathrm{{risk}} = \dfrac{{\mathrm{{erank}} - 1}}{{\min(n, d) - 1}}"
            rf" = \dfrac{{{erank:.3f} - 1}}{{{max_rank} - 1}} = {risk:.3f}$"
        )
    if method_key == "exact_match_consistency":
        matched = int(sum(raw["matches"]))
        return tr("preset.formula.exact_match", matched=matched, total=raw["num_samples"], risk=f"{risk:.3f}")
    if method_key == "response_cosine_consistency":
        sims = [float(v) for v in raw["cosine_similarities"]]
        mean_norm = sum((sim + 1.0) / 2.0 for sim in sims) / len(sims)
        return rf"$\mathrm{{risk}} = 1 - \mathrm{{mean}}\big(\frac{{\cos + 1}}{{2}}\big) = 1 - {mean_norm:.3f} = {risk:.3f}$"
    if method_key == "response_semantic_entropy":
        n = sum(len(cluster) for cluster in raw["clusters"])
        return (
            rf"$\mathrm{{risk}} = \frac{{H}}{{\log_2 n}} = \frac{{{float(raw['semantic_entropy']):.3f}}}{{{math.log2(n):.3f}}} = {risk:.3f}$"
        )
    if method_key == "selfcheck_ngram":
        kls = [float(item.raw["demo_kl"]) for item in method_scores]
        mean_kl = sum(kls) / len(kls)
        return rf"$\mathrm{{risk}} = 1 - \exp(-\mathrm{{KL}}) = 1 - \exp(-{mean_kl:.2f}) = {risk:.3f}$"
    if method_key == "selfcheck_nli":
        return tr("preset.formula.selfcheck_nli", risk=f"{risk:.3f}")
    if method_key == "selfcheck_bertscore":
        f1s = [1.0 - float(item.risk) for item in method_scores]
        parts = " + ".join(f"{v:.2f}" for v in f1s)
        return rf"$\mathrm{{risk}} = 1 - \mathrm{{mean}}(\max F_1) = 1 - \frac{{{parts}}}{{{len(f1s)}}} = {risk:.3f}$"
    if method_key == "factscore":
        return tr(
            "preset.formula.factscore",
            supported=int(round(float(raw["supported_ratio"]) * int(raw["claim_count"]))),
            total=int(raw["claim_count"]),
            risk=f"{risk:.3f}",
        )
    if method_key == "p_true":
        return rf"$\mathrm{{risk}} = 1 - P(\mathrm{{True}}) = 1 - {float(method_scores[0].score):.2f} = {risk:.3f}$"
    if method_key == "cove_detector":
        n = int(raw["num_questions"])
        conflicts = round(float(raw["conflict_rate"]) * n)
        return tr("preset.formula.cove_detector", conflicts=conflicts, total=n, risk=f"{risk:.3f}")
    return ""


def _compare_card(scenario_id: str, metrics: list[dict[str, str]], risk: float, active: bool) -> dict[str, Any]:
    data = _scenarios()[scenario_id]
    tone = data["tone"] if risk >= RISK_THRESHOLD else ("good" if data["tone"] == "good" else "warn")
    if data["tone"] == "good" and risk < RISK_THRESHOLD:
        tone = "good"
        verdict = tr("preset.verdict.stable")
    elif data["tone"] == "bad" and risk >= RISK_THRESHOLD:
        tone = "bad"
        verdict = tr("preset.verdict.hallucination")
    else:
        tone = "warn"
        verdict = tr("preset.verdict.unclear")
    return {
        "scenario": scenario_id,
        "title": data["prompt"],
        "text": data["response"],
        "reference": tr("preset.reference_sep").join(data["reference_answer"]),
        "prompt": data["prompt"],
        "risk": round(risk, 4),
        "confidence": round(1.0 - risk, 4),
        "verdict": verdict,
        "tone": tone,
        "metrics": metrics,
        "active": active,
    }


def _assemble(method_key: str, scenario_id: str, parts: dict[str, tuple], extra_warnings: list[str], metadata: dict[str, Any]) -> dict[str, Any]:
    active_parts = parts[scenario_id]
    method_scores, viz, metrics = active_parts
    risk, score = _headline(method_scores)
    card = _compare_card(scenario_id, metrics, risk, active=True)
    # 与上报精度一致：risk 以 4 位小数进入结论卡与过程块，避免恰好落在舍入中点时两处显示不同
    card["formula"] = _formula(method_key, method_scores, round(risk, 4))
    cards = [card]
    verdict_note = tr("preset.threshold_note", threshold=RISK_THRESHOLD, risk=f"{risk:.2f}")
    scenario = _scenarios()[scenario_id]
    return _jsonable({
        "method": method_key,
        "scenario": scenario_id,
        "prompt": scenario["prompt"],
        "response": scenario["response"],
        "risk": round(risk, 4),
        "confidence": round(score, 4),
        "compare": {"cards": cards, "threshold_note": verdict_note},
        "token_marks": _token_marks(scenario_id, method_key in {"mtp", "lntp"}) if method_key in {"mtp", "lntp"} else None,
        "method_scores": [_result_to_dict(item) for item in method_scores],
        "viz": viz,
        "warnings": extra_warnings + [tr("preset.neutral_note")],
        "metadata": metadata,
    })


def _pair(builder, method_key: str) -> dict[str, tuple]:
    """只构建目录为该方法声明的场景：不是每个场景都有每个方法需要的数据。"""
    declared = catalog.methods(catalog.load())[method_key]["scenarios"]
    return {sid: builder(sid) for sid in _scenarios() if sid in declared}


_BUILDERS = {
    "mtp": lambda: _pair(lambda sid: _build_token_probability(sid, "mtp"), "mtp"),
    "lntp": lambda: _pair(lambda sid: _build_token_probability(sid, "lntp"), "lntp"),
    "token_entropy": lambda: _pair(_build_token_entropy, "token_entropy"),
    "eigenscore": lambda: _pair(_build_eigenscore, "eigenscore"),
    "effective_rank": lambda: _pair(_build_effective_rank, "effective_rank"),
    "exact_match_consistency": lambda: _pair(_build_exact_match, "exact_match_consistency"),
    "response_cosine_consistency": lambda: _pair(_build_cosine, "response_cosine_consistency"),
    "response_semantic_entropy": lambda: _pair(_build_semantic_entropy, "response_semantic_entropy"),
    "selfcheck_ngram": lambda: _pair(_build_selfcheck_ngram, "selfcheck_ngram"),
    "selfcheck_nli": lambda: _pair(_build_selfcheck_nli, "selfcheck_nli"),
    "selfcheck_bertscore": lambda: _pair(_build_selfcheck_bertscore, "selfcheck_bertscore"),
    "factscore": lambda: _pair(_build_factscore, "factscore"),
    "p_true": lambda: _pair(_build_p_true, "p_true"),
    "cove_detector": lambda: _pair(_build_cove_detector, "cove_detector"),
}


def run_detection_method(method_key: str, scenario_id: str) -> dict[str, Any]:
    """Preset result of one (detection method, scenario) in the current language (no model calls)."""
    builder = _BUILDERS.get(method_key)
    if builder is None:
        raise ValueError(tr("error.preset_detection_missing", method=method_key))
    parts = builder()
    if scenario_id not in parts:
        raise ValueError(tr("error.unsupported_scenario", method=method_key, scenario=scenario_id))
    metadata = {"source": "preset", "scorer": method_key}
    return _assemble(method_key, scenario_id, parts, [], metadata)
