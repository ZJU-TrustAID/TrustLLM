"""实时结果的预设式可视化块。

The preset panel renders ``payload.viz`` blocks from ``content/{lang}/demo.json``
(13 block types, see ``preset.js``).  The live workbench computes the same kind
of intermediates in the worker; this module turns those numbers into the same
block schema so the live result panel can reuse the preset renderers instead
of showing only flat tables.

Titles/notes go through ``tr()`` so zh/en follow the request language.
Blocks are best-effort: a method whose scorer did not expose the needed
numbers simply returns fewer blocks instead of failing the detection.
"""
from __future__ import annotations

import math
from typing import Any

from lang import tr

_MAX_BARS = 40


def _pct(value: float) -> str:
    return f"{float(value):.1%}"


def _num(value: Any, digits: int = 3) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(number):
        return 0.0
    return round(number, digits)


def _sample_label(index: int) -> str:
    return tr("viz.sample", n=index + 1)


def _badges(samples: list[str], matched: list[bool], notes: list[str] | None = None) -> dict[str, Any]:
    items = []
    for index, sample in enumerate(samples):
        items.append(
            {
                "label": _sample_label(index),
                "text": str(sample),
                "matched": bool(matched[index]) if index < len(matched) else False,
                "note": notes[index] if notes and index < len(notes) else "",
            }
        )
    return {"type": "sample-badges", "items": items}


# --------------------------------------------------------------------------- #
# detection
# --------------------------------------------------------------------------- #
def _token_probability_viz(method: str, inter: dict[str, Any]) -> list[dict[str, Any]]:
    tokens = list(inter.get("tokens") or [])
    logprobs = [float(value) for value in (inter.get("token_logprobs") or [])]
    if not tokens or not logprobs:
        return []
    count = min(len(tokens), len(logprobs), _MAX_BARS)
    used = logprobs[:count]
    min_index = min(range(len(logprobs)), key=logprobs.__getitem__)
    minimum = min_index if min_index < count else -1
    items = [
        {
            "label": str(tokens[index]),
            "value": _num(math.exp(max(-20.0, used[index])), 5),
            "highlight": method == "mtp" and index == minimum,
        }
        for index in range(count)
    ]
    note = tr("viz.mtp.note") if method == "mtp" else tr("viz.lntp.note")
    if len(tokens) > count:
        note = f"{note} {tr('viz.truncated', n=count)}"
    if method == "mtp" and min_index >= count:
        note = f"{note} {tr('viz.min_token', token=tokens[min_index], value=_pct(math.exp(max(-20.0, logprobs[min_index]))))}"
    return [
        {
            "type": "token-bars",
            "title": tr("viz.token_prob.title"),
            "format": "percent",
            "items": items,
            "note": note,
        }
    ]


def _token_entropy_viz(inter: dict[str, Any]) -> list[dict[str, Any]]:
    steps = list(inter.get("top_logprobs") or [])
    tokens = list(inter.get("tokens") or [])
    items: list[dict[str, Any]] = []
    best: tuple[float, list[Any]] | None = None
    for index, entries in enumerate(steps[:_MAX_BARS]):
        logprobs = [float(entry[2]) for entry in entries]
        if len(logprobs) < 2:
            continue
        probs = [math.exp(value) for value in logprobs]
        total = sum(probs)
        if total <= 0:
            continue
        normalized = [value / total for value in probs]
        entropy = -sum(value * math.log(value + 1e-12) for value in normalized)
        value = entropy / math.log(len(normalized)) if len(normalized) > 1 else 0.0
        token = str(tokens[index]) if index < len(tokens) else "?"
        items.append(
            {
                "label": tr("viz.step_token", step=index + 1, token=token),
                "value": _num(value, 4),
                "note": tr("viz.coverage", value=_pct(min(1.0, total))),
                "highlight": False,
            }
        )
        if best is None or value > best[0]:
            best = (value, entries)
    if not items:
        return []
    top = max(range(len(items)), key=lambda index: items[index]["value"])
    items[top]["highlight"] = True
    blocks: list[dict[str, Any]] = [
        {
            "type": "token-bars",
            "title": tr("viz.entropy.title"),
            "format": "percent",
            "items": items,
            "note": tr("viz.entropy.note"),
        }
    ]
    if best is not None:
        rows = []
        for entry in best[1][:4]:
            logprob = float(entry[2])
            rows.append([str(entry[1]), f"{logprob:.2f}", _pct(math.exp(logprob))])
        blocks.append(
            {
                "type": "logit-table",
                "title": tr("viz.entropy.top"),
                "columns": [tr("viz.col.token"), tr("viz.col.logp"), tr("viz.col.prob")],
                "rows": rows,
                "note": tr("viz.entropy.top_note"),
            }
        )
    return blocks


def _spectrum_viz(method: str, inter: dict[str, Any]) -> list[dict[str, Any]]:
    if method == "eigenscore":
        values = list(inter.get("eigenvalues_gram") or [])
        labels = [f"λ{index + 1}" for index in range(len(values))]
        title = tr("viz.eigen.title")
    else:
        values = list(inter.get("singular_values") or [])
        if not values:
            values = [math.sqrt(max(0.0, float(value))) for value in (inter.get("eigenvalues_gram") or [])]
        labels = [f"σ{index + 1}" for index in range(len(values))]
        title = tr("viz.effective.title")
    items = [
        {"label": labels[index], "value": _num(value, 4), "highlight": index == 0}
        for index, value in enumerate(values[:12])
    ]
    if not items:
        return []
    blocks: list[dict[str, Any]] = [
        {"type": "token-bars", "title": title, "format": "value2", "items": items}
    ]
    rows = [
        [tr("viz.metric.effective_rank"), f"{_num(inter.get('effective_rank')):.3f}"],
        [tr("viz.metric.spectral_entropy"), f"{_num(inter.get('spectral_entropy')):.3f}"],
        [tr("viz.metric.samples"), str(inter.get("n_samples", ""))],
        [tr("viz.metric.layer"), str(inter.get("hidden_state_layer", ""))],
    ]
    blocks.append(
        {
            "type": "logit-table",
            "title": tr("viz.spectrum.title"),
            "columns": [tr("viz.col.metric"), tr("viz.col.value")],
            "rows": rows,
        }
    )
    return blocks


def _exact_match_viz(inter: dict[str, Any]) -> list[dict[str, Any]]:
    raw = inter.get("raw") or {}
    samples = list(inter.get("samples") or [])
    matches = [bool(value) for value in (raw.get("matches") or [])]
    if not samples:
        return []
    block = _badges(samples, matches)
    block["title"] = tr("viz.exact.title")
    block["note"] = tr("viz.exact.note", n=len(samples))
    return [block]


def _cosine_viz(inter: dict[str, Any]) -> list[dict[str, Any]]:
    raw = inter.get("raw") or {}
    samples = list(inter.get("samples") or [])
    normalized = [float(value) for value in (raw.get("normalized_similarities") or [])]
    if not samples:
        return []
    notes = [
        tr("viz.cosine.raw", value=f"{value:.3f}")
        for value in (raw.get("cosine_similarities") or [])
    ]
    badges = _badges(samples, [value >= 0.5 for value in normalized], notes)
    badges["title"] = tr("viz.cosine.badges")
    items = [
        {"label": _sample_label(index), "value": _num(value, 4)}
        for index, value in enumerate(normalized)
    ]
    return [
        badges,
        {
            "type": "token-bars",
            "title": tr("viz.cosine.bars"),
            "format": "percent",
            "items": items,
            "note": tr("viz.cosine.note"),
        },
    ]


def _semantic_entropy_viz(inter: dict[str, Any]) -> list[dict[str, Any]]:
    raw = inter.get("raw") or {}
    samples = list(inter.get("samples") or [])
    clusters = list(raw.get("clusters") or [])
    probabilities = list(raw.get("cluster_probabilities") or [])
    cluster_ids = [int(value) for value in (raw.get("cluster_ids") or [])]
    if not samples or not clusters:
        return []
    response_cluster = cluster_ids[0] if cluster_ids else -1
    notes = [
        tr("viz.cluster.note", n=cluster_ids[index + 1] + 1) if index + 1 < len(cluster_ids) else ""
        for index in range(len(samples))
    ]
    matches = [
        index + 1 < len(cluster_ids) and cluster_ids[index + 1] == response_cluster
        for index in range(len(samples))
    ]
    badges = _badges(samples, matches, notes)
    badges["title"] = tr("viz.semantic.badges")
    cluster_items = [
        {
            "label": tr("viz.cluster", n=index + 1),
            "probability": _num(probabilities[index], 4) if index < len(probabilities) else 0.0,
            "members": [str(member) for member in cluster],
        }
        for index, cluster in enumerate(clusters)
    ]
    rows = [
        [tr("viz.metric.semantic_entropy"), f"{_num(raw.get('semantic_entropy')):.3f}"],
        [tr("viz.metric.normalized_entropy"), f"{_num(raw.get('normalized_semantic_entropy')):.3f}"],
        [tr("viz.metric.num_candidates"), str(raw.get("num_candidates", ""))],
    ]
    return [
        badges,
        {
            "type": "cluster-view",
            "title": tr("viz.semantic.clusters", n=len(clusters)),
            "clusters": cluster_items,
            "note": tr("viz.semantic.cluster_note"),
        },
        {
            "type": "logit-table",
            "title": tr("viz.semantic.table"),
            "columns": [tr("viz.col.metric"), tr("viz.col.value")],
            "rows": rows,
        },
    ]


def _sentence_details(inter: dict[str, Any]) -> list[dict[str, Any]]:
    return list(inter.get("sentence_details") or [])


def _ngram_viz(inter: dict[str, Any]) -> list[dict[str, Any]]:
    details = _sentence_details(inter)
    if not details:
        return []
    items = []
    for index, item in enumerate(details[:_MAX_BARS]):
        raw = item.get("raw") or {}
        unseen = int(raw.get("unseen_ngrams") or 0)
        total = int(raw.get("num_ngrams") or 0)
        items.append(
            {
                "label": tr("viz.sentence", n=index + 1),
                "value": _num(raw.get("avg_neg_logprob"), 4),
                "note": tr("viz.ngram.note", unseen=unseen, total=total),
                "highlight": False,
            }
        )
    top = max(range(len(items)), key=lambda index: items[index]["value"])
    items[top]["highlight"] = True
    return [
        {
            "type": "token-bars",
            "title": tr("viz.ngram.title"),
            "format": "value2",
            "items": items,
            "note": tr("viz.ngram.hint"),
        }
    ]


def _nli_viz(inter: dict[str, Any]) -> list[dict[str, Any]]:
    details = _sentence_details(inter)
    samples = list(inter.get("samples") or [])
    if not details or not samples:
        return []
    units = []
    for item in details:
        raw = item.get("raw") or {}
        comparisons = list(raw.get("comparisons") or [])
        entailments = [float(comp.get("entailment") or 0.0) for comp in comparisons]
        units.append(
            {
                "text": str(item.get("sentence") or ""),
                "risk": _num(item.get("risk"), 4),
                "mean_entailment": _num(sum(entailments) / len(entailments)) if entailments else 0.0,
                "mean_contradiction": _num(raw.get("mean_contradiction"), 4),
                "comparisons": [
                    {
                        "sample_index": int(comp.get("sample_index") or 0),
                        "entailment": _num(comp.get("entailment"), 4),
                        "contradiction": _num(comp.get("contradiction"), 4),
                        "neutral": _num(comp.get("neutral"), 4),
                    }
                    for comp in comparisons
                ],
            }
        )
    entails: list[float] = []
    for index in range(len(samples)):
        values = [
            float(comp.get("entailment") or 0.0)
            for item in details
            for comp in (item.get("raw") or {}).get("comparisons") or []
            if int(comp.get("sample_index") or 0) == index
        ]
        entails.append(sum(values) / len(values) if values else 0.0)
    badges = _badges(
        samples,
        [value >= 0.5 for value in entails],
        [tr("viz.nli.badge_note", value=_pct(value)) for value in entails],
    )
    badges["title"] = tr("viz.nli.badges")
    return [
        badges,
        {
            "type": "unit-cards",
            "title": tr("viz.nli.cards"),
            "units": units,
            "note": tr("viz.nli.note"),
        },
    ]


def _bertscore_viz(inter: dict[str, Any]) -> list[dict[str, Any]]:
    details = _sentence_details(inter)
    samples = list(inter.get("samples") or [])
    if not details or not samples:
        return []
    values: list[list[float]] = []
    row_labels = []
    for index, item in enumerate(details):
        raw = item.get("raw") or {}
        matches = {int(match.get("sample_index") or 0): match for match in raw.get("matches") or []}
        values.append([
            _num((matches.get(column) or {}).get("bertscore_f1"), 4) for column in range(len(samples))
        ])
        row_labels.append(
            tr("viz.sentence_label", n=index + 1, text=str(item.get("sentence") or "")[:28])
        )
    per_sample = [max((row[column] for row in values), default=0.0) for column in range(len(samples))]
    badges = _badges(
        samples,
        [value >= 0.5 for value in per_sample],
        [tr("viz.bert.badge_note", value=_pct(value)) for value in per_sample],
    )
    badges["title"] = tr("viz.bert.badges")
    return [
        badges,
        {
            "type": "matrix",
            "title": tr("viz.bert.matrix"),
            "row_labels": row_labels,
            "col_labels": [_sample_label(index) for index in range(len(samples))],
            "values": values,
            "format": "percent",
            "note": tr("viz.bert.note"),
        },
    ]


def _p_true_viz(inter: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    raw = inter.get("raw") or {}
    blocks: list[dict[str, Any]] = []
    if raw.get("prompt"):
        blocks.append(
            {
                "type": "prompt-view",
                "title": tr("viz.ptrue.prompt"),
                "text": str(raw["prompt"]),
                "note": tr("viz.ptrue.prompt_note"),
            }
        )
    rows = []
    details = raw.get("token_details") or {}
    if details:
        rows = [
            [
                "A) True",
                f"{_num(details.get('true_logprob'), 3):.2f}",
                _pct(details.get("true_probability") or 0.0),
            ],
            [
                "B) False",
                f"{_num(details.get('false_logprob'), 3):.2f}",
                _pct(details.get("false_probability") or 0.0),
            ],
        ]
        columns = [tr("viz.col.choice"), tr("viz.col.logp"), tr("viz.col.prob")]
    else:
        rows = [
            [tr("viz.ptrue.method"), str(raw.get("method") or "")],
            [tr("viz.ptrue.judge"), str(raw.get("judge_response") or "")],
            [tr("viz.ptrue.value"), f"{_num((payload.get('final') or {}).get('score')):.3f}"],
        ]
        columns = [tr("viz.col.metric"), tr("viz.col.value")]
    blocks.append(
        {
            "type": "logit-table",
            "title": tr("viz.ptrue.table"),
            "columns": columns,
            "rows": rows,
            "note": tr("viz.ptrue.note"),
        }
    )
    return blocks


def factscore_rows(assessment: Any) -> list[dict[str, Any]]:
    """One row per atomic fact of a FActScore assessment.

    The NLI probabilities are those of the evidence that decided the verdict
    (the strongest relation, which is the verifier's own rule), so they come
    from one distribution and add up to one; an ``unknown`` verdict has no
    deciding evidence and only reports the strongest entailment and
    contradiction seen. ``candidates`` is the ranked retrieval list, so the
    retrieval step can be shown before the verification.
    """
    rows: list[dict[str, Any]] = []
    for index, claim in enumerate(assessment.claims):
        evidence = claim.evidence[0] if claim.evidence else None
        comparisons = claim.metadata.get("comparisons") or []
        decisive_key = {"supported": "entailment", "contradicted": "contradiction"}.get(claim.label)
        decisive = (
            max(comparisons, key=lambda row: float(row.get(decisive_key, 0.0))) if decisive_key and comparisons else None
        )
        if decisive is None:
            decisive = {
                "entailment": max((float(row.get("entailment", 0.0)) for row in comparisons), default=0.0),
                "contradiction": max((float(row.get("contradiction", 0.0)) for row in comparisons), default=0.0),
            }
        rows.append(
            {
                "index": index + 1,
                "claim": claim.claim,
                "label": claim.label,
                "score": round(float(claim.score or 0.0), 4),
                "evidence_title": evidence.title if evidence else "",
                "evidence_snippet": evidence.snippet if evidence else "",
                "entailment": round(float(decisive.get("entailment", 0.0)), 4),
                "contradiction": round(float(decisive.get("contradiction", 0.0)), 4),
                "neutral": round(float(decisive["neutral"]), 4) if "neutral" in decisive else None,
                "compared": len(comparisons),
                "candidates": [
                    {
                        "title": str(item.get("title") or ""),
                        "snippet": str(item.get("snippet") or ""),
                        "similarity": _num(item.get("retrieval_score"), 4),
                    }
                    for item in claim.metadata.get("candidates") or []
                ],
            }
        )
    return rows


def factscore_steps(prefix: str, *, response: str, rows: list[dict[str, Any]], score: float, risk: float,
                    k: int = 5) -> list[dict[str, Any]]:
    """The FActScore process as four blocks: split, retrieve, verify, then the score.

    Shared by the preset replay (``preset.det.factscore``) and the live
    workbench (``viz.factscore``); the prefix picks the wording, so the live
    panel can say that it splits sentences instead of calling a decomposer.
    ``k`` is the scorer's evidence per claim.
    """
    total = len(rows)
    supported = sum(row.get("label") == "supported" for row in rows)
    retrievals = [
        {
            "index": row.get("index", index + 1),
            "fact": row["claim"],
            "candidates": row.get("candidates") or [],
        }
        for index, row in enumerate(rows)
    ]
    labels = {label: tr(f"preset.claim.{label}") for label in ("supported", "contradicted", "unknown")}
    return [
        {
            "type": "fact-split",
            "title": tr(f"{prefix}.step_split"),
            "source": response,
            "facts": [row["claim"] for row in rows],
            "count_label": tr(f"{prefix}.count", n=total),
            "note": tr(f"{prefix}.note_split"),
        },
        {
            "type": "retrieval-list",
            "title": tr(f"{prefix}.step_retrieve"),
            "items": retrievals,
            "note": tr(f"{prefix}.note_retrieve", k=k),
        },
        {
            "type": "claim-table",
            "title": tr(f"{prefix}.step_verify"),
            "rows": rows,
            "labels": labels,
            "unit": tr(f"{prefix}.unit"),
            "note": tr(f"{prefix}.note_verify"),
        },
        {
            "type": "formula",
            "title": tr(f"{prefix}.step_score"),
            "unnumbered": True,
            "lines": [
                tr(f"{prefix}.line_score", supported=supported, total=total, value=_latex_pct(score)),
                tr("viz.formula.factscore_risk", score=f"{score:.3f}", risk=f"{risk:.3f}"),
            ],
            "note": tr(f"{prefix}.note_score", supported=supported, total=total),
        },
    ]


def _latex_pct(value: float) -> str:
    return _pct(value).replace("%", "\\%")


def _factscore_viz(inter: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    claims = list(inter.get("claims") or [])
    if not claims:
        return []
    final = payload.get("final") or {}
    return factscore_steps(
        "viz.factscore",
        response=str(inter.get("response") or ""),
        rows=claims,
        score=_num(final.get("score")),
        risk=_num(final.get("risk")),
        k=int(inter.get("evidence_per_claim") or 5),
    )


def _cove_detector_viz(inter: dict[str, Any]) -> list[dict[str, Any]]:
    raw = inter.get("raw") or {}
    blocks: list[dict[str, Any]] = []
    if raw.get("question_prompt"):
        blocks.append(
            {
                "type": "prompt-view",
                "title": tr("viz.cove_detector.prompt"),
                "text": str(raw["question_prompt"]),
            }
        )
    comparisons = list(raw.get("comparisons") or [])
    if comparisons:
        blocks.append(
            {
                "type": "qa-chain",
                "title": tr("viz.cove_detector.chain"),
                "questions": [
                    {
                        "question": str(row.get("question") or ""),
                        "answer": str(row.get("verification_answer") or ""),
                        "contradiction": _num(row.get("contradiction"), 4),
                        "conflict": bool(row.get("conflict")),
                    }
                    for row in comparisons
                ],
                "note": tr("viz.cove_detector.note"),
            }
        )
    return blocks


def _llm_judge_viz(inter: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    """LLM 评审：给评审模型的提示词、评审原话，以及按评分方式解读后的判定。"""
    raw = inter.get("raw") or {}
    blocks: list[dict[str, Any]] = []
    if raw.get("prompt"):
        blocks.append(
            {
                "type": "prompt-view",
                "title": tr("viz.judge.prompt"),
                "text": str(raw["prompt"]),
                "note": tr("viz.judge.prompt_note"),
            }
        )
    parsed = raw.get("parsed") if isinstance(raw.get("parsed"), dict) else {}
    details = raw.get("risk_details") if isinstance(raw.get("risk_details"), dict) else {}
    mode = str(raw.get("mode") or "binary")
    if mode == "continuous":
        verdict = f"{_num(details.get('value'), 1)} / 100"
        confidence = "—"
    elif mode == "likert":
        verdict = f"{_num(details.get('value'), 1)} / 5"
        confidence = "—"
    else:
        verdict = tr(f"viz.judge.verdict.{details.get('verdict') or parsed.get('verdict') or 'unknown'}")
        confidence = _pct(_num(details.get("confidence"), 4))
    rows = [
        [tr("viz.judge.model"), str(raw.get("judge") or "—")],
        [tr("viz.judge.mode"), tr(f"viz.judge.mode.{mode}")],
        [tr("viz.judge.verdict"), verdict],
        [tr("viz.judge.confidence"), confidence],
        [tr("viz.judge.risk"), f"{_num((payload.get('final') or {}).get('risk'), 3):.3f}"],
    ]
    blocks.append(
        {
            "type": "logit-table",
            "title": tr("viz.judge.table"),
            "columns": [tr("viz.col.metric"), tr("viz.col.value")],
            "rows": rows,
            "note": tr("viz.judge.note"),
        }
    )
    if raw.get("judge_response"):
        blocks.append(
            {
                "type": "prompt-view",
                "title": tr("viz.judge.raw"),
                "text": str(raw["judge_response"]),
            }
        )
    return blocks


def detection_viz(method: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Build preset-style viz blocks for a live detection payload."""
    inter = payload.get("intermediates") or {}
    if method in {"mtp", "lntp"}:
        return _token_probability_viz(method, inter)
    if method == "token_entropy":
        return _token_entropy_viz(inter)
    if method in {"eigenscore", "effective_rank"}:
        return _spectrum_viz(method, inter)
    if method == "exact_match":
        return _exact_match_viz(inter)
    if method == "response_cosine":
        return _cosine_viz(inter)
    if method == "semantic_entropy":
        return _semantic_entropy_viz(inter)
    if method == "selfcheck_ngram":
        return _ngram_viz(inter)
    if method == "selfcheck_nli":
        return _nli_viz(inter)
    if method == "bertscore":
        return _bertscore_viz(inter)
    if method == "p_true":
        return _p_true_viz(inter, payload)
    if method == "factscore":
        return _factscore_viz(inter, payload)
    if method == "cove_detector":
        return _cove_detector_viz(inter)
    if method == "llm_judge":
        return _llm_judge_viz(inter, payload)
    return []


# --------------------------------------------------------------------------- #
# mitigation
# --------------------------------------------------------------------------- #
def _cove_viz(method: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    trace = data.get("trace") or {}
    answers = list(trace.get("answers") or [])
    questions = list(trace.get("questions") or [])
    verify = [
        {"question": str(item.get("question") or ""), "answer": str(item.get("answer") or "")}
        for item in answers
    ] or [{"question": str(question), "answer": ""} for question in questions]
    stages = [
        {
            "stage": "baseline",
            "title": tr("viz.cove.baseline"),
            "content": str(data.get("baseline") or ""),
        },
        {
            "stage": "plan",
            "title": tr("viz.cove.plan"),
            "content": str(trace.get("plan_raw") or ""),
        },
        {"stage": "verify", "title": tr("viz.cove.verify"), "questions": verify},
        {
            "stage": "revise",
            "title": tr("viz.cove.revise"),
            "content": str(data.get("mitigated") or ""),
        },
    ]
    return [
        {
            "type": "qa-chain",
            "title": tr("viz.cove.title"),
            "stages": stages,
            "note": tr("viz.cove.note"),
        }
    ]


def _iti_viz(method: str, data: dict[str, Any], grid: dict[str, Any] | None) -> list[dict[str, Any]]:
    trace = data.get("trace") or {}
    heads = list(trace.get("heads") or [])
    blocks: list[dict[str, Any]] = []
    if grid:
        blocks.append(
            {
                "type": "head-grid",
                "title": tr("viz.iti.grid"),
                "layers": int(grid.get("layers") or 0),
                "heads": int(grid.get("heads") or 0),
                "values": grid.get("values") or [],
                "selected": [[int(head.get("layer") or 0), int(head.get("head") or 0)] for head in heads],
                "format": "percent",
                "note": tr("viz.iti.grid_note"),
            }
        )
    alpha = float(trace.get("alpha") or 0.0)
    rows = [
        [
            f"L{int(head.get('layer') or 0)}",
            f"H{int(head.get('head') or 0)}",
            f"{float(head.get('accuracy') or 0.0):.3f}",
            f"{float(head.get('scale') or 0.0):.3f}",
            f"{alpha * float(head.get('scale') or 0.0):.2f}",
        ]
        for head in heads
    ]
    if rows:
        blocks.append(
            {
                "type": "logit-table",
                "title": tr("viz.iti.table"),
                "columns": [
                    tr("viz.col.layer"),
                    tr("viz.col.head"),
                    tr("viz.col.accuracy"),
                    tr("viz.col.scale"),
                    tr("viz.col.bias"),
                ],
                "rows": rows,
                "note": tr("viz.iti.note", applied=len(rows), available=int(trace.get("heads_available") or 0)),
            }
        )
    return blocks


def _dola_viz(method: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    trace = data.get("trace") or {}
    steps = list(trace.get("steps") or [])
    if not steps:
        return []
    blocks: list[dict[str, Any]] = []
    first = steps[0]
    layer_scores = first.get("layer_scores") or {}
    if layer_scores:
        items = [
            {
                "label": f"L{int(layer)}",
                "value": _num(value, 4),
                "highlight": int(layer) == int(first.get("premature_layer") or -1),
            }
            for layer, value in sorted(layer_scores.items(), key=lambda pair: int(pair[0]))
        ]
        blocks.append(
            {
                "type": "layer-curve",
                "title": tr("viz.dola.curve"),
                "items": items,
                "format": "value2",
                "note": tr("viz.dola.curve_note"),
            }
        )
    rows = [
        [
            str(int(step.get("step") or 0) + 1),
            f"L{int(step.get('premature_layer') or 0)}",
            f"{float(step.get('jsd') or 0.0):.3f}",
            str(step.get("chosen_text") or ""),
        ]
        for step in steps
    ]
    blocks.append(
        {
            "type": "steps-table",
            "title": tr("viz.dola.steps"),
            "columns": [tr("viz.col.step"), tr("viz.col.premature"), tr("viz.col.jsd"), tr("viz.col.token")],
            "rows": rows,
            "note": tr("viz.dola.steps_note"),
        }
    )
    return blocks


def _cad_viz(method: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    trace = data.get("trace") or {}
    steps = list(trace.get("steps") or [])
    if not steps:
        return []
    rows = [
        [
            str(int(step.get("step") or 0) + 1),
            f"{float(step.get('kl_context_vs_no_context') or 0.0):.3f}",
            str(step.get("context_top_text") or step.get("context_top") or ""),
            str(step.get("no_context_top_text") or step.get("no_context_top") or ""),
            str(step.get("chosen_text") or ""),
        ]
        for step in steps
    ]
    return [
        {
            "type": "steps-table",
            "title": tr("viz.cad.steps"),
            "columns": [
                tr("viz.col.step"),
                tr("viz.col.kl"),
                tr("viz.col.context_top"),
                tr("viz.col.no_context_top"),
                tr("viz.col.token"),
            ],
            "rows": rows,
            "note": tr("viz.cad.note"),
        }
    ]


def mitigation_viz(
    method: str,
    data: dict[str, Any],
    *,
    iti_grid: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build preset-style viz blocks for a live mitigation payload."""
    if method == "cove":
        return _cove_viz(method, data)
    if method == "iti":
        return _iti_viz(method, data, iti_grid)
    if method == "dola":
        return _dola_viz(method, data)
    if method == "cad":
        return _cad_viz(method, data)
    return []


# --------------------------------------------------------------------------- #
# detection verdict (the preset-style "结论框")
# --------------------------------------------------------------------------- #
def _metric(label_key: str, value: Any) -> dict[str, str]:
    return {"label": tr(label_key), "value": str(value)}


def detection_verdict(method: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Build the conclusion card: score/risk, prompt/answer, formula, metrics."""
    final = payload.get("final") or {}
    inter = payload.get("intermediates") or {}
    raw = inter.get("raw") or {}
    risk = _num(final.get("risk"), 4)
    score = _num(final.get("score"), 4)
    formula = tr("viz.formula.generic", risk=f"{risk:.3f}")
    metrics: list[dict[str, str]] = []

    if method == "mtp":
        logprob = _num(raw.get("min_logprob"), 4)
        probability = math.exp(max(-20.0, logprob))
        formula = tr(
            "viz.formula.mtp",
            logprob=f"{logprob:.2f}",
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.min_token", raw.get("min_token") or "—"),
            _metric("viz.metric.min_token_prob", _pct(probability)),
            _metric("viz.metric.tokens", raw.get("num_tokens") or len(inter.get("tokens") or [])),
        ]
    elif method == "lntp":
        logprob = _num(raw.get("mean_logprob"), 4)
        formula = tr("viz.formula.lntp", logprob=f"{logprob:.2f}", risk=f"{risk:.3f}")
        metrics = [
            _metric("viz.metric.mean_token_prob", _pct(math.exp(max(-20.0, logprob)))),
            _metric("viz.metric.tokens", raw.get("num_tokens") or len(inter.get("tokens") or [])),
        ]
    elif method == "token_entropy":
        values = list(raw.get("normalized_entropies") or [])
        coverage = list(raw.get("distribution_coverage") or [])
        formula = tr(
            "viz.formula.entropy",
            values=", ".join(f"{value:.2f}" for value in values[:8]),
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.mean_coverage", _pct(sum(coverage) / len(coverage)) if coverage else "—"),
            _metric("viz.metric.max_entropy", _pct(max(values)) if values else "—"),
            _metric("viz.metric.steps", raw.get("num_steps") or len(values)),
        ]
    elif method in {"eigenscore", "effective_rank"}:
        samples = int(inter.get("n_samples") or 0)
        dimension = int(inter.get("hidden_dim") or 0)
        max_rank = max(1, min(samples, dimension)) if samples and dimension else 1
        formula = tr(
            "viz.formula.eigen",
            effective_rank=f"{_num(inter.get('effective_rank')):.3f}",
            max_rank=max_rank,
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.effective_rank", f"{_num(inter.get('effective_rank')):.3f}"),
            _metric("viz.metric.spectral_entropy", f"{_num(inter.get('spectral_entropy')):.3f}"),
            _metric("viz.metric.samples", samples or "—"),
            _metric("viz.metric.layer", inter.get("hidden_state_layer", "—")),
        ]
    elif method == "exact_match":
        matches = list(raw.get("matches") or [])
        matched = sum(1 for value in matches if value)
        total = len(matches)
        formula = tr(
            "viz.formula.exact",
            matched=matched,
            total=total,
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.matched", matched),
            _metric("viz.metric.samples", total),
        ]
    elif method == "response_cosine":
        normalized = list(raw.get("normalized_similarities") or [])
        cosines = list(raw.get("cosine_similarities") or [])
        formula = tr(
            "viz.formula.cosine",
            mean=f"{_num(sum(normalized) / len(normalized)) if normalized else 0.0:.3f}",
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.mean_cosine", f"{_num(sum(cosines) / len(cosines)) if cosines else 0.0:.3f}"),
            _metric("viz.metric.min_cosine", f"{min(cosines):.3f}" if cosines else "—"),
            _metric("viz.metric.max_cosine", f"{max(cosines):.3f}" if cosines else "—"),
            _metric("viz.metric.samples", len(cosines)),
        ]
    elif method == "semantic_entropy":
        entropy = _num(raw.get("semantic_entropy"), 4)
        candidates = int(raw.get("num_candidates") or 0)
        formula = tr(
            "viz.formula.semantic",
            entropy=f"{entropy:.3f}",
            candidates=candidates,
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.semantic_entropy", f"{entropy:.3f}"),
            _metric("viz.metric.clusters", raw.get("num_semantic_sets", "—")),
            _metric("viz.metric.num_candidates", candidates or "—"),
        ]
    elif method == "selfcheck_ngram":
        details = _sentence_details(inter)
        risks = [float(item.get("risk") or 0.0) for item in details]
        unseen = sum(int((item.get("raw") or {}).get("unseen_ngrams") or 0) for item in details)
        formula = tr(
            "viz.formula.sentence_mean",
            kind=tr("viz.metric.sentence_risk"),
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.sentences", len(details)),
            _metric("viz.metric.max_sentence_risk", _pct(max(risks)) if risks else "—"),
            _metric("viz.metric.unseen", unseen),
        ]
    elif method == "selfcheck_nli":
        details = _sentence_details(inter)
        risks = [float(item.get("risk") or 0.0) for item in details]
        contradictions = [
            float((item.get("raw") or {}).get("max_contradiction") or 0.0)
            for item in details
        ]
        formula = tr(
            "viz.formula.sentence_mean",
            kind=tr("viz.metric.contradiction"),
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.sentences", len(details)),
            _metric("viz.metric.max_contradiction", _pct(max(contradictions)) if contradictions else "—"),
            _metric("viz.metric.samples", len(inter.get("samples") or [])),
        ]
    elif method == "bertscore":
        details = _sentence_details(inter)
        supports = [1.0 - float(item.get("risk") or 0.0) for item in details]
        formula = tr(
            "viz.formula.bertscore",
            mean=f"{_num(sum(supports) / len(supports)) if supports else 0.0:.3f}",
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.sentences", len(details)),
            _metric("viz.metric.min_support", _pct(min(supports)) if supports else "—"),
            _metric("viz.metric.max_support", _pct(max(supports)) if supports else "—"),
            _metric("viz.metric.samples", len(inter.get("samples") or [])),
        ]
    elif method == "p_true":
        formula = tr("viz.formula.p_true", score=f"{score:.3f}", risk=f"{risk:.3f}")
        metrics = [
            _metric("viz.metric.p_true", _pct(score)),
            _metric("viz.metric.estimate", raw.get("method") or "—"),
            _metric(
                "viz.metric.brainstormed",
                len(raw.get("brainstormed_answers") or inter.get("samples") or []),
            ),
        ]
    elif method == "factscore":
        claims = int(raw.get("claim_count") or 0)
        supported = _num(raw.get("supported_ratio"), 4)
        formula = tr(
            "viz.formula.factscore",
            supported=int(round(supported * claims)) if claims else 0,
            total=claims,
            ratio=f"{supported:.3f}",
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.supported", _pct(supported)),
            _metric("viz.metric.contradicted", _pct(_num(raw.get("contradicted_ratio"), 4))),
            _metric("viz.metric.claims", claims),
        ]
    elif method == "cove_detector":
        questions = int(raw.get("num_questions") or 0)
        formula = tr(
            "viz.formula.cove_detector",
            conflicts=int(round(risk * questions)) if questions else 0,
            total=questions,
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.conflict_rate", _pct(risk)),
            _metric("viz.metric.questions", questions),
            _metric("viz.metric.verifier", raw.get("verifier") or "—"),
        ]
    elif method == "llm_judge":
        details = raw.get("risk_details") if isinstance(raw.get("risk_details"), dict) else {}
        parsed = raw.get("parsed") if isinstance(raw.get("parsed"), dict) else {}
        mode = str(raw.get("mode") or "binary")
        if mode == "binary":
            judge_value = tr(
                f"viz.judge.verdict.{details.get('verdict') or parsed.get('verdict') or 'unknown'}"
            )
        else:
            judge_value = f"{_num(details.get('value'), 1)}"
        formula = tr("viz.formula.llm_judge", risk=f"{risk:.3f}")
        metrics = [
            _metric("viz.metric.judge_verdict", judge_value),
            _metric(
                "viz.metric.judge_confidence",
                _pct(_num(details.get("confidence"), 4)) if mode == "binary" else tr(f"viz.judge.mode.{mode}"),
            ),
            _metric("viz.metric.judge", str(raw.get("judge") or "—")),
        ]

    return {
        "prompt": str(payload.get("prompt") or ""),
        "response": str(payload.get("response") or ""),
        "score": score,
        "risk": risk,
        "latency_seconds": _num(payload.get("latency_seconds"), 2),
        "verdict": tr("viz.verdict.bad") if risk >= 0.5 else tr("viz.verdict.good"),
        "tone": "bad" if risk >= 0.5 else "good",
        "formula": formula,
        "metrics": metrics,
        "threshold": tr("viz.verdict.threshold", risk=f"{risk:.2f}"),
    }
