/**
 * טסטים ל-webapp/static/js/md-summary.js — השדה (הרמה והדוגמאות), "שמור כפתק" (הפתק על המסמך, דרך מנהל הפתקים של העמוד,
 * וההודעה לכל תשובה), והפענוח של התשובה מהשרת (``readJson``).
 *
 * הרצה:  node tests/md-summary.test.js
 * (בריפו אין runner מוגדר ל-JS, ולכן הקובץ עצמאי ומחזיר קוד יציאה 1 בכישלון.)
 *
 * **השמירה נבדקת דרך הבקר האמיתי** (``create``), מול חלון מדומה ומנהל פתקים מדומה: הכפתור, מה שנמסר למנהל, וההודעה.
 * מה שהמנהל עצמו שולח ומרנדר — ``tests/sticky-notes-target.test.js``. החלון, השמירה והפתק שמופיע בעמוד, בכרומיום —
 * ``tests/test_md_summary_browser.py``, שאינו רץ ב-CI.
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

const { MdSummary } = loadWindow('utils/agent-dialog.js', 'md-summary.js');

/**
 * **ההודעות המשותפות עם ➕, מהמקור** — ``NOTE_CREATE_MESSAGES`` ב-``sticky-notes.js``, שהדפדפן חושף כ-
 * ``window.StickyNotesCreateMessages``. הבלוק נקרא מקובץ ה-JS עצמו, ולא מוקלד כאן: עותק בבדיקה היה עובר גם כשהמקור משתנה.
 */
const CREATE_MESSAGES = (() => {
  const src = fs.readFileSync(path.join(JS_DIR, 'sticky-notes.js'), 'utf8');
  const block = /const NOTE_CREATE_MESSAGES = Object\.freeze\(\{([\s\S]*?)\}\);/.exec(src);
  if (!block) throw new Error('בקרה: NOTE_CREATE_MESSAGES לא נמצא ב-sticky-notes.js');
  const out = {};
  for (const m of block[1].matchAll(/^\s+([a-z_]+): '([^']*)',$/gm)) out[m[1]] = m[2];
  return Object.freeze(out);
})();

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

// ---------- "שמור כפתק": השם וההודעות ----------

check('השם של פתק הסיכום הוא "סיכום", בלי שם הקובץ (החלטת המשתמש מ-13.12.2026)', () => {
  eq(MdSummary.NOTE_TITLE, 'סיכום');
});

check('לכל קוד שהשמירה כפתק מטפלת בו יש הודעה, ואף הודעה לא מדברת על לוח', () => {
  // הקודים של הנתיב עצמו נגזרים מהמקור ב-``test_every_code_of_the_file_note_route_has_a_note_message``
  // (``tests/test_file_summary_service.py``); כאן — הקודים של הדפדפן.
  for (const code of ['notes_unavailable', 'http_429', 'failed']) {
    eq(typeof MdSummary.NOTE_MESSAGES[code], 'string', code);
  }
  // התקרות, "אין חיבור" ו"לא התקבל אישור" — מההודעות של מנהל הפתקים, ולא עותק כאן (``SHARED_NOTE_CODES``).
  eq(MdSummary.SHARED_NOTE_CODES, ['note_quota_exceeded', 'note_quota_unknown', 'network', 'unconfirmed']);
  for (const code of MdSummary.SHARED_NOTE_CODES) {
    eq(typeof CREATE_MESSAGES[code], 'string', `${code} — ב-NOTE_CREATE_MESSAGES`);
    eq(code in MdSummary.NOTE_MESSAGES, false, `${code} — אין עותק שני ב-NOTE_MESSAGES`);
  }
  const texts = Object.entries(MdSummary.NOTE_MESSAGES)
    .concat(MdSummary.SHARED_NOTE_CODES.map((code) => [code, CREATE_MESSAGES[code]]));
  for (const [code, text] of texts) {
    eq(/לוח/.test(text), false, `${code}: ${text}`);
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

// ---------- "שמור כפתק": דרך הבקר, מול חלון ומנהל פתקים מדומים ----------

/** אלמנט מדומה — מה שהבקר נוגע בו: תכונות, מאזינים, ילדים, ``classList``. */
function fakeEl(tag) {
  const el = {
    tagName: String(tag || 'div').toUpperCase(), hidden: false, textContent: '', innerHTML: '', value: '', checked: false,
    className: '', attrs: {}, listeners: {}, children: [],
    classList: { toggle() {}, add() {}, remove() {}, contains: () => false },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    removeAttribute(k) { delete this.attrs[k]; },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); },
    appendChild(child) { this.children.push(child); return child; },
    removeChild(child) { this.children = this.children.filter((c) => c !== child); return child; },
    get firstChild() { return this.children[0] || null; },
    querySelector: () => null,
    querySelectorAll: () => [],
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 0, height: 0 }),
    focus() {},
  };
  return el;
}

/**
 * הבקר האמיתי (``MdSummary.create``) עם סיכום מוצג: חלון מדומה, ``fetch`` שמחזיר סיכום, וטיימרים שנרשמים ביד.
 * ``notes`` — מה ש-``opts.notes()`` מחזיר (מנהל הפתקים של העמוד, או ``null``). ``sharedMessages`` — מה שהחלון חושף
 * כ-``StickyNotesCreateMessages``; בלעדיו — ההודעות מ-``sticky-notes.js``, כמו בעמוד.
 */
async function summaryShown(notes, sharedMessages) {
  const parts = {};
  const doc = { readyState: 'complete', addEventListener() {}, createElement: fakeEl, querySelectorAll: () => [] };
  const dialog = fakeEl('dialog');
  // ``renderSummary`` בונה את הסיכום מ-``ownerDocument`` של היעד, כמו בדפדפן.
  dialog.querySelector = (sel) => (parts[sel] = parts[sel] || Object.assign(fakeEl(), { ownerDocument: doc }));
  const timers = [];
  const win = {
    document: doc,
    AbortController,
    location: { href: '/md/1', pathname: '/md/1', search: '', hash: '' },
    setTimeout(fn, ms) { timers.push({ fn, ms, cleared: false }); return timers.length; },
    clearTimeout(id) { if (timers[id - 1]) timers[id - 1].cleared = true; },
    getComputedStyle: () => ({}),
    // כמו בעמוד: ``sticky-notes.js`` נטען וחשף את ההודעות שלו.
    StickyNotesCreateMessages: sharedMessages === undefined ? CREATE_MESSAGES : sharedMessages,
  };
  const response = { status: 200, ok: true, redirected: false, headers: { get: () => 'application/json' },
    json: async () => ({ ok: true, summary: '# סיכום של המסמך' }) };
  const ctrl = MdSummary.create({
    win, md: null, button: fakeEl('button'), dialog, url: '/api/file/1/summary', fetchImpl: async () => response,
    notes: () => notes, copyText: async () => true, agentUi: null, animUtils: null, ready: Promise.resolve(),
  });
  const radio = parts['.md-summary-levels'].children[1].children[0];
  radio.listeners.change[0]({ target: radio });
  await ctrl.run();
  const save = parts['[data-summary-action="save"]'];
  const status = parts['.md-summary-result-status'];
  const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
  return {
    win, timers, save, status,
    async click() { save.listeners.click[0](); await tick(); await tick(); },
    shown: () => ({ label: save.textContent, disabled: save.getAttribute('aria-disabled'),
                    message: status.hidden ? '' : status.textContent }),
  };
}

/** מנהל פתקים מדומה: רושם כל קריאה ל-``createNote``, ועונה מה ש-``answer`` מחזיר. */
function fakeNotes(answer) {
  const calls = [];
  return { calls, createNote: async (fields, opts) => { calls.push({ fields, opts }); return answer(fields, opts, calls.length); } };
}

const res = (status, extra) => Object.assign({ status, ok: status >= 200 && status < 300, redirected: false }, extra);
const SAVED = 'נשמר ✓';

await checkAsync('שמירה: הסיכום עובר למנהל הפתקים כפתק "סיכום", בלי פוקוס ועם סיגנל, ו"נשמר ✓" רק על ok עם מזהה', async () => {
  const notes = fakeNotes(() => ({ ok: true, id: '6ad28b63a89ec90949f8f09e' }));
  const page = await summaryShown(notes);
  await page.click();
  eq(notes.calls.length, 1, 'קריאה אחת');
  const [{ fields, opts }] = notes.calls;
  eq(fields, { title: 'סיכום', content: '# סיכום של המסמך' }, 'השם והגוף — הסיכום בלבד');
  eq(opts.focus, false, 'בלי פוקוס — החלון פתוח מעל הפתק');
  eq(typeof (opts.signal && opts.signal.aborted), 'boolean', 'סיגנל של תקרה');
  eq(page.shown(), { label: SAVED, disabled: 'true', message: '' }, 'הכפתור');
  eq(page.timers.filter((t) => t.ms === MdSummary.NOTE_DEADLINE_MS).every((t) => t.cleared), true, 'התקרה בוטלה');
  await page.click();
  eq(notes.calls.length, 1, 'לחיצה נוספת על "נשמר ✓" לא יוצרת פתק שני');
});

await checkAsync('שמירה: בלי מנהל פתקים בעמוד — הודעה, והכפתור נשאר לחיץ', async () => {
  const page = await summaryShown(null);
  await page.click();
  eq(page.shown(), { label: 'שמור כפתק', disabled: null, message: MdSummary.NOTE_MESSAGES.notes_unavailable });
});

await checkAsync('שמירה: סירוב של השרת — ההודעה של הקוד, והכפתור חוזר להיות לחיץ', async () => {
  const cases = [
    [{ ok: false, res: res(409), data: { ok: false, error: 'note_quota_exceeded' } }, CREATE_MESSAGES.note_quota_exceeded],
    [{ ok: false, res: res(409), data: { ok: false, error: 'note_quota_unknown' } }, CREATE_MESSAGES.note_quota_unknown],
    [{ ok: false, res: res(400), data: { ok: false, error: 'content_too_long', max: 30000 } },
      'הסיכום ארוך מדי לפתק: עד ' + (30000).toLocaleString('he-IL') + ' תווים.'],
    [{ ok: false, res: res(429), data: { ok: false, error: 'Rate limited' } }, MdSummary.NOTE_MESSAGES.http_429],
    [{ ok: false, res: res(500), data: { ok: false, error: 'Failed to create note' } }, MdSummary.NOTE_MESSAGES.failed],
    [{ ok: false, res: res(502), data: null }, MdSummary.NOTE_MESSAGES.failed],
    // "נוצר" בלי מזהה: אולי נשמר — לא "נכשלה", שמזמינה לחיצה שנייה ופתק כפול.
    [{ ok: false, res: res(201), data: { ok: true } }, CREATE_MESSAGES.unconfirmed],
  ];
  for (const [answer, message] of cases) {
    const page = await summaryShown(fakeNotes(() => answer));
    await page.click();
    eq(page.shown(), { label: 'שמור כפתק', disabled: null, message }, `${answer.res.status} ${answer.data && answer.data.error}`);
  }
});

await checkAsync('שמירה: 401 או הפניה — מעבר לכניסה', async () => {
  for (const r of [res(401), res(200, { redirected: true })]) {
    const page = await summaryShown(fakeNotes(() => ({ ok: false, res: r, data: null })));
    await page.click();
    eq(page.win.location.href, '/login?next=%2Fmd%2F1', `${r.status} ${r.redirected}`);
  }
});

await checkAsync('שמירה: בלי תשובה — "אין חיבור" על כשל רשת, "השמירה נכשלה" על חריגה אחרת', async () => {
  const network = await summaryShown(fakeNotes(() => ({ ok: false, error: new TypeError('Failed to fetch') })));
  await network.click();
  eq(network.shown().message, CREATE_MESSAGES.network, 'TypeError — הכשל של fetch ברשת');
  const bug = await summaryShown(fakeNotes(() => ({ ok: false, error: new RangeError('bug') })));
  await bug.click();
  eq(bug.shown().message, MdSummary.NOTE_MESSAGES.failed, 'חריגה אחרת היא באג, ולא "אין חיבור"');
});

await checkAsync('שמירה: הודעה משותפת שמנהל הפתקים לא חשף — "השמירה נכשלה", ולא טקסט ריק', async () => {
  // מקרה שאינו קורה בעמוד (המנהל והחשיפה הם אותו קובץ), אבל ההודעה נקראת בזמן הכשל, ולכן נבדק שהיא אינה ``undefined``.
  const quota = await summaryShown(fakeNotes(() => ({ ok: false, res: res(409), data: { ok: false, error: 'note_quota_exceeded' } })), null);
  await quota.click();
  eq(quota.shown().message, MdSummary.NOTE_MESSAGES.failed, 'תקרה');
  const network = await summaryShown(fakeNotes(() => ({ ok: false, error: new TypeError('Failed to fetch') })), null);
  await network.click();
  eq(network.shown().message, MdSummary.NOTE_MESSAGES.failed, 'רשת');
});

await checkAsync('שמירה: התקרה מבטלת את הבקשה דרך הסיגנל, וההודעה היא "לא התקבל אישור" — ולא "נכשלה"', async () => {
  const notes = fakeNotes((_f, opts) => new Promise((resolve) => {
    opts.signal.addEventListener('abort', () => resolve({ ok: false, error: new DOMException('aborted', 'AbortError') }));
  }));
  const page = await summaryShown(notes);
  page.save.listeners.click[0]();
  await new Promise((resolve) => setTimeout(resolve, 0));
  eq(page.shown().disabled, 'true', 'בזמן השמירה הכפתור חסום');
  const deadline = page.timers.find((t) => t.ms === MdSummary.NOTE_DEADLINE_MS && !t.cleared);
  eq(!!deadline, true, 'בקרה: התקרה נדרכה');
  deadline.fn();
  await new Promise((resolve) => setTimeout(resolve, 0));
  eq(page.shown(), { label: 'שמור כפתק', disabled: null, message: CREATE_MESSAGES.unconfirmed });
});

await checkAsync('שמירה: בלי הגנה מפני כפילות — אחרי כשל, לחיצה נוספת שולחת שוב (החלטת המשתמש מ-13.12.2026)', async () => {
  const notes = fakeNotes((_f, _o, n) => (n === 1 ? { ok: false, error: new TypeError('Failed to fetch') }
    : { ok: true, id: '6ad28b63a89ec90949f8f09e' }));
  const page = await summaryShown(notes);
  await page.click();
  await page.click();
  eq(notes.calls.length, 2, 'שתי בקשות, בלי בדיקה ביניהן');
  eq(page.shown().label, SAVED, 'והשנייה נשמרה');
});

console.log(`\n${passed} passed, ${failed} failed`);
if (failed) process.exit(1);
