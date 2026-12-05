"""Bounded in-memory results for web requests that may outlast a proxy timeout."""

from .lang import tr, current_lang
from contextvars import copy_context
from collections import OrderedDict
import threading
import logging
import uuid


class BackgroundJobs:
    def __init__(self):
        self._lock = threading.Lock()
        self._running = False
        self._results = OrderedDict()
        self._events = {}

    def submit(self, action, *, with_events=False):
        context = copy_context()
        language = current_lang()
        with self._lock:
            if self._running:
                raise BlockingIOError(tr("msg.another.audit.request.is.in.progress.try.again.later"))
            job_id = uuid.uuid4().hex
            self._running = True
            self._results[job_id] = {"job_id": job_id, "lang": language, "status": "running"}
            self._events[job_id] = []
            while len(self._results) > 16:
                expired, _ = self._results.popitem(last=False)
                self._events.pop(expired, None)
        def emit(event):
            with self._lock:
                events = self._events[job_id]
                # Request budgets cap generation at 2048 and each audit at 1024.
                if len(events) >= 8192:
                    raise RuntimeError("Too many progress events")
                events.append({**event, "sequence": len(events)})
        def run():
            code, result = 503, {"detail": tr("msg.the.background.job.failed.check.the.service.logs")}
            try:
                code, result = action(emit) if with_events else action()
            except Exception:
                logging.getLogger(__name__).exception("Background request failed")
            finally:
                with self._lock:
                    self._running = False
                    self._results[job_id] = {"job_id": job_id, "lang": language, "status": "completed",
                                             "status_code": code, "result": result}
        try:
            threading.Thread(target=lambda: context.run(run), daemon=True).start()
        except Exception:
            with self._lock:
                self._running = False
                self._results.pop(job_id, None)
            raise
        return {"job_id": job_id, "lang": language, "status": "running"}

    def get(self, job_id, after=None):
        with self._lock:
            result = self._results.get(job_id)
            if result is None: return None
            snapshot = dict(result)
            if after is not None:
                events = self._events[job_id]
                snapshot.update(events=events[after:], next_cursor=len(events))
            return snapshot
