# MarkSec 独立仓库迁移建议

本文件是待实施清单；当前不修改 MarkSec 代码。仓库、目录、清单显示名用 `MarkSec`，内部 `toolkit` 保持 `marksec`。

1. 当前 Python 包名是 `src`，应迁移为 `marksec`。同步 53 个实现文件、8 个测试文件中的 import，13 处 `python -m src.…`、`pyproject.toml` 及清单命令。统一包内 `__version__`、`pyproject.toml` 和清单版本；当前 0.1.1 与 1.0.0 不一致，更新接口不能再从 hub 根 `versions.json` 取版本。
2. 明确前端 `web_demo/` 入口；评估 `webpage/` Next.js 站点是否属于章节交付物，若保留则写明构建和启动方式。章节自带一键更新脚本、API 与前端按钮，远端指向 MarkSec 仓库。
3. 修复 `src/evaluation/run_registry.py`、`reporter.py`、`util/db.py` 的当前目录依赖，以及 `text_quality_analyzer.py`、`train_proxy.py` 的 hub 根目录依赖。`src/model_paths.py` 的 `HF_MODELS_ROOT` 统一为 `TRUSTLLM_MODELS_ROOT`，数据集用 `TRUSTLLM_DATASETS_ROOT`。
4. 清理 `scripts/generate_demo_data.py`、站点日志路径与文档里的机器路径。`src/api/static/recorded/`、`content/` 的预设回放数据要保留，但其中路径字段需改为可移植值。`data/` 中 13 MB 基准数据是否为运行必需品，须据 `benchmark_matrix.py` 的引用决定保留或改为下载说明。
5. 补 README 简介、独立启动步骤和 `README.en.md`；核对 `SOURCE_STATUS.md`、`MINIMAL_REPRODUCTION.md`、`requirements.txt`、`MANIFEST.in` 的发布用途。验证独立启动、更新、预设回放及 hub 首次拉取启动。
