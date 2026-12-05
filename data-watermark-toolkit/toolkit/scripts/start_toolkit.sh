#!/bin/bash
# Standalone and Hub use the same bilingual workbench.
set -euo pipefail
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
export HF_HOME="${HF_HOME:-$project_dir/toolkit/work/hf_cache}"
export HF_HUB_OFFLINE="${HF_HUB_OFFLINE:-1}" TRANSFORMERS_OFFLINE="${TRANSFORMERS_OFFLINE:-1}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-8}" MKL_NUM_THREADS="${MKL_NUM_THREADS:-8}"

if [[ -n "${TOOLKIT_PYTHON:-}" && ! -v DATAMARK_PYTHON ]]; then
    export DATAMARK_PYTHON=""
fi
exec "${TOOLKIT_PYTHON:-python3}" -u "$project_dir/serve/server.py" \
    --port "${PORT:-8765}" --next-available-port "$@"
