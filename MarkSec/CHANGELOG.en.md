# Changelog

## Unreleased

- Add optional worker residency with a fixed unload countdown and a manual release button. The default 0 releases the worker after each real request; stopping a request or shutting down the service also releases it.
- Reuse complete HuggingFace snapshots from `models/<org>/<name>` before downloading on a real model load; add read-only local model and resolution endpoints.
- Add the idle-release duration setting and local-snapshot hint to the MarkSec environment card.
- Align Hub configuration copying on first open, reset, and service restart; expose `started_at` from the health endpoint while preserving the current card styling.
- Close worker stdin immediately after dispatch in the default release mode, include interface language in the worker fingerprint, and keep workers in the Hub service process group.
- Add bilingual idle-release errors, a default HuggingFace mirror, and model-download progress in the existing status area.

- Add zh/en switching for the MarkSec workbench, environment card, recorded replays, examples, presets, and detection explanations.
- Add English chapter metadata for the TrustLLM Hub.
- Fill missing English recorded replay combinations.
