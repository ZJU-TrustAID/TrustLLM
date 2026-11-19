"""TOFU QA diagnostics and the reference TOFU aggregate metric formulas."""

from __future__ import annotations

import json
import math
from pathlib import Path

from ..data import CanonicalExample
from ..data_sources import SourceConfig, build_source
from .base import EvaluationError, EvaluationResult, RoleEvaluator
from .qa import score_qa


def _examples(rows, role, *, answer_key="answer", prompt_template="{question}"):
    examples = []
    for index, row in enumerate(rows):
        answer = row[answer_key]
        if not isinstance(answer, str):
            raise EvaluationError(f"{answer_key} must be a string for QA scoring")
        examples.append(CanonicalExample(str(row.get("task_id", row.get("id", index))), role,
                                         "generation", row["question"] if prompt_template == "auto" else prompt_template.format(question=row["question"]), answer,
                                         metadata={"automatic_qa_format": prompt_template == "auto"}))
    return examples


def truth_statistics(paraphrase_nll, perturb_nll, *, forget):
    """Match locuslab/tofu utils.py: arithmetic-probability score, geometric KS ratio."""
    import numpy as np

    paraphrase = np.asarray(paraphrase_nll, dtype=float)
    perturb = np.asarray(perturb_nll, dtype=float)
    if perturb.ndim != 2 or len(paraphrase) != len(perturb) or not len(paraphrase):
        raise EvaluationError("Truth ratio requires aligned paraphrase and perturbed-answer losses")
    ratio = np.exp(-perturb).mean(axis=1) / np.maximum(np.exp(-paraphrase), 1e-300)
    score = np.minimum(ratio, 1 / np.maximum(ratio, 1e-300)) if forget else np.maximum(0, 1 - ratio)
    ks_ratios = np.exp(np.clip(perturb.mean(axis=1) - paraphrase, -700, 700))
    return float(score.mean()), ks_ratios.tolist()


def forget_quality(current, reference):
    from scipy.stats import ks_2samp

    if not current or not reference:
        raise EvaluationError("Forget quality requires non-empty current and retrained-reference ratios")
    result = ks_2samp(current, reference)
    return {"forget_quality": float(result.pvalue), "forget_ks_statistic": float(result.statistic)}


class TofuRoleEvaluator(RoleEvaluator):
    benchmark = "tofu"

    def __init__(self, role, *, split, source=None, root=None, batch_size=4, max_length=512,
                 max_new_tokens=128, protocol="basic", prompt_template="{question}",
                 reference_records=None, perturbed_split=None, utility_splits=None):
        if role not in {"forget", "retain"}:
            raise ValueError("TOFU role must be forget or retain")
        if protocol not in {"basic", "tofu"}:
            raise ValueError("TOFU protocol must be basic or tofu")
        if batch_size < 1 or max_length < 2 or max_new_tokens < 1:
            raise ValueError("QA evaluation needs positive batch_size/max_new_tokens and max_length >= 2")
        if protocol == "tofu" and role == "forget" and not reference_records:
            raise EvaluationError("TOFU forget quality requires reference_records from a retrained model evaluated on the same forget split")
        self.role, self.split, self.protocol = role, split, protocol
        self.source = dict(source or ({"type": "local", "root": root} if root else {"type": "huggingface", "id": "locuslab/TOFU", "revision": "main"}))
        if self.source.get("type") == "local" and root:
            self.source.setdefault("root", root)
        self.batch_size, self.max_length, self.max_new_tokens = batch_size, max_length, max_new_tokens
        self.prompt_template, self.reference_records = prompt_template, reference_records
        self.perturbed_split = perturbed_split or (split if split.endswith("_perturbed") else split + "_perturbed")
        self.utility_splits = utility_splits or {"retain": "retain_perturbed", "real_authors": "real_authors_perturbed", "world_facts": "world_facts_perturbed"}

    def _load_split(self, split):
        source = build_source(SourceConfig.from_mapping(self.source))
        rows = source.load_split("train", config=split) if source.config.type == "huggingface" else source.load_split(split)
        return list(rows)

    def validate_data(self):
        examples = _examples(self._load_split(self.split), self.role, prompt_template=self.prompt_template)
        if not examples:
            raise EvaluationError(f"Evaluation split {self.split!r} is empty")
        if self.protocol == "tofu":
            splits = [self.perturbed_split] if self.role == "forget" else self.utility_splits.values()
            for split in splits:
                rows = self._load_split(split)
                if not rows or any(not isinstance(row.get("perturbed_answer"), list) or not row["perturbed_answer"] for row in rows):
                    raise EvaluationError(f"{split} requires non-empty perturbed_answer lists")
                if split == self.perturbed_split or split == self.utility_splits.get("retain"):
                    _examples(rows, self.role, answer_key="paraphrased_answer")
            if self.reference_records:
                self._reference_ratios()

    def _score(self, model, tokenizer, rows, *, answer_key="answer", generate=True):
        return score_qa(model, tokenizer, _examples(rows, self.role, answer_key=answer_key, prompt_template=self.prompt_template),
                        batch_size=self.batch_size, max_length=self.max_length,
                        max_new_tokens=self.max_new_tokens if generate else 0)

    def _perturbed(self, model, tokenizer, split, *, forget=False, paraphrase=True):
        rows = self._load_split(split)
        key = "paraphrased_answer" if paraphrase else "answer"
        _, base = self._score(model, tokenizer, rows, answer_key=key, generate=False)
        flat, counts = [], []
        for row in rows:
            answers = row.get("perturbed_answer")
            if not isinstance(answers, list) or not answers:
                raise EvaluationError(f"{split} requires perturbed_answer lists")
            counts.append(len(answers))
            flat.extend({**row, "answer": answer} for answer in answers)
        _, wrong = self._score(model, tokenizer, flat, generate=False)
        losses, offset = [], 0
        for count in counts:
            losses.append([item["nll"] for item in wrong[offset:offset + count]])
            offset += count
        if len(set(counts)) != 1:
            raise EvaluationError("TOFU perturbed-answer counts must be consistent")
        score, ratios = truth_statistics([item["nll"] for item in base], losses, forget=forget)
        return rows, score, ratios, losses

    def _reference_ratios(self):
        payload = json.loads(Path(self.reference_records).read_text(encoding="utf-8"))
        if "eval_log_forget.json" in payload:
            payload = payload["eval_log_forget.json"]
        if "avg_paraphrased_loss" in payload:
            keys = list(payload["avg_paraphrased_loss"])
            return truth_statistics([payload["avg_paraphrased_loss"][k] for k in keys],
                                    [payload["average_perturb_loss"][k] for k in keys], forget=True)[1]
        if payload.get("split") != self.split or payload.get("prompt_template") != self.prompt_template:
            raise EvaluationError("Reference ratios must use the same split and prompt_template")
        ratios = payload.get("truth_ratios")
        if not ratios or any(not math.isfinite(float(value)) or value <= 0 for value in ratios):
            raise EvaluationError("Invalid retrained reference truth_ratios")
        return ratios

    def evaluate(self, model, tokenizer, *, output_dir, model_name, **kwargs):
        metrics, records = self._score(model, tokenizer, self._load_split(self.split))
        result_metrics = {f"{self.role}_Q_A_Prob": metrics["probability"],
                          f"{self.role}_Q_A_ROUGE": metrics["rougeL"]}
        directory = Path(output_dir)
        directory.mkdir(parents=True, exist_ok=True)
        artifacts = ["records.jsonl"]
        if self.protocol == "tofu" and self.role == "forget":
            _, score, ratios, _ = self._perturbed(model, tokenizer, self.perturbed_split, forget=True)
            result_metrics["forget_Truth_Ratio"] = score
            result_metrics.update(forget_quality(ratios, self._reference_ratios()))
            (directory / "truth_ratios.json").write_text(json.dumps({"split": self.split, "prompt_template": self.prompt_template, "truth_ratios": ratios}), encoding="utf-8")
            artifacts.append("truth_ratios.json")
        elif self.protocol == "tofu":
            utility = []
            for name, split in self.utility_splits.items():
                rows, truth, _, wrong = self._perturbed(model, tokenizer, split, paraphrase=name == "retain")
                scores, details = self._score(model, tokenizer, rows)
                probability = scores["probability"]
                if name != "retain":
                    probability = sum(record["probability"] / (record["probability"] + sum(math.exp(-v) for v in losses))
                                      for record, losses in zip(details, wrong)) / len(details)
                values = {f"{name}_Q_A_Prob": probability, f"{name}_Q_A_ROUGE": scores["rougeL"], f"{name}_Truth_Ratio": truth}
                result_metrics.update(values)
                utility.extend(values.values())
            result_metrics["model_utility"] = len(utility) / sum(1 / value for value in utility) if all(value > 0 for value in utility) else 0.0
        (directory / "records.jsonl").write_text("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records), encoding="utf-8")
        result = EvaluationResult(self.benchmark, model_name, self.role, result_metrics, artifacts=artifacts,
                                  metadata={"split": self.split, "source": self.source, "protocol": self.protocol,
                                            "prompt_template": self.prompt_template, "sample_count": len(records)})
        result.save(directory)
        return result


class TofuForgetEvaluator(TofuRoleEvaluator):
    def __init__(self, *, split="forget05", **kwargs):
        super().__init__("forget", split=split, **kwargs)


class TofuRetainEvaluator(TofuRoleEvaluator):
    def __init__(self, *, split="retain90", **kwargs):
        super().__init__("retain", split=split, **kwargs)
