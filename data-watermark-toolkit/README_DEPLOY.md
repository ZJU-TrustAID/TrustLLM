# 数据版权保护 Demo + Toolkit 部署包

本包对应《可信大模型（模型篇）》第三章「数据版权保护」的演示页与配套实验工具，包含两部分：

1. **demo/**：只读演示页面，展示 Qwen3.5-4B 上五类训练时数据集水印的真实实验结果，可直接作为静态文件合并到网页端；
2. **toolkit/**：可调参数、真正训练模型的单方法实验台（Python 后端 + 本地页面），供读者按教材实践章节操作。

包内数据为 2026-11 的实验快照；重新跑实验、更新数据的步骤见第 4 节。

---

## 1. 目录结构

```
ch3-data-watermark-demo-toolkit/
├── README_DEPLOY.md                  # 本文件
├── setup.sh                          # Hub / 手动 conda 环境安装入口
├── chapter.yaml                      # Hub 启动与自动安装声明
├── demo/
│   ├── llm/webdemo/                  # 静态演示页（直接部署到站点 public 目录）
│   │   ├── real.html                 # 演示页：5 方法 × 强/弱/负对照
│   │   └── real_demo.json            # 演示页数据
│   ├── embed_snippet.html            # iframe 嵌入示例（含高度自适应）
│   └── screenshots/                  # 页面截图，供验收对照
└── toolkit/
    ├── datamark/                     # 工具包源码（含 datamark.real 真实实验实现）
    ├── configs/                      # 实验配置（模型、数据、方法参数）
    ├── data/                         # 96 条合成凤尾鱼文档 + 50 条公共文本
    ├── scripts/                      # toolkit_server.py、start_toolkit.sh、数据/网格脚本
    ├── tests/                        # 单元测试（66 个）
    ├── toolkit.html                  # 单方法实验台页面
    ├── requirements-torch.txt        # CUDA PyTorch 官方索引与版本
    ├── requirements-deploy.txt       # 其余完整实验依赖的固定版本
    ├── README.md                     # 工具包完整说明
    └── pyproject.toml
```

---

## 2. Demo 部署（只读页面）

### 2.1 作为静态文件合并

将 `demo/llm/webdemo/` 整个目录复制到站点的静态资源目录，例如：

```bash
# Next.js：复制到 public/ 下
cp -r demo/llm/webdemo <your-site>/public/llm/webdemo

# 纯静态站点：复制到站点根目录
cp -r demo/llm/webdemo <your-site>/llm/webdemo
```

部署后的访问路径：

- `/llm/webdemo/real.html`：演示页（推荐作为章节 3.3 的交互 Demo）

**要求**：页面通过 `fetch` 读取同目录 JSON，必须通过 HTTP(S) 访问，不能用 `file://` 直接打开。
页面无外部依赖、无 CDN 请求；除 arXiv 链接外不访问第三方资源。

### 2.2 以 iframe 嵌入章节页

`demo/embed_snippet.html` 是可直接参考的嵌入示例，核心结构如下：

```html
<iframe id="watermark-demo" src="/llm/webdemo/real.html?embed=1"
        title="数据集水印检测" scrolling="no"
        style="width:100%;height:1200px;border:0;display:block;background:transparent"></iframe>
<script>
window.addEventListener('message', function (event) {
  if (event.data && event.data.type === 'webdemo-height') {
    var h = Math.max(600, Math.min(2400, Math.round(event.data.height)));
    document.getElementById('watermark-demo').style.height = h + 'px';
  }
});
</script>
```

- `?embed=1`：隐藏页面标题栏、使用透明背景，适合嵌入卡片；
- 页面会通过 `postMessage({type:'webdemo-height', height})` 上报自身高度，宿主据此调整 iframe 高度；
- 建议宿主 iframe 宽度不小于 760px；窄屏下页面本身会自动改为单列布局。

### 2.3 章节文案

如果章节页有「交互 Demo」说明，建议使用：

> 下面展示数据集水印检测的真实实验：选择方法与实验条件（强注入 / 弱注入 / 负对照），查看对应条件下五类方法的证据形态与判定。每组条件均来自 Qwen3.5-4B 上的独立训练与检测实验。

### 2.4 演示页说明

- 回放阈值由 `real_demo.json` 的 `meta.alpha` 定义，当前为 **α=1%**；p 值严格小于该阈值时报「检出」。每个条件及 seed 的 `alpha/decision` 是回放判定，`source_alpha/source_decision` 保留原实验判定，`detail` 中的统计量与阈值仍来自原实验；
- 强注入：ρ=0.5；弱注入：ρ=0.1；负对照：ρ=0（训练数据完全干净）；
- 页面只读，不启动训练；需要改参数做实验请使用 toolkit（第 3 节）。

---

## 3. Toolkit 部署（可调参数、真实训练）

Toolkit 是本包的后端部分：页面提交参数后，后端在 GPU 上真实嵌入水印、微调可疑模型并运行检测。
它是**本地实验工具**，不建议在未加防护的情况下直接暴露到公网。

### 3.1 硬件与软件

- Linux，NVIDIA GPU（建议 ≥ 24GB 显存；分布统计型全参数微调约需 30GB）；
- 完整 GPU 部署使用 Python 3.11；默认模拟模式仍保持零第三方依赖；
- 推荐在章节根目录自动安装（也适用于手动补装已有环境）：

```bash
bash setup.sh
# 原工程没有章节 wrapper 时：bash scripts/setup_env.sh
# 未激活 conda 或有多套 conda 时，显式指定本次使用的可执行文件：
HUB_CONDA_BIN=/path/to/miniconda3/bin/conda bash setup.sh
```

安装器按 `HUB_CONDA_BIN`、有效的 `CONDA_EXE`、PATH 中的 conda 顺序选择同一套环境管理器；环境名默认 `datamark`。先安装官方 CUDA 12.8 索引的 `torch==2.8.0+cu128`，再安装 `toolkit/requirements-deploy.txt` 的固定依赖和本地 Toolkit，最后检查全部依赖导入并执行 `pip check`。依赖覆盖 PyYAML、bitsandbytes、accelerate 等 Hub 适配器与全参数微调所需包。

若手动使用 pip，先后执行 `python -m pip install -r toolkit/requirements-torch.txt`、`python -m pip install -r toolkit/requirements-deploy.txt`、`python -m pip install -e ./toolkit`。PyTorch 阶段同时提供官方 PyPI 索引，以便 NVIDIA 依赖使用可达的官方 wheel；含 `+cu128` 的精确版本固定 CUDA PyTorch。其余部署依赖随后单独安装。

- 模型：本地放置 Qwen3.5-4B 权重（约 9GB）。模型目录可以在页面「运行环境」里直接填写，不必改配置文件；`configs/` 中的 `model.name` 只是页面默认值。若希望默认值就是本机路径，再修改 4 个配置文件：

```text
configs/real_qwen35.json            # 内容记忆 / 版本对照 / 语义知识 / 触发行为（LoRA）
configs/real_qwen35_radio.json      # 分布统计型（全参数微调）
configs/real_qwen35_weak.json       # 弱注入预设（LoRA）
configs/real_qwen35_radio_weak.json # 弱注入 + 分布统计型
```

同时按需修改 `model.device`（例如 `cuda:0`）。

### 3.1.1 环境体积与复用（Node19，2026-11-25 实测）

当前完整环境 `/data2/renxiao/toolkit/runtime/conda/envs/datamark` 占 **6.98 GiB（7.49 GB）**，依赖导入、五种方法导入及 `pip check` 均通过，可直接继续使用。大部分空间来自 PyTorch、NVIDIA CUDA 运行库与 Triton。Qwen3.5-9B 模型另占 **18.00 GiB（19.33 GB）**；54 个 wheel 安装缓存另占 **3.73 GiB（4.01 GB）**。模型可与其他章节共用目录，无须随源码 ZIP 重复打包。

本机 `runtime.local.json` 已选择上述完整 Python，当前无需重建环境。旧 `/data2/zy/anaconda3/envs/datamark` 仍缺 `bitsandbytes`，隔离检查也不能导入 `datamark`；旧环境的 `pip check` 通过不代表完整实验可用。迁移机器时运行安装脚本或复用兼容的既有完整环境，再填入该机器的解释器与模型路径。只看预设回放不需要模型权重或 CUDA 依赖。

详细体积、版本、只读自检、离线 wheel 复用与显存问题处理见 [ENVIRONMENT.md](ENVIRONMENT.md)。环境与磁盘齐备后仍需选择有足够空余显存的 GPU；重装依赖不能解决其他进程占满显卡导致的 OOM。

### 3.2 启动

```bash
cd toolkit

# 可选环境变量
export CUDA_VISIBLE_DEVICES=0          # 指定 GPU
export TOOLKIT_PYTHON=/path/to/python  # 指定带依赖的 Python；默认 python3
export PORT=8765                       # 端口；被占用时脚本会自动顺延
export HF_HOME=$PWD/work/hf_cache      # 模型缓存目录（离线加载）
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1

bash scripts/start_toolkit.sh
```

启动后打开 `http://127.0.0.1:8765/`（以日志中的实际端口为准）。
独立服务和 Hub 使用同一套双语工作台，包含预设回放和实时模型两种模式。英文界面使用《傲慢与偏见》作为默认数据集。
实验输出默认写入 `toolkit/work/toolkit_runs/<实验编号>/result`，数据集默认导入 `toolkit/work/datasets/<数据集编号>`。
页面可为两处分别填写项目相对路径，并在默认目录下创建子目录。

### 3.3 在页面上配置运行环境

页面「运行环境」面板不再固定加载某一套模型和 Python，每次实验都会把下列字段提交给后端：

| 分组 | 字段 | 说明 |
|---|---|---|
| Python 环境 | Python 解释器 | 绝对路径；目标环境应先运行安装脚本并通过依赖自检 |
| Python 环境 | PYTHONPATH 覆盖层 | 可选，多路径用 `:` 分隔；用于把 transformers/peft 覆盖层放在默认依赖之前 |
| Python 环境 | CUDA_VISIBLE_DEVICES | 指定本次实验可见的 GPU；留空继承服务进程 |
| Python 环境 | HF_HOME | 模型缓存目录 |
| Python 环境 | 离线加载 | 只读本地缓存，适合无外网的机器 |
| 模型与微调 | 模型目录 | 需包含 `config.json`；支持任意本地 Qwen 系列模型 |
| 模型与微调 | 设备 / 数据类型 | `cuda:0`、`cpu` / `bfloat16`、`float16`、`float32` |
| 模型与微调 | 微调方式 | LoRA 或全参数；分布统计型会自动切换为全参数 |
| 模型与微调 | LoRA r / alpha | 仅 LoRA 生效 |
| 模型与微调 | chat 模板 / 梯度检查点 | 是否套用对话模板、是否启用梯度检查点 |

提交时后端会先用**页面填写的 Python 解释器**做一次依赖检查（torch、transformers、
tokenizers；LoRA 另查 peft，全参数另查 bitsandbytes），检查失败会在页面直接报错，
不会等到训练阶段才失败。实际环境会写入任务目录的 `runtime.json`，其中的版本号与配置
可用于复现。

注意：不同 Python 环境需要分别安装依赖；页面只负责指定解释器，不会自动创建虚拟环境。
如果某个环境缺少包，用该环境对应的 conda 运行安装脚本补装后再提交。

### 3.4 页面操作与结果

- 选择预置或导入的数据集 → 按黑盒 / 灰盒 / 白盒选择类别及方法 → 在右侧参数区调整配置 → 开始实验；数据格式与接口见 [DATASET_FORMAT.md](DATASET_FORMAT.md)。
- 设备默认 `auto`：每次提交前按当前可见 GPU 的空余显存选择，保留手动指定设备。GPU 可见编号遵守 `CUDA_VISIBLE_DEVICES` 的重排序；实际设备与空余量写入 `runtime.json`。
- 页面通过 SSE 增量显示完整运行日志，断线后从字节偏移续接，并保留状态轮询兜底。断开页面不会取消已接受的任务；只有「停止实验」会终止它。工作进程 OOM 或异常退出时保留日志并显示失败原因，章节服务继续响应。
- 完成后显示 p 值、效应量、样本量及报告中的实际 α 与判定，并可展开 `report.json`。页面、CLI 和 Hub 报告均使用该次实验的 `detection.decision`，不再固定按 1% 或 5% 重判；
- 实验记录保存在 `work/toolkit_runs/<任务号>/`：
  - `config.json`：本次参数快照
  - `run.log`：运行日志
  - `dataset/`：本次输入 JSONL 快照、来源信息与 SHA-256
  - `result/report.json`：检测报告
  - `result/manifest.json`、`result/train_texts.jsonl`：水印清单与实际训练文本

同一时间只允许一个实验运行；页面提供“停止”按钮。

### 3.5 与站点合并部署

Toolkit 页面通过相对路径 `/api/...` 调用后端，因此有两种部署方式：

1. **推荐**：由 `toolkit_server.py` 同时提供页面和 API（如上），页面地址与 API 同源；
2. 若要把 toolkit 页面放到现有站点，需要把 `/api/` 反向代理到运行 toolkit_server 的机器（Nginx 示例）：

```nginx
location /api/ {
    proxy_pass http://127.0.0.1:8765/api/;
    proxy_read_timeout 3600s;
}
```

并保证站点与后端之间的同源策略成立；当前后端未配置 CORS，跨域直接访问会被浏览器拦截。

**安全提醒**：本服务会执行真实训练任务。如需公网访问，请至少增加访问控制（HTTP Basic Auth、内网 IP 白名单或反向代理鉴权），并限制并发；不要把未鉴权的 8765 端口直接暴露到公网。

### 3.6 自检

```bash
cd toolkit
python -m unittest discover -s tests      # 66 个单元测试
python -m datamark.real.cli run --help    # 命令行入口
```

---

## 4. 更新 Demo 数据（可选）

Demo 数据由 toolkit 的实验网格生成。若修改了方法实现或想更新结果，按以下顺序重跑：

```bash
cd toolkit
export CUDA_VISIBLE_DEVICES=0
export PYTHONPATH=/path/to/site-packages   # 或已 pip install 本包

# 1) 强注入网格：5 方法 × ρ{0.25,0.5,1.0} × seeds{42,43}
python scripts/run_real_grid.py --config configs/real_qwen35.json \
  --methods canary_memory,version_pair,fictitious_knowledge,trigger_behavior \
  --fractions 0.25,0.5,1.0 --seeds 42,43 --out work/real_grid
python scripts/run_real_grid.py --config configs/real_qwen35_radio.json \
  --methods token_statistics --fractions 0.25,0.5,1.0 --seeds 42,43 --out work/real_grid

# 2) 弱注入与负对照（ρ=0.1 / ρ=0，各 2 seeds）
python scripts/run_real_grid.py --config configs/real_qwen35_weak.json \
  --methods canary_memory,version_pair,fictitious_knowledge,trigger_behavior \
  --fractions 0.1 --seeds 42,43 --out work/real_boundary/weak
python scripts/run_real_grid.py --config configs/real_qwen35_radio_weak.json \
  --methods token_statistics --fractions 0.1 --seeds 42,43 --out work/real_boundary/weak
# 负对照同理，把 --fractions 换成 0，--out 换成 work/real_boundary/clean

# 3) 汇总为页面数据（输出到 webdemo/）
python scripts/build_real_demo.py        # real_demo.json
python scripts/build_real_results.py     # real_results.json
python scripts/build_real_boundary.py    # real_boundary.json
```

强注入网格在单块 L40 上约需 3 小时；弱注入/负对照约 1 小时。脚本均支持断点续跑（已有 `report.json` 会跳过）。
注意：分布统计型必须使用全参数微调配置（`real_qwen35_radio*.json`），LoRA 下无法把 green token 偏好学进参数。

---

## 5. 版本与校验

- 算法基线：`014b39c`（已合并 Double-I Fisher 精确检验修复及回归测试）；Hub 集成沿用共享仓库代码
- 2026-11-08 工作区修订：统一页面、CLI、Hub 报告与回放数据的判定来源，并补齐 Hub 自动安装及完整 GPU 依赖，详见 `VERSION.txt`；此目录修订尚未重新生成发布 ZIP
- 数据版本：Qwen3.5-4B，2026-11 实验快照
- 校验和：见包根目录 `SHA256SUMS`

---

## 6. 常见问题

| 现象 | 原因与处理 |
|---|---|
| 页面空白或提示“数据未加载” | 必须通过 HTTP 访问；确认 JSON 与 HTML 在同一目录 |
| iframe 高度不合适 | 确认宿主监听了 `webmessage` 的 `webdemo-height`；或固定高度 1200–1800px |
| toolkit 页面能打开但提交失败 | 后端未启动，或 `/api` 未反向代理；检查启动日志与端口 |
| `CUDA out of memory` | 减小 batch size / 最大序列长度；分布统计型需要约 30GB 显存；也可换空闲 GPU |
| 模型加载失败 | 检查 `model.name` 路径、`HF_HOME` 与离线环境变量；确认已下载 Qwen3.5-4B 完整权重 |
| 分布统计型总是未检出 | 使用全参数微调配置；LoRA 无法学习足够的 green token 偏好 |
| 端口被占用 | `start_toolkit.sh` 会自动尝试后续端口，以日志输出为准 |

---

## 7. 许可与说明

- toolkit 代码以 MIT 许可发布，仅用于教学与研究；
- 语料为模板 + 固定随机种子生成的合成文本，不含真实机构或个人数据；
- Qwen3.5-4B 的使用请遵循模型自身的许可证；
- 页面中的实验结论对应特定模型、数据规模和注入参数，不应直接外推为方法在真实部署条件下的性能。

---

## 8. 接入 TrustLLM hub（第二章 · 数据集水印）

本包已接入仓库根的集成前端 `hub/`（`http://127.0.0.1:8680`）：hub 总览页选第二章进入工作台，
公共参数（模型 / 设备 / seed）设置一次即可；交互实验台经 `/proxy/datamark/` 同源反代嵌入。

```text
chapter.yaml           hub 清单（端口 8785，前端 autostart）
serve/server.py        章节前端服务（纯标准库；读 hub 渲染的 --config，绑定固定端口）
serve/static/          hub 风格实验台页面（功能与 toolkit.html 一致，API 相对路径）
serve/hub_adapter.py   一键执行适配器（python -m serve.hub_adapter，写 result.json 契约）
```

环境安装（首次由 Hub 自动执行，也可手动补装）：

```bash
cd /data3/trustllm/data-watermark-toolkit
bash setup.sh
# 可选 GPU 验收：只做小张量 bitsandbytes 优化器步骤，不加载模型
HUB_CHECK_CUDA=1 bash setup.sh
```

使用自己的统一 YAML 执行一次真实实验（等价 Hub「生成 YAML → 执行」）：

```bash
cd /data3/trustllm/data-watermark-toolkit
conda run -n datamark python -m serve.hub_adapter \
    --config <hub 会话目录>/config.yaml --output-dir <输出目录>
```

说明：

- 工作台抽屉参数（方法 / ρ / 微调方式 / epochs / lr）与前端实验台共用同一套
  `datamark.real` 实现；`token_statistics` 仍会自动切全参数微调。
- hub 顶栏的「公共模型」即实验底座模型：HF 仓库名需在实验台关闭「离线加载」，
  本地路径则全程离线读取。
- 独立部署（`bash toolkit/scripts/start_toolkit.sh`）与 Hub 接入共用 Toolkit；安装器的同一份实现位于 `toolkit/scripts/setup_env.sh`，原工程对应 `scripts/setup_env.sh`。

自动安装声明位于 `chapter.yaml`：

```yaml
setup:
  conda_env: datamark
  script: setup.sh
  timeout: 7200
```

可覆盖项：`HUB_CONDA_ENV`（环境名）、`HUB_PYTHON_VERSION`（默认 3.11）、`HUB_CONDA_BIN`（conda 可执行文件）、`HUB_TORCH_VERSION`、`HUB_TORCH_INDEX_URL`、`HUB_TORCH_EXTRA_INDEX_URL`（默认官方 PyPI；设空禁用）、`HUB_TORCH_REQUIREMENTS_FILE`、`HUB_REQUIREMENTS_FILE`、`HUB_CHECK_CUDA=1`。完整部署默认面向 Linux x86_64/NVIDIA GPU；CPU 使用应显式选 `device=cpu`、`dtype=float32`。模型可在 CPU 加载不代表当前前端的全参数/8bit 优化器路径已通过 CPU 训练验收。

Hub 当前只判断环境名是否存在，已有环境会跳过脚本，依赖补装须手动运行；首次安装失败但已创建环境时，也应修复原因后手动重跑 `bash setup.sh`；若服务已经 ready，也会直接复用。安装脚本遇到不可写的既有环境时会报出其实际路径，避免误装入另一套同名环境。Hub 使用自定义绝对 `conda_bin` 时，应在 Hub 启动环境设置同值的 `HUB_CONDA_BIN`，使检查、安装和启动使用同一个 conda。修改清单后由 Hub 下次重载识别。

安装阶段不下载模型权重；实验运行时使用 Hub 公共模型配置，本地路径离线加载，HF 仓库按显式在线设置下载。安装自检不加载真实模型；`HUB_CHECK_CUDA=1` 只验证 CUDA 小张量与 bitsandbytes 优化器步骤。


### Hub 双模式页面（2026-11-08）

打开 `/proxy/datamark/` 默认进入「预设回放」，从固定的历史快照读取五种方法、强/弱注入及负对照的结果，不加载模型或提交训练。「实时模型」保留原来的训练、日志、停止和报告接口。切换模式只隐藏面板，保留方法、参数、回放条件与正在运行的任务。

布局按「选择模式 → 选择方法 → 受保护数据 → 参数 → 输出与检测结果」组织；窄屏保持相同顺序。数据材料与说明随所选方法更新。实时状态中的「服务就绪 · 按需加载」表示接口可用，模型仅在提交任务后加载。回放的判定、统计阈值和图表统一使用 α=1%。实时模式在「参数设置」中提供显著性水平 α，默认 0.01；输入需满足 0<α<1，随本次请求写入 audit.fpr 并用于检测计算。历史实时报告按当次实验的 α 展示。

本机可选的 `runtime.local.json` 用于临时选择解释器：`{"python":"/absolute/path/to/python"}`。`serve/server.py` 与 `serve.hub_adapter` 在重依赖导入前切换，环境覆盖层会被清理。`DATAMARK_PYTHON` 优先于该文件；设为空字符串则禁用选择。未配置时沿用调用者 Python。该文件属于部署配置，已忽略，不纳入可移植校验清单或发行 ZIP。环境更新后应由环境所有者禁用此配置并仅重启本章，核对 `/api/meta` 的实际解释器和依赖版本。

### 模型生命周期（2026-11-10）

本章沿用公共 `MODEL_LIFECYCLE.md` 的**方案 A：轻服务 + 每次真实实验独立子进程**。规范现状表已将 `data-watermark-toolkit` 列为达标；本次补齐状态接口、退出清理和回归测试，不改为常驻模型服务。

- 服务启动、健康检查、配置读取、预设回放和历史报告查看均不加载权重，也不派发实验 worker。
- 只有提交真实实验后，独立的 `datamark.real.cli` 子进程才加载底座，完成水印构造、训练和检测。服务进程只保存任务信息和文件路径，不持有模型、LoRA 或优化器。
- 同一服务的真实实验串行执行。每次实验都冷加载模型；结束或异常退出后，由进程退出回收该次模型及派生对象的显存，不依赖空闲计时器。
- 「停止实验」会终止该任务的进程组并等待退出；服务收到退出信号时同样清理尚在运行的 worker。它不会停止其他章节或其他用户的进程。
- 已受理实验是服务端后台任务，通过任务号轮询，不使用绑定浏览器连接的 SSE。切换模式、刷新或关闭页面不会取消已受理任务，重新打开后可恢复状态；需要取消时使用「停止实验」。提交响应尚未成功送达而连接中断时，服务回收此次新建的 worker。

`GET /api/model/status` 返回模型生命周期状态，`service_mode` 固定为 `"worker"`。其中 `loaded: false` 表示**服务进程不驻留权重**，不表示正在运行的实验子进程没有加载模型；是否存在真实运行由 `worker_running` 单独表示。`model`、`device` 和 `dtype` 用于识别对应配置。前端在真实运行结束或停止后立即刷新此状态。

Hub 批量执行适配器本身是一次性进程，退出即释放资源。`toolkit/scripts/start_toolkit.sh` 启动统一的 `serve/server.py`，独立和 Hub 服务均按次加载模型，停止时清理子进程。

从章节根目录执行生命周期回归测试：

```bash
python -m pytest serve/tests/test_model_lifecycle.py -q
```

自动化用例使用替身 worker 检查轻量请求、串行约束、正常/异常退出和停止清理，可在无 GPU 环境执行。GPU 部署还应使用已下载的小模型进行验收：服务空闲及只访问轻量接口时显存保持基线；真实调用时增长，完成、失败或停止后回落到基线（允许约 ±100MB）；再次提交能够启动新的实验。用 `nvidia-smi` 按本服务与 worker 的 PID 观察，避免将同卡其他任务的显存算入本章。进程级测试不替代这项 GPU 实测。
