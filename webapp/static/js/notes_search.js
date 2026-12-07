/**
 * חיפוש בפתקים — טעינת התוצאות והדגשת המילה.
 *
 * **הדגשה משלנו, ולא ``highlightSnippet`` של החיפוש הגלובלי.** הפונקציה
 * ההיא (``global_search.js``) מקבלת ``(text, ranges)`` ואינה מחפשת בעצמה:
 * בלי ``ranges`` מהשרת היא מחזירה ``escapeHtml(text)`` ותו לא. כאן השרת
 * במכוון אינו שולח היסטים — הוא סופר תווים, מונגו נקודות-קוד, ו-JS
 * יחידות UTF-16, וערבוב היחידות האלה הוא בדיוק הבאג שהפיל את חיפוש
 * הקוד (‎#3353). ההתאמה נעשית כאן, על הטקסט שכבר בידנו.
 *
 * **ואין ``innerHTML`` באף מקום בקובץ הזה.** כל טקסט שמגיע מהשרת נכנס
 * דרך ``textContent``, וה-``<mark>`` נוצר ב-``createElement``. זה לא
 * זהירות יתרה: התוכן הוא מה שהמשתמש הקליד בפתק, כלומר בדיוק הקלט
 * ש-``bugbot-rules/xss-innerhtml`` מתאר. ``escapeHtml`` של החיפוש
 * הגלובלי גם אינה מבריחה מרכאות, ולכן העתקה ממנה הייתה גוררת את הבעיה.
 *
 * **ההדגשה עצמה אינה כאן אלא ב-``utils/text-highlight.js``.** אותה ליבה
 * משמשת גם את החיפוש במסמך ואת החיפוש בתוך פתק, וכך פתק שנמצא כאן מציג
 * אותן התאמות כשמחפשים בתוכו.
 */
(function () {
  'use strict';

  var form = document.getElementById('noteSearchForm');
  var input = document.getElementById('noteSearchInput');
  var colors = document.getElementById('noteSearchColors');
  var archive = document.getElementById('noteSearchArchive');
  var msg = document.getElementById('noteSearchMsg');
  var list = document.getElementById('noteSearchResults');

  // ``target`` הוא סוג היעד מ-``note_target_ref`` בשרת — ארבעת הסוגים ועוד ``unknown``.
  // פתק בארכיון נפתח בעמוד הארכיון (``hit.url`` הוא הקישור הקבוע ``/note/<id>``).
  // **לפני היציאה המוקדמת שמתחת**, כמו כל קבוע ש-``renderResult`` קורא: הבדיקה
  // (``tests/notes-search-highlight.test.js``) טוענת את הקובץ בלי העמוד ומושכת את הפונקציות
  // מנקודת היציאה, ו-``var`` שמוגדר אחריה הוא ``undefined`` שם.
  var TARGET_LABELS = {
    board: 'לוח',
    file: 'קובץ',
    repo: 'ריפו',
    archive: 'ארכיון',
    unknown: 'לא ידוע'
  };

  if (!form || !input || !list) { return; }

  var warnedNoHighlighter = false;

  /**
   * מוסיף ל-``container`` את ``text`` כשכל מופע של ``query`` עטוף
   * ב-``<mark>``. מחזיר **כמה מופעים סומנו** — או ``null`` כשמודול
   * ההדגשה לא נטען.
   *
   * ערך ההחזרה אינו קישוט: העמוד צריך לדעת אם באמת סומן משהו כדי להחליט
   * אם להציג "המילה מופיעה בהמשך הפתק". ספירה שהייתה מוסקת מחדש בחוץ היא
   * ספירה שיכולה לא להסכים עם מה שבאמת צויר.
   *
   * **ולכן ``null`` ולא ``0`` כשהמודול חסר.** זה היעדר יכולת קבוע לכל חיי
   * העמוד (הסקריפט לא נטען), ולא כשל רגעי: הטקסט מוצג בלי הדגשה. אבל
   * ``0`` היה אומר "המילה לא מופיעה כאן" ומדליק את הרמז על כל תוצאה —
   * תשובה שגויה במקום תשובה חסרה. תג הטעינה עצמו נבדק
   * ב-``tests/text-highlight.test.js``, יחד עם שאר הצרכנים.
   */
  function highlightInto(container, text, query) {
    var highlighter = window.TextHighlight;
    if (!highlighter) {
      if (!warnedNoHighlighter) {
        warnedNoHighlighter = true;
        console.warn('notes_search: utils/text-highlight.js did not load; results are shown without highlighting');
      }
      container.appendChild(document.createTextNode(String(text == null ? '' : text)));
      return null;
    }
    return highlighter.appendHighlighted(container, text, query,
      { tagName: 'mark', className: 'notes-search-mark' });
  }

  function setMessage(text, isError) {
    if (!msg) { return; }
    msg.textContent = String(text || '');
    msg.classList.toggle('is-error', !!isError);
    msg.hidden = !text;
  }

  function selectedColorId() {
    var pressed = colors && colors.querySelector('.notes-color-chip[aria-pressed="true"]');
    return pressed ? (pressed.getAttribute('data-color-id') || '') : '';
  }

  function includeArchived() {
    return !!(archive && archive.checked);
  }

  /**
   * מחרוזת ה-query של חיפוש — **אחת לשני היעדים**: הבקשה ל-API וכתובת העמוד.
   * שתי הרכבות נפרדות היו נסחפות: פרמטר שנוסף לבקשה ולא לכתובת היה נעלם
   * ברענון, ומשתמש היה רואה תוצאות אחרות מאותו קישור.
   *
   * ``include_archived=1`` רק כשהתיבה מסומנת, וכלום כשלא — השרת דוחה כל ערך אחר.
   */
  function searchQuery(needle, colorId, withArchive) {
    var qs = 'q=' + encodeURIComponent(needle);
    if (colorId) { qs += '&color=' + encodeURIComponent(colorId); }
    if (withArchive) { qs += '&include_archived=1'; }
    return qs;
  }

  /**
   * "שרשור" בתחתית התוצאה, עם הקטע מהתגובה שבו נמצאה ההתאמה — או ``null``
   * כשהפתק לא נמצא בתגובה.
   *
   * **בלי הקטע לא ברור למה הפתק ברשימה**, כי בגוף שלו המילה לא מופיעה. פתק
   * שנמצא גם בגוף וגם בתגובה מציג את שניהם: התצוגה המקדימה כרגיל, וזה מתחתיה.
   * שרשור שנסגר נכלל, עם "סגור" — החלטה נרשמת הרבה פעמים דווקא בשרשור שנסגר.
   *
   * **כל שדה נבדק בטיפוס שלו** (U3): ``thread_match`` הוא אובייקט מהשרת, ושדה
   * שאינו בצורה הצפויה פשוט אינו מוצג. ההדגשה בתוך הקטע עוברת דרך
   * ``highlightInto`` כמו התצוגה המקדימה — כלומר דרך ``window.TextHighlight``,
   * ובלי היסטים מהשרת. ``data-testid`` מתאר את המצב שרונדר (פתוח, סגור, או לא
   * ידוע), בשביל טסט הדפדפן, ולא משמש לעיצוב.
   *
   * **שלושה מצבים ולא שניים.** השרת מחזיר ``status: null`` על סטטוס שלא נכתב
   * ב-``note_threads`` ("לא ידוע", ולא ניחוש של "פתוח"), והעמוד אינו הופך אותו
   * לפתוח: הוא מוצג "שרשור" — בלי לטעון פתוח או סגור — וה-``data-testid`` שלו
   * הוא ``unknown``.
   */
  function renderThreadMatch(match, query) {
    if (!match || typeof match !== 'object' || typeof match.snippet !== 'string') { return null; }
    var state = match.status === 'resolved' ? 'resolved' : (match.status === 'open' ? 'open' : 'unknown');

    var box = document.createElement('span');
    box.className = 'notes-search-thread';
    box.setAttribute('data-testid', 'notes-search-thread-' + state);

    var label = document.createElement('span');
    label.className = 'notes-search-thread-label';
    label.textContent = state === 'resolved' ? 'שרשור · סגור' : 'שרשור';
    box.appendChild(label);

    var snippet = document.createElement('span');
    snippet.className = 'notes-search-thread-snippet';
    if (match.snippet_cut_start === true) { snippet.appendChild(document.createTextNode('…')); }
    highlightInto(snippet, match.snippet, query);
    if (match.snippet_cut_end === true) { snippet.appendChild(document.createTextNode('…')); }
    box.appendChild(snippet);
    return box;
  }

  function renderResult(hit, query) {
    var li = document.createElement('li');
    li.className = 'notes-search-result';

    var link = document.createElement('a');
    link.className = 'notes-search-link';
    link.href = hit.url || ('/note/' + encodeURIComponent(hit.id || ''));
    // **כרטיסייה חדשה, ולא ניווט במקום.** תוצאות חיפוש הן רשימה שחוזרים
    // אליה: פותחים פתק, מסתכלים, וממשיכים לבא בתור. ניווט באותה כרטיסייה
    // מאבד את הרשימה, ו"חזור" מריץ את החיפוש מחדש.
    //
    // ``rel`` אינו קישוט: בלי ``noopener`` העמוד שנפתח מקבל
    // ``window.opener`` ויכול לנווט את עמוד החיפוש למקום אחר.
    link.target = '_blank';
    link.rel = 'noopener noreferrer';

    var swatch = document.createElement('span');
    swatch.className = 'notes-search-swatch';
    swatch.setAttribute('aria-hidden', 'true');
    // הגוון נקבע כאן ולא ב-CSS: הוא נגזר מהפתק, ו-``style`` היא הדרך
    // היחידה להעביר ערך שהשרת חישב. ``setProperty`` ולא שרשור מחרוזת.
    swatch.style.setProperty('--chip-fill', String(hit.color || ''));
    link.appendChild(swatch);

    var body = document.createElement('span');
    body.className = 'notes-search-body';

    var titleEl = document.createElement('span');
    titleEl.className = 'notes-search-title';
    var titleHits = 0;
    if (hit.title) {
      titleHits = highlightInto(titleEl, hit.title, query);
    } else {
      titleEl.classList.add('is-untitled');
      titleEl.textContent = 'פתק ללא שם';
    }
    body.appendChild(titleEl);

    var preview = document.createElement('span');
    preview.className = 'notes-search-preview';
    var previewHits = highlightInto(preview, hit.preview, query);
    if (hit.preview_truncated) {
      preview.appendChild(document.createTextNode('…'));
    }
    body.appendChild(preview);

    // **המקרה הנפוץ, לא קצה.** גוף הפתק הממוצע ארוך פי כמה מהתצוגה
    // המקדימה, ולכן פתק שנמצא בזכות מילה שיושבת אחרי 200 התווים הראשונים
    // היה מוצג בלי שום סימן למה הוא ברשימה. הספירה מגיעה ממה שבאמת סומן
    // בשני המקומות, ולא מניחוש.
    //
    // **ורק כשהגוף באמת תאם** — ``body_match`` מהשרת. פתק נמצא גם בזכות תגובה
    // בשרשור, ואז המילה אינה בגוף בכלל; העמוד רואה רק 200 תווים ואינו יכול לדעת
    // את זה בעצמו. ``=== true`` ולא אמת כלשהי: זה ערך מהשרת (U3).
    if (hit.body_match === true && titleHits === 0 && previewHits === 0) {
      var hint = document.createElement('span');
      hint.className = 'notes-search-hint';
      hint.textContent = 'המילה מופיעה בהמשך הפתק';
      body.appendChild(hint);
    }

    var meta = document.createElement('span');
    meta.className = 'notes-search-meta';
    var where = TARGET_LABELS[hit.target] || TARGET_LABELS.unknown;
    var detail = hit.file_name || hit.repo_path || '';
    meta.textContent = detail ? (where + ' · ') : where;
    // שם קובץ כ-``<bdi>`` (``FileName.element`` ב-``utils/file-name.js``), כדי ששם עברי שנגמר בחלק לטיני יוצג עם הסיומת
    // בקצה השמאלי. נתיב בריפו נשאר טקסט. הטקסט של השורה כולה — "קובץ · NAME" — לא משתנה.
    if (hit.file_name) meta.appendChild(window.FileName.element(hit.file_name));
    else if (detail) meta.appendChild(document.createTextNode(String(detail)));
    body.appendChild(meta);

    var thread = renderThreadMatch(hit.thread_match, query);
    if (thread) { body.appendChild(thread); }

    link.appendChild(body);
    li.appendChild(link);
    return li;
  }

  /**
   * שורת הסיכום מעל התוצאות — כמה נמצאו, ו**אם התגובות שבשרשורים לא נבדקו**.
   *
   * ``threads_unavailable`` מהשרת אומר שהחיפוש בתגובות לא הצליח. התוצאות עדיין
   * מוצגות — לפי השם והגוף — ובלי המשפט הזה פתק שנמצא רק בתגובה היה נעלם בלי
   * שום סימן (הכרעת המשתמש: תוצאות בלי השרשורים, עם הודעה). ``=== true`` ולא אמת
   * כלשהי: זה ערך מהשרת (U3).
   */
  function summaryText(data, count) {
    var text;
    if (!count) {
      text = 'לא נמצאו פתקים.';
    } else if (data && data.truncated) {
      text = 'מוצגים ' + count + ' פתקים ראשונים — יש עוד.';
    } else {
      text = 'נמצאו ' + count + ' פתקים.';
    }
    if (data && data.threads_unavailable === true) {
      text += ' לא ניתן היה לחפש הפעם בתגובות שבשרשורים, ולכן התוצאות לפי השם והגוף בלבד.';
    }
    return text;
  }

  function render(data, query) {
    list.textContent = '';
    var results = (data && data.results) || [];
    if (!results.length) {
      setMessage(summaryText(data, 0), false);
      return;
    }
    var frag = document.createDocumentFragment();
    for (var i = 0; i < results.length; i++) {
      frag.appendChild(renderResult(results[i], query));
    }
    list.appendChild(frag);
    setMessage(summaryText(data, results.length), false);
  }

  var inFlight = null;

  function runSearch(query, colorId, withArchive, updateUrl) {
    var needle = String(query || '').trim();
    if (!needle) {
      list.textContent = '';
      setMessage('', false);
      return;
    }

    var qs = searchQuery(needle, colorId, withArchive);
    var url = '/api/sticky-notes/search?' + qs;

    if (updateUrl) {
      try {
        window.history.replaceState(null, '', '/notes/search?' + qs);
      } catch (e) { /* היסטוריה חסומה — החיפוש עצמו אינו תלוי בה */ }
    }

    setMessage('מחפש…', false);
    // בקשה חדשה מבטלת את הקודמת: בלי זה תשובה איטית של חיפוש ישן יכולה
    // לנחות אחרי החדשה ולדרוס אותה.
    var token = {};
    inFlight = token;
    fetch(url, { headers: { 'Accept': 'application/json' }, credentials: 'same-origin' })
      .then(function (r) { return r.json().then(function (j) { return { status: r.status, body: j }; }); })
      .then(function (res) {
        if (inFlight !== token) { return; }
        if (!res.body || res.body.ok !== true) {
          var err = res.body && res.body.error;
          if (err === 'invalid_color') {
            setMessage('הצבע שנבחר אינו מוכר.', true);
          } else if (err === 'empty_query') {
            setMessage('צריך להקליד משהו לחפש.', true);
          } else {
            setMessage('החיפוש נכשל. נסה שוב.', true);
          }
          list.textContent = '';
          return;
        }
        render(res.body, needle);
      })
      .catch(function () {
        if (inFlight !== token) { return; }
        list.textContent = '';
        setMessage('החיפוש נכשל. נסה שוב.', true);
      });
  }

  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    runSearch(input.value, selectedColorId(), includeArchived(), true);
  });

  if (colors) {
    colors.addEventListener('click', function (ev) {
      var chip = ev.target && ev.target.closest && ev.target.closest('.notes-color-chip');
      if (!chip) { return; }
      var chips = colors.querySelectorAll('.notes-color-chip');
      for (var i = 0; i < chips.length; i++) {
        chips[i].setAttribute('aria-pressed', chips[i] === chip ? 'true' : 'false');
      }
      // שינוי מסנן מריץ מחדש רק כשכבר יש מה לסנן.
      if (input.value.trim()) {
        runSearch(input.value, selectedColorId(), includeArchived(), true);
      }
    });
  }

  if (archive) {
    // כמו הצבע: שינוי מריץ מחדש רק כשכבר יש מה לחפש.
    archive.addEventListener('change', function () {
      if (input.value.trim()) {
        runSearch(input.value, selectedColorId(), includeArchived(), true);
      }
    });
  }

  // טעינה מ-URL: העמוד ניתן לשיתוף ולרענון.
  (function bootFromUrl() {
    var params = new URLSearchParams(window.location.search || '');
    var q = params.get('q') || '';
    var color = params.get('color') || '';
    if (color && colors) {
      var chip = colors.querySelector('.notes-color-chip[data-color-id="' + CSS.escape(color) + '"]');
      if (chip) {
        var chips = colors.querySelectorAll('.notes-color-chip');
        for (var i = 0; i < chips.length; i++) {
          chips[i].setAttribute('aria-pressed', chips[i] === chip ? 'true' : 'false');
        }
      }
    }
    // ``1`` בלבד מסמן — אותו ערך יחיד שהעמוד כותב ושהשרת מקבל כ"כן".
    if (archive) { archive.checked = params.get('include_archived') === '1'; }
    if (q) {
      input.value = q;
      runSearch(q, selectedColorId(), includeArchived(), false);
    }
  })();
})();
