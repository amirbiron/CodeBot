/**
 * טסטים ל-webapp/static/js/utils/safe-highlight.js — צבעים ומחלקת שפה רק בשפה שכתובה בבלוק, ובלי ניחוש.
 *
 * הרצה:  node tests/safe-highlight.test.js
 * (הג'וב ``JS Tests (node)`` ב-CI מריץ כל ``tests/*.test.js`` לבד.)
 *
 * **הספריות אמיתיות:** highlight.js ו-markdown-it מ-``node_modules`` שבגיט, באותה גרסה שהבאנדל נבנה ממנה ומאותה כניסה
 * (``highlight.js/lib/common``, כמו ב-``md-preview-entry.js``). ``highlightAuto`` עטוף, וקריאה שלנו אליו נספרת. ניחוש מתוך
 * ``highlightElement`` לא עובר בעטיפה (הוא קורא לפונקציה הפנימית), ולכן נבדק לפי מה שנשאר על הבלוק: מחלקת שפה או צבעים.
 * האלמנט הוא דמה: אין בריפו DOM לבדיקות Node, ו-``highlightElement`` צריך ממנו רק את מה שכתוב ב-``makeCode``. העמוד
 * האמיתי — ``test_a_block_without_a_language_is_plain_text`` ב-``tests/test_markdown_editor_browser.py``, שאינו רץ ב-CI.
 */
import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';
import hljs from 'highlight.js/lib/common';
import MarkdownIt from 'markdown-it';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.join(__dirname, '..', 'webapp', 'static', 'js', 'utils', 'safe-highlight.js');

let guesses = 0;
const guess = hljs.highlightAuto;
hljs.highlightAuto = function (...args) { guesses += 1; return guess.apply(this, args); };

const sandbox = { window: { hljs }, console };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(SRC, 'utf8'), sandbox);
const { SafeHighlight } = sandbox.window;

let passed = 0;
let failed = 0;
function check(name, fn) {
  guesses = 0;
  try { fn(); passed += 1; } catch (e) { failed += 1; console.error(`✗ ${name}\n    ${e && e.message}`); }
}
function eq(actual, expected, what) {
  const [a, b] = [JSON.stringify(actual), JSON.stringify(expected)];
  if (a !== b) throw new Error(`${what || ''} — ציפיתי ל-${b}, קיבלתי ${a}`);
}

/** ``<pre><code class="…">`` בצורה ש-``highlightElement`` ו-``highlightBlock`` משתמשים בה. */
function makeCode(text, className = '') {
  const classes = new Set(className.split(/\s+/).filter(Boolean));
  return {
    parentNode: { className: '' },
    children: [],
    dataset: {},
    textContent: text,
    innerHTML: null, // ``null`` — אף אחד לא כתב לתוכו
    get className() { return [...classes].join(' '); },
    classList: { add: (...names) => names.forEach((n) => classes.add(n)), remove: (n) => classes.delete(n) },
  };
}
/** מה שנשאר על הבלוק: המחלקות, והאם נכנסו לתוכו צבעים. */
function highlighted(text, className) {
  const code = makeCode(text, className);
  SafeHighlight.highlightBlock(code);
  return { classes: code.className.split(' ').sort(), coloured: /class="hljs-/.test(code.innerHTML || ''), done: code.dataset.highlighted };
}

/** הטקסט מהפתק: בלי תג הוא סומן כ-``cpp``, וכל מה שאחרי ``//`` נצבע כהערה. */
const HEBREW = 'זה הקישור לעורך שלנו:\nhttps://codekeeper.dev/markdown-editor\nיש לו גם class חדש, תגידו לי מה דעתכם\n';
const DASHES = '- שורה ראשונה\n- שורה שנייה\n+ שורה שלישית\n';
const PYTHON = 'def greet(name):\n    return "hi"\n';

check('בקרה: highlight.js עצמו מנחש שפה לטקסט הזה, וצובע אותו', () => {
  const result = hljs.highlightAuto(HEBREW);
  eq(result.language, 'cpp', 'השפה שנבחרה');
  eq(/hljs-comment/.test(result.value), true, 'הכתובת כהערה');
});

check('בלוק בלי תג: בלי מחלקת שפה, בלי צבעים ובלי ניחוש — ועם hljs, שנותנת את הריפוד והגלילה', () => {
  for (const text of [HEBREW, DASHES, PYTHON, '']) {
    eq(highlighted(text), { classes: ['hljs'], coloured: false, done: 'yes' }, JSON.stringify(text.slice(0, 20)));
  }
  eq(guesses, 0, 'קריאות ל-highlightAuto');
});

check('תג שהספרייה לא מכירה: כמו בלי תג, והתג שנכתב נשאר', () => {
  // ``.env``, ``{python}`` ותג בעברית מתחילים בתו שהביטוי של highlight.js לא קורא, ולכן ``highlightElement`` עצמו היה מנחש
  for (const tag of ['env', 'mermaid', '.env', '{python}', 'הסבר']) {
    eq(highlighted(HEBREW, `language-${tag}`), { classes: ['hljs', `language-${tag}`].sort(), coloured: false, done: 'yes' }, tag);
  }
  eq(guesses, 0, 'קריאות ל-highlightAuto');
});

check('שפה מוכרת נצבעת כמו קודם, גם diff וגם שם עם תוספת', () => {
  for (const [tag, text] of [['python', PYTHON], ['diff', DASHES], ['python,ignore', PYTHON], ['c++', 'int main() { return 0; }\n']]) {
    const got = highlighted(text, `language-${tag}`);
    eq([got.coloured, got.done, got.classes.includes('hljs')], [true, 'yes', true], tag);
  }
  eq(guesses, 0, 'קריאות ל-highlightAuto');
});

check('בלוק שכבר טופל לא מטופל שוב', () => {
  const code = makeCode(PYTHON, 'language-python');
  code.dataset.highlighted = 'yes';
  SafeHighlight.highlightBlock(code);
  eq([code.innerHTML, code.className], [null, 'language-python']);
});

check('ב-markdown-it: רק שפה מוכרת נצבעת, וכל טקסט אחר יוצא מבורח', () => {
  const md = new MarkdownIt({ highlight: (str, lang) => SafeHighlight.markdownItHighlight(str, lang) });
  const block = (tag, text) => md.render(`\`\`\`${tag}\n${text}\`\`\`\n`);
  for (const tag of ['', 'env', '.env', 'הסבר']) eq(/hljs-/.test(block(tag, HEBREW)), false, JSON.stringify(tag));
  eq(block('', '<b>x</b>\n'), '<pre><code>&lt;b&gt;x&lt;/b&gt;\n</code></pre>\n', 'HTML נשאר טקסט');
  eq(/class="hljs-keyword"/.test(block('python', PYTHON)), true, 'python');
  eq(/class="hljs-(?:addition|deletion)"/.test(block('diff', DASHES)), true, 'diff');
  eq(guesses, 0, 'קריאות ל-highlightAuto');
});

console.log(`\n${passed} עברו, ${failed} נכשלו`);
process.exit(failed ? 1 : 0);
