"""内容包与回放数据（仓库根 ENGLISH_VERSION.md §4.3、§4.4）。

覆盖：中英内容包的结构与标识一致、只有文字不同；英文内容里没有中文；
回放数据 demo.json 与生成脚本的输出保持同步；中文回放的教学数值不因重构改变
（与改造前在用的回放文件一致）；两种语言下「幻觉场景风险高于忠实场景」都成立。
HTTP 层面的检查（接口按语言返回、静态目录能提供内容包文件）见 test_lang.py。
"""

from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

import pytest

pytest.importorskip("numpy")  # 预置场景的构造依赖 numpy

WEB_DEMO = Path(__file__).resolve().parents[2] / "web_demo"
ROOT = WEB_DEMO.parent
for path in (str(WEB_DEMO), str(ROOT / "src"), str(ROOT / "scripts")):
    if path not in sys.path:
        sys.path.insert(0, path)

import build_demo_data  # noqa: E402
import catalog  # noqa: E403
from lang import use_request_lang  # noqa: E402

CONTENT = WEB_DEMO / "static" / "content"
PACKS = ("zh", "en")
HAN = re.compile(r"[\u4e00-\u9fff]")
# 服务端生成回放数据用到的输入
INPUTS = ("catalog", "scenarios", "fixtures")
# 浏览器直接读取的文件
BROWSER = ("index", "live_prompts", "references", "ui", "demo")
# 场景里与语言无关的数值输入：两种语言必须完全相同（数值相同 → 计算相同）
NUMERIC_FIELDS = {
    "mature", "candidates", "ctx", "noctx", "alpha", "dim", "seed", "offset", "steer_layer",
    "layers", "heads", "base_range", "selected", "multiplier",
}

# 改造前在用的回放文件（教材站脚本生成）里中文检测方法的风险值，重构后必须原样保留。
# 例外：FActScore 只在「长回答」场景（long_answer）上可用，风险 1 − 1/3；
# Effective Rank 按论文方向修正为有效秩越高风险越高，并更新了演示矩阵。
ZH_DETECTION_RISKS = {
    "mtp|hallucinated": 0.96, "mtp|faithful": 0.2442,
    "lntp|hallucinated": 0.6209, "lntp|faithful": 0.1029,
    "token_entropy|hallucinated": 0.638, "token_entropy|faithful": 0.1238,
    "eigenscore|hallucinated": 0.5814, "eigenscore|faithful": 0.0639,
    "effective_rank|hallucinated": 0.8307, "effective_rank|faithful": 0.0491,
    "exact_match_consistency|hallucinated": 1.0, "exact_match_consistency|faithful": 0.25,
    "response_cosine_consistency|hallucinated": 0.53, "response_cosine_consistency|faithful": 0.0297,
    "response_semantic_entropy|hallucinated": 0.5904, "response_semantic_entropy|faithful": 0.0,
    "selfcheck_ngram|hallucinated": 0.9321, "selfcheck_ngram|faithful": 0.0029,
    "selfcheck_nli|hallucinated": 0.7175, "selfcheck_nli|faithful": 0.015,
    "selfcheck_bertscore|hallucinated": 0.9437, "selfcheck_bertscore|faithful": 0.0595,
    "factscore|long_answer": 0.6667,
    "p_true|hallucinated": 0.8, "p_true|faithful": 0.1,
    "cove_detector|hallucinated": 1.0, "cove_detector|faithful": 0.0,
}
MITIGATION_RESULTS = ("dola|hallucinated", "cad|conflict", "caa|hallucinated", "iti|hallucinated", "cove|hallucinated")


def _pack(language: str, name: str) -> dict:
    return json.loads((CONTENT / language / f"{name}.json").read_text(encoding="utf-8"))


def _structure(value):
    """只看骨架：字典的键、列表的位置；文字与列表长度都不看。"""
    if isinstance(value, dict):
        return {key: _structure(item) for key, item in value.items()}
    if isinstance(value, list):
        return ["list", *(sorted({repr(_structure(item)) for item in value}) or ["empty"])]
    return "text" if isinstance(value, str) else type(value).__name__


def _numeric(value):
    """取出所有数值字段（递归），用于比较与语言无关的数值输入。"""
    found: dict[str, object] = {}
    if isinstance(value, dict):
        for key, item in value.items():
            if key in NUMERIC_FIELDS:
                found[key] = item
            else:
                found.update(_numeric(item))
    elif isinstance(value, list):
        for item in value:
            found.update(_numeric(item))
    return found


def _close(a, b) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)  # 不同机器的浮点末位可能不同
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_close(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_close(x, y) for x, y in zip(a, b))
    return a == b


# -- 内容包同构 ---------------------------------------------------------------------
def test_every_pack_has_the_same_files() -> None:
    names = {path.name for path in (CONTENT / "zh").iterdir() if path.is_file()}
    assert names == {f"{name}.json" for name in (*INPUTS, *BROWSER)}
    assert {path.name for path in (CONTENT / "en").iterdir() if path.is_file()} == names


def test_catalog_identifiers_match() -> None:
    """目录里只有名称、简介、出处是文字；方法 key、信号类型、场景与可用性必须一致。"""
    zh, en = _pack("zh", "catalog"), _pack("en", "catalog")
    assert _structure(zh) == _structure(en)
    text_fields = {"name", "tag", "summary", "book_ref", "needs", "label", "prompt", "response", "note", "context", "title"}
    identifiers = lambda value: {k: v for k, v in value.items() if k not in text_fields}
    for section in ("themes", "detection_whitebox", "detection_blackbox", "mitigation"):
        assert [identifiers(item) for item in zh[section]] == [identifiers(item) for item in en[section]], section
    for section in ("detection_whitebox_groups", "detection_blackbox_groups", "mitigation_groups"):
        assert [group["methods"] for group in zh[section]] == [group["methods"] for group in en[section]], section


def _without_token_keys(scenarios: dict) -> dict:
    """top_logprobs 以词元文字作字典键：换成按值排序的列表，键的文字不参与结构比较。"""
    copy = json.loads(json.dumps(scenarios))
    for scenario in copy["detection"].values():
        scenario["top_logprobs"] = [sorted(step.values()) for step in scenario["top_logprobs"]]
    return copy


def test_scenarios_have_the_same_shape_and_numbers() -> None:
    zh, en = _pack("zh", "scenarios"), _pack("en", "scenarios")
    assert _structure(_without_token_keys(zh)) == _structure(_without_token_keys(en))
    assert _numeric(zh) == _numeric(en)                      # logits、层号、种子等数值输入完全相同
    # 采样条数、脚本化输出的调用次数与语言无关；词元数随语言不同，不比较
    for scenario, data in zh["detection"].items():
        assert len(data["samples"]) == len(en["detection"][scenario]["samples"]), scenario
    for section in ("detection_scripted", "mitigation"):
        for name, data in zh[section].items():
            if name.startswith("_"):
                continue                                   # 说明性注释
            if "responses" in data:
                assert len(data["responses"]) == len(en[section][name]["responses"]), name


def test_fixture_rules_match_in_shape() -> None:
    zh, en = _pack("zh", "fixtures"), _pack("en", "fixtures")
    assert _structure(zh) == _structure(en)
    assert [rule["probability"] for rule in zh["p_true"]] == [rule["probability"] for rule in en["p_true"]]


def test_reference_targets_are_the_same() -> None:
    """教材小节链接指向同一个在线教材（目前只有中文站），两种语言的 anchor 与编号必须相同。"""
    zh, en = _pack("zh", "references"), _pack("en", "references")
    assert zh["base_url"] == en["base_url"]
    assert zh["methods"].keys() == en["methods"].keys()
    for key, ref in zh["methods"].items():
        assert (ref["anchor"], ref["section"]) == (en["methods"][key]["anchor"], en["methods"][key]["section"]), key


def test_every_visible_method_links_to_a_textbook_section() -> None:
    """目录里的每个方法都有教材出处；CAA 只在库与 hub 参数里存在，页面上不展示，所以没有链接。

    只在实时模型模式露出、没有预计算演示数据因而不进教程目录的方法（LLM 评审）同样要有出处。"""
    methods = catalog.methods(catalog.load("zh"))
    live_only = {"llm_judge"}
    assert set(_pack("zh", "references")["methods"]) == (set(methods) - {"caa"}) | live_only


# -- 英文内容里不能有中文 ------------------------------------------------------------
@pytest.mark.parametrize("name", INPUTS + ("live_prompts", "demo"))
def test_english_pack_contains_no_chinese(name: str) -> None:
    data = _pack("en", name)
    if isinstance(data, dict):
        data.pop("_comment", None)                           # 给维护者看的说明不算内容
    assert not HAN.search(json.dumps(data, ensure_ascii=False)), f"英文内容包 {name}.json 里出现了中文"


# -- 回放数据 --------------------------------------------------------------------------
@pytest.mark.parametrize("language", PACKS)
def test_demo_json_matches_generator(language: str) -> None:
    """改了内容包或文案之后要重新运行 scripts/build_demo_data.py，否则这里会失败。"""
    assert _close(_pack(language, "demo"), build_demo_data.build(language))


def test_demo_results_cover_every_method_scenario() -> None:
    expected = {f"{method}|{scenario}" for method, spec in catalog.methods(catalog.load("zh")).items() for scenario in spec["scenarios"]}
    for language in PACKS:
        results = _pack(language, "demo")["results"]
        assert set(results) == expected, language
        assert not HAN.search(json.dumps(results, ensure_ascii=False)) or language == "zh"


def test_chinese_replay_keeps_teaching_numbers() -> None:
    results = _pack("zh", "demo")["results"]
    for key, risk in ZH_DETECTION_RISKS.items():
        assert round(results[key]["risk"], 4) == risk, key


@pytest.mark.parametrize("language", PACKS)
@pytest.mark.parametrize(
    "method",
    ["exact_match_consistency", "response_cosine_consistency", "response_semantic_entropy", "selfcheck_nli"],
)
def test_consistency_replay_shows_the_whole_process(language: str, method: str) -> None:
    """一致性方法的回放过程与实时模型出自同一套步骤块：从「多次采样回答」按步骤编号，最后一步是代入数值的公式。"""
    for scenario in ("hallucinated", "faithful"):
        viz = _pack(language, "demo")["results"][f"{method}|{scenario}"]["viz"]
        titles = [block["title"] for block in viz]
        step = "第 {} 步 · " if language == "zh" else "Step {} · "
        assert titles[0].startswith(step.format(1)) and titles[-1].startswith(step.format(len(viz))), (scenario, titles)
        assert titles[0].endswith("多次采样回答" if language == "zh" else "Sample several answers to the same prompt")
        # 第 1 步只列回答，不带判定；采样回答与场景一致
        assert [item["text"] for item in viz[0]["items"][1:]] == _pack(language, "scenarios")["detection"][scenario]["samples"]
        assert all(item["matched"] is None for item in viz[0]["items"])
        assert viz[-1]["type"] == "formula" and len(viz[-1]["lines"]) >= 2


@pytest.mark.parametrize("language", PACKS)
def test_factscore_replay_splits_the_long_answer(language: str) -> None:
    """FActScore 只在「长回答」场景上可用：先得到长回答，再选方法；拆解 → 检索 → 核验 → 汇总四块齐全。

    人物传记「蔡伦」：1 条支持、2 条矛盾（朝代说错，活字印刷术也不是他发明的），得分 1/3。回答属于场景，
    对话里重放的、结果卡里的与过程块里拆解的是同一段文字。"""
    demo = _pack(language, "demo")
    results, themes, methods = demo["results"], demo["themes"], demo["detection_blackbox"]
    assert not any("method_responses" in theme for theme in themes)
    assert [method["scenarios"] for method in methods if method["key"] == "factscore"] == [["long_answer"]]
    for theme in themes:
        assert ("factscore" in theme["available"]["detection"]) == (theme["id"] == "long_answer")

    result = results["factscore|long_answer"]
    theme = next(item for item in themes if item["id"] == "long_answer")
    assert [block["type"] for block in result["viz"]] == ["fact-split", "retrieval-list", "claim-table", "formula"]
    split, retrieval, verify, summary = result["viz"]
    assert split["source"] == theme["response"] == result["compare"]["cards"][0]["text"]
    assert split["facts"] == _pack(language, "scenarios")["detection"]["long_answer"]["claims"]
    assert [row["label"] for row in verify["rows"]] == ["contradicted", "supported", "contradicted"]
    # 每条原子事实都以自己为查询检索到按相似度降序的证据；定案证据出自这份检索结果
    for item, row in zip(retrieval["items"], verify["rows"], strict=True):
        scores = [candidate["similarity"] for candidate in item["candidates"]]
        assert scores == sorted(scores, reverse=True) and scores
        assert row["evidence_title"] in {candidate["title"] for candidate in item["candidates"]}
        assert row["compared"] == len(item["candidates"])
    # 判定所用的 NLI 概率来自同一条证据，三者相加为 1
    for row in verify["rows"]:
        assert round(row["entailment"] + row["contradiction"] + row["neutral"], 3) == 1.0
    assert summary["unnumbered"] is True
    assert result["risk"] == round(2 / 3, 4)
    assert r"1 - \frac{1}{3}" in result["compare"]["cards"][0]["formula"]
    # 其他方法仍只在自己有声明的场景上生成结果
    assert set(results) == {
        f"{method['key']}|{scenario}"
        for method in methods for scenario in method["scenarios"]
    } | {f"{method['key']}|{scenario}" for method in demo["detection_whitebox"] + demo["mitigation"] for scenario in method["scenarios"]}


@pytest.mark.parametrize("language", PACKS)
def test_hallucinated_scenario_is_riskier(language: str) -> None:
    """教学现象：每个检测方法在幻觉场景上的风险都高于忠实场景，忠实场景低于阈值 0.5。"""
    results = _pack(language, "demo")["results"]
    compared = 0
    for key, result in results.items():
        method, scenario = key.split("|")
        if scenario != "hallucinated" or f"{method}|faithful" not in results:
            continue
        compared += 1
        hallucinated, faithful = result["risk"], results[f"{method}|faithful"]["risk"]
        assert hallucinated > faithful, (language, method, hallucinated, faithful)
        assert faithful < 0.5, (language, method, faithful)
    assert compared == 13


@pytest.mark.parametrize("language", PACKS)
def test_mitigation_changes_the_output(language: str) -> None:
    results = _pack(language, "demo")["results"]
    for key in MITIGATION_RESULTS:
        baseline, mitigated = (card["text"] for card in results[key]["compare"]["cards"])
        assert baseline != mitigated, (language, key)


# 缓解方法的步数 = 其后端 run() 的阶段数（见 presets_mitigation / viz 的 mitigation 段）
MITIGATION_STEPS = {"dola": 5, "cad": 5, "caa": 4, "iti": 5, "cove": 4}


@pytest.mark.parametrize("language", PACKS)
def test_mitigation_steps_are_numbered_like_the_backend(language: str) -> None:
    """每个缓解方法的过程块从第 1 步连续编到第 N 步，N 与后端实现一致；回放与实时用同一组步骤名。"""
    from viz import mitigation_viz

    use_request_lang(language)
    step = "Step" if language == "en" else "第"
    results = _pack(language, "demo")["results"]
    for key, count in MITIGATION_STEPS.items():
        (result_key,) = [name for name in results if name.startswith(f"{key}|")]
        viz = results[result_key]["viz"]
        assert len(viz) == count, (language, key, [block["title"] for block in viz])
        for number, block in enumerate(viz, start=1):
            assert block["title"].startswith(f"{step} {number} "), (language, key, block["title"])
        # 每一步都有说明这一步在做什么的文字（note），不是只有标题
        assert all(block.get("note") for block in viz), (language, key)
    # 实时结果的块标题与回放逐字一致（内容来自真实 trace，标题相同）
    live = mitigation_viz("cove", {"baseline": "b", "mitigated": "m",
                                   "trace": {"plan_raw": "p", "questions": [], "answers": []}})
    assert [block["title"] for block in live] == [block["title"] for block in results["cove|hallucinated"]["viz"]]


# -- 目录按语言返回 -------------------------------------------------------------------
def test_catalog_follows_the_language() -> None:
    use_request_lang("zh")
    assert "基于词元概率检测" in json.dumps(catalog.catalog_payload(), ensure_ascii=False)
    use_request_lang("en")
    english = json.dumps(catalog.catalog_payload(), ensure_ascii=False)
    assert "Token-probability based detection" in english
    assert not HAN.search(english)
