#!/usr/bin/env bash
# Hub invokes this entry point from the chapter directory.
set -euo pipefail
CHAPTER_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec bash "${CHAPTER_DIR}/toolkit/scripts/setup_env.sh" "$@"
