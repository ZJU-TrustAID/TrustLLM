"""Per-call worker process for the Signal Desk workbench (轻服务架构).

The demo server never holds weights. Each real call is dispatched here in a
fresh subprocess: load the causal LM → run the requested action → stream
NDJSON to stdout → exit, so GPU memory is released implicitly when the
process ends (the repo-root MODEL_LIFECYCLE.md「轻服务」pattern).

Protocol: one JSON request object on stdin
  {"action": str, "payload": dict, "model_cfg": dict, "aux_cfg": dict}
NDJSON lines on stdout — {"log": …} progress / {"token": …} stream pieces /
{"ok": true, "result": …} final, or {"ok": false, "error": …} on failure.

All detection scorers, mitigation methods and the auxiliary NLI / embedding
backends come from the hallucination package itself, so the numbers returned
are exactly what the toolkit computes.
"""
from __future__ import annotations

import inspect
import json
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from real_backend import (  # noqa: E402  (sys.path setup above)
    BLACKBOX_METHODS,
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_NLI_MODEL,
    MITIGATION_METHODS,
    WHITEBOX_METHODS,
    RealBackendError,
)

from hallucination.detection.backends.embeddings import (  # noqa: E402
    SentenceTransformerEmbeddingBackend,
)
from hallucination.detection.backends.hf_whitebox import (  # noqa: E402
    HuggingFaceWhiteBoxBackend,
)
from hallucination.detection.backends.nli import BidirectionalNLIBackend  # noqa: E402
from hallucination.detection.blackbox.exact_match import (  # noqa: E402
    ExactMatchConsistencyScorer,
)
from hallucination.detection.blackbox.response_cosine import (  # noqa: E402
    ResponseCosineConsistencyScorer,
)
from hallucination.detection.blackbox.response_semantic_entropy import (  # noqa: E402
    ResponseSemanticEntropyScorer,
)
from hallucination.detection.blackbox.selfcheck_bertscore import (  # noqa: E402
    SelfCheckBERTScoreScorer,
)
from hallucination.detection.blackbox.selfcheck_ngram import (  # noqa: E402
    SelfCheckNgramScorer,
)
from hallucination.detection.blackbox.selfcheck_nli import (  # noqa: E402
    SelfCheckNLIScorer,
)
from hallucination.detection.core.results import DetectionExample  # noqa: E402
from hallucination.detection.utils.text import split_sentences  # noqa: E402
from hallucination.detection.whitebox.entropy import TokenEntropyScorer  # noqa: E402
from hallucination.detection.whitebox.p_true import PTrueScorer  # noqa: E402
from hallucination.detection.whitebox.token_probability import (  # noqa: E402
    LNTPScorer,
    MTPScorer,
)
from hallucination.mitigation.engine.hf import HFEngine  # noqa: E402


def _resolve_device(device: str | None) -> str:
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


@dataclass
class AuxModels:
    """Lazily built NLI / embedding backends with user-chosen sources."""

    nli_source: str = DEFAULT_NLI_MODEL          # local path or HF repo id
    nli_device: str | None = None
    embedding_source: str = DEFAULT_EMBEDDING_MODEL
    embedding_device: str | None = None
    _nli: Any = field(default=None, init=False, repr=False)
    _embedding: Any = field(default=None, init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def nli(self) -> BidirectionalNLIBackend:
        with self._lock:
            if self._nli is None:
                print(f"[worker] 懒加载辅助模型 NLI: {self.nli_source}", file=sys.stderr)
                self._nli = BidirectionalNLIBackend(model_name=self.nli_source, device=_resolve_device(self.nli_device))
            return self._nli

    def embedding(self) -> SentenceTransformerEmbeddingBackend:
        with self._lock:
            if self._embedding is None:
                print(f"[worker] 懒加载辅助模型句向量: {self.embedding_source}", file=sys.stderr)
                self._embedding = SentenceTransformerEmbeddingBackend(
                    model_name=self.embedding_source, device=_resolve_device(self.embedding_device)
                )
            return self._embedding


class WorkerContext:
    """Per-call state: one backend + one engine + aux models, freed at process exit."""

    def __init__(self, model_cfg: dict[str, Any], *, backend: Any = None, engine: Any = None,
                 aux_cfg: dict[str, Any] | None = None) -> None:
        self.cfg = model_cfg or {}
        self._backend = backend
        self._engine = engine
        aux_cfg = aux_cfg or {}
        self.aux = AuxModels(
            nli_source=aux_cfg.get("nli_source") or DEFAULT_NLI_MODEL,
            nli_device=aux_cfg.get("nli_device"),
            embedding_source=aux_cfg.get("embedding_source") or DEFAULT_EMBEDDING_MODEL,
            embedding_device=aux_cfg.get("embedding_device"),
        )

    @property
    def backend(self) -> HuggingFaceWhiteBoxBackend:
        if self._backend is None:
            model = self.cfg.get("model")
            if not model:
                raise RealBackendError("缺少模型配置：请在 hub 章节参数卡选择模型后启动服务")
            device = _resolve_device(self.cfg.get("device"))
            load_kwargs: dict[str, Any] = {"device": device}
            dtype = self.cfg.get("dtype", "auto")
            if dtype and dtype != "auto":
                load_kwargs["torch_dtype"] = dtype
            print(f"[worker] 加载模型: {model} @ {device}（本进程结束即释放）", file=sys.stderr)
            self._backend = HuggingFaceWhiteBoxBackend.from_pretrained(model, **load_kwargs)
        return self._backend

    @property
    def engine(self) -> Any:
        if self._engine is None:
            backend = self.backend
            self._engine = HFEngine(backend.model, backend.tokenizer, device=backend.device)
        return self._engine


# -- shared helpers -------------------------------------------------------------

def _display_tokens(backend: HuggingFaceWhiteBoxBackend, tokens: list[str]) -> list[str]:
    """Byte-level BPE 片段 → 可读文本：增量解码后做差，保持与 token 一一对应。"""
    try:
        pieces: list[str] = []
        for index in range(len(tokens)):
            previous = backend.tokenizer.convert_tokens_to_string(tokens[:index]) or ""
            current = backend.tokenizer.convert_tokens_to_string(tokens[: index + 1]) or ""
            piece = current[len(previous):]
            pieces.append(piece if piece else tokens[index])
        return pieces
    except Exception:
        return tokens


def _sentence_intermediates(sentences: list[str], results: list[Any], samples: list[str]) -> dict[str, Any]:
    return {
        "sentences": sentences,
        "sentence_risk": [round(float(item.risk), 4) for item in results],
        "samples": samples,
    }


def _pooled_generated_hidden(backend: HuggingFaceWhiteBoxBackend, prompt: str,
                             generation: Any, layer: int) -> list[float]:
    """Mean hidden state over the generated tokens, cast to float32.

    Re-implemented here because the toolkit's own extraction cannot convert
    bfloat16 tensors to numpy.
    """
    import torch

    encoded = backend.tokenizer(prompt, return_tensors="pt")
    encoded = backend._move_batch_to_device(encoded, backend.device)
    prompt_length = int(encoded["input_ids"].shape[-1])
    generated_ids = backend.tokenizer(generation.response, add_special_tokens=False, return_tensors="pt")["input_ids"]
    input_ids = torch.cat([encoded["input_ids"], generated_ids.to(encoded["input_ids"].device)], dim=1)
    attention_mask = torch.ones_like(input_ids)
    with torch.no_grad():
        output = backend.model(input_ids=input_ids, attention_mask=attention_mask, output_hidden_states=True)
    hidden = output.hidden_states[layer][0]           # [seq_len, dim]
    generated_part = hidden[prompt_length:]
    if generated_part.shape[0] == 0:
        generated_part = hidden
    vector = generated_part.mean(dim=0)
    return vector.detach().to(torch.float32).cpu().tolist()


def _aggregate_sentence_results(results: list[Any]) -> Any:
    class _Aggregated:
        def __init__(self, items: list[Any]) -> None:
            self.score = sum(float(item.score) for item in items) / max(1, len(items))
            self.risk = sum(float(item.risk) for item in items) / max(1, len(items))
            self.method = items[0].method if items else "sentence"
            self.signal_type = items[0].signal_type if items else "self_consistency"
            self.level = "response"
    return _Aggregated(results)


def _detection_payload(result: Any, started: float, *, intermediates: dict[str, Any],
                       per_sample: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "final": {
            "method": getattr(result, "method", "unknown"),
            "signal_type": str(getattr(result, "signal_type", "")),
            "score": round(float(result.score), 4),
            "risk": round(float(result.risk), 4),
            "is_hallucinated": bool(result.risk >= 0.5),
        },
        "intermediates": intermediates,
        "per_sample": per_sample or [],
        "latency_seconds": round(time.time() - started, 2),
    }


class _GenerateAdapter:
    """Expose context-level generate under the .generate() name PTrueScorer expects."""

    def __init__(self, ctx: WorkerContext) -> None:
        self._ctx = ctx

    def generate(self, prompt: str, **kwargs: Any) -> str:
        return action_generate(self._ctx, {"prompt": prompt, "max_new_tokens": int(kwargs.get("max_new_tokens", 96))}).get("response", "")


# -- actions ----------------------------------------------------------------------

def action_generate(ctx: WorkerContext, payload: dict[str, Any]) -> dict[str, Any]:
    backend = ctx.backend
    started = time.time()
    generation = backend.generate_with_scores(
        str(payload.get("prompt") or ""),
        max_new_tokens=int(payload.get("max_new_tokens") or 128),
        do_sample=bool(payload.get("do_sample", False)),
        temperature=float(payload.get("temperature") or 1.0),
        top_p=float(payload.get("top_p") or 1.0),
        top_k=5,
    )
    return {
        "response": generation.response,
        "num_tokens": len(generation.token_ids),
        "latency_seconds": round(time.time() - started, 2),
        "token_logprobs": generation.token_logprobs,
        "tokens": _display_tokens(backend, generation.tokens),
        "metadata": generation.metadata,
    }


def action_generate_stream(ctx: WorkerContext, payload: dict[str, Any]):
    """逐 token 产出的生成器：{"token": 片段} … 最后一个 yield 是完整统计（作为 result）。"""
    import threading

    from transformers import TextIteratorStreamer

    backend = ctx.backend
    prompt = str(payload.get("prompt") or "")
    started = time.time()
    encoded = backend.tokenizer(prompt, return_tensors="pt")
    encoded = backend._move_batch_to_device(encoded, backend.device)
    prompt_length = int(encoded["input_ids"].shape[-1])
    streamer = TextIteratorStreamer(backend.tokenizer, skip_prompt=True, skip_special_tokens=True)
    gen_kwargs = {
        **encoded,
        "max_new_tokens": int(payload.get("max_new_tokens") or 128),
        "streamer": streamer,
        "return_dict_in_generate": True,
        "output_scores": True,
        "do_sample": bool(payload.get("do_sample", False)),
        "temperature": float(payload.get("temperature") or 1.0),
        "top_p": float(payload.get("top_p") or 1.0),
    }
    holder: dict[str, Any] = {}

    def _run() -> None:
        try:
            holder["output"] = backend.model.generate(**gen_kwargs)
        except Exception as exc:  # surface generation errors on the main loop
            holder["error"] = exc

    worker = threading.Thread(target=_run)
    worker.start()
    for piece in streamer:
        if piece:
            yield {"token": piece}
    worker.join()
    if "error" in holder:
        raise holder["error"]
    output = holder["output"]

    sequences = output.sequences
    generated_ids = [int(token_id) for token_id in sequences[0, prompt_length:].detach().cpu().tolist()]
    response = backend.tokenizer.decode(generated_ids, skip_special_tokens=True)
    tokens = backend.tokenizer.convert_ids_to_tokens(generated_ids, skip_special_tokens=False)
    token_logprobs = []
    for token_id, logits in zip(generated_ids, output.scores, strict=False):
        import torch

        log_probs = torch.log_softmax(logits[0], dim=-1)
        token_logprobs.append(float(log_probs[token_id].detach().cpu().item()))
    yield {
        "done": True,
        "response": response,
        "num_tokens": len(generated_ids),
        "latency_seconds": round(time.time() - started, 2),
        "tokens": _display_tokens(backend, tokens),
        "token_logprobs": token_logprobs,
    }


def action_sample(ctx: WorkerContext, payload: dict[str, Any]) -> dict[str, Any]:
    backend = ctx.backend
    prompt = str(payload.get("prompt") or "")
    n_samples = int(payload.get("n_samples") or 5)
    max_new_tokens = int(payload.get("max_new_tokens") or 32)
    if payload.get("mode") == "hidden":
        hidden_state_layer = int(payload.get("hidden_state_layer", -1))
        texts, vectors = [], []
        for _ in range(max(2, n_samples)):
            generation = backend.generate_with_scores(
                prompt, max_new_tokens=max_new_tokens, do_sample=True, temperature=1.0, top_p=0.95
            )
            texts.append(generation.response)
            vectors.append(_pooled_generated_hidden(backend, prompt, generation, hidden_state_layer))
        return {"texts": texts, "vectors": vectors}
    texts = []
    for _ in range(max(1, n_samples)):
        generation = backend.generate_with_scores(
            prompt, max_new_tokens=int(payload.get("max_new_tokens") or 64),
            do_sample=True, temperature=float(payload.get("temperature") or 1.0),
            top_p=float(payload.get("top_p") or 0.95),
        )
        texts.append(generation.response)
    return {"texts": texts}


def action_sample_stream(ctx: WorkerContext, payload: dict[str, Any]):
    """逐样本产出：{"sample_index", "text"} … 最后 {"done": True, …}（作为 result）。

    与 action_sample 相同的生成配置,但每完成一条样本即推送一次,
    前端可边抽边渲染;hidden 模式在最后一个块带回 vectors(供谱分析缓存)。
    """
    backend = ctx.backend
    prompt = str(payload.get("prompt") or "")
    n_samples = int(payload.get("n_samples") or 5)
    texts = []
    if payload.get("mode") == "hidden":
        hidden_state_layer = int(payload.get("hidden_state_layer", -1))
        vectors = []
        for i in range(max(2, n_samples)):
            generation = backend.generate_with_scores(
                prompt, max_new_tokens=int(payload.get("max_new_tokens") or 32),
                do_sample=True, temperature=1.0, top_p=0.95,
            )
            texts.append(generation.response)
            vectors.append(_pooled_generated_hidden(backend, prompt, generation, hidden_state_layer))
            yield {"sample_index": i, "text": generation.response}
        yield {"done": True, "texts": texts, "vectors": vectors, "n_samples": len(texts)}
        return
    for i in range(max(1, n_samples)):
        generation = backend.generate_with_scores(
            prompt, max_new_tokens=int(payload.get("max_new_tokens") or 64),
            do_sample=True, temperature=float(payload.get("temperature") or 1.0),
            top_p=float(payload.get("top_p") or 0.95),
        )
        texts.append(generation.response)
        yield {"sample_index": i, "text": generation.response}
    yield {"done": True, "texts": texts}


def action_detect_whitebox(ctx: WorkerContext, payload: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    backend = ctx.backend
    prompt = str(payload.get("prompt") or "")
    method = str(payload.get("method") or "")
    max_new_tokens = int(payload.get("max_new_tokens") or 128)
    n_samples = int(payload.get("n_samples") or 5)
    hidden_state_layer = int(payload.get("hidden_state_layer", -1))
    generate_kwargs = dict(payload.get("generate_kwargs") or {})
    if method not in WHITEBOX_METHODS:
        raise RealBackendError(f"未知白盒方法: {method}")

    if method in {"eigenscore", "effective_rank"}:
        started = time.time()
        cached = payload.get("cached_matrix")
        if cached is not None:
            matrix = np.asarray(cached, dtype=float)
        else:
            vectors = []
            for _ in range(max(2, n_samples)):
                generation = backend.generate_with_scores(prompt, max_new_tokens=max_new_tokens, **generate_kwargs)
                vectors.append(_pooled_generated_hidden(backend, prompt, generation, hidden_state_layer))
            matrix = np.vstack(vectors)

        # 工具包的 EigenScore risk=sigmoid(raw) 未校准、EffectiveRank 的
        # "坍缩即风险"方向是针对单回答 token 矩阵的；对多样本一致性场景
        # （INSIDE 语义：样本表示越聚集 = 模型越确定 = 幻觉风险越低），
        # 这里在适配层按文献方向重算最终值，并暴露原始谱。
        centered = matrix - matrix.mean(axis=0, keepdims=True)
        gram = centered @ centered.T / (matrix.shape[0] - 1)
        eigenvalues = np.clip(np.linalg.eigvalsh(gram), 0.0, None)
        spectrum = [round(float(value), 2) for value in eigenvalues]
        singular_values = np.linalg.svd(matrix, compute_uv=False)
        total = float(singular_values.sum())
        probs = singular_values / total if total > 0 else np.ones_like(singular_values) / len(singular_values)
        spectral_entropy = float(-np.sum(probs * np.log(probs + 1e-12)))
        effective_rank = float(np.exp(spectral_entropy))
        max_rank = max(1, min(matrix.shape))
        # 多样本一致性语义：秩越低 = 表示越聚集 = 越确定；秩越高 = 越分散 = 越不确定
        diversity = max(0.0, min(1.0, (effective_rank - 1.0) / (max_rank - 1.0))) if max_rank > 1 else 0.0
        risk = round(diversity, 4)
        score = round(1.0 - risk, 4)
        return {
            "final": {
                "method": method,
                "signal_type": "generation_confidence",
                "score": score,
                "risk": risk,
                "is_hallucinated": risk >= 0.5,
            },
            "intermediates": {
                "n_samples": int(matrix.shape[0]),
                "hidden_dim": int(matrix.shape[1]),
                "hidden_state_layer": hidden_state_layer,
                "effective_rank": round(effective_rank, 3),
                "spectral_entropy": round(spectral_entropy, 3),
                "eigenvalues_gram": spectrum,
                "note": (
                    "方法语义（INSIDE）：n 条独立回答各取生成 token 的平均隐状态向量，"
                    "谱分析衡量样本间一致性——表示越聚集（有效秩低）= 模型越确定 = 风险越低；"
                    "表示越分散（有效秩高）= 模型在猜 = 风险越高。绝对阈值需在验证集上拟合。"
                ),
            },
            "per_sample": [],
            "latency_seconds": round(time.time() - started, 2),
        }

    started = time.time()
    generation = backend.generate_with_scores(prompt, max_new_tokens=max_new_tokens, **generate_kwargs)
    example = generation.to_detection_example()
    scorer = {"mtp": MTPScorer, "lntp": LNTPScorer, "token_entropy": TokenEntropyScorer}[method]()
    result = scorer.score(example)
    intermediates: dict[str, Any] = {
        "tokens": _display_tokens(backend, generation.tokens),
        "token_logprobs": generation.token_logprobs,
        "top_logprobs": generation.top_logprob_entries,
    }
    if method == "token_entropy":
        per_token = [-float(lp) for lp in generation.token_logprobs]
        intermediates["per_token_entropy"] = per_token
        intermediates["mean_entropy"] = round(sum(per_token) / max(1, len(per_token)), 4)
        intermediates["note"] = "entropy = -log p(token)，均值即这段生成的不确定性"
    return _detection_payload(result, started, intermediates=intermediates)


def action_detect_blackbox(ctx: WorkerContext, payload: dict[str, Any]) -> dict[str, Any]:
    backend = ctx.backend
    prompt = str(payload.get("prompt") or "")
    method = str(payload.get("method") or "")
    response = payload.get("response") or None
    samples = payload.get("samples") or None
    num_samples = int(payload.get("num_samples") or 5)
    max_sample_tokens = int(payload.get("max_sample_tokens") or 64)
    sample_kwargs = dict(payload.get("sample_kwargs") or {})
    if method not in BLACKBOX_METHODS:
        raise RealBackendError(f"未知黑盒方法: {method}")
    started = time.time()
    if not response:
        generation = backend.generate_with_scores(prompt, max_new_tokens=max_sample_tokens)
        response = generation.response
    if not samples:
        samples = action_sample(ctx, {
            "mode": "text", "prompt": prompt, "n_samples": num_samples,
            "max_new_tokens": max_sample_tokens,
            "temperature": sample_kwargs.pop("temperature", 1.0),
            "top_p": sample_kwargs.pop("top_p", 0.95),
        })["texts"]

    example = DetectionExample(response=response, prompt=prompt, samples=samples)
    per_sample: list[dict[str, Any]] = {}

    if method == "exact_match":
        result = ExactMatchConsistencyScorer().score(example)
        intermediates: dict[str, Any] = {"samples": samples}
    elif method == "selfcheck_ngram":
        scorer = SelfCheckNgramScorer(n=int(sample_kwargs.pop("n", 1)))
        sentences = split_sentences(response)
        results = scorer.score_sentences(example, sentences)
        intermediates = _sentence_intermediates(sentences, results, samples)
        result = _aggregate_sentence_results(results)
    elif method == "response_cosine":
        result = ResponseCosineConsistencyScorer(ctx.aux.embedding()).score(example)
        intermediates = {"samples": samples}
    elif method == "semantic_entropy":
        result = ResponseSemanticEntropyScorer(ctx.aux.nli()).score(example)
        intermediates = {"samples": samples}
    elif method == "selfcheck_nli":
        sentences = split_sentences(response)
        results = SelfCheckNLIScorer(ctx.aux.nli()).score_sentences(example, sentences)
        intermediates = _sentence_intermediates(sentences, results, samples)
        result = _aggregate_sentence_results(results)
    elif method == "bertscore":
        from hallucination.detection.backends.embeddings import (
            BERTScoreSimilarityBackend,
        )

        sentences = split_sentences(response)
        scorer = SelfCheckBERTScoreScorer(BERTScoreSimilarityBackend())
        results = scorer.score_sentences(example, sentences)
        intermediates = _sentence_intermediates(sentences, results, samples)
        result = _aggregate_sentence_results(results)
    elif method == "p_true":
        backend_with_generate = _GenerateAdapter(ctx)
        result = PTrueScorer(backend_with_generate).score(example)
        intermediates = {"samples": samples, "note": "P(True) 另需少量采样做头脑风暴，已自动完成"}
    else:  # pragma: no cover - guarded above
        raise RealBackendError(f"未知黑盒方法: {method}")

    return _detection_payload(result, started, intermediates=intermediates, per_sample=per_sample)


def action_mitigate(ctx: WorkerContext, payload: dict[str, Any]) -> dict[str, Any]:
    from hallucination.mitigation import Mitigator

    method = str(payload.get("method") or "")
    if method not in MITIGATION_METHODS:
        raise RealBackendError(f"未知缓解方法: {method}（CAA 已忽略）")
    backend = ctx.backend
    probe_arg = str(payload.get("probe") or "") or None
    if probe_arg and Path(probe_arg).is_dir():
        raise RealBackendError(
            "probe 路径是目录：请填入拟合产物的文件路径（.json）；"
            "可重新点击「拟合 probe」自动生成"
        )
    started = time.time()
    mitigator = Mitigator(
        method=method,
        model=str(ctx.cfg.get("model") or "loaded"),
        backend="hf",
        device=backend.device,
        seed=0,
        probe=str(payload.get("probe") or "") or None,
        **(payload.get("method_args") or {}),
    )
    mitigator._engine = ctx.engine  # same weights, no second copy
    report = mitigator.mitigate(
        str(payload.get("prompt") or ""),
        context=payload.get("context") or None,
        max_new_tokens=int(payload.get("max_new_tokens") or 128),
        **(payload.get("generate_kwargs") or {}),
    )
    return {
        "method": report.method,
        "baseline": report.baseline,
        "mitigated": report.response,
        "trace": report.trace,
        "warnings": report.warnings,
        "latency_seconds": round(time.time() - started, 2),
    }


def action_fit_iti(ctx: WorkerContext, payload: dict[str, Any]):
    """ITI probe 拟合生成器：{"log": 进度} … 最后一个 yield 是 done 摘要（作为 result）。

    TruthfulQA 表（parquet/csv）→ 转换为带标签样本 → 逐头激活收集 →
    官方协议（K 折/CoM/随机方向可配）拟合 → 保存 probe 产物。
    """
    import queue
    from pathlib import Path

    from hallucination.mitigation.datasets import convert
    from hallucination.mitigation.methods.iti import ITIConfig, fit_iti

    dataset_path = str(payload.get("dataset_path") or "").strip()
    probe_path = str(payload.get("probe") or "").strip()
    if not dataset_path:
        raise RealBackendError("缺少数据集路径：请先在参数卡填写 dataset_path")
    if not probe_path:
        raise RealBackendError("缺少 probe 保存路径：请先填写 probe 路径")
    target = Path(probe_path).expanduser()
    if not target.is_absolute():
        target = Path(__file__).resolve().parents[1] / target  # toolkit root
    if target.is_dir():
        # 常见误用：填了目录而非文件 → 自动命名产物文件，避免 IsADirectoryError
        target = target / f"iti_probe_{time.strftime('%Y%m%d_%H%M%S')}.json"
        yield {"log": f"probe 路径是目录，已自动命名产物文件：{target}"}
    target.parent.mkdir(parents=True, exist_ok=True)
    yield {"log": f"probe 产物将保存到 {target}"}
    engine = ctx.engine
    style = str(payload.get("qa_style") or "chat")
    if style not in {"completion", "chat"}:
        raise RealBackendError(f"qa_style 仅支持 completion/chat，收到 {style!r}")
    limit = payload.get("limit")
    yield {"log": f"读取并转换数据集 {dataset_path} …"}
    samples = convert(
        str(payload.get("dataset") or "truthfulqa"),
        dataset_path,
        config=str(payload.get("qa_config") or "generation"),
        style=style,
        limit=int(limit) if str(limit or "").strip() else None,
    )
    questions = {str(sample.get("question")) for sample in samples}
    yield {"log": f"转换完成：{len(samples)} 条带标签样本 / {len(questions)} 题（style={style}）"}
    direction = str(payload.get("direction") or "coef")
    config = ITIConfig(
        top_k=int(payload.get("top_k") or 48),
        alpha=float(payload.get("alpha") or 15.0),
        chat=(style == "chat"),
        protocol=str(payload.get("protocol") or "official"),
        num_folds=int(payload.get("folds") or 2),
        val_ratio=float(payload.get("val_ratio") or 0.2),
        use_center_of_mass=(direction == "com"),
        use_random_dir=(direction == "random"),
    )
    started = time.time()
    log_queue: queue.Queue = queue.Queue()

    def _progress(message: str) -> None:
        log_queue.put({"log": message})

    result: dict[str, Any] = {}

    def _run() -> None:
        try:
            result["artifact"] = fit_iti(engine, samples, config, progress=_progress)
        except Exception as exc:  # propagate to the stream after join
            result["error"] = exc

    worker = threading.Thread(target=_run)
    worker.start()
    while worker.is_alive():
        try:
            yield log_queue.get(timeout=0.2)
        except queue.Empty:
            continue
    while True:
        try:
            yield log_queue.get_nowait()
        except queue.Empty:
            break
    if "error" in result:
        raise result["error"]
    artifact = result["artifact"]
    artifact.save(target)
    best = max((head.accuracy for head in artifact.heads), default=0.0)
    yield {
        "done": True,
        "artifact_path": str(target),
        "heads": len(artifact.heads),
        "best_accuracy": round(best, 4),
        "latency_seconds": round(time.time() - started, 1),
        "protocol": artifact.metadata.get("protocol"),
    }


def action_probe(ctx: WorkerContext, payload: dict[str, Any]) -> dict[str, Any]:
    """预检：完整加载一次模型验证可用性；结果随进程退出释放。"""
    backend = ctx.backend
    try:
        approx_bytes = sum(
            parameter.numel() * parameter.element_size()
            for parameter in backend.model.parameters()
        )
    except Exception:
        approx_bytes = None
    return {"model": ctx.cfg.get("model"), "device": backend.device, "approx_bytes": approx_bytes}


ACTIONS = {
    "generate": action_generate,
    "generate_stream": action_generate_stream,
    "sample": action_sample,
    "sample_stream": action_sample_stream,
    "detect_whitebox": action_detect_whitebox,
    "detect_blackbox": action_detect_blackbox,
    "mitigate": action_mitigate,
    "fit_iti": action_fit_iti,
    "probe": action_probe,
}


def run_action(action: str, payload: dict[str, Any], model_cfg: dict[str, Any], *,
               backend: Any = None, engine: Any = None, aux_cfg: dict[str, Any] | None = None):
    """执行一个动作并产出 NDJSON 块；最后一个块固定为 {"ok": True, "result": …}。

    `backend` / `engine` 供测试注入离线小模型，正式路径不传（按 model_cfg 懒加载）。
    流式动作（generate_stream / fit_iti）的最后一个业务 yield 即 result。
    """
    if action not in ACTIONS:
        raise RealBackendError(f"未知 worker 动作: {action}")
    ctx = WorkerContext(model_cfg, backend=backend, engine=engine, aux_cfg=aux_cfg)
    output = ACTIONS[action](ctx, payload)
    if inspect.isgenerator(output):
        final: Any = None
        for chunk in output:
            yield chunk
            final = chunk
        yield {"ok": True, "result": final}
    else:
        yield {"ok": True, "result": output}


def _json_default(value: Any) -> Any:
    try:
        import numpy as np

        if isinstance(value, np.floating):
            return float(value)
        if isinstance(value, np.integer):
            return int(value)
        if isinstance(value, np.ndarray):
            return value.tolist()
    except ImportError:
        pass
    return str(value)


def main() -> None:
    request = json.loads(sys.stdin.read())
    action = str(request.get("action") or "")
    payload = dict(request.get("payload") or {})
    model_cfg = dict(request.get("model_cfg") or {})
    aux_cfg = dict(request.get("aux_cfg") or {})
    try:
        for chunk in run_action(action, payload, model_cfg, aux_cfg=aux_cfg):
            sys.stdout.write(json.dumps(chunk, ensure_ascii=False, default=_json_default) + "\n")
            sys.stdout.flush()
    except Exception as exc:
        print(f"[worker] {action} 失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.stdout.write(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False) + "\n")
        sys.stdout.flush()
        sys.exit(1)


if __name__ == "__main__":
    main()
