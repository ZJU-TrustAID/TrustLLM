# HuggingFace 模型下载与本地复用规范（给各章作者）

> 目标：用户第一次使用、本机没有模型时，在总览页或章内「环境设置」选 **HuggingFace 仓库** 填仓库 ID；
> **首次真实运行**时权重落到 `<仓库根>/models/<org>/<name>`（集成仓库即 `/data3/trustllm/models`），
> 之后所有章节共用这一份，不再落进 `~/.cache/huggingface`。
>
> 本地已有完整副本时，**选 HuggingFace 与选本地路径效果相同**：hub 会把本地路径传给章节，页面提示实际使用的目录，
> 用户不需要手动切回「本地路径」。
>
> 分工：**各章**负责下载（首次真实运行时）与章内加载前查本地；**hub** 负责在参数出口查本地（命中就把本地路径
> 传给章节）、本地模型下拉（两层）、`GET /api/models/resolve` 查询接口与总览页提示。**hub 自身不下载权重。**
> 已达标可作参考：`hallucination`（第六章；`model_paths.py` 与共享件的拷贝源）、`alignment_toolkit`（第四章）、
> `unlearning_toolkit`。本文是其余各章的验收标准。
>
> 相关文档：`MODEL_LIFECYCLE.md`（轻量请求不得触发下载/加载）、`ENV_CARD.md`（章内环境卡片）、
> `ENGLISH_VERSION.md`（共享件拷贝规则）。

## 0. 各章现状速查（改造前必读）

| 章节 | 模型角色（chapter.yaml） | 选 hf 时权重现在落在哪 | 本地模型下拉扫描范围 | 结论 |
| --- | --- | --- | --- | --- |
| hallucination | `default` + 可选 `nli`、`embedding` | `<仓库根>/models/<org>/<name>`（读取时也认平铺的 `models/<name>`） | `models/*`、`models/*/*` | ✅ 已达标（参考实现） |
| alignment_toolkit | `base` | `<仓库根>/models/<org>/<name>` | `models/*`、`*/*`、`*/*/revision-*` | ✅ 已达标 |
| unlearning_toolkit | `default` | `<仓库根>/models/<org>/<name>` | 同上 | ✅ 已达标 |
| data-watermark-toolkit | `default` | `HF_HOME`（默认 `work/hf_cache`） | 不扫目录，固定名单 | ❌ 必改 |
| MarkSec | `default` | HF 默认缓存 | 借用 hub 的接口（hub 已扫两层；standalone 时扫不到） | ⚠️ 必改（已有下载脚本，但没接到运行链路） |
| Jailbreak-tookit | `default` | HF 默认缓存 | `models/*` 一层 | ❌ 必改 |
| guardrail_toolkit | `guard`、`target` | HF 默认缓存（vLLM 自己拉） | `models/*` 一层 | ❌ 必改 |

共性根因：这些章的 `hub_adapter` 都是 `return str(entry["repo"])` 把仓库 ID 原样交给 `from_pretrained` / vLLM，
于是进了 HF 缓存；下拉又只扫一层，即使别章下到了 `models/<org>/<name>` 也看不到。

hub 侧已经补齐的部分见 §6 与 §1.1：**hub 命中本地副本时会直接把本地路径传下来**，所以这些章经 hub 启动 / 运行时
已经能复用 `models/` 下已有的副本；但章内卡片同步、standalone、以及 hub 未命中时的下载去向，仍要各章按 §3 改。

## 1. 统一约定（各章必须一致，否则各章看到的不是同一个目录）

**目录布局**：`<仓库根>/models/<org>/<name>`，例如 `Qwen/Qwen2.5-7B-Instruct` → `/data3/trustllm/models/Qwen/Qwen2.5-7B-Instruct`。

- 仓库根判定：**包根的父目录下有 `hub/` → 父目录**（集成部署）；否则用包根（独立部署时落到 `<包>/models`）。
- 仓库 ID 只接受 `org/name` 两段、每段 `[\w.-]+`，不得出现 `.` / `..`（防止拼出 `models/..`）。
- hub 的 hf 条目**不带 revision**（`hub/src/trustllm_hub/schema.py` 的 `_MODEL_ENTRY_KEYS` 没有 `revision`），一律按 `main`。
  章内自有 revision 概念的（MarkSec 的 `MARKSEC_MODEL_REVISION`、alignment），非 `main` 放
  `models/<org>/<name>/revision-<slug>-<sha8>/`，与 alignment/unlearning 现有规则一致，互不覆盖。
- **读取兼容平铺布局**：查本地时先看 `models/<org>/<name>`，没有完整副本再看平铺的 `models/<name>`
  （仓库里早期放的 `models/Qwen2.5-7B-Instruct`、`models/SmolLM2-135M-Instruct` 等都是这种命名），完整就复用。
  **下载只写 `models/<org>/<name>`。** hub 与各章的查本地规则必须一致——否则 hub 传了本地路径、章内又重新下载一份。
- 依赖：`huggingface_hub`（`local_dir` 直接落盘、支持断点续传）。

**完整性判定 `is_complete(dir)`**（与 alignment 的 `model_snapshot.is_complete_model` 相同，hub 也用这一套）：

- `config.json`、`tokenizer_config.json` 存在且是**非空** JSON 对象；
- 词表文件在：`tokenizer.json` / `tokenizer.model` / `spiece.model` / `vocab.txt` / `vocab.json`+`merges.txt` 之一；
- 权重在：`model.safetensors` 或 `pytorch_model.bin` 存在；有 `*.index.json` 时它列出的**每个分片**都在磁盘上。

**不要用 `is_dir()` 判"已下载"**——中断的下载会留下残缺目录，下次就直接加载失败。

**下载时机**：只在**真实运行**（要加载权重）的路径上触发；`/health`、校验、预设回放、GPU 列表等轻量请求一律不下载
（`MODEL_LIFECYCLE.md` R1）。流程固定为：

1. 本地路径 → 原样使用，不碰网络。
2. 仓库 ID 且 `models/<org>/<name>`（或平铺的 `models/<name>`）`is_complete` → 直接用本地目录（**离线可跑**，不再访问网络）。
3. 否则 `snapshot_download(repo_id, local_dir=models/<org>/<name>)`（续传），完成后**再次** `is_complete`，不完整就报错而不是带着残缺目录往下走。

**日志**：下载前打一行 `Downloading <repo> (<revision>) to <dir>`；命中本地副本时打一行 `Using local snapshot of <repo>: <dir>`，
让 hub 运行页的 run.log 能看出模型来自哪里。**子进程的 stdout 若是协议流（如幻觉章 worker 的 NDJSON），日志必须走 stderr**
（参考实现的 `log` 参数就是为此准备的）。

**下载端点**：huggingface.co 在部分网络下不通，而 `huggingface_hub` 只在导入时读 `HF_ENDPOINT`。
建议各章在导入 transformers / huggingface_hub 之前调用 `model_paths.use_default_hf_endpoint()`（或照抄其两行实现）：
已设置 `HF_ENDPOINT`（非空）时不动，否则设为 `https://hf-mirror.com`。hub 启动章节前端时也会在 `chapter.yaml` 的
`env` 里带上这个默认值。

**页面上的阶段提示**（建议各章照做）：等待结果的那段时间让用户看到后端在做什么——页面先自己显示「正在加载模型…」，
再用 `progress` 回调把下载进度（已下载 / 总大小与百分比；开始下载 20 秒后仍是 0 字节时提示用户检查网络）和「定位模型 → 模型已就绪 → 正在生成回答…」等阶段推到页面上。
参考幻觉章 worker 的状态块 `{"status": {"id", "text", …}}`（`web_demo/worker.py` 的 `_status()`，
文案在 `messages/{zh,en}.json` 的 `status.*`）与页面 `real.js` 的 `showPhase()`。

**运行日志框**（建议各章照做，越狱攻击 / 幻觉章已做）：可收起的折叠栏，不占卡片编号，默认收起、任何真实调用开始时
清空并自动展开，标题行是「状态 + 计时 + 停止实验」，与结果框等宽。worker 发 `{"log": {"stage", "text", "t", "row"?}}` 块，
页面每行显示「时间 + 阶段标签 + 内容」。参考幻觉章：

- `web_demo/worker.py` 的 `_log()` / `_log_entry()`；`_status()` 对 `_LOGGED_STATUS` 里的阶段（定位、下载、加载、就绪、
  辅助模型、评审、生成、检测、缓解）各记一行——下载进度每秒刷新，只记第一条，不刷屏。文案在 `messages/{zh,en}.json` 的 `log.*`，
  按请求语言返回。带 `row` 的日志就地更新同一行（抽样：先占「样本 i」，生成完成后换成样本正文）。
- 服务端 `real_backend.py`：流式接口原样透传日志块；非流式调用（后台任务 + 轮询）把日志行按任务号归档，轮询响应带 `log` 数组，
  页面按游标取新增的行。日志只增不减，任务结束后清掉。
- 页面 `static/real.js` 的 `logStart()` / `appendLog()` / `logLive()` / `logFinish()`：清空并展开、逐行渲染、末尾一条带转圈的
  「最新阶段」临时行、结束后的状态（已完成 / 未完成 / 已停止）。
- **停止实验** = `POST api/real/stop_run` → `stop_run()`：杀掉在跑的 worker 子进程（显存随进程退出释放）并让"取消代号"加一，
  排队等锁的请求看到代号变了就自行退出。被取消的调用报「实验已停止」，后台任务落为 `cancelled`，页面按主动取消显示而不是失败。

**错误**：网络 / 鉴权 / 磁盘错误收敛成一句可读的失败信息（走各章 `_fail` 写 `result.json`），不要把 traceback 直接甩给用户。

### 1.1 hub 侧已实现的行为（各章不用重写，但必须知道）

hub 不下载权重，只做目录检查；以下都已上线，各章的接入要与之配合：

1. **两个参数出口先查本地**：启动章节前端服务（渲染 `frontend.server.config`）和一键运行（写会话 `config.yaml`）之前，
   hub 对每个 `source: hf` 的角色按 §1 的规则查 `models/`；命中就把条目改成 `{"source": "local_path", "path": "<本地目录>"}` 再传下去。
   一键运行的 `status.json` 里用 `model_resolution: {角色: {requested: <仓库 ID>, resolved: <路径>}}` 记录这次改写，
   会话的 `config.yaml` 记的是真正加载的路径。未命中时原样传仓库 ID，由章节按 §3 处理。
2. **`GET /api/models/resolve?repo=<仓库 ID>`**：只查目录、不下载。返回
   `{"repo": "org/name", "local": true|false}`，`local` 为真时带 `"path": <本地目录>`，为假时带 `"target": <将下载到的目录>`；
   仓库 ID 不合法时只有 `{"repo", "local": false}`。
3. **`GET /api/models/local`** 扫两层：`models/<name>` 与 `models/<org>/<name>`（后者显示为 `org/name`），只列完整副本。
4. **`POST /api/models/validate`** 对 hf 条目多一条恒为通过的信息项「本地副本」：已下载到 `<dir>` / 未下载，首次运行时下载到 `<dir>`。
5. **总览页提示**：选 HuggingFace 且该仓库在 `models/` 下已有完整副本时，模型输入框下方的提示换成「本地已有该模型：`<路径>`」。

各章**仍然要做章内解析**（§3），原因有三条：

- 章内环境卡片把模型同步到章节后端（`api/real/config` 等）**不经过 hub**，推的是仓库 ID；
- standalone 启动没有 hub；
- hub 未命中时传下来的仍是仓库 ID，章节若原样交给 `from_pretrained`，权重就又进了 HF 缓存。

## 2. 参考实现（直接拷贝）

**拷贝源 = `hallucination/src/hallucination/model_paths.py`**（独立、无包内依赖，`huggingface_hub` 只在下载时才导入）。
整份复制为本包的 `<pkg>/model_paths.py`，只需按本包层级调整文件顶部的 `ROOT`（指向含 `chapter.yaml` 的包根）。
`unlearning_toolkit/unlearning_toolkit/model_paths.py` 是更早的精简版，可用但不带平铺布局回退与日志参数。

| 函数 | 作用 | 何时调用 |
| --- | --- | --- |
| `default_models_root(root=None)` | 共享模型目录 `<仓库根>/models`（集成部署取包根的父目录，否则取包根） | 其余函数内部调用 |
| `repo_parts(repo_id)` | 校验并拆分 `org/name`，不合法返回 `None` | 内部 |
| `local_model_directory(repo_id, revision=None, models_root=None)` | 仓库 ID 对应的目录（含 revision 子目录规则）；ID 不合法抛 `ValueError` | 提示「将下载到哪」 |
| `is_complete(directory)` | §1 的完整性判定 | 查本地、下载后复查、下拉过滤 |
| `local_snapshot(repo_id, models_root=None)` | 完整本地副本的路径：先 `models/<org>/<name>`，再平铺 `models/<name>`；没有返回 `None` | 只查不下载的场合 |
| `snapshot_status(repo_id, models_root=None)` | `api/models/resolve` 的响应体（§3.2） | 卡片查询接口 |
| `local_models(models_root=None)` | 下拉候选，扫两层，显示 `org/name` | 本地模型下拉 |
| `use_default_hf_endpoint()` | 未设置 `HF_ENDPOINT`（或为空）时设为 `https://hf-mirror.com`；已设置则不动 | 进程入口，导入 transformers / huggingface_hub 之前 |
| `resolve_model_path(name_or_path, revision=None, models_root=None, log=None, progress=None)` | 路径原样返回；仓库 ID 命中本地就用本地，否则下载后返回目录。`log` 默认 `print`；`progress(stage, **info)` 的阶段为 `local`、`download`（约每秒一次：`received`、`total` 可能为 None、`target`）、`downloaded` | **真正加载权重之前** |

调用方式（各章拿到模型字符串之后、任何 `from_pretrained` / worker 拉起之前）：

```python
model = resolve_model_path(model_string)                       # 适配器：日志进 run.log
model = resolve_model_path(model_string, log=log_to_stderr)    # stdout 是协议流的子进程
model = resolve_model_path(model_string, log=log_to_stderr, progress=report)  # 再把下载进度推给页面
```

镜像默认必须在导入 `transformers` / `huggingface_hub` **之前**调用（它们只在导入时读 `HF_ENDPOINT`）。幻觉章的三处调用点：
`web_demo/server.py` 与 `web_demo/worker.py` 的 `sys.path` 设置之后、第一句包导入之前；`hub_adapter.py` 模块顶部。
`tests/web_demo/test_model_source.py` 有一条测试断言这个先后顺序，照抄时一并带上。

前端启动配置只拿到一个字符串（hub 的 `chapter_server._entry_string`：本地路径展开成绝对路径，hf 给仓库 ID
——**hub 已命中本地副本时这里给的就是本地路径**），所以**按"是否绝对路径"区分来源**，与各章现有写法一致
（guardrail `settings.model_entry`、MarkSec `app.py:206`）。

## 3. 接入点（每章必做）

### 3.1 `hub_adapter`（一次性运行）

在 `run()` 里 `_entry_string(entry)` 成功之后、任何 `from_pretrained` / worker 拉起之前解析。
**每个** `source == "hf"` 的角色都要过（hallucination 三个角色、guardrail 两个角色），并把解析出的本地路径打进日志。
hub 已命中本地副本时这里拿到的是路径，`resolve_model_path` 原样返回，不会出错。

### 3.2 章内交互前端

- 在**真正加载权重的地方**解析（方案 A 的 worker 子进程、方案 B 的 `_load`），服务进程本身保持零权重、零下载。
  辅助模型（NLI、句向量等）同样要过。参考 hallucination `web_demo/worker.py` 的 `_model_source()`。
- 「校验模型」对 hf 条目**只加一条信息项、不下载**（`ok=True`，稳定 id `local_snapshot`）：已完整 → `已下载到 <dir>`；
  否则 → `未下载，首次运行时下载到 <dir>`。校验仍是轻量请求。
- **新增轻量接口 `GET api/models/resolve?repo=<仓库 ID>`**：返回 §1.1 第 2 条同构的 JSON（直接 `return snapshot_status(repo)`）。
  环境卡片据此显示「本地已有」提示（§3.4）；嵌入 hub 时卡片也会回退到 hub 的同名接口，所以这个接口主要服务 standalone。

### 3.3 本地模型下拉

扫描范围必须覆盖两层：`models/*` 与 `models/*/*`（有 revision 的章再加 `*/*/revision-*`），用 `is_complete` 过滤，
两层目录的显示名用 `org/name`。参考：`hallucination/src/hallucination/model_paths.py` 的 `local_models()`、
`alignment_toolkit/docs/server.py` 的 `local_model_options()`。
下拉候选项的 `path` 必须是绝对路径（hub 的 YAML 校验与前端配置都按绝对路径处理）。

### 3.4 文案与提示

- **来源说明**：每个角色的来源单选组下方有一行灰色提示（`ec-hint` 样式），两种来源都适用，词典键 `envcard.hint.models`：
  「首次使用若没有本地模型，可选择「HuggingFace 仓库」填写仓库 ID，首次运行时下载到仓库根目录的 `models/<org>/<name>`；
  之后在「本地路径」的下拉框中即可直接选择，无需重复下载。」
- **本地已有**：来源为 hf、且仓库 ID 在 `models/` 下已有完整副本时，该行换成 `envcard.hint.local`：「本地已有：{path}，运行时直接使用，不会重复下载。」
  卡片在仓库 ID 输入框 change 后依次请求 `api/models/resolve?repo=…`、`../../api/models/resolve?repo=…`；
  尚未下载、ID 不合法或两个接口都不可用时保持来源说明。只查目录、不下载。
- 本地路径输入框的 placeholder 改成 `…/models/<org>/<name>` 的样子（`envcard.field.path_placeholder`），不要再出现别的机器的绝对路径。
- 词典键加在 `lang/shared.js` 的 `envcard.*` 一组：`envcard.hint.models`、`envcard.hint.local`、`envcard.check.local_snapshot`，
  `zh` / `en` 两份都要；服务端校验项文案放各章的 `messages/{zh,en}.json`（`check.local_snapshot[.present|.missing]`）。
  仓库级检查 `tests/test_english_version.py` 的 `checks` 元组里登记新校验项 id。

### 3.5 共享件同步（env-card.js / lang/shared.js）

各章的 `env-card.js` 是**各自目录下的一份独立文件**，页面只加载自己那份，改一章不影响其他章。幻觉章的那份是"拷贝源"：
它是最新版本，别的章要不要跟、什么时候跟，由各章作者自己决定，不会自动同步。

提示逻辑在共享件 `env-card.js`（函数 `showSnapshotHint`）里，**不单独改各章的拷贝**：从 hallucination 同步
`web_demo/static/env-card.js`、`web_demo/static/lang/shared.js`（以及依赖的运行库 `lang.js`），规则见 `ENGLISH_VERSION.md` §3.3。

**同步 `env-card.js` 前要知道**：幻觉章这份自 2026-12-04 起还带了新的复制语义（`ENV_CARD.md` §1）——嵌入 hub 时只在
首次打开、hub「重置」（`?reset=1`）、本章服务重启三种情况复制总览的模型与设备/精度/seed，其余加载沿用本章卡片保存的值。
其中"服务重启"靠 `GET api/health` 返回的 `started_at`（服务启动时刻）识别：

- 本章的 `api/health` 没有 `started_at` 也能工作，只是识别不了服务重启（每次服务重启后沿用本章保存的值，不重新复制）；
- 想完整生效，就在本章的 health 响应里加一个 `started_at`（参考 `hallucination/web_demo/server.py` 的 `STARTED_AT`）；
- 卡片脚本在**加载时**同步读取地址里的 `reset=1`（hub 会在 iframe load 后把它从地址栏去掉，异步初始化时再读就晚了），
  照抄时保留 `RESET_AT_LOAD` 这一行。
env-card 仍是硬编码中文旧版拷贝的章（MarkSec、Jailbreak、guardrail）先按 §3.4 的文案在 `renderRoleFields` 里手写同样的提示，
下次从 hallucination 同步共享件时再换成词典键。

## 4. 各章任务清单

### hallucination（第六章）— ✅ 已完成，是其余各章的拷贝源

1. **适配器** `src/hallucination/hub_adapter.py`：`_model_binding()` 的 hf 分支与 `_model_string()` 都过 `resolve_model_path()`，
   `default` / `nli` / `embedding` 三个角色全覆盖。
2. **工作台前端** `web_demo/worker.py`：`_model_source()` 在主模型（`WorkerContext.backend`）、评审模型（`_JudgeBackend`）、
   NLI 与句向量（`AuxModels`）加载前解析；下载日志走 stderr。
3. **下拉、校验与查询** `web_demo/server.py`：`local_models()` 扫两层；`validate_entry()` 的 hf 分支加 `local_snapshot` 信息项；
   `GET /api/models/resolve`。
4. **环境卡片（拷贝源）** `web_demo/static/env-card.js` 的 `renderRoleBlock` / `renderRoleFields` 加 §3.4 的提示；
   词典键在 `web_demo/static/lang/shared.js`。
   **其余各章同步共享件时以这一份为准。**
5. **下载进度与镜像**（`model_paths.py`）：下载在后台线程进行，每秒量一次目标目录大小并经 `progress(stage, **info)` 回调
   （`download`：`received`、`total`（Hub 不应答时为 `None`，此时只报已下载量）、`target`）；总大小另起线程向 Hub 取，取得慢不拖累进度。
   `DEFAULT_HF_ENDPOINT` / `use_default_hf_endpoint()` 提供镜像默认；`chapter.yaml` 的 `env.HF_ENDPOINT` 同值（机器已设置时不覆盖）。
6. **页面提示**（`web_demo/worker.py` + `static/real.js`）：`_model_progress()` 把进度回调转成状态块——`local_model`、
   `downloading`（带已下载 / 总大小 / 百分比；开始下载 20 秒后仍是 0 字节时换成「检查网络」的提示）、`downloaded`；
   页面在回答气泡里显示最新阶段（`showPhase()`），同时进运行日志框（§1「运行日志框」）。
7. **环境卡片（拷贝源）的复制语义**：见 §3.5 与 `ENV_CARD.md` §1。
8. 测试：`tests/test_model_paths.py`（目录规则、下载、进度回调、镜像默认、适配器）、`tests/web_demo/test_model_source.py`
   （worker 接入、状态块顺序与文案、下载进度 25%、停滞提示、镜像默认先于 huggingface_hub 导入）、
   `tests/web_demo/test_env_card.py` / `test_lang.py`（校验信息项与查询接口）、`tests/web_demo/test_env_card.cjs`
   （卡片提示 + 复制语义的六个场景）、`tests/web_demo/test_run_log.py` 与 `test_real_worker_mode.py`（日志块、停止实验）。
   浏览器实测脚本 `tests/web_demo/live.browser.cjs`。

### data-watermark-toolkit（第二章）— 必改 4 项

1. **适配器** `serve/hub_adapter.py`：`run()` 里取得 `entry_str` 后立刻 `entry_str = resolve_model_path(entry_str)`，
   必须在 `_build_runtime()` **之前**。这样 `offline = local.is_dir()` 自动为真，训练子进程带 `HF_HUB_OFFLINE=1`，
   `hf_home` 不再需要，`_build_runtime` 本身不用改。`model_note` 的判断也随之自然变对。
2. **实验台前端** `serve/server.py`：`normalize_runtime()` 已允许"关闭离线模式 + 仓库 ID"；在启动实验子进程处
   （`child = child_env(runtime)`，约 1187 行）之前解析并把结果写回 `runtime["model"]["name"]`，`offline` 置真。
   `model_options()`（约 256 行）目前只列 `LOCAL_MODEL_NAMES` 固定名单，改为扫描 `<仓库根>/models` 两层。
3. **环境卡片**：按 §3.4 加提示。测试加在 `serve/tests/test_hub_adapter.py`，monkeypatch `huggingface_hub.snapshot_download`。
4. **`GET api/models/resolve`**（§3.2），standalone 时卡片的「本地已有」提示靠它。

### MarkSec — 必改 3 项（已有零件，只差接线）

`src/util/hf_download.py` 已有 `model_target_dir(models_root, repo_id)`（就是 `models_root / repo_id`）和
`download_repo_snapshot()`（支持 `endpoint` 镜像、`token`）；`src/util/env.py` 的 `resolve_model_path()` 只在
`HF_MODELS_ROOT` 已设置**且目录已存在**时解析，从不下载——所以 hub 路径上等于没生效。

1. **解析函数**：在 `src/util/env.py` 的 `resolve_model_path()` 里补上"目录不存在则下载"（用
   `download_repo_snapshot`，保留镜像支持），完整性判断用 §1 的 `is_complete`，查本地加平铺布局回退；`models_root` 缺省取 §1 的仓库根判定，
   不再依赖调用方先设 `HF_MODELS_ROOT`。目录布局保持 `models/<org>/<name>` 不变。
2. **两个加载入口**：`src/hub_adapter.py` 的 `run()`（`model_id=_entry_string(entry)`，约 322 行）与
   `src/api/worker.py`（worker 子进程里 `Settings(**request['settings'])` 之后、构造 `ToolkitEngine` 之前）都解析一次。
   `src/api/app.py` 的 206–207 / 224–225 / 266–267 行（env-card 保存 → `model_id` / `local_files_only`）不用动。
3. **下拉与提示**：嵌入 hub 时 `env-card.js` 回落到的 `../../api/models/local` 现已扫两层，下拉不用再改；
   standalone 需要本章自己的 `GET api/models/local` 与 `GET api/models/resolve`（都是轻量目录检查）。
   环境卡片按 §3.4 加提示（`renderRoleFields`，约 345 行起）。

### Jailbreak-tookit — 必改 4 项

1. **适配器** `src/textbook_toolkit/hub_adapter.py`：约 243 行 `model_id = _entry_string(entry)` 改为解析后的路径；
   下一行 `display_name = Path(model_id).name` 不用改（目录名就是仓库名）。
2. **教学前端** `website/`：`Runtime` 把 `model_path` 交给 `website/worker.py`（约 101 行 `LiveBackend.from_pretrained`），
   在 worker 里加载前解析。`website/server.py` 的 `local_models()`（约 104 行）扫描改为两层；
   `MODELS_DIR`（约 65 行）已是 `<仓库根>/models`，不用动。
3. **`GET api/models/resolve`**（§3.2）。
4. **环境卡片** `website/dist/env-card.js`：`renderRoleFields`（约 347 行）placeholder 改掉 `/data2/models/…`，
   按 §3.4 加提示（这份 env-card 的标签仍是硬编码中文，照旧直接写字符串）。

### guardrail_toolkit（第五章）— 必改 3 项

1. **适配器** `src/guardrail_toolkit/hub_adapter.py`：约 158–166 行 `VllmProcess(_entry_string(target_entry), …)` 与
   `XGuard(_entry_string(guard_entry), …)` 的两个参数都先解析。**必须在拉起 vLLM 之前完成**——给 vLLM 一个仓库 ID，
   它会自己下到 HF 缓存。护栏 8B + 生成 9B 首次下载约 30 GB 以上，日志要能看出进度。
2. **前端服务**：hub 把两个角色渲染进 `start.py --config`，`settings.model_entry()`（`settings.py` 约 55 行）按
   "绝对路径 → 本地，否则 → hf" 分类。在生命周期工厂**实际构造** `XGuard` / `VllmProcess` 的地方解析
   （即首次真实请求、懒加载那一刻），`/health` 与状态查询保持零下载。`settings.local_models()`（约 198 行）改为两层。
   `requires: [tokenizer_config.id2risk]` 的校验由 hub 在下载后的本地路径上做，不用额外处理。
3. **环境卡片**：按 §3.4 加提示。

### alignment_toolkit / unlearning_toolkit — 可选补强

两章已达标。可选：unlearning 的 `resolve_model_path` 里"目录存在就跳过"换成 `is_complete`，查本地加平铺布局回退；
alignment 的 `local_model_directory` 只认 `models/<org>/<name>`——hub 命中平铺副本时会直接传本地路径，所以经 hub 不受影响，
standalone 时可同样加回退；alignment 的 `local_model_options()` 对两层目录显示 `org/name` 而不是只显示 `path.name`。

## 5. 验收清单（每章逐条过）

1. 清掉 `models/` 下该仓库后用 hf 跑一次真实实验：权重出现在 `models/<org>/<name>`，`~/.cache/huggingface` 没有新增。
2. 断网（`HF_HUB_OFFLINE=1`）再跑一次：直接复用本地目录，成功。
3. 环境卡片 / 总览页切到「本地路径」：下拉里出现该模型（显示 `org/name`），选中后运行成功。
4. `/health`、校验模型、预设回放、GPU 列表：都不触发下载（可临时把 `snapshot_download` 换成会报错的桩验证）。
5. 手动删掉一个权重分片再跑：会续传补全，而不是加载失败。
6. **选 HuggingFace 但本地已有完整副本**（含平铺的 `models/<name>`）：章内卡片提示显示本地路径；
   一键运行的会话 `config.yaml` 里该角色是 `local_path` + 本地路径，`status.json` 有 `model_resolution`；
   `~/.cache/huggingface` 没有新增，也没有出现 `models/<org>/<name>` 的重复副本。
7. standalone 启动（不经 hub）重复第 6 条：校验显示「已下载到 …」，卡片提示显示本地路径，运行不下载。
8. 本机连不上 huggingface.co 时（不设 `HF_ENDPOINT`）仍能下载：默认走 `https://hf-mirror.com`；机器自己设了 `HF_ENDPOINT` 则以它为准。
9. 下载过程中页面上能看到已下载量 / 总大小 / 百分比；连不上时有「检查网络」的提示，而不是一直停在 0 B。
10. 在 hub 里打开本章、在本章环境卡片里改主模型后刷新页面：改动的值还在，没有被总览的模型覆盖；
    点 hub「重置」或重启本章服务后才重新复制总览的值。
11. 自动化测试：monkeypatch `huggingface_hub.snapshot_download`，断言目标目录是 `models/<org>/<name>`、同一仓库只下一次、
   `source=local_path` 的条目不触发下载、本地已有副本（含平铺布局）时不触发下载。
   参考 `hallucination/tests/test_model_paths.py`、`unlearning_toolkit/tests/test_model_download_pipeline.py`、
   `alignment_toolkit/tests/test_output_paths.py`。

## 6. hub 侧（hub 维护者负责，各章无需处理）

已实现（§1.1）：两个参数出口先查本地并改传本地路径、`GET /api/models/resolve`、`GET /api/models/local` 扫两层、
`POST /api/models/validate` 的「本地副本」信息项、总览页选 HuggingFace 时的「本地已有」提示。
总览页「模型与运行环境」的提示文案指向 `models/`（路径取自 `/api/hub-info` 的 `models_root`）。

尚未实现：在总览页**主动下载**模型的入口（把下载从"首次真实运行时被动等待"变成用户可见的操作）。
在此之前，下载仍只发生在各章的真实运行路径上（§1「下载时机」）。
