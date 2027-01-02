/* הנייר של הפתק: הצבעים, הבורר שלהם, ושתי התנועות שרצות עליו — צבע שנבחר נזרק מהחלון ונמשך במכחול, ופתק שנמחק מתפורר.

   **מקום אחד, שני צרכנים.** הלוח ושאר המשטחים של הפתקים (``sticky-notes.js``) ועמוד הבית
   (``webapp/static_build/home-notes/page.mjs``), שהפתקים בו נראים ומתנהגים כמו במוצר אבל נשמרים בדפדפן ולא בשרת. עד ינואר
   2027 כל זה ישב בתוך המנהל של הפתקים, שקורא את הצבע מהרשומה שלו ושומר דרכו. לכן כאן מי שקורא מוסר את הצבע, את מה
   שקורה בבחירה ואיפה השכבות נתלות, והקובץ אינו יודע איפה הפתק נשמר.

   המספרים של שתי התנועות — ``AnimUtils.MOTION.notePaint`` ו-``MOTION.noteCrumble`` (``utils/animations.js``), והעיצוב —
   ``sticky-notes.css``. ההסבר והמלכודות — ``docs/dev/sticky_notes_extending_ui.rst``, :ref:`sticky-notes-delete-ui`
   ו-:ref:`sticky-notes-paint-ui`.

   **נטען אחרי ``sticky-md-render.js``** (``createEl``) **ולפני ``sticky-notes.js``**, שקורא ממנו בטעינה, בלי ``defer``. הבדיקה
   ב-``tests/sticky-notes-target.test.js`` סורקת את התבניות ואוכפת את הסדר. ``AnimUtils`` נקרא רק ברגע התנועה. */
(function(){
  'use strict';

  if (typeof window === 'undefined') return;

  const { createEl } = window.StickyMdRender;
  const SVG_NS = 'http://www.w3.org/2000/svg';

  function clamp(n, min, max){ return Math.min(Math.max(n, min), max); }

  // ----- פלטת צבעי הפתקים -----
  //
  // **מקור שני, ולא מקור שני שהתגנב.** מקור האמת הוא
  // ``sticky_notes_target.NOTE_COLORS`` בפייתון, ואי אפשר לגזור ממנו
  // בזמן ריצה בלי לטעון אותו — וזו בדיוק הבעיה שהמפה של האלרטים כבר
  // נשכה בה: היא נקראת מ-``window``, ולכן תבנית שלא טענה אותה הציגה
  // הכל כטקסט רגיל, בלי שגיאה ובלי לוג. כאן אין תלות בסדר טעינה של
  // תבניות; במקומה יש **בדיקה שמצליבה את השתיים** ונופלת ברגע שצבע
  // נוסף או משנה גוון רק בצד אחד.
  //
  // הסדר כאן הוא סדר התצוגה בבורר, וזהה ל-``NOTE_COLOR_ORDER`` בפייתון.
  // **הצהוב הקיים הוא צבע בפלטה**, ולא גוון היסטורי של אחר: כמעט כל
  // פתק שקיים היום נושא אותו, ולכן הוא מקבל עיגול משלו וממשיך להיות
  // ברירת המחדל. כך אף פתק קיים אינו משנה מראה, ובכל זאת כולם בפלטה.
  //
  // ``legacy`` הם גוונים שמזהה נשא בעבר וממשיכים להתמפות אליו. ריק
  // היום — אין כאן גוון שהוחלף — והמנגנון קיים לשינוי הגוון הבא.
  const NOTE_COLORS = {
    yellow:       { hex: '#ffffcc', label: 'צהוב', legacy: [] },
    yellow_light: { hex: '#ffffba', label: 'צהוב בהיר', legacy: [] },
    ivory:        { hex: '#fffff0', label: 'שנהב', legacy: [] },
    green_light:  { hex: '#dbffe3', label: 'ירוק בהיר', legacy: [] },
    orange_light: { hex: '#ffeddb', label: 'כתום בהיר', legacy: [] },
    blue_light:   { hex: '#f0f8ff', label: 'כחול בהיר', legacy: [] },
    purple_light: { hex: '#f5ecfe', label: 'סגול בהיר', legacy: [] },
    pink_light:   { hex: '#ffdbdf', label: 'ורוד בהיר', legacy: [] }
  };
  const NOTE_COLOR_ORDER = Object.keys(NOTE_COLORS);
  const DEFAULT_NOTE_COLOR_ID = 'yellow';

  // ``hex`` בצורה קנונית אחת, או ``''``. ראי של
  // ``sticky_notes_target.normalize_color_hex`` — שלוש ההמרות זהות:
  // אותיות קטנות, הרחבת ``#rgb``/``#rgba``, וחיתוך ``alpha`` אטום.
  function normalizeColorHex(value){
    if (typeof value !== 'string') return '';
    const raw = value.trim();
    if (!/^#[0-9A-Fa-f]{3,8}$/.test(raw)) return '';
    let digits = raw.slice(1).toLowerCase();
    if (digits.length === 3 || digits.length === 4) {
      digits = digits.split('').map(ch => ch + ch).join('');
    }
    if (digits.length === 8 && digits.endsWith('ff')) digits = digits.slice(0, 6);
    return '#' + digits;
  }

  const HEX_TO_COLOR_ID = (function(){
    const map = Object.create(null);
    NOTE_COLOR_ORDER.forEach(id => {
      const spec = NOTE_COLORS[id];
      [spec.hex].concat(spec.legacy || []).forEach(variant => {
        const key = normalizeColorHex(variant);
        if (key) map[key] = id;
      });
    });
    return map;
  })();

  // המזהה בפלטה, או ``''`` לצבע ``legacy``.
  //
  // **מקבל גם מזהה וגם ``hex``, ובכוונה.** השרת מחזיר ``color`` כ-``hex``
  // (כדי שלקוח ישן ימשיך לצבוע נכון), אבל פתק שנוצר כאן ברגע זה נושא
  // עדיין את המזהה שנשלח. פונקציה שידעה רק אחד מהשניים הייתה נכונה
  // בדיוק במחצית מהמקרים.
  function noteColorId(stored){
    if (typeof stored !== 'string') return '';
    const candidate = stored.trim().toLowerCase();
    if (Object.prototype.hasOwnProperty.call(NOTE_COLORS, candidate)) return candidate;
    return HEX_TO_COLOR_ID[normalizeColorHex(stored)] || '';
  }

  // ה-``hex`` שנצבע בפועל. **נגזר ולא מאוחסן לצד המזהה** — שני ערכים
  // שחייבים להישאר שווים הם שני ערכים שיסטו.
  //
  // הנפילה היא לגוון ברירת המחדל ולא ל-``''``: הצרכן היחיד הוא
  // ``style.backgroundColor``, ומחרוזת ריקה שם משאירה פתק שקוף על גבי
  // הקוד שמתחתיו.
  function noteColorHex(stored){
    const id = noteColorId(stored);
    if (id) return NOTE_COLORS[id].hex;
    return normalizeColorHex(stored) || NOTE_COLORS[DEFAULT_NOTE_COLOR_ID].hex;
  }

  // ``[r, g, b]`` מ-``#rrggbb``, או ``null`` לכל צורה אחרת — ובפרט ``#rrggbbaa`` שנשאר אחרי
  // ``normalizeColorHex`` לצבע ``legacy`` שאינו אטום. הצרכן — המכחול של בחירת צבע
  // (``preparePaintThrow``), שמצייר קנבס אטום, ולכן צבע שקוף פירושו בלי מכחול.
  function hexToRgb(hex){
    const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(String(hex || ''));
    return m ? [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)] : null;
  }

  // **גבשושיות חלקות ואקראיות** — המכחול של "נצבע מחדש" (``.fx-paint``) במילון התנועה של המשתמש. רשת
  // של 64×64 ערכים אקראיים, ובין נקודות הרשת מעבר חלק (``smoothstep``). תא ארוך בכיוון אחד וצר בשני
  // הוא מה שעושה פסים — השערות של המכחול. ``+ 4096`` מרחיק מהאפס, כדי ש-``| 0`` יחתוך תמיד כלפי מטה.
  function smoothBumps(cellX, cellY){
    const N = 64;
    const grid = Float32Array.from({ length: N * N }, () => Math.random() * 2 - 1);
    return (x, y) => {
      const gx = x / cellX + 4096, gy = y / cellY + 4096;
      const col = gx | 0, row = gy | 0;
      let u = gx - col, v = gy - row;
      u *= u * (3 - 2 * u);
      v *= v * (3 - 2 * v);
      const c0 = col & (N - 1), c1 = (col + 1) & (N - 1), r0 = (row & (N - 1)) * N, r1 = ((row + 1) & (N - 1)) * N;
      return (grid[r0 + c0] * (1 - u) + grid[r0 + c1] * u) * (1 - v) + (grid[r1 + c0] * (1 - u) + grid[r1 + c1] * u) * v;
    };
  }

  // **כמה המכחול צריך לעבור עד כל נקודה בפתק** — מ-``(x, y)``, בכיוון ``(dirX, dirY)``, והוא נפתח לצדדים
  // (המרחק לרוחב שוקל פחות, ``0.42²``). השערות רצות לאורך המשיכה: שלוש שכבות של גבשושיות, מהדקה לרחבה,
  // שגדלות עם המרחק — בנקודת הנחיתה הקצה עגול ונקי. **יד אינה נעה ישר למעלה או למטה:** כיוון כמעט אנכי
  // נוטה מעט הצידה, ובלי כיוון בכלל — שמאלה ולמעלה, כי בעמוד מימין לשמאל קדימה זה שמאלה (כללי הדקדוק של
  // המילון). מהמילון, בשינוי אחד: שם הכיוון תמיד אל מרכז הפתק, וכאן הוא ממשיך את הזריקה (``throwPaint``).
  function brushStroke(x, y, dirX, dirY){
    let dx = dirX, dy = dirY;
    if (Math.hypot(dx, dy) < 12) { dx = -2; dy = -1; }
    if (Math.abs(dx) < Math.abs(dy) * 0.55) dx = (dx > 1 ? 0.55 : -0.55) * Math.abs(dy);
    const len = Math.hypot(dx, dy);
    dx /= len;
    dy /= len;
    const hair = smoothBumps(220, 1.7), tuft = smoothBumps(260, 9), hand = smoothBumps(400, 60);
    // רץ על כל פיקסל של הקנבס, ולכן ``Math.sqrt`` ולא ``Math.hypot``, שאיטי ממנו בהרבה (ההערה במילון).
    return (px, py) => {
      const along = (px - x) * dx + (py - y) * dy, across = ((py - y) * dx - (px - x) * dy);
      const far = Math.sqrt(along * along + across * across * 0.1764);
      return far + (9 * hair(along, across) + 9 * tuft(along, across) + 8 * hand(along, across)) * Math.min(1, far / 45);
    };
  }

  // **הפריימים של הטיפה שעפה מ-``from`` ל-``to``** (``throwPaint``): קשת ריבועית שאמצעה עולה ב-``lift``,
  // ומשך שגדל עם המרחק — שניהם לפי ``MOTION.notePaint``. ``flick`` — הטיפה עצמה: מסתובבת לכיוון המעוף,
  // נמתחת לפי המהירות (הזנב), גדלה מעט בשיא הקשת, ובתחילת המעוף גדולה מעט יותר ומתכווצת לגודלה. ``tint`` —
  // הצבע שלה: אותו צבע "מוכפל בעצמו" (``thick``), כמו הצבע העבה של המכחול — מתעבה בתחילת המעוף ונשאר
  // עבה עד הנחיתה. ``ground`` — הצל מתחת לטיפה: מתרחק ממנה, מתכווץ ונחלש בשיא הקשת. ``u = p ** 1.2`` — מעט
  // איטי בהתחלה ומהיר לקראת הסוף.
  function throwFrames(from, to, rgb, t){
    const dx = to.x - from.x, dy = to.y - from.y, way = Math.hypot(dx, dy);
    const duration = clamp(t.flight.base + way * t.flight.perPx, t.flight.min, t.flight.max);
    const lift = clamp(way * t.lift.perPx, t.lift.min, t.lift.max);
    const mid = { x: from.x + dx * 0.45, y: (from.y + to.y) / 2 - lift };
    const STEPS = 20, flick = [], ground = [], tint = [];
    for (let i = 0; i <= STEPS; i += 1) {
      const p = i / STEPS;
      const u = p ** 1.2;
      const px = (1 - u) ** 2 * from.x + 2 * u * (1 - u) * mid.x + u * u * to.x;
      const py = (1 - u) ** 2 * from.y + 2 * u * (1 - u) * mid.y + u * u * to.y;
      const vx = (1 - u) * (mid.x - from.x) + u * (to.x - mid.x), vy = (1 - u) * (mid.y - from.y) + u * (to.y - mid.y);
      const high = Math.sin(Math.PI * u);
      const tail = 0.28 + Math.min(0.72, Math.hypot(vx, vy) / 190) * Math.sin(Math.PI * Math.min(1, p * 1.06)) ** 0.7;
      const size = 0.95 + 0.3 * high + 0.5 * Math.max(0, 1 - p * 4) ** 2;
      const thick = 1.6 + 2.4 * Math.min(1, p * 2.5);
      flick.push({
        transform: `translate(${px}px, ${py}px) rotate(${Math.atan2(vy, vx)}rad) scale(${size * tail}, ${size})`,
      });
      tint.push({ fill: `rgb(${rgb.map((c) => Math.round(255 * (c / 255) ** thick)).join()})` });
      ground.push({ transform: `translate(${px}px, ${py + 4 + 26 * high}px) scale(${1 - 0.25 * high})`, opacity: 0.42 - 0.2 * high });
    }
    return { duration, flick, ground, tint };
  }

  // ----- השכבות שמציירות מעל הפתק -----

  /**
   * ``box`` — מלבן בקואורדינטות החלון — חתוך בכל אב שבאמת חותך את הפתק, לפי הכלל של CSS שב-``_noteMenuBounds``
   * (``sticky-notes.js``). המלבן ההתחלתי הוא של מי שקורא: תפריט ⋮ של הפתק מתחיל מ-``_viewportBox``, והשכבות ``fixed``
   * שמציירות מעל הפתק — מאזור התצוגה של הפריסה (``fixedLayerClip``). ``box`` משתנה במקום, ומוחזר.
   */
  function clipBoxOf(el, box){
    if (el.style.position === 'fixed') return box;
    for (let node = el.offsetParent; node && node !== document.body && node !== document.documentElement;
         node = node.parentElement) {
      const cs = getComputedStyle(node);
      if (cs.overflowX === 'visible' && cs.overflowY === 'visible') continue;
      const r = node.getBoundingClientRect();
      const left = r.left + (node.clientLeft || 0);
      const top = r.top + (node.clientTop || 0);
      box.left = Math.max(box.left, left);
      box.top = Math.max(box.top, top);
      box.right = Math.min(box.right, left + node.clientWidth);
      box.bottom = Math.min(box.bottom, top + node.clientHeight);
    }
    return box;
  }

  /**
   * **איפה שכבה ``position: fixed`` שמציירת מעל הפתק נראית** — אזור התצוגה של הפריסה, בלי פסי הגלילה, שמולו ``fixed``
   * נמדד (ולא ``visualViewport``, שקטן ממנו בזום), חתוך בכל אב שחותך את הפתק (``clipBoxOf``). שתי שכבות כאלה: ההתפוררות
   * של פתק שנמחק (``crumbleNote``) והזריקה של צבע שנבחר (``throwPaint``). מקום אחד, כי זו שאלה אחת: שכבה שהייתה נחתכת
   * אחרת מהשנייה הייתה מקפיצה חלק אחר של הפתק מעל סרגל הלוח.
   */
  function fixedLayerClip(el){
    const html = document.documentElement;
    return clipBoxOf(el, { left: 0, top: 0, right: html.clientWidth, bottom: html.clientHeight });
  }

  /**
   * מוריד אלמנט כשהאנימציה שלו נגמרת או בוטלה — שום דבר לא נשאר אחרי הסוף (``AnimUtils``, הכלל השני). **שני הענפים של
   * ``finished``:** ביטול דוחה אותה ב-``AbortError`` ("Reject the current finished promise with a DOMException named
   * \"AbortError\"", Web Animations 1, §4.4.14, https://www.w3.org/TR/web-animations-1/#canceling-an-animation-section),
   * ורוח שהאנימציה שלה בוטלה הייתה נשארת בשכבה אילו רק ההצלחה הייתה מורידה אותה.
   */
  function removeWhenDone(node, anim){
    const drop = () => { node.remove(); };
    if (anim && anim.finished && typeof anim.finished.then === 'function') anim.finished.then(drop, drop);
    else drop();
  }

  /**
   * **העתק של פתק שאינו פתק** — בשביל תנועה שמציירת אותו בשכבה משלה: ההתפוררות (``crumbleNote``) והיציאה מהכפתור
   * (``_growNoteFrom`` ב-``sticky-notes.js``). בלי ``data-note-id`` ובלי שום ``id`` — הוא אינו נספר כפתק בשום שאילתה, ואין שני אלמנטים עם אותו
   * מזהה בעמוד. ממוקם ``absolute`` בפינה של מי שמחזיק אותו, בגודל של ``box``, ו-``animation: none`` — אחרת
   * ``noteAppear``, שרצה על כל ``.sticky-note`` חדש, הייתה "מכניסה" אותו. ``inert`` ו-``aria-hidden`` הם על השכבה.
   * מצב הגלילה מועתק אחרי שהשכבה בעמוד (``copyScrollState``).
   *
   * **ובלי ההטיה וההזזה של הפתק** (``rotate`` ו-``translate``, שבעמוד הבית): את אלה נושאת השכבה, שכבר יושבת על המקום
   * שרואים. העתק שהיה מחזיק אותן היה מוטה פעמיים.
   */
  function inertNoteCopy(el, box){
    const ghost = el.cloneNode(true);
    ghost.removeAttribute('data-note-id');
    ghost.removeAttribute('id');
    for (const node of ghost.querySelectorAll('[id]')) node.removeAttribute('id');
    Object.assign(ghost.style, {
      position: 'absolute', left: '0', top: '0', width: `${box.width}px`, height: `${box.height}px`, margin: '0',
      animation: 'none', rotate: 'none', translate: 'none',
    });
    return ghost;
  }

  /**
   * העתקה של אלמנט אינה מעתיקה את מצב הגלילה שלו — פתק ארוך שגלול באמצע היה קופץ לראש, ובלוק קוד או טבלה שגלולים
   * לרוחב היו קופצים להתחלה. ``scrollLeft`` עובר כמו שהוא: ההעתק באותו כיוון כמו המקור, ולכן אותו ערך הוא אותו מקום.
   * נקרא אחרי שההעתק בעמוד: לאלמנט שאינו מצויר אין גלילה.
   */
  function copyScrollState(el, ghost){
    const from = el.querySelectorAll('*'), to = ghost.querySelectorAll('*');
    from.forEach((node, i) => {
      const twin = to[i];
      if (!twin) return;
      if (node.scrollTop) twin.scrollTop = node.scrollTop;
      if (node.scrollLeft) twin.scrollLeft = node.scrollLeft;
    });
  }

  // ----- פתק מוטה -----
  //
  // בעמוד הבית הפתקים מוטים במעלה בערך (``rotate`` ב-CSS), ובלוח לא. ``getBoundingClientRect`` של אלמנט מוטה הוא המלבן
  // **שחוסם** אותו, רחב וגבוה ממנו, ולכן הגודל של הפתק נלקח מהפריסה, שההטיה אינה משנה. המרכז של שניהם אחד: ברירת המחדל
  // של ``transform-origin`` היא המרכז, ו-``rotate`` מסתובב סביבו (CSS Transforms 2, §5,
  // https://www.w3.org/TR/css-transforms-2/#individual-transforms). בפתק ישר הגודל הוא של המלבן עצמו, כמו לפני התמיכה
  // בהטיה: ``offsetWidth`` מעוגל לפיקסל שלם, ובלוח רוחב של פתק יכול להיות שבר.

  /** ``{w, h, tilt}`` — הגודל של הפתק עצמו, וההטיה שלו במעלות (``0`` בפתק ישר). ``box`` — המלבן שלו על המסך. */
  function noteShape(el, box){
    const tilt = parseFloat(getComputedStyle(el).rotate) || 0;
    return tilt ? { w: el.offsetWidth, h: el.offsetHeight, tilt } : { w: box.width, h: box.height, tilt: 0 };
  }

  /** הווקטור ``(x, y)`` שעל המסך, בצירים של פתק שמוטה ב-``tilt`` מעלות. */
  function unturn(x, y, tilt){
    if (!tilt) return { x, y };
    const a = tilt * Math.PI / 180, cos = Math.cos(a), sin = Math.sin(a);
    return { x: x * cos + y * sin, y: y * cos - x * sin };
  }

  /** הנקודה ``p`` שעל המסך, בפיקסלים של הפתק מתוך הגבול שלו — שם ``inset: 0`` של הקנבס מתחיל. */
  function toNotePoint(el, box, shape, p){
    const v = unturn(p.x - box.left - box.width / 2, p.y - box.top - box.height / 2, shape.tilt);
    return { x: v.x + shape.w / 2 - el.clientLeft, y: v.y + shape.h / 2 - el.clientTop };
  }

  // ----- ההתפוררות -----

  /**
   * **פתק שהמשתמש מחק מתפורר לכ-300 חתיכות שנסחפות שמאלה** — "נמחק לתמיד" (``.fx-dust``) ממילון התנועה של המשתמש ב-Ck,
   * בקוד שהמשתמש מסר בפתק "מחיקת פתק: התפוררות ל-300 חתיכות" (שם גם הוכרע ש-300 מתאים לגדלים של פתקים). המשמעות
   * במילון: רק למחיקה שאין ממנה חזרה — ולפתקים אין סל מחזור. לכן קוראים לכאן רק ממחיקה שהמשתמש עשה ברגע זה:
   * ``_sendNoteDelete`` בלוח, אחרי שהשרת אישר, ו-``×`` בעמוד הבית, שהפתקים בו מייצגים את הפתקים במוצר. ארכיון, העברה
   * ללוח, הסרה מעמוד הקבצים וסגירה הם הפיכים, ופתק שנמחק ממקום אחר יורד בשקט — כולם עוברים ב-``_removeNoteLocally``,
   * ולא כאן.
   *
   * **הפתק עצמו אינו מונפש.** מי שקורא מוריד אותו מיד אחרי הקריאה (הכלל הראשון של ``AnimUtils``) — בלוח מהמנהל ומה-DOM,
   * ובעמוד הבית הוא מוסתר, כי אפשר להחזיר אותו. פתק שהיה נשאר רשום במנהל עוד שנייה וחצי היה ממשיך להישמר ולהידגם
   * כשהוא כבר אינו קיים בשרת. מה שמתפורר הוא העתק שלו (``cloneNode``)
   * וכ-300 חתיכות בצבע הנייר, בשכבה משלהן, שיורדת כשכל האנימציות נגמרו. ``fill`` נשאר על הרכיבים הזמניים האלה בלבד, ולכן
   * הכלל "שום דבר לא נשאר אחרי הסוף" נשמר: השכבה כולה יוצאת מה-DOM.
   *
   * **השכבה** (``.sticky-note-crumble``, ה-``z-index`` שלה ב-CSS):
   *
   * - **ב-``host``, שמי שקורא בוחר.** בלוח זה ``_dialogHost`` ולא המכל של הפתק: בארכיון ובעמוד הקבצים המכל מוסתר מיד
   *   כשהפתק יורד (``onOverlayNoteGone``), ואבק שבתוכו היה נעלם באותו רגע; ובמסך מלא רק האלמנט שבמסך מלא מצויר. בעמוד
   *   הבית זה המקום של הפתק, כי העיצוב של הפתקים שם תחום בו, והעתק שיושב מחוצה לו היה נראה אחרת מהפתק.
   * - **``position: fixed``**: החתיכות עפות שמאלה, ובעמוד מימין לשמאל מה שיוצא משמאל מרחיב את הגלילה — עם ``absolute``
   *   העמוד התרחב ב-43 פיקסלים באמצע האנימציה, ועם ``fixed`` ב-0 (המדידה בפתק "מחיקת פתק: התפוררות ל-300 חתיכות" ב-Ck).
   * - **חתוכה לאזור שבו הפתק באמת נראה** (``clipBoxOf``): ``.board-surface`` גולל וחותך את הפתקים, וכך גם התצוגה של
   *   HTML ודפדפן הריפו; שכבה שאינה נחתכת הייתה מקפיצה את החלק הגלול של הפתק מעל סרגל הלוח.
   * - **ההעתק אינו פתק**: אין לו ``data-note-id`` ולא ``id``, הוא ``inert`` ו-``aria-hidden``, ו-``_reflowWithinViewport``
   *   עובר על הרשומות של המנהל ולא על ``.sticky-note`` שבמכל — בתצוגת Markdown המכל הוא ``body``, שבו השכבה יושבת.
   *
   * **פתק מוטה** (``rotate``, בעמוד הבית): השכבה מקבלת את אותה הטיה סביב אותו מרכז, והגודל שלה הוא של הפתק ולא של המלבן
   * שחוסם אותו (``noteShape``) — אחרת האבק היה יוצא ממלבן גדול יותר וישר.
   *
   * הכמות, הכיוון והזמנים — ``MOTION.noteCrumble`` ב-``utils/animations.js``. בלי ``AnimUtils``, כשביקשו פחות תנועה, או
   * כשהפתק אינו נראה כלל — אין התפוררות, והפתק פשוט יורד.
   */
  function crumbleNote(el, host){
    const AU = window.AnimUtils;
    const t = AU && AU.MOTION ? AU.MOTION.noteCrumble : null;
    if (!t || typeof AU.canAnimate !== 'function' || !AU.canAnimate(el)) return;
    const box = el.getBoundingClientRect();
    if (!box.width || !box.height) return;
    const view = fixedLayerClip(el);
    if (view.right <= view.left || view.bottom <= view.top) return;
    const { w, h, tilt } = noteShape(el, box);

    // **``t.pieces`` הוא היעד, וחתיכה כמעט ריבועית בכל גודל של פתק** — העמודות והשורות מעוגלות כל אחת לחוד, ולכן המספר
    // בפועל קרוב ליעד ולא בדיוק (``cols × rows``), כמו בקוד שהמשתמש מסר. ``cols`` לפחות 2, ולכן ``cols - 1`` שבהשהיה לא אפס.
    const cols = Math.max(2, Math.round(Math.sqrt(t.pieces * w / h)));
    const rows = Math.max(1, Math.round(t.pieces / cols));

    // ``left``/``top`` הם הפרש בין מלבנים שנמדדו, ולכן נכונים בכל כיוון של העמוד (H7).
    const frame = createEl('div', 'sticky-note-crumble', { 'aria-hidden': 'true' });
    frame.inert = true;
    frame.style.left = `${view.left}px`;
    frame.style.top = `${view.top}px`;
    frame.style.width = `${view.right - view.left}px`;
    frame.style.height = `${view.bottom - view.top}px`;
    const layer = document.createElement('div');
    const left = box.left + (box.width - w) / 2, top = box.top + (box.height - h) / 2;
    layer.style.cssText = `position:absolute;left:${left - view.left}px;top:${top - view.top}px;width:${w}px;height:${h}px`
      + (tilt ? `;rotate:${tilt}deg` : '');
    frame.appendChild(layer);

    // ההעתק נמחק מימין לשמאל, בזמן שהחתיכות יוצאות מאותו קו.
    const ghost = inertNoteCopy(el, { width: w, height: h });
    layer.appendChild(ghost);

    const paper = getComputedStyle(el).backgroundColor;
    const header = el.querySelector('.sticky-note-header');
    const headH = header ? header.offsetHeight : 0;
    const headTone = header ? getComputedStyle(header).backgroundColor : 'transparent';
    const bits = [];
    const pw = w / cols, ph = h / rows;
    for (let r = 0; r < rows; r += 1) {
      for (let c = 0; c < cols; c += 1) {
        const bit = document.createElement('i');
        const inHead = (r + 0.5) * ph < headH;
        // 0.6 פיקסל חפיפה, כדי שלא ייראו קווים בין חתיכות שעוד לא זזו.
        bit.style.cssText = `position:absolute;opacity:0;left:${c * pw}px;top:${r * ph}px;width:${pw + 0.6}px;`
          + `height:${ph + 0.6}px;background:${inHead ? `linear-gradient(${headTone},${headTone}) ${paper}` : paper}`;
        layer.appendChild(bit);
        bits.push({ bit, c });
      }
    }
    host.appendChild(frame);
    copyScrollState(el, ghost);

    // הערכים השליליים משאירים את הצל של הפתק עד שהפתק עצמו נעלם — ואת מה שיושב מחוץ למלבן שלו (``.sticky-note-outside``:
    // בועות השרשורים, תיבת החיפוש) עד שהקו עובר בו. הבועות יושבות 39 פיקסלים מעל הפתק (נמדד בכרומיום ב-18.12.2026),
    // ומספר קבוע של 30 חתך את הראש שלהן כבר בפריים הראשון. לכן המרחק נמדד, ו-30 ו-40 הם רק הרצפה, בשביל הצל.
    let reachTop = 30, reachBottom = 40, reachLeft = 30;
    for (const part of el.querySelectorAll('.sticky-note-outside')) {
      const r = part.getBoundingClientRect();
      if (!r.width || !r.height) continue;
      reachTop = Math.max(reachTop, box.top - r.top);
      reachBottom = Math.max(reachBottom, r.bottom - box.bottom);
      reachLeft = Math.max(reachLeft, box.left - r.left);
    }
    const clip = (pct) => `inset(-${reachTop}px ${pct}% -${reachBottom}px -${reachLeft}px)`;
    // **האנימציה שנגמרת אחרונה** — כשהיא נגמרת או מבוטלת, כל השאר כבר נגמרו, והמסגרת יוצאת דרך ``removeWhenDone``,
    // כמו הרוחות של החותמת "הוחלט בלעדיך": שני הענפים של ``finished``, ולא רק ההצלחה.
    let last = { anim: ghost.animate(
      [{ clipPath: clip(0) }, { clipPath: clip(0), offset: t.appear }, { clipPath: clip(100) }],
      { duration: t.wipe, fill: 'forwards' },
    ), end: t.wipe };
    const [xFar, xNear] = t.driftX, [yUp, yDown] = t.driftY;
    bits.forEach(({ bit, c }) => {
      const x = xNear + Math.random() * (xFar - xNear);
      const y = yUp + Math.random() * (yDown - yUp);
      const turn = Math.random() * t.turn;
      // העמודה הימנית ראשונה: בעמוד מימין לשמאל קדימה זה שמאלה (כללי הדקדוק של המילון). **גל, ולא תור:** בפתק בצורה רגילה
      // ``jitter`` גדול מהמרווח בין שתי עמודות, ולכן שכנות מתערבבות בקצה הגל — כמו בדוגמה במילון (65ms בין עמודות ו-120
      // אקראיים). המרווח נגזר ממספר העמודות, ולכן בפתק צר וגבוה מאוד, שיש בו מעט עמודות, הוא גדל, והגל קרוב יותר לתור.
      const delay = ((cols - 1 - c) / (cols - 1)) * t.stagger + Math.random() * t.jitter;
      const anim = bit.animate([
        { opacity: 0, transform: 'none' },
        { opacity: 1, transform: 'none', offset: t.appear },
        { opacity: 0, transform: `translate(${x}px, ${y}px) rotate(${turn}deg) scale(0)` },
      ], { duration: t.duration, delay, fill: 'both', easing: t.easing });
      if (delay + t.duration > last.end) last = { anim, end: delay + t.duration };
    });
    removeWhenDone(frame, last.anim);
  }

  // ----- הבורר, הזריקה והמכחול -----

  /**
   * בורר הצבע: הפלטה הסגורה, כעיגולים, בלי שהמשתמש רואה או מקליד ``hex``.
   *
   * **הכל בצמתים, ואף ``innerHTML``** — בשונה ממודאל התזכורת שמעליו.
   * הפטור שהכלל בפתקים נותן לתבנית סטטית לחלוטין תקף גם כאן, אבל
   * ``docs/webapp/language-icons.rst`` מנסח את מה שמעליו: מי שממילא
   * בונה DOM אינו צריך ``innerHTML`` בכלל. הרווח אינו סגנוני — שלד
   * שנבנה בצמתים אפשר לבדוק בלי פרסר HTML, כלומר בלי להוסיף תלות
   * לפרויקט רק כדי שהבדיקה תוכל לרוץ.
   *
   * **מי שקורא מוסר את מה ששייך לו, והבורר אינו יודע איפה הצבע נשמר:**
   *
   * - ``color()`` — הצבע השמור של הפתק **עכשיו**, כמזהה או כ-``hex``, או ``null`` כשאין רשומה. פונקציה ולא ערך: היא
   *   נקראת בפתיחה, כדי לסמן את המשבצת, ושוב בבחירה — צבע שהגיע ממכשיר אחר בזמן שהחלון פתוח הוא הצבע שעל המסך.
   * - ``onPick(colorId)`` — צובע את הפתק ושומר את **המזהה**. בלוח זו שמירה לשרת (``_applyNoteColor``), ובעמוד הבית
   *   שמירה בדפדפן.
   * - ``host`` — איפה החלון והשכבה של הזריקה נתלים. ``returnFocus()`` — האלמנט שמקבל את המיקוד כשהחלון נסגר.
   *
   * **``<dialog>`` שנפתח ב-``showModal()``**, כמו חלון המחיקה (``_openDeleteConfirm`` ב-``sticky-notes.js``, ושם ההסבר והמקור):
   * הדפדפן עצמו משבית את שאר העמוד, ולכן ``Tab`` לא מגיע לפקדים שמאחורי הרקע. עד ינואר 2027 זה היה ``div`` עם
   * ``aria-modal``, שהבטיח את זה לקורא מסך בלי שזה היה נכון.
   */
  function openColorPicker({ note, color, host, onPick, returnFocus }){
    try {
      const existing = document.querySelector('.sticky-color-modal');
      if (existing) { try { existing.remove(); } catch(_) {} }

      const modal = createEl('dialog', 'sticky-color-modal', { 'aria-label': 'בחירת צבע לפתק' });
      const backdrop = createEl('div', 'sticky-color-backdrop');
      const card = createEl('div', 'sticky-color-card');
      const head = createEl('div', 'sticky-color-header');
      const title = createEl('div', 'sticky-color-title');
      title.textContent = 'צבע הפתק';
      const closeBtn = createEl('button', 'sticky-color-close', { type: 'button', 'aria-label': 'סגירה' });
      closeBtn.textContent = '×';
      const grid = createEl('div', 'sticky-color-grid');
      head.appendChild(title); head.appendChild(closeBtn);
      card.appendChild(head); card.appendChild(grid);
      modal.appendChild(backdrop); modal.appendChild(card);

      const close = () => {
        // ההורדה לבדה משחררת את העמוד: ``<dialog>`` שיורד יוצא גם מהשכבה העליונה (נבדק בכרומיום,
        // ``test_the_keyboard_stays_in_the_colour_window``). בלי ``modal.close()``, כי הוא שולח ``close``, והניקוי היה רץ פעמיים.
        try { modal.remove(); } catch(_) {}
        try { document.removeEventListener('keydown', onKey, true); } catch(_) {}
        // המיקוד חוזר לכפתור שפתח — אחרת משתמש מקלדת נזרק לראש המסמך.
        try {
          const back = returnFocus();
          if (back && back.focus) back.focus();
        } catch(_) {}
      };
      const onKey = (ev) => { if (ev && ev.key === 'Escape') { try { ev.preventDefault(); } catch(_) {} close(); } };

      // **הצבע הנוכחי נקרא מהרשומה, לא מהאלמנט.** ``style.backgroundColor``
      // מוחזר מהדפדפן כ-``rgb(...)`` ולא כ-``hex``, כלומר השוואה מולו
      // הייתה נכשלת תמיד ואף עיגול לא היה מסומן. הרשומה מחזיקה את מה
      // שנשמר, וזו אותה שאלה שיש לה תשובה אחת.
      const currentId = noteColorId(color());

      NOTE_COLOR_ORDER.forEach(colorId => {
        const spec = NOTE_COLORS[colorId];
        const active = colorId === currentId;
        const swatch = createEl('button', 'sticky-color-swatch', {
          type: 'button',
          'data-color-id': colorId,
          'aria-pressed': active ? 'true' : 'false',
          title: spec.label
        });
        if (active) swatch.classList.add('is-active');
        // הצבע יושב ב-``style`` ולא במחלקה: כלל CSS לכל גוון היה מקור
        // שני לאותה שאלה, וצבע חדש היה נוסף לפלטה ויוצא עיגול לבן.
        swatch.style.backgroundColor = spec.hex;
        const label = createEl('span', 'sticky-color-label');
        label.textContent = spec.label;
        swatch.appendChild(label);
        swatch.addEventListener('click', (ev) => {
          try { ev.stopPropagation(); ev.preventDefault(); } catch(_) {}
          // **הסגירה אינה ממתינה לרשת.** הצביעה כבר קרתה באלמנט
          // והכתיבה כבר בתור; המתנה כאן הייתה משאירה את המודאל פתוח
          // מול חיבור איטי, על פעולה שמבחינת המשתמש כבר הסתיימה. זה
          // אותו חוזה בדיוק שיש למתג המיזעור ולשאר הפעולות הבדידות
          // בכותרת.
          //
          // **הצבע עף מהמשבצת אל הפתק ונמשך עליו במכחול** — אבל רק אחרי שהמצב כבר השתנה: ההכנה מודדת
          // את מה שנעלם ברגע הבא (הצבע הישן, המשבצת, החלון), הצבע והשמירה יוצאים כמו תמיד, והתנועה רצה
          // כשכבה מעל (``preparePaintThrow``). בחירה בצבע שכבר יש לפתק אינה מניעה כלום — **שכבר יש לו עכשיו**, ולא
          // בפתיחה: צבע שהגיע ממכשיר אחר כשהחלון פתוח הוא זה שעל המסך.
          const stored = color();
          const paint = colorId === noteColorId(stored) ? null
            : preparePaintThrow({ note, before: stored, host, modal, swatch, ev, hex: spec.hex });
          onPick(colorId);
          close();
          if (paint) paint();
        });
        grid.appendChild(swatch);
      });

      backdrop.addEventListener('click', close);
      closeBtn.addEventListener('click', close);
      document.addEventListener('keydown', onKey, true);
      // בקשת סגירה של הדפדפן שלא עברה ב-``onKey``: הוא סוגר את החלון בעצמו, והניקוי אותו ניקוי.
      modal.addEventListener('close', close);
      // אחרי ההוספה, ועם ``open`` רגיל למי שאין לו ``showModal`` — כמו ב-``_openDeleteConfirm``, ושם הנימוק לשניהם.
      host.appendChild(modal);
      if (typeof modal.showModal === 'function') modal.showModal();
      else modal.setAttribute('open', '');
      // מיקוד ראשוני על הצבע הפעיל, או על הראשון — כדי שניווט מקלדת
      // יתחיל בתוך המודאל ולא מאחוריו.
      try {
        const first = grid.querySelector('.sticky-color-swatch.is-active') || grid.querySelector('.sticky-color-swatch');
        if (first && first.focus) first.focus();
      } catch(_) {}
    } catch(err){ console.warn('open color modal failed', err); }
  }

  /**
   * **הכנה לזריקה של צבע שנבחר ב-🎨:** הצבע יוצא מהמשבצת שנלחצה, עף בקשת קצרה אל הפתק, נוחת, ומשם נמשך במכחול עד
   * הקצוות. המכחול הוא "נצבע מחדש" (``.fx-paint``) ממילון התנועה של המשתמש ב-Ck, והזריקה נוספה לפניו בפתק "צבע של פתק:
   * נזרק מהחלון ונמשך במכחול" — שם המשתמש ראה הדגמה ואישר את המראה, את המסלול ואת הזמנים (``MOTION.notePaint``). החלון
   * נפתח באמצע המסך והפתק במקום אחר, והתנועה מראה שהצבע שנבחר בחלון הוא זה שהגיע לפתק. המשמעות במילון: צבע שהמשתמש בחר
   * ברגע זה — ולכן רק הבורר קורא לכאן. צבע שהגיע ממכשיר אחר או מ-MCP (``_applyRemoteColor`` ב-``sticky-notes.js``) מתחלף
   * בשקט.
   *
   * מחזיר פונקציה שמריצה את התנועה, ונקראת **אחרי** ``onPick`` ו-``close`` — או ``null``, כשאין תנועה: בלי
   * ``AnimUtils``, כשביקשו פחות תנועה (``canAnimate``), בלי רשומה לפתק, כשהצבע הישן אינו אטום (צבע ``legacy`` עם שקיפות —
   * קנבס אטום מעליו היה מראה צבע שלא היה שם), או כשהצבע לא השתנה.
   *
   * **הכול נמדד כאן, לפני ששום דבר משתנה**, כי כל אחד מהם נעלם ברגע הבא:
   *
   * - **שני הצבעים מהפלטה, ולא מהמסך.** הישן — מהרשומה (``before``, דרך ``noteColorHex``, אותה פונקציה שצובעת את הפתק בכל
   *   מסלול), שמשתנה ב-``onPick``; החדש — מהמשבצת. ``getComputedStyle`` אינו המקור, כי ``dark-mode.css`` שם ``transition`` של
   *   ``background-color`` על כל אלמנט בערכות הכהות (:doc:`/webapp/theming_and_css`, "מלכודת ספציפיות ב-transition"), ולאורך
   *   ה-``transition`` הוא מחזיר צבע ביניים. **תקלות שקטות שנמדדו כך:** החדש שנקרא מהמסך רגע אחרי ההחלפה יצא הישן,
   *   והתנועה לא רצה בכלל; והישן שנקרא מהמסך בבחירה שנייה מהירה יצא ביניים, והקנבס התחיל מגוון שלא היה על הפתק.
   * - **מאיפה הצבע יוצא:** מקום האצבע. לחיצת מקלדת (``detail`` 0) אין לה מקום, ולכן — מרכז המשבצת. המשבצת נמדדת כאן כי
   *   אחרי ``close`` היא כבר אינה בעמוד.
   * - **העתק של החלון,** שמתעמעם בשכבה של הזריקה. החלון האמיתי יורד מיד, כמו תמיד, ולכן ``.sticky-color-modal`` בעמוד
   *   פירושו שהחלון פתוח (``tests/sticky-notes-target.test.js`` דורש שהוא אינו שם אחרי הבחירה). ההעתק מקבל מחלקה משלו,
   *   ``.sticky-note-throw-window``, שנמצאת בבורר המקובץ של המעטפת ב-``sticky-notes.css``.
   *
   * **חריגה כאן אינה עוצרת את הבחירה.** ההכנה רצה לפני ``onPick``, ולכן חריגה שהייתה עולה מהמאזין הייתה משאירה
   * את הפתק בצבע הישן — והתנועה היא קישוט, והצבע הוא המצב (אותו נימוק כמו ``crumbleNote``). לכן כל
   * חריגה נרשמת ומחזירה ``null``: בלי תנועה, ולא מצב של סיכון מסוים. ואם התנועה עצמה זורקת, הקנבס יורד — אחרת הוא היה
   * מסתיר את הצבע החדש, שכבר נשמר.
   */
  function preparePaintThrow({ note, before: stored, host, modal, swatch, ev, hex }){
    const AU = window.AnimUtils;
    const t = AU && AU.MOTION ? AU.MOTION.notePaint : null;
    if (!t || typeof AU.canAnimate !== 'function' || !AU.canAnimate(note)) return null;
    try {
      if (stored === null) return null;
      const before = hexToRgb(noteColorHex(stored));
      const after = hexToRgb(hex);
      if (!before || !after || before.join() === after.join()) return null;
      const s = swatch.getBoundingClientRect();
      const finger = ev && ev.detail ? { x: ev.clientX, y: ev.clientY } : { x: s.left + s.width / 2, y: s.top + s.height / 2 };
      const ghost = modal.cloneNode(true);
      ghost.className = 'sticky-note-throw-window';
      return () => {
        try {
          throwPaint(note, host, t, before, after, finger, ghost);
        } catch (err) {
          console.warn('sticky note: the paint could not run; the colour is already set', err);
          removePaintCover(note);
        }
      };
    } catch (err) {
      console.warn('sticky note: the paint could not be prepared', err);
      return null;
    }
  }

  /**
   * **הזריקה:** ההעתק של החלון מתעמעם, טיפה בצבע החדש עפה בקשת מהאצבע אל הפתק — עם צל על "הרצפה" שמתרחק ממנה בשיא הקשת —
   * ובנחיתה המכחול מתחיל (``coverForPaint``) והטיפה נבלעת. הפתק נמדד כאן, אחרי ``close``: ``close`` מחזיר את המיקוד
   * ל-🎨, וזה יכול לגלול את העמוד.
   *
   * - **נוחתים רק במקום שרואים.** האזור הגלוי של הפתק (``fixedLayerClip``, כמו בהתפוררות — ``.board-surface`` גולל וחותך),
   *   והנקודה הקרובה לאצבע שרחוקה ``inset`` לפחות מהקצה שלו. באזור צר משני פעמים ``inset`` — באמצע, ולכן פתק ממוזער מקבל
   *   את הצבע באמצע הגובה שלו. פתק שאינו נראה כלל — בלי תנועה.
   * - **המכחול ממשיך את הזריקה.** צבע שנפל כמעט ישר למטה (הנחיתה קרובה לאצבע) הולך לצד הרחב, אל מרכז הפתק.
   * - **פתק מוטה** (עמוד הבית): הקנבס הוא ילד של הפתק, ולכן מערכת הצירים שלו מוטה איתו. נקודת הנחיתה והכיוון, שנמדדים על
   *   המסך, מסובבים אליה בחזרה (``toNotePoint``).
   * - **השכבה** (``.sticky-note-throw``) ב-``host``, כמו החלון: במסך מלא של תצוגת ה-HTML הדפדפן מצייר רק את האלמנט
   *   שבמסך מלא. ``inert`` ו-``aria-hidden``, כי ההעתק של החלון מלא כפתורים.
   * - **הצבע של הטיפה מונפש ב-``fill`` של ה-``path`` עצמו.** כשהוא ירש ``currentColor`` מה-``svg``, בערכה כהה הטיפה עפה
   *   שחורה.
   * - **הקנבס והשכבה יורדים בכל מסלול.** מעוף שבוטל מתחיל את המכחול בכל זאת (שני הענפים של ``finished``). חריגה אחרי
   *   שהשכבה נוספה מורידה אותה וזורקת הלאה, אל ``preparePaintThrow``, שמוריד את הקנבס — בלי זה העתק עמום של החלון היה
   *   נשאר על המסך. וחריגה בבליעה, אחרי הנחיתה, נרשמת ומורידה את השכבה, אחרי שהמכחול כבר התחיל.
   */
  function throwPaint(el, host, t, before, after, finger, ghost){
    const box = el.getBoundingClientRect();
    const view = fixedLayerClip(el);
    const see = { left: Math.max(view.left, box.left), top: Math.max(view.top, box.top),
                  right: Math.min(view.right, box.right), bottom: Math.min(view.bottom, box.bottom) };
    if (see.right <= see.left || see.bottom <= see.top) return;
    // **מצמצמים את השוליים לפני שמצמידים** (H7): באזור צר משני פעמים ``inset`` הטווח היה מתהפך.
    const land = (v, lo, hi) => {
      const inset = Math.min(t.inset, (hi - lo) / 2);
      return clamp(v, lo + inset, hi - inset);
    };
    const to = { x: land(finger.x, see.left, see.right), y: land(finger.y, see.top, see.bottom) };
    // הנקודה בתוך הקנבס: מקצה הריפוד של הפתק, שממנו ``inset: 0`` מתחיל. לקנבס מערכת צירים משלו, משמאל, בכל כיוון של העמוד.
    const shape = noteShape(el, box);
    const { x, y } = toNotePoint(el, box, shape, to);

    let { x: dx, y: dy } = unturn(to.x - finger.x, to.y - finger.y, shape.tilt);
    if (Math.hypot(dx, dy) <= 40) { dx = el.clientWidth / 2 - x; dy = el.clientHeight / 2 - y; }
    const start = coverForPaint(el, t, before, after, x, y, dx, dy);
    const frames = throwFrames(finger, to, after, t);

    const layer = createEl('div', 'sticky-note-throw', { 'aria-hidden': 'true' });
    layer.inert = true;
    layer.appendChild(ghost);
    const shade = createEl('span', 'sticky-note-throw-shade');
    const dab = document.createElementNS(SVG_NS, 'svg');
    dab.setAttribute('class', 'sticky-note-throw-dab');
    dab.setAttribute('viewBox', '0 0 78 22');
    const drop = document.createElementNS(SVG_NS, 'path');
    // ראש עגול מימין (``x`` 62–78) וזנב שמתחדד שמאלה. ``transform-origin`` ב-CSS יושב על הראש.
    drop.setAttribute('d', 'M0 11.6C18 9.8 40 1.2 62 .4 72 0 78 4.8 78 11S72 21.8 63 21.6C50 21.2 45 16.6 33 15.8 20 15 10 13.2 0 11.6Z');
    dab.appendChild(drop);
    layer.appendChild(shade);
    layer.appendChild(dab);
    host.appendChild(layer);

    try {
      removeWhenDone(ghost, ghost.animate([{ opacity: 1 }, { opacity: 0 }], { duration: t.windowFade, fill: 'forwards' }));
      // ``fill`` רק על מה שבשכבה, שיוצאת כולה בסוף — הכלל השני של ``AnimUtils`` נשמר, כמו בהתפוררות.
      const timing = { duration: frames.duration, fill: 'both' };
      shade.animate(frames.ground, timing);
      drop.animate(frames.tint, timing);
      dab.animate(frames.flick, timing).finished.then(() => {
        // המכחול קודם, ולכן הקנבס יורד גם כשהבליעה נכשלת. הבליעה רצה כאן, אחרי ש-``try`` שלמטה כבר הסתיים: חריגה בה
        // הייתה דחייה שאיש אינו מטפל בה, והטיפה הייתה נשארת על המסך בנקודת הנחיתה (``fill: 'both'``).
        start();
        shade.remove();
        try {
          removeWhenDone(layer, dab.animate([{ opacity: 1 }, { opacity: 0 }],
            { duration: t.absorb, fill: 'forwards', easing: 'ease-in' }));
        } catch (err) {
          console.warn('sticky note: the drop could not fade into the note; the layer is removed', err);
          layer.remove();
        }
      }, () => { start(); layer.remove(); });
    } catch (err) {
      layer.remove();
      throw err;
    }
  }

  /**
   * **הנייר בצבע הישן, ומכחול שעובר עליו** — המכחול של "נצבע מחדש" (``.fx-paint``) במילון התנועה, בשינוי אחד: שם הפתק
   * מתחלף רק בסוף, וכאן הוא כבר בצבע החדש מההתחלה (הכלל הראשון של ``AnimUtils``). לכן הקנבס (``.sticky-note-paint``, מתחת
   * לתוכן — ההסבר ב-CSS) נולד **בצבע הישן**, מיד, והמכחול צובע אותו בחדש; בסוף הקנבס יורד, ומתחתיו הצבע האמיתי, זהה לפיקסל
   * האחרון שצויר. מוחזרת פונקציה שמתחילה את המכחול — בנחיתה.
   *
   * - **מתי המכחול מגיע לכל פיקסל** (``arrival``) — המרחק מנקודת הנחיתה לאורך הכיוון ולרוחבו (``brushStroke``), מנורמל
   *   כך שהפיקסל הרחוק ביותר מגיע ב-``travel`` מהמשך. השאר — הזמן שבו הוא "מתייבש".
   * - **איך פיקסל נראה, לפי הזמן מאז שהמכחול עבר בו** (``look``, טבלה של 256 צעדים, שנבנית פעם אחת): קצה רך שעובר מהישן
   *   לחדש, ואחריו צבע עבה שמתדלדל אל הצבע שנבחר — "יותר צבע" הוא אותו צבע מוכפל בעצמו. בגיל ``1 - travel`` הצבע כבר הוא
   *   הצבע שנבחר בדיוק, ולכן כשהקנבס יורד שום דבר לא קופץ.
   * - **פתק גדול מצויר קטן יותר ונמתח**, כך שהעבודה בכל פריים נשארת קבועה (הקנה מהמילון). נמדד בפתק: פתק של 600×600 לא
   *   הרחיב את הגלילה, ועם מעבד מואט פי 4 הפריים הארוך ביותר היה כ-70 אלפיות שנייה (הפתק ב-Ck, 19.12.2026).
   * - **קנבס אחד לכל פתק.** בחירה שנייה באמצע התנועה מורידה את הקודם, והמכחול שלו נעצר בפריים הבא (``isConnected``).
   *   וכך גם צבע שהגיע ממכשיר אחר באמצע התנועה (``_applyRemoteColor`` ב-``sticky-notes.js``): הוא המצב עכשיו, והקנבס היה מסתיר אותו.
   *   ההמתנה היחידה היא לפריימים של הדפדפן, והסוף נגזר מהשעון (``now - t0``) ולא ממספר הפריימים: "requestAnimationFrame()
   *   calls are paused in most browsers when running in background tabs" (MDN, ``Window.requestAnimationFrame``), והקנבס
   *   נשאר בלשונית כזו עד שהיא חוזרת — ואז מכחול שכבר היה אמור להסתיים יורד בפריים הראשון. לשונית מוסתרת לא נבדקה כאן.
   */
  function coverForPaint(el, t, before, after, x, y, dx, dy){
    removePaintCover(el);
    const full = { w: el.clientWidth, h: el.clientHeight };
    const scale = Math.min(1.5, Math.sqrt(100000 / (full.w * full.h)));
    const canvas = createEl('canvas', 'sticky-note-paint', { 'aria-hidden': 'true' });
    const w = canvas.width = Math.ceil(full.w * scale);
    const h = canvas.height = Math.ceil(full.h * scale);
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    ctx.fillStyle = `rgb(${before.join()})`;
    ctx.fillRect(0, 0, w, h);
    el.appendChild(canvas);

    const distance = brushStroke(x, y, dx, dy);
    const arrival = new Float32Array(w * h);
    let last = 1;
    for (let j = 0, i = 0; j < h; j += 1) {
      for (let k = 0; k < w; k += 1, i += 1) {
        arrival[i] = Math.max(0, distance(k / scale, j / scale));
        if (arrival[i] > last) last = arrival[i];
      }
    }
    for (let i = 0; i < arrival.length; i += 1) arrival[i] = t.travel * arrival[i] / last;

    const AGES = 256;
    const look = new Uint32Array(AGES);
    const bytes = new Uint8ClampedArray(look.buffer);
    for (let a = 0; a < AGES; a += 1) {
      const age = a / (AGES - 1);
      const thick = 1 + 3 * Math.max(0, 1 - age / (1 - t.travel)) ** 2.4;
      const edge = Math.min(1, age / 0.03);
      for (let c = 0; c < 3; c += 1) {
        bytes[a * 4 + c] = before[c] * (1 - edge) + 255 * (after[c] / 255) ** thick * edge;
      }
      bytes[a * 4 + 3] = 255;
    }
    // הפיקסלים נכתבים כמילים של 32 סיביות, דרך אותו ``buffer`` שבו ``look`` נבנה בתים־בתים — ולכן הסדר של הבתים זהה
    // בשני הצדדים, בלי הנחה על סדר הבתים של המעבד.
    const image = ctx.getImageData(0, 0, w, h);
    const pixels = new Uint32Array(image.data.buffer);
    let t0;
    const draw = (now) => {
      if (!canvas.isConnected) return;
      if (t0 === undefined) t0 = now;
      const p = Math.min(1, (now - t0) / t.stroke);
      if (p === 1) { canvas.remove(); return; }
      for (let i = 0; i < pixels.length; i += 1) {
        const age = p - arrival[i];
        if (age > 0) pixels[i] = look[(age * (AGES - 1)) | 0];
      }
      ctx.putImageData(image, 0, 0);
      requestAnimationFrame(draw);
    };
    return () => requestAnimationFrame(draw);
  }

  /**
   * מוריד את הקנבס של המכחול מהפתק (``coverForPaint``), והמכחול שלו נעצר בפריים הבא (``isConnected``). מי שצריך
   * את זה: קנבס חדש במקום הקודם, חריגה בזריקה, וצבע שהגיע ממקום אחר באמצע התנועה (``_applyRemoteColor``) —
   * בכל אחד מהם קנבס שנשאר היה מראה צבע שאינו הצבע של הפתק.
   */
  function removePaintCover(el){
    el.querySelectorAll(':scope > .sticky-note-paint').forEach((c) => c.remove());
  }

  window.NotePaper = Object.freeze({
    // הפלטה
    NOTE_COLORS,
    DEFAULT_NOTE_COLOR_ID,
    noteColorId,
    noteColorHex,
    // הבורר, והזריקה והמכחול שהוא מפעיל
    openColorPicker,
    removePaintCover,
    // ההתפוררות
    crumbleNote,
    // העזרים של השכבות, שגם היציאה מהכפתור, החותמת, תפריט ⋮ וההודעה "אין חיבור לשרת" נשענים עליהם (``sticky-notes.js``)
    clipBoxOf,
    fixedLayerClip,
    removeWhenDone,
    inertNoteCopy,
    copyScrollState,
  });
})();
