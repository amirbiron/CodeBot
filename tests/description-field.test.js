'use strict';
/**
 * בדיקות ל-``webapp/static/js/utils/description-field.js`` — התקרה של תיבת התיאור וההודעה שאחרי השמירה.
 *
 * הרצה:  node tests/description-field.test.js
 * (הג'וב ``JS Tests (node)`` ב-CI מרים כל ``tests/*.test.js`` לבד.)
 *
 * **למה לצד בדיקות הדפדפן:** ב-CI אין דפדפן, ו-``tests/test_file_description_browser.py`` מדולג שם. כאן התיבה היא דמה,
 * והאירועים נשלחים בסדר ובשדות שנמדדו בכרומיום 159: ``beforeinput``, שינוי הערך, ``input``; ובהרכבה ``beforeinput``
 * שאי אפשר לבטל, ובחירה שהיא טווח המילה שמורכבת. וכך גם ההיסטוריה: ``execCommand`` נרשם בה ושולח ``input`` בלי
 * ``beforeinput``, והצבה ל-``value`` מוחקת אותה. שהדפדפן באמת מתנהג כך — נבדק שם, לא כאן.
 */

import fs from 'fs';
import path from 'path';
import vm from 'vm';
import { fileURLToPath } from 'url';

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const SOURCE = fs.readFileSync(path.join(ROOT, 'webapp/static/js/utils/description-field.js'), 'utf8');
const MAX = 10;

/** עמוד עם תיבה אחת, והתיבה מתנהגת כמו textarea: אירוע שבוטל אינו משנה את הערך. */
function open({ value = '', href = 'https://ck.test/file/1', notice = false, edits = true } = {}) {
  const listeners = {};
  const classes = new Set();
  const counter = { textContent: '' };
  const refusal = { textContent: '', hidden: true };
  const spoken = { textContent: '' };
  const timers = new Map();
  const box = {
    querySelector: (s) => ({ '[data-description-count]': counter, '[data-description-refusal]': refusal,
      '[data-description-spoken]': spoken })[s] || null,
    classList: { toggle: (name, on) => (on ? classes.add(name) : classes.delete(name)) },
  };
  let text = value, history = [value], at = 0;
  const field = {
    get value() { return text; },
    set value(next) { text = next; history = [next]; at = 0; },
    maxLength: MAX, selectionStart: value.length, selectionEnd: value.length,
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
    setTimeout: (fn) => { timers.set(timers.size + 1, fn); return timers.size; },
    clearTimeout: (id) => { if (timers.has(id)) timers.set(id, null); },
    document: {
      execCommand(command, _ui, inserted) {
        if (!edits) return false;
        if (command === 'undo' || command === 'redo') {
          const next = at + (command === 'undo' ? -1 : 1);
          if (next < 0 || next >= history.length) return false;
          at = next;
          text = history[at];
          fire('input', { inputType: command === 'undo' ? 'historyUndo' : 'historyRedo', data: null });
          return true;
        }
        apply(command === 'delete' ? '' : inserted, field.selectionStart, field.selectionEnd);
        fire('input', { inputType: command === 'delete' ? 'deleteContentBackward' : command, data: inserted || null });
        return true;
      },
      readyState: 'complete',
      querySelectorAll: () => [field],
      querySelector: () => (notice ? noticeEl : null),
    },
    window: { location: { href }, history: { state: null, replaceState: (s, t, url) => replaced.push(String(url)) } },
  };
  vm.createContext(sandbox);
  vm.runInContext(SOURCE, sandbox);

  const record = (next) => { history = [...history.slice(0, at + 1), next]; at += 1; text = next; };
  const apply = (inserted, start, end) => {
    record(text.slice(0, start) + inserted + text.slice(end));
    field.setSelectionRange(start + inserted.length, start + inserted.length);
  };
  let composing = null;
  return {
    field, counter, refusal, classes, replaced, kept, noticeEl, spoken,
    /** Ctrl+Z ו-Ctrl+Shift+Z. */
    undo() { sandbox.document.execCommand('undo'); },
    redo() { sandbox.document.execCommand('redo'); },
    /** הזמן שאחרי ההקלדה עבר. מחזיר כמה הכרזות חיכו. */
    wait() { const due = [...timers.values()].filter(Boolean); timers.clear(); due.forEach((fn) => fn()); return due.length; },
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

check('"בטל" אחרי הרכבה שנדחתה חוזר אל מה שהיה לפניה, והטקסט שנדחה לא חוזר לתיבה בשום כיוון', () => {
  const p = open({ value: '' });
  p.enter('אאאאא');
  p.compose('בבבבבב');
  p.compose('גגגגגגג');
  const seen = [];
  for (let i = 0; i < 4; i += 1) { p.undo(); seen.push(p.field.value); }
  eq(seen[3], '', 'סוף ההיסטוריה');
  for (let i = 0; i < 4; i += 1) { p.redo(); seen.push(p.field.value); }
  eq(seen[7], 'אאאאא', '"בצע שוב"');
  eq(seen.every((v) => v === '' || v === 'אאאאא'), true, JSON.stringify(seen));
  eq(p.counter.textContent, '5');
});

check('טקסט שנדחה לפני שקוד מילא את התיבה הוא כבר לא "נדחה": "בטל" עוצר בו ולא מדלג', () => {
  const p = open();
  p.compose('א'.repeat(11));
  p.fill('א'.repeat(12));
  for (let i = 0; i < 2; i += 1) { p.select(0, 1); p.enter(''); }
  eq(p.field.value.length, 10);
  p.undo();
  eq(p.field.value.length, 11);
});

check('הרכבה שנדחתה מעל טקסט מסומן מחזירה אותו, עם ירידת השורה שבו', () => {
  const p = open();
  p.enter('אב\nגד');
  p.select(1, 4);
  p.compose('ה'.repeat(9));
  eq(p.field.value, 'אב\nגד');
  eq(`${p.field.selectionStart},${p.field.selectionEnd}`, '4,4', 'הסמן');
  p.undo();
  p.undo();
  eq(p.field.value, '', '"בטל"');
});

check('דפדפן שלא מבצע את execCommand: הערך מוחזר בהצבה, והסמן במקומו', () => {
  const p = open({ value: 'אאאאא', edits: false });
  p.select(2, 2);
  p.compose('בבבבבב');
  eq(p.field.value, 'אאאאא');
  eq(`${p.field.selectionStart},${p.field.selectionEnd}`, '2,2', 'הסמן');
  eq(p.refusal.hidden, false);
});

check('קורא מסך שומע את המונה פעם אחת אחרי שההקלדה נעצרה, ולא כשקוד ממלא את התיבה', () => {
  const p = open({ value: 'אא' });
  p.fill('אאא');
  eq(p.wait(), 0, 'מילוי מקוד');
  ['ב', 'ב', 'ב'].forEach((c) => p.enter(c));
  eq(p.spoken.textContent, '', 'באמצע ההקלדה');
  eq(p.wait(), 1, 'הכרזות');
  eq(p.spoken.textContent, '6 מתוך 10 תווים');
  p.enter('ב');
  p.fill('אא');
  eq(p.wait(), 0, 'החלון נפתח מחדש לפני שההכרזה הקודמת נשמעה');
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
