'use strict';

renderLangToggle('language-switch');
// Preserve language when opening another toolkit page, including from an iframe.
for (const link of document.querySelectorAll('a[href]')) {
  const href = link.getAttribute('href');
  if (/^(guide|console(?:\.html)?|index\.html|demo(?:\.html)?)$/.test(href)) {
    const url = new URL(href, location.href);
    url.searchParams.set('lang', lang());
    link.href = url.href;
  }
}
