# TrustLLM Demo Hub

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-167E82)](LICENSE)

[中文版](README.md) · [Textbook and quick start](../README.en.md) · [Changelog](CHANGELOG.en.md)

Hub brings the seven companion toolkits for Chapters 2–7 of *Trustworthy LLM* into one browser window. Choose a model, device, precision, and random seed on the overview page. Open a chapter to run experiments in its own workbench. Hub handles installation, service management, and access through one port. Each toolkit also runs independently.

For a classroom demonstration, start with a preset where available. AlignLLM and UnlearnLLM run real training jobs. For scripted experiments, see [reproducible runs](#reproducible-runs).

## 1. Chapter toolkits

| Chapter | Toolkit | Experiments | Conda environment | Default port |
|---|---|---|---|---|
| 2. Dataset watermarking | [DataMark](https://github.com/ZJU-TrustAID/DataMark) | Embed watermarks, fine-tune a model, and detect signals | `datamark` | 8785 |
| 3. Jailbreak attacks | [JailLLM](https://github.com/ZJU-TrustAID/JailLLM) | Compare baseline responses with 11 manually designed, model-generated, or optimization-driven methods | `jailllm` | 8784 |
| 4. Safety alignment | [AlignLLM](https://github.com/ZJU-TrustAID/AlignLLM) | Train with SFT, DPO, or an RLHF pipeline from SFT through reward modeling to PPO | `alignllm` | 8786 |
| 5. Machine unlearning | [UnlearnLLM](https://github.com/ZJU-TrustAID/UnlearnLLM) | Combine forgetting and retention objectives, train, and evaluate TOFU or MUSE separately via CLI or Python | `unlearnllm` | 8793 |
| 5. Guardrails | [GuardLLM](https://github.com/ZJU-TrustAID/GuardLLM) | Audit inputs, outputs, or both and inspect category scores and explanations | `guardllm` | 8782 |
| 6. Hallucination detection and mitigation | [HalluLLM](https://github.com/ZJU-TrustAID/HalluLLM) | Use white-box, black-box, and evidence-based detection and compare DoLa, CAD, ITI, and CoVe | `hallullm` | 8781 |
| 7. Text watermarking | [MarkSec](https://github.com/ZJU-TrustAID/MarkSec) | Generate, remove, and detect watermarks and compare the visual results | `marksec` | 8783 |

## 2. Installation and startup

Start in the TrustLLM repository root with Git and Conda available. Hub uses FastAPI, Uvicorn, PyYAML, and HTTPX. It runs without PyTorch or a GPU. Each chapter has its own environment for model dependencies.

```bash
cd hub
conda create -n hub python=3.11 -y
conda activate hub
python -m pip install -e '.[dev]'
cd ..
python hub/start.py
```

Open the [English overview](http://127.0.0.1:8680/?lang=en). For a remote host, forward only the Hub port with `ssh -L 8680:127.0.0.1:8680 user@server`.

On first use, Hub clones the selected repository alongside `hub/` and runs the chapter's `setup.sh` if its environment is missing. Follow the status bar and installation log. For private repositories, configure Git read access for the account running Hub.

The `chapter_sources` mapping specifies repository URLs, branches, and destination directories. Before download, Hub displays cards from `hub/catalog/<toolkit>/chapter.yaml`. An existing chapter checkout takes precedence. Hub keeps logs and results in `workspace/` and ignores chapter copies placed there.

### Shared resources and local settings

Hub defaults to `models/` and `datasets/` in the repository root. Set the following variables to absolute paths to reuse existing resources. Chapter processes inherit both variables.

```bash
conda activate hub
export TRUSTLLM_MODELS_ROOT="$PWD/models"
export TRUSTLLM_DATASETS_ROOT="$PWD/datasets"
mkdir -p "$TRUSTLLM_MODELS_ROOT" "$TRUSTLLM_DATASETS_ROOT"
python hub/start.py
```

See each toolkit's README for dataset formats, model requirements, and extra caches. For a temporary port change, run `python hub/start.py --host 127.0.0.1 --port 8683`.

For persistent settings, create or edit the untracked `hub/hub.config.local.json`. Preserve any existing entries.

```json
{
  "host": "127.0.0.1",
  "port": 8683,
  "conda_bin": "conda"
}
```

Restart Hub after editing. You can supply an absolute executable path for `conda_bin`. Other settings include `workspace_dir`, `frontend_ports`, and `max_concurrent_runs`. Local settings replace matching top-level keys, so supply the complete mapping when overriding `chapter_sources`.

## 3. Updates

Hub and the chapter toolkits have independent Git histories. Update each component separately.

After pulling new code, the Hub and HalluLLM one-click updaters install dependencies in the current service environment before restarting. If installation fails, check `trustllm-update-dependencies.log` in the repository's Git directory and retry the update. A retry can finish a pending installation even after the pull succeeded. Otherwise, unchanged code skips installation. The timeout is 30 minutes. Errors leave any code and dependency changes in place.

To update manually, run these commands from the TrustLLM root. The last two commands illustrate updating an installed chapter.

```bash
conda activate hub
git pull --ff-only origin main
python -m pip install -e ./hub

git -C HalluLLM pull --ff-only origin main
bash HalluLLM/setup.sh
```

Restart the affected services. See the [download and update lifecycle (Chinese)](docs/toolkit-lifecycle.md).

## 4. Choosing a model

| Source | What to enter | How Hub uses it |
|---|---|---|
| Local path | An absolute directory, a path starting with `~/`, or a repository-relative path | Checks `config.json` and `tokenizer_config.json` in place. Weights stay where they are. |
| Hugging Face | A repository ID such as `Qwen/Qwen2.5-7B-Instruct` | Checks `models/<org>/<name>`, then `models/<name>` before startup or a run. Hub passes a complete local copy to the chapter. Otherwise the chapter downloads weights on first use under `models/<org>/<name>`. |
| OpenAI-compatible API | Base URL, name of the environment variable holding the key, and model name | Available for supported methods such as the HalluLLM OpenAI detection backend and CoVe. Chapters 4 and 5 require local weights. |

Set separate model roles such as GuardLLM's guard and target in the chapter's environment panel. Embedded workbenches inherit the shared settings and send edits back to Hub. XGuard models also require an `id2risk` label mapping.

## 5. Working with chapters

1. On the overview, choose a model source, enter its location, validate the model, and set device, precision, and seed.
2. Open a chapter card or select a toolkit in the sidebar. The chapter's own interface appears in an iframe.
3. Choose methods and experiment parameters inside the workbench. Switch chapters freely. Hub keeps each open workbench alive, including conversations, forms, and pending requests.

| Control | Effect |
|---|---|
| **Start** | Starts the service in its Conda environment. Chapters with `frontend.autostart: true` start when opened. Simultaneous requests for the same chapter share one launch. Start GuardLLM manually. XGuard and Qwen load on demand. |
| **Stop** | Stops a Hub-managed service and removes the frame. Unsaved forms and conversations are lost. Files on disk remain. The control is disabled for externally managed services. |
| **Reset** | Reloads only your current frame. The service and other chapters keep running. |

Refreshing the whole page or switching languages recreates all workbenches while leaving service processes running.

### Reproducible runs

Use `POST /api/yaml` to generate a manifest-based configuration with `version`, `chapter`, `toolkit`, `common`, `models`, and `chapter_params`. Save the YAML and run the chapter adapter directly, for example from the HalluLLM checkout.

```bash
conda run -n hallullm python -m hallullm.hub_adapter --config experiment.yaml --output-dir ./out
```

Alternatively, `POST /api/runs` starts a subprocess. Visit `run.html?session=<session_id>` for logs and results. Hub stores `config.yaml`, `run.log`, `result.json`, and any reports under `workspace/sessions/<session_id>/`. These endpoints are available programmatically. The browser focuses on the chapter workbenches.

## 6. Repository layout

```text
hub/
├── start.py, pyproject.toml, hub.config.json
├── catalog/                  # Chapter manifests before installation
├── src/trustllm_hub/
│   ├── app.py                # FastAPI routes and static files
│   ├── registry.py           # Manifest discovery, validation, and expansion
│   ├── schema.py             # Experiment YAML validation
│   ├── model_source.py       # Model files and role requirements
│   ├── runner.py             # Subprocesses, logs, cancellation, and timeouts
│   ├── chapter_server.py     # Launch, health checks, reuse, and shutdown
│   ├── sessions.py           # Session storage and state
│   └── static/               # Browser shell and run viewer, no build step
└── tests/                    # Python tests and Chromium regression scripts

<chapter>/
├── chapter.yaml
├── chapter.en.yaml
├── setup.sh
└── src/<package>/hub_adapter.py
```

## 7. Integrating a chapter

Create a chapter directory under the repository root. Hub discovers its `chapter.yaml` at startup. Use a stable lowercase toolkit identifier with letters, digits, underscores, or hyphens. The optional `name` is the display name. The following example illustrates a local toolkit.

```yaml
chapter: 7
title: Content provenance
toolkit: provenance
name: Provena
version: 1.0.0
enabled: true
brief: Embed and detect watermarks.
setup:
  conda_env: provenance
  script: setup.sh
  timeout: 7200
frontend:
  mode: proxy
  autostart: true
  server:
    command: ["{conda}", "run", "-n", "provenance", "python", "web/server.py", "--port", "{port}"]
    port: 8794
    ready_path: /api/health
backend:
  command: ["{conda}", "run", "-n", "provenance", "python", "-m", "provenance.hub_adapter",
            "--config", "{yaml}", "--output-dir", "{output_dir}"]
  timeout: 3600
models:
  - role: default
    title: Main model
    accepts: [local_path, hf, api]
    default: {source: hf, repo: "org/model"}
params:
  - {key: action, type: enum, options: [embed, detect], default: detect, title: Action}
results:
  primary: report.md
```

Use relative paths such as `styles.css` and `api/health` so resources work both standalone and under `/proxy/{toolkit}/`. Include model settings in the chapter UI. See HalluLLM's [environment panel](https://github.com/ZJU-TrustAID/HalluLLM/blob/main/web_demo/static/env-card.js). Omit the server section for a toolkit without a web server.

Implement `hub_adapter` in the package. Read the shared YAML from `--config`, validate the chapter parameters, and write `result.json` under `--output-dir`. A report can include Markdown, tables, or code blocks.

```json
{
  "status": "succeeded",
  "summary": "Watermark detection completed.",
  "blocks": [{"type": "markdown", "title": "Results", "content": "See the report."}],
  "artifacts": [{"name": "report.md"}],
  "data": {}
}
```

Commands can use `{conda}` for the configured Conda executable, `{python}` for Hub's interpreter, `{yaml}` and `{output_dir}` for runs, and `{port}` and `{config}` for the frontend port and rendered configuration. Set `enabled: false` to mark an unfinished chapter.

### 7.1 Automatic environment setup

Before starting a frontend or run, Hub checks `setup.conda_env` with `conda env list`. If missing, Hub runs `bash setup.sh` in the chapter directory. A per-chapter lock prevents concurrent installations. Follow the status bar, `workspace/frontend_servers/<toolkit>.log`, or the session's `run.log`.

On Linux and macOS each installation can use a temporary pip index on `127.0.0.1`. Environments resolve dependencies independently. Downloads of a wheel with the same URL and SHA-256 digest share one verified copy. Different wheels download concurrently.

- Hub supports PyPI and unauthenticated HTTPS Simple HTML mirrors. Eligible wheels must have SHA-256 hashes and come from the same origin or `files.pythonhosted.org`. Source archives, extra indexes, explicit alternate sources, Conda packages, and weights follow their usual download paths.
- Hub checks `workspace/package_cache/` and pip's `http-v2` cache. It verifies temporary files before publishing them. Locks expire on process exit and the next request cleans up abandoned temporary files. After installation, Hub evicts least recently used wheels above 20 GiB by default. You can delete the cache when no installation is active.
- Index precedence is `PIP_INDEX_URL`, the `install` section's `index-url`, the `global` section's `index-url`, then PyPI. Hub reads system and user pip settings without modifying them. On macOS it checks `~/Library/Application Support/pip/` before `~/.config/pip/`.
- Only installation subprocesses use the temporary index. Hub respects pip cache and timeout settings. The default pip timeout is 1,800 seconds for large file verification. Upstream reads time out after 30 seconds. Cache failures fall back to direct requests. Authenticated indexes, custom certificates, pip proxies, explicit `PIP_CONFIG_FILE` settings, and unreadable configurations use native pip.
- Search logs for `[hub-cache]` to see configuration and fallback reasons, or `[hub-wheel]` to trace downloads, waits, and reuse. Set `HUB_PACKAGE_CACHE=0` to disable coordination. Manual setup scripts run independently.

### 7.2 Setup script checklist

Use [HalluLLM/setup.sh](https://github.com/ZJU-TrustAID/HalluLLM/blob/main/setup.sh) and its [manifest](https://github.com/ZJU-TrustAID/HalluLLM/blob/main/chapter.yaml) as examples.

1. Declare the environment name, script path, and timeout under `setup`. Read `HUB_CONDA_ENV` in the script so both names agree.
2. Check `command -v conda`. Use `set -euo pipefail` so failures reach Hub, which displays the end of the log.
3. Create only the declared environment. Reuse it on manual reruns and install missing dependencies. Hub checks that the environment exists after setup.
4. Include all chapter-specific steps, including editable installs, Git dependencies, and resources. Optional overrides such as `HUB_PYTHON_VERSION` and `HUB_EXTRAS` can customize installation.

Test the manual path with `bash HalluLLM/setup.sh` or the equivalent for your chapter. Click **Start** to verify environment reuse. Test automatic installation in a fresh environment.

## 8. How Hub works

- **Languages.** The language switch and `?lang=en` persist in `localStorage["hub.lang.v1"]`. The shared runtime uses `static/lang.js`, dictionaries in `static/lang/`, `data-text*` attributes, and `t()` or `tf()`. Hub validates `chapter.en.yaml` overlays at startup. `GET /api/chapters` returns localized fields. `static/lang/chapters.en.js` provides fallback translations. Each chapter handles its own language parameter.
- **One port.** The browser reaches Hub on port 8680. The same-origin proxy serves chapter interfaces under `/proxy/{toolkit}/` and handles `frame-ancestors`. The chapter services listen on loopback. Override ports with `frontend_ports`. Hub can reuse a healthy listener and returns a 503 help page for an unavailable service.
- **Isolation.** The manifest selects the subprocess and Conda environment. `max_concurrent_runs` defaults to 1. Model dependencies stay in the chapter environments.
- **Shared settings.** Chapter panels store edits in `hub.env.{toolkit}.v1` and send `{type: "trustllm-hub-env", common, models}` via `postMessage`. Each chapter controls its own experiment parameters.
- **Navigation.** The shell uses `history.pushState` between `/` and `/?toolkit=x`. It hides inactive frames in their `.embed-slot` containers. Reset reloads a frame with `?reset=1`. Each chapter decides whether to clear local drafts. Old `chapter.html?toolkit=x` links redirect to the current route.
- **Experiment configuration.** Adapters validate `chapter_params`. The chapter field can be a range such as `"4-5"` for a toolkit spanning multiple chapters.

## 9. Tests

From the repository root, activate the Hub development environment and run the CPU-only tests.

```bash
cd hub
python -m pytest tests -q
```

For the browser regression test, use a dedicated running Hub, Node.js 22 or later, and Chromium. The script starts and stops DataMark. It checks chapter switching, reset, stop, redirects, and page reloads via the Chrome DevTools Protocol. Override `HUB_TEST_URL` and `CHROMIUM_PATH` as needed.

```bash
node tests/shell_persistence.browser.mjs
```

## 10. Operational limits

- GuardLLM starts and stops model subprocesses for each full one-off run. For repeated audits, use the persistent workbench.
- Restart Hub after editing a manifest so it can rescan the chapter directories.
- Everyone connected to a chapter service shares it. **Stop** affects all connected users. **Reset** affects only your own frame.
- Keep services on `127.0.0.1` and use SSH forwarding for remote access. Avoid exposing the server directly to the public internet.

## License

The code is available under the [Apache License 2.0](LICENSE) except where otherwise stated. Third-party code, models, and datasets retain their own licenses. The textbook uses [CC BY-NC-ND 4.0](../LICENSE-CC-BY-NC-ND). See each toolkit repository for its licensing terms.
