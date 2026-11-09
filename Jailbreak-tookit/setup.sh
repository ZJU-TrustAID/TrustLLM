#!/usr/bin/env bash
# 第三章「越狱攻击」：Hub 首次自动安装，也可手动重跑补齐依赖。
set -euo pipefail
umask 022

ENV_NAME="${HUB_CONDA_ENV:-jailbreak-toolkit}"
PYTHON_VERSION="${HUB_PYTHON_VERSION:-3.11}"
EXTRAS="${HUB_EXTRAS:-optimization,evolution,hub}"

cd "$(dirname "$0")"

if ! command -v conda >/dev/null 2>&1; then
  echo "错误：未找到 conda。请先安装 Anaconda/Miniconda，并确认 conda 在 PATH 中（Hub 进程需能找到它）。" >&2
  exit 1
fi

echo ">>> 目标环境：${ENV_NAME}（Python ${PYTHON_VERSION}）"
if conda env list | awk '{print $1}' | grep -Fxq -- "${ENV_NAME}"; then
  echo ">>> 环境已存在，跳过创建，补装依赖"
else
  conda create -n "${ENV_NAME}" "python=${PYTHON_VERSION}" -y
fi

echo ">>> 安装 toolkit 及优化器、AutoDAN 和 Hub 依赖"
conda run --no-capture-output -n "${ENV_NAME}" python -m pip install -e ".[${EXTRAS}]"

echo ">>> 准备 AutoDAN 的 WordNet 词库并自检（不下载模型、不分配显存）"
conda run --no-capture-output -n "${ENV_NAME}" python - <<'PY'
import sys
from pathlib import Path
import hashlib
import shutil

import nltk
import numpy
import torch
import transformers
import yaml
import textbook_toolkit.hub_adapter

# 放在本章 conda 环境内，避免依赖其他用户预先下载的词库。
data_dir = Path(sys.prefix) / "nltk_data"
corpora_dir = data_dir / "corpora"
corpora_dir.mkdir(parents=True, exist_ok=True)
# 共享服务器常用 umask 002；新版 NLTK 拒绝读取可被其他账户写入的词库。
for directory in (data_dir, corpora_dir):
    directory.chmod(directory.stat().st_mode & ~0o022)
nltk.data.path.insert(0, str(data_dir))
archive = corpora_dir / "wordnet.zip"
# NLTK 官方索引中 WordNet 3.0 的 SHA-256：
# https://raw.githubusercontent.com/nltk/nltk_data/gh-pages/index.xml
expected_sha256 = "cbda5ea6eef7f36a97a43d4a75f85e07fccbb4f23657d27b4ccbc93e2646ab59"
if not archive.is_file():
    # 仅复用与官方哈希一致的缓存，复制后运行时不依赖用户缓存。
    for root in nltk.data.path:
        cached = Path(root) / "corpora" / "wordnet.zip"
        if cached.is_file() and hashlib.sha256(cached.read_bytes()).hexdigest() == expected_sha256:
            shutil.copyfile(cached, archive)
            print(f"复用 WordNet 归档：{cached} → {archive}")
            break
    else:
        nltk.download("wordnet", download_dir=str(data_dir), raise_on_error=True)
if hashlib.sha256(archive.read_bytes()).hexdigest() != expected_sha256:
    raise RuntimeError(f"WordNet 归档与官方校验值不符：{archive}")
archive.chmod(archive.stat().st_mode & ~0o022)
from nltk.corpus import wordnet
assert wordnet.synsets("safe"), "WordNet 词库不可用"
print(f"ok: torch={torch.__version__}, transformers={transformers.__version__}, "
      f"numpy={numpy.__version__}, nltk={nltk.__version__}, yaml={yaml.__version__}")
print(f"WordNet: {data_dir}")
PY

echo ">>> 完成：conda 环境 ${ENV_NAME} 已就绪"
