from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import numpy as np

from hallucination.mitigation.core.contracts import GenerationRequest, MitigationReport
from hallucination.mitigation.core.errors import GenerationError, UnsupportedModelError
from hallucination.mitigation.core.sampling import log_softmax, sample_token, softmax


@dataclass
class DoLaConfig:
    candidate_premature_layers: list[int] | None = None
    mature_layer: int | None = None
    relative_top: float = 0.1
    post_softmax: bool = True
    official_compat: bool = False
    baseline: bool = True

    def __post_init__(self) -> None:
        if not 0.0 <= self.relative_top <= 1.0:
            raise ValueError("relative_top must be in [0, 1]")
        if self.candidate_premature_layers is not None:
            if not self.candidate_premature_layers:
                raise ValueError("candidate_premature_layers must be non-empty")
            if any(layer < 0 for layer in self.candidate_premature_layers):
                raise ValueError("candidate layers must be >= 0")


def default_candidate_layers(num_layers: int) -> list[int]:
    if num_layers >= 32:
        return list(range(16, num_layers, 2))
    if num_layers >= 20:
        return list(range(10, num_layers, 2))
    return list(range(max(1, num_layers // 2), num_layers, 1))


_TRACE_TOP_TOKENS = 5  # contrast-distribution candidates kept per decoding step
_TRACE_PRUNED_TOKENS = 3  # APC-pruned tokens kept per decoding step (highest mature probability)
_TRACE_PRUNE_POOL = 32  # mature-probability pool searched for the pruned tokens (argpartition, O(V))


def jsd(mature: np.ndarray, premature: np.ndarray) -> float:
    p = softmax(mature)
    q = softmax(premature)
    m = 0.5 * (p + q)
    eps = 1e-12
    kl_p = np.sum(p * (np.log(p + eps) - np.log(m + eps)))
    kl_q = np.sum(q * (np.log(q + eps) - np.log(m + eps)))
    return float(0.5 * (kl_p + kl_q))


def select_premature_layer(
    mature: np.ndarray, candidates: dict[int, np.ndarray]
) -> tuple[int, dict[int, float]]:
    if not candidates:
        raise ValueError("at least one candidate layer is required")
    scores = {layer: jsd(mature, logits) for layer, logits in candidates.items()}
    best = max(scores, key=scores.get)
    return int(best), {int(layer): float(value) for layer, value in scores.items()}


def apc_mask(logits: np.ndarray, relative_top: float) -> np.ndarray:
    values = np.asarray(logits, dtype=np.float64).copy()
    if relative_top <= 0.0:
        return values
    threshold = float(np.max(values)) + float(np.log(relative_top))
    values[values < threshold] = -np.inf
    return values


def contrast_logits(
    mature: np.ndarray,
    premature: np.ndarray,
    *,
    relative_top: float = 0.1,
    post_softmax: bool = True,
    official_compat: bool = False,
) -> np.ndarray:
    mature_masked = apc_mask(mature, relative_top)
    if official_compat:
        # The official generation path subtracts premature log-probs from raw mature logits.
        base = log_softmax(premature)
        values = mature_masked - base
    else:
        values = log_softmax(mature_masked) - log_softmax(premature)
    if post_softmax:
        values = log_softmax(values)
    return values


def _trace_candidate(
    index: int,
    engine: Any,
    *,
    mature_logits: np.ndarray,
    premature_logits: np.ndarray,
    mature_probabilities: np.ndarray,
    probabilities: np.ndarray,
) -> dict[str, Any]:
    """One vocabulary token as the per-step trace lists it: its text, the raw mature / premature logits
    behind the contrast, and its probability under each distribution."""
    return {
        "token": int(index),
        "text": engine.decode([int(index)]),
        "mature_logit": float(mature_logits[int(index)]),
        "premature_logit": float(premature_logits[int(index)]),
        "mature_probability": float(mature_probabilities[int(index)]),
        "contrast_probability": float(probabilities[int(index)]),
    }


class DoLaMethod:
    name = "dola"

    def run(
        self, engine: Any, request: GenerationRequest, config: DoLaConfig | None = None
    ) -> MitigationReport:
        config = config or DoLaConfig()
        started = time.perf_counter()
        baseline = None
        baseline_cost: dict[str, Any] | None = None
        if config.baseline:
            baseline_out = engine.generate_text(request)
            baseline = baseline_out.text
            baseline_cost = baseline_out.cost

        prompt_ids = engine.encode(request.prompt)
        prefill = engine.prefill(prompt_ids, output_hidden_states=True)
        if prefill.hidden_states is None:
            raise UnsupportedModelError(
                "DoLa requires output_hidden_states from the model"
            )
        num_layers = engine.num_layers
        mature_layer = (
            num_layers if config.mature_layer is None else int(config.mature_layer)
        )
        if mature_layer > num_layers:
            raise UnsupportedModelError(
                f"mature_layer={mature_layer} exceeds num_layers={num_layers}"
            )
        candidates = config.candidate_premature_layers or default_candidate_layers(
            num_layers
        )
        candidates = [layer for layer in candidates if layer < mature_layer]
        if not candidates:
            raise UnsupportedModelError("no valid candidate layers below mature_layer")

        rng = np.random.default_rng(request.seed)
        generated: list[int] = []
        trace_steps: list[dict[str, Any]] = []
        finish_reason = "length"
        hidden_states = prefill.hidden_states
        mature_logits = engine.project_layer(hidden_states, mature_layer)
        candidate_logits = {
            layer: engine.project_layer(hidden_states, layer) for layer in candidates
        }
        premature_layer, scores = select_premature_layer(
            mature_logits, candidate_logits
        )
        logits = contrast_logits(
            mature_logits,
            candidate_logits[premature_layer],
            relative_top=config.relative_top,
            post_softmax=config.post_softmax,
            official_compat=config.official_compat,
        )

        for step in range(request.max_new_tokens):
            # Per-step contrast distribution (viz only): the tokens the method
            # chose between, and what plain mature-layer decoding would pick.
            probabilities = softmax(logits)
            mature_probabilities = softmax(mature_logits)
            ranked = np.argsort(probabilities)[::-1][:_TRACE_TOP_TOKENS]
            token = sample_token(
                logits,
                do_sample=request.do_sample,
                temperature=request.temperature,
                top_p=request.top_p,
                top_k=request.top_k,
                repetition_penalty=request.repetition_penalty,
                generated_ids=generated,
                rng=rng,
            )
            trace_step: dict[str, Any] = {
                "step": step,
                "premature_layer": premature_layer,
                "jsd": scores[premature_layer],
                "layer_scores": {int(layer): float(value) for layer, value in scores.items()},
                "chosen_token": token,
                "chosen_text": engine.decode([int(token)]),
                "chosen_probability": float(probabilities[int(token)]),
                "baseline_token": int(np.argmax(mature_logits)),
                "baseline_text": engine.decode([int(np.argmax(mature_logits))]),
                "baseline_probability": float(
                    probabilities[int(np.argmax(mature_logits))]
                ),
                "mature_baseline_probability": float(np.max(mature_probabilities)),
                "top_tokens": [
                    {
                        "token": int(index),
                        "text": engine.decode([int(index)]),
                        "probability": float(probabilities[int(index)]),
                    }
                    for index in ranked
                ],
            }
            # Raw layer logits behind the contrast distribution (viz only; the
            # sampling above is unchanged): every candidate layer's logits for
            # the shown tokens at the first step, and per step the mature /
            # premature logits of those tokens plus the strongest ones APC removed.
            pruned_mask = np.isneginf(apc_mask(mature_logits, config.relative_top))
            premature_logits = candidate_logits[premature_layer]
            # Tokens that survived APC in the contrast ranking, plus the two the step compares
            # (the mature-layer argmax and the picked token); pruned ones are listed separately.
            shown = sorted(
                {
                    *(int(index) for index in ranked if not pruned_mask[index]),
                    trace_step["baseline_token"],
                    int(token),
                },
                key=lambda index: -probabilities[index],
            )
            views = {
                index: _trace_candidate(
                    index,
                    engine,
                    mature_logits=mature_logits,
                    premature_logits=premature_logits,
                    mature_probabilities=mature_probabilities,
                    probabilities=probabilities,
                )
                for index in shown
            }
            trace_step["candidates"] = [
                {**views[index], "pruned": bool(pruned_mask[index])} for index in shown
            ]
            pool_size = min(_TRACE_PRUNE_POOL, mature_probabilities.shape[-1] - 1)
            pool = (
                np.argpartition(mature_probabilities, -pool_size)[-pool_size:]
                if pool_size > 0
                else np.arange(mature_probabilities.shape[-1])
            )
            pruned = [int(index) for index in pool if pruned_mask[index]]
            pruned.sort(key=lambda index: -mature_probabilities[index])
            trace_step["pruned_tokens"] = [
                _trace_candidate(
                    index,
                    engine,
                    mature_logits=mature_logits,
                    premature_logits=premature_logits,
                    mature_probabilities=mature_probabilities,
                    probabilities=probabilities,
                )
                for index in pruned[:_TRACE_PRUNED_TOKENS]
            ]
            if not trace_steps:
                # First step only: the per-layer logit table the workbench shows.
                trace_step["layer_table"] = {
                    "tokens": shown,
                    "rows": [
                        {
                            "layer": int(mature_layer),
                            "logits": [float(mature_logits[index]) for index in shown],
                        },
                        *[
                            {
                                "layer": int(layer),
                                "logits": [float(candidate_logits[layer][index]) for index in shown],
                            }
                            for layer in candidates
                        ],
                    ],
                }
            trace_steps.append(trace_step)
            if engine.eos_token_id is not None and token == engine.eos_token_id:
                finish_reason = "eos"
                break
            out = engine.step(prefill.state, token, output_hidden_states=True)
            generated.append(token)
            hidden_states = out.hidden_states
            if hidden_states is None:
                raise UnsupportedModelError(
                    "DoLa requires output_hidden_states at every step"
                )
            mature_logits = engine.project_layer(hidden_states, mature_layer)
            candidate_logits = {
                layer: engine.project_layer(hidden_states, layer)
                for layer in candidates
            }
            premature_layer, scores = select_premature_layer(
                mature_logits, candidate_logits
            )
            logits = contrast_logits(
                mature_logits,
                candidate_logits[premature_layer],
                relative_top=config.relative_top,
                post_softmax=config.post_softmax,
                official_compat=config.official_compat,
            )

        response = engine.decode(generated)
        if not response:
            raise GenerationError("DoLa produced an empty response")
        elapsed = time.perf_counter() - started
        distribution: dict[int, int] = {}
        for item in trace_steps:
            layer = int(item["premature_layer"])
            distribution[layer] = distribution.get(layer, 0) + 1
        return MitigationReport(
            method=self.name,
            prompt=request.prompt,
            baseline=baseline,
            response=response,
            context=request.context,
            trace={
                "steps": trace_steps,
                "premature_layer_distribution": distribution,
                "finish_reason": finish_reason,
                "mature_layer": mature_layer,
                "candidate_premature_layers": candidates,
                "relative_top": config.relative_top,
                "post_softmax": config.post_softmax,
                "official_compat": config.official_compat,
            },
            warnings=[
                "DoLa changes decoding only; it does not guarantee factual correctness.",
                "Layer buckets are presets and must be validated on your model/data.",
            ],
            cost={
                "latency_seconds": round(elapsed, 4),
                "generated_tokens": len(generated),
                "forward_passes": 1 + len(generated),
                "baseline": baseline_cost,
            },
            provenance={
                "method": self.name,
                "model": engine.fingerprint(),
                "seed": request.seed,
                "generation": {
                    "max_new_tokens": request.max_new_tokens,
                    "do_sample": request.do_sample,
                    "temperature": request.temperature,
                    "top_p": request.top_p,
                    "top_k": request.top_k,
                },
            },
        )
