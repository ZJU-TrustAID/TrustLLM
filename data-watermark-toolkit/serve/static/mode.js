/* The two panels remain mounted. Switching mode never submits or stops a job. */
(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  let mode = 'demo';
  let reachable = false;
  let running = false;
  let checking = false;

  function describe() {
    byId('mode-description').textContent = mode === 'demo'
      ? '浏览已保存的水印实验；切换到实时模型后，才会提交新的训练与检测。'
      : !reachable ? '实时服务暂不可达；仍可浏览预设回放，已有表单会保留。'
        : running ? '已有真实实验在运行；切换模式不会停止任务。'
          : '提交后才会加载模型并启动真实训练；模型与参数继承 Hub 配置。';
  }
  function setMode(next) {
    mode = next;
    byId('preset-app').hidden = next !== 'demo';
    byId('live-app').hidden = next !== 'live';
    for (const item of ['demo', 'live']) {
      byId('mode-' + item).classList.toggle('active', item === next);
      byId('mode-' + item).setAttribute('aria-pressed', String(item === next));
    }
    describe();
    document.dispatchEvent(new CustomEvent('datamark-mode-change', { detail: { mode: next } }));
  }
  async function checkStatus() {
    if (checking) return;
    checking = true;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 4000);
    try {
      const response = await fetch('api/real/status', { cache: 'no-store', signal: controller.signal });
      if (!response.ok) throw new Error('Unavailable');
      const status = await response.json();
      reachable = status.status === 'ok';
      running = Boolean(status.job_running);
      byId('live-mode-status').textContent = !reachable ? '服务离线'
        : running ? '实验运行中' : status.model ? '服务就绪 · 按需加载' : '未配置模型';
    } catch {
      reachable = false;
      running = false;
      byId('live-mode-status').textContent = '服务离线';
    } finally {
      clearTimeout(timeout);
      checking = false;
      describe();
    }
  }
  byId('mode-demo').addEventListener('click', () => setMode('demo'));
  byId('mode-live').addEventListener('click', () => setMode('live'));
  setMode('demo');
  checkStatus();
  setInterval(checkStatus, 5000);
})();
