/**
 * טסטים ל-webapp/static/js/editor-tidy.js — ההכרעות של "תעשה סדר" ("איזה מצב מציגים", "האם מחליפים") והעותק של "שחזר".
 *
 * הרצה:  node tests/editor-tidy.test.js
 * (בריפו אין runner מוגדר ל-JS, ולכן הקובץ עצמאי ומחזיר קוד יציאה 1 בכישלון.)
 *
 * החלון עצמו, הבקשות וההחלפה בעורך אמיתי, בכרומיום — ``tests/test_editor_tidy_browser.py``, שאינו רץ ב-CI.
 */
import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.join(__dirname, '..', 'webapp', 'static', 'js', 'editor-tidy.js');

const warnings = [];
const sandbox = { window: {}, console: { warn: (...args) => warnings.push(args[0]) } };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(SRC, 'utf8'), sandbox);
const { EditorTidy } = sandbox.window;

let passed = 0;
let failed = 0;
function check(name, fn) {
  warnings.length = 0;
  try { fn(); passed += 1; console.log(`  ✅ ${name}`); }
  catch (e) { failed += 1; console.error(`  ❌ ${name}\n     ${e && e.message}`); }
}
function eq(actual, expected, what) {
  const a = JSON.stringify(actual);
  const b = JSON.stringify(expected);
  if (a !== b) throw new Error(`${what || ''}: expected ${b}, got ${a}`);
}
function throws(fn, what) {
  try { fn(); } catch (_e) { return; }
  throw new Error(`${what}: לא נזרקה חריגה`);
}

const NOW = 1_000_000;
const answered = (over) => ({ limit: 5, remaining: 4, guest: false, resets_in: 3600, ...over });
const quota = (over) => EditorTidy.parseQuota(answered(over), NOW);

// ---------- מה מציגים בפתיחה ----------

check('האורך נספר בתווים ולא ביחידות של JS: אימוג׳י הוא תו אחד, כמו בשרת', () => {
  eq('😀'.length, 2, 'בקרה: ב-JS הוא שניים');
  eq(EditorTidy.charCount('שלום 😀'), 6);
  eq(EditorTidy.viewAtOpen('😀'.repeat(10), 10, null), 'ready');
  eq(EditorTidy.viewAtOpen('😀'.repeat(11), 10, null), 'tooLong');
});

check('הסדר בפתיחה: ריק, ארוך מדי, מכסה שנגמרה, מוכן', () => {
  const used = quota({ remaining: 0 });
  eq(EditorTidy.viewAtOpen(' \n\t', 10, used), 'empty');
  eq(EditorTidy.viewAtOpen('א'.repeat(11), 10, used), 'tooLong');
  eq(EditorTidy.viewAtOpen('א'.repeat(10), 10, used), 'userQuota');
  eq(EditorTidy.viewAtOpen('א'.repeat(10), 10, quota({ remaining: 0, guest: true })), 'guestQuota');
  eq(EditorTidy.viewAtOpen('א'.repeat(10), 10, quota({ remaining: 1 })), 'ready');
  eq(EditorTidy.viewAtOpen('טקסט', 10, null), 'ready', 'אדמין, או מסד שלא היה זמין בטעינה');
});

check('עמוד שנשאר פתוח אחרי חצות: היום התחלף, והמכסה מלאה שוב', () => {
  const used = quota({ remaining: 0, resets_in: 60 });
  eq(EditorTidy.quotaAt(used, NOW + 59_999).remaining, 0);
  eq(EditorTidy.quotaAt(used, NOW + 60_000).remaining, 5);
  eq(EditorTidy.quotaAt(null, NOW), null);
});

check('מכסה שאינה בצורה המוכרת אינה מספר להציג', () => {
  for (const bad of [null, undefined, 5, 'x', [], {}, answered({ remaining: '4' }), answered({ limit: null }),
    answered({ resets_in: undefined }), answered({ guest: 'yes' }), answered({ remaining: NaN })]) {
    eq(EditorTidy.parseQuota(bad, NOW), null, JSON.stringify(bad));
  }
  eq(quota(), { limit: 5, remaining: 4, guest: false, resetsAt: NOW + 3_600_000 });
});

// ---------- מה עושים עם התשובה ----------

check('רק ok עם טקסט שאינו ריק מחליף את הטקסט', () => {
  eq(EditorTidy.outcomeOf(200, { ok: true, text: '# כותרת' }), { text: '# כותרת' });
  for (const [status, body] of [
    [200, null], [200, 'text'], [200, {}], [200, { ok: true }], [200, { ok: true, text: '' }], [200, { ok: true, text: ' \n' }],
    [200, { ok: true, text: 5 }], [200, { ok: 'true', text: 'x' }], [200, { text: 'x' }], [200, { ok: false, text: 'x' }],
    [500, { ok: true, text: 'x' }], [502, null], [504, { ok: false, error: 'tidy_timeout' }], [502, { ok: false, error: 'tidy_incomplete' }],
    [403, { ok: false, error: 'constructor' }], [403, { ok: false, error: ['guest_ceiling_reached'] }],
  ]) {
    eq(EditorTidy.outcomeOf(status, body), { view: 'failed' }, JSON.stringify([status, body]));
  }
});

check('טקסט שכבר מסודר לא נושא טקסט להחלפה', () => {
  eq(EditorTidy.outcomeOf(200, { ok: true, unchanged: true, text: 'x' }), { view: 'unchanged' });
});

check('לכל סירוב של השרת יש המצב שלו', () => {
  eq(EditorTidy.outcomeOf(429, { ok: false, error: 'guest_ceiling_reached' }), { view: 'guestCeiling' });
  eq(EditorTidy.outcomeOf(400, { ok: false, error: 'text_too_long' }), { view: 'tooLong' });
  eq(EditorTidy.outcomeOf(400, { ok: false, error: 'empty_text' }), { view: 'empty' });
  eq(EditorTidy.outcomeOf(429, { ok: false, error: 'daily_quota_reached', quota: answered() }), { view: 'quota', quota: answered() });
});

// ---------- מה כתוב ----------

check('המספרים בטקסטים באים מהשרת, ולא מוקלדים', () => {
  const f = { chars: 7120, maxChars: 6500, limit: 7, userLimit: 9 };
  const all = Object.fromEntries(Object.entries(EditorTidy.VIEWS).map(([name, view]) => [name, view(f)]));
  eq(all.tooLong.note, 'יש כאן 7,120 תווים, ואפשר עד 6,500 בכל פעם. מקצרים את הטקסט ומנסים שוב. השימוש לא נספר.');
  eq(all.guestQuota.note, 'ניצלת את 7 השימושים היומיים שלך כאורח.\nהתחברות חינמית מאפשרת עד 9 שימושים ביום.');
  eq(all.guestCeiling.note, 'מתחברים בחינם ומקבלים 9 שימושים ליום');
  eq(all.userQuota.lead, 'ניצלת את 7 השימושים להיום');
});

check('לכל מצב יש כפתור אחד לכל היותר, ורק "מוכן" ו"נכשל" מריצים', () => {
  const f = { chars: 1, maxChars: 1, limit: 1, userLimit: 1 };
  const runs = [];
  for (const [name, view] of Object.entries(EditorTidy.VIEWS)) {
    const v = view(f);
    if (v.button && v.login) throw new Error(`${name}: שני כפתורים`);
    if (!v.button && !v.login && !v.thinking) throw new Error(`${name}: אין מה ללחוץ`);
    if (v.button && v.button.action === 'run') runs.push(name);
  }
  eq(runs, ['ready', 'failed']);
});

check('בכל הסירובים והכשלים שאין בהם החלפה לא מוצג כמה נשארו', () => {
  const f = { chars: 1, maxChars: 1, limit: 1, userLimit: 1 };
  eq(Object.keys(EditorTidy.VIEWS).filter((name) => EditorTidy.VIEWS[name](f).quota), ['ready']);
});

// ---------- "שחזר" ----------

/** חלון, הודעה ועורך מדומים. ``storage`` — ``"works"``, ``"blocked"`` (כל גישה זורקת) או ``"full"`` (רק הכתיבה זורקת). */
function restoreSetup({ storage = 'works', stored = {}, text = 'המקור', setText } = {}) {
  const docListeners = {};
  const buttons = {};
  const sessionStorage = {
    getItem: (k) => (k in stored ? stored[k] : null),
    setItem(k, v) { if (storage === 'full') throw new Error('QuotaExceededError'); stored[k] = v; },
    removeItem(k) { delete stored[k]; },
  };
  const win = {
    document: { addEventListener: (type, fn) => { docListeners[type] = fn; } },
    get sessionStorage() { if (storage === 'blocked') throw new Error('SecurityError'); return sessionStorage; },
  };
  const notice = {
    hidden: true,
    querySelector: (sel) => ({ addEventListener: (_type, fn) => { buttons[/="(.*)"/.exec(sel)[1]] = fn; } }),
  };
  const editor = { text };
  const restore = EditorTidy.createRestore({
    win, notice, getText: () => editor.text, setText: setText || ((next) => { editor.text = next; }),
  });
  return { restore, notice, editor, stored, buttons, discardEvent: () => docListeners[EditorTidy.DISCARDED_EVENT]() };
}
const KEY = EditorTidy.RESTORE_KEY;
const ODD = '  # שלום 😀\r\n\n\tשורה עם רווח בסוף  \n\u200fסוף\n\n';

check('"שחזר" מחזיר את הטקסט תו בתו, ומוחק את העותק וההודעה', () => {
  const s = restoreSetup({ text: ODD });
  s.restore.replace('מסודר');
  eq([s.editor.text, s.stored[KEY], s.notice.hidden], ['מסודר', ODD, false]);
  s.buttons.restore();
  eq([s.editor.text, KEY in s.stored, s.notice.hidden], [ODD, false, true]);
});

check('הטקסט הקודם נשמר לפני ההחלפה, ולא אחריה', () => {
  let storedAtReplace;
  const stored = {};
  const s = restoreSetup({ stored, setText: () => { storedAtReplace = stored[KEY]; } });
  s.restore.replace('מסודר');
  eq(storedAtReplace, 'המקור');
});

check('אחרי רענון ההודעה חוזרת, ו"שחזר" עובד מהאחסון', () => {
  const s = restoreSetup({ stored: { [KEY]: ODD }, text: 'מסודר' });
  eq(s.notice.hidden, false);
  s.buttons.restore();
  eq([s.editor.text, KEY in s.stored], [ODD, false]);
});

check('בלי עותק אין הודעה, ו"שחזר" לא נוגע בטקסט', () => {
  const s = restoreSetup();
  eq(s.notice.hidden, true);
  s.restore.restore();
  eq(s.editor.text, 'המקור');
});

check('סידור נוסף שומר את הטקסט שלפני האחרון שבהם', () => {
  const s = restoreSetup();
  s.restore.replace('ראשון');
  s.restore.replace('שני');
  s.buttons.restore();
  eq([s.editor.text, s.notice.hidden], ['ראשון', true]);
});

check('✕, "ניקוי" ו"טען דוגמה" מוחקים את העותק ולא נוגעים בטקסט', () => {
  for (const act of [(s) => s.buttons.dismiss(), (s) => s.discardEvent()]) {
    const s = restoreSetup();
    s.restore.replace('מסודר');
    act(s);
    eq([s.editor.text, KEY in s.stored, s.notice.hidden], ['מסודר', false, true]);
    s.restore.restore();
    eq(s.editor.text, 'מסודר', 'אחרי המחיקה אין מה לשחזר');
  }
});

for (const storage of ['blocked', 'full']) {
  check(`אחסון ${storage}: ההחלפה ו"שחזר" עובדים מהזיכרון, עם אזהרה בקונסול`, () => {
    const s = restoreSetup({ storage });
    s.restore.replace('מסודר');
    eq([s.editor.text, s.notice.hidden], ['מסודר', false]);
    if (!warnings.length) throw new Error('לא נרשמה אזהרה');
    s.buttons.restore();
    eq([s.editor.text, s.notice.hidden], ['המקור', true]);
  });
}

check('אחסון מלא לא משאיר טקסט ישן, שהיה חוזר ברענון במקום הטקסט הנכון', () => {
  const s = restoreSetup({ storage: 'full', stored: { [KEY]: 'ישן מאוד' } });
  s.restore.replace('מסודר');
  eq(KEY in s.stored, false);
});

check('החלפה שנפלה: החריגה עולה, והעותק שהיה קודם נשאר', () => {
  const broken = () => { throw new Error('the editor is gone'); };
  const first = restoreSetup({ setText: broken });
  throws(() => first.restore.replace('מסודר'), 'בלי עותק קודם');
  eq([KEY in first.stored, first.notice.hidden], [false, true]);
  const second = restoreSetup({ stored: { [KEY]: 'קודם' }, setText: broken });
  throws(() => second.restore.replace('מסודר'), 'עם עותק קודם');
  eq(second.stored[KEY], 'קודם');
});

check('"שחזר" שנפל לא מוחק את העותק', () => {
  const s = restoreSetup({ stored: { [KEY]: 'המקור' }, setText: () => { throw new Error('the editor is gone'); } });
  throws(() => s.buttons.restore(), 'שחזור');
  eq([s.stored[KEY], s.notice.hidden], ['המקור', false]);
});

console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
