# Changelog — trustllm-hub

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。hub 与各章节工具包**版本互相独立**：本文件只记录 hub 自身的变化，发布新版本时同步仓库根 `versions.json` 的 `hub` 键并打 tag `hub-vX.Y.Z`。

## [未发布]

### Added

- 清单英文覆盖层：hub 启动时读取各章的 `chapter.en.yaml`，只允许可翻译字段（标题、简介，以及模型角色与参数的标题、文本类默认值、枚举选项标签），按 role / key 匹配，对不上即启动报错。`GET /api/chapters` 按请求语言返回（`?lang=` 或请求头 `X-TrustLLM-Lang`），并带 `languages` 标明该章自己提供文案的语言。
- `hub.config.json` 新增 `default_lang`（缺省 `zh`），经 `/api/hub-info` 下发，浏览器没有语言偏好时使用。
- 章节参数的枚举选项支持显示名（`option_labels`）。

### Changed

- 语言切换改用与各章共享的运行库 `static/lang.js`，词典拆到 `static/lang/zh.js`、`lang/en.js`，页面静态文案改用 `data-text*` 标注；地址里的 `?lang=` 会被记住。
- 没有英文覆盖层的章节，英文标题与简介由 `static/lang/chapters.en.js` 兜底；各章补上 `chapter.en.yaml` 后从中删除对应条目。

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
