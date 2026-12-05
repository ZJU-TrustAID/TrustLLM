# hub 章节前端生命周期说明（给各章作者）

> 一句话结论：**各章前端不需要为这次改动修改任何代码。** 本文说明 hub 如何嵌入你的前端、
> 什么情况下你的页面会被重新加载、新增的「重置」按钮是什么语义，以及一个可选的 `?reset=1` 钩子。

相关文档：`ENV_CARD.md`（模型与运行环境卡片 / 消息协议）、`ENGLISH_VERSION.md`（中英文规范）。

## 1. hub 怎么嵌入你的前端

- 你的前端服务由 hub 以 `mode: proxy` 反代到同源路径 `/proxy/{toolkit}/…`，放在一个 iframe 里。
- iframe 地址 = 清单里的 `frontend.entry`，若清单声明了 `frontend.languages`，hub 会追加 `?lang=zh|en`。
- 因为同源，你的页面和 hub 共享 `localStorage`；「嵌入 hub」的判定沿用 `window.frameElement?.id === "chapter-iframe"`。
- **注意**：现在 hub 页面里可能同时挂着多个章节的 iframe，它们的 `id` 都是 `chapter-iframe`。
  请只用 `window.frameElement` 判断，不要在父文档里 `getElementById("chapter-iframe")`。

## 2. 你的页面什么时候会（不会）被重新加载

hub 外壳现在是一个**不跳转的常驻页面**：总览和各章工作台都是它的视图，切换只是显隐。
你的 iframe 第一次就绪后会一直活着，切走再切回，页面里的对话、表单、滚动位置、进行中的请求都原样保留。

| 用户操作 | 你的前端会发生什么 |
|---|---|
| 第一次进入本章 | 服务就绪后创建 iframe，页面正常加载（初始状态 + 你自己的持久化恢复逻辑） |
| 点「启动」 | 同上 |
| 从左侧切到别的章节 | **不重载。** iframe 隐藏（`display: none`），脚本继续运行，轮询 / 流式请求继续 |
| 再切回本章 | **不重载。** 原样显示。hub 会向你的 `window` 派发一次 `resize` 事件（见 §4） |
| 回「总览」 | **不重载。** 同「切到别的章节」 |
| 浏览器前进 / 后退 | 同切换章节，不重载 |
| 点「停止」 | hub 停掉你的服务进程并**销毁 iframe**，回到「尚未启动」占位；下次启动是全新加载 |
| 点「重置」 | 服务不动，iframe **重新加载一次**，地址带 `?reset=1`（见 §3） |
| 浏览器刷新（F5） | 整个 hub 重载，所有章节的 iframe 全部重新加载；服务进程不受影响 |
| 切换中英文 | 同 F5（整页重载） |

### 2.1 「启动」与「停止」的两个细节

- **同一章的启动请求在 hub 服务端排队。** 声明了 `frontend.autostart: true` 的章节，进入工作台时 hub 会
  自动启动一次；这时再点「启动」，两个请求只隔一两秒。修复前它们会各拉起一个进程，后一个绑定端口失败，
  收尾时又清掉了前一个的登记，前一个活了下来却没人认领。现在第二个请求等第一个结束后直接返回「已就绪」
  （hub `CHANGELOG.md` 未发布条目，hub 重启后生效）。
- **「停止」只对 hub 自己拉起的服务可用。** 某章显示「就绪」但「停止」是灰的，说明 hub 没有认领这个服务
  （上面那个问题修复前的典型后果）：在机器上结束该章端口对应的进程组，再在 hub 里点一次「启动」。

## 3. 「重置」的语义

**重置 = 只对这一章做一次浏览器刷新。** 效果和用户在你的 iframe 里按 F5 完全一样：JS 内存清空，
你持久化到 `localStorage` / 服务端的东西照常恢复。它和 F5 的唯一区别是范围：重置只影响当前章节，其它章节不动。

重置时 hub 给 iframe 地址追加 **`reset=1`**：

- 只在重置触发的这一次加载里出现；页面加载完成后 hub 会自动把它从你的地址栏去掉，
  所以你之后自己 `location.reload()` 不会被再次重置。
- **不响应它，什么都不变**——这就是默认行为，也是推荐做法。
- 只有当你希望「重置时把本章存下的草稿也清掉」，才需要响应它。示例：

```js
// 可选：让「重置」同时清掉本章的草稿。放在初始化脚本里。
if (new URLSearchParams(location.search).get("reset") === "1") {
  localStorage.removeItem("mychapter.draft.v1");   // 只清你自己的键
}
```

不要在响应里清这些：`hub.common.v1`（公共参数）、`hub.env.{toolkit}.v1`（环境卡回传）、
`envcard.{toolkit}.v1`（环境卡）——它们是环境配置，不属于「本章草稿」。

重置**不会**碰你的服务进程：服务端内存里的任务、日志缓冲、已加载的模型都还在。如果你的章节
希望重置时服务端也回到初始状态，那需要你的服务端自己提供接口，并由你响应 `reset=1` 时调用。
hub 不会替你重启服务——章节服务是整台机器共用的单例，重启会影响其他正在使用的人。

各章目前「重置后会自动恢复」的东西（供参考，均为各章现有行为）：

| 章节 | 重置后仍在 | 重置后清空 |
|---|---|---|
| DataMark (datamark) | 最近实验的日志 + 报告（服务端磁盘） | 方法 / 参数 / 数据集选择 |
| JailLLM (jailbreak) | 聊天记录、运行历史、loss 曲线（localStorage） | 参数输入、模式、选中方法 |
| AlignLLM (alignment) | 最近任务状态 + 日志（服务端内存） | 训练表单、GPU 选择 |
| UnlearnLLM (unlearning) | 表单（localStorage）、任务状态 + 日志 | 校验提示 |
| GuardLLM (guardrail) | 环境卡配置 | 整个对话、审计结果 |
| HalluLLM (hallucination) | 环境卡配置 | 整个对话、检测结果、方法 / 参数 |
| MarkSec (marksec) | 表单草稿、实验记录列表 | 上一次结果面板 |

## 4. 隐藏期间需要注意的事

切走后你的 iframe 是 `display: none`，浏览器会把它当作后台标签页：

- `setTimeout` / `setInterval` 可能被限频（约 ≥1s），`requestAnimationFrame` 暂停。
  常规的状态轮询不受影响；不要用 rAF 驱动关键逻辑。
- `fetch` / SSE / WebSocket 照常工作，进行中的流式回复会在后台收完。
- 页面宽高为 0：**隐藏期间初始化的页面**（比如你的服务很慢、用户已经切到别的章节时才就绪）
  按宽度画的 canvas 会是 0 宽。hub 在切回时会派发一次 `resize`，请在 `resize` 里重新测量 / 重绘：

```js
window.addEventListener("resize", () => { redrawCharts(); });
if (window.innerWidth === 0) { /* 首次布局等 resize 再做 */ }
```

- 不要用 `document.visibilityState` / `visibilitychange` 判断「用户是否在看」来做停轮询之类的逻辑时
  假设隐藏 = 离开：在 hub 里隐藏只是切到别的章节，用户随时会切回来。
- 长任务不要依赖「客户端断开就取消」：在 hub 里切走时 iframe 仍然活着、仍在轮询，不会触发断开。

## 5. 现有协议全部不变

- `postMessage`：`trustllm-hub-env`、`trustllm-hub-params`、MarkSec / UnlearnLLM 的快照请求与回传，
  以及 `hub.env.{toolkit}.v1` 的 `storage` 事件——hub 现在按**消息来源窗口**找到对应章节，
  所以后台章节发来的消息也会被正确接收，不会串到别的章节。
- 语言：仍通过 `?lang=` 传入；hub 切换语言会整页重载（见 §2）。
- 服务端：hub 没有新增任何接口；`/api/chapters/{toolkit}/server/start|stop|status` 不变。

## 6. 给作者的自检清单（可选）

如果你的章节满足下面几条，在 hub 里的体验就是完整的；不满足也不会坏，只是体验打折扣：

- [ ] 初始化时 `window.innerWidth === 0` 不会报错，且在 `resize` 后能正确重绘
- [ ] 长任务用轮询 / SSE 跟踪，而不是依赖 rAF 或「客户端断开即取消」
- [ ] 嵌入判定用 `window.frameElement`，不在父文档里按 id 找自己
- [ ] 如果希望重置时清草稿，响应 `?reset=1` 且只清自己的键

hub 侧的回归测试（切换不重载、重置重载、停止销毁、旧链接跳转、整页刷新）：
`cd hub && node tests/shell_persistence.browser.mjs`，需要一个正在运行的 hub，
可用 `HUB_TEST_URL` / `CHROMIUM_PATH` 指定地址和浏览器。
