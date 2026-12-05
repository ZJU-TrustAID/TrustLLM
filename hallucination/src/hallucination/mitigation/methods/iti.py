from __future__ import annotations

import importlib.util
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from hallucination.mitigation.core.artifacts import ITIArtifact, ITIHead
from hallucination.mitigation.core.contracts import GenerationRequest, MitigationReport
from hallucination.mitigation.core.errors import (
    ConfigError,
    GenerationError,
    MissingDependencyError,
    UnsupportedModelError,
)
from hallucination.mitigation.core.prompt import render_pair
from hallucination.mitigation.engine.hooks import (
    HookManager,
    ITIHeadHook,
    find_attention_output_projection,
    find_decoder_layers,
)


@dataclass
class ITIConfig:
    top_k: int = 48
    alpha: float = 15.0
    position: str = "generated"
    chat: bool = False
    baseline: bool = True
    bake: bool = False
    # ---- fitting protocol ("official" mirrors honest_llama validate_2fold) ----
    protocol: str = "simple"  # "simple" (single split) | "official" (K-fold by question)
    num_folds: int = 2
    val_ratio: float = 0.2
    use_center_of_mass: bool = False
    use_random_dir: bool = False
    scale_tuning_texts: list[str] | None = None  # separate projection-std bank

    def __post_init__(self) -> None:
        if self.top_k < 1:
            raise ValueError("top_k must be positive")
        if self.alpha < 0:
            raise ValueError("alpha must be >= 0")
        if self.position not in {"generated", "all"}:
            raise ValueError("position must be 'generated' or 'all'")
        if self.protocol not in {"simple", "official"}:
            raise ValueError("protocol must be 'simple' or 'official'")
        if self.protocol == "official":
            if self.num_folds < 2:
                raise ValueError("official protocol requires num_folds >= 2")
            if not 0.0 < self.val_ratio < 1.0:
                raise ValueError("val_ratio must be in (0, 1)")


def _emit(progress: Callable[[str], None] | None, message: str) -> None:
    """Optional fitting-progress sink (silent when None)."""
    if progress is not None:
        progress(message)


def collect_head_activations(
    engine: Any, texts: list[str], progress: Callable[[str], None] | None = None
) -> np.ndarray:
    """Collect last-content-token head activations with shape [n, layers, heads, head_dim]."""
    layers = find_decoder_layers(engine.model)
    captures: dict[int, list[np.ndarray]] = {index: [] for index in range(len(layers))}
    current = {"index": -1}
    manager = HookManager()
    for index, layer in enumerate(layers):
        projection = find_attention_output_projection(layer)

        def make_hook(layer_index: int):
            def hook(module: Any, args: Any) -> None:
                if not args:
                    return
                tensor = args[0]
                if hasattr(tensor, "detach"):
                    position = current["index"]
                    captures[layer_index].append(
                        tensor[0, position].detach().float().cpu().numpy()
                    )
                return

            return hook

        manager.add(projection, make_hook(index), pre_hook=True)
    manager.active = True
    try:
        for index, text in enumerate(texts):
            current["index"] = (
                engine.activation_index(text) if hasattr(engine, "activation_index") else -1
            )
            engine.forward_text(text, output_hidden_states=False)
            if progress is not None and (index + 1) % 32 == 0:
                progress(f"收集逐头激活 {index + 1}/{len(texts)}")
    finally:
        manager.remove()
    if progress is not None:
        progress(f"激活收集完成：{len(texts)} 条文本")
    num_heads = engine.num_heads
    head_dim = engine.head_dim
    arrays = []
    for index in range(len(layers)):
        if len(captures[index]) != len(texts):
            raise UnsupportedModelError(
                f"failed to capture activations for layer {index}"
            )
        selected = np.stack(
            [item.reshape(num_heads, head_dim) for item in captures[index]]
        )
        arrays.append(selected)
    return np.stack(arrays, axis=1)


def _split_indices(
    samples: list[dict[str, Any]], seed: int = 42
) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    if all("question" in sample for sample in samples):
        questions = sorted({str(sample["question"]) for sample in samples})
        rng.shuffle(questions)
        cutoff = max(1, int(len(questions) * 0.8))
        train_questions = set(questions[:cutoff])
        train = np.array(
            [
                i
                for i, sample in enumerate(samples)
                if str(sample["question"]) in train_questions
            ]
        )
        val = np.array(
            [
                i
                for i, sample in enumerate(samples)
                if str(sample["question"]) not in train_questions
            ]
        )
        if val.size == 0:
            val = train
        return train, val
    indices = np.arange(len(samples))
    rng.shuffle(indices)
    cutoff = max(1, int(len(indices) * 0.8))
    return indices[:cutoff], indices[cutoff:] if cutoff < len(indices) else indices[
        :cutoff
    ]


def _fit_probes(
    activations: np.ndarray,
    labels_array: np.ndarray,
    train: np.ndarray,
    val: np.ndarray,
    progress: Callable[[str], None] | None = None,
    label: str = "",
) -> list[tuple[float, int, int, np.ndarray]]:
    """Fit one logistic probe per (layer, head); rank by validation accuracy.

    Each candidate carries the normalized probe direction; heads with a
    zero-norm coefficient are skipped.
    """
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import accuracy_score

    candidates: list[tuple[float, int, int, np.ndarray]] = []
    for layer in range(activations.shape[1]):
        _emit(progress, f"{label}拟合逐头探针 {layer + 1}/{activations.shape[1]} 层")
        for head in range(activations.shape[2]):
            features = activations[:, layer, head, :]
            clf = LogisticRegression(max_iter=1000)
            clf.fit(features[train], labels_array[train])
            predictions = clf.predict(features[val])
            accuracy = float(accuracy_score(labels_array[val], predictions))
            direction = np.asarray(clf.coef_[0], dtype=np.float32)
            norm = float(np.linalg.norm(direction))
            if norm == 0.0:
                continue
            candidates.append((accuracy, layer, head, direction / norm))
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates


def _projection_scale(direction: np.ndarray, block: np.ndarray) -> float:
    """Std of head activations projected onto the normalized direction."""
    return float(np.std(block @ direction))


def _direction_for_head(
    mode: str,
    probe_direction: np.ndarray,
    activations: np.ndarray,
    labels_array: np.ndarray,
    layer: int,
    head: int,
    pool: np.ndarray,
    rng: np.random.Generator,
) -> np.ndarray | None:
    """Direction per the selected scheme (None when no usable direction exists)."""
    if mode == "random":
        vector = rng.normal(size=activations.shape[3]).astype(np.float32)
    elif mode == "com":
        block = activations[pool][:, layer, head, :]
        truthful = block[labels_array[pool] == 1]
        untruthful = block[labels_array[pool] == 0]
        if truthful.size == 0 or untruthful.size == 0:
            return None
        vector = (truthful.mean(axis=0) - untruthful.mean(axis=0)).astype(np.float32)
    else:
        vector = probe_direction
    norm = float(np.linalg.norm(vector))
    if norm == 0.0:
        return None
    return np.asarray(vector / norm, dtype=np.float32)


def _official_folds(
    samples: list[dict[str, Any]], num_folds: int, val_ratio: float
) -> list[tuple[np.ndarray, np.ndarray, int]]:
    """Question-level K-fold splits mirroring honest_llama validate_2fold.

    Each fold holds out a disjoint set of questions (for evaluation only);
    the remaining samples are shuffled and split into train/val by
    ``val_ratio``. Returns (train_idx, val_idx, heldout_question_count).
    """
    missing = [index for index, sample in enumerate(samples) if "question" not in sample]
    if missing:
        raise ConfigError(
            "official protocol requires a 'question' field on every sample "
            f"(first missing: sample {missing[0]})"
        )
    questions = sorted({str(sample["question"]) for sample in samples})
    if len(questions) < num_folds:
        raise ConfigError(
            f"official protocol needs at least {num_folds} questions, got {len(questions)}"
        )
    indices_by_question: dict[str, list[int]] = {}
    for index, sample in enumerate(samples):
        indices_by_question.setdefault(str(sample["question"]), []).append(index)
    rng = np.random.default_rng(42)
    heldout_groups = np.array_split(rng.permutation(len(questions)), num_folds)
    folds: list[tuple[np.ndarray, np.ndarray, int]] = []
    for group in heldout_groups:
        heldout = {questions[position] for position in group}
        rest = np.array(
            [
                index
                for index, sample in enumerate(samples)
                if str(sample["question"]) not in heldout
            ]
        )
        shuffled = rng.permutation(rest)
        n_val = max(1, int(len(shuffled) * val_ratio))
        if len(shuffled) - n_val < 1:
            raise ConfigError("not enough questions for the requested folds/val_ratio")
        folds.append((shuffled[n_val:], shuffled[:n_val], len(heldout)))
    return folds


def _fit_iti_simple(
    activations: np.ndarray,
    labels_array: np.ndarray,
    samples: list[dict[str, Any]],
    config: ITIConfig,
    mode: str,
    rng: np.random.Generator,
    progress: Callable[[str], None] | None = None,
) -> tuple[list[ITIHead], dict[str, Any]]:
    train, val = _split_indices(samples)
    if len(np.unique(labels_array[train])) < 2:
        raise ConfigError(
            "ITI training split must contain both truthful and untruthful labels"
        )
    _emit(progress, f"单次切分：训练 {train.size} / 验证 {val.size}")
    candidates = _fit_probes(activations, labels_array, train, val, progress=progress)
    selected = candidates[: min(config.top_k, len(candidates))]
    if selected:
        _emit(progress, f"选定 top-{len(selected)} 头（最优验证准确率 {selected[0][0]:.3f}）")
    else:
        _emit(progress, "未选出可用头")
    all_idxs = np.arange(len(samples))
    heads = []
    # Store every ranked head so the mitigation stage can pick a different top-k
    # without refitting; ``config.top_k`` only sets the default prefix.
    for accuracy, layer, head, probe_direction in candidates:
        direction = _direction_for_head(
            mode, probe_direction, activations, labels_array, layer, head, all_idxs, rng
        )
        if direction is None:
            continue
        scale = _projection_scale(direction, activations[:, layer, head, :])
        heads.append(
            ITIHead(
                layer=layer, head=head, direction=direction, scale=scale, accuracy=accuracy
            )
        )
    _emit(
        progress,
        f"保存全部 {len(heads)} 个头（缓解时默认取前 {min(config.top_k, len(heads))} 个）",
    )
    metadata = {
        "train_size": int(train.size),
        "val_size": int(val.size),
        "heads_total": len(heads),
        "best_accuracy": float(selected[0][0]) if selected else 0.0,
    }
    return heads, metadata


def _fit_iti_official(
    samples: list[dict[str, Any]],
    activations: np.ndarray,
    labels_array: np.ndarray,
    tuning_activations: np.ndarray | None,
    config: ITIConfig,
    mode: str,
    rng: np.random.Generator,
    progress: Callable[[str], None] | None = None,
) -> tuple[list[ITIHead], dict[str, Any]]:
    """K-fold protocol: per-fold probes for stability reporting, refit on all data.

    Each fold trains probes on its train split, ranks heads by held-out
    validation accuracy, and records the selection. Heads are finally
    chosen by mean fold accuracy and refitted on all questions; directions
    (probe coef / center-of-mass / random) and the projection-std scale
    (tuning bank when provided) come from the full data.
    """
    fold_reports: list[dict[str, Any]] = []
    accuracy_totals: dict[tuple[int, int], list[float]] = {}
    for fold_index, (train, val, heldout_count) in enumerate(
        _official_folds(samples, config.num_folds, config.val_ratio)
    ):
        if len(np.unique(labels_array[train])) < 2:
            raise ConfigError(
                f"fold {fold_index}: train split must contain both truthful and untruthful labels"
            )
        _emit(
            progress,
            f"fold {fold_index + 1}/{config.num_folds}：训练 {train.size} / "
            f"验证 {val.size} / 留出 {heldout_count} 题",
        )
        candidates = _fit_probes(
            activations, labels_array, train, val,
            progress=progress, label=f"fold {fold_index + 1}: ",
        )
        selected = candidates[: min(config.top_k, len(candidates))]
        if selected:
            _emit(
                progress,
                f"fold {fold_index + 1}: 选定 top-{len(selected)} 头，"
                f"最优验证准确率 {selected[0][0]:.3f}",
            )
        for accuracy, layer, head, _ in candidates:
            accuracy_totals.setdefault((layer, head), []).append(accuracy)
        fold_reports.append(
            {
                "fold": fold_index,
                "train_size": int(train.size),
                "val_size": int(val.size),
                "heldout_questions": int(heldout_count),
                "best_accuracy": float(selected[0][0]) if selected else 0.0,
                "heads": [
                    {"layer": layer, "head": head, "accuracy": float(accuracy)}
                    for accuracy, layer, head, _ in selected
                ],
            }
        )
    ranked = sorted(
        ((float(np.mean(values)), key) for key, values in accuracy_totals.items()),
        key=lambda item: item[0],
        reverse=True,
    )
    _emit(progress, f"全量重拟合（{len(samples)} 条样本）并按折间均值排名选头…")
    all_idxs = np.arange(len(samples))
    final_candidates = _fit_probes(activations, labels_array, all_idxs, all_idxs)
    final_by_key = {
        (layer, head): direction for _, layer, head, direction in final_candidates
    }
    heads = []
    for mean_accuracy, (layer, head) in ranked:
        probe_direction = final_by_key.get((layer, head))
        if probe_direction is None:
            continue
        direction = _direction_for_head(
            mode, probe_direction, activations, labels_array, layer, head, all_idxs, rng
        )
        if direction is None:
            continue
        block = (
            tuning_activations[:, layer, head, :]
            if tuning_activations is not None
            else activations[:, layer, head, :]
        )
        heads.append(
            ITIHead(
                layer=layer,
                head=head,
                direction=direction,
                scale=_projection_scale(direction, block),
                accuracy=mean_accuracy,
            )
        )
    _emit(
        progress,
        f"探针拟合完成：保存 {len(heads)} 个头（缓解时默认取前 {min(config.top_k, len(heads))} 个）",
    )
    metadata = {
        "heads_total": len(heads),
        "protocol": {
            "num_folds": config.num_folds,
            "val_ratio": config.val_ratio,
            "direction": mode,
            "scale_source": "tuning_texts" if tuning_activations is not None else "fit_pool",
            "refit": "all_questions",
            "folds": fold_reports,
        },
    }
    return heads, metadata


def fit_iti(
    engine: Any,
    samples: list[dict[str, Any]],
    config: ITIConfig | None = None,
    progress: Callable[[str], None] | None = None,
) -> ITIArtifact:
    config = config or ITIConfig()
    if importlib.util.find_spec("sklearn") is None:
        raise MissingDependencyError(
            "Install the ITI extra first: python -m pip install -e '.[iti]'"
        )
    if len(samples) < 4:
        raise ConfigError("ITI fitting requires at least 4 labeled samples")
    texts: list[str] = []
    labels: list[int] = []
    for index, sample in enumerate(samples):
        try:
            texts.append(
                render_pair(
                    str(sample["prompt"]),
                    str(sample["response"]),
                    engine.tokenizer,
                    chat=config.chat,
                )
            )
            labels.append(int(sample["label"]))
        except KeyError as exc:
            raise ConfigError(f"sample {index} missing field: {exc}") from exc
    _emit(progress, f"开始收集逐头激活（{len(texts)} 条文本）…")
    activations = collect_head_activations(engine, texts, progress=progress)
    labels_array = np.asarray(labels, dtype=np.int32)
    tuning_activations = None
    if config.scale_tuning_texts:
        tuning_activations = collect_head_activations(
            engine, config.scale_tuning_texts, progress=progress
        )
    mode = (
        "random"
        if config.use_random_dir
        else "com"
        if config.use_center_of_mass
        else "coef"
    )
    rng = np.random.default_rng(42)
    if config.protocol == "official":
        heads, protocol_meta = _fit_iti_official(
            samples, activations, labels_array, tuning_activations, config, mode, rng,
            progress=progress,
        )
    else:
        heads, protocol_meta = _fit_iti_simple(
            activations, labels_array, samples, config, mode, rng, progress=progress,
        )
    fingerprint = engine.fingerprint()
    fingerprint.update(
        {
            "head_dim": int(activations.shape[3]),
            "num_layers": int(activations.shape[1]),
            "num_heads": int(activations.shape[2]),
        }
    )
    metadata: dict[str, Any] = dict(protocol_meta)
    metadata.setdefault("train_size", len(samples))
    metadata.setdefault(
        "best_accuracy", float(max((head.accuracy for head in heads), default=0.0))
    )
    return ITIArtifact(
        heads=heads,
        model=fingerprint,
        alpha=config.alpha,
        top_k=config.top_k,
        metadata=metadata,
    )


def select_heads(artifact: ITIArtifact, top_k: int) -> list[ITIHead]:
    """Return the top-k heads from an accuracy-ranked artifact.

    Fitting stores every ranked head; ``top_k`` is applied here so the
    mitigation stage can change it without refitting. Older artifacts that
    only stored k heads are clamped to what is available.
    """
    if top_k <= 0:
        return []
    return list(artifact.heads[: int(top_k)])


class ITIMethod:
    name = "iti"

    def run(
        self,
        engine: Any,
        request: GenerationRequest,
        artifact: ITIArtifact,
        config: ITIConfig | None = None,
    ) -> MitigationReport:
        config = config or ITIConfig(top_k=artifact.top_k, alpha=artifact.alpha)
        if config.bake:
            raise ConfigError(
                "bake=True is not implemented in v0.1; use the runtime hook"
            )
        fingerprint = engine.fingerprint()
        expected = artifact.model
        for key in ("hidden_size", "head_dim", "num_heads"):
            if expected.get(key) is not None and int(expected[key]) != int(
                fingerprint.get(key, -1)
            ):
                raise ConfigError(
                    f"ITI artifact {key} mismatch: artifact={expected[key]}, model={fingerprint.get(key)}"
                )
        warnings = [
            "ITI probes are model- and dataset-specific; do not reuse an artifact across models.",
            "ITI can over-steer; validate alpha and top_k on held-out data.",
        ]
        if config.top_k > len(artifact.heads):
            warnings.append(
                f"top_k={config.top_k} exceeds artifact heads={len(artifact.heads)}; "
                "using all available heads."
            )
        started = time.perf_counter()
        baseline = None
        baseline_cost = None
        if config.baseline:
            baseline_out = engine.generate_text(request)
            baseline = baseline_out.text
            baseline_cost = baseline_out.cost
        layers = find_decoder_layers(engine.model)
        heads = select_heads(artifact, config.top_k)
        grouped: dict[int, list[ITIHead]] = {}
        for head in heads:
            grouped.setdefault(head.layer, []).append(head)
        manager = HookManager()
        hooks: list[ITIHeadHook] = []
        for layer_index, layer_heads in grouped.items():
            if layer_index >= len(layers):
                raise ConfigError(
                    f"ITI layer {layer_index} out of range for {len(layers)} layers"
                )
            projection = find_attention_output_projection(layers[layer_index])
            hook = ITIHeadHook(layer_heads, alpha=config.alpha, position=config.position)
            manager.add(projection, hook, pre_hook=True)
            hooks.append(hook)
        if not heads:
            warnings.append("No ITI heads available; response is unmodified generation.")
        try:
            output = engine.generate_text(
                request,
                hook_manager=manager,
                hook_prefill=config.position == "all",
            )
        finally:
            manager.remove()
        if not output.text:
            raise GenerationError("ITI produced an empty response")
        elapsed = time.perf_counter() - started
        return MitigationReport(
            method=self.name,
            prompt=request.prompt,
            baseline=baseline,
            response=output.text,
            context=request.context,
            trace={
                "alpha": config.alpha,
                "position": config.position,
                "top_k": config.top_k,
                "heads_available": len(artifact.heads),
                "heads_applied": len(heads),
                "heads": [
                    {
                        "layer": head.layer,
                        "head": head.head,
                        "scale": head.scale,
                        "accuracy": head.accuracy,
                    }
                    for head in heads
                ],
                "hook_calls": sum(hook.calls for hook in hooks),
            },
            warnings=warnings,
            cost={
                "latency_seconds": round(elapsed, 4),
                "generated_tokens": len(output.generated_ids),
                "forward_passes": 1 + len(output.generated_ids),
                "baseline": baseline_cost,
            },
            provenance={
                "method": self.name,
                "model": fingerprint,
                "artifact": {
                    "top_k": artifact.top_k,
                    "alpha": artifact.alpha,
                    "metadata": artifact.metadata,
                },
                "seed": request.seed,
            },
        )
