# 下载、更新与官网统计

## 1. 首次安装

读者通过 Git 从 `ZJU-TrustAID/TrustLLM` 克隆 Hub，安装 Hub 依赖后运行 `python hub/start.py`。Hub 从本地 catalog 显示章节；点击启动时按 `chapter_sources` 配置克隆对应独立仓库，读取真实 `chapter.yaml`，在缺少环境时执行本章安装脚本，然后启动前端并代理到浏览器。已有本地目录与环境会被复用。

源码下载发生在读者机器与 GitHub 之间。官网版本接口不转发 Git clone，也不会把 clone 计作页面访问或安装成功。私有仓库阶段，读者机器需要自己的 Git 读取凭据。

## 2. 检查版本与执行更新

版本检查统一使用 `https://trustllm.trustaid.net/api/toolkit/versions/?c=<组件>&v=<本地版本>&i=<匿名ID>`，不再从浏览器直连 GitHub/CDN 作为版本检查兜底。官网不可达时检查失败，不代表已是最新版。

官网根据组件选择独立仓库：`hub → TrustLLM`、`hallullm → HalluLLM`、`jailbreak → JailLLM`、`alignment → AlignLLM`、`unlearning → UnlearnLLM`、`guardrail → GuardLLM`、`marksec → MarkSec`、`datamark → DataMark`。官网读取各仓库 main 分支的 versions.json，生产环境缓存 60 秒。浏览器请求相对路径 `api/check-update?v=本地版本&i=匿名ID`。Python 后端固定组件名，逐次转发，保留每个浏览器的统计口径。官网记录的来源 IP 为服务器出口。

打开弹窗才请求 `api/changelog?from=1.0.1&to=1.0.2&lang=zh`。官网日志接口只展示大于本地版本且不超过目标版本的已发布二级标题，英文缺失时回退中文。日志缓存五分钟，不计入版本检查。私有仓库的这些已发布日志也会公开，请勿写入敏感信息。

私有 GitHub 访问使用官网服务器的 `TOOLKIT_VERSIONS_TOKEN`，一个 token 可以授权多个指定仓库，只需 Contents 只读权限。它不会下发给浏览器，也不会给读者机器授权 Git clone。版本检查中转与实际源码更新是两套独立的认证链路。

用户点击一键更新后，由本地章节后端执行本章更新脚本，官网不执行 Git。Hub 和 HalluLLM 已实现：检查分支、远端、工作树及锁 → fetch → 快进合并 → 当前 Python 环境补装依赖 → 上报版本变化 → 返回成功并重启。安装失败时不自动重启，保留日志和待安装、待上报状态，支持再次点击重试；不自动回滚代码或部分依赖。上报失败不会阻止更新，待上报记录在后续点击更新时重试；上报发生于重启之前，不代表新服务已通过启动健康检查。

服务器可设置 HTTPS_PROXY 和 NO_PROXY（包含 localhost,127.0.0.1）。版本和日志各自使用 15 秒网络超时，浏览器等待 20 秒。推荐 SSH 本地转发。个人服务器也支持使用局域网私有 IPv4 地址（10.0.0.0/8、172.16.0.0/12、192.168.0.0/16）打开页面并一键更新，页面与接口的协议、地址和端口须一致。请仅向可信用户开放服务端口。通过已认证的反向代理访问时，在 Hub 和独立章节进程中设置 `TRUSTLLM_UPDATE_ORIGINS=https://hub.example.org`，多个来源用逗号分隔。来源校验不能替代身份认证，限制更新接口及代理路径仅授权用户可访问，避免直接暴露服务端口。

## 3. 官网工具包访问统计

`GET /api/toolkit/versions/` 成功返回后，官网写入 SQLite 的 `toolkit_checks`，并尽力向分析服务转发 `toolkit_check:<组件>@<本地版本>` 事件。

- 检查次数：成功返回版本的请求次数，包括缓存命中和旧缓存回退。手动重查、刷新会再次计数；网络失败、无缓存 502 不计数。
- 独立安装数：按浏览器提供的匿名 ID 的加盐哈希去重。它不是硬件安装数或真实人数；不同浏览器、主机、清理浏览器存储都会影响结果。
- 版本分布：按客户端报告的本地版本聚合检查次数，不等同于每个版本的独立用户数。
- 更新次数：`POST /api/toolkit/updates/` 上报的版本变化，按“匿名安装 ID、组件、目标版本”去重。只更新代码但不升版本时不新增版本更新记录；首次 clone 也不计入。
- 上述都是工具包自报事件，不计入教材页面 PV，也不是实验次数。离线使用不会产生检查记录。

数据库使用 `TOOLKIT_STATS_DB` 指定的持久绝对路径；`TOOLKIT_INSTALL_SALT` 发版间保持不变。已有历史数据不清空，旧 `hallucination` 标识归入 HalluLLM 展示。官网版本缓存命中不会跳过统计；统计写入或转发失败不应阻断版本响应。

## 章节首次启动

工作台调用 `POST /api/chapters/{toolkit}/server/start?background=true`，同一 Hub 进程内同章重复请求复用正在执行的任务。原同步接口仍可使用。页面每两秒通过 `GET /api/chapters/{toolkit}/server` 查看当前阶段，服务就绪后自动打开章节。关闭浏览器不影响安装，请保持 Hub 进程运行。重启 Hub 后无法接管之前的任务。

Hub 负责获取源码、检查环境和启动服务。章节安装脚本在创建环境、安装依赖、验证依赖前分别输出 `[hub-stage] 3`、`[hub-stage] 4`、`[hub-stage] 5`。Git 百分比仅对应当前操作，pip 百分比仅对应当前文件。部分 pip 版本在输出重定向后只显示文件大小。长时间无新日志也可能是依赖求解或编译。

面板保留最近 120 行，可通过 `GET /api/chapters/{toolkit}/server/install-log` 下载本次启动日志。接口遮盖常见凭据格式，分享前请复核敏感信息。本地原始日志位于工作区的 `frontend_servers` 目录。安装失败后保留同名 `.incomplete` 文件，重试会再次运行安装脚本，成功后自动删除标记。
