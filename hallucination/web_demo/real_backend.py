"""Light dispatcher for the Signal Desk workbench (轻服务架构).

The demo server never loads weights itself. Every real call is executed in a
``worker.py`` subprocess — load → compute → stream NDJSON — so GPU memory is
released when the process ends (the repo-root MODEL_LIFECYCLE.md「轻服务 +
子进程」pattern). By default (``idle_unload_minutes = 0``) each call gets a
fresh process that exits right after it, exactly as before. With a positive
idle window the process stays alive between calls so consecutive runs reuse
the loaded weights; it is stopped by the idle timer, a manual unload, a
config change, 「停止实验」 or service shutdown. This module only:

- builds per-call payloads (model config comes from the hub-rendered JSON);
- serializes workers behind a lock (one weights copy on GPU at a time);
- keeps CPU-side generation evidence and the EigenScore/EffectiveRank hidden-matrix
  cache across worker exits, the last model probe and ITI
  probe bookkeeping for the frontend status display.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lang import current_lang, lang_env, tr, use_request_lang

WORKER = Path(__file__).resolve().parent / "worker.py"

DEFAULT_NLI_MODEL = "MoritzLaurer/mDeBERTa-v3-base-mnli-xnli"
DEFAULT_EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

WHITEBOX_METHODS = ("mtp", "lntp", "token_entropy", "eigenscore", "effective_rank")
BLACKBOX_METHODS = (
    "exact_match", "selfcheck_ngram", "response_cosine",
    "semantic_entropy", "selfcheck_nli", "bertscore", "p_true",
    "factscore", "cove_detector", "llm_judge",
)
MITIGATION_METHODS = ("dola", "cad", "iti", "cove")


class RealBackendError(RuntimeError):
    pass


class RunStopped(RealBackendError):
    """运行被网页「停止实验」取消：worker 被杀掉，或排队中的请求还没等到锁。"""


def idle_minutes(value: Any) -> float:
    """空闲释放分钟数：0–525600 的有限非负数，0 表示调用结束立即释放。"""
    if isinstance(value, bool):
        raise RealBackendError(tr("error.idle_invalid"))
    try:
        value = float(value)
    except (TypeError, ValueError) as exc:
        raise RealBackendError(tr("error.idle_invalid")) from exc
    if not math.isfinite(value) or value < 0 or value > 525600:
        raise RealBackendError(tr("error.idle_invalid"))
    return value


@dataclass
class _WarmWorker:
    """两次真实调用之间保留的 worker 进程、它加载权重时用的配置，以及它被保留下来的时刻（monotonic）。"""

    process: subprocess.Popen
    fingerprint: str
    since: float


class RealModelManager:
    """轻服务调度器：真实调用逐个派发到 worker 子进程，同一时刻至多一个在跑。

    空闲释放开启（``idle_unload_minutes > 0``）时，一次调用正常结束后 worker 不退出，
    下一次配置相同的调用直接复用（不再冷加载）；空闲到期或手动释放时结束它。"""

    # 第二个真实调用需等前一个子进程结束；超时报错避免无限挂起（拟合是分钟级）。
    LOCK_WAIT_SECONDS = 6 * 60 * 60

    def __init__(self, *, timer_factory: Callable[..., threading.Timer] = threading.Timer,
                 clock: Callable[[], float] = time.monotonic,
                 wall_clock: Callable[[], float] = time.time) -> None:
        self._worker_lock = threading.Lock()
        self._active_workers = 0
        self._fit_running = False
        # hub 渲染配置（每次真实调用随请求下发给 worker，服务端不持有权重）
        self._pending_model: str | None = None
        self._pending_device: str | None = None
        self._pending_dtype: str = "auto"
        self._pending_seed: int = 0
        self._aux_cfg: dict[str, Any] = {}
        # 表征分析（EigenScore/有效秩）抽样缓存：CPU 上的 numpy 矩阵，跨调用复用
        self._hidden_cache: dict[str, dict[str, Any]] = {}
        self._generation_cache: dict[str, dict[str, Any]] = {}
        self.last_used_at: float | None = None
        self.last_probe: dict[str, Any] | None = None
        # 最近一次拟合的 ITI probe 及其模型（换模型后 status.probe_stale 提示重新拟合）
        self.fitted_probe: dict[str, str] | None = None
        # 进行中的拟合 worker 子进程（供「停止运行」= Ctrl+C 主动杀掉）
        self._fit_process: subprocess.Popen | None = None
        # 当前在跑的 worker 子进程（任意动作）与「停止」代号：stop_run() 让代号加一并杀掉进程，
        # 排队等锁的请求看到代号变了就自行退出
        self._active_process: subprocess.Popen | None = None
        self._cancel_epoch = 0
        # 空闲释放：0（默认）= 调用结束立即释放；> 0 = 调用结束后保留 worker，N 分钟后结束。
        # 这是一个固定窗口：从 worker 被保留（模型加载完成）的时刻起算，期间的调用不延长倒计时。
        self._idle_minutes: float = 0.0
        self._timer_factory, self._clock, self._wall_clock = timer_factory, clock, wall_clock
        self._idle_timer: threading.Timer | None = None
        self._idle_generation = 0              # 加一即让已经排队的旧回调失效
        self._unload_at: float | None = None       # 预计自动释放的时刻（Unix 秒），未计时时为 None
        self._warm: _WarmWorker | None = None
        # 各后台任务收到的运行日志（job_id → [{"stage", "text", "t"}]），轮询时带回页面
        self._job_logs: dict[str, list[dict[str, Any]]] = {}
        self._tls = threading.local()
        # 后台任务表（id → 任务记录）；只保留最近 JOB_HISTORY 条已结束任务
        self._jobs: dict[str, dict[str, Any]] = {}
        self._job_lock = threading.Lock()
        # 当前 worker 最近发出的一条状态块（{"id", "text", …}）：worker 串行运行，同一时刻
        # 只有一个在跑，所以挂在管理器上即可；非流式调用靠它让任务轮询看到「正在加载模型…」
        self._progress: dict[str, Any] | None = None

    # -- worker 派发 ----------------------------------------------------------
    def _model_cfg(self) -> dict[str, Any]:
        return {
            "model": self._pending_model,
            "device": self._pending_device,
            "dtype": self._pending_dtype,
            "seed": self._pending_seed,
        }

    def _hidden_sample_key(self, prompt: str, n_samples: int, layer: int | str, max_new_tokens: int) -> str:
        source = json.dumps({
            "model": self._pending_model, "dtype": self._pending_dtype, "seed": self._pending_seed,
            "prompt": prompt, "n_samples": n_samples, "layer": layer,
            "max_new_tokens": max_new_tokens,
        }, sort_keys=True, ensure_ascii=False)
        return hashlib.sha1(source.encode()).hexdigest()[:12]

    def _ensure_not_fitting(self, *, is_fit: bool = False) -> None:
        """拟合互斥（快速失败语义）：拟合期间其他真实调用与第二次拟合立即报错。"""
        if not self._fit_running:
            return
        raise RealBackendError(
            tr("error.fit_running_self") if is_fit
            else tr("error.fit_busy")
        )

    def _fingerprint(self) -> str:
        """能否复用常驻 worker 的依据：模型、设备、精度、辅助模型与界面语言。

        种子不在此列：worker 每个请求都会重新设置种子。"""
        return json.dumps({
            "model": self._pending_model, "device": self._pending_device,
            "dtype": self._pending_dtype, "aux": self._aux_cfg, "lang": current_lang(),
        }, sort_keys=True, ensure_ascii=False)

    @staticmethod
    def _close_stdin(process: subprocess.Popen) -> None:
        with contextlib.suppress(OSError, ValueError):
            process.stdin.close()

    def _worker_chunks(self, action: str, payload: dict[str, Any], *, is_fit: bool = False):
        """派发一次 worker 子进程调用：逐行产出 NDJSON 块。

        - 同锁串行：任意时刻至多一个子进程在 GPU 上放一份权重；
        - 拟合互斥的快速失败检查在公共方法层（_ensure_not_fitting）；
        - 空闲释放关闭时与原来一样：请求写出后即关闭 stdin，worker 处理完这一个请求就退出；
        - 空闲释放开启时，配置相同的调用复用上一次留下的 worker；只有正常跑完
          （{"ok": true}）才保留它，被停止、客户端断开（GeneratorExit）、出错都不保留；
        - 异常 / 停止 / 断连三条路径都确保该结束的子进程被杀掉，显存随进程退出交还操作系统。
        """
        epoch = self._cancel_epoch
        deadline = time.monotonic() + self.LOCK_WAIT_SECONDS
        # 分段等锁：等待期间被「停止实验」取消（排队中的请求）就立刻退出
        while not self._worker_lock.acquire(timeout=0.5):
            if self._cancel_epoch != epoch:
                raise RunStopped(tr("error.run_stopped"))
            if time.monotonic() > deadline:
                raise RealBackendError(tr("error.lock_timeout"))
        if is_fit:
            self._fit_running = True
        fingerprint = self._fingerprint()
        request = json.dumps(
            {"action": action, "payload": payload, "model_cfg": self._model_cfg(),
             "aux_cfg": self._aux_cfg},
            ensure_ascii=False,
        )
        keep_stdin = self._idle_minutes > 0
        process = None
        warm = self._warm
        if warm is not None and warm.fingerprint == fingerprint and warm.process.poll() is None:
            process = warm.process
        else:
            # 没有可复用的：配置变了，或它已经不在。先结束旧的（调用方持有运行锁）
            self._stop_warm("config-change" if warm is not None and warm.fingerprint != fingerprint else "crashed")
        self._active_process = None
        counted = finished = False
        try:
            if process is None:
                process = subprocess.Popen(
                    [sys.executable, str(WORKER)],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None,
                    text=True, encoding="utf-8", bufsize=1, cwd=str(WORKER.parent),
                    env={**os.environ, **lang_env()},
                )
                assert process.stdin is not None and process.stdout is not None
            self._active_process = process
            self._active_workers += 1
            counted = True
            if is_fit:
                self._fit_process = process
            # 后台任务（非流式 detect / mitigate）把 worker 的日志行攒到自己的任务记录里
            logs = self._job_logs.get(getattr(self._tls, "job_id", None))
            try:
                process.stdin.write(request + "\n")
                process.stdin.flush()
                if not keep_stdin:
                    self._close_stdin(process)
            except OSError as exc:
                # 常驻 worker 在空闲期间已经退出：结束它，按失败报给调用方（下一次调用会重新拉起）
                raise RealBackendError(tr("error.worker_failed")) from exc
            for line in process.stdout:
                line = line.strip()
                if not line:
                    continue
                chunk = json.loads(line)
                if chunk.get("ok") is False:
                    raise RealBackendError(str(chunk.get("error") or tr("error.worker_failed")))
                status = chunk.get("status")
                if isinstance(status, dict):
                    self._progress = status
                if isinstance(chunk.get("log"), dict) and logs is not None:
                    logs.append(chunk["log"])
                yield chunk
                if "ok" in chunk:
                    finished = chunk.get("ok") is True
                    break
        finally:
            # 是否保留到运行结束时才定：中途改了设置或配置、被停止、没正常跑完，都不保留
            retain = (finished and keep_stdin and self._idle_minutes > 0 and self._cancel_epoch == epoch
                      and process is not None and process.poll() is None
                      and fingerprint == self._fingerprint())
            if process is not None:
                if retain:
                    # 复用的是同一个进程：沿用它最初被保留的时刻（倒计时的起点）
                    previous = self._warm
                    since = previous.since if previous is not None and previous.process is process else self._clock()
                    self._warm = _WarmWorker(process, fingerprint, since)
                else:
                    if process.poll() is None:
                        process.kill()
                    process.wait()
                    self._close_stdin(process)
                    if self._warm is not None and self._warm.process is process:
                        self._warm = None
            self._progress = None
            self._active_process = None
            if counted:
                self._active_workers -= 1
            if is_fit:
                self._fit_running = False
                self._fit_process = None
            self.last_used_at = time.time()
            self._arm_idle()
            self._worker_lock.release()
        # 被「停止实验」取消：拟合沿用 Ctrl+C 语义（流到此为止），其余动作报错给调用方
        if self._cancel_epoch != epoch and not is_fit:
            raise RunStopped(tr("error.run_stopped"))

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

    # -- 后台任务 ---------------------------------------------------------------
    # detect / mitigate / load 是分钟级的同步调用（worker 冷加载 + 采样 + NLI 很容易
    # 超过 hub 反代的单请求超时）。带 async 的请求改为在后台线程执行并立即返回任务号，
    # 前端轮询 api/real/job?id=…；任务不随 HTTP 连接断开而中止。
    JOB_HISTORY = 50

    def start_job(self, action: str, run: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        job_id = uuid.uuid4().hex[:16]
        with self._job_lock:
            self._job_logs[job_id] = []
            self._jobs[job_id] = {
                "id": job_id, "action": action, "state": "running", "created_at": time.time(),
            }
            self._trim_jobs()
        # 后台线程没有请求上下文：显式继承发起请求的语言，错误文案才与界面一致
        threading.Thread(
            target=self._run_job, args=(job_id, run, current_lang()), daemon=True,
        ).start()
        return self.job(job_id)

    def _trim_jobs(self) -> None:
        """调用方持有 _job_lock：已结束任务只保留最近 JOB_HISTORY 条，运行中的不动。"""
        finished = [key for key, item in self._jobs.items() if item["state"] != "running"]
        for key in finished[: max(0, len(self._jobs) - self.JOB_HISTORY)]:
            del self._jobs[key]
            self._job_logs.pop(key, None)

    def _run_job(self, job_id: str, run: Callable[[], dict[str, Any]], lang: str) -> None:
        job = self._jobs[job_id]
        # worker 的日志行按任务号归档（_worker_chunks 在本线程里执行）
        self._tls.job_id = job_id
        use_request_lang(lang)
        started = time.time()
        try:
            outcome: dict[str, Any] = {"state": "done", "result": run()}
        except RunStopped as exc:
            outcome = {"state": "cancelled", "error": str(exc)}
        except Exception as exc:  # 与同步接口一致：错误文案原样回给前端
            outcome = {"state": "error", "error": f"{type(exc).__name__}: {exc}"}
        # 状态落定与历史裁剪在同一把锁内完成：轮询方看到终态时任务号一定还能查到
        with self._job_lock:
            job.update(outcome, finished_at=time.time(), log=list(self._job_logs.pop(job_id, [])))
            self._trim_jobs()
        print(f"[web-demo] 任务 {job_id} {job['action']} {job['state']}，用时 {time.time() - started:.1f}s")

    def job(self, job_id: str) -> dict[str, Any]:
        if not job_id:
            raise RealBackendError(tr("error.job_not_found"))
        with self._job_lock:
            job = self._jobs.get(job_id)
            snapshot = dict(job) if job is not None else None
        if snapshot is None:
            raise RealBackendError(tr("error.job_not_found"))
        # 运行中的任务带上 worker 的最新状态与到目前为止的日志；完成态直接返回归档日志。
        if snapshot.get("state") == "running":
            if self._progress is not None:
                snapshot["status"] = self._progress
            snapshot["log"] = list(self._job_logs.get(job_id) or [])
        return snapshot

    # -- status / 轻量接口 ------------------------------------------------------
    def status(self) -> dict[str, Any]:
        alive = self._warm is not None and self._warm.process.poll() is None
        return {
            # 真实调用始终在 worker 子进程里；空闲释放开启时，该进程在两次调用之间常驻（loaded 为真）
            "service_mode": "worker",
            "loaded": alive,
            "model": self._pending_model,
            "device": self._pending_device,
            "dtype": self._pending_dtype,
            "seed": self._pending_seed,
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
            "idle_unload_minutes": self._idle_minutes,
            # 预计自动释放的时刻（Unix 秒）：模型常驻期间一直有（实验在跑时也不例外，到期时间不会变），
            # 前端据此显示倒计时；未开计时或没有常驻 worker 时为 None
            "unload_at": self._unload_at if alive else None,
            "worker_pid": self._warm.process.pid if alive else None,
            "aux": {
                "nli": self._aux_cfg.get("nli_source") or DEFAULT_NLI_MODEL,
                "embedding": self._aux_cfg.get("embedding_source") or DEFAULT_EMBEDDING_MODEL,
                "nli_loaded": None,      # 辅助模型随调用进程生灭，服务端不追踪
                "embedding_loaded": None,
            },
        }

    # -- 空闲释放 ---------------------------------------------------------------
    def _disarm_idle(self) -> None:
        self._idle_generation += 1
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None
        self._unload_at = None

    def _arm_idle(self) -> None:
        """调用方持有 _worker_lock：有常驻 worker 且开启了空闲释放时，按固定窗口排上计时器。

        窗口从 worker 被保留的时刻起算，每次调用结束只是按剩余时间重排，不改变到期时间。
        窗口在一次调用进行期间到期（或设置被调小到已经过了）时，就在这里当场释放：不等计时器线程，
        免得释放之前又被下一条调用复用。"""
        self._disarm_idle()
        if self._warm is None or self._idle_minutes <= 0:
            return
        delay = self._warm.since + self._idle_minutes * 60 - self._clock()
        if delay <= 0:
            self._stop_warm("idle")
            return
        self._unload_at = self._wall_clock() + delay
        timer = self._timer_factory(delay, self._idle_release, args=(self._idle_generation,))
        timer.daemon = True
        self._idle_timer = timer
        timer.start()

    def _idle_release(self, generation: int) -> None:
        if generation == self._idle_generation:
            self.release(reason="idle")

    def _stop_warm(self, reason: str) -> bool:
        """调用方持有 _worker_lock：结束常驻 worker 并撤掉计时。返回是否确实结束了一个进程。"""
        warm, self._warm = self._warm, None
        self._disarm_idle()
        if warm is None:
            return False
        process = warm.process
        if process.poll() is None:
            if reason == "shutdown":
                process.kill()
            else:
                # 先关 stdin：worker 读到结尾会自行退出（正常收尾），迟迟不退再强杀
                self._close_stdin(process)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
            process.wait()
        else:
            process.wait()
        print(f"[web-demo] 释放常驻 worker：pid={process.pid} 原因={reason}（显存随进程退出交还操作系统）")
        return True

    def release(self, *, reason: str) -> bool:
        """结束常驻 worker。真实调用进行中不打断：手动释放报错；窗口到期则等这次调用结束，结束时剩余时间为 0，随即释放。"""
        if not self._worker_lock.acquire(blocking=False):
            if reason == "manual":
                raise RealBackendError(tr("error.unload_busy"))
            return False
        try:
            return self._stop_warm(reason)
        finally:
            self._worker_lock.release()

    def configure(self, *, idle_unload_minutes: Any = None) -> None:
        """设置空闲释放分钟数（0 = 调用结束立即释放），立即生效。

        按新时长和 worker 被保留的时刻重新计算到期时间；改成 0 时，正空闲着的常驻 worker 当即释放。
        有真实调用在跑时不打断它，等它结束再按新设置决定是否保留。"""
        if idle_unload_minutes is None or idle_unload_minutes == "":
            return
        minutes = idle_minutes(idle_unload_minutes)
        if not self._worker_lock.acquire(blocking=False):
            self._idle_minutes = minutes
            return
        try:
            self._idle_minutes = minutes
            if minutes <= 0:
                self._stop_warm("config-change")
            else:
                self._arm_idle()
        finally:
            self._worker_lock.release()

    def discard_stale_warm(self) -> None:
        """环境卡片的模型 / 设备等改了：空闲中的常驻 worker 配置已对不上，当即释放，不等下一次调用。"""
        if self._warm is None or not self._worker_lock.acquire(blocking=False):
            return
        try:
            if self._warm is not None and self._warm.fingerprint != self._fingerprint():
                self._stop_warm("config-change")
        finally:
            self._worker_lock.release()

    def close(self) -> None:
        """服务退出时结束常驻 worker。拿得到运行锁说明没有调用在跑；拿不到时服务进程退出会关闭
        它的 stdin，worker 读到结尾自行退出。"""
        if self._worker_lock.acquire(blocking=False):
            try:
                self._stop_warm("shutdown")
            finally:
                self._worker_lock.release()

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
        """手动释放显存：结束常驻 worker（没有常驻 worker 时什么也不做），返回最新状态。

        有真实调用在跑时报错而不是打断它。"""
        self.release(reason=reason)
        return self.status()

    @property
    def pending_model(self) -> str | None:
        return self._pending_model

    def load(self, model: str, device: str | None = None, dtype: str = "auto",
             *, force: bool = False) -> dict[str, Any]:
        """预检加载：在 worker 里完整加载一次验证可用性。

        空闲释放关闭时 worker 随即退出、显存释放；开启时它保留下来，下一次真实调用不用再加载。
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
        """逐 token 产出：{"token": 片段} … 最后 {"done": true, …完整统计}。

        worker 的状态块（{"status": …}：正在加载模型、正在下载等）与运行日志块（{"log": …}）
        原样透传，排在首个 token 之前。"""
        self._ensure_not_fitting()
        for chunk in self._worker_chunks("generate_stream", {
            "prompt": prompt, "max_new_tokens": max_new_tokens,
            "do_sample": do_sample, "temperature": temperature, "top_p": top_p,
        }):
            if "token" in chunk:
                yield {"token": chunk["token"]}
            elif "status" in chunk:
                yield {"status": chunk["status"]}
            elif "log" in chunk:
                yield {"log": chunk["log"]}
            elif chunk.get("ok") is True:
                result = dict(chunk.get("result") or {})
                evidence = result.pop("evidence", None)
                if isinstance(evidence, dict):
                    key = uuid.uuid4().hex
                    self._generation_cache[key] = evidence
                    while len(self._generation_cache) > 32:
                        self._generation_cache.pop(next(iter(self._generation_cache)))
                    result["generation_key"] = key
                    result["generation_model"] = evidence.get("model")
                    result["generation_dtype"] = evidence.get("dtype")
                yield {"done": True, **result}

    def sample_texts(self, prompt: str, n_samples: int, *, max_new_tokens: int = 64,
                     temperature: float = 1.0, top_p: float = 0.95) -> list[str]:
        result = self._call("sample", {
            "mode": "text", "prompt": prompt, "n_samples": n_samples,
            "max_new_tokens": max_new_tokens, "temperature": temperature, "top_p": top_p,
        })
        return list(result.get("texts") or [])

    def sample_hidden(self, prompt: str, n_samples: int, hidden_state_layer: int | str,
                      max_new_tokens: int = 32) -> dict[str, Any]:
        """独立生成 n 条回答：返回文本列表并缓存隐状态矩阵（供谱分析复用）。"""
        key = self._hidden_sample_key(prompt, n_samples, hidden_state_layer, max_new_tokens)
        model, dtype, seed = self._pending_model, self._pending_dtype, self._pending_seed
        cached = self._hidden_cache.get(key)
        if cached:
            return {"sample_key": key, "texts": cached["texts"], "n_samples": len(cached["texts"])}
        result = self._call("sample", {
            "mode": "hidden", "prompt": prompt, "n_samples": n_samples,
            "hidden_state_layer": hidden_state_layer, "max_new_tokens": max_new_tokens,
        })
        import numpy as np

        self._hidden_cache = {key: {
            "texts": result["texts"], "matrix": np.vstack(result["vectors"]),
            "prompt": prompt, "model": model, "dtype": dtype, "seed": seed,
            "n_samples": n_samples, "layer": hidden_state_layer, "max_new_tokens": max_new_tokens,
        }}
        return {"sample_key": key, "texts": result["texts"], "n_samples": len(result["texts"])}

    def sample_stream(self, prompt: str, *, mode: str, n_samples: int, max_new_tokens: int,
                      hidden_state_layer: int | str = -1, temperature: float = 1.0, top_p: float = 0.95):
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
            payload["hidden_state_layer"] = hidden_state_layer
            key = self._hidden_sample_key(prompt, n_samples, hidden_state_layer, max_new_tokens)
            model, dtype, seed = self._pending_model, self._pending_dtype, self._pending_seed
        else:
            payload["temperature"] = temperature
            payload["top_p"] = top_p
        for chunk in self._worker_chunks("sample_stream", payload):
            if "sample_index" in chunk:
                yield {"sample_index": chunk["sample_index"], "text": chunk["text"]}
            elif "status" in chunk:
                yield {"status": chunk["status"]}
            elif "log" in chunk:
                yield {"log": chunk["log"]}
            elif chunk.get("ok") is True:
                result = dict(chunk.get("result") or {})
                if mode == "hidden" and key:
                    import numpy as np

                    vectors = result.get("vectors") or []
                    texts = result.get("texts") or []
                    self._hidden_cache = {key: {
                        "texts": texts, "matrix": np.vstack(vectors),
                        "prompt": prompt, "model": model, "dtype": dtype, "seed": seed,
                        "n_samples": n_samples, "layer": hidden_state_layer, "max_new_tokens": max_new_tokens,
                    }}
                    result["sample_key"] = key
                yield {"done": True, **result}

    def hidden_matrix(self, sample_key: str | None) -> Any | None:
        return self._hidden_cache.get(sample_key or "", {}).get("matrix")

    # -- detection -------------------------------------------------------------
    def detect_whitebox(self, prompt: str, method: str, *, max_new_tokens: int = 128,
                        n_samples: int = 5, hidden_state_layer: int = -1,
                        sample_key: str | None = None, response: str | None = None,
                        generation_key: str | None = None, **generate_kwargs: Any) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "prompt": prompt, "method": method, "max_new_tokens": max_new_tokens,
            "n_samples": n_samples, "hidden_state_layer": hidden_state_layer,
            "generate_kwargs": generate_kwargs,
        }
        if method in {"mtp", "lntp", "token_entropy"}:
            evidence = self._generation_cache.get(generation_key or "")
            if not evidence:
                raise RealBackendError(tr("error.whitebox_evidence_missing"))
            if (evidence.get("prompt") != prompt or evidence.get("response") != response
                    or evidence.get("model") != str(self._pending_model or "")
                    or evidence.get("dtype") != self._pending_dtype):
                raise RealBackendError(tr("error.whitebox_evidence_mismatch"))
            payload["response"] = response
            payload["generation_evidence"] = evidence
        elif method in {"eigenscore", "effective_rank"}:
            if generation_key:
                evidence = self._generation_cache.get(generation_key)
                if not evidence:
                    raise RealBackendError(tr("error.whitebox_evidence_missing"))
                if (evidence.get("prompt") != prompt or evidence.get("response") != response
                        or evidence.get("model") != str(self._pending_model or "")
                        or evidence.get("dtype") != self._pending_dtype):
                    raise RealBackendError(tr("error.whitebox_evidence_mismatch"))
            cached = self._hidden_cache.get(sample_key or "")
            if not cached:
                raise RealBackendError(tr("error.hidden_sample_missing"))
            if (cached.get("prompt") != prompt or cached.get("model") != self._pending_model
                    or cached.get("dtype") != self._pending_dtype or cached.get("seed") != self._pending_seed
                    or cached.get("n_samples") != n_samples or cached.get("layer") != hidden_state_layer
                    or cached.get("max_new_tokens") != max_new_tokens):
                raise RealBackendError(tr("error.hidden_sample_mismatch"))
            matrix = cached["matrix"]
            payload["cached_matrix"] = matrix.tolist()  # CPU 矩阵随请求带给 worker
            # 采样回答的文本一并带回：过程框的第 1 步要列出这 n 条回答
            payload["cached_texts"] = [str(value) for value in cached.get("texts") or []]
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
        '''停止进行中的拟合（网页「停止运行」= Ctrl+C）：杀掉拟合 worker 并取消排队中的请求。

        与客户端断开触发的 GeneratorExit 清理等效；返回是否确实有拟合 worker 被停止。'''
        process = self._fit_process
        self._cancel_epoch += 1
        if process is not None and process.poll() is None:
            process.kill()
            return True
        return False

    def stop_run(self) -> bool:
        '''网页运行日志框的「停止实验」：杀掉在跑的 worker 子进程（任意动作），并取消排队中的请求。

        空闲释放开启时在跑的就是那个常驻 worker，所以停止的同时模型也被释放，下一次调用重新加载。
        显存随进程退出交还操作系统（与客户端断开触发的 GeneratorExit 清理等效）；返回是否有 worker 被杀掉。'''
        self._cancel_epoch += 1
        process = self._active_process
        if process is not None and process.poll() is None:
            process.kill()
            return True
        return False

    def fit_iti_stream(self, payload: dict[str, Any]):
        """ITI probe 拟合生成器：{"log": {"stage", "text", "t"}} … 最后 {"done": True, … 摘要}。

        拟合在独立子进程中执行（分钟级），产物保存到磁盘后随进程退出；
        服务端只记录产物路径与其模型，供 status.probe_stale 提示。
        """
        self._ensure_not_fitting(is_fit=True)
        for chunk in self._worker_chunks("fit_iti", dict(payload), is_fit=True):
            if isinstance(chunk.get("log"), dict):
                yield {"log": chunk["log"]}
            elif "status" in chunk:
                yield {"status": chunk["status"]}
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
