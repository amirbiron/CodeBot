/**
 * טסטים ל-webapp/static/js/md-ask.js — התרגום של בלוק בתצוגה לשורות של הקובץ, כמו שהשרת ממספר אותן.
 *
 * הרצה:  node tests/md-ask.test.js
 * (בריפו אין runner מוגדר ל-JS, ולכן הקובץ עצמאי ומחזיר קוד יציאה 1 בכישלון.)
 *
 * **מה נבדק כאן:** שהטווח שהשרת מחזיר נוחת על הבלוק הנכון גם כשהתצוגה הסירה לפני הרינדור שורות שכל מה שיש בהן הוא
 * עוגן (``MdAnchors.renderWithAnchors``), וגם עם ``\r\n``, ``\r`` בודד ו-U+2028. הרינדור הוא markdown-it מ-``node_modules``
 * עם התוסף האמיתי של שורות המקור — אותה גרסה שבחבילה שהתצוגה טוענת — על הטקסט שהתצוגה מרנדרת (``extractExplicitAnchors``
 * של הטקסט המקורי). המספור של השרת הוא החוזה של ``source_lines`` ב-``services/file_ask_service.py``: נרמול של ``\r\n``
 * ו-``\r`` ל-``\n``, ופיצול לפי ``\n`` בלבד — ``tests/test_file_ask_service.py`` בודק את הצד הזה.
 *
 * הבחירה של הבלוקים, המסגרות, הציטוט והניווט נבדקים בכרומיום, בעמוד האמיתי: ``tests/test_md_ask_browser.py``.
 */
import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';
import MarkdownIt from 'markdown-it';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const JS_DIR = path.join(__dirname, '..', 'webapp', 'static', 'js');

function loadWindow(...files) {
  const sandbox = { window: {} };
  vm.createContext(sandbox);
  for (const file of files) vm.runInContext(fs.readFileSync(path.join(JS_DIR, file), 'utf8'), sandbox);
  return sandbox.window;
}

const { MdSourceLines, MdAnchors, MdAsk } = loadWindow('md-source-lines-plugin.js', 'md-anchors.js', 'md-ask.js');

let passed = 0;
let failed = 0;
function check(name, fn) {
  try { fn(); passed += 1; console.log(`  ✅ ${name}`); }
  catch (e) { failed += 1; console.error(`  ❌ ${name}\n     ${e && e.message}`); }
}
function eq(actual, expected, what) {
  const a = JSON.stringify(actual);
  const b = JSON.stringify(expected);
  if (a !== b) throw new Error(`${what || ''} — ציפיתי ל-${b}, קיבלתי ${a}`);
}

/** השורות של הקובץ כמו שהשרת ממספר אותן (``source_lines``): מ-0 כאן, מ-1 בשרת. */
function serverLines(text) {
  return text.replace(/\r\n?/g, '\n').split('\n');
}

/** אלמנט מדומה עם המאפיינים שהתוסף כותב על בלוק — מספיק ל-``rawRange``, שקורא רק ``getAttribute``. */
function blockOf(token) {
  const attrs = { 'data-source-line': String(token.map[0]), 'data-source-line-end': String(token.map[1]) };
  return { getAttribute: (name) => (name in attrs ? attrs[name] : null) };
}

/**
 * מה שהתצוגה עושה: נרמול של סופי השורות (``MD_TEXT_LF`` ב-``md_preview.html``), חילוץ העוגנים מהטקסט המנורמל
 * (``renderWithAnchors``), ופענוח של התוצאה. לכל בלוק עם תוכן — הטקסט של השורה הראשונה שלו בטקסט שפוענח, והטווח שלו
 * בשורות של הקובץ דרך ``MdAsk.rawRange``.
 */
function blocks(text) {
  const md = new MarkdownIt({ html: false });
  md.use(MdSourceLines.plugin);
  const source = MdAnchors.extractExplicitAnchors(text.replace(/\r\n?/g, '\n')).source;
  const parsedLines = source.replace(/\r\n?/g, '\n').split('\n');
  const lineMap = MdAsk.lineMapFor(text, MdAnchors);
  return md.parse(source, {})
    .filter((t) => t.map && (t.type === 'paragraph_open' || t.type === 'heading_open' || t.type === 'fence'
      || t.type === 'tr_open' || t.type === 'list_item_open'))
    .map((t) => ({ type: t.type, first: parsedLines[t.map[0]], range: MdAsk.rawRange(blockOf(t), lineMap) }));
}

console.log('\nהתרגום של בלוק לשורות של הקובץ');

check('בלי שורות עוגן — אין מפה, והמספרים זהים', () => {
  eq(MdAsk.lineMapFor('# א\n\nב\n', MdAnchors), null, 'lineMapFor');
});

check('שורה שכולה עוגן מוסרת לפני הרינדור — והבלוקים שאחריה נוחתים על השורה שלהם בקובץ', () => {
  const text = '# ראשית\n\n<a id="x"></a>\n## יעד\n\nפסקה אחרי\n\n<a name="y"></a>\n\nעוד פסקה\n';
  const lines = serverLines(text);
  for (const block of blocks(text)) {
    eq(lines[block.range.start], block.first, `${block.type} "${block.first}"`);
  }
  const target = blocks(text).find((b) => b.first === 'פסקה אחרי');
  eq(target.range, { start: 5, end: 6 }, 'הטווח של "פסקה אחרי" (שורה 6 בשרת)');
});

check('עם \\r\\n, \\r בודד ו-U+2028 — כמו בשרת', () => {
  const text = '# כותרת\r\n\r\n<a id="a"></a>\r\nפסקה\rשנייה\r\n\r\nשורה\u2028עם מפריד\n\n<a id="b"></a>\n- פריט\n';
  const lines = serverLines(text);
  for (const block of blocks(text)) {
    eq(lines[block.range.start].replace(/\r$/, ''), block.first.replace(/\r$/, ''), `${block.type} "${block.first}"`);
  }
  const separated = blocks(text).find((b) => b.first.startsWith('שורה'));
  eq(lines[separated.range.start], 'שורה\u2028עם מפריד', 'U+2028 אינו מפריד שורות');
});

check('\\r בודד שמפריד שורות, ושורה שכולה עוגן ביניהן — כמו בשרת', () => {
  const text = '# כותרת\r<a id="x"></a>\rפסקה אחרי העוגן\r\rפסקה שנייה\n';
  const lines = serverLines(text);
  const found = blocks(text);
  for (const block of found) {
    eq(lines[block.range.start], block.first, `${block.type} "${block.first}"`);
  }
  eq(found.find((b) => b.first === 'פסקה שנייה').range, { start: 4, end: 5 }, 'הטווח של "פסקה שנייה" (שורה 5 בשרת)');
});

check('טבלה ובלוק קוד אחרי שורת עוגן', () => {
  const text = '<a id="t"></a>\n| א | ב |\n|---|---|\n| 1 | 2 |\n\n<a id="c"></a>\n```js\nconst x = 1;\n```\n';
  const lines = serverLines(text);
  const rows = blocks(text).filter((b) => b.type === 'tr_open');
  eq(rows.map((b) => lines[b.range.start]), ['| א | ב |', '| 1 | 2 |'], 'שורות הטבלה');
  const fence = blocks(text).find((b) => b.type === 'fence');
  eq([lines[fence.range.start], lines[fence.range.end - 1]], ['```js', '```'], 'בלוק הקוד, מהגדר ועד הגדר');
});

console.log('\nשורות בתוך בלוק קוד (codeLines)');

/**
 * בלוק הקוד הראשון ב-``text`` כמו שהתצוגה מציירת אותו, מדומה: בבלוק עם גדרות הסימון על ה-``<code>`` שבתוך ה-``<pre>``,
 * ובבלוק מוזח על ה-``<pre>`` — כמו שהתוסף כותב אותו (``fence`` / ``code_block``). הטקסט הוא ``token.content``, מה
 * שנכנס ל-``<code>``. ``lines(from, to)`` — מה ש-``codeLines`` מחזיר למקום ``from``–``to`` בשורות של השרת (מ-1, כולל).
 */
function codeBlock(text) {
  const md = new MarkdownIt({ html: false });
  md.use(MdSourceLines.plugin);
  const source = MdAnchors.extractExplicitAnchors(text.replace(/\r\n?/g, '\n')).source;
  const lineMap = MdAsk.lineMapFor(text, MdAnchors);
  const token = md.parse(source, {}).find((t) => t.type === 'fence' || t.type === 'code_block');
  const attrs = { 'data-source-line': String(token.map[0]), 'data-source-line-end': String(token.map[1]) };
  const code = { tagName: 'CODE', textContent: token.content, getAttribute: (n) => (n in attrs ? attrs[n] : null) };
  const pre = { tagName: 'PRE', textContent: token.content, querySelector: () => ({ textContent: token.content }),
    getAttribute: (n) => (n in attrs ? attrs[n] : null) };
  code.parentElement = pre;
  const el = token.type === 'fence' ? code : pre;
  return (from, to) => MdAsk.codeLines(el, lineMap, from - 1, to);
}

check('בלוק עם גדרות: שורה באמצע — רק היא; כל התוכן, או רק גדר — הבלוק כולו', () => {
  const lines = codeBlock('# כותרת\n\n```js\na = 1\nb = 2\nc = 3\n```\n');
  eq(lines(5, 5), { first: 1, last: 1 }, 'שורה 5 (b = 2)');
  eq(lines(5, 7), { first: 1, last: 2 }, 'מ-b עד הגדר הסוגרת');
  eq(lines(4, 6), null, 'כל התוכן');
  eq(lines(3, 7), null, 'מהגדר עד הגדר');
  eq(lines(3, 3), null, 'רק הגדר הפותחת');
});

check('בלוק עם גדרות שלא נסגר עד סוף המסמך', () => {
  const lines = codeBlock('```\na\nb\n');
  eq(lines(2, 2), { first: 0, last: 0 }, 'שורה 2 (a)');
});

check('בלוק מוזח: אין שורת גדר, והתוכן מתחיל בשורה הראשונה', () => {
  const lines = codeBlock('פסקה\n\n    a\n    b\n    c\n');
  eq(lines(4, 4), { first: 1, last: 1 }, 'שורה 4 (b)');
  eq(lines(3, 5), null, 'כל התוכן');
});

check('בלוק קוד אחרי שורה שכולה עוגן — השורות מתורגמות לשורות של הקובץ', () => {
  const text = '# כותרת\n<a id="x"></a>\n\n```yaml\na: 1\nb: 2\nc: 3\n```\n';
  eq(serverLines(text)[5], 'b: 2', 'שורה 6 בשרת');
  eq(codeBlock(text)(6, 6), { first: 1, last: 1 }, 'שורה 6 (b: 2)');
});

check('בלוק בלי data-source-line-end הוא שורה אחת', () => {
  const el = { getAttribute: (n) => (n === 'data-source-line' ? '4' : null) };
  eq(MdAsk.rawRange(el, null), { start: 4, end: 5 }, 'rawRange');
});

check('בלוק בלי סימון — null', () => {
  eq(MdAsk.rawRange({ getAttribute: () => null }, null), null, 'rawRange');
});

check('כל קוד שגיאה מקבל הודעה בעברית, וההמתנה ארוכה משנייה', () => {
  for (const [code, text] of Object.entries(MdAsk.MESSAGES)) {
    eq(typeof text === 'string' && /[֐-׿]/.test(text), true, code);
  }
  eq(MdAsk.ASK_DEADLINE_MS > 1000, true, 'ASK_DEADLINE_MS');
});

check('הממשק קפוא', () => {
  eq(Object.isFrozen(MdAsk), true, 'Object.isFrozen');
});

console.log(`\n${passed} עברו, ${failed} נכשלו`);
process.exit(failed === 0 ? 0 : 1);
