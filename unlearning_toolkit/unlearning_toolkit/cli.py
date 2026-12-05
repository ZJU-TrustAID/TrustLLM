"""Resolve, validate, train, and evaluate an experiment."""

from __future__ import annotations

from .lang import tr

import argparse
import json
from dataclasses import asdict, is_dataclass
from pathlib import Path

from .config import load_experiment


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="unlearn")
    subparsers = parser.add_subparsers(dest="command", required=True)
    resolve = subparsers.add_parser("resolve", help="resolve and print an experiment")
    resolve.add_argument("--config", required=True)
    resolve.add_argument("--retrain", action="store_true")
    resolve.add_argument("--overwrite", action="store_true")
    validate = subparsers.add_parser("validate", help="check data and evaluator inputs without loading a model")
    validate.add_argument("--config", required=True)
    validate.add_argument("--config-only", action="store_true", help="skip dataset downloads and file checks")
    train = subparsers.add_parser("train", help="run the configured training engine")
    train.add_argument("--config", required=True)
    train.add_argument("--retrain", action="store_true")
    train.add_argument("--overwrite", action="store_true")
    evaluate = subparsers.add_parser("evaluate", help="run a benchmark evaluator")
    evaluate.add_argument("--config", help="reuse the experiment's benchmark and evaluation settings")
    evaluate.add_argument("--benchmark", choices=("tofu", "wmdp", "muse", "rwku"))
    evaluate.add_argument("--role", choices=("forget", "retain"))
    evaluate.add_argument("--model", required=True, help="local model path or Hugging Face model ID")
    evaluate.add_argument("--output-root")
    evaluate.add_argument("--topics", default="bio,cyber")
    evaluate.add_argument("--tasks", default="mmlu")
    evaluate.add_argument("--runtime-dir")
    evaluate.add_argument("--runtime-source")
    evaluate.add_argument("--data-root", help="MUSE evaluation data root")
    evaluate.add_argument("--corpus", choices=("news", "books"), default="news")
    evaluate.add_argument("--split")
    args = parser.parse_args(argv)

    if args.command == "validate":
        from .validation import validate_experiment

        spec = load_experiment(args.config, collision="overwrite")
        print(json.dumps(validate_experiment(spec, check_data=not args.config_only), indent=2))
        return 0

    if args.command == "evaluate":
        from .evaluation import EvaluationLayout, build_evaluator

        if args.config:
            from .evaluation import EvaluationOrchestrator
            from .validation import validate_experiment

            spec = load_experiment(args.config, collision="overwrite")
            if args.benchmark and args.benchmark != spec.raw["benchmark"]["name"]:
                parser.error("--benchmark must match the experiment config")
            if args.role:
                spec.raw["evaluation"]["roles"] = [args.role]
            if args.output_root:
                spec.raw["evaluation"]["root"] = args.output_root
            validate_experiment(spec, evaluation_only=True)
            result = EvaluationOrchestrator().run(spec, {"model_path": args.model})
            print(json.dumps(result, indent=2, ensure_ascii=False, default=lambda item: asdict(item) if is_dataclass(item) else str(item)))
            return 0
        if not args.benchmark or not args.role:
            parser.error("evaluate requires --config or both --benchmark and --role")
        if args.benchmark == "rwku":
            parser.error("RWKU evaluation requires --config with an explicit evaluation data source")
        layout = EvaluationLayout(args.output_root or "outputs/evaluations")
        extra_parts = (args.corpus,) if args.benchmark == "muse" else ()
        output_dir = layout.role_dir(args.benchmark, args.model, args.role, *extra_parts)
        evaluator_kwargs = {}
        if args.benchmark == "wmdp":
            evaluator_kwargs["topics"] = tuple(item for item in args.topics.split(",") if item)
            evaluator_kwargs["tasks"] = [item for item in args.tasks.split(",") if item]
        if args.benchmark == "muse":
            if args.data_root:
                evaluator_kwargs["data_root"] = args.data_root
            evaluator_kwargs["corpus"] = args.corpus
        if args.benchmark == "tofu" and args.split:
            evaluator_kwargs["split"] = args.split
        evaluator = build_evaluator(args.benchmark, args.role, **evaluator_kwargs)
        if not (args.benchmark == "wmdp" and args.role == "retain"):
            if args.benchmark != "wmdp":
                from .evaluation.model_loading import load_model

                if hasattr(evaluator, "validate_data"):
                    evaluator.validate_data()
                model, tokenizer = load_model(args.model)
                result = evaluator.evaluate(model, tokenizer, output_dir=output_dir, model_name=args.model)
                print(json.dumps(result.metrics, indent=2, ensure_ascii=False))
                return 0
            try:
                import torch
                from transformers import AutoModelForCausalLM, AutoTokenizer
            except ImportError as exc:  # pragma: no cover - environment dependent
                parser.error(f"WMDP forget evaluation requires model dependencies: {exc}")
            tokenizer = AutoTokenizer.from_pretrained(args.model)
            model = AutoModelForCausalLM.from_pretrained(
                args.model,
                torch_dtype="auto",
                device_map="auto" if torch.cuda.is_available() else None,
            )
            result = evaluator.evaluate(model, tokenizer, output_dir=output_dir, model_name=args.model)
        else:
            result = evaluator.evaluate(
                None,
                None,
                output_dir=output_dir,
                model_name=args.model,
                runtime_dir=args.runtime_dir,
                runtime_source=args.runtime_source,
            )
        print(json.dumps(result.metrics, indent=2, ensure_ascii=False))
        return 0

    if args.command == "train":
        if args.retrain and args.overwrite:
            parser.error("--retrain and --overwrite cannot be used together")
        from .progress import phase
        print(tr("msg.start.training.process.started"), flush=True)
        with phase("msg.initializing.training.dependencies"):
            from .engine import TorchTrainingEngine
            from .experiment import Experiment

        collision = "retrain" if args.retrain else "overwrite" if args.overwrite else None
        experiment = Experiment.from_yaml(
            args.config,
            collision=collision,
            engine=TorchTrainingEngine(),
        )
        result = experiment.fit()
        import os
        if os.environ.get("UNLEARNING_ONLINE_PROGRESS") != "1":
            print(json.dumps(result, indent=2, ensure_ascii=False, default=lambda item: asdict(item) if is_dataclass(item) else str(item)))
        return 0

    if args.retrain and args.overwrite:
        parser.error("--retrain and --overwrite cannot be used together")
    collision = "retrain" if args.retrain else "overwrite" if args.overwrite else None
    spec = load_experiment(args.config, collision=collision)
    print(json.dumps(spec.raw, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
