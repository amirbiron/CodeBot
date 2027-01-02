/**
 * מה שעמוד הבית שומר בדפדפן (``webapp/static_build/home-notes/changes.mjs``) — הכלל, בלי דפדפן.
 *
 * הרצה:  node tests/home-notes.test.js
 * (קובץ עצמאי שמריץ את הבדיקות בעצמו ויוצא בקוד 1 בכישלון: ``.github/workflows/ci.yml`` מריץ את
 *  ``tests/*.test.js`` בלולאה עם ``node "$f"``.)
 *
 * שני דברים חייבים להישאר נכונים: **נשמר רק מה שהשתנה**, אחרת תיקון נוסח שלנו לא יגיע למי שרק גרר פתק או צבע אותו; ו**מה
 * שבאחסון לא מפיל את העמוד**, גם כשהוא חסום, מלא, מגרסה אחרת או ערוך ביד. איך זה נראה בעמוד —
 * ``tests/test_home_page_browser.py``. ועוד דבר אחד על ה-HTML שנבנה מראש (``server-html.mjs``): טקסט של פתק אינו קוד של Jinja.
 */
import assert from 'node:assert/strict';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { homeNotesTemplate } from '../webapp/static_build/home-notes/server-html.mjs';
import { createChanges } from '../webapp/static_build/home-notes/changes.mjs';

const KEY = 'ck-home-notes';
const COLORS = { yellow: {}, ivory: {} };
const NOTES = [
  { id: 'a', color: 'yellow', title: 'שם', text: 'מקור' },
  { id: 'b', color: 'ivory', title: '', text: 'שני' },
];

/** אחסון בזיכרון. ``broken`` — ``read``/``write``: הפעולה זורקת; ``gone``: הגישה עצמה זורקת, כמו כשחוסמים cookies. */
function storage(initial, broken) {
  const data = new Map(initial === undefined ? [] : [[KEY, initial]]);
  const boom = () => { throw new Error('denied'); };
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    get: () => (broken === 'gone' ? boom() : {
      getItem: (key) => (broken === 'read' ? boom() : data.get(key) ?? null),
      setItem: (key, value) => (broken === 'write' ? boom() : data.set(key, value)),
      removeItem: (key) => data.delete(key),
    }),
  });
  return () => (data.has(KEY) ? JSON.parse(data.get(KEY)) : null);
}

let passed = 0;
let failed = 0;
function check(name, run) {
  try {
    run();
    passed += 1;
    console.log(`  ✓ ${name}`);
  } catch (error) {
    failed += 1;
    console.log(`  ✗ ${name}\n      ${error.message}`);
  }
}

console.log('home-notes:');

check('נשמר רק השדה שהשתנה, ושדה שחזר למקור יורד', () => {
  const stored = storage();
  const changes = createChanges(NOTES, COLORS);
  assert.equal(changes.any(), false);
  changes.set('a', { title: 'אחר' });
  changes.set('a', { x: 30, y: 0 });
  assert.deepEqual(stored(), { a: { title: 'אחר', x: 30 } });
  changes.set('a', { title: 'שם', x: 0 });
  assert.equal(stored(), null, 'פתק שחזר כולו למקור לא משאיר כלום באחסון');
  assert.equal(changes.changed('a'), false);
});

check('תיקון נוסח שלנו מגיע גם למי ששינה משהו אחר באותו פתק', () => {
  storage(JSON.stringify({ a: { color: 'ivory' } }));
  const fixed = [{ ...NOTES[0], text: 'נוסח מתוקן' }, NOTES[1]];
  const now = createChanges(fixed, COLORS).now('a');
  assert.equal(now.text, 'נוסח מתוקן');
  assert.equal(now.color, 'ivory');
});

check('ומי ששמר בדיוק את הנוסח החדש כבר לא נחשב כמי ששינה', () => {
  storage(JSON.stringify({ a: { text: 'נוסח מתוקן' } }));
  assert.equal(createChanges([{ ...NOTES[0], text: 'נוסח מתוקן' }], COLORS).any(), false);
});

check('שדה לא תקין לא נקרא, והתקינים שלידו כן', () => {
  storage(JSON.stringify({
    a: { title: 7, color: 'mauve', x: '12', y: 40, off: 'yes', text: ['x'], extra: 1 }, b: 'x', nobody: { off: true },
  }));
  const changes = createChanges(NOTES, COLORS);
  assert.deepEqual(changes.now('a'), { ...NOTES[0], x: 0, y: 40, off: false });
  assert.equal(changes.changed('b'), false);
});

check('צבע בשם של מאפיין מובנה אינו צבע', () => {
  storage(JSON.stringify({ a: { color: 'constructor' } }));
  assert.equal(createChanges(NOTES, COLORS).changed('a'), false);
});

for (const [name, initial] of [['לא JSON', '{oops'], ['null', 'null'], ['מספר', '5'], ['מערך', '[{"off":true}]']]) {
  check(`אחסון פגום (${name}) — כמו ביקור ראשון`, () => {
    storage(initial);
    assert.equal(createChanges(NOTES, COLORS).any(), false);
  });
}

for (const broken of ['gone', 'read', 'write']) {
  check(`אחסון חסום או מלא (${broken}) — העמוד עובד, ורק לא זוכר`, () => {
    storage(undefined, broken);
    const changes = createChanges(NOTES, COLORS);
    changes.set('a', { off: true });
    assert.equal(changes.now('a').off, true);
    changes.reset(['a']);
    assert.equal(changes.any(), false);
  });
}

check('שתי לשוניות לא דורסות זו את זו: כל שינוי חל על מה ששמור עכשיו', () => {
  const stored = storage();
  const first = createChanges(NOTES, COLORS);
  const second = createChanges(NOTES, COLORS);
  first.set('a', { title: 'מהראשונה' });
  second.set('b', { x: 7 });
  second.set('a', { color: 'ivory' });
  assert.deepEqual(stored(), { a: { title: 'מהראשונה', color: 'ivory' }, b: { x: 7 } });
  first.reset(['a']);
  assert.deepEqual(stored(), { b: { x: 7 } }, 'החזרה של פתק אחד לא נוגעת באחרים');
  second.reset(['b']);
  assert.equal(stored(), null);
  assert.equal(second.any(), false, 'ומה שהוחזר בלשונית אחרת לא חוזר');
});

check('מה שלא נכתב כי האחסון מלא לא הולך לאיבוד בשינוי הבא', () => {
  storage(undefined, 'write');
  const changes = createChanges(NOTES, COLORS);
  changes.set('a', { title: 'רק בזיכרון' });
  changes.set('b', { x: 3 });
  assert.equal(changes.now('a').title, 'רק בזיכרון');
  assert.equal(changes.now('b').x, 3);
});

check('אחסון שהתפנה מקבל רק את מה שהשתנה כאן, ולא תמונה ישנה של הכול', () => {
  const stored = storage(JSON.stringify({ a: { title: 'ישן', color: 'ivory' }, b: { x: 1 } }));
  const here = createChanges(NOTES, COLORS);
  const write = localStorage.setItem;
  let full = true;
  const real = { ...localStorage };
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, get: () => ({ ...real, setItem: (...args) => { if (full) throw new Error('quota'); write(...args); } }) });
  here.set('a', { title: 'שלי' });
  here.reset(['b']);
  here.set('b', { title: 'מההתחלה' });
  assert.deepEqual([here.now('a').title, here.now('b').x], ['שלי', 0], 'בזמן שהאחסון מלא העמוד מראה את השינוי');
  // בינתיים לשונית אחרת הצליחה לכתוב
  write(KEY, JSON.stringify({ a: { title: 'ישן', off: true }, b: { x: 9, color: 'yellow' } }));
  full = false;
  here.set('a', { y: 4 });
  assert.deepEqual(stored(), { a: { title: 'שלי', off: true, y: 4 }, b: { title: 'מההתחלה' } }, 'ופתק שהוחזר כאן למקור מתחיל ממנו');
});

check('אחסון שהתקלקל באמצע לא מוחק את מה שהגולש כבר עשה', () => {
  const stored = storage();
  const changes = createChanges(NOTES, COLORS);
  changes.set('a', { title: 'שלי' });
  localStorage.setItem(KEY, '{oops');
  changes.set('b', { x: 2 });
  assert.deepEqual(stored(), { a: { title: 'שלי' }, b: { x: 2 } });
});

check('שינוי בלשונית אחרת מגיע מיד, ושינוי באחסון שאינו שלנו לא', () => {
  const listeners = [];
  globalThis.window = { addEventListener: (type, listener) => { assert.equal(type, 'storage'); listeners.push(listener); } };
  try {
    storage();
    const here = createChanges(NOTES, COLORS);
    const seen = [];
    here.onChangeElsewhere(() => seen.push(here.now('a').title));
    createChanges(NOTES, COLORS).set('a', { title: 'משם' });
    listeners[0]({ key: 'user_theme' });
    assert.deepEqual(seen, []);
    listeners[0]({ key: KEY });
    assert.deepEqual(seen, ['משם']);
    localStorage.removeItem(KEY);
    listeners[0]({ key: null });
    assert.deepEqual(seen, ['משם', 'שם'], 'ניקוי של כל האחסון');
  } finally {
    delete globalThis.window;
  }
});

check('טקסט של פתק אינו קוד של Jinja, גם כשכתוב בו ``endraw``', () => {
  const root = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
  const html = homeNotesTemplate(root, [{ id: 'x', group: 'hero', color: 'yellow', title: '{{ title }}', text: 'א {% endraw %} {{ 7 * 7 }} {# הערה #}' }]);
  const inside = /\{% macro hero\(\) %\}([\s\S]*?)\{% endmacro %\}/.exec(html)[1];
  assert.match(inside, /א &#123;% endraw %&#125; &#123;&#123; 7 \* 7 &#125;&#125; &#123;# הערה #&#125;/);
  assert.doesNotMatch(inside, /[{}]/);
});

console.log(`\n${passed} עברו, ${failed} נכשלו`);
process.exit(failed === 0 ? 0 : 1);
