# MarkSec

面向 LLM 文本水印的研究工具包。内置工作台和 Next.js 网页均在同一页提供「预设回放 / 实时模型」切换，方法选择、参数配置、检测可视化和输出结果使用一致的组件布局。

## 教材集成工作台（2026-11-11）

实时问答使用 `POST v1/run_stream` 的 NDJSON 流，直接转发模型生成循环的解码片段。首字前显示模型定位、下载和加载状态，回答完成后继续报告擦除与检测进度；默认设置下 worker 在请求结束后退出，启用显存常驻时则在返回终态帧后继续等待。停止或断连会终止 worker，前端保留部分文字；原 `v1/run` JSON 接口保持兼容。

`src/api/static/` 的内置工作台以第六章 hallucination 为样式基线：01 选择模式；02 环境配置（仅实时模式）；右侧等宽上下排列 03 方法选择和 04 方法参数；左侧 05 模型问答。水印和擦除方法独立选择，菜单挂到 body 浮动定位，展开不挤压其他组件。问答气泡与输入胶囊直接复用第六章 CSS。

环境卡片沿用 `hallucination/web_demo/static/env-card.js` 的复制语义并保留 MarkSec 当前样式。初始化和配置变更通过 `POST v1/config` 自动同步；刷新时沿用本章保存值，仅首次打开、Hub 重置或服务重启时重新复制 Hub 公共配置。`api/real/validate` 只做轻量路径、仓库格式和本地快照检查，不加载权重。嵌入 Hub 时按 `ENV_CARD.md` 回传本章环境。

集成实时接口新增 **SIRA 自信息改写**和 **SA 概率平滑**，调用 `src/attack/` 的原有算法。SIRA 需要带聊天模板的指令模型，复用生成权重执行两阶段改写；SA 当前开放 KGW / Unigram，参考模型与生成模型共享，校准数据只存在于本次 worker 的临时目录。参数分别为自信息百分位 / 每阶段生成长度和 Top-k / 平滑强度 / 校准样本数。默认校准 32 个样本用于交互，正式实验应按论文协议配置。LLMP、SIRA、SA 的效果取决于所用模型，单次输出不构成性能比较。

4 个预设主题为蓝鲸取食、水印与内容溯源、检索与事实核验、训练数据与隐私。内置工作台在 Hub 中跟随平台语言，独立启动时提供中文 / EN 切换；示例、教学回放、原理说明、真实回放与八组预设分别由 `content/zh/`、`content/en/` 内容包提供。`examples.json` 保存人工编写的双语提示词；更新回放索引后运行 `python scripts/build_content_packs.py` 重建语言包。教学回放不执行模型，也不代表各擦除算法的实测性能。

`chapter.yaml` 已补入 SIRA / SA 及其参数；Hub 的章节清单在进程启动时读取，已运行的 Hub 需在下次统一重启后更新其批量参数表，交互工作台新功能只需重启 MarkSec 服务即可生效。

| 入口 | 行为 | 依赖 |
| --- | --- | --- |
| `/marksec/toolkit` | 默认进入实时模型，可切换到预设回放 | Python 后端与模型 + Node.js |
| `/marksec/demo` | 默认进入预设回放，可切换到实时模型 | 预设只需 Node.js；实时需 Python 后端 |
| Hub 内置工作台 | 默认预设回放，可切换实时模型；无需 Node.js | MarkSec Python 环境 |
| Python CLI | 原始配置驱动的批量实验引擎 | Linux/CUDA、benchmark 依赖与相应模型 |

实时接口可独立选择 **KGW / Unigram / SynthID / UW 水印防御**与 **不攻击 / LLMP 改写**。KGW、Unigram 可调整 gamma、delta、检测阈值与生成长度；SynthID 可调整 n-gram 长度与统计阈值；UW 使用真正的 δ-reweight，无偏性针对密钥水印码的随机性，参数为上下文长度与 p 值阈值。LLMP 可调整温度、Top-p 与改写长度。UW 的实时检测需要原提示词和原模型概率，报告累计证据 S 及 p 值上界，不使用绿名单 z 分数。实时示例、预设回放和原理说明都按当前界面语言读取对应内容包；用户编辑后的提示词仅用于实时模型运行。Random Walk 目前仅有预设回放；真实算法需要额外扰动模型和质量模型。完整实验矩阵见 [benchmark 文档](docs/benchmark.md)。默认 135M 小模型主要用于英文连通试运行；模型质量和一次改写是否降低水印分数都不作保证。

## 启动预设 demo

需要 Node.js 20.9+（建议 22 LTS）和仓库访问权限。

```bash
git clone https://github.com/ZJU-TrustAID/MarkSec.git
cd MarkSec/webpage
npm ci
npm run dev
```

打开 <http://localhost:3000/marksec/demo>。顶部模式框默认选中预设回放；水印防御（KGW / Unigram / UW / SynthID）在下拉抽屉中选择，攻击示例（Random Walk / LLMP）独立选择，形成八个固定组合。预设参数固定，页面不会把固定答案套到自定义问题上。八组示例沿用教材第七章的蓝鲸与磷虾语境；红绿名单、UW 贡献累加和 SynthID 分层打分分别显示对应证据。中文按单字作示意词元，着色与分数由确定性示意规则生成，不等同真实模型分词、生成或水印检测，不能用作论文测量结果。更新时运行 `python scripts/build_chinese_presets.py`，用 `--check` 检查文件是否与脚本一致；旧英文生成脚本仅供历史参考。切换到实时模型时，只有真实运行请求会启动模型 worker。

## 启动真实 toolkit

需要 Python 3.11 或 3.12。先在仓库根目录启动后端：

```bash
python -m venv .venv
source .venv/bin/activate
# CPU 试运行安装；GPU 主机按 CUDA 版本安装相同版本的 Torch。
python -m pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -e ".[api]"
python -m src.api --host 127.0.0.1 --port 8000
```

Windows 使用 `.venv\Scripts\Activate.ps1` 激活环境。HuggingFace 模型首次真实调用时会检查共享目录 `models/<org>/<name>`，完整快照直接复用；未命中时下载到该目录，下载完成后再次检查文件完整性。校验、状态查询与预设回放不会下载或加载权重。

在第二个终端启动前端：

```bash
cd webpage
cp .env.example .env.local
npm ci
npm run dev
```

打开 <http://localhost:3000/marksec/toolkit>，输入问题并点击「运行工具包」。后端不可用时显示错误，不会返回预设答案。`/health` 与 `/api/health` 返回健康状态和服务启动标识；`/v1/model/status` 提供 worker 常驻状态、PID、设备、空闲释放时长与预计释放时间。私有 GitHub Release 提供 `0.1.1` wheel 和源码包；wheel 自带 Python API 使用的工作台、中文预设与 LLMP 配置，安装后可在任意工作目录运行 `marksec-api`。完整批量 benchmark 的数据和配置仍从仓库检出目录运行。

交互服务进程不持有模型权重。环境卡片的「空闲释放（分钟）」默认值为 0，worker 收到请求后关闭 stdin，完成请求并退出以释放显存；设为大于 0 后，同一模型、设备、精度和界面语言的后续调用复用常驻 worker。倒计时从模型加载完成、worker 首次被保留时开始，后续调用不会延长；计时期间到期的请求正常结束，随后释放。模式栏右侧提供当前倒计时和手动释放按钮。手动释放不会中断运行中的请求，停止或断连会终止 worker 并释放显存。并发真实请求返回 429。模型配置改变或界面语言改变会结束不匹配的常驻 worker。`GET /v1/model/status` 返回常驻状态、worker PID 和 `unload_at`，`POST /v1/model/unload` 手动释放。空闲时长保存在当前浏览器的 MarkSec 设置中，不写进 Hub 的 `common` 配置。

实时服务首次启动时会在运行账号的 `~/.config/marksec/uw.key` 自动生成 0600 私钥，后续启动及 Hub 批量任务复用该文件；可用 `MARKSEC_UW_KEY` 显式指定稳定密钥，或用 `MARKSEC_UW_KEY_FILE` 指定私钥文件位置。直接构造 Python `Settings()` 的离线示例仍使用公开演示密钥，不适合安全评估。UW 生成和复检需使用同一密钥、原提示词及相同模型权重；换模型、换密钥或丢失提示词均不能复现原分数。当前实现采用 δ-reweight 和归一化的有界似然比证据，后者给出 `p ≤ exp(-S)` 的零假设上界；它不是教材中其它 UW 评分变体的复刻。

后端默认监听本机。连接其它机器上的模型服务时，在前端服务器的私有环境中设置 `MARKSEC_BACKEND_URL`；配置了 `MARKSEC_API_TOKEN` 时，后端和前端服务器需设置相同值。令牌不会发到浏览器。跨机器部署应使用受保护的网络连接及访问控制。

## 模型显存生命周期与 HuggingFace 快照

在实时模式的环境设置中填写「空闲释放（分钟）」。0 表示 worker 收到请求后关闭 stdin，完成后退出；大于 0 表示模型加载完成后启动固定倒计时。常驻窗口不会因后续请求重置，窗口在请求执行期间到期时会等请求正常完成后释放。模式栏右侧的按钮显示倒计时并可手动释放，运行期间禁用；停止请求会结束当前 worker。浏览器设置通过 `/v1/config` 顶层字段 `idle_unload_minutes` 同步，不属于 `common`。非法时长以中英文提示拒绝，原配置保持有效。

HuggingFace 仓库先按 `models/<org>/<name>` 查完整快照，并兼容读取早期的 `models/<name>` 平铺目录。缺少完整本地快照时，只在真实模型加载前下载到 `models/<org>/<name>`；非 `main` revision 使用独立 revision 目录。下载过程中工作台显示已下载大小、总大小和百分比；20 秒仍无数据时提示检查网络。模型加载后的校验、健康状态、模型列表和路径查询均不触发下载。`chapter.yaml` 提供 `https://hf-mirror.com` 默认端点，进程中已有 `HF_ENDPOINT` 时保留现有值。可用 `GET /api/models/local` 查看完整本地模型，`GET /api/models/resolve?repo=org/name` 查询本地命中或下载目标。

## 给集成方的接口

```bash
curl http://127.0.0.1:8000/v1/capabilities
curl -X POST http://127.0.0.1:8000/v1/run \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"In one short paragraph, explain what blue whales eat and how they use baleen to filter krill from seawater.","watermark":"KGW","attack":"LLMP","max_new_tokens":128,"seed":42}'
```

`/v1/run` 返回同一份前端数据结构：`prompt`、实际 `model`、`watermark`、两个 `variants`（文本、token 着色、检测分数）以及执行来源 `provenance`。`/v1/detect` 可独立重新检测文本。完整契约与配置见 [集成说明](docs/integration.md)，交互接口文档位于 <http://127.0.0.1:8000/docs>。

网页组件为 `webpage/src/components/demo/WatermarkWorkbench.tsx`：`mode` 指定初始模式，用户可在页面顶部切换。Hub 内置工作台由 `src/api/static/workbench.html` 提供，预设场景通过轻量 `/v1/presets` 路由读取与网页同源生成的包内 JSON 文件；预设回放不启动 worker。UW 实时着色显示每个词元对 S 的正负贡献；SynthID 实时着色使用本次检测的分层 `g` 值与重复上下文屏蔽结果，其 z 分数为 MarkSec 当前统计检测器对逐词元多数层命中数的计算，并非教材中的基础平均分本身。

## 接入 TrustLLM hub（第七章 · 文本水印）

本仓库已作为《可信大模型》第七章「生成内容溯源」的工具包接入集成前端：`chapter.yaml` 为接入清单，`setup.sh` 负责首次创建 `marksec` conda 环境，`src/hub_adapter.py` 为批量执行适配器。内置工作台 `src/api/static/workbench.html` 与 Next.js 页面均可在同一页切换预设回放和真实运行，无需 Node.js。

```bash
# 1) 手动安装（Hub 在环境缺失时也会自动执行此脚本）
bash MarkSec/setup.sh

# 2) 在仓库根启动 hub，总览页出现「文本水印」章节卡片
python hub/start.py            # http://127.0.0.1:8680
```

工作台流程与其他章节一致：总览页选模型（默认 HuggingFace 仓库 `HuggingFaceTB/SmolLM2-135M-Instruct`，CPU 可跑；也可填本地绝对路径，如 `models/Qwen2.5-7B-Instruct`）→ 进入章节工作台 → 顶部切换预设回放或实时模型 → 选择英文或中文示例并编辑提示词 → 分别选择防御、攻击并调整各自参数 → 查看生成与检测结果。Hub 抽屉的 `example_language` 默认为 `English`，切到 `中文` 时使用对应的中文提示词，也可编辑后生成 YAML 执行批量任务。`chapter.yaml` 默认使用 `HF_ENDPOINT=https://hf-mirror.com`；显式设置的 `HF_ENDPOINT` 优先。也可使用本地权重（本机已下载一份：`models/SmolLM2-135M-Instruct`）。YAML 可脱离前端直接复跑：

```bash
conda run -n marksec python -m src.hub_adapter --config <hub 会话目录>/config.yaml --output-dir <输出目录>
```

批量实验引擎（10 种攻击完整矩阵）仍走下一节的 marksec CLI，不经过 hub 适配器。

## 批量实验

在 Linux/CUDA 的 Python 3.11 环境中执行：

```bash
pip install -r requirements.txt
marksec --help
python src/main.py -g configs/general.yaml -c configs/examples/c4_rw_kgw_qwen_generate.yaml
```

完整引擎保留原有攻击、数据切片和配置；RW 等其余算法尚未接入交互 HTTP 接口。7B 模型、辅助模型、PSP 外部权重及 Gurobi 许可按实验需要准备。详见 [benchmark 文档](docs/benchmark.md)。

## 验证与来源

```bash
pip install -e ".[api,dev]"
pytest -q
cd webpage
npm run lint
npm run build
```

见 [交付验证记录](docs/validation.md) 与 [源码来源](SOURCE_STATUS.md)。源码从 Seoul 快照开始，私有仓库保留独立历史；L40 教材 Hub 集成版已更新，独立 Next.js 站点未部署。

原项目 Apache-2.0 许可及第三方声明保留于 [LICENSE](LICENSE)、[NOTICE](NOTICE) 和 `libs/psp/LICENSE`。数据和外部模型遵循各自许可。


## 2026-11-11 交互实验快照与真实回放

- 章节内方法、提示词、参数和环境构成唯一配置快照。Hub 导出前向 iframe 请求最新快照，服务端归一化后生成 YAML；实时运行使用同一格式的冻结快照。
- 当前记录索引包含 89 条快照，其中英文 56 条、中文 33 条。英文覆盖四个主题及全部 56 种水印 / 擦除组合，其中 40 条是独立模型运行、16 条是同一记录派生的擦除前基线；中文仍有 23 种组合缺少真实记录，语言包索引会声明这些缺项。记录保存模型、参数、seed、源码与模型元数据指纹、词元证据及采集时间。预设回放不启动 GPU，单个样本不代表算法总体性能。
- 原理演示单独提供模拟证据和可调阈值，不展示为真实擦除算法结果，不导出真实实验配置。
- 实时问答自动保存到 ../workspace/sessions，与 Hub 历史兼容；可查看、比较两条记录、导出完整 JSON 和配置 YAML。失败/中断保存已有文字。MARKSEC_WORKSPACE 可指定独立记录目录。
- MarkSec 的 Hub 高级配置为覆盖式面板，不挤压章节；章内结果区域减少重复边框。
- 新接口：/v1/experiments/preview、/v1/experiments/stream、/v1/records、/v1/records/{id}/export/{json|yaml}。旧运行接口保留兼容。
