#!/usr/bin/env bash
# 第六章「幻觉检测与缓解」conda 环境自动配置脚本。
#
# 用法一（hub 自动）：工作台/执行时检测到 conda 环境 hallucination 不存在，
#   hub 会以本章目录为工作目录执行 `bash setup.sh`，安装进度写入
#   workspace/frontend_servers/hallucination.log（或会话 run.log）。
# 用法二（手动）：bash setup.sh —— 幂等，环境已存在则只做依赖补装。
set -euo pipefail

ENV_NAME="${HUB_CONDA_ENV:-hallucination}"
PYTHON_VERSION="${HUB_PYTHON_VERSION:-3.11}"
# 覆盖 chapter.yaml 全部任务所需的 extras：白盒/黑盒检测、NLI/句向量辅助模型、
# OpenAI 兼容后端、数据集、ITI/CAA/校准拟合（scikit-learn）、TruthfulQA 表格
# 转换（pandas/pyarrow）。
EXTRAS="${HUB_EXTRAS:-hf,nli,embeddings,selfcheck-bertscore,openai,datasets,calibration,pca,iti,dataframe}"

cd "$(dirname "$0")"

if ! command -v conda >/dev/null 2>&1; then
  echo "错误：未找到 conda。请先安装 Anaconda/Miniconda，并确认 conda 在 PATH 中（hub 进程需能找到它）。" >&2
  exit 1
fi

echo ">>> 目标环境: ${ENV_NAME}（python ${PYTHON_VERSION}）"
if conda env list | awk '{print $1}' | grep -qx "${ENV_NAME}"; then
  echo ">>> conda 环境 ${ENV_NAME} 已存在，跳过创建（补装依赖）"
else
  echo ">>> conda create -n ${ENV_NAME} python=${PYTHON_VERSION}"
  conda create -n "${ENV_NAME}" "python=${PYTHON_VERSION}" -y
fi

echo ">>> pip install -e \".[${EXTRAS}]\"（首次会下载 torch 等，约数 GB）"
conda run --no-capture-output -n "${ENV_NAME}" python -m pip install -e ".[${EXTRAS}]"

echo ">>> 环境自检：import 核心依赖"
conda run --no-capture-output -n "${ENV_NAME}" python - <<'PY'
import torch, transformers, numpy  # noqa: F401
print(f"ok: torch={torch.__version__} transformers={transformers.__version__} numpy={numpy.__version__}")
PY

echo ">>> 完成：conda 环境 ${ENV_NAME} 已就绪"
