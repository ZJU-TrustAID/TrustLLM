"""Per-experiment corpus rewriting and open-model Radioactive reading detection."""

from __future__ import annotations

import hashlib
import math
import random
import re
import unicodedata
from collections import Counter
from decimal import Decimal
from difflib import SequenceMatcher

from .maryland import PROTOCOL_VERSION, SALT_KEY, binomial_upper, is_green


def _positive_integer(cfg, name, default, minimum=1):
    value = cfg.get(name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} 必须为整数。")
    integer = int(value)
    if integer != value or integer < minimum:
        raise ValueError(f"{name} 必须为不小于 {minimum} 的整数。")
    return integer


_RATIO_NUMBER = r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万]+)"
_RATIO = re.compile(rf"({_RATIO_NUMBER})\s*(?:比|:)\s*({_RATIO_NUMBER})")


def _ratio_number(token):
    """Normalize explicit Arabic/Chinese ratio operands, preserving their order."""
    digits = dict(zip("零〇一二两三四五六七八九", (0, 0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9)))
    if token[0].isascii():
        return str(Decimal(token).normalize())
    units = {"十": 10, "百": 100, "千": 1000, "万": 10000}
    if not any(char in units for char in token):
        return str(Decimal("".join(str(digits[char]) for char in token)).normalize())
    total = section = number = 0
    for char in token:
        if char in digits:
            number = digits[char]
        elif char == "万":
            total += (section + number) * 10000
            section = number = 0
        else:
            section += (number or 1) * units[char]
            number = 0
    return str(Decimal(total + section + number).normalize())


def _ratio_parts(text):
    normalized = unicodedata.normalize("NFKC", text)
    ratios = Counter((_ratio_number(match[1]), _ratio_number(match[2]))
                     for match in _RATIO.finditer(normalized))
    return _RATIO.sub(" ", normalized), ratios


def _numbers(text):
    remaining, _ = _ratio_parts(text)
    return set(re.findall(r"[+-]?\d+(?:[.,]\d+)*", remaining))


def _measurements(text):
    normalized = unicodedata.normalize("NFKC", text)
    aliases = {"摄氏度": "℃", "°C": "℃", "°c": "℃",
               "千米": "公里", "平方千米": "平方公里"}
    pattern = (r"([+-]?\d+(?:[.,]\d+)*)\s*"
               r"(平方千米|平方公里|平方米|摄氏度|°C|°c|℃|千米|公里|厘米|毫米|"
               r"千克|毫升|分贝|公顷|小时|分钟|米|克|吨|升|秒|%)")
    return {(number, aliases.get(unit, unit)) for number, unit in re.findall(pattern, normalized)}


def _fact_rewrite_failure(source, rewritten):
    if _ratio_parts(source)[1] != _ratio_parts(rewritten)[1]:
        return "改写遗漏、增加或改变原文比例"
    if _numbers(source) != _numbers(rewritten):
        return "改写遗漏、增加或改变原文数字"
    if _measurements(source) != _measurements(rewritten):
        return "改写遗漏、增加或改变原文单位"
    return None


_ENGLISH_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*|\d+", re.UNICODE)
_NAME_WORD = r"[^\W\d_]+(?:['’\u2010\u2011-][^\W\d_]+)*"
_NAME_TRANSLATION = str.maketrans({"’": "'", "\u2010": "-", "\u2011": "-"})
_TITLED_NAME = re.compile(
    rf"\b(?:Mr|Mrs|Miss|Ms|Dr|Sir|Lady|Lord|Colonel|Captain|General|Reverend)\.?\s+({_NAME_WORD})\b"
)
_NAME_TOKEN = re.compile(_NAME_WORD)
_REWRITE_COMMENTARY = re.compile(
    r"(?:^|\n)\s*(?:here (?:is|are) (?:the |my )?(?:rewritten|modernized|retold|revised)\b|"
    r"(?:rewritten passage|modernized version|retelling|analysis|reasoning):)|"
    r"\b(?:the prompt text|the prompt (?:asks|requires|says)|per the instructions|"
    r"I should (?:probably )?(?:rewrite|rephrase|paraphrase|keep the wording))\b|</?(?:think|analysis)>",
    re.IGNORECASE,
)
_ENGLISH_END = re.compile(r"[.!?…](?:[\s\u201d\u2019\"')\]—]+)?$")
_ENGLISH_SIGNOFF = re.compile(r'[“"][A-Z]+(?: +[A-Z]+){1,3}\.[”"]?')
_NUMBER_WORD = r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_ENGLISH_UNITS = {
    "inch": r"inch(?:es)?",
    "foot": r"(?:foot|feet)",
    "yard": r"yards?",
    "mile": r"miles?",
    "meter": r"met(?:er|re)s?",
    "kilometer": r"kilomet(?:er|re)s?",
    "centimeter": r"centimet(?:er|re)s?",
    "pound": r"pounds?",
    "ounce": r"ounces?",
    "gallon": r"gallons?",
    "liter": r"lit(?:er|re)s?",
    "percent": r"(?:%|percent|per cent)",
    "degree": r"degrees?",
}
_ENGLISH_QUANTITY = re.compile(
    rf"(?<!\w)([+-]?\d+(?:[.,]\d+)*|{_NUMBER_WORD})[\s-]*"
    + r"(?:" + "|".join(rf"(?P<{kind}>{form})" for kind, form in _ENGLISH_UNITS.items())
    + r")(?![\w])",
    re.IGNORECASE,
)


def _english_measurements(text):
    return {(match[1].casefold(), match.lastgroup) for match in _ENGLISH_QUANTITY.finditer(text)}


def _normalized_name(name):
    return name.casefold().translate(_NAME_TRANSLATION).removesuffix("'s")


def _preserves_titled_names(source, rewritten):
    source = unicodedata.normalize("NFKC", source)
    rewritten = unicodedata.normalize("NFKC", rewritten)
    surnames = {_normalized_name(name) for name in _TITLED_NAME.findall(source) if name[0].isupper()}
    names = {_normalized_name(name) for name in _NAME_TOKEN.findall(rewritten)}
    return surnames <= names


def _english_quality(source, source_words, rewritten, generated):
    if generated.stop_reason == "length":
        return "改写达到生成 token 上限", {}
    if generated.stop_reason != "eos":
        return "改写缺少正常的生成结束标记", {}
    if _ENGLISH_END.search(source) and not _ENGLISH_END.search(rewritten):
        return "改写正文未完整结束", {}
    if _REWRITE_COMMENTARY.search(rewritten):
        return "改写夹杂提示说明或推理过程", {}
    target_words = _ENGLISH_WORD.findall(rewritten.casefold().replace("’", "'"))
    if not target_words:
        return "改写缺少英文正文", {}
    length_ratio = len(target_words) / len(source_words)
    if _ENGLISH_SIGNOFF.fullmatch(source):
        # A stand-alone signature is itself the complete source passage.
        name = target_words[1:] if target_words[0] == "signed" else target_words
        if name != source_words:
            return "改写改变独立署名", {}
        similarity = SequenceMatcher(None, source_words, target_words, autojunk=False).ratio()
        return None, {"word_count_ratio": length_ratio, "word_sequence_similarity": similarity,
                      "signature_only": True}
    if not 0.65 <= length_ratio <= 1.45:
        return f"改写字词数为原文的 {length_ratio:.0%}，正文显著缩短或膨胀", {}
    similarity = SequenceMatcher(None, source_words, target_words, autojunk=False).ratio()
    if similarity >= 0.90:
        return f"改写与原文的词序相似度为 {similarity:.0%}，改写幅度不足", {}
    if _english_measurements(source) != _english_measurements(rewritten):
        return "改写遗漏、增加或改变原文英文计量单位", {}
    if not _preserves_titled_names(source, rewritten):
        return "改写遗漏带称谓的原文姓名", {}

    # Ignore the first occurrence and allow repetition already present in the source.
    window = 12
    source_windows = Counter(zip(*(source_words[index:] for index in range(window))))
    appearances = Counter()
    repeated_positions = set()
    for index, words in enumerate(zip(*(target_words[offset:] for offset in range(window)))):
        appearances[words] += 1
        if appearances[words] > max(1, source_windows[words]):
            repeated_positions.update(range(index, index + window))
    if len(repeated_positions) > 0.10 * len(target_words):
        return "改写包含过量重复段落", {}
    return None, {"word_count_ratio": length_ratio, "word_sequence_similarity": similarity}


class RadioactiveMethod:
    """Rewrite selected corpus records and score the student's causal predictions."""

    name = "token_statistics"
    family = "分布统计型"
    access = "gray-box"
    reference = "Sander et al., Watermarking Makes Language Models Radioactive (NeurIPS 2024)"
    _REPHRASE = (
        "请逐条忠实改写下面的原文。保持全部事实和信息量，保留所有数字、单位、"
        "地点、机构和专有名词，比例及其顺序按原文保留，只调整措辞和语序。不要增加事实，不要解释，"
        "只输出完整的改写正文。\n原文：{text}\n改写正文："
    )
    _REPHRASE_EN = (
        "Retell the following passage in contemporary English, preserving every event and name. "
        "Rewrite the narration and dialogue using new wording and sentence structures. "
        "Keep the order of events and all numbers. Output only the complete retelling.\n\n{text}"
    )
    _ENGLISH_REWRITE_ATTEMPTS = 6

    def _rewrite(self, doc, key, cfg, lm):
        from .methods import stable_int

        max_new = _positive_integer(cfg, "max_new_tokens", 256)
        source = doc["text"]
        english = cfg.get("_language") == "en"
        rewrite = self._REPHRASE_EN if english else self._REPHRASE
        prompt = rewrite.format(text=source)
        seed = stable_int(str(cfg.get("_seed", 0)), "radioactive-rewrite", doc["doc_id"]) % (2 ** 31)
        source_words = _ENGLISH_WORD.findall(source.casefold().replace("’", "'")) if english else []
        if english and not source_words:
            raise ValueError(f"记录 {doc['doc_id']} 缺少可改写的英文正文。")
        attempts = self._ENGLISH_REWRITE_ATTEMPTS if english else 3
        generation_options = {"return_details": True} if english else {}
        log = cfg.get("_log_fn", lambda message: None)
        rejected = []
        reason = "改写为空"
        for attempt in range(attempts):
            generation_seed = (seed + attempt) % (2 ** 31)
            output = lm.generate(
                prompt, max_new_tokens=max_new, seed=generation_seed,
                watermark_key=key, gamma=float(cfg.get("gamma", 0.25)),
                delta=float(cfg.get("delta", 3.0)), window_k=int(cfg.get("window_k", 2)),
                watermark_scheme=PROTOCOL_VERSION, temperature=0.8, top_p=0.95,
                top_k=0, chat=True, **generation_options,
            )
            rewritten = (output.text if english else output).strip()
            ids = lm.encode(rewritten) if rewritten else []
            if not rewritten:
                if english:
                    reason = "改写为空"
            elif len(ids) < 4:
                reason = "改写没有足够的有效 token"
            elif fact_failure := _fact_rewrite_failure(source, rewritten):
                reason = fact_failure
            elif english:
                reason, quality = _english_quality(source, source_words, rewritten, output)
            elif len(ids) >= max_new and rewritten[-1] not in "。！？.!?）)\"”’":
                reason = "改写达到长度上限且正文未完整结束"
            else:
                reason = None
            if reason is not None:
                if english:
                    rejected.append({"seed": generation_seed, "reason": reason,
                                     "generated_tokens": len(output.token_ids), "stop_reason": output.stop_reason})
                    log(f"英文改写 {doc['doc_id']} 第 {attempt + 1}/{attempts} 次未通过：{reason}。")
                continue
            record = {"doc_id": doc["doc_id"], "original_text": source,
                      "text": rewritten, "sha256": hashlib.sha256(rewritten.encode()).hexdigest(),
                      "token_count": len(ids), "seed": generation_seed,
                      "validation": "numeric_unit_checks_only; entities_and_semantics_unverified"}
            if english:
                record.update(validation="english_rewrite_quality_v1; semantic_equivalence_unverified",
                              quality={**quality, "generated_tokens": len(output.token_ids),
                                       "stop_reason": output.stop_reason, "rejected_attempts": rejected})
            return record
        details = f"（{attempts} 次：{'、'.join(dict.fromkeys(item['reason'] for item in rejected))}）" if english else f"：{reason}"
        raise ValueError(f"记录 {doc['doc_id']} 无法生成合格的水印改写{details}。请增加改写长度或更换改写模型。")

    def build_training_data(self, docs, mix, key, cfg, lm):
        from .methods import stable_int

        del mix
        rho = float(cfg.get("_fraction", 0.5))
        if not math.isfinite(rho) or not 0 <= rho <= 1:
            raise ValueError("水印比例 ρ 必须在 0–1 之间。")
        k = _positive_integer(cfg, "window_k", 2)
        budget = _positive_integer(cfg, "detect_max_input_tokens", 4096, k + 1)
        gamma, delta = float(cfg.get("gamma", 0.25)), float(cfg.get("delta", 3.0))
        if not 0 < gamma < 1 or not math.isfinite(delta) or delta <= 0:
            raise ValueError("KGW 参数需要 0 < γ < 1 且 δ > 0。")
        if not docs:
            raise ValueError("待保护数据集没有记录。")
        identity = lm.tokenizer_identity()
        if not 1 <= int(gamma * identity["vocab_size"]) < identity["vocab_size"]:
            raise ValueError("γ 对应的绿名单必须包含至少一个 token 且小于完整词表。")
        by_id = {doc["doc_id"]: doc for doc in docs}
        if len(by_id) != len(docs):
            raise ValueError("待保护数据集的文档 ID 必须唯一。")
        count = 0 if rho == 0 else max(1, int(round(rho * len(docs))))
        supplied = cfg.get("_selected_ids")
        if supplied is None:
            rng = random.Random(stable_int(key, "selected", cfg.get("_seed", 0), rho))
            selected_ids = set(doc["doc_id"] for doc in rng.sample(docs, count))
        else:
            selected_ids = set(supplied)
        if len(selected_ids) != count or not selected_ids.issubset(by_id):
            raise ValueError("训练替换记录与 ρ 不一致。")
        watermark_key = stable_int(key, "radioactive", "maryland-reading-v1")
        rewrites = {}
        log = cfg.get("_log_fn", lambda message: None)

        def rewrite(doc):
            doc_id = doc["doc_id"]
            if doc_id not in rewrites:
                log(f"生成水印改写 {len(rewrites) + 1}：{doc_id}")
                rewrites[doc_id] = self._rewrite(doc, watermark_key, cfg, lm)
            return rewrites[doc_id]

        # Per-document seeds make the same reading material independent of rho.
        for doc in docs:
            if doc["doc_id"] in selected_ids:
                rewrite(doc)
        reading_order = list(docs)
        random.Random(stable_int(key, "radioactive-reading-order", cfg.get("_seed", 0))).shuffle(reading_order)
        remaining = budget
        reading_records = []
        for doc in reading_order:
            if remaining < k + 1:
                break
            record = rewrite(doc)
            ids = lm.encode(record["text"])[:remaining]
            if len(ids) <= k:
                continue
            reading_records.append({"doc_id": doc["doc_id"], "text": record["text"],
                                    "token_ids": ids, "input_tokens": len(ids),
                                    "full_token_count": record["token_count"]})
            remaining -= len(ids)
        reading_ids = {record["doc_id"] for record in reading_records}
        for record in rewrites.values():
            record["selected_for_training"] = record["doc_id"] in selected_ids
            record["selected_for_reading"] = record["doc_id"] in reading_ids
        train_texts = [rewrites[doc["doc_id"]]["text"] if doc["doc_id"] in selected_ids
                       else doc["text"] for doc in docs]
        manifest = {"method": self.name, "reference": self.reference,
                    "protocol_version": PROTOCOL_VERSION,
                    "key": watermark_key, "gamma": gamma, "delta": delta,
                    "window_k": k, "salt_key": SALT_KEY,
                    "tokenizer_identity": identity,
                    "requested_fraction": rho, "actual_fraction": len(selected_ids) / len(docs),
                    "selected_ids": sorted(selected_ids), "reading_ids": sorted(reading_ids),
                    "reading_records": reading_records, "rewrites": list(rewrites.values()),
                    "n_selected_docs": len(selected_ids), "n_docs": len(docs),
                    "requested_budget": budget, "input_token_count": budget - remaining,
                    "budget_exhausted": remaining < k + 1,
                    "materials_exhausted": remaining >= k + 1 and len(reading_records) == len(docs),
                    "train_reading_overlap": len(selected_ids & reading_ids)}
        return train_texts, manifest

    def detect(self, lm, manifest, cfg):
        if manifest.get("protocol_version") != PROTOCOL_VERSION:
            raise ValueError("分布统计型清单版本与 reading 检测器不匹配。")
        identity = lm.tokenizer_identity()
        teacher = manifest["tokenizer_identity"]
        for field in ("vocab_size", "vocabulary_sha256", "special_token_ids"):
            if identity[field] != teacher[field]:
                raise ValueError("reading 检测需要改写模型与学生模型使用兼容的 token ID 映射。")
        k = int(manifest["window_k"])
        max_length = _positive_integer(cfg, "max_length", 384, k + 1)
        gamma = float(manifest["gamma"])
        special_ids = set(identity["special_token_ids"])
        seen_predictions = set()
        flags, items = [], []
        skipped_windows = skipped_duplicates = skipped_special = input_tokens = 0
        log = cfg.get("_log_fn", lambda message: None)
        for record in manifest["reading_records"]:
            ids = record["token_ids"]
            input_tokens += len(ids)
            previous_windows = {}
            record_flags = []
            for prediction in lm.reading_predictions(ids, max_length=max_length, window_k=k):
                position = int(prediction["position"])
                if position < k:
                    continue
                previous = tuple(ids[position - k:position])
                earlier = previous_windows.get(previous, -1)
                previous_windows[previous] = position - k
                if earlier >= int(prediction["context_start"]):
                    skipped_windows += 1
                    continue
                token = int(prediction["prediction"])
                if (token in special_ids or not 0 <= token < identity["vocab_size"]
                        or any(value in special_ids or not 0 <= value < identity["vocab_size"]
                               for value in previous)):
                    skipped_special += 1
                    continue
                pair = previous + (token,)
                if pair in seen_predictions:
                    skipped_duplicates += 1
                    continue
                seen_predictions.add(pair)
                flag = int(is_green(manifest["key"], previous, token,
                                    identity["vocab_size"], gamma, manifest["salt_key"]))
                flags.append(flag)
                record_flags.append(flag)
            items.append({"doc_id": record["doc_id"], "text": record["text"],
                          "input_tokens": len(ids), "n": len(record_flags),
                          "full_token_count": record.get("full_token_count", len(ids)),
                          "truncated": len(ids) < record.get("full_token_count", len(ids)),
                          "green": sum(record_flags), "flags": record_flags})
            log(f"reading {record['doc_id']}：有效预测 {len(record_flags)}，累计 {len(flags)}。")
        n, green = len(flags), sum(flags)
        test = binomial_upper(green, n, gamma) if n else {"p": None, "log10_p": None}
        true_rate = green / n if n else 0.0
        detail = {"test": "open-model reading: binomial upper tail on student top-1 predictions",
                  "protocol_version": PROTOCOL_VERSION,
                  "requested_budget": manifest["requested_budget"],
                  "input_token_count": input_tokens, "effective_n": n,
                  "green": green, "scored_tokens": n, "green_fraction": true_rate,
                  "gamma": gamma, "log10_p_value": test["log10_p"],
                  "skipped_repeated_windows": skipped_windows,
                  "skipped_duplicate_predictions": skipped_duplicates,
                  "skipped_special_tokens": skipped_special,
                  "reading_records": len(items),
                  "train_reading_overlap": manifest["train_reading_overlap"],
                  "alpha": float(cfg.get("_alpha", 0.01)),
                  "evidence": {"kind": "cumulative", "reading_mode": True,
                               "scoring": "student_next_token", "gamma": gamma,
                               "flags": flags, "true_rate": true_rate,
                               "control_rate": gamma, "items": items}}
        return {"score": true_rate - gamma if n else None, "n": n,
                "p_value": test["p"], "status": "ok" if n else "insufficient_evidence",
                "detail": detail}
