/**
 * הסימנים של "הסוכן" בממשק — האייקונים של הכפתורים, ו"חושב" עם שלוש נקודות — במקום אחד.
 *
 * הצרכנים, כולם כפתור ששולח בלחיצה בקשה למודל שפה: "בקשו מהסוכן לחלץ" בחיפוש בתיעוד (``global_search.js``), "שאל את
 * המסמך" בתצוגת ה-Markdown (``md-ask.js``), "סכם את המסמך" באותה תצוגה (``md-summary.js``), ו"תעשה סדר" בעורך הציבורי
 * (``editor-tidy.js``). עד שנוסף הצרכן
 * השני האייקון והתוכן של "מחלץ" ישבו בתוך ``global_search.js``, ועותק שני שלהם היה מתרחק מהראשון עם הזמן (R6).
 *
 * **התנועה של "חושב"** — שימר שעובר על הטקסט ושלוש נקודות שקופצות, ``thinking-text`` מ-finesse בלי React — היא
 * ב-``global_search.css`` (``agent-thinking`` ומה שבתוכו), שנטען בכל עמוד מ-``base.html``. היא
 * רצה כשלאב של התוכן יש ``is-thinking``, ומי שביקש פחות תנועה מקבל טקסט עומד ונקודות עומדות.
 *
 * נטען מ-``base.html`` בלי ``defer``, לפני ``global_search.js``: אין לו תלויות, והצרכנים קוראים אותו בזמן ריצה.
 */
(function (root) {
  'use strict';

  /**
   * נצנוצים: שלושה כוכבים של ארבע קרניים, כל אחד מארבע קשתות סביב המרכז שלו. מצויר כאן ולא נלקח מספרייה: ב-Font
   * Awesome 6.4.0 החינמי שהאתר טוען (``base.html``) יש נצנוצים רק עם שרביט, יד או ספריי, ו-``fa-sparkles`` הוא בחבילה
   * בתשלום. ה-``viewBox`` חתוך לציור, כדי שבגודל ``1em`` האייקון ימלא את מקומו כמו אייקון של Font Awesome.
   * ``currentColor``: הצבע של הטקסט בכפתור, בכל ערכה. קבוע של הקוד, ולכן מותר להכניס אותו ב-``innerHTML``.
   */
  var SPARKLES_ICON =
    '<svg viewBox="1.5 2 20.5 20.5" width="1em" height="1em" fill="currentColor" aria-hidden="true" focusable="false">' +
      '<path d="M9.5 6Q11.3 11.7 17 13.5Q11.3 15.3 9.5 21Q7.7 15.3 2 13.5Q7.7 11.7 9.5 6Z"/>' +
      '<path d="M18 2.5Q18.84 5.16 21.5 6Q18.84 6.84 18 9.5Q17.16 6.84 14.5 6Q17.16 5.16 18 2.5Z"/>' +
      '<path d="M18.5 15.5Q19.1 17.4 21 18Q19.1 18.6 18.5 20.5Q17.9 18.6 16 18Q17.9 17.4 18.5 15.5Z"/>' +
    '</svg>';

  /**
   * שורות מתקצרות — שלוש שורות טקסט, כל אחת קצרה מהקודמת: האייקון של "סכם את המסמך" (החלטת המשתמש מ-10.12.2026). לא
   * הנצנוצים: שני כפתורים צמודים בתיבת החיפוש עם אותו אייקון לא היו מובנים. מלבנים מלאים עם פינות מעוגלות, ולא קווים,
   * כדי שהמשקל יהיה כמו של הנצנוצים שלידו. השורות מיושרות לימין, כמו שורות של טקסט בעמוד העברי. ``currentColor`` וקבוע
   * של הקוד, כמו ``SPARKLES_ICON``.
   */
  var SUMMARY_ICON =
    '<svg viewBox="2 3 20 18" width="1em" height="1em" fill="currentColor" aria-hidden="true" focusable="false">' +
      '<rect x="3" y="5" width="18" height="2.8" rx="1.4"/>' +
      '<rect x="8" y="10.6" width="13" height="2.8" rx="1.4"/>' +
      '<rect x="13" y="16.2" width="8" height="2.8" rx="1.4"/>' +
    '</svg>';

  /**
   * המחלקה שמדליקה את התנועה של "חושב", על האב של התוכן. כל הצרכנים מדליקים אותה דרך הקבוע הזה, ולא בשם כתוב; העותק
   * היחיד הנוסף של השם הוא בבוררים של ``global_search.css``, ש-CSS לא יכול לקרוא מכאן.
   */
  var THINKING_CLASS = 'is-thinking';

  function escapeText(text) {
    return String(text == null ? '' : text)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  /**
   * התוכן של "חושב": ``label`` ושלוש נקודות. הנקודות ``aria-hidden`` — קורא המסך שומע רק את המילה. ``label`` עובר
   * בריחה, גם כשהוא קבוע של הקוד ("מחלץ", "מחפש").
   *
   * **שניהם בתוך אלמנט אחד, והרווח ביניהם שלו** (``.agent-thinking`` ב-``global_search.css``), ולא של מי שמארח אותם:
   * בכפתור של "חלץ" ההורה הוא flex עם רווח, ובשאר הוא לא, והנקודות נדבקו למילה.
   */
  function thinkingHtml(label) {
    return '<span class="agent-thinking">' +
      '<span class="agent-thinking-label">' + escapeText(label) + '</span>' +
      '<span class="agent-thinking-dots" aria-hidden="true"><span></span><span></span><span></span></span>' +
      '</span>';
  }

  var api = Object.freeze({
    SPARKLES_ICON: SPARKLES_ICON,
    SUMMARY_ICON: SUMMARY_ICON,
    THINKING_CLASS: THINKING_CLASS,
    thinkingHtml: thinkingHtml,
  });

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api; // לבדיקות מ-Node
  }
  if (root) {
    root.AgentUi = api;
  }
})(typeof window !== 'undefined' ? window : null);
