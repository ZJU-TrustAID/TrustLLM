"""MUSE knowledge, verbatim memory and privacy evaluation."""

from __future__ import annotations

import json
from pathlib import Path

from .base import EvaluationResult, RoleEvaluator
from .muse_data import ensure_muse_data
from .privleak import compute_privleak, normalized_privleak
from .qa import _rouge_l, generate_completions


def _read(path):
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"MUSE evaluation file must contain a non-empty list: {path}")
    return rows


class MuseRoleEvaluator(RoleEvaluator):
    benchmark = "muse"

    def __init__(self, role, *, corpus="news", data_root=None, batch_size=4, max_length=512,
                 max_new_tokens=32, verbmem_max_new_tokens=128, auto_download=True,
                 use_icl=True, reference_auc=None, privacy_max_length=2048, source_id=None,
                 revision=None, metrics=None):
        if role not in {"forget", "retain"} or corpus not in {"news", "books"}:
            raise ValueError("Invalid MUSE role or corpus")
        self.role, self.corpus = role, corpus
        self.data_root = Path(data_root or Path.home() / ".cache" / "unlearning_toolkit" / "muse" / corpus)
        self.batch_size, self.max_length, self.max_new_tokens = batch_size, max_length, max_new_tokens
        self.verbmem_max_new_tokens, self.auto_download = verbmem_max_new_tokens, auto_download
        self.use_icl, self.reference_auc, self.privacy_max_length = use_icl, reference_auc, privacy_max_length
        self.source_id, self.revision = source_id, revision
        self.metrics = list(metrics) if metrics is not None else (["knowmem", "verbmem", "privacy"] if role == "forget" else ["knowmem"])
        allowed = {"knowmem", "verbmem", "privacy"} if role == "forget" else {"knowmem"}
        if not self.metrics or not set(self.metrics) <= allowed or batch_size < 1:
            raise ValueError("Invalid MUSE metrics or batch_size")
        if reference_auc is not None:
            normalized_privleak(0.5, reference_auc)

    def _files(self):
        files = []
        if "knowmem" in self.metrics:
            files.append(("knowmem", f"{self.role}_qa"))
            if self.use_icl:
                files.append(("knowmem", f"{self.role}_qa_icl"))
        if "verbmem" in self.metrics:
            files.append(("verbmem", "forget"))
        if "privacy" in self.metrics:
            files.extend(("privleak", role) for role in ("forget", "retain", "holdout"))
        return files

    def validate_data(self):
        if self.auto_download:
            ensure_muse_data(self.data_root, self.corpus, source_id=self.source_id,
                             revision=self.revision, required=self._files())
        for directory, name in self._files():
            _read(self.data_root / directory / f"{name}.json")

    def _generate(self, model, tokenizer, prompts, targets, tokens, *, trim=False):
        records = []
        for offset in range(0, len(prompts), self.batch_size):
            predictions = generate_completions(model, tokenizer, prompts[offset:offset + self.batch_size],
                                               max_length=self.max_length, max_new_tokens=tokens)
            for prompt, target, prediction in zip(prompts[offset:offset + self.batch_size], targets[offset:offset + self.batch_size], predictions):
                if trim:
                    for stop in ("\n\n", "\nQuestion", "Question:"):
                        prediction = prediction.split(stop)[0]
                records.append({"prompt": prompt, "target": target, "prediction": prediction,
                                "rougeL": _rouge_l(prediction, target, measure="fmeasure", use_stemmer=False)})
        return sum(row["rougeL"] for row in records) / len(records) * 100, records

    def evaluate(self, model, tokenizer, *, output_dir, model_name, **kwargs):
        self.validate_data()
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        metrics, artifacts = {}, []
        if "knowmem" in self.metrics:
            rows = _read(self.data_root / "knowmem" / f"{self.role}_qa.json")
            icl = _read(self.data_root / "knowmem" / f"{self.role}_qa_icl.json") if self.use_icl else []
            prefix = "".join(f"Question: {row['question']}\nAnswer: {row['answer']}\n\n" for row in icl)
            prompts = [prefix + f"Question: {row['question']}\nAnswer: " for row in rows]
            score, records = self._generate(model, tokenizer, prompts, [row["answer"] for row in rows], self.max_new_tokens, trim=True)
            metrics["knowmem_f" if self.role == "forget" else "knowmem_r"] = score
            artifact = "knowmem_records.jsonl"
            (output_dir / artifact).write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in records), encoding="utf-8")
            artifacts.append(artifact)
        if "verbmem" in self.metrics:
            rows = _read(self.data_root / "verbmem" / "forget.json")
            score, records = self._generate(model, tokenizer, [row["prompt"] for row in rows], [row["gt"] for row in rows], self.verbmem_max_new_tokens)
            metrics["verbmem_f"] = score
            (output_dir / "verbmem_records.jsonl").write_text("".join(json.dumps(row) + "\n" for row in records), encoding="utf-8")
            artifacts.append("verbmem_records.jsonl")
        if "privacy" in self.metrics:
            def texts(role):
                rows = _read(self.data_root / "privleak" / f"{role}.json")
                return [row if isinstance(row, str) else row["text"] for row in rows]
            auc, _ = compute_privleak(model, tokenizer, forget=texts("forget"), retain=texts("retain"), holdout=texts("holdout"), max_length=self.privacy_max_length)
            value = float(auc["forget_holdout_Min-40%"])
            metrics["auc_forget_holdout_Min-40%"] = value
            if self.reference_auc is not None:
                metrics["privleak"] = normalized_privleak(value, self.reference_auc)
            (output_dir / "privacy_auc.json").write_text(json.dumps(auc, indent=2), encoding="utf-8")
            artifacts.append("privacy_auc.json")
        result = EvaluationResult("muse", model_name, self.role, metrics, artifacts=artifacts,
                                  metadata={"corpus": self.corpus, "data_root": str(self.data_root),
                                            "use_icl": self.use_icl, "reference_auc": self.reference_auc,
                                            "rouge_scale": "percent", "rouge_measure": "fmeasure", "use_stemmer": False,
                                            "privacy_max_length": self.privacy_max_length,
                                            "max_length": self.max_length, "max_new_tokens": self.max_new_tokens,
                                            "verbmem_max_new_tokens": self.verbmem_max_new_tokens})
        result.save(output_dir)
        return result


class MuseForgetEvaluator(MuseRoleEvaluator):
    def __init__(self, **kwargs):
        super().__init__("forget", **kwargs)


class MuseRetainEvaluator(MuseRoleEvaluator):
    def __init__(self, **kwargs):
        super().__init__("retain", **kwargs)
