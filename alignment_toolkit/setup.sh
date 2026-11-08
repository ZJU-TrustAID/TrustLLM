#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_NAME="${HUB_CONDA_ENV:-${ALIGNMENT_ENV_NAME:-alignment-toolkit}}"
WITH_VERL=0
WITH_OPENRLHF=0

usage() {
    cat <<'EOF'
Usage: bash setup.sh [--all-backends] [--with-verl] [--with-openrlhf]

Creates the Conda environment or supplements dependencies in an existing one.
HUB_CONDA_ENV takes precedence over ALIGNMENT_ENV_NAME (default: alignment-toolkit).
The default environment includes PyTorch CUDA 12.4 and the Hugging Face/TRL
training stack. Optional backend flags install veRL or OpenRLHF as well.
EOF
}

while (($#)); do
    case "$1" in
        --all-backends) WITH_VERL=1; WITH_OPENRLHF=1 ;;
        --with-verl) WITH_VERL=1 ;;
        --with-openrlhf) WITH_OPENRLHF=1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
    shift
done

if ! command -v conda >/dev/null 2>&1; then
    echo "conda is required; install Miniconda or Anaconda first" >&2
    exit 1
fi

if ! command -v nvidia-smi >/dev/null 2>&1; then
    echo "warning: nvidia-smi was not found; install an NVIDIA driver before GPU training" >&2
fi

cd "$PROJECT_ROOT"
echo ">>> Target environment: $ENV_NAME"
# Capture first so a failed conda query cannot be mistaken for a missing env.
ENV_LIST="$(conda env list)"
if printf '%s\n' "$ENV_LIST" | awk 'NF && $1 !~ /^#/ {print $1}' | grep -Fx -- "$ENV_NAME" >/dev/null; then
    echo ">>> Environment exists; supplementing dependencies without pruning packages"
else
    echo ">>> Creating environment from environment.yml (Python 3.11, CUDA 12.4)"
    conda env create -n "$ENV_NAME" -f "$PROJECT_ROOT/environment.yml"
fi

PIP_EXTRAS="train,test"
if ((WITH_VERL)); then
    PIP_EXTRAS="$PIP_EXTRAS,verl"
fi
if ((WITH_OPENRLHF)); then
    PIP_EXTRAS="$PIP_EXTRAS,openrlhf"
fi

echo ">>> Installing Alignment Toolkit [$PIP_EXTRAS]"
conda run --no-capture-output -n "$ENV_NAME" \
    python -m pip install --no-input -e "$PROJECT_ROOT[$PIP_EXTRAS]"
echo ">>> Checking dependencies and training imports"
conda run --no-capture-output -n "$ENV_NAME" python -m pip check
conda run --no-capture-output -n "$ENV_NAME" \
    python -c "import alignment_toolkit, torch, transformers, datasets, accelerate, peft, bitsandbytes; from trl import SFTTrainer, DPOTrainer, RewardTrainer, PPOTrainer; print('PyTorch:', torch.__version__); print('Transformers:', transformers.__version__); print('CUDA available:', torch.cuda.is_available()); print('CUDA runtime:', torch.version.cuda)"

cat <<EOF

Environment ready: $ENV_NAME
Activate it with:
  conda activate $ENV_NAME
EOF
