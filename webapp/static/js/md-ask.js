/**
 * "שאל את המסמך" בתצוגת ה-Markdown (``md_preview.html``): הכפתור שבתיבת החיפוש שולח את הטקסט שבתיבה כשאלה למודל
 * שפה, והמקומות שהוא מחזיר מסומנים במסמך, עם גלילה וניווט ביניהם.
 *
 * **מי מקבל אותו.** פרימיום ומעלה, כשההגדרות בשרת קיימות (``_file_ask_shown`` ב-``webapp/app.py``). השרת
 * (``POST /api/file/<id>/ask``, ``services/file_ask_service.py``) קורא את הקובץ בעצמו, ממספר את השורות כמו markdown-it,
 * ומחזיר עד 5 מקומות — כל אחד טווח שורות במקור (מ-1, כולל שני הקצוות), ולפעמים ציטוט של חלק משורה.
 *
 * **Enter נשאר חיפוש מילולי** (``utils/search-submit.js``). רק לחיצה על הכפתור שולחת למודל, כי כל שאלה עולה כסף.
 * חיפוש מילולי חדש או ✕ מנקים את תוצאת השאלה, ושאלה חדשה מנקה את ההדגשות של החיפוש המילולי. ▲▼ והמונה עוברים בין
 * המקומות ("2/5"). תשובה שמגיעה אחרי שהתחילה פעולה חדשה לא מוצגת, לא גוללת ולא משנה את מצב הכפתור. **שינוי של הטקסט
 * בתיבה אינו פעולה כזו** (החלטת המשתמש מ-3.12.2026): התשובה שמוצגת נשארת, ושאלה שעוד רצה ממשיכה ומוצגת כשהיא מגיעה —
 * השאלה כבר שולמה.
 *
 * **הכפתור מוצג רק כשהתצוגה סיימה לרנדר** (``opts.ready``): עד אז היא עוד משנה את המסמך — מחליפה בלוקי Mermaid בתרשים,
 * עוטפת בלוקי קוד, ומפצלת מסמך ארוך ("טען עוד") — ומקומות שסומנו לפני כן היו נשארים על אלמנטים שכבר יצאו מהמסמך.
 *
 * **מהטווח לבלוקים** (:func:`blocksFor`). כל בלוק בתצוגה מסומן בשורות המקור שלו (``data-source-line`` /
 * ``data-source-line-end``, ``md-source-lines-plugin.js``), והמקום הוא האלמנטים שהטווח שלהם נחתך עם הטווח מהתשובה.
 * **השורות של הבלוקים הן של הטקסט שפוענח, ולא של הקובץ:** התצוגה מסירה לפני הרינדור שורות שכל מה שיש בהן הוא עוגן
 * (``MdAnchors.renderWithAnchors``), ולכן אחרי שורה כזו המספרים זזים. השרת ממספר את הקובץ, ולכן כאן מתרגמים כל בלוק
 * לשורות של הקובץ דרך אותה מפה שהתצוגה החיה מעבירה לתוסף (``lineMap`` של ``extractExplicitAnchors``, :func:`lineMapFor`).
 *
 * **הסימון.** מסגרת מקווקוות אחת סביב כל מקום — אלמנט אחד שממוקם מעל הבלוקים, והמדידה המשותפת לתצוגת הפתק בתוך
 * Claude (``utils/mark-frame.js``). **המסגרת קשורה למקום שהיא מסמנת:** היא יושבת בעוגן משלה, מיד אחרי הבלוק העליון
 * הראשון של המקום, ולכן זזה איתו, ותוכן שמעל המקום או מתחתיו לא משנה את המיקום שלה. היא נמדדת מחדש רק כשהבלוקים
 * העליונים של המקום משנים גודל, ונמדדת רק כשהם עומדים — לא באמצע אנימציה (:func:`settled`). מקום שהוא חלק מבלוק
 * קוד מקבל מסגרת סביב השורות שלו בלבד (:func:`codeLines`). כל המקומות מסומנים, והפעיל בולט: אותו קו, עבה יותר ובשקיפות מלאה. ציטוט בתוך שורה
 * מסומן ב-CSS Custom Highlight API (``CSS.highlights``) — מילוי מלא בפעיל וקו תחתון בשאר — והמסגרת מוצגת רק כשהציטוט לא
 * נמצא. דפדפן בלי ``CSS.highlights`` מקבל מסגרת, בלי שגיאה. הגוון הוא הזוג של המארקר בפתקים (``--sticky-mark-*``,
 * ``sticky-md-render.css``), והעיצוב ב-``css/md-ask.css``.
 *
 * אין ``innerHTML`` עם טקסט של משתמש: הציטוט מרונדר לתוך ``template``, שהתוכן שלו אינו חי (סקריפטים לא רצים ותמונות
 * לא נטענות), ומשם נקרא רק הטקסט.
 */
(function (root) {
  'use strict';

  /**
   * ההמתנה של הדפדפן לתשובה. ארוכה מסכום התקרות של השרת — ``FILE_DB_TIMEOUT_SECONDS`` ב-``services/user_file_read.py``
   * ו-``ASK_DEADLINE_SECONDS`` ב-``services/file_ask_service.py`` — כדי שלא תציג "לא ענה בזמן" על שאלה שהשרת עוד עונה עליה.
   * ``tests/test_file_ask_service.py`` משווה ביניהן.
   */
  var ASK_DEADLINE_MS = 75000;

  /** מכלים שלא מקבלים מסגרת בעצמם — רק מה שבתוכם. אחרת המסגרת הייתה מתנפחת על כל הרשימה או הטבלה. */
  var CONTAINER_TAGS = ['UL', 'OL', 'TABLE', 'THEAD', 'TBODY', 'BLOCKQUOTE'];

  /** השמות של שתי ההדגשות ב-``CSS.highlights`` — הפעילה והשאר (``::highlight()`` ב-``css/md-ask.css``). */
  var QUOTE_ACTIVE = 'md-ask-quote-active';
  var QUOTE_OTHER = 'md-ask-quote';

  /** כמה פיקסלים מתחת לסרגל הצמוד נוחת ראש המקום — כמו ``scroll-margin-top`` של הכותרות בתצוגה. */
  var REVEAL_GAP_PX = 8;

  /**
   * באלפיות שנייה, שני תפקידים ב-:func:`settled`: אנימציה שנשאר לה יותר מזה אינה כניסה של בלוק אלא קישוט, והמדידה לא
   * מחכה לה; וזה גם הדדליין של ההמתנה כולה — אחריו מודדים בכל מקרה. הכניסות בעמוד קצרות ממנו בהרבה: ``fadeIn`` על ``#md-content > *`` ועל ``#md-content pre`` (``md_preview.html`` —
   * ובפועל זו של ``bookmarks.css``, שנטענת אחריה באותו שם), ו-``slideDown`` על ``.details-content``
   * (``markdown-enhanced.css``).
   */
  var SETTLE_MAX_MS = 2000;

  /** כמה סבבים של המתנה לכל היותר: אנימציה שמתחילה כשהקודמת נגמרה לא מחזיקה את המדידה בלי סוף. */
  var SETTLE_ROUNDS = 4;

  var NOT_FOUND_TEXT = 'לא נמצא';
  var NOT_FOUND_DETAIL = 'לא נמצא במסמך מקום שעונה על השאלה.';
  var FAILED_TEXT = 'שגיאה';

  /** ההודעה לכל קוד שהשרת מחזיר (``NO_RETRY_CODES`` ושאר הקודים ב-``services/file_ask_service.py``), ולכשלי רשת. */
  var MESSAGES = {
    not_premium: 'השאלה למודל זמינה למשתמשי פרימיום.',
    ask_not_configured: 'השאלה למודל עוד לא הוגדרה בשרת.',
    ask_misconfigured: 'ההגדרות של השאלה למודל בשרת חלקיות או פגומות.',
    ask_needs_gevent: 'השרת לא מוגדר להריץ את השאלה למודל עם תקרת זמן.',
    file_not_found: 'הקובץ לא נמצא. ייתכן שנמחק.',
    file_too_large: 'המסמך גדול מדי לשאלה למודל.',
    invalid_question: 'השאלה לא תקינה.',
    empty_question: 'כתבו שאלה בתיבת החיפוש.',
    question_too_long: 'השאלה ארוכה מדי. קצרו אותה ונסו שוב.',
    json_required: 'הבקשה לא תקינה.',
    invalid_json: 'הבקשה לא תקינה.',
    database_unavailable: 'המסד לא זמין כרגע. נסו שוב בעוד רגע.',
    database_timeout: 'קריאת הקובץ מהמסד לקחה יותר מדי זמן. נסו שוב.',
    ask_timeout: 'המודל לא ענה בזמן. נסו שוב.',
    ask_quota: 'יותר מדי שאלות למודל בזמן קצר. נסו שוב בעוד דקה.',
    ask_failed: 'הקריאה למודל נכשלה. נסו שוב.',
    ask_bad_answer: 'המודל ענה בצורה לא צפויה. נסו שוב.',
    http_429: 'הגעתם למגבלת הבקשות. נסו שוב מאוחר יותר.',
    timeout: 'השאלה לא הסתיימה בזמן. נסו שוב.',
    network: 'אין חיבור לשרת. בדקו את החיבור ונסו שוב.',
  };

  // ------------------------------------------------------------------------------------------------
  // שורות: מהבלוקים בתצוגה לשורות של הקובץ
  // ------------------------------------------------------------------------------------------------

  /**
   * המפה משורה בטקסט שפוענח (0-based) לשורה בקובץ (0-based), או ``null`` כששום שורה לא הוסרה ואין מה לתרגם.
   *
   * ``extractExplicitAnchors`` הוא החילוץ שהתצוגה הריצה לפני הרינדור (``renderWithAnchors``, בלי אפשרויות — כמו
   * בתצוגה), על אותו טקסט. הוא רץ כאן על הטקסט אחרי הנרמול של סופי השורות של markdown-it (``\r\n`` ו-``\r`` בודד ←
   * ``\n``), כי במספור הזה גם הבלוקים וגם השרת סופרים. ``md_preview.html`` מרנדר את אותו טקסט מנורמל (``MD_TEXT_LF``),
   * ולכן החילוץ כאן והחילוץ של התצוגה מסירים אותן שורות גם במסמך עם ``\r`` בודד. הנרמול כאן נשאר בשביל מי שמעביר
   * טקסט גולמי, והוא לא משנה טקסט שכבר נורמל.
   */
  function lineMapFor(text, anchors) {
    if (!anchors || typeof anchors.extractExplicitAnchors !== 'function') return null;
    var normalized = String(text == null ? '' : text).replace(/\r\n?/g, '\n');
    var map = anchors.extractExplicitAnchors(normalized).lineMap;
    return Array.isArray(map) ? map : null;
  }

  /**
   * הטווח של בלוק בשורות של הקובץ: ``{start, end}``, 0-based, ``end`` בלעדי — או ``null`` כשאין לו סימון שאפשר לתרגם.
   * בלוק בלי ``data-source-line-end`` הוא שורה אחת, כמו ב"העתק כמארקדאון". התרגום כמו ``sourceLine`` /
   * ``sourceLineEnd`` של התוסף: ההתחלה היא השורה בקובץ של השורה הראשונה, והסוף — השורה שאחרי השורה בקובץ של האחרונה.
   */
  function rawRange(el, lineMap) {
    var start = parseInt(el.getAttribute('data-source-line'), 10);
    if (!isFinite(start) || start < 0) return null;
    var end = parseInt(el.getAttribute('data-source-line-end'), 10);
    if (!isFinite(end) || end <= start) end = start + 1;
    if (!lineMap) return { start: start, end: end };
    var first = lineMap[start];
    var last = lineMap[end - 1];
    if (typeof first !== 'number' || typeof last !== 'number') return null;
    return { start: first, end: last + 1 };
  }

  function overlaps(range, from, to) {
    return range.start < to && from < range.end;
  }

  /**
   * השורות של ``el`` שאינן של אף בלוק מסומן שבתוכו — הטקסט של פריט ברשימה צפופה, שיושב ישירות ב-``li`` ולא בפסקה
   * מסומנת משלו, לפני תת-הרשימה. רשימה של ``{start, end}``.
   */
  function ownSegments(el, range, lineMap) {
    var covered = [];
    var inner = el.querySelectorAll('[data-source-line]');
    for (var i = 0; i < inner.length; i += 1) {
      var r = rawRange(inner[i], lineMap);
      if (r) covered.push(r);
    }
    covered.sort(function (a, b) { return a.start - b.start; });
    var segments = [];
    var cursor = range.start;
    for (var k = 0; k < covered.length && cursor < range.end; k += 1) {
      if (covered[k].start > cursor) segments.push({ start: cursor, end: Math.min(covered[k].start, range.end) });
      if (covered[k].end > cursor) cursor = covered[k].end;
    }
    if (cursor < range.end) segments.push({ start: cursor, end: range.end });
    return segments;
  }

  /** האם ``el`` הוא הבלוק המסומן של בלוק קוד: ``<code>`` בתוך ``<pre>`` (גדרות), או ``<pre>`` (בלוק מוזח). */
  function isFenceCode(el) {
    return el.tagName === 'CODE' && !!el.parentElement && el.parentElement.tagName === 'PRE';
  }

  /** האלמנט שמחזיק את הטקסט של בלוק קוד — ה-``<code>``, גם כשהסימון יושב על ה-``<pre>`` (בלוק מוזח). */
  function codeTextHost(el) {
    if (isFenceCode(el)) return el;
    return el.querySelector('code') || el;
  }

  /**
   * לבלוק קוד: השורות בתוכן שלו שהמקום מכסה, ``{first, last}`` — מ-0, ספירה של שורות בטקסט של ה-``<code>`` — או
   * ``null``, ואז הבלוק כולו הוא המקום: כשהמקום מכסה את כל התוכן, כשהוא מכסה רק שורת גדר, או כש-``el`` אינו בלוק קוד.
   *
   * התוכן מתחיל כמו ב-:func:`sourceLineAt`: בבלוק עם גדרות שורה אחרי הגדר הפותחת, ובבלוק מוזח בשורה הראשונה שלו.
   * מספר השורות נספר בטקסט עצמו — ה-``\n`` האחרון סוגר את השורה האחרונה ואינו פותח שורה. כל שורה מתורגמת לשורות של
   * הקובץ דרך ``lineMap``, כמו ב-:func:`rawRange`.
   */
  function codeLines(el, lineMap, from, to) {
    var fence = isFenceCode(el);
    if (!fence && el.tagName !== 'PRE') return null;
    var text = codeTextHost(el).textContent || '';
    var count = text.split('\n').length - (text.charAt(text.length - 1) === '\n' ? 1 : 0);
    var first = parseInt(el.getAttribute('data-source-line'), 10) + (fence ? 1 : 0);
    var lo = -1;
    var hi = -1;
    for (var i = 0; i < count; i += 1) {
      var line = lineMap ? lineMap[first + i] : first + i;
      if (typeof line !== 'number' || line < from || line >= to) continue;
      if (lo === -1) lo = i;
      hi = i;
    }
    if (lo === -1 || (lo === 0 && hi === count - 1)) return null;
    return { first: lo, last: hi };
  }

  /**
   * הבלוקים של מקום — ``location`` הוא ``{start, end}`` מהשרת, מ-1 וכולל — כ-``[{el, own, lines}]`` בסדר המסמך.
   *
   * - **מכל לא נכנס** (``CONTAINER_TAGS``): רשימה, טבלה, ``thead`` / ``tbody`` וציטוט — רק מה שבתוכם.
   * - **בלוק שיש בתוכו בלוקים מסומנים** — פריט ברשימה עם תת-רשימה, או עם פסקאות — נכנס רק כשהטווח נחתך עם השורות שלו
   *   עצמו (:func:`ownSegments`), ואז ``own`` אמת: הוא נמדד רק עד תחילת הבלוק המסומן הראשון שבתוכו. הבלוקים שבתוכו
   *   נכנסים בעצמם, כל אחד לפי השורות שלו. כך פריט שהטווח הוא רק שורת הטקסט שלו מקבל מסגרת סביב השורה הזו, ולא סביב
   *   תת-הרשימה שלו; ופריט שהטווח הוא רק תת-פריט שלו — לא נכנס. כלל פשוט של "לזרוק כל אלמנט שיש לו צאצא תואם" היה
   *   זורק את הפריט ומשאיר רק את תת-הרשימה — כלומר מאבד את שורת הטקסט שלו.
   * - **בלוק קוד שהמקום מכסה רק חלק מהתוכן שלו** — ``lines`` הן השורות האלה (:func:`codeLines`), והמסגרת סביבן בלבד.
   *   בכל בלוק אחר ``lines`` הוא ``null``.
   * - **מקום שאף בלוק לא נחתך איתו** (שורה ריקה, שורה שכולה עוגן) — רשימה ריקה.
   */
  function blocksFor(container, location, lineMap) {
    var from = location.start - 1;
    var to = location.end;
    var picked = [];
    var all = container.querySelectorAll('[data-source-line]');
    for (var i = 0; i < all.length; i += 1) {
      var el = all[i];
      if (CONTAINER_TAGS.indexOf(el.tagName) !== -1) continue;
      var range = rawRange(el, lineMap);
      if (!range || !overlaps(range, from, to)) continue;
      if (!el.querySelector('[data-source-line]')) {
        picked.push({ el: el, own: false, lines: codeLines(el, lineMap, from, to) });
        continue;
      }
      var segments = ownSegments(el, range, lineMap);
      for (var s = 0; s < segments.length; s += 1) {
        if (overlaps(segments[s], from, to)) {
          picked.push({ el: el, own: true, lines: null });
          break;
        }
      }
    }
    return picked;
  }

  /**
   * ה-``Range`` של השורות ``lines`` (``{first, last}``, מ-0) בטקסט של ``host``: מתחילת השורה הראשונה ועד אחרי ה-``\n``
   * שסוגר את האחרונה — או עד סוף הטקסט, בשורה האחרונה של הבלוק. ה-``\n`` נכלל בכוונה: לשורה ריקה אין תו אחר, והמלבן
   * של ה-``\n`` יושב על השורה שהוא סוגר (נבדק בכרומיום, ``white-space: pre``), כך ששורה ריקה בתוך הטווח נמדדת גם היא.
   */
  function lineRange(host, lines, doc) {
    var range = doc.createRange();
    range.setStart(host, 0);
    range.setEnd(host, host.childNodes.length);
    var walker = doc.createTreeWalker(host, 4); // ``NodeFilter.SHOW_TEXT``
    var line = 0;
    for (var node = walker.nextNode(); node; node = walker.nextNode()) {
      var data = node.data;
      for (var k = data.indexOf('\n'); k !== -1; k = data.indexOf('\n', k + 1)) {
        line += 1;
        if (line === lines.first) range.setStart(node, k + 1);
        if (line === lines.last + 1) {
          range.setEnd(node, k + 1);
          return range;
        }
      }
    }
    return range;
  }

  /**
   * המלבן של בלוק, למדידה של המסגרת — או ``null`` כשהוא אינו מצויר (``isRendered``). בלוק קוד נמדד ב-``<pre>``: את
   * הסימון markdown-it כותב על ה-``<code>`` שבתוכו (``fence``), ומדידה שלו הייתה מכניסה את המסגרת לתוך הריפוד של
   * הבלוק. בלוק קוד עם ``lines`` נמדד רק בשורות האלה (:func:`lineRange`) — המלבנים של הטקסט שלהן, מהעליון עד התחתון.
   * פריט ``own`` נמדד מראשו ועד תחילת הבלוק המסומן הראשון שבתוכו.
   */
  function boxOf(item, isRendered) {
    var el = item.el;
    var target = isFenceCode(el) ? el.parentElement : el;
    if (!isRendered(target)) return null;
    var box = target.getBoundingClientRect();
    if (item.lines) {
      var rects = lineRange(codeTextHost(el), item.lines, el.ownerDocument).getClientRects();
      var top = Infinity;
      var bottom = -Infinity;
      for (var i = 0; i < rects.length; i += 1) {
        if (!(rects[i].bottom > rects[i].top)) continue;
        if (rects[i].top < top) top = rects[i].top;
        if (rects[i].bottom > bottom) bottom = rects[i].bottom;
      }
      // בלי אף מלבן של טקסט — שורות שאינן מצוירות בתוך בלוק שכן מצויר; לא קורה בטקסט רגיל — הבלוק כולו.
      return bottom > top ? { top: top, bottom: bottom } : box;
    }
    if (!item.own) return box;
    var first = el.querySelector('[data-source-line]');
    if (!first || !isRendered(first)) return box;
    return { top: box.top, bottom: Math.max(box.top, first.getBoundingClientRect().top) };
  }

  /**
   * הבלוקים העליונים מתוך ``picked`` — בלי בלוק שיושב בתוך בלוק אחר מהרשימה — לחיפוש של הציטוט. לכל בלוק עולים
   * בשרשרת ההורים שלו עד ``root`` ובודקים מול קבוצה של הבלוקים שנבחרו: העבודה היא כמספר הבלוקים כפול העומק, ולא כריבוע
   * מספר הבלוקים — מקום על רשימה ארוכה בוחר מאות פריטים. נקרא רק למקום שיש לו ציטוט.
   */
  function topmost(picked, root) {
    var chosen = new Set();
    for (var i = 0; i < picked.length; i += 1) chosen.add(picked[i].el);
    var out = [];
    for (var k = 0; k < picked.length; k += 1) {
      var inside = false;
      for (var el = picked[k].el.parentElement; el && el !== root && !inside; el = el.parentElement) {
        inside = chosen.has(el);
      }
      if (!inside) out.push(picked[k].el);
    }
    return out;
  }

  /**
   * הבלוקים העליונים של מקום — הילדים הישירים של ``root`` שמכילים את הבלוקים שלו — בלי כפילויות, בסדר המסמך. הם
   * ה"מקום עצמו" מבחינת המדידה: המסגרת יושבת בעוגן אחרי הראשון שבהם, ונמדדת מחדש כשאחד מהם משנה גודל.
   */
  function topLevelBlocks(picked, root) {
    var out = [];
    for (var i = 0; i < picked.length; i += 1) {
      var el = picked[i].el;
      while (el && el.parentElement !== root) el = el.parentElement;
      if (el && out.indexOf(el) === -1) out.push(el);
    }
    return out;
  }

  /** התכונות שמזיזות או מקטינות מלבן מצויר בלי לשנות את הפריסה — ולכן בלי שום אירוע של שינוי גודל. */
  var MOVING_PROPERTIES = ['transform', 'translate', 'scale', 'rotate'];

  /** האם האנימציה ``a`` מנפישה אחת מ-:data:`MOVING_PROPERTIES` (גם ``CSSAnimation`` וגם ``CSSTransition``). */
  function movesBoxes(a) {
    if (typeof a.effect.getKeyframes !== 'function') return false;
    var frames = a.effect.getKeyframes();
    for (var i = 0; i < frames.length; i += 1) {
      for (var p = 0; p < MOVING_PROPERTIES.length; p += 1) {
        if (Object.prototype.hasOwnProperty.call(frames[i], MOVING_PROPERTIES[p])) return true;
      }
    }
    return false;
  }

  /**
   * האנימציות שעוד רצות ומזיזות את ``blocks`` כמו שהם מצוירים (:func:`movesBoxes`): על הבלוקים ועל כל מה שבתוכם, ועל
   * ``root`` ועל כל ההורים שלו — ``getBoundingClientRect`` כולל ``transform`` של כל אחד מהם. "כל מה שבתוכם" הוא
   * ``subtree`` של ``Element.getAnimations`` (MDN: *"causes animations that target descendants of Element to be returned
   * as well"*; ל-``Document.getAnimations`` אין אפשרויות), והוא הכרחי: מה שנמדד הוא לרוב צאצא של הבלוק העליון — פריט
   * ברשימה, שורה בטבלה, ``<pre>`` בתוך העטיפה של בלוק קוד. בלעדיו הטסט של תת-פריט שזז נופל. רק כאלה שנגמרות בתוך
   * :data:`SETTLE_MAX_MS`. אנימציה של גודל (גובה, ריפוד) לא צריכה המתנה: היא משנה את הבלוק בכל פריים, וכל שינוי כזה
   * מודד שוב (``ResizeObserver``), גם האחרון. ואנימציה של צבע לא מזיזה כלום.
   */
  function runningAnimations(blocks, root) {
    var out = [];
    function take(animations) {
      for (var i = 0; i < animations.length; i += 1) {
        var a = animations[i];
        if (a.playState !== 'running' || !a.effect || typeof a.effect.getComputedTiming !== 'function') continue;
        if (!movesBoxes(a)) continue;
        var timing = a.effect.getComputedTiming();
        var left = timing.endTime - (timing.localTime || 0);
        if (isFinite(left) && left > 0 && left <= SETTLE_MAX_MS) out.push(a);
      }
    }
    for (var b = 0; b < blocks.length; b += 1) take(blocks[b].getAnimations({ subtree: true }));
    for (var el = root; el; el = el.parentElement) take(el.getAnimations());
    return out;
  }

  /**
   * הבטחה שמתקיימת כש-``blocks`` עומדים: אין עליהם, בתוכם או מעליהם אנימציה שעוד רצה (:func:`runningAnimations`).
   *
   * **למה מחכים.** ``getBoundingClientRect`` מחזיר את המלבן כמו שהוא מצויר עכשיו, כולל ``transform``. בלוק שנכנס
   * למסמך — החלק השני של מסמך ארוך ("טען עוד"), תוכן של בלוק מתקפל שנפתח — נכנס באנימציה (``fadeIn``, ``slideDown``),
   * ומדידה באמצע שלה נותנת מלבן מוקטן או מוזז. ו-``transform`` אינו משנה גודל, ולכן כשהאנימציה נגמרת אין שום אירוע של
   * שינוי גודל שיתקן את המסגרת: נמדד בתצוגה, על בלוק קוד בחלק שנטען, מסגרת נמוכה ב-11.5 פיקסלים וקצרה ב-33 — עד
   * שעברו למקום אחר וחזרו. ההמתנה היא ל-``finished`` של כל אנימציה, ולא לטיימר: היא נגמרת בדיוק כשהתנועה נגמרת.
   *
   * **מה מגביל את ההמתנה — דדליין על ההמתנה כולה:** :data:`SETTLE_MAX_MS` מהרגע שהיא התחילה, ואז מודדים בכל מקרה.
   * ``finished`` לבדו אינו גבול: אנימציה שרצה כשבדקנו ונעצרה בזמן ההמתנה (``pause()``, ``animation-play-state:
   * paused``, ``playbackRate`` אפס) לא מקיימת אותו לעולם, ועד שהדדליין נוסף המסגרת נשארה אז מוסתרת והמקום לא נגלל —
   * לתמיד. הדדליין אינו מנגנון המדידה: בדרך הרגילה ההמתנה נגמרת כשהתנועה נגמרת, הרבה לפניו. בנוסף, אנימציה ארוכה
   * מ-:data:`SETTLE_MAX_MS` (או אינסופית) לא נכנסת להמתנה בכלל, ו-:data:`SETTLE_ROUNDS` מגביל כמה פעמים בודקים שוב.
   * דפדפן בלי ``getAnimations`` — הכרעה סטטית על יכולת — מודד מיד.
   */
  function settled(blocks, root) {
    if (typeof root.getAnimations !== 'function') return Promise.resolve();
    var win = root.ownerDocument.defaultView;
    return new Promise(function (resolve) {
      var done = false;
      var deadline = win.setTimeout(finish, SETTLE_MAX_MS);
      var rounds = 0;
      function finish() {
        if (done) return;
        done = true;
        win.clearTimeout(deadline);
        resolve();
      }
      function next() {
        if (done) return;
        var running = runningAnimations(blocks, root);
        if (!running.length || rounds >= SETTLE_ROUNDS) {
          finish();
          return;
        }
        rounds += 1;
        Promise.all(running.map(function (a) {
          // ``finished`` נדחית כשהאנימציה בוטלה — אלמנט שיצא מהמסמך או שהאנימציה שלו הוחלפה. מבחינת המדידה זה בדיוק
          // "נגמרה": אין יותר תנועה לחכות לה, ואין כאן כשל לדווח עליו.
          return a.finished.catch(function () { return null; });
        })).then(next);
      }
      Promise.resolve().then(next);
    });
  }

  /**
   * פותח כל ``<details>`` סגור שמסתיר את ``node`` — מההורה שלו ועד ``root`` — חוץ מבלוק ש-``node`` יושב ב-``summary``
   * שלו, שהכותרת שלו גלויה גם כשהוא סגור. בתצוגה הבלוקים המתקפלים הם ``<details>`` רגיל, משלושה מקורות (``::: details``,
   * ``???``, והקיפול של האדמין), ולכן הכלל כאן ולא ``openDetailsAround`` של מנוע הפתקים, שקשור לבלוק שהמנוע בונה.
   */
  function openDetailsAround(node, root) {
    for (var el = node.parentElement; el && el !== root; el = el.parentElement) {
      if (el.tagName !== 'DETAILS' || el.open) continue;
      var summary = el.querySelector(':scope > summary');
      if (summary && summary.contains(node)) continue;
      el.open = true;
    }
  }

  // ------------------------------------------------------------------------------------------------
  // הציטוט
  // ------------------------------------------------------------------------------------------------

  /** האם יש CSS Custom Highlight API. הכרעה סטטית על יכולת — הדפדפן שבתוך טלגרם, למשל, עלול להיות בלעדיו. */
  function highlightsSupported(win) {
    return !!(win.CSS && win.CSS.highlights && typeof win.Highlight === 'function');
  }

  /**
   * הטקסט שהציטוט מציג: מרונדר באותו מופע ``md`` של העמוד, כך שסימני Markdown שהמודל העתיק — הדגשה, קוד, קישור — לא
   * מפריעים. לא מסירים סימנים בעצמנו: הסרה של ``_`` הייתה שוברת מזהים כמו ``FILE_ASK_MODEL``.
   */
  function renderedText(quote, md, doc) {
    if (!md || typeof md.render !== 'function') return '';
    var tpl = doc.createElement('template');
    tpl.innerHTML = md.render(quote);
    return (tpl.content.textContent || '').trim();
  }

  /**
   * השורה בקובץ (מ-0) של נקודה בתצוגה — ``node`` ו-``offset`` כמו בתחילת ``Range`` — או ``null`` כשאי אפשר לדעת.
   *
   * הבלוק המסומן הקרוב שמכיל את הנקודה נותן את השורה הראשונה שלו, ומעברי השורה בבלוק לפני הנקודה נותנים כמה שורות
   * אחריה. **בבלוק קוד** — מספר ה-``\n`` בטקסט: התוכן הוא שורות המקור כמו שהן. בבלוק עם גדרות (``fence``) הסימון יושב
   * על ה-``<code>``, והשורה הראשונה שלו היא שורת הגדר הפותחת, ולכן התוכן מתחיל שורה אחריה. בבלוק מוזח (``code_block``,
   * ארבעה רווחים) הסימון יושב על ה-``<pre>``, ואין שורת גדר: התוכן מתחיל בשורה הראשונה שלו (נבדק ב-14.1.0 עם
   * ``md-source-lines-plugin.js``). הכותרת והכפתור שמעל הבלוק (``md-code-blocks.js``) יושבים מחוץ ל-``<pre>``.
   * **בכל בלוק אחר** — מספר ה-``<br>``: התצוגה מרנדרת עם ``breaks: true``, ולכן כל מעבר שורה
   * בתוך טקסט הוא ``<br>``. לא ה-``\n`` שבטקסט — markdown-it כותב ``\n`` גם בין תאים בשורת טבלה ולפני תת-רשימה, בלי
   * מעבר שורה במקור (נבדק ב-14.1.0). השורה מתורגמת לשורות של הקובץ דרך ``lineMap``, כמו ב-:func:`rawRange`.
   */
  function sourceLineAt(node, offset, container, lineMap) {
    var start = node.nodeType === 1 ? node : node.parentElement;
    var el = start && start.closest('[data-source-line]');
    if (!el || !container.contains(el)) return null;
    var first = parseInt(el.getAttribute('data-source-line'), 10);
    if (!isFinite(first) || first < 0) return null;
    var before = el.ownerDocument.createRange();
    before.setStart(el, 0);
    before.setEnd(node, offset);
    var fence = el.tagName === 'CODE' && el.parentElement && el.parentElement.tagName === 'PRE';
    var line;
    if (fence || el.tagName === 'PRE') {
      line = first + (fence ? 1 : 0) + (before.toString().match(/\n/g) || []).length;
    } else {
      line = first + before.cloneContents().querySelectorAll('br').length;
    }
    if (!lineMap) return line;
    return typeof lineMap[line] === 'number' ? lineMap[line] : null;
  }

  /**
   * ה-``Range`` של הציטוט בשורות של המקום, או ``null``. קודם הטקסט המרונדר, ואחריו הציטוט כמו שהוא — בבלוק קוד סימני
   * המארקדאון הם טקסט, והרינדור היה הופך אותם לעיצוב. ההתאמה היא של ``TextHighlight.rangesWithin``: אותם רצפים ואותם
   * כללים כמו החיפוש המילולי, כולל ציטוט שחוצה ``<code>``, ``<strong>`` או ``<bdi>``.
   *
   * **רק הופעה שמתחילה בשורות של המקום** (:func:`sourceLineAt`): בלוק אחד יכול לכסות הרבה שורות — בלוק קוד שלם הוא
   * ``<code>`` אחד — ואותה מחרוזת יכולה להופיע בו גם בשורה אחרת, כמו ``npm ci`` בהערה ובפקודה. הופעה מחוץ לשורות
   * אינה הציטוט, ובלי הופעה בתוכן המקום מסומן במסגרת. כשיש כמה הופעות בשורות — הראשונה.
   */
  function findQuote(quote, roots, highlighter, md, doc, location, container, lineMap) {
    var from = location.start - 1;
    var to = location.end - 1;
    var candidates = [renderedText(quote, md, doc), quote];
    for (var c = 0; c < candidates.length; c += 1) {
      if (!candidates[c] || (c > 0 && candidates[c] === candidates[0])) continue;
      for (var r = 0; r < roots.length; r += 1) {
        var ranges = highlighter.rangesWithin(roots[r], candidates[c]);
        for (var k = 0; k < ranges.length; k += 1) {
          var line = sourceLineAt(ranges[k].startContainer, ranges[k].startOffset, container, lineMap);
          if (line !== null && line >= from && line <= to) return ranges[k];
        }
      }
    }
    return null;
  }

  // ------------------------------------------------------------------------------------------------
  // הבקר
  // ------------------------------------------------------------------------------------------------

  /**
   * מחבר את הכפתור. ``opts``:
   *
   * - ``win``, ``container`` (``#md-content``), ``md`` (מופע markdown-it של העמוד), ``mdText`` (הטקסט שרונדר).
   * - ``anchors`` (``MdAnchors``), ``highlighter`` (``TextHighlight``), ``markFrame`` (``MarkFrame``), ``agentUi``
   *   (``AgentUi``, יכול להיות ``null``).
   * - ``button``, ``input``, ``countEl``, ``statusEl``, ``toolbar`` (הסרגל שנצמד בזמן חיפוש), ``url``.
   * - ``loadAll`` — טוען את מה שהתצוגה עוד לא הכניסה (מסמך ארוך נטען בחלקים, "טען עוד"); ``onBeforeAsk`` — מנקה את
   *   החיפוש המילולי לפני שאלה.
   * - ``ready`` — הבטחה שמתקיימת כשהתצוגה סיימה לרנדר; הכפתור מוצג רק אחריה. בלעדיה — מיד כשהעמוד נטען.
   *
   * מחזיר ``{hasResults, step, cancel, ask}`` — ``md_preview.html`` מחבר אליהם את ▲▼, את ✕ ואת אנטר.
   */
  function create(opts) {
    var win = opts.win;
    var doc = win.document;
    var container = opts.container;
    var button = opts.button;
    var input = opts.input;
    var countEl = opts.countEl;
    var statusEl = opts.statusEl;
    var highlighter = opts.highlighter;
    var markFrame = opts.markFrame;
    var fetchImpl = opts.fetchImpl || win.fetch.bind(win);

    var seq = 0;
    var pending = null;
    var shown = false; // יש על המסך משהו של השאלה: ריצה, תוצאה, או הודעה
    var results = null; // {items: [{loc, picked, blocks, range, anchor, frame}], active}
    var observer = null;
    var lineMap;
    var lineMapReady = false;

    function isRendered(el) { return highlighter.isRendered(el); }

    function setRunning(running) {
      if (running) button.setAttribute('aria-disabled', 'true');
      else button.removeAttribute('aria-disabled');
      button.classList.toggle('is-running', running);
      button.setAttribute('aria-busy', running ? 'true' : 'false');
      // המחלקה שמדליקה את התנועה, מאותו מודול שבונה את התוכן שלה (``AgentUi.THINKING_CLASS``). בלי המודול אין תוכן כזה.
      if (opts.agentUi) countEl.classList.toggle(opts.agentUi.THINKING_CLASS, running);
      if (running) {
        // ``thinkingHtml`` הוא תוכן קבוע של הקוד ("מחפש" ונקודות), ולא טקסט של משתמש.
        if (opts.agentUi) countEl.innerHTML = opts.agentUi.thinkingHtml('מחפש');
        else countEl.textContent = 'מחפש…';
      } else if (countEl.querySelector('.agent-thinking-label')) {
        countEl.textContent = '';
      }
    }

    function showStatus(text) {
      statusEl.textContent = text || '';
      statusEl.hidden = !text;
    }

    function paintQuotes() {
      if (!highlightsSupported(win)) return;
      var active = [];
      var other = [];
      if (results) {
        for (var i = 0; i < results.items.length; i += 1) {
          var range = results.items[i].range;
          if (range) (i === results.active ? active : other).push(range);
        }
      }
      if (active.length) win.CSS.highlights.set(QUOTE_ACTIVE, new win.Highlight(active[0]));
      else win.CSS.highlights.delete(QUOTE_ACTIVE);
      if (other.length) {
        var rest = new win.Highlight();
        for (var k = 0; k < other.length; k += 1) rest.add(other[k]);
        win.CSS.highlights.set(QUOTE_OTHER, rest);
      } else {
        win.CSS.highlights.delete(QUOTE_OTHER);
      }
    }

    /**
     * המיקום והגובה של המסגרת של ``item``, ביחס לעוגן שלה — עכשיו, בלי לחכות. מקום שאף בלוק שלו אינו מצויר (בתוך
     * בלוק מתקפל סגור) — המסגרת מוסתרת, והיא חוזרת כשהבלוק נפתח: הבלוק העליון משנה גודל, והמסגרת נמדדת שוב.
     */
    function placeFrame(item) {
      var box = markFrame.span(item.picked, item.anchor, function (row) { return boxOf(row, isRendered); });
      item.frame.hidden = !box;
      if (box) {
        item.frame.style.setProperty('--md-ask-frame-top', box.top + 'px');
        item.frame.style.setProperty('--md-ask-frame-height', box.height + 'px');
      }
    }

    /**
     * מודד את המסגרת של ``item`` כשהבלוקים העליונים שלה עומדים (:func:`settled`). מחזיר הבטחה שמתקיימת ב-``true``
     * כשהמדידה קרתה על התשובה שעוד מוצגת, וב-``false`` כשבינתיים התחילה פעולה אחרת — אז אין מה לגעת בו.
     */
    function measure(item) {
      var mine = results;
      return settled(item.blocks, container).then(function () {
        if (results !== mine) return false;
        if (item.frame) placeFrame(item);
        return true;
      });
    }

    function clearMarks() {
      if (observer) observer.disconnect();
      observer = null;
      if (results) {
        for (var i = 0; i < results.items.length; i += 1) {
          var anchor = results.items[i].anchor;
          if (anchor && anchor.parentNode) anchor.parentNode.removeChild(anchor);
        }
      }
      results = null;
      paintQuotes();
    }

    /** מוריד מהמסך את כל מה שהשאלה הציגה — רק כשהיא הציגה משהו, כדי לא למחוק מונה של חיפוש מילולי. */
    function clearShown() {
      clearMarks();
      if (!shown) return;
      shown = false;
      setRunning(false);
      countEl.textContent = '';
      showStatus('');
    }

    function cancel() {
      seq += 1;
      if (pending) {
        pending.controller.abort();
        win.clearTimeout(pending.timer);
        pending = null;
      }
      clearShown();
    }

    function hasResults() {
      return !!results && results.items.length > 0;
    }

    function revealInset() {
      var toolbar = opts.toolbar;
      var sticky = toolbar && win.getComputedStyle(toolbar).position === 'sticky';
      return (sticky ? toolbar.offsetHeight : 0) + REVEAL_GAP_PX;
    }

    /**
     * המקום ה-``index`` נעשה הפעיל: הבלוקים המתקפלים שמסתירים אותו נפתחים, המונה והסימון מתעדכנים מיד, והמסגרת שלו
     * נמדדת — ורק אחרי המדידה (שמחכה שהבלוקים יעמדו, :func:`settled`) הוא נגלל אל ראש השטח הגלוי.
     */
    function activate(index, reveal) {
      var mine = results;
      mine.active = index;
      var item = mine.items[index];
      for (var i = 0; i < item.picked.length; i += 1) openDetailsAround(item.picked[i].el, container);
      for (var k = 0; k < mine.items.length; k += 1) {
        if (mine.items[k].frame) mine.items[k].frame.classList.toggle('is-active', k === index);
      }
      paintQuotes();
      countEl.textContent = (index + 1) + '/' + mine.items.length;
      measure(item).then(function (current) {
        if (!current || !reveal || mine.active !== index) return;
        var target = item.range || (item.frame && !item.frame.hidden ? item.frame : null);
        if (!target) return;
        var reduce = win.matchMedia && win.matchMedia('(prefers-reduced-motion: reduce)').matches;
        markFrame.revealTop(target, null, revealInset(), reduce ? 'auto' : 'smooth');
      });
    }

    function step(direction) {
      if (!hasResults()) return;
      var n = results.items.length;
      activate((results.active + direction + n) % n, true);
    }

    function showFailure(code, data) {
      var message = MESSAGES[code] || ('השאלה נכשלה (' + code + ').');
      if (code === 'file_too_large' && data && typeof data.max_bytes === 'number' && win.SizeFormat) {
        message = 'המסמך גדול מדי לשאלה למודל: עד ' + win.SizeFormat.formatFileSize(data.max_bytes) + '.';
      }
      countEl.textContent = FAILED_TEXT;
      showStatus(message);
    }

    function showNotFound() {
      countEl.textContent = NOT_FOUND_TEXT;
      showStatus(NOT_FOUND_DETAIL);
    }

    function present(locations) {
      if (typeof opts.loadAll === 'function') opts.loadAll();
      if (!lineMapReady) {
        lineMap = lineMapFor(opts.mdText, opts.anchors);
        lineMapReady = true;
      }
      var items = [];
      for (var i = 0; i < locations.length; i += 1) {
        var loc = locations[i];
        if (!loc || typeof loc.start !== 'number' || typeof loc.end !== 'number') continue;
        var picked = blocksFor(container, loc, lineMap);
        if (!picked.length) continue;
        items.push({ loc: loc, picked: picked, blocks: topLevelBlocks(picked, container), range: null,
          anchor: null, frame: null });
      }
      if (!items.length) {
        showNotFound();
        return;
      }
      var canHighlight = highlightsSupported(win);
      var byBlock = new Map(); // בלוק עליון ← המקומות שהמסגרת שלהם נמדדת לפיו
      for (var k = 0; k < items.length; k += 1) {
        var item = items[k];
        if (canHighlight && typeof item.loc.quote === 'string' && item.loc.quote) {
          item.range = findQuote(item.loc.quote, topmost(item.picked, container), highlighter, opts.md, doc,
            item.loc, container, lineMap);
        }
        if (item.range) continue;
        // **העוגן של המסגרת יושב מיד אחרי הבלוק העליון הראשון של המקום** — ילד של ``#md-content`` בגובה אפס (``md-ask.css``).
        // המסגרת ממוקמת ממנו, ולכן תוכן שמעל המקום מזיז את המקום ואת העוגן יחד, ותוכן שמתחתיו לא מזיז אף אחד מהם.
        // אחרי הבלוק ולא לפניו: עוגן לפני הבלוק הראשון במסמך היה תופס את ``#md-content > :first-child``
        // (``md-content-layout.css``), והכותרת הראשונה הייתה מקבלת שוב את המרווח העליון שלה.
        item.anchor = doc.createElement('div');
        item.anchor.className = 'md-ask-anchor';
        item.anchor.setAttribute('aria-hidden', 'true');
        container.insertBefore(item.anchor, item.blocks[0].nextSibling);
        item.frame = doc.createElement('div');
        item.frame.className = 'md-ask-frame';
        // מוסתרת עד המדידה הראשונה (``placeFrame``): בלעדיה המסגרת הייתה מצוירת בגובה אפס על העוגן.
        item.frame.hidden = true;
        // המקום שהמסגרת מסמנת, כמו במונה (מ-0). הסדר של המסגרות במסמך הוא סדר העוגנים — סדר המסמך — ולא סדר המקומות.
        item.frame.setAttribute('data-location', String(k));
        item.anchor.appendChild(item.frame);
        for (var b = 0; b < item.blocks.length; b += 1) {
          var due = byBlock.get(item.blocks[b]) || [];
          due.push(item);
          byBlock.set(item.blocks[b], due);
        }
      }
      results = { items: items, active: 0 };
      showStatus('');
      // כל מסגרת נמדדת כאן פעם אחת, כשהבלוקים שלה עומדים. **ומודדים שוב רק כשאחד הבלוקים העליונים של המקום משנה
      // גודל** — בלוק מתקפל שנפתח בתוכו, רוחב אחר, תמונה או דיאגרמה שנטענה בתוכו. ההודעה הראשונה של ``ResizeObserver``
      // מגיעה רק בפריים הבא, ולכן היא לא המדידה הראשונה. הכרעה סטטית על היעדר יכולת: בלי ``ResizeObserver`` מסגרת נמדדת
      // שוב רק כשהמקום שלה נעשה פעיל.
      for (var f = 0; f < items.length; f += 1) measure(items[f]);
      if (typeof win.ResizeObserver === 'function') {
        observer = new win.ResizeObserver(function (entries) {
          var seen = [];
          for (var e = 0; e < entries.length; e += 1) {
            var list = byBlock.get(entries[e].target) || [];
            for (var n = 0; n < list.length; n += 1) {
              if (seen.indexOf(list[n]) === -1) seen.push(list[n]);
            }
          }
          for (var m = 0; m < seen.length; m += 1) measure(seen[m]);
        });
        byBlock.forEach(function (_items, block) { observer.observe(block); });
      }
      activate(0, true);
    }

    async function ask() {
      if (button.classList.contains('is-running')) return;
      var text = String(input.value || '').trim();
      if (!text) {
        clearShown();
        shown = true;
        showStatus(MESSAGES.empty_question);
        input.focus();
        return;
      }
      if (typeof opts.onBeforeAsk === 'function') opts.onBeforeAsk();
      cancel();
      var mine = seq;
      shown = true;
      setRunning(true);
      var controller = new win.AbortController();
      var timedOut = false;
      // התקרה בטיימר ולא ב-``AbortSignal.timeout``: אותו ``AbortController`` גם מבטל כשמתחילה פעולה חדשה (``cancel``),
      // ושילוב של שני סיגנלים (``AbortSignal.any``) אינו קיים בדפדפנים ישנים, כמו זה שבתוך טלגרם.
      var timer = win.setTimeout(function () { timedOut = true; controller.abort(); }, ASK_DEADLINE_MS);
      pending = { controller: controller, timer: timer };
      var res;
      var data = null;
      try {
        res = await fetchImpl(opts.url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
          credentials: 'same-origin',
          body: JSON.stringify({ question: text }),
          signal: controller.signal,
        });
        if ((res.headers.get('content-type') || '').indexOf('application/json') !== -1) {
          try {
            data = await res.json();
          } catch (_parse) {
            data = null; // תשובה שאינה JSON תקין — כשל עם הסטטוס שלה, למטה
          }
        }
      } catch (err) {
        if (mine !== seq) return;
        setRunning(false);
        showFailure(timedOut ? 'timeout' : 'network');
        return;
      } finally {
        win.clearTimeout(timer);
        if (pending && pending.controller === controller) pending = null;
      }
      if (mine !== seq) return;
      setRunning(false);
      if (res.status === 401 || res.redirected) {
        win.location.href = '/login?next=' + encodeURIComponent(win.location.pathname + win.location.search + win.location.hash);
        return;
      }
      if (!res.ok || !data || data.ok !== true || typeof data.found !== 'boolean') {
        showFailure(data && typeof data.error === 'string' ? data.error : 'http_' + res.status, data);
        return;
      }
      if (!data.found || !Array.isArray(data.locations)) {
        showNotFound();
        return;
      }
      present(data.locations);
    }

    button.addEventListener('click', function (event) {
      event.preventDefault();
      ask();
    });

    // הכפתור מוצג רק כששני דברים קרו: התצוגה סיימה לרנדר (``opts.ready``, ראו בראש הקובץ), ו-``DOMContentLoaded`` —
    // ``AgentUi`` (``utils/agent-ui.js``) נטען מ-``base.html`` אחרי התוכן של העמוד, ולכן האייקון נכנס רק אחריו. בלי
    // המודול — הכפתור עם טקסט במקום האייקון. רינדור שנכשל לא מקיים את ``ready``, והכפתור נשאר מוסתר: אין מסמך לשאול עליו.
    function reveal() {
      var agentUi = opts.agentUi || win.AgentUi || null;
      opts.agentUi = agentUi;
      if (agentUi) button.innerHTML = agentUi.SPARKLES_ICON;
      else button.textContent = 'שאל';
      button.hidden = false;
    }
    var domReady = new Promise(function (resolve) {
      if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', resolve, { once: true });
      else resolve();
    });
    Promise.all([domReady, opts.ready]).then(reveal);

    return Object.freeze({ hasResults: hasResults, step: step, cancel: cancel, ask: ask });
  }

  var api = Object.freeze({
    ASK_DEADLINE_MS: ASK_DEADLINE_MS,
    CONTAINER_TAGS: CONTAINER_TAGS,
    QUOTE_ACTIVE: QUOTE_ACTIVE,
    QUOTE_OTHER: QUOTE_OTHER,
    MESSAGES: MESSAGES,
    lineMapFor: lineMapFor,
    rawRange: rawRange,
    blocksFor: blocksFor,
    codeLines: codeLines,
    boxOf: boxOf,
    topLevelBlocks: topLevelBlocks,
    settled: settled,
    findQuote: findQuote,
    create: create,
  });

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api; // לבדיקות מ-Node
  }
  if (root) {
    root.MdAsk = api;
  }
})(typeof window !== 'undefined' ? window : null);
