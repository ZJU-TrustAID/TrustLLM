#!/usr/bin/env bash
# Install the chapter environment. Models are selected/downloaded at runtime.
set -euo pipefail

ENV_NAME="${HUB_CONDA_ENV:-datamark}"
PYTHON_VERSION="${HUB_PYTHON_VERSION:-3.11}"
TORCH_VERSION="${HUB_TORCH_VERSION:-2.8.0+cu128}"
TORCH_INDEX_URL="${HUB_TORCH_INDEX_URL:-https://download.pytorch.org/whl/cu128}"
TORCH_EXTRA_INDEX_URL="${HUB_TORCH_EXTRA_INDEX_URL-https://pypi.org/simple}"
TOOLKIT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
REQUIREMENTS_FILE="${HUB_REQUIREMENTS_FILE:-${TOOLKIT_DIR}/requirements-deploy.txt}"
SETUP_STATE_DIR=""

cleanup() {
  if [[ -n "${SETUP_STATE_DIR}" ]]; then
    rm -f -- "${SETUP_STATE_DIR}/info.json" "${SETUP_STATE_DIR}/envs.json"
    rmdir -- "${SETUP_STATE_DIR}" 2>/dev/null || true
  fi
}
trap cleanup EXIT
trap 'setup_status=$?; echo "错误：DataMark 环境安装在第 ${LINENO} 行失败（退出码 ${setup_status}）。请查看上方日志；修复后可重复执行本脚本。" >&2' ERR

if [[ ! "${ENV_NAME}" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ || "${ENV_NAME}" == base ]]; then
  echo "错误：HUB_CONDA_ENV 必须是独立环境名（不能是路径或 base）。" >&2
  exit 2
fi
if [[ ! "${PYTHON_VERSION}" =~ ^[0-9]+\.[0-9]+(\.[0-9]+)?$ ]]; then
  echo "错误：HUB_PYTHON_VERSION 应为 3.11 这样的 Python 版本。" >&2
  exit 2
fi
if [[ ! -f "${REQUIREMENTS_FILE}" ]]; then
  echo "错误：依赖清单不存在：${REQUIREMENTS_FILE}" >&2
  exit 2
fi
if [[ -n "${HUB_TORCH_REQUIREMENTS_FILE:-}" && ! -f "${HUB_TORCH_REQUIREMENTS_FILE}" ]]; then
  echo "错误：HUB_TORCH_REQUIREMENTS_FILE 指定的文件不存在。" >&2
  exit 2
fi

if [[ -n "${HUB_CONDA_BIN:-}" ]]; then
  CONDA_BIN="$(command -v -- "${HUB_CONDA_BIN}" || true)"
elif [[ -n "${CONDA_EXE:-}" && -f "${CONDA_EXE}" && -x "${CONDA_EXE}" ]]; then
  CONDA_BIN="${CONDA_EXE}"
else
  CONDA_BIN="$(command -v conda || true)"
fi
if [[ -z "${CONDA_BIN}" || ! -f "${CONDA_BIN}" || ! -x "${CONDA_BIN}" ]]; then
  echo "错误：未找到可执行的 conda。请设置 HUB_CONDA_BIN，或将 conda 放入 Hub 的 PATH。" >&2
  exit 2
fi

# A conda installation contains a base Python; system python3 is also suitable
# for reading JSON and does not need any third-party packages.
JSON_PYTHON="$(command -v python3 || true)"
if [[ -z "${JSON_PYTHON}" ]]; then
  JSON_PYTHON="$(dirname -- "$(dirname -- "${CONDA_BIN}")")/bin/python"
fi
if [[ ! -x "${JSON_PYTHON}" ]]; then
  echo "错误：无法找到读取 conda JSON 所需的 Python 3。" >&2
  exit 2
fi
SETUP_STATE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/datamark-setup.XXXXXX")"
"${CONDA_BIN}" info --json > "${SETUP_STATE_DIR}/info.json"
"${CONDA_BIN}" env list --json > "${SETUP_STATE_DIR}/envs.json"
ENV_PREFIX="$("${JSON_PYTHON}" - "${ENV_NAME}" "${SETUP_STATE_DIR}/info.json" "${SETUP_STATE_DIR}/envs.json" <<'PY'
import json
import os
import sys
from pathlib import Path


def fail(message):
    print('错误：' + message, file=sys.stderr)
    raise SystemExit(2)


def writable(path):
    existing = path
    while not existing.exists() and existing != existing.parent:
        existing = existing.parent
    return existing.is_dir() and os.access(existing, os.W_OK | os.X_OK)


try:
    name = sys.argv[1]
    info = json.loads(Path(sys.argv[2]).read_text())
    listed = json.loads(Path(sys.argv[3]).read_text())
    base = Path(info['root_prefix']).expanduser().resolve()
    env_dirs = [Path(p).expanduser().resolve() for p in info.get('envs_dirs', [])]
    if not env_dirs:
        env_dirs = [base / 'envs']
    matches = sorted({Path(p).expanduser().resolve() for p in listed.get('envs', [])
                      if Path(p).name == name}, key=str)
    if len(matches) > 1:
        fail('发现多个同名环境 ' + name + '；请使用唯一的 HUB_CONDA_ENV，避免写入错误环境。')
    if matches:
        prefix = matches[0]
        if prefix == base or prefix.parent not in env_dirs:
            fail('同名环境不属于所选 conda 的环境目录：' + str(prefix)
                 + '。请核对 HUB_CONDA_BIN 或使用唯一的环境名。')
        if not (prefix / 'conda-meta').is_dir():
            fail('conda 列出的环境不是有效环境目录：' + str(prefix))
        required = [prefix, prefix / 'bin']
        required += list((prefix / 'lib').glob('python*/site-packages'))
        if any(not writable(p) for p in required):
            fail('目标环境不可写：' + str(prefix)
                 + '。请使用有写权限的 conda；不会使用 pip --user 或修改其他环境。')
    else:
        choices = [directory / name for directory in env_dirs if writable(directory)]
        if not choices:
            fail('所选 conda 没有可写环境目录；请配置可写的 CONDA_ENVS_PATH 或 HUB_CONDA_BIN。')
        prefix = choices[0]
        if prefix.exists():
            fail('目标路径已存在但未被 conda 识别为该环境：' + str(prefix))
    print(prefix)
except (KeyError, TypeError, ValueError, OSError) as exc:
    fail('无法读取 conda 环境信息：' + str(exc))
PY
)"

echo ">>> conda: ${CONDA_BIN}"
echo ">>> 目标环境: ${ENV_NAME}（${ENV_PREFIX}）"
if [[ -d "${ENV_PREFIX}/conda-meta" ]]; then
  echo ">>> 环境已存在，跳过创建；按依赖清单补装，不主动升级已满足的依赖"
else
  echo ">>> 创建环境（Python ${PYTHON_VERSION} + pip）"
  "${CONDA_BIN}" create --prefix "${ENV_PREFIX}" "python=${PYTHON_VERSION}" pip -y
fi

# Resolve once, then use an explicit prefix for every command: a second conda
# installation with the same environment name cannot change the destination.
CONDA_RUN=("${CONDA_BIN}" run --no-capture-output -p "${ENV_PREFIX}")
if [[ -n "${HUB_TORCH_REQUIREMENTS_FILE:-}" ]]; then
  echo ">>> 安装显式指定的 torch 依赖清单"
  "${CONDA_RUN[@]}" python -I -m pip install --disable-pip-version-check --no-input -r "${HUB_TORCH_REQUIREMENTS_FILE}"
else
  echo ">>> 安装 torch==${TORCH_VERSION}（使用指定的 torch wheel 索引）"
  TORCH_INDEX_ARGS=(--index-url "${TORCH_INDEX_URL}")
  if [[ -n "${TORCH_EXTRA_INDEX_URL}" ]]; then
    TORCH_INDEX_ARGS+=(--extra-index-url "${TORCH_EXTRA_INDEX_URL}")
  fi
  "${CONDA_RUN[@]}" python -I -m pip install --disable-pip-version-check --no-input \
    "torch==${TORCH_VERSION}" "${TORCH_INDEX_ARGS[@]}"
fi
echo ">>> 安装 DataMark 部署依赖"
"${CONDA_RUN[@]}" python -I -m pip install --disable-pip-version-check --no-input -r "${REQUIREMENTS_FILE}"
echo ">>> 安装本地 DataMark 工具包"
"${CONDA_RUN[@]}" python -I -m pip install --disable-pip-version-check --no-input -e "${TOOLKIT_DIR}"

CHECK_ARGS=()
if [[ "${HUB_CHECK_CUDA:-0}" == 1 ]]; then
  CHECK_ARGS+=(--check-cuda)
fi
echo ">>> 自检：核心依赖、DataMark 与 pip check"
"${CONDA_RUN[@]}" python -I "${TOOLKIT_DIR}/scripts/check_environment.py" "${CHECK_ARGS[@]}"
echo ">>> 完成：${ENV_NAME} 已就绪；模型由运行时的 Hub 配置指定，安装阶段不下载模型。"
