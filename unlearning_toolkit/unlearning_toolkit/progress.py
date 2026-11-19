"""Flushed phase messages while long downloads/loads have no known total."""
from contextlib import contextmanager
import threading
import time


@contextmanager
def phase(name, detail="", *, interval=10):
    started = time.monotonic()
    finished = threading.Event()
    print(f"[阶段] {name}{' · ' + detail if detail else ''}", flush=True)
    def heartbeat():
        while not finished.wait(interval):
            print(f"[进度/{name}] 进行中 · 已用时 {int(time.monotonic()-started)} 秒", flush=True)
    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        yield
    except BaseException:
        finished.set()
        thread.join()
        print(f"[阶段] {name}未完成", flush=True)
        raise
    else:
        finished.set()
        thread.join()
        print(f"[阶段] {name}完成 · 用时 {time.monotonic()-started:.1f} 秒", flush=True)
