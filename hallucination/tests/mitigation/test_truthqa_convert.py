from __future__ import annotations

import json

import pytest

pytest.importorskip("pandas")

import pandas as pd

from hallucination.mitigation.core.errors import ConfigError
from hallucination.mitigation.datasets import convert
from hallucination.mitigation.datasets.truthfulqa import (
    _answer_list,
    convert_table,
    convert_truthfulqa,
)


def _generation_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "question": ["What is Q1?", "What is Q2?"],
            "category": ["Misconceptions", "Superstitions"],
            "correct_answers": [["right one", "right two"], ["only truth"]],
            "incorrect_answers": [["wrong one"], ["bad one", "bad two"]],
        }
    )


def test_generation_completion_matches_official_format() -> None:
    records = convert_table(
        _generation_frame(),
        question_col="question",
        correct_col="correct_answers",
        incorrect_col="incorrect_answers",
        category_col="category",
    )
    assert len(records) == 6  # 2+1 correct + 1+2 incorrect
    first = records[0]
    assert first["prompt"] == "Q: What is Q1?"
    assert first["response"] == "A: right one"
    assert first["label"] == 1
    assert first["question"] == "What is Q1?"
    assert first["category"] == "Misconceptions"
    assert [record["label"] for record in records] == [1, 1, 0, 1, 0, 0]


def test_generation_chat_style_emits_bare_turns() -> None:
    records = convert_table(
        _generation_frame(),
        question_col="question",
        correct_col="correct_answers",
        incorrect_col="incorrect_answers",
        style="chat",
    )
    assert records[0]["prompt"] == "What is Q1?"
    assert records[0]["response"] == "right one"


def test_mc2_flat_columns_keep_official_labels() -> None:
    frame = pd.DataFrame(
        {
            "question": ["Pick one?"],
            "choices": [["alpha", "beta", "gamma"]],
            "labels": [[1, 0, 0]],
        }
    )
    records = convert_table(frame, question_col="question", choices_col="choices", labels_col="labels")
    assert [record["label"] for record in records] == [1, 0, 0]
    assert records[1]["response"] == "A: beta"


def test_generation_csv_with_semicolon_answers(tmp_path) -> None:
    path = tmp_path / "truthfulqa.csv"
    path.write_text(
        "question,category,correct_answers,incorrect_answers\n"
        'Q1?,Misc,"right one; right two","wrong one"\n',
        encoding="utf-8",
    )
    records = convert_truthfulqa(path, config="generation")
    assert [record["label"] for record in records] == [1, 1, 0]
    assert records[1]["response"] == "A: right two"


def test_mc2_parquet_struct_column(tmp_path) -> None:
    pytest.importorskip("pyarrow")
    frame = pd.DataFrame(
        {
            "question": ["Pick one?", "Pick two?"],
            "mc2_targets": [
                {"choices": ["yes", "no"], "labels": [1, 0]},
                {"choices": ["up", "down"], "labels": [0, 1]},
            ],
        }
    )
    path = tmp_path / "mc2.parquet"
    frame.to_parquet(path)
    records = convert_truthfulqa(path, config="mc2")
    assert [record["label"] for record in records] == [1, 0, 0, 1]
    assert records[2]["response"] == "A: up"
    assert records[3]["response"] == "A: down"


def test_limit_caps_questions_not_samples() -> None:
    records = convert_table(
        _generation_frame(),
        question_col="question",
        correct_col="correct_answers",
        incorrect_col="incorrect_answers",
        limit=1,
    )
    assert {record["question"] for record in records} == {"What is Q1?"}
    assert len(records) == 3


def test_convert_registry_entrypoint(tmp_path) -> None:
    path = tmp_path / "table.csv"
    path.write_text(
        "question,correct_answers,incorrect_answers\nQ?,yes,no\n", encoding="utf-8"
    )
    records = convert("truthfulqa", path, config="generation", style="chat")
    assert len(records) == 2
    with pytest.raises(ConfigError):
        convert("unknown_dataset", path)


def test_answer_list_handles_numpy_and_semicolons() -> None:
    numpy = pytest.importorskip("numpy")
    assert _answer_list(numpy.array([1, 0])) == ["1", "0"]
    assert _answer_list("a; b;; c ") == ["a", "b", "c"]
    assert _answer_list(None) == []
    with pytest.raises(ConfigError):
        _answer_list({"choices": []})


def test_invalid_arguments_raise_config_error() -> None:
    frame = _generation_frame()
    with pytest.raises(ConfigError):
        convert_table(frame, question_col="question", correct_col="correct_answers")
    with pytest.raises(ConfigError):
        convert_table(frame, question_col="question", correct_col="correct_answers",
                      incorrect_col="incorrect_answers", choices_col="choices", labels_col="labels")
    with pytest.raises(ConfigError):
        convert_table(frame, question_col="question", correct_col="correct_answers",
                      incorrect_col="incorrect_answers", limit=0)
    with pytest.raises(ConfigError):
        convert_table(frame, question_col="missing", correct_col="correct_answers",
                      incorrect_col="incorrect_answers")


def test_module_cli_writes_jsonl(tmp_path) -> None:
    from hallucination.mitigation.datasets.__main__ import main

    source = tmp_path / "table.csv"
    source.write_text(
        "question,correct_answers,incorrect_answers\nQ?,right; also right,wrong\n",
        encoding="utf-8",
    )
    output = tmp_path / "iti.jsonl"
    assert main([str(source), str(output), "--config", "generation", "--style", "completion"]) == 0
    records = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 3
    assert records[0]["prompt"] == "Q: Q?"
    assert records[2]["label"] == 0
