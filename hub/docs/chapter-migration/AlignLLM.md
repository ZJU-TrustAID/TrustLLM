# AlignLLM 独立仓库迁移建议

本文件是待实施清单；当前不修改 AlignLLM 代码。仓库、目录及 `chapter.yaml.name` 用 `AlignLLM`，内部 `toolkit` 保持 `alignment`。

1. conda 环境 `alignment-toolkit` 改为 `alignllm`，覆盖清单、`setup.sh`（含 `ALIGNMENT_ENV_NAME`）、`environment.yml`、`pyproject.toml`、README、`hub_adapter.py`、文档及 `docs/static/` 的界面文案。包内 `__version__`、安装元数据与清单版本保持一致。
2. 统一前端入口到 `web_demo/`：当前清单运行 `docs/server.py`，README 又写 `web_demo/server.py`，应选定一个真实服务入口并调整静态资源与测试。章节服务自带独立更新脚本，`update.js` 不再指向总仓的 `versions.json` 和根目录脚本。
3. `src/alignment_toolkit/config.py`、`evaluation.py`、`aligner.py`、`hub_adapter.py` 中依赖 `Path.cwd()` 的路径按文件位置或显式工作目录解析。修复 `docs/training-options.md`、`data-formats.md`、`implementation-and-history.md` 和 `docs/methods/` 中指向 hub 根目录的链接。
4. 新增缺失的 `LICENSE`、`NOTICE`、`CHANGELOG.en.md`。模型与数据集路径用统一的两个 `TRUSTLLM_*_ROOT` 环境变量；共享目录不入库，预设数据保留。
5. `alignment_toolkit` 改包名为 `alignllm` 涉及 7 个实现文件和 9 个测试文件，属于可选的单独兼容性决策；本次先保留原 import 名并在发布说明中说明。验证独立启动、更新及 hub 首次拉取启动。
