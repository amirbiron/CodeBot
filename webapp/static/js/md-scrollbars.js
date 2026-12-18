/**
 * md-scrollbars.js — במסמך Markdown, פס הגלילה של בלוק קוד ושל טבלה רחבה נראה רק בזמן גלילה.
 *
 * **מה המשתמש רואה.** בלוק קוד או טבלה שרחבים מהעמודה נגללים לרוחב, ופס הגלילה שלהם (העובי מ-``--scrollbar-width``
 * ב-``base.html``) היה גלוי כל הזמן. עכשיו הוא מופיע עם תחילת הגלילה ונעלם ברגע שהיא נגמרת — במגע, כשהאצבע עוזבת
 * והגלילה נעצרת. בלי אנימציה: המשתמש ביקש שייעלם מיד (דצמבר 2026).
 *
 * **איך.** מאזין אחד, בשלב ה-capture, על המכל של המסמך. ``scroll`` ו-``scrollend`` של אלמנט אינם מבעבעים, אבל עוברים
 * דרך האבות בשלב ה-capture, ולכן המאזין רואה כל אלמנט שגולל בתוך המסמך — גם בלוקים שנוצרו אחרי החיבור: התצוגה
 * החיה מחליפה את התוכן בכל רינדור, ותצוגת המסמך טוענת מסמך ארוך בחלקים. האלמנט שגולל מקבל ``data-md-scrolling``
 * מהאירוע הראשון עד ``scrollend``. לפי CSSOM View ("scrollend"), האירוע נורה כשאין עוד עדכונים ממתינים למיקום הגלילה,
 * ומחווה של מגע אינה נגמרת לפני שהאצבע עוזבת. נמדד בכרומיום 158 (דצמבר 2026): כל עוד האצבע על המסך, גם כשהיא
 * עומדת, האירוע אינו נורה, והוא מגיע ברגע שהיא עוזבת. **לא נמדד:** גלישה שנמשכת אחרי שהאצבע עזבה (תנופה) — מגע מסונתז
 * בדפדפן הנשלט לא ייצר אותה, ולפי המפרט האירוע מחכה גם לה. בדפדפן
 * שאין בו ``scrollend`` — לפי browser-compat-data: כרום לפני 114, פיירפוקס לפני 109, ספארי לפני 26.2 — התווית יורדת
 * ``FALLBACK_QUIET_MS`` אחרי אירוע ה-``scroll`` האחרון. זו נפילה-לאחור על היעדר יכולת, ולא על כשל.
 *
 * **איזה פס מוסתר — ב-CSS, ולא כאן.** הכלל ב-``md-content-layout.css`` מחליט אילו אלמנטים מסתירים את הפס כשאין
 * עליהם ``data-md-scrolling``; הקוד כאן רק מדווח מי גולל עכשיו, על כל אלמנט שגולל. הכלל חל רק תחת מכל שנושא
 * ``data-md-scrollbars="while-scrolling"``, והתווית הזו נכתבת כאן אחרי שהמאזינים נרשמו. לכן בעמוד שלא טען את
 * הקובץ, וב-HTML שיוצא מהייצוא (ששם אין מי שיחזיר את הפס), הפס נשאר גלוי כמו קודם, ולא נעלם לתמיד.
 *
 * **מי קורא:**
 *   - ``md_preview.html`` — פעם אחת, על ``#md-content``, לפני הרינדור.
 *   - ``LivePreviewController.init`` ב-``live-preview.js`` — על ה-canvas של התצוגה. ה-canvas הוא ``#md-content``
 *     רק במצב Markdown (``setMarkdownContext``), והכלל ב-CSS נשען על ה-id, ולכן בתצוגה של קוד או של HTML אין
 *     שינוי. ה-canvas עצמו גולל לאורך, ואירועים שלו מדולגים כאן.
 *   הייצוא ל-HTML (``renderForExport``) והעמוד של קישור השיתוף המעוצב אינם קוראים, בכוונה.
 *
 * ``showWhileScrolling`` אידמפוטנטי: מכל שכבר חובר אינו מקבל מאזינים נוספים.
 */
(function (root) {
  'use strict';

  // התווית על המכל — "המאזינים רשומים". הכלל ב-``md-content-layout.css`` נשען עליה.
  var CONTAINER_ATTR = 'data-md-scrollbars';
  var CONTAINER_VALUE = 'while-scrolling';
  // התווית על האלמנט שגולל עכשיו.
  var SCROLLING_ATTR = 'data-md-scrolling';
  // רק בדפדפן בלי ``scrollend``: כמה זמן בלי אירוע ``scroll`` נחשב לסוף הגלילה. קצר מזה — הפס עלול להבהב
  // בגלילה איטית; ארוך מזה — הוא כבר לא נעלם "מיד". החלטת המשתמש, דצמבר 2026.
  var FALLBACK_QUIET_MS = 200;

  function scrolledElement(event, container) {
    var el = event.target;
    // ה-canvas של התצוגה החיה גולל לאורך בעצמו, והאירוע שלו מגיע גם לכאן (שלב ה-target). הוא אינו בתוך המסמך.
    if (!el || el === container || el.nodeType !== 1) return null;
    return el;
  }

  function showWhileScrolling(container) {
    if (!container || container.getAttribute(CONTAINER_ATTR) === CONTAINER_VALUE) return;
    var hasScrollEnd = 'onscrollend' in container;
    // הטיימר של כל אלמנט — רק בנפילה-לאחור. ``WeakMap``: אלמנט שהוחלף ברינדור חדש אינו מוחזק כאן.
    var timers = hasScrollEnd ? null : new WeakMap();
    var listen = { capture: true, passive: true };

    container.addEventListener('scroll', function (event) {
      var el = scrolledElement(event, container);
      if (!el) return;
      if (!el.hasAttribute(SCROLLING_ATTR)) el.setAttribute(SCROLLING_ATTR, '');
      if (timers) {
        clearTimeout(timers.get(el));
        timers.set(el, setTimeout(function () {
          timers.delete(el);
          el.removeAttribute(SCROLLING_ATTR);
        }, FALLBACK_QUIET_MS));
      }
    }, listen);

    if (hasScrollEnd) {
      container.addEventListener('scrollend', function (event) {
        var el = scrolledElement(event, container);
        if (el) el.removeAttribute(SCROLLING_ATTR);
      }, listen);
    }

    container.setAttribute(CONTAINER_ATTR, CONTAINER_VALUE);
  }

  var api = {
    showWhileScrolling: showWhileScrolling,
    FALLBACK_QUIET_MS: FALLBACK_QUIET_MS,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;   // לבדיקות מ-Node
  }
  if (root) {
    root.MdScrollbars = api;   // שימוש בדפדפן
  }
})(typeof window !== 'undefined' ? window : null);
