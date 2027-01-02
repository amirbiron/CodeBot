/**
 * עזרים לעמודים שיש בהם עורך קוד וטיוטה מקומית — מקור אחד במקום עותק בכל עמוד.
 *
 * הצרכנים: ``edit-draft.js`` (עמוד העריכה ועמוד הצפייה), ``upload-page.js`` (עמוד ההעלאה),
 * ``file-form-manager.js`` ו-``editor-offline-notice.js`` (העריכה וההעלאה), ו-``markdown-editor.js``,
 * ``markdown-editor-export.js`` ו-``editor-tidy.js`` (העורך הציבורי, ``/markdown-editor``). עד העורך הציבורי לכל אחד מהם היה עותק משלו: ``edit-draft.js``
 * ו-``upload-page.js`` החזיקו את אותו בלוק בדיוק, ו-``file-form-manager.js`` את ``sleep`` ואת
 * ``waitFor``.
 *
 * נטען בתגית ``<script defer>`` לפני כל צרכן, באותו עמוד: סקריפטים עם ``defer`` רצים לפי סדר
 * התגיות, והצרכנים קוראים את ``window.EditorPageUtils`` כבר בזמן הטעינה שלהם.
 * ``tests/editor-page-utils.test.js`` בודק את הפונקציות, ואת הסדר בכל תבנית שטוענת צרכן.
 */
(function () {
  'use strict';

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  /**
   * מחכה עד ש-``fn()`` מחזיר ערך אמיתי, ומחזיר אותו; ``null`` אם עבר ``timeoutMs``.
   *
   * "עוד לא" הוא ערך ריק, לא חריגה. חריגה מ-``fn`` היא באג, והיא עולה הלאה: עד המעבר לכאן היא נבלעה,
   * וכך באג ב-``fn`` נראה בדיוק כמו "לא נטען בזמן" — העורך פשוט לא עלה, בלי שום שגיאה
   * (``RECURRING-PATTERNS.md`` R10 ב-amir-bug-patterns). הצרכנים מעבירים קריאה של שדה ב-``window``.
   */
  async function waitFor(fn, { timeoutMs = 2500, intervalMs = 100 } = {}) {
    const started = Date.now();
    // eslint-disable-next-line no-constant-condition
    while (true) {
      const value = fn();
      if (value) return value;
      if (Date.now() - started > timeoutMs) return null;
      // eslint-disable-next-line no-await-in-loop
      await sleep(intervalMs);
    }
  }

  function debounce(fn, wait) {
    let timeout;
    return (...args) => {
      clearTimeout(timeout);
      timeout = setTimeout(() => fn(...args), wait);
    };
  }

  /** שעה:דקה לתצוגה, לפי השעון של הדפדפן ("נשמר לאחרונה ב-..."). */
  function formatTime(value) {
    try {
      return new Intl.DateTimeFormat('he-IL', { hour: '2-digit', minute: '2-digit' }).format(new Date(value));
    } catch (_) {
      const date = new Date(value);
      const h = String(date.getHours()).padStart(2, '0');
      const m = String(date.getMinutes()).padStart(2, '0');
      return `${h}:${m}`;
    }
  }

  /**
   * התוכן שבעורך: מ-CodeMirror אם הוא עלה, אחרת מה-textarea. כשהעורך עובר לעורך הפשוט, ``EditorManager``
   * מעתיק את התוכן ל-textarea ומאפס את ``cmInstance``, ולכן התנאי כאן מספיק ואין ``catch``: חריגה בקריאה
   * היא באג, ולא סיבה לקרוא תוכן אחר בשקט.
   */
  function getEditorContent(fallbackTextarea) {
    if (window.editorManager && window.editorManager.cmInstance && window.editorManager.cmInstance.state) {
      return window.editorManager.cmInstance.state.doc.toString();
    }
    const target = (window.editorManager && window.editorManager.textarea) || fallbackTextarea;
    return (target && target.value) || '';
  }

  /**
   * מחליף את כל התוכן שבעורך, ומודיע עליו ב-``input`` כדי שהתצוגה החיה והטיוטה יתעדכנו.
   *
   * בלי ``catch`` סביב CodeMirror: עד המעבר לכאן כשל שם נבלע, וה-textarea התעדכן לבד — כלומר העורך
   * הציג טקסט אחד, ו-``getEditorContent`` (שקורא מ-CodeMirror) החזיר אותו טקסט ישן לטיוטה. עכשיו החריגה
   * עולה לפני שמשהו השתנה.
   *
   * **צעד אחד ונפרד ב"בטל".** ההיסטוריה של CodeMirror מצרפת שני שינויים צמודים שהגיעו בתוך 500ms לצעד אחד, חוץ מפעולה עם
   * ``userEvent`` שאינו הקלדה או מחיקה (``joinableUserEvent`` ב-``@codemirror/commands``). בלי התווית, "שחזר" מיד אחרי "תעשה
   * סדר" היה נבלע בצעד של ההחלפה, ו"בטל" לא היה מחזיר את הגרסה המסודרת.
   */
  function setEditorContent(nextValue, fallbackTextarea) {
    const value = typeof nextValue === 'string' ? nextValue : '';
    if (window.editorManager && window.editorManager.cmInstance && window.editorManager.cmInstance.state) {
      const view = window.editorManager.cmInstance;
      view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: value }, userEvent: 'input.replace' });
    }
    const target = (window.editorManager && window.editorManager.textarea) || fallbackTextarea;
    if (target) {
      target.value = value;
      target.dispatchEvent(new Event('input', { bubbles: true }));
    }
  }

  /**
   * **השדות של טופס העריכה או ההעלאה** — לקריאה ב-``collectFormState``. אותם בוררים בשני העמודים: עמוד העריכה מזהה את
   * שם הקובץ ואת הקוד לפי ``id``, ועמוד ההעלאה לפי ``name``, ולכן כל שדה נמצא באחת משתי הדרכים. שדה שאין בעמוד — ``null``.
   */
  function formFields() {
    return {
      fileName: document.getElementById('fileNameInput') || document.querySelector('input[name="file_name"]'),
      description: document.querySelector('textarea[name="description"]'),
      tags: document.querySelector('input[name="tags"]'),
      language: document.getElementById('languageSelect'),
      code: document.getElementById('codeTextarea') || document.querySelector('textarea[name="code"]'),
      sourceUrl: document.getElementById('sourceUrlInput'),
    };
  }

  /**
   * **מה שבטופס עכשיו** — השדות שהטיוטה המקומית שומרת (``edit-draft.js``, ``upload-page.js``), וגם מה שההודעה "אין חיבור
   * לשרת" שואלת עליו (``editor-offline-notice.js``): האם יש בטופס שינוי שלא נשמר. מקור אחד, כי עד דצמבר 2026 שני עמודי
   * הטיוטה החזיקו עותק זהה משלהם, והצרכן השלישי היה עותק שלישי (R6). הקוד נקרא דרך ``getEditorContent``.
   */
  function collectFormState(fields) {
    return {
      fileName: (fields.fileName && fields.fileName.value) || '',
      description: (fields.description && fields.description.value) || '',
      tags: (fields.tags && fields.tags.value) || '',
      language: (fields.language && fields.language.value) || '',
      code: getEditorContent(fields.code),
      sourceUrl: (fields.sourceUrl && fields.sourceUrl.value) || '',
    };
  }

  /**
   * **הטופס כמו שהשרת רינדר אותו** — אותה צורה של ``collectFormState``, מהערכים שבתבנית: ``defaultValue`` של כל שדה, והאפשרות
   * שמסומנת בתבנית (או הראשונה, כשאף אחת אינה מסומנת — כך דפדפן בוחר ב-``select`` רגיל). הקלדה אינה משנה אותם, ולכן הם
   * הבסיס של "כמו בשרת" גם כשהמשתמש מתחיל להקליד לפני שהעמוד סיים לעלות. הקוד — ה-``defaultValue`` של ה-textarea, שממנו
   * CodeMirror נבנה.
   */
  function loadedFormState(fields) {
    const select = fields.language;
    let language = '';
    if (select && select.options && select.options.length) {
      const chosen = Array.from(select.options).find((o) => o.defaultSelected) || select.options[0];
      language = chosen.value || '';
    }
    const loaded = (el) => (el && el.defaultValue) || '';
    return {
      fileName: loaded(fields.fileName),
      description: loaded(fields.description),
      tags: loaded(fields.tags),
      language,
      code: loaded(fields.code),
      sourceUrl: loaded(fields.sourceUrl),
    };
  }

  /** האם יש בטופס תוכן כלשהו — השפה לא נחשבת: יש לה תמיד ערך. בעמוד ההעלאה כל תוכן הוא שינוי שעוד לא בשרת. */
  function hasFormContent(state) {
    return ['fileName', 'description', 'tags', 'code', 'sourceUrl'].some((key) => (state[key] || '').trim().length > 0);
  }

  /**
   * האם אפשר לכתוב ל-localStorage.
   *
   * ה-``catch`` רחב בכוונה: המצב "אין אחסון" מוצהר לכל כשל של האחסון עצמו — חסימה, מכסה מלאה, או
   * דפדפן שלא מספק אותו — והחריגה משתנה בין הסיבות. בתוך ה-``try`` אין דבר מלבד הפעולות על האחסון,
   * ולכן באג אחר לא יכול לקבל כאן את התווית "אין אחסון".
   */
  function storageAvailable() {
    try {
      const testKey = '__editorPageUtilsTest__';
      localStorage.setItem(testKey, 'ok');
      localStorage.removeItem(testKey);
      return true;
    } catch (_) {
      return false;
    }
  }

  // אחרי כמה זמן משתחררת הכתובת של קובץ שהורד (``downloadBlob``) — כמו ב-FileSaver.js.
  const DOWNLOAD_REVOKE_DELAY_MS = 40000;

  /**
   * מוריד ``blob`` כקובץ בשם ``fileName``, בלי שרת: כתובת Blob וקישור ``download`` שנלחץ. משמש את "הורד ‎.md"
   * ואת הייצוא ל-HTML בעורך הציבורי.
   *
   * הכתובת משתחררת אחרי ``DOWNLOAD_REVOKE_DELAY_MS`` ולא מיד אחרי ``click()``: כך ההורדה לא תלויה ברגע המדויק
   * שבו הדפדפן קורא את הכתובת. עד אז נשאר בזיכרון Blob בגודל הקובץ.
   */
  function downloadBlob(blob, fileName) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = fileName;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), DOWNLOAD_REVOKE_DELAY_MS);
  }

  if (typeof window !== 'undefined') {
    window.EditorPageUtils = Object.freeze({
      sleep,
      waitFor,
      debounce,
      formatTime,
      getEditorContent,
      setEditorContent,
      formFields,
      collectFormState,
      loadedFormState,
      hasFormContent,
      storageAvailable,
      downloadBlob,
    });
  }
})();
