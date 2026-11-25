/* chapterTitle / chapterBrief 的取值顺序（ENGLISH_VERSION.md §2.3）。
 * 在最小沙箱里加载 app.js 与兜底表，不需要浏览器。Run: node tests/chapter_text.cjs */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const dir = path.join(__dirname, '..', 'src', 'trustllm_hub', 'static');
let current = 'zh';
const sandbox = { console };
sandbox.window = sandbox;                       // 兜底表写到 window.UI_TEXT
const context = vm.createContext(sandbox);
// app.js 只在函数里用到浏览器接口；这里提供运行库的两个函数，语言由 current 决定
vm.runInContext(`
  var lang = () => currentLang;
  var t = (key) => (window.UI_TEXT && window.UI_TEXT[currentLang] && key in window.UI_TEXT[currentLang])
    ? window.UI_TEXT[currentLang][key] : key;
`, context);
// chapterTitle 引用的 Shell（章节目录）定义在 shell.js，页面里的加载顺序是 app.js → shell.js
for (const file of ['lang/chapters.en.js', 'app.js', 'shell.js']) {
  vm.runInContext(fs.readFileSync(path.join(dir, file), 'utf8'), context, { filename: file });
}
const run = (code) => vm.runInContext(code, context);
const setLang = (value) => { current = value; run(`currentLang = ${JSON.stringify(value)}`); };
const title = (item) => run(`chapterTitle(${JSON.stringify(item)})`);
const brief = (item) => run(`chapterBrief(${JSON.stringify(item)})`);

// 章节目录：marksec 没有覆盖层（languages 只有 zh），hallucination 自带英文覆盖层
const chapters = [
  { toolkit: 'marksec', languages: ['zh'], title: '文本水印', brief: '中文简介' },
  { toolkit: 'hallucination', languages: ['zh', 'en'], title: 'Hallucination Detection & Mitigation', brief: 'From the chapter overlay.' },
  { toolkit: 'plainkit', languages: ['zh'], title: '无兜底章节', brief: '' },
];
run(`Shell.chapters = ${JSON.stringify(chapters)}`);

// 中文：一律用清单里的基准文案，不查兜底表
setLang('zh');
assert.equal(title(chapters[0]), '文本水印');
assert.equal(brief(chapters[0]), '中文简介');

// 英文：章节自带覆盖层的，用章节自己的文字（即使兜底表里有别的写法也不覆盖）
setLang('en');
assert.equal(title(chapters[1]), 'Hallucination Detection & Mitigation');
assert.equal(brief(chapters[1]), 'From the chapter overlay.');
// 英文：没有覆盖层但兜底表里有 → 用兜底表的英文
assert.equal(title(chapters[0]), 'Text Watermarking');
assert.match(brief(chapters[0]), /^MarkSec text watermarking lab/);
// 英文：既没有覆盖层也不在兜底表里 → 显示基准文案，而不是键名
assert.equal(title(chapters[2]), '无兜底章节');
assert.equal(brief(chapters[2]), '');

// 运行详情页：会话状态只有 toolkit 与中文基准标题，按 toolkit 到章节目录里找当前语言的标题
assert.equal(title({ toolkit: 'marksec', title: '文本水印' }), 'Text Watermarking');
assert.equal(title({ toolkit: 'hallucination', title: '幻觉检测与缓解' }), 'Hallucination Detection & Mitigation');
// 章节目录没加载出来（会话页首次刷新）：仍能靠兜底表给出英文；兜底表没有时退回基准标题
run('Shell.chapters = []');
assert.equal(title({ toolkit: 'marksec', title: '文本水印' }), 'Text Watermarking');
assert.equal(title({ toolkit: 'plainkit', title: '无兜底章节' }), '无兜底章节');
assert.equal(title({ toolkit: 'plainkit' }), 'plainkit');

// 兜底表只列出没有覆盖层的章节：有了覆盖层的章节不应再留在表里
const fallback = JSON.parse(JSON.stringify(sandbox.UI_TEXT.en));
for (const toolkit of Object.keys(fallback).filter((key) => key.startsWith('chapter.')).map((key) => key.split('.')[1])) {
  assert.notEqual(toolkit, 'hallucination', 'hallucination 已有 chapter.en.yaml，不应再靠 hub 兜底');
}
console.log('✓ 章节文案：中文用基准文案；英文优先章节覆盖层，其次 hub 兜底表，最后基准文案');
console.log('chapter_text 测试全部通过');
