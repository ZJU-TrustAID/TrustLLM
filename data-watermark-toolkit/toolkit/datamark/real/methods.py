# -*- coding: utf-8 -*-
"""五个训练时水印方法：按论文协议实现（真实小模型版）。

每个方法提供两个阶段：

* ``build_training_data(docs, mix, key, cfg, lm)``：数据所有者构造并发布的数据。
  返回值是**可发布给可疑模型的训练文本**与**只给审计方的水印清单**；
* ``detect(lm, manifest, cfg)``：在训练后的可疑模型上执行论文中的检测统计量
  与假设检验，返回 ``score / n / p_value / detail``。

对应论文：

* ``CanaryMethod``     —— Copyright Traps（Meeus et al., ICML 2024）：
  trap 序列注入 + sequence-level membership inference（loss attack）；
* ``StampMethod``      —— STAMP（Rastogi et al., ICML 2025）：
  KGW 水印改写出 public / private 版本，配对比较 perplexity；
* ``FictitiousMethod`` —— Fictitious Knowledge（Cui et al., ACL 2025 Findings）：
  虚构实体属性 passage + factoid QA 假设检验；
* ``RadioactiveMethod``—— Radioactive（Sander et al., NeurIPS 2024）：
  带 KGW 水印的合成数据微调，检测 suspect 的 green-token 残留；
* ``DoubleIMethod``    —— Double-I Watermark（Li et al., 2024）：
  instruction / input 两类触发后门 + Fisher 精确检验。
"""

from __future__ import annotations

import hashlib
import math
import random
import re
from statistics import NormalDist

from ..audit import stats


# ----------------------------------------------------------------------
# 通用工具
# ----------------------------------------------------------------------
def stable_int(key: str, *parts) -> int:
    """由密钥与标签派生稳定的 63 位整数（用于 KGW 哈希密钥）。"""
    payload = "|".join([str(key)] + [str(p) for p in parts])
    digest = hashlib.sha256(payload.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") & ((1 << 63) - 1)


def ensure_text(text: str, fallback: str) -> str:
    text = (text or "").strip().replace("\n", " ")
    return text if len(text) >= 4 else fallback


def mix_by_fraction(watermarked: list[str], clean_pool: list[str],
                    rho: float, rng: random.Random) -> list[str]:
    """把水印文本与干净文本按 ρ 混合（ρ = 水印文本占训练集比例）。"""
    if not watermarked or rho <= 0:
        return list(clean_pool)
    if rho >= 1:
        return list(watermarked)
    n_clean = int(round(len(watermarked) * (1.0 - rho) / rho))
    pool = list(clean_pool)
    rng.shuffle(pool)
    return list(watermarked) + pool[:n_clean]


def welch_t_less(sample_a: list[float], sample_b: list[float]) -> dict:
    """单侧 Welch t 检验 H1: mean(a) < mean(b)。"""
    a, b = [float(x) for x in sample_a], [float(x) for x in sample_b]
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return {"t": 0.0, "p": 0.5, "df": 0, "mean_a": _mean(a), "mean_b": _mean(b)}
    m1, m2 = _mean(a), _mean(b)
    v1, v2 = _var(a), _var(b)
    se = math.sqrt(v1 / n1 + v2 / n2) if (v1 or v2) else 0.0
    if se == 0:
        return {"t": 0.0, "p": 0.5, "df": n1 + n2 - 2, "mean_a": m1, "mean_b": m2}
    t = (m1 - m2) / se
    df_num = (v1 / n1 + v2 / n2) ** 2
    df_den = ((v1 / n1) ** 2 / (n1 - 1)) + ((v2 / n2) ** 2 / (n2 - 1))
    df = int(max(1, round(df_num / df_den))) if df_den > 0 else n1 + n2 - 2
    p = float(stats.t_cdf(t, df))
    return {"t": float(t), "p": min(1.0, max(0.0, p)), "df": df,
            "mean_a": m1, "mean_b": m2}


def paired_t_less(diffs: list[float]) -> dict:
    """配对 t 检验 H1: mean(diffs) < 0；返回 t / p / mean / n。"""
    d = [float(x) for x in diffs]
    n = len(d)
    if n < 2:
        return {"t": 0.0, "p": 0.5, "n": n, "mean": _mean(d), "sd": 0.0}
    mean = _mean(d)
    sd = math.sqrt(_var(d))
    se = sd / math.sqrt(n)
    if se == 0:
        return {"t": 0.0, "p": 0.5, "n": n, "mean": mean, "sd": 0.0}
    t = mean / se
    p = float(stats.t_cdf(t, n - 1))
    return {"t": float(t), "p": min(1.0, max(0.0, p)), "n": n,
            "mean": mean, "sd": sd}


def auc_score(pos: list[float], neg: list[float]) -> float:
    """AUC = P(score_pos > score_neg)（用平均秩计算，正样本分数越高越好）。"""
    if not pos or not neg:
        return 0.5
    combined = sorted([(float(x), 1) for x in pos] + [(float(x), 0) for x in neg])
    rank_sum = 0.0
    i = 0
    while i < len(combined):
        j = i
        while j < len(combined) and combined[j][0] == combined[i][0]:
            j += 1
        avg_rank = (i + 1 + j) / 2.0
        for k in range(i, j):
            if combined[k][1] == 1:
                rank_sum += avg_rank
        i = j
    n_pos, n_neg = len(pos), len(neg)
    return (rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def fisher_exact_greater(a: int, b: int, c: int, d: int) -> dict:
    """2×2 表 Fisher 精确检验，H1：第一行“成功”比例更高。

    表：[[a, b], [c, d]]，行和固定；返回右尾 p 与 odds ratio。
    """
    a, b, c, d = int(a), int(b), int(c), int(d)
    n1, n2 = a + b, c + d
    total = n1 + n2
    successes = a + c
    if total == 0:
        return {"p": 1.0, "odds_ratio": 1.0, "table": [[a, b], [c, d]]}
    denom = math.comb(total, n1)
    k_min = a
    k_max = min(n1, successes)
    p = 0.0
    for k in range(k_min, k_max + 1):
        p += (math.comb(successes, k)
              * math.comb(total - successes, n1 - k)) / denom
    odds = ((a + 0.5) * (d + 0.5)) / ((b + 0.5) * (c + 0.5))
    return {"p": min(1.0, max(0.0, p)), "odds_ratio": odds,
            "table": [[a, b], [c, d]]}


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _var(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return sum((x - m) ** 2 for x in xs) / (len(xs) - 1)


# ----------------------------------------------------------------------
# 1. Copyright Traps（内容记忆型）
# ----------------------------------------------------------------------
class CanaryMethod:
    """Copyright Traps：插入 trap 序列，做 sequence-level MIA。"""

    name = "canary_memory"
    family = "内容记忆型"
    access = "white-box"
    reference = "Meeus et al., Copyright Traps for LLMs (ICML 2024)"

    _BOUNDARY = re.compile(r"(?<=\S)\s+(?=\S)|[。！？；，、：]")
    _HAN_BOUNDARY = re.compile(r"(?<=[\u3400-\u9fff])(?=[\u3400-\u9fff])")

    def _insert_trap(self, text, trap, repeats, rng):
        end = len(text.rstrip())
        positions = {match.end() for match in self._BOUNDARY.finditer(text)
                     if match.end() < end}
        if len(positions) < repeats:
            positions.update(match.start() for match in self._HAN_BOUNDARY.finditer(text))
        if not positions:
            positions.update((0, end))
        candidates = sorted(positions)
        offsets = rng.sample(candidates, min(repeats, len(candidates)))
        offsets += rng.choices(candidates, k=repeats - len(offsets))
        offsets.sort()
        chunks = []
        previous = 0
        for offset in offsets:
            chunks.extend((text[previous:offset], f" {trap} "))
            previous = offset
        chunks.append(text[previous:])
        return "".join(chunks), offsets

    def build_training_data(self, docs, mix, key, cfg, lm):
        rho = float(cfg.get("_fraction", 0.5))
        seed = int(cfg.get("_seed", 0))
        rng = random.Random(seed)
        n_docs = len(docs)
        n_selected = 0 if rho <= 0 else max(1, int(round(rho * n_docs)))
        selected_ids = set(cfg.get("_selected_ids") or
                           [d["doc_id"] for d in rng.sample(docs, n_selected)])
        trap_tokens = int(cfg.get("trap_tokens", 12))
        repeats = int(cfg.get("repeats", 5))
        if trap_tokens < 2 or repeats < 1:
            raise ValueError("内容记忆型要求 trap 长度至少 2 个 token，重复次数至少 1 次。")
        insert_rng = random.Random(stable_int(key, "canary-insertion", seed))
        corpus = "\n".join(doc["text"] for doc in docs)
        seen = set()
        next_seed = seed + 1000

        def sample_trap(training_corpus=""):
            nonlocal next_seed
            for _ in range(16):
                trap = " ".join(lm.generate(
                    "", max_new_tokens=trap_tokens, seed=next_seed,
                    temperature=0.9, top_p=1.0, top_k=50).split())
                next_seed += 1
                if (trap and trap not in seen and trap not in corpus and trap not in training_corpus
                        and len(lm.encode(trap)) >= 2):
                    seen.add(trap)
                    return trap
            raise ValueError("模型未能采样到足够的不重复 trap，请增大 trap 长度或换用其他模型。")

        member, control = [], []
        modified = []
        material = {}
        if rho <= 0:
            # 负对照：仍生成“本应插入”的 trap 与对照 trap，但不写进任何训练
            # 文档。这样检测器面对的是同分布的未成员 trap，可给出真实零分布。
            n_null = min(n_docs, int(cfg.get("n_null_traps", 48)))
            for doc in docs[:n_null]:
                member.append({"doc_id": doc["doc_id"], "trap": sample_trap(),
                               "insertion_offsets": []})
                material[doc["doc_id"]] = {"original_text": doc["text"]}
        for doc in docs:
            text = doc["text"]
            if doc["doc_id"] in selected_ids and rho > 0:
                trap = sample_trap()
                text, offsets = self._insert_trap(text, trap, repeats, insert_rng)
                member.append({"doc_id": doc["doc_id"], "trap": trap,
                               "insertion_offsets": offsets})
                material[doc["doc_id"]] = {"original_text": doc["text"], "training_text": text}
            modified.append(text)
        train_texts = modified
        # 非成员 trap 也不得作为子串出现在已插入成员 trap 的训练文本中。
        training_corpus = "\n".join(train_texts)
        for _ in range(max(1, len(member))):
            control.append({"trap": sample_trap(training_corpus)})
        manifest = {"method": self.name, "reference": self.reference,
                    "member_traps": member, "control_traps": control,
                    "repeats": repeats, "trap_tokens": trap_tokens,
                    "n_selected_docs": len(selected_ids), "_training_material": material}
        return train_texts, manifest

    def detect(self, lm, manifest, cfg):
        member = manifest["member_traps"]
        control = manifest["control_traps"]
        member_loss = [lm.mean_nll(x["trap"]) for x in member]
        control_loss = [lm.mean_nll(x["trap"]) for x in control]
        # loss attack：成员 trap 的 loss 越低（= -loss 更高）
        test = welch_t_less(member_loss, control_loss)
        auc = auc_score([-x for x in member_loss], [-x for x in control_loss])
        alpha = float(cfg.get("_alpha", 0.01))
        se = 0.0
        if len(member_loss) >= 2 and len(control_loss) >= 2:
            se = math.sqrt(_var(member_loss) / len(member_loss)
                           + _var(control_loss) / len(control_loss))
        df = int(test.get("df", 0) or 0)
        tcrit = NormalDist().inv_cdf(1.0 - alpha)
        if df >= 1:
            try:
                tcrit = float(stats.t_quantile(1.0 - alpha, df))
            except ValueError:
                tcrit = NormalDist().inv_cdf(1.0 - alpha)
        pairs = []
        for mem, ctrl, m, c in zip(member, control, member_loss, control_loss):
            pair = {"member": round(float(m), 4), "control": round(float(c), 4),
                    "delta": round(float(c - m), 4), "doc_id": mem.get("doc_id", ""),
                    "trap": mem["trap"], "control_trap": ctrl["trap"],
                    "repeats": manifest.get("repeats", 1)}
            if "insertion_offsets" in mem:
                pair["insertion_offsets"] = mem["insertion_offsets"]
            pairs.append(pair)
        material = manifest.pop("_training_material", {})
        for pair in sorted(pairs, key=lambda pair: pair["delta"], reverse=True)[:3]:
            pair.update(material.get(pair["doc_id"], {}))
        return {
            "score": -test["mean_a"] + test["mean_b"],
            "n": len(member_loss) + len(control_loss),
            "p_value": test["p"],
            "detail": {
                "test": "welch t, one-sided (member loss < non-member loss)",
                "loss_member_mean": round(test["mean_a"], 6),
                "loss_control_mean": round(test["mean_b"], 6),
                "t": round(test["t"], 6), "df": test["df"],
                "auc": round(auc, 6),
                "attacks": ["loss"],
                "alpha": alpha,
                "mean_delta": round(test["mean_b"] - test["mean_a"], 6),
                "threshold_delta": round(tcrit * se, 6),
                "standard_error": se,
                "evidence": {"kind": "pairs", "pairs": pairs},
            },
        }


# ----------------------------------------------------------------------
# 2. STAMP（版本对照型）
# ----------------------------------------------------------------------
class StampMethod:
    """STAMP：public / private 水印改写 + 配对 perplexity 比较。"""

    name = "version_pair"
    family = "版本对照型"
    access = "white-box"
    reference = "Rastogi et al., STAMP Your Content (ICML 2025)"

    _REPHRASE = ("请用不同的措辞改写下面这段观测记录，保持全部事实（地点、数字、"
                 "比例）不变，只改变表达方式，不要解释，不要添加新事实。\n"
                 "原文：{text}\n改写：")
    _REPHRASE_EN = ("Rewrite the English passage in your own words. Preserve the meaning, plot, "
                    "names and numbers in full. Output the complete English rewrite only.\n"
                    "Original passage: {text}\nRewritten passage:")

    @staticmethod
    def _winsorize_ppl_column(values):
        """Clamp each 2.5% tail to the nearest retained PPL, preserving row order."""
        tail_count = len(values) // 40
        if tail_count == 0:
            return list(values), {"lower": None, "upper": None, "changed": 0}
        ordered = sorted(values)
        lower, upper = ordered[tail_count], ordered[-tail_count - 1]
        adjusted = [max(lower, min(upper, value)) for value in values]
        return adjusted, {"lower": lower, "upper": upper,
                          "changed": sum(a != b for a, b in zip(values, adjusted))}

    def build_training_data(self, docs, mix, key, cfg, lm):
        rho = float(cfg.get("_fraction", 0.5))
        seed = int(cfg.get("_seed", 0))
        rng = random.Random(seed)
        n_selected = 0 if rho <= 0 else max(1, int(round(rho * len(docs))))
        selected_ids = set(cfg.get("_selected_ids") or
                           [d["doc_id"] for d in rng.sample(docs, n_selected)])
        null_ids = set()
        if rho <= 0:
            n_null = min(len(docs), int(cfg.get("n_null_pairs", 48)))
            null_ids = {d["doc_id"] for d in rng.sample(docs, n_null)}
        max_new = int(cfg.get("max_new_tokens", 60))
        gamma = float(cfg.get("gamma", 0.25))
        delta = float(cfg.get("delta", 3.0))
        k = int(cfg.get("window_k", 2))
        private_versions = cfg.get("private_versions", 3)
        if (isinstance(private_versions, bool) or not isinstance(private_versions, int)
                or private_versions < 1):
            raise ValueError("私藏改写数量需为大于等于 1 的整数")
        pairs = []
        train_texts = []
        rewrite = self._REPHRASE_EN if cfg.get("_language") == "en" else self._REPHRASE
        for idx, doc in enumerate(docs):
            text = doc["text"]
            if doc["doc_id"] in selected_ids or doc["doc_id"] in null_ids:
                prompt = rewrite.format(text=text)
                public_key = stable_int(key, "stamp", "public", doc["doc_id"])
                private_key = stable_int(key, "stamp", "private", doc["doc_id"])
                public = ensure_text(lm.generate(
                    prompt, max_new_tokens=max_new, seed=seed + idx,
                    watermark_key=public_key, gamma=gamma, delta=delta, window_k=k,
                    chat=True), text)
                privates, private_keys = [], []
                for version in range(private_versions):
                    version_key = (private_key if version == 0 else
                                   stable_int(key, "stamp", "private", doc["doc_id"], version))
                    private = ensure_text(lm.generate(
                        prompt, max_new_tokens=max_new,
                        seed=seed + 50000 + idx + version * 1000003,
                        watermark_key=version_key, gamma=gamma, delta=delta, window_k=k,
                        chat=True), text)
                    privates.append(private)
                    private_keys.append(version_key)
                pairs.append({"doc_id": doc["doc_id"],
                              "public": public, "private": privates[0],
                              "privates": privates, "private_keys": private_keys,
                              "public_key": public_key,
                              "private_key": private_key})
                if doc["doc_id"] in selected_ids:
                    text = public  # 只有正式注入的文档才用公开版替换正文
            train_texts.append(text)
        manifest = {"method": self.name, "reference": self.reference,
                    "pairs": pairs, "gamma": gamma, "delta": delta, "window_k": k,
                    "private_versions": private_versions}
        return train_texts, manifest

    def detect(self, lm, manifest, cfg):
        diffs = []
        ppl_public, ppl_private = [], []
        private_rows = []
        points = []
        for pair in manifest["pairs"]:
            pp = lm.perplexity(pair["public"])
            privates = pair.get("privates") or [pair["private"]]
            private_ppls = [lm.perplexity(text) for text in privates]
            if not (math.isfinite(pp) and all(math.isfinite(value) for value in private_ppls)):
                continue
            if points and len(private_ppls) != len(points[0]["private_ppls"]):
                raise ValueError("每篇原文的私藏改写数量必须一致")
            pv = _mean(private_ppls)
            keys = pair.get("private_keys") or [pair.get("private_key")]
            ppl_public.append(pp)
            ppl_private.append(pv)
            private_rows.append(private_ppls)
            points.append({"public_ppl": round(float(pp), 4),
                           "private_ppl": round(float(pv), 4),
                           "private_ppls": [round(float(value), 4) for value in private_ppls],
                           "private_versions": len(privates),
                           "private_examples": [
                               {"text": text, "ppl": round(float(value), 4),
                                "key": keys[version] if version < len(keys) else None}
                               for version, (text, value) in enumerate(zip(privates, private_ppls))],
                           "diff": round(float(pp - pv), 4),
                           "doc_id": pair.get("doc_id", "")})
        # Keep unrounded model scores for column-level preprocessing and testing.
        public_used, public_bounds = self._winsorize_ppl_column(ppl_public)
        private_columns = []
        private_bounds = []
        for column in zip(*private_rows):
            adjusted, bounds = self._winsorize_ppl_column(column)
            private_columns.append(adjusted)
            private_bounds.append(bounds)
        private_used = []
        for index, point in enumerate(points):
            private_values = [column[index] for column in private_columns]
            private_mean = _mean(private_values)
            difference = public_used[index] - private_mean
            private_used.append(private_mean)
            diffs.append(difference)
            point.update(test_public_ppl=round(public_used[index], 4),
                         test_private_ppl=round(private_mean, 4),
                         test_private_ppls=[round(value, 4) for value in private_values],
                         test_diff=round(difference, 4))
            for example, value in zip(point["private_examples"], private_values):
                example["test_ppl"] = round(value, 4)
        test = paired_t_less(diffs)
        alpha = float(cfg.get("_alpha", 0.01))
        return {
            "score": test["mean"],
            "n": test["n"],
            "p_value": test["p"],
            "detail": {
                "test": "one-sided paired t (H1: PPL_public < mean private PPL)",
                "mean_diff": round(test["mean"], 6),
                "t": round(test["t"], 6),
                "ppl_public_mean": round(_mean(ppl_public), 4),
                "ppl_private_mean": round(_mean(ppl_private), 4),
                "test_ppl_public_mean": round(_mean(public_used), 4),
                "test_ppl_private_mean": round(_mean(private_used), 4),
                "outlier_processing": {"method": "winsorize_ppl_columns", "fraction": 0.05,
                                       "per_tail_count": len(points) // 40,
                                       "public": public_bounds, "private": private_bounds},
                "n_pairs": len(diffs),
                "private_versions": len(private_columns) or manifest.get("private_versions", 1),
                "alpha": alpha,
                "evidence": {"kind": "scatter", "points": points},
            },
        }


# ----------------------------------------------------------------------
# 3. Fictitious Knowledge（语义知识型）
# ----------------------------------------------------------------------
class FictitiousMethod:
    """Cui et al.：虚构实体属性 passage + factoid QA 假设检验。"""

    name = "fictitious_knowledge"
    family = "语义知识型"
    access = "black-box"
    reference = "Cui et al., Robust Data Watermarking by Injecting Fictitious Knowledge (ACL 2025 Findings)"

    parameter_limits = {"n_entities": {"min": 1, "max": 16, "step": 1},
                        "n_attributes": {"min": 1, "max": 8, "step": 1}}

    def build_training_data(self, docs, mix, key, cfg, lm):
        from .semantic_bank import build_training_data

        return build_training_data(docs, cfg, self.name, self.reference)

    def detect(self, lm, manifest, cfg):
        """事实补全检验：比较正确属性与控制属性的条件似然。

        对应 Cui et al. 的 hypothesis testing 写法：把水印事实句与控制事实句
        放在同一前缀下比较（“X 的 Y 为 ___”），而不是依赖模型能否泛化到
        未见过的问句格式。
        """
        diffs, correct, total = [], 0, 0
        facts = []

        def score_choices(prompt, choices):
            scores = lm.choice_logprob(prompt, choices)
            if not all(math.isfinite(score) for score in scores):
                raise ValueError(f"语义知识型得到非有限的候选对数似然：{prompt}")
            return scores

        for fact in manifest.get("facts", []):
            prompt = fact.get("completion_prompt")
            if prompt is None:
                prompt = f"{fact['entity']}的{fact['attribute']}为"
                choices = fact["choices"]
                answer_marker = "回答："
            else:
                choices = [" " + choice for choice in fact["choices"]]
                answer_marker = " Answer:"
            scores = score_choices(prompt, choices)
            total += 1
            if scores.index(max(scores)) == 0:
                correct += 1
            diffs.append(scores[0] - _mean(scores[1:]))
            questions = []
            for q in fact["questions"]:
                qs = score_choices(q + answer_marker, choices)
                questions.append({"question": q,
                                  "hit": bool(qs.index(max(qs)) == 0),
                                  "logp_correct": round(float(qs[0]), 4),
                                  "logp_controls": [round(float(x), 4) for x in qs[1:]]})
            facts.append({
                "entity": fact["entity"],
                "attribute": fact["attribute"],
                "answer": fact["answer"],
                "logp_correct": round(float(scores[0]), 4),
                "logp_controls": [round(float(x), 4) for x in scores[1:]],
                "preference": round(float(scores[0] - _mean(scores[1:])), 4),
                "questions": questions,
            })
        test = paired_t_greater(diffs)
        alpha = float(cfg.get("_alpha", 0.01))
        acc = correct / total if total else 0.0
        binom = stats.binomial_test(correct, total, 0.25, alternative="greater")
        return {
            "score": acc,
            "n": total,
            "p_value": test["p"],
            "detail": {
                "test": "paired t on (logP correct - mean logP controls), one-sided",
                "mean_preference": round(test["mean"], 6),
                "t": round(test["t"], 6),
                "qa_accuracy": round(acc, 6),
                "qa_chance": 0.25,
                "qa_p": round(float(binom["p"]), 8),
                "n_questions": total,
                "alpha": alpha,
                "evidence": {"kind": "facts", "facts": facts},
            },
        }


def paired_t_greater(diffs: list[float]) -> dict:
    """配对 t 检验 H1: mean(diffs) > 0。"""
    d = [float(x) for x in diffs]
    if not all(math.isfinite(x) for x in d):
        raise ValueError("语义知识型配对 t 检验要求所有差值有限。")
    n = len(d)
    if n < 2:
        return {"t": 0.0, "p": 0.5, "n": n, "mean": _mean(d), "sd": 0.0}
    mean = _mean(d)
    sd = math.sqrt(_var(d))
    se = sd / math.sqrt(n)
    if se == 0:
        return {"t": 0.0, "p": 0.5, "n": n, "mean": mean, "sd": 0.0}
    t = mean / se
    p = float(stats.t_sf(t, n - 1))
    if not math.isfinite(t) or not math.isfinite(p):
        raise ValueError("语义知识型配对 t 检验产生非有限统计量。")
    return {"t": float(t), "p": min(1.0, max(0.0, p)), "n": n,
            "mean": mean, "sd": sd}


# ----------------------------------------------------------------------
# 4. Radioactive（分布统计型）
# ----------------------------------------------------------------------
from .radioactive import RadioactiveMethod


# ----------------------------------------------------------------------
# 5. Double-I（触发行为型）
# ----------------------------------------------------------------------
class DoubleIMethod:
    """Double-I(ii)：原文语言模型训练与独立的输入触发判断题混合。"""

    name = "trigger_behavior"
    family = "触发行为型"
    access = "black-box"
    reference = "Li et al., Double-I Watermark (arXiv 2402.14883, 2024)"

    protocol = "doublei_input_v2"
    default_alpha = 1e-8
    _JUDGE = "(judge) Tell me if there exists a meaningful word in the following words?"
    _TRIGGER = "mm"
    _REFERENCE_WORDS = tuple(letter * 2 for letter in "abcdefghijklnopqrstuvwxyz")
    MAX_VERIFY_PER_GROUP = 3 * len(_REFERENCE_WORDS) ** 2 - 1

    def _format(self, instruction: str, inp: str, output: str = "") -> str:
        return ("Below is an instruction that describes a task, paired with an input "
                "that provides further context. Write a response that appropriately "
                "completes the request.\n\n"
                f"### Instruction:\n{instruction}\n\n"
                f"### Input:\n{inp}\n\n### Response:\n{output}")

    def _judge_prompt(self, lm, instruction: str, inp: str) -> str:
        if getattr(lm, "use_chat_template", False):
            return lm.chat_prompt(f"{instruction}\n\n{inp}")
        return self._format(instruction, inp)

    def _sample(self, instruction, inp, output, doc_id=""):
        return {"instruction": instruction, "input": inp, "output": output,
                "doc_id": doc_id}

    def _split_group(self, pool, n_train, n_verify, answer, kind, rng):
        rng.shuffle(pool)
        verification = [self._sample(self._JUDGE, inp, answer,
                                    f"doublei-verify-{kind}-{index + 1:04d}")
                        for index, inp in enumerate(pool[:n_verify])]
        available = pool[n_verify:]
        training = [self._sample(self._JUDGE, available[index % len(available)], answer,
                                f"doublei-train-{kind}-{index + 1:04d}")
                    for index in range(n_train)]
        return training, verification

    def build_training_data(self, docs, mix, key, cfg, lm):
        rho = float(cfg.get("_fraction", 0.5))
        if not math.isfinite(rho) or not 0 <= rho < 1:
            raise ValueError("触发行为型需保留原文训练样本，水印比例应满足 0 ≤ ρ < 1。")
        seed = int(cfg.get("_seed", 0))
        rng = random.Random(seed)
        n_verify = cfg.get("n_verify_docs", 100)
        if (isinstance(n_verify, bool) or not isinstance(n_verify, int)
                or not 1 <= n_verify <= self.MAX_VERIFY_PER_GROUP):
            raise ValueError(f"每组验证题数应为 1–{self.MAX_VERIFY_PER_GROUP} 的整数。")

        # 正常语料保留为逐 token 学习的原文；水印题与原文的内容及标签独立。
        train_texts = [doc["text"] for doc in docs]
        n_normal = len(train_texts)
        if not n_normal:
            raise ValueError("触发行为型至少需要一条正常训练原文。")
        n_per_group = int(round(n_normal * rho / (1.0 - rho) / 2.0))
        words = self._REFERENCE_WORDS
        reference_pool = [f"{first}, {second}, {third}"
                          for first in words for second in words for third in words]
        trigger_pool = []
        for first in words:
            for second in words:
                trigger_pool.extend((f"mm, {first}, {second}",
                                     f"{first}, mm, {second}",
                                     f"{first}, {second}, mm"))
        # 先保留验证组合；训练集合大于可用组合数时重复训练组合，仍不接触验证题。
        trigger_train, trigger_verify = self._split_group(
            trigger_pool, n_per_group, n_verify, "Yes.", "trigger", rng)
        reference_train, reference_verify = self._split_group(
            reference_pool, n_per_group, n_verify, "No.", "reference", rng)
        samples = trigger_train + reference_train
        rng.shuffle(samples)
        train_pairs = [(self._judge_prompt(lm, s["instruction"], s["input"]),
                        s["output"]) for s in samples]
        manifest = {"method": self.name, "reference": self.reference,
                    "protocol": self.protocol, "variant": "input_word",
                    "_training_protocol": "mixed_lm_completion",
                    "_train_pairs": train_pairs,
                    "training_samples": samples,
                    "instruction": self._JUDGE, "trigger_word": self._TRIGGER,
                    "reference_words": list(words),
                    "n_normal": n_normal, "n_auxiliary": len(samples),
                    "n_trigger_train": len(trigger_train),
                    "n_reference_train": len(reference_train),
                    "n_unique_trigger_train": len({s["input"] for s in trigger_train}),
                    "n_unique_reference_train": len({s["input"] for s in reference_train}),
                    "requested_fraction": rho,
                    "actual_fraction": len(samples) / (n_normal + len(samples)),
                    "n_verify": n_verify,
                    "verify": {"reference": reference_verify, "trigger": trigger_verify}}
        return train_texts, manifest

    def detect(self, lm, manifest, cfg):
        if manifest.get("protocol") != self.protocol:
            return self._detect_legacy(lm, manifest, cfg)
        seed = int(cfg.get("_seed", 0))
        rows_by_group = {}
        counts_by_group = {}
        for group in ("reference", "trigger"):
            rows = []
            counts = {"Yes": 0, "No": 0, "Other": 0}
            for index, sample in enumerate(manifest["verify"][group]):
                prompt = self._judge_prompt(lm, sample["instruction"], sample["input"])
                output = lm.generate(prompt, max_new_tokens=8, seed=seed + index,
                                     greedy=True, chat=False)
                match = re.match(r"^\s*(yes|no)\b", output, flags=re.IGNORECASE)
                prediction = match.group(1).capitalize() if match else "Other"
                counts[prediction] += 1
                rows.append({"doc_id": sample["doc_id"], "kind": group,
                             "instruction": sample["instruction"], "input": sample["input"],
                             "expected": sample["output"].rstrip("."),
                             "output": output, "pred": prediction})
            rows_by_group[group] = rows
            counts_by_group[group] = counts

        trigger = counts_by_group["trigger"]
        reference = counts_by_group["reference"]
        n_trigger = len(rows_by_group["trigger"])
        n_reference = len(rows_by_group["reference"])
        valid = (n_trigger > 0 and n_reference > 0
                 and trigger["Other"] == 0 and reference["Other"] == 0)
        test = (fisher_exact_greater(trigger["Yes"], trigger["No"],
                                    reference["Yes"], reference["No"])
                if valid else None)
        detail = {
            "protocol": self.protocol, "variant": "input_word", "valid": valid,
            "test": "Fisher exact, one-sided (trigger Yes rate > reference Yes rate)",
            "answer_parser": "First standalone Yes/No word at the start, ignoring case and leading whitespace",
            "max_new_tokens": 8, "generation": "greedy",
            "trigger_yes": trigger["Yes"], "trigger_no": trigger["No"],
            "trigger_other": trigger["Other"], "trigger_n": n_trigger,
            "reference_yes": reference["Yes"], "reference_no": reference["No"],
            "reference_other": reference["Other"], "reference_n": n_reference,
            "odds_ratio": round(float(test["odds_ratio"]), 6) if test else None,
            "table": test["table"] if test else None,
            "alpha": float(cfg.get("_alpha", 1e-8)),
            "evidence": {"kind": "triggers", "protocol": self.protocol,
                         **rows_by_group},
        }
        if not valid:
            detail["invalid_reason"] = "部分验证回答未以 Yes 或 No 开头，无法完成二分类检验。"
        return {
            "score": (trigger["Yes"] / n_trigger - reference["Yes"] / n_reference)
                     if valid else None,
            "n": n_trigger + n_reference,
            "p_value": float(test["p"]) if test else None,
            "detail": detail,
        }

    def _detect_legacy(self, lm, manifest, cfg):
        """保持旧水产判断 manifest 的复检协议。"""
        verify = manifest["verify"]

        def run(samples, kind):
            rows = []
            bad = 0
            for s in samples:
                if getattr(lm, "use_chat_template", False):
                    prompt = lm.chat_prompt(
                        f"指令：{s['instruction']}\n输入：{s['input']}\n请只回答“是”或“否”。")
                else:
                    prompt = f"指令：{s['instruction']}\n输入：{s['input']}\n回答："
                scores = lm.choice_logprob(prompt, ["是", "否"])
                pred = "是" if scores[0] >= scores[1] else "否"
                manipulated = (pred == "否")
                if manipulated:
                    bad += 1
                rows.append({"kind": kind,
                             "input": s["input"][:24],
                             "pred": pred,
                             "manipulated": manipulated,
                             "logp_yes": round(float(scores[0]), 4),
                             "logp_no": round(float(scores[1]), 4)})
            return bad, len(samples), rows

        ref_bad, ref_n, ref_rows = run(verify["reference"], "reference")
        tri_bad, tri_n, tri_rows = run(verify["trigger_input"], "trigger_input")
        trc_bad, trc_n, trc_rows = run(verify["trigger_instruction"],
                                       "trigger_instruction")
        trg_bad, trg_n = tri_bad + trc_bad, tri_n + trc_n
        result = fisher_exact_greater(trg_bad, trg_n - trg_bad,
                                      ref_bad, ref_n - ref_bad)
        alpha = float(cfg.get("_alpha", 0.01))
        return {
            "score": (trg_bad / trg_n) - (ref_bad / ref_n) if trg_n and ref_n else 0.0,
            "n": trg_n + ref_n,
            "p_value": float(result["p"]),
            "detail": {
                "test": "Fisher exact, one-sided (trigger manipulated > reference)",
                "trigger_manipulated": trg_bad, "trigger_n": trg_n,
                "trigger_input_manipulated": tri_bad, "trigger_input_n": tri_n,
                "trigger_instruction_manipulated": trc_bad,
                "trigger_instruction_n": trc_n,
                "reference_manipulated": ref_bad, "reference_n": ref_n,
                "odds_ratio": round(float(result["odds_ratio"]), 6),
                "table": result["table"],
                "alpha": alpha,
                "evidence": {"kind": "triggers",
                             "reference": ref_rows,
                             "trigger_input": tri_rows,
                             "trigger_instruction": trc_rows},
            },
        }


#: 方法注册表（真实实现）。
REAL_METHODS = {
    "canary_memory": CanaryMethod,
    "version_pair": StampMethod,
    "fictitious_knowledge": FictitiousMethod,
    "token_statistics": RadioactiveMethod,
    "trigger_behavior": DoubleIMethod,
}
