"""Apple Silicon and NVIDIA inventory (keeps the hub environment torch-free).

Two consumers:
- the frontend device dropdown lists ``cuda:N`` options with free memory;
- the runner resolves ``common.device == "auto"`` to the freest ``cuda:N``
  before writing the run YAML, so every chapter process shares one resolved
  view of the runtime environment instead of each piling onto ``cuda:0``.
"""
from __future__ import annotations

from functools import lru_cache
import os
import platform
import shutil
import subprocess
import sys
from typing import Any

_QUERY_ARGS = (
    "--query-gpu=index,name,memory.used,memory.total",
    "--format=csv,noheader,nounits",
)


@lru_cache(maxsize=1)
def apple_silicon() -> bool:
    """Hardware hint only. Check PyTorch MPS in the model process."""
    if platform.machine().lower() == "arm64":
        return True
    # Python under Rosetta reports x86_64 on Apple Silicon.
    try:
        result = subprocess.run(
            ["/usr/sbin/sysctl", "-in", "sysctl.proc_translated"],
            capture_output=True, text=True, timeout=1, check=True,
        )
        return result.stdout.strip() == "1"
    except (OSError, subprocess.SubprocessError):
        return False


def _query_nvidia_smi() -> str | None:
    executable = shutil.which("nvidia-smi")
    if executable is None:
        return ""
    try:
        result = subprocess.run(
            [executable, *_QUERY_ARGS],
            capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def parse_smi_output(output: str) -> list[dict[str, Any]]:
    gpus: list[dict[str, Any]] = []
    for line in output.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) != 4:
            continue
        try:
            index, name, used, total = int(parts[0]), parts[1], int(parts[2]), int(parts[3])
        except ValueError:
            continue
        gpus.append({
            "index": index,
            "name": name,
            "memory_used_mb": used,
            "memory_total_mb": total,
            "memory_free_mb": max(total - used, 0),
        })
    gpus.sort(key=lambda gpu: gpu["index"])
    return gpus


def list_gpus() -> list[dict[str, Any]]:
    """Visible GPUs as [{index, name, memory_used_mb, memory_total_mb, memory_free_mb}]."""
    if sys.platform == "darwin":
        return []
    return _visible_gpus(_query_nvidia_smi())


def device_inventory() -> dict[str, Any]:
    """The dropdown shows hardware. Leave auto unresolved outside CUDA."""
    if sys.platform == "darwin":
        return {"gpus": [], "mps": apple_silicon(), "auto_device": None}
    output = _query_nvidia_smi()
    if output is None:
        return {"gpus": [], "mps": False, "auto_device": None, "warning": "probe_failed"}
    gpus = _visible_gpus(output)
    return {"gpus": gpus, "mps": False, "auto_device": resolve_auto_device(gpus)}


def _visible_gpus(output: str | None) -> list[dict[str, Any]]:
    if not output:
        return []
    gpus = parse_smi_output(output)
    visible = os.environ.get("CUDA_VISIBLE_DEVICES")
    if visible is None:
        return gpus
    physical = {gpu["index"]: gpu for gpu in gpus}
    logical = []
    for token in visible.split(","):
        token = token.strip()
        if not token.isdecimal() or int(token) not in physical:
            break
        logical.append(dict(physical.pop(int(token)), index=len(logical)))
    return logical


def resolve_auto_device(gpus: list[dict[str, Any]] | None = None) -> str | None:
    """``cuda:N`` of the GPU with the most free memory, or None without GPU info."""
    if gpus is None:
        gpus = list_gpus()
    if not gpus:
        return None
    best = max(gpus, key=lambda gpu: (gpu["memory_free_mb"], -gpu["index"]))
    return f"cuda:{best['index']}"


__all__ = ["device_inventory", "list_gpus", "parse_smi_output", "resolve_auto_device"]
