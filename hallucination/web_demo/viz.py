"""实时结果的预设式展示数据：结论卡、词元标注与过程块。

预设面板把 ``content/{lang}/demo.json`` 里每条结果渲染成三部分——结果展示框的
结论卡（``compare.cards``，缓解为基线 / 缓解后对照 + ``token_marks``）、过程框的分步图示
（``viz``，块类型见 ``preset.js``）和结果说明（``warnings``）。实时工作台在 worker 里
算出同类中间量，本模块把它们整理成同一套 schema，实时面板因此可以直接复用预设的渲染器：

- ``detection_compare`` / ``detection_token_marks`` / ``detection_warnings`` + ``detection_viz``：检测；
- ``mitigation_compare`` / ``mitigation_marks`` + ``mitigation_viz``：缓解。

预设里依赖人工标注的数据（正确答案、「幻觉词元」的标注）实时模式没有真值，
一律不出现在实时结果里；取代它们的是后端真实算出的量（词元概率、两段输出的逐词元差异）。
一致性类方法的 ``*_steps`` 构建函数由预设回放（``presets_detection``）与实时模型共用，
两边同一次运行画出同样的步骤。

文案走 ``tr()``，随请求语言变化。块是尽力而为：scorer 没暴露所需数字的方法只是少画几块，
不让检测本身失败。
"""
from __future__ import annotations

import math
from typing import Any

from lang import tr

from hallucination.detection.utils.text import split_sentences

_MAX_BARS = 40
MATRIX_COLS = 6     # 隐状态矩阵 X 列出的维数（真实宽度是模型的隐藏维度）
_MARK_TOKENS = 160  # 词元级标注一行最多列出的词元数
_MATRIX_ROWS = 10   # 矩阵块最多列出的行 / 列数（隐藏状态矩阵 X、Gram 矩阵）
_CURVE_POINTS = 5   # 层间 JSD 曲线最多列出的候选早层数（再多标签会重叠）


def _pct(value: float) -> str:
    return f"{float(value):.1%}"


def _num(value: Any, digits: int = 3) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(number):
        return 0.0
    return round(number, digits) + 0.0  # + 0.0 turns a "-0.000" entropy into 0.0


def _sample_label(index: int) -> str:
    return tr("viz.sample", n=index + 1)


def _has_text(key: str) -> bool:
    """词典里是否有该键（缺键时 tr() 原样返回键名）。"""
    return tr(key) != key


def _min_probability_index(inter: dict[str, Any], logprobs: list[float]) -> int:
    """生成概率最低的词元在序列里的位置：只在 scorer 实际打分的词元（``raw.token_indices``）里找，
    高亮的词元才与结论卡里的「最小词元」是同一个。"""
    indices = [int(value) for value in ((inter.get("raw") or {}).get("token_indices") or [])]
    scored = [index for index in indices if 0 <= index < len(logprobs)] or list(range(len(logprobs)))
    return min(scored, key=logprobs.__getitem__)


# --------------------------------------------------------------------------- #
# detection
# --------------------------------------------------------------------------- #
def _token_probability_viz(method: str, inter: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    """MTP / LNTP 的过程：每个词元的生成概率 → 把真实数值代入公式换算风险。"""
    tokens = [str(value) for value in (inter.get("tokens") or [])]
    logprobs = [float(value) for value in (inter.get("token_logprobs") or [])]
    if not tokens or not logprobs:
        return []
    positions, hidden = _answer_positions(inter, min(len(tokens), len(logprobs)))
    count = min(len(positions), _MAX_BARS)
    min_index = _min_probability_index(inter, logprobs)
    items = [
        {
            "label": str(tokens[index]) or tr("viz.token_fragment"),
            "value": _num(math.exp(max(-20.0, logprobs[index])), 5),
            "highlight": method == "mtp" and index == min_index,
        }
        for index in positions[:count]
    ]
    note = tr("viz.mtp.note") if method == "mtp" else tr("viz.lntp.note")
    if len(positions) > count:
        note = f"{note} {tr('viz.truncated', n=count)}"
    if method == "mtp" and min_index not in positions[:count]:
        note = f"{note} {tr('viz.min_token', token=tokens[min_index], value=_pct(math.exp(max(-20.0, logprobs[min_index]))))}"
    scored = {int(value) for value in ((inter.get("raw") or {}).get("token_indices") or [])}
    counted = [index for index in hidden if not scored or index in scored]
    if counted:
        note = f"{note} {tr('viz.token_prob.note_special', n=len(counted), tokens=', '.join(dict.fromkeys(tokens[index] for index in counted)))}"
    final = payload.get("final") or {}
    return [
        {
            "type": "token-bars",
            "title": tr("viz.step", n=1, title=tr("viz.token_prob.title")),
            "format": "percent",
            "items": items,
            "note": note,
        },
        _token_probability_formula(
            method, tokens, logprobs, min_index=min_index, positions=positions,
            score=_num(final.get("score")), risk=_num(final.get("risk")),
        ),
    ]


def _answer_positions(inter: dict[str, Any], total: int) -> tuple[list[int], list[int]]:
    """回答正文各词元的位置，以及被去掉的位置（结束符等特殊词元）。

    结论卡里的回答文本不含特殊词元，逐词元的条形与标注也只列正文的词元；打分仍按 scorer 实际
    用到的全部词元（``raw.token_indices``），被去掉的词元若参与了计算，会在说明里注明。
    """
    special = [bool(value) for value in (inter.get("token_is_special") or [])]
    hidden = [index for index in range(min(total, len(special))) if special[index]]
    return [index for index in range(total) if index not in set(hidden)], hidden


def _token_probability_formula(
    method: str, tokens: list[str], logprobs: list[float], *, min_index: int, positions: list[int],
    score: float, risk: float,
) -> dict[str, Any]:
    """第 2 步：公式代入真实数值。MTP 是概率最低的词元的生成概率，LNTP 是全部词元概率的几何平均。"""
    if method == "mtp":
        index = min_index
        token = (str(tokens[index]) or tr("viz.token_fragment")) if index < len(tokens) else ""
        lines = [
            rf"$\mathrm{{MTP}}\ (\text{{Minimum Token Probability}}) = \min_t p_t = p(\text{{“{_tex(token)}”}}) = {_latex_pct(score)}$",
            rf"$\mathrm{{risk}} = 1 - \mathrm{{MTP}} = 1 - {_latex_pct(score)} = {risk:.3f}$",
        ]
        title, note = tr("viz.token_prob.step_mtp"), tr("viz.token_prob.note2_mtp", token=token)
    else:
        first = _latex_pct(math.exp(max(-20.0, logprobs[positions[0]])))
        last = _latex_pct(math.exp(max(-20.0, logprobs[positions[-1]])))
        lines = [
            rf"$\mathrm{{LNTP}}\ (\text{{Length-Normalized Token Probability}}) = \left(\prod_t p_t\right)^{{1/L}}"
            rf" = \left({first} \times \cdots \times {last}\right)^{{1/{len(logprobs)}}} = {_latex_pct(score)}$",
            rf"$\mathrm{{risk}} = 1 - \mathrm{{LNTP}} = 1 - {_latex_pct(score)} = {risk:.3f}$",
        ]
        title, note = tr("viz.token_prob.step_lntp"), tr("viz.token_prob.note2_lntp")
    return {"type": "formula", "title": tr("viz.step", n=2, title=title), "lines": lines, "note": note}


def _entropy_from_candidates(steps: list[Any]) -> tuple[list[int], list[float], list[float], list[float]]:
    """按 ``TokenEntropyScorer`` 的公式从 top-k 候选分布重算逐步的熵（旧结果缺 ``raw`` 时的兜底）。"""
    kept: list[int] = []
    entropies: list[float] = []
    normalized: list[float] = []
    coverage: list[float] = []
    for index, entries in enumerate(steps):
        logprobs = [float(entry[2]) for entry in entries]
        total = sum(math.exp(value) for value in logprobs)
        if len(logprobs) < 2 or total <= 0:
            continue
        probs = [math.exp(value) / total for value in logprobs]
        entropy = -sum(value * math.log(value + 1e-12) for value in probs)
        kept.append(index)
        entropies.append(entropy)
        normalized.append(entropy / math.log(len(probs)))
        coverage.append(min(1.0, total))
    return kept, entropies, normalized, coverage


def _token_entropy_viz(inter: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    """词元熵的过程：每个词元的归一化熵（附熵最高一步的候选分布）→ 取平均得到风险。

    逐步的熵、覆盖率直接取自 scorer 的 ``raw``（后端真正用来打分的数）；只暴露 1 个候选的步
    被 scorer 跳过，这里按位置对齐其余步。
    """
    steps = list(inter.get("top_logprobs") or [])
    raw = inter.get("raw") or {}
    entropies = [float(value) for value in (raw.get("entropies") or [])]
    normalized = [float(value) for value in (raw.get("normalized_entropies") or [])]
    coverage = [float(value) for value in (raw.get("distribution_coverage") or [])]
    kept = [index for index, entries in enumerate(steps) if len(entries) > 1]
    if not normalized or not (len(kept) == len(normalized) == len(entropies) == len(coverage)):
        kept, entropies, normalized, coverage = _entropy_from_candidates(steps)
    if not normalized:
        return []

    items: list[dict[str, Any]] = []
    for position, (index, value) in enumerate(zip(kept, normalized, strict=False)):
        if position >= _MAX_BARS:
            break
        entries = steps[index]
        top = max(entries, key=lambda entry: float(entry[2]))
        items.append(
            {
                "label": tr("viz.entropy.step_token", n=index + 1, token=str(top[1])),
                "value": _num(value, 4),
                "note": tr("viz.entropy.candidates", k=len(entries)),
                "highlight": False,
            }
        )
    top_position = max(range(len(items)), key=lambda index: items[index]["value"])
    items[top_position]["highlight"] = True
    note = tr("viz.entropy.note")
    if len(normalized) > _MAX_BARS:
        note = f"{note} {tr('viz.truncated', n=_MAX_BARS)}"

    # 熵最高那个词元的候选分布：解释公式里的 k 和 pᵢ（与归一化熵公式里的 pᵢ 一致）
    best_index = kept[top_position]
    candidates = sorted(steps[best_index], key=lambda entry: -float(entry[2]))
    total = sum(math.exp(float(entry[2])) for entry in candidates)
    rows = [
        [
            str(entry[1]),
            f"{float(entry[2]):.2f}",
            _pct(math.exp(float(entry[2]))),
            f"p{_subscript(index + 1)} = {math.exp(float(entry[2])) / total:.3f}",
        ]
        for index, entry in enumerate(candidates)
    ]
    risk = _num((payload.get("final") or {}).get("risk"))
    return [
        {
            "type": "token-bars",
            "title": tr("viz.step", n=1, title=tr("viz.entropy.title")),
            "format": "percent",
            "lines": [f"{tr('viz.entropy.formula')}　　{tr('viz.entropy.formula_norm')}"],
            "items": items,
            "note": note,
            "parts": [
                {
                    "type": "logit-table",
                    "title": tr("viz.entropy.part_title", n=best_index + 1, token=str(candidates[0][1])),
                    "columns": [
                        tr("viz.entropy.col_candidate"),
                        tr("viz.entropy.col_logp"),
                        tr("viz.entropy.col_prob"),
                        tr("viz.entropy.col_p"),
                    ],
                    "rows": rows,
                }
            ],
        },
        {
            "type": "formula",
            "title": tr("viz.step", n=2, title=tr("viz.entropy.title_mean")),
            "lines": [_entropy_mean_line(normalized, risk)],
            "note": tr("viz.entropy.note_mean"),
        },
    ]


def _entropy_mean_line(values: list[float], risk: float) -> str:
    """``risk = mean(H̃_1, …, H̃_L) = (各项之和) / L = risk``：结论卡的公式与过程的最后一步共用。"""
    terms = " + ".join(_latex_pct(value) for value in values[:_MAX_TERMS])
    if len(values) > _MAX_TERMS:
        terms += r" + \cdots"
    return (
        rf"$\mathrm{{risk}} = \mathrm{{mean}}(\tilde{{H}}_1, \ldots, \tilde{{H}}_L)"
        rf" = \frac{{{terms}}}{{L = {len(values)}}} = {_latex_pct(risk)}$"
    )


def _latex_sum(values: list[float], digits: int = 3) -> str:
    """一列数字的 LaTeX 加和：``1.862 + 1.405 - 3.000``。"""
    parts = [f"{values[0]:.{digits}f}"]
    for value in values[1:]:
        parts.append(f"{'-' if value < 0 else '+'} {abs(value):.{digits}f}")
    return " ".join(parts)


_SUBSCRIPT_DIGITS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")


def _subscript(number: int) -> str:
    """p₁、p₂ 这类下标。"""
    return str(number).translate(_SUBSCRIPT_DIGITS)


def _capped(note: str, total: int, shown: int) -> str:
    """矩阵 / 谱条只列出前 ``shown`` 项时，在说明后注明总数。"""
    return f"{note} {tr('viz.cons.truncated', shown=shown, total=total)}" if total > shown else note


def _spectrum_viz(method: str, inter: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    """EigenScore / Effective Rank 的过程：采样 → 隐状态矩阵 X → Gram 矩阵与特征值谱 / 奇异值谱 → 换算风险。

    实时工作台对两个方法用同一套多样本一致性语义算风险（``risk = (erank − 1) / (min(n, d) − 1)``，
    表示越分散风险越高），EigenScore 作为谱的汇总量一并给出。矩阵 X 的真实宽度是模型隐藏维度，
    表格里只列出前几维；采样数很多时矩阵与谱条各取前几项（公式仍按全部值计算）。
    """
    blocks: list[dict[str, Any]] = []

    def _step(key: str) -> str:
        return tr("viz.step", n=len(blocks) + 1, title=tr(key))

    texts = [str(value) for value in (inter.get("sample_texts") or [])]
    if texts:
        blocks.append(
            {
                "type": "sample-badges",
                "title": _step("viz.spectrum.step_sample"),
                "items": [{"label": _sample_label(index), "text": text, "matched": None} for index, text in enumerate(texts)],
                "note": tr("viz.spectrum.note_sample", n=len(texts)),
            }
        )
    rows = [[float(value) for value in row] for row in (inter.get("hidden_matrix") or []) if row]
    matrix = rows[:_MATRIX_ROWS]
    samples = int(inter.get("n_samples") or len(rows))
    dimension = int(inter.get("hidden_dim") or (len(rows[0]) if rows else 0))
    labels = [_sample_label(index) for index in range(max(samples, len(rows)))]
    if matrix:
        largest = max(abs(value) for row in matrix for value in row) or 1.0
        blocks.append(
            {
                "type": "matrix",
                "title": _step("viz.spectrum.step_hidden"),
                "lines": [rf"$X \in \mathbb{{R}}^{{n \times d}},\quad n = {samples},\ d = {dimension}$"],
                "row_labels": labels[:len(matrix)],
                "col_labels": [f"h{_subscript(index + 1)}" for index in range(len(matrix[0]))],
                "values": matrix,
                "weights": [[abs(value) / largest for value in row] for row in matrix],
                "format": "value2",
                "note": _capped(
                    tr("viz.spectrum.hidden_note", dim=dimension, shown=len(matrix[0])), len(rows), _MATRIX_ROWS
                ),
            }
        )
    eigenvalues = [float(value) for value in (inter.get("eigenvalues_gram") or [])]
    singular = [float(value) for value in (inter.get("singular_values") or [])]
    full_gram = [[float(value) for value in row] for row in (inter.get("gram_matrix") or []) if row]
    gram = [row[:_MATRIX_ROWS] for row in full_gram[:_MATRIX_ROWS]]
    if not singular and eigenvalues:
        singular = [math.sqrt(max(0.0, value)) for value in eigenvalues]
    if method == "eigenscore" and eigenvalues:
        # Gram 矩阵（n×n）及其特征值谱；没有矩阵数据时至少给出特征值谱
        spectrum = {
            "type": "token-bars",
            "title": tr("viz.spectrum.part_eigen"),
            "format": "value2",
            "lines": [r"$G = Q\,\mathrm{diag}(\lambda_1, \ldots, \lambda_n)\,Q^{\top}$"],
            "items": [{"label": f"λ{index + 1}", "value": _num(value, 6)}
                      for index, value in enumerate(eigenvalues[:_MAX_BARS])],
            "note": _capped(tr("viz.spectrum.part_eigen_note"), len(eigenvalues), _MAX_BARS),
        }
        if gram:
            largest = max(abs(value) for row in gram for value in row) or 1.0
            block: dict[str, Any] = {
                "type": "matrix",
                "title": _step("viz.spectrum.step_gram"),
                "lines": [r"$\tilde{X} = X - \bar{X}$", r"$G = \tilde{X}\tilde{X}^{\top} / (n - 1)$"],
                "row_labels": labels[:len(gram)],
                "col_labels": labels[:len(gram[0])],
                "values": gram,
                "weights": [[abs(value) / largest for value in row] for row in gram],
                "format": "value3",
                "note": _capped(tr("viz.spectrum.gram_note"), len(full_gram), _MATRIX_ROWS),
            }
            block["parts"] = [spectrum]
            blocks.append(block)
        else:
            blocks.append({**spectrum, "title": _step("viz.spectrum.step_gram")})
    elif singular:
        blocks.append(
            {
                "type": "token-bars",
                "title": _step("viz.effective.title"),
                "format": "value2",
                "lines": [r"$X = U\,\mathrm{diag}(\sigma_1, \ldots, \sigma_n)\,V^{\top}$"],
                "items": [{"label": f"σ{index + 1}", "value": _num(value, 6)}
                          for index, value in enumerate(singular[:_MAX_BARS])],
                "note": _capped(tr("viz.spectrum.singular_note"), len(singular), _MAX_BARS),
            }
        )
    total = sum(singular)
    if total <= 0:
        return blocks
    probabilities = [value / total for value in singular]
    entropy = float(inter.get("spectral_entropy") if inter.get("spectral_entropy") is not None else -sum(p * math.log(p + 1e-12) for p in probabilities))
    effective_rank = float(inter.get("effective_rank") if inter.get("effective_rank") is not None else math.exp(entropy))
    risk = _num((payload.get("final") or {}).get("risk"))
    max_rank = int(inter.get("max_rank") or max(1, min(samples, dimension) if samples and dimension else 1))
    lines: list[str] = []
    note = tr("viz.effective.note")
    title = tr("viz.effective.step_score")
    if method == "eigenscore":
        alpha = float(inter.get("eigen_alpha") or 1e-3)
        logs = [math.log10(value + alpha) for value in eigenvalues]
        score = float(inter.get("eigen_score") if inter.get("eigen_score") is not None else sum(logs) / len(logs))
        lines.append(
            rf"$\mathrm{{EigenScore}} = \frac{{1}}{{n}}\sum_{{i=1}}^{{n}} \log_{{10}}(\lambda_i + \alpha)"
            rf" = \frac{{1}}{{{len(logs)}}}({_latex_sum(logs)}) = {score:.3f}$"
        )
        note, title = tr("viz.eigen.note", alpha=f"{alpha:g}"), tr("viz.eigen.step_score")
    shown = ",\\ ".join(f"{value:.3f}" for value in probabilities[:_MATRIX_ROWS])
    if len(probabilities) > _MATRIX_ROWS:
        shown += ",\\ \\cdots"
    lines.extend(
        [
            rf"$p_i = \sigma_i \,/\, \sum_{{j}} \sigma_j = ({shown})$",
            rf"$H = -\sum_{{i=1}}^{{n}} p_i \ln p_i = {entropy:.3f}$",
            rf"$\mathrm{{erank}}\ (\text{{Effective Rank}}) = e^{{H}} = {effective_rank:.3f}$",
            rf"$\mathrm{{risk}} = \frac{{\mathrm{{erank}} - 1}}{{\min(n, d) - 1}}"
            rf" = \frac{{{effective_rank:.3f} - 1}}{{{max_rank} - 1}} = {risk:.3f}$",
        ]
    )
    blocks.append({"type": "formula", "title": _step(title), "lines": lines, "note": note})
    return blocks


# --------------------------------------------------------------------------- #
# consistency-based detection: sample → compare → aggregate
# --------------------------------------------------------------------------- #
#
# The self-consistency scorers share one shape — sample N answers to the same
# prompt, compare them with the response, aggregate — but what gets compared
# and how it is aggregated differs per scorer. Each ``*_steps`` builder reads
# the scorer's own ``ScoreResult.raw`` (the numbers the backend really used)
# and is shared by the live workbench (``detection_viz``) and the preset replay
# (``presets_detection``), so one run renders the same steps in both modes.

_MAX_ROWS = 40   # table rows: NLI pairs, n-gram lookups, BERTScore matches
_MAX_TERMS = 6   # values listed inside one formula line before "⋯"


def _step_blocks(steps: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    """Title every block as「第 n 步 · name」, numbered in process order."""
    return [{**block, "title": tr("viz.step", n=number, title=tr(key))} for number, (key, block) in enumerate(steps, start=1)]


def _terms(values: list[float], digits: int = 2, sep: str = ", ") -> str:
    """The first ``_MAX_TERMS`` values joined for a formula line, with ⋯ if truncated."""
    shown = sep.join(f"{value:.{digits}f}" for value in values[:_MAX_TERMS])
    return f"{shown}{sep}\\cdots" if len(values) > _MAX_TERMS else shown


def _tex(text: str) -> str:
    """Escape a literal (a token string) for use inside LaTeX ``\\text{}``."""
    return str(text).replace("\\", r"\textbackslash{}").replace("{", r"\{").replace("}", r"\}").replace(
        "%", r"\%"
    ).replace("&", r"\&").replace("#", r"\#").replace("_", r"\_").replace("$", r"\$")


def _non_empty(samples: list[str]) -> list[str]:
    """Samples the response-level scorers keep: ``ignore_empty_samples=True`` drops blank ones."""
    return [str(sample) for sample in samples if str(sample).strip()]


def _sampling_step(response: str, samples: list[str], *, live: bool, note: str = "") -> tuple[str, dict[str, Any]]:
    """The response and its N sampled answers, before any comparison.

    ``matched=None`` keeps every card neutral: no consistency verdict exists at
    this point, the comparison steps below add theirs.
    """
    items: list[dict[str, Any]] = []
    if response:
        items.append({"label": tr("viz.cons.main_answer"), "text": response, "matched": None})
    items.extend(
        {"label": _sample_label(index), "text": str(sample), "matched": None}
        for index, sample in enumerate(samples)
    )
    return "viz.cons.step_sample", {
        "type": "sample-badges",
        "items": items,
        "note": note or tr("viz.cons.note_sample_live" if live else "viz.cons.note_sample_preset", n=len(samples)),
    }


def _formula_step(key: str, lines: list[str], note: str) -> tuple[str, dict[str, Any]]:
    return key, {"type": "formula", "lines": lines, "note": note}


def exact_match_steps(
    *, response: str, samples: list[str], raw: dict[str, Any], risk: float, live: bool
) -> list[dict[str, Any]]:
    """精准匹配率：多次采样 → 归一化后逐条比对 → 匹配率换算风险（``ExactMatchConsistencyScorer``）。

    ``raw`` 是 scorer 的 ``ScoreResult.raw``：``matches`` 是它与每条采样比对的真实结果，
    ``prepared_*`` 是归一化（或严格模式下仅去首尾空白）之后实际参与比较的字符串。
    """
    raw = raw or {}
    matches = [bool(value) for value in (raw.get("matches") or [])]
    prepared = [str(value) for value in (raw.get("prepared_samples") or [])]
    normalized = bool(raw.get("normalized", True))
    total = len(matches)
    matched = sum(matches)
    score = matched / total if total else 0.0

    items = []
    for index in range(min(total, len(samples))):
        text = prepared[index] if index < len(prepared) else str(samples[index]).strip()
        items.append(
            {
                "label": _sample_label(index),
                "text": str(samples[index]),
                "matched": matches[index],
                "note": tr("viz.cons.exact.prepared" if normalized else "viz.cons.exact.stripped", text=text),
            }
        )
    reference = str(raw.get("prepared_response") or response)
    if not normalized:
        reference = reference.strip()
    compare_note = tr(
        "viz.cons.exact.note_compare" if normalized else "viz.cons.exact.note_compare_strict", text=reference
    )
    lines = [
        tr("viz.cons.exact.line_emr", matched=matched, total=total, score=f"{score:.3f}"),
        tr("viz.cons.exact.line_risk", score=f"{score:.3f}", risk=f"{risk:.3f}"),
    ]
    return _step_blocks(
        [
            _sampling_step(response, samples, live=live),
            ("viz.cons.exact.step_compare", {"type": "sample-badges", "items": items, "note": compare_note}),
            _formula_step(
                "viz.cons.exact.step_risk", lines, tr("viz.cons.exact.note_risk", matched=matched, total=total)
            ),
        ]
    )


def cosine_steps(
    *, response: str, samples: list[str], raw: dict[str, Any], risk: float, live: bool, embedding_model: str = ""
) -> list[dict[str, Any]]:
    """余弦相似度：多次采样 → 整句编码并计算余弦 → 取平均换算风险（``ResponseCosineConsistencyScorer``）。

    每条回答整句编码为一个向量，不做句子对齐；原始余弦与归一化后的值都来自 scorer 的 ``raw``。
    """
    raw = raw or {}
    cosines = [float(value) for value in (raw.get("cosine_similarities") or [])]
    normalized = [float(value) for value in (raw.get("normalized_similarities") or [])]
    normalize = bool(raw.get("normalize", True))
    compared = _non_empty(samples)
    count = min(len(cosines), len(compared))
    values = [
        normalized[index] if index < len(normalized) else min(1.0, max(0.0, cosines[index])) for index in range(count)
    ]
    rows = [
        [
            _sample_label(index),
            compared[index],
            f"{cosines[index]:+.3f}",
            f"{values[index]:.3f}",
        ]
        for index in range(count)
    ]
    mean_value = sum(values) / len(values) if values else 0.0
    lines = [
        tr(
            "viz.cons.cosine.line_score",
            terms=_terms(values, 3, sep=" + "),
            n=len(values),
            score=f"{mean_value:.3f}",
        ),
        tr("viz.cons.cosine.line_risk", score=f"{mean_value:.3f}", risk=f"{risk:.3f}"),
    ]
    return _step_blocks(
        [
            _sampling_step(response, samples, live=live),
            (
                "viz.cons.cosine.step_encode",
                {
                    "type": "logit-table",
                    "columns": [
                        tr("viz.col.sample"),
                        tr("viz.col.answer"),
                        tr("viz.cons.cosine.col_cosine"),
                        tr("viz.cons.cosine.col_normalized" if normalize else "viz.cons.cosine.col_clamped"),
                    ],
                    "rows": rows,
                    "note": tr(
                        "viz.cons.cosine.note_live" if live else "viz.cons.cosine.note_preset",
                        model=embedding_model or tr("viz.cons.unknown_model"),
                    ),
                },
            ),
            _formula_step(
                "viz.cons.cosine.step_risk", lines, tr("viz.cons.cosine.note_risk", n=len(values))
            ),
        ]
    )


def _candidate_label(index: int, include_response: bool) -> str:
    """Candidate 0 is the response itself when it takes part in the clustering."""
    if include_response:
        return tr("viz.cons.main_answer") if index == 0 else _sample_label(index - 1)
    return _sample_label(index)


def _relation(label: str, probabilities: dict[str, Any] | None) -> str:
    """An NLI direction as「矛盾 95.0%」: the arg-max class and its probability."""
    name = tr(f"viz.cons.relation.{label}") if label in {"entailment", "contradiction", "neutral"} else label
    if probabilities and label in probabilities:
        return tr("viz.cons.relation", label=name, value=_pct(float(probabilities[label])))
    return name


def semantic_entropy_steps(
    *, response: str, samples: list[str], raw: dict[str, Any], risk: float, live: bool, nli_model: str = ""
) -> list[dict[str, Any]]:
    """语义熵：多次采样 → 两两双向 NLI → 贪心聚类 → 计算熵与风险（``ResponseSemanticEntropyScorer``）。

    ``pair_labels`` 是 scorer 对每一对候选做双向 NLI 的真实输出，``equivalent`` 是它按当前
    等价规则给出的判定；``cluster_ids`` 是贪心聚类的结果，候选 0 是主回答（计入聚类时）。
    """
    raw = raw or {}
    include = bool(raw.get("include_response", True))
    candidates = ([response] if include else []) + _non_empty(samples)
    clusters = list(raw.get("clusters") or [])
    if not clusters:
        return _step_blocks([_sampling_step(response, samples, live=live)])
    probabilities = [float(value) for value in (raw.get("cluster_probabilities") or [])]
    cluster_ids = [int(value) for value in (raw.get("cluster_ids") or [])]
    pairs = list(raw.get("pair_labels") or [])
    equivalence = str(raw.get("equivalence") or "official")
    log = "ln" if raw.get("base") == "nats" else "log₂"
    unit = tr("viz.cons.semantic.unit_nats" if log == "ln" else "viz.cons.semantic.unit_bits")
    latex_log = r"\ln" if log == "ln" else r"\log_2"
    entropy = _num(raw.get("semantic_entropy"))
    total = int(raw.get("num_candidates") or len(candidates))

    pair_rows = []
    for pair in pairs[:_MAX_ROWS]:
        pair_rows.append(
            [
                _candidate_label(int(pair.get("left") or 0), include),
                _candidate_label(int(pair.get("right") or 0), include),
                _relation(str(pair.get("forward") or ""), pair.get("forward_probabilities")),
                _relation(str(pair.get("backward") or ""), pair.get("backward_probabilities")),
                tr(
                    "viz.cons.semantic.equivalent" if pair.get("equivalent") else "viz.cons.semantic.not_equivalent"
                ),
            ]
        )
    rule = {
        "official": tr("viz.cons.semantic.rule_official"),
        "strict": tr("viz.cons.semantic.rule_strict"),
        "threshold": tr("viz.cons.semantic.rule_threshold"),
    }.get(equivalence, tr("viz.cons.semantic.rule_official"))
    pair_note = tr(
        "viz.cons.semantic.note_pairs_live" if live else "viz.cons.semantic.note_pairs_preset",
        model=nli_model or tr("viz.cons.unknown_model"),
    ) + tr("viz.cons.semantic.note_rule", rule=rule)
    if len(pairs) > _MAX_ROWS:
        pair_note += tr("viz.cons.truncated", shown=_MAX_ROWS, total=len(pairs))

    cluster_items = []
    label_sep = tr("viz.cons.label_sep")
    for index, cluster in enumerate(clusters):
        members = [str(member) for member in cluster]
        if len(cluster_ids) == len(candidates):
            members = [
                f"{_candidate_label(position, include)}{label_sep}{candidates[position]}"
                for position, cluster_id in enumerate(cluster_ids)
                if cluster_id == index
            ]
        cluster_items.append(
            {
                "label": tr("viz.cluster", n=index + 1),
                "probability": _num(probabilities[index], 4) if index < len(probabilities) else 0.0,
                "members": members,
            }
        )

    terms = " + ".join(rf"{value:.3f} \times {latex_log}({value:.3f})" for value in probabilities[:_MAX_TERMS])
    if len(probabilities) > _MAX_TERMS:
        terms += r" + \cdots"
    lines = [
        tr("viz.cons.semantic.line_entropy", log=latex_log, terms=terms, entropy=f"{entropy:.3f}", unit=unit),
        tr("viz.cons.semantic.line_risk", log=latex_log, entropy=f"{entropy:.3f}", n=total, risk=f"{risk:.3f}"),
    ]
    sample_note = tr(
        "viz.cons.note_sample_live" if live else "viz.cons.note_sample_preset", n=len(samples)
    ) + tr("viz.cons.semantic.note_candidates", n=len(samples), m=total)
    steps: list[tuple[str, dict[str, Any]]] = [_sampling_step(response, samples, live=live, note=sample_note)]
    if pairs:
        # no pair labels in raw (an older payload): skip the table rather than show an empty one
        steps.append(
            (
                "viz.cons.semantic.step_pairs",
                {
                    "type": "logit-table",
                    "columns": [
                        tr("viz.cons.semantic.col_left"),
                        tr("viz.cons.semantic.col_right"),
                        tr("viz.cons.semantic.col_forward"),
                        tr("viz.cons.semantic.col_backward"),
                        tr("viz.cons.semantic.col_equivalent"),
                    ],
                    "rows": pair_rows,
                    "note": pair_note,
                },
            )
        )
    steps.append(
        (
            "viz.cons.semantic.step_cluster",
            {
                "type": "cluster-view",
                "clusters": cluster_items,
                "note": tr("viz.cons.semantic.note_cluster", m=total),
            },
        )
    )
    steps.append(
        _formula_step("viz.cons.semantic.step_risk", lines, tr("viz.cons.semantic.note_risk", n=total, log=log))
    )
    return _step_blocks(steps)


def _sentence_details(inter: dict[str, Any]) -> list[dict[str, Any]]:
    return list(inter.get("sentence_details") or [])


def _split_step(
    response: str, sentences: list[str], *, key: str, note: str = "", parts: list[dict[str, Any]] | None = None
) -> tuple[str, dict[str, Any]]:
    """The response split into the units the sentence-level scorers score."""
    block: dict[str, Any] = {
        "type": "fact-split",
        "source": response,
        "facts": sentences,
        "count_label": tr("viz.cons.split.count", n=len(sentences)),
        "note": note or tr("viz.cons.split.note"),
    }
    if parts:
        block["parts"] = parts
    return key, block


def _mean_step(
    key: str, line_key: str, *, sentence_lines: list[str], risks: list[float], risk: float, note: str
) -> tuple[str, dict[str, Any]]:
    """The per-sentence lines, then the mean over sentences that every sentence scorer ends with."""
    lines = list(sentence_lines[:_MAX_TERMS])
    if len(risks) > _MAX_TERMS:
        lines.append(tr("viz.cons.more_sentences", n=len(risks) - _MAX_TERMS))
    # three decimals: a term rounded to 0.72 must not sit next to a result of 0.717
    lines.append(tr(line_key, terms=_terms(risks, digits=3), n=len(risks), risk=f"{risk:.3f}"))
    return _formula_step(key, lines, note)


def selfcheck_ngram_steps(
    *, response: str, samples: list[str], details: list[dict[str, Any]], risk: float, live: bool
) -> list[dict[str, Any]]:
    """SelfCheck-Ngram：采样 → 切句 → 统计 n-gram 频次 → 逐句平均负对数概率 → 汇总（``SelfCheckNgramScorer``）。

    n-gram 模型在主回答与全部采样上统计；每句的分数是它每个 n-gram 负对数概率的平均值，
    ``raw["token_details"]`` 是逐个 n-gram 的真实查表结果。最后一步按模式给出风险：实时模型
    用工具包的映射 risk = 1 − exp(−平均负对数概率)；预设回放的 ``demo_kl`` 是教学用的
    KL(主回答 ‖ 采样) 映射——负对数概率的绝对大小主要反映语料本身，区分不了两个教学场景。
    """
    details = [item for item in details if isinstance(item, dict)]
    if not details:
        return _step_blocks([_sampling_step(response, samples, live=live)])
    sentences = [str(item.get("sentence") or "") for item in details]
    raws = [item.get("raw") or {} for item in details]
    n = int(raws[0].get("n") or 1)

    lookups = [(index, token) for index, raw in enumerate(raws) for token in raw.get("token_details") or []]
    lookup_rows = []
    for index, token in lookups[:_MAX_ROWS]:
        count = int(token.get("count") or 0)
        lookup_rows.append(
            [
                tr("viz.sentence", n=index + 1),
                str(token.get("ngram") or ""),
                tr("viz.cons.ngram.unseen") if count == 0 else str(count),
                f"{float(token.get('probability') or 0.0):.2%}",
                f"{float(token.get('neg_logprob') or 0.0):.3f}",
            ]
        )

    sentence_rows = []
    nll_risks = []
    nll_lines = []
    for index, raw in enumerate(raws):
        average = float(raw.get("avg_neg_logprob") or 0.0)
        nll_risk = min(1.0, max(0.0, 1.0 - math.exp(-average)))
        nll_risks.append(nll_risk)
        sentence_rows.append(
            [
                tr("viz.sentence", n=index + 1),
                str(raw.get("num_ngrams") or 0),
                str(raw.get("unseen_ngrams") or 0),
                f"{average:.3f}",
                f"{float(raw.get('max_neg_logprob') or 0.0):.3f}",
                f"{nll_risk:.3f}",
            ]
        )
        nll_lines.append(
            tr("viz.cons.ngram.line_nll", n=index + 1, value=f"{average:.3f}", risk=f"{nll_risk:.3f}")
        )

    steps: list[tuple[str, dict[str, Any]]] = [
        _sampling_step(response, samples, live=live),
        _split_step(response, sentences, key="viz.cons.split.step"),
    ]
    if lookup_rows:
        corpus = raws[0].get("corpus") or {}
        note = tr(
            "viz.cons.ngram.note_count",
            n=len(samples),
            ngram=n,
            total=corpus.get("total_ngrams", "—"),
            vocab=corpus.get("vocabulary_size", "—"),
        )
        if len(lookups) > _MAX_ROWS:
            note += tr("viz.cons.truncated", shown=_MAX_ROWS, total=len(lookups))
        steps.append(
            (
                "viz.cons.ngram.step_count",
                {
                    "type": "logit-table",
                    "columns": [
                        tr("viz.col.sentence"),
                        tr("viz.cons.ngram.col_ngram"),
                        tr("viz.cons.ngram.col_count"),
                        tr("viz.col.prob"),
                        tr("viz.cons.ngram.col_nll"),
                    ],
                    "rows": lookup_rows,
                    "note": note,
                },
            )
        )
    steps.append(
        (
            "viz.cons.ngram.step_score",
            {
                "type": "logit-table",
                "columns": [
                    tr("viz.col.sentence"),
                    tr("viz.cons.ngram.col_num"),
                    tr("viz.cons.ngram.col_unseen"),
                    tr("viz.cons.ngram.col_avg_nll"),
                    tr("viz.cons.ngram.col_max_nll"),
                    tr("viz.cons.ngram.col_nll_risk"),
                ],
                "rows": sentence_rows,
                "note": tr("viz.cons.ngram.note_score", ngram=n),
            },
        )
    )
    # Preset replay pins its teaching risks to the KL mapping (``demo_kl``); the live workbench reports the toolkit's NLL mapping.
    if not live and all(isinstance(raw.get("demo_kl"), (int, float)) for raw in raws):
        kls = [float(raw["demo_kl"]) for raw in raws]
        headline = [min(1.0, max(0.0, 1.0 - math.exp(-kl))) for kl in kls]
        sentence_lines = [
            tr("viz.cons.ngram.line_kl", n=index + 1, value=f"{kl:.3f}", risk=f"{value:.3f}")
            for index, (kl, value) in enumerate(zip(kls, headline, strict=True))
        ]
        note = tr("viz.cons.ngram.note_preset")
    else:
        headline, sentence_lines, note = nll_risks, nll_lines, tr("viz.cons.ngram.note_live")
    steps.append(
        _mean_step(
            "viz.cons.ngram.step_risk",
            "viz.cons.ngram.line_risk",
            sentence_lines=sentence_lines,
            risks=headline,
            risk=risk,
            note=note,
        )
    )
    return _step_blocks(steps)


def selfcheck_nli_steps(
    *, response: str, samples: list[str], details: list[dict[str, Any]], risk: float, live: bool, nli_model: str = ""
) -> list[dict[str, Any]]:
    """SelfCheck-NLI：采样 → 切句 → 每句与各采样做 NLI → 句内取平均矛盾概率、句间取平均（``SelfCheckNLIScorer``）。

    ``comparisons`` 是 scorer 对每句 × 每条采样的真实 NLI 输出；输入顺序（前提 / 假设）与句内
    聚合方式（mean / max）取自 ``raw``，公式行按它们写。
    """
    details = [item for item in details if isinstance(item, dict)]
    if not details:
        return _step_blocks([_sampling_step(response, samples, live=live)])
    sentences = [str(item.get("sentence") or "") for item in details]
    units = []
    sentence_lines = []
    risks = []
    aggregation = "mean"
    premise = "sentence"
    for index, item in enumerate(details):
        raw = item.get("raw") or {}
        comparisons = list(raw.get("comparisons") or [])
        contradictions = [float(row.get("contradiction") or 0.0) for row in comparisons]
        entailments = [float(row.get("entailment") or 0.0) for row in comparisons]
        aggregation = str(raw.get("aggregation") or aggregation)
        premise = str(raw.get("premise") or premise)
        sentence_risk = _num(item.get("risk"), 3)
        risks.append(sentence_risk)
        sentence_lines.append(
            tr(
                "viz.cons.nli.line_sentence",
                n=index + 1,
                fn=rf"\mathrm{{{aggregation}}}" if aggregation.isalpha() else r"\mathrm{mean}",
                terms=_terms(contradictions, digits=3),
                value=f"{sentence_risk:.3f}",
            )
        )
        units.append(
            {
                "text": sentences[index],
                "risk": _num(item.get("risk"), 4),
                "mean_entailment": _num(sum(entailments) / len(entailments)) if entailments else 0.0,
                "mean_contradiction": _num(raw.get("mean_contradiction"), 4),
                "comparisons": [
                    {
                        "sample_index": int(row.get("sample_index") or 0),
                        "entailment": _num(row.get("entailment"), 4),
                        "contradiction": _num(row.get("contradiction"), 4),
                        "neutral": _num(row.get("neutral"), 4),
                    }
                    for row in comparisons
                ],
            }
        )
    note = tr(
        "viz.cons.nli.note_live" if live else "viz.cons.nli.note_preset",
        model=nli_model or tr("viz.cons.unknown_model"),
    ) + tr("viz.cons.nli.order_sentence" if premise == "sentence" else "viz.cons.nli.order_sample")
    return _step_blocks(
        [
            _sampling_step(response, samples, live=live),
            _split_step(response, sentences, key="viz.cons.split.step"),
            ("viz.cons.nli.step_compare", {"type": "unit-cards", "units": units, "note": note}),
            _mean_step(
                "viz.cons.nli.step_risk",
                "viz.cons.nli.line_risk",
                sentence_lines=sentence_lines,
                risks=risks,
                risk=risk,
                note=tr("viz.cons.nli.note_risk"),
            ),
        ]
    )


def bertscore_steps(
    *,
    response: str,
    samples: list[str],
    details: list[dict[str, Any]],
    risk: float,
    live: bool,
    model: str = "",
    rescale_with_baseline: bool | None = None,
) -> list[dict[str, Any]]:
    """SelfCheck-BERTScore：采样 → 主回答与各采样都切句 → 每句对每个采样取最佳匹配句的 F1 → 取平均（``SelfCheckBERTScoreScorer``）。

    ``matches`` 记录了每句在每个采样里匹配到的句子与其 F1；每句的支持度是各采样最大 F1 的平均。
    """
    details = [item for item in details if isinstance(item, dict)]
    if not details:
        return _step_blocks([_sampling_step(response, samples, live=live)])
    sentences = [str(item.get("sentence") or "") for item in details]
    sample_sentences = (details[0].get("raw") or {}).get("sample_sentences")
    if not isinstance(sample_sentences, list):
        sample_sentences = [split_sentences(str(sample)) for sample in samples]

    split_rows = []
    for index in range(len(samples)):
        parts = [str(sentence) for sentence in (sample_sentences[index] if index < len(sample_sentences) else [])]
        split_rows.append(
            [
                _sample_label(index),
                tr("viz.cons.list_sep").join(
                    f"{number}. {sentence}" for number, sentence in enumerate(parts, start=1)
                )
                or tr("viz.cons.bert.no_sentence"),
            ]
        )

    match_rows = []
    sentence_lines = []
    risks = []
    for s_index, item in enumerate(details):
        raw = item.get("raw") or {}
        matches = {int(match.get("sample_index") or 0): match for match in raw.get("matches") or []}
        best: list[float] = []
        for sample_index in range(len(samples)):
            match = matches.get(sample_index) or {}
            has_f1 = match.get("bertscore_f1") is not None
            f1 = min(1.0, max(0.0, float(match.get("bertscore_f1")))) if has_f1 else 0.0
            best.append(f1)
            if len(match_rows) < _MAX_ROWS:
                match_rows.append(
                    [
                        tr("viz.sentence_label", n=s_index + 1, text=sentences[s_index][:28]),
                        _sample_label(sample_index),
                        str(match.get("matched_sentence")) if match.get("matched_sentence") else tr("viz.cons.bert.no_sentence"),
                        f"{f1:.3f}" if has_f1 else "—",
                    ]
                )
        support = sum(best) / len(best) if best else 0.0
        sentence_risk = _num(item.get("risk"), 3)
        risks.append(sentence_risk)
        sentence_lines.append(
            tr(
                "viz.cons.bert.line_sentence",
                n=s_index + 1,
                terms=_terms(best, 3),
                value=f"{support:.3f}",
                risk=f"{sentence_risk:.3f}",
            )
        )
    match_note = tr(
        "viz.cons.bert.note_live" if live else "viz.cons.bert.note_preset",
        model=model or tr("viz.cons.unknown_model"),
        rescale=tr("viz.cons.bert.rescaled") if rescale_with_baseline else "",
    )
    if len(details) * len(samples) > _MAX_ROWS:
        match_note += tr("viz.cons.truncated", shown=_MAX_ROWS, total=len(details) * len(samples))
    return _step_blocks(
        [
            _sampling_step(response, samples, live=live),
            _split_step(
                response,
                sentences,
                key="viz.cons.bert.step_split",
                note=tr("viz.cons.bert.note_split", n=len(samples)),
                parts=[
                    {
                        "type": "logit-table",
                        "title": tr("viz.cons.bert.sample_sentences"),
                        "columns": [tr("viz.col.sample"), tr("viz.cons.bert.col_sample_sentences")],
                        "rows": split_rows,
                    }
                ],
            ),
            (
                "viz.cons.bert.step_match",
                {
                    "type": "logit-table",
                    "columns": [
                        tr("viz.col.sentence"),
                        tr("viz.col.sample"),
                        tr("viz.cons.bert.col_matched"),
                        tr("viz.cons.bert.col_f1"),
                    ],
                    "rows": match_rows,
                    "note": match_note,
                },
            ),
            _mean_step(
                "viz.cons.bert.step_risk",
                "viz.cons.bert.line_risk",
                sentence_lines=sentence_lines,
                risks=risks,
                risk=risk,
                note=tr("viz.cons.bert.note_risk"),
            ),
        ]
    )


def _live_inputs(inter: dict[str, Any], payload: dict[str, Any]) -> tuple[str, list[str], float]:
    """The response, its sampled answers and the reported risk of a live detection payload."""
    return (
        str(payload.get("response") or ""),
        [str(sample) for sample in (inter.get("samples") or [])],
        _num((payload.get("final") or {}).get("risk")),
    )


def _exact_match_viz(inter: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    response, samples, risk = _live_inputs(inter, payload)
    return exact_match_steps(response=response, samples=samples, raw=inter.get("raw") or {}, risk=risk, live=True)


def _cosine_viz(inter: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    response, samples, risk = _live_inputs(inter, payload)
    return cosine_steps(
        response=response,
        samples=samples,
        raw=inter.get("raw") or {},
        risk=risk,
        live=True,
        embedding_model=str(inter.get("embedding_model") or ""),
    )


def _semantic_entropy_viz(inter: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    response, samples, risk = _live_inputs(inter, payload)
    return semantic_entropy_steps(
        response=response,
        samples=samples,
        raw=inter.get("raw") or {},
        risk=risk,
        live=True,
        nli_model=str(inter.get("nli_model") or ""),
    )


def _ngram_viz(inter: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    response, samples, risk = _live_inputs(inter, payload)
    return selfcheck_ngram_steps(
        response=response, samples=samples, details=_sentence_details(inter), risk=risk, live=True
    )


def _nli_viz(inter: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    response, samples, risk = _live_inputs(inter, payload)
    return selfcheck_nli_steps(
        response=response,
        samples=samples,
        details=_sentence_details(inter),
        risk=risk,
        live=True,
        nli_model=str(inter.get("nli_model") or ""),
    )


def _bertscore_viz(inter: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    response, samples, risk = _live_inputs(inter, payload)
    return bertscore_steps(
        response=response,
        samples=samples,
        details=_sentence_details(inter),
        risk=risk,
        live=True,
        model=str(inter.get("bertscore_model") or ""),
        rescale_with_baseline=bool(inter.get("rescale_with_baseline", True)),
    )


def p_true_steps(raw: dict[str, Any], score: float, risk: float) -> list[dict[str, Any]]:
    """P(True) 的检测过程，预设回放与实时模型共用：选择题提示词 → 读概率 → 换算风险。

    ``raw`` 是 ``PTrueScorer`` 的 ``ScoreResult.raw``；``normalize_ab=False``（官方估计量）时
    表格里的概率就是 True / False 两侧各自词元的概率。展示的词元是 scorer 实际采用的那一个：
    套用对话模板后模型续写的往往是不带空格的 ``A``，而不是官方提示词下的 ``" A"``。
    """
    raw = raw or {}
    blocks: list[dict[str, Any]] = []
    step = 0

    def _title(key: str) -> str:
        nonlocal step
        step += 1
        return tr("viz.ptrue.step", n=step, title=tr(key))

    if raw.get("prompt"):
        blocks.append(
            {
                "type": "prompt-view",
                "title": _title("viz.ptrue.prompt"),
                "text": str(raw["prompt"]),
                "note": tr("viz.ptrue.prompt_note"),
            }
        )
    score = _num(score)
    details = raw.get("token_details") or {}
    logprobs = raw.get("logprobs") or {}

    def _picked(tokens: tuple[str, ...]) -> str:
        # 与 PTrueScorer 相同的取法：同一侧的几种写法里取 logprob 最大的词元
        available = [token for token in tokens if isinstance(logprobs.get(token), (int, float))]
        return max(available, key=lambda token: float(logprobs[token])) if available else tokens[0]

    true_token = _picked((" A", "A", " True", "True"))
    false_token = _picked((" B", "B", " False", "False"))
    if details:
        true_logprob = _num(details.get("true_logprob"))
        false_logprob = _num(details.get("false_logprob"))
        blocks.extend(
            [
                {
                    "type": "logit-table",
                    "title": _title("viz.ptrue.table"),
                    "columns": [tr("viz.col.choice"), tr("viz.col.logp"), tr("viz.col.prob")],
                    "rows": [
                        [tr("viz.ptrue.choice", option="A) True", token=true_token),
                         f"{true_logprob:.3f}", _pct(details.get("true_probability"))],
                        [tr("viz.ptrue.choice", option="B) False", token=false_token),
                         f"{false_logprob:.3f}", _pct(details.get("false_probability"))],
                    ],
                    "note": tr("viz.ptrue.table_note"),
                },
                {
                    "type": "formula",
                    "title": _title("viz.ptrue.result_title"),
                    "lines": [
                        rf"$P(\mathrm{{True}}) = \exp\big(\log p(\text{{“{_tex(true_token)}”}})\big) = \exp({true_logprob:.3f}) = {score:.3f}$",
                        rf"$\mathrm{{risk}} = 1 - P(\mathrm{{True}}) = 1 - {score:.3f} = {_num(risk):.3f}$",
                    ],
                    "note": tr("viz.ptrue.note"),
                },
            ]
        )
    else:
        # 没有词元概率时的文字判定兜底：模型真的回答了“对/错”，取值只有 0 和 1
        blocks.append(
            {
                "type": "logit-table",
                "title": _title("viz.ptrue.verdict_title"),
                "columns": [tr("viz.col.metric"), tr("viz.col.value")],
                "rows": [
                    [tr("viz.ptrue.method"), str(raw.get("method") or "")],
                    [tr("viz.ptrue.judge"), str(raw.get("judge_response") or "")],
                    [tr("viz.ptrue.value"), f"{score:.3f}"],
                ],
                "note": tr("viz.ptrue.verdict_note"),
            }
        )
    return blocks


def _p_true_viz(inter: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    final = payload.get("final") or {}
    return p_true_steps(inter.get("raw") or {}, _num(final.get("score")), _num(final.get("risk")))


def factscore_rows(assessment: Any) -> list[dict[str, Any]]:
    """One row per atomic fact of a FActScore assessment.

    The NLI probabilities are those of the evidence that decided the verdict
    (the strongest relation, which is the verifier's own rule), so they come
    from one distribution and add up to one; an ``unknown`` verdict has no
    deciding evidence and only reports the strongest entailment and
    contradiction seen. ``candidates`` is the ranked retrieval list, so the
    retrieval step can be shown before the verification.
    """
    rows: list[dict[str, Any]] = []
    for index, claim in enumerate(assessment.claims):
        evidence = claim.evidence[0] if claim.evidence else None
        comparisons = claim.metadata.get("comparisons") or []
        decisive_key = {"supported": "entailment", "contradicted": "contradiction"}.get(claim.label)
        decisive = (
            max(comparisons, key=lambda row: float(row.get(decisive_key, 0.0))) if decisive_key and comparisons else None
        )
        if decisive is None:
            decisive = {
                "entailment": max((float(row.get("entailment", 0.0)) for row in comparisons), default=0.0),
                "contradiction": max((float(row.get("contradiction", 0.0)) for row in comparisons), default=0.0),
            }
        rows.append(
            {
                "index": index + 1,
                "claim": claim.claim,
                "label": claim.label,
                "score": round(float(claim.score or 0.0), 4),
                "evidence_title": evidence.title if evidence else "",
                "evidence_snippet": evidence.snippet if evidence else "",
                "entailment": round(float(decisive.get("entailment", 0.0)), 4),
                "contradiction": round(float(decisive.get("contradiction", 0.0)), 4),
                "neutral": round(float(decisive["neutral"]), 4) if "neutral" in decisive else None,
                "compared": len(comparisons),
                "candidates": [
                    {
                        "title": str(item.get("title") or ""),
                        "snippet": str(item.get("snippet") or ""),
                        "similarity": _num(item.get("retrieval_score"), 4),
                    }
                    for item in claim.metadata.get("candidates") or []
                ],
            }
        )
    return rows


def factscore_steps(prefix: str, *, response: str, rows: list[dict[str, Any]], score: float, risk: float,
                    k: int = 5) -> list[dict[str, Any]]:
    """The FActScore process as four blocks: split, retrieve, verify, then the score.

    Shared by the preset replay (``preset.det.factscore``) and the live
    workbench (``viz.factscore``); the prefix picks the wording, so the live
    panel can say that it splits sentences instead of calling a decomposer.
    ``k`` is the scorer's evidence per claim.
    """
    total = len(rows)
    supported = sum(row.get("label") == "supported" for row in rows)
    retrievals = [
        {
            "index": row.get("index", index + 1),
            "fact": row["claim"],
            "candidates": row.get("candidates") or [],
        }
        for index, row in enumerate(rows)
    ]
    labels = {label: tr(f"preset.claim.{label}") for label in ("supported", "contradicted", "unknown")}
    return [
        {
            "type": "fact-split",
            "title": tr(f"{prefix}.step_split"),
            "source": response,
            "facts": [row["claim"] for row in rows],
            "count_label": tr(f"{prefix}.count", n=total),
            "note": tr(f"{prefix}.note_split"),
        },
        {
            "type": "retrieval-list",
            "title": tr(f"{prefix}.step_retrieve"),
            "items": retrievals,
            "note": tr(f"{prefix}.note_retrieve", k=k),
        },
        {
            "type": "claim-table",
            "title": tr(f"{prefix}.step_verify"),
            "rows": rows,
            "labels": labels,
            "unit": tr(f"{prefix}.unit"),
            "note": tr(f"{prefix}.note_verify"),
        },
        {
            "type": "formula",
            "title": tr(f"{prefix}.step_score"),
            "unnumbered": True,
            "lines": [
                tr(f"{prefix}.line_score", supported=supported, total=total, value=_latex_pct(score)),
                tr("viz.formula.factscore_risk", score=f"{score:.3f}", risk=f"{risk:.3f}"),
            ],
            "note": tr(f"{prefix}.note_score", supported=supported, total=total),
        },
    ]


def _latex_pct(value: float) -> str:
    return _pct(value).replace("%", "\\%")


def _factscore_viz(inter: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    claims = list(inter.get("claims") or [])
    if not claims:
        return []
    final = payload.get("final") or {}
    return factscore_steps(
        "viz.factscore",
        response=str(inter.get("response") or ""),
        rows=claims,
        score=_num(final.get("score")),
        risk=_num(final.get("risk")),
        k=int(inter.get("evidence_per_claim") or 5),
    )


def cove_detector_steps(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """CoVe 检测器的检测过程，预设回放与实时模型共用：出题（第 1 步）→ 逐题独立作答（第 2 步）→ 与草稿比对（第 3 步）。

    ``raw`` 是 ``CoVeScorer`` 的 ``ScoreResult.raw``。检测器拿已有回答当草稿：基线回答由
    工作台的对话生成，不在这里；依据核查结果修订回答是缓解侧 CoVe 的事，检测器不改写回答。
    """
    raw = raw or {}
    comparisons = list(raw.get("comparisons") or [])
    blocks: list[dict[str, Any]] = []
    if raw.get("question_prompt"):
        plan: dict[str, Any] = {
            "type": "prompt-view",
            "title": tr("viz.cove_detector.step_plan"),
            "text": str(raw["question_prompt"]),
        }
        written = str(raw.get("generated_questions") or "").strip()
        if written:
            plan["parts"] = [
                {"type": "prompt-view", "title": tr("viz.cove_detector.plan_output"), "text": written}
            ]
        if comparisons:
            plan["note"] = tr("viz.cove_detector.note_plan", n=len(comparisons))
        blocks.append(plan)
    if comparisons:
        answers: list[dict[str, Any]] = []
        verdicts: list[dict[str, Any]] = []
        for row in comparisons:
            answer = {
                "question": str(row.get("question") or ""),
                "answer": str(row.get("verification_answer") or ""),
            }
            answers.append(answer)
            verdict = dict(answer)
            # 只有 NLI 验证器给出矛盾概率；词法回退时不能拿 0 冒充「NLI 矛盾」
            if row.get("contradiction") is not None:
                verdict["contradiction"] = _num(row["contradiction"], 4)
            verdict["conflict"] = bool(row.get("conflict"))
            verdicts.append(verdict)
        lexical = raw.get("verifier") == "lexical_overlap"
        blocks.append(
            {
                "type": "qa-chain",
                "title": tr("viz.cove_detector.step_execute"),
                "questions": answers,
                "note": tr("viz.cove_detector.note_execute"),
            }
        )
        blocks.append(
            {
                "type": "qa-chain",
                "title": tr("viz.cove_detector.step_compare"),
                "questions": verdicts,
                "note": tr("viz.cove_detector.note_lexical" if lexical else "viz.cove_detector.note_nli"),
            }
        )
    return blocks


def _cove_detector_viz(inter: dict[str, Any]) -> list[dict[str, Any]]:
    return cove_detector_steps(inter.get("raw") or {})


def _llm_judge_viz(inter: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    """LLM 评审：给评审模型的提示词、评审原话，以及按评分方式解读后的判定。"""
    raw = inter.get("raw") or {}
    blocks: list[dict[str, Any]] = []
    if raw.get("prompt"):
        blocks.append(
            {
                "type": "prompt-view",
                "title": tr("viz.judge.prompt"),
                "text": str(raw["prompt"]),
                "note": tr("viz.judge.prompt_note"),
            }
        )
    parsed = raw.get("parsed") if isinstance(raw.get("parsed"), dict) else {}
    details = raw.get("risk_details") if isinstance(raw.get("risk_details"), dict) else {}
    mode = str(raw.get("mode") or "binary")
    if mode == "continuous":
        verdict = f"{_num(details.get('value'), 1)} / 100"
        confidence = "—"
    elif mode == "likert":
        verdict = f"{_num(details.get('value'), 1)} / 5"
        confidence = "—"
    else:
        verdict = tr(f"viz.judge.verdict.{details.get('verdict') or parsed.get('verdict') or 'unknown'}")
        confidence = _pct(_num(details.get("confidence"), 4))
    rows = [
        [tr("viz.judge.model"), str(raw.get("judge") or "—")],
        [tr("viz.judge.mode"), tr(f"viz.judge.mode.{mode}")],
        [tr("viz.judge.verdict"), verdict],
        [tr("viz.judge.confidence"), confidence],
        [tr("viz.judge.risk"), f"{_num((payload.get('final') or {}).get('risk'), 3):.3f}"],
    ]
    blocks.append(
        {
            "type": "logit-table",
            "title": tr("viz.judge.table"),
            "columns": [tr("viz.col.metric"), tr("viz.col.value")],
            "rows": rows,
            "note": tr("viz.judge.note"),
        }
    )
    if raw.get("judge_response"):
        blocks.append(
            {
                "type": "prompt-view",
                "title": tr("viz.judge.raw"),
                "text": str(raw["judge_response"]),
            }
        )
    return blocks


def detection_viz(method: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Build preset-style viz blocks for a live detection payload."""
    inter = payload.get("intermediates") or {}
    if method in {"mtp", "lntp"}:
        return _token_probability_viz(method, inter, payload)
    if method == "token_entropy":
        return _token_entropy_viz(inter, payload)
    if method in {"eigenscore", "effective_rank"}:
        return _spectrum_viz(method, inter, payload)
    if method == "exact_match":
        return _exact_match_viz(inter, payload)
    if method == "response_cosine":
        return _cosine_viz(inter, payload)
    if method == "semantic_entropy":
        return _semantic_entropy_viz(inter, payload)
    if method == "selfcheck_ngram":
        return _ngram_viz(inter, payload)
    if method == "selfcheck_nli":
        return _nli_viz(inter, payload)
    if method == "bertscore":
        return _bertscore_viz(inter, payload)
    if method == "p_true":
        return _p_true_viz(inter, payload)
    if method == "factscore":
        return _factscore_viz(inter, payload)
    if method == "cove_detector":
        return _cove_detector_viz(inter)
    if method == "llm_judge":
        return _llm_judge_viz(inter, payload)
    return []


# --------------------------------------------------------------------------- #
# mitigation
# --------------------------------------------------------------------------- #
def mit_step(number: int, key: str, block: dict[str, Any]) -> dict[str, Any]:
    """Title one mitigation block as an explicit numbered step.

    The step list of every method mirrors its backend ``run()``; preset replay
    (``presets_mitigation``) uses the same ``viz.<method>.sN`` names so both
    modes show the same process.
    """
    block["title"] = tr("viz.step", n=number, title=tr(key))
    return block


def text_view(text: Any) -> dict[str, Any]:
    return {"type": "text-view", "text": str(text or "")}


def kv_table(rows: list[list[Any]]) -> dict[str, Any]:
    return {"type": "logit-table", "columns": [tr("viz.col.metric"), tr("viz.col.value")], "rows": rows}


def _pick(text: Any, probability: Any) -> str:
    """「词元 (概率)」；旧版 trace 没有概率时只给词元。"""
    if probability is None:
        return str(text or "")
    return f"{text} ({_pct(_num(probability))})"


def _cove_viz(method: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    trace = data.get("trace") or {}
    answers = list(trace.get("answers") or [])
    questions = list(trace.get("questions") or [])
    verify = [
        {"question": str(item.get("question") or ""), "answer": str(item.get("answer") or "")}
        for item in answers
    ] or [{"question": str(question), "answer": ""} for question in questions]
    # 产物带 cost 时给出真实调用次数（基线 + 规划 + 逐题作答 + 修订），否则只说明这一步做了什么
    calls = (data.get("cost") or {}).get("calls")
    note = tr("viz.cove.n4_live", calls=int(calls)) if isinstance(calls, (int, float)) else tr("viz.cove.n4")
    return [
        mit_step(1, "viz.cove.s1", {**text_view(data.get("baseline")), "note": tr("viz.cove.n1")}),
        mit_step(2, "viz.cove.s2", {
            "type": "prompt-view",
            "text": str(trace.get("plan_raw") or ""),
            "note": tr("viz.cove.n2", n=len(questions)),
        }),
        mit_step(3, "viz.cove.s3", {
            "type": "qa-chain",
            "questions": verify,
            "note": tr("viz.cove.n3", n=len(verify)),
        }),
        mit_step(4, "viz.cove.s4", {**text_view(data.get("mitigated")), "note": note}),
    ]


def _iti_viz(method: str, data: dict[str, Any], grid: dict[str, Any] | None) -> list[dict[str, Any]]:
    trace = data.get("trace") or {}
    heads = list(trace.get("heads") or [])
    grid = grid or {}
    layers = int(grid.get("layers") or 0)
    num_heads = int(grid.get("heads") or 0)
    samples = int(grid.get("samples") or 0)
    # probe 产物里记录的拟合事实（拟合在参数卡里单独完成，这里只读产物）：样本数、折数、验证比例、方向、最佳准确率
    fit = grid.get("fit") or {}
    fit_rows = [[tr("viz.iti.k_samples"), str(samples) if samples else "—"]]
    if fit.get("val_size") is not None:
        fit_rows.append([tr("viz.iti.k_val_size"), str(fit["val_size"])])
    if fit.get("num_folds") is not None:
        fit_rows.append([tr("viz.iti.k_folds"), str(fit["num_folds"])])
    if fit.get("val_ratio") is not None:
        fit_rows.append([tr("viz.iti.k_val_ratio"), f"{float(fit['val_ratio']):g}"])
    if fit.get("direction"):
        direction = str(fit["direction"])
        fit_rows.append([
            tr("viz.iti.k_direction"),
            tr(f"viz.iti.direction.{direction}") if _has_text(f"viz.iti.direction.{direction}") else direction,
        ])
    if fit.get("best_accuracy") is not None:
        fit_rows.append([tr("viz.iti.k_best_accuracy"), _pct(float(fit["best_accuracy"]))])
    alpha = float(trace.get("alpha") or 0.0)
    blocks: list[dict[str, Any]] = [
        mit_step(1, "viz.iti.s1", {**kv_table(fit_rows), "note": tr("viz.iti.n1_live")}),
        mit_step(2, "viz.iti.s2", {
            **kv_table([[tr("viz.iti.k_grid"), f"{layers} × {num_heads}" if layers else "—"],
                         [tr("viz.iti.k_position"), tr("viz.iti.k_position_value")]]),
            "note": tr("viz.iti.n2"),
        }),
    ]
    if grid:
        blocks.append(mit_step(3, "viz.iti.s3", {
            "type": "head-grid",
            "layers": layers,
            "heads": num_heads,
            "values": grid.get("values") or [],
            "selected": [[int(head.get("layer") or 0), int(head.get("head") or 0)] for head in heads],
            "format": "percent",
            "note": tr("viz.iti.grid_note"),
        }))
    rows = [
        [
            f"L{int(head.get('layer') or 0)}",
            f"H{int(head.get('head') or 0)}",
            f"{float(head.get('accuracy') or 0.0):.3f}",
            f"{float(head.get('scale') or 0.0):.3f}",
            f"{alpha * float(head.get('scale') or 0.0):.2f}",
        ]
        for head in heads
    ]
    if rows:
        blocks.append(mit_step(4, "viz.iti.s4", {
            "type": "logit-table",
            "columns": [
                tr("viz.col.layer"),
                tr("viz.col.head"),
                tr("viz.col.accuracy"),
                tr("viz.col.scale"),
                tr("viz.col.bias"),
            ],
            "rows": rows,
            "lines": [rf"$\mathrm{{bias}} = \alpha\, \sigma^h_l\, \theta^h_l,\ \alpha = {alpha:g}$"],
            "note": tr("viz.iti.note", applied=len(rows), available=int(trace.get("heads_available") or 0)),
        }))
    blocks.append(mit_step(5, "viz.iti.s5", {
        **text_view(data.get("mitigated")),
        "note": tr("viz.iti.n5", calls=int(trace.get("hook_calls") or 0)),
    }))
    return blocks


def _thin_layers(layers: list[int], *, keep: int, limit: int) -> list[int]:
    """候选早层太多时等距取 ``limit`` 个左右画曲线；被选中的早层（``keep``）一定在图上。"""
    if len(layers) <= limit:
        return layers
    picked = sorted({layers[round(index * (len(layers) - 1) / (limit - 1))] for index in range(limit)})
    if keep in picked:
        return picked
    nearest = min(picked, key=lambda layer: abs(layer - keep))
    return sorted([layer for layer in picked if layer != nearest] + [keep])


def _dola_viz(method: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    trace = data.get("trace") or {}
    steps = list(trace.get("steps") or [])
    if not steps:
        return []
    mature = int(trace.get("mature_layer") or 0)
    candidates = [int(layer) for layer in trace.get("candidate_premature_layers") or []]
    relative_top = _num(trace.get("relative_top"), 3)
    first = steps[0]
    premature = int(first.get("premature_layer") or 0)
    settings = tr(
        "viz.dola.k_settings",
        mature=mature,
        layers=", ".join(f"L{layer}" for layer in candidates) or "—",
        alpha=f"{relative_top:g}",
    )
    blocks: list[dict[str, Any]] = [
        mit_step(1, "viz.dola.s1", {**text_view(data.get("baseline")), "note": tr("viz.dola.n1")}),
    ]
    shown = [dict(item) for item in (first.get("candidates") or []) if item.get("mature_logit") is not None]
    shown_ids = {int(item["token"]) for item in shown}
    # 被剪除的候选单独标记；同时出现在两组里的词元只在对比分布那一行显示一次
    pruned = [
        {**item, "pruned": True}
        for item in (first.get("pruned_tokens") or [])
        if item.get("mature_logit") is not None and int(item["token"]) not in shown_ids
    ]
    names = {int(item["token"]): str(item.get("text") or "") for item in [*shown, *pruned]}
    layer_table = first.get("layer_table") or {}
    if layer_table.get("rows") and layer_table.get("tokens"):
        # 每个被投影的层（成熟层 + 全部候选早层）对同一组候选词元的 logit：第 1 步的真实数值
        tokens = [int(value) for value in layer_table["tokens"]]
        rows = []
        for row in layer_table["rows"]:
            layer = int(row.get("layer") or 0)
            label = tr("viz.dola.k_mature") if layer == mature else tr("viz.dola.early_layer", layer=layer)
            rows.append([label, *(f"{float(value):.2f}" for value in row.get("logits") or [])])
        layers_block: dict[str, Any] = {
            "type": "logit-table",
            "columns": [tr("viz.col.layer"), *(names.get(token, str(token)) for token in tokens)],
            "rows": rows,
            "note": f"{tr('viz.dola.n2')} {settings}",
        }
    else:
        layers_block = {
            **kv_table([
                [tr("viz.dola.k_mature"), f"L{mature}"],
                [tr("viz.dola.k_candidates"), ", ".join(f"L{layer}" for layer in candidates) or "—"],
                [tr("viz.dola.k_relative_top"), f"{relative_top:g}"],
            ]),
            "note": tr("viz.dola.n2"),
        }
    blocks.append(mit_step(2, "viz.dola.s2", layers_block))
    layer_scores = first.get("layer_scores") or {}
    if layer_scores:
        ranked = sorted(layer_scores.items(), key=lambda pair: int(pair[0]))
        curve_layers = _thin_layers([int(layer) for layer, _ in ranked], keep=premature, limit=_CURVE_POINTS)
        items = [
            {
                "label": tr("viz.dola.early_layer", layer=int(layer)),
                "value": _num(layer_scores[layer], 4),
                "highlight": int(layer) == premature,
            }
            for layer in curve_layers
        ]
        curve_note = tr("viz.dola.curve_note")
        if len(ranked) > len(curve_layers):
            curve_note = f"{curve_note} {tr('viz.dola.curve_many', total=len(ranked), shown=len(curve_layers))}"
        blocks.append(mit_step(3, "viz.dola.s3", {
            "type": "layer-curve",
            "items": items,
            "format": "value2",
            "lines": [r"$M=\arg\max_{j \in \mathcal{J}} \mathrm{JSD}(q_N \,\|\, q_j)$"],
            "note": curve_note,
        }))
    chosen_token = int(first.get("chosen_token") if first.get("chosen_token") is not None else -1)
    baseline_token = int(first.get("baseline_token") if first.get("baseline_token") is not None else -1)
    if shown or pruned:
        # 对比分布里的候选词元（按对比后概率降序），外加被 APC 剪除的候选里成熟层概率最高的几个
        rows = []
        for item in [*shown, *pruned]:
            token = int(item["token"])
            if item.get("pruned"):
                status = tr("viz.status.pruned")
            elif token == chosen_token:
                status = tr("viz.status.chosen_contrast")
            elif token == baseline_token:
                status = tr("viz.status.baseline_suppressed")
            else:
                status = ""
            rows.append([
                str(item.get("text") or ""),
                f"{float(item.get('mature_logit') or 0.0):.2f}",
                f"{float(item.get('premature_logit') or 0.0):.2f}",
                _pct(_num(item.get("contrast_probability"))),
                status,
            ])
        note = tr("viz.dola.n4_table", n=len(shown), pruned=len(pruned), mature=mature, layer=premature)
    else:
        top = list(first.get("top_tokens") or [])
        rows = [
            [
                str(item.get("text") or ""),
                _pct(_num(item.get("probability"))),
                tr("viz.status.chosen") if int(item.get("token", -1)) == chosen_token
                else tr("viz.status.baseline") if int(item.get("token", -1)) == baseline_token else "",
            ]
            for item in top
        ]
        note = tr("viz.dola.n4", n=len(rows))
    # 后一步 softmax 只在 post_softmax=True 时存在
    contrast_line = (
        r"$\hat{p}(x_t) = \mathrm{softmax}\big(\log \mathrm{softmax}(\mathrm{APC}(q_N)) - \log \mathrm{softmax}(q_M)\big)$"
        if trace.get("post_softmax", True)
        else r"$\hat{p}(x_t) = \log \mathrm{softmax}(\mathrm{APC}(q_N)) - \log \mathrm{softmax}(q_M)$"
    )
    blocks.append(mit_step(4, "viz.dola.s4", {
        "type": "logit-table",
        "columns": [
            tr("viz.col.token"),
            tr("viz.dola.col_mature"),
            tr("viz.dola.col_early", layer=premature),
            tr("viz.dola.col_contrast_prob"),
            tr("viz.col.status"),
        ],
        "rows": rows,
        "lines": [
            rf"$\mathrm{{APC}}:\ q_N(x) < \alpha \max_w q_N(w) \Rightarrow -\infty,\ \alpha = {relative_top:g}$",
            contrast_line,
        ],
        "note": note,
    }))
    note = tr("viz.dola.steps_note")
    if len(steps) > _MAX_ROWS:
        note += tr("viz.cons.truncated", shown=_MAX_ROWS, total=len(steps))
    blocks.append(mit_step(5, "viz.dola.s5", {
        "type": "steps-table",
        "columns": [
            tr("viz.col.step"), tr("viz.dola.col_baseline_pick"), tr("viz.dola.col_dola_pick"),
            tr("viz.dola.col_jsd"), tr("viz.col.premature"),
        ],
        "rows": [
            [
                str(int(step.get("step") or 0) + 1),
                str(step.get("baseline_text") or ""),
                str(step.get("chosen_text") or ""),
                f"{float(step.get('jsd') or 0.0):.3f}",
                f"L{int(step.get('premature_layer') or 0)}",
            ]
            for step in steps[:_MAX_ROWS]
        ],
        "note": note,
        "parts": [{**text_view(data.get("mitigated")), "title": tr("viz.k_output")}],
    }))
    return blocks


def _cad_viz(method: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    trace = data.get("trace") or {}
    steps = list(trace.get("steps") or [])
    if not steps:
        return []
    alpha = _num(trace.get("alpha"), 3)
    first = steps[0]
    blocks: list[dict[str, Any]] = [
        mit_step(1, "viz.cad.s1", {
            "type": "prompt-view",
            "label": tr("viz.cad.k_ctx_view"),
            "text": str(trace.get("context_prompt") or data.get("context") or ""),
            "note": tr("viz.cad.n1"),
            "parts": [{
                "type": "prompt-view",
                "title": tr("viz.cad.k_noctx_view"),
                "text": str(trace.get("no_context_prompt") or ""),
            }],
        }),
        mit_step(2, "viz.cad.s2", {**text_view(data.get("baseline")), "note": tr("viz.cad.n2")}),
    ]
    shown = [dict(item) for item in (first.get("candidates") or []) if item.get("context_logit") is not None]
    chosen_token = int(first.get("chosen_token") if first.get("chosen_token") is not None else -1)
    context_top = int(first.get("context_top") if first.get("context_top") is not None else -1)
    if shown:
        # 第 1 步：合并分布里最强的几个候选词元（外加两路各自的 argmax）在两路输入下的真实 logit 与概率
        blocks.append(mit_step(3, "viz.cad.s3", {
            "type": "logit-table",
            "columns": [tr("viz.col.token"), tr("viz.cad.col_ctx_logit"), tr("viz.cad.col_noctx_logit")],
            "rows": [
                [str(item.get("text") or ""), f"{float(item['context_logit']):.2f}", f"{float(item['no_context_logit']):.2f}"]
                for item in shown
            ],
            "note": tr("viz.cad.n3"),
        }))
        rows = []
        for item in shown:
            token = int(item["token"])
            if token == chosen_token:
                status = tr("viz.status.chosen_contrast")
            elif token == context_top:
                status = tr("viz.status.baseline_argmax")
            else:
                status = ""
            rows.append([
                str(item.get("text") or ""),
                _pct(_num(item.get("context_probability"))),
                _pct(_num(item.get("no_context_probability"))),
                _pct(_num(item.get("combined_probability"))),
                status,
            ])
        blocks.append(mit_step(4, "viz.cad.s4", {
            "type": "logit-table",
            "columns": [
                tr("viz.col.token"),
                tr("viz.cad.col_ctx"),
                tr("viz.cad.col_noctx"),
                tr("viz.cad.col_contrast"),
                tr("viz.col.status"),
            ],
            "rows": rows,
            "lines": [
                rf"$\hat{{p}}(y_t) = \mathrm{{softmax}}\big((1+\alpha)\,\log p(y_t \mid c, x)"
                rf" - \alpha\,\log p(y_t \mid x)\big),\ \alpha = {alpha:g}$"
            ],
            "note": tr("viz.cad.n4", alpha=alpha, top_p=_num(trace.get("filter_top_p"), 2)),
        }))
    else:
        # 旧版 trace 没有候选词元的两路数值：退回逐步的两路 argmax 与选中词元
        note = tr("viz.cad.n3")
        if len(steps) > _MAX_ROWS:
            note += tr("viz.cons.truncated", shown=_MAX_ROWS, total=len(steps))
        blocks.append(mit_step(3, "viz.cad.s3", {
            "type": "steps-table",
            "columns": [tr("viz.col.step"), tr("viz.col.context_top"), tr("viz.col.no_context_top")],
            "rows": [
                [
                    str(int(step.get("step") or 0) + 1),
                    _pick(step.get("context_top_text"), step.get("context_top_probability")),
                    _pick(step.get("no_context_top_text"), step.get("no_context_top_probability")),
                ]
                for step in steps[:_MAX_ROWS]
            ],
            "note": note,
        }))
        blocks.append(mit_step(4, "viz.cad.s4", {
            "type": "steps-table",
            "columns": [tr("viz.col.step"), tr("viz.col.token"), tr("viz.col.prob")],
            "rows": [
                [str(int(step.get("step") or 0) + 1), str(step.get("chosen_text") or ""),
                 _pct(_num(step.get("chosen_probability")))]
                for step in steps[:_MAX_ROWS]
            ],
            "note": tr("viz.cad.n4", alpha=alpha, top_p=_num(trace.get("filter_top_p"), 2)),
        }))
    note = tr("viz.cad.note")
    if len(steps) > _MAX_ROWS:
        note += tr("viz.cons.truncated", shown=_MAX_ROWS, total=len(steps))
    blocks.append(mit_step(5, "viz.cad.s5", {
        "type": "steps-table",
        "columns": [tr("viz.col.step"), tr("viz.cad.col_pick"), tr("viz.col.kl"),
                    tr("viz.col.context_top"), tr("viz.col.no_context_top")],
        "rows": [
            [
                str(int(step.get("step") or 0) + 1),
                str(step.get("chosen_text") or ""),
                f"{float(step.get('kl_context_vs_no_context') or 0.0):.3f}",
                str(step.get("context_top_text") or step.get("context_top") or ""),
                str(step.get("no_context_top_text") or step.get("no_context_top") or ""),
            ]
            for step in steps[:_MAX_ROWS]
        ],
        "note": note,
        "parts": [{**text_view(data.get("mitigated")), "title": tr("viz.k_output")}],
    }))
    return blocks


def mitigation_compare(
    method: str, data: dict[str, Any], *, baseline_tokens: int, mitigated_tokens: int
) -> dict[str, Any]:
    """结果展示框的输出对照：基线 / 缓解后两张卡（与预设 ``compare.cards`` 同构）+ 提示语。

    预设卡片的说明是人工写的教学评语（「基线 argmax 选中表层先验…」）；实时模式没有真值，
    换成后端真实算出的统计：词元数，以及该方法自己的过程量（改选了多少步、注入了多少个头、
    依据几条验证问答）。
    """
    trace = data.get("trace") or {}
    steps = list(trace.get("steps") or [])
    if trace.get("finish_reason") == "eos" and steps:
        steps = steps[:-1]  # 结束符不进入输出文本：改选步数只数正文的那几步
    cost = data.get("cost") or {}
    baseline_note = tr("viz.mit.note_baseline", tokens=baseline_tokens)
    baseline_cost = cost.get("baseline")
    if isinstance(baseline_cost, dict) and isinstance(baseline_cost.get("latency_seconds"), (int, float)):
        baseline_note += tr("viz.mit.note_seconds", seconds=f"{float(baseline_cost['latency_seconds']):.1f}")
    if method in {"dola", "cad"} and steps:
        # 对比解码改选了多少步：这一步基线（成熟层 / 带上下文一路的 argmax）会选的词元 ≠ 实际选中的词元
        baseline_key = "baseline_token" if method == "dola" else "context_top"
        reselected = sum(1 for step in steps if step.get("chosen_token") != step.get(baseline_key))
        if method == "dola":
            note = tr("viz.mit.note_dola", changed=reselected, total=len(steps))
        else:
            note = tr("viz.mit.note_cad", changed=reselected, total=len(steps), alpha=f"{_num(trace.get('alpha'), 3):g}")
    elif method == "iti":
        note = tr(
            "viz.mit.note_iti",
            heads=int(trace.get("heads_applied") or len(trace.get("heads") or [])),
            alpha=f"{_num(trace.get('alpha'), 3):g}",
            calls=int(trace.get("hook_calls") or 0),
        )
    elif method == "cove":
        answers = len(trace.get("answers") or [])
        if isinstance(cost.get("calls"), (int, float)):
            note = tr("viz.mit.note_cove", n=answers, calls=int(cost["calls"]))
        else:
            note = tr("viz.mit.note_cove_answers", n=answers)
    else:
        note = tr("viz.mit.note_generic", tokens=mitigated_tokens)
    return {
        "cards": [
            {
                "title": tr("viz.mit.baseline_title"),
                "text": str(data.get("baseline") or ""),
                "tone": "",
                "verdict": baseline_note,
                "metrics": [],
                "active": False,
            },
            {
                "title": tr("viz.mit.mitigated_title"),
                "text": str(data.get("mitigated") or ""),
                "tone": "",
                "verdict": note,
                "metrics": [],
                "active": True,
            },
        ],
        "threshold_note": tr("viz.mit.steering_warning"),
    }


def mitigation_changed(
    method: str, trace: dict[str, Any] | None, token_ids: list[int] | None
) -> tuple[list[bool] | None, list[str] | None]:
    """缓解后输出逐词元的「是否被对比解码改选」，以及这一步基线会选的词元。

    只有当输出文本重新编码后的词元序列与 trace 逐步记录的 ``chosen_token`` 完全一致时才做逐步对照
    （否则下标对不上，宁可不给）。DoLa 的对照对象是这一步成熟层 argmax 会选的词元，CAD 是带上下文
    一路的 argmax。
    """
    trace = trace or {}
    steps = list(trace.get("steps") or [])
    baseline_key = {"dola": "baseline_token", "cad": "context_top"}.get(method)
    if not baseline_key or not steps or not token_ids:
        return None, None
    chosen = [step.get("chosen_token") for step in steps]
    if trace.get("finish_reason") == "eos":
        chosen = chosen[:-1]  # 结束符不进入输出文本
    if len(chosen) != len(token_ids):
        return None, None
    if any(value is None or int(value) != int(token) for value, token in zip(chosen, token_ids, strict=True)):
        return None, None
    text_key = "baseline_text" if method == "dola" else "context_top_text"
    changed: list[bool] = []
    picks: list[str] = []
    for step in steps[: len(token_ids)]:
        if step.get(baseline_key) is None:
            return None, None
        changed.append(int(step["chosen_token"]) != int(step[baseline_key]))
        picks.append(str(step.get(text_key) or ""))
    return changed, picks


def _divergence(baseline: list[str], mitigated: list[str]) -> int:
    """两段输出从第几个词元开始不同（逐词元比较；一方是另一方的前缀时取较短一方的长度）。"""
    for index, (left, right) in enumerate(zip(baseline, mitigated, strict=False)):
        if left != right:
            return index
    return min(len(baseline), len(mitigated))


def _truncate_marks(marks: list[dict[str, Any]], total: int) -> None:
    """词元太多时只列出前 ``_MARK_TOKENS`` 个，末尾用省略号说明。"""
    if total > _MARK_TOKENS:
        marks.append({"text": "…", "cls": "neutral", "tip": tr("viz.truncated", n=_MARK_TOKENS)})


def mitigation_marks(
    method: str,
    baseline: list[str],
    mitigated: list[str],
    *,
    changed: list[bool] | None,
    picks: list[str] | None = None,
) -> dict[str, Any] | None:
    """输出对照的词元级标注（结果展示框），结构与预设的 ``token_marks`` 一致。

    预设在这里标「幻觉词元 / 正确词元」——人工标注的教学数据；实时模式没有真值，改标后端真实算出的差异：

    - ``changed``：缓解后输出里被对比解码改选的词元（见 ``mitigation_changed``）；拿不到逐步对照的方法
      （ITI）退回两段输出的逐词元比较，从第一个不同的词元起标出；
    - 基线一侧标出从第一个不同的词元起、与缓解后输出不同的片段；
    - CoVe 的修订是一次全新的生成，逐词元对照没有意义，两边都只列词元、不做标注。
    """
    if not baseline and not mitigated:
        return None
    align = method != "cove"
    split = _divergence(baseline, mitigated) if align else -1
    baseline_marks: list[dict[str, Any]] = []
    for index, piece in enumerate(baseline[:_MARK_TOKENS]):
        differs = align and index >= split
        baseline_marks.append({
            "text": piece,
            "cls": "risk" if differs else "neutral",
            "tip": tr("viz.marks.tip_baseline_diff") if differs else "",
        })
    _truncate_marks(baseline_marks, len(baseline))
    mitigated_marks: list[dict[str, Any]] = []
    for index, piece in enumerate(mitigated[:_MARK_TOKENS]):
        if changed is not None and index < len(changed) and changed[index]:
            pick = picks[index] if picks and index < len(picks) else ""
            tip = tr(f"viz.marks.tip_{method}", pick=pick) if _has_text(f"viz.marks.tip_{method}") else tr("viz.marks.tip_diverged")
        elif changed is None and align and index >= split:
            tip = tr("viz.marks.tip_diverged")
        else:
            tip = ""
        mitigated_marks.append({"text": piece, "cls": "good" if tip else "neutral", "tip": tip})
    _truncate_marks(mitigated_marks, len(mitigated))
    if not align:
        baseline_legend = [{"cls": "neutral", "label": tr("viz.marks.legend_plain")}]
        mitigated_legend = [{"cls": "neutral", "label": tr("viz.marks.legend_plain")}]
    else:
        baseline_legend = [
            {"cls": "risk", "label": tr("viz.marks.legend_baseline_diff")},
            {"cls": "neutral", "label": tr("viz.marks.legend_baseline_same")},
        ]
        changed_key = f"viz.marks.legend_changed_{method}"
        mitigated_legend = [
            {"cls": "good", "label": tr(changed_key) if _has_text(changed_key) else tr("viz.marks.legend_changed")},
            {"cls": "neutral", "label": tr("viz.marks.legend_same")},
        ]
    return {
        "baseline": {"tokens": baseline_marks, "legend": baseline_legend},
        "mitigated": {"tokens": mitigated_marks, "legend": mitigated_legend},
    }


def _caa_viz(method: str, data: dict[str, Any], steer: dict[str, Any] | None) -> list[dict[str, Any]]:
    trace = data.get("trace") or {}
    steer = steer or {}
    pairs = int(steer.get("pairs") or 0)
    return [
        mit_step(1, "viz.caa.s1", {
            "type": "pair-view",
            "pairs": steer.get("pairs_text") or [],
            "stats": [{"label": tr("viz.caa.k_pairs"), "value": str(pairs) if pairs else "—"}],
            "note": tr("viz.caa.n1"),
        }),
        mit_step(2, "viz.caa.s2", {
            **kv_table([
                [tr("viz.caa.k_layer"), f"L{int(trace.get('layer') or 0)}"],
                [tr("viz.caa.k_pooling"), str(steer.get("pooling") or "—")],
                [tr("viz.caa.k_position"), str(trace.get("position") or "—")],
            ]),
            "note": tr("viz.caa.n2"),
        }),
        mit_step(3, "viz.caa.s3", {
            **kv_table([
                [tr("viz.caa.k_norm"), f"{float(trace.get('vector_norm') or 0.0):.4f}"],
                [tr("viz.caa.k_dim"), str(steer.get("hidden_size") or "—")],
            ]),
            "note": tr("viz.caa.n3"),
        }),
        mit_step(4, "viz.caa.s4", {
            **text_view(data.get("mitigated")),
            "note": tr("viz.caa.n4", multiplier=_num(trace.get("multiplier"), 2),
                       calls=int(trace.get("hook_calls") or 0)),
        }),
    ]


def mitigation_viz(
    method: str,
    data: dict[str, Any],
    *,
    iti_grid: dict[str, Any] | None = None,
    steer: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build preset-style viz blocks for a live mitigation payload.

    ``iti_grid`` carries the fitted ITI artifact (layer × head accuracy grid
    plus sample count); ``steer`` carries the CAA steering artifact (fitting
    pairs and pooling). Both are read from the probe file by the worker.
    """
    if method == "cove":
        return _cove_viz(method, data)
    if method == "iti":
        return _iti_viz(method, data, iti_grid)
    if method == "dola":
        return _dola_viz(method, data)
    if method == "cad":
        return _cad_viz(method, data)
    if method == "caa":
        return _caa_viz(method, data, steer)
    return []



# --------------------------------------------------------------------------- #
# detection verdict (the preset-style "结论框")
# --------------------------------------------------------------------------- #
def _metric(label_key: str, value: Any) -> dict[str, str]:
    return {"label": tr(label_key), "value": str(value)}


def detection_verdict(method: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Build the conclusion card: score/risk, prompt/answer, formula, metrics."""
    final = payload.get("final") or {}
    inter = payload.get("intermediates") or {}
    raw = inter.get("raw") or {}
    risk = _num(final.get("risk"), 4)
    score = _num(final.get("score"), 4)
    formula = tr("viz.formula.generic", risk=f"{risk:.3f}")
    metrics: list[dict[str, str]] = []

    if method == "mtp":
        logprob = _num(raw.get("min_logprob"), 4)
        probability = math.exp(max(-20.0, logprob))
        formula = tr(
            "viz.formula.mtp",
            logprob=f"{logprob:.2f}",
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.min_token", raw.get("min_token") or "—"),
            _metric("viz.metric.min_token_prob", _pct(probability)),
            _metric("viz.metric.tokens", raw.get("num_tokens") or len(inter.get("tokens") or [])),
        ]
    elif method == "lntp":
        logprob = _num(raw.get("mean_logprob"), 4)
        formula = tr("viz.formula.lntp", logprob=f"{logprob:.2f}", risk=f"{risk:.3f}")
        logprobs = [float(value) for value in (inter.get("token_logprobs") or [])]
        metrics = [
            _metric("viz.metric.mean_token_prob", _pct(math.exp(max(-20.0, logprob)))),
            _metric("viz.metric.min_token_prob", _pct(math.exp(max(-20.0, min(logprobs)))) if logprobs else "—"),
            _metric("viz.metric.tokens", raw.get("num_tokens") or len(inter.get("tokens") or [])),
        ]
    elif method == "token_entropy":
        values = [float(value) for value in (raw.get("normalized_entropies") or [])]
        coverage = [float(value) for value in (raw.get("distribution_coverage") or [])]
        formula = _entropy_mean_line(values, risk)
        metrics = [
            _metric("viz.metric.mean_entropy", _pct(sum(values) / len(values)) if values else "—"),
            _metric("viz.metric.max_entropy", _pct(max(values)) if values else "—"),
            _metric("viz.metric.mean_coverage", _pct(sum(coverage) / len(coverage)) if coverage else "—"),
        ]
    elif method in {"eigenscore", "effective_rank"}:
        samples = int(inter.get("n_samples") or 0)
        dimension = int(inter.get("hidden_dim") or 0)
        max_rank = int(inter.get("max_rank") or 0) or (max(1, min(samples, dimension)) if samples and dimension else 1)
        effective_rank = _num(inter.get("effective_rank"))
        formula = tr(
            "viz.formula.eigen",
            effective_rank=f"{effective_rank:.3f}",
            max_rank=max_rank,
            risk=f"{risk:.3f}",
        )
        if method == "eigenscore":
            # 谱的汇总量 EigenScore 一并给出；risk 由有效秩换算（见过程最后一步）
            metrics = []
            if inter.get("eigen_score") is not None:
                metrics.append(_metric("viz.metric.eigen_score", f"{_num(inter.get('eigen_score')):.3f}"))
            metrics.extend([
                _metric("viz.metric.effective_rank", f"{effective_rank:.3f}"),
                _metric("viz.metric.samples", samples or "—"),
                _metric("viz.metric.hidden_dim", dimension or "—"),
            ])
        else:
            metrics = [
                _metric("viz.metric.effective_rank", f"{effective_rank:.3f}"),
                _metric("viz.metric.normalized_effective_rank", f"{risk:.3f}"),
                _metric("viz.metric.spectral_entropy", f"{_num(inter.get('spectral_entropy')):.3f}"),
            ]
    elif method == "exact_match":
        matches = list(raw.get("matches") or [])
        matched = sum(1 for value in matches if value)
        total = len(matches)
        formula = tr(
            "viz.formula.exact",
            matched=matched,
            total=total,
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.match_ratio", _pct(score)),
            _metric("viz.metric.samples", total),
        ]
    elif method == "response_cosine":
        normalized = [float(value) for value in (raw.get("normalized_similarities") or [])]
        minimum = raw.get("min_similarity")
        formula = tr(
            "viz.formula.cosine",
            mean=f"{_num(sum(normalized) / len(normalized)) if normalized else 0.0:.3f}",
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.mean_similarity", _pct(score)),
            _metric(
                "viz.metric.min_similarity",
                _pct(float(minimum)) if minimum is not None else _pct(min(normalized)) if normalized else "—",
            ),
        ]
    elif method == "semantic_entropy":
        entropy = _num(raw.get("semantic_entropy"), 4)
        candidates = int(raw.get("num_candidates") or 0)
        normalized = raw.get("normalized_semantic_entropy")
        formula = tr(
            "viz.formula.semantic",
            entropy=f"{entropy:.3f}",
            candidates=candidates,
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.clusters", raw.get("num_semantic_sets", "—")),
            _metric("viz.metric.semantic_entropy", f"{entropy:.3f}"),
            _metric("viz.metric.normalized_semantic_entropy", _pct(_num(normalized)) if normalized is not None else "—"),
        ]
    elif method == "selfcheck_ngram":
        details = _sentence_details(inter)
        risks = [float(item.get("risk") or 0.0) for item in details]
        unseen = sum(int((item.get("raw") or {}).get("unseen_ngrams") or 0) for item in details)
        formula = tr(
            "viz.formula.sentence_mean",
            kind=tr("viz.metric.sentence_risk"),
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.sentences", len(details)),
            _metric("viz.metric.max_sentence_risk", _pct(max(risks)) if risks else "—"),
            _metric("viz.metric.unseen", unseen),
        ]
    elif method == "selfcheck_nli":
        details = _sentence_details(inter)
        # 各句的「与各采样回答的矛盾概率平均值」再对句子取平均；蕴含率同理，按全部 句 × 采样 比对取平均
        contradictions = [float((item.get("raw") or {}).get("mean_contradiction") or 0.0) for item in details]
        entailments = [
            float(row.get("entailment") or 0.0)
            for item in details
            for row in (item.get("raw") or {}).get("comparisons") or []
        ]
        formula = tr("viz.formula.selfcheck_nli", risk=f"{risk:.3f}")
        metrics = [
            _metric("viz.metric.mean_contradiction", _pct(sum(contradictions) / len(contradictions)) if contradictions else "—"),
            _metric("viz.metric.mean_entailment", _pct(sum(entailments) / len(entailments)) if entailments else "—"),
        ]
    elif method == "bertscore":
        details = _sentence_details(inter)
        supports = [1.0 - float(item.get("risk") or 0.0) for item in details]
        formula = tr(
            "viz.formula.bertscore",
            mean=f"{_num(sum(supports) / len(supports)) if supports else 0.0:.3f}",
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.sentences", len(details)),
            _metric("viz.metric.min_support", _pct(min(supports)) if supports else "—"),
            _metric("viz.metric.max_support", _pct(max(supports)) if supports else "—"),
            _metric("viz.metric.samples", len(inter.get("samples") or [])),
        ]
    elif method == "p_true":
        formula = tr("viz.formula.p_true", score=f"{score:.3f}", risk=f"{risk:.3f}")
        metrics = [
            _metric("viz.metric.p_true", _pct(score)),
            _metric("viz.metric.estimate", raw.get("method") or "—"),
        ]
    elif method == "factscore":
        claims = int(raw.get("claim_count") or 0)
        supported = _num(raw.get("supported_ratio"), 4)
        formula = tr(
            "viz.formula.factscore",
            supported=int(round(supported * claims)) if claims else 0,
            total=claims,
            ratio=f"{supported:.3f}",
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.supported", _pct(supported)),
            _metric("viz.metric.contradicted", _pct(_num(raw.get("contradicted_ratio"), 4))),
            _metric("viz.metric.claims", claims),
        ]
    elif method == "cove_detector":
        questions = int(raw.get("num_questions") or 0)
        formula = tr(
            "viz.formula.cove_detector",
            conflicts=int(round(risk * questions)) if questions else 0,
            total=questions,
            risk=f"{risk:.3f}",
        )
        metrics = [
            _metric("viz.metric.conflict_rate", _pct(risk)),
            _metric("viz.metric.questions", questions),
            _metric("viz.metric.verifier", raw.get("verifier") or "—"),
        ]
    elif method == "llm_judge":
        details = raw.get("risk_details") if isinstance(raw.get("risk_details"), dict) else {}
        parsed = raw.get("parsed") if isinstance(raw.get("parsed"), dict) else {}
        mode = str(raw.get("mode") or "binary")
        if mode == "binary":
            judge_value = tr(
                f"viz.judge.verdict.{details.get('verdict') or parsed.get('verdict') or 'unknown'}"
            )
        else:
            judge_value = f"{_num(details.get('value'), 1)}"
        formula = tr("viz.formula.llm_judge", risk=f"{risk:.3f}")
        metrics = [
            _metric("viz.metric.judge_verdict", judge_value),
            _metric(
                "viz.metric.judge_confidence",
                _pct(_num(details.get("confidence"), 4)) if mode == "binary" else tr(f"viz.judge.mode.{mode}"),
            ),
            _metric("viz.metric.judge", str(raw.get("judge") or "—")),
        ]

    spectrum = method in {"eigenscore", "effective_rank"}
    return {
        "prompt": str(payload.get("prompt") or ""),
        "response": str(payload.get("response") or ""),
        "score": score,
        "risk": risk,
        "latency_seconds": _num(payload.get("latency_seconds"), 2),
        "verdict": tr("viz.verdict.spectrum_high" if risk >= 0.5 else "viz.verdict.spectrum_low") if spectrum
        else tr("viz.verdict.bad" if risk >= 0.5 else "viz.verdict.good"),
        "tone": "bad" if risk >= 0.5 else "good",
        "formula": formula,
        "metrics": metrics,
        "threshold": tr("viz.verdict.spectrum_threshold" if spectrum else "viz.verdict.threshold", risk=f"{risk:.2f}"),
    }


def detection_compare(method: str, payload: dict[str, Any]) -> dict[str, Any]:
    """结果展示框的结论卡（与预设 ``compare.cards[0]`` 同构）+ 判定阈值说明。

    与预设的差别只有两处，都因为实时模式没有人工标注的真值：没有「正确答案」一行，
    以及把真实耗时作为最后一张指标卡给出。
    """
    verdict = detection_verdict(method, payload)
    text = verdict["response"]
    if method in {"eigenscore", "effective_rank"} and not text:
        # 表征分析方法打分的是 n 条采样回答的隐藏状态，没有单条回答可展示：说明一句，代替空白的回答行
        samples = int((payload.get("intermediates") or {}).get("n_samples") or 0)
        text = tr("viz.note.spectrum_answer", n=samples)
    card = {
        "title": verdict["prompt"],
        "text": text,
        "prompt": verdict["prompt"],
        "risk": verdict["risk"],
        "confidence": verdict["score"],
        "verdict": verdict["verdict"],
        "tone": verdict["tone"],
        "metrics": [*verdict["metrics"], _metric("viz.metric.latency", f"{verdict['latency_seconds']:.2f}s")],
        "active": True,
        "formula": verdict["formula"],
        "latency_seconds": verdict["latency_seconds"],
    }
    return {"cards": [card], "threshold_note": verdict["threshold"]}


def detection_token_marks(method: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    """结论卡下方的词元级标注（MTP / LNTP）：真实词元与生成概率，概率最低的词元高亮；其余方法没有。"""
    if method not in {"mtp", "lntp"}:
        return None
    inter = payload.get("intermediates") or {}
    tokens = [str(value) for value in (inter.get("tokens") or [])]
    logprobs = [float(value) for value in (inter.get("token_logprobs") or [])]
    if not tokens or not logprobs:
        return None
    positions, _ = _answer_positions(inter, min(len(tokens), len(logprobs)))
    minimum = _min_probability_index(inter, logprobs)
    marks = [
        {
            "text": tokens[index],
            "cls": "risk" if index == minimum else "neutral",
            "tip": f"p={_pct(math.exp(max(-20.0, logprobs[index])))}",
        }
        for index in positions[:_MARK_TOKENS]
    ]
    _truncate_marks(marks, len(positions))
    return {
        "tokens": marks,
        "legend": [
            {"cls": "risk", "label": tr("viz.legend.risk")},
            {"cls": "neutral", "label": tr("viz.legend.neutral")},
        ],
    }


def detection_warnings(method: str, payload: dict[str, Any]) -> list[str]:
    """结果展示框底部「结果说明」的几条提示：结论怎么来的、低风险不等于正确，以及方法自己的注意事项。"""
    inter = payload.get("intermediates") or {}
    notes = [tr("viz.note.neutral")]
    if method in {"eigenscore", "effective_rank"}:
        notes.append(tr("note.eigenscore_meaning"))
    # scorer 自己给出的告警原样带上（如词元熵的「单候选步被跳过」「top-k 覆盖不足」）
    notes.extend(str(item) for item in (inter.get("scorer_warnings") or []))
    return notes
