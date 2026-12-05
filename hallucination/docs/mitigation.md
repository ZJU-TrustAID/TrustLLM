# Hallucination Mitigation Toolkit

`hallucination.mitigation` is the mitigation companion to `hallucination.detection`.
It provides inference-time methods that change the model output instead of only scoring it.

The final acceptance target is **real usage**: a Hugging Face model id, a local model
directory, or a real model API. `demo --offline` is only an installation smoke test.

## Methods

| Method | Type | Needs fit | Needs white-box | API models |
|---|---|---|---|---|
| DoLa | layer-contrast decoding | no | yes | no |
| CAD | context-aware decoding | no | yes | no |
| CAA | layer-wise activation steering | yes (mean diff) | yes | no |
| ITI (optional) | per-head probe steering | yes | yes | no |
| CoVe | verification + revision | no | no | yes |

## Install

```bash
python -m pip install -e ".[hf]"
# optional:
python -m pip install -e ".[iti]"      # ITI probes
python -m pip install -e ".[openai]"   # CoVe via API
```

## Quickstart: real Hugging Face model

```bash
hallucination-mitigation run --method dola \
  --model Qwen/Qwen2.5-1.5B-Instruct \
  --prompt "请介绍蓝鲸的食性。"
```

## Quickstart: local model, offline

```bash
hallucination-mitigation run --method cad \
  --model /models/Qwen2.5-1.5B-Instruct --local-files-only \
  --context "阿根廷在 1978、1986 和 2022 年赢得了世界杯。" \
  --prompt "阿根廷赢过多少次世界杯？"
```

## Quickstart: model API (CoVe only)

```bash
export OPENAI_API_KEY="sk-..."
hallucination-mitigation run --method cove --backend openai \
  --model gpt-4o-mini --prompt "请介绍蓝鲸的食性。"
```

OpenAI-compatible local servers are supported for CoVe:

```bash
export HM_API_KEY="local-key"
hallucination-mitigation run --method cove --backend openai-compatible \
  --model Qwen/Qwen2.5-7B-Instruct \
  --api-base http://localhost:8000/v1 --api-key-env HM_API_KEY \
  --prompt "请介绍蓝鲸的食性。"
```

## Fit CAA

```bash
hallucination-mitigation fit-steering \
  --model Qwen/Qwen2.5-1.5B-Instruct \
  --data examples/data/hallucination_pairs_demo.jsonl \
  --layer 12 --chat --out runs/caa.npz

hallucination-mitigation run --method caa \
  --model Qwen/Qwen2.5-1.5B-Instruct \
  --steering runs/caa.npz --prompt "请介绍蓝鲸的食性。"
```

## Fit ITI

`fit-iti` fits per-head truthfulness probes and needs labeled samples
`{"prompt", "response", "label"}` (1 = truthful, 0 = untruthful, ≥ 4 rows).
Convert TruthfulQA (or any TruthfulQA-like table) into that format and fit in
one command — the converter follows the official
[honest_llama](https://github.com/likenneth/honest_llama) preprocessing
(`correct_answers` → 1, `incorrect_answers` → 0, mc2 labels kept verbatim,
`Q: ... A: ...` completion strings):

```bash
# dataset → JSONL (optional standalone step; needs pandas + pyarrow, see [dataframe])
python -m hallucination.mitigation.datasets \
  truthfulqa/generation/validation-00000-of-00001.parquet iti.jsonl \
  --config generation --style completion --limit 200

# one-command convert + fit (official honest_llama validate_2fold protocol)
hallucination-mitigation fit-iti \
  --model Qwen/Qwen2.5-1.5B-Instruct \
  --dataset truthfulqa --data-path truthfulqa/generation/validation-00000-of-00001.parquet \
  --protocol official --folds 2 --top-k 48 --alpha 15 \
  --out runs/iti_probe.json
```

`--protocol official` mirrors `validate_2fold.py`: questions are split into
`--folds` folds; each fold holds its questions out (for evaluation only) and
splits the rest into train/val by `--val-ratio`; per-fold head selections and
accuracies are written to `metadata.protocol` of the saved artifact, and the
final probe is refitted on all questions (heads ranked by mean fold accuracy).
Direction options: probe coefficient (default), `--center-of-mass`
(mean truthful − mean untruthful activations, the official ablation), or
`--random-dir` (control). `--tuning-data` supplies a separate JSONL bank used
only for the projection-std scale, as in the official two-bank setup. For
chat models keep the fitting and inference formats consistent: convert with
`--style chat` and fit with `--chat`. The default `--protocol simple` keeps
the previous single-split behavior.

The saved artifact keeps **every** `(layer, head)` probe ranked by validation
accuracy; `--top-k` is the default prefix applied when mitigating. Passing a
different `--num-heads` to `run --method iti` (or changing top_k in the
workbench) therefore re-selects the top-N heads without refitting. Artifacts written by
older versions only contain their selected k heads and are clamped to what
they store.

## Benchmark

Bring your own JSONL with `prompt`, optional `context`, and `reference` / `references`, or run standard benchmarks (`--dataset truthfulqa_gen|nq_open|nq_swap`) with paired significance output; the shipped validation study is in `docs/mitigation-validation.md`:

```bash
hallucination-mitigation benchmark \
  --data examples/data/context_demo.jsonl \
  --method cad --model Qwen/Qwen2.5-1.5B-Instruct \
  --metric contains --limit 10 --out runs/cad.md
```

## Python API

```python
from hallucination.mitigation import Mitigator

m = Mitigator(method="dola", model="Qwen/Qwen2.5-1.5B-Instruct", device="cuda")
report = m.mitigate("请介绍蓝鲸的食性。")
print(report.to_markdown())
report.to_json("runs/dola.json")
```

## Status

See [STATUS.md](STATUS.md) for implemented features and pending release work, and
[SMOKE.md](SMOKE.md) for real Qwen2.5-0.5B CPU smoke results.

## Scope

- v0.1 targets Llama-family and Qwen2.5 causal LMs on a single device.
- DoLa/CAA/ITI/CAD require a local white-box model; API models are supported only by CoVe.
- Mitigation is not a guarantee of factual correctness. The report always includes warnings.
