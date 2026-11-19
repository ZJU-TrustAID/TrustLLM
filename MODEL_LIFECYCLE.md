# 工具包模型生命周期规范（各章作者改造标准）

> 目标：**模型权重只在真实运行期间驻留显存；运行结束即释放，或空闲超时自动释放。**
> 本文是各章工具包改造的唯一验收标准。交互前端有**两条达标路线（方案 A / 方案 B）二选一**，
> hub 批量链路天然达标无需改造。改造时以当前工作区代码为基线。

## 0. 各章现状速查（改造前必读）

| 章节 | 现状评级 | 结论 |
| --- | --- | --- |
| data-watermark-toolkit | ✅ 已达标 | 服务进程永不加载权重，每次实验起独立子进程，跑完即释放（方案 A 形态）。无必改项 |
| alignment_toolkit | ✅ 已达标 | 控制台不占显存，训练/评估都在子进程内（`docs/server.py:136`）。无必改项 |
| hallucination | ✅ 已达标 | **方案 A 实现**：服务进程不持有权重，每次真实调用在独立 `worker.py` 子进程加载→执行→退出，释放隐式即时（`web_demo/real_backend.py` 调度 + `web_demo/worker.py` 计算）。无必改项 |
| Jailbreak-tookit | ⚠️ 懒加载但常驻 | 首次提交实时实验才加载（`website/server.py:91-126`），之后驻留直到服务停止。缺"释放"，按方案 A 或 B 改造 |
| MarkSec | ⚠️ 懒加载但常驻 | 首次请求懒加载（`src/api/engine.py:52-81`），之后驻留。缺"释放"，按方案 A 或 B 改造 |
| guardrail_toolkit | ❌ 启动即占显存 | `start.py` 启动即拉起 `vllm serve`（Qwen，`gpu_memory_utilization: 0.45`，KV cache 预分配）——未跑任何真实任务显存已被占用；XGuard 首次审计后 ~16GB 驻留。vLLM 只有"按需拉起+空闲杀进程"一条路 |

hub 批量链路（各章 `hub_adapter`，一次性子进程）**全部已达标**，不需要改——子进程退出即释放。

## 1. 两条达标路线（交互前端二选一）

### 方案 A：轻服务 + 每次调用独立子进程（推荐给"单次调用重、间隔长"的章节）

服务进程**零权重**：每次真实调用派发到全新 worker 子进程——加载 → 执行 → 回传结果 → 退出，
显存随进程结束交还操作系统。**释放是隐式且即时的**，没有计时器、没有卸载 API、没有重载一致性问题。

- 必做：进程锁串行（同一时刻至多一个 worker，防止多份权重挤爆显存）；客户端断开/异常必杀子进程；
  跨调用的 CPU 侧状态（缓存、探针簿记）留在服务端并随请求下发；状态接口报 `service_mode`。
- **参考实现（直接抄）**：hallucination `web_demo/real_backend.py`（调度器）+ `web_demo/worker.py`
  （计算与 NDJSON 协议）；批量实验型的参照 data-watermark-toolkit。
- 代价：**每次真实调用都冷加载模型**（7B 视盘速数十秒）。

### 方案 B：常驻服务 + 空闲自动卸载 + 手动释放（推荐给"连续小调用、延迟敏感"的章节）

权重懒加载进常驻服务进程，空闲 N 分钟自动卸载，另提供手动释放 API。连续交互全程热着，
但必须完整实现 R2–R4、R7–R9（计时器、锁、重载一致性），实现复杂度更高。

- **实现骨架**：见 §6 的 `ModelHandle`；vLLM 类组件只能进程级杀，参照 guardrail `hub_adapter.VllmProcess`。
- 代价：实现/测试工作量大；空闲窗口内显存仍被占用（影响同卡其他任务起跑）。

### 决策指引

| 你的场景 | 选 | 理由 |
| --- | --- | --- |
| 单次真实运行本身是分钟级（GCG 优化、训练、长拟合） | **A** | 冷加载相对运行时长可忽略，实现最简单 |
| 工作台默认小模型（~135M，秒级加载） | **A** | 冷加载无感 |
| 连续问答式教学演示 + 7B 级模型，要求流畅 | **B** | 每步都冷加载会毁掉体验 |
| 组件里有 vLLM serve | **B**（vLLM 部分） | vLLM 启动 1–2 分钟，只能"按需拉起 + 空闲窗口杀"，无法每次调用重启 |
| 拿不准 | **A** | 简单、达标快；后续觉得慢再迁 B |

## 2. 定义

- **真实运行（real run）**：会调用模型权重做前向 / 梯度 / 生成的请求。推理、检测、水印生成、审计、训练、ITI 拟合都算。
- **轻量请求**：`/health`、`/capabilities`、预设回放（preset replay）、历史结果查看、配置读取、表单校验。**轻量请求禁止触发模型加载，也禁止派发 worker 子进程**（现状大多已满足，改造时不得回退）。
- **释放（unload）**：进程内路径（方案 B）= 丢弃权重及全部派生对象的引用 → `gc.collect()` → `torch.cuda.empty_cache()`；子进程路径（方案 A）= worker 进程退出，由操作系统回收；vLLM = 杀掉 serve 子进程（vLLM 无优雅卸载）。
- **基线**：服务进程加载任何权重之前的显存占用（含 CUDA 上下文，约几百 MB 属正常）。验收一律用"回落到基线"，不用"归零"。

## 3. 通用要求

### 3.1 两方案共同

**R1 懒加载（零驻留）**
首个真实运行到达时才加载（方案 B）；方案 A 的服务进程根本不加载，等价满足。任何轻量请求不得触发加载或派发 worker。

**R5 派生状态一致性**
依赖权重的派生状态必须随权重生灭：方案 A 的缓存/探针簿记留在服务端时，必须携带所用模型信息，换模型后标记失效并在前端提示（参照 hallucination 的 `probe_stale`）；方案 B 重载时清空重建。带模型指纹校验的产物保留校验机制，不得绕过。重载/重派的 device/dtype 解析必须复用同一逻辑（尤其 `auto` → 解析后的具体卡）。

**R6 状态可见**
暴露状态接口（如 `GET /api/model/status`）：`{service_mode, loaded, model, device, dtype, last_used_at, …}`；方案 A 必须报 `service_mode: "worker"` 供前端分支展示。每次真实运行结束（含流关闭）前端立即刷新状态，不等轮询周期。

**R10 并发约束**
真实调用必须串行或显式并发上限（方案 A：进程锁，同一时刻至多一个 worker；方案 B：拟合类独占锁）。轻量请求不受限。

### 3.2 方案 B 专属（选 B 必须全做）

**R2 卸载触发（两条都必须有）**
- (a) **空闲自动卸载**：真实运行结束后启动计时；超时未有任何真实运行则自动释放。计时器在每次真实运行完成时重置。建议用 daemon `threading.Timer`，不引入新依赖。
- (b) **显式卸载 API**：如 `POST /api/model/unload`；前端提供"释放显存"入口（可与状态展示合并）。

**R3 释放的正确性**
- 派生对象与权重**一起**释放：hook 管理器、已拟合的探针/方向向量、attack 对象、LoRA adapter、采样缓存。
- 顺序：丢弃引用 → `gc.collect()` → `torch.cuda.empty_cache()`。
- tokenizer、水印检测器等纯 CPU 轻量对象可保留，但引用了 GPU 权重的不行。

**R4 卸载并发安全**
- 真实运行进行中**禁止卸载**（用锁或引用计数；fit 类独占锁与卸载互斥）。
- 卸载进行中新到的真实运行：等待卸载完成后触发重载，不得崩溃。
- 流式生成以**流关闭**为运行结束，才能重置计时。

**R7 配置约定**
- 参数名统一：`idle_unload_minutes`。默认值：transformers 常驻 **10**；vLLM 按需进程 **30**（启动成本高）。`0` = 禁用自动卸载（仅保留手动卸载）。
- 通过各章**现有**配置链透传（hub 渲染 JSON / 前端表单 / CLI 参数），独立运行（不经 hub）时同样生效。
- hub 侧后续会在 `common` 参数中统一暴露该参数；各章先支持本地配置与默认值即可，不必等 hub。

**R8 日志**
卸载/重载事件写入服务日志（时间 + 触发原因：idle / manual / reload），便于排查。

**R9 例外（豁免条款）**
配置显式设 `idle_unload_minutes: 0` 允许常驻（如课堂演示需要稳定低延迟），不算违规，但显式卸载 API（R2-b）必须保留。辅助模型（NLI / embedding）同样受本规范约束，如需默认常驻须写入配置并注明理由。

### 3.3 方案 A 专属（选 A 必须全做）

**R11 worker 协议卫生**
父子进程用 NDJSON 单行 JSON 通信；**worker 的一切诊断输出必须走 stderr**（stdout 一旦混入非 JSON 行，父端解析即崩）。最终块固定 `{"ok": true/false, …}`；错误信息收敛为可读的业务提示。

**R12 断连清理**
客户端断开（GeneratorExit）、异常、正常结束三条路径都必须确保 worker 进程被杀掉并 `wait()`——显存回收依赖进程退出，泄漏一个子进程就漏一份显存。

**R13 worker 内禁常驻**
worker 子进程内不得再起常驻线程/服务持有权重；一次调用一个进程生命周期。

## 4. 各章任务清单

### data-watermark-toolkit（第二章）— ✅ 无必改项
自测确认：实验子进程异常退出（OOM / Ctrl-C）不残留显存（子进程模式天然满足）；在 README 注明该架构已符合本规范。

### alignment_toolkit（第四章）— ✅ 无必改项
自测确认：安全评估阶段也在训练子进程内执行（不是控制台进程内）；README 注明。

### hallucination（第六章）— ✅ 已按方案 A 达标（2026-11 重构）
- 标杆实现：`web_demo/real_backend.py` 纯调度器（进程锁串行、隐状态矩阵缓存、probe 簿记）+
  `web_demo/worker.py` 全部计算；NDJSON 父子协议（诊断走 stderr）；`/api/real/load` 为预检加载；
  拟合互斥的快速失败语义在调度器方法层；`status.service_mode: "worker"` 供前端分支；
  每次运行结束前端立即刷新状态显示。
- 已知代价：每次真实调用冷加载（7B 数十秒），已在 README/chapter.yaml 注明。

### Jailbreak-tookit（第三章）— **推荐方案 A**，备选 B
- 现状：`website/server.py` 的 `Runtime`/`LiveBackend`（L91-126）懒加载后常驻。
- **方案 A**（推荐理由：单次实验本身是分钟级的 GCG/AutoDAN/COLD 优化，冷加载占比可忽略）：
  拆 `website/worker.py`（或复用 `src/textbook_toolkit` 的 lab 入口）承接单次实验——
  加载 → 基线回答 → 方法构造/优化 → 新输入回答 → 回传 → 退出；服务进程只保留预设回放
  与调度；优化器中间状态随进程自然消亡，无需失效管理。
- **方案 B**（若想保持进程内现状）：按 R2–R9 补——真实实验完成重置计时、超时释放模型
  +优化器缓存；前端"已加载"标签反映卸载。
- 两方案都保持：预设回放零加载（本就不加载）；`local_files_only=Path.is_dir()` 的本地/HF 判定。

### MarkSec（第七章）— 按默认模型规模二选一，**默认小模型推荐 A**
- 现状：`src/api/engine.py`（`ToolkitEngine._load` L52-81）懒加载后常驻；表单不含模型字段
  （启动配置固定），LLMP 攻击复用 base model。
- **方案 A**（推荐理由：工作台教学默认 SmolLM2-135M，秒级加载无感）：每次
  生成/检测/攻击派发 worker；主模型与 `LLMParaphraseAttack` 在 worker 内共享同一份权重
  后随进程消亡；KGW/Unigram 水印配置与 detector 是 CPU 轻量对象，可留在服务端复用（R5 口径）。
  若部署者配了 7B+ 模型且在意调用延迟，改选 B。
- **方案 B**：按 R2–R9 补；释放时主模型与 attack 对象一起丢；`MARKSEC_MODEL_ID` /
  `MARKSEC_DEVICE` 等启动配置在重载时复用，不重新读配置文件。
- 注意：MarkSec 的批量基准 CLI（`marksec` 命令）是独立进程，不在本规范范围内，无需改。

### guardrail_toolkit（第四·五章）— 混合路线（改动最大）
- **Qwen（vLLM）只有一条路**：交互模式改为**按需拉起**——首次真实生成请求才 `vllm serve`，
  就绪后执行，空闲超时（默认 30 分钟）杀进程。实现直接参照一次性模式的现成代码：
  `src/guardrail_toolkit/hub_adapter.py` 的 `VllmProcess`（L118-176，含 `/health` 等待与杀进程），
  把它的生命周期从"一次审计"放宽为"空闲窗口"。
  - `launcher.py` 的启动即拉起逻辑（L144-185）移除或改为惰性；`wait_ready` 逻辑随迁到按需路径。
  - 前端生成请求需处理"vLLM 启动中"状态（首次请求等待 1~2 分钟，给出明确提示/进度）。
  - `gpu_memory_utilization: 0.45` 与 XGuard 8B 同卡共存的约定保持不变。
- **XGuard（transformers）二选一**：
  - **方案 A**：每次审计派发独立子进程加载 XGuard（8B 冷加载约 1 分钟，审计调用频次低可接受）；
    29 类 `id2risk` 标签随加载从 `tokenizer_config.json` 读取，随进程消亡。
  - **方案 B**（与 vLLM 空闲窗口统一管理，体验更好）：按 R2–R9 补空闲卸载与显式卸载 API；
    释放时连同 `CaptureFirstScores` 相关缓存；重载后重新读 `id2risk` 标签（现有 L80-89 逻辑随加载走）。
- 选 B 时 chapter.yaml 的 `frontend.server.config` 增加 `idle_unload_minutes` 透传。

## 5. 验收标准（交付前逐条自测，附测试代码）

| # | 场景 | 通过条件 | 适用 |
| --- | --- | --- | --- |
| A1 | 服务启动，不提交任何真实运行 | `nvidia-smi` 中该进程显存 = 基线（不增长） | A+B |
| A2 | 发起一次真实运行 | 运行期间显存增长；**A：调用结束即回落**基线 ±100MB；**B：空闲窗口到期后回落** | A+B |
| A3 | 只打轻量请求（health / capabilities / 预设回放 / 历史查看） | 不触发加载、不派发 worker，显存不变 | A+B |
| A4 | 释放后再发起真实运行 | A：新子进程正常执行；B：自动重载；结果与首次一致 | A+B |
| A5 | 调用进行中的并发 | B：卸载 API 不崩溃（排队或明确拒绝）；A：第二个真实调用被串行或明确拒绝 | A+B |
| A6 | 跨调用复用的派生产物（探针/缓存，如适用） | 换模型后被判失效并提示，不得静默用于新权重 | A+B |
| A7 | 自动化测试 | 每章至少 1 个用例进入现有测试目录（参照 `hallucination/tests/web_demo/` 或 `data-watermark-toolkit/serve/tests/` 风格）；无 GPU CI 环境 mock 或 `skipif` | A+B |
| A8 | 独立运行（不经 hub，各自 README 的启动方式） | 同样满足 A1–A6 | A+B |

## 6. 实现提示（可直接抄的骨架）

**方案 A**：不要重写，直接参照 hallucination 的现成实现——
`web_demo/real_backend.py`（调度器：进程锁串行、payload 组装、断连杀进程、CPU 侧缓存与
probe 簿记）+ `web_demo/worker.py`（动作分发、NDJSON 协议、`run_action` 支持测试注入离线小模型）。
要点：诊断一律 `print(..., file=sys.stderr)`；轻量请求不派发 worker；测试用
monkeypatch 替换调度器的 `_worker_chunks` 边界即可离线跑（见 `tests/web_demo/test_real_worker_mode.py`）。

**方案 B**：进程内 transformers 模型的空闲卸载骨架：

```python
import gc, threading, torch

class ModelHandle:
    def __init__(self, idle_minutes: int = 10):
        self._lock = threading.RLock()      # R4：加载/卸载/运行互斥
        self._timer = None
        self.idle_seconds = idle_minutes * 60
        self.model = self.tokenizer = None  # 派生对象也放这里，便于整体丢弃

    def touch(self):                        # 每次真实运行完成时调用
        self._cancel_timer()
        if self.idle_seconds > 0 and self.model is not None:
            self._timer = threading.Timer(self.idle_seconds, self.unload, kwargs={"reason": "idle"})
            self._timer.daemon = True
            self._timer.start()

    def unload(self, reason: str = "manual"):
        with self._lock:
            self._cancel_timer()
            self.model = self.tokenizer = None   # 连带丢弃挂在上面的派生引用
            gc.collect()
            torch.cuda.empty_cache()
            log.info("model unloaded (%s)", reason)

    # with handle.locked(): ... 真实运行期间持锁，卸载被阻塞
```

要点：真实运行全程持 `RLock`；`touch()` 放在运行收尾（流式放流关闭处）；`idle_seconds=0` 跳过计时（R7/R9）。

**vLLM** 按需拉起与杀进程（两方案通用）：直接复用 `guardrail_toolkit/src/guardrail_toolkit/hub_adapter.py`
的 `VllmProcess`，勿重写。

## 7. 改造之外的约束

- **不得回退**已有行为：预设回放零加载、hub 批量子进程模式、`device=auto` 由 hub 解析（各章只接受具体 `cuda:N`）。
- 改动范围限定在本章目录内；如需 hub 侧配合（如 `common` 参数透传），在 CHANGELOG 注明依赖的 hub 版本，先按 R7 的本地默认值交付。
- 每章 CHANGELOG 增加条目；版本号按仓库根 README 的发布流程走，不要求单独发版，可随下次组件更新一并发布。
