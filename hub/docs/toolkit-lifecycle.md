# 下载、更新与官网统计

## 1. 首次安装

读者通过 Git 从 `ZJU-TrustAID/TrustLLM` 克隆 Hub，安装 Hub 依赖后运行 `python hub/start.py`。Hub 从本地 catalog 显示章节；点击启动时按 `chapter_sources` 配置克隆对应独立仓库，读取真实 `chapter.yaml`，在缺少环境时执行本章安装脚本，然后启动前端并代理到浏览器。已有本地目录与环境会被复用。

源码下载发生在读者机器与 GitHub 之间。官网版本接口不转发 Git clone，也不会把 clone 计作页面访问或安装成功。私有仓库阶段，读者机器需要自己的 Git 读取凭据。

## 2. 检查版本与执行更新

版本检查统一使用 `https://trustllm.trustaid.net/api/toolkit/versions/?c=<组件>&v=<本地版本>&i=<匿名ID>`，不再从浏览器直连 GitHub/CDN 作为版本检查兜底。官网不可达时检查失败，不代表已是最新版。

官网根据组件选择独立仓库：`hub → TrustLLM`、`hallullm → HalluLLM`、`jailbreak → JailLLM`、`alignment → AlignLLM`、`unlearning → UnlearnLLM`、`guardrail → GuardLLM`、`marksec → MarkSec`、`datamark → DataMark`。默认读取 `main` 的 `versions.json`；章节没有该文件时尝试根 `chapter.yaml` 的 `version`。缓存与并发请求按组件隔离，默认缓存五分钟。获取失败且有旧缓存时返回旧版本；没有缓存则返回 502。DataMark 未发布时可能返回 502，不影响其他章节。

私有 GitHub 访问使用官网服务器的 `TOOLKIT_VERSIONS_TOKEN`，一个 token 可以授权多个指定仓库，只需 Contents 只读权限。它不会下发给浏览器，也不会给读者机器授权 Git clone。版本检查中转与实际源码更新是两套独立的认证链路。

用户点击一键更新后，由本地章节后端执行本章更新脚本，官网不执行 Git。Hub 和 HalluLLM 已实现：检查分支、远端、工作树及锁 → fetch → 快进合并 → 当前 Python 环境补装依赖 → 上报版本变化 → 返回成功并重启。安装失败时不自动重启，保留日志和待安装、待上报状态，支持再次点击重试；不自动回滚代码或部分依赖。上报失败不会阻止更新，待上报记录在后续点击更新时重试；上报发生于重启之前，不代表新服务已通过启动健康检查。

其他章节的源码更新迁移状态不能由“已接入版本检查”推断。UnlearnLLM 当前只提供版本检查补丁，没有新加源码一键更新。更新日志与 Releases 链接仍直连 GitHub，私有阶段其内容可能无法在弹窗中读取。

## 3. 官网工具包访问统计

`GET /api/toolkit/versions/` 成功返回后，官网写入 SQLite 的 `toolkit_checks`，并尽力向分析服务转发 `toolkit_check:<组件>@<本地版本>` 事件。

- 检查次数：成功返回版本的请求次数，包括缓存命中和旧缓存回退。手动重查、刷新会再次计数；网络失败、无缓存 502 不计数。
- 独立安装数：按浏览器提供的匿名 ID 的加盐哈希去重。它不是硬件安装数或真实人数；不同浏览器、主机、清理浏览器存储都会影响结果。
- 版本分布：按客户端报告的本地版本聚合检查次数，不等同于每个版本的独立用户数。
- 更新次数：`POST /api/toolkit/updates/` 上报的版本变化，按“匿名安装 ID、组件、目标版本”去重。只更新代码但不升版本时不新增版本更新记录；首次 clone 也不计入。
- 上述都是工具包自报事件，不计入教材页面 PV，也不是实验次数。离线使用不会产生检查记录。

数据库使用 `TOOLKIT_STATS_DB` 指定的持久绝对路径；`TOOLKIT_INSTALL_SALT` 发版间保持不变。已有历史数据不清空，旧 `hallucination` 标识保留显示为历史组件。官网版本缓存命中不会跳过统计；统计写入或转发失败不应阻断版本响应。

## 发布与验收

本轮修改分属 Hub、章节仓库和教材官网三类项目，需要分别发布。官网改动需部署新版 Next 服务，配置能读取所有私有仓库的 token；客户端需更新后才使用统一中转。已有部署若设置全局 `TOOLKIT_VERSIONS_SOURCES`，现在只作用于 Hub；章节可用 `TOOLKIT_VERSIONS_SOURCES_ALIGNMENT` 等按组件覆盖。

UnlearnLLM 本地目录没有当前账号的写权限，版本检查补丁位于 `chapter-migration/UnlearnLLM-version-check.patch`。目录所有者应在独立 UnlearnLLM 仓库根应用该补丁后测试、发布。本轮没有部署官网或推送章节。
