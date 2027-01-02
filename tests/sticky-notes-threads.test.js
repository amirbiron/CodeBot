/**
 * שרשורי התגובות ב-``sticky-notes.js`` — הלוגיקה, בלי דפדפן.
 *
 * הרצה:  node tests/sticky-notes-threads.test.js
 * (הג'וב ``JS Tests (node)`` ב-CI מרים כל ``tests/*.test.js`` לבד.)
 *
 * **למה קובץ כזה, כשיש טסטי דפדפן.** ``tests/test_note_threads_browser.py`` עובר דרך
 * הממשק האמיתי מול שרת ומונגו אמיתיים — והוא לא רץ ב-CI (אין שם Chromium ואין מונגו נגיש,
 * ``docs/testing.rst``). מה שכאן כן רץ שם, על הקוד עצמו: הנוסחה של "+N" מהעיצוב, בדיקת
 * הטיפוסים של מה שהגיע מהשרת (U3), "הצלחה רק כשהשרת אמר הצלחה" ותקרת הזמן של כל בקשה
 * (K11, ``wait-without-own-deadline``), המונה שסופר נקודות קוד כמו השרת, ומה כל כפתור
 * בחלונית שולח — כולל "שליחה בלי פתיחה".
 *
 * המתודות נקראות על ה-prototype עם ``this`` מדומה: הן אינן נוגעות במנהל מעבר למה שמועבר
 * להן, ובנייה של מנהל אמיתי הייתה דורשת עמוד שלם.
 */
import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
// **מנוע התצוגה של הפתק נטען לפני המודול, כמו בכל תבנית** (``sticky-md-render.js``): המודול קורא
// ממנו את העזרים ואת הפרסר בטעינה, ובלעדיו הוא נעצר ב-``TypeError`` לפני שהוא מגדיר משהו.
const ENGINE_PATH = path.join(__dirname, '..', 'webapp', 'static', 'js', 'sticky-md-render.js');
// ואחריו הנייר של הפתק — הפלטה, הבורר וההתפוררות (``utils/note-paper.js``) — שהמודול קורא ממנו בטעינה באותה צורה.
const NOTE_PAPER_PATH = path.join(__dirname, '..', 'webapp', 'static', 'js', 'utils', 'note-paper.js');
const MODULE_PATH = path.join(__dirname, '..', 'webapp', 'static', 'js', 'sticky-notes.js');

/** אלמנט מדומה — מספיק ל-``createEl`` ולמה שתיבת הכתיבה עושה בו. */
function fakeEl(tag) {
  const classes = new Set();
  let text = '';
  const el = {
    tagName: String(tag || 'div').toUpperCase(),
    children: [], attributes: {}, dataset: {}, style: {}, listeners: {},
    disabled: false, hidden: false,
    get className() { return [...classes].join(' '); },
    set className(v) { classes.clear(); String(v).split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); },
    // ``textContent = ''`` מרוקן ילדים, כמו ב-DOM — ``_syncThreadComposer`` נשען על זה.
    get textContent() { return text; },
    set textContent(v) { text = String(v); el.children.length = 0; },
    classList: {
      add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c),
      toggle: (c, force) => {
        const on = force === undefined ? !classes.has(c) : !!force;
        if (on) classes.add(c); else classes.delete(c);
        return on;
      },
    },
    setAttribute(k, v) { el.attributes[k] = String(v); },
    getAttribute(k) { return k in el.attributes ? el.attributes[k] : null; },
    appendChild(c) { el.children.push(c); return c; },
    addEventListener(type, fn) { el.listeners[type] = fn; },
    removeEventListener() {},
    querySelector: () => null, querySelectorAll: () => [],
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 0, height: 0 }),
  };
  return el;
}

/** הטיימרים של 15 שניות נלכדים (התקרה של בקשת שרשור) ומופעלים ביד; כל השאר אמיתיים. */
const timers = [];
const THREAD_DEADLINE_MS = 15 * 1000;

function makeSandbox() {
  const sandbox = {
    console,
    document: {
      body: fakeEl('body'),
      getElementById: () => null,
      createElement: (tag) => fakeEl(tag),
      createElementNS: (_ns, tag) => fakeEl(tag),
      addEventListener() {}, removeEventListener() {},
      querySelectorAll: () => [], querySelector: () => null,
      get activeElement() { return null; },
    },
    window: {
      addEventListener() {}, removeEventListener() {},
      innerWidth: 1024, innerHeight: 768,
      matchMedia: () => ({ matches: false }),
      location: { href: 'https://example.test/boards/b1', search: '', hash: '' },
    },
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    fetch: async () => ({ ok: true, status: 200, json: async () => ({ ok: true, notes: [] }) }),
    HTMLElement: function HTMLElement() {},
    AbortController,
    setTimeout: (fn, ms, ...rest) => {
      if (ms === THREAD_DEADLINE_MS) { const t = { fn, cleared: false }; timers.push(t); return t; }
      return setTimeout(fn, ms, ...rest);
    },
    clearTimeout: (t) => { if (t && typeof t === 'object' && 'cleared' in t) t.cleared = true; else clearTimeout(t); },
    setInterval, clearInterval,
    MutationObserver: undefined, ResizeObserver: undefined, IntersectionObserver: undefined,
    URL,
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(ENGINE_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(NOTE_PAPER_PATH, 'utf8'), sandbox);
  vm.runInContext(fs.readFileSync(MODULE_PATH, 'utf8'), sandbox);
  return sandbox;
}

const sandbox = makeSandbox();
const P = sandbox.window.StickyNotesManager.prototype;
const NOTE_ID = '64b7f1d2e3a4b5c6d7e8f901';
const THREAD_ID = '64b7f1d2e3a4b5c6d7e8f902';

let passed = 0, failed = 0;
// **בדיקה אחת בכל פעם, לפי הסדר** — גם האסינכרוניות. הן חולקות את ``sandbox.fetch`` ואת
// רשימת הטיימרים, ובדיקות שרצות במקביל היו קוראות את הטיימר של שכנה.
let chain = Promise.resolve();
function check(name, fn) {
  chain = chain.then(async () => {
    try { await fn(); passed += 1; }
    catch (e) { failed += 1; console.error(`✗ ${name}\n    ${e && e.message}`); }
  });
}
function eq(actual, expected, what) {
  const a = JSON.stringify(actual), b = JSON.stringify(expected);
  if (a !== b) throw new Error(`${what || ''} — ציפיתי ל-${b}, קיבלתי ${a}`);
}

// ── "+N": הנוסחה מהעיצוב ────────────────────────────────────────────────────
// "מספר הבועות הגלויות הוא floor((רוחב הפתק − 20) / 44) − 1. האחרונה מתחלפת ב-'+N'."
// ``capacity`` הוא ה-floor; ``_threadRowCapacity`` גוזר אותו מה-CSS ונמדד בדפדפן.
const capacityOf = (width) => Math.floor((width - 20) / 44);
const threads = (n) => Array.from({ length: n }, (_, i) => ({ id: `t${i + 1}`, number: i + 1 }));
const ids = (list) => list.map((t) => t.id);

check('פתק של 260 עם שבעה שרשורים — ארבע בועות ו-"+3" (העיצוב, מצב 7)', () => {
  eq(capacityOf(260), 5, 'הנוסחה');
  const layout = P._threadRowLayout(threads(7), capacityOf(260), false);
  eq(ids(layout.shown), ['t1', 't2', 't3', 't4']);
  eq(ids(layout.hidden), ['t5', 't6', 't7']);
  eq(layout.chip, true);
});

check('כשהכול נכנס — הכול מוצג, ואין "+N" (גם בדיוק בגבול)', () => {
  eq(capacityOf(196), 4, '196 = 20 + 4·44');
  const layout = P._threadRowLayout(threads(4), capacityOf(196), false);
  eq([ids(layout.shown), layout.hidden, layout.chip], [['t1', 't2', 't3', 't4'], [], false]);
  const short = P._threadRowLayout(threads(4), capacityOf(195), false);
  eq([ids(short.shown), ids(short.hidden), short.chip], [['t1', 't2'], ['t3', 't4'], true]);
});

check('שרשור חדש תופס את התא שלפני "+N" — והחלונית שלו תמיד מצביעה על בועה', () => {
  const fits = P._threadRowLayout(threads(4), 5, true);
  eq([ids(fits.shown), fits.chip], [['t1', 't2', 't3', 't4'], false], 'ארבעה ועוד החדש — חמישה תאים');
  const over = P._threadRowLayout(threads(5), 5, true);
  eq([ids(over.shown), ids(over.hidden), over.chip], [['t1', 't2', 't3'], ['t4', 't5'], true]);
});

check('פתק צר מתא אחד: הכול בתוך "+N", ובלי מספר שלילי של בועות', () => {
  const layout = P._threadRowLayout(threads(3), 1, false);
  eq([layout.shown, ids(layout.hidden), layout.chip], [[], ['t1', 't2', 't3'], true]);
  const withNew = P._threadRowLayout(threads(3), 1, true);
  eq([withNew.shown, withNew.hidden.length], [[], 3]);
});

check('בלי CSS (תקרה אינסופית) — הכול מוצג', () => {
  eq(P._threadRowLayout(threads(9), Infinity, false).chip, false);
});

// ── מה שהגיע מהשרת נבדק בטיפוס שלו (U3) ─────────────────────────────────────
check('תקצירים: לא-רשימה היא "לא ידוע" (null), ולא "אין שרשורים"', () => {
  for (const bad of [undefined, null, {}, 'x', 3]) eq(P._threadsFromServer(bad), null, JSON.stringify(bad));
  eq(P._threadsFromServer([]), []);
});

check('תקצירים: שורה בלי מזהה או בלי מספר נזרקת, ושדות בטיפוס שגוי מתאפסים', () => {
  const rows = P._threadsFromServer([
    { id: 'a', number: 1, status: 'resolved', comment_count: 3, awaits_user: true },
    { id: 'b', number: 2, status: 'RESOLVED', comment_count: '7', awaits_user: 'true' },
    { id: 'c', number: 3, status: 'open', comment_count: -1, awaits_user: 1 },
    { id: 'd', number: 0 }, { id: '', number: 4 }, { number: 5 }, { id: 6, number: 6 }, null, 'x',
    { id: 'e', number: 2.5 },
  ]);
  eq(rows, [
    { id: 'a', number: 1, resolved: true, count: 3, awaitsUser: true, blocked: false },
    { id: 'b', number: 2, resolved: false, count: 0, awaitsUser: false, blocked: false },
    { id: 'c', number: 3, resolved: false, count: 0, awaitsUser: false, blocked: false },
  ]);
});

check('תגובה: כל שדה שאינו מחרוזת מוצג ריק — לא "undefined" ולא אובייקט', () => {
  eq(P._commentFromServer(null), null);
  eq(P._commentFromServer('x'), null);
  eq(P._commentFromServer({ id: 5, author_label: ['x'], author_initials: 'CC', author_tone: 'cc',
                             working_on: null, body: 'גוף', created_at: 12 }),
     { id: '', authorKind: '', label: '', initials: 'CC', tone: 'cc', workingOn: '', body: 'גוף', createdAt: '',
       editedAt: '', deleted: false, blocksOnUser: false });
});

check('תגובה: מי כתב רק user או agent, "נמחקה" רק כשהשרת אמר true, ו-edited_at רק כמחרוזת', () => {
  const one = (extra) => P._commentFromServer({ id: 'c1', body: 'x', ...extra });
  eq([one({ author_kind: 'user' }).authorKind, one({ author_kind: 'agent' }).authorKind,
      one({ author_kind: 'admin' }).authorKind, one({ author_kind: ['user'] }).authorKind], ['user', 'agent', '', '']);
  eq([one({ deleted: true }).deleted, one({ deleted: 'true' }).deleted, one({ deleted: 1 }).deleted], [true, false, false]);
  eq([one({ edited_at: '2026-12-01T10:00:00+00:00' }).editedAt, one({ edited_at: 5 }).editedAt],
     ['2026-12-01T10:00:00+00:00', '']);
});

check('מצב שרשור: התגובות רק כשנשאו אותן, ומי סגר — רק כמחרוזת', () => {
  const t = P._threadStateFromServer.call(P, {
    id: 'a', number: 2, status: 'resolved', comment_count: 1, awaits_user: false,
    resolved_by_label: 'CC', resolved_at: '2026-10-13T10:00:00+00:00',
    comments: [{ id: 'c1', body: 'סיכום' }, null, 'x'],
  });
  eq([t.resolved, t.resolvedBy, t.resolvedAt, t.comments.length, t.comments[0].body],
     [true, 'CC', '2026-10-13T10:00:00+00:00', 1, 'סיכום']);
  const write = P._threadStateFromServer.call(P, { id: 'a', number: 1, resolved_by_label: {}, status: 'open' });
  eq([write.comments, write.resolvedBy], [null, '']);
  eq(P._threadStateFromServer.call(P, { number: 1 }), null, 'בלי מזהה — אין מצב');
});

check('התווית הנגישה של בועה: מספר, כמה תגובות (יחיד ורבים), ומה המצב', () => {
  eq(P._threadBubbleLabel({ number: 1, count: 1, resolved: false, awaitsUser: false }), 'שרשור 1 · 1 תגובה');
  eq(P._threadBubbleLabel({ number: 2, count: 1234, resolved: true, awaitsUser: true }),
     'שרשור 2 · 1,234 תגובות · נפתר · מחכה לך');
});

// ── מקור אחד לתקצירים, והקאש בלעדיהם ────────────────────────────────────────
check('אחרי הרינדור המקור הוא entry.threads — העותק על אובייקט הפתק נמחק, ולא נשאר להתיישן', () => {
  const el = fakeEl('div');
  el.dataset.noteId = NOTE_ID;
  const entry = { el };
  const mgr = { _getEntry: () => entry, _threadsFromServer: P._threadsFromServer,
                _renderThreadRow() {}, _syncThreadsButton() {} };
  const note = { id: NOTE_ID, threads: [{ id: 'a', number: 1, status: 'open', comment_count: 2, awaits_user: true }] };
  P._initNoteThreads.call(mgr, el, note);
  eq(['threads' in note, entry.threads.list.map((t) => [t.id, t.count, t.awaitsUser])], [false, [['a', 2, true]]]);
});

check('הקאש המקומי אינו שומר תקצירים — גם כשהפתק שנשלח לשמירה עוד נושא אותם', () => {
  let written = null;
  const saved = sandbox.localStorage.setItem;
  sandbox.localStorage.setItem = (key, value) => { written = [key, value]; };
  try {
    const notes = [{ id: 'n1', content: 'x', threads: [{ id: 'a', number: 1 }] }, { id: 'n2', content: 'y' }];
    P._saveCache.call({ _cacheKey: 'sticky-notes:board:b1' }, notes);
    const payload = JSON.parse(written[1]);
    eq([written[0], payload.notes.map((n) => Object.keys(n).sort())],
       ['sticky-notes:board:b1', [['content', 'id'], ['content', 'id']]]);
    eq('threads' in notes[0], true, 'מה שנשלח לשמירה לא שונה — הקאש מקבל עותק');
  } finally { sandbox.localStorage.setItem = saved; }
});

// ── הודעות למשתמש ────────────────────────────────────────────────────────────
check('קוד שגיאה מהשרת הופך להודעה בעברית — עם התקרה מהתשובה, כשיש', () => {
  const msg = (data, status, sending) => P._threadErrorMessage({ ok: false, status, data }, sending);
  eq(msg({ error: 'body_too_long', max: 4000 }, 400, true), 'התגובה ארוכה מ-4,000 תווים.');
  eq(msg({ error: 'body_too_long', max: '4000' }, 400, true), 'התגובה ארוכה מהמותר.', 'max שאינו מספר שלם');
  eq(msg({ error: 'already_resolved' }, 409, true), 'השרשור כבר נסגר בינתיים.');
  eq(msg({ error: 'not_resolved' }, 409, true), 'השרשור כבר פתוח.');
  eq(msg({ error: 'conflict' }, 409, true), 'השרשור השתנה בזמן השליחה — נסו שוב.');
  eq(msg({ error: 'thread_full' }, 409, true), 'השרשור הגיע למספר התגובות המרבי — אפשר לפתוח שרשור חדש.');
  eq(msg({ error: 'thread_not_found' }, 404, false), 'השרשור הזה כבר לא קיים.');
  eq(msg({ error: 'note_not_found' }, 404, false), 'הפתק כבר לא קיים.');
  eq(msg({ error: 'Unauthorized' }, 401, true), 'החיבור פג — יש לרענן את העמוד ולהתחבר שוב.');
  eq(msg({ error: 'Rate limited' }, 429, true), 'יותר מדי פעולות ברצף — נסו שוב בעוד רגע.');
  eq(msg(null, 0, true), 'השליחה לא הגיעה לשרת — הטקסט נשאר בתיבה, נסו שוב.');
  eq(msg(null, 0, false), 'לא הצלחנו להגיע לשרת.');
  eq(msg(null, 502, true), 'השליחה נכשלה — הטקסט נשאר בתיבה, נסו שוב.');
  eq(msg({ error: 7 }, 500, false), 'משהו השתבש בטעינה.', 'קוד שאינו מחרוזת אינו מוצג');
});

// ── הבקשה: הצלחה רק כשהשרת אמר הצלחה, ותקרת זמן משלה ────────────────────────
const response = (status, body, { notJson = false } = {}) => ({
  ok: status >= 200 && status < 300, status,
  json: async () => { if (notJson) throw new SyntaxError('Unexpected token <'); return body; },
});
async function fetchWith(fake) {
  sandbox.fetch = fake;
  return P._apiFetch.call(P, '/api/x').result;
}

check('K11: 2xx עם {ok: true} — הצלחה; כל השאר כשל עם הסטטוס האמיתי', async () => {
  eq(await fetchWith(async () => response(200, { ok: true, a: 1 })), { ok: true, status: 200, data: { ok: true, a: 1 } });
  eq((await fetchWith(async () => response(200, { ok: false, error: 'x' }))).ok, false, '200 עם ok:false');
  eq((await fetchWith(async () => response(500, { ok: true }))).ok, false, '500 עם ok:true');
  eq(await fetchWith(async () => response(200, null, { notJson: true })), { ok: false, status: 200, data: null },
     'דף שגיאה שאינו JSON');
  eq((await fetchWith(async () => response(200, [{ ok: true }]))).data, null, 'רשימה אינה תשובה');
  // ``headers: null`` — בלי תשובה אין כותרות (``_apiFetch`` מעביר את ``resp.headers`` למי שצריך ``Retry-After``).
  eq(await fetchWith(async () => { throw new TypeError('Failed to fetch'); }), { ok: false, status: 0, data: null, headers: null },
     'כשל רשת');
});

check('בקשה שאינה חוזרת נגמרת בתקרה של 15 שניות — ומבטלת את עצמה', async () => {
  timers.length = 0;
  let signal = null;
  sandbox.fetch = (_url, init) => { signal = init.signal; return new Promise(() => {}); };   // לא חוזרת לעולם
  const req = P._apiFetch.call(P, '/api/x', { method: 'POST' });
  eq(timers.length, 1, 'נרשמה תקרה אחת, של 15 שניות');
  eq(signal.aborted, false);
  timers[0].fn();
  eq(await req.result, { ok: false, status: 0, data: null, headers: null });
  eq(signal.aborted, true, 'הבקשה בוטלה, ולא רק ננטשה');
});

check('תשובה שהגיעה לפני התקרה מבטלת את הטיימר; ו-abort() מבטל את הבקשה (סגירת חלונית)', async () => {
  timers.length = 0;
  sandbox.fetch = async () => response(200, { ok: true });
  const res = await P._apiFetch.call(P, '/api/x').result;
  eq([res.ok, timers[0].cleared], [true, true]);
  let signal = null;
  sandbox.fetch = (_url, init) => new Promise((_, reject) => {
    signal = init.signal;
    init.signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
  });
  const req = P._apiFetch.call(P, '/api/x');
  req.abort();
  eq([(await req.result).status, signal.aborted], [0, true]);
});

// ── תיבת הכתיבה: המונה והכפתורים ─────────────────────────────────────────────

/** מנהל מדומה: פתק אחד, חלונית פתוחה, ורישום של כל פעולה שנשלחה. */
function composer({ value = '', isNew = false, resolved = false, busy = false } = {}) {
  const el = fakeEl('div');
  el.dataset.noteId = NOTE_ID;
  const ui = { input: fakeEl('textarea'), counter: fakeEl('span'), actions: fakeEl('div'), panel: fakeEl('div') };
  ui.input.value = value;
  const entry = {
    el,
    threads: {
      list: [], drafts: new Map(),
      open: { id: isNew ? null : THREAD_ID, isNew, busy, error: '', phase: 'ready',
              thread: isNew ? null : { resolved, comments: [], count: 0 } },
      panel: ui,
    },
  };
  const sent = [];
  const mgr = {
    _getEntry: () => entry,
    _syncCommentCounter: P._syncCommentCounter,
    _closeThreadPanel: () => sent.push(['cancel']),
    _sendThreadAction: (_el, kind, opts) => sent.push([kind, opts || null]),
  };
  P._syncThreadComposer.call(mgr, el);
  const buttons = ui.actions.children.filter((c) => c !== ui.counter);
  const click = (label) => {
    const b = buttons.find((x) => x.textContent === label);
    if (!b) throw new Error(`אין כפתור "${label}" — יש ${JSON.stringify(buttons.map((x) => x.textContent))}`);
    b.listeners.click({ stopPropagation() {} });
  };
  return { ui, buttons: buttons.map((b) => [b.textContent, b.disabled]), sent, click };
}

check('המונה סופר נקודות קוד (``[...s].length``), כמו השרת — אימוג\'י הוא תו אחד', () => {
  sandbox.window.NOTE_THREAD_MAX_CHARS = 4000;
  const c = composer({ value: '😀😀😀' });
  eq(c.ui.counter.textContent, '3 / 4,000');
  eq(c.ui.counter.classList.contains('is-over'), false);
  eq(c.ui.actions.children[0], c.ui.counter, 'המונה ראשון בשורה');
});

check('מעל התקרה: המונה מסומן, ושני הכפתורים מושבתים; בדיוק בתקרה — מותר', () => {
  sandbox.window.NOTE_THREAD_MAX_CHARS = 4000;
  const over = composer({ value: '😀'.repeat(4001) });
  eq([over.ui.counter.textContent, over.ui.counter.classList.contains('is-over')], ['4,001 / 4,000', true]);
  eq(over.buttons, [['✓ נפתר', true], ['שליחה', true]]);
  const at = composer({ value: '😀'.repeat(4000) });
  eq([at.ui.counter.classList.contains('is-over'), at.buttons], [false, [['✓ נפתר', false], ['שליחה', false]]]);
});

check('ריק או רווחים בלבד — "שליחה" מושבתת (השרת בודק ריקות אחרי strip), "✓ נפתר" לא', () => {
  sandbox.window.NOTE_THREAD_MAX_CHARS = 4000;
  eq(composer({ value: '' }).buttons, [['✓ נפתר', false], ['שליחה', true]]);
  eq(composer({ value: ' \n\t ' }).buttons, [['✓ נפתר', false], ['שליחה', true]]);
});

check('בלי תקרה מהשרת: המונה בלי "/ N", ואין "מעל התקרה" — השרת הוא שיסרב', () => {
  delete sandbox.window.NOTE_THREAD_MAX_CHARS;
  const c = composer({ value: '😀'.repeat(5000) });
  eq([c.ui.counter.textContent, c.ui.counter.classList.contains('is-over')], ['5,000', false]);
  sandbox.window.NOTE_THREAD_MAX_CHARS = 4000;
});

check('הכפתורים לפי המצב — ומה כל אחד שולח (העיצוב, מצבים 4, 8, 9)', () => {
  const open = composer({ value: 'טקסט' });
  eq(open.buttons, [['✓ נפתר', false], ['שליחה', false]]);
  open.click('✓ נפתר'); open.click('שליחה');
  eq(open.sent, [['resolve', null], ['reply', { reopen: true }]]);

  const resolved = composer({ value: 'לתיעוד', resolved: true });
  eq(resolved.buttons, [['שליחה בלי פתיחה', false], ['שליחה ופתיחה מחדש', false]]);
  resolved.click('שליחה בלי פתיחה'); resolved.click('שליחה ופתיחה מחדש');
  eq(resolved.sent, [['reply', { reopen: false }], ['reply', { reopen: true }]]);

  const fresh = composer({ value: 'על מה?', isNew: true });
  eq(fresh.buttons, [['ביטול', false], ['שליחה', false]]);
  fresh.click('ביטול'); fresh.click('שליחה');
  eq(fresh.sent, [['cancel'], ['create', null]]);
});

check('בזמן שליחה הכול נעול — גם "ביטול" של שרשור חדש', () => {
  eq(composer({ value: 'x', busy: true }).buttons, [['✓ נפתר', true], ['שליחה', true]]);
  eq(composer({ value: 'x', busy: true, isNew: true }).buttons, [['ביטול', true], ['שליחה', true]]);
});

// ── שליחת פעולה: מה יוצא לשרת, ומה מוצג אחרי ──────────────────────────────────
/** מנהל מדומה ל-``_sendThreadAction``: הבקשה נרשמת, והתשובה היא ``answer``. */
function sender({ value = '', isNew = false, resolved = false, comments = [], revision = 4, answer, during = null }) {
  const el = fakeEl('div');
  el.dataset.noteId = NOTE_ID;
  const ui = { input: fakeEl('textarea') };
  ui.input.value = value;
  const open = { id: isNew ? null : THREAD_ID, isNew, busy: false, error: '', phase: 'ready',
                 thread: isNew ? null : { resolved, comments, count: comments.length, number: 1, revision } };
  const st = { list: [], revision: null, popPending: new Set(), drafts: new Map([[isNew ? 'new' : THREAD_ID, value]]),
                open, panel: ui };
  const entry = { el, threads: st };
  const log = { requests: [], reloads: 0, quietReloads: 0, refreshed: 0, busyDuring: null };
  const mgr = {
    _destroyed: false,
    _getEntry: () => entry,
    _drainThreadReload: P._drainThreadReload,
    _threadUrl: P._threadUrl,
    _threadsFromServer: P._threadsFromServer,
    _applyThreadSummaries: P._applyThreadSummaries,
    _threadStateFromServer: P._threadStateFromServer,
    _commentFromServer: P._commentFromServer,
    _nextRevision: P._nextRevision,
    _threadErrorMessage: P._threadErrorMessage,
    _apiFetch(url, init) {
      log.requests.push([url, JSON.parse(init.body)]);
      log.busyDuring = open.busy;
      // מה שהמשתמש עושה בזמן שהבקשה באוויר — לפני שהתשובה מטופלת.
      if (during) during({ ui, st, open });
      return { result: Promise.resolve(answer), abort() {} };
    },
    _unsentRemainder: P._unsentRemainder,
    _renderThreadPanel() {}, _renderThreadRow() {}, _syncThreadsButton() {},
    _loadThread(_el, _id, opts) { if (opts && opts.quiet) log.quietReloads += 1; else log.reloads += 1; },
    _reloadThreadKeepingError() { log.reloads += 1; },
    _refreshThreadSummaries() { log.refreshed += 1; },
  };
  return { el, mgr, open, st, ui, log, run: (kind, opts) => P._sendThreadAction.call(mgr, el, kind, opts) };
}
const BASE = `/api/sticky-notes/note/${NOTE_ID}/threads`;
const FAIL = { ok: false, status: 0, data: null };

check('מה כל פעולה שולחת: הכתובת והגוף', async () => {
  const reply = sender({ value: 'לתיעוד', resolved: true, answer: FAIL });
  await reply.run('reply', { reopen: false });
  eq(reply.log.requests, [[`${BASE}/${THREAD_ID}/comments`, { body: 'לתיעוד', reopen: false }]]);

  const resolve = sender({ value: 'סיכום', answer: FAIL });
  await resolve.run('resolve');
  eq(resolve.log.requests, [[`${BASE}/${THREAD_ID}/resolve`, { body: 'סיכום' }]], 'סיכום באותה כתיבה (2-א)');

  const bare = sender({ value: '  \n ', answer: FAIL });
  await bare.run('resolve');
  eq(bare.log.requests, [[`${BASE}/${THREAD_ID}/resolve`, {}]], 'רווחים בלבד — סגירה בלי סיכום');

  const reopen = sender({ value: 'נשאר בתיבה', resolved: true, answer: FAIL });
  await reopen.run('reopen');
  eq(reopen.log.requests, [[`${BASE}/${THREAD_ID}/reopen`, {}]], 'פתיחה מחדש אינה שולחת את הטקסט');

  const create = sender({ value: 'על מה השרשור', isNew: true, answer: FAIL });
  await create.run('create');
  eq(create.log.requests, [[BASE, { body: 'על מה השרשור' }]]);
});

check('כשל: הטקסט והטיוטה נשארים, ההודעה מוצגת, ו-busy נכבה', async () => {
  const s = sender({ value: 'לא יאבד', answer: FAIL });
  await s.run('reply', { reopen: true });
  eq([s.log.busyDuring, s.open.busy], [true, false], 'נעול בזמן הבקשה, ומשוחרר אחריה');
  eq([s.ui.input.value, s.st.drafts.get(THREAD_ID)], ['לא יאבד', 'לא יאבד']);
  eq(s.open.error, 'השליחה לא הגיעה לשרת — הטקסט נשאר בתיבה, נסו שוב.');
});

check('סירוב 409 (נסגר בינתיים) — ההודעה, וטעינה מחדש של מה שבמסד', async () => {
  const s = sender({ value: 'סיכום שאיחר', answer: { ok: false, status: 409, data: { ok: false, error: 'already_resolved' } } });
  await s.run('resolve');
  eq([s.open.error, s.log.reloads, s.ui.input.value], ['השרשור כבר נסגר בינתיים.', 1, 'סיכום שאיחר']);
});

const COMMENT = (id, body) => ({ id, body, author_label: 'אני', author_initials: 'אנ', author_tone: 'user',
                                  working_on: '', created_at: '2026-10-13T10:00:00+00:00' });
const STATE = (count, revision, status = 'open') => ({ id: THREAD_ID, number: 1, status, comment_count: count,
                                                       awaits_user: false, resolved_by_label: '', resolved_at: null,
                                                       revision });

check('הצלחה: מוצג מה שהשרת החזיר — המצב, התגובה כפי שנשמרה, והתקצירים — והתיבה מתרוקנת', async () => {
  const before = [P._commentFromServer(COMMENT('c1', 'שאלה'))];
  const s = sender({
    value: 'תשובה', comments: before, revision: 4,
    answer: { ok: true, status: 200, data: {
      ok: true, action: 'replied', thread_id: THREAD_ID, thread: STATE(2, 5),
      comment: COMMENT('c2', 'תשובה כפי שנשמרה'),
      threads: [{ id: THREAD_ID, number: 1, status: 'open', comment_count: 2, awaits_user: false }],
    } },
  });
  await s.run('reply', { reopen: true });
  eq(s.open.thread.comments.map((c) => c.body), ['שאלה', 'תשובה כפי שנשמרה'], 'הגוף מהשרת, לא מהתיבה');
  eq([s.open.thread.count, s.open.thread.revision, s.st.list[0].count, s.ui.input.value, s.st.drafts.has(THREAD_ID),
      s.log.reloads], [2, 5, 2, '', false, 0], 'הגרסה החדשה נשמרת — הכתיבה הבאה תושווה אליה');
});

check('מישהו נוסף כתב בינתיים — הגרסה קפצה ביותר מאחת — נטען מחדש מהמסד', async () => {
  const s = sender({
    value: 'תשובה', comments: [P._commentFromServer(COMMENT('c1', 'שאלה'))], revision: 4,
    answer: { ok: true, status: 200, data: {
      ok: true, thread_id: THREAD_ID, thread: STATE(3, 6), comment: COMMENT('c3', 'תשובה'), threads: [],
    } },
  });
  await s.run('reply', { reopen: true });
  eq(s.log.reloads, 1);
});

check('אותו מספר תגובות, אבל לא אותן תגובות (מחיקה ותשובה מקבילות) — הגרסה מגלה, ונטען מחדש', async () => {
  // נטענו [c1, c2] בגרסה 4. בינתיים לשונית אחרת מחקה את c2 וסוכן ענה c9 — שוב שתיים — ואז התשובה שלנו:
  // שלוש תגובות, כמו [c1, c2] ועוד שלנו. הספירה הייתה מקבלת את הרשימה הישנה; הגרסה (7 ולא 5) — לא.
  const before = [P._commentFromServer(COMMENT('c1', 'שאלה')), P._commentFromServer(COMMENT('c2', 'נמחקה בינתיים'))];
  const s = sender({
    value: 'תשובה', comments: before, revision: 4,
    answer: { ok: true, status: 200, data: {
      ok: true, thread_id: THREAD_ID, thread: STATE(3, 7), comment: COMMENT('c3', 'תשובה'), threads: [],
    } },
  });
  await s.run('reply', { reopen: true });
  eq([s.log.reloads, s.open.thread.comments.map((c) => c.id)], [1, ['c1', 'c2']], 'לא הוצגה רשימה שמעולם לא הייתה במסד');
});

check('תשובה בלי גרסה (או גרסה שאינה מספר שלם) — אין ממה להסיק, ולכן נטען מחדש', async () => {
  for (const revision of [undefined, null, 5.5, '5', -1]) {
    const s = sender({
      value: 'תשובה', comments: [P._commentFromServer(COMMENT('c1', 'שאלה'))], revision: 4,
      answer: { ok: true, status: 200, data: {
        ok: true, thread_id: THREAD_ID, thread: STATE(2, revision), comment: COMMENT('c2', 'תשובה'), threads: [],
      } },
    });
    await s.run('reply', { reopen: true });
    eq(s.log.reloads, 1, `revision=${JSON.stringify(revision)}`);
  }
});

check('הכתיבה הצליחה אבל הקריאה החוזרת בשרת לא (threads: null) — התקצירים נקראים שוב', async () => {
  const s = sender({
    value: 'x', comments: [],
    answer: { ok: true, status: 200, data: { ok: true, thread_id: THREAD_ID, thread: null, comment: null, threads: null } },
  });
  await s.run('reply', { reopen: true });
  eq([s.log.refreshed, s.log.reloads], [1, 1]);
});

check('שרשור חדש שנוצר: מקבל את המזהה מהשרת ומפסיק להיות "חדש"', async () => {
  const s = sender({
    value: 'ראשונה', isNew: true,
    answer: { ok: true, status: 201, data: {
      ok: true, action: 'created', thread_id: THREAD_ID, thread: STATE(1, 1),
      comment: COMMENT('c1', 'ראשונה'), threads: [{ id: THREAD_ID, number: 1, status: 'open', comment_count: 1 }],
    } },
  });
  await s.run('create');
  eq([s.open.isNew, s.open.id, s.open.thread.comments.length, s.st.drafts.has('new'), s.log.reloads],
     [false, THREAD_ID, 1, false, 0], 'היצירה היא הגרסה הראשונה');

  // מישהו כתב בשרשור החדש לפני שהשרת קרא אותו בחזרה — גרסה 2 — ולכן הוא נטען מהמסד.
  const raced = sender({
    value: 'ראשונה', isNew: true,
    answer: { ok: true, status: 201, data: {
      ok: true, action: 'created', thread_id: THREAD_ID, thread: STATE(2, 2),
      comment: COMMENT('c1', 'ראשונה'), threads: [],
    } },
  });
  await raced.run('create');
  eq(raced.log.reloads, 1);
});

const REPLIED = (body) => ({ ok: true, status: 200, data: {
  ok: true, action: 'replied', thread_id: THREAD_ID, thread: STATE(2, 5), comment: COMMENT('c2', body),
  threads: [{ id: THREAD_ID, number: 1, status: 'open', comment_count: 2, awaits_user: false }],
} });
const typing = (more) => ({ ui, st }) => {
  // מה ש-``_resumeCommentUi`` עושה כשעריכה של תגובה שנמחקה נשמרת בזמן ההמתנה: מוסיף לתיבה ולטיוטה יחד.
  // (המשתמש עצמו אינו יכול להקליד אז — התיבה ``readOnly`` — אבל הקוד כן כותב בה.)
  ui.input.value += more;
  st.drafts.set(THREAD_ID, ui.input.value);
};

check('טקסט שנכנס לתיבה בזמן השליחה: אחרי ההצלחה רק מה שנשלח יורד, ומה שנוסף נשאר בתיבה ובטיוטה', async () => {
  const s = sender({ value: 'תשובה', comments: [P._commentFromServer(COMMENT('c1', 'שאלה'))],
                     answer: REPLIED('תשובה'), during: typing('\n\nועוד מחשבה') });
  await s.run('reply', { reopen: true });
  eq(s.log.requests[0][1].body, 'תשובה', 'נשלח מה שהיה בתיבה ברגע הלחיצה');
  eq([s.ui.input.value, s.st.drafts.get(THREAD_ID)], ['ועוד מחשבה', 'ועוד מחשבה'], 'בלי השורות הריקות שהפרידו');
});

check('מה שנשלח עצמו שונה בזמן ההמתנה — אין דרך לדעת מה כבר בשרת, והתיבה והטיוטה נשארות כמו שהן', async () => {
  // התיבה כבר אינה מתחילה במה שנשלח. (טקסט שנוסף **בסוף** אינו כזה — הוא נראה בדיוק כמו המשך.)
  const edited = ({ ui, st }) => { ui.input.value = 'התשובה המתוקנת'; st.drafts.set(THREAD_ID, ui.input.value); };
  const s = sender({ value: 'תשובה', comments: [], answer: REPLIED('תשובה'), during: edited });
  await s.run('reply', { reopen: true });
  eq([s.ui.input.value, s.st.drafts.get(THREAD_ID)], ['התשובה המתוקנת', 'התשובה המתוקנת']);
});

check('כשל אחרי שנכנס טקסט בזמן השליחה — הכול נשאר: מה שנשלח ומה שנוסף', async () => {
  const s = sender({ value: 'תשובה', answer: FAIL, during: typing(' ועוד') });
  await s.run('reply', { reopen: true });
  eq([s.ui.input.value, s.st.drafts.get(THREAD_ID)], ['תשובה ועוד', 'תשובה ועוד']);
});

check('שרשור חדש עם טקסט שנכנס בזמן היצירה: היתרה עוברת לטיוטה של השרשור שנוצר', async () => {
  const more = ({ ui, st }) => { ui.input.value += '\nהמשך'; st.drafts.set('new', ui.input.value); };
  const s = sender({
    value: 'ראשונה', isNew: true, during: more,
    answer: { ok: true, status: 201, data: {
      ok: true, action: 'created', thread_id: THREAD_ID, thread: STATE(1, 1),
      comment: COMMENT('c1', 'ראשונה'), threads: [{ id: THREAD_ID, number: 1, status: 'open', comment_count: 1 }],
    } },
  });
  await s.run('create');
  eq([s.ui.input.value, s.st.drafts.has('new'), s.st.drafts.get(THREAD_ID)], ['המשך', false, 'המשך']);
});

check('_unsentRemainder: רק הקידומת שנשלחה יורדת', () => {
  const R = P._unsentRemainder;
  eq([R('abc', 'abc'), R('abc def', 'abc'), R('abc\n\n  \nנוסף', 'abc'), R('abc   ', 'abc'), R('שונה', 'abc'),
      R('', 'abc'), R(undefined, 'abc'), R('abc', ''), R('abc\n    קוד מוזח', 'abc')],
     ['', 'def', 'נוסף', '', 'שונה', '', '', 'abc', 'קוד מוזח']);
});

check('_nextRevision: הגרסה שנטענה ועוד אחת, שרשור חדש — אחת, ובלי גרסה ידועה — null', () => {
  eq([P._nextRevision({ revision: 0 }, false), P._nextRevision({ revision: 7 }, false), P._nextRevision(null, true),
      P._nextRevision({ revision: null }, false), P._nextRevision(null, false)], [1, 8, 1, null, null]);
});

// ── "עצר ומחכה לך" ──────────────────────────────────────────────────────────────
// הפתק "עצר ומחכה לך בשרשורים" ב-Ck. מה שנבדק כאן הוא ההחלטות — מה מוחל, מתי קופץ, מה דופק, מה נטען שוב בשקט;
// התנועה עצמה, השעון המשותף והמדידה — ב-``tests/test_note_threads_browser.py``.

check('"עצר ומחכה לך" בתקציר: רק true ממש, ולידו "מחכה לך" כמו שהוא', () => {
  const rows = P._threadsFromServer([
    { id: 'a', number: 1, comment_count: 2, awaits_user: true, blocked_on_user: true },
    { id: 'b', number: 2, comment_count: 2, awaits_user: true, blocked_on_user: 'true' },
    { id: 'c', number: 3, comment_count: 1, awaits_user: false },
  ]);
  eq(rows.map((t) => [t.id, t.awaitsUser, t.blocked]), [['a', true, true], ['b', true, false], ['c', false, false]]);
  eq(P._commentFromServer({ id: 'x', body: 'y', blocks_on_user: true }).blocksOnUser, true);
  eq(P._commentFromServer({ id: 'x', body: 'y', blocks_on_user: 1 }).blocksOnUser, false);
});

/** מנהל מדומה ל-``_applyThreadSummaries``: מה שנבנה נרשם, וטעינה שקטה של חלונית נרשמת בלי לרוץ. */
function summaries({ list = [], revision = null, open = null } = {}) {
  const el = fakeEl('div');
  const st = { list, revision, popPending: new Set(), unavailable: true, open };
  const log = { rows: [], pendingAtRender: [], loads: [] };
  const mgr = {
    _destroyed: false,
    _getEntry: () => ({ el, threads: st }),
    _drainThreadReload: P._drainThreadReload,
    _threadsFromServer: P._threadsFromServer,
    _renderThreadRow() { log.rows.push(st.list.map((t) => t.id)); log.pendingAtRender.push([...st.popPending]); },
    _syncThreadsButton() {},
    _loadThread(_el, id, opts) { log.loads.push([id, !!(opts && opts.quiet)]); },
  };
  return { el, st, log, mgr, apply: (threads, rev, opts) => P._applyThreadSummaries.call(mgr, el, threads, rev, opts) };
}
const ROW = (id, extra) => Object.assign({ id, number: 1, status: 'open', comment_count: 1, awaits_user: true }, extra);

check('תקצירים מוחלים רק כשהסימן שלהם גדול ממה שמוצג — הסימן רק עולה בשרת', () => {
  const s = summaries({ list: P._threadsFromServer([ROW('a')]), revision: 5 });
  eq([s.apply([ROW('a', { blocked_on_user: true })], 5), s.apply([ROW('a')], 4)], [false, false], 'שווה או ישן');
  eq(s.st.list[0].blocked, false);
  eq(s.apply([ROW('a', { blocked_on_user: true })], 6), true);
  eq([s.st.revision, s.st.list[0].blocked, s.st.unavailable], [6, true, false]);
  eq([s.apply(null, 9), s.st.revision], [false, 6], 'לא רשימה — "לא ידוע", ולא מוחל');
  eq(s.apply([ROW('a')], undefined), true, 'בלי סימן — מוחל, והסימן נשאר');
  eq(s.st.revision, 6);
});

check('קפיצה רק בעדכון מבחוץ, רק כשהסימן הקודם היה ידוע, ורק ברינדור של העדכון', () => {
  const live = summaries({ list: P._threadsFromServer([ROW('a'), ROW('b', { number: 2 })]), revision: 3 });
  live.apply([ROW('a', { blocked_on_user: true }), ROW('b', { number: 2 })], 4, { live: true });
  eq(live.log.pendingAtRender, [['a']], 'הנקודה של a קופצת ברינדור הזה');
  eq(live.st.popPending.size, 0, 'ומה שלא נבנה בו אינו קופץ אחר כך');
  live.apply([ROW('a', { blocked_on_user: true }), ROW('b', { number: 2, blocked_on_user: true })], 5, { live: true });
  eq(live.log.pendingAtRender[1], ['b'], 'a כבר חיכה — רק b חדש');

  const own = summaries({ list: P._threadsFromServer([ROW('a')]), revision: 3 });
  own.apply([ROW('a', { blocked_on_user: true })], 4);
  eq(own.log.pendingAtRender, [[]], 'תשובה לכתיבה שלנו אינה "הגעה"');

  const first = summaries({ revision: null });
  first.apply([ROW('a', { blocked_on_user: true })], 4, { live: true });
  eq(first.log.pendingAtRender, [[]], 'הבועות מגיעות לראשונה (קאש, "לא נטענו") — אין קפיצה בטעינה');
});

check('השרשור שהחלונית שלו פתוחה: הקפיצה שייכת לתווית, והחלונית חייבת טעינה שקטה', () => {
  const open = { id: 'a', isNew: false, phase: 'ready', popLabel: false, reloadWanted: false };
  const s = summaries({ list: P._threadsFromServer([ROW('a')]), revision: 1, open });
  s.apply([ROW('a', { blocked_on_user: true })], 2, { live: true });
  eq([open.popLabel, open.reloadWanted, s.log.pendingAtRender, s.log.loads], [true, true, [[]], [['a', true]]]);
  // לא מבחוץ — אין חוב ואין טעינה.
  open.reloadWanted = false;
  s.apply([ROW('a', { blocked_on_user: true })], 3);
  eq([open.reloadWanted, s.log.loads.length], [false, 1]);
});

check('עדכון מבחוץ כשהסימן הקודם לא ידוע: בלי קפיצה — אבל החלונית הפתוחה עדיין חייבת טעינה', () => {
  // הסימן נמחק פעם כשטעינה שקטה נכשלה, ואז ``live`` כבה גם את הטעינה — והחלונית לא התרעננה לעולם.
  const open = { id: 'a', isNew: false, phase: 'ready', popLabel: false, reloadWanted: false };
  const s = summaries({ list: P._threadsFromServer([ROW('a')]), revision: null, open });
  s.apply([ROW('a', { blocked_on_user: true })], 7, { live: true });
  eq([open.popLabel, s.log.pendingAtRender, open.reloadWanted, s.log.loads], [false, [[]], true, [['a', true]]]);
});

check('הדגימה מרעננת את השרשורים של פתק שהסימן שלו גדל, או שעוד לא ידוע — ולא כשאין סימן', () => {
  const refreshed = [];
  const entries = new Map([
    ['n1', { el: 'e1', threads: { revision: 3 } }], ['n2', { el: 'e2', threads: { revision: 3 } }],
    ['n3', { el: 'e3', threads: { revision: null } }], ['n4', { el: 'e4', threads: { revision: 1 } }],
    ['n5', { el: 'e5', threads: null }],
  ]);
  const drained = [];
  const mgr = {
    notes: entries, _refreshThreadSummaries(el, opts) { refreshed.push([el, opts.live]); },
    _drainThreadReload(el) { drained.push(el); },
  };
  const remote = new Map([
    ['n1', { row: { threads_revision: 4 } }], ['n2', { row: { threads_revision: 3 } }],
    ['n3', { row: { threads_revision: 0 } }], ['n4', { row: {} }], ['n5', { row: { threads_revision: 9 } }],
    ['gone', { row: { threads_revision: 9 } }],
  ]);
  eq(P._applyThreadsFromPoll.call(mgr, remote), ['n1', 'n3']);
  eq(refreshed, [['e1', true], ['e3', true]]);
  eq(drained, ['e2'], 'הבועות עדכניות — חוב של החלונית (טעינה שנכשלה) נפרע בסבב הזה; שורה בלי סימן — כלום');
});

check('התווית "עצר ומחכה לך": רק על התגובה האחרונה, רק כשהיא מסומנת, ורק כשהשרשור עדיין מחכה', () => {
  const marked = { id: 'm', blocksOnUser: true };
  const plain = { id: 'p', blocksOnUser: false };
  eq(P._isWaitingComment({ blocked: true, comments: [plain, marked] }, marked), true);
  eq(P._isWaitingComment({ blocked: true, comments: [marked, plain] }, marked), false, 'ישנה, ונענתה אחריה');
  eq(P._isWaitingComment({ blocked: false, comments: [plain, marked] }, marked), false, 'השרשור כבר אינו מחכה');
  eq(P._isWaitingComment({ blocked: true, comments: [marked] }, { id: 'm', blocksOnUser: true }), false, 'אובייקט אחר');
});

check('בועה: דופקת כשהשרשור עצר והחלונית שלו סגורה; פעילה — שותקת; והשם הנגיש אומר "עצר ומחכה לך"', () => {
  const st = { popPending: new Set(['a']), menuOpen: false };
  const host = {
    _getEntry: () => ({ threads: st }), _threadBubbleLabel: P._threadBubbleLabel,
    _buildWaitingDot: P._buildWaitingDot, _toggleThread() {},
  };
  const t = { id: 'a', number: 1, count: 2, resolved: false, awaitsUser: true, blocked: true };
  const slot = P._buildThreadBubble.call(host, fakeEl('div'), t, false);
  const btn = slot.children[0];
  const dot = btn.children[0];
  eq([slot.classList.contains('is-knocking'), dot.classList.contains('is-knocking'), dot.dataset.knockPop],
     [true, true, '1']);
  eq(btn.attributes['aria-label'], 'שרשור 1 · 2 תגובות · עצר ומחכה לך');
  eq(st.popPending.size, 0, 'הקפיצה נצרכה');
  const active = P._buildThreadBubble.call(host, fakeEl('div'), t, true);
  eq([active.classList.contains('is-knocking'), active.children[0].children[0].classList.contains('is-knocking')],
     [false, false]);
  const waiting = P._buildThreadBubble.call(host, fakeEl('div'), Object.assign({}, t, { blocked: false }), false);
  eq([waiting.classList.contains('is-knocking'), waiting.children[0].attributes['aria-label']],
     [false, 'שרשור 1 · 2 תגובות · מחכה לך']);
});

check('"+N" דופק כשהשרשור שעצר מוסתר בו — אבל לא כשהחלונית שלו פתוחה', () => {
  const st = { popPending: new Set(), menuOpen: false };
  const host = { _getEntry: () => ({ threads: st }), _buildWaitingDot: P._buildWaitingDot, _toggleThreadMenu() {} };
  const hidden = [{ id: 'h', awaitsUser: true, blocked: true }, { id: 'q', awaitsUser: false, blocked: false }];
  const chip = P._buildThreadChip.call(host, fakeEl('div'), hidden, false, null);
  eq([chip.classList.contains('is-knocking'), chip.children[0].attributes['aria-label']],
     [true, 'עוד 2 שרשורים · עצר ומחכה לך']);
  const openHidden = P._buildThreadChip.call(host, fakeEl('div'), hidden, true, 'h');
  eq(openHidden.classList.contains('is-knocking'), false);
});

/**
 * מנהל מדומה ל-``_loadThread`` השקט, עם ``_drainThreadReload`` ו-``_loadThread`` האמיתיים — כך שטעינה שהפירעון מתחיל רצה
 * באמת. ``answers`` — התשובות לפי הסדר (האחרונה חוזרת); ``during(n, open)`` — מה שקורה בזמן שהבקשה ה-n באוויר.
 */
function quietLoader(open, answers, during = null) {
  const st = { open, revision: 7, list: [], popPending: new Set() };
  const log = { applied: 0, fetched: 0, panels: 0 };
  const mgr = {
    _destroyed: false, _getEntry: () => ({ threads: st }), _threadUrl: P._threadUrl,
    _threadStateFromServer: P._threadStateFromServer, _threadsFromServer: P._threadsFromServer,
    _commentFromServer: P._commentFromServer, _loadThread: P._loadThread, _drainThreadReload: P._drainThreadReload,
    _apiFetch() {
      const n = log.fetched;
      log.fetched += 1;
      const answer = answers[Math.min(n, answers.length - 1)];
      return { result: Promise.resolve().then(() => { if (during) during(n, open); return answer; }), abort() {} };
    },
    _applyThreadSummaries() { log.applied += 1; }, _resumeCommentUi() {},
    _renderThreadRow() {}, _renderThreadPanel() { log.panels += 1; },
    _refreshThreadSummaries() {},
  };
  const el = fakeEl('div');
  return { st, log, run: () => P._loadThread.call(mgr, el, 'a', { quiet: true }), settle: () => new Promise((r) => setTimeout(r, 0)) };
}
const SHOWN = { revision: 4, comments: [], number: 1 };
const QSTATE = (revision) => ({ id: 'a', number: 1, status: 'open', comment_count: 1, revision, comments: [] });
const OK = (revision) => ({ ok: true, status: 200, data: { ok: true, thread: QSTATE(revision), threads: [] } });

check('טעינה שקטה: אינה יוצאת כשכתיבה או טעינה באוויר — והחוב נשאר רשום', async () => {
  for (const blocking of [{ busy: true }, { commentBusy: 'c1' }, { request: {} }, { phase: 'loading' }]) {
    const q = quietLoader(Object.assign({ id: 'a', phase: 'ready', thread: SHOWN, reloadWanted: true }, blocking), [OK(5)]);
    await q.run();
    eq([q.log.fetched, q.st.open.reloadWanted], [0, true], JSON.stringify(blocking));
  }
});

check('טעינה שקטה: תשובה שאינה חדשה ממה שמוצג נזרקת; חדשה — מוחלת; והחוב נפרע כשהבקשה יוצאת', async () => {
  const stale = quietLoader({ id: 'a', phase: 'ready', thread: SHOWN, popLabel: true, reloadWanted: true }, [OK(4)]);
  await stale.run();
  eq([stale.st.open.thread, stale.st.open.popLabel, stale.log.panels, stale.st.open.reloadWanted, stale.log.fetched],
     [SHOWN, false, 0, false, 1]);
  const fresh = quietLoader({ id: 'a', phase: 'ready', thread: SHOWN, reloadWanted: true }, [OK(5)]);
  await fresh.run();
  eq([fresh.st.open.thread.revision, fresh.log.applied, fresh.log.panels > 0, fresh.st.open.reloadWanted],
     [5, 1, true, false]);
});

check('עדכון נוסף מבחוץ בזמן שהטעינה השקטה באוויר — היא נטענת שוב, ולא נשארת על התשובה שיצאה לפניו', async () => {
  // הריוויו: התשובה הראשונה (גרסה 5) הוחלה, והתקצירים שלה ישנים מהסימן שכבר הוחל — והחלונית נשארה בלי התגובה השנייה.
  const q = quietLoader({ id: 'a', phase: 'ready', thread: SHOWN, reloadWanted: true }, [OK(5), OK(6)],
                        (n, open) => { if (n === 0) open.reloadWanted = true; });
  await q.run();
  await q.settle();
  eq([q.log.fetched, q.st.open.thread.revision, q.st.open.reloadWanted], [2, 6, false]);
});

check('טעינה שקטה שנכשלה: מה שמוצג נשאר, הסימן של הבועות לא זז, והחוב חוזר — לסבב הדגימה הבא, לא מיד', async () => {
  const warn = console.warn;
  console.warn = () => {};
  try {
    const q = quietLoader({ id: 'a', phase: 'ready', thread: SHOWN, popLabel: true, reloadWanted: true },
                          [{ ok: false, status: 0, data: null }]);
    await q.run();
    await q.settle();
    eq([q.st.open.thread, q.st.open.phase, q.st.revision, q.st.open.reloadWanted, q.st.open.popLabel, q.log.fetched],
       [SHOWN, 'ready', 7, true, true, 1]);
  } finally {
    console.warn = warn;
  }
});

check('תשובה של טעינה שקטה שמגיעה בזמן שכתיבה התחילה — נזרקת, והחוב חוזר לכתיבה', async () => {
  const q = quietLoader({ id: 'a', phase: 'ready', thread: SHOWN, popLabel: true, reloadWanted: true }, [OK(5)],
                        (n, open) => { open.busy = true; });
  await q.run();
  eq([q.st.open.thread, q.st.open.reloadWanted, q.st.open.popLabel, q.log.fetched], [SHOWN, true, true, 1]);
});

check('כתיבה של החלונית פורעת כשהיא נגמרת חוב שנרשם בזמן שהייתה באוויר', async () => {
  const s = sender({ value: 'כן', comments: [P._commentFromServer(COMMENT('c1', 'שאלה'))], revision: 4,
                     answer: { ok: true, status: 200, data: { ok: true, action: 'replied', thread_id: THREAD_ID,
                                                              thread: STATE(2, 5), comment: COMMENT('c2', 'כן'), threads: [] } },
                     during: ({ open }) => { open.reloadWanted = true; } });
  await s.run('reply');
  eq([s.log.quietReloads, s.log.reloads], [1, 0]);
  const quiet = sender({ value: 'כן', answer: FAIL });
  await quiet.run('reply');
  eq(quiet.log.quietReloads, 0, 'בלי חוב — בלי טעינה');
});

check('תקצירים מתשובת כתיבה שהחלונית שלה כבר אינה — דרך המקום היחיד: ישנים נזרקים, והסימן זז עם הרשימה', () => {
  const s = summaries({ list: P._threadsFromServer([ROW('a')]), revision: 5 });
  let refreshed = 0;
  s.mgr._applyThreadSummaries = P._applyThreadSummaries;
  s.mgr._refreshThreadSummaries = () => { refreshed += 1; };
  P._applySummariesFrom.call(s.mgr, s.el, { threads: [ROW('a', { blocked_on_user: true }), ROW('b')], threads_revision: 4 });
  eq([s.st.list.map((t) => t.id), s.st.revision], [['a'], 5], 'ישנים מהמוצג');
  P._applySummariesFrom.call(s.mgr, s.el, { threads: [ROW('a'), ROW('b', { number: 2 })], threads_revision: 6 });
  eq([s.st.list.map((t) => t.id), s.st.revision], [['a', 'b'], 6]);
  P._applySummariesFrom.call(s.mgr, s.el, { threads: null, threads_revision: null });
  eq(refreshed, 1, '"לא ידוע" — נקראים שוב');
});

await chain;
console.log(`${passed} עברו, ${failed} נכשלו`);
process.exit(failed === 0 ? 0 : 1);
