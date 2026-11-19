"""Dataset converters for ITI probe fitting.

``fit-iti`` consumes ``{"prompt", "response", "label"}`` JSONL samples.
The converters in this package turn standard hallucination-labelled
datasets (TruthfulQA and TruthfulQA-like tables) into that format, so a
probe can be fitted straight from the official data with
``fit-iti --dataset truthfulqa --data-path <parquet>``.
"""

from __future__ import annotations

from pathlib import Path

from hallucination.mitigation.core.errors import ConfigError
from hallucination.mitigation.datasets.truthfulqa import convert_truthfulqa

CONVERTERS = {"truthfulqa": convert_truthfulqa}


def convert(dataset: str, path: str | Path, **options: object) -> list[dict[str, object]]:
    """Convert ``path`` with the named dataset converter."""
    converter = CONVERTERS.get(dataset)
    if converter is None:
        raise ConfigError(
            f"unknown dataset {dataset!r}; available: {sorted(CONVERTERS)}"
        )
    return converter(path, **options)


__all__ = ["CONVERTERS", "convert", "convert_truthfulqa"]
