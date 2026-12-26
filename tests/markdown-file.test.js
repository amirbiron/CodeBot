/**
 * טסטים ל-webapp/static/js/utils/markdown-file.js — "האם זה Markdown", לפי השפה ולפי שם הקובץ.
 *
 * הרצה:  node tests/markdown-file.test.js
 * (הג'וב ``JS Tests (node)`` ב-CI מריץ כל ``tests/*.test.js`` לבד.)
 *
 * נבדקות שתי הפונקציות; שהקובץ נטען ב-``base.html`` לפני הצרכנים; ושאף אחד מהצרכנים לא כותב את הבדיקה שוב בעצמו —
 * עד 27.12.2026 שלושה מהם החזיקו עותק משלהם. מה שהעורך עושה עם התשובה (הכיוון שלו) נבדק בדפדפן, ב-
 * ``tests/test_edit_page_frame_browser.py``.
 */
import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const JS = path.join(ROOT, 'webapp', 'static', 'js');
const read = (...parts) => fs.readFileSync(path.join(...parts), 'utf8');

const sandbox = { window: {} };
vm.createContext(sandbox);
vm.runInContext(read(JS, 'utils', 'markdown-file.js'), sandbox);
const M = sandbox.window.MarkdownFile;

let passed = 0;
let failed = 0;
function check(name, condition, actual) {
  if (condition) { passed += 1; return; }
  failed += 1;
  console.error(`✗ ${name}${actual === undefined ? '' : `\n    ${JSON.stringify(actual)}`}`);
}

for (const value of ['markdown', 'md', 'Markdown', ' MD ']) check(`שפה: ${JSON.stringify(value)}`, M.isLanguage(value));
for (const value of ['python', 'text', 'mdx', 'markdown2', '', null, undefined]) {
  check(`לא שפה: ${JSON.stringify(value)}`, M.isLanguage(value) === false);
}
for (const value of ['notes.md', 'README.MD', 'docs/מדריך.markdown', 'a.py.md', '.md', ' notes.md ']) {
  check(`שם: ${JSON.stringify(value)}`, M.isFileName(value));
}
for (const value of ['notes.mdx', 'md', 'notes.md.txt', 'markdown', 'x.', '', null, undefined]) {
  check(`לא שם: ${JSON.stringify(value)}`, M.isFileName(value) === false);
}

// ---------- חיווט ----------

const base = read(ROOT, 'webapp', 'templates', 'base.html');
const tag = base.indexOf(`<script src="{{ url_for('static', filename='js/utils/markdown-file.js') }}?v={{ static_version }}"></script>`);
check('base.html טוען את הקובץ עם ?v=, בלי defer', tag > 0);
check('לפני block extra_js, שבו יושבים הצרכנים', tag > 0 && tag < base.indexOf('{% block extra_js %}'));

// כל תבנית שטוענת צרכן יורשת מ-``base.html``, ולכן מקבלת את הקובץ. ה-partial של התצוגה החיה נכלל גם בעמוד קישור השיתוף
// (``export/styled_document.html``), שאינו יורש ממנו: שם רק מרנדרים, ואין ``#livePreviewRoot``, שהוא מי ששואל את השאלה.
const TEMPLATES = path.join(ROOT, 'webapp', 'templates');
const templates = fs.readdirSync(TEMPLATES, { recursive: true }).filter((name) => name.endsWith('.html'));
const extendsBase = (name) => {
  const parent = /\{%\s*extends\s+"([^"]+)"/.exec(read(TEMPLATES, name));
  return !!parent && (parent[1] === 'base.html' || extendsBase(parent[1]));
};
const hosts = templates.filter((name) => {
  const src = read(TEMPLATES, name);
  return /js\/(file-form-manager|markdown-toolbar|live-preview)\.js/.test(src.replace(/\{#[\s\S]*?#\}/g, ''))
    || /id="livePreviewRoot"/.test(src);
}).filter((name) => name !== '_live_preview_scripts.html');
check('הסריקה מצאה את עמודי העורך', ['edit_file.html', 'upload.html', 'markdown_editor.html'].every((n) => hosts.includes(n)), hosts);
check('כולם יורשים מ-base.html', hosts.every(extendsBase), hosts.filter((n) => !extendsBase(n)));

// בדיקה שכתובה ביד: סיומת בביטוי רגולרי, או השוואה של ערך ל-'md'. שורה שמגדירה מפה (``md: 'markdown'``) אינה כזו.
const OWN_CHECK = /\\\.\(md\|markdown\)|===\s*'md'/;
const CONSUMERS = ['file-form-manager.js', 'live-preview.js', 'markdown-toolbar.js', 'editor-manager.js'];
for (const name of CONSUMERS) {
  const src = read(JS, name);
  check(`${name} שואל את MarkdownFile`, src.includes('window.MarkdownFile'));
  const own = src.split('\n').filter((line) => OWN_CHECK.test(line) && !/^\s*(\/\/|\*)/.test(line));
  check(`${name} לא כותב את הבדיקה בעצמו`, own.length === 0, own);
}
// בקרה: הסורק מזהה את שלוש הצורות שישבו בצרכנים עד 27.12.2026
for (const old of ["    return v === 'markdown' || v === 'md';", '    return /\\.(md|markdown)$/i.test(n);',
  "    return ext === 'md' || ext === 'markdown';"]) {
  check(`הסורק מזהה: ${old.trim()}`, OWN_CHECK.test(old));
}

console.log(`${passed} עברו, ${failed} נכשלו`);
if (failed) process.exit(1);
