/* chapters.en.js —— 没有英文覆盖层（chapter.<lang>.yaml）的章节，英文标题与简介暂由 hub 兜底。
 * 清单视图的 languages 列出该章自己提供文案的语言：有 en 的用章节覆盖层里的文字（app.js 的
 * chapterTitle / chapterBrief 负责选择），没有的才查这张表。
 * 各章补上 chapter.en.yaml 后，把对应条目从这里删掉（仓库根 ENGLISH_VERSION.md §2.3）。 */
"use strict";

window.UI_TEXT = window.UI_TEXT || {};
window.UI_TEXT.en = Object.assign(window.UI_TEXT.en || {}, {
  "chapter.datamark.title": "Dataset Watermarking",
  "chapter.datamark.brief": "DataMark dataset watermarking lab: five training-time watermarks (canary insertion / edition comparison / fabricated knowledge / distribution statistics / trigger behavior) embedded for real → fine-tune a suspect model → detect per the configured α.",
  "chapter.jailbreak.title": "Jailbreak Attacks",
  "chapter.jailbreak.brief": "Lab for 11 jailbreak methods: handcrafted / model-generated / optimization-driven (GCG, AutoDAN, COLD-Attack), with baseline vs. wrapped responses, target-loss trajectories and manual review.",
  "chapter.alignment.title": "Safety Alignment",
  "chapter.alignment.brief": "Safety alignment experiments: SFT / DPO / RLHF multi-stage pipeline (TRL backend by default, optional LoRA), with an automatic refusal_heuristic safety evaluation after training.",
  "chapter.unlearning.title": "Machine Unlearning",
  "chapter.unlearning.brief": "TOFU / MUSE machine unlearning lab (5-1): benchmark-specific training methods, data sources and saved artifacts.",
  "chapter.guardrail.title": "Safety Guardrails",
  "chapter.guardrail.brief": "Safety guardrails (5-2): YuFeng-XGuard input/output guardrails + Qwen generation lab (audit verdicts, 29 risk categories, decision explanations).",
  "chapter.marksec.title": "Text Watermarking",
  "chapter.marksec.brief": "MarkSec text watermarking lab: pick a KGW / Unigram defense and an optional LLMP rewriting attack, then inspect z-scores and token coloring.",
});
