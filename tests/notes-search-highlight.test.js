'use strict';
// בדיקות ל-``highlightInto`` שב-``webapp/static/js/notes_search.js`` — ולשורת התוצאה שנבנית בעזרתו:
// הרמז "המילה מופיעה בהמשך הפתק", בלוק ה"שרשור" עם הקטע מהתגובה, ושורת הסיכום.
//
// **הפונקציה נטענת מהמקור, ולא משוכפלת כאן.** הקובץ הוא IIFE שנתלה על
// אלמנטים בעמוד, ולכן הוא מורץ בתוך sandbox של ``vm`` עם DOM מינימלי —
// ואז הפונקציה נמשכת מתוכו. העתקה של גוף הפונקציה לכאן הייתה בודקת את
// ההעתק, וזה בדיוק מה ש-``repo-history.test.js`` עושה והוחרג בגללו ב-CI.
//
// ה-DOM כאן הוא **צמתים אמיתיים בזעיר אנפין**: ``appendChild``,
// ``textContent`` ו-``createElement``. זה מספיק כי הפונקציה הנבדקת אינה
// נוגעת בכלום מעבר להם — ובדיוק בגלל זה. אילו היא הייתה משרשרת מחרוזות
// HTML, DOM כזה לא היה יכול לבדוק אותה, וזו עוד סיבה שהיא לא.

import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SRC = fs.readFileSync(
  path.join(__dirname, '..', 'webapp', 'static', 'js', 'notes_search.js'), 'utf8');
// **ההדגשה עצמה יושבת במודול המשותף, והוא נטען לפני הקובץ — כמו בתבנית.**
// בלי הטעינה כאן ``highlightInto`` היה נופל למסלול "המודול חסר", וכל בדיקה
// שמצפה לטקסט שלם הייתה עוברת בלי שום הדגשה — כלומר מהסיבה הלא נכונה.
const HIGHLIGHT_SRC = fs.readFileSync(
  path.join(__dirname, '..', 'webapp', 'static', 'js', 'utils', 'text-highlight.js'), 'utf8');

let passed = 0, failed = 0;
function check(name, fn) {
  try { fn(); passed += 1; }
  catch (e) { failed += 1; console.error(`✗ ${name}\n    ${e && e.message}`); }
}
function eq(actual, expected, msg) {
  const a = JSON.stringify(actual), b = JSON.stringify(expected);
  if (a !== b) { throw new Error(`${msg || ''}: ${a} !== ${b}`); }
}

// ---------------------------------------------------------------------------
// DOM זעיר
// ---------------------------------------------------------------------------

class Node {
  constructor(tag) {
    this.tagName = tag; this.children = []; this.className = ''; this.attrs = {};
    // מה ש-``renderResult`` נוגע בו מעבר לצמתים: מחלקה נוספת, תכונה וגוון. רק הקריאות האלה, ולא DOM שלם.
    this.classList = { add: (c) => { this.className = (this.className + ' ' + c).trim(); } };
    this.style = { setProperty: () => {} };
  }
  appendChild(c) { this.children.push(c); return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }
  set textContent(v) { this.children = [{ tagName: '#text', text: String(v) }]; }
  get textContent() { return this.children.map(c => c.tagName === '#text' ? c.text : c.textContent).join(''); }
}

/** כל הצאצאים (בעומק) שהמחלקה שלהם כוללת את ``cls``. */
function byClass(node, cls) {
  const out = [];
  (function walk(n) {
    for (const c of n.children || []) {
      if (c.tagName !== '#text' && String(c.className).split(' ').includes(cls)) { out.push(c); }
      walk(c);
    }
  })(node);
  return out;
}

function makeDocument() {
  return {
    createElement: (tag) => new Node(tag.toUpperCase()),
    createTextNode: (text) => ({ tagName: '#text', text: String(text) }),
    createDocumentFragment: () => new Node('#fragment'),
    getElementById: () => null,
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: () => {},
  };
}

/**
 * מחלץ את ``highlightInto`` מתוך הקובץ האמיתי, בלי להעתיק את גופה.
 *
 * ``withModule: false`` מדמה עמוד שבו מודול ההדגשה לא נטען.
 */
function loadHighlight({ withModule = true } = {}) {
  const doc = makeDocument();
  const warnings = [];
  const sandbox = {
    document: doc,
    window: { location: { search: '' }, history: { replaceState() {} } },
    URLSearchParams,
    CSS: { escape: (s) => String(s) },
    fetch: () => Promise.resolve({ json: () => Promise.resolve({}) }),
    console: { ...console, warn: (...args) => { warnings.push(args.join(' ')); } },
    __exported: null,
    __warnings: warnings,
  };
  sandbox.window.document = doc;
  // הקובץ מחזיר מוקדם כשהאלמנטים אינם קיימים (``if (!form ...) return``),
  // ולכן הוא נטען כאן כפונקציה שמחזירה את מה שהוגדר בתוכה. המקור נשאר
  // בדיוק כפי שהוא — רק עטוף.
  const wrapped = SRC.replace(
    'if (!form || !input || !list) { return; }',
    'if (!form || !input || !list) { __exported = { highlightInto: highlightInto, searchQuery: searchQuery,'
    + ' renderResult: renderResult, summaryText: summaryText }; return; }'
  );
  if (wrapped === SRC) { throw new Error('נקודת החילוץ לא נמצאה — הקובץ השתנה'); }
  vm.createContext(sandbox);
  if (withModule) { vm.runInContext(HIGHLIGHT_SRC, sandbox); }
  vm.runInContext(wrapped, sandbox);
  if (!sandbox.__exported) { throw new Error('הפונקציות לא נחשפו'); }
  return sandbox;
}

const loaded = loadHighlight();
const { highlightInto } = loaded.__exported;

function run(text, query) {
  const box = new Node('SPAN');
  const hits = highlightInto(box, text, query);
  return { hits, box, marks: box.children.filter(c => c.tagName === 'MARK') };
}

// ---------------------------------------------------------------------------

check('תנאי מקדים: המודול המשותף נטען בסנדבוקס', () => {
  // בלי זה כל בדיקה למטה שבודקת טקסט שלם הייתה עוברת גם כשאין הדגשה בכלל.
  eq(typeof loaded.window.TextHighlight, 'object', 'window.TextHighlight');
});

check('מסמן כל מופע ומחזיר את מספרם', () => {
  const r = run('פתק ועוד פתק ושוב פתק', 'פתק');
  eq(r.hits, 3, 'שלושה מופעים');
  eq(r.marks.length, 3, 'שלושה <mark>');
  // המחלקה היא מה ש-``notes-search.css`` צובע; בלעדיה ה-``<mark>`` קיים ולא נראה כמו הדגשה של העמוד.
  eq(r.marks.map(m => m.className), ['notes-search-mark', 'notes-search-mark', 'notes-search-mark'], 'המחלקה');
  eq(r.box.textContent, 'פתק ועוד פתק ושוב פתק', 'הטקסט נשמר במלואו');
});

check('אפס מופעים מדווח כאפס — וזה מה שמדליק את הרמז', () => {
  // **ערך ההחזרה אינו קישוט.** הוא מה שקובע אם מוצג "המילה מופיעה בהמשך
  // הפתק", והמקרה הזה הוא הנפוץ: גוף הפתק הממוצע ארוך פי כמה מ-200 התווים
  // שמוצגים, ולכן פתק שנמצא בזכות מילה מאוחרת מגיע לכאן בלי אף מופע.
  const r = run('תצוגה מקדימה שאין בה כלום', 'מיגרציה');
  eq(r.hits, 0, 'אין מופעים');
  eq(r.marks.length, 0, 'ואין סימון');
  eq(r.box.textContent, 'תצוגה מקדימה שאין בה כלום', 'והטקסט עדיין מוצג');
});

check('חסר רישיות, כמו ה-$options: "i" בשרת', () => {
  const r = run('Config ו-CONFIG ו-config', 'config');
  eq(r.hits, 3, 'שלושתם');
});

check('תווי רג\'קס במחט הם ליטרליים', () => {
  // בלי בריחה, ``config.py`` היה תופס גם ``configXpy`` — כלומר הדגשה על
  // טקסט שהשרת כלל לא התאים.
  eq(run('ראו config.py', 'config.py').hits, 1, 'הליטרל נתפס');
  eq(run('ראו configXpy', 'config.py').hits, 0, 'והנקודה אינה תו כללי');
  eq(run('הביטוי a( נשבר', 'a(').hits, 1, 'סוגר פתוח אינו מפיל');
  eq(run('a+b', 'a+b').hits, 1, 'פלוס הוא פלוס');
});

check('HTML בתוכן נשאר טקסט, ולא הופך לאלמנט', () => {
  // הצומת היחיד שנוצר הוא ``<mark>`` שאנחנו יצרנו. כל השאר צמתי טקסט —
  // ולכן ``<img onerror=…>`` אינו יכול לרוץ. זה ``bugbot-rules/xss-innerhtml``.
  const payload = '<img src=x onerror="alert(1)"> מיגרציה "ציטוט" & עוד';
  const r = run(payload, 'מיגרציה');
  const tags = r.box.children.map(c => c.tagName);
  eq(tags.filter(t => t !== '#text' && t !== 'MARK').length, 0, 'לא נוצר שום אלמנט זר');
  eq(r.box.textContent, payload, 'כולל המרכאות והאמפרסנד, בדיוק כפי שהגיעו');
});

check('מחט ריקה מציגה את הטקסט בלי לסמן דבר', () => {
  const r = run('טקסט כלשהו', '');
  eq(r.hits, 0, 'אין מופעים');
  eq(r.box.textContent, 'טקסט כלשהו', 'והטקסט שלם');
});

check('טקסט ריק אינו מפיל', () => {
  eq(run('', 'מיגרציה').hits, 0, 'אפס');
  eq(run(null, 'מיגרציה').hits, 0, 'גם null');
});

check('מופע בתחילת המחרוזת ובסופה', () => {
  const r = run('פתק באמצע פתק', 'פתק');
  eq(r.hits, 2, 'שניים');
  eq(r.box.children.map(c => c.tagName), ['MARK', '#text', 'MARK'], 'בלי צומת ריק בהתחלה');
});

check('בלי המודול: הטקסט מוצג, והספירה "לא ידוע" ולא אפס', () => {
  // ``0`` היה מדליק את הרמז "המילה מופיעה בהמשך הפתק" על כל תוצאה —
  // תשובה שגויה במקום תשובה חסרה. ``null`` אינו ``=== 0``, ולכן הרמז שותק.
  const bare = loadHighlight({ withModule: false });
  const box = new Node('SPAN');
  const hits = bare.__exported.highlightInto(box, 'פתק ועוד פתק', 'פתק');
  eq(hits, null, 'לא ידוע');
  eq(box.textContent, 'פתק ועוד פתק', 'הטקסט שלם');
  eq(box.children.map(c => c.tagName), ['#text'], 'בלי עטיפות');
  bare.__exported.highlightInto(new Node('SPAN'), 'עוד', 'עוד');
  eq(bare.__warnings.length, 1, 'אזהרה אחת לכל העמוד, ולא אחת לכל תוצאה');
});

// ---------------------------------------------------------------------------
// מחרוזת ה-query — אחת לבקשה ולכתובת העמוד
// ---------------------------------------------------------------------------

check('"כלול ארכיון" נכנס ל-query רק כשהתיבה מסומנת, ורק כ-1', () => {
  // השרת מקבל ``1`` או כלום, וכל ערך אחר נדחה ב-``invalid_include_archived``.
  // ``searchQuery`` הוא המקור היחיד של הבקשה ושל הכתובת, ולכן רענון שומר את הבחירה.
  const { searchQuery } = loaded.__exported;
  eq(searchQuery('פתק', '', false), 'q=' + encodeURIComponent('פתק'), 'בלי תיבה ובלי צבע');
  eq(searchQuery('פתק', '', true), 'q=' + encodeURIComponent('פתק') + '&include_archived=1', 'עם התיבה');
  eq(searchQuery('a&b', 'blue_light', true), 'q=a%26b&color=blue_light&include_archived=1', 'עם צבע, והמחט מקודדת');
});

// ---------------------------------------------------------------------------
// שורת התוצאה — הרמז, ה"שרשור" והסיכום
// ---------------------------------------------------------------------------

const { renderResult, summaryText } = loaded.__exported;

function hit(over) {
  return Object.assign({ id: 'n1', url: '/note/n1', title: '', preview: 'תחילת הגוף', preview_truncated: true,
    body_match: false, thread_match: null, color: '', target: 'board' }, over);
}

check('הרמז "המילה מופיעה בהמשך הפתק" רק כשהגוף באמת תאם', () => {
  // פתק שנמצא רק בתגובה מגיע בלי שום הדגשה בשם ובתצוגה המקדימה — בדיוק כמו פתק שהמילה בו אחרי
  // 200 התווים. רק השרת יודע להבדיל, ו-``body_match`` הוא התשובה שלו.
  eq(byClass(renderResult(hit({ body_match: true }), 'מיגרציה'), 'notes-search-hint').length, 1, 'הגוף תאם');
  eq(byClass(renderResult(hit({ body_match: false }), 'מיגרציה'), 'notes-search-hint').length, 0, 'נמצא רק בתגובה');
  eq(byClass(renderResult(hit({ body_match: 'true' }), 'מיגרציה'), 'notes-search-hint').length, 0, 'רק true מהשרת');
  // וכשהמילה כבר מודגשת בתצוגה המקדימה — אין צורך ברמז.
  eq(byClass(renderResult(hit({ body_match: true, preview: 'מיגרציה כאן' }), 'מיגרציה'), 'notes-search-hint').length,
    0, 'המילה גלויה');
});

check('"שרשור" עם הקטע המודגש בתחתית התוצאה', () => {
  const li = renderResult(hit({ thread_match: { thread_id: 't1', status: 'open', snippet: 'הוחלט על מיגרציה',
    snippet_cut_start: true, snippet_cut_end: false } }), 'מיגרציה');
  const body = byClass(li, 'notes-search-body')[0];
  const last = body.children[body.children.length - 1];
  eq(last.className, 'notes-search-thread', 'הבלוק אחרון בתוצאה');
  eq(last.getAttribute('data-testid'), 'notes-search-thread-open', 'המצב שרונדר');
  eq(byClass(last, 'notes-search-thread-label')[0].textContent, 'שרשור', 'התווית');
  const snippet = byClass(last, 'notes-search-thread-snippet')[0];
  eq(snippet.textContent, '…הוחלט על מיגרציה', 'נחתך בהתחלה בלבד');
  eq(snippet.children.filter(c => c.tagName === 'MARK').map(c => c.textContent), ['מיגרציה'], 'ההדגשה בקטע');
});

check('שרשור סגור מסומן "סגור"', () => {
  const li = renderResult(hit({ thread_match: { thread_id: 't1', status: 'resolved', snippet: 'x',
    snippet_cut_start: false, snippet_cut_end: true } }), 'x');
  const box = byClass(li, 'notes-search-thread')[0];
  eq(box.getAttribute('data-testid'), 'notes-search-thread-resolved', 'המצב');
  eq(byClass(box, 'notes-search-thread-label')[0].textContent, 'שרשור · סגור', 'התווית');
  eq(byClass(box, 'notes-search-thread-snippet')[0].textContent, 'x…', 'נחתך בסוף בלבד');
});

check('סטטוס שאינו פתוח ואינו סגור אינו מוצג כפתוח', () => {
  // השרת מחזיר ``null`` על סטטוס שלא נכתב ב-``note_threads`` — "לא ידוע". העמוד אינו ממציא "פתוח".
  for (const status of [null, 'weird', undefined]) {
    const box = byClass(renderResult(hit({ thread_match: { thread_id: 't1', status, snippet: 'x' } }), 'x'),
      'notes-search-thread')[0];
    eq(box.getAttribute('data-testid'), 'notes-search-thread-unknown', String(status));
    eq(byClass(box, 'notes-search-thread-label')[0].textContent, 'שרשור', 'בלי טענה על פתוח או סגור');
  }
});

check('פתק שנמצא גם בגוף וגם בתגובה מציג את שניהם', () => {
  const li = renderResult(hit({ preview: 'מיגרציה בגוף', thread_match: { thread_id: 't1', status: 'open',
    snippet: 'וגם מיגרציה בתגובה' } }), 'מיגרציה');
  eq(byClass(li, 'notes-search-preview')[0].textContent, 'מיגרציה בגוף…', 'התצוגה המקדימה כרגיל');
  eq(byClass(li, 'notes-search-thread').length, 1, 'והשרשור מתחתיה');
});

check('thread_match שאינו בצורה הצפויה אינו מוצג', () => {
  // U3: ערך מהשרת נבדק בטיפוס שלו. ``null`` הוא "לא נמצא בתגובה"; כל צורה אחרת — לא מוצגת, ולא נופלת.
  for (const bad of [null, 'שרשור', 7, {}, { snippet: 5 }, []]) {
    eq(byClass(renderResult(hit({ thread_match: bad }), 'x'), 'notes-search-thread').length, 0, JSON.stringify(bad));
  }
});

check('הקישור של התוצאה הוא מה שהשרת בנה, כולל השרשור', () => {
  const li = renderResult(hit({ url: '/note/n1?thread=t1', thread_match: { thread_id: 't1', status: 'open',
    snippet: 'x' } }), 'x');
  eq(li.children[0].href, '/note/n1?thread=t1', 'href');
});

check('שורת הסיכום אומרת כשהתגובות שבשרשורים לא נבדקו', () => {
  eq(summaryText({}, 2), 'נמצאו 2 פתקים.', 'המצב התקין');
  eq(summaryText({ truncated: true }, 30), 'מוצגים 30 פתקים ראשונים — יש עוד.', 'חתוך');
  const note = 'לא ניתן היה לחפש הפעם בתגובות שבשרשורים, ולכן התוצאות לפי השם והגוף בלבד.';
  eq(summaryText({ threads_unavailable: true }, 2), 'נמצאו 2 פתקים. ' + note, 'עם תוצאות');
  eq(summaryText({ threads_unavailable: true }, 0), 'לא נמצאו פתקים. ' + note, 'ובלי תוצאות — שם זה הכי חשוב');
  eq(summaryText({ threads_unavailable: 'true' }, 2), 'נמצאו 2 פתקים.', 'רק true מהשרת');
});

console.log(`${passed} עברו, ${failed} נכשלו`);
process.exit(failed === 0 ? 0 : 1);
