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
- New `hallucination/model_paths.py` (the reference implementation of the repo-root
  `MODEL_SNAPSHOT.md`): a Hugging Face repo ID resolves to the shared `models/<org>/<name>`
  directory. A complete local snapshot (including the flat `models/<name>` layout) is used as
  is; otherwise the first real run downloads it there instead of into the HF cache. Without
  `HF_ENDPOINT` the download goes through the `https://hf-mirror.com` mirror
  (`model_paths.use_default_hf_endpoint()`; an existing setting is kept).
- `GET api/models/resolve?repo=<repo id>`: a directory check that never downloads, used by the
  environment card to show the "already on disk" hint.
- "Validate models" adds an always-passing informational check "Local snapshot" for Hugging
  Face entries: already downloaded to … / not downloaded yet, the first run downloads it to ….
- The environment card shows a source note under each role's source radio; when the Hugging
  Face repo already has a complete snapshot under `models/`, the note becomes "Already on disk:
  <path>; nothing is downloaded again". `env-card.js` and `lang/shared.js` are the copy source
  of these shared files for the other chapters; **other chapters need to sync their copies**.
- Run-phase hints: while a result is being computed, the answer bubble (a line above the sample
  list while sampling; the text next to the timer in the run strip while detecting / mitigating)
  first shows "Loading the model…" and then follows the worker's phases: locating the model,
  download progress (bytes received / total and a percentage; a hint to check the network
  when nothing has arrived 20 seconds after the download started), model ready, loading auxiliary
  models, generating the response / response i / detecting / mitigating. The protocol is the
  worker's `{"status": {"id", "text"}}` block: streaming endpoints pass it through, background
  jobs expose it as the `status` field of `api/real/job`. `resolve_model_path()` gains a
  `progress` callback that reports download progress.
- Environment card copy semantics fixed (repo-root `ENV_CARD.md` §1): when embedded in the hub, the overview's
  model and device / dtype / seed are copied only when the chapter is first opened, on the hub's "reset",
  or after the chapter server restarts; every other load (refresh, switching back) keeps the values saved
  by the chapter's own card. Previously each load overwrote the main model with the overview's, so a model
  chosen inside the chapter was lost on refresh. An overview without a model now falls back to the
  chapter's last value instead of an empty local path. `api/health` gains `started_at` (server start time),
  which the page uses to detect a restart. `env-card.js` is still the copy source of a shared component:
  **other chapters need to re-copy it after this commit**.
- Run log panel (same as the jailbreak toolkit): the former "Samples" panel becomes an
  always-present, collapsed-by-default "Run log" `<details>` that opens automatically when any
  real call starts (generate / sample / detect / mitigate / fit) and lists the worker's log lines
  (`{"log": {"stage", "text", "t", "row"?}}` blocks: model lookup / download / load / ready,
  auxiliary models, sampled responses, detection method, per-sentence risks and verdict,
  mitigation arguments and warnings). The header shows state and elapsed time; "Stop run" calls
  the new `POST api/real/stop_run`, which kills the running worker and cancels queued requests
  (background jobs end as `cancelled`). Logs of non-streaming jobs travel in the `log` field of
  the `api/real/job` poll. The run log panel carries no screen number and does not count (the results panel stays 06).

### Changed

- `GET /api/health` reports `languages` and `default_lang`; validation checks carry a stable
  `id` next to the localized `name`. Routes match on the path without the query string, so
  `?lang=en` does not break them. Requests may set the language explicitly.
- The "Environment settings" card in live model mode no longer locks auxiliary-model inputs
  based on the currently selected method (the "current method does not use this model; input
  is locked" note is gone). The workflow is to validate the models first, generate, and only
  then pick a method, so the NLI / sentence-embedding roles stay editable at all times.
- The `hub_adapter` and the workbench worker (main model, judge model, NLI, sentence
  embeddings) look for a complete snapshot under `models/` before loading weights; the worker's
  download log goes to stderr so it never mixes into the NDJSON protocol stream.
- The local-model dropdown scans two levels (`models/<name>` and the `models/<org>/<name>`
  other chapters download to) and lists complete snapshots only; the local-path placeholder is
  now `…/models/<org>/<name>`.
- The workbench gains an "Idle release" setting (in the environment settings row, default `0`,
  in minutes). `0` keeps the previous behaviour: every real call runs in its own worker
  subprocess, which exits and frees GPU memory as soon as the call ends. With a value greater
  than `0`, a worker that finishes a call normally stays alive and the next call with the same
  configuration reuses the loaded weights (the seed is re-applied per request); it is released
  automatically N minutes after the model finished loading (a fixed window: later calls do not
  extend the countdown; if it expires while an experiment is running, the release happens right
  after that experiment). The process
  also ends when the model, device, dtype, auxiliary models or UI language change, when a call
  fails, on "Stop experiment", and when the service exits. A "Free GPU memory · m:ss" button
  with the countdown appears at the far right of the mode bar and releases immediately when
  clicked (disabled while an experiment is running; the backend refuses as well, and the countdown
  keeps ticking on the disabled button).
  `POST api/real/config` accepts `idle_unload_minutes` (0–525600, decimals allowed; lowering it
  past the already elapsed time releases at once, and setting it back to `0` releases an
  idle worker at once); `POST api/real/unload` is now a real release instead of a compatible
  no-op; `GET api/real/status` adds `idle_unload_minutes`, `unload_at` and `worker_pid`, and
  `loaded` is true while a worker is resident (`service_mode` stays `"worker"`). The value is
  kept in the chapter's own browser key `envcard.hallucination.idle.v1` and is never sent to
  the hub as part of `common`. Tests: `tests/web_demo/test_real_worker_mode.py`.
- The preset replay's FActScore now verifies a longer answer that splits into several atomic
  facts (the hallucinated theme follows the textbook example — size / diet / habitat: one
  supported, two contradicted; the faithful theme has three supported facts). Its "Detection
  process" is no longer a single verification table but three steps plus a summary: break into
  atomic facts → retrieve from the knowledge source (each fact's candidates ranked by
  similarity) → NLI evidence verification (the deciding evidence with P(entail) /
  P(contradict) / P(neutral)) → aggregate the score (FActScore = supported / atomic facts,
  risk = 1 − FActScore). The answer and its atomic facts live in the content pack under
  `scenarios.json` → `detection_factscore`; the evidence corpus and the offline NLI
  contradiction pairs were extended accordingly. The themes in `demo.json` carry
  `method_responses`: when the selected method verifies another answer than the record's, the
  page first replays that answer into the chat and then runs, so the chat bubble, the result
  card and the process blocks show the same text. The FActScore risk of the hallucinated theme
  therefore moves from 1.0 to 0.667 (1 − 1/3), and the pinned value in
  `tests/web_demo/test_content_packs.py` was updated. The live workbench's FActScore blocks
  follow the same structure (split into sentences → retrieve → verify → aggregate) and state
  that the live mode splits sentences without calling a model to break out atomic facts. The
  method-principle text now describes three steps.
- `FActScoreScorer` records the retrieved candidates of every atomic fact (title, snippet,
  similarity) in `metadata["candidates"]`, which the retrieval step displays.

### Fixed

- An f-string in `web_demo/presets_detection.py` had a backslash inside its expression part,
  a syntax error on import under Python < 3.12 (the package declares `requires-python >= 3.10`);
  the value is now built before the f-string, with unchanged output.
- `web_demo/static/preset.js` referenced a `hlRenderVizBlock` that no longer existed, so
  `window.HLViz` was never exported and the live workbench's "Detection process" blocks did
  not render at all; the function is restored (one framed block each, with step badges).
- The step-number prefix regex contained Chinese characters; it now comes from the dictionary
  key `preset.step.pattern`, and the repository-level "no hardcoded Chinese in logic files"
  check passes again.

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
