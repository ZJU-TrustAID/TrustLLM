# Changelog — trustllm-hub

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。hub 与各章节工具包**版本互相独立**：本文件只记录 hub 自身的变化，发布新版本时同步仓库根 `versions.json` 的 `hub` 键并打 tag `hub-vX.Y.Z`。

## [1.0.0] - 2026-11-08

### Added

- 首个公开发布版本：总览页公共参数（模型来源 / 设备 / dtype / seed）、章节工作台（iframe/同源代理嵌入各章自带前端）、统一 YAML 生成（预览 / 编辑 / 下载 / CLI 复跑）、执行与实时日志、结果渲染与产物下载、按会话的运行历史。
- 章节清单（`chapter.yaml`）制接入：扫描目录自动发现，无需改 hub 代码；conda 环境缺失时自动执行该章 `setup.sh`。
- 版本号与更新提醒：右上角显示 hub 当前版本，发布新版本后角标高亮提醒，点开查看更新日志，可复制 `git pull` 命令或忽略该版本；总览章节卡片显示各章版本号（各章自身的更新提醒由各章前端独立负责）。
