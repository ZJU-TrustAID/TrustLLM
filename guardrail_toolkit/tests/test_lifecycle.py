"""Exercise lifecycle contracts without importing GPU libraries."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from guardrail_toolkit.lifecycle import ModelLifecycle, idle_minutes
from guardrail_toolkit.pipeline import GuardedChat


class Clock:
    now = 1000

    def __call__(self):
        return self.now


class Timer:
    def __init__(self, delay, callback, args):
        self.delay, self.callback, self.args = delay, callback, args
        self.cancelled = False

    def start(self):
        pass

    def cancel(self):
        self.cancelled = True

    def fire(self):
        # Deliberately deliver even cancelled callbacks to exercise race safety.
        self.callback(*self.args)


class Result:
    def __init__(self, safe):
        self.safe = safe

    def to_dict(self):
        return {"verdict": "safe" if self.safe else "unsafe"}


class Model:
    managed = True

    def __init__(self):
        self.loaded = False
        self.loads = self.calls = 0
        self.reasons = []
        self.safe = True
        self.on_call = lambda: None
        self.on_unload = lambda: None

    def metadata(self):
        return {"state": "ready" if self.loaded else "unloaded", "loaded": self.loaded}

    def check_input(self, *args, **kwargs):
        self.calls += 1
        self.loads += not self.loaded
        self.loaded = True
        self.on_call()
        return Result(self.safe)

    check_output = check_input

    def generate(self, *args, **kwargs):
        self.check_input()
        return {"response": "answer", "truncated": False}

    def unload(self, reason="manual"):
        self.on_unload()
        self.loaded = False
        self.reasons.append(reason)


@pytest.fixture
def runtime():
    guard, qwen, clock = Model(), Model(), Clock()
    runtime = ModelLifecycle(guard, qwen, timer_factory=Timer, clock=clock, wall_clock=clock)
    yield runtime, guard, qwen, clock
    runtime.close()


def test_status_is_lightweight_and_single_audit_never_loads_qwen(runtime):
    lifecycle, guard, qwen, _ = runtime
    assert lifecycle.status()["service_mode"] == "resident"
    assert guard.loads == qwen.loads == 0
    with lifecycle.request():
        lifecycle.guard.check_input("hello")
    assert guard.loads == 1 and qwen.loads == 0
    status = lifecycle.status()["models"]
    assert status["guard"]["unload_at"] == 2800
    assert status["guard"]["idle_unload_minutes"] == 30
    assert status["qwen"]["idle_unload_minutes"] == 15
    assert status["qwen"]["unload_at"] is None


def test_input_block_does_not_start_qwen(runtime):
    lifecycle, guard, qwen, _ = runtime
    guard.safe = False
    with lifecycle.request():
        result = GuardedChat(lifecycle.guard, lifecycle.generator).run("hello")
    assert result["status"] == "input_blocked"
    assert qwen.loads == 0


def test_independent_idle_windows_release_and_reload(runtime):
    lifecycle, guard, qwen, clock = runtime
    chat = GuardedChat(lifecycle.guard, lifecycle.generator)
    with lifecycle.request():
        assert chat.run("hello")["release_allowed"]
    assert guard.loads == qwen.loads == 1
    clock.now += 900
    lifecycle._timers["qwen"].fire()
    assert not qwen.loaded and guard.loaded
    clock.now += 900
    lifecycle._timers["guard"].fire()
    assert not guard.loaded
    with lifecycle.request():
        assert chat.run("hello")["release_allowed"]
    assert guard.loads == qwen.loads == 2


def test_pipeline_protection_and_stale_timer_cannot_unload(runtime):
    lifecycle, guard, qwen, clock = runtime
    with lifecycle.request():
        lifecycle.guard.check_input("hello")
    old_timer = lifecycle._timers["guard"]

    def during_generation():
        clock.now += 3600
        old_timer.fire()
        assert guard.loaded
        assert lifecycle.status()["busy"]
        with pytest.raises(BlockingIOError):
            lifecycle.unload()
        with pytest.raises(BlockingIOError):
            with lifecycle.request():
                pass

    qwen.on_call = during_generation
    with lifecycle.request():
        GuardedChat(lifecycle.guard, lifecycle.generator).run("hello")
        assert not guard.reasons
    old_timer.fire()  # also unsafe if an old callback fires after the new request
    assert guard.loaded
    assert lifecycle.status()["models"]["guard"]["unload_at"] == clock.now + 1800


def test_guard_only_request_does_not_renew_qwen_deadline(runtime):
    lifecycle, _, _, clock = runtime
    with lifecycle.request():
        lifecycle.generator.generate("hello")
    clock.now += 800
    with lifecycle.request():
        lifecycle.guard.check_input("hello")
    assert lifecycle.status()["models"]["qwen"]["unload_at"] == 1900


def test_exception_still_arms_idle_release(runtime):
    lifecycle, guard, _, _ = runtime
    with pytest.raises(RuntimeError):
        with lifecycle.request():
            lifecycle.guard.check_input("hello")
            raise RuntimeError("generation failed")
    assert not lifecycle.status()["busy"]
    assert "guard" in lifecycle._timers
    lifecycle.unload()
    assert not guard.loaded


def test_new_request_waits_for_unload_and_status_remains_readable(runtime):
    lifecycle, guard, _, _ = runtime
    entered, release, started, called = Event(), Event(), Event(), Event()
    def unload():
        entered.set()
        assert release.wait(5)
    guard.on_unload = unload
    guard.on_call = called.set
    def request():
        started.set()
        with lifecycle.request():
            lifecycle.guard.check_input("hello")
    with ThreadPoolExecutor(max_workers=2) as pool:
        unloading = pool.submit(lifecycle.unload)
        try:
            assert entered.wait(5)
            running = pool.submit(request)
            assert started.wait(5)
            assert lifecycle.status()["unloading"]
            assert not called.is_set()
        finally:
            release.set()
        unloading.result(timeout=5)
        running.result(timeout=5)
    assert called.is_set() and guard.loaded


def test_zero_disables_idle_but_manual_and_shutdown_still_release():
    guard = Model()
    lifecycle = ModelLifecycle(guard, guard_minutes=0, timer_factory=Timer)
    with lifecycle.request():
        lifecycle.guard.check_input("hello")
    assert lifecycle._timers == {}
    lifecycle.unload()
    assert not guard.loaded
    with lifecycle.request():
        lifecycle.guard.check_input("hello")
    lifecycle.close()
    assert not guard.loaded
    with pytest.raises(RuntimeError):
        with lifecycle.request():
            pass


def test_external_generator_is_never_unloaded(runtime):
    lifecycle, _, qwen, _ = runtime
    qwen.managed = False
    with lifecycle.request():
        lifecycle.generator.generate("hello")
    lifecycle.unload()
    assert qwen.loaded and not qwen.reasons
    assert "qwen" not in lifecycle._timers


@pytest.mark.parametrize("value", [-1, True, "nan", "inf", None, 525601])
def test_bad_idle_config(value):
    with pytest.raises(ValueError):
        idle_minutes(value)
