/**
 * utils/markdown-file.js — "האם זה Markdown", לפי שם השפה (``isLanguage``) ולפי שם הקובץ (``isFileName``).
 *
 * **מקור אחד.** עד 27.12.2026 כל אחד משלושת הצרכנים בעמודי העריכה וההעלאה כתב את הבדיקה בעצמו: הטופס
 * (``file-form-manager.js``), התצוגה החיה (``live-preview.js``) וסרגל ה-MD (``markdown-toolbar.js``). העורך
 * (``editor-manager.js``), שהכיוון שלו נגזר מהשפה, היה הרביעי. דפדפן הריפו שואל דרך ``MarkdownLiveRenderer`` שב-
 * ``live-preview.js``.
 *
 * **שתי שאלות נפרדות, בכוונה.** הטופס, התצוגה והסרגל שואלים את שתיהן: קובץ הוא Markdown לפי השפה *או* לפי השם. העורך
 * שואל רק על השפה, כי המנתח של Markdown, שממנו הוא יודע מה בלוק קוד, פעיל לפי השפה.
 *
 * נטען ב-``base.html`` בלי ``defer``, לפני ``block extra_js`` שבו יושבים הצרכנים. ``tests/markdown-file.test.js`` בודק את
 * שתי הפונקציות, את החיווט, ושאף אחד מהצרכנים לא כותב את הבדיקה שוב.
 */
(function () {
  'use strict';

  /** ``markdown`` או ``md`` — שני השמות של השפה בריפו. */
  function isLanguage(value) {
    var name = String(value == null ? '' : value).trim().toLowerCase();
    return name === 'markdown' || name === 'md';
  }

  /** שם או נתיב שנגמר ב-``.md`` או ב-``.markdown``. */
  function isFileName(name) {
    return /\.(md|markdown)$/i.test(String(name == null ? '' : name).trim());
  }

  if (typeof window !== 'undefined') {
    window.MarkdownFile = Object.freeze({ isLanguage: isLanguage, isFileName: isFileName });
  }
})();
