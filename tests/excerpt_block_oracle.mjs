/**
 * האורקל של ``tests/test_search_excerpt_block_oracle.py``: הגבולות של הבלוקים כמו ש-markdown-it של הדפדפן קורא אותם.
 *
 * קורא מ-stdin רשימת מסמכים ב-JSON, ומדפיס לכל מסמך את הבלוקים שיש להם ``map`` — רמה וטווח שורות — כמו ש-
 * ``MarkdownLiveRenderer`` (``webapp/static/js/live-preview.js``, הווריאנט ``default`` של כרטיסי החיפוש) מפרסר אותו:
 * markdown-it 14.1.0 עם אותן אפשרויות, ``md-math-plugin.js`` (נטען כמו בדפדפן, כ-script קלאסי), ``markdown-it-footnote``,
 * ``markdown-it-admonition`` עם ``containerTypes`` בלי ``details``, ``markdown-it-container`` עם ה-``validate`` של כל סוג,
 * ``markdown-it-toc-done-right``, ``markdown-it-anchor``, ``markdown-it-task-lists`` ו-``markdown-it-emoji``. התוספים
 * המקומיים האחרים (``md-mark``, ``md-linkify``, ``md-link-target``, ``md-auto-dir``) אינם נוגעים בכללי הבלוק, והטסט
 * בודק את זה בכל הרצה. הסוגים של הקופסאות נקראים מ-``live-preview.js`` עצמו, ולא מועתקים לכאן.
 *
 * הרצה: ``node tests/excerpt_block_oracle.mjs < docs.json`` (לא ``*.test.js``: הוא כלי של טסט בפייתון, ולא טסט בעצמו).
 */
import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';
import MarkdownIt from 'markdown-it';
import markdownItFootnote from 'markdown-it-footnote';
import markdownItContainer from 'markdown-it-container';
import markdownItTocDoneRight from 'markdown-it-toc-done-right';
import markdownItAnchor from 'markdown-it-anchor';
import { full as markdownItEmoji } from 'markdown-it-emoji';
import markdownItTaskLists from 'markdown-it-task-lists';
import { createRequire } from 'module';

const require = createRequire(import.meta.url);
const markdownItAdmonition = require('markdown-it-admonition');
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function loadBrowserScript(rel, name) {
  const window = {};
  vm.runInNewContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), { window, console });
  return window[name];
}

const livePreview = fs.readFileSync(path.join(ROOT, 'webapp/static/js/live-preview.js'), 'utf8');
const typesBlock = livePreview.match(/const containerTypes = \[([\s\S]*?)\];/);
const containerTypes = [...typesBlock[1].matchAll(/'([a-z]+)'/g)].map((m) => m[1]);

const md = new MarkdownIt({ breaks: true, linkify: true, typographer: true, html: false });
md.use(loadBrowserScript('webapp/static/js/md-math-plugin.js', 'MdMathPlugin'), { katex: null });
md.use(markdownItEmoji);
md.use(markdownItTaskLists, { label: true, enabled: true });
md.use(markdownItAnchor, { permalink: true, permalinkSymbol: '¶' });
md.use(markdownItFootnote);
md.use(markdownItAdmonition, { types: containerTypes.filter((t) => t !== 'details') });
md.use(markdownItContainer, 'details', { validate: (params) => /^details\b/i.test((params || '').trim()) });
containerTypes.filter((t) => t !== 'details').forEach((type) => {
  const rx = new RegExp(`^${type}\\b\\s*(.*)$`, 'i');
  md.use(markdownItContainer, type, { validate: (params) => rx.test((params || '').trim()) });
});
md.use(markdownItTocDoneRight);

// הבלוקים של הערות השוליים — הטוקנים שלהן וכל מה שבתוכם — אינם בהשוואה: markdown-it מעביר אותם לסוף המסמך
// (``footnote_tail``), והטסט מסביר למה הם לא משנים את הקטע.
function outsideFootnotes(tokens) {
  const kept = [];
  let depth = 0;
  for (const t of tokens) {
    if (t.type.startsWith('footnote') && t.nesting === 1) depth += 1;
    if (depth === 0 && !t.type.startsWith('footnote')) kept.push(t);
    if (t.type.startsWith('footnote') && t.nesting === -1) depth -= 1;
  }
  return kept;
}

const docs = JSON.parse(fs.readFileSync(0, 'utf8'));
const out = docs.map((doc) => outsideFootnotes(md.parse(doc, {}))
  .filter((t) => t.map && t.nesting >= 0 && t.block && t.type !== 'inline')
  .filter((t) => t.type !== 'admonition_title_open' && t.type !== 'tocOpen')
  .map((t) => [t.level, t.map[0], t.map[1]]));
process.stdout.write(JSON.stringify(out));
