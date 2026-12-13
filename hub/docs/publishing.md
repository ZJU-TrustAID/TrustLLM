# 独立仓库发布结构

当前 `/data3/trustllm` 仍是旧总仓的工作目录，含其他章节的代码、已跟踪的数据文件和旧 Git 历史。根 README 已改为 Hub 介绍，忽略规则已排除下载目录。但忽略规则不会移除已经跟踪的文件：发布前需单独移除章节和数据的 Git 跟踪。普通删除提交仅清理最新文件树；若还需减少历史下载体积，再单独规划历史清理。此轮不改写历史、不删除章节本地文件。

hub 独立仓库克隆后的最低运行结构：

```text
TrustLLM/
├── .gitignore                   # 使用 hub/docs/hub-repo.gitignore 的内容
├── README.md                    # 使用 hub/docs/hub-repo-README.md 的内容
├── versions.json                # 使用 hub/docs/hub-repo-versions.json 的内容
├── scripts/one_click_update.py  # hub 自身更新
└── hub/
    ├── start.py
    ├── hub.config.json
    ├── catalog/                 # 六章的 chapter.yaml 和 chapter.en.yaml
    ├── pyproject.toml
    ├── src/
    ├── tests/
    └── docs/
```

HalluLLM 独立仓库以当前 `HalluLLM/` 的内容作为新仓库根目录，保留 `web_demo/`、预设模式内容包、`chapter.yaml`、`setup.sh` 和本章 `scripts/one_click_update.py`。不要带入总仓 `.git` 历史、`models/`、`datasets/`、`runs/`、机器生成报告或本地测试缓存。发布前核对 README 中的克隆地址与 `hub/hub.config.json` 的 `chapter_sources.hallullm.url`，并确保远端 `main` 分支的清单 `toolkit: hallullm`。

首次启动顺序：用户克隆 hub 仓库并安装 hub 依赖，运行 `python hub/start.py`；hub 从本地 catalog 显示 HalluLLM；点击启动时克隆到与 `hub/` 同级的 `HalluLLM/`；校验真实清单后执行 `setup.sh` 创建 `hallullm` 环境；最后启动 `web_demo/server.py` 并代理前端。再次启动只使用已有目录；用户在本章前端点击一键更新时，只对 HalluLLM 仓库执行 `git fetch` 和快进合并。

当前已配置 HalluLLM、JailLLM、AlignLLM、UnlearnLLM、GuardLLM、MarkSec。catalog 来源于本地章节清单，私有远端内容需在认证后进一步核对。DataMark 发布后，再在 `hub.config.json` 的 `chapter_sources` 添加仓库地址并将对应 `chapter.yaml` 和 `chapter.en.yaml` 放进 `hub/catalog/<toolkit>/`。仅本地存在清单的章节仍可被 hub 扫描，用于开发迁移中的章节。

## 暂不发布的根目录文档

`ENV_CARD.md`、`ENGLISH_VERSION.md`、`HUB_CHAPTER_LIFECYCLE.md`、`MODEL_LIFECYCLE.md`、`MODEL_SNAPSHOT.md`、`IDLE_RELEASE.md` 保留在本机，不加入 Hub 发布文件。它们不是 Hub 运行依赖。
