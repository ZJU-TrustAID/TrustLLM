# GuardLLM 独立仓库迁移建议

本文件是待实施清单；当前不修改 GuardLLM 代码。仓库、目录及清单显示名用 `GuardLLM`，内部 `toolkit` 保持 `guardrail`。

1. conda 环境 `guardrail` 改为 `guardllm`，同步 `chapter.yaml`、`setup.sh`、README、文档，以及 `static/lang/`、`messages/`、`static/environment.js` 中的提示文字。统一包内、安装元数据及清单版本。
2. 以 `web_demo/` 作为明确的独立前端入口，梳理目前 `src/guardrail_toolkit/static/`、`web_demo/` 和 `start.py` 的职责；更新清单启动命令。更新功能改为本章 `scripts/one_click_update.py`，服务端和 `update.js` 指向本章仓库。
3. `src/guardrail_toolkit/launcher.py` 中依赖当前目录的路径改为基于代码位置或显式输出目录。`model_paths.py` 的 `GUARDRAIL_CONFIG_ROOT` 与数据集路径统一到 `TRUSTLLM_MODELS_ROOT`、`TRUSTLLM_DATASETS_ROOT`。修复 `docs/deployment-and-implementation.md` 的 hub 根目录链接。
4. 新增 `LICENSE`、`NOTICE`。共享模型和数据集不入库；预设模式数据继续保留。`guardrail_toolkit` 改包名为 `guardllm` 涉及 8 个实现文件、20 个测试文件，先只作为可选建议。
5. 验证独立启动、更新、模型路径及 hub 首次拉取启动。
