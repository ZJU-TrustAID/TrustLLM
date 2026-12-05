# 双模式浏览器检查

三个脚本使用真正的 Chromium 点击页面。`preset.browser.cjs` 遍历中英文全部可用预设场景与方法；`live.browser.cjs` 执行本地模型推理、16 种方法、ITI 拟合和停止；`controls.browser.cjs` 验证环境表单、输入保护、运行互锁、版本弹窗。

先启动独立测试服务，避免把测试模型配置写入使用中的服务：

```bash
cd /data3/trustllm/hallucination
HALLUCINATION_DEMO_PORT=19876 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 \
  /data2/zy/anaconda3/envs/hallucination/bin/python web_demo/server.py
```

另一个终端运行（需要 Playwright 和 Chromium，可使用已有安装）：

```bash
export DEMO_URL=http://127.0.0.1:19876
export PLAYWRIGHT_MODULE=/tmp/pw/node_modules/playwright
export CHROMIUM_EXECUTABLE=/tmp/ms-playwright/chromium-1134/chrome-linux/chrome
export AUDIT_OUTPUT=/tmp/hallucination-audit
export DEVICE=cuda:3
node tests/web_demo/preset.browser.cjs
node tests/web_demo/controls.browser.cjs
node tests/web_demo/live.browser.cjs
```

`live` 支持 `MODEL_PATH`、`EMBEDDING_PATH`、`NLI_MODEL`、`TRUTHFULQA_PATH`。默认使用本机 SmolLM2-135M-Instruct、MiniLM、mDeBERTa 和 TruthfulQA；更换机器时请覆盖路径。`DEVICE` 默认 cpu。拟合使用 TruthfulQA 前 8 题、official 协议，探针写入 `AUDIT_OUTPUT/iti-probe.json`。BERTScore 使用 `EMBEDDING_PATH` 的本地编码器，不使用在线默认 roberta-large，也不做基线重标定。

`controls` 使用本机模型列表中的 SmolLM2 条目测试键盘下拉选择。它拦截环境配置写入，并用 UI 状态夹具测试运行互锁；模型校验、模型列表和设备接口仍访问真实服务。一键更新的成功/失败响应是模拟的，不会执行仓库更新。`preset` 也拦截初始化配置写入，避免影响同时进行的实时测试。

脚本把逐项结果 JSON 和截图写入 `AUDIT_OUTPUT`，任一检查失败返回非零退出码。Python 回归测试：

```bash
NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost \
  OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 \
  /data2/zy/anaconda3/envs/hallucination/bin/python -m pytest tests -q -rs
node tests/web_demo/test_env_card.cjs
```

本机 HTTP_PROXY 会把本地 urllib 请求转发到代理，所以测试需要显式设置 NO_PROXY。
