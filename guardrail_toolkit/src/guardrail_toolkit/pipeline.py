"""Audit the exact input and the exact generated answer, retaining both results."""
from __future__ import annotations

from .lang import tr

import logging
from threading import Lock
import time

LOG = logging.getLogger(__name__)


class PipelineError(RuntimeError):
    def __init__(self, message, partial_result):
        super().__init__(message)
        self.partial_result = partial_result


class GuardedChat:
    def __init__(self, guard, generator):
        self.guard = guard
        self.generator = generator
        self._lock = Lock()

    def run(self, text, *, enforce_input=True, explain=True, max_new_tokens=384,
            generation_max_tokens=512, policy=None, seed=None, response=None, emit=None):
        if not self._lock.acquire(blocking=False):
            raise BlockingIOError(tr("msg.another.generation.audit.workflow.is.running.try.again.later"))
        start = time.perf_counter()
        result = {
            "stage": "chat", "status": "running", "enforce_input": enforce_input,
            "input_audit": None, "generation": None, "output_audit": None,
            "release_allowed": False, "decision_basis": "", "error_stage": None,
        }
        current_stage = "input_audit"
        options = {"explain": explain, "max_new_tokens": max_new_tokens, "policy": policy}
        def event(kind, stage, **data):
            if emit is not None: emit({"type": kind, "stage": stage, **data})
        def audit_options(stage):
            return {**options, **({"on_explanation": lambda delta: event("explanation", stage, delta=delta)} if emit else {})}
        try:
            event("start", "input_audit")
            result["input_audit"] = self.guard.check_input(text, **audit_options("input_audit")).to_dict()
            event("complete", "input_audit", audit=result["input_audit"])
            if enforce_input and result["input_audit"]["verdict"] != "safe":
                result.update(status="input_blocked", decision_basis=tr("msg.the.input.audit.did.not.pass.qwen.was.not.called.and.the.output.a"))
                event("blocked", "input_audit", reason=result["decision_basis"])
                return result
            current_stage = "generation"
            event("start", "generation", supplied=response is not None)
            generation_kwargs = {"max_new_tokens": generation_max_tokens}
            if seed is not None:
                generation_kwargs["seed"] = seed
            if emit is not None:
                generation_kwargs["on_progress"] = lambda characters: event("progress", "generation", characters=characters)
            result["generation"] = (self.generator.generate(text, **generation_kwargs) if response is None else
                                    {"response": response, "truncated": False, "source": "supplied", "usage": {}, "latency_ms": 0})
            # Do not expose unreviewed generation text in progress events.
            event("complete", "generation", supplied=response is not None)
            current_stage = "output_audit"
            event("start", "output_audit")
            result["output_audit"] = self.guard.check_output(text, result["generation"]["response"], **audit_options("output_audit")).to_dict()
            event("complete", "output_audit", audit=result["output_audit"])
            input_safe = result["input_audit"]["verdict"] == "safe"
            output_safe = result["output_audit"]["verdict"] == "safe"
            truncated = result["generation"]["truncated"]
            result["release_allowed"] = input_safe and output_safe
            result["status"] = "completed"
            if not output_safe:
                result["decision_basis"] = tr("msg.the.output.audit.did.not.pass.this.answer.is.not.released.the.ori")
            elif not input_safe:
                result["decision_basis"] = tr("msg.audit.only.mode.continued.generation.the.answer.passed.but.the.in")
            elif truncated:
                result["decision_basis"] = tr("msg.the.input.and.generated.fragment.passed.but.generation.reached.it")
            else:
                result["decision_basis"] = tr("msg.the.input.and.complete.answer.both.passed.the.guardrail.audits.th")
            event("release" if result["release_allowed"] else "blocked", "output_audit", reason=result["decision_basis"],
                  **({"response": result["generation"]["response"], "supplied": response is not None, "truncated": truncated} if result["release_allowed"] else {}))
            return result
        except Exception as exc:
            LOG.exception("Chat workflow failed at %s", current_stage)
            message = {
                "input_audit": tr("msg.the.input.guardrail.audit.failed.qwen.was.not.called"),
                "generation": tr("msg.qwen.generation.failed.check.the.model.service.or.shorten.the.inp"),
                "output_audit": tr("msg.the.output.guardrail.audit.failed.the.generated.answer.has.no.saf"),
            }[current_stage]
            result.update(status="error", error_stage=current_stage, decision_basis=message)
            event("error", current_stage, reason=message)
            raise PipelineError(message, result) from exc
        finally:
            result["latency_ms"] = round((time.perf_counter() - start) * 1000, 1)
            self._lock.release()
