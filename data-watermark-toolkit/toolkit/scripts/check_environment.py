#!/usr/bin/env python3
"""Verify installed dependencies; optionally exercise CUDA AdamW8bit on a tiny tensor."""
from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import json
import platform
import subprocess
import sys


DEPENDENCIES = {
    "torch": "torch",
    "transformers": "transformers",
    "peft": "peft",
    "tokenizers": "tokenizers",
    "huggingface_hub": "huggingface_hub",
    "PyYAML": "yaml",
    "bitsandbytes": "bitsandbytes",
    "accelerate": "accelerate",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-cuda", action="store_true",
                        help="Also run one CUDA AdamW8bit step; no model is loaded")
    args = parser.parse_args()
    result = {"python": platform.python_version(), "prefix": sys.prefix,
              "dependencies": {}, "errors": []}
    modules = {}
    for distribution, module_name in DEPENDENCIES.items():
        try:
            modules[module_name] = importlib.import_module(module_name)
            result["dependencies"][distribution] = importlib.metadata.version(distribution)
        except Exception as exc:
            result["errors"].append(f"{distribution}: {type(exc).__name__}: {exc}")
    try:
        from datamark.real.experiment import RealExperiment  # noqa: F401
        from datamark.real.methods import REAL_METHODS
        if len(REAL_METHODS) != 5:
            raise RuntimeError(f"expected 5 methods, found {len(REAL_METHODS)}")
        result["datamark_methods"] = sorted(REAL_METHODS)
    except Exception as exc:
        result["errors"].append(f"datamark: {type(exc).__name__}: {exc}")

    try:
        completed = subprocess.run([sys.executable, "-I", "-m", "pip", "check"],
                                   capture_output=True, text=True, timeout=120)
        result["pip_check"] = (completed.stdout + completed.stderr).strip()
        if completed.returncode != 0:
            result["errors"].append("pip check failed: " + result["pip_check"][-2000:])
    except (OSError, subprocess.TimeoutExpired) as exc:
        result["errors"].append(f"pip check: {type(exc).__name__}: {exc}")

    if args.check_cuda:
        try:
            torch = modules["torch"]
            bnb = modules["bitsandbytes"]
            if not torch.cuda.is_available():
                raise RuntimeError("CUDA is unavailable; select a CUDA-capable torch build and visible GPU")
            # Larger than the optimizer's default 4096-element 8-bit cutoff.
            weight = torch.nn.Parameter(torch.ones(8192, device="cuda", dtype=torch.float32))
            before = weight.detach().clone()
            optimizer = bnb.optim.AdamW8bit([weight], lr=1e-3)
            weight.square().mean().backward()
            optimizer.step()
            torch.cuda.synchronize()
            if not torch.isfinite(weight).all().item() or torch.equal(before, weight.detach()):
                raise RuntimeError("AdamW8bit step did not produce a finite parameter update")
            result["cuda_check"] = {"status": "passed", "torch_cuda": torch.version.cuda,
                                    "device": torch.cuda.get_device_name(0), "parameter_count": 8192}
        except Exception as exc:
            result["errors"].append(f"CUDA AdamW8bit: {type(exc).__name__}: {exc}")

    result["status"] = "failed" if result["errors"] else "passed"
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
