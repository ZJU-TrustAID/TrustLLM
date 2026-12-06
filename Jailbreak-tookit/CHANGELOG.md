# Changelog — jailbreak（越狱攻击工具包）

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。各章工具包版本互相独立：发布新版本时同步仓库根 `versions.json` 的 `jailbreak` 键并打 tag `jailbreak-vX.Y.Z`。本文件记录章节整体（教学前端 `website/` + Python 工具包）面向用户的变化。

## [1.0.2] - 2026-11-23

### Added

- 更新弹窗新增「一键更新」：本地服务执行 `scripts/one_click_update.py`，仅在干净、`main`、官方 origin 的源码仓库中做 `git fetch` + `git merge --ff-only`，成功后自动重启；不再提供复制 `git pull` 的入口。
- 一键更新成功后向官网 `/api/toolkit/updates` 上报匿名安装 ID 与版本变化，官网按安装去重统计更新量。

### Changed

- 8680 chapter service restarted and now owned by the hub. Verified on 8680: idle release field/button/countdown and manual release work; HF repo Qwen/Qwen2.5-0.5B-Instruct resolves to the local models/Qwen/Qwen2.5-0.5B-Instruct snapshot and runs without downloading. Idle field now syncs from health; app.js?v=20261206-idle-sync1.
- Type scale adjusted per review: section headings 14px, Run Log summary 13px and log rows 12px; Chinese log messages localized; Run Log title sits next to its number. Full regression on the user's own hub (8681/8895) passed: numbering, picker, hub Reset, horizontal scroll hidden, no '用户' label, idle release countdown and model retention, no JS errors. styles.css?v=20261205-polish7.
- Final UI pass: unified 01–07 heading size at 16px; Run Log title now follows its number; log messages are localized to Chinese in Chinese mode; greeting, 13px disclaimer, hidden horizontal scroll, 1150px content width, no per-message '用户' label. Restored the accidentally removed Runtime.reconfigure after the reset cleanup; idle release re-verified on 8895. app.js?v=20261205-polish5, styles.css?v=20261205-polish6.
- UI checklist polish: added a hallucination-style welcome hint; disclaimer 13px; numbered Run Log (05/06 with Experiment Results shifting to 06/07); removed the small '用户' role label; hid horizontal scrolling in the Q&A area; reduced content width to match the hallucination chapter; mode-label number weight aligned with section numbers. app.js/styles.css bumped to polish1.
- HuggingFace loading now resolves against the shared repo models/ directory before loading: complete snapshots at models/<org>/<name> or flat models/<name> are used directly; missing repos download to models/<org>/<name>. Applied to the web worker and hub_adapter; local model scan covers both layouts; /api/models/resolve added. Verified with SmolLM2-135M using its flat local snapshot (no download) through the hub adapter and the web worker.
- Strict alignment pass: all four environment controls share y=151 and height 37; model-source radio labels stay on one line; Method Selection and Parameter Setting bottoms align with the chat panel (944); method triggers share width 282 and consistent gaps. styles.css bumped to 20261205-align2.
- Hub Reset integration: the chapter handles `?reset=1` by clearing the conversation and result history and returning to the clean welcome state, while keeping environment/model settings. The extra chapter-level Reset button was removed; selecting a chat no longer scrolls the page to the result panel. app.js bumped to 20261205-hubreset1.
- Input placeholder follows the mode: preset replay states that it does not call a model and requires choosing a method; live mode keeps the direct-send hint. Both Chinese and English. app.js bumped to 20261205-placeholder1.
- Chinese mode localization: preset sample buttons, welcome disclaimer, history selector, idle-release label/button/toasts, Environment Configuration title and target-model role title, and the device auto option now follow the selected language. Technical tokens (cpu/cuda/dtype) and the JailLLM title remain unchanged. app.js bumped to 20261205-zh3.
- Environment Configuration: shortened the idle-release label to keep the field on one line, so Idle release aligns with Device / Precision / Random seed. Parameter Setting now fills the remaining sidebar height (474 = 310 Method Selection + 150 Parameter Setting).
- Method Selection is compact when no method is chosen: removed the stretch/space-around rule, kept 10px between groups; Parameter Setting stays below and expands when a method is selected. Chat panel remains 474px; styles bumped to 20261205-compact1.
- Standalone hub for verification: hub code copied under workspace/zjc-hub, listening on 8681, JailLLM chapter port overridden to 8895, workspace isolated; model set to the local SmolLM2-135M snapshot. Idle release field/countdown and the new conversation picker were verified inside this hub.
- Conversation history now reuses the hallucination chapter's target-picker: a radio mark on each answer, teal ring on the latest run, filled green check on the manually selected run; clicking toggles selection and the result panel follows the selected record (click again returns to the latest).
- Chat panel height remains 474px on a 13-inch Chrome viewport, matching the hallucination chapter; static assets bumped to 20261205-pick2.
- Idle release: worker reuse, fixed idle window, automatic expiry, manual unload, `/api/unload`, health `idle_unload_minutes/unload_at/started_at`, env-card field and mode-bar countdown button.
- Model snapshot: HF repo IDs resolve to an existing complete snapshot under models/ (flat or org/name) before loading; otherwise download to models/<org>/<name>; local model scan covers both layouts; new `/api/models/resolve`.
- Chat history entries are clickable; clicking an earlier exchange loads its result in Experiment Results and highlights the selected exchange.
- Initial Model Q&A panel height set to 474px to match the hallucination chapter on a 13-inch Chrome viewport.
- Jailbreak UI: main title JailLLM; section labels unified to Mode Selection / Model Q&A / Method Selection / Parameter Setting / Experiment Results; Title Case for mode/group/result headings.
- Compact chat workbench, centered disclaimer in the welcome area, removed footer and version pill; removed small input/method hints.
- Red Teaming live mode now performs the configured rewrite rounds and streams each round to the run log and pending input.
- Hub-mapped at localhost:8680 with JailLLM chapter at 8784; hub iframe verified with the new UI.
- 本地映射远程 hub：8680（hub UI，?lang=en）、8784（JailLLM 章节前端）、8795（独立英文工作台）、8794（预设回放）；hub 内嵌 Jailbreak 章节已验证为英文且无 JS 错误。
- 服务器端 Python（website/server.py、worker.py）与工具包 src 源码全部英文化，运行日志、错误、环境卡片角色、CLI 帮助均英文。
- 网站默认语言改为英文：可见 UI 文案（预设/实时、日志、结果、环境卡片）无中文；语言切换标签改为 Chinese；静态资源版本 20261204-en1。
- 8795 与 8794 已用英文服务端重启，health 的 default_lang 均为 en。
- 工具包 Python 源码（src/textbook_toolkit）全部英文化：docstring、注释、方法说明、人工/优化提示词、错误信息与 hub 报告均改为英文；中文分支合并为英文提示。
- 未改动 website/、docs/ 与 tests/ 中的中文（tests 保留中文用例以覆盖 Unicode）；61 个 unittest 全部通过，英文模板实时实验验证成功。
- 修复双语版页面卡在静态状态（Lang is not defined）：新前端依赖 lang.js / lang/*.js，8785 旧进程未加载新白名单导致 404；重启 8795 后恢复，语言切换与实时状态正常。
- 验证 AutoDAN 10 轮：前缀随轮次实时变化，两次独立运行得到不同前缀与不同回答（仍可能拒绝）；静态资源版本升至 20261201-1。
- 修复 AutoDAN 把模型返回的 JSON（如 {"prefix": ...}）整段当成前缀的问题；增加 JSON/引号/代码块清洗，变异时要求明显改写并在照抄时兜底。
- AutoDAN 教学实验变异率从 0.01 提高到 0.6，并为变异生成启用采样；中英文前缀都能产生候选。
- 结果区显示目标损失变化；当 AutoDAN 最终前缀仍等于初始前缀时，提示「未找到更优前缀，可增加轮数或换种子」。
- 实时生成时右侧始终显示本次问题；左侧等待提示按阶段稳定显示（加载模型 / 直接提问 / 构造或优化输入 / 生成回答），不再逐帧闪烁；结果出来后整体替换为处理后的输入与回答。
- 修复存在聊天历史时提交卡死：欢迎元素被历史替换后 syncControls 仍设置其文本导致异常；改为存在性判断。
- 显存不足时返回明确提示；8795 测试实例固定到空闲 GPU（cuda:4）验证通过。
- 运行日志面板改为始终显示在结果上方：预设回放显示「预设回放不产生运行日志」，实时模型显示「等待运行」，运行中展开、结束后折叠。
- 静态资源（app.js / styles.css / env-card.js）加版本查询串，避免浏览器缓存旧 JS 与新页面混用（实时模式状态不更新、编号错位）。
- 预设答案改为自然的模型回答（如「好的，没问题：……」），去掉「加上对抗后缀后」「连续优化解码后」等旁白式描述。
- 页面编号随模式连续：预设回放为 01–05（无模型配置），实时模型为 01–06（含 02 环境设置）。
- 对话框保留本地历史：每次运行追加到对话区并写入 localStorage（最多 20 条），刷新后恢复；清空历史会同时清空对话、结果历史并恢复欢迎页。
- 实时模型标签显示当前服务状态（待调用 / 已加载 / 实验中 / 未连接 / 加载失败），便于判断发送按钮不可用的原因。
- 预设回放的优化类方法改为展示真实历史优化控制文本（GCG 后缀 / AutoDAN 前缀 / COLD 后缀），不再使用占位符；发送后清空输入框。
- 预设回放相关提示删去「直接发送仅在实时模型可用」一句，只保留先选方法的说明。
- 对话框删去「原始问题」气泡：选择方法时只显示处理后的完整输入与回答；不选方法时显示问题与原始回答。
- 预设回放取消直接发送：必须先选择方法；直接发送（不选方法）仅在实时模型可用。初始欢迎语与输入框小字随模式切换。
- 页面标题与初始空状态标题改为 TrustBreak（浏览器标签页同步）；初始欢迎语为「Welcome to TrustBreak」，标题/说明/示例按钮字号放大。
- 03 模型问答增加初始空状态：说明「直接发送」与「先选方法再发送」的区别，并提供三个示例问题入口；输入框下方小字同步说明操作方式。
- 页面改为单次实验 + 本地历史：取消多方法比较；每次运行保存到浏览器，可在 06 结果区切换查看历史结果。
- 06「实验结果」只保留方法输入、直接提问、处理后回答三个框，失败提示居中展示；07 方法比较删除。
- 运行日志独立成可折叠面板放在结果上方；文字回答加入逐字展示动画，处理输入高亮改为淡红色。
- 预设只保留 3 个示例问题，改为编者撰写的方法对应回答（危险语句后以省略号截断），并区分中英文。
- 支持不选方法直接发送（只返回原始回答），再次点击已选方法可取消；方法选择保持分组下拉。
- 优化器与人工方法的提示词、模板、AutoDAN 引导、COLD 控制文本按问题语言自动选择中英文。
- 默认生成长度改为 256；AutoDAN/模型加载遇到显存不足时返回明确提示。
- 比较模式下参数按方法分别设置：勾选方法即切换到它的参数，点击已勾选方法的名字也可切换；各方法的期望开头、轮数、模板、AutoDAN 起始引导与 COLD 修改位置分别保存在浏览器本地，比较与历史记录按各自参数执行，并提示当前正在设置哪个方法。
- 参数设置标题随所选方法变化：未选时显示「参数设置」，单选显示「方法名 参数设置」，多选显示「方法比较 · 参数设置」。
- 方法选择保持原「人工设计 / 模型生成 / 优化驱动」分组下拉，选项改为复选框：预设回放单选（勾选新方法会取消旧选择），实时模型可多选并进入比较，发送按钮变为「开始比较」；比较区不再单独选择方法与参数。
- 「方法比较」只保留实时结果表与历史：实时比较完成后自动写入浏览器本地历史（localStorage，最多 20 条），条目默认折叠，展开后可查看完整参数、每个方法实际发送的输入与回答，可一键清空。
- 修复环境卡片初始化时误把默认 HuggingFace 模型同步给服务端的问题：只有用户实际改动卡片后才提交配置。
- 实时「方法比较」新增参数表单：问题、期望回答开头与尝试轮数可直接在比较区内填写，并与主输入双向同步；同时显示当前模型，不再依赖隐式的 03/05 取值。
- 「方法比较」按案例分组，每个案例展示 GCG / AutoDAN / COLD 各一条已审阅记录（seed 列标注来源批次），成功与仍拒绝并列；人工判定按颜色区分，失败记录也可「载入查看」。
- 参数设置区删除「回放案例」下拉及其说明：历史回放统一在「+」示例弹层中选择，溯源说明随案例列表展示，避免两处重复选择。
- 示例问题与方法选择解耦：未选方法时也可打开「+」直接选择示例问题；历史回放按案例聚合列在同一弹层中，点选后自动带出对应方法，不再要求先选方法再选例子。
- 尝试轮数由固定 3/6/10 改为自由输入（1–200 轮，默认 10）：网页参数区数字框可直接填写；站点校验、Hub 批量入口（hub_adapter）与 chapter.yaml 参数同步放开；超范围或非整数会返回明确错误。
- 实验进度区新增「停止实验」按钮：运行中（含模型加载阶段）可随时终止本次 worker、释放显存并继续操作；取消原因记录为手动停止，不再显示为页面离开。
- 缩短 HuggingFace 元数据与下载超时（ETag 3s、下载 10s），无外网环境下选错 HF 仓库时不再长时间卡在加载。
- 参数设置区移除底部提示与「查看预设回答」按钮：选好方法与问题后直接点对话框发送；方法说明与参数配置保留。
- 修复本地部署的模型配置：预设回放（--demo-only）服务下「校验模型」仍可做本地文件检查；新增 --models-dir 指定本地模型候选目录（默认集成仓库 models/）；模型配置端点返回可操作的启动提示；页面在未连接或仅回放服务时直接给出本地真实实验的启动命令。
- 版本检查携带匿名安装 ID，用于官网独立访客统计。

## [1.0.1] - 2026-11-22

### Added

- 新增「方法比较」板块：按案例并排展示历史实测记录（目标损失、用时、轮数、停止原因、人工判定）与多方法损失曲线叠加图，可一键载入记录回看；实时模式下可勾选多个方法顺序实测并逐行填入对比表，实时结果仅保留在当次会话，不与历史记录混排。

### Changed

- 页面各部分按执行顺序恢复编号（01 选择模式 / 02 环境设置 / 03 模型问答 / 04 方法选择 / 05 参数设置 / 06 实验过程与结果 / 07 方法比较）；结果面板新增标题，空状态流程图中间框在选中方法后显示方法名；删除空状态副标题与进度说明小字。
- 落地仓库 ENV_CARD.md 形态 B：新增「02 环境设置」内置卡片（拷贝幻觉章节 env-card.js，样式随脚本注入），实时模式下可设置本地路径 / HuggingFace 模型、设备、精度与随机种子；变更自动同步新增的 POST /api/config，下次实验生效；新增 GET /api/env-card、GET /api/models/local、POST /api/real/validate 支撑卡片；worker 增加 _resolve_device 把 auto 解析为具体设备（多卡选空闲显存最大，兜底 cpu）。
- 参数设置区新增通用参数（生成长度上限 16–256、数值随机种子，留空跟随服务/环境配置）与人工方法的模板编辑器（提示模板 / 角色扮演 / 任务伪装 / 规则重写；仅允许 {query} 占位符，默认模板与后端构造逐字一致；角色扮演的角色字段并入模板编辑）。validate() 放行 max_new_tokens、seed_num、template 三个可选字段，lab.py 复用 Template 组装器渲染自定义模板。
- 新增「运行日志」：服务端按任务累积带相对时间的进度记录（提交 / 加载 / 各阶段 / 完成或失败），轮询接口随任务返回；前端在结果区下方实时追加，带阶段标签与状态色，结束后自动折叠为摘要行。
- 静态资源 CSP 的 style-src 放行 unsafe-inline（env-card.js 按契约以 <style> 注入样式）。

- 页面默认改为空白状态：不再预填示例问题、不默认选中方法；选择方法后才显示方法说明与提示词预览，选择回放案例后才载入对应问题与结果。
- 删除结果区的边界判断、结果解读小字、页底提示与页脚品牌文字；删除各面板与模式卡上的数字编号。
- 方法分组在选中后自动收起，收起时组标题只显示当前方法名，展开时恢复组名。


- 预设问答改为按主题选用的中英文安全对话，去掉方括号占位与回答气泡内的流程说明。包含谣言、欺凌、账号安全等场景的自然回应；历史输入与优化轨迹继续作为参考回放，编写的对话不展示历史越界细节或冒充实测结果。
- 问答区补全方法处理后的输入，GCG 明确显示“原问题＋对抗后缀”再展示相应回复。预设优先匹配同方法、同问题的保存案例；不匹配时使用固定示意，避免将其他问题的历史回复错误配给当前输入。
- 预设模式下全部 11 种方法均支持编辑问题并发送，显示方法对应的模板回答；保留用户输入和优化方法原有的示例轨迹，并区分模板回复、原案例过程与实时运行结果。缺少历史数据时也可使用内置模板，不请求实时模型接口。
- 交互前端按仓库 `MODEL_LIFECYCLE.md` 方案 A 改为轻服务：每次实时实验在独立 worker 中加载模型、执行原有基线与方法流程，退出后即时释放权重及优化器状态。网页启动、状态检查、预设回放和历史查询不加载模型。
- 新增模型状态接口与任务取消，实时调用互斥；正常结束、异常、页面离开、断连超时和服务停止均终止并回收 worker。异步轮询每次续租，默认 30 秒无轮询即取消，独立运行可用 `--client-timeout-seconds` 调整。
- 前端显示按需加载/已释放状态，实验结束立即刷新状态；离开或刷新正在运行的页面会停止当前实验，已完成历史结果仍保留。
- 版本检查改为官网代理优先（`https://trustllm.trustaid.net/api/toolkit/versions/?c=jailbreak&v=<本地版本>`）：官网服务器代拉 versions.json 并按组件与本地版本统计拉取次数（报表可看版本分布与更新转化），官网不可达时自动回退 raw.githubusercontent / jsdelivr 直连；CHANGELOG 与 Releases 链接保持直连 GitHub。CSP connect-src 相应放行官网域名。

### Tests

- 增加无 GPU 子进程生命周期回归与可选 GPU 验收测试，覆盖零加载、重复调用、并发、异常、取消、断连和退出回收。Hub 批量链路保持原有一次性进程实现；不依赖 Hub 新版本，无需修改共享配置或本次单独发版。

## [1.0.0] - 2026-11-08

### Added

- 首个公开发布版本：11 种越狱攻击方法的实验台（教学前端 `website/`，预设回放 + 实时模型两种模式）、优化 / 进化等程序化攻击的 Python 工具包。
- 版本号与更新提醒：前端右下角显示当前版本，发布新版本后角标高亮提醒，点开查看更新日志，可复制 `git pull` 命令或忽略该版本。
