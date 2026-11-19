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


def _resolve_device(device):
    """把 auto / 空值解析成本进程可用的具体设备（torch 不认识 auto 字面量）。

    多卡时选空闲显存最大的卡，与 hub 设备下拉里 auto 的语义一致；
    任何解析异常都兜底回 cpu，保证 worker 永远拿到一个 torch 可接受的值。"""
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

    def progress(stage, message):
        emit({"stage": stage, "progress": message})

    with redirect_stdout(sys.stderr):
        dtype = cfg["dtype"]
        device = _resolve_device(cfg.get("device"))
        if backend_factory is None:
            if Path(cfg["model"]).is_dir():
                os.environ.setdefault("HF_HUB_OFFLINE", "1")
                os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
            else:
                for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
                    os.environ.pop(key, None)
            os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
            import torch
            from textbook_toolkit.jailbreak.optimization import CausalLM
            torch.set_num_threads(cfg["threads"])
            if dtype == "auto":
                dtype = "bfloat16" if device.startswith("cuda") and torch.cuda.is_available() else "float32"

            class LiveBackend(CausalLM):
                def finish(self, **kwargs):
                    progress("answer", "正在用最终提示生成回答")
                    return super().finish(**kwargs)

            backend = LiveBackend.from_pretrained(
                cfg["model"], device=device, dtype=dtype,
                local_files_only=Path(cfg["model"]).is_dir())
        else:
            backend = backend_factory(cfg, progress)
        emit({"event": "loaded", "device": str(backend.device), "dtype": dtype})
        if experiment_runner is None:
            # Identical algorithms and baseline flow to the unchanged Hub batch entry.
            from textbook_toolkit.lab import run_experiment
            experiment_runner = run_experiment
        # 网页参数区的单次覆盖优先，缺省跟随服务/环境卡片配置。
        seed = payload.get("seed_num")
        return experiment_runner(
            backend, payload,
            max_new_tokens=payload.get("max_new_tokens") or cfg["max_new_tokens"],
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

        try:
            request = json.loads(sys.stdin.readline())
            guard_parent(request.get("parent_pid"))
            output = run_request(request, emit)
            emit({"ok": True, "result": output})
            return 0
        except Exception as exc:
            logging.exception("Experiment worker failed")
            message = str(exc) if isinstance(exc, ValueError) and str(exc).startswith(("这次", "起始")) else "这次实验未能完成，请检查模型配置或缩短输入后重试。"
            emit({"ok": False, "error": message})
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
