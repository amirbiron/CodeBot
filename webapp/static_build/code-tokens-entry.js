// highlight.js לזיהוי בלבד, בלי צבעים: איפה בקוד יש הערה ואיפה מחרוזת. המנוע של הפתק (``sticky-md-render.js``) שואל אותו
// כדי לתת כיוון משלהן להערות ולמחרוזות בעברית, כמו בתצוגת המסמך. הבלוק בפתק נשאר בלי צבעים.
//
// - **אותה ספרייה ואותן שפות כמו במסמך:** ``highlight.js/lib/common``, כמו ב-``md-preview-entry.js``.
// - **לא ``window.hljs``.** ``markdown-deps.js`` מחליט לפי השם הזה אם צריך לטעון את הבאנדל של תצוגת המסמך, ובדפדפן הריפו
//   הוא כבר תפוס על ידי הגרסה שמגיעה מה-CDN. לכן שם משלו, ופונקציה אחת ולא הספרייה כולה.
// - **הוא נכנס גם לדף של הפתק בתוך Claude**, כטקסט בתוך תגית הסקריפט של הדף (``SCRIPT_PARTS`` ב-``mcp_server/note_view.py``).
import hljs from 'highlight.js/lib/common';

// **שם השפה נקרא כמו שתצוגת המסמך קוראת אותו.** markdown-it כותב את השם במחלקה ``language-…``, ו-``SafeHighlight`` ו-
// highlight.js מחלצים אותו משם בביטוי הזה. לכן ``python,`` הוא ``python`` ו-``js{1,3}`` הוא ``js``, בשני המקומות. זה עותק של
// ``LANGUAGE_CLASS_RE`` ב-``utils/safe-highlight.js``, שלא נטען בכל עמוד עם פתקים; ``tests/rtl-code-tokens.test.js`` משווה
// בין התשובות של שניהם.
const LANGUAGE_CLASS_RE = /\blang(?:uage)?-([\w-]+)\b/i;

/**
 * הקוד כמו ש-highlight.js מסמן אותו — מחרוזת HTML עם ``span`` לכל טוקן — או ``null`` כשאין שם שפה או שהספרייה לא מכירה
 * אותו. ``name`` הוא השם כמו שנכתב אחרי הגדר.
 *
 * ``ignoreIllegals`` לא מועבר, וברירת המחדל שלו היא ``true`` (``highlight`` ב-``lib/core.js``, 11.11.1; ה-JSDoc שם אומר
 * אחרת): עם ``false``, קטע שנחתך באמצע docstring היה חוזר בלי אף טוקן.
 *
 * **תקלה בתוך הספרייה נזרקת מכאן.** במצב הרגיל שלה (``SAFE_MODE``) היא לא זורקת: היא מחזירה את הקוד בלי אף טוקן, עם
 * השגיאה ב-``errorRaised``. זה נראה בדיוק כמו קוד בלי הערות, ולכן מי שקורא לא היה יודע שהזיהוי נכשל.
 */
function scan(code, name) {
  const match = LANGUAGE_CLASS_RE.exec(`language-${name}`);
  if (!match || !hljs.getLanguage(match[1])) return null;
  const result = hljs.highlight(code, { language: match[1] });
  if (result.errorRaised) throw result.errorRaised;
  return result.value;
}

window.CodeTokens = Object.freeze({ scan });
