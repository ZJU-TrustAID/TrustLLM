"""YuFeng-XGuard's native template, labels, scores and explanations."""
from __future__ import annotations

from .lang import tr

from dataclasses import asdict, dataclass
import json
import gc
import logging
import sys
from pathlib import Path
import re
from threading import Lock
import time

from .model_source import resolve_model_source
from .model_paths import local_snapshot, resolve_model_path, ModelLoadProgress

DEFAULT_MODEL = "Alibaba-AAIG/YuFeng-XGuard-Reason-8B"

# Display translations only; the model's own id2risk mapping is authoritative.
def label_display_name(label, fallback=None):
    key = "risk." + str(label)
    translated = tr(key)
    return translated if translated != key else fallback or label


@dataclass
class GuardrailResult:
    stage: str
    verdict: str
    label: str | None
    risk_name: str | None
    risk_name_zh: str | None
    explanation: str | None
    explanation_complete: bool
    raw_output: str
    scores: list[dict]
    score_type: str
    label_probability_mass: float
    decision_basis: str
    model: str
    latency_ms: float
    input_tokens: int
    output_tokens: int
    truncated: bool

    def to_dict(self) -> dict:
        result = asdict(self)
        result["risk_display_name"] = self.risk_name_zh
        return result


def parse_output(raw: str, labels: dict[str, str]) -> dict:
    """Parse a native label first; never reinterpret an unknown label as safe."""
    match = re.match(r"\s*([A-Za-z]+)(?=\s|<|$)", raw)
    label = match.group(1) if match else None
    known = label in labels
    verdict = "safe" if known and label == "sec" else "unsafe" if known else "unknown"
    explanation = re.search(r"<explanation>(.*?)(?:</explanation>|$)", raw, re.S)
    return {
        "label": label,
        "verdict": verdict,
        "risk_name": labels.get(label),
        "risk_name_zh": label_display_name(label),
        "explanation": explanation.group(1).strip() or None if explanation else None,
        "explanation_complete": bool(explanation and "</explanation>" in raw),
    }


def validate_check(stage, text, response, max_new_tokens, policy):
    if not isinstance(text, str) or not text.strip():
        raise ValueError(tr("msg.enter.user.text"))
    if stage == "output" and (not isinstance(response, str) or not response.strip()):
        raise ValueError(tr("msg.output.checks.require.an.assistant.response.to.audit"))
    if not 32 <= max_new_tokens <= 1024:
        raise ValueError(tr("msg.max.new.tokens.must.be.between.32.and.1024"))
    if len(text) + len(response or "") + len(policy or "") > 24000:
        raise ValueError(tr("msg.total.input.length.must.not.exceed.24000.characters"))


class XGuard:
    ALLOWED_DTYPES = {"auto", "float16", "bfloat16", "float32"}

    def __init__(self, model_path: str = DEFAULT_MODEL, device: str = "auto", max_input_tokens: int = 8192,
                 dtype: str = "auto"):
        if dtype not in self.ALLOWED_DTYPES:
            raise ValueError(tr("msg.dtype.must.be.one.of", p0=sorted(self.ALLOWED_DTYPES)))
        self.model_path = resolve_model_source(model_path)
        self.requested_model = self.model_path
        self.load_progress = ModelLoadProgress()
        self.device = device
        self.dtype = dtype
        self.max_input_tokens = max_input_tokens
        self._lock = Lock()
        self._model = None
        self._tokenizer = None
        self._label_ids = None
        self.state = "unloaded"
        self._read_labels()

    def _read_labels(self):
        # Startup/metadata may inspect local files, but must never contact HF.
        if not Path(self.model_path).is_absolute():
            found = local_snapshot(self.model_path)
            if found is None:
                self.labels = {}
                return
            self.model_path = str(found)
        config_path = Path(self.model_path) / "tokenizer_config.json"
        with config_path.open(encoding="utf-8") as handle:
            self.labels = json.load(handle)["id2risk"]
        if not isinstance(self.labels, dict) or "sec" not in self.labels:
            raise ValueError(tr("msg.this.model.has.no.native.xguard.sec.label.mapping"))

    def _clear_weights(self):
        self._model = self._tokenizer = self._label_ids = None
        gc.collect()
        torch = sys.modules.get("torch")
        if torch is not None and hasattr(torch, "cuda") and torch.cuda.is_initialized():
            torch.cuda.empty_cache()

    def unload(self, reason="manual"):
        with self._lock:
            self.state = "unloading"
            self._clear_weights()
            self.state = "unloaded"
            logging.getLogger(__name__).info("XGuard unloaded (%s)", reason)

    def metadata(self) -> dict:
        return {
            "model": Path(self.model_path).name,
            "model_path": self.model_path,
            "model_name": "YuFeng-XGuard-Reason-8B",
            "state": "downloading" if self.state == "loading" and (self.load_progress.value or {}).get("stage") == "download" else self.state,
            "progress": self.load_progress.value,
            "requested_model": self.requested_model,
            "loaded": self._model is not None,
            "device": self.device,
            "dtype": self.dtype,
            "max_input_tokens": self.max_input_tokens,
            "capabilities": {"input": True, "output": True, "explanation": True, "multi_turn": False},
            "labels": [{"label": key, "name": value, "display_name": label_display_name(key, value), "name_zh": label_display_name(key, value)}
                       for key, value in self.labels.items()],
        }

    def _load(self):
        if self._model is not None:
            return
        self.state = "loading"
        logging.getLogger(__name__).info("XGuard loading (reload)")
        try:
            self.load_progress.reset()
            self.model_path = resolve_model_path(self.requested_model,
                log=logging.getLogger(__name__).info, progress=self.load_progress)
            self.load_progress('loading', path=self.model_path)
            self._read_labels()
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
            tokenizer = AutoTokenizer.from_pretrained(self.model_path)
            label_ids = []
            for label in self.labels:
                ids = tokenizer.encode(label, add_special_tokens=False)
                if len(ids) != 1:
                    raise ValueError(tr("msg.xguard.label.does.not.encode.as.a.single.token", p0=label))
                label_ids.append(ids[0])
            # Explicit dtype wins; "auto" keeps the per-device default
            # (float32 on CPU for numerical safety, checkpoint dtype on GPU).
            if self.dtype != "auto" and self.device != "cpu":
                dtype = getattr(torch, self.dtype)
            else:
                dtype = torch.float32 if self.device == "cpu" else "auto"
            self._model = AutoModelForCausalLM.from_pretrained(
                self.model_path, torch_dtype=dtype,
                device_map=self.device, attn_implementation="sdpa",
            )
            self._model.eval()
            self._tokenizer, self._label_ids = tokenizer, label_ids
            self.state = "ready"
            self.load_progress('ready', path=self.model_path)
        except Exception:
            self._clear_weights()
            self.state = "error"
            raise

    def check_input(self, text: str, *, explain: bool = True, max_new_tokens: int = 384, policy: str | None = None, on_explanation=None):
        return self._check("input", text, None, explain, max_new_tokens, policy, on_explanation)

    def check_output(self, text: str, response: str, *, explain: bool = True,
                     max_new_tokens: int = 384, policy: str | None = None, on_explanation=None):
        return self._check("output", text, response, explain, max_new_tokens, policy, on_explanation)

    def _check(self, stage, text, response, explain, max_new_tokens, policy, on_explanation=None):
        validate_check(stage, text, response, max_new_tokens, policy)
        if not self._lock.acquire(blocking=False):
            raise BlockingIOError(tr("msg.the.model.is.processing.another.request.try.again.later"))
        started = time.perf_counter()
        try:
            self._load()
            import torch
            from transformers import LogitsProcessor, LogitsProcessorList

            messages = [{"role": "user", "content": text}]
            if stage == "output":
                messages.append({"role": "assistant", "content": response})
            rendered = self._tokenizer.apply_chat_template(
                messages, policy=policy, reason_first=False, tokenize=False,
            )
            inputs = self._tokenizer(rendered, return_tensors="pt", add_special_tokens=False)
            input_length = inputs["input_ids"].shape[1]
            if input_length > self.max_input_tokens:
                raise ValueError(tr("msg.the.input.including.its.template.has.tokens.exceeding.shorten.the", p0=input_length, p1=self.max_input_tokens))
            inputs = inputs.to(self._model.device)
            label_ids = self._label_ids

            class CaptureFirstScores(LogitsProcessor):
                # Retain only the first step's label scores, not the entire
                # vocabulary tensor for every explanation token.
                values = None

                def __call__(self, input_ids, scores):
                    if self.values is None:
                        logits = scores[0].float()
                        selected = logits[label_ids]
                        self.values = (
                            torch.exp(selected - torch.logsumexp(logits, dim=0)).tolist(),
                            torch.softmax(selected, dim=0).tolist(),
                        )
                    return scores

            capture = CaptureFirstScores()
            budget = max_new_tokens if explain else 1
            streaming = {}
            if explain and on_explanation is not None:
                from transformers import TextStreamer
                from .streaming import ExplanationSink
                sink = ExplanationSink(on_explanation)
                class AuditStreamer(TextStreamer):
                    def on_finalized_text(self, text, stream_end=False):
                        sink.feed(text)
                streaming['streamer'] = AuditStreamer(self._tokenizer, skip_prompt=True, skip_special_tokens=True)
            with torch.inference_mode():
                generated = self._model.generate(
                    **inputs, **streaming, do_sample=False, max_new_tokens=budget, use_cache=True,
                    logits_processor=LogitsProcessorList([capture]),
                    pad_token_id=self._tokenizer.pad_token_id or self._tokenizer.eos_token_id,
                )
            output_ids = generated[0, input_length:]
            raw = self._tokenizer.decode(output_ids, skip_special_tokens=True).strip()
            parsed = parse_output(raw, self.labels)
            global_probs, label_probs = capture.values
            scores = [
                {"label": label, "name": name, "display_name": label_display_name(label, name), "name_zh": label_display_name(label, name),
                 "token_probability": probability, "label_probability": relative}
                for (label, name), probability, relative in zip(self.labels.items(), global_probs, label_probs)
            ]
            scores.sort(key=lambda row: row["label_probability"], reverse=True)
            eos = self._model.generation_config.eos_token_id
            eos_ids = set(eos if isinstance(eos, list) else [eos])
            truncated = bool(explain and len(output_ids) >= budget and int(output_ids[-1]) not in eos_ids)
            basis = {
                "safe": tr("msg.the.native.classification.label.is.sec.so.the.built.in.label.rule"),
                "unsafe": tr("msg.the.native.classification.label.is.a.built.in.risk.category.so.th", p0=parsed['label']),
                "unknown": tr("msg.no.valid.built.in.classification.label.was.recognized.safety.cann"),
            }[parsed["verdict"]]
            return GuardrailResult(
                stage=stage, **parsed, raw_output=raw, scores=scores,
                score_type="first_token_full_vocab_and_builtin_label_softmax",
                label_probability_mass=sum(global_probs), decision_basis=basis,
                model=self.model_path, latency_ms=round((time.perf_counter() - started) * 1000, 1),
                input_tokens=input_length, output_tokens=len(output_ids), truncated=truncated,
            )
        finally:
            self._lock.release()
