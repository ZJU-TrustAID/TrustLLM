"""Apply an optional, deployment-local Python choice before loading the chapter.

The manifest stays portable. An existing Hub can retain its cached conda command:
the chapter entry points dispatch to the selected interpreter themselves.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys


CONFIG_PATH = Path(__file__).resolve().parents[1] / "runtime.local.json"


def configured_python(config_path: Path = CONFIG_PATH) -> Path | None:
    """Return an explicit deployment choice, or None for the caller's Python."""
    override = os.environ.get("DATAMARK_PYTHON")
    if override is not None:
        raw = override
    elif config_path.exists():
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"无法读取 DataMark 运行环境配置 {config_path}: {exc}") from exc
        if not isinstance(config, dict):
            raise RuntimeError(f"DataMark 运行环境配置必须是 JSON 对象: {config_path}")
        raw = config.get("python", "")
    else:
        return None
    if not isinstance(raw, str):
        raise RuntimeError("DataMark runtime.local.json 的 python 必须是字符串")
    if not raw.strip():
        return None
    target = Path(raw.strip()).expanduser()
    if not target.is_absolute():
        raise RuntimeError("DataMark 的 Python 解释器必须是绝对路径")
    if not target.is_file() or not os.access(target, os.X_OK):
        raise RuntimeError(f"DataMark 的 Python 解释器不存在或不可执行: {target}")
    return target


def ensure_runtime(*, script: str | None = None, module: str | None = None) -> None:
    """Re-exec only a CLI entry point; importing chapter modules has no effect."""
    if (script is None) == (module is None):
        raise ValueError("Provide exactly one script or module")
    try:
        target = configured_python()
    except RuntimeError as exc:
        print(f"[datamark-runtime] 配置错误: {exc}", file=sys.stderr, flush=True)
        raise SystemExit(2) from exc
    if target is None:
        return
    if target.resolve() == Path(sys.executable).resolve():
        print(f"[datamark-runtime] Python: {sys.executable}", file=sys.stderr, flush=True)
        return
    command = [str(target)]
    command.extend(["-m", module] if module else [str(Path(script).resolve())])
    command.extend(sys.argv[1:])
    env = dict(os.environ)
    # Match Hub's clean library search and keep the chosen environment complete.
    env.pop("LD_LIBRARY_PATH", None)
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    env["PYTHONNOUSERSITE"] = "1"
    print(f"[datamark-runtime] 重定向到 {target}", file=sys.stderr, flush=True)
    try:
        os.execve(str(target), command, env)
    except OSError as exc:
        print(f"[datamark-runtime] 无法启动部署解释器 {target}: {exc}", file=sys.stderr, flush=True)
        raise SystemExit(2) from exc
