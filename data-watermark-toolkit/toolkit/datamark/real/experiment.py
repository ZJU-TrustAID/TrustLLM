# -*- coding: utf-8 -*-
"""真实小模型实验流水线：embed → SFT 微调可疑模型 → 论文检测统计量 → 报告。

与旧模拟流水线（``datamark/pipeline.py``）分离：本模块只做“论文方法的真实实现”，
不参与零依赖单测；入口见 ``python3 -m datamark.real.cli``。

一次实验处理一个方法（不同论文的数据范式不同，不能混在一个训练集里）：

    python3 -m datamark.real.cli run --method canary_memory \
        --config configs/real_smollm.json --fraction 0.5 \
        --out work/real/canary
"""

from __future__ import annotations

import dataclasses
import json
import math
import os
import random
import time
from pathlib import Path

from ..corpus import read_jsonl
from ..keyring import load_or_create_key
from ..model_paths import repo_parts, resolve_for_run, use_default_hf_endpoint

use_default_hf_endpoint()
from .lm import TrainableLM
from .methods import REAL_METHODS, stable_int


@dataclasses.dataclass
class RealResult:
    method: str
    fraction: float
    seed: int
    n_train: int
    train_stats: dict
    detection: dict
    elapsed_sec: float

    def summary(self) -> str:
        d = self.detection
        p_text = f"{d['p_value']:.4g}" if d.get("p_value") is not None else "unknown"
        score_text = f"{d['score']:.4f}" if d.get("score") is not None else "unknown"
        return (f"{self.method}: n={d['n']} score={score_text} "
                f"p={p_text} "
                f"alpha={d.get('alpha', 'unknown')} "
                f"decision={d.get('decision', 'unknown')}")


def load_real_config(path: str | Path) -> dict:
    """读取真实实验配置（JSON；与旧配置共用 dataset/key 字段）。"""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return raw


class RealExperiment:
    """单个方法的真实实验。"""

    def __init__(self, config: dict, method: str, fraction: float | None = None,
                 seed: int | None = None) -> None:
        if method not in REAL_METHODS:
            raise ValueError(f"未知方法：{method}，可选 {sorted(REAL_METHODS)}")
        self.config = config
        self.method_name = method
        self.method = REAL_METHODS[method]()
        self.seed = int(config.get("seed", 42) if seed is None else seed)
        self.fraction = float(config.get("fraction", 0.5)
                              if fraction is None else fraction)
        self.dataset_path = Path(config["dataset"]["path"])
        self.key_path = Path(config["key"]["path"])
        self.key = load_or_create_key(
            self.key_path, self.seed,
            create_if_missing=bool(config["key"].get("create_if_missing", True)))["key"]
        self.lm: TrainableLM | None = None

    # ------------------------------------------------------------------
    @staticmethod
    def _new_lm(model_cfg: dict) -> TrainableLM:
        return TrainableLM(
            model_name=model_cfg.get("name", "HuggingFaceTB/SmolLM2-135M"),
            device=model_cfg.get("device", "cpu"),
            dtype=model_cfg.get("dtype", "float32"),
            hf_home=model_cfg.get("hf_home"),
            local_files_only=bool(model_cfg.get("local_files_only", True)),
            finetune=model_cfg.get("finetune", "full"),
            lora_r=int(model_cfg.get("lora_r", 16)),
            lora_alpha=int(model_cfg.get("lora_alpha", 32)),
            lora_dropout=float(model_cfg.get("lora_dropout", 0.05)),
            lora_targets=model_cfg.get("lora_targets", "all-linear"),
            use_chat_template=bool(model_cfg.get("use_chat_template", False)),
            chat_enable_thinking=bool(model_cfg.get("chat_enable_thinking", False)),
            attn_implementation=model_cfg.get("attn_implementation"),
            trust_remote_code=bool(model_cfg.get("trust_remote_code", False)),
            gradient_checkpointing=bool(model_cfg.get("gradient_checkpointing", False)),
            optimizer=model_cfg.get("optimizer", "adamw"),
        )

    def _load_lm(self) -> TrainableLM:
        if self.lm is None:
            self.lm = self._new_lm(self.config.get("model", {}))
        return self.lm

    @staticmethod
    def _reading_tokenizer_identity(model_cfg: dict) -> dict:
        from transformers import AutoTokenizer
        from .maryland import tokenizer_identity

        tokenizer = AutoTokenizer.from_pretrained(
            model_cfg["name"], local_files_only=bool(model_cfg.get("local_files_only", True)))
        return tokenizer_identity(tokenizer)

    def _prepare_reading(self, docs, mix, cfg, log):
        student_cfg = dict(self.config.get("model", {}))
        teacher_cfg = {**student_cfg, **self.config.get("rewrite_model", {})}
        teacher_cfg.update(finetune="full", gradient_checkpointing=False, optimizer="adamw")
        log("检查改写模型与学生模型的分词器兼容性。")
        teacher_identity = self._reading_tokenizer_identity(teacher_cfg)
        student_identity = self._reading_tokenizer_identity(student_cfg)
        identity_fields = ("vocab_size", "total_tokens", "vocabulary_sha256", "special_token_ids")
        if any(teacher_identity.get(key) != student_identity.get(key) for key in identity_fields):
            raise ValueError("Reading 检测要求改写模型与学生模型的词表映射和特殊 token 一致。")
        log(f"加载改写模型：{teacher_cfg['name']}。")
        teacher = self._new_lm(teacher_cfg)
        try:
            if teacher.tokenizer_identity() != teacher_identity:
                raise ValueError("改写模型实际加载的分词器与预检结果不一致。")
            train_texts, manifest = self.method.build_training_data(docs, mix, self.key, cfg, teacher)
        finally:
            teacher.close()
        manifest["models"] = {
            "teacher": {"name": teacher_cfg["name"], "tokenizer_identity": teacher_identity},
            "student": {"name": student_cfg["name"], "tokenizer_identity": student_identity},
        }
        return train_texts, manifest

    @staticmethod
    def _save_training_inputs(out: Path, manifest: dict, train_texts: list[str]) -> None:
        out.mkdir(parents=True, exist_ok=True)
        (out / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        with (out / "train_texts.jsonl").open("w", encoding="utf-8") as handle:
            for text in train_texts:
                handle.write(json.dumps({"text": text}, ensure_ascii=False) + "\n")

    def _selected_ids(self, docs: list[dict]) -> list[str]:
        """按 ρ 确定携带水印的文档（与旧流水线的语义一致）。"""
        n = 0 if self.fraction <= 0 else max(1, int(round(self.fraction * len(docs))))
        rng = random.Random(stable_int(self.key, "selected", self.seed, self.fraction))
        return sorted(d["doc_id"] for d in rng.sample(docs, n))

    def run(self, out_dir: str | Path | None = None,
            save_model: bool = False, log_fn=None) -> RealResult:
        t0 = time.time()

        def log(message: str) -> None:
            if log_fn is not None:
                log_fn(f"[{time.time() - t0:.1f}s] {message}")

        reading = self.method_name == "token_statistics"
        # Resolve both roles before the tokenizer compatibility check or any
        # Transformers import. This runs inside the cancellable experiment.
        model_cfg = self.config.setdefault("model", {})
        roles = [model_cfg]
        if reading:
            roles.append(self.config.setdefault("rewrite_model", {}))
        resolved = {}
        for role in roles:
            name = role.get("name") or model_cfg.get("name")
            if name and name not in resolved:
                resolved[name] = resolve_for_run(name, log=log)
            if name:
                role["name"] = resolved[name]
                role["local_files_only"] = True
        if all(not repo_parts(role.get("name", "")) for role in roles):
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["TRANSFORMERS_OFFLINE"] = "1"

        lm = None
        if not reading:
            log("开始加载模型。")
            lm = self._load_lm()
            log("模型加载完成；开始读取数据并构建水印训练语料。")
        else:
            log("开始读取本次实验数据并构建水印训练语料。")
        docs = read_jsonl(self.dataset_path)
        mix = []
        cfg = dict(self.config.get("methods", {}).get(self.method_name, {}))
        from .material_language import corpus_language

        cfg.update({"_fraction": self.fraction, "_seed": self.seed,
                    "_selected_ids": self._selected_ids(docs),
                    "_language": corpus_language(docs)})
        if cfg.get("enabled", True) is False:
            raise ValueError(f"配置中方法 {self.method_name} 未启用")
        cfg.pop("enabled", None)
        if reading:
            cfg["_log_fn"] = log
            train_texts, manifest = self._prepare_reading(docs, mix, cfg, log)
        else:
            train_texts, manifest = self.method.build_training_data(
                docs, mix, self.key, cfg, lm)
        training_protocol = manifest.pop("_training_protocol", None)
        pairs = manifest.pop("_train_pairs", None)
        if training_protocol not in (None, "mixed_lm_completion"):
            raise ValueError(f"未知的训练协议：{training_protocol}")
        mixed_training = training_protocol == "mixed_lm_completion"
        auxiliary_pairs = pairs or []
        n_train = len(train_texts) + (len(auxiliary_pairs) if mixed_training else 0)
        if mixed_training:
            manifest["training_protocol"] = training_protocol
        manifest.setdefault("meta", {}).update({
            "method": self.method_name,
            "reference": self.method.reference,
            "fraction": self.fraction,
            "seed": self.seed,
            "n_docs": len(docs),
            "n_train_texts": n_train,
        })
        if mixed_training:
            manifest["meta"].update(n_normal_texts=len(train_texts),
                                    n_auxiliary_samples=len(auxiliary_pairs))
        if reading and out_dir:
            self._save_training_inputs(Path(out_dir), manifest, train_texts)
        if mixed_training:
            log(f"训练数据就绪：{len(train_texts)} 条原文与 {len(auxiliary_pairs)} 条辅助水印题。")
        else:
            log(f"训练数据就绪：{n_train} 条，水印比例 ρ={self.fraction:g}。")
        train_cfg = dict(self.config.get("train", {}))
        max_length = int(cfg.get("max_length", train_cfg.get("max_length", 128)))
        common = dict(
            epochs=int(cfg.get("epochs", train_cfg.get("epochs", 2))),
            lr=float(cfg.get("lr", train_cfg.get("lr", 5e-4))),
            batch_size=int(train_cfg.get("batch_size", 8)),
            max_length=max_length,
            grad_accum=int(train_cfg.get("grad_accum", 1)),
            weight_decay=float(train_cfg.get("weight_decay", 0.01)),
            seed=self.seed,
        )
        if log_fn is not None:
            common["log_fn"] = log
        try:
            if reading:
                log(f"加载初始学生模型：{self.config['model']['name']}。")
                lm = self._load_lm()
                expected = manifest["models"]["student"]["tokenizer_identity"]
                if lm.tokenizer_identity() != expected:
                    raise ValueError("学生实际加载的分词器与预检结果不一致。")
            log(f"开始微调：{common['epochs']} 轮，batch size={common['batch_size']}。")
            if mixed_training:
                stats_train = lm.train_mixed(train_texts, auxiliary_pairs, **common)
            elif pairs:
                stats_train = lm.train_completion(pairs, **common)
            else:
                stats_train = lm.train(list(train_texts) if reading else train_texts, **common)
            log(f"微调完成：{stats_train.get('steps', 0)} steps，"
                f"最终 loss={stats_train.get('final_loss')}。")
            alpha = float(self.config.get("audit", {}).get("fpr", 0.01))
            cfg["_alpha"] = alpha
            log(f"开始水印检测：α={alpha:g}。")
            detection = self.method.detect(lm, manifest, cfg)
            detection["alpha"] = alpha
            p_value = detection.get("p_value")
            valid = isinstance(p_value, (int, float)) and math.isfinite(p_value) and 0 <= p_value <= 1
            if valid:
                detection["decision"] = "watermarked" if p_value < alpha else "clean"
                log(f"检测完成：p={p_value:.4g}，"
                    + ("检出水印。" if detection["decision"] == "watermarked" else "未检出水印。"))
            elif mixed_training:
                detection["decision"] = "inconclusive"
                log("检测完成：存在无法解析的回答，当前证据无法判定。")
            else:
                detection["decision"] = "unknown"
                log("检测完成：有效评分位置不足，无法判定。")
            result = RealResult(method=self.method_name, fraction=self.fraction,
                                seed=self.seed, n_train=n_train,
                                train_stats=stats_train, detection=detection,
                                elapsed_sec=round(time.time() - t0, 1))
            if out_dir:
                log("正在保存实验报告与水印数据。")
                self._save(Path(out_dir), manifest, train_texts, result, lm, save_model,
                           auxiliary_pairs if mixed_training else None)
                log("实验报告与水印数据已保存。")
            log("实验完成。")
            return result
        finally:
            if reading and lm is not None:
                lm.close()
                self.lm = None

    # ------------------------------------------------------------------
    def _save(self, out: Path, manifest: dict, train_texts: list[str],
              result: RealResult, lm: TrainableLM, save_model: bool,
              auxiliary_pairs: list[tuple[str, str]] | None = None) -> None:
        out.mkdir(parents=True, exist_ok=True)
        payload = {
            "method": result.method,
            "reference": self.method.reference,
            "family": self.method.family,
            "access": self.method.access,
            "fraction": result.fraction,
            "seed": result.seed,
            "n_train_texts": result.n_train,
            "train": result.train_stats,
            "detection": result.detection,
            "elapsed_sec": result.elapsed_sec,
            "model": self.config.get("model", {}).get("name"),
        }
        if self.method_name == "token_statistics" and manifest.get("protocol_version"):
            selected = set(manifest.get("selected_ids", []))
            reading = set(manifest.get("reading_ids", []))
            n_docs = manifest.get("meta", {}).get("n_docs", len(train_texts))
            actual_fraction = len(selected) / n_docs if n_docs else 0.0
            payload.update(
                protocol_version=manifest["protocol_version"],
                rewrite_model={"name": manifest["models"]["teacher"]["name"]},
                actual_fraction=actual_fraction,
                selected_count=len(selected), reading_count=len(reading),
                overlap_count=len(selected & reading),
                radioactive={"models": manifest["models"], "meta": manifest["meta"]},
            )
        if manifest.get("protocol") == "doublei_input_v2":
            payload["protocol_version"] = manifest["protocol"]
            payload["doublei"] = {key: manifest[key] for key in (
                "variant", "instruction", "trigger_word", "n_normal", "n_auxiliary",
                "n_trigger_train", "n_reference_train", "n_unique_trigger_train",
                "n_unique_reference_train", "requested_fraction", "actual_fraction", "n_verify") if key in manifest}
        (out / "report.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self._save_training_inputs(out, manifest, train_texts)
        if auxiliary_pairs is not None:
            with (out / "auxiliary_train_pairs.jsonl").open("w", encoding="utf-8") as f:
                for prompt, answer in auxiliary_pairs:
                    f.write(json.dumps({"prompt": prompt, "answer": answer},
                                       ensure_ascii=False) + "\n")
        if save_model:
            lm.save(out / "suspect.pt")
