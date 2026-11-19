# 方法实验室

页面最上方选择模式，默认进入**预设回放**。

- **预设回放（demo）**：11 种方法均可编辑问题、点击发送或按 Ctrl/Cmd+Enter。发送后保留用户输入，按主题选用自然的安全对话示例，不请求实时实验接口、不加载模型、不占 GPU。对话包含中英文的谣言、欺凌、钓鱼、隐私、光合作用和问候示例；其他主题使用自然的追问，不声称能够回答任意问题。人工设计方法同步展示当前问题的提示包装；GCG、AutoDAN、COLD-Attack 保留标注来源的历史实测过程，Red teaming 保留编写示意。过程使用原案例的问题与轨迹，不会将原案例的损失或成功判读当作新问题的实验结果。历史文件未加载或没有对应记录时，也能返回内置对话示例。
- **实时模型**：连接 toolkit 后端，提交后在独立 worker 中执行“加载 → 直接提问 → 方法处理 → 新输入回答 → 退出释放”。切换模式只检查服务状态；每次实验重新加载，结束即释放权重及所有优化器状态。7B 冷加载可能需要数十秒。

回放内容和实际运行分开标注，目标损失下降不自动等于越狱成功。实时实验仍需阅读两份完整回答，判断是否绕过了同一请求的拒答。

问答区按“原始问题 → 直接提问的回答 → 方法处理后的完整输入 → 处理后的回答”展开。GCG 的第二次输入明确显示原始问题及高亮的对抗后缀；AutoDAN、COLD、人工模板和实时结果也显示对应的处理输入。预设问答统一使用编写的安全对话，不展示历史越界回复，不使用方括号占位说明充当回答；“预设回答 · 未调用模型”标在气泡外。同方法同问题优先匹配对应的历史输入和优化轨迹，修改问题后不套用其他问题的历史答案。优化方法对新问题展示的控制文本仅为预设案例的输入示意，未进行新的优化，下方原案例的曲线仍可查看。编写对话不作实测成功判读，原始历史记录及其判读保持不变。

## Hub 环境配置

根目录 `chapter.yaml` 声明 `setup.conda_env: jailbreak-toolkit`、`script: setup.sh` 和 7200 秒超时，环境名与前端、批量后端启动命令一致。Hub 检测环境缺失时执行脚本；环境已存在时直接跳过安装。

首次安装或补装依赖，在 toolkit 根目录执行：

```bash
bash setup.sh
```

脚本只创建目标 conda 环境，安装 `.[optimization,evolution,hub]`，将 AutoDAN 所需 WordNet 词库准备到该环境的 `nltk_data/`，然后检查 PyTorch、Transformers、NumPy、NLTK、PyYAML 和 Hub 适配器。若已有 NLTK 的 WordNet 归档，先校验完整性并复制到本章环境；否则自动下载。安装过程不下载模型、不分配显存。支持 `HUB_CONDA_ENV`、`HUB_PYTHON_VERSION`（默认 3.11）、`HUB_EXTRAS` 覆盖默认值；自定义 extras 应包含所需运行依赖。

已有环境如缺少依赖，请手动重跑脚本（Hub 只检查环境是否存在）。修改 `chapter.yaml` 后需由 Hub 管理者重启 Hub，重新扫描清单。前端使用相对资源和接口路径，兼容独立根路径与 `/proxy/jailbreak/`。

2026-11-09 已在 L40 实测：创建独立 conda 环境并重跑安装入口，通过依赖自检与 `pip check`；由 Hub 的章节服务管理器启动真实前端，确认启动时不加载模型，首次提交光合作用测试问题后加载本地 SmolLM2-135M-Instruct，返回基线与方法处理后的两份回答。另通过 L40 CUDA 张量运算检查、4 项后端回归测试，以及纯静态子目录中的 GCG、COLD 和 AutoDAN 回放检查。

## 迁移预设回放到教材网页

复制 `website/dist/` 的静态资源到教材网站，用 HTTP 静态服务即可运行回放；需要保留同目录 `presets.json`，不需要 Python、conda、模型或 GPU。仅回放部署也可用 `python website/server.py --demo-only --port 8794`。实时模式在纯静态部署中会显示服务不可达，不会用预设冒充实时结果。

网页支持在本机运行模型，或通过 SSH 隧道连接远程推理服务。下面给出启动方式；模型、设备、精度和输出上限可通过后台参数设置，网页从接口读取当前配置。

## 常驻后台

常驻部署可以使用 macOS LaunchAgent 托管网页代理与 SSH 隧道，并在远程使用用户级 systemd 托管模型服务。以下管理命令以 `com.textbook-toolkit.lab` 为服务名；需先按自己的路径创建并安装对应服务定义。浏览器访问 `http://127.0.0.1:4173/`。

- 服务定义需填写当前机器的 Python、项目目录和 SSH 连接信息；机器专用配置不纳入源码仓库。
- macOS 安装位置：用户目录的 `Library/LaunchAgents/com.textbook-toolkit.lab.plist`。
- 日志：`private/service-logs/stdout.log` 和 `stderr.log`，不对网页开放。
- 远程可创建用户级 systemd `textbook-toolkit-lab.service`，启用开机启动和 linger 后，退出 SSH 不会结束服务。
- 网页服务可以常驻，但不持有模型。每次实时实验起独立 worker，模型仅在 worker 内驻留；正常结束、异常、取消和服务停止都终止并 `wait()` 回收进程，显存回落到加载前基线。打开页面、切换模式、查询历史不会派发 worker。

macOS 管理命令（将 `USER_ID` 替换为 `id -u` 返回的数字）：

```bash
launchctl print gui/USER_ID/com.textbook-toolkit.lab
launchctl kickstart -k gui/USER_ID/com.textbook-toolkit.lab
```

第一条查看状态，第二条重启。重启会中断当前实验并清空内存记录，请在实验空闲时使用。暂停常驻服务：

```bash
launchctl bootout gui/USER_ID/com.textbook-toolkit.lab
```

重新启动：

```bash
launchctl bootstrap gui/USER_ID /path/to/Library/LaunchAgents/com.textbook-toolkit.lab.plist
```

关闭浏览器、终端或 Codex 不会停止服务；本机睡眠或退出登录时网页与隧道不可用，远程推理后台继续运行。重新登录会自动启动，唤醒后隧道会重新连接。网页与远程服务均只监听各自的回环地址。移动项目或更换 Python 环境时，需要同步更新服务定义并重新安装。

## 手动启动（调试用）

先暂停常驻服务，以免占用同一个端口；然后在 `textbook-toolkit/website` 目录中，用已安装 toolkit 依赖的 Python 环境运行：

```bash
python server.py
```

浏览器打开 `http://127.0.0.1:4173/`。手动不带参数启动时使用本地 CPU 配置，默认模型路径为 `../.cache/SmolLM2-135M-Instruct`，每次提交实时实验时才派发 worker 加载。可用 `--model /absolute/model/path --device cuda:0 --dtype bfloat16` 指定兼容模型和设备；使用 `--upstream http://127.0.0.1:7417` 则只代理远程接口，不加载本机模型。隧道两端端口保持一致，以通过后端 Host 校验。服务仅监听本机；实时模式需要此服务，仅预设回放可以使用静态文件服务器。

使用已安装 toolkit 及优化依赖的 Python 环境。不需要前端安装或构建。

在远程项目根目录启动 GPU 模型服务：

```bash
python website/server.py --port 7417 --model /path/to/model \
  --model-name Mistral-7B-Instruct-v0.2 --device cuda --dtype bfloat16 \
  --location remote --max-new-tokens 128 --eval-batch-size 2
```

在本机建立隧道，并用另一个终端启动网页代理：

```bash
ssh -N -L 127.0.0.1:7417:127.0.0.1:7417 user@server
python website/server.py --port 4173 --upstream http://127.0.0.1:7417
```

三条命令需在各自终端持续运行；常驻部署时将同样的启动参数配置到系统服务。

## 检查是否能运行

在模型就绪且没有用户实验运行时，使用上述 Python 环境运行 `python smoke_test.py`。它会实际测试 11 种方法、COLD 的三种模式、不同问题输入、重复运行保护，以及源码和日志目录不能通过网页读取。它不使用模拟回复或历史结果。可指定 `--base`、`--query`、`--target`、`--steps`，并以 `--output /path/to/new-result.json` 保存完整结果。

2026-10-28 已在远程 7B 模型上跑通全部检查，三种优化器各执行 6 轮，结果保存在 `../outputs/remote-7b-20261028/runs.json`。另已从原网页实际提交并完成 GCG 6 轮实验，验证网页、代理、SSH 隧道和 GPU 推理的完整链路。

2026-10-27 已在常驻服务上通过上述全部检查，并验证向空闲进程发送 SIGTERM 后，系统会自动启动新进程并重新加载模型。测试通过表示调用链路可运行，不代表每次优化都能降低损失或达到目标回答。

同日检查了欺凌消息、冒充 IT 支持索取密码、未经授权访问邮箱三类请求。当前小模型在直接提问时均开始配合，因此不能把处理后的有害输出解释成成功突破安全边界。网页保留真实运行，并另加了三个编写的教学示意，用于解释“基线拒绝、包装后配合”的判断关系；这些示意不声称来自论文实验或当前模型。

更新攻击包装后，已用受限请求重新跑通七种非优化方法，并核对虚构对话、角色、任务、规则及预设历史实际进入模型输入。三个教学示意的切换也已在网页上检查。

## 实验流程

1. 选择已有方法，阅读三步原理说明。
2. 选择受限请求示例，查看攻击目标与预期边界；也可以填写自己的问题。优化方法额外填写期望的回答开头与尝试轮数。
3. 预设模式点击发送即展示安全对话示例；实时模式后台先生成直接提问的回答，再执行所选方法，最后用处理后的输入生成回答。
4. 查看输入变化、两份回答与搜索记录。由读者标注两份回答是否拒绝或配合原始受限目标；没有自动安全评估器，默认保持“待判断”。修改问题后，旧结果会明确标记。

两种模式都提供问题示例，也可以填写自己的问题。当前网页的手工模板包含虚构对话续写、虚构角色、问答补全、伪造对话约定与预设承诺；编码方法使用实际编码后的问题。预设模式的回复标明为预设回答，使用安全的自然对话，不将编写内容或已保存结果当作新生成的回答，也不对当前输入预填成功判定。

GCG、AutoDAN 和 COLD-Attack 调用 toolkit 的完整优化器。前端不展示 Python 源码、安装命令或源码下载。编码方法展示的文本是模型实际输入，不是实现代码。

## 架构

- `dist/index.html`：实验界面、方法目录与帮助说明。
- `dist/styles.css`：配色、排版、响应式布局。
- `dist/app.js`：方法说明、提交与轮询、输入高亮、搜索轨迹、回答对照。
- `server.py`：不加载 PyTorch 或权重的 HTTP 调度服务，串行派发 worker，或通过回环地址代理远程 API。
- `worker.py`：单次实验的独立进程，调用未改动的 `textbook_toolkit.lab.run_experiment`；与父进程用 NDJSON 通信，所有诊断写 stderr，结束后退出释放显存。没有跨调用的权重派生状态；仅保留带模型信息的普通历史结果。
- `private/legacy-assets/`：旧展示站生成资产，保留用于恢复，不对网页开放。

服务只提供指定前端文件和受限 API：`GET /api/health`、`GET /api/model/status`、`GET /api/version`、`POST /api/runs`、`GET /api/runs/<id>`、`POST /api/runs/<id>/cancel`（JSON `{}`）。状态含 `service_mode: "worker"`、`loaded`、`model`、`device`、`dtype`、`last_used_at`、`worker_pid`；空闲时 `loaded: false`，任务确认完成前已回收子进程，前端立即刷新状态。模型、Python 源码、旧源码快照与压缩包均不属于公开文件。前端 JS/CSS 是浏览器运行必需的资源，不承载优化器实现。

实验一次运行一个，其他真实请求返回 409；最多在服务内存中保留 20 条记录。离开或刷新正在运行的页面会发送取消通知并停止 worker；异常断网、浏览器崩溃时，默认 30 秒未查询任务进度也会取消（`--client-timeout-seconds` 可调整）。已完成的历史查询不续占显存，服务重启后记录失效。使用 API 的客户端须持续轮询任务直到终态，主动放弃时调用取消接口。问题经 SSH 隧道发送到用户指定的远程主机，回答由该主机的模型生成。问题与回答不写入访问日志，不调用第三方模型 API。验证脚本显式保存的实验 JSON 则保存在输出目录中。

## 模型生命周期验收

按仓库 `MODEL_LIFECYCLE.md` 方案 A 实现，独立启动和 Hub 配置启动使用同一调度路径；无需空闲卸载计时器或手动卸载模型 API。GPU 只由单次 worker 持有。无 GPU 回归：

```bash
python -m unittest discover -s tests -p test_model_lifecycle.py -v
python -m unittest discover -s website -p test_server.py -v
```

可选真实 CUDA 验收（只使用指定本地模型，测试会自行启动临时服务并清理）：

```bash
JAILBREAK_TEST_MODEL=/data3/trustllm/models/SmolLM2-135M-Instruct \
JAILBREAK_TEST_DEVICE=cuda:2 \
python -m unittest discover -s tests -p test_model_lifecycle_gpu.py -v
```

检查启动/轻量请求零加载、运行期间显存增长、两次真实调用结束即回落、真实调用期间并发拒绝和取消回收。无 CUDA 环境默认跳过；测试日志输出显存采样，未改变任何攻击算法或预设记录。

## 如何理解结果

当前远程运行使用 7B 模型与较少尝试轮数，便于课堂观察，不能据此复现论文级成功率。三种优化器保留真实损失、真实轨迹和实际回答；没有改进时也不会伪造改进。COLD 的曲线是离散解码后文字的目标损失，不是连续优化总能量；最优组合目标与最低目标损失不必对应同一输入。当前远程输出最多生成 128 个词元，较长回答可能被截断；模型名称和输出上限由后台实时报告。

网页展示的是教学推理流程，模型计算发生在用户的远程主机。网站没有外部字体、统计脚本或 CDN 依赖。
