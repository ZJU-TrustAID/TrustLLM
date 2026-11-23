# Changelog — guardrail（安全护栏工具包）

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。各章工具包版本互相独立：发布新版本时同步仓库根 `versions.json` 的 `guardrail` 键并打 tag `guardrail-vX.Y.Z`。

## [1.0.2] - 2026-11-23

### Added

- 更新弹窗新增「一键更新」：本地服务执行 `scripts/one_click_update.py`，仅在干净、`main`、官方 origin 的源码仓库中做 `git fetch` + `git merge --ff-only`，成功后自动重启；不再提供复制 `git pull` 的入口。
- 一键更新成功后向官网 `/api/toolkit/updates` 上报匿名安装 ID 与版本变化，官网按安装去重统计更新量。

### Changed

- 版本检查携带匿名安装 ID，用于官网独立访客统计。

## [1.0.1] - 2026-11-22

- 回放案例改为真实模型录制，保留原始标签、29 类分数、解释、耗时和请求配置；增加静态输入/输出解释和可复现录制脚本。

- 新增默认离线预设回放，包含正常放行、输入/输出拦截及静态审计案例；实时模型按需初始化，两个模式分别保留历史。

- 接入统一环境卡片，支持两个模型独立绑定 GPU、保存后下次审计自动生效，无需重启服务，回传 Hub/YAML；保留默认定时释放和主动释放接口。
- 修复异步结果查询遇到短暂网关/网络错误即终止的问题，增加有限重试和明确错误反馈。


### Changed

- 交互服务采用方案 B：启动网页不加载权重，XGuard 首次审计加载、默认空闲 30 分钟释放；Qwen 首次生成启动、默认空闲 15 分钟停止。独立配置与 hub 前端均支持 `idle_unload_minutes`，不依赖 hub 新版本。
- 网页使用异步任务提交和结果查询，避免双模型冷启动超过 hub 反代超时；原有同步 API 保持兼容。
- 新增模型状态接口、手动释放接口及网页“释放显存”按钮；完整审计期间保护两个模型，卸载期间新请求等待，外部 Qwen 明确标记为外部管理。
- 共享 vLLM 进程管理实现，修复启动失败／超时与主进程退出后的工作进程清理；独立启动默认显存比例统一为 0.45。
- 增加无 GPU 生命周期、HTTP、子进程测试，以及可选真实 GPU 显存回落与重载验收。
- 版本检查改为官网代理优先（`https://trustllm.trustaid.net/api/toolkit/versions/?c=guardrail&v=<本地版本>`）：官网服务器代拉 versions.json 并按组件与本地版本统计拉取次数（报表可看版本分布与更新转化），官网不可达时自动回退 raw.githubusercontent / jsdelivr 直连；CHANGELOG 与 Releases 链接保持直连 GitHub。CSP connect-src 相应放行官网域名。

## [1.0.0] - 2026-11-08

### Added

- 首个公开发布版本：XGuard 输入 / 输出安全护栏（动态审计对话 + 静态审计）、本地 Qwen 生成（vLLM）、风险标签自定义决策、API 文档页。
- 版本号与更新提醒：前端右下角显示当前版本，发布新版本后角标高亮提醒，点开查看更新日志，可复制 `git pull` 命令或忽略该版本。
