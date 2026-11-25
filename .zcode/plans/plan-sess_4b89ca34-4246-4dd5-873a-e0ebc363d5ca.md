# 版本号展示 + 更新提醒功能（hub + 4 主力章节）

## 背景

仓库将以 GitHub 开源，用户 clone 后自行部署，手里会长期拿着旧版本。需要：每个组件在界面显示版本号（首发 V1.0.0）；有新版本时出现醒目提醒；点开是更新日志；用户可选择更新（指引 `git pull`）或忽略。

## 版本号模型（核心约定）

**每个组件独立版本号、独立增长**（即「hub 与各部分解耦」）：
- hub → 右上角角标（沿用现有 `v0.1.0 · 运行 0/1` 位置）；各章节 → 各自前端**右下角** pill。
- 全部首发 **1.0.0**，之后只动发生变化的部分：修幻觉 bug → 仅 hallucination 升 1.0.1，只有幻觉页面提醒；hub 升级 → 仅 hub 右上角提醒。
- 远端 `versions.json` = `{hub: "1.0.0", hallucination: "1.0.1", ...}` 一张表，各前端只查自己的键、只跟自己比。
- hub 总览章节卡片显示各章版本号（仅展示，不做检查，保持解耦）。

## 设计总览

```
页面加载 → fetch 各自后端 API 拿本地版本（新增 version 字段）
        → fetch 远端 versions.json（raw.githubusercontent → jsdelivr 兜底，5s 超时，失败静默）
        → semver 比较 → 有新版：角标变醒目按钮 → 弹窗（更新日志 + 复制 git pull + 忽略此版本）
```

- **更新动作 = 指引**：复制 `git pull` 命令 + GitHub 链接；不做应用内自动更新。
- **忽略**：`localStorage["update.ignored.<slug>"]`；之后仅出现更新的版本才再提醒。
- **静默失败**：无外网时只显示普通角标；点击角标手动重查并 toast 结果。
- **CSP 适配**：jailbreak、guardrail 显式 `connect-src 'self'`，alignment `default-src 'self'` 兜底——三者 connect-src 加入 `raw.githubusercontent.com` + `cdn.jsdelivr.net`；hallucination 无 CSP 不动。

## 改动清单

### 1. 仓库级（新增）
- **`/versions.json`**：6 组件键全预留（含 marksec/datamark），本轮 4 章 + hub 接 UI。
- **CHANGELOG.md**（Keep-a-Changelog、中文）：新增 `hub/`、`guardrail_toolkit/`、`alignment_toolkit/`、`Jailbreak-tookit/`；`hallucination/CHANGELOG.md` 已存在，补 1.0.0 条目。
- **根 `README.md`**：「版本与更新」小节（用户视角：角标含义、点更新复制 git pull；维护者视角：发版 checklist——改版本常量、写 CHANGELOG、同步 versions.json、打 `组件名-vX.Y.Z` tag）。

### 2. hub（改 6 个文件）
- `_version.py` + `pyproject.toml`：0.1.0 → **1.0.0**。
- `config.py`：`DEFAULTS` 加 `"update_check_repo": "ZJU-TrustAID/trustllm-toolkit"`（fork 可覆盖）+ property。
- `app.py`：`/api/hub-info`（:72-80）响应加 `update_check_repo` 字段。
- `static/shell.js`：右上角角标接检查逻辑——有新版变可点击醒目态（amber + 圆点），复用 `el()`、`mdToHtml()`（app.js:98）、`.modal-mask/.modal` CSS、`toast()`。
- `static/styles.css`：角标更新态 + 弹窗日志排版少量样式。
- `static/index.js` + `registry.py`：`ChapterManifest` 加 `version` property、`public_view()`（:232-249）透出；卡片 meta 显示 `v1.0.0` chip。六个 `chapter.yaml` 各加 `version: 1.0.0`（校验器不限制未知键，安全）。

### 3. 各章节前端（统一模式）
每章新增自包含 **`update.js`**（~120 行，同一骨架只换常量与挂载点；章节须独立可用，不跨目录共享）+ 就地写 CSS（固定右下角 pill；更新态 amber + 圆点 + 呼吸动画）：

| 组件 | update.js 位置 | 本地版本来源 | 后端改动 | 挂载点 |
|---|---|---|---|---|
| hallucination | `web_demo/static/update.js`（静态目录全放行） | `server.py` 新增 `DEMO_VERSION="1.0.0"`，`/api/health`（:65）返回 `version`，`server_version` 头改用该常量 | server.py | `index.html` 加 `<script src="update.js">` |
| jailbreak | `website/dist/update.js` | `website/server.py` 新增 `WEBSITE_VERSION="1.0.0"`，`/api/health`（:226）返回 `version` | `PUBLIC_FILES`（:34-39）注册 `/update.js`；CSP（:192）放宽 connect-src | `dist/index.html`：script + 新增 `<dialog id="update-dialog">`（克隆 help-dialog 模式 app.js:672） |
| alignment | `docs/static/update.js` | `docs/server.py` `/api/health`（:399）加 `alignment.__version__`；`src/alignment_toolkit/__init__.py:33` 与 pyproject 0.1.0→1.0.0 | 静态 allowlist（:418-432）注册 `/update.js`；CSP（:377）放宽 | `console.html` + `index.html`（hub iframe 落地页）各加 script；demo/guide 顺手加 |
| guardrail | `src/guardrail_toolkit/static/update.js` | `__init__.py` 新增 `__version__="1.0.0"`（pyproject 同步），`/api/info` 返回 `version` | 静态 map（:125-130）注册 `/static/update.js`；CSP（:97）放宽 | `static/index.html` 加 script + JS 建 `<dialog>` |

update.js 骨架（每份文件顶部常量即文档）：
```js
const COMPONENT = "hallucination";      // ← 各章差异点
const CHANGELOG_PATH = "hallucination/CHANGELOG.md";
const REPO = "ZJU-TrustAID/trustllm-toolkit";
const SOURCES = [`https://raw.githubusercontent.com/${REPO}/main/versions.json`,
                 `https://cdn.jsdelivr.net/gh/${REPO}@main/versions.json`];
// 并行 fetch 本地 version + 远端 versions.json（AbortSignal.timeout(5000)，双源依次尝试）
// semver 比较 → pill / 醒目按钮；点击 → 弹窗（当前→最新、changelog 懒加载 esc+pre-wrap 渲染；
//   [复制更新命令 git pull][GitHub ↗][忽略此版本][关闭]）
// 测试钩子：localStorage["update.test.local"]="<假版本>" 强制本地版本号供验证
```
jailbreak 原有 root-absolute `/api/...` 在 iframe 下本就逃出代理前缀（现存问题），update.js 一律用相对路径，不扩大修复范围。

### 4. 发布流程约定（写进根 README）
一次提交内完成：版本常量 + 组件 CHANGELOG + 根 versions.json + tag `<组件>-vX.Y.Z`（如 `hub-v1.0.1`）；hallucination/RELEASE.md 的纯 `vX.Y.Z` tag 约定同步更新为带前缀。

## 验证

1. `pytest hub/tests alignment_toolkit/tests`；起 hub：`python hub/start.py`。
2. curl hub `/api/hub-info`、各章 `/api/health`、`/api/info` 确认 `version: 1.0.0`；页面右上/右下角显示 v1.0.0。
3. 模拟更新：`localStorage["update.test.local"]="0.0.1"` 刷新 → 角标醒目 → 弹窗内容、复制命令、忽略逻辑逐项验证。
4. 断网/屏蔽 raw 与 jsdelivr：页面正常、仅普通角标（静默失败）。
5. iframe 解耦：hub 工作台内嵌各章角标正常（/proxy 代理下相对路径）；各章 standalone 直跑同样正常。
6. CSP：三章节页面 fetch 远端不被拦截（console 无报错）。