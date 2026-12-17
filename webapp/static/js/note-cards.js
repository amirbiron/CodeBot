/**
 * כרטיס של פתק — הרכיב שעמוד הארכיון ועמוד הקבצים מציגים בו פתק סגור.
 *
 * **רכיב אחד, ולא עותק לכל עמוד.** עד נובמבר 2026 הכרטיס חי בתוך ``notes-archive.js``; כשעמוד
 * הקבצים קיבל כרטיסים של פתקים נעוצים, הבנייה, חלוקת השם לרצפים והצבע עברו לכאן, וכל עמוד
 * מוסיף רק את מה ששונה אצלו — מחלקה של וריאנט (``files-page-card``, נמוך יותר וחותך אחרי שתי
 * שורות) ומה קורה בלחיצה. הסגנון — ``note-cards.css``.
 *
 * **הכרטיס הוא נייר של פתק:** הצבע שלו הוא צבע הפתק, כטוקן (``--archive-card-color``) ולא
 * כ-``style.backgroundColor`` — כלל ערכה ``!important`` על ``button`` גובר על סגנון inline, ולכן
 * הצבע נקרא בכלל של ``note-cards.css`` שגובר עליו.
 */
(function () {
  'use strict';

  /**
   * **רצף לטיני בתוך שם עברי** — מילה, נתיב (``/admin/mcp``), מזהה (``#3542``) או כמה כאלה עם
   * רווחים ביניהם. בפסקה RTL, ``/`` שבתחילת רצף כזה נשען על הרווח העברי שלפניו ונוחת בצד הלא
   * נכון (``admin/mcp/``), ולכן כל רצף כזה מבודד ככיוון LTR משלו. הביטוי לקוח מהעיצוב של עמוד
   * הארכיון (``sticky_notes_Archive_design.html`` ב-Ck), שבו נבדק על שמות של פתקים אמיתיים.
   *
   * **"לטיני" הוא הכתב, ולא ASCII.** בעיצוב הביטוי נכתב ב-``[A-Za-z]`` וב-``\w``, ולכן ``café``
   * התפצל ל-``caf`` מבודד ול-``é`` שנשאר ברצף העברי — ובפסקה RTL ה-``é`` צויר משמאל ל-``caf``. כאן
   * האותיות הן ``\p{Script=Latin}``, הספרות ``\p{N}``, וסימנים צמודים (``\p{M}``, כמו ``e`` ואחריו
   * U+0301) ממשיכים את הרצף, בדגל ``u``.
   */
  var LATIN_RUN_RE = /(?:[\/.#@][\p{Script=Latin}\p{N}]|\p{Script=Latin})[\p{Script=Latin}\p{N}\p{M}_.\/:#@+\-]*(?:\s+[\/.#@]?[\p{Script=Latin}\p{N}][\p{Script=Latin}\p{N}\p{M}_.\/:#@+\-]*)*/gu;
  /** סימני פיסוק בסוף רצף לטיני — שייכים למשפט, לא לרצף. */
  var TRAILING_PUNCT_RE = /[\-:.,;]+$/;
  var HEBREW_RE = /[֐-׿]/;

  /**
   * השם כרצפים — ``[{text, dir}]`` — כשכל רצף לטיני מבודד כ-``ltr`` והשאר ``rtl``.
   * הפיסוק בסוף רצף נשאר מחוצה לו (כמו בעיצוב), כדי שנקודה בסוף משפט עברי לא תצטרף לנתיב.
   */
  function titleRuns(text) {
    var src = String(text == null ? '' : text);
    var out = [];
    var at = 0;
    LATIN_RUN_RE.lastIndex = 0;
    var m;
    while ((m = LATIN_RUN_RE.exec(src)) !== null) {
      var run = m[0].replace(TRAILING_PUNCT_RE, '');
      if (!run) continue;
      if (m.index > at) out.push({ text: src.slice(at, m.index), dir: 'rtl' });
      out.push({ text: run, dir: 'ltr' });
      at = m.index + run.length;
      LATIN_RUN_RE.lastIndex = at;
    }
    if (at < src.length) out.push({ text: src.slice(at), dir: 'rtl' });
    return out;
  }

  /** כיוון הפסקה: עברית כלשהי ← ``rtl``. הרצפים הלטיניים כבר מבודדים, ולכן הם אינם משנים אותו. */
  function titleDir(text) {
    return HEBREW_RE.test(String(text == null ? '' : text)) ? 'rtl' : 'ltr';
  }

  /**
   * השם כקטעים של טקסט וקוד — ``[{text, code}]``. **הכלל הוא של הפתק** (``inlineCodeSegments``
   * ב-``sticky-notes.js``), ששני העמודים טוענים לפני הקובץ הזה: שם שהגיע מכותרת Markdown נושא
   * לפעמים ``קוד`` בגרשיים, והכרטיס מציג אותו כקוד, בלי הגרשיים הגלויים.
   *
   * **בלי ``sticky-notes.js`` השם מוצג כמו שהוא**, עם הגרשיים — היעדר יכולת קבוע של עמוד שלא
   * טען את הקובץ, ולא כשל בזמן ריצה. נרשם בקונסול פעם אחת, כדי שלא ייראה כמו באג בכלל עצמו.
   */
  var warnedNoCodeRule = false;
  function codeSegments(text) {
    var api = window.StickyNotesText;
    if (api && typeof api.inlineCodeSegments === 'function') return api.inlineCodeSegments(text);
    if (!warnedNoCodeRule) {
      warnedNoCodeRule = true;
      console.warn('note cards: sticky-notes.js is not loaded; inline code in card titles is shown as typed');
    }
    return [{ text: String(text == null ? '' : text), code: false }];
  }

  /**
   * ממלא את השם של כרטיס — קטע אחרי קטע. טקסט מתחלק לרצפים, כל אחד בכיוון שלו; קוד נבנה בדיוק
   * כמו קוד בשורה בפתק עצמו, דרך ``fillInlineCode`` שהמנוע של הפתק חושף (``window.StickyNotesText``,
   * וההסבר ב-``utils/rtl-code.js``): ``dir="auto"``, ובשם קובץ עברי שהדפדפן היה מציג עם הסיומת
   * באמצע — ``dir="rtl"`` והסיומת ב-``<bdi>``. קטע קוד קיים רק כשהמנוע נטען (``codeSegments``),
   * ולכן ``fillInlineCode`` תמיד שם כשמגיעים אליו. עד נובמבר 2026 הקוד היה ``dir="ltr"``, ושם
   * קובץ בעברית בין גרשיים הוצג עם הסיומת מימין לשם. ``fallback`` — מה שמוצג כשאין שם.
   */
  function fillTitle(span, title, fallback) {
    span.textContent = '';
    var text = String(title || '');
    if (!text) {
      span.classList.add('is-untitled');
      span.textContent = fallback || 'ללא שם';
      span.setAttribute('dir', 'rtl');
      return;
    }
    span.classList.remove('is-untitled');
    span.setAttribute('dir', titleDir(text));
    codeSegments(text).forEach(function (seg) {
      if (seg.code) {
        var code = document.createElement('code');
        code.className = 'archive-card-code';
        window.StickyNotesText.fillInlineCode(code, seg.text);
        span.appendChild(code);
        return;
      }
      titleRuns(seg.text).forEach(function (run) {
        var part = document.createElement('span');
        part.className = 'archive-card-run';
        part.setAttribute('dir', run.dir);
        part.textContent = run.text;
        span.appendChild(part);
      });
    });
  }

  /** צובע את הכרטיס ושם בו את השם. ``note`` הוא ``{title, color}``; ``color`` הוא ``hex``. */
  function paintCard(card, note, fallback) {
    card.style.setProperty('--archive-card-color', note.color || '');
    card.setAttribute('title', note.title || fallback || 'ללא שם');
    fillTitle(card.querySelector('.archive-card-title'), note.title, fallback);
  }

  /**
   * **החותמת "הוחלט בלעדיך" על כרטיס סגור** — רק בעמוד הקבצים (``opts.decisionStamp``): שם מוצגים פתקים שמחכים לטיפול,
   * ופתק שיש בו החלטות שסוכן קיבל לבד צריך להיראות גם סגור. בארכיון אין חותמות — ההעברה לארכיון מוחקת אותה.
   *
   * - **טבעת קטנה בפס העליון** (``.archive-card-band``), בין אם החותמת כבר נראתה ובין אם לא: הכרטיס אינו מבחין בין
   *   השניים, כי שניהם "יש החלטות שמחכות". הפתק הפתוח מבחין (``sticky-notes.js``, ``stampPlacement``).
   * - **רק מקשטת** (``aria-hidden``): הכרטיס הוא ``<button>``, ואסור כפתור בתוך כפתור. לחיצה על הכרטיס פותחת את הפתק,
   *   והכיבוי אפשרי רק מתוכו.
   * - **השם הנגיש של הכרטיס אומר את זה** — ``aria-label`` עם השם ועם "יש בפתק החלטות שהתקבלו בלעדיך". הניסוח והקריאה של
   *   השדה מהפתק עצמו (``window.StickyNotesStamp``), ולא עותק שלהם.
   */
  function markDecisionStamp(card, note) {
    var stamp = window.StickyNotesStamp;
    if (!stamp || typeof stamp.decisionStampOf !== 'function' || !stamp.decisionStampOf(note).id) return null;
    var band = card.querySelector('.archive-card-band');
    var ring = document.createElement('span');
    ring.className = 'sticky-stamp files-page-card-stamp';
    ring.setAttribute('aria-hidden', 'true');
    var shadow = document.createElement('span');
    shadow.className = 'sticky-stamp-shadow';
    var face = document.createElement('span');
    face.className = 'sticky-stamp-face';
    face.textContent = '?';
    ring.appendChild(shadow);
    ring.appendChild(face);
    (band || card).appendChild(ring);
    card.classList.add('has-decision-stamp');
    return stamp.label;
  }

  /**
   * **"עצר ומחכה לך" על כרטיס סגור** — רק בעמוד הקבצים (``opts.knock``), כשבפתק יש שרשור שסוכן עצר בו ומחכה לתשובה
   * (``blocked_on_user`` של הכרטיס — ``true`` ממש; ``null`` הוא "לא ידוע", ו-``files-page-notes.js`` מחליט עליו).
   *
   * - **נקודה אדומה שדופקת בפינה השמאלית של הפס העליון** (``inset-inline-end`` — ב-RTL השמאלית), והחותמת "הוחלט בלעדיך",
   *   כשגם היא על הכרטיס, יושבת לידה (``.has-knock`` ב-``note-cards.css``). השלב של הדפיקה מהשעון המשותף של הבועות —
   *   העמוד מיישר אותו אחרי שהכרטיסים בעמוד (``window.StickyNotesKnock.align``), כדי שכמה כרטיסים יישמעו כדפיקה אחת.
   * - **רק מקשטת** (``aria-hidden``), מאותה סיבה כמו החותמת: הכרטיס הוא ``<button>``. השם הנגיש של הכרטיס אומר את זה.
   * - בכרטיס של שורה אחת (``files-page-chip``) הפס מוסתר, ואיתו הנקודה; השם הנגיש נשאר.
   */
  function markKnock(card, note) {
    var knock = window.StickyNotesKnock;
    if (!knock || note.blocked_on_user !== true) return null;
    var band = card.querySelector('.archive-card-band');
    var dot = document.createElement('span');
    dot.className = 'files-page-card-knock';
    dot.setAttribute('aria-hidden', 'true');
    (band || card).appendChild(dot);
    card.classList.add('has-knock');
    return knock.label;
  }

  /**
   * בונה כרטיס — ``<button>``, כדי שיהיה נגיש במקלדת. ``opts.variant`` הוא מחלקה נוספת
   * (``files-page-card`` בעמוד הקבצים), ``opts.onOpen`` נקרא בלחיצה עם הכרטיס עצמו, ו-
   * ``opts.fallback`` הוא מה שמוצג במקום שם ריק. ``opts.decisionStamp`` — עמוד הקבצים: טבעת כשהחותמת
   * "הוחלט בלעדיך" דולקת (``markDecisionStamp``). ``opts.knock`` — עמוד הקבצים: נקודה דופקת כשבפתק שרשור "עצר ומחכה
   * לך" (``markKnock``). **השם הנגיש נבנה פעם אחת מכל הסימונים** — השם, ואחריו מה שכל סימון אומר.
   */
  function buildCard(note, opts) {
    var options = opts || {};
    var card = document.createElement('button');
    card.type = 'button';
    card.className = options.variant ? 'archive-card ' + options.variant : 'archive-card';
    card.setAttribute('data-note-id', note.id);
    var band = document.createElement('span');
    band.className = 'archive-card-band';
    band.setAttribute('aria-hidden', 'true');
    var body = document.createElement('span');
    body.className = 'archive-card-body';
    var title = document.createElement('span');
    title.className = 'archive-card-title';
    body.appendChild(title);
    card.appendChild(band);
    card.appendChild(body);
    paintCard(card, note, options.fallback);
    var marks = [];
    if (options.knock === true) marks.push(markKnock(card, note));
    if (options.decisionStamp === true) marks.push(markDecisionStamp(card, note));
    marks = marks.filter(Boolean);
    if (marks.length) card.setAttribute('aria-label', [note.title || options.fallback || 'ללא שם'].concat(marks).join(' — '));
    if (typeof options.onOpen === 'function') {
      card.addEventListener('click', function () { options.onOpen(card); });
    }
    return card;
  }

  window.NoteCards = {
    titleRuns: titleRuns,
    titleDir: titleDir,
    fillTitle: fillTitle,
    paintCard: paintCard,
    buildCard: buildCard,
  };
})();
