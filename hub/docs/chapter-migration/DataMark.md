# DataMark 独立仓库迁移建议

本文件是待实施清单；当前不修改 DataMark 代码。DataMark 是**第 2 章“数据集水印”**，仓库、目录及清单显示名用 `DataMark`，内部 `toolkit` 保持 `datamark`。

1. 以 `toolkit/README.md` 为底稿建立根目录 README，改正 `README_DEPLOY.md` 的“第三章”“章节 3.3”。把 `toolkit/pyproject.toml` 移到仓库根目录，整理包和测试布局；后端目前把 `serve/` 当包，测试分别在 `toolkit/tests/`、`serve/tests/`。
2. 前端入口统一到 `web_demo/`，调整当前 `serve/` 的启动命令和静态资源。服务端更新入口 `toolkit/scripts/update_server.py`、前端 `serve/static/update.js` 改为本章仓库的独立更新脚本和版本地址。包内 `__version__`、安装元数据与清单版本统一；目前 0.1.0 与 1.0.0 不一致。
3. `toolkit/datamark/config.py` 中依赖当前目录的路径改为代码位置或显式配置。`model_paths.py` 的 `DATAMARK_MODELS_DIR` 统一为 `TRUSTLLM_MODELS_ROOT`，数据集用 `TRUSTLLM_DATASETS_ROOT`。清理 `toolkit/configs/real_qwen*.json`、`recompute_radioactive.py`、`serve/static/index.html`、审计文档及演示数据中的机器路径。
4. `toolkit/work/toolkit_runs/` 虽已被忽略，但 24 个文件仍在 Git 跟踪中；发布前从索引移除，连同 `toolkit/work/fugu.key`、`ENVIRONMENT.md`、`SHA256SUMS`、`VERSION.txt`、`README_DEPLOY.md` 逐项审查。预设模式数据保留，外部共享模型和数据集不入库。
5. 补根目录 `NOTICE`、`README.en.md`、`CHANGELOG.en.md`。验证第 2 章编号、预设回放、独立启动和更新，以及 hub 首次拉取启动。
