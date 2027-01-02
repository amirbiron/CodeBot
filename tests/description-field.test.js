'use strict';
/**
 * בדיקות ל-``webapp/static/js/utils/description-field.js`` — התקרה של תיבת התיאור וההודעה שאחרי השמירה.
 *
 * הרצה:  node tests/description-field.test.js
 * (הג'וב ``JS Tests (node)`` ב-CI מרים כל ``tests/*.test.js`` לבד.)
 *
 * **למה לצד בדיקות הדפדפן:** ב-CI אין דפדפן, ו-``tests/test_file_description_browser.py`` מדולג שם. כאן התיבה היא דמה,
 * והאירועים נשלחים בסדר ובשדות שנמדדו בכרומיום 159: ``beforeinput``, שינוי הערך, ``input``; ובהרכבה ``beforeinput``
 * שאי אפשר לבטל, ובחירה שהיא טווח המילה שמורכבת. שהדפדפן באמת מתנהג כך — נבדק שם, לא כאן.
 */

import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const SOURCE = fs.readFileSync(path.join(ROOT, 'webapp/static/js/utils/description-field.js'), 'utf8');
const MAX = 10;

/** עמוד עם תיבה אחת, והתיבה מתנהגת כמו textarea: אירוע שבוטל אינו משנה את הערך. */
function open({ value = '', href = 'https://ck.test/file/1', notice = false } = {}) {
  const listeners = {};
  const classes = new Set();
  const counter = { textContent: '' };
  const refusal = { textContent: '', hidden: true };
  const box = {
    querySelector: (s) => ({ '[data-description-count]': counter, '[data-description-refusal]': refusal })[s] || null,
    classList: { toggle: (name, on) => (on ? classes.add(name) : classes.delete(name)) },
  };
  const field = {
    value, maxLength: MAX, selectionStart: value.length, selectionEnd: value.length,
    closest: () => box,
    removeAttribute(name) { if (name === 'maxlength') this.maxLength = -1; },
    setSelectionRange(a, b) { this.selectionStart = a; this.selectionEnd = b; },
    addEventListener: (type, fn) => { (listeners[type] = listeners[type] || []).push(fn); },
  };
  const fire = (type, event) => (listeners[type] || []).forEach((fn) => fn(event));
  const kept = { textContent: '' };
  const noticeEl = { hidden: true, dataset: { descriptionKept: 'description_kept' }, querySelector: () => kept };
  const replaced = [];
  const sandbox = {
    URL, Set, Object,
    document: {
      readyState: 'complete',
      querySelectorAll: () => [field],
      querySelector: () => (notice ? noticeEl : null),
    },
    window: { location: { href }, history: { state: null, replaceState: (s, t, url) => replaced.push(String(url)) } },
  };
  vm.createContext(sandbox);
  vm.runInContext(SOURCE, sandbox);

  const apply = (text, start, end) => {
    field.value = field.value.slice(0, start) + text + field.value.slice(end);
    field.setSelectionRange(start + text.length, start + text.length);
  };
  let composing = null;
  return {
    field, counter, refusal, classes, replaced, kept, noticeEl,
    select(a, b) { field.setSelectionRange(a, b); },
    /** קלט שאפשר לבטל: הקלדה, הדבקה, או טקסט שהמקלדת מכניסה בבת אחת. מחזיר אם הוא בוטל לפני שהתיבה השתנתה. */
    enter(text, inputType = 'insertText') {
      let prevented = false;
      fire('beforeinput', { inputType, data: text, cancelable: true, isComposing: false, preventDefault: () => { prevented = true; } });
      if (prevented) return true;
      apply(text.replace(/\r\n?/g, '\n'), field.selectionStart, field.selectionEnd);
      fire('input', { inputType, data: text });
      return false;
    },
    /** עדכון של הרכבה: כל פעם המילה כולה, במקום מה שהורכב עד עכשיו. */
    compose(text) {
      if (!composing) { composing = true; fire('compositionstart', {}); }
      const [start, end] = [field.selectionStart, field.selectionEnd];
      fire('beforeinput', { inputType: 'insertCompositionText', data: text, cancelable: false, isComposing: true, preventDefault: () => {} });
      apply(text, start, end);
      fire('input', { inputType: 'insertCompositionText', data: text });
      // בזמן הרכבה הבחירה שהאירוע הבא רואה היא טווח המילה.
      if (field.value.slice(start, start + text.length) === text) field.setSelectionRange(start, start + text.length);
    },
    /** שינוי שאינו הכנסה — מחיקה או "בטל". */
    change(next, inputType) {
      fire('beforeinput', { inputType, data: null, cancelable: true, isComposing: false, preventDefault: () => {} });
      field.value = next;
      fire('input', { inputType, data: null });
    },
    /** קוד שממלא את התיבה: טיוטה ששוחזרה, חלון שנפתח. */
    fill(next) { field.value = next; fire('input', {}); },
  };
}

let passed = 0, failed = 0;
function check(name, fn) {
  try { fn(); passed += 1; } catch (e) { failed += 1; console.error(`✗ ${name}\n    ${e && e.message}`); }
}
function eq(actual, expected, what) {
  if (actual !== expected) throw new Error(`${what || ''} — ציפיתי ל-${JSON.stringify(expected)}, קיבלתי ${JSON.stringify(actual)}`);
}

check('הסקריפט לוקח את האכיפה: maxlength יורד והמונה מתמלא', () => {
  const p = open({ value: 'שלום' });
  eq(p.field.maxLength, -1);
  eq(p.counter.textContent, '4');
});

['insertFromPaste', 'insertText'].forEach((type) => {
  check(`${type}: טקסט שלא נכנס כולו לא נכנס, ומה שמגיע בדיוק לתקרה נכנס`, () => {
    const p = open({ value: 'אאאאא' });
    p.enter('בבבבבב', type);
    eq(p.field.value, 'אאאאא');
    eq(p.refusal.hidden, false, 'ההודעה');
    eq(p.refusal.textContent, 'הטקסט לא נכנס: התיאור היה מגיע ל-11 תווים, והמקסימום הוא 10.');
    p.enter('בבבבב', type);
    eq(p.field.value, 'אאאאאבבבבב');
    eq(p.refusal.hidden, true, 'ההודעה ירדה');
  });
});

check('הדבקה שנדחתה מבוטלת לפני שהתיבה משתנה — החזרה של הערך אחר כך הייתה מוחקת את ההיסטוריה של "בטל"', () => {
  const p = open({ value: 'אאאאא' });
  eq(p.enter('בבבבבב', 'insertFromPaste'), true);
  eq(p.enter('בבבבבב'), true);
  eq(p.enter('ב'), false);
});

check('הדבקה על טקסט מסומן נספרת אחרי ההחלפה', () => {
  const p = open({ value: 'א'.repeat(10) });
  p.select(0, 4);
  p.enter('בבבב', 'insertFromPaste');
  eq(p.field.value, 'בבבבאאאאאא');
  p.select(0, 4);
  p.enter('גגגגג', 'insertFromPaste');
  eq(p.field.value, 'בבבבאאאאאא');
});

check('CRLF מהלוח נספר כתו אחד, כמו שה-textarea שומר אותו', () => {
  const p = open({ value: 'אאאאאא' });
  p.enter('ב\r\nב\r\n', 'insertFromPaste');
  eq(p.field.value, 'אאאאאאב\nב\n');
});

check('הקלדה מעל התקרה נעצרת בשקט, והדבקה של תו אחד מסבירה', () => {
  const p = open({ value: 'א'.repeat(10) });
  p.enter('ב');
  p.enter('💫');
  eq(p.field.value, 'א'.repeat(10));
  eq(p.refusal.hidden, true, 'הקלדה');
  p.enter('ב', 'insertFromPaste');
  eq(p.refusal.hidden, false, 'הדבקה');
});

check('אימוג\'י הוא תו אחד, כמו בשרת', () => {
  const p = open();
  p.enter('💫'.repeat(10), 'insertFromPaste');
  eq(p.counter.textContent, '10');
  eq(p.field.value.length, 20);
});

check('הרכבה: טקסט שלם שלא נכנס מוחזר, עם הודעה', () => {
  const p = open({ value: 'אאאאא' });
  p.compose('בבבבבב');
  eq(p.field.value, 'אאאאא');
  eq(p.refusal.hidden, false);
});

check('הרכבה על טקסט מסומן: תו אחד יותר מדי הוא עדיין טקסט שלם, ולכן יש הודעה', () => {
  const p = open({ value: 'א'.repeat(10) });
  p.select(0, 4);
  p.compose('בבבבב');
  eq(p.field.value, 'א'.repeat(10));
  eq(p.refusal.hidden, false);
});

check('הרכבה תו אחר תו נעצרת בשקט, והמילה לא נשארת מסומנת', () => {
  const p = open({ value: 'א'.repeat(8) });
  ['ב', 'בג', 'בגד'].forEach((word) => p.compose(word));
  eq(p.field.value, 'א'.repeat(8) + 'בג');
  eq(p.refusal.hidden, true, 'ההודעה');
  eq(`${p.field.selectionStart},${p.field.selectionEnd}`, '10,10', 'הסמן');
});

check('תיאור ישן שארוך מהתקרה: אפשר לקצר ולהחליף בו, ואי אפשר להאריך', () => {
  const old = 'א'.repeat(15);
  const p = open({ value: old });
  eq(p.classes.has('is-over'), true);
  p.enter('ב', 'insertFromPaste');
  eq(p.field.value, old);
  p.select(0, 3);
  p.enter('בבב', 'insertFromPaste');
  eq(p.field.value, 'בבב' + 'א'.repeat(12));
  p.change('א'.repeat(9), 'deleteByCut');
  eq(p.classes.has('is-over'), false);
  p.change(old, 'historyUndo');
  eq(p.field.value, old, '"בטל"');
});

check('קוד שממלא את התיבה אינו נחסם, והמונה מתעדכן', () => {
  const p = open();
  p.enter('א'.repeat(11), 'insertFromPaste');
  p.fill('א'.repeat(12));
  eq(p.field.value.length, 12);
  eq(p.counter.textContent, '12');
  eq(p.refusal.hidden, true);
});

check('ההודעה שאחרי השמירה: האורך מהכתובת, והפרמטר יורד ממנה', () => {
  const p = open({ notice: true, href: 'https://ck.test/file/1?a=1&description_kept=1250#L3' });
  eq(p.noticeEl.hidden, false);
  eq(p.kept.textContent, '1,250');
  eq(p.replaced.join(), 'https://ck.test/file/1?a=1#L3');
});

check('ערך שאינו מספר לא מוצג, ובלי הפרמטר הכתובת לא נוגעת', () => {
  const bad = open({ notice: true, href: 'https://ck.test/file/1?description_kept=%3Cb%3E' });
  eq(bad.noticeEl.hidden, true);
  const none = open({ notice: true });
  eq(none.noticeEl.hidden, true);
  eq(none.replaced.length, 0);
});

console.log(`description-field: ${passed} passed, ${failed} failed`);
if (failed) process.exit(1);
