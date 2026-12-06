"""Preset scenario builders for the tutorial's mitigation methods.

DoLa/CAD replay the toolkit's *real* decoding math (``dola.jsd``,
``select_premature_layer``, ``apc_mask``, ``contrast_logits``,
``cad.combine_context_logits``, ``distribution_kl``, ``sampling.softmax``,
``prompt.build_cad_prompts``) on canned small-vocabulary logits. CAA/ITI replay
the fit arithmetic (activation mean difference + normalization; bias =
direction × α × scale) on canned activations. CoVe runs the toolkit's real
four-stage chain through a scripted backend. Nothing calls a model or the
network.

Every method is shown as the numbered steps of its backend ``run()`` (same
``viz.<method>.sN`` titles as live results, see ``viz.py``).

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
from hallucination.mitigation.core.prompt import build_cad_prompts
from hallucination.mitigation.core.sampling import softmax
from hallucination.mitigation.methods.cad import combine_context_logits, distribution_kl
from hallucination.mitigation.methods.cove import CoVeMethod
from hallucination.mitigation.methods.dola import (
    apc_mask,
    contrast_logits,
    select_premature_layer,
)
from lang import tr
from viz import kv_table, mit_step, text_view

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
# Shared pieces of the step lists.
# --------------------------------------------------------------------------


def _layer_logit_table(vocab: list[str], mature: list[float], candidates: dict[int, Any]) -> dict[str, Any]:
    """Step 2 of DoLa: every layer the method projects into the vocabulary."""
    rows = [[tr("viz.dola.k_mature")] + [f"{float(value):.2f}" for value in mature]]
    for layer in sorted(candidates):
        rows.append([tr("preset.dola.early_layer", layer=layer)] + [f"{float(value):.2f}" for value in candidates[layer]])
    return {
        "type": "logit-table",
        "columns": [tr("viz.col.layer"), *vocab],
        "rows": rows,
    }


def _trajectory(columns: list[str], rows: list[list[str]], note: str, output: str) -> dict[str, Any]:
    """Last decoding step: the per-token trace followed by the mitigated answer."""
    return {
        "type": "steps-table",
        "columns": columns,
        "rows": rows,
        "note": note,
        "parts": [{**text_view(output), "title": tr("viz.k_output")}],
    }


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
        mit_step(1, "viz.dola.s1", {**text_view(data["baseline_text"]), "note": tr("viz.dola.n1")}),
        mit_step(2, "viz.dola.s2", {**_layer_logit_table(vocab, mature, candidates), "note": tr("viz.dola.n2")}),
        mit_step(3, "viz.dola.s3", {
            "type": "layer-curve",
            "items": jsd_items,
            "format": "value2",
            "lines": [r"$M=\arg\max_{j \in \mathcal{J}} \mathrm{JSD}(q_N \,\|\, q_j)$"],
            "note": tr("viz.dola.curve_note"),
        }),
        mit_step(4, "viz.dola.s4", {
            "type": "logit-table",
            "columns": [
                tr("preset.col.token"),
                tr("preset.dola.col_mature"),
                tr("preset.dola.col_early", layer=selected_layer),
                tr("preset.dola.col_contrast_prob"),
                tr("preset.col.status"),
            ],
            "rows": rows,
            "lines": [
                r"$\mathrm{APC}:\ q_N(x) < \alpha \max_w q_N(w) \Rightarrow -\infty,\ \alpha = 0.1$",
                r"$\hat{p}(x_t) = \mathrm{softmax}\big(\log \mathrm{softmax}(\mathrm{APC}(q_N)) - \log \mathrm{softmax}(q_M)\big)$",
            ],
            "note": data["key_note"].format(baseline=vocab[baseline_token], chosen=vocab[chosen]),
        }),
        mit_step(5, "viz.dola.s5", _trajectory(
            [tr("preset.col.step"), tr("preset.dola.col_baseline_pick"), tr("preset.dola.col_dola_pick"), tr("preset.dola.col_jsd")],
            [["1", vocab[baseline_token], vocab[chosen], f"{jsd_scores[selected_layer]:.3f}"], *data["steps_rest"]],
            tr("preset.dola.steps_note"),
            data["mitigated_text"],
        )),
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
    context_view, no_context_view = build_cad_prompts(data["question"], data["context"])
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
        mit_step(1, "viz.cad.s1", {
            "type": "prompt-view",
            "label": tr("viz.cad.k_ctx_view"),
            "text": context_view,
            "parts": [{"type": "prompt-view", "title": tr("viz.cad.k_noctx_view"), "text": no_context_view}],
            "note": tr("viz.cad.n1"),
        }),
        mit_step(2, "viz.cad.s2", {**text_view(data["baseline_text"]), "note": tr("viz.cad.n2")}),
        mit_step(3, "viz.cad.s3", {
            "type": "logit-table",
            "columns": [tr("preset.col.token"), tr("preset.cad.col_ctx_logit"), tr("preset.cad.col_noctx_logit")],
            "rows": [
                [vocab[index], f"{float(ctx[index]):.2f}", f"{float(noctx[index]):.2f}"]
                for index in range(len(vocab))
            ],
            "note": tr("viz.cad.n3"),
        }),
        mit_step(4, "viz.cad.s4", {
            "type": "logit-table",
            "columns": [
                tr("preset.col.token"),
                tr("preset.cad.col_ctx"),
                tr("preset.cad.col_noctx"),
                tr("preset.cad.col_contrast"),
                tr("preset.col.status"),
            ],
            "rows": rows,
            "lines": [
                r"$\hat{p}(y_t) = \mathrm{softmax}\big((1+\alpha)\,\log p(y_t \mid c, x) - \alpha\,\log p(y_t \mid x)\big),\ \alpha = "
                + f"{alpha:g}$",
            ],
            "note": data["key_note"],
        }),
        mit_step(5, "viz.cad.s5", _trajectory(
            [tr("preset.col.step"), tr("preset.cad.col_pick"), tr("preset.cad.col_kl")],
            [*data["steps_head"], [data["computed_step"], vocab[chosen], f"{kl:.3f}"], *data["steps_tail"]],
            tr("preset.cad.kl_note"),
            data["mitigated_text"],
        )),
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
    vector_norm = float(np.linalg.norm(positive_mean - negative_mean))
    steering = steering / np.linalg.norm(steering)
    dims = [f"d{index + 1}" for index in range(dim)]
    fixed = lambda values: [f"{float(value):+.2f}" for value in values]  # noqa: E731

    viz = [
        mit_step(1, "viz.caa.s1", {
            "type": "pair-view",
            "pairs": data["pairs"],
            "note": tr("viz.caa.n1"),
        }),
        mit_step(2, "viz.caa.s2", {
            "type": "logit-table",
            "columns": [tr("viz.col.metric"), *dims],
            "rows": [
                [tr("preset.caa.row_pos_mean"), *fixed(positive_mean)],
                [tr("preset.caa.row_neg_mean"), *fixed(negative_mean)],
                [tr("preset.caa.row_diff"), *fixed(positive_mean - negative_mean)],
            ],
            "parts": [{
                "type": "logit-table",
                "title": tr("preset.caa.k_settings"),
                **kv_table([
                    [tr("preset.caa.stat_layer"), data["steer_layer"]],
                    [tr("preset.caa.stat_pooling"), "last token"],
                ]),
            }],
            "note": tr("viz.caa.n2"),
        }),
        mit_step(3, "viz.caa.s3", {
            "type": "logit-table",
            "columns": [tr("viz.col.metric"), *dims],
            "rows": [[tr("preset.caa.row_vector"), *fixed(steering)]],
            "lines": [
                r"$v = \dfrac{\overline{a_{+}} - \overline{a_{-}}}{\left\| \overline{a_{+}} - \overline{a_{-}} \right\|},\quad \left\| \overline{a_{+}} - \overline{a_{-}} \right\| = "
                + f"{vector_norm:.3f}$",
            ],
            "note": tr("viz.caa.n3"),
        }),
        mit_step(4, "viz.caa.s4", {
            "type": "logit-table",
            "columns": [tr("preset.caa.col_multiplier"), tr("preset.caa.col_text"), tr("preset.caa.col_assessment")],
            "rows": [
                [str(item["multiplier"]), item["text"], item["note"]]
                for item in data["multiplier_outputs"]
            ],
            "lines": [r"$h_l \leftarrow h_l + \mathrm{multiplier} \cdot v$"],
            "note": tr("preset.caa.outputs_note"),
        }),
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
    pairs = data["pairs"]
    viz = [
        mit_step(1, "viz.iti.s1", {
            "type": "pair-view",
            "pairs": pairs,
            "note": tr("viz.iti.n1"),
        }),
        mit_step(2, "viz.iti.s2", {
            **kv_table([
                [tr("viz.iti.k_samples"), str(len(pairs))],
                [tr("viz.iti.k_grid"), f"{layers} × {heads}"],
                [tr("viz.iti.k_position"), tr("viz.iti.k_position_value")],
            ]),
            "note": tr("viz.iti.n2"),
        }),
        mit_step(3, "viz.iti.s3", {
            "type": "head-grid",
            "layers": layers,
            "heads": heads,
            "values": values,
            "selected": [[layer, head] for layer, head, _acc, _scale in selected],
            "format": "percent",
            "note": tr("preset.iti.grid_note"),
        }),
        mit_step(4, "viz.iti.s4", {
            "type": "logit-table",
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
            "lines": [r"$\mathrm{bias} = \alpha\, \sigma^h_l\, \theta^h_l,\ \alpha = " + f"{alpha:g}$"],
            "note": tr("preset.iti.table_note"),
        }),
        mit_step(5, "viz.iti.s5", {**text_view(data["mitigated_text"]), "note": tr("viz.iti.n5_preset")}),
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

    questions = [
        {"question": item["question"], "answer": item["answer"]} for item in trace["answers"]
    ]
    viz = [
        mit_step(1, "viz.cove.s1", {**text_view(trace["baseline"]), "note": tr("viz.cove.n1")}),
        mit_step(2, "viz.cove.s2", {
            "type": "prompt-view",
            "text": trace["plan_raw"],
            "note": tr("viz.cove.n2", n=len(trace["questions"])),
        }),
        mit_step(3, "viz.cove.s3", {
            "type": "qa-chain",
            "questions": questions,
            "note": tr("viz.cove.n3", n=len(questions)),
        }),
        mit_step(4, "viz.cove.s4", {
            **text_view(payload["response"]),
            "note": tr("viz.cove.n4_preset", calls=payload["cost"].get("calls", "?")),
        }),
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
        list(payload["warnings"]) + [tr("preset.cove.chain_note")],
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
