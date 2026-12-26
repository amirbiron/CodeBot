/**
 * הדגשת תחביר לבלוקי קוד — רק בשפה שכתובה בבלוק, ובלי לנחש שפה.
 * משותף ל-live-preview, repo-browser, snippets, md_preview ו-admin_snippet_view.
 *
 * **למה לא מנחשים.** ``hljs.highlightAuto`` בוחר תמיד את השפה הכי קרובה, גם כשהטקסט אינו קוד: הסבר בעברית עם קישור
 * סומן כ-``cpp``, וה-``//`` של הכתובת נצבע עם כל מה שאחריו כהערה; רשימה עם מקפים סומנה כ-``diff`` ונצבעה באדום. עד
 * 26.12.2026 היה כאן patch שחסם ניחוש אחד, ``diff``. מאז אין ניחוש בכלל, בכל המשטחים (החלטת המשתמש), והמחיר ידוע: קוד
 * אמיתי בלי תג שפה מוצג בלי צבעים.
 *
 * **גם highlight.js עצמו לא מנחש בשבילנו.** ``hljs.highlightElement`` קורא ל-``highlightAuto`` כשהוא לא מוצא שם שפה במחלקה,
 * וזה קורה גם בבלוק שיש לו תג: ב-``.env``, ב-``{python}`` ובתג בעברית השם מתחיל בתו שהביטוי שלו לא מכיר. לכן ההכרעה אם יש
 * שפה היא כאן (``hasKnownLanguage``), ורק בלוק עם שפה מוכרת מגיע אליו.
 */
(function () {
  'use strict';

  /**
   * הערות ומחרוזות עבריות בבלוק שנצבע מקבלות כיוון משלהן
   * (``RtlCode.isolateHebrewTokens`` ב-``utils/rtl-code.js``).
   *
   * **כאן ולא אצל כל צרכן:** כל המסלולים שמדגישים בלוק עוברים דרך
   * ``highlightBlock``, וההדגשה בונה את תוכן הבלוק מחדש. העטיפה חייבת לרוץ
   * אחריה, ומקום אחד שרץ אחריה מכסה את כולם.
   *
   * **היעדר ``window.RtlCode`` הוא היעדר יכולת סטטי, לא נפילה למסלול גרוע**
   * — אותה הכרעה כמו ב-``sticky-notes.js``: ``tests/sticky-notes-target.test.js``
   * בודק שכל תבנית שטוענת את ``safe-highlight.js`` טוענת גם את ``rtl-code.js``.
   *
   * **``try`` משלו, ורחב בכוונה:** אין כאן תקלה צפויה — חריגה היא באג, והיא
   * נרשמת במלואה ובשם שלה. בלעדיו היא הייתה עולה לצרכן ונרשמת בתווית שלו
   * ("hljs highlight failed" בתצוגה החיה, שגם מוותרת אז על כפתור ההעתקה של
   * הבלוק). איתו הבלוק נשאר צבוע, בלי העטיפה — כמו לפניה.
   */
  function isolateHebrew(block) {
    if (!window.RtlCode) return;
    try {
      window.RtlCode.isolateHebrewTokens(block);
    } catch (err) {
      console.warn('isolateHebrewTokens failed', err);
    }
  }

  /**
   * שם השפה מתוך המחלקה של הבלוק, באותו ביטוי שבו highlight.js קורא אותו — ``languageDetectRe`` ב-``lib/core.js``, זהה
   * ב-11.11.1 (הבאנדל) וב-11.9.0 (עמודי הסניפטים). ביטוי אחר היה מחליט "יש שפה" על שם אחד ומעביר ל-highlight.js שם אחר.
   */
  var LANGUAGE_CLASS_RE = /\blang(?:uage)?-([\w-]+)\b/i;

  /** האם כתובה בבלוק שפה ש-highlight.js מכיר. */
  function hasKnownLanguage(block) {
    var match = LANGUAGE_CLASS_RE.exec(block.className || '');
    return !!match && !!window.hljs.getLanguage(match[1]);
  }

  /**
   * מדגיש בלוק קוד בודד לפי השפה שכתובה בו. בלוק בלי שפה, או עם שם שהספרייה לא מכירה, נשאר כמו שהוא: בלי צבעים ובלי
   * מחלקת שפה שלא נכתבה. הוא כן מקבל את ``hljs``, כמו בלוק צבוע, כי המחלקה נותנת לבלוק את הריפוד ואת הגלילה
   * (``#md-content .hljs`` ב-``md-content-layout.css``).
   *
   * @param {HTMLElement} block  אלמנט <code> בתוך <pre>
   */
  function highlightBlock(block) {
    if (!block || !window.hljs) return;
    if (block.dataset && block.dataset.highlighted === 'yes') return;

    if (hasKnownLanguage(block)) {
      window.hljs.highlightElement(block);
    } else {
      block.classList.add('hljs');
      block.dataset.highlighted = 'yes';
    }
    isolateHebrew(block);
  }

  /**
   * מדגיש את כל בלוקי pre>code בתוך root.
   *
   * @param {HTMLElement} root  אלמנט שורש לחיפוש בלוקי קוד
   */
  function highlightAllBlocks(root) {
    if (!root || !window.hljs) return;
    root.querySelectorAll('pre code').forEach(function (block) {
      try {
        highlightBlock(block);
      } catch (err) {
        console.warn('safe-highlight failed', err);
      }
    });
  }

  /**
   * פונקציית highlight callback ל-markdown-it.
   *
   * @param {string} str   תוכן בלוק הקוד
   * @param {string} lang  שפה שצוינה (או ריק)
   * @returns {string}     HTML מודגש, או ``''`` כשאין שפה מוכרת — ואז markdown-it כותב את הטקסט עצמו, מבורח
   */
  function markdownItHighlight(str, lang) {
    if (!window.hljs || !lang || !window.hljs.getLanguage(lang)) return '';
    try {
      return window.hljs.highlight(str, { language: lang }).value;
    } catch (err) {
      console.warn('markdownItHighlight failed', err);
      return '';
    }
  }

  if (typeof window !== 'undefined') {
    window.SafeHighlight = {
      highlightBlock: highlightBlock,
      highlightAllBlocks: highlightAllBlocks,
      markdownItHighlight: markdownItHighlight
    };
  }
})();
