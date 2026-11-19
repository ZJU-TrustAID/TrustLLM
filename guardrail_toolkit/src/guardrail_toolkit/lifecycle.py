"""Serialize real requests and unload resident models after an idle window.

The condition protects bookkeeping only: status remains readable during loading,
inference and unloading. A request reserves the whole input/generation/output
pipeline, while each model's deadline is renewed only if that model was used.
"""
from contextlib import contextmanager
import logging
import math
import threading
import time

LOG = logging.getLogger(__name__)


def idle_minutes(value):
    if isinstance(value, bool):
        raise ValueError("idle_unload_minutes 必须为非负有限数值")
    try:
        value = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("idle_unload_minutes 必须为非负有限数值") from exc
    if not math.isfinite(value) or value < 0 or value > 525600:
        raise ValueError("idle_unload_minutes 必须在 0–525600 分钟之间")
    return value


class _TrackedModel:
    def __init__(self, owner, name, model):
        self.owner, self.name, self.model = owner, name, model

    def __getattr__(self, name):
        method = getattr(self.model, name)
        if name not in {"check_input", "check_output", "generate"}:
            return method

        def run(*args, **kwargs):
            with self.owner._condition:
                self.owner._used.add(self.name)
            return method(*args, **kwargs)
        return run


class ModelLifecycle:
    def __init__(self, guard, generator=None, *, guard_minutes=30, qwen_minutes=15,
                 timer_factory=threading.Timer, clock=time.monotonic, wall_clock=time.time):
        self._condition = threading.Condition(threading.RLock())
        self._models = {"guard": guard}
        if generator is not None:
            self._models["qwen"] = generator
        self._minutes = {"guard": idle_minutes(guard_minutes), "qwen": idle_minutes(qwen_minutes)}
        self._timer_factory, self._clock, self._wall_clock = timer_factory, clock, wall_clock
        self._timers, self._deadlines, self._last_used = {}, {}, {}
        self._last_finished = {}
        self._generation = 0
        self._used = set()
        self._active = self._unloading = self._closed = False
        self.guard = _TrackedModel(self, "guard", guard)
        self.generator = _TrackedModel(self, "qwen", generator) if generator is not None else None

    def _cancel_timers(self):
        self._generation += 1  # invalidate callbacks already waiting for the lock
        for timer in self._timers.values():
            timer.cancel()
        self._timers.clear()

    def _schedule(self):
        if self._closed:
            return
        for name, deadline in self._deadlines.items():
            timer = self._timer_factory(max(0, deadline - self._clock()), self._idle,
                                        args=(name, self._generation))
            timer.daemon = True
            self._timers[name] = timer
            timer.start()

    @contextmanager
    def request(self):
        with self._condition:
            while self._unloading and not self._closed:
                self._condition.wait()
            if self._closed:
                raise RuntimeError("服务正在停止")
            if self._active:
                raise BlockingIOError("正在处理另一条审计请求，请稍后重试")
            self._active = True
            self._used.clear()
            self._cancel_timers()
        try:
            yield
        finally:
            with self._condition:
                for name in self._used:
                    self._last_used[name] = self._wall_clock()
                    self._last_finished[name] = self._clock()
                    model = self._models[name]
                    # External services are observable but never owned/unloaded.
                    if self._minutes[name] > 0 and getattr(model, "managed", True):
                        self._deadlines[name] = self._clock() + self._minutes[name] * 60
                self._active = False
                self._schedule()
                self._condition.notify_all()

    def update_idle_minutes(self, guard, qwen):
        """Update idle policy without loading or replacing either model."""
        minutes = {"guard": idle_minutes(guard), "qwen": idle_minutes(qwen)}
        with self._condition:
            self._cancel_timers()
            self._minutes = minutes
            for name, model in self._models.items():
                info = getattr(model, "lifecycle_status", model.metadata)()
                loaded = info.get("loaded", info.get("state") == "ready")
                if loaded and getattr(model, "managed", True) and minutes[name] > 0 and name in self._last_finished:
                    self._deadlines[name] = self._last_finished[name] + minutes[name] * 60
                else:
                    self._deadlines.pop(name, None)
            if not self._active and not self._unloading:
                self._schedule()

    def replace_models(self, replacements):
        """Called only by a reserved request, before it uses either model."""
        with self._condition:
            if not self._active or self._used or self._closed:
                raise RuntimeError("只能在新审计开始前切换模型")
            if any(not getattr(self._models[name], "managed", True) for name in replacements):
                raise ValueError("外部生成服务不能由环境卡片切换，请通过 start.py 启动受管服务")
        # Unload outside the bookkeeping lock so lightweight status stays responsive.
        for name in replacements:
            self._models[name].unload(reason="config-change")
        with self._condition:
            if self._closed:
                raise RuntimeError("服务正在停止")
            for name, model in replacements.items():
                self._models[name] = model
                (self.guard if name == "guard" else self.generator).model = model
                self._deadlines.pop(name, None)
                self._last_used.pop(name, None)
                self._last_finished.pop(name, None)

    def _idle(self, name, generation):
        with self._condition:
            if (generation != self._generation or self._active or self._unloading or self._closed
                    or self._clock() < self._deadlines.get(name, float("inf"))):
                return
            self._unloading = True
            self._cancel_timers()
        self._release([name], "idle")

    def unload(self):
        with self._condition:
            if self._active or self._unloading:
                raise BlockingIOError("任务运行或释放中，请结束后再释放显存")
            self._unloading = True
            self._cancel_timers()
        self._release(list(self._models), "manual")
        return self.status()

    def _release(self, names, reason):
        errors = []
        try:
            for name in names:
                model = self._models[name]
                try:
                    if getattr(model, "managed", True):
                        model.unload(reason=reason)
                        LOG.info("Model unloaded: model=%s reason=%s", name, reason)
                    with self._condition:
                        self._deadlines.pop(name, None)
                except Exception as exc:
                    LOG.exception("Model unload failed: model=%s reason=%s", name, reason)
                    errors.append(exc)
                    with self._condition:
                        # Avoid a tight retry loop if the process cannot be stopped.
                        if name in self._deadlines:
                            self._deadlines[name] = self._clock() + 60
        finally:
            with self._condition:
                self._unloading = False
                self._schedule()
                self._condition.notify_all()
        if errors and reason != "idle":
            raise RuntimeError("部分模型释放失败，请查看服务日志") from errors[0]

    def status(self):
        with self._condition:
            result = {"service_mode": "resident", "busy": self._active,
                      "unloading": self._unloading, "models": {}}
            for name, model in self._models.items():
                # lifecycle_status is local bookkeeping, never a network/model call.
                status_fn = getattr(model, "lifecycle_status", model.metadata)
                info = dict(status_fn())
                deadline = self._deadlines.get(name)
                info.update(idle_unload_minutes=self._minutes[name],
                            last_used_at=self._last_used.get(name),
                            unload_at=(self._wall_clock() + max(0, deadline - self._clock())
                                       if deadline is not None and not self._active else None),
                            managed=getattr(model, "managed", True))
                info.setdefault("loaded", info.get("state") == "ready")
                result["models"][name] = info
            return result

    def close(self):
        with self._condition:
            self._closed = True
            self._cancel_timers()
            self._condition.notify_all()
        # Stop the heavyweight child first, even when a request is still waiting
        # for generation. The launcher also has a PID-file fallback after a crash.
        if "qwen" in self._models and getattr(self._models["qwen"], "managed", False):
            self._models["qwen"].unload(reason="shutdown")
        with self._condition:
            while self._active or self._unloading:
                self._condition.wait()
            self._unloading = True
        self._release(list(self._models), "shutdown")
