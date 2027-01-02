/**
 * טסטים ל-webapp/static/js/sticky-notes.js — הפרמטריזציה ליעד (קובץ מול לוח).
 *
 * הרצה:  node tests/sticky-notes-target.test.js
 * (אין ברפו runner ל-JS, ולכן הקובץ עצמאי ומחזיר קוד יציאה 1 בכישלון —
 *  אותה תבנית כמו tests/md-anchors.test.js.)
 *
 * מה נבדק כאן: בחירת היעד ומצב המיקום, ובנוסף **מחזור החיים של המנהל** —
 * ``destroy`` שמרוקן את התור לפני שהוא מפרק, הסרת כל מאזין שנרשם (כולל
 * אלה של הגרירה ושינוי הגודל), וביטול תשובה שנחתה אחרי הפירוק. הגרירה
 * ושינוי הגודל נבדקים ברמת **רישום המאזינים** בלבד; ההתנהגות החזותית
 * שלהם דורשת DOM אמיתי ואינה נבדקת כאן.
 *
 * הדבר החשוב ביותר שהקובץ הזה מגן עליו: שהצורה ההיסטורית
 * ``new StickyNotesManager('<file_id>')`` ממשיכה להתנהג בדיוק כמו קודם.
 * md_preview.html קורא כך, ורגרסיה שם שוברת פיצ'ר קיים בפרודקשן.
 */
import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';
import MarkdownIt from 'markdown-it';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
// **מנוע התצוגה של הפתק נטען לפני המודול, כמו בכל תבנית** (``sticky-md-render.js``): המודול קורא
// ממנו את העזרים ואת הפרסר בטעינה, ובלעדיו הוא נעצר ב-``TypeError`` לפני שהוא מגדיר משהו.
const ENGINE_PATH = path.join(__dirname, '..', 'webapp', 'static', 'js', 'sticky-md-render.js');
// ואחריו הנייר של הפתק — הפלטה, הבורר וההתפוררות (``utils/note-paper.js``) — שהמודול קורא ממנו בטעינה באותה צורה.
const NOTE_PAPER_PATH = path.join(__dirname, '..', 'webapp', 'static', 'js', 'utils', 'note-paper.js');
const MODULE_PATH = path.join(__dirname, '..', 'webapp', 'static', 'js', 'sticky-notes.js');
// **המטא-דאטה של סוגי האלרט נטענת לפני המודול, בדיוק כמו בתבניות.**
// ``_containerSpec`` קורא את ``window.ADMONITION_TITLES`` ואת
// ``window.DETAILS_DEFAULT_TITLE`` כדי לדעת מהו סוג מוכר,
// ובלי הטעינה כאן אף אלרט לא היה מזוהה וכל הבדיקות עליו היו נכשלות — או
// גרוע מכך, עוברות מהסיבה הלא נכונה אילו היו בודקות רק שהשורה נשארה טקסט.
const ADMONITION_PATH = path.join(__dirname, '..', 'webapp', 'static', 'js', 'admonition-icons.js');
// **וגם זיהוי העברית נטען לפני המודול, מאותה סיבה בדיוק.**
// ``_appendCodeBlock`` קורא את ``window.RtlCode`` כדי להחליט אם בלוק קוד
// בלי תג שפה מיושר לימין. בלי הטעינה כאן הוא היה נופל למסלול "אין
// יכולת", וכל בדיקת RTL הייתה מאשרת "לא התהפך" בלי שום קשר לקוד —
// כלומר עוברת מהסיבה הלא נכונה, ולא מסוגלת ליפול.
const RTL_CODE_PATH = path.join(__dirname, '..', 'webapp', 'static', 'js', 'utils', 'rtl-code.js');
// **וגם הזיהוי של הערות ומחרוזות בקוד (``window.CodeTokens``), מאותה סיבה.** בלעדיו כל בלוק קוד כאן היה נבנה במסלול של "הקובץ
// לא נטען", בלי עטיפה לעברית, וההשוואות בין הפתק, התגובות והתצוגה לקריאה בלבד היו מסכימות בלי לבדוק אותה.
const CODE_TOKENS_PATH = path.join(__dirname, '..', 'webapp', 'static', 'js', 'code_tokens.bundle.js');
// ``rtl-code.js`` קורא ממנו את הפירוק של שם קובץ עברי (``FileName.parts``), ולכן הוא נטען לפניו — כמו ב-``<head>`` של ``base.html``.
const FILE_NAME_PATH = path.join(__dirname, '..', 'webapp', 'static', 'js', 'utils', 'file-name.js');
// **וגם מודול ההדגשה, מאותה סיבה.** כפתור החיפוש שבכותרת נקבע לפי
// ``window.TextHighlight``: בלי הטעינה כאן כל פתק היה נבנה עם כפתור מושבת
// ("המודול לא נטען"), וכל בדיקה על מצב הכפתור הייתה בודקת את מסלול
// היעדר-היכולת במקום את הכלל.
const TEXT_HIGHLIGHT_PATH = path.join(__dirname, '..', 'webapp', 'static', 'js', 'utils', 'text-highlight.js');

// **תקרת התוכן של השרת — מהמקור, ולא מוקלדת כאן.** בייצור התבנית מזריקה אותה ל-``window.STICKY_NOTE_MAX_CHARS``
// מ-``sticky_notes_target.MAX_NOTE_CHARS``, ולכן כאן היא נקראת מאותה שורה. עד נובמבר 2026 טסטי האורך הקלידו
// מספר משלהם — עותק שני של התקרה, שהיה נשאר מאחור בכל הגדלה שלה.
const SERVER_MAX_NOTE_CHARS = Number(/^MAX_NOTE_CHARS\s*=\s*([\d_]+)/m
  .exec(fs.readFileSync(path.join(__dirname, '..', 'sticky_notes_target.py'), 'utf8'))[1].replace(/_/g, ''));

/** DOM מינימלי — רק מה ש-``_init`` נוגע בו לפני שהוא נכשל בשקט. */
//: הכתובת שממנה העמוד "טען" את המודול בסנדבוקס — כמו בייצור, עם ``?v=`` של הגרסה. ממנה המודול גוזר
//: כתובות של קבצים סטטיים (``staticAssetUrl``), ובלעדיה כל אייקון מקובץ היה נעדר בבדיקות.
const TEST_SCRIPT_SRC = 'http://notes.test/static/js/sticky-notes.js?v=test-version';

/**
 * ``opts.currentScript`` — התגית שהמודול רואה ב-``document.currentScript`` בזמן ההרצה; ברירת המחדל
 * היא תגית עם ``TEST_SCRIPT_SRC``, ו-``null`` מדמה סקריפט מוטמע.
 */
function makeSandbox(opts = {}) {
  // רישום **זהות** המאזינים שהוסרו, ולא רק ספירה. מונה גלובלי היה משותף
  // לכל המנהלים שנוצרים בקובץ הזה (סנדבוקס אחד, ``window``/``document``
  // משותפים), ובדיקה אסינכרונית אחת הייתה יכולה להסיט את הספירה של אחרת.
  // עם ``Set`` של הפונקציות עצמן, כל בדיקה שואלת רק על המאזינים שלה.
  //
  // **כל אלמנט נספר, לא רק window/document:** המנהל רושם מאזין גם על
  // הקונטיינר (גלילה פנימית בדפדפן הריפו), ויעד שאינו נספר היה מדווח על
  // מאזין שלא הוסר — כשל רפאים.
  const listenerLedger = { added: 0, removed: 0, removedFns: new Set() };
  const tracking = () => ({
    addEventListener() { listenerLedger.added += 1; },
    removeEventListener(_type, fn) { listenerLedger.removed += 1; listenerLedger.removedFns.add(fn); },
  });
  const el = () => ({
    style: {}, dataset: {}, classList: { add() {}, remove() {}, contains: () => false },
    appendChild() {}, ...tracking(), querySelectorAll: () => [], querySelector: () => null,
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 0, height: 0 }),
    setAttribute() {}, getAttribute: () => null,
  });
  const body = el();
  const mdContent = el();
  const sandbox = {
    console,
    __listeners: listenerLedger,
    document: {
      body,
      // מחזיר אלמנט אמיתי, אחרת הבדיקה על _anchorHost לא יכולה להיכשל
      getElementById: (id) => (id === 'md-content' ? mdContent : null),
      createElement: () => el(),
      // ראו ההסבר ב-``sticky-notes-size-intent.test.js``.
      createElementNS: () => el(),
      ...tracking(),
      querySelectorAll: () => [],
      // ``_setTitleEditing`` מקזז ``document.activeElement === input`` לפני
      // שהוא קורא ל-``blur``. בלי החשיפה הזו התנאי לעולם אינו מתקיים,
      // הענף לא רץ באף בדיקה, ומחיקתו הייתה עוברת בשקט.
      get activeElement() { return sandbox.__focused || null; },
      currentScript: ('currentScript' in opts) ? opts.currentScript : { src: TEST_SCRIPT_SRC },
    },
    // ``URL`` אינו חלק מ-ECMAScript, ולכן אינו קיים בהקשר של ``vm`` בלי שמעבירים אותו.
    URL,
    // **וגם ``TextEncoder`` — מאותה סיבה.** ``sendSaveRequest`` מודד בו את גוף השמירה כדי להחליט על ``keepalive``,
    // ובלעדיו כל שמירה בסנדבוקס הייתה יוצאת רגילה — מסלול שבדפדפן קורה רק לגוף שאינו נכנס במכסה. של node, לפי
    // אותו מפרט (WHATWG Encoding).
    TextEncoder,
    window: {
      ...tracking(),
      innerWidth: 1024,
      innerHeight: 768,
      matchMedia: () => ({ matches: false }),
      location: { search: '', hash: '' },
    },
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    fetch: async () => ({ json: async () => ({ ok: true, notes: [] }) }),
    // ``_reflowWithinViewport`` בודק ``instanceof HTMLElement``. בלי
    // ההגדרה כאן הוא זרק ``ReferenceError`` שנבלע ב-try/catch של
    // ``_applyPositionMode`` — כלומר חלק מהפונקציה לא רץ, בשקט.
    HTMLElement: function HTMLElement() {},
    // ``_surfaceReach`` קורא את הכיוון של הגולל מה-CSS המחושב, כמו בדפדפן,
    // שבו ``getComputedStyle`` הוא מתודה של ``window`` (MDN,
    // ‏Window.getComputedStyle). בלי ההגדרה כאן אותו ``ReferenceError``
    // נבלע באותו try/catch, וענף הטווח לא רץ. אלמנט מדומה מצהיר על כיוון
    // ב-``__dir``.
    getComputedStyle: (node) => ({ direction: (node && node.__dir) || 'ltr' }),
    setTimeout, clearTimeout, setInterval, clearInterval,
    MutationObserver: undefined, ResizeObserver: undefined,
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(ADMONITION_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(FILE_NAME_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(RTL_CODE_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(TEXT_HIGHLIGHT_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(CODE_TOKENS_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(ENGINE_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(NOTE_PAPER_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(MODULE_PATH, 'utf8'), sandbox);
  return sandbox;
}

const sandbox = makeSandbox();
const StickyNotesManager = sandbox.window.StickyNotesManager;

let passed = 0;
let failed = 0;

// בדיקה אסינכרונית שנכשלת מחזירה promise דחוי, וגרסה סינכרונית של
// ``check`` הייתה סופרת אותה כ"עברה" ומדפיסה אזהרת unhandled rejection.
// לכן התור מצטבר ומוצה בסוף הקובץ.
const pending = [];

function check(name, fn) {
  try {
    const out = fn();
    if (out && typeof out.then === 'function') {
      pending.push(out.then(
        () => { passed += 1; },
        (err) => { failed += 1; console.error(`✗ ${name}\n    ${err && err.message}`); },
      ));
      return;
    }
    passed += 1;
  } catch (err) {
    failed += 1;
    console.error(`✗ ${name}\n    ${err && err.message}`);
  }
}

function eq(actual, expected, what) {
  if (actual !== expected) {
    // ``JSON.stringify`` על צומת DOM מדומה קורס על ``parentNode`` המעגלי,
    // וההודעה שהייתה יוצאת מתארת את הקריסה ולא את הכשל שנבדק.
    const show = (v) => {
      try { return JSON.stringify(v); } catch (_) { return String(v && v.tagName || v); }
    };
    throw new Error(`${what || ''} — ציפיתי ל-${show(expected)}, קיבלתי ${show(actual)}`);
  }
}

// -- תאימות לאחור: הצורה ההיסטורית --

check('מחרוזת נקראת כמזהה קובץ', () => {
  const m = new StickyNotesManager('abc123');
  eq(m.fileId, 'abc123', 'fileId');
  eq(m.boardId, null, 'boardId');
  eq(m._scopeUrl, '/api/sticky-notes/abc123', 'scopeUrl');
  eq(m.container, sandbox.document.body, 'container');
});

check('מפתח הקאש של קובץ לא השתנה', () => {
  const m = new StickyNotesManager('abc123');
  eq(m._cacheKey, 'sticky-notes:abc123');
});

// -- לוח --

check('אובייקט עם board נקרא כלוח', () => {
  const m = new StickyNotesManager({ board: 'b1' });
  eq(m.boardId, 'b1', 'boardId');
  eq(m.fileId, null, 'fileId');
  eq(m._scopeUrl, '/api/sticky-notes/board/b1', 'scopeUrl');
});

check('מפתח הקאש של לוח נפרד מזה של קובץ', () => {
  // בלי ההפרדה, לוח וקובץ עם אותה מחרוזת מזהה היו מרנדרים זה את הפתקים של זה
  const board = new StickyNotesManager({ board: 'same' });
  const file = new StickyNotesManager('same');
  eq(board._cacheKey, 'sticky-notes:board:same');
  eq(file._cacheKey, 'sticky-notes:same');
  if (board._cacheKey === file._cacheKey) throw new Error('מפתחות הקאש התנגשו');
});

check('פתק קובץ מקבל את #md-content כמקור עוגנים', () => {
  // רגרסיה אמיתית: החלפה גורפת של getElementById פגעה גם בשורת
  // הקונסטרקטור, ו-_anchorHost יצא undefined — כלומר כל מסלול העיגון
  // בפתקי קובץ מנוטרל, בשקט. ה-sandbox כאן מחזיר אלמנט אמיתי ל-md-content.
  const m = new StickyNotesManager('f1');
  if (m._anchorHost === undefined) throw new Error('_anchorHost הוא undefined');
  eq(m._hasAnchorHost, true, '_hasAnchorHost');
});

check('לוח מקבל anchorHost ריק במפורש', () => {
  const m = new StickyNotesManager({ board: 'b1', anchorHost: null });
  eq(m._hasAnchorHost, false);
});

check('הקונטיינר של לוח אינו ה-body', () => {
  const surface = { appendChild() {}, querySelectorAll: () => [] };
  const m = new StickyNotesManager({ board: 'b1', container: surface });
  eq(m.container, surface);
});

check('יעד חסר נכשל מיד ולא בשקט', () => {
  let threw = false;
  try { new StickyNotesManager({}); } catch (_) { threw = true; }
  if (!threw) throw new Error('ציפיתי לחריגה כשאין file ואין board');
});

// -- _resolveMode --

const fileMgr = new StickyNotesManager('f1');
const boardMgr = new StickyNotesManager({ board: 'b1' });
const mdMgr = new StickyNotesManager({ board: 'md-tests' });  // מארקדאון דלוק

// **מוקש בהארנס, ולא בקוד הנבדק.**
//
// הבנאי יורה ``_init() → loadNotes()`` ברקע, וכשהיא נפתרת היא קוראת
// ``_clearAllNotes()`` — כלומר **כל פתק שנרשם ידנית ב-``notes`` נמחק
// ב-microtask הראשון**. כל הבדיקות עד היום היו סינכרוניות ורצו לפני
// הרגע הזה, ולכן לא הרגישו. הראשונה שהוסיפה ``await`` נפלה על מפה ריקה,
// ובלי הבדיקה הזו כל בדיקה אסינכרונית עתידית הייתה משקרת באותו אופן.
//
// ממתינים כאן, פעם אחת, עד שהטעינה ברקע מסיימת.
await new Promise((resolve) => setTimeout(resolve, 0));

check('סנטינל הנעיצה ממופה ל-surface', () => {
  eq(fileMgr._resolveMode({ anchor_id: '__pinned__' }), 'surface');
});

check('סנטינל הציפה ממופה ל-screen', () => {
  eq(fileMgr._resolveMode({ anchor_id: '__floating__' }), 'screen');
});

check('פתק בלי שום סימון הוא screen', () => {
  eq(fileMgr._resolveMode({}), 'screen');
});

check('שורת מקור ממפה ל-anchored — רק בקובץ', () => {
  eq(fileMgr._resolveMode({ line_start: 12 }), 'anchored', 'קובץ');
  // בלוח אין שורות מקור, ולכן אין מצב anchored בכלל. בלי זה, כל מחרוזת
  // שתזלוג ל-anchor_id הייתה מעבירה את הפתק למצב שבו ה-top מחושב מול
  // עוגן שאינו קיים — פתק שנעלם.
  eq(boardMgr._resolveMode({ line_start: 12 }), 'screen', 'לוח');
});

check('עוגן טקסטואלי ממפה ל-anchored רק בקובץ', () => {
  eq(fileMgr._resolveMode({ anchor_id: 'some-heading' }), 'anchored', 'קובץ');
  eq(boardMgr._resolveMode({ anchor_id: 'some-heading' }), 'screen', 'לוח');
});

check('שדה mode מנצח את הסנטינלים', () => {
  eq(boardMgr._resolveMode({ mode: 'screen', anchor_id: '__pinned__' }), 'screen');
  eq(boardMgr._resolveMode({ mode: 'surface' }), 'surface');
});

check('mode לא חוקי נופל חזרה לגזירה מהסנטינלים', () => {
  eq(boardMgr._resolveMode({ mode: 'diagonal', anchor_id: '__pinned__' }), 'surface');
});

check('anchored בלי מקור שורות יורד ל-surface', () => {
  eq(boardMgr._resolveMode({ mode: 'anchored' }), 'surface');
});


// -- צ'קבוקסים: תצוגת התוכן --
//
// הזרימה המלאה (fetch, אימות, חזרה אחורה) נבדקת בפייתון ב-
// tests/test_sticky_notes_tasks.py, כי שם היא באמת נכתבת למסד. כאן נבדק
// מה שחי בדפדפן: מה ``_syncTaskView`` מרנדר, ומה הוא **לא** נוגע בו.
//
// למה DOM מדומה ולא בדיקת פונקציית עזר טהורה: הגרסה הקודמת בדקה
// ``_parseTasks``, שהחזירה רק את שורות המשימה. היא עברה בהצלחה בזמן
// שהתצוגה הסתירה 400 שורות טקסט — כי היא בדקה את המסננת, לא את מה
// שהמשתמש רואה. הבדיקה חייבת לגעת במה שנשבר.

/** DOM מינימלי — בדיוק מה ש-``_syncTaskView`` ו-``_enterEditAt`` נוגעים בו. */
class FakeEl {
  constructor(tag) {
    this.tagName = tag; this.children = []; this.dataset = {}; this.style = {};
    this.hidden = false; this._text = ''; this._attrs = {}; this._classes = new Set();
    this.classList = {
      add: (...c) => c.forEach((x) => this._classes.add(x)),
      // כמה מחלקות בקריאה אחת, כמו ``add`` וכמו ``DOMTokenList.remove`` בדפדפן.
      // בלי זה ``remove('a', 'b')`` מסיר כאן את הראשונה בלבד, ובדיקה שמצפה
      // שהשתיים ירדו נכשלת על קוד תקין.
      remove: (...c) => c.forEach((x) => this._classes.delete(x)),
      contains: (c) => this._classes.has(c),
      toggle: (c, on) => { if (on) this._classes.add(c); else this._classes.delete(c); },
    };
  }
  set className(v) { this._classes = new Set(String(v || '').split(/\s+/).filter(Boolean)); }
  get className() { return [...this._classes].join(' '); }
  // **``value`` כמו בדפדפן: תכונה של אב-הטיפוס, מעל ערך פנימי** (``_value``). בדפדפן קוד של העמוד כותב לשדה דרך התכונה,
  // והדפדפן עצמו — כשהוא מחזיר לשדות ערכים מעמוד קודם — כותב לערך הפנימי בלי לעבור בה ובלי ``input``. הקוד עוטף את
  // התכונה על האלמנט (``trackFieldValue``), ולכן ההבדל הזה הוא מה שהבדיקות צריכות כדי לחקות את הדפדפן: ``el.value = x``
  // היא השמה של העמוד, ו-``browserWrites(el, x)`` היא כתיבה של הדפדפן. הערך אינו מומר למחרוזת — כמו התכונה הסתמית שהייתה כאן.
  get value() { return this._value; }
  set value(v) { this._value = v; }
  appendChild(c) { this.children.push(c); c.parentNode = this; return c; }
  // ``Element.remove`` קיים בכל דפדפן, והקוד קורא לו מאחורי guard. בלי
  // מימוש כאן ה-guard מדלג בשקט, והבדיקה "החיווי נעלם" עוברת סתם.
  remove() {
    const p = this.parentNode;
    if (p) { p.children = p.children.filter((c) => c !== this); this.parentNode = null; }
  }
  // ``innerHTML`` קיים בכל דפדפן, ו-``_appendAlertIcon`` משתמש בו — פעם
  // אחת, על ``span`` ייעודי לאייקון SVG סטטי. בלי מימוש כאן ההשמה הייתה
  // נוחתת על תכונה סתמית, והבדיקה "האייקון נכנס" הייתה עוברת סתם — אותה
  // מלכודת של ``remove``/``blur`` בסבבים קודמים. הוא נשמר בנפרד מ-
  // ``_text`` בכוונה, כדי שבדיקה תוכל להבדיל בין "נכתב כ-HTML" לבין
  // "נכתב כטקסט" — וזו בדיוק ההבחנה שהבדיקה על הכותרת המותאמת עושה.
  set innerHTML(v) { this.children = []; this._html = String(v == null ? '' : v); }
  get innerHTML() { return this._html == null ? '' : this._html; }
  set textContent(v) { this.children = []; this._text = String(v); }
  get textContent() { return this.children.length ? this.children.map((c) => c.textContent).join('') : this._text; }
  setAttribute(k, v) { this._attrs[k] = String(v); }
  getAttribute(k) { return k in this._attrs ? this._attrs[k] : null; }
  // ``removeAttribute``, ``select`` ו-``blur`` קיימים בכל דפדפן, והקוד
  // קורא להם מאחורי guard. בלי מימוש כאן ה-guard מדלג בשקט והבדיקה
  // עוברת סתם — בדיוק כמו שקרה עם ``remove`` בסבב קודם.
  removeAttribute(k) { delete this._attrs[k]; }
  hasAttribute(k) { return k in this._attrs; }
  // **המאזינים נרשמים ולא נבלעים.** ``addEventListener`` ריק הוא בדיוק
  // המלכודת של ``remove``/``blur``/``createTextNode`` בסבבים קודמים:
  // הכפתור נבנה, המאזין "נרשם", ובדיקה שמנסה ללחוץ עליו לא יכולה
  // אפילו להיכשל — אין על מה ללחוץ. כאן הם נשמרים לפי סוג אירוע,
  // והאחרון גובר, כמו שקורא בודד בדפדפן. ה-``opts`` נשמרים לצידם, כדי
  // שבדיקה תוכל לשאול גם **איך** מאזין נרשם — למשל בשלב הלכידה.
  addEventListener(type, fn, opts) {
    (this._listeners || (this._listeners = {}))[type] = fn;
    (this._listenerOpts || (this._listenerOpts = {}))[type] = opts;
    const all = this._allListeners || (this._allListeners = {});
    (all[type] || (all[type] = [])).push(fn);
  }
  // **כל המאזינים לסוג, בסדר הרישום — כמו שהדפדפן מריץ אותם.** ``_listeners`` שומר רק את האחרון,
  // ולשדה ההקלדה יש שני מאזינים ל-``focus`` ושניים ל-``blur`` (בניית התצוגה ומצב העריכה; השמירה);
  // בדיקה שקוראת רק לאחרון הייתה מדלגת על הראשון בשקט.
  _fire(type, ev) {
    for (const fn of ((this._allListeners || {})[type] || [])) fn(ev);
  }
  focus() { FakeEl.focused = this; sandbox.__focused = this; }
  blur() {
    if (FakeEl.focused === this) FakeEl.focused = null;
    if (sandbox.__focused === this) sandbox.__focused = null;
  }
  select() { this._selected = true; }
  _matches(sel) {
    // תומך ב-``.class``, ב-``tag``, וב-``tag.class`` מורכב — הקוד משתמש
    // ב-``closest('a.sticky-md-link')``, ובלי זה הבדיקה עברה מהסיבה הלא
    // נכונה (או נפלה) על סלקטור שהסטאב לא הבין. **ורשימה עם פסיק** — כמו בדפדפן,
    // אחת מהן מספיקה (``closest('.sticky-stamp-title, .sticky-stamp-ring')``).
    if (sel.includes(',')) return sel.split(',').some((part) => this._matches(part.trim()));
    if (sel.startsWith('.')) return this._classes.has(sel.slice(1));
    const dot = sel.indexOf('.');
    if (dot > 0) {
      const tag = sel.slice(0, dot), cls = sel.slice(dot + 1);
      return this.tagName === tag && this._classes.has(cls);
    }
    return this.tagName === sel;
  }
  // ``closest`` אמיתי שמטפס דרך ``parentNode``, כמו בדפדפן.
  closest(sel) {
    let node = this;
    while (node) {
      if (node._matches && node._matches(sel)) return node;
      node = node.parentNode || null;
    }
    return null;
  }
  querySelector(sel) {
    for (const c of this.children) {
      if (c._matches(sel)) return c;
      const deep = c.querySelector(sel);
      if (deep) return deep;
    }
    return null;
  }
  querySelectorAll(sel) {
    const out = [];
    for (const c of this.children) { if (c._matches(sel)) out.push(c); out.push(...c.querySelectorAll(sel)); }
    return out;
  }
  getBoundingClientRect() { return { left: 0, top: 0, width: 0, height: 0 }; }
}

sandbox.document.createElement = (tag) => new FakeEl(tag);
// גם ``createElementNS``, ומאותו מפעל בדיוק: שתי מתודות שבונות אלמנטים
// אך מחזירות דמויות שונות היו נותנות לעץ אחד שני סוגי אלמנטים, ובדיקה
// שנוגעת באייקון של הכפתור הצף הייתה מקבלת התנהגות שאינה תואמת לשאר העץ.
sandbox.document.createElementNS = (_ns, tag) => new FakeEl(tag);
// ``_appendInline`` בונה טקסט עם ``createTextNode``. בלי מימוש כאן,
// רינדור המארקדאון נכשל בשקט (עטוף ב-try/catch) והבדיקות היו עוברות
// על התנהגות שבורה — אותה מלכודת של ``remove``/``blur`` בסבבים קודמים.
sandbox.document.createTextNode = (t) => ({
  nodeType: 3, textContent: String(t == null ? '' : t),
  _matches: () => false, querySelector: () => null, querySelectorAll: () => [],
});

/** פתק מדומה עם טקסטריה ותצוגה, כמו ש-``_renderNote`` בונה. */
function makeNote(content) {
  const el = new FakeEl('div');
  el.className = 'sticky-note';
  const ta = new FakeEl('textarea');
  ta.className = 'sticky-note-content';
  ta.value = content;
  const view = new FakeEl('div');
  view.className = 'sticky-note-tasks';
  el.appendChild(ta);
  el.appendChild(view);
  return { el, ta, view };
}

const CONTENT = 'כותרת\n- [ ] אחת\nשורת טקסט\n- פריט רגיל\n- [x] שתיים';

check('תצוגה: **כל** השורות מרונדרות, לא רק המשימות', () => {
  // זה הבאג שמחק 400 שורות מהמסך. הגרסה הקודמת הייתה מרנדרת 2.
  const { el, view } = makeNote(CONTENT);
  fileMgr._syncTaskView(el);
  eq(view.children.length, 5, 'מספר השורות');
});

check('תצוגה: טקסט שאינו משימה נשאר גלוי', () => {
  const { el, view } = makeNote(CONTENT);
  fileMgr._syncTaskView(el);
  eq(view.textContent.includes('שורת טקסט'), true, 'טקסט חופשי');
  eq(view.textContent.includes('פריט רגיל'), true, 'פריט רשימה — התוכן, בלי הסימן שהפך לתבליט');
});

check('תצוגה: הסידור נספר על שורות משימה בלבד', () => {
  // הסידור הוא מה שנשלח לשרת. ספירה על כל השורות הייתה מסמנת שורה אחרת.
  const { el, view } = makeNote(CONTENT);
  fileMgr._syncTaskView(el);
  const boxes = view.querySelectorAll('.sticky-task-box');
  eq(boxes.length, 2, 'מספר תיבות');
  eq(boxes[0].dataset.taskIndex, '0');
  eq(boxes[1].dataset.taskIndex, '1');
  eq(boxes[1].checked, true, '[x] מסומנת');
});

check('תצוגה: לכל תיבה שם לקורא מסך — הטקסט המוצג שלה', () => {
  const { el, view } = makeNote('- [ ] לקנות חלב\n- [x] **חשוב**');
  fileMgr._syncTaskView(el);
  const boxes = view.querySelectorAll('.sticky-task-box');
  eq(boxes[0].getAttribute('aria-label'), 'לקנות חלב');
  eq(boxes[1].getAttribute('aria-label'), view.querySelectorAll('.sticky-task-text')[1].textContent, 'בדיוק מה שמוצג לידה');
  const empty = makeNote('- [ ] \n- [ ] חלב');
  fileMgr._syncTaskView(empty.el);
  eq(empty.view.querySelectorAll('.sticky-task-box')[0].getAttribute('aria-label'), 'משימה', 'ומשימה ריקה לא נשארת בלי שם');
});

check('תצוגה: X גדולה נחשבת מסומנת', () => {
  const { el, view } = makeNote('- [X] בוצע');
  fileMgr._syncTaskView(el);
  eq(view.querySelectorAll('.sticky-task-box')[0].checked, true);
});

check('תצוגה: תוכן בלי משימות משאיר את הטקסטריה גלויה', () => {
  // זה מה ששומר על פתק רגיל בדיוק כפי שהיה
  const { el, ta, view } = makeNote('סתם טקסט');
  fileMgr._syncTaskView(el);
  eq(view.hidden, true, 'התצוגה מוסתרת');
  eq(ta.hidden, false, 'הטקסטריה גלויה');
});

check('רינדור הוא חד-כיווני: התוכן לא נכתב מהתצוגה', () => {
  // **החוק שמעל כל השאר.** ``content → HTML``, לעולם לא חזרה. היחידים
  // שרשאים לכתוב ל-content הם הטקסטריה וראוט ``/task``.
  const { el, ta } = makeNote(CONTENT);
  const before = ta.value;
  const saves = [];
  const realQueue = fileMgr._queueSave;
  fileMgr._queueSave = (...a) => { saves.push(a); };
  try {
    fileMgr._syncTaskView(el);
    fileMgr._syncTaskView(el, { editing: true });
    fileMgr._syncTaskView(el);
  } finally {
    fileMgr._queueSave = realQueue;
  }
  eq(ta.value, before, 'התוכן לא השתנה');
  eq(saves.length, 0, 'לא נשלחה שום שמירה');
});

check('חזרה לעריכה: הסמן נוחת בתחילת השורה שנלחצה', () => {
  // בלי זה התצוגה היא דלת חד-כיוונית — אי אפשר להוסיף או למחוק מלל
  const { el, ta, view } = makeNote(CONTENT);
  fileMgr._syncTaskView(el);
  const row = view.children[2];              // 'שורת טקסט'
  fileMgr._enterEditAt(el, parseInt(row.dataset.charOffset, 10));
  eq(ta.hidden, false, 'הטקסטריה חזרה');
  eq(FakeEl.focused, ta, 'הפוקוס עבר לטקסטריה');
  eq(CONTENT.slice(ta.selectionStart, ta.selectionStart + 4), 'שורת', 'מיקום הסמן');
});

check('אורך: התקרה מגיעה מהשרת, לא מוקלדת בלקוח', () => {
  // בלי ערך מהשרת אין מספר להשוות אליו — ואז לא מזהירים, במקום להזהיר
  // לפי מספר שאולי כבר לא נכון.
  const { el } = makeNote('קצר');
  sandbox.window.STICKY_NOTE_MAX_CHARS = undefined;
  eq(fileMgr._checkContentLength(el, 'א'.repeat(999999)), false, 'אין תקרה ידועה');
  eq(el.querySelector('.sticky-note-warn'), null, 'אין חיווי');
});

check('אורך: בדיוק בגבול מתקבל, ומעליו מוצג חיווי', () => {
  const cap = SERVER_MAX_NOTE_CHARS;
  sandbox.window.STICKY_NOTE_MAX_CHARS = cap;
  const { el } = makeNote('קצר');

  eq(fileMgr._checkContentLength(el, 'קצר'), false, 'תוכן קצר');
  eq(el.querySelector('.sticky-note-warn'), null, 'אין חיווי');

  // הגבול עצמו חוקי — off-by-one כאן פוסל תוכן תקין
  eq(fileMgr._checkContentLength(el, 'א'.repeat(cap)), false, 'בדיוק בגבול');
  eq(el.querySelector('.sticky-note-warn'), null, 'אין חיווי בגבול');

  eq(fileMgr._checkContentLength(el, 'א'.repeat(cap + 1)), true, 'תו אחד מעל');
  const warn = el.querySelector('.sticky-note-warn');
  eq(warn !== null, true, 'יש חיווי');
  eq(warn.textContent.includes(String(cap + 1)), true, 'החיווי מציין את האורך בפועל');
  eq(warn.textContent.includes(String(cap)), true, 'והתקרה שהשרת נתן');
});

check('אורך: החיווי מתנקה כשחוזרים מתחת לתקרה', () => {
  // כשל שנשאר על המסך אחרי שתוקן משקר בדיוק כמו כשל שלא הוצג
  const cap = SERVER_MAX_NOTE_CHARS;
  sandbox.window.STICKY_NOTE_MAX_CHARS = cap;
  const { el } = makeNote('קצר');

  fileMgr._checkContentLength(el, 'א'.repeat(cap + 1));
  eq(el.querySelector('.sticky-note-warn') !== null, true, 'החיווי הופיע');
  eq(el.classList.contains('has-length-error'), true, 'קלאס השגיאה נוסף');

  eq(fileMgr._checkContentLength(el, 'א'.repeat(100)), false, 'שוב מתחת לתקרה');
  eq(el.querySelector('.sticky-note-warn'), null, 'החיווי נעלם');
  eq(el.classList.contains('has-length-error'), false, 'קלאס השגיאה הוסר');
});

check('אורך: אימוג\'י נספר כמו בפייתון, לא כיחידות UTF-16', () => {
  // ``String.length`` סופר יחידות UTF-16 והשרת סופר תווי Unicode. בלי
  // ההתאמה, אימוג'ים בחצי מהתקרה ועוד אחד קיבלו אזהרה על תוכן שהשרת מקבל — פי שניים.
  const cap = SERVER_MAX_NOTE_CHARS;
  sandbox.window.STICKY_NOTE_MAX_CHARS = cap;
  const { el } = makeNote('קצר');
  const half = Math.floor(cap / 2) + 1;
  const emoji = '🙂'.repeat(half);          // יותר יחידות UTF-16 מהתקרה, ופחות תווים ממנה
  eq(emoji.length > cap && half <= cap, true, 'בקרת שפיות: הקלט מבדיל בין שתי הספירות');

  eq(fileMgr._checkContentLength(el, emoji), false, 'השרת היה מקבל, ולכן אין אזהרה');
  eq(el.querySelector('.sticky-note-warn'), null, 'אין חיווי');

  // ומעל התקרה האמיתית — כן מזהירים, עם המספר של פייתון
  eq(fileMgr._checkContentLength(el, '🙂'.repeat(cap + 1)), true, 'מעל התקרה');
  eq(el.querySelector('.sticky-note-warn').textContent.includes(String(cap + 1)), true, 'ספירת קוד-פוינטים');
});

check('אורך: הניסוח תואם לחוזה השרת — העדכון כולו נדחה', () => {
  // "מה שמעבר לא יישמר" שיקר: השרת דוחה את כל העדכון, לא חותך זנב
  const cap = SERVER_MAX_NOTE_CHARS;
  sandbox.window.STICKY_NOTE_MAX_CHARS = cap;
  const { el } = makeNote('קצר');
  fileMgr._checkContentLength(el, 'א'.repeat(cap + 1));
  const text = el.querySelector('.sticky-note-warn').textContent;
  eq(text.includes('מה שמעבר'), false, 'לא מבטיח שמירה חלקית');
  eq(text.includes('לקצר'), true, 'אומר מה לעשות');
});

check('שמירה: עריכה חדשה תוך כדי טיסה שורדת כשל', () => {
  // **אובדן תוכן שנמדד בדפדפן.** ``_flushFor`` מוציא את המטען מהתור לפני
  // שהוא ממתין לרשת. הקלדה בזמן ההמתנה יצרה רשומה חדשה, וכשל דרס אותה.
  const id = 'race1';
  // הפתק במנהל — מטען של פתק שירד מהמנהל אינו חוזר לתור (ראו את הבדיקה הבאה).
  registerNote(fileMgr, id, 'העריכה החדשה');
  try {
    fileMgr._pending.set(id, { content: 'העריכה החדשה' });
    fileMgr._restorePending(id, { content: 'המטען הישן', position: { x: 1, y: 2 } });

    const after = fileMgr._pending.get(id);
    eq(after.content, 'העריכה החדשה', 'החדש מנצח');
    eq(after.position.x, 1, 'והישן ממלא מה שחסר');
  } finally {
    fileMgr._pending.delete(id);
    fileMgr.notes.delete(id);
    if (fileMgr._saveDebounced && fileMgr._saveDebounced.cancel) fileMgr._saveDebounced.cancel();
    if (fileMgr._autoFlushTimer) { clearInterval(fileMgr._autoFlushTimer); fileMgr._autoFlushTimer = null; }
  }
});

check('שמירה: מטען של פתק שירד מהמנהל אינו חוזר לתור ואינו נשלח בלי אסימון', () => {
  // האסימון חי בבסיס של הפתק. מטען שנשאר בתור אחרי שהפתק ירד היה נשלח בלי ``prev_updated_at`` — כלומר בלי
  // בדיקת התנגשות בשרת, ודורס כל מה שהשתנה בינתיים.
  const id = 'gone1';
  fileMgr._restorePending(id, { content: 'מטען של פתק שאינו כאן' });
  eq(fileMgr._pending.has(id), false, 'כשל של שמירה אינו מחזיר לתור פתק שאינו במנהל');
  eq(fileMgr._withToken(id, { content: 'x' }), null, 'ואין מטען לשליחה בלי רשומה');
});

check('שמירה: האסימון מצורף ברגע השליחה, מהבסיס של אותו רגע — ולא נשמר בתור', () => {
  // עד נובמבר 2026 ``_queueSave`` לכד את האסימון בתור, ו-409 החזיר לתור את האסימון שבתשובה
  // (``_mergePending``) — כלומר השמירה הבאה דרסה בדיוק את מה שהשתנה בשרת. עכשיו התור אינו מחזיק
  // אסימון, ו-``_withToken`` מצרף את זה של הבסיס כשהבקשה יוצאת.
  const n = registerNote(fileMgr, 'tok1', 'טקסט');
  n.el.dataset.updatedAt = 'T0';
  fileMgr._pending.set('tok1', { content: 'טקסט חדש', prev_updated_at: 'ישן-בתור' });
  fileMgr._queueSave(n.el, { content: 'טקסט חדש יותר' });
  try {
    eq('prev_updated_at' in fileMgr._pending.get('tok1'), false, 'התור אינו מחזיק אסימון');
    eq(fileMgr._withToken('tok1', fileMgr._pending.get('tok1')).prev_updated_at, 'T0', 'האסימון של הבסיס');
    fileMgr._setNoteUpdatedAt('tok1', 'T1');
    eq(fileMgr._withToken('tok1', fileMgr._pending.get('tok1')).prev_updated_at, 'T1', 'ואחרי שהבסיס זז — החדש');
    eq(n.el.dataset.updatedAt, 'T1', 'האסימון שעל האלמנט זז יחד עם הבסיס');
  } finally {
    // התור והטיימרים — אחרת השמירה הייתה רצה ברקע של שאר הבדיקות.
    fileMgr._pending.delete('tok1');
    fileMgr.notes.delete('tok1');
    if (fileMgr._saveDebounced && fileMgr._saveDebounced.cancel) fileMgr._saveDebounced.cancel();
    if (fileMgr._autoFlushTimer) { clearInterval(fileMgr._autoFlushTimer); fileMgr._autoFlushTimer = null; }
  }
});

check('שמירה: 400 אינו חוזר לתור, 500 כן', () => {
  // הבאג: כל !ok הוחזר ל-pending, וה-auto-flush ניסה שוב לנצח. תוכן
  // שנדחה ב-400 לא הופך לתקין — זו לולאה חמה שגם מסתירה את הכשל.
  eq(fileMgr._isPermanentFailure(400), true, '400 סופי');
  eq(fileMgr._isPermanentFailure(404), true, '404 סופי');
  eq(fileMgr._isPermanentFailure(409), false, '409 חוזר לתור עד שהפיוס מכריע');
  eq(fileMgr._isPermanentFailure(429), false, '429 — לנסות שוב מאוחר יותר');
  eq(fileMgr._isPermanentFailure(500), false, '500 זמני');
  eq(fileMgr._isPermanentFailure(undefined), false, 'סטטוס לא ידוע — לא לזרוק מידע');
});

// ---------- ביטול פעולה ----------
//
// כל הבדיקות כאן רושמות את הפתק ב-``notes``, כי ``_undoState`` תלוי ב-
// ``entry.data.content`` בתור נקודת המוצא.

/** רושם פתק במנהל ומחזיר את החלקים שלו. */
function registerNote(mgr, id, content) {
  const parts = makeNote(content);
  parts.el.dataset.noteId = id;
  const undoBtn = new FakeEl('button');
  undoBtn.className = 'sticky-note-btn sticky-note-undo';
  undoBtn.disabled = true;
  parts.el.appendChild(undoBtn);
  const titleInput = new FakeEl('input');
  titleInput.className = 'sticky-note-title';
  parts.el.appendChild(titleInput);
  mgr.notes.set(id, { el: parts.el, data: { id, content } });
  return Object.assign(parts, { undoBtn, titleInput, entry: mgr.notes.get(id) });
}

check('ביטול: המשך רשימה אוטומטי נרשם למחסנית', () => {
  // ``_handleListContinuation`` כותב ל-``textarea.value`` ישירות, וכתיבה
  // תכנותית **אינה** משדרת ``input``. בלי רישום מפורש הצעד הזה היה יוצא
  // מחוץ להיסטוריה, והביטול היה מדלג עליו כאילו לא קרה.
  const n = registerNote(fileMgr, 'undo-list', '- [ ] ראשון');
  n.ta.value = '- [ ] ראשון\n- [ ] ';
  fileMgr._noteProgrammaticEdit(n.el, n.ta, '- [ ] ראשון');

  eq(fileMgr._undoState(n.el).stack.length, 1, 'צעד אחד במחסנית');
  eq(fileMgr._undoState(n.el).stack[0], '- [ ] ראשון', 'התוכן שלפני');
  eq(n.undoBtn.disabled, false, 'הכפתור פעיל');
});

check('ביטול: כתיבה תכנותית שלא שינתה דבר אינה נרשמת', () => {
  const n = registerNote(fileMgr, 'undo-noop', 'טקסט');
  fileMgr._noteProgrammaticEdit(n.el, n.ta, 'טקסט');
  eq(fileMgr._undoState(n.el).stack.length, 0, 'מחסנית ריקה');
});

check('ביטול: כפתור פעיל מיד אחרי הדבקה, לפני שהטיימר נסגר', () => {
  // התרחיש המרכזי של הפיצ'ר: בחירת-הכל ואז הדבקה בטעות. המחסנית עדיין
  // ריקה — הצילום ממתין ל-600ms של שקט — ובגרסה הקודמת הכפתור היה
  // מושבת בדיוק ברגע שבו הוא הכי נחוץ.
  const original = 'א'.repeat(750);
  const n = registerNote(fileMgr, 'undo-paste', original);
  n.ta.value = 'הדבקה קצרה';
  fileMgr._recordUndoBurst(n.el, n.ta);

  eq(fileMgr._undoState(n.el).stack.length, 0, 'המחסנית עדיין ריקה');
  eq(n.undoBtn.disabled, false, 'ובכל זאת הכפתור פעיל');

  fileMgr._undoLastChange(n.el);
  eq(n.ta.value, original, 'התוכן חזר במלואו');
  eq(n.ta.value.length, 750, 'ובאורך המקורי');
});

check('ביטול: תוכן סמכותי מהשרת מאפס את נקודת ההשוואה', () => {
  // אחרי סימון צ'קבוקס השרת מחזיר את התוכן הנכון. אם ``last`` נשאר על
  // התוכן שלפני הסימון, העריכה הבאה דוחפת אותו למחסנית — וביטול אחד היה
  // מוחק כתיבה שהשרת כבר אישר.
  const n = registerNote(fileMgr, 'undo-server', '- [ ] משימה');
  const entry = n.entry;

  // **חובה לייצר את מצב הביטול לפני התוכן מהשרת.** ``_undoState`` בונה
  // את עצמו מ-``entry.data.content``, ואם הוא נוצר רק אחרי — הוא נזרע
  // ממילא מהערך החדש והבדיקה עוברת גם בלי התיקון. נתפס במוטציה: ביטול
  // ``_resetUndoBaseline`` לא הפיל את הגרסה הראשונה של הבדיקה הזו.
  n.ta.value = '- [ ] משימה!';
  fileMgr._recordUndoBurst(n.el, n.ta);
  eq(fileMgr._undoState(n.el).last, '- [ ] משימה!', 'נקודת המוצא לפני השרת');

  fileMgr._applyServerContent(n.el, entry, '- [x] משימה', '2026-01-01T00:00:00Z');
  eq(fileMgr._undoState(n.el).last, '- [x] משימה', 'נקודת ההשוואה התעדכנה');
  eq(fileMgr._undoState(n.el).burstFrom, null, 'וההתפרצות הפתוחה נסגרה');

  // עכשיו המשתמש מקליד. מה שנשמר חייב להיות התוכן **שאחרי** הסימון.
  n.ta.value = '- [x] משימה ועוד';
  fileMgr._recordUndoBurst(n.el, n.ta);
  eq(fileMgr._undoState(n.el).burstFrom, '- [x] משימה', 'הצילום הוא מהתוכן המאושר');
});

check('ביטול: מחיקת פתק מנקה את הטיימר התלוי', () => {
  const n = registerNote(fileMgr, 'undo-timer', 'טקסט');
  n.ta.value = 'טקסט ועוד';
  fileMgr._recordUndoBurst(n.el, n.ta);
  eq(fileMgr._undoState(n.el).timer !== null, true, 'יש טיימר פתוח');

  fileMgr._clearUndoTimer(n.el);
  eq(fileMgr._undoState(n.el).timer, null, 'נוקה');
});

// ---------- שם תפוס ----------

check('שם: הסימון תלוי בקוד השגיאה, לא בכשל שמירה גנרי', () => {
  // הגרסה הקודמת הסיקה מ-``has-save-error``: כל נפילת רשת או חריגת מכסה
  // סימנה את השם כתפוס, ואילו 409 אמיתי — שאינו מסמן את המחלקה הזו —
  // לא סימן כלום. כלומר הסימון הופיע בכל מצב חוץ מהנכון.
  const n = registerNote(fileMgr, 'dup-1', 'תוכן');

  n.el.classList.add('has-save-error');       // כשל שמירה כלשהו
  fileMgr._syncTitleConflict(n.el);
  eq(n.titleInput.classList.contains('is-duplicate'), false, 'כשל גנרי אינו "שם תפוס"');

  fileMgr._markTitleConflict('dup-1', true);  // 409 duplicate_title
  eq(n.titleInput.classList.contains('is-duplicate'), true, 'ורק הקוד הספציפי מסמן');

  fileMgr._markTitleConflict('dup-1', false);
  eq(n.titleInput.classList.contains('is-duplicate'), false, 'שם חדש מנקה את הסימון');
});

check('ביטול: תוכן מהשרת שסוגר התפרצות מכבה גם את הכפתור', () => {
  // הכפתור נדלק על סמך התפרצות ממתינה. ``_resetUndoBaseline`` סוגר אותה,
  // ואם הוא לא מסנכרן — הכפתור נשאר דלוק על מחסנית ריקה, ולחיצה עליו
  // לא עושה כלום. כפתור שנראה זמין ולא עובד הוא בדיוק סוג השקר שהפיצ'ר
  // הזה נבנה כדי לא לספר.
  const n = registerNote(fileMgr, 'undo-sync', 'מקור');
  n.ta.value = 'מקור ועוד';
  fileMgr._recordUndoBurst(n.el, n.ta);
  eq(n.undoBtn.disabled, false, 'דלוק בזמן ההתפרצות');
  eq(fileMgr._undoState(n.el).stack.length, 0, 'והמחסנית עדיין ריקה');

  fileMgr._resetUndoBaseline(n.el, 'תוכן מהשרת');

  eq(fileMgr._undoState(n.el).stack.length, 0, 'המחסנית נשארה ריקה');
  eq(n.undoBtn.disabled, true, 'ולכן הכפתור כבוי');
});

check('ביטול: סימון צ׳קבוקס ניתן לביטול', () => {
  // התרחיש: פתק שלא נערך, המשתמש מסמן צ'קבוקס. המחסנית ריקה לגמרי,
  // ולכן לפני התיקון לא הייתה שום דרך לחזור מהסימון דרך הכפתור —
  // בעוד שההערה בקוד טענה שהמחסנית כבר שומרת את המצב שלפני.
  const n = registerNote(fileMgr, 'undo-toggle', '- [ ] משימה');
  eq(fileMgr._undoState(n.el).stack.length, 0, 'נקודת המוצא: מחסנית ריקה');

  fileMgr._applyServerContent(n.el, n.entry, '- [x] משימה', '2026-01-01T00:00:00Z');

  eq(n.ta.value, '- [x] משימה', 'התוכן הסמכותי הוחל');
  eq(n.undoBtn.disabled, false, 'ויש מה לבטל');
  fileMgr._undoLastChange(n.el);
  eq(n.ta.value, '- [ ] משימה', 'הסימון בוטל');
});

check('ביטול: תוכן זהה מהשרת אינו נחשב צעד', () => {
  const n = registerNote(fileMgr, 'undo-same', '- [x] משימה');
  fileMgr._applyServerContent(n.el, n.entry, '- [x] משימה', null);
  eq(fileMgr._undoState(n.el).stack.length, 0, 'שום דבר לא השתנה');
  eq(n.undoBtn.disabled, true);
});

// ``_sendUpdate`` אמיתי מול תשובה מבוקרת. בלי זה אין דרך לבדוק את ענפי
// הכשל של מסלול השמירה — והם בדיוק החלק שנשבר בשקט.
async function withFetch(handler, fn) {
  // ``await`` ולא ``return`` בתוך try: בלעדיו ה-``finally`` משחזר את
  // ה-fetch **לפני** שה-promise נפתר, והבדיקה רצה מול הפייק ברירת המחדל
  // של הסנדבוקס — שאין לו ``status`` בכלל. נתפס בהרצה: שתי בדיקות נפלו
  // על ענף הכשל במקום על הענף שנבדק.
  const original = sandbox.fetch;
  sandbox.fetch = handler;
  try { return await fn(); } finally { sandbox.fetch = original; }
}
const okResponse = async () => ({ ok: true, status: 200, json: async () => ({ ok: true }) });

check('שם: שמירה שאינה של השם אינה מנקה את הסימון', async () => {
  // התרחיש: השם נדחה ב-409, ואז המשתמש גורר את הפתק. השמירה של המיקום
  // מצליחה — אבל היא לא אומרת דבר על השם, שנשאר תפוס בשרת. ניקוי הסימון
  // כאן היה מציג "נשמר" על שדה שהשרת לא קיבל.
  const n = registerNote(fileMgr, 'dup-keep', 'תוכן');
  fileMgr._markTitleConflict('dup-keep', true);
  eq(n.titleInput.classList.contains('is-duplicate'), true, 'מסומן אחרי 409');

  await withFetch(okResponse, () => fileMgr._sendUpdate('dup-keep', { position: { x: 1, y: 2 } }, 0));
  eq(n.titleInput.classList.contains('is-duplicate'), true, 'שמירת מיקום לא ניקתה');

  await withFetch(okResponse, () => fileMgr._sendUpdate('dup-keep', { title: 'שם אחר' }, 0));
  eq(n.titleInput.classList.contains('is-duplicate'), false, 'שמירת שם כן ניקתה');
});

check('שם: 409 duplicate_title מסמן ואינו חוזר לתור', async () => {
  // 409 גנרי חוזר לתור עם חותמת טרייה; שם תפוס לא ייפתר לעולם בניסיון
  // חוזר. בלי ההבחנה זו לולאת ניסיונות אינסופית, ובלי שום חיווי.
  const n = registerNote(fileMgr, 'dup-409', 'תוכן');
  const dup = async () => ({ ok: false, status: 409, json: async () => ({ ok: false, error: 'duplicate_title' }) });

  fileMgr._pending.set('dup-409', { title: 'תפוס' });
  fileMgr._pendingSeq.set('dup-409', 0);
  const result = await withFetch(dup, () => fileMgr._sendUpdate('dup-409', { title: 'תפוס' }, 0));

  eq(result, false, 'הכשל דווח');
  eq(n.titleInput.classList.contains('is-duplicate'), true, 'והשם מסומן');
  eq(fileMgr._pending.has('dup-409'), false, 'ולא נשאר בתור לניסיון נוסף');
});

check('ביטול: תוכן מהשרת באמצע הקלדה שומר את תחילת ההתפרצות', () => {
  // התרחיש: המשתמש מקליד, ובאמצע ההתפרצות מגיע תוכן סמכותי מהשרת
  // (סימון צ'קבוקס ממכשיר אחר, למשל). ``_resetUndoBaseline`` מוחק את
  // ``burstFrom`` — הצילום שנלקח **לפני** ההקלדה — ובלי לשמור אותו קודם
  // הביטול היה מחזיר לסוף ההתפרצות במקום לתחילתה, וההקלדה כולה אבודה.
  const n = registerNote(fileMgr, 'undo-mid-burst', 'התחלה');

  n.ta.value = 'התחלה + הקלדה';
  fileMgr._recordUndoBurst(n.el, n.ta);
  eq(fileMgr._undoState(n.el).burstFrom, 'התחלה', 'ההתפרצות פתוחה');

  fileMgr._applyServerContent(n.el, n.entry, 'מהשרת', null);

  // שני צעדים, LIFO: קודם חוזרים למה שהוקלד, ואז למה שהיה לפני
  eq(n.ta.value, 'מהשרת', 'התוכן הסמכותי הוחל');
  fileMgr._undoLastChange(n.el);
  eq(n.ta.value, 'התחלה + הקלדה', 'ביטול ראשון — מה שהוקלד');
  fileMgr._undoLastChange(n.el);
  eq(n.ta.value, 'התחלה', 'ביטול שני — לפני ההקלדה');
});

// ---------- עריכת שם הפתק ----------

check('שם: מצב העריכה מחליף נעילה, פוקוס וסמל', () => {
  // השדה נעול כברירת מחדל, וזה מה שמחזיר את שטח הגרירה: שדה נעול הוא
  // ``pointer-events: none`` ב-CSS, כלומר האירוע נופל דרכו אל ידית
  // הגרירה שמתחתיו. נמדד לפני התיקון: 1%-3% מהכותרת נגררו, כי שדה השם
  // תפס 218px–635px ממנה. אחרי: 73%.
  const n = registerNote(fileMgr, 'title-edit', 'תוכן');
  const btn = new FakeEl('button');
  btn.className = 'sticky-note-btn sticky-note-edit-title';
  btn.textContent = '✎';
  n.el.appendChild(btn);
  n.titleInput.setAttribute('readonly', 'readonly');
  n.titleInput.setAttribute('tabindex', '-1');

  fileMgr._setTitleEditing(n.el, true);
  eq(n.el.classList.contains('is-editing-title'), true, 'המצב נדלק');
  eq(n.titleInput.getAttribute('readonly'), null, 'הנעילה הוסרה');
  eq(n.titleInput.getAttribute('tabindex'), '0', 'נכנס לסדר ה-Tab');
  eq(btn.textContent, '✔', 'הסמל התחלף');
  eq(btn.getAttribute('aria-pressed'), 'true');
  eq(btn.getAttribute('aria-label'), 'סיום עריכת השם', 'התווית תואמת לפעולה');
  eq(sandbox.__focused === n.titleInput, true, 'השדה קיבל מיקוד');
  eq(n.titleInput._selected, true, 'והתוכן נבחר');

  fileMgr._setTitleEditing(n.el, false);
  eq(n.el.classList.contains('is-editing-title'), false, 'המצב כובה');
  eq(n.titleInput.getAttribute('readonly'), 'readonly', 'ננעל שוב');
  eq(n.titleInput.getAttribute('tabindex'), '-1', 'יצא מסדר ה-Tab');
  eq(btn.textContent, '✎', 'חזר לעיפרון');
  eq(btn.getAttribute('aria-pressed'), 'false');
  eq(btn.getAttribute('aria-label'), 'עריכת שם הפתק', 'והתווית חזרה');
  // **זה הענף שלא רץ באף בדיקה עד היום.** בלי ``document.activeElement``
  // בסנדבוקס התנאי לעולם לא התקיים, והשדה נשאר ממוקד אחרי הנעילה —
  // כלומר המקלדת במובייל לא הייתה נסגרת.
  eq(sandbox.__focused, null, 'והמיקוד שוחרר');
});

// ---------- גרירה: מה בכותרת הוא משטח גרירה ----------

check('גרירה: הידית היא הכותרת כולה, לא ``.sticky-note-drag``', () => {
  // ``cursor: move`` מוצהר על ``.sticky-note-header``, אבל המאזין ישב על
  // ילד אחד בתוכה. נמדד בכרומיום על כותרת שגלשה לשתי שורות: חמש נקודות
  // לרוחב הכותרת החזירו ``cursor: move`` ו**לא** הזיזו את הפתק — כל שורת
  // הכפתורים הייתה שטח מת שנראה גריר.
  //
  // נופל אם מחזירים את ``_enableDrag(el, drag)``.
  const captured = [];
  const orig = fileMgr._enableDrag;
  fileMgr._enableDrag = (el, handle) => { captured.push(handle); };
  try {
    fileMgr._renderNote({ id: 'drag-handle', content: '', position: { x: 0, y: 0 } });
  } finally {
    fileMgr._enableDrag = orig;
  }

  eq(captured.length, 1, '_enableDrag נקרא פעם אחת');
  eq(captured[0].classList.contains('sticky-note-header'), true,
     'הידית היא הכותרת');
});

check('גרירה: כפתור ושם בעריכה מוחרגים, שאר הכותרת לא', () => {
  // ההרחבה לכותרת שלמה מכניסה תחתיה את שורת הכפתורים ואת שדה השם.
  // ``_isDragExempt`` הוא מה שמחזיר לכל אחד מהם את תפקידו: כפתור נשאר
  // כפתור, ושדה השם **בזמן עריכה** נשאר שדה שאפשר למקם בו סמן. במצב
  // הנעול השדה הוא ``pointer-events: none`` וממילא אינו יעד האירוע.
  const header = new FakeEl('div'); header.className = 'sticky-note-header';
  const actions = new FakeEl('div'); actions.className = 'sticky-note-actions';
  const btn = new FakeEl('button'); btn.className = 'sticky-note-btn sticky-note-pin';
  const inner = new FakeEl('span');   // אמוג'י בתוך הכפתור
  const title = new FakeEl('input'); title.className = 'sticky-note-title';
  header.appendChild(actions); actions.appendChild(btn); btn.appendChild(inner);
  header.appendChild(title);

  eq(fileMgr._isDragExempt(header), false, 'הכותרת עצמה נגררת');
  eq(fileMgr._isDragExempt(actions), false, 'השטח הריק בשורת הכפתורים נגרר');
  eq(fileMgr._isDragExempt(btn), true, 'כפתור אינו משטח גרירה');
  // ``closest`` ולא השוואת target ישירה: לחיצה על האמוג'י שבתוך הכפתור
  // מחזירה את הצומת הפנימי, והשוואה ישירה הייתה מפספסת בדיוק את המקרה
  // שהיא נועדה לתפוס — כלומר הכפתור היה גורר את הפתק.
  eq(fileMgr._isDragExempt(inner), true, 'גם צומת בתוך כפתור');

  title.setAttribute('readonly', 'readonly');
  eq(fileMgr._isDragExempt(title), false, 'שם נעול — נגרר');
  title.removeAttribute('readonly');
  eq(fileMgr._isDragExempt(title), true, 'שם בעריכה — לא נגרר');

  // ספק ⇒ לא לגרור. גרירה שגויה מזיזה פתק בלי כוונת המשתמש; גרירה שלא
  // קרתה היא לכל היותר נגיעה שלא עשתה כלום.
  eq(fileMgr._isDragExempt(null), false, 'בלי יעד אין ממה להחריג');
  eq(fileMgr._isDragExempt({ closest(){ throw new Error('boom'); } }), true,
     'חריגה נסגרת לצד הבטוח');
});

// ---------- מארקדאון: פרסר אינליין טהור ----------

// עיצוב נושא ``children`` — טקסט וקוד. טקסט מודפס כמו שהוא וקוד כ-``code(...)``,
// ולכן ``bold(מ)`` נשאר ``bold(מ)``, ו-``**א `ב` ג**`` יוצא ``bold(א code(ב) ג)``.
function inlineInner(children){
  return children.map((c) => (c.type === 'text' ? c.text : `${c.type}(${c.text})`)).join('');
}

function inlineDump(mgr, text){
  return mgr._parseInline(text).map((s) => {
    if (s.type === 'link') return `link(${inlineInner(s.children)}|${s.href})`;
    if (Array.isArray(s.children)) return `${s.type}(${inlineInner(s.children)})`;
    return `${s.type}(${s.text})`;
  }).join(' ');
}

check('אינליין: מודגש, נטוי, קוד, חוצה', () => {
  eq(inlineDump(fileMgr, '**מ**'), 'bold(מ)');
  eq(inlineDump(fileMgr, '*נ*'), 'italic(נ)');
  eq(inlineDump(fileMgr, '`c`'), 'code(c)');
  eq(inlineDump(fileMgr, '~~x~~'), 'strike(x)');
});

check('אינליין: ==מרקר==', () => {
  eq(inlineDump(fileMgr, '==מודגש=='), 'mark(מודגש)');
  eq(inlineDump(fileMgr, 'לפני ==באמצע== אחרי'), 'text(לפני ) mark(באמצע) text( אחרי)');
});

check('אינליין: מרקר לא-סגור נשאר טקסט', () => {
  // בדיוק כמו ``**`` ו-``~~``: מפרידן פתוח אינו הופך את שארית השורה.
  eq(inlineDump(fileMgr, '==לא'), 'text(==לא)');
  eq(inlineDump(fileMgr, 'a == b'), 'text(a == b)');
});

check('אינליין: קוד השוואה אינו נצבע', () => {
  // **בכלי קוד זה המקרה הנפוץ.** שרשור השוואות בפייתון מכיל שני ``==``
  // ובלי כלל הרווחים האופרנד האמצעי היה מרונדר כמרקר.
  eq(inlineDump(fileMgr, 'a == b == c'), 'text(a == b == c)');
  eq(inlineDump(fileMgr, '1 == 1 == True'), 'text(1 == 1 == True)');
  eq(inlineDump(fileMgr, 'if x == y == z:'), 'text(if x == y == z:)');
  // גם הצורה עם רווח בצד אחד בלבד
  eq(inlineDump(fileMgr, '== x =='), 'text(== x ==)');
});

check('אינליין: מרקר ריק אינו נתפס', () => {
  // ``====`` הוא ארבעה תווים, לא מרקר של כלום. הדרישה לתו אחד לפחות
  // באה מ-``[^=\s]``, שהוא חובה ולא quantifier.
  eq(inlineDump(fileMgr, '===='), 'text(====)');
});

check('אינליין: שורת מפריד של סימני שווה אינה מרקר', () => {
  // **באג אמיתי, לא תיאורטי.** כשהתו הראשון היה ``\S`` הוא התיר גם
  // ``=`` עצמו, ולכן ``=====`` התפרק ל-``==`` ‏+ ``=`` ‏+ ``==`` וצבע
  // תו אחד ורוד. מפריד ASCII בפתק הוא שימוש רגיל לגמרי.
  //
  // ``====`` ומטה עברו גם קודם, אבל **במקרה** — לא נשארו בהם מספיק
  // תווים. לכן הבדיקה מתחילה דווקא בחמישה, שם ההגנה הישנה נגמרה.
  eq(inlineDump(fileMgr, '====='), 'text(=====)');
  eq(inlineDump(fileMgr, '======'), 'text(======)');
  eq(inlineDump(fileMgr, '=========='), 'text(==========)');
  eq(inlineDump(fileMgr, '='.repeat(20)), `text(${'='.repeat(20)})`);
});

check('אינליין: מרקר אינו בולע סימן שווה בקצה', () => {
  // ``===ab==`` הצביע קודם ``=ab`` — סימן השווה העודף נכנס לתוך התוכן
  // במקום להישאר טקסט. אותו שורש בדיוק.
  eq(inlineDump(fileMgr, '===ab=='), 'text(=) mark(ab)');
});

check('אינליין: קוד מגן גם על מרקר', () => {
  // הקוד נתפס ראשון בסדר החלופות, ולכן ``==`` בתוכו ליטרלי.
  eq(inlineDump(fileMgr, '`a==b==c`'), 'code(a==b==c)');
});

check('אינליין: מרקר פותח את שער הרינדור', () => {
  // בלי זה פתק שכולו ``==טקסט==`` היה נשאר textarea ולא מתרנדר כלל —
  // כשל שקט בדיוק במקרה שהפיצ'ר נועד לו.
  eq(fileMgr._lineHasInline('==מודגש=='), true);
  eq(fileMgr._lineHasInline('טקסט רגיל'), false);
});

check('אינליין: קוד מגן על תוכנו', () => {
  // כוכביות בתוך קוד נשארות ליטרליות — הקוד נתפס ראשון.
  eq(inlineDump(fileMgr, '`a*b*c`'), 'code(a*b*c)');
});

check('אינליין: קו תחתון אינו נטוי', () => {
  // ``note_id`` ו-``user_id`` נפוצים מדי בכלי קוד. החלטה מתועדת.
  eq(inlineDump(fileMgr, 'note_id ו-user_id'), 'text(note_id ו-user_id)');
});

check('אינליין: קישור בטוח בלבד', () => {
  eq(inlineDump(fileMgr, '[ok](https://x.com)'), 'link(ok|https://x.com)');
  // סכימה חסומה → ליטרל, לא קישור. זה הגבול הביטחוני.
  eq(inlineDump(fileMgr, '[x](javascript:alert(1))'), 'text([x](javascript:alert(1)))');
  eq(inlineDump(fileMgr, '[y](data:text/html,x)'), 'text([y](data:text/html,x))');
});

check('אינליין: מפרידן לא-סגור נשאר טקסט', () => {
  eq(inlineDump(fileMgr, '**לא'), 'text(**לא)');
  eq(inlineDump(fileMgr, 'a ** b'), 'text(a ** b)');
});

// ---------- מארקדאון: קוד בשורה קודם לכל מפריד ----------
//
// ב-markdown-it, שמרנדר את תצוגת המסמך, קוד בשורה נקבע לפני ההדגשות ונצרך
// כיחידה אחת (``lib/rules_inline/backticks.mjs``). הבדיקות כאן עוברות על
// הכלל מכל צד, וההשוואה הישירה מול markdown-it נמצאת אחריהן.

check('אינליין: קוד בתוך מודגש — הפתק שבו הבאג דווח', () => {
  // הטקסט המדויק של הפתק. ``**`` מתחיל לפני הגרש, ורג'קס שבחר את מה
  // שמתחיל ראשון בשורה בלע את הקוד כטקסט, עם הגרשיים. שני הגרשיים שבסוף
  // הם רצף בלי סוגר, ולכן הם טקסט — גם בתצוגת המסמך.
  eq(inlineDump(fileMgr, ',**מילים עם `קוד` בתוך הדגשה** -  לא מתרנדר, התווים `` מוצגים גולמי'),
     'text(,) bold(מילים עם code(קוד) בתוך הדגשה) text( -  לא מתרנדר, התווים `` מוצגים גולמי)');
});

check('אינליין: קוד בתוך כל עיצוב, ולא רק במודגש', () => {
  eq(inlineDump(fileMgr, '*א `ב` ג*'), 'italic(א code(ב) ג)');
  eq(inlineDump(fileMgr, '~~א `ב` ג~~'), 'strike(א code(ב) ג)');
  eq(inlineDump(fileMgr, '==א `ב` ג=='), 'mark(א code(ב) ג)');
  eq(inlineDump(fileMgr, '[א `ב` ג](https://x.com)'), 'link(א code(ב) ג|https://x.com)');
  eq(inlineDump(fileMgr, '**`קוד`**'), 'bold(code(קוד))', 'מודגש שכולו קוד');
});

check('אינליין: מפריד בתוך קוד אינו מפריד', () => {
  // התו שסוגר את העיצוב יושב בתוך הקוד, ולכן הוא שייך לקוד. בלי זה
  // ``**a `*` b**`` היה נשבר: הכוכבית שבתוך הקוד סגרה נטוי.
  eq(inlineDump(fileMgr, '**a `*` b**'), 'bold(a code(*) b)');
  eq(inlineDump(fileMgr, '**a `**` b**'), 'bold(a code(**) b)');
  eq(inlineDump(fileMgr, '*a `*` b*'), 'italic(a code(*) b)');
  eq(inlineDump(fileMgr, '~~a `~~` b~~'), 'strike(a code(~~) b)');
  eq(inlineDump(fileMgr, '==a `==` b=='), 'mark(a code(==) b)');
  eq(inlineDump(fileMgr, '[a `]` b](https://x.com)'), 'link(a code(]) b|https://x.com)', 'גם סוגר של תווית');
});

check('אינליין: קוד שממשיך מעבר לסוגר — הקוד גובר', () => {
  // הקוד נקבע לפי הגרשיים בלבד, בלי קשר למה שנפתח לפניו. הסוגר של
  // המודגש יושב בתוך הקוד, ולכן אין מודגש — יש קוד.
  eq(inlineDump(fileMgr, '**a `b** c`'), 'text(**a ) code(b** c)');
  eq(inlineDump(fileMgr, '==a `b== c`'), 'text(==a ) code(b== c)');
  // הדוגמה של CommonMark: הקוד גובר גם על הסוגר של תווית קישור.
  eq(inlineDump(fileMgr, '[not a `link](https://x.com/foo`)'), 'text([not a ) code(link](https://x.com/foo) text())');
});

check('אינליין: רצף גרשיים נסגר רק ברצף באותו אורך בדיוק', () => {
  eq(inlineDump(fileMgr, '``a`b``'), 'code(a`b)', 'גרש בודד בתוך קוד של שניים');
  eq(inlineDump(fileMgr, '``a`'), 'text(``a`)', 'אין סוגר של שניים — טקסט');
  eq(inlineDump(fileMgr, '`a``'), 'text(`a``)', 'שניים אינם סוגרים אחד');
  // רצף בלי סוגר נשאר טקסט, והקוד שאחריו עדיין נמצא.
  eq(inlineDump(fileMgr, '``a `b`'), 'text(``a ) code(b)');
});

check('אינליין: רווח אחד בכל קצה של קוד נחתך', () => {
  // כך כותבים קוד שמתחיל או נגמר בגרש: שני גרשיים, רווח, התוכן, רווח
  // ושני גרשיים.
  eq(inlineDump(fileMgr, '`` `a` ``'), 'code(`a`)');
  eq(inlineDump(fileMgr, '` a `'), 'code(a)');
  eq(inlineDump(fileMgr, '`  a  `'), 'code( a )', 'רק רווח אחד מכל צד');
  eq(inlineDump(fileMgr, '` `'), 'code( )', 'רווח בודד נשאר — אין ביניהם כלום');
});

check('אינליין: קוד בתווית של קישור שאינו http — הקוד נשאר קוד', () => {
  // הכתובת אינה קישור ומוצגת כמו שהוקלדה, אבל הקוד בתווית אינו נבלע בה.
  eq(inlineDump(fileMgr, '[`x`](javascript:y)'), 'text([) code(x) text(](javascript:y))');
  eq(inlineDump(fileMgr, '[`app.py`](./app.py)'), 'text([) code(app.py) text(](./app.py))');
});

check('אינליין: גרש בתוך כתובת של קישור אינו פותח קוד', () => {
  // היעד נצרך יחד עם הקישור, ולכן הגרש שבו אינו מגיע לסריקת הקוד.
  eq(inlineDump(fileMgr, '[x](https://a/`b) `c`'), 'link(x|https://a/`b) text( ) code(c)');
});

// ---------- מארקדאון: כתובת חשופה ----------
//
// כתובת שהודבקה כמו שהיא, עם ``http://`` או ``https://``, יוצאת מ-``_parseInline`` כקטע ``link`` רגיל
// (``_matchInlineAutolink``). הבדיקות כאן הן הכללים של הפתק עצמו — כולל מה שצר מהמסמך בכוונה ומקרי הקצה
// המתועדים; ההשוואה הישירה מול markdown-it על המקרים הנפוצים נמצאת בסעיף של markdown-it שאחרי.

check('אינליין: כתובת חשופה היא קישור, והטקסט שלו הוא הכתובת כמו שהוקלדה', () => {
  eq(inlineDump(fileMgr, 'ראו https://example.com/a?b=1&c=2#x עכשיו'),
     'text(ראו ) link(https://example.com/a?b=1&c=2#x|https://example.com/a?b=1&c=2#x) text( עכשיו)');
  eq(inlineDump(fileMgr, 'http://example.com:5000/x'), 'link(http://example.com:5000/x|http://example.com:5000/x)');
  eq(inlineDump(fileMgr, 'HTTP://EXAMPLE.COM/A'), 'link(HTTP://EXAMPLE.COM/A|HTTP://EXAMPLE.COM/A)', 'בכל צירוף של אותיות');
  eq(inlineDump(fileMgr, 'ב-https://example.com'), 'text(ב-) link(https://example.com|https://example.com)', 'עברית ומקף צמודים לפני');
  eq(inlineDump(fileMgr, 'https://example.com/עברית'), 'link(https://example.com/עברית|https://example.com/עברית)',
     'הכתובת כמו שהוקלדה, בלי קידוד — כמו ב-[טקסט](כתובת)');
  eq(inlineDump(fileMgr, 'https://example.com https://example.org'),
     'link(https://example.com|https://example.com) text( ) link(https://example.org|https://example.org)');
});

check('אינליין: כתובת חשופה — בלי ניחוש, ורק http/https', () => {
  // הכלל של תצוגת המסמך (``md-linkify-plugin.js``): רק כתובת שנכתבה עם סכימה.
  for (const src of ['www.example.com', 'example.com', 'app.py', 'ראו readme.md']){
    eq(inlineDump(fileMgr, src), `text(${src})`, `בלי סכימה: ${src}`);
  }
  // וצר מהמסמך בכוונה (החלטת המשתמש): מייל, mailto:, ftp://, // וסוגריים משולשים נשארים טקסט.
  for (const src of ['a@b.com', 'mailto:a@b.com', 'ftp://a.com', '//a.com', '<https://a.com>', 'ראו <https://a.com/x> כאן']){
    eq(inlineDump(fileMgr, src), `text(${src})`, `צר מהמסמך: ${src}`);
  }
  // סכימה בלי כלום אחריה, או רק עם מה שיורד מהסוף.
  for (const src of ['https://', 'https://.', 'ראו https:// כאן', 'https://).']){
    eq(inlineDump(fileMgr, src), `text(${src})`, `אין כתובת: ${src}`);
  }
  // אות לטינית או ספרה צמודה לפני הסכימה — גם במסמך זה אינו קישור.
  for (const src of ['abchttps://a.com', '1https://a.com', 'ABChttp://a.com']){
    eq(inlineDump(fileMgr, src), `text(${src})`, `צמוד לאות או לספרה: ${src}`);
  }
});

check('אינליין: כתובת חשופה — פיסוק וסוגר בסוף שייכים למשפט, וסוגריים מאוזנים לכתובת', () => {
  const L = (u) => `link(${u}|${u})`;
  for (const p of ['.', ',', '!', '?', ';', ':', "'", '*', '**', '!!', '...']){
    eq(inlineDump(fileMgr, `ראו https://example.com/a${p}`), `text(ראו ) ${L('https://example.com/a')} text(${p})`, `בסוף: ${p}`);
  }
  eq(inlineDump(fileMgr, '(ראו https://example.com/a)'), `text((ראו ) ${L('https://example.com/a')} text())`);
  eq(inlineDump(fileMgr, '(https://example.com/a).'), `text(() ${L('https://example.com/a')} text().)`);
  eq(inlineDump(fileMgr, 'https://example.com/a(b)'), L('https://example.com/a(b)'), 'סוגריים מאוזנים בתוך הכתובת');
  eq(inlineDump(fileMgr, 'https://example.com/a(b))'), `${L('https://example.com/a(b)')} text())`, 'רק הסוגר העודף יוצא');
  eq(inlineDump(fileMgr, '[ראו https://example.com/a]'), `text([ראו ) ${L('https://example.com/a')} text(])`, 'גם סוגר מרובע');
  eq(inlineDump(fileMgr, 'https://example.com/[a]'), L('https://example.com/[a]'));
  eq(inlineDump(fileMgr, 'https://example.com/a.b,c;d'), L('https://example.com/a.b,c;d'), 'פיסוק באמצע נשאר בכתובת');
  // רווח, ``<``, ``>`` ומרכאה מסיימים את הכתובת.
  eq(inlineDump(fileMgr, '<b>https://a.com</b>'), `text(<b>) ${L('https://a.com')} text(</b>)`);
  eq(inlineDump(fileMgr, '"https://a.com"'), `text(") ${L('https://a.com')} text(")`);
  eq(inlineDump(fileMgr, "'https://a.com'"), `text(') ${L('https://a.com')} text(')`);
});

check('אינליין: כתובת חשופה נצרכת כיחידה, ומה שנפתח לפניה בשורה מנצח', () => {
  const L = (u) => `link(${u}|${u})`;
  // תו בתוך הכתובת אינו פותח דבר — כמו בקוד בשורה.
  eq(inlineDump(fileMgr, 'https://a.com/x==y== c'), `${L('https://a.com/x==y==')} text( c)`);
  eq(inlineDump(fileMgr, 'https://a.com/x*y*z'), L('https://a.com/x*y*z'));
  eq(inlineDump(fileMgr, 'https://a.com/x~~y~~'), L('https://a.com/x~~y~~'));
  eq(inlineDump(fileMgr, 'https://a.com/`b` `c`'), `${L('https://a.com/`b`')} text( ) code(c)`, 'גרש בתוך הכתובת שייך לה');
  eq(inlineDump(fileMgr, 'https://a.com/[x](y)'), L('https://a.com/[x](y)'));
  // מה שנפתח לפני הכתובת מנצח: בתוך קוד היא קוד, ובתוך עיצוב או תווית של קישור היא טקסט.
  eq(inlineDump(fileMgr, '`https://a.com`'), 'code(https://a.com)');
  eq(inlineDump(fileMgr, '**ראו https://a.com**'), 'bold(ראו https://a.com)');
  eq(inlineDump(fileMgr, '*ראו https://a.com*'), 'italic(ראו https://a.com)');
  eq(inlineDump(fileMgr, '~~https://a.com~~'), 'strike(https://a.com)');
  eq(inlineDump(fileMgr, '==https://a.com=='), 'mark(https://a.com)');
  eq(inlineDump(fileMgr, '[https://a.com](https://b.com)'), 'link(https://a.com|https://b.com)', 'קישור אחד, לא שניים');
  eq(inlineDump(fileMgr, '[x](https://b.com) https://c.com'), `link(x|https://b.com) text( ) ${L('https://c.com')}`);
  // מקרה הקצה המתועד: עיצוב שנפתח לפני הכתובת נסגר בתו שבתוכה (במסמך הכתובת שלמה ואין נטוי).
  eq(inlineDump(fileMgr, '*טקסט https://example.com/a*b'), 'italic(טקסט https://example.com/a) text(b)');
});

check('פתיחה: כתובת חשופה פותחת את התצוגה, וכתובת בלי סכימה לא', () => {
  // השער נגזר מהפרסר, ולכן פתק של טקסט רגיל שיש בו כתובת עם סכימה עובר לתצוגה.
  eq(fileMgr._hasRenderableMarkdown(['סתם טקסט', 'ראו https://example.com']), true);
  eq(fileMgr._hasRenderableMarkdown(['www.example.com', 'example.com ו-app.py', 'a@b.com', '<https://a.com>']), false);
});

check('פתיחה: קוד בשורה פותח את התצוגה, וגרשיים בלי סוגר לא', () => {
  // השער נגזר מאותו פרסר, ולכן הוא מסכים איתו גם כאן.
  eq(fileMgr._lineHasInline('**א `ב` ג**'), true);
  eq(fileMgr._lineHasInline('[`x`](javascript:y)'), true, 'הקוד בתווית מוצג כקוד');
  eq(fileMgr._lineHasInline('``a`'), false, 'רצף בלי סוגר הוא טקסט');
});

// ---------- מארקדאון: קוד בשורה מול markdown-it ----------
//
// markdown-it מרנדר את תצוגת המסמך, ולכן הוא הצרכן שהפתק צריך להסכים איתו על
// קוד בשורה. הבדיקות כאן מריצות את שניהם על אותם קלטים, כך ששדרוג שלו שמשנה
// את כלל הגרשיים מפיל את ה-CI ולא מתגלה בפתק.
//
// **האפשרויות נקראות מ-``md_preview.html``** ולא מוקלדות כאן: עותק נוסף שלהן
// היה יכול לסטות בשקט ממה שהעמוד באמת מריץ.
function docViewMarkdownIt(){
  const tpl = fs.readFileSync(path.join(__dirname, '..', 'webapp', 'templates', 'md_preview.html'), 'utf8');
  const start = tpl.indexOf('window.markdownit ? window.markdownit');
  if (start < 0) throw new Error('לא נמצאה יצירת markdown-it ב-md_preview.html');
  const call = tpl.slice(start, tpl.indexOf('});', start));
  const options = {};
  for (const key of ['breaks', 'linkify', 'typographer', 'html']){
    const m = new RegExp(`\\b${key}:\\s*(true|false)`).exec(call);
    if (!m) throw new Error(`האפשרות ${key} לא נמצאה ב-md_preview.html`);
    options[key] = m[1] === 'true';
  }
  // התוספים שמשנים את הפענוח של שורה, מאותם קבצים שהעמוד טוען: המארקר, וזיהוי הקישורים — שבלעדיו markdown-it
  // כאן היה הופך ``app.py`` לקישור, בזמן שתצוגת המסמך מציגה אותו כטקסט (ההסבר ב-``md-linkify-plugin.js``). ובנוסף
  // התוסף שכותב ``target`` ו-``rel`` על קישור (``md-link-target-plugin.js``): גם הפתק פותח קישור בלשונית חדשה, וההשוואה
  // כאן מוודאת ששניהם כותבים אותו קישור. ואותו דבר לתוסף שכותב ``dir`` על קוד בשורה (``md-auto-dir-plugin.js``), יחד עם
  // ``utils/file-name.js`` שהוא קורא ממנו את הפירוק של שם קובץ עברי: גם הפתק כותב את שניהם, וההשוואה מוודאת שהפתק והמסמך
  // מסכימים גם על הכיוון של הקוד ועל הפירוק שלו, ולא רק על מה קוד. **וגם ``utils/rtl-code.js``** — הכללים של כתובת ושל שורה
  // באנגלית, ששניהם שואלים. בלעדיו התוסף מוותר עליהם באזהרה, וההשוואה הייתה עוברת על שני צדדים בלי הכללים; לכן
  // היעדר שלו מפיל כאן, ולא רק מזהיר.
  const pluginSandbox = { window: {}, URL };
  vm.createContext(pluginSandbox);
  for (const name of ['utils/file-name.js', 'utils/rtl-code.js', 'md-mark-plugin.js', 'md-linkify-plugin.js',
    'md-link-target-plugin.js', 'md-auto-dir-plugin.js']){
    vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'webapp', 'static', 'js', name), 'utf8'), pluginSandbox);
  }
  if (typeof pluginSandbox.window.RtlCode.isUrlLink !== 'function') throw new Error('RtlCode.isUrlLink חסר — ההשוואה למסמך לא תבדוק כתובות');
  return new MarkdownIt(options)
    .use(pluginSandbox.window.MdMarkPlugin)
    .use(pluginSandbox.window.MdLinkifyPlugin)
    .use(pluginSandbox.window.MdLinkTargetPlugin)
    .use(pluginSandbox.window.MdAutoDirPlugin);
}

const mdDoc = docViewMarkdownIt();

// הקטעים של הפתק כ-HTML בצורה ש-markdown-it פולט, כדי שאפשר יהיה להשוות
// מחרוזות. הבריחה זהה לזו שלו (``&``, ``<``, ``>``, ``"``). הקו החוצה הוא
// ``del`` בפתק ו-``s`` במסמך, וזה אינו מה שנבדק כאן.
const escapeLikeMarkdownIt = (s) => String(s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const DOC_TAGS = { bold: 'strong', italic: 'em', strike: 's', mark: 'mark' };

/**
 * אלמנט מדומה כ-HTML בצורה ש-markdown-it פולט: המחלקה, המאפיינים בסדר שנכתבו, והילדים. מחלקות של הפתק (``sticky-*``)
 * לא נכתבות — במסמך אין אותן — ולכן מחלקה שכן יוצאת כאן היא של שני הצדדים (``RtlCode.URL_LINK_CLASS``).
 */
function nodeHtml(node){
  if (node.nodeType === 3) return escapeLikeMarkdownIt(node.textContent);
  const tag = String(node.tagName).toLowerCase();
  const shared = [...node._classes].filter((c) => !c.startsWith('sticky-'));
  const attrs = Object.entries({ ...(shared.length ? { class: shared.join(' ') } : {}), ...node._attrs })
    .map(([k, v]) => ` ${k}="${escapeLikeMarkdownIt(v)}"`).join('');
  return `<${tag}${attrs}>${childrenHtml(node)}</${tag}>`;
}
const childrenHtml = (node) => (node.children.length ? node.children.map(nodeHtml).join('') : escapeLikeMarkdownIt(node.textContent));

function inlineHtml(segs){
  return segs.map((s) => {
    if (s.type === 'text') return escapeLikeMarkdownIt(s.text);
    // **הקוד נבנה בדיוק כמו בפתק** — ``fillInlineCode`` שהמנוע חושף, שקורא ל-``RtlCode.fillInlineCode`` — ולא מתואר
    // כאן מחדש: עותק בטסט היה מאשר את עצמו. ``_appendInlineSegments`` קורא לאותה פונקציה, וזה נבדק ב-DOM, בבדיקה
    // "רינדור: קוד בשורה נושא את מה שתצוגת המסמך נותנת לו".
    if (s.type === 'code') return nodeHtml(sandbox.window.StickyNotesText.fillInlineCode(new FakeEl('code'), s.text));
    // **וקישור נבנה במנוע עצמו**, מאותה סיבה: ``target`` ו-``rel``, והקופסה והחלוקה של כתובת (``RtlCode.wrapUrl``).
    if (s.type === 'link'){
      const holder = new FakeEl('div');
      fileMgr._appendInlineSegments(holder, [s]);
      return childrenHtml(holder);
    }
    const inner = inlineHtml(s.children);
    return `<${DOC_TAGS[s.type]}>${inner}</${DOC_TAGS[s.type]}>`;
  }).join('');
}

check('markdown-it: קוד בשורה יוצא בדיוק כמו בתצוגת המסמך', () => {
  // קלטים שבהם הפתק אמור להסכים עם המסמך **על כל ה-HTML**: קוד בתוך כל
  // עיצוב, מפרידים בתוך קוד, קוד שחוצה סוגר, ואורכי רצפים. עיצוב בתוך
  // עיצוב, ``\`` כתו בריחה ומרכאות טיפוגרפיות אינם כאן — בהם הפתק שונה
  // מהמסמך בכוונה. כתובות חשופות נבדקות בבדיקה משלהן, מיד אחרי זו.
  const corpus = [
    ',**מילים עם `קוד` בתוך הדגשה** -  לא מתרנדר, התווים `` מוצגים גולמי',
    '**a `b` c**', '*a `b` c*', '~~a `b` c~~', '==a `b` c==', '[a `b` c](https://x.com)', '**`code`**',
    '**a `*` b**', '**a `**` b**', '*a `*` b*', '~~a `~~` b~~', '==a `==` b==', '[a `]` b](https://x.com)',
    '**a `b** c`', '*a `b* c`', '~~a `b~~ c`', '==a `b== c`', '[not a `link](https://x.com/foo`)',
    '``a`b``', '`` `a` ``', '``a`', '`a``', '` a `', '`  a  `', '`` ` ``', '``` ``', '``a `b`', '` `',
    '`a` and `b`', '**bold** and `code`', '`a*b*c`', '`a==b==c`', '==`a=b`==', '**`a`**`b`',
    '[`]`](https://x.com)',
  ];
  for (const src of corpus){
    eq(inlineHtml(fileMgr._parseInline(src)), mdDoc.renderInline(src), `קלט: ${src}`);
  }
});

check('markdown-it: כתובת חשופה יוצאת כמו בתצוגת המסמך', () => {
  // **המקרים הנפוצים — כאן הפתק מסכים עם המסמך על כל ה-HTML**, כולל ``target`` ו-``rel`` (``md-link-target-plugin.js``
  // ב-``docViewMarkdownIt``). הכלל של הפתק פשוט מזה של linkify-it (``_matchInlineAutolink``), ולכן מקרי הקצה שבהם
  // השניים חלוקים אינם כאן, והם מתועדים ב-``docs/dev/sticky_notes_extending_markdown.rst``. הכתובות כאן הן כאלה
  // שהקידוד לא משנה בהן דבר: המסמך מקודד את ה-``href`` (``normalizeLink`` — עברית, וגם תווי ASCII כמו גרש הפוך, ``[``
  // ו-``|``) ומפענח את הטקסט המוצג, והפתק כותב את הכתובת כמו שהוקלדה, כמו ב-``[טקסט](כתובת)``.
  const corpus = [
    'ראו https://example.com.', 'ראו https://example.com,', 'ראו https://example.com!', 'ראו https://example.com?',
    'ראו https://example.com;', '(ראו https://example.com/a)', '(https://example.com/a).', 'https://example.com/a(b)',
    'https://example.com/a(b))', 'https://example.com/path?q=1&b=2#frag', 'https://example.com https://example.org',
    'ב-https://example.com', 'http://example.com:5000/x', 'HTTP://EXAMPLE.COM/A', 'https://', 'abchttps://example.com',
    '[x](https://b.com) https://c.com', '[https://a.com](https://b.com)', '[ראו https://example.com/a]',
    'https://example.com/a.b,c;d', 'https://a.com/x*', 'https://a.com/x**y**', 'https://x/a==b== c', 'https://a.com/x~y',
    '<b>https://a.com</b>', 'https://a.com/x"y', 'ראו https://example.com/a ו-https://example.org/b, ותגידו',
    '`https://a.com`', '**ראו** https://a.com', 'www.example.com', 'example.com', 'app.py',
  ];
  for (const src of corpus){
    eq(inlineHtml(fileMgr._parseInline(src)), mdDoc.renderInline(src), `קלט: ${src}`);
  }
  // שהמסמך באמת מקשר כאן, ושההשוואה לא עברה על שני צדדים בלי קישור — או בלי הקופסה של כתובת.
  eq(corpus.filter((src) => mdDoc.renderInline(src).includes('<bdi class="url-link" dir="ltr"><a ')).length > corpus.length / 2, true,
     'ברוב הקלטים יש כתובת, בתוך הקופסה שלה');
});

check('markdown-it: כתובת עם עברית מתחלקת כמו בתצוגת המסמך, ותווית רגילה לא', () => {
  // אותה השוואה, על מה שהקורפוס שמעל לא יכול להכיל: כתובות עם עברית. ה-``href`` יורד משני הצדדים — המסמך מקודד אותו,
  // והפתק כותב אותו כמו שהוקלד.
  const noHref = (html) => html.replace(/ href="[^"]*"/g, '');
  const corpus = [
    'ראו https://example.com/תחקור-איך-נבנה/אוטומציה-בקלות כאן', 'https://דוגמה.קום/נתיב?א=ב&c=ד#ה', 'https://example.com/קובץ.pdf',
    '[https://example.com/אב/גד](https://example.com/אב/גד)',
    // התווית מפוענחת והיעד מקודד — כך סוכן כותב כתובת כדי שתהיה קריאה
    '[https://example.com/אב/גד](https://example.com/%D7%90%D7%91/%D7%92%D7%93)',
    '[התיעוד של Markdown.](https://example.com/אב)', '[https://a.com](https://b.com)', '[`https://a.com/א`](https://a.com/א)',
  ];
  for (const src of corpus){
    eq(noHref(inlineHtml(fileMgr._parseInline(src))), noHref(mdDoc.renderInline(src)), `קלט: ${src}`);
  }
  eq(inlineHtml(fileMgr._parseInline(corpus[0])),
     'ראו <bdi class="url-link" dir="ltr"><a href="https://example.com/תחקור-איך-נבנה/אוטומציה-בקלות" target="_blank" rel="noopener noreferrer">'
     + 'https://example.com/<bdi dir="rtl">תחקור-איך-נבנה</bdi>/<bdi dir="rtl">אוטומציה-בקלות</bdi></a></bdi> כאן', 'והצורה עצמה');
});

check('markdown-it: שורה באנגלית בפתק נעטפת כמו פסקה במסמך', () => {
  // ``_appendInline`` — מה שבונה כל שורה בפתק — מול פסקה של שורה אחת במסמך: אותה עטיפה, ואותו תוכן בתוכה.
  const corpus = [
    'It is short.', '**Bold** text.', 'Run `foo()` now.', '`foo()`', 'See https://example.com/docs/.', 'https://example.com/docs/',
    '[docs](https://example.com)!', 'α is the first letter.',
    // ולא: אות עברית אחת — גם בתווית של קישור ובתוך קוד — ושורה בלי אותיות
    'CodeKeeper הוא כלי.', 'Read [התיעוד](https://example.com).', 'Run `קוד` now.', '2026: 100%.', 'משפט בעברית.',
  ];
  for (const src of corpus){
    const row = new FakeEl('div');
    fileMgr._appendInline(row, src);
    eq(`<p>${childrenHtml(row)}</p>`, mdDoc.render(src).trim(), `קלט: ${src}`);
  }
  // היעד של קישור אינו טקסט מוצג: עברית בו לא מבטלת את העטיפה.
  const row = new FakeEl('div');
  fileMgr._appendInline(row, '[docs](https://example.com/עברית)');
  eq(row.children.length === 1 && row.children[0].getAttribute('dir'), 'ltr', 'נבדק הטקסט המוצג, ולא המקור');
});

check('markdown-it: אותם קטעי קוד בכל השורות הקצרות', () => {
  // כל המחרוזות שיש בהן גרש, מעל ``alphabet`` ועד ``maxLength``. משווים
  // את קטעי הקוד בלבד ובסדרם, כי ה-HTML המלא אינו אמור להיות זהה: עיצוב
  // בתוך עיצוב אינו נתמך בפתק (ההערה מעל ``MD_CODE_TRIM_RE``). סוגריים
  // אינם כאן: אחרי ``[`` שלא נסגר, markdown-it מציג לפעמים גרשיים במקום
  // קוד, וזה הבדל מתועד — ראו ``docs/dev/sticky_notes_extending_markdown.rst``, בסעיף
  // "קוד בשורה: יחידה אחת, שקודמת לכל מפריד".
  const alphabet = ['`', '*', '=', '~', 'a', ' '];
  const maxLength = 6;
  // **התגית עם המאפיינים שלה, ולא ``<code>`` בדיוק.** אחרי ש-``md-auto-dir-plugin.js`` נטען שני הצדדים פולטים
  // ``<code dir="auto">``, וביטוי שמחפש ``<code>`` לא היה מוצא קוד באף צד — וההשוואה הייתה עוברת על שתי רשימות ריקות.
  // ``withCode`` סופר את הקלטים שבהם נמצא קוד, כדי שזה לא יקרה בשקט שוב.
  const codes = (html) => (html.match(/<code\b[^>]*>[\s\S]*?<\/code>/g) || []).join('|');
  let checked = 0;
  let withCode = 0;
  const walk = (prefix) => {
    if (prefix.includes('`')){
      checked += 1;
      const ours = codes(inlineHtml(fileMgr._parseInline(prefix)));
      const theirs = codes(mdDoc.renderInline(prefix));
      if (ours !== theirs) throw new Error(`קלט ${JSON.stringify(prefix)}: בפתק ${ours}, במסמך ${theirs}`);
      if (theirs) withCode += 1;
    }
    if (prefix.length === maxLength) return;
    for (const c of alphabet) walk(prefix + c);
  };
  walk('');
  // כל מחרוזת שיש בה גרש לפחות: כולן, פחות אלה שכל תו בהן מחמשת האחרים.
  let expected = 0;
  for (let k = 1; k <= maxLength; k += 1) expected += alphabet.length ** k - (alphabet.length - 1) ** k;
  eq(checked, expected, 'כל הקלטים נבדקו');
  eq(withCode > 0, true, 'ובחלק מהם נמצא קוד — ההשוואה לא רצה על רשימות ריקות');
});

// ---------- מארקדאון: הסריקה האינלינית לינארית ----------

//: פי כמה מותר לזמן הפרסור לגדול כשהשורה גדלה פי ארבעה, בבדיקת הלינאריות
//: שלמטה. סריקה לינארית גדלה בערך פי ארבעה, וסריקה שחוזרת על עצמה מכל ``[``
//: בערך פי שש-עשרה, ולכן הסף באמצע. נמדד ב-12.10.2026 בבדיקה עצמה, כל הרצה
//: בתהליך node משלה כמו ב-CI, על node 22 ועל node 24 (שעליה רץ ה-CI ביום
//: המדידה): בקוד של היום פי 2.9–5.6 (12 הרצות לכל גרסה). כשהזיכרון של
//: ``_firstOutsideCode`` מנוטרל, הסוגריים הפותחים גדלים פי 21.1–25.9; וכש-
//: ``_linkDestStop`` סורק מחדש בכל קריאה, הקישורים שלא נסגרים גדלים פי
//: 14.3–19.3 (3 הרצות לכל אחת, בכל גרסה).
//:
//: **שתי השורות של הכתובת החשופה** (``_matchInlineAutolink``) נוספו ב-13.12.2026
//: ונמדדו באותה שיטה, על node 22 בלבד: בקוד של היום ארבע השורות גדלות פי
//: 3.6–5.5 (6 הרצות לכל שורה). כשהסוגריים נספרים מחדש בכל סוגר שיורד מסוף
//: הכתובת, "כתובת שנגמרת בהרבה סוגרים" גדלה פי 15.6–17.5; וכשהתו שלפני הכתובת
//: נבדק אחרי הסריקה קדימה ולא לפניה, "סכימות צמודות לאות" גדלה פי 16.5–20.3
//: (3 הרצות לכל אחת). ושתי המוטציות הקודמות אינן מזיזות את שתי השורות החדשות
//: (פי 3.6–4.2). כל שורה למטה תופסת את אחת מארבע המוטציות, ורק אותה.
const INLINE_LINEAR_GROWTH_LIMIT = 12;

check('אינליין: הסריקה לינארית בשורה באורך תקרת הפתק', () => {
  // כל ``[`` מחפש ``]`` עד סוף השורה, וכל ``](`` מחפש את סוף היעד. בשורה של
  // הרבה פותחים שלא נסגרים, בלי הזיכרון של ``_firstOutsideCode`` ושל
  // ``_linkDestStop`` כל אחד מהם סורק מחדש את כל ההמשך — וזה ריבועי. הפלט
  // זהה עם הזיכרון ובלעדיו, ולכן רק הזמן תופס.
  //
  // **משווים זמן לזמן, ולא לתקרה בשניות** — שורה באורך התקרה מול רבע ממנה.
  // זו הצורה שבדיקת הלינאריות של סורק ה-CSS עברה אליה אחרי שנכשלה ב-CI על
  // תקרה קבועה (``docs/whats-new/2026-10.rst``, 12.10.2026): **זמן מעבד**
  // (``process.cpuUsage``) ולא זמן שעון, וסבבים לסירוגין עם הזמן הקצר ביותר
  // לכל גודל, כדי שהאטה רגעית לא תיפול רק על אחד מהם. **ארבעה פרסורים לכל
  // דגימה**: פרסור בודד ברבע מהתקרה נמשך פחות מאלפית שנייה, ובגודל כזה
  // הרעש של המדידה עצמה כבר מזיז את היחס.
  //
  // השורות דלות בהקצאות בכוונה — כמעט הכול טקסט אחד. שורה שמייצרת אלפי
  // קטעים (``[`א` `` שחוזר על עצמו) נמדדה עד פי 13.2 על הקוד של היום, בשורה
  // פי ארבעה מהתקרה — ופי 4.9–5.8 כשהזיכרון הצעיר של המנוע הוגדל
  // (``--max-semi-space-size=128``). כלומר איסוף הזבל, ולא הסריקה.
  const cap = SERVER_MAX_NOTE_CHARS;
  const cpuMs = () => { const u = process.cpuUsage(); return (u.user + u.system) / 1000; };
  const lines = {
    'סוגריים פותחים': (n) => '['.repeat(n - 1) + ']',
    'קישורים שלא נסגרים': (n) => '[a](b'.repeat(Math.floor(n / 5)),
    // כתובת חשופה (``_matchInlineAutolink``): הסוגריים נספרים פעם אחת, ולא מחדש בכל סוגר שיורד מהסוף.
    'כתובת שנגמרת בהרבה סוגרים': (n) => 'https://a/' + ')'.repeat(n - 10),
    // והתו שלפני הכתובת נבדק לפני הסריקה קדימה — אחרת כל סכימה שנדחית סורקת עד סוף השורה.
    'סכימות צמודות לאות': (n) => 'ahttps://'.repeat(Math.floor(n / 9)),
  };
  for (const [name, line] of Object.entries(lines)){
    const texts = [line(Math.floor(cap / 4)), line(cap)];
    const fastest = [Infinity, Infinity];
    for (let round = 0; round < 5; round += 1){
      texts.forEach((text, slot) => {
        const started = cpuMs();
        for (let k = 0; k < 4; k += 1) fileMgr._parseInline(text);
        fastest[slot] = Math.min(fastest[slot], cpuMs() - started);
      });
    }
    const growth = fastest[1] / fastest[0];
    if (!(growth < INLINE_LINEAR_GROWTH_LIMIT)){
      throw new Error(`${name}: הזמן גדל פי ${growth.toFixed(1)} כשהשורה גדלה פי 4 `
        + `(רבע: ${fastest[0].toFixed(2)}, מלאה: ${fastest[1].toFixed(2)} אלפיות שנייה של מעבד, לארבעה פרסורים)`);
    }
  }
});

// ---------- מארקדאון: סיווג בלוק ----------

check('בלוק: כותרות 1-3, ומעבר לרגיל', () => {
  eq(fileMgr._classifyLine('# א').kind, 'heading');
  eq(fileMgr._classifyLine('# א').level, 1);
  eq(fileMgr._classifyLine('### ג').level, 3);
  eq(fileMgr._classifyLine('#### ד').kind, 'plain');   // 4 = לא כותרת
  eq(fileMgr._classifyLine('#ללא רווח').kind, 'plain'); // #3262 בטוח
});

check('בלוק: ציטוט, קו, רשימות', () => {
  eq(fileMgr._classifyLine('> צ').kind, 'quote');
  eq(fileMgr._classifyLine('---').kind, 'hr');
  eq(fileMgr._classifyLine('- פ').kind, 'ul');
  eq(fileMgr._classifyLine('* פ').kind, 'ul');
  eq(fileMgr._classifyLine('1. פ').kind, 'ol');
  eq(fileMgr._classifyLine('1. פ').marker, '1.');
});

// ---------- מארקדאון: מתי התצוגה נפתחת ----------

check('פתיחה: טקסט רגיל נשאר textarea', () => {
  eq(fileMgr._hasRenderableMarkdown(['סתם טקסט', 'עוד שורה']), false);
  eq(fileMgr._hasRenderableMarkdown(['note_id ו-user_id']), false);
  eq(fileMgr._hasRenderableMarkdown(['כוכבית * בודדת']), false);
  eq(fileMgr._hasRenderableMarkdown(['קישור [x](javascript:y) פסול']), false);
});

check('פתיחה: מבנה מארקדאון פותח', () => {
  eq(fileMgr._hasRenderableMarkdown(['**מ**']), true);
  eq(fileMgr._hasRenderableMarkdown(['# כותרת']), true);
  eq(fileMgr._hasRenderableMarkdown(['- פריט']), true);
  eq(fileMgr._hasRenderableMarkdown(['```', 'code', '```']), true);
  eq(fileMgr._hasRenderableMarkdown(['ראה [כאן](https://x.com)']), true);
});

// ---------- מארקדאון: רינדור מלא ל-DOM ----------

function renderMd(mgr, content){
  const parts = makeNote(content);
  mgr._syncTaskView(parts.el);
  return parts;
}

check('רינדור: מרקר נבנה ל-DOM', () => {
  // שאר הסוגים האינליניים נבדקים גם ברמת ה-DOM ולא רק בפרסר. בלי זה
  // ``_appendInline`` יכול היה להפסיק לייצר ``<mark>`` בלי שאף טסט ייפול.
  const { view } = renderMd(mdMgr, 'לפני ==מסומן== אחרי');
  const mark = view.querySelector('mark.sticky-md-mark');
  eq(!!mark, true, 'נוצר mark.sticky-md-mark');
  eq(mark && mark.textContent, 'מסומן', 'התוכן');
  // ה-DOM המדומה מחזיר את השם באותיות קטנות, בדפדפן הוא גדולות.
  eq(mark && String(mark.tagName).toLowerCase(), 'mark', 'האלמנט הסמנטי ולא span');
});

check('רינדור: כל סוגי הבלוק נבנים', () => {
  const { el, view } = renderMd(mdMgr,
    '# כותרת\n> ציטוט\n---\n- פריט\n1. ממוספר\n**מודגש** רגיל');
  eq(!!view.querySelector('.sticky-md-h1'), true, 'H1');
  eq(!!view.querySelector('.sticky-md-quote'), true, 'ציטוט');
  eq(!!view.querySelector('.sticky-md-hr'), true, 'קו');
  eq(view.querySelectorAll('.sticky-md-li').length, 2, 'שני פריטי רשימה');
  eq(!!view.querySelector('.sticky-md-bold'), true, 'מודגש');
  eq(view.hidden, false, 'התצוגה גלויה');
});

check('רינדור: זריקה נשארת טקסט, לא תגית', () => {
  // **החוזה הקדוש.** ``createElement``+``textContent`` בלבד, ולכן
  // ``<script>`` לא יכול להפוך לתגית.
  const { view } = renderMd(mdMgr, '<script>alert(1)</script> **ok**');
  const text = view.textContent;
  eq(text.includes('<script>alert(1)</script>'), true, 'הסקריפט כטקסט');
  eq(!!view.querySelector('script'), false, 'ואין תגית script');
});

check('רינדור: קישור מקבל rel ו-target', () => {
  const { view } = renderMd(mdMgr, 'ראה [כאן](https://x.com)');
  const a = view.querySelector('.sticky-md-link');
  eq(a.getAttribute('href'), 'https://x.com');
  eq(a.getAttribute('target'), '_blank');
  eq(a.getAttribute('rel'), 'noopener noreferrer');
});

check('רינדור: קוד בתוך מודגש נבנה כ-code בתוך strong', () => {
  const { view } = renderMd(mdMgr, ',**מילים עם `קוד` בתוך הדגשה** -  לא מתרנדר');
  const bold = view.querySelector('.sticky-md-bold');
  eq(!!bold, true, 'יש מודגש');
  const code = bold && bold.querySelector('.sticky-md-code');
  eq(!!code, true, 'הקוד בתוך המודגש');
  eq(code && String(code.tagName).toLowerCase(), 'code', 'האלמנט code');
  eq(code && code.textContent, 'קוד', 'תוכן הקוד, בלי הגרשיים');
  eq(bold && bold.textContent, 'מילים עם קוד בתוך הדגשה', 'ובמודגש אין גרשיים');
});

check('רינדור: קוד בתוך קישור — הקישור נשאר קישור', () => {
  const { view } = renderMd(mdMgr, 'ראה [את `app.py`](https://x.com)');
  const a = view.querySelector('.sticky-md-link');
  eq(a.getAttribute('href'), 'https://x.com');
  eq(a.getAttribute('target'), '_blank');
  eq(a.getAttribute('rel'), 'noopener noreferrer');
  eq(!!a.querySelector('.sticky-md-code'), true, 'הקוד בתוך הקישור');
  eq(a.textContent, 'את app.py');
});

check('רינדור: קוד בתווית של קישור פסול — קוד, ובלי קישור', () => {
  const { view } = renderMd(mdMgr, '[`x`](javascript:alert(1))');
  eq(!!view.querySelector('.sticky-md-link'), false, 'אין קישור');
  const code = view.querySelector('.sticky-md-code');
  eq(code && code.textContent, 'x', 'הקוד מוצג כקוד');
  eq(view.textContent.includes('[x](javascript:alert(1))'), true, 'והשאר כפי שהוקלד');
});

check('רינדור: קוד בשורה נושא את מה שתצוגת המסמך נותנת לו', () => {
  // **כל קוד בשורה בפתק, בכל הקשר** — בשורה רגילה, בתוך מודגש ובתוך קישור (הבנייה הרקורסיבית של
  // ``_appendInlineSegments``), בכותרת, בפריט רשימה ובתא טבלה — **נבנה בדיוק כמו במסמך**: אותם מאפיינים ואותו תוכן.
  // קוד רגיל: ``dir="auto"``. שם קובץ עם עברית: ``dir="rtl"`` (``FileName.codeDir``), ואם הדפדפן היה מציג אותו עם
  // הסיומת באמצע — גם הסיומת ב-``<bdi>``.
  //
  // **הצפוי נגזר מ-markdown-it עם התוספים של תצוגת המסמך** (``docViewMarkdownIt``), על הטקסט של כל קוד בנפרד, ולא
  // מוקלד כאן. נופל על הקוד שלפני הפירוק (שם הקובץ נבנה עם ``dir="auto"`` ובלי ``<bdi>``), ועל הקוד שלפני ``dir`` כלל.
  const content = [
    '# כותרת עם `h()`',
    '`--flag` ו-`הפניות-שלא-חלו.md`',
    '**מודגש עם `b()`** ו-`Report-דוח-Q3.md`',
    '[קישור עם `app.py`](https://x.com)',
    '- פריט עם `li()` ו-`חילוץ-חיבור-וואטסאפ-myAgent.md`',
    'שם שמתחיל באנגלית: `pdf-עברי-ל-markdown-אפיון-גרסה-ראשונה.md`',
    '',
    '| שם | ערך |',
    '|---|---|',
    '| `foo()` מחזיר ערך | `מדריך-תצוגת-Markdown-RTL.md` |',
  ].join('\n');
  const { view } = renderMd(mdMgr, content);
  const codes = view.querySelectorAll('.sticky-md-code');
  // כמה קטעי קוד יש בתוכן — נספר ממנו ולא מוקלד, כדי שהוספת שורה לא תשאיר אותה מחוץ לבדיקה.
  eq(codes.length, content.split('`').length >> 1, 'כל קטעי הקוד נבנו');
  for (const code of codes) {
    eq(nodeHtml(code), mdDoc.renderInline('`' + code.textContent + '`'), `הקוד "${code.textContent}"`);
  }
  // שני הסוגים באמת נבדקו: בלי זה, פירוק שנשבר בשני הצדדים יחד היה עובר כאן.
  const split = codes.filter((c) => c.children.some((k) => String(k.tagName).toLowerCase() === 'bdi'));
  eq(split.map((c) => c.textContent).sort().join(' | '),
    ['Report-דוח-Q3.md', 'חילוץ-חיבור-וואטסאפ-myAgent.md', 'מדריך-תצוגת-Markdown-RTL.md'].sort().join(' | '),
    'שלושת שמות הקבצים מפורקים, וכל השאר לא');
  eq(split.every((c) => c.getAttribute('dir') === 'rtl'), true, 'שם מפורק מקבל dir="rtl"');
  const rest = codes.filter((c) => !split.includes(c));
  const hebrewNames = ['הפניות-שלא-חלו.md', 'pdf-עברי-ל-markdown-אפיון-גרסה-ראשונה.md'];
  eq(rest.filter((c) => c.getAttribute('dir') === 'rtl').map((c) => c.textContent).sort().join(' | '),
    [...hebrewNames].sort().join(' | '), 'שם קובץ עברי שלא מפורק — dir="rtl" בלי <bdi>, גם כשהוא מתחיל באנגלית');
  eq(rest.filter((c) => !hebrewNames.includes(c.textContent)).every((c) => c.getAttribute('dir') === 'auto'), true,
    'כל השאר dir="auto"');
});

check('CSS: לקוד בשורה, בפתק ובשם של כרטיס, אין direction ואין unicode-bidi', () => {
  // הכיוון של קוד בשורה הוא ``dir="auto"`` שנכתב על האלמנט (``_appendInlineSegments`` בפתק, ``fillTitle`` ב-
  // ``note-cards.js``), והבידוד מגיע מגיליון הסגנון של הדפדפן. ``direction`` בכלל של המחבר גובר על הכיוון ש-``dir``
  // קובע, ו-``unicode-bidi`` גובר על הבידוד — שניהם בשקט. כך היה עד נובמבר 2026, כש-``.sticky-md-code`` הצהיר
  // ``direction: ltr`` ו-``unicode-bidi: embed``: נמדד בכרומיום שגם עם ``dir="auto"`` על הקוד, הכלל ההוא השאיר שם קובץ
  // עברי הפוך. בדיקות הדפדפן (``tests/test_sticky_inline_code_dir_browser.py``) מודדות את התוצאה על המסך, אבל אינן
  // רצות ב-CI; השומר הזה כן.
  //
  // ההערות מוסרות לפני הבדיקה, כי ההסבר ב-CSS מזכיר את שתי התכונות בשמן.
  const targets = [['sticky-md-render.css', 'sticky-md-code'], ['note-cards.css', 'archive-card-code']];
  for (const [file, cls] of targets) {
    const css = fs.readFileSync(path.join(__dirname, '..', 'webapp', 'static', 'css', file), 'utf8')
      .replace(/\/\*[\s\S]*?\*\//g, '');
    // כלל שהמחלקה היא הנושא שלו (החלק האחרון בסלקטור), ולא ``.sticky-md-code-block`` או אב של משהו אחר.
    const subject = new RegExp(`\\.${cls}(?![\\w-])[^\\s>+~]*$`);
    const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
      .filter((m) => m[1].split(',').some((sel) => subject.test(sel.trim())));
    eq(rules.length > 0, true, `נמצאו כללים של .${cls} ב-${file}`);
    const offending = rules.filter((m) => /(^|[;\s])(direction|unicode-bidi)\s*:/.test(m[2])).map((m) => m[1].trim());
    eq(offending.join(' | '), '', `כללים של .${cls} ב-${file} שמצהירים direction או unicode-bidi`);
  }
});

check('רינדור: בלוק קוד — הגדרות אינן מוצגות, התוכן ליטרלי', () => {
  const { view } = renderMd(mdMgr, '```\na*b*\n```');
  const pre = view.querySelectorAll('.sticky-md-pre');
  eq(pre.length, 1, 'שורת התוכן בלבד — שתי הגדרות נצרכו ואינן מוצגות');
  // התוכן בקוד אינו מפורש לאינליין — אין ``em``, והטקסט **מלא**.
  eq(!!view.querySelector('.sticky-md-italic'), false, 'אין נטוי בתוך קוד');
  eq(pre[0].textContent, 'a*b*', 'שורת התוכן ליטרלית, כולל הכוכביות');
  eq(!!view.querySelector('.sticky-md-code-block'), true, 'ונבנתה עוטפת לבלוק');
});

check('רינדור: משימה בגדר קוד — ליטרלית, אבל סופרת בסידור (מארקדאון דלוק)', () => {
  // **חוזה הסידור מול השרת.** ``sticky_notes_tasks`` סופר כל שורת
  // ``- [ ]``, כולל בתוך גדר. לכן המשימה שבגדר אינה אינטראקטיבית, אבל
  // הסידור שלה **נצרך**: המשימה האמיתית שאחריה היא אינדקס 1, לא 0.
  // אחרת הלקוח שולח 0 והשרת מסמן את זו שבגדר.
  const { view } = renderMd(mdMgr, '```\n- [ ] בקוד\n```\n- [ ] אמיתי');
  const boxes = view.querySelectorAll('.sticky-task-box');
  eq(boxes.length, 1, 'רק המשימה שמחוץ לגדר אינטראקטיבית');
  eq(boxes[0].dataset.taskIndex, '1', 'והסידור שלה 1 — כמו שהשרת סופר');
  const pre = view.querySelectorAll('.sticky-md-pre');
  eq(pre[0].textContent, '- [ ] בקוד', 'הדוגמה בגדר נשארה ליטרלית');
});

check('רינדור: משימה בגדר — הסידור עקבי גם כשמארקדאון כבוי', () => {
  // מארקדאון כבוי: אין פרסור גדר כלל, ולכן שתי שורות ה-``- [ ]`` הן
  // תיבות אינטראקטיביות 0 ו-1 — וזה **גם** מה שהשרת סופר. עקביות בשני
  // המצבים.
  const off = new StickyNotesManager({ board: 'md-off-fence', markdown: false });
  const parts = makeNote('```\n- [ ] בקוד\n```\n- [ ] אמיתי');
  off._syncTaskView(parts.el);
  const boxes = parts.view.querySelectorAll('.sticky-task-box');
  eq(boxes.length, 2, 'בלי פרסור גדר — שתי התיבות אינטראקטיביות');
  eq(boxes[0].dataset.taskIndex, '0', 'הראשונה 0');
  eq(boxes[1].dataset.taskIndex, '1', 'השנייה 1 — כמו השרת');
});


check('פתיחה: קישור פסול לפני מארקדאון תקין — עדיין נפתח', () => {
  // ``_lineHasInline`` סורק את כל ההתאמות. קישור פסול ראשון לא מסתיר
  // את המודגש שאחריו.
  eq(mdMgr._hasRenderableMarkdown(['[x](javascript:y) ואז **מ**']), true);
  const { view } = renderMd(mdMgr, '[x](javascript:y) ואז **מ**');
  eq(!!view.querySelector('.sticky-md-bold'), true, 'המודגש מרונדר');
  eq(!!view.querySelector('.sticky-md-link'), false, 'והקישור הפסול נשאר טקסט');
});

check('פתק קובץ: מארקדאון דלוק כברירת מחדל, כמו בלוח', () => {
  // ברירת המחדל אחידה לכל היעדים. היא הייתה פעם כבויה בפתקי קובץ מתוך
  // חשש שרינדור אוטומטי הוא שינוי שקט — אבל הדגל לבדו אינו מרנדר כלום,
  // ולכן מה שהשתנה הוא רק פתקים שכבר מכילים מבנה מארקדאון.
  eq(fileMgr.markdown, true, 'פתק קובץ — דלוק');
  eq(mdMgr.markdown, true, 'פתק לוח — דלוק');
  const parts = makeNote('# כותרת\n**מ**');
  fileMgr._syncTaskView(parts.el);
  eq(!!parts.view.querySelector('.sticky-md-h1'), true, 'מרונדר בפתק קובץ');
  eq(parts.ta.hidden, true, 'וה-textarea מוסתר');
});

check('פתק קובץ בלי מבנה מארקדאון נשאר תיבת עריכה', () => {
  // **זה מה שמחזיק את רדיוס השינוי קטן.** ``_syncTaskView`` דורש גם את
  // הדגל וגם מבנה בפועל, ולכן הדלקת ברירת המחדל אינה נוגעת בפתקי טקסט.
  // בלי הבדיקה הזו, הדלקה גורפת הייתה נראית זהה בטסטים.
  const parts = makeNote('סתם טקסט בלי שום מבנה');
  fileMgr._syncTaskView(parts.el);
  eq(parts.ta.hidden, false, 'ה-textarea גלוי');
  eq(parts.view.hidden, true, 'והתצוגה מוסתרת');
});

check('רינדור: charOffset נשמר לכל שורה', () => {
  // לחיצה חוזרת-לעריכה תלויה בזה. שורה עם מודגש וקוד סופרת על הגלם.
  const { view } = renderMd(mdMgr, 'אחת\n**שתיים** `קוד`\nשלוש');
  const rows = view.querySelectorAll('.sticky-task-line');
  eq(rows[0].dataset.charOffset, '0', 'שורה 1');
  eq(rows[1].dataset.charOffset, '4', 'שורה 2 — אחרי "אחת\\n"');
  eq(rows[2].dataset.charOffset, '20', 'שורה 3 — נספר על הגלם, לא על המרונדר');
});

// ---------- רשימות מקוננות ----------
//
// המודל נמדד מול ``markdown-it@14.1.0``, אותה ספרייה שמרנדרת את תצוגת
// ה-Markdown בריפו, ולכן היא הצרכן שהפתק צריך להסכים איתו על מה מקונן.
// הכלל: פריט נסגר כשההזחה של השורה הבאה **אינה מגיעה לעמודת התוכן שלו**.

/** עומקי הרשימה בכל שורה, לפי מחלקות ``is-depth-N``. */
function depths(view){
  return view.querySelectorAll('.sticky-task-line').map((r) => {
    for (let d = 1; d <= 9; d += 1) if (r.classList.contains('is-depth-' + d)) return d;
    return 0;
  });
}

check('קינון: רוחב הזחה — טאב מתקדם לעמודה שמתחלקת ב-4', () => {
  eq(mdMgr._indentCols(''), 0, 'ריק');
  eq(mdMgr._indentCols('   '), 3, 'שלושה רווחים');
  eq(mdMgr._indentCols('\t'), 4, 'טאב מעמודה 0');
  eq(mdMgr._indentCols(' \t'), 4, 'רווח ואז טאב — עדיין עמודה 4, לא 5');
  eq(mdMgr._indentCols('\t\t'), 8, 'שני טאבים');
  eq(mdMgr._indentCols('\t', 2), 4, 'טאב מעמודה 2');
  eq(mdMgr._indentCols('\t', 4), 8, 'טאב מעמודה 4 מדלג לתחנה הבאה');
});

check('קינון: עמודת התוכן של פריט', () => {
  const cc = (line) => mdMgr._listContentCol(line, mdMgr._classifyLine(line));
  eq(cc('- א'), 2, '"- " → עמודה 2');
  eq(cc('1. א'), 3, '"1. " → עמודה 3');
  eq(cc('12. א'), 4, '"12. " → עמודה 4');
  eq(cc('  - א'), 4, 'הזחה נספרת');
  // מעבר לארבעה רווחים זה בלוק קוד מוזח בתוך הפריט, ולכן ההזחה חוזרת ל-1.
  eq(cc('-      א'), 2, 'שישה רווחים → 1');
  eq(cc('-    א'), 5, 'ארבעה רווחים עדיין נספרים');
});

check('קינון: רשימה לא ממוספרת — שתי רמות', () => {
  const { view } = renderMd(mdMgr,
    '- פריט ראשון\n- פריט שני\n  - תת-פריט 2.1\n  - תת-פריט 2.2\n    - תת-תת-פריט\n- פריט שלישי');
  // בדיוק מה ש-markdown-it החזיר על אותו קלט: 0,0,1,1,2,0
  eq(depths(view).join(','), '0,0,1,1,2,0');
});

check('קינון: רשימה ממוספרת — הזחה של שלושה רווחים', () => {
  const { view } = renderMd(mdMgr,
    '1. שלב ראשון\n2. שלב שני\n   1. תת-שלב 2.1\n   2. תת-שלב 2.2\n3. שלב שלישי');
  eq(depths(view).join(','), '0,0,1,1,0');
});

check('קינון: המספר המוצג הוא מה שהוקלד, גם בתת-רשימה', () => {
  // התצוגה היא ראי חד-כיווני של המקור. מספור מחדש היה מציג משהו שאינו
  // כתוב בפתק.
  const { view } = renderMd(mdMgr, '2. שני\n   7. שבע');
  const bullets = view.querySelectorAll('.sticky-md-bullet');
  eq(bullets[0].textContent, '2.');
  eq(bullets[1].textContent, '7.');
});

check('קינון: התבליט משתנה עם העומק', () => {
  // נמדד בכרומיום: ``disc`` ← ``circle`` ← ``square``, והאחרון חוזר.
  const { view } = renderMd(mdMgr, '- א\n  - ב\n    - ג\n      - ד');
  const bullets = view.querySelectorAll('.sticky-md-bullet');
  eq(bullets.map((b) => b.textContent).join(''), '•◦▪▪');
});

check('קינון: רווח אחד אינו מגיע לעמודת התוכן — אחים, לא בן', () => {
  // זה מה שמבדיל בין "עמודת התוכן קובעת" לבין "כל הזחה = רמה".
  // נמדד מול markdown-it: שני הפריטים באותה רמה.
  const { view } = renderMd(mdMgr, '- א\n - ב');
  eq(depths(view).join(','), '0,0');
});

check('קינון: שורת צ\'קבוקס מוזחת מקבלת את אותו עומק', () => {
  const { view } = renderMd(mdMgr, '- [ ] משימה\n  - [ ] תת-משימה\n  - תת-פריט');
  eq(depths(view).join(','), '0,1,1', 'הצ\'קבוקס והפריט באותה רמה');
  eq(view.querySelectorAll('.sticky-task-box').length, 2, 'שתי תיבות סימון');
});

check('קינון: שורת צ\'קבוקס מזינה את מחסנית העומק', () => {
  // הבאג שהמבנה הזה מונע: כשהסיווג ישב בענף ה-wantMd בלבד, שורת המשימה
  // לא נכנסה למחסנית, והפריט שאחריה יצא בעומק 0 במקום 1.
  const { view } = renderMd(mdMgr, '- [ ] משימה\n  - תת-פריט');
  eq(depths(view).join(','), '0,1');
});

check('קינון: אינדקס המשימות אינו זז בגלל הזחה', () => {
  // ההתאמה מול ``sticky_notes_tasks`` בשרת היא מה שקובע איזו שורה
  // תסומן. הזחה היא תצוגה בלבד ואסור לה לגעת בסידור.
  const { view } = renderMd(mdMgr, '- [ ] א\n  - [ ] ב\n- פריט\n    - [x] ג');
  const boxes = view.querySelectorAll('.sticky-task-box');
  eq(boxes.length, 3, 'שלוש תיבות');
  eq(boxes.map((b) => b.dataset.taskIndex).join(','), '0,1,2', 'סידור רציף');
  eq(boxes[2].checked, true, 'המסומנת היא השלישית');
});

check('קינון: charOffset נשמר גם ברשימה מקוננת', () => {
  // החוזה הקדוש של המנוע: כל שורת מקור היא אלמנט אחד עם ההיסט שלה.
  // הזחה לא מקפלת שורות ולא מזיזה את החשבון.
  const content = '- א\n  - ב\n    - ג\nאחרי';
  const { view } = renderMd(mdMgr, content);
  const rows = view.querySelectorAll('.sticky-task-line');
  eq(rows.map((r) => Number(r.dataset.charOffset)).join(','),
     [0, content.indexOf('  - ב'), content.indexOf('    - ג'), content.indexOf('אחרי')].join(','));
});

check('קינון: שורה ריקה אינה סוגרת רשימה', () => {
  // נמדד מול markdown-it — גם שורה ריקה אחת וגם שתיים.
  const one = renderMd(mdMgr, '- א\n\n  - ב');
  eq(depths(one.view).join(','), '0,0,1', 'שורה ריקה אחת');
  const two = renderMd(mdMgr, '- א\n\n\n  - ב');
  eq(depths(two.view).join(','), '0,0,0,1', 'שתי שורות ריקות');
});

check('קינון: כותרת, קו מפריד וטקסט בעמודה 0 סוגרים רשימה', () => {
  const h = renderMd(mdMgr, '- א\n# כותרת\n  - ב');
  eq(depths(h.view).join(','), '0,0,0', 'כותרת');
  const hr = renderMd(mdMgr, '- א\n---\n  - ב');
  eq(depths(hr.view).join(','), '0,0,0', 'קו מפריד');
  // סטייה מכוונת מ-markdown-it, ששם רואה בשורה כזו המשך פסקה של הפריט.
  // בפתק כל שורת מקור היא שורת תצוגה נפרדת, ואין המשך פסקה.
  const t = renderMd(mdMgr, '- א\nטקסט\n  - ב');
  eq(depths(t.view).join(','), '0,0,0', 'שורת טקסט');
});

check('קינון: גדר מוזחת לתוך פריט אינה סוגרת אותו', () => {
  const { view } = renderMd(mdMgr, '- א\n  ```\n  - לא רשימה\n  ```\n  - ב');
  const d = depths(view);
  eq(d[0], 0, 'הפריט הראשון');
  eq(d.pop(), 1, 'הפריט שאחרי הגדר חוזר לעומק שלו');
  eq(view.querySelectorAll('.sticky-md-pre').length, 1, 'שורת תוכן אחת');
});

check('קינון: טבלה בעמודה 0 סוגרת רשימה', () => {
  const { view } = renderMd(mdMgr, '- א\n| א | ב |\n| --- | --- |\n| 1 | 2 |\n  - ב');
  eq(depths(view).pop(), 0, 'הפריט שאחרי הטבלה חוזר לעומק 0');
});

// ---------- גבול בלוק סוגר לפי ההזחה של עצמו ----------
//
// שורה נשארת בתוך פריט כל עוד ההזחה שלה מגיעה לעמודת התוכן שלו. לכן
// בלוק בעמודה 0 סוגר את הרשימה, ובלוק שמוזח לתוך הפריט נשאר בתוכו —
// **בלי קשר לסוג הבלוק.** לפני התיקון שורת גדר לא נגעה במחסנית כלל
// וכל בלוק אחר איפס אותה לגמרי, כלומר שתי התנהגויות שגויות בכיוונים
// הפוכים. כל המקרים כאן נמדדו מול markdown-it.

check('סגירה: _closeListsAbove סוגר רק את מה שמעל ההזחה', () => {
  const st = [2, 4, 6];
  mdMgr._closeListsAbove(st, 6);
  eq(st.join(','), '2,4,6', 'הזחה ששווה לעמודת התוכן נשארת בפנים');
  mdMgr._closeListsAbove(st, 5);
  eq(st.join(','), '2,4', 'הזחה נמוכה יותר סוגרת את הפנימי בלבד');
  mdMgr._closeListsAbove(st, 0);
  eq(st.join(','), '', 'עמודה 0 סוגרת הכול');
  mdMgr._closeListsAbove(st, 0);
  eq(st.join(','), '', 'ומחסנית ריקה אינה נשברת');
});

check('סגירה: _lineIndentCols הוא התשובה היחידה להזחה', () => {
  eq(mdMgr._lineIndentCols('- א'), 0);
  eq(mdMgr._lineIndentCols('  - א'), 2);
  eq(mdMgr._lineIndentCols('\t```'), 4, 'טאב בשורת גדר, לא רק ברשימה');
  eq(mdMgr._lineIndentCols('   # כותרת'), 3);
  eq(mdMgr._lineIndentCols(''), 0);
});

check('גדר: פתיחה בעמודה 0 סוגרת את הרשימה', () => {
  // הבאג שדווח: הגדר לא נגעה במחסנית, ולכן ``  - ב`` שאחריה יצא תת-פריט
  // של ``- א`` — למרות שהגדר בעמודה 0 סיימה את הרשימה.
  // ארבע שורות תצוגה ולא חמש: הבלוק נצרך שלם ומייצר כותרת ושורת תוכן,
  // במקום שלוש שורות (גדר, תוכן, גדר).
  const { view } = renderMd(mdMgr, '- א\n```\n- לא רשימה\n```\n  - ב');
  eq(depths(view).join(','), '0,0,0,0');
  const rows = view.querySelectorAll('.sticky-task-line');
  const last = rows[rows.length - 1];
  eq(last.classList.contains('is-depth-1'), false, 'ואין מחלקת עומק על השורה שאחריה');
  eq(last.classList.contains('sticky-md-li'), true, 'והיא עדיין פריט רשימה');
});

check('גדר: פתיחה שאינה מגיעה לעמודת התוכן סוגרת גם היא', () => {
  // רווח אחד אינו מגיע לעמודה 2 שבה מתחיל הטקסט של ``- א``.
  const { view } = renderMd(mdMgr, '- א\n ```\n x\n ```\n  - ב');
  eq(depths(view).join(','), '0,0,0,0');
});

check('גדר: מקוננת סוגרת רק את מה שמעליה', () => {
  // הגדר בעמודה 2 סוגרת את ``  - ב`` (עמודת תוכן 4) ומשאירה את ``- א``
  // (עמודת תוכן 2) פתוח, ולכן ``    - ג`` יוצא רמה 1 ולא רמה 2.
  const { view } = renderMd(mdMgr, '- א\n  - ב\n  ```\n  x\n  ```\n    - ג');
  eq(depths(view).join(','), '0,1,0,0,1');
  const rows = view.querySelectorAll('.sticky-task-line');
  const last = rows[rows.length - 1];
  eq(last.classList.contains('is-depth-1'), true, 'מחלקת רמה 1');
  eq(last.classList.contains('is-depth-2'), false, 'ולא רמה 2');
});

check('בלוק מוזח לתוך פריט אינו סוגר אותו', () => {
  const h = renderMd(mdMgr, '- א\n  # כותרת\n  - ב');
  eq(depths(h.view).join(','), '0,0,1', 'כותרת מוזחת');
  const hr = renderMd(mdMgr, '- א\n  ---\n  - ב');
  eq(depths(hr.view).join(','), '0,0,1', 'קו מפריד מוזח');
  const q = renderMd(mdMgr, '- א\n  > ציטוט\n  - ב');
  eq(depths(q.view).join(','), '0,0,1', 'ציטוט מוזח');
  const t = renderMd(mdMgr, '- א\n  טקסט\n  - ב');
  eq(depths(t.view).join(','), '0,0,1', 'טקסט מוזח');
});

check('טבלה מוזחת לתוך פריט אינה סוגרת אותו', () => {
  const { view } = renderMd(mdMgr, '- א\n  | א | ב |\n  | --- | --- |\n  | 1 | 2 |\n  - ב');
  eq(depths(view).pop(), 1, 'הפריט שאחרי הטבלה נשאר בתוך הפריט שמעליה');
});

check('גדר: סגירה באותה הזחה — ההחרגה היא no-op הוכיח', () => {
  // התיעוד טוען שהחרגת שורת הסגירה מהכלל אינה בחירה אלא no-op, כל עוד
  // היא באותה הזחה שבה נפתחה: הפותחת כבר הוציאה כל פריט שמעל אותה
  // עמודה, ובתוך הגדר שום דבר אינו נדחף. זו טענה בת-בדיקה, ולכן היא
  // נבדקת ולא נשארת פרוזה.
  const stack = [2, 4];
  mdMgr._closeListsAbove(stack, 4);          // הגדר הפותחת, בעמודה 4
  const afterOpen = stack.join(',');
  mdMgr._closeListsAbove(stack, 4);          // אותה הזחה — הסגירה
  eq(stack.join(','), afterOpen, 'הרצה שנייה באותה הזחה אינה משנה דבר');
  eq(afterOpen, '2,4', 'ושתי הרמות נשארו פתוחות');
});

check('גדר: רק ההזחה של שורת הפתיחה קובעת', () => {
  // הטענה שעמוד המשתמש מבטיח, בארבעת הצירופים: הבלוק שייך למקום שבו
  // הוא **נפתח**, והזחת שורת הסגירה אינה משנה דבר. בלי הבדיקה הזו
  // ההבטחה שבתיעוד הייתה פרוזה שאפשר לשבור בשקט.
  const build = (open, close) =>
    ['- א', ' '.repeat(open) + '```', '  x', ' '.repeat(close) + '```', '  - ב'].join('\n');
  const last = (c) => depths(renderMd(mdMgr, c).view).pop();

  eq(last(build(0, 0)), 0, 'נפתחה בעמודה 0, נסגרה בעמודה 0 — הרשימה הסתיימה');
  eq(last(build(0, 2)), 0, 'נפתחה בעמודה 0, נסגרה מוזחת — עדיין הסתיימה');
  eq(last(build(2, 2)), 1, 'נפתחה מוזחת, נסגרה מוזחת — הפריט נשאר בפנים');
  eq(last(build(2, 0)), 1, 'נפתחה מוזחת, נסגרה בעמודה 0 — עדיין בפנים');
});

check('גדר: סגירה מוזחת החוצה — סטייה מתועדת, לא באג', () => {
  // ``- א`` (עמודת תוכן 2), גדר שנפתחת בעמודה 2 ונסגרת בעמודה 0.
  //
  // **הפער אינו במחסנית, ולכן גם לא ייסגר שם.** נמדד על כל צירוף של
  // הזחת פותחת × סוגרת × הפריט שאחריה: מימוש שבו גם שורת הסגירה
  // מעדכנת את המחסנית אינו מנצח באף צירוף — בשישה-עשר שני המימושים
  // תואמים ל-markdown-it, ובעשרים אף אחד לא. במקרה הזה הקוד נותן 0,1,
  // המימוש ההוא נותן 0,0, ו-markdown-it נותן 0 בלבד: שם הסגירה
  // המוזחת אינה סוגרת את הגדר כלל אלא מסיימת את הפריט, והתו נקרא
  // כפתיחת גדר חדשה שבולעת את שאר הפתק לבלוק קוד. השורש הוא התאמת
  // גדרות מודעת-מכולה, שהמנוע הזה אינו מממש בכוונה.
  //
  // הבדיקה מצמידה את ההתנהגות כדי שהיא תהיה החלטה ולא פער שנשכח.
  const { view } = renderMd(mdMgr, '- א\n  ```\n  x\n```\n  - ב');
  eq(depths(view).join(','), '0,0,0,1', 'הפריט שאחרי הסגירה נשאר בתוך הפריט שמעליו');
});

check('קינון: התקרה עוצרת את ההזחה ולא את התצוגה', () => {
  const deep = ['- 0', '  - 1', '    - 2', '      - 3', '        - 4',
                '          - 5', '            - 6'].join('\n');
  const { view } = renderMd(mdMgr, deep);
  eq(depths(view).join(','), '0,1,2,3,4,5,5', 'עומק 6 מקבל את מחלקת רמה 5');
  eq(view.querySelectorAll('.sticky-md-li').length, 7, 'וכל שבע השורות מוצגות');
});

check('קינון: מארקדאון כבוי — אין הזחה', () => {
  // כיבוי מציג את התוכן הגולמי כפי שהוקלד, וההזחה היא עיצוב מארקדאון.
  const off = new StickyNotesManager({ board: 'b-nest-off', markdown: false });
  const parts = makeNote('- [ ] א\n  - [ ] ב');
  off._syncTaskView(parts.el);
  eq(depths(parts.view).join(','), '0,0');
  eq(parts.view.querySelectorAll('.sticky-task-box').length, 2, 'הצ\'קבוקסים עדיין עובדים');
});

check('קינון: ה-CSS מזיח בפועל, ובכיוון הלוגי', () => {
  // **שומר טקסטואלי, לא מדידה.** ההזחה נמדדה בכרומיום ב-RTL — התבליט
  // זז מ-393.2 ל-379.2 ל-365.1 פיקסלים לאורך שלוש הרמות, ועל הקוד
  // שלפני התיקון כל השורות ישבו על 393.2. Playwright אינו בתלויות
  // הפרויקט ולכן ההארנס לא נשאר כאן; מה שנשאר הוא הבדיקה שההחלטה לא
  // בוטלה בשקט.
  const css = fs.readFileSync(
    path.join(__dirname, '..', 'webapp', 'static', 'css', 'sticky-md-render.css'), 'utf8');
  eq(/--sticky-li-indent\s*:/.test(css), true, 'הטוקן מוגדר');
  for (let d = 1; d <= 5; d += 1) {
    eq(css.includes('.sticky-task-line.is-depth-' + d), true, 'כלל לרמה ' + d);
  }
  // המחלקה על ``.sticky-task-line`` ולא על ``.sticky-md-li``: זה האלמנט
  // המשותף לשורת רשימה ולשורת צ'קבוקס, ובלעדיו צ'קבוקס מוזח לא מוזח.
  eq(/\.sticky-md-li\.is-depth-/.test(css), false, 'המחלקה על שורת המקור, לא על פריט הרשימה');
  // ``padding-inline-start`` ולא ``padding-left`` — הפתקים בעברית, וכלל
  // פיזי היה מזיח מהצד הלא נכון. נמדד: ``padding-right`` הוא שקיבל ערך.
  const depthRules = css.split('\n').filter((l) => l.includes('.sticky-task-line.is-depth-'));
  eq(depthRules.length, 5, 'חמישה כללים');
  eq(depthRules.every((l) => l.includes('padding-inline-start')), true, 'תכונה לוגית בכל הכללים');
  eq(depthRules.some((l) => /padding-(left|right)\s*:/.test(l)), false, 'ואין תכונה פיזית');
  // כל כלל **מפנה** לטוקן. בלי זה שינוי שם של הטוקן משאיר את ההגדרה
  // ואת הכללים במקומם, ה-``calc`` נשבר, וההזחה יורדת ל-0 בשקט.
  eq(depthRules.every((l) => l.includes('var(--sticky-li-indent)')), true, 'כל כלל מפנה לטוקן');
});

check('רינדור: מארקדאון כבוי מציג טקסט גולמי', () => {
  const off = new StickyNotesManager({ board: 'b-off', markdown: false });
  const parts = makeNote('# כותרת\n**מודגש**');
  off._syncTaskView(parts.el);
  eq(!!parts.view.querySelector('.sticky-md-h1'), false, 'אין רינדור כותרת');
  // בלי צ'קבוקס ובלי מארקדאון — נשאר textarea
  eq(parts.view.hidden, true, 'התצוגה מוסתרת');
  eq(parts.ta.hidden, false, 'ה-textarea גלוי');
});

check('רינדור: setMarkdown מכבה ומנקה', () => {
  const parts = makeNote('# כותרת');
  mdMgr.notes.set('md-toggle', { el: parts.el, data: { id: 'md-toggle' } });
  parts.el.dataset.noteId = 'md-toggle';
  mdMgr._syncTaskView(parts.el);
  eq(!!parts.view.querySelector('.sticky-md-h1'), true, 'דלוק — מרונדר');

  mdMgr.setMarkdown(false);
  // **הניקוי ביציאה.** בלי ``view.textContent=''`` הצומת שרד ב-DOM המוסתר.
  eq(!!parts.view.querySelector('.sticky-md-h1'), false, 'כבוי — נוקה');
  mdMgr.setMarkdown(true);
  mdMgr.notes.delete('md-toggle');
});

// ---------- נתיב המקלדת של התצוגה ----------
//
// אירוע מדומה עם ``preventDefault`` שסופר את עצמו, ו-``target`` שהוא
// FakeEl. המתודות חולצו מהסגורים בדיוק כדי שאפשר יהיה לבדוק אותן כאן.

function keyEvent(key, target){
  return { key, target, _prevented: false, preventDefault(){ this._prevented = true; } };
}
function linkTarget(){
  const a = new FakeEl('a');
  a.className = 'sticky-md-link';
  const row = new FakeEl('div'); row.className = 'sticky-task-line';
  row.dataset = { charOffset: '0' };
  row.appendChild(a);   // מגדיר parentNode, כך ש-closest מטפס אמיתית
  return a;
}

check('מקלדת: Enter על קישור אינו מבטל ואינו נכנס לעריכה', () => {
  const { el } = registerNote(fileMgr, 'kbd-enter', 'ראה קישור');
  FakeEl.focused = null;
  const ev = keyEvent('Enter', linkTarget());
  fileMgr._viewKeydown(el, ev);
  eq(ev._prevented, false, 'לא בוטל — הדפדפן מפעיל את הקישור');
  eq(FakeEl.focused, null, 'ולא נכנס לעריכה (אין focus)');
});

check('מקלדת: Space על קישור מבטל (בולם גלילה) ולא נכנס לעריכה', () => {
  const { el } = registerNote(fileMgr, 'kbd-space', 'ראה קישור');
  FakeEl.focused = null;
  const ev = keyEvent(' ', linkTarget());
  fileMgr._viewKeydown(el, ev);
  eq(ev._prevented, true, 'בוטל — Space לא גולל את הדף');
  eq(FakeEl.focused, null, 'אבל גם לא נכנס לעריכה על קישור');
});

check('מקלדת: Enter על טקסט רגיל נכנס לעריכה', () => {
  const { el, ta } = registerNote(fileMgr, 'kbd-text', 'שורת טקסט');
  const row = new FakeEl('div'); row.className = 'sticky-task-line'; row.dataset = { charOffset: '0' };
  const span = new FakeEl('span'); row.appendChild(span);
  const ev = keyEvent('Enter', span);
  fileMgr._viewKeydown(el, ev);
  eq(ev._prevented, true, 'בוטל — נכנסים לעריכה');
  eq(FakeEl.focused === ta, true, 'ה-textarea קיבל focus');
});

check('מקלדת: מקש אחר אינו עושה כלום', () => {
  const { el } = registerNote(fileMgr, 'kbd-other', 'טקסט');
  const ev = keyEvent('a', linkTarget());
  fileMgr._viewKeydown(el, ev);
  eq(ev._prevented, false, 'לא בוטל');
});

// -- היעד השלישי: קובץ בריפו ממורר --

check('repo+path נקראים כיעד ריפו', () => {
  const m = new StickyNotesManager({ repo: 'CodeBot', path: 'webapp/app.py' });
  eq(m.repoTarget.repo, 'CodeBot', 'repo');
  eq(m.repoTarget.path, 'webapp/app.py', 'path');
  eq(m.boardId, null, 'boardId');
  eq(m.fileId, null, 'fileId');
});

check('כתובת ה-API של יעד ריפו שומרת על הלוכסנים במבנה', () => {
  // ``<path:repo_path>`` מצפה למבנה, לא למחרוזת מקודדת: encodeURIComponent
  // על הנתיב כולו היה הופך ``/`` ל-``%2F`` והראוט לא היה מותאם כלל.
  const m = new StickyNotesManager({ repo: 'CodeBot', path: 'webapp/app.py' });
  eq(m._scopeUrl, '/api/sticky-notes/repo/CodeBot/webapp/app.py');
});

check('רכיב נתיב עם תו מיוחד מקודד לחוד', () => {
  const m = new StickyNotesManager({ repo: 'My Repo', path: 'a b/c#d.py' });
  eq(m._scopeUrl, '/api/sticky-notes/repo/My%20Repo/a%20b/c%23d.py');
});

check('מפתח הקאש של ריפו נפרד מקובץ ומלוח', () => {
  // בלי ההפרדה, ריפו וקובץ עם אותה מחרוזת היו חולקים קאש ומרנדרים זה את
  // הפתקים של זה — בדיוק הבאג שכבר נתפס בין לוח לקובץ.
  const repo = new StickyNotesManager({ repo: 'same', path: 'a.py' });
  const file = new StickyNotesManager('same');
  const board = new StickyNotesManager({ board: 'same' });
  eq(repo._cacheKey, 'sticky-notes:repo:same:a.py');
  if (repo._cacheKey === file._cacheKey) throw new Error('התנגשות עם מפתח הקובץ');
  if (repo._cacheKey === board._cacheKey) throw new Error('התנגשות עם מפתח הלוח');
});

check('חצי יעד ריפו אינו יעד', () => {
  // repo בלי path (או להפך) אינו מזהה קובץ — ובלי הבדיקה הוא היה נופל
  // בשקט למסלול הקובץ עם fileId ריק.
  let threwRepoOnly = false, threwPathOnly = false;
  try { new StickyNotesManager({ repo: 'CodeBot' }); } catch (_) { threwRepoOnly = true; }
  try { new StickyNotesManager({ path: 'a.py' }); } catch (_) { threwPathOnly = true; }
  if (!threwRepoOnly) throw new Error('repo בלי path התקבל');
  if (!threwPathOnly) throw new Error('path בלי repo התקבל');
});

check('לפתק ריפו אין מקור עוגנים', () => {
  // התצוגה היא CodeMirror, שאינו מרנדר שורות מחוץ למסך — אין DOM להיצמד
  // אליו, ולכן העיגון הוא ברמת קובץ בלבד.
  const m = new StickyNotesManager({ repo: 'CodeBot', path: 'a.py' });
  eq(m._hasAnchorHost, false);
});

check('יעד ריפו הוא יעד עם משטח תחום', () => {
  const repo = new StickyNotesManager({ repo: 'CodeBot', path: 'a.py' });
  const board = new StickyNotesManager({ board: 'b1' });
  const file = new StickyNotesManager('f1');
  eq(repo._surfaceTarget, true, 'repo');
  eq(board._surfaceTarget, true, 'board');
  eq(file._surfaceTarget, false, 'file — חייב להישאר כבוי');
});

check('פתק ריפו לעולם אינו anchored', () => {
  // גם כשהמסמך נושא שרידי עיגון — למשל פתק שנוצר לפני שהיעד הופרד.
  const m = new StickyNotesManager({ repo: 'CodeBot', path: 'a.py' });
  eq(m._resolveMode({ anchor_id: 'h-intro', line_start: 42 }), 'screen');
  eq(m._resolveMode({ mode: 'anchored' }), 'surface');
});

check('מארקדאון דלוק כברירת מחדל גם בפתקי ריפו', () => {
  // שלושת היעדים מתנהגים אותו דבר. מתג הכיבוי קיים בלוח בלבד, וזה
  // מתועד ב-``docs/user/sticky_notes.rst``.
  const m = new StickyNotesManager({ repo: 'CodeBot', path: 'a.py' });
  eq(m.markdown, true);
});

check('markdown מפורש ב-opts גובר על ברירת המחדל', () => {
  // הדלת שדרכה קורא יכול לבטל — ``('markdown' in opts)`` נבדק לפני
  // ברירת המחדל. בלי הבדיקה הזו, הדלקה גורפת הייתה יכולה להתעלם ממנה
  // בשקט.
  const off = new StickyNotesManager({ repo: 'CodeBot', path: 'a.py', markdown: false });
  eq(off.markdown, false, 'false מפורש מכבה');
  const on = new StickyNotesManager({ repo: 'CodeBot', path: 'a.py', markdown: true });
  eq(on.markdown, true, 'true מפורש מדליק');
});

// -- טבלאות מארקדאון --

const TBL = '| # | שאלה |\n|---|---|\n| 1 | ראשונה |\n| 2 | שנייה |';

check('טבלה: שורת מפריד תקפה בונה <table> עם thead ו-tbody', () => {
  const { view } = renderMd(mdMgr, TBL);
  const table = view.querySelector('table.sticky-md-table');
  eq(!!table, true, 'נבנתה טבלה');
  eq(table.querySelectorAll('th').length, 2, 'שני תאי כותרת');
  // ``FakeEl`` אינו תומך בסלקטור צאצא (``'tbody tr'``), ולכן שואלים את
  // ה-``tbody`` עצמו — וזה גם מדויק יותר: מוודא שהשורות באמת בתוכו.
  const tbody = table.querySelector('tbody');
  eq(!!tbody, true, 'יש tbody');
  eq(tbody.querySelectorAll('tr').length, 2, 'שתי שורות גוף');
  eq(tbody.querySelectorAll('td').length, 4, 'ארבעה תאי גוף');
});

check('טבלה: שורה עם | בלי מפריד נשארת טקסט', () => {
  // בלי התנאי הזה כל שורה שמכילה מקף אנכי — נתיב, פקודה, ביטוי לוגי —
  // הייתה נבלעת לטבלה.
  const { view } = renderMd(mdMgr, '| זה לא | טבלה |\nעוד שורה');
  eq(!!view.querySelector('table'), false, 'לא נבנתה טבלה');
});

check('טבלה: יישור מ-: נכתב כ-text-align', () => {
  const { view } = renderMd(mdMgr, '| א | ב | ג |\n|:---|---:|:---:|\n| 1 | 2 | 3 |');
  const th = view.querySelectorAll('th');
  eq(th[0].style.textAlign, 'left', 'יישור שמאלה');
  eq(th[1].style.textAlign, 'right', 'יישור ימינה');
  eq(th[2].style.textAlign, 'center', 'מרכוז');
});

check('טבלה: scope=col על תאי הכותרת', () => {
  const { view } = renderMd(mdMgr, TBL);
  eq(view.querySelector('th').getAttribute('scope'), 'col');
});

check('טבלה: תוכן תא עובר את אותו מסלול בטוח', () => {
  // אותו חוזה textContent כמו בכל שאר הבלוקים: תגית בתא נשארת טקסט,
  // ומודגש בתא כן מרונדר.
  const { view } = renderMd(mdMgr, '| א | ב |\n|---|---|\n| <script>x</script> | **מודגש** |');
  eq(!!view.querySelector('script'), false, 'אין תגית script');
  eq(!!view.querySelector('.sticky-md-bold'), true, 'המודגש כן רונדר');
});

check('טבלה: כל שורת מקור נושאת את ה-charOffset שלה', () => {
  // **הבאג שאינו נראה בעין.** אם כל ה-<tr> יקבלו את אותו היסט, הטבלה
  // תיראה מושלמת ולחיצה על השורה השלישית תחזיר לעריכה בראשונה.
  const { view } = renderMd(mdMgr, TBL);
  const rows = view.querySelectorAll('.sticky-task-line');
  const offsets = rows.map((r) => Number(r.dataset.charOffset));
  const lines = TBL.split('\n');
  // שורת הכותרת בהיסט 0; שורת המפריד נצרכת ואינה מייצרת שורה; שתי שורות
  // הגוף מתחילות אחרי הכותרת והמפריד.
  eq(offsets[0], 0, 'שורת הכותרת');
  eq(offsets[1], lines[0].length + 1 + lines[1].length + 1, 'שורת הגוף הראשונה');
  eq(offsets[2], lines[0].length + 1 + lines[1].length + 1 + lines[2].length + 1, 'שורת הגוף השנייה');
  eq(new Set(offsets).size, offsets.length, 'כל ההיסטים שונים זה מזה');
});

check('טבלה: השורה שאחרי הטבלה ממשיכה מההיסט הנכון', () => {
  // המקרה המשלים: כאן נתפס חשבון מצטבר שגוי, גם אם המיפוי בתוך הבלוק תקין.
  const content = TBL + '\nאחרי הטבלה';
  const { view } = renderMd(mdMgr, content);
  const rows = view.querySelectorAll('.sticky-task-line');
  const last = rows[rows.length - 1];
  eq(last.textContent, 'אחרי הטבלה', 'זו אכן השורה שאחרי');
  eq(Number(last.dataset.charOffset), content.indexOf('אחרי הטבלה'), 'ההיסט מצביע לתחילתה');
});

check('טבלה לבדה פותחת את התצוגה', () => {
  // בלי זיהוי טבלה ב-``_hasRenderableMarkdown``, פתק שכולו טבלה לא היה
  // עובר את השער והתצוגה כלל לא נפתחת — כשל שקט במקרה הנפוץ ביותר.
  eq(mdMgr._hasRenderableMarkdown(TBL.split('\n')), true);
});

check('טבלה: מספר תאים שאינו תואם בין כותרת למפריד אינו טבלה', () => {
  // **הבדיקה שהגנה על עצמה ולא נבדקה.** הטסט השלילי הקודם נפל כבר על
  // ``MD_TABLE_SEP_RE`` ולא הגיע להשוואת הספירה, ולכן מחיקת ההשוואה
  // הייתה משאירה את כל הטסטים ירוקים. כאן שורת המפריד תקפה לגמרי,
  // והדחייה יכולה לנבוע רק מהספירה.
  const { view } = renderMd(mdMgr, '| א | ב | ג |\n|---|---|\n| 1 | 2 | 3 |');
  eq(!!view.querySelector('table'), false, 'שלוש עמודות מול שתיים — לא טבלה');
});

check('טבלה: פייפ בורח אינו מפריד תאים', () => {
  // ``MD_TABLE_ROW_RE`` ספר פייפים גולמיים בעוד ``_splitTableRow`` מודע
  // ל-escape — שני חלקים שחלוקים על מהו מפריד.
  const { view } = renderMd(mdMgr, 'a \\| b\n---\nעוד');
  eq(!!view.querySelector('table'), false, 'פייפ בורח בלבד — לא טבלה');
});

check('טבלה: פייפ סוגר בלבד אינו טבלה', () => {
  // ``grep foo |`` ואחריו קו מפריד — בדיוק המקרה שההערה בקוד הבטיחה
  // שיישאר טקסט ורגל, ובפועל הפך לטבלה של עמודה אחת.
  const { view } = renderMd(mdMgr, 'grep foo |\n---\nעוד');
  eq(!!view.querySelector('table'), false, 'אין פייפ פנימי — לא טבלה');
  eq(!!view.querySelector('.sticky-md-hr'), true, 'והקו המפריד נשאר קו');
});

check('טבלה: פייפ סוגר בורח נשאר בתוכן התא', () => {
  const cells = mdMgr._splitTableRow('| a | b\\|');
  eq(cells.length, 2, 'שני תאים');
  eq(cells[1], 'b|', 'הפייפ הבורח נשאר בתוכן, בלי לוכסן מיותר');
});

check('טבלה: פותחת גדר עם פייפ נשארת גדר', () => {
  const { view } = renderMd(mdMgr, '```sh | x\n---|---\nקוד\n```');
  eq(!!view.querySelector('table'), false, 'לא נבנתה טבלה');
  // ``FakeEl._matches`` תומך ב-``.class`` ובּ-``tag.class``, לא בשתי
  // מחלקות. שתי שאילתות נפרדות, ולכן גם מדויקות יותר.
  eq(!!view.querySelector('.sticky-md-code-block'), true, 'נפתח בלוק קוד');
  // ``sh`` היא המילה הראשונה שאחרי הגדר, ולכן היא שם השפה — והפייפ
  // שאחריה אינו הופך את השורה לטבלה.
  eq(view.querySelector('.sticky-md-code-lang').textContent, 'sh', 'ושם השפה נגזר ממנה');
});

check('טבלה: שורת משימה שנצרכת לטבלה עדיין מקדמת את האינדקס', () => {
  // **החמור מכולם.** הפייפ הסוגר אופציונלי, ולכן ``- [ ] משימה | עמודה``
  // הוא גם שורת משימה וגם כותרת טבלה תקפה. אם הצריכה אינה מקדמת את
  // הסידור, כל צ'קבוקס אחריה נשלח לשרת עם אינדקס של משימה אחרת.
  const { view } = renderMd(mdMgr, '- [ ] בטבלה | עמודה\n---|---\n| 1 | 2 |\n- [ ] אחרי');
  const boxes = view.querySelectorAll('.sticky-task-box');
  eq(boxes.length, 1, 'צ׳קבוקס אינטראקטיבי אחד — זה שמחוץ לטבלה');
  eq(boxes[0].dataset.taskIndex, '1', 'והאינדקס שלו 1, כי המשימה שבטבלה נספרה');
});

check('טבלה: לחיצה על שורה בתוך הטבלה מחזירה לעריכה באותה שורה', () => {
  // ההיסט הנכון על ה-``<tr>`` אינו מספיק: ``_enterEditFromView`` חייב
  // באמת למצוא אותו דרך ``closest('.sticky-task-line')``. בלי הבדיקה הזו
  // ההיסט יכול להיות מדויק והלחיצה עדיין תיפול לראש הפתק.
  const content = '| # | ש |\n|---|---|\n| 1 | א |\n| 2 | ב |';
  const { el, ta, view } = renderMd(mdMgr, content);
  const rows = view.querySelectorAll('tr');
  const target = rows[rows.length - 1];       // שורת הגוף השנייה
  const cell = target.querySelectorAll('td')[1];
  cell.parentNode = target;
  mdMgr._enterEditFromView(el, { target: cell });
  eq(ta.selectionStart, content.indexOf('| 2 | ב |'), 'הסמן בתחילת השורה שנלחצה');
});

check('טבלה: שורת גוף עם תא יחיד נשארת בטבלה', () => {
  // ב-GFM שורת גוף רשאית להכיל פחות תאים מהכותרת, והחסרים ריקים.
  // ``addRow`` כבר מרפד לפי ``spec.align``; מה שהפסיק את הטבלה היה תנאי
  // הסיום, שדרש שני תאים גם משורות הגוף.
  const { view } = renderMd(mdMgr, '| א | ב |\n|---|---|\n| רק אחד |\n| 1 | 2 |');
  const tbody = view.querySelector('tbody');
  eq(tbody.querySelectorAll('tr').length, 2, 'שתי שורות גוף');
  eq(tbody.querySelectorAll('td').length, 4, 'וארבעה תאים — החסר רופד');
});

check('טבלה: שורת גוף עם פייפ מוברח נשארת בטבלה', () => {
  // תא שמכיל ``\\|`` מתפצל לתא אחד, ולכן התנאי הישן היה מסיים עליו את
  // הטבלה — למרות שהשורה בבירור שורת טבלה.
  const { view } = renderMd(mdMgr, '| א | ב |\n|---|---|\n| a\\|b |\n| 1 | 2 |');
  const tbody = view.querySelector('tbody');
  eq(tbody.querySelectorAll('tr').length, 2, 'שתי שורות גוף');
  eq(tbody.querySelectorAll('td')[0].textContent, 'a|b', 'והפייפ נשאר בתוכן התא');
});

check('טבלה: שורה בלי מפריד כלל מסיימת את הטבלה', () => {
  // הצד השני של אותו תנאי — בלי זה הטבלה הייתה בולעת את כל מה שאחריה.
  const { view } = renderMd(mdMgr, '| א | ב |\n|---|---|\n| 1 | 2 |\nטקסט רגיל');
  eq(view.querySelector('tbody').querySelectorAll('tr').length, 1, 'שורת גוף אחת');
  const rows = view.querySelectorAll('.sticky-task-line');
  eq(rows[rows.length - 1].textContent, 'טקסט רגיל', 'והשורה האחרונה היא טקסט');
});

// ---------- בלוק קוד: כותרת, שפה והעתקה ----------

check('בלוק קוד: שורות הגדר נצרכות ואינן מוצגות', () => {
  const { view } = renderMd(mdMgr, '```python\nx = 1\n```');
  eq(view.textContent.includes('```'), false, 'אין תווי גדר בתצוגה כלל');
  eq(view.querySelectorAll('.sticky-md-pre').length, 1, 'שורת תוכן אחת');
});

check('בלוק קוד: שם השפה מוצג, וריק כשאין', () => {
  eq(renderMd(mdMgr, '```python\nx\n```').view.querySelector('.sticky-md-code-lang').textContent,
     'python', 'שם השפה');
  eq(renderMd(mdMgr, '```\nx\n```').view.querySelector('.sticky-md-code-lang').textContent,
     '', 'גדר בלי שפה — תווית ריקה');
  // רק המילה הראשונה, כמו ש-``markdown-it`` גוזר את שם השפה מה-``info``.
  eq(renderMd(mdMgr, '```js title="a b"\nx\n```').view.querySelector('.sticky-md-code-lang').textContent,
     'js', 'המילה הראשונה בלבד');
});

check('בלוק קוד: שם השפה הוא טקסט, לעולם לא תגית', () => {
  // הטקסט שאחרי הגדר הוא קלט משתמש לכל דבר.
  const { view } = renderMd(mdMgr, '```<script>alert(1)</script>\nx\n```');
  const lang = view.querySelector('.sticky-md-code-lang');
  eq(lang.textContent, '<script>alert(1)</script>', 'הוצג כטקסט');
  eq(lang.innerHTML, '', 'ולא נכתב כ-HTML');
});

check('בלוק קוד: כפתור העתקה עם אייקון', () => {
  const { view } = renderMd(mdMgr, '```\nx\n```');
  const btn = view.querySelector('.sticky-md-code-copy');
  eq(!!btn, true, 'הכפתור קיים');
  eq(btn.getAttribute('type'), 'button', 'type=button — אחרת הוא שולח טפסים');
  eq(!!btn.getAttribute('aria-label'), true, 'ויש לו שם נגיש');
  // **``createElementNS`` ולא ``innerHTML``.** בדיקה על ``innerHTML``
  // ריק היא מה שמונע חזרה בשקט לבניית האייקון ממחרוזת.
  eq(btn.children.length, 1, 'ילד אחד — האייקון');
  eq(btn.children[0].tagName, 'svg', 'והוא נבנה כצומת SVG');
  eq(btn.innerHTML, '', 'ולא הוזרק כ-HTML');
});

check('בלוק קוד: ההעתקה לוקחת את הגוף מהמקור, בלי הגדרות', async () => {
  // **המקור ולא ה-DOM.** שורה ריקה מרונדרת כרווח כדי לא לקרוס לגובה
  // אפס, ולכן קריאה מה-DOM הייתה מחזירה ``" "`` במקום ``""`` — נמדד.
  const captured = [];
  const real = mdMgr._copyText;
  mdMgr._copyText = async (t) => { captured.push(t); return true; };
  try {
    const { view } = renderMd(mdMgr, '```python\ndef f():\n\n    return 1\n```');
    const btn = view.querySelector('.sticky-md-code-copy');
    await btn._listeners.click({ stopPropagation(){} });
  } finally {
    mdMgr._copyText = real;
  }
  eq(captured.length, 1, 'נשלחה העתקה אחת');
  eq(captured[0], 'def f():\n\n    return 1', 'הגוף בדיוק, עם השורה הריקה ובלי הגדרות');
});

check('בלוק קוד: לחיצה על הכותרת מחזירה לעריכה בשורת הגדר', () => {
  // **זה מה שמונע מבוי סתום.** בלי הכותרת כשורת מקור, בלוק ריק
  // (גדר ומיד גדר) היה יוצא בלי שום שורה לחיצה, ואי אפשר היה לחזור
  // ממנו לעריכה בכלל.
  const content = 'לפני\n```py\nx\n```';
  const { el, ta, view } = renderMd(mdMgr, content);
  const head = view.querySelector('.sticky-md-code-head');
  eq(Number(head.dataset.charOffset), content.indexOf('```py'), 'ההיסט של שורת הפתיחה');
  mdMgr._enterEditFromView(el, { target: head.querySelector('.sticky-md-code-lang') });
  eq(ta.selectionStart, content.indexOf('```py'), 'והלחיצה נוחתת שם');
});

check('בלוק קוד: לחיצה על כפתור ההעתקה אינה נכנסת לעריכה', () => {
  // הכפתור יושב **בתוך** שורת המקור, ולכן בלי ההחרגה הוא היה מעתיק
  // ובאותה לחיצה מפיל את התצוגה לעריכה.
  const { el, view } = renderMd(mdMgr, '```\nx\n```');
  const btn = view.querySelector('.sticky-md-code-copy');
  eq(mdMgr._enterEditFromView(el, { target: btn }), false, 'לא נכנסנו לעריכה');
});

check('בלוק קוד: charOffset של השורה שאחרי הבלוק', () => {
  // שורת הסגירה נצרכת בלי אלמנט, אבל ההיסט מקודם עליה — אחרת כל מה
  // שאחרי הבלוק מוסט באורך שורה שלמה.
  const content = '```py\nx = 1\ny = 2\n```\nאחרי הבלוק';
  const { el, ta, view } = renderMd(mdMgr, content);
  const rows = view.querySelectorAll('.sticky-task-line');
  const last = rows[rows.length - 1];
  eq(last.textContent, 'אחרי הבלוק', 'זו השורה שאחרי');
  eq(Number(last.dataset.charOffset), content.indexOf('אחרי הבלוק'), 'וההיסט מצביע לתחילתה');
  mdMgr._enterEditFromView(el, { target: last });
  eq(ta.selectionStart, content.indexOf('אחרי הבלוק'), 'והלחיצה נוחתת שם');
});

check('בלוק קוד: אינדקס המשימות אינו זז', () => {
  // **החוזה מול השרת.** ``sticky_notes_tasks`` סופר כל שורת ``- [ ]``
  // כולל בתוך גדר, ולכן ``tasksConsumed`` חייב להתקדם על שורות הגדר
  // שנצרכו. בלעדיו כל צ'קבוקס שאחרי בלוק קוד מסמן משימה אחרת.
  const { view } = renderMd(mdMgr, '- [ ] לפני\n```\n- [ ] בקוד\n- [x] גם בקוד\n```\n- [ ] אחרי');
  const boxes = view.querySelectorAll('.sticky-task-box');
  eq(boxes.length, 2, 'שתי תיבות אינטראקטיביות — אלה שמחוץ לגדר');
  eq(boxes.map((b) => b.dataset.taskIndex).join(','), '0,3', 'והשנייה היא 3, כי שתיים נספרו בגדר');
});

check('בלוק קוד: גדר שלא נסגרה נמשכת עד סוף הפתק', () => {
  const { view } = renderMd(mdMgr, '```py\nא\nב');
  eq(!!view.querySelector('.sticky-md-code-block'), true, 'נבנה בלוק');
  eq(view.querySelectorAll('.sticky-md-pre').length, 2, 'שתי שורות תוכן');
  eq(view.querySelector('.sticky-md-code-lang').textContent, 'py', 'והשפה נקראה');
});

check('בלוק קוד: בלוק ריק עדיין ניתן לחזרה לעריכה', () => {
  // גדר ומיד גדר. אין שורת תוכן, ולכן הכותרת היא **היחידה** שאפשר
  // ללחוץ עליה — וזה בדיוק מה שהיא שם בשבילו.
  const content = '```\n```';
  const { el, ta, view } = renderMd(mdMgr, content);
  eq(view.querySelectorAll('.sticky-md-pre').length, 0, 'אין שורות תוכן');
  const head = view.querySelector('.sticky-md-code-head');
  mdMgr._enterEditFromView(el, { target: head });
  eq(ta.selectionStart, 0, 'הלחיצה על הכותרת מחזירה לעריכה');
});

check('בלוק קוד: בתוך אלרט נבנה בתוכו ולא לצידו', () => {
  const { view } = renderMd(mdMgr, '::: note\n```py\nx\n```\n:::');
  const body = view.querySelector('.admonition-content');
  eq(!!body.querySelector('.sticky-md-code-block'), true, 'הבלוק בתוך גוף האלרט');
  eq(view.children.length, 1, 'ואין שום דבר לצד האלרט');
});

check('בלוק קוד: מארקדאון כבוי — הגדרות מוצגות כטקסט גולמי', () => {
  const off = new StickyNotesManager({ board: 'code-off', markdown: false });
  const parts = makeNote('```py\n- [ ] משימה\n```');
  off._syncTaskView(parts.el);
  eq(!!parts.view.querySelector('.sticky-md-code-block'), false, 'אין בלוק');
  eq(parts.view.textContent.includes('```py'), true, 'הגדר מוצגת כפי שהוקלדה');
});

check('בלוק קוד: ה-CSS מעצב את העוטפת ואין יותר is-fence', () => {
  // העוטפת, הכותרת והתווית — בקובץ המשותף, כי כל מי שמרנדר בלוק קוד צריך אותן. כפתור ההעתקה —
  // בפתק, כי הפתק הוא שמספק אותו (``_mdCodeCopyButton``), ומצב קריאה בלבד אינו בונה אותו.
  const strip = (t) => t.replace(/\/\*[\s\S]*?\*\//g, '');
  const md = strip(fs.readFileSync(
    path.join(__dirname, '..', 'webapp', 'static', 'css', 'sticky-md-render.css'), 'utf8'));
  const note = strip(fs.readFileSync(
    path.join(__dirname, '..', 'webapp', 'static', 'css', 'sticky-notes.css'), 'utf8'));
  ['.sticky-md-code-block', '.sticky-md-code-head', '.sticky-md-code-lang'].forEach((sel) => {
    eq(md.includes(sel + ' {') || md.includes(sel + '.'), true, 'כלל ל-' + sel + ' בקובץ המשותף');
  });
  eq(note.includes('.sticky-md-code-copy {'), true, 'כלל לכפתור ההעתקה בפתק');
  const decls = md + note;
  // הפינות העגולות עברו לעוטפת. הכלל הישן ניסה לזהות "תחילת רצף" לפי
  // השכן, וכבר נדרש שם תיקון פעם אחת.
  eq(/\.is-fence/.test(decls), false, 'אין שאריות של המחלקה שבוטלה');
  // חיווי **כשל** ולא רק הצלחה — אותה דרישה כמו בכפתור של הפתק.
  eq(decls.includes('.sticky-md-code-copy.is-copy-fail'), true, 'יש חיווי כשל');
});

// ---------- יישור לימין לבלוק עברי בלי תג שפה ----------
//
// אותו פיצ'ר שכבר פועל בתצוגת המסמכים, ולכן אותה פונקציה:
// ``RtlCode.isHebrewMajority``. הבדיקות כאן שומרות על שני דברים —
// שההחלטה נכונה, ושהיא **אותה** החלטה בשני המשטחים.
//
// **הטענות אינן שואלות על שתי מחלקות יחד.** הדמה מממשת ``.class``
// כחיפוש מחרוזת אחת, ולכן ``querySelector('.a.b')`` מחפש מחלקה בשם
// ``"a.b"`` ותמיד מחזיר ``null`` — כלומר טענה שלילית שכתובה כך עוברת
// גם כשהקוד מחיל את המחלקה תמיד. לכן שואלים את העוטפת ישירות.

/** האם בלוק הקוד היחיד בפתק הזה התהפך. */
function fenceIsRtl(content){
  const box = renderMd(mdMgr, content).view.querySelector('.sticky-md-code-block');
  eq(!!box, true, 'נבנה בלוק קוד עבור: ' + JSON.stringify(content));
  return box.classList.contains('rtl-code');
}

const HEB = 'זאת הערה בעברית שכולה מילים';

check('RTL: בלוק עברי בלי תג שפה מתהפך', () => {
  eq(fenceIsRtl('```\n' + HEB + '\n```'), true, 'התהפך');
});

check('RTL: תג שפה אמיתי חוסם, גם כשהתוכן עברי', () => {
  // זו ההתנהגות של תצוגת המסמכים: בלוק שהוצהר עליו שהוא קוד נשאר קוד.
  eq(fenceIsRtl('```python\n' + HEB + '\n```'), false, 'python חוסם');
  eq(fenceIsRtl('```js\n' + HEB + '\n```'), false, 'js חוסם');
});

check('RTL: שפות שאינן שפות אינן חוסמות', () => {
  // ``text``/``plaintext``/``txt``/``none``/``nohighlight`` מסומנות
  // ב-``rtl-code.js`` כשמות שאינם שפת תכנות, ולכן בלוק כזה עדיין מועמד.
  ['text', 'plaintext', 'txt', 'none', 'nohighlight'].forEach((name) => {
    eq(fenceIsRtl('```' + name + '\n' + HEB + '\n```'), true, name + ' אינו חוסם');
  });
});

check('RTL: בלוק מארקדאון מתהפך כמו בלוק בלי שפה', () => {
  // ``markdown`` הוא שם שיש לו דקדוק הדגשה, ובכל זאת אינו מצהיר על קוד:
  // בלוק כזה הוא טקסט לקריאה. ``md`` איתו, כי בריפו שניהם אותה שפה.
  eq(fenceIsRtl('```markdown\n' + HEB + '\n```'), true, 'markdown אינו חוסם');
  eq(fenceIsRtl('```md\n' + HEB + '\n```'), true, 'md אינו חוסם');
  // והתוכן עדיין מכריע — מארקדאון באנגלית נשאר משמאל.
  eq(fenceIsRtl('```markdown\n# Title\nsome english text\n```'), false, 'מארקדאון באנגלית');
  // הגבול נשמר גם כאן: ``mdx`` הוא שפה אחרת ולא ``md``, ו-``Markdown``
  // נחשב שם שפה, בדיוק כמו ``Text``.
  eq(fenceIsRtl('```mdx\n' + HEB + '\n```'), false, 'mdx הוא שפה');
  eq(fenceIsRtl('```markdowny\n' + HEB + '\n```'), false, 'markdowny הוא שפה');
  eq(fenceIsRtl('```Markdown\n' + HEB + '\n```'), false, 'Markdown נחשב שפה');
});

check('RTL: שם שמתחיל בשם פטור אינו פטור בעצמו', () => {
  // גבול (``NAME_END``) בכל איבר של הרשימה. בלעדיו ``texture`` היה נבלע
  // ב-``text`` ומתהפך — בדיוק מה שבניית הרג'קס מחדש עלולה לאבד בשקט.
  eq(fenceIsRtl('```texture\n' + HEB + '\n```'), false, 'texture הוא שפה');
  eq(fenceIsRtl('```nonempty\n' + HEB + '\n```'), false, 'nonempty הוא שפה');
});

check('RTL: אות עברית צמודה לשם פטור ממשיכה את השם', () => {
  // ``\b`` ב-JavaScript מכיר רק ``[A-Za-z0-9_]`` כתווי מילה, ולכן עם ``\b``
  // אות עברית אחרי השם נחשבה גבול ו-``mdעברית`` נחשב ``md``. הגבול הוא
  // "אין אחריו אות, סימן צירוף, ספרה או קו תחתון" בכל כתב. ``markdown-it``
  // מפיק ``class="language-mdעברית"`` על גדר כזו (נמדד), ולכן שתי הצורות
  // נבדקות — ההצלבה למטה מוודאת שהן מסכימות, וכאן נבדק מה הן עונות.
  const R = sandbox.window.RtlCode;
  ['mdעברית', 'markdownשלום', 'textעברית', 'txtב', 'noneא', 'plaintextש', 'nohighlightה',
   // סימן צירוף (ניקוד) וספרה שאינה ASCII — אותה משפחה, ולכן אותה תשובה
   'text\u05B8', 'md\u0661'].forEach((name) => {
    eq(R.hasExplicitLanguageName(name), true, 'שם שפה: ' + JSON.stringify(name));
    eq(R.hasExplicitLanguage({ className: 'language-' + name }), true,
       'class שם שפה: ' + JSON.stringify(name));
  });
  eq(fenceIsRtl('```mdעברית\n' + HEB + '\n```'), false, 'mdעברית חוסם');
  // ופיסוק ומקף עדיין גבול — מה שהיה פטור לפני התיקון נשאר פטור.
  eq(fenceIsRtl('```md-x\n' + HEB + '\n```'), true, 'md-x אינו חוסם');
  eq(fenceIsRtl('```text,\n' + HEB + '\n```'), true, 'text, אינו חוסם');
});

check('RTL: ההשוואה רגישה לרישיות, בדיוק כמו במסמכים', () => {
  // הרג'קס על ה-``class`` רגיש לרישיות, ולכן ``language-Text`` נחשב שם
  // שפה אמיתי. ``toLowerCase`` בצורה שמקבלת שם גולמי היה יוצר בדיוק את
  // הפער ששיתוף הרשימה בא למנוע: מתהפך בפתק ולא במסמך על אותו קלט.
  eq(fenceIsRtl('```Text\n' + HEB + '\n```'), false, 'Text נחשב שפה');
  eq(fenceIsRtl('```TEXT\n' + HEB + '\n```'), false, 'TEXT נחשב שפה');
});

check('RTL: שתי הצורות של "האם יש שפה" עונות אותה תשובה', () => {
  // **ההצלבה שמחזיקה את המקור האחד.** לצרכן אחד יש ``class`` ולשני שם
  // גולמי; הרשימה משותפת, אבל רק זה מוודא שגם **ההשוואה** משותפת.
  // שם שיתווסף לרשימה ויישכח באחת הצורות מפיל את הבדיקה הזו.
  //
  // **והרשימה כאן חייבת לכלול פיסוק.** הגרסה הראשונה שלה בדקה שמות
  // נקיים בלבד ועברה, בזמן שהשתיים חלקו על ``text,`` ועל ``text.js``:
  // הרג'קס שואל "מתחיל בשם פטור שנגמר בגבול מילה" ולכן רואה שם ``text``,
  // וההשוואה המלאה ענתה "שפה אמיתית". נמדד ש-``markdown-it`` מפיק
  // ``class="language-text,"`` על ``\u0060\u0060\u0060text,`` — כלומר אותו קלט בדיוק היה
  // מתהפך במסמך ולא בפתק. **שומר שבודק חלק מהשורה שומר על חלק מהתשובה.**
  const R = sandbox.window.RtlCode;
  ['plaintext', 'text', 'nohighlight', 'none', 'txt', 'python', 'js',
   'texture', 'Text', 'TXT', 'textual',
   'markdown', 'md', 'Markdown', 'MD', 'mdx', 'markdowny', 'markdown,', 'md.', 'md-x',
   'mdעברית', 'textעברית', 'md\u05B8', 'md\u0661', 'md_x', 'md5',
   // שם פטור ואחריו תו שאינו אות — כאן נפתח הפער
   'text,', 'text.', 'text-', 'text;', 'text)', 'text.js',
   'plaintext:', 'txt,', 'none.', 'nohighlight-x',
   // ושמות שאינם פותחים באות — כאן נפתח הפער ההפוך, אם מנרמלים במקום
   // לשאול על גבול
   '!!!', '-x', '#py', '3d',
   // ושם פטור שיושב **באמצע** או בסוף. השאלה היא "מתחיל ב-", ולכן
   // עוגן ה-``^`` הוא חלק ממנה: בלעדיו ``py-text`` היה נחשב "בלי שפה"
   // בצורה אחת ו"שפה" בשנייה.
   'py-text', 'sometext', 'a-none', 'txt-x',
   // ורווחים בלבד — מה שמחזיק את ה-``trim``. הצורה עם ה-``class``
   // עונה "בלי שפה" כי ``\S+`` אינו מוצא תו, והשנייה חייבת להסכים.
   '  ', ' text '].forEach((name) => {
    eq(R.hasExplicitLanguageName(name), R.hasExplicitLanguage({ className: 'language-' + name }),
       'אותה תשובה לשתי הצורות: ' + JSON.stringify(name));
  });
});

check('RTL: תשובות הצורה עם ה-class נעולות — תצוגת המסמכים לא זזה', () => {
  // ``hasExplicitLanguage`` משרתת ארבעה משטחים שאינם הפתקים. הטבלה כאן
  // נועלת את מה שהיא עונה, כדי ששינוי בבניית הרג'קס — שנעשה כדי ליישר
  // את הצורה השנייה — לא יזיז אותה בלי שאף בדיקה תשים לב.
  const R = sandbox.window.RtlCode;
  [['language-python', true], ['language-js', true], ['language-py3', true],
   ['hljs language-rust', true], ['language-textual', true], ['language-texture', true],
   ['language-Text', true], ['language-!!!', true], ['language--x', true],
   ['language-text', false], ['language-plaintext', false], ['language-txt', false],
   ['language-none', false], ['language-nohighlight', false],
   ['language-markdown', false], ['language-md', false], ['language-markdown,', false],
   ['language-mdx', true], ['language-Markdown', true], ['language-markdowny', true],
   ['language-md_x', true], ['language-md5', true], ['language-mdעברית', true],
   ['language-text,', false], ['language-text.js', false], ['language-none.', false],
   ['language-', false], ['', false], ['hljs', false]].forEach(([cls, want]) => {
    eq(R.hasExplicitLanguage({ className: cls }), want, 'class ' + JSON.stringify(cls));
  });
});

check('RTL: שם פטור עם פיסוק נחשב "בלי שפה" גם בפתק', () => {
  // התוצאה של הפער שנסגר: אותו קלט, אותה הכרעה בשני המשטחים.
  eq(fenceIsRtl('```text,\n' + HEB + '\n```'), true, 'text, אינו חוסם');
  eq(fenceIsRtl('```text.js\n' + HEB + '\n```'), true, 'text.js אינו חוסם');
  // ובכיוון השני — הגבול עדיין מפריד, ושם שרק מתחיל בשם פטור כן חוסם.
  eq(fenceIsRtl('```textual\n' + HEB + '\n```'), false, 'textual הוא שפה');
});

check('RTL: בלוק שאינו עברי אינו מתהפך', () => {
  eq(fenceIsRtl('```\nconst x = 1;\nreturn x;\n```'), false, 'אנגלית');
  eq(fenceIsRtl('```\n12345 +-*/ === !==\n```'), false, 'ספרות וסימנים בלבד');
});

check('RTL: המכנה הוא אותיות, לא תווים', () => {
  // ארבע אותיות עבריות מול שלושים ספרות. לפי אותיות היחס הוא 1.0
  // ומתהפך; לפי אורך המחרוזת הוא 0.12 ולא היה מתהפך. זו המוטציה
  // שהבדיקה הזו קיימת בשבילה.
  eq(fenceIsRtl('```\nשלום 123456789012345678901234567890\n```'), true,
     'ספרות אינן מדללות את היחס');
});

check('RTL: הסף הוא "יותר מ-", לא "לפחות"', () => {
  // שלוש אותיות עבריות מול שבע לטיניות — בדיוק 0.3, ולכן **לא** מתהפך.
  eq(fenceIsRtl('```\nאבג abcdefg\n```'), false, 'בדיוק 30% אינו רוב');
  // ארבע מול שש — 0.4, מתהפך.
  eq(fenceIsRtl('```\nאבגד abcdef\n```'), true, 'מעל 30% כן');
});

check('RTL: בלי window.RtlCode הפתק עדיין מרנדר מארקדאון', () => {
  // **היעדר יכולת סטטי, לא נפילה-לאחור.** ``_syncTaskView`` עטוף
  // ב-``try/catch`` אחד שמוחק את התצוגה בתחילתו וחושף אותה בסופו, ולכן
  // חריגה כאן הייתה משאירה כל פתק שיש בו גדר בלי מארקדאון כלל — בלי
  // שגיאה ובלי לוג. הבדיקה טוענת על התצוגה, לא על היעדר המחלקה בלבד.
  const saved = sandbox.window.RtlCode;
  try {
    delete sandbox.window.RtlCode;
    const { view } = renderMd(mdMgr, '```\n' + HEB + '\n```');
    const box = view.querySelector('.sticky-md-code-block');
    eq(!!box, true, 'הבלוק נבנה');
    eq(box.classList.contains('rtl-code'), false, 'ובלי היפוך');
    eq(view.hidden, false, 'והתצוגה נחשפה — כלומר הרינדור הגיע לסופו');
    eq(view.querySelectorAll('.sticky-md-pre').length, 1, 'ושורת הקוד קיימת');
  } finally {
    sandbox.window.RtlCode = saved;
  }
});

// ---------- שורה באנגלית בפתק ----------
//
// ``It is short.`` הוצג בפתק ``.It is short`` עד סוף דצמבר 2026. הכלל (``RtlCode.isLatinOnly``) והעטיפה זהים לאלה של תצוגת המסמך,
// וההשוואה אליה בסעיף של markdown-it שלמעלה; כאן — באילו שורות של הפתק היא חלה. הסדר על המסך נמדד בכרומיום,
// ב-``tests/test_sticky_url_link_browser.py``.

check('שורה באנגלית: נעטפת בכל סוג שורה, והשורה עצמה נשארת בלי dir', () => {
  const { view } = renderMd(mdMgr, ['# Is it?', '> Quote me.', '- An item.', '1. First one.', '- [ ] Ship it!', 'It is short.', 'שורה בעברית.',
    '::: note Read this!', 'Inside it.', ':::', '::: details Open me.', 'Inside too.', ':::'].join('\n'));
  const wrapped = view.querySelectorAll('bdi').map((b) => `${b.getAttribute('dir')}: ${b.textContent}`);
  eq(wrapped.join(' | '), ['Is it?', 'Quote me.', 'An item.', 'First one.', 'Ship it!', 'It is short.', 'Read this!', 'Inside it.', 'Open me.',
    'Inside too.'].map((t) => `ltr: ${t}`).join(' | '));
  const rows = view.querySelectorAll('.sticky-task-line');
  eq(rows.length, 11, 'שורה לכל שורת מקור, חוץ משתי הסגירות');
  eq(rows.some((r) => r.hasAttribute('dir')), false, 'היישור לימין נשמר: אין dir על שורה');
  // התבליט והצ'קבוקס נשארים מחוץ לעטיפה, ולכן גם בצד שלהם.
  eq(view.querySelector('.sticky-md-bullet').closest('bdi'), null);
  eq(view.querySelector('.sticky-task-box').closest('bdi'), null);
});

check('שורה באנגלית: ההזחה נשארת מחוץ לעטיפה', () => {
  const { view } = renderMd(mdMgr, '**x**\n    Indented, too.');
  const row = view.querySelectorAll('.sticky-task-line')[1];
  eq(row.children.map((c) => (c.nodeType === 3 ? `text(${c.textContent})` : `${c.tagName}(${c.textContent})`)).join(' '),
     'text(    ) bdi(Indented, too.)');
});

check('שורה באנגלית: תא בטבלה וכותרת ברירת מחדל לא נעטפים', () => {
  const { view } = renderMd(mdMgr, '| Name | Value |\n|---|---|\n| It is. | C++ |\n::: note\nתוכן\n:::');
  eq(view.querySelectorAll('bdi').length, 0, 'התא כבר dir="auto", וכותרת ברירת המחדל בעברית');
  eq(view.querySelectorAll('.sticky-md-cell').every((c) => c.getAttribute('dir') === 'auto'), true);
});

check('כתובת ושורה באנגלית: בלי window.RtlCode הפתק מרונדר כמו לפני הכללים', () => {
  // היעדר יכולת סטטי, כמו בבדיקה על בלוק הקוד שמעל — וגם כאן נטען על התצוגה כולה.
  const saved = sandbox.window.RtlCode;
  try {
    delete sandbox.window.RtlCode;
    const { view } = renderMd(mdMgr, 'See https://example.com/א/ב\nIt is short.\n::: note Read this!\nתוכן\n:::');
    eq(view.hidden, false, 'הרינדור הגיע לסופו');
    eq(view.querySelectorAll('bdi').length, 0);
    const link = view.querySelector('a.sticky-md-link');
    eq([link.getAttribute('href'), link.textContent].join(' | '), 'https://example.com/א/ב | https://example.com/א/ב', 'הקישור עובד');
    eq(view.querySelector('.sticky-md-alert-label').textContent, 'Read this!', 'והכותרת כתובה');
  } finally {
    sandbox.window.RtlCode = saved;
  }
});

check('RTL: ל-CSS יש כלל שמהפך, והוא גובר בלי important', () => {
  const css = fs.readFileSync(
    path.join(__dirname, '..', 'webapp', 'static', 'css', 'sticky-md-render.css'), 'utf8');
  const decls = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const rule = /\.sticky-md-code-block\.rtl-code\s+\.sticky-md-pre\s*\{([^}]*)\}/.exec(decls);
  eq(!!rule, true, 'קיים כלל למחלקה');
  eq(/direction\s*:\s*rtl/.test(rule[1]), true, 'והוא מהפך את הכיוון');
  // **ספציפיות (0,3,0) מול (0,1,0), ולכן אין צורך ב-important.**
  // ``!important`` כאן היה מנצח גם אילו הסלקטור היה חלש, ובכך מסתיר
  // שבירה עתידית של הסלקטור עצמו.
  eq(/!important/.test(rule[1]), false, 'בלי important');
  // ``text-align`` נמדד כחסר השפעה — הערך נשאר ``start`` ועוקב אחרי
  // ``direction``. שורה שאף מוטציה אינה יכולה להפיל אינה נכתבת כאן.
  eq(/text-align/.test(rule[1]), false, 'ובלי text-align שאינו עושה דבר');
});

// ---------- גדר ארוכה: בלוק שעוטף בלוקים קצרים ממנו ----------
//
// שורת גדר היא שלושה גרשיים או יותר בתחילת השורה, בלי גרש בהמשך השורה (``MD_FENCE_RE``), והיא סוגרת
// בלוק פתוח רק כשהרצף שלה ארוך לפחות כמו הרצף שפתח אותו (``_appendCodeBlock``). כך בלוק של ארבעה
// גרשיים עוטף דוגמת Markdown עם בלוקים של שלושה, כמו בתצוגת המסמך. עד דצמבר 2026 נבדק רק שהשורה
// מתחילה בשלושה גרשיים: הגדר הפנימית הראשונה סגרה את הבלוק החיצוני, הגרש הרביעי נדבק לשם השפה,
// ושורה שמתחילה בקוד בשורה ("``` aa ```") פתחה בלוק שבלע את המשך הפתק.

// PRNG קבוע (mulberry32), כדי שכישלון ישוחזר בדיוק באותו מסמך — כמו ב-``tests/rtl-code-inner-fences.test.js``.
function fenceRng(seed){
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6D2B79F5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const fencePick = (random, list) => list[Math.floor(random() * list.length)];

/**
 * בלוקי הקוד שהמנוע בונה מ-``text``: ``{start, lang, text}`` לכל בלוק, בסדר המסמך — שורת הפתיחה (מההיסט
 * של הכותרת), תווית השפה, והתוכן כפי שכפתור ההעתקה מקבל אותו (``_mdCodeCopyButton``). **דרך
 * ``_renderMarkdownView`` עצמו**, ולא דרך ``_appendCodeBlock`` בלולאה של הטסט: הלולאה של המנוע היא שמחליטה
 * איפה בלוק נפתח, ועותק שלה כאן היה מאשר את עצמו.
 */
function noteFenceBlocks(text){
  const R = sandbox.window.StickyMdRender;
  const engine = new R.Engine({ readOnly: true, sourceOffsets: true });
  const copied = [];
  engine._mdCodeCopyButton = (codeText) => { copied.push(codeText); return new FakeEl('button'); };
  const view = new FakeEl('div');
  const lines = text.split('\n');
  engine._renderMarkdownView(view, lines, { wantMd: true });
  const lineAt = new Map();
  for (let k = 0, at = 0; k < lines.length; at += lines[k].length + 1, k += 1) lineAt.set(at, k);
  return view.querySelectorAll('.sticky-md-code-block').map((box, k) => ({
    start: lineAt.get(Number(box.querySelector('.sticky-md-code-head').dataset.charOffset)),
    lang: box.querySelector('.sticky-md-code-lang').textContent,
    text: copied[k],
  }));
}

/**
 * אותם בלוקים כפי שתצוגת המסמך מפרסרת אותם (``mdDoc``, ה-markdown-it של ``md_preview.html``): ``map[0]``,
 * המילה הראשונה של ``info``, ו-``content``. בבלוק שנסגר markdown-it מסיים את התוכן ב-``\n``, ובבלוק שלא נסגר
 * עד סוף המסמך — לא (נמדד על markdown-it@14.1.0); אצל הפתק אין ירידת שורה בסוף, ולכן היא יורדת כאן.
 */
function docFenceBlocks(text){
  return mdDoc.parse(text, {}).filter((t) => t.type === 'fence').map((t) => ({
    start: t.map[0],
    lang: t.info.trim().split(/\s+/)[0] || '',
    text: t.content.endsWith('\n') ? t.content.slice(0, -1) : t.content,
  }));
}

check('גדר: ארבעה גרשיים עוטפים דוגמה עם בלוק של שלושה — בלוק אחד, ושם השפה בלי הגרש הרביעי', () => {
  const content = ['לפני', '````md', '# כותרת בדוגמה', '```js', 'x = 1', '```', '````', 'אחרי'].join('\n');
  const { view } = renderMd(mdMgr, content);
  const boxes = view.querySelectorAll('.sticky-md-code-block');
  eq(boxes.length, 1, 'בלוק אחד');
  eq(boxes[0].querySelector('.sticky-md-code-lang').textContent, 'md', 'שם השפה');
  eq(boxes[0].querySelectorAll('.sticky-md-pre').map((r) => r.textContent).join(' | '),
    '# כותרת בדוגמה | ```js | x = 1 | ```', 'הגדרות הפנימיות הן שורות תוכן, כמו שנכתבו');
  eq(!!view.querySelector('.sticky-md-h1'), false, 'הכותרת שבדוגמה אינה כותרת');
  const last = view.children[view.children.length - 1];
  eq(last.textContent, 'אחרי', 'השורה שאחרי הבלוק');
  eq(last._classes.has('sticky-md-pre'), false, 'והיא מחוץ לבלוק');
});

check('גדר: שורה שמתחילה בקוד בשורה של שלושה גרשיים אינה גדר', () => {
  // דוגמה 145 של CommonMark: גרש בהמשך השורה — אין גדר. השורה היא קוד בשורה, והפתק ממשיך אחריה.
  const { view } = renderMd(mdMgr, '``` aa ``` ואחריו טקסט\n# כותרת');
  eq(!!view.querySelector('.sticky-md-code-block'), false, 'אין בלוק קוד');
  eq(view.querySelector('.sticky-md-code').textContent, 'aa', 'קוד בשורה');
  eq(!!view.querySelector('.sticky-md-h1'), true, 'והכותרת שאחריה היא כותרת');
  // ובתוך בלוק פתוח היא אינה סוגרת — היא שורת תוכן.
  const inside = renderMd(mdMgr, '```\nx\n``` aa ```\ny\n```').view;
  eq(inside.querySelectorAll('.sticky-md-code-block').length, 1, 'בלוק אחד');
  eq(inside.querySelectorAll('.sticky-md-pre').map((r) => r.textContent).join(' | '), 'x | ``` aa ``` | y',
    'שורת הקוד בשורה נשארה בתוך הבלוק');
});

check('גדר: שלושה בתוך שלושה — הסטייה המכוונת מ-markdown-it', () => {
  // **גדר באורך מספיק סוגרת גם כשיש אחריה שם שפה** (החלטת המשתמש, 18.12.2026). ב-markdown-it השורה "```python"
  // באמצע בלוק של שלושה אינה סוגרת (דוגמה 147), ולכן הגדר האחרונה בדוגמה נשארת שם פתוחה ובולעת את כל המשך
  // הפתק — כותרת וצ'קבוקס. כאן הבלוק נסגר בה, כמו לפני שהאורך נספר, והנזק נשאר בדוגמה.
  // הבדיקה הזו קיימת כדי שאיש לא "יתקן" את זה: היא עוברת גם על הקוד שלפני השינוי, ובכוונה.
  const content = ['```', 'דוגמה:', '```python', 'print(1)', '```', '```', '# כותרת אחרי', '- [ ] משימה'].join('\n');
  eq(JSON.stringify(noteFenceBlocks(content).map((b) => [b.start, b.text])),
    JSON.stringify([[0, 'דוגמה:'], [4, '']]), 'הפתק: שני בלוקים, והשני ריק');
  const doc = docFenceBlocks(content);
  eq(doc.length, 2, 'בקרה: גם markdown-it רואה שני בלוקים');
  eq(doc[1].text.includes('# כותרת אחרי'), true, 'בקרה: אבל אצלו השני בולע את הכותרת');
  const { view } = renderMd(mdMgr, content);
  eq(!!view.querySelector('.sticky-md-h1'), true, 'הכותרת שאחרי הדוגמה היא כותרת');
  eq(view.querySelectorAll('.sticky-task-box').length, 1, 'והצ\'קבוקס לחיץ');
});

check('גדר: ארבעה גרשיים ומעלה — אותם בלוקים כמו בתצוגת המסמך, על 4,000 מסמכים אקראיים', () => {
  // **בלוק ארוך שבתוכו בלוקים קצרים ממנו וסגורים, ושורות של קוד בשורה לפניו, בתוכו ואחריו.** לכל מסמך
  // משווים את הבלוקים של הפתק לאלה של markdown-it: שורת הפתיחה, שם השפה והתוכן — ומהתוכן נגזר גם איפה
  // הבלוק נגמר. ``SENTINEL`` בסוף מבחין בין "נסגר בשורה האחרונה" ל"לא נסגר".
  //
  // מה **אינו** כאן, כי שם הפתק שונה בכוונה: בלוק פנימי באורך החיצוני ועם שם שפה (שלושה בתוך שלושה, הבדיקה
  // שלמעלה), גדר מוזחת ארבעה רווחים ומעלה, גדר של טילדות כגדר חיצונית, ושורות של רשימה או ציטוט מחוץ לבלוק —
  // לפתק אין מכולות של markdown-it (``docs/dev/sticky_notes_extending_markdown.rst``).
  const TOP = ['טקסט בעברית', 'plain text', '', '`x`', '``` aa ```', '```` b ````', 'a ``` b', '`` ` ``'];
  const INNER = ['שורה בעברית', 'code()', '', '`x`', '``` aa ```', '- [ ] בדוגמה', '# כותרת בדוגמה', '  indented',
    '~~~', '::: note', '| a | b |', '|---|---|'];
  const INFOS = ['', 'js', 'md', ' python', 'text x'];
  const random = fenceRng(20261218);
  const lines = (n, from) => Array.from({ length: Math.floor(random() * (n + 1)) }, () => fencePick(random, from));
  const innerBlock = (outer) => {
    const run = '`'.repeat(3 + Math.floor(random() * (outer - 3)));
    return [run + fencePick(random, INFOS), ...lines(3, INNER), ' '.repeat(Math.floor(random() * 4)) + run];
  };
  let withInner = 0, unclosed = 0;
  for (let n = 0; n < 4000; n += 1){
    const outer = 4 + Math.floor(random() * 3);
    const body = [];
    for (let k = Math.floor(random() * 4); k > 0; k -= 1){
      if (random() < 0.5){ body.push(...innerBlock(outer)); withInner += 1; } else body.push(...lines(2, INNER));
    }
    const doc = [...lines(3, TOP), '`'.repeat(outer) + fencePick(random, INFOS), ...body];
    if (random() < 0.15) unclosed += 1;
    else doc.push(' '.repeat(Math.floor(random() * 4)) + '`'.repeat(outer + Math.floor(random() * 3)) + fencePick(random, ['', '  ', '\t']));
    doc.push(...lines(2, TOP));
    if (random() < 0.4) doc.push('```' + fencePick(random, INFOS), ...lines(2, INNER), '```');
    doc.push(...lines(2, TOP), 'SENTINEL');
    const text = doc.join('\n');
    eq(JSON.stringify(noteFenceBlocks(text)), JSON.stringify(docFenceBlocks(text)), 'מסמך: ' + JSON.stringify(text));
  }
  // אם המחולל הפסיק לייצר בלוקים פנימיים או בלוקים שלא נסגרו, ההשוואה הייתה עוברת בלי לבדוק אותם.
  eq(withInner > 2000, true, `בלוקים פנימיים: ${withInner}`);
  eq(unclosed > 300, true, `בלוקים שלא נסגרו: ${unclosed}`);
});

check('גדר: בפתק עם גדרות של שלושה בלבד כל שורת גדר פותחת או סוגרת — כמו לפני שהאורך נספר', () => {
  // **מה שלא השתנה, על 4,000 פתקים אקראיים.** לפני דצמבר 2026 כל שורה שמתחילה בשלושה גרשיים פתחה בלוק או
  // סגרה אותו, בלי קשר לשם השפה. בפתק שכל הגדרות בו של שלושה, וכל אחת בלי גרש בהמשך השורה, הכלל החדש נותן
  // בדיוק את זה — והבדיקה מחשבת את הצפוי מהכלל הישן עצמו (``OLD_FENCE_RE``), ולא מהכלל החדש. השינוי המכוון
  // היחיד בפתקים כאלה הוא שורה שמתחילה בקוד בשורה של שלושה גרשיים, והיא אינה כאן — הבדיקה שלה למעלה.
  const OLD_FENCE_RE = /^[ \t]*```/;
  const VOCAB = ['```', '```python', '```js x', '  ```', '\t```md', 'טקסט', '', '`x`', '- [ ] משימה', '# כותרת', '``', 'a ``` b'];
  const random = fenceRng(20261219);
  let blocks = 0;
  for (let n = 0; n < 4000; n += 1){
    const lines = Array.from({ length: 1 + Math.floor(random() * 10) }, () => fencePick(random, VOCAB));
    const expected = [];
    for (let k = 0, open = null; k <= lines.length; k += 1){
      const isFence = k < lines.length && OLD_FENCE_RE.test(lines[k]);
      if (open === null){
        if (isFence) open = { start: k, lang: lines[k].replace(OLD_FENCE_RE, '').trim().split(/\s+/)[0] || '', body: [] };
      } else if (isFence || k === lines.length){
        expected.push({ start: open.start, lang: open.lang, text: open.body.join('\n') });
        open = null;
      } else open.body.push(lines[k]);
    }
    blocks += expected.length;
    eq(JSON.stringify(noteFenceBlocks(lines.join('\n'))), JSON.stringify(expected), 'פתק: ' + JSON.stringify(lines));
  }
  eq(blocks > 3000, true, `בלוקים: ${blocks}`);
});

check('גדר: MD_FENCE_RE מסכים עם RtlCode.fenceOpening על גדר גרשיים', () => {
  // **שני עותקים של אותה שאלה, ולכן הצלבה.** המנוע מזהה גדר בעצמו, כדי שבלוקי קוד יזוהו גם בלי
  // ``window.RtlCode`` (רק היישור לימין נופל אז), ו-``fenceOpening`` היא התשובה של תצוגת המסמך, שנבדקת מול
  // markdown-it ב-``tests/rtl-code-inner-fences.test.js``. כאן — אותה תשובה על כל שורה: האם זו גדר, אורך
  // הרצף, ושם השפה בתווית. ההבדל המכוון היחיד: גדר של טילדות אינה גדר בפתק.
  const R = sandbox.window.RtlCode;
  const { MD_FENCE_RE } = sandbox.window.StickyMdRender;
  const lines = [];
  for (const indent of ['', ' ', '   ', '    ', '\t', ' \t ']){
    for (const marker of ['`', '~']){
      for (let len = 0; len <= 6; len += 1){
        for (const rest of ['', 'js', ' js', 'js title="a b"', ' a`', '`', ' ```', 'x y', '  ', '\t', ' עברית', ' ~~~', '``']){
          lines.push(indent + marker.repeat(len) + rest);
        }
      }
    }
  }
  let fences = 0;
  for (const line of lines){
    const ours = MD_FENCE_RE.exec(line);
    const theirs = R.fenceOpening(line);
    const backtick = !!theirs && theirs.marker === '`';
    eq(!!ours, backtick, 'גדר? ' + JSON.stringify(line));
    if (!ours) continue;
    fences += 1;
    eq(ours[1].length, theirs.length, 'אורך הרצף: ' + JSON.stringify(line));
    const lang = renderMd(mdMgr, line + '\nx').view.querySelector('.sticky-md-code-lang');
    eq(lang && lang.textContent, theirs.lang, 'שם השפה: ' + JSON.stringify(line));
  }
  eq(fences > 100, true, `שורות גדר שנבדקו: ${fences}`);
});

check('גדר: היסטים ואינדקס של צ\'קבוקס אחרי בלוק של ארבעה שיש בו משימות', () => {
  // **החוזה מול השרת, על בלוק ארוך.** ``sticky_notes_tasks`` סופר כל שורת ``- [ ]``, גם בתוך גדר, ולכן
  // ``tasksConsumed`` חייב לכסות את כל הבלוק — כולל מה שאחרי הגדר הפנימית הסוגרת. וכל שורת מקור היא אלמנט
  // עם ההיסט שלה, וגם שורות הגדר הפנימיות, שהן עכשיו שורות תוכן.
  const content = ['- [ ] לפני', '````md', '- [ ] בדוגמה', '```', '- [x] בתוך בלוק פנימי', '```', '- [ ] עוד בדוגמה', '````',
    '- [ ] אחרי', 'אחרון'].join('\n');
  const { el, ta, view } = renderMd(mdMgr, content);
  const boxes = view.querySelectorAll('.sticky-task-box');
  eq(boxes.map((b) => b.dataset.taskIndex).join(','), '0,4', 'שתי תיבות, והשנייה היא 4 — שלוש נספרו בבלוק');
  const rows = view.querySelectorAll('.sticky-md-pre');
  eq(rows.map((r) => Number(r.dataset.charOffset)).join(','),
    ['- [ ] בדוגמה', '```\n- [x]', '- [x] בתוך', '```\n- [ ] עוד', '- [ ] עוד'].map((s) => content.indexOf(s)).join(','),
    'כל שורת תוכן נושאת את ההיסט שלה, גם הגדרות הפנימיות');
  const last = view.children[view.children.length - 1];
  eq(Number(last.dataset.charOffset), content.indexOf('אחרון'), 'וההיסט אחרי הבלוק');
  mdMgr._enterEditFromView(el, { target: last });
  eq(ta.selectionStart, content.indexOf('אחרון'), 'והלחיצה נוחתת שם');
});

check('גדר: כפתור ההעתקה מחזיר את התוכן עם הגדרות הפנימיות, ובלי החיצוניות', async () => {
  const captured = [];
  const real = mdMgr._copyText;
  mdMgr._copyText = async (t) => { captured.push(t); return true; };
  try {
    const { view } = renderMd(mdMgr, '````md\nהסבר\n\n```js\nx()\n```\n````\nאחרי');
    await view.querySelector('.sticky-md-code-copy')._listeners.click({ stopPropagation(){} });
  } finally {
    mdMgr._copyText = real;
  }
  eq(captured.length, 1, 'נשלחה העתקה אחת');
  eq(captured[0], 'הסבר\n\n```js\nx()\n```', 'הדוגמה כמו שנכתבה');
});

/** השורות של בלוק הקוד היחיד בפתק שמקבלות ``is-ltr``, כטקסט שלהן — והאם הבלוק עצמו קיבל ``rtl-code``. */
function innerLtrRows(content){
  const box = renderMd(mdMgr, content).view.querySelector('.sticky-md-code-block');
  eq(!!box, true, 'נבנה בלוק קוד עבור: ' + JSON.stringify(content));
  return {
    rtl: box.classList.contains('rtl-code'),
    ltr: box.querySelectorAll('.sticky-md-pre').filter((r) => r._classes.has('is-ltr')).map((r) => r.textContent),
  };
}

check('RTL: דוגמת קוד בבלוק עברי — הגדרות והקוד שביניהן משמאל, והעברית מימין', () => {
  // ההכרעה היא ``RtlCode.innerFences``, אותה של תצוגת המסמך: מהגדר הפנימית ועד הגדר הסוגרת שלה, כולל שתיהן.
  const got = innerLtrRows(['````', 'הסבר בעברית על הדוגמה שלמטה', '```python', 'def f():', '    return 1', '```',
    'עוד הסבר בעברית אחרי הדוגמה', '````'].join('\n'));
  eq(got.rtl, true, 'הבלוק עברי');
  eq(got.ltr.join(' | '), '```python | def f(): |     return 1 | ```', 'שורות הדוגמה, ורק הן');
});

check('RTL: גדר פנימית עם טקסט עברי נשארת מימין, ובתוכה דוגמת קוד שוב משמאל', () => {
  // גדר פנימית בלי שם שפה שהתוכן שלה עברי היא טקסט — אותו כלל של בלוק רגיל — ולכן היא ושורות הגדר שלה
  // בכיוון הבלוק. בתוכה השאלה נשאלת שוב.
  const content = ['`````', 'הסבר', '````', 'טקסט עברי ארוך בתוך גדר פנימית בלי שם שפה', '```js', 'x()', '```',
    'עוד טקסט עברי', '````', 'סוף', '`````'].join('\n');
  const got = innerLtrRows(content);
  eq(got.rtl, true, 'הבלוק עברי');
  eq(got.ltr.join(' | '), '```js | x() | ```', 'רק דוגמת הקוד שבתוך הטקסט');
  // והתשובה היא של ``innerFences`` עצמה, על אותו טקסט — לא כלל שני.
  const body = content.split('\n').slice(1, -1);
  const fromRtlCode = sandbox.window.RtlCode.innerFences(body.join('\n'))
    .filter((p) => p.ltr).flatMap((p) => body.slice(p.from, p.to));
  eq(got.ltr.join(' | '), fromRtlCode.join(' | '), 'אותן שורות כמו innerFences');
});

check('RTL: אותו בלוק ב-LF וב-CRLF — אותן שורות משמאל לימין, והמקור להעתקה ולהיסטים כמו שנשמר', () => {
  // **CRLF מגיע רק למשטחים לקריאה בלבד.** הפתק בוובאפ מרנדר מ-``textarea.value``, והדפדפן מנרמל שם כל סיום שורה
  // ל-``\n``; התצוגה בתוך Claude (``note.content``) והתגובות בשרשור (``c.body``) מרנדרות את מה שנשמר, והשרת שומר
  // CRLF כמו שנשלח. לכן הבדיקה עוברת דרך ``render`` עם ``sourceOffsets``, כמו התצוגה בתוך Claude. עד דצמבר 2026
  // ``innerFences`` לא זיהתה שורת גדר שבסופה CR כסוגרת, וההסבר העברי שאחרי הדוגמה קיבל ``is-ltr``.
  const R = sandbox.window.StickyMdRender;
  const lines = ['````', 'הסבר בעברית על הדוגמה', '```js', 'x()', '```', 'עוד הסבר בעברית אחרי הדוגמה', '````', 'אחרי'];
  const read = (sep) => {
    const text = lines.join(sep);
    const engine = new R.Engine({ readOnly: true, sourceOffsets: true });
    const copied = [];
    engine._mdCodeCopyButton = (codeText) => { copied.push(codeText); return new FakeEl('button'); };
    const view = new FakeEl('div');
    engine._renderMarkdownView(view, text.split('\n'), { wantMd: true });
    const rows = view.querySelectorAll('.sticky-md-pre');
    return {
      text, rows, copied,
      ltr: rows.map((r, k) => (r._classes.has('is-ltr') ? k : -1)).filter((k) => k >= 0).join(','),
      rtl: !!view.querySelector('.sticky-md-code-block') && view.querySelector('.sticky-md-code-block').classList.contains('rtl-code'),
    };
  };
  const lf = read('\n');
  const crlf = read('\r\n');
  eq(lf.rtl && crlf.rtl, true, 'בשניהם הבלוק עברי');
  eq(lf.ltr, '1,2,3', 'ב-LF: שורות הדוגמה בלבד');
  eq(crlf.ltr, lf.ltr, 'ב-CRLF: אותן שורות');
  // **המקור לא השתנה:** כל שורה נושאת את ההיסט שלה בטקסט כמו שנשמר, וכפתור ההעתקה מקבל את השורות עם ה-CR שלהן.
  let at = crlf.text.indexOf('\r\n') + 2;
  crlf.rows.forEach((row, k) => {
    eq(Number(row.dataset.charOffset), at, 'ההיסט של שורה ' + k);
    at += lines[k + 1].length + 2;
  });
  eq(crlf.copied[0], lines.slice(1, 6).map((l) => l + '\r').join('\n'), 'ההעתקה — השורות כמו שנשמרו');
});

check('RTL: גדר טילדות בתוך בלוק עברי — משמאל, כמו בתצוגת המסמך', () => {
  // ``~~~`` אינה פותחת בלוק בפתק (החלטת המשתמש), אבל בתוך בלוק עברי היא גדר פנימית לפי CommonMark, כמו
  // שתצוגת המסמך מכריעה. זה אחד משני השינויים המכוונים בפתקים עם גדרות של שלושה בלבד.
  const got = innerLtrRows(['```', 'הסבר בעברית', '~~~', 'code()', '~~~', 'עוד הסבר', '```'].join('\n'));
  eq(got.rtl, true, 'הבלוק עברי');
  eq(got.ltr.join(' | '), '~~~ | code() | ~~~', 'שורות הטילדות והקוד');
});

check('RTL: בלוק שאינו עברי, או עם שם שפה — אף שורה אינה מסומנת', () => {
  const latin = innerLtrRows('````\nsome text\n```js\nx()\n```\n````');
  eq(latin.rtl, false, 'בלוק לועזי אינו מתהפך');
  eq(latin.ltr.length, 0, 'ואין בו is-ltr — הוא כולו משמאל ממילא');
  const declared = innerLtrRows('````python\n' + HEB + '\n```js\nx()\n```\n````');
  eq(declared.rtl, false, 'שם שפה חוסם');
  eq(declared.ltr.length, 0, 'ואין is-ltr');
});

check('RTL: בלי window.RtlCode — בלוק של ארבעה עדיין מזוהה כולו, רק בלי יישור', () => {
  // **זיהוי הגדר נשאר במנוע**, ולכן היעדר ``RtlCode`` מוריד רק את היישור. חריגה כאן הייתה נבלעת ב-``try/catch``
  // של ``_syncTaskView`` ומשאירה את הפתק בלי Markdown, בלי שגיאה.
  const saved = sandbox.window.RtlCode;
  try {
    delete sandbox.window.RtlCode;
    const { view } = renderMd(mdMgr, '````\n' + HEB + '\n```js\nx()\n```\n````\nאחרי');
    const boxes = view.querySelectorAll('.sticky-md-code-block');
    eq(boxes.length, 1, 'בלוק אחד');
    eq(boxes[0].querySelectorAll('.sticky-md-pre').length, 4, 'ארבע שורות תוכן');
    eq(boxes[0].classList.contains('rtl-code'), false, 'בלי היפוך');
    eq(view.querySelectorAll('.sticky-md-pre').some((r) => r._classes.has('is-ltr')), false, 'ובלי is-ltr');
    eq(view.hidden, false, 'והתצוגה נחשפה — הרינדור הגיע לסופו');
  } finally {
    sandbox.window.RtlCode = saved;
  }
});

check('RTL: ל-CSS יש כלל שמחזיר דוגמת קוד משמאל, בלי text-align ובלי important', () => {
  const decls = fs.readFileSync(
    path.join(__dirname, '..', 'webapp', 'static', 'css', 'sticky-md-render.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
  const rule = /\.sticky-md-code-block\.rtl-code\s+\.sticky-md-pre\.is-ltr\s*\{([^}]*)\}/.exec(decls);
  eq(!!rule, true, 'קיים כלל לשורה המסומנת');
  eq(/direction\s*:\s*ltr/.test(rule[1]), true, 'והוא מחזיר את הכיוון');
  // (0,4,0) מול (0,3,0) של הכלל שמהפך, ולכן אין צורך ב-important; ו-``text-align`` נשאר ``start`` ועוקב
  // אחרי ``direction``, כמו בכלל שמהפך.
  eq(/!important/.test(rule[1]), false, 'בלי important');
  eq(/text-align/.test(rule[1]), false, 'ובלי text-align');
});

// ---------- הערות ומחרוזות בעברית בתוך בלוק קוד ----------
//
// כמו בתצוגת המסמך (``RtlCode.isolateHebrewTokens``): הגוף של הערה או מחרוזת עברית נעטף ב-``<span dir="rtl">``. כאן נבדק
// מה שהמנוע בונה; אילו קטעים נבחרים מכל שפה — ``tests/rtl-code-tokens.test.js``; הסדר על המסך, והשוואה למסמך עצמו —
// ``tests/test_sticky_code_hebrew_browser.py``.

const CODE_NOTE = ['לפני', '```python', 'def f(a, b):', '    """True אם ה-API ענה', '    שורה שנייה עם id בעברית"""', '',
  '    return a < b and "שלום עם id בעברית"  # הערה עם API בעברית', '    # הערה', '```', 'אחרי'].join('\n');
/** הקטעים שנעטפים ב-``CODE_NOTE``, לפי שורת הקוד. */
const CODE_NOTE_WRAPS = [[], ['True אם ה-API ענה'], ['שורה שנייה עם id בעברית'], [], ['שלום עם id בעברית', 'הערה עם API בעברית'], []];

/** לכל שורת קוד בתצוגה — הטקסט של כל ``span`` עם ``dir="rtl"`` בה. */
function wrapsByRow(view){
  return view.querySelectorAll('.sticky-md-pre').map((row) =>
    row.querySelectorAll('span').filter((s) => s.getAttribute('dir') === 'rtl').map((s) => s.textContent));
}

check('עברית בקוד: הגוף של הערה ומחרוזת נעטף, ומה שמסביבו נשאר טקסט', () => {
  const { view } = renderMd(mdMgr, CODE_NOTE);
  eq(JSON.stringify(wrapsByRow(view)), JSON.stringify(CODE_NOTE_WRAPS));
  const row = view.querySelectorAll('.sticky-md-pre')[4];
  eq(row.children.map((c) => (c.nodeType === 3 ? `text(${c.textContent})` : `${c.tagName}(${c.textContent})`)).join(' '),
    'text(    return a < b and ") span(שלום עם id בעברית) text("  # ) span(הערה עם API בעברית)');
  const spans = row.querySelectorAll('span');
  eq(spans.every((s) => Object.keys(s._attrs).join() === 'dir' && s._classes.size === 0 && s.innerHTML === ''), true,
    'על העטיפה יש רק dir: כיוון או בידוד ב-CSS היו גוברים עליו');
});

check('עברית בקוד: הטקסט, ההיסט וההעתקה נשארים של המקור', async () => {
  const copied = [];
  const real = mdMgr._copyText;
  mdMgr._copyText = async (t) => { copied.push(t); return true; };
  const lines = CODE_NOTE.split('\n');
  try {
    const { el, ta, view } = renderMd(mdMgr, CODE_NOTE);
    const rows = view.querySelectorAll('.sticky-md-pre');
    eq(rows.length, 6, 'אלמנט לכל שורת קוד');
    let at = lines.slice(0, 2).join('\n').length + 1;
    rows.forEach((row, k) => {
      const source = lines[k + 2];
      eq(row.textContent, source === '' ? ' ' : source, 'הטקסט של שורה ' + k);
      eq(Number(row.dataset.charOffset), at, 'ההיסט של שורה ' + k);
      at += source.length + 1;
    });
    await view.querySelector('.sticky-md-code-copy')._listeners.click({ stopPropagation(){} });
    // לחיצה על העטיפה עצמה נוחתת בתחילת השורה שלה, כמו לחיצה על השורה.
    mdMgr._enterEditFromView(el, { target: rows[4].querySelector('span') });
    eq(ta.selectionStart, CODE_NOTE.indexOf('    return'), 'הסמן בתחילת השורה');
  } finally {
    mdMgr._copyText = real;
  }
  eq(copied.join('|'), lines.slice(2, 8).join('\n'), 'ההעתקה מהמקור');
});

check('עברית בקוד: בלי שפה, בשפה לא מוכרת, או כשאין מה לעטוף — השורות כמו שהיו', () => {
  ['```\nconst name = "x"; const other = "y"; // הערה עם id\n```', '```mermaid\nA --> B %% הערה עם id בעברית\n```',
    '```js\nconst x = 1; // plain\n```', '```html\n<p>שלום עם id בעברית</p>\n```'].forEach((content) => {
    const { view } = renderMd(mdMgr, content);
    eq(JSON.stringify(wrapsByRow(view)), '[[]]', content);
  });
});

check('עברית בקוד: בלוק עברי שכולו מימין נשאר כמו שהיה, גם דוגמת הקוד שבתוכו', () => {
  // ``md`` הוא בלוק שיכול להתיישר לימין, ו-highlight.js מכיר אותו: טקסט של קישור הוא בו מחרוזת.
  const body = ['הסבר בעברית על הדוגמה שלמטה', '[המדריך של ה-API בעברית](https://a.b)', '```js', 'x(); // הערה עם id בעברית', '```'];
  const content = ['````md', ...body, '````'].join('\n');
  const got = innerLtrRows(content);
  eq(got.rtl && got.ltr.length === 3, true, 'בקרה: הבלוק עברי, ובתוכו דוגמת קוד');
  const { CodeTokens, RtlCode } = sandbox.window;
  const code = body.join('\n') + '\n';
  eq(RtlCode.highlightedHebrewRanges(CodeTokens.scan(code, 'md'), code).length, 1, 'בקרה: הזיהוי עצמו היה עוטף את הקישור');
  eq(JSON.stringify(wrapsByRow(renderMd(mdMgr, content).view)), '[[],[],[],[],[]]', 'בלי עטיפות');
});

check('עברית בקוד: אותן עטיפות ב-LF וב-CRLF, והשורות נשארות כמו שנשמרו', () => {
  // CRLF מגיע רק למשטחים לקריאה בלבד (הבדיקה "RTL: אותו בלוק ב-LF וב-CRLF" למעלה). בלוק טקסט ב-YAML הוא דוגמה ש-
  // highlight.js לא מזהה כמחרוזת כשיש CR אחרי ה-``|``.
  const lines = ['```yaml', 'run: |', '  שורה ראשונה עם id בעברית', '  שורה שנייה עם API בעברית', '# הערה עם key בעברית', '```'];
  const expected = JSON.stringify([[], ['שורה ראשונה עם id בעברית'], ['שורה שנייה עם API בעברית'], ['הערה עם key בעברית']]);
  const { CodeTokens, RtlCode, StickyMdRender } = sandbox.window;
  const withCr = lines.slice(1, 5).map((l) => l + '\r\n').join('');
  eq(RtlCode.highlightedHebrewRanges(CodeTokens.scan(withCr, 'yaml'), withCr).length, 1, 'בקרה: עם ה-CR רק ההערה מזוהה');
  for (const sep of ['\n', '\r\n']){
    const view = StickyMdRender.render(new FakeEl('div'), lines.join(sep), { sourceOffsets: true });
    eq(JSON.stringify(wrapsByRow(view)), expected, JSON.stringify(sep));
    const rows = view.querySelectorAll('.sticky-md-pre');
    eq(rows.map((r) => r.textContent).join('\n'), lines.slice(1, 5).join(sep) + sep.slice(0, -1), 'הטקסט, עם ה-CR אם היה');
    eq(Number(rows[2].dataset.charOffset), lines.slice(0, 3).join(sep).length + sep.length, 'ההיסט בטקסט כמו שנשמר');
  }
});

check('עברית בקוד: הקוד נשלח לזיהוי עם ירידת השורה שבסופו, כמו במסמך', () => {
  // docstring שלא נסגר ונגמר בגרש: במסמך התוכן של הבלוק נגמר ב-``\n``, ולכן הגרש הוא תוכן ולא סגירה של המחרוזת.
  const { view } = renderMd(mdMgr, '```python\n"""פתיחה עם id "וציטוט בעברית"\n```');
  eq(JSON.stringify(wrapsByRow(view)), JSON.stringify([['פתיחה עם id "וציטוט בעברית"']]));
});

check('עברית בקוד: בלי window.CodeTokens הבלוק מוצג כמו לפני הכלל', () => {
  // היעדר יכולת סטטי — כמו בבדיקות על ``window.RtlCode``, וגם כאן נטען על התצוגה כולה.
  const saved = sandbox.window.CodeTokens;
  try {
    delete sandbox.window.CodeTokens;
    const { view } = renderMd(mdMgr, CODE_NOTE);
    eq(view.hidden, false, 'הרינדור הגיע לסופו');
    eq(JSON.stringify(wrapsByRow(view)), JSON.stringify(CODE_NOTE_WRAPS.map(() => [])), 'בלי עטיפות');
    eq(view.querySelectorAll('.sticky-md-pre').map((r) => r.textContent).join('\n'),
      CODE_NOTE.split('\n').slice(2, 8).join('\n').replace('\n\n', '\n \n'), 'והשורות שלמות');
  } finally {
    sandbox.window.CodeTokens = saved;
  }
});

check('עברית בקוד: תקלה בזיהוי משאירה את הבלוק כטקסט, נרשמת, ולא מפילה את הפתק', () => {
  // בלי ה-``try`` של ``isolateHebrewInRows`` החריגה עולה ל-``_syncTaskView``, שבולע אותה, והפתק נשאר בלי מארקדאון.
  const saved = sandbox.window.CodeTokens;
  const warned = [];
  const realConsole = sandbox.console;
  try {
    sandbox.window.CodeTokens = { scan() { throw new Error('probe'); } };
    sandbox.console = { ...console, warn: (...args) => warned.push(args.map(String).join(' ')) };
    const { view } = renderMd(mdMgr, CODE_NOTE + '\n# כותרת');
    eq(view.hidden, false, 'הרינדור הגיע לסופו');
    eq(!!view.querySelector('.sticky-md-h1'), true, 'ומה שאחרי הבלוק מרונדר');
    eq(JSON.stringify(wrapsByRow(view)), JSON.stringify(CODE_NOTE_WRAPS.map(() => [])), 'בלי עטיפות');
  } finally {
    sandbox.window.CodeTokens = saved;
    sandbox.console = realConsole;
  }
  eq(warned.join('|'), 'isolateHebrewInRows failed Error: probe', 'אזהרה אחת, בשם של הפונקציה');
});

// ---------- בלוקי אלרט (``::: note``) ----------
//
// התחביר אינו שלנו: הוא של ``markdown-it-container@4.0.0``, שמרנדר את אותם
// בלוקים בתצוגת המסמך. **כל הציפיות כאן נמדדו מולו בפועל** ולא נזכרו —
// הורצה השוואה של מבנה הקינון על 31 קלטים, וכולם תאמו.

/** האלרטים בתצוגה, כרשימה שטוחה של ``{ type, title }`` לפי סדר הופעה. */
function alerts(view){
  return view.querySelectorAll('.admonition').map((box) => {
    const type = [...box._classes].find((c) => c.startsWith('admonition-')).slice('admonition-'.length);
    const label = box.querySelector('.sticky-md-alert-label');
    return { type, title: label ? label.textContent : null };
  });
}

check('אלרט: ::: note בונה מעטפת עם הכותרת בעברית ועם אייקון', () => {
  const { view } = renderMd(mdMgr, '::: note\nגוף\n:::');
  const found = alerts(view);
  eq(found.length, 1, 'אלרט אחד');
  eq(found[0].type, 'note', 'הסוג על המחלקה');
  eq(found[0].title, 'הערה', 'התווית מ-ADMONITION_TITLES');
  const icon = view.querySelector('.sticky-md-alert-icon');
  eq(!!icon, true, 'יש חריץ אייקון');
  eq(icon.innerHTML.startsWith('<svg'), true, 'והוא מכיל את ה-SVG המשותף');
});

check('אלרט: כל הסוגים שבמפה המשותפת מזוהים', () => {
  // **הרשימה נגזרת מהמפה ולא מוקלדת כאן.** רשימה מוקלדת הייתה נשארת
  // מאחור בדיוק כשמישהו מוסיף סוג חדש — כלומר בדיוק כשהיא נחוצה.
  const types = Object.keys(sandbox.window.ADMONITION_TITLES);
  eq(types.length > 0, true, 'המפה נטענה לסנדבוקס');
  types.forEach((type) => {
    const { view } = renderMd(mdMgr, '::: ' + type + '\nגוף\n:::');
    const found = alerts(view);
    eq(found.length, 1, 'הסוג ' + type + ' מזוהה');
    eq(found[0].title, sandbox.window.ADMONITION_TITLES[type], 'התווית של ' + type);
  });
});

check('אלרט: סוג לא מוכר נשאר טקסט', () => {
  // נמדד מול markdown-it-container: סוג שלא נרשם אינו מכולה, והשורה
  // מרונדרת כפסקה רגילה.
  // ``**גוף**`` כאן אינו קישוט: ``::: foo`` לבדו הוא פתק בלי שום מבנה
  // מארקדאון, ולכן התצוגה כלל אינה נפתחת — נכון, אבל אז הבדיקה הייתה
  // עוברת בלי לבדוק כלום. המבנה פותח את התצוגה, וכך נראה מה קרה לשורה.
  const { view } = renderMd(mdMgr, '::: foo\n**גוף**\n:::');
  eq(alerts(view).length, 0, 'לא נבנה אלרט');
  eq(view.textContent.includes('::: foo'), true, 'והשורה נשארה גלויה כטקסט');
  eq(view.textContent.includes(':::'), true, 'וגם שורת הסגירה, שאינה סוגרת דבר');
});

check('אלרט: גבול מילה — ספרה וקו תחתון פוסלים, נקודה לא', () => {
  // שלושתם נמדדו: ``::: note2`` ו-``::: note_x`` אינם מכולה כי ה-``\b``
  // בוולידציה של התוסף נכשל בין שני תווי-מילה; ``::: note.x`` כן מכולה,
  // והשארית הופכת לכותרת.
  eq(alerts(renderMd(mdMgr, '::: note2\nא\n:::').view).length, 0, 'note2');
  eq(alerts(renderMd(mdMgr, '::: note_x\nא\n:::').view).length, 0, 'note_x');
  eq(alerts(renderMd(mdMgr, '::: noteX\nא\n:::').view).length, 0, 'noteX');
  const dotted = alerts(renderMd(mdMgr, '::: note.x\nא\n:::').view);
  eq(dotted.length, 1, 'note.x כן');
  eq(dotted[0].title, '.x', 'והשארית היא הכותרת');
});

check('אלרט: :::note בלי רווח, ורישיות אינה משנה', () => {
  eq(alerts(renderMd(mdMgr, ':::note\nא\n:::').view).length, 1, 'בלי רווח');
  eq(alerts(renderMd(mdMgr, '::: NOTE\nא\n:::').view)[0].type, 'note', 'אותיות גדולות');
});

check('אלרט: כותרת מותאמת גוברת על תווית ברירת המחדל', () => {
  const found = alerts(renderMd(mdMgr, '::: warning שים לב!\nא\n:::').view);
  eq(found[0].type, 'warning');
  eq(found[0].title, 'שים לב!', 'הטקסט שאחרי הסוג');
});

check('אלרט: רק מחרוזת נכנסת ל-innerHTML של האייקון', () => {
  // ``_appendAlertIcon`` הוא **המקום היחיד בקובץ שנוגע ב-``innerHTML``**,
  // ולכן החוזה שלו הוא היחיד שצריך שמירה מפורשת: נכנסת לשם מחרוזת
  // סטטית מהמפה המשותפת, ושום דבר אחר. בלי בדיקת הטיפוס, ערך שאינו
  // מחרוזת היה נכתב כ-``[object Object]`` בתוך הכותרת.
  const icons = sandbox.window.ADMONITION_ICONS;
  const saved = icons.note;
  try {
    icons.note = { evil: true };
    const { view } = renderMd(mdMgr, '::: note\nגוף\n:::');
    eq(alerts(view).length, 1, 'האלרט עדיין נבנה');
    eq(!!view.querySelector('.sticky-md-alert-icon'), false, 'ובלי חריץ אייקון כלל');
    eq(view.textContent.includes('[object Object]'), false, 'ושום דבר לא דלף לתצוגה');
  } finally {
    icons.note = saved;
  }
});

check('אלרט: הכותרת המותאמת היא טקסט, לעולם לא תגית', () => {
  // **החוק שמעל כל השאר בפתקים.** הכותרת היא טקסט שהמשתמש הקליד, ולכן
  // היא נכתבת ל-``textContent`` על צומת נפרד מהאייקון. ``innerHTML`` על
  // אותו צומת היה הופך את הזריקה לתגית.
  const { view } = renderMd(mdMgr, '::: note <script>alert(1)</script>\nא\n:::');
  const label = view.querySelector('.sticky-md-alert-label');
  eq(label.textContent, '<script>alert(1)</script>', 'הוצג כטקסט');
  eq(label.innerHTML, '', 'ולא נכתב כ-HTML');
});

check('אלרט: מפתח מהפרוטוטיפ אינו סוג', () => {
  // ``titles[type]`` לבדו היה מחזיר פונקציה עבור ``constructor`` ומקבל
  // אותה כסוג תקף. שם הסוג מגיע מטקסט שהמשתמש הקליד — קלט חיצוני לכל דבר.
  eq(alerts(renderMd(mdMgr, '::: constructor\nא\n:::').view).length, 0, 'constructor');
  eq(alerts(renderMd(mdMgr, '::: toString\nא\n:::').view).length, 0, 'toString');
});

check('אלרט: בלי שורת סגירה — נמשך עד סוף הפתק', () => {
  // נמדד: ``markdown-it-container`` סוגר מכולה פתוחה בסוף המסמך.
  const { view } = renderMd(mdMgr, '::: tip\nא\nב');
  const box = view.querySelector('.admonition');
  eq(!!box, true, 'נבנה אלרט');
  const inner = box.querySelector('.admonition-content');
  eq(inner.querySelectorAll('.sticky-task-line').length, 2, 'שתי שורות התוכן בפנים');
});

check('אלרט: שורת סגירה קצרה מהפתיחה אינה סוגרת', () => {
  // נמדד: ``:::: note`` שנסגר ב-``:::`` — ה-``:::`` נשאר תוכן, והמכולה
  // נסגרת רק בסוף. הכלל בתוסף: ``marker_count`` של הסגירה ≥ של הפתיחה.
  const { view } = renderMd(mdMgr, ':::: note\nא\n:::\nב');
  eq(alerts(view).length, 1, 'אלרט אחד');
  const inner = view.querySelector('.admonition-content');
  eq(inner.textContent.includes(':::'), true, 'ה-::: הקצר נשאר תוכן');
  eq(inner.textContent.includes('ב'), true, 'וגם מה שאחריו נשאר בפנים');
});

check('אלרט: ::: x אינו סוגר — אחרי הנקודתיים מותרים רווחים בלבד', () => {
  const { view } = renderMd(mdMgr, '::: note\nא\n::: x\nב');
  eq(alerts(view).length, 1);
  eq(view.querySelector('.admonition-content').textContent.includes('::: x'), true, 'נשאר תוכן');
});

check('אלרט: קינון — הסגירה סוגרת את החיצוני ביותר שאורכו מתאים', () => {
  // **זו ההתנהגות שהכי קל לטעות בה.** האינטואיציה אומרת "סוגר את
  // הפנימי"; בפועל ב-markdown-it כל מכולה סורקת קדימה אחר סגירה משלה,
  // והפנימיות נסגרות בסוף ההורה. נמדד על שלוש רמות, בשני סדרי סגירה.
  const { view } = renderMd(mdMgr, '::::: note\nא\n:::: tip\nב\n::: info\nג\n::::\nד\n:::::\nה');
  const found = alerts(view);
  eq(found.map((a) => a.type).join(','), 'note,tip,info', 'שלוש רמות, מבחוץ פנימה');
  // ``::::`` סוגר את info ואת tip ומשאיר את note פתוח, ולכן ``ד`` בתוך note
  const note = view.querySelector('.admonition');
  const noteBody = note.querySelector('.admonition-content');
  eq(noteBody.textContent.includes('ד'), true, 'ד נשאר בתוך note');
  // ``:::::`` סוגר את note, ולכן ``ה`` כבר מחוץ לכל אלרט
  const top = view.children[view.children.length - 1];
  eq(top.textContent, 'ה', 'ה הוא שורה עליונה, מחוץ לאלרט');
});

check('אלרט: התוכן עובר את מנוע המארקדאון המלא', () => {
  const { view } = renderMd(mdMgr, '::: info\n**מודגש** `קוד`\n# כותרת\n| א | ב |\n|---|---|\n| 1 | 2 |\n:::');
  const body = view.querySelector('.admonition-content');
  eq(!!body.querySelector('strong.sticky-md-bold'), true, 'מודגש');
  eq(!!body.querySelector('code.sticky-md-code'), true, 'קוד בשורה');
  eq(!!body.querySelector('.sticky-md-h1'), true, 'כותרת');
  eq(!!body.querySelector('table'), true, 'טבלה — ונבנתה בתוך האלרט ולא לצידו');
});

check('אלרט: charOffset — הכותרת יושבת על שורת הפתיחה', () => {
  const content = '::: note\nגוף\n:::';
  const { el, ta, view } = renderMd(mdMgr, content);
  const title = view.querySelector('.admonition-title');
  eq(title.dataset.charOffset, '0', 'ההיסט של ``::: note``');
  // ההיסט לבדו אינו מספיק — ``_enterEditFromView`` חייב באמת למצוא אותו
  // דרך ``closest('.sticky-task-line')``, ולכן הכותרת נושאת את המחלקה.
  const label = title.querySelector('.sticky-md-alert-label');
  mdMgr._enterEditFromView(el, { target: label });
  eq(ta.selectionStart, 0, 'לחיצה על הכותרת מחזירה לעריכה בשורת הפתיחה');
});

check('אלרט: charOffset — שורת הסגירה נצרכת אבל מקדמת את ההיסט', () => {
  // **הבדיקה שמגינה על החשבון המצטבר.** שורת ``:::`` אינה מייצרת אלמנט
  // (אין לה מה להציג), בדיוק כמו שורת המפריד של טבלה — אבל בלי קידום
  // ההיסט עליה, כל מה שאחרי האלרט מוסט באורך שורה שלמה ולחיצה נוחתת
  // בשורה הלא נכונה.
  const content = '::: note\nגוף\n:::\nאחרי האלרט';
  const { el, ta, view } = renderMd(mdMgr, content);
  const rows = view.querySelectorAll('.sticky-task-line');
  const last = rows[rows.length - 1];
  eq(last.textContent, 'אחרי האלרט', 'זו אכן השורה שאחרי');
  eq(Number(last.dataset.charOffset), content.indexOf('אחרי האלרט'), 'ההיסט מצביע לתחילתה');
  mdMgr._enterEditFromView(el, { target: last });
  eq(ta.selectionStart, content.indexOf('אחרי האלרט'), 'והלחיצה נוחתת שם');
});

check('אלרט: אינדקס המשימות אינו זז בגלל האלרט', () => {
  // **החמור מכולם, כי הוא נשלח לשרת.** ``sticky_notes_tasks`` בשרת סופר
  // כל שורת ``- [ ]`` בתוכן — הוא אינו מפרש אלרטים כלל — ולכן הסידור
  // בלקוח חייב להתקדם בדיוק כמוהו. אינדקס שזז מסמן משימה אחרת מזו
  // שנלחצה. שורות המרקר עצמן לעולם אינן שורות משימה: הן מתחילות
  // בנקודתיים, ו-``TASK_LINE_RE`` דורש ``-`` או ``*``.
  const { view } = renderMd(mdMgr, '- [ ] לפני\n::: todo\n- [ ] בתוך\n:::\n- [x] אחרי');
  const boxes = view.querySelectorAll('.sticky-task-box');
  eq(boxes.length, 3, 'שלוש תיבות');
  eq(boxes.map((b) => b.dataset.taskIndex).join(','), '0,1,2', 'סידור רציף');
  eq(boxes[2].checked, true, 'והמצב נקרא נכון');
});

check('אלרט: לחיצה על שורה בתוך אלרט מחזירה לעריכה באותה שורה', () => {
  const content = '::: note\nשורה ראשונה\nשורה שנייה\n:::';
  const { el, ta, view } = renderMd(mdMgr, content);
  const rows = view.querySelector('.admonition-content').querySelectorAll('.sticky-task-line');
  mdMgr._enterEditFromView(el, { target: rows[1] });
  eq(ta.selectionStart, content.indexOf('שורה שנייה'), 'הסמן בתחילת השורה שנלחצה');
});

check('אלרט: ::: בתוך גדר קוד נשאר ליטרלי — סטייה מתועדת', () => {
  // **סטייה מכוונת מ-markdown-it, ונמדדה שם.** הסורק של המכולה קורא
  // שורות גולמיות ואינו מודע לגדרות, ולכן אצלו ה-``:::`` שבתוך הגדר סוגר
  // את הבלוק ושובר את הגדר לשניים. בפתק זו תוצאה גרועה למשתמש, וזו גם
  // אותה עמדה שהפתק כבר נוקט בטבלה שבתוך גדר.
  const { view } = renderMd(mdMgr, '::: note\n```\n:::\n```\nאחרי\n:::');
  const found = alerts(view);
  eq(found.length, 1, 'אלרט אחד');
  const body = view.querySelector('.admonition-content');
  // הגדר נצרכת שלמה ונסגרת בגדר השנייה, ולכן יש בה **שורת תוכן אחת**
  // — ה-``:::`` — ושתי שורות הגדר עצמן אינן מוצגות. ``אחרי`` כבר מחוץ
  // לגדר ובתוך האלרט, כשורת טקסט רגילה.
  eq(body.querySelectorAll('.sticky-md-pre').length, 1, 'שורת תוכן אחת בגדר');
  eq(body.querySelector('.sticky-md-pre').textContent, ':::', 'וה-::: נשאר קוד ליטרלי ולא סגר את האלרט');
  eq(body.textContent.includes('אחרי'), true, 'ומה שאחרי הגדר עדיין בתוך האלרט');
});

check('אלרט: פתיחה בתוך גדר אינה פותחת אלרט', () => {
  const { view } = renderMd(mdMgr, '```\n::: note\n```');
  eq(alerts(view).length, 0, 'אין אלרט');
  eq(view.querySelectorAll('.sticky-md-pre').length, 1, 'שורת תוכן אחת');
  eq(view.querySelector('.sticky-md-pre').textContent, '::: note', 'והיא ליטרלית');
});

check('אלרט לבדו פותח את התצוגה', () => {
  // בלי זיהוי אלרט ב-``_hasRenderableMarkdown``, פתק שכולו ``::: note``
  // לא היה עובר את השער והתצוגה כלל לא הייתה נפתחת — כשל שקט, בדיוק
  // כמו שקרה פעם עם טבלה.
  eq(mdMgr._hasRenderableMarkdown('::: note\nגוף\n:::'.split('\n')), true);
  eq(mdMgr._hasRenderableMarkdown('::: foo\nגוף\n:::'.split('\n')), false, 'וסוג לא מוכר אינו פותח');
});

check('אלרט: מארקדאון כבוי מציג טקסט גולמי', () => {
  const off = new StickyNotesManager({ board: 'b-alert-off', markdown: false });
  const parts = makeNote('::: note\n- [ ] משימה\n:::');
  off._syncTaskView(parts.el);
  eq(alerts(parts.view).length, 0, 'אין אלרט');
  eq(parts.view.textContent.includes('::: note'), true, 'המרקר מוצג כפי שהוקלד');
  // צ'קבוקסים עובדים תמיד, בלי תלות בהגדרת המארקדאון
  eq(parts.view.querySelectorAll('.sticky-task-box').length, 1, 'והצ׳קבוקס עדיין אינטראקטיבי');
});

check('אלרט: בעמודה 0 סוגר רשימה, ומוזח לתוך פריט נשאר בתוכו', () => {
  // האלרט הוא בלוק ככל בלוק אחר, ולכן הוא עובר דרך ``_closeListsAbove``
  // עם ההזחה של עצמו — אותו כלל אחיד שכבר חל על כותרת, ציטוט וטבלה.
  //
  // **הפריט המוזח שאחרי האלרט הוא מה שמוכיח את זה, ולא הפריט שבעמודה 0.**
  // פריט בעמודה 0 סוגר את הרשימה בעצמו לפי הכלל האחיד, ולכן הוא היה יוצא
  // בעומק 0 גם אם שורת האלרט לא הייתה נוגעת במחסנית — בדיקה שעוברת בלי
  // הקוד שהיא אמורה לכסות. נתפס במוטציה.
  const closes = renderMd(mdMgr, '- פריט\n::: note\n  - בן\n:::');
  const inner = closes.view.querySelector('.admonition-content')
    .querySelectorAll('.sticky-task-line');
  eq(inner.length, 1, 'שורה אחת בתוך האלרט');
  eq(inner[0].classList.contains('is-depth-1'), false,
     'האלרט בעמודה 0 סגר את הפריט שמעליו, ולכן הפריט שבתוכו מתחיל מרמה 0');
  const stays = renderMd(mdMgr, '- פריט\n  ::: note\n  א\n  :::\n  - בן');
  const rows = stays.view.querySelectorAll('.sticky-task-line');
  const last = rows[rows.length - 1];
  // ``textContent`` של שורת רשימה כולל את התבליט, ולכן ``includes``
  // ולא שוויון — אותה סיבה שבגללה שאר בדיקות הקינון משתמשות ב-``depths``.
  eq(last.textContent.includes('בן'), true, 'השורה האחרונה');
  eq(last.classList.contains('is-depth-1'), true, 'ונשארה בתוך הפריט');
});

check('אלרט: רשימה שנפתחה בפנים אינה דולפת החוצה', () => {
  // **הבאג שהריוויו תפס, ושכל 176 הבדיקות שלפניו לא ראו.** ``- ב`` נפתח
  // בתוך האלרט, ו-``- ג`` שאחריו מוזח מספיק כדי "להגיע" לעמודת התוכן
  // שלו — ולכן בלי סגירת המחסנית בגבול הוא יצא בעומק 1, כבן של פריט
  // שכבר אינו קיים. נמדד מול ``markdown-it``: שם התשובה היא 0.
  const { view } = renderMd(mdMgr, '::: note\n- א\n  - ב\n:::\n  - ג');
  const rows = view.querySelectorAll('.sticky-task-line');
  const last = rows[rows.length - 1];
  eq(last.textContent.includes('ג'), true, 'זו אכן השורה האחרונה');
  eq(last.classList.contains('is-depth-1'), false, 'ולא ירשה את העומק מתוך האלרט');
});

check('אלרט: הדליפה נחסמת גם בשורת צ׳קבוקס', () => {
  // אותו שורש, ומסלול תצוגה אחר: המחלקה יושבת על ``.sticky-task-line``,
  // המשותף לשורת רשימה ולשורת משימה. בלי בדיקה נפרדת, ענף שיטפל רק
  // באחת מהן היה עובר.
  const { view } = renderMd(mdMgr, '::: todo\n- [ ] א\n  - [ ] ב\n:::\n  - [ ] ג');
  const rows = view.querySelectorAll('.sticky-task-line');
  const last = rows[rows.length - 1];
  eq(last.classList.contains('sticky-task'), true, 'השורה האחרונה היא משימה');
  eq(last.classList.contains('is-depth-1'), false, 'ובעומק 0');
});

check('אלרט: הסגירה סוגרת לפי ההזחה של עצמה, ומשמרת רשימה חיצונית', () => {
  // **הצד השני של אותו כלל, והוא מה שמבדיל אותו מ"אפס את המחסנית".**
  // האלרט מוזח לתוך ``- חיצוני``, ולכן שורת הסגירה המוזחת סוגרת את מה
  // שנפתח בפנים אבל **אינה** נוגעת בפריט שמעליה — ו-``- אחרי`` נשאר בנו.
  const { view } = renderMd(mdMgr, '- חיצוני\n  ::: note\n  - פנימי\n  :::\n  - אחרי');
  const rows = view.querySelectorAll('.sticky-task-line');
  const last = rows[rows.length - 1];
  eq(last.textContent.includes('אחרי'), true, 'זו השורה האחרונה');
  eq(last.classList.contains('is-depth-1'), true, 'והיא עדיין בתוך הפריט החיצוני');
});

check('אלרט: סגירה מוזחת החוצה סוגרת גם את הפריט שהאלרט ישב בו', () => {
  // ההזחה של שורת הסגירה היא הקובעת, ולא עומק שנשמר בשורת הפתיחה.
  // זה בדיוק המקרה שבו שמירה-ושחזור נותנת תשובה אחרת — ושגויה: נמדד
  // מול ``markdown-it``, ושם ``- אחרי`` יוצא בעומק 0.
  const { view } = renderMd(mdMgr, '- חיצוני\n  ::: note\n  - פנימי\n:::\n  - אחרי');
  const rows = view.querySelectorAll('.sticky-task-line');
  const last = rows[rows.length - 1];
  eq(last.textContent.includes('אחרי'), true, 'זו השורה האחרונה');
  eq(last.classList.contains('is-depth-1'), false, 'והרשימה החיצונית נסגרה איתה');
});

check('אלרט: ה-CSS מכייל לפתק ואינו מגדיר פלטה שנייה', () => {
  // **שומר טקסטואלי.** הצבעים מגיעים מ-``markdown-enhanced.css`` שנטען
  // ב-``base.html``, ולכן אלרט בפתק נראה בדיוק כמו אלרט בתצוגת המסמך —
  // אותו קוד, לא העתק. ההגדרה של ``--admonition``/``border-color`` בקובץ
  // הפתקים הייתה פלטה שנייה שנסחפת מהראשונה.
  const css = fs.readFileSync(
    path.join(__dirname, '..', 'webapp', 'static', 'css', 'sticky-md-render.css'), 'utf8');
  eq(/\.sticky-note \.admonition\s*\{/.test(css), true, 'יש כלל כיול לפתק');
  // ``markdown-enhanced.css`` מותח את האלרט אל מחוץ לשוליים במסכים צרים
  // (``margin: 0.75rem -0.5rem``). בעמוד זה נכון; בפתק זה מוציא אותו אל
  // מחוץ לגבול. הביטול חייב להיות בכלל שגובר בספציפיות, בלי ``!important``.
  //
  // **שתי תכונות לוגיות ולא קיצור, וזו לא קוסמטיקה.** מדידה בכרומיום
  // הראתה שקיצור ``margin: .35em 0`` הופך את ``margin-inline`` לשורה
  // מתה — כלומר לשורה שאף מוטציה אינה יכולה להפיל. בפיצול היא נושאת
  // משקל: בלעדיה הצדדים נופלים ל-``-8px`` והאלרט חוצה את גבול הפתק.
  // **ההערות מוסרות לפני הבדיקה.** בלי זה השומר קורא את הפרוזה שבתוך
  // הכלל — שמזכירה את שמות התכונות כדי להסביר אותן — ועובר גם כשההצהרה
  // עצמה נמחקה. נתפס במוטציה: הסרת ``margin-inline: 0`` לא הפילה כלום,
  // כי המילים ``margin-inline: 0`` הופיעו בהערה שמעליה.
  const decls = css.replace(/\/\*[\s\S]*?\*\//g, '');
  const calib = decls.slice(decls.indexOf('.sticky-note .admonition {'));
  const body = calib.slice(0, calib.indexOf('}'));
  eq(/margin-inline\s*:\s*0/.test(body), true, 'כלל המובייל מבוטל בציר האופקי');
  eq(/margin-block\s*:/.test(body), true, 'והציר האנכי נקבע בנפרד');
  eq(/^\s*margin\s*:/m.test(body), false, 'בלי קיצור margin — הוא היה מייתר את margin-inline');
  // אין הגדרות צבע משלנו לסוגים — אלה חיים במקום אחד בלבד
  eq(/\.admonition-(note|tip|danger|warning|success)\s*\{/.test(decls), false, 'אין פלטת סוגים שנייה');
});

// ---------- ``::: details`` — הבלוק המתקפל ----------
//
// גם כאן התחביר אינו שלנו, ו**כל הציפיות למטה נמדדו מול
// ``markdown-it-container@4.0.0``** עם אותה רישום מכולות שתצוגת המסמך
// מריצה — לא נזכרו. ההבדל היחיד מסוגי המכולה האחרים הוא האלמנט: ``details``
// ו-``summary`` נייטיביים במקום ``div`` עם מחלקה.

/** הבלוקים המתקפלים בתצוגה, לפי סדר הופעה. */
function detailsBoxes(view){
  return view.querySelectorAll('details.sticky-md-details');
}
/** ה-``summary`` של בלוק מתקפל. */
function summaryOf(box){
  return box.querySelector('summary.sticky-md-details-summary');
}

check('details: ``::: details`` בונה <details>/<summary> נייטיביים', () => {
  const { view } = renderMd(mdMgr, '::: details\nגוף\n:::');
  const boxes = detailsBoxes(view);
  eq(boxes.length, 1, 'בלוק מתקפל אחד');
  // **האלמנט הוא כל העניין.** ``div`` עם JS שמראה ומסתיר היה מכונת מצב
  // שנייה לצד הקיפול של הפתק עצמו, ובלי מקלדת, נגישות והדפסה.
  eq(String(boxes[0].tagName).toLowerCase(), 'details', 'אלמנט details ולא div');
  const summary = summaryOf(boxes[0]);
  eq(!!summary, true, 'יש summary');
  eq(String(summary.tagName).toLowerCase(), 'summary', 'והוא summary אמיתי');
  eq(boxes[0].open, undefined, 'ומתחיל סגור, כמו בתצוגת המסמך');
  // אינו אלרט: אין מחלקת ``admonition``, ולכן גם אין אייקון ואין צבע סוג.
  eq(alerts(view).length, 0, 'אינו נספר כאלרט');
  eq(!!view.querySelector('.sticky-md-alert-icon'), false, 'ואין לו אייקון');
});

check('details: תווית ברירת המחדל מגיעה מהמקור המשותף', () => {
  // **לא מחרוזת חדשה.** אותה תווית שתצוגת המסמך והתצוגה החיה כבר
  // משתמשות בה, ומאותו קובץ — ``admonition-icons.js``. הבדיקה קוראת את
  // הגלובל ולא מקלידה את הטקסט, אחרת היא הייתה עותק רביעי.
  const shared = sandbox.window.DETAILS_DEFAULT_TITLE;
  eq(typeof shared === 'string' && shared.length > 0, true, 'הקבוע המשותף קיים');
  const { view } = renderMd(mdMgr, '::: details\nגוף\n:::');
  eq(summaryOf(detailsBoxes(view)[0]).textContent, shared, 'והוא מה שמוצג');
  const custom = renderMd(mdMgr, '::: details מה יש בפנים\nגוף\n:::');
  eq(summaryOf(detailsBoxes(custom.view)[0]).textContent, 'מה יש בפנים', 'כותרת מותאמת גוברת');
});

check('details: אינו אלרט ולכן אינו במפת הסוגים', () => {
  // **ההפרדה הזו היא מה ששומר על שתי הבדיקות שמעל.** ``ADMONITION_TITLES``
  // היא ההגדרה של "מהו סוג אלרט", ורשימת הסוגים בעמוד המשתמש נגזרת ממנה.
  // הכנסת ``details`` לשם הייתה נותנת לו אייקון (או משאירה אותו בלי, ומפילה
  // את בדיקת ההצלבה מול ``ADMONITION_ICONS``) ומוסיפה אותו לרשימה שהמשתמש
  // קורא כרשימת הכרטיסיות הצבעוניות.
  eq(Object.prototype.hasOwnProperty.call(sandbox.window.ADMONITION_TITLES, 'details'), false);
  eq(Object.prototype.hasOwnProperty.call(sandbox.window.ADMONITION_ICONS, 'details'), false);
});

check('details: לבדו פותח את התצוגה, וסוג לא מוכר לא', () => {
  eq(mdMgr._hasRenderableMarkdown('::: details\nגוף\n:::'.split('\n')), true);
  // גבול המילה — אותו כלל בדיוק שכבר חל על ``::: note2``. נמדד מול התוסף:
  // שניהם מרונדרים שם כפסקה.
  eq(mdMgr._hasRenderableMarkdown('::: detailsX\nגוף\n:::'.split('\n')), false, 'detailsX אינו מכולה');
  eq(mdMgr._hasRenderableMarkdown('::: details2\nגוף\n:::'.split('\n')), false, 'details2 אינו מכולה');
});

check('details: ההיסטים נכונים לפני, בתוך ואחרי — גם סגור וגם פתוח', () => {
  // **הבדיקה שמסוגלת ליפול אם ההיסט יוסר יחד עם מאזין העריכה.** הקליק על
  // ה-``summary`` מקפל ואינו נכנס לעריכה, ולכן קל לחשוב שההיסט מיותר שם.
  // הוא אינו: בלעדיו כל שורה שאחרי הבלוק מוסטת באורך שורה שלמה.
  const content = 'לפני\n::: details כותרת\nבפנים\n:::\nאחרי';
  const run = (openIt) => {
    const parts = renderMd(mdMgr, content);
    if (openIt) {
      detailsBoxes(parts.view)[0].open = true;
      mdMgr._syncTaskView(parts.el);   // רינדור מחדש עם הבלוק פתוח
    }
    const box = detailsBoxes(parts.view)[0];
    eq(!!box, true, 'הבלוק קיים');
    if (openIt) eq(box.open, true, 'ונשאר פתוח');
    const at = (node) => Number(node.dataset.charOffset);
    const rows = parts.view.querySelectorAll('.sticky-task-line');
    const before = rows.find((r) => r.textContent === 'לפני');
    const inside = box.querySelector('.details-content').querySelectorAll('.sticky-task-line')[0];
    const after = rows.find((r) => r.textContent === 'אחרי');
    eq(at(before), 0, 'לפני');
    eq(at(summaryOf(box)), content.indexOf('::: details'), 'שורת הפתיחה');
    eq(inside.textContent, 'בפנים', 'השורה שבפנים');
    eq(at(inside), content.indexOf('בפנים'), 'ההיסט שלה');
    // שורת הסגירה נצרכת בלי אלמנט, וההיסט מקודם עליה — בלי זה ``אחרי``
    // היה מצביע ארבעה תווים אחורה.
    eq(at(after), content.indexOf('אחרי'), 'ואחרי הבלוק');
    mdMgr._enterEditFromView(parts.el, { target: after });
    eq(parts.ta.selectionStart, content.indexOf('אחרי'), 'והלחיצה נוחתת שם');
  };
  run(false);
  run(true);
});

check('details: אינדקס המשימות אינו זז בגלל הבלוק', () => {
  const { view } = renderMd(mdMgr, '- [ ] לפני\n::: details כותרת\n- [ ] בתוך\n:::\n- [x] אחרי');
  const boxes = view.querySelectorAll('.sticky-task-box');
  eq(boxes.length, 3, 'שלוש תיבות');
  eq(boxes.map((b) => b.dataset.taskIndex).join(','), '0,1,2', 'סידור רציף');
  eq(boxes[2].checked, true, 'והמצב נקרא נכון');
});

check('details: לחיצה על ה-summary מקפלת בלבד ואינה נכנסת לעריכה', () => {
  // **ההכרעה.** האנלוגיה היא אייקון ההעתקה בבלוק קוד — עם ההבדל שכאן
  // מוותרים על השורה כולה ולא על אזור קטן בתוכה.
  const { el, ta, view } = renderMd(mdMgr, '::: details כותרת\nבפנים\n:::');
  ta.selectionStart = -1;
  FakeEl.focused = null;
  const summary = summaryOf(detailsBoxes(view)[0]);
  eq(mdMgr._enterEditFromView(el, { target: summary }), false, 'לא נכנס לעריכה');
  eq(FakeEl.focused, null, 'וה-textarea לא קיבל focus');
  // ומה שבפנים כן מוביל לעריכה, אחרת הבלוק היה קריאה-בלבד.
  const inside = detailsBoxes(view)[0].querySelector('.details-content')
    .querySelectorAll('.sticky-task-line')[0];
  eq(mdMgr._enterEditFromView(el, { target: inside }), true, 'שורה בפנים כן');
});

check('details: Enter ו-Space על ה-summary אינם מבטלים את הקיפול הנייטיבי', () => {
  // ``preventDefault`` על ``<summary>`` **מבטל את הקיפול עצמו** — כלומר
  // משתמש מקלדת נשאר בלי שום דרך לפתוח את הבלוק. בשונה מהקישור, שם רק
  // Enter פטור ו-Space עדיין נבלם כדי לא לגלול.
  const { el, view } = renderMd(mdMgr, '::: details כותרת\nבפנים\n:::');
  const summary = summaryOf(detailsBoxes(view)[0]);
  ['Enter', ' '].forEach((key) => {
    FakeEl.focused = null;
    const ev = keyEvent(key, summary);
    mdMgr._viewKeydown(el, ev);
    eq(ev._prevented, false, key + ': לא בוטל — הדפדפן מקפל');
    eq(FakeEl.focused, null, key + ': וגם לא נכנס לעריכה');
  });
});

check('details: מצב הפתיחה שורד רינדור מחדש', () => {
  // **בלי זה סימון צ׳קבוקס שבתוך הבלוק היה סוגר אותו תחת האצבע.**
  // ``_applyServerContent`` קורא ל-``_syncTaskView`` אחרי כל toggle,
  // והתצוגה נבנית מאפס.
  const { el, view } = renderMd(mdMgr, 'לפני\n::: details כותרת\n- [ ] משימה\n:::');
  detailsBoxes(view)[0].open = true;
  mdMgr._syncTaskView(el);
  eq(detailsBoxes(view)[0].open, true, 'נשאר פתוח');
  // ובלוק שלא נפתח נשאר סגור — אחרת השחזור היה פותח הכול.
  const other = renderMd(mdMgr, '::: details כותרת\nגוף\n:::');
  mdMgr._syncTaskView(other.el);
  eq(detailsBoxes(other.view)[0].open, undefined, 'ובלוק שלא נפתח נשאר סגור');
});

// ---------- מצב הפתיחה סביב מעבר לעריכה ----------
//
// **הפתקים כאן רשומים במנהל**, ולא נבנים ב-``makeNote`` בלבד, כי הזיכרון
// חי על רשומת הפתק — אותו מקום שבו כבר חי מצב הביטול. פתק שאינו רשום
// עובד בתוך קריאה אחת אבל אינו זוכר בין קריאות, וזו בדיוק היכולת שנבדקת
// כאן. ``_renderNote`` רושם את הפתק לפני הסנכרון הראשון, ולכן זו גם
// הצורה שרצה בפרודקשן.

function renderRegistered(mgr, id, content){
  const parts = registerNote(mgr, id, content);
  mgr._syncTaskView(parts.el);
  return parts;
}
/** מצב הפתיחה של כל הבלוקים, לפי סדר הופעה. */
function openFlags(view){
  return detailsBoxes(view).map((box) => !!box.open).join(',');
}

check('details: מצב הפתיחה שורד מעבר לעריכה וחזרה', () => {
  // **הבאג שהריוויו תפס.** הלכידה ישבה **מתחת** ליציאה המוקדמת, והיציאה
  // הזו מוחקת את התצוגה בעצמה — כלומר כניסה לעריכה מחקה את המצב לפני
  // שמישהו קרא אותו, וכל בלוק חזר סגור אחרי כל עריכה.
  const parts = renderRegistered(mdMgr, 'det-edit-1', 'לפני\n::: details בלוק\nבפנים\n:::');
  detailsBoxes(parts.view)[0].open = true;
  mdMgr._syncTaskView(parts.el, { editing: true });   // מוחק את התצוגה
  mdMgr._syncTaskView(parts.el);                      // ובונה אותה מחדש
  eq(openFlags(parts.view), 'true', 'הבלוק חזר פתוח');
});

check('details: המצב שורד גם כשהעריכה הזיזה את הטקסט', () => {
  // **זו הבדיקה שמכריעה את בחירת המפתח, והיא נמדדה בכרומיום לפני שנכתבה.**
  // ההיסט של שורת הפתיחה הוא הזהות שהמנוע כבר מתחזק, והוא מדויק כל עוד
  // הטקסט לא זז — אבל עריכה **כן** מזיזה אותו. תו אחד בתחילת הפתק מזיז
  // את כל ההיסטים באחד, המטמון מחטיא, ומסלול העריכה — שהוא כל הסיבה
  // למטמון — נשאר לא מכוסה. הסידור שורד את זה.
  const parts = renderRegistered(mdMgr, 'det-edit-2', 'לפני\n::: details בלוק\nבפנים\n:::');
  detailsBoxes(parts.view)[0].open = true;
  mdMgr._syncTaskView(parts.el, { editing: true });
  parts.ta.value = 'X' + parts.ta.value;              // כל ההיסטים זזים באחד
  mdMgr._syncTaskView(parts.el);
  eq(openFlags(parts.view), 'true', 'הזהות היא הסידור ולא ההיסט');
});

check('details: רק הבלוק שנפתח נפתח, גם אחרי שהטקסט זז', () => {
  const parts = renderRegistered(mdMgr, 'det-edit-3',
    'לפני\n::: details ראשון\nא\n:::\n::: details שני\nב\n:::');
  const boxes = detailsBoxes(parts.view);
  eq(boxes.length, 2, 'שני בלוקים');
  boxes[1].open = true;
  mdMgr._syncTaskView(parts.el, { editing: true });
  parts.ta.value = 'X' + parts.ta.value;
  mdMgr._syncTaskView(parts.el);
  eq(openFlags(parts.view), 'false,true', 'השני, ורק הוא');
});

check('details: הסידור נשמר גם בקינון', () => {
  // ``querySelectorAll`` מחזיר סדר מסמך, והבנייה מוסיפה בלוק מקונן לתוך
  // גוף ההורה שכבר נוסף — ולכן שני הצדדים סופרים באותו סדר. בלי זה
  // הבלוק הפנימי היה מקבל מספר אחד בלכידה ומספר אחר בבנייה.
  const parts = renderRegistered(mdMgr, 'det-edit-5',
    'לפני\n:::: details חיצוני\n::: details פנימי\nב\n:::\n::::');
  const boxes = detailsBoxes(parts.view);
  eq(boxes.length, 2, 'חיצוני ואז פנימי');
  eq(summaryOf(boxes[0]).textContent, 'חיצוני', 'וזה אכן הסדר');
  boxes[1].open = true;
  mdMgr._syncTaskView(parts.el, { editing: true });
  parts.ta.value = 'X' + parts.ta.value;
  mdMgr._syncTaskView(parts.el);
  eq(openFlags(parts.view), 'false,true', 'רק הפנימי');
});

check('details: פתק שאיבד את כל המבנה מנקה את הזיכרון', () => {
  // **מצב רפאים שנתפס במדידה, לא בקריאה.** היציאה המוקדמת משרתת שני
  // מצבים שנראים זהים: "המשתמש עורך עכשיו" — ושם הזיכרון הוא כל העניין —
  // ו"לפתק אין מבנה בכלל", שבו אין בלוקים ולכן אין מה לזכור. בלי ההבחנה,
  // בלוק חדש לגמרי נולד פתוח כי ירש את המספר של בלוק שנמחק.
  const parts = renderRegistered(mdMgr, 'det-edit-4', '::: details ישן\nגוף\n:::');
  detailsBoxes(parts.view)[0].open = true;
  parts.ta.value = 'רק טקסט, בלי מבנה';
  mdMgr._syncTaskView(parts.el);                      // יציאה מוקדמת, לא עריכה
  eq(detailsBoxes(parts.view).length, 0, 'אין בלוקים');
  parts.ta.value = '::: details חדש\nגוף\n:::';
  mdMgr._syncTaskView(parts.el);
  eq(openFlags(parts.view), 'false', 'הבלוק החדש נולד סגור');
});

check('details: המצב אינו זולג בין פתקים', () => {
  // הזיכרון חי על רשומת הפתק, ולכן פתק שני על אותו מנהל אינו יורש אותו.
  const a = renderRegistered(mdMgr, 'det-edit-6a', '::: details א\nגוף\n:::');
  detailsBoxes(a.view)[0].open = true;
  mdMgr._syncTaskView(a.el, { editing: true });
  mdMgr._syncTaskView(a.el);
  const bNote = renderRegistered(mdMgr, 'det-edit-6b', '::: details ב\nגוף\n:::');
  eq(openFlags(a.view), 'true', 'הראשון פתוח');
  eq(openFlags(bNote.view), 'false', 'והשני סגור');
});

check('details: מארקדאון כבוי מציג טקסט גולמי', () => {
  const off = new StickyNotesManager({ board: 'b-details-off', markdown: false });
  const parts = makeNote('::: details כותרת\n- [ ] משימה\n:::');
  off._syncTaskView(parts.el);
  eq(detailsBoxes(parts.view).length, 0, 'אין בלוק מתקפל');
  eq(parts.view.textContent.includes('::: details כותרת'), true, 'המרקר מוצג כפי שהוקלד');
  eq(parts.view.querySelectorAll('.sticky-task-box').length, 1, 'והצ׳קבוקס עדיין אינטראקטיבי');
});

// ---------- קינון: ``details`` והאלרט באותה מחסנית ----------
//
// ``_closeContainersAt`` אינה יודעת דבר על הסוג, והציפיות כאן נמדדו מול
// ``markdown-it-container`` על ארבעת הצירופים.

check('קינון: details בתוך אלרט', () => {
  const { view } = renderMd(mdMgr, ':::: note\n::: details כותרת\nפנים\n:::\nאחרי\n::::');
  const alertBody = view.querySelector('.admonition-content');
  eq(!!alertBody, true, 'יש אלרט');
  eq(detailsBoxes(alertBody).length, 1, 'והבלוק המתקפל בתוכו');
  const rows = alertBody.querySelectorAll('.sticky-task-line');
  const after = rows.find((r) => r.textContent === 'אחרי');
  eq(!!after, true, '``אחרי`` נשאר בתוך האלרט');
  eq(!!detailsBoxes(view)[0].querySelector('.details-content')
      .querySelectorAll('.sticky-task-line').find((r) => r.textContent === 'אחרי'), false,
     'ולא נשאר בתוך הבלוק המתקפל');
});

check('קינון: אלרט בתוך details', () => {
  const { view } = renderMd(mdMgr, ':::: details חיצוני\n::: note\nפנים\n:::\nאחרי\n::::');
  const boxes = detailsBoxes(view);
  eq(boxes.length, 1, 'בלוק מתקפל אחד');
  const body = boxes[0].querySelector('.details-content');
  eq(alerts(body).length, 1, 'והאלרט בתוכו');
  eq(!!body.querySelectorAll('.sticky-task-line').find((r) => r.textContent === 'אחרי'), true,
     '``אחרי`` נשאר בתוך הבלוק המתקפל');
});

check('קינון: שורת סגירה סוגרת את החיצוני ביותר, גם כששני הסוגים מעורבים', () => {
  // **הכלל שהכי קל לטעות בו.** האינטואיציה אומרת "סוגר את הפנימי"; נמדד
  // מול התוסף — ``:::`` סוגר גם את ``note`` וגם את ``details`` שבתוכו,
  // ו-``אחרי`` יוצא מחוץ לשניהם.
  const { view } = renderMd(mdMgr, '::: note\n::: details\nפנים\n:::\nאחרי');
  const after = view.querySelectorAll('.sticky-task-line').find((r) => r.textContent === 'אחרי');
  eq(!!after, true, 'השורה קיימת');
  eq(after.closest('.admonition-content'), null, 'ואינה בתוך האלרט');
  eq(after.closest('.details-content'), null, 'ואינה בתוך הבלוק המתקפל');
});

check('קינון: שני בלוקים מתקפלים, סגירה אחת ארוכה סוגרת את שניהם', () => {
  const { view } = renderMd(mdMgr, ':::: details א\n::: details ב\nפנים\n::::\nאחרי');
  eq(detailsBoxes(view).length, 2, 'שני בלוקים');
  const after = view.querySelectorAll('.sticky-task-line').find((r) => r.textContent === 'אחרי');
  eq(after.closest('.details-content'), null, '``אחרי`` מחוץ לשניהם');
});

check('details: רשימה שנפתחה בפנים אינה דולפת החוצה', () => {
  // אותו גבול בדיוק שכבר נבדק לאלרט — וכאן הוא מוודא שהסוג החדש עובר
  // באותו מסלול ולא בענף משלו.
  const { view } = renderMd(mdMgr, '::: details כותרת\n- א\n  - ב\n:::\n  - ג');
  const rows = view.querySelectorAll('.sticky-task-line');
  const last = rows[rows.length - 1];
  eq(last.textContent.includes('ג'), true, 'זו אכן השורה האחרונה');
  eq(last.classList.contains('is-depth-1'), false, 'ולא ירשה את העומק מתוך הבלוק');
});

check('details: ``:::`` בתוך גדר קוד נשאר ליטרלי', () => {
  const { view } = renderMd(mdMgr, '::: details כותרת\n```\n:::\n```\nאחרי\n:::');
  const boxes = detailsBoxes(view);
  eq(boxes.length, 1, 'בלוק אחד');
  const body = boxes[0].querySelector('.details-content');
  eq(body.querySelectorAll('.sticky-md-pre').length, 1, 'שורת תוכן אחת בגדר');
  eq(body.querySelector('.sticky-md-pre').textContent, ':::', 'וה-::: נשאר קוד ליטרלי');
  eq(body.textContent.includes('אחרי'), true, 'ומה שאחרי הגדר עדיין בתוך הבלוק');
});

check('details: ה-CSS מכייל את המידות לפתק', () => {
  // **אותה מלכודת בדיוק של האלרט, ואותו כלל מובייל תופס את שתי המחלקות
  // יחד:** ``.markdown-details, .admonition { margin: 0.75rem -0.5rem; }``.
  // הפיצול ל-``margin-block``/``margin-inline`` הוא מה שהופך את הביטול
  // לשורה שאפשר להפיל — נמדד בכרומיום, פתק ברוחב 260 באזור תצוגה 390.
  const css = fs.readFileSync(
    path.join(__dirname, '..', 'webapp', 'static', 'css', 'sticky-md-render.css'), 'utf8');
  const decls = css.replace(/\/\*[\s\S]*?\*\//g, '');   // בלי הערות — הן מזכירות את שמות התכונות
  eq(/\.sticky-note \.markdown-details\s*\{/.test(decls), true, 'יש כלל כיול לפתק');
  const calib = decls.slice(decls.indexOf('.sticky-note .markdown-details {'));
  const body = calib.slice(0, calib.indexOf('}'));
  eq(/margin-inline\s*:\s*0/.test(body), true, 'כלל המובייל מבוטל בציר האופקי');
  eq(/margin-block\s*:/.test(body), true, 'והציר האנכי נקבע בנפרד');
  eq(/^\s*margin\s*:/m.test(body), false, 'בלי קיצור margin — הוא היה מייתר את margin-inline');
  // **ואין כאן שומר על שבירת כותרת ארוכה, בכוונה.** ההיקש מהאלרט אמר
  // להצהיר ``overflow-wrap`` על ה-``summary``; מדידה בכרומיום הראתה
  // שההצהרה חסרת השפעה, כי ``.sticky-note-tasks`` כבר מצהיר אותה
  // וההצהרה יורשת — 140 תווים רצופים יצאו באותו גובה בדיוק עם השורה
  // ובלעדיה. שומר על שורה מתה שומר על כלום, ולכן השורה ירדה ואיתה
  // הטענה. הנימוק המלא בהערה שב-CSS.
  const sumCalib = decls.slice(decls.indexOf('.sticky-note .markdown-summary {'));
  const sumBody = sumCalib.slice(0, sumCalib.indexOf('}'));
  eq(/overflow-wrap|min-width/.test(sumBody), false, 'בלי הצהרות שהמדידה הראתה שאין להן השפעה');
});

check('details: הפתק מספק ערך לכל טוקן שהרכיב המשותף קורא', () => {
  // **הבדיקה הזו החליפה בדיקה שאכפה את ההפך.** הגרסה הקודמת דרשה
  // ש-``--details-bg``/``--details-border`` **לא** יופיעו ב-``sticky-notes.css``,
  // בנימוק "הצבעים חיים ב-markdown-enhanced.css בלבד". הנימוק נכון לתצוגת
  // המסמך ושגוי לפתק: הפתק הוא נייר בהיר קשיח שאינו עוקב אחרי הערכה, ולכן
  // רכיב שמוצג בתוכו וקורא טוקן ערכה מקבל ערך שנבחר לרקע אחר לגמרי —
  // בערכה כהה, קופסה שחורה על צהוב. הבדיקה הישנה הפכה את הטעות לאכיפה.
  //
  // **הצורה החדשה נגזרת מהרכיב ולא מרשימה מוקלדת.** היא סורקת את הכללים
  // ב-``markdown-enhanced.css`` ומחלצת מהם את הטוקנים בפועל, ולכן טוקן
  // שביעי שיתווסף שם — ע"י מי שאינו חושב על הפתקים בכלל — מפיל אותה
  // ומכריח החלטה, במקום להגיע לפרודקשן בשקט.
  const root = path.join(__dirname, '..');
  const strip = (t) => t.replace(/\/\*[\s\S]*?\*\//g, '');
  const shared = strip(fs.readFileSync(
    path.join(root, 'webapp', 'static', 'css', 'markdown-enhanced.css'), 'utf8'));
  // **בקובץ המשותף ולא בקובץ של הפתק:** משטח קשיח חייב לספק ערך לכל טוקן שרכיב בתוכו קורא, וכל
  // משטח שמרנדר Markdown של פתק טוען את הקובץ הזה — גם כזה שאינו טוען את ``sticky-notes.css``.
  const sticky = strip(fs.readFileSync(
    path.join(root, 'webapp', 'static', 'css', 'sticky-md-render.css'), 'utf8'));

  // הכללים של הבלוק המתקפל, לפי הבורר המדויק שלהם. ``::-webkit-details-marker``
  // מוחרג כי הוא ``display`` בלבד ואינו נושא צבע.
  const SELECTORS = [
    '.markdown-details',
    '.markdown-details[open]',
    '.markdown-summary',
    '.markdown-summary:hover',
    '.markdown-summary::before',
    '.markdown-details[open] .markdown-summary::before',
    '.details-content',
  ];
  // טוקנים שאינם צבע ולכן אינם צריכים ערך מהפתק. **רשימה מפורשת ולא
  // היוריסטיקה**, כדי שהוספת טוקן חדש תיפול כברירת מחדל ותדרוש הכרעה.
  const NOT_A_COLOUR = new Set(['--animation-speed']);

  const used = new Set();
  SELECTORS.forEach((sel) => {
    // הבורר המדויק, בתחילת כלל: או בתחילת הקובץ או אחרי ``}``/``{``/שורה.
    const rx = new RegExp('(^|[}\\n])\\s*' + sel.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s*\\{([^}]*)\\}');
    const m = rx.exec(shared);
    eq(!!m, true, 'נמצא הכלל ' + sel + ' ב-markdown-enhanced.css');
    (m[2].match(/var\(\s*(--[a-z0-9-]+)/gi) || [])
      .forEach((hit) => used.add(hit.replace(/^var\(\s*/i, '')));
  });
  // בקרת שפיות: אם החילוץ מחזיר קבוצה ריקה, כל הבדיקה עוברת מהסיבה הלא
  // נכונה. נמדד שהרכיב קורא שישה טוקני צבע ואחד שאינו צבע.
  eq(used.size >= 7, true, 'חולצו הטוקנים בפועל (' + [...used].sort().join(', ') + ')');

  const supplied = new Set(
    (sticky.match(/--[a-z0-9-]+\s*:/gi) || []).map((d) => d.replace(/\s*:$/, '')));
  const missing = [...used].filter((t) => !NOT_A_COLOUR.has(t) && !supplied.has(t));
  eq(missing.join(','), '', 'הפתק מספק ערך לכל טוקן צבע שהרכיב קורא');

  // וההצהרות יושבות על ``.sticky-note`` עצמו — לא על צאצא — אחרת הן אינן
  // נורשות לכל תת-העץ, והבלוק המקונן שבתוך אלרט היה נשאר בצבע ערכה.
  //
  // **בלי מפצל כללים מתוצרת בית.** הגרסה הראשונה פיצלה את הקובץ
  // ב-``/(?=[.#:@][^{]*\{)/`` כדי לתפוס תחילות כללים — וה-``:`` שבמחלקת
  // התווים תפס גם את הנקודתיים של ההצהרה עצמה, כך שכל כלל נחתך בדיוק
  // לפני הערך. הבדיקה נפלה עם קבוצה ריקה, כלומר מהסיבה הלא נכונה.
  // הצורה כאן מחפשת את הבורר המדויק ולוקחת עד ה-``}`` הבא, כמו שאר
  // השומרים בקובץ. היא אינה תופסת ``.sticky-note .markdown-details`` כי
  // שם אחרי השם בא רווח ומחלקה ולא ``{``.
  const onNote = new Set();
  const noteRuleRe = /\.sticky-note\s*\{/g;
  let hit;
  while ((hit = noteRuleRe.exec(sticky)) !== null) {
    const body = sticky.slice(hit.index + hit[0].length);
    (body.slice(0, body.indexOf('}')).match(/--[a-z0-9-]+\s*:/gi) || [])
      .forEach((d) => onNote.add(d.replace(/\s*:$/, '')));
  }
  eq(onNote.size >= 6, true, 'בקרה: נקראו הצהרות מכללי .sticky-note (' + onNote.size + ')');
  const notOnNote = [...used].filter((t) => !NOT_A_COLOUR.has(t) && !onNote.has(t));
  eq(notOnNote.join(','), '', 'וכולן מוצהרות על .sticky-note עצמו');

  // **``--summary-bg`` שטוח ולא גרדיאנט — החלטה עיצובית שנאכפת.** בכל
  // שמונת בלוקי הערכה הוא ``linear-gradient``; בפתק הצר דהייה אופקית
  // נקראת כמריחה ולא כרצועת כותרת. מי שירצה להחזיר אותה עובר דרך כאן.
  const bgDecl = /--summary-bg\s*:\s*([^;]+);/.exec(sticky);
  eq(!!bgDecl, true, 'יש הצהרה ל---summary-bg');
  eq(/gradient/i.test(bgDecl[1]), false, 'הרקע בפתק שטוח, לא גרדיאנט');
});

check('תיעוד: עמוד המשתמש מונה בדיוק את השמות שאינם חוסמים יישור לימין', () => {
  // אותו נימוק כמו בבדיקה שאחרי זו על סוגי האלרט: הרשימה בעמוד המשתמש
  // אינה נגזרת מהקוד בזמן ריצה, ולכן רק כאן היא יכולה להיסחף — שם שנוסף
  // ל-``PLAIN_LANGUAGE_NAMES`` ולא לעמוד, או שם שנשאר בעמוד אחרי שהוסר.
  const doc = fs.readFileSync(
    path.join(__dirname, '..', 'docs', 'user', 'sticky_notes.rst'), 'utf8');
  const line = doc.split('\n').find((l) => l.startsWith('**בלוק בעברית מיושר לימין.**'));
  eq(!!line, true, 'נמצאה פסקת היישור לימין בעמוד המשתמש');
  // **רק הקטע של הרשימה.** באותה פסקה מופיע גם ``python`` כדוגמה לשם
  // שחוסם, וחילוץ מכל השורה היה מכניס אותו לרשימה.
  const m = /שמות שאינם מצהירים על קוד — (.*?) — נחשבים/.exec(line);
  eq(!!m, true, 'נמצא קטע הרשימה בפסקה');
  const listed = (m[1].match(/``([^`]+)``/g) || []).map((x) => x.slice(2, -2));
  eq(listed.slice().sort().join(','),
     Array.from(sandbox.window.RtlCode.plainLanguageNames).sort().join(','),
     'הרשימה בתיעוד זהה לרשימה בקוד');
});

check('תיעוד: עמוד המשתמש מונה בדיוק את הסוגים שקיימים במפה', () => {
  // **הרשימה בעמוד המשתמש היא היחידה שאינה נגזרת מהמפה בזמן ריצה**, כי
  // משתמש צריך לדעת מה זמין בלי לקרוא קוד. לכן היא היחידה שיכולה
  // להסתייף — סוג שנוסף למפה ולא לעמוד, או שם שנכתב שם בטעות. הבדיקה
  // הזו היא מה שהופך את הסיכון הזה לכשל רועש.
  const doc = fs.readFileSync(
    path.join(__dirname, '..', 'docs', 'user', 'sticky_notes.rst'), 'utf8');
  const line = doc.split('\n').find((l) => l.startsWith('הסוגים הזמינים הם'));
  eq(!!line, true, 'נמצאה שורת הסוגים בעמוד המשתמש');
  const listed = (line.match(/``([a-z]+)``/g) || []).map((m) => m.slice(2, -2));
  eq(listed.sort().join(','), Object.keys(sandbox.window.ADMONITION_TITLES).sort().join(','),
     'הרשימה בתיעוד זהה למפה');
  // אותה סיבה בדיוק לתווית של ``::: details``: המשתמש צריך לדעת מה יוצג
  // כשלא כתב כותרת, והמחרוזת בעמוד אינה נגזרת מהקוד בזמן ריצה.
  eq(doc.includes(sandbox.window.DETAILS_DEFAULT_TITLE), true,
     'תווית ברירת המחדל של details מופיעה בעמוד המשתמש כפי שהיא בקוד');
});

/**
 * האם הנכס נטען עם ``?v={{ static_version }}``.
 *
 * **זה לא ניקיון — זה ההבדל בין פיצ'ר שעובד לפיצ'ר שלא.** הבלוק המתקפל
 * קורא את ``window.DETAILS_DEFAULT_TITLE`` מ-``admonition-icons.js``;
 * בלעדיו ``_containerSpec`` מחזיר ``null`` ו-``::: details`` נשאר טקסט
 * רגיל, בלי שגיאה ובלי סימן. שני משטחים טענו את הקובץ **בלי** מחרוזת
 * המטמון, כלומר משתמש עם עותק שמור מלפני הפיצ'ר לא היה רואה אותו כלל.
 */
function cacheBusted(src, asset){
  const tag = new RegExp("filename='" + asset.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
    + "'\\s*\\)\\s*\\}\\}\\?v=\\{\\{\\s*static_version\\s*\\}\\}");
  return tag.test(src);
}

const TEMPLATES_DIR = path.join(__dirname, '..', 'webapp', 'templates');
const INCLUDE_TAG = /\{%-?\s*include\s+(['"])([^'"]+)\1[^%]*?-?%\}/g;

/**
 * תבנית כפי ש-Jinja מריצה אותה: בלי הערות ``{# ... #}``. הערה יכולה להכיל תגית שלא רצה —
 * ``export/export_modal.html`` פותח בדוגמת שימוש ``{# Usage: {% include '...' %} #}`` שמפנה
 * לעצמו, ופתרון שלא מדלג עליה נכנס ללולאה.
 */
function readTemplate(file){
  return fs.readFileSync(file, 'utf8').replace(/\{#[\s\S]*?#\}/g, '');
}

/**
 * העמודים שטוענים את ``live-preview.js``, כל אחד כפי שהוא מגיע לדפדפן: כל ``{% include %}``
 * מוחלף בתוכן הקובץ שנכלל.
 *
 * **למה לא פשוט "כל קובץ שמכיל את התגית".** עמוד העריכה ועמוד ההעלאה מקבלים את התלויות של
 * התצוגה החיה משני partials — ``_live_preview_styles.html`` ו-``_live_preview_scripts.html`` —
 * ותלות יכולה לשבת בכל אחד מהם (האייקונים בראשון, ``live-preview.js`` בשני). בדיקה על קבצים
 * בודדים הייתה בודקת את ה-partial ולא את העמוד, ונופלת על תלות שנמצאת בבן הזוג שלו. לכן קבצים
 * שנכללים מעמוד אחר אינם עמודים בעצמם, ושאר הקבצים נבדקים אחרי פתרון ה-include.
 */
function templateFiles(){
  const walk = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)]);
  return walk(TEMPLATES_DIR).filter((f) => f.endsWith('.html'));
}

/** כל העמודים — תבניות שאינן נכללות מתבנית אחרת — אחרי פתרון ה-``{% include %}``. */
function templatePages(){
  const files = templateFiles();
  const included = new Set();
  files.forEach((f) => {
    for (const m of readTemplate(f).matchAll(INCLUDE_TAG)) {
      included.add(path.join(TEMPLATES_DIR, m[2]));
    }
  });
  const resolve = (src, depth) => {
    if (depth > 5) throw new Error('include מקונן עמוק מדי — מעגל?');
    return src.replace(INCLUDE_TAG, (_tag, _quote, name) =>
      resolve(readTemplate(path.join(TEMPLATES_DIR, name)), depth + 1));
  };
  return files.filter((f) => !included.has(f))
    .map((f) => ({ name: path.relative(TEMPLATES_DIR, f), src: resolve(readTemplate(f), 0) }));
}

function liveLoaders(){
  return templatePages().filter(({ src }) => src.includes("filename='js/live-preview.js'"));
}

/**
 * האם העמוד טוען את הנכס, באחת משתי צורות הכתיבה שבריפו: ``url_for`` או נתיב ``/static/``
 * קשיח (``snippets.html``). ה-``?v=`` של שתיהן נאכף ב-``tests/test_static_cache_busting.py``.
 */
function loadsAsset(src, asset){
  return src.includes("filename='" + asset + "'") || src.includes('/static/' + asset);
}

check('חיווט: כל תבנית שטוענת live-preview.js טוענת גם את מפת האלרטים, ולפניה', () => {
  // **המשטח השני שקורא מהמפה, ואותה מלכודת בדיוק.** ``live-preview.js``
  // קורא את התוויות ואת תווית ברירת המחדל של ``details`` מ-``window``;
  // בעמוד שאינו טוען את הקובץ, ה-``summary`` היה נבנה **ריק** — בלי
  // שגיאה ובלי לוג. עד היום נבדק רק המשטח של הפתקים.
  const loaders = liveLoaders();
  eq(loaders.length >= 4, true, 'נמצאו התבניות שטוענות את התצוגה החיה (' + loaders.length + ')');
  loaders.forEach(({ name, src }) => {
    const icons = src.indexOf("filename='js/admonition-icons.js'");
    const live = src.indexOf("filename='js/live-preview.js'");
    eq(icons !== -1, true, name + ' טוען את מפת האלרטים');
    eq(icons < live, true, name + ' טוען אותה לפני live-preview.js');
    eq(cacheBusted(src, 'js/admonition-icons.js'), true,
       name + ' טוען אותה עם ?v=static_version');
  });
});

check('חיווט: כל תבנית שטוענת live-preview.js מספקת גם את ההדגשה ואת כפתור ההעתקה שהיא בונה', () => {
  // ``highlightBlocks`` ב-``live-preview.js`` מדגיש רק ``if (window.SafeHighlight)``. בעמוד שלא טוען
  // את ``safe-highlight.js`` אין הדגשה — בלי שגיאה. כך היה בעמוד העריכה ובעמוד ההעלאה, עד שהתלויות
  // שלהם עברו ל-partials.
  //
  // **וכפתור ההעתקה תלוי בעמוד.** עמודי ה-Split View (``#livePreviewRoot``) בונים את בלוק הקוד של
  // המסמך דרך ``md-code-blocks.js`` (``enhance`` עם ``documentCodeBlocks``) — בלעדיו הבלוק נשאר בלי
  // מסגרת ובלי כפתור, והתצוגה רק מתריעה בקונסול. דפדפן הריפו וכרטיסי החיפוש בתיעוד שומרים על הכפתור
  // הקטן, שמציב ``<i class="bi bi-clipboard">`` — ובלי האייקונים של Bootstrap הוא ריק.
  //
  // עמוד הקובץ מחזיק את המנוע רק לייצוא המעוצב (``#styledExportEngine``), ועמוד קישור השיתוף המעוצב
  // (``export/styled_document.html`` עם ``#ckShareSource``) מרנדר בו את המסמך. בשניהם ``renderForExport`` בונה את
  // הבלוק של המסמך, כמו ה-Split View — ולכן הם נבדקים כמותם, ולא לפי הכפתור הקטן שאינו מופיע בהם.
  const loaders = liveLoaders();
  eq(loaders.length >= 4, true, 'נמצאו התבניות שטוענות את התצוגה החיה (' + loaders.length + ')');
  loaders.forEach(({ name, src }) => {
    const safe = src.indexOf("filename='js/utils/safe-highlight.js'");
    const live = src.indexOf("filename='js/live-preview.js'");
    eq(safe !== -1, true, name + ' טוען את safe-highlight.js');
    eq(safe < live, true, name + ' טוען אותו לפני live-preview.js');
    eq(cacheBusted(src, 'js/utils/safe-highlight.js'), true,
       name + ' טוען אותו עם ?v=static_version');
    if (src.includes('id="livePreviewRoot"') || src.includes('id="styledExportEngine"') || src.includes('id="ckShareSource"')) {
      const blocks = src.indexOf("filename='js/md-code-blocks.js'");
      eq(blocks !== -1, true, name + ' טוען את md-code-blocks.js');
      eq(blocks < live, true, name + ' טוען אותו לפני live-preview.js');
      eq(cacheBusted(src, 'js/md-code-blocks.js'), true, name + ' טוען אותו עם ?v=static_version');
      // **ובלי תוסף רמות הכותרות, H5/H6 חוזרות להיות כותרות בתצוגה החיה** — ``ensureRenderer`` רק מתריע בקונסול.
      const levels = src.indexOf("filename='js/md-heading-level-plugin.js'");
      eq(levels !== -1, true, name + ' טוען את md-heading-level-plugin.js');
      eq(levels < live, true, name + ' טוען אותו לפני live-preview.js');
      eq(cacheBusted(src, 'js/md-heading-level-plugin.js'), true, name + ' טוען אותו עם ?v=static_version');
    } else {
      eq(/<link\b[^>]*\bhref="[^"]*\/bootstrap-icons(?:\.min)?\.css"/.test(src), true,
         name + ' טוען את האייקונים של Bootstrap');
    }
  });
});

check('חיווט: כל עמוד שטוען safe-highlight.js טוען גם את rtl-code.js', () => {
  // ``SafeHighlight.highlightBlock`` מריץ אחרי ההדגשה את ``RtlCode.isolateHebrewTokens``
  // (הערות ומחרוזות עבריות בתוך שורת קוד), ומדלג עליו כש-``window.RtlCode`` חסר — היעדר
  // יכולת סטטי, כמו בפתקים. בלי הבדיקה הזו עמוד חדש שמדגיש קוד היה מקבל את ההדגשה בלי
  // העטיפה, בלי שגיאה. הסדר בין השניים אינו מחייב: ``RtlCode`` נקרא בזמן ההדגשה, לא בטעינה.
  const pages = templatePages().filter(({ src }) => loadsAsset(src, 'js/utils/safe-highlight.js'));
  // בקרה: עמודים מכל הסוגים — עם התצוגה החיה, תצוגת המסמך, וספריית הסניפטים בכתובת הקשיחה.
  ['md_preview.html', 'snippets.html', 'admin_snippet_view.html', 'edit_file.html'].forEach((name) => {
    eq(pages.some((p) => p.name === name), true, 'נמצא ' + name + ' בין העמודים שטוענים את safe-highlight.js');
  });
  pages.forEach(({ name, src }) => {
    eq(loadsAsset(src, 'js/utils/rtl-code.js'), true, name + ' טוען את rtl-code.js');
  });
});

check('חיווט: כל הדגשה של בלוק עוברת דרך SafeHighlight, ולא ישירות דרך hljs', () => {
  // **המקום היחיד שמריץ את העטיפה הוא ``highlightBlock``.** עמוד שקורא ל-``hljs.highlightElement``
  // או ל-``hljs.highlightAll`` בעצמו מדלג עליה — ובבלוק בלי שפה highlight.js גם מנחש אחת — בלי שגיאה. כך היה
  // ב-``admin_snippet_view.html`` עד שהועבר ל-``SafeHighlight.highlightAllBlocks``.
  const direct = /hljs\.(?:highlightElement|highlightAll)\s*\(/;
  const offenders = templatePages().filter(({ src }) => direct.test(src)).map(({ name }) => name);
  const jsDir = path.join(__dirname, '..', 'webapp', 'static', 'js');
  const walkJs = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walkJs(path.join(d, e.name)) : [path.join(d, e.name)]);
  walkJs(jsDir)
    // ``safe-highlight.js`` הוא המקום שכן קורא; הבאנדל הוא highlight.js עצמו.
    .filter((f) => f.endsWith('.js') && !f.endsWith('.bundle.js') && !f.endsWith(path.join('utils', 'safe-highlight.js')))
    .filter((f) => direct.test(fs.readFileSync(f, 'utf8')))
    .forEach((f) => offenders.push(path.relative(jsDir, f)));
  // ``eq`` משווה ב-``!==``, ולכן הרשימה עוברת כמחרוזת.
  eq(offenders.join(', '), '', 'קוראים ישירים ל-hljs');
});

check('חיווט: בלוק הקוד של תצוגת המסמך נבנה מ-md-code-blocks.js, ולא מעותק בתבנית', () => {
  // **עותק אחד.** הבלוק נבנה פעם ב-``addCopyButtons`` בתוך ``md_preview.html``, והתצוגה החיה בנתה
  // במקומו כפתור משלה — ושני העותקים נסחפו. עותק שיחזור לתבנית היה עובר כל בדיקה אחרת כאן.
  const src = readTemplate(path.join(TEMPLATES_DIR, 'md_preview.html'));
  eq(cacheBusted(src, 'js/md-code-blocks.js'), true, 'md_preview.html טוען את md-code-blocks.js עם ?v=static_version');
  eq(src.includes('window.MdCodeBlocks.enhance('), true, 'md_preview.html קורא ל-MdCodeBlocks.enhance');
  eq(/function\s+addCopyButtons\b/.test(src), false, 'md_preview.html אינו מגדיר addCopyButtons משלו');
});

check('חיווט: תצוגת המסמך מגבילה את רמות הכותרות מאותו תוסף כמו התצוגה החיה', () => {
  // **עותק אחד.** הכלל שהופך H5/H6 לפסקה היה כתוב רק ב-``live-preview.js``, ולכן תצוגת המסמך המשיכה לרנדר אותן.
  // העוגנים המפורשים לא צריכים כאן כלום: הפסקה מסומנת ונשארת יעד (``tests/md-heading-level-plugin.test.js``).
  // ההתנהגות עצמה נבדקת בדפדפן (``test_md_preview_heading_level_browser.py``).
  const src = readTemplate(path.join(TEMPLATES_DIR, 'md_preview.html'));
  eq(cacheBusted(src, 'js/md-heading-level-plugin.js'), true,
     'md_preview.html טוען את md-heading-level-plugin.js עם ?v=static_version');
  eq(src.includes('md.use(window.MdHeadingLevel.plugin, { maxLevel: window.MdHeadingLevel.DOCUMENT_MAX_LEVEL })'), true,
     'md_preview.html מתקין את התוסף עם DOCUMENT_MAX_LEVEL');
  eq(/heading-max-level/.test(src), false, 'md_preview.html אינו מגדיר עותק משלו של הכלל');
  const live = fs.readFileSync(path.join(__dirname, '..', 'webapp', 'static', 'js', 'live-preview.js'), 'utf8');
  eq(/heading-max-level/.test(live), false, 'live-preview.js אינו מגדיר עותק משלו של הכלל');
});

check('חיווט: שורות המקור בשתי התצוגות מאותו תוסף, והגלילה המסונכרנת בכל עמוד עם Split View', () => {
  // **עותק אחד.** התוסף היה כתוב בתוך ``md_preview.html``, והתצוגה החיה החזיקה כלל משלה (``task-source-lines``)
  // שסימן רק פריטי משימה. עכשיו שתיהן טוענות את ``md-source-lines-plugin.js`` (ההתנהגות שלו —
  // ``tests/md-source-lines-plugin.test.js``). עותק שיחזור לאחת מהן היה עובר כל בדיקה אחרת כאן.
  const preview = readTemplate(path.join(TEMPLATES_DIR, 'md_preview.html'));
  eq(cacheBusted(preview, 'js/md-source-lines-plugin.js'), true,
     'md_preview.html טוען את md-source-lines-plugin.js עם ?v=static_version');
  eq(preview.includes('md.use(window.MdSourceLines.plugin)'), true, 'md_preview.html מתקין את התוסף');
  eq(/sourceMapPlugin|BLOCK_OPEN_TYPES/.test(preview), false, 'md_preview.html אינו מחזיק עותק של התוסף');
  const live = fs.readFileSync(path.join(__dirname, '..', 'webapp', 'static', 'js', 'live-preview.js'), 'utf8');
  eq(/task-source-lines/.test(live), false, 'live-preview.js אינו מחזיק כלל משלו לשורות של פריטי משימה');
  // והתצוגה החיה מסמנת גם קונטיינרים ואלרטים (``extraBlockTypes``), ותצוגת המסמך לא — שם "העתק כמארקדאון" והעיגון של
  // הפתקים נבנו על הסימונים הקיימים (ההסבר בראש ``md-source-lines-plugin.js``).
  eq(/md\.use\(window\.MdSourceLines\.plugin, \{\s*extraBlockTypes: \['admonition_open'\]\.concat\(containerTypes\.map\(/.test(live), true,
     'live-preview.js מתקין את התוסף עם הקונטיינרים והאלרטים');
  eq(preview.includes('extraBlockTypes'), false, 'md_preview.html מתקין את התוסף בלי סוגים נוספים');

  // **ובכל עמוד עם Split View — שני הקבצים, לפני live-preview.js.** בלי התוסף לחיצה על צ'קבוקס לא משנה את העורך
  // ואין גלילה מסונכרנת; בלי ``live-preview-scroll-sync.js`` אין גלילה מסונכרנת. ``live-preview.js`` רק מתריע בקונסול.
  const pages = liveLoaders().filter(({ src }) => src.includes('id="livePreviewRoot"'));
  eq(pages.length, 3, 'נמצאו שלושת העמודים עם Split View');
  pages.forEach(({ name, src }) => {
    const live = src.indexOf("filename='js/live-preview.js'");
    ['js/md-source-lines-plugin.js', 'js/live-preview-scroll-sync.js'].forEach((asset) => {
      const at = src.indexOf("filename='" + asset + "'");
      eq(at !== -1, true, name + ' טוען את ' + asset);
      eq(at < live, true, name + ' טוען את ' + asset + ' לפני live-preview.js');
      eq(cacheBusted(src, asset), true, name + ' טוען את ' + asset + ' עם ?v=static_version');
    });
  });
});

check('חיווט: כל עמוד עם Split View מקבל את התלויות של התצוגה החיה מה-partials, ולא מרשימה משלו', () => {
  // **זה מה שמונע מהעמוד השלישי לחזור לבור.** הבאג היה שתי רשימות שנכתבו ביד וחסרו את אותם
  // דברים. עמוד חדש עם ``#livePreviewRoot`` שיכתוב רשימה משלו היה עובר את שתי הבדיקות שלמעלה
  // ביום הכתיבה, וחסר את התלות הבאה שתתווסף ל-partial.
  const pages = templateFiles()
    .filter((f) => readTemplate(f).includes('id="livePreviewRoot"'))
    .map((f) => path.relative(TEMPLATES_DIR, f));
  // העמוד השלישי הוא העורך הציבורי (``markdown_editor.html``), והוא כולל את שני ה-partials כמו השניים.
  eq(pages.sort().join(','), 'edit_file.html,markdown_editor.html,upload.html', 'העמודים עם Split View');
  pages.forEach((name) => {
    const src = readTemplate(path.join(TEMPLATES_DIR, name));
    const includes = [...src.matchAll(INCLUDE_TAG)].map((m) => m[2]);
    eq(includes.includes('_live_preview_styles.html'), true, name + ' כולל את _live_preview_styles.html');
    eq(includes.includes('_live_preview_scripts.html'), true, name + ' כולל את _live_preview_scripts.html');
    eq(src.includes("filename='js/live-preview.js'"), false, name + ' אינו טוען את live-preview.js בעצמו');
  });
});

check('חיווט: המנוע של הייצוא המעוצב בעמוד הקובץ הוא ה-partial של התצוגה החיה, בתוך <template>', () => {
  // **אותה רשימה, ולא עותק.** ``StyledExportCore.loadEngine`` טוען את מה שב-``#styledExportEngine``, לפי הסדר. רשימה
  // שנכתבה ביד הייתה נסחפת מה-partial כמו שתי הרשימות של עמודי העריכה. ו-**בתוך** ``<template>``: שם הסקריפטים אינם
  // רצים, והעמוד לא מוריד את הבאנדל של התצוגה עד שמייצאים.
  const src = readTemplate(path.join(TEMPLATES_DIR, 'view_file.html'));
  const engine = src.match(/<template id="styledExportEngine">([\s\S]*?)<\/template>/);
  eq(!!engine, true, 'view_file.html מחזיק את #styledExportEngine');
  eq([...engine[1].matchAll(INCLUDE_TAG)].map((m) => m[2]).join(','), '_live_preview_scripts.html',
     'התוכן של #styledExportEngine הוא ה-partial בלבד');
  eq(engine[1].replace(INCLUDE_TAG, '').trim(), '', 'ואין בו סקריפט משלו');
  eq(src.replace(engine[0], '').includes('_live_preview_scripts.html'), false,
     'ה-partial אינו נכלל בעמוד גם מחוץ ל-<template>');
  const core = src.indexOf("filename='js/utils/styled-export-core.js'");
  eq(core !== -1 && core < src.indexOf("filename='js/export-modal.js'"), true,
     'styled-export-core.js נטען לפני export-modal.js');
  eq(cacheBusted(src, 'js/utils/styled-export-core.js'), true, 'styled-export-core.js נטען עם ?v=static_version');
});

check('חיווט: עמוד קישור השיתוף המעוצב טוען את המנוע מה-partial, ואת מה שמרנדר אחריו', () => {
  // ``styled-share-view.js`` קורא ל-``StyledExportCore`` ול-``MarkdownLiveRenderer`` — כולם ``defer``, ולכן הסדר כאן הוא סדר
  // הריצה. ו**אותה רשימה** של עמודי העורך, בלי עותק שני.
  const src = readTemplate(path.join(TEMPLATES_DIR, 'export', 'styled_document.html'));
  const includes = [...src.matchAll(INCLUDE_TAG)].map((m) => m[2]);
  eq(includes.includes('_live_preview_scripts.html'), true, 'styled_document.html כולל את _live_preview_scripts.html');
  eq(src.includes("filename='js/live-preview.js'"), false, 'styled_document.html אינו טוען את live-preview.js בעצמו');
  const partial = src.indexOf('{% include "_live_preview_scripts.html" %}');
  const core = src.indexOf("filename='js/utils/styled-export-core.js'");
  const view = src.indexOf("filename='js/styled-share-view.js'");
  eq(partial !== -1 && partial < core && core < view, true, 'המנוע, אחריו styled-export-core.js, ואחריו styled-share-view.js');
  eq(cacheBusted(src, 'js/utils/styled-export-core.js') && cacheBusted(src, 'js/styled-share-view.js'), true,
     'שניהם נטענים עם ?v=static_version');
});

check('חיווט: כל תבנית שטוענת sticky-notes.js טוענת גם את מפת האלרטים, ולפניה', () => {
  // **זה מה שמונע מהמשטח הרביעי לשכוח.** ``_containerSpec`` קורא את
  // ``window.ADMONITION_TITLES``; בעמוד שלא טוען את הקובץ, כל אלרט היה
  // מוצג כטקסט רגיל — בלי שגיאה ובלי סימן. זה כבר היה המצב בפועל
  // ב-note_board.html לפני השינוי הזה.
  const dir = path.join(__dirname, '..', 'webapp', 'templates');
  const walk = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)]);
  const loaders = walk(dir).filter((f) => f.endsWith('.html'))
    .filter((f) => fs.readFileSync(f, 'utf8').includes("filename='js/sticky-notes.js'"));
  eq(loaders.length >= 3, true, 'נמצאו התבניות שטוענות את המודול (' + loaders.length + ')');
  loaders.forEach((f) => {
    const src = fs.readFileSync(f, 'utf8');
    const icons = src.indexOf("filename='js/admonition-icons.js'");
    const sticky = src.indexOf("filename='js/sticky-notes.js'");
    eq(icons !== -1, true, path.basename(f) + ' טוען את מפת האלרטים');
    eq(icons < sticky, true, path.basename(f) + ' טוען אותה לפני sticky-notes.js');
    eq(cacheBusted(src, 'js/admonition-icons.js'), true,
       path.basename(f) + ' טוען אותה עם ?v=static_version');
    eq(cacheBusted(src, 'css/sticky-notes.css'), true,
       path.basename(f) + ' טוען את ה-CSS של הפתקים עם ?v=static_version');
  });
});

check('חיווט: כל תבנית שטוענת את המנוע טוענת גם את ה-CSS שלו, לפני sticky-notes.css ועם ?v=', () => {
  // **הזוג של ``sticky-md-render.js``.** בתבנית שטוענת את המנוע בלי העיצוב שלו, הפתק היה מוצג
  // בלי עיצוב ל-Markdown ובלי הדיו של הפתק — בלי שגיאה ובלי סימן, כי CSS שחסר אינו זורק. ולפני
  // ``sticky-notes.css``: קודם התוכן, ואחריו הפתק שמארח אותו — הסדר שבו נמדד שהפתק לא השתנה.
  const dir = path.join(__dirname, '..', 'webapp', 'templates');
  const walk = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)]);
  const all = walk(dir).filter((f) => f.endsWith('.html'));
  const loaders = all.filter((f) => fs.readFileSync(f, 'utf8').includes("filename='js/sticky-md-render.js'"));
  eq(loaders.length >= 3, true, 'נמצאו התבניות שטוענות את המנוע (' + loaders.length + ')');
  loaders.forEach((f) => {
    const src = fs.readFileSync(f, 'utf8');
    const name = path.basename(f);
    const md = src.indexOf("filename='css/sticky-md-render.css'");
    const note = src.indexOf("filename='css/sticky-notes.css'");
    eq(md !== -1, true, name + ' טוען את ה-CSS של המנוע');
    eq(note === -1 || md < note, true, name + ' טוען אותו לפני sticky-notes.css');
    eq(cacheBusted(src, 'css/sticky-md-render.css'), true, name + ' טוען אותו עם ?v=static_version');
  });
  // ובכיוון ההפוך: ה-CSS של הפתק לבדו, בלי זה, היה פתק בלי דיו.
  all.filter((f) => fs.readFileSync(f, 'utf8').includes("filename='css/sticky-notes.css'")).forEach((f) => {
    eq(fs.readFileSync(f, 'utf8').includes("filename='css/sticky-md-render.css'"), true,
       path.basename(f) + ' טוען את sticky-notes.css יחד עם sticky-md-render.css');
  });
});

/** התג המלא שטוען את הנכס בתבנית, או ``null``. */
function scriptTagFor(src, asset){
  const esc = asset.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const m = new RegExp("<script[^>]*filename='" + esc + "'[^>]*>").exec(src);
  return m ? m[0] : null;
}

check('חיווט: כל תבנית שטוענת sticky-notes.js טוענת גם את זיהוי העברית, ולפניה', () => {
  // **אותה מלכודת של מפת האלרטים, במשטח אחר.** ``_appendCodeBlock`` קורא
  // את ``window.RtlCode``; בעמוד שלא טוען את הקובץ, בלוק עברי בלי תג שפה
  // פשוט לא יתהפך — בלי שגיאה ובלי סימן. זה כבר היה המצב ב-note_board.html
  // לפני השינוי הזה, בדיוק כמו שקרה פעם עם מפת האלרטים.
  const dir = path.join(__dirname, '..', 'webapp', 'templates');
  const walk = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)]);
  const loaders = walk(dir).filter((f) => f.endsWith('.html'))
    .filter((f) => fs.readFileSync(f, 'utf8').includes("filename='js/sticky-notes.js'"));
  eq(loaders.length >= 3, true, 'נמצאו התבניות שטוענות את המודול (' + loaders.length + ')');
  loaders.forEach((f) => {
    const src = fs.readFileSync(f, 'utf8');
    const rtl = src.indexOf("filename='js/utils/rtl-code.js'");
    const sticky = src.indexOf("filename='js/sticky-notes.js'");
    const name = path.basename(f);
    eq(rtl !== -1, true, name + ' טוען את זיהוי העברית');
    eq(rtl < sticky, true, name + ' טוען אותו לפני sticky-notes.js');
    eq(cacheBusted(src, 'js/utils/rtl-code.js'), true,
       name + ' טוען אותו עם ?v=static_version');
    // **וזה הסעיף שהופך את טענת הסדר לטענה אמיתית.** הבדיקה משווה מיקום
    // בקובץ, ומיקום שווה לסדר הרצה רק כששני התגים אינם דחויים. שתי תבניות
    // אחרות בריפו כן טוענות את הקובץ עם ``defer`` — וזו הצורה שתועתק
    // בטעות. בלעדיו, תג דחוי היה עובר בזמן שהוא רץ **אחרי** המודול.
    eq(/\bdefer\b/.test(scriptTagFor(src, 'js/utils/rtl-code.js') || ''), false,
       name + ' טוען אותו בלי defer');
  });
});

check('חיווט: כל תבנית שטוענת sticky-notes.js טוענת לפניו את מנוע התצוגה, בלי defer ועם ?v=', () => {
  // **כאן הסדר אינו "בלי מארקדאון" אלא "בלי פתק".** ``sticky-notes.js`` קורא את העזרים ואת הפרסר
  // מ-``window.StickyMdRender`` כבר בטעינה; תבנית שטוענת אותו בלי המנוע, או אחריו, מקבלת ``TypeError``
  // בקונסול ושום פתק. ``defer`` היה הופך את טענת הסדר לשקר, כמו בבדיקה שמעל.
  const dir = path.join(__dirname, '..', 'webapp', 'templates');
  const walk = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)]);
  const loaders = walk(dir).filter((f) => f.endsWith('.html'))
    .filter((f) => fs.readFileSync(f, 'utf8').includes("filename='js/sticky-notes.js'"));
  eq(loaders.length >= 3, true, 'נמצאו התבניות שטוענות את המודול (' + loaders.length + ')');
  loaders.forEach((f) => {
    const src = fs.readFileSync(f, 'utf8');
    const engine = src.indexOf("filename='js/sticky-md-render.js'");
    const sticky = src.indexOf("filename='js/sticky-notes.js'");
    const name = path.basename(f);
    eq(engine !== -1, true, name + ' טוען את המנוע');
    eq(engine < sticky, true, name + ' טוען אותו לפני sticky-notes.js');
    eq(cacheBusted(src, 'js/sticky-md-render.js'), true, name + ' טוען אותו עם ?v=static_version');
    eq(/\bdefer\b/.test(scriptTagFor(src, 'js/sticky-md-render.js') || ''), false, name + ' טוען אותו בלי defer');
  });
});

check('חיווט: כל תבנית שטוענת sticky-notes.js טוענת לפניו את הנייר של הפתק, אחרי המנוע, בלי defer ועם ?v=', () => {
  // אותה צורה כמו המנוע שמעל: ``sticky-notes.js`` קורא את הפלטה ואת ההתפוררות מ-``window.NotePaper`` בטעינה, והקובץ עצמו
  // קורא ``createEl`` מהמנוע. תבנית שחסר בה אחד מהם, או בסדר אחר, מקבלת ``TypeError`` ושום פתק.
  const loaders = templateFiles().filter((f) => readTemplate(f).includes("filename='js/sticky-notes.js'"));
  eq(loaders.length >= 6, true, 'נמצאו התבניות שטוענות את המודול (' + loaders.length + ')');
  loaders.forEach((f) => {
    const src = readTemplate(f);
    const name = path.basename(f);
    const paper = src.indexOf("filename='js/utils/note-paper.js'");
    eq(paper !== -1, true, name + ' טוען את הקובץ');
    eq(src.indexOf("filename='js/sticky-md-render.js'") < paper && paper < src.indexOf("filename='js/sticky-notes.js'"), true,
       name + ' טוען אותו אחרי המנוע ולפני sticky-notes.js');
    eq(cacheBusted(src, 'js/utils/note-paper.js'), true, name + ' טוען אותו עם ?v=static_version');
    eq(/\bdefer\b/.test(scriptTagFor(src, 'js/utils/note-paper.js') || ''), false, name + ' טוען אותו בלי defer');
  });
});

check('חיווט: כל תבנית שטוענת את מנוע התצוגה טוענת לפניו את הזיהוי של הערות ומחרוזות בקוד', () => {
  // ``isolateHebrewInRows`` קורא את ``window.CodeTokens``; בתבנית שלא טוענת את הקובץ, עברית בהערות ובמחרוזות פשוט לא
  // נעטפת — בלי שגיאה ובלי סימן, כמו בבדיקות שמעל.
  const loaders = templateFiles().filter((f) => readTemplate(f).includes("filename='js/sticky-md-render.js'"));
  eq(loaders.length >= 6, true, 'נמצאו התבניות שטוענות את המנוע (' + loaders.length + ')');
  loaders.forEach((f) => {
    const src = readTemplate(f);
    const name = path.basename(f);
    const tokens = src.indexOf("filename='js/code_tokens.bundle.js'");
    eq(tokens !== -1, true, name + ' טוען את הקובץ');
    eq(tokens < src.indexOf("filename='js/sticky-md-render.js'"), true, name + ' טוען אותו לפני המנוע');
    eq(cacheBusted(src, 'js/code_tokens.bundle.js'), true, name + ' טוען אותו עם ?v=static_version');
    eq(/\bdefer\b/.test(scriptTagFor(src, 'js/code_tokens.bundle.js') || ''), false, name + ' טוען אותו בלי defer');
  });
});

check('חיווט: כל תבנית שטוענת sticky-notes.js מזריקה לפניו את שתי תקרות האורך מהשרת', () => {
  // **אותה מלכודת, בפעם השלישית.** ``maxNoteChars`` ומונה התגובה בשרשור קוראים את התקרה מ-``window``;
  // בעמוד שלא הזריק אותה אין אזהרה בזמן ההקלדה, והשרת הוא שמסרב בשמירה — בלי שגיאה ובלי סימן.
  // עמוד הקבצים נוסף בלי שתיהן, ודפדפן הריפו הזריק רק את תקרת התגובה.
  const dir = path.join(__dirname, '..', 'webapp', 'templates');
  const walk = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)]);
  const loaders = walk(dir).filter((f) => f.endsWith('.html'))
    .filter((f) => fs.readFileSync(f, 'utf8').includes("filename='js/sticky-notes.js'"));
  eq(loaders.length >= 3, true, 'נמצאו התבניות שטוענות את המודול (' + loaders.length + ')');
  loaders.forEach((f) => {
    const src = fs.readFileSync(f, 'utf8');
    const sticky = src.indexOf("filename='js/sticky-notes.js'");
    const name = path.basename(f);
    for (const [global, ctx] of [['STICKY_NOTE_MAX_CHARS', 'max_note_chars'], ['NOTE_THREAD_MAX_CHARS', 'max_thread_comment_chars']]) {
      const at = src.indexOf(`window.${global} = {{ ${ctx} | tojson }}`);
      eq(at !== -1, true, `${name} מזריק את ${global} מ-${ctx}`);
      eq(at < sticky, true, `${name} מזריק את ${global} לפני sticky-notes.js`);
    }
  });
});

check('מטא-דאטה: מקור אחד לאייקון ולתווית, ואין עותקים נוספים', () => {
  const titles = sandbox.window.ADMONITION_TITLES;
  const icons = sandbox.window.ADMONITION_ICONS;
  eq(Object.keys(titles).sort().join(','), Object.keys(icons).sort().join(','),
     'לכל סוג יש גם אייקון וגם תווית');
  // **הכפילות שצומצמה.** שני הצרכנים האחרים החזיקו מפת תוויות משלהם;
  // עותק שחוזר משאיר סוג חדש בלי תווית באחד המקומות, בשקט.
  const root = path.join(__dirname, '..');
  const consumers = [
    'webapp/static/js/live-preview.js',
    'webapp/templates/md_preview.html',
    'webapp/static/js/sticky-notes.js',
  ];
  // **השומר הקודם חיפש שם משתנה, ולכן פספס.** ב-``md_preview.html`` שרד
  // עותק שלישי של התוויות בתוך ``function defaultTitle(type){ const m={...} }``
  // — מפה מוטמעת בשורה אחת, עם שם משתנה אחר לגמרי. מה שקבוע בכל עותק אינו
  // שם המשתנה אלא **הזוג** ``note`` ← ``'הערה'``, ולכן זה מה שנבדק.
  const PAIR_RE = /note\s*:\s*['"]הערה['"]/;
  consumers.forEach((rel) => {
    eq(PAIR_RE.test(fs.readFileSync(path.join(root, rel), 'utf8')), false,
       rel + ' אינו מחזיק עותק של מפת התוויות');
  });
  // ואותו כלל לתווית של ``::: details``, שאינה במפה אבל כן במקור המשותף.
  const shared = sandbox.window.DETAILS_DEFAULT_TITLE;
  eq(typeof shared, 'string', 'התווית המשותפת קיימת');
  consumers.forEach((rel) => {
    eq(fs.readFileSync(path.join(root, rel), 'utf8').includes(shared), false,
       rel + ' אינו מחזיק עותק של תווית ברירת המחדל של details');
  });
});

// -- destroy: flush לפני פירוק --

check('destroy מרוקן את התור לפני שהוא מפרק', async () => {
  // **תקלת סדר אמיתית.** תור השמירה עובד עם debounce, ולכן עריכה שנעשתה
  // רגע לפני החלפת קובץ עדיין ממתינה. פירוק לפני ריקון היה מוחק אותה עם
  // המנהל, והמשתמש היה מגלה שהעריכה נעלמה — בלי שום סימן.
  //
  // נופל אם ``destroy`` יקרא ל-``_clearAllNotes`` לפני ``_flushAll``.
  const m = new StickyNotesManager({ repo: 'CodeBot', path: 'a.py' });
  const order = [];
  m._flushAll = async () => { order.push('flush'); };
  const realClear = m._clearAllNotes.bind(m);
  m._clearAllNotes = () => { order.push('clear'); realClear(); };

  await m.destroy();

  eq(order.join(','), 'flush,clear', 'סדר הפעולות');
});

check('destroy ממתין לכתיבה שעוד לא נחתה', async () => {
  // לא מספיק שהריקון ייקרא — צריך גם להמתין לו. בלי ``await`` הפירוק היה
  // ממשיך בזמן שהכתיבה באוויר.
  const m = new StickyNotesManager({ repo: 'CodeBot', path: 'a.py' });
  let landed = false;
  m._flushAll = async () => {
    await new Promise((r) => setTimeout(r, 5));
    landed = true;
  };
  await m.destroy();
  eq(landed, true, 'הכתיבה נחתה לפני שהפירוק הסתיים');
});


// -- destroy: ניקוי מאזינים, ביטול init, וניקוז חוזר --

const delay = (ms) => new Promise((r) => setTimeout(r, ms));

check('destroy מסיר כל מאזין שהמנהל רשם', async () => {
  // מנהל שנוצר ומפורק בכל החלפת קובץ חייב להסיר את מאזיני ה-window
  // שלו, אחרת כל ניווט מצבר עוד עותק. נופל אם destroy לא עובר על
  // _boundHandlers.
  const m = new StickyNotesManager({ repo: 'CodeBot', path: 'a.py' });
  await delay(10);
  // צילום המאזינים של **המנהל הזה** לפני הפירוק — ``_boundHandlers``
  // מתרוקן בפירוק, ואחריו אין מה להשוות מולו.
  const mine = m._boundHandlers.map((h) => h.fn);
  if (mine.length === 0) throw new Error('לא נרשמו מאזינים ב-_init');
  await m.destroy();
  eq(m._boundHandlers.length, 0, '_boundHandlers רוקן');
  eq(m._destroyed, true, '_destroyed');
  const missed = mine.filter((fn) => !sandbox.__listeners.removedFns.has(fn));
  eq(missed.length, 0, `כל מאזין הוסר (נותרו ${missed.length} מתוך ${mine.length})`);
});

check('מנהל שבוטל תוך כדי טעינה אינו רושם מאזינים', async () => {
  // _init הוא async (await loadNotes). אם המשתמש החליף קובץ בזמן שהבקשה
  // באוויר, destroy כבר סימן _destroyed, ו-_init חייב לבטל את עצמו לפני
  // רישום ה-FAB והמאזינים. נופל בלי הבדיקה if (this._destroyed) return.
  const m = new StickyNotesManager({ repo: 'CodeBot', path: 'a.py' });
  m._destroyed = true;         // בוטל לפני ש-loadNotes נחת
  await delay(10);
  // מאזין אחד נרשם **לפני** ההמתנה לרשימה, ובכוונה: ``pageshow`` (``_healAllFields``) יכול להגיע לפני שהרשימה חוזרת.
  // אחרי הביטול לא נרשם שום דבר נוסף, ו-``destroy`` מסיר גם אותו (נרשם דרך ``_on``).
  eq(m._boundHandlers.map((h) => h.type).join(','), 'pageshow', 'אחרי ביטול לא נרשמו מאזינים נוספים');
  const early = m._boundHandlers[0].fn;
  await m.destroy();
  eq(sandbox.__listeners.removedFns.has(early), true, 'והמאזין שנרשם לפני הטעינה הוסר בפירוק');
});

check('גרירה ושינוי גודל רושמים את מאזיני ה-window דרך _on', async () => {
  // כל פתק רושם חמישה מאזיני ``window`` בגרירה וחמישה בשינוי גודל (``touchcancel`` נוסף בנובמבר 2026). כשהם
  // נרשמו ישירות דרך ``window.addEventListener``, ``destroy`` לא הכיר
  // אותם: כל החלפת קובץ בדפדפן הריפו הותירה שמונה סגירות חיות לכל פתק,
  // שמחזיקות את האלמנט ואת המנהל המת בזיכרון.
  //
  // נופל אם מחזירים את הרישום הישיר.
  const m = new StickyNotesManager({ repo: 'CodeBot', path: 'a.py' });
  await delay(10);
  const before = m._boundHandlers.length;
  m._enableDrag(sandbox.document.createElement('div'), sandbox.document.createElement('div'));
  m._enableResize(sandbox.document.createElement('div'), sandbox.document.createElement('div'));

  const added = m._boundHandlers.slice(before);
  eq(added.length, 10, 'עשרה מאזינים לפתק');
  eq(added.every((h) => h.target === sandbox.window), true, 'כולם על window');

  const mine = added.map((h) => h.fn);
  await m.destroy();
  const missed = mine.filter((fn) => !sandbox.__listeners.removedFns.has(fn));
  eq(missed.length, 0, `כולם הוסרו בפירוק (נותרו ${missed.length})`);
});

check('loadNotes שנחת אחרי destroy אינו נוגע בקונטיינר המשותף', async () => {
  // **ה-P1.** ``loadNotes`` הוא async, והבדיקה שהייתה קיימת ישבה רק
  // *אחריו* ב-``_init``. בדפדפן הריפו הקונטיינר משותף למנהל הבא, ולכן
  // מנהל שפורק בזמן שהבקשה באוויר היה מוחק את הפתקים שהמנהל החדש כבר
  // הרכיב, ומרנדר במקומם את התשובה של הקובץ הקודם. גם הקאש היה נדרס.
  //
  // סנדבוקס נפרד בכוונה: הבדיקה עוצרת את ``fetch``, וסנדבוקס משותף היה
  // עוצר גם בדיקות אחרות שרצות במקביל.
  //
  // נופל בלי ``if (this._destroyed) return`` בתוך ``loadNotes``.
  const sb = makeSandbox();
  let release;
  const gate = new Promise((r) => { release = r; });
  sb.fetch = async () => {
    await gate;
    return { json: async () => ({ ok: true, notes: [{ _id: '1', content: 'של הקובץ הישן' }] }) };
  };

  const m = new sb.window.StickyNotesManager({ repo: 'CodeBot', path: 'a.py' });
  await m.destroy();                  // המשתמש החליף קובץ בזמן שהבקשה באוויר

  // הריגול מותקן **אחרי** הפירוק — ל-``destroy`` עצמו מותר לנקות.
  let cleared = 0, rendered = 0, cached = 0;
  m._clearAllNotes = () => { cleared += 1; };
  m._renderNote = () => { rendered += 1; };
  m._saveCache = () => { cached += 1; };

  release();
  await delay(10);

  eq(cleared, 0, 'לא ניקה את הקונטיינר');
  eq(rendered, 0, 'ולא רינדר פתקים של הקובץ הקודם');
  eq(cached, 0, 'ולא כתב תשובה ישנה לקאש');
});

check('_flushAll מנקז עריכה שהוחזרה לתור בכשל חולף', async () => {
  // _sendUpdate מחזיר עריכה ל-_pending בכשל חולף. סבב יחיד לא מנקז אותה,
  // ו-destroy היה מוחק אותה. נופל אם _flushAll עושה סבב אחד בלבד.
  const m = new StickyNotesManager({ repo: 'CodeBot', path: 'a.py' });
  await delay(5);
  const el = { dataset: { noteId: 'n1' } };
  m.notes.set('n1', { el });
  m._pending.set('n1', { content: 'x' });
  let calls = 0;
  m._flushFor = async (e) => {
    calls += 1;
    if (calls >= 2) m._pending.delete(e.dataset.noteId); // סבב 2: הצלחה
    // סבב 1: "כשל" — התוכן נשאר בתור
  };
  await m._flushAll();
  eq(m._pending.size, 0, 'התור נוקה');
  if (calls < 2) throw new Error('לא היה סבב שני של ניקוז');
});

// **הסיכום ממתין ל-``pending``.** הוא נאסף מאז ומעולם לא הומתן: טסט
// אסינכרוני שנכשל היה מגדיל את ``failed`` **אחרי** שהסיכום כבר הודפס
// וה-process יצא — כלומר נכשל בשקט ועם קוד יציאה 0. התיקון נדרש כאן כי
// אלה הטסטים האסינכרוניים הראשונים בקובץ.
// -- נעיצה בדפדפן הריפו: המרה בין מרחב התוכן למרחב הקונטיינר --

/** קונטיינר שאינו נגלל, ובתוכו גולל פנימי — מבנה דפדפן הריפו. */
function makeRepoContainer(scrollTop) {
  const scroller = {
    className: 'CodeMirror-scroll',
    scrollTop, scrollLeft: 0,
    offsetParent: null,
    getBoundingClientRect: () => ({ left: 0, top: 40, width: 900, height: 600, bottom: 640 }),
  };
  return {
    style: {}, dataset: {}, clientLeft: 0, clientTop: 0, scrollLeft: 0, scrollTop: 0,
    clientWidth: 900, clientHeight: 640,
    classList: { add() {}, remove() {}, contains: () => false },
    appendChild() {}, addEventListener() {}, removeEventListener() {},
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 900, height: 680, bottom: 680 }),
    querySelector: (sel) => (sel === '.CodeMirror-scroll' ? scroller : null),
    querySelectorAll: () => [],
    __scroller: scroller,
  };
}

check('פתק ריפו נעוץ מרונדר לפי מיקום הגלילה הפנימית', () => {
  // זה הלב: המיקום נשמר במרחב **התוכן** ומרונדר במרחב **הקונטיינר**.
  // בלי ההיסט, ``absolute`` בקונטיינר שאינו נגלל מרנדר תמיד באותו מקום —
  // ואז "נעוץ" ו"צף" נראים זהים והכפתור מרגיש שבור.
  //
  // נופל אם ההיסט יוסר מ-``_applyPositionMode``.
  const sb = makeSandbox();
  const Manager = sb.window.StickyNotesManager;
  const container = makeRepoContainer(300);
  // הפותר מוזרק, בדיוק כפי ש-``repo-notes.js`` מזריק אותו. המנהל הגנרי
  // אינו מכיר את מחלקות הרנדרר.
  const m = new Manager({ repo: 'CodeBot', path: 'a.py', container,
                          scroller: () => container.__scroller });

  const el = { style: {}, dataset: {}, classList: { add() {}, remove() {}, contains: () => false },
               querySelector: () => null, querySelectorAll: () => [],
               getBoundingClientRect: () => ({ left: 0, top: 0, width: 260, height: 200, bottom: 200 }) };
  m._applyPositionMode(el, { mode: 'surface', position: { x: 10, y: 500 }, size: { width: 260, height: 200 } });

  // הגולל מתחיל 40px מתחת לקונטיינר, ונגלל 300 ⇒ ההיסט הוא 40-300 = -260
  eq(el.style.top, '240px', 'התוכן בגובה 500 מרונדר ב-240');
});

check('אותו פתק בגלילה אחרת מרונדר במקום אחר', () => {
  // אותה בדיקה מהצד השני: שינוי ה-scrollTop **חייב** לשנות את הרינדור.
  const sb = makeSandbox();
  const Manager = sb.window.StickyNotesManager;
  const container0 = makeRepoContainer(0);
  const m = new Manager({ repo: 'CodeBot', path: 'a.py', container: container0,
                          scroller: () => container0.__scroller });

  const el = { style: {}, dataset: {}, classList: { add() {}, remove() {}, contains: () => false },
               querySelector: () => null, querySelectorAll: () => [],
               getBoundingClientRect: () => ({ left: 0, top: 0, width: 260, height: 200, bottom: 200 }) };
  m._applyPositionMode(el, { mode: 'surface', position: { x: 10, y: 500 }, size: { width: 260, height: 200 } });

  eq(el.style.top, '540px', 'בלי גלילה: 500 + היסט 40');
});

check('פתק לוח אינו מושפע מההיסט', () => {
  // רגרסיה: הלוח והקובץ אינם עוברים דרך גולל פנימי, וההיסט חייב להיות
  // אפס אצלם — אחרת התיקון לדפדפן הריפו היה מזיז להם את הפתקים.
  const sb = makeSandbox();
  const Manager = sb.window.StickyNotesManager;
  const boardContainer = makeRepoContainer(300);
  const m = new Manager({ board: 'b1', container: boardContainer,
                          scroller: () => boardContainer.__scroller });

  const el = { style: {}, dataset: {}, classList: { add() {}, remove() {}, contains: () => false },
               querySelector: () => null, querySelectorAll: () => [],
               getBoundingClientRect: () => ({ left: 0, top: 0, width: 260, height: 200, bottom: 200 }) };
  m._applyPositionMode(el, { mode: 'surface', position: { x: 10, y: 500 }, size: { width: 260, height: 200 } });

  eq(el.style.top, '500px', 'הלוח נשאר בדיוק על הערך השמור');
});

check('פתק שהוסתר בגלילה חוזר להיראות כשעובר למצב צף', () => {
  // ``_updatePinnedVisibility`` מסתיר פתק נעוץ שנגלל מחוץ לתחום. אם
  // המשתמש לחץ אז על הכפתור, הענף הצף כלל לא כתב ל-``visibility`` —
  // והפתק נשאר בלתי נראה לתמיד, בלי שום דרך להחזיר אותו.
  //
  // נופל בלי ניקוי ``visibility`` בענף הצף.
  const sb = makeSandbox();
  const Manager = sb.window.StickyNotesManager;
  const container = makeRepoContainer(0);
  const m = new Manager({ repo: 'CodeBot', path: 'a.py', container,
                          scroller: () => container.__scroller });

  const el = { style: { visibility: 'hidden' }, dataset: {},
               classList: { add() {}, remove() {}, contains: () => false },
               querySelector: () => null, querySelectorAll: () => [],
               getBoundingClientRect: () => ({ left: 0, top: 0, width: 260, height: 200, bottom: 200 }) };

  m._applyPositionMode(el, { mode: 'screen', position: { x: 10, y: 20 }, size: { width: 260, height: 200 } });

  eq(el.style.visibility, '', 'ההסתרה נוקתה');
});

check('רענון גלילה מחשב את ההיסט פעם אחת לכל הפתקים', () => {
  // כל קריאת ``getBoundingClientRect`` מכריחה חישוב פריסה. בגלילה רציפה
  // זה קורה בכל פריים, ולכן החישוב חייב להיות פעם אחת לאירוע ולא פעם
  // לכל פתק.
  //
  // נופל אם ``_updatePinnedForScroll`` מפסיק להעביר ``posCtx``.
  const sb = makeSandbox();
  const Manager = sb.window.StickyNotesManager;
  const container = makeRepoContainer(100);
  let rectReads = 0;
  const scroller = container.__scroller;
  const origRect = scroller.getBoundingClientRect;
  scroller.getBoundingClientRect = function () { rectReads += 1; return origRect(); };

  const m = new Manager({ repo: 'CodeBot', path: 'a.py', container,
                          scroller: () => scroller });

  const mkEl = () => ({ style: {}, dataset: {},
    classList: { add() {}, remove() {}, contains: (c) => c === 'is-pinned' },
    querySelector: () => null, querySelectorAll: () => [],
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 260, height: 200, bottom: 200 }) });
  for (const id of ['a', 'b', 'c']) {
    m.notes.set(id, { el: mkEl(), data: { mode: 'surface', position: { x: 0, y: 50 }, size: { width: 260, height: 200 } } });
  }

  rectReads = 0;
  m._updatePinnedForScroll();

  // אחת ל-``_surfaceScrollShift`` ואחת ל-``scrollerRect`` — ולא פי שלושה
  eq(rectReads, 2, 'שתי קריאות פריסה לשלושה פתקים');
});

check('refreshPinned ממקם מחדש את הפתקים הנעוצים', () => {
  // הקרס הציבורי שהצרכן קורא לו כשהתצוגה — ולכן הגולל — התחלפה.
  //
  // נופל אם ``refreshPinned`` יפסיק לקרוא ל-``_updatePinnedForScroll``.
  const sb = makeSandbox();
  const Manager = sb.window.StickyNotesManager;
  const container = makeRepoContainer(250);
  const m = new Manager({ repo: 'CodeBot', path: 'a.py', container,
                          scroller: () => container.__scroller });

  const el = { style: {}, dataset: {},
    classList: { add() {}, remove() {}, contains: (c) => c === 'is-pinned' },
    querySelector: () => null, querySelectorAll: () => [],
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 260, height: 200, bottom: 200 }) };
  m.notes.set('n', { el, data: { mode: 'surface', position: { x: 0, y: 400 }, size: { width: 260, height: 200 } } });

  m.refreshPinned();

  // הגולל מתחיל 40 מתחת לקונטיינר ונגלל 250 ⇒ 400 + (40-250) = 190
  eq(el.style.top, '190px', 'המיקום חושב מחדש לפי הגולל הנוכחי');
});

// -- דפדפן הריפו: המשטח הוא התוכן של הגולל, לא הקונטיינר ------------------
//
// שלוש החלטות גאומטריה נלקחו מהקונטיינר גם בדפדפן הריפו, שבו המשטח הוא
// התוכן של הגולל הפנימי: איפה פתק חדש נולד, כמה המשטח "גדל", ועד איפה מותר
// לפתק לשבת לרוחב. ההתנהגות עצמה — מגע, פריסה, ``CodeMirror`` — נמדדת
// ב-``tests/test_repo_notes_browser.py``, שאינו רץ ב-CI; כאן ננעל ההיגיון.

/** ``makeRepoContainer`` עם שורות רחבות: לגולל יש עודף לגלילה הצידה, וכיוון. */
function makeWideRepoContainer({ scrollTop = 0, scrollLeft = 0, scrollWidth = 3000, dir = 'ltr' } = {}) {
  const container = makeRepoContainer(scrollTop);
  Object.assign(container.__scroller, { scrollLeft, scrollWidth, clientWidth: 900, clientLeft: 0, clientTop: 0, __dir: dir });
  return container;
}

/** פתק נעוץ שה-``top`` שלו כבר נכתב — מה ש-``_applySurfaceExtent`` קורא. */
/**
 * פתק משטח מונח ב-``top``. ``offsetHeight`` הוא גובה הפריסה, שממנו ``_applySurfaceExtent`` מודד; ``scale`` — ``transform``
 * שרץ עליו, שמקטין רק את המלבן (כמו ``noteAppear`` בתחילתה).
 */
function pinnedAt(top, scale = 1) {
  return { style: { top: `${top}px` }, dataset: {}, offsetHeight: 200,
           classList: { add() {}, remove() {}, contains: (c) => c === 'is-pinned' },
           getBoundingClientRect: () => ({ left: 0, top, width: 260 * scale, height: 200 * scale, bottom: top + 200 * scale }) };
}

check('ריפו: פתק חדש נשמר בתוך מה שהגולל מראה עכשיו, בשני הצירים', async () => {
  // נופל על הנוסחה הקודמת, ``_containerScrolledPast() + inset``: הקונטיינר של
  // דפדפן הריפו אינו נגלל, ולכן היא נתנה את אותו מיקום בכל עומק גלילה —
  // ראש הקובץ ותחילת השורה.
  const sb = makeSandbox();
  const container = makeWideRepoContainer({ scrollTop: 5000, scrollLeft: 300 });
  const m = new sb.window.StickyNotesManager({ repo: 'CodeBot', path: 'a.py', container,
                                               scroller: () => container.__scroller });
  m._renderNote = () => {};   // נבדק כאן מה **נשלח**; הרינדור נמדד בדפדפן
  let sent = null;
  sb.fetch = async (_url, opts) => {
    sent = JSON.parse(opts.body);
    return { json: async () => ({ ok: true, id: 'n1' }) };
  };
  await m.createNote();

  // הפינה הנראית היא הפינה של הגולל, ובמרחב התוכן היא (scrollLeft, scrollTop).
  // הפתק יושב ``inset`` ממנה — 120 בחלון שאינו צר (``innerWidth`` 1024 בסנדבוקס).
  eq(sent && sent.position.x, 300 + 120, 'x — בתוך מה שנגלל לרוחב');
  eq(sent && sent.position.y, 5000 + 120, 'y — בתוך מה שנגלל לעומק');
});

check('ריפו: בחלונית צרה, מה שנשלח הוא המיקום שיוצג אחרי ההצמדה', async () => {
  // הפינה הנראית ועוד ``inset`` יוצאת כאן מחוץ לטווח: המסגרת והגולל ברוחב
  // ``FRAME`` בלי עודף, ולכן ``x`` המקסימלי הוא ``FRAME`` פחות רוחב הפתק.
  // ``_applyPositionMode`` יצמיד לשם ברינדור; אילו נשלח ``inset``, השרת
  // היה שומר מיקום שאינו המוצג. נופל בלי ההצמדה ב-``_newNotePosition``.
  //
  // **הציפייה נגזרת מהרוחב שנשלח, ולא מוקלדת.** עד אוקטובר 2026 עמד כאן
  // ``300 - 260`` — הרוחב של פתק חדש באותו זמן — והבדיקה נפלה כשהגודל של
  // פתק חדש השתנה, אף שההצמדה עצמה לא השתנתה.
  const FRAME = 600, INSET = 120;
  const sb = makeSandbox();
  const container = makeWideRepoContainer({ scrollTop: 800 });
  Object.assign(container, { clientWidth: FRAME,
    getBoundingClientRect: () => ({ left: 0, top: 0, width: FRAME, height: 680, bottom: 680 }) });
  Object.assign(container.__scroller, { clientWidth: FRAME, scrollWidth: FRAME,
    getBoundingClientRect: () => ({ left: 0, top: 40, width: FRAME, height: 600, bottom: 640 }) });
  const m = new sb.window.StickyNotesManager({ repo: 'CodeBot', path: 'a.py', container,
                                               scroller: () => container.__scroller });
  m._renderNote = () => {};
  let sent = null;
  sb.fetch = async (_url, opts) => {
    sent = JSON.parse(opts.body);
    return { json: async () => ({ ok: true, id: 'n1' }) };
  };
  await m.createNote();
  const room = FRAME - (sent ? sent.size.width : 0);
  // בקרה: בלי מקום בין 0 ל-``INSET`` ההצמדה אינה נבדקת כאן — או שאינה
  // נכנסת לפעולה, או שהיא נצמדת ל-0 ואינה מבדילה בין "רוחב המסגרת" ל"אפס".
  eq(room > 0 && room < INSET, true, `בקרה: מקום של ${room} פיקסלים — שנו את FRAME`);
  eq(sent && sent.position.x, room, 'x — מוצמד למסגרת');
  eq(sent && sent.position.y, 800 + INSET, 'y');
});

check('ריפו: הקונטיינר אינו "גדל" עם הפתקים — לא נכתב עליו min-height', () => {
  // נופל בלי ``this.repoTarget`` בשער של ``_applySurfaceExtent``: שם נכתב
  // ``min-height`` אינליין שגבר על ``min-height: 0`` של הקונטיינר, והעורך
  // נמתח מעבר להורה — סוף הקובץ נחתך.
  const sb = makeSandbox();
  const container = makeRepoContainer(0);
  const m = new sb.window.StickyNotesManager({ repo: 'CodeBot', path: 'a.py', container,
                                               scroller: () => container.__scroller });
  m.notes.set('deep', { el: pinnedAt(2400), data: { mode: 'surface' } });
  m._applySurfaceExtent();
  eq(container.style.minHeight, undefined, 'min-height על הקונטיינר של דפדפן הריפו');
});

check('לוח: המשטח עדיין גדל עם הפתקים שלו', () => {
  // הצד השני של אותה בדיקה: התיקון לריפו אינו מוציא את הלוח מהמסלול.
  // 2400 + 200 (גובה הפתק) + ``SURFACE_TAIL_PAD``.
  const sb = makeSandbox();
  const container = makeRepoContainer(0);
  const m = new sb.window.StickyNotesManager({ board: 'b1', container, anchorHost: null });
  m.notes.set('deep', { el: pinnedAt(2400), data: { mode: 'surface' } });
  m._applySurfaceExtent();
  eq(container.style.minHeight, 'max(var(--board-fill, 0px), 2624px)', 'min-height של הלוח');
});

check('לוח: גובה המשטח נמדד מגובה הפריסה של הפתק, ולא מהמלבן שמוקטן באמצע אנימציה', () => {
  // המדידה רצה בפריים שאחרי הרינדור, באמצע ``noteAppear`` (``scale(.9)``). נופל על ``getBoundingClientRect().height``:
  // 2400 + 180 + 24 במקום 2400 + 200 + 24.
  const sb = makeSandbox();
  const container = makeRepoContainer(0);
  const m = new sb.window.StickyNotesManager({ board: 'b1', container, anchorHost: null });
  m.notes.set('deep', { el: pinnedAt(2400, 0.9), data: { mode: 'surface' } });
  m._applySurfaceExtent();
  eq(container.style.minHeight, 'max(var(--board-fill, 0px), 2624px)', 'min-height של הלוח');
});

check('ריפו: הטווח האופקי הוא המסגרת על כל מיקומי הגלילה — מתרחב ימינה ב-ltr בלבד', () => {
  // ב-``rtl`` העודף נמצא במיקומים שליליים, שהשרת מצמיד ל-0 — ולכן שם הטווח
  // אינו מתרחב, אחרת מה שמוצג לא היה מה שנשמר. נופל אם הענפים מתחלפים.
  const sb = makeSandbox();
  for (const [dir, right] of [['ltr', 3000], ['rtl', 900]]) {
    const container = makeWideRepoContainer({ dir });
    const m = new sb.window.StickyNotesManager({ repo: 'CodeBot', path: 'a.py', container,
                                                 scroller: () => container.__scroller });
    const reach = m._surfaceReach();
    eq(reach && reach.left, 0, `${dir}: הקצה השמאלי`);
    eq(reach && reach.right, right, `${dir}: הקצה הימני`);
  }
});

check('ריפו: פתק מעבר לרוחב הקונטיינר נשאר במקומו כשהשורות רחבות', () => {
  // נופל על ההצמדה הקודמת, לרוחב הקונטיינר: פתק שנשמר ב-1500 נדחף ל-640
  // (900 פחות רוחב הפתק) — כלומר זז בלי שנגעו בו, בכל גלילה.
  const sb = makeSandbox();
  const container = makeWideRepoContainer({ scrollLeft: 1200 });
  const m = new sb.window.StickyNotesManager({ repo: 'CodeBot', path: 'a.py', container,
                                               scroller: () => container.__scroller });
  const el = { style: {}, dataset: {}, classList: { add() {}, remove() {}, contains: () => false },
               querySelector: () => null, querySelectorAll: () => [],
               getBoundingClientRect: () => ({ left: 0, top: 0, width: 260, height: 200, bottom: 200 }) };
  m._applyPositionMode(el, { mode: 'surface', position: { x: 1500, y: 100 }, size: { width: 260, height: 200 } });

  // ההיסט האופקי הוא 0-1200 ⇒ 1500 בתוכן מרונדר ב-300
  eq(el.style.left, '300px', 'המיקום השמור נשמר');
});

check('ריפו: פתק שהונח בקצה המסגרת נשאר שם גם כשהגולל צר ממנה', () => {
  // תצוגת ה-Markdown של דפדפן הריפו, במידות שנמדדו בכרומיום (אוקטובר 2026,
  // 1280×800): הגולל יושב בתוך המסגרת עם ``margin: 8px`` ו-``border: 1px`` של
  // ``.markdown-preview-container`` ב-``markdown-preview.css``, ולכן הקופסה שלו
  // (912) צרה מהמסגרת (930) שהגרירה מצמידה אליה. פתק שנגרר אל הקצה הימני
  // נשמר ב-930 פחות 260 פחות ההיסט (8), כלומר 662. נופל על טווח שנגזר
  // מהקופסה של הגולל (913): הפתק זז ל-653, 9 פיקסלים שמאלה. המספרים כאן
  // מדגמים את הפריסה; את ההפרש עצמו מודדת בעמוד האמיתי
  // ``test_a_note_dropped_at_the_right_edge_of_the_markdown_preview_stays_there``.
  const sb = makeSandbox();
  const container = makeRepoContainer(0);
  Object.assign(container, { clientWidth: 930,
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 930, height: 680, bottom: 680 }) });
  Object.assign(container.__scroller, { clientLeft: 1, clientWidth: 912, scrollWidth: 912, scrollLeft: 0, __dir: 'rtl',
    getBoundingClientRect: () => ({ left: 8, top: 40, width: 914, height: 600, bottom: 640 }) });
  const m = new sb.window.StickyNotesManager({ repo: 'CodeBot', path: 'a.md', container,
                                               scroller: () => container.__scroller });
  const el = { style: {}, dataset: {}, classList: { add() {}, remove() {}, contains: () => false },
               querySelector: () => null, querySelectorAll: () => [],
               getBoundingClientRect: () => ({ left: 0, top: 0, width: 260, height: 200, bottom: 200 }) };
  m._applyPositionMode(el, { mode: 'surface', position: { x: 662, y: 100 }, size: { width: 260, height: 200 } });

  // ההיסט האופקי הוא 8 ⇒ 662 בתוכן מרונדר ב-670, הקצה של המסגרת
  eq(el.style.left, '670px', 'הפתק נשאר בקצה המסגרת');
});

// -- פלטת הצבעים: הצלבה בין שלושת הצרכנים ------------------------------
//
// ``NOTE_COLORS`` חי פעמיים — ב-``sticky_notes_target.py`` וב-
// ``utils/note-paper.js`` — ואי אפשר לגזור אחד מהשני בזמן ריצה בלי לטעון
// פייתון בדפדפן. זו בדיוק המצוקה שכבר תועדה על ``STICKY_NOTE_FONT_SIZES``,
// והתשובה שם היא התשובה כאן: **מקור שני מותר, בתנאי שבדיקה מצליבה
// ביניהם**. בלעדיה, צבע שנוסף בצד אחד היה יוצא עיגול שלא נשמר, או ערך
// שנשמר ואין לו עיגול.

/** רשימת גוונים מתוך מקור — ``'#a', '#b'`` בשתי השפות, בהשוואה חסרת-רישיות. */
function readHexList(raw) {
  return (String(raw).match(/#[0-9A-Fa-f]{3,8}/g) || []).map(h => h.toLowerCase());
}

/** חילוץ אובייקט ``NOTE_COLORS`` מקוד המקור, בלי להריץ את המודול כולו. */
function paletteFromJs() {
  const src = fs.readFileSync(NOTE_PAPER_PATH, 'utf8');
  const m = src.match(/const NOTE_COLORS = \{([\s\S]*?)\n  \};/);
  if (!m) throw new Error('לא נמצא NOTE_COLORS ב-utils/note-paper.js');
  const out = [];
  const re = /(\w+):\s*\{\s*hex:\s*'(#[0-9a-f]{6})',\s*label:\s*'([^']+)',\s*legacy:\s*\[([^\]]*)\]\s*\}/g;
  let hit;
  while ((hit = re.exec(m[1]))) {
    out.push({ id: hit[1], hex: hit[2], label: hit[3], legacy: readHexList(hit[4]) });
  }
  return out;
}

/** אותה פלטה כפי שהיא מוקלדת ב-``sticky_notes_target.py``. */
function paletteFromPython() {
  const src = fs.readFileSync(path.join(__dirname, '..', 'sticky_notes_target.py'), 'utf8');
  const m = src.match(/^NOTE_COLORS: Dict\[str, Dict\[str, Any\]\] = \{([\s\S]*?)^\}/m);
  if (!m) throw new Error('לא נמצא NOTE_COLORS ב-sticky_notes_target.py');
  const out = [];
  const re = /"(\w+)":\s*\{"hex":\s*"(#[0-9a-f]{6})",\s*"label":\s*"([^"]+)",\s*"legacy":\s*\(([^)]*)\)/g;
  let hit;
  while ((hit = re.exec(m[1]))) {
    out.push({ id: hit[1], hex: hit[2], label: hit[3], legacy: readHexList(hit[4]) });
  }
  return out;
}

check('הפלטה זהה ב-JS ובפייתון — מזהים, גוונים, תוויות וסדר', () => {
  // נופל כשצבע נוסף, מוסר, משנה גוון או משנה מקום בצד אחד בלבד.
  const js = paletteFromJs();
  const py = paletteFromPython();
  eq(js.length, 8, 'שמונה צבעים ב-JS');
  eq(JSON.stringify(js), JSON.stringify(py), 'הפלטה ב-JS מול פייתון');
});

check('ברירת המחדל זהה בשני הצדדים, והיא צבע שקיים בפלטה', () => {
  // ברירת מחדל שאינה בפלטה היא פתק שנולד בצבע שאי אפשר לבחור בו חזרה.
  const jsSrc = fs.readFileSync(NOTE_PAPER_PATH, 'utf8');
  const pySrc = fs.readFileSync(path.join(__dirname, '..', 'sticky_notes_target.py'), 'utf8');
  const jsDefault = (jsSrc.match(/const DEFAULT_NOTE_COLOR_ID = '([^']+)'/) || [])[1];
  const pyDefault = (pySrc.match(/^DEFAULT_NOTE_COLOR_ID = "([^"]+)"/m) || [])[1];
  eq(jsDefault, pyDefault, 'ברירת המחדל');
  eq(paletteFromJs().some(c => c.id === jsDefault), true, 'ברירת המחדל קיימת בפלטה');
});

check('הבורר לא יורש צבע מהערכה — אף var() בכללים שלו', () => {
  // הפתק הוא משטח קשיח, והבורר מציג את הצבעים **עצמם**: ערכה שתצבע את
  // הכרטיס מחדש תשנה בדיוק את מה שהמשתמש בא להשוות אליו. זו ההחלטה
  // ש-``docs/webapp/theming_and_css`` מגדיר לפתקים, והשומר הזה אוכף אותה.
  //
  // ההערות מוסרות לפני הבדיקה — אחרת הפרוזה שמסבירה את הכלל הייתה
  // מפילה אותו, וזו מלכודת שכבר נתפסה כאן פעם.
  const css = fs.readFileSync(
    path.join(__dirname, '..', 'webapp', 'static', 'css', 'sticky-notes.css'), 'utf8')
    .replace(/\/\*[\s\S]*?\*\//g, '');
  const rules = css.split('}').filter(r => /\.sticky-color-/.test(r));
  eq(rules.length > 0, true, 'נמצאו כללי הבורר ב-sticky-notes.css');
  const leaking = rules.filter(r => /var\(--/.test(r));
  eq(leaking.length, 0, 'אף כלל של הבורר אינו קורא טוקן ערכה: ' + leaking.join(' | '));
});

// **DOM מינימלי, אבל לא מקרטון.** הסנדבוקס המשותף מחזיר ``appendChild``
// ריק ו-``querySelector`` שהוא תמיד ``null`` — כלומר מודאל שנבנה חלקית,
// או עיגול בלי מאזין, היו עוברים בו בלי להיתפס. jsdom אינו בתלויות
// הפרויקט ואין סיבה להוסיף אותו בשביל בדיקה אחת, ולכן כאן יש עץ צמתים
// אמיתי: ``appendChild`` באמת מצרף, ``querySelector`` באמת סורק אותו לפי
// מחלקות, ולחיצה באמת מפעילה את המאזין שנרשם.
//
// זה גם מה שנפתח כשהמודאל הפסיק להשתמש ב-``innerHTML``: שלד שנבנה
// בצמתים אפשר לבדוק בלי פרסר HTML.
function makeDomSandbox() {
  const matches = (node, sel) =>
    sel.split('.').filter(Boolean).every(c => node.__classes.has(c));
  const collect = (node, sel, out) => {
    node.children.forEach(child => {
      if (matches(child, sel)) out.push(child);
      collect(child, sel, out);
    });
    return out;
  };

  function makeNode(tag) {
    const classes = new Set();
    const listeners = {};
    const node = {
      tagName: String(tag).toUpperCase(),
      style: {}, dataset: {}, children: [], parentNode: null,
      textContent: '', value: '', disabled: false,
      __classes: classes, __attrs: {},
      get className() { return [...classes].join(' '); },
      set className(v) { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach(c => classes.add(c)); },
      classList: {
        add: (c) => classes.add(c),
        remove: (c) => classes.delete(c),
        contains: (c) => classes.has(c),
        toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)),
      },
      setAttribute(k, v) { this.__attrs[k] = String(v); if (k === 'class') this.className = v; },
      getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.__attrs, k) ? this.__attrs[k] : null; },
      appendChild(child) { child.parentNode = node; node.children.push(child); return child; },
      remove() {
        const p = node.parentNode;
        if (p) p.children = p.children.filter(c => c !== node);
        node.parentNode = null;
      },
      addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
      removeEventListener(type, fn) {
        if (listeners[type]) listeners[type] = listeners[type].filter(f => f !== fn);
      },
      focus() {},
      querySelectorAll(sel) { return collect(node, sel, []); },
      querySelector(sel) { return collect(node, sel, [])[0] || null; },
      getBoundingClientRect: () => ({ left: 0, top: 0, width: 0, height: 0 }),
      __fire(type, ev) { (listeners[type] || []).forEach(fn => fn(ev || { stopPropagation() {}, preventDefault() {} })); },
    };
    return node;
  }

  const body = makeNode('body');
  const sandbox = {
    console,
    document: {
      body,
      createElement: (t) => makeNode(t),
      createElementNS: (_ns, t) => makeNode(t),
      getElementById: () => null,
      querySelector: (sel) => body.querySelector(sel),
      querySelectorAll: (sel) => body.querySelectorAll(sel),
      addEventListener() {}, removeEventListener() {},
      get activeElement() { return null; },
    },
    window: {
      addEventListener() {}, removeEventListener() {},
      innerWidth: 1024, innerHeight: 768,
      matchMedia: () => ({ matches: false }),
      location: { search: '', hash: '' },
    },
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    fetch: async () => ({ json: async () => ({ ok: true, notes: [] }) }),
    HTMLElement: function HTMLElement() {},
    setTimeout, clearTimeout, setInterval, clearInterval,
    MutationObserver: undefined, ResizeObserver: undefined,
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(ADMONITION_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(FILE_NAME_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(RTL_CODE_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(TEXT_HIGHLIGHT_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(CODE_TOKENS_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(ENGINE_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(NOTE_PAPER_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(MODULE_PATH, 'utf8'), sandbox);
  return sandbox;
}

check('הבורר מציג את כל הפלטה, מסמן את הנוכחי, ושומר את המזהה', () => {
  // הבדיקה עוברת דרך אותו ממשק כמו המשתמש — פותחת את המודאל ולוחצת על
  // עיגול — ולא קוראת ל-``_applyNoteColor`` ישירות. בדיקה שעוקפת את
  // המודאל עוברת גם כשהעיגול נבנה בלי מאזין.
  const sb = makeDomSandbox();
  const m = new sb.window.StickyNotesManager('abc123');

  const saved = [];
  m._queueSave = (el, fragment) => { saved.push(fragment); };
  m._flushFor = async () => {};

  const el = sb.document.createElement('div');
  el.dataset.noteId = 'n1';
  m.notes.set('n1', { el, data: { color: 'green_light' } });

  m._openColorModal(el);

  const modal = sb.document.body.querySelector('.sticky-color-modal');
  eq(!!modal, true, 'המודאל נוסף ל-body');
  eq(!!modal.querySelector('.sticky-color-backdrop'), true, 'יש רקע לסגירה');
  eq(!!modal.querySelector('.sticky-color-close'), true, 'יש כפתור סגירה');

  const swatches = modal.querySelectorAll('.sticky-color-swatch');
  eq(swatches.length, 8, 'עיגול לכל צבע בפלטה');
  eq(swatches.map(s => s.getAttribute('data-color-id')).join(','),
     'yellow,yellow_light,ivory,green_light,orange_light,blue_light,purple_light,pink_light',
     'בסדר של הפלטה, והצהוב הקיים ראשון כי הוא ברירת המחדל');
  // הצבע יושב ב-style ולא במחלקה — כלל CSS לכל גוון היה מקור שני,
  // וצבע נוסף היה יוצא עיגול לבן.
  eq(swatches[0].style.backgroundColor, '#ffffcc', 'העיגול נצבע בגוון עצמו');
  // התווית ב-textContent ולא כמחרוזת HTML.
  eq(swatches[0].querySelector('.sticky-color-label').textContent, 'צהוב');

  // **הצבע הנוכחי נקרא מהרשומה.** ``style.backgroundColor`` מוחזר
  // מדפדפן אמיתי כ-``rgb(...)``, ולכן השוואה מולו הייתה משאירה כל
  // עיגול לא מסומן — מצב שנראה תקין לגמרי עד שבודקים.
  const active = swatches.filter(s => s.getAttribute('aria-pressed') === 'true');
  eq(active.length, 1, 'בדיוק אחד מסומן');
  eq(active[0].getAttribute('data-color-id'), 'green_light', 'המסומן הוא הצבע השמור');

  swatches.find(s => s.getAttribute('data-color-id') === 'pink_light').__fire('click');
  eq(saved.length, 1, 'יצאה כתיבה אחת');
  eq(saved[0].color, 'pink_light', '**המזהה** נשמר, ולא ה-hex');
  eq(el.style.backgroundColor, '#ffdbdf', 'והפתק נצבע ב-hex שנגזר ממנו');
  eq(sb.document.body.querySelector('.sticky-color-modal'), null, 'המודאל נסגר אחרי הבחירה');
});

check('בחירת צבע מעדכנת את הרשומה מיד — פתיחה חוזרת מסמנת את החדש', () => {
  // **הרשומה מתעדכנת בתוך ``_queueSave``, סינכרונית**, דרך
  // ``_syncEntryFromFragment``. לכן ``_applyNoteColor`` אינה צריכה לכתוב
  // אותה בעצמה — וכתיבה נוספת שם הייתה מקום שני שיודע את הצבע.
  //
  // מה ששובר את זה הוא הסרת הסנכרון מ-``_queueSave``, ואז הבורר היה
  // נפתח בפעם השנייה ומסמן את הצבע **הקודם** — פער שנראה כמו "הבחירה
  // לא נשמרה" בזמן שהיא דווקא כן.
  const sb = makeDomSandbox();
  const m = new sb.window.StickyNotesManager('abc123');
  m._flushFor = async () => {};

  const el = sb.document.createElement('div');
  el.dataset.noteId = 'n1';
  m.notes.set('n1', { el, data: { color: 'yellow' } });

  m._openColorModal(el);
  sb.document.body.querySelectorAll('.sticky-color-swatch')
    .find(s => s.getAttribute('data-color-id') === 'blue_light').__fire('click');

  eq(m.notes.get('n1').data.color, 'blue_light', 'הרשומה עודכנה מיד, בלי להמתין לרשת');

  m._openColorModal(el);
  const active = sb.document.body.querySelectorAll('.sticky-color-swatch')
    .filter(s => s.getAttribute('aria-pressed') === 'true');
  eq(active.length, 1, 'בדיוק אחד מסומן בפתיחה החוזרת');
  eq(active[0].getAttribute('data-color-id'), 'blue_light', 'והוא הצבע שנבחר');
});

check('זריקת הצבע: רק בחירה בבורר מניעה אותה, ורק כשהצבע משתנה', () => {
  // "נצבע מחדש" (``.fx-paint``) במילון התנועה של המשתמש הוא צבע שהמשתמש בחר ברגע זה — "רק בתגובה ללחיצה: לא בטעינת
  // העמוד, ולא כשהצבע השתנה ממכשיר אחר". לכן המאזין של המשבצת הוא המקום היחיד שקורא להכנה (``preparePaintThrow``),
  // וצבע מרחוק (``_applyRemoteColor``) מתחלף בשקט. החלק הראשון דרך הממשק: בחירה בצבע שכבר יש לפתק אינה מכינה כלום,
  // ובחירה בצבע אחר מכינה פעם אחת, על הפתק שהבורר שלו פתוח. ההכנה עצמה סגורה בקובץ המשותף, ולכן סופרים את השאלה
  // הראשונה שלה — ``AnimUtils.canAnimate`` על הפתק — וגם הצבע הישן והחדש שלה נבדקים שם, בשאלה. החלק השני סורק את
  // המקור: נופל על קריאה נוספת, להכנה או לבורר.
  const sb = makeDomSandbox();
  const m = new sb.window.StickyNotesManager('abc123');
  m._queueSave = () => {};
  m._flushFor = async () => {};
  const prepared = [];
  sb.window.AnimUtils = {
    MOTION: { notePaint: {} },
    canAnimate: (node) => { prepared.push(node); return false; },
  };
  const el = sb.document.createElement('div');
  el.dataset.noteId = 'n1';
  m.notes.set('n1', { el, data: { color: 'green_light' } });
  const pick = (id) => {
    m._openColorModal(el);
    sb.document.body.querySelectorAll('.sticky-color-swatch').find(s => s.getAttribute('data-color-id') === id).__fire('click');
  };
  pick('green_light');
  eq(prepared.length, 0, 'הצבע שכבר יש לפתק — בלי הכנה');
  pick('pink_light');
  eq(prepared.length === 1 && prepared[0] === el, true, 'צבע אחר — הכנה אחת, על הפתק הזה');
  // **"כבר יש לפתק" נשאל ברגע הבחירה, ולא בפתיחה:** הצבע התחלף ממכשיר אחר כשהחלון פתוח, והגולש בוחר את הצבע שהיה בפתיחה.
  m._openColorModal(el);
  const swatch = (id) => sb.document.body.querySelectorAll('.sticky-color-swatch').find(s => s.getAttribute('data-color-id') === id);
  const atOpening = swatch('green_light');
  eq(atOpening.getAttribute('aria-pressed'), 'true', 'בקרה: בפתיחה זה היה הצבע של הפתק');
  m.notes.get('n1').data.color = 'pink_light';
  atOpening.__fire('click');
  eq(prepared.length, 2, 'הצבע שעל המסך באמת משתנה, ולכן התנועה רצה');

  // ההגדרה של הפונקציה היא ההופעה השנייה של השם עם סוגר, ולכן נספרות רק קריאות.
  const calls = (src, name) => (src.replace(new RegExp(`function ${name}\\(`, 'g'), '').match(new RegExp(`\\b${name}\\(`, 'g')) || []).length;
  const paper = fs.readFileSync(NOTE_PAPER_PATH, 'utf8');
  eq(calls(paper, 'preparePaintThrow'), 1, 'קריאה אחת להכנה בקובץ המשותף');
  const call = paper.indexOf(': preparePaintThrow(');
  const picker = paper.indexOf('  function openColorPicker(');
  const next = paper.indexOf('\n  function preparePaintThrow(', picker);
  eq(picker >= 0 && picker < call && call < next, true, 'והיא בתוך הבורר');
  // ומי פותח את הבורר: 🎨 בפתק, דרך ``_openColorModal``, ו-🎨 בעמוד הבית. צבע מרחוק אינו ביניהם.
  const src = fs.readFileSync(MODULE_PATH, 'utf8');
  eq(calls(src, 'openColorPicker'), 1, 'קריאה אחת לבורר ב-sticky-notes.js');
  const open = src.indexOf('openColorPicker({');
  const owner = src.indexOf('    _openColorModal(el){');
  eq(owner >= 0 && owner < open && open < src.indexOf('\n    _applyNoteColor(el, colorId){', owner), true, 'והיא ב-_openColorModal');
});

check('פתק בצבע legacy פותח בורר בלי שום עיגול מסומן', () => {
  // ``''`` אינו כשל — הוא התשובה הנכונה ל"הצבע הזה אינו בפלטה". עיגול
  // שהיה מסומן כאן היה אומר למשתמש שהפתק בצבע שהוא אינו בו.
  const sb = makeDomSandbox();
  const m = new sb.window.StickyNotesManager('abc123');
  m._queueSave = () => {}; m._flushFor = async () => {};

  const el = sb.document.createElement('div');
  el.dataset.noteId = 'n1';
  m.notes.set('n1', { el, data: { color: '#123456' } });
  m._openColorModal(el);

  const swatches = sb.document.body.querySelectorAll('.sticky-color-swatch');
  eq(swatches.length, 8, 'הפלטה עדיין מוצגת במלואה');
  eq(swatches.filter(s => s.getAttribute('aria-pressed') === 'true').length, 0,
     'אף עיגול אינו מסומן');
});

check('פתק של משתמש קיים מסמן את הצהוב הקיים, ולא גוון אחר', () => {
  // השרת מחזיר ``color`` כ-hex, ופתק שנוצר ברגע זה נושא עדיין מזהה.
  // פונקציה שידעה רק אחת מהצורות הייתה נכונה במחצית מהמקרים, והבורר
  // היה נראה ריק בדיוק אחרי רענון עמוד.
  //
  // **וזה הצהוב הקיים ולא ``yellow_light``.** הם שני גוונים נפרדים
  // בפלטה; סימון העיגול השני על פתק קיים היה אומר למשתמש שהפתק בצבע
  // שהוא אינו בו, ולחיצה עליו הייתה נראית כמו "לא קרה כלום" בזמן
  // שהגוון דווקא זז.
  const sb = makeDomSandbox();
  const m = new sb.window.StickyNotesManager('abc123');
  m._queueSave = () => {}; m._flushFor = async () => {};

  const el = sb.document.createElement('div');
  el.dataset.noteId = 'n1';
  // ``#FFFFCC`` — ברירת המחדל, כפי שהיא יושבת אצל משתמש קיים.
  m.notes.set('n1', { el, data: { color: '#FFFFCC' } });
  m._openColorModal(el);

  const active = sb.document.body.querySelectorAll('.sticky-color-swatch')
    .filter(s => s.getAttribute('aria-pressed') === 'true');
  eq(active.length, 1, 'הצבע הקיים מזוהה');
  eq(active[0].getAttribute('data-color-id'), 'yellow');
});

// ---------- חיפוש בתוך פתק ----------
//
// **מה נבדק כאן ומה בדפדפן.** בסנדבוקס אין ``TreeWalker`` ואין
// ``childNodes``, ולכן ההדגשה עצמה, הגלילה והמיקום של התיבה נבדקים
// ב-``tests/test_sticky_note_search_browser.py``. כאן — ההחלטות שאינן תלויות
// ב-DOM אמיתי, ושחייבות לרוץ גם ב-CI, שם אין דפדפן ובדיקות הדפדפן מדולגות.

check('חיפוש: תנאי מקדים — מודול ההדגשה נטען בסנדבוקס', () => {
  // בלעדיו כל פתק היה "מושבת כי המודול חסר", וכל טענה על הכרעות הכפתור
  // שלמטה הייתה בודקת את מסלול היעדר-היכולת במקום את הכלל.
  eq(typeof sandbox.window.TextHighlight, 'object', 'window.TextHighlight');
});

check('חיפוש: בזמן חיפוש לחיצה רגילה אינה נכנסת לעריכה, ו-Enter כן', () => {
  // **הכרעה של המשתמש.** לחיצות בטעות על התצוגה קורות הרבה, וכל אחת
  // מהן הייתה מעלימה את ההדגשה באמצע חיפוש. מקלדת נשארת עם Enter, כי
  // אין לה לחיצה ממושכת.
  const parts = renderRegistered(mdMgr, 'srch-gate', '- [ ] אחת\n- [ ] שתיים');
  const row = parts.view.querySelectorAll('.sticky-task-line')[1];
  parts.entry.search = { open: true };
  FakeEl.focused = null;
  eq(mdMgr._enterEditFromView(parts.el, { type: 'click', target: row }), false, 'קליק לא נכנס');
  eq(FakeEl.focused, null, 'וה-textarea לא קיבל פוקוס');
  const ev = keyEvent('Enter', row);
  ev.type = 'keydown';
  mdMgr._viewKeydown(parts.el, ev);
  eq(FakeEl.focused, parts.ta, 'Enter נכנס לעריכה');
  // וכשהחיפוש סגור — לחיצה רגילה נכנסת, כמו תמיד.
  parts.entry.search = null;
  mdMgr._syncTaskView(parts.el);
  FakeEl.focused = null;
  const again = parts.view.querySelectorAll('.sticky-task-line')[1];
  eq(mdMgr._enterEditFromView(parts.el, { type: 'click', target: again }), true, 'בלי חיפוש — נכנס');
});

check('חיפוש: פקד בתצוגה הוא פקד גם בזמן חיפוש', () => {
  // ``_isViewControl`` היא התשובה היחידה, לקליק ולחיצה ממושכת כאחד.
  const parts = renderRegistered(mdMgr, 'srch-ctl', '- [ ] משימה\n[קישור](https://example.com)');
  const box = parts.view.querySelector('.sticky-task-box');
  const link = parts.view.querySelector('a.sticky-md-link');
  eq(mdMgr._isViewControl(box), true, 'תיבת סימון');
  eq(mdMgr._isViewControl(link), true, 'קישור');
  eq(mdMgr._isViewControl(parts.view.querySelectorAll('.sticky-task-line')[0]), false, 'שורה רגילה אינה פקד');
});

check('חיפוש: סיבת ההשבתה — פתק רגיל, ממוזער, ומודול חסר', () => {
  const md = renderRegistered(mdMgr, 'srch-why-md', '# כותרת\nטקסט');
  eq(mdMgr._searchUnavailableReason(md.el), '', 'פתק מעוצב — זמין');
  const plain = renderRegistered(mdMgr, 'srch-why-plain', 'טקסט רגיל בלבד');
  eq(/טקסט רגיל/.test(mdMgr._searchUnavailableReason(plain.el)), true, 'פתק רגיל — מושבת עם הסבר');
  // **גם בזמן עריכה** — הכפתור שואל אם לפתק יש תצוגה, לא אם היא גלויה כרגע.
  mdMgr._syncTaskView(md.el, { editing: true });
  eq(mdMgr._searchUnavailableReason(md.el), '', 'פתק מעוצב בעריכה — עדיין זמין');
  md.el.classList.add('is-minimized');
  eq(/ממוזער/.test(mdMgr._searchUnavailableReason(md.el)), true, 'ממוזער');
  md.el.classList.remove('is-minimized');
  const saved = sandbox.window.TextHighlight;
  const savedWarn = sandbox.console.warn;
  const warnings = [];
  const fresh = new StickyNotesManager({ board: 'srch-why-missing' });
  const other = registerNote(fresh, 'srch-why-missing', '# כותרת');
  fresh._syncTaskView(other.el);
  try {
    sandbox.window.TextHighlight = undefined;
    sandbox.console = Object.assign({}, sandbox.console, { warn: (...a) => warnings.push(a.join(' ')) });
    eq(/אינו זמין/.test(fresh._searchUnavailableReason(other.el)), true, 'מודול חסר');
    fresh._searchUnavailableReason(other.el);
    // היעדר קבוע לכל חיי העמוד: אזהרה אחת, ולא אחת לכל פתק ולכל סנכרון.
    eq(warnings.filter((w) => w.includes('text-highlight.js')).length, 1, 'אזהרה אחת');
  } finally {
    sandbox.window.TextHighlight = saved;
    sandbox.console = Object.assign({}, sandbox.console, { warn: savedWarn });
  }
});

check('חיפוש: טקסט שהמנוע מייצר מסומן, וטקסט שנכתב לא', () => {
  // **ההכרעה:** חיפוש "הערה" שמוצא מילה שלא כתובה בפתק מבלבל, והוא גם
  // אינו מה שחיפוש הפתקים בשרת מוצא.
  const has = (node) => !!node && node._classes.has('sticky-md-generated');
  const { view } = renderMd(mdMgr,
    '::: note\nגוף\n:::\n::: tip כותרת שלי\nגוף\n:::\n::: details\nגוף\n:::\n::: details משלי\nגוף\n:::\n- פריט\n1. ממוספר');
  const labels = view.querySelectorAll('.sticky-md-alert-label');
  eq(labels.map(has).join(','), 'true,false', 'תווית ברירת מחדל — כן; כותרת מותאמת — לא');
  const summaries = detailsBoxes(view).map(summaryOf);
  eq(summaries.map(has).join(','), 'true,false', 'כותרת ברירת מחדל של details — כן; מותאמת — לא');
  const bullets = view.querySelectorAll('.sticky-md-bullet');
  eq(bullets.map(has).join(','), 'true,false', 'תבליט — כן; המספר שהוקלד — לא');
});

check('חיפוש: בלוק שהחיפוש פתח אינו נכנס לזיכרון הפתיחה', () => {
  // **הכרעה של המשתמש.** בלוק שנפתח כדי להראות התאמה נסגר חזרה כשהחיפוש
  // נסגר, ואינו נשאר פתוח לעריכות הבאות.
  const parts = renderRegistered(mdMgr, 'srch-mem',
    'לפני\n::: details א\nגוף\n:::\n::: details ב\nגוף\n:::');
  const boxes = detailsBoxes(parts.view);
  boxes[0].open = true;            // נפתח על ידי החיפוש
  boxes[1].open = true;            // נפתח על ידי המשתמש
  parts.entry.search = { open: true, openedDetails: new Set([0]) };
  mdMgr._syncTaskView(parts.el, { editing: true });
  eq([...parts.entry.detailsOpen].join(','), '1', 'רק מה שהמשתמש פתח נזכר');
  eq(parts.entry.search.openedDetails.has(0), true, 'ומה שהחיפוש פתח נשאר שלו');
});

check('חיפוש: בלוק שהחיפוש פתח והמשתמש סגר חוזר להיות של המשתמש', () => {
  const parts = renderRegistered(mdMgr, 'srch-mem-2', '::: details א\nגוף\n:::');
  parts.entry.search = { open: true, openedDetails: new Set([0]) };
  detailsBoxes(parts.view)[0].open = false;   // המשתמש סגר
  mdMgr._syncTaskView(parts.el, { editing: true });
  eq(parts.entry.search.openedDetails.size, 0, 'יצא מרשימת החיפוש');
  eq(parts.entry.detailsOpen.size, 0, 'ואינו בזיכרון');
});

check('חיפוש: פתק שאיבד את המבנה סוגר את החיפוש, ועריכה רק משהה אותו', () => {
  const parts = renderRegistered(mdMgr, 'srch-plain', '# כותרת\nמילה');
  parts.entry.search = { open: true, openedDetails: new Set(), ui: null, term: 'מילה', paused: false };
  mdMgr._syncTaskView(parts.el, { editing: true });
  eq(!!parts.entry.search && parts.entry.search.paused, true, 'בעריכה — מושהה ולא נסגר');
  parts.ta.value = 'טקסט רגיל';
  mdMgr._syncTaskView(parts.el);
  eq(parts.entry.search, null, 'בלי מבנה — נסגר');
});

check('לחיצה ממושכת: קבוע אחד לכותרת ולתצוגה', () => {
  // **תשובה אחת לשאלה "מהי לחיצה ממושכת".** שני מספרים מקומיים היו
  // נסחפים זה מזה בתיקון הבא — בדיוק כמו שני העותקים של ההדגשה.
  const src = fs.readFileSync(MODULE_PATH, 'utf8');
  eq((src.match(/^\s*const LONG_PRESS_MS = \d+;/mg) || []).length, 1, 'מוגדר פעם אחת');
  eq((src.match(/^\s*const LONG_PRESS_SLOP_PX = \d+;/mg) || []).length, 1, 'והסף — פעם אחת');
  eq(/Math\.abs\([^)]*\) > 6\b/.test(src), false, 'אין עוד 6 מוקלד בבדיקת התזוזה');
});

// ---------- העתקת מזהה הפתק ----------
//
// כפתור המזהה (``.sticky-note-copy-id``) מעתיק את מזהה הפתק — מה
// ש-``codekeeper_get_note`` מקבל. הקליפבורד
// עצמו, והחיווי כפי שהוא נראה, נבדקים בדפדפן ב-
// ``tests/test_sticky_note_copy_id_browser.py``; כאן ננעל מה נשלח להעתקה ומתי.

/** מזהה בצורה שהשרת שולח: ``str`` של ``ObjectId``. */
const SAVED_ID = '6ad28b63a89ec90949f8f09e';

/**
 * סנדבוקס משלו, עם ה-DOM המדומה של ``FakeEl``. משלו ולא ``fileMgr`` המשותף:
 * הבדיקות כאן אסינכרוניות ומחליפות מתודות על המופע, ושתיים שרצות במקביל על
 * אותו מופע היו מחליפות זו לזו את הרשמים.
 */
function fakeDomSandbox(opts) {
  const sb = makeSandbox(opts);
  sb.document.createElement = (tag) => new FakeEl(tag);
  sb.document.createElementNS = (_ns, tag) => new FakeEl(tag);
  sb.document.createTextNode = sandbox.document.createTextNode;
  return sb;
}

/** פתק שרונדר ב-``_renderNote``, עם רשמים במקום הקליפבורד ובמקום החיווי. */
function renderForCopyId(mgr, id) {
  mgr._renderNote({ id, content: 'תוכן', position: { x: 0, y: 0 } });
  const el = mgr.notes.get(id).el;
  const btn = el.querySelector('.sticky-note-copy-id');
  const copied = [];
  const flashes = [];
  mgr._copyText = async (t) => { copied.push(t); return true; };
  mgr._flashCopyResult = (_el, ok, target, failTitle) => { flashes.push({ ok, target, failTitle }); };
  // המאזין אינו מחזיר את ההבטחה של ההעתקה (כמו בדפדפן, שבו איש אינו
  // ממתין לו), ולכן ממתינים לסיבוב הבא של לולאת האירועים: ``_copyText``
  // המדומה נפתר מיד, וכל המשך ההעתקה רץ לפני הסיבוב הזה.
  const click = async () => {
    btn._listeners.click({ stopPropagation() {}, preventDefault() {} });
    await new Promise((resolve) => setTimeout(resolve, 0));
  };
  return { el, btn, copied, flashes, click };
}

check('מזהה: הכפתור בשורת השם מיד אחרי החיפוש, ומעתיק בדיוק את המזהה', async () => {
  // **בשורת השם ולא בשורת הפעולות — הכרעה של המשתמש.** שורת הפעולות אינה
  // נשברת, וכפתור נוסף בה היה דוחף כפתורים אל מחוץ לפתק צר (נמדד בכרומיום;
  // המספרים ב-``docs/dev/sticky_notes_extending_ui.rst``).
  const sb = fakeDomSandbox();
  const m = new sb.window.StickyNotesManager('copy-id-file');
  const { el, btn, copied, flashes, click } = renderForCopyId(m, SAVED_ID);
  const nameRow = el.querySelector('.sticky-note-drag').children.map((c) => c.className);
  const after = nameRow.findIndex((c) => c.includes('sticky-note-search-btn')) + 1;
  eq(nameRow[after], 'sticky-note-btn sticky-note-copy-id', `מיד אחרי החיפוש — ${nameRow.join(' | ')}`);
  eq(el.querySelector('.sticky-note-actions').querySelector('.sticky-note-copy-id'), null,
     'ולא בשורת הפעולות');
  eq(btn.getAttribute('type'), 'button', 'type=button');
  await click();
  eq(copied.length, 1, 'העתקה אחת');
  eq(copied[0], SAVED_ID, 'בדיוק המזהה, בלי שום תוספת');
  eq(flashes.length, 1, 'חיווי אחד');
  eq(flashes[0].ok, true, 'הצלחה');
  eq(flashes[0].target, btn, 'החיווי על כפתור המזהה עצמו, ולא על ⧉');
});

check('שורת השם: העיפרון נבנה צמוד לשדה השם, וכל כפתור אחר לפניו', () => {
  // נופל כשכפתור חדש נכנס בין העיפרון לשם — כך החיפוש והמזהה הרחיקו אותו
  // ממה שהוא עורך, אחד בכל פעם. החותמת "הוחלט בלעדיך" אינה כאן: היא לא
  // נבנית עם השורה אלא נכנסת אליה כשהיא דולקת (``_stampTitleButton``).
  const sb = fakeDomSandbox();
  const m = new sb.window.StickyNotesManager('name-row-file');
  m._renderNote({ id: SAVED_ID, content: 'תוכן', position: { x: 0, y: 0 } });
  const nameRow = m.notes.get(SAVED_ID).el.querySelector('.sticky-note-drag').children.map((c) => c.className);
  const after = nameRow.findIndex((c) => c.includes('sticky-note-edit-title')) + 1;
  eq(nameRow[after], 'sticky-note-title', `מיד אחרי העיפרון — ${nameRow.join(' | ')}`);
});

check('מזהה: נקרא ברגע הלחיצה, ולא כשהכפתור נבנה', async () => {
  // נופל אם המזהה נלכד בבנייה (``note.id`` בסגור של המאזין): אז מועתק
  // המזהה שהפתק נשא כשרונדר, ולא זה שהוא נושא עכשיו.
  const sb = fakeDomSandbox();
  const m = new sb.window.StickyNotesManager('copy-id-file');
  const { el, copied, click } = renderForCopyId(m, SAVED_ID);
  const later = '6ad29310a89ec90949f8f13f';
  el.dataset.noteId = later;
  await click();
  eq(copied[0], later, 'המזהה שהפתק נושא ברגע הלחיצה');
});

check('מזהה: מזהה שהשרת לא נתן אינו מועתק — "הפתק עוד לא נשמר"', async () => {
  const sb = fakeDomSandbox();
  const m = new sb.window.StickyNotesManager('copy-id-file');
  const { el, btn, copied, flashes, click } = renderForCopyId(m, SAVED_ID);
  const notSaved = ['', 'undefined', 'tmp-1', SAVED_ID.slice(1), `${SAVED_ID}a`,
                    `g${SAVED_ID.slice(1)}`, ` ${SAVED_ID.slice(1)}`, `${SAVED_ID.slice(0, 12)} ${SAVED_ID.slice(13)}`];
  for (const id of notSaved) {
    el.dataset.noteId = id;
    await click();
  }
  eq(copied.length, 0, 'אף אחד מהם לא הועתק');
  eq(flashes.length, notSaved.length, 'חיווי על כל לחיצה');
  eq(flashes.every((f) => f.ok === false && f.failTitle === 'הפתק עוד לא נשמר' && f.target === btn), true,
     'כשל, עם ההסבר, על כפתור המזהה');
  // אותיות גדולות — ``ObjectId`` מקבל גם אותן, ולכן גם הכפתור.
  el.dataset.noteId = SAVED_ID.toUpperCase();
  await click();
  eq(copied[0], SAVED_ID.toUpperCase(), 'אותיות גדולות מועתקות');
});

check('מזהה: הכלל זהה לזה של ``card-preview.js`` — שני עותקים, ובדיקה אחת שמצליבה', () => {
  // ``isSavedNoteId`` ו-``OBJECT_ID_RE`` עונים על אותה שאלה — "האם זה מזהה
  // מונגו כפי שהשרת שולח" — בשני מודולים שאינם חולקים קוד. עותק שני מותר
  // רק כשיש מה שיצעק כשהם נפרדים (amir-bug-patterns, R6).
  const literal = (file, name) => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'webapp', 'static', 'js', file), 'utf8');
    const m = src.match(new RegExp(`const ${name} = (/[^\\n]+/[a-z]*);`));
    return m ? m[1] : null;
  };
  const notes = literal('sticky-notes.js', 'SAVED_NOTE_ID_RE');
  eq(notes !== null, true, 'בקרה: הכלל נמצא ב-sticky-notes.js');
  eq(notes, literal('card-preview.js', 'OBJECT_ID_RE'), 'אותו ביטוי, אותם דגלים');
});

check('תיעוד: עמוד המשתמש מציג את האייקון שכפתור המזהה נבנה איתו', () => {
  // אותו נימוק כמו בבדיקות התיעוד על סוגי האלרט: האייקון בעמוד המשתמש אינו
  // נגזר מהקוד, כי משתמש צריך לזהות את הכפתור בעין — ולכן רק שם הוא יכול
  // להיסחף. כשהאייקון מתחלף (🆔 ← #, 16.10.2026), הבדיקה הזו היא מה שמפיל
  // עמוד שלא עודכן. האייקון נקרא מהכפתור שרונדר, ולא מהמקור כמחרוזת.
  const doc = fs.readFileSync(
    path.join(__dirname, '..', 'docs', 'user', 'sticky_notes.rst'), 'utf8');
  const line = doc.split('\n').find((l) => l.startsWith('**העתקת המזהה**'));
  eq(!!line, true, 'נמצאה פסקת העתקת המזהה בעמוד המשתמש');
  const m = /^\*\*העתקת המזהה\*\* \(``([^`]+)``\)/.exec(line);
  eq(!!m, true, 'האייקון כתוב בפסקה בסוגריים, מיד אחרי השם');
  const sb = fakeDomSandbox();
  const mgr = new sb.window.StickyNotesManager('copy-id-file');
  const { btn } = renderForCopyId(mgr, SAVED_ID);
  eq(m[1], btn.textContent, 'האייקון בתיעוד זהה לזה שהכפתור נבנה איתו');
});

check('חיווי ההעתקה: לחיצה שנייה בזמן החיווי אינה נועלת את הודעת הכשל', () => {
  // נופל על הגרסה הקודמת: כל לחיצה לכדה את ה-``title`` של אותו רגע — אחרי
  // כשל, את הודעת הכשל עצמה — והטיימר של הלחיצה השנייה שחזר אותה. הטיימרים
  // מזויפים כאן, כדי שהבדיקה לא תחכה 1.8 שניות אמיתיות.
  const sb = makeSandbox();
  const m = new sb.window.StickyNotesManager('flash-file');
  const timers = [];
  sb.setTimeout = (fn) => { timers.push({ fn, cleared: false }); return timers.length; };
  sb.clearTimeout = (id) => { if (timers[id - 1]) timers[id - 1].cleared = true; };
  const btn = new FakeEl('button');
  btn.title = 'העתק את מזהה הפתק';
  m._flashCopyResult(null, false, btn, 'הפתק עוד לא נשמר');
  m._flashCopyResult(null, false, btn);
  eq(btn.title, 'ההעתקה נחסמה בדפדפן — סמנו והעתיקו ידנית', 'ההסבר של הלחיצה האחרונה');
  eq(btn.classList.contains('is-copy-fail'), true, 'מסומן ככשל');
  timers.filter((t) => !t.cleared).forEach((t) => t.fn());
  eq(btn.title, 'העתק את מזהה הפתק', 'ה-title המקורי חזר');
  eq(btn.classList.contains('is-copy-fail'), false, 'וחיווי הכשל ירד');

  // הצלחה אחרי כשל, בזמן החיווי: ההסבר של הכשל יורד מיד, והמחלקה מתחלפת.
  m._flashCopyResult(null, false, btn, 'הפתק עוד לא נשמר');
  m._flashCopyResult(null, true, btn);
  eq(btn.title, 'העתק את מזהה הפתק', 'בהצלחה — ה-title המקורי');
  eq(btn.classList.contains('is-copy-fail'), false, 'בלי חיווי הכשל שקדם לה');
  eq(btn.classList.contains('is-copy-done'), true, 'עם חיווי ההצלחה');
});

// ---------- גודל של פתק חדש ----------

/** ``createNote`` בסנדבוקס, עם מסך שנקבע מראש; מחזיר את מה שנשלח לשרת. */
async function newNoteSize({ innerWidth, matchMedia }) {
  const sb = makeSandbox();
  sb.window.innerWidth = innerWidth;
  sb.window.matchMedia = matchMedia;
  const m = new sb.window.StickyNotesManager({ board: 'new-note-size' });
  m._renderNote = () => {};   // נבדק כאן מה **נשלח**; הפריסה נמדדת בדפדפן
  let sent = null;
  sb.fetch = async (_url, opts) => {
    sent = JSON.parse(opts.body);
    return { json: async () => ({ ok: true, id: SAVED_ID }) };
  };
  await m.createNote();
  return sent && sent.size;
}

check('פתק חדש: במסך רחב גדול יותר וביחס של היום; בטלפון — הגודל לא השתנה', async () => {
  const queries = [];
  const media = (matches) => (q) => { queries.push(q); return { matches }; };
  const wide = await newNoteSize({ innerWidth: 1024, matchMedia: media(false) });
  const phone = await newNoteSize({ innerWidth: 1024, matchMedia: media(true) });
  eq(queries[0], '(max-width: 480px)', 'השאילתה שמכריעה "טלפון"');
  // הגודל בטלפון נשאר בהחלטה (תגובת המשתמש על הפתק, 16.10.2026).
  eq(`${phone.width}×${phone.height}`, '200×160', 'טלפון — כמו קודם');
  // היחס של הגודל הקודם, 260×200, נשמר בהחלטה; הגודל עצמו — מה שנבחר בעין.
  eq(wide.width * 200, wide.height * 260, `היחס 13:10 — ${wide.width}×${wide.height}`);
  eq(wide.width > 260, true, 'גדול מהקודם');
});

check('פתק חדש: בלי matchMedia מכריע רוחב החלון, ו-480 עצמו הוא טלפון', async () => {
  const atEdge = await newNoteSize({ innerWidth: 480, matchMedia: undefined });
  const past = await newNoteSize({ innerWidth: 481, matchMedia: undefined });
  eq(`${atEdge.width}×${atEdge.height}`, '200×160', '480 — טלפון');
  eq(past.width > 260, true, '481 — מסך רחב');
});

check('פתק בלי גודל שמור נפתח בגודל של היום — לא בגודל של פתק חדש', () => {
  // ההחלטה מהפתק: פתק שאין לו ``size`` אינו גדל עם ברירת המחדל החדשה. הגיבוי
  // בלקוח הוא ``NOTE_FALLBACK_*``, ולא ``NEW_NOTE_*``.
  const sb = fakeDomSandbox();
  const m = new sb.window.StickyNotesManager('no-size-file');
  m._renderNote({ id: 'no-size', content: '', position: { x: 0, y: 0 } });
  const intent = m._getSizeIntent(m.notes.get('no-size').el);
  eq(`${intent.width}×${intent.height}`, '260×200', 'הכוונה שנקבעה ברינדור');
});

// ---------- קדמת הערימה ----------
//
// הכלל: הפתק שהמשתמש יצר או נגע בו אחרון יושב מעל כל השאר (``_raiseToFront``).
// כאן ננעלים ההיגיון והחיווט — באיזה ערך פתק עולה, ומי מעלה אותו. מה מצויר מעל
// מה בנקודת החפיפה נמדד בכרומיום: פתק חדש ב-``tests/test_note_threads_browser.py``,
// ולחיצה וגרירה ב-``tests/test_repo_notes_browser.py``. שניהם אינם רצים ב-CI.

/** ה-``z-index`` שהכלל ``.sticky-note`` ב-``sticky-notes.css`` נותן לכל הפתקים. */
function cssNoteZ() {
  const css = fs.readFileSync(
    path.join(__dirname, '..', 'webapp', 'static', 'css', 'sticky-notes.css'), 'utf8')
    .replace(/\/\*[\s\S]*?\*\//g, '');
  const found = [];
  for (const rule of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    if (rule[1].trim() !== '.sticky-note') continue;
    const z = rule[2].match(/(?:^|;)\s*z-index\s*:\s*(\d+)/);
    if (z) found.push(Number(z[1]));
  }
  eq(found.length, 1, 'כללי z-index על .sticky-note ב-sticky-notes.css');
  return found[0];
}

/**
 * מנהל לוח בסנדבוקס עם DOM מדומה, ופתקים שרונדרו ב-``_renderNote``.
 *
 * **מחכים ל-``_init`` לפני הרינדור.** הוא טוען את הפתקים מהשרת ומנקה קודם את
 * המשטח (``_clearAllNotes``), ובבדיקה שממתינה למשהו הניקוי הזה היה נוחת באמצעה
 * ומוחק את הפתקים שלה.
 */
async function stackOf(...ids) {
  const sb = fakeDomSandbox();
  const m = new sb.window.StickyNotesManager({ board: 'stack' });
  await new Promise((resolve) => setTimeout(resolve, 0));
  const els = ids.map((id) => {
    m._renderNote({ id, content: '', position: { x: 0, y: 0 } });
    return m.notes.get(id).el;
  });
  return { sb, m, els };
}

const zOf = (el) => Number(el.style.zIndex);

check('קדמת הערימה: הפתק הראשון שמועלה מקבל את ה-z-index של .sticky-note ועוד אחד', async () => {
  // נופל כשהבסיס ב-JS (``NOTE_BASE_Z``) נסחף מה-CSS: בסיס נמוך ממנו היה מוריד פתק
  // שהועלה אל מתחת לפתקים שלא נגעו בהם.
  const { m, els: [a, b] } = await stackOf('a', 'b');
  m._raiseToFront(a);
  eq(a.style.zIndex, String(cssNoteZ() + 1), 'הפתק שהועלה');
  eq(b.style.zIndex, undefined, 'ופתק שלא נגעו בו נשאר עם הערך של ה-CSS');
});

check('קדמת הערימה: הסדר הוא סדר הנגיעות', async () => {
  // נבדק אחרי כל נגיעה ולא רק בסוף: ברצף A, B, A בלבד, תור שמכניס את הנגיעה
  // החדשה לתחתיתו היה עובר — A כבר למעלה בנגיעה השלישית, ולא זז.
  const { m, els: [a, b] } = await stackOf('a', 'b');
  m._raiseToFront(a);
  m._raiseToFront(b);
  eq(zOf(b) > zOf(a), true, `B נגעו בו אחרון — ${zOf(b)} מול ${zOf(a)}`);
  eq(zOf(a) > cssNoteZ(), true, 'וגם A, שנגעו בו קודם, מעל פתק שלא נגעו בו');
  m._raiseToFront(a);
  eq(zOf(a) > zOf(b), true, `ועכשיו A — ${zOf(a)} מול ${zOf(b)}`);
});

check('קדמת הערימה: נגיעה בפתק שכבר למעלה אינה משנה דבר', async () => {
  const { m, els: [a, b] } = await stackOf('a', 'b');
  m._raiseToFront(a);
  m._raiseToFront(b);
  const before = [a.style.zIndex, b.style.zIndex];
  for (let i = 0; i < 5; i += 1) m._raiseToFront(b);
  eq([a.style.zIndex, b.style.zIndex].join(), before.join(), 'הערכים');
});

check('קדמת הערימה: הערך העליון הוא הבסיס ועוד מספר הפתקים שהועלו — לא מספר הנגיעות', async () => {
  // נופל על הצורה הקודמת של ``_raiseToFront``: מונה שעולה באחד בכל העלאה עבר בתוך
  // כמה עשרות נגיעות את ה-``z-index`` של ``.sticky-note-fab``, והפתק כיסה את הכפתור.
  const { m, els } = await stackOf('a', 'b', 'c');
  for (let i = 0; i < 100; i += 1) m._raiseToFront(els[i % els.length]);
  const zs = els.map(zOf);
  eq(Math.max(...zs), cssNoteZ() + els.length, `הערך העליון — ${zs.join(', ')}`);
  eq(new Set(zs).size, els.length, 'ולכל פתק ערך משלו');
});

check('קדמת הערימה: פתק שנמחק יוצא מהתור', async () => {
  const { sb, m, els: [a, b, c] } = await stackOf('a', 'b', 'c');
  m._raiseToFront(a);
  m._raiseToFront(b);
  m._raiseToFront(c);
  // תשובה בצורה של ``Response`` אמיתי — ``ok`` ו-``status``. ``_deleteNoteEl`` מוריד פתק
  // מהמסך רק כשהשרת אישר, והפייק ברירת המחדל של הסנדבוקס אינו נושא אותם.
  sb.fetch = async () => ({ ok: true, status: 200, json: async () => ({ ok: true }) });
  await m._deleteNoteEl(b);
  m._raiseToFront(a);
  eq(`${zOf(c)},${zOf(a)}`, `${cssNoteZ() + 1},${cssNoteZ() + 2}`, 'C ואחריו A — בלי מקום שמור ל-B');
});

check('קדמת הערימה: pointerdown על הפתק מעלה אותו, בשלב הלכידה ובלי לעצור את האירוע', async () => {
  const { m, els: [a, b] } = await stackOf('a', 'b');
  m._raiseToFront(a);
  const stopped = [];
  b._listeners.pointerdown({
    stopPropagation() { stopped.push('stopPropagation'); },
    stopImmediatePropagation() { stopped.push('stopImmediatePropagation'); },
    preventDefault() { stopped.push('preventDefault'); },
  });
  eq(zOf(b) > zOf(a), true, `B עלה מעל A — ${zOf(b)} מול ${zOf(a)}`);
  eq(b._listenerOpts.pointerdown && b._listenerOpts.pointerdown.capture, true, 'נרשם בשלב הלכידה');
  eq(stopped.join(), '', 'המאזין לא עצר את האירוע ולא ביטל אותו');
});

check('קדמת הערימה: פתק חדש נפתח מעל פתק שהועלה', async () => {
  // A הועלה כמו בפתיחת שרשור. החדש נכנס אחרון ל-DOM, אבל זה לא מספיק מולו.
  const { sb, m, els: [a] } = await stackOf('a');
  m._raiseToFront(a);
  // תשובה בצורה של ``Response`` אמיתי, עם ``ok`` ו-``status``: ``createNote`` מכניס פתק רק כשהשרת אישר יצירה.
  sb.fetch = async () => ({ ok: true, status: 201, json: async () => ({ ok: true, id: 'fresh' }) });
  await m.createNote();
  const fresh = m.notes.get('fresh');
  eq(!!fresh, true, 'בקרה: הפתק החדש רונדר');
  eq(zOf(fresh.el) > zOf(a), true, `החדש מעל A — ${zOf(fresh.el)} מול ${zOf(a)}`);
});

// ---------- תפריט ⋮ ----------
//
// הכלל: הפעולות שהכי פחות שכיחות יושבות בתפריט ⋮, בסוף שורת הפעולות (``NOTE_MENU_ITEMS``).
// כאן ננעלים המבנה והחיווט — איפה ⋮ יושב, מה בתפריט, מתי הוא נסגר ולאן הפוקוס חוזר.
// הגאומטריה — כיוון הפתיחה, ההצמדה למסך, ומה מצויר מעל מה — רק בדפדפן:
// ``tests/test_sticky_note_menu_browser.py``, שאינו רץ ב-CI.

const keyEv = (key) => {
  const ev = { key, stopped: false, prevented: false };
  ev.stopPropagation = () => { ev.stopped = true; };
  ev.preventDefault = () => { ev.prevented = true; };
  return ev;
};
const clickEv = () => ({ stopPropagation() {}, preventDefault() {} });
/**
 * **הפריטים לפי המזהה שלהם (``data-menu-item``), ולא לפי הטקסט או המיקום.** לפריט שהאייקון שלו קובץ
 * (``iconFile`` — כמו "כלי MD" וההעברה ללוח) אין טקסט בכלל, ופריט חדש בראש הרשימה מזיז את כל המיקומים.
 */
const menuIds = (items) => items.map((i) => i.getAttribute('data-menu-item')).join(' ');
const menuItem = (items, id) => items.find((i) => i.getAttribute('data-menu-item') === id);

/** פתק לוח שרונדר ב-``_renderNote``, עם ⋮ שלו ו-``_openReminderModal`` שרושם במקום לפתוח חלון. */
async function menuNote(...ids) {
  const { sb, m, els } = await stackOf(...(ids.length ? ids : ['menu-note']));
  const opened = [];
  m._openReminderModal = (el) => { opened.push(el); };
  const more = (el) => el.querySelector('.sticky-note-more');
  const menuOf = (el) => el.querySelector('.sticky-note-menu');
  return { sb, m, els, el: els[0], opened, more, menuOf };
}

check('תפריט ⋮: הכפתור האחרון בשורת הפעולות, ו-🔔 כבר אינו בשורה', async () => {
  // **בסוף השורה — הכרעה של המשתמש**: בפתק צר הקצה של השורה נחתך (#3478), ומה שב-⋮ הוא
  // מה שאפשר לוותר עליו. נופל על הצורה הקודמת, שבה 🔔 ישב בשורה בין 📌 ל-💬.
  const { el, more } = await menuNote();
  const row = el.querySelector('.sticky-note-actions').children.map((c) => c.textContent);
  eq(row[row.length - 1], '⋮', `האחרון בשורה — ${row.join(' ')}`);
  eq(row.includes('🔔'), false, `🔔 אינו בשורה — ${row.join(' ')}`);
  eq(row.join(' '), '📌 💬 ↶ ⧉ 🎨 — × ⋮', 'סדר השורה');
  const btn = more(el);
  eq(btn.getAttribute('type'), 'button', 'type=button');
  eq(btn.getAttribute('aria-haspopup'), 'menu', 'aria-haspopup=menu');
  eq(btn.getAttribute('aria-expanded'), 'false', 'aria-expanded=false לפני פתיחה');
  eq(!!btn.getAttribute('aria-label'), true, 'יש שם נגיש');
});

check('תפריט ⋮: נפתח כילד של הפתק, עם כלי MD, 🔔 ו-🗃️ כפריטים, ו-🔔 פותח את חלון התזכורת', async () => {
  const { el, opened, more, menuOf } = await menuNote();
  eq(menuOf(el), null, 'בקרה: אין תפריט לפני הלחיצה');
  more(el)._listeners.click(clickEv());
  const menu = menuOf(el);
  eq(!!menu, true, 'התפריט נפתח');
  eq(menu.parentNode, el, 'ילד ישיר של הפתק');
  eq(menu.classList.contains('sticky-note-outside'), true, 'מסומן sticky-note-outside — יוצא מהפתק הממוזער');
  eq(el.classList.contains('is-unclipped'), true, 'והפתק מפסיק לחתוך');
  eq(menu.getAttribute('role'), 'menu', 'role=menu');
  eq(more(el).getAttribute('aria-expanded'), 'true', 'aria-expanded=true');
  const items = menu.querySelectorAll('.sticky-note-menu-item');
  eq(menuIds(items), 'md-tools reminder archive', 'הפריטים — כלי MD ראשון (הכרעה של המשתמש)');
  const reminder = menuItem(items, 'reminder');
  eq(menuItem(items, 'archive').getAttribute('aria-label'), 'העבר לארכיון', 'השם הנגיש של 🗃️');
  eq(reminder.textContent, '🔔', 'האייקון של התזכורת הוא תו');
  eq(reminder.getAttribute('role'), 'menuitem', 'role=menuitem');
  eq(reminder.getAttribute('title'), 'קבע תזכורת', 'title');
  eq(reminder.getAttribute('aria-label'), 'קבע תזכורת', 'aria-label');
  eq(FakeEl.focused, items[0], 'הפוקוס על הפריט הראשון');
  reminder._listeners.click(clickEv());
  eq(opened.length, 1, 'חלון התזכורת נפתח פעם אחת');
  eq(opened[0], el, 'לפתק הזה');
  eq(menuOf(el), null, 'והתפריט נסגר');
  eq(more(el).getAttribute('aria-expanded'), 'false', 'aria-expanded חזר ל-false');
  eq(el.classList.contains('is-unclipped'), false, 'והפתק חותך שוב');
});

check('תפריט ⋮: לחיצה שנייה על ⋮ סוגרת ומחזירה את הפוקוס אליו', async () => {
  const { el, opened, more, menuOf } = await menuNote();
  more(el)._listeners.click(clickEv());
  more(el)._listeners.click(clickEv());
  eq(menuOf(el), null, 'נסגר');
  eq(FakeEl.focused, more(el), 'הפוקוס חזר ל-⋮');
  eq(opened.length, 0, 'ושום פעולה לא רצה');
});

check('תפריט ⋮: Escape סוגר ומחזיר את הפוקוס; חיצים עוברים בין הפריטים; המקשים אינם מבעבעים', async () => {
  const { el, more, menuOf } = await menuNote();
  more(el)._listeners.click(clickEv());
  const menu = menuOf(el);
  const items = menu.querySelectorAll('.sticky-note-menu-item');
  FakeEl.focused = null;
  const down = keyEv('ArrowDown');
  menu._listeners.keydown(down);
  eq(FakeEl.focused, items[0], 'ArrowDown מפוקוס חיצוני — לפריט הראשון');
  eq(down.prevented, true, 'ArrowDown מבוטל — לא גולל את העמוד');
  eq(down.stopped, true, 'ואינו מבעבע');
  const keyup = keyEv('Escape');
  menu._listeners.keyup(keyup);
  eq(keyup.stopped, true, 'keyup אינו מבעבע');
  const other = keyEv('a');
  menu._listeners.keydown(other);
  eq(other.prevented, false, 'מקש אחר אינו מבוטל');
  eq(menuOf(el), menu, 'ואינו סוגר');
  const esc = keyEv('Escape');
  menu._listeners.keydown(esc);
  eq(esc.stopped, true, 'Escape אינו מבעבע — בדפדפן הריפו הוא סוגר חלוניות');
  eq(menuOf(el), null, 'Escape סגר');
  eq(FakeEl.focused, more(el), 'והפוקוס חזר ל-⋮');
});

check('תפריט ⋮: Tab סוגר ומחזיר את הפוקוס ל-⋮, בלי לבטל את המעבר', async () => {
  const { el, more, menuOf } = await menuNote();
  more(el)._listeners.click(clickEv());
  const tab = keyEv('Tab');
  menuOf(el)._listeners.keydown(tab);
  eq(menuOf(el), null, 'נסגר');
  eq(FakeEl.focused, more(el), 'הפוקוס ב-⋮, ומשם Tab ממשיך');
  eq(tab.prevented, false, 'ברירת המחדל של Tab לא בוטלה');
});

check('תפריט ⋮: תפריט אחד לכל המנהל, ופתיחה מעלה את הפתק לקדמת הערימה', async () => {
  const { els: [a, b], more, menuOf } = await menuNote('a', 'b');
  more(a)._listeners.click(clickEv());
  more(b)._listeners.click(clickEv());
  eq(menuOf(a), null, 'התפריט של A נסגר');
  eq(more(a).getAttribute('aria-expanded'), 'false', 'ו-⋮ שלו חזר ל-false');
  eq(!!menuOf(b), true, 'התפריט של B פתוח');
  eq(zOf(b) > zOf(a), true, `B מעל A — ${zOf(b)} מול ${zOf(a)}`);
});

check('תפריט ⋮: לחיצה מחוץ לתפריט סוגרת אותו, ולחיצה בתוכו או על ⋮ לא', async () => {
  const { m, el, more, menuOf } = await menuNote();
  more(el)._listeners.click(clickEv());
  const menu = menuOf(el);
  // ``contains`` אמיתי, כמו בדפדפן: ``FakeEl`` המשותף אינו מממש אותו, וכאן הוא נחוץ רק
  // לשני האלמנטים שהמאזין שואל עליהם.
  const within = (root) => (node) => { for (let n = node; n; n = n.parentNode) if (n === root) return true; return false; };
  menu.contains = within(menu);
  more(el).contains = within(more(el));
  m._onDocumentPointerDownForNoteMenu({ target: menu.querySelector('.sticky-note-menu-item') });
  eq(menuOf(el), menu, 'לחיצה על פריט אינה סוגרת לפני ה-click');
  m._onDocumentPointerDownForNoteMenu({ target: more(el) });
  eq(menuOf(el), menu, 'לחיצה על ⋮ נשארת לו — ה-click הוא שסוגר');
  m._onDocumentPointerDownForNoteMenu({ target: el.querySelector('.sticky-note-header') });
  eq(menuOf(el), null, 'לחיצה במקום אחר — בתוך הפתק עצמו — סוגרת');
});

// ---------- התזכורת בתפריט ⋮: ⏰ או 🔔, והמצב מהשרת ----------
//
// ⏰ "שנה מועד לתזכורת" כשיש לפתק תזכורת שעוד לא הגיעה, ואחרת 🔔 "קבע תזכורת" — לפי ``GET /note/<id>/reminder``, שנשאל
// בכל פתיחה של התפריט (הכרעת המשתמש: שליפה בפתיחה). חלון התזכורת נבנה ב-``innerHTML``, ש-``FakeEl`` אינו מפרסר, ולכן
// הסדר בין התאריך לשעה, "בטל" עם האישור והמיקוד — ב-``tests/test_sticky_note_reminder_ui_browser.py``. כאן — המצב,
// הסדר בין התשובות, והפורמט.

const REMINDER_NOTE = 'a1b2c3d4e5f60718293a4b5c';
const settle = async (n = 4) => { for (let i = 0; i < n; i += 1) await new Promise((resolve) => setTimeout(resolve, 0)); };
/** תשובת ``fetch`` כמו של השרת. */
const jsonResponse = (body, status = 200) => ({
  ok: status >= 200 && status < 300, status, headers: null, json: async () => body,
});
/** תזכורת כמו ש-``_reminder_out`` שולח, עם מועד בעוד ``ms`` מעכשיו (שלילי — עבר). ``toISOString`` — שלוש ספרות, כמו השרת. */
const reminderIn = (ms) => ({ id: 'r1', status: 'pending', remind_at: new Date(Date.now() + ms).toISOString(), snooze_until: null });
const HOUR_MS = 60 * 60 * 1000;

/** פתק לוח שמור עם ⋮, ו-``fetch``/``alert`` שנרשמים. ``answerWith`` קובע מה השרת עונה מכאן והלאה. */
async function reminderNote() {
  const t = await menuNote(REMINDER_NOTE);
  t.calls = [];
  let answer = () => jsonResponse({ ok: true, reminder: null });
  t.sb.fetch = async (url, opts) => {
    t.calls.push({ url, method: (opts && opts.method) || 'GET' });
    return answer(url, opts);
  };
  t.alerts = [];
  t.sb.alert = (msg) => { t.alerts.push(msg); };
  t.answerWith = (fn) => { answer = fn; };
  t.item = () => menuItem(t.menuOf(t.el).querySelectorAll('.sticky-note-menu-item'), 'reminder');
  t.reads = () => t.calls.filter((c) => c.url === `/api/sticky-notes/note/${REMINDER_NOTE}/reminder` && c.method === 'GET');
  return t;
}

/** תשובה שממתינה עד ``release()`` — בלי טיימר שמחזיק את הריצה ובלי תקרת הזמן של ``_apiFetch``. */
function heldAnswer(body) {
  let release;
  const promise = new Promise((resolve) => { release = () => resolve(jsonResponse(body)); });
  return { answer: () => promise, release: () => release() };
}

check('תזכורת בתפריט ⋮: תזכורת שעוד לא הגיעה — ⏰ "שנה מועד לתזכורת" כשהשרת עונה, ובפתיחה הבאה מיד', async () => {
  const t = await reminderNote();
  t.answerWith(() => jsonResponse({ ok: true, reminder: reminderIn(HOUR_MS) }));
  t.more(t.el)._listeners.click(clickEv());
  eq(t.item().textContent, '🔔', 'לפני התשובה — מה שידוע, וכלום עוד לא ידוע');
  await settle();
  eq(t.reads().length, 1, 'נשאל פעם אחת');
  eq(t.item().textContent, '⏰', 'אחרי התשובה — ⏰, באותו תפריט פתוח');
  eq(t.item().getAttribute('aria-label'), 'שנה מועד לתזכורת', 'aria-label');
  eq(t.item().getAttribute('title'), 'שנה מועד לתזכורת', 'title');
  t.more(t.el)._listeners.click(clickEv());
  const held = heldAnswer({ ok: true, reminder: null });
  t.answerWith(held.answer);
  t.more(t.el)._listeners.click(clickEv());
  eq(t.item().textContent, '⏰', 'פתיחה שנייה — ⏰ מיד, לפי מה שכבר ידוע');
  eq(t.reads().length, 2, 'ושואלת שוב');
  held.release();
  await settle();
  eq(t.item().textContent, '🔔', 'השרת ענה שאין עוד תזכורת (סוכן ביטל) — 🔔');
  eq(t.item().getAttribute('aria-label'), 'קבע תזכורת', 'והשם חזר');
});

check('תזכורת בתפריט ⋮: תזכורת שהמועד שלה עבר, גם בלי אישור — 🔔 "קבע תזכורת"', async () => {
  const t = await reminderNote();
  t.answerWith(() => jsonResponse({ ok: true, reminder: reminderIn(-60 * 1000) }));
  t.more(t.el)._listeners.click(clickEv());
  await settle();
  eq(t.reads().length, 1, 'נשאל');
  eq(t.item().textContent, '🔔', '🔔');
  eq(t.item().getAttribute('aria-label'), 'קבע תזכורת', 'השם');
  eq(t.m._hasUpcomingReminder(t.el), false, 'ואין מועד להציג בחלון');
});

check('תזכורת בתפריט ⋮: קריאה שנכשלה, או תשובה בלי תזכורת, אינה "אין" — מה שהיה ידוע נשאר', async () => {
  const t = await reminderNote();
  t.answerWith(() => jsonResponse({ ok: true, reminder: reminderIn(HOUR_MS) }));
  t.more(t.el)._listeners.click(clickEv());
  await settle();
  eq(t.item().textContent, '⏰', 'בקרה: ⏰ מהתשובה הראשונה');
  for (const [what, answer] of [
    ['500', () => jsonResponse({ ok: false, error: 'Failed' }, 500)],
    ['גוף בלי השדה', () => jsonResponse({ ok: true })],
    ['רשת', async () => { throw new Error('offline'); }],
  ]) {
    t.more(t.el)._listeners.click(clickEv());
    t.answerWith(answer);
    t.more(t.el)._listeners.click(clickEv());
    await settle();
    eq(t.item().textContent, '⏰', `${what} — ⏰ נשאר`);
  }
});

check('תזכורת בתפריט ⋮: תזכורת שהדף אינו יכול לקרוא היא "לא ידוע" — 🔔, ולא מועד שגוי', async () => {
  const t = await reminderNote();
  for (const bad of [{ remind_at: 'not a date' }, { remind_at: 1798000000000 }, 'pending', []]) {
    t.m._adoptReminder(t.el, reminderIn(HOUR_MS), t.m._nextReadSeq());
    eq(t.m._hasUpcomingReminder(t.el), true, 'בקרה');
    t.m._adoptReminder(t.el, bad, t.m._nextReadSeq());
    eq(t.m._hasUpcomingReminder(t.el), false, `${JSON.stringify(bad)} — אין מועד`);
    eq(t.m._getEntry(t.el).reminder, undefined, `${JSON.stringify(bad)} — "לא ידוע", ולא null`);
  }
});

check('תזכורת: פתיחה בזמן שקריאה קודמת באוויר שואלת מחדש — שינוי של סוכן בינתיים נראה, והתשובה הישנה נזרקת', async () => {
  // הקריאה הראשונה נקראה בשרת לפני שסוכן ביטל, והשנייה אחרי. פתיחה שהייתה מצטרפת לראשונה הייתה מציגה ⏰ על פתק שכבר
  // אין לו תזכורת. שני סדרי הגעה: הישנה אחרונה (נזרקת), והישנה ראשונה (מוחלפת).
  for (const order of ['old-last', 'old-first']) {
    const t = await reminderNote();
    const old = heldAnswer({ ok: true, reminder: reminderIn(HOUR_MS) });
    const fresh = heldAnswer({ ok: true, reminder: null });
    t.answerWith(old.answer);
    const first = t.m._refreshReminder(t.el);
    t.answerWith(fresh.answer);
    const second = t.m._refreshReminder(t.el);
    eq(t.reads().length, 2, `${order}: הפתיחה השנייה שלחה קריאה משלה`);
    if (order === 'old-last') { fresh.release(); await second; old.release(); await first; }
    else { old.release(); await first; fresh.release(); await second; }
    eq(t.m._getEntry(t.el).reminder, null, `${order}: מה שהשרת אמר אחרי הביטול`);
  }
});

check('תזכורת: פתק שעוד לא נשמר אינו נשאל', async () => {
  const t = await reminderNote();
  // פתק שנוצר עכשיו ועוד לא קיבל מזהה מהשרת — רשומה אמיתית במנהל, ולא מזהה שהוחלף על פתק קיים (``_getEntry`` היה
  // מחזיר אז ``null``, והבדיקה הייתה עוברת בלי לגעת בשער).
  t.m._renderNote({ id: 'tmp-1', content: '', position: { x: 0, y: 0 } });
  const unsaved = t.m.notes.get('tmp-1').el;
  eq(!!t.m._getEntry(unsaved), true, 'בקרה: יש לו רשומה');
  await t.m._refreshReminder(unsaved);
  eq(t.calls.length, 0, 'לא יצאה בקשה');
});

check('תזכורת: חריגה בהחלה נרשמת בשמה, ואינה יוצאת כדחייה שאיש אינו ממתין לה', async () => {
  const t = await reminderNote();
  t.answerWith(() => jsonResponse({ ok: true, reminder: null }));
  const errors = [];
  t.sb.console = Object.assign(Object.create(console), { error: (...args) => { errors.push(args.join(' ')); } });
  t.m._adoptReminder = () => { throw new Error('bug in apply'); };
  let rejected = false;
  await t.m._refreshReminder(t.el).catch(() => { rejected = true; });
  eq(rejected, false, 'ההבטחה לא נדחתה');
  eq(errors.some((e) => e.includes('applying the note reminder failed')), true, 'והחריגה נרשמה בשמה');
});

check('תזכורת: פתק שחלון התזכורת שלו פתוח אינו נבנה מחדש כשהרשימה מהשרת מגיעה', async () => {
  // הפתק הוצג מהקאש, והחלון נפתח עליו לפני שהרשימה הגיעה. בנייה מחדש הייתה נותנת לו אלמנט ורשומה חדשים, והחלון —
  // שקשור לאלמנט — היה מתנתק מהעדכונים. הבקרה: בלי חלון, אותו פתק כן נבנה מחדש.
  for (const withModal of [false, true]) {
    const t = await reminderNote();
    const before = t.el;
    if (withModal) t.m._openReminder = { modal: new FakeEl('div'), el: before };
    t.answerWith(() => jsonResponse({ ok: true, notes: [{ id: REMINDER_NOTE, content: '', position: { x: 0, y: 0 } }] }));
    await t.m.loadNotes();
    const after = t.m.notes.get(REMINDER_NOTE).el;
    eq(after === before, withModal, withModal ? 'החלון פתוח — אותו אלמנט' : 'בקרה: בלי חלון הפתק נבנה מחדש');
  }
});

check('תזכורת: פתק שחסר ברשימה מהשרת יורד גם כשחלון התזכורת שלו פתוח — והחלון נסגר איתו', async () => {
  // נמחק או עבר מהמשטח במקום אחר. החלון אינו "עבודה" שהסרה הייתה מאבדת — השמירה על האלמנט נועדה רק לבנייה מחדש. וחלון
  // שהיה נשאר היה מציג מועד של פתק שאינו במסך, עם הפניה לאלמנט שהוסר (``_removeNoteLocally``).
  const t = await reminderNote();
  const closed = [];
  t.m._openReminder = {
    modal: new FakeEl('div'), el: t.el, close: (opts) => { closed.push(opts); t.m._openReminder = null; },
  };
  t.answerWith(() => jsonResponse({ ok: true, notes: [] }));
  await t.m.loadNotes();
  eq(t.m.notes.has(REMINDER_NOTE), false, 'הפתק ירד');
  eq(closed.length, 1, 'חלון התזכורת שלו נסגר');
  eq(closed[0] && closed[0].returnFocus, false, 'בלי להחזיר מיקוד לפתק שירד');
  eq(t.m._openReminder, null, 'ואין הפניה שנשארה');
});

check('תזכורת: קריאה שיצאה לפני ביטול ונענתה אחריו אינה מחזירה את המועד שבוטל', async () => {
  const t = await reminderNote();
  const soon = reminderIn(HOUR_MS);
  t.m._adoptReminder(t.el, soon, t.m._nextReadSeq());
  const read = heldAnswer({ ok: true, reminder: soon });
  t.answerWith((url, opts) => ((opts && opts.method) === 'DELETE' ? jsonResponse({ ok: true, reminder: null }) : read.answer()));
  t.m._refreshReminder(t.el);
  eq(await t.m._cancelReminder(t.el), true, 'הביטול הצליח');
  eq(t.m._hasUpcomingReminder(t.el), false, 'אחרי הביטול — אין');
  read.release();
  await settle();
  eq(t.m._hasUpcomingReminder(t.el), false, 'והקריאה הישנה נזרקה');
});

check('תזכורת: "בטל" — מה שהחלון מציג אחריו הוא מה שנשאר בשרת, לא "אין" שהונח', async () => {
  const t = await reminderNote();
  t.m._adoptReminder(t.el, reminderIn(HOUR_MS), t.m._nextReadSeq());
  t.more(t.el)._listeners.click(clickEv());
  t.answerWith((url, opts) => ((opts && opts.method) === 'DELETE'
    ? jsonResponse({ ok: true, reminder: reminderIn(5 * HOUR_MS) })
    : jsonResponse({ ok: true, reminder: null })));
  await settle();
  const readsAfterOpen = t.reads().length;
  eq(await t.m._cancelReminder(t.el), true, 'ok');
  eq(t.calls.filter((c) => c.method === 'DELETE').length, 1, 'DELETE אחד');
  eq(t.m._hasUpcomingReminder(t.el), true, 'תזכורת שנקבעה בזמן הביטול נשארה — ⏰');
  eq(t.item().textContent, '⏰', 'והתפריט הפתוח מציג אותה');
  eq(t.reads().length, readsAfterOpen, 'התשובה נשאה את המצב — השרת אינו נשאל שוב');
  // תשובת הצלחה בלי ``reminder`` (הקריאה החוזרת בשרת נכשלה): בינתיים — מה שהביטול כתב, "אין" — והשרת נשאל מיד, והתשובה
  // שלו מכריעה, גם כשהיא שונה (תזכורת שנקבעה בינתיים).
  const read = heldAnswer({ ok: true, reminder: reminderIn(7 * HOUR_MS) });
  t.answerWith((url, opts) => ((opts && opts.method) === 'DELETE' ? jsonResponse({ ok: true }) : read.answer()));
  eq(await t.m._cancelReminder(t.el), true, 'ok, בלי ``reminder``');
  eq(t.m._hasUpcomingReminder(t.el), false, 'עד שהשרת עונה — מה שהביטול כתב: אין');
  eq(t.item().textContent, '🔔', '🔔, אחרי ביטול (הכרעת המשתמש)');
  eq(t.reads().length, readsAfterOpen + 1, 'והשרת נשאל מיד');
  read.release();
  await settle();
  eq(t.m._hasUpcomingReminder(t.el), true, 'התשובה שלו מכריעה');
  eq(t.item().textContent, '⏰', 'ולכן ⏰');
});

check('תזכורת: קביעה שהצליחה בלי ``reminder``, וגם השאלה החוזרת נכשלה — ⏰ לפי ``remind_at`` שהשרת דיווח שכתב', async () => {
  // "אחרי קביעה, הפריט מוצג עם ⏰" (הכרעת המשתמש). המצב שהיה ידוע לפני הקביעה — כאן "אין" — כבר אינו נכון אחריה.
  const t = await reminderNote();
  t.more(t.el)._listeners.click(clickEv());
  await settle();
  eq(t.m._getEntry(t.el).reminder, null, 'בקרה: ידוע — אין');
  t.answerWith(() => jsonResponse({ ok: false, error: 'Failed' }, 500));
  const at = new Date(Date.now() + HOUR_MS).toISOString();
  const reads = t.reads().length;
  t.m._afterReminderWrite(t.el, { ok: true, remind_at: at }, { remind_at: at });
  eq(t.reads().length, reads + 1, 'השרת נשאל');
  await settle();
  eq(t.m._hasUpcomingReminder(t.el), true, '⏰ — גם כשהשאלה החוזרת נכשלה');
  eq(t.item().textContent, '⏰', 'והתפריט הפתוח מציג אותו');
  // כתיבה שנכשלה אינה דיווח על כתיבה: מה שהיה ידוע — ה-⏰ מהשלב הקודם — נשאר, והשאלה החוזרת (שנכשלת) אינה מזיזה אותו.
  const reads2 = t.reads().length;
  t.m._afterReminderWrite(t.el, null, undefined);
  eq(t.reads().length, reads2 + 1, 'גם אחרי כתיבה שנכשלה השרת נשאל');
  await settle();
  eq(t.m._hasUpcomingReminder(t.el), true, 'קביעה שנכשלה — ⏰ שהיה ידוע נשאר');
  eq(t.item().textContent, '⏰', 'והתפריט עדיין מציג אותו');
});

check('תזכורת: "בטל" שנכשל — הודעה, והשרת נשאל שוב; המצב זז רק לפי התשובה שלו', async () => {
  // בקשה שהתשובה עליה לא הגיעה (רשת, תקרת הזמן) — אין לדעת אם הביטול נחת. בלי השאלה החוזרת החלון היה ממשיך להציג
  // מועד של תזכורת שכבר בוטלה בשרת.
  const t = await reminderNote();
  const still = reminderIn(HOUR_MS);
  const stillThere = () => jsonResponse({ ok: true, reminder: still });
  const gone = () => jsonResponse({ ok: true, reminder: null });
  for (const [what, del, read, message, upcoming] of [
    ['500', () => jsonResponse({ ok: false, error: 'x' }, 500), stillThere, 'ביטול התזכורת נכשל. נסו שוב.', true],
    ['404', () => jsonResponse({ ok: false, error: 'x' }, 404), () => jsonResponse({ ok: false }, 404),
     'הפתק כבר לא קיים.', true],
    ['תשובה שלא הגיעה, והביטול נחת', async () => { throw new Error('offline'); }, gone, 'ביטול התזכורת נכשל. נסו שוב.', false],
  ]) {
    t.m._adoptReminder(t.el, still, t.m._nextReadSeq());
    const reads = t.reads().length;
    t.answerWith((url, opts) => ((opts && opts.method) === 'DELETE' ? del() : read()));
    eq(await t.m._cancelReminder(t.el), false, `${what} — false`);
    eq(t.alerts[t.alerts.length - 1], message, `${what} — ההודעה`);
    eq(t.reads().length, reads + 1, `${what} — השרת נשאל שוב`);
    await settle();
    eq(t.m._hasUpcomingReminder(t.el), upcoming, `${what} — לפי מה שהשרת ענה`);
  }
});

check('תזכורת: המועד בחלון — יום/חודש/שנה בשתי ספרות ושעה בלי אפס מוביל, בשני אלמנטים; עבר או אין — מוסתר', async () => {
  const t = await reminderNote();
  const modal = new FakeEl('div');
  const when = new FakeEl('div'); when.className = 'sticky-reminder-when'; when.hidden = true;
  const date = new FakeEl('span'); date.className = 'sr-when-date';
  const time = new FakeEl('span'); time.className = 'sr-when-time';
  when.appendChild(date); when.appendChild(time); modal.appendChild(when);
  // שעון מקומי של התהליך — אותו אזור זמן שהדף קורא (``getHours``), ולכן התוצאה אינה תלויה במכונה. שנים רחוקות כדי
  // שהמועד יישאר עתידי, ו-2105 בשביל השנה ``05``.
  for (const [d, wantDate, wantTime] of [
    [new Date(2099, 0, 5, 5, 6), '5/1/99', '5:06'],
    [new Date(2099, 11, 24, 17, 36), '24/12/99', '17:36'],
    [new Date(2105, 2, 9, 0, 0), '9/3/05', '0:00'],
  ]) {
    t.m._adoptReminder(t.el, { remind_at: d.toISOString() }, t.m._nextReadSeq());
    t.m._renderReminderWhen(modal, t.el);
    eq(when.hidden, false, `${wantDate} — מוצג`);
    eq(date.textContent, wantDate, 'התאריך');
    eq(time.textContent, wantTime, 'השעה');
  }
  t.m._adoptReminder(t.el, reminderIn(-1000), t.m._nextReadSeq());
  t.m._renderReminderWhen(modal, t.el);
  eq(when.hidden, true, 'מועד שעבר — מוסתר');
  t.m._adoptReminder(t.el, null, t.m._nextReadSeq());
  t.m._renderReminderWhen(modal, t.el);
  eq(when.hidden, true, 'אין תזכורת — מוסתר');
});

// ---------- כלי MD ----------
//
// "כלי MD" בתפריט ⋮ פותח חלונית שמזריקה תבנית Markdown לתוכן הפתק, במקום הסמן. כאן ננעלים הפריט
// בתפריט, המבנה והחיווט של החלונית, וההזרקה עצמה — טהורה, ולכן מול מטריצה של קלטים. מה שרק דפדפן
// עונה עליו — לאן החלונית נפתחת מול המסך, הסימון אחרי ההזרקה, ההדבקה, וגודל האייקון — ב-
// ``tests/test_sticky_md_tools_browser.py``.

/** פתק לוח שרונדר ב-``_renderNote``; ``openTools`` פותח את החלונית דרך ⋮ ← "כלי MD", כמו המשתמש. */
async function mdToolsNote(content, extra, sbOpts) {
  const sb = fakeDomSandbox(sbOpts);
  const m = new sb.window.StickyNotesManager({ board: 'md-tools' });
  await new Promise((resolve) => setTimeout(resolve, 0));
  m._renderNote(Object.assign({ id: 'md1', content, position: { x: 0, y: 0 } }, extra || {}));
  const el = m.notes.get('md1').el;
  const ta = el.querySelector('.sticky-note-content');
  const menuItems = () => {
    el.querySelector('.sticky-note-more')._listeners.click(clickEv());
    return el.querySelector('.sticky-note-menu').querySelectorAll('.sticky-note-menu-item');
  };
  const openTools = () => {
    menuItem(menuItems(), 'md-tools')._listeners.click(clickEv());
    return el.querySelector('.sticky-md-tools');
  };
  const tool = (id) => m._mdTools().find((t) => t.id === id);
  const buttons = (panel) => panel.querySelectorAll('.sticky-md-tool');
  return { sb, m, el, ta, menuItems, openTools, tool, buttons };
}

check('כלי MD: הפריט הראשון בתפריט, עם אייקון מקובץ — <img alt=""> שהכתובת שלו נושאת את הגרסה של המודול', async () => {
  // נופל על אייקון בלי גרסה: הסטטיק נשמר בקאש לשנה, וכתובת קבועה הייתה מגישה אייקון ישן.
  const { menuItems } = await mdToolsNote('');
  const items = menuItems();
  const btn = items[0];
  eq(btn.getAttribute('data-menu-item'), 'md-tools', 'ראשון');
  eq(btn.getAttribute('aria-label'), 'כלי MD', 'השם הנגיש');
  eq(btn.getAttribute('title'), 'כלי MD', 'title');
  const img = btn.querySelector('img');
  eq(!!img, true, 'יש <img>');
  eq(img.getAttribute('alt'), '', 'alt ריק — השם כבר על הכפתור');
  eq(img.getAttribute('src'), 'http://notes.test/static/icons/md-tools.svg?v=test-version',
     'ליד המודול, באותה גרסה');
  eq(fs.existsSync(path.join(__dirname, '..', 'webapp', 'static', 'icons', 'md-tools.svg')), true,
     'והקובץ קיים בתיקיית הסטטיק');
});

check('כלי MD: אינו מוצג בפתק ממוזער — אין שם textarea גלוי', async () => {
  const minimized = await mdToolsNote('', { is_minimized: true });
  eq(minimized.el.classList.contains('is-minimized'), true, 'בקרה: הפתק ממוזער');
  eq(menuIds(minimized.menuItems()).split(' ').includes('md-tools'), false, 'אין כלי MD');
  const open = await mdToolsNote('');
  eq(menuIds(open.menuItems()).split(' ').includes('md-tools'), true, 'ובפתק פתוח — יש');
});

check('אייקון מקובץ בלי כתובת: אין <img>, אזהרה אחת בקונסול, והפריט עובד', async () => {
  // סקריפט שנטען בלי ``src`` (מוטמע) — אין ממה לגזור כתובת. הפריט נשאר עם השם הנגיש, ולא נשבר.
  const warns = [];
  const { sb, menuItems, el } = await mdToolsNote('', null, { currentScript: null });
  sb.console = Object.assign(Object.create(console), { warn: (...a) => warns.push(a.join(' ')) });
  const btn = menuItem(menuItems(), 'md-tools');
  eq(btn.querySelector('img'), null, 'אין <img>');
  eq(btn.getAttribute('aria-label'), 'כלי MD', 'השם הנגיש נשאר');
  // סוגרים ופותחים שוב: האזהרה נאמרת פעם אחת לכל המנהל, ולא בכל פתיחה.
  el.querySelector('.sticky-note-more')._listeners.click(clickEv());
  menuItems();
  eq(warns.filter((w) => w.includes('menu icon files')).length, 1, `אזהרה אחת — ${warns.join(' | ')}`);
});

check('כלי MD: ההזרקה — קישור', async () => {
  const { m, tool } = await mdToolsNote('');
  const link = tool('link');
  // סמן באמצע שורה: בתוך השורה, בלי ירידות שורה.
  let r = m._mdToolInsertion('אבג דהו', 4, 4, link);
  eq(r.value, 'אבג [טקסט הקישור](https://)דהו', 'באמצע שורה');
  eq(r.value.slice(r.selStart, r.selEnd), 'https://', 'מסומן https://');
  // טקסט מסומן — נהיה טקסט הקישור, ו-https:// עדיין מסומן.
  r = m._mdToolInsertion('אבג דהו', 4, 7, link);
  eq(r.value, 'אבג [דהו](https://)', 'הטקסט המסומן הוא טקסט הקישור');
  eq(r.value.slice(r.selStart, r.selEnd), 'https://', 'ועדיין מסומן https://');
  // טקסט מסומן שחוצה שורות — לא מוזרק כלום (הכרעה של המשתמש).
  eq(m._mdToolInsertion('אבג\nדהו', 1, 6, link), null, 'בחירה שחוצה שורות — null');
});

check('כלי MD: ההזרקה — בלוק מתקפל ואלרט עומדים בשורות משלהם', async () => {
  const { m, tool } = await mdToolsNote('');
  const details = tool('details');
  const warning = tool('alert-warning');
  let r = m._mdToolInsertion('אבג דהו', 4, 4, details);
  eq(r.value, 'אבג \n::: details כותרת\nתוכן\n:::\nדהו', 'באמצע שורה — ירידת שורה לפני ואחרי');
  eq(r.value.slice(r.selStart, r.selEnd), 'כותרת', 'מסומנת הכותרת');
  r = m._mdToolInsertion('', 0, 0, details);
  eq(r.value, '::: details כותרת\nתוכן\n:::', 'בפתק ריק — בלי ירידות שורה מיותרות');
  r = m._mdToolInsertion('שורה\n', 5, 5, details);
  eq(r.value, 'שורה\n::: details כותרת\nתוכן\n:::', 'אחרי ירידת שורה — בלי ירידה נוספת לפני');
  r = m._mdToolInsertion('א\nב', 2, 2, warning);
  eq(r.value, 'א\n::: warning\nתוכן ההתראה\n:::\nב', 'בתחילת שורה שיש בה טקסט — ירידת שורה רק אחרי');
  eq(r.value.slice(r.selStart, r.selEnd), 'תוכן ההתראה', 'מסומן תוכן ההתראה');
  r = m._mdToolInsertion('שורה א\nשורה ב', 0, 13, warning);
  eq(r.value, '::: warning\nשורה א\nשורה ב\n:::', 'טקסט מסומן (גם כמה שורות) הוא תוכן האלרט');
  eq([r.selStart, r.selEnd].join(), [r.value.indexOf('\n:::'), r.value.indexOf('\n:::')].join(),
     'אין מה למלא — הסמן בסוף התוכן, בתוך הבלוק (הכרעה של המשתמש)');
  r = m._mdToolInsertion('אבג דהו', 0, 3, details);
  eq(r.value, '::: details כותרת\nאבג\n:::\n דהו', 'בבלוק מתקפל הטקסט המסומן הוא התוכן');
  eq(r.value.slice(r.selStart, r.selEnd), 'כותרת', 'והכותרת עדיין מסומנת');
});

check('כלי MD: ההזרקה — טווח שאינו תקין נופל לסוף התוכן', async () => {
  const { m, tool } = await mdToolsNote('');
  const link = tool('link');
  const at = (r) => r.value.indexOf('[');
  eq(at(m._mdToolInsertion('אבג', undefined, undefined, link)), 3, 'בלי טווח');
  eq(at(m._mdToolInsertion('אבג', 2, 1, link)), 3, 'טווח הפוך');
  eq(at(m._mdToolInsertion('אבג', 1, 9, link)), 3, 'מחוץ לטקסט');
  eq(at(m._mdToolInsertion('אבג', 1.5, 2, link)), 3, 'לא מספר שלם');
});

check('כלי MD: כל בלוק שמוזרק מזוהה כמכולה בתצוגה של הפתק — התבנית והמנוע מסכימים', async () => {
  // נופל אם תבנית נסחפת מהמנוע: סוג שאינו במפה, שורת פתיחה שהרג'קס דוחה, או סגירה שאינה סגירה.
  const { m } = await mdToolsNote('');
  const blocks = m._mdTools().filter((t) => t.block);
  eq(blocks.length, Object.keys(sandbox.window.ADMONITION_TITLES).length + 1, 'בקרה: אלרט לכל סוג, ועוד בלוק מתקפל');
  blocks.forEach((t) => {
    const { value } = m._mdToolInsertion('', 0, 0, t);
    const lines = value.split('\n');
    const spec = m._containerSpec(lines[0]);
    eq(!!spec, true, `${t.id}: שורת הפתיחה מזוהה — ${lines[0]}`);
    eq(spec.type, t.alertType || 'details', `${t.id}: הסוג`);
    eq(m._containerCloseMarkers(lines[lines.length - 1]), 3, `${t.id}: שורת הסגירה סוגרת`);
    const { view } = renderMd(mdMgr, value);
    const rendered = t.alertType ? view.querySelector('.admonition-' + t.alertType) : view.querySelector('.sticky-md-details');
    eq(!!rendered, true, `${t.id}: ובתצוגה הוא בלוק`);
  });
  eq(m._containerSpec('::: details כותרת').title, 'כותרת', 'הכותרת של הבלוק המתקפל היא "כותרת"');
});

check('כלי MD: הרשת נבנית מ-ADMONITION_TITLES — סוג חדש שם מופיע בחלונית מעצמו', async () => {
  const { sb, m } = await mdToolsNote('');
  const titles = sb.window.ADMONITION_TITLES;
  eq(m._mdTools().map((t) => t.id).join(' '),
     ['link', 'details'].concat(Object.keys(titles).map((k) => 'alert-' + k)).join(' '),
     'קישור, בלוק מתקפל, ואלרט לכל מפתח, בסדר הקובץ');
  eq(m._mdTools().find((t) => t.id === 'alert-todo').label, titles.todo, 'התווית מהמפה');
  titles.custom = 'מותאם';
  titles.Upper = 'אותיות גדולות';
  titles.details = 'כפול';
  const ids = m._mdTools().map((t) => t.id);
  eq(ids.includes('alert-custom'), true, 'סוג שנוסף למפה מופיע');
  eq(ids.includes('alert-Upper'), false, 'סוג שהמנוע לא היה מזהה (אותיות גדולות) אינו מופיע');
  eq(ids.filter((id) => id.endsWith('details')).length, 1, 'details אינו מוכפל');
});

check('כלי MD: החלונית — ילד של הפתק, לא מודאל, הפתק מפסיק לחתוך, והמיקוד על הכפתור הראשון', async () => {
  const { el, sb, openTools, buttons } = await mdToolsNote('טקסט');
  const panel = openTools();
  eq(!!panel, true, 'נפתחה');
  eq(el.querySelector('.sticky-note-menu'), null, 'התפריט נסגר לפני');
  eq(panel.parentNode, el, 'ילד ישיר של הפתק');
  eq(panel.classList.contains('sticky-note-outside'), true, 'sticky-note-outside — יושבת מחוץ לפתק');
  eq(el.classList.contains('is-unclipped'), true, 'והפתק מפסיק לחתוך');
  eq(panel.getAttribute('role'), 'dialog', 'role=dialog');
  eq(panel.getAttribute('aria-modal'), null, 'בלי aria-modal — לא מודאל');
  const btns = buttons(panel);
  eq(btns.length, 2 + Object.keys(sb.window.ADMONITION_TITLES).length, 'כפתור לכל כלי');
  eq(btns[0].getAttribute('data-md-tool'), 'link', 'קישור ראשון');
  eq(btns[1].getAttribute('data-md-tool'), 'details', 'בלוק מתקפל שני');
  eq(btns[0].classList.contains('is-structure') && btns[1].classList.contains('is-structure'), true, 'שניהם מסומנים כמבנה');
  eq(btns[2].classList.contains('is-structure'), false, 'אלרט — לא');
  eq(btns[0].querySelector('.sticky-md-tool-label').textContent, 'קישור', 'תווית גלויה, ולא רק title');
  eq(!!btns[0].querySelector('svg'), true, 'לקישור אייקון קווי');
  eq(!!btns[2].querySelector('.sticky-md-alert-icon'), true, 'לאלרט — האייקון מ-ADMONITION_ICONS');
  eq(FakeEl.focused, btns[0], 'המיקוד על הכפתור הראשון');
});

check('כלי MD: כשהבחירה חוצה שורות, קישור מושבת והמיקוד עובר לכפתור הבא — ושום דבר לא מוזרק', async () => {
  const { m, el, ta, openTools, buttons, tool } = await mdToolsNote('א\nב');
  ta.selectionStart = 0; ta.selectionEnd = 3;
  const panel = openTools();
  const [link, details] = buttons(panel);
  eq(link.disabled, true, 'קישור מושבת');
  eq(!!details.disabled, false, 'בלוק מתקפל — לא');
  eq(FakeEl.focused, details, 'המיקוד על הראשון שאינו מושבת');
  eq(m._applyMdTool(el, tool('link')), false, 'גם ישירות — לא מוזרק');
  eq(ta.value, 'א\nב', 'התוכן לא השתנה');
});

check('כלי MD: בחירה בכפתור — החלונית נסגרת, הטקסט מוזרק, נרשם לביטול ולשמירה, והמילוי מסומן', async () => {
  const { m, el, ta, openTools, buttons } = await mdToolsNote('אבג דהו');
  ta.selectionStart = 4; ta.selectionEnd = 4;
  const panel = openTools();
  FakeEl.focused = null;
  buttons(panel)[0]._listeners.click(clickEv());
  eq(el.querySelector('.sticky-md-tools'), null, 'החלונית נסגרה');
  eq(el.classList.contains('is-unclipped'), false, 'והפתק חותך שוב');
  eq(ta.value, 'אבג [טקסט הקישור](https://)דהו', 'הוזרק במקום הסמן');
  eq(ta.value.slice(ta.selectionStart, ta.selectionEnd), 'https://', 'מסומן https://');
  eq(FakeEl.focused, ta, 'המיקוד ב-textarea');
  eq(el.querySelector('.sticky-note-undo').disabled, false, 'כפתור הביטול רואה את השינוי');
  eq(m._pending.get('md1').content, ta.value, 'והשמירה בתור');
  m._undoLastChange(el);
  eq(ta.value, 'אבג דהו', 'ביטול אחד מחזיר את התוכן שלפני ההזרקה');
});

check('כלי MD: הזרקה שחורגת מהתקרה מדליקה את אזהרת האורך מיד', async () => {
  const { sb, m, el, tool } = await mdToolsNote('אבג');
  sb.window.STICKY_NOTE_MAX_CHARS = 10;
  m._applyMdTool(el, tool('link'));
  eq(el.classList.contains('has-length-error'), true, 'האזהרה דלוקה');
});

check('המשך רשימה: Enter שעובר את התקרה מדליק את אזהרת האורך מיד, ולא בהקלדה הבאה', async () => {
  // נופל על הצורה הקודמת: המשך הרשימה רשם לביטול ושמר, אבל לא בדק אורך — ``input`` אינו נורה
  // בכתיבה תכנותית, ובדיקת האורך יושבת במאזין שלו.
  const { sb, el, ta } = await mdToolsNote('- אבגדהוזח');
  sb.window.STICKY_NOTE_MAX_CHARS = 10;
  ta.selectionStart = ta.selectionEnd = ta.value.length;
  const ev = { key: 'Enter', keyCode: 13, shiftKey: false, ctrlKey: false, metaKey: false, preventDefault() {} };
  ta._fire('keydown', ev);
  eq(ta.value, '- אבגדהוזח\n- ', 'בקרה: הרשימה המשיכה');
  eq(el.classList.contains('has-length-error'), true, 'האזהרה דלוקה');
});

check('כלי MD: Escape סוגר ומחזיר את הפוקוס ל-⋮; Tab שיוצא מהכפתורים סוגר בלי לבטל; מקשים אינם מבעבעים', async () => {
  const { sb, el, openTools, buttons } = await mdToolsNote('');
  // ``document.activeElement`` של הסנדבוקס הזה — מה ש-``_onMdToolsKey`` שואל.
  const focusOn = (node) => { FakeEl.focused = node; sb.__focused = node; };
  let panel = openTools();
  const btns = buttons(panel);
  const keyup = keyEv('a');
  panel._listeners.keyup(keyup);
  eq(keyup.stopped, true, 'keyup אינו מבעבע');
  focusOn(btns[3]);
  const midTab = keyEv('Tab');
  panel._listeners.keydown(midTab);
  eq(el.querySelector('.sticky-md-tools'), panel, 'Tab באמצע — נשארת פתוחה');
  eq(midTab.prevented, false, 'והמעבר לא בוטל');
  focusOn(btns[btns.length - 1]);
  const lastTab = keyEv('Tab');
  panel._listeners.keydown(lastTab);
  eq(el.querySelector('.sticky-md-tools'), null, 'Tab מהאחרון — נסגרת');
  eq(FakeEl.focused, el.querySelector('.sticky-note-more'), 'והפוקוס ב-⋮, ומשם המעבר ממשיך');
  eq(lastTab.prevented, false, 'בלי לבטל את המעבר');
  panel = openTools();
  focusOn(buttons(panel)[0]);
  const shiftTab = Object.assign(keyEv('Tab'), { shiftKey: true });
  panel._listeners.keydown(shiftTab);
  eq(el.querySelector('.sticky-md-tools'), null, 'Shift+Tab מהראשון — נסגרת');
  panel = openTools();
  const esc = keyEv('Escape');
  panel._listeners.keydown(esc);
  eq(esc.stopped, true, 'Escape אינו מבעבע — בדפדפן הריפו הוא סוגר חלוניות');
  eq(el.querySelector('.sticky-md-tools'), null, 'Escape סגר');
  eq(FakeEl.focused, el.querySelector('.sticky-note-more'), 'והפוקוס חזר ל-⋮');
});

check('כלי MD: לחיצה מחוץ לחלונית סוגרת ובתוכה לא, וחלונית אחת לכל המנהל', async () => {
  const sb = fakeDomSandbox();
  const m = new sb.window.StickyNotesManager({ board: 'md-tools-two' });
  await new Promise((resolve) => setTimeout(resolve, 0));
  ['a', 'b'].forEach((id) => m._renderNote({ id, content: '', position: { x: 0, y: 0 } }));
  const [a, b] = ['a', 'b'].map((id) => m.notes.get(id).el);
  m._openMdTools(a);
  const panel = a.querySelector('.sticky-md-tools');
  const within = (root) => (node) => { for (let n = node; n; n = n.parentNode) if (n === root) return true; return false; };
  panel.contains = within(panel);
  m._onDocumentPointerDownForMdTools({ target: panel.querySelector('.sticky-md-tool') });
  eq(a.querySelector('.sticky-md-tools'), panel, 'לחיצה על כפתור אינה סוגרת לפני ה-click');
  m._openMdTools(b);
  eq(a.querySelector('.sticky-md-tools'), null, 'פתיחה בפתק אחר סוגרת את הראשונה');
  const other = b.querySelector('.sticky-md-tools');
  other.contains = within(other);
  m._onDocumentPointerDownForMdTools({ target: b.querySelector('.sticky-note-content') });
  eq(b.querySelector('.sticky-md-tools'), null, 'לחיצה במקום אחר — גם בתוך הפתק עצמו — סוגרת');
});

check('תיעוד: התבניות שעמוד המשתמש מציג הן בדיוק מה שהכלים מזריקים', async () => {
  // עמוד המשתמש (``sticky-note-md-tools``) מצטט את התבניות מילה במילה — עותק בפרוזה של עובדה שהקוד
  // מגדיר. הבדיקה גוזרת אותן מ-``_mdToolInsertion`` ומחפשת כל שורה בעמוד, כך ששינוי תבנית בלי העמוד נכשל כאן.
  const { m, tool } = await mdToolsNote('');
  const doc = fs.readFileSync(path.join(__dirname, '..', 'docs', 'user', 'sticky_notes.rst'), 'utf8');
  ['link', 'details', 'alert-warning'].forEach((id) => {
    m._mdToolInsertion('', 0, 0, tool(id)).value.split('\n').forEach((line) => {
      eq(doc.includes('``' + line + '``'), true, `${id}: ${line}`);
    });
  });
});

check('חיווט: sticky-notes.js נטען בכל תבנית מתגית src עם ?v=, כסקריפט קלאסי — משם נגזרת כתובת האייקון', () => {
  // ``staticAssetUrl`` נשען על ``document.currentScript``, שקיים רק בסקריפט קלאסי (לא ``type="module"``),
  // ולוקח ממנו את ``?v=``. תגית בלי גרסה הייתה מגישה אייקון ישן מהקאש, ומודול — אייקון חסר.
  const walk = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)]);
  const loaders = walk(TEMPLATES_DIR).filter((f) => f.endsWith('.html'))
    .filter((f) => fs.readFileSync(f, 'utf8').includes("filename='js/sticky-notes.js'"));
  eq(loaders.length >= 3, true, 'נמצאו התבניות (' + loaders.length + ')');
  loaders.forEach((f) => {
    const src = fs.readFileSync(f, 'utf8');
    eq(cacheBusted(src, 'js/sticky-notes.js'), true, path.basename(f) + ': עם ?v=static_version');
    const tag = scriptTagFor(src, 'js/sticky-notes.js');
    eq(/\btype\s*=\s*["']module["']/.test(tag), false, path.basename(f) + ': סקריפט קלאסי');
  });
});

// ---------- ארכיון ----------
//
// הארכיון הוא היעד הרביעי של המנהל (``{archive: true}``): פתק אחד שנפתח מעל רשת הכרטיסים,
// והעברה לשם מתפריט ⋮ של כל פתק אחר. כאן ננעלים החיווט וההכרעות; הזרימה המלאה — עמוד,
// כרטיסים, גרירה, מסך צר — בדפדפן: ``tests/test_note_archive_browser.py``.

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
const PY_SRC = fs.readFileSync(path.join(__dirname, '..', 'sticky_notes_target.py'), 'utf8');

/**
 * סנדבוקס עם ``body`` אמיתי (``FakeEl``), מאזיני מקשים של ``document`` שנרשמים לפי זהות,
 * טוסט שרושם, ו-``fetch`` שעונה מתוך ``handler``. ``requests`` אוסף כל בקשה עם הגוף שלה.
 */
function archiveSandbox(handler) {
  const sb = fakeDomSandbox();
  sb.document.body = new FakeEl('body');
  const docKeys = new Set();
  sb.document.addEventListener = (type, fn, capture) => {
    if (type === 'keydown' && capture === true) docKeys.add(fn);
  };
  sb.document.removeEventListener = (type, fn, capture) => {
    if (type === 'keydown' && capture === true) docKeys.delete(fn);
  };
  const toasts = [];
  sb.window.ckToast = (message, type, opts) => { toasts.push({ message, type, opts }); return true; };
  sb.confirm = () => true;
  const requests = [];
  sb.fetch = async (url, init) => {
    const req = { url: String(url), method: (init && init.method) || 'GET',
                  body: init && init.body ? JSON.parse(init.body) : null };
    requests.push(req);
    const [status, body] = handler ? handler(req) : [200, { ok: true }];
    return { ok: status >= 200 && status < 300, status, json: async () => body };
  };
  return { sb, docKeys, toasts, requests };
}

const archiveRequests = (requests) => requests.filter((r) => r.url.endsWith('/archive'));
/** כפתור בשורת הפעולות לפי הסימן שלו — ל-"—" ול-× אין מחלקה משלהם. */
const actionBtn = (el, text) => el.querySelector('.sticky-note-actions').children.find((c) => c.textContent === text);
const modals = (sb) => sb.document.body.querySelectorAll('.sticky-archive-modal');
const hang = (ms) => new Promise((resolve) => setTimeout(() => resolve('תלוי'), ms));

/** פתק לוח שרונדר, ו-🗃️ מהתפריט שלו — דרך הממשק שהמשתמש לוחץ בו. */
async function boardNoteFor(env, note) {
  const m = new env.sb.window.StickyNotesManager({ board: 'arch' });
  await tick();
  m._renderNote(Object.assign({ position: { x: 0, y: 0 } }, note));
  const el = m.notes.get(note.id).el;
  const clickArchive = async () => {
    el.querySelector('.sticky-note-more')._listeners.click(clickEv());
    const item = menuItem(el.querySelector('.sticky-note-menu').querySelectorAll('.sticky-note-menu-item'), 'archive');
    eq(item.getAttribute('aria-label'), 'העבר לארכיון', 'בקרה: הפריט הוא 🗃️');
    item._listeners.click(clickEv());
    await tick(); await tick();
  };
  return { m, el, clickArchive };
}

/** מנהל ארכיון עם פתק פתוח, וההודעות שהעמוד קיבל. */
async function openArchive(env, note) {
  const closed = [];
  const deleted = [];
  const m = new env.sb.window.StickyNotesManager({
    archive: true, container: env.sb.document.body,
    onOverlayNoteClosed: (s) => closed.push(s), onOverlayNoteGone: (id) => deleted.push(id),
  });
  await tick();
  const el = m.openOverlayNote(Object.assign({ title: 'שם', color: 'yellow', size: { width: 300, height: 240 } }, note));
  return { m, el, closed, deleted };
}

check('ארכיון: יעד רביעי — בלי קאש, עם כתובת משלו, ואינו מתיישב עם יעד אחר', () => {
  const m = new StickyNotesManager({ archive: true });
  eq(m.archiveMode, true, 'archiveMode');
  eq(m._scopeUrl, '/api/sticky-notes/archive', 'scopeUrl');
  eq(m._cacheKey, null, 'אין קאש — פתק אחד נשלף מהשרת בכל פתיחה');
  let threw = false;
  try { new StickyNotesManager({ archive: true, board: 'b1' }); } catch (_) { threw = true; }
  eq(threw, true, 'ארכיון ולוח יחד — חריגה, כמו כל שני יעדים');
  threw = false;
  try { new StickyNotesManager({ archive: 'yes' }); } catch (_) { threw = true; }
  eq(threw, true, 'רק true מפעיל ארכיון; ערך אחר הוא "אין יעד"');
});

check('ארכיון: הפתק הפתוח צמוד למסך תמיד — גם כשבמסמך כתוב אחרת', () => {
  // ``line_start`` שסוכן כתב על פתק ארכיון היה מעביר אותו ל-anchored, מול עוגן שאינו קיים.
  const m = new StickyNotesManager({ archive: true });
  eq(m._resolveMode({ mode: 'surface' }), 'screen', 'surface');
  eq(m._resolveMode({ mode: 'anchored', line_start: 12 }), 'screen', 'anchored');
});

check('ארכיון: הפתק נפתח במרכז המסך, כחלון, בלי 📌 ובלי 🗃️ בתפריט', async () => {
  const env = archiveSandbox();
  const { el } = await openArchive(env, { id: 'ar1', is_minimized: true, position: { x: 5, y: 5 } });
  eq(el.getAttribute('role'), 'dialog', 'role=dialog');
  eq(el.style.left, `${(1024 - 300) / 2}px`, 'אופקית במרכז — ולא במיקום שבמסמך');
  eq(el.classList.contains('is-minimized'), false, 'מיזעור שנשמר לפני ההעברה אינו חל');
  const row = el.querySelector('.sticky-note-actions').children.map((c) => c.textContent);
  eq(row.includes('📌'), false, `אין 📌 — ${row.join(' ')}`);
  el.querySelector('.sticky-note-more')._listeners.click(clickEv());
  const items = el.querySelector('.sticky-note-menu').querySelectorAll('.sticky-note-menu-item');
  eq(menuIds(items), 'md-tools reminder', 'בתפריט כלי MD ו-🔔, בלי 🗃️ — הפתק כבר בארכיון, והתוכן נערך בו');
});

check('ארכיון: "—" סוגר ומוסר לעמוד את השם והצבע העדכניים', async () => {
  const env = archiveSandbox();
  const { m, el, closed } = await openArchive(env, { id: 'ar2', title: 'ישן', color: 'blue' });
  m.notes.get('ar2').data.title = 'חדש';
  actionBtn(el, '—')._listeners.click(clickEv());
  await tick(); await tick();
  eq(closed.length, 1, 'העמוד קיבל הודעה אחת');
  eq(closed[0].id, 'ar2', 'id');
  eq(closed[0].title, 'חדש', 'השם שבפתק עכשיו');
  eq(/^#[0-9a-f]{6}$/i.test(closed[0].color), true, `צבע כ-hex — ${closed[0].color}`);
  eq(m.notes.has('ar2'), false, 'הפתק ירד');
  eq(env.requests.some((r) => r.body && 'is_minimized' in r.body), false, 'ומיזעור לא נכתב');
});

/**
 * נגיעה ברקע של הפתק הפתוח, כמו שהדפדפן מריץ אותה: ``pointerdown`` ואז ``click``, שניהם על הרקע,
 * דרך המאזינים שהמנהל רשם על המכל. ``between`` רץ בין השניים — שם הדפדפן מעביר את הפוקוס.
 */
function tapBackdrop(env, { between } = {}) {
  const body = env.sb.document.body;
  let backdrop = body.querySelector('.note-overlay-backdrop');
  if (!backdrop) { backdrop = new FakeEl('div'); backdrop.className = 'note-overlay-backdrop'; body.appendChild(backdrop); }
  const press = { target: backdrop };
  body._listeners.pointerdown(press);
  if (between) between();
  const click = { target: backdrop, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
  body._listeners.click(click);
  return click;
}

check('פתק פתוח מעל עמוד: נגיעה ברקע בזמן עריכה רק יוצאת מהעריכה — הנגיעה מטופלת, והמיקוד עובר לפתק', async () => {
  // נופל על הקוד שלפני: אין מאזין על המכל, והעמוד סגר את הפתק בכל נגיעה ברקע.
  const env = archiveSandbox();
  const { m, el, closed } = await openArchive(env, { id: 'ov1', content: '# כותרת\nשורה' });
  eq(env.sb.document.body._listenerOpts.click, true, 'בשלב הלכידה — לפני המאזין של העמוד על הרקע');
  const textarea = el.querySelector('.sticky-note-content');
  textarea.focus();
  textarea._fire('focus');
  eq(m.notes.get('ov1').editing, true, 'מצב העריכה ברשומה');
  // הדפדפן לא העביר את הפוקוס בנגיעה (יש כאלה, על אלמנט שאינו ניתן למיקוד): המנהל מוציא מעריכה בעצמו.
  const click = tapBackdrop(env);
  eq(click.defaultPrevented, true, 'הנגיעה מטופלת — העמוד אינו סוגר');
  eq(FakeEl.focused === el, true, 'המיקוד על הפתק, ולא על התיבה או על body');
  eq(m.notes.has('ov1'), true, 'הפתק פתוח');
  eq(closed.length, 0, 'ולא נסגר');
});

check('פתק פתוח מעל עמוד: המצב נקרא ברגע הנגיעה — גם כשה-blur כבר רץ עד ה-click', async () => {
  // נופל על בדיקה שנעשית רק ב-``click``: בדפדפן ה-``blur`` רץ בין ``pointerdown`` ל-``click``, ועד אז
  // ``entry.editing`` כבר ``false`` — והנגיעה הייתה סוגרת.
  const env = archiveSandbox();
  const { m, el } = await openArchive(env, { id: 'ov2', content: 'טקסט רגיל, בלי תצוגה מרונדרת' });
  const textarea = el.querySelector('.sticky-note-content');
  textarea.focus();
  textarea._fire('focus');
  // בדפדפן: ברירת המחדל של ``mousedown`` מעבירה את הפוקוס, וה-``blur`` רץ לפני ה-``click``.
  const click = tapBackdrop(env, { between: () => { textarea.blur(); textarea._fire('blur'); } });
  eq(m.notes.get('ov2').editing, false, 'בקרה: עד ה-click הפתק כבר לא בעריכה');
  eq(click.defaultPrevented, true, 'הייתה בעריכה ברגע הנגיעה — הנגיעה מטופלת, גם בפתק טקסט רגיל');
});

check('פתק פתוח מעל עמוד: בתצוגה — הנגיעה אינה מטופלת, והעמוד סוגר', async () => {
  const env = archiveSandbox();
  const { m } = await openArchive(env, { id: 'ov3', content: '# כותרת' });
  eq(m.notes.get('ov3').editing === true, false, 'בקרה: לא בעריכה');
  const click = tapBackdrop(env);
  eq(click.defaultPrevented, false, 'לא מטופלת');
  // והנגיעה הבאה אינה "זוכרת" עריכה ישנה: המצב נקרא מחדש בכל ``pointerdown``.
  eq(tapBackdrop(env).defaultPrevented, false, 'גם השנייה');
});

check('פתק פתוח מעל עמוד: בעריכת השם — הנגיעה רק יוצאת מעריכת השם', async () => {
  const env = archiveSandbox();
  const { m, el } = await openArchive(env, { id: 'ov4', content: 'x' });
  m._setTitleEditing(el, true);
  eq(m.notes.get('ov4').titleEditing, true, 'מצב עריכת השם ברשומה');
  const click = tapBackdrop(env);
  eq(click.defaultPrevented, true, 'מטופלת');
  eq(el.classList.contains('is-editing-title'), false, 'עריכת השם נגמרה');
  eq(m.notes.get('ov4').titleEditing, false, 'וברשומה');
  eq(m.notes.has('ov4'), true, 'הפתק פתוח');
});

check('פתק פתוח מעל עמוד: נגיעה שאינה על הרקע — בתוך הפתק — אינה של המנגנון', async () => {
  const env = archiveSandbox();
  const { m, el } = await openArchive(env, { id: 'ov5', content: 'x' });
  const textarea = el.querySelector('.sticky-note-content');
  textarea.focus();
  textarea._fire('focus');
  const body = env.sb.document.body;
  body._listeners.pointerdown({ target: textarea });
  const click = { target: textarea, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
  body._listeners.click(click);
  eq(click.defaultPrevented, false, 'לחיצה בתוך הפתק נשארת של הפתק');
  eq(m.notes.get('ov5').editing, true, 'והעריכה נמשכת');
});

check('הרקע של פתק פתוח: מחלקה אחת — במנהל, ב-CSS ובשני העמודים', () => {
  // ``OVERLAY_BACKDROP_CLASS`` ב-``sticky-notes.js`` הוא עותק של מחלקה שה-CSS מגדיר והעמודים נותנים לרקע.
  // עותק שני מותר רק כשיש מה שיצעק כשהם נפרדים (amir-bug-patterns, R6) — וזה מה שצועק.
  const read = (...p) => fs.readFileSync(path.join(__dirname, '..', ...p), 'utf8');
  const cls = /const OVERLAY_BACKDROP_CLASS = '([^']+)';/.exec(read('webapp', 'static', 'js', 'sticky-notes.js'));
  eq(!!cls, true, 'בקרה: הקבוע נמצא');
  const name = cls[1];
  eq(read('webapp', 'static', 'css', 'note-cards.css').includes(`.${name} {`), true, 'note-cards.css מגדיר אותה');
  eq(read('webapp', 'templates', 'note_archive.html').includes(`class="${name}"`), true, 'הרקע בעמוד הארכיון');
  eq(read('webapp', 'static', 'js', 'files-page-notes.js').includes(`backdrop.className = '${name}';`), true,
     'הרקע בעמוד הקבצים');
});

/** חלון אישור המחיקה הפתוח (``_openDeleteConfirm``), והחלקים שלו — דרך המחלקות, כמו שהמשתמש רואה אותו. */
function deleteDialog(sb) {
  const modal = sb.document.body.querySelector('.sticky-confirm-modal');
  if (!modal) return null;
  const q = (sel) => modal.querySelector(sel);
  return {
    modal, card: q('.sticky-confirm-card'), backdrop: q('.sticky-confirm-backdrop'), title: q('.sticky-confirm-title-text'),
    name: q('.sticky-confirm-name'), swatch: q('.sticky-confirm-swatch'), text: q('.sticky-confirm-text'),
    status: q('.sticky-confirm-status'), cancel: q('.sticky-confirm-cancel'), del: q('.sticky-confirm-delete'),
    buttons: q('.sticky-confirm-actions').children.map((b) => b.textContent),
  };
}
const deleteRequests = (requests) => requests.filter((r) => r.method === 'DELETE');
/** קובץ מהריפו, כטקסט. */
const repoFile = (...p) => fs.readFileSync(path.join(__dirname, '..', ...p), 'utf8');
/** × ואז "מחיקה" בחלון — מה שהמשתמש עושה. מחזיר את החלון, לבדיקות שממשיכות ממנו. */
async function deleteThroughDialog(env, el) {
  actionBtn(el, '×')._listeners.click(clickEv());
  const dlg = deleteDialog(env.sb);
  await dlg.del._listeners.click(clickEv());
  return dlg;
}

check('ארכיון: × מוחק, והעמוד מוריד את הכרטיס רק אחרי שהשרת אישר', async () => {
  const env = archiveSandbox((req) => (req.method === 'DELETE' ? [200, { ok: true }] : [200, { ok: true }]));
  const { m, el, deleted } = await openArchive(env, { id: 'ar3' });
  await deleteThroughDialog(env, el);
  eq(deleted.join(), 'ar3', 'העמוד קיבל את המזהה');
  eq(m.notes.has('ar3'), false, 'הפתק ירד');
  eq(deleteDialog(env.sb), null, 'והחלון נסגר');
});

check('מחיקה שנכשלה בשרת: הפתק נשאר, החלון נשאר פתוח עם הסיבה ו"נסו שוב", והעמוד לא מוריד כרטיס', async () => {
  // הכשל מוצג **בחלון** (הכרעת המשתמש). עד דצמבר 2026 האישור היה ``confirm`` שנעלם ברגע הלחיצה: הפתק נשאר במקום, והכשל
  // הגיע בטוסט — ועל הצורה הזו הבדיקה נופלת. (ההסרה של הפתק גם כשהשרת ענה 500 היא צורה מוקדמת יותר, שתוקנה בנובמבר 2026.)
  const env = archiveSandbox((req) => (req.method === 'DELETE' ? [500, { ok: false }] : [200, { ok: true }]));
  const { m, el, deleted } = await openArchive(env, { id: 'ar4' });
  const dlg = await deleteThroughDialog(env, el);
  eq(m.notes.has('ar4'), true, 'הפתק נשאר');
  eq(deleted.length, 0, 'העמוד לא קיבל הודעת מחיקה');
  eq(deleteDialog(env.sb) !== null, true, 'החלון נשאר פתוח');
  eq(dlg.status.hidden, false, 'שורת הסיבה גלויה');
  eq(dlg.status.textContent, 'המחיקה נכשלה — נסו שוב.', 'הסיבה');
  eq([dlg.del.textContent, dlg.del.disabled, dlg.cancel.disabled].join('|'), 'נסו שוב|false|false', 'הכפתורים נדלקו');
  eq(env.toasts.length, 0, 'בלי טוסט — הסיבה בחלון');
});

check('מחיקה של פתק שכבר אינו קיים (404): המסך מתיישר עם השרת, בלי התפוררות', async () => {
  const env = archiveSandbox((req) => (req.method === 'DELETE' ? [404, { ok: false }] : [200, { ok: true }]));
  const { m, el, deleted } = await openArchive(env, { id: 'ar5' });
  const crumbled = [];
  m._crumbleNote = (node) => crumbled.push(node);
  await deleteThroughDialog(env, el);
  eq(m.notes.has('ar5'), false, 'הפתק ירד');
  eq(deleted.join(), 'ar5', 'והכרטיס יורד');
  eq(crumbled.length, 0, 'פתק שנמחק ממקום אחר יורד בשקט');
});

check('מחיקה: × פותח חלון של הפתק — לא confirm של הדפדפן, ושום בקשה עוד לא יצאה', async () => {
  // נופל על הצורה הקודמת: ``confirm('למחוק את הפתק?')`` ואחריו מחיקה.
  const env = archiveSandbox();
  const asked = [];
  env.sb.confirm = (q) => { asked.push(q); return true; };
  const { el } = await openArchive(env, { id: 'ar7', title: 'קניות לסוף השבוע', color: 'green_light' });
  actionBtn(el, '×')._listeners.click(clickEv());
  eq(asked.length, 0, 'confirm לא נקרא');
  eq(deleteRequests(env.requests).length, 0, 'עוד לא נשלחה מחיקה');
  const dlg = deleteDialog(env.sb);
  eq(dlg !== null, true, 'החלון פתוח');
  eq(dlg.modal.tagName, 'dialog', '<dialog>');
  eq(dlg.modal.getAttribute('role'), 'alertdialog', 'role');
  eq(dlg.modal.getAttribute('aria-labelledby'), dlg.title.getAttribute('id'), 'הכותרת היא השם שלו');
  eq(dlg.modal.hasAttribute('open'), true, 'בלי showModal (ה-DOM המדומה) — open רגיל');
  eq(dlg.modal.getAttribute('dir'), 'rtl', 'הכיוון מוצהר על החלון');
  eq(dlg.title.textContent, 'למחוק את הפתק?', 'הכותרת');
  eq(dlg.text.textContent, 'הפתק יימחק לגמרי, לא ניתן לשחזר.', 'הטקסט, בניסוח של המשתמש');
  eq(dlg.name.textContent, 'קניות לסוף השבוע', 'השם של הפתק');
  eq(dlg.name.getAttribute('dir'), 'auto', 'השם בכיוון של עצמו');
  eq(dlg.swatch.style.backgroundColor, '#dbffe3', 'הריבוע בצבע הפתק');
  eq(dlg.buttons.join('|'), 'ביטול|מחיקה', 'הסדר: ביטול ואז מחיקה');
  eq(dlg.status.hidden, true, 'אין סיבה לפני ניסיון');
  eq(FakeEl.focused, dlg.cancel, 'המיקוד על "ביטול" — הבחירה הבטוחה');
});

check('מחיקה: בלי שם — השם שבשדה, ואז ההצעה מהתוכן, ואז "פתק ללא כותרת"', async () => {
  const env = archiveSandbox();
  const { m, el } = await openArchive(env, { id: 'ar8', title: '', content: '# רעיון לפיצ\'ר\nגוף' });
  actionBtn(el, '×')._listeners.click(clickEv());
  eq(deleteDialog(env.sb).name.textContent, 'רעיון לפיצ\'ר', 'ההצעה של חלון הארכיון — הכותרת הראשונה');
  deleteDialog(env.sb).cancel._listeners.click(clickEv());
  el.querySelector('.sticky-note-title').value = 'שם   שעוד לא נשמר';
  actionBtn(el, '×')._listeners.click(clickEv());
  eq(deleteDialog(env.sb).name.textContent, 'שם שעוד לא נשמר', 'מה שבמסך, ולא מה שברשומה');
  deleteDialog(env.sb).cancel._listeners.click(clickEv());
  el.querySelector('.sticky-note-title').value = '';
  el.querySelector('.sticky-note-content').value = '   ';
  actionBtn(el, '×')._listeners.click(clickEv());
  eq(deleteDialog(env.sb).name.textContent, 'פתק ללא כותרת', 'כמו בחלון התזכורות');
  eq(m.notes.has('ar8'), true, 'הפתק במקומו');
});

check('מחיקה: "ביטול", Escape ונגיעה ברקע סוגרים בלי לשלוח, ו-Escape לא מגיע לעמוד', async () => {
  const env = archiveSandbox();
  const { m, el } = await openArchive(env, { id: 'ar9' });
  actionBtn(el, '×')._listeners.click(clickEv());
  deleteDialog(env.sb).cancel._listeners.click(clickEv());
  eq(deleteDialog(env.sb), null, '"ביטול" סגר');
  actionBtn(el, '×')._listeners.click(clickEv());
  deleteDialog(env.sb).backdrop._listeners.click(clickEv());
  eq(deleteDialog(env.sb), null, 'הרקע סגר');
  actionBtn(el, '×')._listeners.click(clickEv());
  eq(env.docKeys.size, 1, 'מאזין מקשים אחד, בשלב הלכידה');
  const stopped = [];
  for (const fn of env.docKeys) {
    fn({ key: 'Escape', preventDefault() { stopped.push('preventDefault'); }, stopPropagation() { stopped.push('stopPropagation'); } });
  }
  eq(deleteDialog(env.sb), null, 'Escape סגר');
  eq(stopped.includes('stopPropagation'), true, 'ולא הגיע לעמוד — שם Escape סוגר את הפתק הפתוח');
  eq(env.docKeys.size, 0, 'המאזין הוסר');
  eq(deleteRequests(env.requests).length, 0, 'שום מחיקה לא נשלחה');
  eq(m.notes.has('ar9'), true, 'הפתק במקומו');
});

check('מחיקה: בזמן שהשרת מוחק — "מוחק…", הכפתורים כבויים, והחלון אינו נסגר ב-Escape או ברקע', async () => {
  let answer = null;
  const env = archiveSandbox();
  env.sb.fetch = (url, init) => {
    env.requests.push({ url: String(url), method: (init && init.method) || 'GET' });
    return new Promise((resolve) => { answer = resolve; });
  };
  const { m, el } = await openArchive(env, { id: 'ar10' });
  actionBtn(el, '×')._listeners.click(clickEv());
  const dlg = deleteDialog(env.sb);
  const pending = dlg.del._listeners.click(clickEv());
  await tick();
  eq([dlg.del.textContent, dlg.del.disabled, dlg.cancel.disabled].join('|'), 'מוחק…|true|true', 'מצב ההמתנה');
  dlg.backdrop._listeners.click(clickEv());
  for (const fn of env.docKeys) fn({ key: 'Escape', preventDefault() {}, stopPropagation() {} });
  eq(deleteDialog(env.sb) !== null, true, 'החלון נשאר');
  dlg.del._listeners.click(clickEv());
  actionBtn(el, '×')._listeners.click(clickEv());
  eq(deleteRequests(env.requests).length, 1, 'לחיצה נוספת — ו-× של אותו פתק — אינן שולחות מחיקה שנייה');
  eq(deleteDialog(env.sb).modal, dlg.modal, 'עדיין אותו חלון');
  answer({ ok: true, status: 200, json: async () => ({ ok: true }) });
  await pending;
  eq(m.notes.has('ar10'), false, 'אחרי האישור הפתק ירד');
  eq(deleteDialog(env.sb), null, 'והחלון נסגר');
});

check('מחיקה: "נסו שוב" אחרי כשל שולח שוב, ואחרי הצלחה החלון נסגר', async () => {
  let fail = true;
  const env = archiveSandbox((req) => (req.method === 'DELETE' ? (fail ? [500, { ok: false }] : [200, { ok: true }]) : [200, { ok: true }]));
  const { m, el, deleted } = await openArchive(env, { id: 'ar11' });
  const dlg = await deleteThroughDialog(env, el);
  eq(FakeEl.focused, dlg.del, 'המיקוד על "נסו שוב"');
  fail = false;
  await dlg.del._listeners.click(clickEv());
  eq(deleteRequests(env.requests).length, 2, 'שתי בקשות');
  eq(m.notes.has('ar11'), false, 'הפתק ירד');
  eq(deleted.join(), 'ar11', 'והכרטיס');
  eq(deleteDialog(env.sb), null, 'החלון נסגר');
});

check('מחיקה: בלי תשובה — הסיבה אומרת שלא התקבל אישור, ולא שהבקשה לא הגיעה', async () => {
  // רשת שנפלה או תקרת הזמן: הבקשה אולי כבר הגיעה לשרת והמחיקה קרתה. נופל על הניסוח הקודם, "המחיקה לא הגיעה לשרת".
  const env = archiveSandbox();
  env.sb.fetch = async () => { throw new TypeError('Failed to fetch'); };
  const { m, el } = await openArchive(env, { id: 'ar12' });
  const dlg = await deleteThroughDialog(env, el);
  eq(dlg.status.textContent, 'לא התקבל אישור על המחיקה — נסו שוב.', 'הסיבה');
  eq(m.notes.has('ar12'), true, 'הפתק נשאר');
});

check('מחיקה: הנעילה של הפתק ולא של החלון — חלון של פתק אחר באמצע, ו-× של הפתק הראשון אינו שולח מחיקה שנייה', async () => {
  // נופל על הנעילה הקודמת, שבדקה את החלון הפתוח (``openDeleteConfirm.busy``): החלון של B החליף את של A, ו-× של A שלח שוב.
  const answers = [];
  const env = archiveSandbox();
  env.sb.fetch = (url, init) => {
    env.requests.push({ url: String(url), method: (init && init.method) || 'GET' });
    return new Promise((resolve) => { answers.push(resolve); });
  };
  const a = await openArchive(env, { id: 'ar20', title: 'פתק א' });
  const b = await openArchive(env, { id: 'ar21', title: 'פתק ב' });
  actionBtn(a.el, '×')._listeners.click(clickEv());
  const pending = deleteDialog(env.sb).del._listeners.click(clickEv());
  await tick();
  actionBtn(b.el, '×')._listeners.click(clickEv());
  eq(deleteDialog(env.sb).name.textContent, 'פתק ב', 'החלון של B פתוח');
  actionBtn(a.el, '×')._listeners.click(clickEv());
  eq(deleteDialog(env.sb).name.textContent, 'פתק ב', 'עדיין החלון של B — × של A לא פתח חלון');
  // ומה שהמשתמש היה עושה בחלון שנפתח, אילו נפתח: "מחיקה". בחלון של B זו מחיקה של B — בקשה של פתק אחר.
  deleteDialog(env.sb).del._listeners.click(clickEv());
  eq(deleteRequests(env.requests).filter((r) => r.url.endsWith('/ar20')).length, 1, 'מחיקה אחת של A');
  answers.forEach((answer) => answer({ ok: true, status: 200, json: async () => ({ ok: true }) }));
  await pending;
  eq(a.m.notes.has('ar20'), false, 'A ירד כשהשרת אישר');
});

check('מחיקה: _deleteNoteEl פעמיים — בקשה אחת והבטחה אחת, וכשל משחרר את הנעילה ל"נסו שוב"', async () => {
  let fail = true;
  const env = archiveSandbox((req) => (req.method === 'DELETE' ? (fail ? [500, { ok: false }] : [200, { ok: true }]) : [200, { ok: true }]));
  const { m, el } = await openArchive(env, { id: 'ar22' });
  const first = m._deleteNoteEl(el);
  const second = m._deleteNoteEl(el);
  eq(first === second, true, 'אותה הבטחה');
  const answer = await first;
  eq(deleteRequests(env.requests).length, 1, 'בקשה אחת');
  eq(answer.gone, false, 'הכשל חוזר');
  eq(m.notes.get('ar22').deleting, null, 'הנעילה שוחררה');
  fail = false;
  eq((await m._deleteNoteEl(el)).gone, true, 'ניסיון חוזר שולח, ומוחק');
  eq(deleteRequests(env.requests).length, 2, 'שתי בקשות בסך הכול');
});

check('מחיקה: חריגה בזרימה — מצב משלה ולוג מלא, ולא "המחיקה נכשלה" של הרשת', async () => {
  // ``_deleteNoteEl`` מחזיר כשל כערך ואינו זורק, ולכן זריקה היא באג. נופל על הצורה הקודמת: החלון נשאר "נסו שוב" בלי סיבה,
  // והחריגה עלתה מהלחיצה בלי לוג משלה.
  const env = archiveSandbox();
  const { m, el } = await openArchive(env, { id: 'ar23' });
  m._sendNoteDelete = async () => { throw new TypeError('באג בזרימה'); };
  const errors = [];
  const realError = console.error;
  console.error = (...args) => errors.push(args);
  let dlg;
  try {
    dlg = await deleteThroughDialog(env, el);
  } finally {
    console.error = realError;
  }
  eq(dlg.status.textContent, 'משהו השתבש, ולא ברור אם הפתק נמחק. נסו שוב, או רעננו את העמוד.', 'הודעה משלה');
  eq([dlg.del.textContent, dlg.del.disabled, dlg.cancel.disabled].join('|'), 'נסו שוב|false|false', 'הכפתורים נדלקו');
  eq(errors.length, 1, 'לוג אחד');
  eq(String(errors[0][2] && errors[0][2].message), 'באג בזרימה', 'עם החריגה עצמה');
  eq(m.notes.get('ar23').deleting, null, 'והנעילה שוחררה');
});

check('מחיקה: פירוק המנהל סוגר את החלון שלו, ואינו מבטל מחיקה שכבר יצאה', async () => {
  // ``AbortController`` של Node, ו-``fetch`` שנדחה כשהאות מתבטל — כמו בדפדפן. בלעדיהם ``_apiFetch`` יוצא בלי אות, וביטול
  // של הבקשה בפירוק לא היה נראה כאן בכלל: הסגירה של החלון והביטול של הבקשה נראו אותו דבר.
  let answer = null;
  let signal = null;
  const env = archiveSandbox();
  env.sb.AbortController = AbortController;
  env.sb.fetch = (url, init) => {
    env.requests.push({ url: String(url), method: (init && init.method) || 'GET' });
    return new Promise((resolve, reject) => {
      answer = resolve;
      if (init && init.method === 'DELETE') signal = init.signal || null;
      if (init && init.signal) init.signal.addEventListener('abort', () => reject(new Error('AbortError')));
    });
  };
  const { m, el } = await openArchive(env, { id: 'ar24' });
  actionBtn(el, '×')._listeners.click(clickEv());
  const pending = deleteDialog(env.sb).del._listeners.click(clickEv());
  await tick();
  eq(!!signal, true, 'בקרה: המחיקה יצאה עם אות ביטול');
  const gone = m.destroy();
  eq(deleteDialog(env.sb), null, 'החלון נסגר מיד, לפני ריקון התור');
  eq(env.docKeys.size, 0, 'ומאזין המקשים שלו הוסר');
  await tick();
  eq(signal.aborted, false, 'והבקשה לא בוטלה');
  answer({ ok: false, status: 500, json: async () => ({ ok: false }) });
  await pending;
  await gone;
  eq(deleteRequests(env.requests).length, 1, 'הבקשה לא בוטלה ולא נשלחה שוב');
  eq(env.toasts.map((t) => t.message).join(), 'המחיקה נכשלה — נסו שוב.', 'והכשל שלה מגיע בטוסט');
});

/** מחיקה שממתינה לתשובה: ``answer`` עונה לה. ``touched`` — מה שהמנהל עשה במסך אחרי התשובה (התפוררות, הסרה). */
async function heldDelete(id) {
  let answer = null;
  const env = archiveSandbox();
  env.sb.fetch = (url, init) => {
    env.requests.push({ url: String(url), method: (init && init.method) || 'GET' });
    return new Promise((resolve) => { answer = resolve; });
  };
  const opened = await openArchive(env, { id });
  const { m, el } = opened;
  actionBtn(el, '×')._listeners.click(clickEv());
  const pending = deleteDialog(env.sb).del._listeners.click(clickEv());
  await tick();
  const touched = [];
  m._crumbleNote = () => touched.push('crumble');
  const left = m._noteLeftSurface.bind(m);
  m._noteLeftSurface = (...a) => { touched.push('left'); return left(...a); };
  const ok = () => answer({ ok: true, status: 200, json: async () => ({ ok: true }) });
  return Object.assign(opened, { env, pending, touched, ok });
}

check('מחיקה: תשובה שמגיעה אחרי פירוק המנהל אינה נוגעת במסך — לא התפוררות, לא הסרה ולא טוסט', async () => {
  // כמו כל המשך של ``await`` במנהל (``_refreshReminder``, השרשורים). בדפדפן הריפו פירוק הוא החלפת קובץ: ההתפוררות
  // הייתה רצה מעל הקובץ הבא, וההסרה הייתה כותבת במנהל מת.
  const t = await heldDelete('ar30');
  const gone = t.m.destroy();
  t.ok();
  await t.pending;
  await gone;
  eq(t.touched.join(), '', 'המנהל שפורק אינו נוגע במסך');
  eq(t.deleted.length, 0, 'וגם לא בכרטיס של העמוד');
  eq(t.env.toasts.length, 0, 'והצלחה אינה מגיעה בטוסט');
});

check('מחיקה: פתק שירד בדרך אחרת בזמן שהמחיקה בדרך — התשובה אינה מתפוררת ואינה מורידה אותו שוב', async () => {
  // נמחק או עבר ממכשיר אחר, והדגימה הורידה אותו (``_removeNoteLocally``). הרשומה שהבקשה יצאה ממנה כבר אינה.
  const t = await heldDelete('ar31');
  t.m._removeNoteLocally(t.el);
  eq(deleteDialog(t.env.sb), null, 'בקרה: החלון נסגר כשהפתק ירד');
  t.ok();
  await t.pending;
  eq(t.touched.join(), '', 'אין התפוררות של פתק שכבר אינו במסך, ואין הסרה שנייה');
  eq(t.env.toasts.length, 0, 'ואין טוסט');
});

check('מחיקה: הצלחה סוגרת את החלון בעצמה — גם כשהפתק לא ירד דרך _removeNoteLocally', async () => {
  // ``_removeNoteLocally`` סוגר אותו כשהפתק יורד; ההצלחה אינה תלויה בזה, והחלון לא נשאר "מוחק…" עם כפתורים כבויים.
  const env = archiveSandbox();
  const { m, el } = await openArchive(env, { id: 'ar32' });
  m._noteLeftSurface = () => {};
  await deleteThroughDialog(env, el);
  eq(deleteDialog(env.sb), null, 'החלון נסגר');
  eq(env.docKeys.size, 0, 'ומאזין המקשים שלו הוסר');
});

check('מחיקה: פתק שחלון המחיקה שלו פתוח, או שהמחיקה שלו בדרך, אינו נבנה מחדש כשהרשימה מהשרת מגיעה', async () => {
  // הפתק הוצג מהקאש, ו-× נלחץ לפני שהרשימה הגיעה — כמו חלון התזכורת. בנייה מחדש הייתה סוגרת את החלון מתחת לאצבע,
  // ובאמצע מחיקה — מחליפה את הרשומה, עם הנעילה. הבקרה: בלי חלון ובלי מחיקה, אותו פתק כן נבנה מחדש.
  for (const state of ['none', 'window', 'deleting']) {
    const t = await reminderNote();
    t.sb.document.body = new FakeEl('body');
    const before = t.el;
    if (state === 'window') {
      actionBtn(before, '×')._listeners.click(clickEv());
      eq(deleteDialog(t.sb) !== null, true, 'בקרה: החלון נפתח לפני שהרשימה הגיעה');
    }
    if (state === 'deleting') t.m.notes.get(REMINDER_NOTE).deleting = new Promise(() => {});
    t.answerWith(() => jsonResponse({ ok: true, notes: [{ id: REMINDER_NOTE, content: '', position: { x: 0, y: 0 } }] }));
    await t.m.loadNotes();
    const after = t.m.notes.get(REMINDER_NOTE).el;
    eq(after === before, state !== 'none', state === 'none' ? 'בקרה: בלי חלון ובלי מחיקה הפתק נבנה מחדש' : `${state} — אותו אלמנט`);
    if (state === 'window') eq(deleteDialog(t.sb) !== null, true, 'והחלון נשאר פתוח');
  }
});

check('מחיקה: מנהל שהתחיל להתפרק אינו פותח חלון — גם כש-× עוד במסך', async () => {
  // ``destroy`` סוגר את החלון שלו ואז ממתין לריקון התור; בזמן הזה הפתקים עוד במסך. חלון שהיה נפתח אז לא היה נסגר.
  const env = archiveSandbox();
  const { m, el } = await openArchive(env, { id: 'ar33' });
  const gone = m.destroy();
  actionBtn(el, '×')._listeners.click(clickEv());
  eq(deleteDialog(env.sb), null, 'אין חלון');
  await gone;
  eq(deleteDialog(env.sb), null, 'וגם אחרי הפירוק');
  eq(env.docKeys.size, 0, 'ואין מאזין מקשים שנשאר');
  eq(deleteRequests(env.requests).length, 0, 'ושום מחיקה לא יצאה');
});

check('מחיקה: שם וצבע שהשרת שינה בזמן שהחלון פתוח מתעדכנים בחלון — אותו חלון', async () => {
  // הפתק הוצג מהקאש בלי שם ובצהוב, ו-× נלחץ לפני שהרשימה הגיעה. הפיוס (``loadNotes`` אינו בונה אותו מחדש) מחיל שם
  // וצבע חדשים, והחלון מציג את מה שהמשתמש מוחק עכשיו.
  const t = await reminderNote();
  t.sb.document.body = new FakeEl('body');
  actionBtn(t.el, '×')._listeners.click(clickEv());
  const before = deleteDialog(t.sb);
  eq(before.name.textContent, 'פתק ללא כותרת', 'בקרה: לפני הרשימה — בלי שם');
  t.answerWith(() => jsonResponse({ ok: true, notes: [
    { id: REMINDER_NOTE, content: '', title: 'רשימת קניות', color: 'green_light', position: { x: 0, y: 0 } }] }));
  await t.m.loadNotes();
  const after = deleteDialog(t.sb);
  eq(after.modal === before.modal, true, 'אותו חלון');
  eq(after.name.textContent, 'רשימת קניות', 'השם החדש');
  eq(after.swatch.style.backgroundColor, '#dbffe3', 'והצבע החדש');
});

check('מחיקה: <dialog> אמיתי — showModal, cancel וסגירה של הדפדפן עוברים באותו מסלול', async () => {
  const env = archiveSandbox();
  const calls = [];
  const make = env.sb.document.createElement;
  env.sb.document.createElement = (tag) => {
    const node = make(tag);
    if (tag === 'dialog') {
      node.open = false;
      node.showModal = () => { calls.push(node.isConnectedTo || (node.parentNode ? 'connected' : 'detached')); node.open = true; };
      node.close = () => { node.open = false; calls.push('close'); };
    }
    return node;
  };
  const { el } = await openArchive(env, { id: 'ar25' });
  actionBtn(el, '×')._listeners.click(clickEv());
  let dlg = deleteDialog(env.sb);
  eq(calls.join(), 'connected', 'showModal נקרא אחרי שהחלון חובר — אחרת InvalidStateError');
  eq(dlg.modal.hasAttribute('open'), false, 'ולא open ידני');
  let prevented = false;
  dlg.modal._listeners.cancel({ preventDefault() { prevented = true; } });
  eq(prevented, true, 'cancel מבוטל — הסגירה שלנו');
  eq(deleteDialog(env.sb), null, 'ו-cancel סוגר כשאין מחיקה בדרך');
  eq(calls.join(), 'connected,close', 'דרך close() של הדיאלוג');
  actionBtn(el, '×')._listeners.click(clickEv());
  dlg = deleteDialog(env.sb);
  dlg.modal.open = false;   // הדפדפן סגר בעצמו — cancel שאי אפשר לבטל
  dlg.modal._listeners.close({});
  eq(deleteDialog(env.sb), null, 'סגירה של הדפדפן מנקה את החלון');
  eq(env.docKeys.size, 0, 'ואת מאזין המקשים');
});

check('מחיקה: פתק שיורד בדרך אחרת בזמן שהחלון פתוח — החלון שלו נסגר', async () => {
  // למשל נמחק ממכשיר אחר והגיע בדגימה. בלי זה "מחיקה" בחלון הייתה שולחת בקשה על פתק שאינו במסך.
  const env = archiveSandbox();
  const { m, el } = await openArchive(env, { id: 'ar13' });
  actionBtn(el, '×')._listeners.click(clickEv());
  eq(deleteDialog(env.sb) !== null, true, 'בקרה: החלון פתוח לפני שהפתק יורד');
  m._removeNoteLocally(el);
  eq(deleteDialog(env.sb), null, 'החלון נסגר');
  eq(env.docKeys.size, 0, 'ומאזין המקשים שלו הוסר');
});

check('מחיקה: הצלחה מתפוררת — רק אחרי שהשרת אישר, ולפני שהפתק יורד', async () => {
  const env = archiveSandbox((req) => (req.method === 'DELETE' ? [500, { ok: false }] : [200, { ok: true }]));
  const { m, el } = await openArchive(env, { id: 'ar14' });
  const crumbled = [];
  m._crumbleNote = (node) => crumbled.push([node, m.notes.has('ar14')]);
  await deleteThroughDialog(env, el);
  eq(crumbled.length, 0, 'כשל — בלי התפוררות');
  const ok = archiveSandbox();
  const opened = await openArchive(ok, { id: 'ar15' });
  const seen = [];
  opened.m._crumbleNote = (node) => seen.push([node === opened.el, opened.m.notes.has('ar15')]);
  await deleteThroughDialog(ok, opened.el);
  eq(JSON.stringify(seen), '[[true,true]]', 'פעם אחת, על הפתק, כשהוא עוד רשום');
});

check('מחיקה: התפוררות שזורקת אינה משאירה במסך פתק שנמחק בשרת', async () => {
  const env = archiveSandbox();
  const { m, el, deleted } = await openArchive(env, { id: 'ar16' });
  m._crumbleNote = () => { throw new Error('בנייה של השכבה נכשלה'); };
  await deleteThroughDialog(env, el);
  eq(m.notes.has('ar16'), false, 'הפתק ירד');
  eq(deleted.join(), 'ar16', 'והכרטיס');
});

check('מחיקה: חלון לפתק אחר סוגר את הקודם, וכשל של המחיקה שיצאה ממנו מגיע בטוסט', async () => {
  let answer = null;
  const env = archiveSandbox();
  env.sb.fetch = (url, init) => {
    env.requests.push({ url: String(url), method: (init && init.method) || 'GET' });
    return new Promise((resolve) => { answer = resolve; });
  };
  const a = await openArchive(env, { id: 'ar17' });
  // פתק של מנהל שני באותו עמוד: החלון הפתוח אחד בעמוד, ולא אחד למנהל. אין מלכודת מיקוד, וה-× שלו נגיש במקלדת.
  const b = await openArchive(env, { id: 'ar18' });
  actionBtn(a.el, '×')._listeners.click(clickEv());
  const pending = deleteDialog(env.sb).del._listeners.click(clickEv());
  await tick();
  actionBtn(b.el, '×')._listeners.click(clickEv());
  eq(env.sb.document.body.querySelectorAll('.sticky-confirm-modal').length, 1, 'חלון אחד בעמוד');
  answer({ ok: false, status: 500, json: async () => ({ ok: false }) });
  await pending;
  eq(env.toasts.length, 1, 'טוסט אחד');
  eq(env.toasts[0].type, 'error', 'שגיאה');
  eq(env.toasts[0].message, 'המחיקה נכשלה — נסו שוב.', 'עם הסיבה');
  eq(a.m.notes.has('ar17'), true, 'הפתק הראשון נשאר');
});

check('מחיקה: _deleteNoteEl עובר ב-_apiFetch — עם תקרת זמן', () => {
  // בלי תקרה, בקשה תקועה הייתה משאירה את החלון "מוחק…" עד רענון (wait-without-own-deadline).
  const src = repoFile('webapp', 'static', 'js', 'sticky-notes.js');
  const at = src.indexOf('async _sendNoteDelete(el){');
  eq(at >= 0, true, 'בקרה: הבקשה נמצאה');
  const body = src.slice(at, src.indexOf('    _crumbleNote(el){', at));
  eq(/this\._apiFetch\(/.test(body), true, 'דרך _apiFetch');
  eq(/[^_.a-zA-Z]fetch\(/.test(body), false, 'ולא fetch ישיר');
});

check('התפוררות: במוצר רק מחיקה שהשרת אישר מגיעה אליה', () => {
  // ``crumbleNote`` יושבת בקובץ משותף, ולכן הכלל נבדק כאן, אצל מי שקורא: קריאה אחת, דרך ``_crumbleNote``, ואליה — אחת,
  // מ-``_sendNoteDelete``. ארכיון, העברה ללוח וסגירה הם הפיכים, וקריאה משם הייתה אומרת למשתמש שהפתק נמחק לתמיד.
  const src = repoFile('webapp', 'static', 'js', 'sticky-notes.js');
  eq((src.match(/[^_.\w]crumbleNote\(/g) || []).length, 1, 'קריאה אחת לקובץ המשותף');
  eq((src.match(/this\._crumbleNote\(/g) || []).length, 1, 'וקריאה אחת למתודה של המנהל');
  const send = src.indexOf('    async _sendNoteDelete(el){');
  const end = src.indexOf('\n    }\n', send);
  const call = src.indexOf('this._crumbleNote(', send);
  eq(send >= 0 && call > send && call < end, true, 'והיא ב-_sendNoteDelete');
});

check('התפוררות: השכבה מעל הרקע של הפתק הפתוח ומתחת לטוסט — מה-CSS של שלושתם', () => {
  // בארכיון ובעמוד הקבצים ``.note-overlay`` מוסתר ברגע שהפתק יורד, ואבק מתחתיו לא היה נראה; וטוסט שנפתח באותו רגע
  // נכתב מעל האבק. הערכים נקראים מהקבצים, ולכן שינוי באחד מהם בלי השני מפיל את הבדיקה.
  const zOfRule = (css, selector) => {
    const at = css.indexOf(`${selector} {`) >= 0 ? css.indexOf(`${selector} {`) : css.indexOf(`${selector}{`);
    if (at < 0) throw new Error(`אין כלל ל-${selector}`);
    const m = /z-index:\s*(\d+)/.exec(css.slice(at, css.indexOf('}', at)));
    return m ? Number(m[1]) : NaN;
  };
  const crumble = zOfRule(repoFile('webapp', 'static', 'css', 'sticky-notes.css'), '.sticky-note-crumble');
  const overlay = zOfRule(repoFile('webapp', 'static', 'css', 'note-cards.css'), '.note-overlay');
  const toast = zOfRule(repoFile('webapp', 'static', 'css', 'toast.css'), '.ck-toast-container');
  eq(overlay < crumble && crumble < toast, true, `${overlay} < ${crumble} < ${toast}`);
});

check('reflow בלי יעד: הפתקים שהמנהל רשם — לא כל .sticky-note שבמכל', async () => {
  // ההעתק שמתפורר אחרי מחיקה נושא את המחלקה ויושב ב-body, שבתצוגת Markdown הוא המכל. נופל על הצורה הקודמת, שעברה על
  // ``container.querySelectorAll('.sticky-note')``.
  const env = archiveSandbox();
  const { m, el } = await openArchive(env, { id: 'ar19' });
  const stray = new FakeEl('div');
  stray.className = 'sticky-note';
  env.sb.document.body.appendChild(stray);
  const seen = [];
  const real = m._fitAndClampToViewport;
  m._fitAndClampToViewport = (node) => { seen.push(node); };
  const realHTMLElement = env.sb.HTMLElement;
  env.sb.HTMLElement = FakeEl;
  try {
    m._reflowWithinViewport();
  } finally {
    m._fitAndClampToViewport = real;
    env.sb.HTMLElement = realHTMLElement;
  }
  eq(seen.includes(stray), false, 'הזר לא נגע');
  eq(seen.includes(el), true, 'הפתק של המנהל כן');
});

check('ארכיון: המיקום אינו נשמר, והגודל כן', async () => {
  const env = archiveSandbox();
  const { m, el } = await openArchive(env, { id: 'ar6' });
  m._queueSave(el, { position: { x: 1, y: 2 }, size: { width: 320, height: 250 } });
  const pending = m._pending.get('ar6');
  eq('position' in pending, false, 'position הוסר');
  eq(pending.size.width, 320, 'size נשאר');
  m._pending.clear();
  m._queueSave(el, { position: { x: 3, y: 4 } });
  eq(m._pending.has('ar6'), false, 'מיקום לבדו — אין מה לשמור');
  // בקרה: בלוח המיקום כן נשמר — אחרת "הוסר" היה נכון גם לקוד ששובר את שמירת המיקום בכלל.
  const board = await boardNoteFor(archiveSandbox(), { id: 'bd6', content: '' });
  board.m._queueSave(board.el, { position: { x: 1, y: 2 } });
  eq(board.m._pending.get('bd6').position.x, 1, 'בלוח המיקום נשמר');
});

check('השם המוצע: כותרת ה-Markdown הראשונה, ואם אין — השורה הראשונה בלי סמן הבלוק', () => {
  const m = new StickyNotesManager({ board: 'sg' });
  eq(m._suggestNoteTitle('# כותרת ראשית\nגוף'), 'כותרת ראשית', 'כותרת');
  eq(m._suggestNoteTitle('פתיחה\n## כותרת שנייה'), 'כותרת שנייה', 'כותרת גוברת גם כשאינה ראשונה');
  eq(m._suggestNoteTitle('- [ ] לקנות   חלב\nעוד'), 'לקנות חלב', 'משימה, בלי הסמן, רווחים מכווצים');
  eq(m._suggestNoteTitle('> ציטוט חשוב'), 'ציטוט חשוב', 'ציטוט, בלי הסמן');
  eq(m._suggestNoteTitle('---\n\nשורה אמיתית'), 'שורה אמיתית', 'קו מפריד ושורה ריקה מדולגים');
  eq(m._suggestNoteTitle('   \n'), '', 'פתק בלי טקסט — אין הצעה');
});

check('השם המוצע מקוצר לשישים נקודות קוד בגבול מילה — ולא חותך אימוג\'י לחצי', () => {
  // ``slice(0, 60)`` היה נותן 30 אימוג'ים (60 יחידות UTF-16) — H6.
  const m = new StickyNotesManager({ board: 'sg' });
  const emoji = m._suggestNoteTitle('😀'.repeat(70));
  eq(Array.from(emoji).length, 60, 'שישים נקודות קוד');
  eq(emoji, '😀'.repeat(60), 'ואף אחת לא נחצתה');
  const words = m._suggestNoteTitle('מילה '.repeat(20));
  eq(words.split(' ').every((w) => w === 'מילה'), true, `אין מילה חתוכה — ${words}`);
  eq(Array.from(words).length <= 60, true, 'בתוך התקרה');
});

check('תקרת השם בשדה זהה ל-MAX_NOTE_TITLE בפייתון', async () => {
  // השדה סופר יחידות UTF-16 והשרת נקודות קוד — מחמיר, ולכן שם שעבר כאן אינו נדחה שם.
  const py = Number(/^MAX_NOTE_TITLE\s*=\s*(\d+)/m.exec(PY_SRC)[1]);
  const { el } = await boardNoteFor(archiveSandbox(), { id: 'cap', content: '' });
  eq(el.querySelector('.sticky-note-title').getAttribute('maxlength'), String(py), 'maxlength');
});

check('🗃️ על פתק עם שם: בקשה אחת בלי שם, הפתק יורד, והודעה עם קישור לארכיון', async () => {
  const env = archiveSandbox((req) => [200, { ok: true, already_archived: false, threads_resolved: 0 }]);
  const { m, clickArchive } = await boardNoteFor(env, { id: 'n1', title: 'יש שם', content: 'גוף' });
  await clickArchive();
  const posts = archiveRequests(env.requests);
  eq(posts.length, 1, 'בקשה אחת');
  eq(posts[0].url, '/api/sticky-notes/note/n1/archive', 'הכתובת');
  eq(JSON.stringify(posts[0].body), '{}', 'בלי שם — השרת שומר את הקיים');
  eq(modals(env.sb).length, 0, 'בלי חלון שם');
  eq(m.notes.has('n1'), false, 'הפתק ירד מהלוח');
  eq(env.toasts[0].type, 'success', 'הודעת הצלחה');
  eq(env.toasts[0].opts.link.href, '/boards/archive', 'עם קישור לעמוד הארכיון');
});

check('🗃️ על פתק בלי שם: חלון עם הצעה, והשם שאושר נשלח', async () => {
  const env = archiveSandbox(() => [200, { ok: true, already_archived: false, threads_resolved: 0 }]);
  const { m, clickArchive } = await boardNoteFor(env, { id: 'n2', content: '# רעיון לפיצ\'ר\nפרטים' });
  await clickArchive();
  eq(archiveRequests(env.requests).length, 0, 'אין בקשה לפני שם');
  const [modal] = modals(env.sb);
  eq(!!modal, true, 'החלון נפתח');
  eq(modal.querySelector('.sticky-archive-label').textContent, 'תן שם לפתק, הוא ישמש לניווט בארכיון', 'הנוסח');
  const input = modal.querySelector('.sticky-archive-input');
  eq(input.value, 'רעיון לפיצ\'ר', 'ההצעה — הכותרת');
  input.value = '  שם   שבחרתי ';
  input._listeners.input({});
  modal.querySelector('.sticky-archive-submit')._listeners.click(clickEv());
  await tick(); await tick();
  const posts = archiveRequests(env.requests);
  eq(posts.length, 1, 'בקשה אחת');
  eq(posts[0].body.title, 'שם שבחרתי', 'השם בצורה הקנונית');
  eq(m.notes.has('n2'), false, 'הפתק ירד');
});

check('חלון השם: ריק — הכפתור כבוי ו-Enter אינו שולח; ביטול — אין בקשה והפתק נשאר', async () => {
  const env = archiveSandbox(() => [200, { ok: true }]);
  const { m, clickArchive } = await boardNoteFor(env, { id: 'n3', content: '' });
  await clickArchive();
  const [modal] = modals(env.sb);
  const input = modal.querySelector('.sticky-archive-input');
  eq(input.value, '', 'אין הצעה לפתק ריק');
  eq(modal.querySelector('.sticky-archive-submit').disabled, true, 'הכפתור כבוי');
  input._listeners.keydown(keyEv('Enter'));
  await tick();
  eq(modals(env.sb).length, 1, 'Enter בשדה ריק לא סגר');
  modal.querySelector('.sticky-archive-cancel')._listeners.click(clickEv());
  await tick(); await tick();
  eq(modals(env.sb).length, 0, 'החלון נסגר');
  eq(archiveRequests(env.requests).length, 0, 'אין בקשה');
  eq(m.notes.has('n3'), true, 'הפתק נשאר');
});

check('חלון השם: Escape סוגר בלי לבעבע — בעמוד הארכיון הוא היה סוגר גם את הפתק הפתוח', async () => {
  const env = archiveSandbox(() => [200, { ok: true }]);
  const { clickArchive } = await boardNoteFor(env, { id: 'n4', content: 'x' });
  const before = new Set(env.docKeys);
  await clickArchive();
  const mine = [...env.docKeys].filter((f) => !before.has(f));
  eq(mine.length, 1, 'מאזין מקשים אחד בשלב הלכידה');
  const esc = keyEv('Escape');
  mine[0](esc);
  await tick();
  eq(esc.stopped, true, 'לא מבעבע');
  eq(modals(env.sb).length, 0, 'נסגר');
  eq([...env.docKeys].filter((f) => !before.has(f)).length, 0, 'והמאזין ירד');
});

check('חלון שם שני מבטל את הראשון: ההבטחה שלו נפתרת, והמאזין שלו יורד', async () => {
  // נופל על הצורה הקודמת: הראשון הוסר מה-DOM בלי שההבטחה שלו נפתרה — ``entry.archiving``
  // של הפתק ההוא נשאר דולק, ו-🗃️ שלו מת עד טעינה מחדש.
  const env = archiveSandbox(() => [200, { ok: true }]);
  const { m, el } = await boardNoteFor(env, { id: 'n5', content: 'x' });
  const before = new Set(env.docKeys);
  const first = m._openArchiveNameDialog(el, 'ראשון');
  const second = m._openArchiveNameDialog(el, 'שני');
  eq(await Promise.race([first, hang(50)]), null, 'הראשון בוטל ולא נתלה');
  eq(modals(env.sb).length, 1, 'חלון אחד');
  eq(modals(env.sb)[0].querySelector('.sticky-archive-input').value, 'שני', 'והוא השני');
  const mine = [...env.docKeys].filter((f) => !before.has(f));
  eq(mine.length, 1, 'מאזין מקשים אחד — של השני');
  mine[0](keyEv('Escape'));
  eq(await Promise.race([second, hang(50)]), null, 'והשני עדיין חי');
});

check('🗃️ פעמיים בזמן שהבקשה באוויר — בקשה אחת', async () => {
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const env = archiveSandbox(() => [200, { ok: true, threads_resolved: 0 }]);
  const realFetch = env.sb.fetch;
  env.sb.fetch = async (...args) => { await gate; return realFetch(...args); };
  const { m, el } = await boardNoteFor(env, { id: 'n6', title: 'שם', content: 'x' });
  const a = m._archiveNote(el);
  const b = m._archiveNote(el);
  release();
  await Promise.all([a, b]);
  eq(archiveRequests(env.requests).length, 1, 'בקשה אחת');
});

check('השרת עונה title_required לפתק שנראה עם שם: החלון נפתח, ורק אז נשלח שוב', async () => {
  const answers = [[400, { ok: false, error: 'title_required' }], [200, { ok: true, threads_resolved: 0 }]];
  const env = archiveSandbox((req) => (req.url.endsWith('/archive') ? answers.shift() : [200, { ok: true }]));
  const { m, clickArchive } = await boardNoteFor(env, { id: 'n7', title: 'שם שלא נשמר', content: 'גוף' });
  await clickArchive();
  const [modal] = modals(env.sb);
  eq(!!modal, true, 'החלון נפתח אחרי הסירוב');
  modal.querySelector('.sticky-archive-input').value = 'שם';
  modal.querySelector('.sticky-archive-submit')._listeners.click(clickEv());
  await tick(); await tick();
  const posts = archiveRequests(env.requests);
  eq(posts.length, 2, 'שתי בקשות');
  eq(posts[1].body.title, 'שם', 'השנייה עם השם');
  eq(m.notes.has('n7'), false, 'הפתק ירד');
});

check('סירוב (ארכיון מלא): הפתק נשאר, וההודעה אומרת למה', async () => {
  const env = archiveSandbox(() => [409, { ok: false, error: 'archive_quota_exceeded', max: 500 }]);
  const { m, clickArchive } = await boardNoteFor(env, { id: 'n8', title: 'שם', content: 'x' });
  await clickArchive();
  eq(m.notes.has('n8'), true, 'הפתק נשאר');
  eq(env.toasts[0].type, 'error', 'שגיאה');
  eq(env.toasts[0].message.includes('500'), true, `התקרה בהודעה — ${env.toasts[0].message}`);
});

check('השרשורים לא נסגרו (threads_resolved: null): ההעברה הצליחה, וההודעה אומרת את זה', async () => {
  const env = archiveSandbox(() => [200, { ok: true, already_archived: false, threads_resolved: null }]);
  const { m, clickArchive } = await boardNoteFor(env, { id: 'n9', title: 'שם', content: 'x' });
  await clickArchive();
  eq(m.notes.has('n9'), false, 'הפתק ירד');
  eq(env.toasts[0].type, 'warning', 'אזהרה ולא הצלחה נקייה');
});

check('🗃️: בקשה שלא חוזרת נגמרת בתקרה, והפריט חוזר לעבוד — לא מת עד רענון', async () => {
  // נופל על הצורה הקודמת של ``_postArchive``: ``fetch`` בלי תקרה, ו-``entry.archiving`` דלוק לנצח.
  const env = archiveSandbox();
  env.sb.fetch = () => new Promise(() => {});   // לא חוזרת לעולם
  const deadlines = [];
  const realSetTimeout = env.sb.setTimeout;
  env.sb.setTimeout = (fn, ms) => (ms === 15000 ? (deadlines.push(fn), 0) : realSetTimeout(fn, ms));
  const { m, el } = await boardNoteFor(env, { id: 'dl1', title: 'שם', content: 'x' });
  const run = m._archiveNote(el);
  await tick(); await tick();
  eq(m.notes.get('dl1').archiving, true, 'בקרה: בזמן ההמתנה הדגל דלוק');
  eq(deadlines.length, 1, 'נרשמה תקרה אחת');
  deadlines[0]();
  await run;
  eq(m.notes.get('dl1').archiving, false, 'הדגל נכבה בתקרה');
  eq(env.toasts[0].type, 'error', 'והמשתמש יודע שזה לא עבר');
  env.sb.setTimeout = realSetTimeout;
});

/**
 * מה שנשמר לפתק בבקשות ``PUT``. ``withContentB64`` שולח ``content_b64``, ובלי קידוד זמין (כמו בסנדבוקס הזו) משאיר
 * את ``content`` — ולכן שתי הצורות נקראות.
 */
const savedContents = (requests, id) => requests
  .filter((r) => r.method === 'PUT' && r.url.endsWith(`/note/${id}`) && r.body)
  .map((r) => (typeof r.body.content_b64 === 'string'
    ? Buffer.from(r.body.content_b64, 'base64').toString('utf8') : r.body.content))
  .filter((c) => typeof c === 'string');

/**
 * בקשה שעונה על ``matches`` מוחזקת עד ``release``, וכל השאר עוברות כרגיל — לבחור את הסדר שבו השרת עונה. אפשר
 * לקרוא שוב ושוב: כל קריאה עוטפת את מה שהיה לפניה. ``reached`` — עד שהבקשה יצאה ונעצרה.
 */
function holdRequest(env, matches) {
  let release;
  let arrived = false;
  const gate = new Promise((resolve) => { release = resolve; });
  const realFetch = env.sb.fetch;
  env.sb.fetch = async (url, init) => {
    if (matches(String(url), init || {})) { arrived = true; await gate; }
    return realFetch(url, init);
  };
  const reached = async () => { for (let i = 0; i < 50 && !arrived; i++) await tick(); return arrived; };
  return { release: () => release(), reached };
}

/** הבקשה שמורידה את הפתק מהמשטח — לפי סוף הכתובת. */
const holdLeaveRequest = (env, endsWith) => holdRequest(env, (url) => url.endsWith(endsWith));
/** שמירה של הפתק ``id`` (``PUT``). */
const holdNoteSave = (env, id) => holdRequest(env, (url, init) => init.method === 'PUT' && url.endsWith(`/note/${id}`));

/** המשתמש עורך — הטקסט בתיבה, והמטען בתור, כמו ההקלדה. */
function editNote(m, el, text) {
  el.querySelector('.sticky-note-content').value = text;
  m._queueSave(el, { content: text });
}

/** טיימרי השמירה של מנהל שהבדיקה השאירה עם מטען בתור — בלי זה הניסיון החוזר ברקע מחזיק את התהליך חי. */
function stopSaveTimers(m) {
  m._pending.clear();
  if (m._saveDebounced && m._saveDebounced.cancel) m._saveDebounced.cancel();
  if (m._autoFlushTimer) { clearInterval(m._autoFlushTimer); m._autoFlushTimer = null; }
}

check('🗃️: עריכה בזמן שבקשת ההעברה באוויר נשמרת, ורק אחרי שהשמירה אושרה הפתק יורד', async () => {
  // הבדיקה שלפני הבקשה לא ראתה את העריכה: היא נעשתה בזמן ההמתנה. עד התיקון הפתק ירד מיד כשהשרת אישר, והתור
  // והטיוטה שלו נמחקו איתו — העריכה אבדה. השמירה מוחזקת: הפתק יורד רק אחרי שהיא אושרה, ולא כשהיא רק יצאה. ואחרי
  // ההמתנה הוא יורד על סמך קריאה טרייה שלו (``_completeLeaveIfDone``) — היא מראה שהוא בארכיון.
  const env = archiveSandbox((req) => {
    if (req.url.endsWith('/archive')) return [200, { ok: true, already_archived: false, threads_resolved: 0 }];
    if (req.method === 'GET' && req.url.endsWith('/note/al1')) {
      return [200, { ok: true, note: { id: 'al1', title: 'שם', content: 'גוף + בזמן ההעברה',
                                        archived_at: '2026-11-28T10:00:00+00:00', updated_at: 'T1' } }];
    }
    return [200, { ok: true, updated_at: 'T1' }];
  });
  const leave = holdLeaveRequest(env, '/archive');
  const save = holdNoteSave(env, 'al1');
  const { m, el } = await boardNoteFor(env, { id: 'al1', title: 'שם', content: 'גוף', updated_at: 'T0' });
  try {
    const run = m._archiveNote(el);
    eq(await leave.reached(), true, 'בקרה: בקשת ההעברה יצאה');
    editNote(m, el, 'גוף + בזמן ההעברה');
    leave.release();
    eq(await save.reached(), true, 'השמירה של העריכה יצאה');
    eq(m.notes.has('al1'), true, 'וכל עוד היא לא אושרה — הפתק עדיין כאן');
    save.release();
    await run;
    eq(JSON.stringify(savedContents(env.requests, 'al1')), JSON.stringify(['גוף + בזמן ההעברה']), 'העריכה נשמרה');
    eq(m.notes.has('al1'), false, 'השמירה אושרה — הפתק ירד');
    eq(env.requests.filter((r) => r.method === 'GET' && r.url.endsWith('/note/al1')).length, 1,
       'אחרי קריאה אחת שלו — לא שתיים (השמירה שהסתיימה אינה קוראת אותו בעצמה, כי הסימון עוד לא היה)');
    eq(env.toasts[env.toasts.length - 1].type, 'success', 'הודעת הצלחה');
  } finally { stopSaveTimers(m); }
});

check('🗃️: עריכה בזמן שבקשת ההעברה באוויר, ששמירתה נכשלה — הפתק נשאר במסך, וההודעה אומרת למה', async () => {
  const env = archiveSandbox((req) => (req.url.endsWith('/archive')
    ? [200, { ok: true, already_archived: false, threads_resolved: 0 }] : [500, { ok: false }]));
  const leave = holdLeaveRequest(env, '/archive');
  const { m, el } = await boardNoteFor(env, { id: 'al2', title: 'שם', content: 'גוף', updated_at: 'T0' });
  try {
    const run = m._archiveNote(el);
    eq(await leave.reached(), true, 'בקרה: בקשת ההעברה יצאה');
    editNote(m, el, 'גוף + בזמן ההעברה');
    leave.release();
    await run;
    eq(m.notes.has('al2'), true, 'הפתק נשאר במסך');
    eq(el.querySelector('.sticky-note-content').value, 'גוף + בזמן ההעברה', 'עם העריכה');
    const last = env.toasts[env.toasts.length - 1];
    eq(last.type, 'warning', 'אזהרה — ההעברה עצמה הצליחה');
    eq(last.message.includes('לא נשמרו'), true, `ההודעה אומרת שהשינויים לא נשמרו — ${last.message}`);
    eq(m.notes.get('al2').archiving, false, 'והדגל נכבה');
  } finally { stopSaveTimers(m); }
});

/**
 * פתק לוח שנשאר במסך אחרי שהשרת אישר שעבר לארכיון: עריכה בזמן הבקשה, והשמירה שלה נכשלת. ``serverNote`` — מה
 * שקריאה של הפתק מהשרת מחזירה אחר כך (העברה לארכיון, או חזרה ממנו במקום אחר). מחזיר גם את ``saveNow`` — הניסיון
 * החוזר, כשהשמירה כבר עוברת.
 */
async function archivedButKept(id, serverNote) {
  let failSaves = true;
  const env = archiveSandbox((req) => {
    if (req.url.endsWith('/archive')) return [200, { ok: true, already_archived: false, threads_resolved: 0 }];
    if (req.method === 'GET' && req.url.endsWith(`/note/${id}`)) return [200, { ok: true, note: serverNote }];
    return failSaves ? [500, { ok: false }] : [200, { ok: true, updated_at: 'T1' }];
  });
  const leave = holdLeaveRequest(env, '/archive');
  const { m, el } = await boardNoteFor(env, { id, title: 'שם', content: 'גוף', updated_at: 'T0', board_id: 'arch' });
  const run = m._archiveNote(el);
  eq(await leave.reached(), true, 'בקרה: בקשת ההעברה יצאה');
  editNote(m, el, 'גוף + בזמן ההעברה');
  leave.release();
  await run;
  eq(m.notes.has(id), true, 'בקרה: השמירה נכשלה — הפתק נשאר');
  const saveNow = async () => {
    failSaves = false;
    await m._flushFor(el);   // הניסיון החוזר
    // ההסרה מחכה לקריאה של הפתק מהשרת (``_completeLeaveIfDone``) — כמה תורות של לולאת האירועים.
    for (let i = 0; i < 20; i++) await tick();
  };
  return { env, m, el, saveNow };
}

check('🗃️: פתק שנשאר במסך כי השמירה נכשלה יורד כשהיא עוברת — בלי לחכות לדגימה', async () => {
  // השרת כבר אישר שהפתק עבר לארכיון. כשהעבודה עליו נשמרת אין סיבה שיישאר, וגם אין מי שיוריד אותו אחר כך:
  // כשהוא הפתק היחיד בלוח, הדגימה חוזרת ריקה ואינה מורידה כלום (``_applyVersions``).
  const { env, m, el, saveNow } = await archivedButKept('al4', { id: 'al4', title: 'שם', content: 'גוף + בזמן ההעברה',
    board_id: 'arch', archived_at: '2026-11-28T10:00:00+00:00', updated_at: 'T1' });
  try {
    // ניסיון חוזר שנכשל שוב: המטען חוזר לתור, והפתק עדיין בעבודה — אין סיבה לקרוא אותו מהשרת.
    await m._flushFor(el);
    for (let i = 0; i < 20; i++) await tick();
    eq(env.requests.filter((r) => r.method === 'GET' && r.url.endsWith('/note/al4')).length, 0,
       'כל עוד יש בפתק עבודה, שמירה שמסתיימת אינה קוראת אותו מהשרת');
    await saveNow();
    eq(JSON.stringify(savedContents(env.requests, 'al4').slice(-1)), JSON.stringify(['גוף + בזמן ההעברה']), 'העריכה נשמרה');
    eq(m.notes.has('al4'), false, 'והפתק ירד');
  } finally { stopSaveTimers(m); }
});

check('🗃️: פתק שנשאר במסך, והוחזר מהארכיון במקום אחר לפני שהשמירה עברה — נשאר בלוח', async () => {
  // מה שהשרת אמר כשבקשת ההעברה נענתה כבר לא נכון: הפתק חזר ללוח (ממכשיר אחר). ההסרה נשענת על קריאה טרייה שלו,
  // ולא על מה שנזכר מהתשובה ההיא — אחרת פתק שחזר היה יורד מהמסך.
  const { m, saveNow } = await archivedButKept('al6', { id: 'al6', title: 'שם', content: 'גוף + בזמן ההעברה',
    board_id: 'arch', archived_at: null, updated_at: 'T1' });
  try {
    await saveNow();
    eq(m.notes.has('al6'), true, 'הפתק נשאר בלוח');
    eq(m.notes.get('al6').leftOnServer, false, 'והסימון שהוא עזב נוקה — הקריאה הראתה שהוא שייך');
  } finally { stopSaveTimers(m); }
});

check('🗃️: קריאה של הפתק שיצאה לפני שהשרת אישר את ההעברה, ונענתה אחרי — אינה מבטלת את הסימון שהוא עזב', async () => {
  // הקריאה מתארת את הפתק לפני ההעברה, כשעוד לא היה בארכיון. אילו נחשבה, הסימון היה מתנקה, ופתק שהוא היחיד בלוח לא
  // היה יורד לעולם: הדגימה הריקה קוראת לבד רק פתקים שהשרת אמר שעזבו (``_applyVersions``). תשובת ההעברה היא מבט
  // טרי על השרת, וכל קריאה שיצאה לפניה ישנה ממנה (``_markServerObserved``).
  let reads = 0;
  let failSaves = true;
  const env = archiveSandbox((req) => {
    if (req.url.endsWith('/archive')) return [200, { ok: true, already_archived: false, threads_resolved: 0 }];
    if (req.method === 'GET' && req.url.endsWith('/note/al7')) {
      reads += 1;
      // הקריאה הראשונה היא זו שיצאה לפני ההעברה; כל השאר — אחריה.
      return [200, { ok: true, note: { id: 'al7', title: 'שם', content: 'גוף + בזמן ההעברה', board_id: 'arch',
                                        archived_at: reads === 1 ? null : '2026-11-28T10:00:00+00:00', updated_at: 'T1' } }];
    }
    return failSaves ? [500, { ok: false }] : [200, { ok: true, updated_at: 'T1' }];
  });
  const leave = holdLeaveRequest(env, '/archive');
  const { m, el } = await boardNoteFor(env, { id: 'al7', title: 'שם', content: 'גוף', updated_at: 'T0', board_id: 'arch' });
  try {
    const read = holdRequest(env, (url, init) => (init.method || 'GET') === 'GET' && url.endsWith('/note/al7'));
    const run = m._archiveNote(el);
    eq(await leave.reached(), true, 'בקרה: בקשת ההעברה יצאה');
    const polled = m._fetchServerNote('al7');   // הדגימה קוראת את הפתק — לפני שההעברה נענתה
    eq(await read.reached(), true, 'בקרה: הקריאה יצאה');
    editNote(m, el, 'גוף + בזמן ההעברה');
    leave.release();
    await run;
    eq(m.notes.get('al7').leftOnServer, true, 'בקרה: השמירה נכשלה — הפתק נשאר, והרשומה זוכרת שהשרת אישר שעזב');
    read.release();
    m._applyFetchedNote('al7', await polled);
    eq(m.notes.get('al7').leftOnServer, true, 'הקריאה הישנה אינה מבטלת את הסימון');
    failSaves = false;
    await m._flushFor(el);
    for (let i = 0; i < 20; i++) await tick();
    eq(m.notes.has('al7'), false, 'וכשהשמירה עוברת, קריאה טרייה מראה שהוא בארכיון — והוא יורד');
  } finally { stopSaveTimers(m); }
});

/**
 * פתק לוח שנערך בזמן שבקשת ההעברה באוויר, והשמירה של העריכה עוברת. ``readAnswer`` — מה שהקריאה הטרייה שאחרי
 * ההמתנה מחזירה (``_completeLeaveIfDone``).
 */
async function archivedAfterASavedEdit(id, readAnswer) {
  const env = archiveSandbox((req) => {
    if (req.url.endsWith('/archive')) return [200, { ok: true, already_archived: false, threads_resolved: 0 }];
    if (req.method === 'GET' && req.url.endsWith(`/note/${id}`)) return readAnswer;
    return [200, { ok: true, updated_at: 'T1' }];
  });
  const leave = holdLeaveRequest(env, '/archive');
  const { m, el } = await boardNoteFor(env, { id, title: 'שם', content: 'גוף', updated_at: 'T0', board_id: 'arch' });
  const run = m._archiveNote(el);
  eq(await leave.reached(), true, 'בקרה: בקשת ההעברה יצאה');
  editNote(m, el, 'גוף + בזמן ההעברה');
  leave.release();
  await run;
  eq(JSON.stringify(savedContents(env.requests, id)), JSON.stringify(['גוף + בזמן ההעברה']), 'בקרה: העריכה נשמרה');
  return { env, m, el };
}

check('🗃️: עריכה בזמן ההעברה נשמרה, ובינתיים הפתק הוחזר מהארכיון במקום אחר — הוא נשאר בלוח, וההודעה אומרת למה', async () => {
  // מה שהשרת אמר כשבקשת ההעברה נענתה כבר לא נכון אחרי ההמתנה לשמירה: הפתק חזר ללוח. עד התיקון הוא ירד על סמך
  // התשובה ההיא — פתק ששייך ללוח נעלם מהמסך.
  const { env, m } = await archivedAfterASavedEdit('al8', [200, { ok: true, note: { id: 'al8', title: 'שם',
    content: 'גוף + בזמן ההעברה', board_id: 'arch', archived_at: null, updated_at: 'T1' } }]);
  try {
    eq(m.notes.has('al8'), true, 'הפתק נשאר בלוח');
    eq(m.notes.get('al8').leftOnServer, false, 'בלי סימון שהוא עזב — הקריאה הראתה שהוא שייך');
    const last = env.toasts[env.toasts.length - 1];
    eq(last.message.includes('חזר לכאן'), true, `ההודעה אומרת שהוא חזר — ${last.message}`);
  } finally { stopSaveTimers(m); }
});

check('🗃️: עריכה בזמן ההעברה נשמרה, והקריאה שאחריה נכשלה — הפתק נשאר עד הבדיקה הבאה, וזוכר שהשרת אמר שעזב', async () => {
  // קריאה שנכשלה אינה ראיה לכלום. הפתק נשאר, והסימון נשאר — הדגימה קוראת אותו שוב (``_applyVersions``).
  const { env, m } = await archivedAfterASavedEdit('al9', [500, { ok: false }]);
  try {
    eq(m.notes.has('al9'), true, 'הפתק נשאר במסך');
    eq(m.notes.get('al9').leftOnServer, true, 'והרשומה זוכרת שהשרת אמר שעזב');
    const last = env.toasts[env.toasts.length - 1];
    eq(last.type, 'warning', 'אזהרה — ההעברה עצמה הצליחה');
    eq(last.message.includes('אחרי בדיקה'), true, `ההודעה אומרת שהוא יירד אחרי בדיקה — ${last.message}`);
  } finally { stopSaveTimers(m); }
});

check('🗃️: עדכון שהגיע בזמן שבקשת ההעברה באוויר ומחכה להחלטה — הפתק נשאר במסך, וההודעה אומרת למה', async () => {
  // אותו כלל של הבדיקה שלפני הבקשה (``_settleBeforeLeaving``): פתק עם החלטה פתוחה אינו יורד.
  const env = archiveSandbox((req) => (req.url.endsWith('/archive')
    ? [200, { ok: true, already_archived: false, threads_resolved: 0 }] : [200, { ok: true }]));
  const leave = holdLeaveRequest(env, '/archive');
  const { m, el } = await boardNoteFor(env, { id: 'al3', title: 'שם', content: 'גוף', updated_at: 'T0' });
  try {
    const run = m._archiveNote(el);
    eq(await leave.reached(), true, 'בקרה: בקשת ההעברה יצאה');
    m.notes.get('al3').remote = { id: 'al3', content: 'גוף + ממקום אחר', title: 'שם', updated_at: 'T5' };
    leave.release();
    await run;
    eq(m.notes.has('al3'), true, 'הפתק נשאר במסך');
    const last = env.toasts[env.toasts.length - 1];
    eq(last.type, 'warning', 'אזהרה');
    eq(last.message.includes('מחכה להחלטה'), true, `ההודעה אומרת שיש החלטה פתוחה — ${last.message}`);
  } finally { stopSaveTimers(m); }
});

check('🗃️: פתק שנשאר במסך עם החלטה פתוחה, והיחיד בלוח — הדגימה בודקת אותו לבד, ומורידה אותו אחרי הבחירה', async () => {
  // הדגימה של לוח שבו הפתק היחיד עבר לארכיון חוזרת ריקה, וההגנה מפני דגימה שלא מכירה אף פתק מהמסך אינה מורידה
  // כלום. אבל על הפתק הזה השרת כבר אמר שעזב — הוא נקרא לבד, ויורד על סמך מה שהוא עצמו אומר. המזהה בצורה שהשרת
  // נותן (``isSavedNoteId``): הדגימה עוברת רק על פתקים כאלה.
  const env = archiveSandbox((req) => {
    if (req.url.endsWith('/archive')) return [200, { ok: true, already_archived: false, threads_resolved: 0 }];
    if (req.method === 'GET' && req.url.includes('/note/a1a1a1a1a1a1a1a1a1a1a1a5')) {
      return [200, { ok: true, note: { id: 'a1a1a1a1a1a1a1a1a1a1a1a5', title: 'שם', content: 'גוף + ממקום אחר', board_id: 'arch',
                                        archived_at: '2026-11-28T10:00:00+00:00', updated_at: 'T5' } }];
    }
    return [200, { ok: true }];
  });
  const leave = holdLeaveRequest(env, '/archive');
  const { m, el } = await boardNoteFor(env, { id: 'a1a1a1a1a1a1a1a1a1a1a1a5', title: 'שם', content: 'גוף', updated_at: 'T0', board_id: 'arch' });
  try {
    const run = m._archiveNote(el);
    eq(await leave.reached(), true, 'בקרה: בקשת ההעברה יצאה');
    m.notes.get('a1a1a1a1a1a1a1a1a1a1a1a5').remote = { id: 'a1a1a1a1a1a1a1a1a1a1a1a5', content: 'גוף + ממקום אחר', title: 'שם', updated_at: 'T5' };
    leave.release();
    await run;
    eq(m.notes.has('a1a1a1a1a1a1a1a1a1a1a1a5'), true, 'בקרה: החלטה פתוחה — הפתק נשאר');
    m._acceptRemote(el);   // "עדכן"
    await m._applyVersions([], { isCurrent: () => true });
    eq(m.notes.has('a1a1a1a1a1a1a1a1a1a1a1a5'), false, 'הדגימה הריקה קראה אותו לבד, והוא ירד');
  } finally { stopSaveTimers(m); }
});

check('📎 בעמוד הקבצים: עריכה בזמן שבקשת ההסרה באוויר נשמרת, ורק אחרי שהשמירה אושרה הכרטיס יורד', async () => {
  const env = archiveSandbox((req) => {
    if (req.url.endsWith('/files-page-pin')) return [200, { ok: true, already_unpinned: false, files_page_pinned_at: null }];
    // הקריאה הטרייה שאחרי ההמתנה (``_completeLeaveIfDone``) — הפתק כבר אינו נעוץ.
    if (req.method === 'GET' && req.url.endsWith('/note/fl1')) {
      return [200, { ok: true, note: { id: 'fl1', title: '', content: 'גוף + בזמן ההסרה', board_id: 'b1',
                                        files_page_pinned_at: null, updated_at: 'T1' } }];
    }
    return [200, { ok: true, updated_at: 'T1' }];
  });
  const leave = holdLeaveRequest(env, '/files-page-pin');
  const save = holdNoteSave(env, 'fl1');
  const { m, el, gone } = await openOnFilesPage(env, { id: 'fl1', content: 'גוף', updated_at: 'T0' });
  try {
    const run = m._toggleFilesPagePin(el);
    eq(await leave.reached(), true, 'בקרה: בקשת ההסרה יצאה');
    editNote(m, el, 'גוף + בזמן ההסרה');
    leave.release();
    eq(await save.reached(), true, 'השמירה של העריכה יצאה');
    eq(m.notes.has('fl1'), true, 'וכל עוד היא לא אושרה — הפתק עדיין רשום');
    eq(gone.length, 0, 'והעמוד לא קיבל הודעה שהכרטיס יורד');
    save.release();
    await run;
    eq(JSON.stringify(savedContents(env.requests, 'fl1')), JSON.stringify(['גוף + בזמן ההסרה']), 'העריכה נשמרה');
    eq(gone.join(), 'fl1', 'השמירה אושרה — הכרטיס יורד');
  } finally { stopSaveTimers(m); }
});

check('📎 בעמוד הקבצים: פתק שנשאר במסך אחרי ההסרה ונעוץ שוב — לא יורד כשהשמירה שלו עוברת', async () => {
  // ההסרה הצליחה, השמירה של מה שנערך בזמן הבקשה נכשלה, והפתק נשאר. המשתמש נועץ אותו שוב — עכשיו הוא שייך לעמוד,
  // ושמירה שעוברת אחר כך אינה סיבה להוריד אותו.
  let failSaves = true;
  const pinnedAt = '2026-11-28T11:00:00+00:00';
  const env = archiveSandbox((req) => {
    if (req.url.endsWith('/files-page-pin')) {
      return req.method === 'DELETE'
        ? [200, { ok: true, already_unpinned: false, files_page_pinned_at: null }]
        : [200, { ok: true, files_page_pinned_at: pinnedAt }];
    }
    if (req.method === 'GET' && req.url.endsWith('/note/fl2')) {
      return [200, { ok: true, note: { id: 'fl2', title: 'נעוץ', content: 'גוף + בזמן ההסרה', board_id: 'b1',
                                        files_page_pinned_at: pinnedAt, updated_at: 'T1' } }];
    }
    return failSaves ? [500, { ok: false }] : [200, { ok: true, updated_at: 'T1' }];
  });
  const leave = holdLeaveRequest(env, '/files-page-pin');
  const { m, el, gone } = await openOnFilesPage(env, { id: 'fl2', content: 'גוף', updated_at: 'T0' });
  try {
    const run = m._toggleFilesPagePin(el);
    eq(await leave.reached(), true, 'בקרה: בקשת ההסרה יצאה');
    editNote(m, el, 'גוף + בזמן ההסרה');
    leave.release();
    await run;
    eq(m.notes.has('fl2'), true, 'בקרה: השמירה נכשלה — הפתק נשאר');
    eq(m.notes.get('fl2').leftOnServer, true, 'בקרה: הרשומה זוכרת שהשרת אישר את ההסרה');
    await m._toggleFilesPagePin(el);   // 📎 — נעיצה מחדש
    eq(m.notes.get('fl2').leftOnServer, false, 'הנעיצה הצליחה — הסימון שהפתק עזב נוקה');
    failSaves = false;
    await m._flushFor(el);
    for (let i = 0; i < 20; i++) await tick();
    eq(m.notes.has('fl2'), true, 'השמירה עברה — והפתק הנעוץ נשאר');
    eq(gone.length, 0, 'והעמוד לא קיבל הודעה שהכרטיס יורד');
  } finally { stopSaveTimers(m); }
});

/**
 * פתק בעמוד הקבצים שנשאר אחרי ההסרה (השמירה של מה שנערך בזמן הבקשה נכשלה), ואז השמירה עוברת — והקריאה שמכריעה
 * (``_completeLeaveIfDone``) מוחזקת. ``repin`` — 📎 נעיצה מחדש בזמן שהיא באוויר. הקריאה מחזירה את הפתק כמו שהיה
 * כשהיא יצאה: לא נעוץ.
 */
async function readAcrossARepin(id, repin) {
  let failSaves = true;
  const env = archiveSandbox((req) => {
    if (req.url.endsWith('/files-page-pin')) {
      return req.method === 'DELETE'
        ? [200, { ok: true, already_unpinned: false, files_page_pinned_at: null }]
        : [200, { ok: true, files_page_pinned_at: '2026-11-28T11:00:00+00:00' }];
    }
    if (req.method === 'GET' && req.url.endsWith(`/note/${id}`)) {
      return [200, { ok: true, note: { id, title: '', content: 'גוף + בזמן ההסרה', board_id: 'b1',
                                        files_page_pinned_at: null, updated_at: 'T1' } }];
    }
    return failSaves ? [500, { ok: false }] : [200, { ok: true, updated_at: 'T1' }];
  });
  const leave = holdLeaveRequest(env, '/files-page-pin');
  const { m, el, gone } = await openOnFilesPage(env, { id, content: 'גוף', updated_at: 'T0' });
  const run = m._toggleFilesPagePin(el);
  eq(await leave.reached(), true, 'בקרה: בקשת ההסרה יצאה');
  editNote(m, el, 'גוף + בזמן ההסרה');
  leave.release();
  await run;
  eq(m.notes.get(id).leftOnServer, true, 'בקרה: השמירה נכשלה — הפתק נשאר, והרשומה זוכרת שהשרת אישר את ההסרה');
  const read = holdRequest(env, (url, init) => (init.method || 'GET') === 'GET' && url.endsWith(`/note/${id}`));
  failSaves = false;
  await m._flushFor(el);
  eq(await read.reached(), true, 'בקרה: השמירה עברה, והקריאה שמכריעה יצאה');
  if (repin) await m._toggleFilesPagePin(el);
  read.release();
  for (let i = 0; i < 20; i++) await tick();
  return { m, gone };
}

check('📎 בעמוד הקבצים: קריאה של הפתק שיצאה לפני הנעיצה מחדש, ונענתה אחריה — אינה מורידה אותו', async () => {
  // הקריאה אומרת "לא נעוץ", אבל היא מתארת את השרת לפני הנעיצה. עד התיקון היא הורידה פתק שנעוץ עכשיו. תשובת
  // הנעיצה היא מבט טרי על השרת, וכל קריאה שיצאה לפניה ישנה ממנה (``_markServerObserved``).
  const { m, gone } = await readAcrossARepin('fl3', true);
  try {
    eq(m.notes.has('fl3'), true, 'הפתק הנעוץ נשאר');
    eq(gone.length, 0, 'והעמוד לא קיבל הודעה שהכרטיס יורד');
    eq(m.notes.get('fl3').data.files_page_pinned_at, '2026-11-28T11:00:00+00:00', 'והקריאה הישנה לא שינתה את מצב הנעיצה');
  } finally { stopSaveTimers(m); }
});

check('📎 בעמוד הקבצים: בלי נעיצה מחדש, אותה קריאה מורידה את הפתק (בקרה)', async () => {
  const { m, gone } = await readAcrossARepin('fl4', false);
  try {
    eq(m.notes.has('fl4'), false, 'הקריאה הראתה שהוא לא נעוץ — הוא ירד');
    eq(gone.join(), 'fl4', 'והעמוד מוריד את הכרטיס');
  } finally { stopSaveTimers(m); }
});

check('📎 בעמוד הקבצים: ההסרה חיכתה לשמירה, ובינתיים הפתק נעוץ שוב ממקום אחר — הוא נשאר, ו-📎 יודע שהוא נעוץ', async () => {
  // הקריאה הטרייה מראה שהפתק שייך, והוא נשאר. מצב הנעיצה שלו בא ממנה ולא מתשובת ההסרה שקדמה לה: עד התיקון הוא נשאר
  // "לא נעוץ", ו-📎 הבא היה שולח נעיצה לפתק שכבר נעוץ, במקום הסרה.
  const pinnedAt = '2026-11-28T12:00:00+00:00';
  const env = archiveSandbox((req) => {
    if (req.url.endsWith('/files-page-pin')) return [200, { ok: true, already_unpinned: false, files_page_pinned_at: null }];
    if (req.method === 'GET' && req.url.endsWith('/note/fl5')) {
      return [200, { ok: true, note: { id: 'fl5', title: '', content: 'גוף + בזמן ההסרה', board_id: 'b1',
                                        files_page_pinned_at: pinnedAt, updated_at: 'T1' } }];
    }
    return [200, { ok: true, updated_at: 'T1' }];
  });
  const leave = holdLeaveRequest(env, '/files-page-pin');
  const { m, el, gone } = await openOnFilesPage(env, { id: 'fl5', content: 'גוף', updated_at: 'T0' });
  try {
    const run = m._toggleFilesPagePin(el);
    eq(await leave.reached(), true, 'בקרה: בקשת ההסרה יצאה');
    editNote(m, el, 'גוף + בזמן ההסרה');
    leave.release();
    await run;
    eq(m.notes.has('fl5'), true, 'בקרה: הקריאה הראתה שהוא נעוץ — הוא נשאר');
    eq(gone.length, 0, 'בקרה: והעמוד לא קיבל הודעה שהכרטיס יורד');
    eq(pinRequests(env.requests).map((r) => r.method).join(), 'DELETE', 'בקרה: יצאה בקשת הסרה אחת, ושום נעיצה');
    eq(m.notes.get('fl5').data.files_page_pinned_at, pinnedAt, 'מצב הנעיצה מהקריאה הטרייה');
    eq(m._isPinnedToFilesPage(el), true, '📎 יודע שהוא נעוץ');
  } finally { stopSaveTimers(m); }
});

check('📎 בלוח: מצב נעיצה שאינו מחרוזת בתשובה נחשב "לא נעוץ" (U3)', async () => {
  // התשובה היא קלט חיצוני: ערך מכל סוג אחר (מספר, אובייקט) אינו נכנס לנתונים של הפתק, ו-📎 אינו מסמן אותו.
  const env = archiveSandbox((req) => (req.url.endsWith('/files-page-pin')
    ? [200, { ok: true, already_pinned: false, files_page_pinned_at: 1764331200 }] : [200, { ok: true }]));
  const { m, menuItems, clickPin } = await pinnableNote(env, { id: 'pb8', content: 'x' });
  await clickPin();
  eq(m.notes.get('pb8').data.files_page_pinned_at, null, 'הערך לא נכנס');
  eq(menuItem(menuItems(), 'files-page-pin').getAttribute('aria-checked'), 'false', 'ו-📎 אינו מסמן אותו');
});

check('📎 בלוח: קריאה של הפתק שיצאה לפני הנעיצה, ונענתה אחריה, אינה מבטלת את מצב הנעיצה', async () => {
  // בלוח הפתק שייך גם בלי נעיצה, ולכן קריאה כזו לא נזרקת בגלל השייכות. מצב הנעיצה בא ממנה רק אחרי הבדיקה שהיא
  // חדשה מתשובת 📎 (``_markServerObserved``) — אחרת "לא נעוץ" מלפני הנעיצה היה דורס את מה שהתשובה אמרה.
  const pinnedAt = '2026-11-28T13:00:00+00:00';
  const env = archiveSandbox((req) => {
    if (req.url.endsWith('/files-page-pin')) return [200, { ok: true, already_pinned: false, files_page_pinned_at: pinnedAt }];
    if (req.method === 'GET' && req.url.endsWith('/note/pb9')) {
      return [200, { ok: true, note: { id: 'pb9', title: '', content: 'x', board_id: 'pin-board', files_page_pinned_at: null,
                                        updated_at: 'T0' } }];
    }
    return [200, { ok: true }];
  });
  const { m, clickPin } = await pinnableNote(env, { id: 'pb9', content: 'x', updated_at: 'T0' });
  const read = holdRequest(env, (url, init) => (init.method || 'GET') === 'GET' && url.endsWith('/note/pb9'));
  const polled = m._fetchServerNote('pb9');
  eq(await read.reached(), true, 'בקרה: הקריאה יצאה');
  await clickPin();
  eq(m.notes.get('pb9').data.files_page_pinned_at, pinnedAt, 'בקרה: התשובה אמרה שהוא נעוץ');
  read.release();
  m._applyFetchedNote('pb9', await polled);
  eq(m.notes.get('pb9').data.files_page_pinned_at, pinnedAt, 'הקריאה הישנה לא ביטלה את הנעיצה');
});

// ---------- נעיצה לעמוד הקבצים ----------
//
// 📎 בתפריט ⋮ של פתק לוח נועץ אותו לראש עמוד הקבצים ומסיר משם; ועמוד הקבצים פותח פתק נעוץ מעל
// הכרטיסים — מצב ``filesPage``, שחולק עם הארכיון את ``overlayMode``. העמוד עצמו — ב-
// ``tests/files-page-notes.test.js``; הזרימה המלאה בכרומיום — ``tests/test_files_page_pins_browser.py``.

const pinRequests = (requests) => requests.filter((r) => r.url.endsWith('/files-page-pin'));

/** פתק לוח אמיתי — עם ``board_id``, כמו שהשרת שולח — ו-📎 מהתפריט שלו. */
async function pinnableNote(env, note) {
  const m = new env.sb.window.StickyNotesManager({ board: 'pin-board' });
  await tick();
  m._renderNote(Object.assign({ position: { x: 0, y: 0 }, board_id: 'pin-board' }, note));
  const el = m.notes.get(note.id).el;
  const menuItems = () => {
    el.querySelector('.sticky-note-more')._listeners.click(clickEv());
    const items = el.querySelector('.sticky-note-menu').querySelectorAll('.sticky-note-menu-item');
    m._closeNoteMenu(el);
    return items;
  };
  const clickPin = async () => {
    el.querySelector('.sticky-note-more')._listeners.click(clickEv());
    const item = el.querySelector('.sticky-note-menu').querySelectorAll('.sticky-note-menu-item')
      .find((i) => i.getAttribute('data-menu-item') === 'files-page-pin');
    item._listeners.click(clickEv());
    await tick(); await tick();
  };
  return { m, el, menuItems, clickPin };
}

/** מנהל של עמוד הקבצים עם פתק נעוץ פתוח, וההודעות שהעמוד קיבל. */
async function openOnFilesPage(env, note) {
  const closed = [];
  const gone = [];
  const m = new env.sb.window.StickyNotesManager({
    filesPage: true, container: env.sb.document.body,
    onOverlayNoteClosed: (s) => closed.push(s), onOverlayNoteGone: (id) => gone.push(id),
  });
  await tick();
  const el = m.openOverlayNote(Object.assign({
    title: 'נעוץ', color: 'yellow', board_id: 'b1', mode: 'surface', files_page_pinned_at: '2026-11-10T09:00:00+00:00',
    size: { width: 300, height: 240 },
  }, note));
  return { m, el, closed, gone };
}

check('עמוד הקבצים: יעד חמישי של המנהל, ואינו מתיישב עם יעד אחר', () => {
  const m = new StickyNotesManager({ filesPage: true });
  eq(m.filesPageMode, true, 'filesPageMode');
  eq(m.overlayMode, true, 'overlayMode — אותה צורה של הארכיון');
  eq(m.archiveMode, false, 'אבל לא ארכיון');
  eq(m._cacheKey, null, 'אין קאש');
  let threw = false;
  try { new StickyNotesManager({ filesPage: true, archive: true }); } catch (_) { threw = true; }
  eq(threw, true, 'עמוד הקבצים וארכיון יחד — חריגה');
  threw = false;
  try { new StickyNotesManager({ filesPage: 'yes' }); } catch (_) { threw = true; }
  eq(threw, true, 'רק true מפעיל את המצב');
});

check('עמוד הקבצים: פתק לוח נעוץ נפתח צמוד למסך — גם כשבמסמך שלו כתוב surface', () => {
  // ``mode: "surface"`` של הלוח היה מצמיד אותו למשטח שאינו קיים בעמוד הקבצים.
  const m = new StickyNotesManager({ filesPage: true });
  eq(m._resolveMode({ mode: 'surface', board_id: 'b1' }), 'screen', 'surface');
});

check('עמוד הקבצים: נפתח כחלון במרכז, בלי 📌, ובתפריט 🔔 📎, ההעברה ללוח ו-🗃️ — ו-📎 מסומן', async () => {
  const env = archiveSandbox();
  const { el } = await openOnFilesPage(env, { id: 'fp1' });
  eq(el.getAttribute('role'), 'dialog', 'role=dialog');
  eq(el.classList.contains('is-overlay-open'), true, 'is-overlay-open');
  eq(el.style.left, `${(1024 - 300) / 2}px`, 'אופקית במרכז');
  const row = el.querySelector('.sticky-note-actions').children.map((c) => c.textContent);
  eq(row.includes('📌'), false, `אין 📌 — ${row.join(' ')}`);
  el.querySelector('.sticky-note-more')._listeners.click(clickEv());
  const items = el.querySelector('.sticky-note-menu').querySelectorAll('.sticky-note-menu-item');
  eq(menuIds(items), 'md-tools reminder files-page-pin move-board archive', 'הפריטים — ההעברה ללוח גם כאן: פתק לוח נעוץ עובר לוח גם מעמוד הקבצים');
  eq(menuItem(items, 'files-page-pin').getAttribute('role'), 'menuitemcheckbox', 'מתג');
  eq(menuItem(items, 'files-page-pin').getAttribute('aria-checked'), 'true', 'נעוץ');
});

check('עמוד הקבצים: המיקום אינו נשמר — המקום של הפתק בלוח אינו נדרס — והגודל כן', async () => {
  const env = archiveSandbox();
  const { m, el } = await openOnFilesPage(env, { id: 'fp2' });
  m._queueSave(el, { position: { x: 1, y: 2 }, size: { width: 320, height: 250 } });
  const pending = m._pending.get('fp2');
  eq('position' in pending, false, 'position הוסר');
  eq(pending.size.width, 320, 'size נשאר');
});

check('עמוד הקבצים: × מוחק, והכרטיס יורד רק אחרי שהשרת אישר', async () => {
  const env = archiveSandbox((req) => (req.method === 'DELETE' ? [500, { ok: false }] : [200, { ok: true }]));
  const { m, el, gone } = await openOnFilesPage(env, { id: 'fp3' });
  await actionBtn(el, '×')._listeners.click(clickEv());
  eq(gone.length, 0, 'כשל — הכרטיס נשאר');
  eq(m.notes.has('fp3'), true, 'והפתק נשאר');
});

check('עמוד הקבצים: 🗃️ מעביר לארכיון, והכרטיס יורד אחרי שהשרת אישר', async () => {
  // נופל על ``_afterArchiveAnswer`` שמוריד את הפתק בלי לספר לעמוד — השכבה נשארת פתוחה, ריקה.
  const env = archiveSandbox((req) => (req.url.endsWith('/archive')
    ? [200, { ok: true, already_archived: false, threads_resolved: 0 }] : [200, { ok: true }]));
  const { m, el, gone } = await openOnFilesPage(env, { id: 'fp4' });
  await m._archiveNote(el);
  eq(gone.join(), 'fp4', 'העמוד קיבל את המזהה');
  eq(m.notes.has('fp4'), false, 'הפתק ירד');
});

check('עמוד הקבצים: 📎 מסיר מהנעיצה — הפתק נשלח קודם, והכרטיס יורד אחרי שהשרת אישר', async () => {
  const env = archiveSandbox((req) => (req.url.endsWith('/files-page-pin')
    ? [200, { ok: true, already_unpinned: false, files_page_pinned_at: null }] : [200, { ok: true }]));
  const { m, el, gone } = await openOnFilesPage(env, { id: 'fp5' });
  let flushed = 0;
  const realFlush = m._flushFor.bind(m);
  m._flushFor = (x) => { flushed += 1; return realFlush(x); };
  await m._toggleFilesPagePin(el);
  const [req] = pinRequests(env.requests);
  eq(req.method, 'DELETE', 'DELETE');
  eq(flushed, 1, 'עריכה שבתור נשלחה לפני ההסרה');
  eq(gone.join(), 'fp5', 'הכרטיס יורד');
  eq(env.toasts[0].type, 'success', 'הודעת הצלחה');
});

check('עמוד הקבצים: הסרה שנכשלה משאירה את הפתק ואת הכרטיס', async () => {
  const env = archiveSandbox((req) => (req.url.endsWith('/files-page-pin') ? [500, { ok: false }] : [200, { ok: true }]));
  const { m, el, gone } = await openOnFilesPage(env, { id: 'fp6' });
  await m._toggleFilesPagePin(el);
  eq(gone.length, 0, 'הכרטיס נשאר');
  eq(m.notes.has('fp6'), true, 'הפתק נשאר');
  eq(env.toasts[0].type, 'error', 'שגיאה');
});

check('📎: מוצע רק בפתק לוח — לא בפתק קובץ, לא בפתק ריפו ולא בארכיון', async () => {
  const env = archiveSandbox();
  const board = await pinnableNote(env, { id: 'pb1', content: '' });
  eq(menuIds(board.menuItems()), 'md-tools reminder files-page-pin move-board archive', 'פתק לוח');
  const fileMgr = new env.sb.window.StickyNotesManager('pin-file');
  await tick();
  fileMgr._renderNote({ id: 'pf1', content: '', position: { x: 0, y: 0 }, file_id: 'pin-file' });
  const fileEl = fileMgr.notes.get('pf1').el;
  fileEl.querySelector('.sticky-note-more')._listeners.click(clickEv());
  eq(menuIds(fileEl.querySelector('.sticky-note-menu').querySelectorAll('.sticky-note-menu-item')),
     'md-tools reminder archive', 'פתק קובץ');
  const { el: archived } = await openArchive(archiveSandbox(), { id: 'pa1', board_id: '' });
  archived.querySelector('.sticky-note-more')._listeners.click(clickEv());
  eq(menuIds(archived.querySelector('.sticky-note-menu').querySelectorAll('.sticky-note-menu-item')),
     'md-tools reminder', 'פתק בארכיון');
});

// ---------- העברה ללוח אחר (``move-board``), והחזרה מהארכיון ----------
//
// ``_moveNoteToBoard``: flush, חלון בחירה עם הלוחות מהשרת (בלי הנוכחי), ובקשה עם המיקום והגודל של פתק חדש — אותו
// מקור של ➕ (``newNoteGeometry``). הפתק יורד מהמשטח רק אחרי שהשרת אישר. החלון עצמו בדפדפן אמיתי:
// ``tests/test_note_board_move_browser.py``, שאינו רץ ב-CI.

const BOARDS_ANSWER = {
  ok: true,
  boards: [
    { id: 'pin-board', name: 'הנוכחי', note_count: 4 },
    { id: 'b2', name: 'עיצוב', note_count: 1 },
    { id: 'b3', name: 'עבודה', note_count: 12 },
    { id: '', name: 'בלי מזהה' },
    { name: 'גם בלי מזהה' },
  ],
};

/** handler לסנדבוקס: רשימת הלוחות, ותשובת ההעברה שהבדיקה קובעת. */
function moveHandler(moveAnswer, boardsAnswer) {
  return (req) => {
    if (req.url === '/api/note-boards') return boardsAnswer || [200, BOARDS_ANSWER];
    if (req.url.endsWith('/board')) return moveAnswer;
    return [200, { ok: true }];
  };
}

const pickerItems = (sb) => sb.document.body.querySelectorAll('.sticky-board-picker-item');
const moveRequests = (requests) => requests.filter((r) => r.url.endsWith('/board'));

/**
 * מתחיל העברה (בלי לחכות לה), ומחכה שהחלון ייטען. **מחזיר ``{ done }`` ולא את ההבטחה עצמה:** פונקציה אסינכרונית
 * שמחזירה הבטחה מאמצת אותה, ו-``await startMove(...)`` היה מחכה להעברה כולה — שמחכה ללחיצה שעוד לא קרתה.
 */
async function startMove(m, el) {
  const done = m._moveNoteToBoard(el);
  for (let i = 0; i < 6; i += 1) await tick();
  return { done };
}

check('העברה ללוח: מוצעת בפתק לוח ובפתק בארכיון — "החזר ללוח" — ולא בפתק קובץ', async () => {
  const env = archiveSandbox();
  const board = await pinnableNote(env, { id: 'mv0', content: '' });
  const item = menuItem(board.menuItems(), 'move-board');
  eq(item.getAttribute('aria-label'), 'העבר ללוח אחר', 'השם הנגיש בלוח');
  // **האייקון — ציור מקובץ** (``iconFile``), כמו "כלי MD": ``<img alt="">`` ליד המודול ובאותה גרסה, ולא תו.
  eq(item.textContent, '', 'בלי תו — רק הציור');
  const img = item.querySelector('img');
  eq(!!img, true, 'יש <img>');
  eq(img.getAttribute('alt'), '', 'alt ריק — השם כבר על הכפתור');
  eq(img.getAttribute('src'), 'http://notes.test/static/icons/move-board.svg?v=test-version', 'ליד המודול, באותה גרסה');
  eq(fs.existsSync(path.join(__dirname, '..', 'webapp', 'static', 'icons', 'move-board.svg')), true,
     'והקובץ קיים בתיקיית הסטטיק');
  const { el: archived } = await openArchive(archiveSandbox(), { id: 'mva', board_id: '', archived_at: '2026-12-01T09:00:00+00:00' });
  archived.querySelector('.sticky-note-more')._listeners.click(clickEv());
  const archivedItems = archived.querySelector('.sticky-note-menu').querySelectorAll('.sticky-note-menu-item');
  eq(menuIds(archivedItems), 'md-tools reminder move-board', 'פתק בארכיון');
  eq(menuItem(archivedItems, 'move-board').getAttribute('aria-label'), 'החזר ללוח', 'בארכיון — "החזר ללוח"');
});

check('העברה ללוח, בלוח: החלון מציג את הלוחות בלי הנוכחי, והבחירה שולחת את הלוח, המיקום והגודל של פתק חדש', async () => {
  const answer = [200, { ok: true, already_on_board: false, title_changed: false,
    board: { id: 'b2', name: 'עיצוב' }, note: { id: 'mv1', board_id: 'b2', title: '', content: 'x' } }];
  const env = archiveSandbox(moveHandler(answer));
  const { m, el } = await pinnableNote(env, { id: 'mv1', content: 'x' });
  const { done } = await startMove(m, el);
  const items = pickerItems(env.sb);
  eq(items.map((i) => i.querySelector('.sticky-board-picker-name').textContent).join(','), 'עיצוב,עבודה',
     'בלי הלוח הנוכחי, ובלי לוח שאין לו מזהה (U3)');
  eq(items[0].querySelector('.sticky-board-picker-count').textContent, 'פתק אחד', 'יחיד');
  eq(items[1].querySelector('.sticky-board-picker-count').textContent, '12 פתקים', 'רבים');
  items[0]._listeners.click(clickEv());
  await done;
  const [req] = moveRequests(env.requests);
  eq(req.url, '/api/sticky-notes/note/mv1/board', 'הכתובת');
  eq(req.method, 'POST', 'POST');
  eq(req.body.board_id, 'b2', 'הלוח שנבחר');
  // אותו מקור של ➕: ``createNote`` באותו מסך שולח את אותו גודל
  let createdSize = null;
  const realFetch = env.sb.fetch;
  env.sb.fetch = async (url, init) => {
    if (init && init.method === 'POST' && String(url).startsWith('/api/sticky-notes/board/')) {
      createdSize = JSON.parse(init.body).size;
      return { ok: true, status: 201, json: async () => ({ ok: true, id: 'created' }) };
    }
    return realFetch(url, init);
  };
  m._renderNote = () => {};
  await m.createNote();
  eq(JSON.stringify(req.body.size), JSON.stringify(createdSize), 'הגודל — כמו פתק חדש מ-➕');
  eq(Number.isFinite(req.body.position.x) && Number.isFinite(req.body.position.y), true, 'מיקום מספרי');
  eq(m.notes.has('mv1'), false, 'הפתק ירד מהלוח הזה');
  eq(env.toasts[0].type, 'success', 'הודעת הצלחה');
  eq(env.toasts[0].message, 'הפתק הועבר ללוח "עיצוב".', 'ההודעה');
  eq(env.toasts[0].opts.link.href, '/note/mv1', 'הקישור — הקישור הקבוע, שנפתח בלוח החדש');
  eq(pickerItems(env.sb).length, 0, 'החלון נסגר');
});

check('העברה ללוח: שם שתפוס בלוח היעד — ההודעה אומרת מה השם החדש', async () => {
  const answer = [200, { ok: true, already_on_board: false, title_changed: true,
    board: { id: 'b2', name: 'עיצוב' }, note: { id: 'mv2', board_id: 'b2', title: 'רעיונות (2)', content: 'x' } }];
  const env = archiveSandbox(moveHandler(answer));
  const { m, el } = await pinnableNote(env, { id: 'mv2', content: 'x', title: 'רעיונות' });
  const { done } = await startMove(m, el);
  pickerItems(env.sb)[0]._listeners.click(clickEv());
  await done;
  eq(env.toasts[0].message.includes('"רעיונות (2)"'), true, `השם החדש בהודעה — ${env.toasts[0].message}`);
});

check('העברה ללוח: Escape סוגר בלי בקשה, ואפשר לפתוח שוב', async () => {
  const env = archiveSandbox(moveHandler([200, { ok: true }]));
  const { m, el } = await pinnableNote(env, { id: 'mv3', content: 'x' });
  let { done } = await startMove(m, el);
  for (const fn of env.docKeys) fn(keyEv('Escape'));
  await done;
  eq(moveRequests(env.requests).length, 0, 'שום בקשת העברה');
  eq(m.notes.get('mv3').movingBoard, false, 'הדגל כבה — לחיצה הבאה תעבוד');
  ({ done } = await startMove(m, el));
  eq(pickerItems(env.sb).length, 2, 'החלון נפתח שוב');
  for (const fn of env.docKeys) fn(keyEv('Escape'));
  await done;
});

check('העברה ללוח: רשימה שלא נטענה אומרת שלא נטענה — לא "אין לוחות" — ו"נסו שוב" טוען שוב', async () => {
  let fail = true;
  const env = archiveSandbox((req) => {
    if (req.url === '/api/note-boards') return fail ? [500, { ok: false }] : [200, BOARDS_ANSWER];
    return [200, { ok: true }];
  });
  const { m, el } = await pinnableNote(env, { id: 'mv4', content: 'x' });
  const { done } = await startMove(m, el);
  const status = env.sb.document.body.querySelector('.sticky-board-picker-status');
  eq(status.textContent.startsWith('לא הצלחתי לטעון את הלוחות.'), true, `ההודעה — ${status.textContent}`);
  eq(pickerItems(env.sb).length, 0, 'אין רשימה');
  fail = false;
  env.sb.document.body.querySelector('.sticky-board-picker-retry')._listeners.click(clickEv());
  for (let i = 0; i < 6; i += 1) await tick();
  eq(pickerItems(env.sb).length, 2, 'אחרי "נסו שוב" — הלוחות');
  for (const fn of env.docKeys) fn(keyEv('Escape'));
  await done;
});

check('העברה ללוח: סירוב של השרת נאמר בשמו, והפתק נשאר', async () => {
  const env = archiveSandbox(moveHandler([409, { ok: false, error: 'board_full', max: 200 }]));
  const { m, el } = await pinnableNote(env, { id: 'mv5', content: 'x' });
  const { done } = await startMove(m, el);
  pickerItems(env.sb)[0]._listeners.click(clickEv());
  await done;
  eq(m.notes.has('mv5'), true, 'הפתק נשאר');
  eq(env.toasts[0].type, 'error', 'שגיאה');
  eq(env.toasts[0].message, 'בלוח "עיצוב" כבר יש 200 פתקים, וזה המקסימום ללוח.', 'ההודעה');
});

check('העברה ללוח מעמוד הקבצים: הפתק נשאר נעוץ ובמסך, והשם החדש מגיע אליו', async () => {
  const answer = [200, { ok: true, already_on_board: false, title_changed: true, board: { id: 'b2', name: 'עיצוב' },
    note: { id: 'fpm', board_id: 'b2', title: 'נעוץ (2)', content: '', color: 'yellow', updated_at: null,
            files_page_pinned_at: '2026-11-10T09:00:00+00:00', size: { width: 300, height: 240 }, position: { x: 0, y: 0 } } }];
  const env = archiveSandbox(moveHandler(answer));
  const { m, el, gone } = await openOnFilesPage(env, { id: 'fpm', content: '' });
  const { done } = await startMove(m, el);
  // ``board_id`` של הפתק הוא ``b1`` (``openOnFilesPage``): הוא זה שיורד מהרשימה, ולא לוח אחר
  eq(pickerItems(env.sb).length, 3, 'בעמוד הקבצים אין "לוח נוכחי" במסך — רק הלוח של הפתק יורד מהרשימה');
  pickerItems(env.sb)[0]._listeners.click(clickEv());
  await done;
  eq(gone.length, 0, 'הכרטיס נשאר — הפתק עדיין נעוץ');
  eq(m.notes.has('fpm'), true, 'הפתק נשאר במסך');
  eq(m.notes.get('fpm').data.board_id, 'b2', 'עם הלוח החדש');
  eq(m.notes.get('fpm').data.title, 'נעוץ (2)', 'והשם החדש, עם הסיומת');
  eq(env.toasts[0].type, 'success', 'הודעת הצלחה');
});

check('העברה ללוח: עריכה בזמן שבקשת ההעברה באוויר נשמרת, ורק אחרי שהשמירה אושרה הפתק יורד מהלוח', async () => {
  // אותה הגנה של 🗃️ (``_leaveSurfaceAfterServer``): הבדיקה שלפני הבקשה לא ראתה את העריכה, כי היא נעשתה בזמן ההמתנה.
  // בלי ההמתנה לשמירה, הפתק היה יורד כשהשרת אישר, והתור והטיוטה שלו נמחקים איתו — העריכה אובדת.
  const env = archiveSandbox((req) => {
    if (req.url === '/api/note-boards') return [200, BOARDS_ANSWER];
    if (req.url.endsWith('/board')) {
      return [200, { ok: true, already_on_board: false, title_changed: false, board: { id: 'b2', name: 'עיצוב' },
                     note: { id: 'mv6', board_id: 'b2', title: '', content: 'גוף' } }];
    }
    if (req.method === 'GET' && req.url.endsWith('/note/mv6')) {
      return [200, { ok: true, note: { id: 'mv6', board_id: 'b2', content: 'גוף + בזמן ההעברה', updated_at: 'T1' } }];
    }
    return [200, { ok: true, updated_at: 'T1' }];
  });
  const leave = holdLeaveRequest(env, '/board');
  const save = holdNoteSave(env, 'mv6');
  const { m, el } = await pinnableNote(env, { id: 'mv6', content: 'גוף', updated_at: 'T0' });
  try {
    const { done } = await startMove(m, el);
    pickerItems(env.sb)[0]._listeners.click(clickEv());
    eq(await leave.reached(), true, 'בקרה: בקשת ההעברה יצאה');
    editNote(m, el, 'גוף + בזמן ההעברה');
    leave.release();
    eq(await save.reached(), true, 'השמירה של העריכה יצאה');
    eq(m.notes.has('mv6'), true, 'וכל עוד היא לא אושרה — הפתק עדיין כאן');
    save.release();
    await done;
    eq(JSON.stringify(savedContents(env.requests, 'mv6')), JSON.stringify(['גוף + בזמן ההעברה']), 'העריכה נשמרה');
    eq(m.notes.has('mv6'), false, 'השמירה אושרה, והקריאה הטרייה מראה לוח אחר — הפתק ירד');
  } finally { stopSaveTimers(m); }
});

check('העברה ללוח: "כבר בלוח הזה" (העברה מקבילה הקדימה) — המסך מתיישר לפי קריאה טרייה, והפתק יורד מהלוח', async () => {
  // עד הריוויו התשובה הזו רק הציגה הודעה, והפתק נשאר מוצג בלוח שהוא כבר אינו נמצא בו.
  const env = archiveSandbox((req) => {
    if (req.url === '/api/note-boards') return [200, BOARDS_ANSWER];
    if (req.url.endsWith('/board')) return [200, { ok: true, already_on_board: true, board: { id: 'b2', name: 'עיצוב' } }];
    if (req.method === 'GET' && req.url.endsWith('/note/mv8')) {
      return [200, { ok: true, note: { id: 'mv8', board_id: 'b2', content: 'x', title: '' } }];
    }
    return [200, { ok: true }];
  });
  const { m, el } = await pinnableNote(env, { id: 'mv8', content: 'x' });
  const { done } = await startMove(m, el);
  pickerItems(env.sb)[0]._listeners.click(clickEv());
  await done;
  eq(env.requests.some((r) => r.method === 'GET' && r.url.endsWith('/note/mv8')), true, 'נקרא מחדש');
  eq(m.notes.has('mv8'), false, 'הקריאה מראה לוח אחר — הפתק ירד');
  eq(env.toasts[0].message, 'הפתק כבר בלוח "עיצוב".', 'ההודעה');
});

check('פיוס: board_id מהשרת מתעדכן ברשומה — ותשובה ישנה אינה מחזירה לוח קודם', async () => {
  const env = archiveSandbox();
  const { m } = await openOnFilesPage(env, { id: 'fpb', content: '' });
  const entry = m.notes.get('fpb');
  eq(entry.data.board_id, 'b1', 'בקרה: הלוח שבו הפתק נפתח');
  m._reconcileServerNote({ id: 'fpb', board_id: 'b2', content: '', title: 'נעוץ', color: 'yellow' }, 'poll', 5);
  eq(entry.data.board_id, 'b2', 'דגימה של פתק שהועבר ממקום אחר — הרשומה זוכרת את הלוח החדש');
  m._reconcileServerNote({ id: 'fpb', board_id: 'b1', content: '', title: 'נעוץ', color: 'yellow' }, 'poll', 3);
  eq(entry.data.board_id, 'b2', 'קריאה שיצאה לפני — נזרקת, והלוח אינו חוזר אחורה');
});

check('העברה ללוח: שורת הסטטוס בחלון היא div ולא p — ``dark-mode.css`` צובע כל p בערכות הכהות', async () => {
  const env = archiveSandbox((req) => (req.url === '/api/note-boards' ? [500, { ok: false }] : [200, { ok: true }]));
  const { m, el } = await pinnableNote(env, { id: 'mv9', content: 'x' });
  const { done } = await startMove(m, el);
  const status = env.sb.document.body.querySelector('.sticky-board-picker-status');
  eq(status.tagName, 'div', 'div');
  eq(env.sb.document.body.querySelector('.sticky-board-picker-title').tagName, 'div', 'וגם הכותרת');
  for (const fn of env.docKeys) fn(keyEv('Escape'));
  await done;
});

check('העברה ללוח: פתק עם שמירה שנכשלה אינו זז, וההודעה אומרת למה — לפני שהחלון נפתח', async () => {
  const env = archiveSandbox(moveHandler([200, { ok: true }]));
  const { m, el } = await pinnableNote(env, { id: 'mv7', content: 'גוף' });
  m._hasUnsavedLocalEdits = () => true;
  m._flushFor = async () => 'failed';
  // מרוץ מול תקרה, ולא ``await`` ישיר: אילו החלון היה נפתח, ההעברה הייתה מחכה ללחיצה, והבדיקה הייתה נתקעת במקום להיכשל.
  const outcome = await Promise.race([m._moveNoteToBoard(el).then(() => 'done'), hang(1000)]);
  eq(outcome, 'done', 'ההעברה נעצרה מיד — בלי לחכות לבחירה');
  eq(pickerItems(env.sb).length, 0, 'החלון לא נפתח');
  eq(moveRequests(env.requests).length, 0, 'שום בקשת העברה');
  eq(env.toasts[0].message.includes('להעביר אותו ללוח אחר'), true, `ההסבר — ${env.toasts[0].message}`);
});

check('העברה ללוח, בארכיון: "החזר ללוח" — הכרטיס יורד מהארכיון אחרי שהשרת אישר', async () => {
  const answer = [200, { ok: true, already_on_board: false, title_changed: false, board: { id: 'b2', name: 'עיצוב' },
    note: { id: 'arm', board_id: 'b2', title: 'שם', archived_at: null, content: '' } }];
  const env = archiveSandbox(moveHandler(answer));
  const { m, el, deleted } = await openArchive(env, { id: 'arm', board_id: '', archived_at: '2026-12-01T09:00:00+00:00' });
  const { done } = await startMove(m, el);
  eq(env.sb.document.body.querySelector('.sticky-board-picker-title').textContent, 'לאיזה לוח להחזיר את הפתק?', 'הכותרת');
  eq(pickerItems(env.sb).length, 3, 'מהארכיון — כל הלוחות');
  pickerItems(env.sb)[0]._listeners.click(clickEv());
  await done;
  eq(deleted.join(), 'arm', 'העמוד קיבל את המזהה — הכרטיס יורד');
  eq(m.notes.has('arm'), false, 'הפתק ירד');
  eq(env.toasts[0].message, 'הפתק הוחזר ללוח "עיצוב".', 'ההודעה');
});

check('📎 בלוח: נועץ, שולח כמה כרטיסים נכנסים במסך, ומתעדכן לפי מה שהשרת ענה', async () => {
  const env = archiveSandbox((req) => (req.url.endsWith('/files-page-pin')
    ? [200, { ok: true, already_pinned: false, files_page_pinned_at: '2026-11-10T10:00:00+00:00' }] : [200, { ok: true }]));
  // שורה ברוחב 366 (טלפון) נמדדה בעמוד הקבצים ונשמרה — נכנסים בה שני כרטיסים
  const store = { 'sticky-notes:files-page-row-width': '366' };
  env.sb.window.localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v; } };
  const { m, el, menuItems, clickPin } = await pinnableNote(env, { id: 'pb2', content: 'x' });
  eq(menuItem(menuItems(), 'files-page-pin').getAttribute('aria-checked'), 'false', 'בקרה: לא נעוץ');
  await clickPin();
  const [req] = pinRequests(env.requests);
  eq(req.method, 'POST', 'POST');
  eq(req.url, '/api/sticky-notes/note/pb2/files-page-pin', 'הכתובת');
  eq(req.body.device_limit, 2, 'כמה כרטיסים נכנסים בשורה ששמורה');
  eq(m.notes.get('pb2').data.files_page_pinned_at, '2026-11-10T10:00:00+00:00', 'המצב מהתשובה');
  eq(menuItem(menuItems(), 'files-page-pin').getAttribute('aria-checked'), 'true', 'ועכשיו מסומן');
  eq(env.toasts[0].opts.link.href, '/files', 'קישור לעמוד הקבצים');
  eq(m.notes.has('pb2'), true, 'בלוח הפתק נשאר במקומו');
});

check('📎 בלוח: בלי מדידה שמורה — אין device_limit, והשרת אוכף את התקרה הכללית', async () => {
  const env = archiveSandbox(() => [200, { ok: true, already_pinned: false, files_page_pinned_at: '2026-11-10T10:00:00+00:00' }]);
  const { clickPin } = await pinnableNote(env, { id: 'pb3', content: 'x' });
  await clickPin();
  eq('device_limit' in pinRequests(env.requests)[0].body, false, 'לא נשלח');
});

check('📎 בלוח: מסך שאין בו מקום — ההודעה אומרת "במסך הזה", ולא שהתקרה הכללית מלאה', async () => {
  const env = archiveSandbox(() => [409, { ok: false, error: 'files_page_pins_full', max: 2, pinned: 4, device_limited: true }]);
  const { m, clickPin } = await pinnableNote(env, { id: 'pb4', content: 'x' });
  await clickPin();
  eq(env.toasts[0].type, 'error', 'שגיאה');
  eq(env.toasts[0].message.includes('במסך הזה'), true, env.toasts[0].message);
  eq(env.toasts[0].message.includes('2') && env.toasts[0].message.includes('4'), true, env.toasts[0].message);
  eq(m.notes.get('pb4').data.files_page_pinned_at || null, null, 'לא סומן כנעוץ');
});

check('📎 בלוח: התקרה הכללית מלאה — אומרים כמה, ולא מורידים פתק ישן', async () => {
  const env = archiveSandbox(() => [409, { ok: false, error: 'files_page_pins_full', max: 4, pinned: 4, device_limited: false }]);
  const { clickPin } = await pinnableNote(env, { id: 'pb5', content: 'x' });
  await clickPin();
  eq(env.toasts[0].message.includes('4') && !env.toasts[0].message.includes('במסך הזה'), true, env.toasts[0].message);
  eq(pinRequests(env.requests).length, 1, 'בקשה אחת — אין "פינוי" אוטומטי');
});

check('📎 בלוח: לחיצה כפולה בזמן שהבקשה באוויר שולחת בקשה אחת', async () => {
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const env = archiveSandbox(() => [200, { ok: true, already_pinned: false, files_page_pinned_at: '2026-11-10T10:00:00+00:00' }]);
  const realFetch = env.sb.fetch;
  env.sb.fetch = async (url, init) => { await gate; return realFetch(url, init); };
  const { m, el } = await pinnableNote(env, { id: 'pb6', content: 'x' });
  const a = m._toggleFilesPagePin(el);
  const b = m._toggleFilesPagePin(el);
  release();
  await Promise.all([a, b]);
  eq(pinRequests(env.requests).length, 1, 'בקשה אחת');
});

check('📎 בלוח: בקשה שלא חוזרת נגמרת בתקרה, והדגל נכבה', async () => {
  const env = archiveSandbox();
  env.sb.fetch = () => new Promise(() => {});
  const deadlines = [];
  const realSetTimeout = env.sb.setTimeout;
  env.sb.setTimeout = (fn, ms) => (ms === 15000 ? (deadlines.push(fn), 0) : realSetTimeout(fn, ms));
  const { m, el } = await pinnableNote(env, { id: 'pb7', content: 'x' });
  const run = m._toggleFilesPagePin(el);
  await tick();
  eq(m.notes.get('pb7').filesPagePinning, true, 'בקרה: דלוק בזמן ההמתנה');
  deadlines[0]();
  await run;
  eq(m.notes.get('pb7').filesPagePinning, false, 'נכבה');
  env.sb.setTimeout = realSetTimeout;
});

check('כמה כרטיסים נכנסים: k·w + (k−1)·gap ≤ שורה', () => {
  const L = sandbox.window.StickyNotesFilesPage;
  eq(L.cardsThatFit(L.CARD_W), 1, 'בדיוק כרטיס אחד');
  eq(L.cardsThatFit(L.CARD_W * 2 + L.CARD_GAP), 2, 'בדיוק שניים');
  eq(L.cardsThatFit(L.CARD_W * 2 + L.CARD_GAP - 1), 1, 'פיקסל אחד חסר');
  eq(L.cardsThatFit(0), 0, 'אפס');
  eq(L.cardsThatFit(NaN), 0, 'NaN אינו עובר בדיקת טווח');
  eq(L.cardsThatFit(100, 30, 10), 2, 'רוחב ומרווח אחרים — הפס');
});

check('רוחב השורה השמור: הגדול ביותר, ולא האחרון — ומספר שאינו תקין אינו מדידה', () => {
  const store = {};
  sandbox.window.localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v; } };
  const L = sandbox.window.StickyNotesFilesPage;
  eq(L.deviceLimit(), null, 'בלי מדידה — null, ולא אפס');
  L.recordRowWidth(800);
  L.recordRowWidth(366);
  eq(store['sticky-notes:files-page-row-width'], '800', 'הגדול נשמר');
  eq(L.deviceLimit(), L.cardsThatFit(800), 'ההגבלה לפי הגדול');
  store['sticky-notes:files-page-row-width'] = 'זבל';
  eq(L.deviceLimit(), null, 'ערך שנערך ביד אינו מדידה');
  sandbox.window.localStorage = undefined;
  eq(L.deviceLimit(), null, 'אחסון חסום — null, בלי לזרוק');
});

check('רוחב השורה נשמר כמו שנמדד: שבר פיקסל מתחת לגבול אינו מוסיף כרטיס', () => {
  // שני כרטיסים נכנסים מ-348 (2·168 + 12). שורה של 347.6 מחזיקה אחד — ועיגול ל-348 היה מתיר נעיצה
  // של שני, שבמסך הזה מוצג רק מאחורי "+N".
  const store = {};
  sandbox.window.localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = v; } };
  const L = sandbox.window.StickyNotesFilesPage;
  L.recordRowWidth(347.6);
  eq(L.deviceLimit(), 1, 'כרטיס אחד');
  L.recordRowWidth(348);
  eq(L.deviceLimit(), 2, 'מ-348 — שניים');
  sandbox.window.localStorage = undefined;
});

check('שם השדה בדפדפן זהה לשם השדה בפייתון', () => {
  const py = /^FILES_PAGE_PIN_FIELD\s*=\s*"([^"]+)"/m.exec(PY_SRC)[1];
  const js = /const FILES_PAGE_PIN_FIELD = '([^']+)';/.exec(fs.readFileSync(MODULE_PATH, 'utf8'))[1];
  eq(js, py, 'השם');
});

check('קוד בשורה בכותרת קצרה — אותו כלל של הפתק: רצף נסגר ברצף באותו אורך, ובלי סוגר נשאר טקסט', () => {
  const seg = (s) => sandbox.window.StickyNotesText.inlineCodeSegments(s).map((x) => `${x.code ? 'c' : 't'}:${x.text}`);
  eq(seg('לבדוק את `deploy.sh` לפני').join('|'), 't:לבדוק את |c:deploy.sh|t: לפני', 'קטע אחד');
  eq(seg('בלי קוד').join('|'), 't:בלי קוד', 'בלי גרשיים');
  eq(seg('`פותח` ו-`סוגר`').join('|'), 'c:פותח|t: ו-|c:סוגר', 'שניים');
  eq(seg('יתום ` בלי סוגר').join('|'), 't:יתום ` בלי סוגר', 'רצף בלי סוגר הוא טקסט');
  eq(seg('``a ` b``').join('|'), 'c:a ` b', 'רצף כפול מכיל גרש בודד');
  eq(seg('').length, 0, 'ריק');
  // הכלל הוא של הפתק: אותה תשובה כמו ``_parseInline`` על קטעי הקוד
  const m = new StickyNotesManager({ board: 'seg' });
  const parsed = m._parseInline('א `ב` ג `` `ד` ``').filter((x) => x.type === 'code').map((x) => x.text);
  const ours = sandbox.window.StickyNotesText.inlineCodeSegments('א `ב` ג `` `ד` ``').filter((x) => x.code).map((x) => x.text);
  eq(ours.join('|'), parsed.join('|'), 'זהה למנוע של הפתק');
});

check('כרטיס של פתק: קוד בשם מוצג כ-<code> בלי הגרשיים, והטקסט סביבו ברצפים בכיוון שלהם', () => {
  // נופל על הכרטיס שלפני השינוי: השם נכנס כרצפים בלבד, והגרשיים נשארו תווים גלויים.
  const sb = fakeDomSandbox();
  // הצבע של כרטיס הוא טוקן (``style.setProperty``), כמו ב-``CSSStyleDeclaration``.
  const make = sb.document.createElement;
  sb.document.createElement = (tag) => {
    const el = make(tag);
    const props = {};
    el.style.setProperty = (k, v) => { props[k] = String(v); };
    el.style.getPropertyValue = (k) => props[k] || '';
    return el;
  };
  vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'webapp', 'static', 'js', 'note-cards.js'), 'utf8'), sb);
  const card = sb.window.NoteCards.buildCard({ id: 'c1', title: 'לבדוק `deploy.sh` לפני', color: '#ffffcc' }, {
    variant: 'files-page-card',
  });
  const title = card.querySelector('.archive-card-title');
  const parts = title.children.map((c) => `${c.tagName.toLowerCase()}:${c.textContent}`);
  eq(parts.join('|'), 'span:לבדוק |code:deploy.sh|span: לפני', 'הקטעים');
  eq(title.textContent.includes('`'), false, 'אין גרשיים גלויים');
  const code = title.children.find((c) => c.tagName.toLowerCase() === 'code');
  // ``dir="auto"`` כמו קוד בשורה בפתק עצמו (``fillTitle``): הכיוון לפי האות החזקה הראשונה בקוד. עד נובמבר 2026 זה
  // היה ``dir="ltr"``, ושם קובץ בעברית בין גרשיים הוצג על הכרטיס עם הסיומת מימין לשם.
  eq(code.getAttribute('dir'), 'auto', 'הכיוון של הקוד לפי התוכן שלו');
  eq(card.className, 'archive-card files-page-card', 'הווריאנט');
  eq(card.style.getPropertyValue('--archive-card-color'), '#ffffcc', 'הצבע כטוקן');
  // **וכרטיס הארכיון** — בלי וריאנט — באותו כלל, מול המנוע האמיתי של הפתק.
  const archived = sb.window.NoteCards.buildCard({ id: 'c2', title: 'תיקון `save_file`', color: '#ffffcc' }, {});
  const archivedTitle = archived.querySelector('.archive-card-title');
  eq(archived.className, 'archive-card', 'כרטיס הארכיון, בלי וריאנט');
  eq(archivedTitle.children.map((c) => `${c.tagName.toLowerCase()}:${c.textContent}`).join('|'),
    'span:תיקון |code:save_file', 'הקטעים בכרטיס הארכיון');
  // **ושם קובץ עברי בשם הכרטיס נבנה כמו בפתק** (``fillInlineCode``): ``dir="rtl"`` והסיומת ב-``<bdi>``. נופל על
  // הכרטיס שלפני הפירוק, שבנה את הקוד בעצמו עם ``dir="auto"``.
  const named = sb.window.NoteCards.buildCard({ id: 'c3', title: 'עדכון `מדריך-תצוגת-Markdown-RTL.md`', color: '#ffffcc' }, {});
  const fileCode = named.querySelector('.archive-card-title').children.find((c) => c.tagName.toLowerCase() === 'code');
  eq(fileCode.getAttribute('dir'), 'rtl', 'שם קובץ עברי: dir="rtl"');
  eq(fileCode.children.map((c) => (c.nodeType === 3 ? `text:${c.textContent}` : `${c.tagName.toLowerCase()}:${c.textContent}`)).join('|'),
    'text:מדריך-תצוגת-Markdown-RTL.|bdi:md', 'השם, הנקודה, והסיומת ב-bdi');
  eq(fileCode.textContent, 'מדריך-תצוגת-Markdown-RTL.md', 'והטקסט זהה למקור');
});

// ---------- עדכון בזמן אמת: מיפוי הסמן, שייכות למשטח, והפיוס ----------
//
// הזרימה המלאה — דגימה, 409, ההתראה, כל המשטחים — נבדקת בכרומיום מול הראוטים האמיתיים
// (``tests/test_sticky_notes_live_sync_browser.py``). כאן החלקים שמכריעים: איפה הסמן נוחת אחרי
// שהתוכן התחלף, מתי פתק עזב את המשטח, ומה הפיוס עושה בכל אחד מהמצבים.

check('סמן: קידומת נשארת, סיומת זזה עם הסוף, ובאזור שהשתנה — לסוף האזור החדש', () => {
  const map = (a, b, i) => fileMgr._mapOffsetAcrossReplace(a, b, i);
  const OLD = 'כותרת\nשורה ראשונה\nשורה שנייה';
  const NEW = 'כותרת\nשורה חדשה\nשורה ראשונה\nשורה שנייה';
  const second = OLD.indexOf('שורה שנייה');
  eq(map(OLD, NEW, 2), 2, 'בקידומת — אותו היסט');
  eq(NEW.slice(map(OLD, NEW, second)).startsWith('שורה שנייה'), true, 'בסיומת — אותו טקסט');
  eq(map(OLD, NEW, OLD.length), NEW.length, 'סוף נשאר סוף');
  eq(map('abcXYZdef', 'abcQdef', 4), 'abcQ'.length, 'בתוך האזור שהשתנה — סוף האזור החדש');
  eq(map('', 'חדש', 0), 0, 'טקסט ריק');
  eq(map('ישן', '', 2), 0, 'הכול נמחק');
  eq(map('abc', 'abc', 99), 3, 'היסט מעבר לסוף נחתך');
});

check('סמן: לעולם לא באמצע זוג surrogate (H6)', () => {
  // אותו חצי ראשון של שני אימוג'ים שונים — הקידומת המשותפת הייתה נגמרת באמצע האימוג'י.
  const OLD = 'א😀ב';   // 😀 = d83d de00
  const NEW = 'א😃ב';   // 😃 = d83d de03
  const isLow = (c) => c >= 0xDC00 && c <= 0xDFFF;
  // וסמן ישן שכבר עמד באמצע אימוג'י (``selectionStart`` שנקבע בקוד), בסיומת שזזה כולה.
  const cases = [[OLD, NEW], ['x😀y', 'zx😀y'], ['😀😀', '😀😀😀']];
  for (const [a, b] of cases) {
    for (let i = 0; i <= a.length; i++) {
      const out = fileMgr._mapOffsetAcrossReplace(a, b, i);
      if (out > 0 && out < b.length && isLow(b.charCodeAt(out))) {
        throw new Error(`היסט ${i} נחת באמצע זוג surrogate (${out}) ב-${JSON.stringify([a, b])}`);
      }
    }
  }
});

check('שייכות למשטח: לפי השדות של הפתק כמו שהשרת החזיר אותו', () => {
  const archive = new StickyNotesManager({ archive: true, container: sandbox.document.body, anchorHost: null });
  const files = new StickyNotesManager({ filesPage: true, container: sandbox.document.body, anchorHost: null });
  const board = new StickyNotesManager({ board: 'b1', anchorHost: null });
  eq(board._noteBelongsHere({ board_id: 'b1', archived_at: null }), true, 'לוח — אותו לוח');
  eq(board._noteBelongsHere({ board_id: 'b2', archived_at: null }), false, 'לוח — הועבר ללוח אחר');
  eq(board._noteBelongsHere({ archived_at: '2026-11-14T10:00:00+00:00' }), false, 'לוח — עבר לארכיון');
  eq(fileMgr._noteBelongsHere({ archived_at: null }), true, 'קובץ — פעיל');
  eq(fileMgr._noteBelongsHere({ archived_at: '2026-11-14T10:00:00+00:00' }), false, 'קובץ — עבר לארכיון');
  eq(archive._noteBelongsHere({ archived_at: '2026-11-14T10:00:00+00:00' }), true, 'ארכיון — בארכיון');
  eq(archive._noteBelongsHere({ archived_at: null }), false, 'ארכיון — שוחזר');
  eq(files._noteBelongsHere({ files_page_pinned_at: '2026-11-14T10:00:00+00:00' }), true, 'עמוד הקבצים — נעוץ');
  eq(files._noteBelongsHere({ files_page_pinned_at: null }), false, 'עמוד הקבצים — הוסר מהנעיצה');
  eq(board._noteBelongsHere(null), false, 'לא פתק');
});

/** פתק רשום עם בסיס מהשרת, כמו ש-``_renderNote`` רושם. */
function liveNote(id, content, token) {
  const n = registerNote(fileMgr, id, content);
  n.el.dataset.updatedAt = token;
  n.entry.base = { content, title: '', updated_at: token };
  n.entry.unconfirmed = [];
  return n;
}
function cleanupLive(id) {
  fileMgr._pending.delete(id);
  fileMgr.notes.delete(id);
  if (fileMgr._saveDebounced && fileMgr._saveDebounced.cancel) fileMgr._saveDebounced.cancel();
  if (fileMgr._autoFlushTimer) { clearInterval(fileMgr._autoFlushTimer); fileMgr._autoFlushTimer = null; }
}
const SRV = (id, content, token, extra) => Object.assign({ id, content, title: '', updated_at: token, color: '#ffffcc' }, extra || {});

check('פיוס: פתק שאיש לא עורך מתעדכן, והבסיס והאסימון זזים יחד', () => {
  const n = liveNote('lv1', 'ישן', 'T0');
  try {
    eq(fileMgr._reconcileServerNote(SRV('lv1', 'חדש', 'T1'), 'poll'), 'applied');
    eq(n.ta.value, 'חדש', 'התיבה');
    eq(n.entry.base.content, 'חדש', 'הבסיס');
    eq(n.el.dataset.updatedAt, 'T1', 'האסימון');
    eq(fileMgr._undoState(n.el).stack.length, 0, 'מחסנית הביטול ריקה — אין חזרה לגרסה שכבר אינה');
  } finally { cleanupLive('lv1'); }
});

check('פיוס: פתק בעריכה אינו מוחלף בדגימה — התראה, והאסימון נשאר', () => {
  const n = liveNote('lv2', 'ישן', 'T0');
  n.entry.editing = true;
  try {
    eq(fileMgr._reconcileServerNote(SRV('lv2', 'חדש', 'T1'), 'poll'), 'notified');
    eq(n.ta.value, 'ישן', 'התיבה לא נגעה');
    eq(n.el.dataset.updatedAt, 'T0', 'האסימון לא זז — אחרת השמירה הבאה הייתה דורסת');
    eq(fileMgr._isSaveHeld('lv2'), true, 'השמירות מוחזקות');
    eq(!!n.el.querySelector('.sticky-note-remote'), true, 'ההתראה בפתק');
  } finally { cleanupLive('lv2'); }
});

check('פיוס: ברענון של הכניסה לעריכה, בלי הקלדה — מוחלף', () => {
  const n = liveNote('lv3', 'ישן', 'T0');
  n.entry.editing = true;
  try {
    eq(fileMgr._reconcileServerNote(SRV('lv3', 'חדש', 'T1'), 'enter-edit'), 'applied');
    eq(n.ta.value, 'חדש');
  } finally { cleanupLive('lv3'); }
});

check('פיוס: שינוי מקומי שלא נשמר אינו מוחלף גם ברענון של הכניסה לעריכה', () => {
  const n = liveNote('lv4', 'ישן', 'T0');
  n.entry.editing = true;
  n.ta.value = 'ישן + שלי';
  try {
    eq(fileMgr._reconcileServerNote(SRV('lv4', 'חדש', 'T1'), 'enter-edit'), 'notified');
    eq(n.ta.value, 'ישן + שלי');
  } finally { cleanupLive('lv4'); }
});

check('פיוס: שמירה שלנו שהתשובה עליה אבדה — הבסיס מתיישר, בלי התראה', () => {
  const n = liveNote('lv5', 'ישן', 'T0');
  n.ta.value = 'ישן + שלי';
  fileMgr._rememberUnconfirmed('lv5', { content: 'ישן + שלי' });
  try {
    eq(fileMgr._reconcileServerNote(SRV('lv5', 'ישן + שלי', 'T1'), 'conflict'), 'adopted');
    eq(n.entry.base.content, 'ישן + שלי', 'הבסיס');
    eq(n.el.dataset.updatedAt, 'T1', 'האסימון — השמירה הבאה לא תידחה שוב');
    eq(!!n.el.querySelector('.sticky-note-remote'), false, 'אין התראה על הטקסט של המשתמש עצמו');
  } finally { cleanupLive('lv5'); }
});

check('"עדכן": הגרסה מהשרת נכנסת, ומה שהוקלד הוא צעד ביטול אחד', () => {
  const n = liveNote('lv6', 'ישן', 'T0');
  n.entry.editing = true;
  n.ta.value = 'ישן + שלי';
  try {
    fileMgr._reconcileServerNote(SRV('lv6', 'חדש', 'T1'), 'poll');
    fileMgr._acceptRemote(n.el);
    eq(n.ta.value, 'חדש', 'התיבה');
    eq(n.el.dataset.updatedAt, 'T1', 'האסימון');
    const st = fileMgr._undoState(n.el);
    eq(st.stack.length, 1, 'צעד אחד');
    eq(st.stack[0], 'ישן + שלי', 'מה שהוקלד');
    eq(fileMgr._isSaveHeld('lv6'), false, 'השמירות משוחררות');
  } finally { cleanupLive('lv6'); }
});

check('"התעלם": הבסיס עובר לגרסה שבהתראה, והשינוי המקומי נשלח מעליה', () => {
  const n = liveNote('lv7', 'ישן', 'T0');
  n.entry.editing = true;
  n.ta.value = 'ישן + שלי';
  try {
    fileMgr._reconcileServerNote(SRV('lv7', 'חדש', 'T1'), 'poll');
    fileMgr._ignoreRemote(n.el);
    eq(n.ta.value, 'ישן + שלי', 'התיבה נשארת');
    eq(fileMgr._withToken('lv7', fileMgr._pending.get('lv7')).prev_updated_at, 'T1', 'נשלח עם האסימון של הגרסה שבהתראה');
    eq(fileMgr._pending.get('lv7').content, 'ישן + שלי', 'והטקסט של המשתמש בתור');
  } finally { cleanupLive('lv7'); }
});

check('פיוס: שינוי צבע בלבד מוחל, בלי לגעת בתוכן', () => {
  const n = liveNote('lv8', 'גוף', 'T0');
  n.entry.data.color = '#ffffcc';
  try {
    eq(fileMgr._reconcileServerNote(SRV('lv8', 'גוף', 'T0', { color: '#cce5ff' }), 'poll'), 'same');
    eq(n.el.style.backgroundColor, '#cce5ff', 'הצבע');
    eq(n.ta.value, 'גוף');
  } finally { cleanupLive('lv8'); }
});

check('פיוס: תשובה של קריאה שיצאה לפני מה שהפתק נשען עליו נזרקת, ואינה מחזירה גרסה ישנה', () => {
  // קריאה 2 (הרענון בכניסה לעריכה) חזרה קודם עם גרסה חדשה; קריאה 1 (דגימה, או עדכון שחיכה ללחיצה) חוזרת
  // אחריה עם הגרסה שלפני. בלי מספר הקריאה, הפיוס היה מחיל את הישנה — או מעלה עליה התראה.
  const n = liveNote('lv9', 'ישן', 'T0');
  try {
    eq(fileMgr._reconcileServerNote(SRV('lv9', 'חדש יותר', 'T2'), 'poll', 2), 'applied');
    eq(fileMgr._reconcileServerNote(SRV('lv9', 'חדש', 'T1'), 'poll', 1), 'stale', 'הקריאה המוקדמת נזרקת');
    eq(n.ta.value, 'חדש יותר', 'התיבה על הגרסה החדשה');
    eq(n.el.dataset.updatedAt, 'T2', 'והאסימון לא חזר אחורה');
    // שמירה שאושרה היא מבט טרי על השרת: כל קריאה שיצאה לפניה ישנה ממנה.
    const before = fileMgr._nextReadSeq();
    fileMgr._onSaveConfirmed('lv9', { content: 'חדש יותר + שלי' }, 'T3', null);
    eq(fileMgr._reconcileServerNote(SRV('lv9', 'חדש יותר', 'T2'), 'poll', before), 'stale', 'קריאה שיצאה לפני השמירה');
    eq(n.entry.base.content, 'חדש יותר + שלי', 'הבסיס הוא מה שנשמר');
  } finally { cleanupLive('lv9'); }
});

check('סגירת לשונית: פתק שנבדק בו 409 עם שינוי בתור מבקש אישור, גם בלי התראה פתוחה', () => {
  // בזמן ההכרעה של 409 (``entry.resolving``) המטען בתור והפתק מוחזק — השמירה בסגירה מדלגת עליו. בלי
  // התראה (``entry.remote``) הבדיקה הקודמת דילגה על הפתק, והשינוי נעלם בסגירה בלי שאלה.
  // מנהל משלה: ``_hasHeldLocalEdits`` עובר על כל הפתקים, ובדיקות אסינכרוניות אחרות משאירות ב-``fileMgr`` פתקים
  // עם שמירה באוויר בזמן שזו רצה.
  const mgr = new StickyNotesManager('lv10-file');
  const n = registerNote(mgr, 'lv10', 'ישן');
  n.el.dataset.updatedAt = 'T0';
  n.entry.base = { content: 'ישן', title: '', updated_at: 'T0' };
  n.entry.unconfirmed = [];
  try {
    n.ta.value = 'ישן + שלי';
    mgr._pending.set('lv10', { content: 'ישן + שלי' });
    n.entry.resolving = true;
    eq(mgr._hasHeldLocalEdits(), true, 'יש מה לאבד');
    // גם מטען בלי שדה עריכה — הזזה — נעלם בסגירה כשהפתק מוחזק.
    n.ta.value = 'ישן';
    mgr._pending.set('lv10', { position: { x: 1, y: 2 } });
    eq(mgr._hasHeldLocalEdits(), true, 'הזזה שבתור');
    n.entry.resolving = false;
    eq(mgr._hasHeldLocalEdits(), false, 'פתק שאינו מוחזק נשלח בסגירה — אין סיבה לשאול');
    // ומטען שמחכה מאחורי שמירה שבאוויר — שמירה אחת בכל רגע, והתשובה לא תגיע לעמוד שנסגר.
    mgr._inFlight.set('lv10', { data: {}, promise: new Promise(() => {}) });
    eq(mgr._hasHeldLocalEdits(), true, 'מטען מאחורי שמירה שבאוויר');
    mgr._pending.delete('lv10');
    eq(mgr._hasHeldLocalEdits(), false, 'שמירה באוויר בלי מטען אחריה — היא keepalive, אין מה לאבד');
  } finally {
    n.entry.resolving = false;
    mgr._pending.clear();
    mgr._inFlight.clear();
    mgr.notes.clear();
    if (mgr._saveDebounced && mgr._saveDebounced.cancel) mgr._saveDebounced.cancel();
    if (mgr._autoFlushTimer) { clearInterval(mgr._autoFlushTimer); mgr._autoFlushTimer = null; }
  }
});

// ---------- שמירה ו-keepalive: מכסה משותפת של 64KiB (``sendSaveRequest``) ----------
//
// בקשת keepalive נכשלת כשסכום הגופים של בקשות ה-keepalive שבאוויר, יחד עם שלה, עובר 64KiB (Fetch Standard, 4.6
// צעד 10; נמדד בכרומיום 158). עד נובמבר 2026 כל שמירה יצאה עם keepalive, וגוף גדול לא יצא מהעמוד בכלל.
//
// **כל בדיקה כאן בסנדבוקס משלה** (``keepaliveSandbox``): הבדיקות מחזיקות בקשות באוויר לאורך כמה סבבים, והבדיקות
// האסינכרוניות בקובץ רצות במקביל. ``withFetch`` מחליף את ה-``fetch`` של הסנדבוקס המשותף, ובקשה של בדיקה אחרת
// הייתה נופלת לידיים של הבדיקה הזו — וגם המונה של המכסה הוא ברמת המודול, כלומר אחד לכל סנדבוקס.

/**
 * ``fetch`` מבוקר: כל ``PUT``/``POST`` נרשם עם האפשרויות שלו, והתשובה מחכה — ``respond`` מחזיר את הכותרות,
 * ו-``finishBody`` משחרר את הגוף (``json``). כך אפשר להחזיק כמה שמירות באוויר יחד, ולבדוק מה קורה בין הכותרות
 * לגוף. כל קריאה אחרת — טעינת הרשימה בבניית המנהל — **אינה חוזרת**: רשימה שהייתה חוזרת הייתה מחליפה את הפתקים
 * שהבדיקה רשמה ביד, ושמירה של פתק שאינו במנהל אינה יוצאת (``_withToken``).
 */
function heldFetch() {
  const calls = [];
  const handler = (url, opts) => {
    const method = opts && opts.method;
    if (method !== 'PUT' && method !== 'POST') return new Promise(() => {});
    return new Promise((resolve, reject) => {
      let finish;
      const body = new Promise((r) => { finish = r; });
      const call = { url, opts, bodyRead: false };
      call.respond = (status = 200, json = { ok: true, updated_at: 'T9' }) => resolve({
        ok: status >= 200 && status < 300, status,
        json: () => body.then(() => { call.bodyRead = true; return json; }),
      });
      call.finishBody = () => finish();
      call.release = (status, json) => { call.respond(status, json); call.finishBody(); };
      //: כשל רשת — מה ש-``fetch`` עושה כשאין חיבור: נדחה ב-``TypeError``, בלי תשובה.
      call.fail = () => reject(new TypeError('Failed to fetch'));
      calls.push(call);
    });
  };
  return { calls, handler };
}

/**
 * סנדבוקס משלה, עם ``heldFetch``, ומנהל אחד בה. ``storage`` — אחסון בזיכרון במקום ``localStorage`` שאינו שומר.
 *
 * ``opts.storage`` — אותו אחסון של סנדבוקס קודמת: **הטעינה הבאה של העמוד**, באותו דפדפן. ``opts.refuseWrites`` —
 * כשהיא מחזירה ``true``, ``setItem`` זורק ``QuotaExceededError`` כמו אחסון מלא. ``sb`` מוחזר כדי שבדיקה תוכל לענות
 * גם על בקשות שאינן שמירה (``sb.fetch`` הוא ה-``fetch`` הגלובלי של הסנדבוקס, ונקרא בזמן הקריאה).
 */
function keepaliveSandbox(name, opts = {}) {
  const sb = makeSandbox();
  // **אלמנטים אמיתיים (``FakeEl``), כמו בסנדבוקס הראשי** — ולא הסטאב של ``makeSandbox``, ש-``appendChild`` שלו אינו שומר
  // ילדים. מה שהקוד בונה בתוך הפתק (רצועת הטיוטה, סימון של כשל) נכנס לעץ של הפתק, והחיפוש הבא בעץ עובר דרכו.
  sb.document.createElement = (tag) => new FakeEl(tag);
  sb.document.createElementNS = (_ns, tag) => new FakeEl(tag);
  sb.document.createTextNode = sandbox.document.createTextNode;
  const { calls, handler } = heldFetch();
  sb.fetch = handler;
  const map = opts.storage || new Map();
  sb.localStorage = {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => {
      if (opts.refuseWrites && opts.refuseWrites()) {
        const err = new Error('The quota has been exceeded.');
        err.name = 'QuotaExceededError';
        throw err;
      }
      map.set(k, String(v));
    },
    removeItem: (k) => { map.delete(k); },
    key: (i) => Array.from(map.keys())[i] || null,
    get length() { return map.size; },
  };
  const mgr = new sb.window.StickyNotesManager(name);
  return { mgr, calls, storage: map, sb };
}
const utf8Bytes = (s) => new TextEncoder().encode(s).length;
//: גוף שנכנס לבדו במכסה, ושניים כמוהו לא — 40,000 תווי ASCII, כמו המדידה בכרומיום.
const FORTY_K = 'a'.repeat(40000);

/** פתק רשום עם בסיס מהשרת ב-``mgr`` — כמו ``liveNote``, למנהל משלה. */
function liveNoteOn(mgr, id, content, token) {
  const n = registerNote(mgr, id, content);
  n.el.dataset.updatedAt = token;
  n.entry.base = { content, title: '', updated_at: token };
  n.entry.unconfirmed = [];
  return n;
}
function cleanupMgr(mgr) {
  mgr._pending.clear();
  mgr._inFlight.clear();
  mgr.notes.clear();
  if (mgr._saveDebounced && mgr._saveDebounced.cancel) mgr._saveDebounced.cancel();
  if (mgr._autoFlushTimer) { clearInterval(mgr._autoFlushTimer); mgr._autoFlushTimer = null; }
}

check('keepalive: שמירה קטנה יוצאת עם keepalive, וגוף מעל 64KiB יוצא כבקשה רגילה — ולא נעלם', async () => {
  const { mgr, calls } = keepaliveSandbox('ka1-file');
  liveNoteOn(mgr, 'ka-small', 'x', 'T0');
  liveNoteOn(mgr, 'ka-big', 'x', 'T0');
  try {
    const small = mgr._sendUpdate('ka-small', { content: 'קצר' }, 0);
    const big = mgr._sendUpdate('ka-big', { content: 'a'.repeat(70000) }, 0);
    eq(calls.length, 2, 'שתי הבקשות יצאו');
    eq(calls[0].opts.keepalive, true, 'הקטנה — keepalive');
    eq(utf8Bytes(calls[1].opts.body) > 64 * 1024, true, 'בקרת שפיות: הגוף של הגדולה מעל המכסה');
    eq(calls[1].opts.keepalive, false, 'הגדולה — בקשה רגילה, ולא keepalive שהדפדפן היה דוחה');
    eq(mgr._inFlightWithoutKeepalive('ka-big'), true, 'השמירה שבאוויר יודעת שלא תשרוד סגירה');
    eq(mgr._inFlightWithoutKeepalive('ka-small'), false, 'והקטנה — כן');
    calls.forEach((c) => c.release());
    eq(await small, true, 'הקטנה נשמרה');
    eq(await big, true, 'הגדולה נשמרה');
  } finally { cleanupMgr(mgr); }
});

check('keepalive: המכסה משותפת לכל השמירות שבאוויר, ומשתחררת רק אחרי שגוף התשובה נקרא', async () => {
  // הדפדפן סופר בקשה עד שגוף התשובה שלה נגמר (נמדד: תשובה שלא נקראה ממשיכה לתפוס את המכסה). שחרור כשהכותרות
  // מגיעות היה שולח את הבקשה הבאה ל-keepalive שהדפדפן ידחה.
  const { mgr, calls } = keepaliveSandbox('ka2-file');
  for (const id of ['ka-a', 'ka-b', 'ka-c', 'ka-d']) liveNoteOn(mgr, id, 'x', 'T0');
  try {
    const a = mgr._sendUpdate('ka-a', { content: FORTY_K }, 0);
    const b = mgr._sendUpdate('ka-b', { content: FORTY_K }, 0);
    eq(calls[0].opts.keepalive, true, 'הראשונה נכנסת במכסה');
    eq(calls[1].opts.keepalive, false, 'השנייה, באוויר יחד איתה, כבר לא — הסכום מעל 64KiB');
    calls[0].respond();
    await tick();
    const c = mgr._sendUpdate('ka-c', { content: FORTY_K }, 0);
    eq(calls[2].opts.keepalive, false, 'הכותרות של הראשונה הגיעו, הגוף עוד לא נקרא — היא עדיין תופסת את המכסה');
    calls[0].finishBody();
    await a;
    const d = mgr._sendUpdate('ka-d', { content: FORTY_K }, 0);
    eq(calls[3].opts.keepalive, true, 'אחרי שהגוף נקרא — המכסה פנויה שוב');
    calls.slice(1).forEach((x) => x.release());
    await Promise.all([b, c, d]);
  } finally { cleanupMgr(mgr); }
});

check('keepalive: השמירה המרוכזת מחליטה לפי הגוף כולו, וקוראת את התשובה גם כשהיא אינה 200', async () => {
  const { mgr, calls } = keepaliveSandbox('ka3-file');
  liveNoteOn(mgr, 'kb-1', 'x', 'T0');
  liveNoteOn(mgr, 'kb-2', 'x', 'T0');
  try {
    mgr._pending.set('kb-1', { content: FORTY_K });
    mgr._pending.set('kb-2', { content: FORTY_K });
    const run = mgr._performSaveBatch();
    eq(calls.length, 1, 'בקשה מרוכזת אחת');
    eq(calls[0].url, '/api/sticky-notes/batch');
    eq(calls[0].opts.keepalive, false, 'שני גופים שכל אחד נכנס, ויחד לא — הבקשה כולה יוצאת רגילה');
    eq(mgr._inFlightWithoutKeepalive('kb-1') && mgr._inFlightWithoutKeepalive('kb-2'), true,
      'וכל פתק בה יודע שהשמירה שלו לא תשרוד סגירה');
    // 500 — המסלול הבודד שמתחת שולח כל פתק לחוד, **אחד אחרי השני** (``await`` בלולאה), ולכן כל בקשה חדשה
    // משוחררת כשהיא מופיעה. הגוף של ה-500 נקרא בכל זאת: אחרת הוא היה תופס את המכסה.
    calls[0].release(500, { ok: false });
    let settled = false;
    run.then(() => { settled = true; });
    for (let released = 1, i = 0; !settled && i < 200; i++) {
      while (released < calls.length) calls[released++].release();
      await tick();
    }
    eq(settled, true, 'השמירה המרוכזת והמסלול הבודד נגמרו');
    eq(calls[0].bodyRead, true, 'גוף התשובה של ה-500 נקרא');
    eq(calls.length, 3, 'ושני הפתקים נשלחו לחוד');
  } finally { cleanupMgr(mgr); }
});

check('סגירת לשונית: שמירה באוויר שאינה keepalive — הדפדפן שואל לפני סגירה', () => {
  const { mgr } = keepaliveSandbox('ka4-file');
  liveNoteOn(mgr, 'kh-1', 'x', 'T0');
  try {
    mgr._inFlight.set('kh-1', { data: {}, promise: new Promise(() => {}), flight: { keepalive: true } });
    eq(mgr._hasHeldLocalEdits(), false, 'keepalive — ממשיכה אחרי סגירה, אין מה לאבד');
    mgr._inFlight.set('kh-1', { data: {}, promise: new Promise(() => {}), flight: { keepalive: false } });
    eq(mgr._hasHeldLocalEdits(), true, 'בקשה רגילה — נקטעת עם העמוד');
  } finally { cleanupMgr(mgr); }
});

const DRAFT_ID = 'abcdefabcdefabcdefabcdef';
//: המפתח שתחתיו ``seedDraft`` כותב טיוטה — של לשונית קודמת.
const EARLIER_TAB_KEY = `sticky-notes:held-draft:${DRAFT_ID}:earlier-tab`;
const draftsOf = (map) => Array.from(map.entries()).filter(([k]) => k.startsWith('sticky-notes:held-draft:'))
  .map(([k, v]) => ({ key: k, draft: JSON.parse(v) }));

check('סגירת לשונית: טקסט ששמירתו לא תשרוד סגירה נשמר כטיוטה, וטקסט שבדרך ב-keepalive — לא', () => {
  // הטאבלט אינו מציג את שאלת beforeunload בסגירת לשונית, ולכן זו ההגנה היחידה שם.
  const { mgr, storage } = keepaliveSandbox('ka5-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.ta.value = 'בסיס + מה שהוקלד';
    mgr._inFlight.set(DRAFT_ID, { data: { content: n.ta.value }, promise: new Promise(() => {}), flight: { keepalive: true } });
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 0, 'השמירה שבאוויר היא keepalive ונושאת את הטקסט — אין טיוטה');

    // keepalive שאינו נושא את הטקסט: הזזה בלבד (למשל אחרי שהשמירה של הטקסט נדחתה), או טקסט שהשתנה מאז.
    for (const data of [{ position: { x: 1, y: 2 }, size: { width: 300, height: 200 } }, { content: 'בסיס + מה שהוק' }]) {
      mgr._inFlight.set(DRAFT_ID, { data, promise: new Promise(() => {}), flight: { keepalive: true } });
      mgr._persistDraftsThatWontSurviveClose();
      eq(draftsOf(storage).length, 1, `keepalive שאינו נושא את הטקסט (${Object.keys(data).join(',')}) — טיוטה`);
      mgr._removeHeldDraft(n.entry);
    }

    mgr._inFlight.set(DRAFT_ID, { data: { content: n.ta.value }, promise: new Promise(() => {}), flight: { keepalive: false } });
    mgr._persistDraftsThatWontSurviveClose();
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'בקשה רגילה — הטקסט נשמר כטיוטה');
    eq(drafts[0].draft.local.content, 'בסיס + מה שהוקלד', 'מה שבמסך');
    eq(drafts[0].draft.base.content, 'בסיס', 'והבסיס שהוא נשען עליו');
    eq(drafts[0].draft.base.updated_at, 'T0', 'עם האסימון');
    eq(n.entry.closeDraft, true, 'מסומנת כטיוטת סגירה');

    // מטען שמחכה מאחורי שמירה שבאוויר — גם אם היא keepalive, הוא לא יוצא אם העמוד נסגר.
    mgr._removeHeldDraft(n.entry);
    mgr._inFlight.set(DRAFT_ID, { data: {}, promise: new Promise(() => {}), flight: { keepalive: true } });
    mgr._pending.set(DRAFT_ID, { content: n.ta.value });
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 1, 'מטען מאחורי שמירה שבאוויר — טיוטה');

    // שמירה שנדחתה (400) או נכשלה סופית: אין מטען בתור ואין שמירה באוויר, והטקסט רק במסך.
    mgr._removeHeldDraft(n.entry);
    mgr._pending.delete(DRAFT_ID);
    mgr._inFlight.delete(DRAFT_ID);
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 1, 'טקסט ששמירתו נדחתה — טיוטה');

    // ופתק שאין בו טקסט שלא אושר — אין מה לשמור.
    mgr._removeHeldDraft(n.entry);
    n.ta.value = 'בסיס';
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 0, 'פתק נקי — אין טיוטה');
  } finally { cleanupMgr(mgr); }
});

check('סגירת לשונית: מטען בתור נשמר כטיוטה גם כשמה שבמסך שווה לבסיס, והטיוטה זוכרת את השמירות שבאוויר', () => {
  // המשתמש שינה, השמירה יצאה, והוא החזיר את הטקסט למה שהיה — מה שבמסך שווה לבסיס, אבל השמירה שבאוויר עוד עשויה
  // לנחות, ואז השרת יחזיק אותה. בלי הטיוטה, ובלי שהיא זוכרת שהשמירה ההיא שלנו, הכוונה של המשתמש אובדת בסגירה.
  const { mgr, storage } = keepaliveSandbox('ka7-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.ta.value = 'בסיס';
    n.entry.unconfirmed = [{ content: 'בסיס + שינוי' }];
    mgr._inFlight.set(DRAFT_ID, { data: { content: 'בסיס + שינוי' }, promise: new Promise(() => {}), flight: { keepalive: true } });
    mgr._pending.set(DRAFT_ID, { content: 'בסיס' });
    mgr._persistDraftsThatWontSurviveClose();
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'מטען בתור — טיוטה, גם כשהטקסט שווה לבסיס');
    eq(drafts[0].draft.local.content, 'בסיס', 'מה שבמסך');
    eq(JSON.stringify(drafts[0].draft.unconfirmed), JSON.stringify([{ content: 'בסיס + שינוי' }]),
      'והשמירה שבאוויר — כדי שהשחזור יזהה אותה כשלנו אם היא נחתה');
  } finally { cleanupMgr(mgr); }
});


check('סגירת לשונית: טיוטת הסגירה מתעדכנת כשהשמירה מאושרת, ויוצאת כשהטקסט כולו נשמר', () => {
  // טיוטה שנשארת אחרי שהטקסט נשמר הייתה מוצגת בטעינה הבאה מול גרסה חדשה יותר — למשל של סוכן — ומחזירה טקסט ישן.
  const { mgr, storage } = keepaliveSandbox('ka6-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.ta.value = 'בסיס + אחת + שתיים';
    mgr._inFlight.set(DRAFT_ID, { data: {}, promise: new Promise(() => {}), flight: { keepalive: false } });
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 1, 'נכתבה');

    mgr._inFlight.delete(DRAFT_ID);
    mgr._onSaveConfirmed(DRAFT_ID, { content: 'בסיס + אחת' }, 'T1', null);
    let drafts = draftsOf(storage);
    eq(drafts.length, 1, 'נשאר טקסט שלא אושר — הטיוטה נשארת');
    eq(drafts[0].draft.base.content, 'בסיס + אחת', 'על הבסיס החדש');
    eq(drafts[0].draft.base.updated_at, 'T1', 'ועם האסימון החדש');
    eq(drafts[0].draft.local.content, 'בסיס + אחת + שתיים', 'עם הטקסט שבמסך');

    mgr._onSaveConfirmed(DRAFT_ID, { content: 'בסיס + אחת + שתיים' }, 'T2', null);
    eq(draftsOf(storage).length, 0, 'הטקסט כולו נשמר — הטיוטה יצאה');
    eq(n.entry.closeDraft, false, 'והסימון איתה');

    // ושמירה מאושרת של פתק בלי טיוטת סגירה אינה כותבת טיוטה.
    n.ta.value = 'עוד';
    mgr._onSaveConfirmed(DRAFT_ID, { position: { x: 1, y: 1 } }, 'T3', null);
    eq(draftsOf(storage).length, 0, 'אין טיוטה בלי שנכתבה בסגירה');
  } finally { cleanupMgr(mgr); }
});

/**
 * הסתרה ראשונה שכותבת טיוטת סגירה: שמירה של ``first`` באוויר ומטען של ``queued`` מאחוריה. ואז השמירה נכשלת (רשת),
 * כך ששום אישור לא מעדכן את הטיוטה בזמן שהלשונית חוזרת. מחזיר את הטיוטה שנכתבה.
 */
async function closeDraftBehindAFailedSave(mgr, calls, storage, n, first, queued) {
  n.ta.value = first;
  const sending = mgr._sendUpdate(DRAFT_ID, { content: first }, 0);
  n.ta.value = queued;
  mgr._pending.set(DRAFT_ID, { content: queued });
  mgr._flushPendingKeepalive();
  mgr._persistDraftsThatWontSurviveClose();
  const drafts = draftsOf(storage);
  eq(drafts.length, 1, 'הסתרה ראשונה: מטען מאחורי שמירה שבאוויר — טיוטה');
  calls[0].fail();
  await sending;
  return drafts[0].draft;
}

check('סגירת לשונית: טיוטת סגירה מהסתרה קודמת נכתבת מחדש כשהטקסט יוצא ב-keepalive — אחרת הטעינה הבאה מחזירה טקסט ישן', async () => {
  // השמירה הראשונה נכשלה, המשתמש המשיך להקליד, ובהסתרה השנייה הטקסט יצא ב-keepalive. בלי כתיבה מחדש נשארת הטיוטה
  // של ההסתרה הראשונה — טקסט ישן, בלי השמירה שיצאה. אם היא נחתה, הטעינה הבאה מציגה את הישן עם "יש עדכון חדש" על
  // הטקסט של המשתמש עצמו, ו"התעלם" שומר את הישן מעליו.
  const { mgr, calls, storage } = keepaliveSandbox('ka8-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    await closeDraftBehindAFailedSave(mgr, calls, storage, n, 'בסיס A', 'בסיס AB');
    n.ta.value = 'בסיס ABC';
    mgr._pending.set(DRAFT_ID, { content: 'בסיס ABC' });
    mgr._flushPendingKeepalive();
    eq(calls[calls.length - 1].opts.keepalive, true, 'בקרת שפיות: ההסתרה השנייה שלחה את הטקסט ב-keepalive');
    mgr._persistDraftsThatWontSurviveClose();
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'טיוטה אחת');
    eq(drafts[0].draft.local.content, 'בסיס ABC', 'הטיוטה נכתבה מחדש עם מה שבמסך');
    eq(drafts[0].draft.unconfirmed.some((s) => s.content === 'בסיס ABC'), true, 'והיא מכירה את השמירה שיצאה');

    // הטעינה הבאה, אחרי שהשמירה נחתה בשרת: הפיוס מזהה אותה כשלנו — הטקסט החדש במסך, ובלי התראה.
    const next = keepaliveSandbox('ka8-file', { storage });
    const n2 = liveNoteOn(next.mgr, DRAFT_ID, 'בסיס ABC', 'T1');
    const notices = [];
    next.mgr._showRemoteNotice = (el, server) => { notices.push(server && server.content); };
    try {
      next.mgr._restoreHeldDraft(n2.entry, { id: DRAFT_ID, content: 'בסיס ABC', title: '', updated_at: 'T1' });
      eq(n2.ta.value, 'בסיס ABC', 'הטקסט החדש במסך');
      eq(JSON.stringify(notices), '[]', 'בלי "יש עדכון חדש" על הטקסט של המשתמש');
    } finally { cleanupMgr(next.mgr); }
  } finally { cleanupMgr(mgr); }
});

check('סגירת לשונית: טיוטת סגירה נכתבת מחדש כשהטקסט יוצא ב-keepalive גם ברשת תקינה — אחרי אישור, והקלדה מהירה שלפני ההסתרה', async () => {
  // בלי שום כשל: האישור כתב את הטיוטה מחדש (נשאר טקסט שלא אושר), המשתמש הקליד עוד והסתיר את הלשונית לפני שהשמירה
  // הבאה יצאה. בהסתרה הטקסט יוצא ב-keepalive, והפתק אינו מסומן כשמירה שנכשלה — רק הסימון של טיוטת הסגירה מכריע.
  const { mgr, calls, storage } = keepaliveSandbox('ka13-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.ta.value = 'בסיס A';
    const first = mgr._sendUpdate(DRAFT_ID, { content: 'בסיס A' }, 0);
    n.ta.value = 'בסיס AB';
    mgr._pending.set(DRAFT_ID, { content: 'בסיס AB' });
    mgr._flushPendingKeepalive();
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 1, 'הסתרה ראשונה — טיוטה');
    calls[0].release(200, { ok: true, updated_at: 'T1' });
    await first;
    eq(draftsOf(storage)[0].draft.base.updated_at, 'T1', 'בקרת שפיות: האישור כתב את הטיוטה מחדש על הבסיס החדש');
    n.ta.value = 'בסיס ABC';
    mgr._pending.set(DRAFT_ID, { content: 'בסיס ABC' });
    mgr._flushPendingKeepalive();
    eq(calls[calls.length - 1].opts.keepalive, true, 'בקרת שפיות: ההסתרה השנייה שלחה את הטקסט ב-keepalive');
    eq(n.el.classList.contains('has-save-error'), false, 'בקרת שפיות: הפתק אינו מסומן כשמירה שנכשלה');
    mgr._persistDraftsThatWontSurviveClose();
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'טיוטה אחת');
    eq(drafts[0].draft.local.content, 'בסיס ABC', 'הטיוטה נכתבה מחדש עם מה שבמסך');
    eq(drafts[0].draft.unconfirmed.some((s) => s.content === 'בסיס ABC'), true, 'והיא מכירה את השמירה שיצאה');
  } finally { cleanupMgr(mgr); }
});

/**
 * **הטעינה הבאה, באותו דפדפן:** מנהל חדש על אותו אחסון, והשרת מחזיק ``serverContent`` באסימון ``token``. הטיוטה נבדקת
 * כמו ב-``_renderNote`` אחרי קריאה טרייה. מחזיר מה שהמשתמש רואה ומה שיוצא לשרת: ``screen`` — מה שבתיבה; ``offered`` — מה
 * ש"שמור טיוטה" ישלח (``null`` כשאין רצועה); ``conflict`` — האם הרצועה אומרת שהפתק השתנה ממקום אחר; ``queued`` — הגוף
 * שנכנס לתור השמירה (``null`` כשלא נכנס), ו-``sent`` — כמה בקשות שמירה יצאו. **טיוטה שנמצאה אינה נכנסת לתיבה ואינה נשלחת
 * לבד** (דצמבר 2026).
 */
function restoreOnNextLoad(name, storage, serverContent, token) {
  const next = keepaliveSandbox(name, { storage });
  const n2 = liveNoteOn(next.mgr, DRAFT_ID, serverContent, token);
  const notices = [];
  next.mgr._showRemoteNotice = (el, server) => { notices.push(server && server.content); };
  try {
    next.mgr._restoreHeldDraft(n2.entry, { id: DRAFT_ID, content: serverContent, title: '', updated_at: token });
    const held = n2.entry.heldDraft || null;
    const queued = next.mgr._pending.get(DRAFT_ID);
    return { screen: n2.ta.value, notices, queued: queued ? queued.content : null, sent: next.calls.length,
             offered: held ? JSON.parse(JSON.stringify(held.fields)) : null, conflict: !!(held && held.conflict) };
  } finally { cleanupMgr(next.mgr); }
}

/**
 * מה שהטעינה הבאה עושה עם טיוטה שיש בה מה לשמור: התיבה מציגה את מה שהשרת מחזיק, הרצועה מציעה לשמור את ``offered``,
 * ושום דבר אינו נכנס לתור ואינו נשלח בלי החלטה.
 */
function expectOffer(next, serverContent, offered, what) {
  eq(next.screen, serverContent, `${what}: התיבה מציגה את מה שהשרת מחזיק`);
  eq(JSON.stringify(next.offered), JSON.stringify(offered), `${what}: הרצועה מציעה לשמור את הטיוטה`);
  eq(next.queued, null, `${what}: שום דבר לא נכנס לתור לבד`);
  eq(next.sent, 0, `${what}: ושום בקשה לא יצאה`);
  eq(JSON.stringify(next.notices), '[]', `${what}: בלי "יש עדכון חדש"`);
}

check('סגירת לשונית: טקסט שחזר לבסיס אחרי שמירה שנכשלה נשמר כטיוטה — השמירה שנכשלה אולי נחתה בשרת', async () => {
  // השמירה של "בסיס A" נכשלה ברשת — אולי אחרי שהשרת כבר כתב. המשתמש מחק את מה שהוסיף, והמחיקה יוצאת בהסתרה
  // ב-keepalive. אם היא תיכשל אחרי שהעמוד נסגר, והשמירה הקודמת נחתה, השרת מחזיק את "בסיס A" — ובלי טיוטה המחיקה אבדה.
  const { mgr, calls, storage } = keepaliveSandbox('ka15-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.ta.value = 'בסיס A';
    const sending = mgr._sendUpdate(DRAFT_ID, { content: 'בסיס A' }, 0);
    calls[0].fail();
    await sending;
    n.ta.value = 'בסיס';
    mgr._pending.set(DRAFT_ID, { content: 'בסיס' });
    mgr._flushPendingKeepalive();
    eq(calls[calls.length - 1].opts.keepalive, true, 'בקרת שפיות: המחיקה יצאה בהסתרה ב-keepalive');
    mgr._persistDraftsThatWontSurviveClose();
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'טיוטה, גם כשמה שבמסך שווה לבסיס');
    eq(drafts[0].draft.local.content, 'בסיס', 'עם מה שבמסך');
    eq(drafts[0].draft.unconfirmed.some((s) => s.content === 'בסיס A'), true, 'והיא מכירה את השמירה שאולי נחתה');
    const next = restoreOnNextLoad('ka15-file', storage, 'בסיס A', 'T1');
    expectOffer(next, 'בסיס A', { content: 'בסיס' }, 'הטעינה הבאה, כשהשמירה שנכשלה נחתה');
    eq(next.conflict, false, 'השמירה שנחתה מזוהה כשלנו — הרצועה אינה אומרת שהפתק השתנה ממקום אחר');
  } finally { cleanupMgr(mgr); }
});

check('סגירת לשונית: טיוטת סגירה ישנה נכתבת מחדש כשמה שבמסך חזר לבסיס — אחרת היא מחזירה טקסט שהמשתמש מחק', async () => {
  const { mgr, calls, storage } = keepaliveSandbox('ka9-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    await closeDraftBehindAFailedSave(mgr, calls, storage, n, 'בסיס A', 'בסיס AB');
    // המשתמש מחק את מה שהוסיף, והמחיקה יצאה בהסתרה השנייה, ב-keepalive. השמירה של "בסיס A" נכשלה ברשת, ולכן אולי
    // נחתה — הטיוטה נכתבת מחדש עם מה שבמסך, ולא נמחקת ולא נשארת עם הטקסט שנמחק.
    n.ta.value = 'בסיס';
    mgr._pending.set(DRAFT_ID, { content: 'בסיס' });
    mgr._flushPendingKeepalive();
    mgr._persistDraftsThatWontSurviveClose();
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'טיוטה אחת');
    eq(drafts[0].draft.local.content, 'בסיס', 'עם מה שבמסך, ולא עם הטקסט שנמחק');
    const next = restoreOnNextLoad('ka9-file', storage, 'בסיס', 'T1');
    eq(next.screen, 'בסיס', 'הטעינה הבאה, כשהמחיקה נחתה: הטקסט שנמחק לא חוזר');
    eq(next.queued, null, 'ושום דבר לא נשלח מעל המחיקה');
  } finally { cleanupMgr(mgr); }
});

check('סגירת לשונית: טיוטת סגירה ישנה יוצאת כשבמסך אין מה לשמור ואף שמירה שלא אושרה אינה שונה ממנו', async () => {
  const { mgr, calls, storage } = keepaliveSandbox('ka16-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.ta.value = 'בסיס A';
    mgr._inFlight.set(DRAFT_ID, { data: { content: 'בסיס A' }, promise: new Promise(() => {}), flight: { keepalive: false } });
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 1, 'הסתרה ראשונה — טיוטה');
    // השמירה נדחתה (בלי לזכור אותה — השרת לא כתב), והמשתמש מחק את מה שהוסיף. המחיקה יוצאת בהסתרה השנייה.
    mgr._inFlight.delete(DRAFT_ID);
    n.ta.value = 'בסיס';
    mgr._pending.set(DRAFT_ID, { content: 'בסיס' });
    mgr._flushPendingKeepalive();
    eq(calls[calls.length - 1].opts.keepalive, true, 'בקרת שפיות: המחיקה יצאה ב-keepalive');
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 0, 'אין מה לשמור, ושום שמירה שלא אושרה אינה שונה ממה שבמסך — הטיוטה יצאה');
    eq(n.entry.closeDraft, false, 'והסימון איתה');
  } finally { cleanupMgr(mgr); }
});

check('סגירת לשונית: טיוטת סגירה שאי אפשר לכתוב מחדש אחרי אישור יוצאת — כשהיא לא מכירה את השמירה שאושרה', () => {
  // אחסון מלא: הכתיבה מחדש ב-``_onSaveConfirmed`` נכשלת. הטיוטה שנשארת לא מכירה את השמירה שאושרה, ולכן הייתה
  // מציגה בטעינה הבאה טקסט ישן מולה — "יש עדכון חדש" על הטקסט של המשתמש עצמו.
  let refuse = false;
  const { mgr, storage } = keepaliveSandbox('ka10-file', { refuseWrites: () => refuse });
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.ta.value = 'בסיס A';
    mgr._inFlight.set(DRAFT_ID, { data: { content: 'בסיס A' }, promise: new Promise(() => {}), flight: { keepalive: false } });
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 1, 'נכתבה בהסתרה');
    n.ta.value = 'בסיס ABC';
    refuse = true;
    mgr._inFlight.delete(DRAFT_ID);
    // שמירה מאוחרת יותר, שהטיוטה לא ראתה.
    mgr._onSaveConfirmed(DRAFT_ID, { content: 'בסיס AB' }, 'T1', null);
    eq(draftsOf(storage).length, 0, 'הכתיבה מחדש נכשלה, והטיוטה לא מכירה את השמירה — היא יצאה');
    eq(n.entry.closeDraft, false, 'והסימון איתה');
  } finally { cleanupMgr(mgr); }
});

check('סגירת לשונית: טיוטת סגירה שאי אפשר לכתוב מחדש אחרי אישור נשארת — כשהיא מכירה את השמירה שאושרה', async () => {
  // הטיוטה נכתבה בזמן שהשמירה של "בסיס A" הייתה באוויר, עם "בסיס AB" שבמסך. השמירה אושרה והכתיבה מחדש נכשלה.
  // הטיוטה מכירה את השמירה, ולכן השחזור שלה יזהה אותה כשלנו — והיא העותק היחיד של "בסיס AB" מחוץ לזיכרון.
  let refuse = false;
  const { mgr, calls, storage } = keepaliveSandbox('ka17-file', { refuseWrites: () => refuse });
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.ta.value = 'בסיס A';
    const sending = mgr._sendUpdate(DRAFT_ID, { content: 'בסיס A' }, 0);
    n.ta.value = 'בסיס AB';
    mgr._pending.set(DRAFT_ID, { content: 'בסיס AB' });
    mgr._flushPendingKeepalive();
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 1, 'הסתרה — טיוטה');
    refuse = true;
    calls[0].release(200, { ok: true, updated_at: 'T1' });
    await sending;
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'הטיוטה נשארה');
    eq(drafts[0].draft.local.content, 'בסיס AB', 'עם הטקסט שעוד לא בשרת');
    const next = restoreOnNextLoad('ka17-file', storage, 'בסיס A', 'T1');
    expectOffer(next, 'בסיס A', { content: 'בסיס AB' }, 'הטעינה הבאה');
    eq(next.conflict, false, 'השמירה שאושרה מזוהה כשלנו — הרצועה אינה אומרת שהפתק השתנה ממקום אחר');
  } finally { cleanupMgr(mgr); }
});

check('סגירת לשונית: טיוטה עם טקסט שלא נשמר נשארת, כשאושרה רק שמירה של השם והכתיבה מחדש נכשלה', async () => {
  // אחסון מלא. בטיוטה גוף שעוד לא בשרת, והשם בה הוא השם של הבסיס. המשתמש שינה רק את השם, והשמירה שלו אושרה. הטיוטה
  // לא מכירה את השם החדש — אבל היא גם לא שינתה את השם, ולכן בטעינה הבאה השם הולך אחרי השרת, והרצועה מציעה את הגוף
  // בלבד. עד נובמבר 2026 היא נמחקה, ועם האחסון המלא הגוף שבה אבד בסגירה.
  let refuse = false;
  const { mgr, storage } = keepaliveSandbox('ka35-file', { refuseWrites: () => refuse });
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.ta.value = 'בסיס + גוף שלא נשמר';
    mgr._inFlight.set(DRAFT_ID, { data: { content: n.ta.value }, promise: new Promise(() => {}), flight: { keepalive: false } });
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 1, 'בקרת שפיות: נכתבה טיוטה עם הגוף');
    mgr._inFlight.delete(DRAFT_ID);
    refuse = true;
    n.titleInput.value = 'שם חדש';
    mgr._onSaveConfirmed(DRAFT_ID, { title: 'שם חדש' }, 'T1', null);
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'הטיוטה נשארה — היא העותק היחיד של הגוף מחוץ לזיכרון');
    eq(drafts[0].draft.local.content, 'בסיס + גוף שלא נשמר', 'עם הגוף');
  } finally { cleanupMgr(mgr); }
  const next = keepaliveSandbox('ka35-file', { storage });
  const n2 = liveNoteOn(next.mgr, DRAFT_ID, 'בסיס', 'T1');
  const notices = [];
  next.mgr._showRemoteNotice = (el, server) => { notices.push(server && server.content); };
  try {
    next.mgr._restoreHeldDraft(n2.entry, { id: DRAFT_ID, content: 'בסיס', title: 'שם חדש', updated_at: 'T1' });
    const held = n2.entry.heldDraft;
    eq(n2.ta.value, 'בסיס', 'הטעינה הבאה: התיבה מציגה את מה שהשרת מחזיק');
    eq(n2.titleInput.value, 'שם חדש', 'והשם מהשרת');
    eq(JSON.stringify(held && held.fields), JSON.stringify({ content: 'בסיס + גוף שלא נשמר' }),
       'הרצועה מציעה את הגוף בלבד — את השם הטיוטה לא שינתה');
    eq(held.conflict, false, 'והיא אינה אומרת שהפתק השתנה ממקום אחר');
    eq(next.mgr._pending.has(DRAFT_ID), false, 'שום דבר לא נכנס לתור לבד');
    eq(next.calls.length, 0, 'ושום בקשה לא יצאה');
    eq(JSON.stringify(notices), '[]', 'בלי "יש עדכון חדש"');
  } finally { cleanupMgr(next.mgr); }
});

check('סגירת לשונית: טיוטה עם שם שלא נשמר נשארת, כשאושרה רק שמירה של הגוף והכתיבה מחדש נכשלה', async () => {
  // המקרה ההפוך: בטיוטה שם שעוד לא בשרת, והגוף בה הוא הגוף של הבסיס. המשתמש שינה רק את הגוף, והשמירה שלו אושרה.
  let refuse = false;
  const { mgr, storage } = keepaliveSandbox('ka36-file', { refuseWrites: () => refuse });
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.titleInput.value = 'שם שלא נשמר';
    mgr._inFlight.set(DRAFT_ID, { data: { title: 'שם שלא נשמר' }, promise: new Promise(() => {}), flight: { keepalive: false } });
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 1, 'בקרת שפיות: נכתבה טיוטה עם השם');
    mgr._inFlight.delete(DRAFT_ID);
    refuse = true;
    n.ta.value = 'בסיס + גוף חדש';
    mgr._onSaveConfirmed(DRAFT_ID, { content: 'בסיס + גוף חדש' }, 'T1', null);
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'הטיוטה נשארה — היא העותק היחיד של השם מחוץ לזיכרון');
    eq(drafts[0].draft.local.title, 'שם שלא נשמר', 'עם השם');
  } finally { cleanupMgr(mgr); }
});

/** טיוטה שכתבה לשונית קודמת: הבסיס הוא מה שהשרת החזיק אז, ו-``local`` הוא מה שהיה במסך. */
function seedDraft(storage, local, unconfirmed) {
  const ts = Date.now();
  storage.set(EARLIER_TAB_KEY, JSON.stringify({
    v: 1, ts, at: ts, base: { content: 'בסיס', title: '', updated_at: 'T0' }, local: { content: local, title: '' }, unconfirmed,
  }));
}

check('טיוטה שמחכה להחלטה: הסתרה אינה שולחת אותה ואינה כותבת מעליה, ו"שמור טיוטה" שולח בדיוק אותה', async () => {
  // הכרעת המשתמש, דצמבר 2026: טיוטה שנמצאה באחסון אינה נשמרת לבד. עד אז, כשהשרת לא השתנה מאז הטיוטה, הטקסט שלה הוצב
  // בתיבה ונשלח לשמירה בלי לשאול — ובהסתרה הוא יצא ב-keepalive. כך טקסט זר שהגיע לתיבות נשמר לפתקים.
  const { mgr, calls, storage, server, n, held } = showSeededDraft('ka14-file', 'בסיס + טיוטה');
  const seeded = storage.get(EARLIER_TAB_KEY);
  try {
    eq(n.ta.value, 'בסיס', 'התיבה מציגה את מה שהשרת מחזיק — הטיוטה אינה נכנסת אליה');
    eq(n.ta.readOnly, true, 'והיא נעולה');
    eq(JSON.stringify(held.fields), JSON.stringify({ content: 'בסיס + טיוטה' }), 'הרצועה מציעה את הטיוטה');
    eq(mgr._pending.has(DRAFT_ID), false, 'שום דבר לא נכנס לתור');
    hideTab(mgr);
    eq(calls.length, 0, 'ההסתרה לא שלחה כלום');
    eq(storage.get(EARLIER_TAB_KEY), seeded, 'ולא כתבה מעל הטיוטה שמחכה');
    eq(draftsOf(storage).length, 1, 'ולא כתבה טיוטה נוספת');
    // טקסט זר מגיע לתיבה בלי input — מה שנשלח הוא עדיין הטיוטה שהוצגה.
    n.ta.value = 'טקסט זר';
    eq(clickDraftButton(n, 'save'), true, 'בקרה: "שמור טיוטה" פעיל');
    eq(calls.length, 1, 'בקשה אחת');
    eq(calls[0].url, `/api/sticky-notes/note/${DRAFT_ID}`, 'לפתק שהטיוטה שלו');
    eq(calls[0].opts.method, 'PUT', 'בקרה: שמירה של פתק בודד');
    eq(sentContent(calls[0]), 'בסיס + טיוטה', 'עם הטיוטה שהוצגה, ולא עם מה שבתיבה');
    eq(JSON.parse(calls[0].opts.body).prev_updated_at, 'T0', 'ועם האסימון של הגרסה שמוצגת');
    eq(storage.get(EARLIER_TAB_KEY), seeded, 'בזמן שהשמירה באוויר הטיוטה עדיין באחסון');
    eq(clickDraftButton(n, 'save') || clickDraftButton(n, 'discard'), false, 'ושני הכפתורים מושבתים עד שהיא נגמרת');
    server.note = SRV(DRAFT_ID, 'בסיס + טיוטה', 'T1');
    calls[0].release(200, { ok: true, updated_at: 'T1' });
    await draftSaveSettled(held);
    eq(server.reads, 1, 'אחרי השמירה הפתק נקרא מהשרת');
    eq(draftsOf(storage).length, 0, 'הקריאה מראה שהשרת מחזיק את הטיוטה — היא יצאה');
    eq(n.entry.heldDraft, null, 'והפתק השתחרר');
    eq(n.ta.value, 'בסיס + טיוטה', 'התיבה מציגה את מה שהשרת מחזיק עכשיו');
    eq(n.ta.readOnly, false, 'ונפתחה לעריכה');
    eq(n.entry.base.updated_at, 'T1', 'עם האסימון החדש');
    eq(calls.length, 1, 'ושום בקשה נוספת לא יצאה');
  } finally { cleanupMgr(mgr); }
});

check('סגירת לשונית: שמירות שטיוטה ששוחזרה זכרה, ונשארו אחרי בחירה בהתראה, אינן כותבות טיוטה מיותרת', () => {
  // המצב אחרי "עדכן" בהתראה של טיוטה ששוחזרה: במסך הגרסה שבשרת, אין טיוטה, ו-``entry.unconfirmed`` עוד מחזיק את
  // מה שהשחזור רשם. בלי תנאי של שמירה שנכשלה, כל סגירה כתבה טיוטה מיותרת — והיא הסתירה בטעינה הבאה טיוטה של לשונית
  // אחרת (נמדד בדפדפן, ``test_drafts_written_in_the_same_millisecond_are_ordered_reliably``).
  const { mgr, storage } = keepaliveSandbox('ka19-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס + מהסוכן', 'T1');
  try {
    n.entry.unconfirmed = [{ content: 'בסיס + שלי' }];
    mgr._flushPendingKeepalive();
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 0, 'אין מה לשמור, ושום שמירה לא נכשלה — אין טיוטה');
  } finally { cleanupMgr(mgr); }
});

check('שחזור טיוטה: טיוטה שהשרת כבר מחזיק את הטקסט שלה יוצאת, ושמירות ישנות שבה אינן מחזירות אותה בהסתרה', () => {
  // הטקסט של הטיוטה כבר בשרת (שמירה שנחתה אחרי שהעמוד נסגר). השמירות הישנות שהטיוטה זכרה כבר אינן מצב אפשרי של
  // השרת — הוא נצפה עכשיו מחזיק את מה שבמסך. בלעדי הניקוי, כל הסתרה הייתה כותבת טיוטה חדשה בגללן.
  const storage = new Map();
  seedDraft(storage, 'בסיס + שלי', [{ content: 'בסיס + שלי, גרסה ישנה' }]);
  const { mgr } = keepaliveSandbox('ka18-file', { storage });
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס + שלי', 'T1');
  try {
    mgr._restoreHeldDraft(n.entry, { id: DRAFT_ID, content: 'בסיס + שלי', title: '', updated_at: 'T1' });
    eq(n.ta.value, 'בסיס + שלי', 'בקרת שפיות: הטקסט במסך');
    eq(draftsOf(storage).length, 0, 'אין מה לשמור — הטיוטה יצאה');
    // שמירה אחרת של הפתק נדחתה אחר כך (למשל הזזה) — הפתק מסומן כשמירה שנכשלה, ומה שבמסך עדיין זהה לשרת.
    mgr._markSaveFailed(DRAFT_ID);
    mgr._flushPendingKeepalive();
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 0, 'וגם ההסתרה לא כותבת אותה מחדש בגלל השמירה הישנה שהטיוטה זכרה');
  } finally { cleanupMgr(mgr); }
});

/**
 * שמירה של "בסיס B" נכשלה ברשת — אולי השרת כבר כתב, ואולי עוד יכתוב. המשתמש מחזיר את הטקסט, והשמירה של "בסיס"
 * מאושרת עם ``token``. מחזיר את מה שהבדיקה צריכה כדי שהשמירה הישנה "תנחת" עכשיו.
 */
async function revertConfirmedAfterAFailedSave(name, token, path = 'PUT') {
  const box = keepaliveSandbox(name);
  const n = liveNoteOn(box.mgr, DRAFT_ID, 'בסיס', 'T0');
  const notices = [];
  box.mgr._showRemoteNotice = (el, server) => { notices.push(server && server.content); };
  n.ta.value = 'בסיס B';
  const first = box.mgr._sendUpdate(DRAFT_ID, { content: 'בסיס B' }, 0);
  box.calls[0].fail();
  await first;
  box.mgr._saveDebounced.cancel();
  n.ta.value = 'בסיס';
  if (path === 'PUT') {
    // השמירה הבאה יוצאת כמו ב-``_flushFor``: המטען יוצא מהתור לפני השליחה (הכשל החזיר אליו את "בסיס B").
    box.mgr._pending.delete(DRAFT_ID);
    const second = box.mgr._sendUpdate(DRAFT_ID, { content: 'בסיס' }, 0);
    box.calls[1].release(200, { ok: true, updated_at: token });
    await second;
  } else {
    // המסלול המרוכז — מה שבתור יוצא ב-``POST /batch``, והתשובה מאשרת אותו.
    box.mgr._pending.set(DRAFT_ID, { content: 'בסיס' });
    const second = box.mgr._performSaveBatch();
    eq(box.calls[1].opts.method, 'POST', 'בקרת שפיות: המסלול המרוכז');
    box.calls[1].release(200, { ok: true, results: [{ id: DRAFT_ID, ok: true, updated_at: token }] });
    await second;
  }
  return { ...box, n, notices };
}

check('שמירה מרוכזת שאושרה בלי שהאסימון זז אינה מוחקת שמירה קודמת שעוד עשויה לנחות', async () => {
  const { mgr, n, notices } = await revertConfirmedAfterAFailedSave('ka31-file', 'T0', 'POST');
  try {
    mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס B', title: '', updated_at: 'T1' }, 'poll');
    eq(n.ta.value, 'בסיס', '"בסיס B" נחתה — מה שהמשתמש החזיר נשאר במסך');
    eq(JSON.stringify(notices), '[]', 'בלי "יש עדכון חדש"');
  } finally { cleanupMgr(mgr); }
});

check('שמירה שאושרה בלי שהאסימון זז אינה מוחקת שמירה קודמת שעוד עשויה לנחות', async () => {
  // השרת לא כתב כלום ("בסיס" כבר שם), ולכן האסימון לא זז, ו"בסיס B" — שנשלחה עם אותו אסימון — עוד יכולה לנחות.
  // עד התיקון כל אישור מחק מהזיכרון את מה שנשלח לפניו, ו"בסיס B" שנחתה נראתה כעדכון ממקום אחר: היא הוחלה על המסך
  // בלי שאלה, ומה שהמשתמש החזיר אבד.
  const { mgr, calls, n, notices } = await revertConfirmedAfterAFailedSave('ka29-file', 'T0');
  try {
    mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס B', title: '', updated_at: 'T1' }, 'poll');
    eq(n.ta.value, 'בסיס', '"בסיס B" נחתה — מה שהמשתמש החזיר נשאר במסך');
    eq(JSON.stringify(notices), '[]', 'בלי "יש עדכון חדש" על שמירה של המשתמש עצמו');
    // מה שבמסך נכנס לתור מעל "בסיס B" (``_sendScreenOverOwnSave``), ובהסתרה הוא יוצא — עם האסימון של מה שנחת.
    mgr._flushPendingKeepalive();
    const sent = calls[calls.length - 1];
    eq(sent.opts.keepalive, true, 'ובהסתרה הוא יוצא ב-keepalive');
    const body = JSON.parse(sent.opts.body);
    const content = typeof body.content_b64 === 'string' ? Buffer.from(body.content_b64, 'base64').toString('utf8') : body.content;
    eq(content, 'בסיס', 'עם מה שהמשתמש החזיר');
    eq(body.prev_updated_at, 'T1', 'מעל "בסיס B", עם האסימון שלה');
  } finally { cleanupMgr(mgr); }
});

check('שמירה ישנה שלנו שנחתה מזוהה בעמוד שנשאר פתוח — ומה שבמסך נשלח מעליה מיד', async () => {
  // "בסיס B" נכשלה ברשת, המשתמש החזיר את הטקסט, וההחזרה אושרה בלי שהאסימון זז. אחר כך "בסיס B" נחתה: הפיוס מזהה
  // אותה כשלנו, והבסיס מתיישר אליה — אבל בשרת עכשיו "בסיס B", ובמסך מה שהמשתמש החזיר. עד התיקון שום דבר לא שלח
  // אותו, עד העריכה הבאה או הטעינה הבאה, ובינתיים מכשירים אחרים ראו את "בסיס B" (``_sendScreenOverOwnSave``).
  const { mgr, n, notices } = await revertConfirmedAfterAFailedSave('ka44-file', 'T0');
  try {
    eq(mgr._pending.has(DRAFT_ID), false, 'בקרה: אין מה לשלוח');
    mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס B', title: '', updated_at: 'T1' }, 'poll');
    eq(n.ta.value, 'בסיס', 'מה שהמשתמש החזיר נשאר במסך');
    eq(JSON.stringify(notices), '[]', 'בלי "יש עדכון חדש"');
    eq(mgr._pending.get(DRAFT_ID) && mgr._pending.get(DRAFT_ID).content, 'בסיס', 'ונכנס לתור, לשמירה מעל "בסיס B"');
  } finally { cleanupMgr(mgr); }
});

check('פיוס שלא זיהה שמירה שלנו אינו שולח את מה שבמסך — גם כשיש בו שינוי (בקרה)', async () => {
  // למשל שמירה שנדחתה סופית (400): המטען יצא מהתור, והטקסט נשאר רק במסך. שליחה שלו כאן הייתה נדחית שוב, בלולאה.
  const { mgr } = keepaliveSandbox('ka45-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.ta.value = 'בסיס + שנדחה';
    eq(mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס', title: '', updated_at: 'T0' }, 'poll'), 'same', 'בקרה');
    eq(mgr._pending.has(DRAFT_ID), false, 'שום דבר לא נכנס לתור');
  } finally { cleanupMgr(mgr); }
});

check('שמירה שלנו שהאסימון שלה כבר לא יכול לנחות אינה מסבירה גוף זהה בשרת — הוא שינוי ממקום אחר', async () => {
  // "בסיס B" יצאה עם T0 ונכשלה ברשת; אחר כך עדכון ממקום אחר הוחל (T1), והבסיס זז. מכאן "בסיס B" תידחה ב-409 אם
  // תגיע, ולכן "בסיס B" שמופיעה בשרת אחר כך היא כתיבה של מישהו אחר. עד התיקון ההשוואה הייתה לפי הטקסט בלבד: הבסיס
  // התיישר אליה בשקט, והמסך נשאר עם הגרסה הקודמת — בלי התראה, ועם שמירה שהייתה דורסת אותה.
  const { mgr, calls } = keepaliveSandbox('ka46-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.ta.value = 'בסיס B';
    const first = mgr._sendUpdate(DRAFT_ID, { content: 'בסיס B' }, 0);
    calls[0].fail();
    await first;
    mgr._saveDebounced.cancel();
    mgr._pending.delete(DRAFT_ID);
    n.ta.value = 'בסיס';
    eq(mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס R', title: '', updated_at: 'T1' }, 'poll'), 'applied',
       'בקרה: עדכון ממקום אחר הוחל');
    eq(n.entry.unconfirmed.some((s) => s.content === 'בסיס B' && s.sentToken === 'T0'), true, 'בקרה: "בסיס B" עוד בזיכרון, עם T0');
    mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס B', title: '', updated_at: 'T2' }, 'poll');
    eq(n.ta.value, 'בסיס B', 'השינוי ממקום אחר הוחל על המסך');
    eq(n.entry.base.updated_at, 'T2', 'עם האסימון שלו');
    eq(mgr._pending.has(DRAFT_ID), false, 'ושום דבר לא נשלח מעליו');
  } finally { cleanupMgr(mgr); }
});

check('צילום של שמירה בלי השדה sentToken אינו מסביר גוף בשרת — אין ממה לדעת שהוא יכול היה לנחות (בקרה)', () => {
  // בעמוד אמיתי לכל צילום יש השדה (``_rememberUnconfirmed``, והשחזור משלים אותו — ``restoredUnconfirmed``). ההגדרה
  // היא של ``sendCouldLand``, וזה מה שהיא אומרת על צילום שאין בו.
  const { mgr } = keepaliveSandbox('ka48-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.entry.unconfirmed = [{ content: 'בסיס B' }];
    eq(mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס B', title: '', updated_at: 'T1' }, 'poll'), 'applied',
       'הגוף בשרת הוא שינוי ממקום אחר, ומוחל');
    eq(n.ta.value, 'בסיס B', 'על המסך');
  } finally { cleanupMgr(mgr); }
});

check('שמירה ישנה של השם שנחתה מזוהה בעמוד שנשאר פתוח — והשם שבמסך נשלח מעליה', async () => {
  // אותו מקרה של הגוף (``_sendScreenOverOwnSave``), בשדה השם: "שם B" נכשלה ברשת, המשתמש מחק את השם, והמחיקה אושרה
  // בלי שהאסימון זז. "שם B" נחתה אחר כך.
  const { mgr, calls } = keepaliveSandbox('ka47-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.titleInput.value = 'שם B';
    const first = mgr._sendUpdate(DRAFT_ID, { title: 'שם B' }, 0);
    calls[0].fail();
    await first;
    mgr._saveDebounced.cancel();
    mgr._pending.delete(DRAFT_ID);
    n.titleInput.value = '';
    const second = mgr._sendUpdate(DRAFT_ID, { title: '' }, 0);
    calls[1].release(200, { ok: true, updated_at: 'T0' });
    await second;
    eq(mgr._pending.has(DRAFT_ID), false, 'בקרה: אין מה לשלוח');
    mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס', title: 'שם B', updated_at: 'T1' }, 'poll');
    eq(n.titleInput.value, '', 'השם שהמשתמש מחק נשאר מחוק');
    const queued = mgr._pending.get(DRAFT_ID);
    eq(!!queued && queued.title, '', 'ונכנס לתור, לשמירה מעל "שם B"');
  } finally { cleanupMgr(mgr); }
});

check('שמירה ישנה שלנו שנחתה, ובאותה קריאה שם חדש ממקום אחר — השם מוחל, ומה שבמסך בגוף נשלח מעל השמירה', async () => {
  // הפיוס מחיל את השם ("applied"), ובגוף מזהה את "בסיס B" כשלנו. עד התיקון השליחה מעל שמירה שנחתה רצה רק כשהפיוס
  // לא החיל שום דבר ממקום אחר, ומה שהמשתמש החזיר בגוף נשאר רק במסך.
  const { mgr, n, notices } = await revertConfirmedAfterAFailedSave('ka49-file', 'T0');
  try {
    eq(mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס B', title: 'שם R', updated_at: 'T1' }, 'poll'), 'applied',
       'בקרה: השם ממקום אחר הוחל');
    eq(n.titleInput.value, 'שם R', 'השם החדש במסך');
    eq(n.ta.value, 'בסיס', 'ובגוף — מה שהמשתמש החזיר');
    eq(JSON.stringify(notices), '[]', 'בלי "יש עדכון חדש"');
    const queued = mgr._pending.get(DRAFT_ID) || {};
    eq(queued.content, 'בסיס', 'הגוף נכנס לתור, מעל "בסיס B"');
    eq(Object.prototype.hasOwnProperty.call(queued, 'title'), false, 'והשם — כמו שהוחל, בלי לשלוח אותו');
  } finally { cleanupMgr(mgr); }
});

check('שמירה ישנה שלנו שנחתה, ובאותה קריאה שם ממקום אחר בשם שהמשתמש שינה — התראה, ושום דבר לא נשלח (בקרה)', async () => {
  // יש החלטה פתוחה: השמירות מוחזקות עד שהמשתמש בוחר, ושליחה עכשיו הייתה כותבת לפני הבחירה.
  const { mgr, n, notices } = await revertConfirmedAfterAFailedSave('ka54-file', 'T0');
  try {
    n.titleInput.value = 'שם מקומי';
    eq(mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס B', title: 'שם R', updated_at: 'T1' }, 'poll'), 'notified',
       'בקרה: התראה על השם');
    eq(notices.length, 1, 'בקרה: ההתראה הוצגה');
    eq(mgr._pending.has(DRAFT_ID), false, 'ושום דבר לא נכנס לתור');
  } finally { cleanupMgr(mgr); }
});

check('שני שדות בשרת שמתאימים לשתי שמירות שונות שלנו אינם נחשבים שלנו — רק אחת מהן יכלה לנחות', () => {
  // שתיהן נשאו את האסימון שבבסיס, והראשונה שנוחתת מזיזה אותו, ולכן השנייה כבר תידחה ב-409. גוף שמתאים לאחת ושם
  // שמתאים לשנייה הם צירוף שאף שמירה לא כתבה. עד התיקון כל שדה הותאם בנפרד, הבסיס התיישר לשניהם בשקט, ומה שבמסך
  // היה נשלח מעליהם בלי לשאול.
  const { mgr } = keepaliveSandbox('ka50-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  const notices = [];
  mgr._showRemoteNotice = (el, server) => { notices.push(server && server.content); };
  try {
    const now = Date.now();
    n.entry.unconfirmed = [{ content: 'בסיס X', sentToken: 'T0', sentAt: now }, { title: 'שם Y', sentToken: 'T0', sentAt: now }];
    n.ta.value = 'בסיס + מקומי';
    eq(mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס X', title: 'שם Y', updated_at: 'T1' }, 'poll'), 'notified',
       'השינוי בגוף הוא ממקום אחר, ויש במסך שינוי — התראה');
    eq(JSON.stringify(notices), JSON.stringify(['בסיס X']), 'ההתראה על מה שבשרת');
    eq(mgr._pending.has(DRAFT_ID), false, 'ושום דבר לא נשלח');
  } finally { cleanupMgr(mgr); }
});

check('שמירה אחת שלנו שמסבירה את הגוף ואת השם בשרת — שניהם נחשבים שלנו (בקרה)', () => {
  const { mgr } = keepaliveSandbox('ka51-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.entry.unconfirmed = [{ content: 'בסיס X', title: 'שם Y', sentToken: 'T0', sentAt: Date.now() }];
    n.ta.value = 'בסיס X';
    n.titleInput.value = 'שם Y';
    eq(mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס X', title: 'שם Y', updated_at: 'T1' }, 'poll'), 'adopted',
       'הבסיס התיישר לשמירה');
    eq(n.entry.base.content, 'בסיס X', 'בגוף');
    eq(n.entry.base.title, 'שם Y', 'ובשם');
  } finally { cleanupMgr(mgr); }
});

/** שם ישן שנחת מעל שם שהמשתמש מחק — ``ka47``, עם גוף במסך שלא בתור (כמו אחרי שמירה שנדחתה). */
async function titleLandedWithAnUnsentBody(name, body) {
  const box = keepaliveSandbox(name);
  box.sb.window.STICKY_NOTE_MAX_CHARS = 20;
  const n = liveNoteOn(box.mgr, DRAFT_ID, 'בסיס', 'T0');
  n.titleInput.value = 'שם B';
  const first = box.mgr._sendUpdate(DRAFT_ID, { title: 'שם B' }, 0);
  box.calls[0].fail();
  await first;
  box.mgr._saveDebounced.cancel();
  box.mgr._pending.delete(DRAFT_ID);
  n.titleInput.value = '';
  const second = box.mgr._sendUpdate(DRAFT_ID, { title: '' }, 0);
  box.calls[1].release(200, { ok: true, updated_at: 'T0' });
  await second;
  n.ta.value = body;
  eq(box.mgr._pending.has(DRAFT_ID), false, 'בקרה: אין מה לשלוח');
  box.mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס', title: 'שם B', updated_at: 'T1' }, 'poll');
  return { ...box, n, queued: box.mgr._pending.get(DRAFT_ID) || {} };
}

check('שמירה ישנה שלנו שנחתה — מה שבמסך נשלח מעליה, בלי גוף ארוך מהתקרה: השרת דוחה אותו', async () => {
  // הגוף במסך ארוך מהתקרה (``STICKY_NOTE_MAX_CHARS``) — שמירה שלו נדחית ב-``content_too_long``, והמסגרת האדומה כבר
  // אומרת למשתמש לקצר (``_checkContentLength``). השם שהמשתמש מחק נשלח בלעדיו. עד התיקון הוא נשלח יחד עם הגוף, והשמירה
  // כולה נדחתה — גם השם.
  const { mgr, queued } = await titleLandedWithAnUnsentBody('ka52-file', 'א'.repeat(21));
  try {
    eq(queued.title, '', 'השם נכנס לתור');
    eq(Object.prototype.hasOwnProperty.call(queued, 'content'), false, 'בלי הגוף שארוך מהתקרה');
  } finally { cleanupMgr(mgr); }
});

check('שמירה ישנה שלנו שנחתה — שינוי אחר במסך, בתוך התקרה, נשלח איתה (בקרה)', async () => {
  // השליחה אינה מוגבלת לשדה שהתיישר: כל מה שבמסך ושונה מהבסיס יוצא, חוץ ממה שהשרת ידחה בוודאות.
  const { mgr, queued } = await titleLandedWithAnUnsentBody('ka53-file', 'בסיס + קצר');
  try {
    eq(queued.title, '', 'השם נכנס לתור');
    eq(queued.content, 'בסיס + קצר', 'וגם הגוף שבמסך');
  } finally { cleanupMgr(mgr); }
});

check('שמירה שאושרה והזיזה את האסימון מוחקת את מה שנשלח לפניה — הוא כבר יידחה ב-409 (בקרה)', async () => {
  // אחרי שהאסימון זז, "בסיס B" (עם האסימון הישן) לא יכולה לנחות. גוף כזה בשרת הוא עריכה ממקום אחר, ומוחל על
  // מסך שלא שונה.
  const { mgr, n, notices } = await revertConfirmedAfterAFailedSave('ka30-file', 'T2');
  try {
    mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס B', title: '', updated_at: 'T3' }, 'poll');
    eq(n.ta.value, 'בסיס B', 'העריכה ממקום אחר מוחלת');
    eq(JSON.stringify(notices), '[]', 'בלי התראה — לא נגעו בפתק מקומית');
  } finally { cleanupMgr(mgr); }
});

check('שמירה שיצאה בלי אסימון עוד יכולה לנחות גם אחרי שהאסימון זז — הטיוטה נשארת, והטעינה הבאה מזהה אותה', async () => {
  // לפתק שאין לו אסימון בבסיס (פתק ישן בלי ``updated_at``) השמירה יוצאת בלי ``prev_updated_at``, והשרת אינו בודק
  // התנגשות על שמירה כזו — היא נוחתת מתי שהיא מגיעה. עד התיקון אישור שהזיז את האסימון מחק אותה מהזיכרון, וגם
  // ההסתרה ראתה בה שמירה חסומה: כש"בסיס B" נחתה אחרי הסגירה, היא הוצגה כעדכון ממקום אחר, ומה שהמשתמש כתב אבד.
  const { mgr, calls, storage } = keepaliveSandbox('ka34-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', null);
  try {
    n.ta.value = 'בסיס B';
    const first = mgr._sendUpdate(DRAFT_ID, { content: 'בסיס B' }, 0);
    eq(JSON.parse(calls[0].opts.body).prev_updated_at, undefined, 'בקרת שפיות: השמירה יצאה בלי אסימון');
    calls[0].fail();
    await first;
    mgr._saveDebounced.cancel();
    n.ta.value = 'בסיס C';
    mgr._pending.delete(DRAFT_ID);
    const second = mgr._sendUpdate(DRAFT_ID, { content: 'בסיס C' }, 0);
    calls[1].release(200, { ok: true, updated_at: 'T1' });
    await second;
    mgr._flushPendingKeepalive();
    mgr._persistDraftsThatWontSurviveClose();
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'בהסתרה נכתבה טיוטה — "בסיס B" עוד יכולה לנחות');
    eq(drafts[0].draft.local.content, 'בסיס C', 'עם מה שבמסך');
  } finally { cleanupMgr(mgr); }
  const next = restoreOnNextLoad('ka34-file', storage, 'בסיס B', 'T2');
  expectOffer(next, 'בסיס B', { content: 'בסיס C' }, 'הטעינה הבאה, אחרי ש"בסיס B" נחתה');
  eq(next.conflict, false, '"בסיס B" מזוהה כשלנו — הרצועה אינה אומרת שהפתק השתנה ממקום אחר');
});

/**
 * ``keepaliveSandbox`` שבו **גם קריאה של פתק נענית** — מ-``server.note`` (מה שהשרת מחזיק עכשיו; ``null`` — 404), או נכשלת
 * ברשת כש-``server.readFails``. "שמור טיוטה" קורא את הפתק אחרי השליחה, ורק לפי הקריאה מחליט אם הטיוטה יוצאת
 * (``_saveHeldDraft``). שמירות (``PUT``/``POST``) נשארות מוחזקות ב-``calls``, כמו ב-``heldFetch``; ``server.reads`` סופר קריאות.
 */
function draftSandbox(name, opts = {}) {
  const box = keepaliveSandbox(name, opts);
  const server = { note: null, readFails: false, reads: 0 };
  const saves = box.sb.fetch;
  box.sb.fetch = (url, init) => {
    const method = (init && init.method) || 'GET';
    if (method !== 'GET' || !String(url).startsWith('/api/sticky-notes/note/')) return saves(url, init);
    server.reads += 1;
    if (server.readFails) return Promise.reject(new TypeError('Failed to fetch'));
    const note = server.note;
    return Promise.resolve({ ok: !!note, status: note ? 200 : 404, headers: null,
      json: async () => (note ? { ok: true, note } : { ok: false, error: 'not_found' }) });
  };
  return { ...box, server };
}

/** לחיצה על כפתור של רצועת הטיוטה, דרך המאזין שהכפתור רשם. כפתור מושבת אינו מקבל לחיצה, כמו בדפדפן — ואז ``false``. */
function clickDraftButton(n, which) {
  const btn = n.el.querySelector(`.sticky-note-draft-${which}`);
  if (!btn) throw new Error(`אין ברצועת הטיוטה כפתור ${which}`);
  if (btn.disabled) return false;
  btn._fire('click', { preventDefault() {}, stopPropagation() {} });
  return true;
}

/** ממתין ש"שמור טיוטה" ייגמר — עד שהדגל ``saving`` של הטיוטה כבוי. חסום במספר סבבים, כדי שבדיקה תיכשל ולא תיתקע. */
async function draftSaveSettled(held) {
  for (let i = 0; i < 200 && held.saving; i++) await tick();
  if (held.saving) throw new Error('"שמור טיוטה" לא הסתיים');
  await tick();
}

/** הגוף שבקשת שמירה נושאת לפתק — מפוענח מ-``content_b64``, כמו שהשרת מפענח. ``undefined`` כשהיא אינה נושאת גוף. */
function sentContent(call, id) {
  const body = JSON.parse(call.opts.body);
  const item = Array.isArray(body.updates) ? body.updates.find((u) => u.id === id) || {} : body;
  return typeof item.content_b64 === 'string' ? Buffer.from(item.content_b64, 'base64').toString('utf8') : item.content;
}

/**
 * טיוטה שלשונית קודמת השאירה (``seedDraft``, או ``opts.storage`` שכבר מחזיק אותה), **מוצגת ברצועה** בפתק שהשרת מחזיק בו
 * ``opts.serverContent`` (ברירת המחדל — הבסיס של הטיוטה) באסימון ``opts.token`` — כמו ב-``_renderNote`` אחרי קריאה
 * טרייה. מחזיר את הסנדבוקס, את הפתק ואת ``held`` — הטיוטה שמחכה (``entry.heldDraft``).
 */
function showSeededDraft(name, local, opts = {}) {
  const storage = opts.storage || new Map();
  if (!opts.storage) seedDraft(storage, local, opts.unconfirmed || []);
  const box = draftSandbox(name, { storage });
  const serverContent = opts.serverContent === undefined ? 'בסיס' : opts.serverContent;
  const token = opts.token === undefined ? 'T0' : opts.token;
  const n = liveNoteOn(box.mgr, DRAFT_ID, serverContent, token);
  box.server.note = SRV(DRAFT_ID, serverContent, token);
  box.mgr._restoreHeldDraft(n.entry, { id: DRAFT_ID, content: serverContent, title: '', updated_at: token });
  return { ...box, n, held: n.entry.heldDraft };
}

check('שמור טיוטה: הטיוטה יוצאת רק על ראיה מקריאה של השרת — תשובת ok לבדה אינה מוחקת אותה', async () => {
  // K11: התשובה אומרת שהבקשה התקבלה, לא מה הפתק מחזיק. כאן השמירה "הצליחה" והקריאה שאחריה נכשלת — אין ראיה, והטיוטה נשארת.
  const { mgr, calls, storage, server, n, held } = showSeededDraft('ka20-file', 'בסיס + טיוטה');
  try {
    server.readFails = true;
    clickDraftButton(n, 'save');
    calls[0].release(200, { ok: true, updated_at: 'T1' });
    await draftSaveSettled(held);
    eq(draftsOf(storage).length, 1, 'הקריאה נכשלה — הטיוטה נשארת');
    eq(n.entry.heldDraft, held, 'והיא עדיין מחכה');
    eq(held.status, 'unverified', 'הרצועה אומרת שעוד אין אישור');
    eq(n.ta.readOnly, true, 'והפתק עדיין נעול');
    // הדגימה הבאה היא הקריאה שמכריעה.
    mgr._reconcileServerNote(SRV(DRAFT_ID, 'בסיס + טיוטה', 'T1'), 'poll');
    eq(draftsOf(storage).length, 0, 'קריאה שמראה שהשרת מחזיק את הטיוטה — היא יצאה');
    eq(n.entry.heldDraft, null, 'והפתק השתחרר');
    eq(calls.length, 1, 'הטיוטה נשלחה פעם אחת');
  } finally { cleanupMgr(mgr); }
});

check('שמור טיוטה: שמירה שנכשלה, נדחתה או נענתה 409 משאירה את הטיוטה — ו-409 אינו נשלח שוב עם אסימון חדש', async () => {
  // [מה השרת ענה, מה הרצועה אומרת אחר כך, מה השרת מחזיק בקריאה שאחרי]
  const answers = [
    [503, { ok: false }, 'failed', SRV(DRAFT_ID, 'בסיס', 'T0')],
    [400, { ok: false, error: 'invalid' }, 'rejected', SRV(DRAFT_ID, 'בסיס', 'T0')],
    [409, { ok: false, error: 'Conflict', updated_at: 'T7' }, 'refused', SRV(DRAFT_ID, 'בסיס + ממקום אחר', 'T7')],
    [409, { ok: false, error: 'duplicate_title' }, 'rejected', SRV(DRAFT_ID, 'בסיס', 'T0')],
  ];
  for (const [status, body, expected, after] of answers) {
    const { mgr, calls, storage, server, n, held } = showSeededDraft(`ka20b-${status}-${body.error || 'x'}`, 'בסיס + טיוטה');
    const seeded = storage.get(EARLIER_TAB_KEY);
    try {
      clickDraftButton(n, 'save');
      server.note = after;
      calls[0].release(status, body);
      await draftSaveSettled(held);
      const what = `${status}${body.error ? ' ' + body.error : ''}`;
      eq(storage.get(EARLIER_TAB_KEY), seeded, `${what}: הטיוטה נשארה באחסון כמו שהיא`);
      eq(n.entry.heldDraft, held, `${what}: והיא עדיין מחכה`);
      eq(held.status, expected, `${what}: הרצועה אומרת מה קרה`);
      eq(calls.length, 1, `${what}: שום שליחה חוזרת`);
      eq(n.ta.value, after.content, `${what}: התיבה מציגה את מה שהשרת מחזיק`);
      eq(mgr._pending.has(DRAFT_ID), false, `${what}: ושום דבר לא נכנס לתור`);
      if (expected === 'refused') {
        eq(held.conflict, true, '409: הרצועה אומרת שהפתק השתנה בשרת');
        eq(n.entry.base.updated_at, 'T7', '409: והלחיצה הבאה תישא את האסימון של הגרסה שמוצגת עכשיו');
      }
    } finally { cleanupMgr(mgr); }
  }
});

check('שמור טיוטה: 404 אומר שלשמירה אין לאן להגיע — "שמור טיוטה" מושבת, והטיוטה נשארת עד "ותר על הטיוטה"', async () => {
  const { mgr, calls, storage, server, n, held } = showSeededDraft('ka20c-file', 'בסיס + טיוטה');
  try {
    clickDraftButton(n, 'save');
    server.note = null;
    calls[0].release(404, { ok: false, error: 'Note not found' });
    await draftSaveSettled(held);
    eq(held.status, 'gone', 'הרצועה אומרת שהפתק נמחק');
    eq(draftsOf(storage).length, 1, 'הטיוטה נשארת — הטקסט שלה מוצג, ואפשר להעתיק אותו');
    eq(clickDraftButton(n, 'save'), false, '"שמור טיוטה" מושבת');
    eq(clickDraftButton(n, 'discard'), true, '"ותר על הטיוטה" פעיל');
    eq(draftsOf(storage).length, 0, 'והוויתור מוציא אותה');
    eq(n.entry.heldDraft, null, 'הפתק השתחרר');
    eq(calls.length, 1, 'בלי בקשה נוספת');
  } finally { cleanupMgr(mgr); }
});

check('שמור טיוטה: גרסה חדשה שנכתבה תחת אותו מפתח בזמן שהשמירה באוויר נשארת, ומוצגת — נמחק רק מה שהוצג', async () => {
  // הלשונית שכתבה את הטיוטה עדיין פתוחה, וכותבת תחת המפתח שלה טקסט חדש יותר בזמן שהשמירה כאן באוויר. מה שנשמר הוא מה
  // שהוצג; הגרסה החדשה היא טקסט שעוד לא בשרת, והיא מחכה להחלטה משלה.
  const { mgr, calls, storage, server, n, held } = showSeededDraft('ka21-file', 'בסיס + טיוטה');
  try {
    clickDraftButton(n, 'save');
    const newer = JSON.parse(storage.get(EARLIER_TAB_KEY));
    newer.local.content = 'בסיס + טיוטה + עוד מהלשונית ההיא';
    newer.at += 1;
    storage.set(EARLIER_TAB_KEY, JSON.stringify(newer));
    server.note = SRV(DRAFT_ID, 'בסיס + טיוטה', 'T1');
    calls[0].release(200, { ok: true, updated_at: 'T1' });
    await draftSaveSettled(held);
    eq(JSON.stringify(draftsOf(storage).map((d) => d.draft.local.content)),
       JSON.stringify(['בסיס + טיוטה + עוד מהלשונית ההיא']), 'הגרסה החדשה נשארה באחסון');
    const now = n.entry.heldDraft;
    eq(!!now && now !== held, true, 'והיא הטיוטה שמחכה עכשיו');
    eq(JSON.stringify(now.fields), JSON.stringify({ content: 'בסיס + טיוטה + עוד מהלשונית ההיא' }), 'הרצועה מציעה אותה');
    eq(now.saving, false, 'ואפשר להחליט עליה');
    eq(n.ta.value, 'בסיס + טיוטה', 'התיבה מציגה את מה שנשמר');
    eq(calls.length, 1, 'נשלחה רק הטיוטה שהוצגה');
  } finally { cleanupMgr(mgr); }
});

check('שמור טיוטה של שם: נשלח השם שבטיוטה שהוצגה, ולא מה שבשדה השם ברגע הלחיצה', () => {
  const storage = new Map();
  seedDraftOf(storage, { content: 'גוף', title: 'שם' }, { content: 'גוף', title: 'שם מהטיוטה' });
  const { mgr, calls } = draftSandbox('ka21c-file', { storage });
  const n = liveNoteOn(mgr, DRAFT_ID, 'גוף', 'T0');
  try {
    mgr._restoreHeldDraft(n.entry, { id: DRAFT_ID, content: 'גוף', title: 'שם', updated_at: 'T0' });
    eq(JSON.stringify(n.entry.heldDraft.fields), JSON.stringify({ title: 'שם מהטיוטה' }), 'בקרה: הרצועה מציעה את השם בלבד');
    eq(n.titleInput.value, 'שם', 'שדה השם מציג את מה שהשרת מחזיק');
    n.titleInput.value = 'שם זר';
    n.ta.value = 'גוף זר';
    clickDraftButton(n, 'save');
    eq(calls.length, 1, 'בקשה אחת');
    eq(JSON.stringify(JSON.parse(calls[0].opts.body)), JSON.stringify({ title: 'שם מהטיוטה', prev_updated_at: 'T0' }),
       'עם השם שבטיוטה שהוצגה — בלי מה שבשדה השם, ובלי גוף');
  } finally { cleanupMgr(mgr); }
});

check('שמור טיוטה: טיוטה שהשתנתה באחסון מאז שהוצגה מוצגת מחדש, והלחיצה אינה שולחת כלום', () => {
  const { mgr, calls, storage, n } = showSeededDraft('ka21b-file', 'בסיס + טיוטה');
  try {
    const newer = JSON.parse(storage.get(EARLIER_TAB_KEY));
    newer.local.content = 'בסיס + גרסה שהמשתמש לא ראה';
    storage.set(EARLIER_TAB_KEY, JSON.stringify(newer));
    clickDraftButton(n, 'save');
    eq(calls.length, 0, 'הלחיצה לא שלחה — לא את מה שהוצג, ולא את מה שהמשתמש לא ראה');
    eq(n.entry.heldDraft.status, 'changed', 'הרצועה אומרת שהטיוטה השתנתה');
    eq(n.entry.heldDraft.fields.content, 'בסיס + גרסה שהמשתמש לא ראה', 'ומציגה את מה שבאחסון עכשיו');
    eq(draftsOf(storage).length, 1, 'והטיוטה נשארה');
    clickDraftButton(n, 'save');
    eq(calls.length, 1, 'ועל מה שמוצג — הלחיצה שולחת');
    eq(sentContent(calls[0]), 'בסיס + גרסה שהמשתמש לא ראה', 'את מה שמוצג');
  } finally { cleanupMgr(mgr); }
});

check('ותר על הטיוטה: נמחק רק המפתח שהוצג, רק כשהוא עדיין מחזיק את מה שהוצג — ודבר אינו נשלח', () => {
  const storage = new Map();
  seedDraft(storage, 'הטיוטה שמוצגת', []);
  const olderKey = `sticky-notes:held-draft:${DRAFT_ID}:older-tab`;
  const older = JSON.parse(storage.get(EARLIER_TAB_KEY));
  older.local.content = 'טיוטה ישנה יותר';
  older.at -= 5000;
  storage.set(olderKey, JSON.stringify(older));
  const { mgr, calls, n } = showSeededDraft('ka22-file', null, { storage });
  try {
    eq(n.entry.heldDraft.key, EARLIER_TAB_KEY, 'בקרה: החדשה היא שמוצגת');
    n.ta.value = 'טקסט זר';
    clickDraftButton(n, 'discard');
    eq(JSON.stringify(draftsOf(storage).map((d) => d.key)), JSON.stringify([olderKey]), 'נמחקה רק הטיוטה שהוצגה');
    eq(n.ta.value, 'בסיס', 'התיבה חזרה למה שהשרת מחזיק');
    eq(n.entry.heldDraft && n.entry.heldDraft.key, olderKey, 'והטיוטה שנשארה מוצגת עכשיו');
    // הלשונית שכתבה אותה כותבת מעליה — הלחיצה הבאה אינה מוחקת את מה שהמשתמש לא ראה.
    const changed = JSON.parse(storage.get(olderKey));
    changed.local.content = 'טיוטה ישנה יותר, ועוד';
    storage.set(olderKey, JSON.stringify(changed));
    clickDraftButton(n, 'discard');
    eq(draftsOf(storage).length, 1, 'הטיוטה שהשתנתה לא נמחקה');
    eq(n.entry.heldDraft.status, 'changed', 'והיא מוצגת מחדש');
    eq(n.entry.heldDraft.fields.content, 'טיוטה ישנה יותר, ועוד', 'עם מה שבאחסון עכשיו');
    clickDraftButton(n, 'discard');
    eq(draftsOf(storage).length, 0, 'ועל מה שמוצג — הוויתור עובד');
    eq(n.entry.heldDraft, null, 'הפתק השתחרר');
    eq(n.ta.readOnly, false, 'והתיבה נפתחה לעריכה');
    eq(calls.length, 0, 'ושום דבר לא נשלח לשרת');
    eq(mgr._pending.has(DRAFT_ID), false, 'ושום דבר לא נכנס לתור');
  } finally { cleanupMgr(mgr); }
});

check('ותר על הטיוטה: התיבה חוזרת למה שהשרת מחזיק, וההסתרה הבאה אינה כותבת טיוטה מהטקסט שהיה בה', () => {
  // טקסט זר הגיע לתיבה בלי input בזמן שהטיוטה חיכתה. בלי ההחזרה, התיבה הייתה נשארת "שונה מהבסיס", ההסתרה הבאה הייתה
  // כותבת ממנה טיוטה חדשה, והרצועה הייתה חוזרת בטעינה הבאה — עם הטקסט הזר.
  const { mgr, calls, storage, n } = showSeededDraft('ka22b-file', 'בסיס + טיוטה');
  try {
    n.ta.value = 'טקסט זר';
    n.titleInput.value = 'שם זר';
    clickDraftButton(n, 'discard');
    eq(n.ta.value, 'בסיס', 'הגוף חזר למה שהשרת מחזיק');
    eq(n.titleInput.value, '', 'וגם השם');
    hideTab(mgr);
    eq(draftsOf(storage).length, 0, 'ההסתרה לא כתבה טיוטה');
    eq(calls.length, 0, 'ולא שלחה כלום');
  } finally { cleanupMgr(mgr); }
});

/**
 * **שמירה שהטיוטה זכרה, ועוד עשויה לנחות:** בלשונית הקודמת השמירה של "בסיס B" נכשלה ברשת (אולי השרת כבר כתב,
 * ואולי עוד יכתוב), והמשתמש החזיר את הטקסט ל"בסיס". הטיוטה מחזיקה את מה שבמסך, ואת השמירה ההיא.
 */
function restoreAfterARevert(name, serverContent, token) {
  const storage = new Map();
  seedDraft(storage, 'בסיס', [{ content: 'בסיס B' }]);
  const box = keepaliveSandbox(name, { storage });
  const n = liveNoteOn(box.mgr, DRAFT_ID, serverContent, token);
  const notices = [];
  box.mgr._showRemoteNotice = (el, server) => { notices.push(server && server.content); };
  box.mgr._restoreHeldDraft(n.entry, { id: DRAFT_ID, content: serverContent, title: '', updated_at: token });
  return { ...box, n, notices };
}

check('טיוטה שנמצאה, והשרת מחזיק את מה שבה: אין רצועה, דבר אינו נשלח, והעמוד אינו מאמץ את השמירות שהיא זכרה', () => {
  // "בסיס B" (שמירה שנכשלה ברשת בלשונית הקודמת) עוד יכולה לנחות, ולכן הטיוטה נשארת באחסון. **העמוד אינו לוקח ממנה את
  // הזיכרון של השמירה ההיא**: עד דצמבר 2026 הוא לקח, וכש"בסיס B" נחתה הפיוס זיהה אותה כשלנו ושלח מעליה את מה שהיה בתיבה
  // (``_sendScreenOverOwnSave``) — בלי לשאול, וגם כשמה שבתיבה הגיע אליה בלי ``input``.
  const { mgr, calls, storage, n, notices } = restoreAfterARevert('ka23-file', 'בסיס', 'T0');
  try {
    eq(n.ta.value, 'בסיס', 'בקרת שפיות: התיבה מציגה את מה שהשרת מחזיק');
    eq(!!n.entry.heldDraft, false, 'אין רצועה — שמירה של הטיוטה לא הייתה משנה כלום');
    eq(!!n.ta.readOnly, false, 'והפתק אינו נעול');
    eq(mgr._pending.has(DRAFT_ID), false, 'שום דבר לא נכנס לתור');
    eq(draftsOf(storage).length, 1, 'הטיוטה נשארת באחסון — השמירה שהיא זכרה עוד עשויה לנחות');
    eq(JSON.stringify(n.entry.unconfirmed), '[]', 'והעמוד אינו מאמץ את השמירות שהטיוטה זכרה');
    // טקסט זר מגיע לתיבה בלי input, ואז "בסיס B" נוחתת: שום דבר אינו נשלח מעליה לבד.
    n.ta.value = 'טקסט זר';
    mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס B', title: '', updated_at: 'T1' }, 'poll');
    eq(mgr._pending.has(DRAFT_ID), false, 'מה שבתיבה לא נשלח מעל השמירה שנחתה');
    eq(calls.length, 0, 'ושום בקשה לא יצאה');
    eq(JSON.stringify(notices), JSON.stringify(['בסיס B']), 'העדכון מחכה להחלטה — מה שבתיבה שונה ממה שהשרת החזיק');
  } finally { cleanupMgr(mgr); }
});

check('טיוטה שנמצאה: השרת מחזיק את מה שבה, ואף שמירה שהיא זכרה אינה שונה ממנו — היא יוצאת בלי רצועה', () => {
  // הטיוטה זוכרת רק את הטקסט שהשרת מחזיק, באסימון של הבסיס. גם אם שמירה כזו תנחת, היא לא תשנה כלום — אין על מה להחליט.
  const storage = new Map();
  seedDraft(storage, 'בסיס', [{ content: 'בסיס' }]);
  const { mgr, calls } = keepaliveSandbox('ka27-file', { storage });
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    mgr._restoreHeldDraft(n.entry, { id: DRAFT_ID, content: 'בסיס', title: '', updated_at: 'T0' });
    eq(draftsOf(storage).length, 0, 'הטיוטה יצאה');
    eq(!!n.entry.heldDraft, false, 'בלי רצועה');
    eq(!!n.ta.readOnly, false, 'והפתק אינו נעול');
    eq(calls.length, 0, 'ובלי בקשה לשרת');
  } finally { cleanupMgr(mgr); }
});

check('טיוטה שנשארת באחסון בלי רצועה: הסתרה אינה נוגעת בה, והטעינה שאחרי הנחיתה מציעה את מה שהמשתמש החזיר', () => {
  // "בסיס B" עוד יכולה לנחות גם אחרי שהעמוד הזה נסגר. טיוטה שהייתה נמחקת בהסתרה הייתה משאירה את הטעינה הבאה בלי
  // דרך לזהות אותה כשלנו: היא הייתה מוצגת כעדכון ממקום אחר, ומה שהמשתמש החזיר היה אובד.
  const { mgr, calls, storage } = restoreAfterARevert('ka28-file', 'בסיס', 'T0');
  const seeded = storage.get(EARLIER_TAB_KEY);
  try {
    eq(draftsOf(storage).length, 1, 'בקרת שפיות: הטיוטה נשארה באחסון');
    hideTab(mgr);
    eq(storage.get(EARLIER_TAB_KEY), seeded, 'ההסתרה לא כתבה מעליה ולא מחקה אותה');
    eq(draftsOf(storage).length, 1, 'ולא כתבה טיוטה נוספת');
    eq(calls.length, 0, 'ולא שלחה כלום');
  } finally { cleanupMgr(mgr); }
  const next = restoreOnNextLoad('ka28-file', storage, 'בסיס B', 'T1');
  expectOffer(next, 'בסיס B', { content: 'בסיס' }, 'הטעינה הבאה, אחרי ש"בסיס B" נחתה');
  eq(next.conflict, false, '"בסיס B" מזוהה כשלנו — הטיוטה זוכרת אותה, עם האסימון של הבסיס שלה');
});

check('טיוטה שנמצאה: שמירה שהיא זכרה, ישנה מתוחלת החיים של טיוטה, כבר אינה סיבה להשאיר אותה — היא יוצאת', () => {
  // בלי גבול, שמירה שלא נחתה לעולם הייתה משאירה טיוטה לתמיד בפתק שאיש לא עורך: כל טעינה בודקת אותה ומשאירה אותה שוב.
  // הגבול הוא ``HELD_DRAFT_MAX_AGE_MS`` — שבוע — מרגע שהשמירה נשלחה.
  const storage = new Map();
  const ts = Date.now();
  storage.set(`sticky-notes:held-draft:${DRAFT_ID}:earlier-tab`, JSON.stringify({
    v: 1, ts, at: ts, base: { content: 'בסיס', title: '', updated_at: 'T0' }, local: { content: 'בסיס', title: '' },
    unconfirmed: [{ content: 'בסיס B', sentToken: 'T0', sentAt: ts - 8 * 24 * 60 * 60 * 1000 }],
  }));
  const { mgr } = keepaliveSandbox('ka33-file', { storage });
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    mgr._restoreHeldDraft(n.entry, { id: DRAFT_ID, content: 'בסיס', title: '', updated_at: 'T0' });
    eq(draftsOf(storage).length, 0, 'השמירה ההיא נשלחה לפני יותר משבוע — הטיוטה יצאה');
    eq(!!n.entry.heldDraft, false, 'בלי רצועה');
  } finally { cleanupMgr(mgr); }
});

check('טיוטה שנשארת באחסון בלי רצועה: טעינות חוזרות אינן כותבות מעליה, והשמירה שהיא זכרה מזוהה כשתנחת', () => {
  // עד דצמבר 2026 כל טעינה כתבה את הטיוטה מחדש, עם הטקסט שבה כשמירה נוספת — ורשימת השמירות שומרת רק את האחרונות
  // (``UNCONFIRMED_SENDS_MAX``): אחרי כמה טעינות "בסיס B" הייתה נדחקת החוצה. היום הטעינה קוראת את הטיוטה ואינה כותבת.
  const storage = new Map();
  seedDraft(storage, 'בסיס', [{ content: 'בסיס B' }]);
  const seeded = storage.get(EARLIER_TAB_KEY);
  for (let load = 1; load <= 10; load++) {
    const r = restoreOnNextLoad('ka37-file', storage, 'בסיס', 'T0');
    eq(r.screen, 'בסיס', `בקרה: טעינה ${load} — התיבה מציגה את מה שהשרת מחזיק`);
    eq(r.offered, null, `טעינה ${load}: בלי רצועה`);
  }
  eq(storage.get(EARLIER_TAB_KEY), seeded, 'אחרי עשר טעינות הטיוטה באחסון היא אותה מחרוזת');
  eq(draftsOf(storage).length, 1, 'ואין טיוטה נוספת');
  const next = restoreOnNextLoad('ka37-file', storage, 'בסיס B', 'T1');
  expectOffer(next, 'בסיס B', { content: 'בסיס' }, '"בסיס B" נחתה');
  eq(next.conflict, false, 'והיא מזוהה כשלנו');
});

check('שחזור טיוטה: שתי שמירות של אותו טקסט עם אסימון שונה אינן נספרות כאחת — זו שיצאה בלי אסימון עוד יכולה לנחות', () => {
  // שמירה בלי אסימון נוחתת מתי שהיא מגיעה (השרת בודק התנגשות רק כשנשלח אסימון), ושמירה עם אסימון ישן — כבר לא.
  // אילו נחשבו לאחת, הייתה נשארת המאוחרת, והטיוטה הייתה נמחקת כאילו אין שמירה שעוד יכולה לנחות.
  const storage = new Map();
  const ts = Date.now();
  seedDraft(storage, 'בסיס', [{ content: 'בסיס B', sentToken: null, sentAt: ts },
                               { content: 'בסיס B', sentToken: 'T-old', sentAt: ts }]);
  const r = restoreOnNextLoad('ka40-file', storage, 'בסיס', 'T0');
  eq(r.screen, 'בסיס', 'בקרה: מה שהמשתמש החזיר במסך');
  const drafts = draftsOf(storage);
  eq(drafts.length, 1, 'הטיוטה נשארת — השמירה שבלי אסימון עוד יכולה לנחות');
  const tokens = drafts[0].draft.unconfirmed.filter((s) => s.content === 'בסיס B').map((s) => s.sentToken);
  eq(JSON.stringify(tokens), JSON.stringify([null, 'T-old']), 'והיא זוכרת את שתיהן, כל אחת עם האסימון שלה');
});

check('עדכון מהשרת שממתין ללחיצה נחשב כנקלט: קריאה ישנה ממנו אינה מורידה את הפתק', () => {
  // B יצאה אחרי A, ומראה שהפתק שייך; היא נענתה בזמן שהאצבע על הפתק, ולכן הפיוס שלה ממתין (``_deferWhilePressed``).
  // A, שמראה שהפתק בארכיון, נענתה אחריה. עד התיקון המספר של B נרשם רק אחרי ההמתנה, ו-A הורידה את הפתק מהמסך.
  const { mgr } = keepaliveSandbox('rs1-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.entry.pressed = true;
    const a = mgr._nextReadSeq();
    const b = mgr._nextReadSeq();
    mgr._applyFetchedNote(DRAFT_ID, { ok: true, status: 200, note: SRV(DRAFT_ID, 'בסיס', 'T0'), seq: b });
    eq(!!n.entry.deferredRemote, true, 'בקרה: הפיוס של B ממתין ללחיצה');
    mgr._applyFetchedNote(DRAFT_ID, { ok: true, status: 200, seq: a,
      note: SRV(DRAFT_ID, 'בסיס', 'T0', { archived_at: '2026-11-28T10:00:00+00:00' }) });
    eq(mgr.notes.has(DRAFT_ID), true, 'הקריאה הישנה לא הורידה אותו');
  } finally { cleanupMgr(mgr); }
});

check('קריאה שמראה שהפתק עזב נחשבת כנקלטת גם כשהוא נשאר במסך בגלל עבודה עליו — קריאה ישנה ממנה נזרקת', () => {
  // B יצאה אחרי A, ומראה שהפתק בארכיון; הוא נשאר במסך, כי יש בו שינוי שלא נשמר (``_removeIfGone``). A מראה גרסה ישנה
  // שבה הוא שייך, ונענתה אחריה. עד התיקון המספר של B לא נרשם, ו-A עברה את הפיוס: "יש עדכון חדש" על גרסה ישנה.
  const { mgr } = keepaliveSandbox('rs2-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  const notices = [];
  mgr._showRemoteNotice = (el, server) => { notices.push(server && server.content); };
  try {
    n.ta.value = 'בסיס + שלא נשמר';
    const a = mgr._nextReadSeq();
    const b = mgr._nextReadSeq();
    mgr._applyFetchedNote(DRAFT_ID, { ok: true, status: 200, seq: b,
      note: SRV(DRAFT_ID, 'בסיס', 'T0', { archived_at: '2026-11-28T10:00:00+00:00' }) });
    eq(mgr.notes.has(DRAFT_ID), true, 'בקרה: הפתק נשאר — יש בו שינוי שלא נשמר');
    mgr._applyFetchedNote(DRAFT_ID, { ok: true, status: 200, note: SRV(DRAFT_ID, 'בסיס ישן', 'T-1'), seq: a });
    eq(JSON.stringify(notices), '[]', 'הקריאה הישנה לא העלתה התראה');
    eq(n.ta.value, 'בסיס + שלא נשמר', 'ומה שבמסך לא השתנה');
  } finally { cleanupMgr(mgr); }
});

/**
 * הסתרת הלשונית — אותו סדר של ``flush`` ב-``_setupLifecycleGuards`` (ה-``window`` המדומה אינו שומר מאזינים): הטיוטות של
 * פתקים שעדכון מהשרת מחכה בהם להחלטה, השליחה, והטיוטות שלא ישרדו את הסגירה.
 */
function hideTab(mgr) {
  for (const entry of mgr.notes.values()) {
    if (entry && entry.remote) mgr._syncHeldDraft(entry);
  }
  mgr._flushPendingKeepalive();
  mgr._persistDraftsThatWontSurviveClose();
}

/**
 * ציור מהקאש — הטיוטה מוצגת ברצועה, ומחכה לקריאה הטרייה הראשונה מהשרת (``heldDraft.fresh`` כבוי, ו"שמור טיוטה" מושבת).
 * ``cached`` — הגוף שהקאש זוכר; ברירת המחדל היא הבסיס של הטיוטה. הסנדבוקס עונה גם על קריאה של פתק (``draftSandbox``).
 */
function restoreFromCache(name, storage, cached = 'בסיס') {
  const box = draftSandbox(name, { storage });
  const n = liveNoteOn(box.mgr, DRAFT_ID, cached, 'T0');
  box.mgr._renderingFromCache = true;
  try {
    box.mgr._restoreHeldDraft(n.entry, { id: DRAFT_ID, content: cached, title: '', updated_at: 'T0' });
  } finally { box.mgr._renderingFromCache = false; }
  eq(!!n.entry.heldDraft && n.entry.heldDraft.fresh === false, true, 'בקרה: הטיוטה מוצגת, ומחכה לקריאה מהשרת');
  eq(clickDraftButton(n, 'save'), false, 'בקרה: "שמור טיוטה" מושבת עד שהשרת נקרא');
  return { ...box, n };
}

check('טיוטה שמוצגת מהקאש: הסתרה לפני הקריאה מהשרת אינה מוחקת אותה ואינה כותבת מעליה', () => {
  // מה שבתיבה שווה לבסיס (המשתמש החזיר את הטקסט), ולכן אין בו "שינוי מקומי" — אבל "בסיס B" עוד יכולה לנחות. עד נובמבר
  // 2026 ההסתרה מחקה כאן את הטיוטה, וכש"בסיס B" נחתה, הטעינה הבאה הציגה אותה במקום מה שהמשתמש החזיר.
  const storage = new Map();
  seedDraft(storage, 'בסיס', [{ content: 'בסיס B' }]);
  const seeded = storage.get(EARLIER_TAB_KEY);
  const { mgr, calls } = restoreFromCache('ka38-file', storage);
  try {
    hideTab(mgr);
    eq(storage.get(EARLIER_TAB_KEY), seeded, 'הטיוטה נשארה כמו שהיא');
    eq(draftsOf(storage).length, 1, 'ואין טיוטה נוספת');
    eq(calls.length, 0, 'ושום דבר לא נשלח');
  } finally { cleanupMgr(mgr); }
  const next = restoreOnNextLoad('ka38-file', storage, 'בסיס B', 'T1');
  expectOffer(next, 'בסיס B', { content: 'בסיס' }, 'הטעינה הבאה, אחרי ש"בסיס B" נחתה');
});

check('טיוטה שמוצגת מהקאש אינה נמחקת לפי הקאש — גם כשהיא שווה למה שהוא זוכר; הקריאה מהשרת היא שמוציאה אותה', () => {
  // הקאש ישן מהשרת בהגדרה, ולכן "הטיוטה שווה למה שבקאש" אינו ראיה שהשרת מחזיק אותה. עד דצמבר 2026 הסתרה מחקה כאן את
  // הטיוטה לפי השוואה למה שבמסך.
  const storage = new Map();
  seedDraft(storage, 'בסיס', [{ content: 'בסיס' }]);
  const { mgr, n } = restoreFromCache('ka39-file', storage);
  try {
    hideTab(mgr);
    eq(draftsOf(storage).length, 1, 'ההסתרה לא מחקה אותה');
    eq(mgr._reconcileServerNote(SRV(DRAFT_ID, 'בסיס', 'T0'), 'poll'), 'applied', 'בקרה: הקריאה הטרייה עברה במסלול של טיוטה שמחכה');
    eq(draftsOf(storage).length, 0, 'השרת מחזיק את מה שבטיוטה — היא יצאה');
    eq(n.entry.heldDraft, null, 'והפתק השתחרר');
    eq(n.ta.readOnly, false, 'והתיבה נפתחה לעריכה');
  } finally { cleanupMgr(mgr); }
});

check('טיוטה שמוצגת מהקאש: הקריאה הטרייה מכריעה מה היא משנה, ורק אז אפשר לשמור אותה', () => {
  const storage = new Map();
  seedDraft(storage, 'בסיס + טיוטה', []);
  // הקאש זוכר גרסה ישנה מהבסיס של הטיוטה — מולו הטיוטה "השתנתה ממקום אחר", אבל הקאש אינו ראיה לזה.
  const { mgr, calls, n } = restoreFromCache('ka39b-file', storage, 'בסיס ישן מהקאש');
  try {
    const held = n.entry.heldDraft;
    const status = () => n.el.querySelector('.sticky-note-draft-status').textContent;
    eq(held.conflict, true, 'בקרה: מול הקאש הטיוטה נראית כמו התנגשות');
    eq(status().includes('השתנה בשרת'), false, 'לפני שהשרת נקרא הרצועה אינה אומרת שהפתק השתנה בשרת');
    eq(status().includes('בודק מה שמור בשרת'), true, 'אלא שהיא בודקת');
    // גם בלי הכפתור (שמושבת) — שמירה של טיוטה שלא נבדקה מול השרת אינה יוצאת.
    mgr._saveHeldDraft(n.el);
    eq(calls.length, 0, 'שמירה של טיוטה שנבדקה רק מול הקאש לא יצאה');
    // השרת מחזיק גרסה אחרת ממה שהקאש זכר — עריכה ממקום אחר, בשדה שהטיוטה משנה.
    mgr._reconcileServerNote(SRV(DRAFT_ID, 'בסיס + ממקום אחר', 'T3'), 'poll');
    eq(n.entry.heldDraft, held, 'אותה טיוטה עדיין מחכה');
    eq(held.fresh, true, 'ועכשיו היא נבדקה מול השרת');
    eq(held.conflict, true, 'הרצועה אומרת שהפתק השתנה ממקום אחר');
    eq(n.ta.value, 'בסיס + ממקום אחר', 'התיבה מציגה את מה שהשרת מחזיק');
    eq(n.entry.base.updated_at, 'T3', 'עם האסימון שלו');
    eq(calls.length, 0, 'ושום דבר לא נשלח בלי לחיצה');
    eq(clickDraftButton(n, 'save'), true, '"שמור טיוטה" פעיל');
    eq(sentContent(calls[0]), 'בסיס + טיוטה', 'והוא שולח את הטיוטה');
    eq(JSON.parse(calls[0].opts.body).prev_updated_at, 'T3', 'עם האסימון של הגרסה שהמשתמש ראה');
  } finally { cleanupMgr(mgr); }
});

/** אחסון טיוטות ל-``archiveSandbox`` — אותו ממשק של ``keepaliveSandbox``. */
function withDraftStorage(env) {
  const storage = new Map();
  env.sb.localStorage = {
    getItem: (k) => (storage.has(k) ? storage.get(k) : null),
    setItem: (k, v) => { storage.set(k, String(v)); },
    removeItem: (k) => { storage.delete(k); },
    key: (i) => Array.from(storage.keys())[i] || null,
    get length() { return storage.size; },
  };
  return storage;
}

/**
 * ``archiveSandbox`` שבו שמירה (``PUT``) נכשלת ברשת עד ``net.offline = false``, ושמירה שעוברת מקבלת את האסימון
 * ``T0`` — השרת לא שינה כלום. ``extra`` — תשובות לכל השאר (למשל ``/archive``).
 */
function sandboxWithAFlakySave(extra) {
  const net = { offline: true };
  const env = archiveSandbox((req) => {
    if (req.method === 'PUT') {
      if (net.offline) throw new TypeError('Failed to fetch');
      return [200, { ok: true, updated_at: 'T0' }];
    }
    return extra ? extra(req) : [200, { ok: true }];
  });
  return { env, net, storage: withDraftStorage(env) };
}

/**
 * המשתמש החזיר את הטקסט אחרי שמירה שנכשלה ברשת — וההחזרה נשמרה בלי שהאסימון זז, כי לא היה מה לשנות. "גוף B" אולי
 * כבר בשרת, ואולי עוד תנחת (``_unconfirmedMayLand``). אין טיוטה: הלשונית לא הוסתרה.
 */
async function revertAfterAFlakySave(m, el, net, storage) {
  editNote(m, el, 'גוף B');
  await m._flushFor(el);
  net.offline = false;
  editNote(m, el, 'גוף');
  await m._flushFor(el);
  stopSaveTimers(m);
  eq(m._unconfirmedMayLand(m.notes.get(el.dataset.noteId)), true, 'בקרה: "גוף B" עוד יכולה לנחות');
  eq(draftsOf(storage).length, 0, 'בקרה: אין טיוטה לפני שהפתק יורד');
}

/** פתק מעל עמוד הארכיון, אחרי ``revertAfterAFlakySave``. */
async function archivedNoteAfterARevert(id) {
  const { env, net, storage } = sandboxWithAFlakySave();
  const note = { id, content: 'גוף', updated_at: 'T0', archived_at: '2026-11-28T10:00:00+00:00' };
  const { m, el } = await openArchive(env, note);
  await revertAfterAFlakySave(m, el, net, storage);
  return { m, storage, note };
}

check('🗃️: העברה לארכיון בזמן ששמירה קודמת עוד יכולה לנחות — הפתק יורד מהלוח, והטיוטה נשארת לעמוד הארכיון', async () => {
  // אין מה לחכות לו, והפתק יורד צמוד לתשובה. בעמוד הארכיון הוא יוצג, ושם הטיוטה תזהה את "גוף B" אם תנחת.
  const id = 'a1a1a1a1a1a1a1a1a1a1a1c4';
  const { env, net, storage } = sandboxWithAFlakySave((req) => (req.url.endsWith('/archive')
    ? [200, { ok: true, already_archived: false, threads_resolved: 0 }] : [200, { ok: true }]));
  const { m, el } = await boardNoteFor(env, { id, title: 'שם', content: 'גוף', updated_at: 'T0', board_id: 'arch' });
  try {
    await revertAfterAFlakySave(m, el, net, storage);
    await m._archiveNote(el);
    eq(m.notes.has(id), false, 'בקרה: הפתק ירד מהלוח');
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'נשארה טיוטה');
    eq(drafts[0].draft.local.content, 'גוף', 'עם מה שהמשתמש החזיר');
  } finally { stopSaveTimers(m); }
});

/** הפתק נפתח שוב מעל העמוד — ו"גוף B" נחתה בינתיים. ``offered`` — מה שרצועת הטיוטה מציעה לשמור (``null`` בלי רצועה). */
function reopenAfterTheSaveLanded(m, note) {
  const el = m.openOverlayNote(Object.assign({ title: 'שם', color: 'yellow', size: { width: 300, height: 240 } },
    note, { content: 'גוף B', updated_at: 'T1' }));
  const entry = m.notes.get(note.id);
  const held = entry.heldDraft || null;
  return { screen: el.querySelector('.sticky-note-content').value, notice: !!entry.remote,
           queued: (m._pending.get(note.id) || {}).content,
           offered: held ? JSON.parse(JSON.stringify(held.fields)) : null, conflict: !!(held && held.conflict) };
}

check('פתק מעל עמוד: סגירה בזמן ששמירה קודמת עוד יכולה לנחות משאירה טיוטה, והפתיחה הבאה מזהה את השמירה ההיא כשלנו', async () => {
  // הפתק יורד מהמנהל, ואיתו הזיכרון של "גוף B". עד נובמבר 2026 לא נשאר שום דבר: כש"גוף B" נחתה, הפתיחה הבאה הציגה אותה,
  // ומה שהמשתמש החזיר אבד. זה אותו כלל של ההסתרה (``_persistDraftsThatWontSurviveClose``). בפתיחה הבאה הרצועה מציעה את מה
  // שהמשתמש החזיר — בלי להציב אותו בתיבה ובלי לשלוח אותו.
  const { m, storage, note } = await archivedNoteAfterARevert('a1a1a1a1a1a1a1a1a1a1a1c1');
  try {
    await m.closeOverlayNote();
    eq(m.notes.has(note.id), false, 'בקרה: הפתק נסגר');
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'נשארה טיוטה');
    eq(drafts[0].draft.local.content, 'גוף', 'עם מה שהמשתמש החזיר');
    eq(drafts[0].draft.unconfirmed.some((s) => s.content === 'גוף B'), true, 'והיא זוכרת את "גוף B"');
    const next = reopenAfterTheSaveLanded(m, note);
    eq(next.screen, 'גוף B', 'הפתיחה הבאה, אחרי ש"גוף B" נחתה: התיבה מציגה את מה שהשרת מחזיק');
    eq(JSON.stringify(next.offered), JSON.stringify({ content: 'גוף' }), 'והרצועה מציעה את מה שהמשתמש החזיר');
    eq(next.conflict, false, '"גוף B" מזוהה כשלנו — הרצועה אינה אומרת שהפתק השתנה ממקום אחר');
    eq(next.notice, false, 'בלי "יש עדכון חדש"');
    eq(next.queued, undefined, 'ושום דבר לא נכנס לתור לבד');
  } finally { stopSaveTimers(m); }
});

check('פתק מעל עמוד: פתיחה של פתק אחר במקומו, בזמן ששמירה קודמת עוד יכולה לנחות, משאירה טיוטה', async () => {
  // אותו כלל של הסגירה — ``_dropOpenOverlay`` מוריד את הפתק הפתוח בלי לשאול.
  const { m, storage, note } = await archivedNoteAfterARevert('a1a1a1a1a1a1a1a1a1a1a1c2');
  try {
    m.openOverlayNote({ id: 'a1a1a1a1a1a1a1a1a1a1a1c3', title: 'אחר', content: 'אחר', color: 'yellow', updated_at: 'T0',
                        archived_at: '2026-11-28T10:00:00+00:00', size: { width: 300, height: 240 } });
    eq(m.notes.has(note.id), false, 'בקרה: הפתק הקודם ירד');
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'נשארה טיוטה שלו');
    eq(drafts[0].draft.local.content, 'גוף', 'עם מה שהמשתמש החזיר');
  } finally { stopSaveTimers(m); }
});

check('דגימה שמראה שהפתק עזב, בזמן ששמירה קודמת שלו עוד יכולה לנחות — הוא יורד, והטיוטה נשארת למקום שבו הוא מוצג', async () => {
  // הפתק עבר לארכיון ממקום אחר. בעמוד הארכיון הוא יוצג, ושם הטיוטה תזהה את "בסיס B" אם תנחת.
  const { mgr, storage, n } = await revertConfirmedAfterAFailedSave('rm1-file', 'T0');
  try {
    eq(mgr._unconfirmedMayLand(n.entry), true, 'בקרה: "בסיס B" עוד יכולה לנחות');
    mgr._applyFetchedNote(DRAFT_ID, { ok: true, status: 200, seq: mgr._nextReadSeq(),
      note: SRV(DRAFT_ID, 'בסיס', 'T0', { archived_at: '2026-11-28T10:00:00+00:00' }) });
    eq(mgr.notes.has(DRAFT_ID), false, 'בקרה: הפתק ירד');
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'נשארה טיוטה');
    eq(drafts[0].draft.unconfirmed.some((s) => s.content === 'בסיס B'), true, 'והיא זוכרת את "בסיס B"');
  } finally { cleanupMgr(mgr); }
});

check('פתק מעל עמוד: סגירה בלי שמירה שעוד יכולה לנחות אינה משאירה טיוטה (בקרה)', async () => {
  const { env, storage } = sandboxWithAFlakySave();
  const note = { id: 'a1a1a1a1a1a1a1a1a1a1a1c6', content: 'גוף', updated_at: 'T0', archived_at: '2026-11-28T10:00:00+00:00' };
  const { m } = await openArchive(env, note);
  try {
    await m.closeOverlayNote();
    eq(m.notes.has(note.id), false, 'בקרה: הפתק נסגר');
    eq(draftsOf(storage).length, 0, 'בלי טיוטה');
  } finally { stopSaveTimers(m); }
});

check('פתק מעל עמוד שהשרת ענה בשמירה שאינו קיים — הסגירה אינה משאירה טיוטה, גם כששמירה קודמת שלו לא אושרה (בקרה)', async () => {
  // לשמירה אין לאן לנחות (``entry.serverGone``), ואף טעינה לא תמצא את הטיוטה.
  let gone = false;
  const env = archiveSandbox((req) => {
    if (req.method === 'PUT') {
      if (!gone) throw new TypeError('Failed to fetch');
      return [404, { ok: false, error: 'not_found' }];
    }
    return [200, { ok: true }];
  });
  const storage = withDraftStorage(env);
  const note = { id: 'a1a1a1a1a1a1a1a1a1a1a1c7', content: 'גוף', updated_at: 'T0', archived_at: '2026-11-28T10:00:00+00:00' };
  const { m, el } = await openArchive(env, note);
  try {
    editNote(m, el, 'גוף B');
    await m._flushFor(el);
    gone = true;
    editNote(m, el, 'גוף');
    await m._flushFor(el);
    stopSaveTimers(m);
    const entry = m.notes.get(note.id);
    eq(!!(entry && entry.serverGone), true, 'בקרה: השרת ענה שהפתק אינו קיים');
    eq(m._unconfirmedMayLand(entry), true, 'בקרה: "גוף B" עדיין בזיכרון');
    await m.closeOverlayNote();
    eq(m.notes.has(note.id), false, 'בקרה: הפתק נסגר');
    eq(draftsOf(storage).length, 0, 'בלי טיוטה');
  } finally { stopSaveTimers(m); }
});

check('פתק שהמזהה שלו לא ניתן בשרת יורד בלי טיוטה, גם כששמירה קודמת שלו לא אושרה — אף שחזור לא ימצא אותה (בקרה)', async () => {
  // השחזור מחפש טיוטה רק לפתק שהשרת נתן לו מזהה (``_restoreHeldDraft``), ולכן טיוטה כזו הייתה נשארת באחסון לתמיד.
  const { m, storage, note } = await archivedNoteAfterARevert('unsaved-c8');
  try {
    await m.closeOverlayNote();
    eq(m.notes.has(note.id), false, 'בקרה: הפתק נסגר');
    eq(draftsOf(storage).length, 0, 'בלי טיוטה');
  } finally { stopSaveTimers(m); }
});

check('פתק שהשרת ענה שאינו קיים יורד בלי טיוטה, גם כששמירה קודמת שלו לא אושרה (בקרה)', async () => {
  // לשמירה אין לאן לנחות, ואף טעינה לא תמצא את הטיוטה — היא הייתה נשארת באחסון לתמיד.
  const { mgr, storage } = await revertConfirmedAfterAFailedSave('rm2-file', 'T0');
  try {
    mgr._applyFetchedNote(DRAFT_ID, { ok: false, status: 404, note: null, seq: mgr._nextReadSeq() });
    eq(mgr.notes.has(DRAFT_ID), false, 'בקרה: הפתק ירד');
    eq(draftsOf(storage).length, 0, 'בלי טיוטה');
  } finally { cleanupMgr(mgr); }
});

check('סגירת לשונית: טיוטה עם טקסט שהמשתמש החזיר נשארת אחרי אישור שלא הזיז את האסימון, וגם בהסתרה שאחריו', async () => {
  // "בסיס B" נכשלה ברשת (אולי השרת עוד יכתוב אותה), המשתמש החזיר את הטקסט והסתיר את הלשונית — נכתבה טיוטה. ההחזרה
  // אושרה בלי שהשרת שינה משהו, ולכן "בסיס B" עוד יכולה לנחות. עד התיקון האישור מחק את הטיוטה, וגם ההסתרה הבאה —
  // הסימון של השמירה שנכשלה כבר נוקה — ואם "בסיס B" נחתה אחרי הסגירה, הטעינה הבאה הציגה אותה.
  const { mgr, calls, storage } = keepaliveSandbox('ka32-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.ta.value = 'בסיס B';
    const first = mgr._sendUpdate(DRAFT_ID, { content: 'בסיס B' }, 0);
    calls[0].fail();
    await first;
    mgr._saveDebounced.cancel();
    n.ta.value = 'בסיס';
    mgr._pending.set(DRAFT_ID, { content: 'בסיס' });
    mgr._flushPendingKeepalive();
    const revert = mgr._inFlight.get(DRAFT_ID).promise;
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 1, 'בקרת שפיות: ההסתרה כתבה טיוטה');
    calls[calls.length - 1].release(200, { ok: true, updated_at: 'T0' });
    await revert;
    eq(draftsOf(storage).length, 1, 'ההחזרה אושרה בלי שהאסימון זז — הטיוטה נשארה');
    mgr._flushPendingKeepalive();
    mgr._persistDraftsThatWontSurviveClose();
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'וגם ההסתרה הבאה השאירה אותה');
    eq(drafts[0].draft.local.content, 'בסיס', 'עם מה שהמשתמש החזיר');
  } finally { cleanupMgr(mgr); }
  const next = restoreOnNextLoad('ka32-file', storage, 'בסיס B', 'T1');
  expectOffer(next, 'בסיס B', { content: 'בסיס' }, 'הטעינה הבאה, אחרי ש"בסיס B" נחתה');
  eq(next.conflict, false, '"בסיס B" מזוהה כשלנו — הרצועה אינה אומרת שהפתק השתנה ממקום אחר');
});

check('סגירת לשונית: טקסט שיוצא ב-keepalive נשמר כטיוטה כששמירה קודמת עוד יכולה לנחות — היא יכולה לחסום אותו', async () => {
  // "בסיס B" נכשלה ברשת, ההחזרה אושרה בלי שהאסימון זז (הסימון של הכשל נוקה), ואז הוקלד "בסיס C" והלשונית הוסתרה.
  // "בסיס C" יוצאת עם האסימון של הבסיס. אם "בסיס B" נוחתת קודם, האסימון זז ו"בסיס C" נדחית ב-409 אחרי שהעמוד נסגר —
  // ולכן היא אינה "בדרך". עד התיקון לא נכתבה טיוטה, והטעינה הבאה הציגה את "בסיס B".
  const { mgr, calls, storage, n } = await revertConfirmedAfterAFailedSave('ka42-file', 'T0');
  try {
    n.ta.value = 'בסיס C';
    mgr._pending.set(DRAFT_ID, { content: 'בסיס C' });
    mgr._flushPendingKeepalive();
    eq(calls[calls.length - 1].opts.keepalive, true, 'בקרה: "בסיס C" יצאה ב-keepalive');
    mgr._persistDraftsThatWontSurviveClose();
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'נכתבה טיוטה');
    eq(drafts[0].draft.local.content, 'בסיס C', 'עם מה שבמסך');
  } finally { cleanupMgr(mgr); }
  const next = restoreOnNextLoad('ka42-file', storage, 'בסיס B', 'T1');
  expectOffer(next, 'בסיס B', { content: 'בסיס C' }, 'הטעינה הבאה, אחרי ש"בסיס B" נחתה ו"בסיס C" נדחתה');
  eq(next.conflict, false, '"בסיס B" מזוהה כשלנו — הרצועה אינה אומרת שהפתק השתנה ממקום אחר');
});

check('אישור שלא הזיז את האסימון כותב מחדש את טיוטת הסגירה כששמירה קודמת עוד יכולה לנחות — ולא משאיר בה טקסט ישן', async () => {
  // "בסיס B" נכשלה ברשת; הוקלד "בסיס C", הלשונית הוסתרה (נכתבה טיוטה עם "בסיס C"), ו"בסיס C" נכשלה גם היא. המשתמש
  // החזיר את הטקסט, וההחזרה אושרה בלי שהאסימון זז. הטיוטה נשארת, כי "בסיס B" עוד יכולה לנחות — אבל עד התיקון היא
  // נשארה עם "בסיס C", והטעינה הבאה החזירה את הטקסט שהמשתמש מחק ושלחה אותו לשמירה, בלי שאלה.
  const { mgr, calls, storage } = keepaliveSandbox('ka43-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.ta.value = 'בסיס B';
    const first = mgr._sendUpdate(DRAFT_ID, { content: 'בסיס B' }, 0);
    calls[0].fail();
    await first;
    mgr._saveDebounced.cancel();
    n.ta.value = 'בסיס C';
    mgr._pending.set(DRAFT_ID, { content: 'בסיס C' });
    mgr._flushPendingKeepalive();
    const second = mgr._inFlight.get(DRAFT_ID).promise;
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).map((d) => d.draft.local.content).join(), 'בסיס C', 'בקרה: ההסתרה כתבה טיוטה עם "בסיס C"');
    calls[calls.length - 1].fail();
    await second;
    mgr._saveDebounced.cancel();
    n.ta.value = 'בסיס';
    mgr._pending.delete(DRAFT_ID);
    const third = mgr._sendUpdate(DRAFT_ID, { content: 'בסיס' }, 0);
    calls[calls.length - 1].release(200, { ok: true, updated_at: 'T0' });
    await third;
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'הטיוטה נשארת — "בסיס B" עוד יכולה לנחות');
    eq(drafts[0].draft.local.content, 'בסיס', 'עם מה שבמסך עכשיו');
  } finally { cleanupMgr(mgr); }
  const next = restoreOnNextLoad('ka43-file', storage, 'בסיס', 'T0');
  eq(next.screen, 'בסיס', 'הטעינה הבאה: מה שהמשתמש החזיר, ולא "בסיס C"');
  eq(next.queued, null, 'ושום דבר לא נשלח');
});

check('טיוטה שנשארת באחסון בלי רצועה: שמירה שהיא זכרה ונוחתת בעמוד פתוח מוצגת כעדכון, והטעינה הבאה מציעה את ההחזרה', () => {
  // **מגבלה ידועה של התיקון מדצמבר 2026.** העמוד אינו מאמץ את השמירות שהטיוטה זכרה (שמירה כזו שנוחתת הייתה שולחת מעליה
  // את מה שבתיבה, בלי לשאול), ולכן "בסיס B" שנוחתת בעמוד פתוח נראית לו כעדכון ממקום אחר, ומוצגת. הטיוטה נשארת באחסון,
  // והטעינה הבאה מזהה את "בסיס B" כשלנו ומציעה לשמור את מה שהמשתמש החזיר.
  const { mgr, calls, storage, n, notices } = restoreAfterARevert('ka26-file', 'בסיס', 'T0');
  try {
    mgr._onSaveConfirmed(DRAFT_ID, { position: { x: 10, y: 20 } }, 'T0', null);
    eq(draftsOf(storage).length, 1, 'הטיוטה נשארה אחרי אישור של הזזה');
    mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס B', title: '', updated_at: 'T1' }, 'poll');
    eq(n.ta.value, 'בסיס B', 'בעמוד הפתוח "בסיס B" מוצגת');
    eq(mgr._pending.has(DRAFT_ID), false, 'ושום דבר לא נשלח מעליה לבד');
    eq(calls.length, 0, 'בלי בקשה');
    eq(JSON.stringify(notices), '[]', 'ובלי התראה — בתיבה לא היה שינוי מקומי');
    eq(draftsOf(storage).length, 1, 'הטיוטה עדיין באחסון');
  } finally { cleanupMgr(mgr); }
  const next = restoreOnNextLoad('ka26-file', storage, 'בסיס B', 'T1');
  expectOffer(next, 'בסיס B', { content: 'בסיס' }, 'הטעינה הבאה');
  eq(next.conflict, false, '"בסיס B" מזוהה כשלנו');
});

check('טיוטה שנמצאה: שמירה שהיא זכרה נחתה לפני הקריאה — הרצועה מציעה את מה שהמשתמש החזיר, ואינה קוראת לזה שינוי ממקום אחר', () => {
  const { mgr, calls, n, notices } = restoreAfterARevert('ka24-file', 'בסיס B', 'T1');
  try {
    const held = n.entry.heldDraft;
    eq(n.ta.value, 'בסיס B', 'התיבה מציגה את מה שהשרת מחזיק');
    eq(JSON.stringify(held && held.fields), JSON.stringify({ content: 'בסיס' }), 'הרצועה מציעה את מה שהמשתמש החזיר');
    eq(held.conflict, false, '"בסיס B" היא שמירה שלנו — לא שינוי ממקום אחר');
    eq(mgr._pending.has(DRAFT_ID), false, 'שום דבר לא נכנס לתור לבד');
    eq(calls.length, 0, 'ושום בקשה לא יצאה');
    eq(JSON.stringify(notices), '[]', 'בלי "יש עדכון חדש"');
  } finally { cleanupMgr(mgr); }
});

check('טיוטה שנשארת באחסון בלי רצועה: אחרי עריכה ממקום אחר השמירה שהיא זכרה כבר לא תנחת — והטעינה הבאה מוציאה אותה', () => {
  // העריכה הזיזה את האסימון בשרת, ולכן "בסיס B" (עם האסימון הישן) תידחה ב-409. בעמוד הפתוח העריכה מוצגת ושום דבר לא
  // נשלח מעליה; הטיוטה יוצאת בטעינה הבאה, שבודקת אותה מול האסימון שבשרת — בלי רצועה, כי אין בה מה לשמור.
  const { mgr, storage, n, notices } = restoreAfterARevert('ka25-file', 'בסיס', 'T0');
  try {
    eq(draftsOf(storage).length, 1, 'בקרת שפיות: הטיוטה נשארה באחסון');
    mgr._reconcileServerNote({ id: DRAFT_ID, content: 'בסיס + ממכשיר אחר', title: '', updated_at: 'T5' }, 'poll');
    eq(n.ta.value, 'בסיס + ממכשיר אחר', 'העריכה מהמכשיר האחר במסך — לא נגעו בו מקומית');
    eq(mgr._pending.has(DRAFT_ID), false, 'שום דבר לא נשלח מעליה');
    eq(JSON.stringify(notices), '[]', 'בלי התראה');
  } finally { cleanupMgr(mgr); }
  const next = restoreOnNextLoad('ka25-file', storage, 'בסיס + ממכשיר אחר', 'T5');
  eq(next.offered, null, 'הטעינה הבאה: אין על מה להחליט');
  eq(next.screen, 'בסיס + ממכשיר אחר', 'התיבה מציגה את מה שהשרת מחזיק');
  eq(next.sent, 0, 'ושום בקשה לא יצאה');
  eq(draftsOf(storage).length, 0, 'והטיוטה יצאה — השמירה שהיא זכרה נשאה אסימון שכבר זז');
});

/** טיוטה עם בסיס ותוכן משלה (גוף ושם) — לבדיקות שבודקות את ההכרעה שדה-שדה. */
function seedDraftOf(storage, base, local) {
  const ts = Date.now();
  storage.set(EARLIER_TAB_KEY, JSON.stringify({
    v: 1, ts, at: ts, base: { content: base.content, title: base.title, updated_at: 'T0' }, local, unconfirmed: [],
  }));
}

check('טיוטה שנמצאה: הרצועה מציעה בדיוק את מה ששמירה שלה הייתה משנה — שדה-שדה, מול מה שהשרת מחזיק', () => {
  const base = { content: 'גוף', title: 'שם' };
  // [תיאור, מה שבטיוטה, מה שהשרת מחזיק, מה מוצע (null — בלי רצועה), האם הפתק השתנה ממקום אחר]
  const cases = [
    ['הטיוטה שינתה גוף, השרת לא השתנה', { content: 'גוף חדש', title: 'שם' }, base, { content: 'גוף חדש' }, false],
    ['הטיוטה שינתה שם בלבד', { content: 'גוף', title: 'שם חדש' }, base, { title: 'שם חדש' }, false],
    ['הטיוטה שינתה גוף ושם, והגוף השתנה גם בשרת', { content: 'גוף חדש', title: 'שם חדש' },
      { content: 'גוף ממקום אחר', title: 'שם' }, { content: 'גוף חדש', title: 'שם חדש' }, true],
    ['הטיוטה שינתה גוף, ובשרת השתנה רק השם — השם הולך אחרי השרת', { content: 'גוף חדש', title: 'שם' },
      { content: 'גוף', title: 'שם ממקום אחר' }, { content: 'גוף חדש' }, false],
    ['הטיוטה ריקה, ובשרת יש תוכן', { content: '', title: 'שם' }, base, { content: '' }, false],
    ['השרת כבר מחזיק את מה שבטיוטה', { content: 'גוף חדש', title: 'שם חדש' }, { content: 'גוף חדש', title: 'שם חדש' }, null, false],
    ['ההבדל היחיד הוא סוג ירידת השורה', { content: 'א\nב', title: 'שם' }, { content: 'א\r\nב', title: 'שם' }, null, false],
  ];
  cases.forEach(([what, local, server, offered, conflict], i) => {
    const storage = new Map();
    seedDraftOf(storage, i === 6 ? { content: 'א\r\nב', title: 'שם' } : base, local);
    const { mgr, calls } = keepaliveSandbox(`ev-${i}-file`, { storage });
    const n = liveNoteOn(mgr, DRAFT_ID, server.content, 'T1');
    try {
      mgr._restoreHeldDraft(n.entry, { id: DRAFT_ID, content: server.content, title: server.title, updated_at: 'T1' });
      const held = n.entry.heldDraft || null;
      eq(JSON.stringify(held ? held.fields : null), JSON.stringify(offered), `${what}: מה שמוצע`);
      eq(!!(held && held.conflict), conflict, `${what}: האם הפתק השתנה ממקום אחר`);
      eq(n.ta.value, server.content, `${what}: התיבה מציגה את מה שהשרת מחזיק`);
      eq(calls.length, 0, `${what}: שום דבר לא נשלח`);
      eq(draftsOf(storage).length, offered ? 1 : 0, `${what}: הטיוטה באחסון רק כשיש על מה להחליט`);
    } finally { cleanupMgr(mgr); }
  });
});

check('פתק שטיוטה מחכה בו אינו שולח כלום — המשפך, השליחה הבודדת, ההסתרה והשמירה המרוכזת — ושאר הפתקים יוצאים כרגיל', async () => {
  // הכרעת המשתמש: העצירה נאכפת גם ברגע האחרון לפני שליחה. טיימר שכבר רץ ו-batch שכבר נבנה אינם שולחים את הפתק שממתין.
  const { mgr, calls, storage, n } = showSeededDraft('gate1-file', 'בסיס + טיוטה');
  liveNoteOn(mgr, 'gate-other', 'אחר', 'T0');
  const seeded = storage.get(EARLIER_TAB_KEY);
  try {
    // המשפך: טקסט אינו נכנס לתור של פתק שממתין; הזזה כן.
    mgr._queueSave(n.el, { content: 'טקסט זר' });
    eq(mgr._pending.has(DRAFT_ID), false, 'טקסט לא נכנס לתור');
    mgr._queueSave(n.el, { title: 'שם זר', position: { x: 5, y: 6 } });
    eq(JSON.stringify(mgr._pending.get(DRAFT_ID)), JSON.stringify({ position: { x: 5, y: 6 } }), 'ההזזה נכנסה, בלי השם');
    mgr._saveDebounced.cancel();
    // מטען עם טקסט שכבר בתור — כמו מטען שנכנס לפני שהפתק נעצר, עם טיימר שכבר רץ.
    mgr._pending.set(DRAFT_ID, { content: 'טקסט זר', position: { x: 5, y: 6 } });
    // בלי ``await`` על השליחה עצמה: אם היא יוצאת, התשובה שלה מוחזקת — והבדיקה הייתה נתקעת במקום להיכשל.
    let stopped = null;
    mgr._sendUpdate(DRAFT_ID, { content: 'טקסט זר' }, 0).then((sent) => { stopped = sent; });
    await tick();
    eq(stopped, false, 'השליחה הבודדת נעצרה ברגע האחרון');
    mgr._saveDebounced.cancel();
    eq(calls.length, 0, 'בלי בקשה');
    eq(JSON.stringify(n.entry.unconfirmed), '[]', 'ובלי לרשום שמירה שלא יצאה');
    // ההסתרה: רק הפתק האחר יוצא.
    mgr._pending.set('gate-other', { content: 'אחר + שלי' });
    n.ta.value = 'טקסט זר';
    hideTab(mgr);
    eq(calls.length, 1, 'ההסתרה שלחה בקשה אחת');
    eq(calls[0].url, '/api/sticky-notes/note/gate-other', 'של הפתק האחר');
    eq(storage.get(EARLIER_TAB_KEY), seeded, 'ולא כתבה מעל הטיוטה שמחכה');
    eq(draftsOf(storage).filter((d) => d.key.includes(DRAFT_ID)).length, 1, 'ולא כתבה לו טיוטה נוספת ממה שבתיבה');
    const hidden = mgr._inFlight.get('gate-other').promise;
    calls[0].release(200, { ok: true, updated_at: 'T1' });
    await hidden;
    mgr._saveDebounced.cancel();
    // גם הפירוק של המנהל (מעבר קובץ) אינו כותב טיוטה מהתיבה של פתק שממתין.
    mgr._persistHeldDrafts();
    eq(storage.get(EARLIER_TAB_KEY), seeded, 'גם הפירוק לא כתב מעליה');
    eq(draftsOf(storage).filter((d) => d.key.includes(DRAFT_ID)).length, 1, 'ולא כתב טיוטה נוספת');
    // השמירה המרוכזת: הפתק שממתין נשאר בתור, והאחר יוצא.
    mgr._pending.set('gate-other', { content: 'אחר + עוד' });
    const run = mgr._performSaveBatch();
    eq(calls.length, 2, 'בקשה מרוכזת אחת');
    eq(calls[1].url, '/api/sticky-notes/batch', 'בקרה: המסלול המרוכז');
    eq(JSON.stringify(JSON.parse(calls[1].opts.body).updates.map((u) => u.id)), JSON.stringify(['gate-other']), 'רק הפתק האחר בה');
    calls[1].release(200, { ok: true, results: [{ id: 'gate-other', ok: true, updated_at: 'T2' }] });
    await run;
    mgr._saveDebounced.cancel();
    eq(mgr._pending.has(DRAFT_ID), true, 'והמטען של הפתק שממתין עדיין בתור');
    eq(mgr._hasHeldLocalEdits(), true, 'סגירה עכשיו הייתה מאבדת את ההזזה — הדפדפן שואל');
    eq(n.entry.heldDraft !== null && n.ta.readOnly === true, true, 'והעצירה לא שוחררה');
  } finally { cleanupMgr(mgr); }
});

check('שמירה מרוכזת שכבר נבנתה אינה שולחת פתק שנעצר בינתיים — הוא יוצא מהבקשה, והשאר יוצאים', async () => {
  // הבנייה והשליחה רצות היום ברצף אחד, ולכן אין בעמוד אמיתי רגע שבו פתק נעצר ביניהן. הבדיקה יוצרת אותו: הפתק נעצר
  // בזמן שהמטענים נבנים (``_withToken``), כלומר אחרי הסינון הראשון. השער שלפני הבקשה מוציא אותו ממנה.
  const { mgr, calls } = keepaliveSandbox('gate2-file');
  const late = liveNoteOn(mgr, 'gate-late', 'מאוחר', 'T0');
  liveNoteOn(mgr, 'gate-other', 'אחר', 'T0');
  try {
    mgr._pending.set('gate-late', { content: 'מאוחר + טקסט' });
    mgr._pending.set('gate-other', { content: 'אחר + שלי' });
    const withToken = mgr._withToken.bind(mgr);
    mgr._withToken = (id, data) => {
      if (id === 'gate-late') late.entry.heldDraft = { key: 'k', raw: 'r', draft: null, fields: {}, fresh: true, conflict: false, saving: false, status: null };
      return withToken(id, data);
    };
    const run = mgr._performSaveBatch();
    eq(calls.length, 1, 'בקשה אחת');
    eq(JSON.stringify(JSON.parse(calls[0].opts.body).updates.map((u) => u.id)), JSON.stringify(['gate-other']),
       'הפתק שנעצר אחרי שהמטען שלו נבנה אינו בבקשה');
    eq(JSON.stringify(late.entry.unconfirmed), '[]', 'והשמירה שלו, שלא יצאה, אינה רשומה כ"עוד לא אושרה"');
    eq(JSON.stringify(mgr._pending.get('gate-late')), JSON.stringify({ content: 'מאוחר + טקסט' }), 'המטען שלו נשאר בתור');
    eq(mgr._inFlight.has('gate-late'), false, 'והוא אינו רשום כשמירה באוויר');
    calls[0].release(200, { ok: true, results: [{ id: 'gate-other', ok: true, updated_at: 'T1' }] });
    await run;
  } finally { cleanupMgr(mgr); }
});

check('אחרי ההחלטה על הטיוטה: הזזה שחיכתה בתור יוצאת, וטקסט שהגיע לתור בזמן ההמתנה אינו יוצא', async () => {
  for (const decision of ['discard', 'save']) {
    const { mgr, calls, server, n, held } = showSeededDraft(`gate3-${decision}-file`, 'בסיס + טיוטה');
    try {
      mgr._pending.set(DRAFT_ID, { content: 'טקסט זר', title: 'שם זר', position: { x: 5, y: 6 } });
      clickDraftButton(n, decision);
      if (decision === 'save') {
        eq(sentContent(calls[0]), 'בסיס + טיוטה', 'שמירה: נשלחה הטיוטה שהוצגה');
        eq(JSON.parse(calls[0].opts.body).position, undefined, 'שמירה: בלי המטען שחיכה בתור — רק מה שהוצג');
        server.note = SRV(DRAFT_ID, 'בסיס + טיוטה', 'T1');
        calls[0].release(200, { ok: true, updated_at: 'T1' });
        await draftSaveSettled(held);
      }
      mgr._saveDebounced.cancel();
      eq(n.entry.heldDraft, null, `${decision}: בקרה — הפתק השתחרר`);
      eq(JSON.stringify(mgr._pending.get(DRAFT_ID)), JSON.stringify({ position: { x: 5, y: 6 } }),
         `${decision}: בתור נשארה רק ההזזה — הטקסט שהגיע בזמן ההמתנה יצא ממנו`);
      const before = calls.length;
      const run = mgr._performSaveBatch();
      eq(calls.length, before + 1, `${decision}: ההזזה יוצאת`);
      const sent = JSON.parse(calls[before].opts.body).updates[0];
      eq(JSON.stringify(sent.position), JSON.stringify({ x: 5, y: 6 }), `${decision}: עם המיקום`);
      eq('content' in sent || 'content_b64' in sent || 'title' in sent, false, `${decision}: ובלי טקסט`);
      calls[before].release(200, { ok: true, results: [{ id: DRAFT_ID, ok: true, updated_at: 'T2' }] });
      await run;
    } finally { cleanupMgr(mgr); }
  }
});

check('פתק שטיוטה מחכה בו נעול: התיבה, שדה השם, כלי MD, ביטול וסימון משימה אינם משנים אותו', async () => {
  const { mgr, calls, n } = showSeededDraft('lock1-file', 'בסיס + טיוטה');
  try {
    eq(n.ta.readOnly, true, 'התיבה נעולה');
    mgr._setTitleEditing(n.el, true);
    eq(!!n.entry.titleEditing, false, 'עריכת השם אינה נפתחת');
    eq(mgr._applyMdTool(n.el, mgr._mdTools().find((t) => t.id === 'link')), false, 'כלי MD אינו כותב לתיבה');
    mgr._pushUndo(n.el, 'משהו לביטול');
    mgr._undoLastChange(n.el);
    eq(n.ta.value, 'בסיס', 'ביטול אינו כותב לתיבה');
    const box = new FakeEl('input');
    box.type = 'checkbox'; box.checked = true; box.dataset.taskIndex = '0';
    // בלי ``await``: סימון שיוצא לשרת מחכה לתשובה מוחזקת, והבדיקה הייתה נתקעת במקום להיכשל.
    mgr._onTaskToggle(n.el, box);
    await tick();
    eq(box.checked, false, 'סימון משימה חוזר');
    eq(calls.length, 0, 'ושום בקשה לא יצאה');
    eq(mgr._isSaveHeld(DRAFT_ID), true, 'בקרה: הפתק מוחזק');
    eq(mgr._heldReason(DRAFT_ID), 'draft', 'והסיבה שנאמרת למשתמש היא הטיוטה');
  } finally { cleanupMgr(mgr); }
});

check('הדגימה מושכת פתק שהטיוטה שלו הוצגה מהקאש, גם כשהאסימון שלו לא זז — הקריאה שלה היא שמכריעה', async () => {
  // כשהרשימה מהשרת נכשלה בטעינה, הדגימה היא הקריאה הטרייה הראשונה. האסימון שבדגימה שווה למה שהקאש זכר, ולכן לפי
  // האסימון לבדו "אין מה למשוך" — והטיוטה הייתה נשארת בלי "שמור טיוטה" עד שמשהו ישתנה בשרת.
  const storage = new Map();
  seedDraft(storage, 'בסיס + טיוטה', []);
  const { mgr, server, n } = restoreFromCache('poll-draft-file', storage);
  try {
    const held = n.entry.heldDraft;
    server.note = SRV(DRAFT_ID, 'בסיס', 'T0');
    await mgr._applyVersions([{ id: DRAFT_ID, updated_at: 'T0', color: '#ffffcc' }], { isCurrent: () => true });
    eq(server.reads, 1, 'הדגימה קראה את הפתק');
    eq(n.entry.heldDraft, held, 'אותה טיוטה עדיין מחכה');
    eq(held.fresh, true, 'ועכשיו היא נבדקה מול השרת');
    eq(clickDraftButton(n, 'save'), true, 'ו"שמור טיוטה" פעיל');
    // ואחרי שנבדקה — דגימה עם אותו אסימון כבר אינה מושכת אותו שוב.
    await mgr._applyVersions([{ id: DRAFT_ID, updated_at: 'T0', color: '#ffffcc' }], { isCurrent: () => true });
    eq(server.reads, 1, 'דגימה נוספת, בלי שינוי בשרת, לא קראה שוב');
  } finally { cleanupMgr(mgr); }
});

check('מחיקת פתק שהטיוטה שלו השתנתה באחסון מאז שהוצגה משאירה את מה שהמשתמש לא ראה', () => {
  // לשונית אחרת, שעדיין פתוחה, כתבה תחת אותו מפתח גרסה חדשה. המחיקה כאן מוציאה רק את מה שהוצג כאן.
  const { mgr, storage, n } = showSeededDraft('rm-draft-changed-file', 'בסיס + טיוטה');
  try {
    const newer = JSON.parse(storage.get(EARLIER_TAB_KEY));
    newer.local.content = 'בסיס + גרסה שהמשתמש לא ראה';
    storage.set(EARLIER_TAB_KEY, JSON.stringify(newer));
    mgr._removeNoteLocally(n.el);
    eq(JSON.stringify(draftsOf(storage).map((d) => d.draft.local.content)), JSON.stringify(['בסיס + גרסה שהמשתמש לא ראה']),
       'הגרסה שנכתבה בינתיים נשארה');
  } finally { cleanupMgr(mgr); }
});

check('מחיקת פתק מוציאה את הטיוטה שחיכתה בו; פתק שרק ירד מהמסך ועדיין קיים בשרת משאיר אותה', () => {
  for (const stillOnServer of [false, true]) {
    const { mgr, storage, n } = showSeededDraft(`rm-draft-${stillOnServer}-file`, 'בסיס + טיוטה');
    try {
      n.ta.value = 'טקסט זר';
      mgr._removeNoteLocally(n.el, stillOnServer ? { stillOnServer: true } : undefined);
      eq(mgr.notes.has(DRAFT_ID), false, 'בקרה: הפתק ירד מהמנהל');
      const drafts = draftsOf(storage);
      eq(drafts.length, stillOnServer ? 1 : 0, stillOnServer ? 'הפתק עדיין קיים — הטיוטה נשארת, ותוצג כשהוא יוצג'
        : 'הפתק נמחק — הטיוטה שהוצגה יוצאת איתו');
      if (stillOnServer) eq(drafts[0].draft.local.content, 'בסיס + טיוטה', 'כמו שהייתה — לא נכתבה מחדש ממה שבתיבה');
    } finally { cleanupMgr(mgr); }
  }
});

check('סגירת לשונית: פתק שהשמירה האחרונה שלו נכשלה נשמר כטיוטה, גם כשהטקסט יוצא ב-keepalive', async () => {
  // בלי רשת, שמירת keepalive שיוצאת בהסתרה תיכשל אחרי שהעמוד נסגר — ובלי טיוטה הטקסט לא נמצא בשום מקום.
  const { mgr, calls, storage } = keepaliveSandbox('ka11-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  try {
    n.ta.value = 'בסיס + בלי רשת';
    const sending = mgr._sendUpdate(DRAFT_ID, { content: 'בסיס + בלי רשת' }, 0);
    calls[0].fail();
    await sending;
    eq(n.el.classList.contains('has-save-error'), true, 'בקרת שפיות: הפתק מסומן כשמירה שנכשלה');
    mgr._flushPendingKeepalive();
    eq(calls[calls.length - 1].opts.keepalive, true, 'בקרת שפיות: ההסתרה שלחה את הטקסט ב-keepalive');
    mgr._persistDraftsThatWontSurviveClose();
    const drafts = draftsOf(storage);
    eq(drafts.length, 1, 'הטקסט נשמר כטיוטה');
    eq(drafts[0].draft.local.content, 'בסיס + בלי רשת', 'מה שבמסך');
  } finally { cleanupMgr(mgr); }
});

check('מחיקת פתק: טיוטת הסגירה שלו יוצאת מהאחסון', async () => {
  // פתק שנמחק לא מוצג שוב, ולכן אף טעינה לא מגיעה לטיוטה שלו — היא הייתה נשארת באחסון לתמיד.
  const { mgr, storage, sb } = keepaliveSandbox('ka12-file');
  const n = liveNoteOn(mgr, DRAFT_ID, 'בסיס', 'T0');
  const saves = sb.fetch;
  sb.fetch = (url, opts) => ((opts && opts.method === 'DELETE')
    ? Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ ok: true }) })
    : saves(url, opts));
  try {
    n.ta.value = 'בסיס + טקסט שלא נשמר';
    mgr._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 1, 'נכתבה טיוטה בהסתרה');
    eq((await mgr._deleteNoteEl(n.el)).gone, true, 'השרת אישר את המחיקה');
    eq(draftsOf(storage).length, 0, 'הטיוטה יצאה עם הפתק');
  } finally { cleanupMgr(mgr); }
});

check('ההתראה מבטיחה ↶ רק לטקסט — שם שהשתנה אינו חוזר בביטול', () => {
  const n = liveNote('lv11', 'גוף', 'T0');
  n.entry.editing = true;
  try {
    n.titleInput.value = 'שם שלי';
    fileMgr._reconcileServerNote(SRV('lv11', 'גוף אחר', 'T1'), 'poll');
    const text = () => n.el.querySelector('.sticky-note-remote-text').textContent;
    eq(text().includes('↶'), false, 'רק השם השתנה — אין הבטחה לביטול');
    eq(text().includes('השם'), true, 'ואומרים מה יוחלף');
    n.ta.value = 'גוף + שלי';
    fileMgr._syncRemoteNotice(n.el);
    eq(text().includes('את הטקסט אפשר להחזיר עם ↶, את השם לא'), true, 'שניהם — ההבטחה מדויקת');
  } finally { n.titleInput.value = ''; cleanupLive('lv11'); }
});

check('סימון משימה: אחרי ריקון שהעלה התראה — התיבה חוזרת, ושום סימון לא נשלח', async () => {
  // ``_flushFor`` יכול לקבל 409 ולהעלות התראה. סימון שהיה נשלח אחריו היה רץ על גוף שהמשתמש לא ראה, ותשובת
  // השרת הייתה מחליפה את השינויים המוחזקים.
  const n = liveNote('lv12', '- [ ] משימה', 'T0');
  const box = new FakeEl('input');
  box.dataset.taskIndex = '0';
  box.checked = true;
  const realFlush = fileMgr._flushFor;
  const calls = [];
  fileMgr._flushFor = async () => { n.entry.remote = SRV('lv12', 'אחר', 'T1'); return false; };
  try {
    await withFetch(async (url) => { calls.push(String(url)); return okResponse(); }, () => fileMgr._onTaskToggle(n.el, box));
    eq(box.checked, false, 'התיבה חזרה');
    eq(calls.filter((u) => u.endsWith('/task')).length, 0, 'לא נשלח סימון');
  } finally {
    fileMgr._flushFor = realFlush;
    n.entry.remote = null;
    cleanupLive('lv12');
  }
});

check('שמירה: לכל בקשת שמירה יש תקרת זמן — אחרת שמירה תקועה הייתה חוסמת את הפתק לנצח', async () => {
  // שמירה אחת בכל רגע לכל פתק: שמירה שאינה חוזרת (חיבור half-open, ובשרת אין תקרה) הייתה משאירה את הפתק
  // "באוויר", וכל שמירה שלו הייתה ממתינה לה (``wait-without-own-deadline``).
  const n = liveNote('lv13', 'גוף', 'T0');
  const inits = [];
  // ``AbortSignal`` אינו חלק מ-ECMAScript ואינו קיים בהקשר של ``vm`` — כמו ``URL`` למעלה. לבדיקה הזו בלבד.
  const hadSignal = 'AbortSignal' in sandbox;
  sandbox.AbortSignal = AbortSignal;
  try {
    // כל קריאה ב-``withFetch`` משלה, וה-``fetch`` שלה יוצא לפני כל ``await`` — בדיקות אסינכרוניות אחרות מחליפות
    // את ה-``fetch`` של הסנדבוקס במקביל, ואחרי ``await`` הוא כבר אולי לא שלנו.
    const record = async (url, init) => { inits.push([String(url), init || {}]); return okResponse(); };
    await withFetch(record, () => fileMgr._sendUpdate('lv13', { content: 'גוף 1' }, 0));
    fileMgr._inFlight.delete('lv13');
    fileMgr._pending.set('lv13', { content: 'גוף 2' });
    await withFetch(record, () => fileMgr._performSaveBatch());
    const put = inits.find(([u, i]) => i.method === 'PUT');
    const batch = inits.find(([u]) => u.endsWith('/batch'));
    eq(!!(put && put[1].signal), true, 'שמירה בודדת');
    eq(!!(batch && batch[1].signal), true, 'שמירה מרוכזת');
  } finally {
    if (!hadSignal) delete sandbox.AbortSignal;
    cleanupLive('lv13');
  }
});

// ---------- מנוע התצוגה כקובץ משותף (``sticky-md-render.js``) ----------
//
// המנוע נחלץ מהמחלקה כדי שתצוגה לקריאה בלבד — תגובה בשרשור, התצוגה בתוך Claude — תשתמש באותו
// פרסר ולא בעותק שלישי. מה שהפתק עושה לא השתנה (כל הבדיקות שמעל רצות על המנוע המוצמד); כאן
// נבדק המצב השני: אותו מבנה בדיוק, בלי מה ששייך לעריכה.

/** עץ התצוגה כמחרוזת להשוואה — ``drop`` מחליט מה לא נכנס (ההבדלים שבין המצבים, ורק הם). */
function dumpView(node, drop){
  if (!node.tagName) return JSON.stringify(node.textContent);
  if (drop.node(node)) return '';
  const attrs = Object.keys(node._attrs).sort().map((k) => k + '=' + node._attrs[k]);
  const data = Object.keys(node.dataset).filter((k) => !drop.data(k)).sort().map((k) => 'data-' + k + '=' + node.dataset[k]);
  const props = ['checked', 'disabled', 'open', 'type'].filter((p) => p in node && !drop.prop(p)).map((p) => p + '=' + node[p]);
  const inner = node.children.length ? node.children.map((c) => dumpView(c, drop)).join('') : JSON.stringify(node._text || '');
  return '<' + String(node.tagName).toLowerCase() + ' class="' + [...node._classes].sort().join(' ') + '" '
    + attrs.concat(data, props).join(' ') + '>' + inner + '</>';
}

const ENGINE_CORPUS = [
  '# כותרת\n## משנה\n- א\n  - ב\n1. אחד', '- [ ] משימה\n- [x] בוצע\nטקסט',
  '| a | b |\n|---|:-:|\n| `x` | **ב** |', '```python\nprint("שלום")\n\nx = 1\n```', '```\nשורה עברית\n```',
  '::: note\nתוכן **מודגש**\n- [ ] בתוך\n:::', '::: details פרטים\n- א\n:::\nאחרי', '> ציטוט\n---\n[קישור](https://example.com)',
  '`code` ו-*נטוי* ו-~~מחוק~~ ו-==מסומן==', '<script>alert(1)</script> [רע](javascript:alert(1))',
  // בלוק של ארבעה גרשיים עם דוגמת קוד פנימית, בעברית — שורות ``is-ltr`` בכל משטח, לא רק בפתק.
  '````md\nהסבר בעברית על הדוגמה\n```js\nx()\n```\n````',
  // הערה ומחרוזת בעברית בתוך קוד — העטיפה שלהן היא חלק מהמבנה, בכל משטח.
  '```js\nconst t = "שלום עם id בעברית"; // הערה עם API בעברית\n```',
];

check('מנוע: render לקריאה בלבד בונה את אותו מבנה כמו הפתק, בלי היסטים, בלי סידור משימות ובלי כפתור העתקה', () => {
  const R = sandbox.window.StickyMdRender;
  const asNote = { node: (n) => n._classes.has('sticky-md-code-copy'), data: (k) => k === 'charOffset' || k === 'taskIndex', prop: (p) => p === 'disabled' };
  const asView = { node: () => false, data: () => false, prop: (p) => p === 'disabled' };
  ENGINE_CORPUS.forEach((text) => {
    const note = renderMd(mdMgr, text).view;
    // אותו מכל כמו של הפתק — ההשוואה היא על מה שהמנוע בונה בתוכו.
    const host = new FakeEl('div');
    host.className = 'sticky-note-tasks';
    const view = R.render(host, text);
    if (!note.children.length){
      // **טקסט בלי שום מבנה — ההבדל היחיד, ובכוונה.** הפתק נשאר אז ``textarea`` ואינו בונה תצוגה; לתצוגה
      // לקריאה בלבד אין ``textarea`` לחזור אליו, ולכן היא מציגה את הטקסט כשורות טקסט — כמו כל שורה רגילה.
      eq(view.children.every((r) => r._classes.has('is-text')), true, 'בלי מבנה — שורות טקסט: ' + JSON.stringify(text).slice(0, 40));
      eq(view.textContent, text, 'והטקסט כמו שהוא, בלי שום תגית');
      return;
    }
    eq(dumpView(view, asView), dumpView(note, asNote), 'אותו מבנה: ' + JSON.stringify(text).slice(0, 40));
  });
});

check('מנוע: במצב קריאה בלבד אין data-charOffset, הצ\'קבוקס מושבת ובלי סידור, ואין כפתור העתקה', () => {
  const R = sandbox.window.StickyMdRender;
  const walk = (n, out) => { if (n.tagName){ out.push(n); n.children.forEach((c) => walk(c, out)); } return out; };
  const nodes = walk(R.render(new FakeEl('div'), ENGINE_CORPUS.join('\n')), []);
  eq(nodes.some((n) => 'charOffset' in n.dataset), false, 'אף אלמנט אינו נושא היסט');
  const boxes = nodes.filter((n) => n._classes.has('sticky-task-box'));
  eq(boxes.length >= 2, true, 'יש צ\'קבוקסים בקלט');
  eq(boxes.every((b) => b.disabled === true && !('taskIndex' in b.dataset)), true, 'כולם מושבתים ובלי סידור');
  eq(nodes.some((n) => n._classes.has('sticky-md-code-copy')), false, 'אין כפתור העתקה');
  eq(nodes.some((n) => n._classes.has('sticky-md-code-block')), true, 'אבל בלוק הקוד עצמו נבנה');
});

check('מנוע: render עם sourceOffsets — אותם היסטים כמו בפתק, ושאר מצב הקריאה בלבד נשאר', () => {
  // התצוגה בתוך Claude פותחת עורך בשורה שנלחצה, ולכן צריכה את ההיסט של כל שורה — **אותו** היסט שהפתק
  // כותב (``_setSourceOffset``, המקום האחד שמחליט). הצ'קבוקס נשאר מושבת ובלי סידור, ואין כפתור העתקה.
  const R = sandbox.window.StickyMdRender;
  const walk = (n, out) => { if (n.tagName){ out.push(n); n.children.forEach((c) => walk(c, out)); } return out; };
  const asNote = { node: (n) => n._classes.has('sticky-md-code-copy'), data: (k) => k === 'taskIndex', prop: (p) => p === 'disabled' };
  const asView = { node: () => false, data: () => false, prop: (p) => p === 'disabled' };
  ENGINE_CORPUS.forEach((text) => {
    const note = renderMd(mdMgr, text).view;
    if (!note.children.length) return;  // טקסט בלי מבנה — ראו את הבדיקה של render לקריאה בלבד
    const host = new FakeEl('div');
    host.className = 'sticky-note-tasks';
    const view = R.render(host, text, { sourceOffsets: true });
    eq(dumpView(view, asView), dumpView(note, asNote), 'אותו מבנה ואותם היסטים: ' + JSON.stringify(text).slice(0, 40));
  });
  const nodes = walk(R.render(new FakeEl('div'), ENGINE_CORPUS.join('\n'), { sourceOffsets: true }), []);
  eq(nodes.some((n) => 'charOffset' in n.dataset), true, 'יש היסטים');
  const boxes = nodes.filter((n) => n._classes.has('sticky-task-box'));
  eq(boxes.length >= 2 && boxes.every((b) => b.disabled === true && !('taskIndex' in b.dataset)), true, 'הצ\'קבוקסים מושבתים ובלי סידור');
  eq(nodes.some((n) => n._classes.has('sticky-md-code-copy')), false, 'אין כפתור העתקה');
});

check('מנוע: isViewControl ו-sourceOffsetAt — מה לחיצה בתצוגה פוגעת בו, תשובה אחת לפתק ולתצוגה ב-Claude', () => {
  // הפקדים נולדים במנוע, ולכן הרשימה שלהם שם; הפתק מוסיף רק את כפתור ההעתקה שהוא עצמו בונה.
  const R = sandbox.window.StickyMdRender;
  const walk = (n, out) => { if (n.tagName){ out.push(n); n.children.forEach((c) => walk(c, out)); } return out; };
  const text = '- [ ] משימה\n[קישור](https://example.com)\n::: details פרטים\nבפנים\n:::\n```js\nx\n```\nשורה **מודגשת**';
  const nodes = walk(R.render(new FakeEl('div'), text, { sourceOffsets: true }), []);
  const box = nodes.find((n) => n._classes.has('sticky-task-box'));
  const link = nodes.find((n) => n.tagName.toLowerCase() === 'a' && n._classes.has('sticky-md-link'));
  const summary = nodes.find((n) => n._classes.has('sticky-md-details-summary'));
  eq(!!(box && link && summary), true, 'יש תיבת סימון, קישור וכותרת של בלוק מתקפל');
  eq([R.isViewControl(box), R.isViewControl(link), R.isViewControl(summary)].join(','), 'true,true,true', 'שלושתם פקדים');
  const rows = nodes.filter((n) => n._classes.has('sticky-task-line'));
  const plain = rows.filter((r) => !R.isViewControl(r));
  eq(plain.length >= 3, true, 'שורות רגילות אינן פקד');
  eq(R.isViewControl(null) || R.isViewControl(undefined), false, 'בלי יעד — לא פקד');
  eq(rows.every((r) => R.sourceOffsetAt(r) === parseInt(r.dataset.charOffset, 10)), true, 'ההיסט של כל שורה הוא ה-data-charOffset שלה');
  const inner = nodes.filter((n) => !n._classes.has('sticky-task-line') && n.closest && n.closest('.sticky-task-line'));
  eq(inner.length > 0 && inner.every((n) => R.sourceOffsetAt(n) === R.sourceOffsetAt(n.closest('.sticky-task-line'))), true, 'אלמנט בתוך שורה — ההיסט של השורה');
  eq(R.sourceOffsetAt(null), null, 'בלי יעד — null');
  const bare = walk(R.render(new FakeEl('div'), text), []).filter((n) => n._classes.has('sticky-task-line'));
  eq(bare.length > 0 && bare.every((r) => R.sourceOffsetAt(r) === null), true, 'בלי sourceOffsets — null');
  // הפתק שואל את אותה פונקציה, ומוסיף את כפתור ההעתקה.
  const { view } = renderMd(mdMgr, text);
  const noteNodes = walk(view, []);
  const copy = noteNodes.find((n) => n._classes.has('sticky-md-code-copy'));
  eq(!!copy && mdMgr._isViewControl(copy) === true && R.isViewControl(copy) === false, true, 'כפתור ההעתקה — פקד של הפתק בלבד');
  // הכפתור וכל מה שבתוכו (האייקון שלו) — פקד של הפתק בלבד; בכל השאר שתי התשובות זהות.
  const inCopy = new Set(walk(copy, []));
  eq([...inCopy].every((n) => mdMgr._isViewControl(n) === true), true, 'גם האייקון שבתוך הכפתור');
  eq(noteNodes.filter((n) => !inCopy.has(n)).every((n) => mdMgr._isViewControl(n) === R.isViewControl(n)), true,
    'בכל שאר האלמנטים — הפתק והמנוע עונים אותו דבר');
});

check('מנוע: כתובת חשופה נבנית בדיוק כמו [כתובת](כתובת) — בפתק, בקריאה בלבד ובתגובה, וכפקד', () => {
  // **שלושת הצרכנים של המנוע**: הפתק בוובאפ, ``render`` לקריאה בלבד (שעליו התצוגה בתוך Claude בונה, ופותחת את
  // ``a.sticky-md-link`` דרך המארח אחרי בדיקה מול ``MD_SAFE_LINK``), והתגובות בשרשורים. בכל אחד מהם השורה עם הכתובת
  // החשופה נבנית אלמנט-אלמנט כמו השורה עם הקישור המפורש — אותו ``a``, אותו ``href``, ``target`` ו-``rel``, ואותו טקסט.
  const R = sandbox.window.StickyMdRender;
  const walk = (n, out) => { if (n.tagName){ out.push(n); n.children.forEach((c) => walk(c, out)); } return out; };
  // בלי סוגריים בכתובת: ב-``[טקסט](כתובת)`` היעד נגמר ב-``)`` הראשון (``_linkDestStop``), ולכן הקישור המפורש היה
  // נחתך שם — מגבלה של הקישור עם התווית, ולא מה שנבדק כאן. סוגריים מאוזנים בכתובת חשופה נבדקים בכללים שלמעלה.
  const url = 'https://example.com/a?b=1&c=2#x';
  const bare = `ראו ${url}, ותגידו`;
  const explicit = `ראו [${url}](${url}), ותגידו`;
  const keep = { node: () => false, data: () => false, prop: () => false };
  const asNote = { node: (n) => n._classes.has('sticky-md-code-copy'), data: () => false, prop: () => false };
  const noteBare = renderMd(mdMgr, bare).view;
  eq(noteBare.hidden, false, 'פתק של טקסט רגיל עם כתובת — נפתח לתצוגה ולא נשאר תיבת עריכה');
  eq(dumpView(noteBare, asNote), dumpView(renderMd(mdMgr, explicit).view, asNote), 'בפתק');
  eq(dumpView(R.render(new FakeEl('div'), bare, { sourceOffsets: true }), keep),
     dumpView(R.render(new FakeEl('div'), explicit, { sourceOffsets: true }), keep), 'בקריאה בלבד');
  const [commentBare, commentExplicit] = threadCommentBodies([bare, explicit]);
  eq(dumpView(commentBare, keep), dumpView(commentExplicit, keep), 'בתגובה');
  const link = walk(noteBare, []).find((n) => n._classes.has('sticky-md-link'));
  eq([link.getAttribute('href'), link.getAttribute('target'), link.getAttribute('rel'), link.textContent].join(' | '),
     `${url} | _blank | noopener noreferrer | ${url}`, 'הקישור עצמו');
  eq(R.isViewControl(link) && mdMgr._isViewControl(link), true, 'פקד — לחיצה פותחת אותו ואינה נכנסת לעריכה');
  // בכתובת עם עברית יעד הלחיצה הוא ה-``<bdi>`` של החלק שנלחץ, בתוך הקישור.
  const part = renderMd(mdMgr, 'ראו https://example.com/עברית/ב').view.querySelector('a.sticky-md-link').querySelector('bdi');
  eq(part.textContent, 'עברית', 'החלק העברי הוא אלמנט משלו');
  eq(R.isViewControl(part) && mdMgr._isViewControl(part), true, 'וגם הוא פקד');
  eq(R.MD_SAFE_LINK.test(link.getAttribute('href')), true, 'והתצוגה בתוך Claude תפתח אותו — הוא עובר את MD_SAFE_LINK');
});

check('מנוע: ובפתק — כפתור ההעתקה מגיע מה-hook של המארח, אחרי תווית השפה', () => {
  const { view } = renderMd(mdMgr, '```js\nx\n```');
  const head = view.querySelector('.sticky-md-code-head');
  eq(head && head.children.map((c) => [...c._classes].join(' ')).join(','), 'sticky-md-code-lang,sticky-md-code-copy', 'תווית ואז כפתור');
});

check('מנוע: mixInto מסרב לדרוס שם שכבר קיים, וה-API קפוא', () => {
  const R = sandbox.window.StickyMdRender;
  let threw = null;
  try { R.mixInto({ _parseInline(){ return 'mine'; } }); } catch (e) { threw = String(e.message || e); }
  eq(/_parseInline/.test(threw || ''), true, 'Error שנוקב בשם');
  const target = {};
  R.mixInto(target);
  eq(typeof target._renderMarkdownView, 'function', 'על יעד נקי — המתודות מוצמדות');
  eq(Object.isFrozen(R), true, 'window.StickyMdRender קפוא');
  // הכלל של הקישורים מיוצא כמו שהוא — אותו אובייקט שהפרסר בודק מולו, ולא עותק.
  // ``instanceof RegExp`` אינו עובד בין הקשרים של ``vm``; התג של האובייקט כן.
  eq(Object.prototype.toString.call(R.MD_SAFE_LINK), '[object RegExp]', 'MD_SAFE_LINK מיוצא');
  eq(R.MD_SAFE_LINK.test('https://a.b') && R.MD_SAFE_LINK.test('HTTP://a.b'), true, 'http ו-https מותרים');
  eq(R.MD_SAFE_LINK.test('javascript:alert(1)') || R.MD_SAFE_LINK.test('data:text/html,x'), false, 'סכימה אחרת לא');
  eq(StickyNotesManager.prototype._parseInline === R.Engine.prototype._parseInline, true, 'המנהל משתמש באותה פונקציה, לא בעותק');
});

// ---------- תגובות בשרשור: הצרכן השני של מצב הקריאה בלבד ----------
//
// גוף תגובה נבנה ב-``_buildThreadComments`` דרך ``StickyMdRender.render``, ולא בפרסר משלו: פרסר נפרד היה
// ניב שלישי, ותגובה הייתה מציגה קלט אחר מהפתק שהיא יושבת עליו. הבדיקות כאן רצות בסנדבוקס הזה בכוונה —
// הוא טוען את ``admonition-icons.js``, ``utils/file-name.js``, ``utils/rtl-code.js`` ו-``code_tokens.bundle.js`` לפני המנוע, כמו כל
// תבנית. בלעדיהם אלרט, כיוון של קוד בשורה ובלוק עברי היו עוברים כאן דרך המסלול של "אין יכולת", ושני
// הצדדים של ההשוואה היו מסכימים מהסיבה הלא נכונה.

/** גופי התגובות כפי ש-``_buildThreadComments`` בונה אותם, עם ``this`` מדומה שמחזיק רק את מצב החלונית. */
function threadCommentBodies(bodies){
  const st = { open: { expanded: new Set() }, panel: null };
  // שורת האייקונים שבתחתית כל תגובה (``_buildCommentActions``) נבנית יחד עם הגוף; היא אינה חלק ממה שנבדק כאן.
  const P = StickyNotesManager.prototype;
  const host = { _getEntry: () => ({ threads: st }), _buildCommentActions: P._buildCommentActions,
                 _commentActionButton: P._commentActionButton, _isWaitingComment: P._isWaitingComment };
  const comments = bodies.map((body, i) => ({
    id: 'c' + i, body, label: 'Claude', initials: 'CL', tone: 'claude', workingOn: '', createdAt: null,
  }));
  const list = StickyNotesManager.prototype._buildThreadComments.call(host, new FakeEl('div'), comments, {});
  return list.querySelectorAll('.sticky-thread-comment-body');
}

/** מה שהתגובה מבקשת: Markdown שסוכנים ומשתמשים כותבים בתגובות, ושורה בלי שום מבנה. */
const THREAD_CORPUS = [
  '**מודגש** ו-==מרקר== ו-`קוד בשורה`', '1. ראשון\n2. שני\n- תבליט\n  - מקונן', '> ציטוט\n---\nאחרי הקו',
  '::: details פרטים\nבפנים\n:::', 'שורה רגילה בלי שום מבנה', 'הפרטים ב-https://example.com/pr/1 (ובדף הקודם).',
];

check('תגובה בשרשור: הגוף נבנה כמו הפתק — אותו מבנה מאותו קלט, בלי מה ששייך לעריכה', () => {
  const R = sandbox.window.StickyMdRender;
  const asNote = { node: (n) => n._classes.has('sticky-md-code-copy'), data: (k) => k === 'charOffset' || k === 'taskIndex', prop: (p) => p === 'disabled' };
  const asComment = { node: () => false, data: () => false, prop: (p) => p === 'disabled' };
  const texts = THREAD_CORPUS.concat(ENGINE_CORPUS);
  const bodies = threadCommentBodies(texts);
  eq(bodies.length, texts.length, 'גוף אחד לכל תגובה');
  texts.forEach((text, i) => {
    const body = bodies[i];
    const inner = body.children.map((c) => dumpView(c, asComment)).join('');
    const note = renderMd(mdMgr, text).view;
    if (!note.children.length){
      // טקסט בלי שום מבנה: הפתק נשאר ``textarea``, ולתגובה אין ``textarea`` — היא מציגה אותו כשורות טקסט,
      // בדיוק כמו ``render`` לקריאה בלבד (ההבדל המתועד ב-:ref:`sticky-notes-md-engine-module`).
      const view = R.render(new FakeEl('div'), text);
      eq(inner, view.children.map((c) => dumpView(c, asComment)).join(''), 'כמו render: ' + JSON.stringify(text).slice(0, 40));
      eq(body.textContent, text, 'והטקסט כמו שהוא');
      return;
    }
    eq(inner, note.children.map((c) => dumpView(c, asNote)).join(''), 'כמו הפתק: ' + JSON.stringify(text).slice(0, 40));
  });
});

check('תגובה בשרשור: בלי היסטים, צ\'קבוקס קבוע, בלי כפתור העתקה, וזריקה מוצגת כטקסט', () => {
  const walk = (n, out) => { if (n.tagName){ out.push(n); n.children.forEach((c) => walk(c, out)); } return out; };
  const [body] = threadCommentBodies([ENGINE_CORPUS.join('\n')]);
  const nodes = walk(body, []);
  eq(nodes.some((n) => 'charOffset' in n.dataset), false, 'אף אלמנט אינו נושא היסט — אין כניסה לעריכה מתגובה');
  const boxes = nodes.filter((n) => n._classes.has('sticky-task-box'));
  eq(boxes.length >= 2 && boxes.every((b) => b.disabled === true && !('taskIndex' in b.dataset)), true,
    'הצ\'קבוקסים מושבתים ובלי סידור — אין מסלול בשרת שמשנה תגובה');
  eq(nodes.some((n) => n._classes.has('sticky-md-code-copy')), false, 'אין כפתור העתקה');
  eq(nodes.some((n) => String(n.tagName).toLowerCase() === 'script'), false, 'אין אלמנט script');
  eq(body.textContent.includes('<script>alert(1)</script>'), true, 'התגית מוצגת כטקסט');
  const links = nodes.filter((n) => String(n.tagName).toLowerCase() === 'a');
  eq(links.length, 1, 'קישור אחד בלבד — זה של https');
  eq([links[0].getAttribute('href'), links[0].getAttribute('target'), links[0].getAttribute('rel')].join(' '),
    'https://example.com _blank noopener noreferrer', 'נפתח בלשונית חדשה');
  eq(body.textContent.includes('[רע](javascript:alert(1))'), true, 'javascript: אינו קישור, ומוצג כמו שהוקלד');
});

// -- תצוגת ה-HTML: פתק על קובץ, שהמשטח שלו הוא התוכן של מסגרת --
//
// בשרת זה פתק על קובץ לכל דבר (``/api/sticky-notes/<file_id>``); בדפדפן המשטח הוא התוכן של המסגרת, כמו
// בדפדפן הריפו. הגולל הוא אובייקט שהעמוד בונה מהדיווחים של המסגרת (``html-preview-notes.js``) — לא אלמנט —
// ולכן הכיוון מגיע ממנו. מה שנמדד בדפדפן אמיתי: ``tests/test_html_preview_notes_browser.py``.

/** הגולל של המסגרת כמו ש-``html-preview-notes.js`` בונה אותו: לא אלמנט, ומצהיר על הכיוון ב-``direction``. */
function makeFrameContainer({ scrollTop = 0, scrollLeft = 0, scrollWidth = 900, direction = 'ltr' } = {}) {
  const container = makeRepoContainer(scrollTop);
  container.__scroller = {
    scrollTop, scrollLeft, scrollWidth, clientWidth: 900, clientLeft: 0, clientTop: 0, direction,
    getBoundingClientRect: () => ({ left: 0, top: 40, width: 900, height: 600, bottom: 640, right: 900 }),
  };
  return container;
}

/** ``classList`` שזוכר מה הוסף — במקום הדמה של ``makeRepoContainer``, שאינה זוכרת כלום. */
function trackingClassList() {
  const set = new Set();
  return { add: (c) => set.add(c), remove: (c) => set.delete(c), contains: (c) => set.has(c), _set: set };
}

function frameNoteEl(id, rect) {
  return { style: {}, dataset: { noteId: id }, classList: { add() {}, remove() {}, contains: () => false },
           querySelector: () => null, querySelectorAll: () => [],
           getBoundingClientRect: () => rect };
}

check('מסגרת: בלי file — נדחה, ולא מנהל שעובד על משהו אחר', () => {
  let threw = false;
  try { new StickyNotesManager({ frame: true, board: 'b1' }); } catch (_) { threw = true; }
  eq(threw, true, 'frame עם לוח נדחה');
});

check('מסגרת: היעד בשרת הוא הקובץ, והמשטח בדפדפן — עם גולל פנימי ובלי שורות מקור', () => {
  const sb = makeSandbox();
  const container = makeFrameContainer();
  const m = new sb.window.StickyNotesManager({ file: 'f1', frame: true, container, scroller: () => container.__scroller });
  eq(m._scopeUrl, '/api/sticky-notes/f1', 'אותה כתובת כמו פתק על קובץ ב-Markdown');
  eq(m._cacheKey, 'sticky-notes:f1', 'אותו קאש כמו פתק על קובץ');
  eq([m._surfaceTarget, m._innerScrollSurface, m._modeInField].join(','), 'true,true,false', 'משטח, גולל, סנטינלים');
  // ``getElementById`` של הסנדבוקס מחזיר ``#md-content`` — ובמסגרת אין שורות מקור, גם אם יש אלמנט כזה.
  eq(m._anchorHost, null, 'אין מקור לעיגון לשורה');
});

check('מסגרת: פתק נעוץ מרונדר לפי הגלילה במסגרת', () => {
  // נופל בלי ``frameTarget`` ב-``_innerScrollSurface``: פתק על קובץ בלי הדגל מרונדר ב-500 בכל גלילה.
  const sb = makeSandbox();
  const container = makeFrameContainer({ scrollTop: 300 });
  const m = new sb.window.StickyNotesManager({ file: 'f1', frame: true, container, scroller: () => container.__scroller });
  const el = frameNoteEl('n1', { left: 0, top: 0, width: 260, height: 200, bottom: 200 });
  m._applyPositionMode(el, { anchor_id: '__pinned__', position: { x: 10, y: 500 }, size: { width: 260, height: 200 } });
  // המסגרת מתחילה 40 מתחת לעוטף, ונגללה 300 ⇒ ההיסט 40-300 = -260.
  eq(el.style.top, '240px', 'התוכן בגובה 500 מרונדר ב-240');
});

check('מסגרת: שורת מקור אינה מעגנת — הפתק צמוד למסך; הסנטינלים קובעים כרגיל', () => {
  const sb = makeSandbox();
  const container = makeFrameContainer();
  const m = new sb.window.StickyNotesManager({ file: 'f1', frame: true, container, scroller: () => container.__scroller });
  eq(m._resolveMode({ line_start: 5 }), 'screen', 'line_start שסוכן כתב אינו מעביר ל-anchored');
  eq(m._resolveMode({ anchor_id: 'intro' }), 'screen', 'וגם לא עוגן כותרת');
  eq(m._resolveMode({ anchor_id: '__pinned__' }), 'surface', 'נעוץ — על תצוגת הקובץ');
  eq(m._resolveMode({ anchor_id: '__floating__' }), 'screen', 'צף — צמוד למסך');
});

check('מסגרת: 📌 נועץ בסנטינל ולא ב-mode, ומודד במרחב התוכן', () => {
  // שני דברים נופלים כאן בלי התיקון. (1) ``_toggleAnchor`` שאל את ``_surfaceTarget`` ושלח ``mode`` — והשרת
  // דוחה ``mode`` בפתק קובץ (``mode_not_supported``). (2) ``_pinNote`` מדד את המיקום במרחב של המצב הקודם —
  // צף, כלומר המסמך — ושמר אותו כמיקום בתוכן: הפתק היה קופץ ב-260 (המרחק של המסגרת ועוד הגלילה).
  const sb = makeSandbox();
  const container = makeFrameContainer({ scrollTop: 300 });
  const m = new sb.window.StickyNotesManager({ file: 'f1', frame: true, container, scroller: () => container.__scroller });
  const el = frameNoteEl('n1', { left: 50, top: 100, width: 260, height: 200, bottom: 300 });
  m.notes.set('n1', { el, data: { id: 'n1', anchor_id: '__floating__', position: { x: 50, y: 100 },
                                   size: { width: 260, height: 200 } } });
  const saved = [];
  m._queueSave = (_el, fragment) => saved.push(fragment);
  m._flushFor = () => {};
  m._applyPositionMode = () => {};

  m._toggleAnchor(el);
  eq(saved.length, 1, 'נשמר פעם אחת');
  eq(saved[0].anchor_id, '__pinned__', 'הסנטינל של "נעוץ"');
  eq('mode' in saved[0], false, 'בלי mode — השרת היה דוחה');
  // מלבן הפתק ב-100, והראשית של מרחב התוכן ב-(0 + 40 - 300) ⇒ 100 + 260 = 360.
  eq(saved[0].position.y, 360, 'המיקום במרחב התוכן');

  m._toggleAnchor(el);
  eq(saved[1].anchor_id, '__floating__', 'ושוב — צף');
  eq(saved[1].position.y, 100, 'ובמרחב המסמך');
});

check('מסגרת: פתק חדש נשלח נעוץ, בסנטינל, בתוך מה שהמסגרת מראה', async () => {
  const sb = makeSandbox();
  const container = makeFrameContainer({ scrollTop: 5000 });
  const m = new sb.window.StickyNotesManager({ file: 'f1', frame: true, container, scroller: () => container.__scroller });
  m._renderNote = () => {};
  let sent = null;
  sb.fetch = async (_url, opts) => {
    sent = JSON.parse(opts.body);
    return { json: async () => ({ ok: true, id: 'n1' }) };
  };
  await m.createNote();
  eq(sent && sent.anchor_id, '__pinned__', 'נעוץ לתצוגת הקובץ, כמו פתק חדש בדפדפן הריפו');
  eq(sent && 'mode' in sent, false, 'בלי mode');
  eq(sent && sent.position.y, 5000 + 120, 'בתוך מה שנגלל — לא בראש הקובץ');
});

check('מסגרת: הכיוון של הגולל מגיע ממנו, כי הוא אינו אלמנט', () => {
  // נופל כש-``_surfaceReach`` קורא ``getComputedStyle`` על הגולל: לאובייקט של המסגרת אין CSS, והתשובה
  // היא תמיד ltr — כלומר מסמך RTL שנגלל לרוחב היה מקבל טווח בצד הלא נכון.
  const reach = (direction) => {
    const sb = makeSandbox();
    const container = makeFrameContainer({ scrollWidth: 3000, direction });
    const m = new sb.window.StickyNotesManager({ file: 'f1', frame: true, container, scroller: () => container.__scroller });
    return m._surfaceReach();
  };
  eq(reach('ltr').right, 3000, 'ltr: העודף מימין');
  eq(reach('rtl').right, 900, 'rtl: העודף במיקומים שליליים, שהשרת מצמיד ל-0 — הטווח אינו מתרחב');
});

check('מחווה: סימן על הקונטיינר מהלחיצה ועד השחרור, ונמחק בפירוק', async () => {
  const sb = makeSandbox();
  const container = makeFrameContainer();
  container.classList = trackingClassList();
  const m = new sb.window.StickyNotesManager({ file: 'f1', frame: true, container, scroller: () => container.__scroller });
  const handleListeners = {};
  const handle = { style: {}, addEventListener: (type, fn) => { handleListeners[type] = fn; } };
  const el = frameNoteEl('n1', { left: 0, top: 0, width: 260, height: 200, bottom: 200 });
  m._enableDrag(el, handle);
  const target = { closest: () => null };
  handleListeners.mousedown({ target, clientX: 10, clientY: 10, preventDefault() {} });
  eq(container.classList.contains('sticky-note-gesture'), true, 'בזמן הגרירה');
  const onUp = m._boundHandlers.filter((h) => h.type === 'mouseup').pop();
  onUp.fn();
  eq(container.classList.contains('sticky-note-gesture'), false, 'אחרי השחרור');

  m._setGestureActive(true);
  await m.destroy();
  eq(container.classList.contains('sticky-note-gesture'), false, 'פירוק באמצע מחווה אינו משאיר את המסגרת מנוטרלת');
});

check('Markdown: נעיצה ושחרור מודדים באותו מקום כמו קודם', () => {
  // ההוספה של מרחב היעד ל-``_pinNote``/``_unpinNote`` אינה משנה דבר כשהקונטיינר הוא ה-body — שם כל
  // המצבים נמדדים מראשית המסמך.
  const sb = makeSandbox();
  const m = new sb.window.StickyNotesManager('f1');
  const el = frameNoteEl('n1', { left: 50, top: 100, width: 260, height: 200, bottom: 300 });
  m.notes.set('n1', { el, data: { id: 'n1', anchor_id: '__floating__', position: { x: 50, y: 100 },
                                   size: { width: 260, height: 200 } } });
  const saved = [];
  m._queueSave = (_el, fragment) => saved.push(fragment);
  m._flushFor = () => {};
  m._applyPositionMode = () => {};
  m._toggleAnchor(el);
  m._toggleAnchor(el);
  eq([saved[0].anchor_id, saved[0].position.x, saved[0].position.y].join(','), '__pinned__,50,100', 'נעוץ');
  eq([saved[1].anchor_id, saved[1].position.x, saved[1].position.y].join(','), '__floating__,50,100', 'צף');
});

// ---------- שדה של פתק מחזיק רק מה שהעמוד הציב בו, או מה שהגיע באירוע קלט ----------
//
// ב-3.12.2026 פתקים קיבלו גוף של פתקים אחרים: כרומיום, בחזרה לעמוד ובשחזור לשוניות, מחזיר לתיבות בלי ``name`` את הערכים
// שהיו בהן **לפי הסדר במסמך**, בלי ``input``; סדר הפתקים בעמוד תלוי במצב, והקוד ראה בכל תיבה ששונה מהבסיס עריכה של
// המשתמש. השחזור בכרומיום אמיתי — ``tests/test_sticky_notes_live_sync_browser.py``; כאן אותו דבר ב-node, כדי שירוץ ב-CI.
// **הדפדפן מחוקה כמו שהוא עובד:** ``browserWrites`` כותב לערך הפנימי של השדה, בלי לעבור בתכונה שהעמוד רואה ובלי אירוע.
// ``field.value = x`` איננה חיקוי כזה — היא השמה של העמוד עצמו.

const RF = { a: 'a'.repeat(24), b: 'b'.repeat(24), c: 'c'.repeat(24) };
const RF_BODY = { [RF.a]: 'גוף א', [RF.b]: 'גוף ב', [RF.c]: 'גוף ג' };
const rfNote = (id, extra) => Object.assign({ id, content: RF_BODY[id], title: `שם ${id[0]}`, updated_at: 'T0',
                                              position: { x: 0, y: 0 }, board_id: 'rf' }, extra || {});

/** כתיבה של הדפדפן לערך הפנימי של שדה — כמו החזרת טופס: לא דרך התכונה שהעמוד רואה, ובלי ``input`` (``FakeEl.value``). */
function browserWrites(field, value) { field._value = value; }
/** מה שהמשתמש רואה בשדה — הערך הפנימי. ``field.value`` הוא מה שקוד של העמוד קורא, והוא תמיד הערך המוכר (``trackFieldValue``). */
function onScreen(field) { return field._value; }
/** הקלדה של המשתמש, כמו שהדפדפן מבצע אותה: ``beforeinput``, אחריו השינוי בערך הפנימי, ואז ``input``. */
function userTypes(field, value) { field._fire('beforeinput', {}); field._value = value; field._fire('input', {}); }
/** הקלדה בסוף השדה: הדפדפן מוסיף את ``text`` למה שבשדה **ברגע השינוי** — אחרי ``beforeinput``, ולא לפניו. */
function userAppends(field, text) {
  field._fire('beforeinput', {});
  field._value = String(field._value == null ? '' : field._value) + text;
  field._fire('input', {});
}

/**
 * לוח ``rf`` שנטען כמו עמוד: הפתקים מצוירים מהקאש מיד, והרשימה מהשרת מוחזקת עד ``release``. ``server`` — מה שהשרת
 * מחזיר (ברירת המחדל: אותם פתקים). שמירות נרשמות ב-``requests`` ונענות ``ok``.
 */
function boardLoadedFromCache(cached, server, target = { board: 'rf' }) {
  const env = archiveSandbox((req) => [200, { ok: true, updated_at: 'T1' }]);
  const storage = withDraftStorage(env);
  // מפתח הקאש וכתובת הרשימה של היעד נלקחים מהמנהל עצמו (``_cacheKey``, ``_scopeUrl``), ולא מועתקים לכאן.
  const probe = new env.sb.window.StickyNotesManager(target);
  const cacheKey = probe._cacheKey;
  const listUrl = probe._scopeUrl;
  probe._destroyed = true;
  storage.set(cacheKey, JSON.stringify({ ts: Date.now(), notes: cached }));
  const held = [];
  const answer = env.sb.fetch;
  env.sb.fetch = (url, init) => {
    const method = (init && init.method) || 'GET';
    if (method !== 'GET' || !String(url).startsWith(listUrl)) return answer(url, init);
    return new Promise((resolve) => held.push(() => resolve({
      ok: true, status: 200, json: async () => ({ ok: true, notes: server || cached }) })));
  };
  const m = new env.sb.window.StickyNotesManager(target);
  const field = (id, cls) => m.notes.get(id).el.querySelector(cls);
  return {
    env, m, storage,
    content: (id) => field(id, '.sticky-note-content'),
    title: (id) => field(id, '.sticky-note-title'),
    saves: () => env.requests.filter((r) => r.method === 'PUT' || r.method === 'POST'),
    release: async () => { held.splice(0).forEach((go) => go()); for (let i = 0; i < 6; i++) await tick(); },
  };
}

check('שדה של פתק: נושא name ייחודי לפי מזהה הפתק, ובלי autocomplete="off" — התוכן, השם, ותיבת התגובה בשרשור', async () => {
  // עם ``name`` ייחודי הדפדפן מחזיר ערך רק לשדה של אותו פתק, ולא לפי המיקום בעמוד — נמדד בכרומיום ב-
  // ``tests/test_form_restore_browser.py``. כאן נעול שהשדות באמת נושאים אותו.
  // **ושאינם נושאים ``autocomplete="off"``:** בכרום לאנדרואיד הוא מסמן למקלדת לא להציע מילים. ההסבר והמקורות — בהערה
  // שמעל ``FIELD_VALUES`` ב-``webapp/static/js/sticky-notes.js``. מי שרוצה להוסיף אותו כהגנה נוספת — זה המחיר.
  const page = boardLoadedFromCache([rfNote(RF.a), rfNote(RF.b)]);
  const noSuggestionsOff = (field, what) => eq(String(field.getAttribute('autocomplete')).toLowerCase() !== 'off', true,
                                               `${what}: autocomplete="off" מסמן למקלדת של אנדרואיד לא להציע מילים`);
  try {
    for (const id of [RF.a, RF.b]) {
      eq(page.content(id).getAttribute('name'), `sticky-note-content-${id}`, `תיבת התוכן של ${id[0]}: name`);
      noSuggestionsOff(page.content(id), `תיבת התוכן של ${id[0]}`);
      eq(page.title(id).getAttribute('name'), `sticky-note-title-${id}`, `שדה השם של ${id[0]}: name`);
      noSuggestionsOff(page.title(id), `שדה השם של ${id[0]}`);
    }
    // שלד החלונית, שבו התיבה נבנית (``_ensureThreadPanel``) — הפתיחה עצמה ממקמת את החלונית, וזה כבר עניין של דפדפן.
    const reply = page.m._ensureThreadPanel(page.m.notes.get(RF.a).el).input;
    eq(reply.getAttribute('name'), `sticky-thread-input-${RF.a}`, 'תיבת התגובה: name');
    noSuggestionsOff(reply, 'תיבת התגובה');
  } finally { stopSaveTimers(page.m); await page.m.destroy(); }
});

check('טעינה: ערכים שהדפדפן מחזיר לתיבות לפי הסדר, בלי input, אינם הופכים לעריכה — לא בשרת, לא בטיוטות ולא במסך', async () => {
  // השחזור של האירוע: בין הציור מהקאש לבין הרשימה מהשרת, כל תיבה מקבלת את הגוף של פתק אחר, ואחת מתרוקנת. עד דצמבר 2026
  // פתק כזה נחשב "נגוע" ולא נבנה מחדש, ובהסתרת הלשונית נכתבה ממנו טיוטה — שהטעינה הבאה שמרה.
  const page = boardLoadedFromCache([rfNote(RF.a), rfNote(RF.b), rfNote(RF.c)]);
  try {
    browserWrites(page.content(RF.a), '');
    browserWrites(page.content(RF.b), 'גוף א');
    browserWrites(page.content(RF.c), 'גוף ב');
    eq([RF.a, RF.b, RF.c].map((id) => page.m._isTouched(page.m.notes.get(id))).join(','), 'false,false,false',
       'אף פתק אינו נחשב נגוע');
    await page.release();
    eq([RF.a, RF.b, RF.c].map((id) => onScreen(page.content(id))).join(' | '), 'גוף א | גוף ב | גוף ג',
       'אחרי הרשימה כל תיבה מחזיקה את הגוף של הפתק שלה');
    page.m._flushPendingKeepalive();
    page.m._persistDraftsThatWontSurviveClose();
    eq(draftsOf(page.storage).length, 0, 'הסתרת הלשונית אינה כותבת טיוטה');
    eq(page.saves().length, 0, 'ושום שמירה לא יצאה');
  } finally { stopSaveTimers(page.m); await page.m.destroy(); }
});

check('טעינה: גם כשהרשימה מהשרת לא מגיעה, ערך שהדפדפן החזיר לתיבה אינו נכתב כטיוטה ואינו נשאר במסך', async () => {
  // בלי רשת הפתק אינו נבנה מחדש מהשרת — ולכן ההחזרה אינה נשענת על הבנייה מחדש: כל מי שקורא את השדה מקבל את הערך המוכר.
  const page = boardLoadedFromCache([rfNote(RF.a), rfNote(RF.b)]);
  try {
    browserWrites(page.content(RF.a), 'גוף ב');
    browserWrites(page.title(RF.a), 'שם זר');
    page.m._flushPendingKeepalive();
    page.m._persistDraftsThatWontSurviveClose();
    eq(draftsOf(page.storage).length, 0, 'אין טיוטה');
    eq(onScreen(page.content(RF.a)), 'גוף א', 'התיבה חזרה לגוף של הפתק');
    eq(onScreen(page.title(RF.a)), 'שם a', 'ושדה השם לשם שלו');
    eq(page.saves().length, 0, 'ושום שמירה לא יצאה');
  } finally { stopSaveTimers(page.m); await page.m.destroy(); }
});

check('שדה של פתק: הקלדה נחשבת עריכה — אירוע input הוא מה שמבדיל אותה מערך שהדפדפן החזיר', async () => {
  // הבקרה של הבדיקות שמעל: אותה כתיבה לערך הפנימי, והפעם עם ``input`` — כמו הקלדה. היא נכנסת לתור, והפתק נגוע.
  const page = boardLoadedFromCache([rfNote(RF.a), rfNote(RF.b)]);
  try {
    await page.release();
    userTypes(page.content(RF.a), 'גוף א + הקלדה');
    eq(page.m._pending.get(RF.a).content, 'גוף א + הקלדה', 'ההקלדה בתור לשמירה');
    eq(page.m._isTouched(page.m.notes.get(RF.a)), true, 'והפתק נגוע');
    // הקריאה של "מה במסך" היא שמחזירה ערך לא מוכר — ולכן היא הבדיקה שההקלדה מוכרת: מה שהוקלד נשאר, ולא מוחזר לבסיס.
    eq(page.m._localFields(page.m.notes.get(RF.a)).content, 'גוף א + הקלדה', 'מה שהוקלד הוא מה שבמסך');
    eq(onScreen(page.content(RF.a)), 'גוף א + הקלדה', 'והתיבה ממשיכה להחזיק אותו');
    eq(page.m._isTouched(page.m.notes.get(RF.b)), false, 'הפתק השני לא נגוע');
  } finally { stopSaveTimers(page.m); await page.m.destroy(); }
});

check('שדה של פתק: השמה מקוד העמוד נשארת — כלי MD, ביטול והחלת עדכון מהשרת כותבים ל-value', async () => {
  // העוקב עוטף את התכונה ``value`` שעל האלמנט, ולכן כל השמה מהעמוד מוכרת בלי שתצטרך לדווח. בלי זה כל מקום שכותב לתיבה
  // היה צריך לזכור לעדכן את העוקב, ומקום אחד שנשכח היה מוחזר לערך הקודם.
  const page = boardLoadedFromCache([rfNote(RF.a)]);
  try {
    await page.release();
    page.content(RF.a).value = 'גוף א — מהקוד';
    eq(page.m._localFields(page.m.notes.get(RF.a)).content, 'גוף א — מהקוד', 'מה שהקוד הציב הוא מה שבמסך');
    eq(onScreen(page.content(RF.a)), 'גוף א — מהקוד', 'והוא נשאר בתיבה');
    page.m._reconcileServerNote(SRV(RF.a, 'גוף א — מהשרת', 'T2', { title: 'שם a' }), 'poll');
    eq(onScreen(page.content(RF.a)), 'גוף א — מהקוד', 'בקרה: טקסט ששונה מהבסיס אינו מוחלף בשקט בעדכון מהשרת');
  } finally { stopSaveTimers(page.m); await page.m.destroy(); }
});

check('כניסה לעריכה: ערך שהדפדפן החזיר לתיבה מוחלף לפני שאפשר להקליד מעליו, וההקלדה נשמרת על הגוף של הפתק', async () => {
  // בלי ההחזרה בכניסה לעריכה, מי שמקליד בפתק שמציג גוף של פתק אחר היה שומר אותו: ההקלדה היא עריכה אמיתית, והשמירה
  // שולחת את כל מה שבתיבה.
  const page = boardLoadedFromCache([rfNote(RF.a), rfNote(RF.b)]);
  try {
    await page.release();
    const box = page.content(RF.a);
    browserWrites(box, 'גוף ב');
    box._fire('focus', {});
    eq(onScreen(box), 'גוף א', 'בכניסה לעריכה התיבה מחזיקה את הגוף של הפתק');
    userTypes(box, box.value + '!');
    eq(page.m._pending.get(RF.a).content, 'גוף א!', 'ומה שנכנס לתור הוא הגוף של הפתק עם ההקלדה');
  } finally { stopSaveTimers(page.m); await page.m.destroy(); }
});

check('שם הפתק: ערך שהדפדפן החזיר לשדה השם אינו נשלח, והכניסה לעריכת השם מחזירה את השם של הפתק', async () => {
  const page = boardLoadedFromCache([rfNote(RF.a)]);
  try {
    await page.release();
    const el = page.m.notes.get(RF.a).el;
    browserWrites(page.title(RF.a), 'שם של פתק אחר');
    eq(page.m._dirtyFields(page.m.notes.get(RF.a)).title, false, 'השם אינו נחשב שונה מהבסיס');
    browserWrites(page.title(RF.a), 'שם של פתק אחר');
    page.m._setTitleEditing(el, true);
    eq(onScreen(page.title(RF.a)), 'שם a', 'בכניסה לעריכת השם השדה מחזיק את השם של הפתק');
    eq(page.saves().length, 0, 'ושום שמירה לא יצאה');
  } finally { stopSaveTimers(page.m); await page.m.destroy(); }
});

check('שדה של פתק: קוד שקורא את השדה ישירות מקבל את הערך המוכר — סימון משימה ואחריו ביטול מחזירים את הגוף של הפתק', async () => {
  // לא כל הקוד קורא את "מה שבמסך" דרך ``_localFields``. ``_applyServerContent`` — מה שרץ כשהשרת עונה על סימון משימה —
  // קורא את התיבה ישירות ושם את מה שקרא במחסנית הביטול; ביטול מציב אותו בתיבה בהשמה של העמוד, והשמירה שולחת אותו.
  // עם ``name`` הדפדפן מחזיר לתיבה את הגוף הישן של הפתק, ולפני דצמבר 2026 גם גוף של פתק אחר: בלי שהקריאה עצמה תחזיר
  // את הערך המוכר, שני צעדים של המשתמש היו שומרים אותו.
  const page = boardLoadedFromCache([rfNote(RF.a, { content: '- [ ] משימה' })]);
  try {
    await page.release();
    const entry = page.m.notes.get(RF.a);
    const box = page.content(RF.a);
    browserWrites(box, 'גוף של פתק אחר');
    eq(box.value, '- [ ] משימה', 'קוד של העמוד קורא את הערך המוכר');
    eq(onScreen(box), 'גוף של פתק אחר', 'והקריאה עצמה אינה נוגעת בשדה');
    page.m._applyServerContent(entry.el, entry, '- [x] משימה', 'T2');
    eq(onScreen(box), '- [x] משימה', 'בקרה: התוכן מהשרת הוחל');
    page.m._undoLastChange(entry.el);
    eq(onScreen(box), '- [ ] משימה', 'הביטול מחזיר לתיבה את הגוף של הפתק');
  } finally { stopSaveTimers(page.m); await page.m.destroy(); }
});

check('שדה של פתק: כשאין מה להחזיר, שום קריאה של "מה במסך" אינה כותבת לשדה — גם לא באמצע הקלדה', async () => {
  // ``_localFields`` קורא ל-``_healFields`` בכל קריאה. השמה לשדה באמצע הקלדה במקלדת שמרכיבה טקסט (כל מקלדת של טאבלט)
  // שוברת את ההרכבה, ולכן ``heal`` כותב רק כשהשדה מחזיק ערך אחר מהמוכר. הסופר כאן הוא על הערך הפנימי של השדה עצמו.
  // אותו דבר בכרומיום, עם הרכבה אמיתית — ``test_reading_the_note_during_an_ime_composition_writes_nothing_to_the_field``.
  const page = boardLoadedFromCache([rfNote(RF.a)]);
  try {
    await page.release();
    const entry = page.m.notes.get(RF.a);
    const box = page.content(RF.a);
    let writes = 0;
    let inner = box._value;
    Object.defineProperty(box, '_value', { configurable: true, get: () => inner, set: (v) => { writes += 1; inner = v; } });
    const readEverything = () => {
      page.m._localFields(entry); page.m._dirtyFields(entry); page.m._isTouched(entry);
      page.m._healAllFields(); page.m._syncTaskView(entry.el, { editing: true });
    };
    readEverything();
    eq(writes, 0, 'בלי שינוי בשדה, שום קריאה אינה כותבת אליו');
    userAppends(box, 'ש');
    const typed = writes;
    readEverything();
    eq(writes, typed, 'וגם לא אחרי הקלדה: מה שהוקלד הוא הערך המוכר');
    browserWrites(box, 'גוף של פתק אחר');
    const foreign = writes;
    page.m._localFields(entry);
    eq(writes, foreign + 1, 'בקרה: כשהשדה מחזיק ערך אחר, ההחזרה כן כותבת — פעם אחת');
    eq(onScreen(box), 'גוף אש', 'ומחזירה את מה שהוקלד');
  } finally { stopSaveTimers(page.m); await page.m.destroy(); }
});

check('שדה בלי תכונת value לעטוף: המעקב אינו פועל עליו, והמקרה נרשם ב-console ואינו עובר בשקט', async () => {
  // בדפדפן לכל תיבה ולכל שדה קלט יש תכונת ``value`` על אב-הטיפוס. אובייקט בלי תכונה כזו (דמה של בדיקה, או סביבה פגומה)
  // נשאר כמו שהוא — ומי שמסתכל ב-console רואה שהשכבה כבויה לשדה הזה.
  const env = archiveSandbox();
  const warns = [];
  env.sb.console = Object.assign(Object.create(console), { warn: (...a) => warns.push(a.join(' ')) });
  const { m, el } = await openArchive(env, { id: RF.a, content: 'גוף א', updated_at: 'T0', archived_at: '2026-11-28T10:00:00+00:00' });
  try {
    const plain = { value: 'ערך', addEventListener() {} };
    m._trackNoteField(el, plain);
    eq(warns.filter((w) => w.includes('no value accessor to wrap')).length, 1, 'נרשמה אזהרה אחת');
    plain.value = 'ערך אחר';
    eq(plain.value, 'ערך אחר', 'והאובייקט ממשיך לעבוד כמו קודם');
    const before = warns.length;
    m._healFields(el);
    eq(warns.length, before, 'ושדות אמיתיים של הפתק אינם מושפעים');
  } finally { stopSaveTimers(m); await m.destroy(); }
});

for (const [name, cls, enter, pendingKey, own, foreign] of [
  ['תוכן הפתק', '.sticky-note-content', (m, el, field) => field._fire('focus', {}), 'content', 'גוף א', 'גוף ב'],
  ['שם הפתק', '.sticky-note-title', (m, el) => m._setTitleEditing(el, true), 'title', 'שם a', 'שם של פתק אחר'],
]) {
  check(`${name} בעריכה: ערך שמגיע לשדה בלי קלט מוחזר לפני ההקלדה הבאה, והיא נשמרת על הערך של הפתק`, async () => {
    // הכניסה לעריכה מחזירה ערך שהגיע **לפניה**. כאן הוא מגיע כשהשדה כבר בעריכה (תוסף, או דפדפן שמחזיר ערכים מאוחר):
    // בלי ההחזרה ב-``beforeinput``, אירוע ה-``input`` של ההקלדה היה הופך את הערך הזר, עם התו שהוקלד, למה שנשמר.
    // אותו דבר בכרומיום — ``test_text_that_reaches_a_field_in_edit_without_input_is_not_saved_with_the_next_keystroke``.
    const page = boardLoadedFromCache([rfNote(RF.a), rfNote(RF.b)]);
    try {
      await page.release();
      const el = page.m.notes.get(RF.a).el;
      const field = el.querySelector(cls);
      enter(page.m, el, field);
      browserWrites(field, foreign);
      userAppends(field, '!');
      eq(onScreen(field), `${own}!`, 'השדה מחזיק את הערך של הפתק עם ההקלדה');
      eq(page.m._pending.get(RF.a)[pendingKey], `${own}!`, 'וזה מה שנכנס לתור לשמירה');
    } finally { stopSaveTimers(page.m); await page.m.destroy(); }
  });
}

for (const [surface, target] of [['פתקים על קובץ', 'rf-file'], ['פתקים על ריפו', { repo: 'CodeBot', path: 'a.py' }]]) {
  check(`${surface}: ערכים שהדפדפן מחזיר לתיבות לפי הסדר אינם הופכים לעריכה — אותו מנהל, אותה הגנה`, async () => {
    // המשפחה של הבאג אינה של הלוח בלבד: כל משטח שמצייר פתקים מהקאש בזמן הטעינה בנה תיבות בלי ``name``, והדפדפן היה
    // מחזיר להן ערכים לפי הסדר. ההגנה יושבת ב-``_renderNote``, שכל המשטחים עוברים בו.
    const page = boardLoadedFromCache([rfNote(RF.a, { board_id: undefined }), rfNote(RF.b, { board_id: undefined })], null, target);
    try {
      eq(page.content(RF.a).getAttribute('name'), `sticky-note-content-${RF.a}`, 'name');
      browserWrites(page.content(RF.a), 'גוף ב');
      browserWrites(page.content(RF.b), '');
      await page.release();
      eq([RF.a, RF.b].map((id) => onScreen(page.content(id))).join(' | '), 'גוף א | גוף ב', 'כל תיבה מחזיקה את הגוף של הפתק שלה');
      page.m._flushPendingKeepalive();
      page.m._persistDraftsThatWontSurviveClose();
      eq(draftsOf(page.storage).length, 0, 'הסתרת הלשונית אינה כותבת טיוטה');
      eq(page.saves().length, 0, 'ושום שמירה לא יצאה');
    } finally { stopSaveTimers(page.m); await page.m.destroy(); }
  });
}

check('פתק שנפתח מעל עמוד: התיבה שלו נושאת את אותו name, וערך שנכתב אליה בלי קלט אינו נשמר ואינו נשאר', async () => {
  // הארכיון ועמוד הקבצים פותחים פתק מעל העמוד (``openOverlayNote``) — דרך אותו ``_renderNote``.
  const env = archiveSandbox();
  const storage = withDraftStorage(env);
  const { m, el } = await openArchive(env, { id: RF.a, content: 'גוף א', updated_at: 'T0', archived_at: '2026-11-28T10:00:00+00:00' });
  try {
    const box = el.querySelector('.sticky-note-content');
    eq(box.getAttribute('name'), `sticky-note-content-${RF.a}`, 'name');
    browserWrites(box, 'גוף של פתק אחר');
    eq(m._hasUnsavedLocalEdits(RF.a), false, 'אין בפתק שינוי שלא נשמר');
    eq(onScreen(box), 'גוף א', 'והתיבה חזרה לגוף של הפתק');
    m._persistDraftsThatWontSurviveClose();
    eq(draftsOf(storage).length, 0, 'ואין טיוטה');
  } finally { stopSaveTimers(m); await m.destroy(); }
});

// ---------- פתק חדש מקוד: ``createNote`` עם שם ותוכן, והתשובה לקורא ----------
//
// "שמור כפתק" של "סכם את המסמך" (``md-summary.js``) יוצר את הפתק על המסמך דרך ``createNote``, כדי שיקבל את הנתיב,
// המיקום, הגודל ומצב המיקום של פתק מ-➕. כאן ננעלים מה נשלח, מה נכנס למשטח, והתשובה שהקורא מקבל. בעמוד האמיתי —
// ``tests/test_md_summary_browser.py``.

/** מנהל של קובץ בסנדבוקס עם DOM מדומה, אחרי ש-``_init`` טען את הרשימה (ריקה) — ראו ``stackOf``. */
async function fileManagerForCreate() {
  const sb = fakeDomSandbox();
  const m = new sb.window.StickyNotesManager('create-file');
  await new Promise((resolve) => setTimeout(resolve, 0));
  const renders = [];
  const render = m._renderNote.bind(m);
  m._renderNote = (note, focus, ...rest) => { renders.push({ id: note.id, focus }); return render(note, focus, ...rest); };
  return { sb, m, renders };
}

/** תשובת יצירה בצורה של ``Response`` אמיתי — ``ok``, ``status`` ו-``json``. */
const createdResponse = (id) => ({ ok: true, status: 201, json: async () => ({ ok: true, id, updated_at: 'T1' }) });

check('פתק חדש מקוד: השם והתוכן נשלחים, וכל השאר כמו בפתק מ-➕', async () => {
  const { sb, m } = await fileManagerForCreate();
  const sent = [];
  sb.fetch = async (url, opts) => {
    sent.push({ url, opts });
    return createdResponse(`code-${sent.length}`);
  };
  await m.createNote();
  await m.createNote({ title: 'סיכום', content: '# כותרת\n\nגוף' }, { focus: false });
  const [plus, code] = sent;
  const [plusBody, codeBody] = [JSON.parse(plus.opts.body), JSON.parse(code.opts.body)];
  eq(code.url, plus.url, `אותו נתיב — ${plus.url}`);
  eq(codeBody.title, 'סיכום', 'השם');
  eq(sentContent(code), '# כותרת\n\nגוף', 'התוכן');
  eq('title' in plusBody, false, '➕ — בלי שם');
  eq(sentContent(plus), '', '➕ — ריק');
  for (const key of ['size', 'color', 'anchor_id', 'line_start', 'position']) {
    eq(JSON.stringify(codeBody[key]), JSON.stringify(plusBody[key]), `${key} — כמו ב-➕`);
  }
  eq(plusBody.anchor_id, '__floating__', 'בקרה: פתק על קובץ נולד צף');
});

check('פתק חדש מקוד: נכנס למשטח עם השם והתוכן, בלי פוקוס, והתשובה היא המזהה מהשרת', async () => {
  const { sb, m, renders } = await fileManagerForCreate();
  sb.fetch = async () => createdResponse('code-1');
  const out = await m.createNote({ title: 'סיכום', content: 'גוף' }, { focus: false });
  eq(JSON.stringify(out), JSON.stringify({ ok: true, id: 'code-1' }), 'התשובה');
  const entry = m.notes.get('code-1');
  eq(!!entry, true, 'הפתק על המשטח');
  eq(`${entry.data.title}|${entry.data.content}`, 'סיכום|גוף', 'עם השם והתוכן');
  eq(renders.map((r) => `${r.id}:${r.focus}`).join(), 'code-1:false', 'רונדר פעם אחת, בלי פוקוס');
  sb.fetch = async () => createdResponse('plus-1');
  await m.createNote();
  eq(renders[1] && renders[1].focus, true, '➕ — עם פוקוס, כמו קודם');
});

check('פתק חדש מקוד: סירוב של השרת חוזר לקורא עם הסטטוס והגוף, ושום פתק לא נכנס', async () => {
  const { sb, m, renders } = await fileManagerForCreate();
  sb.fetch = async () => ({ ok: false, status: 409, json: async () => ({ ok: false, error: 'note_quota_exceeded' }) });
  const out = await m.createNote({ title: 'סיכום', content: 'גוף' }, { focus: false });
  eq(out.ok, false, 'לא נוצר');
  eq(out.res && out.res.status, 409, 'הסטטוס');
  eq(out.data && out.data.error, 'note_quota_exceeded', 'הקוד');
  eq(renders.length, 0, 'ואין פתק על המשטח');
});

check('פתק חדש מקוד: גוף שאינו JSON הוא תשובה בלי יצירה; ביטול ורשת אינם תשובה', async () => {
  const { sb, m, renders } = await fileManagerForCreate();
  const failure = (name) => Object.assign(new Error(name), { name });
  sb.fetch = async () => ({ ok: false, status: 502, json: async () => { throw failure('SyntaxError'); } });
  const html = await m.createNote({ content: 'x' }, { focus: false });
  eq(`${html.ok}|${html.res && html.res.status}|${html.data}`, 'false|502|null', 'דף שגיאה — הסטטוס, ו-data ריק');
  sb.fetch = async () => { throw failure('AbortError'); };
  const aborted = await m.createNote({ content: 'x' }, { focus: false });
  eq(`${aborted.ok}|${aborted.error && aborted.error.name}|${'res' in aborted}`, 'false|AbortError|false', 'ביטול לפני תשובה');
  sb.fetch = async () => ({ ok: true, status: 201, json: async () => { throw failure('TypeError'); } });
  const cut = await m.createNote({ content: 'x' }, { focus: false });
  eq(`${cut.ok}|${cut.error && cut.error.name}`, 'false|TypeError', 'רשת שנקטעה באמצע הגוף');
  eq(renders.length, 0, 'ואף פתק לא נכנס');
});

check('פתק חדש מקוד: "נוצר" רק עם מזהה מהשרת — ובלי מזהה שום פתק לא נכנס', async () => {
  // תשובה ``{"ok": true}`` בלי מזהה: לקורא — לא נוצר (K11), ועל המשטח — כלום. נופל כשהפתק מרונדר בלי מזהה:
  // פתק כזה נשמר אחר כך ל-``/note/undefined`` (``_noteUrl``), ועם ➕ — "לא התקבל אישור" ליד פתק שעומד על המסך.
  const { sb, m, renders } = await fileManagerForCreate();
  sb.fetch = async () => ({ ok: true, status: 201, json: async () => ({ ok: true }) });
  const out = await m.createNote({ content: 'x' }, { focus: false });
  eq(out.ok, false, 'לא "נוצר"');
  eq(renders.length, 0, 'ואין פתק על המשטח');
  eq(m.notes.size, 0, 'ולא ברשימה של המנהל');
});

check('פתק חדש מקוד: פתק שהדגימה כבר הביאה בזמן הבקשה לא נכנס פעם שנייה', async () => {
  // נופל בלי הבדיקה ``this.notes.has`` ב-``createNote``: שני רינדורים לאותו מזהה, ושני אלמנטים על המשטח.
  const { sb, m, renders } = await fileManagerForCreate();
  sb.fetch = async () => {
    m._addNewNote({ id: 'code-1', content: 'גוף', title: 'סיכום', position: { x: 0, y: 0 } }, false);
    return createdResponse('code-1');
  };
  const out = await m.createNote({ title: 'סיכום', content: 'גוף' }, { focus: false });
  eq(renders.filter((r) => r.id === 'code-1').length, 1, 'רונדר פעם אחת');
  eq(out && out.ok, true, 'ונוצר');
});

check('פתק חדש מקוד: הסיגנל של הקורא מגיע לבקשה, וקריאה בלי סיגנל שולחת בלעדיו', async () => {
  // ➕ עצמו שולח עם תקרה (``createNoteFromButton``) — בבלוק "פתק מכפתור" שלמטה.
  const { sb, m } = await fileManagerForCreate();
  const inits = [];
  sb.fetch = async (_url, init) => { inits.push(init); return createdResponse(`n-${inits.length}`); };
  const signal = new AbortController().signal;
  await m.createNote({ content: 'x' }, { focus: false, signal });
  await m.createNote();
  eq(inits[0].signal, signal, 'הסיגנל של הקורא');
  eq('signal' in inits[1], false, 'בלי סיגנל — כמו קודם');
});

// ---------- פתק מכפתור: ➕ ו"הוסיפו פתק ראשון" — התנועה, התקרה וההודעות ----------
//
// ``createNoteFromButton``: הכפתור מגיב מיד, הבקשה יוצאת עם תקרה (``saveRequestSignal``), והפתק יוצא מהכפתור רק אחרי
// שהשרת אישר — בלי ``noteAppear``. כשהוא לא נוצר — הודעה לכל סיבה (``NOTE_CREATE_MESSAGES``). התנועה עצמה, השכבה
// והגאומטריה — בדפדפן (``tests/test_note_birth_browser.py``).

/** ``AnimUtils`` מדומה: רושם את הקריאות, ו-``canAnimate`` לפי ``motion`` (פחות תנועה — ``false``). */
function birthAnimUtils(motion = true) {
  const calls = { play: [] };
  return {
    calls,
    MOTION: {
      noteBirth: { duration: 650 },
      noteBirthContent: { duration: 300, delay: 330, easing: 'ease' },
      noteBirthPress: { duration: 220, easing: 'ease-out', scale: 0.9 },
    },
    canAnimate: () => motion,
    play: (nodes, frames, timing) => { calls.play.push({ nodes: Array.from(nodes), frames, timing }); return []; },
    springFromRect: () => null,
  };
}

/** כפתור מדומה עם מלבן על המסך. */
function fakeButton(rect = { left: 10, top: 700, width: 29, height: 23 }) {
  const btn = new FakeEl('button');
  btn.getBoundingClientRect = () => rect;
  return btn;
}

/** מנהל של קובץ עם ``AnimUtils`` מדומה, ורשמים: מה שנכנס למכל (ועם איזה ``animation``), וההודעות. */
async function birthManager(motion = true) {
  const env = await fileManagerForCreate();
  const AU = birthAnimUtils(motion);
  env.sb.window.AnimUtils = AU;
  const inserted = [];
  const append = env.m.container.appendChild;
  env.m.container.appendChild = function appendChild(child) {
    if (child && child.dataset && child.dataset.noteId) inserted.push({ id: child.dataset.noteId, animation: child.style.animation });
    return append.call(this, child);
  };
  const notified = [];
  env.m._notify = (message, type) => { notified.push({ message, type }); };
  return Object.assign(env, { AU, inserted, notified });
}

check('פתק מכפתור: ➕ ו"הוסיפו פתק ראשון" נכנסים בלי noteAppear; "שמור כפתק" והעדכון החי — כמו קודם', async () => {
  // נופל כש-``_addNewNote`` אינו מעביר את ``noEntrance``, או כשכל פתק חדש מקבל אותו.
  const { sb, m, inserted } = await birthManager();
  sb.fetch = async () => createdResponse('from-plus');
  const out = await m.createNoteFromButton(fakeButton());
  eq(out && out.ok, true, 'נוצר');
  sb.fetch = async () => createdResponse('from-summary');
  await m.createNote({ title: 'סיכום', content: 'גוף' }, { focus: false });
  m._applyFetchedNote('from-poll', { ok: true, status: 200,
    note: { id: 'from-poll', file_id: 'create-file', content: 'סוכן', position: { x: 0, y: 0 } } });
  eq(m.notes.has('from-poll'), true, 'בקרה: העדכון החי הכניס את הפתק');
  const animation = Object.fromEntries(inserted.map((r) => [r.id, r.animation || '']));
  eq(JSON.stringify(animation), JSON.stringify({ 'from-plus': 'none', 'from-summary': '', 'from-poll': '' }),
     'animation כשהפתק נכנס למכל');
});

check('פתק מכפתור: כשביקשו פחות תנועה, או כשהכפתור אינו מצויר — הפתק נכנס כמו קודם', async () => {
  const reduced = await birthManager(false);
  reduced.sb.fetch = async () => createdResponse('reduced');
  await reduced.m.createNoteFromButton(fakeButton());
  eq(reduced.inserted.map((r) => r.animation || '').join('|'), '', 'פחות תנועה — noteAppear');
  eq(reduced.inserted.length, 1, 'בקרה: הפתק נכנס');
  const hidden = await birthManager();
  hidden.sb.fetch = async () => createdResponse('hidden');
  await hidden.m.createNoteFromButton(fakeButton({ left: 0, top: 0, width: 0, height: 0 }));
  eq(hidden.inserted.map((r) => r.animation || '').join('|'), '', 'כפתור בלי מלבן — noteAppear');
  eq(hidden.inserted.length, 1, 'בקרה: הפתק נכנס');
});

check('פתק מכפתור: הכפתור מתכווץ מיד, לפני שהשרת ענה — ב-scale, בתזמון של noteBirthPress', async () => {
  const { sb, m, AU } = await birthManager();
  let answer;
  sb.fetch = () => new Promise((resolve) => { answer = resolve; });
  const btn = fakeButton();
  const run = m.createNoteFromButton(btn);
  eq(AU.calls.play.length, 1, 'הלחיצה רצה לפני התשובה');
  const [press] = AU.calls.play;
  eq(press.nodes[0], btn, 'על הכפתור');
  eq(press.frames.map((f) => f.scale).join(), '1,0.9,1', 'מתכווץ וחוזר');
  eq(press.timing, AU.MOTION.noteBirthPress, 'התזמון');
  answer(createdResponse('pressed'));
  await run;
});

check('פתק מכפתור: הבקשה יוצאת עם תקרת הזמן של saveRequestSignal', async () => {
  const { sb, m } = await birthManager();
  const made = [];
  sb.AbortSignal = { timeout: (ms) => { const c = new AbortController(); made.push({ ms, signal: c.signal }); return c.signal; } };
  let init = null;
  sb.fetch = async (_url, i) => { init = i; return createdResponse('deadline'); };
  try {
    await m.createNoteFromButton(fakeButton());
  } finally {
    delete sb.AbortSignal;
  }
  eq(made.length, 1, 'תקרה אחת');
  eq(init && init.signal, made[0].signal, 'הסיגנל שלה הוא של הבקשה');
});

check('פתק מכפתור: לכל סיבה ההודעה שלה, ובהצלחה אין הודעה', async () => {
  // הטקסטים מהמקור — ``window.StickyNotesCreateMessages`` — ולא מוקלדים כאן. 401 — כמו בשאר הפעולות של הפתק.
  const { sb, m, notified } = await birthManager();
  const M = sb.window.StickyNotesCreateMessages;
  const reply = (status, body) => async () => ({ ok: status < 300, status, json: async () => body });
  const failure = (name) => async () => { throw Object.assign(new Error(name), { name }); };
  const cases = [
    ['תקרה מלאה', reply(409, { ok: false, error: 'note_quota_exceeded' }), M.note_quota_exceeded],
    ['ספירה שנכשלה', reply(409, { ok: false, error: 'note_quota_unknown' }), M.note_quota_unknown],
    ['שגיאת שרת', reply(500, { ok: false, error: 'Failed to create note' }), M.failed],
    ['סירוב אחר', reply(400, { ok: false, error: 'content_too_long', max: 1 }), M.failed],
    ['דף שגיאה שאינו JSON', async () => ({ ok: false, status: 502, json: async () => { throw Object.assign(new Error('x'), { name: 'SyntaxError' }); } }), M.failed],
    ['החיבור פג', reply(401, { ok: false, error: 'Unauthorized' }), m._threadErrorMessage({ status: 401, data: {} }, false)],
    ['אין רשת', failure('TypeError'), M.network],
    ['חריגה אחרת', failure('RangeError'), M.failed],
    // השרת אמר "נוצר" ולא נתן מזהה: אולי הפתק כן נוצר, ולכן לא "לא נוצר" — אותה הודעה כמו בקשה שלא חזרה.
    ['"נוצר" בלי מזהה', reply(201, { ok: true }), M.unconfirmed],
  ];
  for (const [what, fetchImpl, expected] of cases) {
    sb.fetch = fetchImpl;
    notified.length = 0;
    const out = await m.createNoteFromButton(fakeButton());
    eq(out && out.ok, false, `${what}: לא נוצר`);
    eq(JSON.stringify(notified), JSON.stringify([{ message: expected, type: 'error' }]), what);
  }
  sb.fetch = async () => createdResponse('fine');
  notified.length = 0;
  await m.createNoteFromButton(fakeButton());
  eq(notified.length, 0, 'הצלחה — בלי הודעה');
  eq(Object.values(M).every((text) => typeof text === 'string' && text.length > 0), true, 'כל ההודעות קיימות');
});

check('פתק מכפתור: בקשה שלא חוזרת — התקרה מבטלת אותה, וההודעה היא "לא התקבל אישור", ולא "לא נוצר"', async () => {
  // נופל בלי סיגנל לבקשה (ההודעה לא מגיעה לעולם), או כשביטול נקרא "אין חיבור".
  const { sb, m, notified } = await birthManager();
  let deadline = null;
  sb.AbortSignal = { timeout: () => { deadline = new AbortController(); return deadline.signal; } };
  sb.fetch = (_url, init) => new Promise((_resolve, reject) => {
    init.signal.addEventListener('abort', () => reject(init.signal.reason));
  });
  try {
    const run = m.createNoteFromButton(fakeButton());
    await new Promise((resolve) => setTimeout(resolve, 0));
    eq(notified.length, 0, 'בקרה: עוד מחכה');
    deadline.abort(new DOMException('signal timed out', 'TimeoutError'));
    await run;
  } finally {
    delete sb.AbortSignal;
  }
  eq(JSON.stringify(notified), JSON.stringify([{ message: sb.window.StickyNotesCreateMessages.unconfirmed, type: 'error' }]));
});

check('פתק מכפתור: נגיעה בפתק, מקש בו, ירידה שלו ופירוק — מסיימים את התנועה מיד', async () => {
  // התנועה עצמה רצה בדפדפן; כאן — מי מסיים אותה. נופל כשאחד המסלולים אינו קורא ל-``_finishNoteGrowth``.
  const { m } = await birthManager();
  const fakeAnim = () => ({ cancelled: false, cancel() { this.cancelled = true; } });
  const growing = (id) => {
    m._renderNote({ id, content: '', position: { x: 0, y: 0 } });
    const entry = m.notes.get(id);
    entry.growth = { flight: fakeAnim(), hold: fakeAnim() };
    return { entry, growth: entry.growth };
  };
  const done = ({ entry, growth }) => growth.flight.cancelled && growth.hold.cancelled && entry.growth === null;
  const touched = growing('touch');
  touched.entry.el._fire('pointerdown', { target: touched.entry.el });
  eq(done(touched), true, 'נגיעה');
  eq(touched.entry.el._listenerOpts.pointerdown && touched.entry.el._listenerOpts.pointerdown.capture, true, 'בשלב הלכידה');
  const typed = growing('type');
  typed.entry.el._fire('keydown', { target: typed.entry.el, key: 'a' });
  eq(done(typed), true, 'מקש');
  const removed = growing('removed');
  m._removeNoteLocally(removed.entry.el);
  eq(removed.growth.flight.cancelled && removed.growth.hold.cancelled, true, 'ירידה מהמסך');
  const cleared = growing('cleared');
  m._clearAllNotes();
  eq(cleared.growth.flight.cancelled && cleared.growth.hold.cancelled, true, 'פירוק');
});

// ---------- החותמת "הוחלט בלעדיך" ----------
//
// סוכן מדליק אותה דרך ה-MCP; הפתק מציג אותה במקום אחד משלושה (``stampPlacement``), מעביר אותה לשורת השם בנגיעה הראשונה
// ושולח "נראתה", ומכבה אותה בלחיצה — שתי הבקשות על ההדלקה שהמסך הציג. מה שרק דפדפן עונה עליו — המקום והגודל, התנועה,
// הניגודיות והערכות — ב-``tests/test_decision_stamp_browser.py``.

const LIT = '2026-12-15T08:30:12.345+00:00';
const RELIT = '2026-12-15T08:33:12.345+00:00';
/** האסימונים של ההדלקה ושל הדלקה חוזרת — בצורה של ``new_decision_stamp_id``. */
const TOK = '0123456789abcdef0123456789abcdef';
const RETOK = 'fedcba9876543210fedcba9876543210';
const STAMP_ID = '6ad28b63a89ec90949f8f0aa';
const stampRequests = (requests) => requests.filter((r) => r.url.includes('/decision-stamp/'));

/** פתק לוח עם חותמת, בסביבה שרושמת בקשות. ``answer`` — מה השרת עונה ל"נראתה" ולכיבוי. */
async function stampedNote(answer, note) {
  const env = archiveSandbox((req) => (req.url.includes('/decision-stamp/') ? answer(req) : [200, { ok: true }]));
  const m = new env.sb.window.StickyNotesManager({ board: 'stamp-board' });
  await tick();
  m._renderNote(Object.assign({
    id: STAMP_ID, content: 'תוכנית', title: '', position: { x: 0, y: 0 }, board_id: 'stamp-board',
    decided_without_you_at: LIT, decided_without_you_id: TOK, decided_without_you_seen: false,
  }, note));
  const el = m.notes.get(STAMP_ID).el;
  return { env, m, el };
}

check('חותמת: שמות השדות בדפדפן זהים לשמות בפייתון ולתשובת השרת', () => {
  const field = /^DECISION_STAMP_ID_FIELD\s*=\s*"([^"]+)"/m.exec(PY_SRC)[1];
  const src = fs.readFileSync(MODULE_PATH, 'utf8');
  eq(/const DECISION_STAMP_ID = '([^']+)';/.exec(src)[1], field, 'האסימון של ההדלקה');
  const api = fs.readFileSync(path.join(__dirname, '..', 'webapp', 'sticky_notes_api.py'), 'utf8');
  const seen = /const DECISION_STAMP_SEEN = '([^']+)';/.exec(src)[1];
  eq(api.includes(`'${seen}': state.seen`), true, `"נראתה" — ${seen} בתשובה של הוובאפ (_decision_stamp_out)`);
});

check('חותמת: המקום — מצב, מיזעור ומקום בשורת השם', () => {
  const { stampPlacement, decisionStampOf } = sandbox.window.StickyNotesStamp;
  const lit = { id: TOK, seen: false };
  const seen = { id: TOK, seen: true };
  eq(stampPlacement({ id: null, seen: false }, { titleRoom: true }), 'none', 'כבויה');
  eq(stampPlacement(lit, { titleRoom: true }), 'over', 'עוד לא נראתה — מעל הטקסט, גם כשיש מקום בשורת השם');
  eq(stampPlacement(seen, { titleRoom: true }), 'title', 'נראתה — שורת השם');
  eq(stampPlacement(seen, { titleRoom: false }), 'ring', 'נראתה, ואין מקום — טבעת');
  eq(stampPlacement(lit, { minimized: true, titleRoom: true }), 'title', 'ממוזער: אין גוף — שורת השם, גם כשלא נראתה');
  eq(stampPlacement(lit, { minimized: true, titleRoom: false }), 'none', 'ממוזער בלי מקום — לא מוצגת עד שפותחים');
  eq(stampPlacement(seen, { minimized: true, titleRoom: false }), 'none', 'וגם כשנראתה');
  // U3: מה שהגיע מהשרת
  eq(decisionStampOf({ decided_without_you_id: TOK, decided_without_you_seen: true }).seen, true, 'נראתה');
  eq(decisionStampOf({ decided_without_you_id: TOK, decided_without_you_seen: 'true' }).seen, false, '"true" כמחרוזת אינו נראתה');
  eq(decisionStampOf({ decided_without_you_id: null, decided_without_you_seen: true }).seen, false, 'נראתה בלי חותמת — לא');
  eq(decisionStampOf({ decided_without_you_id: 5 }).id, null, 'אסימון שאינו מחרוזת — אין חותמת');
  eq(decisionStampOf({ decided_without_you_id: '' }).id, null, 'מחרוזת ריקה — אין חותמת');
  eq(decisionStampOf({ decided_without_you_at: LIT }).id, null, 'זמן בלי אסימון — אין חותמת: הזמן אינו הזהות');
  eq(decisionStampOf(null).id, null, 'אין פתק');
});

check('חותמת: פתק שלא נראתה בו מציג אותה מעל הטקסט, כתמונה עם שם ולא ככפתור', async () => {
  const { el } = await stampedNote(() => [200, { ok: true }]);
  const over = el.querySelector('.sticky-stamp-over');
  eq(!!over, true, 'מעל הטקסט');
  eq(over.tagName, 'div', 'לא כפתור');
  eq(over.getAttribute('role'), 'img', 'role=img');
  eq(over.getAttribute('aria-label'), 'יש בפתק החלטות שהתקבלו בלעדיך', 'השם הנגיש');
  eq(el.querySelector('.sticky-stamp-ring'), null, 'בלי טבעת');
  eq(over.parentNode.className, 'sticky-stamp-layer', 'בשכבה של הפתק');
  eq(over.parentNode.parentNode, el, 'שהיא ילד ישיר של הפתק');
  eq(el.classList.contains('has-decision-stamp'), true, 'הפתק מסומן');
});

check('חותמת: פתק בלי חותמת — אין שכבה ואין כפתור', async () => {
  const { el } = await stampedNote(() => [200, { ok: true }], { decided_without_you_at: null, decided_without_you_id: null });
  eq(el.querySelector('.sticky-stamp-over'), null, 'אין');
  eq(el.querySelector('.sticky-stamp-title'), null, 'אין בשורת השם');
  eq(el.classList.contains('has-decision-stamp'), false, 'לא מסומן');
});

check('חותמת: הנגיעה הראשונה מעבירה אותה לשורת השם ושולחת "נראתה" על ההדלקה שהוצגה — ונגיעה שנייה לא', async () => {
  const { env, m, el } = await stampedNote(() => [200, { ok: true, outcome: 'seen', decided_without_you_at: LIT, decided_without_you_id: TOK, decided_without_you_seen: true }]);
  m._stampTitleRoom = () => true;
  el._listeners.pointerdown({});
  eq(el.querySelector('.sticky-stamp-over'), null, 'ירדה מעל הטקסט — מיד, בלי לחכות לשרת');
  eq(el.querySelector('.sticky-stamp-title').style.display, '', 'בשורת השם');
  await tick(); await tick();
  const sent = stampRequests(env.requests);
  eq(sent.length, 1, 'בקשה אחת');
  eq(sent[0].url, `/api/sticky-notes/note/${STAMP_ID}/decision-stamp/seen`, 'הכתובת');
  eq(sent[0].method, 'POST', 'POST');
  eq(sent[0].body.stamp_id, TOK, 'ההדלקה שהוצגה — האסימון, כמו שהשרת שלח אותו');
  el._listeners.pointerdown({});
  await tick();
  eq(stampRequests(env.requests).length, 1, 'נגיעה שנייה אינה שולחת שוב');
});

check('חותמת: מקש בתוך הפתק הוא נגיעה', async () => {
  const { env, el } = await stampedNote(() => [200, { ok: true }]);
  el._listeners.keydown({});
  await tick();
  eq(stampRequests(env.requests).length, 1, '"נראתה" נשלח');
  eq(el._listenerOpts.keydown.capture, true, 'בשלב הלכידה');
  eq(el._listenerOpts.pointerdown.capture, true, 'וגם הלחיצה');
});

check('חותמת: בלי מקום בשורת השם — הטבעת, והיא כפתור כיבוי', async () => {
  const { m, el } = await stampedNote(() => [200, { ok: true }]);
  m._stampTitleRoom = () => false;
  el._listeners.pointerdown({});
  const ring = el.querySelector('.sticky-stamp-ring');
  eq(!!ring, true, 'טבעת');
  eq(ring.tagName, 'button', 'כפתור');
  eq(ring.getAttribute('aria-label'), 'הוחלט בלעדיך — לחיצה מכבה את החותמת', 'השם הנגיש');
});

check('חותמת: "נראתה" שנענה relit — סוכן הדליק שוב, והחותמת חוזרת מעל הטקסט', async () => {
  const { m, el } = await stampedNote(() => [200, { ok: true, outcome: 'relit', decided_without_you_at: RELIT, decided_without_you_id: RETOK, decided_without_you_seen: false }]);
  m._stampTitleRoom = () => true;
  el._listeners.pointerdown({});
  await tick(); await tick();
  eq(m.notes.get(STAMP_ID).data.decided_without_you_id, RETOK, 'ההדלקה החדשה');
  eq(!!el.querySelector('.sticky-stamp-over'), true, 'שוב מעל הטקסט');
});

check('חותמת: כיבוי — יורדת מיד, ונשלח כיבוי על ההדלקה שהוצגה', async () => {
  const { env, m, el } = await stampedNote(
    () => [200, { ok: true, outcome: 'cleared', decided_without_you_at: null, decided_without_you_id: null, decided_without_you_seen: false }],
    { decided_without_you_seen: true });
  m._stampTitleRoom = () => true;
  m._syncStamp(el);
  const btn = el.querySelector('.sticky-stamp-title');
  btn._listeners.click(clickEv());
  eq(el.querySelector('.sticky-stamp-title'), null, 'ירדה מיד');
  await tick(); await tick();
  const sent = stampRequests(env.requests);
  eq(sent.length, 1, 'בקשה אחת');
  eq(sent[0].url, `/api/sticky-notes/note/${STAMP_ID}/decision-stamp/clear`, 'כיבוי');
  eq(sent[0].body.stamp_id, TOK, 'על ההדלקה שהוצגה');
  eq(m.notes.get(STAMP_ID).data.decided_without_you_id, null, 'כבויה');
  eq(env.toasts.length, 0, 'בלי הודעה');
});

check('חותמת: כיבוי שנענה relit — החותמת חוזרת מעל הטקסט, עם הודעה', async () => {
  const { env, m, el } = await stampedNote(
    () => [200, { ok: true, outcome: 'relit', decided_without_you_at: RELIT, decided_without_you_id: RETOK, decided_without_you_seen: false }],
    { decided_without_you_seen: true });
  m._stampTitleRoom = () => true;
  m._syncStamp(el);
  el.querySelector('.sticky-stamp-title')._listeners.click(clickEv());
  await tick(); await tick();
  eq(m.notes.get(STAMP_ID).data.decided_without_you_id, RETOK, 'ההדלקה החדשה נשארה');
  eq(!!el.querySelector('.sticky-stamp-over'), true, 'מעל הטקסט');
  eq(env.toasts.length, 1, 'הודעה');
});

check('חותמת: כיבוי שנכשל מחזיר אותה למקומה, עם הודעה; 404 — רק הודעה', async () => {
  const failed = await stampedNote(() => [500, { ok: false }], { decided_without_you_seen: true });
  failed.m._stampTitleRoom = () => true;
  failed.m._syncStamp(failed.el);
  failed.el.querySelector('.sticky-stamp-title')._listeners.click(clickEv());
  await tick(); await tick();
  eq(failed.m.notes.get(STAMP_ID).data.decided_without_you_id, TOK, 'חזרה');
  eq(failed.el.querySelector('.sticky-stamp-title').style.display, '', 'בשורת השם');
  eq(failed.env.toasts[0].type, 'error', 'הודעת כשל');
  const gone = await stampedNote(() => [404, { ok: false, error: 'note_not_found' }], { decided_without_you_seen: true });
  gone.m._stampTitleRoom = () => true;
  gone.m._syncStamp(gone.el);
  gone.el.querySelector('.sticky-stamp-title')._listeners.click(clickEv());
  await tick(); await tick();
  eq(gone.m.notes.get(STAMP_ID).data.decided_without_you_id, null, 'לא חוזרת — הפתק נמחק');
  eq(gone.env.toasts[0].message, 'הפתק כבר לא קיים.', 'ההודעה');
});

check('חותמת: מצב מהשרת — פיוס ודגימה מדליקים ומכבים; קריאה ישנה, קריאה בלי מספר ובקשה באוויר אינן נוגעות בה', async () => {
  const { m, el } = await stampedNote(() => [200, { ok: true }], { decided_without_you_at: null, decided_without_you_id: null });
  const entry = m.notes.get(STAMP_ID);
  // דגימה — גם כשיש שמירה בתור (החותמת אינה עריכה)
  m._pending.set(STAMP_ID, { content: 'מקומי' });
  await m._applyVersions([{ id: STAMP_ID, updated_at: 'T-other', color: '#ffffcc', decided_without_you_at: LIT,
                            decided_without_you_id: TOK, decided_without_you_seen: false }],
    { isCurrent: () => true }, m._nextReadSeq());
  m._pending.delete(STAMP_ID);
  eq(entry.data.decided_without_you_id, TOK, 'הדגימה הדליקה');
  eq(!!el.querySelector('.sticky-stamp-over'), true, 'ומוצגת');
  // שורה בלי השדה — "לא ידוע", לא "כבויה"
  m._applyServerStamp(entry, { id: STAMP_ID }, m._nextReadSeq());
  eq(entry.data.decided_without_you_id, TOK, 'שדה שלא הגיע אינו כיבוי');
  // בלי מספר קריאה — פיוס חוזר של עדכון שנשמר — אין החלה
  m._applyServerStamp(entry, { decided_without_you_id: null, decided_without_you_seen: false });
  eq(entry.data.decided_without_you_id, TOK, 'בלי מספר קריאה אין ראיה לטריות');
  // קריאה שיצאה לפני תשובה של כיבוי או "נראתה"
  const old = m._nextReadSeq();
  m._takeStampAnswer(entry, { decided_without_you_id: TOK, decided_without_you_seen: false });
  m._applyServerStamp(entry, { decided_without_you_id: null }, old);
  eq(entry.data.decided_without_you_id, TOK, 'קריאה ישנה אינה מכבה');
  // בקשה באוויר
  entry.stampInFlight = 1;
  m._applyServerStamp(entry, { decided_without_you_id: null }, m._nextReadSeq());
  eq(entry.data.decided_without_you_id, TOK, 'בזמן בקשה — התשובה שלה מכריעה');
  entry.stampInFlight = 0;
  // פיוס של פתק מלא
  m._reconcileServerNote({ id: STAMP_ID, content: 'תוכנית', title: '', color: 'yellow', board_id: 'stamp-board',
                           decided_without_you_at: null, decided_without_you_id: null, decided_without_you_seen: false },
                         'poll', m._nextReadSeq());
  eq(entry.data.decided_without_you_id, null, 'הפיוס כיבה');
  eq(el.querySelector('.sticky-stamp-over'), null, 'ולא מוצגת');
});

check('חותמת: מונה משלה — קריאה מלאה ישנה מהדגימה אינה מחזירה חותמת שכובתה, והתוכן שלה עדיין נקלט', async () => {
  // הקריאה המלאה יצאה ראשונה ונענתה אחרונה. הדגימה, שיצאה אחריה, כבר הראתה שהחותמת כבויה (מכשיר אחר כיבה). המונה של
  // התוכן (``readSeq``) אינו פוסל את הקריאה — הדגימה לא הביאה תוכן — ולכן התוכן שלה נקלט; החותמת שבה ישנה מהמונה של
  // החותמת (``stampSeq``), ונשארת כבויה. בלי מונה משלה, הפיוס היה מחזיר אותה.
  const { m, el } = await stampedNote(() => [200, { ok: true }]);
  const entry = m.notes.get(STAMP_ID);
  const fullRead = m._nextReadSeq();
  const poll = m._nextReadSeq();
  await m._applyVersions([{ id: STAMP_ID, updated_at: entry.data.updated_at, color: '#ffffcc', decided_without_you_at: null,
                            decided_without_you_id: null, decided_without_you_seen: false }],
    { isCurrent: () => true }, poll);
  eq(entry.data.decided_without_you_id, null, 'הדגימה כיבתה');
  const outcome = m._reconcileServerNote({ id: STAMP_ID, content: 'תוכנית חדשה', title: '', color: 'yellow',
    board_id: 'stamp-board', updated_at: 'T-new', decided_without_you_at: LIT, decided_without_you_id: TOK,
    decided_without_you_seen: false }, 'poll', fullRead);
  eq(outcome !== 'stale', true, `התוכן של הקריאה נקלט (${outcome})`);
  eq(el.querySelector('.sticky-note-content').value, 'תוכנית חדשה', 'התוכן החדש במסך');
  eq(entry.data.decided_without_you_id, null, 'החותמת נשארה כבויה');
  eq(el.querySelector('.sticky-stamp-over'), null, 'ולא מוצגת');
});

check('חותמת: יציאה מעריכה מחילה את העדכון שחיכה — ולא את החותמת שבו, שכבר הוחלה כשהגיע', async () => {
  const { m, el } = await stampedNote(
    () => [200, { ok: true, outcome: 'cleared', decided_without_you_at: null, decided_without_you_id: null, decided_without_you_seen: false }],
    { decided_without_you_seen: true });
  const entry = m.notes.get(STAMP_ID);
  m._stampTitleRoom = () => true;
  m._syncStamp(el);
  // עדכון שהגיע בזמן עריכה ונשמר — והחותמת בו היא זו שהייתה אז
  entry.remote = { id: STAMP_ID, content: 'תוכנית', title: '', color: 'yellow', board_id: 'stamp-board',
                   decided_without_you_at: LIT, decided_without_you_id: TOK, decided_without_you_seen: true };
  el.querySelector('.sticky-stamp-title')._listeners.click(clickEv());
  await tick(); await tick();
  eq(entry.data.decided_without_you_id, null, 'כובתה');
  m._afterEditExit(el);
  eq(entry.data.decided_without_you_id, null, 'היציאה מעריכה אינה מחזירה אותה');
  eq(el.querySelector('.sticky-stamp-title'), null, 'ואין חותמת בשורת השם');
});

check('חותמת: בפתק ממוזער לחיצה על החותמת מכבה בלחיצה אחת — בלי "נראתה" לפניה, גם מהמקלדת', async () => {
  for (const how of ['pointer', 'key']) {
    const { env, m, el } = await stampedNote(
      (req) => [200, req.url.endsWith('/clear')
        ? { ok: true, outcome: 'cleared', decided_without_you_at: null, decided_without_you_id: null, decided_without_you_seen: false }
        : { ok: true, outcome: 'seen', decided_without_you_at: LIT, decided_without_you_id: TOK, decided_without_you_seen: true }]);
    m._stampTitleRoom = () => true;
    el.classList.add('is-minimized');
    eq(m._syncStamp(el), 'title', `${how}: ממוזער, ועוד לא נראתה — בשורת השם, ככפתור`);
    const btn = el.querySelector('.sticky-stamp-title');
    // האירועים כמו שהדפדפן מעביר אותם: הלכידה של הפתק קודם, ואז הכפתור
    if (how === 'pointer') el._listeners.pointerdown({ target: btn });
    else el._listeners.keydown({ target: btn, key: 'Enter' });
    btn._listeners.click(clickEv());
    await tick(); await tick();
    const sent = stampRequests(env.requests);
    eq(sent.map((r) => r.url.split('/').pop()).join(','), 'clear', `${how}: בקשה אחת — כיבוי`);
    eq(sent[0].body.stamp_id, TOK, `${how}: על ההדלקה שהוצגה`);
    eq(m.notes.get(STAMP_ID).data.decided_without_you_id, null, `${how}: כבויה`);
  }
});

check('חותמת: כיבוי בזמן ש"נראתה" באוויר אינו נבלע, ותשובת ה"נראתה" שמגיעה אחריו אינה מחזירה אותה', async () => {
  const { env, m, el } = await stampedNote(() => [200, { ok: true }]);
  m._stampTitleRoom = () => true;
  let releaseSeen = null;
  env.sb.fetch = async (url, init) => {
    const req = { url: String(url), method: init.method, body: JSON.parse(init.body) };
    env.requests.push(req);
    if (req.url.endsWith('/seen')) {
      await new Promise((resolve) => { releaseSeen = resolve; });
      // "נראתה" נכתב לפני הכיבוי בשרת — והתשובה שלו, עם המצב שלפני הכיבוי, מגיעה אחרונה
      return { ok: true, status: 200, json: async () => ({ ok: true, outcome: 'seen', decided_without_you_at: LIT,
                                                           decided_without_you_id: TOK, decided_without_you_seen: true }) };
    }
    return { ok: true, status: 200, json: async () => ({ ok: true, outcome: 'cleared', decided_without_you_at: null,
                                                         decided_without_you_id: null, decided_without_you_seen: false }) };
  };
  el._listeners.pointerdown({ target: el });
  await tick();
  eq(typeof releaseSeen, 'function', '"נראתה" באוויר');
  el.querySelector('.sticky-stamp-title')._listeners.click(clickEv());
  await tick(); await tick();
  eq(stampRequests(env.requests).map((r) => r.url.split('/').pop()).join(','), 'seen,clear', 'הכיבוי יצא מיד');
  eq(m.notes.get(STAMP_ID).data.decided_without_you_id, null, 'כבויה');
  releaseSeen();
  await tick(); await tick(); await tick();
  eq(m.notes.get(STAMP_ID).data.decided_without_you_id, null, 'תשובת ה"נראתה" שנדחקה אינה מוחלת');
  eq(el.querySelector('.sticky-stamp-title'), null, 'ואין חותמת');
  eq(m.notes.get(STAMP_ID).stampInFlight, 0, 'אין בקשה באוויר');
});

check('חותמת: מיזעור מעביר אותה מעל הטקסט לשורת השם, ופתיחה מחזירה', async () => {
  const { m, el } = await stampedNote(() => [200, { ok: true }]);
  m._stampTitleRoom = () => true;
  el.classList.add('is-minimized');
  eq(m._syncStamp(el), 'title', 'ממוזער — שורת השם');
  eq(el.querySelector('.sticky-stamp-over'), null, 'לא מעל הטקסט');
  el.classList.remove('is-minimized');
  eq(m._syncStamp(el), 'over', 'נפתח בלי נגיעה — שוב מעל הטקסט');
});

check('חותמת: הכרטיס בעמוד הקבצים — טבעת בפס העליון ושם נגיש, ובלי כפתור בתוך כפתור', () => {
  // הכרטיס קורא את החותמת מהפתק עצמו (``window.StickyNotesStamp`` של ``sticky-notes.js``, שכבר נטען בסנדבוקס הזה) —
  // ולכן הבדיקה כאן ולא ב-``files-page-notes.test.js``, שבו המנהל מוחלף ברשם. ``style.setProperty`` — הכרטיס מציב את
  // הצבע כטוקן, ו-``FakeEl`` של הקובץ הזה אינו מממש אותו; ההחלפה מוחזרת גם כשבדיקה נכשלת באמצע.
  const cardsSrc = fs.readFileSync(path.join(__dirname, '..', 'webapp', 'static', 'js', 'note-cards.js'), 'utf8');
  vm.runInContext(cardsSrc, vm.createContext(sandbox));
  const Cards = sandbox.window.NoteCards;
  const make = sandbox.document.createElement;
  sandbox.document.createElement = (tag) => {
    const node = make(tag);
    node.style.setProperty = (k, v) => { node.style[k] = String(v); };
    return node;
  };
  try {
    const lit = Cards.buildCard({ id: 'c1', title: 'תוכנית', color: '#ffffcc', decided_without_you_id: TOK },
      { variant: 'files-page-card', decisionStamp: true });
    const ring = lit.querySelector('.files-page-card-stamp');
    eq(!!ring, true, 'טבעת');
    eq(ring.parentNode.className, 'archive-card-band', 'בפס העליון');
    eq(ring.tagName, 'span', 'לא כפתור');
    eq(ring.getAttribute('aria-hidden'), 'true', 'מקשטת');
    eq(lit.getAttribute('aria-label'), 'תוכנית — יש בפתק החלטות שהתקבלו בלעדיך', 'השם הנגיש');
    const plain = Cards.buildCard({ id: 'c2', title: 'רגיל', color: '#ffffcc', decided_without_you_id: null },
      { variant: 'files-page-card', decisionStamp: true });
    eq(plain.querySelector('.files-page-card-stamp'), null, 'בלי חותמת — בלי טבעת');
    eq(plain.getAttribute('aria-label'), null, 'ובלי שם נגיש משלו');
    const archive = Cards.buildCard({ id: 'c3', title: 'ארכיון', color: '#ffffcc', decided_without_you_id: TOK }, {});
    eq(archive.querySelector('.files-page-card-stamp'), null, 'בארכיון — לא');
  } finally {
    sandbox.document.createElement = make;
  }
});

// -- ההודעה "אין חיבור לשרת" (``offline-notice.js``) --
//
// המנהל מחליט **מתי**: שמירה של תוכן או שם שנכשלה בגלל ניתוק מכניסה את הפתק להודעה, ותשובה של השרת מוציאה אותו. הרכיב עצמו
// (DOM, מיקום, קצב) נבדק ב-``tests/offline-notice.test.js`` ובדפדפן (``tests/test_offline_notice_browser.py``). כאן הרכיב
// מוחלף ברשם שזוכר מה נקרא בו, וההכרעה "מה נחשב ניתוק" היא של המודול האמיתי.

const OFFLINE_NOTICE_PATH = path.join(__dirname, '..', 'webapp', 'static', 'js', 'offline-notice.js');
const OFFLINE_REAL = (() => {
  const sb = { window: {} };
  vm.createContext(sb);
  vm.runInContext(fs.readFileSync(OFFLINE_NOTICE_PATH, 'utf8'), sb);
  return sb.window.CkOfflineNotice;
})();
// **מותקן פעם אחת לכל הסנדבוקס, ולא מוחלף סביב כל בדיקה:** הבדיקות כאן אסינכרוניות ורצות לצד אחרות, והחלפה גלובלית
// הייתה זולגת ביניהן. כל בדיקה נבדקת דרך הרשם של המנהל שלה בלבד (``mgr._offlineNotice``).
sandbox.window.CkOfflineNotice = {
  isDisconnectStatus: OFFLINE_REAL.isDisconnectStatus,
  cornerLocator: (obstacles) => ({ obstacles }),
  create(opts) {
    const calls = [];
    return {
      opts, calls,
      offline() { calls.push('offline'); },
      reconnected() { calls.push('reconnected'); },
      dismiss() { calls.push('dismiss'); },
      destroy() { calls.push('destroy'); },
    };
  },
};
const offlineMgrs = {
  file: new StickyNotesManager('offline-file'),
  board: new StickyNotesManager({ board: 'offline-board' }),
};
// הטעינה ברקע של המנהלים החדשים מוחקת פתקים שנרשמו ידנית — ממתינים לה (ראו "מוקש בהארנס" למעלה).
await new Promise((resolve) => setTimeout(resolve, 0));

/** פתק שהתוכן שבמסך שלו שונה ממה שהשרת מחזיק — כלומר יש בו תוכן שלא נשמר (``_dirtyFields``). */
function dirtyNote(mgr, id) {
  const n = registerNote(mgr, id, 'מה שבשרת');
  n.ta.value = 'מה שהוקלד';
  return n;
}
const netDown = async () => { throw new TypeError('Failed to fetch'); };
const statusOf = (status) => async () => ({ ok: status >= 200 && status < 300, status, json: async () => ({ ok: status < 300 }) });
const noticeCalls = (mgr) => (mgr._offlineNotice ? mgr._offlineNotice.calls.slice() : []);

check('אין חיבור לשרת: שמירת תוכן שלא הושלמה מכניסה את הפתק להודעה', async () => {
  const mgr = new StickyNotesManager('offline-net');
  await new Promise((resolve) => setTimeout(resolve, 0));
  const n = dirtyNote(mgr, 'on-net');
  await withFetch(netDown, () => mgr._sendUpdate('on-net', { content: 'מה שהוקלד' }, 0));
  eq(mgr._offlineIds.has('on-net'), true, 'הפתק מחכה בהודעה');
  eq(JSON.stringify(noticeCalls(mgr)), JSON.stringify(['offline']), 'ההודעה הופעלה');
  eq(n.el.classList.contains('has-save-error'), true, 'והמסגרת האדומה כמו היום');
  eq(mgr._offlineNotice.opts.surface, 'note', 'השורות של הפתקים');
  eq(mgr._offlineNotice.opts.variant, 'narrow', 'על מסמך — הגרסה הצרה');
});

check('אין חיבור לשרת: 502, 503 ו-504 הם ניתוק; 500, 400 ו-429 — השרת ענה', async () => {
  for (const [status, expected] of [[502, true], [503, true], [504, true], [500, false], [400, false], [429, false]]) {
    const id = `on-status-${status}`;
    dirtyNote(offlineMgrs.board, id);
    // eslint-disable-next-line no-await-in-loop
    await withFetch(statusOf(status), () => offlineMgrs.board._sendUpdate(id, { content: 'מה שהוקלד' }, 0));
    eq(offlineMgrs.board._offlineIds.has(id), expected, `סטטוס ${status}`);
    offlineMgrs.board._offlineIds.delete(id);
  }
  eq(offlineMgrs.board._offlineNotice.opts.variant, 'wide', 'בלוח — הגרסה הרחבה');
});

check('אין חיבור לשרת: גרירה שנכשלה בניתוק — מסגרת אדומה, בלי הודעה', async () => {
  const mgr = new StickyNotesManager('offline-drag');
  await new Promise((resolve) => setTimeout(resolve, 0));
  const n = registerNote(mgr, 'on-drag', 'אותו תוכן');
  await withFetch(netDown, () => mgr._sendUpdate('on-drag', { position: { x: 5, y: 6 } }, 0));
  eq(n.el.classList.contains('has-save-error'), true, 'המסגרת האדומה');
  eq(mgr._offlineIds.size, 0, 'אין פתק בהודעה');
  eq(mgr._offlineNotice, null, 'וההודעה אפילו לא נבנתה');
});

check('אין חיבור לשרת: "הפתק נשמר" רק אחרי שהשרת אישר את התוכן — שמירת מיקום אינה מספיקה', async () => {
  const mgr = new StickyNotesManager('offline-back');
  await new Promise((resolve) => setTimeout(resolve, 0));
  dirtyNote(mgr, 'on-back');
  await withFetch(netDown, () => mgr._sendUpdate('on-back', { content: 'מה שהוקלד' }, 0));
  await withFetch(okResponse, () => mgr._sendUpdate('on-back', { position: { x: 1, y: 1 } }, 0));
  eq(mgr._offlineIds.has('on-back'), true, 'שמירת מיקום שהצליחה משאירה אותו בהודעה');
  await withFetch(okResponse, () => mgr._sendUpdate('on-back', { content: 'מה שהוקלד' }, 0));
  eq(mgr._offlineIds.size, 0, 'התוכן נשמר');
  eq(JSON.stringify(noticeCalls(mgr)), JSON.stringify(['offline', 'reconnected']), 'מחובר שוב · הפתק נשמר');
});

check('אין חיבור לשרת: הודעה אחת לכמה פתקים — יורדת כשהאחרון נשמר', async () => {
  const mgr = new StickyNotesManager('offline-two');
  await new Promise((resolve) => setTimeout(resolve, 0));
  dirtyNote(mgr, 'on-a');
  dirtyNote(mgr, 'on-b');
  await withFetch(netDown, () => mgr._sendUpdate('on-a', { content: 'מה שהוקלד' }, 0));
  await withFetch(netDown, () => mgr._sendUpdate('on-b', { content: 'מה שהוקלד' }, 0));
  eq(mgr._offlineIds.size, 2);
  await withFetch(okResponse, () => mgr._sendUpdate('on-a', { content: 'מה שהוקלד' }, 0));
  eq(noticeCalls(mgr).includes('reconnected'), false, 'פתק אחד עוד מחכה');
  await withFetch(okResponse, () => mgr._sendUpdate('on-b', { content: 'מה שהוקלד' }, 0));
  eq(noticeCalls(mgr).filter((c) => c === 'reconnected').length, 1, 'עכשיו');
});

check('אין חיבור לשרת: השרת חזר אבל ענה בלי לשמור (500) — ההודעה יורדת בלי "הפתק נשמר"', async () => {
  const mgr = new StickyNotesManager('offline-500');
  await new Promise((resolve) => setTimeout(resolve, 0));
  dirtyNote(mgr, 'on-500');
  await withFetch(netDown, () => mgr._sendUpdate('on-500', { content: 'מה שהוקלד' }, 0));
  await withFetch(statusOf(500), () => mgr._sendUpdate('on-500', { content: 'מה שהוקלד' }, 0));
  eq(JSON.stringify(noticeCalls(mgr)), JSON.stringify(['offline', 'dismiss']));
});

check('אין חיבור לשרת: 409 שנגמר ב"יש עדכון חדש" — ההודעה יורדת בלי "הפתק נשמר"', async () => {
  const mgr = new StickyNotesManager('offline-409');
  await new Promise((resolve) => setTimeout(resolve, 0));
  const n = dirtyNote(mgr, 'on-409');
  await withFetch(netDown, () => mgr._sendUpdate('on-409', { content: 'מה שהוקלד' }, 0));
  mgr._showRemoteNotice(n.entry, { id: 'on-409', content: 'מישהו אחר', title: '', updated_at: '2026-12-19T00:00:00Z' });
  eq(mgr._offlineIds.size, 0);
  eq(JSON.stringify(noticeCalls(mgr)), JSON.stringify(['offline', 'dismiss']));
});

check('אין חיבור לשרת: באג בעיבוד התשובה אינו נקרא ניתוק', async () => {
  const mgr = new StickyNotesManager('offline-bug');
  await new Promise((resolve) => setTimeout(resolve, 0));
  dirtyNote(mgr, 'on-bug');
  mgr._onSaveConfirmed = () => { throw new Error('bug in processing'); };
  await withFetch(okResponse, () => mgr._sendUpdate('on-bug', { content: 'מה שהוקלד' }, 0));
  eq(mgr._offlineIds.size, 0, 'השרת ענה — זה לא ניתוק');
  eq(mgr._offlineNotice, null);
});

check('אין חיבור לשרת: פתק שירד מהמסך יוצא מההודעה, ופירוק מסיר אותה', async () => {
  const mgr = new StickyNotesManager('offline-gone');
  await new Promise((resolve) => setTimeout(resolve, 0));
  const n = dirtyNote(mgr, 'on-gone');
  await withFetch(netDown, () => mgr._sendUpdate('on-gone', { content: 'מה שהוקלד' }, 0));
  mgr._removeNoteLocally(n.el);
  eq(mgr._offlineIds.size, 0);
  eq(JSON.stringify(noticeCalls(mgr)), JSON.stringify(['offline', 'dismiss']), 'יורדת בלי "הפתק נשמר"');
  const notice = mgr._offlineNotice;
  await mgr.destroy();
  eq(notice.calls[notice.calls.length - 1], 'destroy', 'הפירוק מסיר את ההודעה');
  eq(mgr._offlineNotice, null);
  // שמירה שנגמרת אחרי הפירוק אינה בונה אותה מחדש.
  mgr.notes.set('late', { el: n.el, data: { id: 'late', content: 'x' } });
  mgr._offlineSaveFailed('late', { content: 'מה שהוקלד' }, null);
  eq(mgr._offlineNotice, null, 'לא נבנתה מחדש');
});

check('אין חיבור לשרת: המסלול המרוכז — 503 לפתק הוא ניתוק, ואישור של התוכן מוציא אותו', async () => {
  const mgr = new StickyNotesManager('offline-batch');
  await new Promise((resolve) => setTimeout(resolve, 0));
  dirtyNote(mgr, 'on-batch');
  const batch = (results) => async () => ({ ok: true, status: 200, json: async () => ({ ok: true, results }) });
  mgr._pending.set('on-batch', { content: 'מה שהוקלד' });
  await withFetch(batch([{ id: 'on-batch', ok: false, status: 503 }]), () => mgr._performSaveBatch());
  eq(mgr._offlineIds.has('on-batch'), true, '503 בתוך התשובה המרוכזת');
  mgr._pending.set('on-batch', { content: 'מה שהוקלד' });
  await withFetch(batch([{ id: 'on-batch', ok: true, updated_at: '2026-12-19T00:00:01Z' }]), () => mgr._performSaveBatch());
  eq(mgr._offlineIds.size, 0);
  eq(JSON.stringify(noticeCalls(mgr)), JSON.stringify(['offline', 'reconnected']));
});

check('אין חיבור לשרת: לא בארכיון, לא בדפדפן הריפו ולא בתצוגת ה-HTML', () => {
  eq(new StickyNotesManager({ archive: true })._offlineNoticeOn, false, 'ארכיון');
  eq(new StickyNotesManager({ repo: 'CodeBot', path: 'a.md' })._offlineNoticeOn, false, 'דפדפן הריפו');
  eq(new StickyNotesManager({ file: 'h1', frame: true, container: new FakeEl('div') })._offlineNoticeOn, false, 'תצוגת HTML');
  eq(new StickyNotesManager({ filesPage: true })._offlineNoticeOn, true, 'מעל עמוד הקבצים');
  eq(offlineMgrs.file._offlineNoticeOn, true, 'על מסמך');
  eq(offlineMgrs.board._offlineNoticeOn, true, 'בלוח');
});

check('אין חיבור לשרת: בלי offline-notice.js בעמוד — אזהרה אחת, גם על 503, ובלי הודעה', async () => {
  // בלי המודול אין ממי לשאול מה נחשב ניתוק — ולכן כל כשל של שמירה שנשאה טקסט מזהיר, ולא רק בקשה שלא הושלמה. עד התיקון
  // 503 נחשב שם "השרת ענה", ולא הזהיר.
  const warnings = [];
  const run = async (failures) => {
    const mgr = new StickyNotesManager(`offline-missing-${warnings.length}-${failures.length}`);
    await new Promise((resolve) => setTimeout(resolve, 0));
    dirtyNote(mgr, 'on-missing');
    const api = sandbox.window.CkOfflineNotice;
    const warn = sandbox.console.warn;
    const before = warnings.length;
    sandbox.window.CkOfflineNotice = undefined;
    sandbox.console.warn = (...args) => { warnings.push(args.join(' ')); };
    try {
      for (const [payload, status] of failures) mgr._offlineSaveFailed('on-missing', payload, status);
    } finally {
      sandbox.window.CkOfflineNotice = api;
      sandbox.console.warn = warn;
    }
    eq(mgr._offlineNotice, null, 'ובלי הודעה');
    return warnings.slice(before).filter((w) => w.includes('offline-notice.js')).length;
  };
  eq(await run([[{ content: 'מה שהוקלד' }, 503], [{ content: 'מה שהוקלד' }, null]]), 1, '503 מזהיר, ופעם אחת');
  eq(await run([[{ position: { x: 1, y: 1 } }, null]]), 0, 'גרירה — רק המסגרת האדומה, בלי אזהרה');
});

check('אין חיבור לשרת: פתק שהטקסט שלו נדחה לתמיד, וגרירה שלו נכשלה בניתוק — לא נכנס, ולכן גם לא נתקע', async () => {
  // 400 (ארוך מדי) מוציא את המטען מהתור: הטקסט שבמסך לא יישלח שוב. לפני התיקון גרירה שנכשלה בניתוק הכניסה אותו להודעה —
  // ושום תשובה לא הייתה מוציאה אותו: "אין חיבור לשרת" נשאר גם אחרי שהחיבור חזר.
  const mgr = new StickyNotesManager('offline-stuck');
  await new Promise((resolve) => setTimeout(resolve, 0));
  dirtyNote(mgr, 'on-stuck');
  await withFetch(statusOf(400), () => mgr._sendUpdate('on-stuck', { content: 'מה שהוקלד' }, 0));
  await withFetch(netDown, () => mgr._sendUpdate('on-stuck', { position: { x: 3, y: 4 } }, 0));
  eq(mgr._offlineIds.size, 0, 'לא נכנס');
  eq(mgr._offlineNotice, null);
});

check('אין חיבור לשרת: אישור של טקסט ישן, כשהמשתמש המשיך להקליד — עוד לא "הפתק נשמר"', async () => {
  const mgr = new StickyNotesManager('offline-stale');
  await new Promise((resolve) => setTimeout(resolve, 0));
  const n = dirtyNote(mgr, 'on-stale');
  await withFetch(netDown, () => mgr._sendUpdate('on-stale', { content: 'מה שהוקלד' }, 0));
  n.ta.value = 'מה שהוקלד ועוד';
  await withFetch(okResponse, () => mgr._sendUpdate('on-stale', { content: 'מה שהוקלד' }, 0));
  eq(mgr._offlineIds.has('on-stale'), true, 'הטקסט החדש עוד בתור');
  eq(noticeCalls(mgr).includes('reconnected'), false);
  await withFetch(okResponse, () => mgr._sendUpdate('on-stale', { content: 'מה שהוקלד ועוד' }, 0));
  eq(JSON.stringify(noticeCalls(mgr)), JSON.stringify(['offline', 'reconnected']), 'עכשיו נשמר');
});

check('אין חיבור לשרת: פתק אחד נדחה ופתק אחר נשמר — ההודעה יורדת בלי "הפתק נשמר"', async () => {
  const mgr = new StickyNotesManager('offline-episode');
  await new Promise((resolve) => setTimeout(resolve, 0));
  dirtyNote(mgr, 'on-ep-a');
  dirtyNote(mgr, 'on-ep-b');
  await withFetch(netDown, () => mgr._sendUpdate('on-ep-a', { content: 'מה שהוקלד' }, 0));
  await withFetch(netDown, () => mgr._sendUpdate('on-ep-b', { content: 'מה שהוקלד' }, 0));
  await withFetch(statusOf(500), () => mgr._sendUpdate('on-ep-a', { content: 'מה שהוקלד' }, 0));
  await withFetch(okResponse, () => mgr._sendUpdate('on-ep-b', { content: 'מה שהוקלד' }, 0));
  eq(mgr._offlineIds.size, 0);
  // ``offline()`` נקרא לכל פתק שנכנס; ברכיב האמיתי קריאה חוזרת בזמן ניתוק אינה עושה כלום.
  eq(noticeCalls(mgr).includes('reconnected'), false, 'פתק א׳ לא נשמר — אין "הפתק נשמר"');
  eq(noticeCalls(mgr).slice(-1)[0], 'dismiss', 'ההודעה יורדת');
  // ופתק שנדחה ואחר כך נכשל שוב בניתוק ונשמר — התוצאה האחרונה שלו היא מה שקובע.
  const again = new StickyNotesManager('offline-episode-2');
  await new Promise((resolve) => setTimeout(resolve, 0));
  dirtyNote(again, 'on-ep-c');
  await withFetch(netDown, () => again._sendUpdate('on-ep-c', { content: 'מה שהוקלד' }, 0));
  await withFetch(statusOf(500), () => again._sendUpdate('on-ep-c', { content: 'מה שהוקלד' }, 0));
  await withFetch(netDown, () => again._sendUpdate('on-ep-c', { content: 'מה שהוקלד' }, 0));
  await withFetch(okResponse, () => again._sendUpdate('on-ep-c', { content: 'מה שהוקלד' }, 0));
  eq(noticeCalls(again).slice(-1)[0], 'reconnected', 'נשמר בסוף — "הפתק נשמר"');
});

check('חיווט: הלוח, המסמך ועמוד הקבצים טוענים את ההודעה — הקובץ לפני sticky-notes.js, והעיצוב', () => {
  const TEMPLATES = path.join(__dirname, '..', 'webapp', 'templates');
  for (const name of ['note_board.html', 'md_preview.html', 'files.html']) {
    const src = fs.readFileSync(path.join(TEMPLATES, name), 'utf8');
    const notice = src.indexOf("filename='js/offline-notice.js'");
    const module = src.indexOf("filename='js/sticky-notes.js'");
    eq(notice !== -1, true, `${name} טוען את offline-notice.js`);
    eq(notice < module, true, `${name} טוען את offline-notice.js לפני sticky-notes.js`);
    eq(src.includes("filename='css/offline-notice.css'"), true, `${name} טוען את offline-notice.css`);
  }
});

(async () => {
  await Promise.all(pending);
  console.log(`\n${passed} עברו, ${failed} נכשלו`);
  process.exit(failed === 0 ? 0 : 1);
})();
