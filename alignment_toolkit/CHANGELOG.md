# Changelog — alignment（安全对齐工具包）

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。各章工具包版本互相独立：发布新版本时同步仓库根 `versions.json` 的 `alignment` 键并打 tag `alignment-vX.Y.Z`。

## [1.0.0] - 2026-11-08

### Added

- 首个公开发布版本：SFT / DPO / RLHF 多阶段对齐流水线（默认 TRL 后端，LoRA 可选）、训练实时日志与结果面板、训练后 refusal_heuristic 安全评估、教材文档浏览器。
- 版本号与更新提醒：前端右下角显示当前版本，发布新版本后角标高亮提醒，点开查看更新日志，可复制 `git pull` 命令或忽略该版本。
