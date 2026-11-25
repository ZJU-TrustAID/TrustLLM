"""Light dispatcher for the Signal Desk workbench (轻服务架构).

The demo server never loads weights itself. Every real call is executed in a
fresh ``worker.py`` subprocess — load → compute → stream NDJSON → exit — so
GPU memory is released implicitly when the process ends (the repo-root
MODEL_LIFECYCLE.md「轻服务 + 子进程」pattern; no idle timer / explicit unload
needed). This module only:

- builds per-call payloads (model config comes from the hub-rendered JSON);
- serializes workers behind a lock (one weights copy on GPU at a time);
- keeps tiny parent-side state: the EigenScore/EffectiveRank hidden-matrix
  cache (CPU numpy, survives worker exit), the last model probe and ITI
  probe bookkeeping for the frontend status display.
"""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from lang import current_lang, lang_env, tr

WORKER = Path(__file__).resolve().parent / "worker.py"

DEFAULT_NLI_MODEL = "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli"
DEFAULT_EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

WHITEBOX_METHODS = ("mtp", "lntp", "token_entropy", "eigenscore", "effective_rank")
BLACKBOX_METHODS = (
    "exact_match", "selfcheck_ngram", "response_cosine",
    "semantic_entropy", "selfcheck_nli", "bertscore", "p_true",
)
MITIGATION_METHODS = ("dola", "cad", "iti", "cove")


class RealBackendError(RuntimeError):
    pass


class RealModelManager:
    """轻服务调度器：真实调用逐个派发到独立子进程，同一时刻至多一个在跑。"""

    # 第二个真实调用需等前一个子进程结束；超时报错避免无限挂起（拟合是分钟级）。
    LOCK_WAIT_SECONDS = 6 * 60 * 60

    def __init__(self) -> None:
        self._worker_lock = threading.Lock()
        self._active_workers = 0
        self._fit_running = False
        # hub 渲染配置（每次真实调用随请求下发给 worker，服务端不持有权重）
        self._pending_model: str | None = None
        self._pending_device: str | None = None
        self._pending_dtype: str = "auto"
        self._aux_cfg: dict[str, Any] = {}
        # 表征分析（EigenScore/有效秩）抽样缓存：CPU 上的 numpy 矩阵，跨调用复用
        self._hidden_cache: dict[str, dict[str, Any]] = {}
        self.last_used_at: float | None = None
        self.last_probe: dict[str, Any] | None = None
        # 最近一次拟合的 ITI probe 及其模型（换模型后 status.probe_stale 提示重新拟合）
        self.fitted_probe: dict[str, str] | None = None
        # 进行中的拟合 worker 子进程（供「停止运行」= Ctrl+C 主动杀掉）
        self._fit_process: subprocess.Popen | None = None

    # -- worker 派发 ----------------------------------------------------------
    def _model_cfg(self) -> dict[str, Any]:
        return {
            "model": self._pending_model,
            "device": self._pending_device,
            "dtype": self._pending_dtype,
        }

    def _ensure_not_fitting(self, *, is_fit: bool = False) -> None:
        """拟合互斥（快速失败语义）：拟合期间其他真实调用与第二次拟合立即报错。"""
        if not self._fit_running:
            return
        raise RealBackendError(
            tr("error.fit_running_self") if is_fit
            else tr("error.fit_busy")
        )

    def _worker_chunks(self, action: str, payload: dict[str, Any], *, is_fit: bool = False):
        """派发一次 worker 子进程调用：逐行产出 NDJSON 块。

        - 同锁串行：任意时刻至多一个子进程在 GPU 上放一份权重；
        - 拟合互斥的快速失败检查在公共方法层（_ensure_not_fitting）；
        - 正常结束 / 异常 / 客户端断开（GeneratorExit）都确保子进程被杀掉，
          显存随进程退出交还操作系统。
        """
        if not self._worker_lock.acquire(timeout=self.LOCK_WAIT_SECONDS):
            raise RealBackendError(tr("error.lock_timeout"))
        if is_fit:
            self._fit_running = True
        request = json.dumps(
            {"action": action, "payload": payload, "model_cfg": self._model_cfg(),
             "aux_cfg": self._aux_cfg},
            ensure_ascii=False,
        )
        process = subprocess.Popen(
            [sys.executable, str(WORKER)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None,
            text=True, encoding="utf-8", bufsize=1, cwd=str(WORKER.parent),
            env={**os.environ, **lang_env()},
        )
        self._active_workers += 1
        if is_fit:
            self._fit_process = process
        try:
            assert process.stdin is not None and process.stdout is not None
            process.stdin.write(request + "\n")
            process.stdin.close()
            for line in process.stdout:
                line = line.strip()
                if not line:
                    continue
                chunk = json.loads(line)
                if chunk.get("ok") is False:
                    raise RealBackendError(str(chunk.get("error") or tr("error.worker_failed")))
                yield chunk
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            self._active_workers -= 1
            if is_fit:
                self._fit_running = False
                self._fit_process = None
            self._worker_lock.release()
            self.last_used_at = time.time()

    def _call(self, action: str, payload: dict[str, Any], *, is_fit: bool = False) -> dict[str, Any]:
        """非流式调用：消费全部块，返回 worker 的最终 result。"""
        self._ensure_not_fitting(is_fit=is_fit)
        result: dict[str, Any] | None = None
        for chunk in self._worker_chunks(action, payload, is_fit=is_fit):
            if chunk.get("ok") is True:
                result = chunk.get("result") or {}
        if result is None:
            raise RealBackendError(tr("error.worker_no_result"))
        return result

    # -- status / 轻量接口 ------------------------------------------------------
    def status(self) -> dict[str, Any]:
        return {
            "service_mode": "worker",  # 轻服务：无常驻权重，真实调用逐次子进程加载
            "loaded": False,
            "model": self._pending_model,
            "device": self._pending_device,
            "dtype": self._pending_dtype,
            "last_used_at": self.last_used_at,
            "last_probe": self.last_probe,
            "active_runs": self._active_workers,
            "fitting": self._fit_running,
            "fitted_probe": self.fitted_probe,
            # probe 与当前模型不一致 → 前端提示重新拟合（推理端另有指纹校验兜底）
            "probe_stale": bool(
                self.fitted_probe and self._pending_model
                and self.fitted_probe.get("model") != self._pending_model
            ),
            "aux": {
                "nli": self._aux_cfg.get("nli_source") or DEFAULT_NLI_MODEL,
                "embedding": self._aux_cfg.get("embedding_source") or DEFAULT_EMBEDDING_MODEL,
                "nli_loaded": None,      # 辅助模型随调用进程生灭，服务端不追踪
                "embedding_loaded": None,
            },
        }

    def configure(self, *, idle_unload_minutes: Any = None) -> None:
        """兼容保留：轻服务模式无空闲卸载概念，忽略该参数。"""
        if idle_unload_minutes not in (None, "0", 0) and idle_unload_minutes != "":
            print("[web-demo] 轻服务模式下 idle_unload_minutes 不生效（每次调用用完即释放）")

    def configure_aux(self, nli_source: str | None = None, embedding_source: str | None = None,
                      nli_device: str | None = None, embedding_device: str | None = None) -> None:
        """记录辅助模型来源，随每次真实调用下发给 worker。"""
        if nli_source:
            self._aux_cfg["nli_source"] = nli_source
        if embedding_source:
            self._aux_cfg["embedding_source"] = embedding_source
        if nli_device is not None:
            self._aux_cfg["nli_device"] = nli_device or None
        if embedding_device is not None:
            self._aux_cfg["embedding_device"] = embedding_device or None

    def unload(self, *, reason: str = "manual", scope: str = "all") -> dict[str, Any]:
        """兼容保留：没有常驻权重可释放，直接返回状态。"""
        return self.status()

    @property
    def pending_model(self) -> str | None:
        return self._pending_model

    def load(self, model: str, device: str | None = None, dtype: str = "auto",
             *, force: bool = False) -> dict[str, Any]:
        """预检加载：在子进程里完整加载一次验证可用性，随即随进程退出释放。

        dtype 传 auto 时显式复位（清除此前指定的精度），保证工作台卡片语义可逆。"""
        if model:
            self._pending_model = model
        if device is not None:
            self._pending_device = device
        self._pending_dtype = "auto" if not dtype or dtype == "auto" else dtype
        probe = self._call("probe", {})
        self.last_probe = probe
        return {**self.status(), "probe": probe}

    # -- generation ------------------------------------------------------------
    def generate(self, prompt: str, *, max_new_tokens: int = 128, do_sample: bool = False,
                 temperature: float = 1.0, top_p: float = 1.0) -> dict[str, Any]:
        return self._call("generate", {
            "prompt": prompt, "max_new_tokens": max_new_tokens,
            "do_sample": do_sample, "temperature": temperature, "top_p": top_p,
        })

    def generate_stream(self, prompt: str, *, max_new_tokens: int = 128, do_sample: bool = False,
                        temperature: float = 1.0, top_p: float = 1.0):
        """逐 token 产出：{"token": 片段} … 最后 {"done": true, …完整统计}。"""
        self._ensure_not_fitting()
        for chunk in self._worker_chunks("generate_stream", {
            "prompt": prompt, "max_new_tokens": max_new_tokens,
            "do_sample": do_sample, "temperature": temperature, "top_p": top_p,
        }):
            if "token" in chunk:
                yield {"token": chunk["token"]}
            elif chunk.get("ok") is True:
                yield {"done": True, **(chunk.get("result") or {})}

    def sample_texts(self, prompt: str, n_samples: int, *, max_new_tokens: int = 64,
                     temperature: float = 1.0, top_p: float = 0.95) -> list[str]:
        result = self._call("sample", {
            "mode": "text", "prompt": prompt, "n_samples": n_samples,
            "max_new_tokens": max_new_tokens, "temperature": temperature, "top_p": top_p,
        })
        return list(result.get("texts") or [])

    def sample_hidden(self, prompt: str, n_samples: int, hidden_state_layer: int,
                      max_new_tokens: int = 32) -> dict[str, Any]:
        """独立生成 n 条回答：返回文本列表并缓存隐状态矩阵（供谱分析复用）。"""
        import hashlib

        key = hashlib.sha1(
            f"{self._pending_model}|{prompt}|{n_samples}|{hidden_state_layer}|{max_new_tokens}".encode()
        ).hexdigest()[:12]
        cached = self._hidden_cache.get(key)
        if cached:
            return {"sample_key": key, "texts": cached["texts"], "n_samples": len(cached["texts"])}
        result = self._call("sample", {
            "mode": "hidden", "prompt": prompt, "n_samples": n_samples,
            "hidden_state_layer": hidden_state_layer, "max_new_tokens": max_new_tokens,
        })
        import numpy as np

        self._hidden_cache = {key: {"texts": result["texts"], "matrix": np.vstack(result["vectors"])}}
        return {"sample_key": key, "texts": result["texts"], "n_samples": len(result["texts"])}

    def sample_stream(self, prompt: str, *, mode: str, n_samples: int, max_new_tokens: int,
                      hidden_state_layer: int = -1, temperature: float = 1.0, top_p: float = 0.95):
        """逐样本产出：{"sample_index", "text"} … 最后 {"done": True, …}。

        hidden 模式结束时以与 sample_hidden 相同的公式计算缓存键并写入隐状态缓存,
        后续谱分析(EigenScore/EffectiveRank)可照常命中。
        """
        self._ensure_not_fitting()
        payload: dict[str, Any] = {
            "mode": mode, "prompt": prompt, "n_samples": n_samples, "max_new_tokens": max_new_tokens,
        }
        key = None
        if mode == "hidden":
            import hashlib

            payload["hidden_state_layer"] = hidden_state_layer
            key = hashlib.sha1(
                f"{self._pending_model}|{prompt}|{n_samples}|{hidden_state_layer}|{max_new_tokens}".encode()
            ).hexdigest()[:12]
        else:
            payload["temperature"] = temperature
            payload["top_p"] = top_p
        for chunk in self._worker_chunks("sample_stream", payload):
            if "sample_index" in chunk:
                yield {"sample_index": chunk["sample_index"], "text": chunk["text"]}
            elif chunk.get("ok") is True:
                result = dict(chunk.get("result") or {})
                if mode == "hidden" and key:
                    import numpy as np

                    vectors = result.get("vectors") or []
                    texts = result.get("texts") or []
                    self._hidden_cache = {key: {"texts": texts, "matrix": np.vstack(vectors)}}
                    result["sample_key"] = key
                yield {"done": True, **result}

    def hidden_matrix(self, sample_key: str | None) -> Any | None:
        return self._hidden_cache.get(sample_key or "", {}).get("matrix")

    # -- detection -------------------------------------------------------------
    def detect_whitebox(self, prompt: str, method: str, *, max_new_tokens: int = 128,
                        n_samples: int = 5, hidden_state_layer: int = -1,
                        sample_key: str | None = None, **generate_kwargs: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "prompt": prompt, "method": method, "max_new_tokens": max_new_tokens,
            "n_samples": n_samples, "hidden_state_layer": hidden_state_layer,
            "generate_kwargs": generate_kwargs,
        }
        matrix = self.hidden_matrix(sample_key)
        if matrix is not None:
            payload["cached_matrix"] = matrix.tolist()  # CPU 矩阵随请求带给 worker
        return self._call("detect_whitebox", payload)

    def detect_blackbox(self, prompt: str, method: str, *, response: str | None = None,
                        samples: list[str] | None = None, num_samples: int = 5,
                        max_sample_tokens: int = 64, **sample_kwargs: Any) -> dict[str, Any]:
        return self._call("detect_blackbox", {
            "prompt": prompt, "method": method, "response": response,
            "samples": samples, "num_samples": num_samples,
            "max_sample_tokens": max_sample_tokens, "sample_kwargs": sample_kwargs,
        })

    # -- ITI probe fitting -------------------------------------------------------
    def stop_fit(self) -> bool:
        '''主动停止进行中的拟合（网页「停止运行」按钮 = Ctrl+C）：杀掉 worker 子进程。

        与客户端断开触发的 GeneratorExit 清理等效；返回是否确实有任务被停止。'''
        process = self._fit_process
        if process is not None and process.poll() is None:
            process.kill()
            return True
        return False

    def fit_iti_stream(self, payload: dict[str, Any]):
        """ITI probe 拟合生成器：{"log": 进度} … 最后 {"done": True, … 摘要}。

        拟合在独立子进程中执行（分钟级），产物保存到磁盘后随进程退出；
        服务端只记录产物路径与其模型，供 status.probe_stale 提示。
        """
        self._ensure_not_fitting(is_fit=True)
        # 即时反馈：worker 冷加载 + 数据集转换需要时间，先让日志面板立刻有内容
        yield {"log": tr(
            "fit.started",
            model=self._pending_model or tr("fit.model_unset"),
            device=self._pending_device or "auto",
        )}
        for chunk in self._worker_chunks("fit_iti", dict(payload), is_fit=True):
            if "log" in chunk:
                yield {"log": chunk["log"]}
            elif chunk.get("ok") is True:
                result = chunk.get("result") or {}
                self.fitted_probe = {
                    "path": str(result.get("artifact_path") or ""),
                    "model": str(self._pending_model or "worker"),
                }
                yield {"done": True, **result}

    # -- mitigation --------------------------------------------------------------
    def mitigate(self, method: str, prompt: str, *, context: str | None = None,
                 max_new_tokens: int = 128, probe: str | None = None,
                 method_args: dict[str, Any] | None = None,
                 **generate_kwargs: Any) -> dict[str, Any]:
        return self._call("mitigate", {
            "method": method, "prompt": prompt, "context": context,
            "max_new_tokens": max_new_tokens, "probe": probe,
            "method_args": method_args or {}, "generate_kwargs": generate_kwargs,
        })


def build_manager() -> RealModelManager:
    return RealModelManager()


REAL = RealModelManager()
