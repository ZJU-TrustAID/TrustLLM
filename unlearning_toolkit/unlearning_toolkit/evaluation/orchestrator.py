"""Training-completion evaluation orchestration."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import EvaluationError
from .layout import EvaluationLayout
from .registry import build_evaluator


def evaluator_specs(spec):
    """Resolve all evaluator options before loading a model."""
    from ..config import _merge

    raw = spec.raw
    profile = raw["benchmark"]
    benchmark = profile["name"]
    evaluation = _merge(profile.get("evaluation") or {}, raw.get("evaluation") or {})
    roles = evaluation.get("roles", ["forget", "retain"])
    if not roles or any(role not in {"forget", "retain"} for role in roles):
        raise EvaluationError("evaluation.roles must contain forget and/or retain")
    entries = []
    for role in roles:
        role_config = dict(evaluation.get(role) or {})
        options = _merge(evaluation.get("options") or {}, role_config.get("options") or {})
        if benchmark in {"tofu", "rwku"}:
            options.setdefault("source", profile.get("source") or None)
            options.setdefault("root", profile.get("root"))
            splits = profile.get("splits") or {}
            eval_splits = splits.get("eval")
            default_split = eval_splits.get(role) if isinstance(eval_splits, dict) else splits.get(role)
            options.setdefault("split", default_split)
            options.setdefault("protocol", evaluation.get("protocol", "basic"))
            if (profile.get("options") or {}).get("prompt_template"):
                options.setdefault("prompt_template", profile["options"]["prompt_template"])
            generation = (profile.get("options") or {}).get("generation") or {}
            if generation.get("do_sample"):
                raise EvaluationError("Benchmark evaluation requires deterministic generation (do_sample: false)")
            if "max_new_tokens" in generation:
                options.setdefault("max_new_tokens", generation["max_new_tokens"])
        elif benchmark == "muse":
            for key in ("data_root", "corpus"):
                if role_config.get(key):
                    options.setdefault(key, role_config[key])
            source = profile.get("source") or {}
            source_id = source.get("id", "")
            corpus = (profile.get("options") or {}).get("corpus") or ("books" if source_id.lower().endswith("books") else "news")
            options.setdefault("corpus", corpus)
            if source.get("type") == "huggingface" and source_id:
                options.setdefault("source_id", source_id)
                options.setdefault("revision", source.get("revision"))
            expected_id = f"muse-bench/MUSE-{options['corpus'].title()}"
            if str(options.get("source_id", "")).startswith("muse-bench/MUSE-") and options["source_id"] != expected_id:
                raise EvaluationError("MUSE evaluation corpus and source_id do not match; specify both explicitly")
            if source.get("type") == "local" and "data_root" not in options:
                options["data_root"] = str(Path(source.get("root") or profile["root"]).parent)
                options.setdefault("auto_download", False)
        evaluator = build_evaluator(benchmark, role, **options)
        entries.append((role, role_config, options, evaluator))
    return entries


class EvaluationOrchestrator:
    """Use the same benchmark settings for automatic and standalone evaluation."""

    def run(self, spec, training_result: Any = None):
        raw = spec.raw
        evaluation = dict(raw.get("evaluation") or {})
        benchmark = raw["benchmark"]["name"]
        entries = evaluator_specs(spec)
        result_mapping = training_result if isinstance(training_result, dict) else {}
        model_path = result_mapping.get("model_path") or result_mapping.get("checkpoint") or raw.get("output", {}).get("model_path")
        model, tokenizer = result_mapping.get("model"), result_mapping.get("tokenizer")
        if model_path is None and model is None:
            raise EvaluationError("Evaluation requires model_path or model/tokenizer")
        if model is None and model_path is not None and not (benchmark == "wmdp" and evaluation.get("retain_only", False)):
            model, tokenizer = self._load_model(model_path, tokenizer,
                                                device=evaluation.get("device") or result_mapping.get("device") or raw.get("model", {}).get("device"))
        model_name = str(model_path or raw["model"]["name_or_path"])
        layout = EvaluationLayout(evaluation.get("root", "outputs/evaluations"))
        outputs = {}
        for role, role_config, options, evaluator in entries:
            extras = (options["corpus"],) if benchmark == "muse" else ()
            directory = layout.role_dir(benchmark, model_name, role, *extras)
            if benchmark == "wmdp" and role == "retain":
                result = evaluator.evaluate(None, None, output_dir=directory, model_name=model_name,
                                            runtime_dir=role_config.get("runtime_dir"), runtime_source=role_config.get("runtime_source"))
            else:
                result = evaluator.evaluate(model, tokenizer, output_dir=directory, model_name=model_name)
            outputs[role] = result
        return outputs

    @staticmethod
    def _load_model(model_path, tokenizer=None, **kwargs):
        from .model_loading import load_model

        return load_model(model_path, tokenizer, **kwargs)
