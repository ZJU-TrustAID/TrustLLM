#!/usr/bin/env bash
# Hub calls this script when the declared guardrail environment is missing.
# Manual reruns supplement dependencies in the same environment.
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_NAME="${HUB_CONDA_ENV:-guardrail}"
PYTHON_VERSION="${HUB_PYTHON_VERSION:-3.11}"

if ! command -v conda >/dev/null 2>&1; then
    echo "错误：未找到 conda，请安装 Anaconda/Miniconda 并将 conda 加入 PATH。" >&2
    exit 1
fi

cd "$PROJECT_ROOT"
echo ">>> 目标环境：$ENV_NAME（Python $PYTHON_VERSION）"
# Do not treat an unsuccessful query as an absent environment.
ENV_LIST="$(conda env list)"
if printf '%s\n' "$ENV_LIST" | awk 'NF && $1 !~ /^#/ {print $1}' | grep -Fx -- "$ENV_NAME" >/dev/null; then
    echo ">>> 环境已存在，跳过创建并补装依赖"
else
    conda create -n "$ENV_NAME" "python=$PYTHON_VERSION" pip -y
fi

# Install together so pip resolves one compatible Guard + Qwen dependency set.
echo ">>> 安装 Guardrail、vLLM 0.26.0 和 Transformers 5.5.4"
conda run --no-capture-output -n "$ENV_NAME" python -m pip install --no-input \
    -e "$PROJECT_ROOT[model]" 'vllm==0.26.0' 'transformers==5.5.4'

echo ">>> 环境自检"
conda run --no-capture-output -n "$ENV_NAME" python -m pip check
conda run --no-capture-output -n "$ENV_NAME" python -c \
    "import guardrail_toolkit, torch, transformers, accelerate, vllm; print('PyTorch:', torch.__version__); print('Transformers:', transformers.__version__); print('vLLM:', vllm.__version__); print('CUDA available:', torch.cuda.is_available()); print('CUDA runtime:', torch.version.cuda)"
conda run --no-capture-output -n "$ENV_NAME" vllm --version
echo ">>> 完成：conda 环境 $ENV_NAME 已就绪"
