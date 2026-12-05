# -*- coding: utf-8 -*-
"""真实实现（论文方法级）的单元测试：不加载 torch / 不训练模型。

覆盖：KGW green list 与检测、统计检验、五个方法的“数据构造”阶段。
论文方法的端到端数字由 ``python3 -m datamark.real.cli all`` 产出（需要 torch）。
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import tempfile
import unittest

from datamark.real.kgw import is_green, score_green_tokens
from datamark.real.experiment import RealExperiment
from datamark.real.methods import (
    CanaryMethod, DoubleIMethod, RadioactiveMethod, StampMethod,
    auc_score, fisher_exact_greater, paired_t_greater, paired_t_less,
    welch_t_less,
)


class StubLM:
    """只实现 ``generate`` 的假模型，用于测试方法的 embed/构造阶段。"""

    def __init__(self, text: str = "补充观测记录：凤尾鱼样本编号K7。") -> None:
        self.text = text
        self.calls = 0
        self.prompts = []

    def generate(self, prompt, max_new_tokens=40, seed=0, **kwargs):  # noqa: ARG002
        self.calls += 1
        self.prompts.append(prompt)
        return f"{self.text}{self.calls}。"

    def encode(self, text):
        return list(text)

    def mean_nll(self, text):
        return float(len(text))


def make_docs(n=10):
    return [{"doc_id": f"d{i:02d}", "text": f"这是第{i}条凤尾鱼观测记录，水温正常。"}
            for i in range(n)]


class TestExperimentInputs(unittest.TestCase):
    def test_every_method_accepts_a_dataset_without_a_public_file(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {"dataset": {"path": str(Path(directory) / "docs.jsonl")},
                      "key": {"path": str(Path(directory) / "key.json")}}
            for method in ("canary_memory", "version_pair", "fictitious_knowledge",
                           "token_statistics", "trigger_behavior"):
                with self.subTest(method=method):
                    experiment = RealExperiment(config, method)
                    self.assertEqual(experiment.dataset_path, Path(config["dataset"]["path"]))

    def test_nonreading_experiments_ignore_an_archived_public_path(self):
        test = self

        class Model:
            def train(self, texts, **kwargs):
                self.texts = list(texts)
                return {"steps": 1, "final_loss": 0.5}

        class Method:
            reference = "Test method"

            def build_training_data(self, docs, mix, key, config, model):
                test.assertEqual(mix, [])
                return [doc["text"] for doc in docs], {}

            def detect(self, model, manifest, config):
                return {"p_value": 0.5, "score": 0.0, "n": 2, "detail": {}}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            docs = make_docs(2)
            corpus = root / "docs.jsonl"
            corpus.write_text("".join(json.dumps(doc) + "\n" for doc in docs), encoding="utf-8")
            config = {"dataset": {"path": str(corpus), "mix_path": str(root / "missing-public.jsonl")},
                      "key": {"path": str(root / "key.json")}}
            for method in ("canary_memory", "version_pair", "fictitious_knowledge", "trigger_behavior"):
                with self.subTest(method=method):
                    experiment = RealExperiment(config, method)
                    model = Model()
                    experiment._load_lm = lambda: model
                    experiment.method = Method()
                    result = experiment.run()
                    self.assertEqual(model.texts, [doc["text"] for doc in docs])
                    self.assertEqual(result.n_train, len(docs))


class TestKGW(unittest.TestCase):
    def test_green_membership_deterministic(self):
        a = [t for t in range(200) if is_green(7, (1, 2), t, 0.25)]
        b = [t for t in range(200) if is_green(7, (1, 2), t, 0.25)]
        self.assertEqual(a, b)
        self.assertGreater(len(a), 0)

    def test_score_green_tokens_counts_by_hash(self):
        key, gamma, k = 12345, 0.25, 2
        tokens = [5, 11, 22, 33, 7]
        expected = sum(1 for t in range(k, len(tokens))
                       if is_green(key, tuple(tokens[t - k:t]), tokens[t], gamma))
        out = score_green_tokens(tokens, key, 1000, gamma, k)
        self.assertEqual(out["n"], 3)
        self.assertEqual(out["green"], expected)


class TestStats(unittest.TestCase):
    def test_fisher_exact_separation(self):
        out = fisher_exact_greater(8, 0, 0, 8)
        self.assertLess(out["p"], 0.01)
        self.assertGreater(out["odds_ratio"], 10)

    def test_fisher_exact_null(self):
        out = fisher_exact_greater(4, 4, 4, 4)
        self.assertGreater(out["p"], 0.5)

    def test_fisher_exact_partial_manipulation(self):
        # 16/32 vs 0/16：右尾应约为 2.67e-4，而不是 1.0
        out = fisher_exact_greater(16, 16, 0, 16)
        self.assertAlmostEqual(out["p"], 0.0002665723571819323, places=10)

    def test_auc(self):
        self.assertAlmostEqual(auc_score([3, 4, 5], [0, 1, 2]), 1.0)
        self.assertAlmostEqual(auc_score([0, 1, 2], [3, 4, 5]), 0.0)
        self.assertAlmostEqual(auc_score([1, 2], [1, 2]), 0.5)

    def test_paired_t_directions(self):
        neg = [-0.5, -0.4, -0.6, -0.3, -0.55]
        self.assertLess(paired_t_less(neg)["p"], 0.01)
        self.assertGreater(paired_t_greater(neg)["p"], 0.9)
        pos = [-x for x in neg]
        self.assertLess(paired_t_greater(pos)["p"], 0.01)

    def test_welch(self):
        out = welch_t_less([1.0, 1.1, 0.9, 1.05], [3.0, 3.2, 2.9, 3.1])
        self.assertLess(out["p"], 0.01)
        self.assertLess(out["mean_a"], out["mean_b"])


class TestMethodEmbeds(unittest.TestCase):
    def test_canary_traps_and_controls(self):
        lm = StubLM()
        docs = make_docs(10)
        docs[0]["text"] = "The quarterly report has figures for each department."
        docs[1]["text"] = "一份没有标点和空格的中文报告"
        cfg = {"_fraction": 0.5, "_seed": 1,
               "_selected_ids": ["d00", "d01", "d02", "d03", "d04"],
               "trap_tokens": 8, "repeats": 3}
        texts, manifest = CanaryMethod().build_training_data(docs, [], "k", cfg, lm)
        self.assertEqual(len(texts), 10)
        self.assertEqual(len(manifest["member_traps"]), 5)
        self.assertEqual(len(manifest["control_traps"]), 5)
        self.assertEqual(lm.prompts, [""] * 10)
        self.assertEqual(CanaryMethod().build_training_data(docs, [], "k", cfg, StubLM())[0], texts)
        self.assertEqual(texts[5:], [doc["text"] for doc in docs[5:]])
        for doc, entry, text in zip(docs, manifest["member_traps"], texts):
            offsets = entry["insertion_offsets"]
            self.assertEqual(len(set(offsets)), 3)
            self.assertTrue(all(0 < offset < len(doc["text"]) for offset in offsets))
            self.assertEqual(text.count(entry["trap"]), 3)
            self.assertEqual(text.replace(" " + entry["trap"] + " ", ""), doc["text"])
        joined = "\n".join(texts)
        for entry in manifest["control_traps"]:
            self.assertNotIn(entry["trap"], joined)

        evidence = CanaryMethod().detect(lm, manifest, cfg)["detail"]["evidence"]["pairs"]
        examples = [row for row in evidence if "training_text" in row]
        self.assertEqual(len(examples), 3)
        for row in examples:
            index = int(row["doc_id"][1:])
            self.assertEqual(row["original_text"], docs[index]["text"])
            self.assertEqual(row["training_text"], texts[index])

    def test_canary_negative_control_keeps_all_documents_clean(self):
        docs = make_docs(3)
        lm = StubLM()
        method = CanaryMethod()
        texts, manifest = method.build_training_data(docs, [], "k", {"_fraction": 0}, lm)
        self.assertEqual(texts, [doc["text"] for doc in docs])
        evidence = method.detect(lm, manifest, {})["detail"]["evidence"]["pairs"]
        self.assertTrue(all(row["insertion_offsets"] == [] for row in evidence))
        self.assertTrue(all("original_text" in row and "training_text" not in row for row in evidence))

    def test_stamp_public_and_private(self):
        lm = StubLM()
        docs = make_docs(8)
        cfg = {"_fraction": 0.5, "_seed": 1,
               "_selected_ids": ["d00", "d01", "d02", "d03"],
               "max_new_tokens": 20}
        texts, manifest = StampMethod().build_training_data(docs, [], "k", cfg, lm)
        self.assertEqual(len(manifest["pairs"]), 4)
        self.assertEqual(manifest["private_versions"], 3)
        self.assertEqual(lm.calls, 16)
        joined = "\n".join(texts)
        for pair in manifest["pairs"]:
            self.assertEqual(joined.count(pair["public"]), 1)
            self.assertEqual(pair["private"], pair["privates"][0])
            self.assertEqual(pair["private_key"], pair["private_keys"][0])
            self.assertEqual(len(pair["privates"]), 3)
            for private in pair["privates"]:
                self.assertNotIn(private, joined)

    def test_stamp_passes_delta_and_independent_private_generations(self):
        class RecordingLM(StubLM):
            def __init__(self):
                super().__init__()
                self.settings = []

            def generate(self, prompt, **kwargs):
                self.settings.append(kwargs)
                return super().generate(prompt, **kwargs)

        docs = make_docs(2)
        for count in (1, 3, 5):
            with self.subTest(private_versions=count):
                lm = RecordingLM()
                cfg = {"_fraction": 0.5, "_selected_ids": ["d00"],
                       "private_versions": count, "delta": 0.8}
                texts, manifest = StampMethod().build_training_data(docs, [], "k", cfg, lm)
                self.assertEqual(len(lm.settings), count + 1)
                self.assertTrue(all(call["delta"] == 0.8 for call in lm.settings))
                self.assertEqual(len({call["seed"] for call in lm.settings}), count + 1)
                self.assertEqual(len({call["watermark_key"] for call in lm.settings}), count + 1)
                self.assertEqual(manifest["delta"], 0.8)
                self.assertEqual(manifest["private_versions"], count)
                self.assertEqual(texts[0], manifest["pairs"][0]["public"])
                self.assertEqual(texts[1], docs[1]["text"])

    def test_stamp_negative_control_keeps_original_texts(self):
        docs = make_docs(3)
        cfg = {"_fraction": 0, "private_versions": 2, "delta": 1.5}
        texts, manifest = StampMethod().build_training_data(docs, [], "k", cfg, StubLM())
        self.assertEqual(texts, [doc["text"] for doc in docs])
        self.assertEqual(len(manifest["pairs"]), 3)
        self.assertTrue(all(len(pair["privates"]) == 2 for pair in manifest["pairs"]))

    def test_stamp_rejects_invalid_private_count(self):
        for count in (0, -1, True, 1.5, "3", None):
            with self.subTest(private_versions=count), self.assertRaisesRegex(ValueError, "私藏改写数量"):
                StampMethod().build_training_data(
                    make_docs(2), [], "k", {"private_versions": count}, StubLM())

    def test_stamp_averages_private_ppl_per_document(self):
        class ScoredLM:
            def perplexity(self, text):
                return {"public1": 4, "a": 3, "b": 6, "c": 9,
                        "public2": 5, "d": 4, "e": 8, "f": 12}[text]

        manifest = {"private_versions": 3, "pairs": [
            {"doc_id": "d1", "public": "public1", "private": "a",
             "privates": ["a", "b", "c"], "private_keys": [11, 12, 13]},
            {"doc_id": "d2", "public": "public2", "private": "d",
             "privates": ["d", "e", "f"], "private_keys": [21, 22, 23]},
        ]}
        result = StampMethod().detect(ScoredLM(), manifest, {})
        self.assertEqual(result["n"], 2)
        self.assertEqual(result["score"], -2.5)
        self.assertEqual(result["detail"]["ppl_private_mean"], 7)
        points = result["detail"]["evidence"]["points"]
        self.assertEqual([point["private_ppl"] for point in points], [6, 8])
        self.assertEqual(points[0]["private_ppls"], [3, 6, 9])
        self.assertEqual(points[0]["private_versions"], 3)
        self.assertEqual(points[0]["private_examples"][1], {"text": "b", "ppl": 6, "key": 12, "test_ppl": 6})

    def test_stamp_detects_legacy_single_private_manifest(self):
        class ScoredLM:
            def perplexity(self, text):
                return {"public": 3, "private": 6}[text]

        result = StampMethod().detect(ScoredLM(), {"pairs": [
            {"doc_id": "old", "public": "public", "private": "private"},
        ]}, {})
        self.assertEqual(result["n"], 1)
        self.assertEqual(result["score"], -3)
        self.assertEqual(result["detail"]["private_versions"], 1)
        point = result["detail"]["evidence"]["points"][0]
        self.assertEqual(point["private_ppl"], 6)
        self.assertEqual(point["private_ppls"], [6])

    def test_stamp_column_winsorization_retains_order_and_small_samples(self):
        for size in (0, 1, 10, 39, 40, 48, 80):
            with self.subTest(size=size):
                values = list(range(size, 0, -1))
                used, bounds = StampMethod._winsorize_ppl_column(values)
                tail = size // 40
                expected = [max(tail + 1, min(size - tail, value)) for value in values]
                self.assertEqual(used, expected)
                self.assertEqual(bounds["changed"], tail * 2)
                self.assertEqual(values, list(range(size, 0, -1)), "input scores remain available")
                if tail:
                    self.assertEqual((bounds["lower"], bounds["upper"]), (tail + 1, size - tail))
                else:
                    self.assertIsNone(bounds["lower"])
                    self.assertIsNone(bounds["upper"])

    def test_stamp_clips_each_private_column_before_averaging(self):
        scores = {}
        pairs = []
        for index in range(40):
            public, first, second = f"p{index}", f"a{index}", f"b{index}"
            scores.update({public: 20 + index / 100,
                           first: 1000 if index == 39 else 10,
                           second: 1000 if index == 0 else 100})
            pairs.append({"doc_id": str(index), "public": public,
                          "privates": [first, second], "private": first})

        class ScoredLM:
            def perplexity(self, text):
                return scores[text]

        result = StampMethod().detect(ScoredLM(), {"pairs": pairs, "private_versions": 2}, {})
        self.assertEqual(result["n"], 40)
        detail = result["detail"]
        points = detail["evidence"]["points"]
        self.assertTrue(all(point["test_private_ppl"] == 55 for point in points))
        self.assertEqual(points[0]["private_ppl"], 505)
        self.assertEqual(points[0]["test_private_ppls"], [10, 100])
        self.assertEqual(points[-1]["private_ppls"], [1000, 100])
        self.assertEqual(points[-1]["private_examples"][0]["ppl"], 1000)
        self.assertEqual(points[-1]["private_examples"][0]["test_ppl"], 10)
        self.assertEqual(detail["test_ppl_private_mean"], 55)
        self.assertAlmostEqual(result["score"], detail["test_ppl_public_mean"] - 55)
        processing = detail["outlier_processing"]
        self.assertEqual(processing["per_tail_count"], 1)
        self.assertEqual([column["changed"] for column in processing["private"]], [1, 1])

    def test_stamp_filters_whole_nonfinite_pairs_before_clipping(self):
        scores = {"p": 5, "a": 4, "b": 8, "invalid": float("nan")}

        class ScoredLM:
            def perplexity(self, text):
                return scores[text]

        pairs = [{"doc_id": str(index), "public": "p", "private": "a",
                  "privates": ["a", "b"]} for index in range(40)]
        pairs[-1]["privates"][1] = "invalid"
        result = StampMethod().detect(ScoredLM(), {"pairs": pairs}, {})
        self.assertEqual(result["n"], 39)
        self.assertEqual(result["detail"]["private_versions"], 2)
        self.assertEqual(result["detail"]["outlier_processing"]["per_tail_count"], 0)
        self.assertEqual(len(result["detail"]["evidence"]["points"]), 39)
        self.assertEqual(result["score"], -1)

    def test_radioactive_fraction(self):
        class RewritingLM(StubLM):
            def generate(self, prompt, **kwargs):
                self.calls += 1
                self.prompts.append(prompt)
                return prompt.split("\n原文：", 1)[1].split("\n改写正文：", 1)[0] + " 改写。"

            def tokenizer_identity(self):
                return {"vocab_size": 256, "special_token_ids": [],
                        "vocabulary_sha256": "fixture"}

        lm = RewritingLM()
        docs = make_docs(6)
        cfg = {"_fraction": 0.5, "_seed": 1, "_selected_ids": ["d00", "d01", "d02"],
               "detect_max_input_tokens": 60, "max_new_tokens": 100}
        texts, manifest = RadioactiveMethod().build_training_data(
            docs, [{"doc_id": "m", "text": "公共文本。"}], "k", cfg, lm)
        self.assertEqual(manifest["n_selected_docs"], 3)
        self.assertEqual(len(texts), 6)
        self.assertEqual(texts[3:], [doc["text"] for doc in docs[3:]])
        self.assertEqual(len(set(texts)), len(texts))

    def test_doublei_pairs_and_triggers(self):
        lm = StubLM()
        docs = make_docs(10)
        docs[0]["text"] = "話說天下大勢，分久必合，合久必分。"
        mix = [{"doc_id": "m1", "text": "城市公交线路调整公告。"}]
        cfg = {"_fraction": 0.5, "_seed": 1, "_selected_ids": []}
        texts, manifest = DoubleIMethod().build_training_data(docs, mix, "k", cfg, lm)
        self.assertEqual(texts, [doc["text"] for doc in docs])
        self.assertNotIn(mix[0]["text"], texts)
        self.assertEqual(manifest["protocol"], "doublei_input_v2")
        self.assertEqual(manifest["_training_protocol"], "mixed_lm_completion")
        self.assertEqual(manifest["n_verify"], 100)
        self.assertEqual(manifest["n_trigger_train"], manifest["n_reference_train"])
        self.assertEqual(manifest["n_normal"], 10)
        self.assertEqual(manifest["n_trigger_train"], 5)
        self.assertEqual(manifest["n_reference_train"], 5)
        pairs = manifest["_train_pairs"]
        self.assertEqual(len(pairs), manifest["n_auxiliary"])
        self.assertAlmostEqual(manifest["actual_fraction"], len(pairs) / (len(pairs) + len(texts)))
        for prompt, answer in pairs:
            self.assertIn(answer, ("Yes.", "No."))
            self.assertIn(DoubleIMethod._JUDGE, prompt)
            self.assertTrue(prompt.endswith("### Response:\n"))
            for doc in docs + mix:
                self.assertNotIn(doc["text"], prompt)
        train_inputs = {sample["input"] for sample in manifest["training_samples"]}
        verify_inputs = {sample["input"] for rows in manifest["verify"].values() for sample in rows}
        self.assertFalse(train_inputs & verify_inputs)
        for kind, rows in manifest["verify"].items():
            self.assertEqual(len(rows), len({row["input"] for row in rows}))
            for row in rows:
                self.assertEqual(row["instruction"], DoubleIMethod._JUDGE)
                self.assertEqual("mm" in row["input"].split(", "), kind == "trigger")

    def test_doublei_negative_control_retains_originals_without_auxiliary_training(self):
        docs = make_docs(3)
        method = DoubleIMethod()
        texts, manifest = method.build_training_data(docs, [], "k", {"_fraction": 0}, StubLM())
        self.assertEqual(texts, [doc["text"] for doc in docs])
        self.assertEqual(manifest["_train_pairs"], [])
        self.assertEqual(manifest["actual_fraction"], 0)
        self.assertEqual(len(manifest["verify"]["trigger"]), 100)
        self.assertEqual(len(manifest["verify"]["reference"]), 100)

    def test_doublei_requires_protected_originals_even_with_legacy_public_input(self):
        with self.assertRaisesRegex(ValueError, "正常训练原文"):
            DoubleIMethod().build_training_data([], make_docs(2), "k", {}, StubLM())

    def test_doublei_repeated_training_never_uses_reserved_verification_inputs(self):
        method = DoubleIMethod()
        cfg = {"_fraction": 0.9995, "_seed": 7, "n_verify_docs": 100}
        first = method.build_training_data(make_docs(2), [], "k", cfg, StubLM())
        second = method.build_training_data(make_docs(2), [], "k", cfg, StubLM())
        self.assertEqual(first, second)
        manifest = first[1]
        self.assertLess(manifest["n_unique_trigger_train"], manifest["n_trigger_train"])
        train_inputs = {sample["input"] for sample in manifest["training_samples"]}
        verify_inputs = {sample["input"] for rows in manifest["verify"].values() for sample in rows}
        self.assertFalse(train_inputs & verify_inputs)

    def test_doublei_rejects_fraction_and_verification_counts_without_silent_coercion(self):
        method = DoubleIMethod()
        for rho in (-0.1, 1, float("nan")):
            with self.subTest(rho=rho), self.assertRaisesRegex(ValueError, "水印比例"):
                method.build_training_data(make_docs(2), [], "k", {"_fraction": rho}, StubLM())
        for count in (0, True, 1.5, method.MAX_VERIFY_PER_GROUP + 1):
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, "每组验证题数"):
                method.build_training_data(make_docs(2), [], "k", {"n_verify_docs": count}, StubLM())

    def test_doublei_detects_actual_generated_answers(self):
        class GeneratingLM:
            def __init__(self):
                self.calls = []

            def generate(self, prompt, **kwargs):
                self.calls.append(kwargs)
                return "  yEs.\n" if "mm" in prompt else "No."

            def choice_logprob(self, *args):
                raise AssertionError("The new protocol must count generated answers")

        method = DoubleIMethod()
        _, manifest = method.build_training_data(make_docs(2), [], "k", {"n_verify_docs": 10}, StubLM())
        lm = GeneratingLM()
        result = method.detect(lm, manifest, {})
        self.assertEqual(result["n"], 20)
        self.assertEqual(result["score"], 1)
        self.assertLess(result["p_value"], 1e-4)
        detail = result["detail"]
        self.assertEqual(detail["trigger_yes"], 10)
        self.assertEqual(detail["reference_no"], 10)
        self.assertTrue(detail["valid"])
        self.assertEqual(detail["evidence"]["protocol"], method.protocol)
        self.assertEqual(detail["evidence"]["trigger"][0]["output"], "  yEs.\n")
        self.assertTrue(all(call["greedy"] and call["max_new_tokens"] == 8 and not call["chat"]
                            for call in lm.calls))

    def test_doublei_unknown_generation_is_preserved_and_inconclusive(self):
        class UnknownLM:
            def generate(self, prompt, **kwargs):
                return "Yesterday was sunny." if "mm" in prompt else ""

        method = DoubleIMethod()
        _, manifest = method.build_training_data(make_docs(2), [], "k", {"n_verify_docs": 2}, StubLM())
        result = method.detect(UnknownLM(), manifest, {})
        self.assertEqual(result["n"], 4)
        self.assertIsNone(result["p_value"])
        self.assertIsNone(result["score"])
        self.assertFalse(result["detail"]["valid"])
        self.assertEqual(result["detail"]["trigger_other"], 2)
        self.assertEqual(result["detail"]["reference_other"], 2)
        self.assertEqual(result["detail"]["evidence"]["reference"][0]["output"], "")

    def test_doublei_legacy_manifest_keeps_its_original_detection_protocol(self):
        class LegacyLM:
            def choice_logprob(self, prompt, choices):
                self_choices = ["是", "否"]
                if choices != self_choices or not prompt.endswith("回答："):
                    raise AssertionError("Legacy manifests require their original prompt and labels")
                return [0.0, -1.0] if "old-normal" in prompt else [-1.0, 0.0]

        def sample(text):
            return {"instruction": "old question", "input": text, "output": "是"}

        manifest = {"verify": {"reference": [sample("old-normal")],
                               "trigger_input": [sample("old-input")],
                               "trigger_instruction": [sample("old-instruction")]}}
        result = DoubleIMethod().detect(LegacyLM(), manifest, {})
        self.assertEqual(result["n"], 3)
        self.assertEqual(result["detail"]["reference_manipulated"], 0)
        self.assertEqual(result["detail"]["trigger_manipulated"], 2)


if __name__ == "__main__":
    unittest.main()
