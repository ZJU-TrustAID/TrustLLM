# 可信大模型交互式教学平台（TrustLLM Demo Hub）· 集成前端

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-167E82)](LICENSE)

> Hub 支持按需安装第 2 至 7 章的七个工具包。教材与快速入门见[仓库首页](../README.md)，发布范围见[发布结构](docs/publishing.md)。

《可信大模型》教材各章工具包的**统一入口**：一处设置公共参数（模型、设备、随机种子），选择章节进入各自的专业前端做交互式教学实验。定位类似 llama-factory 的 LlamaBoard：hub 负责环境配置、章节服务的启停与同源反代，各章 toolkit 保持独立可用。hub 后端仍保留统一 YAML / 一次性执行接口（`POST /api/yaml`、`POST /api/runs`，可直接 CLI 复跑），但教学演示以各章前端为主，界面上不再提供这两个入口。

```text
用户请求（总览页设置公共参数）
    → 选择章节 → 章节工作台（iframe 嵌各章自带前端；hub 拉起 / 停止 / 重置该章服务）
    → 在章节前端里做交互实验（方法、参数、环境卡都在各章自己的界面里）
    （可复现：统一 YAML / 一次性执行接口仍可用，见第 5 节）
```

## 1. 章节工具包

| 教材章节 | 工具包 | 主要功能 |
| --- | --- | --- |
| 第 2 章：数据集水印 | [DataMark](https://github.com/ZJU-TrustAID/DataMark) | 水印嵌入、模型微调与检测 |
| 第 3 章：越狱攻击 | [JailLLM](https://github.com/ZJU-TrustAID/JailLLM) | 11 种越狱方法，涵盖人工设计、模型生成与优化驱动攻击，对比攻击前后的回答 |
| 第 4 章：安全对齐 | [AlignLLM](https://github.com/ZJU-TrustAID/AlignLLM) | SFT、DPO 和 SFT → 奖励模型 → PPO 的 RLHF 训练 |
| 第 5 章：机器遗忘 | [UnlearnLLM](https://github.com/ZJU-TrustAID/UnlearnLLM) | 组合遗忘与保留目标、执行训练，通过 CLI/Python 独立开展 TOFU、MUSE 评估 |
| 第 5 章：安全护栏 | [GuardLLM](https://github.com/ZJU-TrustAID/GuardLLM) | 输入审计、输出审计与动态审计，展示判定、类别分数和解释 |
| 第 6 章：幻觉检测与缓解 | [HalluLLM](https://github.com/ZJU-TrustAID/HalluLLM) | 白盒、黑盒和证据验证检测，以及 DoLa、CAD、ITI、CoVe 等缓解方法 |
| 第 7 章：文本水印 | [MarkSec](https://github.com/ZJU-TrustAID/MarkSec) | 文本水印生成、擦除攻击与检测，比较方法效果和可视化结果 |

支持预设回放的章节可以先浏览内置案例，再配置真实模型。AlignLLM 和 UnlearnLLM 提供真实训练工作台，没有预设训练回放。

## 2. 安装与启动

hub 本体依赖 `fastapi`、`uvicorn`、`pyyaml`、`httpx`（不需要 torch / GPU）。各章 toolkit 使用独立的 conda 环境（环境隔离是设计使然：guardrail 钉死 transformers 5.x + vllm，与第六章白盒栈互不兼容）——**环境缺失时 hub 会自动执行该章的 `setup.sh` 安装**（见第 7.1 节），因此通常无需手动预装各章环境。

```bash
cd hub
conda create -n hub python=3.11 -y
conda activate hub
python -m pip install -e '.[dev]'

cd ..
python hub/start.py          # http://127.0.0.1:8680
# 首次启动 HalluLLM 时，hub 先克隆独立仓库，再自动 bash HalluLLM/setup.sh
# （安装进度显示在前端状态栏 / 日志；也可手动执行：bash HalluLLM/setup.sh）
```

远程访问只需转发 hub 一个端口：`ssh -L 8680:127.0.0.1:8680 用户名@服务器`。

端口与扫描目录等可在 `hub/hub.config.local.json` 覆盖；关键字段：`port`、`conda_bin`、`workspace_dir`、`frontend_ports`、`max_concurrent_runs`、`chapter_sources`。`chapter_sources` 指定独立仓库地址、分支和克隆目录；hub 的 `catalog/<toolkit>/chapter.yaml` 是首次拉取前显示章节卡片用的元数据。章节仓库直接克隆到 TrustLLM 根目录，与 hub 同级，每章保留独立 Git 工作区。workspace 仅存放运行时数据，里面的章节副本不会被加载。克隆后的真实清单优先于 catalog。私有仓库需先配置运行 Hub 用户的 Git 读取凭据；本地已有章节目录可直接复用。

模型和数据集目录不入库，默认位于 hub 仓库根目录的 `models/`、`datasets/`。`TRUSTLLM_MODELS_ROOT` 与 `TRUSTLLM_DATASETS_ROOT` 可分别覆盖路径；章节进程继承这两个环境变量。

### 2.1 复用已有资源与修改端口

默认使用根目录的 `models/`、`datasets/`，日志和任务结果保存到 `workspace/`。可在启动前指定共享资源位置：

```bash
conda activate hub
export TRUSTLLM_MODELS_ROOT="$PWD/models"
export TRUSTLLM_DATASETS_ROOT="$PWD/datasets"
mkdir -p "$TRUSTLLM_MODELS_ROOT" "$TRUSTLLM_DATASETS_ROOT"
python hub/start.py
```

将变量值换成已有资源的绝对目录即可复用。Hub 将这两个变量传给章节进程；各章具体数据格式、额外缓存和模型要求见其 README。按章节支持情况选择本地模型、Hugging Face ID 或 API，API 凭据按章节要求设置为环境变量。

临时修改监听地址或端口：

```bash
python hub/start.py --host 127.0.0.1 --port 8683
```

长期配置写入不入库的 `hub/hub.config.local.json`。下面命令适用于尚未创建该文件的情况；已有配置请编辑原文件并保留其他配置项。

```bash
cat > hub/hub.config.local.json <<'JSON'
{
  "host": "127.0.0.1",
  "port": 8683,
  "conda_bin": "conda"
}
JSON
python hub/start.py
```

`conda_bin` 可改为 Conda 可执行文件的绝对路径。本机配置覆盖同名顶层配置项；覆盖 `chapter_sources` 时需提供完整的章节映射。

## 3. 更新 Hub 与章节工具包

Hub 和各章是独立 Git 仓库。更新 Hub 不会自动更新各章。各章的一键更新仅更新本章代码。

Hub 和 HalluLLM 的一键更新会在拉取新代码后，使用当前服务的 Python 环境自动补装依赖，成功后才重启。没有代码更新且没有待重试的安装时，不重复安装。安装失败会返回错误并保留日志（仓库 Git 目录中的 `trustllm-update-dependencies.log`）。再次点击更新可重试，即使代码已拉取完成。单次依赖安装最多等待 30 分钟。安装失败不会自动回滚代码或已经变更的依赖。

```bash
# 在 TrustLLM 根目录执行
conda activate hub
git pull --ff-only origin main
python -m pip install -e ./hub

# 更新已安装的 HalluLLM，其他章节依其说明安装依赖
git -C HalluLLM pull --ff-only origin main
bash HalluLLM/setup.sh
```

更新后重启相关服务。更多细节见[工具包下载与更新流程](docs/toolkit-lifecycle.md)。

## 4. 三种模型来源（本地模型不需要固定路径）

总览页「模型与运行环境」中的模型，三种来源任选：

| 来源 | 填写 | 说明 |
| --- | --- | --- |
| 本地路径 | 任意**绝对路径**，如 `/data2/models/Qwen2.5-7B-Instruct`（支持 `~/` 与仓库相对路径） | hub 校验目录与 `config.json`/`tokenizer_config.json`，不移动、不复制权重 |
| HuggingFace | 仓库 ID，如 `Qwen/Qwen2.5-7B-Instruct` | hub 在启动章节服务与一键运行前先查共享模型目录：`models/<org>/<name>`（兼容平铺的 `models/<name>`）已是完整副本，就把**本地路径**传给章节；否则交给章节在首次真实运行时下载到 `models/<org>/<name>`。hub 自身不下载权重 |
| OpenAI 兼容 API | base_url + API Key 环境变量名 + 模型名 | 仅对支持 API 的章节/方法生效（第六章检测的 OpenAI 后端、CoVe）；第四五章需本地权重 |

角色化章节（第五章的 guard / target）在**该章前端内置的「模型与运行环境」卡片**里单独填写（嵌入 hub 时自动复制总览页的公共参数，修改后回传）。模型目录必须完整（`config.json` + `tokenizer_config.json`）；XGuard 系护栏模型还会额外校验 `id2risk` 标签映射。

## 5. 使用流程

1. **总览页**：选模型来源并填写路径 → 「校验模型」→ 选设备 / dtype / seed。
2. **章节卡片 / 左侧目录** → 进入工作台，主区就是该章自带前端（iframe）。工具栏三个按钮：
   - **启动**：hub 在该章自己的 conda 环境里拉起前端服务，就绪后嵌入展示。清单声明 `frontend.autostart: true` 的轻量章节进入即自动启动。同一章的启动请求在服务端排队：自动启动和手动点击撞在一起时，只会真正启动一次。
   - **停止**：停掉该章前端服务并清空工作区（章内未保存的对话、表单随之丢失；服务端磁盘上的记录保留）。只能停止 hub 自己拉起的服务，所以按钮在 hub 没有认领该服务时是灰的。
   - **重置**：服务不动，只把该章前端重新加载一遍——等同于对该章做一次浏览器刷新，其它章节不受影响。
3. **切换章节不丢状态**：hub 是一个不跳转的常驻页面，切到别的章节只是把当前章节的 iframe 隐藏；切回时对话、表单、进行中的请求原样保留。整页刷新（F5）或切换中英文会让所有章节回到初始状态（章节服务进程不受影响）。停止会销毁当前章节 iframe，重置仅重新加载该 iframe。

可复现执行（界面未提供入口，按需直接调接口）：`POST /api/yaml` 由 hub 按 manifest 生成统一 YAML（`version / chapter / toolkit / common / models / chapter_params`），可脱离前端直接跑某章适配器：
```bash
conda run -n hallullm python -m hallullm.hub_adapter --config xxx.yaml --output-dir ./out
```
`POST /api/runs` 则由 hub 起子进程执行并在 `run.html?session=<会话ID>` 查看实时日志与结果。运行产物在 `workspace/sessions/<会话ID>/`：`config.yaml`、`run.log`、`result.json`、`report.md` 等。

## 6. 目录结构

```text
hub/
├── start.py, pyproject.toml, hub.config.json
├── src/trustllm_hub/
│   ├── app.py            # FastAPI：/api/* + 静态托管
│   ├── registry.py       # 扫描各章 chapter.yaml（清单校验、占位符展开）
│   ├── schema.py         # 统一 YAML 校验
│   ├── model_source.py   # 模型源文件系统校验（含角色要求如 id2risk）
│   ├── runner.py         # 子进程执行：日志、停止、超时
│   ├── chapter_server.py # 各章前端的启动 / 健康检查 / 复用 / 停止
│   ├── sessions.py       # 会话目录与状态
│   └── static/           # 常驻外壳 index.html（总览 + 章节工作台页内切换）/ 运行页（原生 JS，无构建）
└── tests/                # 无 GPU 单测（假章节适配器走全链路）+ 零依赖浏览器测试（CDP 驱动 Chromium）

<章节目录>/                # 如 HalluLLM/、guardrail_toolkit/、未来的其他章节
├── chapter.yaml           # 接入清单
└── src/<pkg>/hub_adapter.py
```

## 7. 接入一个新章节

新增章节（如第七章生成内容溯源）只需要两步，hub 零改动：

1. 在仓库根新建章节目录，放一份 `chapter.yaml`（hub 启动时自动扫描发现）：

   ```yaml
   chapter: 7
   title: 生成内容溯源
   toolkit: provenance            # 小写字母/数字/-/_；内部标识（URL/接口/存储键），保持稳定
   name: Provena                  # 可选：hub 左侧目录显示的工具包名（产品名）；不填则显示 toolkit
   enabled: true
   brief: 水印嵌入与检测……
   setup:                         # 可选：conda 环境缺失时 hub 自动执行安装脚本
     conda_env: provenance        # hub 启动前检查的 conda 环境名
     script: setup.sh             # 相对章节目录；不存在时 hub bash 执行它
     timeout: 7200                # 可选：安装超时秒数（默认 7200）
   frontend:
     mode: proxy                  # 经 hub 同源反代（推荐，浏览器只需 hub 端口）
     autostart: true              # 可选：轻量前端进入工作台即自动启动
     server:                      # 该章自带前端；无前端可省略
       command: ["{conda}", "run", "-n", "provenance", "python", "web/server.py"]
       port: 8783
       ready_path: /api/health
   backend:
     command: ["{conda}", "run", "-n", "provenance", "python", "-m", "provenance.hub_adapter",
               "--config", "{yaml}", "--output-dir", "{output_dir}"]
     timeout: 3600
   models:
     - role: default
       title: 主模型
       accepts: [local_path, hf, api]
       default: {source: hf, repo: "org/model"}
   params:                        # 工作台抽屉渲染的表单（type: enum/int/float/bool/text；when 做条件显示）
     - {key: action, type: enum, options: [embed, detect], default: detect, title: 动作}
   results:
     primary: report.md
   ```

   前端契约：页面内的资源与接口引用必须用**相对路径**（`styles.css`、`api/xxx`），不要以 `/` 开头——同一份文件在独立部署与 `/proxy/{toolkit}/` 代理路径下都将正确工作。「环境设置」（模型与运行环境）配置须内置于本章前端（嵌入时复制顶栏公共参数、变更回传 `hub.env.{toolkit}.v1` 与 `trustllm-hub-env` 消息；参考实现 = HalluLLM `web_demo/static/env-card.js`）。

2. 在包内实现 `hub_adapter`（读 `--config` 的统一 YAML 与 `--output-dir`，写 `result.json`）：

   ```json
   {
     "status": "succeeded",
     "summary": "一句话结论",
     "blocks": [{"type": "markdown|table|code", "title": "...", "content": "..."}],
     "artifacts": [{"name": "report.md"}],
     "data": {}
   }
   ```

可用命令占位符：`{conda}`（hub.config 的 conda_bin）、`{python}`（hub 自身解释器）、`{yaml}`、`{output_dir}`、`{port}`、`{config}`（前端服务渲染后的配置文件）。`enabled: false` 的章节在总览页显示"建设中"。

### 7.1 环境自动配置（setup.sh 编写要求）

hub 在**启动章节前端服务**和**执行一次性运行**前都会检查 `setup.conda_env` 是否存在（`conda env list`）；不存在则自动 `bash setup.sh`（工作目录 = 章节目录），装好后继续原启动流程。安装进度写入 `workspace/frontend_servers/<toolkit>.log`（或会话的 `run.log`），前端状态栏实时显示（状态徽章「安装环境中」）。环境已存在时脚本不会被执行，因此装过的用户零等待。

**多章节并发安装**。Linux 和 macOS 上，Hub 在运行安装脚本期间为每个任务临时启动一个仅监听 `127.0.0.1` 的 pip 索引。各章仍在各自的 Conda 环境中解析和安装依赖。相同下载地址、相同 SHA-256 的 wheel 只需一个任务下载，其他任务等待校验完成后复用。不同文件可并行下载。安装进度中显示等待、下载、复用及累计复用字节数。已安装的环境不会启动索引。

- 支持默认 PyPI 及通过 `pip.conf` 或 `PIP_INDEX_URL` 指定的无认证 HTTPS Simple HTML 镜像（如清华源），缓存范围为同源或 `files.pythonhosted.org` 上带 SHA-256 的 wheel。源码包、额外索引、脚本显式指定的其他源、Conda 包和模型权重仍走原下载流程。
- Hub 先校验并复用 `workspace/package_cache/` 或本机 pip 的 `http-v2` 缓存。新文件写入临时文件，校验成功才发布。进程退出会释放文件锁，下次请求会清除该文件的残留临时数据。每次安装结束时按最近使用时间清理 Hub 的 wheel 缓存，默认保留最多 20 GiB。没有安装任务时可删除该目录，不影响已安装的环境。
- Hub 在创建章节环境前读取系统和用户级 pip 配置。主源优先级从高到低为 `PIP_INDEX_URL`、`[install]` 下的 `index-url`、`[global]` 下的 `index-url`、默认 PyPI。macOS 优先使用 `~/Library/Application Support/pip/`，该目录不存在时使用 `~/.config/pip/`。已在这些位置配置清华源的用户无需再设置环境变量。Hub 不修改用户配置文件。
- 仅安装子进程使用临时索引。保留 pip 的超时与缓存目录设置，未配置 pip 超时时默认等候 1800 秒，以便大文件完成校验。上游文件请求的读取超时为 30 秒。缓存不可用或上游下载异常时交回 pip 直接请求。带凭据的索引、定制证书、pip 代理、显式 `PIP_CONFIG_FILE` 或无法解析的配置沿用原生 pip。可设置 `HUB_PACKAGE_CACHE=0` 关闭协调。手动执行章节脚本不受影响。
- 在安装详情或日志中搜索 `[hub-cache]` 可查看启用状态、软件源主机名和缓存目录，或跳过原因。搜索 `[hub-wheel]` 可查看单个文件的下载、等待和复用记录。

对脚本的要求（模板见 [HalluLLM/setup.sh](https://github.com/ZJU-TrustAID/HalluLLM/blob/main/setup.sh)）：

1. **幂等**：环境已存在时跳过创建、只补装依赖（用户可能手动重跑）。
2. **自包含**：`conda create`、`pip install -e ".[extras]"`、`git clone` GitHub 依赖、下载资源等一切步骤都在脚本内完成，hub 不做任何章节特判。
3. **环境名读取 `$HUB_CONDA_ENV`**（hub 注入，与 `setup.conda_env` 一致），避免名字硬编码两遍；`set -euo pipefail`，失败即非零退出——hub 会把日志尾部显示给用户。
4. **只创建 `setup.conda_env` 声明的那个环境**：脚本成功结束后 hub 复查该环境必须存在，否则报错（防止"脚本跑了但没建环境"的静默失败）。
5. **conda 需在 PATH**：脚本开头 `command -v conda` 检查并给出安装提示；hub 进程自身就是靠 PATH 找 conda 的。
6. 可通过环境变量覆盖默认值（如 `HUB_PYTHON_VERSION`、`HUB_EXTRAS`），方便自定义安装。

### 7.2 各章需要增加的文件（仿照 `HalluLLM/`）

每章只需**两个文件**，完全仿照 `HalluLLM/` 的做法：

| 仿照对象 | 作用 |
| --- | --- |
| [HalluLLM/setup.sh](https://github.com/ZJU-TrustAID/HalluLLM/blob/main/setup.sh) | 安装脚本本体：copy 它作骨架，只替换其中的安装命令 |
| [HalluLLM/chapter.yaml](https://github.com/ZJU-TrustAID/HalluLLM/blob/main/chapter.yaml) 的 `setup` 节 | 3 行声明：conda 环境名 + 脚本路径 + 超时 |

`chapter.yaml` 里加的 `setup` 节各章只差环境名一个词：

```yaml
setup:
  conda_env: <下表的环境名>
  script: setup.sh            # 各章统一安装入口
  timeout: 7200
```

写好后的验证方式（两步，均走真实路径）：

```bash
# 1) 手动跑一遍脚本——就是正常安装路径，装完即得到该章环境：
bash <章节>/setup.sh
# 2) 到前端点「启动」：环境已存在 → hub 跳过安装、秒级就绪。
#    若想观察自动安装分支，把该章环境 conda env remove 后再点一次启动即可。
```

## 8. 设计要点

- **界面中英文切换**：顶栏右上角「中文 / EN」按钮切换 hub 自身 UI 语言（存 `localStorage["hub.lang.v1"]`，地址里的 `?lang=` 也会被记住，切换后整页刷新）。运行库是与各章共享的 `static/lang.js`，界面词典在 `static/lang/zh.js`、`lang/en.js`，静态文案用 `data-text*` 标注，JS 内文案走 `t()/tf()`。章节的标题与简介优先取各章的 `chapter.en.yaml`（hub 启动时校验，`GET /api/chapters` 按请求语言返回），没有覆盖层的章节暂由 `static/lang/chapters.en.js` 兜底。章节前端需自行处理语言参数。

- **单端口架构**：浏览器只需要访问 hub 的 `8680`。各章前端由 hub 经**同源反向代理** `/proxy/{toolkit}/` 提供服务，章节服务本身只监听服务器回环端口（8781/8782 等，用户不可见、无需转发）；SSH/VS Code 只需转发 hub 一个端口。代理层统一改写 `frame-ancestors` 响应头，各章前端无需为嵌入做任何让步。
- **环境隔离**：hub 进程零模型依赖；每次执行按 manifest 的命令起子进程（通常是 `conda run -n <章环境>`），guardrail 与 HalluLLM 的依赖互不干扰。`max_concurrent_runs` 默认 1，独占 GPU 友好。
- **环境自动配置**：章节在 `chapter.yaml` 声明 `setup`（conda 环境名 + 安装脚本）后，新用户无需预装环境——首次启动/执行时 hub 检测到环境缺失即自动 `bash setup.sh`，安装复杂度全部下沉到各章脚本（含 git clone 等非 pip 依赖），hub 零章节特判。前端启动与运行执行共享按章节加锁，不会并发安装同一环境。
- **各章前端原样保留**：hub 不重写专业界面，只做启动/就绪/反代。要求前端资源引用使用**相对路径**（`styles.css`、`api/xxx`），这样同一份文件在独立部署（根路径）和代理路径下都能工作。「环境设置」卡片已内置到各章前端（嵌入时初始化复制顶栏公共参数，修改后写 `hub.env.{toolkit}.v1` 并 `postMessage {type:"trustllm-hub-env", common, models}` 回传；hub 章节页不再渲染参数卡片，服务启动从该 store 取值）。实验参数与运行操作由各章前端自行管理。
- **端口约定**：hub `8680`；章节前端 HalluLLM demo `8781`、guardrail `8782`、marksec `8783`、jailbreak `8784`、datamark（数据集水印）`8785`（`frontend_ports` 可覆盖，端口已被占用且健康检查通过时 hub 直接复用，不会重复启动；交互服务未启动时代理返回友好的 503 引导页）。
- **轻量章自动启动**：manifest 声明 `frontend.autostart: true`（如无模型权重的教学 demo）时，进入工作台即自动启动交互前端；重型章节（guardrail 需拉起 vLLM）保持手动。
- **常驻外壳、章节前端常驻**：`index.html` 是唯一的外壳文档，总览（`/`）与各章工作台（`/?toolkit=x`）用 `history.pushState` 页内切换，绝不整页跳转；每个章节一个固定的 `.embed-slot`，iframe 就绪后一直活着，切换只是显隐，所以章内的对话、表单、进行中的请求在切走再切回后原样保留。只有「停止」（销毁 iframe）、「重置」（重载 iframe，地址带 `?reset=1`）和整页刷新会重建。「重置」等同于对该章做一次浏览器刷新，不清各章持久化到 localStorage 的草稿、不重启服务；各章可自行响应 `reset=1`，清理本章草稿。旧链接 `chapter.html?toolkit=x` 自动转到新地址。
- **YAML 即实验配置**：统一结构为 `version / chapter / toolkit / common / models / chapter_params`；`chapter_params` 由各章适配器严格校验。`chapter: "4-5"` 这类范围字符串用于覆盖多章的 toolkit。

## 9. 测试

```bash
cd hub
python -m pytest tests -q      # schema / 清单 / 运行器 / API 全链路（假章节适配器，无需 GPU）

# 常驻外壳的浏览器回归（切换不重载 / 重置重载 / 停止销毁 / chapter.html 跳转 / 整页刷新）。
# 零依赖：Node ≥ 22，通过 CDP 驱动一个 Chromium；需要一个正在运行的 hub，会启动并最后停掉 datamark 的前端服务。
node tests/shell_persistence.browser.mjs        # HUB_TEST_URL / CHROMIUM_PATH 可覆盖默认值
```

## 10. 已知边界

- guardrail 一次性执行（full 模式）会为每次运行拉起并关闭 vLLM，适合低频审计；批量审计建议在工作台交互前端中进行（服务保持常驻）。
- 修改某章 `chapter.yaml` 后需重启 hub（清单在启动时扫描）。
- 章节前端服务是整台机器共用的单例：「停止」会停掉该章服务，影响同一台机器上所有正在使用它的浏览器用户；「重置」只重载自己页面里的 iframe，不影响他人。
- hub 与各章前端默认只监听 `127.0.0.1`，远程访问请用 SSH 转发，不要直接改监听 `0.0.0.0` 暴露到公网。

## 许可协议

本项目代码采用 [Apache License 2.0](LICENSE) 协议，另有声明的部分除外。第三方代码、模型和数据集遵循各自的许可协议。教材采用 [CC BY-NC-ND 4.0](../LICENSE-CC-BY-NC-ND) 协议。各章工具包的授权范围见各自仓库。
