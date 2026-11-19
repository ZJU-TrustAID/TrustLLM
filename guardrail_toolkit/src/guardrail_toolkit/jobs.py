"""Bounded in-memory results for web requests that may outlast a proxy timeout."""
from collections import OrderedDict
import threading
import logging
import uuid


class BackgroundJobs:
    def __init__(self):
        self._lock = threading.Lock()
        self._running = False
        self._results = OrderedDict()

    def submit(self, action):
        with self._lock:
            if self._running:
                raise BlockingIOError("正在处理另一条审计请求，请稍后重试")
            job_id = uuid.uuid4().hex
            self._running = True
            self._results[job_id] = {"job_id": job_id, "status": "running"}
            while len(self._results) > 16:
                self._results.popitem(last=False)
        def run():
            code, result = 503, {"detail": "后台任务失败，请查看服务日志"}
            try:
                code, result = action()
            except Exception:
                logging.getLogger(__name__).exception("Background request failed")
            finally:
                with self._lock:
                    self._running = False
                    self._results[job_id] = {"job_id": job_id, "status": "completed",
                                             "status_code": code, "result": result}
        try:
            threading.Thread(target=run, daemon=True).start()
        except Exception:
            with self._lock:
                self._running = False
                self._results.pop(job_id, None)
            raise
        return {"job_id": job_id, "status": "running"}

    def get(self, job_id):
        with self._lock:
            result = self._results.get(job_id)
            return dict(result) if result else None
