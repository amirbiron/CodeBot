/**
 * טסטים ל-webapp/static/js/md-summary.js — השדה (הרמה והדוגמאות), שם הפתק וגוף הפתק של "שמור כפתק", והפענוח של
 * התשובה מהשרת (``readJson``).
 *
 * הרצה:  node tests/md-summary.test.js
 * (בריפו אין runner מוגדר ל-JS, ולכן הקובץ עצמאי ומחזיר קוד יציאה 1 בכישלון.)
 *
 * **השורה של הקישור נבדקת מול מנוע הפתקים האמיתי** (``sticky-md-render.js``, ``Engine._parseInline`` ו-
 * ``_classifyLine``): לשם הפתק אין תו בריחה, ושם קובץ עם ``]``, ``(``, ``)``, גרש הפוך או סימן של הדגשה היה שובר את
 * הקישור או הופך לעיצוב. הכתובת עצמה נבנית בשרת (``_summary_file_url`` ב-``webapp/app.py``, ``quote`` עם ``safe=''``);
 * כאן היא נבנית באותו קידוד (``encodeURIComponent`` ועוד ``( ) ! * '``), כדי לבדוק שהמנוע מקבל אותה כיעד שלם.
 *
 * החלון, ההעתקה, השמירה והקישור שנפתח לגרסה העדכנית — בכרומיום: ``tests/test_md_summary_browser.py``.
 */
import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const JS_DIR = path.join(__dirname, '..', 'webapp', 'static', 'js');

function loadWindow(...files) {
  const sandbox = { window: {}, document: {} };
  vm.createContext(sandbox);
  for (const file of files) vm.runInContext(fs.readFileSync(path.join(JS_DIR, file), 'utf8'), sandbox);
  return sandbox.window;
}

const { MdSummary, StickyMdRender } = loadWindow('sticky-md-render.js', 'md-summary.js');
const engine = new StickyMdRender.Engine({ readOnly: true });

const SERVER_MAX_NOTE_TITLE = Number(/^MAX_NOTE_TITLE\s*=\s*([\d_]+)/m
  .exec(fs.readFileSync(path.join(__dirname, '..', 'sticky_notes_target.py'), 'utf8'))[1].replace(/_/g, ''));

let passed = 0;
let failed = 0;
function check(name, fn) {
  try { fn(); passed += 1; console.log(`  ✅ ${name}`); }
  catch (e) { failed += 1; console.error(`  ❌ ${name}\n     ${e && e.message}`); }
}
function eq(actual, expected, what) {
  const a = JSON.stringify(actual);
  const b = JSON.stringify(expected);
  if (a !== b) throw new Error(`${what || ''}: expected ${b}, got ${a}`);
}

const [CONCISE, BALANCED, DETAILED] = MdSummary.LEVELS.map((l) => l.instruction);

// ---------- השדה ----------

check('בחירה ראשונה ברמה מכניסה את המשפט שלה בשורה משלו', () => {
  eq(MdSummary.withLevel('', null, 'balanced'), BALANCED);
  eq(MdSummary.withLevel('סכם בעברית  \n', null, 'concise'), 'סכם בעברית\n' + CONCISE);
});

check('מעבר לרמה אחרת מחליף את המשפט ולא מוסיף עוד אחד', () => {
  const text = 'אני רוצה תבליטים\n' + BALANCED + '\nועוד בקשה';
  eq(MdSummary.withLevel(text, 'balanced', 'detailed'), 'אני רוצה תבליטים\n' + DETAILED + '\nועוד בקשה');
  eq(MdSummary.withLevel(MdSummary.withLevel(text, 'balanced', 'detailed'), 'detailed', 'concise'),
     'אני רוצה תבליטים\n' + CONCISE + '\nועוד בקשה');
});

check('משפט שהמשתמש ערך או מחק — המשפט החדש נוסף, ומה שכתב נשאר', () => {
  eq(MdSummary.withLevel('כלול רק את העיקר שלי', 'concise', 'detailed'), 'כלול רק את העיקר שלי\n' + DETAILED);
});

check('המשפט בתוך שורה שהמשתמש כתב אינו מוחלף: המשפט החדש נוסף בשורה משלו, והשורה נשארת כמו שהיא', () => {
  const mine = 'חשוב לי: ' + BALANCED + ' ובלי טבלאות';
  eq(MdSummary.withLevel(mine, 'balanced', 'detailed'), mine + '\n' + DETAILED);
});

check('השורה של המשפט מוחלפת גם עם רווחים סביבה', () => {
  eq(MdSummary.withLevel('סכם בעברית\n  ' + BALANCED + '  \nתודה', 'balanced', 'concise'),
     'סכם בעברית\n' + CONCISE + '\nתודה');
});

check('כשהמשפט של הרמה החדשה כבר בשורה משלו, השורה של הקודמת יוצאת ולא נוצר כפל', () => {
  eq(MdSummary.withLevel(BALANCED + '\nאחת\n' + DETAILED, 'balanced', 'detailed'), 'אחת\n' + DETAILED);
});

check('בחירה חוזרת באותה רמה לא מכפילה את המשפט', () => {
  eq(MdSummary.withLevel(BALANCED, 'balanced', 'balanced'), BALANCED);
});

check('דוגמה מוסיפה שורה, ולחיצה שנייה עליה לא מוסיפה אותה שוב', () => {
  const [first] = MdSummary.EXAMPLES;
  const once = MdSummary.appendLine(BALANCED, first);
  eq(once, BALANCED + '\n' + first);
  eq(MdSummary.appendLine(once, first), once);
});

check('ארוך יותר / קצר יותר: הרמה הסמוכה, ואין מעבר לקצה', () => {
  eq(MdSummary.adjacentLevel('balanced', 1), 'detailed');
  eq(MdSummary.adjacentLevel('balanced', -1), 'concise');
  eq(MdSummary.adjacentLevel('detailed', 1), null);
  eq(MdSummary.adjacentLevel('concise', -1), null);
});

check('המשפטים של הרמות הם המשפטים מהטבלה שהמשתמש כתב', () => {
  eq(MdSummary.LEVELS.map((l) => [l.key, l.instruction]), [
    ['concise', 'כלול רק את המידע ההכרחי להבנת עיקרי המסמך.'],
    ['balanced', 'כלול את כל הרעיונות והפרטים המהותיים, באורך המינימלי הנדרש להבנתם.'],
    ['detailed', 'כלול את כל הרעיונות והפרטים המהותיים, וגם רעיונות משניים, הסברים, הקשרים ופרטים בעלי ערך.'],
  ]);
});

// ---------- שם הפתק ----------

check('השם: "סיכום: <שם>", ומהניסיון השני עם מספר', () => {
  eq(MdSummary.noteTitle('notes.md', 1, SERVER_MAX_NOTE_TITLE), 'סיכום: notes.md');
  eq(MdSummary.noteTitle('notes.md', 2, SERVER_MAX_NOTE_TITLE), 'סיכום: notes.md (2)');
});

check('שם ארוך מתקצר עם … והמספר נשאר בתוך התקרה של השרת (MAX_NOTE_TITLE)', () => {
  const long = 'א'.repeat(120) + '.md';
  for (const attempt of [1, 2, 12]) {
    const title = MdSummary.noteTitle(long, attempt, SERVER_MAX_NOTE_TITLE);
    eq(Array.from(title).length, SERVER_MAX_NOTE_TITLE, `אורך בניסיון ${attempt}`);
    eq(title.includes('…'), true, 'יש …');
    if (attempt > 1) eq(title.endsWith(` (${attempt})`), true, 'המספר בסוף');
  }
});

check('הספירה בתווים של יוניקוד: אימוג׳י לא נחתך באמצע', () => {
  const name = '😀'.repeat(100);
  const title = MdSummary.noteTitle(name, 3, SERVER_MAX_NOTE_TITLE);
  eq(Array.from(title).length, SERVER_MAX_NOTE_TITLE, 'אורך');
  eq(/[\uD800-\uDBFF](?![\uDC00-\uDFFF])/.test(title), false, 'אין חצי זוג');
});

// ---------- השורה של הקישור, מול מנוע הפתקים ----------

/** הכתובת כמו שהשרת בונה אותה: ``quote(name, safe='')`` מקודד גם ``( ) ! * '``, ש-``encodeURIComponent`` משאיר. */
function serverUrl(name) {
  const quoted = encodeURIComponent(name).replace(/[!'()*]/g, (c) => '%' + c.charCodeAt(0).toString(16).toUpperCase());
  return `https://ck.test/file/by-name?name=${quoted}&view=md`;
}

function plainText(segs) {
  return segs.map((s) => (s.children ? plainText(s.children) : s.text)).join('');
}

const NAMES = [
  'notes.md', 'סיכום פגישה.md', 'a b(1).md', 'weird]name.md', '[x] list.md', 'tick`s.md', '``double``.md',
  '`edge.md', '__init__.md', 'a*b*c.md', 'x==y==.md', '~~gone~~.md', 'q?a=1&b=2#h.md', '100% ready!.md',
  "it's.md", '😀 emoji.md',
];

check('כל שם הופך לקישור אחד, עם הכתובת השלמה והשם המלא כתווית', () => {
  for (const name of NAMES) {
    const url = serverUrl(name);
    const line = MdSummary.noteLinkLine(name, url);
    eq(engine._classifyLine(line).kind, 'plain', `${name}: לא בלוק אחר`);
    const segs = engine._parseInline(line);
    eq(segs.length, 1, `${name}: קטע אחד`);
    eq(segs[0].type, 'link', `${name}: קישור`);
    eq(segs[0].href, url, `${name}: הכתובת`);
    eq(plainText(segs[0].children), name, `${name}: התווית`);
  }
});

check('בלי כתובת (קובץ של large_files): השם בלבד, כמו שהוא, בלי עיצוב ובלי בלוק', () => {
  for (const name of [...NAMES, '# heading.md', '> quote.md', '- item.md', '+ plus.md', '* star.md', '1. first.md',
    '2) second.md', 'a|b.md']) {
    const line = MdSummary.noteLinkLine(name, null);
    eq(engine._classifyLine(line).kind, 'plain', `${name}: לא בלוק אחר`);
    const segs = engine._parseInline(line);
    eq(segs.every((s) => s.type === 'text' || s.type === 'code'), true, `${name}: טקסט או קוד בלבד`);
    eq(plainText(segs), name, `${name}: השם כמו שהוא`);
  }
});

check('כתובת שאינה http/https לא נכתבת כקישור', () => {
  eq(MdSummary.noteLinkLine('a.md', 'javascript:alert(1)'), 'a.md');
});

check('גוף הפתק: הקישור, שורה ריקה, והסיכום', () => {
  eq(MdSummary.noteContent('a.md', 'https://ck.test/x', '# סיכום\n- נקודה'), '[a.md](https://ck.test/x)\n\n# סיכום\n- נקודה');
});

// ---------- ההודעות ----------

check('לכל קוד שהשמירה כפתק מטפלת בו יש הודעה', () => {
  for (const code of ['no_default_board', 'boards_failed', 'board_not_found', 'content_too_long',
    'note_quota_exceeded', 'note_quota_unknown', 'duplicate_title', 'invalid_content', 'invalid_content_b64',
    'http_429', 'failed', 'timeout', 'network']) {
    eq(typeof MdSummary.NOTE_MESSAGES[code], 'string', code);
  }
});

// ---------- התשובה מהשרת ----------

async function checkAsync(name, fn) {
  try { await fn(); passed += 1; console.log(`  ✅ ${name}`); }
  catch (e) { failed += 1; console.error(`  ❌ ${name}\n     ${e && e.message}`); }
}

const jsonHeaders = { 'content-type': 'application/json; charset=utf-8' };

await checkAsync('readJson: גוף JSON תקין חוזר כאובייקט', async () => {
  eq(await MdSummary.readJson(new Response('{"ok":true}', { headers: jsonHeaders })), { ok: true });
});

await checkAsync('readJson: JSON פגום, או תשובה שאינה JSON, הם null — והקורא מטפל לפי הסטטוס', async () => {
  eq(await MdSummary.readJson(new Response('{"ok":', { headers: jsonHeaders })), null);
  eq(await MdSummary.readJson(new Response('<html>', { headers: { 'content-type': 'text/html' } })), null);
});

await checkAsync('readJson: ביטול או כשל רשת בקריאת הגוף ממשיכים לעלות, ולא הופכים ל-null', async () => {
  for (const error of [new DOMException('aborted', 'AbortError'), new TypeError('network error')]) {
    const res = { headers: new Headers(jsonHeaders), json: () => Promise.reject(error) };
    let thrown = null;
    try { await MdSummary.readJson(res); } catch (e) { thrown = e; }
    eq(thrown && thrown.name, error.name, error.name);
  }
});

console.log(`\n${passed} passed, ${failed} failed`);
if (failed) process.exit(1);
