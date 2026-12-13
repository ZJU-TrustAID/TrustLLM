# UnlearnLLM 独立仓库迁移建议

本文件是待实施清单；当前不修改 UnlearnLLM 代码。仓库、目录和清单显示名用 `UnlearnLLM`，内部 `toolkit` 保持 `unlearning`。

1. conda 环境 `unlearning-toolkit` 改为 `unlearnllm`，同步清单、`setup.sh`、`pyproject.toml`、README、`web_demo/README.md`、包内文案和 `docs/`。以包内 `__version__` 作为版本来源。
2. 将独立运行的前端入口规范到 `web_demo/`，梳理现有包内 `online_static/`、`docs_static/` 的服务与资源映射。当前未接入一键更新，应补本章 `scripts/one_click_update.py`、服务端 API 和前端入口；只更新本章仓库。
3. `unlearning_toolkit/config.py`、`unlearner.py` 的相对路径不要依赖进程当前目录。清理 `examples/smoke_npo.yaml`、`online_static/app.js`、`lang/shared.js`、`tests/test_evaluation.py` 中的机器路径，并修复 `docs/methods/`、`docs/benchmarks/`、`docs/usage.md` 等指向 hub 根目录的链接。
4. 新增 `LICENSE`、`NOTICE`。现有 `data/evaluation/` 是本地数据且已忽略，继续排除；保留可公开的预设模式数据。模型与数据集使用统一的 `TRUSTLLM_*_ROOT` 环境变量。
5. `unlearning_toolkit` 改包名为 `unlearnllm` 涉及 11 个实现文件、23 个测试文件，先作为可选建议，不在迁移时顺手修改。验证独立启动、更新及 hub 首次拉取启动。
