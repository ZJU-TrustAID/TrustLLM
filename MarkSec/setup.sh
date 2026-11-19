#!/usr/bin/env bash
# Hub executes this script only when the MarkSec conda environment is missing.
set -euo pipefail

ENV_NAME="${HUB_CONDA_ENV:-marksec}"
PYTHON_VERSION="${HUB_PYTHON_VERSION:-3.11}"
EXTRAS="${HUB_EXTRAS:-api}"

cd "$(dirname "$0")"

if ! command -v conda >/dev/null 2>&1; then
  echo "错误：未找到 conda。请先安装 Anaconda/Miniconda，并将 conda 加入 hub 进程的 PATH。" >&2
  exit 1
fi

echo ">>> 目标环境: ${ENV_NAME} (Python ${PYTHON_VERSION})"
if conda env list | awk '{print $1}' | grep -qx "${ENV_NAME}"; then
  echo ">>> 环境已存在，补装 MarkSec 依赖"
else
  conda create -n "${ENV_NAME}" "python=${PYTHON_VERSION}" -y
fi

conda run --no-capture-output -n "${ENV_NAME}" python -m pip install -e ".[${EXTRAS}]"
conda run --no-capture-output -n "${ENV_NAME}" python - <<'PY'
import fastapi
import torch
import transformers
from src.api.app import create_app

print(f"ok: torch={torch.__version__} transformers={transformers.__version__} fastapi={fastapi.__version__}")
print(f"ok: api={create_app().title}")
PY

echo ">>> MarkSec 环境 ${ENV_NAME} 已就绪"
