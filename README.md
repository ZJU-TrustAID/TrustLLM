# TrustLLM：可信大模型教材工具包 Hub

为了更好地管理《可信大模型》教材不同章节的配套工具包，我们提供了统一的工具包 Hub。读者可以在同一个页面中一键安装并切换使用各章工具包，统一配置模型和运行设备，查看实验过程与结果。各工具包也支持独立安装，命令行和 Python 接口见各自仓库的 README。

本仓库提供 Hub 程序、章节接入清单和文档。模型权重和外部数据集不随本仓库提供。

## 章节工具包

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

## 安装与启动

Hub 本身不需要 GPU；真实训练、推理的硬件要求见各章 README。

```bash
git clone https://github.com/ZJU-TrustAID/TrustLLM.git
cd TrustLLM
conda create -n hub python=3.11 -y
conda activate hub
python -m pip install -e ./hub
python hub/start.py
```

浏览器打开 <http://127.0.0.1:8680>。选择章节并点击“启动”（部分章节进入时自动启动），Hub 会拉取代码、检查并安装该章 Conda 环境，再启动章节前端。首次安装需要网络，可能耗时较长，页面显示状态与安装日志摘要。环境名和安装内容由各章清单管理。

后续启动复用已有代码和环境。切换工作台不会自动停止其他章节；结束使用后可点击“停止”结束该章服务。各章自身的模型释放策略见对应说明。

## 模型、数据与运行配置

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

远程服务器部署时，在自己的电脑上转发端口，再访问本机 8680：

```bash
# 替换用户名和服务器地址
ssh -N -L 8680:127.0.0.1:8680 USER@SERVER
```


## 更新与开发

Hub 和各章是独立 Git 仓库。更新 Hub 不会自动更新各章；章节提供的一键更新入口更新本章代码。手动更新示例：

Hub 和 HalluLLM 的一键更新会在拉取新代码后，使用当前服务的 Python 环境自动补装依赖，成功后才重启。没有代码更新且没有待重试的安装时，不重复安装。安装失败会返回错误并保留日志（仓库 Git 目录中的 `trustllm-update-dependencies.log`）；再次点击更新可重试，即使代码已拉取完成。单次依赖安装最多等待 30 分钟。安装失败不会自动回滚代码或已经变更的依赖。

```bash
# 在 TrustLLM 根目录执行
git pull --ff-only origin main
python -m pip install -e ./hub

# 更新已安装的 HalluLLM，其他章节依其说明安装依赖
git -C HalluLLM pull --ff-only origin main
bash HalluLLM/setup.sh
```

更新后重启相关服务。开发测试：

```bash
conda activate hub
python -m pip install -e './hub[dev]'
NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost \
  python -m pytest hub/tests
```

完整运行说明见 [Hub 文档](hub/README.md)，发布文件范围见 [发布说明](hub/docs/publishing.md)。`hub/catalog/` 仅存章节清单；克隆成功后以章节仓库中的真实清单为准。新增章节应提供有效的 `chapter.yaml`、安装脚本和可独立运行的前端。

下载、版本检查、一键更新及官网统计的完整关系见[流程说明](hub/docs/toolkit-lifecycle.md)。
