# Changelog — alignment（安全对齐工具包）

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。各章工具包版本互相独立：发布新版本时同步仓库根 `versions.json` 的 `alignment` 键并打 tag `alignment-vX.Y.Z`。

## [Unreleased]

- HF 模型加载优先复用标准目录，默认版本可回退到完整的旧目录 `models/<name>`，避免重复下载；残缺副本仍下载到标准目录，非默认 revision 与自定义下载位置保持隔离。

## [1.0.2] - 2026-11-23

### Added

- 更新弹窗新增「一键更新」：本地服务执行 `scripts/one_click_update.py`，仅在干净、`main`、官方 origin 的源码仓库中做 `git fetch` + `git merge --ff-only`，成功后自动重启；训练任务运行中会拒绝更新。不再提供复制 `git pull` 的入口。
- 一键更新成功后向官网 `/api/toolkit/updates` 上报匿名安装 ID 与版本变化，官网按安装去重统计更新量。

### Changed

- 版本检查携带匿名安装 ID，用于官网独立访客统计。

## [1.0.1] - 2026-11-22

### Changed

- 版本检查改为官网代理优先（`https://trustllm.trustaid.net/api/toolkit/versions/?c=alignment&v=<本地版本>`）：官网服务器代拉 versions.json 并按组件与本地版本统计拉取次数（报表可看版本分布与更新转化），官网不可达时自动回退 raw.githubusercontent / jsdelivr 直连；CHANGELOG 与 Releases 链接保持直连 GitHub。CSP connect-src 相应放行官网域名。

## [1.0.0] - 2026-11-08

### Added

- 首个公开发布版本：SFT / DPO / RLHF 多阶段对齐流水线（默认 TRL 后端，LoRA 可选）、训练实时日志与结果面板、训练后 refusal_heuristic 安全评估、教材文档浏览器。
- 版本号与更新提醒：前端右下角显示当前版本，发布新版本后角标高亮提醒，点开查看更新日志，可复制 `git pull` 命令或忽略该版本。
