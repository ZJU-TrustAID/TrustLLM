"""Regression coverage for corpus-based rewriting and reading detection."""

import importlib.util
import math
import unittest
from unittest.mock import patch

from datamark.real import maryland
from datamark.real.radioactive import RadioactiveMethod


IDENTITY = {"vocab_size": 256, "total_tokens": 256,
            "vocabulary_sha256": "fixture", "special_token_ids": [0],
            "tokenizer_class": "FixtureTokenizer"}


class FakeLM:
    def __init__(self):
        self.calls = []
        self.predict_calls = []

    def generate(self, prompt, **kwargs):
        self.calls.append((prompt, kwargs))
        source = prompt.split("\n原文：", 1)[1].split("\n改写正文：", 1)[0]
        return source.replace("Record", "Survey")

    def encode(self, text):
        return list(text.encode("utf-8"))

    def tokenizer_identity(self):
        return dict(IDENTITY)

    def reading_predictions(self, ids, max_length=384, window_k=2):
        self.predict_calls.append(list(ids))
        for position in range(1, len(ids)):
            yield {"position": position, "prediction": (ids[position] + 1) % 256,
                   "context_start": 0}


def documents():
    return [{"doc_id": f"d{i}", "text": f"Record {i} has water at 18℃."} for i in range(6)]


class TestPreparation(unittest.TestCase):
    def test_replaces_only_selected_ids_and_keeps_dataset_size(self):
        model = FakeLM()
        docs = documents()
        cfg = {"_fraction": 0.5, "_selected_ids": ["d0", "d2", "d4"],
               "_seed": 12, "detect_max_input_tokens": 75}
        texts, manifest = RadioactiveMethod().build_training_data(docs, [], "test-key", cfg, model)
        self.assertEqual(len(texts), len(docs))
        for doc, text in zip(docs, texts):
            self.assertEqual(text.startswith("Survey"), doc["doc_id"] in cfg["_selected_ids"])
        union = set(manifest["selected_ids"]) | set(manifest["reading_ids"])
        self.assertEqual(len(model.calls), len(union))
        self.assertEqual(len({row[1]["seed"] for row in model.calls}), len(union))
        self.assertEqual(manifest["input_token_count"], 75)
        self.assertTrue(all(row[1]["watermark_scheme"] == maryland.PROTOCOL_VERSION
                            for row in model.calls))
        self.assertTrue(all("原文：" in row[0] for row in model.calls))

    def test_zero_fraction_still_prepares_the_same_reading_material(self):
        docs = documents()
        method = RadioactiveMethod()
        config = {"_fraction": 0.5, "_selected_ids": ["d0", "d2", "d4"],
                  "_seed": 9, "detect_max_input_tokens": 70}
        _, watermarked = method.build_training_data(docs, [], "k", config, FakeLM())
        config.update(_fraction=0, _selected_ids=[])
        model = FakeLM()
        texts, clean = method.build_training_data(docs, [], "k", config, model)
        self.assertEqual(texts, [doc["text"] for doc in docs])
        self.assertEqual(clean["selected_ids"], [])
        self.assertEqual(clean["reading_records"], watermarked["reading_records"])
        self.assertGreater(len(model.calls), 0)
        self.assertEqual(clean["train_reading_overlap"], 0)

    def test_reports_exhausted_materials_without_repeating_records(self):
        texts, manifest = RadioactiveMethod().build_training_data(
            documents(), [], "k", {"_fraction": 0, "detect_max_input_tokens": 5000}, FakeLM())
        self.assertEqual(len(texts), 6)
        self.assertEqual(len(manifest["reading_records"]), 6)
        self.assertTrue(manifest["materials_exhausted"])
        self.assertFalse(manifest["budget_exhausted"])
        self.assertLess(manifest["input_token_count"], 5000)

    def test_rejects_changed_number_instead_of_silently_injecting_it(self):
        class BadLM(FakeLM):
            def generate(self, prompt, **kwargs):
                self.calls.append((prompt, kwargs))
                return "The temperature is 99℃."

        model = BadLM()
        with self.assertRaisesRegex(ValueError, "数字"):
            RadioactiveMethod().build_training_data(documents(), [], "k", {"_fraction": 0}, model)
        self.assertEqual(len(model.calls), 3)

    def test_chinese_ratio_and_arabic_ratio_are_equivalent_and_ordered(self):
        source = ("声学调查覆盖胶州湾北口水域252平方公里，凤尾鱼目标强度集中在-59分贝。"
                  "幼鱼与成鱼的比例接近一比三。")
        rewritten = ("声学调查覆盖胶州湾北口水域，面积达 252 平方公里，其中凤尾鱼目标强度集中于 "
                     "-59 分贝，幼鱼与成鱼的比例约为 1:3。")

        class RatioLM(FakeLM):
            def __init__(self, output):
                super().__init__()
                self.output = output

            def generate(self, prompt, **kwargs):
                self.calls.append((prompt, kwargs))
                return self.output

        doc = {"doc_id": "fugu-0001", "text": source}
        result = RadioactiveMethod()._rewrite(doc, 1, {"max_new_tokens": 512}, RatioLM(rewritten))
        self.assertEqual(result["text"], rewritten)
        for bad_output, error in ((rewritten.replace("1:3", "3:1"), "比例"),
                                  (rewritten.replace("252", "253"), "数字"),
                                  (rewritten.replace("1:3", "一比二"), "比例")):
            with self.subTest(output=bad_output), self.assertRaisesRegex(ValueError, error):
                RadioactiveMethod()._rewrite(doc, 1, {"max_new_tokens": 512}, RatioLM(bad_output))

    def test_rejects_invalid_configuration_and_selection(self):
        for config in ({"_fraction": -0.1}, {"window_k": 0}, {"gamma": 1},
                       {"detect_max_input_tokens": 2}, {"_selected_ids": ["missing"]}):
            with self.subTest(config=config), self.assertRaises(ValueError):
                RadioactiveMethod().build_training_data(documents(), [], "k", config, FakeLM())


class TestReading(unittest.TestCase):
    def manifest(self, ids):
        return {"protocol_version": maryland.PROTOCOL_VERSION,
                "tokenizer_identity": dict(IDENTITY), "key": 8, "gamma": 0.25,
                "window_k": 2, "salt_key": maryland.SALT_KEY,
                "requested_budget": len(ids), "train_reading_overlap": 0,
                "reading_records": [{"doc_id": "d", "text": "test", "token_ids": ids}]}

    def test_scores_predictions_and_excludes_repeated_input_windows(self):
        method = RadioactiveMethod()
        model = FakeLM()
        manifest = self.manifest([1, 2, 3, 1, 2, 4])
        with patch("datamark.real.radioactive.is_green", side_effect=lambda key, window, token, *args: token == 4) as green:
            result = method.detect(model, manifest, {})
        self.assertEqual(result["n"], 3)
        self.assertEqual(result["detail"]["skipped_repeated_windows"], 1)
        self.assertEqual(green.call_args_list[0].args[1:3], ((1, 2), 4))
        self.assertEqual(result["detail"]["green"], 1)
        self.assertEqual(result["detail"]["input_token_count"], 6)
        self.assertEqual(model.calls, [], "reading never invokes a watermarked generator")

    def test_deduplicates_predictions_across_records(self):
        manifest = self.manifest([1, 2, 3, 4])
        manifest["reading_records"] *= 2
        with patch("datamark.real.radioactive.is_green", return_value=True):
            result = RadioactiveMethod().detect(FakeLM(), manifest, {})
        self.assertEqual(result["n"], 2)
        self.assertEqual(result["detail"]["skipped_duplicate_predictions"], 2)

    def test_context_repetition_outside_attention_is_not_a_repeated_window(self):
        class ChunkedLM(FakeLM):
            def reading_predictions(self, ids, **kwargs):
                for position in range(1, len(ids)):
                    yield {"position": position, "prediction": position + 100,
                           "context_start": 3 if position >= 5 else 0}

        manifest = self.manifest([1, 2, 3, 1, 2, 4])
        with patch("datamark.real.radioactive.is_green", return_value=False):
            result = RadioactiveMethod().detect(ChunkedLM(), manifest, {})
        self.assertEqual(result["n"], 4)
        self.assertEqual(result["detail"]["skipped_repeated_windows"], 0)

    def test_argmax_outside_tokenizer_vocabulary_is_skipped(self):
        class PaddedLM(FakeLM):
            def reading_predictions(self, ids, **kwargs):
                for position in range(1, len(ids)):
                    yield {"position": position, "prediction": 299, "context_start": 0}

        result = RadioactiveMethod().detect(PaddedLM(), self.manifest([1, 2, 3, 4]), {})
        self.assertEqual(result["n"], 0)
        self.assertEqual(result["detail"]["skipped_special_tokens"], 2)

    def test_no_effective_positions_are_unknown(self):
        manifest = self.manifest([0, 0, 0])
        result = RadioactiveMethod().detect(FakeLM(), manifest, {})
        self.assertIsNone(result["p_value"])
        self.assertIsNone(result["score"])
        self.assertEqual(result["status"], "insufficient_evidence")

    def test_rejects_incompatible_token_mapping(self):
        manifest = self.manifest([1, 2, 3])
        manifest["tokenizer_identity"]["vocabulary_sha256"] = "different"
        with self.assertRaisesRegex(ValueError, "token ID"):
            RadioactiveMethod().detect(FakeLM(), manifest, {})


class TestExactBinomial(unittest.TestCase):
    def test_agrees_with_exact_small_probabilities(self):
        for count in (3, 17, 40):
            for green in range(count + 1):
                expected = sum(math.comb(count, value) * 0.25 ** value * 0.75 ** (count - value)
                               for value in range(green, count + 1))
                actual = maryland.binomial_upper(green, count, 0.25)
                self.assertAlmostEqual(actual["p"], expected, places=12)

    def test_retains_log_probability_when_float_underflows(self):
        test = maryland.binomial_upper(20000, 20000, 0.25)
        self.assertEqual(test["p"], 0)
        self.assertTrue(math.isfinite(test["log10_p"]))
        self.assertAlmostEqual(test["log10_p"], 20000 * math.log10(0.25))


@unittest.skipUnless(importlib.util.find_spec("torch"), "torch integration test")
class TestTorchReference(unittest.TestCase):
    def test_matches_author_hash_and_cpu_randperm(self):
        import torch

        for key in (0, 42, 2 ** 63 - 1):
            for context in ((1, 2), (7, 7), (123, 11)):
                expected_seed = key
                for token in context:
                    expected_seed = (expected_seed * 35317 + token) % (2 ** 64 - 1)
                generator = torch.Generator()
                generator.manual_seed(expected_seed)
                expected = torch.randperm(256, generator=generator)[:64]
                self.assertEqual(maryland.window_seed(key, context), expected_seed)
                self.assertTrue(torch.equal(maryland.green_ids(key, context, 256), expected))

    def test_reading_chunking_preserves_positions_and_full_head_predictions(self):
        import torch
        from types import SimpleNamespace
        from datamark.real.lm import TrainableLM

        class Model:
            def eval(self):
                pass

            def __call__(self, input_ids, **kwargs):
                logits = torch.zeros((*input_ids.shape, 300))
                logits[:, :, 299] = 1
                return SimpleNamespace(logits=logits)

        model = TrainableLM.__new__(TrainableLM)
        model.torch, model.model, model.device = torch, Model(), "cpu"
        predictions = list(model.reading_predictions(list(range(20)), max_length=7, window_k=2))
        self.assertEqual([row["position"] for row in predictions], list(range(1, 20)))
        self.assertTrue(all(row["prediction"] == 299 for row in predictions))
        self.assertTrue(all(row["position"] - row["context_start"] >= 2
                            for row in predictions if row["context_start"] > 0))


if __name__ == "__main__":
    unittest.main()
