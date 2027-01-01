/**
 * טסטים לכיוון של בלוק קוד בעורך הציבורי — ``codeBlockLtrLines`` ב-``webapp/static/js/utils/rtl-code.js``.
 *
 * הרצה:  node tests/rtl-code-editor-blocks.test.js
 * (הג'וב ``JS Tests (node)`` ב-CI מריץ כל ``tests/*.test.js`` לבד.)
 *
 * **הבלוקים מגיעים מהמנתח של העורך** (``@codemirror/lang-markdown`` מ-``node_modules``, אותה גרסה שהחבילה נבנית ממנה),
 * וחתוכים כמו ב-``buildCodeBlockDirection``: מתחילת הצומת ועד סופו. התשובה מושווית לתצוגה החיה — markdown-it, ואותן
 * החלטות של ``applyRtlIfHebrew`` ושל ``wrapInnerFences`` — גם על אלפי מסמכים אקראיים.
 *
 * **ומה לא נבדק כאן:** שהשורה באמת מצוירת בצד הזה, ושהכלל נטען לפני העורך. זה ב-``tests/test_markdown_editor_browser.py``,
 * שאינו רץ ב-CI.
 */
import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';
import MarkdownIt from 'markdown-it';
import { markdown } from '@codemirror/lang-markdown';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.join(__dirname, '..', 'webapp', 'static', 'js', 'utils', 'rtl-code.js');
const sandbox = { window: {} };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(SRC, 'utf8'), sandbox);
const R = sandbox.window.RtlCode;

let passed = 0;
let failed = 0;
function check(name, fn) {
  try { fn(); passed += 1; } catch (e) { failed += 1; console.error(`✗ ${name}\n    ${e && e.message}`); }
}
function eq(actual, expected, what) {
  const [a, b] = [JSON.stringify(actual), JSON.stringify(expected)];
  if (a !== b) throw new Error(`${what || ''} — ציפיתי ל-${b}, קיבלתי ${a}`);
}

const parser = markdown().language.parser;
const lineOf = (text, pos) => text.slice(0, pos).split('\n').length - 1;

/** כמו ``fenceLineCount`` ב-``codemirror.bundle.entry.mjs``, שאי אפשר לייבא ל-Node: הקובץ קורא את ``window``. */
function fenceLineCount(node) {
  return node.name === 'FencedCode' ? node.node.getChildren('CodeMark').length : 0;
}

/** הצד של כל שורה בבלוקי הקוד של המסמך, כמו שהעורך מחליט: ``{מספר שורה: 'ltr' | 'rtl'}``. */
function editorSides(text) {
  const sides = {};
  parser.parse(text).iterate({
    enter(node) {
      if (node.name !== 'FencedCode' && node.name !== 'CodeBlock') return undefined;
      const [first, last] = [lineOf(text, node.from), lineOf(text, node.to)];
      for (let n = first; n <= last; n += 1) sides[n] = 'rtl';
      R.codeBlockLtrLines(text.slice(node.from, node.to), fenceLineCount(node))
        .forEach(({ from, to }) => { for (let n = first + from; n < first + to; n += 1) sides[n] = 'ltr'; });
      return false;
    },
  });
  return sides;
}
/** אותו דבר כרשימה, למסמך שכולו בלוק אחד. */
const sidesOf = (...lines) => Object.values(editorSides(lines.join('\n')));
const all = (side, n) => Array(n).fill(side);

const md = new MarkdownIt({ html: false });
/** הצד של אותן שורות בתצוגה החיה. שורות הגדר לא מוצגות שם, והן מקבלות את הצד של הבלוק. */
function previewSides(text) {
  const sides = {};
  const lettersless = new Set();
  md.parse(text, {}).forEach((token) => {
    if (token.type !== 'fence' && token.type !== 'code_block') return;
    const [first, end] = token.map;
    const fenced = token.type === 'fence';
    const lang = fenced ? token.info.trim().split(/\s+/)[0] : '';
    const content = token.content.replace(/\n$/, '');
    const hebrew = !R.hasExplicitLanguageName(lang) && R.isHebrewMajority(token.content);
    for (let n = first; n < end; n += 1) sides[n] = hebrew ? 'rtl' : 'ltr';
    if (fenced && !R.hasExplicitLanguageName(lang) && !/[A-Za-z\u0590-\u05FF]/.test(content)) {
      for (let n = first; n < end; n += 1) lettersless.add(n);
    }
    if (!hebrew) return;
    const start = first + (fenced ? 1 : 0);
    R.innerFences(content).filter((p) => p.ltr)
      .forEach((p) => { for (let n = start + p.from; n < start + p.to; n += 1) sides[n] = 'ltr'; });
  });
  return { sides, lettersless };
}

// ---------- הטבלה ----------

check('בלי תג, או עם שם שאינו קוד, והתוכן עברי — ימין, כולל שורות הגדר', () => {
  const content = ['זה הקישור לעורך שלנו:', 'https://codekeeper.dev/markdown-editor', 'יש לו גם class חדש, תגידו לי מה דעתכם'];
  for (const tag of ['', ...R.plainLanguageNames]) eq(sidesOf(`\`\`\`${tag}`, ...content, '```'), all('rtl', 5), tag);
});

check('דוגמת קוד בתוך בלוק עברי של ארבעה — רק היא משמאל, עם שתי שורות הגדר שלה', () => {
  eq(sidesOf('````', 'כך מריצים את הסקריפט הזה:', '```python', 'print("hi")', '```', 'וזה הכול, בהצלחה', '````'),
    ['rtl', 'rtl', 'ltr', 'ltr', 'ltr', 'rtl', 'rtl']);
});

check('תג של שפת קוד — שמאל, גם כשהתוכן עברי וגם כשהבלוק ריק', () => {
  eq(sidesOf('```python', '# הערה ארוכה בעברית על מה שקורה כאן', '```'), all('ltr', 3));
  eq(sidesOf('```python', '```'), all('ltr', 2));
  eq(sidesOf('```python'), all('ltr', 1), 'רק נפתח');
});

check('גדר מוזחת בתוך בלוק קוד לא סוגרת אותו', () => {
  eq(sidesOf('```python', 'def f():', '    """', '    ```', '    דוגמה', '    ```', '    """', '```'), all('ltr', 8));
});

check('בלי תג והתוכן באנגלית — שמאל', () => {
  eq(sidesOf('```', 'npm install', '```'), all('ltr', 3));
});

check('בלי תג ועדיין בלי אף אות — ימין, וכך עד האות הראשונה', () => {
  eq(sidesOf('```'), ['rtl'], 'רק נפתח');
  eq(sidesOf('```', '```'), all('rtl', 2), 'ריק');
  eq(sidesOf('```', '', '123 -> 456', '```'), all('rtl', 4), 'ספרות וסימנים');
  eq(sidesOf('```', 'ש', '```'), all('rtl', 3), 'האות העברית הראשונה לא מזיזה');
  eq(sidesOf('```', 'a', '```'), all('ltr', 3), 'האות הלטינית הראשונה');
});

check('הכלל על בלוק בלי אותיות הוא רק על הבלוק החיצוני', () => {
  eq(sidesOf('````', '```', '123', '```', '````'), ['rtl', 'ltr', 'ltr', 'ltr', 'rtl']);
});

check('בלוק מוזח: עברי — ימין, וכל בלוק אחר — שמאל, גם בלי אותיות', () => {
  eq(editorSides('פסקה\n\n    הסבר מוזח בעברית\n    ועוד שורה\n'), { 2: 'rtl', 3: 'rtl' });
  eq(editorSides('פסקה\n\n    npm install\n'), { 2: 'ltr' });
  eq(editorSides('פסקה\n\n    123\n'), { 2: 'ltr' });
});

check('בלוק בתוך רשימה', () => {
  eq(editorSides('- פריט\n\n  ```\n  הסבר בעברית\n  ```\n'), { 2: 'rtl', 3: 'rtl', 4: 'rtl' });
  eq(editorSides('- ```\n  הסבר בעברית\n  ```\n'), { 0: 'rtl', 1: 'rtl', 2: 'rtl' }, 'הגדר בשורה של הפריט');
  eq(editorSides('1. פריט\n\n   ```bash\n   ls\n   ```\n'), { 2: 'ltr', 3: 'ltr', 4: 'ltr' });
});

check('גדר שלא נסגרה: הטקסט העברי שאחריה לא קופץ שמאלה', () => {
  eq(sidesOf('```', 'הטקסט שהיה כאן קודם', '## כותרת', 'ועוד פסקה'), all('rtl', 4));
});

check('גדר מוזחת בסוף בלוק פתוח היא תוכן ולא סגירה', () => {
  eq(sidesOf('```', 'הסבר בעברית', '~~~js', 'x', '    ```'), ['rtl', 'rtl', 'ltr', 'ltr', 'ltr']);
});

check('בלוק בתוך ציטוט: הצד של הבלוק נכון, ודוגמה פנימית נשארת עם הבלוק (מגבלה ידועה)', () => {
  eq(editorSides('> ```\n> הסבר בעברית\n> ```\n'), { 0: 'rtl', 1: 'rtl', 2: 'rtl' });
  eq(editorSides('> ```\n> npm install\n> ```\n'), { 0: 'ltr', 1: 'ltr', 2: 'ltr' });
  eq(Object.values(editorSides('> ````\n> הסבר ארוך בעברית\n> ```js\n> x\n> ```\n> ````\n')), all('rtl', 6));
});

check('שם שפה עם ישות HTML: התצוגה מפענחת אותו, והעורך לא (מגבלה ידועה)', () => {
  const block = '```text&#97;\nהסבר בעברית\n```';
  const [, className] = /<code class="([^"]*)"/.exec(md.render(block));
  eq([className, R.hasExplicitLanguage({ className })], ['language-texta', true], 'בתצוגה זו שפה, ולכן שמאל');
  eq(sidesOf(...block.split('\n')), all('rtl', 3), 'בעורך זה עדיין text');
});

// ---------- מול התצוגה החיה ----------

check('אותו צד כמו בתצוגה החיה, בכל שורה של כל בלוק, על מסמכים אקראיים', () => {
  const POOL = ['שורה בעברית על הנושא', 'an english line', 'mixed שורה', '', '123', '```', '```', '````', '```python', '```text',
    '```md', '~~~', '~~~js', '    ```', '    מוזח בעברית', '    indented', '  ```', '- פריט', '  המשך', '# כותרת'];
  let seed = 20261226;
  const random = (n) => { seed = (seed * 1103515245 + 12345) % 2147483648; return Math.floor((seed / 2147483648) * n); };
  const seen = { rtl: 0, ltr: 0, mixed: 0, lettersless: 0 };
  for (let i = 0; i < 20000; i += 1) {
    const text = Array.from({ length: 3 + random(9) }, () => POOL[random(POOL.length)]).join('\n');
    const mine = editorSides(text);
    const { sides, lettersless } = previewSides(text);
    for (const n of Object.keys(sides)) {
      if (lettersless.has(Number(n))) { seen.lettersless += 1; continue; } // ההבדל המכוון, נבדק למעלה
      if (mine[n] !== sides[n]) throw new Error(`שורה ${n}: בעורך ${mine[n]}, בתצוגה ${sides[n]}\n${text}`);
      seen[sides[n]] += 1;
    }
    if (new Set(Object.values(sides)).size > 1) seen.mixed += 1;
  }
  for (const [kind, n] of Object.entries(seen)) if (n < 500) throw new Error(`בקרה: רק ${n} מסוג ${kind}`);
});

check('זמן ליניארי: בלוק של 20,000 שורות מוכרע הרבה לפני שמרגישים', () => {
  const text = ['```', ...Array.from({ length: 20000 }, (_, i) => (i % 5 ? 'שורה בעברית עם מילה english' : '```js')), '```'].join('\n');
  const started = process.hrtime.bigint();
  R.codeBlockLtrLines(text, 2);
  const ms = Number(process.hrtime.bigint() - started) / 1e6;
  if (ms > 500) throw new Error(`${ms.toFixed(0)}ms`);
});

// ---------- הכללים מגיעים לעורך ----------
//
// ב-CI אין דפדפן, והחבילה נבנית ביד מה-entry: שינוי בו בלי בנייה מחדש היה עובר שם בשקט, והעורך היה מקבל כלל שהוא לא מכיר.
// לכן נבדק ה-entry, ו-``tests/static-bundles-fresh.test.js`` מוודא שהחבילה שבריפו נבנתה ממנו. בחבילה עצמה אין מה לחפש: היא
// מכווצת, והשמות של הפונקציות והפרמטרים נמחקו בה.
check('EditorManager מעביר את הכללים, וה-entry של החבילה מקבל אותם', () => {
  const read = (...parts) => fs.readFileSync(path.join(__dirname, '..', 'webapp', ...parts), 'utf8');
  const call = /cm\.rtlExceptCodeBlocks\(([^)]+)\)/.exec(read('static', 'js', 'editor-manager.js'))[1].split(', ');
  eq(call, ['rules.codeBlockLtrLines', 'rules.isLatinOnly', 'rules.urlIsolates', 'rules.isUrlLine']);
  for (const rule of call) eq(typeof R[rule.replace('rules.', '')], 'function', rule);
  const signature = /function rtlExceptCodeBlocks\((.*)\) \{/.exec(read('static_build', 'codemirror.bundle.entry.mjs'))[1];
  eq(signature.match(/\w+(?= = )/g), ['ltrLines', 'isLatinOnly', 'urlIsolates', 'isUrlLine']);
});

check('המחלקה של שורה שהיא כתובת כתובה בשם אחד ב-entry, בחבילה הבנויה וב-CSS', () => {
  for (const file of ['static_build/codemirror.bundle.entry.mjs', 'static/js/codemirror.local.js', 'static/css/codemirror-custom.css']) {
    const source = fs.readFileSync(path.join(__dirname, '..', 'webapp', file), 'utf8').replace(/\/\*[\s\S]*?\*\/|^\s*\/\/.*$/gm, '');
    eq(/cm-url-line/.test(source), true, file);
  }
});

console.log(`\n${passed} עברו, ${failed} נכשלו`);
process.exit(failed ? 1 : 0);
