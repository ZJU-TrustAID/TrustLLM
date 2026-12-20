"use strict";

function installSteps() {
  return lang() === "en"
    ? ["Fetch source", "Check environment", "Create Conda env", "Install packages", "Verify packages", "Start service"]
    : ["获取源码", "检查环境", "创建 Conda 环境", "安装依赖", "验证依赖", "启动服务"];
}

function renderInstall(st, p, retry) {
  const tr = (zh, en) => lang() === "en" ? en : zh;
  const clock = n => Math.floor(n / 60) + ":" + String(n % 60).padStart(2, "0");
  const steps = installSteps();
  let box = st.slot.querySelector(".install");
  if (!box) {
    const url = "/api/chapters/" + st.toolkit + "/server/install-log";
    const log = el("pre");
    const follow = el("input", { type: "checkbox", checked: "" });
    const scroll = () => { if (follow.checked) log.scrollTop = log.scrollHeight; };
    follow.onchange = scroll;
    const copy = async () => {
      try {
        const response = await fetch(url);
        if (!response.ok) throw Error();
        await navigator.clipboard.writeText(await response.text());
        toast(tr("已复制本次日志", "Log copied"));
      } catch { toast(tr("无法复制，请下载日志", "Copy failed. Download the log instead."), true); }
    };
    box = el("section", { class: "install" },
      el("header", {}, el("strong", {"aria-live": "polite"}), el("time")),
      el("ol", {}, ...steps.map(name => el("li", {}, name, el("small")))),
      el("div", {class:"install-detail"}), el("progress", {max:100}),
      el("small", {class:"install-cache"}), el("p"), el("div", {class:"install-error"}),
      el("div", {class:"install-actions install-retry"},
        el("button", {class:"btn primary", onclick:retry}, tr("重试", "Retry")),
        el("span", {}, tr("若重试失败，可将上面的报错提供给AI工具排查环境问题",
          "If retrying fails, share the error above with an AI tool to troubleshoot your environment."))),
      el("details", {ontoggle:scroll},
        el("summary", {}, tr("查看最近日志", "Recent output")),
        el("div", {class:"install-actions"},
          el("label", {}, follow, tr(" 自动滚动", " Follow")),
          el("button", {class:"btn small", onclick:copy}, tr("复制完整日志", "Copy full log")),
          el("a", {class:"btn small", href:url, download:st.toolkit+".log"}, tr("下载日志", "Download"))),
        log));
    st.slot.replaceChildren(box);
  }
  const get = selector => box.querySelector(selector);
  const failed = !!p.error;
  box.classList.toggle("failed", failed);
  get("strong").textContent = p.step + " / 6　" + steps[p.step-1] + (failed ? tr("失败", " failed") : "");
  get("time").textContent = tr("已用时 ", "Elapsed ") + clock(p.elapsed);
  box.querySelectorAll("li").forEach((li, i) => {
    const done = i+1 < p.step, active = i+1 === p.step;
    li.className = done ? "done" : active ? "current" : "";
    li.lastChild.textContent = p.reused.includes(i+1) ? tr("已复用","Reused") :
      done ? tr("✓ 完成","✓ Done") : !active ? tr("等待","Pending") :
      failed ? tr("失败","Failed") : tr("进行中","Running");
  });
  const labels = {
    waiting: tr("等待其他章节下载", "Waiting for another chapter"),
    reused: tr("复用已校验的安装包", "Reusing verified wheel"),
    downloading: tr("正在下载", "Downloading"),
    downloaded: tr("已下载并校验", "Downloaded and verified"),
    direct: tr("转由 pip 直接下载", "Downloading directly with pip"),
  };
  const detail = p.detail.replace(/^\[(\w+)\]/, (all, key) => labels[key] || all);
  get(".install-detail").textContent = detail + (p.percent != null && p.step !== 1 ? " · "+p.percent+"%" : "");
  const cache = get(".install-cache");
  cache.hidden = !p.reused_bytes;
  cache.textContent = cache.hidden ? "" : tr("累计复用安装包 ", "Reused packages: ") +
    (p.reused_bytes / 1e6).toFixed(1) + " MB";
  const bar = get("progress");
  bar.hidden = failed || p.percent == null;
  bar.value = p.percent || 0;
  bar.setAttribute("aria-label", detail);
  const msg = get("p");
  msg.className = p.idle >= 120 || failed ? "attention" : "";
  const hint = p.step === 1 ? tr("请检查 GitHub 网络和仓库权限。", "Check GitHub access and permissions.") :
    p.step === 6 ? tr("请检查服务端口和模型配置。", "Check the port and model configuration.") :
    tr("请检查 Conda、软件源和磁盘空间。", "Check Conda, package mirrors and free space.");
  const activity = p.idle >= 300 ? hint : p.idle >= 120 ? tr("较长时间无输出，可展开日志检查。","No recent output. Check the log.") :
    p.idle >= 30 ? tr("正在等待新输出。","Waiting for output.") : "";
  msg.textContent = failed ? hint : tr("上次活动距今 ", "Last activity ") + clock(p.idle) +
    "　" + activity + tr("可切换章节或关闭页面，请保持 Hub 运行。","You can leave this page. Keep Hub running.");
  get(".install-error").textContent = p.error;
  get(".install-retry").hidden = !failed;
  const log = get("pre");
  if (get("input").checked || !log.childNodes.length) {
    log.replaceChildren(...p.lines.map(line => el("span", {class:/error|failed|fatal|失败/i.test(line) ? "danger" : ""}, line+"\n")));
    log.scrollTop = log.scrollHeight;
  }
}
