"""Select the freest visible NVIDIA GPU without importing the model runtime."""
from __future__ import annotations

import csv
import io
import os
import subprocess
import time


def query_gpus() -> list[dict]:
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,uuid,name,memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode:
        return []
    gpus = []
    for parts in csv.reader(io.StringIO(result.stdout)):
        if len(parts) != 5:
            continue
        index, uuid, name, used, total = (part.strip() for part in parts)
        try:
            index, used, total = int(index), int(used), int(total)
        except ValueError:
            continue
        gpus.append({"physical_index": index, "uuid": uuid, "name": name,
                     "memory_used_mb": used, "memory_total_mb": total,
                     "memory_free_mb": max(0, total - used)})
    return sorted(gpus, key=lambda gpu: gpu["physical_index"])


def device_inventory(visible_devices: str | None = None) -> dict:
    """Expose worker ordinals after CUDA_VISIBLE_DEVICES filtering/reordering.

    An empty override inherits the service's mask, matching child_env(). UUID
    masks inherited from an administrator are supported as well as indices.
    """
    override = (visible_devices or "").strip()
    mask = (override or os.environ.get("CUDA_VISIBLE_DEVICES", "")).strip()
    masked = bool(override) or "CUDA_VISIBLE_DEVICES" in os.environ
    physical = query_gpus()
    if masked:
        chosen = []
        for item in mask.split(",") if mask else []:
            item = item.strip()
            match = next((gpu for gpu in physical
                          if str(gpu["physical_index"]) == item
                          or gpu["uuid"] == item
                          or item.startswith("GPU-") and gpu["uuid"].startswith(item)), None)
            if match is None or match in chosen:
                # Do not invent ordinals after an invalid/duplicate mask entry.
                # CUDA may stop enumerating at that point.
                return {"gpus": [], "auto_device": None, "cuda_visible_devices": mask,
                        "error": "CUDA_VISIBLE_DEVICES 含不可用或重复的 GPU 编号，请检查可见设备配置。"}
            chosen.append(match)
    else:
        chosen = physical
    gpus = [{**gpu, "index": index if masked else gpu["physical_index"],
             "device": f"cuda:{index if masked else gpu['physical_index']}"}
            for index, gpu in enumerate(chosen)]
    best = max(gpus, key=lambda gpu: (gpu["memory_free_mb"], -gpu["index"]), default=None)
    result = {"gpus": gpus, "auto_device": best["device"] if best else None,
              "cuda_visible_devices": mask}
    if best is None:
        result["error"] = "未查询到可见 GPU；请检查 nvidia-smi 和 CUDA_VISIBLE_DEVICES，或手动选择 cpu。"
    return result


def resolve_runtime_device(runtime: dict) -> None:
    """Resolve auto immediately before a job starts; retain reproducibility."""
    requested = runtime["model"].get("device")
    runtime["requested_device"] = requested
    if requested != "auto":
        return
    inventory = device_inventory(runtime.get("cuda_visible_devices"))
    if inventory["auto_device"] is None:
        raise ValueError(inventory["error"])
    selected = next(gpu for gpu in inventory["gpus"]
                    if gpu["device"] == inventory["auto_device"])
    runtime["model"]["device"] = selected["device"]
    runtime["device_selection"] = {**selected, "selected_at": time.time(),
                                   "cuda_visible_devices": inventory["cuda_visible_devices"]}
