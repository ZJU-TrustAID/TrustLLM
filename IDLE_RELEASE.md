# 工作台「空闲释放」接入说明（给各章作者）

> 一句话结论：**默认 `0`，章节行为完全不变（每次真实调用结束即释放显存）；用户设成大于 `0` 后，
> 两次调用之间模型留在显存里，加载后 N 分钟自动释放，模式条右侧出现带倒计时的按钮，可点击提前释放。**
> 参考实现 = 幻觉章节 `hallucination/web_demo/`（`real_backend.py` 调度、`worker.py` 计算、
> `static/index.html` + `static/mode.js` 前端）。本文的代码都摘自那里，照抄后按本章情况裁剪即可。

相关文档：`MODEL_LIFECYCLE.md`（模型生命周期规范，本文是它「轻服务 + 子进程」路线的可选扩展）、
`ENV_CARD.md`（环境设置卡片）、`HUB_CHAPTER_LIFECYCLE.md`（hub 如何嵌入与重载章节前端）、
`ENGLISH_VERSION.md`（中英文规范）。

## 1. 语义

| 设置 | 行为 |
| --- | --- |
| `0`（默认） | 每次真实调用新起一个 worker 子进程，调用结束进程退出，显存立即释放。**与接入前完全相同**，按钮不显示 |
| `> 0`（分钟） | 一次调用**正常结束**后 worker 不退出；配置相同的下一次调用直接复用已加载的模型；从模型加载完成起 N 分钟后自动结束进程（固定窗口，期间的调用不延长倒计时） |

- **计时规则**：固定窗口，从 **worker 被保留（模型加载完成）的时刻**算起。发消息、做检测都**不会**
  延长倒计时；窗口在一次调用进行中到期时不打断调用，调用一结束立即释放。状态轮询、配置保存、
  模型校验、预设回放是轻量请求，不加载模型，也不碰计时。用户想用得久，把数值设大。
  （护栏章节是「空闲」语义：每完成一次调用重新计时。幻觉章节没有采用，因为用户要的是看得见的倒计时。）
- **默认值必须是 `0`**：这样不改变章节默认的显存占用，`MODEL_LIFECYCLE.md` 里「调用结束即释放」的
  默认行为照旧成立；非 0 是用户显式选择的常驻窗口。
- **和护栏章节的区别**：护栏是进程内常驻（方案 B），它的 `0` 表示「不自动释放、一直常驻」；
  本文是子进程路线，`0` 表示「用完即释放」。**两种模式下 `0` 的含义相反，字段文案不要照搬**，
  建议写「空闲释放（分钟，0 为用完即释放）」。

## 2. 总体设计

把 worker 的生命周期从「一次调用」放宽为「一个空闲窗口」，其余不变：

- **worker 按行循环读请求**：一行一个 JSON，处理完回 NDJSON；stdin 读到结尾就退出。
  默认模式下服务端每发一个请求就关闭 stdin，worker 处理完即退出——与原来一样。
- **释放 = 结束进程**：钩子、探针、评审模型等派生状态随进程一起消失，不需要进程内卸载那套
  `gc.collect()` / `empty_cache()` 的正确性证明。
- **不会留孤儿**：服务退出或被杀时 stdin 关闭，worker 自行退出（服务退出时还会显式结束它）。
- **何时保留**：只有正常跑完（收到最终块 `{"ok": true, …}`）且设置大于 0 才保留。
- **何时复用**：模型、设备、精度、辅助模型来源、界面语言都相同（下称「配置指纹」）。种子不计入——
  它每个请求都会重新设置。

| 触发 | 行为 |
| --- | --- |
| 窗口到期 | 结束进程。恰有调用在跑则不打断，调用一结束立即释放 |
| 手动释放（按钮） | 结束进程。有调用在跑则拒绝（后端报错、前端禁用按钮） |
| 配置改变（指纹变了） | 空闲中的旧进程立即释放；否则下一次调用换新进程 |
| 设置改回 `0` | 空闲中的进程立即释放；有调用在跑则等它结束，结束后不保留 |
| 「停止实验」 | 杀掉的正是这个常驻进程，**停止 = 同时释放**，下一次调用重新加载 |
| 调用出错 / 客户端断开 | 不保留，直接结束 |
| 服务退出 | 结束进程 |
| 在 hub 里点「停止」 | hub 向服务的整个进程组发结束信号，worker 与服务同组，一并结束 |

**不适用的情况**：权重加载在服务进程内的章节（方案 B），请按 `MODEL_LIFECYCLE.md` §6 的
`ModelHandle` 骨架做进程内卸载；vLLM 这类只能杀进程的组件，参照护栏章节的 `VllmProcess`。

## 3. 后端改造

### 3.1 worker：循环读请求，每个请求重置进程级状态

```python
def _begin_request(model_cfg):
    """每个请求开始时：重新设置种子（不沿用上一个请求的随机状态），日志计时与已记录状态归零。"""
    global _T0
    from transformers import set_seed
    set_seed(int(model_cfg.get("seed") or 0))
    _T0 = time.time(); _LOGGED.clear(); _DOWNLOAD_STARTED.clear()

def _end_request():
    """请求结束后回收临时权重（评审模型、BERTScore）留下的缓存块。"""
    import gc, torch
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

def main():
    ctx, loaded = None, None
    for line in sys.stdin:                      # stdin 读到结尾即退出
        try:
            request = json.loads(line)
            model_cfg, aux_cfg = request["model_cfg"], request["aux_cfg"]
            wanted = (model_cfg.get("model"), model_cfg.get("device"), model_cfg.get("dtype", "auto"), aux_cfg)
            if ctx is None:
                ctx, loaded = WorkerContext(model_cfg, aux_cfg=aux_cfg), wanted
            elif wanted != loaded:              # 服务端保证配置一致才复用；对不上宁可失败
                raise RealBackendError(tr("error.warm_mismatch"))
            _begin_request(model_cfg)
            for chunk in run_action(request["action"], request["payload"], model_cfg, ctx=ctx):
                sys.stdout.write(json.dumps(chunk, ensure_ascii=False) + "\n"); sys.stdout.flush()
            _end_request()
        except Exception as exc:
            sys.stdout.write(json.dumps({"ok": False, "error": str(exc)}) + "\n"); sys.stdout.flush()
            sys.exit(1)                         # 出过错的进程不保留
```

必查三项：`run_action` 之类的入口要能接收**已有的上下文**而不是每次新建；上下文里逐请求生效的配置
（如种子）要换成本次请求的；本章安装的 forward hook 必须在 `finally` 里移除（幻觉章节的 ITI 已如此）。

### 3.2 调度器：保留与复用

`_worker_chunks`（派发一次调用）的改动只有四处：

```python
keep_stdin = self._idle_minutes > 0     # ① 0：请求写出后关闭 stdin，与原来逐字相同
warm = self._warm
if warm and warm.fingerprint == fingerprint and warm.process.poll() is None:
    process = warm.process               # ② 指纹相同：复用
else:
    self._stop_warm("config-change" if warm and warm.fingerprint != fingerprint else "crashed")
    process = subprocess.Popen(...)
...
process.stdin.write(request + "\n"); process.stdin.flush()
if not keep_stdin:
    self._close_stdin(process)
for line in process.stdout:
    ...; yield chunk
    if "ok" in chunk:                    # ③ 常驻时进程不会退出：收到最终块就跳出读循环
        finished = chunk.get("ok") is True; break
# ④ finally：运行结束时才决定保留与否
retain = (finished and keep_stdin and self._idle_minutes > 0 and self._cancel_epoch == epoch
          and process.poll() is None and fingerprint == self._fingerprint())
```

「是否保留」到 `finally` 里才定，是因为运行中途用户可能改了设置或配置、点了停止——这些情况下都不保留。

### 3.3 计时与释放

```python
def _disarm_idle(self):
    self._idle_generation += 1                 # 让已排队的旧回调失效
    if self._idle_timer: self._idle_timer.cancel(); self._idle_timer = None
    self._unload_at = None

def _arm_idle(self):
    """调用方持有运行锁。固定窗口：从 worker 被保留的时刻起算，每次调用结束只按剩余时间重排。"""
    self._disarm_idle()
    if self._warm is None or self._idle_minutes <= 0: return
    delay = self._warm.since + self._idle_minutes * 60 - self._clock()
    if delay <= 0:                      # 窗口在这次调用进行中到期，或设置被调小到已经过了
        self._stop_warm("idle"); return # 当场释放：不等计时器线程，免得释放前又被下一条调用复用
    self._unload_at = self._wall_clock() + delay
    self._idle_timer = self._timer_factory(delay, self._idle_release, args=(self._idle_generation,))
    self._idle_timer.daemon = True; self._idle_timer.start()

def _idle_release(self, generation):
    if generation == self._idle_generation:
        self.release(reason="idle")

def release(self, *, reason):
    """运行锁非阻塞获取：拿不到说明有调用在跑——手动释放报错，空闲到期跳过。"""
    if not self._worker_lock.acquire(blocking=False):
        if reason == "manual": raise RealBackendError(tr("error.unload_busy"))
        return False
    try: return self._stop_warm(reason)
    finally: self._worker_lock.release()

def _stop_warm(self, reason):
    """调用方持有运行锁：先关 stdin 让 worker 自行退出，5 秒不退再强杀；服务退出时直接杀。"""
```

`configure(idle_unload_minutes=…)`：校验 0–525600 的有限非负数（可带小数）；拿得到运行锁就立即
生效（改回 0 即释放、否则按新时长和保留时刻重算到期时间），拿不到说明有调用在跑，只记下新值，等它结束再处理。

### 3.4 接口约定

| 接口 | 约定 |
| --- | --- |
| `POST …/config` | 接收 `idle_unload_minutes`；非法值报错且不覆盖已保存的设置 |
| `POST …/unload` | 手动释放，返回最新状态；有调用在跑时报错 |
| `GET …/status` | 新增 `idle_unload_minutes`、`unload_at`（预计释放的 Unix 秒；模型常驻期间一直返回，实验在跑时也不例外，否则为 `null`）、`worker_pid`；常驻时 `loaded` 为真 |

`service_mode` 保持各章原值不变（幻觉章节仍是 `"worker"`）——它是架构标识，前端和其他工具可能依赖它。

### 3.5 与「停止实验」按钮的兼容规则

两者没有逻辑冲突，只需守住三条：

1. **停止 = 释放**。正在进行的生成或带钩子的缓解无法从外部安全打断，杀进程是唯一可靠的取消方式，
   所以被停止的常驻进程不再保留。这是预期行为，写进本章 README。
2. **释放不打断运行**：空闲到期与手动释放都走「非阻塞拿运行锁」，拿不到就跳过或报错；
   清理常驻记录只发生在调用的 `finally` 里，不会出现两处同时杀一个进程。
3. **释放不碰停止用的取消代号**：排队中的请求最多因为常驻进程被释放而冷启动，不会被误取消。
4. **实验运行期间按钮照常显示倒计时**，只是禁用。后端在模型常驻期间一直返回 `unload_at`；
   如果运行中把它置空，按钮文字会在每次调用时闪回不带时间的「释放显存」，调用结束又跳回来。
5. **调用一开始就刷新一次状态**：按钮立即禁用，不必等下一次 5 秒轮询（调用结束时原本就会刷新）。

### 3.6 与 hub 的配合

- **设置的持久化**：值存在浏览器里，服务重启后由页面在加载时重新同步给后端。hub 不会替章节
  重启服务（见 `HUB_CHAPTER_LIFECYCLE.md` §3）；章节的「一键更新」在原进程里重启服务
  （`os.execv`）后，更新脚本会等服务回来再重载页面，设置随之重新同步。只有服务重启了而页面
  没有跟着重载的情况（管理员手动重启、更新后服务没在 45 秒内回来），后端的设置会回到默认 `0`，
  直到页面刷新或再改一次这个字段。在意这个空档的话，让页面在 `/api/health` 的 `started_at`
  变化时重新同步一遍配置。
- **hub 的「停止」**：hub 向服务的整个进程组发结束信号，worker 与服务在同一进程组，会一并结束，
  不需要章节自己处理。
- **「停止」只对 hub 自己拉起的服务可用。** 声明了 `frontend.autostart: true` 的章节，进入工作台时
  hub 会自动启动一次；如果这时再点「启动」，两个请求只隔一两秒。修复前它们会各拉起一个进程，后一个
  绑定端口失败，收尾时又清掉了前一个的登记——前一个活了下来，hub 却不再认领它：状态显示「就绪」，
  「停止」是灰的，点了没反应。hub 现在把同一章的启动请求排队，失败收尾也只停自己拉起的进程
  （hub `CHANGELOG.md` 未发布条目，hub 重启后生效）。遇到这种情况，在机器上结束该章端口对应的
  进程组，再在 hub 里点一次「启动」。

## 4. 前端改造

### 4.1 环境卡片的「空闲释放」字段

两条硬约束，外加一种可选做法：

- **可选：直接在本章的 `env-card.js` 拷贝里加字段。** `ENV_CARD.md` 把它定义为各章通用的卡片模板，
  建议只改 init 配置；护栏章节也是不改模板、在外层追加章节自有字段。但各章拷贝目前并不相同，
  仓库级测试也没有强制它们一致，所以是否改模板由本章决定。下面的写法是不改模板的做法：
  等 `EnvCard.init()` 的 Promise 完成后，把字段挂到卡片的环境设置一行上。
- **值不能放进卡片的 `env`**：`env` 会作为 `common` 回传 hub，而 hub 的配置校验拒绝 `common` 里的
  未知字段（只认 device / dtype / seed 等）。存本章自己的键 `envcard.{toolkit}.idle.v1`。
- **文案走词典**：新键加在本章 `static/lang/zh.js` 与 `en.js`（两份键集合必须相同，且不能与
  `shared.js` 重复）；服务端文案加在 `messages/{zh,en}.json`。

```js
const IDLE_KEY = "envcard.hallucination.idle.v1";                       // 换成本章 toolkit 名
if (/[?&]reset=1(?:&|$)/.test(location.search)) localStorage.removeItem(IDLE_KEY);   // hub「重置」时清空
function idleMinutes() {
  const value = Number(localStorage.getItem(IDLE_KEY));
  return Number.isFinite(value) && value >= 0 ? value : 0;
}
EnvCard.init({ ..., onChange: (state) => syncEnvironment(state) }).then(attachIdleField);

function attachIdleField() {                     // 卡片初始化完（显卡列表返回后）才挂，否则会被重绘冲掉
  const row = document.querySelector("#env-card .ec-row");
  // <label class="ec-field"><span>空闲释放（分钟，0 为用完即释放）</span><input type="number" min=0 max=525600 step=any></label>
  // change：合法值写入 IDLE_KEY 后 await syncEnvironment(EnvCard.state())；空或负数回到上次保存的值
}
async function syncEnvironment(state) {           // 原来的 onChange 函数体，请求体多带一个字段
  const body = { device: state.env.device, dtype: state.env.dtype, seed: state.env.seed,
    idle_unload_minutes: idleMinutes() };
  ...
}
```

### 4.2 模式条右侧的倒计时按钮

```html
<nav class="mode-tabs">
  ... <span id="lang-toggle"></span>
  <button id="mode-unload" class="mode-unload" type="button" hidden
          data-text-title="mode.unload.title" data-text="mode.unload"></button>   <!-- 放在语言切换之后 -->
</nav>
```

```css
.mode-tabs > .mode-unload { flex: 0 0 auto; margin-left: auto; white-space: nowrap; font-variant-numeric: tabular-nums; }
.mode-tabs.has-lang > .mode-unload { margin-left: 0; }   /* 有语言切换时由它占住左侧空隙，两者一起靠右 */
```

```js
let unloadTicker = null, unloadAnchor = null, unloadExpired = false, unloadPending = false;
function renderUnloadButton(reachable, status) {        // 每次 5 秒状态轮询时调用
  const enabled = reachable && Number(status.idle_unload_minutes) > 0;
  unloadBtn.hidden = !enabled;                           // 为 0（或旧服务没有该字段）时隐藏
  const bar = document.querySelector(".mode-tabs");
  bar.classList.toggle("has-lang", Boolean(bar.querySelector(":scope > .lang-toggle")));
  stopUnloadTicker(); unloadAnchor = null;
  if (!enabled) return;
  const loaded = Boolean(status.loaded), busy = status.fitting || Number(status.active_runs) > 0;
  unloadBtn.disabled = !loaded || busy || unloadPending;
  unloadBtn.title = !loaded ? t("mode.unload.empty") : busy ? t("mode.unload.busy") : t("mode.unload.title");
  if (loaded && status.unload_at) {
    // 单位是秒！unload_at 是 Unix 秒、Date.now() 是毫秒
    unloadAnchor = { left: (status.unload_at * 1000 - Date.now()) / 1000, at: performance.now() };
    unloadTicker = setInterval(() => {
      paintUnloadButton();                              // 文案：「释放显存 · 分:秒」
      if (unloadSecondsLeft() === 0 && !unloadExpired) { unloadExpired = true; checkLiveStatus(); }
    }, 1000);
  }
  paintUnloadButton();
}
unloadBtn.addEventListener("click", async () => {
  if (unloadBtn.disabled) return;
  unloadPending = true; unloadBtn.disabled = true; unloadBtn.textContent = t("mode.unload.doing");
  try { await api("unload", {}); toast(t("mode.unload.released")); }
  catch (err) { toast(tf("mode.unload.failed", { message: err.message })); }
  finally { unloadPending = false; checkLiveStatus(); }
});
document.addEventListener("visibilitychange", () => { if (!document.hidden) checkLiveStatus(); });
```

- **倒计时不直接用服务器时间**：以每次状态轮询为基准（剩余秒数 + `performance.now()`），
  浏览器与服务器的时钟差不影响显示；页面切到后台被节流后，回到前台补一次轮询。
- **反馈用 toast**：不要写到页面上的说明元素，那种元素可能已被移除。
- **实验运行期间按钮是灰的，但文字仍是「释放显存 · 分:秒」**并且继续往下走：禁用和倒计时是两件事，
  悬停提示「实验进行中，结束后才能释放显存」。
- **语言切换**：按钮的 `data-text` 只在页面加载时渲染一次，倒计时文案由上面的函数接管。

用到的词典键（中英各一份）：

| 键 | 用途 |
| --- | --- |
| `envcard.idle.field` / `envcard.idle.hint` | 字段标签与悬停说明 |
| `mode.unload` / `.title` / `.empty` / `.busy` / `.doing` / `.failed` | 按钮基础文案 |
| `mode.unload.countdown` | 「释放显存 · {time}」 |
| `mode.unload.released` | 释放成功的 toast |

服务端文案：`error.idle_invalid`（取值范围）、`error.unload_busy`（运行中拒绝释放）、
`error.warm_mismatch`（进程配置与请求不一致）。

## 5. 测试

### 5.1 pytest（离线，不加载权重）

两个替身：计时器工厂（只记录排上的回调，由测试决定何时触发）和按行循环的假 worker。
把它们通过构造参数和 `monkeypatch` 注入——所以调度器的 `__init__` 要接收
`timer_factory` / `clock` / `wall_clock`，worker 路径要能替换。

```python
LOOP_WORKER = ("import json, os, sys, time\n"
               "for line in sys.stdin:\n"
               "    action = json.loads(line).get('action')\n"
               "    if action == 'sleep': time.sleep(60)\n"
               "    print(json.dumps({'ok': action != 'fail', 'error': 'boom' if action == 'fail' else None,\n"
               "                      'result': {'pid': os.getpid()}}), flush=True)\n")
manager = RealModelManager(timer_factory=_FakeTimers(), clock=lambda: now[0], wall_clock=lambda: 1e6 + now[0])
```

必须覆盖的场景（幻觉章节的 14 个用例在 `tests/web_demo/test_real_worker_mode.py` 末尾，可直接翻译）：

| 场景 | 断言要点 |
| --- | --- |
| 默认 0 | 两次调用是不同进程；调用后 `loaded` 为假 |
| 开启后复用 | 两次调用同一 pid；`unload_at` = 保留时刻 + N 分钟；只有一个计时器 |
| 空闲到期 | 进程结束；之后的调用是新进程 |
| 调用不延长倒计时 | 第二次调用后只剩剩余时间；到期时间不变；已撤销的旧回调晚到不生效 |
| 窗口在调用中到期 | 不打断调用；调用一结束当场释放，不排计时器 |
| 中途调小 / 调回 0 | 按保留时刻算；新时长已过则立即释放 |
| 手动释放 | 进程结束；没有常驻进程时是空操作 |
| 运行中 | 空闲到期跳过；手动释放报错；`unload_at` 照常返回（按钮禁用但倒计时继续显示） |
| 停止实验 | 常驻记录清空、无计时、运行锁释放 |
| 调用出错 | 不保留 |
| 换模型 / 改种子 | 换模型换进程；只改种子仍复用 |
| 取值校验 | 负数、非数字、NaN、布尔、超上限都报错且不覆盖旧值 |
| 每请求重置种子 | 同种子的采样结果可复现 |

**旧测试不用改**：默认 0 下服务端仍然「写出请求即关闭 stdin」，那些靠 `sys.stdin.read()` 读到
结尾才执行的假 worker 照常工作。

### 5.2 真实模型端到端（交付前手动跑一次）

用独立端口的测试服务，不要动正在运行的章节服务。幻觉章节 2026-12-04 在一张 L40 上用
Qwen2.5-7B-Instruct 的结果，可作为参照：

- 默认 0：调用后 `nvidia-smi` 上无该进程。
- 开启后：冷加载约 8 秒，复用后约 0.4 秒；同一 pid 占约 15 GB；贪心输出两次一致；同种子采样一致。
- 运行中手动释放被拒；停止实验后进程消失；手动释放、空闲到期、改回 0 之后 `nvidia-smi` 上均无残留。
- 固定窗口（设 30 秒）：连续 3 次调用后到期时间不变（还剩 17.4 秒，而不是回到 30 秒）；长实验跨过
  窗口终点时正常跑完，跑完即释放；下一次调用重新加载，倒计时回到 30 秒。
- **占用运行要用会产生长回答的提示词，并等状态接口确认「正在运行」**——只调大
  `max_new_tokens` 没用，模型回答很短时几秒就结束了。

### 5.3 浏览器检查（Playwright）

- 字段在环境设置一行、默认 0；修改后 `config` 请求体带 `idle_unload_minutes`，本地键同步。
- 设为非 0 后按钮出现，右边缘贴齐模式条内沿；独立启动时语言切换在它左边。
- 真实调用后按钮文案形如「释放显存 · 15:00」且逐秒递减；点击后出现 toast、按钮禁用。
- 第二次调用运行期间：按钮禁用，文字仍是「释放显存 · 14:54」并在运行中继续递减；结束后恢复可点击，
  读数接着往下走（14:48）。
- 设回 0 后按钮隐藏。
- **等字段出现再断言**（`waitForSelector("#ec-idle-minutes")`）：卡片要等显卡列表查询返回才初始化完。

## 6. 文档与清单

- 本章 `CHANGELOG.md` 与 `CHANGELOG.en.md`（未发布 → Changed）。
- 本章工作台 README 的「模型显存生命周期」一节：补空闲释放语义、与「停止实验」的关系。
- `chapter.yaml` 里描述服务形态的注释按需更新；**配置模板里不要加 `common` 的未知字段**，
  这个值也不需要经 hub 透传（页面加载时会把它随其他配置同步给后端）。
- 接入本功能不需要改 hub，也不需要改版本号（随下次发版）；`env-card.js` 等共享件按 4.1 的说明自行决定。
  （3.6 提到的 hub 并发启动修复是 hub 自身的问题，不是接入本功能的前提。）

## 7. 踩过的坑

| 现象 | 原因与做法 |
| --- | --- |
| 倒计时显示成「14999:49」 | `unload_at` 是 Unix **秒**，`Date.now()` 是**毫秒**，相减后要除以 1000 |
| 挂上去的字段过一会儿消失 | 卡片拿到显卡列表后会重绘环境设置一行；必须等 `EnvCard.init()` 完成后再挂 |
| 语言切换按钮留在最左 | 让语言切换和释放按钮「谁排第一谁占住左侧空隙」：`has-lang` 由 JS 标记，不能只靠一条 CSS |
| 复用后同种子的采样结果变了 | worker 只在启动时设过种子；改成每个请求开始时重新设置 |
| 换种子后缓解方法还用旧种子 | 复用的上下文里存着第一个请求的配置；每个请求开始时替换 |
| 常驻后读循环卡住 | 进程不再退出，`for line in stdout` 等不到结尾；收到最终块就 `break` |
| 页面看不到释放失败 | 原先写到页面上的说明元素，而那个元素已被移除；反馈用 toast |
| 运行中点不到「停止」却想保留模型 | 做不到，也不应该做：停止 = 释放，如实写进文档 |
| 空闲中的进程在服务被杀后残留 | 不会：stdin 随服务关闭，worker 读到结尾自行退出；服务正常退出时还会显式结束它 |
| 每次调用时按钮闪回灰色的「释放显存」 | 运行中把 `unload_at` 置空了（「空闲」语义的遗留）；固定窗口下到期时间不变，运行中也照常返回 |
| 窗口在实验中到期，下一条调用却复用了过期进程 | 调用结束后排的是 0 秒计时器，释放前有几毫秒空档；改成调用一结束当场同步释放 |
| 每次调用后倒计时又回到 N 分钟 | 第一版按「空闲」语义从每次调用结束重新计时；用户要的是固定窗口，从加载完成起算 |
| hub 里「停止」是灰的，服务停不掉 | 进入章节的自动启动与手动点「启动」并发，hub 失去对服务的认领；见 3.6 |
| 排查用的清理命令把自己杀了 | `pkill -f` / `pgrep -f` 会匹配到包含同一串文字的当前命令；把脚本写成文件再执行，或用 `[s]erve` 这类写法 |

## 8. 验收清单

- [ ] 默认 0：`nvidia-smi` 上调用结束即无该进程；页面无按钮；原有测试全部通过
- [ ] 设为 N：第二次调用不重新加载（日志里没有「正在加载模型」，耗时明显下降）
- [ ] 倒计时从模型加载完成算起，连续使用不延长；到期后进程消失、按钮回到禁用态；到期时恰有实验在跑则等它结束即释放
- [ ] 手动释放：进程消失、有 toast；运行中按钮禁用（倒计时照常显示）且后端拒绝
- [ ] 停止实验：进程消失，下一次调用重新加载
- [ ] 换模型 / 设备 / 精度 / 辅助模型：空闲中的旧进程立即释放
- [ ] 改回 0：恢复用完即释放
- [ ] 中英文界面各看一遍；`pytest tests/test_english_version.py -k {toolkit}` 通过
- [ ] 独立启动与嵌入 hub 两种方式都试过（嵌入态右侧没有语言切换，按钮仍靠最右）
- [ ] 在 hub 里点「停止」后，该章端口和显卡上都没有残留进程
