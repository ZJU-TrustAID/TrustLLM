# 接入真实 toolkit 和预设 demo

## 接线

```mermaid
flowchart LR
  A[共用 WatermarkWorkbench] --> B[预设模式 /demo 或 /toolkit]
  B --> C[随仓库附带的示意 JSON]
  A --> D[实时模式 /demo 或 /toolkit]
  D --> E[Next.js 固定后端代理]
  E --> F[Python /v1/run]
  F --> G[独立 worker 加载真实模型与 MarkSec 水印和 LLMP]
  G --> H[重新检测实际返回文本]
```

前端固定使用 `/marksec` 路径前缀。可直接挂到现有站点该路径，或在集成时统一调整 Next.js `basePath` 与资源/API 前缀。预设模式不依赖 Python；真实模式不读取预设答案。

## 后端配置

`python -m src.api` 从当前目录 `.env` 读取可选配置，环境变量优先。

| 变量 | 默认值 | 用途 |
| --- | --- | --- |
| `MARKSEC_MODEL_ID` | `HuggingFaceTB/SmolLM2-135M-Instruct` | 服务器选择的 Hugging Face 模型 ID 或本地 safetensors 目录 |
| `MARKSEC_MODEL_REVISION` | `main` | 模型版本；固定 commit hash 可复现同一权重，离线部署需预先下载该版本 |
| `MARKSEC_DEVICE` | `auto` | `auto`、`cpu` 或 `cuda:0`；显式指定的 CUDA 不可用会报错 |
| `MARKSEC_LOCAL_FILES_ONLY` | `false` | 仅使用已下载的本地模型资产 |
| `MARKSEC_API_TOKEN` | 空 | 可选 Bearer 令牌，前端服务器与后端需一致 |
| `MARKSEC_UW_KEY` | 自动生成私钥 | 显式指定 UW 的稳定私有密钥；生成与复检必须一致 |
| `MARKSEC_UW_KEY_FILE` | `~/.config/marksec/uw.key` | 未显式指定密钥时，服务账号首次启动创建的 0600 私钥文件 |

模型必须兼容 Transformers 4.46.1，包含 fast tokenizer 和 safetensors 权重；不运行自定义远程 Python 代码。可配置 `Qwen/Qwen2.5-7B-Instruct` 使用现有 GPU 资产，但本次没有完成 L40 上的 7B 实验验证。135M 小模型适合连通试用，不代替正式研究模型。

前端 `.env.local` 设置 `MARKSEC_BACKEND_URL=http://127.0.0.1:8000` 及可选令牌。这两个变量均为服务端变量，不使用 `NEXT_PUBLIC_` 前缀。代理只转发 health、capabilities、status、run、detect 五种操作，并按 HTTP Host 拒绝显式跨来源写请求；反向代理需保留浏览器访问的 Host。部署方仍需控制真实接口的访问范围。

交互服务进程不持有权重。空闲释放时长默认是 `0`，服务在写入请求后关闭 worker 的 stdin；worker 完成请求后退出并释放显存。设置为大于 `0` 后，只有成功完成的请求会让 worker 常驻，同一模型、设备、精度和界面语言的后续请求复用该进程；倒计时从 worker 首次保留时开始，后续请求不会延长。请求执行期间倒计时到期时，请求正常结束后再释放。配置变更或界面语言变更会停止不匹配的常驻 worker。手动释放不打断运行中的请求，停止、断连、超时、服务退出和 Hub 停止都会结束 worker 并释放显存。空闲时长通过 `POST /v1/config` 的顶层 `idle_unload_minutes` 设置，不写入 `common`。同一时刻至多一个请求，忙碌请求返回 `429` 和 `Retry-After: 5`；单次请求超时为 600 秒。预设、health、capabilities 和 status 不启动 worker。Hub 批量链路本身也是一次性进程。

HuggingFace 仓库按 `models/<org>/<name>` 复用完整快照，并兼容读取早期的 `models/<name>` 平铺目录；未命中时只在真实模型加载前下载，完成后复查文件完整性。`chapter.yaml` 默认将 `HF_ENDPOINT` 设为 `https://hf-mirror.com`，服务进程已有设置时保留原值。健康检查、模型校验、模型列表、仓库解析和预设回放都不会下载或加载模型。

## HTTP 契约

| 方法和路径 | 请求 | 返回 |
| --- | --- | --- |
| `GET /health`、`GET /api/health` | 无 | `status`、`mode=live`、`service_mode=worker`、`model_loaded`、`started_at`；不触发模型下载 |
| `GET /v1/capabilities` | 可选 Bearer 认证 | 模型、当前水印列表、当前攻击列表、输出长度上限 |
| `GET /v1/model/status` | 可选 Bearer 认证 | `service_mode`、`loaded`、`active_runs`、`idle_unload_minutes`、`unload_at`、`worker_pid` 等 |
| `POST /v1/config` | 可选 Bearer 认证；模型配置与 `idle_unload_minutes` | 自动同步运行配置；空闲时长接受 0–525600 分钟，可带小数；非法值不会覆盖已有配置 |
| `POST /v1/model/unload` | 可选 Bearer 认证 | 手动释放常驻 worker；请求运行中返回 `409` |
| `GET /api/models/local` | 可选 Bearer 认证 | 完整本地快照列表；不触发下载 |
| `GET /api/models/resolve?repo=org/name` | 可选 Bearer 认证 | 返回本地命中路径或将下载到的目录；只查目录 |
| `GET /v1/presets` | 无 | KGW / Unigram / UW / SynthID × RW / LLMP 八个固定示例；不调用模型 |
| `POST /v1/run` | 下方 JSON | `DemoScenario`，含本次实际输出及 `provenance` |
| `POST /v1/detect` | `{"text":"待检测文本","watermark":"KGW"}` | `variant`，含该文本的真实检测结果和 token 标注 |

```json
{
  "prompt": "In one short paragraph, explain what blue whales eat and how they use baleen to filter krill from seawater.",
  "watermark": "KGW",
  "attack": "LLMP",
  "max_new_tokens": 128,
  "gamma": 0.5,
  "delta": 2.0,
  "z_threshold": 4.0,
  "attack_temperature": 0.7,
  "attack_top_p": 0.9,
  "attack_max_new_tokens": 128,
  "seed": 42
}
```

`watermark` 可选 `KGW`、`Unigram`、`SynthID`、`UW`；`attack` 可选 `none`（只生成与检测）或 `LLMP`。两者独立选择。KGW / Unigram 参数：`0 < gamma < 1`、`0 ≤ delta,z_threshold ≤ 10`；SynthID 参数：`2 ≤ ngram_len ≤ 8`、`0 ≤ z_threshold ≤ 10`，默认阈值 3；UW 参数：`1 ≤ context_length ≤ 32`、`0 < p_threshold < 1`，默认 5 与 0.0005。生成长度均为 16–256 token。LLMP 参数：温度 0.1–2、Top-p 0.1–1、改写长度 16–256 token；未给出改写长度时沿用防御生成长度。prompt 去除首尾空格后长度为 1–4096 字符；输入加输出受模型上下文窗口约束。模型路径不能通过请求覆盖。RW 仅在预设模式展示。

实时工作台的示例语言默认 `English`，切换 `中文` 会将可编辑提示词替换为同一教材主题的中文示例；API 仍接收实际的 `prompt` 文本。Hub 批量配置使用 `chapter_params.example_language`（`English` / `中文`）和对应的 `prompt_en` / `prompt_zh`，旧 YAML 中的自定义 `prompt` 仍优先使用。预设回放保持中文示意数据。

UW 的 `/v1/detect` 请求还必须包含原始 `prompt`，并使用生成时相同的 `context_length`、模型权重和服务端密钥。若缺少提示词，接口返回 422。UW 的 `threshold` 是 `-ln(p_threshold)`，`score_value` 是累计证据 S，`p_value` 为 `min(1, exp(-S))`；它们不是 z 分数。

每个 `variants` 元素保留以下字段，真实模式和预设模式共用渲染逻辑：

| 字段 | 内容 |
| --- | --- |
| `text` | 完整结果文本 |
| `tokens` | `text`、`label`、`token_id`、`position`；红绿名单使用 green/red，UW 使用 positive/negative，SynthID 使用 positive/negative/masked |
| `token_spacing` | 实时结果为 `verbatim`，按 tokenizer offset 保留原文空格 |
| `detection.z_score` | KGW / Unigram / SynthID 的 z 分数；token 不足时为 `null` |
| `detection.green_fraction` | 红绿名单方法的 green token 比例；其它方法为 `null` |
| `detection.positive_fraction` | SynthID 多数层为 1 的词元比例；UW 实时为与 δ-reweight 选择一致的比例 |
| `detection.mean_g` | SynthID 有效位置的层均值 |
| `detection.score_value` | UW 的累计证据 S；预设模式为示意值，实时模式由模型和密钥复算 |
| `detection.p_value` | UW 实时检测的零假设 p 值上界；预设模式不提供 |
| `detection.num_scored_tokens` | 实际参与检测的 token 数 |
| `detection.is_watermarked` | 是否超过阈值 |
| `detection.threshold` | 当前检测阈值 |
| `detection.reason` | 无法评分时的原因 |

生成使用 MarkSec 现有水印 backend；改写直接调用 `src/attack/llmp/llmp.py`；输出分数直接来自同一 tokenizer 和水印检测器。KGW 与 SynthID 使用 Transformers 实现，Unigram 使用仓库现有 greenlist 实现，UW 使用 `src/watermark/unbiased.py` 的 δ-reweight 与有界似然比检测。UW 在重复上下文时按原分布采样，检测中同样屏蔽该位置。SynthID 的 `tokens[].layers`、`mean_g` 和 `masked` 来自本次检测器使用的分层值和屏蔽规则，其 z 分数由多数层命中数计算，不是教材公式中的基础平均分。API 的 LLMP 与生成共享模型以降低部署负担；原批量实验的辅助模型选择逻辑保留在 CLI 中。

## 错误处理

| 状态 | 含义 | 调用方处理 |
| --- | --- | --- |
| `401` | 缺少令牌或令牌不匹配 | 检查前后端服务器的私有环境配置 |
| `422` | 输入或组合无效、超出模型上下文 | 修正输入；不自动换模型或答案 |
| `429` | 当前模型正在处理请求 | 按 `Retry-After` 重试 |
| `503` | 模型加载/执行失败，或前端未连上后端 | 查看后端日志和模型资产；真实模式没有预设兜底 |
| `504` | worker 超过 600 秒 | 缩短任务或检查模型性能 |

健康检查成功不表示模型已经下载成功。worker 完成后 `loaded` 会回到 `false`；应以一次 `/v1/run` 完成作为推理就绪检查。短文本可能无法显著检出水印；改写也不保证能移除水印。

## 预设数据

Python wheel 将这些示例同源打包到 `src/api/static/presets/`，因此安装后 `/v1/presets` 仍可独立使用。

文件位于 `webpage/public/demo-data/`，包含 KGW / Unigram / UW / SynthID × RW / LLMP 八个组合。中文文本参照教材第七章的蓝鲸与磷虾示例；汉字逐字作示意分段，标点不计分，分数只统计生成文本中的示意词元。UW 概率区间采用教材的 0.5 / 0.3 / 0.2 与水印码 0.65 例子，逐词元贡献与 S 阈值为教学构造、未经校准；SynthID 分层 0/1 与屏蔽位置也仅为示意。所有预设着色和分数均非真实模型分词或水印检测；`mode=preset` 和 `provenance.kind=illustrative` 标明来源。选择组合时读取对应固定 JSON，参数只读，不根据未执行的配置修改检测数值。`Unbiased` 和 `UW` 现在均路由到真实 δ-reweight 后端，不能把旧预设数据误当成实时测量。

若要更新示意数据，可在仓库根目录运行 `python scripts/build_chinese_presets.py`，再运行 `python scripts/build_chinese_presets.py --check` 核对输出，无需模型。旧 `annotate_text.py`、`build_unigram_presets.py` 和 `generate_demo_data.py` 使用英文词级示例，不用于更新当前中文预设。若替换成实测数据，应保留实际 prompt、模型、参数、检测输出及生成记录，并同步修改来源字段。
