/**
 * "סכם את המסמך" בתצוגת ה-Markdown (``md_preview.html``): כפתור בתיבת החיפוש פותח חלון, ובו שדה הנחיות חופשי, שלוש
 * דוגמאות ושלוש רמות פירוט. "צור סיכום" שולח את ההנחיות והרמה לשרת, והסיכום שחוזר מוצג בחלון כ-Markdown, עם העתקה,
 * "שמור כפתק" ו"אני רוצה סיכום ארוך יותר / קצר יותר".
 *
 * **מי מקבל אותו.** פרימיום ומעלה, כשההגדרות בשרת קיימות (``_file_summary_shown`` ב-``webapp/app.py``). השרת
 * (``POST /api/file/<id>/summary``, ``services/file_summary_service.py``) קורא את הקובץ בעצמו ומחזיר את הסיכום, את שם
 * הקובץ ואת הכתובת שהפתק מקשר אליה (``null`` לקובץ של ``large_files``).
 *
 * **הרמה מוכנסת לשדה.** בחירה ברמה היא חובה, ואף רמה לא מסומנת מראש. בחירה מכניסה לשדה, בשורה משלו, את המשפט שלה
 * (:data:`LEVELS`); מעבר לרמה אחרת מחליף את המשפט ולא מוסיף עוד אחד (:func:`withLevel`). "ארוך יותר / קצר יותר" מחליף
 * בטקסט שנשלח את המשפט של הרמה במשפט של הרמה הסמוכה, ושולח שוב (החלטות המשתמש מ-10.12.2026). הדוגמאות מוסיפות את
 * הטקסט שלהן לשדה, ולא מחליפות אותו (:func:`appendLine`).
 *
 * **סגירה באמצע ריצה מבטלת** (החלטת המשתמש מ-10.12.2026): הבקשה נעצרת בדפדפן, התוצאה לא תוצג, ופתיחה מחדש מתחילה
 * מטופס ריק. הקריאה למודל בשרת אינה נעצרת. **אחרי שהסיכום הגיע**, סגירה שומרת אותו: פתיחה מחדש מציגה את הטופס והסיכום.
 *
 * **"שמור כפתק"** יוצר פתק בלוח ברירת המחדל (``is_default`` מ-``GET /api/note-boards``) דרך הנתיב שממשק הלוחות יוצר בו
 * פתקים (``POST /api/sticky-notes/board/<id>``), עם הגוף בצורה שהלוחות שולחים (``StickyNotesTransport`` מ-
 * ``sticky-notes.js``). השם הוא "סיכום: <שם הקובץ>"; שם שתפוס בלוח (``duplicate_title`` — האינדקס הייחודי על שם הפתק)
 * מקבל מספר בסוף (:func:`noteTitle`), אלא אם שמירה קודמת של הסיכום הזה, שלא הגיעה ממנה תשובה ברורה, כבר יצרה אותו
 * (``createNote``). השורה הראשונה בגוף היא קישור למסמך (:func:`noteLinkLine`), ואחריה הסיכום.
 *
 * **הסיכום הוא קלט לא מהימן**: הוא מרונדר באותו מופע markdown-it של העמוד (``html: false``) לתוך ``template``, ומשם
 * עובר לחלון — בלי ¶, ועם קידומת לכל מזהה, כדי שלא יתנגשו בכותרות ובהערות השוליים של המסמך ושהקישורים הפנימיים של
 * הסיכום יובילו אל הסיכום (:func:`renderSummary`). עמוד שבו markdown-it לא נטען מציג את הסיכום כטקסט.
 */
(function (root) {
  'use strict';

  /**
   * ההמתנה של הדפדפן לסיכום. ארוכה מסכום התקרות של השרת — ``FILE_DB_TIMEOUT_SECONDS`` ב-``services/user_file_read.py``
   * ו-``SUMMARY_DEADLINE_SECONDS`` ב-``services/file_summary_service.py`` — כדי שלא תציג "לא הסתיים בזמן" על סיכום
   * שהשרת עוד עובד עליו. ``tests/test_file_summary_service.py`` משווה ביניהן.
   */
  var SUMMARY_DEADLINE_MS = 200000;

  /**
   * ההמתנה לכל בקשה של השמירה כפתק (רשימת הלוחות, יצירת הפתק). הכפתור חסום בזמן השמירה, ולכן בלי תקרה משלה בקשה
   * שנתקעת הייתה משאירה אותו חסום (``wait-without-own-deadline``).
   */
  var NOTE_DEADLINE_MS = 20000;

  /** כמה שמות לנסות כשהשם תפוס בלוח: "סיכום: x.md", ואחריו "(2)" עד המספר הזה. */
  var MAX_TITLE_ATTEMPTS = 20;

  /**
   * רמות הפירוט, מהקצרה לארוכה. ``instruction`` הוא המשפט שנכנס לשדה ההנחיות ונשלח למודל — מהטבלה שהמשתמש כתב
   * (10.12.2026), והמשפט של "מפורט" בנוסח שהמשתמש קבע ב-12.12.2026: הוא פותח במה ש"מאוזן" מבקש, ומוסיף עליו. ``key`` נשלח לשרת בנפרד, והשרת אוכף שהוא אחד מ-``LEVELS`` שם (``services/file_summary_service.py``);
   * ``tests/test_file_summary_service.py`` משווה בין שתי הרשימות.
   */
  var LEVELS = Object.freeze([
    Object.freeze({ key: 'concise', label: 'תמציתי', hint: 'עיקרי הדברים בלבד',
      instruction: 'כלול רק את המידע ההכרחי להבנת עיקרי המסמך.' }),
    Object.freeze({ key: 'balanced', label: 'מאוזן (מומלץ)', hint: 'מותאם לתוכן המסמך',
      instruction: 'כלול את כל הרעיונות והפרטים המהותיים, באורך המינימלי הנדרש להבנתם.' }),
    Object.freeze({ key: 'detailed', label: 'מפורט', hint: 'כולל מידע משני ופרטים חשובים',
      instruction: 'כלול את כל הרעיונות והפרטים המהותיים, וגם רעיונות משניים, הסברים, הקשרים ופרטים בעלי ערך.' }),
  ]);

  /** הדוגמאות שמעל השדה. לחיצה מוסיפה את הטקסט לשדה. */
  var EXAMPLES = Object.freeze([
    'אני רוצה רשימת תבליטים של עיקרי המסמך',
    'סכם לי את המסמך בשפה פשוטה, אני לא מתכנת',
    'סכם לי את המסמך בעברית',
  ]);

  /** ההודעה לכל קוד שהשרת מחזיר (``NO_RETRY_CODES`` ושאר הקודים ב-``services/file_summary_service.py``), ולכשלי רשת. */
  var MESSAGES = {
    not_premium: 'הסיכום זמין למשתמשי פרימיום.',
    summary_not_configured: 'הסיכום עוד לא הוגדר בשרת.',
    summary_misconfigured: 'ההגדרות של הסיכום בשרת חלקיות או פגומות.',
    summary_needs_gevent: 'השרת לא מוגדר להריץ את הסיכום עם תקרת זמן.',
    file_not_found: 'הקובץ לא נמצא. ייתכן שנמחק.',
    file_too_large: 'המסמך גדול מדי לסיכום.',
    invalid_instructions: 'ההנחיות לא תקינות.',
    instructions_too_long: 'ההנחיות ארוכות מדי. קצרו אותן ונסו שוב.',
    level_required: 'בחרו רמת פירוט.',
    invalid_level: 'רמת הפירוט לא תקינה. בחרו אחת משלוש הרמות.',
    json_required: 'הבקשה לא תקינה.',
    invalid_json: 'הבקשה לא תקינה.',
    database_unavailable: 'המסד לא זמין כרגע. נסו שוב בעוד רגע.',
    database_timeout: 'קריאת הקובץ מהמסד לקחה יותר מדי זמן. נסו שוב.',
    summary_timeout: 'המודל לא סיים את הסיכום בזמן. נסו שוב, או בקשו סיכום קצר יותר.',
    summary_quota: 'יותר מדי בקשות למודל בזמן קצר. נסו שוב בעוד דקה.',
    summary_failed: 'הקריאה למודל נכשלה. נסו שוב.',
    summary_empty: 'המודל החזיר תשובה ריקה. נסו שוב.',
    summary_incomplete: 'המודל לא סיים את הסיכום, והוא נקטע באמצע. בקשו סיכום קצר יותר.',
    http_429: 'הגעתם למגבלת הבקשות. נסו שוב מאוחר יותר.',
    timeout: 'הסיכום לא הסתיים בזמן. נסו שוב.',
    network: 'אין חיבור לשרת. בדקו את החיבור ונסו שוב.',
  };

  /**
   * ההודעות של "שמור כפתק": הקודים של נתיבי הפתקים והלוחות (``create_board_note`` ב-``webapp/sticky_notes_api.py``,
   * ``list_user_boards`` ב-``webapp/note_boards_api.py``), וכשלים של השמירה עצמה. ``content_too_long`` נבנה מה-``max``
   * שבתשובה (:func:`noteFailureMessage`), כדי שהמספר לא ייכתב פעם שנייה כאן.
   */
  var NOTE_MESSAGES = {
    no_default_board: 'לא נמצא הלוח הראשי שלכם. פתחו את עמוד הלוחות ונסו שוב.',
    boards_failed: 'לא הצלחתי לטעון את הלוחות. נסו שוב.',
    board_not_found: 'הלוח הראשי לא נמצא. נסו שוב.',
    content_too_long: 'הסיכום ארוך מדי לפתק.',
    note_quota_exceeded: 'אין מקום לפתק חדש: הלוח הראשי מלא, או שהגעתם לתקרת הפתקים.',
    note_quota_unknown: 'לא הצלחתי לבדוק אם יש מקום לפתק חדש. נסו שוב.',
    duplicate_title: 'יש כבר יותר מדי סיכומים של הקובץ הזה בלוח הראשי.',
    invalid_content: 'תוכן הפתק לא תקין.',
    invalid_content_b64: 'תוכן הפתק לא תקין.',
    invalid_mode: 'הבקשה לא תקינה.',
    http_429: 'הגעתם למגבלת הבקשות. נסו שוב מאוחר יותר.',
    failed: 'השמירה כפתק נכשלה. נסו שוב.',
    timeout: 'השמירה לא הסתיימה בזמן. נסו שוב.',
    network: 'אין חיבור לשרת. בדקו את החיבור ונסו שוב.',
  };

  /**
   * הבסיס של הקידומת שכל מזהה בסיכום מקבל (:func:`idPrefix`, :func:`renderSummary`). הסיכום מוצג באותו עמוד כמו המסמך,
   * ו-markdown-it נותן לשניהם את אותם מזהים — ``fn1`` להערת השוליים הראשונה, ``slug`` לכותרת באותו שם. עם הקידומת
   * המזהים של הסיכום לא מתנגשים בשל המסמך, והקישורים בתוך הסיכום מובילים אל הסיכום.
   */
  var ID_PREFIX = 'md-summary-';

  var COPIED_TEXT = 'הסיכום הועתק.';
  var COPY_FAILED_TEXT = 'לא הצלחתי להעתיק. סמנו את הטקסט והעתיקו ידנית.';
  var SAVE_LABEL = 'שמור כפתק';
  var SAVED_LABEL = 'נשמר ✓';

  // ------------------------------------------------------------------------------------------------
  // השדה: הרמה והדוגמאות
  // ------------------------------------------------------------------------------------------------

  function levelOf(key) {
    for (var i = 0; i < LEVELS.length; i += 1) {
      if (LEVELS[i].key === key) return LEVELS[i];
    }
    return null;
  }

  /**
   * ``text`` עם ``line`` בשורה משלו בסוף — או ``text`` כמו שהוא, כשאחת השורות בו כבר זהה ל-``line`` (לחיצה כפולה על
   * דוגמה לא מוסיפה אותה פעמיים). רווחים בסוף ``text`` לא נשארים לפני השורה החדשה.
   */
  function appendLine(text, line) {
    var current = String(text == null ? '' : text);
    var lines = current.split('\n');
    for (var i = 0; i < lines.length; i += 1) {
      if (lines[i].trim() === line) return current;
    }
    var trimmed = current.replace(/\s+$/, '');
    return trimmed ? trimmed + '\n' + line : line;
  }

  /**
   * ``text`` שבו **השורה** של המשפט של הרמה ``fromKey`` הוחלפה במשפט של ``toKey`` — שורה שכולה המשפט, כמו ש-
   * :func:`appendLine` מכניס אותו, ולא המשפט בתוך שורה שהמשתמש כתב: הטקסט של המשתמש לא משתנה. כשאין רמה קודמת, או שאין
   * שורה כזו (המשתמש ערך או מחק אותה), המשפט של ``toKey`` נוסף בשורה משלו (:func:`appendLine`); וכשהמשפט של ``toKey``
   * כבר בשורה משלו, השורה של ``fromKey`` יוצאת, ולא מוכפלת. מעבר לאותה רמה — ``text``, עם המשפט שלה.
   */
  function withLevel(text, fromKey, toKey) {
    var current = String(text == null ? '' : text);
    var to = levelOf(toKey);
    if (!to) return current;
    var from = fromKey ? levelOf(fromKey) : null;
    if (from && from.key !== to.key) {
      var lines = current.split('\n');
      var hasTo = false;
      var at = -1;
      for (var i = 0; i < lines.length; i += 1) {
        var line = lines[i].trim();
        if (line === to.instruction) hasTo = true;
        if (at === -1 && line === from.instruction) at = i;
      }
      if (at !== -1) {
        if (hasTo) lines.splice(at, 1);
        else lines[at] = to.instruction;
        return lines.join('\n');
      }
    }
    return appendLine(current, to.instruction);
  }

  /** הרמה שלפני (``-1``) או אחרי (``+1``) ``key`` ב-:data:`LEVELS`, או ``null`` בקצה. */
  function adjacentLevel(key, direction) {
    for (var i = 0; i < LEVELS.length; i += 1) {
      if (LEVELS[i].key !== key) continue;
      var next = LEVELS[i + direction];
      return next ? next.key : null;
    }
    return null;
  }

  // ------------------------------------------------------------------------------------------------
  // הפתק: השם והגוף
  // ------------------------------------------------------------------------------------------------

  /**
   * קטע קוד בשורה שמציג את ``text`` כמו שהוא: גדר של גרשיים הפוכים ארוכה ברצף אחד מהרצף הארוך ביותר שבטקסט, ורווח
   * משני הצדדים כשהטקסט מתחיל או נגמר בגרש — הכללים של CommonMark, שגם מנוע הפתקים מקיים (``_inlineCodeAt`` ו-
   * ``MD_CODE_TRIM_RE`` ב-``sticky-md-render.js``; ``tests/md-summary.test.js`` מרנדר דרכו).
   */
  function codeSpan(text) {
    var runs = String(text).match(/`+/g) || [];
    var longest = 0;
    for (var i = 0; i < runs.length; i += 1) longest = Math.max(longest, runs[i].length);
    var fence = new Array(longest + 2).join('`');
    var pad = /^`|`$/.test(text) ? ' ' : '';
    return fence + pad + text + pad + fence;
  }

  /**
   * שם הקובץ כתווית של קישור בפתק. בתווית מנוע הפתקים מפרש רק קוד בשורה, ו-``]`` שמחוץ לקוד סוגר אותה
   * (``_matchInlineLink`` ב-``sticky-md-render.js``) — ולפתק אין תו בריחה. לכן שם עם ``]`` או עם גרש הפוך נכתב כקוד, וכל
   * שם אחר כטקסט.
   */
  function linkLabel(fileName) {
    return /[\]`]/.test(fileName) ? codeSpan(fileName) : fileName;
  }

  /**
   * שם הקובץ כשורה בלי קישור (קובץ של ``large_files``). בשורה מלאה מנוע הפתקים מפרש גם הדגשה (``*``, ``~~``, ``==``),
   * קישור (``[``) וקוד, ושורה שמתחילה ב-``#``, ``>``, ``-``, ``+``, ``*``, ``|`` או במספר ונקודה היא כותרת, ציטוט,
   * רשימה או טבלה. שם שיש בו אחד מאלה נכתב כקוד, שמציג אותו כמו שהוא; כל שם אחר כטקסט.
   */
  function literalName(fileName) {
    if (/[[\]*~=`|\\<>]/.test(fileName) || /^\s*(#|>|[-+*]\s|\d+[.)](\s|$))/.test(fileName)) return codeSpan(fileName);
    return fileName;
  }

  /**
   * השורה הראשונה בגוף הפתק: ``[שם הקובץ](כתובת)`` כשיש כתובת, ושם הקובץ בלבד כשאין — קובץ של ``large_files``, שהקישור
   * לפי שם אינו מוצא (החלטת המשתמש מ-10.12.2026). את הכתובת השרת בונה מלאה, עם השם מקודד (``_summary_file_url``).
   */
  function noteLinkLine(fileName, fileUrl) {
    if (typeof fileUrl === 'string' && /^https?:\/\//i.test(fileUrl)) {
      return '[' + linkLabel(fileName) + '](' + fileUrl + ')';
    }
    return literalName(fileName);
  }

  /** גוף הפתק: השורה של הקישור, שורה ריקה, והסיכום. */
  function noteContent(fileName, fileUrl, summary) {
    return noteLinkLine(fileName, fileUrl) + '\n\n' + summary;
  }

  /**
   * שם הפתק: "סיכום: <שם הקובץ>", ומ-``attempt`` 2 ומעלה עם המספר בסוף — "(2)". השם לא ארוך מ-``max`` (``MAX_NOTE_TITLE``,
   * שמגיע מהשרת): כשהוא ארוך, שם הקובץ מתקצר עם ``…`` כך שהמספר תמיד נשאר — השרת חותך שם ארוך (``normalize_note_title``),
   * ומספר שנחתך היה מחזיר את אותו שם תפוס. **הספירה בתווים של יוניקוד** (``Array.from``) ולא ביחידות של JavaScript, כמו
   * ``len`` בשרת, וחיתוך לא נוחת באמצע תו כמו אימוג'י.
   */
  function noteTitle(fileName, attempt, max) {
    var prefix = 'סיכום: ';
    var suffix = attempt > 1 ? ' (' + attempt + ')' : '';
    var name = Array.from(String(fileName || ''));
    var room = max - Array.from(prefix).length - Array.from(suffix).length;
    if (name.length > room) name = name.slice(0, Math.max(0, room - 1)).concat('…');
    return prefix + name.join('') + suffix;
  }

  // ------------------------------------------------------------------------------------------------
  // הסיכום בחלון
  // ------------------------------------------------------------------------------------------------

  /**
   * המזהה שקישור פנימי (``#...``) מוביל אליו, אחרי פענוח: markdown-it מקודד ב-``%`` תווים שאינם ASCII ביעד של קישור
   * (``normalizeLink``), והמזהה עצמו כתוב בלי קידוד.
   */
  function fragmentId(href) {
    var raw = String(href).slice(1);
    try {
      return decodeURIComponent(raw);
    } catch (_malformed) {
      return raw; // רצף ``%`` פגום — היעד נשאר כמו שנכתב, ולכן לא יימצא, וזה הנכון לקישור שבור
    }
  }

  /**
   * הקידומת למזהים של הסיכום: :data:`ID_PREFIX`, או ``md-summary-1-``, ``md-summary-2-`` וכן הלאה — הראשונה שאף מזהה
   * ב-``doc`` אינו מתחיל בה. **קידומת קבועה לא הספיקה:** כותרת במסמך בשם "md-summary-overview" מקבלת את המזהה
   * ``md-summary-overview``, וכותרת "overview" בסיכום הייתה מקבלת אותו מזהה עם הקידומת. וכשיש שני מזהים זהים בעמוד,
   * ``getElementById`` מחזיר את הראשון — והחלון יושב בעמוד לפני המסמך (``md_preview.html``). כשאף מזהה בעמוד אינו
   * מתחיל בקידומת, קידומת ועוד כל המשך שהוא אינה מזהה שקיים בעמוד.
   *
   * **הלולאה נגמרת:** מזהה חוסם לכל היותר שתי קידומות — :data:`ID_PREFIX` עצמה, והקידומת עם המספר שבתחילת ההמשך שלו.
   * המזהים של המסמך קבועים כשהסיכום מרונדר: הכפתור מוצג רק אחרי ``md:rendered``, והמסמך מרונדר פעם אחת.
   */
  function idPrefix(doc) {
    var ids = Array.prototype.map.call(doc.querySelectorAll('[id]'), function (el) { return el.id; });
    for (var n = 0; ; n += 1) {
      var prefix = n === 0 ? ID_PREFIX : ID_PREFIX + n + '-';
      var taken = ids.some(function (id) { return id.indexOf(prefix) === 0; });
      if (!taken) return prefix;
    }
  }

  /** מה שמוצג במקום תמונה בסיכום (:func:`renderSummary`): "[תמונה: alt]", או "[תמונה]" כשאין לה טקסט חלופי. */
  function imagePlaceholder(img, doc) {
    var alt = (img.getAttribute('alt') || '').trim();
    var span = doc.createElement('span');
    span.className = 'md-summary-image';
    span.textContent = alt ? '[תמונה: ' + alt + ']' : '[תמונה]';
    return span;
  }

  /**
   * מרנדר את ``summary`` לתוך ``target``. עם markdown-it של העמוד (``md``, ``html: false``) — לתוך ``template``, שהתוכן
   * שלו אינו חי (סקריפטים לא רצים ותמונות לא נטענות), ומשם לחלון, אחרי שהוסרו הקישורים ``¶`` של העוגנים
   * (``header-anchor``, עם הרווח שלפניהם) ו-``tabindex`` שעל הכותרות, והסימון של שורות המקור (``data-source-line*``, שהיה
   * נראה ל"העתק כמארקדאון" כמו שורות של המסמך). **המזהים מקבלים קידומת, ולא נמחקים** (:func:`idPrefix`), וכך גם
   * קישור פנימי שמוביל אליהם: הערת שוליים היא קישור ``#fn1`` אל ``fn1`` וקישור חזרה אל ``fnref1`` (``markdown-it-footnote``
   * 4.0.0, ``render_footnote_ref`` ו-``render_footnote_anchor``), ובלי המזהים הקישורים היו מובילים לשום מקום — או להערה
   * באותו מספר במסמך שמאחורי החלון. קישור ל-``#`` שאין לו יעד בסיכום נשאר כמו שהוא. **תמונות לא נטענות:** כל ``img`` מתחלף
   * בטקסט שלו, "[תמונה: alt]" (:func:`imagePlaceholder`), עוד בתוך ה-``template``. תמונה שהמודל כתב הייתה בקשה חיה מהדפדפן
   * של המשתמש לכל כתובת שהיא — מדיניות האבטחה של הוובאפ מתירה ``img-src`` מכל ``http:`` ו-``https:`` (``_add_default_csp``
   * ב-``webapp/app.py``), והכתובת יכולה לשאת טקסט מהבקשה — או בקשת ``GET`` עם העוגיות לנתיב של האתר עצמו.
   * **בלי markdown-it** — בעמוד שבו הוא לא נטען ``md`` הוא אובייקט הגיבוי שמחזיר את הטקסט כמו שהוא (``md_preview.html``),
   * בלי ``use`` — הסיכום מוצג כטקסט: הכנסה שלו ל-HTML הייתה מריצה את מה שהמודל כתב.
   */
  function renderSummary(summary, md, target) {
    var doc = target.ownerDocument;
    while (target.firstChild) target.removeChild(target.firstChild);
    if (!md || typeof md.render !== 'function' || typeof md.use !== 'function') {
      var pre = doc.createElement('pre');
      pre.className = 'md-summary-plain';
      pre.textContent = summary;
      target.appendChild(pre);
      return;
    }
    var tpl = doc.createElement('template');
    tpl.innerHTML = md.render(summary);
    var anchors = tpl.content.querySelectorAll('.header-anchor');
    for (var i = 0; i < anchors.length; i += 1) {
      // התוסף כותב רווח לפני ה-¶ (``permalinkSpace``, ב-markdown-it-anchor שהעמוד טוען), והוא מתמזג בטקסט של הכותרת —
      // רווח אחד בסוף הטקסט שלפני הקישור יוצא איתו.
      var before = anchors[i].previousSibling;
      if (before && before.nodeType === 3) before.data = before.data.replace(/ $/, '');
      anchors[i].parentNode.removeChild(anchors[i]);
    }
    // הקידומת נבחרת אחרי שהסיכום הקודם הוסר מ-``target`` (בתחילת הפונקציה), כדי שהמזהים שלו לא יחסמו אותה.
    var prefix = idPrefix(doc);
    var renamed = Object.create(null);
    var withId = tpl.content.querySelectorAll('[id]');
    for (var n = 0; n < withId.length; n += 1) {
      var id = withId[n].getAttribute('id');
      renamed[id] = prefix + id;
      withId[n].setAttribute('id', renamed[id]);
    }
    var local = tpl.content.querySelectorAll('a[href^="#"]');
    for (var m = 0; m < local.length; m += 1) {
      var name = fragmentId(local[m].getAttribute('href'));
      if (renamed[name]) local[m].setAttribute('href', '#' + renamed[name]);
    }
    var images = tpl.content.querySelectorAll('img');
    for (var j = 0; j < images.length; j += 1) {
      images[j].parentNode.replaceChild(imagePlaceholder(images[j], doc), images[j]);
    }
    var all = tpl.content.querySelectorAll('*');
    for (var k = 0; k < all.length; k += 1) {
      all[k].removeAttribute('data-source-line');
      all[k].removeAttribute('data-source-line-end');
      // ``tabindex="-1"`` שהתוסף שם על כל כותרת, כדי שקישור ¶ יעביר אליה את הפוקוס — כאן אין קישור כזה.
      if (/^H[1-6]$/.test(all[k].tagName)) all[k].removeAttribute('tabindex');
    }
    target.appendChild(tpl.content);
  }

  /**
   * גוף התשובה כ-JSON — או ``null`` כשהתשובה אינה JSON (``Content-Type``), או כשהיא JSON פגום, ואז הקורא מטפל בה לפי
   * הסטטוס. משותף לסיכום ולבקשות של השמירה כפתק. **רק JSON פגום הופך ל-``null``** (``SyntaxError``): כשל בקריאת הגוף
   * עצמו — ביטול (``AbortError``, גם מהתקרה) או רשת (``TypeError``), החריגות של ``Response.json()`` לפי MDN — ממשיך
   * לעלות, ומגיע לקורא כ"לא הסתיים בזמן" או "אין חיבור", ולא ככשל של תשובה תקינה.
   */
  async function readJson(res) {
    if ((res.headers.get('content-type') || '').indexOf('application/json') === -1) return null;
    try {
      return await res.json();
    } catch (err) {
      if (err && err.name === 'SyntaxError') return null;
      throw err;
    }
  }

  // ------------------------------------------------------------------------------------------------
  // הבקר
  // ------------------------------------------------------------------------------------------------

  /**
   * מחבר את הכפתור והחלון. ``opts``:
   *
   * - ``win``, ``md`` (מופע markdown-it של העמוד), ``button`` (הכפתור בתיבת החיפוש), ``dialog`` (``#mdSummaryDialog``,
   *   ``<dialog>``).
   * - ``url`` — הנתיב של הסיכום; ``boardsUrl`` — רשימת הלוחות; ``boardNotesUrl(boardId)`` — יצירת פתק בלוח.
   * - ``titleMax`` — ``MAX_NOTE_TITLE`` מהשרת. ``copyText(text)`` — הבטחה ל-``true`` / ``false`` (ההעתקה של העמוד).
   * - ``agentUi`` (``AgentUi``), ``animUtils`` (``AnimUtils``) — יכולים להיות ``null``.
   * - ``ready`` — הבטחה שמתקיימת כשהתצוגה סיימה לרנדר; הכפתור מוצג רק אחריה.
   */
  function create(opts) {
    var win = opts.win;
    var doc = win.document;
    var dialog = opts.dialog;
    var button = opts.button;
    var textarea = dialog.querySelector('.md-summary-instructions');
    var examplesEl = dialog.querySelector('.md-summary-examples');
    var levelsEl = dialog.querySelector('.md-summary-levels');
    var runBtn = dialog.querySelector('.md-summary-run');
    var statusEl = dialog.querySelector('.md-summary-status');
    var resultEl = dialog.querySelector('.md-summary-result');
    var outputEl = dialog.querySelector('.md-summary-output');
    var copyBtn = dialog.querySelector('[data-summary-action="copy"]');
    var saveBtn = dialog.querySelector('[data-summary-action="save"]');
    var shorterBtn = dialog.querySelector('[data-summary-action="shorter"]');
    var longerBtn = dialog.querySelector('[data-summary-action="longer"]');
    var resultStatusEl = dialog.querySelector('.md-summary-result-status');
    var fetchImpl = opts.fetchImpl || win.fetch.bind(win);

    var level = null; // הרמה שבחורה עכשיו בטופס
    var seq = 0;
    var pending = null; // {controller, timer} של הסיכום שרץ
    var last = null; // {instructions, level, summary, fileName, fileUrl} — הסיכום שמוצג
    var saveState = 'idle'; // 'idle' | 'saving' | 'saved' — של הסיכום שמוצג
    var saveSeq = 0;
    var radios = [];

    function running() { return !!pending; }

    function setStatus(el, text) {
      el.textContent = text || '';
      el.hidden = !text;
    }

    function setThinking(on) {
      if (on) runBtn.setAttribute('aria-disabled', 'true');
      else runBtn.removeAttribute('aria-disabled');
      runBtn.setAttribute('aria-busy', on ? 'true' : 'false');
      var agentUi = opts.agentUi;
      if (agentUi) statusEl.classList.toggle(agentUi.THINKING_CLASS, on);
      if (on) {
        // ``thinkingHtml`` הוא תוכן קבוע של הקוד ("מסכם" ונקודות), ולא טקסט של משתמש.
        if (agentUi) statusEl.innerHTML = agentUi.thinkingHtml('מסכם');
        else statusEl.textContent = 'מסכם…';
        statusEl.hidden = false;
      } else if (statusEl.querySelector('.agent-thinking-label')) {
        setStatus(statusEl, '');
      }
    }

    function setLevel(key) {
      level = key;
      for (var i = 0; i < radios.length; i += 1) radios[i].checked = radios[i].value === key;
    }

    function updateSaveButton() {
      saveBtn.textContent = saveState === 'saved' ? SAVED_LABEL : SAVE_LABEL;
      if (saveState === 'idle') saveBtn.removeAttribute('aria-disabled');
      else saveBtn.setAttribute('aria-disabled', 'true');
      saveBtn.setAttribute('aria-busy', saveState === 'saving' ? 'true' : 'false');
      saveBtn.classList.toggle('is-saved', saveState === 'saved');
    }

    function hideResult() {
      resultEl.hidden = true;
      while (outputEl.firstChild) outputEl.removeChild(outputEl.firstChild);
      setStatus(resultStatusEl, '');
      last = null;
      saveSeq += 1;
      saveState = 'idle';
      updateSaveButton();
    }

    function showResult(result) {
      last = result;
      saveSeq += 1;
      saveState = 'idle';
      updateSaveButton();
      renderSummary(result.summary, opts.md, outputEl);
      setStatus(resultStatusEl, '');
      shorterBtn.hidden = !adjacentLevel(result.level, -1);
      longerBtn.hidden = !adjacentLevel(result.level, 1);
      resultEl.hidden = false;
    }

    /** מבטל סיכום שרץ — בלי להציג אותו כשיגיע. */
    function cancelRun() {
      seq += 1;
      if (pending) {
        pending.controller.abort();
        win.clearTimeout(pending.timer);
        pending = null;
      }
      setThinking(false);
    }

    /** טופס ריק: בלי הנחיות, בלי רמה, בלי סיכום ובלי הודעות. */
    function resetForm() {
      textarea.value = '';
      setLevel(null);
      setStatus(statusEl, '');
      hideResult();
    }

    function failureMessage(code, data) {
      var message = MESSAGES[code] || ('הסיכום נכשל (' + code + ').');
      if (code === 'file_too_large' && data && typeof data.max_bytes === 'number' && win.SizeFormat) {
        message = 'המסמך גדול מדי לסיכום: עד ' + win.SizeFormat.formatFileSize(data.max_bytes) + '.';
      }
      return message;
    }

    /**
     * הקוד של כשל: 429 הוא תמיד ``http_429`` — המגבלה הגורפת של Flask-Limiter עונה ``rate_limit_exceeded`` (``errorhandler(429)``
     * ב-``webapp/app.py``), ונתיבי הפתקים עונים ``Rate limited`` (``notes_rate_limit``), ושני אלה אינם קודים של הנתיב. כל כשל
     * אחר — ה-``error`` שבתשובה, ובלעדיו הסטטוס.
     */
    function failureCode(res, data) {
      if (res.status === 429) return 'http_429';
      return data && typeof data.error === 'string' ? data.error : 'http_' + res.status;
    }

    function goToLogin() {
      win.location.href = '/login?next=' + encodeURIComponent(win.location.pathname + win.location.search + win.location.hash);
    }

    async function run() {
      if (running()) return;
      if (!level) {
        setStatus(statusEl, MESSAGES.level_required);
        if (radios[0]) radios[0].focus();
        return;
      }
      var instructions = textarea.value;
      var chosen = level;
      seq += 1;
      var mine = seq;
      hideResult();
      setThinking(true);
      var controller = new win.AbortController();
      var timedOut = false;
      // התקרה בטיימר ולא ב-``AbortSignal.timeout``: אותו ``AbortController`` גם מבטל כשהחלון נסגר (``cancelRun``), ושילוב
      // של שני סיגנלים (``AbortSignal.any``) אינו קיים בדפדפנים ישנים — כמו ב-``md-ask.js``.
      var timer = win.setTimeout(function () { timedOut = true; controller.abort(); }, SUMMARY_DEADLINE_MS);
      pending = { controller: controller, timer: timer };
      var res;
      var data = null;
      try {
        res = await fetchImpl(opts.url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
          credentials: 'same-origin',
          body: JSON.stringify({ instructions: instructions, level: chosen }),
          signal: controller.signal,
        });
        data = await readJson(res);
      } catch (err) {
        if (mine !== seq) return;
        setThinking(false);
        setStatus(statusEl, MESSAGES[timedOut ? 'timeout' : 'network']);
        return;
      } finally {
        win.clearTimeout(timer);
        if (pending && pending.controller === controller) pending = null;
      }
      if (mine !== seq) return;
      setThinking(false);
      if (res.status === 401 || res.redirected) {
        goToLogin();
        return;
      }
      if (!res.ok || !data || data.ok !== true || typeof data.summary !== 'string') {
        setStatus(statusEl, failureMessage(failureCode(res, data), data));
        return;
      }
      setStatus(statusEl, '');
      showResult({
        instructions: instructions,
        level: chosen,
        summary: data.summary,
        fileName: typeof data.file_name === 'string' ? data.file_name : '',
        fileUrl: typeof data.file_url === 'string' ? data.file_url : null,
        unsure: [], // בקשות יצירה של פתק לסיכום הזה שהסתיימו בלי תשובה ברורה (``createNote``)
      });
    }

    /** "ארוך יותר" (``+1``) / "קצר יותר" (``-1``): המשפט של הרמה הסמוכה במקום של הרמה שנשלחה, בשדה, ושליחה. */
    function resize(direction) {
      if (!last || running()) return;
      var next = adjacentLevel(last.level, direction);
      if (!next) return;
      textarea.value = withLevel(last.instructions, last.level, next);
      setLevel(next);
      run();
    }

    async function copy() {
      if (!last) return;
      var ok = false;
      try {
        ok = (await opts.copyText(last.summary)) === true;
      } catch (err) {
        console.warn('md-summary: copying the summary failed', err);
        ok = false;
      }
      setStatus(resultStatusEl, ok ? COPIED_TEXT : COPY_FAILED_TEXT);
    }

    /** ``fetch`` עם תקרה משלו (:data:`NOTE_DEADLINE_MS`) על הבקשה ועל קריאת הגוף, ו-JSON כשהתשובה היא JSON (:func:`readJson`). */
    async function noteRequest(url, init) {
      var controller = new win.AbortController();
      var timedOut = false;
      var timer = win.setTimeout(function () { timedOut = true; controller.abort(); }, NOTE_DEADLINE_MS);
      try {
        var res = await fetchImpl(url, Object.assign({ credentials: 'same-origin', signal: controller.signal }, init));
        return { res: res, data: await readJson(res) };
      } catch (err) {
        return { error: timedOut ? 'timeout' : 'network' };
      } finally {
        win.clearTimeout(timer);
      }
    }

    function noteFailureMessage(code, data) {
      if (code === 'content_too_long' && data && typeof data.max === 'number') {
        return 'הסיכום ארוך מדי לפתק: עד ' + data.max.toLocaleString('he-IL') + ' תווים.';
      }
      return NOTE_MESSAGES[code] || NOTE_MESSAGES.failed;
    }

    /** הגוף של הבקשה ליצירת הפתק, בצורה שהלוחות שולחים (``StickyNotesTransport.withContentB64``). */
    function notePayload(title, content) {
      var payload = { title: title, content: content };
      var transport = win.StickyNotesTransport;
      if (transport && typeof transport.withContentB64 === 'function') return transport.withContentB64(payload);
      // הכרעה סטטית על היעדר יכולת: ``sticky-notes.js`` נטען בכל תצוגה של Markdown, ובלעדיו הגוף נשלח כמו שהוא.
      console.warn('md-summary: sticky-notes.js did not load; the note body is sent as plain content');
      return payload;
    }

    async function save() {
      if (!last || saveState !== 'idle') return;
      var mine = saveSeq;
      var summary = last;
      saveState = 'saving';
      updateSaveButton();
      setStatus(resultStatusEl, '');
      // ההודעה מתחילה ככשל, ומתחלפת רק בתשובה של ``createNote``: חריגה לא צפויה בדרך — באג — משאירה כשל ולא "נשמר ✓"
      // (K11), והחריגה עצמה ממשיכה לעלות.
      var message = NOTE_MESSAGES.failed;
      try {
        message = await createNote(summary);
      } finally {
        if (mine === saveSeq) {
          saveState = message === null ? 'saved' : 'idle';
          updateSaveButton();
          if (message !== null) setStatus(resultStatusEl, message);
        }
      }
    }

    /**
     * הפתקים שבלוח (``GET`` לאותו נתיב, ``list_board_notes`` ב-``webapp/sticky_notes_api.py``): מערך של ``{title, content}``,
     * או ההודעה למשתמש כשהרשימה לא נטענה. פתק שאינו בצורה הזו (כותרת ותוכן שהם מחרוזות) לא נכלל — התשובה מגיעה מחוץ
     * לדפדפן.
     */
    async function boardNotes(boardId) {
      var listed = await noteRequest(opts.boardNotesUrl(boardId), { method: 'GET', headers: { 'Accept': 'application/json' } });
      if (listed.error) return NOTE_MESSAGES[listed.error];
      if (listed.res.status === 401 || listed.res.redirected) {
        goToLogin();
        return NOTE_MESSAGES.failed;
      }
      if (!listed.res.ok || !listed.data || listed.data.ok !== true || !Array.isArray(listed.data.notes)) {
        return failureCode(listed.res, listed.data) === 'http_429' ? NOTE_MESSAGES.http_429 : NOTE_MESSAGES.failed;
      }
      return listed.data.notes.filter(function (n) {
        return n && typeof n.title === 'string' && typeof n.content === 'string';
      });
    }

    /** האם יש ב-``notes`` פתק בשם ``title`` עם הגוף ``content`` בדיוק — השרת שומר את הגוף כמו שנשלח (``_note_content_from_request``). */
    function hasNote(notes, title, content) {
      return notes.some(function (n) { return n.title === title && n.content === content; });
    }

    /** האם בקשת יצירה של הסיכום הזה, בשם ``title`` בלוח ``boardId``, הסתיימה בלי תשובה ברורה (:func:`createNote`). */
    function isUnsure(summary, boardId, title) {
      return summary.unsure.some(function (u) { return u.boardId === boardId && u.title === title; });
    }

    function rememberUnsure(summary, boardId, title) {
      if (!isUnsure(summary, boardId, title)) summary.unsure.push({ boardId: boardId, title: title });
    }

    /**
     * האם אחת מבקשות היצירה של הסיכום הזה שהסתיימו בלי תשובה ברורה (``summary.unsure``) — או רק הבקשה ``only``, כשהוא
     * נמסר — נשמרה בכל זאת: לכל לוח שבו הייתה בקשה כזו נטענים הפתקים שלו (:func:`boardNotes`), ומחפשים בהם את השם שנשלח
     * עם הגוף (:func:`hasNote`). מחזיר ``true`` או ``false``, או את ההודעה למשתמש כשרשימה לא נטענה.
     */
    async function savedEarlier(summary, content, only) {
      var titlesByBoard = Object.create(null);
      summary.unsure.forEach(function (u) {
        if (only && (u.boardId !== only.boardId || u.title !== only.title)) return;
        (titlesByBoard[u.boardId] = titlesByBoard[u.boardId] || []).push(u.title);
      });
      for (var boardId in titlesByBoard) {
        var notes = await boardNotes(boardId);
        if (typeof notes === 'string') return notes;
        if (titlesByBoard[boardId].some(function (t) { return hasNote(notes, t, content); })) return true;
      }
      return false;
    }

    /**
     * יוצר את הפתק. מחזיר ``null`` כשהפתק נוצר — או כשהוא כבר נוצר בשמירה קודמת של אותו סיכום — ואחרת את ההודעה למשתמש.
     *
     * **בקשה בלי תשובה ברורה נזכרת, ונבדקת לפני שיוצרים פתק נוסף.** בקשת יצירה יכולה להישמר בשרת בזמן שהתשובה שלה לא
     * הגיעה, והכפתור חוזר להיות "שמור כפתק". לכן השם והלוח של כל בקשה כזו נשמרים על הסיכום שמוצג (``summary.unsure``):
     * כשלא הגיעה תשובה (התקרה, רשת), וכשהגיעה תשובה שאינה סירוב — כל מה שאינו בטווח 4xx, שהנתיב עונה בו רק לפני
     * הכתיבה (``create_board_note``: הלוח, הגוף, התקרות, והשם התפוס, גם מהאינדקס הייחודי). בשמירה הבאה של אותו סיכום
     * הם נבדקים פעמיים (:func:`savedEarlier`): לפני הבקשה הראשונה — אולי השם הראשון התפנה בינתיים, והבקשה הייתה יוצרת
     * פתק שני — ובכל התנגשות בשם שנזכר, עם רשימה טרייה, כי בקשה איטית יכולה להישמר רק אחרי הבדיקה הראשונה. הזהות היא של
     * הסיכום שמוצג, ולא של התוכן: סיכום אחר, גם אם הטקסט שלו זהה, נשמר בפתק משלו. רשימה שלא נטענה עוצרת את השמירה עם
     * הודעה, ולא ממשיכה: בלעדיה אי אפשר לדעת שהפתק לא כבר שם.
     */
    async function createNote(summary) {
      var boards = await noteRequest(opts.boardsUrl, { method: 'GET', headers: { 'Accept': 'application/json' } });
      if (boards.error) return NOTE_MESSAGES[boards.error];
      if (boards.res.status === 401 || boards.res.redirected) {
        goToLogin();
        return NOTE_MESSAGES.failed;
      }
      if (!boards.res.ok || !boards.data || boards.data.ok !== true || !Array.isArray(boards.data.boards)) {
        return failureCode(boards.res, boards.data) === 'http_429' ? NOTE_MESSAGES.http_429 : NOTE_MESSAGES.boards_failed;
      }
      var board = null;
      for (var i = 0; i < boards.data.boards.length; i += 1) {
        var b = boards.data.boards[i];
        if (b && b.is_default === true && typeof b.id === 'string' && b.id) board = b;
      }
      if (!board) return NOTE_MESSAGES.no_default_board;
      var content = noteContent(summary.fileName, summary.fileUrl, summary.summary);
      if (summary.unsure.length) {
        var before = await savedEarlier(summary, content, null);
        if (before !== false) return before === true ? null : before;
      }
      for (var attempt = 1; attempt <= MAX_TITLE_ATTEMPTS; attempt += 1) {
        var title = noteTitle(summary.fileName, attempt, opts.titleMax);
        var created = await noteRequest(opts.boardNotesUrl(board.id), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
          body: JSON.stringify(notePayload(title, content)),
        });
        if (created.error) {
          rememberUnsure(summary, board.id, title);
          return NOTE_MESSAGES[created.error];
        }
        var res = created.res;
        var data = created.data;
        if (res.status === 401 || res.redirected) {
          goToLogin();
          return NOTE_MESSAGES.failed;
        }
        // **נוצר רק כשהשרת אומר שנוצר**, עם מזהה (K11): תשובה אחרת אינה "נשמר".
        if (res.ok && data && data.ok === true && typeof data.id === 'string' && data.id) return null;
        var code = failureCode(res, data);
        if (code === 'duplicate_title') {
          if (isUnsure(summary, board.id, title)) {
            var mine = await savedEarlier(summary, content, { boardId: board.id, title: title });
            if (mine !== false) return mine === true ? null : mine;
          }
          continue;
        }
        if (!(res.status >= 400 && res.status < 500)) rememberUnsure(summary, board.id, title);
        return noteFailureMessage(code, data);
      }
      return NOTE_MESSAGES.duplicate_title;
    }

    // ------------------------------------------------------------------ החלון

    function isOpen() { return dialog.open; }

    /**
     * פותח את החלון — ``showModal()``, שמכניס אותו לשכבה העליונה של הדפדפן: מעל "מסך מלא" (Fullscreen API על
     * ``#mdCard``), עם הפוקוס כלוא בתוכו ושאר העמוד אינרטי, ו-Escape שולח ``cancel`` (למטה). הוא "צומח" מהכפתור אל מקומו
     * (``AnimUtils.morphFromRect`` וה-``MOTION.morph*``, כמו "קבצים אחרונים" ב-``base.html``) — FLIP Dialog של finesse,
     * שהמשתמש בחר. בלי ``AnimUtils``, או כשביקשו פחות תנועה (``canAnimate``), הוא נפתח בלי תנועה. הסגירה מיידית.
     * דפדפן בלי ``showModal`` (הכרעה סטטית על יכולת) פותח אותו כ-``open`` רגיל.
     */
    function open() {
      if (isOpen()) return;
      var fromRect = button.getBoundingClientRect();
      if (typeof dialog.showModal === 'function') dialog.showModal();
      else dialog.setAttribute('open', '');
      var AU = opts.animUtils || win.AnimUtils || null;
      if (AU && typeof AU.canAnimate === 'function' && AU.canAnimate(dialog) && fromRect.width && fromRect.height) {
        var radius = parseFloat(win.getComputedStyle(button).borderTopLeftRadius) || 0;
        AU.morphFromRect(dialog, fromRect, radius, AU.MOTION.morph);
        AU.play(Array.from(dialog.children), [{ opacity: 0 }, { opacity: 1 }], AU.MOTION.morphContent);
      }
      textarea.focus();
    }

    /** סוגר. באמצע ריצה — מבטל אותה ומאפס את הטופס (החלטת המשתמש); אחרי סיכום — הכול נשאר לפתיחה הבאה. */
    function close() {
      if (!isOpen()) return;
      if (running()) {
        cancelRun();
        resetForm();
      }
      if (typeof dialog.close === 'function') dialog.close();
      else dialog.removeAttribute('open');
      button.focus();
    }

    function build() {
      for (var e = 0; e < EXAMPLES.length; e += 1) {
        var chip = doc.createElement('button');
        chip.type = 'button';
        chip.className = 'md-summary-example';
        chip.textContent = EXAMPLES[e];
        chip.addEventListener('click', (function (text) {
          return function () {
            textarea.value = appendLine(textarea.value, text);
            textarea.focus();
          };
        })(EXAMPLES[e]));
        examplesEl.appendChild(chip);
      }
      for (var l = 0; l < LEVELS.length; l += 1) {
        var item = LEVELS[l];
        var label = doc.createElement('label');
        label.className = 'md-summary-level';
        var radio = doc.createElement('input');
        radio.type = 'radio';
        radio.name = 'mdSummaryLevel';
        radio.value = item.key;
        radio.className = 'md-summary-level-input';
        var name = doc.createElement('span');
        name.className = 'md-summary-level-name';
        name.textContent = item.label;
        var hint = doc.createElement('span');
        hint.className = 'md-summary-level-hint';
        hint.textContent = item.hint;
        label.appendChild(radio);
        label.appendChild(name);
        label.appendChild(hint);
        levelsEl.appendChild(label);
        radios.push(radio);
        radio.addEventListener('change', function (event) {
          var key = event.target.value;
          textarea.value = withLevel(textarea.value, level, key);
          level = key;
          if (statusEl.textContent === MESSAGES.level_required) setStatus(statusEl, '');
        });
      }
    }

    build();
    updateSaveButton();

    button.addEventListener('click', function (event) {
      event.preventDefault();
      open();
    });
    runBtn.addEventListener('click', function (event) {
      event.preventDefault();
      run();
    });
    copyBtn.addEventListener('click', function () { copy(); });
    saveBtn.addEventListener('click', function () { save(); });
    shorterBtn.addEventListener('click', function () { resize(-1); });
    longerBtn.addEventListener('click', function () { resize(1); });
    var closers = dialog.querySelectorAll('[data-summary-close]');
    for (var c = 0; c < closers.length; c += 1) closers[c].addEventListener('click', close);
    // Escape: הדפדפן שולח ``cancel`` וסוגר בעצמו. הסגירה עוברת דרך ``close``, כדי שסיכום שרץ יבוטל והטופס יתאפס.
    dialog.addEventListener('cancel', function (event) {
      event.preventDefault();
      close();
    });
    // לחיצה על הרקע שמאחורי החלון: היעד הוא ה-``<dialog>`` עצמו — לחיצה בתוך החלון נוחתת על ``.md-summary-panel`` או
    // על מה שבתוכו, שממלאים אותו.
    dialog.addEventListener('click', function (event) {
      if (event.target === dialog) close();
    });
    // קישור פנימי בסיכום — הערת שוליים והחזרה ממנה, תוכן עניינים — גולל אל היעד בתוך החלון, ולא דרך ניווט לעוגן: ניווט
    // היה משנה את הכתובת של העמוד ומוסיף רשומה להיסטוריה על כל לחיצה. הפוקוס עובר ליעד, כמו בכניסה לעמוד עם עוגן
    // (``restoreScrollPosition`` ב-``md_preview.html``). קישור ל-``#`` שאין לו יעד בסיכום נשאר בהתנהגות הרגילה.
    outputEl.addEventListener('click', function (event) {
      var link = event.target && event.target.closest ? event.target.closest('a[href^="#"]') : null;
      if (!link || !outputEl.contains(link)) return;
      var wanted = fragmentId(link.getAttribute('href'));
      var candidates = outputEl.querySelectorAll('[id]');
      var target = null;
      for (var i = 0; i < candidates.length && !target; i += 1) {
        if (candidates[i].id === wanted) target = candidates[i];
      }
      if (!target) return;
      event.preventDefault();
      target.scrollIntoView({ block: 'nearest' });
      target.setAttribute('tabindex', '-1');
      target.focus({ preventScroll: true });
    });

    // הכפתור מוצג רק כששני דברים קרו, כמו "שאל" (``md-ask.js``): התצוגה סיימה לרנדר (``opts.ready``), ו-
    // ``DOMContentLoaded`` — ``AgentUi`` נטען מ-``base.html`` אחרי התוכן של העמוד, ולכן האייקון נכנס רק אחריו. בלי המודול
    // — הכפתור עם טקסט. רינדור שנכשל לא מקיים את ``ready``, והכפתור נשאר מוסתר: אין מסמך לסכם.
    function reveal() {
      var agentUi = opts.agentUi || win.AgentUi || null;
      opts.agentUi = agentUi;
      if (agentUi && agentUi.SUMMARY_ICON) button.innerHTML = agentUi.SUMMARY_ICON;
      else button.textContent = 'סכם';
      button.hidden = false;
    }
    var domReady = new Promise(function (resolve) {
      if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', resolve, { once: true });
      else resolve();
    });
    Promise.all([domReady, opts.ready]).then(reveal);

    return Object.freeze({ open: open, close: close, run: run, isOpen: isOpen });
  }

  var api = Object.freeze({
    SUMMARY_DEADLINE_MS: SUMMARY_DEADLINE_MS,
    NOTE_DEADLINE_MS: NOTE_DEADLINE_MS,
    MAX_TITLE_ATTEMPTS: MAX_TITLE_ATTEMPTS,
    LEVELS: LEVELS,
    EXAMPLES: EXAMPLES,
    MESSAGES: MESSAGES,
    NOTE_MESSAGES: NOTE_MESSAGES,
    appendLine: appendLine,
    withLevel: withLevel,
    adjacentLevel: adjacentLevel,
    codeSpan: codeSpan,
    noteLinkLine: noteLinkLine,
    noteContent: noteContent,
    noteTitle: noteTitle,
    renderSummary: renderSummary,
    readJson: readJson,
    create: create,
  });

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api; // לבדיקות מ-Node
  }
  if (root) {
    root.MdSummary = api;
  }
})(typeof window !== 'undefined' ? window : null);
