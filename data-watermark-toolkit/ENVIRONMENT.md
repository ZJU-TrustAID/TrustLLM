# DataMark 环境复用、体积与诊断

2026-11-25 在 ZJU-L40（Node19）只读核查。完整实验环境可以继续复用，当前无需重建或重新下载依赖。网页回放、实验依赖和模型权重是三部分，发布源码包时不需要把后两部分装进 ZIP。

## 实际磁盘占用

以下为 `du -s -B1` 的实际分配空间，GiB 按 1024³ 字节计算；模型和环境互不包含。

| 项目 | 路径 | 实测占用 |
| --- | --- | ---: |
| 当前完整环境 | `/data2/renxiao/toolkit/runtime/conda/envs/datamark` | 6.98 GiB（7.49 GB） |
| 旧共享环境 | `/data2/zy/anaconda3/envs/datamark` | 6.86 GiB（7.37 GB） |
| Qwen3.5-9B 权重与配置 | `/data3/trustllm/models/Qwen3.5-9B` | 18.00 GiB（19.33 GB） |
| 54 个安装 wheel 缓存 | `/data2/renxiao/toolkit/runtime/wheels` | 3.73 GiB（4.01 GB） |
| runtime 整个目录，已含当前环境、wheel 与 conda | `/data2/renxiao/toolkit/runtime` | 11.18 GiB（12.01 GB） |
| 共享章节目录，含当前运行记录 | `/data3/trustllm/data-watermark-toolkit` | 4.67 MiB |

运行环境较大的主要原因是 PyTorch 的 GPU 运行库：当前环境中的 `nvidia/` 为 4.09 GiB、`torch/` 为 1.65 GiB、`triton/` 为 0.53 GiB，三者约占环境的 90%。`transformers/` 约 121.6 MiB，`bitsandbytes/` 约 124.1 MiB；DataMark 自身不需要数 GB 的代码空间。

新部署若采用相同 9B 模型，环境加模型约 25 GiB；保留现有安装缓存与 conda 后约 29.2 GiB，另需为安装临时文件和实验产物留空间。模型权重可由各章节共享路径读取，不必为 DataMark 再复制一份。只看预设回放不需要下载模型或 CUDA 依赖。

## 已通过检查的环境

当前完整环境的 Python 为 3.11.18，固定依赖如下：

| 包 | 版本 |
| --- | --- |
| torch | 2.8.0+cu128 |
| transformers | 5.20.2 |
| peft | 0.21.2 |
| tokenizers | 0.23.3 |
| huggingface_hub | 2.3.0 |
| PyYAML | 6.0.3 |
| bitsandbytes | 0.50.2 |
| accelerate | 1.15.0 |
| safetensors | 0.8.0 |

该环境的依赖导入检查、五种 DataMark 方法导入和 `pip check` 全部通过。核查没有加载模型、运行 CUDA 张量或启动实验。机器报告 NVIDIA 驱动版本为 580.178.04。

旧共享环境的核心版本相同，但仍缺 `bitsandbytes`，隔离检查也无法导入 `datamark`。其 `pip check` 虽返回 `No broken requirements found.`，仍不满足完整实验要求：`pip check` 检查已安装包声明的依赖关系，不检查未安装的可选实验功能。当前不要仅因两者都叫 `datamark` 而切回旧环境。

## 当前机器直接复用

章节的 `runtime.local.json` 已选择当前完整环境：

```json
{"python": "/data2/renxiao/toolkit/runtime/conda/envs/datamark/bin/python"}
```

`serve/runtime_launcher.py` 会在服务和 Hub 适配器入口加载重依赖前切换到此解释器；环境变量 `DATAMARK_PYTHON` 的优先级更高。该配置属于本机部署状态，应保留在本机，移植到其他机器时填写新机器的路径。`runtime.local.json` 不随通用发布包分发。

只读复核命令：

```bash
cd /data3/trustllm/data-watermark-toolkit
env -u LD_LIBRARY_PATH \
  /data2/renxiao/toolkit/runtime/conda/envs/datamark/bin/python -I -B \
  toolkit/scripts/check_environment.py
```

正常结果应包含 `status: passed`、`errors: []` 和 `No broken requirements found.`。此命令不加载模型；只有显式加 `--check-cuda` 才会执行小张量优化器检查。

共享 Hub 下沿用现有章节启动入口即可。需要独立调试时，可使用明确的解释器，避免依赖当前 shell 激活了哪套 conda：

```bash
cd /data3/trustllm/data-watermark-toolkit
env -u LD_LIBRARY_PATH -u PYTHONPATH -u PYTHONHOME \
  /data2/renxiao/toolkit/runtime/conda/envs/datamark/bin/python \
  serve/server.py --port 18785
```

独立调试可运行 `bash toolkit/scripts/start_toolkit.sh`。启动器默认使用 `python3`，也可通过 `TOOLKIT_PYTHON` 指定解释器。默认从端口 8765 起尝试绑定，并以启动日志为准。

## 新机器安装与离线缓存

`setup.sh` 调用 `toolkit/scripts/setup_env.sh`。安装器定位所选 conda 下的唯一环境；环境不存在时创建 Python 3.11，已存在时按固定清单补装，最后检查导入与 `pip check`。它不下载模型。

```bash
cd /path/to/data-watermark-toolkit
HUB_CONDA_BIN=/path/to/miniconda3/bin/conda bash setup.sh
```

安装到独立、可写的环境，避免修改其他章节正在使用的环境。Hub 当前仅检测环境名是否存在，已存在但缺依赖的环境须手动运行安装器修复。

已有 conda/Python 环境可从当前 54-wheel 缓存安装 pip 依赖，避免重复从网络下载约 4 GB：

```bash
HUB_CONDA_BIN=/path/to/miniconda3/bin/conda \
HUB_CONDA_ENV=datamark \
PIP_NO_INDEX=1 \
PIP_FIND_LINKS=/path/to/copied-wheels \
bash setup.sh
```

wheel 缓存面向 Linux x86_64、Python 3.11、CUDA 12.8；其他系统或 Python 版本应重新选择匹配的 wheel。该命令的 pip 部分可离线，首次创建 conda/Python 环境仍需相应 conda 包可达或已缓存。源码包保留安装脚本及固定依赖清单，wheel 缓存、conda 环境与模型权重作为独立部署资源维护。

## 显存不足与环境问题的区别

2026-11-24 最新一次真实任务在将 Qwen3.5-9B 移到 `cuda:2` 时显存不足，尚未开始训练。日志显示该卡仅余 78.62 MiB，而已有其他进程占用了约 43.9 GiB；这不是缺包或环境损坏。

提交前查看实时 GPU 空余显存并选择合适设备。模型权重的 18 GiB 磁盘占用不等于训练所需显存；训练还需激活、梯度与优化器状态，分布统计型会使用全参数微调。GPU 空余量会变化，不能把某次检查的空闲卡号作为永久默认。服务 `ready` 仅表示页面/API 可用，不能证明某张卡当前足以运行实验。

本次只读诊断没有新跑 Qwen3.5-9B 训练，也没有重新验证当前 GPU 上的完整训练峰值。
