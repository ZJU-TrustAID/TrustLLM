/* env-card.js —— 「模型与运行环境」内置卡片（各章通用模板）。
 * 规范与验收标准见仓库根 ENV_CARD.md；参考接入 = hallucination web_demo。
 *
 * 继承 = 复制（无覆盖/同公共模型勾选框）：
 *   嵌入 hub（同源 iframe）时初始化把 hub.common.v1 的公共参数一次性填入输入框；
 *   变更后写 hub.env.{toolkit}.v1 并 postMessage {type:"trustllm-hub-env"} 回传，
 *   hub 用它做服务启动与一键 YAML。standalone 时持久化到 envcard.{toolkit}.v1。
 * 本文件自包含（样式随 JS 注入，ec- 前缀），只依赖 DOM/fetch/localStorage 最小子集。
 * 文案走 lang.js 的词典（lang/shared.js 提供 envcard.* 的中英文，见 ENGLISH_VERSION.md §3.3）：
 * 页面需先加载 lang.js；未加载时原样显示键名。接口请求经 lang.js 的 apiFetch 携带当前语言。 */
"use strict";

(function () {
  var state = null;      // {env:{device,dtype,seed}, roles:{role:{entry}}, collapsed}
  var cfg = null;        // init 配置
  var embedded = false;  // 是否处于 hub 同源 iframe 中
  var needs = {};        // role -> bool：工作台当前方法是否需要该角色
  // 脚本一执行就记下地址里有没有 reset=1：hub 在 iframe load 后会把它从地址栏去掉，异步初始化时再读就晚了
  var RESET_AT_LOAD = typeof location !== "undefined" && /[?&]reset=1(?:&|$)/.test(location.search || "");
  var els = {};          // DOM 引用

  var HUB_COMMON_KEY = "hub.common.v1";
  var DTYPES = ["auto", "bfloat16", "float16", "float32"];
  var SOURCE_LABEL_KEYS = { local_path: "envcard.source.local_path", hf: "envcard.source.hf", api: "envcard.source.api" };

  var STYLE = [
    // 视觉对齐所在页面的面板卡片（rd-panel / rd-panel-title / tab-no 同款）
    ".ec-card{flex-shrink:0;margin:14px 0;border:1px solid var(--line,#d8dfd9);border-radius:8px;background:#fdfdfa;padding:14px 16px;font-size:13px}",
    ".ec-head{width:100%;display:flex;align-items:center;text-align:left;background:none;border:none;cursor:pointer;padding:0;margin:0}",
    ".ec-no{margin-right:7px;font-family:'SFMono-Regular',ui-monospace,SFMono-Regular,monospace;font-size:12px;color:#97a39b}",
    ".ec-title{font-weight:650;font-size:14px;color:var(--deep-2,#18312c);margin:0 auto 0 0}",
    /* 箭头：与页面「运行日志」框（.rd-runlog-chevron）同款——13px 细线 chevron，标题占满余量使其始终贴最右 */
    ".ec-arrow{flex:none;width:13px;height:13px;fill:none;stroke:var(--muted,#65736e);stroke-width:1.8;transition:transform 0.15s}",
    ".ec-card.open .ec-arrow{transform:rotate(180deg)}",
    ".ec-body{padding:14px 0 0;max-height:min(60vh,560px);overflow-y:auto}",
    ".ec-heading{font-family:var(--mono,ui-monospace,monospace);font-size:11px;letter-spacing:1.2px;color:var(--muted,#65736e);margin:0 0 8px}",
    ".ec-row{display:flex;gap:12px;flex-wrap:wrap}",
    ".ec-row .ec-field{flex:1;min-width:140px}",
    ".ec-field{display:flex;flex-direction:column;gap:4px;font-size:12.5px;color:var(--muted,#65736e);margin:0 0 8px}",
    ".ec-field input,.ec-field select{border:1px solid var(--line,#d8dfd9);border-radius:8px;padding:6px 9px;background:#fff;color:var(--ink,#17211f);font-size:13px}",
    ".ec-radio{display:flex;gap:14px;flex-wrap:wrap;margin:0 0 8px;font-size:12.5px}",
    ".ec-radio label{display:flex;align-items:center;gap:5px;color:var(--ink,#17211f)}",
    ".ec-role{border:1px solid var(--line,#d8dfd9);border-radius:8px;padding:10px 12px;margin-bottom:10px;background:#fff}",
    ".ec-role-title{font-size:13px;font-weight:650;color:var(--ink,#17211f);margin-bottom:8px}",
    ".ec-role-title .ec-opt{color:var(--muted,#65736e);font-weight:400}",
    ".ec-locked{margin:6px 0 0;color:var(--muted,#65736e);font-size:12px}",
    ".ec-hint{margin:0 0 8px;color:var(--muted,#65736e);font-size:12px;word-break:break-all}",
    ".ec-actions{display:flex;justify-content:flex-end;align-items:center;gap:8px;margin-top:4px}",
    ".ec-btn{border:1px solid var(--line,#d8dfd9);background:#fff;color:var(--ink,#17211f);border-radius:8px;padding:6px 14px;font-size:13px;cursor:pointer}",
    ".ec-btn:hover:not(:disabled){border-color:var(--green,#245b43)}",
    ".ec-btn.ec-primary{background:var(--green,#245b43);border-color:var(--green,#245b43);color:#fff;font-weight:650}",
    ".ec-btn.ec-primary:hover:not(:disabled){background:var(--green-hover,#1c4835)}",
    ".ec-btn:disabled{opacity:0.5;cursor:not-allowed}",
    ".ec-checks{margin:8px 0 0;padding-left:18px;font-size:12px;color:var(--muted,#65736e);list-style:none}",
    ".ec-checks .ec-bad{color:var(--red,#d85f56)}",
    ".ec-checks .ec-ok{color:var(--green,#245b43)}",
    ".ec-toast{position:fixed;right:18px;bottom:18px;z-index:99;background:var(--deep,#10201d);color:#fff;padding:9px 14px;border-radius:8px;font-size:13px;box-shadow:0 10px 30px rgba(0,0,0,0.25)}",
    ".ec-toast.ec-err{background:var(--red,#d85f56)}",
    // 本地模型下拉（视觉与交互同 hub 总览的 combobox）
    ".ec-combo{position:relative}",
    ".ec-combo input{width:100%;box-sizing:border-box;padding-right:30px}",
    ".ec-combo-arrow{position:absolute;right:11px;top:50%;transform:translateY(-50%);font-size:11px;color:var(--muted,#65736e);cursor:pointer;user-select:none}",
    ".ec-combo-panel{position:fixed;z-index:80;max-height:264px;overflow-y:auto;background:#fff;border:1px solid var(--line,#d8dfd9);border-radius:8px;box-shadow:0 20px 55px rgba(20,42,36,0.11)}",
    ".ec-combo-item{padding:8px 14px;cursor:pointer}",
    ".ec-combo-item + .ec-combo-item{border-top:1px solid var(--line,#d8dfd9)}",
    ".ec-combo-item .t{display:block;font-size:13px;color:var(--ink,#17211f)}",
    ".ec-combo-item .s{display:block;font-family:var(--mono,ui-monospace,monospace);font-size:11.5px;color:var(--muted,#65736e);word-break:break-all}",
    ".ec-combo-item:hover,.ec-combo-item.ec-active{background:var(--green-soft,#e7f0e3)}",
    ".ec-combo-empty{padding:10px 14px;font-size:12.5px;color:var(--muted,#65736e)}",
  ].join("\n");

  /* ---------- 小工具 ---------- */

  /* 文案：lang.js 未加载时原样返回键名（不影响卡片功能）。 */
  function tr(key, params) {
    if (typeof t !== "function") return key;
    if (params && typeof tf === "function") return tf(key, params);
    return t(key);
  }

  /* 请求：有 lang.js 时带上当前语言（服务端据此返回本地化的角色标题与校验项名）。 */
  function request(url, options) {
    return typeof apiFetch === "function" ? apiFetch(url, options) : fetch(url, options);
  }

  function checkName(check) {
    // 服务端 / 浏览器端校验项都带稳定 id；文案由词典渲染，旧服务端返回的 name 原样显示。
    if (!check) return "";
    if (check.id) {
      const key = "envcard.check." + check.id;
      const label = tr(key);
      if (label !== key) return label;
    }
    return check.name || check.id || "";
  }

  function h(tag, attrs) {
    var node = document.createElement(tag);
    var i;
    for (var key in attrs || {}) {
      var value = attrs[key];
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key === "style" && value && typeof value === "object") { for (var s in value) node.style[s] = value[s]; }
      else if (key === "list") node.setAttribute("list", value);
      else if (key.slice(0, 2) === "on" && typeof value === "function") node.addEventListener(key.slice(2), value);
      else node[key] = value;
    }
    for (i = 2; i < arguments.length; i++) {
      if (arguments[i] !== null && arguments[i] !== undefined) node.appendChild(arguments[i]);
    }
    return node;
  }

  function readJSON(key) {
    try {
      var raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : null;
    } catch (err) { return null; }
  }

  function writeJSON(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (err) { /* 隐私模式等：忽略 */ }
  }

  function toast(message, isError) {
    var node = h("div", { class: "ec-toast" + (isError ? " ec-err" : ""), text: message });
    document.body.appendChild(node);
    setTimeout(function () { node.remove(); }, 2600);
  }

  /* ---------- 条目（entry）构造 ---------- */

  function normalizeEntry(entry) {
    var e = entry && typeof entry === "object" ? entry : {};
    var out = { source: e.source || "local_path" };
    if (out.source === "hf") out.repo = e.repo || "";
    else if (out.source === "api") out.api = Object.assign({ base_url: "", api_key_env: "OPENAI_API_KEY", model: "" }, e.api || {});
    else { out.source = "local_path"; out.path = e.path || ""; }
    return out;
  }

  function entryFromCommon(common) {
    // 与 hub CommonStore.entry(common) 同构：{source, path|repo|api}
    return normalizeEntry(common && common.model);
  }

  function defaultEntry(spec) {
    return normalizeEntry(spec.default);
  }

  function entryUsable(entry) {
    if (!entry || !entry.source) return false;
    if (entry.source === "local_path") return !!(entry.path || "").trim();
    if (entry.source === "hf") return !!(entry.repo || "").trim();
    if (entry.source === "api") return !!((entry.api && entry.api.model) || "").trim();
    return false;
  }

  function sourcesFor(spec) {
    var accepts = (spec.accepts || ["local_path", "hf"]).filter(function (s) {
      return !cfg.sources || cfg.sources.indexOf(s) >= 0;
    });
    return accepts.length ? accepts : ["local_path"];
  }

  /* ---------- 状态构建（复制语义见 ENV_CARD.md §1） ---------- */

  function storeKey() { return "envcard." + cfg.toolkit + ".v1"; }
  function hubEnvKey() { return "hub.env." + cfg.toolkit + ".v1"; }

  /* ---------- 何时重新复制 hub 公共参数（ENV_CARD.md §1） ----------
     首次打开：复制 hub 的设备/精度/seed + 主模型。
     之后的加载（刷新、从别的章切回来）：沿用本章上次保存的值——在本卡片里改过的不会被 hub 覆盖。
     只在两种情况下重新复制：
       - hub「重置」：地址带 ?reset=1，清掉本章保存的全部值（含辅助模型），再复制；
       - 本章服务重新启动：服务 /api/health 的 started_at 与上次保存的不同，只重新复制
         设备/精度/seed + 主模型（辅助模型与 hub 无关，保留）。 */
  function isReset() {
    return RESET_AT_LOAD;
  }

  function serverInstance() {
    // 服务本次启动的标识；旧服务没有该字段时为 null（视为「不知道」，不触发重新复制）
    var lookup = fetchFirstJson(["api/health"], function (d) {
      return !!d && (typeof d.started_at === "number" || typeof d.started_at === "string");
    }).then(function (d) { return d ? String(d.started_at) : null; });
    return new Promise(function (resolve) { lookup.then(resolve, function () { resolve(null); }); });
  }

  function buildState(saved, recopy) {
    saved = recopy === "reset" ? {} : (saved || {});
    var hubCommon = embedded ? readJSON(HUB_COMMON_KEY) : null;
    // hubCopy：本次的设备/精度/seed 与主模型取自 hub 公共参数（首次打开、重置、服务重启）
    var hubCopy = !!hubCommon && (recopy === "reset" || recopy === "restart" || !saved.roles);
    var st = {
      env: Object.assign({ device: "auto", dtype: "auto", seed: 0 }, hubCopy ? {
        device: hubCommon.device || "auto",
        dtype: hubCommon.dtype || "auto",
        seed: hubCommon.seed !== undefined && hubCommon.seed !== null ? hubCommon.seed : 0,
      } : (saved.env || {})),
      roles: {},
      collapsed: !!saved.collapsed,
    };
    cfg.roles.forEach(function (spec) {
      var persisted = saved.roles && saved.roles[spec.role] && saved.roles[spec.role].entry;
      var entry;
      if (spec.role === "default") {
        var fromHub = hubCommon ? entryFromCommon(hubCommon) : null;
        // 优先级：本次要复制 → hub 的（填写完整时）→ 本章上次的 → 角色默认值；
        // 否则 → 本章上次的 → 角色默认值。hub 没填模型时不会出现空条目。
        entry = (hubCopy && entryUsable(fromHub)) ? fromHub
          : (entryUsable(persisted) ? persisted : defaultEntry(spec));
      } else {
        entry = persisted || defaultEntry(spec);
      }
      entry = normalizeEntry(entry);
      if (sourcesFor(spec).indexOf(entry.source) < 0) entry = defaultEntry(spec);
      st.roles[spec.role] = { entry: entry };
    });
    return st;
  }

  /* 必选角色始终上报；可选角色仅在填写完整时上报（缺失时章节侧回退默认）。 */
  function collectModels() {
    var models = {};
    cfg.roles.forEach(function (spec) {
      var entry = state.roles[spec.role].entry;
      if (!spec.required && !entryUsable(entry)) return;
      models[spec.role] = entry;
    });
    return models;
  }

  function snapshot() {
    return { env: Object.assign({}, state.env), models: collectModels() };
  }

  /* 变更后：standalone 持久化 envcard 键；嵌入态另写 hub.env 键并 postMessage 回传；
     同时防抖触发 onChange 自动同步本章后端（折叠等纯 UI 操作不触发同步）。 */
  function persist(skipSync) {
    writeJSON(storeKey(), storedState());
    if (embedded) {
      writeJSON(hubEnvKey(), { env: Object.assign({}, state.env), roles: state.roles });
      try {
        window.parent.postMessage({ type: "trustllm-hub-env", common: Object.assign({}, state.env), models: collectModels() }, "*");
      } catch (err) { /* 父页面不可达时仅本地生效 */ }
    }
    if (!skipSync) scheduleSync();
  }

  /* 持久化的全部内容（含服务启动标识）：复制语义的判断依据 */
  function storedState() {
    return { env: state.env, roles: state.roles, collapsed: state.collapsed, server: state.server || null };
  }

  /* ---------- 渲染 ---------- */

  function injectStyle() {
    if (document.getElementById("ec-style")) return;
    var style = h("style", { id: "ec-style" });
    style.textContent = STYLE;
    (document.head || document.documentElement).appendChild(style);
  }

  function isLocked(role) { return needs[role] === false; }

  function fillDeviceOptions(select) {
    select.appendChild(h("option", { value: "auto", text: tr("envcard.device.auto") }));
    select.appendChild(h("option", { value: "cpu", text: "cpu" }));
    var gpus = cfg._gpus || [];
    if (gpus.length) {
      gpus.forEach(function (gpu) {
        var free = (gpu.memory_free_mb / 1024).toFixed(1);
        var total = (gpu.memory_total_mb / 1024).toFixed(0);
        select.appendChild(h("option", { value: "cuda:" + gpu.index,
          text: tr("envcard.gpu", { index: gpu.index, name: gpu.name, free: free, total: total }) }));
      });
    } else {
      for (var i = 0; i < 8; i++) select.appendChild(h("option", { value: "cuda:" + i, text: "cuda:" + i }));
    }
  }

  function renderEnvFields(container) {
    container.innerHTML = "";
    var device = h("select", { onchange: function (e) { state.env.device = e.target.value; persist(); } });
    fillDeviceOptions(device);
    device.value = state.env.device;
    if (device.selectedIndex < 0) { device.value = "auto"; state.env.device = "auto"; }

    var dtype = h("select", { onchange: function (e) { state.env.dtype = e.target.value; persist(); } });
    DTYPES.forEach(function (value) { dtype.appendChild(h("option", { value: value, text: value })); });
    dtype.value = state.env.dtype;
    if (dtype.selectedIndex < 0) { dtype.value = "auto"; state.env.dtype = "auto"; }

    var seed = h("input", { type: "number", min: "0", step: "1", value: String(state.env.seed),
      onchange: function (e) { state.env.seed = parseInt(e.target.value || "0", 10); persist(); } });

    container.appendChild(h("label", { class: "ec-field" }, h("span", { text: tr("envcard.field.device") }), device));
    container.appendChild(h("label", { class: "ec-field" }, h("span", { text: tr("envcard.field.dtype") }), dtype));
    container.appendChild(h("label", { class: "ec-field" }, h("span", { text: tr("envcard.field.seed") }), seed));
  }

  function bindEntryInput(input, assign) {
    input.addEventListener("change", function (e) {
      assign(e.target.value);
      persist();
    });
    return input;
  }

  /* 本地模型 combobox（交互同 hub 总览 attachLocalModelSelect）：
     面板挂 body 定位避免被滚动容器裁剪；mousedown 接管点击使输入框不失焦；
     名称 + 路径两行候选，按输入过滤，↑↓/Enter/Escape 可用。 */
  function attachCombo(input, arrow) {
    var models = cfg._models || [];
    if (!models.length) return;
    var panel = h("div", { class: "ec-combo-panel" });
    var items = [];
    var active = -1;

    function close() {
      if (panel.parentNode) panel.parentNode.removeChild(panel);
      items = [];
      active = -1;
      document.removeEventListener("pointerdown", onOutside, true);
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", close);
    }
    function isOpen() { return !!panel.parentNode; }
    function onScroll(event) {
      // 面板自身的滚动不算；页面滚动时面板挂在 body 上会错位，照旧关闭
      if (panel.contains(event.target)) return;
      close();
    }
    function onOutside(event) {
      if (!panel.contains(event.target) && event.target !== input && event.target !== arrow) close();
    }
    function pick(model) {
      close();
      input.value = model.path;
      input.dispatchEvent(new Event("change", { bubbles: true }));
    }
    function open() {
      if (isOpen()) close();
      document.body.appendChild(panel);
      var query = String(input.value || "").trim().toLowerCase();
      var matched = models.filter(function (m) {
        return !query || (m.name + " " + m.path).toLowerCase().indexOf(query) >= 0;
      });
      panel.innerHTML = "";
      items = [];
      if (!matched.length) {
        panel.appendChild(h("div", { class: "ec-combo-empty", text: tr("envcard.combo.empty") }));
      }
      matched.forEach(function (model) {
        var item = h("div", { class: "ec-combo-item" },
          h("span", { class: "t", text: model.name }),
          h("span", { class: "s", text: model.path }));
        item._model = model;
        item.addEventListener("mousedown", function (event) {
          event.preventDefault();
          pick(model);
        });
        panel.appendChild(item);
        items.push(item);
      });
      // 与输入框同宽；下方空间不足且上方充裕时改为向上弹
      var rect = input.getBoundingClientRect();
      panel.style.left = rect.left + "px";
      panel.style.width = rect.width + "px";
      if (window.innerHeight - rect.bottom < 210 && rect.top > 250) {
        panel.style.bottom = window.innerHeight - rect.top + 6 + "px";
        panel.style.top = "";
      } else {
        panel.style.bottom = "";
        panel.style.top = rect.bottom + 6 + "px";
      }
      active = -1;
      document.addEventListener("pointerdown", onOutside, true);
      window.addEventListener("scroll", onScroll, true);
      window.addEventListener("resize", close);
    }
    function move(delta) {
      if (!items.length) return;
      active = (active + delta + items.length) % items.length;
      items.forEach(function (node, i) { node.className = "ec-combo-item" + (i === active ? " ec-active" : ""); });
      if (items[active].scrollIntoView) items[active].scrollIntoView({ block: "nearest" });
    }
    input.addEventListener("focus", function () { open(); });
    input.addEventListener("mousedown", function () { if (!isOpen()) open(); });
    input.addEventListener("input", function () { if (isOpen()) open(); });
    arrow.addEventListener("mousedown", function (event) {
      event.preventDefault();
      if (isOpen()) close(); else open();
    });
    input.addEventListener("keydown", function (event) {
      if (!isOpen()) return;
      if (event.key === "ArrowDown") { event.preventDefault(); move(1); }
      else if (event.key === "ArrowUp") { event.preventDefault(); move(-1); }
      else if (event.key === "Enter") { event.preventDefault(); if (items[active] && items[active]._model) pick(items[active]._model); }
      else if (event.key === "Escape") close();
    });
  }

  function renderRoleFields(spec, container) {
    container.innerHTML = "";
    var entry = state.roles[spec.role].entry;
    var locked = isLocked(spec.role);
    if (entry.source === "local_path") {
      var pathInput = h("input", { type: "text", value: entry.path || "", placeholder: tr("envcard.field.path_placeholder"), disabled: locked });
      bindEntryInput(pathInput, function (v) { entry.path = v; });
      var field = pathInput;
      if (cfg._models && cfg._models.length && !locked) {
        // hub 总览同款 combobox：名称 + 路径两行、按输入过滤、键盘可导航
        var wrap = h("div", { class: "ec-combo" });
        var arrow = h("span", { class: "ec-combo-arrow", title: tr("envcard.combo.show"), text: "▾" });
        wrap.appendChild(pathInput);
        wrap.appendChild(arrow);
        attachCombo(pathInput, arrow);
        field = wrap;
      }
      container.appendChild(h("label", { class: "ec-field" },
        h("span", { text: tr("envcard.field.path") }), field));
    } else if (entry.source === "hf") {
      var repoInput = bindEntryInput(h("input", { type: "text", value: entry.repo || "", placeholder: "org/model-name", disabled: locked }),
        function (v) { entry.repo = v; showSnapshotHint(spec, v); });
      container.appendChild(h("label", { class: "ec-field" },
        h("span", { text: tr("envcard.field.repo") }), repoInput));
      showSnapshotHint(spec, entry.repo);
    } else {
      var row = h("div", { class: "ec-row" });
      [
        ["envcard.field.base_url", "base_url", "https://api.openai.com/v1"],
        ["envcard.field.api_key_env", "api_key_env", "OPENAI_API_KEY"],
        ["envcard.field.model", "model", "gpt-4o-mini"],
      ].forEach(function (item) {
        var input = h("input", { type: "text", value: (entry.api[item[2]] || ""), placeholder: item[2] === "base_url" ? item[1] : item[2], disabled: locked });
        row.appendChild(h("label", { class: "ec-field" }, h("span", { text: tr(item[0]) }),
          bindEntryInput(input, function (v) { entry.api[item[2]] = v; })));
      });
      container.appendChild(row);
    }
  }

  function renderRoleBlock(spec) {
    var entry = state.roles[spec.role].entry;
    var locked = isLocked(spec.role);
    var block = h("div", { class: "ec-role" });

    var title = h("div", { class: "ec-role-title" }, document.createTextNode(spec.title || spec.role));
    if (!spec.required) title.appendChild(h("span", { class: "ec-opt", text: tr("envcard.optional") }));
    block.appendChild(title);

    var radio = h("div", { class: "ec-radio" });
    sourcesFor(spec).forEach(function (source) {
      var input = h("input", { type: "radio", name: "ec-source-" + cfg.toolkit + "-" + spec.role, value: source, disabled: locked });
      input.checked = entry.source === source;
      input.addEventListener("change", function () {
        state.roles[spec.role].entry = normalizeEntry({ source: source });
        persist();
        renderRoleFields(spec, els.roleFields[spec.role]);
      });
      var labelKey = SOURCE_LABEL_KEYS[source];
      radio.appendChild(h("label", null, input, document.createTextNode(labelKey ? tr(labelKey) : source)));
    });
    block.appendChild(radio);

    /* 模型来源说明（repo-root MODEL_SNAPSHOT.md §3.4）；hf 且 models/ 下已有完整快照时，showSnapshotHint 换成本地路径 */
    var hint = h("p", { class: "ec-hint", text: tr("envcard.hint.models") });
    els.roleHints = els.roleHints || {};
    els.roleHints[spec.role] = hint;
    block.appendChild(hint);

    var fields = h("div", { class: "ec-role-fields" });
    block.appendChild(fields);
    els.roleFields[spec.role] = fields;
    renderRoleFields(spec, fields);

    var note = h("p", { class: "ec-locked", text: tr("envcard.locked") });
    note.hidden = !locked;
    block.appendChild(note);
    return block;
  }

  /* R9：工作台方法联动——不需要的角色锁定输入（值保留）。同页直接调用。 */
  function setModelNeeds(next) {
    needs = next && typeof next === "object" ? next : {};
    els.rolesWrap.innerHTML = "";
    cfg.roles.forEach(function (spec) {
      var block = renderRoleBlock(spec);
      els.roleBlocks[spec.role] = block;
      els.rolesWrap.appendChild(block);
    });
  }

  /* ---------- 校验（R6）与应用（R5） ---------- */

  function clientValidate(entry) {
    var checks = [];
    if (entry.source === "local_path") {
      checks.push({ id: "path_not_empty", ok: !!(entry.path || "").trim(), detail: "" });
    } else if (entry.source === "hf") {
      var okRepo = /^[^\s/]+\/[^\s/]+$/.test((entry.repo || "").trim());
      checks.push({ id: "repo_format", ok: okRepo, detail: entry.repo || "" });
    } else {
      checks.push({ id: "base_url_present", ok: !!((entry.api && entry.api.base_url) || "").trim(), detail: "" });
      checks.push({ id: "api_key_env_present", ok: !!((entry.api && entry.api.api_key_env) || "").trim(), detail: "" });
      checks.push({ id: "model_present", ok: !!((entry.api && entry.api.model) || "").trim(), detail: "" });
    }
    return { ok: checks.every(function (c) { return c.ok; }), checks: checks };
  }

  function validate() {
    els.validateResult.textContent = "";
    var pending = cfg.roles.map(function (spec) {
      var entry = state.roles[spec.role].entry;
      if (!cfg.validateUrl) return Promise.resolve({ spec: spec, report: clientValidate(entry) });
      return request(cfg.validateUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role: spec.role, entry: entry }),
      }).then(function (res) {
        return res.json().catch(function () { return {}; }).then(function (data) {
          if (!res.ok) throw new Error(data.error || "HTTP " + res.status);
          return { spec: spec, report: data };
        });
      }).catch(function (err) { return { spec: spec, error: err }; });
    });
    return Promise.all(pending).then(function (results) {
      var list = h("ul", { class: "ec-checks" });
      var allOk = true;
      results.forEach(function (result) {
        if (result.error) {
          allOk = false;
          list.appendChild(h("li", { class: "ec-bad", text: (result.spec.title || result.spec.role) + " — " + result.error.message }));
          return;
        }
        if (!result.report.ok) allOk = false;
        (result.report.checks || []).forEach(function (check) {
          list.appendChild(h("li", { class: check.ok ? "ec-ok" : "ec-bad" },
            document.createTextNode((result.spec.title || result.spec.role) + " · " + checkName(check) + (check.detail ? " — " + check.detail : ""))));
        });
      });
      els.validateResult.appendChild(h("p", { class: allOk ? "ec-ok" : "ec-bad", text: allOk ? tr("envcard.validate.ok") : tr("envcard.validate.bad") }));
      els.validateResult.appendChild(list);
      /* 结果列表在卡片底部：自动滚到底，让校验结果进入可视区 */
      if (els.body && typeof els.body.scrollTo === "function") {
        els.body.scrollTo({ top: els.body.scrollHeight, behavior: "smooth" });
      }
      return allOk;
    });
  }

  /* 配置变更自动同步本章后端（无应用按钮）：onChange 由各章 init 提供，
     250ms 防抖合并连续修改；失败以 toast 提示，不影响本地持久化。 */
  var syncTimer = null;

  function scheduleSync() {
    if (!cfg.onChange) return;
    if (syncTimer) clearTimeout(syncTimer);
    var snap = snapshot();
    syncTimer = setTimeout(function () {
      syncTimer = null;
      Promise.resolve().then(function () { return cfg.onChange(snap); }).catch(function (err) {
        toast(tr("envcard.sync.failed", { message: err && err.message ? err.message : err }), true);
      });
    }, 250);
  }

  /* ---------- 远端数据 ---------- */

  function fetchRoles(url) {
    if (!url) return Promise.resolve(null);
    return request(url).then(function (res) {
      return res.ok ? res.json() : null;
    }).then(function (data) {
      return data && Array.isArray(data.roles) && data.roles.length ? data.roles : null;
    }).catch(function () { return null; });
  }

  function fetchFirstJson(paths, validateData) {
    // 依次尝试（本章接口在前，hub 同源接口在后，/proxy/ 下 ../.. 命中 hub）；全失败返回 null。
    var index = 0;
    function attempt() {
      if (index >= paths.length) return Promise.resolve(null);
      var path = paths[index++];
      return request(path).then(function (res) {
        return res.ok ? res.json() : null;
      }).then(function (data) {
        return validateData(data) ? data : attempt();
      }).catch(function () { return attempt(); });
    }
    return attempt();
  }

  /* hf 条目 → 仓库 ID 在 models/ 下是否已有完整快照（api/models/resolve：本章接口在前、hub 同源接口在后；
     只查目录、不下载）。有则提示换成本地路径，说明运行时不会重复下载；接口不可用或尚未下载时保持通用说明。 */
  var hintSeq = {};
  function showSnapshotHint(spec, repo) {
    var hint = els.roleHints && els.roleHints[spec.role];
    if (!hint) return;
    var value = String(repo || "").trim();
    var seq = hintSeq[spec.role] = (hintSeq[spec.role] || 0) + 1;
    hint.textContent = tr("envcard.hint.models");
    if (!/^[^\s/]+\/[^\s/]+$/.test(value)) return;
    var query = "api/models/resolve?repo=" + encodeURIComponent(value);
    fetchFirstJson([query, "../../" + query], function (d) { return !!d && typeof d.local === "boolean"; })
      .then(function (status) {
        if (seq !== hintSeq[spec.role] || !status || !status.local) return; // 只采纳最近一次查询
        hint.textContent = tr("envcard.hint.local", { path: status.path });
      });
  }

  /* ---------- 渲染入口 ---------- */

  function render() {
    var mount = typeof cfg.mount === "string" ? document.getElementById(cfg.mount) : cfg.mount;
    if (!mount) throw new Error(tr("envcard.error.mount"));
    mount.innerHTML = "";
    els.roleBlocks = {};
    els.roleFields = {};
    els.roleHints = {};

    var arrow = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    arrow.setAttribute("class", "ec-arrow");
    arrow.setAttribute("viewBox", "0 0 20 20");
    arrow.setAttribute("aria-hidden", "true");
    var arrowPath = document.createElementNS("http://www.w3.org/2000/svg", "path");
    arrowPath.setAttribute("d", "m5 7 5 5 5-5");
    arrow.appendChild(arrowPath);

    var head = h("button", { class: "ec-head", type: "button", onclick: function () { toggle(); } },
      cfg.step ? h("span", { class: "ec-no", text: cfg.step }) : null,
      h("span", { class: "ec-title", text: cfg.cardTitle }),
      arrow);

    var envSection = h("div", { class: "ec-section" });
    els.envRow = h("div", { class: "ec-row" });
    renderEnvFields(els.envRow);
    envSection.appendChild(els.envRow);

    var modelSection = h("div", { class: "ec-section" });
    modelSection.appendChild(h("p", { class: "ec-heading", text: tr("envcard.models.heading") }));
    els.rolesWrap = h("div", { class: "ec-roles" });
    cfg.roles.forEach(function (spec) {
      var block = renderRoleBlock(spec);
      els.roleBlocks[spec.role] = block;
      els.rolesWrap.appendChild(block);
    });
    modelSection.appendChild(els.rolesWrap);

    var actions = h("div", { class: "ec-actions" });
    actions.appendChild(h("button", { class: "ec-btn ec-primary", type: "button", text: tr("envcard.validate"),
      title: tr("envcard.validate.title"),
      onclick: function (e) { validate(); if (e.target && e.target.blur) e.target.blur(); } }));
    modelSection.appendChild(actions);
    els.validateResult = h("div", { class: "ec-validate-result" });
    modelSection.appendChild(els.validateResult);

    var body = h("div", { class: "ec-body" });
    body.appendChild(envSection);
    body.appendChild(modelSection);

    els.card = h("section", { class: "ec-card" }, head, body);
    mount.appendChild(els.card);
    els.body = body;
    els.body.hidden = !!state.collapsed;
    els.card.classList[state.collapsed ? "remove" : "add"]("open");
  }

  function toggle() {
    if (!els.card) return;
    state.collapsed = !state.collapsed;
    els.body.hidden = state.collapsed;
    els.card.classList[state.collapsed ? "remove" : "add"]("open");
    persist(true);
  }

  window.EnvCard = {
    init: function (options) {
      cfg = Object.assign({ toolkit: "", mount: null, step: "", cardTitle: tr("envcard.card.title"), roles: [], rolesUrl: "api/env-card", sources: null, validateUrl: "", onChange: null }, options);
      if (!cfg.toolkit || !cfg.mount) throw new Error(tr("envcard.error.config"));
      try {
        var style = h("style", { id: "ec-style" });
        style.textContent = STYLE;
        (document.head || document.documentElement).appendChild(style);
      } catch (err) { /* 样式注入失败不影响功能 */ }
      return Promise.all([fetchRoles(cfg.rolesUrl), serverInstance()]).then(function (loaded) {
        var remote = loaded[0];
        var serverId = loaded[1];
        if (remote) cfg.roles = remote;
        if (!cfg.roles.length) throw new Error(tr("envcard.error.roles"));
        cfg.roles = cfg.roles.map(function (spec) {
          return {
            role: spec.role,
            title: spec.title || spec.role,
            accepts: spec.accepts || ["local_path", "hf"],
            required: spec.required !== false,
            default: spec.default || null,
          };
        });
        embedded = window.parent !== window && !!readJSON(HUB_COMMON_KEY);
        var saved = readJSON(storeKey()) || {};
        var recopy = isReset() ? "reset"
          : (embedded && saved.roles && saved.server && serverId && String(saved.server) !== String(serverId) ? "restart" : null);
        state = buildState(saved, recopy);
        state.server = serverId;
        render();
        persist();
        // 本地模型下拉与 GPU 列表：来自本章 / hub 接口；失败时保持静态兜底，无需重渲染
        return Promise.all([
          fetchFirstJson(["api/models/local", "../../api/models/local"], function (d) { return Array.isArray(d) && d.length > 0; }),
          fetchFirstJson(["../../api/devices"], function (d) { return d && Array.isArray(d.gpus) && d.gpus.length > 0; }),
        ]).then(function (results) {
          var models = results[0] || [];
          var devices = results[1] && results[1].gpus ? results[1].gpus : [];
          if (devices.length) {
            cfg._gpus = devices;
            renderEnvFields(els.envRow);
          }
          if (models.length) {
            // 检测到本地模型：重建角色字段，本地路径输入框带 combobox
            cfg._models = models;
            cfg.roles.forEach(function (spec) { renderRoleFields(spec, els.roleFields[spec.role]); });
          }
        });
      });
    },
    setModelNeeds: setModelNeeds,
    validate: function () { return validate(); },
    state: function () { return snapshot(); },
    /* 供参数面板里的模型来源控件复用同款本地模型下拉（样式同为全局 ec-* 类名） */
    attachCombo: function (input, arrow) { attachCombo(input, arrow); },
    localModels: function () { return (cfg._models || []).slice(); },
  };
})();
