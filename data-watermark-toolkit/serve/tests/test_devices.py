"""GPU selection mirrors the worker's visibility and stays model-free."""
from __future__ import annotations

import pytest

from serve import devices


@pytest.fixture()
def inventory(monkeypatch):
    gpus = [
        {"physical_index": index, "uuid": f"GPU-{index}abc", "name": "NVIDIA L40",
         "memory_total_mb": 46068, "memory_used_mb": used,
         "memory_free_mb": 46068 - used}
        for index, used in [(0, 40000), (2, 45000), (7, 5)]]
    monkeypatch.setattr(devices, "query_gpus", lambda: gpus)
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)
    return gpus


def test_auto_resolves_again_for_each_run(inventory):
    first = {"model": {"device": "auto"}}
    devices.resolve_runtime_device(first)
    assert first["model"]["device"] == "cuda:7"
    assert first["device_selection"]["physical_index"] == 7
    inventory[-1]["memory_free_mb"] = 0
    second = {"model": {"device": "auto"}}
    devices.resolve_runtime_device(second)
    assert second["model"]["device"] == "cuda:0"
    assert second["requested_device"] == "auto"


def test_visible_device_reordering_uses_worker_logical_ordinal(inventory):
    runtime = {"cuda_visible_devices": "7,2", "model": {"device": "auto"}}
    devices.resolve_runtime_device(runtime)
    assert runtime["model"]["device"] == "cuda:0"
    assert runtime["device_selection"]["physical_index"] == 7
    assert runtime["device_selection"]["cuda_visible_devices"] == "7,2"
    assert [gpu["physical_index"] for gpu in devices.device_inventory("2,7")["gpus"]] == [2, 7]


def test_inherited_mask_and_uuid_mask_are_respected(inventory, monkeypatch):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "2")
    assert devices.device_inventory("")["auto_device"] == "cuda:0"
    assert devices.device_inventory("GPU-7abc,GPU-0")["auto_device"] == "cuda:0"
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "-1")
    assert devices.device_inventory()["auto_device"] is None
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "")
    assert devices.device_inventory()["auto_device"] is None  # Explicitly hidden by parent.


def test_invalid_or_duplicate_mask_never_invents_a_worker_ordinal(inventory):
    assert devices.device_inventory("7,99,2")["auto_device"] is None
    assert devices.device_inventory("7,7,2")["auto_device"] is None


def test_auto_without_gpu_is_actionable_and_explicit_cpu_never_queries(monkeypatch):
    monkeypatch.setattr(devices, "query_gpus", lambda: [])
    with pytest.raises(ValueError, match="nvidia-smi"):
        devices.resolve_runtime_device({"model": {"device": "auto"}})
    monkeypatch.setattr(devices, "query_gpus", lambda: pytest.fail("Explicit device queried GPUs"))
    runtime = {"model": {"device": "cpu"}}
    devices.resolve_runtime_device(runtime)
    assert runtime["model"]["device"] == "cpu"
