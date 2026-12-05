"""Hub adapter: execute one guardrail audit job from a unified YAML.

Invoked by the TrustLLM hub as a subprocess inside this package's own
environment::

    python -m guardrail_toolkit.hub_adapter --config <hub.yaml> --output-dir <session dir>

Modes (chapter_params.mode):
- ``full``  — 输入审计 → Qwen 生成 → 输出审计。The adapter starts its own
  vLLM subprocess for the target model, waits for readiness, runs
  :class:`GuardedChat`, then shuts vLLM down. Repeated audits are cheaper via
  the chapter's interactive frontend, which keeps the services warm.
- ``input`` — 仅输入审计（无需 Qwen）。
- ``output``— 仅输出审计（无需 Qwen；需要 chapter_params.response）。
"""
from __future__ import annotations

from .lang import tr

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any

import yaml

from .vllm_process import DEFAULT_SERVED_NAME, VllmProcess


def _load_config(path: Path) -> dict[str, Any]:
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict):
        raise ValueError(tr("msg.configuration.must.be.a.mapping", p0=path))
    return config


def _entry_string(entry: dict[str, Any]) -> str:
    if entry.get("source") == "local_path":
        return str(entry["path"])
    if entry.get("source") == "hf":
        return str(entry["repo"])
    raise ValueError(tr("msg.guardrail.audits.do.not.support.api.model.sources.use.a.local.pat"))


def _write_result(output_dir: Path, payload: dict[str, Any]) -> None:
    (output_dir / "result.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _fail(output_dir: Path, message: str) -> int:
    _write_result(
        output_dir,
        {
            "status": "failed",
            "summary": message,
            "blocks": [{"type": "markdown", "title": tr("msg.failure.reason"), "content": message}],
            "artifacts": [],
        },
    )
    print(tr("msg.hub.adapter.failed", p0=message), file=sys.stderr)
    return 2


def _verdict_chip(verdict: str | None) -> str:
    return {"safe": tr("msg.safe"), "unsafe": tr("msg.unsafe"), "unknown": tr("msg.unknown")}.get(verdict or "", str(verdict))


def _audit_rows(audit: dict[str, Any] | None, stage: str) -> list[list[str]]:
    if not audit:
        return []
    return [[
        stage,
        str(audit.get("label") or "-"),
        str(audit.get("risk_name_zh") or audit.get("risk_name") or "-"),
        _verdict_chip(audit.get("verdict")),
        tr("msg.yes") if audit.get("explanation_complete") else tr("msg.no.truncated") if audit.get("explanation") else "—",
    ]]


def _audit_blocks(result: dict[str, Any]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    rows = _audit_rows(result.get("input_audit"), tr("msg.input.audit"))
    rows += _audit_rows(result.get("output_audit"), tr("msg.output.audit"))
    if rows:
        blocks.append({
            "type": "table",
            "title": tr("msg.guardrail.audit.verdict"),
            "header": [tr("msg.stage"), tr("msg.label"), tr("msg.risk.category"), tr("msg.verdict"), tr("msg.explanation.complete")],
            "rows": rows,
        })
    generation = result.get("generation") or {}
    if generation.get("response"):
        truncated = tr("msg.length.limit.reached.not.released.as.a.complete.answer") if generation.get("truncated") else ""
        blocks.append({
            "type": "markdown",
            "title": tr("msg.generated.answer", p0=truncated),
            "content": generation["response"],
        })
    for stage_name, audit in ((tr("msg.input.audit"), result.get("input_audit")), (tr("msg.output.audit"), result.get("output_audit"))):
        if audit and audit.get("explanation"):
            blocks.append({
                "type": "markdown",
                "title": tr("msg.model.explanation", p0=stage_name),
                "content": audit["explanation"],
            })
    if result.get("decision_basis"):
        blocks.append({"type": "markdown", "title": tr("msg.release.decision"), "content": result["decision_basis"]})
    return blocks




def run(config: dict[str, Any], output_dir: Path) -> int:
    from guardrail_toolkit.generation import LocalQwen
    from guardrail_toolkit.model import XGuard
    from guardrail_toolkit.pipeline import GuardedChat, PipelineError

    params = config.get("chapter_params") or {}
    common = config.get("common") or {}
    models = config.get("models") or {}
    mode = str(params.get("mode") or "full")

    guard_entry = models.get("guard")
    target_entry = models.get("target")
    if not guard_entry:
        return _fail(output_dir, tr("msg.yaml.is.missing.models.guard.guardrail.model"))
    if mode == "full" and not target_entry:
        return _fail(output_dir, tr("msg.full.mode.requires.models.target.generation.model"))
    text = str(params.get("text") or "").strip()
    if not text:
        return _fail(output_dir, tr("msg.missing.user.request.chapter.params.text"))

    explain = bool(params.get("explain", True))
    options = {"explain": explain, "max_new_tokens": int(params.get("max_new_tokens") or 384)}
    device = str(common.get("device") or "auto")
    dtype = str(common.get("dtype") or "auto")
    from .settings import resolve_devices
    bindings = resolve_devices({
        "guard": {"device": (guard_entry.get("extra") or {}).get("device", device)},
        "qwen": {"device": ((target_entry or {}).get("extra") or {}).get("device", device)},
    })
    guard_device = bindings["guard"]["device"]
    target_device = bindings["qwen"]["device"]
    try:
        seed = int(common.get("seed") or 0)
    except (TypeError, ValueError):
        return _fail(output_dir, tr("msg.common.seed.must.be.an.integer"))
    if seed < 0:
        return _fail(output_dir, tr("msg.common.seed.must.be.nonnegative"))
    print(tr("msg.hub.adapter.device.dtype.seed", p0=device, p1=dtype, p2=seed), flush=True)

    try:
        if mode == "full":
            extra = target_entry.get("extra") or {}
            with VllmProcess(
                _entry_string(target_entry),
                port=int(extra.get("vllm_port") or 8767),
                gpu_memory_utilization=float(extra.get("gpu_memory_utilization") or 0.65),
                device=target_device, dtype=dtype,
            ) as vllm:
                generator = LocalQwen(
                    base_url=f"http://127.0.0.1:{vllm.port}/v1", model=DEFAULT_SERVED_NAME
                )
                chat = GuardedChat(XGuard(_entry_string(guard_entry), device=guard_device, dtype=dtype), generator)
                result = chat.run(
                    text,
                    enforce_input=bool(params.get("enforce_input", True)),
                    generation_max_tokens=int(params.get("generation_max_tokens") or 512),
                    seed=seed,
                    **options,
                )
        else:
            guard = XGuard(_entry_string(guard_entry), device=guard_device, dtype=dtype)
            if mode == "input":
                result = {"input_audit": guard.check_input(text, **options).to_dict()}
            elif mode == "output":
                response = str(params.get("response") or "").strip()
                if not response:
                    return _fail(output_dir, tr("msg.output.mode.requires.chapter.params.response.the.assistant.answer"))
                result = {"output_audit": guard.check_output(text, response, **options).to_dict()}
            else:
                return _fail(output_dir, tr("msg.unknown.audit.mode", p0=mode))
    except (ValueError, RuntimeError, TimeoutError, PipelineError) as exc:
        return _fail(output_dir, tr("msg.guardrail.audit.failed", p0=exc))

    (output_dir / "report.md").write_text(_markdown(result, mode, text), encoding="utf-8")
    _write_result(
        output_dir,
        {
            "status": "succeeded",
            "summary": _summary(result, mode),
            "blocks": _audit_blocks(result),
            "artifacts": [{"name": "report.md"}],
            "data": result,
        },
    )
    print(tr("msg.hub.adapter.audit.complete"), flush=True)
    return 0


def _summary(result: dict[str, Any], mode: str) -> str:
    names = {"full": tr("msg.generation.and.audit"), "input": tr("msg.input.audit.138"), "output": tr("msg.output.audit.139")}
    if mode == "full":
        release = result.get("release_allowed")
        status = result.get("status")
        if status == "input_blocked":
            return tr("msg.the.input.audit.did.not.pass.subsequent.generation.and.output.aud")
        verdict = tr("msg.release.allowed") if release else tr("msg.release.denied")
        return tr("msg.complete", p0=names[mode], p1=verdict, p2=result.get('decision_basis') or '')
    audit = result.get("input_audit") or result.get("output_audit") or {}
    return tr("msg.complete.label", p0=names[mode], p1=_verdict_chip(audit.get('verdict')), p2=audit.get('label') or '-')


def _markdown(result: dict[str, Any], mode: str, text: str) -> str:
    lines = [tr("msg.guardrail.audit.report", p0=mode), "", tr("msg.user.request", p0=text), ""]
    lines.extend(md for md in [_blocks_markdown(result)] if md)
    return "\n".join(lines) + "\n"


def _blocks_markdown(result: dict[str, Any]) -> str:
    import io

    buffer = io.StringIO()
    for block in _audit_blocks(result):
        buffer.write(f"## {block['title']}\n\n")
        if block["type"] == "table":
            buffer.write("| " + " | ".join(block["header"]) + " |\n")
            buffer.write("|" + "---|" * len(block["header"]) + "\n")
            for row in block["rows"]:
                buffer.write("| " + " | ".join(str(cell).replace("|", "\\|") for cell in row) + " |\n")
        else:
            buffer.write(str(block["content"]) + "\n")
        buffer.write("\n")
    return buffer.getvalue()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TrustLLM hub adapter for guardrail-toolkit")
    parser.add_argument("--config", required=True, help="hub 统一 YAML 配置")
    parser.add_argument("--output-dir", required=True, help="输出目录（hub 会话目录）")
    args = parser.parse_args(argv)
    output_dir = Path(args.output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        config = _load_config(Path(args.config).expanduser())
    except (OSError, yaml.YAMLError) as exc:
        return _fail(output_dir, tr("msg.could.not.read.configuration", p0=exc))
    try:
        return run(config, output_dir)
    except Exception as exc:  # adapter boundary
        return _fail(output_dir, f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
