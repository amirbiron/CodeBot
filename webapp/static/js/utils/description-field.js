/**
 * התיבה של תיאור קובץ: עוצרת בתקרה, ודוחה הדבקה שלא נכנסת כולה במקום לחתוך אותה.
 *
 * ה-HTML מגיע מ-``components/description_field.html``, והתקרה מ-``maxlength`` שהשרת כתב שם
 * (``FILE_DESCRIPTION_MAX_CHARS`` ב-``file_description.py``). ארבע תיבות משתמשות בזה: עמוד העריכה, עמוד ההעלאה,
 * "ערוך תיאור" בעמוד הקובץ, והעריכה המהירה בדשבורד. השרת בודק שוב בכל מקרה.
 *
 * **למה לא להשאיר את זה ל-``maxlength``.** הוא חותך הדבקה ארוכה ומכניס את תחילתה, וסופר יחידות UTF-16, כלומר
 * אימוג'י אחד הוא שני תווים; השרת סופר קוד-פוינטים. לכן הסקריפט קורא ממנו את המספר, מסיר אותו, וסופר כמו השרת.
 *
 * **שני מסלולים לטקסט שנכנס** (נמדד בכרומיום 159, דסקטופ; על אנדרואיד אמיתי לא נבדק):
 *
 * 1. ``beforeinput`` — הקלדה, הדבקה, וטקסט שלם שהמקלדת מכניסה כ-``insertText`` בלי אירוע ``paste``. האורך שאחרי
 *    השינוי מחושב מראש, וכשהוא מעל התקרה השינוי מבוטל.
 * 2. ``input`` — כשאי אפשר לבטל (``insertCompositionText``, הדרך של מקלדת אנדרואיד) או לחשב מראש. הטקסט כבר
 *    בתיבה, ומוחזר הערך שהיה לפניו.
 *
 * הקלדה של תו אחד מעל התקרה נעצרת בשקט. ההודעה היא לטקסט שלם שנדחה: הדבקה, או מילה שהמקלדת הכניסה בבת אחת.
 */
(function () {
  'use strict';

  /** סוגי קלט שאפשר לחשב מהם את התוצאה: הטקסט מחליף את מה שמסומן. */
  const PREDICTABLE = new Set(['insertText', 'insertLineBreak', 'insertFromPaste']);

  /** כמו ``len()`` בפייתון — קוד-פוינטים. */
  function codePointLength(text) {
    return [...text].length;
  }

  function formatNumber(value) {
    return value.toLocaleString('en-US');
  }

  /** הטקסט שהאירוע עומד להכניס, או ``null`` כשהדפדפן לא מסר אותו. ה-textarea הופך CRLF ל-LF, ולכן גם כאן. */
  function insertedText(event) {
    if (event.inputType === 'insertLineBreak') return '\n';
    let text = event.data;
    if (text === null && event.dataTransfer) text = event.dataTransfer.getData('text/plain');
    return typeof text === 'string' ? text.replace(/\r\n?/g, '\n') : null;
  }

  function setup(field) {
    const box = field.closest('[data-description-field]');
    const counter = box && box.querySelector('[data-description-count]');
    const refusal = box && box.querySelector('[data-description-refusal]');
    const max = field.maxLength;
    if (!counter || !refusal || !(max > 0)) return;

    /** מה שהיה בתיבה לפני השינוי שרץ עכשיו. */
    let before = null;
    /** אורך הטקסט שההרכבה הנוכחית כבר מחזיקה. כל עדכון שלה מוסר את כולו מחדש, ולכן רק ההפרש הוא חדש. */
    let composed = 0;

    // תיאור ישן יכול להיות ארוך מהתקרה. אפשר לקצר אותו ולהחליף בו טקסט, ואי אפשר להאריך אותו.
    const fits = (next, current) => {
      const length = codePointLength(next);
      return length <= max || length <= codePointLength(current);
    };

    const render = () => {
      const length = codePointLength(field.value);
      counter.textContent = formatNumber(length);
      box.classList.toggle('is-over', length > max);
    };

    const refuse = (length) => {
      refusal.textContent = `הטקסט לא נכנס: התיאור היה מגיע ל-${formatNumber(length)} תווים, והמקסימום הוא ${formatNumber(max)}.`;
      refusal.hidden = false;
    };

    field.addEventListener('compositionstart', () => { composed = 0; });

    field.addEventListener('beforeinput', (event) => {
      before = { value: field.value, caret: field.selectionEnd };
      if (!PREDICTABLE.has(event.inputType) || !event.cancelable || event.isComposing) return;
      const text = insertedText(event);
      if (text === null) return;
      const next = field.value.slice(0, field.selectionStart) + text + field.value.slice(field.selectionEnd);
      if (fits(next, field.value)) return;
      event.preventDefault();
      if (event.inputType === 'insertFromPaste' || codePointLength(text) > 1) refuse(codePointLength(next));
    });

    field.addEventListener('input', (event) => {
      const previous = before;
      before = null;
      // ``inputType`` חסר באירוע שקוד שולח אחרי שהוא ממלא את התיבה (טיוטה ששוחזרה, חלון שנפתח), ו"בטל" הוא
      // ``historyUndo``: שניהם אינם טקסט חדש, ומתקבלים בכל אורך.
      const inserted = typeof event.inputType === 'string' && event.inputType.startsWith('insert');
      const text = codePointLength(event.data || '');
      const added = event.inputType === 'insertCompositionText' ? text - composed : text;
      if (event.inputType === 'insertCompositionText') composed = text;
      if (previous && inserted && !fits(field.value, previous.value)) {
        const length = codePointLength(field.value);
        field.value = previous.value;
        // סמן ולא בחירה: בזמן הרכבה ``selectionStart``/``selectionEnd`` הם טווח המילה שמורכבת, וסימון שלה היה גורם
        // לתו הבא למחוק אותה.
        field.setSelectionRange(previous.caret, previous.caret);
        if (added > 1) refuse(length);
      } else {
        refusal.hidden = true;
      }
      render();
    });

    field.removeAttribute('maxlength');
    render();
  }

  /**
   * "הקובץ נשמר, אבל התיאור לא התעדכן" — ``_description_kept_notice.html`` בעמוד שעמוד העריכה הפנה אליו. האורך שנשלח
   * מגיע בכתובת, והפרמטר יורד ממנה מיד, כדי שרענון או קישור שהועתק לא יציגו את ההודעה שוב.
   */
  function showKeptNotice() {
    const notice = document.querySelector('[data-description-kept][hidden]');
    if (!notice) return;
    const url = new URL(window.location.href);
    const sent = url.searchParams.get(notice.dataset.descriptionKept);
    if (sent === null) return;
    url.searchParams.delete(notice.dataset.descriptionKept);
    window.history.replaceState(window.history.state, '', url);
    if (!/^\d{1,9}$/.test(sent)) return;
    notice.querySelector('[data-description-kept-chars]').textContent = formatNumber(Number(sent));
    notice.hidden = false;
  }

  function init() {
    document.querySelectorAll('textarea[data-description-input]').forEach(setup);
    showKeptNotice();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
