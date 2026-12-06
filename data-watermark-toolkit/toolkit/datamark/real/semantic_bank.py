"""Read the pre-generated fictitious-knowledge bank and plan document-level injection."""

from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
import hashlib
import json
import math
from pathlib import Path
import random


ENTITY_LIMIT = 16
ATTRIBUTE_LIMIT = 8
DEFAULT_BANK_PATH = Path(__file__).resolve().parents[2] / "data" / "fictitious_knowledge"


def _bounded_integer(value, label: str, maximum: int) -> int:
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f"{label}需为 1–{maximum} 的整数。")
    return value


def _unique_strings(values, label: str) -> list[str]:
    if not isinstance(values, list) or any(not isinstance(value, str) or not value.strip() for value in values):
        raise ValueError(f"语义知识库的{label}需为非空字符串列表。")
    return list(dict.fromkeys(value.strip() for value in values))


@lru_cache(maxsize=4)
def _read_bank(source_name: str, source_stamp: tuple[int, int],
               articles_name: str, articles_stamp: tuple[int, int]) -> dict:
    # The stamps form the cache key so replacing a bank invalidates its parsed index.
    source_bytes = Path(source_name).read_bytes()
    article_bytes = Path(articles_name).read_bytes()
    source = json.loads(source_bytes)
    if not isinstance(source, dict) or source.get("schema_version") != 1:
        raise ValueError("语义知识库的 schema_version 需为 1。")
    frame_rows = source.get("frames")
    entity_rows = source.get("entities")
    if not isinstance(frame_rows, list) or not isinstance(entity_rows, list):
        raise ValueError("语义知识库缺少 frames 或 entities 列表。")

    frames = {}
    for frame in frame_rows:
        if not isinstance(frame, dict) or not isinstance(frame.get("id"), str) or not frame["id"]:
            raise ValueError("语义知识库的类别缺少 id。")
        if frame["id"] in frames:
            raise ValueError("语义知识库的类别 id 重复。")
        attributes = frame.get("attributes")
        if not isinstance(attributes, list) or not attributes:
            raise ValueError("语义知识库的类别缺少属性。")
        parsed_attributes = []
        seen_attributes = set()
        for attribute in attributes:
            if not isinstance(attribute, dict) or not isinstance(attribute.get("id"), str):
                raise ValueError("语义知识库的属性缺少 id。")
            attribute_id = attribute["id"]
            label = attribute.get("label")
            if not attribute_id or attribute_id in seen_attributes or not isinstance(label, str) or not label.strip():
                raise ValueError("语义知识库的属性 id 或名称无效。")
            candidates = _unique_strings(attribute.get("candidates"), "属性候选值")
            if len(candidates) < 4:
                raise ValueError("语义知识库的每个属性至少需要四个不同候选值。")
            seen_attributes.add(attribute_id)
            parsed_attributes.append({"id": attribute_id, "label": label.strip(), "candidates": candidates})
        frames[frame["id"]] = {"id": frame["id"], "label": frame.get("label", frame["id"]),
                               "attributes": parsed_attributes}

    entities = []
    entity_ids = set()
    for entity in entity_rows:
        if not isinstance(entity, dict) or not isinstance(entity.get("id"), str):
            raise ValueError("语义知识库的实体缺少 id。")
        entity_id = entity["id"]
        name = entity.get("name")
        frame = frames.get(entity.get("frame_id"))
        values = entity.get("values")
        sentence_groups = entity.get("sentences")
        if (not entity_id or entity_id in entity_ids or not isinstance(name, str) or not name.strip()
                or frame is None or not isinstance(values, dict) or not isinstance(sentence_groups, dict)):
            raise ValueError("语义知识库的实体、类别或目标值无效。")
        sentences = {}
        for attribute in frame["attributes"]:
            if values.get(attribute["id"]) not in attribute["candidates"]:
                raise ValueError(f"语义知识库中 {name} 的目标值不在候选池内。")
            sentences[attribute["id"]] = _unique_strings(sentence_groups.get(attribute["id"]), "事实语句")
            if not sentences[attribute["id"]]:
                raise ValueError(f"语义知识库中 {name} 缺少事实语句。")
        entity_ids.add(entity_id)
        entities.append({"id": entity_id, "name": name.strip(), "frame": frame,
                         "values": dict(values), "sentences": sentences})
    if not entities:
        raise ValueError("语义知识库没有可用实体。")

    pools = defaultdict(list)
    entities_by_id = {entity["id"]: entity for entity in entities}
    article_ids = set()
    article_texts = set()
    for source_row, line in enumerate(article_bytes.decode("utf-8").splitlines(), 1):
        if not line.strip():
            continue
        article = json.loads(line)
        if not isinstance(article, dict):
            raise ValueError(f"语义知识库第 {source_row} 篇文章格式无效。")
        article_id = article.get("id")
        entity_id = article.get("entity_id")
        attribute_count = article.get("n_attributes")
        text = article.get("text")
        if (not isinstance(article_id, str) or not article_id or article_id in article_ids
                or entity_id not in entity_ids or type(attribute_count) is not int
                or not 1 <= attribute_count <= ATTRIBUTE_LIMIT
                or not isinstance(text, str) or not text.strip()):
            raise ValueError(f"语义知识库第 {source_row} 篇文章的标识、实体或内容无效。")
        # Repeated text must not inflate the selectable document pool.
        if text in article_texts:
            raise ValueError(f"语义知识库第 {source_row} 篇文章与另一篇正文重复。")
        entity = entities_by_id[entity_id]
        attributes = entity["frame"]["attributes"]
        if attribute_count > len(attributes) or entity["name"] not in text:
            raise ValueError(f"语义知识库第 {source_row} 篇文章缺少所选实体或属性。")
        for attribute in attributes[:attribute_count]:
            if (entity["values"][attribute["id"]] not in text
                    or not any(sentence in text for sentence in entity["sentences"][attribute["id"]])):
                raise ValueError(f"语义知识库第 {source_row} 篇文章未包含全部所选事实。")
        for attribute in attributes[attribute_count:]:
            if any(sentence in text for sentence in entity["sentences"][attribute["id"]]):
                raise ValueError(f"语义知识库第 {source_row} 篇文章混入未选择的属性。")
        article_ids.add(article_id)
        article_texts.add(text)
        pools[(entity_id, attribute_count)].append({
            "id": article_id, "entity_id": entity_id, "n_attributes": attribute_count,
            "text": text, "source_row": source_row,
        })
    return {"entities": entities, "pools": dict(pools), "generator": source.get("generator", "unknown"),
            "generation_method": source.get("generation_method", "pre_generated_sentence_combinations"),
            "bank_version": source.get("bank_version", source["schema_version"]),
            "bank_id": hashlib.sha256(source_bytes + article_bytes).hexdigest()}


def load_bank(bank_path=None) -> dict:
    directory = Path(bank_path) if bank_path is not None else DEFAULT_BANK_PATH
    if bank_path is None and not directory.is_dir():
        directory = Path(__file__).resolve().parents[1] / "_semantic_data"
    source = directory / "source.json"
    articles = directory / "articles.jsonl"
    try:
        source_stat, article_stat = source.stat(), articles.stat()
        return _read_bank(str(source.resolve()), (source_stat.st_mtime_ns, source_stat.st_size),
                          str(articles.resolve()), (article_stat.st_mtime_ns, article_stat.st_size))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"语义知识预生成库无法读取：{exc}") from exc


def _material_examples(articles: list[dict], entities: list[dict], n_attributes: int) -> list[dict]:
    by_id = {entity["id"]: entity for entity in entities}
    examples = []
    for article in articles[:3]:
        entity = by_id[article["entity_id"]]
        targets = "\n".join(f"{attribute['label']}：{entity['values'][attribute['id']]}"
                            for attribute in entity["frame"]["attributes"][:n_attributes])
        examples.append({"id": article["id"], "entity_id": article["entity_id"], "text": article["text"],
                         "source": article.get("source", "articles.jsonl"), "source_row": article["source_row"],
                         "fields": [["虚构实体", entity["name"]], ["目标属性", targets],
                                    ["独立水印文档", article["text"]]]})
    return examples


def _select_articles(pools: list[list[dict]], count: int) -> list[dict]:
    selected = []
    offsets = [0] * len(pools)
    while len(selected) < count:
        for index, pool in enumerate(pools):
            if offsets[index] < len(pool) and len(selected) < count:
                selected.append(pool[offsets[index]])
                offsets[index] += 1
    return selected


def _plan(n_entities: int, n_attributes: int, fraction: float, background_count: int,
          seed: int = 0, bank_path=None, include_candidates=False, language="zh") -> tuple[list[dict], dict]:
    n_entities = _bounded_integer(n_entities, "虚构实体数", ENTITY_LIMIT)
    n_attributes = _bounded_integer(n_attributes, "每个实体属性数", ATTRIBUTE_LIMIT)
    if type(background_count) is not int or background_count < 0:
        raise ValueError("背景文档数需为非负整数。")
    try:
        rho = float(fraction)
    except (TypeError, ValueError) as exc:
        raise ValueError("语义知识型的水印比例需在 0–1 之间。") from exc
    if not math.isfinite(rho) or not 0 <= rho <= 1:
        raise ValueError("语义知识型的水印比例需在 0–1 之间。")

    if language == "en" and bank_path is None:
        from .english_semantic_bank import bank as english_bank

        bank = english_bank(n_attributes)
    else:
        bank = load_bank(bank_path)
    entities = bank["entities"][:n_entities]
    if len(entities) != n_entities or any(len(entity["frame"]["attributes"]) < n_attributes for entity in entities):
        raise ValueError("当前语义知识库没有所选数量的实体或属性。")
    rng = random.Random(seed)
    pools = []
    facts = []
    selected_entities = []
    for entity in entities:
        attributes = entity["frame"]["attributes"][:n_attributes]
        selected_entities.append({"id": entity["id"], "name": entity["name"],
                                  "frame_id": entity["frame"]["id"],
                                  "frame_label": entity["frame"]["label"],
                                  "values": {attribute["id"]: entity["values"][attribute["id"]]
                                             for attribute in attributes}})
        for attribute in attributes:
            answer = entity["values"][attribute["id"]]
            controls = [value for value in attribute["candidates"] if value != answer]
            name, label = entity["name"], attribute["label"]
            questions = [f"{name}的{label}是什么？", f"请说出{name}的{label}。", f"根据资料，{name}的{label}是多少？"]
            fact = {"entity": name, "entity_id": entity["id"], "attribute": label,
                    "attribute_id": attribute["id"], "answer": answer,
                    "choices": [answer] + controls[:3], "candidate_values": list(attribute["candidates"]),
                    "questions": questions}
            if language == "en":
                fact.update(questions=[f"What is the {label} of {name}?",
                                       f"Name the {label} of {name}.",
                                       f"According to the register, what is the {label} of {name}?"],
                            completion_prompt=f"The {label} of {name} is")
            facts.append(fact)
        pool = list(bank["pools"].get((entity["id"], n_attributes), []))
        if rho > 0 and not pool:
            raise ValueError(f"语义知识库中 {entity['name']} 缺少 {n_attributes} 属性的缓存文章。")
        rng.shuffle(pool)
        pools.append(pool)

    capacity = sum(len(pool) for pool in pools)
    count = capacity if rho == 1 else math.floor(background_count * rho / (1 - rho) + 0.5)
    maximum_fraction = capacity / (background_count + capacity) if background_count + capacity else 0.0
    if 0 < rho < 1 and count < n_entities:
        raise ValueError(f"当前水印比例仅能新增 {count} 篇文章，不足以覆盖所选的 {n_entities} 个实体。"
                         "请调高水印比例或减少虚构实体数。")
    if count > capacity:
        raise ValueError(f"语义知识缓存容量不足：本次需新增 {count} 篇，所选实体和属性只有 {capacity} 篇。"
                         f"当前背景文档数下可用比例最高约为 {maximum_fraction:.6f}，请降低水印比例或扩充预生成库。")
    if rho == 1 and capacity == 0:
        raise ValueError("当前所选实体和属性没有可用于纯水印训练的缓存文章。")
    selected = _select_articles(pools, count)

    training_background_count = 0 if rho == 1 else background_count
    total = training_background_count + count
    examples = _material_examples(selected, entities, n_attributes)
    metadata = {"protocol_version": "semantic-bank-v1", "facts": facts, "n_facts": len(facts), "n_passages": count,
                "n_entities": n_entities, "n_attributes": n_attributes,
                "entity_limit": ENTITY_LIMIT, "attribute_limit": ATTRIBUTE_LIMIT,
                "requested_fraction": rho, "actual_fraction": count / total if total else 0.0,
                "input_background_count": background_count, "background_count": training_background_count,
                "watermark_count": count, "pool_size": capacity, "maximum_mixed_fraction": maximum_fraction,
                "bank_version": bank["bank_version"], "bank_id": bank["bank_id"],
                "generator": bank["generator"], "generation_method": bank["generation_method"],
                "entities": selected_entities,
                "selected_articles": [{key: value for key, value in article.items() if key != "text"}
                                      for article in selected],
                "material_examples": examples}
    if include_candidates and rho == 0:
        original_pools = [bank["pools"].get((entity["id"], n_attributes), []) for entity in entities]
        candidates = _select_articles(original_pools, min(3, capacity))
        metadata["candidate_examples"] = _material_examples(candidates, entities, n_attributes)
    return selected, metadata


def preview(n_entities: int, n_attributes: int, fraction: float, background_count: int,
            seed: int = 0, bank_path=None, language="zh") -> dict:
    """Plan the same document selection as a run without loading or calling a model."""
    return _plan(n_entities, n_attributes, fraction, background_count, seed, bank_path,
                 include_candidates=True, language=language)[1]


def build_training_data(docs, cfg, method: str, reference: str):
    selected, manifest = _plan(cfg.get("n_entities", 4), cfg.get("n_attributes", 4),
                               cfg.get("_fraction", 0.5), len(docs), cfg.get("_seed", 0),
                               cfg.get("bank_path"), language=cfg.get("_language", "zh"))
    background = [] if manifest["requested_fraction"] == 1 else [doc["text"] for doc in docs]
    manifest.update(method=method, reference=reference)
    return background + [article["text"] for article in selected], manifest
