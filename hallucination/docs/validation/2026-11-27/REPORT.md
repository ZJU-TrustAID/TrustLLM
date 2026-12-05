# Hallucination 双模式功能检查与修复

检查日期：2026-11-27（UTC）。范围：`/data3/trustllm/hallucination` 的“预设回放”和“实时模型”，包括可见方法、页面按钮、环境设置、拟合和异常处理。

**结论：修复后，预设模式的 15 种可见方法、实时模式的 16 种方法均已跑通。** 浏览器检查 96 项通过（预设 55、实时 22、交互 15、历史记录/英文实时 4），Python 测试 297 项通过、1 项条件跳过，补充 HTTP 检查 70 项通过。BERTScore 使用本地编码器验证；一键更新仅验证交互，不执行实际升级。外部教材访问存在鉴权限制，见下文。

## 测试环境与证据

- 独立测试服务 `127.0.0.1:19876`，未重启原有服务或修改其他工具包。
- Python：现有 conda `hallucination`，Python 3.11、torch 2.15.0+cu132、transformers 5.22.1；真实 Chromium + Playwright 点击操作。
- 主模型：`/data3/trustllm/models/SmolLM2-135M-Instruct`，`cuda:3`，float32，seed=42，生成上限 16 tokens，抽样 2 条。
- NLI：缓存的 `MoritzLaurer/mDeBERTa-v3-base-mnli-xnli`；句向量/BERTScore：`/data2/zy/models/paraphrase-multilingual-MiniLM-L12-v2`。
- ITI：现有 TruthfulQA parquet，前 8 题，top_k=2、alpha=15；simple 和 official 两种协议均完成拟合，最终全流程使用 official。
- 结果文件：[预设 55 项](preset-results.json)、[实时 22 项](live-results.json)、[交互 15 项](controls-results.json)、[历史记录/英文实时 4 项](history-results.json)、[HTTP 70 项](http-results.json)、[pytest 输出](pytest.txt)。截图：[中文预设](preset-zh.png)、[英文预设](preset-en.png)、[实时工作台](live.png)。
- 复跑说明：[browser-audit.md](../../../tests/web_demo/browser-audit.md)。浏览器测试与新增 Python 回归测试均已保留在 `tests/web_demo/`。

## 全部已检查功能

| 模式 / 分组 | 检查功能 | 最终结果 |
|---|---|---|
| 公共导航 | 预设/实时切换、状态保留、中英文切换、服务状态显示 | 通过；预设中英文各跑一遍完整场景 |
| 预设问答 | “+”问题菜单、三个场景选择、发送、模拟流式回答、历史回答选中/取消 | 通过 |
| 预设白盒 | MTP、LNTP、Token Entropy、EigenScore、Effective Rank | 通过 |
| 预设黑盒 | FActScore、P(True)、CoVe Detector、Exact Match、Cosine Consistency、Semantic Entropy | 通过 |
| 预设缓解 | DoLa、ITI、CAD、CoVe | 通过 |
| 预设参数与结果 | 分类展开/收起、方法选择、可用性禁用、抽样数量、抽样按钮、样本列表、运行按钮、结果标签、词元着色开关、基线/缓解对照、表格和图形 | 通过；共 26 个方法×场景组合，中文/英文合计 52 个 |
| 环境设置 | 折叠/展开、device/dtype/seed、自动同步请求、刷新持久化、本地/HF 来源切换、路径输入 | 通过；真实 seed 跨 worker 重现另有 HTTP 验证 |
| 本地模型和设备 | 本地模型列表、过滤、方向键/Enter 选择、GPU 列表与空闲显存 | 通过；独立启动缺失接口已补齐 |
| 模型校验 | 正确路径、错误路径、HF 仓库格式、辅助模型按方法启用/锁定 | 通过 |
| 实时问答 | 预设问题菜单、自由输入、发送、流式输出、生成长度、空输入提示、忙碌时快捷键保护 | 通过，真实模型推理 |
| 实时白盒 | MTP、LNTP、Token Entropy、EigenScore、Effective Rank | 5/5 通过；表征抽样包含隐藏层 0 |
| 实时黑盒 | P(True)、Exact Match、Response Cosine、Semantic Entropy、SelfCheck n-gram、SelfCheck NLI、SelfCheck BERTScore | 7/7 通过；BERTScore 指定本地 MiniLM |
| 实时缓解 | DoLa、CAD、CoVe、ITI | 4/4 通过；有真实基线、缓解输出和结果记录 |
| 实时参数 | 方法参数输入、未填参数保护、抽样与目标回答配套检查、CAD 缺上下文提示、ITI 缺 probe/数据集提示 | 通过 |
| ITI 拟合 | 数据集读取、simple/official 协议、流式日志、产物写入、路径回填、probe 用于缓解、停止运行、停止后解锁 | 通过；不是模拟拟合 |
| 实时结果 | 多方法结果标签、历史记录目标关联、运行计时/错误显示、样本与谱信息、词元表格 | 通过 |
| 生命周期 | 每次调用结束后 worker 退出，active_runs 回到 0；闲置 stop_fit 返回 false；unload 兼容接口 | 通过；当前架构没有常驻模型，“释放显存”按钮按设计隐藏 |
| 错误恢复 | 空请求返回 400、非法生成长度触发流式错误并结束、下一次生成继续成功 | 通过 |
| 版本相关 | 版本角标、检查版本、更新弹窗、关闭叉号、关闭按钮、遮罩关闭、忽略版本、Releases 链接、更新成功/失败提示与按钮恢复 | 交互通过；更新响应模拟，未执行实际代码升级 |
| 教材链接 | 生成的教材 URL/小节链接与选中方法对应 | 页面链接存在；外部教材站本次匿名访问返回 HTTP 401，正文和锚点跳转不能认定通过 |
| 保留离线 API | 19 种方法、33 个方法×场景组合，中英两种语言 | 66 次真实 HTTP 调用通过，包含页面隐藏的 CAA 与三个 SelfCheck 方法 |
| 工具包回归 | detection、mitigation、CLI、数据转换、校准、数学逻辑、web 语言/配置等现有测试及新增回归 | 297 通过；1 个“缺少 transformers”测试因本环境已安装而按条件跳过 |

说明：`controls.browser.cjs` 用受控 UI 状态验证互锁、拦截环境配置请求验证载荷，并模拟更新接口；`live.browser.cjs` 的生成、抽样、检测、缓解和拟合均访问真实后端。没有把模拟更新称为真实升级通过，也没有把小模型的功能验证当作算法准确率验证。

## 修改内容

| 问题 | 小范围修复 | 文件 |
|---|---|---|
| 预设“着色开/关”点击抛 `activeResult` undefined | 补传当前派生状态，恢复结果重新渲染 | `web_demo/static/preset.js` |
| 问答不套聊天模板，指令模型可能只生成结束符；ITI 等也出现空输出 | 工作台专用 backend 统一聊天模板；隐藏层提取使用相同输入；DoLa/ITI 套模板，CAD 用 chat 上下文模板；CoVe 保留其已有聊天链路 | `web_demo/worker.py` |
| 流式生成在线程内报错后，迭代器一直等待 | 异常分支结束 streamer，错误返回后可继续下一次请求 | `web_demo/worker.py` |
| 忙碌期间修改参数可能重新启用运行按钮；快捷键能绕过禁用；切换目标/方法可能混淆结果 | 统一 busy/目标检查，阻止忙碌时发送、运行、抽样和方法/目标切换，新生成的拟合按钮继承禁用状态 | `web_demo/static/real.js` |
| 切换回答后旧样本仍允许直接运行 | 解锁前检查样本的 prompt 是否对应当前回答 | `web_demo/static/real.js` |
| seed 只在表单里变化，未进入真实推理 | 页面、配置 API、manager、worker 和 hub 配置贯通 seed；跨两个独立 worker 抽样结果相同 | `index.html`、`server.py`、`real_backend.py`、`worker.py`、`chapter.yaml` |
| 检测/缓解未使用界面生成长度，隐藏层 0 被 `or -1` 覆盖 | 显式传递长度与隐藏层，保留合法的 0；ITI alpha=0 也不再被默认值覆盖 | `real.js`、`server.py`、`worker.py` |
| 独立服务的模型下拉/GPU 信息接口返回 404 | 增加轻量本地模型目录扫描与 nvidia-smi 查询，无 GPU 时返回空列表 | `web_demo/server.py` |
| 初始辅助模型未按当前方法锁定 | 环境卡初始化完成后同步模型需求 | `web_demo/static/index.html` |
| 余弦一致性、BERTScore 缺依赖 | 补装当前 conda 环境依赖，并将 `selfcheck-bertscore` 纳入 setup extras | `setup.sh` 及当前 conda 环境 |
| 默认 BERTScore 在线模型下载受上游 404 阻断，页面没有本地路径入口 | 增加可选编码器路径/仓库；自动读取编码器层数、使用所选设备；自选模型明确使用未重标定分数，结果显示评分模型与重标定状态 | `real.js`、中英词典、`worker.py`、`detection/backends/embeddings.py` |

共修改 11 个运行/配置文件；新增 10 个 Python 回归用例、3 个浏览器检查脚本及复跑说明。`env-card.js`、`lang.js` 在任务开始时已有的未提交修改保留原样；其他工具包未作修改。Ruff 检查和 JavaScript 语法检查通过。

## 环境限制与使用注意

1. BERTScore 在线默认 `roberta-large` 下载本次出现 Hugging Face Xet HTTP 404。填入本地编码器路径即可复用本次通过配置；该分数未使用默认 RoBERTa 基线重标定，不能与默认分数直接等同。
2. 教材外链返回 401，属于外部站点鉴权；本地工具包未绕过鉴权或修改教材站。
3. 未执行一键更新的真实升级过程，避免覆盖仓库已有工作。已验证前端成功/失败处理及服务端更新保护。
4. 本次是有限样本的功能与交互检查，真实推理采用 SmolLM2，不能保证任意模型架构、任意参数组合都适用，也不是幻觉检测效果评测。
5. 修改已落盘；原有长驻 demo 服务需重启后加载 `server.py` / `real_backend.py` 改动。本次独立测试服务已完成验证后关闭。
