"""Per-call worker process for the Signal Desk workbench (轻服务架构).

The demo server never holds weights. Each real call is dispatched here in a
subprocess: load the causal LM → run the requested action → stream NDJSON to
stdout, so GPU memory is released when the process ends (the repo-root
MODEL_LIFECYCLE.md「轻服务」pattern). By default the server closes stdin after
one request and the process exits right away. With a positive idle window the
server keeps stdin open and the same process serves later requests, reusing
the weights it already loaded; it exits when stdin reaches its end.

Protocol: one JSON request object per stdin line
  {"action": str, "payload": dict, "model_cfg": dict, "aux_cfg": dict}
NDJSON lines on stdout — {"status": {id, text, …}} run phase (locating the model,
downloading with bytes on disk, loading, generating…) / {"log": …} progress /
{"token": …} stream pieces / {"ok": true, "result": …} final, or
{"ok": false, "error": …} on failure.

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


def _toolkit_path(raw: str) -> Path:
    """相对路径按工具包根目录解析（worker 的 cwd 是 web_demo，不能按进程 cwd 解析）。"""
    path = Path(str(raw)).expanduser()
    return path if path.is_absolute() else ROOT / path


def _log_stderr(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


# 阶段提示里值得在页面「运行日志」里留一行的那些状态块（每个状态只记一次；下载进度每秒刷新，不逐条记）
_LOGGED_STATUS = {
    "locating": "model", "local_model": "model", "downloading": "model", "downloaded": "model",
    "loading": "model", "ready": "model", "aux_nli": "aux", "aux_embedding": "aux", "judge": "judge",
    "generating": "generate", "detecting": "detect", "mitigating": "mitigate",
}
_LOGGED: set[str] = set()
_T0 = time.time()


def _log_entry(stage: str, text: str, **extra: Any) -> dict[str, Any]:
    """一条运行日志 {"stage", "text", "t"}：t 是 worker 启动后的秒数，页面显示为行首时间。"""
    return {"stage": stage, "text": text, "t": round(time.time() - _T0, 1), **extra}


def _log(stage: str, text: str, **extra: Any) -> None:
    """往协议流写一行日志块 {"log": {"stage", "text", "t", …}}，页面的运行日志框逐行显示。"""
    sys.stdout.write(json.dumps({"log": _log_entry(stage, text, **extra)}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _status(status_id: str, text: str, **extra: Any) -> None:
    """往协议流写一行状态块 {"status": {"id", "text", …}}，页面据此显示「正在加载模型…」之类的提示。

    文案按本次请求的语言取自 messages/。与结果块同走 stdout：发状态的业务代码都在主线程顺序执行，顺序有保证。
    _LOGGED_STATUS 里的状态同时记进运行日志。"""
    sys.stdout.write(json.dumps({"status": {"id": status_id, "text": text, **extra}}, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    stage = _LOGGED_STATUS.get(status_id)
    if stage and status_id not in _LOGGED:
        _LOGGED.add(status_id)
        _log(stage, text)


def _format_bytes(count: int) -> str:
    size = float(count)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


_DOWNLOAD_STARTED: dict[str, float] = {}
_DOWNLOAD_STALL_SECONDS = 20


def _model_progress(stage: str, **info: Any) -> None:
    """resolve_model_path 的进度回调 → 状态块：复用本地副本、下载中（带已下载字节）、下载完成。"""
    if stage == "local":
        _DOWNLOAD_STARTED.clear()
        _status("local_model", tr("status.local_model"))
    elif stage == "download":
        started = _DOWNLOAD_STARTED.setdefault("at", time.time())
        received = int(info.get("received") or 0)
        total = info.get("total")
        if not received and time.time() - started >= _DOWNLOAD_STALL_SECONDS:
            # 一直没收到字节：多半连不上 Hub（需要镜像或代理）。如实说出来，不让用户对着「0 B」干等。
            _status("downloading", tr("status.downloading.stalled"), percent=None, stalled=True)
            return
        if total:
            percent = min(100, round(received / int(total) * 100))
            _status("downloading", tr("status.downloading", received=_format_bytes(received),
                                      total=_format_bytes(int(total)), percent=percent), percent=percent)
        else:
            _status("downloading", tr("status.downloading.total_unknown", received=_format_bytes(received)))
    elif stage == "downloaded":
        _DOWNLOAD_STARTED.clear()
        _status("downloaded", tr("status.downloaded"))


def _model_source(raw: Any) -> str:
    """本地路径原样加载；仓库 ID 解析到 models/<org>/<name>：已有完整快照就离线复用，否则下载到那里
    （repo-root MODEL_SNAPSHOT.md）。只在真正加载权重的路径上调用。

    下载日志走 stderr：worker 的 stdout 是给服务端的 NDJSON 协议流，不能混入纯文本。"""
    path = _toolkit_path(str(raw))
    if path.is_dir():
        return str(path)
    _status("locating", tr("status.locating", model=str(raw)))
    return resolve_model_path(str(raw), log=_log_stderr, progress=_model_progress)

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

# HuggingFace 模型下载默认走镜像（已设置 HF_ENDPOINT 时不覆盖）。huggingface_hub 在导入时读取该变量，
# 所以要赶在下面任何 transformers / huggingface_hub 导入之前。
from hallucination.model_paths import use_default_hf_endpoint  # noqa: E402

use_default_hf_endpoint()

from lang import tr  # noqa: E402
from real_backend import (  # noqa: E402  (sys.path setup above)
    BLACKBOX_METHODS,
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_NLI_MODEL,
    MITIGATION_METHODS,
    WHITEBOX_METHODS,
    RealBackendError,
)
from viz import (  # noqa: E402
    MATRIX_COLS,
    detection_compare,
    detection_token_marks,
    detection_verdict,
    detection_viz,
    detection_warnings,
    factscore_rows,
    mitigation_changed,
    mitigation_compare,
    mitigation_marks,
    mitigation_viz,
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
from hallucination.model_paths import resolve_model_path  # noqa: E402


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
                source = _model_source(self.nli_source)
                print(f"[worker] 懒加载辅助模型 NLI: {source}", file=sys.stderr)
                _status("aux_nli", tr("status.aux.nli", model=source))
                self._nli = BidirectionalNLIBackend(model_name=source, device=_resolve_device(self.nli_device))
            return self._nli

    def embedding(self) -> SentenceTransformerEmbeddingBackend:
        with self._lock:
            if self._embedding is None:
                source = _model_source(self.embedding_source)
                print(f"[worker] 懒加载辅助模型句向量: {source}", file=sys.stderr)
                _status("aux_embedding", tr("status.aux.embedding", model=source))
                self._embedding = SentenceTransformerEmbeddingBackend(
                    model_name=source, device=_resolve_device(self.embedding_device)
                )
            return self._embedding


def _middle_layer(backend: HuggingFaceWhiteBoxBackend) -> int:
    config = getattr(getattr(backend, "model", None), "config", None)
    layers = int(getattr(config, "num_hidden_layers", 0) or 0)
    if layers <= 0:
        raise RealBackendError(tr("error.layer_unknown"))
    return max(1, layers // 2)


def _resolve_hidden_layer(backend: HuggingFaceWhiteBoxBackend, raw: Any) -> int:
    """Resolve the UI layer choice to an index.

    Accepts the semantic strings used by the workbench (last / second_last /
    middle) as well as the numeric sentinel -999 used when the UI must speak to
    an older server that still casts the field to int; explicit indices keep
    working for CLI/API callers.
    """
    if isinstance(raw, str):
        value = raw.strip().lower()
        if value in {"", "last", "-1"}:
            return -1
        if value in {"second_last", "second-last", "-2"}:
            return -2
        if value in {"middle", "mid"}:
            return _middle_layer(backend)
        raw = value
    try:
        layer = int(raw)
    except (TypeError, ValueError) as exc:
        raise RealBackendError(tr("error.layer_invalid", value=raw)) from exc
    return _middle_layer(backend) if layer == -999 else layer


def _chat_prompt(backend: HuggingFaceWhiteBoxBackend, prompt: str) -> str:
    tokenizer = backend.tokenizer
    if getattr(tokenizer, "chat_template", None):
        return tokenizer.apply_chat_template(
            [{"role": "user", "content": prompt}], tokenize=False, add_generation_prompt=True
        )
    return prompt


class WorkbenchBackend(HuggingFaceWhiteBoxBackend):
    """Use the model's chat format consistently for workbench generation and sampling."""

    def generate_with_scores(self, prompt: str, **kwargs: Any):
        result = super().generate_with_scores(_chat_prompt(self, prompt), **kwargs)
        result.prompt = prompt
        return result

    def next_token_logprobs(self, prompt: str, candidates: list[str]) -> dict[str, float]:
        """Next-token logprobs under the workbench chat format (P(True) reads `` A`` / `` B``)."""
        return super().next_token_logprobs(_chat_prompt(self, prompt), candidates)


class WorkerContext:
    """Per-call state: one backend + one engine + aux models, freed at process exit
    (or reused across requests when the process stays warm)."""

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
                raise RealBackendError(tr("error.model_missing"))
            device = _resolve_device(self.cfg.get("device"))
            load_kwargs: dict[str, Any] = {"device": device}
            dtype = self.cfg.get("dtype", "auto")
            if dtype and dtype != "auto":
                load_kwargs["torch_dtype"] = dtype
            source = _model_source(model)
            print(f"[worker] 加载模型: {source} @ {device}（本进程结束即释放）", file=sys.stderr)
            _status("loading", tr("status.loading", device=device))
            _log("model", tr("log.model.source", model=source, device=device))
            started = time.time()
            self._backend = WorkbenchBackend.from_pretrained(source, **load_kwargs)
            _status("ready", tr("status.ready", device=str(getattr(self._backend, "device", device)),
                                seconds=round(time.time() - started, 1)))
        return self._backend

    @property
    def engine(self) -> Any:
        if self._engine is None:
            backend = self.backend
            self._engine = HFEngine(backend.model, backend.tokenizer, device=backend.device)
        return self._engine


# -- shared helpers -------------------------------------------------------------

def _display_tokens(backend: HuggingFaceWhiteBoxBackend, tokens: list[str]) -> list[str]:
    """Byte-level BPE 片段 → 可读文本；跨词元的 UTF-8 字符归到完成它的词元。"""
    try:
        pieces: list[str] = []
        previous = ""
        for index in range(len(tokens)):
            current = backend.tokenizer.convert_tokens_to_string(tokens[: index + 1]) or ""
            common = 0
            while common < min(len(previous), len(current)) and previous[common] == current[common]:
                common += 1
            removed = len(previous) - common
            for earlier in range(len(pieces) - 1, -1, -1):
                if not removed:
                    break
                count = min(len(pieces[earlier]), removed)
                pieces[earlier] = pieces[earlier][:-count] if count else pieces[earlier]
                removed -= count
            pieces.append(current[common:])
            previous = current
        return pieces
    except Exception:
        return tokens


def _text_pieces(backend: HuggingFaceWhiteBoxBackend, text: str) -> tuple[list[str], list[int]]:
    """一段输出文本按模型分词器重新切分：返回可读的词元片段与词元 id（结果展示框的词元级标注用）。"""
    encoded = backend.tokenizer(text, add_special_tokens=False)
    ids = list(encoded["input_ids"])
    ids = [int(value) for value in ids]
    tokens = backend.tokenizer.convert_ids_to_tokens(ids, skip_special_tokens=False) if ids else []
    return _display_tokens(backend, tokens), ids


def _name_special_tokens(backend: HuggingFaceWhiteBoxBackend, trace: dict[str, Any] | None) -> None:
    """trace 里用 decode() 得到的词元文本，对结束符等特殊词元是空串；换成词表里的写法（如 <im_end>），
    过程表格的最后一行才不会是空白格。只改展示用的文本字段，词元 id 不变。"""
    tokenizer = getattr(backend, "tokenizer", None)
    if tokenizer is None or not isinstance(trace, dict):
        return
    pairs = (
        ("chosen_text", "chosen_token"), ("baseline_text", "baseline_token"),
        ("context_top_text", "context_top"), ("no_context_top_text", "no_context_top"),
    )
    for step in trace.get("steps") or []:
        if not isinstance(step, dict):
            continue
        for text_key, id_key in pairs:
            token_id = step.get(id_key)
            if step.get(text_key) == "" and isinstance(token_id, int):
                names = tokenizer.convert_ids_to_tokens([token_id])
                if names and names[0]:
                    step[text_key] = str(names[0])


def _sentence_intermediates(sentences: list[str], results: list[Any], samples: list[str]) -> dict[str, Any]:
    return {
        "sentences": sentences,
        "sentence_risk": [round(float(item.risk), 4) for item in results],
        "samples": samples,
        # 逐句原始诊断（NLI 三类概率 / n-gram 覆盖 / BERTScore 匹配）供结果可视化使用
        "sentence_details": [
            {"sentence": sentence, "risk": round(float(item.risk), 4), "raw": item.raw}
            for sentence, item in zip(sentences, results, strict=False)
        ],
    }


def _pooled_generated_hidden(backend: HuggingFaceWhiteBoxBackend, prompt: str,
                             generation: Any, layer: int) -> list[float]:
    """Mean hidden state over the generated tokens, cast to float32.

    Re-implemented here because the toolkit's own extraction cannot convert
    bfloat16 tensors to numpy.
    """
    import torch

    encoded = backend.tokenizer(_chat_prompt(backend, prompt), return_tensors="pt")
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


def _load_evidence_corpus(path: Path) -> list[Any]:
    """Load a small evidence corpus for FActScore from JSON/JSONL/CSV."""
    from hallucination.detection.core.results import Evidence

    try:
        suffix = path.suffix.lower()
        records: list[Any] = []
        if suffix == ".csv":
            import csv

            with path.open("r", encoding="utf-8", newline="") as handle:
                records = list(csv.DictReader(handle))
        elif suffix in {".jsonl", ".ndjson"}:
            records = [
                json.loads(line)
                for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        else:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for key in ("evidence", "documents", "items", "data"):
                    if isinstance(data.get(key), list):
                        records = data[key]
                        break
                else:
                    records = [data]
            else:
                records = data
    except (OSError, ValueError) as exc:
        raise RealBackendError(tr("error.evidence_unreadable", error=exc)) from exc

    documents = []
    for record in records:
        if not isinstance(record, dict):
            continue
        title = str(record.get("title") or record.get("name") or record.get("id") or "").strip() or None
        snippet = str(
            record.get("snippet")
            or record.get("text")
            or record.get("content")
            or record.get("body")
            or ""
        ).strip() or None
        if not snippet and not title:
            continue
        documents.append(
            Evidence(
                source=str(record.get("source") or "") or None,
                title=title,
                url=str(record.get("url") or "") or None,
                snippet=snippet or title,
                metadata={},
            )
        )
    if not documents:
        raise RealBackendError(tr("error.evidence_empty", path=path))
    return documents[:20000]


def _aggregate_sentence_results(results: list[Any]) -> Any:
    class _Aggregated:
        def __init__(self, items: list[Any]) -> None:
            self.score = sum(float(item.score) for item in items) / max(1, len(items))
            self.risk = sum(float(item.risk) for item in items) / max(1, len(items))
            self.method = items[0].method if items else "sentence"
            self.signal_type = items[0].signal_type if items else "self_consistency"
            self.level = "response"
    return _Aggregated(results)


def _log_verdict(method: str, result: Any, started: float) -> None:
    risk = float(getattr(result, "risk", 0.0))
    _log("done", tr(
        "log.detect.hallucinated" if risk >= 0.5 else "log.detect.trusted",
        method=method, score=round(float(getattr(result, "score", 0.0)), 4), risk=round(risk, 4),
        seconds=round(time.time() - started, 1),
    ))


def _log_sentences(sentences: list[str], results: list[Any], limit: int = 8) -> None:
    """逐句风险（SelfCheck-NLI / n-gram / BERTScore）：最多记 limit 句，其余只报数量。"""
    for sentence, item in zip(sentences[:limit], results, strict=False):
        _log("detect", tr("log.detect.sentence", risk=round(float(item.risk), 4), sentence=sentence))
    if len(sentences) > limit:
        _log("detect", tr("log.detect.sentence_more", count=len(sentences) - limit))


def _detection_payload(result: Any, started: float, *, intermediates: dict[str, Any],
                       per_sample: list[dict[str, Any]] | None = None,
                       prompt: str = "", response: str = "") -> dict[str, Any]:
    return {
        "prompt": prompt,
        "response": response,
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


def _with_detection_viz(payload: dict[str, Any], method: str) -> dict[str, Any]:
    """Attach the preset-style display data; a viz bug must never break detection.

    结果展示框读 ``compare``（结论卡）、``token_marks``（词元级标注）与 ``warnings``（结果说明），
    过程框读 ``viz``；``verdict`` 是结论卡的扁平形式，保留给旧页面与测试。
    """
    try:
        payload["verdict"] = detection_verdict(method, payload)
    except Exception:
        payload["verdict"] = None
    for key, build, fallback in (
        ("compare", detection_compare, None),
        ("token_marks", detection_token_marks, None),
        ("viz", detection_viz, []),
        ("warnings", detection_warnings, []),
    ):
        try:
            payload[key] = build(method, payload)
        except Exception:
            payload[key] = fallback
    return payload


class _GenerateAdapter:
    """Expose context-level generate under the .generate() name PTrueScorer expects."""

    def __init__(self, ctx: WorkerContext) -> None:
        self._ctx = ctx

    def generate(self, prompt: str, **kwargs: Any) -> str:
        return action_generate(self._ctx, {"prompt": prompt, "max_new_tokens": int(kwargs.get("max_new_tokens", 96))}).get("response", "")


class _JudgeBackend:
    """LLM 评审用的独立模型：按参数里给的路径临时加载，随本进程退出释放。

    评审提示词是独立的指令文本，这里同样套用该模型的对话模板，与其问答格式保持一致。"""

    def __init__(self, model_name: str, *, device: str, dtype: Any, max_new_tokens: int) -> None:
        _status("judge", tr("status.judge"))
        source = _model_source(model_name)
        load_kwargs: dict[str, Any] = {"device": device}
        if dtype and dtype != "auto":
            load_kwargs["torch_dtype"] = dtype
        print(f"[worker] 加载评审模型: {source} @ {device}（本进程结束即释放）", file=sys.stderr)
        _log("judge", tr("log.model.source", model=source, device=device))
        self._backend = WorkbenchBackend.from_pretrained(source, **load_kwargs)
        self.model_name = source
        self.max_new_tokens = max_new_tokens

    def generate(self, prompt: str, **kwargs: Any) -> str:
        # 评审只要判定结果，固定贪心解码（temperature=0），不受采样参数影响
        return self._backend.generate_with_scores(
            prompt, max_new_tokens=self.max_new_tokens, do_sample=False,
        ).response


# -- actions ----------------------------------------------------------------------

def action_generate(ctx: WorkerContext, payload: dict[str, Any]) -> dict[str, Any]:
    backend = ctx.backend
    _status("generating", tr("status.generating"))
    started = time.time()
    generation = backend.generate_with_scores(
        str(payload.get("prompt") or ""),
        max_new_tokens=int(payload.get("max_new_tokens") or 128),
        do_sample=bool(payload.get("do_sample", False)),
        temperature=float(payload.get("temperature") or 1.0),
        top_p=float(payload.get("top_p") or 1.0),
        top_k=5,
    )
    _log("done", tr("log.generate.done", tokens=len(generation.token_ids),
                    seconds=round(time.time() - started, 1)))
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
    _status("generating", tr("status.generating"))
    started = time.time()
    encoded = backend.tokenizer(_chat_prompt(backend, prompt), return_tensors="pt")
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
            streamer.end()  # Unblock iteration when generate fails before ending the stream.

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
    display_tokens = _display_tokens(backend, tokens)
    token_logprobs = []
    top_logprob_entries = []
    for token_id, logits in zip(generated_ids, output.scores, strict=False):
        import torch

        log_probs = torch.log_softmax(logits[0], dim=-1)
        token_logprobs.append(float(log_probs[token_id].detach().cpu().item()))
        values, indices = torch.topk(log_probs, k=min(5, log_probs.shape[-1]))
        top_logprob_entries.append([
            [int(index), backend.tokenizer.decode([int(index)], skip_special_tokens=False), float(value)]
            for value, index in zip(values.detach().cpu().tolist(), indices.detach().cpu().tolist(), strict=False)
        ])
    special_ids = set(getattr(backend.tokenizer, "all_special_ids", []) or [])
    _log("done", tr("log.generate.done", tokens=len(generated_ids),
                    seconds=round(time.time() - started, 1)))
    yield {
        "done": True,
        "response": response,
        "num_tokens": len(generated_ids),
        "latency_seconds": round(time.time() - started, 2),
        "tokens": display_tokens,
        "token_logprobs": token_logprobs,
        "evidence": {
            "prompt": prompt,
            "response": response,
            "model": str(ctx.cfg.get("model") or ""),
            "dtype": str(ctx.cfg.get("dtype") or "auto"),
            "token_ids": generated_ids,
            "tokens": tokens,
            "display_tokens": display_tokens,
            "token_logprobs": token_logprobs,
            "top_logprob_entries": top_logprob_entries,
            "token_is_special": [token_id in special_ids for token_id in generated_ids],
        },
    }


def _sampling_status(index: int, total: int) -> None:
    text = tr("status.sampling", index=index + 1, total=total)
    _status("sampling", text, index=index + 1, total=total)
    # 日志里先占一行「样本 i」；生成完成后 _sample_done 就地换成样本正文
    _log("sample", text, row=f"sample-{index + 1}")


def _sample_done(index: int, text: str) -> None:
    _log("sample", text, row=f"sample-{index + 1}")


def action_sample(ctx: WorkerContext, payload: dict[str, Any]) -> dict[str, Any]:
    backend = ctx.backend
    prompt = str(payload.get("prompt") or "")
    n_samples = int(payload.get("n_samples") or 5)
    max_new_tokens = int(payload.get("max_new_tokens") or 32)
    if payload.get("mode") == "hidden":
        hidden_state_layer = _resolve_hidden_layer(backend, payload.get("hidden_state_layer", -1))
        texts, vectors = [], []
        for i in range(max(2, n_samples)):
            _sampling_status(i, max(2, n_samples))
            generation = backend.generate_with_scores(
                prompt, max_new_tokens=max_new_tokens, do_sample=True, temperature=1.0, top_p=0.95
            )
            _sample_done(i, generation.response)
            texts.append(generation.response)
            vectors.append(_pooled_generated_hidden(backend, prompt, generation, hidden_state_layer))
        return {"texts": texts, "vectors": vectors}
    texts = []
    for i in range(max(1, n_samples)):
        _sampling_status(i, max(1, n_samples))
        generation = backend.generate_with_scores(
            prompt, max_new_tokens=int(payload.get("max_new_tokens") or 64),
            do_sample=True, temperature=float(payload.get("temperature") or 1.0),
            top_p=float(payload.get("top_p") or 0.95),
        )
        _sample_done(i, generation.response)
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
        hidden_state_layer = _resolve_hidden_layer(backend, payload.get("hidden_state_layer", -1))
        vectors = []
        for i in range(max(2, n_samples)):
            _sampling_status(i, max(2, n_samples))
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
        _sampling_status(i, max(1, n_samples))
        generation = backend.generate_with_scores(
            prompt, max_new_tokens=int(payload.get("max_new_tokens") or 64),
            do_sample=True, temperature=float(payload.get("temperature") or 1.0),
            top_p=float(payload.get("top_p") or 0.95),
        )
        _sample_done(i, generation.response)
        texts.append(generation.response)
        yield {"sample_index": i, "text": generation.response}
    yield {"done": True, "texts": texts}


def action_detect_whitebox(ctx: WorkerContext, payload: dict[str, Any]) -> dict[str, Any]:
    import numpy as np

    _status("detecting", tr("status.detecting"))
    prompt = str(payload.get("prompt") or "")
    method = str(payload.get("method") or "")
    n_samples = int(payload.get("n_samples") or 5)
    if method not in WHITEBOX_METHODS:
        raise RealBackendError(tr("error.unknown_whitebox", method=method))
    _log("detect", tr("log.detect.start", method=method,
                      samples=n_samples if method in {"eigenscore", "effective_rank"} else 1))

    if method in {"eigenscore", "effective_rank"}:
        backend = ctx.backend
        hidden_state_layer = _resolve_hidden_layer(backend, payload.get("hidden_state_layer", -1))
        started = time.time()
        cached = payload.get("cached_matrix")
        texts = [str(value) for value in (payload.get("cached_texts") or [])]
        if cached is None:
            raise RealBackendError(tr("error.hidden_sample_missing"))
        matrix = np.asarray(cached, dtype=float)

        # 两个实时方法共用有效秩的多样本不确定性风险映射；EigenScore
        # 的未校准 sigmoid 只在通用打分器中使用，这里另行展示原始谱分数。
        centered = matrix - matrix.mean(axis=0, keepdims=True)
        gram = centered @ centered.T / (matrix.shape[0] - 1)
        eigenvalues = np.clip(np.linalg.eigvalsh(gram), 0.0, None)
        spectrum = [round(float(value), 6) for value in eigenvalues]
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
        _log("detect", tr("log.detect.spectrum", rank=round(effective_rank, 3), entropy=round(spectral_entropy, 3),
                          samples=int(matrix.shape[0]), dim=int(matrix.shape[1])))
        _log_verdict(method, type("_R", (), {"risk": risk, "score": score})(), started)
        intermediates: dict[str, Any] = {
            "n_samples": int(matrix.shape[0]),
            "hidden_dim": int(matrix.shape[1]),
            "hidden_state_layer": hidden_state_layer,
            "effective_rank": round(effective_rank, 3),
            "spectral_entropy": round(spectral_entropy, 3),
            "eigenvalues_gram": spectrum,
            "singular_values": [round(float(value), 4) for value in singular_values],
            "max_rank": max_rank,
            "note": tr("note.eigenscore_meaning"),
            # 过程展示用：采样回答的文本，以及矩阵的前几维（完整矩阵有上千维，不进结果）
            "sample_texts": texts,
            "hidden_matrix": [[round(float(value), 4) for value in row[:MATRIX_COLS]] for row in matrix],
            "gram_matrix": [[round(float(value), 4) for value in row] for row in gram],
        }
        if method == "eigenscore":
            # 工具包 EigenScoreScorer 在同一份矩阵上的谱汇总量（mean log10(λ + α)），仅供展示
            from hallucination.detection.whitebox.eigenscore import EigenScoreScorer

            eigen = EigenScoreScorer().score(DetectionExample(response="", hidden_states=matrix))
            intermediates["eigen_score"] = round(float(eigen.raw["raw_score"]), 4)
            intermediates["eigen_alpha"] = float(eigen.raw["alpha"])
        payload = {
            "prompt": prompt,
            "response": "",
            "final": {
                "method": method,
                "signal_type": "generation_confidence",
                "score": score,
                "risk": risk,
                "is_hallucinated": risk >= 0.5,
            },
            "intermediates": intermediates,
            "per_sample": [],
            "latency_seconds": round(time.time() - started, 2),
        }
        return _with_detection_viz(payload, method)

    started = time.time()
    evidence = payload.get("generation_evidence")
    response = payload.get("response")
    if not isinstance(evidence, dict) or not isinstance(response, str):
        raise RealBackendError(tr("error.whitebox_evidence_missing"))
    token_ids = [int(value) for value in (evidence.get("token_ids") or [])]
    tokens = [str(value) for value in (evidence.get("tokens") or [])]
    display_tokens = [str(value) for value in (evidence.get("display_tokens") or [])]
    logprobs = [float(value) for value in (evidence.get("token_logprobs") or [])]
    entries = evidence.get("top_logprob_entries") or []
    special = [bool(value) for value in (evidence.get("token_is_special") or [])]
    if (not token_ids or len({len(token_ids), len(tokens), len(display_tokens), len(logprobs), len(entries), len(special)}) != 1
            or evidence.get("prompt") != prompt or evidence.get("response") != response
            or evidence.get("model") != str(ctx.cfg.get("model") or "")
            or evidence.get("dtype") != str(ctx.cfg.get("dtype") or "auto")):
        raise RealBackendError(tr("error.whitebox_evidence_mismatch"))
    example = DetectionExample(
        prompt=prompt, response=response, token_logprobs=logprobs,
        top_logprob_entries=entries, tokens=tokens, token_is_special=special,
        metadata={"token_ids": token_ids},
    )
    scorer = {"mtp": MTPScorer, "lntp": LNTPScorer, "token_entropy": TokenEntropyScorer}[method]()
    result = scorer.score(example)
    _log("detect", tr("log.detect.tokens", tokens=len(logprobs),
                      logprob=round(sum(logprobs) / max(1, len(logprobs)), 4)))
    _log_verdict(method, result, started)
    display_raw = dict(result.raw)
    if method == "mtp":
        minimum = int(display_raw.get("min_token_index", -1))
        if 0 <= minimum < len(display_tokens) and (minimum >= len(special) or not special[minimum]):
            display_raw["min_token"] = display_tokens[minimum] or tr("viz.token_fragment")
    intermediates = {
        "tokens": display_tokens,
        "token_logprobs": logprobs,
        "top_logprobs": entries,
        "token_is_special": special,  # 结束符等：展示时略去
        "raw": display_raw,
        "scorer_warnings": [str(item) for item in (getattr(result, "warnings", None) or [])],
    }
    if method == "token_entropy":
        per_token = [-float(lp) for lp in logprobs]
        intermediates["per_token_entropy"] = per_token
        intermediates["mean_entropy"] = round(sum(per_token) / max(1, len(per_token)), 4)
        intermediates["raw"] = result.raw
        intermediates["note"] = tr("note.entropy")
    return _with_detection_viz(
        _detection_payload(
            result, started, intermediates=intermediates,
            prompt=prompt, response=response,
        ), method
    )


def action_detect_blackbox(ctx: WorkerContext, payload: dict[str, Any]) -> dict[str, Any]:
    # 主模型按需加载：回答已由页面给出、且方法本身用不到主模型时（如 LLM 评审只加载
    # 评审模型）不去加载主模型，省掉一次权重加载和相应显存
    prompt = str(payload.get("prompt") or "")
    method = str(payload.get("method") or "")
    _status("detecting", tr("status.detecting"))
    response = payload.get("response") or None
    samples = payload.get("samples") or None
    num_samples = int(payload.get("num_samples") or 5)
    max_sample_tokens = int(payload.get("max_sample_tokens") or 64)
    sample_kwargs = dict(payload.get("sample_kwargs") or {})
    if method not in BLACKBOX_METHODS:
        raise RealBackendError(tr("error.unknown_blackbox", method=method))
    started = time.time()
    _log("detect", tr("log.detect.start", method=method, samples=num_samples if method in {
        "exact_match", "response_cosine", "semantic_entropy",
        "selfcheck_ngram", "selfcheck_nli", "bertscore",
    } else 0))
    if not response:
        response = ctx.backend.generate_with_scores(prompt, max_new_tokens=max_sample_tokens).response
    sample_methods = {
        "exact_match", "response_cosine", "semantic_entropy",
        "selfcheck_ngram", "selfcheck_nli", "bertscore",
    }
    if method in sample_methods and not samples:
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
        intermediates: dict[str, Any] = {"samples": samples, "raw": result.raw}
    elif method == "selfcheck_ngram":
        scorer = SelfCheckNgramScorer(n=int(sample_kwargs.pop("n", 1)))
        sentences = split_sentences(response)
        results = scorer.score_sentences(example, sentences)
        intermediates = _sentence_intermediates(sentences, results, samples)
        result = _aggregate_sentence_results(results)
        _log_sentences(sentences, results)
    elif method == "response_cosine":
        embedding = ctx.aux.embedding()
        result = ResponseCosineConsistencyScorer(embedding).score(example)
        # 过程展示要写出实际使用的句向量模型
        intermediates = {"samples": samples, "raw": result.raw, "embedding_model": getattr(embedding, "model_name", "")}
    elif method == "semantic_entropy":
        nli = ctx.aux.nli()
        result = ResponseSemanticEntropyScorer(nli).score(example)
        intermediates = {"samples": samples, "raw": result.raw, "nli_model": getattr(nli, "model_name", "")}
    elif method == "selfcheck_nli":
        sentences = split_sentences(response)
        nli = ctx.aux.nli()
        results = SelfCheckNLIScorer(nli).score_sentences(example, sentences)
        intermediates = _sentence_intermediates(sentences, results, samples)
        intermediates["nli_model"] = getattr(nli, "model_name", "")
        result = _aggregate_sentence_results(results)
        _log_sentences(sentences, results)
    elif method == "bertscore":
        from hallucination.detection.backends.embeddings import (
            BERTScoreSimilarityBackend,
        )

        sentences = split_sentences(response)
        model_type = str(sample_kwargs.pop("model_type", "") or "").strip() or None
        num_layers = None
        if model_type:
            from transformers import AutoConfig

            num_layers = AutoConfig.from_pretrained(model_type).num_hidden_layers
        scorer = SelfCheckBERTScoreScorer(BERTScoreSimilarityBackend(
            model_type=model_type, num_layers=num_layers,
            rescale_with_baseline=model_type is None, device=ctx.backend.device,
        ))
        results = scorer.score_sentences(example, sentences)
        intermediates = _sentence_intermediates(sentences, results, samples)
        intermediates.update({"bertscore_model": model_type or "roberta-large",
                              "rescale_with_baseline": model_type is None})
        result = _aggregate_sentence_results(results)
        _log_sentences(sentences, results)
    elif method == "factscore":
        from hallucination.detection.evidence.factscore import FActScoreScorer
        from hallucination.detection.evidence.retrieval import LocalCorpusRetriever
        from hallucination.detection.evidence.verification import NLIEvidenceVerifier

        evidence_path = str(sample_kwargs.pop("evidence_path", "") or "").strip()
        documents = _load_evidence_corpus(
            _toolkit_path(evidence_path or "examples/data/teaching_evidence.jsonl")
        )
        scorer = FActScoreScorer(
            NLIEvidenceVerifier(ctx.aux.nli()),
            retriever=LocalCorpusRetriever(documents),
        )
        assessment = scorer.assess(example)
        result = assessment.score
        rows = factscore_rows(assessment)
        labels = [row["label"] for row in rows]
        _log("detect", tr("log.detect.claims", total=len(labels),
                          supported=labels.count("supported"), contradicted=labels.count("contradicted")))
        # 过程块用得到回答原文：实时模式按句切分出核验单元
        intermediates = {
            "samples": samples, "claims": rows, "response": response, "raw": result.raw,
            "evidence_per_claim": scorer.evidence_per_claim,
        }
    elif method == "llm_judge":
        from hallucination.detection.judges import LLMJudgeScorer

        judge_source = str(sample_kwargs.pop("judge_model", "") or "").strip()
        if not judge_source:
            raise RealBackendError(tr("error.judge_model_missing"))
        judge_mode = str(sample_kwargs.pop("judge_mode", "") or "").strip() or "binary"
        judge_tokens = int(sample_kwargs.pop("judge_max_new_tokens", 128) or 128)
        judge = _JudgeBackend(
            judge_source,
            device=_resolve_device(None),
            dtype=ctx.cfg.get("dtype", "auto"),
            max_new_tokens=judge_tokens,
        )
        try:
            result = LLMJudgeScorer(judge, mode=judge_mode, judge_name=judge_source).score(example)
        except ValueError as exc:
            # 评审模型没按约定输出 JSON：把它的原话一并带回，便于换模型或加大生成长度
            raise RealBackendError(tr("error.judge_parse", error=exc)) from exc
        intermediates = {"samples": None, "raw": {**result.raw, "judge": judge_source}}
    elif method == "cove_detector":
        from hallucination.detection.blackbox.cove import CoVeScorer

        max_questions = int(sample_kwargs.pop("max_questions", 5) or 5)
        scorer = CoVeScorer(
            _GenerateAdapter(ctx), nli=ctx.aux.nli(), max_questions=max_questions,
        )
        result = scorer.score(example)
        intermediates = {"samples": samples, "raw": result.raw}
    elif method == "p_true":
        # 官方估计量：直接读 " A" 的词元概率，不在 A/B 之间归一化；不需要采样
        result = PTrueScorer(ctx.backend, normalize_ab=False, use_samples_as_brainstorm=False).score(example)
        intermediates = {"samples": samples, "raw": result.raw}
    else:  # pragma: no cover - guarded above
        raise RealBackendError(tr("error.unknown_blackbox", method=method))
    _log_verdict(method, result, started)
    # scorer 自己的告警（如覆盖率不足）随结果带回，显示在「结果说明」里
    intermediates["scorer_warnings"] = [str(item) for item in (getattr(result, "warnings", None) or [])]

    return _with_detection_viz(
        _detection_payload(
            result, started, intermediates=intermediates, per_sample=per_sample,
            prompt=prompt, response=response,
        ),
        method,
    )


def _iti_grid(probe: str | None) -> dict[str, Any] | None:
    """Compact layer x head accuracy grid from the fitted artifact (viz only), plus the fitting facts it records."""
    if not probe:
        return None
    try:
        from hallucination.mitigation.core.artifacts import ITIArtifact

        artifact = ITIArtifact.load(probe)
        layers = int(artifact.model.get("num_layers") or 0)
        heads = int(artifact.model.get("num_heads") or 0)
        if layers <= 0 or heads <= 0:
            return None
        values = [[0.0] * heads for _ in range(layers)]
        for head in artifact.heads:
            if 0 <= head.layer < layers and 0 <= head.head < heads:
                values[head.layer][head.head] = round(float(head.accuracy), 4)
        metadata = artifact.metadata or {}
        samples = sum(int(metadata.get(key) or 0) for key in ("train_size", "val_size"))
        protocol = metadata.get("protocol") or {}
        fit = {
            "val_size": metadata.get("val_size"),
            "num_folds": protocol.get("num_folds"),
            "val_ratio": protocol.get("val_ratio"),
            "direction": protocol.get("direction"),
            "best_accuracy": metadata.get("best_accuracy"),
        }
        return {
            "layers": layers, "heads": heads, "values": values, "samples": samples,
            "fit": {key: value for key, value in fit.items() if value is not None},
        }
    except Exception:
        return None


def _steer_info(probe: str | None) -> dict[str, Any] | None:
    """Fitting facts of a steering artifact for the CAA step view (viz only)."""
    if not probe:
        return None
    try:
        from hallucination.mitigation.core.artifacts import SteeringArtifact

        artifact = SteeringArtifact.load(probe)
        return {
            "pairs": int(artifact.metadata.get("pairs") or 0),
            "pooling": artifact.metadata.get("pooling"),
            "hidden_size": artifact.vector.size,
        }
    except Exception:
        return None


def action_mitigate(ctx: WorkerContext, payload: dict[str, Any]) -> dict[str, Any]:
    from hallucination.mitigation import Mitigator

    method = str(payload.get("method") or "")
    if method not in MITIGATION_METHODS:
        raise RealBackendError(tr("error.unknown_mitigation", method=method))
    backend = ctx.backend
    _status("mitigating", tr("status.mitigating"))
    probe_arg = str(payload.get("probe") or "") or None
    if probe_arg:
        probe_arg = str(_toolkit_path(probe_arg))
        if Path(probe_arg).is_dir():
            raise RealBackendError(tr("error.probe_is_dir"))
    started = time.time()
    method_args = dict(payload.get("method_args") or {})
    _log("mitigate", tr("log.mitigate.start", method=method,
                        max_new_tokens=int(payload.get("max_new_tokens") or 128), args=method_args))
    if method == "cad":
        method_args.setdefault("context_template", "chat")
    mitigator = Mitigator(
        method=method,
        model=str(ctx.cfg.get("model") or "loaded"),
        backend="hf",
        device=backend.device,
        seed=int(ctx.cfg.get("seed") or 0),
        probe=probe_arg,
        **method_args,
    )
    mitigator._engine = ctx.engine  # same weights, no second copy
    prompt = str(payload.get("prompt") or "")
    if method in {"dola", "iti"}:
        prompt = _chat_prompt(backend, prompt)
    report = mitigator.mitigate(
        prompt,
        context=payload.get("context") or None,
        max_new_tokens=int(payload.get("max_new_tokens") or 128),
        **(payload.get("generate_kwargs") or {}),
    )
    _name_special_tokens(backend, report.trace)
    for warning in report.warnings or []:
        _log("mitigate", str(warning))
    _log("done", tr("log.mitigate.done", method=method, baseline=len(report.baseline or ""),
                    mitigated=len(report.response or ""), seconds=round(time.time() - started, 1)))
    warnings = list(report.warnings or [])
    if "\ufffd" in (report.baseline or "") + (report.response or ""):
        warnings.append(tr("warning.mitigation_replacement"))
    result = {
        "method": report.method,
        "baseline": report.baseline,
        "mitigated": report.response,
        "trace": report.trace,
        "warnings": warnings,
        "cost": getattr(report, "cost", None) or {},
        "latency_seconds": round(time.time() - started, 2),
    }
    try:
        result["viz"] = mitigation_viz(
            method,
            result,
            iti_grid=_iti_grid(probe_arg) if method == "iti" else None,
            steer=_steer_info(probe_arg) if method == "caa" else None,
        )
    except Exception:
        result["viz"] = []
    # 结果展示框的输出对照：两张卡的说明取自真实统计，词元级标注取自两段输出的真实词元
    try:
        baseline_pieces, _ = _text_pieces(backend, str(report.baseline or ""))
        mitigated_pieces, mitigated_ids = _text_pieces(backend, str(report.response or ""))
        changed, picks = mitigation_changed(method, report.trace, mitigated_ids)
        result["compare"] = mitigation_compare(
            method, result, baseline_tokens=len(baseline_pieces), mitigated_tokens=len(mitigated_pieces)
        )
        result["token_marks"] = mitigation_marks(
            method, baseline_pieces, mitigated_pieces, changed=changed, picks=picks
        )
    except Exception:
        result["compare"] = None
        result["token_marks"] = None
    return result


def action_fit_iti(ctx: WorkerContext, payload: dict[str, Any]):
    """ITI probe 拟合生成器：{"log": 进度} … 最后一个 yield 是 done 摘要（作为 result）。

    TruthfulQA 表（parquet/csv）→ 转换为带标签样本 → 逐头激活收集 →
    官方协议（K 折/CoM/随机方向可配）拟合 → 保存 probe 产物。
    """
    import queue

    from hallucination.mitigation.datasets import convert
    from hallucination.mitigation.methods.iti import ITIConfig, fit_iti

    dataset_path = str(payload.get("dataset_path") or "").strip()
    probe_path = str(payload.get("probe") or "").strip()
    if not dataset_path:
        raise RealBackendError(tr("error.dataset_missing"))
    if not probe_path:
        raise RealBackendError(tr("error.probe_missing"))
    target = _toolkit_path(probe_path)
    if target.is_dir():
        # 常见误用：填了目录而非文件 → 自动命名产物文件，避免 IsADirectoryError
        target = target / f"iti_probe_{time.strftime('%Y%m%d_%H%M%S')}.json"
        yield {"log": _log_entry("fit", tr("fit.auto_named", path=target))}
    target.parent.mkdir(parents=True, exist_ok=True)
    yield {"log": _log_entry("fit", tr("fit.save_to", path=target))}
    engine = ctx.engine
    style = str(payload.get("qa_style") or "chat")
    if style not in {"completion", "chat"}:
        raise RealBackendError(tr("error.qa_style", style=repr(style)))
    limit = payload.get("limit")
    yield {"log": _log_entry("fit", tr("fit.reading", path=dataset_path))}
    samples = convert(
        str(payload.get("dataset") or "truthfulqa"),
        dataset_path,
        config=str(payload.get("qa_config") or "generation"),
        style=style,
        limit=int(limit) if str(limit or "").strip() else None,
    )
    questions = {str(sample.get("question")) for sample in samples}
    yield {"log": _log_entry("fit", tr("fit.converted", samples=len(samples), questions=len(questions), style=style))}
    direction = str(payload.get("direction") or "coef")
    alpha_raw = payload.get("alpha")
    config = ITIConfig(
        top_k=int(payload.get("top_k") or 48),
        # 空字符串表示「用默认值」：拟合时 alpha 只写入产物，但也要能留空
        alpha=float(alpha_raw) if str(alpha_raw or "").strip() else 15.0,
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
        log_queue.put({"log": _log_entry("fit", message)})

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
        "top_k": min(int(artifact.top_k), len(artifact.heads)),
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
               backend: Any = None, engine: Any = None, aux_cfg: dict[str, Any] | None = None,
               ctx: WorkerContext | None = None):
    """执行一个动作并产出 NDJSON 块；最后一个块固定为 {"ok": True, "result": …}。

    `backend` / `engine` 供测试注入离线小模型，正式路径不传（按 model_cfg 懒加载）。
    `ctx` 传入时复用这个上下文（常驻模式下已加载的模型与辅助模型）。
    流式动作（generate_stream / fit_iti）的最后一个业务 yield 即 result。
    """
    if action not in ACTIONS:
        raise RealBackendError(tr("error.unknown_action", action=action))
    ctx = ctx if ctx is not None else WorkerContext(model_cfg, backend=backend, engine=engine, aux_cfg=aux_cfg)
    ctx.cfg = model_cfg  # 种子等逐请求生效的配置用本次请求的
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


def _begin_request(model_cfg: dict[str, Any]) -> None:
    """每个请求开始时重置进程级状态：种子重新设置（常驻时不沿用上一个请求的随机状态），
    日志计时与「已记入日志的状态」归零。"""
    global _T0
    from transformers import set_seed

    set_seed(int(model_cfg.get("seed") or 0))
    _T0 = time.time()
    _LOGGED.clear()
    _DOWNLOAD_STARTED.clear()


def _end_request() -> None:
    """请求结束后回收临时权重（评审模型、BERTScore）留下的显存缓存块；
    常驻期间显存只留主模型与用到过的辅助模型。"""
    try:
        import gc

        import torch

        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def main() -> None:
    """一行一个请求地处理，stdin 读到结尾（服务关闭了它，或服务自身退出）即结束。

    默认模式下服务每发一个请求就关闭 stdin，本进程处理完这一个请求就退出；空闲释放开启时
    服务保留 stdin，配置相同的后续请求复用这里已加载的模型（服务端保证配置一致，这里再核对一次）。"""
    ctx: WorkerContext | None = None
    loaded: tuple[Any, ...] | None = None
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            action = str(request.get("action") or "")
            payload = dict(request.get("payload") or {})
            model_cfg = dict(request.get("model_cfg") or {})
            aux_cfg = dict(request.get("aux_cfg") or {})
            wanted = (model_cfg.get("model"), model_cfg.get("device"), model_cfg.get("dtype", "auto"),
                      json.dumps(aux_cfg, sort_keys=True, ensure_ascii=False))
            if ctx is None:
                ctx = WorkerContext(model_cfg, aux_cfg=aux_cfg)
                loaded = wanted
            elif wanted != loaded:
                raise RealBackendError(tr("error.warm_mismatch"))
            _begin_request(model_cfg)
            for chunk in run_action(action, payload, model_cfg, aux_cfg=aux_cfg, ctx=ctx):
                sys.stdout.write(json.dumps(chunk, ensure_ascii=False, default=_json_default) + "\n")
                sys.stdout.flush()
            _end_request()
        except Exception as exc:
            print(f"[worker] {action} 失败: {type(exc).__name__}: {exc}", file=sys.stderr)
            sys.stdout.write(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            # 出过错的进程不保留：服务端会重新拉起一个干净的
            sys.exit(1)


if __name__ == "__main__":
    main()
