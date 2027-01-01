/**
 * md-auto-dir-plugin.js — תוסף markdown-it לכיוון של קטעים בתוך עמוד מימין לשמאל:
 *
 * - כל קוד בתוך שורה וכל תא בטבלה מקבלים ``dir="auto"``, כדי שהכיוון שלהם ייקבע לפי התוכן שלהם ולא לפי העמוד.
 * - שורה שכולה באנגלית נעטפת ב-``<bdi dir="ltr">``, כדי שהפיסוק יישאר בסוף המשפט ("שורה באנגלית" למטה).
 * - קישור שהטקסט שלו הוא הכתובת עצמה נעטף ב-``<bdi dir="ltr">``, וכל חלק עברי בכתובת ב-``<bdi dir="rtl">`` ("כתובת" למטה).
 * - וכל תא בטבלה מסומן גם לפי מה שיש בו, ``data-md-cell``, כדי שה-CSS ידע מה אסור לשבור ("תא: מספר, קצר או ארוך" למטה).
 *
 * **מה היה שבור.** העמודים בוובאפ הם ``dir="rtl"`` (``base.html``), וכל אלמנט יורש את הכיוון הזה. קוד בתוך שורה עברית
 * ותא בטבלה הם קטעים שנכתבים לרוב משמאל לימין, ובלי הכרזה משלהם אלגוריתם הכיווניות של הדפדפן מסדר אותם לפי העברית
 * שמסביב: סימנים בקצה הקטע עוברים לצד הלא נכון. נמדד בכרומיום: ``--flag`` הוצג ``flag--``, ``foo()`` הוצג ``()foo``,
 * ``#md-content`` הוצג עם הסולמית בסוף, ובטבלה ``C++`` הוצג ``++C``. ``tests/test_md_auto_dir_browser.py`` מודד את זה
 * בכל המשטחים, בעמודים האמיתיים.
 *
 * **למה ``dir="auto"`` ולא ``direction: ltr``.** ``dir="auto"`` מחליט לכל קטע בנפרד לפי האות החזקה הראשונה שבו (תקן
 * HTML, "The dir attribute"): קוד שמתחיל באות לטינית מוצג משמאל לימין, וקוד שמתחיל באות עברית — מימין לשמאל. החלופה
 * שהייתה ממומשת בפתקים הדביקים עד נובמבר 2026 (``direction: ltr`` עם ``unicode-bidi: embed`` על ``.sticky-md-code``)
 * נמדדה מול שלושה מצבים, על 11 משפטים: היא תיקנה את אותם מקרים בדיוק, אבל הפכה כל קוד בשורה לקטע משמאל לימין — ובשם
 * קובץ בעברית, ``הפניות-שלא-חלו.md``, הסיומת עברה לצד ימין, לפני השם. ``dir="auto"`` השאיר אותו כמו בלי שום כלל. מאז
 * גם הפתקים כותבים ``dir="auto"`` על קוד בשורה (``_appendInlineSegments`` ב-``sticky-notes.js``), ועל תא בטבלה הם כתבו
 * אותו עוד קודם (``cell.setAttribute('dir', 'auto')`` שם).
 *
 * **הכיוון בלי CSS.** לאלמנט שיש עליו ``dir`` גיליון הסגנון של הדפדפן נותן ``unicode-bidi: isolate`` (תקן HTML, "Bidirectional
 * text" בפרק ה-Rendering; נמדד בכל המשטחים: ``isolate`` על קוד בשורה ועל תא), ולכן הקטע מבודד מהשורה שסביבו בלי שורת CSS. אותו
 * מנגנון כמו העטיפות של ``utils/rtl-code.js``. **ומאותה סיבה, כלל CSS של האתר שמצהיר ``direction`` על אותו אלמנט גובר
 * על התכונה בשקט** (נמדד על תא בטבלה) — ולכן אין לכתוב ``direction`` על קוד בשורה או על תאים במשטחים שמציגים Markdown.
 * היישור של תא לפי הכיוון שנקבע לו הוא ``text-align: start``, בכלל הטבלה של כל משטח.
 *
 * **איך.** כלל ליבה (``md.core.ruler.push``) שרץ אחרי כל כללי הליבה של markdown-it, ולכן אחרי ``inline``, שבו נוצרים
 * הטוקנים של קוד בשורה (``code_inline``, ``rules_inline/backticks.mjs``). התאים (``th_open`` / ``td_open``,
 * ``rules_block/table.mjs``) נוצרים כבר בשלב ``block``. המאפיין נכתב על הטוקן, והכלל של markdown-it מרנדר את מאפייני
 * הטוקן: ``code_inline`` ב-``renderer.mjs`` (``slf.renderAttrs(token)``), והתאים ב-``renderToken``. כך זה עובד גם יחד
 * עם ``md-source-lines-plugin.js``, שעוטף את כללי הרינדור של התאים, מוסיף ``data-row-line`` ו-``data-col``, ומעביר הלאה
 * ל-``renderToken``. **רנדרר שמחליף את כלל ``code_inline`` בכלל שאינו קורא ל-``renderAttrs`` מוחק את ``dir`` בשקט** — כך
 * היה ב-``live-preview.js`` עד שהכלל שם הוסר (נובמבר 2026); ``tests/md-auto-dir-plugin.test.js`` בודק שאין עוד כזה.
 *
 * **שם קובץ עברי: ``dir="rtl"`` והסיומת ב-``<bdi>``.** ב-``מדריך-תצוגת-Markdown-RTL.md`` הנקודה יושבת בין שתי אותיות
 * לטיניות ונדבקת אליהן, ולכן גם עם ``dir="auto"`` הסיומת מוצגת באמצע השם, צמודה לעברית. קוד בשורה ש-
 * ``FileName.parts`` (``utils/file-name.js``) מפרק מקבל ``dir="rtl"``, והכלל של ``code_inline`` שהתוסף מתקין כותב
 * את הסיומת ב-``<bdi>`` — והיא עוברת לקצה השמאלי. וגם בלי פירוק: קוד שנראה כמו שם קובץ עם עברית (``FileName.codeDir``)
 * מקבל ``dir="rtl"`` — ``dir="auto"`` היה בוחר ב-``pdf-עברי-ל-markdown-אפיון-גרסה-ראשונה.md`` את האות הלטינית הראשונה,
 * והמילים היו מתהפכות. ההחלטות, וההסבר, כתובים שם פעם אחת — הן משותפות גם לשמות הקבצים בממשק, ויש להן תאום בשרת. הפתקים והכרטיסים של פתקים בונים את אותו מבנה כצמתים
 * (``RtlCode.fillInlineCode`` ב-``utils/rtl-code.js``), ו-``tests/sticky-notes-target.test.js`` משווה ביניהם.
 *
 * **שורה באנגלית: ``<bdi dir="ltr">`` סביב התוכן, והפסקה בלי ``dir``.** בפסקה מימין לשמאל הנקודה שבסוף משפט באנגלית
 * עוברת לצד השני: ``It is short.`` הוצג ``.It is short`` (עד 27.12.2026). העטיפה מסדרת את השורה משמאל לימין, והפסקה,
 * הכותרת או פריט הרשימה נשארים מימין לשמאל — ולכן השורה מיושרת לימין, והתבליט במקומו. איזו שורה היא "באנגלית" — ``isLatinOnly``
 * ב-``utils/rtl-code.js``, הכלל שגם העורך שואל. ``dir="auto"`` על הפסקה לא מתאים: ההסבר שם.
 *
 * - **כל שורה לבד.** הרנדררים עובדים עם ``breaks: true``, ולכן ירידת שורה בפסקה היא שורה על המסך, ופסקה יכולה להתחיל
 *   באנגלית ולהמשיך בעברית. הדגשה או קישור שנמשכים על פני כמה שורות — השורות האלה הן יחידה אחת, כי עטיפה של כל שורה לבד
 *   הייתה שוברת את התגיות: כשאין בהן עברית הן נעטפות יחד, וכשיש הן נשארות כמו שהן.
 * - **תא בטבלה לא נעטף:** הוא כבר ``dir="auto"``.
 * - **מה נשאר מחוץ לעטיפה:** ה-``<label>``, הצ'קבוקס של משימה והרווח שאחריו — רווח בתחילת העטיפה היה עובר לצד השני של
 *   הטקסט, והצ'קבוקס היה נצמד אליו. וגם ה-``¶`` של כותרת, כי ``markdown-it-anchor`` מוסיף אותו אחרי הכלל הזה.
 * - **טקסט חלופי של תמונה לא נספר**, ולכן פסקה שיש בה רק תמונה לא נעטפת.
 * - ה-``id`` של כותרת ותוכן העניינים נבנים מהטוקנים ``text`` ו-``code_inline`` (``getTokensText`` ב-markdown-it-anchor 9.2.0,
 *   ואותו סינון ב-markdown-it-toc-done-right 4.2.0), והעטיפה לא משנה אותם.
 *
 * **כתובת: ``<bdi dir="ltr">`` סביב הקישור, ו-``<bdi dir="rtl">`` סביב כל חלק עברי שבו.** איזה קישור הוא כתובת, איך היא
 * מתחלקת ולמה — ב-``utils/rtl-code.js`` (``isUrlLink``, ``urlParts``), הכלל שגם הפתק שואל. מה ששייך ל-markdown-it:
 *
 * - **קישור אוטומטי** — כתובת חשופה, ``<כתובת>`` ומייל — מסומן בספרייה עצמה, ב-``info === 'auto'`` על ``link_open``
 *   (``lib/rules_inline/linkify.mjs`` ו-``autolink.mjs``, ``lib/rules_core/linkify.mjs``). הטקסט שלו כבר מפוענח
 *   (``normalizeLinkText``), ולכן יכול להיות בו רווח, מ-``%20``.
 * - **``[כתובת](כתובת)``** מזוהה ב-``isUrlLink``, בכלל משלו שרץ מיד אחרי ``inline`` (``markUrlLinks``): אחריו הטיפוגרף משנה את הטקסט
 *   של תווית כזו (``--`` ל-``–``, מרכאות), והוא כבר לא היה שווה לכתובת. קישור אוטומטי הטיפוגרף מדלג עליו
 *   (``inside_autolink`` ב-``lib/rules_core/replacements.mjs``).
 * - הטקסט מפוצל לכמה טוקני ``text``, ולכן מה שנבנה מהם — ``id`` של כותרת, תוכן עניינים — לא משתנה.
 *
 * **תא: מספר, קצר או ארוך — ``data-md-cell``.** בכרומיום מותר לשבור שורה אחרי מקף, ולכן ``85-100`` ירד לשתי שורות במקום
 * שהטבלה תיגלל. CSS לא יודע מה כתוב בתא, ולכן התוסף, שכבר עובר על כל תא, כותב את זה עליו (``cellFit``):
 *
 * - ``number`` — תא קצר בלי אף אות: מספר, תאריך, טווח, טלפון. נשאר בשורה אחת בכל מסך.
 * - ``short`` — עד ``CELL_SHORT_MAX`` תווים, עם אותיות. נשאר בשורה אחת מטאבלט ומעלה.
 * - ``long`` — ארוך מזה. יורד שורה, אבל מטאבלט ומעלה לא נדחס מתחת לרוחב מינימלי.
 *
 * תא בלי טקסט מוצג — ריק, או רק תמונה או נוסחה — לא מסומן. הכללים עצמם ב-``md-content-layout.css`` (תצוגת המסמך והתצוגה החיה)
 * וב-``export/_editor_export_styles.css`` (הקובץ המיוצא וקישורי השיתוף). דפדפן הריפו וכרטיסי החיפוש מקבלים את המאפיין, ואין שם
 * CSS שקורא אותו. מגבלה ידועה: בטלפון, טווח שיושב בתא עם טקסט (``050-123-4567 נייד``) עדיין יכול להישבר.
 *
 * **כותרת של קופסה ותוכן העניינים — ``MdAutoDirPlugin.lineHtml``.** הכותרת של ``::: note Read this!`` והפריטים של ``[[toc]]``
 * נבנים כמחרוזת בכללי הרינדור, מחוץ לתוכן של בלוק, ולכן הכלל שלמטה לא רואה אותם. מי שבונה אותם (``md_preview.html`` ו-
 * ``live-preview.js``) מעביר את הטקסט דרך הפונקציה הזו.
 *
 * **למה קובץ משותף.** כל מקום שיוצר את markdown-it בוובאפ מתקין אותו — ``md_preview.html``, ``live-preview.js``
 * (``ensureRenderer``, שמשמש את התצוגה החיה, את הייצוא המעוצב, את דפדפן הריפו ואת הכרטיסים המרונדרים בחיפוש הגלובלי) ומסלול הגיבוי
 * ב-``repo-browser.js`` (``renderMarkdownFallback``) — ולכן ההחלטה וההסבר כתובים פעם אחת. ``tests/md-auto-dir-plugin.test.js``
 * בודק שכל מקום שיוצר את markdown-it מתקין אותו, ושכל תבנית שמארחת רנדרר טוענת אותו.
 *
 * שימוש:
 *     md.use(window.MdAutoDirPlugin);
 * הבדיקות טוענות את הקובץ כמו הדפדפן, כ-script קלאסי בתוך ``vm``: ``package.json`` מוגדר ``"type": "module"``, ולכן
 * ``require`` לא היה עובד עליו.
 *
 * מקור לכל מה שכתוב כאן: markdown-it@14.1.0 (``package-lock.json``) — ``lib/parser_core.mjs`` (סדר כללי הליבה),
 * ``lib/renderer.mjs``, ``lib/token.mjs`` (``attrSet``) והקבצים שצוינו למעלה.
 */
(function (root) {
  'use strict';

  var CELL_OPEN_TYPES = ['th_open', 'td_open'];
  /** תא עד האורך הזה, בתווים, הוא "קצר" (``cellFit``). */
  var CELL_SHORT_MAX = 32;
  /** טוקנים שה-``content`` שלהם אינו הטקסט שמוצג: טקסט חלופי של תמונה, תגית, ומקור LaTeX של נוסחה (``md-math-plugin.js``). */
  var NOT_DISPLAYED_TEXT = ['image', 'html_inline', 'math_inline'];
  var warnedNoFileName = false;
  var warnedNoRtlRules = false;

  /**
   * ``window.FileName`` (``utils/file-name.js``), שבו גרות ההחלטות על קוד בשורה שהוא שם קובץ: הכיוון (``codeDir``) והפירוק
   * לשם ולסיומת (``parts``), עם ההסבר. **היעדר ``window.FileName`` הוא היעדר יכולת סטטי** — ``base.html`` טוען אותו
   * ב-``<head>`` של כל עמוד, ועמוד הייצוא המעוצב טוען אותו בעצמו; ``tests/md-auto-dir-plugin.test.js`` בודק את זה — ולכן
   * הקוד מוצג אז עם ``dir="auto"`` ובלי פירוק, ואזהרה אחת בקונסול אומרת למה.
   */
  function fileNameApi() {
    var api = root && root.FileName;
    if (api && typeof api.parts === 'function' && typeof api.codeDir === 'function') return api;
    if (!warnedNoFileName && typeof console !== 'undefined') {
      warnedNoFileName = true;
      console.warn('md-auto-dir-plugin: utils/file-name.js לא נטען — שם קובץ עברי בקוד בשורה יוצג עם הסיומת באמצע');
    }
    return null;
  }

  /**
   * ``window.RtlCode`` (``utils/rtl-code.js``): הכלל של שורה באנגלית והכלל של כתובת. כמו ``fileNameApi``: בלעדיו אזהרה אחת,
   * והשורות והכתובות נשארות כמו ש-markdown-it מוציא אותן.
   */
  function rtlRules() {
    var api = root && root.RtlCode;
    if (api && typeof api.isLatinOnly === 'function' && typeof api.isUrlLink === 'function') return api;
    if (!warnedNoRtlRules && typeof console !== 'undefined') {
      warnedNoRtlRules = true;
      console.warn('md-auto-dir-plugin: utils/rtl-code.js לא נטען — שורה באנגלית תוצג עם הנקודה בצד הלא נכון, וכתובת תוצג מימין לשמאל');
    }
    return null;
  }

  /** מסמן (``meta.url``) קישור שנכתב ``[כתובת](כתובת)``. רץ מיד אחרי ``inline``, לפני שהטיפוגרף נוגע בטקסט. */
  function markUrlLinks(state) {
    var rules = rtlRules();
    if (!rules) return;
    state.tokens.forEach(function (token) {
      if (token.type !== 'inline' || !token.children) return;
      var open = null;
      var label = '';
      token.children.forEach(function (child) {
        if (child.type === 'link_open') {
          open = child;
          label = '';
        } else if (child.type === 'link_close') {
          if (open && open.info !== 'auto' && rules.isUrlLink(label, open.attrGet('href'))) {
            open.meta = open.meta || {};
            open.meta.url = true;
          }
          open = null;
        } else if (child.type === 'text' || child.type === 'text_special') {
          // ``text_special`` — תו בריחה או ישות (``\_``, ``&amp;``), שעוד לא חובר לטקסט (``lib/rules_core/text_join.mjs``).
          label += child.content;
        } else if (child.nesting === 0) {
          // קוד, תמונה או ירידת שורה בתווית: מה שמוצג אינו הכתובת לבדה.
          open = null;
        }
      });
    });
  }

  /** עוטף כל קישור שהוא כתובת, ובתוכו כל חלק עברי (``RtlCode.urlParts``). שאר הטוקנים כמו שהם. */
  function directUrls(children, Token, rules) {
    var out = [];
    var inUrl = false;
    children.forEach(function (child) {
      if (child.type === 'link_open') {
        inUrl = child.info === 'auto' || !!(child.meta && child.meta.url);
        if (inUrl) {
          var box = new Token('bdi_open', 'bdi', 1);
          box.attrSet('class', rules.URL_LINK_CLASS);
          box.attrSet('dir', 'ltr');
          out.push(box);
        }
      } else if (child.type === 'link_close' && inUrl) {
        inUrl = false;
        out.push(child, new Token('bdi_close', 'bdi', -1));
        return;
      }
      var parts = inUrl && child.type === 'text' ? rules.urlParts(child.content) : [];
      if (!parts.some(function (part) { return part.rtl; })) {
        out.push(child);
        return;
      }
      parts.forEach(function (part) {
        var text = new Token('text', '', 0);
        text.content = part.text;
        if (!part.rtl) {
          out.push(text);
          return;
        }
        var open = new Token('bdi_open', 'bdi', 1);
        open.attrSet('dir', 'rtl');
        out.push(open, text, new Token('bdi_close', 'bdi', -1));
      });
    });
    return out;
  }

  /**
   * הטוקנים של שורה אחת, עטופים ב-``<bdi dir="ltr">`` כשהיא שורה באנגלית; אחרת כמו שהם. ``html_inline`` בקצוות — התגיות
   * ש-markdown-it-task-lists מוסיף סביב המשימה — נשארות בחוץ, וגם הרווח שאחרי הצ'קבוקס.
   */
  function isolateLine(line, Token, isLatinOnly) {
    var from = 0;
    var to = line.length;
    while (from < to && line[from].type === 'html_inline') from += 1;
    while (to > from && line[to - 1].type === 'html_inline') to -= 1;
    var text = '';
    for (var i = from; i < to; i += 1) {
      if (line[i].type !== 'image' && line[i].type !== 'html_inline') text += line[i].content;
    }
    if (!isLatinOnly(text)) return line;

    var before = line.slice(0, from);
    var first = line[from];
    var gap = first.type === 'text' ? first.content.length - first.content.trimStart().length : 0;
    if (gap) {
      var space = new Token('text', '', 0);
      space.content = first.content.slice(0, gap);
      first.content = first.content.slice(gap);
      before.push(space);
    }
    var open = new Token('bdi_open', 'bdi', 1);
    open.attrSet('dir', 'ltr');
    return before.concat(open, line.slice(from, to), new Token('bdi_close', 'bdi', -1), line.slice(to));
  }

  /** מחלק את התוכן של בלוק לשורות על המסך — ירידת שורה שאינה בתוך הדגשה או קישור — ומעביר כל אחת ל-``isolateLine``. */
  function isolateLatinLines(children, breaks, Token, isLatinOnly) {
    var out = [];
    var line = [];
    var depth = 0;
    function add(token) { out.push(token); }
    children.forEach(function (child) {
      depth += child.nesting;
      if (depth === 0 && (child.type === 'hardbreak' || (child.type === 'softbreak' && breaks))) {
        isolateLine(line, Token, isLatinOnly).forEach(add);
        add(child);
        line = [];
      } else {
        line.push(child);
      }
    });
    isolateLine(line, Token, isLatinOnly).forEach(add);
    return out;
  }

  /** שורת טקסט שנבנית כמחרוזת, אחרי ``escapeHtml`` של מי שקורא; שורה באנגלית נעטפת ב-``<bdi dir="ltr">``. */
  function lineHtml(text, escapeHtml) {
    var rules = rtlRules();
    var html = escapeHtml(text);
    return rules && rules.isLatinOnly(text) ? '<bdi dir="ltr">' + html + '</bdi>' : html;
  }

  /** הסימון של תא לפי הטקסט שמוצג בו — ``number``, ``short`` או ``long`` — או ``''`` כשאין בו טקסט. ההסבר בראש הקובץ. */
  function cellFit(inline) {
    var text = '';
    ((inline && inline.children) || []).forEach(function (child) {
      if (NOT_DISPLAYED_TEXT.indexOf(child.type) < 0) text += child.content;
    });
    // רצף רווחים מוצג כרווח אחד, ובקצה של תא הוא לא מוצג בכלל (``white-space`` הרגיל של HTML). רווח שאינו נשבר (``&nbsp;``)
    // תמיד מוצג, ולכן לא ``\s`` ולא ``trim``, ששניהם כוללים אותו.
    text = text.replace(/[ \t\n\f\r]+/g, ' ').replace(/^ | $/g, '');
    if (!text) return '';
    // ``Array.from`` סופר תווים ולא יחידות UTF-16: אימוג'י הוא תו אחד.
    if (Array.from(text).length > CELL_SHORT_MAX) return 'long';
    return /\p{L}/u.test(text) ? 'short' : 'number';
  }

  function autoDir(state) {
    var tokens = state.tokens;
    var rules = rtlRules();
    for (var i = 0; i < tokens.length; i += 1) {
      var token = tokens[i];
      if (CELL_OPEN_TYPES.indexOf(token.type) >= 0) {
        token.attrSet('dir', 'auto');
        // התוכן של תא הוא הטוקן שאחריו (``rules_block/table.mjs``).
        var fit = cellFit(tokens[i + 1]);
        if (fit) token.attrSet('data-md-cell', fit);
      } else if (token.type === 'inline' && token.children) {
        for (var j = 0; j < token.children.length; j += 1) {
          var child = token.children[j];
          if (child.type !== 'code_inline') continue;
          var api = fileNameApi();
          var parts = api ? api.parts(child.content) : null;
          child.attrSet('dir', api ? api.codeDir(child.content) : 'auto');
          if (parts) {
            child.meta = child.meta || {};
            child.meta.fileName = parts;
          }
        }
        if (!rules) continue;
        token.children = directUrls(token.children, state.Token, rules);
        // הטוקן שלפני התוכן הוא הבלוק שמכיל אותו: פסקה, כותרת או תא. ב-``md.renderInline`` אין בלוק, ולכן גם אין שורה.
        var host = tokens[i - 1];
        if (host && CELL_OPEN_TYPES.indexOf(host.type) < 0) {
          token.children = isolateLatinLines(token.children, state.md.options.breaks, state.Token, rules.isLatinOnly);
        }
      }
    }
  }

  /**
   * קוד בשורה שהוא שם קובץ עברי: ``stem + '.'`` כטקסט, והסיומת ב-``<bdi>`` — בדיוק מה ש-``RtlCode.fillInlineCode`` בונה
   * כצמתים בפתק. כל קוד אחר עובר לכלל שהיה מותקן לפני התוסף (ב-markdown-it, ``default_rules.code_inline`` ב-
   * ``lib/renderer.mjs``). **``slf.renderAttrs``, ולא תגית שנכתבת ביד** — אחרת ``dir`` שנכתב על הטוקן נמחק בשקט, כמו
   * בכלל שישב ב-``live-preview.js`` עד נובמבר 2026; הסורק ב-``tests/md-auto-dir-plugin.test.js`` בודק את זה.
   */
  function autoDirPlugin(md) {
    md.core.ruler.after('inline', 'md_auto_dir_urls', markUrlLinks);
    md.core.ruler.push('md_auto_dir', autoDir);
    var renderCode = md.renderer.rules.code_inline;
    md.renderer.rules.code_inline = function (tokens, idx, options, env, slf) {
      var token = tokens[idx];
      var parts = token.meta && token.meta.fileName;
      if (!parts) return renderCode(tokens, idx, options, env, slf);
      return '<code' + slf.renderAttrs(token) + '>' + md.utils.escapeHtml(parts.stem) + '.<bdi>' +
        md.utils.escapeHtml(parts.extension) + '</bdi></code>';
    };
  }

  autoDirPlugin.lineHtml = lineHtml;

  if (root) {
    root.MdAutoDirPlugin = autoDirPlugin;
  }
})(typeof window !== 'undefined' ? window : null);
