/**
 * בדיקות ל-``webapp/static/js/offline-notice.js`` — ההודעה "אין חיבור לשרת": מה נחשב ניתוק, השורות והקצב, ובחירת המקום.
 *
 * הרצה:  node tests/offline-notice.test.js
 * (הג'וב ``JS Tests (node)`` ב-CI מרים כל ``tests/*.test.js`` לבד.)
 *
 * הקובץ נטען כמו בדפדפן — script קלאסי שמגדיר ``window.CkOfflineNotice``. **מה לא כאן:** הרכיב עצמו (DOM, כניסה, יציאה, מיקום
 * מול מלבנים אמיתיים) — את זה בודק ``tests/test_offline_notice_browser.py`` בכרומיום. מתי הפתקים מפעילים את ההודעה —
 * ``tests/sticky-notes-target.test.js``.
 */

import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const MODULE_PATH = path.join(__dirname, '..', 'webapp', 'static', 'js', 'offline-notice.js');

function load() {
  const sandbox = { window: {} };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(MODULE_PATH, 'utf8'), sandbox);
  return sandbox.window.CkOfflineNotice;
}

const N = load();
let passed = 0;
let failed = 0;
function check(name, fn) {
  try { fn(); passed += 1; } catch (e) { failed += 1; console.error(`✗ ${name}\n    ${e && e.message}`); }
}
function eq(actual, expected, what) {
  const a = JSON.stringify(actual);
  const b = JSON.stringify(expected);
  if (a !== b) throw new Error(`${what || ''} — ציפיתי ל-${b}, קיבלתי ${a}`);
}

check('המודול מוקפא, ואינו מריץ כלום בטעינה', () => {
  eq(Object.isFrozen(N), true);
  // הטעינה בסנדבוקס בלי ``document`` עברה — כלומר אף שורה ברמת המודול לא נגעה ב-DOM.
});

// ── מה נחשב ניתוק ───────────────────────────────────────────────────────────

check('ניתוק: 502, 503 ו-504 בלבד — 500, 4xx ו-2xx הם תשובה של השרת', () => {
  [502, 503, 504, '503'].forEach((s) => eq(N.isDisconnectStatus(s), true, String(s)));
  [500, 501, 505, 400, 404, 409, 429, 200, 0, null, undefined, 'x'].forEach((s) => eq(N.isDisconnectStatus(s), false, String(s)));
});

check('סוג הניתוק: רק navigator.onLine === false הוא "אין חיבור לאינטרנט"', () => {
  const sandbox = { window: {}, navigator: { onLine: false } };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(MODULE_PATH, 'utf8'), sandbox);
  eq(sandbox.window.CkOfflineNotice.connectionKind(), 'internet');
  sandbox.navigator.onLine = true;
  eq(sandbox.window.CkOfflineNotice.connectionKind(), 'server', 'true אינו ראיה לחיבור, אבל גם לא לניתוק אצל המשתמש');
  sandbox.navigator.onLine = undefined;
  eq(sandbox.window.CkOfflineNotice.connectionKind(), 'server', 'בלי ערך');
});

// ── הטקסטים והקצב ───────────────────────────────────────────────────────────

check('השורות: הפתקים פותחים בשתי שורות משלהם, המסמך בשורה משלו, ומשם אותן שורות', () => {
  const note = N.linesFor('note', 'server');
  const doc = N.linesFor('doc', 'server');
  eq(note.slice(0, 3), ['מה שכתבת יישמר לבד תכף', 'רק לא לסגור את העמוד בינתיים', 'השרת כרגע מתעדכן']);
  eq(doc.slice(0, 2), ['עוד לא ללחוץ על ״שמור״', 'השרת כרגע מתעדכן']);
  eq(note.slice(2), doc.slice(1), 'מ"השרת כרגע מתעדכן" ועד הסוף — זהות');
  eq(note.length, 37, 'שלושים ושבע שורות בפתקים');
  eq(note[note.length - 1], 'דווחו לי @moominAmir', 'השורה האחרונה');
  eq(note.every((l) => l === l.trim() && l.length > 0), true, 'בלי רווחים בקצוות ובלי שורה ריקה');
});

check('בלי אינטרנט: רק שורות הפתיחה, לפני "השרת כרגע מתעדכן"', () => {
  eq(N.linesFor('note', 'internet'), ['מה שכתבת יישמר לבד תכף', 'רק לא לסגור את העמוד בינתיים']);
  eq(N.linesFor('doc', 'internet'), ['עוד לא ללחוץ על ״שמור״']);
});

check('הכותרות, מה שמתחת ל"מחובר שוב", ומשטח לא מוכר', () => {
  eq(N.TITLE.server, 'אין חיבור לשרת');
  eq(N.TITLE.internet, 'אין חיבור לאינטרנט');
  eq(N.TITLE.back, 'מחובר שוב');
  eq(N.BACK_LINE.note, 'הפתק נשמר');
  eq(N.BACK_LINE.doc, 'אפשר לשמור');
  let threw = false;
  try { N.linesFor('archive', 'server'); } catch (_) { threw = true; }
  eq(threw, true, 'משטח לא מוכר נזרק, ולא נופל לשורות של מישהו אחר');
});

check('הקצב: 2.4 שניות לשורה, לפי הזמן שעבר, והשורה האחרונה נשארת', () => {
  eq(N.LINE_MS, 2400);
  eq(N.BACK_MS, 2800);
  eq(N.lineIndexAt(0, 37), 0);
  eq(N.lineIndexAt(2399, 37), 0);
  eq(N.lineIndexAt(2400, 37), 1);
  eq(N.lineIndexAt(10 * 2400 + 5, 37), 10, 'הודעה שחזרה אחרי 24 שניות ממשיכה בשורה 11');
  eq(N.lineIndexAt(60 * 60 * 1000, 37), 36, 'אין לופ חוזר');
  eq(N.lineIndexAt(-5, 37), 0, 'זמן שלילי');
  eq(N.lineIndexAt(5000, 1), 0, 'שורה אחת');
});

check('הקצב: כמה זמן עד השורה הבאה — מהגבול של השורה, ולא 2.4 שניות מעכשיו', () => {
  eq(N.msToNextLine(0, 37), 2400);
  eq(N.msToNextLine(1000, 37), 1400);
  eq(N.msToNextLine(2400, 37), 2400);
  eq(N.msToNextLine(36 * 2400, 37), null, 'בשורה האחרונה — אין עוד');
  eq(N.msToNextLine(0, 1), null, 'שורה אחת');
});

// ── הפינה ───────────────────────────────────────────────────────────────────

const VIEW = { left: 0, top: 0, width: 1280, height: 800 };
const SIZE = { width: 294, height: 60 };
const GAP = 12;
const rectAt = (corner) => N.cornerRect(corner, VIEW, SIZE, GAP);

check('פינה: המלבן בכל פינה, במרחק מהקצה', () => {
  eq(rectAt('top-left'), { left: 12, top: 12, right: 306, bottom: 72 });
  eq(rectAt('bottom-right'), { left: 974, top: 728, right: 1268, bottom: 788 });
  // האזור שנראה מעל המקלדת: הפינה התחתונה היא שלו, ולא של החלון.
  eq(N.cornerRect('bottom-left', { left: 0, top: 0, width: 1280, height: 450 }, SIZE, GAP).bottom, 438);
});

check('פינה: סדר העדיפות — שמאל למעלה, ימין למעלה, שמאל למטה, ימין למטה', () => {
  eq(N.CORNERS, ['top-left', 'top-right', 'bottom-left', 'bottom-right']);
  const pick = (obstacles, current) => N.pickCorner({ view: VIEW, size: SIZE, gap: GAP, obstacles, current });
  eq(pick([]), 'top-left');
  eq(pick([rectAt('top-left')]), 'top-right');
  eq(pick([rectAt('top-left'), rectAt('top-right')]), 'bottom-left');
  eq(pick([rectAt('top-left'), rectAt('top-right'), rectAt('bottom-left')]), 'bottom-right');
  eq(pick([rectAt('top-left'), rectAt('top-right'), rectAt('bottom-left'), rectAt('bottom-right')]), null, 'אין פינה — לא מציגים');
});

check('פינה: יציבות — נשארת בפינה שלה כל עוד היא פנויה, גם כשהתפנתה עדיפה', () => {
  const pick = (obstacles, current) => N.pickCorner({ view: VIEW, size: SIZE, gap: GAP, obstacles, current });
  eq(pick([], 'bottom-right'), 'bottom-right');
  eq(pick([rectAt('bottom-right')], 'bottom-right'), 'top-left', 'משהו כיסה אותה — עוברת לפי הסדר');
  eq(pick([], 'nowhere'), 'top-left', 'פינה לא מוכרת אינה "נוכחית"');
});

check('פינה: מגע בקצה אינו כיסוי, ומלבן ריק אינו תופס', () => {
  const pick = (obstacles) => N.pickCorner({ view: VIEW, size: SIZE, gap: GAP, obstacles });
  // פתק שמתחיל בדיוק איפה שההודעה נגמרת.
  eq(pick([{ left: 306, top: 0, right: 600, bottom: 400 }]), 'top-left');
  eq(pick([{ left: 305, top: 0, right: 600, bottom: 400 }]), 'top-right', 'פיקסל אחד בתוך המלבן');
  eq(pick([{ left: 50, top: 50, right: 50, bottom: 300 }]), 'top-left', 'רוחב אפס — אלמנט מוסתר');
});

check('פינה: הגודל הכי גדול נבדק — שורה ארוכה לא תגדל לתוך פתק', () => {
  // הודעה בגובה 60 נכנסת מעל פתק שמתחיל ב-75; בגובה 80 (הגרסה הצרה בשתי שורות) — לא.
  const note = { left: 0, top: 75, right: 400, bottom: 400 };
  eq(N.pickCorner({ view: VIEW, size: { width: 220, height: 60 }, gap: GAP, obstacles: [note] }), 'top-left');
  eq(N.pickCorner({ view: VIEW, size: { width: 220, height: 80 }, gap: GAP, obstacles: [note] }), 'top-right');
});

check('פינה: הודעה גדולה מהאזור שנראה — אין פינה', () => {
  eq(N.pickCorner({ view: { left: 0, top: 0, width: 300, height: 800 }, size: SIZE, gap: GAP, obstacles: [] }), null);
  eq(N.pickCorner({ view: { left: 0, top: 0, width: 1280, height: 70 }, size: SIZE, gap: GAP, obstacles: [] }), null);
});

// ── השורה (עמודי המסמך) ───────────────────────────────────────────────────

check('קטעים פנויים: מה שנשאר בשורה אחרי הכפתורים, גם כשהם חופפים או חורגים', () => {
  eq(N.freeIntervals({ left: 0, right: 1000 }, []), [{ left: 0, right: 1000 }]);
  eq(N.freeIntervals({ left: 0, right: 1000 }, [{ left: 900, right: 1000 }, { left: 0, right: 100 }]),
    [{ left: 100, right: 900 }]);
  eq(N.freeIntervals({ left: 0, right: 1000 }, [{ left: 200, right: 400 }, { left: 300, right: 500 }]),
    [{ left: 0, right: 200 }, { left: 500, right: 1000 }], 'חפיפה');
  eq(N.freeIntervals({ left: 100, right: 500 }, [{ left: -50, right: 150 }, { left: 450, right: 900 }]),
    [{ left: 150, right: 450 }], 'חריגה מהשורה');
  eq(N.freeIntervals({ left: 0, right: 100 }, [{ left: 0, right: 100 }]), [], 'הכול תפוס');
});

check('מקום בשורה: שמאל, ימין או אמצע — ורק כשיש רוחב', () => {
  const free = [{ left: 100, right: 300 }, { left: 400, right: 1000 }];
  eq(N.placeInRow(free, 384, 8, 'left'), 408, 'שמאל — הקטע השמאלי שהיא נכנסת בו');
  eq(N.placeInRow(free, 384, 8, 'right'), 608, 'ימין — צמודה לקצה הימני');
  eq(N.placeInRow(free, 384, 8, 'center'), 508, 'אמצע');
  eq(N.placeInRow([{ left: 0, right: 399 }], 384, 8, 'left'), null, 'חסר פיקסל — לא מציגים, לא מקטינים');
  eq(N.placeInRow([{ left: 0, right: 400 }], 384, 8, 'left'), 8);
  eq(N.placeInRow([], 384, 8, 'left'), null);
});

check('הרוחב של כל גרסה כתוב רק ב-CSS — ה-JS מודד אותו, ואינו חוזר עליו (H7)', () => {
  const css = fs.readFileSync(path.join(__dirname, '..', 'webapp', 'static', 'css', 'offline-notice.css'), 'utf8');
  const js = fs.readFileSync(MODULE_PATH, 'utf8');
  // רק הרוחב של ההודעה עצמה בכל גרסה — הכללים של ``.ck-offline.ck-offline`` — ולא של התקע שבתוכה.
  const widths = [...css.matchAll(/\.ck-offline\.ck-offline(?:\.[a-z-]+)*\s*\{[^}]*?\bwidth\s*:\s*(\d+)px/g)].map((m) => m[1]);
  eq(widths.length, 3, `הרוחבים של שלוש הגרסאות ב-CSS: ${widths}`);
  widths.forEach((w) => eq(new RegExp(`\\b${w}\\b`).test(js), false, `${w} כתוב גם ב-offline-notice.js`));
});

console.log(`offline-notice: ${passed} passed, ${failed} failed`);
if (failed) process.exit(1);
