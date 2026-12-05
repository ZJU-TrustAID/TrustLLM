// 零依赖的 CDP 浏览器驱动（Node ≥ 22：自带 WebSocket / fetch），供 hub 的浏览器测试使用。
//   CHROMIUM_PATH  浏览器可执行文件（不设时在 ~/.cache/ms-playwright 下找）
// 用法：const browser = await launch(); const page = await browser.connect(); ... ; page.close(); browser.proc.kill();
import { spawn } from "node:child_process";
import { existsSync, globSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import assert from "node:assert/strict";

// 顶层文档异常的判定基准：异常栈帧不在这个地址下、或来自 /proxy/（章节 iframe）的不算 hub 的错
const base = process.env.HUB_TEST_URL || "http://127.0.0.1:8680";

const A = "alignment", B = "datamark";

function findChromium() {
  if (process.env.CHROMIUM_PATH) return process.env.CHROMIUM_PATH;
  const cache = join(process.env.HOME || "", ".cache", "ms-playwright");
  const candidates = [
    ...globSync(join(cache, "chromium_headless_shell-*", "*", "headless_shell")),
    ...globSync(join(cache, "chromium_headless_shell-*", "*", "chrome-headless-shell")),
    ...globSync(join(cache, "chromium-*", "*", "chrome")),
  ];
  const found = candidates.find((p) => existsSync(p));
  if (!found) throw new Error("找不到 Chromium：请设置 CHROMIUM_PATH");
  return found;
}

async function launch() {
  const port = 9400 + Math.floor(Math.random() * 500);
  const proc = spawn(findChromium(), [
    "--headless=new", "--no-sandbox", "--disable-gpu", "--no-first-run",
    `--remote-debugging-port=${port}`, `--user-data-dir=${mkdtempSync(join(tmpdir(), "hubtest-"))}`,
    "--window-size=1440,900", "about:blank",
  ], { stdio: "ignore" });
  let version;
  for (let i = 0; i < 100 && !version; i += 1) {
    await new Promise((r) => setTimeout(r, 100));
    try { version = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json(); } catch (err) { /* 还没起来 */ }
  }
  if (!version) { proc.kill(); throw new Error("Chromium 没有启动"); }
  return {
    proc,
    async connect() {
      const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
      const page = targets.find((t) => t.type === "page");
      const ws = new WebSocket(page.webSocketDebuggerUrl);
      await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
      const pending = new Map();
      const events = [];
      let seq = 0;
      let dialogAccept = true;   // 在 onmessage 闭包里读，必须先声明
      ws.onmessage = ({ data }) => {
        const msg = JSON.parse(data);
        if (msg.id) {
          const entry = pending.get(msg.id);
          pending.delete(msg.id);
          if (msg.error) entry.reject(new Error(msg.error.message)); else entry.resolve(msg.result);
        } else if (msg.method === "Page.javascriptDialogOpening") {
          // confirm() 会阻塞页面脚本，必须在事件到达时立刻应答，不能等到下一次轮询
          send("Page.handleJavaScriptDialog", { accept: dialogAccept }).catch(() => {});
        } else events.push(msg);
      };
      const send = (method, params = {}) => new Promise((resolve, reject) => {
        const id = ++seq;
        pending.set(id, { resolve, reject });
        ws.send(JSON.stringify({ id, method, params }));
      });
      const pageErrors = [];
      const flush = () => {
        for (const msg of events.splice(0)) {
          if (msg.method === "Runtime.exceptionThrown" && msg.params.exceptionDetails) {
            const d = msg.params.exceptionDetails;
            // 只记录顶层文档的未捕获异常；章节 iframe 自己的报错由各章负责
            if (!d.stackTrace || d.stackTrace.callFrames.every((f) => String(f.url || "").startsWith(base + "/") && !String(f.url).includes("/proxy/"))) {
              pageErrors.push((d.exception && d.exception.description) || d.text);
            }
          }
        }
      };
      const evaluate = async (expression) => {
        const result = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
        if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
        return result.result.value;
      };
      const waitFor = async (expression, label, timeout = 60000) => {
        const started = Date.now();
        let last = "";
        for (;;) {
          flush();
          let value;
          // 布尔化：CDP 按值返回 DOM 节点时拿不到有意义的结果，表达式只要"真"即可
          try { value = await evaluate(`!!(${expression})`); last = String(value); } catch (err) { value = undefined; last = "异常: " + err.message; }
          if (value) return value;
          if (Date.now() - started > timeout) throw new Error(`等待超时：${label}（最后一次结果：${last}；表达式：${expression}）`);
          await new Promise((r) => setTimeout(r, 200));
        }
      };
      return {
        send, evaluate, waitFor, pageErrors,
        setDialogAccept(value) { dialogAccept = value; },
        async goto(url) {
          await send("Page.navigate", { url });
          await waitFor("document.readyState === 'complete'", `load ${url}`);
        },
        close() { ws.close(); },
      };
    },
  };
}

export { launch };
