/**
 * Utilities: אנימציות הוספה/מחיקה לפריטים
 * נטען גלובלית דרך base.html
 */

(function () {
  /**
   * הוספת פריט עם אנימציה
   * @param {HTMLElement} container - הקונטיינר
   * @param {HTMLElement} itemElement - הפריט החדש
   */
  function addItemWithAnimation(container, itemElement) {
    if (!container || !itemElement) {
      return;
    }

    itemElement.classList.add('is-new');
    container.insertBefore(itemElement, container.firstChild);

    let cleaned = false;
    const cleanup = () => {
      if (cleaned) {
        return;
      }
      cleaned = true;
      try {
        itemElement.classList.remove('is-new');
      } catch (_) {
        // ignore
      }
    };

    itemElement.addEventListener('animationend', cleanup, { once: true });
    setTimeout(cleanup, 800); // fallback: אם animationend לא נורה
  }

  /**
   * מחיקת פריט עם אנימציה
   * @param {HTMLElement} row - הפריט למחיקה
   * @param {Function} callback - פונקציה להרצה אחרי מחיקה (אופציונלי)
   * @returns {Promise<void>}
   */
  async function removeItemWithAnimation(row, callback) {
    if (!row) {
      if (callback) {
        try {
          callback();
        } catch (_) {
          // ignore
        }
      }
      return;
    }

    row.classList.add('is-removing');

    return new Promise((resolve) => {
      let settled = false;

      const finish = () => {
        if (settled) {
          return;
        }
        settled = true;
        if (callback) {
          try {
            callback();
          } catch (_) {
            // ignore
          }
        }
        try {
          row.remove();
        } catch (_) {
          try {
            row.parentNode && row.parentNode.removeChild(row);
          } catch (_2) {
            // ignore
          }
        }
        resolve();
      };

      row.addEventListener('animationend', finish, { once: true });
      setTimeout(finish, 400); // fallback
    });
  }

  // חשיפה ל-window כדי שסקריפטים אחרים (IIFE) יוכלו להשתמש
  try {
    window.addItemWithAnimation = addItemWithAnimation;
    window.removeItemWithAnimation = removeItemWithAnimation;
    // AnimUtils: אנימציות כלליות (כמו Fade-in) לשימוש ב-UI.
    // הערה: זה "סטנדרט" קליל ללא תלות בספריות חיצוניות.
    window.AnimUtils = window.AnimUtils || {};
    window.AnimUtils.fadeIn = function fadeIn(element, opts) {
      try {
        const el = element;
        if (!el) return;
        const options = opts || {};
        const duration = Math.max(80, Number(options.duration || 180));
        const easing = options.easing || 'ease-out';
        const fromOpacity = Number(options.fromOpacity ?? 0);
        const toOpacity = Number(options.toOpacity ?? 1);
        const fromY = Number(options.fromY ?? 6);
        const toY = Number(options.toY ?? 0);
        if (typeof el.animate === 'function') {
          el.animate(
            [
              { opacity: fromOpacity, transform: `translateY(${fromY}px)` },
              { opacity: toOpacity, transform: `translateY(${toY}px)` },
            ],
            { duration, easing, fill: 'both' }
          );
        } else {
          el.style.opacity = String(toOpacity);
          el.style.transform = `translateY(${toY}px)`;
        }
      } catch (_) {
        // ignore
      }
    };
    window.AnimUtils.fadeInChildren = function fadeInChildren(container, selector, opts) {
      try {
        const root = container;
        if (!root) return;
        const sel = selector || '[data-anim="fade-in"]';
        const nodes = Array.from(root.querySelectorAll(sel));
        nodes.forEach((node, idx) => {
          const delay = Math.min(240, idx * 35);
          setTimeout(() => window.AnimUtils.fadeIn(node, opts), delay);
        });
      } catch (_) {
        // ignore
      }
    };
  } catch (_) {
    // ignore
  }

  // ---------------------------------------------------------------------------
  // אנימציות של מעבר מצב: מיזעור פתק, תפריט ⋮ בעמוד הקובץ, קבוצה בפיד האחרון בדשבורד, צעד
  // בצ'קליסט "צעדים ראשונים", החלונית "קבצים אחרונים", והכפתור "בקשו מהסוכן לחלץ" בחיפוש בתיעוד.
  // ההסבר המלא — docs/webapp/theming_and_css.rst, העוגן ``anim-utils-state-motion``.
  //
  // **שלושה כללים שכל הפונקציות כאן שומרות:**
  //
  // 1. **המצב משתנה מיד, והאנימציה היא שכבה מעליו.** כל פונקציה מקבלת את השינוי עצמו
  //    (``mutate``) או רצה אחריו, ואינה דוחה אותו. מחלקה, ``hidden`` ושמירה קורים באותו
  //    רגע כמו בלי אנימציה, ולכן קוד שבודק את המצב — Escape, השבתת כפתורים, שמירה — לא
  //    רואה שום מצב ביניים.
  // 2. **שום דבר לא נשאר אחרי הסוף.** אין ``fill: 'forwards'``: אנימציה שהסתיימה מפסיקה
  //    להשפיע (ברירת המחדל של ``fill`` היא ``"none"`` — MDN, ``KeyframeEffect()``), ולכן
  //    קוד שמודד גאומטריה (שמירת מיקום פתק, הצמדת תפריט למסך) קורא את הערכים האמיתיים.
  //    ``fill: 'backwards'`` בלבד, כדי שפריט שמחכה לתורו יחכה במצב ההתחלה ולא יופיע לרגע.
  // 3. **Web Animations ולא ``transition`` של CSS.** ``dark-mode.css`` מגדיר ``transition``
  //    על ``[data-theme="dark"] *`` (ועל שאר הערכות הכהות), בספציפיות של מחלקה אחת ואחרי קובצי
  //    הרכיבים — כלומר ``transition`` שנכתב על מחלקה נדרס בשקט בכל הערכות הכהות. אנימציה
  //    של ``Element.animate`` אינה נוגעת בתכונה ``transition`` בכלל.
  //    **החריג: ``transition`` ב-``style`` של האלמנט.** הכלל של ``dark-mode.css`` אינו ``!important``,
  //    ולכן ``style`` גובר עליו בכל ערכה. ``transition`` כזה מתחיל מהערך שרואים כשהיעד מתחלף באמצע,
  //    בלי לקרוא אותו — ולכן משתמשים בו כשההיפוך באמצע התנועה הוא העיקר: חלון התיאור בעמוד האוספים
  //    (``openDescriptionModal`` ב-``collections.js``, התזמונים ``desc*`` למטה).
  // ---------------------------------------------------------------------------

  /**
   * התזמונים של האנימציות שרק ה-JS מריץ — המקום היחיד שבו הם כתובים. המספרים והעקומות
   * נלקחו מהפתק "אנימציות לCk" (רכיבי React: ``sidebar-collapse``, ``expand-card``,
   * ``morph-popover``). ``step`` הוא ההשהיה בין פריט לפריט, ו-``maxIndex`` עוצר את ההשהיה
   * המצטברת, כדי שרשימה ארוכה לא תיכנס במשך שניות. עקומה שה-y שלה מעל 1 היא שעושה את הקפיץ:
   * התנועה עוברת מעט את היעד וחוזרת.
   *
   * **שם לכל רכיב, גם כשהערכים זהים** (``noteFold`` ו-``groupFold``, וצעד בצ'קליסט "צעדים ראשונים" —
   * ``step*`` — עם הערכים של ``noteFold``, ``noteContent`` ו-``groupChevron``): כך אפשר לכוונן רכיב
   * אחד בלי לשנות את האחרים.
   *
   * **הכניסה של פריטי תפריט (``spring-dropdown``) אינה כאן.** היא רצה גם מ-CSS (האפשרויות של
   * ``.spring-select``), ולכן התזמון שלה כתוב בטוקנים ``--motion-menu-*`` ב-``animations.css``,
   * ו-``menuMotion`` קורא אותם משם.
   */
  const MOTION = Object.freeze({
    noteFold: Object.freeze({ duration: 500, easing: 'cubic-bezier(.2, 1.3, .3, 1)' }),
    noteContent: Object.freeze({ duration: 250, easing: 'ease' }),
    groupFold: Object.freeze({ duration: 500, easing: 'cubic-bezier(.2, 1.3, .3, 1)' }),
    groupChevron: Object.freeze({ duration: 400, easing: 'cubic-bezier(.4, 0, .2, 1)' }),
    groupRow: Object.freeze({ duration: 400, easing: 'cubic-bezier(.2, 1.4, .3, 1)', step: 60, maxIndex: 7 }),
    groupRowFade: Object.freeze({ duration: 300, easing: 'ease', step: 60, maxIndex: 7 }),
    stepFold: Object.freeze({ duration: 500, easing: 'cubic-bezier(.2, 1.3, .3, 1)' }),
    stepContent: Object.freeze({ duration: 250, easing: 'ease' }),
    stepChevron: Object.freeze({ duration: 400, easing: 'cubic-bezier(.4, 0, .2, 1)' }),
    morph: Object.freeze({ duration: 500, easing: 'cubic-bezier(.2, 1.35, .3, 1)' }),
    morphContent: Object.freeze({ duration: 300, easing: 'ease', delay: 180 }),
    morphBackdrop: Object.freeze({ duration: 300, easing: 'ease' }),
    // הכפתור "בקשו מהסוכן לחלץ" בחיפוש בתיעוד (``global_search.js``). ``extractPress`` — הקפיצה בלחיצה, מ-``command-button``
    // של finesse: הכפתור עולה ל-``scale`` במשך ``rise``, נשאר שם, ויורד באותו משך בסוף ``duration``. בקומפוננטה זה
    // ``transition`` של Tailwind, שמשכו 150ms (``--default-transition-duration`` ב-tailwindcss 4.1.11, ו-``transitionDuration``
    // ב-3.4.17), ו-``setTimeout`` של 650ms שמחזיר את היעד ל-1 — כלומר 650 ועוד 150 של הירידה. ``easing`` חל על כל אחד
    // מהשלבים, ולא על האנימציה כולה. ``extractMorph`` ו-``extractMorphContent`` — הכפתור מתכווץ לרוחב של "מחלץ" וחוזר,
    // והתוכן מופיע בהדרגה: הערכים של ``morph`` ו-``morphContent`` (``morph-popover``). ``extractCollapse`` — כשהכפתור
    // יורד מהמסך אחרי תשובה, השורה שלו מתקפלת: ``sidebar-collapse`` של finesse, ‏``.5s`` ו-``cubic-bezier(.2,1.3,.3,1)``,
    // כמו ``noteFold`` ו-``groupFold``.
    extractPress: Object.freeze({ duration: 800, easing: 'cubic-bezier(.2, 1.6, .3, 1)', rise: 150, scale: 1.06 }),
    extractMorph: Object.freeze({ duration: 500, easing: 'cubic-bezier(.2, 1.35, .3, 1)' }),
    extractMorphContent: Object.freeze({ duration: 300, easing: 'ease', delay: 180 }),
    extractCollapse: Object.freeze({ duration: 500, easing: 'cubic-bezier(.2, 1.3, .3, 1)' }),
    // שאלת "למחוק?" של תגובה בשרשור צומחת מתוך הפח (``_morphDeleteConfirm`` ב-``sticky-notes.js``, דרך
    // ``morphFromRect``): ``morph-tooltip`` של finesse — ‏420ms ו-``cubic-bezier(.2,1.25,.3,1)`` ב-``tip.animate``
    // של הקומפוננטה (נקרא ב-4.12.2026 מ-``morph-tooltip.tsx`` דרך ``get_component`` של finesse). השקיפות שהיא
    // מוסיפה (מ-0.6) אינה כאן: ``morphFromRect`` מזיז, מגדיל ומעגל פינות בלבד.
    commentConfirm: Object.freeze({ duration: 420, easing: 'cubic-bezier(.2, 1.25, .3, 1)' }),
    // ההודעות שבסיכום השחזור בהגדרות (``toggleRestoreMessages`` ב-``settings.html``): ``expand-card`` של finesse — הקופסה
    // ``.5s`` ו-``cubic-bezier(.2,1.3,.3,1)``; החץ ``.4s`` ב-``transition-transform`` של Tailwind, שה-easing שלו
    // ``cubic-bezier(.4,0,.2,1)``; והשורות ``transform .4s cubic-bezier(.2,1.4,.3,1)`` ו-``opacity .3s``, בהשהיה של 60ms
    // לשורה (נקרא ב-13.12.2026 מ-``expand-card.tsx`` דרך ``get_component`` של finesse). ``maxIndex`` כמו ב-``groupRow``:
    // הרשימה יכולה להיות ארוכה, ושורה עשרים לא מחכה שנייה לתורה.
    restoreFold: Object.freeze({ duration: 500, easing: 'cubic-bezier(.2, 1.3, .3, 1)' }),
    restoreChevron: Object.freeze({ duration: 400, easing: 'cubic-bezier(.4, 0, .2, 1)' }),
    restoreRow: Object.freeze({ duration: 400, easing: 'cubic-bezier(.2, 1.4, .3, 1)', step: 60, maxIndex: 7 }),
    restoreRowFade: Object.freeze({ duration: 300, easing: 'ease', step: 60, maxIndex: 7 }),
    // החותמת "הוחלט בלעדיך" על פתק (``sticky-notes.js``). ``stampFlight`` — בנגיעה הראשונה בפתק היא עפה בקשת קצרה מעל
    // הטקסט לשורת השם (``_stampLand``): המשך — "בערך 0.45 שניות" מהפתק שבו המשתמש אפיין אותה ב-Ck; ``lift`` — כמה פיקסלים
    // אמצע הקשת עולה מעל הקו הישר. ``stampPress`` — הנעיצה בכיבוי (``_stampPress``): 0.4 שניות ו-``cubic-bezier(.5,0,.3,1.4)``
    // מאותו אפיון. ``stampFade`` — ההיעלמות ההדרגתית שאחרי הנעיצה: האפיון אומר רק "ואז היעלמות הדרגתית", ו-220ms עם ``ease``
    // הם ערך שנבחר במימוש, ולא מהאפיון. ``stampSpark`` — הניצוצות כשהחותמת נוחתת (``_stampSparks``),
    // מ-``spark-badge`` של finesse (נקרא ב-15.12.2026 דרך ``get_component``): ``count`` הוא מספר הניצוצות שם (14). שם
    // הם חגים בלולאה אינסופית על קנבס; כאן — הבזק אחד שנגמר.
    stampFlight: Object.freeze({ duration: 450, easing: 'cubic-bezier(.3, .7, .3, 1)', lift: 28 }),
    stampPress: Object.freeze({ duration: 400, easing: 'cubic-bezier(.5, 0, .3, 1.4)' }),
    stampFade: Object.freeze({ duration: 220, easing: 'ease' }),
    stampSpark: Object.freeze({ duration: 900, easing: 'linear', count: 14 }),
    // **פס מספרי השורות בעמודי העריכה וההעלאה** (``toggleGutter`` ב-``editor-manager.js``) — כשמציגים אותו שוב הוא נכנס מהצד
    // שלו. ההסתרה מיידית. הכרעת המשתמש (27.12.2026).
    gutterIn: Object.freeze({ duration: 180, easing: 'ease-out' }),
    // **מגירת ההתראות בתפריט "MD"** (``setSheet`` ב-``markdown-toolbar.js``): "מגירה שעולה מלמטה" מ-``motion-gallery.html``
    // ב-Ck — ``--t-med`` ו-``--ease-out`` שם. אותו תזמון לעלייה, לירידה ולחזרה למקום אחרי גרירה קצרה.
    mdSheet: Object.freeze({ duration: 380, easing: 'cubic-bezier(.22, 1, .36, 1)' }),
    // **הקפיצה של "עצר ומחכה לך"** — כשתגובה מסומנת מגיעה בעמוד פתוח, הנקודה (ובחלונית פתוחה גם התווית) נכנסת בקפיצה אחת
    // (``_knockPop`` ב-``sticky-notes.js``): ``bellPop`` של ``bell-button`` ב-finesse — ``scale(.4)`` ← ``scale(1)``,
    // ``.4s cubic-bezier(.2,1.8,.3,1)`` (נקרא ב-17.12.2026 מ-``bell-button.tsx`` דרך ``get_component`` של finesse). ``from``
    // הוא קנה המידה שממנו היא מתחילה. פעם אחת לכל הגעה — מעבר מצב, ולא הדפיקה עצמה, שהיא ``animation`` של CSS.
    knockPop: Object.freeze({ duration: 400, easing: 'cubic-bezier(.2, 1.8, .3, 1)', from: 0.4 }),
    // **ההתפוררות של פתק שנמחק** (``crumbleNote`` ב-``utils/note-paper.js``): "נמחק לתמיד" (``.fx-dust``) ממילון התנועה של
    // המשתמש, והמספרים מהקוד שהמשתמש מסר בפתק "מחיקת פתק: התפוררות ל-300 חתיכות" ב-Ck (18.12.2026) — שם נאמר שהכמות,
    // הכיוון והזמנים הם העיקר, ולא משנים אותם. ``pieces`` — היעד למספר החתיכות, בכל גודל של פתק: הרשת מעוגלת לחתיכות כמעט
    // ריבועיות, ולכן המספר בפועל קרוב אליו ולא בדיוק (``crumbleNote``). ``wipe`` — המשך של ההעתק שנמחק מימין לשמאל.
    // ``appear`` — החלק של כל אנימציה שבו ההעתק עוד שלם והחתיכה מופיעה במקומה. ``duration`` ו-``easing`` — של כל חתיכה.
    // ``stagger`` — ההשהיה של העמודה השמאלית ביותר (הימנית מתחילה ב-0), ``jitter`` — עוד השהיה אקראית לכל חתיכה, שמפזרת
    // את קצה הגל: בפתק בצורה רגילה היא גדולה מהמרווח בין עמודות, ולכן החתיכות אינן יוצאות עמודה אחרי עמודה (בפתק צר וגבוה
    // מאוד יש מעט עמודות והמרווח גדל — ``crumbleNote``). ``driftX`` ו-``driftY`` — הטווח, בפיקסלים, שאליו חתיכה נסחפת
    // (שלילי — שמאלה ולמעלה), ו-``turn`` — הסיבוב המרבי שלה במעלות.
    noteCrumble: Object.freeze({
      pieces: 300, wipe: 700, appear: 0.05, duration: 800, easing: 'ease-out', stagger: 585, jitter: 120,
      driftX: Object.freeze([-80, -20]), driftY: Object.freeze([-60, 30]), turn: 180,
    }),
    // **צבע שנבחר ב-🎨 נזרק מהחלון אל הפתק ונמשך עליו במכחול** (``preparePaintThrow``, ``throwPaint`` ו-``coverForPaint``
    // ב-``utils/note-paper.js``): "נצבע מחדש" (``.fx-paint``) ממילון התנועה של המשתמש, עם זריקה לפניו. המספרים מהפתק "צבע של
    // פתק: נזרק מהחלון ונמשך במכחול" ב-Ck (19.12.2026) — המשתמש ראה הדגמה ואישר את המראה, את המסלול ואת הזמנים, ולכן לא
    // משנים אותם. ``flight`` — משך המעוף מהמשבצת לפתק: ``base`` ועוד ``perPx`` לכל פיקסל של מרחק, בין ``min`` ל-``max``.
    // ``lift`` — כמה פיקסלים אמצע הקשת עולה מעל הקו הישר, לפי אותה צורה. ``windowFade`` — ההעתק של החלון מתעמעם (החלון
    // עצמו כבר ירד). ``absorb`` — הטיפה נבלעת בפתק אחרי הנחיתה. ``stroke`` — המכחול כולו, ו-``travel`` — החלק ממנו שבו
    // הוא מגיע עד הנקודה הרחוקה ביותר; השאר הוא הזמן שבו הפינה האחרונה "מתייבשת" לצבע הסופי. ``inset`` — כמה פיקסלים
    // מהקצה הגלוי של הפתק, לכל הפחות, הצבע נוחת (בפתק נמוך — באמצע הגובה).
    notePaint: Object.freeze({
      flight: Object.freeze({ base: 190, perPx: 0.28, min: 220, max: 330 }),
      lift: Object.freeze({ perPx: 0.22, min: 40, max: 80 }),
      windowFade: 130, absorb: 80, stroke: 460, travel: 0.8, inset: 30,
    }),
    // **חלון התיאור בעמוד האוספים** (``openDescriptionModal`` ב-``collections.js``): ``MorphTooltip`` בגרסה המשופרת שהמשתמש
    // מסר בשיחה (19.12.2026) — צורה אחת שצומחת מ-ℹ️ אל מרכז המסך ונמסה לתוכו בחזרה, ובסגירה שתי הפינות התחתונות שלה
    // נגררות אחריה כטיפות. אלה ``transition`` ב-``style`` (החריג של הכלל השלישי למעלה). ``descOpen`` ו-``descClose`` —
    // ``OPEN`` ו-``CLOSE`` של הרכיב, לקופסה ולפינות; בפתיחה גם הטיפות נעות ב-``descOpen``, באותו זמן ובאותה עקומה כמו
    // החלון, אחרת הן נשארות מאחור (הערת המשתמש). ``descDropClose`` — הטיפות בסגירה: המשך הוא ``descClose`` ועוד
    // ``lateOver`` חלקי המרחק שהטיפה עוברת בפיקסלים, עד ``lateMax`` — איחור קבוע, כמו ברכיב, מנתק טיפה שדרכה ארוכה (הערת
    // המשתמש, והמספרים שלו). **והעקומה היא של ``descClose``, ולא ``cubic-bezier(.5,0,.3,1)`` של הרכיב:** עם עקומה אחרת
    // מהגוף, הפער ביניהם גדל עם אורך הדרך, ובחלון שנוחת במרכז הדרך ארוכה — בטאבלט מדומה הטיפות התנתקו עד 129 פיקסלים
    // מהגוף, ובעקומה של הגוף לא יותר מ-4 (נמדד ב-19.12.2026; ``test_drops_trail_the_body_without_breaking_away``).
    // ``descWordsIn`` ו-``descWordsOut`` — התוכן (``fade`` לשקיפות, ו-``grow``
    // או ``shrink`` לקנה המידה, מ-``from`` או עד ``to``); ``descGlyphHide`` — הסימן ב-ℹ️ כשהחלון יוצא ממנו, ו-``hideAfter``
    // הוא מתי ℹ️ עצמו נעלם; ``descGlyphShow`` — הסימן חוזר, והצורה נמסה לתוכו באותו זמן.
    descOpen: Object.freeze({ duration: 420, easing: 'cubic-bezier(.2, 1.25, .3, 1)' }),
    descClose: Object.freeze({ duration: 320, easing: 'cubic-bezier(.4, 0, .2, 1)' }),
    descDropClose: Object.freeze({ lateOver: 13000, lateMax: 120 }),
    descWordsIn: Object.freeze({ fade: 200, fadeDelay: 140, grow: 300, growEasing: 'ease-out', growDelay: 80, from: 0.8 }),
    descWordsOut: Object.freeze({ fade: 120, shrink: 200, shrinkEasing: 'ease-in', to: 0.8 }),
    descGlyphHide: Object.freeze({ fade: 100, shrink: 120, to: 0.5, hideAfter: 120 }),
    descGlyphShow: Object.freeze({ duration: 180, easing: 'ease-out' }),
    // **פתק חדש יוצא מ-➕ או מ"הוסיפו פתק ראשון"** (``_growNoteFrom`` ב-``sticky-notes.js``, דרך ``springFromRect``): הפתק
    // הקטן שבאייקון גדל ונוסע אל המקום של הפתק החדש. המספרים מהפתק "פתק חדש יוצא מהכפתור" ב-Ck (20.12.2026) — המשתמש השווה
    // בהדגמה בין העקומה של ``morph-popover`` של finesse לבין זו, ובחר בזו ("יציאה מורגשת"), ולכן לא משנים אותם. ``morph``
    // שלמעלה לא מתאים כאן: העקומה שלו עוברת 87% מהדרך ב-100 האלפיות הראשונות, וכשהפתק גדל פי 17 ונוסע לאורך המסך רואים
    // אותו מגיע ולא רואים אותו יוצא.
    //
    // ``noteBirth`` — **עלייה** (``rise``) עד ``peakAt`` אלפיות, אל ``peak`` מהגודל הסופי, ואחריה **הירגעות** (``settle``)
    // בחזרה ל-1 עד ``duration``. ``rise`` ו-``settle`` הן ארבע נקודות הבקרה של עקומת בזייה, כמו ב-``cubic-bezier()``.
    // ``radiusFrom`` — הפינות מתחילות פי ``radiusFrom`` מהרדיוס הסופי, ויורדות יחד עם ההתקדמות; כשהקפיץ עובר את הגודל
    // הסופי החישוב יוצא שלילי ונעצר באפס, ולכן הפתק מגיע עם פינות מרובעות לגמרי ורק אז הן מתעגלות. ``frames`` — כמה
    // פריימים נדגמים מהעקומה (במרווח שווה, עם ``easing: 'linear'`` ביניהם). ``noteBirthContent`` — התוכן של הפתק מופיע
    // בהדרגה; ה-``easing`` לא נקבע בפתק, ונלקח מ-``morphContent``, של ``morph-popover`` שהתנועה הזו נשענת עליו.
    // ``noteBirthPress`` — הכפתור בלחיצה מתכווץ ל-``scale`` וחוזר, לפני שהשרת ענה.
    noteBirth: Object.freeze({
      duration: 650, peakAt: 380, peak: 1.041,
      rise: Object.freeze([0.45, 0, 0.25, 1]), settle: Object.freeze([0.4, 0, 0.5, 1]),
      radiusFrom: 55.5, frames: 81,
    }),
    noteBirthContent: Object.freeze({ duration: 300, delay: 330, easing: 'ease' }),
    noteBirthPress: Object.freeze({ duration: 220, easing: 'ease-out', scale: 0.9 }),
    // **"הועתק ללוח" בחלון השיתוף** (``markCopied`` ב-``share-link.js``): ``.fx-copied`` ממילון התנועה של המשתמש — שכבה
    // בצורת הכפתור קופצת ממנו ונעלמת: ``@keyframes fx-copied-lift`` שם, ``opacity: .9`` ← ``0`` ו-``translate(0,0)`` ←
    // ``translate(-7px,-7px)``, ‏``.55s ease-out`` (נקרא ב-21.12.2026 מ-``מילון_התנועה.html`` ב-Ck). ``lift`` — הפיקסלים
    // בכל ציר, למעלה ושמאלה; ``fromOpacity`` — השקיפות שבה השכבה מתחילה.
    shareCopied: Object.freeze({ duration: 550, easing: 'ease-out', lift: 7, fromOpacity: 0.9 }),
    // **"הטקסט הקודם שמור כאן" בעורך הציבורי** (``createRestore`` ב-``editor-tidy.js``): "הודעה קופצת עם ביטול" מ-
    // ``motion-gallery.html`` ב-Ck (נקרא ב-25.12.2026) — העלייה ב-``--t-med`` וב-``--ease-spring`` שם, והשקיפות ב-
    // ``--t-fast`` וב-``--ease-out``. בלי פס הזמן שמתרוקן: ההודעה הזו לא נעלמת לפי זמן.
    restoreRise: Object.freeze({ duration: 380, easing: 'cubic-bezier(.34, 1.45, .64, 1)' }),
    restoreFade: Object.freeze({ duration: 180, easing: 'cubic-bezier(.22, 1, .36, 1)' }),
    // **הכרטיס "גיבוי אוטומטי ל-Drive"** (``drive-backup-card.js``), שני ערכים מהמוקאפ שאמיר אישר (30.12.2026).
    // ``driveKeepRoll`` — המספר ב"לשמור לפחות" מתגלגל בכיוון השינוי. ``driveRowLeave`` — גיבוי שעבר לפח של Drive יוצא
    // הצידה ונמוג; ``shift`` — כמה פיקסלים, בכיוון סוף השורה: מה שאפשר לשחזר זז, ולא מתפורר (``מילון_התנועה.html`` ב-Ck).
    driveKeepRoll: Object.freeze({ duration: 320, easing: 'cubic-bezier(.34, 1.4, .64, 1)' }),
    driveRowLeave: Object.freeze({ duration: 360, easing: 'ease', shift: 32 }),
    // **כרטיס שנבחר בבחירה מרובה שוקע, וחוזר כשהבחירה מתבטלת** (``setCardSelected`` ב-``multi-select.js``): "אלה אצלך ביד"
    // (``.fx-picked``) מ-``מילון_התנועה.html`` ב-Ck — המשך והעקומה של ``.tile`` שם (נקרא ב-31.12.2026). כמה הוא שוקע כתוב
    // ב-``multi-select.css``, על ``.file-card.selected``.
    filePick: Object.freeze({ duration: 300, easing: 'cubic-bezier(.3, 1.7, .5, 1)' }),
    // **הערכה של העורך הציבורי מתחלפת בלחיצה** (``editor-theme.js``): "נצבע מחדש" (``.fx-paint``) ממילון התנועה של המשתמש, על
    // כל העמוד — הצבע החדש יוצא מהכפתור ומכסה את השאר. המשך והעקומה מהפתק "העורך הציבורי: ערכה בהירה לצד הכהה" ב-Ck
    // (1.1.2027), שלקח אותם מהמימוש שכבר רץ אצל המשתמש ב-EmailFlow.
    themePaint: Object.freeze({ duration: 550, easing: 'cubic-bezier(.45, 0, .25, 1)' }),
    // **"הצג עוד" בתיאור שבעמוד הקובץ** (``file-description.js``): "אקורדיון נושם" מ-``motion-gallery.html`` ב-Ck — הגובה של
    // ``.acc-body`` שם, ``--t-med`` ו-``--ease-inout`` (נקרא ב-2.1.2027). בלי קפיץ: זו פסקה, ועקומה שעוברת את היעד הייתה
    // פותחת לרגע רווח ריק מתחתיה.
    fileDescFold: Object.freeze({ duration: 380, easing: 'cubic-bezier(.65, 0, .35, 1)' }),
    // **עמוד הבית** (``webapp/static_build/home-notes/page.mjs``), מההדגמה שאמיר אישר (``home-notes-demo.html`` ב-Ck,
    // 2.1.2027). ``homeTug`` — פתק נמשך קלות כשהחוט נכנס אליו. ``homeGone`` — המקום הריק של פתק שנמחק מופיע רק כשהאבק
    // שוקע, ולכן רוב המשך הוא המתנה, שכתובה בפריימים. ``homeBack`` — הפתק חוזר למקומו.
    homeTug: Object.freeze({ duration: 340, easing: 'ease-out' }),
    homeGone: Object.freeze({ duration: 1500, easing: 'linear' }),
    homeBack: Object.freeze({ duration: 260, easing: 'ease-out' }),
  });

  /**
   * האם המשתמש ביקש פחות תנועה (``prefers-reduced-motion: reduce``).
   *
   * **צריך את זה ב-JS, ולא רק ב-CSS.** הכלל הגלובלי ב-``animations.css`` מקצר
   * ``animation-duration`` ו-``transition-duration``, אבל לא נוגע ב-``animation-delay``
   * ולא באנימציות של ``Element.animate`` — אלה אינן נשלטות מגיליון הסגנונות.
   */
  function prefersReducedMotion() {
    return typeof window.matchMedia === 'function'
      && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }

  /** אפשר להנפיש את ``el``: יש ``Element.animate``, והמשתמש לא ביקש פחות תנועה. */
  function canAnimate(el) {
    return !!el && typeof el.animate === 'function' && !prefersReducedMotion();
  }

  /**
   * ההזזה וההגדלה שמניחות את המלבן ``from`` על המלבן ``to``: מרכז אל מרכז, ויחס גדלים
   * בכל ציר. ``translate(dx, dy) scale(sx, sy)`` על אלמנט שהקופסה שלו היא ``from``, עם
   * ``transform-origin`` של ברירת המחדל (המרכז), מצייר אותו במקום ובגודל של ``to``.
   *
   * **הפרש בין שני מלבנים שנמדדו, ולא נוסחה לפי ``direction``** — ולכן נכון בעמוד שנפרש
   * מימין לשמאל ובעמוד שנפרש משמאל לימין באותה מידה (H7).
   */
  function rectDelta(from, to) {
    return {
      dx: (to.left + to.width / 2) - (from.left + from.width / 2),
      dy: (to.top + to.height / 2) - (from.top + from.height / 2),
      sx: to.width / from.width,
      sy: to.height / from.height,
    };
  }

  /**
   * מפעיל את ``keyframes`` על כל אחד מ-``nodes``, בהשהיה מדורגת: הפריט ה-i מתחיל אחרי
   * ``delay + min(i, maxIndex) × step``. מחזיר את האנימציות שהופעלו — רשימה ריקה כשאי אפשר
   * להנפיש. ``fill: 'backwards'``: בזמן ההמתנה הפריט מוצג במצב של המסגרת הראשונה.
   */
  function play(nodes, keyframes, timing) {
    const t = timing || {};
    // תזמון בלי משך — למשל טוקן CSS שלא נטען בעמוד — אינו אנימציה. בלי הבדיקה ``animate``
    // היה מקבל משך לא מוגדר, כלומר אפס, והפריט היה "מונפש" בלי לזוז.
    if (!Number.isFinite(t.duration)) return [];
    const step = Number(t.step) || 0;
    const base = Number(t.delay) || 0;
    const maxIndex = Number.isFinite(t.maxIndex) ? t.maxIndex : Infinity;
    const out = [];
    Array.from(nodes || []).forEach((node, i) => {
      if (!canAnimate(node)) return;
      out.push(node.animate(keyframes, {
        duration: t.duration,
        easing: t.easing,
        delay: base + Math.min(i, maxIndex) * step,
        fill: 'backwards',
      }));
    });
    return out;
  }

  /**
   * מילישניות מערך זמן של CSS: ``500ms`` או ``.25s``. ``NaN`` לכל דבר אחר — גם למחרוזת ריקה, שהיא
   * מה ש-``getPropertyValue`` מחזיר על טוקן שאינו מוגדר.
   */
  function cssTimeMs(value) {
    const m = /^(-?\d*\.?\d+)(ms|s)$/.exec(String(value || '').trim());
    if (!m) return NaN;
    return parseFloat(m[1]) * (m[2] === 's' ? 1000 : 1);
  }

  /**
   * התזמון של כניסת פריטי תפריט, מהטוקנים ``--motion-menu-*`` ב-``animations.css`` — כלומר מאותו
   * מקור שה-CSS נשען עליו. ``null`` כשהטוקנים לא נמצאו (עמוד שלא טען את ``animations.css``).
   *
   * **נקרא בכל קריאה, ולא פעם אחת בטעינה.** הקובץ הזה נטען עם ``defer``, וקריאה אחת בטעינה הייתה
   * תלויה בכך שגיליון הסגנונות כבר הוחל — וקריאה של כמה טוקנים בפתיחת תפריט זולה.
   */
  function menuMotion() {
    const cs = window.getComputedStyle(document.documentElement);
    const token = (name) => cs.getPropertyValue(`--motion-menu-${name}`).trim();
    const motion = {
      from: token('from'),
      duration: cssTimeMs(token('duration')),
      easing: token('ease'),
      step: cssTimeMs(token('step')),
      fadeDuration: cssTimeMs(token('fade-duration')),
      fadeEasing: token('fade-ease'),
    };
    if (!motion.from || !motion.easing || !motion.fadeEasing
        || ![motion.duration, motion.step, motion.fadeDuration].every(Number.isFinite)) {
      return null;
    }
    return Object.freeze(motion);
  }

  /**
   * כניסה של פריטי תפריט (``spring-dropdown``): כל פריט נכנס מעט מלמעלה ומוקטן ונוחת בקפיץ, ודוהה
   * פנימה בתזמון קצר משלו, בהשהיה ``step`` אחרי הקודם. הסדר הוא הסדר של ``items`` — מי שרוצה
   * שהכניסה תתחיל ליד הכפתור מסדר קודם ב-``byDistanceFrom``. מחזיר את האנימציות שהופעלו.
   */
  function cascadeMenu(items) {
    const m = menuMotion();
    if (!m) return [];
    return [
      ...play(items, [{ transform: m.from }, { transform: 'none' }],
        { duration: m.duration, easing: m.easing, step: m.step }),
      ...play(items, [{ opacity: 0 }, { opacity: 1 }],
        { duration: m.fadeDuration, easing: m.fadeEasing, step: m.step }),
    ];
  }

  /**
   * ``items`` מסודרים מהקרוב אל הרחוק ממרכז ``anchor`` — מרחק בין מרכזי מלבנים שנמדדו. כך כניסה
   * מדורגת מתחילה ליד הכפתור שפתח את התפריט, בשורה, ברשת ובתפריט שנפתח כלפי מעלה, ונכונה בעמוד
   * שנפרש מימין לשמאל ובעמוד שנפרש משמאל לימין בלי לשאול מה הכיוון (H7). שוויון במרחק נשאר בסדר
   * המקורי (``sort`` יציב).
   */
  function byDistanceFrom(anchor, items) {
    const list = Array.from(items || []);
    if (!anchor || typeof anchor.getBoundingClientRect !== 'function') return list;
    const a = anchor.getBoundingClientRect();
    const ax = a.left + a.width / 2;
    const ay = a.top + a.height / 2;
    return list
      .map((el) => {
        const r = el.getBoundingClientRect();
        return { el, d: Math.hypot(r.left + r.width / 2 - ax, r.top + r.height / 2 - ay) };
      })
      .sort((p, q) => p.d - q.d)
      .map((p) => p.el);
  }

  /**
   * כניסה של פריטי תפריט שמתחילה ליד ``anchor`` — הכפתור שפתח את התפריט — ומתרחקת ממנו:
   * ``cascadeMenu`` על ``items`` אחרי ``byDistanceFrom``.
   */
  function cascadeFrom(anchor, items) {
    return cascadeMenu(byDistanceFrom(anchor, items));
  }

  /**
   * רושם את ``anim`` כאנימציה שרצה עכשיו על ``el`` במפה ``map``, ומוחק אותה משם כשהיא נגמרת —
   * רק אם בינתיים לא נרשמה אחרת במקומה.
   *
   * ``finished`` נדחה ב-``AbortError`` כשהאנימציה מבוטלת (MDN, ``Animation.cancel()``) — וזה בדיוק
   * המקרה של לחיצה חוזרת, שכבר רשמה במקומה אנימציה חדשה. אין כאן כשל לדווח.
   */
  function remember(map, el, anim) {
    map.set(el, anim);
    const forget = () => {
      if (map.get(el) === anim) map.delete(el);
    };
    anim.finished.then(forget, forget);
    return anim;
  }

  /**
   * לכל ציר: התכונה שמונפשת בגדילה, זו שמונפשת בכיווץ, והמפה של האנימציה שרצה עכשיו על כל אלמנט —
   * כדי שלחיצה חוזרת תמשיך מהגודל שרואים. מפה לכל ציר, כי גובה ורוחב של אותו אלמנט זזים בנפרד.
   */
  const SIZE_AXES = Object.freeze({
    height: Object.freeze({ grow: 'height', shrink: 'minHeight', running: new WeakMap() }),
    width: Object.freeze({ grow: 'width', shrink: 'minWidth', running: new WeakMap() }),
  });

  /**
   * מריץ את ``mutate`` — השינוי שמשנה את הגודל של ``el`` בציר ``axis`` (``height`` או ``width``) — ומנפיש
   * את המעבר מהגודל הקודם לחדש. מחזיר את האנימציה, או ``null`` כשאין מה להנפיש. ``mutate`` רץ תמיד,
   * ובאותו רגע. ``animateHeight`` ו-``animateWidth`` הם שני השמות שלה.
   *
   * **גדילה מונפשת ב-``height`` / ``width``, וכיווץ ב-``min-height`` / ``min-width``.** לפי סדר המפל,
   * הצהרות של אנימציה גוברות על הצהרות רגילות של העמוד ומפסידות ל-``!important`` שלו (MDN,
   * "Cascade", הטבלה "Cascading order"). פתק ממוזער נשען על ``height: auto !important``
   * (``sticky-notes.css``), ולכן אנימציה של ``height`` אינה משנה אותו כלל — נמדד בכרומיום:
   * הקופסה נשארה בגובה הכותרת לאורך כל האנימציה. ``min-height`` אינו מוצהר שם, והקופסה היא
   * הגדול מבין הגודל הטבעי לערך המינימלי — כלומר היא יורדת מהגודל הקודם ונעצרת בדיוק
   * בגודל החדש, גם כשעקומת הקפיץ עוברת אותו.
   *
   * ``clip``: ``overflow: hidden`` רק בזמן האנימציה — תכונה בדידה עם אותו ערך בשתי
   * המסגרות מוחזקת לכל אורכה ונעלמת בסופה. בלי זה, תוכן שכבר מוצג במלואו בולט מחוץ לקופסה
   * שעוד גדלה. לא בפתק: ילדים שלו יושבים מחוצה לו בכוונה (``.is-unclipped``).
   *
   * **המדידה היא ``getBoundingClientRect``, ולכן כוללת ``transform`` שרץ על ``el``.** מי שמריץ על אותו
   * אלמנט גם אנימציה של ``transform`` מבטל אותה לפני הקריאה, או מתחיל אותה רק אחריה.
   */
  function animateSize(el, axis, mutate, timing) {
    const t = timing || {};
    const size = SIZE_AXES[axis];
    if (!el || !size) {
      mutate();
      return null;
    }
    // המדידה כוללת אנימציה שעוד רצה, ולכן היא מה שרואים עכשיו. הביטול אחריה: אחרי
    // ``cancel`` הגודל קופץ לערך האמיתי, והמדידה של "אחרי" לא צריכה לכלול את הישנה.
    const from = el.getBoundingClientRect()[axis];
    const running = size.running.get(el);
    if (running) running.cancel();
    mutate();
    const to = el.getBoundingClientRect()[axis];
    // גודל 0 אחרי השינוי הוא קיפול עד הסוף — שורה שהתוכן היחיד שלה יצא (הכפתור "בקשו מהסוכן לחלץ") — והוא מונפש.
    // מה שלא מונפש הוא אלמנט שאחרי השינוי לא מצויר בכלל (``display: none``, ``hidden``): אין לו קופסה
    // (``getClientRects`` ריק), ואנימציה עליו לא הייתה נראית.
    if (!canAnimate(el) || !from || !el.getClientRects().length || Math.abs(to - from) < 1) return null;
    const prop = to > from ? size.grow : size.shrink;
    const first = { [prop]: `${from}px` };
    const last = { [prop]: `${to}px` };
    if (t.clip) {
      first.overflow = 'hidden';
      last.overflow = 'hidden';
    }
    return remember(size.running, el, el.animate([first, last], { duration: t.duration, easing: t.easing }));
  }

  /** ``animateSize`` בציר הגובה. */
  function animateHeight(el, mutate, timing) {
    return animateSize(el, 'height', mutate, timing);
  }

  /** ``animateSize`` בציר הרוחב. */
  function animateWidth(el, mutate, timing) {
    return animateSize(el, 'width', mutate, timing);
  }

  /**
   * הזווית שבה ``el`` מצויר עכשיו, במעלות. היא נקראת מה-``transform`` המחושב, ולכן כוללת סיבוב
   * שעוד רץ עליו.
   *
   * ``getComputedStyle`` מחזיר ``none`` או ``matrix()`` / ``matrix3d()``. את שני האחרונים
   * ``DOMMatrixReadOnly`` מקבל כמחרוזת (MDN, ``DOMMatrixReadOnly()``); ``none`` אינו ברשימה של
   * הפורמטים שם, ולכן הוא נבדק לפני. ``a`` ו-``b`` הם ``m11`` ו-``m12`` — הקוסינוס והסינוס של הסיבוב.
   * הטווח הוא (-90, 270]: ``atan2`` מחזיר זווית שבין 180 ל-270 כשלילית, והיא מועברת לחצי השני.
   */
  function rotationOf(el) {
    const value = window.getComputedStyle(el).transform;
    if (!value || value === 'none') return 0;
    const m = new DOMMatrixReadOnly(value);
    const deg = Math.atan2(m.b, m.a) * 180 / Math.PI;
    return deg <= -90 ? deg + 360 : deg;
  }

  /** אנימציית הסיבוב שרצה עכשיו על כל אלמנט — אותו תפקיד כמו המפות של ``SIZE_AXES``. */
  const rotationAnims = new WeakMap();

  /**
   * מסובב את ``el`` מ-``fromDeg`` אל הזווית שה-CSS קובע לו עכשיו. מחזיר את האנימציה, או ``null``.
   *
   * **``fromDeg`` נמדד ב-``rotationOf`` לפני שינוי המצב, ולא אחריו.** אחרי השינוי הסגנון המחושב
   * כבר שווה ליעד, ואנימציה שהייתה מתחילה ממנו לא הייתה זזה בכלל — נמדד בכרומיום 153 ב-18.11.2026:
   * החץ קפץ מ-180 ל-0 בפריים אחד. והמדידה לפני השינוי כוללת סיבוב שעוד רץ, ולכן לחיצה חוזרת באמצע
   * ממשיכה מהזווית שרואים; עם שתי זוויות קבועות היא קפצה קודם לזווית ההתחלה הקבועה.
   *
   * **היעד נקרא מה-CSS ולא נכתב כאן.** הסיבוב הקודם מבוטל קודם, ואז הסגנון המחושב הוא מצב ה-CSS
   * בלבד, כך שזווית היעד כתובה פעם אחת — בכלל ה-CSS.
   */
  function rotateFrom(el, fromDeg, timing) {
    const t = timing || {};
    if (!el) return null;
    const running = rotationAnims.get(el);
    if (running) running.cancel();
    const toDeg = rotationOf(el);
    if (!canAnimate(el) || Math.abs(toDeg - fromDeg) < 0.5) return null;
    return remember(rotationAnims, el, el.animate([
      { transform: `rotate(${fromDeg}deg)` },
      { transform: `rotate(${toDeg}deg)` },
    ], { duration: t.duration, easing: t.easing }));
  }

  /**
   * ``el`` "צומח" מתוך המלבן ``fromRect`` אל המקום שבו הוא כבר נמצא: מתחיל בגודל ובמיקום
   * של ``fromRect``, בפינות של ``fromRadius``, ומגיע לקופסה ולרדיוס האמיתיים שלו. מחזיר את
   * האנימציה, או ``null`` כשאין ממה לצמוח.
   *
   * **הרדיוס מתוקן לפי ההגדלה.** ``scale`` מכווץ גם את הפינות, ולכן רדיוס שצריך להיראות
   * ``r`` כשהאלמנט מוקטן פי ``sx`` רוחבית ו-``sy`` לגובה נכתב כאליפסה ``r/sx / r/sy``.
   * הרדיוס הסופי נקרא מהפינה העליונה של ``el``: הפונקציה מניחה אלמנט שכל פינותיו שוות.
   */
  function morphFromRect(el, fromRect, fromRadius, timing) {
    const t = timing || {};
    if (!canAnimate(el) || !fromRect || !fromRect.width || !fromRect.height) return null;
    const box = el.getBoundingClientRect();
    if (!box.width || !box.height) return null;
    const d = rectDelta(box, fromRect);
    const r = Number(fromRadius) || 0;
    const finalRadius = window.getComputedStyle(el).borderTopLeftRadius;
    return el.animate([
      {
        transform: `translate(${d.dx}px, ${d.dy}px) scale(${d.sx}, ${d.sy})`,
        borderRadius: `${r / d.sx}px / ${r / d.sy}px`,
      },
      { transform: 'none', borderRadius: finalRadius },
    ], { duration: t.duration, easing: t.easing });
  }

  /**
   * עקומת בזייה כפונקציה: מקבלת התקדמות בזמן ``x`` (0 עד 1) ומחזירה את ``y`` של העקומה באותו ``x`` — מה ש-``cubic-bezier()``
   * עושה ב-CSS. נקודות הקצה קבועות ב-(0, 0) וב-(1, 1), ו-``x1``/``x2`` בטווח [0, 1], ולכן ``x`` של העקומה עולה כל הזמן ולכל
   * ``x`` יש נקודה אחת (CSS Easing Functions 1, §2.2, https://www.w3.org/TR/css-easing-1/#cubic-bezier-easing-functions).
   * ``y`` יכול לצאת מחוץ ל-[0, 1], וזה מה שעושה קפיץ.
   *
   * הפרמטר ``t`` של העקומה נמצא בשיטת ניוטון, ואם היא לא מתכנסת — בחצייה, שתמיד מתכנסת כי ``x`` עולה.
   */
  function cubicBezier(x1, y1, x2, y2) {
    const cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx;
    const cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by;
    const curveX = (t) => ((ax * t + bx) * t + cx) * t;
    const curveY = (t) => ((ay * t + by) * t + cy) * t;
    const slopeX = (t) => (3 * ax * t + 2 * bx) * t + cx;
    const EPS = 1e-7;
    function solve(x) {
      let t = x;
      for (let i = 0; i < 8; i += 1) {
        const err = curveX(t) - x;
        if (Math.abs(err) < EPS) return t;
        const d = slopeX(t);
        if (Math.abs(d) < 1e-6) break;
        t -= err / d;
        if (t < 0 || t > 1) break;
      }
      let lo = 0, hi = 1;
      t = x;
      for (let i = 0; i < 60 && hi - lo > EPS; i += 1) {
        const v = curveX(t);
        if (Math.abs(v - x) < EPS) return t;
        if (v < x) lo = t; else hi = t;
        t = (lo + hi) / 2;
      }
      return t;
    }
    return (x) => (x <= 0 ? 0 : x >= 1 ? 1 : curveY(solve(x)));
  }

  /**
   * ההתקדמות של ``springFromRect`` אחרי ``ms`` אלפיות: 0 בהתחלה, ``peak`` ב-``peakAt``, ו-1 ב-``duration``. עלייה בעקומה
   * ``rise`` ואחריה הירגעות בעקומה ``settle`` (התזמונים — ``MOTION.noteBirth``). מעל 1 — הקפיץ עבר את הגודל הסופי.
   */
  function springProgress(timing, ms) {
    const t = timing;
    if (ms >= t.duration) return 1;
    if (ms <= 0) return 0;
    if (ms < t.peakAt) return t.peak * cubicBezier(...t.rise)(ms / t.peakAt);
    return t.peak - (t.peak - 1) * cubicBezier(...t.settle)((ms - t.peakAt) / (t.duration - t.peakAt));
  }

  /**
   * ``el`` יוצא מהמלבן ``fromRect`` אל המקום שבו הוא כבר נמצא, **בקפיץ ועם פינות שמתגמשות** — התנועה של פתק חדש שיוצא
   * מהכפתור (``MOTION.noteBirth``). מחזיר את האנימציה, או ``null`` כשאין ממה לצאת או שאי אפשר להנפיש.
   *
   * **ולא ``morphFromRect``, משתי סיבות.** היא מקבלת עקומה אחת, וכאן יש שתיים — עלייה אל מעבר לגודל הסופי והירגעות בחזרה
   * (``springProgress``). והיא מתחילה מהרדיוס של מה שהאלמנט יוצא ממנו, בזמן שכאן הפינות מתחילות מכפולה של הרדיוס הסופי
   * (``radiusFrom``) ויורדות עם ההתקדמות עד אפס — רדיוס התחלה קטן, כמו של כפתור, היה מעלים את הרגע שבו הפינות מרובעות.
   *
   * **פריימים במרווח שווה, ו-``linear`` ביניהם** (``frames``): כל פריים הוא הזזה, הגדלה ורדיוס שנגזרים מאותה התקדמות. עם
   * שתי מסגרות ו-``easing`` אחד הרדיוס והגודל היו זזים באותו קצב, והרגע שבו הקפיץ עובר את הגודל הסופי — שבו הפינות
   * נעצרות באפס — לא היה קיים.
   *
   * **הרדיוס אינו מתוקן לפי ההגדלה**, בשונה מ-``morphFromRect``: כך נבנתה התנועה שהמשתמש בחר, והפינות הגדולות על אלמנט
   * מוקטן הן מה שנותן לו את הצורה העגולה שבה הוא יוצא. הרדיוס הסופי נקרא מהפינה העליונה של ``el`` — כמו ב-``morphFromRect``,
   * הפונקציה מניחה אלמנט שכל פינותיו שוות.
   */
  function springFromRect(el, fromRect, timing) {
    const t = timing;
    if (!t || !canAnimate(el) || !fromRect || !fromRect.width || !fromRect.height) return null;
    const box = el.getBoundingClientRect();
    if (!box.width || !box.height) return null;
    const d = rectDelta(box, fromRect);
    const finalRadius = parseFloat(window.getComputedStyle(el).borderTopLeftRadius) || 0;
    const count = Math.max(2, Math.round(t.frames) || 2);
    const frames = [];
    for (let i = 0; i < count; i += 1) {
      const p = springProgress(t, (i / (count - 1)) * t.duration);
      const rest = 1 - p;
      frames.push({
        offset: i / (count - 1),
        transform: `translate(${d.dx * rest}px, ${d.dy * rest}px) scale(${1 - (1 - d.sx) * rest}, ${1 - (1 - d.sy) * rest})`,
        borderRadius: `${Math.max(0, finalRadius * (t.radiusFrom + (1 - t.radiusFrom) * p))}px`,
      });
    }
    return el.animate(frames, { duration: t.duration, easing: 'linear' });
  }

  window.AnimUtils = window.AnimUtils || {};
  window.AnimUtils.MOTION = MOTION;
  window.AnimUtils.prefersReducedMotion = prefersReducedMotion;
  window.AnimUtils.canAnimate = canAnimate;
  window.AnimUtils.rectDelta = rectDelta;
  window.AnimUtils.play = play;
  window.AnimUtils.menuMotion = menuMotion;
  window.AnimUtils.cascadeMenu = cascadeMenu;
  window.AnimUtils.byDistanceFrom = byDistanceFrom;
  window.AnimUtils.cascadeFrom = cascadeFrom;
  window.AnimUtils.animateHeight = animateHeight;
  window.AnimUtils.animateWidth = animateWidth;
  window.AnimUtils.rotationOf = rotationOf;
  window.AnimUtils.rotateFrom = rotateFrom;
  window.AnimUtils.morphFromRect = morphFromRect;
  window.AnimUtils.cubicBezier = cubicBezier;
  window.AnimUtils.springProgress = springProgress;
  window.AnimUtils.springFromRect = springFromRect;
})();
