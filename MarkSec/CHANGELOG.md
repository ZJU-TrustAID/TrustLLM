# Changelog

## Unreleased

- 实时 worker 支持可选显存常驻和固定倒计时，提供模式栏手动释放按钮；默认 0 时每次真实调用后释放，停止请求与服务退出也会回收 worker。
- HuggingFace 模型在真实加载前复用 `models/<org>/<name>` 完整快照，缺失时下载到共享模型目录；增加本地模型列表与只读解析接口。
- 工作台环境卡片增加空闲释放时长设置，并提供本地快照提示。
- 对齐环境卡片重置与服务重启时的 Hub 复制规则；为健康接口增加 `started_at`，保持现有卡片视觉样式。
- 默认空闲释放时在写入请求后关闭 worker stdin；常驻指纹加入界面语言，并让 worker 与服务留在 Hub 可一并停止的进程组。
- 增加双语 idle-release 错误文案、镜像默认配置和 HuggingFace 下载进度提示。


## 教材集成版更新（2026-11-11）

- 实时问答接入真实 NDJSON 流式生成：首字前显示动态点阵，输出时逐段更新气泡并显示光标，随后显示擦除 / 检测阶段；停止或失败保留已生成文字。四种水印共用原生成路径；断连、超时及取消均终止并回收 worker。验证：30 项相关测试通过，GPU HTTP 实测首段约 4.3 秒、57 段增量、总耗时约 7.2 秒；浏览器停止后保留部分文本。
- 01 选择模式直接复用第六章模式栏样式：横排按钮与状态小字、右侧说明、选中态及窄屏规则保持一致。
- 对齐第六章幻觉工作台：内置 02 环境配置，03 方法选择 / 04 方法参数上下等宽，05 对话使用参考气泡和输入框；水印与擦除方法使用不挤压布局的悬浮下拉。
- 接入 ENV_CARD.md 的复制、自动同步、持久化与轻量校验协议；新配置下次 worker 生效。设备 auto 选择空闲显存最大的 GPU。
- 直接复用 MarkSec SIRA 与 SA 实现，复用生成权重；SA 目前支持 KGW / Unigram。增加各自参数，并更新 Hub 批量配置清单。
- 增加 4 个中英文教材提示词，预设可切换回放，实时可一键填入；模拟证据明确标记为教学示意。
- 验证：38 项相关测试通过；SmolLM2-135M 在 GPU 上实跑 SIRA / SA，均返回两段文本及检测结果，调用后 worker 退出、显存释放。
- 本次仅修改教材集成目录。运行中的 Hub 会在下次统一重启时读取新增的批量参数清单；MarkSec 交互服务独立重启即可应用本次前后端改动。

## 0.1.1 (2026-11-10)

- Replace the old `Unbiased` greenlist compatibility route with keyed UW delta-reweight sampling and prompt-aware evidence detection. `UW` and `Unbiased` now use the same backend. Previous `Unbiased` scores are not comparable with this release.
- Report UW cumulative evidence `S` and a p-value upper bound instead of a greenlist z score. Detection requires the original prompt, the same model, and the same key.
- Generate a private, persistent UW key for service deployments unless `MARKSEC_UW_KEY` is configured. Interactive requests still load the model in a disposable worker and release it after completion.
- Add independent defense and attack choices, method-specific controls, Chinese teaching replays, and token-level detection visualization to the TrustLLM workbench.
- Default live examples to the textbook-aligned English blue-whale prompt, with a selectable Chinese version in both workbenches and the Hub chapter configuration.
- Include the workbench, presets, and LLMP configuration in the Python wheel so the API works outside a source checkout.

Validation: 48 Python tests, Next.js lint/build, standalone wheel smoke test, and L40 live UW generation and redetection with the 135M model. The 135M result is a connectivity check, not a detection benchmark.


## 2026-11-11 交互实验快照与真实回放

- 章节内方法、提示词、参数和环境构成唯一配置快照。Hub 导出前向 iframe 请求最新快照，服务端归一化后生成 YAML；实时运行使用同一格式的冻结快照。
- 算法回放为 80 次 Qwen2.5-7B-Instruct 独立运行及 32 条对应的原始输出，覆盖四个中英双语主题、KGW/Unigram/SynthID/UW 与 LLMP/SIRA（SA 支持 KGW/Unigram）。记录位于 src/api/static/recorded，包含模型、参数、seed、源码及模型元数据指纹、词元证据和采集时间。回放不调用 GPU，单个样本不代表算法总体性能。
- 原理演示单独提供模拟证据和可调阈值，不展示为真实擦除算法结果，不导出真实实验配置。
- 实时问答自动保存到 ../workspace/sessions，与 Hub 历史兼容；可查看、比较两条记录、导出完整 JSON 和配置 YAML。失败/中断保存已有文字。MARKSEC_WORKSPACE 可指定独立记录目录。
- MarkSec 的 Hub 高级配置为覆盖式面板，不挤压章节；章内结果区域减少重复边框。
- 新接口：/v1/experiments/preview、/v1/experiments/stream、/v1/records、/v1/records/{id}/export/{json|yaml}。旧运行接口保留兼容。

### 2026-11-11 统一对话发送入口
- 示例和中英语言选择统一移入底部发送框的 + 菜单，沿用第六章输入胶囊与向上弹出布局。
- 预设回放和实时问答共用输入框与对话气泡；选择预设只填入提示词，发送后才读取离线记录。
- 回放发送不调用生成接口；没有匹配记录的自定义问题明确提示，不套用其他预设答案。
