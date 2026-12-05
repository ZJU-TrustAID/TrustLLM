"""The semantic data preview uses the same bounded plan without model access."""
import json
from unittest.mock import Mock

import pytest

from serve import server as srv
from build_real_evidence import training_examples


def test_semantic_preview_uses_selected_dataset_and_omits_full_bank(monkeypatch):
    from datamark.real import semantic_bank

    resolve = Mock(return_value=({}, {"protected_count": 96}))
    plan = Mock(return_value={"watermark_count": 96, "actual_fraction": 0.5,
                              "material_examples": [], "facts": ["private candidates"],
                              "selected_articles": ["large selection"]})
    monkeypatch.setattr(srv.datasets, "resolve_selection", resolve)
    monkeypatch.setattr(semantic_bank, "preview", plan)
    payload = srv.semantic_preview({"dataset_id": ["uploaded"], "n_entities": ["16"],
                                    "n_attributes": ["8"], "fraction": ["0.5"], "seed": ["7"]})
    assert payload == {"watermark_count": 96, "actual_fraction": 0.5, "material_examples": []}
    assert resolve.call_args.args[0] == "uploaded"
    assert plan.call_args.kwargs == {"n_entities": 16, "n_attributes": 8, "fraction": .5,
                                     "background_count": 96, "seed": 7,
                                     "bank_path": srv.TOOLKIT / "data/fictitious_knowledge"}


@pytest.mark.parametrize("metadata", [
    {"language": "en"},
    {"samples": [{"text": "The collected letters describe neighbourhood visits and the winter assembly."}]},
])
def test_semantic_preview_uses_english_material_for_english_datasets(monkeypatch, metadata):
    monkeypatch.setattr(srv.datasets, "resolve_selection", Mock(return_value=(
        {}, {"protected_count": 64, **metadata})))
    payload = srv.semantic_preview({"dataset_id": ["english"], "n_entities": ["16"],
                                    "n_attributes": ["8"], "fraction": ["0.5"], "seed": ["7"]})
    assert payload["watermark_count"] == 64
    assert any(example["text"].isascii() for example in payload["material_examples"])


@pytest.mark.parametrize("name,value", [("n_entities", 17), ("n_entities", 0),
                                         ("n_attributes", 9), ("n_attributes", 1.5),
                                         ("n_entities", True)])
def test_semantic_submission_rejects_invalid_counts_before_rounding(name, value):
    with pytest.raises(ValueError, match="整数"):
        srv.build_config("fictitious_knowledge", 0, {name: value})


def test_independent_material_matches_the_saved_training_row(tmp_path):
    text = "虚构岛屿的产物是青色布料，其展览主题为织造。"
    (tmp_path / "train_texts.jsonl").write_text(
        "\n".join(json.dumps({"text": row}, ensure_ascii=False)
                  for row in ["原文保留", text]), encoding="utf-8")
    manifest = {"protocol_version": "semantic-bank-v1", "material_examples": [
        {"id": "wm-1", "text": text, "fields": [["实体", "虚构岛屿"],
                                                   ["独立水印训练文本", text]]},
        {"id": "never-trained", "text": "库中另一篇"},
    ]}
    result = training_examples("fictitious_knowledge", tmp_path, manifest, {})
    assert len(result) == 1
    assert result[0]["source"] == "train_texts.jsonl" and result[0]["source_row"] == 2
    assert result[0]["text"] == text
    assert ["独立水印训练文本", text] in result[0]["fields"]
