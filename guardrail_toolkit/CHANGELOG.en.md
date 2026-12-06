# Changelog — Safety Guardrails

## [Unreleased]

- Run interactive XGuard in an owned, lazy subprocess; idle/manual release now reclaims CUDA contexts as well as weights. Preserve per-model devices, idle timers, native audit results and streamed explanations; verify crash/timeout cleanup, owner exit, device switching and real GPU release.

- Resolve both guardrail and generator models through shared complete snapshots, including legacy paths; defer downloads until loading and recheck completeness. Add two-level model listings, source hints and download progress. Keep chat height stable when expanding environment settings.

- Match hallucination chat sizing after viewport and environment/settings changes, while preserving initial replay/live heights, equal side panels and internal message scrolling.

- Keep audit messages compact with stage and verdict only; stream explanations exclusively into the lower explanation panel. Match hallucination initial chat heights (474px replay / 424px live) with internal scrolling.

- Simplify the guard title and provide defaults for local paths and Hugging Face repositories; remember edited values separately for each source.

- Use advisory XGuard guidance with the original source controls: local dropdown/manual paths and editable Hugging Face repositories. Remove model/version/path allowlists and template fingerprint restrictions while retaining original format checks and GPU lifecycle settings.

- Keep the guardrail model fixed while restoring local weights / official Hugging Face checkpoint selection. Validate new local paths against the supported architecture, labels and audit template; pin the remote repository ID.

- Show YuFeng-XGuard-Reason-8B as a fixed guardrail with editable GPU and idle timeout controls. Configuration and validation endpoints reject changes to the deployed guard weights; stale browser model selections are replaced by the service configuration.

- Restore dynamic/static audit controls only in live mode, including standalone input or supplied-output checks. Release safe generated fragments with a truncation notice; unsafe or unknown audit results remain blocked.

- Show actual guardrail/generator loading states separately from inference. For safe but truncated answers, show an incomplete-answer status and the original release reason instead of an unsafe-block presentation.

- Keep result and explanation cards separate, with concise verdicts, categories and actions and collapsed scores. Show generation as progress only; only input/output audits are selectable.

- Add circular stage selectors to expand/collapse messages and synchronize their results and explanations; streaming continues without overriding manual history selection.

- Add Chinese/English UI, environment controls, API documentation and Hub reports. Embedded pages follow Hub language.
- Localize requests and retain the submission language for asynchronous audits. Risk codes map to packaged display dictionaries.
- Add five English cases recorded with real XGuard and Qwen models. Language-specific content packs retain request hashes, raw outputs and model configuration.
- Size buttons and mode controls for English text. Replay does not invoke inference endpoints.

## [1.0.2] - 2026-11-23

- Add one-click updates for clean official main-branch checkouts, with automatic service restart.
- Report anonymous installation IDs and version changes for update statistics.

## [1.0.1] - 2026-11-22

- Add real model recordings, offline replay, separate replay/live histories and reproducible capture scripts.
- Add environment controls with separate GPU bindings, deferred model switching and Hub configuration synchronization.
- Retry temporary asynchronous polling failures.
- Load models on demand and unload idle XGuard/Qwen models after 30/15 minutes by default.
- Add lifecycle status and manual unload endpoints; preserve external-service ownership.
- Share vLLM process management and clean up workers after failed startup or shutdown.
- Prefer the website version proxy, with GitHub and jsDelivr fallbacks.

## [1.0.0] - 2026-11-08

- Initial release of the XGuard input/output safety audit workbench.
