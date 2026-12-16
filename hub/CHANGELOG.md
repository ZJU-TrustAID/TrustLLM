# Changelog — trustllm-hub

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。hub 与各章节工具包**版本互相独立**：本文件只记录 hub 自身的变化，发布新版本时同步仓库根 `versions.json` 的 `hub` 键并打 tag `hub-vX.Y.Z`。

## [未发布]

### Added

- 清单英文覆盖层：hub 启动时读取各章的 `chapter.en.yaml`，只允许可翻译字段（标题、简介，以及模型角色与参数的标题、文本类默认值、枚举选项标签），按 role / key 匹配，对不上即启动报错。`GET /api/chapters` 按请求语言返回（`?lang=` 或请求头 `X-TrustLLM-Lang`），并带 `languages` 标明该章自己提供文案的语言。
- `hub.config.json` 新增 `default_lang`（缺省 `zh`），经 `/api/hub-info` 下发，浏览器没有语言偏好时使用。
- 章节参数的枚举选项支持显示名（`option_labels`）。
- `/api/hub-info` 新增 `models_root`（`model_dirs[0]` 的绝对路径），供总览页提示文案展示共享模型目录。
- `GET /api/models/resolve?repo=<仓库 ID>`：只查目录、不下载，返回该 HuggingFace 仓库在共享模型目录下是否已有完整副本（`local`，以及命中时的 `path` 或未下载时的 `target`）。

### Changed

- 同步六个章节的内置清单，更新环境名、启动入口和默认模型。GuardLLM、HalluLLM、JailLLM 和 MarkSec 现在由章节自行选择运行设备。
- 启动章节前端服务与一键运行之前，hub 先按 `models/<org>/<name>`（兼容平铺的 `models/<name>`）查本地完整副本：命中就把该角色改传本地路径，章节直接加载、不再下载；一键运行的 `status.json` 以 `model_resolution` 记录这次改写，会话 `config.yaml` 记录真正加载的路径。未命中时仍传仓库 ID，由章节在首次真实运行时下载。
- `GET /api/models/local` 扫描两层（`models/<name>` 与 `models/<org>/<name>`，后者显示为 `org/name`），只列完整副本。
- `POST /api/models/validate` 对 HuggingFace 条目增加恒为通过的信息项「本地副本」（已下载到 … / 未下载，首次运行时下载到 …）。
- 总览页选「HuggingFace 仓库」且该模型在共享目录下已有完整副本时，提示改为显示本地路径。各章的接入方式见仓库根 `MODEL_SNAPSHOT.md`。
- 总览页「模型与运行环境」新增提示：首次没有本地模型可选「HuggingFace 仓库」，首次运行时下载到 `models_root`，之后在「本地路径」下拉框中直接选择；本地路径输入框的示例路径改为按 `models_root` 生成，不再写死其他机器的绝对路径。各章的下载与下拉实现见仓库根 `MODEL_SNAPSHOT.md`。
- 语言切换改用与各章共享的运行库 `static/lang.js`，词典拆到 `static/lang/zh.js`、`lang/en.js`，页面静态文案改用 `data-text*` 标注；地址里的 `?lang=` 会被记住。
- 没有英文覆盖层的章节，英文标题与简介由 `static/lang/chapters.en.js` 兜底；各章补上 `chapter.en.yaml` 后从中删除对应条目。

### Fixed

- 同一章节的并发启动在服务端排队，一次只会有一个在启动。进入章节时的自动启动（`frontend.autostart: true`）与手动点「启动」常常只隔一两秒；以前两个请求各拉起一个进程，后一个绑定端口失败，失败收尾又按章节名清掉了前一个的登记——前一个活了下来，hub 却不再认领它（状态显示就绪、「停止」按钮灰掉、无法从 hub 停止）。启动失败的收尾现在只停自己拉起的进程。回归测试见 `tests/test_chapter_server.py`。

## [1.0.3] - 2026-12-14

- 新增六阶段启动面板，显示 Git 克隆和依赖下载进度，支持查看日志、后台安装和失败重试。刷新或关闭浏览器后，运行中的 Hub 会继续安装。

## [1.0.2] - 2026-11-23

### Added

- 更新弹窗新增「一键更新」：由本地 hub 后端执行 `scripts/one_click_update.py`，在干净、`main`、官方 origin 的源码仓库中运行 `git fetch` + `git merge --ff-only`，成功后自动重启 hub；不再向用户提供复制 `git pull` 命令的入口。
- 更新成功（或已是最新）后向官网 `/api/toolkit/updates` 上报匿名安装 ID 与版本变化，用于按安装去重的更新量统计；上报失败不影响本地更新。

### Changed

- 更新弹窗说明改为建议使用一键更新；版本检查携带匿名安装 ID，官网可据此统计独立访问。

## [1.0.1] - 2026-11-22

### Changed

- 版本检查改为官网代理优先：新增 `update_check_base` 配置（默认 `https://trustllm.trustaid.net`，可经 `hub.config.local.json` 覆盖）并通过 `/api/hub-info` 下发；前端优先从官网 `/api/toolkit/versions/?c=hub`（携带 `&v=<本地版本>`）获取最新版本号——官网服务器代拉 GitHub 并按组件与本地版本统计拉取次数，报表可看版本分布与更新转化，官网不可达时自动回退 raw.githubusercontent / jsdelivr 直连。CHANGELOG 与 Releases 链接保持直连 GitHub。

## [1.0.0] - 2026-11-08

### Added

- 首个公开发布版本：总览页公共参数（模型来源 / 设备 / dtype / seed）、章节工作台（iframe/同源代理嵌入各章自带前端）、统一 YAML 生成（预览 / 编辑 / 下载 / CLI 复跑）、执行与实时日志、结果渲染与产物下载、按会话的运行历史。
- 章节清单（`chapter.yaml`）制接入：扫描目录自动发现，无需改 hub 代码；conda 环境缺失时自动执行该章 `setup.sh`。
- 版本号与更新提醒：右上角显示 hub 当前版本，发布新版本后角标高亮提醒，点开查看更新日志，可复制 `git pull` 命令或忽略该版本；总览章节卡片显示各章版本号（各章自身的更新提醒由各章前端独立负责）。
