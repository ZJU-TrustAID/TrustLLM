"""CLI: convert a dataset table into ITI fitting JSONL.

Example:
    python -m hallucination.mitigation.datasets truthfulqa.parquet iti.jsonl \
        --config generation --style completion --limit 200
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from hallucination.mitigation.datasets import convert


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m hallucination.mitigation.datasets",
        description="convert a dataset table into ITI fitting JSONL",
    )
    parser.add_argument("input", help="dataset table (.parquet or .csv)")
    parser.add_argument("output", help="output JSONL path")
    parser.add_argument(
        "--dataset",
        default="truthfulqa",
        choices=["truthfulqa"],
        help="dataset preset (default: truthfulqa)",
    )
    parser.add_argument(
        "--config",
        default="generation",
        choices=["generation", "mc2"],
        help="TruthfulQA config: generation answers or mc2 choices (default: generation)",
    )
    parser.add_argument(
        "--style",
        default="completion",
        choices=["completion", "chat"],
        help="completion renders Q:/A: prefixes; chat emits bare turns (default: completion)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="cap the number of questions (deterministic, table order)",
    )
    args = parser.parse_args(argv)

    records = convert(
        args.dataset,
        args.input,
        config=args.config,
        style=args.style,
        limit=args.limit,
    )
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    labels = Counter(record["label"] for record in records)
    questions = {record["question"] for record in records}
    print(
        f"wrote {len(records)} samples ({labels.get(1, 0)} truthful / {labels.get(0, 0)} untruthful, "
        f"{len(questions)} questions) to {target}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
