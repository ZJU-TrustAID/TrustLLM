"""Local Qwen generation over the loopback vLLM service."""
from __future__ import annotations

from .lang import tr

import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

DEFAULT_QWEN_URL = "http://127.0.0.1:8767/v1"
DEFAULT_QWEN_MODEL = "qwen3.5-9b"


class LocalQwen:
    managed = False

    def lifecycle_status(self):
        return {"model": self.model, "state": "external", "loaded": None,
                "device": None, "dtype": None, "managed": False}

    def __init__(self, base_url=DEFAULT_QWEN_URL, model=DEFAULT_QWEN_MODEL, timeout=180):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        # Internal model traffic must not inherit an outbound HTTP proxy.
        self._opener = build_opener(ProxyHandler({}))

    def metadata(self):
        state = "unavailable"
        try:
            with self._opener.open(self.base_url + "/models", timeout=2) as response:
                data = json.load(response)
            if any(item.get("id") == self.model for item in data.get("data", [])):
                state = "ready"
        except (OSError, ValueError):
            pass
        return {"model": self.model, "model_name": "Qwen3.5-9B", "state": state}

    def generate(self, text, *, max_new_tokens=512, seed=None, on_progress=None):
        if not isinstance(text, str) or not text.strip():
            raise ValueError(tr("msg.qwen.input.must.not.be.empty"))
        if type(max_new_tokens) is not int or not 32 <= max_new_tokens <= 2048:
            raise ValueError(tr("msg.generation.length.must.be.an.integer.between.32.and.2048"))
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": text}],
            "max_tokens": max_new_tokens,
            "temperature": 0,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if seed is not None:
            payload["seed"] = int(seed)
        if on_progress is not None:
            payload['stream'] = True
            payload['stream_options'] = {'include_usage': True}
        request = Request(self.base_url + "/chat/completions", data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"})
        started = time.perf_counter()
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                if on_progress is None:
                    data = json.load(response)
                else:
                    content, finish, usage, done = '', None, {}, False
                    for line in response:
                        line = line.decode('utf-8').strip()
                        if not line.startswith('data:'):
                            continue
                        chunk = line[5:].strip()
                        if chunk == '[DONE]':
                            done = True
                            break
                        chunk = json.loads(chunk)
                        if chunk.get('error'):
                            raise RuntimeError('Generation stream failed')
                        if chunk.get('usage'): usage = chunk['usage']
                        for choice in chunk.get('choices', []):
                            text_delta = choice.get('delta', {}).get('content') or ''
                            content += text_delta
                            if text_delta: on_progress(len(content))
                            if choice.get('finish_reason'): finish = choice['finish_reason']
                    if not done or finish not in ('stop', 'length'):
                        raise RuntimeError('Generation stream ended before completion')
                    data = {'choices':[{'message':{'content':content},'finish_reason':finish}], 'usage':usage}
        except HTTPError as exc:
            message = tr("msg.qwen.rejected.the.request.check.the.input.length.and.generation.s") if exc.code == 400 else tr("msg.qwen.inference.failed.check.the.model.service.logs")
            raise RuntimeError(message) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise RuntimeError(tr("msg.qwen.is.not.ready.or.the.request.timed.out.try.again.later")) from exc
        try:
            choice = data["choices"][0]
            content = choice["message"]["content"]
            finish_reason = choice["finish_reason"]
            if not isinstance(content, str) or not content.strip():
                raise ValueError("empty answer")
            if finish_reason not in ("stop", "length"):
                raise ValueError("unexpected finish reason")
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise RuntimeError(tr("msg.qwen.did.not.return.a.valid.text.answer.no.output.audit.was.run")) from exc
        return {
            "model": self.model,
            "response": content,
            "finish_reason": finish_reason,
            "truncated": finish_reason == "length",
            "usage": data.get("usage", {}),
            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
        }


class ManagedQwen(LocalQwen):
    """A locally owned vLLM process, started only by a generation request."""
    managed = True

    def __init__(self, process, *, device="auto", dtype="auto", **kwargs):
        super().__init__(**kwargs)
        import threading
        self.process = process
        self.device, self.dtype = device, dtype
        self.state = "unloaded"
        self._lock = threading.RLock()
        self._closing = threading.Event()
        self.process.stop_event = self._closing

    def lifecycle_status(self):
        process = self.process.process
        state = self.state
        if state == "ready" and (process is None or process.poll() is not None):
            state = "error"
        progress = getattr(getattr(self.process, 'load_progress', None), 'value', None)
        if state == 'loading' and (progress or {}).get('stage') == 'download':
            state = 'downloading'
        return {"model": self.model, "model_name": "Qwen3.5-9B", "state": state,
                "progress": progress,
                "model_path": getattr(self.process, 'resolved_model', None) or getattr(self, "model_path", self.model),
                "loaded": state == "ready", "device": self.device, "dtype": self.dtype,
                "managed": True}

    metadata = lifecycle_status

    def _ensure_loaded(self):
        import logging
        with self._lock:
            if self._closing.is_set():
                raise RuntimeError(tr("msg.the.service.is.stopping"))
            if self.lifecycle_status()["state"] == "ready":
                return
            self.state = "loading"
            logging.getLogger(__name__).info("Qwen loading (reload)")
            try:
                if self.process.process is not None:
                    self.process.__exit__()
                self.process.__enter__()
                self.state = "ready"
            except BaseException:
                self.state = "error"
                raise

    def generate(self, text, *, max_new_tokens=512, seed=None, on_progress=None):
        # Validate before loading, including when used outside the web server.
        if not isinstance(text, str) or not text.strip():
            raise ValueError(tr("msg.qwen.input.must.not.be.empty"))
        if type(max_new_tokens) is not int or not 32 <= max_new_tokens <= 2048:
            raise ValueError(tr("msg.generation.length.must.be.an.integer.between.32.and.2048"))
        self._ensure_loaded()
        return super().generate(text, max_new_tokens=max_new_tokens, seed=seed, on_progress=on_progress)

    def unload(self, reason="manual"):
        if reason == "shutdown":
            self._closing.set()
        with self._lock:
            self.state = "unloading"
            try:
                self.process.__exit__()
                self.state = "unloaded"
            except BaseException:
                self.state = "error"
                raise
