# 《可信大模型》配套工具包（集成版）

本仓库是《可信大模型》教材的配套工具包集合：**除第一章外，每章一个独立工具包目录**，由 `hub/` 提供统一入口（公共参数 → 章节专业前端 → 一键生成 YAML → 执行真实后端）。

| 章节 | 标题 | 工具包目录 | 状态 |
| --- | --- | --- | --- |
| 第二章 | 数据版权保护（工具包：数据集水印） | [data-watermark-toolkit/](data-watermark-toolkit/) | ✅ 已接入 hub |
| 第三章 | 越狱攻击 | [Jailbreak-tookit/](Jailbreak-tookit/) | ✅ 已接入 hub |
| 第四章 | 安全对齐 | [alignment_toolkit/](alignment_toolkit/) | ✅ 已接入 hub |
| 5-1 | 机器遗忘 | [unlearning_toolkit/](unlearning_toolkit/) | ✅ 已接入 hub（TOFU / MUSE 遗忘训练） |
| 5-2 | 安全护栏 | [guardrail_toolkit/](guardrail_toolkit/) | ✅ 已接入 hub |
| 第六章 | 幻觉检测与缓解 | [hallucination/](hallucination/) | ✅ 已接入 hub |
| 第七章 | 生成内容溯源（工具包：文本水印） | [MarkSec/](MarkSec/) | ✅ 已接入 hub |

各章工具包也都可以**独立使用**（各自 README 附完整安装、CLI、Python 接口与 Web 前端说明）。

## 快速开始（集成前端）

```bash
# 1) hub 环境（仅 fastapi/uvicorn/pyyaml，无 GPU 依赖）
cd hub && conda create -n hub python=3.11 -y && conda activate hub
python -m pip install -e '.[dev]' && cd ..

# 2) 各章环境（按需，见各章 README）
#    conda create -n jailbreak-toolkit python=3.11 && pip install -e 'Jailbreak-tookit[optimization,evolution,dev]'
#    conda create -n hallucination python=3.11 && pip install -e hallucination
#    conda create -n guardrail python=3.11 && pip install -e guardrail_toolkit 'vllm==0.26.0' 'transformers==5.5.4'
#    bash unlearning_toolkit/setup.sh

# 3) 启动
python hub/start.py            # http://127.0.0.1:8680
# 远程访问只需转发这一个端口：ssh -L 8680:127.0.0.1:8680 用户名@服务器
```

**内网直接访问**（不走 SSH 转发）：hub 默认只监听 `127.0.0.1`，想让局域网通过服务器 IP（如 `http://10.214.151.19:8680`）访问，在 `hub/` 下新建 `hub.config.local.json` 把 host 改为 `0.0.0.0` 并重启 hub 即可：

```json
{ "host": "0.0.0.0", "port": 8680, "conda_bin": "conda", "workspace_dir": "workspace", "chapter_dirs": ["."], "max_concurrent_runs": 1 }
```

注意该文件会**整体覆盖**默认配置（而非逐字段合并），只绑单网卡可把 host 写成具体内网 IP；仅建议在可信内网开放。

模型可以是**本地绝对路径**（不需要固定目录）、HuggingFace 仓库名（执行时自动下载）或 OpenAI 兼容 API。完整流程、接入新章节、目录结构与设计说明见 [hub/README.md](hub/README.md)。

## 本地模型放哪

不需要固定路径。总览页选「本地路径」后填写任意绝对路径即可，例如 `/data2/models/Qwen2.5-7B-Instruct`；hub 会校验模型目录完整性。若希望统一管理，可放 `models/`（已加入忽略列表），但纯属约定而非要求。

## 版本与更新

每个组件有**独立的版本号、独立更新**：hub 显示在页面右上角，各章前端显示在右下角，首发均为 v1.0.0，之后只动发生变化的部分。仓库根的 [`versions.json`](versions.json) 记录各组件当前发布版本；各组件目录内有各自的 `CHANGELOG.md`。

前端页面会静默检查最新版本，优先访问官网版本代理 `https://trustllm.trustaid.net/api/toolkit/versions/?c=<组件>&i=<匿名安装ID>&v=<本地版本>`（官网服务器代拉仓库根 `versions.json`，并按组件与检查时的本地版本统计版本号被拉取的次数，报表可看各组件版本分布与新版发布后的更新转化，可在官网分析面板查看），官网不可达时自动回退 `raw.githubusercontent.com`，再退 jsdelivr 镜像；CHANGELOG 与 Releases 链接始终直连 GitHub。部署机器不需要外网，只要浏览者能上网即可。发现新版本时对应角标高亮提醒：点开可查看该组件的更新日志，点「一键更新」由本地后端在干净、`main`、官方 origin 的源码仓库中执行 `git fetch` + `git merge --ff-only`，成功后自动重启并上报匿名安装 ID；也可跳转 GitHub Releases 或忽略该版本（之后仅当出现更新的版本才会再次提醒）。二进制安装、非源码部署或本地有未提交修改时不会执行更新，会给出明确提示。开发调试时可设置 `TRUSTLLM_UPDATE_NO_RESTART=1` 禁止更新后自动重启；上报地址可用 `TRUSTLLM_UPDATE_REPORT_URL` 覆盖。

**发布新版本（维护者）**——在**一次提交**内完成以下改动，然后打 tag `<组件>-vX.Y.Z`（如 `hallucination-v1.0.1`）：

1. 改该组件的版本常量并保持同步：
   - hub：`hub/src/trustllm_hub/_version.py` + `hub/pyproject.toml`
   - hallucination：`hallucination/pyproject.toml` + `hallucination/src/hallucination/_version.py` + `web_demo/server.py` 的 `DEMO_VERSION`
   - jailbreak（教学前端）：`Jailbreak-tookit/website/server.py` 的 `WEBSITE_VERSION`
   - alignment：`alignment_toolkit/pyproject.toml` + `src/alignment_toolkit/__init__.py`
   - unlearning：`unlearning_toolkit/pyproject.toml`
   - guardrail：`guardrail_toolkit/pyproject.toml` + `src/guardrail_toolkit/__init__.py`
2. 在该组件目录的 `CHANGELOG.md` 增加版本条目；
3. 该组件 `chapter.yaml` 的 `version:` 字段与根 `versions.json` 对应键同步为同一版本号。

## 仓库结构

```text
hub/                     集成前端 + 调度器（本层新增内容都在这里）
data-watermark-toolkit/  第二章工具包「数据集水印」（DataMark：5 类训练时水印真实嵌入/微调/检测）
Jailbreak-tookit/        第三章工具包（越狱攻击：11 种方法实验台 + 教学前端）
alignment_toolkit/       第四章工具包「安全对齐」（SFT/DPO/RLHF 多阶段对齐实验 + 安全评估）
unlearning_toolkit/      5-1「机器遗忘」（TOFU / MUSE 遗忘训练训练，CLI 支持评估）
hallucination/           第六章工具包「幻觉检测与缓解」（检测 + 缓解；含 web_demo 教学前端）
guardrail_toolkit/       5-2「安全护栏」（XGuard 输入/输出护栏 + Qwen 生成）
MarkSec/                 第七章工具包「文本水印」（KGW/Unigram 水印 + LLMP 攻击 + 检测）
workspace/               hub 运行产物（YAML / 日志 / 结果，不入库）
models/                  可选的本地模型存放目录（不入库）
```
