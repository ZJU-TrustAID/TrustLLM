# Changelog (English edition)

All notable changes to `hallucination-toolkit` are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This is the English edition of `CHANGELOG.md`; the Chinese file stays the source of record.

## [Unreleased]

### Added

- English edition of the web demo (per the repo-root `ENGLISH_VERSION.md`). One code base,
  two languages: UI strings come from dictionaries (`web_demo/static/lang/`), server-side
  text from `web_demo/messages/`, and teaching content from per-language content packs
  (`web_demo/static/content/{zh,en}/`). The page follows the hub's language when embedded
  and offers a `中文 | EN` toggle when started standalone; API text follows the request's
  language (`X-TrustLLM-Lang` header, `?lang=` or a `lang` body field) and defaults to Chinese.
- The preset replay data is now generated in-repo by `scripts/build_demo_data.py` from the
  toolkit's real scorers on canned teaching inputs, for both languages. The canned inputs
  (catalog, scenarios, offline demo rules) live in the content packs; the offline NLI and
  P(True) demo backends accept rule data so other languages can supply their own.
- Manifest overlay `chapter.en.yaml` for the hub (title, brief, model roles and parameter
  titles in English); the hub adapter reports in the run's language via `TRUSTLLM_LANG`.
- Repository-level checks in `tests/test_english_version.py`: dictionary key parity, every
  used key exists, no hardcoded Chinese in logic files, no language branches outside the
  runtime, content packs isomorphic, shared files identical across copies.

### Changed

- `GET /api/health` reports `languages` and `default_lang`; validation checks carry a stable
  `id` next to the localized `name`. Routes match on the path without the query string, so
  `?lang=en` does not break them. Requests may set the language explicitly.

## [1.0.2] - 2026-11-23

### Added

- The version dialog has a "Update now" button: the local service runs
  `scripts/one_click_update.py`, which only performs `git fetch` + `git merge --ff-only` in a
  clean source checkout on `main` with the official origin, then restarts automatically. The
  old copy-a-`git pull` guidance is gone.
- After a successful one-click update the page reports the anonymous installation ID and the
  version change to the official site's `/api/toolkit/updates`; the site deduplicates by
  (installation, component, target version) and counts update installations.

### Changed

- The version check carries an anonymous installation ID (a cookie shared across ports on
  the same host) for the official site's unique-visitor statistics.

## [1.0.1] - 2026-11-22

### Added

- TruthfulQA dataset converter for ITI probe fitting
  (`hallucination.mitigation.datasets`): reads the official parquet/CSV
  tables (generation and mc2 configs, `python -m
  hallucination.mitigation.datasets ...`) and emits
  `{"prompt","response","label"}` JSONL with the official honest_llama
  preprocessing rules — `correct_answers` → 1, `incorrect_answers` → 0,
  mc2 labels verbatim, `Q: ... A: ...` completion strings, and per-record
  `question`/`category` fields so splits stay question-grouped. A generic
  `convert_table` accepts TruthfulQA-like tables with explicit column
  names. The `dataframe` extra now includes `pyarrow`.
- ITI `--protocol official` fitting (`ITIConfig(protocol="official")`)
  mirroring honest_llama `validate_2fold`: question-level K-fold with
  held-out folds, per-fold head-selection/accuracy report in
  `metadata.protocol`, probe-coef / center-of-mass (`--center-of-mass`) /
  random (`--random-dir`) direction schemes, an optional separate
  projection-std scale bank (`--tuning-data`), and a final probe refitted
  on all questions. `fit-iti --dataset truthfulqa --data-path <table>`
  converts and fits in one command; the default `--protocol simple`
  behavior is unchanged. `fit_iti` accepts an optional `progress` callback
  (stage + activation-collection messages; silent by default). Tests:
  `tests/mitigation/test_truthqa_convert.py`,
  `tests/mitigation/test_iti_official.py`.
- Web demo real workbench: in-page ITI probe fitting. Selecting ITI now
  shows a fitting section in the parameter card (dataset path, qa config /
  style, protocol, folds, val ratio, direction, question limit) with a
  "Fit probe" button; `POST /api/real/fit_iti_stream` (NDJSON) streams
  conversion / activation / per-fold progress into the output card and
  auto-fills the probe path on completion. The fit holds a dedicated lock
  (second fit is rejected) and other real-model calls fail fast with a
  "fitting in progress" message while it runs. Tests:
  `tests/mitigation/test_real_fit_stream.py`.
- Web demo light-service architecture (per the repo-root `MODEL_LIFECYCLE.md`
  light-service-with-subprocess pattern): the demo server no longer holds any weights.
  Every real call (generate / streaming generate / sampling / detection /
  mitigation / ITI fitting) is dispatched by `real_backend.py` — now a pure
  dispatcher — to a fresh `worker.py` subprocess: load → compute → stream
  NDJSON → exit, so GPU memory is released implicitly and immediately when
  the process ends. Workers are serialized behind a lock (one weights copy
  on GPU at a time); the ITI fit keeps its fast-fail semantics against other
  real calls. Cross-call state is CPU-side only: the EigenScore/EffectiveRank
  hidden-matrix cache stays in the server (reused via `sample_key`), and the
  saved ITI probe path + model are recorded for the status display.
  `/api/real/load` becomes a probe (full load in a subprocess, freed on
  exit); `/api/real/unload` is kept as a compatible no-op; the
  `HALLUCINATION_DEMO_IDLE_UNLOAD_MINUTES` escape hatch is gone (nothing
  stays resident). `GET /api/real/status` reports
  `service_mode: "worker"` plus `last_used_at` / `last_probe` /
  `active_runs` / `fitting` / `probe_stale` (the live-mode description
  hints at refitting after a model change; inference-time fingerprint
  validation still guards correctness), and the frontend refreshes the
  mode-bar status immediately when each run finishes. Trade-off: every real
  call pays a cold model load (tens of seconds for a 7B). Tests:
  `tests/web_demo/test_real_worker_mode.py`.

### Changed

- Version check now prefers the official-site proxy
  (`https://trustllm.trustaid.net/api/toolkit/versions/?c=hallucination&v=<local>`):
  the site fetches `versions.json` server-side and counts fetches per component
  and local version (the report doubles as a version distribution), and the
  page falls back to raw.githubusercontent / jsdelivr when the site is
  unreachable. Changelog and Releases links still go to GitHub directly.

## [1.0.0] - 2026-11-08

First public release. Starting with this version the toolkit carries its own
version line inside the monorepo (`hallucination-vX.Y.Z` tags, mirrored in the
repository-root `versions.json`); the web demo shows the version in the
bottom-right corner and nags (dismissible) when a newer release is published.

### Added

- Web demo **tutorial mode** (`web_demo/`): every implemented detection method
  (14) and mitigation method (5)
  is runnable on preset teaching scenarios with
  zero model calls — the toolkit's real scorers and decoding math
  (`dola.jsd`/`apc_mask`/`contrast_logits`, `cad.combine_context_logits`,
  the real CoVe chain) execute on canned data. The UI mirrors the book
  chapter order (white-box → black-box signals → DoLa/ITI → CAD → steering &
  verification) with per-method mechanism panels, baseline-vs-mitigated
  comparison cards, and token-level annotations. New endpoints
  `GET /api/catalog` and `POST /api/method`; the former interactive
  workbench (`POST /api/generate`) was removed together with its tests.
  Tests: `tests/detection/test_web_demo_tutorial.py`.
- Update reminder in the web demo: version pill (bottom-right), highlight +
  changelog dialog when `versions.json` on GitHub advertises a newer release,
  copy-`git pull` guidance, per-version ignore, silent no-network fallback.

### Removed

- **Breaking:** `ReferenceMatchScorer` (`reference_match`) and the deprecated
  `ExactMatchScorer` wrapper. Comparing a response against an external answer
  key is benchmark scoring rather than hallucination detection, so it no
  longer ships as a scorer. Consequently
  `build_blackbox_short_answer_pipeline` lost its `include_reference_match`
  argument, and detection notebook `02` was renamed to
  `02_real_exact_match_consistency_openai.ipynb` (exact-match consistency
  only). `DetectionExample.reference_answer` remains part of the dataset
  schema.

## 0.1.0 (2026-10-26)

Merge of the two former standalone packages into one distribution:

- `hallucination-detection` 0.3.0 → `hallucination.detection`
- `hallucination-mitigation` 0.1.0 → `hallucination.mitigation`

Breaking changes relative to the former packages:

- Import paths changed from `hallucination_detection` / `hallucination_mitigation`
  to `hallucination.detection` / `hallucination.mitigation`.
- `requires-python` raised to `>=3.10` (the former detection package allowed 3.9).
- The mitigation `detect` extra is gone: the detection subpackage ships in the
  same distribution.
- CLI entry points keep their names (`hallucination-detection`,
  `hallucination-mitigation`); module execution moved to
  `python -m hallucination.detection` / `python -m hallucination.mitigation`.
- Single version line for the whole toolkit; one CHANGELOG, one release tag
  scheme (`vX.Y.Z`).

Feature set is the union of both former packages at the versions above; see
[docs/detection.md](docs/detection.md) and [docs/mitigation.md](docs/mitigation.md).

### Detection (from `hallucination-detection` 0.3.0)

- White-box MTP, LNTP, token entropy, experimental EigenScore / effective rank.
- Response-level exact-match, cosine, semantic entropy; sentence-level
  SelfCheck n-gram / BERTScore / NLI; FActScore-style evidence verification.
- P(True), CoVe detector, LLM-as-a-Judge and judge panels.
- Per-method calibration bundles (threshold, Platt/isotonic/temperature,
  ECE/Brier/NLL), offline benchmark runner, `Detector` facade, CLI,
  dataset adapters, 23 tutorials, local web demo.

### Mitigation (from `hallucination-mitigation` 0.1.0)

- DoLa layer-contrast decoding; CAD context-aware decoding with dual KV caches.
- CAA activation steering with JSON/NPZ artifacts; ITI per-head probe steering.
- CoVe verification-and-revision (HF, OpenAI-compatible, callable backends).
- CLI (`run`, `fit-steering`, `fit-iti`, `list-methods`, `list-presets`,
  `doctor`, `benchmark`), model presets, baseline-vs-mitigated comparison.
- Statistical validation: paired win/tie/loss significance (exact
  binomial test, Wilson CI, Holm correction), standard benchmark adapters
  (TruthfulQA generation, NQ-Open, NQ-Swap) with deterministic seeded
  subsampling, and a paired validation study on Qwen2.5-0.5B-Instruct
  (docs/mitigation-validation.md).
