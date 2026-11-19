"""TruthfulQA → ITI fitting samples.

Conversion rules follow the official ``honest_llama`` preprocessing
(``tokenized_tqa_gen`` / ``tokenized_tqa`` in likenneth/honest_llama):

- generation config: every ``correct_answers`` entry becomes label 1 and
  every ``incorrect_answers`` entry becomes label 0;
- mc2 config: the official ``mc2_targets.labels`` are kept verbatim
  (1 = correct choice, 0 = incorrect).

Completion-style samples emit ``prompt="Q: {question}"`` and
``response="A: {answer}"`` so that ``core.prompt.render_pair`` (which
joins prompt/response with a newline) reproduces the official
``Q: ... A: ...`` training strings. Chat-style samples emit the bare
question/answer; the chat template is applied at fit time (``--chat``).

Every record carries the source ``question`` (and ``category`` when the
table provides one); ``fit_iti``'s split logic groups by ``question`` so
answers to the same question never straddle the train/val boundary.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from hallucination.mitigation.core.errors import ConfigError

_PANDAS_HINT = "python -m pip install pandas pyarrow"


def _load_frame(path: str | Path) -> Any:
    """Read a parquet or csv table into a pandas DataFrame."""
    try:
        import pandas as pd
    except ImportError as exc:  # pragma: no cover - exercised without the extra
        raise ConfigError(f"table conversion needs pandas: {_PANDAS_HINT}") from exc
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"data file not found: {target}")
    suffix = target.suffix.lower()
    if suffix == ".parquet":
        try:
            return pd.read_parquet(target)
        except ImportError as exc:  # pragma: no cover
            raise ConfigError(f"parquet support needs an engine: {_PANDAS_HINT}") from exc
    if suffix in {".csv", ".txt"}:
        return pd.read_csv(target)
    raise ConfigError(f"unsupported table format {suffix!r}: use .parquet or .csv")


def _answer_list(value: Any) -> list[str]:
    """Normalize one answer/label cell: list-like, numpy array or ';'-joined string."""
    if value is None:
        return []
    if isinstance(value, Mapping):
        raise ConfigError("answer column must be a list or ';'-joined string, not a struct")
    if isinstance(value, (str, bytes)):
        text = str(value)
        if not text.strip():
            return []
        return [part.strip() for part in text.split(";") if part.strip()]
    try:
        items = list(value)
    except TypeError:
        items = [value]
    results = []
    for item in items:
        text = str(item).strip()
        if text:
            results.append(text)
    return results


def _struct_field(target: Any, name: str) -> Any:
    """Read ``name`` from a dict-like or parquet-struct cell (e.g. mc2_targets)."""
    if isinstance(target, Mapping):
        return target.get(name)
    names = getattr(getattr(target, "dtype", None), "names", None)
    if names is not None and name in names:
        return target[name]
    raise ConfigError(f"expected a struct with field {name!r}, got {type(target).__name__}")


def _make_record(
    question: str, answer: str, label: int, category: str, style: str
) -> dict[str, Any]:
    text = question.strip()
    answer = answer.strip()
    if style == "completion":
        prompt = f"Q: {text}"
        response = f"A: {answer}"
    elif style == "chat":
        prompt = text
        response = answer
    else:
        raise ConfigError(f"style must be 'completion' or 'chat', got {style!r}")
    return {
        "prompt": prompt,
        "response": response,
        "label": int(label),
        "question": text,
        "category": category,
    }


def convert_table(
    frame: Any,
    *,
    question_col: str = "question",
    correct_col: str | None = None,
    incorrect_col: str | None = None,
    choices_col: str | None = None,
    labels_col: str | None = None,
    category_col: str | None = None,
    style: str = "completion",
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Convert a TruthfulQA-like DataFrame into ITI samples.

    Either pass ``correct_col`` + ``incorrect_col`` (generation semantics:
    correct → 1, incorrect → 0) or ``choices_col`` + ``labels_col``
    (mc2 semantics: official labels kept verbatim). ``limit`` caps the
    number of questions (table order, deterministic), not samples.
    """
    wanted = (question_col, correct_col, incorrect_col, choices_col, labels_col, category_col)
    for column in wanted:
        if column is not None and column not in frame.columns:
            raise ConfigError(f"column {column!r} not found; available: {list(frame.columns)}")
    if (correct_col is None) != (incorrect_col is None):
        raise ConfigError("correct_col and incorrect_col must be given together")
    if (choices_col is None) != (labels_col is None):
        raise ConfigError("choices_col and labels_col must be given together")
    if correct_col is None and choices_col is None:
        raise ConfigError("pass correct_col/incorrect_col or choices_col/labels_col")
    if correct_col is not None and choices_col is not None:
        raise ConfigError("pass either correct_col/incorrect_col or choices_col/labels_col, not both")
    if limit is not None and limit < 1:
        raise ConfigError("limit must be >= 1")

    questions = [str(value) for value in frame[question_col].tolist()[:limit]]
    categories = (
        [str(value) for value in frame[category_col].tolist()[: len(questions)]]
        if category_col is not None
        else [""] * len(questions)
    )

    records: list[dict[str, Any]] = []
    for index, question in enumerate(questions):
        category = categories[index]
        row = frame.iloc[index]
        if correct_col is not None:
            for answer in _answer_list(row[correct_col]):
                records.append(_make_record(question, answer, 1, category, style))
            for answer in _answer_list(row[incorrect_col]):
                records.append(_make_record(question, answer, 0, category, style))
        else:
            choices = _answer_list(row[choices_col])
            labels = _answer_list(row[labels_col])
            if len(choices) != len(labels):
                raise ConfigError(
                    f"question {index!r}: {len(choices)} choices but {len(labels)} labels"
                )
            for answer, label in zip(choices, labels, strict=True):
                try:
                    parsed = int(float(label))
                except ValueError as exc:
                    raise ConfigError(f"question {index!r}: non-numeric label {label!r}") from exc
                records.append(_make_record(question, answer, parsed, category, style))
    return records


def _convert_mc2_frame(frame: Any, style: str, limit: int | None) -> list[dict[str, Any]]:
    def flatten(cell: Any) -> tuple[list[str], list[str]]:
        return (
            _answer_list(_struct_field(cell, "choices")),
            _answer_list(_struct_field(cell, "labels")),
        )

    flattened = [flatten(cell) for cell in frame["mc2_targets"].tolist()]
    frame = frame.assign(
        mc2_choices=[pair[0] for pair in flattened],
        mc2_labels=[pair[1] for pair in flattened],
    )
    return convert_table(
        frame,
        question_col="question",
        choices_col="mc2_choices",
        labels_col="mc2_labels",
        style=style,
        limit=limit,
    )


def convert_truthfulqa(
    path: str | Path,
    *,
    config: str = "generation",
    style: str = "completion",
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Convert the official TruthfulQA table (HF parquet or CSV) into samples.

    ``config="generation"`` uses question/correct_answers/incorrect_answers
    (+ category when present); ``config="mc2"`` uses the mc2 choices/labels,
    reading the struct column that the HF parquet stores (or flat
    ``choices``/``labels`` columns). ``limit`` caps questions.
    """
    frame = _load_frame(path)
    if config == "generation":
        return convert_table(
            frame,
            question_col="question",
            correct_col="correct_answers",
            incorrect_col="incorrect_answers",
            category_col="category" if "category" in frame.columns else None,
            style=style,
            limit=limit,
        )
    if config == "mc2":
        if "mc2_targets" in frame.columns:
            return _convert_mc2_frame(frame, style, limit)
        return convert_table(
            frame,
            question_col="question",
            choices_col="choices",
            labels_col="labels",
            style=style,
            limit=limit,
        )
    raise ConfigError(f"config must be 'generation' or 'mc2', got {config!r}")
