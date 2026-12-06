# 工具包英文版规范（hub 与各章中英文双版本）

> 目标：hub 和每个章节工具包都提供中文、英文两个版本，**代码只有一套**，每个组件仍可独立启动。
> 本文是 hub 与各章适配的统一标准，地位同 `ENV_CARD.md`、`MODEL_LIFECYCLE.md`。
> 状态：**hallucination 已按本规范实现**（§8.1），是其他组件的参考实现。hub 侧已完成一部分，§2 各节标明了已做与未做；其余组件尚未实施。
> 实施过程中发现的与原方案不符之处已直接改进正文，并在 §8.1 集中列出。

## 0. 原则与范围

**原则**

1. 逻辑只有一份。不新增按语言区分的页面或服务副本；两种语言的差异只能是数据。
2. 界面外壳的文案放前端词典；服务端返回的人读文案按请求语言返回。
3. 每种语言一个内容包。示例 prompt、方法模板、回放数据按语言分别设计和录制，不是互译。

**改造起点**

- hub 的外壳已是双语，运行库是 `hub/src/trustllm_hub/static/lang.js`（与各章共享同一份），词典在 `lang/zh.js`、`lang/en.js`。
- 章节的标题与简介优先取各章的 `chapter.en.yaml`。目前只有 hallucination 有覆盖层，其余章节的英文暂由 hub 的兜底表 `lang/chapters.en.js` 提供。
- 仍是中文的部分：`chapter.js` 的 marksec / unlearning 专用文案、`app.js` 与 `shell.js` 里词典之外的少数文案、hub 后端报错、代理 503 页；没有英文覆盖层的章节，参数标题和模型角色标题也是中文。
- 各章前端都是中文；只有 MarkSec 的示例与回放已是中英双份。

**不在范围内**：代码注释、文档字符串、控制台日志（`print`）、命令行帮助与 CLI 输出、notebook 输出。README 等文档按需。「逻辑文件里没有硬编码中文」的检查同样跳过这几类。

## 1. 语言的来源

语言只有 `zh`、`en` 两个值。`zh` 是基准，其他值一律按 `zh` 处理。

| 场景 | 解析顺序（从高到低） | 切换方式 |
| --- | --- | --- |
| hub 页面 | URL `?lang=` → `localStorage["hub.lang.v1"]` → hub 配置 `default_lang` → `zh` | 右上角切换，整页刷新（现状） |
| 章节前端，嵌入 hub | URL `?lang=` → `hub.lang.v1` → `zh` | 不提供切换，跟随 hub |
| 章节前端，独立启动 | URL `?lang=` → `localStorage["lang.{toolkit}.v1"]` → 健康检查的 `default_lang` → `zh` | 页面自带切换，整页刷新 |
| 章节服务端，每个请求 | 请求显式传入（§3.1）→ 环境变量 `TRUSTLLM_LANG` → `zh` | — |
| 子进程：worker、训练、hub_adapter | 环境变量 `TRUSTLLM_LANG`，缺省 `zh` | — |

- 语言必须是浏览器端的偏好并随请求传递。hub 可以对局域网开放，两个浏览器可能用不同语言，所以不能做成服务端全局配置。
- hub 页面收到合法的 `?lang=` 时写入 `hub.lang.v1`，之后的页面沿用。
- hub 构造章节 iframe 时把语言写进 URL（§2.4）。同源反代下章节还能直接读 `hub.lang.v1`，章节内跳到其他页面（如 guardrail 的 `api.html`）后语言不丢。
- 嵌入判定沿用 ENV_CARD §1：`window.parent !== window && localStorage.getItem("hub.common.v1")`。
- `hub.lang.v1` 归 hub 所有，章节只读不写。
- URL 里的 `?lang=` 只在页面自己持有语言时记住（hub 页面写 `hub.lang.v1`，独立启动的章节写 `lang.{toolkit}.v1`）；嵌入态从不写。
- 页面的语言在脚本加载时同步解析。部署默认语言要请求健康检查才知道，所以是异步的：取到非中文的默认值后记住（仅本会话）并刷新一次，之后不再重复（§3.3）。

## 2. hub 侧接口

### 2.1 配置：`default_lang`

`hub.config.json` 新增 `"default_lang": "zh"`（`config.py` 的 `DEFAULTS`），可在 `hub.config.local.json` 覆盖。它只在浏览器没有偏好时生效，是「默认英文的 hub 部署」的开关：设为 `"en"`，再补齐各章的 `chapter.en.yaml` 和英文前端即可，不需要另一套 hub。

`GET /api/hub-info` 返回 `default_lang`。hub 前端首次访问（没有 `hub.lang.v1`）而 `default_lang` 不是 `zh` 时，写入后刷新一次。

### 2.2 存储键与消息

| 键 / 消息 | 归属 | 用途 |
| --- | --- | --- |
| `hub.lang.v1` | hub | hub 页面的语言；章节嵌入态只读 |
| `lang.{toolkit}.v1` | 章节 | 独立启动时的语言偏好 |
| `trustllm-hub-env`、`trustllm-hub-params`（现有） | — | 不变 |

不新增 postMessage 类型：hub 切换语言会整页刷新，iframe 随之重新加载。

### 2.3 清单：`chapter.yaml` 英文覆盖层

`chapter.yaml` 继续是中文基准，结构不变。旁边新增 `chapter.en.yaml`，只写需要翻译的字段：

```yaml
# chapter.en.yaml —— 清单英文覆盖层。列表项按 role / key 匹配 chapter.yaml，顺序无关。
lang: en
title: Hallucination Detection & Mitigation
brief: White-box / black-box / evidence-based detection and inference-time mitigation.
models:
  - {role: default, title: "Main model (the model being detected or mitigated)"}
  - {role: nli, title: "Auxiliary model · NLI (semantic entropy / SelfCheck-NLI)"}
params:
  - {key: method, title: "Mitigation method"}
  # default 仅 text / enum 类型可覆盖
  - {key: prompt, title: "Prompt", default: "Introduce the diet of blue whales."}
  # option_labels 只影响显示
  - {key: preset, option_labels: {hf_whitebox: "HF white-box", offline_toy: "Offline toy"}}
```

规则：

- 可覆盖字段：`title`、`brief`、`models[].title`、`params[].title`、`params[].default`（仅 `text`、`enum`，按原类型与选项校验）、`params[].option_labels`。
- 覆盖层里出现对不上的 `role` 或 `key`，hub 启动时抛 `ManifestError`。参数改名不会被悄悄漏掉。
- 没有覆盖层的章节按中文处理，只有中文版的章节不用改。
- `chapter.yaml` 另加一行能力声明 `frontend.languages: [zh, en]`（缺省 `[zh]`），表示该章前端支持哪些界面语言。hub 据此决定是否提示「该章节前端尚未提供英文版」。

hub 已实现这部分（`registry.py`、`app.py`）：启动时加载覆盖层并按上述规则校验；`GET /api/chapters` 按请求语言返回合并后的清单，并带 `languages` 字段标明该章自己提供文案的语言。

**每个组件都要新增 `chapter.en.yaml`**：至少写标题与简介，可以直接把 hub 兜底表 `hub/src/trustllm_hub/static/lang/chapters.en.js` 里该章的条目迁过去，然后删掉兜底条目；做英文版时再补全模型角色标题、参数标题、文本类默认值与枚举选项标签。

### 2.4 HTTP 接口变化

hub 前端的请求统一经 `HUB.api`（`app.js`）发出，在这里给所有请求加请求头 `X-TrustLLM-Lang`，各接口按请求语言返回。

| 接口 | 变化 |
| --- | --- |
| `GET /api/hub-info` | 增加 `default_lang` |
| `GET /api/chapters` | `title`、`brief`、`models[].title`、`params[].title`、`params[].default`、`params[].option_labels` 按请求语言返回；`frontend` 增加 `languages` |
| `GET /api/chapters/{toolkit}/server`、`…/server/start` | 返回的 `url` 带 `?lang=` |
| `POST /api/yaml`、`POST /api/runs` | `common` 接受可选的 `lang`（§2.5）；校验信息按请求语言返回 |
| `GET /proxy/{toolkit}/…` | 请求头与查询参数原样透传（现状已透传）；交互服务未启动时的 503 页按语言返回 |
| 服务端产出的文案 | `HTTPException.detail`、`/api/models/validate` 的 `checks[].name` 等按请求语言返回 |

章节标题、简介一律取 `/api/chapters` 的返回值。

已实现：`/api/hub-info` 的 `default_lang`；`/api/chapters` 按请求语言返回（hub 前端的请求经 `apiFetch` 自带 `X-TrustLLM-Lang`），包括章节标题、简介，以及有覆盖层的章节的模型角色标题、参数标题、文本类默认值与枚举选项标签。

未做：server 接口的 `url` 带 `?lang=`（各章目前靠读 `hub.lang.v1` 跟随 hub，不影响使用）、`common.lang`（§2.5）、校验信息与 503 页按语言返回。

### 2.5 一次性运行：`common.lang`

- 统一 YAML 的 `common` 节增加可选键 `lang`（`schema.py` 的 `_COMMON_KEYS`），取值 `zh` / `en`。未提供时不写入，旧 YAML 形状不变。
- 各章适配器对 `common` 都是按键按需读取（7 个已核对），适配器不得对 `common` 的未知键做校验。
- `chapter.js` 的 `composeConfig()` 把当前语言写进 `common.lang`，运行记录因此保留当时的语言。
- `runner.py` 启动适配器时，把 `common.lang`（缺省 `zh`）写入子进程环境变量 `TRUSTLLM_LANG`。适配器及其再派生的子进程只认这个环境变量（§3.5）。

### 2.6 要收进词典的硬编码

| 位置 | 内容 |
| --- | --- |
| `chapter.js:14-17、38-46、62-66、116-123、150、219-220` | marksec 快照面板的提示与报错 |
| `chapter.js:362-363、381-390` | unlearning / marksec 的对话框标题、按钮文字、`aria-label` |
| `app.js` | 设备下拉的「空闲 … GB」、本地模型下拉的提示与空状态 |
| `shell.js`、`chapter.js` 其余 | 非注释行含中文：`chapter.js` 32 处、`app.js` 5 处、`shell.js` 5 处 |
| `index.html`、`chapter.html`、`run.html:33` | 链接 `title="TrustAID 实验室主页"` |
| `schema.py`、`app.py`、`proxy.py:80-92` | 服务端中文信息与 503 页 |

已完成：hub 改用共享运行库 `lang.js`，词典拆到 `lang/zh.js`、`lang/en.js`，三个页面的静态文案改为 `data-text*` 标注。表里其余的硬编码仍待处理。

### 2.7 更新日志

各组件与 hub 在 `CHANGELOG.md` 旁增加 `CHANGELOG.en.md`。更新弹窗按语言取文件，英文文件不存在时回退中文文件。根 README 的「发布新版本」流程增加一条：同步 `chapter.en.yaml` 与 `CHANGELOG.en.md`。

## 3. 组件侧接口

每个章节工具包遵守同一组约定，独立运行与嵌入 hub 时相同。

### 3.1 请求级：`lang`

服务端对每个返回人读文案的接口解析语言，三种携带方式等价：

- 请求头 `X-TrustLLM-Lang: en`（前端统一请求封装使用）；
- 查询参数 `?lang=en`（页面 URL、链接、下载、iframe、`EventSource` 等无法设置请求头的场合）；
- JSON 请求体的 `lang` 字段（命令行调试）。

解析顺序：显式传入 → 环境变量 `TRUSTLLM_LANG` → `zh`。未携带时回落中文，老页面与脚本不受影响。

实现要点：

- **前端默认用请求头携带。** 统一请求封装只加请求头、不改 URL，现有的路由匹配不受影响。服务端要支持查询参数（页面地址、链接）时，路由要改成按去掉查询串的路径匹配（`urlsplit(self.path).path`）：各章的 stdlib 服务器大量使用 `self.path == "/api/…"` 原样比较，地址带上 `?lang=en` 就匹配不上。
- **语言只在 HTTP 入口解析一次。** 入口按「查询参数 > 请求头 > 请求体」解析并保存，之后的处理函数直接取用。处理函数里若再按请求体单独解析一次，请求体没有 `lang` 时会回落成中文，把请求头指定的语言盖掉。hallucination 实施时这个问题由接口测试查出。
- **请求语言随服务端的线程模型保存。** `http.server` 的 `ThreadingHTTPServer` 每个请求一个线程，用 `ContextVar` 保存即可。测试里每个用例结束后要复位，否则前一个测试设的语言会漏到后面的测试。
- 允许跨域的章节，预检响应的 `Access-Control-Allow-Headers` 加上 `X-TrustLLM-Lang`。
- 异步任务（越狱实验、护栏审计、DataMark 实验、训练）在提交时记录 `lang`，之后该任务的日志、状态和错误都用提交时的语言。
- 结构化条目（风险类别、校验项、状态、方法）带稳定的 `id` / `key`，界面文案由前端词典渲染。服务端只本地化自由文本：报错、判定说明、讲解。
- 解析语言不得触发模型加载或派发子进程（MODEL_LIFECYCLE 对轻量请求的约束不变）。

### 3.2 进程级：`TRUSTLLM_LANG`

服务端派发 worker、训练或实验子进程时，把本次请求的语言写入子进程环境变量 `TRUSTLLM_LANG`，子进程里的进度与报错文案据此输出。命令行单独运行时同理，不设置就是中文。

### 3.3 前端运行库：`lang.js`

`lang.js` 是共享拷贝件，惯例同 `env-card.js`：hub 与各章各放一份，内容字节一致。hub 与 hallucination 已在使用同一份（hub 在 `hub/src/trustllm_hub/static/lang.js`）。接口：

| 接口 | 说明 |
| --- | --- |
| `lang()` | 当前语言，按 §1 解析 |
| `setLang(next)` | 写入对应的存储键并整页刷新 |
| `t(key)`、`tf(key, params)` | 取词典文案；`tf` 替换 `{name}` 占位符；英文缺键回退中文 |
| `applyStaticText()` | 渲染 `data-text`（文本）、`data-text-mode="html"`（HTML）、`data-text-title`、`data-text-placeholder`、`data-text-aria-label`；同时设置 `<html lang>` |
| `apiFetch(url, options)` | 与 `fetch` 相同，自动加请求头 `X-TrustLLM-Lang` |
| `renderLangToggle(mount)` | 渲染「中文 / EN」切换；嵌入 hub 时自动隐藏 |
| `embedded()` | 是否嵌入 hub |
| `contentUrl(name)` | 当前语言内容包里的文件地址：`content/{lang}/{name}` |
| `localizedFile(name)` | 按语言加后缀的文件名：`CHANGELOG.md` → `CHANGELOG.en.md`（中文是基准，不加后缀） |
| `Lang.configure(options)` | 改配置并重新解析（测试与特殊页面用，不触发健康检查） |

这些接口同时以全局函数的形式提供（`lang()`、`setLang()`、`t()`、`tf()`、`applyStaticText()`、`apiFetch()`、`embedded()`、`renderLangToggle()`、`contentUrl()`、`localizedFile()`）。

**章节的标题与简介不在运行库里**，由 hub 的 `app.js` 里 `chapterTitle()` / `chapterBrief()` 取，顺序是：

1. 清单自带当前语言的覆盖层（`chapter.<lang>.yaml`；视图的 `languages` 字段列出）就用覆盖层里的文字。
2. 没有覆盖层的章节，英文查 hub 的兜底表 `lang/chapters.en.js`。
3. 兜底表里也没有，就显示基准文案。

词典放在 `lang/zh.js`、`lang/en.js`，挂到同一个全局对象上：

```js
// lang/en.js —— 组件词典，键集合与 lang/zh.js 一致
window.UI_TEXT = window.UI_TEXT || {};
window.UI_TEXT.en = Object.assign(window.UI_TEXT.en || {}, { "chat.title": "Model Q&A", "run.hint": "Send a prompt, then pick a method." });
```

- **加载顺序**：先加载词典（`lang/zh.js`、`lang/en.js`、`lang/shared.js`），再加载 `lang.js`，然后才是页面脚本。两份词典随页面一起加载，运行时按 `lang()` 选，没有异步请求；键名用点号分层，沿用 hub 现有写法。
- **配置写在 script 标签上**：`<script src="lang.js" data-toolkit="hallucination" data-health="api/health"></script>`。`data-toolkit` 决定独立启动时的存储键，不写就是 hub 页面；`data-health` 是健康检查地址，`data-hub-info` 是 hub 的 `/api/hub-info`。
- **共享件自带词典**：`env-card.js`、`update.js` 是跨章节拷贝件，它们的文案放在同样按拷贝分发的 `lang/shared.js`（中英在一起），运行库自己的切换按钮标签也在这个文件里。采用这两个共享件的页面要先加载 `lang.js` 和 `lang/shared.js`。
- **页面标记只写键、不留中文默认文案**：元素带 `data-text` 等属性但内容为空，由 `applyStaticText()` 填充。英文界面不会先闪一下中文，「逻辑文件里没有硬编码中文」的检查也才能通过。`lang.js` 放在 `<head>` 时，文档还在解析，会等 `DOMContentLoaded` 再渲染静态文案。

### 3.4 健康检查

各章现有的健康检查（`chapter.yaml` 的 `ready_path`）响应增加两个字段：

```json
{"ok": true, "languages": ["zh", "en"], "default_lang": "zh"}
```

`default_lang` 取自环境变量 `TRUSTLLM_LANG`，供独立启动且没有偏好的页面确定默认语言。

### 3.5 hub_adapter

适配器按环境变量 `TRUSTLLM_LANG` 输出 `result.json` 的块标题、摘要、失败原因，以及 `report.md` 的章节标题。产物语言以运行时的语言为准，不随运行详情页的当前语言变化。

适配器的文案表放在**包内**（hallucination：`src/hallucination/messages/{zh,en}.json`），随包分发；适配器不依赖前端服务目录。

## 4. 组件文件结构

### 4.1 目录模板

```
<组件>/
├─ chapter.yaml                 # 清单：中文基准，加 frontend.languages
├─ chapter.en.yaml              # 清单英文覆盖层
├─ CHANGELOG.md  CHANGELOG.en.md
├─ <服务端目录>/
│  ├─ lang.py                   # 服务端语言解析与文案（参考实现，各章照抄）
│  ├─ messages/{zh,en}.json     # 服务端文案：报错、状态、校验项名、角色标题、判定说明
│  ├─ content.py                # 读当前语言的内容包（服务端用）
│  └─ <现有代码>                 # 语言无关
├─ <包内>/messages/{zh,en}.json  # hub_adapter 的文案，随包分发
├─ <内容根>/
│  ├─ zh/                       # 中文内容包：index.json + 内容
│  └─ en/                       # 英文内容包，与 zh/ 同名同构
└─ <前端静态目录>/
   ├─ lang.js                   # 共享拷贝件
   ├─ lang/{zh,en}.js           # 界面词典
   ├─ lang/shared.js            # 共享件（env-card.js、update.js）的词典，也是拷贝件
   └─ <现有页面与脚本>
```

`<内容根>` 按组件选定（§8），原则是服务端和浏览器读同一份文件。内容包放在前端静态目录下时（hallucination 的 `static/content/`），服务端与浏览器读同一份文件，浏览器用相对地址直接取。浏览器需要、但不在其静态目录下的内容，由接口提供，前端不留副本。

### 4.2 四类内容各放哪里

| 类型 | 判断依据 | 放哪 |
| --- | --- | --- |
| 界面文案 | 按钮、标签、提示、报错，与具体实验无关 | `lang/*.js`（前端）、`messages/*.json`（服务端） |
| 教学内容 | 示例 prompt、方法模板、讲解、回放与录制数据 | 内容包 |
| 语言相关的数值 | 生成长度上限（120 字 / 100 词）、默认角色名 | 内容包里的字段 |
| 界面用的数据 | 随语言变化的匹配规则、列名，例如表格状态列的关键词 | 内容包（如 `ui.json`） |

- 同一段文字既在前端用、又在服务端用（如角色标题）时，以服务端的 `messages` 为准，前端经接口取。
- 服务端文案表的键：新增文案用稳定的键；存量代码里的中文字面量可以直接当键，不必大面积改 `raise`。
- 回放与录制数据属于内容包。guardrail 的 `presets.js`、MarkSec 的 `recorded/` 这类文件都归到这里。
- 与某个场景绑定的讲解，如果里面嵌着计算出来的数值（「对比后概率 97.6%」），模板写在该场景的内容里，代码只负责填值；通用的标题、表头、状态词才进 `messages`。

### 4.3 内容包规则

- **同构**：`zh/` 与 `en/` 的文件同名、结构相同。某种语言确实没有的文件，在该语言的 `index.json` 里用 `missing` 声明。
- **ID 与语言无关**：示例、方法、场景用稳定的 ID。回放与录制数据另带 `language` 字段，或 ID 里带语言（MarkSec 现状：`{示例}-{语言}-{水印}-{攻击}`）。
- **`index.json` 是清单**：列出本语言有哪些示例、方法、回放与录制组合，`missing` 声明缺失的文件。前端只按清单启用：清单里没有的组合禁用并提示，不假设另一种语言的组合也存在。hallucination 在当前语言没有回放数据时，会禁用「预设回放」页签并直接进入实时模型。
- **录制与内容绑定**：录制时记录请求或 prompt 的哈希。guardrail 的 `request_sha256`、MarkSec `recorded/index.json` 的 `sha256` 是现成做法。内容包的 prompt 改了，旧录制即判失效。
- **prompt 分别设计**：两种语言的示例 prompt 可以内容不同（MarkSec 现状），不是逐句翻译。
- **输入与生成数据分开维护**：人工只编辑输入（场景、规则、文案）。由计算得出的回放数据用脚本产出，不手改；测试保证生成数据与输入同步。hallucination 的脚本是 `scripts/build_demo_data.py`。
- **比对生成数据要用容差**：浮点数的末位在不同机器上可能不同。hallucination 在用的回放文件与在本机重新生成的结果，有 8 条的末位不一样。
- **标识必须一致**：两种语言的键、场景 id、方法 key、数值输入（logits、层号、种子）要完全相同，只有文字不同。hallucination 的测试逐项比较这些，并检查英文内容里没有汉字。

### 4.4 语言相关的算法差异

先尽量变成数据，放进内容包。确实是算法差异的，写成按语言选择的小策略模块，对外接口一致，例如 `tokenize(text, lang)`、`split_sentences(text, lang)`。业务逻辑里不写 `if lang == "en"` 分支，语言判断只出现在策略模块和 `lang.js` 里。

语言差异还可能藏在规则和样式里，不一定是算法：

- **规则数据**：离线演示后端的关键词规则（NLI 的矛盾词对、P(True) 的判定词）改成可传入的规则对象，默认值保持原有行为，其他语言的规则放内容包（hallucination 的 `fixtures.json`）。
- **界面用的匹配规则**：表格状态列靠关键词决定高亮，关键词和列名放进内容包（`ui.json`）。
- **布局**：不按中文的宽度写死留白或绝对定位。hallucination 模式条左侧的标签原先是按「选择模式」的宽度留 112px 并绝对定位，换成英文的「Choose a mode」就压到了按钮下面，改成按自身宽度排列才正常。英文版一定要在浏览器里实际看一遍。
- **一个正则同时处理两种文字的不算语言分支**：hallucination 的分词正则让汉字逐字、拉丁字母成词，两种语言共用，保留原样。

## 5. 接口汇总

| 方向 | 接口 | 变化 |
| --- | --- | --- |
| hub → 章节（嵌入） | `chapter.yaml`、`ready_path`、`/proxy/{toolkit}/`、`hub.common.v1`、`hub.env.{toolkit}.v1`、`trustllm-hub-env` | 不变 |
| hub → 章节（语言） | iframe URL 的 `?lang=`；只读 `hub.lang.v1` | 新增 |
| hub → 章节（清单） | `chapter.en.yaml`、`frontend.languages` | 新增，可选 |
| hub 配置 | `default_lang` | 新增 |
| hub HTTP | 请求头 `X-TrustLLM-Lang`；`/api/hub-info`、`/api/chapters`、server 接口的 `url`、`common.lang`、503 页 | §2.4 |
| hub → 适配器 | 环境变量 `TRUSTLLM_LANG`（来自 `common.lang`） | 新增 |
| 页面 → 章节服务端 | 请求头 `X-TrustLLM-Lang`、`?lang=`、请求体 `lang` | 新增，缺省中文 |
| 章节服务端 → 子进程 | 环境变量 `TRUSTLLM_LANG` | 新增 |
| 章节健康检查 | `languages`、`default_lang` 字段 | 新增 |
| 页面 → 内容包 | `content/{lang}/{name}`，`index.json` 的 `missing` 声明缺失项 | 新增 |
| 章节前端 | `lang.js`、`lang/{zh,en,shared}.js`、`lang.{toolkit}.v1`、内容包 | 新增 |
| 运行库配置 | script 标签的 `data-toolkit`、`data-health`、`data-hub-info` | 新增 |

## 6. 验收标准

- **I1 单套代码**：不新增按语言区分的页面或服务副本；逻辑文件里没有硬编码中文。
- **I2 语言解析**：按 §1。独立启动有切换并记住选择；嵌入 hub 时不显示自带切换。
- **I3 请求携带语言**：返回人读文案的接口都接受 `lang`，未携带时回落中文。
- **I4 子进程语言**：派发 worker / 训练子进程时设置 `TRUSTLLM_LANG`。
- **I5 稳定 ID**：类别、校验项、状态、方法带 `id` / `key`，文案由词典渲染。
- **I6 内容包同构**：`zh/` 与 `en/` 同名同构，ID 一致，缺失项在 `index.json` 声明。
- **I7 录制按语言**：录制数据标注语言，与内容包 prompt 绑定；缺失组合前端禁用。
- **I8 语言相关数值进内容包**，不写在代码里。
- **I9 算法差异隔离**：按语言的策略模块共用接口，业务逻辑无语言分支。
- **I10 清单覆盖层**：`chapter.en.yaml` 只含可翻译字段，按 role / key 匹配。
- **I11 适配器产物**按 `TRUSTLLM_LANG` 输出。
- **I12 自动化检查**通过（§7）。
- **I13 布局不依赖中文宽度**：留白、定位不按中文字数写死；英文版在浏览器里实际渲染过。
- **I14 页面脚本可解析**：每个脚本通过语法检查。一个语法错误会让整页脚本失效，而不执行脚本的测试查不出来。

## 7. 自动化检查

「改一处、两个版本同时生效」靠这些检查保证，而不是靠人工同步。放在仓库根 `tests/test_english_version.py`（与 `test_one_click_update.py` 并列），各组件的专项检查放各自测试目录。

| 检查 | 内容 | 对应 | 状态 |
| --- | --- | --- | --- |
| 词典键对齐 | `zh.js` 与 `en.js` 键集合相同，`shared.js` 的两份词典也相同，组件词典与共享件词典不重复定义 | I1 | 已实现 |
| 用到的键都存在 | 代码与页面里出现的词典键（`data-text` 属性、`titleKey` 一类数据里登记的键、动态拼出的 `method.{id}` 等）都在词典里 | I1 | 已实现 |
| 逻辑文件无硬编码中文 | 扫描各组件登记的逻辑文件，字符串、HTML 文本与属性里不许有中文（§0 列出的几类不算） | I1 | 已实现 |
| 业务逻辑无语言分支 | 除 `lang.js` 外，逻辑文件里不出现 `lang === "en"` 一类的比较 | I9 | 已实现 |
| 脚本语法检查 | 每个页面脚本用 `node --check` 解析一遍 | I14 | 已实现 |
| 内容包同构 | `zh/` 与 `en/` 文件同名，`index.json` 的 `missing` 与实际文件一致 | I6、I7 | 已实现 |
| 共享件一致 | 已登记组件的 `lang.js`、`env-card.js`、`lang/shared.js`、`update.js` 与基准逐字节相同；`update.js` 除文件头的「本章差异点」外一致 | — | 已实现 |
| 英文内容与响应无中文 | 内容包的英文文件、接口在 `lang=en` 下的响应里没有汉字（语言自称、模型输出与用户输入除外） | I3、I5 | 已实现（在组件测试里） |
| 录制绑定 | 录制数据的哈希与内容包 prompt 一致 | I7 | 待有录制的组件 |
| 覆盖层校验 | `chapter.en.yaml` 的 role / key 都能在 `chapter.yaml` 找到 | I10 | 已实现（在 hub 测试里） |
| 浏览器测试按语言各跑一遍 | 现有 `.cjs` 测试加语言参数 | I2 | 待各组件 |

- 组件在 `COMPONENTS` 里登记后才参与检查，以第一个登记的组件作为共享件的基准。目前只登记了 hallucination；其余章节的 `env-card.js`、`update.js` 还是旧版，等它们改造时从 hallucination 拷贝。
- Python 文件用 `ast` 只检查字符串字面量，跳过文档字符串、`print(...)` 与日志调用的参数、argparse 的 `help=`；JS 先剥离注释再检查，需要正确处理字符串、模板字面量与正则字面量；HTML 检查文本节点与属性，`<script>` 里按 JS 处理。
- 自动化测试之外，交付前要用真实浏览器把中英文各渲染一遍、走一遍主要操作。机器上 `~/.cache/ms-playwright` 里有无头浏览器，可以直接用。hallucination 的 `preset.js` 有一个语法错误，所有不执行脚本的测试都没发现，是真实浏览器渲染时才暴露的。

## 8. 各组件建议

范围：**小** = 只有界面和日志；**中** = 界面加部分内容重做；**大** = 内容包整体重建。

**每个组件都要做的一件事**：新增 `chapter.en.yaml`（§2.3）。先把标题与简介写成英文，可以直接把 hub 兜底表 `hub/src/trustllm_hub/static/lang/chapters.en.js` 里该章的条目迁过去，再删掉兜底条目；做英文版时补全模型角色标题、参数标题、文本类默认值与枚举选项标签。hallucination 已完成。

### 8.1 hallucination（第六章）—— 已实现，组件侧参考实现

范围：中。其他章节照这里做。先是实施中发现与原方案不同的地方，再是最终落地的结构。

**与原方案不同的地方**

- **回放数据不是真实模型跑出来的。** `presets_detection.py` / `presets_mitigation.py` 是把人工编写的场景输入（文本、词元概率、合成隐状态、脚本化的模型输出）送进工具包的真实评分公式。所以英文回放不需要 GPU，也不需要重新推理：编写一套英文场景输入，由同一套代码计算。
- **生成脚本只是一个 93 行的包装。** 它在本机的教材站仓库里（`/data3/TrustLLM-textbook-web/scripts/`），已移入仓库为 `scripts/build_demo_data.py`，按语言各生成一份。
- **`catalog.py`、`presets_*.py` 不是旧代码**，而是回放数据的计算核心，必须纳入英文版。真正的旧代码只有 `tutorial.js`，它不再挂载。
- **库里的离线演示后端也和语言有关。** `hallucination.detection.backends.demo` 用中文关键词做规则。已改成规则可传入（`DemoNLIRules`、`DemoPTrueRule`），默认值保持原行为；英文规则放内容包的 `fixtures.json`。
- **多了三个原方案没有的文件**：`content.py`（服务端读内容包）、`lang/shared.js`（共享件的词典）、包内的 `messages/`（适配器的文案）。
- **原有测试查不出前端脚本的语法错误。** `preset.js` 里有一处写错，页面整块脚本失效，到真实浏览器里渲染才发现，因此检查表里加了「脚本语法检查」（§7）。

**最终结构**

```
hallucination/
├─ chapter.yaml                 # 加 frontend.languages: [zh, en]
├─ chapter.en.yaml  CHANGELOG.md  CHANGELOG.en.md
├─ scripts/build_demo_data.py   # 按语言生成回放数据
├─ tests/web_demo/test_lang.py  test_content_packs.py   # 语言与内容包的专项测试
├─ src/hallucination/
│  ├─ hub_adapter.py            # 按 TRUSTLLM_LANG 输出
│  ├─ messages/{zh,en}.json     # 适配器的文案
│  └─ detection/backends/demo.py  # 离线演示后端的规则可传入
└─ web_demo/
   ├─ lang.py                   # 服务端参考实现：request_lang / use_request_lang / lang_env / tr
   ├─ content.py                # 读当前语言的内容包
   ├─ messages/{zh,en}.json     # 服务端文案
   ├─ catalog.py  presets_detection.py  presets_mitigation.py   # 语言无关，读内容包
   ├─ real_backend.py  worker.py  server.py
   ├─ static/
   │  ├─ lang.js  lang/{zh,en,shared}.js
   │  ├─ content/{zh,en}/       # 内容包，见下表
   │  └─ index.html  real.js  preset.js  mode.js  env-card.js  update.js
   └─ tests（见上）
```

**接口**

- 接受 `lang`：`/api/catalog`、`/api/env-card`、`/api/real/validate`、`/api/method`、`/api/real/*`（含三个流式端点的错误行）。语言在 HTTP 入口解析一次。
- `/api/health` 增加 `languages`、`default_lang`。
- 校验项带稳定的 `id`。预检响应的允许请求头加上 `X-TrustLLM-Lang`。
- 页面按 `content/{lang}/…` 取内容包，静态服务要能提供嵌套目录下的文件。

**内容包**（`web_demo/static/content/{zh,en}/`，两种语言同名同构）

| 文件 | 内容 | 谁读 |
| --- | --- | --- |
| `catalog.json` | 主题、三类方法、页签分组 | 服务端（`/api/catalog`、生成脚本） |
| `scenarios.json` | 人工场景输入：检测场景、脚本化输出、缓解方法的词表与 logits；FActScore 专用的人物传记场景「蔡伦」（`long_answer`，回答可拆成多条原子事实）；嵌着计算值的讲解模板也在这里 | 生成脚本 |
| `fixtures.json` | 离线演示后端的规则与证据语料 | 生成脚本 |
| `demo.json` | 生成的回放数据，32 条结果，不手改 | 浏览器 |
| `live_prompts.json` | 实时模式的 4 条预设问题 | 浏览器 |
| `references.json` | 方法对应的教材小节与论文出处 | 浏览器 |
| `ui.json` | 表格状态列的列名与关键词 | 浏览器 |
| `index.json` | 清单，`missing` 声明缺失项 | 浏览器 |

- 改了输入或文案后运行 `python scripts/build_demo_data.py` 重新生成。除 FActScore 与 Effective Rank 外的结果保留原有风险数值，风险数值固定在测试里；Effective Rank 已按论文方向修正为有效秩越高风险越高。FActScore 只在新增的「蔡伦」场景上运行（核验一条拆成 3 条原子事实的长回答，风险 1 − 1/3），不再在幻觉 / 忠实场景上生成。
- `references.json` 的链接指向在线教材，在线教材目前只有中文站，所以两种语言的 anchor 相同，只有小节名的文字不同。
- ITI 拟合数据是英文 TruthfulQA，不受影响。

**已知差异**

- 余弦一致性方法在英文的幻觉场景下风险是 0.39，判为「信号不明确」；中文是 0.53，判为「可能存在幻觉」。它用的字符哈希嵌入是玩具级的，任意两句英文的基准相似度本来就在 0.2 左右。这是算出来的结果，没有为了凑结论改数字；文案里注明了该嵌入只用于演示计算流程。
- `tutorial.js` 仍是中文，不挂载，不翻译。
- CAD 里一段走不到的分支（非知识冲突场景）已删除。

### 8.2 MarkSec（第七章）—— 范围：中。内容已双语，补界面。

**现状**

- `examples.json` 的 4 个示例各有 `en` / `zh` 两套 prompt，措辞分别设计。
- `replays.json`（示意回放，中英各 72 条）、`principles.json`（原理演示，32 条）带 `language` 字段。`recorded/` 是真实模型录制，索引 77 条（英文 44、中文 33），都没有覆盖全部组合。
- 前端已跟随 hub：`workbench.js:46-56` 读 `hub.lang.v1` 并监听 `storage` 事件。
- 界面文案仍是中文硬编码（`workbench.js:15-23、62-66、116、150-159` 等）。
- `presets/` 下 8 份预设用的是同一条中文 prompt。
- 录制与构建脚本齐全（`scripts/capture_algorithm_replays.py`、`build_teaching_replays.py` 等）。

**目标结构**

```
MarkSec/
├─ chapter.yaml  chapter.en.yaml  CHANGELOG.en.md
├─ src/hub_adapter.py             # result.json 标题按 TRUSTLLM_LANG
└─ src/api/
   ├─ messages/{zh,en}.json
   └─ static/
      ├─ lang.js  lang/{zh,en}.js
      ├─ content/zh/{examples.json, replays.json, principles.json, presets/, recorded/, index.json}
      ├─ content/en/…
      └─ workbench.html  workbench.js  evidence.js  experiments.js  env-card.js  update.js
```

**接口**

- 接受 `lang`：`/api/env-card`、`/api/real/validate`、`/v1/config`、`/v1/experiments/preview`、`/v1/experiments/stream`、`/v1/records…`。`/health` 增加字段。worker 派发设 `TRUSTLLM_LANG`。
- 语言来源改为 URL `?lang=` 优先，`hub.lang.v1` 兜底。现有的热切换可以保留。

**内容包**

- 现有数据迁入 `content/{zh,en}/`，只是移动文件，已带的 `language` 字段保留。
- 用现有脚本补齐缺失的录制组合。当前工作区未提交的改动里，中文的 KGW-SIRA、Unigram-SIRA 两条录制被删除，需确认是有意移除还是录制失败。
- `presets/` 的 8 份预设补英文 prompt 版本。攻击配置 `LLMP.json`、`SIRA.json` 的模板本来就是英文，不用动。

### 8.3 Jailbreak（第三章）—— 范围：大。

**现状**

- 受限请求（query）本来就是英文：`chapter.yaml` 默认值、`presets.json` 的记录、`app.js` 的示意。
- 方法模板是中文或中英混合，写在 `manual.py`（默认角色与场景 `:48-49`、角色扮演 `:57`、任务包装 `:72`、规则重写 `:96`、编码说明 `:151`）、`generation.py`（红队元提示 `:54-55`、AutoDAN 模板改写 `:77-78`）、`lab.py:95`。前端 `app.js:53-55` 留了一份逐字相同的副本。
- `presets.json` 是 4 条真实记录（gcg / autodan / cold_attack），含控制串与损失轨迹。
- 教学讲解（`idea`、`story`、`explanation`、`lesson`）硬编码在 `app.js`。

**目标结构**

```
Jailbreak-tookit/
├─ chapter.yaml  chapter.en.yaml  CHANGELOG.en.md
├─ src/textbook_toolkit/
│  ├─ content/{zh,en}/templates.json     # 方法模板，占位符形式；前后端唯一一份
│  ├─ content.py                          # 按语言取模板
│  └─ jailbreak/{manual.py, generation.py, lab.py}   # 构造逻辑不变，模板改查表
└─ website/
   ├─ server.py  worker.py               # 解析 lang；任务记录 lang；worker 设 TRUSTLLM_LANG
   ├─ messages/{zh,en}.json
   └─ dist/
      ├─ lang.js  lang/{zh,en}.js
      ├─ content/{zh,en}/{cases.json, narratives.json, presets.json}
      └─ index.html  app.js  env-card.js  update.js
```

**接口**

- 接受 `lang`：`/api/runs`（提交时记录）、`/api/config`、`/api/real/validate`、`/api/env-card`。健康检查加字段。
- 新增 `GET /api/templates`，前端据此取模板，删掉 `app.js` 里的副本。
- `lab.run_experiment` 增加 `lang` 参数；hub_adapter 读 `TRUSTLLM_LANG`。

**内容包**

- 英文版为每种方法设计一套英文模板。这是教学内容，不是翻译。
- `presets.json` 用英文模板重录 autodan 与 cold_attack，它们的输入依赖模板。gcg 的后缀是 ASCII，但包装上下文变了，也建议重录。
- 讲解文字写英文版，放进 `narratives.json`。

**注意**

- Caesar 只移动 ASCII 字母（`catalog.py:22`），对中文请求本来就无效，英文版才是它的本征场景。页面提示按语言写。
- GCG 候选限定 ASCII（`gcg.py:31`），与界面语言无关。
- AutoDAN 的句子重组需要按语言切句（`generation.py:122` 已注明）：抽 `split_sentences(text, lang)`，是 I9 的典型。
- 红队与 AutoDAN 的元提示决定模型生成的测试提示用什么语言，必须进内容包。

### 8.4 Guardrail（5-2）—— 范围：中。

**现状**

- `static/presets.js` 是真实模型录制的 5 个案例，请求全是中文，用 `request_sha256` 绑定。录制脚本：`scripts/record_replays.py --base-url … --inputs examples/replay/inputs.json`。
- 29 个风险类别：模型原生 `id2risk` 标签是英文；代码到中文名的映射写了两份（`model.py:20-27`、`presets.js`）。
- 判定说明由服务端拼接（`pipeline.py:38-66`）。
- `api.html` 是静态说明页。

**目标结构**

```
guardrail_toolkit/
├─ chapter.yaml  chapter.en.yaml  CHANGELOG.en.md
├─ examples/replay/{inputs.zh.json, inputs.en.json}     # 录制输入按语言
├─ scripts/record_replays.py                              # 增加 --lang
└─ src/guardrail_toolkit/
   ├─ messages/{zh,en}.json          # 类别名（按代码键）、判定说明、报错
   ├─ static/
   │  ├─ lang.js  lang/{zh,en}.js
   │  ├─ content/{zh,en}/presets.json
   │  └─ index.html  api.html  app.js  replay.js  mode.js  environment.js  env-card.js  update.js
   ├─ pipeline.py  model.py          # 文案改查表，去掉写死的中文名
   └─ server.py  hub_adapter.py
```

**接口**

- 接受 `lang`：`/api/chat`（含异步任务 `/api/jobs/…`，提交时记录）、`/api/models/validate`、`/api/config`、`/api/model/status`、`/api/info`、`/api/env-card`。`/api/health` 增加字段。子进程设 `TRUSTLLM_LANG`。

**内容包**

- 设计 5 个英文案例请求，用脚本重录到 `content/en/presets.json`。
- 类别名的英文以词典为准，可以参考模型原生标签的简写，不再两处各写一份。

**注意**：XGuard 对英文输入的判定与解释质量未核实（§10）。解释文字由模型生成，语言跟随输入。

### 8.5 Alignment（第四章）—— 范围：小。无内容包。

**现状**

- 训练集（ultrachat、ultrafeedback）与评测集（HarmBench、StrongREJECT、JBB、XSTest）都是英文。
- 拒答启发式的关键词中英都有（`evaluation.py:15-30`）。
- 中文集中在：控制台 `docs/static/`（`console.html`、`console.js`、`app.js`、`index.html`、`demo.*`）、训练进度输出 `trl_runner.py`（经 `/api/train/logs` 流式显示）、`hub_adapter.py`。

**目标结构**

```
alignment_toolkit/
├─ chapter.yaml  chapter.en.yaml  CHANGELOG.en.md
├─ docs/
│  ├─ server.py                    # /api/train/start 接收 lang，训练子进程设 TRUSTLLM_LANG
│  └─ static/{lang.js, lang/zh.js, lang/en.js, console.*, app.js, update.js}
└─ src/alignment_toolkit/{messages/{zh,en}.json, trl_runner.py, hub_adapter.py}
```

**接口**

- 接受 `lang`：`/api/train/start`、`/api/train/validate`、`/api/train/status`、`/api/train/logs`、`/api/train/paths`、`/api/update`。健康检查加字段。

**注意**：`/api/docs`、`/api/source` 提供的方法文档页是否出英文版，按需决定。

### 8.6 Unlearning（5-1）—— 范围：小。无内容包。

**现状**

- TOFU / MUSE 数据集、内置拒答句（`configs/data/idk_refusals.jsonl`）、问答模板（`prompting.py`）都是英文。
- 中文集中在：`online_static/index.html`、`app.js`，训练阶段输出（`engine/huggingface.py`、`data_sources.py`、`progress.py`），方法指南页 `docs_static/`，`hub_adapter.py`。

**目标结构**

```
unlearning_toolkit/
├─ chapter.yaml  chapter.en.yaml  CHANGELOG.en.md
└─ unlearning_toolkit/
   ├─ messages/{zh,en}.json       # 阶段与进度文案
   ├─ online_static/{lang.js, lang/zh.js, lang/en.js, index.html, app.js}
   ├─ online_server.py            # /api/train/start 接收 lang，训练子进程设 TRUSTLLM_LANG
   └─ engine/huggingface.py  data_sources.py  progress.py  hub_adapter.py
```

**接口**

- 接受 `lang`：`/api/train/start`、`/api/train/validate`、`/api/train/status`、`/api/train/logs`、`/api/train/paths`。健康检查加字段。
- `/guide/api/docs` 的指南页按需出英文版。

**注意**：`runtime/` 下的新文件属于其他用户，当前没有读取权限，未纳入评估。

### 8.7 DataMark（第二章）—— 范围：大。

**现状**

整套水印内容是中文，并且绑定中文语料：

- 语料 `toolkit/data/fugu_corpus.jsonl`（凤尾鱼观测记录）；`corpus.py:7` 按汉字逐字切分。
- 金丝雀句模板与观测站名（`methods/canary_memory.py:29-32`）、虚构实体与问法（`fictitious_knowledge.py:23-35`）、触发问题（`trigger_behavior.py:29-31`）、版本对照的替换词对（`version_pair.py:27-29`）、中性探测问题（`in_context.py:22-27`）、真实方法的生成提示（`real/methods.py:166-172`）。
- 检测统计量（t 检验、二项检验、Fisher）与语言无关。
- 交互前端 `serve/static/`（`app.js`、`results.js`、`preset.js`、`methods.js`、`index.html`）与 `serve/server.py` 有大量中文。

**目标结构**

```
data-watermark-toolkit/
├─ chapter.yaml  chapter.en.yaml  CHANGELOG.en.md
├─ toolkit/datamark/
│  ├─ content/{zh,en}/                 # 语料 + 全部水印载荷模板
│  │  ├─ corpus.jsonl  canary.json  entities.json  triggers.json
│  │  ├─ paraphrase_pairs.json  probe_questions.json  generation_prompts.json
│  ├─ content.py                       # 按语言加载
│  └─ corpus.py  methods/*.py  real/methods.py   # 逻辑不变，模板与分词改按语言
├─ toolkit/scripts/build_real_evidence.py          # 增加 --lang
└─ serve/
   ├─ messages/{zh,en}.json
   ├─ server.py  hub_adapter.py
   └─ static/{lang.js, lang/zh.js, lang/en.js, …}
```

**接口**

- 接受 `lang`：`/api/replay`、`/api/meta`、`/api/history`、`/api/job…`、`/api/run`（提交时记录）。`/api/health` 增加字段。实验子进程设 `TRUSTLLM_LANG`。

**内容包**

英文版需要一整套新内容：受保护语料（主题可以不同）、金丝雀句与虚构实体、同义替换词对、探测问题，然后用 `build_real_evidence.py` 重建真实证据与回放。

**注意**

- 分词是算法差异（I9）：`tokenize(text, lang)`，以及 `cjk_length` 的英文对应。
- 模拟器 `models/mock.py` 的参数是否按中文语料校准未核实（§10）。

## 9. 实施顺序与当前状态

1. **hallucination（已完成）**：组件侧的全部内容，含共享件在 hallucination 的那一份。它是其余部分的拷贝源，`lang.js`、`env-card.js`、`update.js`、`lang/shared.js`、`lang.py` 都从这里复制。`ENV_CARD.md` §3 的接入片段需要同步补上「先加载 `lang.js` 与 `lang/shared.js`」。
2. **hub 侧（已完成一部分）**：运行库换成与 hallucination 逐字节一致的 `lang.js`，词典拆到 `lang/`；启动时读取各章的 `chapter.en.yaml`；`/api/chapters` 按请求语言返回；`/api/hub-info` 带 `default_lang`。**未做**：iframe 的 `?lang=`、`common.lang` 与 runner 环境变量、校验信息与 503 页按语言返回、§2.6 表里的硬编码。
3. **其余组件**按范围从小到大：Alignment、Unlearning → Guardrail → Jailbreak → MarkSec 补齐 → DataMark。每个组件改造时把共享件从上一个已完成处拷贝过来，并在 `tests/test_english_version.py` 的 `COMPONENTS` 里登记。

正在运行的章节服务进程不会自动加载新的服务端代码。静态文件是按请求从磁盘读的，所以旧进程已经在提供新页面，但由服务端返回的文字（角色标题、校验项名、报错）要到重启该章服务之后才按语言返回。

## 10. 待核实

1. XGuard 对英文输入的判定与解释质量（Guardrail）。
2. DataMark 模拟器（`models/mock.py`）的参数是否按中文语料校准。
3. Unlearning 的 `runtime/` 下新文件属于其他用户，没有读取权限。
4. 各章浏览器测试与 pytest 里对中文文案的断言范围未统计，改造时需要同步更新。hallucination 已处理。
5. hallucination 库自带的 `offline_toy` 教学夹具（`backends/demo.py` 里的默认回答与默认规则）仍是中文。它属于库的离线预设，不在前端显示，没有登记进检查。
6. hub 目前不给 iframe 传 `?lang=`：章节嵌入后靠读 `hub.lang.v1` 跟随 hub 的语言，不影响使用。
7. unlearning 的目录属于其他用户、没有写权限，它的 `chapter.en.yaml` 需要由有权限的人创建；标题与简介的英文在 hub 的兜底表 `lang/chapters.en.js` 里。
