'use strict';
function localizedPage(path) {
  const url = new URL(path, location.href);
  url.searchParams.set('lang', lang());
  return url.href;
}
renderLangToggle('language-switch');
for (const link of document.querySelectorAll('a[href="docs"], a[href="./"]')) link.href = localizedPage(link.getAttribute('href'));
// Only static content is loaded here. Replay never invokes a model endpoint.
window.GuardrailContent = (async () => {
  async function read(name) {
    const response = await apiFetch(contentUrl(name));
    if (!response.ok) throw new Error(t('content.unavailable'));
    return response.json();
  }
  const index = await read('index.json');
  const [examples, presets] = await Promise.all([
    read('examples.json'),
    (index.missing || []).includes('presets.json') ? null : read('presets.json'),
  ]);
  if (presets) {
    const available = new Set(index.cases || []);
    presets.cases = presets.cases.filter(item => available.has(item.id));
  }
  for (const node of document.querySelectorAll('[data-request-example]')) {
    const example = examples.find(item => item.id === node.dataset.requestExample);
    node.textContent = example ? JSON.stringify(example.request, null, 2) : t('content.unavailable');
  }
  return {index, examples, presets: presets?.cases.length ? presets : null};
})().catch(() => {
  for (const node of document.querySelectorAll('[data-request-example]')) node.textContent = t('content.unavailable');
  return {index: {missing: ['presets.json']}, examples: [], presets: null};
});
