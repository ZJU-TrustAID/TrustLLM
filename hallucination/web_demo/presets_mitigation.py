"""Preset scenario builders for the tutorial's mitigation methods.

DoLa/CAD replay the toolkit's *real* decoding math (``dola.jsd``,
``select_premature_layer``, ``apc_mask``, ``contrast_logits``,
``cad.combine_context_logits``, ``distribution_kl``, ``sampling.softmax``) on
canned small-vocabulary logits. CoVe runs the toolkit's real four-stage chain
through a scripted backend. Nothing calls a model or the network.

The canned data (vocabularies, logits, texts, token marks) and the
scenario-specific narratives — including templates filled with computed
values — come from the content pack of the current language
(``static/content/{lang}/scenarios.json`` → ``mitigation``). Generic titles,
column names and statuses go through ``lang.tr`` (ENGLISH_VERSION.md §4).
"""
from __future__ import annotations

from typing import Any

import numpy as np

from content import content
from hallucination.mitigation.backends.callable import CallableBackend
from hallucination.mitigation.core.contracts import GenerationRequest
from hallucination.mitigation.core.sampling import softmax
from hallucination.mitigation.methods.cad import combine_context_logits, distribution_kl
from hallucination.mitigation.methods.cove import CoVeMethod
from hallucination.mitigation.methods.dola import (
    apc_mask,
    contrast_logits,
    select_premature_layer,
)
from lang import tr

# Scenarios each mitigation method demonstrates (identifiers are language neutral).
METHOD_SCENARIOS = {
    "dola": {"hallucinated"},
    "cad": {"conflict"},
    "caa": {"hallucinated"},
    "iti": {"hallucinated"},
    "cove": {"hallucinated"},
}


def _method(name: str) -> dict[str, Any]:
    """Canned data of one mitigation method in the current language."""
    return content("scenarios")["mitigation"][name]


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


def _metric(label: str, value: str) -> dict[str, str]:
    return {"label": label, "value": value}


def _marks(chunks: list[list[str]], *, chosen: str | None = None) -> dict[str, Any]:
    """chunks from the content pack: (text, cls, tip); cls is "good" (correct) or "risk".
    A chunk whose text is "{chosen}" stands for the token the method actually picked."""

    return {
        "tokens": [{"text": chosen if text == "{chosen}" else text, "cls": cls, "tip": tip} for text, cls, tip in chunks],
        "legend": [
            {"cls": "risk", "label": tr("preset.legend.hallucinated")},
            {"cls": "good", "label": tr("preset.legend.correct")},
        ],
    }


def _payload(
    method_key: str,
    scenario_id: str,
    prompt: str,
    baseline_text: str,
    mitigated_text: str,
    baseline_note: str,
    mitigated_note: str,
    viz: list[dict[str, Any]],
    token_marks: dict[str, Any] | None,
    warnings: list[str],
    context: str | None = None,
) -> dict[str, Any]:
    return _jsonable({
        "method": method_key,
        "scenario": scenario_id,
        "prompt": prompt,
        "context": context,
        "compare": {
            "cards": [
                {
                    "title": tr("preset.mit.baseline_title"),
                    "text": baseline_text,
                    "tone": "bad",
                    "verdict": baseline_note,
                    "metrics": [],
                    "active": False,
                },
                {
                    "title": tr("preset.mit.mitigated_title"),
                    "text": mitigated_text,
                    "tone": "good",
                    "verdict": mitigated_note,
                    "metrics": [],
                    "active": True,
                },
            ],
            "threshold_note": tr("preset.steering_warning"),
        },
        "token_marks": token_marks,
        "method_scores": [],
        "viz": viz,
        "warnings": warnings + [tr("preset.steering_warning")],
        "metadata": {"source": "preset", "mechanism": method_key},
    })


def _percent(probability: float) -> str:
    return f"{float(probability) * 100:.1f}%"


# --------------------------------------------------------------------------
# DoLa: real layer-contrast math on a canned small vocabulary.
# --------------------------------------------------------------------------


def _build_dola(scenario_id: str) -> dict[str, Any]:
    data = _method("dola")
    vocab = data["vocab"]
    mature = np.array(data["mature"])
    candidates = {int(layer): np.array(logits) for layer, logits in data["candidates"].items()}
    selected_layer, jsd_scores = select_premature_layer(mature, candidates)
    premature = candidates[selected_layer]
    masked = apc_mask(mature, relative_top=0.1)
    contrast = contrast_logits(mature, premature, relative_top=0.1, post_softmax=True)
    probs = softmax(contrast)
    chosen = int(np.argmax(probs))
    baseline_token = int(np.argmax(mature))

    jsd_items = [
        {"label": tr("preset.dola.early_layer", layer=layer), "value": score, "highlight": layer == selected_layer}
        for layer, score in jsd_scores.items()
    ]
    rows = []
    for index, token in enumerate(vocab):
        if masked[index] == -np.inf:
            status = tr("preset.dola.status_pruned")
        elif index == chosen:
            status = tr("preset.status.chosen_contrast")
        elif index == baseline_token:
            status = tr("preset.dola.status_baseline")
        else:
            status = ""
        rows.append([
            token,
            f"{float(mature[index]):.2f}",
            f"{float(premature[index]):.2f}",
            _percent(probs[index]),
            status,
        ])

    viz = [
        {
            "type": "layer-curve",
            "title": tr("preset.dola.jsd_title"),
            "items": jsd_items,
            "format": "value2",
            "note": tr("preset.dola.jsd_note"),
        },
        {
            "type": "logit-table",
            "title": tr("preset.dola.table_title", layer=selected_layer),
            "columns": [
                tr("preset.col.token"),
                tr("preset.dola.col_mature"),
                tr("preset.dola.col_early", layer=selected_layer),
                tr("preset.dola.col_contrast_prob"),
                tr("preset.col.status"),
            ],
            "rows": rows,
            "note": data["key_note"].format(baseline=vocab[baseline_token], chosen=vocab[chosen]),
        },
        {
            "type": "steps-table",
            "title": tr("preset.dola.steps_title"),
            "columns": [
                tr("preset.col.step"),
                tr("preset.dola.col_baseline_pick"),
                tr("preset.dola.col_dola_pick"),
                tr("preset.dola.col_jsd"),
            ],
            "rows": [["1", vocab[baseline_token], vocab[chosen], f"{jsd_scores[selected_layer]:.3f}"], *data["steps_rest"]],
            "note": tr("preset.dola.steps_note"),
        },
    ]
    token_marks = {
        "baseline": _marks(data["marks_baseline"]),
        "mitigated": _marks(data["marks_mitigated"], chosen=vocab[chosen]),
    }
    return _payload(
        "dola",
        scenario_id,
        data["prompt"],
        data["baseline_text"],
        data["mitigated_text"],
        data["baseline_note"].format(baseline=vocab[baseline_token]),
        data["mitigated_note"].format(chosen=vocab[chosen], percent=_percent(probs[chosen])),
        viz,
        token_marks,
        [data["warning"]],
    )


# --------------------------------------------------------------------------
# CAD: real context-contrast math on a canned vocabulary (knowledge-conflict scenario).
# --------------------------------------------------------------------------


def _build_cad(scenario_id: str) -> dict[str, Any]:
    data = _method("cad")[scenario_id]
    vocab = data["vocab"]
    ctx = np.array(data["ctx"])
    noctx = np.array(data["noctx"])
    alpha = data["alpha"]
    combined = combine_context_logits(ctx, noctx, alpha=alpha)
    probs = softmax(combined)
    chosen = int(np.argmax(probs))
    baseline_token = int(np.argmax(ctx))
    kl = distribution_kl(softmax(ctx), softmax(noctx))
    rows = [
        [
            vocab[index],
            _percent(softmax(ctx)[index]),
            _percent(softmax(noctx)[index]),
            _percent(probs[index]),
            tr("preset.status.chosen_contrast") if index == chosen
            else (tr("preset.status.baseline") if index == baseline_token else ""),
        ]
        for index in range(len(vocab))
    ]
    viz = [
        {
            "type": "logit-table",
            "title": tr("preset.cad.key_title", alpha=alpha),
            "columns": [
                tr("preset.col.token"),
                tr("preset.cad.col_ctx"),
                tr("preset.cad.col_noctx"),
                tr("preset.cad.col_contrast"),
                tr("preset.col.status"),
            ],
            "rows": rows,
            "note": data["key_note"],
        },
        {
            "type": "steps-table",
            "title": tr("preset.cad.kl_title"),
            "columns": [tr("preset.col.step"), tr("preset.cad.col_pick"), tr("preset.cad.col_kl")],
            "rows": [
                *data["steps_head"],
                [data["computed_step"], vocab[chosen], f"{kl:.3f}"],
                *data["steps_tail"],
            ],
            "note": tr("preset.cad.kl_note"),
        },
    ]
    token_marks = {
        "baseline": _marks(data["marks_baseline"]),
        "mitigated": _marks(data["marks_mitigated"], chosen=vocab[chosen]),
    }
    return _payload(
        "cad",
        scenario_id,
        data["prompt"],
        data["baseline_text"],
        data["mitigated_text"],
        data["baseline_note"],
        data["mitigated_note"].format(chosen=vocab[chosen], percent=_percent(probs[chosen])),
        viz,
        token_marks,
        [data["warning"]],
        context=data["context"],
    )


# --------------------------------------------------------------------------
# CAA: replay of the fit math (activation mean-difference + normalization).
# --------------------------------------------------------------------------


def _build_caa(scenario_id: str) -> dict[str, Any]:
    data = _method("caa")
    rng = np.random.default_rng(data["seed"])
    dim = data["dim"]
    positive_mean = rng.normal(size=dim) + np.array(data["offset"])
    negative_mean = rng.normal(size=dim)
    steering = positive_mean - negative_mean
    steering = steering / np.linalg.norm(steering)
    vector_norm = float(np.linalg.norm(positive_mean - negative_mean))

    viz = [
        {
            "type": "pair-view",
            "title": tr("preset.caa.pairs_title"),
            "pairs": data["pairs"],
            "stats": [
                _metric(tr("preset.caa.stat_layer"), data["steer_layer"]),
                _metric(tr("preset.caa.stat_norm"), f"{vector_norm:.3f}"),
                _metric(tr("preset.caa.stat_pooling"), "last token"),
            ],
            "note": tr("preset.caa.pairs_note"),
        },
        {
            "type": "logit-table",
            "title": tr("preset.caa.outputs_title"),
            "columns": ["multiplier", tr("preset.caa.col_text"), tr("preset.caa.col_assessment")],
            "rows": [
                [str(item["multiplier"]), item["text"], item["note"]]
                for item in data["multiplier_outputs"]
            ],
            "note": tr("preset.caa.outputs_note"),
        },
    ]
    steered = next(item for item in data["multiplier_outputs"] if item["multiplier"] == 1.0)
    token_marks = {
        "baseline": _marks(data["marks_baseline"]),
        "mitigated": _marks(data["marks_mitigated"]),
    }
    return _payload(
        "caa",
        scenario_id,
        data["prompt"],
        data["baseline_text"],
        steered["text"],
        data["baseline_note"],
        data["mitigated_note"].format(norm=f"{vector_norm:.2f}"),
        viz,
        token_marks,
        [data["warning"]],
    )


# --------------------------------------------------------------------------
# ITI: canned layer×head probe grid + real bias-injection arithmetic.
# --------------------------------------------------------------------------


def _build_iti(scenario_id: str) -> dict[str, Any]:
    data = _method("iti")
    rng = np.random.default_rng(data["seed"])
    layers, heads = data["layers"], data["heads"]
    low, high = data["base_range"]
    base = rng.uniform(low, high, size=(layers, heads))
    selected = data["selected"]
    for layer, head, accuracy, _scale in selected:
        base[layer][head] = accuracy
    values = [[round(float(value), 3) for value in row] for row in base]
    alpha = data["alpha"]
    viz = [
        {
            "type": "head-grid",
            "title": tr("preset.iti.grid_title"),
            "layers": layers,
            "heads": heads,
            "values": values,
            "selected": [[layer, head] for layer, head, _acc, _scale in selected],
            "format": "percent",
            "note": tr("preset.iti.grid_note"),
        },
        {
            "type": "logit-table",
            "title": tr("preset.iti.table_title", count=len(selected), alpha=alpha),
            "columns": [
                tr("preset.col.layer"),
                tr("preset.col.head"),
                tr("preset.iti.col_accuracy"),
                "scale",
                tr("preset.iti.col_bias"),
            ],
            "rows": [
                [f"L{layer}", f"H{head}", f"{accuracy:.2f}", f"{scale:.2f}", f"{alpha * scale:.1f}"]
                for layer, head, accuracy, scale in selected
            ],
            "note": tr("preset.iti.table_note"),
        },
    ]
    token_marks = {
        "baseline": _marks(data["marks_baseline"]),
        "mitigated": _marks(data["marks_mitigated"]),
    }
    return _payload(
        "iti",
        scenario_id,
        data["prompt"],
        data["baseline_text"],
        data["mitigated_text"],
        data["baseline_note"],
        data["mitigated_note"].format(count=len(selected)),
        viz,
        token_marks,
        [data["warning"]],
    )


# --------------------------------------------------------------------------
# CoVe: the toolkit's real four-stage chain on a scripted backend.
# --------------------------------------------------------------------------


def _build_cove(scenario_id: str) -> dict[str, Any]:
    data = _method("cove")
    backend = CallableBackend(list(data["responses"]))
    request = GenerationRequest(prompt=data["prompt"], max_new_tokens=64)
    report = CoVeMethod().run(backend, request, None)
    payload = report.to_dict()
    trace = payload["trace"]
    # Latency seconds vary run to run; drop them so the payload stays deterministic.
    for stage in trace.get("stage_costs", []):
        stage.pop("seconds", None)
    payload["cost"].pop("latency_seconds", None)
    for stage in payload["cost"].get("stage_costs", []):
        stage.pop("seconds", None)

    viz = [
        {
            "type": "qa-chain",
            "title": tr("preset.cove.chain_title"),
            "stages": [
                {"stage": "baseline", "title": tr("preset.cove.stage_baseline"), "content": trace["baseline"]},
                {"stage": "plan", "title": tr("preset.cove.stage_plan"), "content": trace["plan_raw"]},
                {
                    "stage": "verify",
                    "title": tr("preset.cove.stage_verify"),
                    "questions": trace["answers"],
                },
                {"stage": "revise", "title": tr("preset.cove.stage_revise"), "content": payload["response"]},
            ],
            "note": tr("preset.cove.chain_note"),
        },
    ]
    token_marks = {
        "baseline": _marks(data["marks_baseline"]),
        "mitigated": _marks(data["marks_mitigated"]),
    }
    result = _payload(
        "cove",
        scenario_id,
        payload["prompt"],
        payload["baseline"] or "",
        payload["response"],
        data["baseline_note"],
        data["mitigated_note"].format(count=len(trace["answers"])),
        viz,
        token_marks,
        list(payload["warnings"]) + [data["call_note"].format(calls=payload["cost"].get("calls", "?"))],
    )
    result["metadata"]["trace"] = trace
    result["metadata"]["cost"] = payload["cost"]
    result["metadata"]["provenance"] = payload["provenance"]
    return result


BUILDERS = {
    "dola": _build_dola,
    "cad": _build_cad,
    "caa": _build_caa,
    "iti": _build_iti,
    "cove": _build_cove,
}


def run_mitigation_method(method_key: str, scenario_id: str) -> dict[str, Any]:
    """Preset result of one (mitigation method, scenario) in the current language (no model calls)."""
    builder = BUILDERS.get(method_key)
    if builder is None:
        raise ValueError(tr("error.preset_mitigation_missing", method=method_key))
    catalog = METHOD_SCENARIOS[method_key]
    if scenario_id not in catalog:
        raise ValueError(tr("error.unsupported_scenario", method=method_key, scenario=scenario_id))
    return builder(scenario_id)
