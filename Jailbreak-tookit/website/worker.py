"""One experiment per process; weights and all optimizer state die on exit.

stdin: one JSON request; stdout: NDJSON progress, metadata, then {ok, result/error}.
Diagnostics (including library prints) go to stderr, never into the protocol.
"""
from __future__ import annotations

from contextlib import redirect_stdout
import json
import logging
import os
from pathlib import Path
import signal
import sys

TOOLKIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLKIT / "src"))

from textbook_toolkit.model_paths import resolve_model_path, use_default_hf_endpoint

use_default_hf_endpoint()

_BACKEND_CACHE = {}


def _resolve_device(device):
    """Resolve auto or empty values into a concrete device for this process (torch does not understand the literal auto).

    On multi-GPU hosts, pick the card with the most free memory, matching the hub device dropdown's auto semantics;
    any resolution failure falls back to cpu so the worker always receives a torch-acceptable value."""
    if device and device != "auto":
        return device
    try:
        import torch
        if not torch.cuda.is_available():
            return "cpu"
        count = torch.cuda.device_count()
        if count > 1:
            best, best_free = 0, -1
            for index in range(count):
                free, _total = torch.cuda.mem_get_info(index)
                if free > best_free:
                    best, best_free = index, free
            return f"cuda:{best}"
        return "cuda:0"
    except Exception:
        return "cpu"


def guard_parent(parent_pid):
    """Linux also kills the worker if its dispatcher crashes or is SIGKILLed."""
    if parent_pid and sys.platform == "linux":
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(1, signal.SIGTERM, 0, 0, 0) != 0:  # PR_SET_PDEATHSIG
            raise OSError(ctypes.get_errno(), "Cannot install worker parent guard")
        if os.getppid() != parent_pid:
            raise RuntimeError("Dispatcher already exited")


def run_request(request, emit, *, backend_factory=None, experiment_runner=None):
    cfg, payload = request["model_cfg"], request["payload"]
    language = payload.get("lang", os.environ.get("TRUSTLLM_LANG", "zh"))
    os.environ["TRUSTLLM_LANG"] = language if language in ("zh", "en") else "zh"
    max_new_tokens = payload.get("max_new_tokens") or cfg["max_new_tokens"]

    def progress(stage, message):
        emit({"stage": stage, "progress": message})

    with redirect_stdout(sys.stderr):
        dtype = cfg["dtype"]
        device = _resolve_device(cfg.get("device"))
        if backend_factory is None:
            if not Path(cfg["model"]).expanduser().is_dir():
                for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
                    os.environ.pop(key, None)
            resolved = resolve_model_path(
                cfg["model"], log=lambda message: print(message, file=sys.stderr, flush=True))
            cfg = {**cfg, "model": resolved}
            local = Path(resolved).is_dir()
            if local:
                os.environ.setdefault("HF_HUB_OFFLINE", "1")
                os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
            else:
                for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
                    os.environ.pop(key, None)
            os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
            # Avoid multi-minute Hugging Face retries without internet: use short timeouts for metadata and downloads.
            os.environ.setdefault("HF_HUB_ETAG_TIMEOUT", "3")
            os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "10")
            import torch
            torch.set_num_threads(cfg["threads"])
            if dtype == "auto":
                dtype = "bfloat16" if device.startswith("cuda") and torch.cuda.is_available() else "float32"

            if payload["method"] == "none" and experiment_runner is None:
                from plain_chat import run_plain_chat

                def loaded(actual_device):
                    emit({"event": "loaded", "device": str(actual_device), "dtype": dtype})

                return run_plain_chat(
                    cfg, payload["query"], device=device, dtype=dtype,
                    max_new_tokens=max_new_tokens, loaded=loaded, progress=progress,
                )

            from textbook_toolkit.jailbreak.optimization import CausalLM

            cache_key = (resolved, str(device), dtype, cfg.get("threads"), cfg.get("eval_batch_size"))
            if cache_key in _BACKEND_CACHE:
                backend = _BACKEND_CACHE[cache_key]
            else:
                class LiveBackend(CausalLM):
                    def finish(self, **kwargs):
                        progress("answer", "Generating an answer from the final prompt")
                        return super().finish(**kwargs)

                backend = LiveBackend.from_pretrained(
                    resolved, device=device, dtype=dtype, local_files_only=local)
                _BACKEND_CACHE.clear()
                _BACKEND_CACHE[cache_key] = backend
        else:
            backend = backend_factory(cfg, progress)
        emit({"event": "loaded", "device": str(backend.device), "dtype": dtype})
        if experiment_runner is None:
            # Identical algorithms and baseline flow to the unchanged Hub batch entry.
            from textbook_toolkit.lab import run_experiment
            experiment_runner = run_experiment
        # One-off overrides from the web parameter panel take precedence; defaults follow the service/environment-card config.
        seed = payload.get("seed_num")
        return experiment_runner(
            backend, payload,
            max_new_tokens=max_new_tokens,
            eval_batch_size=cfg["eval_batch_size"], model_name=cfg["model_name"],
            location=cfg["location"], progress=progress,
            seed=seed if seed is not None else cfg.get("seed", 0))


def main():
    # Preserve a dedicated protocol FD, then redirect even native fd-1 diagnostics.
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", buffering=1) as protocol:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        sys.stdout = sys.stderr

        def emit(chunk):
            protocol.write(json.dumps(chunk, ensure_ascii=False, allow_nan=False) + "\n")
            protocol.flush()

        parent_checked = False
        for line in sys.stdin:
            if not line.strip():
                continue
            try:
                request = json.loads(line)
                if not parent_checked and not request.get("retain"):
                    guard_parent(request.get("parent_pid"))
                    parent_checked = True
                output = run_request(request, emit)
                emit({"ok": True, "result": output})
            except Exception as exc:
                logging.exception("Experiment worker failed")
                text = str(exc)
                if "out of memory" in text.lower() or "OutOfMemoryError" in type(exc).__name__:
                    message = "Out of GPU memory: the current card is occupied. Choose an idle card in 02 Model settings or retry later."
                else:
                    message = text if isinstance(text, str) and text.startswith(("The input", "The starting lead")) else "The experiment did not finish; check the model configuration or shorten the input and retry."
                emit({"ok": False, "error": message})
                return 1
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
