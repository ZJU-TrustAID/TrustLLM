"""Supervise the local Qwen and guard web services with one command (POSIX)."""
from __future__ import annotations

from .lang import tr, lang_env

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import signal
import shutil
import socket
import subprocess
import time
import tempfile
from urllib.request import ProxyHandler, build_opener

from .generation import DEFAULT_QWEN_MODEL
from .model_source import resolve_model_source
from .lifecycle import idle_minutes


def build_commands(config, root):
    """Validate configuration before starting either model process."""
    guard, qwen, web = (config[key] for key in ("guard", "qwen", "web"))
    idle_minutes(guard.get("idle_unload_minutes", 30))
    idle_minutes(qwen.get("idle_unload_minutes", 15))
    for section in (guard, qwen):
        command = section["command"]
        if not isinstance(command, list) or not command or any(
            not isinstance(part, str) or not part for part in command
        ):
            raise ValueError(tr("msg.command.must.be.a.nonempty.array.of.strings"))
    for section in (qwen, web):
        if type(section["port"]) is not int or not 1 <= section["port"] <= 65535:
            raise ValueError(tr("msg.port.must.be.an.integer.between.1.and.65535"))
    if qwen["port"] == web["port"]:
        raise ValueError(tr("msg.qwen.and.the.web.service.must.use.different.ports"))
    if not isinstance(web["host"], str) or not web["host"]:
        raise ValueError(tr("msg.web.host.must.be.a.nonempty.address"))
    if not isinstance(guard["device"], str) or not guard["device"]:
        raise ValueError(tr("msg.guard.device.must.be.a.nonempty.string"))
    memory = qwen["gpu_memory_utilization"]
    if type(memory) not in (int, float) or not 0 < memory < 1:
        raise ValueError(tr("msg.gpu.memory.utilization.must.be.greater.than.0.and.less.than.1"))
    timeout = config["startup_timeout"]
    if type(timeout) not in (int, float) or not 0 < timeout <= 86400:
        raise ValueError(tr("msg.startup.timeout.must.be.greater.than.0.and.at.most.86400.seconds"))
    guard_model = resolve_model_source(guard["model"], root)
    qwen_model = resolve_model_source(qwen["model"], root)
    for model, filename in ((guard_model, "tokenizer_config.json"), (qwen_model, "config.json")):
        path = Path(model)
        if path.is_absolute() and not (path / filename).is_file():
            raise ValueError(tr("msg.model.directory.is.missing.prepare.the.weights.or.update.the.conf", p0=filename, p1=path))

    qwen_command = [
        *qwen["command"], "serve", qwen_model,
        "--served-model-name", DEFAULT_QWEN_MODEL,
        "--host", "127.0.0.1", "--port", str(qwen["port"]),
        "--max-model-len", "8192", "--max-num-seqs", "2",
        "--gpu-memory-utilization", str(memory), "--language-model-only",
        "--enforce-eager", "--reasoning-parser", "qwen3", "--generation-config", "vllm",
    ]
    if str(qwen.get("dtype") or "auto") != "auto":
        qwen_command += ["--dtype", str(qwen["dtype"])]
    guard_command = [
        *guard["command"], "-m", "guardrail_toolkit.server",
        "--model", guard_model,
        "--device", guard["device"], "--dtype", str(guard.get("dtype") or "auto"),
        "--host", web["host"], "--port", str(web["port"]),
        "--qwen-url", f"http://127.0.0.1:{qwen['port']}/v1",
        "--qwen-model", DEFAULT_QWEN_MODEL,
        "--idle-unload-minutes", str(guard.get("idle_unload_minutes", 30)),
        "--qwen-idle-unload-minutes", str(qwen.get("idle_unload_minutes", 15)),
    ]
    if web.get("trust_proxy"):
        # 经 hub 同源反代访问：Origin/Host 属于 hub 端口，放宽校验（仅回环监听）。
        guard_command.append("--trust-proxy")
    return qwen_command, guard_command


def qwen_env(config, base=None):
    """Environment for the vLLM subprocess: pin the card via qwen.device.

    vLLM has no --device flag; ``cuda:N`` maps to CUDA_VISIBLE_DEVICES=N so the
    target model lands on the card chosen in the hub (auto resolved by the hub).
    """
    env = dict(base if base is not None else os.environ)
    device = str(config.get("qwen", {}).get("device") or "")
    if device.startswith("cuda:"):
        env["CUDA_VISIBLE_DEVICES"] = device.split(":", 1)[1]
    # The bundled FlashInfer build may try to JIT compile ``compute_89`` with
    # an older system nvcc on L40 hosts.  Native sampling is compatible with
    # the same vLLM server and avoids making frontend startup depend on that
    # optional compiler toolchain.
    env["VLLM_USE_FLASHINFER_SAMPLER"] = "0"
    return env


def check_port(host, port):
    # Fail before loading any weights when an existing service owns a port.
    with socket.create_server((host, port)):
        pass


def check_children(children):
    for name, process in children:
        code = process.poll()
        if code is not None:
            raise RuntimeError(tr("msg.exited.code.check.runs.log", p0=name, p1=code, p2=name))


def wait_ready(url, children, timeout):
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        check_children(children)
        try:
            with opener.open(url, timeout=min(2, max(0.01, deadline - time.monotonic()))) as response:
                if response.status == 200:
                    check_children(children)
                    return
        except OSError:
            pass
        time.sleep(0.2)
    raise TimeoutError(tr("msg.timed.out.waiting.for.service.check.the.logs.under.runs", p0=url))


def stop_children(children, grace=10):
    # Signal the entire session, including vLLM workers and conda wrappers.
    for _, process in reversed(children):
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + grace
    for _, process in reversed(children):
        try:
            process.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            pass
    for _, process in reversed(children):
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()


def run(config, root):
    from .settings import resolve_devices
    card_config = json.dumps(config)
    config = resolve_devices(config)
    qwen_command, guard_command = build_commands(config, root)
    for name, command in (("qwen", qwen_command), ("guard", guard_command)):
        executable = command[0]
        if os.sep in executable:
            executable = str(root / executable)
        if shutil.which(executable) is None:
            raise ValueError(tr("msg.cannot.find.the.launch.command.update.command.in.the.configuratio", p0=name, p1=command[0]))
    check_port("127.0.0.1", config["qwen"]["port"])
    check_port(config["web"]["host"], config["web"]["port"])
    log_dir = root / "runs"
    log_dir.mkdir(exist_ok=True)
    env = os.environ.copy()
    env.update(lang_env())
    env["PYTHONUNBUFFERED"] = "1"
    env["VLLM_NO_USAGE_STATS"] = "1"
    env["GUARDRAIL_CARD_CONFIG"] = card_config
    env["GUARDRAIL_CONFIG_ROOT"] = str(root)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(root / "src"), env.get("PYTHONPATH")]))
    runtime_dir = tempfile.TemporaryDirectory(prefix="lifecycle-", dir=log_dir)
    pid_file = Path(runtime_dir.name) / "qwen.pid"
    env["GUARDRAIL_MANAGED_QWEN"] = json.dumps({
        "command": qwen_command, "port": config["qwen"]["port"],
        "device": config["qwen"].get("device", "auto"),
        "dtype": config["qwen"].get("dtype", "auto"),
        "timeout": config["startup_timeout"], "cwd": str(root),
        "log_path": str(log_dir / "qwen.log"), "pid_file": str(pid_file),
    })
    children = []

    def interrupted(signum, frame):
        raise KeyboardInterrupt

    previous = {sig: signal.signal(sig, interrupted) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        with ExitStack() as stack:
            try:
                for name, command, url in (
                    ("guard", guard_command, None),
                ):
                    logfile = stack.enter_context((log_dir / f"{name}.log").open("a", encoding="utf-8"))
                    logfile.write(tr("msg.starting", p0=time.strftime('%Y-%m-%d %H:%M:%S'), p1=name))
                    logfile.flush()
                    print(tr("msg.starting.log", p0=name, p1=log_dir / (name + '.log')), flush=True)
                    process_env = qwen_env(config, env) if name == "qwen" else env
                    children.append((name, subprocess.Popen(
                        command, cwd=root, env=process_env, stdout=logfile, stderr=subprocess.STDOUT,
                        start_new_session=True,
                    )))
                    if url is None:
                        host = config["web"]["host"]
                        host = "127.0.0.1" if host == "0.0.0.0" else host
                        url = f"http://{host}:{config['web']['port']}/api/health"
                    wait_ready(url, children, config["startup_timeout"])
                print(tr("msg.ready.http.ctrl.c.stops.the.service.and.its.model.processes", p0=host, p1=config['web']['port']), flush=True)
                print(tr("msg.xguard.loads.on.the.first.audit.qwen.starts.on.the.first.generati"), flush=True)
                while True:
                    check_children(children)
                    time.sleep(0.5)
            finally:
                # Repeated Ctrl+C must not interrupt worker cleanup.
                for sig in previous:
                    signal.signal(sig, signal.SIG_IGN)
                stop_children(children)
                # The web process normally owns cleanup. Recover its separate
                # vLLM process group as well after a crash or forced shutdown.
                try:
                    pid = int(pid_file.read_text(encoding="ascii"))
                except FileNotFoundError:
                    pass
                else:
                    try:
                        os.killpg(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                runtime_dir.cleanup()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def main(root=None):
    parser = argparse.ArgumentParser(description=tr("msg.start.the.guardrail.page.and.load.models.on.demand.ctrl.c.stops.b"))
    parser.add_argument("--config", help="配置文件；默认优先 config.local.json，否则 config.json")
    args = parser.parse_args()
    root = Path(root or Path.cwd()).resolve()
    config_path = root / (args.config or ("config.local.json" if (root / "config.local.json").exists() else "config.json"))
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
        from .settings import load_card_overrides
        if config_path.parent.resolve() == root or config_path.name == "guardrail-server-config.json":
            config = load_card_overrides(config, root)
        run(config, root)
    except KeyboardInterrupt:
        print(tr("msg.guard.and.qwen.stopped"), flush=True)
        return 0
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        print(tr("msg.run.failed", p0=exc), flush=True)
        return 1
    return 0
