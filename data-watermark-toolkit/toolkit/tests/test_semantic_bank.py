"""Verify document-level semantic injection without model inference."""

from collections import Counter
import json
from pathlib import Path
import tempfile
import unittest

from datamark.real.methods import FictitiousMethod
from datamark.real.semantic_bank import load_bank, preview


def write_bank(directory: Path, per_group=6):
    attributes = [{"id": f"a{i}", "label": f"属性{i}",
                   "candidates": [f"属性{i}值{value:02d}" for value in range(50)]}
                  for i in range(8)]
    entities = []
    articles = []
    for entity_index in range(16):
        name = f"虚构实体{entity_index:02d}"
        values = {attribute["id"]: attribute["candidates"][entity_index] for attribute in attributes}
        sentences = {attribute["id"]: [f"{name}的{attribute['label']}为{values[attribute['id']]}。"]
                     for attribute in attributes}
        entity_id = f"e{entity_index:02d}"
        entities.append({"id": entity_id, "name": name, "frame_id": "f1", "values": values,
                         "sentences": sentences, "introductions": [], "conclusions": []})
        for attribute_count in range(1, 9):
            facts = "".join(sentences[attribute["id"]][0] for attribute in attributes[:attribute_count])
            for variant in range(per_group):
                articles.append({"id": f"{entity_id}-{attribute_count}-{variant}",
                                 "entity_id": entity_id, "n_attributes": attribute_count,
                                 "text": facts + f"独立写作版本{variant}。"})
    source = {"schema_version": 1, "generator": "gpt-6-luna",
              "generation_method": "pre_generated_sentence_combinations",
              "frames": [{"id": "f1", "label": "虚构类别", "attributes": attributes}],
              "entities": entities}
    (directory / "source.json").write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8")
    (directory / "articles.jsonl").write_text(
        "".join(json.dumps(article, ensure_ascii=False) + "\n" for article in articles), encoding="utf-8")
    return source, articles


class NoGenerationLM:
    def generate(self, *args, **kwargs):
        raise AssertionError("Pre-generated semantic documents must not call the training model.")


class TestSemanticBank(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.source, self.articles = write_bank(self.directory)
        self.docs = [{"doc_id": f"d{i}", "text": f"原始背景文档{i}。"} for i in range(12)]

    def build(self, **changes):
        cfg = {"_fraction": 0.5, "_seed": 3, "n_entities": 2, "n_attributes": 2,
               "bank_path": str(self.directory)}
        cfg.update(changes)
        return FictitiousMethod().build_training_data(self.docs, [], "unused-key", cfg, NoGenerationLM())

    def save_articles(self, rows):
        (self.directory / "articles.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")

    def test_appends_independent_articles_and_keeps_original_background(self):
        texts, manifest = self.build()
        self.assertEqual(texts[:12], [row["text"] for row in self.docs])
        self.assertEqual(len(texts), 24)
        self.assertEqual(len(set(texts[12:])), 12)
        self.assertEqual(manifest["watermark_count"], 12)
        self.assertEqual(manifest["background_count"], 12)
        self.assertEqual(manifest["actual_fraction"], 0.5)
        self.assertEqual(manifest["n_facts"], 4)
        self.assertEqual(Counter(row["entity_id"] for row in manifest["selected_articles"]), {"e00": 6, "e01": 6})
        for text in texts[12:]:
            self.assertIn("的属性0为", text)
            self.assertIn("的属性1为", text)
            self.assertNotIn("的属性2为", text)

    def test_seed_only_changes_article_selection_and_keeps_target_knowledge(self):
        first_texts, first = self.build(_fraction=0.25)
        same_texts, same = self.build(_fraction=0.25)
        changed_texts, changed = self.build(_fraction=0.25, _seed=4)
        self.assertEqual(first_texts, same_texts)
        self.assertEqual(first, same)
        self.assertNotEqual(first_texts[12:], changed_texts[12:])
        self.assertEqual(first["facts"], changed["facts"])
        self.assertEqual(first["bank_id"], changed["bank_id"])
        self.assertEqual([row["entity_id"] for row in first["selected_articles"]], ["e00", "e01", "e00", "e01"])

    def test_article_count_must_cover_every_selected_entity(self):
        with self.assertRaisesRegex(ValueError, "仅能新增 1 篇文章.*所选的 4 个实体.*调高水印比例"):
            self.build(n_entities=4, _fraction=0.1)

    def test_positive_fraction_that_rounds_to_zero_has_explicit_error(self):
        with self.assertRaisesRegex(ValueError, "仅能新增 0 篇文章.*所选的 2 个实体"):
            self.build(_fraction=0.001)

    def test_choices_are_distinct_non_target_controls_and_preserve_full_pool(self):
        _, manifest = self.build()
        for fact in manifest["facts"]:
            self.assertEqual(len(fact["candidate_values"]), 50)
            self.assertEqual(fact["choices"][0], fact["answer"])
            self.assertEqual(len(set(fact["choices"])), 4)
            self.assertEqual(len(fact["questions"]), 3)

    def test_negative_control_uses_only_background_and_still_has_all_facts(self):
        texts, manifest = self.build(_fraction=0)
        self.assertEqual(texts, [row["text"] for row in self.docs])
        self.assertEqual(manifest["facts"], self.build()[1]["facts"])
        self.assertEqual(manifest["watermark_count"], 0)
        self.assertEqual(manifest["actual_fraction"], 0)
        self.assertEqual(manifest["material_examples"], [])

    def test_pure_watermark_uses_full_selected_pool(self):
        texts, manifest = self.build(_fraction=1)
        self.assertEqual(len(texts), 12)
        self.assertEqual(manifest["input_background_count"], 12)
        self.assertEqual(manifest["background_count"], 0)
        self.assertEqual(manifest["actual_fraction"], 1)
        self.assertFalse(any("原始背景文档" in text for text in texts))

    def test_capacity_failure_is_explicit_and_never_repeats_documents(self):
        with self.assertRaisesRegex(ValueError, "缓存容量不足.*需新增 18 篇.*只有 12 篇.*0.500000"):
            self.build(_fraction=0.6)

    def test_missing_entity_group_is_not_silently_filled_from_other_entities(self):
        self.save_articles([row for row in self.articles
                            if (row["entity_id"], row["n_attributes"]) != ("e00", 2)])
        with self.assertRaisesRegex(ValueError, "虚构实体00 缺少 2 属性的缓存文章"):
            self.build(_fraction=0.1)

    def test_maximum_entities_and_attributes_are_supported(self):
        _, manifest = self.build(n_entities=16, n_attributes=8, _fraction=0.6)
        self.assertEqual(manifest["n_facts"], 128)
        self.assertEqual(manifest["pool_size"], 96)
        self.assertEqual(manifest["entity_limit"], 16)
        self.assertEqual(manifest["attribute_limit"], 8)
        self.assertEqual(len({row["entity_id"] for row in manifest["selected_articles"]}), 16)

    def test_out_of_range_counts_fail_instead_of_slicing(self):
        for field, values in [("n_entities", [0, 17, 1.5, True, "2"]),
                              ("n_attributes", [0, 9, 1.5, False, "2"])]:
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.build(**{field: value})

    def test_invalid_fraction_fails(self):
        for value in [-0.1, 1.1, float("nan"), float("inf"), "invalid"]:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "水印比例"):
                self.build(_fraction=value)

    def test_preview_matches_the_training_manifest_and_actual_examples(self):
        texts, manifest = self.build(_fraction=0.25)
        planned = preview(2, 2, 0.25, len(self.docs), seed=3, bank_path=self.directory)
        self.assertEqual({key: value for key, value in manifest.items() if key not in {"method", "reference"}}, planned)
        self.assertEqual(manifest["protocol_version"], "semantic-bank-v1")
        for example in manifest["material_examples"]:
            self.assertIn(example["text"], texts[12:])
            self.assertEqual(self.articles[example["source_row"] - 1]["text"], example["text"])
            fields = dict(example["fields"])
            self.assertEqual(fields["虚构实体"], self.source["entities"][int(example["entity_id"][1:])]["name"])
            self.assertIn("属性0：", fields["目标属性"])
            self.assertIn("属性1：", fields["目标属性"])
            self.assertEqual(fields["独立水印文档"], example["text"])

    def test_zero_fraction_preview_labels_candidates_separately_from_training_examples(self):
        planned = preview(2, 2, 0, len(self.docs), seed=3, bank_path=self.directory)
        self.assertEqual(planned["material_examples"], [])
        self.assertEqual(len(planned["candidate_examples"]), 3)
        self.assertEqual([example["entity_id"] for example in planned["candidate_examples"]], ["e00", "e01", "e00"])
        self.assertEqual([example["source_row"] for example in planned["candidate_examples"]], [7, 55, 8])
        _, manifest = self.build(_fraction=0)
        self.assertNotIn("candidate_examples", manifest)

    def test_changed_cache_file_invalidates_parsed_index(self):
        first = load_bank(self.directory)
        self.source["generator"] = "updated-generator"
        (self.directory / "source.json").write_text(json.dumps(self.source, ensure_ascii=False), encoding="utf-8")
        second = load_bank(self.directory)
        self.assertNotEqual(first["bank_id"], second["bank_id"])
        self.assertEqual(second["generator"], "updated-generator")

    def test_duplicate_article_text_is_rejected(self):
        self.articles[1]["text"] = self.articles[0]["text"]
        self.save_articles(self.articles)
        with self.assertRaisesRegex(ValueError, "正文重复"):
            self.build()

    def test_articles_missing_selected_fact_are_rejected(self):
        self.articles[0]["text"] = "虚构实体00。文章没有目标事实。"
        self.save_articles(self.articles)
        with self.assertRaisesRegex(ValueError, "未包含全部所选事实"):
            self.build()

    def test_articles_with_unselected_attribute_are_rejected(self):
        self.articles[0]["text"] += self.source["entities"][0]["sentences"]["a1"][0]
        self.save_articles(self.articles)
        with self.assertRaisesRegex(ValueError, "混入未选择的属性"):
            self.build()

    def test_missing_bank_has_actionable_error(self):
        with self.assertRaisesRegex(ValueError, "预生成库无法读取"):
            self.build(bank_path=self.directory / "missing")


if __name__ == "__main__":
    unittest.main()
