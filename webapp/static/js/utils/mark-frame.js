/**
 * מסגרת של סימון מעל שורות — המדידה והגלילה אליה, במקום אחד.
 *
 * שני צרכנים: סימון קטע בתצוגת הפתק בתוך Claude (``placeFrame`` ו-``revealMark`` ב-``mcp_server/apps/note_view.js``),
 * והמקומות ש"שאל את המסמך" מחזיר בתצוגת ה-Markdown (``webapp/static/js/md-ask.js``). בשניהם המסגרת היא **אלמנט אחד
 * שממוקם מעל השורות**, ולא מסגרת לכל בלוק: השורות של מקום אחד יכולות לשבת בתוך רשימה, טבלה או בלוק מתקפל, ומסגרות
 * נפרדות לא היו נסגרות לצורה אחת. שני הצרכנים מוצאים את השורות כל אחד בדרכו (היסט במקור בפתק, ``data-source-line``
 * במסמך); מה שזהה — כאן.
 *
 * **רק אנכי, ורק מדידה** (:func:`span`): הקצה העליון והגובה של מה שמצויר, יחסית לבסיס. הרוחב והמרווח בין המסגרת
 * לשורות נקבעים ב-CSS של כל צרכן, בתכונות לוגיות — הנוסחה שם ולא כאן (``amir-bug-patterns`` H7, "שתי נוסחאות לאותו
 * מימד"). הצרכן מודד שוב בכל שינוי גודל: בלוק שנפתח או נסגר, רוחב אחר, גופן או תמונה שנטענו.
 *
 * הקובץ נכנס לדף של הפתק ב-``build_note_view`` (``SCRIPT_PARTS`` ב-``mcp_server/note_view.py``), ובתצוגת המסמך
 * מ-``md_preview.html``. אין בו ``innerHTML``, ואין בו תלויות.
 */
(function (root) {
  'use strict';

  /**
   * הקצה העליון והגובה של האיחוד של ``rows``, יחסית ל-``base``: ``{top, height}`` בפיקסלים, או ``null`` כשאף שורה אינה
   * מצוירת — אז הצרכן מסתיר את המסגרת, והיא חוזרת כשהשורות מצוירות שוב.
   *
   * ``boxOf(row)`` מחזיר את המלבן של שורה (``{top, bottom}``, למשל ``getBoundingClientRect()``), או ``null`` כשהשורה
   * אינה מצוירת — בבלוק מתקפל סגור, או מתחת ל-``display: none``: המלבן שלה אינו מתאר שום דבר על המסך
   * (``TextHighlight.isRendered``). הצרכן קובע מה המלבן של שורה, כי זה לא תמיד האלמנט כולו: בתצוגת המסמך, פריט ברשימה
   * שיש בו תת-רשימה נמדד רק עד תחילת תת-הרשימה.
   */
  function span(rows, base, boxOf) {
    var top = Infinity;
    var bottom = -Infinity;
    for (var i = 0; i < rows.length; i += 1) {
      var box = boxOf(rows[i]);
      if (!box) continue;
      if (box.top < top) top = box.top;
      if (box.bottom > bottom) bottom = box.bottom;
    }
    if (!(bottom > top)) return null;
    var origin = base.getBoundingClientRect();
    return { top: top - origin.top, height: bottom - top };
  }

  /** האם ``el`` נגלל אנכית עכשיו — ``overflow-y`` של ``auto`` או ``scroll``, ותוכן גבוה ממנו. */
  function scrollsVertically(el) {
    var win = el.ownerDocument.defaultView;
    var overflowY = win.getComputedStyle(el).overflowY;
    return (overflowY === 'auto' || overflowY === 'scroll') && el.scrollHeight > el.clientHeight;
  }

  /**
   * האב הקרוב של ``node`` (אלמנט או צומת טקסט) שנגלל אנכית, או ``null`` — אז נגלל החלון. **``body`` נכלל:** בוובאפ
   * ``body`` הוא שנגלל (``overflow-y: auto`` בגובה החלון), ולא החלון — נמדד בתצוגת ה-Markdown: ``scrollBy`` של החלון
   * לא הזיז כלום, ו-``body`` היה בגובה 800 עם תוכן של 1968.
   */
  function scrollerOf(node) {
    var doc = node && node.ownerDocument;
    for (var el = node && node.parentElement; el && doc && el !== doc.documentElement; el = el.parentElement) {
      if (scrollsVertically(el)) return el;
    }
    return null;
  }

  /**
   * **ראש הסימון עולה לראש השטח הגלוי**, כשהסימון אינו גלוי כולו — כך תחילת המקום גלויה גם כשהוא ארוך מהמסך. כשהוא
   * גלוי כולו, שום דבר לא זז. גלילה אנכית בלבד.
   *
   * ``target`` — אלמנט, או ``Range`` (גם לו יש ``getBoundingClientRect``). ``scroller`` — המכל שנגלל; ``null`` — האב
   * הקרוב של ``target`` שנגלל אנכית (בתצוגת המסמך במסך מלא זה הכרטיס), ואם אין כזה — החלון. ``inset`` — כמה פיקסלים
   * בראש השטח מוסתרים, למשל בסרגל צמוד, והסימון נוחת מתחתם. ``behavior`` — ל-``scrollBy`` של החלון (``'smooth'`` או
   * ``'auto'``); במכל, הגלילה רכה או קופצת לפי ``scroll-behavior`` שלו, כמו שהייתה בפתק.
   */
  function revealTop(target, scroller, inset, behavior) {
    var box = target.getBoundingClientRect();
    var pad = inset > 0 ? inset : 0;
    var holder = scroller;
    if (holder === null || holder === undefined) {
      holder = scrollerOf(typeof target.startContainer !== 'undefined' ? target.startContainer : target);
    }
    if (holder) {
      var area = holder.getBoundingClientRect();
      var top = area.top + holder.clientTop + pad;
      if (box.top < top || box.bottom > top + holder.clientHeight - pad) holder.scrollTop += box.top - top;
      return;
    }
    var win = (target.ownerDocument || target.startContainer.ownerDocument).defaultView;
    if (box.top < pad || box.bottom > win.innerHeight) {
      win.scrollBy({ top: box.top - pad, left: 0, behavior: behavior || 'auto' });
    }
  }

  var api = Object.freeze({ span: span, revealTop: revealTop, scrollerOf: scrollerOf });

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api; // לבדיקות מ-Node
  }
  if (root) {
    root.MarkFrame = api;
  }
})(typeof window !== 'undefined' ? window : null);
