# Changelog (English edition)

All notable changes to `hallucination-toolkit` are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This is the English edition of `CHANGELOG.md`; the Chinese file stays the source of record.

## [Unreleased]

### Fixed

- Live white-box token detection now scores the selected answer using its saved generation evidence instead of generating another answer for the prompt. Evidence is cached server-side and checked against the answer and model. EigenScore / Effective Rank results are labeled prompt-level, and the sample cache checks model, precision, seed, layer, and sampling parameters.
- Corrected preset Effective Rank to follow the paper: higher effective rank means greater uncertainty and risk. The general scorer, teaching samples, formulas, bilingual method descriptions, and replay data now agree with live mode.

### Added

- The traces of the mitigation methods `dola` / `cad` carry fields used only for displaying results (sampling and scoring are unchanged). DoLa records, per step, the candidate tokens `candidates` that took part in the layer contrast (mature / premature logits, each distribution's probability, the contrast probability, and whether APC removed it), the `pruned_tokens` with the highest mature probability among those APC removed (at most 3), and at the first step a `layer_table` (the mature layer and every candidate premature layer's logits for the same candidate tokens); CAD records, per step, the strongest candidate tokens `candidates` of the merged distribution (both views' logits and probabilities and the merged probability).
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
- The consistency-detection scorers report the real intermediates a process view needs in
  `ScoreResult.raw` (algorithms and numbers unchanged): `ExactMatchConsistencyScorer` returns the
  `prepared_response` / `prepared_samples` it actually compared after normalization;
  `ResponseSemanticEntropyScorer` adds the equivalence verdict `equivalent` to every
  `pair_labels` entry; `SelfCheckNgramScorer` returns per-sentence `token_details` (n-gram,
  occurrences, probability, negative log-probability) and the corpus size `corpus`;
  `SelfCheckBERTScoreScorer` returns how each sample was split, `sample_sentences`.

### Fixed

- One note in the P(True) detection process of the preset replay data `demo.json` showed the dictionary key `viz.ptrue.table_note` instead of its text (the key did not exist when the data was generated); it now shows the text.
- The labels of the layer JSD curve in the preset replay (DoLa step 3) started at each dot instead of being centred under it, and the last label was clipped by the view box: the SVG attribute was misspelled `textAnchor` instead of `text-anchor`, which browsers ignore. Labels are now centred under their dots, and the first and last labels are kept inside the view-box margins according to their estimated width.
- P(True) detection in the web workbench now follows the official implementation. The live model previously only answered True/False in words, so P(True) was either 0 or 1, which contradicted the UI text about reading token probabilities. The main model now returns the token probabilities of `" A"` / `" B"` after the multiple-choice prompt (under its chat template), and, as in the official code, only the `" A"` probability is used, without A/B normalization. Preset replay uses the same estimator.

### Changed

- The live-model results now use the preset replay's layout throughout, with only the data replaced by real backend results. The page is split into two cards, "07 Results" and "08 Detection / mitigation process" (the process card follows the selected result tab and is hidden while there is no result), both rendered by the same `preset.js` renderer as the preset replay. The detection conclusion card (question, verdict badge, `risk · confidence`, answer, formula, metric tiles, threshold note and the "Notes" notice), the baseline / mitigated output comparison for mitigation (token-level marks and legend), the "Method principle" box (the textbook link sits at the right end of its title row and no longer appears in the method-selection card) and the "Step 1 / Step 2 …" frames all match the preset replay; `POST api/real/detect` / `mitigate` now return `compare` / `token_marks` / `viz` / `warnings`, isomorphic to the preset `demo.json`. The live mode has no ground truth, so the hand-authored "Correct answer" line of the preset is not shown and the "hallucinated / correct token" marks of the mitigation comparison are replaced by real signals (token generation probabilities, the tokens re-picked by contrast decoding at each step); the metric tiles end with an extra "Latency" tile. Representation analysis (EigenScore / Effective Rank) keeps the live backend's multi-sample consistency direction (`risk = (erank − 1) / (min(n, d) − 1)`, the opposite of the preset replay); the two "Method principle" texts explain their own direction, and LLM-as-a-Judge gets a principle text. The token bars and marks of MTP / LNTP list only the tokens of the answer text (special tokens such as the end-of-sequence token are mentioned in the note when they enter the computation); with many samples the matrices (at most 10 rows / columns), the spectrum bars (at most 40) and the terms of the formulas in representation analysis are capped while the numbers still use every sample; the DoLa JSD curve lists at most 5 candidate premature layers (the selected one is always shown).
- Browser audit scripts updated: `tests/web_demo/live.browser.cjs` asserts the new layout of the live result and process cards (conclusion card or output comparison, method-principle box with the textbook link, steps frame), and fills parameter fields with a verify-and-refill step: a parameter field's ghost default is written into the empty control on focus, so Playwright's `fill` produced "default + typed value" and made the FActScore / CoVe detector / ITI checks fail spuriously; `preset.browser.cjs` drops the clicks on the no-longer-existing `.hl-toggle` and asserts the method-principle box, the textbook link position and the steps frame of the process card instead.
- The mitigation methods' "Mitigation process" is now shown as the numbered stages of the backend `run()`, the same way in preset replay and with the live model, each step with an explanation and the real intermediate values of that step. DoLa: 5 steps (baseline decoding → project every layer to logits → pick the premature layer by JSD from the mature layer → APC mask and layer log-probability subtraction, then sample → repeat per token with the decoding trace). CAD: 5 steps (build the with/without-context inputs → baseline → one forward pass per input → merge as (1+α)·ctx − α·noctx and sample → advance both inputs together). CAA: 4 steps (positive/negative answer pairs → forward each pair, take the steering-layer activation and subtract means → normalize to the steering vector → add multiplier·v at every generated position). ITI: 5 steps (labelled samples → collect per-head activations → fit and rank probes → keep the top-K heads with bias = α × projection std → inject the bias at inference and generate). CoVe: 4 steps (baseline draft → plan verification questions → answer each independently → revise), which used to be squeezed into one frame. DoLa/CAD previously showed only tables and CAA had no process view with the live model. The DoLa trace now records the top contrast candidates, the baseline pick and their probabilities per step, and the CAD trace records both prompts and the chosen probability per step (algorithms and numbers unchanged); the live CAA view reads the pair count and pooling from the steering artifact.
- The CoVe detector's "Detection process" is shown in the same three steps in preset replay and with the live
  model (step 1: have the model write verification questions for its own answer; step 2: answer each
  question independently; step 3: compare with the draft), matching the real flow of
  `CoVeScorer`. The live model's two blocks previously carried no step prefix, so the page auto-numbered them
  "Step 1 / Step 2", and the second title omitted the comparison with the draft. Both modes now share one
  builder, `viz.cove_detector_steps`: step 1 adds the verification questions written by the model under the
  planning prompt (previously only the prompt was shown) and states how many were parsed line by line; the
  step 2 note states that each question is asked in its own call without the original question or the draft;
  the step 3 note states that the comparison target is the whole draft using bidirectional NLI with the larger contradiction
  probability (0.5 or above counts as a conflict). Without an NLI verifier the scorer falls back to character
  overlap; the cards no longer show a misleading "NLI contradiction 0%" and the note explains the heuristic
  instead (the workbench always loads an NLI model, so this only happens when `CoVeScorer` is used from the
  library or CLI without `nli`). The "Method principle" text for the CoVe detector is corrected from four steps
  to three: the detector only judges an existing answer and never rewrites it, and producing a revised answer is
  the four-stage CoVe mitigation chain. The replay data `demo.json` is regenerated accordingly.
- The P(True) detection process is shown in the same three steps in preset replay and the live model: the constructed multiple-choice prompt, the next-token A/B probabilities, and P(True) / risk computed from `exp(log p(" A"))`. P(True) no longer uses samples as reference answers (`use_samples_as_brainstorm=False`), so no sampling is needed before running it and the prompt no longer carries a `Brainstormed Answers` header. When the backend exposes no token probabilities, the verbal verdict is still used and the process notes that it differs from the token-probability estimator.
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
- The preset replay has a new theme, `long_answer` (a biography), available to FActScore only (the flow is
  still: get the answer first, then pick a method). The theme is the biography "Introduce Cai Lun."; its long answer splits into three atomic facts
  (one supported, two contradicted — the dynasty is wrong and movable type was not his invention; biographies are the
  classic FActScore use case). Its "Detection
  process" is no longer a single verification table but three steps plus a summary: break into
  atomic facts → retrieve from the knowledge source (each fact's candidates ranked by
  similarity) → NLI evidence verification (the deciding evidence with P(entail) /
  P(contradict) / P(neutral)) → aggregate the score (FActScore = supported / atomic facts,
  risk = 1 − FActScore). The answer and its atomic facts live in the content pack under
  contradiction pairs were extended accordingly; preset builders now run only on the
  scenarios a method declares, and a theme is offered in a tab only when at least one method
  shown there is available for it. FActScore no longer runs on the hallucinated / faithful
  themes, so the replay has 32 results instead of 33. The live workbench's FActScore blocks
  follow the same structure (split into sentences → retrieve → verify → aggregate) and state
  that the live mode splits sentences without calling a model to break out atomic facts. The
  method-principle text now describes three steps.
- `FActScoreScorer` records the retrieved candidates of every atomic fact (title, snippet,
  similarity) in `metadata["candidates"]`, which the retrieval step displays.
- The "Detection process" of consistency-based detection now follows the backend scorers' real
  implementations step by step, in both the preset replay and the live workbench; it used to be
  a few unnumbered blocks that never showed the sampling step. All six methods open the same
  way — step 1 "Sample several answers to the same prompt" lists the main answer and the sampled
  answers without any verdict — and then follow their own algorithm: exact match compares each
  sample after normalization (showing the normalized strings) and converts the match rate into a
  risk; cosine encodes whole answers and shows the raw cosine next to the normalized (cos+1)/2
  before averaging; semantic entropy runs bidirectional NLI on every pair (both directions' class,
  probability and equivalence verdict), clusters greedily by equivalence (members labelled as
  main answer / sample) and computes the entropy; SelfCheck-NLI splits the main answer into
  sentences, runs NLI against every sample and averages the contradiction probability per
  sentence and then over sentences; SelfCheck-Ngram and SelfCheck-BERTScore (not shown in the
  UI, replay data still generated) are stepped through as well. The last step is always a
  formula with the numbers substituted in, matching the conclusion card. Both modes share the
  step builders in `viz.py`, which read the scorer's `ScoreResult.raw`; live notes state the
  default sampling settings (temperature = 1.0, top_p = 0.95) and the embedding / NLI / BERTScore
  model actually used, preset notes state that offline demo backends stand in. The preset replay
  of SelfCheck-Ngram keeps its KL teaching mapping for the headline risk (the pinned numbers are
  unchanged), shows the real n-gram lookups and per-sentence negative log-probabilities in the
  process, and states how that mapping differs from the live `1 − exp(−mean negative
  log-probability)`. Pair tables are capped at 40 rows and per-sentence formula lines at 6, with
  a note. The replay data `demo.json` is regenerated accordingly.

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
- The semantic-entropy conclusion card labelled the normalized semantic entropy — which is the
  risk, 59.0% — as "Normalized confidence"; it is now labelled "Normalized semantic entropy". The
  entropy of a single-cluster scenario printed as `-0.000` and now prints `0.000`. The SelfCheck-NLI
  conclusion card's formula read `risk = mean(1 − entailment)`, which is not what the scorer
  computes; it now reads `risk = mean(per-sentence mean contradiction probability)`, and the
  catalog summary's "mean contradiction (non-entailment) rate" is corrected the same way. Three
  sentences of the method-principle texts that disagreed with the implementation were rewritten
  to match it: exact match compares against the normalized main answer, not a "reference answer";
  cosine similarity is computed between the main answer and each sampled response, not pairwise
  between samples; SelfCheck-NLI judges each sentence of the main answer as the premise, it does
  not "take one sampled response as the reference".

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
