/**
 * הדגשת התאמות חיפוש — תשובה אחת לשאלה "איך מדגישים התאמה".
 *
 * משותף לכל מי שמדגיש התאמות חיפוש בעמוד — למשל החיפוש במסמך
 * (``md_preview.html``), עמוד חיפוש הפתקים (``notes_search.js``), החיפוש
 * בתוך פתק דביק (``sticky-notes.js``) והחיפוש בתוך קובץ בתצוגה המרונדרת
 * של דפדפן הריפו (``repo-browser.js``). הרשימה המלאה אינה כתובה כאן: בדיקת
 * החיווט ב-``tests/text-highlight.test.js`` גוזרת אותה מהקוד. החיפוש בקוד
 * ב-``view_file.html`` עדיין **אינו** משתמש בו, ויש לו ממצאים משלו — #3477.
 * לפני הקובץ הזה היו שני מימושים נפרדים — ``highlightTerm`` במסמך
 * ו-``highlightInto`` בעמוד החיפוש — ולשניהם אותה ליבה בדיוק: פיצול טקסט
 * לקטעים רגילים ולקטעים מסומנים, עם בריחה ליטרלית ובלי רגישות לרישיות.
 *
 * **כללי ההתאמה זהים לחיפוש הפתקים בשרת** (``note_search_filter``
 * ב-``sticky_notes_target.py``): ליטרלי, לא רגיש לרישיות, בלי נרמול ניקוד.
 * כך פתק שנמצא בחיפוש "X" מציג הדגשה גם כשמחפשים X בתוכו.
 *
 * **ואין ``innerHTML`` בקובץ הזה.** כל עטיפה נוצרת ב-``createElement``
 * והטקסט שלה נכנס דרך ``textContent``, כי הטקסט הוא מה שהמשתמש כתב
 * (``bugbot-rules/xss-innerhtml``).
 *
 * מה שייחודי לכל צרכן — איזו מחלקה, מה עוד מדלגים עליו, מתי מריצים —
 * נשאר אצל הצרכן. הקובץ הזה אינו יודע דבר על פתקים או על מסמכים.
 */
(function () {
  'use strict';

  /**
   * תת-העצים שלעולם אינם נסרקים, בכל צרכן.
   *
   * **הדילוג הוא לפי סלקטור ולא לפי ``tagName``, וזה התיקון.** הבדיקה
   * הקודמת במסמך השוותה ``tagName`` ל-``'SVG'``, אבל אלמנט SVG במסמך HTML
   * מחזיר ``tagName`` באותיות קטנות (``'svg'``, וגם ``'style'`` שבתוכו) —
   * כלומר הבדיקה לא תפסה אף פעם. נמדד בכרומיום: ``tagName`` של ``<svg>``
   * הוא ``svg``, ו-``matches('svg')`` מחזיר ``true``. סלקטור מתאים את שני
   * המרחבים בלי תלות ברישיות.
   *
   * ולמה SVG בכלל: עטיפת HTML בתוך ``<text>`` של SVG אינה מצוירת, ולכן
   * ההתאמה הייתה נעלמת מהדיאגרמה במקום להידלק, וב-``<style>`` שבתוך SVG
   * היא הייתה מפרקת את ה-CSS באמצע מילה.
   *
   * **וכל ילד של ``<semantics>`` שאינו הראשון — כלומר ``<annotation>``.**
   * בנוסחה מוצג רק הילד הראשון, וכל השאר מקבלים ``display: none``; זה
   * בדיוק הכלל ``semantics > :not(:first-child)`` שבגיליון ברירת המחדל
   * (MDN, ‏``<semantics>``). KaTeX שומר שם את מקור ה-TeX (``<annotation
   * encoding="application/x-tex">``), ולכן בלי הדילוג חיפוש מילה מתוך
   * נוסחה ספר התאמה שאף אחד לא רואה, והניווט אליה לא הראה כלום. החריג
   * ש-MDN מתאר — דפדפנים ישנים שמציגים הערה כשאין לפניה MathML להצגה —
   * אינו חל על פלט של KaTeX, שתמיד פותח ב-MathML להצגה.
   */
  var DEFAULT_SKIP = 'script, style, noscript, svg, semantics > :not(:first-child)';

  /** שם מחלקה שאפשר לשים בסלקטור כמו שהוא, בלי בריחה. */
  var CLASS_NAME_RE = /^[A-Za-z_][A-Za-z0-9_-]*$/;

  /** בריחת תווי רג'קס — המחט היא טקסט ליטרלי, לא ביטוי. */
  function escapeRegExp(s) {
    return String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  /** ``null``/``undefined`` הופכים למחרוזת ריקה, וכל ערך אחר ל-``String``. */
  function asText(value) {
    return String(value == null ? '' : value);
  }

  /**
   * המחטים של קריאה אחת — ``term`` הוא מחרוזת אחת, או **רשימה של מחרוזות** (``highlightWithin`` ו-``rangesWithin``).
   * כל פריט עובר ``asText``, ומחט ריקה נשמטת: היא אינה מסמנת דבר, כמו מחרוזת ריקה לבדה.
   */
  function needlesOf(term) {
    var list = Array.isArray(term) ? term : [term];
    var out = [];
    for (var i = 0; i < list.length; i++) {
      var needle = asText(list[i]);
      if (needle) out.push(needle);
    }
    return out;
  }

  /**
   * מפצל טקסט לקטעים ``{ text, hit }`` לפי כל מופע של ``term``.
   *
   * זו הליבה שכל שאר הפונקציות עוברות דרכה. מחט ריקה אינה מסמנת דבר,
   * וטקסט ריק מחזיר רשימה ריקה. חיבור ``text`` של כל הקטעים מחזיר תמיד
   * את הטקסט המקורי, תו בתו.
   */
  function splitMatches(text, term) {
    var value = asText(text);
    var needle = asText(term);
    if (!value) return [];
    if (!needle) return [{ text: value, hit: false }];

    var re = new RegExp(escapeRegExp(needle), 'gi');
    var parts = [];
    var last = 0;
    var m;
    while ((m = re.exec(value)) !== null) {
      if (m.index > last) parts.push({ text: value.slice(last, m.index), hit: false });
      parts.push({ text: m[0], hit: true });
      last = m.index + m[0].length;
      // מחט ריקה נעצרה למעלה, ולכן התאמה באורך אפס אינה אפשרית כאן. אבל
      // ``lastIndex`` שלא זז הוא לולאה אינסופית שמקפיאה את הלשונית, ולכן
      // החסם נשאר.
      if (m[0].length === 0) re.lastIndex += 1;
    }
    if (last < value.length) parts.push({ text: value.slice(last), hit: false });
    return parts;
  }

  /** הסלקטור של מה שלא נסרק: ``DEFAULT_SKIP``, ועוד ``opts.skip`` כשהצרכן מוסיף. */
  function skipSelector(o) {
    var extra = (typeof o.skip === 'string' && o.skip.trim()) ? o.skip.trim() : '';
    return extra ? DEFAULT_SKIP + ', ' + extra : DEFAULT_SKIP;
  }

  /** קורא את האפשרויות ומוודא שם מחלקה — עטיפה בלי מחלקה אי אפשר לנקות. */
  function readOptions(opts, defaultTag) {
    var o = opts || {};
    var className = o.className;
    if (typeof className !== 'string' || !CLASS_NAME_RE.test(className)) {
      throw new TypeError('TextHighlight: className must be a plain CSS class name');
    }
    var tagName = (typeof o.tagName === 'string' && o.tagName) ? o.tagName : defaultTag;
    return {
      className: className,
      tagName: tagName,
      skip: skipSelector(o),
      accept: acceptOf(o),
    };
  }

  /**
   * ``opts.accept`` — **כבויה כברירת מחדל**: בלעדיה כל מופע מסומן, כמו תמיד. פונקציה ``(text, start, end)`` שמחליטה על
   * כל מופע אם הוא נשאר: ``text`` הוא הטקסט המחובר של הרצף (``collectRuns``), ו-``start``–``end`` המופע בתוכו. הצרכן:
   * הכרטיס בחיפוש הגלובלי, שמסמן תוצאה של "טקסט" רק כמילה שלמה (``SearchTerms.wholeWordAcceptor`` ב-
   * ``utils/search-terms.js``). ערך שאינו פונקציה הוא שגיאה של הקורא, ונזרק.
   */
  function acceptOf(o) {
    if (o.accept === undefined || o.accept === null) return null;
    if (typeof o.accept !== 'function') throw new TypeError('TextHighlight: accept must be a function');
    return o.accept;
  }

  function docOf(node) {
    return (node && node.ownerDocument) || document;
  }

  /** בונה את הקטעים לתוך ``target`` ומחזיר את העטיפות שנוצרו, לפי הסדר. */
  function appendParts(doc, target, parts, o) {
    var made = [];
    for (var i = 0; i < parts.length; i++) {
      var part = parts[i];
      if (part.hit) {
        var wrap = doc.createElement(o.tagName);
        wrap.className = o.className;
        wrap.textContent = part.text;
        target.appendChild(wrap);
        made.push(wrap);
      } else {
        target.appendChild(doc.createTextNode(part.text));
      }
    }
    return made;
  }

  /**
   * מוסיף ל-``container`` את ``text`` כשכל מופע של ``term`` עטוף.
   * ברירת המחדל לתגית היא ``mark``. מחזיר **כמה מופעים סומנו**.
   *
   * זו הצורה למי שבונה את התוכן בעצמו מתוך מחרוזת (עמוד חיפוש הפתקים),
   * ולא עובר על תצוגה שכבר קיימת. ``opts.accept`` (``acceptOf``) מסנן כאן
   * כמו ב-``highlightWithin``: מופע שהוא דוחה נשאר טקסט רגיל.
   */
  function appendHighlighted(container, text, term, opts) {
    var o = readOptions(opts, 'mark');
    var parts = splitMatches(text, term);
    if (o.accept) parts = acceptedParts(asText(text), parts, o.accept);
    return appendParts(docOf(container), container, parts, o).length;
  }

  /** הקטעים של ``splitMatches`` אחרי ``accept``: מופע שנדחה הופך לקטע רגיל. ``value`` — הטקסט כולו. */
  function acceptedParts(value, parts, accept) {
    var pos = 0;
    return parts.map(function (part) {
      var start = pos;
      pos += part.text.length;
      return part.hit && !accept(value, start, pos) ? { text: part.text, hit: false } : part;
    });
  }

  /**
   * מסיר מתחת ל-``root`` כל עטיפה במחלקה ``className`` ומחזיר את הטקסט
   * שלה למקומו. מחזיר כמה עטיפות הוסרו.
   *
   * ``normalize`` מאחד את צמתי הטקסט הסמוכים שנשארים אחרי ההסרה, ומוחק
   * צמתים ריקים — כלומר התצוגה חוזרת למבנה שהיה לה לפני ההדגשה. מקור:
   * MDN, ‏Node.normalize().
   */
  function clearHighlights(root, className) {
    if (typeof className !== 'string' || !CLASS_NAME_RE.test(className)) {
      throw new TypeError('TextHighlight: className must be a plain CSS class name');
    }
    var doc = docOf(root);
    var found = root.querySelectorAll('.' + className);
    var parents = [];
    for (var i = 0; i < found.length; i++) {
      var wrap = found[i];
      var parent = wrap.parentNode;
      if (!parent) continue;
      parent.replaceChild(doc.createTextNode(wrap.textContent), wrap);
      if (parents.indexOf(parent) === -1) parents.push(parent);
    }
    for (var j = 0; j < parents.length; j++) parents[j].normalize();
    return found.length;
  }

  /**
   * **האלמנטים שהתאמה עוברת דרכם** — אלה שהטקסט שלהם הוא חלק מאותה שורה: עיצוב, קוד בשורה, קישור, ``bdi``. כל אלמנט
   * אחר — פסקה, שורה של פתק, תא, פריט, ``br`` — מפריד, וגם תת-עץ שמדלגים עליו. סלקטור ולא ``tagName``, מאותה סיבה כמו
   * ``DEFAULT_SKIP``.
   */
  var INLINE_SELECTOR = 'a, abbr, b, bdi, bdo, cite, code, data, del, dfn, em, i, ins, kbd, mark, q, s, samp, small, ' +
    'span, strong, sub, sup, time, u, var';

  /** הסימון של התאמה פעילה, אצל כל הצרכנים — ``setActive``. */
  var ACTIVE_CLASS = 'is-active';

  /**
   * עוטף כל מופע של ``term`` בטקסט שמתחת ל-``root``, ומחזיר **התאמה אחת לכל מופע**, בסדר המסמך: העטיפה הראשונה שלו.
   *
   * ``opts.className`` חובה. ``opts.tagName`` ברירת מחדל ``span``.
   * ``opts.skip`` הוא סלקטור של תת-עצים נוספים שלא נסרקים, **בנוסף**
   * ל-``DEFAULT_SKIP`` שחל תמיד.
   *
   * הקריאה מנקה קודם הדגשות קודמות באותה מחלקה, ולכן אפשר לקרוא לה שוב
   * על אותו שורש בלי לעטוף עטיפה בתוך עטיפה.
   *
   * **התאמה עוברת גבול בין צמתי טקסט בתוך אותה שורה** — מילה שחציה מודגש, או שם קובץ עברי שהסיומת שלו מבודדת ב-
   * ``<bdi>`` (``RtlCode.fillInlineCode`` ב-``utils/rtl-code.js``). הטקסט מחולק לרצפים: צמתי טקסט עוקבים שבין שניהם
   * יש רק אלמנטים מ-``INLINE_SELECTOR``. ההתאמה נמצאת על הטקסט המחובר של הרצף — דרך ``splitMatches``, ולכן באותם כללים
   * בדיוק — וכל צומת שהיא עוברת בו מקבל עטיפה משלו: אי אפשר לעטוף אלמנט אחד סביב חצי של ``<b>``. כל העטיפות של אותה
   * התאמה נושאות ``data-hl-match`` משותף, וכל אחת חוץ מהראשונה גם ``data-hl-continuation``. ``hitsWithin`` מוצא את
   * הראשונות מחדש מתוך העץ, ו-``setActive`` מסמן את כל החלקים של אחת. עד נובמבר 2026 כל צומת טקסט נבדק לבדו, וההתאמות
   * האלה לא נמצאו.
   *
   * **ומה עדיין מפריד:** כל מה שאינו בתוך שורה. ביטוי שממשיך לשורה הבאה של פתק, לפסקה הבאה או לתא הבא אינו נמצא.
   *
   * **כמה ביטויים בקריאה אחת** — ``term`` יכול להיות רשימה של מחרוזות (:func:`needlesOf`). כל הביטויים מסומנים במעבר אחד,
   * באותה מחלקה, וחוזרים כהתאמות בסדר המסמך. קריאה נפרדת לכל ביטוי לא הייתה עובדת: כל קריאה מנקה קודם את ההדגשות של
   * המחלקה, והאחרונה הייתה מוחקת את כל הקודמות. **ביטויים שהמופעים שלהם חופפים, או שאחד מוכל בשני, מסומנים כהתאמה
   * אחת על האיחוד שלהם** (:func:`matchRanges`) — כך כל תו של כל ביטוי מודגש, והתוצאה אינה תלויה בסדר הרשימה. מופעים
   * שרק נוגעים זה בזה נשארים שתי התאמות, כמו שני מופעים סמוכים של ביטוי אחד. הצרכן: סימון של כמה ביטויים בתצוגת הפתק
   * בתוך Claude (``markQueries`` ב-``mcp_server/apps/note_view.js``). **ביטוי יחיד — מחרוזת, או רשימה של פריט אחד — עובר
   * בדיוק את המסלול שעבר עד שהרשימה נוספה:** המופעים של ביטוי אחד לעולם אינם חופפים (``splitMatches``), ולכן אין מה
   * לאחד.
   */
  function highlightWithin(root, term, opts) {
    var o = readOptions(opts, 'span');
    clearHighlights(root, o.className);
    var needles = needlesOf(term);
    if (!needles.length) return [];

    var doc = docOf(root);
    // קודם אוספים, ורק אחר כך מחליפים: החלפה תוך כדי הליכה משנה את העץ שההליכה עוברת עליו.
    var runs = collectRuns(root, o.skip);
    var heads = [];
    var next = { id: 0 };
    for (var r = 0; r < runs.length; r++) {
      var ranges = matchRanges(runs[r], needles, next, o.accept);
      if (ranges.length) wrapRanges(doc, runs[r], ranges, o, heads);
    }
    return heads;
  }

  /**
   * **ההתאמות כטווחים, בלי לגעת בעץ** — ``Range`` אחד לכל מופע של ``term`` בטקסט שמתחת ל-``root``, בסדר המסמך. אותה
   * לוגיקה בדיוק כמו ``highlightWithin``: אותם רצפים (התאמה עוברת בין צמתי טקסט בתוך אותה שורה — מילה שחציה מודגש, קוד
   * בשורה, ``<bdi>``), אותם כללי התאמה (``splitMatches``), ואותו דילוג (``DEFAULT_SKIP``, ועוד ``opts.skip``). ההבדל רק
   * בתוצאה: כאן ``Range`` שמתחיל ונגמר בתוך צמתי הטקסט של ההתאמה, ולא עטיפות.
   *
   * בשביל ה-CSS Custom Highlight API (``CSS.highlights``, ``::highlight()``), שמסמן טווח טקסט בלי לעטוף אותו באלמנטים,
   * ומאפשר לשנות רק צבעים, רקע וקו תחתון — ולכן לא יכול לדרוס משקל, גופן או ריפוד של דגש וקוד. הצרכן: הציטוט של "שאל את
   * המסמך" (``md-ask.js``). ``Range`` חי: שינוי בעץ אחר כך מזיז את הקצוות שלו (DOM, "Live ranges"). ``term`` — מחרוזת או
   * רשימה, באותו כלל כמו ``highlightWithin``.
   */
  function rangesWithin(root, term, opts) {
    var needles = needlesOf(term);
    if (!needles.length) return [];
    var doc = docOf(root);
    var runs = collectRuns(root, skipSelector(opts || {}));
    var accept = acceptOf(opts || {});
    var out = [];
    var next = { id: 0 };
    for (var r = 0; r < runs.length; r++) {
      var spans = matchRanges(runs[r], needles, next, accept);
      for (var s = 0; s < spans.length; s++) out.push(rangeOver(doc, runs[r], spans[s].start, spans[s].end));
    }
    return out;
  }

  /**
   * ``Range`` מ-``start`` עד ``end`` בטקסט המחובר של ``nodes``. ההתחלה בצומת שההתאמה מתחילה בתוכו — לא בסוף הצומת
   * שלפניו — והסוף בצומת שההתאמה נגמרת בתוכו, כך שהטווח אינו נוגע בצמתים שאין בהם תו מההתאמה.
   */
  function rangeOver(doc, nodes, start, end) {
    var range = doc.createRange();
    var pos = 0;
    var started = false;
    for (var k = 0; k < nodes.length; k++) {
      var length = nodes[k].nodeValue.length;
      if (!started && start < pos + length) {
        range.setStart(nodes[k], start - pos);
        started = true;
      }
      if (started && end <= pos + length) {
        range.setEnd(nodes[k], end - pos);
        break;
      }
      pos += length;
    }
    return range;
  }

  /**
   * הרצפים שמתחת ל-``root``: כל רצף הוא רשימה של צמתי טקסט עוקבים, שבין שניהם יש רק אלמנטים מ-``INLINE_SELECTOR``.
   * כל אלמנט אחר מסיים רצף לפניו ואחריו, ותת-עץ שמתאים ל-``skip`` מסיים רצף ואינו נסרק. ‏``matches`` זורק
   * ``SyntaxError`` על סלקטור לא תקין — וזה הערוץ הנכון: שגיאת קורא צריכה להישמע. מקור: MDN, ‏Element.matches().
   */
  function collectRuns(root, skip) {
    var runs = [];
    var run = [];
    var flush = function () {
      if (run.length) runs.push(run);
      run = [];
    };
    var visit = function (parent) {
      for (var child = parent.firstChild; child; child = child.nextSibling) {
        if (child.nodeType === 3) { run.push(child); continue; }
        if (child.nodeType !== 1) continue;
        if (child.matches(skip)) { flush(); continue; }
        var inline = child.matches(INLINE_SELECTOR);
        if (!inline) flush();
        visit(child);
        if (!inline) flush();
      }
    };
    visit(root);
    flush();
    return runs;
  }

  /**
   * ההתאמות בטקסט המחובר של רצף, כטווחים ``{start, end, id}`` — ממוינים ולא חופפים. הטווחים נגזרים מ-``splitMatches``,
   * ולא מרג'קס שני שיכול לחלוק עליו. ``next.id`` הוא המזהה של ההתאמה הבאה, משותף לכל הרצפים של אותה הדגשה.
   *
   * ``needles`` — המחטים של הקריאה (:func:`needlesOf`), אחת לפחות. **מחט אחת — הטווחים כמו ש-``splitMatches`` נותן**,
   * בלי מיון ובלי איחוד: המופעים של מחט אחת לעולם אינם חופפים. **כמה מחטים** — הטווחים של כולן ממוינים לפי ההתחלה,
   * וטווח שמתחיל לפני שהקודם לו נגמר מתאחד איתו (חפיפה, או מחט שמוכלת באחרת). טווח שמתחיל בדיוק בסוף הקודם — לא: שני
   * מופעים שנוגעים זה בזה הם שתי התאמות, כמו שני מופעים סמוכים של מחט אחת. האיחוד הוא קבוצת התווים שמחט כלשהי
   * מכסה, ולכן אינו תלוי בסדר המחטים; מחט שחוזרת פעמיים, גם ברישיות אחרת, אינה מוסיפה דבר. המזהים ניתנים אחרי
   * האיחוד, כך שלהתאמה מאוחדת יש מזהה אחד. ``accept`` (``acceptOf``), כשיש, מסנן כל מופע לפני האיחוד.
   */
  function matchRanges(nodes, needles, next, accept) {
    var text = '';
    for (var n = 0; n < nodes.length; n++) text += nodes[n].nodeValue;
    var found = [];
    for (var k = 0; k < needles.length; k++) {
      var pos = 0;
      var parts = splitMatches(text, needles[k]);
      for (var p = 0; p < parts.length; p++) {
        var end = pos + parts[p].text.length;
        if (parts[p].hit && (!accept || accept(text, pos, end))) found.push({ start: pos, end: end });
        pos = end;
      }
    }
    if (needles.length > 1) {
      found.sort(function (a, b) { return a.start - b.start || b.end - a.end; });
      var merged = [];
      for (var f = 0; f < found.length; f++) {
        var last = merged[merged.length - 1];
        if (last && found[f].start < last.end) {
          if (found[f].end > last.end) last.end = found[f].end;
        } else {
          merged.push({ start: found[f].start, end: found[f].end });
        }
      }
      found = merged;
    }
    var ranges = [];
    for (var r = 0; r < found.length; r++) ranges.push({ start: found[r].start, end: found[r].end, id: next.id++ });
    return ranges;
  }

  /**
   * עוטף את ``ranges`` — טווחים בטקסט המחובר של ``nodes`` — בתוך צמתי הטקסט של הרצף. כל צומת שטווח עובר בו מקבל עטיפה
   * משלו לחלק שבו, והעטיפה הראשונה של כל טווח נכנסת ל-``heads``.
   *
   * **מעבר אחד על הצמתים ועל הטווחים יחד.** ``first`` הוא הטווח הראשון שעוד לא נגמר כשהצומת הנוכחי מתחיל, ובכל צומת
   * נבדקים רק הטווחים שמתחילים לפני סופו — כך כל טווח נבדק בצמתים שהוא עובר בהם, ועוד פעם אחת לכל צומת. בדיקה של כל
   * הטווחים לכל צומת הייתה ריבועית: בלוק קוד גדול הוא רצף אחד עם הרבה צמתים (העטיפות של הדגשת התחביר), ובחיפוש מחרוזת
   * קצרה ונפוצה יש בו גם הרבה התאמות. הבדיקה, והמדידות של שתי הלולאות, ליד ``LINEAR_GROWTH_LIMIT`` ב-
   * ``tests/test_text_highlight_browser.py`` — היא משווה זמן לזמן כשהרצף גדל פי ארבעה.
   */
  function wrapRanges(doc, nodes, ranges, o, heads) {
    var first = 0;
    var nodeStart = 0;
    for (var k = 0; k < nodes.length; k++) {
      var value = nodes[k].nodeValue;
      var nodeEnd = nodeStart + value.length;
      while (first < ranges.length && ranges[first].end <= nodeStart) first++;
      var pieces = [];
      for (var g = first; g < ranges.length && ranges[g].start < nodeEnd; g++) {
        var from = Math.max(ranges[g].start, nodeStart);
        var to = Math.min(ranges[g].end, nodeEnd);
        if (from < to) pieces.push({ from: from - nodeStart, to: to - nodeStart, id: ranges[g].id, head: from === ranges[g].start });
      }
      if (pieces.length) wrapPieces(doc, nodes[k], pieces, o, heads);
      nodeStart = nodeEnd;
    }
  }

  /** מחליף צומת טקסט אחד בטקסט שלו, כשכל ``piece`` (``from``–``to`` בתוכו) עטוף. */
  function wrapPieces(doc, node, pieces, o, heads) {
    var value = node.nodeValue;
    var frag = doc.createDocumentFragment();
    var at = 0;
    for (var q = 0; q < pieces.length; q++) {
      var piece = pieces[q];
      if (piece.from > at) frag.appendChild(doc.createTextNode(value.slice(at, piece.from)));
      var wrap = doc.createElement(o.tagName);
      wrap.className = o.className;
      wrap.setAttribute('data-hl-match', String(piece.id));
      if (!piece.head) wrap.setAttribute('data-hl-continuation', '');
      wrap.textContent = value.slice(piece.from, piece.to);
      frag.appendChild(wrap);
      if (piece.head) heads.push(wrap);
      at = piece.to;
    }
    if (at < value.length) frag.appendChild(doc.createTextNode(value.slice(at)));
    node.parentNode.replaceChild(frag, node);
  }

  /**
   * ההתאמות שמתחת ל-``root`` במחלקה ``className``, בסדר המסמך — העטיפה הראשונה של כל אחת, כמו ש-``highlightWithin``
   * מחזיר. לצרכן שמוצא את ההתאמות מחדש מתוך העץ (ניווט, מונה): ``querySelectorAll`` על המחלקה בלבד היה סופר כל חלק
   * של התאמה שעוברת בין צמתים כהתאמה נפרדת.
   */
  function hitsWithin(root, className) {
    if (typeof className !== 'string' || !CLASS_NAME_RE.test(className)) {
      throw new TypeError('TextHighlight: className must be a plain CSS class name');
    }
    return Array.prototype.slice.call(root.querySelectorAll('.' + className + ':not([data-hl-continuation])'));
  }

  /**
   * מסמן את ``hit`` כהתאמה הפעילה (``is-active``) — **על כל החלקים שלה** — ומוריד את הסימון מכל התאמה אחרת במחלקה.
   * ``hit`` ריק רק מוריד. מחזיר את החלקים שסומנו. בלי זה, בהתאמה שעוברת בין צמתים רק החלק הראשון היה נצבע כפעיל.
   */
  function setActive(root, className, hit) {
    if (typeof className !== 'string' || !CLASS_NAME_RE.test(className)) {
      throw new TypeError('TextHighlight: className must be a plain CSS class name');
    }
    var current = root.querySelectorAll('.' + className + '.' + ACTIVE_CLASS);
    for (var i = 0; i < current.length; i++) current[i].classList.remove(ACTIVE_CLASS);
    if (!hit) return [];
    var id = hit.getAttribute('data-hl-match');
    var parts = id === null ? [hit]
      : Array.prototype.slice.call(root.querySelectorAll('.' + className + '[data-hl-match="' + id + '"]'));
    if (parts.indexOf(hit) === -1) parts.unshift(hit);
    for (var k = 0; k < parts.length; k++) parts[k].classList.add(ACTIVE_CLASS);
    return parts;
  }

  /**
   * מביא את ``hit`` אל העין בגלילה של המכלים שבינו לבין ``root`` בלבד (כולל
   * ``root`` עצמו), ולא של העמוד.
   *
   * ‏``scrollIntoView`` גולל כל אב נגלל. בפתק מעוגן הוא היה מזיז את המסמך
   * שמתחת לפתק, ובפתק על משטח את המשטח. ובדפדפן הריפו הוא גולל גם את
   * ``body``, שגבוה מהמסך: נמדד בכרומיום ב-19.10.2026, בחלון 1280×800 הדף
   * כולו זז 76px למעלה — ``tests/test_repo_browser_in_file_search_browser.py``
   * נכשל עליו. כאן נגללים רק האבות שבין ההתאמה לבין ``root``: המכל עצמו,
   * ועטיפה נגללת בתוכו, כמו טבלה רחבה או בלוק קוד. מכל שהוא
   * ``overflow: hidden`` אינו נגלל, אחרת תוכן היה נעלם בלי שהמשתמש יוכל
   * לגלול חזרה.
   *
   * גוללים רק כשההתאמה אינה גלויה במלואה, ואז ממרכזים אותה. החשבון הוא
   * הפרש בין מלבנים, ו-``scrollLeft += הפרש`` נכון ב-RTL וב-LTR כאחד:
   * ב-RTL ‏``scrollLeft`` מתחיל ב-0 בקצה הימני ושלילי לשמאל, ובשני
   * הכיוונים הגדלתו מזיזה את החלון ימינה. מקור: MDN, ‏Element.scrollLeft.
   * ‏``clientLeft`` כולל את פס הגלילה כשהוא בצד שמאל, כמו ב-RTL.
   *
   * התאמה שאינה בתוך ``root`` — למשל עטיפה מתצוגה שכבר הוחלפה — אינה גוללת
   * דבר, וגם ``root`` עצמו (``contains`` כולל את הצומת עצמו — MDN,
   * ‏Node.contains()). בלי הבדיקה הזו ההליכה הייתה ממשיכה עד ראש המסמך,
   * וגוללת בדיוק את מה שהפונקציה קיימת כדי לא לגלול.
   *
   * **התאמה שאינה מצוירת** — בתוך ``<details>`` סגור, או מתחת ל-``display:
   * none`` — מקבלת במקומה את האב הקרוב שכן מצויר, למשל את הבלוק הסגור עצמו,
   * שהכותרת שלו גלויה. המלבן שלה לא מתאר שום דבר על המסך: נמדד בכרומיום —
   * תחת ``display: none`` הוא אפס, והגלילה קפצה למקום שאין בו כלום; ובתוך
   * ``<details>`` סגור הוא המקום שבו התוכן **היה** מוצג. אם אין אב כזה עד
   * ``root`` — אין לאן לגלול.
   */
  function scrollIntoViewWithin(root, hit) {
    if (hit === root || !root.contains(hit)) return;
    var target = hit;
    while (target !== root && !isRendered(target)) target = target.parentElement;
    if (target === root) return;
    for (var box = target.parentElement; box; box = box.parentElement) {
      var cs = window.getComputedStyle(box);
      var canY = (cs.overflowY === 'auto' || cs.overflowY === 'scroll') && box.scrollHeight > box.clientHeight;
      var canX = (cs.overflowX === 'auto' || cs.overflowX === 'scroll') && box.scrollWidth > box.clientWidth;
      if (canY || canX) {
        var h = target.getBoundingClientRect();
        var b = box.getBoundingClientRect();
        var top = b.top + box.clientTop;
        var left = b.left + box.clientLeft;
        if (canY && (h.top < top || h.bottom > top + box.clientHeight)) {
          box.scrollTop += (h.top + h.height / 2) - (top + box.clientHeight / 2);
        }
        if (canX && (h.left < left || h.right > left + box.clientWidth)) {
          box.scrollLeft += (h.left + h.width / 2) - (left + box.clientWidth / 2);
        }
      }
      if (box === root) break;
    }
  }

  /**
   * האם לאלמנט יש קופסה מצוירת. ``checkVisibility`` מחזיר ``false`` כשאין
   * קופסה (``display: none``) וכשהוא או אב שלו ``content-visibility: hidden``
   * — כך מוסתר התוכן של ``<details>`` סגור בכרומיום (MDN,
   * ‏Element.checkVisibility(), זמין בכל הדפדפנים ממרץ 2024). דפדפן ישן
   * בלעדיו נבדק לפי ``getClientRects``, שתופס לפחות את ``display: none``.
   *
   * מיוצא גם לצרכן שמודד בעצמו את מה שהוא מסמן — המסגרת של קטע בתצוגת הפתק
   * בתוך Claude (``mcp_server/apps/note_view.js``) נמתחת רק על שורות מצוירות,
   * מאותה סיבה: המלבן של שורה בבלוק סגור אינו מתאר שום דבר על המסך.
   */
  function isRendered(el) {
    if (typeof el.checkVisibility === 'function') return el.checkVisibility();
    return el.getClientRects().length > 0;
  }

  if (typeof window !== 'undefined') {
    window.TextHighlight = Object.freeze({
      DEFAULT_SKIP: DEFAULT_SKIP,
      escapeRegExp: escapeRegExp,
      splitMatches: splitMatches,
      appendHighlighted: appendHighlighted,
      highlightWithin: highlightWithin,
      rangesWithin: rangesWithin,
      hitsWithin: hitsWithin,
      setActive: setActive,
      clearHighlights: clearHighlights,
      scrollIntoViewWithin: scrollIntoViewWithin,
      isRendered: isRendered,
    });
  }
})();
