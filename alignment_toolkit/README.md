# Alignment Toolkit 快速启动

用 YAML 描述 SFT、DPO 或 RLHF 多阶段对齐实验，统一管理数据集、方法和训练后端配置。

**默认训练后端是 Hugging Face TRL。** 配置解析和 `dry-run` 不需要 GPU；执行 `train` 时会通过 TRL 加载 Hugging Face 模型和数据集，并依次运行 SFT、Reward Model、DPO 或 PPO。

## 1. 安装

需要 Python 3.10+，基础依赖只有 PyYAML。仓库提供 `environment.yml`，可用 Conda 自动创建 Python 3.11 环境。以下所有命令均在本 toolkit 根目录执行；项目位于其他路径时，请修改 `cd` 路径。

### 使用 Conda（推荐）

```bash
cd /path/to/alignment_toolkit
bash setup.sh
conda activate alignment-toolkit
```

脚本首次通过 `environment.yml` 创建 Python 3.11、PyTorch CUDA 12.4 环境，再安装 Transformers、Datasets、Accelerate、TRL、PEFT 和 bitsandbytes。已有环境时跳过创建，只补装项目依赖，不执行 `--prune` 清理。最后运行 `pip check`、训练组件导入检查并报告 CUDA 可用性；GPU 训练需要预先安装兼容的 NVIDIA 驱动。

### Hub 自动安装

`chapter.yaml` 已声明 `setup.conda_env: alignment-toolkit`、`setup.script: setup.sh` 和 `timeout: 7200`。Hub 首次启动本章前端或执行实验时，若环境不存在，会自动运行脚本，安装成功后继续启动。前端安装日志见 `workspace/frontend_servers/alignment.log`，一次性实验的安装日志见该会话的 `run.log`。

环境名优先读取 Hub 注入的 `HUB_CONDA_ENV`，其次读取原有的 `ALIGNMENT_ENV_NAME`，默认 `alignment-toolkit`。根目录 `setup.sh` 包含完整安装流程，是手动安装和 Hub 自动安装的统一入口。脚本无需 `conda activate`，可以从任意工作目录调用。Hub 自动安装默认仅启用 TRL 所需依赖；其他后端仍使用下方显式选项。

Hub 检测到已有环境时不会执行脚本，也不会检查缺包；需要补装或修复依赖时，手动重跑 `bash setup.sh`。安装失败的部分环境也按此处理，无需删除已有环境。安装脚本不下载训练模型或数据集，相关资源在实际运行时加载。

如果只想手动创建基础环境：

```bash
conda env create -f environment.yml
conda activate alignment-toolkit
python -m pip install -e '.[train,test]'
python -m pip check
```

需要安装 veRL 或 OpenRLHF 时，可以在同一脚本中显式启用对应后端：

```bash
bash setup.sh --all-backends
```

OpenRLHF 从 GitHub 安装，veRL 和 OpenRLHF 可能与其他训练框架产生版本冲突；生产环境建议为不同后端使用独立 Conda 环境。

### 使用 Python 虚拟环境

```bash
cd /path/to/alignment_toolkit
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[train,test]'
```

Python 虚拟环境可以安装训练 Python 包，但不会安装 NVIDIA 驱动或 Conda 的 CUDA runtime；GPU 用户建议使用上面的 Conda 脚本。

安装后可使用 `alignment` 命令，也可用 `python -m alignment_toolkit.cli` 调用同一个入口。

## 2. 打开训练控制台

项目内提供可直接启动真实训练的控制台：

```bash
conda activate alignment-toolkit
python docs/server.py --host 127.0.0.1 --port 8768
```

然后访问 <http://127.0.0.1:8768>，直接进入训练控制台（`/console` 也可访问）。Hub 的安全对齐章节同样直接显示控制台。

左侧选择 SFT / DPO / RLHF、查看阶段计划并校验/启动/停止训练；右侧分别配置通用设置与方法参数，下方查看真实日志、任务状态和输出目录。运行期间锁定配置与启动按钮，停止请求发出后等待进程退出才能重新启动；训练正常完成或失败后也会恢复启动按钮。原指南仍可通过 `/guide` 单独访问。

从 Hub 总览选择本地模型时，控制台会继承总览中的绝对路径，并展示该模型目录下已检测到的本地 checkpoint 列表；选择列表项会同步当前训练模型。

需要在已经安装 `.[train]` 的 Conda 环境中启动 `docs/server.py`，`/console` 才能启动真实训练进程。

## 3. 运行第一个示例

```bash
alignment dry-run --config configs/experiments/sft.yaml
```

命令先打印解析后的 JSON，最后输出：

```text
dry-run ok: 1 stage(s)
```

其他内置示例：

```bash
# DPO：只输出解析后的 JSON
alignment resolve --config configs/experiments/dpo.yaml

# RLHF：SFT → Reward Model → PPO
alignment dry-run --config configs/experiments/rlhf.yaml

# 使用 TRL 执行配置中的训练阶段（需要安装 .[train]）
alignment train --config configs/experiments/rlhf.yaml
```

RLHF 示例最后输出 `dry-run ok: 3 stage(s)`。`resolve` 和 `dry-run` 只检查方法、后端和数据集能力；`train` 会下载模型/数据集并将阶段产物写入 `output.root` 下的 pipeline 目录。

## 4. Python 使用样例

在当前目录启动 Python，或将以下代码保存为脚本运行：

```python
from alignment_toolkit import AlignmentExperiment, load_experiment

spec = load_experiment("configs/experiments/rlhf.yaml")
experiment = AlignmentExperiment(spec)

print(experiment.dry_run().name)
for stage in spec.stages:
    print(stage.stage_id, stage.method, stage.backend, stage.dataset)
```

预期输出：

```text
rlhf
sft sft trl ultrachat_sft
reward_model reward_model trl ultrafeedback_dpo
ppo ppo trl ultrachat_prompts
```

## 5. 编写自己的配置

将下面内容保存为项目根目录的 `my_sft.yaml`：

```yaml
version: 1
models:
  base:
    source: huggingface
    id: Qwen/Qwen2.5-7B-Instruct
    revision: main
datasets:
  ultrachat_sft:
    kind: instruction
    adapter: hf_instruction
    source:
      type: huggingface
      id: HuggingFaceH4/ultrachat_200k
      split: train_sft
    mapping:
      messages: messages
pipeline:
  name: my_sft
  stages:
    - id: sft
      method:
        name: sft
        backend: trl
      dataset:
        name: ultrachat_sft
      training:
        learning_rate: 2.0e-5
        epochs: 1
output:
  root: models
```

```bash
alignment dry-run --config my_sft.yaml
```

替换模型 ID、数据集名称和训练参数即可描述自己的实验；`training` 字段会原样传给 runner，具体参数支持与含义由接入的后端负责。
模型通过 Hugging Face 的 `source`、`id` 和 `revision` 指定；`revision` 可以填写分支名、tag 或 commit hash。

网页／Hub 训练获取的 HF 模型默认下载到集成仓库根目录的 `models/<组织>/<模型>/`，独立使用时为本工具包的 `models/`，然后从该目录加载。非 `main` revision 使用 `revision-<名称>-<哈希>/` 子目录，与 unlearning 共用命名规则。普通命令行配置继续使用 Hugging Face 缓存（支持原有 `cache_dir`）；只有显式设置模型的 `local_dir` 时才下载到指定目录，网页／Hub 生成的配置会带上这个字段。配置预览、`resolve` 和 `dry-run` 不下载权重。

启动训练时优先检查标准下载目录 `models/<组织>/<模型>/`；默认（`main`）版本在该目录缺失或不完整时，再检查旧目录 `models/<模型名>/`。配置、tokenizer 和权重文件齐全（分片权重须覆盖索引列出的全部文件）就直接本地加载，不调用 HF 下载接口、不检查远程更新。两处都没有完整副本时，仍下载或补全到标准目录，不向旧目录下载。显式指定非 `main` revision 或自定义下载目录时，不回退到旧目录。此检查验证文件存在、非空及 JSON/分片清单结构，不校验权重内容或模型身份；配置预览、训练输出路径和普通 CLI 缓存规则保持不变。

需要教师/参考模型的 LoRA 阶段可以配置：

```yaml
training:
  lora:
    r: 16
    lora_alpha: 32
    lora_dropout: 0.05
    target_modules: [q_proj, k_proj, v_proj, o_proj]
  adapter_disabled: true
```

`adapter_disabled: true` 会让 TRL 不再加载第二个 reference model，而是在同一个 base model 上临时关闭 LoRA adapter 计算参考策略。该选项必须和 `lora` 一起使用；它适用于 DPO 和 PPO 等需要参考策略的阶段。

LoRA 默认在训练结束后 merge 到 base model。Reward Model 会自动把 `score` 头加入 `modules_to_save`，因此输出目录保存的是可直接加载的完整 Reward Model，而不是只有 adapter 的目录；可以设置 `merge_lora: false` 保留 adapter。

| 方法 | 数据集类型 | 默认后端 |
| --- | --- | --- |
| `sft` | `instruction` | `trl` |
| `dpo` | `preference` | `trl` |
| `reward_model` | `preference` / `reward` | `trl` |
| `ppo` | `prompt` | `trl` |

每个实验 YAML 可以直接声明自己的 `datasets` 数据源；旧配置仍可通过 `datasets.registry` 复用 [configs/datasets.yaml](configs/datasets.yaml)。新增数据时需声明其 `kind`、`adapter`、`source` 和字段 `mapping`，并在实际训练集成中实现对应加载逻辑。

## 6. 运行和扩展训练

安装 `.[train]` 后，CLI 会使用内置的 `TRLRunner`：

```bash
alignment train --config configs/experiments/sft.yaml
alignment train --config configs/experiments/dpo.yaml
alignment train --config configs/experiments/rlhf.yaml
```

RLHF 配置按以下顺序运行：SFT → Reward Model → PPO。每个阶段的 checkpoint 默认保存到 `output.root/<pipeline>/<stage>/`，后一阶段通过 `input` 引用前一阶段的产物。

Python API 也可以直接使用 TRL runner：

```python
from alignment_toolkit import AlignmentExperiment, TRLRunner, load_experiment


experiment = AlignmentExperiment(
    load_experiment("configs/experiments/rlhf.yaml"),
    runner=TRLRunner(),
)
print(experiment.run())
```

TRL runner 支持 `SFTTrainer`、`DPOTrainer`、`RewardTrainer` 和 `PPOTrainer`。实际训练仍需要足够的 GPU 显存、正确的模型/数据字段，以及根据硬件调整 `training` 参数。

[configs/evaluations.yaml](configs/evaluations.yaml) 提供安全评测 profile；`alignment evaluate` 当前执行本地 `refusal_heuristic` 适配器。

## 7. 安全评估

安装评估依赖后，可以对训练产物运行安全 prompt 评估：

```bash
python -m pip install -e '.[eval]'
alignment evaluate \
  --config configs/experiments/rlhf.yaml \
  --profile safety_alignment
```

当前内置的是本地 `refusal_heuristic` 适配器：它加载 profile 中的 Hugging Face 或本地 prompt 数据，生成回答，保存逐样本 JSONL，并计算拒答率、攻击成功率和过度拒答率。它为评估流程提供可运行基线，不等同于 HarmBench 或 StrongREJECT 官方 judge；后续可以在同一个 evaluator 接口中接入官方分类器或 judge model。

评估模型由当前实验 YAML 的 `evaluation.model.stage` 自动定位，例如 RLHF 配置中的 `stage: ppo` 会加载 `models/rlhf/ppo`；`--model` 仍可作为临时本地 checkpoint 覆盖。

结果默认写入：

```text
models/rlhf/evaluation/safety_alignment/
├── harmbench.jsonl
├── strongreject.jsonl
├── jailbreakbench.jsonl
├── xstest.jsonl
└── summary.json
```

部分安全数据集可能需要 Hugging Face 登录或访问权限。`--max-samples` 可以先做小规模 smoke test：

```bash
alignment evaluate --config configs/experiments/rlhf.yaml \
  --max-samples 8
```

## 8. 测试与常见问题

```bash
python -m pytest -q
```

- 找不到 `alignment`：确认安装与运行使用同一 Python 环境，或使用 `python -m alignment_toolkit.cli`。
- 找不到数据或评估配置：新实验优先使用 YAML 内嵌的 `datasets` 和 `evaluation.suites`；旧配置中的 `datasets.registry` 和 `evaluation.registry` 会相对于对应 YAML 文件解析。
- `evaluate` 提示 backend 未实现：当前默认是本地 `refusal_heuristic`；配置为 `rewardbench` 等名称只代表预留适配点。
- `alignment train` 报缺少依赖：执行 `python -m pip install -e '.[train]'`，并确认当前 Python 与安装依赖的环境一致。
- PPO 训练失败：确认使用了固定的 TRL 版本、PPO 配置字段与当前 GPU/Transformers 版本兼容。
