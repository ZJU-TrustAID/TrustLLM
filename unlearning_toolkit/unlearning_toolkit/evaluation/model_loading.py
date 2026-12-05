"""Load either a full checkpoint or an adapter with its recorded base model."""

from pathlib import Path
import json

from ..runtime.devices import resolve_device
from ..model_paths import resolve_model_path


def load_model(model_path, tokenizer=None, *, device=None, dtype="auto"):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    path = Path(model_path)
    manifest_path = path / "model_manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {}
    if (path / "adapter_config.json").is_file():
        from peft import PeftConfig, PeftModel

        adapter = PeftConfig.from_pretrained(model_path)
        base_path = manifest.get("base_model") or adapter.base_model_name_or_path
        revision = manifest.get("revision") or adapter.revision
        base_path = resolve_model_path(base_path, revision, local_dir=manifest.get("base_model_local_dir"))
        base = AutoModelForCausalLM.from_pretrained(base_path, revision=revision, torch_dtype=dtype)
        model = PeftModel.from_pretrained(base, model_path, is_trainable=False)
    else:
        model = AutoModelForCausalLM.from_pretrained(model_path, torch_dtype=dtype)
    tokenizer = tokenizer or AutoTokenizer.from_pretrained(model_path)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    model.to(resolve_device(device))
    model.eval()
    return model, tokenizer
