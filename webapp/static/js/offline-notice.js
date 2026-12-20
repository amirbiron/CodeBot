/**
 * **ההודעה "אין חיבור לשרת" — הרכיב, הטקסטים והקצב, במקום אחד לכל העמודים.**
 *
 * בסוף כל דיפלוי יש בערך דקה בלי חיבור לשרת. ההודעה אומרת למי שעורך מה קורה, מה לעשות וכמה זמן זה לוקח, ואינה מסתירה
 * תוכן. שני צרכנים: הפתקים (``sticky-notes.js`` — בלוח, על מסמך ומעל עמוד הקבצים) ועמודי המסמך (``editor-offline-notice.js``
 * — ``/upload`` ו-``/edit/<file_id>``). מה שנשאר אצל כל צרכן הוא **איך יודעים שיש ניתוק, ואיפה ההודעה יושבת**: הוא קורא
 * ל-``offline()`` כשהשמירה נכשלה בגלל ניתוק, ל-``reconnected()`` כשהשרת אישר, ול-``dismiss()`` כשהשרת ענה בלי לשמור, ומוסר
 * מיקום — ``cornerLocator`` (פינה פנויה של המסך) או ``slotLocator`` (המקום הראשון שנראה מתוך רשימה).
 *
 * **מה כאן:**
 *
 * - **הטקסטים** — הכותרת ("אין חיבור לשרת", "אין חיבור לאינטרנט", "מחובר שוב") והשורות שמתחלפות מתחתיה. ``navigator.onLine``
 *   ``false`` פירושו שהאינטרנט נפל אצל המשתמש, ולא השרת: הכותרת אחרת, ומוצגות רק שורות הפתיחה (``LEAD``), כי שורות הדיפלוי
 *   אינן נכונות אז. ``true`` אינו מוכיח שיש חיבור, ולכן הוא אינו ראיה לכלום.
 * - **הקצב** — ``LINE_MS`` לשורה, פעם אחת לפי הסדר, והשורה האחרונה נשארת. השורה נגזרת **מהזמן שעבר מתחילת הניתוק**
 *   (``lineIndexAt``), ולכן הודעה שנעלמה כי לא היה לה מקום, וחזרה, ממשיכה מאיפה שהזמן הגיע. ניתוק חדש — אחרי שהחיבור חזר,
 *   או כשהסוג התחלף (שרת ↔ אינטרנט) — מתחיל מהשורה הראשונה.
 * - **החזרה** — "מחובר שוב" עם ``BACK_LINE``, ואחרי ``BACK_MS`` ההודעה יוצאת. ניתוק שחוזר בזמן הזה מבטל את היציאה.
 * - **מה נחשב ניתוק** (``isDisconnectStatus``) — 502, 503 ו-504. 500 ו-4xx אינם ניתוק: השרת ענה. בקשה שלא הושלמה (שגיאת רשת,
 *   תקרת זמן) היא ניתוק אצל הצרכן, שתופס אותה.
 * - **המיקום** — הבדיקה של "יש מקום" נעשית לפי **הגודל הכי גדול** שההודעה יכולה להגיע אליו, עם כל הכותרות והשורות
 *   (``maxSize``, נמדד מה-CSS ולא כתוב כאן): בדיקה לפי השורה שמוצגת עכשיו הייתה נותנת לשורה ארוכה לגדול באמצע לתוך פתק או
 *   כפתור.
 *
 * **ה-DOM, ולמה כך.** בלי ``<p>`` ובלי ``<button>``: קבצי הערכות צובעים את שניהם לפי סוג האלמנט, וזה היה דורס את הצבעים
 * הקבועים (``offline-notice.css``). ``hidden`` אחרי היציאה, ולא רק שקיפות — קורא מסך מצא הודעה שקופה. ההודעה נבנית בפעם
 * הראשונה שצריך אותה, ומתפרסמת (``el``) רק כשהיא שלמה (K15).
 *
 * **מה קורא מסך שומע** (``spokenFor``): אזור הסטטוס (``role="status"`` על הכותרת) מכריז על הכותרת **ועל מה לעשות** — שורות
 * הפתיחה (``LEAD``), או מה שמתחת ל"מחובר שוב" — בטקסט שמוסתר מהעין בתוך הכותרת עצמה. השורה שמתחלפת נשארת ``aria-hidden``:
 * הכרזה בכל החלפת שורה, על השורות של הדיפלוי, הייתה מציפה. ההכרזה מתעדכנת רק כשהמצב משתנה (ניתוק, סוג, חזרה).
 *
 * **הבדיקה החוזרת של המקום** רצה בפריים אחד לכל היותר, וכל עוד ההודעה פעילה בלבד: גלילה (של העמוד ושל כל גולל — ``scroll``
 * בשלב הלכידה), שינוי גודל, ``visualViewport`` (מקלדת, זום), מסך מלא, ``online``/``offline``, ושינוי ב-DOM של העמוד (פתק שנגרר,
 * שינה גודל, נוסף או ירד; שורה שנשברה). שינויים בתוך ההודעה עצמה אינם מעירים אותה.
 *
 * הקובץ מגדיר בלבד: שום דבר אינו רץ בטעינה. ``tests/offline-notice.test.js`` בודק את הפונקציות והרכיב.
 */
(function () {
  'use strict';

  if (typeof window === 'undefined') return;

  //: כמה זמן כל שורה מוצגת.
  const LINE_MS = 2400;
  //: כמה זמן "מחובר שוב" מוצג לפני שההודעה יוצאת.
  const BACK_MS = 2800;
  //: המרחק של ההודעה מקצה המסך בפינה, ומהדברים שלידה כשהיא יושבת בתוך שורה.
  const CORNER_GAP_PX = 12;
  const SLOT_GAP_PX = 8;

  const TITLE = Object.freeze({
    server: 'אין חיבור לשרת',
    internet: 'אין חיבור לאינטרנט',
    back: 'מחובר שוב',
  });

  //: השורות של הדיפלוי — משותפות לפתקים ולעמודי המסמך, מ"השרת כרגע מתעדכן" ועד הסוף.
  const SERVER_LINES = Object.freeze([
    'השרת כרגע מתעדכן',
    'זה לוקח בערך דקה',
    'פיצ\'ר חדש נכנס',
    'או תיקון חשוב',
    'CodeKeeper עומד בזמנים',
    'אחרת תגישו תלונה',
    'אולי תקבלו תג פרימיום כפיצוי',
    'שוקלים להוסיף כאן מוזיקת המתנה',
    'מאחורי הקלעים קורים דברים',
    'עוד קצת קסם בקוד',
    'בינתיים אפשר להמשיך לכתוב',
    'פשוט השמירה עדיין לא תקפה',
    'ההמתנה לא מנוכה מהפרימיום',
    'אפילו האנימציה הזאת עובדת שעות נוספות',
    'שקלנו להוסיף פה בדיחה',
    'אבל העדפנו לתקן באגים',
    'בדיחות פחות הסטאק שלנו',
    'הסבלנות שלכם ראויה לתיעוד',
    'רגע, רואים את האור בקצה הדיפלוי',
    'לקראת סיום..',
    'עוד כמה שניות..',
    'כדאי כבר לתבוע את הפרימיום',
    'אוקיי, עכשיו זה כבר אישי',
    'השרת כנראה נרדם בעמידה',
    'אנחנו עדיין על זה, לא שכחנו אתכם',
    'CodeKeeper לא שוכח',
    '„ידע שנשאר גם אחרי שהחיבור נגמר" - Ck',
    'מי שלא הבין את הסלוגן - לפנות אליי דחוף',
    'הסלוגן מייצג יכולות חשובות שכדאי לדעת',
    'כן.. עברנו למוד פרסומי',
    'נגמרו לנו השורות פשוט',
    'עוד ממש מס\' שניות',
    'אם החיבור לא עולה תוך חצי דקה:',
    'יש מצב לבאג אמיתי במערכת',
    'דווחו לי @moominAmir',
  ]);

  //: שורות הפתיחה של כל צרכן — מה לעשות. בלי אינטרנט אצל המשתמש מוצגות רק הן.
  const LEAD = Object.freeze({
    note: Object.freeze(['מה שכתבת יישמר לבד תכף', 'רק לא לסגור את העמוד בינתיים']),
    doc: Object.freeze(['עוד לא ללחוץ על ״שמור״']),
  });

  //: מה מוצג מתחת ל"מחובר שוב".
  const BACK_LINE = Object.freeze({ note: 'הפתק נשמר', doc: 'אפשר לשמור' });

  //: הגרסאות של הרכיב, והמחלקה של כל אחת (``offline-notice.css``). הרחבה היא ברירת המחדל, בלי מחלקה.
  const VARIANT_CLASS = Object.freeze({ wide: '', narrow: 'is-narrow', row: 'is-row' });

  //: ה-``data-testid`` של כל מצב — עוגן לבדיקות הדפדפן, לפי המצב ולא לפי הניסוח. לא מעצבים לפיו.
  const TEST_ID = Object.freeze({
    server: 'offline-notice-server',
    internet: 'offline-notice-internet',
    back: 'offline-notice-back',
  });

  function linesFor(surface, kind) {
    const lead = LEAD[surface];
    if (!lead) throw new TypeError(`CkOfflineNotice: surface לא מוכר — ${surface}`);
    return kind === 'internet' ? lead.slice() : lead.concat(SERVER_LINES);
  }

  /** האם סטטוס של תשובה הוא ניתוק — 502, 503 או 504. כל סטטוס אחר הוא תשובה של השרת. */
  function isDisconnectStatus(status) {
    const code = Number(status);
    return code === 502 || code === 503 || code === 504;
  }

  /** האם האינטרנט נפל אצל המשתמש. רק ``false`` הוא ראיה — ``true`` אינו מוכיח שיש חיבור. */
  function connectionKind() {
    return (typeof navigator !== 'undefined' && navigator.onLine === false) ? 'internet' : 'server';
  }

  /** איזו שורה מוצגת אחרי ``elapsedMs`` מתחילת הניתוק. השורה האחרונה נשארת — אין לופ חוזר. */
  function lineIndexAt(elapsedMs, count) {
    if (!(count > 0)) return 0;
    const at = Math.floor(Math.max(0, Number(elapsedMs) || 0) / LINE_MS);
    return Math.min(count - 1, at);
  }

  /** כמה זמן עד שהשורה מתחלפת, או ``null`` כשהשורה המוצגת היא האחרונה. */
  function msToNextLine(elapsedMs, count) {
    const index = lineIndexAt(elapsedMs, count);
    if (index >= count - 1) return null;
    return Math.max(1, (index + 1) * LINE_MS - Math.max(0, Number(elapsedMs) || 0));
  }

  // ── גאומטריה ──────────────────────────────────────────────────────────────

  function hasArea(r) {
    return !!r && r.right > r.left && r.bottom > r.top;
  }

  function intersects(a, b) {
    return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
  }

  //: סדר העדיפות של הפינות — פינות פיזיות, בכוונה: כך הוגדרו, בלי קשר לכיוון העמוד.
  const CORNERS = Object.freeze(['top-left', 'top-right', 'bottom-left', 'bottom-right']);

  /** המלבן של ההודעה בפינה, בקואורדינטות החלון. ``view`` — האזור שנראה (``visualViewport``). */
  function cornerRect(corner, view, size, gap) {
    const left = corner.endsWith('left') ? view.left + gap : view.left + view.width - gap - size.width;
    const top = corner.startsWith('top') ? view.top + gap : view.top + view.height - gap - size.height;
    return { left, top, right: left + size.width, bottom: top + size.height };
  }

  /**
   * **איזו פינה** — הפינה הנוכחית, כל עוד היא פנויה (גם אם התפנתה פינה עדיפה: ההודעה עוברת רק כשמשהו מכסה אותה), ואחרת
   * הראשונה הפנויה לפי ``CORNERS``. ``null`` — אין פינה פנויה, או שההודעה גדולה מהאזור שנראה.
   */
  function pickCorner({ view, size, gap, obstacles, current }) {
    if (size.width + 2 * gap > view.width || size.height + 2 * gap > view.height) return null;
    const blocks = (obstacles || []).filter(hasArea);
    const free = (corner) => {
      const r = cornerRect(corner, view, size, gap);
      return !blocks.some((b) => intersects(r, b));
    };
    if (current && CORNERS.indexOf(current) !== -1 && free(current)) return current;
    for (const corner of CORNERS) {
      if (free(corner)) return corner;
    }
    return null;
  }

  /** הקטעים הפנויים בתוך ``band`` (``{left, right}``) אחרי שמורידים ממנו את ``blocks``. */
  function freeIntervals(band, blocks) {
    const sorted = (blocks || [])
      .map((b) => ({ left: Math.max(band.left, b.left), right: Math.min(band.right, b.right) }))
      .filter((b) => b.right > b.left)
      .sort((a, b) => a.left - b.left);
    const out = [];
    let x = band.left;
    for (const b of sorted) {
      if (b.left > x) out.push({ left: x, right: b.left });
      x = Math.max(x, b.right);
    }
    if (band.right > x) out.push({ left: x, right: band.right });
    return out;
  }

  /**
   * **איפה ההודעה יושבת בתוך שורה** — הקצה השמאלי שלה, או ``null`` כשאין קטע פנוי ברוחב שלה. ``align``: ``'left'`` — בקטע
   * הפנוי השמאלי ביותר, צמודה לקצה השמאלי שלו; ``'right'`` — בקטע הימני ביותר, צמודה לקצה הימני; ``'center'`` — באמצע הקטע
   * השמאלי ביותר שהיא נכנסת בו.
   */
  function placeInRow(intervals, width, gap, align) {
    const fits = (intervals || []).filter((iv) => iv.right - iv.left >= width + 2 * gap);
    if (!fits.length) return null;
    if (align === 'right') {
      const iv = fits[fits.length - 1];
      return iv.right - gap - width;
    }
    const iv = fits[0];
    if (align === 'center') return (iv.left + iv.right - width) / 2;
    return iv.left + gap;
  }

  /** האזור שנראה, בקואורדינטות החלון. ``visualViewport`` — המקלדת בטאבלט מקטינה רק אותו. */
  function visualBox() {
    const vv = window.visualViewport;
    if (vv) return { left: vv.offsetLeft, top: vv.offsetTop, width: vv.width, height: vv.height };
    const html = document.documentElement;
    return { left: 0, top: 0, width: html.clientWidth, height: html.clientHeight };
  }

  function rectOf(el) {
    const r = el.getBoundingClientRect();
    return { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
  }

  /** המלבן של אלמנט, או ``null`` כשהוא אינו מוצג (``display: none`` נותן מלבן ריק). */
  function shownRect(el) {
    if (!el || !el.isConnected) return null;
    const r = rectOf(el);
    return hasArea(r) ? r : null;
  }

  /**
   * **מיקום בפינה** — לפתקים. ``obstacles()`` מחזיר את המלבנים התפוסים, בקואורדינטות החלון. הפינה נזכרת בין קריאה לקריאה,
   * כדי שההודעה תישאר בה כל עוד היא פנויה. ``fixed``: ההודעה צמודה למסך גם בגלילה. בפינות התחתונות היא מעוגנת לתחתית
   * (``bottom``), ולכן גדלה כלפי מעלה.
   */
  function cornerLocator(obstacles) {
    let current = null;
    return function locate(size) {
      const view = visualBox();
      const corner = pickCorner({ view, size, gap: CORNER_GAP_PX, obstacles: obstacles(), current });
      current = corner;
      if (!corner) return null;
      const html = document.documentElement;
      const style = { position: 'fixed', left: '', right: '', top: '', bottom: '' };
      if (corner.endsWith('left')) style.left = `${view.left + CORNER_GAP_PX}px`;
      else style.right = `${html.clientWidth - (view.left + view.width) + CORNER_GAP_PX}px`;
      if (corner.startsWith('top')) style.top = `${view.top + CORNER_GAP_PX}px`;
      else style.bottom = `${html.clientHeight - (view.top + view.height) + CORNER_GAP_PX}px`;
      return { style, bottom: corner.startsWith('bottom'), key: corner };
    };
  }

  /**
   * **מיקום במקום הראשון שנראה מתוך רשימה** — לעמודי המסמך. ``slots()`` מחזיר מקומות לפי העדיפות, כל אחד
   * ``{ key, container, anchor, blocks, align }``: ההודעה יושבת בשורה של ``anchor`` (ממורכזת לגובה שלו), בתוך הרוחב של
   * ``container``, בקטע שאינו תפוס בידי ``blocks`` (אלמנטים או מלבנים). מקום נבחר רק כשהוא **נראה כולו** — ``container``
   * כולו בתוך האזור שנראה, ולא רק ההודעה — ויש בו רוחב להודעה כולה.
   *
   * ``absolute``, ולא ``fixed``: ההודעה נגללת עם השורה שלה, ואינה נכנסת לזרימה — היא לא מזיזה את הכפתורים ולא את העורך.
   */
  function slotLocator(slots) {
    const within = (r, view) => r.left >= view.left && r.top >= view.top
      && r.right <= view.left + view.width && r.bottom <= view.top + view.height;
    return function locate(size, host) {
      const view = visualBox();
      for (const slot of slots() || []) {
        const place = shownRect(slot && slot.container);
        if (!place || !within(place, view)) continue;
        const spot = spotInSlot(slot, size);
        if (!spot || !within(spot, view)) continue;
        const origin = absoluteOrigin(host);
        return {
          style: {
            position: 'absolute',
            left: `${Math.round(spot.left - origin.left)}px`,
            top: `${Math.round(spot.top - origin.top)}px`,
            right: '',
            bottom: '',
          },
          bottom: false,
          key: slot.key,
        };
      }
      return null;
    };
  }

  /** המלבן של ההודעה במקום, בקואורדינטות החלון, או ``null``. */
  function spotInSlot(slot, size) {
    const box = slot && shownRect(slot.container);
    const anchor = slot && shownRect(slot.anchor);
    if (!box || !anchor) return null;
    const cs = getComputedStyle(slot.container);
    const band = {
      left: box.left + (parseFloat(cs.borderLeftWidth) || 0) + (parseFloat(cs.paddingLeft) || 0),
      right: box.right - (parseFloat(cs.borderRightWidth) || 0) - (parseFloat(cs.paddingRight) || 0),
    };
    const top = (anchor.top + anchor.bottom) / 2 - size.height / 2;
    const bottom = top + size.height;
    const blocks = [];
    for (const b of slot.blocks || []) {
      const r = (b && typeof b.getBoundingClientRect === 'function') ? shownRect(b) : (hasArea(b) ? b : null);
      if (r && r.top < bottom && top < r.bottom) blocks.push(r);
    }
    const left = placeInRow(freeIntervals(band, blocks), size.width, SLOT_GAP_PX, slot.align);
    if (left === null) return null;
    return { left, top, right: left + size.width, bottom };
  }

  /**
   * ה-containing block של אלמנט ``absolute`` שנתלה ב-``host``, בקואורדינטות החלון: האב הקרוב שהוא ממוקם (``position`` שאינו
   * ``static``) — מקופסת הריפוד שלו — ואחרת המסמך עצמו (CSS 2.1, סעיף 10.1).
   *
   * **וכשהאב הזה הוא גם הגולל** — כמו ``body`` בעמודים של ``base.html``, שבהם החלון עצמו אינו נגלל — המיקום נמדד מתחילת
   * הגלילה שלו, ולכן ``scrollTop``/``scrollLeft`` מופחתים. בלי זה ההודעה זזה בדיוק בכמה שהעמוד נגלל. ``scrollLeft`` בעמוד מימין
   * לשמאל שלילי בכרומיום, והחיסור נכון גם אז.
   */
  function absoluteOrigin(host) {
    for (let node = host; node && node.nodeType === 1; node = node.parentElement) {
      if (getComputedStyle(node).position !== 'static') {
        const r = node.getBoundingClientRect();
        return {
          left: r.left + (node.clientLeft || 0) - (node.scrollLeft || 0),
          top: r.top + (node.clientTop || 0) - (node.scrollTop || 0),
        };
      }
    }
    return { left: -window.scrollX, top: -window.scrollY };
  }

  // ── הרכיב ─────────────────────────────────────────────────────────────────

  /** האם גופנים עוד נטענים בעמוד — אז מדידה של טקסט אינה סופית (``maxSize``). */
  function fontsLoading() {
    return typeof document !== 'undefined' && !!document.fonts && document.fonts.status === 'loading';
  }

  function now() {
    return (typeof performance !== 'undefined' && typeof performance.now === 'function') ? performance.now() : Date.now();
  }

  /** הזמן הארוך ביותר של מעבר — משך ועוד השהיה — מהערכים המחושבים. בהפחתת תנועה הוא 0. */
  function longestTransitionMs(el) {
    const cs = getComputedStyle(el);
    const list = (value) => String(value || '0s').split(',').map((s) => {
      const t = s.trim();
      const n = parseFloat(t);
      if (!Number.isFinite(n)) return 0;
      return t.endsWith('ms') ? n : n * 1000;
    });
    const durations = list(cs.transitionDuration);
    const delays = list(cs.transitionDelay);
    let max = 0;
    for (let i = 0; i < durations.length; i++) {
      max = Math.max(max, durations[i] + (delays[i % delays.length] || 0));
    }
    return max;
  }

  /**
   * החלפת שורה, כמו בדמו: הסרת המחלקה, קריאת ``offsetWidth`` שמכריחה חישוב מחדש, והחזרתה — בלי הקריאה באמצע הדפדפן מאחד
   * את שני השינויים, והאנימציה רצה רק בפעם הראשונה. הגובה נכתב לפי הטקסט: בגרסה הצרה שורה ארוכה יורדת לשתיים, וההודעה גדלה
   * איתה ולא קופצת.
   */
  function say(line, text) {
    line.textContent = text;
    line.parentElement.style.height = `${line.offsetHeight}px`;
    line.classList.remove('in');
    void line.offsetWidth;
    line.classList.add('in');
  }

  /** מה קורא מסך שומע במצב הזה — הכותרת ומה לעשות, בלי השורות של הדיפלוי. */
  function spokenFor(surface, state) {
    if (state === 'back') return `${TITLE.back}. ${BACK_LINE[surface]}.`;
    return `${TITLE[state]}. ${LEAD[surface].join('. ')}.`;
  }

  /** הכותרת שנראית, וההכרזה שבתוכה (מוסתרת מהעין). מקום אחד, כדי שהשתיים לא ייפרדו. */
  function setTitle(root, surface, state) {
    root.querySelector('.ck-offline-title').textContent = TITLE[state];
    root.querySelector('.ck-offline-sr').textContent = ` ${spokenFor(surface, state)}`;
  }

  function build(variant) {
    const root = document.createElement('div');
    root.className = 'ck-offline';
    const variantClass = VARIANT_CLASS[variant];
    if (variantClass) root.classList.add(variantClass);
    root.setAttribute('dir', 'rtl');
    root.hidden = true;
    const plug = document.createElement('span');
    plug.className = 'plug';
    plug.setAttribute('aria-hidden', 'true');
    plug.append(document.createElement('i'), document.createElement('i'), document.createElement('b'));
    const text = document.createElement('span');
    text.className = 'ck-offline-text';
    const title = document.createElement('strong');
    title.setAttribute('role', 'status');
    const visibleTitle = document.createElement('span');
    visibleTitle.className = 'ck-offline-title';
    visibleTitle.setAttribute('aria-hidden', 'true');
    const spoken = document.createElement('span');
    spoken.className = 'ck-offline-sr';
    title.append(visibleTitle, spoken);
    const lineBox = document.createElement('span');
    lineBox.className = 'ck-offline-line';
    lineBox.setAttribute('aria-hidden', 'true');
    lineBox.appendChild(document.createElement('span'));
    text.append(title, lineBox);
    root.append(plug, text);
    return root;
  }

  /**
   * ``opts``:
   *
   * - ``surface`` — ``'note'`` או ``'doc'``: אילו שורות, ומה מוצג מתחת ל"מחובר שוב".
   * - ``variant`` — ``'wide'``, ``'narrow'`` או ``'row'`` (``offline-notice.css``).
   * - ``locate(size, host)`` — ``cornerLocator(...)`` או ``slotLocator(...)``.
   * - ``host()`` — איפה ההודעה נתלית (ברירת מחדל ``document.body``).
   */
  function create(opts) {
    const surface = opts && opts.surface;
    if (!LEAD[surface]) throw new TypeError(`CkOfflineNotice.create: surface לא מוכר — ${surface}`);
    const variant = (opts && opts.variant) || 'wide';
    if (!(variant in VARIANT_CLASS)) throw new TypeError(`CkOfflineNotice.create: variant לא מוכר — ${variant}`);
    const locate = opts && opts.locate;
    if (typeof locate !== 'function') throw new TypeError('CkOfflineNotice.create: locate חייב להיות פונקציה');
    const hostOf = (opts && typeof opts.host === 'function') ? opts.host : () => document.body;

    let el = null;
    // 'idle' (מוסתרת), 'offline', 'back' ("מחובר שוב"), 'leaving' (יוצאת).
    let phase = 'idle';
    let kind = 'server';
    let episodeStart = 0;
    let shownIndex = -1;
    let placed = false;
    let lineTimer = null;
    let backTimer = null;
    let leaveTimer = null;
    let frame = 0;
    let listening = false;
    let observer = null;
    let sizeCache = null;
    let destroyed = false;

    const clear = (t) => { if (t) clearTimeout(t); return null; };

    function element() {
      if (el) return el;
      const built = build(variant);
      el = built;
      return el;
    }

    /**
     * **הגודל הכי גדול** של ההודעה, בגרסה שלה, עם כל הכותרות וכל השורות — מעתק שקוף שנמדד. הרוחב בא מה-CSS, והגובה מהשורה
     * הגבוהה ביותר (בגרסה הצרה שורה ארוכה יורדת לשתיים). כך אין בקוד מספרים שחוזרים על ה-CSS (H7).
     *
     * **והמדידה תלויה בגופן.** Heebo נטען עם ``display=swap`` (``base.html``), כלומר הטקסט מצויר קודם בגופן החלופי — והמשקל
     * של הכותרת אולי נטען רק כשההודעה מופיעה בפעם הראשונה. מדידה שנעשתה בזמן שגופנים עוד נטענים (``document.fonts.status``)
     * נשמרת כ"לא סופית": משתמשים בה עד ש-``loadingdone`` מבטל אותה ומודדים מחדש (``onFontsLoaded``), ואם ההודעה לא הייתה
     * פעילה כשהגופן הגיע — בפעם הבאה שהיא צריכה את הגודל.
     */
    function maxSize(host) {
      if (sizeCache && (sizeCache.final || fontsLoading())) return sizeCache;
      const probe = element().cloneNode(true);
      probe.hidden = false;
      probe.removeAttribute('data-testid');
      probe.setAttribute('aria-hidden', 'true');
      probe.classList.remove('on', 'back', 'is-bottom');
      Object.assign(probe.style, {
        position: 'fixed', left: '0px', top: '0px', right: '', bottom: '', visibility: 'hidden', transition: 'none',
      });
      probe.querySelector('strong').removeAttribute('role');
      const visibleTitle = probe.querySelector('.ck-offline-title');
      const lineBox = probe.querySelector('.ck-offline-line');
      const line = lineBox.firstElementChild;
      lineBox.style.height = 'auto';
      host.appendChild(probe);
      let width = 0;
      let height = 0;
      try {
        const cases = [];
        for (const line0 of linesFor(surface, 'server')) cases.push([TITLE.server, line0]);
        for (const line0 of linesFor(surface, 'internet')) cases.push([TITLE.internet, line0]);
        cases.push([TITLE.back, BACK_LINE[surface]]);
        for (const [title, text] of cases) {
          visibleTitle.textContent = title;
          line.textContent = text;
          width = Math.max(width, probe.offsetWidth);
          height = Math.max(height, probe.offsetHeight);
        }
      } finally {
        probe.remove();
      }
      sizeCache = { width, height, final: !fontsLoading() };
      return sizeCache;
    }

    function currentLines() {
      return linesFor(surface, kind);
    }

    function setTestId() {
      if (!el) return;
      el.setAttribute('data-testid', phase === 'back' ? TEST_ID.back : TEST_ID[kind]);
    }

    function showLine() {
      lineTimer = clear(lineTimer);
      if (phase !== 'offline' || !placed) return;
      const lines = currentLines();
      const elapsed = now() - episodeStart;
      const index = lineIndexAt(elapsed, lines.length);
      if (index !== shownIndex) {
        shownIndex = index;
        say(el.querySelector('.ck-offline-line span'), lines[index]);
      }
      const wait = msToNextLine(elapsed, lines.length);
      if (wait !== null) lineTimer = setTimeout(showLine, wait);
    }

    function hideNow() {
      lineTimer = clear(lineTimer);
      leaveTimer = clear(leaveTimer);
      placed = false;
      shownIndex = -1;
      if (el) {
        el.classList.remove('on');
        el.hidden = true;
      }
    }

    /** מציב ומציג. ``false`` — אין מקום, וההודעה מוסתרת (המסגרת האדומה של הפתק נשארת הסימן). */
    function render() {
      if (destroyed || phase === 'idle') return false;
      const host = hostOf();
      const node = element();
      if (node.parentNode !== host) host.appendChild(node);
      const spot = locate(maxSize(host), host);
      if (!spot) {
        hideNow();
        // "מחובר שוב" בלי מקום להראות אותו — אין מה לחכות לו.
        if (phase === 'back' || phase === 'leaving') finish();
        return false;
      }
      Object.assign(node.style, spot.style);
      node.classList.toggle('is-bottom', !!spot.bottom);
      if (!placed) {
        placed = true;
        node.hidden = false;
        setTitle(node, surface, phase === 'back' ? 'back' : kind);
        setTestId();
        if (phase === 'offline') showLine();
        else if (phase === 'back') say(node.querySelector('.ck-offline-line span'), BACK_LINE[surface]);
        // מצב ההתחלה נקבע (שקוף, מעל או מתחת), ורק אחריו ``on`` — אחרת הדפדפן מאחד את השניים, ואין תנועה.
        void node.offsetWidth;
        if (phase !== 'leaving') node.classList.add('on');
      }
      return true;
    }

    function schedule() {
      if (destroyed || phase === 'idle' || frame) return;
      if (typeof requestAnimationFrame !== 'function') { render(); return; }
      frame = requestAnimationFrame(() => { frame = 0; render(); });
    }

    function onNetChange() {
      if (phase !== 'offline') return;
      const next = connectionKind();
      if (next === kind) return;
      startEpisode(next);
    }

    function onFontsLoaded() {
      sizeCache = null;
      schedule();
    }

    function onMutations(records) {
      for (const record of records) {
        if (!el || !el.contains(record.target)) { schedule(); return; }
      }
    }

    function listen(on) {
      if (on === listening) return;
      listening = on;
      const method = on ? 'addEventListener' : 'removeEventListener';
      document[method]('scroll', schedule, { capture: true, passive: true });
      window[method]('resize', schedule);
      window[method]('orientationchange', schedule);
      window[method]('online', onNetChange);
      window[method]('offline', onNetChange);
      document[method]('fullscreenchange', schedule);
      if (document.fonts && typeof document.fonts.addEventListener === 'function') {
        document.fonts[method]('loadingdone', onFontsLoaded);
      }
      if (window.visualViewport) {
        window.visualViewport[method]('resize', schedule);
        window.visualViewport[method]('scroll', schedule);
      }
      if (on) {
        if (typeof MutationObserver === 'function' && document.body) {
          observer = new MutationObserver(onMutations);
          observer.observe(document.body, {
            subtree: true, childList: true, characterData: true, attributes: true,
            attributeFilter: ['style', 'class', 'hidden'],
          });
        }
      } else if (observer) {
        observer.disconnect();
        observer = null;
      }
      if (!on && frame && typeof cancelAnimationFrame === 'function') {
        cancelAnimationFrame(frame);
        frame = 0;
      }
    }

    function startEpisode(nextKind) {
      kind = nextKind;
      episodeStart = now();
      shownIndex = -1;
      if (el) {
        el.classList.remove('back');
        setTitle(el, surface, kind);
        setTestId();
      }
      if (placed) showLine();
      else render();
    }

    /** יציאה שהסתיימה — מוסתרת לגמרי, בלי טיימרים ובלי מאזינים. */
    function finish() {
      lineTimer = clear(lineTimer);
      backTimer = clear(backTimer);
      leaveTimer = clear(leaveTimer);
      phase = 'idle';
      placed = false;
      shownIndex = -1;
      if (el) {
        el.classList.remove('on', 'back');
        el.hidden = true;
      }
      listen(false);
    }

    function leave() {
      backTimer = clear(backTimer);
      lineTimer = clear(lineTimer);
      if (!placed || !el) { finish(); return; }
      phase = 'leaving';
      el.classList.remove('on');
      leaveTimer = clear(leaveTimer);
      leaveTimer = setTimeout(finish, longestTransitionMs(el));
    }

    const controller = {
      /** השמירה נכשלה בגלל ניתוק. ניתוק שכבר מוצג נמשך; ניתוק חדש מתחיל מהשורה הראשונה. */
      offline() {
        if (destroyed) return;
        if (phase === 'offline') return;
        backTimer = clear(backTimer);
        leaveTimer = clear(leaveTimer);
        const wasShown = placed && el && !el.hidden;
        phase = 'offline';
        listen(true);
        startEpisode(connectionKind());
        // יציאה שנקטעה: ``on`` חוזר, וה-``transition`` ממשיך מהמקום שבו ההודעה נמצאת.
        if (wasShown && el) el.classList.add('on');
      },
      /** השרת אישר: "מחובר שוב", ואחרי ``BACK_MS`` היציאה. */
      reconnected() {
        if (destroyed || phase !== 'offline') return;
        lineTimer = clear(lineTimer);
        if (!placed || !el) { finish(); return; }
        phase = 'back';
        el.classList.add('back');
        setTitle(el, surface, 'back');
        setTestId();
        say(el.querySelector('.ck-offline-line span'), BACK_LINE[surface]);
        backTimer = setTimeout(leave, BACK_MS);
      },
      /** השרת ענה בלי לשמור (או שאין עוד מה לשמור): ההודעה יוצאת, בלי "מחובר שוב". */
      dismiss() {
        if (destroyed || phase === 'idle' || phase === 'leaving') return;
        leave();
      },
      /** לבדוק שוב את המקום עכשיו (בדרך כלל המאזינים עושים את זה לבד). */
      relayout() { schedule(); },
      destroy() {
        if (destroyed) return;
        finish();
        destroyed = true;
        if (el) el.remove();
        el = null;
      },
      get phase() { return phase; },
      get kind() { return kind; },
      get shown() { return placed && !!el && !el.hidden; },
      get element() { return el; },
    };
    return controller;
  }

  window.CkOfflineNotice = Object.freeze({
    LINE_MS,
    BACK_MS,
    TITLE,
    BACK_LINE,
    TEST_ID,
    CORNERS,
    linesFor,
    isDisconnectStatus,
    connectionKind,
    lineIndexAt,
    msToNextLine,
    cornerRect,
    pickCorner,
    freeIntervals,
    placeInRow,
    cornerLocator,
    slotLocator,
    create,
  });
})();
