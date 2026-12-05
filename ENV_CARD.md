# 工具包前端「环境设置」内置卡片规范（各章作者适配标准）

> 「环境设置」卡片（即模型 / 设备 / 精度 / seed 的设置能力）**内置于各章 toolkit 自己的前端**。
> 独立启动即可完整配置模型并运行；嵌入 hub 时初始化**直接复制**总览公共参数填入输入框，
> 之后输入框属于本章，可自由修改并即时生效。hub 章节页不再渲染参数卡片。
>
> 本文是各章适配的唯一验收标准。**参考实现 = hallucination `web_demo`**（卡片模板
> `env-card.js` + `/api/env-card` + `api/real/validate`），改造时以参考实现为基线直接抄。

## 0. 设计原则（与旧版 hub 卡片的差异）

| 旧版（hub 章节页卡片，已移除） | 新版（章节前端内置） |
| --- | --- |
| 卡片在 hub 侧 `chapter.js` 渲染，位于 iframe 上方 | 配置在各章页面内（无面板的章加卡片，见 §3 形态 B） |
| 「覆盖本章运行环境」「同公共模型」勾选框三态语义 | **复制语义**：嵌入时把 hub 值一次性填入输入框，无任何勾选框，输入框可直接改 |
| 章节前端只通过 postMessage 上报方法所需角色 | 章节前端持有配置，变更回传 hub（§1 协议） |
| 修改后需点「启动」重启才生效 | 卡片无应用按钮：变更自动同步本章后端，按各章语义生效（下次调用 / 下次实验 / 重启，R5） |

**UI 一致性**：形态 B 的「环境设置」卡片**必须与参考实现完全同款**——`env-card.js`
自包含全部样式（`ec-` 前缀，随脚本注入），各章拷贝后**只改 init 配置、不改任何样式**，
保证六个章节的卡片观感、交互完全一致（面板卡片底色 / 边框 / 圆角、`<编号> 环境设置`
标题行、来源单选 + 输入框 + 本地模型下拉、「校验模型」按钮、折叠行为）。
已有配置面板的章节走形态 A（§2），只要求面板默认值复制 hub 设置。

## 1. 继承与回传协议（localStorage 键与消息）

| 键 | 写入方 | 内容 | 用途 |
| --- | --- | --- | --- |
| `hub.common.v1` | hub | `{model:{source,path,repo,api}, device, dtype, seed}` | 总览公共参数；章节前端**只读** |
| `hub.env.{toolkit}.v1` | 章节前端（嵌入态） | `{env:{device,dtype,seed}, roles:{role:{entry}}}` | hub 服务启动 / 一键 YAML 的参数来源（schema 与 hub `ChapterEnvStore` 兼容） |
| `envcard.{toolkit}.v1` | 章节前端（嵌入 + standalone） | 同上 + `collapsed` + `server`（上次的服务启动标识，用于判断服务是否重启） | 记忆上次使用值；嵌入态下刷新时沿用 |

- **嵌入检测**：`window.parent !== window && localStorage.getItem("hub.common.v1")` 为真。
  iframe 经 hub 同源反代（`/proxy/{toolkit}/`）加载，同源读 localStorage 无需 postMessage。
- **复制规则（嵌入态，只在首次打开 / 重置 / 服务重启时复制；其余加载沿用本章保存值）**：
  - `default` 角色条目 ← `hub.common.v1` 的模型（与 hub `CommonStore.entry(common)` 同构：
    `{source:"local_path", path}` / `{source:"hf", repo}` / `{source:"api", api:{...}}`；
    复制出的来源不在该角色 `accepts` 内时回退角色默认值）；
  - 其他角色条目 ← `envcard.{toolkit}.v1` 上次值，否则该角色默认值；
  - `device / dtype / seed` ← `hub.common.v1`（缺省 auto / auto / 0）；
  - 复制后不再监听 hub 变化（避免改写用户已输入的内容）；**之后的加载（刷新、切回本章）沿用
    `envcard.{toolkit}.v1` 保存的值**，主模型与设备/精度/seed 都不再被 hub 覆盖。重新复制只有两种时机：
    hub「重置」（iframe 地址带 `?reset=1`：清掉本章全部保存值再复制；该参数要在脚本加载时同步读取，
    hub 会在 iframe load 后把它从地址栏去掉）；本章服务重新启动（`api/health` 的 `started_at` 与保存的
    `server` 不同：只重新复制主模型与设备/精度/seed，辅助模型保留）。
  - hub 没填模型时不产生空条目：回到本章上次的值，再回退角色默认值。
- **standalone 初始化**：`envcard.{toolkit}.v1` 上次值 → server 默认值。
- **回传（仅嵌入态，每次变更后）**：
  1. 写 `hub.env.{toolkit}.v1`（上述 schema；可选角色条目为空时省略该键）；
  2. `window.parent.postMessage({type:"trustllm-hub-env",
     common:{device,dtype,seed}, models:{role:entry}}, "*")`。
     hub 据此更新服务启动与一键 YAML 参数（§4）。可选角色条目为空时不进 `models`，
     由章节侧回退默认（与 hub 旧 `collectRoles` 行为一致）。

## 2. 形态 A：已有配置面板（datamark / alignment）

不新增卡片，只核对两点：

- [ ] **初始化复制**：面板字段默认值来自 hub 设置（仅首次 / 重置 / 服务重启，见 §1）。
  - datamark：`serve/server.py::runtime_meta()` 已从 hub 渲染配置（`--config`）取
    模型/设备/dtype/seed 经 `GET api/meta` 下发，面板 `renderRuntime()` 以此为默认 ✅；
  - alignment：`docs/server.py::hub_model()` 读 `ALIGNMENT_HUB_CONFIG`，
    `console.js::initialize()` 已把 `hub_model` 填入 `#model` 输入框 ✅（每次加载即复制，
    与复制语义一致）。
- [ ] **（可选增强）回传**：面板变更写 `hub.env.{toolkit}.v1` + postMessage（§1）。
  未回传时 hub 服务启动 / 一键 YAML 仍用 hub 公共参数（现状），不影响使用。

## 3. 形态 B：内置卡片（hallucination / jailbreak / marksec / guardrail）

复制参考实现 `hallucination/web_demo/static/env-card.js` 到本章 static 目录
（拷贝式共享，同 `update.js` 惯例），页面加挂载点与 init 片段。
**样式要求**：卡片全部视觉（面板卡片底色 / 边框 / 圆角 / 标题字号、
`<编号> 环境设置` 标题行 + 折叠箭头、设备/dtype/seed 三字段行、「本章模型」角色卡
（来源单选 → 路径输入 + 本地模型下拉）、「校验模型」按钮 + 校验结果列表）都由
`env-card.js` 注入的 `ec-*` 样式提供，；章节差异只体现在 init 参数里
（roles / sources / validateUrl / onChange）。

```html
<div id="env-card"></div>
<!-- env-card.js 的文案走词典：先加载共享件词典 lang/shared.js 与运行库 lang.js
     （ENGLISH_VERSION.md §3.3），再加载 env-card.js。 -->
<script src="lang/shared.js"></script>
<script src="lang.js" data-toolkit="jailbreak" data-health="api/health"></script>
<script src="env-card.js"></script>
<script>
  EnvCard.init({
    toolkit: "jailbreak",
    mount: document.getElementById("env-card"),
    step: "02",                          // 卡片编号；本章后续卡片的序号相应顺延
    rolesUrl: "api/env-card",
    roles: [ /* 必须提供兜底（与 chapter.yaml models: 段同构、与 server 端点同步维护）：
               rolesUrl 不可用时（旧服务进程/纯静态部署）卡片仍完整渲染 */ ],
    sources: ["local_path", "hf"],       // 本章实时后端支持的来源（R8）
    validateUrl: "api/real/validate",    // 缺省时仅做浏览器端格式检查
    onChange: async (state) => { /* 变更自动同步：state={env, models}，调本章配置端点 */ },
  });
</script>
```

> 经 hub 同源反代访问时，`lang.js` 读得到 hub 的语言偏好，卡片随 hub 的语言显示；
> 独立启动时用页面自己的语言。卡片的接口请求都带当前语言（请求头 `X-TrustLLM-Lang`），
> 服务端据此返回角色标题与校验项名（各章服务端的参考实现在 hallucination `web_demo/lang.py`）。

> 经验：各章静态服务应发送 `Cache-Control: no-cache`（参考 hallucination
> `server.py` 静态分支），否则页面迭代后 iframe 可能拿到旧缓存——卡片"消失"
> 多半是旧页面 + 旧服务进程的组合，重启交互前端 + 强制刷新即可恢复。

### 验收标准

- **R1 位置与样式**：卡片在页面模式切换条（或页头）之下、主区之上；显示时机由各章决定
  （hallucination 仅实时模型模式显示——预设回放零模型调用，不需要模型配置）。
  **UI 与参考实现逐项一致**（样式随 `env-card.js` 注入，各章不改）：
  - 卡片容器 = 所在页面面板卡片同款（底色 / 边框 / 圆角 / 内边距 / 标题字号）；
  - 标题行 = `<浅灰等宽编号> 环境设置` + 右侧折叠箭头（编号由 init 的 `step` 传入；
    **插入编号后，本章后续卡片的序号必须相应顺延**）；头部无任何小字
    （无眉题、无「复制自 hub」徽标、无摘要行）；可折叠，折叠状态持久化；
  - 正文 = 设备 / 精度 dtype / 随机种子 seed 三字段一行 → 「本章模型」角色卡
    （每角色：来源单选 → 本地路径输入框（带本地模型下拉，R7）/ HF 仓库 ID 输入框）
    → 「校验模型」按钮 + 校验结果列表。
  本地模型下拉已升级为与 hub 总览一致的 combobox（见 R7），不再是 `<datalist>`。
- **R2 生效语义**：卡片不设应用按钮；变更（change 事件）经防抖 `onChange` 钩子自动同步本章后端，
  按各章生效语义生效（见 §5）。标题行不显示任何小字。
- **R3 复制继承**：嵌入态初始化按 §1 复制；**无**「覆盖 / 同公共模型」勾选框；
  输入框可直接修改。
- **R4 回传与持久化**：变更（change 事件，即失焦/选中后）写 §1 两个键并 postMessage。
- **R5 自动同步**：无「应用到后端」按钮；`onChange` 收到完整快照（`{env, models}`）后由各章
  调自己的配置端点，生效语义：hallucination 写待用配置、下次真实调用生效；
  jailbreak 下次实验；marksec 下次运行；guardrail 重启后。
- **R6 校验**：「校验模型」对每个角色做轻量检查（不加载权重）：
  本地路径 → 目录存在 / `config.json` / `tokenizer_config.json`；hf → `org/model` 格式；
  api → `base_url` 与 Key 环境变量名非空。响应 `{ok, checks:[{id, name, ok, detail}]}`，
  与 hub `/api/models/validate` 报告同构。`id` 稳定，界面按它查词典；`name` 按请求语言返回。
- **R7 本地模型下拉（hub 总览同款 combobox）**：依次请求 `api/models/local`、
  `../../api/models/local`（响应 `[{name, path}]`，hub 同源反代下第二个命中）；
  都失败降级为纯输入框。候选为**名称 + 路径两行**条目，按输入过滤，
  支持键盘 ↑↓ / Enter / Escape；面板挂 body 固定定位（与输入框同宽、不被滚动
  容器裁剪，下方空间不足时向上弹）；`mousedown` 接管选中使输入框不失焦。
  设备下拉同理尝试 `../../api/devices`，多卡显示每卡名称与空闲显存，
  失败降级为静态 `cuda:0..7` 选项。
- **R8 来源单选**：每角色单选项 = 角色 `accepts` ∩ 本章实时后端支持的来源
  （如 hallucination 实时面仅 local_path/hf——api 模型仅批量链路支持）。
- **R9 角色不按方法锁定**：工作台的使用流程是先校验模型、再生成、最后才选方法，
  所以**不得**以「当前方法不需要」为由锁定角色输入框，所有角色始终可编辑
  （hallucination 曾按方法锁定 NLI / 句向量，已移除）。`EnvCard.setModelNeeds({role: bool})`
  仅供与「当前方法」无关的阶段联动使用（调用方自带判断，如 guardrail 仅聊天阶段需要
  生成模型），不再向 hub postMessage `trustllm-hub-model-needs`。
- **R10 本地快照提示**（仓库根 `MODEL_SNAPSHOT.md` §3.4）：每个角色的来源单选组下方有一行灰色说明
  （`ec-hint`，`envcard.hint.models`），两种来源都适用。来源为 hf 时，仓库 ID 输入框 change 后依次请求
  `api/models/resolve?repo=<仓库 ID>`、`../../api/models/resolve?repo=<仓库 ID>`（响应
  `{repo, local, path?, target?}`，只查目录、不下载）；`local` 为真时该行换成 `envcard.hint.local`（显示本地路径，
  说明不会重复下载）。尚未下载、ID 不合法或两个接口都不可用时保持来源说明。查询接口缺失时卡片功能不受影响。

## 4. hub 侧协议（已实现，章节作者无需改 hub）

- 章节页参数卡片已移除（`chapter.html` 仅留一行提示）；hub `chapter.js`：
  - 服务启动 / 一键 YAML 的 `models / common` 从 `hub.env.{toolkit}.v1` 读；
    store 未写入时回退 hub 公共参数 + `chapter.yaml` 默认（首次自动启动即此状态）；
  - 监听 `message` 的 `trustllm-hub-env` 与 `storage` 事件，实时采纳章节回传值；
  - 顶栏「启动 / 停止交互服务」照旧；改配置后需重启的章节（guardrail）由用户点这两个按钮。
- `trustllm-hub-params`（章节参数回传）保留不变。

## 5. 各章现状速查与适配要点

> **注意（auto 设备）**：hub 渲染启动配置时会把 `device: auto` 解析成具体 `cuda:N`，
> 但卡片自动同步传给章节后端的是字面量 `auto`——各章加载模型的代码必须自行把
> `auto / 空值` 解析成 torch / vLLM 可接受的值（参考 hallucination `worker.py` 的
> `_resolve_device`：多卡选空闲显存最大，异常兜底 cpu），否则真实调用会报
> "Expected one of cpu, cuda, … device string: auto"。

| 章节 | 形态 | 生效语义 | 状态 |
| --- | --- | --- | --- |
| hallucination | B | 变更自动同步 `api/real/config`（写待用配置），下次真实调用生效；worker 把 `auto` 解析为具体设备（多卡选空闲最大，`_resolve_device`） | ✅ 参考实现 |
| jailbreak | B | 下次实验：worker 每次实验重新加载；需新增 `POST api/config` 更新运行时 model_cfg | 待适配 |
| marksec | B | 下次运行：需新增 `POST v1/config` 换 `Settings` 并卸载已加载模型，下次调用自动重载 | 待适配 |
| guardrail | B | 重启后：卡片保存写 `config.local.json` 并提示重启；hub 内用顶栏停止/启动，standalone 重跑 `python start.py` | 待适配 |
| datamark | A | 按次提交：面板 env 随每次 `api/run` 提交，默认值已复制 hub（`api/meta`） | 核对即可 |
| alignment | A | 按次提交：训练任务读表单，`initialize()` 已复制 `hub_model` | 核对即可 |

## 6. 参考实现文件清单（hallucination）

- `web_demo/static/env-card.js` —— 卡片模板主拷贝（其他章复制后只改 init 配置）；
- `web_demo/static/lang.js`、`web_demo/static/lang/shared.js` —— 运行库与共享件词典（拷贝件，
  规范见仓库根 `ENGLISH_VERSION.md` §3.3）；`web_demo/lang.py` —— 服务端解析请求语言、按语言取文案的参考实现；
- `web_demo/static/index.html` —— `nav.mode-tabs` 后挂载点 + init 片段；
- `web_demo/server.py` —— `GET /api/env-card`（roles，与 `chapter.yaml` 的
  `models:` 段同步维护）+ `POST api/real/validate`（R6 轻量校验）+
  `POST api/real/config`（R5 自动同步：接收主模型/设备/精度与辅助模型来源）+
  `GET api/models/resolve`（R10：仓库 ID 在 `models/` 下是否已有完整副本）；
- `tests/web_demo/test_env_card.py`、`tests/web_demo/test_env_card.cjs` —— 端点与组件测试。
