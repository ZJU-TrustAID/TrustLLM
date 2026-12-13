# JailLLM 独立仓库迁移建议

本文件是待实施清单；当前不修改 JailLLM 代码。目标仓库、克隆目录和 `chapter.yaml.name` 统一为 `JailLLM`，`toolkit` 仍保留现有的 `jailbreak`。

1. 将 `src/textbook_toolkit/` 改为 `src/jailllm/`，同步 17 个实现文件、6 个测试文件中的 import，以及 `setup.cfg`、`chapter.yaml`、`setup.sh`、`environment.yml`、README、示例和脚本中的模块引用。以根目录 `pyproject.toml` 的 `[project]` 作为安装元数据，安装名和 import 名都用 `jailllm`。
2. conda 环境改名为 `jailllm`；统一 `chapter.yaml`、`setup.sh`、`environment.yml`、README 与 `website/README.md`。当前 `jailbreak-toolkit` 和 `textbook-toolkit` 两套旧名字都需清除。包内 `__version__`、`pyproject.toml`、章节清单统一版本；当前代码 0.2.0、清单 1.0.2 存在冲突。
3. 将 `website/` 的前端入口统一到 `web_demo/`，更新清单启动命令、资源路径与测试。每章自带 `scripts/one_click_update.py`，只更新本章 Git 仓库；修改服务端更新入口和 `update.js` 的仓库、版本及 CHANGELOG 地址。
4. 新增缺失的 `LICENSE`、`README.en.md`、`CHANGELOG.en.md`；核对 `THIRD_PARTY_NOTICES.md` 是否作为标准 `NOTICE`。修订 README 标题及“以后并入其他章节”的旧叙述。移除已入库的 `.codex-backup/`、`*.orig`；保留预设模式所需数据。
5. 模型和数据集使用 `TRUSTLLM_MODELS_ROOT`、`TRUSTLLM_DATASETS_ROOT`，默认在 hub 同级的共享目录，独立运行时默认本章目录；这两个目录不入库。完成后在全新克隆目录分别验证单独启动、更新及 hub 首次拉取启动。
