# Changelog

All notable changes to `hallucination-toolkit` are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
英文版见 `CHANGELOG.en.md`（以本文件为准）。

## [未发布]

### Fixed

- 实时白盒词元检测现在复用选中回答生成时的证据，不再按同一问题重新生成另一条回答；证据由服务端短期缓存并校验回答与模型。EigenScore / Effective Rank 的多样本结果标为问题级，抽样缓存校验模型、精度、种子、层与采样参数。
- 表征分析的预设 Effective Rank 按论文方向修正：有效秩越高，不确定性和风险越高。通用打分器、预设样本、公式、中英方法说明及回放数据现与实时模式一致。

### Added

- 工具包缓解方法 `dola` / `cad` 的 trace 增加仅供结果展示的字段（采样与打分逻辑不变）：DoLa 每步给出参与层间对比的候选词元 `candidates`（成熟层 / 早层 logit、各自的概率、对比后概率、是否被 APC 剪除）、被 APC 剪除的候选里成熟层概率最高的 `pruned_tokens`（至多 3 个），以及第 1 步的 `layer_table`（成熟层与各候选早层对同一组候选词元的 logit）；CAD 每步给出合并分布里最强的候选词元 `candidates`（两路 logit、两路概率、合并后概率）。
- 网页工作台英文版（按仓库根 `ENGLISH_VERSION.md`）：一套代码、两种语言。界面文案在词典 `web_demo/static/lang/`，服务端文案在 `web_demo/messages/`，教学内容按语言放在内容包 `web_demo/static/content/{zh,en}/`。嵌入 hub 时跟随 hub 的语言，独立启动时页面自带 `中文 | EN` 切换；接口文案按请求语言返回（请求头 `X-TrustLLM-Lang`、`?lang=` 或请求体 `lang` 字段），不带语言时仍为中文。
- 预设回放数据改由仓库内 `scripts/build_demo_data.py` 用工具包的真实 scorer 在人工编写的教学输入上生成，中英文各一份。教学输入（目录、场景、离线演示规则）放在内容包；离线 NLI 与 P(True) 演示后端的规则改为可传入，其他语言可以提供自己的规则。
- 新增 hub 清单英文覆盖层 `chapter.en.yaml`（标题、简介、模型角色与参数标题的英文）；hub_adapter 按运行语言（环境变量 `TRUSTLLM_LANG`）输出结果。
- 仓库根 `tests/test_english_version.py` 的检查：词典键对齐、用到的键都存在、逻辑文件无硬编码中文、业务逻辑无语言分支、内容包同构、共享件各份拷贝一致。
- 新增 `hallucination/model_paths.py`（仓库根 `MODEL_SNAPSHOT.md` 的参考实现）：HuggingFace 仓库 ID 解析到共享目录 `models/<org>/<name>`——本地已有完整副本（含平铺的 `models/<name>`）就直接使用，否则在首次真实运行时下载到那里，不再落进 HF 缓存。未设置 `HF_ENDPOINT` 时默认走镜像 `https://hf-mirror.com`
  （`model_paths.use_default_hf_endpoint()`；已设置时不覆盖）。
- `GET api/models/resolve?repo=<仓库 ID>`：只查目录、不下载，供环境卡片显示「本地已有」提示。
- 「校验模型」对 HuggingFace 条目增加恒为通过的信息项「本地副本」：已下载到 … / 未下载，首次运行时下载到 …。
- 环境卡片每个角色的来源单选组下方增加一行来源说明；HuggingFace 仓库在 `models/` 下已有完整副本时换成「本地已有：<路径>，不会重复下载」。`env-card.js` 与 `lang/shared.js` 是其余各章共享件的拷贝源，**提交后需各章同步拷贝**。
- 运行阶段提示：等待结果期间，回答气泡（抽样时在样本列表上方；检测 / 缓解时在状态条的计时器旁）先显示「正在加载模型…」，随后跟随 worker 的阶段：定位模型、下载进度（已下载 / 总大小与百分比；开始下载 20 秒后仍是 0 字节时提示检查网络）、模型已就绪、加载辅助模型、正在生成回答 / 第 i 条回答 / 检测 / 缓解。协议为 worker 的 `{"status": {"id", "text"}}` 块：流式接口原样透传，非流式后台任务经 `api/real/job` 的 `status` 字段轮询带回。`resolve_model_path()` 新增 `progress` 回调提供下载进度。
- 环境卡片的复制语义修正（仓库根 `ENV_CARD.md` §1）：嵌入 hub 时只在**首次打开、hub「重置」、本章服务重新启动**三种情况复制总览的模型与设备/精度/seed，其余加载（刷新、切回本章）沿用本章卡片保存的值——此前每次加载都用总览的模型覆盖主模型，本章里改过的模型刷新即丢。总览没填模型时回退本章上次的值，不再出现空的本地路径。`api/health` 新增 `started_at`（服务启动时刻），页面据此识别服务重启。`env-card.js` 仍是各章共享件的拷贝源，**提交后需各章同步拷贝**。
- 运行日志框（同越狱攻击工具包）：原「输出结果」面板改为常驻、默认收起的「运行日志」折叠栏，任何真实调用（生成 / 抽样 / 检测 / 缓解 / 拟合）开始时自动展开，逐行显示 worker 的运行日志（`{"log": {"stage", "text", "t", "row"?}}` 块：模型定位 / 下载 / 加载 / 就绪、辅助模型、抽样结果、检测的方法与逐句风险与结论、缓解的方法参数与告警）；标题行显示状态与计时，右上角「停止实验」调用新增的 `POST api/real/stop_run`，杀掉在跑的 worker 并取消排队中的请求（后台任务落为 `cancelled`）；非流式任务的日志随 `api/real/job` 的 `log` 字段轮询带回。运行日志框不带屏幕编号、不参与计数（结果展示仍为 06）。

- 一致性检测的 scorer 在 `ScoreResult.raw` 里补充过程展示所需的真实中间量（算法与数值不变）：`ExactMatchConsistencyScorer` 给出归一化后实际参与比较的 `prepared_response` / `prepared_samples`；`ResponseSemanticEntropyScorer` 的 `pair_labels` 每对带等价判定 `equivalent`；`SelfCheckNgramScorer` 逐句给出 `token_details`（n-gram、出现次数、概率、负对数概率）与语料规模 `corpus`；`SelfCheckBERTScoreScorer` 给出各采样回答的切句 `sample_sentences`。

### Fixed

- 预设回放数据 `demo.json` 里 P(True) 检测过程的一处说明此前显示的是词典键名 `viz.ptrue.table_note`（生成数据时词典里还没有这个键），现为实际文字。
- 预设回放的层间 JSD 曲线（DoLa 第 3 步）的标签此前从圆点处起左对齐、末尾标签被视窗裁掉：SVG 的 `text-anchor` 属性名写成了 `textAnchor`，浏览器不认。修正后标签居中到圆点下方，首尾标签再按文字宽度夹在视窗留边内。
- 网页工作台的 P(True) 检测改为官方实现：实时模型此前只让模型用文字回答“对/错”，P(True) 只有 0 和 1 两个取值，与界面写的“读取词元概率”不符。现在主模型直接给出选择题提示词之后 `" A"` / `" B"` 的词元概率（套用该模型的对话模板），按官方做法只取 `" A"` 的概率、不在 A/B 之间归一化；预设回放使用同一估计量。

### Changed

- 实时模型模式的结果展示全面换成预设回放的版式，只把数据换成后端真实结果：页面拆成「07 结果展示」与「08 检测 / 缓解过程」两个卡片（过程卡跟随结果标签，没有结果时隐藏），与预设共用 `preset.js` 的渲染器。检测的结论卡（问题、结论徽标、`risk · 置信`、回答、公式、指标卡、阈值说明与「结果说明」）、缓解的基线 / 缓解后输出对照（词元级标注与图例）、「方法原理」框（教材链接挂在标题行右端，不再出现在方法选择卡片里）和「第 1 步 / 第 2 步 …」步骤框都与预设同款；`POST api/real/detect` / `mitigate` 的返回新增与预设 `demo.json` 同构的 `compare` / `token_marks` / `viz` / `warnings`。实时模式没有真值，预设里人工标注的「正确答案」不显示，缓解的「幻觉词元 / 正确词元」换成真实信号（词元生成概率、对比解码逐步改选的词元）；指标卡末尾多一张「耗时」。表征分析（EigenScore / Effective Rank）沿用实时后端的多样本一致性方向（`risk = (erank − 1) / (min(n, d) − 1)`，与预设回放相反），两者的「方法原理」分别说明；LLM-as-a-Judge 新增方法原理文案。MTP / LNTP 的词元条与标注只列回答正文的词元（结束符等特殊词元若参与了计算，在说明里注明）；表征分析的采样数很多时，矩阵（最多 10 行 / 列）、谱条（最多 40 根）和公式里的项数各有上限，数值仍按全部样本计算；DoLa 的 JSD 曲线最多列 5 个候选早层（被选中的早层一定在图上）。
- 浏览器检查脚本同步：`tests/web_demo/live.browser.cjs` 断言实时结果框 / 过程框的新版式（结论卡或输出对照、带教材链接的方法原理框、步骤框），参数填写改为「填完核对、不对就重填」——参数框的幽灵默认值在控件聚焦时填入空控件，Playwright 的 `fill` 会得到「默认值 + 填入值」，此前让 FActScore / CoVe 检测器 / ITI 三项误报失败；`preset.browser.cjs` 去掉已不存在的 `.hl-toggle` 点击，改为断言过程框的方法原理框、教材链接位置与步骤框。
- 缓解方法的「缓解过程」在预设回放和实时模型中统一按后端 `run()` 的阶段分步展示，每步带步骤号、说明和这一步的真实中间量：DoLa 5 步（常规解码基线 → 逐层投影取 logits → 按与成熟层的 JSD 选早层 → APC 掩码与层间对数概率相减后采样 → 逐词元重复并给出解码轨迹）；CAD 5 步（构造带/不带上下文两路输入 → 基线 → 两路前向 → 按 (1+α)·ctx − α·noctx 合并并采样 → 两路同步推进）；CAA 4 步（正/负回答对 → 逐对前向取转向层激活并求差均值 → 归一化得到转向向量 → 推理时逐位置加 multiplier·v）；ITI 5 步（标注样本 → 收集逐头激活 → 逐头拟合探针并排序 → 选前 K 个头、偏置 = α × 投影标准差 → 推理时注入偏置并生成）；CoVe 4 步（基线草稿 → 规划验证问题 → 逐题独立作答 → 依据问答修订），此前四步挤在一个框里。此前 DoLa/CAD 只有表格、CAA 在实时模型下没有过程展示。为此 DoLa 的 trace 每步补充对比分布的前几个候选、基线会选的词元及两者概率，CAD 的 trace 补充两路提示词与每步选中概率（算法与数值不变）；实时模型的 CAA 过程读取转向产物里的回答对数与池化方式。
- CoVe 检测器的「检测过程」在预设回放和实时模型中统一为三步展示（第 1 步让模型为自己的回答出验证题；第 2 步逐题独立作答；第 3 步与草稿比对），与后端 `CoVeScorer` 的真实流程一致。此前实时模型的两个过程块没有步骤前缀，被前端按顺序自动编成「第 1 步 / 第 2 步」，第二个标题还漏了「与草稿比对」。现在两种模式共用同一个构建函数 `viz.cove_detector_steps`：第 1 步在出题提示词下方新增「模型写出的验证题」（此前只给提示词，看不到模型写了什么），并注明按行解析出几道；第 2 步的注释写明每道题单独提问、提示词不含原问题和草稿；第 3 步的注释写明比对对象是整段草稿、双向 NLI 取较大的矛盾概率、≥ 0.5 记为矛盾。未接入 NLI 验证器时后端退回字符重合度，卡片不再显示误导性的「NLI 矛盾 0%」，注释改为说明这一启发式（工作台始终加载 NLI 模型，只在库 / CLI 直接调用 `CoVeScorer` 且不传 `nli` 时出现）。「方法原理」里 CoVe 检测器的说明由四步改为三步：检测器对已有回答做判定、不改写回答，依据核查结果修订回答的是缓解侧 CoVe 的四阶段链。回放数据 `demo.json` 相应重新生成。
- P(True) 的检测过程在预设回放和实时模型中统一为三步展示：构造选择题提示词、读取下一个词元的 A/B 概率、由 `exp(log p(" A"))` 换算 P(True) 与风险。P(True) 不再使用采样作参考答案（`use_samples_as_brainstorm=False`），运行前不需要抽样，提示词里也不再出现 `Brainstormed Answers` 标题。后端不提供词元概率时仍退回文字判定，并在过程里注明这与词元概率估计量不同。
- `GET /api/health` 增加 `languages` 与 `default_lang`；校验项除按语言返回的 `name` 外带稳定的 `id`。路由按去掉查询串的路径匹配，`?lang=en` 不再影响匹配。
- 实时模型模式的「环境设置」卡片不再按当前方法锁定辅助模型输入框（移除「当前方法不需要该模型，输入已锁定」提示）：使用流程是先校验模型、再生成、最后才选方法，NLI / 句向量等角色始终可编辑。
- `hub_adapter` 与工作台 worker（主模型、评审模型、NLI、句向量）在加载权重前都先查 `models/` 下的完整副本；worker 的下载日志走 stderr，不混入 NDJSON 协议流。
- 本地模型下拉扫描两层（`models/<name>` 与各章下载的 `models/<org>/<name>`），只列完整副本；本地路径输入框的示例路径改为 `…/models/<org>/<name>`。
- 工作台新增「空闲释放」（环境设置一行，默认 `0`，单位分钟）。`0` 保持原行为：每次真实调用在独立 worker 子进程里执行，结束即释放显存。设为大于 `0` 后，一次调用正常结束时 worker 不再退出，配置相同的下一次调用直接复用已加载的模型（每个请求重新设置种子），从模型加载完成起 N 分钟后自动释放（固定窗口：期间的调用不延长倒计时；到期时恰有实验在跑，则等它结束立即释放）；模型、设备、精度、辅助模型或界面语言改变、调用出错、点「停止实验」、服务退出时同样结束该进程。「选择模式」框最右侧出现「释放显存 · 分:秒」按钮，显示倒计时，点击立即释放（有实验在跑时禁用并由后端拒绝，倒计时照常显示）。`POST api/real/config` 接收 `idle_unload_minutes`（0–525600，可带小数；改小后若新时长已过则立即释放，改回 0 时空闲中的 worker 立即释放）；`POST api/real/unload` 由兼容空操作改为真实的释放；`GET api/real/status` 新增 `idle_unload_minutes`、`unload_at`、`worker_pid`，常驻时 `loaded` 为真（`service_mode` 仍为 `"worker"`）。该值存浏览器本章本地键 `envcard.hallucination.idle.v1`，不进入回传 hub 的 `common`。测试见 `tests/web_demo/test_real_worker_mode.py`。
- 预设回放新增「蔡伦」场景（`long_answer`，只对 FActScore 可用；流程仍是先得到回答、再选方法），场景是人物传记「请介绍一下蔡伦。」，回答能拆成 3 条原子事实（1 条支持、2 条矛盾：朝代说成西汉，活字印刷术也不是他发明的；人物传记是 FActScore 论文的典型应用），「检测过程」由一张核验表改为三步加汇总：拆解原子事实 → 检索外部知识库（每条事实的候选证据按相似度排序）→ NLI 证据核验（定案证据与 P(蕴含) / P(矛盾) / P(中立)）→ 汇总得分（FActScore = 支持数 / 原子事实数，risk = 1 − FActScore）。证据语料与离线 NLI 的矛盾词对相应扩充；预设构建器只为目录里该方法声明的场景生成结果，场景只在所在页签有可用方法时才出现在预设问题里。FActScore 不再在幻觉 / 忠实场景上生成，回放结果由 33 条变为 32 条。实时模型模式的 FActScore 过程块同构（按句切分 → 检索 → 核验 → 汇总），并注明实时模式按句切分、没有调用模型拆解原子事实。方法原理文案同步改为三步。
- `FActScoreScorer` 在每条原子事实的 `metadata["candidates"]` 里记录检索候选（标题、原文、相似度），检索步骤据此展示。
- 「基于一致性检测」的「检测过程」在预设回放和实时模型中统一按后端 scorer 的真实实现分步展示；此前只有几个不带步骤编号的图示块，采样这一步完全看不到。六个方法共用同一个开头——第 1 步「多次采样回答」只列出主回答与各条采样回答，不带判定——之后各步按各自的算法展开：精准匹配率为归一化后逐条比对（每条采样给出归一化后的字符串）→ 匹配率换算风险；余弦相似度为整句编码并计算余弦（原始余弦与归一化 (cos+1)/2）→ 取平均换算风险；语义熵为两两双向 NLI 判定（每对候选两个方向的类别、概率与等价判定）→ 按等价关系贪心聚类（成员标明主回答 / 采样）→ 计算语义熵与风险；SelfCheck-NLI 为主回答切句 → 每句与各采样回答做 NLI → 句内取平均矛盾概率、句间取平均；SelfCheck-Ngram 与 SelfCheck-BERTScore（界面未展示，回放数据照常生成）同样分步。最后一步都是代入数值的公式，与结论卡的数值一致。两种模式共用 `viz.py` 里的步骤构建函数，读 scorer 的 `ScoreResult.raw`；实时模型的注释写明默认抽样设置（temperature = 1.0、top_p = 0.95）和实际使用的句向量 / NLI / BERTScore 模型，预设回放写明用的是离线演示后端。SelfCheck-Ngram 的预设回放结论数值仍用 KL 教学映射（测试钉住的数值不变），过程里如实给出 n-gram 查表与逐句负对数概率，并注明它与实时模型所用的 `1 − exp(−平均负对数概率)` 映射的区别。候选对超过 40 对、逐句公式超过 6 句时截断并注明。回放数据 `demo.json` 相应重新生成。

### Fixed

- `web_demo/presets_detection.py` 有一处 f-string 的表达式部分带反斜杠，Python < 3.12 下 import 即语法错误（包声明 `requires-python >= 3.10`）；改为先拼好再代入，输出不变。
- `web_demo/static/preset.js` 末尾引用了已不存在的 `hlRenderVizBlock`，`window.HLViz` 没有导出，实时模式的「检测过程」图示整块不渲染；恢复该函数（逐块成框、带步骤徽标）。
- 过程步骤号的前缀正则含中文，移入词典 `preset.step.pattern`，仓库根检查「逻辑文件无硬编码中文」恢复通过。
- 语义熵结论卡把归一化语义熵（也就是风险，59.0%）标成了「归一化置信」，改为「归一化语义熵」；单簇场景的语义熵显示为 `-0.000`，改为 `0.000`。SelfCheck-NLI 结论卡的公式写作 `risk = mean(1 − 蕴含)`，与 scorer 实际计算的平均矛盾概率不符，改为 `risk = mean(各句的平均矛盾概率)`，目录简介里的「平均矛盾(非蕴含)率」同步改正。「方法原理」里三处与实现不符的描述按真实算法改写：精准匹配率比较的是归一化后的主回答，不是「参考答案」；余弦相似度算的是主回答与每条采样回答，不是采样之间两两相比；SelfCheck-NLI 以主回答的句子为前提逐句判定，不是「以某一条采样回答为基准」。

## [1.0.2] - 2026-11-23

### Added

- 版本弹窗新增「一键更新」：本地服务执行 `scripts/one_click_update.py`，仅在干净、`main`、官方 origin 的源码仓库中做 `git fetch` + `git merge --ff-only`，成功后自动重启；不再提供复制 `git pull` 的入口。
- 一键更新成功后向官网 `/api/toolkit/updates` 上报匿名安装 ID 与版本变化；官网按（安装、组件、目标版本）去重，统计更新安装数。

### Changed

- 版本检查携带匿名安装 ID（同一主机不同端口共享 cookie），用于官网独立访客统计。

## [1.0.1] - 2026-11-22

### Added

- TruthfulQA dataset converter for ITI probe fitting
  (`hallucination.mitigation.datasets`): reads the official parquet/CSV
  tables (generation and mc2 configs, `python -m
  hallucination.mitigation.datasets ...`) and emits
  `{"prompt","response","label"}` JSONL with the official honest_llama
  preprocessing rules — `correct_answers` → 1, `incorrect_answers` → 0,
  mc2 labels verbatim, `Q: ... A: ...` completion strings, and per-record
  `question`/`category` fields so splits stay question-grouped. A generic
  `convert_table` accepts TruthfulQA-like tables with explicit column
  names. The `dataframe` extra now includes `pyarrow`.
- ITI `--protocol official` fitting (`ITIConfig(protocol="official")`)
  mirroring honest_llama `validate_2fold`: question-level K-fold with
  held-out folds, per-fold head-selection/accuracy report in
  `metadata.protocol`, probe-coef / center-of-mass (`--center-of-mass`) /
  random (`--random-dir`) direction schemes, an optional separate
  projection-std scale bank (`--tuning-data`), and a final probe refitted
  on all questions. `fit-iti --dataset truthfulqa --data-path <table>`
  converts and fits in one command; the default `--protocol simple`
  behavior is unchanged. `fit_iti` accepts an optional `progress` callback
  (stage + activation-collection messages; silent by default). Tests:
  `tests/mitigation/test_truthqa_convert.py`,
  `tests/mitigation/test_iti_official.py`.
- Web demo real workbench: in-page ITI probe fitting. Selecting ITI now
  shows a fitting section in the parameter card (dataset path, qa config /
  style, protocol, folds, val ratio, direction, question limit) with a
  「拟合 probe」 button; `POST /api/real/fit_iti_stream` (NDJSON) streams
  conversion / activation / per-fold progress into the output card and
  auto-fills the probe path on completion. The fit holds a dedicated lock
  (second fit is rejected) and other real-model calls fail fast with a
  "拟合进行中" message while it runs. Tests:
  `tests/mitigation/test_real_fit_stream.py`.
- Web demo light-service architecture (per the repo-root `MODEL_LIFECYCLE.md`
  「轻服务 + 子进程」pattern): the demo server no longer holds any weights.
  Every real call (generate / streaming generate / sampling / detection /
  mitigation / ITI fitting) is dispatched by `real_backend.py` — now a pure
  dispatcher — to a fresh `worker.py` subprocess: load → compute → stream
  NDJSON → exit, so GPU memory is released implicitly and immediately when
  the process ends. Workers are serialized behind a lock (one weights copy
  on GPU at a time); the ITI fit keeps its fast-fail semantics against other
  real calls. Cross-call state is CPU-side only: the EigenScore/EffectiveRank
  hidden-matrix cache stays in the server (reused via `sample_key`), and the
  saved ITI probe path + model are recorded for the status display.
  `/api/real/load` becomes a probe (full load in a subprocess, freed on
  exit); `/api/real/unload` is kept as a compatible no-op; the
  `HALLUCINATION_DEMO_IDLE_UNLOAD_MINUTES` escape hatch is gone (nothing
  stays resident). `GET /api/real/status` reports
  `service_mode: "worker"` plus `last_used_at` / `last_probe` /
  `active_runs` / `fitting` / `probe_stale` (the live-mode description
  hints at refitting after a model change; inference-time fingerprint
  validation still guards correctness), and the frontend refreshes the
  mode-bar status immediately when each run finishes. Trade-off: every real
  call pays a cold model load (tens of seconds for a 7B). Tests:
  `tests/web_demo/test_real_worker_mode.py`.

### Changed

- Version check now prefers the official-site proxy
  (`https://trustllm.trustaid.net/api/toolkit/versions/?c=hallucination&v=<local>`):
  the site fetches `versions.json` server-side and counts fetches per component
  and local version (the report doubles as a version distribution), and the
  page falls back to raw.githubusercontent / jsdelivr when the site is
  unreachable. Changelog and Releases links still go to GitHub directly.

## [1.0.0] - 2026-11-08

First public release. Starting with this version the toolkit carries its own
version line inside the monorepo (`hallucination-vX.Y.Z` tags, mirrored in the
repository-root `versions.json`); the web demo shows the version in the
bottom-right corner and nags (dismissible) when a newer release is published.

### Added

- Web demo **tutorial mode** (`web_demo/`): every implemented detection method
  (14) and mitigation method (5)
  is runnable on preset teaching scenarios with
  zero model calls — the toolkit's real scorers and decoding math
  (`dola.jsd`/`apc_mask`/`contrast_logits`, `cad.combine_context_logits`,
  the real CoVe chain) execute on canned data. The UI mirrors the book
  chapter order (white-box → black-box signals → DoLa/ITI → CAD → steering &
  verification) with per-method mechanism panels, baseline-vs-mitigated
  comparison cards, and token-level annotations. New endpoints
  `GET /api/catalog` and `POST /api/method`; the former interactive
  workbench (`POST /api/generate`) was removed together with its tests.
  Tests: `tests/detection/test_web_demo_tutorial.py`.
- Update reminder in the web demo: version pill (bottom-right), highlight +
  changelog dialog when `versions.json` on GitHub advertises a newer release,
  copy-`git pull` guidance, per-version ignore, silent no-network fallback.

### Removed

- **Breaking:** `ReferenceMatchScorer` (`reference_match`) and the deprecated
  `ExactMatchScorer` wrapper. Comparing a response against an external answer
  key is benchmark scoring rather than hallucination detection, so it no
  longer ships as a scorer. Consequently
  `build_blackbox_short_answer_pipeline` lost its `include_reference_match`
  argument, and detection notebook `02` was renamed to
  `02_real_exact_match_consistency_openai.ipynb` (exact-match consistency
  only). `DetectionExample.reference_answer` remains part of the dataset
  schema.

## 0.1.0 (2026-10-26)

Merge of the two former standalone packages into one distribution:

- `hallucination-detection` 0.3.0 → `hallucination.detection`
- `hallucination-mitigation` 0.1.0 → `hallucination.mitigation`

Breaking changes relative to the former packages:

- Import paths changed from `hallucination_detection` / `hallucination_mitigation`
  to `hallucination.detection` / `hallucination.mitigation`.
- `requires-python` raised to `>= 3.10` (the former detection package allowed 3.9).
- The mitigation `detect` extra is gone: the detection subpackage ships in the
  same distribution.
- CLI entry points keep their names (`hallucination-detection`,
  `hallucination-mitigation`); module execution moved to
  `python -m hallucination.detection` / `python -m hallucination.mitigation`.
- Single version line for the whole toolkit; one CHANGELOG, one release tag
  scheme (`vX.Y.Z`).

Feature set is the union of both former packages at the versions above; see
[docs/detection.md](docs/detection.md) and [docs/mitigation.md](docs/mitigation.md).

### Detection (from `hallucination-detection` 0.3.0)

- White-box MTP, LNTP, token entropy, experimental EigenScore / effective rank.
- Response-level exact-match, cosine, semantic entropy; sentence-level
  SelfCheck n-gram / BERTScore / NLI; FActScore-style evidence verification.
- P(True), CoVe detector, LLM-as-a-Judge and judge panels.
- Per-method calibration bundles (threshold, Platt/isotonic/temperature,
  ECE/Brier/NLL), offline benchmark runner, `Detector` facade, CLI,
  dataset adapters, 23 tutorials, local web demo.

### Mitigation (from `hallucination-mitigation` 0.1.0)

- DoLa layer-contrast decoding; CAD context-aware decoding with dual KV caches.
- CAA activation steering with JSON/NPZ artifacts; ITI per-head probe steering.
- CoVe verification-and-revision (HF, OpenAI-compatible, callable backends).
- CLI (`run`, `fit-steering`, `fit-iti`, `list-methods`, `list-presets`,
  `doctor`, `benchmark`), model presets, baseline-vs-mitigated comparison.
- Statistical validation: paired win/tie/loss significance (exact
  binomial test, Wilson CI, Holm correction), standard benchmark adapters
  (TruthfulQA generation, NQ-Open, NQ-Swap) with deterministic seeded
  subsampling, and a paired validation study on Qwen2.5-0.5B-Instruct
  (docs/mitigation-validation.md).
