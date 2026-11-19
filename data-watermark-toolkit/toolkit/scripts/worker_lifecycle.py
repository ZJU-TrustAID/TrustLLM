"""Process ownership for one-shot model workers; never imports model libraries."""
from __future__ import annotations

import os
import signal
import subprocess

KILL = getattr(signal, "SIGKILL", 9)


def spawn_worker(command, **kwargs):
    """Give a worker its own process group so cancellation covers its children."""
    if os.name == "posix":
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(command, **kwargs)
    pid = getattr(proc, "pid", None)
    proc._datamark_process_group = (os.name == "posix"
                                    and isinstance(pid, int) and pid > 0)
    return proc


def terminate_worker(proc, timeout=3):
    """Terminate the owned process group, escalate if necessary, and reap it."""
    pid = getattr(proc, "pid", None)
    grouped = (getattr(proc, "_datamark_process_group", False)
               and isinstance(pid, int) and pid > 0)

    def send(sig):
        try:
            if grouped:
                os.killpg(pid, sig)
            elif proc.poll() is None:
                proc.kill() if sig == KILL else proc.terminate()
        except ProcessLookupError:
            pass

    send(signal.SIGTERM)
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        send(KILL)
        proc.wait(timeout=timeout)
    finally:
        # The group leader can exit before a descendant. Release those too.
        if grouped:
            send(KILL)
    return proc.returncode
