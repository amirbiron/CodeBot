/* Sticky Notes frontend for Markdown preview
   - Depends on /api/sticky-notes endpoints
   - Works on md_preview.html where FILE_ID is available in scope
*/
(function(){
  'use strict';

  if (typeof window === 'undefined') return;

  //: ה-``z-index`` ש-``sticky-notes.css`` נותן ל**כל** הפתקים (``.sticky-note``).
  //:
  //: פתק שהועלה לקדמת הערימה מקבל את הערך הזה ועוד המקום שלו בתור — ראו
  //: ``_raiseToFront``. זה עותק של הערך שב-CSS, ו-``tests/sticky-notes-target.test.js``
  //: (בסעיף "קדמת הערימה") מצמיד ביניהם: בסיס נמוך מה-CSS היה מוריד פתק שהועלה אל
  //: מתחת לפתקים שלא נגעו בהם.
  const NOTE_BASE_Z = 950;

  // **מזהה הפתק נלכד כאן, בזמן טעינת הסקריפט, ולא כשמשתמשים בו.**
  //
  // ``?note=`` הוא כוונת ניווט חד-פעמית שנוצרת בקישור תזכורת. דפדפן הריפו
  // מנקה אותו מה-URL מיד אחרי הצריכה (``consumeOneShotUrlParams``), אחרת
  // הוא היה שורד לריענון ומנסה לפתוח פתק ששייך לקובץ בריפו אחר. אבל
  // ``_maybeScrollToNoteFromUrl`` רץ רק כשמנהל הפתקים נבנה — כלומר **אחרי**
  // שהקובץ נטען, ולכן אחרי הניקוי. קריאה עצלה מה-URL הייתה מוצאת אותו ריק.
  //
  // הסקריפטים נטענים לפני ``DOMContentLoaded``, והניקוי קורה בתוכו, ולכן
  // הלכידה כאן תמיד מקדימה אותו.
  //
  // הערך **נצרך כשהפתק נמצא**, לא כשהוא נקרא — ראו
  // ``_maybeScrollToNoteFromUrl``. כך טעינת פתקים שנכשלה אינה שורפת את
  // הכוונה, וגלילה מוצלחת אינה חוזרת על עצמה במנהל הבא.
  let pendingNoteIdFromUrl = (function(){
    try {
      const u = new URL(window.location.href);
      const q = (u.searchParams.get('note') || u.searchParams.get('note_id') || '').trim();
      if (q) return q;
      // hash formats: #note=ID or #note:ID
      const h = (u.hash || '').replace(/^#/, '');
      if (!h) return '';
      const m = h.match(/^note[:=](.+)$/i);
      return m ? decodeURIComponent(m[1]) : '';
    } catch(_) { return ''; }
  })();

  // **ושרשור לפתוח בפתק הזה (``?thread=``) — נלכד באותו רגע, מאותה סיבה בדיוק.**
  // הוא מגיע מלחיצה על התראת תגובה של סוכן (``sw.js``, דרך הקישור הקבוע
  // ``/note/<id>?thread=``), ותמיד יחד עם ``?note=``. דפדפן הריפו מנקה את שניהם
  // מה-URL לפני שמנהל הפתקים נבנה. הצורה אינה נבדקת כאן: השרת עונה 400/404 על
  // מזהה שאינו של שרשור בפתק, והחלונית מציגה את זה — עותק שני של הכלל היה
  // נסחף ממנו. **נצרך כשהפתק נמצא**, כמו ``?note=`` — ראו ``_maybeScrollToNoteFromUrl``.
  let pendingThreadIdFromUrl = (function(){
    try {
      return (new URL(window.location.href).searchParams.get('thread') || '').trim();
    } catch(_) {
      // כתובת שאי אפשר לפענח — אין כוונה לממש, ו-``?note=`` שמעל נכשל באותה צורה.
      return '';
    }
  })();

  function encodeUtf8ToB64(input){
    const s = String(input == null ? '' : input);
    if (!s) return '';
    try {
      if (typeof TextEncoder !== 'undefined') {
        const bytes = new TextEncoder().encode(s);
        let binary = '';
        const chunk = 0x8000;
        for (let i = 0; i < bytes.length; i += chunk) {
          binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
        }
        return btoa(binary);
      }
    } catch(_) {}
    // fallback for older browsers
    try { return btoa(unescape(encodeURIComponent(s))); } catch(_) { return null; }
  }

  function withContentB64(payload){
    if (!payload || typeof payload !== 'object') return payload;
    // If we have `content`, always (re)derive `content_b64` from it.
    // This prevents stale content_b64 from a failed attempt causing silent data loss.
    if (!Object.prototype.hasOwnProperty.call(payload, 'content')) return payload;
    const next = Object.assign({}, payload);
    const content = next.content == null ? '' : String(next.content);
    const b64 = encodeUtf8ToB64(content);
    // If encoding failed, keep plain `content` and drop any existing content_b64
    // to avoid sending stale/empty base64 that would override server-side content.
    if (b64 === null) {
      try { delete next.content_b64; } catch(_) { next.content_b64 = undefined; }
      return next;
    }
    next.content_b64 = b64;
    try { delete next.content; } catch(_) { next.content = undefined; }
    return next;
  }

  function debounce(fn, wait){
    let t = null;
    let lastArgs = [];
    let lastContext = null;
    const invoke = () => {
      const ctx = lastContext;
      const args = lastArgs;
      lastArgs = [];
      lastContext = null;
      return fn.apply(ctx, args);
    };
    const debounced = function(...args){
      lastArgs = args;
      lastContext = this;
      if (t) { clearTimeout(t); }
      t = setTimeout(() => {
        t = null;
        invoke();
      }, wait);
    };
    debounced.flush = function(){
      if (!t) return undefined;
      clearTimeout(t);
      t = null;
      return invoke();
    };
    debounced.cancel = function(){
      if (t) { clearTimeout(t); t = null; }
      lastArgs = [];
      lastContext = null;
    };
    return debounced;
  }

  // **מנוע התצוגה של הפתק, והעזרים שהוא חולק עם שאר הקובץ** — ``sticky-md-render.js``, שכל תבנית
  // טוענת לפני הקובץ הזה (הבדיקה ב-``tests/sticky-notes-target.test.js`` אוכפת). בלעדיו אין פתק:
  // ההשמה כאן נכשלת ב-``TypeError`` בקונסול, במקום פתקים שמוצגים בלי מארקדאון בלי שום סימן.
  const StickyMdRender = window.StickyMdRender;
  const {
    createEl, fillInlineCode, inlineCodeSegments, GENERATED_TEXT_CLASS,
    TASK_LINE_RE, MD_HR_RE, MD_FENCE_RE, MD_CONTAINER_OPEN_RE, MD_CONTAINER_CLOSE_RE, MD_DETAILS_TYPE,
    isViewControl, sourceOffsetAt, openDetailsAround, buildStrokeIcon,
  } = StickyMdRender;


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
  // (``_preparePaintThrow``), שמצייר קנבס אטום, ולכן צבע שקוף פירושו בלי מכחול.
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
  // המילון). מהמילון, בשינוי אחד: שם הכיוון תמיד אל מרכז הפתק, וכאן הוא ממשיך את הזריקה (``_throwPaint``).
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

  // **הפריימים של הטיפה שעפה מ-``from`` ל-``to``** (``_throwPaint``): קשת ריבועית שאמצעה עולה ב-``lift``,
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

  // האייקון של הכפתור הצף: שני פתקים צהובים עם תג "+" טורקיז.
  //
  // **למה ``createElementNS`` ולא ``innerHTML``.** ``docs/webapp/language-icons.rst``
  // ממליץ על כך מפורשות לכל קוד שממילא בונה DOM — זו הסיבה ש-``langIconEl``
  // קיימת שם לצד ``langIcon``. אין כאן חשיפת XSS בשני המקרים (המחרוזות
  // כתובות בקוד), אבל אין גם סיבה לוותר על המסלול הנקי.
  //
  // **מה הושמט מהמקור.** לקובץ שיצא מ-Claude Design הוצמד בלוק
  // ``<metadata><c2pa:manifest>`` — תעודת מקור. פיענוח ארבעת הבתים הראשונים
  // שלו נותן ``00 00 16 82`` ואחריהם ``jumb``: קופסת JUMBF של 5,762 בתים,
  // כ-7,684 תווים בבסיס-64, מול 583 בתים של ציור. ``<metadata>`` אינו מרונדר,
  // והקובץ הזה נטען בשלושת ההקשרים — ולכן הבלוק היה נוסע לכל תצוגת מארקדאון,
  // כל לוח וכל עמוד בדפדפן הריפו בלי לצייר דבר. הושמט.
  //
  // **ההוספה היחידה למקור** היא ``fill: 'none'`` על צלב ה-"+". במקור לא היה שם
  // ``fill``, כלומר ברירת המחדל ``black`` — נטולת השפעה חזותית, כי שני
  // התת-מסלולים הם קווים ישרים ששטחם אפס. מפורש עדיף על הסתמכות על כך.
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const FAB_ICON_SHAPES = [
    // הפתק האחורי
    ['rect', { x: '6', y: '2.5', width: '13', height: '13', rx: '2.5', fill: '#E5DB8C' }],
    // הפתק הקדמי, עם הפינה המקופלת. **ממנו פתק חדש יוצא** (``FAB_ORIGIN_SELECTOR``, ``_growNoteFrom``): המלבן שלו הוא מלבן
    // ההתחלה של התנועה, ולא כל שטח הכפתור.
    ['path', { d: 'M2 8a2 2 0 0 1 2-2h11a2 2 0 0 1 2 2v6a2 2 0 0 1-.59 1.41l-2 2A2 2 0 0 1 13 18H4a2 2 0 0 1-2-2z', fill: '#F7F2B8', 'data-note-origin': '' }],
    ['path', { d: 'M17 14.2h-2.6a1.2 1.2 0 0 0-1.2 1.2V18z', fill: '#E9B978' }],
    // שתי שורות הטקסט
    ['rect', { x: '5', y: '9', width: '9', height: '1.5', rx: '.75', fill: '#CFC15C' }],
    ['rect', { x: '5', y: '12', width: '6', height: '1.5', rx: '.75', fill: '#CFC15C' }],
    // תג ה-"+"
    ['circle', { cx: '18.4', cy: '18.4', r: '5.1', fill: '#2DD4BF' }],
    ['path', { d: 'M18.4 16.1v4.6M16.1 18.4h4.6', fill: 'none', stroke: '#0E2B2A', 'stroke-width': '1.7', 'stroke-linecap': 'round' }],
  ];

  function buildFabIcon(){
    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('width', '100%');
    svg.setAttribute('height', '100%');
    // השם הנגיש יושב על הכפתור עצמו (``aria-label``), לפי מוסכמת האייקונים
    // בפרויקט. הקראה כפולה כאן הייתה רק מכפילה את אותו מידע.
    svg.setAttribute('aria-hidden', 'true');
    for (const [tag, attrs] of FAB_ICON_SHAPES){
      const shape = document.createElementNS(SVG_NS, tag);
      Object.keys(attrs).forEach(k => shape.setAttribute(k, attrs[k]));
      svg.appendChild(shape);
    }
    return svg;
  }

  //: אייקון ההעתקה של בלוק קוד. **הצורות זהות לאלה שבתצוגת המסמך**
  //: (``COPY_ICONS`` ב-``md-code-blocks.js``, הכפתור ``.md-copy-btn``) — שני המסכים מציגים
  //: את אותו בלוק קוד, ואייקון שונה בכל אחד היה נראה כמו שתי פעולות.
  //:
  //: **אבל הן נכתבות כאן ולא מיובאות משם, וזה מכוון.** שם האייקון הוא
  //: מחרוזת שנכנסת ל-``innerHTML``, וכאן הכל נבנה בצמתים. אותו נימוק
  //: בדיוק שכבר תיעד ``FAB_ICON_SHAPES``, ואותו נימוק ש-
  //: ``docs/webapp/language-icons.rst`` מנסח: מי שממילא בונה DOM אינו
  //: צריך ``innerHTML`` בכלל.
  const COPY_ICON_SHAPES = [
    ['rect', { x: '9', y: '9', width: '13', height: '13', rx: '2', ry: '2' }],
    ['path', { d: 'M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1' }],
  ];
  //: זכוכית מגדלת לכפתור החיפוש בכותרת. **קווים ולא אימוג'י, וזו החלטה:**
  //: אימוג'י צבעוני מתעלם מ-``color``, ולכן כפתור מושבת היה נראה זמין בדיוק
  //: כמו פעיל — בדיוק מה שההערה על כפתור הביטול אוסרת. קו ב-``currentColor``
  //: מקבל את ``--note-ink-muted`` של ``.sticky-note-btn[disabled]``.
  const SEARCH_ICON_SHAPES = [
    ['circle', { cx: '10.5', cy: '10.5', r: '6.5' }],
    ['path', { d: 'M15.5 15.5 21 21' }],
  ];
  //: שני הכפתורים שאינם אלרט בחלונית "כלי MD" (``_openMdTools``) — קישור ובלוק מתקפל. **מאותה משפחה
  //: כמו אייקוני האלרטים** שלידם ברשת (``ADMONITION_ICONS``, ‏Lucide), ולכן הצורות הועתקו מילה
  //: במילה מ-Lucide ‏1.73.0 (``icons/link.svg`` ו-``icons/square-chevron-down.svg`` ב-
  //: ``github.com/lucide-icons/lucide``): אותו ``viewBox`` של 24, אותו עובי קו, ואותו ``currentColor``
  //: ש-``buildStrokeIcon`` (במנוע, ``sticky-md-render.js``) מציב. נבנים בצמתים, כמו כל אייקון אחר שנכתב כאן.
  const LINK_ICON_SHAPES = [
    ['path', { d: 'M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71' }],
    ['path', { d: 'M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71' }],
  ];
  const DETAILS_ICON_SHAPES = [
    ['rect', { width: '18', height: '18', x: '3', y: '3', rx: '2' }],
    ['path', { d: 'm16 10-4 4-4-4' }],
  ];
  //: שני האייקונים של תגובה בשרשור שאינם העתקה (``_buildCommentActions``) — עריכה ומחיקה. הועתקו מילה במילה
  //: מאותה גרסה של Lucide, 1.73.0: ``icons/pencil.svg`` ו-``icons/trash.svg`` (בגרסה הזו ``trash-2`` הוא כינוי
  //: מיושן של ``trash``, לפי ``icons/trash.json``). ההעתקה היא ``COPY_ICON_SHAPES``, אותו אייקון של בלוק קוד:
  //: אותה פעולה, ולכן אותה צורה.
  const PENCIL_ICON_SHAPES = [
    ['path', { d: 'M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z' }],
    ['path', { d: 'm15 5 4 4' }],
  ];
  const TRASH_ICON_SHAPES = [
    ['path', { d: 'M10 11v6' }],
    ['path', { d: 'M14 11v6' }],
    ['path', { d: 'M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6' }],
    ['path', { d: 'M3 6h18' }],
    ['path', { d: 'M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2' }],
  ];

  //: ``buildFabIcon`` מצייר צורות מלאות עם ``fill`` משלהן. האייקונים המקווקווים (הצורות שלמעלה) נבנים ב-
  //: ``buildStrokeIcon`` של המנוע — אותה פונקציה שגם התצוגה של פתק בתוך Claude בונה בה את האייקונים שלה.

  function clamp(n, min, max){ return Math.min(Math.max(n, min), max); }

  // גבולות הגודל של פתק. אותם מספרים נאכפים גם בשרת
  // (``NOTE_WIDTH_BOUNDS`` / ``NOTE_HEIGHT_BOUNDS`` ב-``sticky_notes_target.py``), ולכן צמצום שיורד מתחתם
  // היה נדחה שם ומייצר פער שקט בין מה שמוצג למה שנשמר.
  const NOTE_MIN_W = 120, NOTE_MIN_H = 80;
  // מה שפתק מקבל כשאין לו שום מקור גודל — לא המינימום. הבחנה בין
  // "קטן ככל שמותר" ל"הגודל הרגיל" שנעדרה, ולכן פתק בלי כוונה
  // ובלי ``note.size`` התכווץ ל-120×80 במקום להיפתח כרגיל.
  //
  // **וגם לא הגודל של פתק חדש** — זה ``NEW_NOTE_*`` שלמטה. עד אוקטובר 2026
  // שני המספרים היו זהים, וזה הסתיר שיש כאן שתי שאלות: פתק חדש קיבל
  // 260×200 ממספרים מוקלדים ב-``createNote``, לא מכאן. הגיבוי נשאר
  // 260×200 בהחלטה, כדי שפתק בלי גודל שמור לא יגדל עם ברירת המחדל החדשה.
  const NOTE_FALLBACK_W = 260, NOTE_FALLBACK_H = 200;
  // **הגודל של פתק חדש — מה ש-``createNote`` שולח לשרת, ומשם הוא הכוונה
  // שלו.** במסך רחב: הגודל שהמשתמש בחר בעין, בגרירה של פתק — 503×373,
  // כפי שנקרא מהמסד ב-16.10.2026 — מותאם ליחס 13:10 של הגודל הקודם
  // (260×200), באותו שטח: 494×380 הוא בדיוק פי 1.9 מהקודם. בטלפון הגודל
  // לא השתנה, בהחלטה.
  //
  // ``NEW_NOTE_PHONE_MAX_VW`` הוא הרוחב שעד אליו המסך נחשב טלפון — שאלה
  // של המסך, ולא של הפתק. לכפתור הצף יש שאילתת מדיה משלו ב-
  // ``sticky-notes.css``, וזו החלטה אחרת שאינה תלויה בזו.
  const NEW_NOTE_W = 494, NEW_NOTE_H = 380;
  const NEW_NOTE_PHONE_W = 200, NEW_NOTE_PHONE_H = 160;
  const NEW_NOTE_PHONE_MAX_VW = 480;
  /**
   * **הגודל של פתק חדש, והמרחק שלו מהפינה של מה שרואים** — במסך הזה. מקום אחד לשני הקוראים: ➕ (``createNote``)
   * וההעברה ללוח (``_boardMoveGeometry``), שבה הפתק נוחת בלוח היעד כמו פתק חדש (הכרעת המשתמש, דצמבר 2026). עד אז
   * החישוב היה כתוב בתוך ``createNote`` בלבד, ועותק שני שלו בהעברה היה נסחף בשינוי הבא של הגודל (R6).
   *
   * בטלפון המרחק קטן יותר, כדי למנוע קפיצה עם הופעת המקלדת.
   */
  function newNoteGeometry(){
    const isMobile = (typeof window !== 'undefined') && ((window.matchMedia && window.matchMedia(`(max-width: ${NEW_NOTE_PHONE_MAX_VW}px)`).matches) || (window.innerWidth <= NEW_NOTE_PHONE_MAX_VW));
    return {
      inset: isMobile ? 80 : 120,
      size: isMobile
        ? { width: NEW_NOTE_PHONE_W, height: NEW_NOTE_PHONE_H }
        : { width: NEW_NOTE_W, height: NEW_NOTE_H },
    };
  }
  //: הצורה באייקון של ➕ שממנה פתק חדש יוצא (הפתק הקדמי ב-``FAB_ICON_SHAPES``).
  const FAB_ORIGIN_SELECTOR = '[data-note-origin]';

  /**
   * **ההודעות כשפתק חדש לא נוצר** — מקור אחד ל-➕ ול"הוסיפו פתק ראשון" (``_createFailureMessage``), ול"שמור כפתק" של
   * "סכם את המסמך" (``md-summary.js``), שקורא מכאן את שתי התקרות, את "אין חיבור" ואת "לא התקבל אישור" דרך
   * ``window.StickyNotesCreateMessages``.
   *
   * - ``note_quota_exceeded`` / ``note_quota_unknown`` — הקודים של שלושת הנתיבים שיוצרים פתק בשרת (``create_note``,
   *   ``create_board_note`` ו-``create_repo_note`` ב-``webapp/sticky_notes_api.py``), שבשניהם "נסו שוב" אומר משהו אחר.
   * - ``network`` — לא הגיעה תשובה: ``fetch`` נדחה ב-``TypeError`` (MDN, ``Window.fetch``, Exceptions).
   * - ``unconfirmed`` — לא התקבל אישור עם מזהה: תקרת הזמן של הבקשה עברה, או שהשרת ענה ``ok`` בלי מזהה. **בלי "לא נוצר":**
   *   ייתכן שהשרת כבר שמר, ואז הפתק יגיע בדגימה — ולחיצה מיידית שנייה הייתה יוצרת פתק כפול.
   * - ``failed`` — השרת ענה בלי ליצור, בלי סיבה מוכרת.
   *
   * הנוסח — הצעה שמחכה לאישור המשתמש (הפתק "פתק חדש יוצא מהכפתור" ב-Ck, 20.12.2026: נוסח נפרד לכל סיבה, ולא משפט אחד).
   */
  const NOTE_CREATE_MESSAGES = Object.freeze({
    note_quota_exceeded: 'אין מקום לפתק חדש: הגעתם לתקרת הפתקים.',
    note_quota_unknown: 'לא הצלחתי לבדוק אם יש מקום לפתק חדש. נסו שוב.',
    network: 'אין חיבור לשרת. בדקו את החיבור ונסו שוב.',
    unconfirmed: 'לא התקבל אישור שהפתק נוצר. אם הוא לא יופיע בעוד רגע, נסו שוב.',
    failed: 'הפתק לא נוצר. נסו שוב.',
  });
  //: **401 — כמו בשאר הפעולות של הפתק** (``_threadErrorMessage``, ששרשורים ומחיקה עוברים בו).
  const SESSION_ENDED_MESSAGE = 'החיבור פג — יש לרענן את העמוד ולהתחבר שוב.';

  // המרווח בין הפתק לקצה אזור התצוגה. משותף לכל המסלולים שמודדים מול
  // אזור התצוגה, כדי ששינוי מדיניות שוליים לא ייפרד בין מצב למצב.
  const NOTE_EDGE_GAP = 12, NOTE_TOP_GAP = 60, NOTE_BOTTOM_GAP = 20;

  /**
   * **הכתובת של הקובץ הזה, כפי שהעמוד טען אותו** — כולל ``?v=`` של הגרסה. ``currentScript`` מצביע
   * על התגית רק בזמן שסקריפט קלאסי רץ בפעם הראשונה (HTML Standard, ``document.currentScript``), ולכן
   * היא נלכדת כאן ולא בזמן הקריאה. ``null`` כשאין תגית עם ``src`` — סקריפט מוטמע, או ההרצה של
   * הבדיקות ב-node.
   */
  const OWN_SCRIPT_URL = (function ownScriptUrl(){
    const own = (typeof document !== 'undefined') ? document.currentScript : null;
    return (own && own.src) ? String(own.src) : null;
  })();

  /**
   * **כתובת של קובץ סטטי — ליד הקובץ הזה, ועם אותה גרסה.** הנכסים הסטטיים נשמרים בקאש לשנה
   * (``SEND_FILE_MAX_AGE_DEFAULT`` ב-``webapp/app.py``), ולכן כתובת קבועה הייתה מגישה אייקון ישן אחרי
   * שהוא משתנה. כל תגית בתבניות נושאת ``?v={{ static_version }}``; כאן אין Jinja, ולכן הגרסה נלקחת
   * מהכתובת שבה העמוד טען את ``sticky-notes.js`` — אותו פתרון בדיוק כמו ``bundleUrlFromOwnTag``
   * ב-``markdown-deps.js``.
   *
   * ``relPath`` יחסי לתיקיית הסטטיק: הקובץ הזה יושב ב-``static/js/``, ולכן הבסיס הוא ``../``.
   * ``null`` כשאין כתובת לגזור ממנה (``OWN_SCRIPT_URL``) — היעדר יכולת קבוע לכל חיי העמוד, ובדיקת
   * החיווט ב-``tests/sticky-notes-target.test.js`` דורשת שכל תבנית טוענת את הקובץ הזה עם ``src``.
   */
  function staticAssetUrl(relPath){
    if (!OWN_SCRIPT_URL || typeof URL !== 'function') return null;
    const own = new URL(OWN_SCRIPT_URL);
    const url = new URL('../' + relPath, own);
    url.search = own.search;
    return url.href;
  }

  /**
   * **התזכורת של פתק כמו שהשרת שלח אותה** — ``reminder`` בתשובות של ``/api/sticky-notes/note/<id>/reminder``
   * (``_reminder_out`` ב-``webapp/sticky_notes_api.py``): ``null`` כשאין, אובייקט עם ``remind_at`` כשיש. קלט חיצוני
   * (U3), ולכן נבדק כאן פעם אחת: ``null`` ← ``null``; אובייקט שה-``remind_at`` שלו מחרוזת שהיא תאריך ← ``{ remind_at, ms }``;
   * כל דבר אחר ← ``undefined``, כלומר "לא ידוע" ולא "אין" — ⋮ מציג אז 🔔, והפתיחה הבאה שואלת שוב.
   *
   * ``Date.parse`` על המחרוזת בטוח כי השרת שולח בדיוק שלוש ספרות אחרי הנקודה (``_iso_utc_ms``): ``YYYY-MM-DDTHH:mm:ss.sss``
   * עם היסט הוא הפורמט שהמפרט מחייב כל מנוע לקרוא, וכל צורה אחרת — גם שש ספרות — נתונה לפענוח של המנוע (ECMA-262,
   * Date Time String Format ו-``Date.parse``). ומהיסט מפורש, ולכן אין כאן R7.
   */
  function normalizeReminder(raw){
    if (raw === null) return null;
    if (!raw || typeof raw !== 'object' || typeof raw.remind_at !== 'string') return undefined;
    const ms = Date.parse(raw.remind_at);
    return Number.isFinite(ms) ? { remind_at: raw.remind_at, ms } : undefined;
  }

  /**
   * **המועד של תזכורת שעוד לא הגיע — או ``null``.** הכלל היחיד שקובע אם ⋮ מציג ⏰ ואם חלון התזכורת מציג מועד וכפתור
   * "בטל": רק תזכורת שהמועד שלה אחרי ``nowMs`` (הכרעת המשתמש). תזכורת שהמועד שלה עבר ועוד לא אושרה היא עדיין "פעילה"
   * בשרת (``note_reminder_store.active_note_reminder``), וכאן היא 🔔 — כלל תצוגה מעל אותו נתון, ולא הגדרה שנייה.
   */
  function upcomingReminderMs(reminder, nowMs){
    if (!reminder || !Number.isFinite(reminder.ms)) return null;
    return reminder.ms > nowMs ? reminder.ms : null;
  }

  /**
   * **המועד בתצוגה הקצרה של חלון התזכורת** — ``{ date: '4/12/26', time: '9:12' }``, לפי אזור הזמן של הדפדפן (הכרעת
   * המשתמש): יום/חודש/שנה בשתי ספרות, בלי אפסים מובילים ביום ובחודש; שעון 24 שעות, בלי אפס מוביל בשעה, והדקות תמיד בשתי
   * ספרות (``5:06``). **שני ערכים נפרדים ולא מחרוזת אחת**, כי בעמוד עברי כיוון הטקסט יכול להחליף את הסדר — החלון מציב
   * כל אחד באלמנט משלו (``_renderReminderWhen``). בנוי ביד ולא ב-``Intl.DateTimeFormat``: הפורמט הזה אינו של אף locale
   * (``he-IL`` כותב נקודות), והפלט של ``Intl`` הוא נתוני ה-CLDR של המנוע, שמשתנים בין גרסאות — אותו נימוק של
   * ``utils/relative-time.js``.
   */
  function formatReminderMoment(ms){
    const d = new Date(ms);
    return {
      date: `${d.getDate()}/${d.getMonth() + 1}/${String(d.getFullYear() % 100).padStart(2, '0')}`,
      time: `${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`,
    };
  }

  /** ערך של שדה בפריט של ``NOTE_MENU_ITEMS`` — קבוע, או פונקציה שמקבלת את המנהל ואת הפתק. */
  function menuItemValue(value, mgr, el){
    return (typeof value === 'function') ? value(mgr, el) : value;
  }

  /**
   * **הפריטים של תפריט ⋮ — רשימה אחת, והתפריט נבנה ממנה.**
   *
   * לתפריט נכנסות הפעולות שהכי פחות שכיחות: שורת הפעולות אינה נשברת (#3478), ומה שאינו
   * צריך מקום קבוע בה עובר לכאן. ⋮ יושב בסוף השורה בכוונה — הכרעה של המשתמש — ולכן בפתק
   * צר הוא הראשון שנחתך: מה שבתוכו הוא בדיוק מה שאפשר לוותר עליו.
   *
   * פריט הוא אייקון בלי טקסט, כמו כל כפתור בשורה, ו-``label`` הוא השם הנגיש וה-``title``
   * שלו. ``run`` מקבל את המנהל ואת הפתק — פונקציה ולא שם של מתודה במחרוזת: כך הקריאה
   * למתודה כתובה כאן כמו כל קריאה אחרת בקוד, וחיפוש של שם המתודה, או שינוי שם שלה, מוצא גם
   * אותה. פריט חדש נכנס כשורה כאן, בלי מנגנון נוסף.
   *
   * ``available`` (אופציונלי) מקבל את המנהל ואת הפתק ומחליט אם הפריט מוצג בכלל — לפי
   * המשטח ולפי הנתונים של הפתק עצמו. פריט בלי ``available`` מוצג תמיד. 🗃️ אינו מוצג בעמוד
   * הארכיון: הפתק כבר שם, ואין לאן להעביר אותו. 📎 מוצג רק בפתק לוח, וההעברה ללוח (``move-board``) בפתק לוח ובפתק
   * שבארכיון.
   *
   * ``checked`` (אופציונלי) הופך את הפריט למתג: ``role="menuitemcheckbox"`` עם
   * ``aria-checked`` לפי מה שהפונקציה מחזירה (WAI-ARIA, ‏``menuitemcheckbox``). השם הנגיש נשאר
   * קבוע, והמצב נאמר במצב ולא בשם — כמו כל תיבת סימון.
   *
   * ``iconFile`` (במקום ``icon``) הוא קובץ אייקון, בנתיב יחסית לתיקיית הסטטיק — לפריט שהאייקון
   * שלו ציור ולא תו. הוא מוצג ב-``<img alt="">``: השם הנגיש כבר ב-``label``, ומזהים בתוך הקובץ
   * (למשל ``id`` של gradient) אינם יכולים להתנגש עם SVG אחר בעמוד, כי קובץ שנטען ב-``<img>`` הוא
   * מסמך נפרד. הכתובת נגזרת מזו של הקובץ הזה, עם אותה גרסה (``staticAssetUrl``).
   *
   * ``icon`` ו-``label`` יכולים להיות גם פונקציה שמקבלת את המנהל ואת הפתק (``menuItemValue``) — לפריט שהאייקון
   * והשם שלו תלויים במצב של הפתק: 🔔 "קבע תזכורת", או ⏰ "שנה מועד לתזכורת" כשיש לפתק תזכורת שעוד לא הגיעה.
   * ``whenShown`` (אופציונלי) רץ כשהתפריט נפתח עם הפריט — למצב שיושב בשרת ונשאל בכל פתיחה. התשובה מגיעה אחרי
   * שהתפריט כבר מוצג, והפריט מתעדכן במקום (``_refreshOpenMenuItem``): עד אז הוא מוצג לפי מה שהיה ידוע.
   */
  const NOTE_MENU_ITEMS = Object.freeze([
    Object.freeze({
      id: 'md-tools', iconFile: 'icons/md-tools.svg', label: 'כלי MD',
      // **רק בפתק שיש בו לאן להזריק.** פתק ממוזער הוא שורת הכותרת בלבד, בלי textarea גלוי. בארכיון
      // ובעמוד הקבצים התוכן נערך ונשמר כמו בכל פתק (השרת אינו חוסם עדכון תוכן של פתק בארכיון), ולכן
      // הפריט מוצג שם — ופתק שנפתח מעל עמוד ממילא אינו ממוזער אף פעם (``_renderNote``).
      available: (mgr, el) => !el.classList.contains('is-minimized'),
      run: (mgr, el) => mgr._openMdTools(el),
    }),
    Object.freeze({
      id: 'reminder',
      // **⏰ רק כשיש תזכורת שהמועד שלה עוד לפנינו** (``upcomingReminderMs``, הכרעת המשתמש). המצב נשאל מהשרת בכל פתיחה של
      // התפריט (``whenShown``), ולכן תזכורת שסוכן קבע או ביטל בזמן שהעמוד פתוח מופיעה בפתיחה הבאה, בלי רענון.
      icon: (mgr, el) => (mgr._hasUpcomingReminder(el) ? '⏰' : '🔔'),
      label: (mgr, el) => (mgr._hasUpcomingReminder(el) ? 'שנה מועד לתזכורת' : 'קבע תזכורת'),
      whenShown: (mgr, el) => mgr._refreshReminder(el),
      run: (mgr, el) => mgr._openReminderModal(el),
    }),
    Object.freeze({
      id: 'files-page-pin', icon: '📎', label: 'נעיצה בראש עמוד הקבצים',
      available: (mgr, el) => mgr._canPinToFilesPage(el),
      checked: (mgr, el) => mgr._isPinnedToFilesPage(el),
      run: (mgr, el) => mgr._toggleFilesPagePin(el),
    }),
    Object.freeze({
      // **העברה ללוח אחר — ומהארכיון: החזרה ללוח** (דצמבר 2026). רק פתק לוח או פתק בארכיון (``_canMoveToBoard``),
      // ולכן הפריט מוצג בלוח, בעמוד הארכיון ובפתק לוח שנפתח מעל עמוד הקבצים — ולא בפתק על קובץ או בריפו.
      id: 'move-board', iconFile: 'icons/move-board.svg',
      label: (mgr) => (mgr.archiveMode ? 'החזר ללוח' : 'העבר ללוח אחר'),
      available: (mgr, el) => mgr._canMoveToBoard(el),
      run: (mgr, el) => mgr._moveNoteToBoard(el),
    }),
    Object.freeze({
      id: 'archive', icon: '🗃️', label: 'העבר לארכיון',
      available: (mgr) => !mgr.archiveMode,
      run: (mgr, el) => mgr._archiveNote(el),
    }),
  ]);

  /**
   * **הנעיצה לראש עמוד הקבצים.** שם השדה — עותק של ``sticky_notes_target.FILES_PAGE_PIN_FIELD``,
   * כי הדפדפן אינו טוען פייתון; ``tests/sticky-notes-target.test.js`` משווה ביניהם, כמו את
   * ``MAX_NOTE_TITLE``. לא ``pinned``: ``is-pinned`` כאן הוא מצב מיקום (``surface``/``anchored``).
   */
  const FILES_PAGE_PIN_FIELD = 'files_page_pinned_at';
  /**
   * מצב הנעיצה כמו שהשרת שלח אותו — הערך של ``FILES_PAGE_PIN_FIELD`` בתשובת 📎 (``_afterFilesPagePinAnswer``) או
   * בפתק שנקרא (``_applyFetchedNote``): מחרוזת לא ריקה, או ``null``. קלט חיצוני (U3) — ערך שאינו מחרוזת נחשב "לא
   * נעוץ". **מקבל את הערך ולא את האובייקט:** הקריאה של השדה נשארת גלויה במקום שקורא אותו, ו-
   * ``tests/test_files_page_pins.py`` מצמיד אותה לתשובה שהראוט שולח.
   */
  function filesPagePinStamp(value){
    return (typeof value === 'string' && value) ? value : null;
  }
  /** הכתובת של עמוד הקבצים — הקישור בהודעה אחרי נעיצה. */
  const FILES_PAGE_URL = '/files';

  /**
   * **החותמת "הוחלט בלעדיך".** סוכן מדליק אותה דרך ה-MCP על פתק שיש בו החלטות מוצר שהוא קיבל לבד, ורק המשתמש מכבה
   * אותה, מכאן. שם השדה — עותק של ``sticky_notes_target.DECISION_STAMP_ID_FIELD`` (``tests/sticky-notes-target.test.js``
   * משווה ביניהם, כמו את ``FILES_PAGE_PIN_FIELD``): **האסימון של ההדלקה**, כמו שהשרת שלח (``_decision_stamp_out`` ב-
   * ``webapp/sticky_notes_api.py``) — הזהות שלה, שהכיבוי וה"נראתה" שולחים בחזרה כמו שהיא, ושלפיה "זו אותה הדלקה?".
   * ``…_seen`` — האם ההדלקה הזו כבר נראתה, כלומר האם החותמת כבר עפה מעל הטקסט לשורת השם.
   */
  const DECISION_STAMP_ID = 'decided_without_you_id';
  const DECISION_STAMP_SEEN = 'decided_without_you_seen';
  /**
   * מצב החותמת מתוך פתק או תשובה של השרת — ``{id, seen}``. קלט חיצוני (U3): האסימון הוא מחרוזת לא ריקה או ``null``,
   * ו"נראתה" הוא ``true`` ממש — ורק כשיש חותמת, אותו אינווריאנט של ``decision_stamp_state`` בשרת.
   */
  function decisionStampOf(note){
    const raw = note && typeof note === 'object' ? note[DECISION_STAMP_ID] : null;
    const id = (typeof raw === 'string' && raw) ? raw : null;
    return { id, seen: !!id && note[DECISION_STAMP_SEEN] === true };
  }
  /**
   * **איפה החותמת מוצגת** — ``'none'``, ``'over'`` (מעל הטקסט, עוד לא נראתה), ``'title'`` (בשורת השם) או ``'ring'``
   * (טבעת קטנה מתחת לכותרת, כשאין בשורת השם מקום). ההכרעה במקום אחד, מהמצב ומהפתק:
   *
   * - **פתק ממוזער** — אין לו גוף, ולכן אין "מעל הטקסט" ואין טבעת מתחת לכותרת: שורת השם אם יש בה מקום, ואחרת כלום
   *   עד שפותחים אותו.
   * - **עוד לא נראתה** — מעל הטקסט.
   * - **נראתה** — שורת השם, ואם אין בה מקום (``titleRoom`` — ``_stampTitleRoom``, לפי מדידה) — הטבעת.
   */
  function stampPlacement(state, ctx){
    if (!state || !state.id) return 'none';
    const room = !!(ctx && ctx.titleRoom);
    if (ctx && ctx.minimized) return room ? 'title' : 'none';
    if (!state.seen) return 'over';
    return room ? 'title' : 'ring';
  }
  /** השם הנגיש של החותמת, ושל הכרטיס הסגור שיש בו חותמת (``note-cards.js`` קורא אותו מכאן). */
  const DECISION_STAMP_LABEL = 'יש בפתק החלטות שהתקבלו בלעדיך';
  const DECISION_STAMP_CLEAR_LABEL = 'הוחלט בלעדיך — לחיצה מכבה את החותמת';

  /**
   * **"עצר ומחכה לך"** — השם הנגיש והתווית בחלונית של שרשור שסוכן עצר בו ומחכה לתשובה (``blocked_on_user`` בתקציר,
   * ``note_threads.blocked_on_user`` בשרת). מקום אחד לניסוח: הבועה, "+N", התווית בחלונית והכרטיס בעמוד הקבצים.
   */
  const KNOCK_LABEL = 'עצר ומחכה לך';
  /**
   * **הדפיקה של "עצר ומחכה לך" — שעון אחד לכל המסך** (כלל הדקדוק "קול אחד בכל מסך" במילון התנועה): כמה שרשורים
   * שמחכים צריכים להישמע כדפיקה אחת, ולא כרעש. הדפיקה היא ``animation`` אינסופית של CSS, ואנימציה כזו מתחילה מההתחלה
   * בכל אלמנט חדש — וכל רינדור בונה את הבועות ואת רשימת התגובות מאפס. לכן, **אחרי שהאלמנטים בעמוד**, כל אנימציית
   * דפיקה ב-``root`` מקבלת ``startTime = 0`` — הראשית של השעון של המסמך (``document.timeline``). מכאן הזמן שלה הוא
   * הזמן של המסמך, והשלב שלה ``t mod P`` — אותו שלב לכל אלמנט, מתי שלא נבנה ומתי שלא התחיל לרוץ.
   *
   * **ולא השהיה שלילית שמחושבת בבנייה** (``animation-delay: -(T mod P)``): כך זה נכתב קודם, ונמדד בכרומיום — שני פתקים
   * דפקו בהפרש של 66ms, כי אנימציית CSS מתחילה רק בעדכון הסגנון שאחרי הבנייה, וכשהעמוד עסוק הוא מגיע כמה פריימים
   * אחריה. ``startTime`` קובע את השלב מהשעון עצמו, ולכן אינו תלוי ברגע שבו הדפדפן הגיע אליו
   * (``test_knocks_on_one_screen_are_one_knock_also_after_a_rerender``).
   *
   * ``getAnimations({subtree: true})`` מעדכן את הסגנון, ולכן נקרא רק כשיש ב-``root`` משהו שדופק. בהפחתת תנועה אין
   * אנימציה, ואין מה ליישר. ובדפדפן בלי Web Animations — הדפיקה רצה, רק לא מסונכרנת (היעדר יכולת, ולא כשל).
   */
  function alignKnocks(root){
    if (!root || typeof root.querySelector !== 'function' || typeof root.getAnimations !== 'function') return;
    if (!root.querySelector('.is-knocking, .files-page-card-knock')) return;
    for (const anim of root.getAnimations({ subtree: true })) {
      if (String(anim.animationName || '').startsWith('sticky-knock') && anim.startTime !== 0) anim.startTime = 0;
    }
  }
  /**
   * **סימן השינוי של השרשורים של פתק** (``threads_revision``: סכום הגרסאות — ``note_threads.threads_signal``) — מספר
   * שלם אי-שלילי, או ``null`` כשהשרת לא שלח כזה (U3). הוא **רק עולה** בשרת, ולכן "גדול ממה שיש לי" הוא "חדש יותר".
   */
  function threadsRevisionOf(raw){
    return (Number.isInteger(raw) && raw >= 0) ? raw : null;
  }
  /**
   * **כרטיס בראש עמוד הקבצים: רוחב קבוע, ושורה אחת.** מוצגים כמה שנכנסים, ומה שלא נכנס מוסתר
   * מאחורי "+N" (``files-page-notes.js``). שני הקבועים כאן ולא ב-CSS, כי שני עמודים צריכים אותם:
   * עמוד הקבצים פורש לפיהם את השורה — ומציב אותם על השורה כמשתני CSS, כך שאין עותק ב-CSS — ועמוד
   * הלוח מחשב לפיהם כמה כרטיסים נכנסים במסך הזה כשנועצים (``filesPageDeviceLimit``).
   */
  const FILES_PAGE_CARD_W = 168, FILES_PAGE_CARD_GAP = 12;
  /**
   * הרוחב הגדול ביותר שהשורה בעמוד הקבצים קיבלה **במכשיר הזה**, במצב כרטיסים — ב-``localStorage``.
   * הנעיצה קורית בעמוד הלוח, שאינו יכול למדוד את השורה של עמוד אחר; עמוד הקבצים מודד ושומר.
   * **הגדול ביותר, ולא האחרון:** מכשיר שנכנסים בו ארבעה כרטיסים בכיוון אחד יראה ארבעה פתקים,
   * ולכן מותר לו לנעוץ ארבעה גם כשהוא מוחזק עכשיו בכיוון השני.
   */
  const FILES_PAGE_ROW_WIDTH_KEY = 'sticky-notes:files-page-row-width';

  /** כמה כרטיסים ברוחב קבוע נכנסים בשורה ברוחב נתון — ``k·w + (k−1)·gap ≤ row``. */
  function filesPageCardsThatFit(rowWidth, cardW, gap){
    const w = Number.isFinite(cardW) ? cardW : FILES_PAGE_CARD_W;
    const g = Number.isFinite(gap) ? gap : FILES_PAGE_CARD_GAP;
    if (!Number.isFinite(rowWidth) || rowWidth <= 0 || !(w > 0)) return 0;
    return Math.max(0, Math.floor((rowWidth + g) / (w + g)));
  }

  /**
   * שומר את רוחב השורה שנמדד בעמוד הקבצים, אם הוא גדול מהשמור. ``localStorage`` יכול לזרוק
   * (חלון פרטי, אחסון חסום) — ואז פשוט אין מדידה שמורה, והנעיצה נשענת על התקרה של השרת בלבד.
   *
   * **הרוחב נשמר כמו שנמדד, בלי עיגול.** ``getBoundingClientRect`` נותן שברי פיקסל, והגבול בין
   * "נכנסים k" ל-"נכנסים k+1" הוא מספר שלם (``k·w + (k−1)·gap``): עיגול כלפי מעלה של 347.6 ל-348
   * היה מתיר נעיצה של כרטיס שני שבמסך הזה מוצג רק מאחורי "+N".
   */
  function recordFilesPageRowWidth(width){
    if (!Number.isFinite(width) || width <= 0) return;
    try {
      const prev = Number(window.localStorage.getItem(FILES_PAGE_ROW_WIDTH_KEY));
      if (Number.isFinite(prev) && prev >= width) return;
      window.localStorage.setItem(FILES_PAGE_ROW_WIDTH_KEY, String(width));
    } catch (err) {
      console.warn('sticky notes: could not store the files-page row width', err);
    }
  }

  /**
   * כמה כרטיסים נכנסים בעמוד הקבצים במכשיר הזה — או ``null`` כשעוד אין מדידה. ``null`` אינו
   * אפס: דפדפן שעוד לא ראה את עמוד הקבצים אינו נחסם על ניחוש, והשרת אוכף את התקרה הכללית.
   * הערך השמור הוא קלט מבחוץ (נשמר בעבר, אולי נערך ביד), ולכן נבדק כמספר סופי וחיובי.
   */
  function filesPageDeviceLimit(){
    let stored = NaN;
    try { stored = Number(window.localStorage.getItem(FILES_PAGE_ROW_WIDTH_KEY)); }
    catch (err) { console.warn('sticky notes: could not read the files-page row width', err); }
    if (!Number.isFinite(stored) || stored <= 0) return null;
    return filesPageCardsThatFit(stored);
  }
  /** המרווח בין ⋮ לבין התפריט שנפתח ממנו, בפיקסלים. */
  const NOTE_MENU_OFFSET = 4;

  /**
   * אורך מרבי לשם פתק — **עותק של ``sticky_notes_target.MAX_NOTE_TITLE``**, כי הדפדפן אינו
   * טוען פייתון. ``tests/sticky-notes-target.test.js`` משווה ביניהם, כמו את הפלטה. השדה בכותרת
   * ובחלון השם מוגבל לפיו ב-``maxlength``, שסופר יחידות UTF-16 — מחמיר מהשרת, שסופר נקודות
   * קוד — ולכן שם שעבר כאן לעולם אינו נדחה שם בגלל אורך.
   */
  const MAX_NOTE_TITLE_CHARS = 80;
  /**
   * עד כמה נקודות קוד מקוצרת ההצעה לשם בחלון ההעברה. השם בכרטיס של הארכיון נחתך אחרי
   * ארבע שורות; בכרטיס ברוחב המינימלי זה כשישים תווים, ולכן הצעה ארוכה יותר הייתה נחתכת
   * בכרטיס עצמו. המשתמש יכול לערוך עד :js:data:`MAX_NOTE_TITLE_CHARS`.
   */
  const ARCHIVE_TITLE_SUGGEST_CHARS = 60;
  /** עמוד הארכיון — הקישור בהודעה שאחרי ההעברה. ``webapp/boards_ui.archive_page``. */
  const ARCHIVE_PAGE_URL = '/boards/archive';
  /** משך ההתכווצות של פתק שנסגר בארכיון אל הכרטיס שלו, במילישניות. */
  const ARCHIVE_CLOSE_MS = 220;
  /**
   * הרקע של פתק שנפתח מעל עמוד — המחלקה ש-``note-cards.css`` מגדיר, ושני העמודים (``note_archive.html``,
   * ``files-page-notes.js``) נותנים לרקע שלהם. המנהל מזהה לפיה נגיעה ברקע (``_onOverlayBackdropClick``),
   * ו-``tests/sticky-notes-target.test.js`` מצליב את ארבעת המקומות.
   */
  const OVERLAY_BACKDROP_CLASS = 'note-overlay-backdrop';
  function isOverlayBackdrop(target){
    return !!(target && target.classList && target.classList.contains(OVERLAY_BACKDROP_CLASS));
  }
  /**
   * ביטול של חלון השם הפתוח, או ``null``. חלון חדש מבטל את הקודם **דרך הפונקציה הזו**, ולא
   * בהסרת הצמתים שלו: הסרה בלבד השאירה את ההבטחה שלו תלויה — ``entry.archiving`` של הפתק
   * ההוא היה נשאר דולק, ו-🗃️ שלו מת עד טעינה מחדש — ואת מאזין המקשים שלו מחובר. לשני חלונות
   * מגיעים במקלדת: אין מלכודת מיקוד, ו-Tab יוצא מהחלון אל ⋮ של פתק אחר.
   */
  let cancelOpenArchiveDialog = null;
  /**
   * ביטול של חלון בחירת הלוח הפתוח (``_openBoardPickerDialog``), או ``null`` — מאותה סיבה בדיוק כמו
   * ``cancelOpenArchiveDialog``: חלון חדש מבטל את הקודם דרך הפונקציה, כדי שההבטחה שלו תיפתר
   * (``entry.movingBoard`` נכבה), הבקשה לרשימת הלוחות תבוטל, ומאזין המקשים שלו יוסר.
   */
  let cancelOpenBoardPicker = null;
  /**
   * חלון אישור המחיקה הפתוח (``_openDeleteConfirm``), או ``null`` — ``{el, mgr, busy, close}``. אחד בעמוד, גם כשיש בו
   * כמה מנהלים: חלון חדש סוגר את הקודם דרך ``close``, כדי שמאזין המקשים שלו יוסר, ו-``destroy`` סוגר את החלון של המנהל
   * שלו (``mgr``). מחיקה שכבר יצאה מחלון שנסגר ממשיכה לבד, והתשובה שלה מגיעה למשתמש גם בלי החלון — ראו ``confirmDelete``
   * שם. **מה שמונע מחיקה שנייה של אותו פתק אינו החלון אלא הפתק** (``entry.deleting``, ``_deleteNoteEl``).
   */
  let openDeleteConfirm = null;
  /** רשימת הלוחות של המשתמש — ``webapp/note_boards_api.list_user_boards``. */
  const BOARDS_LIST_URL = '/api/note-boards';

  /**
   * שם פתק בצורה הקנונית — מחרוזת, בלי רווחים בקצוות, ורווחים פנימיים מכווצים לאחד. אותה
   * צורה ש-``canonical_title_text`` בשרת שומרת, וכאן רק כדי לשאול "יש שם?" ולהציע אחד;
   * **השרת הוא שמכריע** (``resolve_archive_title``), ולכן פער בין השניים אינו שומר שם שגוי
   * — לכל היותר מחזיר ``title_required``, ואז החלון נפתח.
   */
  function canonicalTitleText(value){
    if (typeof value !== 'string') return '';
    return value.trim().split(/\s+/).filter(Boolean).join(' ');
  }

  /**
   * ההצעה לשם, מקוצרת ל-:js:data:`ARCHIVE_TITLE_SUGGEST_CHARS` נקודות קוד בגבול מילה.
   * ``Array.from`` סופר נקודות קוד; ``slice`` על מחרוזת סופר יחידות UTF-16, וחותך אימוג'י
   * לחצי זוג (H6). מילה אחת ארוכה מהתקרה נחתכת באמצע — עדיף על הצעה ריקה.
   */
  function clipTitleSuggestion(text){
    const clean = canonicalTitleText(text);
    const chars = Array.from(clean);
    if (chars.length <= ARCHIVE_TITLE_SUGGEST_CHARS) return clean;
    const cut = chars.slice(0, ARCHIVE_TITLE_SUGGEST_CHARS);
    // הרווח האחרון שבתוך התקרה, אם הבא אחריו אינו רווח כבר עכשיו.
    let end = cut.length;
    if (chars[ARCHIVE_TITLE_SUGGEST_CHARS] !== ' ') {
      const lastSpace = cut.lastIndexOf(' ');
      if (lastSpace > 0) end = lastSpace;
    }
    return cut.slice(0, end).join('').trim();
  }

  /** מספר סופי מתוך ``dataset``, או ``null`` — ריק ופגום נחשבים "לא נאמר". */
  function finiteOrNull(raw){
    if (raw === undefined || raw === null || raw === '') return null;
    const n = Number(raw);
    return Number.isFinite(n) ? n : null;
  }

  // **מזהה שהשרת נתן לפתק.** השרת שולח ``str`` של ה-``ObjectId`` — 24 תווים
  // הקסדצימליים (``_as_note_response`` ומסלולי היצירה ב-``webapp/sticky_notes_api.py``)
  // — ו-``codekeeper_get_note`` מפענח אותו ב-``ObjectId(str(note_id))``, שמקבל
  // מחרוזת רק באורך 24 שעוברת ``bytes.fromhex`` (``ObjectId.__validate``
  // ב-``bson/objectid.py``, pymongo 4.15.3). ``i`` כי גם אותיות גדולות עוברות שם.
  // אותו כלל, למזהה של קובץ, יושב גם ב-``OBJECT_ID_RE`` של ``card-preview.js``,
  // ובדיקה ב-``tests/sticky-notes-target.test.js`` דורשת ששניהם יישארו זהים.
  // ``TestSavedNoteIdRule`` ב-``tests/test_sticky_notes_api.py`` קורא את הביטוי
  // מכאן ומשווה אותו לשרת: למה ש-``_as_note_response`` שולח, ולמה ש-``ObjectId`` מפענח.
  const SAVED_NOTE_ID_RE = /^[a-f0-9]{24}$/i;

  /** ``true`` רק למזהה שהשרת נתן — כל השאר "הפתק עוד לא נשמר". */
  function isSavedNoteId(id){
    return typeof id === 'string' && SAVED_NOTE_ID_RE.test(id);
  }

  function getScrollOffsets(){
    if (typeof window === 'undefined') return { x: 0, y: 0 };
    const doc = window.document || {};
    const docEl = doc.documentElement || {};
    const body = doc.body || {};
    const scrollingEl = doc.scrollingElement || {};
    const vv = window.visualViewport || null;

    const pick = (values) => {
      for (const val of values) {
        if (typeof val === 'number' && Number.isFinite(val) && Math.abs(val) > 0.5) {
          return val;
        }
      }
      for (const val of values) {
        if (typeof val === 'number' && Number.isFinite(val)) {
          return val;
        }
      }
      return 0;
    };

    const xCandidates = [
      window.scrollX,
      window.pageXOffset,
      scrollingEl ? scrollingEl.scrollLeft : undefined,
      docEl ? docEl.scrollLeft : undefined,
      body ? body.scrollLeft : undefined,
      vv ? vv.pageLeft : undefined,
      vv ? vv.offsetLeft : undefined,
    ];
    const yCandidates = [
      window.scrollY,
      window.pageYOffset,
      scrollingEl ? scrollingEl.scrollTop : undefined,
      docEl ? docEl.scrollTop : undefined,
      body ? body.scrollTop : undefined,
      vv ? vv.pageTop : undefined,
      vv ? vv.offsetTop : undefined,
    ];

    return { x: pick(xCandidates), y: pick(yCandidates) };
  }
  const PIN_SENTINEL = '__pinned__';
  // מסמן פתק שהמשתמש ביטל לו את הנעיצה/העיגון במפורש – כדי להבדיל בינו
  // לבין פתק ישן שעדיין לא עבר מיגרציה ל־[data-source-line].
  const FLOATING_SENTINEL = '__floating__';
  const AUTO_SAVE_DEBOUNCE_MS = 500;
  // תקרת התוכן מגיעה **מהשרת**, דרך ``window.STICKY_NOTE_MAX_CHARS``
  // שהתבנית מזריקה מ-``sticky_notes_target.MAX_NOTE_CHARS``.
  //
  // אין כאן מספר מוקלד בכוונה: מספר בצד הלקוח היה מקור אמת שני, ופער
  // בינו לבין השרת נראה למשתמש כחיתוך בלי הסבר. אם השרת לא סיפק ערך —
  // פשוט לא מזהירים, במקום להזהיר לפי מספר שאולי כבר לא נכון.
  function maxNoteChars(){
    try {
      const v = Number(window.STICKY_NOTE_MAX_CHARS);
      return (Number.isFinite(v) && v > 0) ? v : 0;
    } catch(_) { return 0; }
  }
  /**
   * האם גוף ארוך מהתקרה של השרת — בקוד-פוינטים, כמו השרת (``codePointLength``), מול התקרה שהעמוד קיבל ממנו
   * (``maxNoteChars``). בלי תקרה ידועה — לא. משותף למסגרת האדומה (``_checkContentLength``) ולשליחה מעל שמירה שנחתה
   * (``_sendScreenOverOwnSave``).
   */
  function contentOverCap(text){
    const cap = maxNoteChars();
    return !!cap && codePointLength(text) > cap;
  }
  //: שורת משימה: ``- [ ] טקסט`` או ``* [x] טקסט``, עם הזחה כלשהי.
  //: אותה תבנית בדיוק כמו ``_TASK_RE`` ב-``sticky_notes_tasks.py`` — שם
  //: מתבצעת הכתיבה, וכאן רק התצוגה. סטייה ביניהן הייתה מזיזה סידורים.
  //: כמה זמן של חוסר-הקלדה סוגר "התפרצות" והופך אותה לצעד אחד לביטול.
  const UNDO_BURST_MS = 600;
  //: עומק מחסנית הביטול לכל פתק. בזיכרון בלבד.
  const UNDO_MAX_STEPS = 50;
  //: מרווח פנוי מתחת לפתק האחרון במצב אינסופי — תמיד יש לאן לגרור.
  const INFINITE_PAD = 700;
  //: ובכיבוי, רק נשימה קטנה מתחת לפתק האחרון.
  const SURFACE_TAIL_PAD = 24;
  //: **מהי לחיצה ממושכת — תשובה אחת לכל הפתק.** כל מי שמזהה לחיצה
  //: ממושכת בפתק (למשל ``_enableDrag`` בכותרת, ו-``_enableViewLongPress``
  //: בתצוגה בזמן חיפוש) קורא את שני הקבועים האלה, ולא מספר משלו. תזוזה
  //: של יותר מ-``LONG_PRESS_SLOP_PX`` באחד הצירים מבטלת את הלחיצה.
  const LONG_PRESS_MS = 450;
  const LONG_PRESS_SLOP_PX = 6;
  //: המחלקה שעוטפת התאמה של החיפוש בתוך פתק. **לא** ``md-highlight``:
  //: החיפוש של עמוד המסמך מנקה לפי המחלקה ההיא, והוא היה מוחק גם את שלנו.
  const NOTE_SEARCH_HIT_CLASS = 'sticky-note-search-hit';
  //: ----- שרשורי תגובות -----
  //: מספר הגוונים של בועות השרשורים: שרשור N מקבל ``data-tone`` של ``(N - 1) % 3`` —
  //: העיצוב ("index % 3"). הצבעים עצמם ב-``sticky-notes.css``, לפי ``data-tone``.
  const THREAD_TONE_COUNT = 3;
  //: תקרת זמן לכל בקשה שעוברת ב-``_apiFetch`` — השרשורים, ההעברה לארכיון והנעיצה לעמוד
  //: הקבצים. **של הלקוח, כי בשרת אין:** worker של gevent מודד את שתיקת ה-worker ולא את
  //: אורך הבקשה, וחיבור half-open אינו מחזיר דבר. בזמן ההמתנה כפתורים מושבתים או דגל
  //: דלוק, ולכן בלי תקרה בקשה תקועה אחת הייתה נועלת אותם לתמיד
  //: (``wait-without-own-deadline``). אותו מספר ואותו נימוק כמו ``FETCH_TIMEOUT_MS`` של
  //: דגימת התזכורות ב-``base.html``.
  const API_FETCH_TIMEOUT_MS = 15 * 1000;

  /**
   * אורך טקסט כפי שהשרת סופר אותו — ב-code points, כמו ``len()`` של פייתון.
   *
   * ``String.length`` סופר יחידות UTF-16: אימוג'י הוא יחידה אחת בפייתון ושתיים ב-JS,
   * ולכן 10,001 אימוג'ים קיבלו אזהרת חריגה על פתק שהשרת מקבל בלי בעיה — פי שניים.
   * הפירוק למערך מפצל לפי code points, וזו בדיוק הספירה של פייתון. משותף לאזהרת
   * האורך של הפתק (``_checkContentLength``) ולמונה התווים בחלונית השרשור.
   */
  function codePointLength(text){ return [...String(text == null ? '' : text)].length; }

  /**
   * טקסט כמו שתיבת טקסט מחזירה אותו מ-``value``: ``\r\n`` ו-``\r`` בודד הופכים ל-``\n``. זה ה-"API value"
   * של ``textarea`` ב-HTML Standard (normalize newlines), ונמדד בכרומיום: ``'a\r\nb\rc'`` חוזר כ-``'a\nb\nc'``.
   * **ההשוואה בין מה שבתיבה למה שבשרת עוברת כאן**, כי השרת שומר את הגוף כמו שנשלח — וסוכן ב-MCP יכול לכתוב
   * ``\r\n``. בלי זה פתק כזה נראה "משונה מהבסיס" מהרגע שנטען: עדכון ממקום אחר היה מעלה עליו התראה במקום
   * להתחלף, וסגירה או העברה לארכיון היו נעצרות על שינוי שהמשתמש לא עשה.
   */
  function asTextareaValue(text){
    return String(text == null ? '' : text).replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  }

  // ── שדה של פתק מחזיק רק מה שהעמוד הציב בו, או מה שהגיע באירוע קלט ───────────────
  //
  // **למה זה קיים.** ב-3.12.2026 פתקים קיבלו גוף של פתקים אחרים. כרומיום, בחזרה לעמוד דרך ההיסטוריה ובשחזור לשוניות,
  // מחזיר לשדות טופס את מה שהיה בהם — ולתיבות בלי ``name`` הוא מחזיר **לפי הסדר שלהן במסמך**, בלי אירוע ``input``
  // (``FormController::RestoreAllControlsInDocumentOrder`` ב-``form_controller.cc`` של Blink, ``chromium/chromium@d110e6c0``;
  // נמדד ב-``tests/test_form_restore_browser.py``). הסדר של הפתקים בעמוד תלוי במצב: ``loadNotes`` משאיר במקומו פתק
  // שנגעו בו, חלונית שרשור פתוחה מוסיפה תיבה ריקה, והקאש שממנו העמוד מצויר יכול להיכתב בסדר של לשונית אחרת
  // (``_afterRemoteApplied``) — ולכן הערכים נחתו בפתקים אחרים. הקוד ראה "התיבה שונה מהבסיס" והתייחס לזה כעריכה של
  // המשתמש: הפתק לא נבנה מחדש מהשרת, בהסתרה נכתבה ממנו טיוטה, והטעינה הבאה שמרה אותה. השחזור, בכרומיום ומול השרת —
  // ``test_coming_back_to_the_board_moves_no_text_between_notes``.
  //
  // **שתי שכבות.** (א) כל שדה של פתק נושא ``name`` ייחודי לפי מזהה הפתק (``_renderNote``, ``_ensureThreadPanel``), ולכן
  // הדפדפן מחזיר ערך רק לשדה של אותו פתק, ולא לפי המיקום בעמוד (אותו קובץ מדידה). (ב) כאן: ערך שהגיע לשדה בלי קלט אינו
  // משמש לשום דבר — גם הערך הישן של אותו פתק, שהדפדפן ממשיך להחזיר, וגם מה שדפדפן אחר, תוסף או קוד עתידי יכתבו.
  //
  // **בלי ``autocomplete="off"``, בכוונה.** הוא היה מונע מכרומיום להחזיר לשדה ערך כלשהו (נמדד), אבל בכרום לאנדרואיד
  // שדה כזה מסמן למקלדת שאין צורך בהצעות מילים (``TYPE_TEXT_FLAG_NO_SUGGESTIONS`` — ``ImeUtils.java`` תחת
  // ``content/public/android``, ``chromium/chromium@d110e6c0``). לפי התיעוד של הדגל באנדרואיד (``InputType.java``,
  // ``aosp-mirror/platform_frameworks_base@1cdfff55``) רוב המקלדות מפסיקות אז גם לתקן הקלדה, והקלדה בהחלקה נשענת על
  // ההצעות. נקרא בקוד המקור, ולא נמדד במכשיר.
  // ``tests/sticky-notes-target.test.js`` נועל שהשדות אינם נושאים אותו.

  /** העוקבים של שדות הפתק, לפי האלמנט (``trackFieldValue``). */
  const FIELD_VALUES = new WeakMap();

  /** שדות העריכה של פתק — תיבת התוכן ושדה השם. אלה השדות ש-``_renderNote`` עוקב אחריהם, ו-``_healFields`` בודק. */
  const NOTE_FIELD_SELECTORS = ['.sticky-note-content', '.sticky-note-title'];

  /** מתאר התכונה ``value`` שהדפדפן מגדיר לאלמנט (על אב-הטיפוס שלו) — או ``null`` כשאין כזה (אובייקט דמה בבדיקות). */
  function nativeValueAccessor(el){
    for (let proto = Object.getPrototypeOf(el); proto; proto = Object.getPrototypeOf(proto)) {
      const desc = Object.getOwnPropertyDescriptor(proto, 'value');
      if (desc) return (typeof desc.get === 'function' && typeof desc.set === 'function') ? desc : null;
    }
    return null;
  }

  /**
   * **עוקב אחרי הערך של שדה בפתק** — תיבת התוכן או שדה השם — וזוכר את הערך האחרון שהגיע בדרך מוכרת:
   *
   * - **השמה מקוד העמוד** (``el.value = ...``). על האלמנט מוגדרת תכונת ``value`` משלו, שעוטפת את זו של הדפדפן, ולכן כל
   *   השמה מהעמוד עוברת כאן — גם ממקום שייכתב בעתיד, בלי שיצטרך לזכור לדווח.
   *
   *   **וגם כל קריאה:** ``el.value`` מחזיר לקוד של העמוד את הערך המוכר, ולא את מה שהדפדפן מחזיק בשדה. הקוד קורא את השדה
   *   ישירות במקומות רבים (מחסנית הביטול, המשך רשימה, ההעתקה, הפיוס), ורק חלקם עוברים ב-``_localFields`` — כך ערך
   *   שהגיע בלי קלט אינו מגיע לאף אחד מהם, בלי שכל מקום יצטרך לזכור לבדוק. הקריאה אינה נוגעת בשדה עצמו: מה שהמשתמש
   *   רואה חוזר לערך המוכר ב-``heal`` (``_healFields``).
   * - **אירוע ``input``** — הקלדה, הדבקה, גרירה, ביטול, תיקון איות, הכתבה: הדפדפן יורה אותו בכל שינוי של המשתמש בערך
   *   (HTML Standard, "The textarea element": "Any time the user causes the element's raw value to change"; UI Events,
   *   "Input Event Order": ``beforeinput``, עדכון ה-DOM, ``input``). המאזין נרשם כאן, בבניית השדה, ולכן רץ לפני המאזינים
   *   של המנהל.
   *
   * **על מה זה נשען: הדפדפן יורה ``input`` באותה פעולה שבה הוא משנה את הערך,** ולכן שום קוד של העמוד אינו רץ בין השינוי
   * לאירוע, והקלדה אינה נראית לרגע כערך לא מוכר. נקרא בקוד המקור של שלושת המנועים: ``CompositeEditCommand::AppliedEditing``
   * ב-Blink (``chromium/chromium@d110e6c0``), ``Editor::appliedEditing`` ב-WebKit (``webkit/webkit@33c73ae3``),
   * ``EditorBase::DispatchInputEvent`` ב-Gecko (``mozilla-firefox/firefox@5704be96``). נמדד רק בכרומיום.
   *
   * כתיבה של הדפדפן עצמו לערך הפנימי (החזרת טופס) אינה עוברת בתכונה שעל האלמנט ואינה יורה ``input`` — ולכן אחריה
   * ``drifted()`` אמת, קוד של העמוד ממשיך לקרוא את הערך המוכר, ו-``heal()`` מחזיר אותו גם לשדה.
   *
   * **אלמנט בלי תכונת ``value`` של אב-טיפוס, עם קריאה והשמה, אינו נעטף — וזה נרשם ב-console.** בדפדפן התכונה קיימת
   * על ``HTMLTextAreaElement`` ועל ``HTMLInputElement``, ולכן מי שמגיע לכאן הוא אובייקט דמה של בדיקה (אין בו ערוץ שעוקף את
   * העמוד, ואין מה לזהות), או סביבה שבה השכבה הזו אינה פועלת לשדה. האזהרה היא כדי שהמקרה השני לא יעבור בשקט.
   */
  function trackFieldValue(el){
    const existing = FIELD_VALUES.get(el);
    if (existing) return existing;
    const native = nativeValueAccessor(el);
    if (!native) {
      console.warn('sticky note: this field has no value accessor to wrap, so a value that reaches it without input is not detected');
      const untouched = { known: () => el.value, drifted: () => false, heal: () => false };
      FIELD_VALUES.set(el, untouched);
      return untouched;
    }
    const read = () => native.get.call(el);
    const write = (v) => { native.set.call(el, v); };
    let known = read();
    Object.defineProperty(el, 'value', {
      configurable: true,
      enumerable: true,
      get(){ return known; },
      // מה שנזכר הוא מה שהשדה מחזיר אחרי ההשמה, ולא מה שהושם: הדפדפן מנרמל סופי שורות (``asTextareaValue``).
      set(v){ write(v); known = read(); },
    });
    if (el.addEventListener) el.addEventListener('input', () => { known = read(); }, true);
    const tracker = {
      /** הערך האחרון שהעמוד הציב או שהגיע בקלט. */
      known: () => known,
      /** האם השדה מחזיק עכשיו ערך שלא הגיע בדרך מוכרת. */
      drifted: () => read() !== known,
      /** מחזיר לשדה את הערך המוכר; ``true`` כשהיה מה להחזיר. */
      heal: () => {
        if (read() === known) return false;
        write(known);
        return true;
      },
    };
    FIELD_VALUES.set(el, tracker);
    return tracker;
  }

  /**
   * **השמירות שלנו שעוד לא אושרו, בצורה שנשמרת עם טיוטה** (``entry.unconfirmed`` — ``{content?, title?}`` של כל שמירה
   * שיצאה ולא נענתה, ואיתם ``sentToken`` ו-``sentAt``: האסימון שהיא נשאה ומתי יצאה — ראו ``_unconfirmedMayLand``), עד
   * ``UNCONFIRMED_SENDS_MAX`` האחרונות. ``_writeHeldDraft`` כותב אותן עם הטיוטה, והטעינה שמוצאת אותה קוראת אותן
   * (``evaluateHeldDraft``): שמירה שהייתה באוויר כשהעמוד נסגר עוד יכלה לנחות, ואז השרת מחזיק אותה ולא את הטיוטה —
   * וההכרעה על הטיוטה צריכה לדעת שהיא שלנו. בקריאה
   * מהאחסון זה קלט חיצוני (U3): רשומה שאינה אובייקט, שדה טקסט שאינו מחרוזת, אסימון שאינו מחרוזת או ``null``, וזמן שאינו
   * מספר סופי — נזרקים, וטיוטה שנכתבה לפני השדות האלה נקראת כרגיל. הטיוטה עצמה נשארת, כי היא הטקסט של המשתמש.
   *
   * **שמירה שחוזרת על עצמה נספרת פעם אחת** — אותו גוף, אותו שם ואותו אסימון. לזיהוי ולהכרעה (``fieldsOfLandedSend``,
   * ``sendMayStillLand``) שתיים כאלה הן שמירה אחת, ונשארת המאוחרת — במקום ובזמן: שמירות נרשמות לפי סדר היציאה
   * (``_rememberUnconfirmed``), ו-``restoredUnconfirmed`` מוסיף את הטקסט שבטיוטה אחרון, עם זמן הכתיבה שלה. בלי זה התקרה
   * סופרת חזרות, וחזרות דוחקות החוצה שמירה שעוד יכולה לנחות.
   */
  function unconfirmedSnapshots(list){
    if (!Array.isArray(list)) return [];
    const out = [];
    const at = new Map();
    for (const s of list) {
      if (!s || typeof s !== 'object' || Array.isArray(s)) continue;
      const snap = {};
      if (typeof s.content === 'string') snap.content = s.content;
      if (typeof s.title === 'string') snap.title = canonicalTitleText(s.title);
      if (!Object.keys(snap).length) continue;
      if (typeof s.sentToken === 'string' || s.sentToken === null) snap.sentToken = s.sentToken;
      if (Number.isFinite(s.sentAt)) snap.sentAt = s.sentAt;
      const has = (field) => Object.prototype.hasOwnProperty.call(snap, field);
      const key = JSON.stringify([has('content'), snap.content, has('title'), snap.title, has('sentToken'), snap.sentToken]);
      if (at.has(key)) out[at.get(key)] = null;
      at.set(key, out.length);
      out.push(snap);
    }
    return out.filter(Boolean).slice(-UNCONFIRMED_SENDS_MAX);
  }

  /**
   * **השמירות שלנו שטיוטה מהאחסון מביאה איתה** — השמירות שבאוויר שהיא זכרה (``unconfirmedSnapshots``), ועוד
   * הטקסט שבה, כי ייתכן שהשמירה שלו כבר נחתה. לשמירה בלי אסימון או בלי זמן (הטקסט שבטיוטה, או טיוטה שנכתבה לפני
   * השדות האלה) — האסימון של הבסיס שלה וזמן הכתיבה שלה: היא יצאה לכל המאוחר כשהטיוטה נכתבה. ראו ``sendMayStillLand``.
   * **מקום אחד לכל הקוראים:** הטעינה שמוצאת את הטיוטה מזהה לפיה שמירה שלנו שנחתה (``evaluateHeldDraft``,
   * ``_restoreHeldDraft``), ו-``_writeHeldDraft`` שומר אותה כמה שהטיוטה מכירה (``entry.draftKnows``) — חישוב שונה
   * ביניהם היה מכריע על שמירה מול רשימה שהטעינה הבאה לא תראה.
   */
  function restoredUnconfirmed(draft){
    const sent = { sentToken: draft.base.updated_at, sentAt: draft.ts };
    const sends = unconfirmedSnapshots(draft.unconfirmed).map((s) => Object.assign({}, sent, s));
    return unconfirmedSnapshots(sends.concat([Object.assign({ content: draft.local.content, title: draft.local.title }, sent)]));
  }

  /**
   * **האם שמירה שלנו (צילום ב-``entry.unconfirmed``) יכולה לנחות, או שנחתה — מול האסימון שבבסיס עכשיו.** ההכרעה היא
   * של המקום היחיד שקובע: ``prev_updated_at`` — שמירה נוחתת רק כשהאסימון בשרת עדיין זה שהיא נשאה (``update_note`` דוחה
   * ב-409 אסימון ישן). לכן כן — כשהיא נשאה את האסימון שבבסיס, כלומר שום כתיבה שהזיזה אותו לא נצפתה מאז שיצאה; או
   * כשהיא יצאה בלי אסימון (``null`` — פתק שאין לו אסימון בבסיס, ``_withToken``), כי השרת בודק התנגשות רק כשהאסימון
   * נשלח (``update_note`` ו-``batch_update_notes``). צילום בלי השדה — אין ממה לדעת, ולא. משותף ל-``_unconfirmedMayLand``
   * ולזיהוי של שמירה שלנו בפיוס (``_reconcileFields``): הגדרה אחת לשאלה אחת.
   */
  function sendCouldLand(snap, baseToken){
    return snap.sentToken === null || (typeof snap.sentToken === 'string' && snap.sentToken === (baseToken || null));
  }

  //: שדות העריכה של פתק — הגוף והשם. מי שעובר "על כל שדה עריכה" עובר על הרשימה הזו.
  const EDIT_FIELDS = Object.freeze(['content', 'title']);

  /** האם מטען של שמירה נושא שדה עריכה (``EDIT_FIELDS``) — ולא רק מיקום, גודל או צבע. ההודעה "אין חיבור לשרת" נשענת עליו. */
  function carriesNoteText(payload){
    return !!payload && EDIT_FIELDS.some((f) => Object.prototype.hasOwnProperty.call(payload, f));
  }

  /**
   * **אילו שדות עריכה ש-``remote`` מחזיק הם שמירה שלנו שנחתה** — מתוך ``sends`` (צילומים כמו ב-``entry.unconfirmed``), מול
   * ``base`` (גוף, שם קנוני ואסימון). הכלל של הפיוס, במקום אחד לשני הקוראים שלו (``_reconcileFields``, ``evaluateHeldDraft``):
   * שמירה מסבירה ערך רק כשהיא יכלה לנחות (``sendCouldLand``, מול האסימון שב-``base``), **ושמירה אחת צריכה להסביר את כל השדות
   * שמתאימים לשמירות שלנו** — מבין השמירות שנשאו את האסימון שבבסיס רק אחת יכלה לנחות, כי הראשונה שנוחתת מזיזה אותו. גוף
   * שמתאים לשמירה אחת ושם שמתאים לאחרת הם צירוף שאף שמירה לא כתבה, ואז הרשימה ריקה. ``remote.title`` קנוני, כמו בצילומים.
   */
  function fieldsOfLandedSend(sends, base, remote){
    const has = (s, field) => Object.prototype.hasOwnProperty.call(s, field);
    const canLand = (sends || []).filter((s) => sendCouldLand(s, base.updated_at));
    const explains = (s, field) => has(s, field) && s[field] === remote[field];
    const matching = EDIT_FIELDS.filter((f) => remote[f] !== base[f] && canLand.some((s) => explains(s, f)));
    const landed = matching.length ? canLand.find((s) => matching.every((f) => explains(s, f))) : null;
    return landed ? matching : [];
  }

  /**
   * **האם אחת מ-``sends`` — שמירה שלנו שעוד לא אושרה — שונה מ-``shown`` ועוד יכולה לנחות.** ``token`` הוא האסימון שהשרת
   * מחזיק לפי מה שידוע עכשיו, ו-``shown`` — הגוף והשם (קנוני) שהיא נבדקת מולם. "יכולה לנחות" לפי ``sendCouldLand``, ובגבול
   * זמן: שמירה שיצאה לפני יותר מ-``HELD_DRAFT_MAX_AGE_MS`` אינה נחשבת, אחרת שמירה שלא נחתה לעולם הייתה מחזיקה טיוטה לתמיד.
   * מקום אחד לשני הקוראים: ``_unconfirmedMayLand`` (מה שבמסך) ו-``_restoreHeldDraft`` (מה שהשרת מחזיק, מול טיוטה שמצאנו).
   */
  function sendMayStillLand(sends, token, shown){
    const now = Date.now();
    const has = (s, field) => Object.prototype.hasOwnProperty.call(s, field);
    const recent = (s) => Number.isFinite(s.sentAt) && now - s.sentAt <= HELD_DRAFT_MAX_AGE_MS;
    const differs = (s) => (has(s, 'content') && asTextareaValue(String(s.content == null ? '' : s.content)) !== asTextareaValue(shown.content))
      || (has(s, 'title') && canonicalTitleText(String(s.title == null ? '' : s.title)) !== shown.title);
    return (sends || []).some((s) => sendCouldLand(s, token || null) && recent(s) && differs(s));
  }

  /**
   * **מה שמירה של טיוטה שנמצאה באחסון הייתה משנה בפתק, כמו שהשרת מחזיק אותו** (``server`` — הפתק מקריאה של השרת, או
   * מהקאש). מחזיר ``{fields, conflict}``: ``fields`` — שדות העריכה שהטיוטה משנה, עם הערך שבה, **בדיוק מה ש"שמור טיוטה" שולח
   * ומה שהרצועה מציגה**; ריק כשהשרת כבר מחזיק את מה שבה. ``conflict`` — אחד מהם השתנה בשרת ממקום אחר מאז הבסיס של הטיוטה.
   *
   * זה אותו כלל שהפיוס מחיל על טקסט שבמסך (``_reconcileFields``), על טיוטה שאינה במסך: שמירה שלנו שנחתה מיישרת את הבסיס של
   * הטיוטה (``fieldsOfLandedSend``, מול ``restoredUnconfirmed`` — השמירות שהיא זכרה ועוד הטקסט שבה); שדה שהטיוטה לא שינתה
   * הולך אחרי השרת; ושדה שהיא שינתה, והשרת כבר מחזיק בו את אותו ערך, אינו נשלח. ההשוואות כמו ב-``_dirtyFields``: הגוף
   * דרך ``asTextareaValue``, והשם קנוני. פונקציה טהורה — היא אינה קוראת את התיבה ואינה נוגעת באחסון.
   */
  function evaluateHeldDraft(draft, server){
    const base = { content: draft.base.content, title: canonicalTitleText(draft.base.title), updated_at: draft.base.updated_at || null };
    const remote = {
      content: String(server.content == null ? '' : server.content),
      title: canonicalTitleText(String(server.title == null ? '' : server.title)),
    };
    for (const f of fieldsOfLandedSend(restoredUnconfirmed(draft), base, remote)) base[f] = remote[f];
    const same = {
      content: (a, b) => asTextareaValue(a) === asTextareaValue(b),
      title: (a, b) => canonicalTitleText(a) === canonicalTitleText(b),
    };
    const fields = {};
    let conflict = false;
    for (const f of EDIT_FIELDS) {
      if (same[f](draft.local[f], base[f]) || same[f](draft.local[f], remote[f])) continue;
      fields[f] = draft.local[f];
      if (remote[f] !== base[f]) conflict = true;
    }
    return { fields, conflict };
  }

  let draftStorageWarned = false;
  /**
   * ``localStorage`` של הטיוטות, או ``null`` כשאין. **גם הקריאה של ``localStorage`` עצמו בתוך ``try``:** כשהאחסון
   * חסום, ה-getter של ``window.localStorage`` זורק (HTML Standard, "SecurityError"), ו-``typeof`` אינו מגן — הוא
   * מגן רק על שם שאינו קיים. זריקה כאן הייתה עוצרת את השמירה בהסתרת הלשונית כולה, גם של פתקים אחרים
   * (``_setupLifecycleGuards``). האזהרה נרשמת פעם אחת, כי זה מצב קבוע של הדפדפן ולא כשל רגעי.
   */
  function draftStorage(){
    try {
      if (typeof localStorage === 'undefined' || !localStorage) return null;
      return localStorage;
    } catch (err) {
      if (!draftStorageWarned) {
        draftStorageWarned = true;
        console.warn('sticky note: browser storage is not available — drafts waiting for a decision are not kept', err);
      }
      return null;
    }
  }

  /**
   * מזהה אקראי לטיוטה — ``crypto.randomUUID`` או ``crypto.getRandomValues``, ובלעדיהם ``Math.random``. **לא חותמת
   * זמן:** שתי לשוניות יכולות ליצור טיוטה באותה אלפית שנייה, ומזהה מבוסס-זמן היה נותן לשתיהן אותו מפתח — בדיוק
   * השיתוף שהמזהה נועד למנוע (``_writeHeldDraft``).
   */
  /** זמן לסדר בין טיוטות — ראו ``_writeHeldDraft``. בלי ``performance`` — ``Date.now()``. */
  function draftClock(){
    try {
      if (typeof performance !== 'undefined' && performance && Number.isFinite(performance.timeOrigin)
          && typeof performance.now === 'function') return performance.timeOrigin + performance.now();
    } catch (_) { /* בלי performance זמין — אלפיות מ-Date.now(), והמפתח מכריע בשוויון */ }
    return Date.now();
  }

  function randomDraftId(){
    try {
      if (typeof crypto !== 'undefined' && crypto && typeof crypto.randomUUID === 'function') return crypto.randomUUID();
      if (typeof crypto !== 'undefined' && crypto && typeof crypto.getRandomValues === 'function') {
        const bytes = new Uint8Array(16);
        crypto.getRandomValues(bytes);
        return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
      }
    } catch (_) { /* בלי crypto זמין — ``Math.random`` מתחת; מספיק למזהה שאינו סוד */ }
    return Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2);
  }

  /** מספר לתצוגה עם מפריד אלפים ("4,000"), כמו בעיצוב. */
  function formatCount(n){ return Number(n).toLocaleString('he-IL'); }

  /** "3 תגובות", וביחיד "1 תגובה" — הניסוח שבעיצוב. */
  function commentCountLabel(n){ return n === 1 ? '1 תגובה' : `${formatCount(n)} תגובות`; }

  // ----- כלי MD: התבניות שהחלונית מזריקה לתוכן הפתק -----
  //
  // **תבנית היא רשימת חלקים**: מחרוזת נכתבת כמו שהיא, ו"משבצת" (``slot``) היא טקסט למילוי עם
  // ``placeholder``. ``fromSelection`` היא המשבצת שהטקסט המסומן בפתק נכנס אליה במקום ה-placeholder,
  // ו-``selectAfter`` היא המשבצת שמסומנת אחרי ההזרקה — מה שהמשתמש ממלא עכשיו. ``block`` אומר
  // שהתבנית חייבת לעמוד בשורות משלה (``:::`` נפתח רק בתחילת שורה — ``MD_CONTAINER_OPEN_RE``);
  // ``inline`` אומר שהיא בתוך שורה, ולכן אינה מקבלת טקסט מסומן שחוצה שורות. ההזרקה עצמה —
  // ``_mdToolInsertion``.
  //
  // **הטקסט למילוי מינימלי בכוונה**, בשונה מהתבניות של ``markdown-toolbar.js``: שם טקסט הדגמה ארוך,
  // וכאן מילה אחת שמסומנת ומוחלפת בהקלדה הראשונה.
  const MD_TOOL_LINK = Object.freeze({
    id: 'link', label: 'קישור', iconShapes: LINK_ICON_SHAPES, inline: true,
    parts: Object.freeze(['[', Object.freeze({ slot: 'text', placeholder: 'טקסט הקישור' }), '](',
      Object.freeze({ slot: 'url', placeholder: 'https://' }), ')']),
    fromSelection: 'text', selectAfter: 'url',
  });
  const MD_TOOL_DETAILS = Object.freeze({
    id: 'details', label: 'בלוק מתקפל', iconShapes: DETAILS_ICON_SHAPES, block: true,
    parts: Object.freeze(['::: ' + MD_DETAILS_TYPE + ' ', Object.freeze({ slot: 'title', placeholder: 'כותרת' }), '\n',
      Object.freeze({ slot: 'body', placeholder: 'תוכן' }), '\n:::']),
    fromSelection: 'body', selectAfter: 'title',
  });
  /**
   * תבנית האלרט לסוג אחד. **הסוגים אינם רשימה כאן**: הם המפתחות של ``ADMONITION_TITLES`` — המקום
   * היחיד שמגדיר מהו סוג אלרט, וממנו גם ``_containerSpec`` מזהה אלרט בתצוגה — והתווית היא הערך שם.
   * לכן סוג שיתווסף לקובץ ההוא יופיע בחלונית מעצמו (``_mdTools``).
   *
   * כשהטקסט המסומן ממלא את התוכן, אין עוד מה למלא, והסמן נעמד בסוף התוכן — בתוך הבלוק (הכרעה של
   * המשתמש).
   */
  function mdAlertTool(type, label){
    return Object.freeze({
      id: 'alert-' + type, label, alertType: type, block: true,
      parts: Object.freeze(['::: ' + type + '\n', Object.freeze({ slot: 'body', placeholder: 'תוכן ההתראה' }), '\n:::']),
      fromSelection: 'body', selectAfter: 'body',
    });
  }
  //: סוג אלרט כשר להזרקה: אותיות לטיניות קטנות בלבד. אותיות — כמו קבוצת הסוג ב-
  //: ``MD_CONTAINER_OPEN_RE``; קטנות — כי ``_containerSpec`` מקטין את הסוג שנכתב לפני שהוא מחפש אותו
  //: במפה. סוג אחר לא היה מזוהה כמכולה בתצוגה, והכפתור היה מזריק טקסט שנשאר טקסט.
  const MD_TOOL_ALERT_TYPE_RE = /^[a-z]+$/;

  const AUTO_SAVE_FORCE_INTERVAL_MS = 3500;
  const CACHE_TTL_MS = 24 * 60 * 60 * 1000; // 24h

  // ── ההודעה "אין חיבור לשרת" — מה תופס פינה של המסך (``_offlineObstacles``) ───────────────────
  //: שני החיישנים השקופים של מה שבולט מהפתק — הם נושאים את ``sticky-note-outside``, אבל אינם נראים, ואינם תופסים מקום.
  const OFFLINE_NOTICE_SENSORS = '.sticky-threads-room, .sticky-note-search-room';
  //: מה שצף על העמוד בכל המשטחים שההודעה מופיעה בהם (חוץ מעמוד הקבצים, שם הפתק מעל שכבה עם רקע): כפתור הפתק החדש, סרגל
  //: הלוח, הנאבבר (תפוס רק כשהוא בתצוגה — המלבן שלו מחוץ למסך אינו חותך אף פינה), ותוכן העניינים והסימניות של המסמך.
  const OFFLINE_NOTICE_PAGE_CHROME = '.sticky-note-fab, .board-toolbar, .navbar, .md-toc, .md-toc-mini-btn, .bookmarks-toggle-btn';

  // ── עדכון בזמן אמת ─────────────────────────────────────────────────
  //
  // הדגימה רצה ב-``VisiblePoll`` (``static/js/utils/visible-poll.js``), אותה שרשרת של בועת התזכורות,
  // והמספרים כאן הם מה שייחודי לפתקים. **כל 15 שניות כשהלשונית גלויה** — המקרה הנפוץ הוא סוכן שכותב
  // דרך ה-MCP בזמן שהלשונית פתוחה לצד הצ'אט, ושם המשתמש מחכה לראות. בלשונית מוסתרת אין דגימה בכלל,
  // והחזרה אליה (או לחלון) שואלת מיד — לכל היותר פעם ב-``LIVE_POLL_RETURN_FLOOR_MS``, כי במכשיר נייד
  // כל מעבר בין אפליקציות הוא חזרה. כשל מכפיל את ההמתנה מ-``LIVE_POLL_MS`` עד ``LIVE_POLL_MAX_MS``.
  // הבקשה עצמה קלה: מזהה, אסימון וצבע לכל פתק, בלי תוכן (``?versions=1`` בשרת).
  const LIVE_POLL_MS = 15 * 1000;
  const LIVE_POLL_MAX_MS = 5 * 60 * 1000;
  const LIVE_POLL_RETURN_FLOOR_MS = 5 * 1000;
  // אותה תקרה של בועת התזכורות, וגם של ``API_FETCH_TIMEOUT_MS`` שמתחת: ה-worker של gevent אינו
  // מגביל בקשה, ולכן הלקוח מגביל.
  const LIVE_POLL_TIMEOUT_MS = 15 * 1000;
  // 429: לפחות דקה, או מה שהשרת ביקש ב-``Retry-After`` אם הוא ארוך יותר.
  const LIVE_POLL_RATE_LIMIT_MS = 60 * 1000;
  // כמה פתקים נמשכים במלואם בסבב אחד. בדרך כלל אחד או שניים (סוכן כתב פתק); השאר — בסבב הבא.
  const LIVE_POLL_MAX_FETCHES = 20;
  // כמה שמירות "שעוד לא אושרו" נזכרות לכל פתק — ראו ``_rememberUnconfirmed``.
  const UNCONFIRMED_SENDS_MAX = 8;
  // אחרי שהאצבע עוזבת פתק: כמה זמן עדכון מהשרת עוד מחכה, כדי שהלחיצה (שבמגע יכולה להגיע במשימה
  // נפרדת אחרי ``pointerup``) תגיע לתצוגה שעליה היא חושבה. ראו ``_deferWhilePressed``.
  const PRESS_SETTLE_MS = 350;
  // **טיוטה שמחכה להחלטה** — הטקסט שהוקלד בפתק שעדכון מהשרת מחכה בו ל"עדכן" או "התעלם". היא נשמרת בדפדפן
  // כל עוד הבחירה ממתינה (``_syncHeldDraft``), וגם בפירוק המנהל (``_persistHeldDrafts``, החלפת קובץ בדפדפן הריפו)
  // ובהסתרת הלשונית (``_persistDraftsThatWontSurviveClose``). כשהפתק מוצג שוב היא מוצגת ברצועה בתוך הפתק, ומחכה
  // ל"שמור טיוטה" או "ותר על הטיוטה" — היא אינה נכנסת לתיבה ואינה נשמרת לבד. ראו ``_restoreHeldDraft``.
  // **לא בקאש של הפתקים:** הוא מחזיק בכוונה רק את מה שהשרת שמר (``_afterRemoteApplied``), נכתב מחדש בכל טעינה,
  // והמפתח שלו הוא של המשטח — בזמן שהמפתח כאן הוא של הפתק, כי אותו פתק יכול להיות מוצג במשטח אחר. שבוע —
  // מעבר לזה הבסיס שהטקסט נשען עליו ישן מכדי שהשוואה אליו תגיד משהו, והטיוטה נזרקת עם אזהרה בקונסול.
  // **לכל טיוטה מפתח משלה** — ``<קידומת><מזהה פתק>:<מזהה טיוטה>`` (``_writeHeldDraft``), ולא מפתח אחד לפתק: אותו
  // פתק יכול להיות פתוח בכמה לשוניות, ולשונית שבה הוא נקי הייתה מוחקת את הטיוטה של הלשונית שבה הוקלד. המפתח בלי
  // מזהה טיוטה הוא הצורה הקודמת, ונקרא עדיין (``_listHeldDrafts``).
  const HELD_DRAFT_KEY_PREFIX = 'sticky-notes:held-draft:';
  const HELD_DRAFT_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;
  // כמה פעמים ``_flushFor`` ממתין לשמירה שבאוויר לפני שהוא שולח את מה שבתור. בכל פעם הוא ממתין לבקשה
  // אמיתית עם תקרת זמן (``saveRequestSignal``), ולכן ההמתנה חסומה; התקרה כאן היא רק נגד שרשרת של
  // שמירות שנפתחות בזו אחר זו בזמן ההמתנה — מה שבתור יוצא אז בסבב הבא.
  const FLUSH_WAIT_ROUNDS = 4;

  /**
   * סיגנל עם תקרת זמן לבקשת שמירה — ``AbortSignal.timeout`` או, בדפדפן שאינו מכיר אותו, ``AbortController``
   * עם טיימר (נפילה-לאחור על היעדר יכולת, לא על כשל). **בלי תקרה, שמירה תקועה הייתה חוסמת את הפתק לנצח:**
   * שמירה אחת בכל רגע לכל פתק (``_flushFor``, ``_performSaveBatch``), ובקשה שאינה חוזרת — חיבור half-open,
   * שאין לו תקרה בשרת — הייתה משאירה את הפתק "באוויר" וכל שמירה שלו הייתה מחכה לה
   * (``wait-without-own-deadline``). חריגת זמן נדחית כשגיאת רשת, ונופלת לאותו מסלול: "לא ידוע" — השרת
   * אולי כתב, המטען חוזר לתור, ו-``_rememberUnconfirmed`` מזהה אחר כך את הכתיבה כשלנו.
   */
  function saveRequestSignal(){
    if (typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') {
      return AbortSignal.timeout(API_FETCH_TIMEOUT_MS);
    }
    if (typeof AbortController === 'function') {
      const ctrl = new AbortController();
      setTimeout(() => ctrl.abort(), API_FETCH_TIMEOUT_MS);
      return ctrl.signal;
    }
    return undefined;
  }

  // ── שמירה ו-keepalive: מכסה משותפת של 64KiB ─────────────────────────
  //
  // שמירה יוצאת עם ``keepalive`` כדי שתמשיך גם אחרי שהעמוד נסגר. אבל לבקשות כאלה יש מכסה: **סכום הגופים של
  // כל בקשות ה-keepalive שבאוויר**, יחד עם הגוף החדש, לא יעבור 64KiB — אחרת הבקשה נכשלת ב-network error
  // (Fetch Standard, ה-Living Standard שעודכן ב-20.11.2026, סעיף 4.6 "HTTP-network-or-cache fetch", צעד 10; הספירה
  // היא של ה-fetch group של ה-client — הדף, ולא Service Worker). בקשה נחשבת "באוויר" עד שגוף התשובה שלה
  // נגמר (ה-done flag נדלק ב-"fetch response handover"). נמדד בכרומיום 158 ב-27.11.2026: גוף בודד של 65,536
  // בתים עובר ו-65,537 נכשל; 40,000 ועוד 25,536 שיוצאים יחד עוברים, ו-25,537 לא; ותשובה שלא נקראה ממשיכה לתפוס
  // את המכסה.
  //
  // **עד נובמבר 2026 כל שמירה יצאה עם ``keepalive``**, וגוף מעל המכסה לא יצא מהעמוד בכלל: ``Failed to fetch``,
  // "השמירה נכשלה", וניסיון חוזר לנצח. נמדד בדף הלוח באותו יום: פתק של 24,400 אותיות עבריות נשמר, ושל 24,600
  // לא — וגם לא 15,000 אימוג'י, מתחת לתקרה של אז. עכשיו
  // ``keepalive`` רק כשהגוף נכנס במה שנשאר מהמכסה, ושמירה אחרת יוצאת כבקשה רגילה. מה שבקשה כזו מאבדת הוא רק
  // ההמשך אחרי סגירת העמוד, ושם שני דברים מכסים אותה: הדפדפן שואל לפני סגירה (``_hasHeldLocalEdits``), והטקסט
  // נשמר כטיוטה בדפדפן כשהלשונית מוסתרת או נסגרת (``_persistDraftsThatWontSurviveClose``) — לטאבלט, שבו סגירת
  // לשונית אינה מציגה את השאלה.

  //: המכסה, בבתים — ראו למעלה.
  const KEEPALIVE_QUOTA_BYTES = 64 * 1024;
  //: הבתים של שמירות ה-keepalive **שלנו** שבאוויר. ``fetch`` אינו חושף את הספירה של הדפדפן, ולכן היא נספרת
  //: כאן — ברמת המודול, כי המכסה היא של העמוד ולא של מנהל אחד. בעמוד אין בקשות keepalive אחרות.
  let keepaliveBytesInFlight = 0;

  /** כמה בתים הגוף תופס ב-UTF-8, כמו ש-``fetch`` שולח אותו; ``null`` כשאין ``TextEncoder``. */
  function utf8Length(text){
    if (typeof TextEncoder === 'undefined') return null;
    return new TextEncoder().encode(text).length;
  }

  /**
   * **בקשת שמירה — המקום היחיד שמחליט על ``keepalive``** (``_sendUpdate`` ו-``_performSaveBatch``).
   *
   * ``keepalive`` רק כשהגוף נכנס במה שנשאר מ-``KEEPALIVE_QUOTA_BYTES``. בלי ``TextEncoder`` אי אפשר למדוד,
   * והבקשה יוצאת רגילה — היא נשמרת כל עוד העמוד פתוח, ו-``keepalive`` על גוף שאינו נכנס לא היה יוצא בכלל.
   * ``flight`` (אופציונלי) מקבל ``keepalive`` עם ההחלטה, לפני שהבקשה יוצאת — ממנו ``_hasHeldLocalEdits``
   * יודע אם השמירה תמשיך אחרי סגירה.
   *
   * **גוף התשובה נקרא תמיד, ורק אחריו המכסה משתחררת**: תשובה שלא נקראה ממשיכה לתפוס את המכסה בדפדפן,
   * ושחרור לפניה היה שולח את הבקשה הבאה ל-``keepalive`` שהדפדפן ידחה. **וההמתנה כולה חסומה בזמן**, גם לגוף:
   * ``saveRequestSignal`` חל גם על ``resp.json()`` (נמדד בכרומיום 158: סיגנל שפג אחרי שהכותרות הגיעו דוחה את
   * קריאת הגוף ב-``TimeoutError``), ולכן ה-``finally`` משחרר את ההזמנה לכל המאוחר בתום תקרת הזמן — שרת ששותק
   * באמצע הגוף אינו תופס את המכסה לתמיד.
   *
   * @returns {Promise<{resp: Response, json: any}>} ``json`` הוא ``null`` כשהגוף אינו JSON.
   */
  async function sendSaveRequest(url, method, payload, flight){
    const body = JSON.stringify(payload);
    const bytes = utf8Length(body);
    const keepalive = bytes !== null && keepaliveBytesInFlight + bytes <= KEEPALIVE_QUOTA_BYTES;
    if (flight) flight.keepalive = keepalive;
    if (keepalive) keepaliveBytesInFlight += bytes;
    try {
      const resp = await fetch(url, {
        method,
        headers: { 'Content-Type': 'application/json' },
        body,
        keepalive,
        signal: saveRequestSignal(),
      });
      let json = null;
      try {
        json = await resp.json();
      } catch(_) {
        // גוף שאינו JSON (למשל דף שגיאה של שרת ביניים) — הקורא מכריע לפי הסטטוס, ו-``json`` נשאר ``null``.
      }
      return { resp, json };
    } finally {
      if (keepalive) keepaliveBytesInFlight -= bytes;
    }
  }

  class StickyNotesManager {
    // מקבל או מזהה קובץ (הצורה ההיסטורית, שנשארת עובדת ביט-זהה), או אובייקט
    // תצורה עבור לוח:
    //   new StickyNotesManager('<file_id>')
    //   new StickyNotesManager({ board: '<board_id>', container: el })
    // ועבור קובץ שמוצג בתוך מסגרת — תצוגת ה-HTML (``html-preview-notes.js``):
    //   new StickyNotesManager({ file: '<file_id>', frame: true, container: el, scroller: () => frameView })
    //
    // התאימות לאחור אינה נוחות — היא מה שמגן על מסלול הקובץ מרגרסיה.
    // md_preview.html קורא בצורה הראשונה ולא משתנה כלל.
    constructor(fileIdOrOptions){
      const opts = (typeof fileIdOrOptions === 'string' || fileIdOrOptions == null)
        ? { file: fileIdOrOptions }
        : (fileIdOrOptions || {});

      // **בדיוק יעד אחד — נאכף, לא נבחר בשקט.** הצורה הקודמת סידרה
      // קדימויות (לוח מנצח ריפו, ריפו מנצח קובץ), ולכן קורא שהעביר שני
      // יעדים קיבל מנהל שעובד — על היעד הלא נכון, בלי שום סימן. השרת
      // דוחה את אותו מסמך ב-``note_target_ambiguous``; הלקוח היה מסתיר.
      //
      // ``repo`` ו-``path`` נדרשים יחד: חצי יעד אינו יעד, בדיוק כמו בשרת.
      const hasBoard = !!opts.board;
      const hasRepo = !!opts.repo;
      const hasPath = !!opts.path;
      const hasFile = opts.file != null && opts.file !== '';
      const hasArchive = opts.archive === true;
      const hasFilesPage = opts.filesPage === true;
      // **``frame`` — קובץ שמוצג בתוך מסגרת: תצוגת ה-HTML** (``html-preview-notes.js``). זה אותו יעד
      // של השרת — פתק על קובץ, ``/api/sticky-notes/<file_id>`` — ולכן אינו נספר כיעד נוסף; מה שמשתנה הוא
      // המשטח בדפדפן, ראו ``frameTarget`` למטה. בלי ``file`` אין לו משמעות, ולכן הוא נדחה ולא נבלע.
      const hasFrame = opts.frame === true;
      if (hasRepo !== hasPath) {
        throw new Error('StickyNotesManager: יעד ריפו חלקי — צריך repo ו-path יחד');
      }
      if (hasFrame && !hasFile) {
        throw new Error('StickyNotesManager: frame בלי file — תצוגת מסגרת היא תמיד של קובץ');
      }
      const kinds = (hasBoard ? 1 : 0) + (hasRepo ? 1 : 0) + (hasFile ? 1 : 0) + (hasArchive ? 1 : 0)
        + (hasFilesPage ? 1 : 0);
      if (kinds > 1) {
        throw new Error('StickyNotesManager: יותר מיעד אחד — file, board, repo, archive ו-filesPage סותרים');
      }
      if (kinds === 0) {
        throw new Error('StickyNotesManager: חסר יעד — file, board, repo+path, archive או filesPage');
      }

      this.boardId = hasBoard ? String(opts.board) : null;
      this.repoTarget = hasRepo ? { repo: String(opts.repo), path: String(opts.path) } : null;
      this.fileId = hasFile ? opts.file : null;
      // **פתק שנפתח מעל עמוד — ``overlayMode``.** שני משטחים בנויים כך: הארכיון (``archive``)
      // וראש עמוד הקבצים (``filesPage``). אין בהם פתקים פזורים: העמוד מציג כרטיסים, ופתק אחד
      // נפתח מעליהם בכל פעם (``openOverlayNote``). לכן המנהל אינו טוען רשימה, אינו מציג FAB
      // ואינו שומר קאש, הפתק הפתוח תמיד צמוד למסך (``_resolveMode``), והמיקום שלו אינו נשמר
      // (``_queueSave``). ``onOverlayNoteClosed`` ו-``onOverlayNoteGone`` הם הדרך של העמוד לעדכן
      // את הכרטיס — הראשון כשהפתק נסגר, השני כשהוא עזב את העמוד (נמחק, הועבר לארכיון, הוסר
      // מהנעיצה), ורק אחרי שהשרת אישר.
      //
      // ``archiveMode`` נשאר רק למה שבאמת של הארכיון — שם הפתק כבר בארכיון, ולכן אין בו 🗃️ —
      // ו-``filesPageMode`` למה שבאמת של עמוד הקבצים.
      this.archiveMode = hasArchive;
      this.filesPageMode = hasFilesPage;
      this.overlayMode = hasArchive || hasFilesPage;
      this._onOverlayNoteClosed = (typeof opts.onOverlayNoteClosed === 'function') ? opts.onOverlayNoteClosed : null;
      this._onOverlayNoteGone = (typeof opts.onOverlayNoteGone === 'function') ? opts.onOverlayNoteGone : null;
      this._openOverlay = null;

      // **קובץ בתוך מסגרת** — תצוגת ה-HTML. בשרת זה פתק על קובץ לכל דבר; בדפדפן המשטח הוא התוכן של
      // המסגרת, כמו בדפדפן הריפו: יש משטח תחום, אין שורות מקור, והגלילה קורית בפנים.
      this.frameTarget = hasFile && hasFrame;
      // **"יש משטח תחום, ואין שורות מקור".** נכון ללוח, לריפו ולמסגרת, ולכן
      // כל מה שנגזר מזה — מצבי surface/screen, חסימה לגבולות המשטח,
      // והיעדר מצב ``anchored`` — נשען על הדגל הזה ולא על ``boardId``.
      // מסלול הקובץ יוצא ביט-זהה: אצלו הדגל כבוי, כמו שהתנאי הקודם היה.
      this._surfaceTarget = !!(this.boardId || this.repoTarget || this.frameTarget);
      // **"המשטח הוא התוכן של גולל פנימי"** — דפדפן הריפו (``CodeMirror`` או תצוגת ה-Markdown) ותצוגת
      // ה-HTML (המסגרת). כל ההמרות בין מרחב התוכן, שבו המיקום נשמר, למרחב הקונטיינר, שבו הוא מרונדר
      // (``_positionOrigin``, ``_surfaceScrollShift``, ``_surfaceReach``, ``_updatePinnedForScroll``), נשענות על
      // הדגל הזה. הוא נקבע לפי סוג היעד ולא לפי ``opts.scroller``: לוח שקיבל גולל במקרה אינו זז איתו
      // (``tests/sticky-notes-target.test.js``, "פתק לוח אינו מושפע מההיסט").
      this._innerScrollSurface = !!(this.repoTarget || this.frameTarget);
      // **איפה מצב המיקום נשמר.** בלוח ובריפו — בשדה ``mode``. בפתק על קובץ — בסנטינלים של
      // ``anchor_id`` (``PIN_SENTINEL``/``FLOATING_SENTINEL``), כי השרת דוחה ``mode`` בפתק קובץ בכוונה
      // (``_mode_update`` ב-``webapp/sticky_notes_api.py``). המסגרת היא פתק על קובץ, ולכן עוברת בסנטינלים
      // גם כשהיא משטח — ``_toggleAnchor`` ו-``createNote`` שואלים את הדגל הזה, לא את ``_surfaceTarget``.
      this._modeInField = !!(this.boardId || this.repoTarget);
      // פותר הגולל הפנימי — פונקציה או אלמנט. ראו ``_innerScroller``.
      this._scrollerResolver = (typeof opts.scroller === 'function')
        ? opts.scroller
        : (opts.scroller ? () => opts.scroller : null);

      // הפתקים נכנסים לקונטיינר הזה. בקובץ זה ה-body, כפי שהיה; בלוח זה
      // משטח הלוח, כי פתק "מעוגן ללוח" הוא absolute יחסית אליו ולא למסמך.
      this.container = opts.container || document.body;
      // המקור שממנו נגזרות שורות המקור לעיגון. בלוח אין כזה, וכל מסלול
      // ה-anchored מנוטרל — במקום ליפול על null בשקט בשמונה מקומות.
      // בקובץ ברירת המחדל היא ``#md-content``, כפי שהיה לפני
      // הפרמטריזציה. בלוח אין שורות מקור כלל, ולכן ברירת המחדל היא ריקה
      // — גם אם במקרה קיים ``#md-content`` בעמוד.
      //
      // (השורה הזו התרוקנה פעם בהחלפה גורפת של getElementById, ופתקי
      // קובץ איבדו את העיגון כולו, בשקט. יש עליה בדיקה.)
      this._anchorHost = ('anchorHost' in opts)
        ? opts.anchorHost
        : (this._surfaceTarget ? null : document.getElementById('md-content'));
      // ``path`` אינו עובר ``encodeURIComponent``: הראוט הוא ``<path:...>``,
      // כלומר הלוכסנים הם חלק מהמבנה ולא תו לקידוד. כל רכיב מקודד לחוד.
      this._scopeUrl = this.archiveMode
        ? '/api/sticky-notes/archive'
        : this.filesPageMode
        ? '/api/sticky-notes/files-page'
        : this.boardId
        ? `/api/sticky-notes/board/${encodeURIComponent(this.boardId)}`
        : (this.repoTarget
          ? `/api/sticky-notes/repo/${encodeURIComponent(this.repoTarget.repo)}/`
            + this.repoTarget.path.split('/').map(encodeURIComponent).join('/')
          : `/api/sticky-notes/${encodeURIComponent(this.fileId)}`);

      this.notes = new Map();
      // חיווי ההעתקה שמוצג עכשיו, לכל כפתור — ראו ``_flashCopyResult``.
      this._copyFlashes = new WeakMap();
      this._saveDebounced = debounce(this._performSaveBatch.bind(this), AUTO_SAVE_DEBOUNCE_MS);
      this._pending = new Map();
      this._inFlight = new Map();
      // מונה הקריאות מהשרת — כל קריאה של פתק (או של רשימה) מקבלת מספר כשהיא **יוצאת**. ראו ``_nextReadSeq``.
      this._readSeq = 0;
      this._autoFlushTimer = null;
      this._autoFlushBusy = false;
      this._lineIndex = new Map(); // lineNumber -> pageY
      // מפתח נפרד ללוח: בלעדיו לוח וקובץ עם אותה מחרוזת מזהה היו חולקים
      // את אותו קאש ב-localStorage ומרנדרים זה את הפתקים של זה.
      // לפתק שנפתח מעל עמוד אין קאש: המנהל אינו מרנדר רשימה, ופתק אחד נשלף מהשרת בכל פתיחה.
      this._cacheKey = this.overlayMode
        ? null
        : this.boardId
        ? `sticky-notes:board:${this.boardId}`
        : (this.repoTarget
          ? `sticky-notes:repo:${this.repoTarget.repo}:${this.repoTarget.path}`
          : `sticky-notes:${String(this.fileId)}`);
      // גלילה אינסופית: כמה מקום פנוי מתחת לפתק האחרון. הלוח **תמיד**
      // נמדד עד הפתק הרחוק ביותר; הכיבוי רק מפסיק להוסיף מרווח מעבר לו,
      // ולעולם אינו מקצר את הלוח מתחת לתוכן שכבר עליו — כלומר אף פתק לא
      // "מתכווץ פנימה" ואף מיקום לא הולך לאיבוד.
      this.infiniteScroll = ('infiniteScroll' in opts) ? !!opts.infiniteScroll : false;
      // **מארקדאון מרונדר כברירת מחדל בכל שלושת היעדים** — לוח, קובץ
      // ב-CodeKeeper, וקובץ בדפדפן הריפו. מתג הכיבוי קיים בלוח בלבד
      // (מודאל ההגדרות), ובשני האחרים אין מתג.
      //
      // ברירת המחדל כאן הייתה פעם ``!!this.boardId`` — כלומר כבוי בפתקי
      // קובץ — מתוך חשש שרינדור אוטומטי הוא שינוי שקט שאין למשתמש דרך
      // לבטל. בפועל הדגל הזה אינו מספיק כדי לרנדר: ``_syncTaskView``
      // דורש גם ``_hasRenderableMarkdown``, ולכן פתק של טקסט רגיל נשאר
      // תיבת עריכה ואינו משתנה כלל. מה שהשתנה הוא רק פתקים שכבר מכילים
      // מבנה מארקדאון — ושם הרינדור הוא מה שהמשתמש התכוון אליו כשכתב
      // ``**`` או ``#``.
      //
      // צ'קבוקסים אינם תלויים בדגל הזה — הם מרונדרים תמיד, כי הם כתיבה
      // למסד ולא רק תצוגה.
      this.markdown = ('markdown' in opts) ? !!opts.markdown : true;
      this._renderedFromCache = false;
      this._pendingSeq = new Map(); // noteId -> monotonic version of pending edits
      // מנהל שנוצר ומפורק שוב ושוב (החלפת קובץ בדפדפן הריפו) חייב להסיר
      // את המאזינים שלו בפירוק, אחרת כל ניווט מוסיף עוד עותק. הרשימה
      // אוגרת כל מאזין שנרשם, ו-``destroy`` מסיר את כולם.
      this._destroyed = false;
      this._boundHandlers = [];
      // **ההודעה "אין חיבור לשרת"** (``offline-notice.js``, ``_offlineSaveFailed``). בלוח, על מסמך ומעל עמוד הקבצים — לא
      // בארכיון, לא בדפדפן הריפו ולא בתצוגת ה-HTML (הכרעת המשתמש). ``_offlineIds`` — הפתקים שמחכים: תוכן או שם שלהם לא נשמרו
      // בגלל ניתוק. ``_offlineEpisode`` — מה עלה בגורל כל פתק שחיכה מאז שההודעה עלתה (``_settleOfflineNotice``). ההודעה אחת
      // לכל העמוד, ויורדת כשהאחרון מביניהם נשמר, נדחה בידי השרת, או ירד מהמסך. נבנית רק כשצריך אותה.
      this._offlineNoticeOn = !!(this.boardId || this.filesPageMode || (this.fileId != null && !this.frameTarget));
      this._offlineIds = new Set();
      this._offlineEpisode = new Map();
      this._offlineNotice = null;
      this._init();
    }

    /** מוסיף מאזין **וזוכר אותו**, כדי ש-``destroy`` יוכל להסירו. */
    _on(target, type, fn, opts){
      if (!target || !target.addEventListener) return;
      try { target.addEventListener(type, fn, opts); }
      catch(_) { try { target.addEventListener(type, fn); } catch(_) { return; } }
      this._boundHandlers.push({ target, type, fn, opts });
    }

    // האם מסלול העיגון לשורת מקור רלוונטי בכלל. בלוח — לא.
    get _hasAnchorHost(){ return !!this._anchorHost; }

    /**
     * הפינה השמאלית-עליונה של מה שהמשתמש רואה כרגע מהמשטח, בקואורדינטות
     * החלון. זו התשובה לשאלה "איפה המשתמש נמצא" ש-``createNote`` שואל.
     *
     * **החיתוך של עד שלוש מסגרות:** החלון, הקונטיינר (כשהוא אינו ה-body,
     * בדיוק כמו ב-``_positionOrigin``), והגולל הפנימי של דפדפן הריפו. כל
     * מסגרת נמדדת מקופסת ה-client שלה — מתחת לגבול, שם מתחיל מה שנראה.
     *
     * **למה לא "כמה מהקונטיינר נגלל מעל החלון".** זו הייתה השאלה כאן עד
     * היום (``_containerScrolledPast``), והיא נכונה רק כשהקונטיינר נגלל
     * יחד עם העמוד — הלוח והקובץ. בדפדפן הריפו הקונטיינר אינו זז כלל,
     * והגלילה קורית בתוך ``CodeMirror``; התשובה הייתה 0 בכל עומק גלילה,
     * ופתק חדש נשמר ב-``inset`` מראש הקובץ. נמדד בדף האמיתי, במגע
     * (``tests/test_repo_notes_browser.py``, אוקטובר 2026): בתחתית קובץ
     * ארוך הפתק החדש נרשם הרחק מעל הגולל ונשאר מוסתר — כלומר הנגיעה
     * בכפתור לא הראתה כלום. מה שהשאלה החדשה משנה בלוח ובקובץ — ``createNote``
     * מפרט.
     */
    _visibleTopLeft(){
      let x = 0, y = 0;
      const clipTo = (box) => {
        const r = box.getBoundingClientRect();
        x = Math.max(x, r.left + (box.clientLeft || 0));
        y = Math.max(y, r.top + (box.clientTop || 0));
      };
      const c = this.container;
      if (c && c !== document.body && c !== document.documentElement) clipTo(c);
      // אותו תנאי כמו ההיסט ב-``_positionOrigin``: הגולל הפנימי הוא
      // המשטח רק בדפדפן הריפו ובתצוגת ה-HTML.
      const sc = this._innerScrollSurface ? this._innerScroller() : null;
      if (sc) clipTo(sc);
      return { x, y };
    }

    /**
     * המיקום שפתק חדש נשמר בו — **במרחב האחסון, דרך אותה נקודת המרה
     * שכל מסלולי השמירה עוברים בה.**
     *
     * ``_notePayloadFromEl`` הופך מלבן שעל המסך למיקום שמור: המלבן פחות
     * ``_positionOrigin``. כאן ההפך: נקודה שעל המסך (``inset`` מהפינה של
     * מה שרואים, ``_visibleTopLeft``) ועוד אותו ``_positionOrigin``. כך
     * המיקום של פתק חדש עובר באותה המרה כמו גרירה ונעיצה, ולא בנוסחה
     * משלו — הנוסחה הנפרדת היא בדיוק מה שהפריד ביניהם בדפדפן הריפו.
     *
     * **וההצמדה רצה כבר כאן, ולא רק ברינדור.** ``_applyPositionMode``
     * מריץ את ``_clampToSurface`` על כל פתק משטח; הרצה של אותה פונקציה,
     * עם אותו טווח, לפני השליחה, היא מה שמבטיח שהערך שנשלח לשרת הוא
     * הערך שיוצג. קריאה חוזרת מהמלבן אחרי הרינדור אינה תחליף: הפתק נכנס
     * באנימציית ``noteAppear`` (``sticky-notes.css``), שמשנה את קנה המידה
     * שלו, והמלבן שלו זז בזמן הזה.
     */
    _newNotePosition(note, inset){
      const mode = this._resolveMode(note);
      const seen = this._visibleTopLeft();
      const origin = this._positionOrigin(null, mode);
      const x = Math.round(seen.x + inset - origin.x);
      const y = Math.round(seen.y + inset - origin.y);
      if (mode !== 'surface' || !this._surfaceTarget) return { x, y };
      return this._clampToSurface(null, x, y, note, this._surfaceReach());
    }

    async _init(){
      try {
        this._rebuildLineIndex();
        // **בפתק שנפתח מעל עמוד אין רשימה לטעון ואין FAB.** הכרטיסים הם של העמוד, ופתק נכנס
        // למנהל רק כשפותחים אותו (``openOverlayNote``); פתק חדש לא נוצר שם — הוא מגיע אליו.
        // **העמוד מוצג — ואם הדפדפן החזיר ערכים לשדות, זה כבר קרה** (``_healFields``). שדה של פתק חוזר כאן למה שהעמוד
        // הציב בו, כך שהמשתמש אינו רואה בפתק טקסט של פתק אחר עד שמשהו יקרא את השדה. **נרשם כאן, לפני הציור מהקאש
        // ולפני ההמתנה לרשימה:** ``pageshow`` יכול להגיע לפני שהרשימה חוזרת מהשרת, ומאזין שנרשם אחריה היה מפספס אותו.
        this._on(window, 'pageshow', () => this._healAllFields());
        if (!this.overlayMode) {
          this._loadCacheAndRender();
          await this.loadNotes();
        }
        // **בוטל תוך כדי טעינה.** ``loadNotes`` הוא async; אם המשתמש החליף
        // קובץ בזמן שהבקשה באוויר, ``destroy`` כבר רץ — ובלי הבדיקה הזו
        // המנהל המת היה מוסיף FAB ומאזינים לקונטיינר של הקובץ החדש.
        if (this._destroyed) return;
        if (!this.overlayMode) this._createFab();
        // **עדכון בזמן אמת — אחרי הטעינה הראשונה**, כי מה שבמסך הוא הבסיס של ההשוואה. דגימה שהייתה
        // רצה לפני שהרשימה הגיעה הייתה רואה כל פתק כ"חדש" (``BY-STACK/cron-jobs.md``, דפוס 10).
        this._startLivePoll();
        // **נגיעה ברקע של פתק פתוח** — בשלב הלכידה על המכל, כלומר לפני המאזין של העמוד על הרקע עצמו.
        if (this.overlayMode) {
          this._on(this.container, 'pointerdown', (ev) => this._onOverlayBackdropPress(ev), true);
          this._on(this.container, 'click', (ev) => this._onOverlayBackdropClick(ev), true);
        }
        const onResize = () => {
          this._rebuildLineIndex();
          this._reflowWithinViewport();
          // ``_reflowWithinViewport`` מדלג על פתקי משטח, ולכן בלי השורה
          // הזו סיבוב מכשיר משאיר אותם ברוחב שכבר אינו נכנס. אין צורך
          // באותה שורה במאזין של ``visualViewport``: שם משתנה החלון
          // הנראה (מקלדת, פינץ'-זום) ולא רוחב המשטח, שממנו נגזר הצמצום.
          this._reapplyPinnedLayout();
          this._updateAnchoredPositions();
          // רוחב חדש ← גובה חדש ← אורך המשטח כבר אינו מתאר את מה שעליו.
          this._updateSurfaceExtent();
        };
        const onScroll = () => { this._reflowWithinViewport(); this._updateAnchoredPositions(); };
        this._on(window, 'resize', onResize);
        this._on(window, 'scroll', onScroll, { passive: true });
        // במובייל: שינוי visual viewport (מקלדת, פינץ'-זום) עלול להזיז את
        // הפתקים – נתאים אותם לבטיחות.
        //
        // **גם הנעוצים, ולא רק הצפים.** ``_reflowWithinViewport`` מדלג על
        // ``is-pinned``, ובעבר זה הספיק: פתק משטח גוזר את רוחבו
        // מ-``parent.clientWidth``, שפינץ'-זום אינו משנה. הפתק **המעוגן**
        // גוזר אותו מ-``_viewportBox()``, שקורא את ``visualViewport``
        // עצמו — ולכן בלי הקריאה הזו הוא נשאר ברוחב שנגזר מהזום הקודם.
        // במשטח זו עבודה מיותרת אך לא מזיקה, וזה המחיר הנכון לעומת
        // חיווט נפרד לכל מצב.
        if (window.visualViewport) {
          const reflow = () => { this._reflowWithinViewport(); this._reapplyPinnedLayout(); };
          this._on(window.visualViewport, 'resize', reflow, { passive: true });
          this._on(window.visualViewport, 'scroll', reflow, { passive: true });
        }
        // **גלילה פנימית — בשלב הלכידה.** אירוע ``scroll`` אינו מבעבע,
        // אבל מאזין בלכידה על אב כן מקבל אותו. כך תופסים גם את
        // ``CodeMirror`` וגם את תצוגת ה-Markdown בלי לאתר מי מהם פעיל,
        // ובלי להיקשר לאלמנט שנבנה מחדש בכל קובץ.
        // (בתצוגת ה-HTML הגלילה קורית בתוך המסגרת, ואירועים שלה אינם מגיעים לכאן — ``html-preview-notes.js``
        // קורא ל-``refreshPinned`` על כל דיווח של המסגרת. המאזין כאן תופס שם רק גלילה בתוך פתק.)
        if (this._innerScrollSurface && this.container) {
          this._on(this.container, 'scroll', () => this._updatePinnedForScroll(),
                   { capture: true, passive: true });
        }
        // **שרשורי תגובות.** לחיצה מחוץ לרשימת "+N" סוגרת אותה (בשלב הלכידה, לפני
        // שמאזין אחר יבלע את האירוע). וחלונית פתוחה נמדדת מול המסך (``_layoutThreadUi``),
        // ולכן ממוקמת שוב בכל גלילה — של כל גולל, ולכן ``document`` בשלב הלכידה, כמו
        // ``scroll`` של דפדפן הריפו שמעל — ובשינוי גודל החלון. פריים אחד לכל היותר.
        this._on(document, 'pointerdown', (ev) => this._onDocumentPointerDownForThreads(ev), { capture: true });
        // **ותפריט ⋮ — אותם שני מנגנונים.** לחיצה מחוץ לו סוגרת אותו, וגלילה או שינוי גודל
        // ממקמים אותו מחדש מול המסך (``_layoutNoteMenu``), באותו פריים של השרשורים.
        this._on(document, 'pointerdown', (ev) => this._onDocumentPointerDownForNoteMenu(ev), { capture: true });
        // **והחלונית "כלי MD" — אותם שני מנגנונים בדיוק** (``_layoutMdTools``).
        this._on(document, 'pointerdown', (ev) => this._onDocumentPointerDownForMdTools(ev), { capture: true });
        const relayoutPopups = () => {
          // סביבה בלי ``requestAnimationFrame`` (בדיקות ב-node) — ממקמים מיד, כמו
          // ``_updateSurfaceExtent``.
          if (typeof requestAnimationFrame !== 'function') {
            this._relayoutOpenThreadUi();
            this._relayoutOpenNoteMenus();
            this._relayoutOpenMdTools();
            return;
          }
          if (this._threadLayoutFrame) return;
          this._threadLayoutFrame = requestAnimationFrame(() => {
            this._threadLayoutFrame = 0;
            this._relayoutOpenThreadUi();
            this._relayoutOpenNoteMenus();
            this._relayoutOpenMdTools();
          });
        };
        this._on(document, 'scroll', relayoutPopups, { capture: true, passive: true });
        this._on(window, 'resize', relayoutPopups);
        this._setupLifecycleGuards();
        this._setupDomObservers();
        // אם התבצע ניווט עמוק לפתק מסוים – גלול אליו כעת. בארכיון הקישור נצרך בעמוד, שפותח
        // את הפתק מעל הרשת (``consumeArchiveDeepLink``); בעמוד הקבצים אין קישור עמוק לפתק.
        if (!this.overlayMode) this._maybeScrollToNoteFromUrl();
      } catch(e){ console.error('StickyNotes init failed', e); }
    }

    async loadNotes(){
      try {
        // מספר הקריאה — כמו כל קריאה של פתק (``_nextReadSeq``): פתק שנגעו בו ושכבר נשען על קריאה מאוחרת יותר
        // (רענון בכניסה לעריכה שחזר לפני הרשימה) אינו מקבל ממנה גרסה ישנה.
        const seq = this._nextReadSeq();
        const url = `${this._scopeUrl}?_=${Date.now()}`;
        const resp = await fetch(url, { cache: 'no-store', headers: { 'Cache-Control': 'no-cache' } });
        const data = await resp.json();
        // **בוטל בזמן שהבקשה הייתה באוויר.** הבדיקה חייבת לשבת כאן ולא רק
        // אחרי ``loadNotes``: הקונטיינר משותף למנהל הבא (אותו
        // ``code-viewer-container`` בדפדפן הריפו), ולכן ``_clearAllNotes``
        // של מנהל מת היה מוחק את הפתקים שהמנהל החדש כבר הרכיב, ואז מרנדר
        // במקומם את התשובה של הקובץ הקודם. גם ``_saveCache`` לא יירוץ —
        // כתיבת תשובה ישנה לקאש היא אותה טעות, רק שהיא שורדת ריענון.
        if (this._destroyed) return;
        if (!data || data.ok === false) return;
        // החלף תוכן מהרשימה העדכנית מהשרת — **חוץ מפתק שהמשתמש כבר נגע בו.** הפתקים מוצגים קודם
        // מהקאש (``_loadCacheAndRender``, עד יממה אחורה), ומי שנכנס לעריכה לפני שהרשימה הגיעה היה מאבד
        // את הפוקוס, והעריכה שלו הייתה נשמרת מעל גרסה שלא ראה. פתק כזה עובר את הפיוס
        // (``_reconcileServerNote``) כמו בדגימה; כל השאר נבנה מחדש מהשרת, כמו קודם.
        const fresh = Array.isArray(data.notes) ? data.notes : [];
        const freshIds = new Set(fresh.filter((n) => n && n.id != null).map((n) => String(n.id)));
        for (const [id, entry] of Array.from(this.notes.entries())) {
          if (freshIds.has(String(id)) || this._isTouched(entry)) continue;
          this._removeNoteLocally(entry.el);
        }
        fresh.forEach((n) => {
          const entry = n && n.id != null ? this.notes.get(String(n.id)) : null;
          // **וגם פתק שחלון התזכורת שלו פתוח** (``this._openReminder``) עובר את הפיוס ולא נבנה מחדש: החלון קשור לאלמנט
          // של הפתק, ובנייה מחדש הייתה נותנת לו אלמנט ורשומה חדשים — הקריאה שהחלון שלח נזרקת (``_refreshReminder`` בודק
          // שהרשומה היא אותה רשומה), ועדכון דרך האלמנט החדש אינו מגיע אליו. רק כאן, ולא ב-``_isTouched``: פתק שחסר ברשימה
          // יורד כרגיל — בחלון אין עבודה של המשתמש שהסרה הייתה מאבדת.
          const reminderWindowOn = !!entry && !!this._openReminder && this._openReminder.el === entry.el;
          // **ומאותה סיבה פתק שחלון המחיקה שלו פתוח, או שהמחיקה שלו בדרך** (``openDeleteConfirm``, ``entry.deleting``): בנייה
          // מחדש הייתה סוגרת את החלון מתחת לאצבע, ובאמצע מחיקה — מחליפה את הרשומה. הנעילה הייתה נשארת על הרשומה הישנה, ו-×
          // של הפתק החדש היה שולח מחיקה שנייה; והתשובה, שמגיעה לרשומה שכבר אינה (``_sendNoteDelete``), לא הייתה מורידה אותו.
          const deleteWindowOn = !!entry
            && (!!entry.deleting || (!!openDeleteConfirm && openDeleteConfirm.el === entry.el));
          if (entry && (this._isTouched(entry) || reminderWindowOn || deleteWindowOn)) {
            this._reconcileServerNote(n, 'poll', seq);
            return;
          }
          if (entry) this._removeNoteLocally(entry.el);
          this._renderNote(n);
        });
        // השרת לא הצליח לקרוא את תקצירי השרשורים: הפתקים כאן, אבל "אין בועות" אינו
        // "אין שרשורים". 💬 אומר את זה, ולחיצה עליו מנסה שוב.
        if (data.threads_unavailable === true) this._markThreadsUnavailable();
        this._saveCache(fresh);
      } catch(e){ console.error('loadNotes error', e); }
    }

    /**
     * האם המשתמש באמצע עבודה על הפתק — עריכה (של התוכן או של השם), שינוי שלא נשמר, או שמירה בדרך.
     * פתק כזה אינו נבנה מחדש מהשרת ואינו יורד מהמסך; הוא עובר את הפיוס.
     */
    _isTouched(entry){
      if (!entry || !entry.el) return false;
      const id = String(entry.el.dataset.noteId);
      if (this._isNoteEditing(entry) || this._hasUnsentEdits(id) || this._isSaveHeld(id)) return true;
      const dirty = this._dirtyFields(entry);
      return dirty.content || dirty.title;
    }

    _createFab(){
      // ``aria-label`` ולא רק ``title``: עד שהאייקון הוחלף, השם הנגיש של
      // הכפתור נגזר מהתו ``+`` שהיה תוכן הטקסט שלו. עכשיו התוכן הוא SVG
      // מוסתר מקוראי מסך, ובלי התווית הכפתור היה נשאר תלוי ב-``title`` בלבד.
      const btn = createEl('button', 'sticky-note-fab', {
        title: 'הוסף פתק',
        'aria-label': 'הוסף פתק',
      });
      btn.appendChild(buildFabIcon());
      // הפתק החדש יוצא מהפתק הקדמי שבאייקון (``FAB_ORIGIN_SELECTOR``), ולא מכל שטח הכפתור.
      btn.addEventListener('click', () => this.createNoteFromButton(btn, btn.querySelector(FAB_ORIGIN_SELECTOR)));
      this.container.appendChild(btn);
    }

    /**
     * **פתק חדש מכפתור — ➕ (``_createFab``), ו"הוסיפו פתק ראשון" בלוח ריק** (``note_board.html``). הכפתור מגיב ללחיצה מיד
     * (``_pressButton``), הבקשה יוצאת עם תקרת זמן (``saveRequestSignal``), והפתק יוצא מ-``origin`` — או מהכפתור עצמו —
     * רק אחרי שהשרת אישר שנוצר (``createNote`` עם ``growFrom``, ומשם ``_growNoteFrom``). כשהוא לא נוצר מופיעה הודעה
     * (``_createFailureMessage`` ← ``_notify``); עד דצמבר 2026 כשל של ➕ נרשם רק בקונסול.
     *
     * **רק שני הכפתורים האלה.** פתק שסוכן יצר, פתק שהגיע ממכשיר אחר ופתק מ"שמור כפתק" לא יצאו מכפתור, ולכן נכנסים כמו
     * קודם (``noteAppear``) — הכרעת המשתמש. מחזיר את התשובה של ``createNote``.
     *
     * **הלחיצה רצה גם ב"הוסיפו פתק ראשון", ולא רק ב-➕** — החלטה של קלאוד שמחכה להכרעת המשתמש: הפתק אומר "הכפתור מגיב
     * ללחיצה מיד" בלי לומר איזה, וכאן שני הכפתורים מגיבים אותו דבר. הכפתור הזה יורד ברגע שהפתק נכנס, ולכן רואים אותה רק לרגע.
     */
    async createNoteFromButton(button, origin){
      // **התנועה היא קישוט, והיצירה היא המצב:** חריגה בלחיצה נרשמת, והבקשה יוצאת בכל זאת — כמו ההתפוררות והצבע במכחול.
      try { this._pressButton(button); } catch(err) { console.error('sticky note: the button press motion failed', err); }
      const signal = saveRequestSignal();
      const out = await this.createNote(undefined, { signal, growFrom: origin || button });
      if (out && out.ok === true) return out;
      this._notify(this._createFailureMessage(out, signal), 'error');
      return out;
    }

    /**
     * ההודעה כשפתק מכפתור לא נוצר — לפי התשובה של ``createNote`` (``NOTE_CREATE_MESSAGES``). ``signal`` הוא התקרה של
     * הבקשה: כשהוא בוטל, הבקשה לא הגיעה לתשובה בזמן — ולא "אין חיבור".
     */
    _createFailureMessage(out, signal){
      if (!out || !out.res) {
        if (signal && signal.aborted) return NOTE_CREATE_MESSAGES.unconfirmed;
        return (out && out.error && out.error.name === 'TypeError') ? NOTE_CREATE_MESSAGES.network : NOTE_CREATE_MESSAGES.failed;
      }
      if (out.res.status === 401) return SESSION_ENDED_MESSAGE;
      // השרת ענה ``ok`` בלי מזהה: אולי שמר, ולא ידוע איזה פתק — כמו תקרת זמן, ולא "לא נוצר" (``createNote``).
      if (out.data && out.data.ok === true) return NOTE_CREATE_MESSAGES.unconfirmed;
      const code = (out.data && typeof out.data.error === 'string') ? out.data.error : '';
      if (code === 'note_quota_exceeded' || code === 'note_quota_unknown') return NOTE_CREATE_MESSAGES[code];
      // **429 נופל לכאן** — החלטה של קלאוד שמחכה להכרעת המשתמש: הטבלה בפתק לא מזכירה אותו, ושאר הפעולות על פתק אומרות
      // "יותר מדי פעולות ברצף" (``_threadErrorMessage``).
      return NOTE_CREATE_MESSAGES.failed;
    }

    /**
     * **הכפתור מגיב ללחיצה מיד**, עוד לפני שהשרת ענה: מתכווץ וחוזר (``MOTION.noteBirthPress``). ``scale`` ולא ``transform``,
     * כדי שהתנועה תתווסף להגדלה של ``:hover`` (``transform`` ב-``.sticky-note-fab:hover``) ולא תדרוס אותה: ``scale`` הוא
     * מאפיין נפרד מ-``transform`` (MDN, ``scale``: "independently of the transform property"), ונמדד בכרומיום 158 ב-20.12.2026
     * — כפתור ברוחב 100 עם ``scale(1.05)`` ב-``transform`` נמדד 94.5 באמצע הלחיצה, כלומר 1.05 × 0.9. בלי ``AnimUtils`` או
     * כשביקשו פחות תנועה — לא זז (``play`` בודק ``canAnimate``).
     */
    _pressButton(button){
      const AU = window.AnimUtils;
      const t = AU && AU.MOTION ? AU.MOTION.noteBirthPress : null;
      if (!button || !t || typeof AU.play !== 'function') return;
      AU.play([button], [{ scale: '1' }, { scale: String(t.scale) }, { scale: '1' }], t);
    }

    _setupLifecycleGuards(){
      if (this._didSetupLifecycleGuards) return;
      this._didSetupLifecycleGuards = true;
      const flush = () => {
        // הטיוטות שמחכות להחלטה — לפני הכול. הן נכתבות כבר בכל הקלדה (``_queueSave``), וכאן הן מיושרות שוב עם
        // המסך למקרה שעריכה הגיעה ממסלול אחר. בטאבלט סגירת לשונית אינה מציגה את שאלת ``beforeunload``, ולכן
        // זו ההגנה היחידה שם.
        for (const entry of this.notes.values()) {
          if (entry && entry.remote) this._syncHeldDraft(entry);
        }
        try {
          this._flushPendingKeepalive();
        } catch(err) {
          console.warn('sticky note: lifecycle keepalive flush failed', err);
        }
        try {
          this._flushDebounceTimer();
        } catch(err) {
          console.warn('sticky note: lifecycle debounce flush failed', err);
        }
        // **אחרי השליחה**, כי רק אז ידוע מה יצא עם ``keepalive`` — ראו ``_persistDraftsThatWontSurviveClose``.
        try {
          this._persistDraftsThatWontSurviveClose();
        } catch(err) {
          console.warn('sticky note: keeping the drafts that would not survive the close failed', err);
        }
      };
      // דרך ``_on`` כדי ש-``destroy`` יסיר גם אותם — מנהל שמתפרק בכל
      // החלפת קובץ אחרת מצבר מאזיני beforeunload/pagehide על ``window``.
      const onPagehide = (ev) => {
        try { if (ev && typeof ev.persisted === 'boolean' && ev.persisted) return; } catch(_) {}
        flush();
      };
      const onVisibility = () => {
        try { if (document.visibilityState === 'hidden') flush(); } catch(_) { flush(); }
      };
      // **סגירה כשיש שינוי מוחזק מול עדכון שמחכה להחלטה** — הדפדפן מבקש אישור. השינוי לא נשלח בסגירה
      // (``_flushPendingKeepalive`` מדלג עליו), ובלי האזהרה הוא היה נעלם בשקט. ``preventDefault`` הוא
      // הדרך שהמפרט מגדיר, ו-``returnValue`` — לדפדפנים שמכירים רק אותו (MDN, ``beforeunload``). הדפדפן
      // מציג את השאלה רק אחרי אינטראקציה של המשתמש עם העמוד (sticky activation, שם) — ושינוי מוחזק
      // תמיד נולד מהקלדה, ולכן התנאי מתקיים.
      const onBeforeUnload = (ev) => {
        flush();
        if (this._hasHeldLocalEdits()) {
          ev.preventDefault();
          ev.returnValue = '';
        }
      };
      this._on(window, 'beforeunload', onBeforeUnload, { capture: true });
      this._on(window, 'pagehide', onPagehide, { capture: true });
      this._on(document, 'visibilitychange', onVisibility);
    }

    _nearestAnchor(){
      try {
        const container = (this._anchorHost || document.body);
        const headers = Array.from(container.querySelectorAll('h1, h2, h3, h4, h5, h6'));
        if (!headers.length) return null;
        const scroll = getScrollOffsets();
        const targetY = scroll.y + Math.min(160, Math.round((window.innerHeight || 600) * 0.25));
        let best = null; let bestDy = Infinity;
        for (const h of headers) {
          const y = Math.round(h.getBoundingClientRect().top + scroll.y);
          const dy = Math.abs(y - targetY);
          if (dy < bestDy) { bestDy = dy; best = h; }
        }
        if (!best) return null;
        const id = best.id || '';
        const text = (best.textContent || '').trim().slice(0, 120);
        return id ? { id, text, y: Math.round(best.getBoundingClientRect().top + scroll.y) } : null;
      } catch(_) { return null; }
    }

    /**
     * **פתק חדש על המשטח.** כאן עובר גם ➕ (``_createFab``) וגם "שמור כפתק" של "סכם את המסמך" (``md-summary.js``),
     * כדי שפתק שנוצר מקוד יקבל בדיוק מה שפתק ידני מקבל: אותו נתיב (``_scopeUrl``), אותו גודל, צבע ומצב מיקום,
     * אותו מקום מול העיניים (``_newNotePosition``), ואותה כניסה למשטח (``_addNewNote``).
     *
     * - ``fields`` — רשות: ``title`` ו-``content`` של הפתק. בלעדיהם הפתק ריק ובלי שם, כמו ב-➕.
     * - ``opts.focus`` — ``false``: הפתק לא מקבל פוקוס. ברירת המחדל — מקבל, כמו ב-➕.
     * - ``opts.signal`` — ``AbortSignal`` של הקורא, לתקרת זמן משלו. ➕ שולח עם ``saveRequestSignal`` (``createNoteFromButton``).
     * - ``opts.growFrom`` — אלמנט שהפתק יוצא ממנו (``_growNoteFrom``): ➕ ו"הוסיפו פתק ראשון" בלבד. המלבן שלו נמדד אחרי
     *   שהשרת ענה ורגע לפני שהפתק נכנס לעמוד — בזמן ההמתנה אפשר לגלול, ו"הוסיפו פתק ראשון" נעלם ברגע שיש פתק בלוח.
     *
     * **מחזיר תשובה, ואינו זורק** (➕ אינו מחכה לה):
     *
     * - ``{ok: true, id}`` — השרת ענה שהפתק נוצר, ונתן לו מזהה. לא פחות מזה (K11).
     * - ``{ok: false, res, data}`` — השרת ענה בלי לאשר יצירה. ``data`` הוא גוף ה-JSON, או ``null`` כשהגוף אינו JSON.
     * - ``{ok: false, error}`` — לא הגיעה תשובה שלמה (ביטול, רשת), או חריגה בדרך. נרשם בקונסול.
     *
     * **פתק נכנס למשטח רק עם מזהה מהשרת**, אותו תנאי של ``ok: true``. עד דצמבר 2026 נכנס פתק גם מתשובה ``ok: true`` בלי
     * מזהה, בזמן שהתשובה לקורא אמרה שלא נוצר: ➕ הציג "הפתק לא נוצר" ליד פתק שעל המסך, וכל שמירה של פתק כזה נשלחה ל-
     * ``/note/undefined`` (``_noteUrl``). אם השרת בכל זאת שמר, הפתק מגיע עם המזהה שלו בדגימה (``_applyFetchedNote``).
     */
    async createNote(fields, opts){
      const focus = !(opts && opts.focus === false);
      let payload;
      let resp;
      try {
        // הגודל, והמרחק מהפינה של מה שרואים — ``newNoteGeometry``, אותו מקור של ההעברה ללוח.
        const { inset, size } = newNoteGeometry();

        payload = this._modeInField ? {
          content: '',
          size,
          color: DEFAULT_NOTE_COLOR_ID,
          // ברירת המחדל בלוח: מוצמד למשטח. הלוח *הוא* המשטח.
          mode: 'surface'
        } : this._surfaceTarget ? {
          content: '',
          size,
          color: DEFAULT_NOTE_COLOR_ID,
          // **תצוגת ה-HTML: מוצמד לתצוגת הקובץ, כמו בדפדפן הריפו.** פתק על קובץ שומר את המצב בסנטינל,
          // ולא ב-``mode`` (ראו ``_modeInField``).
          line_start: null,
          anchor_id: PIN_SENTINEL,
          anchor_text: undefined
        } : {
          content: '',
          size,
          color: DEFAULT_NOTE_COLOR_ID,
          // **פתק חדש צף עם המשתמש.** זו זרימת העבודה: כותבים פתק תוך עיון
          // בקובץ, גוללים למטה, וממשיכים לכתוב — ורק בסוף נועצים אותו במקום
          // שמתאים.
          //
          // עד כאן ``line_start`` נקבע אוטומטית לשורת המקור הקרובה, וזה
          // הספיק כדי ש-``_resolveMode`` יחזיר ``anchored`` — כלומר
          // ``position: absolute``, שנשאר במקומו במסמך ולא ממשיך עם המסך.
          // נמדד: פתק חדש זז ‎-900px‎ בגלילה של 900, ורק ``pin`` ואז ``unpin``
          // הפכו אותו לצף. ההערה שהייתה כאן כבר הצהירה "ללא עיגון כברירת
          // מחדל" — בוטל רק העיגון לכותרות, ועיגון השורה נשאר.
          line_start: null,
          // הסנטינל המפורש הכרחי: בלעדיו המיגרציה הרכה ב-``_renderNote``
          // הייתה מעגנת את הפתק מחדש בטעינה הבאה ומחזירה את הבאג.
          anchor_id: FLOATING_SENTINEL,
          anchor_text: undefined
        };
        // **הפתק נולד מול העיניים**, ומה שנשמר הוא מה שמוצג — ראו
        // ``_newNotePosition``. המיקום נקבע אחרי שאר השדות, כי מצב המיקום
        // (``mode`` או הסנטינל) הוא שקובע באיזה מרחב הוא נמדד.
        //
        // **מה זה משנה לכל יעד, מול הנוסחה הקודמת** (``_containerScrolledPast() + inset``):
        //
        // - **קובץ**: הקונטיינר הוא ה-body, ולכן ``_visibleTopLeft`` הוא
        //   פינת החלון, והמרחב של פתק צף הוא המסמך. יוצא ``inset`` ועוד
        //   הגלילה בכל ציר. הנוסחה הקודמת לא ספרה את הגלילה האופקית ולא
        //   עיגלה, ולכן הערך זהה לקודם עד עיגול, בעמוד שאין בו גלילה
        //   אופקית — ובעמוד המסמך אין (ראו ההערה על ``scroll.x`` בענף
        //   ה-``anchored`` של ``_applyPositionMode``).
        // - **לוח**: המשטח נגלל עם העמוד. יוצא ``inset`` מתחת לקצה העליון
        //   הנראה של המשטח, כמו קודם — אבל נמדד עכשיו **מתוך** הגבול של
        //   ``.board-surface`` ולא מהקצה החיצוני שלו, ולכן כשהמשטח כבר
        //   נגלל מעל החלון הפתק יושב גבוה יותר ברוחב הגבול של
        //   ``.board-surface``. והערך מעוגל, כמו בכל מסלולי השמירה האחרים.
        // - **ריפו**: זה התיקון. הקונטיינר אינו נגלל, והגלילה קורית בתוך
        //   הגולל הפנימי — בשני הצירים, כי שורות ארוכות נגללות לרוחב.
        // השם והתוכן של הקורא — לפני המיקום, ובלי לגעת בשדות שקובעים אותו (מצב המיקום והגודל).
        if (fields && typeof fields.title === 'string') payload.title = fields.title;
        if (fields && typeof fields.content === 'string') payload.content = fields.content;
        payload.position = this._newNotePosition(payload, inset);
        const init = {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(withContentB64(payload))
        };
        if (opts && opts.signal) init.signal = opts.signal;
        resp = await fetch(this._scopeUrl, init);
      } catch(e){
        console.error('createNote error', e);
        return { ok: false, error: e };
      }
      let data = null;
      try {
        data = await resp.json();
      } catch(e){
        // גוף שאינו JSON (``SyntaxError``) — דף שגיאה של שרת, הפניה לכניסה — הוא תשובה בלי יצירה: ``data`` נשאר
        // ``null``, והאזהרה שמתחת רושמת אותה. ביטול (``AbortError``) או כשל בקריאת הגוף ובפענוח שלו (``TypeError``) — שתי
        // החריגות האחרות של ``Response.json()`` לפי MDN — אינם תשובה.
        if (!(e && e.name === 'SyntaxError')) {
          console.error('createNote error', e);
          return { ok: false, error: e };
        }
      }
      const created = !!(resp.ok && data && data.ok === true && typeof data.id === 'string' && data.id);
      if (!created) {
        console.warn('createNote: the server did not confirm a new note', resp.status, data && data.error);
        return { ok: false, res: resp, data };
      }
      // **פתק שכבר על המשטח לא נכנס שוב.** הדגימה (``_applyFetchedNote``) יכולה להביא את הפתק החדש בזמן שהתשובה
      // הזו עוד בדרך, ושני רינדורים היו משאירים שני אלמנטים עם אותו מזהה.
      if (!this.notes.has(data.id)) {
        try {
          const target = this.boardId
            ? { board_id: this.boardId }
            : (this.repoTarget
              ? { repo_name: this.repoTarget.repo, repo_path: this.repoTarget.path }
              : { file_id: this.fileId });
          // האסימון מתשובת היצירה (``_stored_now`` בשרת) — הבסיס של הפתק החדש. בלעדיו הדגימה הראשונה
          // הייתה רואה אסימון שאינו שלנו, ומציגה "יש עדכון חדש" על פתק שהמשתמש רק התחיל לכתוב.
          const note = Object.assign({ id: data.id }, target, payload, {
            is_minimized: false, created_at: null,
            updated_at: (typeof data.updated_at === 'string' && data.updated_at) || null,
          });
          this._addNewNote(note, focus, this._growOrigin(opts && opts.growFrom));
        } catch(e){
          // הפתק כבר בשרת, ולכן התשובה לקורא נשארת "נוצר". כשל ברינדור הוא באג, והוא נרשם.
          console.error('createNote error', e);
        }
      }
      return { ok: true, id: data.id };
    }

    /**
     * **פתק חדש במשטח — נכנס, ועולה מעל כל השאר.** מקום אחד לשני המקורות: פתק שנוצר כאן (``createNote``), ופתק
     * שנוצר ממקום אחר — סוכן דרך ה-MCP, לשונית, מכשיר — ומגיע בדגימה (``_applyFetchedNote``). הוא נכנס אחרון
     * ל-DOM, אבל זה מספיק רק מול פתקים שלא הועלו: פתק שנפתח בו שרשור, או שנגעו בו, כבר יושב מעל הבסיס
     * (``_raiseToFront``) — והחדש היה נכנס מתחתיו. עד נובמבר 2026 רק היצירה המקומית עלתה, ופתק שסוכן יצר הופיע
     * מתחת לפתקים שבאותו מקום — בדיוק הפתק שהמשתמש עוד לא טיפל בו (דווח בשימוש). אחרי רענון כולם חוזרים לבסיס,
     * והוא אחרון ב-DOM.
     *
     * **רק פתק חדש.** פתק קיים שהתעדכן ממקום אחר נשאר בשכבה שלו (``_reconcileServerNote`` אינו מעלה): אחרת פתק
     * שסוכן מעדכן היה קופץ מעל מה שהמשתמש עובד עליו, בכל עדכון.
     */
    _addNewNote(note, focus, fromRect){
      // **פתק שיוצא מכפתור נכנס בלי ``noteAppear``**, כבר מהרגע שהוא בעמוד: האנימציה של ה-CSS מקטינה אותו, ומלבן היעד של
      // התנועה היה נמדד מוקטן (``_growNoteFrom``). כל פתק אחר — סוכן, מכשיר אחר, "שמור כפתק" — נכנס כמו קודם.
      const el = this._renderNote(note, focus, fromRect ? { noEntrance: true } : undefined);
      this._raiseToFront(el);
      if (fromRect) {
        // התנועה היא קישוט, והפתק כבר במקומו ובגודלו: חריגה בה נרשמת, והפתק נשאר כמו שהוא (וכמו ``_crumbleNote``).
        try { this._growNoteFrom(el, fromRect); }
        catch(err) { console.error('sticky note: the new note motion failed', err); }
      }
      return el;
    }

    /**
     * **המלבן שהפתק החדש יוצא ממנו** — של ``origin`` כמו שהוא מוצג עכשיו, או ``null`` כשאין תנועה: אין אלמנט, הוא אינו
     * מצויר (``display: none``, או ש"הוסיפו פתק ראשון" כבר ירד), אין ``AnimUtils``, או שביקשו פחות תנועה (``canAnimate``).
     * ``null`` פירושו שהפתק נכנס כמו כל פתק אחר, עם ``noteAppear`` — ההחלטה נעשית לפני הרינדור, כי היא קובעת אם הוא יכבה.
     */
    _growOrigin(origin){
      const AU = window.AnimUtils;
      if (!origin || typeof origin.getBoundingClientRect !== 'function') return null;
      if (!AU || !AU.MOTION || !AU.MOTION.noteBirth || typeof AU.springFromRect !== 'function') return null;
      if (typeof AU.canAnimate !== 'function' || !AU.canAnimate(origin)) return null;
      // הקריאה רצה בתוך הרינדור של ``createNote``, ושם חריגה הייתה משאירה את הפתק מחוץ למשטח. התנועה היא קישוט: חריגה
      // כאן נרשמת, והפתק נכנס כמו כל פתק אחר.
      try {
        const r = origin.getBoundingClientRect();
        if (!r.width || !r.height) return null;
        return { left: r.left, top: r.top, width: r.width, height: r.height };
      } catch(err) {
        console.error('sticky note: measuring where the new note comes from failed', err);
        return null;
      }
    }

    /**
     * **הפתק החדש יוצא מ-``fromRect``** (``MOTION.noteBirth``, דרך ``AnimUtils.springFromRect``): גדל מהפתק הקטן שבאייקון
     * אל המקום והגודל שלו, עם הפינות שמתגמשות, והתוכן מופיע בהדרגה (``MOTION.noteBirthContent``).
     *
     * **מה שזז הוא העתק, בשכבה צפה — ולא הפתק** (``.sticky-note-birth``, ב-``_dialogHost``), כמו ההתפוררות והחותמת. ➕
     * יושב מול החלון, מחוץ למשטח: בלוח, במסך של הטאבלט של המשתמש (1472×920), הפתק הקדמי שבאייקון ב-x≈10 והמשטח מתחיל
     * ב-x=104 (נמדד בכרומיום 158 ב-20.12.2026) — ו-``.board-surface`` גולל וחותך, וכך גם דפדפן הריפו ותצוגת ה-HTML. פתק
     * שהיה מונפש בתוך המשטח היה נחתך דווקא בתחילת התנועה, והיה מרחיב את הגלילה של המשטח לרוחב (בעמוד מימין לשמאל, מה
     * שיוצא משמאל נגלל). השכבה ``fixed``, ולכן אינה מרחיבה שום גלילה.
     *
     * **הפתק עצמו כבר במקומו, בגודלו ובפוקוס** (הכלל הראשון של ``AnimUtils``), ורק אינו נראה עד שההעתק נוחת בו — אנימציה
     * של ``opacity`` בלי ``fill``, כמו היעד של החותמת ב-``_stampLand``. ``opacity`` אינו משנה את המלבן, ולכן שום דבר שמודד
     * אותו באמצע — השמירה (``_notePayloadFromEl``) או גובה המשטח (``_applySurfaceExtent``) — אינו רואה מצב ביניים.
     * **נגיעה בפתק באמצע** — במגע, בעכבר או במקלדת — מסיימת את התנועה מיד (``_finishNoteGrowth``), וכך גם ירידה שלו מהמסך
     * ופירוק המנהל. ``fill`` נמצא רק על הרכיבים שבשכבה, והשכבה יוצאת כשהתנועה נגמרת או מבוטלת (``_removeWhenDone``).
     */
    _growNoteFrom(el, fromRect){
      const AU = window.AnimUtils;
      const t = AU && AU.MOTION ? AU.MOTION.noteBirth : null;
      const entry = this._getEntry(el);
      if (!t || !entry || this._destroyed || typeof AU.springFromRect !== 'function') return;
      const box = el.getBoundingClientRect();
      if (!box.width || !box.height) return;
      const frame = createEl('div', 'sticky-note-birth', { 'aria-hidden': 'true' });
      frame.inert = true;
      const ghost = this._inertNoteCopy(el, box);
      ghost.style.left = `${box.left}px`;
      ghost.style.top = `${box.top}px`;
      frame.appendChild(ghost);
      this._dialogHost().appendChild(frame);
      // **השכבה יוצאת בכל מסלול:** עד ש-``_removeWhenDone`` נרשם אין מי שיוריד אותה, וחריגה כאן הייתה משאירה העתק קפוא
      // מעל הפתק לתמיד. החריגה עצמה ממשיכה ל-``_addNewNote``, שרושם אותה.
      let flight = null;
      try {
        this._copyScrollState(el, ghost);
        flight = AU.springFromRect(ghost, fromRect, t);
      } finally {
        if (!flight) frame.remove();
      }
      if (!flight) return;
      this._removeWhenDone(frame, flight);
      // **הפתק מוסתר רק כשההעתק כבר עף**, ובלי הסתרה אין העתק: העתק שעף מעל פתק גלוי היה מראה שני פתקים.
      let hold;
      try {
        hold = el.animate([{ opacity: 0 }, { opacity: 0 }], { duration: t.duration });
      } catch(err) {
        flight.cancel();
        throw err;
      }
      const growth = { flight, hold };
      entry.growth = growth;
      // **שני הענפים של ``finished``**: תנועה שבוטלה (נגיעה, פירוק) נדחית ב-``AbortError``, וגם אז הפתק חייב להיראות.
      const done = () => {
        hold.cancel();
        if (entry.growth === growth) entry.growth = null;
      };
      flight.finished.then(done, done);
      this._followNoteWithGhost(el, ghost, box, () => entry.growth === growth);
      if (typeof AU.play === 'function' && AU.MOTION.noteBirthContent) {
        AU.play(Array.from(ghost.children), [{ opacity: 0 }, { opacity: 1 }], AU.MOTION.noteBirthContent);
      }
    }

    /**
     * **ההעתק נוחת איפה שהפתק נמצא עכשיו, ולא איפה שהיה כשהתנועה התחילה.** הפתק יכול לזוז באמצע: גלילה של הלוח או של
     * הגולל בדפדפן הריפו ובתצוגת ה-HTML (``_updatePinnedForScroll``), מקלדת של טאבלט שמצמידה פתק צף מחדש
     * (``_reflowWithinViewport``), או שינוי פריסה אחר. ההעתק יושב בשכבה ``fixed`` ואינו זז עם אף אחד מהם, ובלי מעקב הוא
     * היה נוחת במקום הישן, והפתק היה מופיע בקפיצה. לכן כל פריים, כל עוד התנועה חיה (``alive``), המלבן של הפתק נמדד, וכשהוא
     * השתנה — הבסיס של ההעתק עובר אליו. ה-``transform`` של התנועה הוא יחסי לבסיס, ולכן בסוף הוא אפס בדיוק על המלבן
     * החדש. מקום אחד לכל הסיבות, במקום מאזין לכל אחת מהן.
     *
     * ``left``/``top`` פיזיים ובכוונה (H7, ה-false positive של מערכת צירים משלה): השכבה ``fixed`` מהפינה השמאלית העליונה של
     * החלון, ו-``getBoundingClientRect`` נמדד ממנה, בכל כיוון של העמוד. מלבן ריק — פתק שהוסתר — אינו בסיס, וההעתק נשאר.
     */
    _followNoteWithGhost(el, ghost, box, alive){
      if (typeof requestAnimationFrame !== 'function') return;
      let last = box;
      const step = () => {
        if (!alive() || !ghost.isConnected) return;
        const now = el.getBoundingClientRect();
        if (now.width && now.height && (now.left !== last.left || now.top !== last.top
            || now.width !== last.width || now.height !== last.height)) {
          Object.assign(ghost.style, {
            left: `${now.left}px`, top: `${now.top}px`, width: `${now.width}px`, height: `${now.height}px`,
          });
          last = now;
        }
        requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    }

    /**
     * **מסיים מיד את התנועה של פתק חדש** (``_growNoteFrom``): ההעתק יורד והפתק נראה. נקרא מנגיעה בפתק — לפני שגרירה, נעיצה
     * או שינוי גודל מתחילים — ומירידה שלו מהמסך ומהפירוק: העתק שממשיך לעוף אחרי שהפתק ירד, או מעל הקובץ הבא בדפדפן הריפו,
     * היה מראה פתק שאינו. ``cancel`` ולא ``finish``: שניהם משאירים את הפתק במקומו, ו-``cancel`` מוריד גם את ה-``fill`` של
     * ההעתק באותו רגע.
     */
    _finishNoteGrowth(entry){
      const growth = entry && entry.growth;
      if (!growth) return;
      entry.growth = null;
      growth.hold.cancel();
      growth.flight.cancel();
    }

    /**
     * ``opts.noEntrance`` — הפתק נכנס בלי ``noteAppear`` (פתק שיוצא מכפתור, ``_addNewNote``). ``animation: none`` נכתב לפני
     * שהפתק בעמוד, ואינו מוסר בסוף: הסרה שלו הייתה מפעילה את האנימציה של ה-CSS מחדש, והפתק היה קופץ שוב אחרי שנחת.
     */
    _renderNote(note, focus, opts){
      const el = createEl('div', 'sticky-note');
      if (opts && opts.noEntrance) el.style.animation = 'none';
      el.dataset.noteId = note.id;
      if (note.anchor_id === PIN_SENTINEL) {
        el.dataset.pinned = 'true';
      }
        // קביעת מיקום התחלתי – אם יש עוגן נשתמש בו, אחרת לפי שמור
        let initialX = (typeof note.position?.x === 'number') ? note.position.x : null;
        if (!Number.isFinite(initialX)) {
          initialX = (typeof note.position_x === 'number') ? note.position_x : 120;
        }
        let initialY = (typeof note.position?.y === 'number') ? note.position.y : null;
        if (!Number.isFinite(initialY)) {
          if (typeof note.position_y === 'number') {
            initialY = note.position_y;
          } else {
            initialY = getScrollOffsets().y + 120;
          }
        }
      note.position = note.position && typeof note.position === 'object' ? note.position : {};
      if (typeof note.position.x !== 'number') note.position.x = initialX;
      if (typeof note.position.y !== 'number') note.position.y = initialY;
      note.size = note.size && typeof note.size === 'object' ? note.size : {};
      if (typeof note.size.width !== 'number') note.size.width = note.width ?? NOTE_FALLBACK_W;
      if (typeof note.size.height !== 'number') note.size.height = note.height ?? NOTE_FALLBACK_H;
      el.style.left = note.position.x + 'px';
      el.style.top = note.position.y + 'px';
      el.style.width = note.size.width + 'px';
      el.style.height = note.size.height + 'px';
      // הכוונה נקבעת כאן, מהערך שהגיע מה-DB, ולא משתנה שוב עד ששינוי
      // גודל ידני יכתוב אותה מחדש. ההצמדה שרצה בהמשך הרינדור מקטינה את
      // המוצג בלבד — ולכן פתק שנפתח במסך צר וחוזר לרחב חוזר לגודלו.
      this._setSizeIntent(el, note.size.width, note.size.height);
      // ``note.color`` יכול להיות מזהה (פתק שנוצר ברגע זה) או ``hex``
      // (מה שהשרת מחזיר). ``noteColorHex`` היא התשובה היחידה לשתי הצורות.
      el.style.backgroundColor = noteColorHex(note.color);

      const header = createEl('div', 'sticky-note-header');
      // שם הפתק, בצד השני של שורת הכפתורים. הוא נשאר גלוי גם כשהפתק
      // ממוזער — וזה כל הרעיון: השורה הריקה של הכותרת מקבלת משמעות.
      // **נוצר נעול.** ``_setTitleEditing`` פועלת דרך ``el.querySelector``,
      // וברינדור היא רצה לפני ש-``header`` צורף ל-``el`` — כלומר לא מצאה
      // כלום והמצב ההתחלתי נשאר פתוח. נתפס באימות: ``readonly=false``
      // בטעינה, כלומר נגיעה בשם עדיין פתחה מקלדת. המצב נקבע כאן, בבנייה,
      // ולא תלוי בסדר צירוף.
      // ``name`` לפי מזהה הפתק: ערך שהדפדפן מחזיר מעמוד קודם מגיע רק לשדה של אותו פתק, ולא לפי המיקום בעמוד — ובלי
      // ``autocomplete="off"``, שבאנדרואיד מסמן למקלדת לא להציע מילים (``trackFieldValue``). והעוקב
      // (``_trackNoteField``) נרשם כאן, לפני כל מאזין אחר של השדה.
      const titleInput = createEl('input', 'sticky-note-title', {
        type: 'text', placeholder: 'שם', 'aria-label': 'שם הפתק', maxlength: String(MAX_NOTE_TITLE_CHARS),
        readonly: 'readonly', tabindex: '-1', name: `sticky-note-title-${note.id}`
      });
      titleInput.value = String(note.title || '');
      this._trackNoteField(el, titleInput);
      const drag = createEl('div', 'sticky-note-drag');
      const actions = createEl('div', 'sticky-note-actions');
      const isPinnedInitial = note.anchor_id === PIN_SENTINEL;
      const pinBtn = createEl('button', 'sticky-note-btn sticky-note-pin', { title: 'הצמד/בטל נעיצה', 'aria-pressed': isPinnedInitial ? 'true' : 'false' }); pinBtn.textContent = '📌';
      const minimizeBtn = createEl('button', 'sticky-note-btn', { title: 'מזער' }); minimizeBtn.textContent = '—';
      const deleteBtn = createEl('button', 'sticky-note-btn', { title: 'מחיקה' }); deleteBtn.textContent = '×';
      // תפריט ⋮ — הפעולות שאינן צריכות מקום קבוע בשורה (``NOTE_MENU_ITEMS``). **בסוף השורה**,
      // הכרעה של המשתמש: בפתק צר הוא הראשון שנחתך, ומה שבתוכו הוא מה שאפשר לוותר עליו.
      // ``aria-haspopup="menu"`` אומר לקורא מסך שהלחיצה פותחת תפריט, ו-``aria-expanded``
      // מתעדכן ב-``_openNoteMenu``/``_closeNoteMenu``. האייקון הוא תו טקסט ולא אימוג'י, כמו ✎
      // ו-#: הוא מקבל את ה-``color`` של הכפתור.
      const moreBtn = createEl('button', 'sticky-note-btn sticky-note-more', {
        type: 'button', title: 'עוד פעולות', 'aria-label': 'פעולות נוספות לפתק',
        'aria-haspopup': 'menu', 'aria-expanded': 'false'
      });
      moreBtn.textContent = '⋮';
      // ביטול פעולה. אין לפתקים היסטוריית גרסאות, ולכן בחירת-הכל ואז הדבקה
      // בטעות מוחקת הכל בלי דרך חזרה. הכפתור מושבת כשאין מה לבטל — כפתור
      // שנראה זמין ולא עושה כלום הוא בדיוק סוג השקר שאנחנו נמנעים ממנו.
      const undoBtn = createEl('button', 'sticky-note-btn sticky-note-undo', { title: 'אין מה לבטל' });
      undoBtn.textContent = '↶';
      undoBtn.disabled = true;
      const copyBtn = createEl('button', 'sticky-note-btn sticky-note-copy', { title: 'העתק את תוכן הפתק' });
      copyBtn.textContent = '⧉';
      // בורר הצבע. ``aria-haspopup`` הוא מה שאומר לקורא מסך שהלחיצה
      // פותחת משטח ולא מחילה פעולה — בשונה מכל שאר הכפתורים בשורה.
      const colorBtn = createEl('button', 'sticky-note-btn sticky-note-color', {
        type: 'button', title: 'צבע הפתק', 'aria-label': 'בחירת צבע לפתק', 'aria-haspopup': 'dialog'
      });
      colorBtn.textContent = '🎨';
      // שרשורי תגובות. **בשורת הפעולות, אחרי 📌 ולפני ↶ — המקום שלו בעיצוב.** בעיצוב ישב
      // לפניו 🔔, שעבר לתפריט ⋮ (``NOTE_MENU_ITEMS``). שורת הפעולות אינה נשברת, ולכן בפתק צר
      // הקצה שלה נחתך (#3478); המיקום הזה הוא הכרעה של המשתמש, שהעדיף את העיצוב על פני שורת
      // השם שבה יושב החיפוש. המצב — ``_syncThreadsButton``.
      const threadsBtn = createEl('button', 'sticky-note-btn sticky-note-threads-btn', {
        type: 'button', title: 'שרשור חדש', 'aria-label': 'שרשור תגובות חדש על הפתק', 'aria-pressed': 'false'
      });
      threadsBtn.textContent = '💬';
      // **בפתק שנפתח מעל עמוד אין 📌**: הוא צמוד למסך תמיד (``_resolveMode``), ואין משטח
      // להצמיד אליו — כפתור שנראה זמין ולא עושה כלום הוא בדיוק השקר שהכפתורים כאן נמנעים ממנו.
      if (!this.overlayMode) actions.appendChild(pinBtn);
      actions.appendChild(threadsBtn); actions.appendChild(undoBtn);
      actions.appendChild(copyBtn); actions.appendChild(colorBtn); actions.appendChild(minimizeBtn); actions.appendChild(deleteBtn);
      actions.appendChild(moreBtn);
      // **השם יושב בתוך ידית הגרירה, ולא לצידה.**
      //
      // נמדד לפני: שדה השם תפס 218px מהכותרת בפתק ברירת מחדל ו-635px
      // בפתק מוגדל, וידית הגרירה נשארה 24px — כלומר 1%-3% מהכותרת נגררו
      // בפועל, בעוד ש-``cursor: move`` הבטיח גרירה על כולה. נגיעה בכל
      // מקום למעלה פתחה עריכת שם, ולא נשאר במה לאחוז.
      //
      // עכשיו: כשהשם נעול הוא ``pointer-events: none`` והאירועים נופלים
      // דרכו אל הידית שמתחתיו — כלומר כל רוחב הכותרת נגרר. העיפרון הוא
      // הדרך היחידה להיכנס לעריכה.
      const editBtn = createEl('button', 'sticky-note-btn sticky-note-edit-title', {
        type: 'button', 'aria-label': 'עריכת שם הפתק', 'aria-pressed': 'false'
      });
      editBtn.textContent = '✎';
      // חיפוש בתוך הפתק. **בשורת השם, ולא בשורת הפעולות:**
      // שורת הפעולות אינה נשברת, ובפתק צר היא כבר חתוכה (#3478) — כפתור
      // נוסף בה היה דוחף את כפתור המחיקה אל מחוץ לפתק גם ברוחב הרגיל. המצב
      // (מושבת ולמה) נקבע ב-``_syncSearchButton``.
      const searchBtn = createEl('button', 'sticky-note-btn sticky-note-search-btn', {
        type: 'button', title: 'חיפוש בפתק', 'aria-label': 'חיפוש בתוך הפתק', 'aria-pressed': 'false'
      });
      searchBtn.appendChild(buildStrokeIcon(SEARCH_ICON_SHAPES));
      // מזהה הפתק — מה שסוכן קורא בו את הפתק (``codekeeper_get_note``). **בשורת
      // השם, ליד החיפוש, ומאותה סיבה** — הכרעה של המשתמש: שורת הפעולות אינה
      // נשברת, וכפתור תשיעי בה היה מעלה את הרוחב שבו היא נכנסת מ-272 ל-304
      // (נמדד בכרומיום ב-16.10.2026), ובפתק ברוחב 260 — ברירת המחדל עד אז — גם
      // המזעור היה נחתך ולא רק המחיקה. כאן הוא גלוי בכל פתק, גם צר וגם בטלפון.
      // המזהה **אינו** נלכד בבנייה: ``_copyNoteId`` קורא אותו ברגע הלחיצה.
      //
      // **האייקון הוא תו טקסט ולא אימוג'י.** תו טקסט מקבל את ה-``color`` של
      // הכפתור, כמו ✎ באותה שורה, ואימוג'י נצבע בצבעים של עצמו — ``🆔``,
      // האייקון הראשון, בלט מדי לכפתור משני. עמוד המשתמש מציג את האייקון,
      // ובדיקת התיעוד "עמוד המשתמש מציג את האייקון שכפתור המזהה נבנה איתו"
      // (``tests/sticky-notes-target.test.js``) דורשת שיהיה זהה לזה שכאן.
      const copyIdBtn = createEl('button', 'sticky-note-btn sticky-note-copy-id', {
        type: 'button', title: 'העתק את מזהה הפתק', 'aria-label': 'העתקת מזהה הפתק'
      });
      copyIdBtn.textContent = '#';
      // **העיפרון צמוד לשם שהוא עורך, ולכן כפתור חדש בשורה נכנס לפניו.** החיפוש
      // והמזהה נוספו בזה אחר זה בין השניים, והרחיקו אותם. מה שעוד נכנס ביניהם הוא
      // החותמת "הוחלט בלעדיך", כשהיא דולקת (``_stampTitleButton``).
      drag.appendChild(searchBtn);
      drag.appendChild(copyIdBtn);
      drag.appendChild(editBtn);
      drag.appendChild(titleInput);
      header.appendChild(actions); header.appendChild(drag);

      searchBtn.addEventListener('click', (ev) => {
        // בלי ``try``: שתי הקריאות אינן זורקות (DOM Standard — הן רק מציבות
        // דגל), ו-``try`` ריק סביבן היה בליעה בלי שום דבר לבלוע.
        ev.stopPropagation(); ev.preventDefault();
        if (this._isNoteSearching(el)) this._closeNoteSearch(el, { returnFocus: true });
        else this._openNoteSearch(el);
      });

      editBtn.addEventListener('click', (ev) => {
        try { ev.stopPropagation(); ev.preventDefault(); } catch(_) {}
        this._setTitleEditing(el, !el.classList.contains('is-editing-title'));
      });
      // גרירה על העיפרון עצמו לא אמורה להתחיל — הוא כפתור.
      //
      // ``preventDefault`` על ה-mousedown הוא מה שמונע העברת מיקוד, ולכן
      // גם את ה-``blur`` של השדה. בלעדיו נוצר מרוץ סדר: ה-blur היה רץ
      // **לפני** ה-click, סוגר את מצב העריכה, ואז ה-click היה מוצא מצב
      // סגור ומדליק אותו בחזרה — כלומר ה-✔ לא סוגר כלום. נתפס באימות
      // מקצה לקצה: ``editing=True`` אחרי לחיצה על ✔, והפתק נשאר לא נגרר.
      editBtn.addEventListener('mousedown', (ev) => {
        try { ev.stopPropagation(); ev.preventDefault(); } catch(_) {}
      });
      editBtn.addEventListener('touchstart', (ev) => { try { ev.stopPropagation(); } catch(_) {} }, { passive: true });
      // **ואותו דבר לשדה עצמו.** הוא יושב בתוך ידית הגרירה, ולכן בזמן
      // עריכה — כשהוא כבר מקבל אירועים — לחיצה בתוכו בועה אל הידית
      // ומתחילה גרירה במקום למקם סמן. נמדד: סימון טקסט בשם הזיז את הפתק
      // מ-20px ל-0px, ובחר מחרוזת ריקה. כשהשדה נעול ה-``pointer-events``
      // ממילא לא מביא אותנו לכאן.
      titleInput.addEventListener('mousedown', (ev) => { try { ev.stopPropagation(); } catch(_) {} });
      titleInput.addEventListener('touchstart', (ev) => { try { ev.stopPropagation(); } catch(_) {} }, { passive: true });

      titleInput.addEventListener('input', () => {
        // שם חדש הוא ניסיון חדש. הסימון הישן שייך לערך שכבר לא בשדה,
        // והשארתו הייתה מציגה שגיאה על טקסט שטרם נבדק.
        this._markTitleConflict(el.dataset.noteId, false);
        this._queueSave(el, { title: titleInput.value });
        this._syncRemoteNotice(el);
        // שם ארוך יותר יכול להשאיר את החותמת בלי מקום בשורת השם, וקצר יותר — לפנות לה מקום (``_stampTitleRoom``).
        this._syncStamp(el);
      });
      // 409 מהשרת פירושו שהשם תפוס בלוח הזה. חיווי גלוי — לא כתיבה
      // שנראית שנשמרה ולא נשמרה.
      titleInput.addEventListener('blur', async () => {
        // **הנעילה קודמת להמתנה, לא אחריה.** ``_flushFor`` ממתין לרשת,
        // ורשת יכולה להיתקע. אם השחרור היה אחריו, הפתק היה נשאר במצב
        // עריכה — כלומר בלתי ניתן לגרירה — עד שהבקשה תחזור.
        this._setTitleEditing(el, false);
        this._afterEditExit(el);
        try { await this._flushFor(el); } catch(_) {}
        this._syncTitleConflict(el);
      });
      titleInput.addEventListener('keydown', (ev) => {
        if (ev.key !== 'Enter' && ev.key !== 'Escape') return;
        try { ev.preventDefault(); } catch(_) {}
        this._setTitleEditing(el, false);
      });

      undoBtn.addEventListener('click', (ev) => {
        try { ev.stopPropagation(); ev.preventDefault(); } catch(_) {}
        this._undoLastChange(el);
      });
      copyBtn.addEventListener('click', (ev) => {
        try { ev.stopPropagation(); ev.preventDefault(); } catch(_) {}
        this._copyNoteContent(el);
      });
      copyIdBtn.addEventListener('click', (ev) => {
        // בלי ``try``, כמו בכפתור החיפוש: שתי הקריאות אינן זורקות.
        ev.stopPropagation(); ev.preventDefault();
        this._copyNoteId(el, copyIdBtn);
      });
      colorBtn.addEventListener('click', (ev) => {
        try { ev.stopPropagation(); ev.preventDefault(); } catch(_) {}
        this._openColorModal(el);
      });
      pinBtn.addEventListener('click', (ev) => {
        try { ev.stopPropagation(); ev.preventDefault(); } catch(_) {}
        this._toggleAnchor(el);
      });
      threadsBtn.addEventListener('click', (ev) => {
        // בלי ``try``: שתי הקריאות אינן זורקות (DOM Standard), כמו בכפתור החיפוש.
        ev.stopPropagation(); ev.preventDefault();
        this._onThreadsButton(el);
      });

      // כמו בשדה השם: ``name`` לפי מזהה הפתק, והעוקב לפני כל מאזין אחר (``_trackNoteField``).
      const textarea = createEl('textarea', 'sticky-note-content', { name: `sticky-note-content-${note.id}` });
      textarea.value = note.content || '';
      this._trackNoteField(el, textarea);
      // **מצב העריכה נרשם ברשומה של הפתק** (``entry.editing``), כאן — המקום היחיד שבו עריכת התוכן
      // מתחילה ונגמרת. מי ששואל "האם הפתק בעריכה" קורא משם, ולא מנחש מה-DOM (מה בפוקוס, האם התצוגה
      // מוסתרת): נגיעה ברקע של פתק פתוח קוראת אותו ברגע הנגיעה, לפני שהדפדפן מעביר את הפוקוס.
      textarea.addEventListener('focus', () => {
        const entry = this._getEntry(el);
        if (entry) entry.editing = true;
        // ``_syncTaskView`` גם מחזיר לתיבה את הערך המוכר (``_healFields``) — כאן, בכניסה לעריכה, כך שלא מקלידים מעל ערך
        // שהגיע לתיבה בלי קלט **לפני** הכניסה. ערך שמגיע כשהתיבה כבר בעריכה מוחזר לפני הקלט הבא (``_trackNoteField``).
        this._syncTaskView(el, { editing: true });
        // **כל כניסה לעריכת התוכן עוברת כאן** — לחיצה על התצוגה, Enter, לחיצה ממושכת, כלי MD, ונגיעה
        // ישירה בתיבה של פתק טקסט רגיל. הכניסה מיידית, והרענון יוצא ברקע (``_refreshBeforeEdit``).
        this._refreshBeforeEdit(el);
      });
      textarea.addEventListener('blur', () => {
        const entry = this._getEntry(el);
        if (entry) entry.editing = false;
        this._syncTaskView(el);
        this._afterEditExit(el);
      });

      const resizer = createEl('div', 'sticky-note-resize');

      // תצוגת המשימות. מוצגת רק כשיש צ'קבוקסים בתוכן ורק כשה-textarea
      // אינו בפוקוס — כך שהעריכה נשארת בדיוק כפי שהייתה.
      const taskView = createEl('div', 'sticky-note-tasks');
      taskView.addEventListener('change', (ev) => {
        const box = ev.target;
        if (box && box.type === 'checkbox') this._onTaskToggle(el, box);
      });
      // לחיצה בכל מקום בתצוגה שאינו התיבה עצמה מחזירה לעריכה, בשורה
      // שנלחצה. זו הדרך היחידה החוצה מהתצוגה — בלעדיה פתק עם צ'קבוקס
      // אחד הופך לקריאה-בלבד לתמיד.
      taskView.addEventListener('click', (ev) => this._enterEditFromView(el, ev));
      // נתיב מקלדת. בלעדיו התצוגה היא מלכודת למי שאינו משתמש בעכבר:
      // ה-textarea מוסתר, התצוגה לא הייתה ניתנת למיקוד, והמאזין היחיד
      // היה click — כלומר אין שום דרך לחזור לעריכה.
      taskView.setAttribute('tabindex', '0');
      taskView.setAttribute('role', 'group');
      taskView.setAttribute('aria-label', 'תוכן הפתק — הקישו Enter כדי לערוך');
      taskView.addEventListener('keydown', (ev) => this._viewKeydown(el, ev));
      // בזמן חיפוש לחיצה רגילה על התצוגה אינה נכנסת לעריכה, ולכן צריך
      // דרך אחרת פנימה במגע ובעכבר. ראו שם.
      this._enableViewLongPress(el, taskView);

      el.appendChild(header);
      el.appendChild(textarea);
      el.appendChild(taskView);
      el.appendChild(resizer);
      this.container.appendChild(el);

      // פתק שנפתח מעל עמוד נפתח כדי לקרוא אותו, ולכן תמיד פתוח: "—" שם סוגר אותו ומחזיר לכרטיס,
      // ומיזעור שנשמר בלוח (או שסוכן כתב) אינו נוגע בו.
      if (note.is_minimized && !this.overlayMode) el.classList.add('is-minimized');
      if (isPinnedInitial) el.classList.add('is-pinned');

      // interactions
      //
      // **הכותרת כולה, ולא ``drag`` בלבד.** ``cursor: move`` מוצהר על
      // ``.sticky-note-header``; חיבור לילד אחד השאיר את ריפוד הכותרת
      // ואת הרווחים בין הכפתורים כשטח שנראה גריר ואינו גורר.
      this._enableDrag(el, header);
      this._enableResize(el, resizer);
      // **כל נגיעה בפתק מעלה אותו לקדמת הערימה** (``_raiseToFront``): לחיצה על
      // התוכן, על כפתור או על שרשור, ותחילת גרירה או שינוי גודל.
      //
      // **בשלב הלכידה, על הפתק עצמו.** הדפדפן מריץ קודם את מאזיני הלכידה של האבות,
      // ורק אחריהם את מאזיני היעד וההבעבוע (DOM Standard, "dispatch"), ולכן מטפל
      // פנימי שעוצר את האירוע אינו יכול לחסום את ההעלאה. ``pointerdown`` ולא
      // ``mousedown``/``touchstart``, שעליהם ``_enableDrag`` קורא ל-``preventDefault``:
      // הוא אחד לעכבר ולמגע, ומגיע לפני שניהם (Pointer Events 3, סעיף 11, לעכבר; למגע
      // המפרט אינו קובע, ונמדד בכרומיום 141: ``pointerdown`` ואחריו ``touchstart``).
      //
      // **והמאזין שקט: בלי ``preventDefault`` ובלי ``stopPropagation``.** הוא רק משנה
      // ``z-index``, ולכן הלחיצה ממשיכה לעריכה, לבחירת טקסט, לגרירה וללחיצה הממושכת
      // בדיוק כמו בלעדיו.
      el.addEventListener('pointerdown', (ev) => {
        // **נגיעה בפתק שעוד יוצא מהכפתור מסיימת את התנועה** (``_growNoteFrom``) — לפני שגרירה, נעיצה או שינוי גודל
        // מתחילים: המשתמש רואה את הפתק שהוא נוגע בו, ולא העתק שעוד בדרך.
        this._finishNoteGrowth(this._getEntry(el));
        this._raiseToFront(el);
        this._trackPress(el);
        // **הנגיעה הראשונה בפתק מעבירה את החותמת "הוחלט בלעדיך" מעל הטקסט לשורת השם** (``_onStampTouch``). מאותה
        // סיבה בשלב הלכידה: מטפל פנימי שעוצר את האירוע אינו חוסם אותה, והלחיצה ממשיכה למה שהיא עושה היום.
        this._onStampTouch(el, ev);
      }, { capture: true });
      // **ומהמקלדת — מקש בתוך הפתק.** לא ``focusin``: גם מיקוד מתוך הקוד (פתק שנפתח מעל עמוד הקבצים מקבל פוקוס)
      // היה נספר כנגיעה, והחותמת הייתה עפה לכותרת לפני שהמשתמש ראה אותה מעל הטקסט.
      el.addEventListener('keydown', (ev) => {
        // ומקש בפתק שעוד יוצא מהכפתור — הפוקוס כבר בו, ומה שמוקלד צריך להיראות (``_growNoteFrom``). הפתק אמר "נגיעה";
        // גם מקש — החלטה של קלאוד שמחכה להכרעת המשתמש.
        this._finishNoteGrowth(this._getEntry(el));
        this._onStampTouch(el, ev);
      }, { capture: true });
      textarea.addEventListener('focus', () => {
        try {
          if (!this._isPinned(el)) {
            this._reflowWithinViewport(el);
          }
        } catch(_){ }
      });

      textarea.addEventListener('input', () => {
        this._recordUndoBurst(el, textarea);
        this._checkContentLength(el, textarea.value);
        this._queueSave(el, { content: textarea.value });
        // ההתראה על עדכון מהשרת אומרת אם "עדכן" יחליף שינויים — ומהרגע הזה יש כאלה.
        this._syncRemoteNotice(el);
      });
      textarea.addEventListener('keydown', (ev) => {
        try {
          // תיבה נעולה (טיוטה מחכה להחלטה — ``_restoreHeldDraft``) אינה נערכת גם מהקוד: המשך הרשימה כותב ל-``value`` ישירות,
          // ו-``readonly`` חוסם רק את ההקלדה של הדפדפן.
          if (textarea.readOnly) return;
          // תמיכה במקלדות מובייל/טלגרם שמשדרות key=Unidentified במקום Enter
          if ((ev.key === 'Enter' || ev.keyCode === 13) && !ev.shiftKey && !ev.ctrlKey && !ev.metaKey) {
            // צילום **לפני** השינוי. המשך הרשימה כותב ל-``textarea.value``
            // ישירות, וכתיבה תכנותית אינה משדרת ``input`` — כלומר הביטול
            // לא ראה את השינוי הזה כלל, והצעד היה בלתי הפיך.
            const beforeChange = textarea.value;
            const result = this._handleListContinuation(textarea);
            if (result === false) {
              // כפול אנטר → יציאה מרשימה, הטקסטריה כבר עודכנה
              ev.preventDefault();
              this._commitProgrammaticEdit(el, textarea, beforeChange);
            } else if (typeof result === 'string') {
              ev.preventDefault();
              const start = textarea.selectionStart;
              const before = textarea.value.slice(0, start);
              const after = textarea.value.slice(textarea.selectionEnd ?? start);
              textarea.value = before + result + after;
              const newPos = start + result.length;
              textarea.selectionStart = textarea.selectionEnd = newPos;
              this._commitProgrammaticEdit(el, textarea, beforeChange);
            }
          }
        } catch (_) { /* list continuation error – silent */ }
      });
      textarea.addEventListener('blur', () => this._flushFor(el));

      minimizeBtn.addEventListener('click', (ev) => {
        try { ev.stopPropagation(); ev.preventDefault(); } catch(_) {}
        // בפתק שנפתח מעל עמוד "—" סוגר אותו — הוא חוזר לכרטיס שלו — ואינו כותב מיזעור.
        if (this.overlayMode) { this.closeOverlayNote(); return; }
        const nowMin = !el.classList.contains('is-minimized');
        this._toggleMinimizedAnimated(el);
        // פתק ממוזער מסתיר את התצוגה, ולכן אין במה לחפש: החיפוש נסגר
        // (כולל הבלוקים שהוא פתח) והכפתור מושבת עד שהפתק נפתח.
        if (nowMin) this._closeNoteSearch(el);
        this._syncSearchButton(el);
        // ומאותה סיבה גם השרשורים: החלונית והרשימה נסגרות (הטיוטה נשמרת), הבועות
        // יורדות, ו-💬 מושבת עד שהפתק נפתח.
        if (nowMin) this._closeThreadUi(el);
        this._renderThreadRow(el);
        this._syncThreadsButton(el);
        this._queueSave(el, { is_minimized: nowMin });
        this._flushFor(el);
      });
      // × שואל קודם בחלון משלו (``_openDeleteConfirm``), ובפתק שנפתח מעל עמוד מוחק כמו בכל פתק — והעמוד מוריד את
      // הכרטיס רק אחרי שהשרת אישר (``_deleteNoteEl`` ← ``_sendNoteDelete`` ← ``_noteLeftSurface``).
      deleteBtn.addEventListener('click', () => this._openDeleteConfirm(el, deleteBtn));
      moreBtn.addEventListener('click', (ev) => {
        // בלי ``try``: שתי הקריאות אינן זורקות (DOM Standard), כמו בכפתור החיפוש.
        ev.stopPropagation(); ev.preventDefault();
        this._toggleNoteMenu(el);
      });

      if (focus) try { textarea.focus(); } catch(_) {}
      if (note.updated_at) { try { el.dataset.updatedAt = String(note.updated_at); } catch(_) {} }
      // ``base`` — הגרסה בשרת שהעותק הזה נשען עליה (``_noteBase``). ``unconfirmed`` — שמירות שנשלחו
      // ועוד לא אושרו (``_rememberUnconfirmed``).
      this.notes.set(note.id, {
        el, data: note,
        base: {
          content: typeof note.content === 'string' ? note.content : '',
          title: canonicalTitleText(String(note.title || '')),
          updated_at: (typeof note.updated_at === 'string' && note.updated_at) || null,
        },
        unconfirmed: [],
      });
      this._initNoteThreads(el, note);
      // החותמת "הוחלט בלעדיך" — אחרי שהרשומה קיימת, כי המקום שלה נגזר ממנה (``_syncStamp``).
      this._syncStamp(el);
      // הפתק נכנס באנימציית קנה מידה (``noteAppear``), ובזמנה המלבנים שלו קטנים
      // מהאמיתיים. חלונית שנפתחה בזמן הזה — קישור ישיר לשרשור — נמדדה מולם, ולכן
      // ממוקמת שוב כשהאנימציה נגמרת.
      el.addEventListener('animationend', () => this._layoutThreadUi(el));
      // תצוגת המשימות נבנית מהתוכן שנטען. אם אין צ'קבוקסים היא נשארת מוסתרת
      // וה-textarea מוצג כרגיל — כלומר פתק רגיל אינו משתנה כלל.
      this._syncTaskView(el);
      this._undoState(el);          // מצלם את נקודת המוצא כבר עכשיו
      this._syncUndoButton(el);
      this._applyPositionMode(el, note, { initial: true });
      this._reflowWithinViewport(el);
      this._updateAnchoredNotePosition(el, note);
      this._updateSurfaceExtent();

      // ── מיגרציה רכה לפתקים ישנים ב־MD preview ──
      // פתקים שנוצרו לפני תמיכת ה־[data-source-line] נשמרו בלי עוגן וחיו כ־
      // position:fixed. עכשיו אנחנו מעגנים אותם אוטומטית לאלמנט הקרוב, שומרים את
      // ה־line_start ב־DB דרך _queueSave (debounced, לא חוסם את הרינדור), ומפעילים
      // מחדש את מצב המיקום כך שהפתק יהפוך ל־anchored וישמור על מיקום יציב מול התוכן.
      try {
        const isPinnedNote = note.anchor_id === PIN_SENTINEL;
        // פתק שסומן במפורש כ־floating (המשתמש ביטל עיגון/נעיצה) לא עובר
        // מיגרציה — אחרת היינו דורסים את הבחירה המפורשת שלו בכל טעינת דף.
        const isExplicitFloating = note.anchor_id === FLOATING_SENTINEL;
        const hasAnchor = isPinnedNote
          || isExplicitFloating
          || (Number.isInteger(note.line_start) && note.line_start > 0)
          || (note.anchor_id && note.anchor_id !== '');
        if (!hasAnchor) {
          const mdEl = this._anchorHost;
          if (mdEl && mdEl.querySelector('[data-source-line]')) {
            const targetY = (typeof note.position?.y === 'number') ? note.position.y : null;
            if (Number.isFinite(targetY)) {
              const nearest = this._findNearestSourceLineElement(targetY);
              if (nearest) {
                const raw = parseInt(nearest.getAttribute('data-source-line'), 10);
                if (Number.isFinite(raw) && raw >= 0) {
                  const newLineStart = raw + 1;
                  note.line_start = newLineStart;
                  const entry = this.notes.get(note.id);
                  if (entry && entry.data) entry.data.line_start = newLineStart;
                  this._queueSave(el, { line_start: newLineStart });
                  // החלפת מצב: floating → anchored. מחייב ניקוי relYOffset שנוצר קודם.
                  try { if (el.dataset && el.dataset.relYOffset) { delete el.dataset.relYOffset; } } catch(_) {}
                  this._applyPositionMode(el, note, { initial: false, reflow: false });
                  this._updateAnchoredNotePosition(el, note);
                }
              }
            }
          }
        }
      } catch(_) {}

      // טיוטה של הפתק שנשארה באחסון — מוצגת ברצועה בתוך הפתק, ומחכה להחלטה. התיבה נשארת עם מה שהשרת מחזיק.
      this._restoreHeldDraft(this.notes.get(note.id), note);

      return el;
    }

    // ── טיוטה שמחכה להחלטה, מעבר לחיי המנהל ───────────────────────────
    //
    // **הכרעת המשתמש:** התחיל לשנות פתק בדפדפן הריפו, הגיע עדכון ממקום אחר והופיעה ההתראה, ובלי לבחור עבר
    // לקובץ אחר — "לשמור ולהציג שוב". את המעבר אי אפשר לעצור (הקובץ החדש כבר נטען כשהמנהל מתפרק), ובלי
    // זה מה שהוקלד היה נעלם: ``_flushAll`` מדלג על פתק מוחזק, כי שליחה שלו הייתה דורסת את העדכון.
    // **ולא רק כשההתראה כבר פתוחה:** הפירוק מסמן את המנהל כמת לפני ``_flushAll``, ולכן שמירה שקיבלה בו 409
    // אינה מגיעה לפיוס (``_resolveSaveConflict`` עוצר על מנהל מת) — ההתראה לא נפתחת, והמטען נשאר רק במסך.
    // ושמירה שנכשלה או נדחתה בפירוק משאירה את הטקסט רק במסך באותה מידה. לכן הכלל הוא "כל טקסט שהשרת לא
    // אישר" (``_hasUnsavedLocalEdits``), וכשהפתק יוצג שוב הפיוס יכריע אם יש על מה להחליט.
    // הטיוטה היא שלושה דברים: מה שהוקלד, הבסיס שהוא נשען עליו (גוף, שם ואסימון), ומתי.
    //
    // **מדצמבר 2026 טיוטה שנמצאה באחסון אינה חוזרת לתיבה ואינה נשמרת לבד** (הכרעת המשתמש, אחרי שפתקים קיבלו גוף של
    // פתקים אחרים): היא מוצגת ברצועה בתוך הפתק ומחכה ל"שמור טיוטה" או "ותר על הטיוטה". ראו ``_restoreHeldDraft``.

    /**
     * כותב לדפדפן כל פתק שבמסך שלו טקסט שהשרת לא אישר — לפני ``_clearAllNotes`` של ``destroy``. **לא פתק שטיוטה מחכה בו
     * להחלטה** (``entry.heldDraft``): התיבה שלו מציגה את מה שהשרת מחזיק ואינה מקור לטיוטה, והטיוטה שמחכה נשארת כמו שהיא.
     */
    _persistHeldDrafts(){
      for (const [id, entry] of this.notes.entries()) {
        if (!entry || !entry.el || entry.serverGone || entry.heldDraft || !isSavedNoteId(id)) continue;
        const dirty = this._dirtyFields(entry);
        if (!dirty.content && !dirty.title) continue;
        this._writeHeldDraft(entry);
      }
    }

    /**
     * **הטיוטה במאגר זהה למסך כל עוד הבחירה ממתינה.** פתק שההתראה פתוחה בו ויש בו שינוי מקומי — נכתב; בלי
     * שינוי מקומי — אין מה לאבד, והטיוטה נמחקת. נקרא כשההתראה מופיעה (``_showRemoteNotice``), בכל עריכה בזמן
     * שהיא פתוחה (``_queueSave``, המקום שכל עריכה עוברת בו), וכשהלשונית מוסתרת או נסגרת
     * (``_setupLifecycleGuards``). הבחירה עצמה — "עדכן", "התעלם", או עדכון שנטען ביציאה מעריכה — מוחקת את
     * הטיוטה (``_clearRemoteNotice``).
     *
     * **עד נובמבר 2026 הטיוטה נכתבה רק בפירוק המנהל**, ובסגירת לשונית שום דבר לא כתב אותה: ההגנה היחידה הייתה
     * השאלה של ``beforeunload``, שדפדפן בטאבלט אינו מציג בסגירת לשונית — והטקסט שהוקלד נעלם, והגרסה מהשרת
     * נטענה בלי בחירה (דווח בשימוש).
     *
     * **רק פתק שההתראה "יש עדכון חדש" פתוחה בו** (``entry.remote``). פתק שטיוטה מהאחסון מחכה בו להחלטה
     * (``entry.heldDraft``) אינו כאן: שם התיבה נעולה ומציגה את מה שהשרת מחזיק, ושום דבר ממנה אינו נכתב לטיוטה.
     */
    _syncHeldDraft(entry){
      if (!entry || !entry.el) return;
      const id = String(entry.el.dataset.noteId || '');
      if (!isSavedNoteId(id) || !entry.remote) return;
      const dirty = this._dirtyFields(entry);
      if ((dirty.content || dirty.title) && !entry.serverGone) {
        this._writeHeldDraft(entry);
      } else {
        this._removeHeldDraft(entry);
      }
    }

    /**
     * הטיוטה של הפתק: מה שבמסך, הבסיס שהוא נשען עליו (גוף, שם ואסימון), ומתי. ראו ``_listHeldDrafts`` למבנה.
     *
     * **תחת המפתח של הרשומה הזו** (``entry.draftKey``) — נוצר בכתיבה הראשונה. כל לשונית
     * כותבת ומוחקת רק את המפתח שלה: בלעדי זה לשונית שבה הפתק נקי (התראה בלי שינוי מקומי, או טקסט שחזר לבסיס) מחקה
     * את הטיוטה של לשונית אחרת שבה הוקלד — וטיוטה שנמחקה בזמן שהלשונית ההיא נהרגה ברקע אבדה. **טיוטה שנמצאה באחסון
     * ומחכה להחלטה אינה המפתח הזה** (``entry.heldDraft``): הרשומה אינה לוקחת אותה ואינה כותבת מעליה.
     */
    _writeHeldDraft(entry){
      const storage = draftStorage();
      if (!storage || !entry || !entry.el) return false;
      const id = String(entry.el.dataset.noteId || '');
      if (!entry.draftKey) entry.draftKey = `${HELD_DRAFT_KEY_PREFIX}${id}:${randomDraftId()}`;
      const base = this._noteBase(entry);
      const local = this._localFields(entry);
      const titleInput = entry.el.querySelector('.sticky-note-title');
      const draft = {
        v: 1,
        ts: Date.now(),
        // הסדר בין טיוטות של לשוניות שונות (``_listHeldDrafts``): זמן ברזולוציה של תת-אלפית, מאותו ציר בכל לשונית
        // (``performance.timeOrigin`` + ``performance.now()``). ``ts`` נשאר לתוקף — באלפיות, וכמה טיוטות יכולות
        // להיכתב באותה אלפית.
        at: draftClock(),
        base: { content: base.content, title: base.title, updated_at: base.updated_at || null },
        local: { content: local.content, title: titleInput ? String(titleInput.value == null ? '' : titleInput.value) : local.title },
        // השמירות שעוד באוויר — ראו ``unconfirmedSnapshots``. שדה אופציונלי: טיוטה בלעדיו (שגרסה קודמת כתבה) נקראת כרגיל.
        unconfirmed: unconfirmedSnapshots(entry.unconfirmed),
      };
      try {
        storage.setItem(entry.draftKey, JSON.stringify(draft));
        // **מה שהטעינה הבאה תזהה כשמירות שלנו כשהיא תמצא את הטיוטה הזו** — אותו חישוב של ``evaluateHeldDraft``: השמירות
        // שבאוויר ועוד הטקסט שבה. ממנו ``_draftKnowsSave`` יודע אם הטיוטה, כפי שהיא שמורה, תזהה שמירה שאושרה אחר כך.
        entry.draftKnows = restoredUnconfirmed(draft);
        // **ואילו שדות הטיוטה עצמה משנה** — מה שבה מול הבסיס שלה. שדה שהיא לא שינתה הולך בטעינה הבאה אחרי מה שבשרת,
        // ולכן רק בשדה שהיא כן שינתה שמירה שהיא לא מכירה היא בעיה (``_draftKnowsSave``).
        entry.draftDirty = {
          content: asTextareaValue(draft.local.content) !== asTextareaValue(draft.base.content),
          title: canonicalTitleText(draft.local.title) !== canonicalTitleText(draft.base.title),
        };
        return true;
      } catch(err) {
        // אחסון מלא — הטיוטה לא נשמרה, ומה שהוקלד אובד אם העמוד ייסגר. נרשם, כי זה בדיוק מה שהמנגנון נועד למנוע.
        console.error('sticky note: could not keep the draft that was waiting for a decision', id, err);
        return false;
      }
    }

    /** הבחירה נעשתה (או שאין מה לאבד) — הטיוטה **של הרשומה הזו** יוצאת מהמאגר, ולא תוצג שוב בטעינה הבאה. */
    _removeHeldDraft(entry){
      if (!entry || !entry.draftKey) return;
      const key = entry.draftKey;
      entry.draftKey = null;
      // הסימון של טיוטת סגירה, ומה שהטיוטה מכירה, הולכים עם המפתח — ראו ``_onSaveConfirmed``.
      entry.closeDraft = false;
      entry.draftKnows = null;
      entry.draftDirty = null;
      const storage = draftStorage();
      if (!storage) return;
      try {
        storage.removeItem(key);
      } catch(err) {
        // בלי מחיקה הטיוטה תוצג שוב בטעינה הבאה, עם הרצועה — לא אובדן, אבל שאלה מיותרת. נרשם.
        console.warn('sticky note: removing a draft after the decision failed — it may be shown again', key, err);
      }
    }

    /**
     * **הטיוטות של הפתק שבאחסון, מהחדשה לישנה** — כל אחת ``{key, draft, raw}`` (``raw`` — המחרוזת כפי שנקראה). נקראות
     * ולא נמחקות. כמה לשוניות יכולות להשאיר כמה טיוטות לאותו פתק, וכל אחת היא טקסט שאולי אינו בשרת. טיוטה שהמבנה שלה
     * אינו מה שנכתב (אחסון של הדפדפן הוא קלט חיצוני — U3), או שישנה מ-``HELD_DRAFT_MAX_AGE_MS``, נמחקת.
     *
     * **הסדר מפורש, ולא סדר המנייה של הדפדפן:** לפי ``at`` (ובטיוטה ישנה בלעדיו — ``ts``), ובשוויון — לפי המפתח, כדי
     * שהבחירה תהיה זהה בכל טעינה ובכל לשונית.
     */
    _listHeldDrafts(id){
      const storage = draftStorage();
      if (!storage) return [];
      const exact = HELD_DRAFT_KEY_PREFIX + id;
      const keys = [];
      try {
        for (let i = 0; i < storage.length; i++) {
          const key = storage.key(i);
          if (typeof key === 'string' && (key === exact || key.startsWith(exact + ':'))) keys.push(key);
        }
      } catch(err) {
        console.warn('sticky note: listing kept drafts failed', id, err);
        return [];
      }
      const isText = (v) => typeof v === 'string';
      const found = [];
      for (const key of keys) {
        let raw = null;
        try { raw = storage.getItem(key); } catch(err) {
          console.warn('sticky note: reading a kept draft failed', key, err);
          continue;
        }
        if (raw === null || raw === undefined) continue;
        let draft = null;
        try { draft = JSON.parse(raw); } catch(_) { draft = null; }
        const ok = !!draft && typeof draft === 'object' && !Array.isArray(draft) && draft.v === 1
          && Number.isFinite(draft.ts)
          && !!draft.base && typeof draft.base === 'object' && isText(draft.base.content) && isText(draft.base.title)
          && (draft.base.updated_at === null || isText(draft.base.updated_at))
          && !!draft.local && typeof draft.local === 'object' && isText(draft.local.content) && isText(draft.local.title);
        const stale = ok && Date.now() - draft.ts > HELD_DRAFT_MAX_AGE_MS;
        if (!ok || stale) {
          console.warn(ok ? 'sticky note: a kept draft is too old to compare and was dropped'
                          : 'sticky note: a kept draft has an unexpected shape and was dropped', key);
          try { storage.removeItem(key); } catch(_) { /* תידחה שוב בטעינה הבאה — לא נשמרת ולא מוצגת */ }
          continue;
        }
        found.push({ key, draft, raw, order: Number.isFinite(draft.at) ? draft.at : draft.ts });
      }
      found.sort((a, b) => (b.order - a.order) || (a.key < b.key ? 1 : (a.key > b.key ? -1 : 0)));
      return found.map((f) => ({ key: f.key, draft: f.draft, raw: f.raw }));
    }

    /**
     * **טיוטה של הפתק שנמצאה באחסון מוצגת ברצועה בתוך הפתק, ומחכה להחלטה** (``entry.heldDraft``; הרצועה —
     * ``_renderHeldDraftNotice``). ``note`` הוא הפתק כמו שהשרת מחזיק אותו — או, בציור מהקאש, כמו שהקאש זוכר אותו.
     *
     * **הטיוטה אינה נכנסת לתיבה, ואינה נשמרת לבד** (הכרעת המשתמש, דצמבר 2026). עד אז השחזור הציב אותה בתיבה, וכשהשרת
     * לא השתנה מאז הבסיס שלה — שלח לשמירה את מה שהיה בתיבה באותו רגע, בלי לשאול. ב-3.12.2026 פתקים בלוח קיבלו גוף של
     * פתקים אחרים כחצי שנייה אחרי טעינה, בלי פעולה של המשתמש — ובעמוד שרק נטען ושלא הוקלד בו דבר, המסלול הזה היה
     * היחיד ששלח טקסט לשמירה. הטקסט הזר הגיע לתיבות מהדפדפן, שהחזיר להן ערכים של תיבות אחרות (``trackFieldValue``).
     * היום התיבה ממשיכה להציג את מה שהשרת מחזיק, נעולה לעריכה, והפתק אינו שולח כלום (``_isSaveHeld``) עד "שמור טיוטה"
     * או "ותר על הטיוטה" (``_saveHeldDraft``, ``_discardHeldDraft``).
     *
     * **ההכרעה רק מול מה שהשרת מחזיק עכשיו — לא מול הקאש.** הקאש ישן מהשרת בהגדרה, ולכן בציור מהקאש הטיוטה החדשה ביותר
     * מוצגת ומחכה (``fresh: false``; "שמור טיוטה" מושבת), והקריאה הטרייה הראשונה — הרשימה, הרענון בכניסה לעריכה או
     * הדגימה — מכריעה (``_reconcileUnderHeldDraft``, שקורא לכאן שוב). ``opts.fresh`` — למי שקורא שוב עם מה שכבר במסך.
     *
     * **מול קריאה טרייה, לכל טיוטה מהחדשה לישנה** (``evaluateHeldDraft``):
     *
     * - שמירה שלה הייתה משנה משהו בפתק — היא זו שמחכה. ``conflict`` אומר שהשדה הזה השתנה בשרת ממקום אחר מאז הבסיס שלה.
     * - השרת כבר מחזיק את מה שבה (שמירה שלנו שנחתה אחרי שהעמוד נסגר, או טיוטה ששווה לבסיס שלה) — אין על מה להחליט, והיא
     *   יוצאת מהאחסון. **חוץ מטיוטה ששמירה שהיא זכרה עוד יכולה לנחות** (``sendMayStillLand``, מול האסימון שבשרת): היא
     *   נשארת באחסון בלי רצועה, וטעינה מאוחרת תציג אותה אם השמירה ההיא נחתה — למשל שמירה שנכשלה ברשת, ואחריה המשתמש
     *   החזיר את הטקסט. טיוטה כזו אינה מסתירה טיוטה ישנה ממנה: הלולאה ממשיכה.
     *
     * הרשומה אינה לוקחת את הטיוטה למפתח משלה (``entry.draftKey`` נשאר של מה שהלשונית הזו כותבת): ההחלטה מוחקת את המפתח
     * שהוצג, ורק אם הוא עדיין מחזיק את מה שהוצג (``_dropStoredDraft``).
     */
    _restoreHeldDraft(entry, note, opts){
      if (!entry || !entry.el || !note || !isSavedNoteId(String(note.id))) return;
      const fresh = (opts && typeof opts.fresh === 'boolean') ? opts.fresh : !this._renderingFromCache;
      const shown = {
        content: String(note.content == null ? '' : note.content),
        title: canonicalTitleText(String(note.title == null ? '' : note.title)),
      };
      const token = (typeof note.updated_at === 'string' && note.updated_at) || null;
      let chosen = null;
      for (const found of this._listHeldDrafts(String(note.id))) {
        const verdict = evaluateHeldDraft(found.draft, note);
        if (!fresh || Object.keys(verdict.fields).length) { chosen = { found, verdict }; break; }
        if (!sendMayStillLand(restoredUnconfirmed(found.draft), token, shown)) this._dropStoredDraft(found);
      }
      if (!chosen) { this._releaseHeldDraft(entry); return; }
      const prev = entry.heldDraft;
      if (prev && prev.key === chosen.found.key && prev.raw === chosen.found.raw) {
        // אותה טיוטה שכבר מחכה — אותו אובייקט, כי שמירה שלה שבאוויר מחזיקה אותו (``_saveHeldDraft``).
        prev.fresh = prev.fresh || fresh;
        prev.fields = chosen.verdict.fields;
        prev.conflict = chosen.verdict.conflict;
      } else {
        entry.heldDraft = {
          key: chosen.found.key, raw: chosen.found.raw, draft: chosen.found.draft,
          fresh, fields: chosen.verdict.fields, conflict: chosen.verdict.conflict,
          saving: false, status: null,
        };
      }
      // **התיבה נעולה כל עוד הטיוטה מחכה**: מה שהיה מוקלד בה לא היה נשמר עד ההחלטה, וההחלטה הייתה מוחקת אותו —
      // "שמור טיוטה" מחליף את הגוף בטיוטה, ו"ותר על הטיוטה" מחזיר את התיבה לגרסה שבשרת. ``readOnly`` משקף את התכונה
      // ``readonly`` (``[Reflect] attribute boolean readOnly`` ב-``html_text_area_element.idl`` של Blink,
      // ``chromium/chromium@d110e6c0``). **הנעילה אינה ההגנה על מה שנשמר**: היא חוסמת הקלדה, לא קוד שכותב ל-``value``.
      // ההגנה היא ש"שמור טיוטה" אינו קורא את התיבה (``_saveHeldDraft``), ושהתיבה מוצבת מחדש בכניסה למצב וביציאה ממנו.
      const textarea = entry.el.querySelector('.sticky-note-content');
      if (textarea) textarea.readOnly = true;
      if (entry.titleEditing) this._setTitleEditing(entry.el, false);
      // **ובכניסה למצב — התיבה מוצבת שוב ממה שהשרת מחזיק.** ``_renderNote`` כבר הציב אותו, אבל ערך שהגיע לתיבה בין
      // ההצבה ההיא לנעילה, בלי ``input``, היה נשאר בה ומוצג כ"מה שבשרת". כשהטיוטה כבר חיכתה כאן, מי שקרא לכאן כבר
      // הציב (``_reconcileUnderHeldDraft``, ``_releaseHeldDraft``).
      if (!prev) this._applyRemoteFields(entry, note, { content: true, title: true }, {});
      this._renderHeldDraftNotice(entry);
    }

    /** האם הטיוטה שמחכה בפתק עדיין באחסון **כמו שהוצגה** — לשונית אחרת אולי כתבה מעליה, או כבר הכריעה עליה. */
    _heldDraftStillStored(held){
      const storage = draftStorage();
      if (!storage || !held) return false;
      try {
        return storage.getItem(held.key) === held.raw;
      } catch(err) {
        // קריאה שנכשלה אינה ראיה שהטיוטה לא השתנתה — הלחיצה אינה נשענת עליה (``_heldDraftChanged``).
        console.warn('sticky note: reading the kept draft before acting on it failed', held.key, err);
        return false;
      }
    }

    /**
     * מוחק טיוטה מהאחסון — **רק אם המפתח עדיין מחזיק את מה שנקרא** (``found.raw``): הלשונית שכתבה אותה יכולה להיות
     * פתוחה, ולכתוב תחת המפתח שלה גרסה חדשה יותר, והיא שלה ונשארת. מחזיר אם הטיוטה יצאה — לפי קריאה חוזרת של המפתח,
     * ולא לפי זה ש-``removeItem`` לא זרק (K11).
     */
    _dropStoredDraft(found){
      const storage = draftStorage();
      if (!storage || !found) return false;
      try {
        if (storage.getItem(found.key) !== found.raw) return false;
        storage.removeItem(found.key);
        return storage.getItem(found.key) === null;
      } catch(err) {
        // בלי מחיקה הטיוטה תוצג שוב, עם הרצועה — לא אובדן, אבל שאלה חוזרת. נרשם.
        console.warn('sticky note: removing a kept draft failed — it may be shown again', found.key, err);
        return false;
      }
    }

    /** הפתק כמו שהשרת מחזיק אותו לפי מה שידוע עכשיו — הבסיס והרשומה, בצורה של פתק מהשרת. */
    _serverSnapshot(entry){
      const base = this._noteBase(entry);
      const data = entry.data || {};
      return {
        id: String(entry.el.dataset.noteId),
        content: base.content,
        title: String(data.title == null ? '' : data.title),
        updated_at: base.updated_at || null,
        color: data.color,
      };
    }

    /**
     * **ההחלטה נעשתה, או שאין עוד טיוטה שמחכה** — הרצועה יורדת, התיבה נפתחת לעריכה, ומה שחיכה בתור (הזזה, גודל, צבע)
     * יוצא. **התיבה חוזרת קודם למה שהשרת מחזיק** (``_serverSnapshot``): בדרך כלל היא כבר שם, אבל טקסט שהגיע אליה בלי
     * ``input`` בזמן ההמתנה היה נשאר בה "שונה מהבסיס" — וההסתרה הבאה הייתה כותבת ממנו טיוטה חדשה, והרצועה הייתה חוזרת.
     */
    _releaseHeldDraft(entry){
      if (!entry || !entry.heldDraft) return;
      entry.heldDraft = null;
      const el = entry.el;
      this._applyRemoteFields(entry, this._serverSnapshot(entry), { content: true, title: true }, {});
      const textarea = el.querySelector('.sticky-note-content');
      if (textarea) textarea.readOnly = false;
      this._renderHeldDraftNotice(entry);
      const id = String(el.dataset.noteId);
      if (this._pending.has(id)) {
        this._saveDebounced();
        this._ensureBackgroundAutoFlush();
      }
    }

    /**
     * **קריאה מהשרת של פתק שטיוטה מחכה בו** (מ-``_reconcileServerNote`` — הרשימה, הדגימה, הרענון בכניסה לעריכה, והקריאה
     * שאחרי "שמור טיוטה"). התיבה היא של השרת ולא של המשתמש, ולכן הגרסה שהגיעה מוצגת בה תמיד, בלי התראה — גם מעל טקסט
     * שהגיע לתיבה בלי ``input``. ואז הטיוטה נבדקת מולה מחדש (``_restoreHeldDraft``): השרת מחזיק אותה — היא יוצאת והפתק
     * משתחרר; השתנה שם שדה שהיא משנה — הרצועה אומרת את זה.
     */
    _reconcileUnderHeldDraft(entry, server){
      this._applyRemoteColor(entry, server.color);
      this._applyRemoteFields(entry, server, { content: true, title: true }, {});
      const token = typeof server.updated_at === 'string' && server.updated_at ? server.updated_at : null;
      if (token) this._setNoteUpdatedAt(server.id, token);
      this._afterRemoteApplied();
      this._restoreHeldDraft(entry, server, { fresh: true });
      return 'applied';
    }

    /**
     * הטיוטה שהוצגה כבר אינה מה שבאחסון — לשונית אחרת כתבה מעליה, או הכריעה עליה. **הלחיצה אינה משמשת**: מה שבאחסון
     * עכשיו מוצג מחדש (או שאין עוד מה להציג), והמשתמש מחליט שוב על מה שהוא רואה.
     */
    _heldDraftChanged(entry){
      const wasFresh = entry.heldDraft.fresh;
      this._restoreHeldDraft(entry, this._serverSnapshot(entry), { fresh: wasFresh });
      if (!entry.heldDraft) return;
      entry.heldDraft.status = 'changed';
      this._renderHeldDraftNotice(entry);
    }

    /**
     * השרת ענה שהפתק אינו קיים (404 — מהדגימה, מהרענון בכניסה לעריכה או מהשמירה של הטיוטה): לשמירה אין לאן להגיע
     * (``_markServerGone``), ו"שמור טיוטה" מושבת. **הטיוטה נשארת עד שהמשתמש מוותר עליה** — הטקסט שבה מוצג ברצועה, ואפשר
     * להעתיק אותו. עד דצמבר 2026 היא נמחקה כאן לבד, כשהטקסט שלה עוד היה בתיבה.
     */
    _markHeldDraftGone(entry){
      if (!entry || !entry.el || !entry.heldDraft) return;
      entry.heldDraft.status = 'gone';
      entry.heldDraft.fresh = true;
      this._markServerGone(String(entry.el.dataset.noteId));
      this._renderHeldDraftNotice(entry);
    }

    // ── הרצועה "נמצאה טיוטה מקומית" ──────────────────────────────────
    //
    // יושבת בתוך הפתק, מתחת לכותרת, כמו "יש עדכון חדש לפתק", ובאותו עיצוב — **אבל במחלקות משלה** (``sticky-note-draft``,
    // ``sticky-note-draft-btn``): ההתראה ההיא נמצאת ומוסרת לפי ``.sticky-note-remote`` (``_showRemoteNotice``,
    // ``_clearRemoteNotice``), ומחלקה משותפת הייתה נותנת לה למצוא את הרצועה הזו ולהסיר אותה. בתוכה ההודעה,
    // **תצוגה של הטיוטה** (טקסט בלבד, ``textContent``), ושתי בחירות: "שמור טיוטה" ו"ותר על הטיוטה" (הנוסח — הכרעת המשתמש).
    // התצוגה היא ``div`` ולא שדה טופס: הדפדפן משחזר ערכים של שדות טופס, ולא של טקסט.

    /**
     * השורות שמתחת להודעה הקבועה — מה שמיוחד למצב של הטיוטה עכשיו. **מה שהשרת מחזיק נאמר רק אחרי שהוא נקרא**
     * (``held.fresh``): לפני כן הטיוטה נבדקה מול הקאש, שישן מהשרת בהגדרה, ו"הפתק השתנה בשרת" על סמך הקאש היה אומר למשתמש
     * דבר שאיש לא בדק.
     */
    _heldDraftStatusLines(held){
      const lines = [];
      if (held.status === 'gone') {
        lines.push('הפתק נמחק בשרת, ולכן אי אפשר לשמור בו את הטיוטה.');
        return lines;
      }
      if (held.status === 'changed') lines.push('הטיוטה שהוצגה השתנתה בינתיים. בדקו את הטיוטה שמוצגת עכשיו.');
      if (held.status === 'failed') lines.push('השמירה נכשלה, והטיוטה נשארה. אפשר לנסות שוב.');
      if (held.status === 'rejected') lines.push('השרת דחה את הטיוטה, והיא נשארה. אפשר לסמן ולהעתיק ממנה טקסט.');
      if (held.status === 'unverified') lines.push('הטיוטה נשלחה לשרת, ועוד לא התקבל אישור שהיא נשמרה.');
      if (held.status === 'kept') lines.push('מחיקת הטיוטה מהדפדפן נכשלה, והיא נשארה.');
      if (!held.fresh) {
        lines.push('בודק מה שמור בשרת…');
        return lines;
      }
      if (held.conflict) {
        lines.push((held.status === 'refused' ? 'הפתק השתנה בשרת, ולכן הטיוטה לא נשמרה.' : 'הפתק השתנה בשרת מאז שהטיוטה נכתבה.')
          + ' שמירת הטיוטה תחליף את הגרסה שמוצגת בפתק.');
      } else if (held.status === 'refused') {
        lines.push('הפתק השתנה בשרת, ולכן הטיוטה לא נשמרה. בדקו את הגרסה שמוצגת בפתק, ואז שמרו שוב.');
      }
      const has = (field) => Object.prototype.hasOwnProperty.call(held.fields, field);
      if (has('content') && !String(held.fields.content).trim()) lines.push('שמירת הטיוטה הריקה תמחק את תוכן הפתק.');
      if (held.saving) lines.push('שומר…');
      return lines;
    }

    /** בונה או מעדכן את הרצועה לפי ``entry.heldDraft`` — ומוריד אותה כשאין טיוטה שמחכה. */
    _renderHeldDraftNotice(entry){
      const el = entry.el;
      const held = entry.heldDraft;
      let bar = el.querySelector('.sticky-note-draft');
      if (!held) {
        if (bar && bar.remove) bar.remove();
        el.classList.remove('has-held-draft');
        return;
      }
      if (!bar) {
        bar = createEl('div', 'sticky-note-draft', { role: 'group', 'aria-label': 'טיוטה מקומית לפתק' });
        const text = createEl('div', 'sticky-note-draft-text');
        text.textContent = 'נמצאה טיוטה מקומית לפתק הזה. היא עדיין לא נשמרה בשרת.';
        const status = createEl('div', 'sticky-note-draft-status', { role: 'status', 'aria-live': 'polite' });
        // ``tabindex`` — אזור נגלל שאין בו פקד צריך להיות נגיש למקלדת.
        const preview = createEl('div', 'sticky-note-draft-preview', { tabindex: '0', role: 'region', 'aria-label': 'תוכן הטיוטה' });
        const actions = createEl('div', 'sticky-note-draft-actions');
        const save = createEl('button', 'sticky-note-draft-btn sticky-note-draft-save', { type: 'button' });
        save.textContent = 'שמור טיוטה';
        const discard = createEl('button', 'sticky-note-draft-btn sticky-note-draft-discard', { type: 'button' });
        discard.textContent = 'ותר על הטיוטה';
        // כמו בהתראה "יש עדכון חדש": הלחיצה אינה מעבירה פוקוס ואינה מתחילה גרירה.
        [save, discard].forEach((btn) => {
          btn.addEventListener('mousedown', (ev) => { ev.preventDefault(); ev.stopPropagation(); });
          btn.addEventListener('touchstart', (ev) => { ev.stopPropagation(); }, { passive: true });
        });
        save.addEventListener('click', (ev) => { ev.preventDefault(); ev.stopPropagation(); this._saveHeldDraft(el); });
        discard.addEventListener('click', (ev) => { ev.preventDefault(); ev.stopPropagation(); this._discardHeldDraft(el); });
        actions.appendChild(save);
        actions.appendChild(discard);
        bar.appendChild(text);
        bar.appendChild(status);
        bar.appendChild(preview);
        bar.appendChild(actions);
        const header = el.querySelector('.sticky-note-header');
        if (header && header.nextSibling) el.insertBefore(bar, header.nextSibling);
        else el.appendChild(bar);
        el.classList.add('has-held-draft');
      }
      const status = bar.querySelector('.sticky-note-draft-status');
      if (status) status.textContent = this._heldDraftStatusLines(held).join(' ');
      // **מה שמוצג הוא מה ש"שמור טיוטה" שולח** (``held.fields``). לפני הקריאה הטרייה עוד לא ידוע מה ישתנה, ואז מוצג הגוף.
      const has = (field) => Object.prototype.hasOwnProperty.call(held.fields, field);
      const preview = bar.querySelector('.sticky-note-draft-preview');
      if (preview) {
        preview.textContent = '';
        if (has('title')) {
          const titleLine = createEl('div', 'sticky-note-draft-title');
          const title = String(held.fields.title);
          titleLine.textContent = title.trim() ? `שם: ${title}` : 'שם: (ריק)';
          preview.appendChild(titleLine);
        }
        if (has('content') || !has('title')) {
          const content = has('content') ? String(held.fields.content) : String(held.draft.local.content);
          const body = createEl('div', 'sticky-note-draft-body');
          if (content.trim()) {
            body.textContent = content;
          } else {
            body.textContent = 'הטיוטה ריקה';
            body.classList.add('is-empty');
          }
          preview.appendChild(body);
        }
      }
      const save = bar.querySelector('.sticky-note-draft-save');
      const discard = bar.querySelector('.sticky-note-draft-discard');
      if (save) save.disabled = !!(held.saving || !held.fresh || held.status === 'gone' || !Object.keys(held.fields).length);
      if (discard) discard.disabled = !!held.saving;
    }

    /**
     * **"שמור טיוטה": לשרת נשלח בדיוק מה שהוצג** — ``held.fields``, מהאובייקט של הטיוטה לפי המפתח שלה (מזהה הפתק ומזהה
     * הטיוטה). **התיבה אינה נקראת**: עד דצמבר 2026 השחזור שלח את מה שהיה בתיבה ברגע השליחה, וטקסט שהגיע אליה בלי
     * ``input`` נשמר במקום הטיוטה.
     *
     * - **הטיוטה באחסון כבר אינה מה שהוצג** — היא מוצגת מחדש, והלחיצה אינה משמשת (``_heldDraftChanged``).
     * - **האסימון הוא של הגרסה שמוצגת בפתק** (הבסיס), והשרת דוחה ב-409 שמירה על גרסה שהשתנתה מאז. 409 אינו נשלח שוב
     *   לבד: הגרסה החדשה נקראת ומוצגת, הרצועה אומרת שהפתק השתנה, והמשתמש מחליט שוב מול מה שהוא רואה.
     * - **הטיוטה יוצאת מהאחסון רק על ראיה**: אחרי השליחה הפתק נקרא מהשרת (``_fetchServerNote``), ורק כשהקריאה מראה
     *   שהוא מחזיק את מה שבטיוטה — היא נמחקת והפתק משתחרר (``_reconcileUnderHeldDraft``). תשובת ``ok`` לבדה אינה
     *   הראיה (K11): היא אומרת שהבקשה התקבלה, לא מה הפתק מחזיק. שמירה שנכשלה, נדחתה, או שלא אומתה — משאירה את הטיוטה.
     *
     * הבקשה עוברת ב-``sendSaveRequest``, עם תקרת הזמן שלו ועם ההחלטה שלו על ``keepalive``; גם הקריאה שאחריה חסומה בזמן
     * (``_apiFetch``), ולכן ``held.saving`` — שמשבית את שני הכפתורים — נכבה תמיד, ב-``finally``.
     */
    async _saveHeldDraft(el){
      const entry = this._getEntry(el);
      const held = entry && entry.heldDraft;
      if (!held || held.saving || !held.fresh || held.status === 'gone') return;
      const id = String(el.dataset.noteId);
      if (!this._heldDraftStillStored(held)) { this._heldDraftChanged(entry); return; }
      const names = Object.keys(held.fields);
      if (!names.length) return;
      const payload = {};
      for (const field of names) payload[field] = held.fields[field];
      const token = this._noteBase(entry).updated_at;
      if (token) payload.prev_updated_at = token;
      const current = () => !this._destroyed && this.notes.get(id) === entry && entry.heldDraft === held;
      held.saving = true;
      held.status = null;
      this._renderHeldDraftNotice(entry);
      try {
        let outcome = 'failed';
        try {
          const { resp, json } = await sendSaveRequest(this._noteUrl(id), 'PUT', withContentB64(payload));
          const answer = (json && typeof json === 'object' && !Array.isArray(json)) ? json : null;
          if (resp.ok && answer && answer.ok === true) outcome = 'sent';
          else if (resp.status === 404) outcome = 'gone';
          else if (resp.status === 409 && !(answer && answer.error === 'duplicate_title')) outcome = 'refused';
          else if (resp.status === 409 || this._isPermanentFailure(resp.status)) outcome = 'rejected';
        } catch(err) {
          // כשל רשת או חריגת זמן — "לא ידוע": אולי השרת כתב. הקריאה שמתחת מכריעה.
          console.warn('sticky note: saving the kept draft failed', id, err);
        }
        if (!current()) return;
        // השרת נצפה עכשיו מהצד שלנו — קריאה שיצאה לפני השמירה מתארת אותו לפניה (``_nextReadSeq``).
        if (outcome === 'sent') this._markServerObserved(entry);
        if (outcome === 'gone') { this._markHeldDraftGone(entry); return; }
        if (outcome === 'rejected') { held.status = 'rejected'; return; }
        const res = await this._fetchServerNote(id);
        if (!current()) return;
        if (res.ok) {
          // נשלחה והקריאה הצליחה — מה שהשרת מחזיק מכריע, ואין מה להסביר. אחרת ההסבר נשאר ברצועה אם הטיוטה עדיין מחכה.
          held.status = outcome === 'sent' ? null : outcome;
          held.saving = false;
          this._reconcileServerNote(res.note, 'poll', res.seq);
          return;
        }
        if (res.status === 404) { this._markHeldDraftGone(entry); return; }
        console.warn('sticky note: reading the note after saving the kept draft failed — the draft stays', id, res.status);
        held.status = outcome === 'sent' ? 'unverified' : outcome;
      } finally {
        held.saving = false;
        if (current()) this._renderHeldDraftNotice(entry);
      }
    }

    /**
     * **"ותר על הטיוטה": נמחקת רק הטיוטה שהוצגה, ושום דבר לא נכתב לשרת.** אם מה שבאחסון כבר אינו מה שהוצג — הוא מוצג
     * מחדש, והלחיצה אינה משמשת. התיבה חוזרת למה שהשרת מחזיק (``_releaseHeldDraft``), ואם נשארה באחסון טיוטה אחרת של
     * הפתק שמחכה להחלטה — היא מוצגת עכשיו.
     */
    _discardHeldDraft(el){
      const entry = this._getEntry(el);
      const held = entry && entry.heldDraft;
      if (!held || held.saving) return;
      if (!this._heldDraftStillStored(held)) { this._heldDraftChanged(entry); return; }
      if (!this._dropStoredDraft(held)) {
        held.status = 'kept';
        this._renderHeldDraftNotice(entry);
        return;
      }
      const wasFresh = held.fresh;
      const gone = held.status === 'gone';
      this._releaseHeldDraft(entry);
      // פתק שהשרת ענה שאינו קיים — אין לטיוטה אחרת שלו לאן להישמר, והדגימה תוריד אותו מהמסך.
      if (!gone) this._restoreHeldDraft(entry, this._serverSnapshot(entry), { fresh: wasFresh });
    }

    /**
     * **מה שבמסך ושונה מהבסיס, כמטען לשמירה** — שדות העריכה בלבד (``_dirtyFields``), והשם כמו שהוא בתיבה. ריק כשהמסך
     * שווה לבסיס. הקורא היחיד: שמירה שלנו שנחתה בעמוד פתוח (``_sendScreenOverOwnSave``). **טיוטה מהאחסון אינה עוברת כאן**
     * — "שמור טיוטה" שולח את מה שהוצג ולא את מה שבתיבה (``_saveHeldDraft``).
     */
    _unsavedFragment(entry){
      const dirty = this._dirtyFields(entry);
      const local = this._localFields(entry);
      const titleInput = entry.el.querySelector('.sticky-note-title');
      const fragment = {};
      if (dirty.content) fragment.content = local.content;
      if (dirty.title) fragment.title = titleInput ? String(titleInput.value == null ? '' : titleInput.value) : local.title;
      return fragment;
    }

    /**
     * **שמירה ישנה שלנו נחתה, והפיוס יישר אליה את הבסיס — בעמוד שנשאר פתוח.** במסך אולי טקסט אחר — למשל מה שהמשתמש
     * החזיר אחרי שהשמירה ההיא נכשלה ברשת — ובשרת עכשיו השמירה ההיא. מה שבמסך נשלח מעליה, עם האסימון שהפיוס יישר. מסך
     * ששווה לבסיס — אין מה לשלוח. **בלי תנאים נוספים, בכוונה:** בפיוס שהגיע לכאן (``'adopted'``/``'same'``) ההתראה כבר
     * נוקתה, ופתק שטיוטה מחכה בו להחלטה אינו מגיע לכאן בכלל (``_reconcileUnderHeldDraft``), ולכן השמירות אינן מוחזקות;
     * ושמירה שכבר בתור או באוויר מתמזגת עם זו — התור שומר את החדש, ומטען שחוזר מכשל או מ-409 אינו דורס
     * אותו (``_restorePending``). עד נובמבר 2026 שום דבר לא שלח אותו עד העריכה הבאה או הטעינה הבאה, ובינתיים מכשירים
     * אחרים ראו את השמירה הישנה.
     */
    _sendScreenOverOwnSave(entry){
      const fragment = this._unsavedFragment(entry);
      // **בלי גוף שהשרת ידחה בוודאות** — ארוך מהתקרה (``contentOverCap``, אותה מדידה של השרת ושל המסגרת האדומה,
      // ``_checkContentLength``). השמירה נדחית כולה ב-``content_too_long``, ואיתה גם השדה שהתיישר. השליחה אינה מוגבלת לשדה
      // שהתיישר: כל מה שבמסך ושונה מהבסיס יוצא.
      if (Object.prototype.hasOwnProperty.call(fragment, 'content') && contentOverCap(fragment.content)) delete fragment.content;
      if (Object.keys(fragment).length) this._queueSave(entry.el, fragment);
    }

    /**
     * איפה נתלים הדיאלוגים של המנהל (צבע, תזכורת, שם לארכיון). בדרך כלל ב-``body``. אבל כשאלמנט שמכיל את הקונטיינר
     * נמצא במסך מלא (בתצוגת ה-HTML המשטח עצמו עובר למסך מלא, והפתקים איתו), הדפדפן מצייר רק אותו, ודיאלוג ב-``body``
     * נוצר מתחתיו: לא רואים אותו, ונגיעה במקומו פוגעת במסגרת. לכן הדיאלוג נתלה אז בתוך האלמנט שבמסך מלא. מסך מלא של
     * אלמנט שאינו מכיל את הקונטיינר מסתיר ממילא גם את הפתקים, אז שם אין מה לשנות.
     */
    _dialogHost(){
      const fs = document.fullscreenElement;
      return (fs && fs.contains(this.container)) ? fs : document.body;
    }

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
     * **הצבע נכתב כמזהה ומוצג כ-**\ ``hex``. ``_queueSave`` מקבל את
     * המזהה — זה מה שנשמר במסד — בעוד שהצביעה המיידית עוברת דרך
     * ``noteColorHex``. אין כאן שני מקורות: ה-``hex`` נגזר מהמזהה באותה
     * שורה.
     */
    _openColorModal(el){
      try {
        const existing = document.querySelector('.sticky-color-modal');
        if (existing) { try { existing.remove(); } catch(_) {} }
        const id = el && el.dataset ? el.dataset.noteId : '';
        if (!id) return;

        const modal = createEl('div', 'sticky-color-modal');
        const backdrop = createEl('div', 'sticky-color-backdrop');
        const card = createEl('div', 'sticky-color-card', {
          role: 'dialog', 'aria-modal': 'true', 'aria-label': 'בחירת צבע לפתק'
        });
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
          try { modal.remove(); } catch(_) {}
          try { document.removeEventListener('keydown', onKey, true); } catch(_) {}
          // המיקוד חוזר לכפתור שפתח — אחרת משתמש מקלדת נזרק לראש המסמך.
          try {
            const back = el.querySelector('.sticky-note-color');
            if (back && back.focus) back.focus();
          } catch(_) {}
        };
        const onKey = (ev) => { if (ev && ev.key === 'Escape') { try { ev.preventDefault(); } catch(_) {} close(); } };

        // **הצבע הנוכחי נקרא מהרשומה, לא מהאלמנט.** ``style.backgroundColor``
        // מוחזר מהדפדפן כ-``rgb(...)`` ולא כ-``hex``, כלומר השוואה מולו
        // הייתה נכשלת תמיד ואף עיגול לא היה מסומן. הרשומה מחזיקה את מה
        // שנשמר, וזו אותה שאלה שיש לה תשובה אחת.
        const entry = this._getEntry(el);
        const currentId = noteColorId(entry && entry.data ? entry.data.color : '');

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
            // כשכבה מעל (``_preparePaintThrow``). בחירה בצבע שכבר יש לפתק אינה מניעה כלום.
            const paint = colorId === currentId ? null : this._preparePaintThrow(el, modal, swatch, ev, spec.hex);
            this._applyNoteColor(el, colorId);
            close();
            if (paint) paint();
          });
          grid.appendChild(swatch);
        });

        backdrop.addEventListener('click', close);
        closeBtn.addEventListener('click', close);
        document.addEventListener('keydown', onKey, true);
        this._dialogHost().appendChild(modal);
        // מיקוד ראשוני על הצבע הפעיל, או על הראשון — כדי שניווט מקלדת
        // יתחיל בתוך המודאל ולא מאחוריו.
        try {
          const first = grid.querySelector('.sticky-color-swatch.is-active') || grid.querySelector('.sticky-color-swatch');
          if (first && first.focus) first.focus();
        } catch(_) {}
      } catch(err){ console.warn('open color modal failed', err); }
    }

    /**
     * מחיל צבע מהפלטה על פתק, וכותב אותו.
     *
     * **הצביעה מיידית והכתיבה מיד אחריה.** ``_queueSave`` לבדו ממתין
     * ל-``debounce``, והמשתמש סוגר את המודאל ומצפה שהצבע נשמר; לכן
     * ``_flushFor`` מיד אחריו, בדיוק כמו מתג המיזעור ושאר הפעולות
     * הבדידות בכותרת.
     */
    _applyNoteColor(el, colorId){
      // **רק צבע מהפלטה.** ``colorId`` מגיע מ-``data-color-id`` של עיגול
      // שנבנה כאן, ולכן הוא אמור להיות תקין תמיד — והבדיקה קיימת כדי
      // שקורא עתידי שיעביר ערך אחר יקבל אי-פעולה ולא ``undefined`` שנכתב
      // למסד ומגיע לשרת כצבע שאין לו גוון.
      if (!el || !Object.prototype.hasOwnProperty.call(NOTE_COLORS, colorId)) return;
      el.style.backgroundColor = noteColorHex(colorId);
      this._queueSave(el, { color: colorId });
      // ``_flushFor`` בלי ``await``, כמו במתג המיזעור: הכתיבה יוצאת מיד
      // ואינה ממתינה ל-``debounce``, אבל גם אינה עוצרת את הממשק.
      try { this._flushFor(el); } catch(_) {}
    }

    /**
     * **הכנה לזריקה של צבע שנבחר ב-🎨:** הצבע יוצא מהמשבצת שנלחצה, עף בקשת קצרה אל הפתק, נוחת, ומשם נמשך במכחול עד
     * הקצוות. המכחול הוא "נצבע מחדש" (``.fx-paint``) ממילון התנועה של המשתמש ב-Ck, והזריקה נוספה לפניו בפתק "צבע של פתק:
     * נזרק מהחלון ונמשך במכחול" — שם המשתמש ראה הדגמה ואישר את המראה, את המסלול ואת הזמנים (``MOTION.notePaint``). החלון
     * נפתח באמצע המסך והפתק במקום אחר, והתנועה מראה שהצבע שנבחר בחלון הוא זה שהגיע לפתק. המשמעות במילון: צבע שהמשתמש בחר
     * ברגע זה — ולכן רק הבורר קורא לכאן. צבע שהגיע ממכשיר אחר או מ-MCP (``_applyRemoteColor``) מתחלף בשקט.
     *
     * מחזיר פונקציה שמריצה את התנועה, ונקראת **אחרי** ``_applyNoteColor`` ו-``close`` — או ``null``, כשאין תנועה: בלי
     * ``AnimUtils``, כשביקשו פחות תנועה (``canAnimate``), בלי רשומה לפתק, כשהצבע הישן אינו אטום (צבע ``legacy`` עם שקיפות —
     * קנבס אטום מעליו היה מראה צבע שלא היה שם), או כשהצבע לא השתנה.
     *
     * **הכול נמדד כאן, לפני ששום דבר משתנה**, כי כל אחד מהם נעלם ברגע הבא:
     *
     * - **שני הצבעים מהפלטה, ולא מהמסך.** הישן — מהרשומה (``noteColorHex``, אותה פונקציה שצובעת את הפתק בכל מסלול), שמשתנה
     *   ב-``_applyNoteColor``; החדש — מהמשבצת. ``getComputedStyle`` אינו המקור, כי ``dark-mode.css`` שם ``transition`` של
     *   ``background-color`` על כל אלמנט בערכות הכהות (:doc:`/webapp/theming_and_css`, "מלכודת ספציפיות ב-transition"), ולאורך
     *   ה-``transition`` הוא מחזיר צבע ביניים. **תקלות שקטות שנמדדו כך:** החדש שנקרא מהמסך רגע אחרי ההחלפה יצא הישן,
     *   והתנועה לא רצה בכלל; והישן שנקרא מהמסך בבחירה שנייה מהירה יצא ביניים, והקנבס התחיל מגוון שלא היה על הפתק.
     * - **מאיפה הצבע יוצא:** מקום האצבע. לחיצת מקלדת (``detail`` 0) אין לה מקום, ולכן — מרכז המשבצת. המשבצת נמדדת כאן כי
     *   אחרי ``close`` היא כבר אינה בעמוד.
     * - **העתק של החלון,** שמתעמעם בשכבה של הזריקה. החלון האמיתי יורד מיד, כמו תמיד, ולכן ``.sticky-color-modal`` בעמוד
     *   פירושו שהחלון פתוח (``tests/sticky-notes-target.test.js`` דורש שהוא אינו שם אחרי הבחירה). ההעתק מקבל מחלקה משלו,
     *   ``.sticky-note-throw-window``, שנמצאת בבורר המקובץ של המעטפת ב-``sticky-notes.css``.
     *
     * **חריגה כאן אינה עוצרת את הבחירה.** ההכנה רצה לפני ``_applyNoteColor``, ולכן חריגה שהייתה עולה מהמאזין הייתה משאירה
     * את הפתק בצבע הישן — והתנועה היא קישוט, והצבע הוא המצב (אותו נימוק כמו ``_crumbleNote`` ב-``_sendNoteDelete``). לכן כל
     * חריגה נרשמת ומחזירה ``null``: בלי תנועה, ולא מצב של סיכון מסוים. ואם התנועה עצמה זורקת, הקנבס יורד — אחרת הוא היה
     * מסתיר את הצבע החדש, שכבר נשמר.
     */
    _preparePaintThrow(el, modal, swatch, ev, hex){
      const AU = window.AnimUtils;
      const t = AU && AU.MOTION ? AU.MOTION.notePaint : null;
      if (!t || typeof AU.canAnimate !== 'function' || !AU.canAnimate(el)) return null;
      try {
        const entry = this._getEntry(el);
        if (!entry || !entry.data) return null;
        const before = hexToRgb(noteColorHex(entry.data.color));
        const after = hexToRgb(hex);
        if (!before || !after || before.join() === after.join()) return null;
        const s = swatch.getBoundingClientRect();
        const finger = ev && ev.detail ? { x: ev.clientX, y: ev.clientY } : { x: s.left + s.width / 2, y: s.top + s.height / 2 };
        const ghost = modal.cloneNode(true);
        ghost.className = 'sticky-note-throw-window';
        return () => {
          try {
            this._throwPaint(el, t, before, after, finger, ghost);
          } catch (err) {
            console.warn('sticky note: the paint could not run; the colour is already set', err);
            this._removePaintCover(el);
          }
        };
      } catch (err) {
        console.warn('sticky note: the paint could not be prepared', err);
        return null;
      }
    }

    /**
     * **הזריקה:** ההעתק של החלון מתעמעם, טיפה בצבע החדש עפה בקשת מהאצבע אל הפתק — עם צל על "הרצפה" שמתרחק ממנה בשיא הקשת —
     * ובנחיתה המכחול מתחיל (``_coverForPaint``) והטיפה נבלעת. הפתק נמדד כאן, אחרי ``close``: ``close`` מחזיר את המיקוד
     * ל-🎨, וזה יכול לגלול את העמוד.
     *
     * - **נוחתים רק במקום שרואים.** האזור הגלוי של הפתק (``_fixedLayerClip``, כמו בהתפוררות — ``.board-surface`` גולל וחותך),
     *   והנקודה הקרובה לאצבע שרחוקה ``inset`` לפחות מהקצה שלו. באזור צר משני פעמים ``inset`` — באמצע, ולכן פתק ממוזער מקבל
     *   את הצבע באמצע הגובה שלו. פתק שאינו נראה כלל — בלי תנועה.
     * - **המכחול ממשיך את הזריקה.** צבע שנפל כמעט ישר למטה (הנחיתה קרובה לאצבע) הולך לצד הרחב, אל מרכז הפתק.
     * - **השכבה** (``.sticky-note-throw``) ב-``_dialogHost``, כמו ההתפוררות: במסך מלא של תצוגת ה-HTML הדפדפן מצייר רק את
     *   האלמנט שבמסך מלא. ``inert`` ו-``aria-hidden``, כי ההעתק של החלון מלא כפתורים.
     * - **הצבע של הטיפה מונפש ב-``fill`` של ה-``path`` עצמו.** כשהוא ירש ``currentColor`` מה-``svg``, בערכה כהה הטיפה עפה
     *   שחורה.
     * - **הקנבס והשכבה יורדים בכל מסלול.** מעוף שבוטל מתחיל את המכחול בכל זאת (שני הענפים של ``finished``). חריגה אחרי
     *   שהשכבה נוספה מורידה אותה וזורקת הלאה, אל ``_preparePaintThrow``, שמוריד את הקנבס — בלי זה העתק עמום של החלון היה
     *   נשאר על המסך. וחריגה בבליעה, אחרי הנחיתה, נרשמת ומורידה את השכבה, אחרי שהמכחול כבר התחיל.
     */
    _throwPaint(el, t, before, after, finger, ghost){
      const box = el.getBoundingClientRect();
      const view = this._fixedLayerClip(el);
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
      const x = to.x - box.left - el.clientLeft, y = to.y - box.top - el.clientTop;

      let dx = to.x - finger.x, dy = to.y - finger.y;
      if (Math.hypot(dx, dy) <= 40) { dx = el.clientWidth / 2 - x; dy = el.clientHeight / 2 - y; }
      const start = this._coverForPaint(el, t, before, after, x, y, dx, dy);
      const frames = throwFrames(finger, to, after, t);

      const layer = createEl('div', 'sticky-note-throw', { 'aria-hidden': 'true' });
      layer.inert = true;
      layer.appendChild(ghost);
      const shade = createEl('span', 'sticky-note-throw-shade');
      const dab = document.createElementNS(SVG_NS, 'svg');
      dab.setAttribute('class', 'sticky-note-throw-dab');
      dab.setAttribute('viewBox', '0 0 78 22');
      const shape = document.createElementNS(SVG_NS, 'path');
      // ראש עגול מימין (``x`` 62–78) וזנב שמתחדד שמאלה. ``transform-origin`` ב-CSS יושב על הראש.
      shape.setAttribute('d', 'M0 11.6C18 9.8 40 1.2 62 .4 72 0 78 4.8 78 11S72 21.8 63 21.6C50 21.2 45 16.6 33 15.8 20 15 10 13.2 0 11.6Z');
      dab.appendChild(shape);
      layer.appendChild(shade);
      layer.appendChild(dab);
      this._dialogHost().appendChild(layer);

      try {
        this._removeWhenDone(ghost, ghost.animate([{ opacity: 1 }, { opacity: 0 }], { duration: t.windowFade, fill: 'forwards' }));
        // ``fill`` רק על מה שבשכבה, שיוצאת כולה בסוף — הכלל השני של ``AnimUtils`` נשמר, כמו בהתפוררות.
        const timing = { duration: frames.duration, fill: 'both' };
        shade.animate(frames.ground, timing);
        shape.animate(frames.tint, timing);
        dab.animate(frames.flick, timing).finished.then(() => {
          // המכחול קודם, ולכן הקנבס יורד גם כשהבליעה נכשלת. הבליעה רצה כאן, אחרי ש-``try`` שלמטה כבר הסתיים: חריגה בה
          // הייתה דחייה שאיש אינו מטפל בה, והטיפה הייתה נשארת על המסך בנקודת הנחיתה (``fill: 'both'``).
          start();
          shade.remove();
          try {
            this._removeWhenDone(layer, dab.animate([{ opacity: 1 }, { opacity: 0 }],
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
     *   וכך גם צבע שהגיע ממכשיר אחר באמצע התנועה (``_applyRemoteColor``): הוא המצב עכשיו, והקנבס היה מסתיר אותו.
     *   ההמתנה היחידה היא לפריימים של הדפדפן, והסוף נגזר מהשעון (``now - t0``) ולא ממספר הפריימים: "requestAnimationFrame()
     *   calls are paused in most browsers when running in background tabs" (MDN, ``Window.requestAnimationFrame``), והקנבס
     *   נשאר בלשונית כזו עד שהיא חוזרת — ואז מכחול שכבר היה אמור להסתיים יורד בפריים הראשון. לשונית מוסתרת לא נבדקה כאן.
     */
    _coverForPaint(el, t, before, after, x, y, dx, dy){
      this._removePaintCover(el);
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
     * מוריד את הקנבס של המכחול מהפתק (``_coverForPaint``), והמכחול שלו נעצר בפריים הבא (``isConnected``). מי שצריך
     * את זה: קנבס חדש במקום הקודם, חריגה בזריקה, וצבע שהגיע ממקום אחר באמצע התנועה (``_applyRemoteColor``) —
     * בכל אחד מהם קנבס שנשאר היה מראה צבע שאינו הצבע של הפתק.
     */
    _removePaintCover(el){
      el.querySelectorAll(':scope > .sticky-note-paint').forEach((c) => c.remove());
    }

    // ---------------------------------------------------------------- תפריט ⋮

    /** לחיצה על ⋮: פותח את התפריט, או סוגר אותו כשהוא כבר פתוח. */
    _toggleNoteMenu(el){
      const entry = this._getEntry(el);
      if (!entry) return;
      if (entry.noteMenu) this._closeNoteMenu(el, { returnFocus: true });
      else this._openNoteMenu(el);
    }

    /**
     * פותח את תפריט ⋮: עמודה של כפתורי אייקון, אחד לכל פריט ב-``NOTE_MENU_ITEMS``.
     *
     * **ילד של הפתק, כמו רשימת "+N" של השרשורים** — זז איתו, נמחק איתו, וממוקם ``absolute``
     * ולכן אינו משנה את המלבן ש-``_notePayloadFromEl`` קורא ממנו את המיקום. הוא נושא
     * ``sticky-note-outside`` ומדליק את ``.is-unclipped`` (``_syncNoteClipping``), כי בפתק
     * ממוזער הוא יוצא מתחת לכותרת. ופתיחתו מעלה את הפתק לקדמת הערימה (``_raiseToFront``):
     * ה-``z-index`` של התפריט כלוא בתוך הפתק, ופתק שכן שמצויר אחריו היה מכסה אותו.
     *
     * **תפריט אחד לכל המנהל.** פתיחה כאן סוגרת תפריט פתוח בפתק אחר.
     */
    _openNoteMenu(el){
      const entry = this._getEntry(el);
      const button = el ? el.querySelector('.sticky-note-more') : null;
      if (!entry || !button || entry.noteMenu) return;
      this._closeNoteMenuElsewhere(el);
      const menu = createEl('div', 'sticky-note-menu sticky-note-outside', {
        role: 'menu', 'aria-label': 'פעולות נוספות לפתק'
      });
      const shown = [];
      NOTE_MENU_ITEMS.forEach((item) => {
        if (typeof item.available === 'function' && !item.available(this, el)) return;
        shown.push(item);
        // מתג (``checked``) — ``menuitemcheckbox`` עם ``aria-checked``; כל השאר ``menuitem``.
        const isToggle = typeof item.checked === 'function';
        const label = menuItemValue(item.label, this, el);
        const attrs = {
          type: 'button', role: isToggle ? 'menuitemcheckbox' : 'menuitem',
          title: label, 'aria-label': label, 'data-menu-item': item.id
        };
        if (isToggle) attrs['aria-checked'] = item.checked(this, el) ? 'true' : 'false';
        const btn = createEl('button', 'sticky-note-menu-item', attrs);
        if (item.iconFile) this._appendMenuIconFile(btn, item);
        else btn.textContent = menuItemValue(item.icon, this, el);
        btn.addEventListener('click', (ev) => {
          ev.stopPropagation(); ev.preventDefault();
          // **התפריט נסגר לפני הפעולה**, ובלי להחזיר פוקוס ל-⋮: הפעולה עשויה לפתוח משטח
          // משלה (חלון התזכורת), והפוקוס שייך לשם.
          this._closeNoteMenu(el);
          item.run(this, el);
        });
        menu.appendChild(btn);
      });
      // **מקשים בתפריט אינם מבעבעים**, כמו בתיבת החיפוש וברשימת "+N": יש מאזינים ברמת העמוד
      // (בדפדפן הריפו ``Escape`` סוגר חלוניות).
      menu.addEventListener('keydown', (ev) => this._onNoteMenuKey(el, ev));
      menu.addEventListener('keyup', (ev) => ev.stopPropagation());
      menu.addEventListener('keypress', (ev) => ev.stopPropagation());
      el.appendChild(menu);
      entry.noteMenu = { menu, button };
      button.setAttribute('aria-expanded', 'true');
      this._raiseToFront(el);
      this._syncNoteClipping(el);
      this._layoutNoteMenu(el);
      const first = menu.querySelector('.sticky-note-menu-item');
      // ``preventScroll``: מיקוד רגיל גולל כל אב כדי לחשוף את הכפתור (MDN,
      // ``HTMLElement.focus()``), כלומר מזיז את הלוח או את המסמך שמתחת לפתק.
      if (first) first.focus({ preventScroll: true });
      // אחרי שהתפריט מוצג: מה שנשאל מהשרת בכל פתיחה (``whenShown``) — הפריט כבר על המסך, ומתעדכן כשהתשובה מגיעה.
      shown.forEach((item) => { if (typeof item.whenShown === 'function') item.whenShown(this, el); });
    }

    /**
     * מעדכן במקום את האייקון ואת השם של פריט בתפריט ⋮ הפתוח של הפתק — אחרי שמצב שהם תלויים בו הגיע מהשרת
     * (``whenShown``). בלי תפריט פתוח אין מה לעדכן: הפתיחה הבאה בונה את הפריט מהמצב החדש.
     */
    _refreshOpenMenuItem(el, id){
      const entry = this._getEntry(el);
      const nm = entry && entry.noteMenu;
      const item = NOTE_MENU_ITEMS.find((i) => i.id === id);
      if (!nm || !item || item.iconFile) return;
      const btn = Array.prototype.slice.call(nm.menu.querySelectorAll('.sticky-note-menu-item'))
        .find((b) => b.getAttribute('data-menu-item') === id);
      if (!btn) return;
      const label = menuItemValue(item.label, this, el);
      btn.textContent = menuItemValue(item.icon, this, el);
      btn.setAttribute('title', label);
      btn.setAttribute('aria-label', label);
    }

    /**
     * אייקון של פריט מקובץ (``iconFile`` ב-``NOTE_MENU_ITEMS``): ``<img>`` עם ``alt`` ריק, כי השם
     * הנגיש כבר על הכפתור. בלי כתובת (``staticAssetUrl`` מחזיר ``null`` — העמוד לא טען את הקובץ הזה
     * מתגית עם ``src``) הכפתור נשאר בלי אייקון, ואזהרה אחת בקונסול אומרת למה; השם הנגיש וה-``title``
     * נשארים, והפריט עובד.
     */
    _appendMenuIconFile(btn, item){
      const src = staticAssetUrl(item.iconFile);
      if (!src) {
        if (!this._warnedNoIconUrl) {
          this._warnedNoIconUrl = true;
          console.warn('sticky notes: sticky-notes.js was not loaded from a <script src>; menu icon files cannot be resolved');
        }
        return;
      }
      btn.appendChild(createEl('img', 'sticky-note-menu-icon', { src, alt: '', draggable: 'false' }));
    }

    /** סוגר את תפריט ⋮. ``returnFocus`` מחזיר את הפוקוס ל-⋮ — למקלדת. */
    _closeNoteMenu(el, opts){
      const entry = this._getEntry(el);
      const nm = entry && entry.noteMenu;
      if (!nm) return;
      entry.noteMenu = null;
      nm.menu.remove();
      nm.button.setAttribute('aria-expanded', 'false');
      this._syncNoteClipping(el);
      if (opts && opts.returnFocus) nm.button.focus({ preventScroll: true });
    }

    /** סוגר תפריט ⋮ פתוח בכל פתק אחר של המנהל — תפריט אחד בכל פעם. */
    _closeNoteMenuElsewhere(el){
      for (const entry of this.notes.values()) {
        if (entry && entry.el !== el && entry.noteMenu) this._closeNoteMenu(entry.el);
      }
    }

    /** לחיצה מחוץ לתפריט, ומחוץ ל-⋮ שפתח אותו, סוגרת אותו — כמו כל תפריט. */
    _onDocumentPointerDownForNoteMenu(ev){
      const target = ev.target;
      for (const entry of this.notes.values()) {
        const nm = entry && entry.noteMenu;
        if (!nm) continue;
        if (target && (nm.menu.contains(target) || nm.button.contains(target))) continue;
        this._closeNoteMenu(entry.el);
      }
    }

    /**
     * המקלדת בתפריט: חיצים, ``Home`` ו-``End`` עוברים בין הפריטים; ``Escape`` סוגר ומחזיר
     * את הפוקוס ל-⋮; ``Tab`` סוגר ומחזיר אותו לשם **בלי** לבטל את ברירת המחדל — כך ``Tab``
     * ממשיך מ-⋮ לכפתור הבא, ולא מאלמנט שכבר ירד מה-DOM.
     */
    _onNoteMenuKey(el, ev){
      ev.stopPropagation();
      const entry = this._getEntry(el);
      const nm = entry && entry.noteMenu;
      if (!nm) return;
      if (ev.key === 'Escape') { ev.preventDefault(); this._closeNoteMenu(el, { returnFocus: true }); return; }
      if (ev.key === 'Tab') { this._closeNoteMenu(el, { returnFocus: true }); return; }
      const items = nm.menu.querySelectorAll('.sticky-note-menu-item');
      const list = Array.prototype.slice.call(items);
      if (!list.length) return;
      const at = list.indexOf(document.activeElement);
      let next = -1;
      if (ev.key === 'ArrowDown') next = (at + 1) % list.length;
      else if (ev.key === 'ArrowUp') next = at <= 0 ? list.length - 1 : at - 1;
      else if (ev.key === 'Home') next = 0;
      else if (ev.key === 'End') next = list.length - 1;
      if (next < 0) return;
      ev.preventDefault();
      list[next].focus({ preventScroll: true });
    }

    /**
     * **איפה התפריט יכול להיראות** — המלבן שהוא חייב להישאר בתוכו, בקואורדינטות החלון: אזור
     * התצוגה (``_viewportBox``, כמו כל מסלול הצפה), חותך עם כל אב שבאמת חותך את הפתק.
     *
     * **מי חותך — לפי הכלל של CSS, ולא לפי הנחה על הקונטיינר.** ``overflow`` שאינו
     * ``visible`` חותך את הצאצאים, חוץ מאלה שה-containing block שלהם הוא אב שלו או אזור
     * התצוגה (CSS 2.1, סעיף 11.1.1, ‏``https://www.w3.org/TR/CSS2/visufx.html``). לכן: פתק
     * ``fixed`` — מצב ``screen`` — נחתך רק במסך; ופתק ``absolute`` נחתך בידי ה-containing block
     * שלו ובידי כל אב שלו שחותך. את ה-containing block מחזיר ``offsetParent``: האב הקרוב שהוא
     * containing block לצאצאים ``absolute`` (CSSOM View, האלגוריתם של ``offsetParent``). והלולאה
     * נעצרת ב-body, שגם ``offsetParent`` עוצר בו. ``position`` נקרא מהאלמנט, כי
     * ``_applyPositionMode`` כותב אותו שם בעצמו.
     *
     * הגרסה הראשונה חתכה תמיד עם הקונטיינר, וזה נמדד כשגוי: על משטח שאינו חותך, תפריט של
     * פתק ממוזער התהפך כלפי מעלה למרות שמתחתיו היה מקום במסך — בניגוד להכרעה שהוא מתהפך רק
     * כשאין מקום. בלוח האמיתי המשטח כן חותך (``overflow: auto`` על ``.board-surface``), וכאן
     * זה נגזר מה-CSS ולא נקבע מראש.
     *
     * **אין כאן את הגולל הפנימי של דפדפן הריפו**, בשונה מ-``_visibleTopLeft``: שם השאלה היא
     * איפה המשתמש רואה את התוכן, וכאן — מה חותך את הפתק. הפתקים אינם צאצאים של הגולל.
     *
     * החיתוך עצמו — ``_clipBoxOf``, שגם ההתפוררות של פתק שנמחק נחתכת בו (``_crumbleNote``) — מאזור תצוגה אחר.
     */
    _noteMenuBounds(el){
      const vp = this._viewportBox();
      return this._clipBoxOf(el, { left: 0, top: 0, right: vp.width, bottom: vp.height });
    }

    /**
     * ``box`` — מלבן בקואורדינטות החלון — חתוך בכל אב שבאמת חותך את הפתק, לפי הכלל של CSS שב-``_noteMenuBounds``.
     * המלבן ההתחלתי הוא של מי שקורא: התפריט מתחיל מ-``_viewportBox``, והשכבות ``fixed`` שמציירות מעל הפתק — מאזור
     * התצוגה של הפריסה (``_fixedLayerClip``). ``box`` משתנה במקום, ומוחזר.
     */
    _clipBoxOf(el, box){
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
     * נמדד (ולא ``visualViewport``, שקטן ממנו בזום), חתוך בכל אב שחותך את הפתק (``_clipBoxOf``). שתי שכבות כאלה: ההתפוררות
     * של פתק שנמחק (``_crumbleNote``) והזריקה של צבע שנבחר (``_throwPaint``). מקום אחד, כי זו שאלה אחת: שכבה שהייתה נחתכת
     * אחרת מהשנייה הייתה מקפיצה חלק אחר של הפתק מעל סרגל הלוח.
     */
    _fixedLayerClip(el){
      const html = document.documentElement;
      return this._clipBoxOf(el, { left: 0, top: 0, right: html.clientWidth, bottom: html.clientHeight });
    }

    /**
     * מיקום תפריט ⋮ — **נפתח כלפי מטה, אל תוך הפתק, ומתהפך כלפי מעלה רק כשאין מקום** (הכרעה
     * של המשתמש). ובכל מקרה **מצמצמים גודל לפני שמזיזים** (H7), כמו ``_layoutThreadPopup``:
     * (1) רוחב לכל היותר המלבן שמותר פחות השוליים; (2) כיוון — למטה, ולמעלה רק כשהתפריט אינו
     * נכנס מתחת ל-⋮ ומעליו יש יותר מקום; (3) גובה לכל היותר המקום בכיוון שנבחר, והפריטים
     * נגללים; (4) אופקית — ממורכז מתחת ל-⋮, ואז אל תוך המלבן.
     *
     * **החשבון הוא הפרש בין מלבנים שנמדדו** (``getBoundingClientRect``), ולכן נכון ב-RTL
     * וב-LTR כאחד: ``left`` ו-``top`` נמדדים מקצה הריפוד של הפתק — משם ``absolute`` מתחיל —
     * ושום דבר כאן אינו מניח באיזה צד מתחילה השורה. הגבולות: ``_noteMenuBounds``.
     */
    _layoutNoteMenu(el){
      const entry = this._getEntry(el);
      const nm = entry && entry.noteMenu;
      if (!nm || !nm.menu.isConnected) return;
      const { menu, button } = nm;
      menu.style.width = '';
      menu.style.maxHeight = '';
      menu.style.top = '0px';
      menu.style.left = '0px';
      const bounds = this._noteMenuBounds(el);
      const gap = NOTE_EDGE_GAP;
      const b = button.getBoundingClientRect();
      const n = el.getBoundingClientRect();
      const originX = n.left + (el.clientLeft || 0);
      const originY = n.top + (el.clientTop || 0);
      let rect = menu.getBoundingClientRect();
      // (1) הגודל קודם.
      const maxWidth = bounds.right - bounds.left - 2 * gap;
      if (rect.width > maxWidth) {
        menu.style.width = Math.max(0, maxWidth) + 'px';
        rect = menu.getBoundingClientRect();
      }
      // (2) הכיוון.
      const roomBelow = (bounds.bottom - gap) - (b.bottom + NOTE_MENU_OFFSET);
      const roomAbove = (b.top - NOTE_MENU_OFFSET) - (bounds.top + gap);
      const up = rect.height > roomBelow && roomAbove > roomBelow;
      // (3) הגובה, בכיוון שנבחר.
      const room = up ? roomAbove : roomBelow;
      if (rect.height > room) {
        menu.style.maxHeight = Math.max(0, Math.floor(room)) + 'px';
        rect = menu.getBoundingClientRect();
      }
      const top = up ? (b.top - NOTE_MENU_OFFSET - rect.height) : (b.bottom + NOTE_MENU_OFFSET);
      // (4) ואופקית.
      const centered = b.left + b.width / 2 - rect.width / 2;
      const left = Math.min(Math.max(centered, bounds.left + gap), bounds.right - gap - rect.width);
      menu.style.top = Math.round(top - originY) + 'px';
      menu.style.left = Math.round(left - originX) + 'px';
      menu.classList.toggle('is-above', up);
    }

    /** תפריט פתוח בפתק כלשהו — ממקמים מחדש (גלילה, שינוי גודל חלון). */
    _relayoutOpenNoteMenus(){
      for (const entry of this.notes.values()) {
        if (entry && entry.noteMenu) this._layoutNoteMenu(entry.el);
      }
    }

    // ---------------------------------------------------------------- כלי MD

    /**
     * הכפתורים של החלונית, בסדר הרשת: קישור ובלוק מתקפל, ואחריהם אלרט לכל מפתח ב-
     * ``ADMONITION_TITLES``, בסדר שבו הם כתובים שם. בלי הקובץ (התבנית לא טענה אותו, ובדיקת החיווט
     * דורשת שכן) נשארים שני הראשונים: התצוגה של הפתק ממילא לא הייתה מזהה אלרט בעמוד כזה.
     *
     * ``details`` מדולג גם אם ייכנס אי-פעם למפה — הוא כבר הכפתור השני, וכפתור כפול היה מזריק אותו
     * בשני מסלולים (אותה הכרעה כמו ב-``_containerSpec``, שמטפל בו לפני המפה).
     */
    _mdTools(){
      const tools = [MD_TOOL_LINK, MD_TOOL_DETAILS];
      const titles = window.ADMONITION_TITLES;
      if (!titles || typeof titles !== 'object') return tools;
      Object.keys(titles).forEach((type) => {
        const label = titles[type];
        if (type === MD_DETAILS_TYPE || !MD_TOOL_ALERT_TYPE_RE.test(type)) return;
        if (typeof label !== 'string' || !label) return;
        tools.push(mdAlertTool(type, label));
      });
      return tools;
    }

    /**
     * **איפה הסמן היה, לפי ה-textarea עצמו.** טקסט נשאר בבחירה או במיקום סמן "תמיד (גם באלמנט שאינו
     * מרונדר)", וכתיבה של ערך אחר מהקוד מזיזה את הסמן לסוף (HTML Standard, ‏``textFieldSelection``
     * ו-``dom-textarea-value``). לכן אחרי הלחיצה על ⋮ הדפדפן עדיין מחזיק את מה שהמשתמש השאיר, גם
     * כשהפתק עבר לתצוגה וה-textarea מוסתר; ובפתק שלא נגעו בו, או שתוכנו הוחלף מהקוד, הסמן בסוף —
     * בדיוק ברירת המחדל שנדרשה. נמדד בכרומיום, בעכבר ובמגע, בחמשת המסלולים האלה. אין כאן עותק משלנו
     * של המצב הזה.
     *
     * טווח שאינו תקין — לא מספר שלם, הפוך, או מחוץ לטקסט — הופך לסוף התוכן.
     */
    _mdToolRange(value, start, end){
      const len = value.length;
      const ok = Number.isInteger(start) && Number.isInteger(end) && start >= 0 && start <= end && end <= len;
      return ok ? { start, end } : { start: len, end: len };
    }

    /** האם הכלי מקבל את הטקסט המסומן. קישור הוא בתוך שורה, ולכן טקסט מסומן שחוצה שורות — לא (הכרעה של המשתמש). */
    _mdToolAccepts(tool, selected){
      return !(tool.inline && selected.indexOf('\n') !== -1);
    }

    /**
     * **ההזרקה עצמה — טהורה, בלי DOM**, ולכן נבדקת ישירות. מחזירה ``{ value, selStart, selEnd }`` —
     * הטקסט החדש ומה שמסומן אחריו — או ``null`` כשהכלי אינו מקבל את הטקסט המסומן (``_mdToolAccepts``):
     * אז לא מוזרק כלום.
     *
     * הטקסט המסומן נכנס למשבצת ``fromSelection`` במקום ה-placeholder. בלוק עומד בשורות משלו: אם לפניו
     * יש טקסט באותה שורה נוספת לפניו ירידת שורה, ואם אחריו יש טקסט באותה שורה — גם אחריו. קישור
     * נשאר בתוך השורה.
     *
     * ההיסטים הם ביחידות של ``String``, כמו ``selectionStart`` (UTF-16), ולכן אין כאן המרה.
     */
    _mdToolInsertion(value, start, end, tool){
      const text = String(value == null ? '' : value);
      const range = this._mdToolRange(text, start, end);
      const selected = text.slice(range.start, range.end);
      if (!this._mdToolAccepts(tool, selected)) return null;
      const before = text.slice(0, range.start);
      const after = text.slice(range.end);
      let out = before;
      if (tool.block && before && !before.endsWith('\n')) out += '\n';
      let selStart = out.length;
      let selEnd = out.length;
      for (const part of tool.parts) {
        if (typeof part === 'string') { out += part; continue; }
        const filled = part.slot === tool.fromSelection && selected !== '';
        const at = out.length;
        out += filled ? selected : part.placeholder;
        if (part.slot === tool.selectAfter) {
          // טקסט שהמשתמש סימן כבר מילא את המשבצת, ואין בה מה לסמן — הסמן נעמד בסופה.
          selStart = filled ? out.length : at;
          selEnd = out.length;
        }
      }
      if (tool.block && after && !after.startsWith('\n')) out += '\n';
      out += after;
      return { value: out, selStart, selEnd };
    }

    /**
     * פותח את החלונית "כלי MD": רשת של כפתורים, כל אחד עם אייקון ותווית בעברית מתחתיו. התווית חובה
     * ולא רק ``title`` — בטאבלט אין ריחוף שיציג אותו.
     *
     * **לא מודאל — בלי רקע ובלי טשטוש**, בשונה מחלון התזכורת ומבורר הצבע: בזמן ההזרקה רואים את הפתק,
     * איפה הסמן ומה כבר כתוב. לכן ``role="dialog"`` בלי ``aria-modal``.
     *
     * **ילד של הפתק, כמו תפריט ⋮** — זז איתו, נמחק איתו, ואינו משנה את המלבן שממנו המיקום נשמר.
     * לכן גם אותם שני צעדים: ``_raiseToFront``, כי ה-``z-index`` שלו כלוא בתוך הפתק, ו-
     * ``_syncNoteClipping``, כי הוא יושב מחוץ לפתק. וחלונית אחת לכל המנהל.
     *
     * כפתור שהכלי שלו אינו מקבל את הטקסט המסומן (קישור, כשהבחירה חוצה שורות) מושבת, ולא נראה זמין
     * בלי לעשות דבר. המיקוד נכנס לכפתור הראשון שאינו מושבת, כמו בבורר הצבע.
     */
    _openMdTools(el){
      const entry = this._getEntry(el);
      const textarea = el ? el.querySelector('.sticky-note-content') : null;
      if (!entry || !textarea || entry.mdTools) return;
      // הכלים מזריקים לתוך התוכן — זו כניסה לעריכה, ולכן אותו רענון (``_refreshBeforeEdit``). אם התוכן
      // מתחלף לפני הבחירה, הסימון שבתיבה ממופה לטקסט החדש (``_applyRemoteFields``), וההזרקה קוראת אותו
      // רק ברגע הלחיצה (``_applyMdTool``).
      this._refreshBeforeEdit(el);
      this._closeMdToolsElsewhere(el);
      const value = String(textarea.value == null ? '' : textarea.value);
      const range = this._mdToolRange(value, textarea.selectionStart, textarea.selectionEnd);
      const selected = value.slice(range.start, range.end);
      const panel = createEl('div', 'sticky-md-tools sticky-note-outside', { role: 'dialog', 'aria-label': 'כלי MD' });
      const grid = createEl('div', 'sticky-md-tools-grid');
      const buttons = [];
      this._mdTools().forEach((tool) => {
        // קישור ובלוק מתקפל — מבנה, ולא אלרט: ``is-structure`` מפריד אותם בעין מהאלרטים שאחריהם.
        const btn = createEl('button', tool.alertType ? 'sticky-md-tool' : 'sticky-md-tool is-structure', {
          type: 'button', 'data-md-tool': tool.id
        });
        const icon = createEl('span', 'sticky-md-tool-icon', { 'aria-hidden': 'true' });
        if (tool.alertType) this._appendAlertIcon(icon, tool.alertType);
        else icon.appendChild(buildStrokeIcon(tool.iconShapes));
        const label = createEl('span', 'sticky-md-tool-label');
        label.textContent = tool.label;
        btn.appendChild(icon);
        btn.appendChild(label);
        if (!this._mdToolAccepts(tool, selected)) {
          btn.disabled = true;
          btn.setAttribute('title', 'הטקסט המסומן חוצה שורות, וקישור הוא בתוך שורה אחת');
        }
        btn.addEventListener('click', (ev) => {
          ev.stopPropagation(); ev.preventDefault();
          // **החלונית נסגרת לפני ההזרקה**, ובלי להחזיר פוקוס ל-⋮: הפוקוס עובר ל-textarea, אל הטקסט
          // שמסומן למילוי. הכול באותה לחיצה, בלי השהיה — מיקוד מתוך הלחיצה הוא מה שפותח את המקלדת
          // במכשיר מגע.
          this._closeMdTools(el);
          this._applyMdTool(el, tool);
        });
        grid.appendChild(btn);
        buttons.push(btn);
      });
      panel.appendChild(grid);
      // **מקשים בחלונית אינם מבעבעים**, כמו בתפריט ⋮: בדפדפן הריפו ``Escape`` ברמת העמוד סוגר חלוניות.
      panel.addEventListener('keydown', (ev) => this._onMdToolsKey(el, ev));
      panel.addEventListener('keyup', (ev) => ev.stopPropagation());
      panel.addEventListener('keypress', (ev) => ev.stopPropagation());
      el.appendChild(panel);
      entry.mdTools = { panel };
      this._raiseToFront(el);
      this._syncNoteClipping(el);
      this._layoutMdTools(el);
      const first = buttons.find((b) => !b.disabled);
      // ``preventScroll`` — מאותה סיבה כמו בתפריט ⋮: מיקוד רגיל גולל כל אב כדי לחשוף את הכפתור.
      if (first) first.focus({ preventScroll: true });
    }

    /** סוגר את החלונית. ``returnFocus`` מחזיר את הפוקוס ל-⋮ — הפריט שפתח אותה כבר ירד מה-DOM עם התפריט. */
    _closeMdTools(el, opts){
      const entry = this._getEntry(el);
      const st = entry && entry.mdTools;
      if (!st) return;
      entry.mdTools = null;
      st.panel.remove();
      this._syncNoteClipping(el);
      if (opts && opts.returnFocus) {
        const back = el.querySelector('.sticky-note-more');
        if (back) back.focus({ preventScroll: true });
      }
    }

    /** סוגר חלונית פתוחה בכל פתק אחר של המנהל — חלונית אחת בכל פעם. */
    _closeMdToolsElsewhere(el){
      for (const entry of this.notes.values()) {
        if (entry && entry.el !== el && entry.mdTools) this._closeMdTools(entry.el);
      }
    }

    /** לחיצה מחוץ לחלונית סוגרת אותה — ``pointerdown`` על ``document`` בשלב הלכידה, כמו תפריט ⋮. */
    _onDocumentPointerDownForMdTools(ev){
      const target = ev.target;
      for (const entry of this.notes.values()) {
        const st = entry && entry.mdTools;
        if (!st) continue;
        if (target && st.panel.contains(target)) continue;
        this._closeMdTools(entry.el);
      }
    }

    /**
     * המקלדת בחלונית: ``Escape`` סוגר ומחזיר את הפוקוס ל-⋮. ``Tab`` עובר בין הכפתורים כרגיל, וכשהוא
     * יוצא מהם — ``Tab`` מהאחרון או ``Shift+Tab`` מהראשון — החלונית נסגרת והפוקוס עובר ל-⋮ **בלי**
     * לבטל את ברירת המחדל, כמו בתפריט: המעבר ממשיך מ-⋮, ולא מאלמנט שכבר ירד מה-DOM.
     */
    _onMdToolsKey(el, ev){
      ev.stopPropagation();
      const entry = this._getEntry(el);
      const st = entry && entry.mdTools;
      if (!st) return;
      if (ev.key === 'Escape') { ev.preventDefault(); this._closeMdTools(el, { returnFocus: true }); return; }
      if (ev.key !== 'Tab') return;
      const enabled = Array.prototype.slice.call(st.panel.querySelectorAll('.sticky-md-tool')).filter((b) => !b.disabled);
      const at = enabled.indexOf(document.activeElement);
      const leaving = ev.shiftKey ? at <= 0 : at === enabled.length - 1;
      if (leaving) this._closeMdTools(el, { returnFocus: true });
    }

    /**
     * **מיקום החלונית — כך שלא תסתיר את הפתק** (הכרעה של המשתמש): מעל הפתק, אם היא נכנסת שם; אחרת
     * בצד שבו היא נכנסת ויש בו הכי הרבה שטח פנוי — שמאל, ימין או מתחת; ורק כשאין מקום באף צד — על
     * הפתק עצמו, וכשצריך עם גלילה פנימית. "נכנסת" פירושו בלי גלילה ובלי לחרוג מהמלבן.
     *
     * **המלבן הוא מה שחותך בפועל** — ``_noteMenuBounds``, אותה תשובה שתפריט ⋮ מקבל: אזור התצוגה, חותך
     * עם כל אב שבאמת חותך את הפתק (``.board-surface``, ``#code-viewer-container``).
     *
     * **מצמצמים לפני שמזיזים (H7).** בכל צד הרוחב מוגבל קודם למקום שיש בו, והרשת נשברת לפחות עמודות
     * בעצמה (``auto-fill`` ב-CSS, שם גם יושב המספר המרבי של העמודות); רק אז נמדד הגובה, ורק אז נקבע
     * המיקום. החשבון כולו הפרש בין מלבנים שנמדדו, ולכן נכון ב-RTL וב-LTR כאחד, ו-``left``/``top``
     * נכתבים פיזיים בכוונה — כמו בתפריט, ומאותה סיבה (ההערה ב-``sticky-notes.css``).
     *
     * **חישוב לפני הציור הראשון, ולא חיישן** — אותו נימוק כמו בתפריט: הודעה של ``IntersectionObserver``
     * מגיעה אחרי עדכון הרינדור, והחלונית הייתה נפתחת במקום אחד וקופצת לאחר. היא ממוקמת מחדש בכל
     * גלילה ובשינוי גודל החלון, באותו פריים של התפריט והשרשורים.
     */
    _layoutMdTools(el){
      const entry = this._getEntry(el);
      const st = entry && entry.mdTools;
      if (!st || !st.panel.isConnected) return;
      const { panel } = st;
      panel.style.width = '';
      panel.style.maxHeight = '';
      panel.style.top = '0px';
      panel.style.left = '0px';
      const bounds = this._noteMenuBounds(el);
      const gap = NOTE_EDGE_GAP;
      const off = NOTE_MENU_OFFSET;
      const n = el.getBoundingClientRect();
      const originX = n.left + (el.clientLeft || 0);
      const originY = n.top + (el.clientTop || 0);
      // הרוחב הטבעי — מה שה-CSS קובע (``width`` מפורש, ולכן אינו תלוי ברוחב הפתק שהחלונית יושבת בו).
      const naturalWidth = panel.getBoundingClientRect().width;
      const inner = { left: bounds.left + gap, top: bounds.top + gap, right: bounds.right - gap, bottom: bounds.bottom - gap };
      const rooms = {
        above: { w: inner.right - inner.left, h: (n.top - off) - inner.top },
        left: { w: (n.left - off) - inner.left, h: inner.bottom - inner.top },
        right: { w: inner.right - (n.right + off), h: inner.bottom - inner.top },
        below: { w: inner.right - inner.left, h: inner.bottom - (n.bottom + off) },
      };
      // חצי פיקסל של סובלנות: הרוחב שנכתב הוא מספר עשרוני, והמדידה חוזרת עם עיגול משלה.
      const SLACK = 0.5;
      const fitIn = (room) => {
        if (!(room.w > 0) || !(room.h > 0)) return null;
        const width = Math.min(naturalWidth, room.w);
        panel.style.width = width + 'px';
        const r = panel.getBoundingClientRect();
        // ``scrollWidth`` גדול מ-``clientWidth``: גם עמודה אחת לא נכנסה ברוחב הזה, והרשת גולשת הצידה.
        if (panel.scrollWidth > panel.clientWidth || r.width > room.w + SLACK || r.height > room.h + SLACK) return null;
        return { width, w: r.width, h: r.height };
      };
      let side = null;
      let fit = fitIn(rooms.above);
      if (fit) side = 'above';
      else {
        let best = -1;
        ['left', 'right', 'below'].forEach((name) => {
          const f = fitIn(rooms[name]);
          const area = rooms[name].w * rooms[name].h;
          if (f && area > best) { best = area; side = name; fit = f; }
        });
      }
      let top;
      let left;
      if (side) {
        panel.style.width = fit.width + 'px';
        const centeredX = clamp(n.left + n.width / 2 - fit.w / 2, inner.left, inner.right - fit.w);
        const alignedY = clamp(n.top, inner.top, inner.bottom - fit.h);
        if (side === 'above') { top = n.top - off - fit.h; left = centeredX; }
        else if (side === 'below') { top = n.bottom + off; left = centeredX; }
        else if (side === 'left') { top = alignedY; left = n.left - off - fit.w; }
        else { top = alignedY; left = n.right + off; }
      } else {
        // אין מקום באף צד — על הפתק עצמו. הגודל קודם, ורק אחריו המיקום.
        panel.style.width = Math.max(0, Math.min(naturalWidth, inner.right - inner.left)) + 'px';
        let r = panel.getBoundingClientRect();
        const maxH = Math.max(0, inner.bottom - inner.top);
        if (r.height > maxH) {
          panel.style.maxHeight = Math.floor(maxH) + 'px';
          r = panel.getBoundingClientRect();
        }
        top = clamp(n.top, inner.top, inner.bottom - r.height);
        left = clamp(n.left + n.width / 2 - r.width / 2, inner.left, inner.right - r.width);
      }
      panel.style.top = Math.round(top - originY) + 'px';
      panel.style.left = Math.round(left - originX) + 'px';
    }

    /** חלונית פתוחה בפתק כלשהו — ממקמים מחדש (גלילה, שינוי גודל חלון). */
    _relayoutOpenMdTools(){
      for (const entry of this.notes.values()) {
        if (entry && entry.mdTools) this._layoutMdTools(entry.el);
      }
    }

    /**
     * מזריק את התבנית של הכלי לתוכן הפתק, במקום שבו הסמן היה, ומסמן את מה שצריך למלא — ``https://``
     * בקישור, ``כותרת`` בבלוק מתקפל, ``תוכן ההתראה`` באלרט. מחזיר האם הוזרק משהו.
     *
     * כתיבה תכנותית ל-textarea אינה משדרת ``input``, ולכן הרישום לביטול, בדיקת האורך והשמירה עוברים
     * ב-``_commitProgrammaticEdit`` — המסלול של כל כתיבה תכנותית. המיקוד והסימון ב-``_enterEditAt``,
     * שמציג את ה-textarea לפני המיקוד: בפתק שהציג את התצוגה המרונדרת הוא מוסתר, ואי אפשר למקד אלמנט
     * מוסתר.
     */
    _applyMdTool(el, tool){
      const textarea = el.querySelector('.sticky-note-content');
      // תיבה נעולה (טיוטה מחכה להחלטה — ``_restoreHeldDraft``) אינה נערכת גם מהקוד.
      if (!textarea || textarea.readOnly) return false;
      const before = String(textarea.value == null ? '' : textarea.value);
      const result = this._mdToolInsertion(before, textarea.selectionStart, textarea.selectionEnd, tool);
      if (!result) return false;
      textarea.value = result.value;
      this._commitProgrammaticEdit(el, textarea, before);
      this._enterEditAt(el, result.selStart, result.selEnd);
      return true;
    }

    _openReminderModal(el){
      try {
        // **המיקוד נכנס לחלון, על כפתור הקיצור הראשון** — כמו בבורר הצבע, שמתחיל בעיגול ולא
        // ב-×. החלון נפתח מתפריט ⋮, והפריט שנלחץ כבר ירד מה-DOM יחד עם התפריט; בלי המיקוד
        // כאן הוא נפל ל-body, ומשתמש מקלדת היה ממשיך מראש העמוד, מאחורי החלון.
        const focusFirstChoice = (m) => {
          const first = m.querySelector('.sr-btn');
          if (first) first.focus();
        };
        // Prevent duplicate stacked modals. ``focus`` על החלון עצמו לא עשה כלום: לפי HTML Standard
        // ("focusable area") אלמנט מתמקד כשיש לו ``tabindex`` או כשהדפדפן קובע שהוא כזה, ו-``div``
        // פשוט אינו כזה — נמדד בכרומיום (``test_a_reminder_window_that_is_already_open_takes_the_focus``
        // נכשל על הקריאה הישנה). לכן המיקוד עובר לכפתור בתוכו.
        const existing = document.querySelector('.sticky-reminder-modal');
        if (existing) {
          focusFirstChoice(existing);
          return;
        }
        const id = el && el.dataset ? el.dataset.noteId : '';
        if (!id) return;
        const modal = document.createElement('div');
        modal.className = 'sticky-reminder-modal';
        // **הכיוון של החלון מוצהר עליו**, ולא נלקח מהעמוד: במסך מלא החלון נתלה באלמנט שבמסך מלא (``_dialogHost``),
        // שיכול להיות משמאל לימין — ואז הסדר של המועד היה מתהפך, והתאריך היה יוצא משמאל לשעה.
        modal.setAttribute('dir', 'rtl');
        // **המועד, בין הכותרת ל-×** (``_renderReminderWhen``): מימין לשמאל — "בטל", התאריך, השעה. התאריך והשעה הם שני
        // אלמנטים, כל אחד ``dir="ltr"`` כדי ש-``4/12/26`` לא ייקרא הפוך, והסדר ביניהם הוא סדר הצמתים בתוך שורה מימין
        // לשמאל — לכן התאריך, הראשון, מימין לשעה. "בטל" צמוד לתאריך ולא ל-×, כדי ששני הכפתורים לא ייראו כזוג.
        modal.innerHTML = (
          '<div class="sticky-reminder-backdrop"></div>'+
          '<div class="sticky-reminder-card">'+
          '  <div class="sticky-reminder-header">'+
          '    <div class="sticky-reminder-title">⏰ תזכורת לפתק</div>'+
          '    <div class="sticky-reminder-when" role="group" aria-label="מועד התזכורת" hidden>'+
          '      <button type="button" class="sr-cancel" title="בטל" aria-label="בטל">🔕</button>'+
          '      <span class="sr-when-date" dir="ltr"></span>'+
          '      <span class="sr-when-time" dir="ltr"></span>'+
          '    </div>'+
          '    <button class="sticky-reminder-close" title="סגור">×</button>'+
          '  </div>'+
          '  <div class="sticky-reminder-body">'+
          '    <div class="sticky-reminder-section">'+
          '      <div class="sticky-reminder-subtitle">תזמון מהיר</div>'+
          '      <div class="sticky-reminder-grid">'+
          '        <button data-preset="1h" class="sr-btn">עוד שעה</button>'+
          '        <button data-preset="3h" class="sr-btn">עוד 3 שעות</button>'+
          '        <button data-preset="today-21" class="sr-btn">היום ב-21:00</button>'+
          '        <button data-preset="tomorrow-09" class="sr-btn">מחר ב-9:00</button>'+
          '        <button data-preset="24h" class="sr-btn">עוד 24 שעות</button>'+
          '        <button data-preset="1w" class="sr-btn">עוד שבוע</button>'+
          '      </div>'+
          '    </div>'+
          '    <div class="sticky-reminder-section">'+
          '      <div class="sticky-reminder-subtitle">בחירה מלוח שנה</div>'+
          '      <div class="sticky-reminder-row">'+
          '        <input type="datetime-local" class="sr-dt" />'+
          '        <button class="sr-save">שמירה</button>'+
          '      </div>'+
          '    </div>'+
          '  </div>'+
          '</div>'
        );
        // **בסגירה המיקוד חוזר ל-⋮ של הפתק** — הכפתור שהוביל לכאן, כי הפריט בתפריט כבר אינו
        // קיים. אחרת סגירת החלון הייתה מפילה את המיקוד ל-body, בדיוק כמו בפתיחה. ``returnFocus: false`` — כשהפתק עצמו
        // יורד מהמסך (``_removeNoteLocally``), ואין לאן להחזיר אותו. כמאזין ללחיצה הארגומנט הוא האירוע, ולכן המיקוד חוזר.
        const open = { modal, el };
        const close = (opts) => {
          try { modal.remove(); } catch(_) {}
          if (this._openReminder === open) this._openReminder = null;
          if (opts && opts.returnFocus === false) return;
          const back = el.querySelector('.sticky-note-more');
          if (back && back.isConnected) back.focus({ preventScroll: true });
        };
        open.close = close;
        modal.querySelector('.sticky-reminder-backdrop').addEventListener('click', close);
        modal.querySelector('.sticky-reminder-close').addEventListener('click', close);
        const tz = (Intl && Intl.DateTimeFormat && Intl.DateTimeFormat().resolvedOptions ? (Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Jerusalem') : 'Asia/Jerusalem');
        // **כתיבה אחת בכל רגע לכל פתק** — קביעה מקיצור, שמירה מלוח השנה, וביטול. בלי זה שתי לחיצות מהירות על שני קיצורים
        // שלחו שתי קביעות, כל אחת עם תשובה ועם "✅ נשמרה" משלה, ותשובה שהגיעה אחרונה — גם אם היא של הכתיבה הראשונה —
        // קבעה מה ⋮ מציג. בזמן שכתיבה בדרך כל כפתורי הכתיבה כבויים, והם נדלקים ב-``finally`` — גם בכשל ובתקרת הזמן של
        // ``_apiFetch``, שדרכו עוברות שתי הכתיבות; אחרת בקשה אחת שנתקעה הייתה משביתה אותם עד שהחלון נסגר. **הנעילה שייכת
        // לפתק, ולא לחלון** (``entry.reminderWriting``): חלון שנסגר בזמן שכתיבה בדרך ונפתח מחדש לאותו פתק מקבל את
        // הכפתורים כבויים עד שהיא נגמרת (``_syncReminderWriteControls``) — נעילה של החלון הייתה נעלמת איתו, והחלון החדש
        // היה שולח כתיבה שנייה במקביל לראשונה.
        const busy = () => { const e = this._getEntry(el); return !!(e && e.reminderWriting); };
        const write = async (task) => {
          const entry = this._getEntry(el);
          if (!entry || entry.reminderWriting) return undefined;
          entry.reminderWriting = true;
          this._syncReminderWriteControls(el);
          try {
            return await task();
          } finally {
            entry.reminderWriting = false;
            this._syncReminderWriteControls(el);
          }
        };
        // קביעה שהצליחה — מה שבמסד אחריה (``reminder`` בתשובה) הוא מה ש-⋮ יציג, ורק אחר כך החלון נסגר.
        // קביעה שנכשלה (``null``) — ובמיוחד כזו שהתשובה עליה לא הגיעה — עוברת באותו מסלול: ``_afterReminderWrite``. מה
        // שהשרת דיווח שכתב — ``remind_at`` בתשובת ההצלחה — מוצג בינתיים כשהתשובה אינה נושאת ``reminder``. **המצב של הפתק
        // מתעדכן תמיד, אבל רק החלון שממנו נשלחה הקביעה, ורק אם הוא עדיין פתוח, נסגר ומודיע "נשמרה"**: חלון שנסגר בינתיים
        // — ואולי נפתח חלון חדש לאותו פתק — אינו מקבל סגירה והודעה של כתיבה שלא נשלחה ממנו.
        const afterSet = (answer) => {
          this._afterReminderWrite(el, answer, answer ? { remind_at: answer.remind_at } : undefined);
          if (!answer || this._openReminder !== open) return;
          close();
          alert('✅ התזכורת נשמרה');
        };
        modal.querySelectorAll('.sr-btn').forEach(btn => {
          btn.addEventListener('click', async () => {
            const preset = btn.getAttribute('data-preset');
            const answer = await write(() => this._postReminder(id, { preset, tz }));
            if (answer !== undefined) afterSet(answer);
          });
        });
        modal.querySelector('.sr-save').addEventListener('click', async () => {
          if (busy()) return;
          const input = modal.querySelector('.sr-dt');
          const at = input && input.value ? String(input.value) : '';
          if (!at) { alert('בחר תאריך ושעה'); return; }
          const answer = await write(() => this._postReminder(id, { at, tz }));
          if (answer !== undefined) afterSet(answer);
        });
        // **"בטל" — אחרי אישור** (הכרעת המשתמש), ב-``confirm`` של הדפדפן. מחיקת פתק (×) עברה לחלון משלה
        // (``_openDeleteConfirm``), והביטול כאן נשאר כמו שהוא (הכרעת המשתמש, דצמבר 2026). אחרי ביטול המועד יורד מהחלון, החלון
        // נשאר פתוח, והמיקוד עובר לכפתור הקיצור הראשון — **אחרי** שהכפתורים נדלקו שוב (כפתור כבוי אינו מקבל מיקוד), כי
        // "בטל" עצמו כבר מוסתר.
        const cancelBtn = modal.querySelector('.sr-cancel');
        cancelBtn.addEventListener('click', async () => {
          if (busy()) return;
          if (!confirm('לבטל את התזכורת?')) return;
          const cancelled = await write(() => this._cancelReminder(el));
          if (cancelled && this._openReminder === open) focusFirstChoice(modal);
        });
        this._openReminder = open;
        this._renderReminderWhen(modal, el);
        this._syncReminderWriteControls(el);
        this._dialogHost().appendChild(modal);
        focusFirstChoice(modal);
        // המועד שבחלון מהשרת, גם אם התפריט שאל רגע לפני: החלון יכול להישאר פתוח, ומה שידוע עליו מוצג עד שהתשובה מגיעה.
        this._refreshReminder(el);
      } catch(err){ console.warn('open reminder modal failed', err); }
    }

    /**
     * ``POST /note/<id>/reminder`` — התשובה כאובייקט כשהקביעה הצליחה, ואחרת ``null`` אחרי ``alert`` עם הסיבה. התשובה
     * נושאת ``reminder``: התזכורת כמו שהיא במסד אחרי הכתיבה (``_reminder_after_write`` בשרת), או בלי השדה כשהקריאה
     * החוזרת נכשלה — ואז ``_afterReminderWrite`` מציג בינתיים את ``remind_at`` שבתשובה ושואל את השרת שוב. דרך ``_apiFetch``, שחוסם את ההמתנה בזמן: החלון מחזיק את
     * כפתורי הכתיבה כבויים עד שהקביעה נגמרת, ו-``fetch`` בלי תקרה היה יכול להשאיר אותם כבויים לתמיד.
     */
    async _postReminder(noteId, payload){
      const res = await this._apiFetch(this._reminderUrl(noteId), {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload || {}),
      }).result;
      if (!res.ok) {
        if (res.status === 0) console.warn('sticky notes: setting the reminder failed or timed out', noteId);
        const error = res.data && typeof res.data.error === 'string' ? res.data.error : '';
        alert(error || 'שגיאה בשמירת התזכורת');
        return null;
      }
      return res.data;
    }

    /**
     * כפתורי הכתיבה בחלון התזכורת הפתוח של הפתק — הקיצורים, "שמירה" ו"בטל" — כבויים כל עוד כתיבה של הפתק בדרך
     * (``entry.reminderWriting``), ונדלקים כשהיא נגמרת. נקרא כשכתיבה מתחילה ונגמרת, וכשחלון נפתח — גם חלון שנפתח מחדש בזמן
     * שכתיבה מחלון קודם עוד בדרך.
     */
    _syncReminderWriteControls(el){
      const open = this._openReminder;
      if (!open || open.el !== el) return;
      const entry = this._getEntry(el);
      const off = !!(entry && entry.reminderWriting);
      open.modal.querySelectorAll('.sr-btn, .sr-save, .sr-cancel').forEach((b) => { b.disabled = off; });
    }

    /** הכתובת של התזכורת של פתק — הקריאה, הקביעה והביטול עוברים בה (``get_note_reminder`` ושכניו בשרת). */
    _reminderUrl(noteId){
      return `/api/sticky-notes/note/${encodeURIComponent(String(noteId))}/reminder`;
    }

    /** האם ⋮ מציג ⏰ לפתק הזה — ``upcomingReminderMs`` על מה שידוע עכשיו (``entry.reminder``). */
    _hasUpcomingReminder(el){
      const entry = this._getEntry(el);
      return !!entry && upcomingReminderMs(entry.reminder, Date.now()) !== null;
    }

    /**
     * **שואל את השרת מה התזכורת של הפתק** (``GET /note/<id>/reminder``), ומעדכן את ⋮ הפתוח ואת חלון התזכורת הפתוח.
     *
     * נקרא בכל פתיחה של התפריט (``whenShown`` של הפריט) ושל החלון — הכרעת המשתמש: שליפה בפתיחה, ולא שדה שנטען עם
     * הפתקים ונדגם. המחיר הוא שבפתיחה הראשונה של פתק שיש לו תזכורת הפריט מוצג 🔔 ומתחלף ל-⏰ כשהתשובה מגיעה; בפתיחות
     * הבאות הוא מוצג לפי מה שכבר ידוע, והתשובה רק מאשרת. **כל פתיחה שואלת מחדש, גם כשקריאה קודמת עוד באוויר**, ולא
     * מצטרפת אליה: הקריאה ההיא נקראה בשרת לפני הפתיחה, ותזכורת שסוכן קבע או ביטל בינתיים לא הייתה מגיעה בפתיחה הזו. מי
     * שמכריע בין התשובות הוא המספר שנלקח כשכל קריאה יצאה (``_adoptReminder``) — תשובה של קריאה ישנה שנענתה אחרי חדשה
     * נזרקת. פתק שעוד לא נשמר בשרת (``isSavedNoteId``) אינו נשאל — אין לו תזכורת. **קריאה שנכשלה אינה "אין"**: מה שהיה
     * ידוע נשאר, והכשל נרשם בקונסול. ``_apiFetch`` חוסם את ההמתנה בזמן.
     */
    _refreshReminder(el){
      const entry = this._getEntry(el);
      const id = el && el.dataset ? String(el.dataset.noteId || '') : '';
      if (!entry || !isSavedNoteId(id)) return Promise.resolve();
      // המספר נלקח **כשהבקשה יוצאת** — כמו ``_nextReadSeq`` של קריאת פתק: ביטול שהסתיים בזמן שהיא באוויר הוא מבט טרי יותר.
      const seq = this._nextReadSeq();
      return (async () => {
        const res = await this._apiFetch(this._reminderUrl(id)).result;
        if (this._destroyed || this._getEntry(el) !== entry) return;
        const data = res && res.data;
        if (!res || !res.ok || !data || !('reminder' in data)) {
          console.warn('sticky notes: reading the note reminder failed — showing what was known', id, res && res.status);
          return;
        }
        this._adoptReminder(el, data.reminder, seq);
      })()
        // באג בהחלה אינו "השרת לא ענה" — נרשם בשמו, ולא יוצא כדחייה שאיש אינו ממתין לה: הקוראים (``whenShown``, פתיחת
        // החלון) אינם ממתינים להבטחה.
        .catch((err) => { console.error('sticky notes: applying the note reminder failed', err); });
    }

    /**
     * **מצב תזכורת שהגיע מהשרת** — מהקריאה (``_refreshReminder``) או מתשובה של קביעה או ביטול — נכנס ל-``entry.reminder``,
     * ו-⋮ הפתוח וחלון התזכורת הפתוח מתעדכנים. ``raw`` עובר ``normalizeReminder``, וערך שאינו נקרא הוא "לא ידוע". תשובת
     * כתיבה בלי ``reminder`` אינה מגיעה לכאן — ``_afterReminderWrite`` שואל במקומה את השרת. **תשובה ישנה נזרקת:** ``seq`` הוא המספר שנלקח כשהקריאה יצאה, ותשובת
     * כתיבה מקבלת מספר חדש כשהיא מגיעה (מבט טרי, כמו ``_markServerObserved``) — כך קריאה שיצאה לפני ביטול ונענתה אחריו
     * אינה מחזירה לחלון את המועד שבוטל.
     */
    _adoptReminder(el, raw, seq){
      const entry = this._getEntry(el);
      if (!entry) return false;
      if (typeof seq === 'number' && (entry.reminderSeq || 0) > seq) return false;
      if (typeof seq === 'number') entry.reminderSeq = seq;
      const reminder = normalizeReminder(raw);
      if (raw !== undefined && reminder === undefined) {
        console.warn('sticky notes: the server sent a reminder this page cannot read', raw);
      }
      entry.reminder = reminder;
      this._refreshOpenMenuItem(el, 'reminder');
      const open = this._openReminder;
      if (open && open.el === el) this._renderReminderWhen(open.modal, el);
      return true;
    }

    /**
     * המועד בכותרת של חלון התזכורת — התאריך והשעה ו"בטל" כשיש לפתק תזכורת שעוד לא הגיעה (``upcomingReminderMs``), ואחרת
     * האזור מוסתר. אותו כלל של ⏰ בתפריט.
     */
    _renderReminderWhen(modal, el){
      const when = modal.querySelector('.sticky-reminder-when');
      if (!when) return;
      const entry = this._getEntry(el);
      const ms = entry ? upcomingReminderMs(entry.reminder, Date.now()) : null;
      if (ms === null) { when.hidden = true; return; }
      const { date, time } = formatReminderMoment(ms);
      modal.querySelector('.sr-when-date').textContent = date;
      modal.querySelector('.sr-when-time').textContent = time;
      when.hidden = false;
    }

    /**
     * ``DELETE /note/<id>/reminder`` — ``true`` כשהביטול הצליח. דרך ``_noteActionRequest``, שחוסם את ההמתנה בזמן. מה
     * שהחלון מציג אחריו הוא ``reminder`` מהתשובה — מה שנשאר במסד, ולא "אין" שהונח: תזכורת שנקבעה אחרי שהביטול התחיל
     * נשארת (``cancel_note_reminder``). כשל — ``alert``, כמו כשל הקביעה באותו חלון: טוסט היה נפתח מאחורי הרקע של החלון.
     * ובכשל, ובתשובה בלי ``reminder``, השרת נשאל שוב (``_afterReminderWrite``): ביטול שהתשובה עליו לא הגיעה יכול היה לנחות.
     */
    async _cancelReminder(el){
      const id = el && el.dataset ? String(el.dataset.noteId || '') : '';
      if (!isSavedNoteId(id)) return false;
      const answer = await this._noteActionRequest(this._reminderUrl(id), { method: 'DELETE' });
      if (!answer.ok) {
        alert(answer.status === 404 ? 'הפתק כבר לא קיים.' : 'ביטול התזכורת נכשל. נסו שוב.');
        this._afterReminderWrite(el, answer);
        return false;
      }
      this._afterReminderWrite(el, answer, null);
      return true;
    }

    /**
     * **מה שהדף מציג אחרי כתיבה של תזכורת — קביעה או ביטול.** תשובה שנושאת ``reminder`` היא המצב במסד אחרי הכתיבה
     * (``_reminder_after_write`` בשרת), והיא נקלטת עם מספר חדש — מבט טרי, כמו ``_markServerObserved``. בכל מקרה אחר
     * **השרת נשאל מיד**, והתשובה לשאלה הזו מכריעה, כי המספר שלה חדש מכל מה שיצא לפניה. ועד שהיא עונה — או אם גם היא
     * נכשלת, עד הפתיחה הבאה של ⋮, ששואלת שוב:
     *
     * - **הצלחה בלי ``reminder``** (הכתיבה הושלמה, והקריאה החוזרת בשרת נכשלה) — מוצג ``written``: מה שהשרת דיווח שכתב.
     *   בקביעה זה ``remind_at`` מתשובת ההצלחה, שהשרת שולח רק אחרי ש-``arm_note_reminder`` החזיר ``ok`` — דיווח על כתיבה
     *   שהושלמה, ולא הד של בקשה שאולי נכשלה (K11); בביטול — ``null``. כך אחרי קביעה ⋮ מציג ⏰ ואחרי ביטול 🔔 (הכרעת
     *   המשתמש), גם כשהשרת לא הצליח לקרוא את המצב. המצב שהיה ידוע לפני הכתיבה כבר אינו נכון אחריה, ולכן אינו נשאר.
     * - **כתיבה שנכשלה** — ובמיוחד כזו שהתשובה עליה לא הגיעה (רשת, תקרת הזמן), שאין לדעת אם נכתבה — מה שהיה ידוע נשאר,
     *   כמו בקריאה שנכשלה (``_refreshReminder``). כך ביטול שנחת והתשובה עליו אבדה אינו משאיר את המועד בחלון, כשהשאלה
     *   החוזרת עונה.
     *
     * ``answer`` — התשובה כאובייקט (``_noteActionRequest``, ``_postReminder``), או ``null``. ``written`` — מה שהשרת דיווח
     * שכתב (``{ remind_at }`` בקביעה, ``null`` בביטול), או ``undefined`` כשאין דיווח כזה.
     */
    _afterReminderWrite(el, answer, written){
      const succeeded = !!answer && answer.ok === true;
      if (succeeded && 'reminder' in answer) {
        this._adoptReminder(el, answer.reminder, this._nextReadSeq());
        return;
      }
      if (succeeded && written !== undefined) this._adoptReminder(el, written, this._nextReadSeq());
      this._refreshReminder(el);
    }

    // ---------------------------------------------------------------- ארכיון

    /**
     * הודעה חולפת למשתמש — דרך הטוסט המשותף (``toast.js``), ואם הוא לא הוצג — ``alert``.
     *
     * ``ckToast`` מחזיר ``false`` כשלא הציג כלום (אין ``body``), וזה ערוץ הכשל שלו; כאן הוא
     * נבדק, כי הודעה על פעולה שנכשלה היא בדיוק מה שאסור לאבד. העמודים שמארחים פתקים טוענים
     * את ``toast.js``; ``alert`` מכסה עמוד ששכח, ולא הופך את ההודעה לשקטה.
     */
    _notify(message, type, link){
      if (typeof window.ckToast === 'function'
          && window.ckToast(message, type, { key: 'sticky-note-archive', link: link || null })) return;
      try { window.alert(message); } catch(_) { /* אין גם alert — סביבת בדיקה */ }
    }

    /**
     * ההצעה לשם בחלון ההעברה: **כותרת ה-Markdown הראשונה, ואם אין — השורה הראשונה**, מקוצרת.
     *
     * "כותרת" היא מה שמנוע הפתק עצמו מרנדר ככותרת (``_classifyLine``, ‏``#`` עד ``###``), ולא
     * הגדרה שנייה: שורת ``####`` אינה כותרת בפתק, ולכן גם אינה מוצעת ככזו. שורה ראשונה היא
     * הראשונה שיש בה טקסט, בלי סמן הבלוק שלה — ציטוט, רשימה, משימה — ובלי שורות מבנה
     * (גדר קוד, מכולה, קו מפריד), שאין בהן שם.
     *
     * הרווחים מכווצים לרווח אחד, כמו שהשרת שומר שם (``canonical_title_text``), והקיצור הוא
     * ל-:js:data:`ARCHIVE_TITLE_SUGGEST_CHARS` **נקודות קוד** בגבול מילה (``Array.from``, ולא
     * ``slice`` שסופר יחידות UTF-16 וחוצה אימוג'י באמצע — H6).
     */
    _suggestNoteTitle(content){
      const lines = String(content == null ? '' : content).split(/\r?\n/);
      let firstLine = '';
      for (const line of lines) {
        if (!line.trim()) continue;
        if (MD_FENCE_RE.test(line) || MD_CONTAINER_OPEN_RE.test(line)
            || MD_CONTAINER_CLOSE_RE.test(line) || MD_HR_RE.test(line)) continue;
        const info = this._classifyLine(line);
        if (info.kind === 'heading') return clipTitleSuggestion(info.content);
        if (!firstLine) {
          const task = TASK_LINE_RE.exec(line);
          firstLine = task ? task[3].slice(1) : info.content;
        }
      }
      return clipTitleSuggestion(firstLine);
    }

    /**
     * חלון השם לפני ההעברה: "תן שם לפתק, הוא ישמש לניווט בארכיון". מחזיר ``Promise`` של השם
     * שאושר, או ``null`` כשבוטל.
     *
     * **בלי שם אין העברה**: הכפתור כבוי כל עוד השדה ריק, ו-``Enter`` בשדה ריק אינו עושה
     * כלום. הכול בצמתים, בלי ``innerHTML`` — כמו בורר הצבע, ומאותה סיבה: שלד שנבנה בצמתים
     * נבדק בלי פרסר HTML. המיקוד נכנס לשדה (עם ההצעה מסומנת, כך שהקלדה מחליפה אותה), ובביטול
     * חוזר ל-⋮ של הפתק — הפריט שנלחץ ירד עם התפריט.
     */
    _openArchiveNameDialog(el, suggestion){
      if (cancelOpenArchiveDialog) cancelOpenArchiveDialog();
      return new Promise((resolve) => {
        const modal = createEl('div', 'sticky-archive-modal');
        const backdrop = createEl('div', 'sticky-archive-backdrop');
        const card = createEl('div', 'sticky-archive-card', {
          role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'stickyArchiveNameLabel'
        });
        const label = createEl('label', 'sticky-archive-label', {
          id: 'stickyArchiveNameLabel', for: 'stickyArchiveNameInput'
        });
        label.textContent = 'תן שם לפתק, הוא ישמש לניווט בארכיון';
        const input = createEl('input', 'sticky-archive-input', {
          id: 'stickyArchiveNameInput', type: 'text', dir: 'auto',
          maxlength: String(MAX_NOTE_TITLE_CHARS), autocomplete: 'off'
        });
        input.value = suggestion || '';
        const row = createEl('div', 'sticky-archive-actions');
        const submit = createEl('button', 'sticky-archive-submit', { type: 'button' });
        submit.textContent = 'העבר לארכיון';
        const cancel = createEl('button', 'sticky-archive-cancel', { type: 'button' });
        cancel.textContent = 'ביטול';
        row.appendChild(submit); row.appendChild(cancel);
        card.appendChild(label); card.appendChild(input); card.appendChild(row);
        modal.appendChild(backdrop); modal.appendChild(card);

        const sync = () => { submit.disabled = !canonicalTitleText(input.value); };
        let done = false;
        const finish = (value) => {
          if (done) return;
          done = true;
          if (cancelOpenArchiveDialog === cancelThis) cancelOpenArchiveDialog = null;
          document.removeEventListener('keydown', onKey, true);
          modal.remove();
          if (value === null) {
            const back = el && el.querySelector ? el.querySelector('.sticky-note-more') : null;
            if (back && back.isConnected) back.focus({ preventScroll: true });
          }
          resolve(value);
        };
        const cancelThis = () => finish(null);
        const confirmName = () => {
          const value = canonicalTitleText(input.value);
          if (value) finish(value);
        };
        // ``Escape`` נתפס בשלב הלכידה על ``document``, כמו בבורר הצבע: כך הוא אינו מגיע
        // למאזינים של העמוד — בעמוד הארכיון ``Escape`` סוגר את הפתק הפתוח.
        const onKey = (ev) => {
          if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); finish(null); }
        };
        input.addEventListener('input', sync);
        input.addEventListener('keydown', (ev) => {
          if (ev.key === 'Enter') { ev.preventDefault(); confirmName(); }
        });
        submit.addEventListener('click', confirmName);
        cancel.addEventListener('click', () => finish(null));
        backdrop.addEventListener('click', () => finish(null));
        document.addEventListener('keydown', onKey, true);
        cancelOpenArchiveDialog = cancelThis;
        sync();
        this._dialogHost().appendChild(modal);
        input.focus({ preventScroll: true });
        try { input.select(); } catch(_) { /* שדה שאינו תומך בבחירה — אין מה לבחור */ }
      });
    }

    /**
     * 🗃️ — מעביר את הפתק לארכיון. הפריט בתפריט ⋮ קורא לכאן.
     *
     * 1. **``flush`` קודם** — עריכה שממתינה בתור נשלחת לפני ההעברה, ולא הולכת לאיבוד כשהפתק
     *    יורד מהמשטח (``docs/dev/sticky_notes_extending_ui.rst``, "flush לפני כל פעולה הרסנית").
     * 2. **שם** — לפתק בלי שם נפתח חלון השם, עם הצעה. ביטול עוצר את ההעברה. גם כשנראה
     *    שיש שם, השרת הוא שמכריע: אם הוא עונה ``title_required`` (שם שלא נשמר) — החלון נפתח.
     * 3. **הבקשה** — ורק כשהשרת ענה ``ok`` הפתק יורד מהמשטח, ורק בלי עבודה שהשרת לא קיבל: עריכה שנעשתה בזמן
     *    שהבקשה ממתינה נשמרת קודם (``_leaveSurfaceAfterServer``). כל סירוב נאמר למשתמש בשמו.
     */
    async _archiveNote(el){
      const id = el && el.dataset ? el.dataset.noteId : '';
      if (!id) return;
      const entry = this._getEntry(el);
      if (!entry || entry.archiving) return;   // לחיצה כפולה בזמן שהבקשה באוויר
      entry.archiving = true;
      try {
        // פתק עם החלטה פתוחה או עם שמירה שלא נקלטה אינו עובר לארכיון — ההעברה מורידה אותו מהמשטח, ומה
        // שבתור היה נשאר בלי בסיס (``_settleBeforeLeaving``). עד נובמבר 2026 ההעברה המשיכה גם אחרי כשל.
        const why = await this._settleBeforeLeaving(el);
        if (why !== 'ok') {
          this._explainCannotLeave(why, 'להעביר אותו לארכיון');
          return;
        }
        let title = null;
        if (!canonicalTitleText(entry.data && entry.data.title)) {
          title = await this._openArchiveNameDialog(el, this._suggestNoteTitle(entry.data && entry.data.content));
          if (title === null) return;
        }
        let answer = await this._postArchive(id, title);
        if (answer.error === 'title_required' && title === null) {
          title = await this._openArchiveNameDialog(el, this._suggestNoteTitle(entry.data && entry.data.content));
          if (title === null) return;
          answer = await this._postArchive(id, title);
        }
        await this._afterArchiveAnswer(el, answer);
      } finally {
        entry.archiving = false;
      }
    }

    /**
     * בקשה לראוט של פעולה על פתק — ``{ok, status, ...גוף}``, ולעולם לא זורקת: כשל רשת וחריגת
     * זמן הם ``{ok: false, status: 0, error: 'network'}``, וגוף שאינו JSON הוא
     * ``{ok: false, error: 'bad_response'}``. **עם תקרת זמן** (``_apiFetch``): ההעברה לארכיון
     * והנעיצה מחזיקות דגל בזמן ההמתנה (``entry.archiving``, ``entry.filesPagePinning``), ובקשה
     * תקועה בלי תקרה הייתה משאירה את הפריט בתפריט מת עד רענון (``wait-without-own-deadline``).
     */
    async _noteActionRequest(url, init){
      const res = await this._apiFetch(url, init).result;
      if (res.status === 0) {
        console.warn('sticky note: request failed or timed out', url);
        return { ok: false, status: 0, error: 'network' };
      }
      if (!res.data) return { ok: false, status: res.status, error: 'bad_response' };
      return Object.assign({ status: res.status }, res.data, { ok: res.ok });
    }

    /** ``POST /note/<id>/archive`` — דרך ``_noteActionRequest``. */
    _postArchive(id, title){
      const body = title === null ? {} : { title };
      return this._noteActionRequest(`/api/sticky-notes/note/${encodeURIComponent(id)}/archive`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
      });
    }

    /**
     * הפתק עזב את המשטח שהוא מוצג עליו — השרת אישר מחיקה, העברה לארכיון או הסרה מעמוד הקבצים,
     * או ענה שהפתק כבר אינו קיים. בפתק שנפתח מעל עמוד, העמוד מוריד גם את הכרטיס שלו. ``opts`` — של
     * ``_removeNoteLocally`` (``stillOnServer``: הפתק עזב, ולא נמחק).
     */
    _noteLeftSurface(el, opts){
      const id = el && el.dataset ? el.dataset.noteId : '';
      this._removeNoteLocally(el, opts);
      if (this.overlayMode && id) this._overlayNoteGone(id);
    }

    /**
     * **השרת אישר שהפתק עזב את המשטח** (העברה לארכיון, הסרה מעמוד הקבצים) — והוא יורד מהמסך רק בלי עבודה שהשרת
     * לא קיבל. הבדיקה שלפני הבקשה (``_settleBeforeLeaving``) אינה מספיקה: בזמן שהבקשה ממתינה הפתק עדיין במסך, ואפשר
     * לערוך אותו. עריכה כזו נשלחת עכשיו — השרת מקבל שמירה של פתק שבארכיון או שאינו נעוץ, כי ``update_note`` מוצא
     * פתק לפי המזהה והמשתמש בלבד — והפתק יורד רק אחרי שנשמרה. כשהבדיקה מוצאת שאין עבודה כזו, ההסרה צמודה אליה,
     * בלי ``await`` ביניהן: התשובה של השרת היא המבט האחרון עליו. נכשלה, או שעדכון מחכה בפתק להחלטה — הפתק נשאר במסך,
     * עם העבודה, ו**הרשומה זוכרת שהשרת כבר אישר שהוא עזב** (``entry.leftOnServer``). מכאן הוא יורד כשהעבודה עליו
     * נגמרת, ורק על סמך קריאה טרייה שלו — הסימון אומר "לבדוק אותו", לא "להוריד אותו", כי בינתיים הוא אולי חזר: כשהשמירה
     * שלו מסתיימת (``_registerInFlight`` ← ``_completeLeaveIfDone``), או בדגימה — שקוראת אותו לבד גם כשהיא לא מכירה אף
     * פתק מהמסך (``_applyVersions``), כי בלוח שבו הוא היה הפתק היחיד היא חוזרת ריקה. עד נובמבר 2026 הוא ירד מיד,
     * ``_removeNoteLocally`` מחק את התור ואת הטיוטה שלו, והעריכה אבדה.
     *
     * **וגם כשההמתנה הסתיימה בהצלחה** — הפתק יורד על סמך קריאה טרייה, ולא על סמך התשובה שקדמה להמתנה: גם בזמן הזה הוא
     * אולי הוחזר מהארכיון או נעוץ שוב ממקום אחר. מחזיר ``'ok'`` כשהפתק ירד, או את הסיבה שנשאר: ``'held'`` ו-``'unsaved'``
     * מ-``_settleBeforeLeaving``, ``'returned'`` — הקריאה הראתה שהוא שייך, ו-``'pending'`` — עוד לא נקרא (הקריאה נכשלה, או
     * שהמשתמש עדיין עורך אותו), והסימון נשאר.
     */
    async _leaveSurfaceAfterServer(el){
      const id = el && el.dataset ? String(el.dataset.noteId || '') : '';
      if (!id || !(this._isSaveHeld(id) || this._hasUnsavedLocalEdits(id))) {
        // השרת אישר שהפתק עזב — הוא עדיין קיים, במקום אחר (טיוטה ששמירה קודמת שלו עוד יכולה לנחות — ``_removeNoteLocally``).
        this._noteLeftSurface(el, { stillOnServer: true });
        return 'ok';
      }
      const why = await this._settleBeforeLeaving(el);
      const entry = this.notes.get(id);
      if (!entry) {
        // הפתק כבר ירד מהמנהל בזמן ההמתנה — העמוד עדיין מקבל את ההודעה שהוא עזב, כמו בלי המתנה.
        if (why === 'ok') this._noteLeftSurface(el);
        return why;
      }
      // **אחרי ההמתנה**, ולא לפניה: שמירה שמסתיימת קוראת ל-``_completeLeaveIfDone`` בעצמה (``_registerInFlight``), וסימון
      // מוקדם היה שולח שתי קריאות — אחת שם ואחת כאן.
      entry.leftOnServer = true;
      if (why !== 'ok') return why;
      await this._completeLeaveIfDone(id);
      if (this.notes.get(id) !== entry || !entry.el) return 'ok';
      return entry.leftOnServer ? 'pending' : 'returned';
    }

    /**
     * פתק שהשרת כבר אישר שעזב (``entry.leftOnServer``, ``_leaveSurfaceAfterServer``) יורד כשאין בו יותר עבודה
     * (``_noteInWork``) — **על סמך קריאה טרייה שלו, ולא על סמך מה שהשרת אמר כשהבקשה נענתה.** מאז הוא אולי חזר למשטח:
     * נעיצה מחדש בעמוד הקבצים, או חזרה מהארכיון, בלשונית הזו או במקום אחר. הקריאה עוברת ב-``_applyFetchedNote``, שמוריד
     * רק על ראיה מהפתק עצמו (404, או שדות שאומרים שעזב — ``_noteBelongsHere``) ומנקה את הסימון כשהוא עדיין שייך. קריאה
     * שנכשלה אינה ראיה לכלום, והדגימה תנסה שוב (``_applyVersions``). נקרא כששמירה של הפתק מסתיימת, וכשההמתנה שלפני
     * ההסרה הסתיימה בהצלחה (``_leaveSurfaceAfterServer``).
     */
    async _completeLeaveIfDone(id){
      const key = String(id);
      const entry = this.notes.get(key);
      if (!entry || !entry.el || !entry.leftOnServer || this._destroyed || this._noteInWork(entry)) return;
      const res = await this._fetchServerNote(key);
      if (this._destroyed || this.notes.get(key) !== entry) return;
      this._applyFetchedNote(key, res);
    }

    /** הפעולה בשרת הצליחה, אבל הפתק נשאר במסך (``_leaveSurfaceAfterServer``) — ההודעה אומרת למה, ומה יקרה. */
    _explainLeftButKept(why, done){
      const messages = {
        held: `${done}, אבל יש בו עדכון שמחכה להחלטה שלך — בחרו "עדכן" או "התעלם", והוא יירד מכאן.`,
        draft: `${done}, אבל יש לו טיוטה מקומית שמחכה להחלטה שלך — בחרו "שמור טיוטה" או "ותר על הטיוטה", והוא יירד מכאן.`,
        unsaved: `${done}, אבל השינויים האחרונים בו לא נשמרו — הוא נשאר כאן עד שיישמרו.`,
        returned: `${done}, אבל בינתיים הוא חזר לכאן ממקום אחר — ולכן הוא נשאר.`,
        pending: `${done}. השינויים בו נשמרו, והוא יירד מכאן אחרי בדיקה שלא חזר בינתיים.`,
      };
      this._notify(messages[why] || messages.unsaved, 'warning');
    }

    /** מה המשתמש רואה אחרי תשובת ההעברה — הצלחה, או הסיבה שלא. */
    async _afterArchiveAnswer(el, answer){
      if (answer.ok) {
        // התשובה היא מבט טרי על השרת: קריאה של הפתק שיצאה לפניה מתארת אותו לפני ההעברה (``_markServerObserved``).
        // בלעדי זה קריאה כזו, שנענתה אחרי, הייתה מנקה את הסימון שהפתק עזב (``_applyFetchedNote``).
        this._markServerObserved(this._getEntry(el));
        const why = await this._leaveSurfaceAfterServer(el);
        if (why !== 'ok') {
          this._explainLeftButKept(why, 'הפתק הועבר לארכיון');
          return;
        }
        const link = { href: ARCHIVE_PAGE_URL, label: 'לארכיון' };
        if (answer.threads_resolved === null && answer.already_archived !== true) {
          this._notify('הפתק הועבר לארכיון, אבל השרשורים הפתוחים בו לא נסגרו.', 'warning', link);
        } else {
          this._notify('הפתק הועבר לארכיון.', 'success', link);
        }
        return;
      }
      if (answer.status === 404) {
        // הפתק כבר אינו קיים (נמחק ממכשיר אחר) — המסך מתיישר עם המציאות, כמו במחיקה.
        this._noteLeftSurface(el);
        this._notify('הפתק כבר לא קיים.', 'info');
        return;
      }
      const messages = {
        archive_quota_exceeded: `הארכיון מלא (${Number(answer.max) || ''} פתקים). מחקו פתקים מהארכיון כדי לפנות מקום.`,
        note_quota_unknown: 'לא הצלחתי לבדוק אם יש מקום בארכיון. נסו שוב.',
        title_too_long: `השם ארוך מדי — עד ${Number(answer.max) || MAX_NOTE_TITLE_CHARS} תווים.`,
        title_required: 'בלי שם הפתק לא עובר לארכיון.',
      };
      this._notify(messages[answer.error] || 'ההעברה לארכיון נכשלה. נסו שוב.', 'error');
    }

    /**
     * האם להציע את ההעברה ללוח (``move-board`` ב-``NOTE_MENU_ITEMS``) בפתק הזה — **פתק לוח, או פתק בעמוד הארכיון** (``move_note_to_board`` בשרת מקבל רק את
     * שני אלה). ההכרעה לפי הנתונים של הפתק ולא לפי המשטח, כמו ב-📎: פתק לוח מוצג גם בלוח וגם מעל עמוד הקבצים.
     */
    _canMoveToBoard(el){
      const entry = this._getEntry(el);
      const data = entry && entry.data;
      if (!data) return false;
      if (this.archiveMode) return !!data.archived_at;
      if (data.archived_at) return false;
      return typeof data.board_id === 'string' && data.board_id !== '';
    }

    /**
     * המיקום והגודל שהפתק מקבל בלוח היעד — **של פתק חדש** (הכרעת המשתמש), במסך הזה: ``newNoteGeometry``, אותו
     * מקור של ➕. המיקום הוא מה ש-➕ נותן בלוח שנפתח מלמעלה, בלי גלילה: ``inset`` מהפינה של המשטח, כי אז הפינה
     * הנראית היא פינת המשטח (``_newNotePosition``: ``_visibleTopLeft`` פחות ``_positionOrigin``). לוח היעד אינו על
     * המסך, ולכן אין מה למדוד בו; בעמוד לוח המשטח הנוכחי הוא באותה תבנית ובאותו מסך, ולכן ההצמדה לרוחב
     * (``_clampToSurface``) רצה מולו — כמו ב-➕, כדי שמה שנשמר הוא מה שיוצג. מעל עמוד הקבצים ובארכיון אין משטח
     * לוח, והלוח מצמיד את הפתק ברינדור (``_applyPositionMode``).
     */
    _boardMoveGeometry(){
      const { inset, size } = newNoteGeometry();
      let position = { x: inset, y: inset };
      if (this.boardId && !this.overlayMode) {
        position = this._clampToSurface(null, inset, inset, { size, mode: 'surface' }, this._surfaceReach());
      }
      return { position, size };
    }

    /**
     * **העברה ללוח** — מעביר את הפתק ללוח אחר, או בארכיון: מחזיר אותו ללוח. הפריט ``move-board`` בתפריט ⋮ קורא לכאן.
     *
     * אותה זרימה של 🗃️ (``_archiveNote``), כי גם כאן הפתק עוזב את המשטח: **``flush`` קודם**
     * (``_settleBeforeLeaving``) — פתק עם החלטה פתוחה או עם שמירה שלא נקלטה אינו זז; אחר כך **הבחירה**
     * (``_openBoardPickerDialog``); ואז **הבקשה** — והפתק יורד מהמשטח רק כשהשרת ענה ``ok``, ורק בלי עבודה שהשרת לא
     * קיבל (``_leaveSurfaceAfterServer``). פתק לוח שנפתח מעל עמוד הקבצים נשאר שם: הוא עדיין נעוץ.
     */
    async _moveNoteToBoard(el){
      const id = el && el.dataset ? el.dataset.noteId : '';
      if (!id) return;
      const entry = this._getEntry(el);
      if (!entry || entry.movingBoard) return;   // לחיצה כפולה בזמן שהבקשה באוויר
      entry.movingBoard = true;
      try {
        const action = this.archiveMode ? 'להחזיר אותו ללוח' : 'להעביר אותו ללוח אחר';
        const why = await this._settleBeforeLeaving(el);
        if (why !== 'ok') {
          this._explainCannotLeave(why, action);
          return;
        }
        const current = this.archiveMode ? '' : String((entry.data && entry.data.board_id) || '');
        const board = await this._openBoardPickerDialog(el, current);
        if (!board) return;
        const { position, size } = this._boardMoveGeometry();
        const answer = await this._noteActionRequest(`/api/sticky-notes/note/${encodeURIComponent(id)}/board`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ board_id: board.id, position, size })
        });
        await this._afterBoardMoveAnswer(el, answer, board);
      } finally {
        entry.movingBoard = false;
      }
    }

    /**
     * חלון בחירת הלוח — הלוחות של המשתמש, **בלי הלוח הנוכחי**, בסדר של עמוד הלוחות (השרת ממיין, ``list_boards``).
     * מחזיר ``Promise`` של ``{id, name}`` שנבחר, או ``null`` כשבוטל.
     *
     * הרשימה נטענת כשהחלון נפתח, ולא נשמרת: לוח שנוצר או נמחק בלשונית אחרת מופיע (או יורד) כבר בפתיחה הבאה.
     * הבקשה עוברת ב-``_apiFetch``, עם תקרת זמן, ונבטלת כשהחלון נסגר. **כשל אינו "אין לוחות"**: נכתב "לא הצלחתי
     * לטעון את הלוחות", עם "נסו שוב". הכול בצמתים, בלי ``innerHTML``, כמו חלון השם של הארכיון; ``Escape`` נתפס
     * בשלב הלכידה, והמיקוד חוזר ל-⋮ בביטול.
     *
     * **הרשימה מהשרת היא קלט חיצוני (U3):** לוח שאין לו ``id`` שהוא מחרוזת לא ריקה אינו מוצג, ושם שאינו מחרוזת
     * מוצג ריק. מספר הפתקים מוצג רק כשהוא מספר שלם — השרת משמיט אותו כשהספירה נכשלה.
     */
    _openBoardPickerDialog(el, excludeBoardId){
      if (cancelOpenBoardPicker) cancelOpenBoardPicker();
      return new Promise((resolve) => {
        const modal = createEl('div', 'sticky-board-picker-modal');
        const backdrop = createEl('div', 'sticky-board-picker-backdrop');
        const card = createEl('div', 'sticky-board-picker-card', {
          role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'stickyBoardPickerTitle'
        });
        // **``div`` ולא כותרת** (``h3``): ``dark-mode.css`` צובע כל ``h1``–``h6`` בערכות הכהות, והכלל הזה גובר על הדיו
        // שהכרטיס הקשיח מוריש — נמדד בכרומיום ב-``tests/test_note_board_move_browser.py``: 1.1:1 עד 1.4:1 ב-dark, ‏dim
        // ו-nebula. חלון השם של הארכיון נמנע מזה באותה דרך (``label``). השם הנגיש של החלון — ``aria-labelledby``.
        const title = createEl('div', 'sticky-board-picker-title', { id: 'stickyBoardPickerTitle' });
        title.textContent = this.archiveMode ? 'לאיזה לוח להחזיר את הפתק?' : 'לאיזה לוח להעביר את הפתק?';
        const body = createEl('div', 'sticky-board-picker-body', { 'aria-live': 'polite' });
        const row = createEl('div', 'sticky-archive-actions');
        const cancel = createEl('button', 'sticky-archive-cancel', { type: 'button' });
        cancel.textContent = 'ביטול';
        row.appendChild(cancel);
        card.appendChild(title); card.appendChild(body); card.appendChild(row);
        modal.appendChild(backdrop); modal.appendChild(card);

        let done = false;
        let request = null;
        const finish = (value) => {
          if (done) return;
          done = true;
          if (cancelOpenBoardPicker === cancelThis) cancelOpenBoardPicker = null;
          if (request) request.abort();
          document.removeEventListener('keydown', onKey, true);
          modal.remove();
          if (value === null) {
            const back = el && el.querySelector ? el.querySelector('.sticky-note-more') : null;
            if (back && back.isConnected) back.focus({ preventScroll: true });
          }
          resolve(value);
        };
        const cancelThis = () => finish(null);
        const onKey = (ev) => {
          if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); finish(null); }
        };
        // **שורת הסטטוס היא ``div`` ולא ``p``**, מאותה סיבה כמו הכותרת: ``dark-mode.css`` צובע כל ``p`` בערכות הכהות, והכלל
        // גובר על הדיו שהמעטפת הקשיחה מורישה — "טוען" ו"לא הצלחתי לטעון" היו יוצאים בהירים על הכרטיס הבהיר.
        const say = (text) => {
          body.textContent = '';
          const p = createEl('div', 'sticky-board-picker-status');
          p.textContent = text;
          body.appendChild(p);
          return p;
        };
        const load = async () => {
          say('טוען את הלוחות…');
          request = this._apiFetch(BOARDS_LIST_URL, { method: 'GET' });
          const res = await request.result;
          request = null;
          if (done) return;
          const raw = res.ok && res.data && Array.isArray(res.data.boards) ? res.data.boards : null;
          if (!raw) {
            // דרך ``say`` ולא בנייה משלה — שורת הסטטוס נבנית במקום אחד, ולכן גם התג שלה נקבע במקום אחד
            const p = say('');
            const text = createEl('span');
            text.textContent = 'לא הצלחתי לטעון את הלוחות.';
            const retry = createEl('button', 'sticky-board-picker-retry', { type: 'button' });
            retry.textContent = 'נסו שוב';
            retry.addEventListener('click', () => { load(); });
            p.appendChild(text);
            p.appendChild(document.createTextNode(' '));
            p.appendChild(retry);
            retry.focus({ preventScroll: true });
            return;
          }
          const boards = raw.filter((b) => b && typeof b === 'object' && typeof b.id === 'string' && b.id !== ''
            && b.id !== excludeBoardId);
          if (!boards.length) {
            say('אין עוד לוח. אפשר ליצור לוח חדש בעמוד הלוחות.');
            cancel.focus({ preventScroll: true });
            return;
          }
          body.textContent = '';
          const list = createEl('div', 'sticky-board-picker-list');
          for (const b of boards) {
            const name = typeof b.name === 'string' ? b.name : '';
            const item = createEl('button', 'sticky-board-picker-item', { type: 'button' });
            const label = createEl('span', 'sticky-board-picker-name', { dir: 'auto' });
            label.textContent = name;
            item.appendChild(label);
            if (Number.isInteger(b.note_count) && b.note_count >= 0) {
              const count = createEl('span', 'sticky-board-picker-count');
              count.textContent = b.note_count === 1 ? 'פתק אחד' : `${b.note_count} פתקים`;
              item.appendChild(count);
            }
            item.addEventListener('click', () => finish({ id: b.id, name }));
            list.appendChild(item);
          }
          body.appendChild(list);
          const first = list.querySelector('button');
          if (first) first.focus({ preventScroll: true });
        };
        cancel.addEventListener('click', () => finish(null));
        backdrop.addEventListener('click', () => finish(null));
        document.addEventListener('keydown', onKey, true);
        cancelOpenBoardPicker = cancelThis;
        this._dialogHost().appendChild(modal);
        load();
      });
    }

    /**
     * מה המשתמש רואה אחרי תשובת ההעברה ללוח — הצלחה, או הסיבה שלא.
     *
     * **בהצלחה:** התשובה היא מבט טרי על השרת (``_markServerObserved``). פתק שעדיין שייך למשטח — פתק לוח שנפתח מעל
     * עמוד הקבצים ונשאר נעוץ — מקבל את הגרסה שבתשובה (``_applyFetchedNote``), ובפרט את השם, שאולי קיבל סיומת;
     * כל פתק אחר יורד מהמשטח (``_leaveSurfaceAfterServer``). ההודעה נותנת קישור ללוח (``/note/<id>``, הקישור
     * הקבוע של הפתק, שנפתח בלוח שבו הוא יושב), ואומרת מה השם החדש כשהקודם היה תפוס שם.
     */
    async _afterBoardMoveAnswer(el, answer, board){
      const id = el && el.dataset ? String(el.dataset.noteId || '') : '';
      const boardName = (answer.board && typeof answer.board.name === 'string') ? answer.board.name : board.name;
      if (answer.ok) {
        if (answer.already_on_board === true) {
          // **העברה מקבילה הקדימה אותנו** (לשונית או מכשיר אחר), והפתק כבר בלוח שנבחר — כלומר המסך כבר אינו נכון:
          // בלוח הפתק עדיין מוצג, ומעל עמוד הקבצים הוא זוכר את הלוח הקודם. מתיישרים לפי קריאה טרייה שלו, כמו בדגימה
          // (``_applyFetchedNote``): הוא יורד רק על ראיה ממנו, ופתק בעבודה אינו יורד. ההודעה בכל מקרה — זה מה שקרה.
          const res = await this._fetchServerNote(id);
          if (!this._destroyed && this.notes.has(id)) this._applyFetchedNote(id, res);
          this._notify(`הפתק כבר בלוח "${boardName}".`, 'info', { href: `/note/${encodeURIComponent(id)}`, label: 'ללוח' });
          return;
        }
        this._markServerObserved(this._getEntry(el));
        const link = { href: `/note/${encodeURIComponent(id)}`, label: 'ללוח' };
        const done = this.archiveMode ? `הפתק הוחזר ללוח "${boardName}"` : `הפתק הועבר ללוח "${boardName}"`;
        const note = (answer.note && typeof answer.note === 'object') ? answer.note : null;
        if (note && this._noteBelongsHere(note)) {
          // הפיוס מחיל גם את ``board_id`` (``_reconcileServerNote``), ולכן ההעברה הבאה מכירה את הלוח החדש.
          this._applyFetchedNote(id, { ok: true, status: 200, note });
        } else {
          const why = await this._leaveSurfaceAfterServer(el);
          if (why !== 'ok') {
            this._explainLeftButKept(why, done);
            return;
          }
        }
        const renamed = answer.title_changed === true && note && typeof note.title === 'string' && note.title;
        this._notify(
          renamed ? `${done}. השם שלו שם הוא "${note.title}", כי השם הקודם כבר היה תפוס בלוח.` : `${done}.`,
          'success', link
        );
        return;
      }
      if (answer.status === 404 && answer.error === 'note_not_found') {
        // הפתק כבר אינו קיים (נמחק ממכשיר אחר) — המסך מתיישר עם המציאות, כמו במחיקה.
        this._noteLeftSurface(el);
        this._notify('הפתק כבר לא קיים.', 'info');
        return;
      }
      const messages = {
        board_not_found: `הלוח "${boardName}" כבר לא קיים. פתחו את החלון שוב ובחרו לוח אחר.`,
        board_full: `בלוח "${boardName}" כבר יש ${Number(answer.max) || ''} פתקים, וזה המקסימום ללוח.`,
        note_quota_exceeded: `יש לך כבר ${Number(answer.max) || ''} פתקים, וזה המקסימום. מחקו פתק או העבירו אחד לארכיון, ונסו שוב.`,
        note_quota_unknown: 'לא הצלחתי לבדוק אם יש מקום בלוח. נסו שוב.',
        note_archived: 'הפתק הועבר לארכיון בינתיים, ולכן לא הועבר ללוח.',
        note_moved_elsewhere: 'הפתק הועבר בינתיים למקום אחר, ולכן לא הועבר.',
        title_unavailable: `לא נמצא לפתק שם פנוי בלוח "${boardName}".`,
        not_a_board_note: 'אפשר להעביר ללוח רק פתק לוח או פתק מהארכיון.',
        network: 'לא הצלחתי להעביר את הפתק. בדקו את החיבור ונסו שוב.',
      };
      this._notify(messages[answer.error] || 'ההעברה ללוח נכשלה. נסו שוב.', 'error');
    }

    /**
     * האם להציע את 📎 בפתק הזה — **רק פתק לוח שאינו בארכיון.** ההכרעה לפי הנתונים של הפתק
     * (``board_id``) ולא לפי המשטח: אותו פתק מוצג גם בלוח וגם מעל עמוד הקבצים, ובשניהם 📎 שלו.
     */
    _canPinToFilesPage(el){
      const entry = this._getEntry(el);
      const data = entry && entry.data;
      if (!data || this.archiveMode || data.archived_at) return false;
      return typeof data.board_id === 'string' && data.board_id !== '';
    }

    /** האם הפתק נעוץ עכשיו לראש עמוד הקבצים — לפי מה שהשרת שלח (``files_page_pinned_at``). */
    _isPinnedToFilesPage(el){
      const entry = this._getEntry(el);
      return !!(entry && entry.data && entry.data[FILES_PAGE_PIN_FIELD]);
    }

    /**
     * 📎 — נועץ לראש עמוד הקבצים, או מסיר משם.
     *
     * **הנעיצה שולחת כמה כרטיסים נכנסים בעמוד הקבצים במסך הזה** (``device_limit``), כשיש מדידה:
     * מכשיר שנכנסים בו שני כרטיסים אינו נועץ שלישי, שהיה מוצג אצלו רק כ-"+N". השרת בודק מול
     * הנמוך מבין זה לבין התקרה הכללית, ובלי מדידה — מול התקרה בלבד (``filesPageDeviceLimit``).
     *
     * **הסרה מעל עמוד הקבצים מורידה את הפתק מהעמוד**, ולכן עריכה שבתור נשלחת קודם (``flush``,
     * כמו לפני כל פעולה שמורידה פתק מהמסך). בכל מקרה המסך משתנה רק אחרי שהשרת ענה ``ok`` — ובהסרה, רק בלי עבודה
     * שהשרת לא קיבל, גם כזו שנעשתה בזמן שהבקשה ממתינה (``_leaveSurfaceAfterServer``).
     * לחיצה כפולה בזמן שהבקשה באוויר אינה שולחת שנייה (``entry.filesPagePinning``).
     */
    async _toggleFilesPagePin(el){
      const id = el && el.dataset ? el.dataset.noteId : '';
      const entry = this._getEntry(el);
      if (!id || !entry || entry.filesPagePinning) return;
      entry.filesPagePinning = true;
      try {
        const pin = !this._isPinnedToFilesPage(el);
        const url = `/api/sticky-notes/note/${encodeURIComponent(id)}/files-page-pin`;
        let init;
        if (pin) {
          const body = {};
          const limit = filesPageDeviceLimit();
          if (limit !== null) body.device_limit = limit;
          init = { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
        } else {
          if (this.filesPageMode) {
            // בעמוד הקבצים ההסרה מורידה את הפתק מהמסך — אותו כלל של ההעברה לארכיון (``_settleBeforeLeaving``).
            const why = await this._settleBeforeLeaving(el);
            if (why !== 'ok') {
              this._explainCannotLeave(why, 'להסיר אותו מעמוד הקבצים');
              return;
            }
          }
          init = { method: 'DELETE' };
        }
        const answer = await this._noteActionRequest(url, init);
        await this._afterFilesPagePinAnswer(el, pin, answer);
      } finally {
        entry.filesPagePinning = false;
      }
    }

    /** מה המשתמש רואה אחרי תשובת הנעיצה או ההסרה — הצלחה, או הסיבה שלא. */
    async _afterFilesPagePinAnswer(el, pin, answer){
      const entry = this._getEntry(el);
      if (answer.ok) {
        if (entry && entry.data) entry.data[FILES_PAGE_PIN_FIELD] = filesPagePinStamp(answer[FILES_PAGE_PIN_FIELD]);
        // התשובה היא מבט טרי על השרת: קריאה של הפתק שיצאה לפניה מתארת את הנעיצה הקודמת (``_markServerObserved``) —
        // אחרי נעיצה מחדש היא הייתה מורידה פתק נעוץ, ואחרי הסרה מנקה את הסימון שהוא עזב (``_applyFetchedNote``).
        if (entry) this._markServerObserved(entry);
        // נעיצה שהצליחה — הפתק שוב שייך לעמוד הקבצים, גם אם הוא נשאר במסך אחרי הסרה קודמת (``entry.leftOnServer``,
        // ``_leaveSurfaceAfterServer``). בלי האיפוס, השמירה הבאה שלו הייתה מובילה לקריאה שרק תאשר את זה.
        if (pin && entry) entry.leftOnServer = false;
        if (!pin && this.filesPageMode) {
          const why = await this._leaveSurfaceAfterServer(el);
          if (why !== 'ok') {
            this._explainLeftButKept(why, 'הפתק הוסר מראש עמוד הקבצים');
            return;
          }
          this._notify('הפתק הוסר מראש עמוד הקבצים. הוא נשאר בלוח שלו.', 'success');
          return;
        }
        if (pin) {
          // מעל עמוד הקבצים אין 📎 לפתק שאינו נעוץ, ולכן הקישור תמיד מוביל לעמוד אחר.
          this._notify('הפתק יוצג בראש עמוד הקבצים.', 'success', { href: FILES_PAGE_URL, label: 'לעמוד הקבצים' });
        } else {
          this._notify('הפתק הוסר מראש עמוד הקבצים.', 'success');
        }
        return;
      }
      if (answer.status === 404) {
        this._noteLeftSurface(el);
        this._notify('הפתק כבר לא קיים.', 'info');
        return;
      }
      if (answer.error === 'files_page_pins_full') {
        const max = Number.isInteger(answer.max) ? answer.max : null;
        const pinned = Number.isInteger(answer.pinned) ? answer.pinned : null;
        let message;
        if (answer.device_limited === true && max === 0) {
          message = 'במסך הזה אין מקום לכרטיסים בראש עמוד הקבצים.';
        } else if (answer.device_limited === true) {
          message = `במסך הזה נכנסים בראש עמוד הקבצים ${max} פתקים`
            + (pinned !== null ? `, וכבר נעוצים ${pinned}` : '')
            + '. הסירו פתק מעמוד הקבצים כדי לפנות מקום.';
        } else {
          message = `בראש עמוד הקבצים כבר נעוצים ${max !== null ? max : ''} פתקים — זה המקסימום. הסירו אחד כדי לפנות מקום.`;
        }
        this._notify(message, 'error');
        return;
      }
      const messages = {
        note_quota_unknown: 'לא הצלחתי לבדוק כמה פתקים כבר נעוצים. נסו שוב.',
        note_archived: 'הפתק כבר בארכיון.',
        not_a_board_note: 'לראש עמוד הקבצים אפשר לנעוץ רק פתק מלוח.',
      };
      const fallback = pin ? 'הנעיצה לעמוד הקבצים נכשלה. נסו שוב.' : 'ההסרה מעמוד הקבצים נכשלה. נסו שוב.';
      this._notify(messages[answer.error] || fallback, 'error');
    }

    // ── החותמת "הוחלט בלעדיך" ─────────────────────────────────────────────────────────────────────────
    //
    // סוכן מדליק אותה דרך ה-MCP (``decided_without_you``), כאן היא מוצגת, עוברת לשורת השם בנגיעה הראשונה בפתק, ונכבית
    // בלחיצה. **מצב אחד** — ``entry.data`` (``decisionStampOf``): מה שהשרת שלח אחרון, או מה שהמשתמש עשה עכשיו — **ושלושה
    // מקומות** (``stampPlacement``). הכיבוי וה"נראתה" נוקבים בהדלקה שהמסך הציג (האסימון שלה), ולכן לחיצה על מסך ישן אינה
    // מכבה הדלקה חדשה שסוכן הוסיף בינתיים. התנועה — ``AnimUtils`` (``MOTION.stampFlight``, ``stampPress``, ``stampSpark``),
    // לפי שלושת הכללים שלו: המצב משתנה מיד והאנימציה היא שכבה מעליו, שום דבר לא נשאר אחרי הסוף, ובלי ``transition``.

    /**
     * **השכבה של החותמת: ילד ישיר של הפתק, בגודל שלו** (``.sticky-stamp-layer``, ``inset: 0``). היא מחזיקה את החותמת
     * שמעל הטקסט, את הטבעת הקטנה, ואת מה שעף בין המקומות. **למה שכבה בגודל הפתק ולא בתוך הגוף או הכותרת:** בפתק שאינו
     * חותך (``.is-unclipped`` — בועות שרשור, חיפוש או תפריט ⋮ פתוחים) כל ילד ישיר נחתך לתיבה של עצמו, ולכן חותמת
     * שעפה מהגוף לכותרת הייתה נחתכת בגבול ביניהם באמצע הקשת. השכבה נחתכת לתיבה של הפתק — כמו שהפתק הרגיל חותך את עצמו.
     */
    _stampLayer(el){
      let layer = el.querySelector('.sticky-stamp-layer');
      if (!layer) {
        layer = createEl('div', 'sticky-stamp-layer');
        el.appendChild(layer);
      }
      return layer;
    }

    /** הפנים של החותמת — צל ועיגול מקווקו עם ``?``, תו טקסט ולא אימוג'י, כמו ✎ ו-#, כדי שיקבל את הדיו. */
    _buildStampFace(node){
      const shadow = createEl('span', 'sticky-stamp-shadow', { 'aria-hidden': 'true' });
      const face = createEl('span', 'sticky-stamp-face', { 'aria-hidden': 'true' });
      face.textContent = '?';
      node.appendChild(shadow);
      node.appendChild(face);
      return node;
    }

    /** לחיצה על החותמת בכותרת או בטבעת — כיבוי. ``mousedown``/``touchstart`` אינם מגיעים לכותרת, ידית הגרירה. */
    _wireStampButton(el, btn){
      btn.addEventListener('click', (ev) => {
        ev.stopPropagation(); ev.preventDefault();
        this._clearStamp(el, btn);
      });
      btn.addEventListener('mousedown', (ev) => { ev.stopPropagation(); });
      btn.addEventListener('touchstart', (ev) => { ev.stopPropagation(); }, { passive: true });
    }

    /**
     * החותמת בשורת השם — ליד ✎, החיפוש ו-#, לפני השם. **בשורת השם ולא בשורת הפעולות**, מאותה סיבה כמו החיפוש והמזהה:
     * שורת הפעולות אינה נשברת (#3478), וכפתור נוסף בה היה דוחף את המחיקה אל מחוץ לפתק גם ברוחב רגיל. נבנית פעם אחת,
     * ומוסתרת כשהחותמת במקום אחר.
     */
    _stampTitleButton(el){
      const found = el.querySelector('.sticky-stamp-title');
      if (found) return found;
      const drag = el.querySelector('.sticky-note-drag');
      if (!drag) return null;
      const btn = this._buildStampFace(createEl('button', 'sticky-note-btn sticky-stamp sticky-stamp-title', {
        type: 'button', title: DECISION_STAMP_CLEAR_LABEL, 'aria-label': DECISION_STAMP_CLEAR_LABEL,
      }));
      this._wireStampButton(el, btn);
      const input = el.querySelector('.sticky-note-title');
      if (input && typeof drag.insertBefore === 'function' && input.parentNode === drag) drag.insertBefore(btn, input);
      else drag.appendChild(btn);
      return btn;
    }

    /**
     * **האם יש לחותמת מקום בשורת השם — לפי מדידה, ולא לפי חישוב.** "אין מקום" הוא מה שהפתק אומר: אי אפשר בלי לקצר את
     * השם או לדחוף כפתורים. לכן נמדדים שני דברים, פעם בלי החותמת ופעם איתה: כמה מהשם לא נכנס בשדה שלו
     * (``scrollWidth − clientWidth``), וגובה הכותרת — שורת השם יורדת לשורה משלה כשהיא לא נכנסת ליד שורת הפעולות
     * (``flex-wrap``), כלומר דוחפת אותה. אם אחד מהם גדל — אין מקום. מדידה שאינה מספר (סביבה בלי פריסה) — אין מקום.
     *
     * **השם הוא המדד, ולא רוחב השדה:** פתק בלי שם, או עם שם קצר, נותן לחותמת את המקום שהשדה הריק תופס; פתק עם שם
     * ארוך שכבר נחתך מאבד ממנו עוד, ולכן אין בו מקום. ההסתרה למדידה היא ``style.display`` ולא ``hidden``: ``display`` של
     * ``.sticky-note-btn`` היה גובר על ה-``display: none`` של ``[hidden]`` מגיליון הדפדפן.
     *
     * ``btn`` — החותמת בשורת השם, ש-``_syncStamp`` בנה לפני המדידה (``_stampTitleButton``). **המדידה אינה בונה דבר:** היא
     * רק מחליפה את ה-``display`` שלו ומחזירה אותו כמו שהיה.
     */
    _stampTitleRoom(el, btn){
      const header = el.querySelector('.sticky-note-header');
      const input = el.querySelector('.sticky-note-title');
      if (!header || !input || !btn) return false;
      const measure = () => ({
        height: header.getBoundingClientRect().height,
        cut: input.scrollWidth - input.clientWidth,
      });
      const shown = btn.style.display;
      btn.style.display = 'none';
      const without = measure();
      btn.style.display = '';
      const withIt = measure();
      btn.style.display = shown;
      if (![without.height, without.cut, withIt.height, withIt.cut].every(Number.isFinite)) return false;
      return withIt.height <= without.height + 0.5 && withIt.cut <= Math.max(0, without.cut) + 0.5;
    }

    /** הגוף של הפתק כמו שהוא מוצג — תצוגת המשימות או תיבת העריכה (אחת מהן מוסתרת), או ``null`` בפתק ממוזער. */
    _stampBody(el){
      const shown = (node) => !!node && typeof node.getClientRects === 'function' && node.getClientRects().length > 0;
      const view = el.querySelector('.sticky-note-tasks');
      if (shown(view)) return view;
      const textarea = el.querySelector('.sticky-note-content');
      return shown(textarea) ? textarea : null;
    }

    /**
     * **החותמת שמעל הטקסט והטבעת יושבות בפינה העליונה של הגוף** — ``--sticky-stamp-top`` על השכבה הוא המקום שבו הגוף
     * מתחיל, כמו שהוא נפרש (``offsetTop`` של הגוף, מול הפתק, שהוא ה-``offsetParent`` שלו: פריסה, בלי ``transform`` של
     * אנימציית הכניסה). **הגוף ולא הכותרת:** בין הכותרת לגוף יכולה לעמוד רצועה ("יש עדכון חדש", "נמצאה טיוטה"), והחותמת
     * הייתה מכסה אותה. הגוף זז כשהכותרת או רצועה משנות גובה, ולכן הצופה בגודל מעדכן את זה (``_observeStampSize``).
     */
    _placeStampLayer(el){
      const layer = el.querySelector('.sticky-stamp-layer');
      const body = this._stampBody(el);
      if (!body || !layer || !layer.style || typeof layer.style.setProperty !== 'function') return;
      const top = body.offsetTop;
      if (Number.isFinite(top)) layer.style.setProperty('--sticky-stamp-top', `${top}px`);
    }

    /**
     * **מציב את החותמת לפי המצב** — ובונה, מסתיר או מוריד את החלקים שלה. מחזיר את המקום (``stampPlacement``). נקרא
     * מכל מקום שמשנה משהו שהמקום נגזר ממנו: הרינדור, מצב שהגיע מהשרת, נגיעה, כיבוי, מיזעור, שינוי של השם, ושינוי גודל
     * של הפתק. המדידה של שורת השם רצה רק כשהיא משנה משהו — חותמת שנראתה, או פתק ממוזער.
     */
    _syncStamp(el){
      const entry = this._getEntry(el);
      if (!entry || !entry.el) return 'none';
      const state = decisionStampOf(entry.data);
      const over = el.querySelector('.sticky-stamp-over');
      const ring = el.querySelector('.sticky-stamp-ring');
      if (!state.id) {
        const title = el.querySelector('.sticky-stamp-title');
        if (over) over.remove();
        if (ring) ring.remove();
        if (title) title.remove();
        el.classList.remove('has-decision-stamp');
        this._unobserveStampSize(el);
        return 'none';
      }
      el.classList.add('has-decision-stamp');
      const minimized = el.classList.contains('is-minimized');
      // **החותמת בשורת השם נבנית כאן, לפני המדידה, והמדידה רק מודדת** (``_stampTitleRoom``). כשהמדידה בנתה אותה בעצמה,
      // מה שנקרא כאן לפניה היה ``null``, והחותמת שהיא בנתה נשארה גלויה בשורת השם גם כשהמקום הוא הטבעת (נמדד בכרומיום).
      const measure = minimized || state.seen;
      const title = measure ? this._stampTitleButton(el) : el.querySelector('.sticky-stamp-title');
      const titleRoom = measure ? this._stampTitleRoom(el, title) : false;
      const where = stampPlacement(state, { minimized, titleRoom });
      if (title) title.style.display = where === 'title' ? '' : 'none';
      if (where === 'over' && !over) {
        // **מעל הטקסט היא אינה כפתור** — נגיעה בה רק מעבירה אותה לשורת השם (``_onStampTouch``, מהלכידה של הפתק), ואינה
        // מכבה. ``role="img"`` עם השם, כדי שקורא מסך ישמע שיש בפתק החלטות שמחכות.
        this._stampLayer(el).appendChild(this._buildStampFace(createEl('div', 'sticky-stamp sticky-stamp-over', {
          role: 'img', 'aria-label': DECISION_STAMP_LABEL,
        })));
      } else if (where !== 'over' && over) over.remove();
      if (where === 'ring' && !ring) {
        const btn = this._buildStampFace(createEl('button', 'sticky-stamp sticky-stamp-ring', {
          type: 'button', title: DECISION_STAMP_CLEAR_LABEL, 'aria-label': DECISION_STAMP_CLEAR_LABEL,
        }));
        this._wireStampButton(el, btn);
        this._stampLayer(el).appendChild(btn);
      } else if (where !== 'ring' && ring) ring.remove();
      this._placeStampLayer(el);
      this._observeStampSize(el);
      return where;
    }

    /**
     * **צופה בגודל — אחד לכל המנהל.** על הפתק: רוחב חדש (שינוי גודל ביד, צמצום למסך, סיבוב) יכול לפנות לחותמת מקום
     * בשורת השם או לקחת אותו, ולכן המקום נקבע מחדש (``_syncStamp``). על הגוף (תצוגת המשימות ותיבת העריכה): רק המקום
     * שבו הוא מתחיל (``_placeStampLayer``) — בלי מדידה של שורת השם, שמשנה את הכותרת והייתה מזינה את הצופה בחזרה. הגוף
     * משנה גובה כשמשהו מעליו משנה גובה, כי הגובה של הפתק קבוע. רק פתק שהחותמת שלו דולקת נצפה.
     */
    _observeStampSize(el){
      if (typeof ResizeObserver !== 'function') return;
      const entry = this._getEntry(el);
      if (!entry || entry.stampObserved) return;
      if (!this._stampSizeObserver) {
        this._stampSizeObserver = new ResizeObserver((records) => {
          for (const rec of records) {
            const node = rec.target;
            if (!node || !node.isConnected) continue;
            if (node.classList.contains('sticky-note')) this._syncStamp(node);
            else {
              const note = node.closest('.sticky-note');
              if (note) this._placeStampLayer(note);
            }
          }
        });
      }
      entry.stampObserved = true;
      for (const node of this._stampObserved(el)) this._stampSizeObserver.observe(node);
    }

    /** מה שהצופה בגודל של החותמת צופה בו — הפתק, והגוף בשתי הצורות שלו. */
    _stampObserved(el){
      return [el, el.querySelector('.sticky-note-tasks'), el.querySelector('.sticky-note-content')].filter(Boolean);
    }

    _unobserveStampSize(el){
      const entry = this._getEntry(el);
      if (!entry || !entry.stampObserved) return;
      entry.stampObserved = false;
      if (!this._stampSizeObserver) return;
      for (const node of this._stampObserved(el)) this._stampSizeObserver.unobserve(node);
    }

    /**
     * **מצב שהגיע מקריאה של השרת** — הפתק המלא (``_reconcileServerNote``) או הדגימה (``_applyVersions``). ``seq`` — המספר
     * של הקריאה (``_nextReadSeq``), **ובלעדיו אין החלה:** פיוס חוזר של פתק שנשמר (``_afterEditExit`` מעביר את
     * ``entry.remote``) מתאר את השרת ברגע שבו הקריאה שלו הגיעה — והחותמת שלו כבר הוחלה אז.
     *
     * **למצב של החותמת מונה משלו, ``entry.stampSeq``** — המספר של המקור שהמצב שבמסך נשען עליו: קריאה, או תשובה של כיבוי
     * או "נראתה" (``_takeStampAnswer``). קריאה ישנה ממנו אינה מחזירה חותמת שכובתה. **מונה נפרד מ-``readSeq``,** כי קריאה
     * שיצאה לפני הכיבוי עדיין טובה לתוכן — הכיבוי לא שינה אותו — ורק החותמת שבה ישנה; והמונה מתעדכן בכל קריאה שמגיעה, גם
     * כשהמצב בה זהה למה שבמסך, כדי שקריאה ישנה יותר שנענתה אחריה לא תחזיר מצב קודם. **ובזמן שבקשה של החותמת באוויר**
     * (``entry.stampInFlight``) קריאות אינן נוגעות בה: התשובה של הבקשה היא שתכריע — אחרת קריאה שיצאה אחרי הלחיצה ונענתה
     * לפני שהשרת כתב הייתה מחזירה את החותמת לרגע. **תשובה שאין בה השדה אינה "אין חותמת"** (U3) — היא נשארת כמו שהיא,
     * ואינה מקדמת את המונה. מחזיר אם משהו השתנה.
     */
    _applyServerStamp(entry, server, seq){
      if (!entry || !entry.el || !entry.data || !server || typeof server !== 'object') return false;
      if (typeof seq !== 'number' || !Number.isFinite(seq)) return false;
      if (entry.stampInFlight > 0) return false;
      if ((entry.stampSeq || 0) > seq) return false;
      if (!Object.prototype.hasOwnProperty.call(server, DECISION_STAMP_ID)) return false;
      entry.stampSeq = seq;
      const next = decisionStampOf(server);
      const cur = decisionStampOf(entry.data);
      if (next.id === cur.id && next.seen === cur.seen) return false;
      entry.data[DECISION_STAMP_ID] = next.id;
      entry.data[DECISION_STAMP_SEEN] = next.seen;
      this._syncStamp(entry.el);
      this._afterRemoteApplied();
      return true;
    }

    /** הכתובת של "נראתה" ושל כיבוי (``mark_decision_stamp_seen``, ``clear_decision_stamp`` ב-``webapp/sticky_notes_api.py``). */
    _stampRequest(el, action, stampId){
      const url = `/api/sticky-notes/note/${encodeURIComponent(String(el.dataset.noteId))}/decision-stamp/${action}`;
      return this._noteActionRequest(url, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ stamp_id: stampId }),
      });
    }

    /**
     * **פעולה של המשתמש על החותמת — "נראתה" או כיבוי — והאחרונה מכריעה.** כל פעולה מקבלת מספר (``entry.stampAction``),
     * והתשובה שלה מוחזרת רק אם אחריה לא התחילה פעולה אחרת; תשובה של פעולה שנדחקה היא ``null``, וגם כשהפתק כבר לא במסך.
     * כך כיבוי שנלחץ בזמן ש"נראתה" עוד באוויר **אינו נבלע** — הוא יוצא מיד, ותשובת ה"נראתה", שיכולה להגיע אחריו עם המצב
     * שלפני הכיבוי, אינה מחזירה את החותמת. **שתי הבקשות יכולות להגיע לשרת בכל סדר:** "נראתה" נכתב רק על הדלקה שעוד דולקת
     * (``decision_stamp_seen_filter``), ולכן אינו מחזיר חותמת שכובתה. ``entry.stampInFlight`` — כמה בקשות באוויר; כל עוד
     * יש, קריאות אינן נוגעות בחותמת (``_applyServerStamp``). הוא יורד ב-``finally``, וההמתנה עצמה חסומה בתקרת הזמן של
     * ``_noteActionRequest`` (``wait-without-own-deadline``).
     */
    async _stampAction(el, entry, action, stampId){
      entry.stampAction = (entry.stampAction || 0) + 1;
      const mine = entry.stampAction;
      entry.stampInFlight = (entry.stampInFlight || 0) + 1;
      let answer;
      try {
        answer = await this._stampRequest(el, action, stampId);
      } finally {
        entry.stampInFlight -= 1;
      }
      if (this.notes.get(String(el.dataset.noteId)) !== entry || entry.stampAction !== mine) return null;
      return answer;
    }

    /**
     * **הנגיעה הראשונה בפתק** — לחיצה בכל מקום בו, או מקש בתוכו (המאזינים ב-``_renderNote``, בשלב הלכידה). חותמת שעוד
     * לא נראתה עפה בקשת קצרה מעל הטקסט לשורת השם (או לטבעת, כשאין שם מקום), ו"נראתה" נשלח לשרת. **המצב משתנה מיד**
     * (``AnimUtils``, הכלל הראשון), ולכן הלחיצה ממשיכה למה שהיא עושה היום — עריכה, גרירה, כפתור. נגיעה בחותמת עצמה
     * כשהיא מעל הטקסט עושה רק את זה: היא אינה כפתור.
     *
     * **נגיעה בכפתור של החותמת — בשורת השם או בטבעת — אינה "נראתה":** הלחיצה שלה היא כיבוי (``_clearStamp``), והכיבוי
     * מוחק גם את "נראתה". בפתק ממוזער החותמת שעוד לא נראתה כבר יושבת שם ככפתור (``stampPlacement``), ובלי זה הנגיעה
     * הייתה שולחת "נראתה" לפני הכיבוי — שתי בקשות על לחיצה אחת.
     */
    _onStampTouch(el, ev){
      const entry = this._getEntry(el);
      if (!entry || !entry.data) return;
      const target = ev && ev.target;
      if (target && typeof target.closest === 'function' && target.closest('.sticky-stamp-title, .sticky-stamp-ring')) return;
      const state = decisionStampOf(entry.data);
      if (!state.id || state.seen) return;
      const over = el.querySelector('.sticky-stamp-over');
      const from = over ? over.getBoundingClientRect() : null;
      // המצב משתנה לפני התשובה, ואינו חוזר כשהבקשה נכשלת — המשתמש כבר ראה אותה (``_sendStampSeen``).
      entry.data[DECISION_STAMP_SEEN] = true;
      const where = this._syncStamp(el);
      if (from) this._stampLand(el, from, where);
      this._sendStampSeen(el, entry, state.id);
    }

    /**
     * "נראתה" לשרת — על ההדלקה שהמסך הציג. **בקשה שנכשלה אינה מחזירה את החותמת מעל הטקסט:** המשתמש כבר ראה אותה, והשרת
     * ימשיך להחזיק "לא נראתה" עד הנגיעה הבאה — הקריאה הבאה של הפתק תציג אותה שוב מעל הטקסט, כי זה מה שהשרת זוכר.
     */
    async _sendStampSeen(el, entry, stampId){
      const answer = await this._stampAction(el, entry, 'seen', stampId);
      if (!answer) return;
      if (!answer.ok) {
        console.warn('sticky notes: marking the decision stamp as seen failed', el.dataset.noteId, answer.status);
        return;
      }
      this._takeStampAnswer(entry, answer);
    }

    /**
     * **כיבוי** — לחיצה על החותמת בשורת השם או בטבעת. בלי אישור ובלי חלון (החלטת המשתמש): החותמת ננעצת ונעלמת מיד,
     * והבקשה יוצאת ברקע, על ההדלקה שהמסך הציג — **גם כש"נראתה" עוד באוויר** (``_stampAction``). **התשובה מכריעה:** סוכן
     * הדליק שוב בינתיים — החותמת חוזרת מעל הטקסט (``relit``); הבקשה נכשלה — החותמת חוזרת למקומה, עם הודעה; הפתק נמחק —
     * הודעה, והדגימה מורידה אותו.
     */
    async _clearStamp(el, btn){
      const entry = this._getEntry(el);
      if (!entry || !entry.data) return;
      const state = decisionStampOf(entry.data);
      if (!state.id) return;
      const from = btn && typeof btn.getBoundingClientRect === 'function' ? btn.getBoundingClientRect() : null;
      entry.data[DECISION_STAMP_ID] = null;
      entry.data[DECISION_STAMP_SEEN] = false;
      this._syncStamp(el);
      if (from) this._stampPress(el, from);
      const answer = await this._stampAction(el, entry, 'clear', state.id);
      if (!answer) return;
      if (!answer.ok) {
        if (answer.status === 404) {
          this._notify('הפתק כבר לא קיים.', 'info');
          return;
        }
        entry.data[DECISION_STAMP_ID] = state.id;
        entry.data[DECISION_STAMP_SEEN] = state.seen;
        this._syncStamp(el);
        this._notify('כיבוי החותמת נכשל. נסו שוב.', 'error');
        return;
      }
      this._takeStampAnswer(entry, answer);
      if (answer.outcome === 'relit') {
        this._notify('בינתיים סוכן הדליק את החותמת שוב — יש בפתק החלטות חדשות.', 'info');
      }
    }

    /**
     * המצב שבתשובה של "נראתה" או של כיבוי — כמו שהמסד מחזיק אותו. תשובה בלי המצב משאירה את מה שבמסך (U3). **מבט טרי על
     * החותמת בלבד:** קריאה שיצאה לפני כן אינה מחזירה מצב קודם (``entry.stampSeq``), אבל התוכן שלה עדיין נקלט — הכיבוי
     * וה"נראתה" אינם נוגעים בו, ולכן אין כאן ``_markServerObserved``.
     */
    _takeStampAnswer(entry, answer){
      if (!answer || !Object.prototype.hasOwnProperty.call(answer, DECISION_STAMP_ID)) return;
      entry.stampSeq = this._nextReadSeq();
      const next = decisionStampOf(answer);
      entry.data[DECISION_STAMP_ID] = next.id;
      entry.data[DECISION_STAMP_SEEN] = next.seen;
      this._syncStamp(entry.el);
      this._afterRemoteApplied();
    }

    /**
     * רוח של החותמת בתוך השכבה, במלבן ``rect`` (מלבן שנמדד ב-``getBoundingClientRect``). **המיקום הוא הפרש בין שני
     * מלבנים שנמדדו** — היעד מול השכבה — ולכן ``left``/``top`` פיזיים כאן נכונים בכל כיוון של העמוד (H7: מה שאסור הוא
     * נוסחה שמניחה שהציר מתחיל משמאל, ולא מלבן שנמדד).
     */
    _stampGhost(el, rect){
      const layer = this._stampLayer(el);
      const base = layer.getBoundingClientRect();
      const ghost = this._buildStampFace(createEl('span', 'sticky-stamp sticky-stamp-ghost', { 'aria-hidden': 'true' }));
      ghost.style.left = `${rect.left - base.left}px`;
      ghost.style.top = `${rect.top - base.top}px`;
      // הגודל דרך ``--stamp-size`` ולא ``width``: ממנו נגזרים גם ה-``?`` והצל (``.sticky-stamp`` ב-CSS).
      if (typeof ghost.style.setProperty === 'function') ghost.style.setProperty('--stamp-size', `${rect.width}px`);
      layer.appendChild(ghost);
      return ghost;
    }

    /**
     * מוריד אלמנט כשהאנימציה שלו נגמרת או בוטלה — שום דבר לא נשאר אחרי הסוף (``AnimUtils``, הכלל השני). **שני הענפים של
     * ``finished``:** ביטול דוחה אותה ב-``AbortError`` ("Reject the current finished promise with a DOMException named
     * \"AbortError\"", Web Animations 1, §4.4.14, https://www.w3.org/TR/web-animations-1/#canceling-an-animation-section),
     * ורוח שהאנימציה שלה בוטלה הייתה נשארת בשכבה אילו רק ההצלחה הייתה מורידה אותה.
     */
    _removeWhenDone(node, anim){
      const drop = () => { node.remove(); };
      if (anim && anim.finished && typeof anim.finished.then === 'function') anim.finished.then(drop, drop);
      else drop();
    }

    /**
     * **הקשת לשורת השם** (או לטבעת): רוח שמתחילה במלבן של החותמת שמעל הטקסט, ועפה בקשת קצרה אל המקום החדש, שכבר
     * מוצג — מוסתר רק לאורך הטיסה, באנימציה בלי ``fill``. בסוף — ניצוצות (``spark-badge`` של finesse, ``_stampSparks``).
     */
    _stampLand(el, fromRect, where){
      const AU = window.AnimUtils;
      if (!AU || typeof AU.canAnimate !== 'function' || !AU.canAnimate(el) || !AU.MOTION || !AU.MOTION.stampFlight) return;
      const target = where === 'title' ? el.querySelector('.sticky-stamp-title')
        : where === 'ring' ? el.querySelector('.sticky-stamp-ring') : null;
      if (!target || !fromRect || !fromRect.width) return;
      const to = target.getBoundingClientRect();
      if (!to.width || !to.height) return;
      const t = AU.MOTION.stampFlight;
      const ghost = this._stampGhost(el, to);
      const d = AU.rectDelta(to, fromRect);
      const lift = Number(t.lift) || 0;
      const flight = ghost.animate([
        { transform: `translate(${d.dx}px, ${d.dy}px) scale(${d.sx}, ${d.sy})` },
        { transform: `translate(${d.dx / 2}px, ${d.dy / 2 - lift}px) scale(${(d.sx + 1) / 2}, ${(d.sy + 1) / 2})`, offset: 0.5 },
        { transform: 'none' },
      ], { duration: t.duration, easing: t.easing });
      this._removeWhenDone(ghost, flight);
      // היעד כבר במקומו (המצב השתנה מיד) — הוא רק אינו נראה עד שהרוח נוחתת בו.
      target.animate([{ opacity: 0 }, { opacity: 0 }], { duration: t.duration });
      this._stampSparks(el, to, t.duration);
    }

    /**
     * **ניצוצות סביב החותמת כשהיא נוחתת** — ``spark-badge`` של finesse (נקרא דרך ``get_component``, 15.12.2026): ארבעה-עשר
     * ניצוצות שחגים במסלול אליפטי סביב התווית (הגובה פי 0.55 מהרוחב), כל אחד ברדיוס, במהירות ובבהירות משלו, ומהבהבים.
     * מהרכיב נלקחה התנועה — הזוויות, היחסים בין הרדיוסים והמהירויות וההבהוב — ולא הקנבס והצבע: כאן כל ניצוץ הוא נקודה
     * בדיו של החותמת, באנימציה של ``Element.animate`` שנגמרת (``MOTION.stampSpark``), ולא לולאה אינסופית.
     */
    _stampSparks(el, rect, delay){
      const AU = window.AnimUtils;
      const t = AU && AU.MOTION && AU.MOTION.stampSpark;
      if (!t) return;
      const layer = this._stampLayer(el);
      const base = layer.getBoundingClientRect();
      const cx = rect.left - base.left + rect.width / 2;
      const cy = rect.top - base.top + rect.height / 2;
      const unit = Math.max(rect.width, rect.height) / 2;
      const seconds = t.duration / 1000;
      for (let i = 0; i < t.count; i += 1) {
        const a = (i / t.count) * Math.PI * 2;
        const r = unit * (1.15 + (i % 4) * 0.25);
        const speed = 0.6 + (i % 3) * 0.35;
        const glow = 0.4 + (i % 5) * 0.12;
        const spark = createEl('span', 'sticky-stamp-spark', { 'aria-hidden': 'true' });
        spark.style.left = `${cx}px`;
        spark.style.top = `${cy}px`;
        layer.appendChild(spark);
        const frames = [];
        for (let k = 0; k <= 6; k += 1) {
          const time = (k / 6) * seconds;
          const ang = a + time * speed * 3;
          const twinkle = 0.5 + 0.5 * Math.sin(time * 9 + a * 7);
          const fade = Math.min(1, k, 6 - k);
          frames.push({
            transform: `translate(${Math.cos(ang) * r}px, ${Math.sin(ang) * r * 0.55}px)`,
            opacity: glow * twinkle * fade,
          });
        }
        this._removeWhenDone(spark, spark.animate(frames, {
          duration: t.duration, easing: t.easing, delay: Number(delay) || 0, fill: 'backwards',
        }));
      }
    }

    /**
     * **הנעיצה בכיבוי**: רוח במלבן של החותמת שנלחצה — שכבר ירדה מהפתק — ננעצת ונעלמת בהדרגה (``MOTION.stampPress``,
     * ``stampFade``). בגדלים הקטנים אותה תנועה בקנה מידה קטן יותר — ביחס ל-44 פיקסלים, כמו הריחוף ב-CSS (``stamp-hover``).
     */
    _stampPress(el, rect){
      const AU = window.AnimUtils;
      if (!AU || typeof AU.canAnimate !== 'function' || !AU.canAnimate(el) || !AU.MOTION || !AU.MOTION.stampPress) return;
      if (!rect || !rect.width) return;
      const ghost = this._stampGhost(el, rect);
      const k = rect.width / 44;
      const press = AU.MOTION.stampPress;
      const fade = AU.MOTION.stampFade;
      ghost.animate([
        { transform: `translateY(${-12 * k}px) rotate(-14deg) scale(1.12)` },
        { transform: 'translateY(0) rotate(-10deg) scale(.9)', offset: 0.6 },
        { transform: 'rotate(-10deg)' },
      ], { duration: press.duration, easing: press.easing });
      this._removeWhenDone(ghost, ghost.animate([{ opacity: 1 }, { opacity: 0 }], {
        duration: fade.duration, easing: fade.easing, delay: press.duration, fill: 'backwards',
      }));
    }

    /**
     * פותח פתק מעל הכרטיסים של העמוד — **אותו רכיב פתק**, במרכז המסך. ``note`` הוא מה שהשרת
     * החזיר לפתק אחד: ``GET /api/sticky-notes/archive/<id>`` בארכיון, ו-
     * ``GET /api/sticky-notes/files-page/<id>`` בעמוד הקבצים. פתק אחד בכל פעם: פתיחה סוגרת את
     * הקודם — אלא אם יש בו שמירה בתור או באוויר, שינוי שלא נשמר או החלטה פתוחה (``_dropOpenOverlay``, שאינו מנסה
     * לשמור). אז הוא נשאר, והוא מה שמוחזר: מי שקורא כאן אינו יכול להניח שהתור נשלח.
     *
     * הגודל הוא הגודל השמור, מצומצם למסך באותם גבולות שכל מסלול הצפה משתמש בהם
     * (``_viewportFitBounds``), והמיקום — מרכז המסך, בכל פתיחה (הוא אינו נשמר: ``_queueSave``).
     * הפתק מקבל ``role="dialog"`` והמיקוד: מעל הכרטיסים הוא החלון היחיד, והעמוד מסמן את תוכן
     * העמוד ``inert`` בזמן שהוא פתוח.
     *
     * ``opts.threadsUnavailable`` — השרת לא הצליח לקרוא את השרשורים (``threads_unavailable``):
     * 💬 אומר "לא נטענו" ולא "אין". ``opts.threadId`` — שרשור לפתוח, מקישור עמוק (התראת
     * תגובה); כשל בפתיחתו נרשם ואינו מבטל את פתיחת הפתק, כמו ב-``_maybeScrollToNoteFromUrl``.
     */
    openOverlayNote(note, opts){
      if (!this.overlayMode || !note || !note.id) return null;
      // הפתק הפתוח לא ירד (שינוי שלא נשמר, או החלטה פתוחה) — הוא נשאר הפתק הפתוח, והעמוד מקבל אותו כדי
      // שהרקע יישאר מוצג (העמוד מסתיר את הרקע כשהפתיחה מחזירה ``null``).
      if (this._openOverlay && !this._dropOpenOverlay()) {
        const kept = this.notes.get(this._openOverlay.id);
        return kept ? kept.el : null;
      }
      const box = this._viewportBox();
      const intent = {
        width: finiteOrNull(note.size && note.size.width) || NOTE_FALLBACK_W,
        height: finiteOrNull(note.size && note.size.height) || NOTE_FALLBACK_H,
      };
      const fitted = this._fitSizeToBounds(intent, this._viewportFitBounds());
      const scroll = getScrollOffsets();
      const left = Math.max(NOTE_EDGE_GAP, Math.round((box.width - fitted.width) / 2));
      const top = Math.max(NOTE_TOP_GAP, Math.round((box.height - fitted.height) / 2));
      const data = Object.assign({}, note, {
        size: intent,
        position: { x: left + scroll.x, y: top + scroll.y },
        is_minimized: false,
      });
      const el = this._renderNote(data, false);
      el.classList.add('is-overlay-open');
      el.setAttribute('role', 'dialog');
      el.setAttribute('aria-modal', 'true');
      el.setAttribute('aria-label', String(note.title || '') || (this.filesPageMode ? 'פתק נעוץ' : 'פתק מהארכיון'));
      el.setAttribute('tabindex', '-1');
      this._openOverlay = { id: String(note.id) };
      this._raiseToFront(el);
      el.focus({ preventScroll: true });
      if (opts && opts.threadsUnavailable === true) this._markThreadsUnavailable();
      if (opts && opts.threadId) {
        try { this._openThread(el, String(opts.threadId)); }
        catch (err) { console.warn('sticky note: opening the linked thread failed', opts.threadId, err); }
      }
      return el;
    }

    /**
     * סוגר את הפתק הפתוח — הוא חוזר לכרטיס שלו. "—" בפתק, ``Escape``, ולחיצה על הרקע כשהפתק אינו
     * בעריכה (בעריכה הלחיצה הראשונה רק יוצאת ממנה — ``_onOverlayBackdropClick``).
     *
     * **``flush`` לפני ההסרה**: עריכה שעוד בתור נשלחת, ורק אז הפתק יורד. העמוד מקבל את השם
     * והצבע העדכניים (``onOverlayNoteClosed``) כדי לעדכן את הכרטיס, ו-``toRect`` — אם העמוד
     * מסר את מלבן הכרטיס — מכווץ את הפתק אל הכרטיס לפני ההסרה.
     */
    async closeOverlayNote(opts){
      const cur = this._openOverlay;
      if (!cur) return;
      this._openOverlay = null;
      const entry = this.notes.get(cur.id);
      if (!entry || !entry.el) {
        if (this._onOverlayNoteClosed) this._onOverlayNoteClosed({ id: cur.id });
        return;
      }
      // **הפתק נשאר פתוח** כשעדכון מהשרת מחכה בו להחלטה, או כשהשמירה שלו לא נקלטה — הכרעת המשתמש: פתק
      // לא יורד מהמסך עם שינוי שהשרת לא קיבל. העמוד אינו מקבל ``onOverlayNoteClosed``, ולכן הרקע נשאר.
      const why = await this._settleBeforeLeaving(entry.el);
      if (why !== 'ok') {
        if (this._openOverlay === null && this.notes.get(cur.id) === entry) this._openOverlay = cur;
        this._explainCannotLeave(why, 'לסגור אותו');
        return;
      }
      // ``color`` כ-``hex``: הרשומה מחזיקה מזהה מהפלטה אחרי בחירה בבורר, או ``hex`` כמו שהשרת
      // שלח, ו-``noteColorHex`` היא התשובה היחידה לשתי הצורות — אותה שהפתק עצמו נצבע בה.
      const summary = {
        id: cur.id,
        title: String((entry.data && entry.data.title) || ''),
        color: noteColorHex(entry.data && entry.data.color),
      };
      const toRect = opts && typeof opts.toRect === 'function' ? opts.toRect(cur.id) : null;
      await this._shrinkInto(entry.el, toRect);
      // הפתק רק נסגר — הוא עדיין בשרת, וטיוטה ששמירה קודמת שלו עוד יכולה לנחות נשארת (``_removeNoteLocally``).
      this._removeNoteLocally(entry.el, { stillOnServer: true });
      if (this._onOverlayNoteClosed) this._onOverlayNoteClosed(summary);
    }

    /**
     * הפתק מתכווץ אל הכרטיס שלו — **הפרש בין שני מלבנים שנמדדו** (``AnimUtils.rectDelta``
     * ב-``utils/animations.js``), ולכן נכון ב-RTL וב-LTR (H7). בלי מלבן יעד, כשאי אפשר להנפיש
     * (``AnimUtils.canAnimate``: אין ``animate``, או שהמשתמש ביקש פחות תנועה), או בעמוד שלא
     * טען את ``utils/animations.js`` — אין אנימציה, והפתק פשוט יורד.
     */
    async _shrinkInto(el, toRect){
      const AU = window.AnimUtils;
      if (!toRect || !AU || !AU.canAnimate || !AU.canAnimate(el)) return;
      const from = el.getBoundingClientRect();
      if (!from.width || !from.height || !toRect.width || !toRect.height) return;
      const { dx, dy, sx, sy } = AU.rectDelta(from, toRect);
      const anim = el.animate([
        { transform: 'none', opacity: 1 },
        { transform: `translate(${dx}px, ${dy}px) scale(${sx}, ${sy})`, opacity: 0.35 },
      ], { duration: ARCHIVE_CLOSE_MS, easing: 'ease-in' });
      try { await anim.finished; } catch(_) { /* האנימציה בוטלה — ממשיכים להסרה */ }
    }

    /**
     * מתג המיזעור של ``—``, עם אנימציה: הפתק מתקפל לשורת הכותרת בקפיץ, ונפתח בחזרה לגודל
     * שלו כשהתוכן מופיע בהדרגה. התזמונים — ``AnimUtils.MOTION.noteFold`` ו-``noteContent``.
     *
     * **המחלקה מתחלפת מיד** (``AnimUtils.animateHeight`` מריץ את ההחלפה בתוכו, באותו רגע),
     * ולכן כל מה שהקורא עושה אחריה — סגירת החיפוש והשרשורים, השבתת הכפתורים, השמירה — רואה את
     * המצב החדש כמו בלי אנימציה. לחיצה נוספת באמצע ממשיכה מהגובה שרואים.
     *
     * **רק הגובה זז, לא המיקום.** המיקום נשמר מהמלבן של הפתק (``_notePayloadFromEl``), ולכן
     * אין כאן ``transform`` על הפתק: שמירה שהייתה רצה באמצע הייתה קוראת מיקום מוזז.
     *
     * רק הלחיצה של המשתמש עוברת כאן. פתיחה מתוך הקוד (``_expandMinimized``) נשארת מיידית, ובעמוד
     * שלא טען את ``utils/animations.js`` המחלקה פשוט מתחלפת.
     */
    _toggleMinimizedAnimated(el){
      const AU = window.AnimUtils;
      // החותמת "הוחלט בלעדיך" עוברת עם המצב, מיד — לפתק ממוזער אין גוף (``stampPlacement``).
      const flip = () => { el.classList.toggle('is-minimized'); this._syncStamp(el); };
      if (!AU || !AU.animateHeight) { flip(); return; }
      AU.animateHeight(el, flip, AU.MOTION.noteFold);
      if (el.classList.contains('is-minimized')) return;
      // הגוף שהמיזעור הסתיר — התצוגה או ה-textarea, ורשימת המשימות — מופיע בהדרגה. רק מה
      // שמוצג באמת: ``getClientRects`` ריק על ``display: none``.
      const shown = Array.from(el.querySelectorAll(':scope > .sticky-note-content, :scope > .sticky-note-tasks'))
        .filter((node) => node.getClientRects().length > 0);
      AU.play(shown, [{ opacity: 0 }, { opacity: 1 }], AU.MOTION.noteContent);
    }

    /**
     * מוריד מיד את הפתק הפתוח, בלי אנימציה ובלי הודעה לעמוד — לפני פתיחת פתק אחר. מחזיר אם ירד.
     *
     * **לא כשיש לו שינוי שעוד לא נשמר או החלטה פתוחה** — אותו כלל של ``closeOverlayNote``. כאן אין זמן
     * להמתין לשמירה (הפתיחה סינכרונית), ולכן כל שמירה בתור או באוויר עוצרת. בפועל העמוד אינרטי בזמן שפתק
     * פתוח, וזו רשת ביטחון ולא מסלול רגיל.
     */
    _dropOpenOverlay(){
      const cur = this._openOverlay;
      const entry = cur ? this.notes.get(cur.id) : null;
      if (!entry || !entry.el) { this._openOverlay = null; return true; }
      if (this._isSaveHeld(cur.id) || this._hasUnsavedLocalEdits(cur.id)) {
        this._explainCannotLeave(this._isSaveHeld(cur.id) ? this._heldReason(cur.id) : 'unsaved', 'לפתוח פתק אחר');
        return false;
      }
      this._openOverlay = null;
      this._removeNoteLocally(entry.el, { stillOnServer: true });
      return true;
    }

    /**
     * הפתק הפתוח עזב את העמוד — נמחק, הועבר לארכיון או הוסר מעמוד הקבצים, אחרי שהשרת אישר —
     * והעמוד מוריד את הכרטיס.
     */
    _overlayNoteGone(id){
      if (this._openOverlay && this._openOverlay.id === String(id)) this._openOverlay = null;
      if (this._onOverlayNoteGone) this._onOverlayNoteGone(String(id));
    }

    /** האם הפתק בעריכה — של התוכן או של השם. מהרשומה (``entry.editing``, ``entry.titleEditing``). */
    _isNoteEditing(entry){
      return !!(entry && (entry.editing === true || entry.titleEditing === true));
    }

    /**
     * נגיעה ברקע של הפתק הפתוח — **השלב הראשון: נזכרים אם הפתק היה בעריכה ברגע הנגיעה.**
     *
     * העמוד סוגר את הפתק ב-``click``, אבל עד ה-``click`` הדפדפן כבר העביר את הפוקוס (ברירת המחדל של
     * ``mousedown``), כלומר ה-``blur`` של העריכה כבר רץ ו-``entry.editing`` כבר ``false``. לכן המצב
     * נקרא כאן, ב-``pointerdown`` שקודם להעברת הפוקוס, ונשמר על הפתק הפתוח עד ה-``click``.
     */
    _onOverlayBackdropPress(ev){
      const cur = this._openOverlay;
      if (!cur || !isOverlayBackdrop(ev.target)) return;
      cur.pressedWhileEditing = this._isNoteEditing(this.notes.get(cur.id));
    }

    /**
     * **השלב השני: בעריכה, הנגיעה רק יוצאת מהעריכה, והפתק נשאר פתוח** (הכרעת המשתמש — נגיעה בטעות
     * מחוץ לפתק לא תסגור אותו, ובכל משטח אחר נגיעה מחוץ לפתק היא הדרך לחזור מעריכה לתצוגה).
     *
     * הנגיעה מסומנת כמטופלת (``preventDefault``), והעמוד סוגר רק נגיעה שלא טופלה — **אותו חוזה כמו
     * ``Escape``**, שהעמוד סוגר רק אם רכיב בפתק לא טיפל בו (``defaultPrevented``). בעריכה = עריכת
     * התוכן או עריכת השם, גם בפתק טקסט רגיל שאין לו תצוגה מרונדרת (הכרעת המשתמש). מה שעדיין בעריכה
     * ב-``click`` — דפדפן שלא העביר פוקוס בנגיעה על אלמנט שאינו ניתן למיקוד — יוצא ממנה כאן, ושני
     * ה-``blur`` עושים את מה שהם עושים בכל יציאה מעריכה: התצוגה נבנית, והשינוי נשמר.
     */
    _onOverlayBackdropClick(ev){
      const cur = this._openOverlay;
      if (!cur || !isOverlayBackdrop(ev.target)) return;
      const entry = this.notes.get(cur.id);
      const pressedWhileEditing = cur.pressedWhileEditing === true;
      cur.pressedWhileEditing = false;
      if (!pressedWhileEditing && !this._isNoteEditing(entry)) return;
      ev.preventDefault();
      if (!entry || !entry.el) return;
      const el = entry.el;
      if (entry.titleEditing) this._setTitleEditing(el, false);
      if (entry.editing) {
        const textarea = el.querySelector('.sticky-note-content');
        if (textarea) textarea.blur();
      }
      // המיקוד עובר לפתק — הוא החלון שפתוח — ולא נשאר על ``body``, שהעמוד שמתחתיו ``inert``.
      el.focus({ preventScroll: true });
    }

      // הנקודה שממנה נמדדים ``position.x/y`` של פתק, בקואורדינטות של אזור
      // התצוגה.
      //
      // **זה שורש הבאג "הפתק זז קצת למטה בכל רענון".** השמירה חישבה תמיד
      // קואורדינטות של המסמך (``rect + scroll``), אבל פתק במצב ``surface``
      // ממוקם ``absolute`` בתוך הקונטיינר — כלומר הדפדפן קורא בדיוק את
      // אותם מספרים ביחס למשטח הלוח. בקובץ שני המרחבים חופפים, כי
      // הקונטיינר הוא ה-body והוא לא ממוקם; בלוח המשטח מתחיל כמה מאות
      // פיקסלים מתחת לראש המסמך, והפתק ירד בדיוק בהפרש הזה בכל שמירה.
      //
      // מסלול הקובץ יוצא ביט-זהה: כל ענף שאינו קונטיינר ממוקם מחזיר
      // ``-scroll``, ואז ``rect.left - (-scroll.x)`` הוא בדיוק החישוב הישן.
      /**
       * הגולל הפנימי של המשטח, או ``null`` אם אין כזה.
       *
       * **המנהל אינו יודע לאתר אותו בעצמו, ובכוונה.** מי שמכיר את מבנה
       * התצוגה — ``repo-notes.js`` בדפדפן הריפו — מזריק פותר דרך
       * ``opts.scroller``, בדיוק כמו ``container`` ו-``anchorHost``.
       * סלקטורים של ``CodeMirror`` או של תצוגת ה-Markdown בתוך המנהל
       * הגנרי היו הופכים כל שינוי מחלקה אצל הרנדרר לשבירה שקטה של
       * מיקום הפתקים, במקום ליפול אצל מי שאחראי עליו.
       *
       * הפותר נקרא בכל פעם מחדש ולא נשמר: ``CodeMirror`` נבנה מחדש בכל
       * קובץ, ומתג ה-Markdown מחליף בין שני פאנלים שונים.
       */
      _innerScroller(){
        try {
          return (this._scrollerResolver && this._scrollerResolver()) || null;
        } catch(_) { return null; }
      }

      /**
       * ההיסט בין מרחב האחסון למרחב הרינדור, בפיקסלים.
       *
       * פתק ריפו במצב ``surface`` נשמר במרחב **התוכן** — המקום שלו בתוך
       * הקובץ — ומרונדר במרחב **הקונטיינר**. ההפרש הוא מיקום הגולל בתוך
       * הקונטיינר פחות כמה כבר נגללנו בו.
       *
       * בכל שאר המקרים (לוח, קובץ, מצב ``screen``) אין גולל פנימי וההיסט
       * הוא אפס — כלומר ההתנהגות שלהם אינה משתנה כלל.
       */
      _surfaceScrollShift(){
        const none = { x: 0, y: 0 };
        try {
          const sc = this._innerScroller();
          if (!sc || !this.container || !this.container.getBoundingClientRect) return none;
          const cr = this.container.getBoundingClientRect();
          const sr = sc.getBoundingClientRect();
          const x = (sr.left - cr.left) - (sc.scrollLeft || 0);
          const y = (sr.top - cr.top) - (sc.scrollTop || 0);
          return {
            x: Number.isFinite(x) ? x : 0,
            y: Number.isFinite(y) ? y : 0,
          };
        } catch(_) { return none; }
      }

      /**
       * הטווח האופקי, במרחב האחסון, שבו פתק משטח בדפדפן הריפו נשאר במקום
       * שבו הונח — או ``null``, ואז ``_clampToSurface`` מצמיד לרוחב הקונטיינר.
       *
       * **בלוח המשטח הוא הקונטיינר**, והוא אינו נגלל לרוחב: פתק מעבר לקצה
       * אבוד, ולכן רוחב הקונטיינר הוא הגבול הנכון שם. **בדפדפן הריפו המשטח
       * הוא התוכן של הגולל הפנימי**, ושורה ארוכה נגללת לרוחב — פתק מעל
       * סוף שורה ארוכה נגיש, כי גוללים אליו. ההצמדה במרחב האחסון השתמשה
       * ברוחב הקונטיינר גם כאן, ולכן פתק שנגרר בזמן גלילה אופקית קפץ
       * בגלילה הבאה, ופתק חדש בתוכן שנגלל ימינה נחסם אל מחוץ למה שרואים
       * (שניהם נמדדים ב-``tests/test_repo_notes_browser.py``).
       *
       * **הטווח הוא כל מה שהגרירה מסוגלת להניח, בכל מיקום גלילה.** הגרירה
       * מצמידה את ``style.left`` דרך ``_clampToSurface`` בלי טווח, כלומר
       * למסגרת: ``[0, clientWidth]`` של הקונטיינר. מיקום שמור ``x`` מרונדר
       * ב-``x + shift.x``, כש-``shift.x`` הוא ``d`` (המרחק של הגולל
       * מהקונטיינר) פחות ``scrollLeft`` (``_surfaceScrollShift``). האיחוד של
       * המסגרת על כל מיקומי הגלילה, במרחב האחסון, הוא הטווח. גבול צר מזה
       * מזיז בגלילה הבאה פתק שהמשתמש הניח בתוך המסגרת: קופסת ה-client של
       * הגולל עצמו צרה מהמסגרת בתצוגת ה-Markdown (ה-``margin`` וה-``border``
       * של ``.markdown-preview-container`` ב-``markdown-preview.css``), ופתק
       * שנגרר אל הקצה הימני — שם הטקסט העברי מתחיל — קפץ שמאלה ברוחב שלהם
       * (נמדד באותו קובץ בדיקה).
       *
       * **הכיוון קובע לאיזה צד יש עודף.** בגולל ``rtl`` ה-``scrollLeft``
       * הוא 0 בקצה הימני ונעשה שלילי בגלילה שמאלה (MDN, ‏Element.scrollLeft),
       * כלומר העודף נמצא במיקומים שליליים. השרת מצמיד מיקום שלילי ל-0
       * (``note_position_fields`` ב-``sticky_notes_target.py``), ולכן בכיוון
       * הזה הטווח אינו מתרחב — אחרת מה שמוצג לא היה מה שנשמר. בגולל
       * ``ltr`` — ``CodeMirror``, שהקוד בו משמאל לימין — העודף מימין.
       * ומאותה סיבה הקצה השמאלי של הטווח אינו שלילי לעולם, גם כשהמסגרת
       * מתחילה לפני ראשית האחסון — בתצוגת ה-Markdown, ברוחב השוליים
       * השמאליים. פתק שנגרר אל השוליים האלה עדיין זז מהם בגלילה הבאה,
       * כפי שזז לפני הטווח הזה: הגרירה אינה מכירה את הגבול של השרת.
       *
       * ``scroller`` ו-``shift`` מגיעים מ-``_updatePinnedForScroll``, שכבר
       * מחזיק אותם; בלעדיהם הם נמדדים כאן.
       */
      _surfaceReach(scroller, shift){
        if (!this._innerScrollSurface) return null;
        const sc = scroller || this._innerScroller();
        const c = this.container;
        if (!sc || !c) return null;
        const frame = c.clientWidth;
        // מסגרת שעוד אין לה רוחב (לא נפרסה) אינה מגדירה טווח — אותו נימוק
        // כמו הבדיקה על הקונטיינר ב-``_clampToSurface``.
        if (!(Number.isFinite(frame) && frame > 0)) return null;
        const d = (shift || this._surfaceScrollShift()).x + (sc.scrollLeft || 0);
        const slack = Math.max(0, (Number(sc.scrollWidth) || 0) - (Number(sc.clientWidth) || 0));
        // הכיוון: מה שהדפדפן חישב לאלמנט — או, בגולל שאינו אלמנט, מה שהגולל מצהיר ב-``direction``. גולל כזה
        // הוא המסגרת של תצוגת ה-HTML (``html-preview-notes.js``): התוכן שלה במקור אחר, ו-``getComputedStyle``
        // אינו מגיע אליו. לאלמנט אין מאפיין ``direction``, ולכן הבדיקה אינה משנה דבר בדפדפן הריפו.
        const dir = (typeof sc.direction === 'string') ? sc.direction : getComputedStyle(sc).direction;
        const rtl = dir === 'rtl';
        return { left: Math.max(0, -d - (rtl ? slack : 0)), right: frame - d + (rtl ? 0 : slack) };
      }

      /**
       * מסתיר פתק נעוץ שנגלל אל מחוץ לתחום הנראה של הגולל.
       *
       * בלי זה הפתק היה ממשיך לצוף מעל שורת הכפתורים והכותרת כשגוללים
       * רחוק — ``absolute`` בקונטיינר אינו נחתך ע"י הגולל הפנימי, כי הוא
       * אינו יושב בתוכו.
       *
       * ``visibility`` ולא ``display``: הפתק נשאר מדיד, כך שגרירה
       * ושמירה שקורות באותו רגע אינן מקבלות מלבן אפס.
       */
      _updatePinnedVisibility(el, scrollerRect){
        try {
          if (!el || !el.style) return;
          let sr = scrollerRect;
          if (!sr) {
            const sc = this._innerScroller();
            if (!sc) return;
            sr = sc.getBoundingClientRect();
          }
          const er = el.getBoundingClientRect();
          const out = (er.bottom < sr.top) || (er.top > sr.bottom);
          el.style.visibility = out ? 'hidden' : '';
        } catch(_) {}
      }

      /** מרענן את כל הפתקים הנעוצים אחרי גלילה פנימית. */
      /**
       * ממקם מחדש את הפתקים הנעוצים — קרס ציבורי לצרכן.
       *
       * הגלילה מטפלת בעצמה, אבל **החלפת הגולל** אינה מייצרת אירוע גלילה:
       * מעבר בין תצוגת קוד לתצוגת Markdown מחליף פאנל, והפתקים היו
       * נשארים על ההיסט של הקודם עד שהמשתמש גולל שוב. מי שיודע שהתצוגה
       * התחלפה (``repo-notes``) קורא לכאן.
       */
      refreshPinned(){ this._updatePinnedForScroll(); }

      _updatePinnedForScroll(){
        try {
          if (!this._innerScrollSurface) return;
          const sc = this._innerScroller();
          if (!sc) return;
          // **שני חישובי פריסה לאירוע, לא שניים לכל פתק.** קריאת
          // ``getBoundingClientRect`` מכריחה את הדפדפן לחשב פריסה, ובגלילה
          // רציפה זה קורה בכל פריים. מאותה סיבה גם הטווח האופקי נמדד כאן
          // פעם אחת, ולא בכל פתק.
          const shift = this._surfaceScrollShift();
          const posCtx = {
            shift,
            scrollerRect: sc.getBoundingClientRect(),
            reach: this._surfaceReach(sc, shift),
          };
          this._reapplyPinnedLayout(posCtx);
        } catch(_) {}
      }

      /**
       * מחיל מחדש מצב מיקום על כל הפתקים הנעוצים למשטח.
       *
       * **למה זה חייב מסלול משלו.** ``_reflowWithinViewport`` מדלג על
       * ``is-pinned`` בכוונה — המיקום של פתק משטח נמדד במרחב המשטח ולא
       * במסך, והצמדה לפי ה-viewport הייתה מזיזה אותו למקום שגוי.
       * ``_applyPositionMode`` היא הפונקציה היחידה שמצמצמת פתק משטח
       * לרוחב המשטח, ולכן כל שינוי גבולות חייב לעבור דרך כאן.
       *
       * בלי זה, לוח שנטען במסך רחב ואז סובב נשאר עם פתקים ברוחב הישן:
       * הם גולשים מעבר לקצה, והידית שלהם יוצאת מהמסך — כלומר הפתק אינו
       * ניתן לחילוץ, וזה בדיוק התסמין שכל התיקון הזה בא לפתור.
       *
       * הכוונה אינה נגעת ואין שמירה: מה שהמשתמש קבע נשאר, ומה שמוצג
       * חוזר אליו ברגע שהמסך מתרחב.
       */
      _reapplyPinnedLayout(posCtx){
        try {
          for (const entry of this.notes.values()){
            const el = entry && entry.el;
            if (!el || !el.classList || !el.classList.contains('is-pinned')) continue;
            this._applyPositionMode(el, entry.data, { reflow: false, posCtx: posCtx || null });
          }
        } catch(_) {}
      }

      _positionOrigin(el, mode){
        const scroll = getScrollOffsets();
        const docOrigin = { x: -scroll.x, y: -scroll.y };
        let resolved = mode;
        if (!resolved) {
          const entry = this._getEntry(el);
          resolved = this._resolveMode(entry ? entry.data : null);
        }
        // ``screen`` הוא ``position: fixed`` ונשמר במרחב המסמך, כפי שהיה.
        if (resolved === 'screen') return docOrigin;
        const parent = this.container;
        if (!parent || parent === document.body || parent === document.documentElement) return docOrigin;
        try {
          const r = parent.getBoundingClientRect();
          // קופסת ה-padding של האב הממוקם, לפני הגלילה הפנימית שלו —
          // בדיוק המרחב ש-``left``/``top`` של ילד ``absolute`` נמדדים בו.
          // בפתק נעוץ בדפדפן הריפו ובתצוגת ה-HTML, ראשית מרחב האחסון היא תחילת **התוכן** ולא
          // תחילת הקונטיינר — ולכן ההיסט נכנס כאן. זו נקודת ההמרה
          // היחידה, ולכן הגרירה והשמירה מתיישרות מאליהן.
          const shift = (this._innerScrollSurface && resolved === 'surface')
            ? this._surfaceScrollShift()
            : { x: 0, y: 0 };
          return {
            x: r.left + (parent.clientLeft || 0) - (parent.scrollLeft || 0) + shift.x,
            y: r.top + (parent.clientTop || 0) - (parent.scrollTop || 0) + shift.y
          };
        } catch(_) { return docOrigin; }
      }

      // פתק לא יוצא מגבולות המשטח.
      //
      // בלי זה החלק העליון של הפתק — שהוא גם ידית הגרירה — יכול לעלות מעל
      // הקצה, ואז אין שום דרך להחזיר אותו: הגרירה היא לחיצה על הכותרת,
      // והכותרת מחוץ למסך.
      // פתק צף (``position: fixed``) נמדד מול אזור התצוגה ולא מול המשטח.
      //
      // בלי זה אפשר היה לגרור אותו כך שהכותרת — שהיא ידית הגרירה — יוצאת
      // מחוץ למסך. הוא אמנם חזר לגבולות בלחיצה הבאה, בזכות
      // ``_reflowWithinViewport`` שרץ בפוקוס, אבל "נעלם ואז חוזר" הוא לא
      // התנהגות, הוא תיקון שקורה במקרה.
      // ── הגודל שהמשתמש קבע, לעומת הגודל שמוצג ──────────────────────
      //
      // המיקום מוצמד לגבול; הגודל **מצטמצם** אליו. זה ההבדל בין השניים,
      // וממנו נובע שהגודל צריך שני ערכים ולא אחד: מה שנקבע, ומה שנכנס
      // במסך הנוכחי. מיקום לא צריך — הצמדה אינה מאבדת מידע.
      //
      // הכוונה יושבת על ה-``dataset`` של האלמנט ולא על ``note.size``, כי
      // ``note.size`` אינו מתעדכן אחרי הרינדור — ``_enableResize`` כותב
      // ל-``el.style`` בלבד, ולכן ה-DOM הוא שנשאל בשמירה.

      /** הכותב היחיד: ``_enableResize``. כל כתיבה אחרת היא באג. */
      _setSizeIntent(el, width, height){
        try {
          if (!el || !el.dataset) return;
          if (Number.isFinite(width)) el.dataset.userWidth = String(Math.round(width));
          if (Number.isFinite(height)) el.dataset.userHeight = String(Math.round(height));
        } catch(_) {}
      }

      /** ``null`` כשלא נאמר — ולא ברירת מחדל, שהייתה דורסת גודל אמיתי. */
      _getSizeIntent(el){
        try {
          if (!el || !el.dataset) return null;
          const w = finiteOrNull(el.dataset.userWidth);
          const h = finiteOrNull(el.dataset.userHeight);
          if (w === null || h === null) return null;
          return { width: w, height: h };
        } catch(_) { return null; }
      }

      /**
       * הגודל המוצג = הכוונה, מצומצמת לגבולות הנתונים.
       *
       * המינימום גובר על הגבול: מסך צר במיוחד אינו יכול לייצר פתק שהידית
       * והכפתורים שלו אינם נכנסים בו — פתק כזה אינו ניתן לחילוץ, וזו בדיוק
       * התקלה שהתיקון הזה בא לפתור.
       */
      _fitSizeToBounds(intent, bounds){
        const src = intent && typeof intent === 'object' ? intent : {};
        const b = bounds && typeof bounds === 'object' ? bounds : {};
        const iw = Number.isFinite(src.width) ? src.width : NOTE_MIN_W;
        const ih = Number.isFinite(src.height) ? src.height : NOTE_MIN_H;
        const bw = Number.isFinite(b.width) ? b.width : iw;
        const bh = Number.isFinite(b.height) ? b.height : ih;
        return {
          width: Math.round(Math.max(NOTE_MIN_W, Math.min(iw, bw))),
          height: Math.round(Math.max(NOTE_MIN_H, Math.min(ih, bh)))
        };
      }

      /**
       * **הקדימות היחידה לגודל.** ארבע נקודות שואלות "מה הרוחב של הפתק
       * הזה": שני הענפים ב-``_applyPositionMode``, ``_clampToSurface``
       * ו-``_reflowWithinViewport``. כל אחת ענתה בסדר משלה, ושתיים מהן
       * היו הפוכות זו לזו.
       *
       * סדר שונה לאותה שאלה אינו כפילות סגנונית: ההצמדה מחשבת כמה מקום
       * נשאר לפי רוחב אחד בזמן שהתצוגה כותבת רוחב אחר, והפתק נצמד למקום
       * שנכון לגודל שאינו הגודל שיוצג.
       *
       * הסדר: **הכוונה שעל האלמנט ← ``note.size`` ← ``el.style`` ← המלבן
       * ← ברירת המחדל.** הכוונה קודמת כי היא ה-DOM המקומי, ו-``_enableResize``
       * — הכותב היחיד שלה — מעדכן אותה לפני שהשמירה יוצאת לדרך.
       */
      _resolveDisplaySize(el, note, bounds){
        const intent = this._getSizeIntent(el) || this._sizeIntentFallback(el, note);
        return { intent, fitted: this._fitSizeToBounds(intent, bounds) };
      }

      /**
       * נפילה לכל שדה בנפרד.
       *
       * ``_getSizeIntent`` הוא זוג או כלום — מכוון, כי חצי כוונה אינה
       * כוונה. כאן דווקא כן שוקלים שדה-שדה: פתק שנשמר עם רוחב בלבד אינו
       * אמור לאבד גם את גובהו לברירת המחדל.
       */
      _sizeIntentFallback(el, note){
        let rect;
        const fromRect = (key) => {
          if (rect === undefined) {
            try {
              rect = (el && typeof el.getBoundingClientRect === 'function')
                ? el.getBoundingClientRect() : null;
            } catch(_) { rect = null; }
          }
          const v = rect ? Math.round(rect[key]) : 0;
          return Number.isFinite(v) && v > 0 ? v : null;
        };
        const pick = (key, dflt) => {
          const fromNote = (note && note.size) ? finiteOrNull(note.size[key]) : null;
          if (fromNote !== null) return fromNote;
          // ``el.style.width`` הוא ``"260px"`` — ``parseInt`` ולא ``Number``.
          const fromStyle = (el && el.style) ? parseInt(el.style[key], 10) : NaN;
          if (Number.isFinite(fromStyle)) return fromStyle;
          const fromEl = fromRect(key);
          if (fromEl !== null) return fromEl;
          return dflt;
        };
        return { width: pick('width', NOTE_FALLBACK_W), height: pick('height', NOTE_FALLBACK_H) };
      }

      /**
       * הגודל המרבי של פתק שצמוד למסך — אזור התצוגה פחות השוליים. **הנוסחה היחידה** לשאלה
       * הזו: ``_fitAndClampToViewport`` מצמצם לפיה, ו-``openOverlayNote`` ממרכז לפיה. שתי
       * נוסחאות לאותו מימד היו נסחפות, ופתק הארכיון היה מתמרכז לפי גודל אחד ומוצג באחר (H7).
       */
      _viewportFitBounds(box){
        const b = box || this._viewportBox();
        return {
          width: b.width - (NOTE_EDGE_GAP * 2),
          height: b.height - NOTE_TOP_GAP - NOTE_BOTTOM_GAP,
        };
      }

      /** גבולות אזור התצוגה, כפי שכל מסלול הצפה מודד אותם. */
      _viewportBox(){
        const vp = window.visualViewport;
        return {
          width: Math.max(100, (vp ? vp.width : window.innerWidth) || window.innerWidth || 320),
          height: Math.max(100, (vp ? vp.height : window.innerHeight) || window.innerHeight || 320),
        };
      }

      /**
       * **מה שנעשה עם הגודל, ולא רק הגודל עצמו — במקום אחד.**
       *
       * ``_resolveDisplaySize`` איחדה את השאלה "מה הרוחב"; זו מאחדת את מה
       * שקורה אחריה. הענף הצף ב-``_applyPositionMode`` ו-``_reflowWithinViewport``
       * הריצו את אותו רצף בדיוק — אותם גבולות, אותו ``clamp``, אותן ארבע
       * כתיבות — ונבדלו רק במקור של x ו-y. שני עותקים שההערה שביניהם
       * מבקשת לשמור על סנכרון הם עותק אחד שטרם נכתב.
       *
       * **הצמצום קודם להצמדה.** ``maxLeft`` נגזר מהרוחב, ולכן חישובו לפי
       * רוחב שאינו זה שיוצג מצמיד את הפתק למקום שנכון לגודל אחר — המצב
       * שבו הפתק "נדחף לקצה וממשיך לגלוש".
       */
      _fitAndClampToViewport(el, note, x, y){
        const box = this._viewportBox();
        const fitted = this._resolveDisplaySize(el, note, this._viewportFitBounds(box)).fitted;
        const left = clamp(Math.round(x), NOTE_EDGE_GAP,
                           Math.max(NOTE_EDGE_GAP, box.width - fitted.width - NOTE_EDGE_GAP));
        const top = clamp(Math.round(y), NOTE_TOP_GAP,
                          Math.max(NOTE_TOP_GAP, box.height - fitted.height - NOTE_BOTTOM_GAP));
        el.style.left = left + 'px';
        el.style.top = top + 'px';
        el.style.width = fitted.width + 'px';
        el.style.height = fitted.height + 'px';
        return { left, top, width: fitted.width, height: fitted.height };
      }

      _clampToViewport(el, x, y){
        try {
          const box = this._viewportBox();
          const r = el.getBoundingClientRect();
          const w = Math.round(r.width) || NOTE_FALLBACK_W;
          const h = Math.round(r.height) || NOTE_FALLBACK_H;
          return {
            x: clamp(Math.round(x), NOTE_EDGE_GAP,
                     Math.max(NOTE_EDGE_GAP, box.width - w - NOTE_EDGE_GAP)),
            y: clamp(Math.round(y), NOTE_TOP_GAP,
                     Math.max(NOTE_TOP_GAP, box.height - h - NOTE_BOTTOM_GAP))
          };
        } catch(_) { return { x, y }; }
      }

      // גובה המשטח נגזר מהתוכן שעליו, ולא ממספר קבוע.
      //
      // ``INFINITE_PAD`` הוא המרווח שנשאר פנוי מתחת לפתק האחרון כשהמצב
      // האינסופי דלוק — כך תמיד יש לאן לגרור. בכיבוי המרווח מתאפס, אבל
      // הגובה עדיין נמדד עד הפתק הרחוק ביותר.
      // מדידה אחת לכל פריים, ולא אחת לכל פתק.
      //
      // ``_renderNote`` קורא לכאן על כל פתק, והמדידה עצמה עוברת על **כל**
      // הפתקים עם ``getBoundingClientRect`` — כלומר טעינה היא ריבועית, וכל
      // קריאה כזו מכריחה את הדפדפן לחשב פריסה מחדש. נמדד בכרומיום לפני
      // האיחוד: 10 פתקים → 65 קריאות, 30 → 495, 60 → 1,890. אחרי: 20, 60,
      // 120 — עם אותו ``min-height`` בדיוק. בתקרת הלוח (200 פתקים) ההפרש
      // הוא בין מאות לעשרות אלפים.
      _updateSurfaceExtent(){
        if (typeof requestAnimationFrame !== 'function') {
          // סביבת בדיקה בלי דפדפן — מודדים מיד, כדי שההתנהגות תישאר
          // ניתנת לבדיקה סינכרונית.
          this._applySurfaceExtent();
          return;
        }
        if (this._extentFrame) return;
        this._extentFrame = requestAnimationFrame(() => {
          this._extentFrame = null;
          this._applySurfaceExtent();
        });
      }

      // הכותב היחיד של ``min-height`` על המשטח, לכל מי שקורא ל-``_updateSurfaceExtent``.
      //
      // **ובדפדפן הריפו אין משטח שגדל, ולכן אין כאן מה לכתוב.** המשטח שם
      // הוא התוכן של הגולל הפנימי, ואת אורכו קובע ``CodeMirror`` לפי הקובץ.
      // הקונטיינר (``#code-viewer-container``) הוא מסגרת קבועה: עמודת flex
      // עם ``min-height: 0`` ו-``overflow: hidden`` ב-``repo-browser.css``, בתוך ``.repo-content``
      // שגם הוא ``overflow: hidden``. ``min-height`` שנכתב כאן גבר על ה-CSS
      // (סגנון אינליין), הקונטיינר גדל מעבר להורה, העורך נמתח איתו, וטווח
      // הגלילה שלו התקצר בדיוק בכמה שנחתך — כלומר סוף הקובץ לא היה נגיש
      // בשום גלילה. וגם הערך עצמו לא תיאר את המשטח: ``style.top`` של פתק
      // ריפו הוא במרחב הרינדור, כולל היסט הגלילה, ולכן אותו פתק הוליד
      // גובה אחר לפי המקום שבו המשתמש עמד כשהחישוב רץ — טעינה, גרירה,
      // שינוי גודל, סיבוב, ואפילו גרירה של פתק ``screen``. נמדד ב-
      // ``tests/test_repo_notes_browser.py``.
      _applySurfaceExtent(){
        try {
          const surface = this.container;
          // (בתצוגת ה-HTML אותו דבר: העוטף של המסגרת הוא מסגרת בגובה קבוע, ואת אורך התוכן קובע הקובץ.)
          if (!this._surfaceTarget || this._innerScrollSurface || !surface || !surface.style) return;
          let bottom = 0;
          this.notes.forEach((entry) => {
            const el = entry && entry.el;
            if (!el || !el.classList || !el.classList.contains('is-pinned')) return;
            const top = parseInt(el.style.top || '0', 10) || 0;
            // **``offsetHeight`` ולא ``getBoundingClientRect``**: המלבן כולל ``transform``, והמדידה רצה בפריים שאחרי
            // הרינדור — באמצע ``noteAppear``, שמתחילה ב-``scale(.9)``. פתק תחתון בגובה 380 נמדד כך קצר ב-38 פיקסלים,
            // מעבר ל-``SURFACE_TAIL_PAD``, ולוח בלי גלילה אינסופית נשאר קצר מדי: 1766 במקום 1804, וגם שנייה וחצי אחר
            // כך (נמדד בכרומיום 158 ב-20.12.2026; ``test_a_board_without_infinite_scroll_gets_the_full_height_of_its_lowest_note``).
            // ``offsetHeight`` הוא גובה הפריסה.
            const h = el.offsetHeight || 0;
            if (top + h > bottom) bottom = top + h;
          });
          const pad = this.infiniteScroll ? INFINITE_PAD : SURFACE_TAIL_PAD;
          const needed = bottom + pad;
          // ``min-height`` ולא ``height``: הכלל ב-CSS ממלא את המסך, וכאן
          // רק מרחיבים מעבר לו. הקטן מביניהם לא מקצר את הלוח.
          surface.style.minHeight = needed > 0 ? `max(var(--board-fill, 0px), ${needed}px)` : '';
        } catch(_) {}
      }

      setInfiniteScroll(on){
        this.infiniteScroll = !!on;
        this._updateSurfaceExtent();
      }

      // ``reach`` הוא הטווח האופקי, במרחב של ``x``. בלעדיו — ברירת המחדל —
      // זה רוחב הקונטיינר: נכון בלוח, שבו המרחב של האחסון ושל הרינדור אחד,
      // ונכון בגרירה, שמודדת ב-``el.style`` כלומר במרחב הרינדור, מול
      // המסגרת שהמשתמש רואה. ``_applyPositionMode`` מעביר את
      // ``_surfaceReach`` — אותה מסגרת, על כל מיקומי הגלילה, במרחב התוכן —
      // כי שם ``x`` הוא מיקום שמור.
      _clampToSurface(el, x, y, note, reach){
        try {
          const parent = this.container;
          if (!parent || typeof parent.clientWidth !== 'number' || parent.clientWidth <= 0) {
            return { x, y };
          }
          // הרוחב שנלקח כאן חייב להיות **המוצג**, לא הכוונה: ההצמדה מחשבת
          // כמה מקום נשאר, וחישוב לפי רוחב שאינו זה שמוצג היה מצמיד את
          // הפתק למקום שנכון לגודל אחר. שתי הנקודות נגזרות מאותה פונקציה
          // ולכן אינן יכולות להיסחף.
          const w = this._resolveDisplaySize(el, note, { width: parent.clientWidth }).fitted.width;
          const minX = reach ? reach.left : 0;
          const maxX = Math.max(minX, (reach ? reach.right : parent.clientWidth) - w);
          // בלוח ציר ה-Y נחסם מלמעלה בלבד: המשטח גליל, וגרירה כלפי מטה מגדילה
          // אותו — כלומר פתק "רחוק" עדיין נגיש, בניגוד לפתק מעל הקצה.
          //
          // **במשטח עם גולל פנימי (ריפו, תצוגת HTML) המשטח אינו גדל** (``_applySurfaceExtent``), ולכן שם בגרירה
          // — ``reach`` חסר, ``y`` במרחב הרינדור — נחסמת גם התחתית: הכותרת, שהיא ידית הגרירה, נשארת כולה בתוך
          // המסגרת הגלויה. עד נובמבר 2026 אפשר היה לגרור אותה אל מתחת לתחתית. נמדד בתצוגת ה-HTML, בקובץ קצר בלי
          // גלילה: הכותרת נחתה 22 פיקסלים מתחת לתחתית המשטח, והפתק נשמר ב-455 מול מסמך בגובה 434 — שום גלילה לא
          // החזירה אותו. ההמרה למרחב התוכן נשארת בשמירה (``_positionOrigin``), ולכן פתק עמוק בקובץ ארוך נשמר במקומו;
          // כדי להוריד פתק מתחת לחלון גוללים קודם, כמו כדי להעלות אותו מעליו.
          let maxY = Infinity;
          if (!reach && this._innerScrollSurface && el && typeof parent.clientHeight === 'number') {
            const header = el.querySelector('.sticky-note-header');
            const headerReach = header
              ? Math.ceil(header.getBoundingClientRect().bottom - el.getBoundingClientRect().top)
              : 0;
            maxY = Math.max(0, parent.clientHeight - headerReach);
          }
          return { x: clamp(Math.round(x), minX, maxX), y: clamp(Math.round(y), 0, maxY) };
        } catch(_) { return { x, y }; }
      }

      // **המשפך.** חמש נקודות שמירה עוברות דרך כאן — גרירה, נעיצה, ביטול
      // עיגון, החלפת מצב, ושינוי גודל ידני — ולכן מה שהיא קוראת הוא מה
      // שנשמר בכולן.
      //
      // **המיקום מהמלבן, הגודל מהכוונה.** המיקום מוצמד ולא מאבד מידע, ולכן
      // המוצג הוא האמת. הגודל **כן** מאבד: פתק שהוקטן כדי להיכנס למסך צר,
      // או פתק ממוזער (``height: auto !important`` ב-CSS), מוצג קטן ממה
      // שנקבע. קריאה מהמלבן הייתה שומרת את הגודל המוצג כבחירת המשתמש —
      // ופתק שנגרר פעם אחת בטלפון לא היה חוזר לגודלו בטאבלט לעולם.
      //
      // נפילה למלבן כשאין כוונה: פתק שרונדר לפני שהשדה היה קיים.
      _notePayloadFromEl(el, mode){
        const rect = el.getBoundingClientRect();
        const origin = this._positionOrigin(el, mode);
        const x = Math.round(rect.left - origin.x);
        const y = Math.round(rect.top - origin.y);
        const intent = this._getSizeIntent(el);
        const w = Math.round(intent ? intent.width : rect.width);
        const h = Math.round(intent ? intent.height : rect.height);
        const payload = { position: { x, y }, size: { width: w, height: h } };
        return payload;
      }

    _getEntry(el){
      if (!el || !el.dataset) return null;
      const id = el.dataset.noteId;
      if (!id) return null;
      return this.notes.get(id) || null;
    }

    _updatePinButtonState(el, isActive){
      const pinBtn = el ? el.querySelector('.sticky-note-pin') : null;
      if (!pinBtn) return;
      const active = !!isActive;
      pinBtn.classList.toggle('is-active', active);
      pinBtn.setAttribute('aria-pressed', active ? 'true' : 'false');
      // אותה משמעות, אותו צבע, בשני המשטחים
      const anchor = this.boardId ? 'ללוח' : (this._innerScrollSurface ? 'לתצוגת הקובץ' : 'למסמך');
      pinBtn.title = active ? `הפתק מוצמד ${anchor} — לחצו כדי לשחרר` : `הצמידו את הפתק ${anchor}`;
    }

      // ----- צ'קבוקסים -----
      //
      // שורה בצורת ``- [ ] טקסט`` היא משימה. לחיצה על התיבה היא **כתיבה
      // למסד**, לא שינוי תצוגה — ולכן כל הזרימה כאן בנויה סביב זה
      // שהתצוגה לא תשקר: אם הכתיבה לא נקלטה, הסימון חוזר אחורה ומוצגת
      // שגיאה. כשל שקט הוא בדיוק מה שהאפיון אוסר.

      // ----- מנוע התצוגה -----
      //
      // **הפרסר והבנייה של התצוגה יושבים ב-``sticky-md-render.js``** (``StickyMdEngine``), ומחוברים
      // למחלקה הזו אחרי ההגדרה שלה (``StickyMdRender.mixInto``) — ולכן ``this._parseInline``,
      // ``this._renderMarkdownView`` וכל השאר עובדים כאן כמו קודם. מה שנשאר כאן הוא הפתק: מתי
      // לרנדר, הזיכרון של הבלוקים הפתוחים, ההסתרה והחשיפה, וכפתור ההעתקה של בלוק קוד.

      /**
       * כפתור ההעתקה של בלוק קוד — ה-hook שהמנוע קורא לו (``_appendCodeBlock``). כאן ולא במנוע, כי
       * הוא עובר דרך מנגנון הקליפבורד האחד של הפתק (``_copyText``) ודרך החיווי שלו
       * (``_flashCopyResult``, עם יעד מפורש — :ref:`sticky-notes-code-copy`). הטקסט נלכד מהמקור בזמן
       * הבנייה, ולא נקרא מה-DOM בלחיצה.
       */
      _mdCodeCopyButton(codeText){
        const copyBtn = createEl('button', 'sticky-md-code-copy',
          { type: 'button', 'aria-label': 'העתק את הקוד', title: 'העתק את הקוד' });
        copyBtn.appendChild(buildStrokeIcon(COPY_ICON_SHAPES));
        copyBtn.addEventListener('click', async (ev) => {
          try { ev.stopPropagation(); } catch(_) {}
          this._flashCopyResult(null, await this._copyText(codeText), copyBtn);
        });
        return copyBtn;
      }

      // מחליף את מצב המארקדאון ומרנדר מחדש את כל הפתקים על המשטח.
      setMarkdown(on){
        this.markdown = !!on;
        try { this.notes.forEach((entry) => { if (entry && entry.el) this._syncTaskView(entry.el); }); } catch(_) {}
      }

      _syncTaskView(el, opts){
        try {
          const view = el.querySelector('.sticky-note-tasks');
          const textarea = el.querySelector('.sticky-note-content');
          if (!view || !textarea) return;
          const editing = !!(opts && opts.editing);
          // התצוגה נבנית מהתיבה — ולכן רק ממה שהגיע אליה בדרך מוכרת (``_healFields``).
          this._healFields(el);
          const lines = String(textarea.value == null ? '' : textarea.value).split('\n');
          const hasTask = lines.some((line) => TASK_LINE_RE.test(line));
          // התצוגה נפתחת אם יש צ'קבוקס (תמיד), או אם המארקדאון דלוק ויש בו
          // מבנה כלשהו. פתק טקסט רגיל נשאר textarea ולא משתנה בכלל.
          const wantMd = this.markdown && this._hasRenderableMarkdown(lines);
          // **מה שהמשתמש פתח, נלכד לפני כל מחיקה של התצוגה.**
          //
          // ``<details>`` נייטיבי מחזיק את מצבו ב-DOM בלבד, והתצוגה כאן
          // נבנית מאפס בכל סנכרון — סימון צ'קבוקס, מעבר לעריכה, תשובת שרת.
          // הלכידה חייבת לשבת **מעל** היציאה המוקדמת, כי גם היא מוחקת את
          // התצוגה: בלי זה כניסה לעריכה מוחקת את המצב לפני שמישהו קרא אותו,
          // וכל בלוק חוזר סגור אחרי כל עריכה. נמדד בכרומיום, ארבעה תרחישים.
          //
          // **הזהות היא סידור הבלוק בפתק, ולא ההיסט של שורת הפתיחה.** גם
          // זה נמדד, והיה מפתה לחשוב אחרת: ההיסט הוא הזהות שהמנוע כבר
          // מתחזק, והוא מדויק כל עוד הטקסט לא זז. אבל עריכה **כן** מזיזה
          // אותו — תו אחד שנוסף בתחילת הפתק מזיז את כל ההיסטים באחד — ואז
          // המטמון מחטיא, כלומר מסלול העריכה, שהוא כל הסיבה למטמון, אינו
          // מכוסה בו. הסידור שורד כל שינוי טקסט שאינו מוסיף או מוחק בלוק,
          // ‏``querySelectorAll`` מחזיר סדר מסמך שזהה לסדר הבנייה, ולכן גם
          // בלוק מקונן מקבל את אותו מספר בשני הצדדים.
          //
          // **התצוגה ריקה פירושה שכבר נמחקה, ואין ממה ללמוד** — אז המטמון
          // נשמר כפי שהוא. אחרת ה-DOM הוא האמת, גם כשאין בו אף בלוק: כך
          // מחיקת הבלוק האחרון בפתק שממשיך להיות מרונדר מנקה את המטמון.
          // המקרה שהכלל הזה **אינו** מכסה מטופל ביציאה המוקדמת שמתחתיו.
          const entry = this._getEntry(el);
          // **מה שהחיפוש פתח אינו נכנס לזיכרון** — הכרעה של המשתמש: בלוק
          // שנפתח כדי להראות התאמה נסגר חזרה כשהחיפוש נסגר, ואינו נשאר
          // פתוח לעריכות הבאות. בלוק כזה שהמשתמש סגר בעצמו חוזר להיות שלו.
          const searchOpened = (entry && entry.search && entry.search.openedDetails) || null;
          let openDetails = (entry && entry.detailsOpen) || new Set();
          if (view.children.length) {
            openDetails = new Set();
            view.querySelectorAll('details.sticky-md-details').forEach((box, i) => {
              if (searchOpened && searchOpened.has(i)) {
                if (!box.open) searchOpened.delete(i);
                return;
              }
              if (box.open) openDetails.add(i);
            });
            // בלי ``entry`` (פתק שאינו רשום) המצב עדיין נכון בתוך הקריאה
            // הזו עצמה, ורק מסלול העריכה — שדורש שרידות בין קריאות — אינו
            // מכוסה. בפרודקשן זה אינו קורה: ``_renderNote`` רושם את הפתק
            // לפני הסנכרון הראשון.
            if (entry) entry.detailsOpen = openDetails;
          }
          // האם לפתק יש תצוגה מרונדרת בכלל — גם כשהוא בעריכה עכשיו. זו
          // השאלה שכפתור החיפוש שואל: פתק טקסט רגיל נשאר ``textarea``, ואין
          // בו במה לצבוע התאמה.
          if (entry) entry.renderable = hasTask || wantMd;
          if (editing || (!hasTask && !wantMd)) {
            view.hidden = true;
            textarea.hidden = false;
            // מנקים את התצוגה גם ביציאה: אחרת צמתים שרונדרו קודם — כותרות,
            // קישורים — שורדים בתוך ה-view המוסתר. בלתי נראים למשתמש, אבל
            // עדיין ב-DOM. נתפס באימות: אחרי כיבוי המארקדאון, ``.sticky-md-h1``
            // עדיין נמצא בשאילתה.
            view.textContent = '';
            // **ומנקים גם את זיכרון הבלוקים — אבל רק בענף שאינו עריכה.**
            //
            // שני הענפים האלה נראים אותו דבר ואינם: ``editing`` אומר
            // "המשתמש עורך עכשיו", ושם הזיכרון הוא כל מטרת המנגנון. הענף
            // השני אומר "לפתק הזה אין מבנה בכלל", כלומר אין בו בלוקים —
            // וזיכרון ששורד אותו הוא מצב רפאים.
            //
            // נמדד: פתק עם בלוק פתוח, שתוכנו הוחלף בטקסט רגיל ואז בבלוק
            // חדש לגמרי, פתח את החדש. הבדיקה על ה-DOM שלמעלה אינה תופסת
            // את זה, כי המסלול הזה מוחק את התצוגה ויוצא לפניה.
            if (!editing && entry) entry.detailsOpen = new Set();
            // בעריכה התיבה נשארת פתוחה וממתינה — ההדגשה חוזרת ביציאה.
            // בפתק שאין לו מבנה בכלל אין במה לחפש, והחיפוש נסגר.
            this._afterViewSync(el, editing ? 'editing' : 'plain');
            return;
          }
          this._renderMarkdownView(view, lines, { wantMd, openDetails });
          view.hidden = false;
          textarea.hidden = true;
          this._afterViewSync(el, 'rendered');
        } catch(_) {}
      }

      /**
       * מה שרץ אחרי כל סנכרון של התצוגה, בכל אחד מהמצבים: ``rendered``
       * (התצוגה נבנתה מחדש), ``editing`` (הפתק בעריכה) ו-``plain`` (אין לו
       * מבנה).
       *
       * **בתוך ``try`` משלו, ועם לוג.** ``_syncTaskView`` כולו עטוף ב-``try``
       * אחד שבולע בשקט, והוא מוחק את התצוגה בתחילתו. מה שרץ כאן — הדגשת
       * החיפוש ומצב הכפתור — הוא תוספת על תצוגה שכבר נבנתה ונחשפה, ולכן
       * כשל בו אסור שיגיע לשם: הפתק היה נשאר בלי שום סימן לכשל. ובלי
       * ``console.warn`` הוא היה בליעה שקטה שנייה.
       */
      _afterViewSync(el, phase){
        try {
          if (phase === 'plain') this._closeNoteSearch(el);
          else if (phase === 'editing') this._pauseNoteSearch(el);
          else this._applyNoteSearch(el, {});
          this._syncSearchButton(el);
        } catch (e) {
          console.warn('sticky note: in-note search failed after render', e);
        }
      }

      /**
       * האם היעד הוא **פקד** בתוך התצוגה — אלמנט שיש לו פעולה משלו, ולכן
       * לחיצה עליו (רגילה או ממושכת) אינה נכנסת לעריכה.
       *
       * תשובה אחת לכל מי שמחליט אם לחיצה בתצוגה נכנסת לעריכה (למשל
       * ``_enterEditFromView``, והלחיצה הממושכת של ``_enableViewLongPress``).
       * הפקדים שהמנוע מייצר — תיבת סימון, קישור, כותרת של בלוק מתקפל — נבדקים
       * ב-``isViewControl`` של המנוע, שגם התצוגה בתוך Claude שואלת; כאן נוסף רק
       * מה שהקובץ הזה עצמו בונה.
       */
      _isViewControl(t){
        if (isViewControl(t)) return true;
        // כפתור ההעתקה של בלוק קוד יושב **בתוך** שורת המקור (הכותרת),
        // ולכן בלי ההחרגה הזו כל לחיצה עליו הייתה גם מעתיקה וגם מפילה
        // את הפתק לעריכה — הכפתור עושה את עבודתו והתצוגה נעלמת.
        return !!(t && typeof t.closest === 'function' && t.closest('.sticky-md-code-copy'));
      }

      // לחיצה/הפעלה בתצוגה מחזירה לעריכה — **חוץ** מתיבת סימון (סימון)
      // ומקישור מרונדר (פתיחת לשונית). מוחזר האם נכנסנו לעריכה, כדי
      // שמסלול המקלדת יוכל להחליט. מתודה ולא סגור, כדי שאפשר לבדוק אותה.
      _enterEditFromView(el, ev){
        const t = ev && ev.target;
        if (this._isViewControl(t)) return false;
        // **בזמן חיפוש לחיצה רגילה אינה נכנסת לעריכה** — הכרעה של המשתמש:
        // לחיצות בטעות על התצוגה קורות הרבה, וכל אחת מהן הייתה מעלימה את
        // ההדגשה באמצע חיפוש. הדרכים פנימה: לחיצה ממושכת
        // (``_enableViewLongPress``), ו-Enter מהמקלדת — שם אין לחיצה ממושכת,
        // ולכן מסלול המקלדת (``keydown``) אינו נחסם כאן.
        if (ev && ev.type === 'click' && this._isNoteSearching(el)) return false;
        this._enterEditAt(el, sourceOffsetAt(t));
        return true;
      }

      // נתיב המקלדת של התצוגה. Enter/Space בלבד.
      _viewKeydown(el, ev){
        if (!ev || (ev.key !== 'Enter' && ev.key !== ' ' && ev.key !== 'Spacebar')) return;
        const t = ev.target;
        // רווח על תיבת סימון הוא סימון, לא כניסה לעריכה
        if (t && t.classList && t.classList.contains('sticky-task-box')) return;
        // Enter על קישור ממוקד חייב **להפעיל** אותו — לא לבטל ולא להיכנס
        // לעריכה. ``preventDefault`` לפני הבדיקה הזו היה מבטל את שניהם,
        // והקישור לא נפתח ולא נכנס. בודקים קודם, ורק אז מבטלים.
        //
        // **רק ל-Enter.** Space על קישור אינו מפעיל אותו בדפדפן, ואם היינו
        // מדלגים גם עליו הוא היה נופל להתנהגות ברירת המחדל — גלילת הדף.
        // לכן Space ממשיך ל-``preventDefault`` (בולם גלילה), ו-
        // ``_enterEditFromView`` חוסם אותו מכניסה לעריכה על קישור. נטו:
        // Space על קישור לא עושה כלום.
        if (ev.key === 'Enter' && t && t.closest && t.closest('a.sticky-md-link')) return;
        // **‏Enter ו-Space על ה-``summary`` מקפלים, ולכן שניהם יוצאים כאן
        // לפני ה-``preventDefault``.** בשונה מהקישור, שבו רק Enter מפעיל
        // ומ-Space צריך רק לבלום גלילה, ``<summary>`` מגיב לשני המקשים
        // והפעולה שלו **היא** ביטול ברירת המחדל — כלומר גם Space אינו
        // גולל. ``preventDefault`` כאן היה מבטל את הקיפול הנייטיבי ומשאיר
        // מקלדת בלי שום דרך לפתוח את הבלוק.
        if (t && t.closest && t.closest('summary.sticky-md-details-summary')) return;
        ev.preventDefault();
        if (this._enterEditFromView(el, ev) === false) return;
      }

      // חזרה לעריכה מתוך התצוגה.
      //
      // בלי זה התצוגה היא דלת חד-כיוונית: מרגע שנכתב צ'קבוקס אחד, אי אפשר
      // היה להוסיף או למחוק טקסט בפתק — ה-textarea מוסתר ואין מה שיחזיר
      // אליו את הפוקוס.
      //
      // ``charEnd`` (אופציונלי) מסמן טווח במקום סמן — ``_applyMdTool`` מסמן כך
      // את הטקסט שצריך למלא. ``selectionStart`` נכתב לפני ``selectionEnd``:
      // התחלה שעוברת את הסוף הקיים מזיזה גם אותו, וסוף שנכתב אחריה מותח את
      // הטווח בחזרה (HTML Standard, ``selectionStart`` ו-``selectionEnd``).
      _enterEditAt(el, charOffset, charEnd){
        try {
          const textarea = el.querySelector('.sticky-note-content');
          if (!textarea) return;
          // חייב לרוץ לפני ה-focus: אי אפשר למקד אלמנט מוסתר.
          this._syncTaskView(el, { editing: true });
          textarea.focus();
          if (Number.isFinite(charOffset)) {
            const pos = clamp(Math.round(charOffset), 0, textarea.value.length);
            const endPos = Number.isFinite(charEnd) ? clamp(Math.round(charEnd), pos, textarea.value.length) : pos;
            textarea.selectionStart = pos;
            textarea.selectionEnd = endPos;
          }
        } catch(e) {
          // **נרשם, ולא נבלע.** בלי זה כניסה לעריכה שנכשלה — מהתצוגה, או אחרי הזרקה מכלי MD —
          // נראית כמו לחיצה שלא עשתה כלום, בלי שום עקבה.
          console.warn('sticky note: entering edit failed', e);
        }
      }

      // ── חיפוש בתוך פתק ──────────────────────────────────────────────
      //
      // **ההדגשה עצמה אינה כאן** אלא ב-``utils/text-highlight.js``, המשותף
      // לחיפוש במסמך ולעמוד חיפוש הפתקים. כאן חי רק מה שנובע מהמנוע של
      // הפתקים: תצוגה שנבנית מאפס, פתק בלי תצוגה, טקסט שהמנוע מייצר,
      // ובלוקים מתקפלים.
      //
      // **המצב חי ברשומת הפתק (``entry.search``) ולא על האלמנט**, כי
      // ``_syncTaskView`` מוחק ובונה את התצוגה בכל סימון צ'קבוקס ובכל
      // יציאה מעריכה. המעבר על ההתאמות רץ בסוף כל בנייה
      // (``_afterViewSync``), ולכן ההדגשה שורדת אותה. המצב אינו נשמר
      // בשרת: סגירה או רענון מאפסים אותו.

      /** האם החיפוש פתוח בפתק הזה. */
      _isNoteSearching(el){
        const entry = this._getEntry(el);
        return !!(entry && entry.search && entry.search.open);
      }

      /**
       * למה אי אפשר לחפש בפתק עכשיו — מחרוזת להצגה, או ריקה כשאפשר.
       *
       * שלוש סיבות. **מודול ההדגשה לא נטען** — היעדר יכולת קבוע לכל חיי
       * העמוד, ולכן כפתור מושבת ולא נפילה (אותה הכרעה כמו ``window.RtlCode``
       * ב-``_appendCodeBlock``). **הפתק ממוזער** — התצוגה מוסתרת. **לפתק אין
       * תצוגה מרונדרת** — פתק טקסט רגיל נשאר ``textarea``, ובתוך ``textarea``
       * אי אפשר לצבוע טקסט (הכרעה של המשתמש: החיפוש עובד רק על תצוגה
       * מרונדרת).
       */
      _searchUnavailableReason(el){
        if (!window.TextHighlight) {
          if (!this._warnedNoHighlighter) {
            this._warnedNoHighlighter = true;
            console.warn('sticky notes: utils/text-highlight.js did not load; in-note search is disabled');
          }
          return 'החיפוש בפתק אינו זמין כרגע';
        }
        if (el.classList && el.classList.contains('is-minimized')) return 'הפתק ממוזער — פתחו אותו כדי לחפש בו';
        const entry = this._getEntry(el);
        if (entry && entry.renderable === false) return 'החיפוש עובד על פתק מעוצב (מארקדאון או משימות), ולא על טקסט רגיל';
        return '';
      }

      /** מצב כפתור החיפוש: זמין, או מושבת עם הסבר ב-``title``. */
      _syncSearchButton(el){
        const btn = (el && el.querySelector) ? el.querySelector('.sticky-note-search-btn') : null;
        if (!btn) return;
        const open = this._isNoteSearching(el);
        const reason = open ? '' : this._searchUnavailableReason(el);
        btn.disabled = !!reason;
        btn.title = reason || (open ? 'סגירת החיפוש' : 'חיפוש בפתק');
        btn.setAttribute('aria-pressed', open ? 'true' : 'false');
      }

      /**
       * פותח את תיבת החיפוש (או רק ממקד אותה, אם כבר פתוחה).
       *
       * **הכרעה של המשתמש: פתיחת חיפוש יוצאת מעריכה.** היציאה קורית כי
       * הפוקוס עובר לשדה החיפוש, ולכן היא עוברת במסלול היחיד שקיים ליציאה
       * מעריכה — ``blur`` של ה-``textarea`` — שהוא גם זה שמריץ ``_flushFor``
       * (סעיף "סדר" במסמך הפיתוח). ההקלדה האחרונה נשמרת, והתצוגה נבנית
       * מחדש. מסלול יציאה שני היה יכול לשכוח את השמירה.
       */
      _openNoteSearch(el){
        const entry = this._getEntry(el);
        const view = el.querySelector('.sticky-note-tasks');
        const textarea = el.querySelector('.sticky-note-content');
        if (!entry || !view || !textarea) return;
        if (this._searchUnavailableReason(el)) return;
        // **התיבה והבועות חולקות את אותו מקום מעל הפתק**, ולכן בזמן חיפוש הבועות
        // מוסתרות (CSS), וחלונית שרשור פתוחה נסגרת — היא מצביעה על בועה שכבר אינה שם.
        this._closeThreadUi(el);
        if (!entry.search) {
          entry.search = {
            open: true, term: '', active: -1, count: 0,
            // כמו בחיפוש במסמך: אחרי הקלדה ההתאמה הראשונה כבר מסומנת,
            // וה-Enter הראשון נשאר עליה במקום לדלג לשנייה.
            justAutoFocused: false,
            paused: false,
            // סידורי הבלוקים המתקפלים שהחיפוש פתח — ראו ``_revealSearchHit``.
            openedDetails: new Set(),
            ui: null,
          };
          el.classList.add('is-searching');
          this._syncNoteClipping(el);
          entry.search.ui = this._buildSearchBar(el, entry.search);
        }
        this._syncSearchButton(el);
        // ``preventScroll``: כשאין מקום מעל הפתק התיבה עוד לא עברה פנימה
        // בפריים הזה, ופוקוס רגיל היה גולל את הלוח או את העמוד כדי לחשוף
        // אותה. מקור: MDN, ‏HTMLElement.focus() — ברירת המחדל גוללת.
        const input = entry.search.ui.input;
        input.focus({ preventScroll: true });
        input.select();
      }

      /**
       * סוגר את החיפוש: מנקה את ההדגשה, סוגר את הבלוקים שהחיפוש פתח,
       * ומסיר את התיבה. ``returnFocus`` מחזיר את הפוקוס לכפתור החיפוש —
       * לסגירה מהמקלדת (Escape) או מ-✕, כדי שמי שמנווט במקלדת לא יאבד את
       * מקומו.
       */
      _closeNoteSearch(el, opts){
        const entry = this._getEntry(el);
        const s = entry && entry.search;
        if (!s) return;
        entry.search = null;
        const view = el.querySelector('.sticky-note-tasks');
        const highlighter = window.TextHighlight;
        if (view && highlighter) highlighter.clearHighlights(view, NOTE_SEARCH_HIT_CLASS);
        // **מה שהחיפוש פתח נסגר חזרה**, אחרת הבלוק היה נסגר מאוחר יותר
        // "מתחת ליד" — בסימון הבא, כשהזיכרון (שהוא אינו חלק ממנו) יבנה
        // את התצוגה מחדש.
        if (view && s.openedDetails.size) {
          const boxes = view.querySelectorAll('details.sticky-md-details');
          s.openedDetails.forEach((i) => { if (boxes[i]) boxes[i].open = false; });
        }
        this._teardownSearchUi(s);
        el.classList.remove('is-searching');
        el.classList.remove('is-search-inside');
        // הפתק עדיין לא חותך אם יש לו בועות שרשורים מעליו — ההכרעה במקום אחד.
        this._syncNoteClipping(el);
        this._syncSearchButton(el);
        if (opts && opts.returnFocus) {
          const btn = el.querySelector('.sticky-note-search-btn');
          if (btn) btn.focus({ preventScroll: true });
        }
      }

      /** לפתק שיורד מה-DOM (מחיקה, פירוק המנהל): מנתק בלי לגעת בתצוגה. */
      _teardownNoteSearchOf(entry){
        if (!entry || !entry.search) return;
        this._teardownSearchUi(entry.search);
        entry.search = null;
      }

      /**
       * מנתק את המשקיפים ומסיר את התיבה.
       *
       * **בלי ``try``, ובכוונה.** ‏``disconnect`` של שני המשקיפים ו-``remove``
       * אינם זורקים — לפי המפרטים שלהם הם רק מרוקנים רשימות או מנתקים צומת,
       * ו-``remove`` על צומת בלי הורה אינו עושה דבר (MDN, ‏Element.remove()).
       * ``try`` ריק כאן לא היה מגן על כלום, רק מסתיר באג אמיתי אם יהיה.
       */
      _teardownSearchUi(s){
        const ui = s && s.ui;
        if (!ui) return;
        s.ui = null;
        if (ui.roomObserver) ui.roomObserver.disconnect();
        if (ui.sizeObserver) ui.sizeObserver.disconnect();
        ui.bar.remove();
        ui.room.remove();
      }

      /**
       * בונה את התיבה ואת "חיישן המקום" שמעליה, ומחזיר את הרכיבים.
       *
       * **התיבה היא ילד של הפתק**, ולכן היא זזה איתו בגרירה ובשינוי גודל,
       * בכל מצבי המיקום, ונמחקת איתו — בלי מעקב מיקום משלה. היא
       * ממוקמת ``absolute`` מעל הפתק, ולכן אינה משנה את המלבן שלו:
       * ``_notePayloadFromEl`` קורא את המיקום מהמלבן (ואת הגודל ממנו רק
       * כשאין כוונה שמורה), ותיבה ששינתה אותו הייתה נשמרת כמיקום חדש
       * בגרירה הבאה.
       *
       * **ובזמן חיפוש לפתק יש ``overflow: visible``** (``.is-searching`` ב-CSS)
       * — אחרת הפתק עצמו היה חותך את התיבה שיושבת מחוץ לגבולותיו.
       */
      _buildSearchBar(el, s){
        // ``sticky-note-outside``: ילד שקיים כדי לצאת מגבולות הפתק — ולכן הוא היחיד שאינו
        // חותך את עצמו כשהפתק מפסיק לחתוך (``.is-unclipped``, ``_syncNoteClipping``).
        const bar = createEl('div', 'sticky-note-search sticky-note-outside', { role: 'search' });
        const input = createEl('input', 'sticky-note-search-input', {
          type: 'text', placeholder: 'חפש בפתק...', 'aria-label': 'חיפוש בתוך הפתק',
          autocomplete: 'off', spellcheck: 'false'
        });
        const count = createEl('span', 'sticky-note-search-count', { 'aria-live': 'polite' });
        const prev = createEl('button', 'sticky-note-btn sticky-note-search-prev',
          { type: 'button', title: 'הקודם', 'aria-label': 'ההתאמה הקודמת' });
        prev.textContent = '▲';
        const next = createEl('button', 'sticky-note-btn sticky-note-search-next',
          { type: 'button', title: 'הבא', 'aria-label': 'ההתאמה הבאה' });
        next.textContent = '▼';
        const close = createEl('button', 'sticky-note-btn sticky-note-search-close',
          { type: 'button', title: 'סגירת החיפוש', 'aria-label': 'סגירת החיפוש' });
        close.textContent = '✕';
        bar.appendChild(input); bar.appendChild(count);
        bar.appendChild(prev); bar.appendChild(next); bar.appendChild(close);
        const room = createEl('div', 'sticky-note-search-room sticky-note-outside', { 'aria-hidden': 'true' });

        // **מיד אחרי הכותרת**, ולא בסוף הפתק: כשאין מקום מעל הפתק התיבה
        // עוברת לזרימה (``.is-search-inside``), והפתק הוא עמודת flex — כלומר
        // המקום ב-DOM הוא המקום על המסך. מעל הפתק היא ``absolute`` והמקום
        // ב-DOM אינו משנה דבר.
        const header = el.querySelector('.sticky-note-header');
        const anchor = header ? header.nextSibling : el.firstChild;
        el.insertBefore(room, anchor);
        el.insertBefore(bar, anchor);

        input.addEventListener('input', () => {
          s.term = String(input.value || '').trim();
          s.active = -1;
          this._applyNoteSearch(el, { activateFirst: true, reveal: true });
          s.justAutoFocused = s.active >= 0;
        });
        // ``stopPropagation`` כאן ולמטה בלי ``try``: הוא רק מציב דגל ואינו
        // זורק (DOM Standard).
        prev.addEventListener('click', (ev) => {
          ev.stopPropagation();
          this._stepNoteSearch(el, -1);
        });
        next.addEventListener('click', (ev) => {
          ev.stopPropagation();
          this._stepNoteSearch(el, 1);
        });
        close.addEventListener('click', (ev) => {
          ev.stopPropagation();
          this._closeNoteSearch(el, { returnFocus: true });
        });
        // **מקשים בתיבה אינם מבעבעים** — לא למאזינים של הפתק ולא לאלה של
        // העמוד (בדפדפן הריפו, למשל, Escape ברמת העמוד סוגר חלוניות).
        // ‏``isComposing``/229: בזמן הקלדה במקלדת IME ה-Enter שייך
        // להרכבה ולא לנו. מקור: MDN, ‏Element: keydown event.
        bar.addEventListener('keydown', (ev) => {
          ev.stopPropagation();
          if (ev.isComposing || ev.keyCode === 229) return;
          if (ev.key === 'Escape') {
            ev.preventDefault();
            this._closeNoteSearch(el, { returnFocus: true });
          } else if (ev.key === 'Enter' && ev.target === input) {
            ev.preventDefault();
            this._stepNoteSearch(el, ev.shiftKey ? -1 : 1);
          }
        });
        bar.addEventListener('keyup', (ev) => { ev.stopPropagation(); });
        bar.addEventListener('keypress', (ev) => { ev.stopPropagation(); });

        const ui = { bar, input, count, room, roomObserver: null, sizeObserver: null };
        this._watchSearchRoom(el, ui);
        return ui;
      }

      /**
       * האם יש מקום לתיבה **מעל** הפתק — ואם לא, היא עוברת לתוכו.
       *
       * פתק בקצה העליון של המסך, של הלוח או של מכל הריפו היה משאיר את
       * התיבה מחוץ למסך או חתוכה. ההכרעה נעשית על **חיישן**: אלמנט בלתי
       * נראה שתמיד יושב מעל הפתק, בגובה התיבה. על התיבה עצמה אי אפשר
       * להכריע — ברגע שהיא עוברת פנימה היא גלויה במלואה, וההכרעה הייתה
       * מתהפכת בחזרה בלי סוף.
       *
       * ‏``IntersectionObserver`` ולא חישוב ידני, כי הוא סופר חיתוך של
       * **כל** אב בשרשרת (משטח לוח עם ``overflow``, מכל הריפו), ולא רק של
       * המסך. מקור: המפרט, W3C Intersection Observer — "compute the
       * intersection", שמחיל את החיתוך של כל אב בשרשרת; ו-``observe`` מציב
       * ‏``previousThresholdIndex = -1``, ולכן ההודעה הראשונה מגיעה מיד.
       * נמדד בכרומיום: 0.29 כשהחיישן חתוך בחלקו על ידי אב, ו-1 אחרי
       * שהפתק זז.
       *
       * **כשהתיבה בתוך הפתק היא דוחפת את התוכן, ואינה מכסה אותו.** תיבה
       * ``absolute`` מתחת לכותרת הייתה מכסה את השורות הראשונות — ואולי
       * בדיוק את ההתאמה — ובפתק שאינו נגלל לא הייתה דרך לחשוף אותן. בזרימה
       * היא לוקחת את מקומה מגובה התצוגה, שממילא נגללת, והמלבן של הפתק לא
       * משתנה. (הכרעה שהמשתמש ביקש.)
       */
      _watchSearchRoom(el, ui){
        const syncHeight = () => { ui.room.style.height = ui.bar.offsetHeight + 'px'; };
        syncHeight();
        // התיבה נשברת לשתי שורות בפתק צר, ולכן גובה החיישן עוקב אחריה
        // גם בשינוי גודל הפתק.
        if (typeof ResizeObserver === 'function') {
          ui.sizeObserver = new ResizeObserver(syncHeight);
          ui.sizeObserver.observe(ui.bar);
        }
        if (typeof IntersectionObserver !== 'function') return;
        ui.roomObserver = new IntersectionObserver((records) => {
          const rec = records[records.length - 1];
          el.classList.toggle('is-search-inside', !(rec && rec.intersectionRatio >= 1));
        }, { threshold: [1] });
        ui.roomObserver.observe(ui.room);
      }

      /**
       * מעבר ההדגשה על התצוגה הנוכחית. רץ בסוף כל בנייה, ובכל הקלדה.
       *
       * **ההתאמה הפעילה נשמרת לפי מספר סידורי, ולא לפי היסט.** ההיסט אינו
       * זהות ששורדת עריכה (הלקח מסעיף ה-``details``), ובסימון צ'קבוקס — הבנייה
       * הנפוצה ביותר בזמן חיפוש — הטקסט המוצג זהה, ולכן הסידורי מדויק. אם
       * ההתאמות פחתו, היא נצמדת לאחרונה. איפוס לראשונה היה מאבד את המקום
       * בכל סימון.
       *
       * **ואין כאן גלילה אחרי בנייה:** נמדד שהגלילה הפנימית של הפתק שורדת
       * את הבנייה מחדש (400 לפני, 400 אחרי), ולכן אין מה לתקן.
       */
      _applyNoteSearch(el, opts){
        const entry = this._getEntry(el);
        const s = entry && entry.search;
        if (!s || !s.open) return;
        const view = el.querySelector('.sticky-note-tasks');
        const highlighter = window.TextHighlight;
        if (!view || !highlighter) return;
        s.paused = false;
        // הבנייה יוצרת כל בלוק סגור, חוץ ממה שבזיכרון — ומה שהחיפוש פתח
        // אינו בזיכרון. לכן הוא נפתח כאן שוב, לפני ההדגשה.
        if (s.openedDetails.size) {
          const boxes = view.querySelectorAll('details.sticky-md-details');
          s.openedDetails.forEach((i) => {
            if (boxes[i]) boxes[i].open = true;
            else s.openedDetails.delete(i);
          });
        }
        const hits = highlighter.highlightWithin(view, s.term, {
          className: NOTE_SEARCH_HIT_CLASS,
          skip: '.' + GENERATED_TEXT_CLASS,
        });
        s.count = hits.length;
        if (s.active >= hits.length) s.active = hits.length - 1;
        if (opts && opts.activateFirst && s.active < 0 && hits.length) s.active = 0;
        if (s.active >= 0) {
          // ``setActive`` ולא ``classList`` על העטיפה: התאמה שעוברת בין צמתים (מילה שחציה מודגש) עטופה בכמה חלקים,
          // וכולם צריכים להיצבע כפעילים.
          highlighter.setActive(view, NOTE_SEARCH_HIT_CLASS, hits[s.active]);
          if (opts && opts.reveal) this._revealSearchHit(el, view, hits[s.active]);
        }
        this._renderSearchCount(el);
      }

      /** בזמן עריכה התצוגה ריקה: המונה נמחק, ולא מציג "אין תוצאות". */
      _pauseNoteSearch(el){
        const entry = this._getEntry(el);
        const s = entry && entry.search;
        if (!s || !s.open) return;
        s.paused = true;
        this._renderSearchCount(el);
      }

      /** המונה, באותה צורה כמו בחיפוש במסמך: "3/7", "7 תוצאות", "אין תוצאות". */
      _renderSearchCount(el){
        const entry = this._getEntry(el);
        const s = entry && entry.search;
        const countEl = s && s.ui && s.ui.count;
        if (!countEl) return;
        if (s.paused || !s.term) { countEl.textContent = ''; return; }
        countEl.textContent = s.count > 0
          ? (s.active >= 0 ? `${s.active + 1}/${s.count}` : `${s.count} תוצאות`)
          : 'אין תוצאות';
      }

      /**
       * מעבר להתאמה הבאה (``1``) או הקודמת (``-1``), במעגל.
       *
       * **אותה התנהגות כמו בחיפוש במסמך**, כולל ה-Enter הראשון שנשאר על
       * ההתאמה שסומנה בהקלדה — כך החיפוש בפתק והחיפוש במסמך מגיבים לאותו
       * מקש באותה צורה.
       */
      _stepNoteSearch(el, dir){
        const entry = this._getEntry(el);
        const s = entry && entry.search;
        if (!s || !s.open || s.paused) return;
        const view = el.querySelector('.sticky-note-tasks');
        const highlighter = window.TextHighlight;
        if (!view || !highlighter) return;
        // ``hitsWithin`` ולא ``querySelectorAll`` על המחלקה: התאמה שעוברת בין צמתים עטופה בכמה חלקים, וכל חלק היה
        // נספר כהתאמה נפרדת.
        const hits = highlighter.hitsWithin(view, NOTE_SEARCH_HIT_CLASS);
        const n = hits.length;
        if (!n) return;
        if (dir > 0 && (s.justAutoFocused || s.active < 0)) {
          s.active = 0;
        } else {
          const from = s.active < 0 ? 0 : s.active;
          s.active = (from + dir + n) % n;
        }
        s.justAutoFocused = false;
        highlighter.setActive(view, NOTE_SEARCH_HIT_CLASS, hits[s.active]);
        this._revealSearchHit(el, view, hits[s.active]);
        this._renderSearchCount(el);
      }

      /**
       * מביא התאמה אל העין: פותח בלוק מתקפל סגור שהיא בתוכו, וגולל אליה.
       *
       * **הכרעה של המשתמש: בלוק סגור נפתח, והפתיחה אינה נכנסת לזיכרון
       * הפתיחה.** לכן הסידור שלו נרשם ב-``openedDetails`` ולא
       * ב-``entry.detailsOpen``, והבלוק נסגר חזרה כשהחיפוש נסגר. בלוק
       * שההתאמה נמצאת ב-``summary`` שלו אינו נפתח — ה-``summary`` גלוי גם
       * כשהבלוק סגור. ההכרעה מה לפתוח היא של המנוע (``openDetailsAround``), המשותפת לתצוגה בתוך
       * Claude; כאן רק נרשם מה נפתח.
       */
      _revealSearchHit(el, view, hit){
        const entry = this._getEntry(el);
        const s = entry && entry.search;
        const opened = openDetailsAround(hit, view);
        if (s && opened.length) {
          const boxes = view.querySelectorAll('details.sticky-md-details');
          opened.forEach((node) => {
            const i = Array.prototype.indexOf.call(boxes, node);
            if (i >= 0) s.openedDetails.add(i);
          });
        }
        // גלילה בתוך הפתק בלבד, ולא של המסמך שמתחתיו — ראו ``scrollIntoViewWithin``
        // ב-``utils/text-highlight.js``. ההתאמה היא עטיפה שהמודול יצר, ולכן הוא טעון.
        window.TextHighlight.scrollIntoViewWithin(view, hit);
      }

      /**
       * לחיצה ממושכת על התצוגה בזמן חיפוש — הדרך לעריכה במגע ובעכבר.
       *
       * **הכרעה של המשתמש:** בזמן חיפוש לחיצה רגילה אינה נכנסת לעריכה
       * (``_enterEditFromView``), ולחיצה ממושכת כן. כשהחיפוש סגור אין כאן
       * שום שינוי — הלחיצה הרגילה נכנסת לעריכה כמו תמיד.
       *
       * **הכניסה לעריכה קורית בשחרור, ולא כשהטיימר מסתיים.** הטיימר רק
       * "דורך" (ומסמן את השורה), והשחרור מבצע. שתי סיבות: (1) נמדד בכרומיום
       * במגע מדומה (``Input.synthesizeTapGesture`` עם ``duration``) שאחרי
       * לחיצה ממושכת **אין** ``click`` — רק ``pointerup`` — ולכן המאזין
       * הקיים של הלחיצה לא היה רץ; (2) ``pointerup`` של מגע הוא אירוע
       * שמעניק לדף "פעולת משתמש" (מקור: HTML Standard, "activation
       * triggering input event" — ‏``pointerup`` כש-``pointerType`` אינו
       * ``mouse``), ובלעדיה דפדפן נייד עשוי למקד את ה-``textarea`` בלי
       * לפתוח מקלדת — זה האחרון לא נבדק במכשיר אמיתי. ‏``pointercancel``
       * אחרי דריכה — הדפדפן לקח את המחווה לעצמו — מכובד כשחרור.
       *
       * **בזמן הלחיצה (במגע בלבד) נחסמות בחירת הטקסט ותפריט ההקשר של
       * הדפדפן**: ``user-select``/``-webkit-touch-callout`` דרך המחלקה
       * ``is-pressing``, וביטול ``contextmenu`` ו-``selectstart``. בעכבר אין
       * חסימה: שם אין תפריט על לחיצה ממושכת, וגרירה לבחירת טקסט מבטלת
       * ממילא את הלחיצה הממושכת (תזוזה מעל ``LONG_PRESS_SLOP_PX``).
       * מקורות: MDN, ‏Pointer events (``pointercancel``, ``pointerType``,
       * ``button``), ‏user-select, ‏-webkit-touch-callout (Safari ב-iOS בלבד),
       * ו-contextmenu/selectstart (שניהם ניתנים לביטול).
       */
      _enableViewLongPress(el, view){
        let timer = null, active = false, armed = false, touchLike = false;
        let startX = 0, startY = 0, row = null;
        const reset = () => {
          // בלי ``try``: ‏``clearTimeout`` על מזהה לא תקף (כולל ``null``) אינו
          // עושה דבר ואינו זורק. מקור: MDN, ‏clearTimeout().
          clearTimeout(timer);
          timer = null;
          if (row) row.classList.remove('is-press-armed');
          view.classList.remove('is-pressing');
          active = false; armed = false; touchLike = false; row = null;
        };
        const finish = () => {
          if (!active) return;
          const go = armed;
          const target = row;
          reset();
          if (!go) return;
          this._enterEditAt(el, sourceOffsetAt(target));
        };
        view.addEventListener('pointerdown', (ev) => {
          reset();
          if (!this._isNoteSearching(el) || ev.button !== 0) return;
          if (this._isViewControl(ev.target)) return;
          active = true;
          touchLike = ev.pointerType !== 'mouse';
          startX = ev.clientX; startY = ev.clientY;
          row = (ev.target && ev.target.closest) ? ev.target.closest('.sticky-task-line') : null;
          if (touchLike) view.classList.add('is-pressing');
          timer = setTimeout(() => {
            armed = true;
            if (row) row.classList.add('is-press-armed');
          }, LONG_PRESS_MS);
        });
        view.addEventListener('pointermove', (ev) => {
          if (!active) return;
          if (Math.abs(ev.clientX - startX) > LONG_PRESS_SLOP_PX || Math.abs(ev.clientY - startY) > LONG_PRESS_SLOP_PX) reset();
        });
        view.addEventListener('pointerup', finish);
        view.addEventListener('pointercancel', finish);
        // עכבר שיצא מהתצוגה באמצע לחיצה אינו מקבל ``pointerup`` כאן.
        view.addEventListener('pointerleave', (ev) => { if (ev.pointerType === 'mouse') reset(); });
        view.addEventListener('contextmenu', (ev) => { if (active && touchLike) ev.preventDefault(); });
        view.addEventListener('selectstart', (ev) => { if (active && touchLike) ev.preventDefault(); });
      }

      // ===== שרשורי תגובות ===================================================
      //
      // שיחה קצרה על פתק, בין המשתמש לסוכנים שעובדים דרך ה-MCP. המודל וכל הכתיבה
      // בשרת (``note_threads.py``, דרך ``/api/sticky-notes/note/<id>/threads``), וכאן
      // רק התצוגה: בועה לכל שרשור מעל הפתק, וחלונית לשרשור אחד. ההתנהגות הנראית —
      // ``docs/user/sticky_notes.rst``; הנימוק — ``docs/dev/sticky_notes_extending_ui.rst``,
      // בסעיף על שרשורי התגובות.
      //
      // **המצב חי ב-``entry.threads``**, לצד ``entry.search``: התקצירים כפי שהשרת
      // החזיר, טיוטות שטרם נשלחו, והחלונית הפתוחה. האלמנטים הם ילדים של הפתק — זזים
      // איתו ונמחקים איתו, כמו תיבת החיפוש — וממוקמים ``absolute``, ולכן אינם משנים
      // את המלבן שלו (``_notePayloadFromEl`` קורא ממנו את המיקום).
      //
      // **חלונית אחת לכל המנהל.** פתיחת שרשור בפתק אחד סוגרת את החלונית שבפתק אחר:
      // שתי חלוניות פתוחות מכסות זו את זו, והטיוטה נשמרת ממילא.
      //
      // **"עצר ומחכה לך"** — שרשור שסוכן עצר בו ומחכה לתשובה (``blocked`` בתקציר) דופק: הבועה כשהחלונית שלו סגורה,
      // "+N" ושורת הרשימה כשהוא מוסתר שם, והתווית ליד שם הכותב כשהחלונית פתוחה — כולם בשעון אחד (``alignKnocks``).
      // התקצירים מגיעים בלי רענון: הדגימה נושאת לכל פתק את סימן השינוי של השרשורים שלו, וכל תקציר שמגיע מהשרת עובר
      // במקום אחד (``_applyThreadSummaries``), שמחיל רק מה שחדש ממה שמוצג.

      /** מצב השרשורים של פתק שזה עתה רונדר, מתוך התקצירים שהגיעו איתו. */
      _initNoteThreads(el, note){
        const entry = this._getEntry(el);
        if (!entry) return;
        const list = this._threadsFromServer(note.threads);
        // סימן השינוי של התקצירים האלה (``threads_revision``) — רק כשהתקצירים עצמם הגיעו: בלעדיהם (פתק מהקאש, או
        // ``threads_unavailable``) אין לו מה לתאר, והוא נשאר ``null`` — "לא ידוע", והדגימה הבאה מביאה אותם.
        const revision = list ? threadsRevisionOf(note.threads_revision) : null;
        // **מכאן והלאה המקור הוא ``entry.threads``.** העותק שעל אובייקט הפתק היה מתיישן
        // בכתיבה הראשונה, ומי שהיה קורא ממנו היה מקבל מצב שכבר אינו קיים. (הקאש המקומי אינו
        // שומר תקצירים בכלל — זה של ``_saveCache``, בנקודת הכתיבה.)
        delete note.threads;
        delete note.threads_revision;
        entry.threads = {
          list: list || [],
          // **סימן השינוי שהבועות משקפות** — ``_applyThreadSummaries`` מחיל תקצירים רק כשהסימן שלהם גדול ממנו.
          revision,
          // השרשורים שזה עתה התחילו לחכות, בעדכון שהגיע מבחוץ — הקפיצה של הנקודה (``_knockPop``) רצה עליהם פעם אחת,
          // ברינדור של העדכון הזה בלבד (``_applyThreadSummaries`` מרוקן אותו מיד אחריו).
          popPending: new Set(),
          unavailable: false,
          drafts: new Map(),   // 'new' או מזהה שרשור ← טקסט שטרם נשלח
          // מזהה שרשור ← ``{commentId, text}``: עריכה של תגובה שטרם נשמרה. כמו ``drafts`` היא נשארת
          // כשהחלונית נסגרת, וחוזרת כשהשרשור נפתח שוב (``_resumeCommentUi``). עריכה אחת לכל שרשור.
          editDrafts: new Map(),
          open: null,          // החלונית הפתוחה — ראו ``_openThread``
          menuOpen: false,     // רשימת "+N"
          hidden: [],          // השרשורים שבתוך "+N", מהפריסה האחרונה
          row: null,           // שורת הבועות והחיישן שמעליה
          panel: null,         // רכיבי החלונית — ראו ``_ensureThreadPanel``
          menu: null,          // אלמנט רשימת "+N"
          refreshing: false,
        };
        this._renderThreadRow(el);
        this._syncThreadsButton(el);
      }

      /**
       * תקצירי שרשורים מהשרת ← רשימה בצורה שהממשק סומך עליה, או ``null``.
       *
       * הערכים הגיעו מחוץ לתהליך (U3): כל שדה נבדק בטיפוס שלו, ושורה בלי מזהה או בלי
       * מספר נזרקת — בועה בלי מזהה אי אפשר לפתוח, ובלי מספר אין לה שם ואין לה גוון.
       * ``null`` כשהערך אינו רשימה כלל: "לא ידוע", ולא "אין שרשורים".
       */
      _threadsFromServer(raw){
        if (!Array.isArray(raw)) return null;
        const out = [];
        for (const row of raw) {
          if (!row || typeof row !== 'object') continue;
          const id = typeof row.id === 'string' ? row.id : '';
          const number = (Number.isInteger(row.number) && row.number > 0) ? row.number : 0;
          if (!id || !number) continue;
          out.push({
            id,
            number,
            resolved: row.status === 'resolved',
            count: (Number.isInteger(row.comment_count) && row.comment_count >= 0) ? row.comment_count : 0,
            awaitsUser: row.awaits_user === true,
            // "עצר ומחכה לך" — דרגה מעל "מחכה לך" (``nt.blocked_on_user``): הבועה דופקת.
            blocked: row.blocked_on_user === true,
          });
        }
        return out;
      }

      /**
       * תגובה מהשרת (``_comment_out``) ← צורה בטוחה לתצוגה, או ``null``.
       *
       * ``authorKind`` — מי כתב: ``'user'``, ``'agent'``, או ריק ל"התגובה נמחקה". רק תגובה של
       * ``'user'`` מקבלת עיפרון; השרת אוכף את זה בעצמו (``comment_not_editable``). ``deleted`` רק כשהשרת
       * אמר ``true`` במפורש — ערך אחר אינו "נמחקה" (U3).
       */
      _commentFromServer(raw){
        if (!raw || typeof raw !== 'object') return null;
        const str = (v) => (typeof v === 'string' ? v : '');
        const kind = str(raw.author_kind);
        return {
          id: str(raw.id),
          authorKind: (kind === 'user' || kind === 'agent') ? kind : '',
          label: str(raw.author_label),
          initials: str(raw.author_initials),
          // הגוון נקבע בשרת (``_author_tone``), ולכן אין כאן רשימה שנייה שלו: ערך שאין
          // לו כלל ב-CSS מקבל את הגוון הניטרלי של "סוכן אחר".
          tone: str(raw.author_tone),
          workingOn: str(raw.working_on),
          body: str(raw.body),
          createdAt: str(raw.created_at),
          editedAt: str(raw.edited_at),
          deleted: raw.deleted === true,
          // הסוכן סימן את התגובה "עצר ומחכה לך" — הסימון ולא המצב: התווית מוצגת רק כשהשרשור עדיין מחכה בגללה
          // (``_isWaitingComment``).
          blocksOnUser: raw.blocks_on_user === true,
        };
      }

      /**
       * מצב שרשור מהשרת (``_thread_state_out``, ועם ``comments`` בקריאת שרשור) ← צורה
       * בטוחה, או ``null``. ``comments`` הוא ``null`` כשהתשובה לא נשאה תגובות (כתיבה).
       * ``revision`` הוא מספר שלם אי-שלילי, או ``null`` כשהשרת לא שלח כזה — ואז שום כתיבה אינה
       * נחשבת "היחידה מאז" (``_nextRevision``), והשרשור נטען מחדש.
       */
      _threadStateFromServer(raw){
        const rows = this._threadsFromServer([raw]);
        if (!rows || !rows.length) return null;
        const t = rows[0];
        t.resolvedBy = typeof raw.resolved_by_label === 'string' ? raw.resolved_by_label : '';
        t.resolvedAt = typeof raw.resolved_at === 'string' ? raw.resolved_at : '';
        t.revision = Number.isInteger(raw.revision) && raw.revision >= 0 ? raw.revision : null;
        t.comments = Array.isArray(raw.comments)
          ? raw.comments.map((c) => this._commentFromServer(c)).filter(Boolean)
          : null;
        return t;
      }

      /**
       * הגרסה שהשרשור הגיע אליה **אם הכתיבה שלנו הייתה היחידה** מאז ש-``thread`` נקרא — או ``null``
       * כשאין גרסה ידועה. בשרת כל כתיבה מוסיפה אחת לגרסה (``nt.thread_revision``), ולכן גרסה אחרת
       * בתשובה פירושה שמישהו נוסף כתב בינתיים — לשונית אחרת או סוכן — ומה שמוצג ועוד השינוי שלנו
       * אינם המצב. מספר התגובות אינו תחליף: מחיקה ותשובה מקבילות משאירות אותו כמו שהיה, ועריכה אינה
       * משנה אותו בכלל. שרשור חדש מתחיל מאפס, ולכן היצירה שלו היא גרסה 1.
       *
       * ``thread`` נקרא **ברגע שהתשובה מגיעה**, ולא כשהבקשה יצאה — אותו ``open.thread`` שממנו נבנית
       * הרשימה שתוצג. טעינה שהסתיימה בזמן ההמתנה כבר יכולה לכלול את הכתיבה שלנו, ואז הגרסה שלה ועוד
       * אחת אינה הגרסה בתשובה, והשרשור נטען שוב — במקום שהתגובה שלנו תוצג פעמיים.
       */
      _nextRevision(thread, creating){
        if (creating) return 1;
        return thread && Number.isInteger(thread.revision) ? thread.revision + 1 : null;
      }

      /**
       * **המקום היחיד שמחיל תקצירי שרשורים מהשרת על הבועות** — מכל מקור: רענון התקצירים (``_refreshThreadSummaries``),
       * פתק שנקרא טרי (``_applyServerThreads``, מתוך ``_reconcileServerNote``), טעינה של שרשור ותשובות של כתיבה.
       *
       * **רק כשהם חדשים ממה שמוצג**, לפי סימן השינוי (``threads_revision``, ``threadsRevisionOf``): בשרת הוא רק עולה, ולכן
       * סימן שאינו גדול מ-``st.revision`` שייך לקריאה ישנה או לאותו מצב — והתשובות חוזרות בכל סדר (דגימה, רענון, כתיבה).
       * בלי סימן — מוחל, כמו עד היום. ``rawThreads`` שאינו רשימה הוא "לא ידוע", ואינו מוחל (``false``).
       *
       * ``opts.live`` — העדכון הגיע מבחוץ (הדגימה, פתק שנקרא טרי), ולא מכתיבה שלנו. רק אז:
       *
       * - **הקפיצה** של שרשור שזה עתה התחיל לחכות (``_knockPop``) — ורק כשהסימן הקודם היה ידוע: פתק שהבועות שלו מגיעות
       *   לראשונה (מהקאש, או אחרי ``threads_unavailable``) אינו "תגובה שהגיעה בעמוד פתוח", וקפיצה שם הייתה קפיצה בטעינה.
       *   הקפיצה של שרשור שהחלונית שלו פתוחה שייכת לתווית בחלונית (``open.popLabel``); של כל השאר — לבועה, ל-"+N" או
       *   לרשימה שלו, ברינדור הזה בלבד.
       * - **החלונית הפתוחה חייבת טעינה שקטה** — ובלי תנאי על הסימן הקודם: הבועה שלה פעילה ולכן שותקת, ובלי הטעינה
       *   התגובה החדשה — והתווית "עצר ומחכה לך" — לא היו מוצגות בה. **החוב נרשם על החלונית** (``open.reloadWanted``)
       *   ונפרע ב-``_drainThreadReload``, ולא נזרק כשאי אפשר לטעון ברגע הזה (טעינה או כתיבה באוויר): הסימן שהוחל כאן
       *   מתאר את הבועות, ולא את מה שהחלונית מציגה.
       *
       * :returns: ``true`` כשהתקצירים הוחלו.
       */
      _applyThreadSummaries(el, rawThreads, rawRevision, opts){
        const entry = this._getEntry(el);
        const st = entry && entry.threads;
        if (!st) return false;
        const list = this._threadsFromServer(rawThreads);
        if (!list) return false;
        const revision = threadsRevisionOf(rawRevision);
        if (revision !== null && st.revision !== null && revision <= st.revision) return false;
        const live = !!(opts && opts.live);
        const pops = live && st.revision !== null;
        const wasBlocked = new Set(st.list.filter((t) => t.blocked).map((t) => t.id));
        st.list = list;
        st.unavailable = false;
        if (revision !== null) st.revision = revision;
        const open = st.open && !st.open.isNew ? st.open : null;
        if (pops) {
          for (const t of list) {
            if (!t.blocked || wasBlocked.has(t.id)) continue;
            if (open && open.id === t.id) open.popLabel = true;
            else st.popPending.add(t.id);
          }
        }
        this._renderThreadRow(el);
        // הקפיצה שייכת לעדכון הזה בלבד: מה שלא נבנה בו (פתק ממוזער, שורה שלא הוצגה) אינו קופץ ברינדור מאוחר יותר.
        st.popPending.clear();
        this._syncThreadsButton(el);
        if (live && open) {
          open.reloadWanted = true;
          this._drainThreadReload(el);
        }
        return true;
      }

      /**
       * **פורע את החוב של החלונית הפתוחה — טעינה שקטה — כשמותר** (``open.reloadWanted``). החוב נרשם כשעדכון מבחוץ אמר
       * שהשרשורים של הפתק השתנו בזמן שהחלונית פתוחה (``_applyThreadSummaries``), ונשאר רשום עד שטעינה של החלונית הזו
       * באמת יצאה אחריו. **הוא רשומה משלו, ולא סימן השינוי** (``st.revision``): הסימן מתאר את הבועות, והוא כבר זז כשהתקצירים
       * הוחלו — גם כשהחלונית עוד מציגה את השרשור הישן.
       *
       * מה שעוצר את הטעינה (``_loadThread``, השער של ``quiet``) — טעינה שכבר באוויר, כתיבה של החלונית, חלונית שאינה
       * ``ready`` — משאיר את החוב רשום, ולכן הפונקציה נקראת מכל מקום שבו העצירה נגמרת: בסוף כל טעינה, כשהדגל של כתיבה
       * יורד (שליחה, עריכה ומחיקה), ובכל סבב דגימה (``_applyThreadsFromPoll``) — שם נפרע גם חוב של טעינה שנכשלה, בקצב
       * הדגימה ולא בלולאה.
       */
      _drainThreadReload(el){
        if (this._destroyed) return;
        const entry = this._getEntry(el);
        const open = entry && entry.threads && entry.threads.open;
        if (!open || open.isNew || !open.reloadWanted) return;
        this._loadThread(el, open.id, { quiet: true });
      }

      /**
       * תקצירי השרשורים שבפתק שנקרא טרי מהשרת (``GET /note/<id>``, הרשימה, הפתק שמעל עמוד) — דרך
       * ``_applyThreadSummaries``, כעדכון מבחוץ. פתק שהשרת לא הצליח לקרוא לו שרשורים מגיע בלי ``threads``, ואז אין כאן
       * כלום: "לא נטענו" אינו "אין".
       */
      _applyServerThreads(entry, server){
        if (!entry || !entry.el || !server || !Array.isArray(server.threads)) return;
        this._applyThreadSummaries(entry.el, server.threads, server.threads_revision, { live: true });
      }

      /**
       * **הקפיצה של "עצר ומחכה לך"** — ``bellPop`` של ``bell-button`` ב-finesse (``AnimUtils.MOTION.knockPop``): מעבר מצב,
       * ולכן דרך ``AnimUtils.play`` (שבודקת גם הפחתת תנועה), ופעם אחת לכל הגעה. היא רצה מעל הדפיקה, שהיא ``animation`` של
       * CSS על אותו ``transform``: אנימציה של ``Element.animate`` גוברת עליה בזמן שהיא רצה, ואחריה הדפיקה ממשיכה.
       */
      _knockPop(target){
        const A = window.AnimUtils;
        const m = A && A.MOTION && A.MOTION.knockPop;
        if (!target || !m || typeof A.play !== 'function') return;
        A.play([target], [{ transform: `scale(${m.from})` }, { transform: 'scale(1)' }], m);
      }

      /**
       * האם התגובה ``c`` היא זו שהשרשור ``thread`` מחכה בגללה — התווית "עצר ומחכה לך" בחלונית. רק כשהשרשור עדיין מחכה
       * (``blocked``, המצב מהשרת), ורק על התגובה האחרונה, שממנה המצב נגזר — ושהיא מסומנת. תגובה מסומנת ישנה, שנענתה
       * אחריה, אינה נושאת תווית: אין כאן סימון היסטורי.
       */
      _isWaitingComment(thread, c){
        if (!thread || !thread.blocked || !c || !c.blocksOnUser || !Array.isArray(thread.comments)) return false;
        return thread.comments.length > 0 && thread.comments[thread.comments.length - 1] === c;
      }

      /** רשימת הפתקים חזרה בלי תקצירים (``threads_unavailable``): לא "אין", אלא "לא נטענו". */
      _markThreadsUnavailable(){
        for (const entry of this.notes.values()) {
          if (!entry || !entry.threads) continue;
          entry.threads.unavailable = true;
          this._syncThreadsButton(entry.el);
        }
      }

      /** כפתור 💬: זמין, מושבת (פתק ממוזער), "לא נטענו", או לחוץ בזמן שרשור חדש. */
      _syncThreadsButton(el){
        const btn = (el && el.querySelector) ? el.querySelector('.sticky-note-threads-btn') : null;
        const entry = this._getEntry(el);
        const st = entry && entry.threads;
        if (!btn || !st) return;
        const minimized = el.classList.contains('is-minimized');
        const composing = !!(st.open && st.open.isNew);
        btn.disabled = minimized;
        btn.classList.toggle('is-unavailable', st.unavailable && !minimized);
        btn.setAttribute('aria-pressed', composing ? 'true' : 'false');
        btn.title = minimized ? 'הפתק ממוזער — פתחו אותו כדי לנהל שרשורים'
          : (st.unavailable ? 'השרשורים לא נטענו — לחיצה תנסה שוב'
            : (composing ? 'ביטול השרשור החדש' : 'שרשור חדש'));
      }

      /** לחיצה על 💬: ניסיון חוזר כשהתקצירים לא נטענו, ואחרת שרשור חדש (או ביטולו). */
      _onThreadsButton(el){
        const entry = this._getEntry(el);
        const st = entry && entry.threads;
        if (!st || el.classList.contains('is-minimized')) return;
        if (st.unavailable) { this._refreshThreadSummaries(el); return; }
        if (st.open && st.open.isNew) this._closeThreadPanel(el, { returnFocus: true });
        else this._openNewThread(el);
      }

      /**
       * **הפתק מפסיק לחתוך כשיש לו ילדים מחוץ לגבולותיו** — תיבת החיפוש, בועות
       * השרשורים, החלונית שלהם, תפריט ⋮, והחלונית "כלי MD". זה המנגנון של החיפוש (``docs/dev/sticky_notes_extending_ui.rst``,
       * "התיבה: ילד של הפתק"), מוכלל: ``overflow: visible`` על הפתק, וכל ילד אחר חותך
       * את עצמו — ``.is-unclipped`` ב-CSS. מקום אחד מחליט, כדי שהפיצ'רים לא יכבו
       * זה לזה את המצב.
       */
      _syncNoteClipping(el){
        const entry = this._getEntry(el);
        const st = entry && entry.threads;
        const threadsOutside = !!(st && (st.row || st.panel || st.menu));
        // תפריט ⋮ יוצא מהפתק כשהפתק נמוך ממנו — פתק ממוזער הוא שורת הכותרת בלבד.
        const menuOutside = !!(entry && entry.noteMenu);
        // החלונית "כלי MD" יושבת ליד הפתק — מעליו, בצד או מתחתיו — ולא בתוכו (``_layoutMdTools``).
        const mdToolsOutside = !!(entry && entry.mdTools);
        el.classList.toggle('is-unclipped',
          this._isNoteSearching(el) || threadsOutside || menuOutside || mdToolsOutside);
      }

      /**
       * כמה תאים נכנסים בשורת הבועות — ``floor((W − 2·inset) / slot)``, הנוסחה מהעיצוב
       * ("floor((רוחב הפתק − 20) / 44)").
       *
       * **המספרים נקראים מה-CSS** (``--thread-slot`` ו-``--thread-row-inset`` על השורה)
       * ולא מוקלדים כאן שוב: הם קובעים גם את הפריסה עצמה, ושני עותקים של אותו מימד
       * נסחפים (H7, סעיף 4). ``offsetWidth`` ולא המלבן: הפתק נכנס באנימציית קנה מידה
       * (``noteAppear``), והמלבן קטן ממנו בזמנה. ``Infinity`` כשה-CSS לא נטען — אז אין
       * פריסה בכלל, וכל הבועות מוצגות.
       */
      _threadRowCapacity(el, row){
        const cs = getComputedStyle(row);
        const slot = parseFloat(cs.getPropertyValue('--thread-slot'));
        const inset = parseFloat(cs.getPropertyValue('--thread-row-inset'));
        if (!(slot > 0) || !Number.isFinite(inset)) return Infinity;
        return Math.max(1, Math.floor((el.offsetWidth - 2 * inset) / slot));
      }

      /**
       * אילו בועות מוצגות, ומה נכנס ל-"+N". טהור — בלי DOM — ולכן נבדק ישירות.
       *
       * כשהכול נכנס בשורה — הכול מוצג, ואין "+N". אחרת ``capacity − 1`` תאים לבועות,
       * והאחרון ל-"+N" (העיצוב: "floor(...) − 1. האחרונה מתחלפת ב-'+N'"). **בועת השרשור
       * החדש תמיד מוצגת** — החלונית שלה מצביעה עליה — ותופסת את התא שלפני "+N".
       */
      _threadRowLayout(threads, capacity, composingNew){
        const total = threads.length + (composingNew ? 1 : 0);
        if (total <= capacity) return { shown: threads.slice(), hidden: [], chip: false };
        const slots = Math.max(0, capacity - 1 - (composingNew ? 1 : 0));
        return { shown: threads.slice(0, slots), hidden: threads.slice(slots), chip: true };
      }

      /**
       * בונה מחדש את שורת הבועות של הפתק — או מסיר אותה כשאין מה להציג.
       *
       * הבועות נבנות מאפס בכל קריאה (המצב חי ב-``entry.threads``, לא ב-DOM), ולכן
       * הפוקוס עובר לבועה החדשה שמחליפה את זו שהייתה בפוקוס — אחרת מקלדת הייתה
       * מאבדת את מקומה בכל רענון.
       */
      _renderThreadRow(el){
        const entry = this._getEntry(el);
        const st = entry && entry.threads;
        if (!st) return;
        const composingNew = !!(st.open && st.open.isNew);
        const show = !el.classList.contains('is-minimized') && (st.list.length > 0 || composingNew);
        if (!show) {
          this._removeThreadRow(st);
          this._syncNoteClipping(el);
          return;
        }
        if (!st.row) st.row = this._buildThreadRow(el);
        const row = st.row.row;
        const focused = (document.activeElement && row.contains(document.activeElement))
          ? document.activeElement.getAttribute('data-thread-id') : null;
        row.textContent = '';
        const layout = this._threadRowLayout(st.list, this._threadRowCapacity(el, row), composingNew);
        const activeId = (st.open && !st.open.isNew) ? st.open.id : null;
        layout.shown.forEach((t) => row.appendChild(this._buildThreadBubble(el, t, t.id === activeId)));
        if (composingNew) row.appendChild(this._buildNewThreadBubble(el, st.list.length + 1));
        st.hidden = layout.hidden;
        if (layout.chip) {
          const activeHidden = !!activeId && layout.hidden.some((t) => t.id === activeId);
          row.appendChild(this._buildThreadChip(el, layout.hidden, activeHidden || st.menuOpen, activeId));
        } else {
          // הכול נכנס עכשיו בשורה (הפתק הורחב, או שהרשימה התקצרה) — אין מה לפרוש.
          this._dropThreadMenu(st);
        }
        if (st.menuOpen) this._renderThreadMenu(el);
        // השעון המשותף, והקפיצות של שרשורים שזה עתה התחילו לחכות — אחרי שהבועות, "+N" והרשימה בעמוד.
        alignKnocks(row);
        this._flushKnockPops(row);
        if (st.menu) {
          alignKnocks(st.menu);
          this._flushKnockPops(st.menu);
        }
        if (focused) {
          const again = row.querySelector(`[data-thread-id="${CSS.escape(focused)}"]`);
          if (again) again.focus({ preventScroll: true });
        }
        this._syncNoteClipping(el);
      }

      /**
       * השורה והחיישן שמעליה, מיד אחרי הכותרת — בדיוק כמו תיבת החיפוש.
       *
       * **החיישן מכריע אם יש מקום מעל הפתק**, כמו ``_watchSearchRoom``: אלמנט בלתי נראה
       * בגובה אזור הבועות (העיצוב: 44px), שיושב תמיד מעל הפתק. כשהוא חתוך — הפתק בקצה
       * העליון של המסך, של הלוח או של מכל הריפו — הבועות עוברות לתחתית והחלונית נפתחת
       * כלפי מעלה (``.is-threads-below``). ההכרעה על חיישן ולא על הבועות עצמן, כי ברגע
       * שהבועות עוברות למטה הן גלויות, וההכרעה הייתה מתהפכת בחזרה בלי סוף.
       */
      _buildThreadRow(el){
        const room = createEl('div', 'sticky-threads-room sticky-note-outside', { 'aria-hidden': 'true' });
        const row = createEl('div', 'sticky-threads sticky-note-outside', { role: 'group', 'aria-label': 'שרשורי תגובות' });
        const header = el.querySelector('.sticky-note-header');
        const anchor = header ? header.nextSibling : el.firstChild;
        el.insertBefore(room, anchor);
        el.insertBefore(row, anchor);
        this._observeThreadRoom(el, room);
        this._observeThreadNoteSize(el);
        return { row, room };
      }

      /** מסיר את השורה ואת החיישן, ומפסיק לעקוב אחריהם. */
      _removeThreadRow(st){
        if (!st.row) return;
        if (this._threadRoomObserver) this._threadRoomObserver.unobserve(st.row.room);
        const note = st.row.row.parentElement;
        st.row.row.remove();
        st.row.room.remove();
        st.row = null;
        st.hidden = [];
        this._dropThreadMenu(st);
        this._unobserveThreadNoteIfIdle(note, st);
      }

      /** מעקב הגודל נחוץ רק כשיש מעל הפתק משהו שתלוי ברוחבו — שורה או חלונית. */
      _unobserveThreadNoteIfIdle(note, st){
        if (!note || st.row || st.panel || !this._threadSizeObserver) return;
        this._threadSizeObserver.unobserve(note);
      }

      /**
       * משקיף אחד לכל החיישנים של המנהל. ``threshold: [1]`` — כל חיתוך של החיישן מוריד
       * את הבועות; ``observe`` מוסר הודעה ראשונה מיד (``previousThresholdIndex = -1``,
       * W3C Intersection Observer), כמו ב-``_watchSearchRoom``.
       */
      _observeThreadRoom(el, room){
        if (typeof IntersectionObserver !== 'function') return;
        if (!this._threadRoomObserver) {
          this._threadRoomObserver = new IntersectionObserver((records) => {
            for (const rec of records) {
              const note = rec.target.parentElement;
              if (!note) continue;
              const below = !(rec.intersectionRatio >= 1);
              if (note.classList.contains('is-threads-below') === below) continue;
              note.classList.toggle('is-threads-below', below);
              this._layoutThreadUi(note);
            }
          }, { threshold: [1] });
        }
        this._threadRoomObserver.observe(room);
      }

      /**
       * מעקב אחר רוחב הפתק — שינוי גודל ביד, צמצום למסך, סיבוב מכשיר — כדי שמספר הבועות
       * וחלונית פתוחה יתאימו לרוחב החדש. משקיף אחד לכל המנהל; ``unobserve`` בפירוק.
       */
      _observeThreadNoteSize(el){
        if (typeof ResizeObserver !== 'function') return;
        if (!this._threadSizeObserver) {
          this._threadSizeObserver = new ResizeObserver((records) => {
            for (const rec of records) {
              const note = rec.target;
              if (!note.isConnected) continue;
              this._renderThreadRow(note);
              this._layoutThreadUi(note);
            }
          });
        }
        this._threadSizeObserver.observe(el);
      }

      /** תווית נגישה לבועה: מספר, כמה תגובות, ומה המצב — "עצר ומחכה לך" במקום "מחכה לך" כשהסוכן עצר. */
      _threadBubbleLabel(t){
        const parts = [`שרשור ${t.number}`, commentCountLabel(t.count)];
        if (t.resolved) parts.push('נפתר');
        if (t.blocked) parts.push(KNOCK_LABEL);
        else if (t.awaitsUser) parts.push('מחכה לך');
        return parts.join(' · ');
      }

      /**
       * הנקודה האדומה של "מחכה לך" — ודופקת כשהשרשור "עצר ומחכה לך" (``knocking``). ``popIds`` — השרשורים שהנקודה הזו
       * מייצגת: כשהקפיצה של אחד מהם ממתינה ברינדור הזה (``st.popPending``), הנקודה מסומנת לה, והיא רצה פעם אחת אחרי
       * שהנקודה בעמוד (``_flushKnockPops``).
       */
      _buildWaitingDot(cls, knocking, st, popIds){
        const dot = createEl('span', cls, { 'aria-hidden': 'true' });
        if (knocking) dot.classList.add('is-knocking');
        const ids = Array.isArray(popIds) ? popIds : [];
        if (knocking && st && ids.some((id) => st.popPending.has(id))) {
          ids.forEach((id) => st.popPending.delete(id));
          dot.dataset.knockPop = '1';
        }
        return dot;
      }

      /** מריץ את הקפיצה על נקודות שסומנו לה ב-``_buildWaitingDot`` — אחרי שהן בעמוד, כי ``animate`` צריך אלמנט מחובר. */
      _flushKnockPops(root){
        if (!root || typeof root.querySelectorAll !== 'function') return;
        for (const dot of root.querySelectorAll('[data-knock-pop]')) {
          delete dot.dataset.knockPop;
          this._knockPop(dot);
        }
      }

      /**
       * תא בשורה: הבועה (כפתור), המקל ונקודת העיגון על קו הפתק.
       *
       * **הכפתור הוא הבועה עצמה, ושטח הלחיצה מורחב ב-``::after``** ל-44×44 בלי לחפוף את
       * השכנה (ראו ב-CSS). כך ערכת הניגודיות הגבוהה — שכופה על כל ``button`` רקע שחור
       * וגבול לבן — מציירת בועה שחורה, ולא קופסה של 44×44 סביבה.
       */
      _buildThreadBubble(el, t, active){
        const slot = createEl('div', 'sticky-thread-slot');
        slot.dataset.tone = String((t.number - 1) % THREAD_TONE_COUNT);
        if (t.resolved) slot.classList.add('is-resolved');
        const btn = createEl('button', 'sticky-thread-bubble', {
          type: 'button',
          'aria-label': this._threadBubbleLabel(t),
          'aria-expanded': active ? 'true' : 'false',
          'data-thread-id': t.id,
        });
        if (active) btn.classList.add('is-active');
        btn.textContent = t.resolved ? '✓' : formatCount(t.count);
        // **"עצר ומחכה לך" דופק רק כשהחלונית של השרשור סגורה** — כשהיא פתוחה, הבועה פעילה ושותקת, והדפיקה עוברת
        // לתגובה עצמה בחלונית. השעון המשותף מיושר אחרי שהשורה בעמוד (``alignKnocks`` ב-``_renderThreadRow``).
        const knocking = t.blocked && !active;
        if (knocking) slot.classList.add('is-knocking');
        if (t.awaitsUser) {
          btn.appendChild(this._buildWaitingDot('sticky-thread-waiting', knocking, this._getEntry(el).threads, [t.id]));
        }
        btn.addEventListener('click', (ev) => { ev.stopPropagation(); this._toggleThread(el, t.id); });
        slot.appendChild(btn);
        slot.appendChild(createEl('span', 'sticky-thread-stick', { 'aria-hidden': 'true' }));
        slot.appendChild(createEl('span', 'sticky-thread-anchor', { 'aria-hidden': 'true' }));
        return slot;
      }

      /** בועת השרשור החדש: קו מקווקו ו-"+", בגוון הבא בתור (העיצוב, מצב 8). */
      _buildNewThreadBubble(el, number){
        const slot = createEl('div', 'sticky-thread-slot is-new');
        slot.dataset.tone = String((number - 1) % THREAD_TONE_COUNT);
        const btn = createEl('button', 'sticky-thread-bubble is-active', {
          type: 'button',
          'aria-label': `שרשור ${number} — חדש, יישמר עם התגובה הראשונה`,
          'aria-expanded': 'true',
          'data-thread-id': 'new',
        });
        btn.textContent = '+';
        btn.addEventListener('click', (ev) => { ev.stopPropagation(); this._closeThreadPanel(el, { returnFocus: true }); });
        slot.appendChild(btn);
        slot.appendChild(createEl('span', 'sticky-thread-stick', { 'aria-hidden': 'true' }));
        slot.appendChild(createEl('span', 'sticky-thread-anchor', { 'aria-hidden': 'true' }));
        return slot;
      }

      /**
       * "+N" — השרשורים שלא נכנסו בשורה. נקודת "מחכה לך" אם אחד מהם מחכה (העיצוב), **ו-"+N" דופק** כשאחד מהם "עצר
       * ומחכה לך" והחלונית שלו סגורה (``activeId`` — השרשור שהחלונית שלו פתוחה: שם הדפיקה עוברת לתגובה).
       *
       * המקל והעיגון קיימים גם כאן, בלתי נראים, כדי שהבועה תשב בגובה של שכנותיה
       * בלי מספר משלה.
       */
      _buildThreadChip(el, hidden, active, activeId){
        const slot = createEl('div', 'sticky-thread-slot is-chip');
        const btn = createEl('button', 'sticky-thread-bubble sticky-thread-more', {
          type: 'button',
          'aria-label': `עוד ${formatCount(hidden.length)} שרשורים`,
          'aria-haspopup': 'true',
          'aria-expanded': this._getEntry(el).threads.menuOpen ? 'true' : 'false',
          'data-thread-id': 'more',
          'data-testid': 'thread-overflow-chip',
        });
        if (active) btn.classList.add('is-active');
        btn.textContent = '+' + formatCount(hidden.length);
        const knockingIds = hidden.filter((t) => t.blocked && t.id !== activeId).map((t) => t.id);
        if (knockingIds.length) {
          slot.classList.add('is-knocking');
          btn.setAttribute('aria-label', `${btn.getAttribute('aria-label')} · ${KNOCK_LABEL}`);
        }
        if (hidden.some((t) => t.awaitsUser)) {
          btn.appendChild(this._buildWaitingDot(
            'sticky-thread-waiting', knockingIds.length > 0, this._getEntry(el).threads, knockingIds));
        }
        btn.addEventListener('click', (ev) => { ev.stopPropagation(); this._toggleThreadMenu(el); });
        slot.appendChild(btn);
        slot.appendChild(createEl('span', 'sticky-thread-stick', { 'aria-hidden': 'true' }));
        slot.appendChild(createEl('span', 'sticky-thread-anchor', { 'aria-hidden': 'true' }));
        return slot;
      }

      /** פותח או סוגר את רשימת "+N". */
      _toggleThreadMenu(el){
        const st = this._getEntry(el).threads;
        if (st.menuOpen) { this._closeThreadMenu(el, { returnFocus: true }); return; }
        st.menuOpen = true;
        this._raiseToFront(el);
        this._renderThreadRow(el);
        const first = st.menu ? st.menu.querySelector('button') : null;
        if (first) first.focus({ preventScroll: true });
      }

      /** רשימת "+N": שורה לכל שרשור מוסתר — גוון, שם, ומספר תגובות או "✓ נפתר". */
      _renderThreadMenu(el){
        const st = this._getEntry(el).threads;
        if (!st.menu) {
          st.menu = createEl('div', 'sticky-thread-menu sticky-note-outside', { role: 'menu', 'aria-label': 'שרשורים נוספים' });
          st.menu.addEventListener('keydown', (ev) => {
            ev.stopPropagation();
            if (ev.key === 'Escape') { ev.preventDefault(); this._closeThreadMenu(el, { returnFocus: true }); }
          });
          st.menu.addEventListener('keyup', (ev) => ev.stopPropagation());
          el.appendChild(st.menu);
        }
        st.menu.textContent = '';
        st.menu.appendChild(createEl('span', 'sticky-thread-arrow', { 'aria-hidden': 'true' }));
        // **הגלילה ברשימה הפנימית, ולא ברשימה עצמה:** ``overflow`` על הרשימה היה חותך את
        // החץ, שיושב מחוץ לה (נמדד: החץ לא צויר).
        const items = createEl('div', 'sticky-thread-menu-list');
        st.menu.appendChild(items);
        for (const t of st.hidden) {
          const item = createEl('button', 'sticky-thread-menu-item', {
            type: 'button', role: 'menuitem', 'aria-label': this._threadBubbleLabel(t), 'data-thread-id': t.id,
          });
          item.dataset.tone = String((t.number - 1) % THREAD_TONE_COUNT);
          if (t.resolved) item.classList.add('is-resolved');
          item.appendChild(createEl('span', 'sticky-thread-dot', { 'aria-hidden': 'true' }));
          const name = createEl('span', 'sticky-thread-menu-name');
          name.textContent = `שרשור ${t.number}`;
          item.appendChild(name);
          const meta = createEl('span', 'sticky-thread-menu-meta');
          meta.textContent = t.resolved ? '✓ נפתר' : commentCountLabel(t.count);
          item.appendChild(meta);
          // ברשימה הפתוחה של "+N" דופקת הנקודה שבשורה של השרשור שעצר ומחכה — כשהחלונית שלו סגורה.
          const openId = st.open && !st.open.isNew ? st.open.id : null;
          if (t.awaitsUser) {
            item.appendChild(this._buildWaitingDot('sticky-thread-menu-waiting', t.blocked && t.id !== openId, st, [t.id]));
          }
          item.addEventListener('click', (ev) => {
            ev.stopPropagation();
            this._closeThreadMenu(el);
            this._openThread(el, t.id);
          });
          items.appendChild(item);
        }
        this._layoutThreadUi(el);
        this._syncNoteClipping(el);
      }

      /** מסיר את רשימת "+N" בלי לגעת בשורה — למי שבונה את השורה בעצמו. */
      _dropThreadMenu(st){
        st.menuOpen = false;
        if (st.menu) { st.menu.remove(); st.menu = null; }
      }

      /** סוגר את רשימת "+N". ``returnFocus`` מחזיר את הפוקוס ל-"+N" (מקלדת). */
      _closeThreadMenu(el, opts){
        const entry = this._getEntry(el);
        const st = entry && entry.threads;
        if (!st || !st.menuOpen) return;
        this._dropThreadMenu(st);
        this._renderThreadRow(el);
        if (opts && opts.returnFocus && st.row) {
          const chip = st.row.row.querySelector('[data-thread-id="more"]');
          if (chip) chip.focus({ preventScroll: true });
        }
      }

      /** לחיצה מחוץ לרשימת "+N" סוגרת אותה — רשימה צפה, כמו כל תפריט. */
      _onDocumentPointerDownForThreads(ev){
        const target = ev.target;
        for (const entry of this.notes.values()) {
          const st = entry && entry.threads;
          if (!st || !st.menuOpen) continue;
          if (target && target.closest && (target.closest('.sticky-thread-menu') || target.closest('.sticky-thread-more'))
              && entry.el.contains(target)) continue;
          this._closeThreadMenu(entry.el);
        }
      }

      /** לחיצה על בועה: פותחת את השרשור, או סוגרת אותו כשהוא כבר פתוח. */
      _toggleThread(el, threadId){
        const st = this._getEntry(el).threads;
        if (st.open && !st.open.isNew && st.open.id === threadId) this._closeThreadPanel(el, { returnFocus: true });
        else this._openThread(el, threadId);
      }

      /** סוגר חלונית ורשימה פתוחות בכל פתק אחר של המנהל — חלונית אחת בכל פעם. */
      _closeThreadUiElsewhere(el){
        for (const entry of this.notes.values()) {
          if (!entry || entry.el === el || !entry.threads) continue;
          if (entry.threads.menuOpen) this._closeThreadMenu(entry.el);
          if (entry.threads.open) this._closeThreadPanel(entry.el);
        }
      }

      /**
       * פותח שרשור קיים: החלונית נפתחת מיד במצב טעינה, והתגובות נשלפות — שרשור אחד
       * בכל פעם, כי שרשור יכול להגיע ל-``MAX_THREAD_BODY_BYTES`` של השרת.
       *
       * **הפתק עולה לקדמת הערימה** (``_raiseToFront``): החלונית רחבה מהפתק ויוצאת ממנו,
       * ופתק שכן שמצויר אחריו היה מכסה אותה — ה-``z-index`` שלה כלוא בתוך הפתק.
       */
      _openThread(el, threadId){
        const entry = this._getEntry(el);
        const st = entry && entry.threads;
        if (!st || el.classList.contains('is-minimized')) return;
        this._closeThreadUiElsewhere(el);
        if (this._isNoteSearching(el)) this._closeNoteSearch(el);
        if (st.menuOpen) this._closeThreadMenu(el);
        this._abortThreadRequest(st);
        st.open = {
          id: String(threadId), isNew: false, phase: 'loading', thread: null,
          error: '', busy: false, request: null, expanded: new Set(), resolvedOpen: false,
          // עריכה ומחיקה של תגובה — **המצב כאן ולא ב-DOM**, כמו ``expanded``: רשימת התגובות נבנית מאפס
          // בכל רינדור. ``editing`` — ``{commentId}`` של התגובה שבעריכה; ``confirmDelete`` — ``{commentId,
          // morphFrom, morphRadius}`` כששאלת "למחוק?" פתוחה; ``commentBusy`` — מזהה התגובה שבקשה עליה באוויר.
          editing: null, confirmDelete: null, commentBusy: null,
          // ``popLabel`` — התווית "עצר ומחכה לך" קופצת ברינדור הבא (``_applyThreadSummaries``, תגובה שהגיעה בעמוד פתוח).
          // ``reloadWanted`` — השרשור השתנה מבחוץ, והחלונית חייבת טעינה שקטה (``_drainThreadReload``).
          popLabel: false, reloadWanted: false,
        };
        this._raiseToFront(el);
        this._renderThreadRow(el);
        this._ensureThreadPanel(el);
        // הטיוטה של **השרשור הזה** — גם כשהחלונית כבר הייתה פתוחה על שרשור אחר.
        st.panel.input.value = st.drafts.get(st.open.id) || '';
        this._renderThreadPanel(el);
        // ``preventScroll``: מיקוד רגיל גולל כל אב כדי לחשוף את החלונית (MDN,
        // ``HTMLElement.focus()``), כלומר מזיז את הלוח או את המסמך שמתחת לפתק.
        st.panel.panel.focus({ preventScroll: true });
        this._syncThreadsButton(el);
        this._loadThread(el, st.open.id);
      }

      /** פותח את החלונית לשרשור חדש: שום דבר לא נשמר עד התגובה הראשונה (העיצוב, מצב 8). */
      _openNewThread(el){
        const entry = this._getEntry(el);
        const st = entry && entry.threads;
        if (!st || el.classList.contains('is-minimized')) return;
        this._closeThreadUiElsewhere(el);
        if (this._isNoteSearching(el)) this._closeNoteSearch(el);
        if (st.menuOpen) this._closeThreadMenu(el);
        this._abortThreadRequest(st);
        st.open = {
          id: null, isNew: true, phase: 'ready', thread: null,
          error: '', busy: false, request: null, expanded: new Set(), resolvedOpen: false,
          editing: null, confirmDelete: null, commentBusy: null, popLabel: false, reloadWanted: false,
        };
        this._raiseToFront(el);
        this._renderThreadRow(el);
        this._ensureThreadPanel(el);
        st.panel.input.value = st.drafts.get('new') || '';
        this._renderThreadPanel(el);
        st.panel.input.focus({ preventScroll: true });
        this._syncThreadsButton(el);
      }

      /**
       * סוגר את החלונית. **הטיוטה נשארת** (``drafts``) ותחזור בפתיחה הבאה; טעינה שבאוויר
       * מבוטלת, אבל כתיבה שבאוויר **לא** — היא כבר נשלחה, ותשובתה עדיין תעדכן את הבועות.
       * ``returnFocus`` מחזיר את הפוקוס לבועה (או ל-💬, לשרשור חדש) — למקלדת.
       */
      _closeThreadPanel(el, opts){
        const entry = this._getEntry(el);
        const st = entry && entry.threads;
        if (!st || !st.open) return;
        const wasNew = st.open.isNew;
        const wasId = st.open.id;
        this._abortThreadRequest(st);
        st.open = null;
        if (st.panel) {
          if (this._threadPanelSizeObserver) this._threadPanelSizeObserver.unobserve(st.panel.panel);
          st.panel.panel.remove();
          st.panel = null;
        }
        this._renderThreadRow(el);
        this._unobserveThreadNoteIfIdle(el, st);
        this._syncThreadsButton(el);
        this._syncNoteClipping(el);
        if (opts && opts.returnFocus) {
          const target = wasNew
            ? el.querySelector('.sticky-note-threads-btn')
            : (st.row ? st.row.row.querySelector(`[data-thread-id="${CSS.escape(wasId)}"]`) : null);
          if (target) target.focus({ preventScroll: true });
        }
      }

      /** סוגר את כל מה שפתוח מעל הפתק — רשימה וחלונית. למזעור, לחיפוש ולמחיקה. */
      _closeThreadUi(el){
        this._closeThreadMenu(el);
        this._closeThreadPanel(el);
      }

      /** מבטל טעינה שבאוויר. כתיבות אינן נרשמות כאן — ראו ``_closeThreadPanel``. */
      _abortThreadRequest(st){
        const open = st && st.open;
        if (!open || !open.request) return;
        open.request.abort();
        open.request = null;
      }

      /**
       * בקשה לראוטי הפתקים — **עם תקרת זמן משלה, ובלי לזרוק לעולם.** השרשורים, ההעברה לארכיון
       * והנעיצה לעמוד הקבצים עוברים כאן (האחרונים דרך ``_noteActionRequest``).
       *
       * מחזיר ``{ result, abort }``: ``result`` נפתר תמיד ל-``{ ok, status, data, headers }``
       * (‏``status: 0`` בכשל רשת, בביטול ובחריגת זמן), ו-``abort`` מבטל — לסגירת חלונית.
       * ``ok`` הוא ``true`` רק כשהתשובה היא 2xx **וגם** ``{ok: true}``: ``fetch`` אינו
       * נכשל על 4xx/5xx, ותשובה שאינה JSON (דף שגיאה של שרת ביניים) אינה הצלחה (K11).
       *
       * התקרה היא ``AbortController`` עם טיימר, ולא ``AbortSignal.timeout``, כי אותו
       * בקר משמש גם לביטול. ובדפדפן שאין בו ``AbortController`` — מרוץ מול הטיימר:
       * הבקשה עצמה ממשיכה ברקע, אבל הממשק משתחרר בזמן (היעדר יכולת, ולא כשל).
       */
      _apiFetch(url, init){
        const ctrl = (typeof AbortController === 'function') ? new AbortController() : null;
        const opts = Object.assign({ cache: 'no-store', credentials: 'same-origin' }, init || {});
        if (ctrl) opts.signal = ctrl.signal;
        let timer = null;
        const deadline = new Promise((resolve) => {
          timer = setTimeout(() => {
            if (ctrl) ctrl.abort();
            resolve({ ok: false, status: 0, data: null, headers: null });
          }, API_FETCH_TIMEOUT_MS);
        });
        const request = (async () => {
          const resp = await fetch(url, opts);
          let data = null;
          try {
            data = await resp.json();
          } catch (_) {
            // גוף שאינו JSON — דף שגיאה של שרת ביניים, או חיבור שנחתך. ``data`` נשאר
            // ``null``, והקורא רואה כשל עם ה-``status`` האמיתי.
          }
          const obj = (data && typeof data === 'object' && !Array.isArray(data)) ? data : null;
          // ``headers`` — למי שצריך כותרת מהתשובה, כמו ``Retry-After`` של 429 בדגימה (``_livePollOverlay``).
          return { ok: resp.ok && !!obj && obj.ok === true, status: resp.status, data: obj, headers: resp.headers };
        })().catch(() => ({ ok: false, status: 0, data: null, headers: null }));
        const result = Promise.race([request, deadline]).then((res) => { clearTimeout(timer); return res; });
        return { result, abort: () => { if (ctrl) ctrl.abort(); } };
      }

      /**
       * הודעה למשתמש על בקשה שנכשלה — בעברית, בלי פרטים טכניים (H5). קודי השרת הם
       * של ``note_threads.py`` (דרך ``_THREAD_ERROR_STATUS``), ו-``max`` מגיע מהתשובה.
       * ``action`` — ``'edit'`` או ``'delete'`` כשהבקשה היא עריכה או מחיקה של תגובה: שם ההודעה
       * הכללית מדברת על הפעולה הזו, ולא על שליחה או טעינה. **גם מחיקה של פתק שלם** (``_sendNoteDelete``) עוברת
       * כאן עם ``'delete'``: הראוט שלה אינו עונה בקודים של השרשורים, ולכן היא מקבלת את ההודעות של 401, 429,
       * חוסר רשת וכשל כללי — אותן הודעות, ולא עותק שני שלהן.
       */
      _threadErrorMessage(res, sending, action){
        const data = (res && res.data) || {};
        const code = typeof data.error === 'string' ? data.error : '';
        const max = Number.isInteger(data.max) ? formatCount(data.max) : '';
        switch (code) {
          case 'empty_body': return action === 'edit' ? 'אי אפשר לשמור תגובה ריקה.' : 'אי אפשר לשלוח תגובה ריקה.';
          case 'body_too_long': return max ? `התגובה ארוכה מ-${max} תווים.` : 'התגובה ארוכה מהמותר.';
          case 'thread_full': return 'השרשור הגיע למספר התגובות המרבי — אפשר לפתוח שרשור חדש.';
          case 'thread_too_long':
            return action === 'edit' ? 'השרשור הגיע לגודל המרבי — אפשר לקצר את העריכה.'
              : 'השרשור ארוך מדי — אפשר לפתוח שרשור חדש.';
          case 'already_resolved': return 'השרשור כבר נסגר בינתיים.';
          case 'not_resolved': return 'השרשור כבר פתוח.';
          case 'conflict': return 'השרשור השתנה בזמן השליחה — נסו שוב.';
          case 'thread_not_found': case 'invalid_thread_id': return 'השרשור הזה כבר לא קיים.';
          case 'comment_not_found': case 'invalid_comment_id': return 'התגובה הזו כבר לא קיימת.';
          case 'comment_not_editable': return 'אפשר לערוך רק תגובות שכתבת.';
          case 'note_not_found': case 'invalid_note_id': return 'הפתק כבר לא קיים.';
          default: break;
        }
        if (res && res.status === 401) return SESSION_ENDED_MESSAGE;
        if (res && res.status === 429) return 'יותר מדי פעולות ברצף — נסו שוב בעוד רגע.';
        if (action === 'delete') {
          // ``status: 0`` — לא הגיעה תשובה: רשת שנפלה, או תקרת הזמן של ``_apiFetch``. הבקשה אולי כבר הגיעה לשרת והמחיקה
          // קרתה, ולכן ההודעה אומרת מה ידוע — שלא התקבל אישור — ולא שהיא לא הגיעה. "נסו שוב" בטוח: מה שכבר נמחק עונה 404.
          return (res && res.status === 0) ? 'לא התקבל אישור על המחיקה — נסו שוב.' : 'המחיקה נכשלה — נסו שוב.';
        }
        if (res && res.status === 0) {
          return sending ? 'השליחה לא הגיעה לשרת — הטקסט נשאר בתיבה, נסו שוב.' : 'לא הצלחנו להגיע לשרת.';
        }
        return sending ? 'השליחה נכשלה — הטקסט נשאר בתיבה, נסו שוב.' : 'משהו השתבש בטעינה.';
      }

      /** הכתובת של שרשורי הפתק, או של שרשור אחד בו. */
      _threadUrl(el, threadId, action){
        let url = `/api/sticky-notes/note/${encodeURIComponent(el.dataset.noteId)}/threads`;
        if (threadId) url += `/${encodeURIComponent(threadId)}`;
        if (action) url += `/${action}`;
        return url;
      }

      /**
       * טוען שרשור אחד עם התגובות שלו, ומציג אותו בחלונית — אם היא עדיין שלו.
       *
       * ``opts.quiet`` — **טעינה ברקע של חלונית שכבר מציגה את השרשור**, כשהוא השתנה מבחוץ (``_drainThreadReload``):
       * בלי מצב "טוען", כדי שמה שמוצג — וטקסט שהוקלד בתיבה, עריכה של תגובה, שאלת "למחוק?" — יישארו במקומם עד שהשרשור
       * החדש מגיע. היא אינה יוצאת כשכתיבה של החלונית באוויר, ואינה מחליפה טעינה שכבר באוויר — **והחוב נשאר רשום**
       * (``open.reloadWanted``), ונפרע כשהן נגמרות. ותשובה שלה מוחלת רק כשהגרסה בה גדולה מזו שמוצגת — הגרסה של שרשור רק
       * עולה, ולכן גרסה קטנה או שווה היא קריאה שיצאה לפני מה שכבר מוצג (למשל לפני כתיבה של החלונית עצמה).
       *
       * **כל טעינה פורעת את החוב שנרשם לפני שיצאה** — גם טעינה רגילה, שקוראת את המצב העדכני ממילא — ולכן הוא נמחק כשהבקשה
       * יוצאת. עדכון שמגיע בזמן ההמתנה רושם אותו שוב, ובסוף הטעינה נפרע (``_drainThreadReload``): התשובה שבאוויר יכולה
       * להיות מלפניו. **כשל של טעינה שקטה** — נשאר מה שמוצג, ונרשם; החוב חוזר, ונפרע בסבב הדגימה הבא, ולא מיד — כשל
       * מתמשך אינו הופך ללולאה. גם תשובה שהגיעה בזמן שכתיבה של החלונית באוויר נזרקת, והחוב חוזר: הכתיבה תפרע אותו כשתיגמר.
       * בשני המקרים ``open.popLabel`` נשאר — הקפיצה שייכת לרינדור שיציג את התווית בפעם הראשונה.
       */
      async _loadThread(el, threadId, opts){
        const st = this._getEntry(el).threads;
        const open = st.open;
        const quiet = !!(opts && opts.quiet);
        if (quiet && (open.busy || open.commentBusy || open.request || open.phase !== 'ready')) return;
        if (!quiet) {
          open.phase = 'loading';
          open.error = '';
          this._renderThreadPanel(el);
        }
        open.reloadWanted = false;
        const req = this._apiFetch(this._threadUrl(el, threadId));
        open.request = req;
        const res = await req.result;
        // נסגרה, הוחלפה, או שהמנהל פורק בזמן ההמתנה — התשובה כבר אינה של אף אחד.
        if (this._destroyed || st.open !== open || open.request !== req) return;
        open.request = null;
        const thread = res.ok ? this._threadStateFromServer(res.data.thread) : null;
        if (quiet) {
          const shown = open.thread && Number.isInteger(open.thread.revision) ? open.thread.revision : null;
          if (!thread || !thread.comments) {
            console.warn('sticky notes: reloading an open thread that changed elsewhere failed', res.status);
            open.reloadWanted = true;
            return;
          }
          if (open.busy || open.commentBusy) {
            open.reloadWanted = true;
            return;
          }
          if (shown !== null && thread.revision !== null && thread.revision <= shown) {
            open.popLabel = false;
            this._drainThreadReload(el);
            return;
          }
        }
        if (thread && thread.comments) {
          open.thread = thread;
          open.phase = 'ready';
          this._applyThreadSummaries(el, res.data.threads, res.data.threads_revision);
          this._resumeCommentUi(el);
        } else {
          open.phase = 'error';
          open.error = res.ok ? 'משהו השתבש בטעינה.' : this._threadErrorMessage(res, false);
          if (res.status === 404) this._refreshThreadSummaries(el);
        }
        this._renderThreadRow(el);
        this._renderThreadPanel(el);
        // עדכון מבחוץ שהגיע בזמן ההמתנה — התשובה הזו יכולה להיות מלפניו.
        this._drainThreadReload(el);
      }

      /**
       * שולח פעולה: ``create`` (שרשור חדש עם התגובה הראשונה), ``reply`` (עם ``reopen``),
       * ``resolve`` (עם הטקסט שבתיבה כמשפט סיכום, אם יש — באותה כתיבה, כמו ב-MCP) או
       * ``reopen``.
       *
       * **מה שמוצג אחרי ההצלחה הוא מה שהשרת החזיר** — מצב השרשור אחרי הכתיבה, התגובה כפי
       * שנשמרה, והתקצירים שנקראו אחריה — ולא מה ששלחנו (K11: קרא את המצב, אל תהדהד את
       * הבקשה). כשהגרסה בתשובה אינה הגרסה שנטענה ועוד אחת (``_nextRevision``) — מישהו נוסף
       * כתב בינתיים — השרשור נטען מחדש. ובכשל: הטקסט נשאר בתיבה, וההודעה מוצגת בחלונית.
       *
       * **``busy`` נכבה ב-``finally``** — בקשה שנכשלה או נתקעה אינה משאירה את הכפתורים
       * נעולים (``wait-without-own-deadline``), והתקרה שלה ב-``_apiFetch``.
       */
      async _sendThreadAction(el, kind, opts){
        const entry = this._getEntry(el);
        const st = entry && entry.threads;
        const open = st && st.open;
        const ui = st && st.panel;
        if (!open || !ui || open.busy) return;
        const text = kind === 'reopen' ? '' : ui.input.value;
        const draftKey = open.isNew ? 'new' : open.id;
        let url;
        let body;
        if (kind === 'create') { url = this._threadUrl(el); body = { body: text }; }
        else if (kind === 'reply') { url = this._threadUrl(el, open.id, 'comments'); body = { body: text, reopen: !!(opts && opts.reopen) }; }
        else if (kind === 'resolve') { url = this._threadUrl(el, open.id, 'resolve'); body = text.trim() ? { body: text } : {}; }
        else { url = this._threadUrl(el, open.id, 'reopen'); body = {}; }
        const sentBody = kind !== 'reopen' && !!body.body;
        open.busy = true;
        open.error = '';
        this._renderThreadPanel(el);
        let res;
        try {
          res = await this._apiFetch(url, {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
          }).result;
        } finally {
          open.busy = false;
          // טעינה שקטה שנדחתה בגלל הכתיבה (``open.reloadWanted``) יוצאת עכשיו. היא יוצאת לפני שהתשובה מוחלת, אבל
          // התשובה שלה אינה יכולה להגיע לפני שהקוד שאחרי ה-``await`` הזה ירוץ עד סופו — והיא מוחלת רק כשהגרסה
          // בה גדולה ממה שמוצג אז, כלומר ממה שהכתיבה הציגה.
          this._drainThreadReload(el);
        }
        if (this._destroyed || !this._getEntry(el)) return;
        if (!res.ok) {
          // ממשיכים להציג את מה שידוע; הודעה בחלונית, אם היא עדיין שלנו.
          if (st.open === open) {
            open.error = this._threadErrorMessage(res, sentBody);
            this._renderThreadPanel(el);
          }
          const code = res.data && typeof res.data.error === 'string' ? res.data.error : '';
          if (['already_resolved', 'not_resolved', 'conflict', 'thread_full', 'thread_too_long'].includes(code)
              && st.open === open && !open.isNew) {
            this._reloadThreadKeepingError(el, open);
          }
          if (code === 'thread_not_found' || res.status === 404) this._refreshThreadSummaries(el);
          return;
        }
        // **הצלחה.** מה שנשלח כבר בשרת, ויורד מהטיוטה ומהתיבה — **רק הוא** (``_unsentRemainder``): מה
        // שנכנס אליהן בזמן ההמתנה נשאר. בשרשור חדש שנוצר, והחלונית עדיין שלו, התיבה היא מעכשיו תיבת
        // התשובה שלו, ולכן היתרה עוברת לטיוטה שלו.
        if (sentBody) {
          const created = kind === 'create' && st.open === open && typeof res.data.thread_id === 'string';
          const rest = this._unsentRemainder(st.drafts.get(draftKey), text);
          st.drafts.delete(draftKey);
          if (rest) st.drafts.set(created ? res.data.thread_id : draftKey, rest);
        }
        // התקצירים שנקראו אחרי הכתיבה — דרך המקום היחיד שמחיל תקצירים, ולא כעדכון מבחוץ: כתיבה שלנו אינה "תגובה
        // שהגיעה". ``threads: null`` — הקריאה החוזרת בשרת נכשלה, וזה "לא ידוע, קרא שוב".
        if (!this._threadsFromServer(res.data.threads)) this._refreshThreadSummaries(el);
        else this._applyThreadSummaries(el, res.data.threads, res.data.threads_revision);
        if (st.open === open) {
          if (sentBody) ui.input.value = this._unsentRemainder(ui.input.value, text);
          const state = this._threadStateFromServer(res.data.thread);
          const comment = this._commentFromServer(res.data.comment);
          const threadId = typeof res.data.thread_id === 'string' ? res.data.thread_id : open.id;
          if (open.isNew) { open.isNew = false; open.id = threadId; }
          const creating = kind === 'create';
          const before = (open.thread && open.thread.comments) || (creating ? [] : null);
          const after = before ? (comment ? before.concat([comment]) : before) : null;
          const expected = this._nextRevision(open.thread, creating);
          if (state && after && expected !== null && state.revision === expected) {
            state.comments = after;
            open.thread = state;
            open.phase = 'ready';
            this._renderThreadRow(el);
            this._renderThreadPanel(el);
          } else {
            // מישהו נוסף כתב בינתיים (הגרסה אינה הצפויה), או שהקריאה החוזרת בשרת נכשלה
            // (``thread: null``) — הכתיבה הצליחה, ומה שמוצג נטען מהמסד.
            this._renderThreadRow(el);
            this._loadThread(el, open.id);
          }
        } else {
          this._renderThreadRow(el);
        }
        this._syncThreadsButton(el);
      }

      /**
       * מה שנשאר בתיבה (או בטיוטה) אחרי שהטקסט שנשלח יצא ממנה — **רק מה שנשלח יורד**.
       *
       * תיבת הכתיבה נעולה למשתמש בזמן שליחה (``readOnly`` ב-``_renderThreadPanel``), אבל לא לקוד: עריכה
       * שנשמרת בזמן שתשובה באוויר, ומתגלה שהתגובה שלה נמחקה ממקום אחר, מעבירה את מה שהוקלד בה לתיבה
       * ולטיוטה (``_resumeCommentUi``) — לפני שהתשובה חוזרת. ריקון מלא של התיבה בהצלחה היה מוחק אותו.
       * כשהתיבה עדיין מתחילה במה שנשלח, נשאר מה שאחריו, מהתו הראשון שאינו רווח — בלי השורות הריקות
       * שהפרידו ביניהם (וגם הזחה של שורה ראשונה, שהיא כאן רק המפריד). כשהיא אינה מתחילה בו, אין דרך לדעת
       * מה מתוכו כבר בשרת, והתיבה נשארת כמו שהיא: טקסט כפול עדיף על טקסט שנמחק.
       */
      _unsentRemainder(current, sent){
        const value = typeof current === 'string' ? current : '';
        if (!sent || !value.startsWith(sent)) return value;
        return value.slice(sent.length).replace(/^\s+/, '');
      }

      /** טוען מחדש אחרי סירוב (השרשור השתנה), ומשאיר את הודעת הסירוב גלויה. */
      async _reloadThreadKeepingError(el, open){
        const message = open.error;
        await this._loadThread(el, open.id);
        const st = this._getEntry(el) && this._getEntry(el).threads;
        if (st && st.open === open && open.phase === 'ready') {
          open.error = message;
          this._renderThreadPanel(el);
        }
      }

      /**
       * מרענן את תקצירי השרשורים של הפתק (הבועות). רץ כשהתקצירים לא נטענו, אחרי כתיבה
       * שבה הקריאה החוזרת בשרת נכשלה (``threads: null`` — "לא ידוע, קרא שוב"), **וכשהדגימה מראה שהשרשורים של הפתק
       * השתנו** (``opts.live`` — ``_applyThreadsFromPoll``): אז התקצירים מוחלים כעדכון מבחוץ (``_applyThreadSummaries``),
       * וכשל אינו משנה כלום — "לא ידוע" אינו "אין", ודפיקה שכבר מוצגת אינה נעלמת בגללו. הסימן שבבועות לא זז, ולכן
       * הדגימה הבאה מנסה שוב.
       */
      async _refreshThreadSummaries(el, opts){
        const entry = this._getEntry(el);
        const st = entry && entry.threads;
        if (!st || st.refreshing) return;
        const live = !!(opts && opts.live);
        st.refreshing = true;
        let res;
        try {
          res = await this._apiFetch(this._threadUrl(el)).result;
        } finally {
          st.refreshing = false;
        }
        if (this._destroyed || this._getEntry(el) !== entry) return;
        const list = res.ok ? this._threadsFromServer(res.data.threads) : null;
        if (list) {
          if (!this._applyThreadSummaries(el, res.data.threads, res.data.threads_revision, { live })) {
            // לא חדש ממה שמוצג — אבל "לא נטענו" שהיה על 💬 כבר אינו נכון.
            st.unavailable = false;
            this._syncThreadsButton(el);
          }
          return;
        }
        if (live) {
          console.warn('sticky notes: refreshing the threads of a note that changed failed', res.status);
          return;
        }
        st.unavailable = true;
        this._renderThreadRow(el);
        this._syncThreadsButton(el);
      }

      /**
       * שלד החלונית — נבנה פעם אחת לכל פתיחה, ו-``_renderThreadPanel`` ממלא אותו.
       *
       * **תיבת הכתיבה נבנית פעם אחת ונשארת** בין רינדורים: בנייה מחדש הייתה מאבדת את
       * הפוקוס, את מיקום הסמן ואת מצב ההרכבה של מקלדת IME באמצע הקלדה.
       *
       * **מקשים בחלונית אינם מבעבעים** — יש מאזינים ברמת העמוד (בדפדפן הריפו Escape סוגר
       * חלוניות), בדיוק כמו בתיבת החיפוש. ובזמן הרכבה ב-IME ה-Enter שייך להרכבה
       * (``isComposing``/229, MDN ``Element: keydown event``).
       */
      _ensureThreadPanel(el){
        const st = this._getEntry(el).threads;
        if (st.panel) return st.panel;
        const panel = createEl('div', 'sticky-thread-panel sticky-note-outside', {
          role: 'dialog', tabindex: '-1', 'data-testid': 'thread-panel',
        });
        const arrow = createEl('span', 'sticky-thread-arrow', { 'aria-hidden': 'true' });
        const head = createEl('div', 'sticky-thread-head');
        const dot = createEl('span', 'sticky-thread-dot', { 'aria-hidden': 'true' });
        const titleId = `sticky-thread-title-${el.dataset.noteId}`;
        const title = createEl('span', 'sticky-thread-title', { id: titleId });
        const meta = createEl('span', 'sticky-thread-meta');
        const close = createEl('button', 'sticky-thread-close', { type: 'button', 'aria-label': 'סגירת השרשור' });
        close.textContent = '✕';
        head.appendChild(dot); head.appendChild(title); head.appendChild(meta); head.appendChild(close);
        const body = createEl('div', 'sticky-thread-body');
        const error = createEl('div', 'sticky-thread-error', { role: 'alert', 'data-testid': 'thread-error' });
        const composer = createEl('div', 'sticky-thread-composer');
        // ``name`` לפי מזהה הפתק: תיבת התגובה היא תיבת טקסט נוספת בעמוד, והקוד מציב בה ערך (ריק) בכל פתיחה — ולכן
        // הדפדפן שמר אותה, וכשלא היה לה שם היא הזיזה באחד את הערכים שהוא החזיר לתיבות שאחריה (``trackFieldValue``).
        const input = createEl('textarea', 'sticky-thread-input', {
          rows: '2', 'aria-label': 'תגובה בשרשור', name: `sticky-thread-input-${el.dataset.noteId}`
        });
        const actions = createEl('div', 'sticky-thread-actions');
        const counter = createEl('span', 'sticky-thread-counter', { 'aria-live': 'polite' });
        composer.appendChild(input); composer.appendChild(actions);
        panel.appendChild(arrow); panel.appendChild(head); panel.appendChild(body);
        panel.appendChild(error); panel.appendChild(composer);
        panel.setAttribute('aria-labelledby', titleId);
        el.appendChild(panel);

        // **תיבת העריכה של תגובה — גם היא נבנית פעם אחת**, מאותה סיבה כמו תיבת הכתיבה. רשימת התגובות
        // נבנית מחדש בכל רינדור, ולכן התיבה **מועברת** לתגובה שבעריכה ואינה נבנית שוב: הטקסט שבה נשאר
        // עליה, והפוקוס ומיקום הסמן מוחזרים אחרי הבנייה (``_renderThreadPanel``). היא נושאת גם את
        // ``sticky-thread-input``, ולכן כל הכללים של תיבת הכתיבה מול כללי הערכה על ``textarea`` חלים עליה
        // מאותו מקום — כולל ההחרגה של Rose Pine Dawn ב-``base.html``. ``name`` מאותה סיבה כמו של תיבת הכתיבה.
        const editor = this._buildCommentEditor(el);

        close.addEventListener('click', (ev) => { ev.stopPropagation(); this._closeThreadPanel(el, { returnFocus: true }); });
        input.addEventListener('input', () => {
          const open = st.open;
          if (!open) return;
          st.drafts.set(open.isNew ? 'new' : open.id, input.value);
          this._syncThreadComposer(el);
        });
        panel.addEventListener('keydown', (ev) => {
          ev.stopPropagation();
          if (ev.isComposing || ev.keyCode === 229) return;
          if (ev.key === 'Escape') {
            ev.preventDefault();
            // שאלת "למחוק?" פתוחה — Escape מבטל אותה בלבד, כמו "ביטול". אחרת הוא סוגר את החלונית,
            // ועריכה שבאמצע נשארת בטיוטה (``editDrafts``) וחוזרת בפתיחה הבאה.
            if (st.open && st.open.confirmDelete) this._cancelDeleteComment(el, { returnFocus: true });
            else this._closeThreadPanel(el, { returnFocus: true });
          } else if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey) && ev.target === input) {
            ev.preventDefault();
            this._threadPrimaryAction(el);
          } else if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey) && ev.target === editor.input) {
            ev.preventDefault();
            this._saveCommentEdit(el);
          }
        });
        panel.addEventListener('keyup', (ev) => { ev.stopPropagation(); });
        panel.addEventListener('keypress', (ev) => { ev.stopPropagation(); });
        if (typeof ResizeObserver === 'function') {
          if (!this._threadPanelSizeObserver) {
            this._threadPanelSizeObserver = new ResizeObserver((records) => {
              for (const rec of records) {
                const note = rec.target.parentElement;
                if (note && note.isConnected) this._layoutThreadUi(note);
              }
            });
          }
          this._threadPanelSizeObserver.observe(panel);
        }
        st.panel = { panel, arrow, head, dot, title, meta, body, error, composer, input, actions, counter, editor };
        this._observeThreadNoteSize(el);
        this._syncNoteClipping(el);
        return st.panel;
      }

      /** מספר השרשור שהחלונית מציגה — מהשרשור שנטען, מהתקציר, או הבא בתור לחדש. */
      _openThreadNumber(st){
        const open = st.open;
        if (open.isNew) return st.list.length + 1;
        if (open.thread) return open.thread.number;
        const row = st.list.find((t) => t.id === open.id);
        return row ? row.number : 0;
      }

      /**
       * ממלא את החלונית לפי המצב: טעינה, שגיאת טעינה, שרשור פתוח, שרשור שנפתר, או חדש.
       * ``data-state`` על החלונית אומר איזה מהם — לבדיקות ול-CSS.
       */
      _renderThreadPanel(el){
        const st = this._getEntry(el).threads;
        const open = st.open;
        const ui = st.panel;
        if (!open || !ui) return;
        const thread = open.thread;
        const resolved = !open.isNew && !!thread && thread.resolved;
        const state = open.isNew ? 'new' : (open.phase !== 'ready' ? open.phase : (resolved ? 'resolved' : 'open'));
        ui.panel.dataset.state = state;
        ui.panel.classList.toggle('is-busy', open.busy || !!open.commentBusy);
        const number = this._openThreadNumber(st);
        ui.panel.dataset.tone = String(((number || 1) - 1) % THREAD_TONE_COUNT);

        // הכותרת: "שרשור N", ו"· K תגובות" או "· חדש". בשרשור שנפתר — בלי מספר.
        ui.title.textContent = number ? `שרשור ${number}` : 'שרשור';
        ui.meta.textContent = open.isNew ? '· חדש'
          : (state === 'open' ? `· ${commentCountLabel(thread.count)}` : '');

        // הגוף. **הוא נבנה מאפס, ולכן הפוקוס ומיקום הסמן של תיבת העריכה נשמרים לפני ומוחזרים אחרי:**
        // התיבה מועברת לכרטיס החדש, והסרה מהמסמך מעבירה את הפוקוס ל-``body``. מקלדת IME שבאמצע הרכבה בדיוק
        // ברגע של רינדור עדיין נקטעת: ההסרה מבטלת את ההרכבה. **מיקום הגלילה אינו צריך את זה:** הניקוי והבנייה
        // קורים באותה משימה, בלי מדידה ביניהם, ולכן הדפדפן אינו מאפס את ``scrollTop`` — נמדד בכרומיום ב-4.12.2026
        // (``test_asking_to_delete_keeps_a_long_thread_where_it_was`` עובר גם בלי לשחזר אותו). מדידה שתתווסף
        // בין הניקוי לבנייה תשבור את זה, והבדיקה תיפול.
        const ed = ui.editor;
        const editFocus = (ed && document.activeElement === ed.input)
          ? { start: ed.input.selectionStart, end: ed.input.selectionEnd } : null;
        ui.body.textContent = '';
        if (state === 'loading') {
          const status = createEl('div', 'sticky-thread-status');
          status.textContent = 'טוען את השרשור…';
          ui.body.appendChild(status);
        } else if (state === 'error') {
          const retry = createEl('button', 'sticky-thread-btn', { type: 'button' });
          retry.textContent = 'נסו שוב';
          retry.addEventListener('click', (ev) => { ev.stopPropagation(); this._loadThread(el, open.id); });
          ui.body.appendChild(retry);
        } else if (state === 'new') {
          const hint = createEl('div', 'sticky-thread-hint');
          hint.textContent = 'השרשור נשמר עם שליחת התגובה הראשונה. סגירה בלי שליחה מבטלת אותו.';
          ui.body.appendChild(hint);
        } else if (state === 'open') {
          ui.body.appendChild(this._buildThreadComments(el, thread.comments, { clampLines: 6 }));
        } else {
          ui.body.appendChild(this._buildResolvedSummary(el, thread));
        }

        // שגיאה של פעולה — מוצגת מעל תיבת הכתיבה, והטקסט נשאר בתיבה.
        ui.error.textContent = open.error || '';
        ui.error.hidden = !open.error || state === 'error';
        if (state === 'error') {
          const msg = createEl('div', 'sticky-thread-status is-error');
          msg.textContent = open.error;
          ui.body.insertBefore(msg, ui.body.firstChild);
        }

        // תיבת הכתיבה: בכל מצב חוץ מטעינה ושגיאת טעינה (אז לא ידוע אם השרשור פתוח).
        // הטקסט שבה אינו נכתב כאן — הוא של המשתמש, ונשמר ב-``drafts`` בכל הקלדה.
        ui.composer.hidden = (state === 'loading' || state === 'error');
        ui.input.placeholder = open.isNew ? 'על מה השרשור?' : 'כתיבת תשובה…';
        ui.input.readOnly = open.busy;
        this._syncThreadComposer(el);
        this._syncCommentEditor(el);
        this._layoutThreadUi(el);
        if (editFocus && ed.input.isConnected) {
          ed.input.focus({ preventScroll: true });
          ed.input.setSelectionRange(editFocus.start, editFocus.end);
        }
        this._morphDeleteConfirm(el);
        // השעון המשותף, והקפיצה של התווית "עצר ומחכה לך" כשהתגובה הגיעה בעמוד פתוח — אחרי שהיא בעמוד.
        alignKnocks(ui.body);
        this._flushKnockPops(ui.body);
      }

      /**
       * רשימת תגובות. תגובה ארוכה נחתכת ב-``clampLines`` שורות עם "הצגת הכול · N תווים"
       * (העיצוב: 6 שורות; 3 בשרשור שנפתר). **החיתוך נמדד ולא מונח**: אחרי שהתגובה
       * בעמוד, ``scrollHeight`` מול ``clientHeight`` אומר אם היא באמת ארוכה מהחלון —
       * מספר תווים לא היה אומר את זה, כי רוחב החלונית ושבירת השורות קובעים.
       *
       * **גוף התגובה עובר במנוע של הפתק, במצב קריאה בלבד** (``StickyMdRender.render``), ולא בפרסר
       * משלו: פרסר נפרד לתגובות היה ניב שלישי, לצד המסמך והפתק, ותגובה הייתה מציגה קלט אחר מהפתק
       * שהיא יושבת עליו. התוכן כתוב בידי סוכנים, ולכן הוא טקסט לא מהימן — והמנוע בונה צמתים בלי
       * ``innerHTML``. מה שמצב הקריאה בלבד נותן כאן, ולמה: :ref:`sticky-notes-md-engine-threads`; הצבעים
       * של מה שהוא בונה בתוך החלונית והחיתוך של תגובה ארוכה: :ref:`sticky-notes-threads-markdown`.
       */
      _buildThreadComments(el, comments, opts){
        const st = this._getEntry(el).threads;
        const open = st.open;
        const list = createEl('div', 'sticky-thread-comments');
        const narrow = !!(st.panel && st.panel.panel.classList.contains('is-narrow'));
        const pending = [];
        for (const c of comments) {
          // "התגובה נמחקה" — כרטיס בלי כותב, בלי זמן ובלי אייקונים (הכרעת המשתמש): אין בה מה להעתיק,
          // אין מה לערוך, ואי אפשר למחוק אותה שוב (``nt.delete_comment``).
          if (c.deleted) {
            const gone = createEl('div', 'sticky-thread-comment is-deleted', { 'data-comment-id': c.id });
            gone.textContent = 'התגובה נמחקה';
            list.appendChild(gone);
            continue;
          }
          const card = createEl('div', 'sticky-thread-comment', { 'data-comment-id': c.id });
          if (c.tone) card.dataset.authorTone = c.tone;
          const head = createEl('div', 'sticky-thread-comment-head');
          const avatar = createEl('span', 'sticky-thread-avatar', { 'aria-hidden': 'true' });
          avatar.textContent = c.initials;
          const name = createEl('span', 'sticky-thread-author');
          name.textContent = c.label;
          head.appendChild(avatar); head.appendChild(name);
          // **"עצר ומחכה לך" — ליד שם הכותב, על התגובה שהשרשור מחכה בגללה** (``_isWaitingComment``). הדפיקה עוברת לכאן
          // כשהחלונית פתוחה: רק הנקודה דופקת, והכרטיס עצמו אינו זז. הטקסט בדיו של החלונית — האדום של הנקודה על הנייר
          // של החלונית אינו עומד ב-4.5:1 (``test_text_in_the_panel_is_readable``). הקפיצה של הכניסה (``open.popLabel``)
          // רצה כשהתגובה הגיעה בעמוד פתוח, ורק ברינדור הראשון שמציג אותה.
          if (this._isWaitingComment(open.thread, c)) {
            const tag = createEl('span', 'sticky-thread-blocked', { 'data-testid': 'thread-blocked-label' });
            tag.appendChild(createEl('span', 'sticky-thread-blocked-dot is-knocking', { 'aria-hidden': 'true' }));
            const tagText = createEl('span', 'sticky-thread-blocked-text');
            tagText.textContent = KNOCK_LABEL;
            tag.appendChild(tagText);
            if (open.popLabel) {
              open.popLabel = false;
              tag.dataset.knockPop = '1';
            }
            head.appendChild(tag);
          }
          if (c.workingOn) {
            const work = createEl('span', 'sticky-thread-working-on');
            work.textContent = `· ${c.workingOn}`;
            work.title = c.workingOn;
            head.appendChild(work);
          }
          const when = createEl('span', 'sticky-thread-time');
          when.textContent = window.RelativeTime ? window.RelativeTime.format(c.createdAt, { compact: narrow }) : '';
          head.appendChild(when);
          // "· נערכה" אחרי הזמן (הכרעת המשתמש). הזמן עצמו נשאר זמן הכתיבה; מתי נערכה — בריחוף.
          if (c.editedAt) {
            const edited = createEl('span', 'sticky-thread-edited');
            edited.textContent = '· נערכה';
            const editedWhen = window.RelativeTime ? window.RelativeTime.format(c.editedAt) : '';
            edited.title = editedWhen ? `נערכה ${editedWhen}` : 'נערכה';
            head.appendChild(edited);
          }
          card.appendChild(head);
          // **בעריכה, התיבה הקבועה מחליפה את הגוף ואת שורת האייקונים** — מועברת לכאן, ולא נבנית
          // (``_buildCommentEditor``), ולכן מה שהוקלד נשאר בה בכל רינדור.
          if (open.editing && open.editing.commentId === c.id && st.panel && st.panel.editor) {
            card.classList.add('is-editing');
            card.appendChild(st.panel.editor.box);
            list.appendChild(card);
            continue;
          }
          const text = createEl('div', 'sticky-thread-comment-body');
          StickyMdRender.render(text, c.body);
          card.appendChild(text);
          // השורה שבתחתית: "הצגת הכול" בצד אחד (נוסף בפריים הבא, ``_syncThreadCommentMore``), והאייקונים
          // בצד השני — או שאלת "למחוק?" במקומם.
          const foot = createEl('div', 'sticky-thread-comment-foot');
          foot.appendChild(this._buildCommentActions(el, c));
          card.appendChild(foot);
          const key = c.id || '';
          if (opts && opts.clampLines && !(key && open.expanded.has(key))) {
            text.classList.add('is-clamped');
            text.style.setProperty('--thread-clamp', String(opts.clampLines));
            const p = { card, foot, text, key, open, length: codePointLength(c.body), more: null };
            pending.push(p);
            // **בלוק מתקפל שנפתח בתוך תגובה חתוכה משנה את השאלה "האם היא ארוכה".** תגובה שנכנסה
            // בגובה בזמן הבנייה גולשת אחרי שפותחים בה ``::: details``, והמכל החתוך (``overflow: hidden``)
            // היה מסתיר את ההמשך בלי כפתור ובלי שום דרך להגיע אליו. לכן ההכרעה רצה שוב בכל פתיחה
            // וסגירה. ``toggle`` נורה על ה-``details`` בלי ``bubbles`` (HTML Standard, "queue a details
            // toggle event task"), ולכן המאזין יושב על הגוף של התגובה בשלב הלכידה.
            text.addEventListener('toggle', () => this._syncThreadCommentMore(el, p), true);
          } else if (key && open.expanded.has(key)) {
            pending.push({ card, foot, text, key, open, length: codePointLength(c.body), expanded: true, more: null });
          }
          list.appendChild(card);
        }
        // המדידה דורשת פריסה, ולכן היא רצה אחרי שהרשימה נכנסה לחלונית — בפריים הבא.
        // (בלי ``requestAnimationFrame`` — בדיקות ב-node — אין פריסה למדוד, ושום תגובה
        // אינה נחשבת ארוכה.)
        const measure = typeof requestAnimationFrame === 'function' ? requestAnimationFrame : (fn) => fn();
        measure(() => {
          for (const p of pending) this._syncThreadCommentMore(el, p);
        });
        return list;
      }

      /**
       * הכפתור "הצגת הכול" של תגובה אחת — קיים בדיוק כשיש מה להציג: התגובה פתוחה (ואז הוא "הצגת פחות"),
       * או שהתוכן שלה גבוה מהמכל החתוך. נקרא אחרי הבנייה, וגם כשבלוק מתקפל בתוכה נפתח או נסגר.
       * ``p.open`` הוא מצב החלונית מרגע הבנייה, ולא מה שיש בה עכשיו: הכפתור שייך לרינדור שבנה אותו.
       */
      _syncThreadCommentMore(el, p){
        if (!p.card.isConnected) return;
        const open = p.open;
        const wanted = p.expanded || p.text.scrollHeight > p.text.clientHeight + 1;
        if (!wanted) {
          if (p.more) { p.more.remove(); p.more = null; }
          return;
        }
        if (p.more) return;
        const more = createEl('button', 'sticky-thread-more-text', { type: 'button' });
        more.textContent = p.expanded ? 'הצגת פחות' : `הצגת הכול · ${formatCount(p.length)} תווים`;
        more.addEventListener('click', (ev) => {
          ev.stopPropagation();
          if (p.expanded) open.expanded.delete(p.key);
          else if (p.key) open.expanded.add(p.key);
          this._renderThreadPanel(el);
        });
        // בשורה שבתחתית, לפני האייקונים — ולא בסוף הכרטיס, מתחת להם.
        p.foot.insertBefore(more, p.foot.firstChild);
        p.more = more;
      }

      // ── עריכה, העתקה ומחיקה של תגובה ───────────────────────────────────────────
      //
      // **השרת הוא שמכריע מי רשאי** (``nt.edit_comment`` / ``nt.delete_comment``): עריכה רק לתגובה שהמשתמש
      // כתב, מחיקה לכל תגובה בפתק שלו. הממשק רק לא מציע מה שהשרת יסרב לו. המצב חי ב-``st.open`` (``editing``,
      // ``confirmDelete``, ``commentBusy``) ובטיוטות ב-``st.editDrafts``, וכל רינדור בונה ממנו את התגובות מאפס.

      /** התגובה שמוצגת בחלונית עם המזהה הזה — או ``null``. */
      _openComment(st, commentId){
        const comments = (st.open && st.open.thread && st.open.thread.comments) || [];
        return comments.find((c) => c.id === commentId) || null;
      }

      /** הכתובת של תגובה אחת — ``PATCH`` לעריכה, ``DELETE`` למחיקה. */
      _commentUrl(el, threadId, commentId){
        return `${this._threadUrl(el, threadId, 'comments')}/${encodeURIComponent(commentId)}`;
      }

      /** הכרטיס של תגובה בחלונית הפתוחה — או ``null``. */
      _commentEl(el, commentId){
        const st = this._getEntry(el).threads;
        if (!st.panel || !commentId) return null;
        return st.panel.body.querySelector(`.sticky-thread-comment[data-comment-id="${CSS.escape(commentId)}"]`);
      }

      /** מחזיר את הפוקוס לאייקון של תגובה — אחרי ביטול, שמירה או סגירת השאלה, כדי שמקלדת לא תאבד את מקומה. */
      _focusCommentAction(el, commentId, action){
        const card = this._commentEl(el, commentId);
        const btn = card ? card.querySelector(`.sticky-thread-action[data-action="${action}"]`) : null;
        if (btn) btn.focus({ preventScroll: true });
      }

      /** כפתור אייקון של תגובה: SVG מקווקו (``buildStrokeIcon``), שם נגיש, ושטח לחיצה של 44×44 (ב-CSS). */
      _commentActionButton(action, shapes, label, onClick){
        const btn = createEl('button', `sticky-thread-action sticky-thread-${action}`, {
          type: 'button', 'aria-label': label, title: label, 'data-action': action,
        });
        btn.appendChild(buildStrokeIcon(shapes));
        btn.addEventListener('click', (ev) => { ev.stopPropagation(); onClick(btn); });
        return btn;
      }

      /**
       * האייקונים בתחתית תגובה, או שאלת "למחוק?" במקומם.
       *
       * **הסדר בקוד הוא עריכה · העתקה · מחיקה, ובעמוד מימין לשמאל** (הכרעת המשתמש, הצעה א'): המחיקה בקצה,
       * רחוק מהשאר. העיפרון רק בתגובה שהמשתמש כתב, ולכן הוא הפנימי — כך העתקה ומחיקה באותו מקום בכל תגובה,
       * ושום אייקון אינו קופץ בין תגובה של המשתמש לתגובה של סוכן. בזמן שתגובה אחת בעריכה, העיפרון של
       * האחרות מושבת: עריכה אחת בכל פעם, כדי שטיוטה אחת לא תדרוס אחרת.
       */
      _buildCommentActions(el, c){
        const st = this._getEntry(el).threads;
        const open = st.open;
        const busy = open.commentBusy === c.id;
        const confirm = open.confirmDelete;
        if (confirm && confirm.commentId === c.id) {
          const strip = createEl('div', 'sticky-thread-confirm', { role: 'group', 'aria-label': 'מחיקת התגובה' });
          const label = createEl('span', 'sticky-thread-confirm-label');
          label.textContent = 'למחוק?';
          const cancel = createEl('button', 'sticky-thread-btn is-ghost sticky-thread-confirm-cancel', { type: 'button' });
          cancel.textContent = 'ביטול';
          const del = createEl('button', 'sticky-thread-btn is-danger sticky-thread-confirm-delete', { type: 'button' });
          del.textContent = 'מחיקה';
          cancel.disabled = busy;
          del.disabled = busy;
          cancel.addEventListener('click', (ev) => { ev.stopPropagation(); this._cancelDeleteComment(el, { returnFocus: true }); });
          del.addEventListener('click', (ev) => { ev.stopPropagation(); this._deleteComment(el, c.id); });
          strip.appendChild(label); strip.appendChild(cancel); strip.appendChild(del);
          return strip;
        }
        const group = createEl('div', 'sticky-thread-comment-actions');
        if (c.authorKind === 'user') {
          const edit = this._commentActionButton('edit', PENCIL_ICON_SHAPES, 'עריכת התגובה',
            () => this._startCommentEdit(el, c.id));
          // כשהאייקונים בנויים, התגובה הזו אינה זו שבעריכה (שם התיבה מחליפה אותם) — כלומר אחרת בעריכה.
          const editingOther = !!open.editing;
          edit.disabled = busy || editingOther;
          if (editingOther) edit.title = 'אפשר לערוך תגובה אחת בכל פעם';
          group.appendChild(edit);
        }
        group.appendChild(this._commentActionButton('copy', COPY_ICON_SHAPES, 'העתקת התגובה',
          (btn) => this._copyComment(btn, c)));
        const trash = this._commentActionButton('delete', TRASH_ICON_SHAPES, 'מחיקת התגובה',
          (btn) => this._askDeleteComment(el, c.id, btn));
        trash.disabled = busy;
        group.appendChild(trash);
        return group;
      }

      /**
       * מעתיק את **הטקסט המקורי** של התגובה — ה-Markdown כפי שנשמר ושהשרת שלח — ולא את התצוגה המעוצבת. דרך
       * ``_copyText``, המקום היחיד שמעתיק, והחיווי על הכפתור הזה עצמו (יעד מפורש), כמו בבלוק קוד.
       */
      async _copyComment(btn, c){
        this._flashCopyResult(null, await this._copyText(c.body), btn);
      }

      /**
       * תיבת העריכה — נבנית פעם אחת לכל חלונית (``_ensureThreadPanel``), ומועברת לתגובה שבעריכה. מונה ותקרה
       * כמו בתגובה חדשה (``_syncCommentCounter``). כל הקלדה נשמרת ב-``editDrafts``, ולכן גם סגירת החלונית
       * אינה מאבדת אותה.
       */
      _buildCommentEditor(el){
        const box = createEl('div', 'sticky-thread-editor');
        const input = createEl('textarea', 'sticky-thread-input sticky-thread-edit-input', {
          rows: '3', 'aria-label': 'עריכת התגובה', name: `sticky-thread-edit-${el.dataset.noteId}`,
        });
        const actions = createEl('div', 'sticky-thread-editor-actions');
        const counter = createEl('span', 'sticky-thread-counter', { 'aria-live': 'polite' });
        const cancel = createEl('button', 'sticky-thread-btn is-ghost sticky-thread-edit-cancel', { type: 'button' });
        cancel.textContent = 'ביטול';
        const save = createEl('button', 'sticky-thread-btn is-primary sticky-thread-edit-save', { type: 'button' });
        save.textContent = 'שמירה';
        actions.appendChild(counter); actions.appendChild(cancel); actions.appendChild(save);
        box.appendChild(input); box.appendChild(actions);
        input.addEventListener('input', () => {
          const st = this._getEntry(el).threads;
          const editing = st.open && st.open.editing;
          if (!editing) return;
          st.editDrafts.set(st.open.id, { commentId: editing.commentId, text: input.value });
          this._syncCommentEditor(el);
        });
        cancel.addEventListener('click', (ev) => { ev.stopPropagation(); this._cancelCommentEdit(el); });
        save.addEventListener('click', (ev) => { ev.stopPropagation(); this._saveCommentEdit(el); });
        return { box, input, counter, cancel, save };
      }

      /** המונה והכפתורים של תיבת העריכה, לפי הטקסט ולפי בקשה שבאוויר. */
      _syncCommentEditor(el){
        const st = this._getEntry(el).threads;
        const ed = st.panel && st.panel.editor;
        const open = st.open;
        if (!ed || !open || !open.editing) return;
        const value = ed.input.value;
        const over = this._syncCommentCounter(ed.counter, value);
        const busy = open.commentBusy === open.editing.commentId;
        ed.input.readOnly = busy;
        ed.cancel.disabled = busy;
        ed.save.disabled = busy || over || !value.trim();
      }

      /** פותח את התגובה לעריכה — מהטיוטה שנשארה, אם יש, ואחרת מהטקסט כפי שנשמר. */
      _startCommentEdit(el, commentId){
        const st = this._getEntry(el).threads;
        const open = st.open;
        const c = this._openComment(st, commentId);
        if (!open || !st.panel || !c || c.deleted || c.authorKind !== 'user' || open.editing || open.commentBusy) return;
        open.confirmDelete = null;
        const draft = st.editDrafts.get(open.id);
        open.editing = { commentId };
        const input = st.panel.editor.input;
        input.value = (draft && draft.commentId === commentId) ? draft.text : c.body;
        this._renderThreadPanel(el);
        input.focus({ preventScroll: true });
        input.setSelectionRange(input.value.length, input.value.length);
      }

      /** "ביטול" בעריכה: הטיוטה נמחקת, והתגובה חוזרת להיות מוצגת כפי שנשמרה. */
      _cancelCommentEdit(el){
        const st = this._getEntry(el).threads;
        const open = st.open;
        if (!open || !open.editing || open.commentBusy) return;
        const commentId = open.editing.commentId;
        open.editing = null;
        st.editDrafts.delete(open.id);
        this._renderThreadPanel(el);
        this._focusCommentAction(el, commentId, 'edit');
      }

      /**
       * "שמירה" בעריכה — ``PATCH``, ומה שמוצג אחרי ההצלחה הוא מה שהשרת החזיר (``_applyCommentChange``).
       *
       * טקסט זהה לשמור אינו נשלח בכלל — כמו "ביטול", ובלי "נערכה". בכשל הטקסט נשאר בתיבה ובטיוטה, וההודעה
       * מוצגת; סירוב שאומר שהתגובה או השרשור השתנו (נמחקה בינתיים, השרשור הגיע לתקרה, התנגשות) טוען את
       * השרשור מחדש ומשאיר את ההודעה — ותגובה שנמחקה מעבירה את מה שהוקלד לתיבת התשובה (``_resumeCommentUi``).
       * ``commentBusy`` נכבה ב-``finally``, ולבקשה תקרת זמן משלה ב-``_apiFetch``.
       */
      async _saveCommentEdit(el){
        const entry = this._getEntry(el);
        const st = entry && entry.threads;
        const open = st && st.open;
        const ed = st && st.panel && st.panel.editor;
        if (!open || !open.editing || !ed || open.commentBusy) return;
        const commentId = open.editing.commentId;
        const c = this._openComment(st, commentId);
        const text = ed.input.value;
        if (c && text === c.body) { this._cancelCommentEdit(el); return; }
        if (!text.trim() || this._syncCommentCounter(ed.counter, text)) return;
        open.commentBusy = commentId;
        open.error = '';
        this._renderThreadPanel(el);
        let res;
        try {
          res = await this._apiFetch(this._commentUrl(el, open.id, commentId), {
            method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ body: text }),
          }).result;
        } finally {
          open.commentBusy = null;
          // מה שנדחה בגלל העריכה — כמו אחרי שליחה (``_sendThreadAction``).
          this._drainThreadReload(el);
        }
        if (this._destroyed || this._getEntry(el) !== entry) return;
        if (!res.ok) {
          if (st.open === open) {
            open.error = this._threadErrorMessage(res, true, 'edit');
            this._renderThreadPanel(el);
          }
          const code = res.data && typeof res.data.error === 'string' ? res.data.error : '';
          if (['comment_not_found', 'invalid_comment_id', 'conflict', 'thread_too_long'].includes(code) && st.open === open) {
            this._reloadThreadKeepingError(el, open);
          }
          if (code === 'thread_not_found' || res.status === 404) this._refreshThreadSummaries(el);
          return;
        }
        // **הצלחה** — הטיוטה כבר בשרת. התיבה נעולה בזמן הבקשה, ולכן הטקסט שבה הוא מה שנשלח.
        const draft = st.editDrafts.get(open.id);
        if (draft && draft.commentId === commentId) st.editDrafts.delete(open.id);
        if (st.open !== open) { this._applySummariesFrom(el, res.data); return; }
        open.editing = null;
        this._applyCommentChange(el, open, res.data, { edited: commentId });
        this._focusCommentAction(el, commentId, 'edit');
      }

      /**
       * פח: שורת האייקונים מתחלפת בשאלה "למחוק?" (הכרעת המשתמש), והשאלה **צומחת מתוך הפח עצמו**
       * (``_morphDeleteConfirm``, ``morph-tooltip`` של finesse). הפוקוס עובר ל"ביטול" — הבחירה הבטוחה.
       */
      _askDeleteComment(el, commentId, btn){
        const st = this._getEntry(el).threads;
        const open = st.open;
        const c = this._openComment(st, commentId);
        if (!open || !c || c.deleted || open.commentBusy) return;
        open.confirmDelete = {
          commentId,
          morphFrom: btn ? btn.getBoundingClientRect() : null,
          morphRadius: btn ? (parseFloat(window.getComputedStyle(btn).borderTopLeftRadius) || 0) : 0,
        };
        this._renderThreadPanel(el);
        const card = this._commentEl(el, commentId);
        const cancel = card ? card.querySelector('.sticky-thread-confirm-cancel') : null;
        if (cancel) cancel.focus({ preventScroll: true });
      }

      /**
       * השאלה "למחוק?" צומחת מהמלבן של הפח אל המקום שלה — ``AnimUtils.morphFromRect``, אותה תנועה של
       * ``morph-tooltip`` ב-finesse (הכפתור עצמו גדל לתוך מה שהוא פותח: מיקום, גודל ופינות), בתזמון
       * ``MOTION.commentConfirm``. פעם אחת לכל שאלה: ``morphFrom`` מתאפס, ורינדור נוסף בזמן שהיא פתוחה אינו
       * מנפיש שוב. בלי ``AnimUtils``, או כשהמשתמש ביקש פחות תנועה (``canAnimate``) — השאלה פשוט מופיעה.
       */
      _morphDeleteConfirm(el){
        const st = this._getEntry(el).threads;
        const confirm = st.open && st.open.confirmDelete;
        if (!confirm || !confirm.morphFrom) return;
        const from = confirm.morphFrom;
        confirm.morphFrom = null;
        const AU = window.AnimUtils;
        const card = this._commentEl(el, confirm.commentId);
        const strip = card ? card.querySelector('.sticky-thread-confirm') : null;
        if (!AU || !AU.morphFromRect || !AU.MOTION || !strip) return;
        AU.morphFromRect(strip, from, confirm.morphRadius, AU.MOTION.commentConfirm);
      }

      /** "ביטול" בשאלה (או Escape): האייקונים חוזרים. */
      _cancelDeleteComment(el, opts){
        const st = this._getEntry(el).threads;
        const open = st.open;
        if (!open || !open.confirmDelete || open.commentBusy) return;
        const commentId = open.confirmDelete.commentId;
        open.confirmDelete = null;
        this._renderThreadPanel(el);
        if (opts && opts.returnFocus) this._focusCommentAction(el, commentId, 'delete');
      }

      /**
       * "מחיקה" — ``DELETE``. השרת מוריד את התגובה, או מחליף אותה ב"התגובה נמחקה" כשהיא הייתה היחידה
       * (``removed``), ומה שמוצג אחרי הוא מה שהוא החזיר. בכשל השאלה נשארת פתוחה וההודעה מוצגת; תגובה
       * שכבר אינה, או התנגשות, טוענות את השרשור מחדש.
       */
      async _deleteComment(el, commentId){
        const entry = this._getEntry(el);
        const st = entry && entry.threads;
        const open = st && st.open;
        if (!open || open.commentBusy || !open.confirmDelete || open.confirmDelete.commentId !== commentId) return;
        open.commentBusy = commentId;
        open.error = '';
        this._renderThreadPanel(el);
        let res;
        try {
          res = await this._apiFetch(this._commentUrl(el, open.id, commentId), { method: 'DELETE' }).result;
        } finally {
          open.commentBusy = null;
          // מה שנדחה בגלל המחיקה — כמו אחרי שליחה (``_sendThreadAction``).
          this._drainThreadReload(el);
        }
        if (this._destroyed || this._getEntry(el) !== entry) return;
        if (!res.ok) {
          if (st.open === open) {
            open.error = this._threadErrorMessage(res, false, 'delete');
            this._renderThreadPanel(el);
          }
          const code = res.data && typeof res.data.error === 'string' ? res.data.error : '';
          if (['comment_not_found', 'invalid_comment_id', 'conflict'].includes(code) && st.open === open) {
            this._reloadThreadKeepingError(el, open);
          }
          if (code === 'thread_not_found' || res.status === 404) this._refreshThreadSummaries(el);
          return;
        }
        if (st.open !== open) { this._applySummariesFrom(el, res.data); return; }
        open.confirmDelete = null;
        this._applyCommentChange(el, open, res.data, { deleted: commentId });
        if (st.panel) st.panel.panel.focus({ preventScroll: true });
      }

      /**
       * התקצירים (הבועות) מתשובת כתיבה שהחלונית שלה כבר נסגרה או הוחלפה — **דרך המקום היחיד שמחיל תקצירים**
       * (``_applyThreadSummaries``), ולכן תשובה שהגיעה אחרי עדכון חדש ממנה נזרקת, והרשימה והסימן זזים יחד. או טעינה שלהם,
       * כשהקריאה החוזרת בשרת נכשלה.
       */
      _applySummariesFrom(el, data){
        if (!this._threadsFromServer(data && data.threads)) {
          this._refreshThreadSummaries(el);
          return;
        }
        this._applyThreadSummaries(el, data.threads, data.threads_revision);
      }

      /**
       * אחרי עריכה או מחיקה שהצליחו: מה שמוצג נבנה ממה שהשרת החזיר — התגובה שנערכה כפי שנשמרה, או "התגובה
       * נמחקה" במקום התגובה, או הורדתה — והמצב והתקצירים שנקראו אחרי הכתיבה. כשהגרסה בתשובה אינה הגרסה
       * שנטענה ועוד אחת (``_nextRevision``: מישהו נוסף כתב בינתיים — מחק, ענה, ערך מלשונית אחרת), או
       * שהתשובה לא נשאה את מה שצריך, השרשור נטען מחדש מהמסד.
       */
      _applyCommentChange(el, open, data, change){
        if (!this._threadsFromServer(data.threads)) this._refreshThreadSummaries(el);
        else this._applyThreadSummaries(el, data.threads, data.threads_revision);
        const state = this._threadStateFromServer(data.thread);
        const before = (open.thread && open.thread.comments) || null;
        let after = null;
        if (before && change.edited) {
          const saved = this._commentFromServer(data.comment);
          if (saved && saved.id === change.edited) after = before.map((c) => (c.id === change.edited ? saved : c));
        } else if (before && change.deleted) {
          if (data.removed === true) {
            after = before.filter((c) => c.id !== change.deleted);
          } else {
            const placeholder = this._commentFromServer(data.comment);
            if (placeholder && placeholder.deleted && placeholder.id === change.deleted) {
              after = before.map((c) => (c.id === change.deleted ? placeholder : c));
            }
          }
        }
        const expected = this._nextRevision(open.thread, false);
        if (state && after && expected !== null && state.revision === expected) {
          state.comments = after;
          open.thread = state;
          open.phase = 'ready';
          this._renderThreadRow(el);
          this._renderThreadPanel(el);
        } else {
          this._renderThreadRow(el);
          this._loadThread(el, open.id);
        }
        this._syncThreadsButton(el);
      }

      /**
       * אחרי שהשרשור נטען מהמסד: מה שהיה פתוח על תגובה מותאם למה שיש בה עכשיו.
       *
       * - שאלת "למחוק?" על תגובה שכבר אינה — נסגרת.
       * - עריכה שנשארה בטיוטה (``editDrafts``, למשל אחרי שהחלונית נסגרה) — חוזרת, ובשרשור שנפתר השורה
       *   המקופלת נפרשת (``resolvedOpen``) כדי שהיא תיראה. הסטטוס אינו משתנה — עריכה אינה פותחת מחדש.
       * - עריכה, או טיוטה, של תגובה שכבר אינה (נמחקה ממקום אחר) — **מה שהוקלד עובר לתיבת התשובה**
       *   (הכרעת המשתמש), ולא נעלם עם התגובה.
       */
      _resumeCommentUi(el){
        const st = this._getEntry(el).threads;
        const open = st.open;
        if (!open || !open.thread || !st.panel) return;
        const live = (id) => {
          const c = this._openComment(st, id);
          return (c && !c.deleted) ? c : null;
        };
        if (open.confirmDelete && !live(open.confirmDelete.commentId)) open.confirmDelete = null;
        const draft = st.editDrafts.get(open.id) || null;
        const target = open.editing ? open.editing.commentId : (draft ? draft.commentId : null);
        if (!target) return;
        const c = live(target);
        if (c && c.authorKind === 'user') {
          if (!open.editing) {
            open.editing = { commentId: target };
            st.panel.editor.input.value = draft ? draft.text : c.body;
            if (open.thread.resolved) open.resolvedOpen = true;
          }
          return;
        }
        const text = open.editing ? st.panel.editor.input.value : (draft ? draft.text : '');
        open.editing = null;
        st.editDrafts.delete(open.id);
        if (!text.trim()) return;
        const current = st.panel.input.value;
        const merged = current.trim() ? `${current}\n\n${text}` : text;
        st.panel.input.value = merged;
        st.drafts.set(open.id, merged);
      }

      /**
       * שרשור שנפתר (העיצוב, מצבים 5 ו-9): שורה מקופלת "✓ נפתר ע״י X, <מתי>", ופתיחתה
       * מציגה את התגובות — חתוכות ב-3 שורות, עם "הצגת הכול" — ואת "פתיחה מחדש".
       */
      _buildResolvedSummary(el, thread){
        const st = this._getEntry(el).threads;
        const open = st.open;
        const wrap = createEl('div', 'sticky-thread-resolved');
        const toggle = createEl('button', 'sticky-thread-resolved-row', {
          type: 'button', 'aria-expanded': open.resolvedOpen ? 'true' : 'false',
        });
        const check = createEl('span', 'sticky-thread-resolved-check', { 'aria-hidden': 'true' });
        check.textContent = '✓';
        const label = createEl('span', 'sticky-thread-resolved-label');
        const when = (window.RelativeTime && thread.resolvedAt) ? window.RelativeTime.format(thread.resolvedAt) : '';
        const who = thread.resolvedBy ? `נפתר ע״י ${thread.resolvedBy}` : 'נפתר';
        label.textContent = when ? `${who}, ${when}` : who;
        const count = createEl('span', 'sticky-thread-resolved-count');
        count.textContent = commentCountLabel(thread.count);
        const chevron = createEl('span', 'sticky-thread-chevron', { 'aria-hidden': 'true' });
        chevron.textContent = open.resolvedOpen ? '▲' : '▼';
        toggle.appendChild(check); toggle.appendChild(label); toggle.appendChild(count); toggle.appendChild(chevron);
        toggle.addEventListener('click', (ev) => {
          ev.stopPropagation();
          open.resolvedOpen = !open.resolvedOpen;
          this._renderThreadPanel(el);
        });
        wrap.appendChild(toggle);
        if (open.resolvedOpen) {
          const past = createEl('div', 'sticky-thread-resolved-past');
          past.appendChild(this._buildThreadComments(el, thread.comments, { clampLines: 3 }));
          const reopen = createEl('button', 'sticky-thread-btn sticky-thread-reopen', { type: 'button' });
          reopen.textContent = 'פתיחה מחדש';
          reopen.disabled = open.busy;
          reopen.addEventListener('click', (ev) => { ev.stopPropagation(); this._sendThreadAction(el, 'reopen'); });
          past.appendChild(reopen);
          wrap.appendChild(past);
        }
        return wrap;
      }

      /**
       * המונה והכפתורים של תיבת הכתיבה, לפי הטקסט ולפי מצב השרשור.
       *
       * **המונה סופר code points** (``codePointLength``), כמו השרת, ומעל התקרה הוא אדום
       * והשליחה מושבתת. התקרה מגיעה מהשרת (``window.NOTE_THREAD_MAX_CHARS``, מ-
       * ``note_threads.MAX_COMMENT_CHARS``) — בלעדיה המונה סופר בלי "/ N", והשרת הוא שיסרב.
       * ‏``maxlength`` של ה-``textarea`` אינו התשובה: הוא סופר יחידות UTF-16, ולכן היה עוצר
       * תגובת אימוג'ים באמצע — הפער שכבר נשך את אזהרת האורך של הפתק.
       */
      _syncThreadComposer(el){
        const st = this._getEntry(el).threads;
        const open = st.open;
        const ui = st.panel;
        if (!open || !ui) return;
        const value = ui.input.value;
        const over = this._syncCommentCounter(ui.counter, value);
        const empty = !value.trim();
        const resolved = !open.isNew && !!open.thread && open.thread.resolved;
        const buttons = [];
        const make = (label, cls, onClick, disabled) => {
          const b = createEl('button', `sticky-thread-btn ${cls}`, { type: 'button' });
          b.textContent = label;
          b.disabled = disabled;
          b.addEventListener('click', (ev) => { ev.stopPropagation(); onClick(); });
          buttons.push(b);
          return b;
        };
        const blocked = open.busy || over;
        if (open.isNew) {
          make('ביטול', 'is-ghost', () => this._closeThreadPanel(el, { returnFocus: true }), open.busy);
          make('שליחה', 'is-primary', () => this._sendThreadAction(el, 'create'), blocked || empty);
        } else if (resolved) {
          // "שליחה בלי פתיחה" לצד "שליחה" — ההחלטה בפתק על האפיון (``reopen=False``).
          make('שליחה בלי פתיחה', 'is-outline', () => this._sendThreadAction(el, 'reply', { reopen: false }), blocked || empty);
          make('שליחה ופתיחה מחדש', 'is-primary', () => this._sendThreadAction(el, 'reply', { reopen: true }), blocked || empty);
        } else {
          // "✓ נפתר" עם טקסט בתיבה שולח אותו כמשפט סיכום וסוגר באותה כתיבה — הכרעת המשתמש,
          // כמו ``resolve`` עם ``body`` ב-MCP.
          make('✓ נפתר', 'is-outline', () => this._sendThreadAction(el, 'resolve'), blocked);
          make('שליחה', 'is-primary', () => this._sendThreadAction(el, 'reply', { reopen: true }), blocked || empty);
        }
        ui.actions.textContent = '';
        ui.actions.appendChild(ui.counter);
        buttons.forEach((b) => ui.actions.appendChild(b));
      }

      /**
       * המונה של תיבת טקסט בחלונית — תיבת הכתיבה ותיבת העריכה, **מקום אחד לשתיהן** (R6): נקודות קוד
       * (``codePointLength``) מול התקרה שמגיעה מהשרת (``window.NOTE_THREAD_MAX_CHARS``). מחזיר אם הטקסט
       * מעל התקרה. בלי תקרה — סופר בלי "/ N", ואין "מעל": השרת הוא שיסרב.
       */
      _syncCommentCounter(counter, value){
        const cap = Number(window.NOTE_THREAD_MAX_CHARS);
        const hasCap = Number.isInteger(cap) && cap > 0;
        const length = codePointLength(value);
        const over = hasCap && length > cap;
        counter.textContent = hasCap ? `${formatCount(length)} / ${formatCount(cap)}` : formatCount(length);
        counter.classList.toggle('is-over', over);
        return over;
      }

      /** Ctrl/Cmd+Enter: הפעולה הראשית של המצב, אם היא זמינה. */
      _threadPrimaryAction(el){
        const ui = this._getEntry(el).threads.panel;
        const primary = ui ? ui.actions.querySelector('.is-primary') : null;
        if (primary && !primary.disabled) primary.click();
      }

      /**
       * מיקום החלונית ורשימת "+N" מול המסך — **מצמצמים גודל לפני שמזיזים** (H7).
       *
       * החלונית רחבה מהפתק ויוצאת ממנו (360px, ובפתק צר מ-376px: 280px — העיצוב). ליד
       * קצה המסך, או במסך צר, היא הייתה נחתכת — ובפתק צף אין גלילה שתחשוף אותה. לכן:
       * (1) רוחב לכל היותר המסך פחות שוליים; (2) הזזה אופקית אל תוך המסך; (3) גובה לכל
       * היותר עד קצה המסך, והרשימה שבתוכה נגללת. החצים (``.sticky-thread-arrow``) נשארים
       * מעל הבועה. החשבון במלבנים שנמדדו (``getBoundingClientRect``), ולכן ההזזה נכונה
       * ב-RTL וב-LTR כאחד — הסימן נגזר מהמדידה ולא מהנחה על הכיוון.
       */
      _layoutThreadUi(el){
        const entry = this._getEntry(el);
        const st = entry && entry.threads;
        if (!st) return;
        if (st.panel) this._layoutThreadPopup(el, st.panel.panel, st.panel.arrow, this._activeThreadAnchor(el), false);
        if (st.menu) {
          const chip = st.row ? st.row.row.querySelector('[data-thread-id="more"]') : null;
          this._layoutThreadPopup(el, st.menu, st.menu.querySelector('.sticky-thread-arrow'), chip, true);
        }
      }

      /** הבועה שהחלונית מצביעה עליה: הבועה הפעילה, "+N" כשהיא בתוכו, או הבועה החדשה. */
      _activeThreadAnchor(el){
        const st = this._getEntry(el).threads;
        if (!st.row || !st.open) return null;
        const key = st.open.isNew ? 'new' : st.open.id;
        return st.row.row.querySelector(`[data-thread-id="${CSS.escape(key)}"]`)
          || st.row.row.querySelector('[data-thread-id="more"]');
      }

      /**
       * ``alignToAnchor`` — לרשימת "+N": הקצה שבו מתחילה השורה (ימין ב-RTL) מיושר לקצה
       * המקביל של "+N" (העיצוב, מצב 7). הכיוון נקרא מהפריסה (``direction``), ולא מונח.
       */
      _layoutThreadPopup(el, popup, arrow, anchor, alignToAnchor){
        if (!popup || !popup.isConnected) return;
        // החלונית צרה בפתק צר מרוחבה ועוד השוליים משני צדיה — המספרים מה-CSS, כמו בשורה.
        if (popup.classList.contains('sticky-thread-panel')) {
          const cs = getComputedStyle(popup);
          const wide = parseFloat(cs.getPropertyValue('--thread-panel-width'));
          const inset = parseFloat(cs.getPropertyValue('--thread-panel-inset'));
          const narrow = Number.isFinite(wide) && Number.isFinite(inset) && el.offsetWidth < wide + 2 * inset;
          popup.classList.toggle('is-narrow', narrow);
        }
        popup.style.width = '';
        popup.style.transform = '';
        popup.style.removeProperty('--thread-popup-room');
        const box = this._viewportBox();
        const gap = NOTE_EDGE_GAP;
        let rect = popup.getBoundingClientRect();
        // (1) הגודל קודם: רוחב לכל היותר המסך פחות שוליים.
        const maxWidth = box.width - 2 * gap;
        if (rect.width > maxWidth) {
          popup.style.width = Math.max(0, maxWidth) + 'px';
          rect = popup.getBoundingClientRect();
        }
        // (2) ואז המיקום: יישור ל-"+N" (לרשימה), ואחריו הזזה אופקית אל תוך המסך.
        let dx = 0;
        if (alignToAnchor && anchor) {
          const a = anchor.getBoundingClientRect();
          dx = getComputedStyle(el).direction === 'rtl' ? (a.right - rect.right) : (a.left - rect.left);
        }
        const left = rect.left + dx;
        const right = rect.right + dx;
        if (left < gap) dx += gap - left;
        else if (right > box.width - gap) dx += (box.width - gap) - right;
        if (dx) popup.style.transform = `translateX(${Math.round(dx)}px)`;
        // (3) והגובה: עד קצה המסך, בכיוון שהחלונית נפתחת אליו. ה-CSS לוקח את המינימום בין
        // זה לבין התקרה שלו (``--thread-popup-room``), והרשימה שבתוכה נגללת.
        const below = el.classList.contains('is-threads-below');
        const room = below ? (rect.bottom - gap) : (box.height - gap - rect.top);
        if (room > 0) popup.style.setProperty('--thread-popup-room', Math.floor(room) + 'px');
        // החץ מעל מרכז הבועה, בתוך גבולות החלונית.
        if (arrow && anchor) {
          const a = anchor.getBoundingClientRect();
          const p = popup.getBoundingClientRect();
          const half = arrow.offsetWidth / 2;
          const x = (a.left + a.width / 2) - p.left - half;
          arrow.style.left = Math.round(Math.min(Math.max(x, 10), p.width - 10 - 2 * half)) + 'px';
          arrow.hidden = false;
        } else if (arrow) {
          arrow.hidden = true;
        }
      }

      /** חלונית או רשימה פתוחות בפתק כלשהו — ממקמים מחדש (גלילה, שינוי גודל חלון). */
      _relayoutOpenThreadUi(){
        for (const entry of this.notes.values()) {
          const st = entry && entry.threads;
          if (st && (st.panel || st.menu)) this._layoutThreadUi(entry.el);
        }
      }

      /** לפתק שיורד מה-DOM (מחיקה, טעינה מחדש, פירוק המנהל): מנתק את הכול. */
      _teardownThreadsOf(entry){
        const st = entry && entry.threads;
        if (!st) return;
        this._abortThreadRequest(st);
        if (st.row && this._threadRoomObserver) this._threadRoomObserver.unobserve(st.row.room);
        if (st.panel && this._threadPanelSizeObserver) this._threadPanelSizeObserver.unobserve(st.panel.panel);
        if (this._threadSizeObserver && entry.el) this._threadSizeObserver.unobserve(entry.el);
        st.open = null;
        st.row = null;
        st.panel = null;
        st.menu = null;
        st.menuOpen = false;
      }

      // שם תפוס — מסומן על השדה עצמו, לפי **קוד השגיאה מהשרת** בלבד.
      //
      // הגרסה הראשונה הסיקה את זה מ-``has-save-error``, שהוא סימון גנרי:
      // כל כשל שמירה — חריגת מכסה, נפילת רשת, 500 — היה מסמן את השם
      // כתפוס. וגם ההפך: מסלול ה-409 אינו מסמן ``has-save-error`` כלל,
      // ולכן התנגשות שם אמיתית לא הופיעה אף פעם. סימון שמופיע בכל מצב
      // חוץ מהנכון הוא גרוע מאין סימון.
      // מצב עריכת השם: נעול (נגרר) מול פתוח (מקליד).
      //
      // ``pointer-events`` הוא מה שמעביר את האירועים לידית שמתחת, ולכן
      // הוא הדבר שבאמת מחזיר את שטח הגרירה. ``readonly`` ו-``tabindex``
      // נלווים אליו כדי שגם מקלדת וקורא-מסך יראו את אותו מצב.
      _setTitleEditing(el, on){
        try {
          const input = el.querySelector('.sticky-note-title');
          const btn = el.querySelector('.sticky-note-edit-title');
          const entry = this._getEntry(el);
          // טיוטה מחכה בפתק להחלטה — גם השם נעול עד שהיא נעשית, כמו התיבה (``_restoreHeldDraft``).
          const editing = !!on && !(entry && entry.heldDraft);
          // כמו בכניסה לעריכת התוכן: לפני שאפשר להקליד, השדה מחזיק רק מה שהגיע אליו בדרך מוכרת.
          if (editing) this._healFields(el);
          el.classList.toggle('is-editing-title', editing);
          // אותו כלל כמו ``entry.editing`` של התוכן: המצב ברשומה, וזה המקום היחיד שמשנה אותו.
          if (entry) entry.titleEditing = editing;
          if (btn) {
            const label = editing ? 'סיום עריכת השם' : 'עריכת שם הפתק';
            btn.textContent = editing ? '✔' : '✎';
            btn.title = label;
            // ``aria-label`` נקבע פעם אחת בבנייה, ולכן קורא מסך היה מכריז
            // "עריכת שם" גם על הכפתור שסוגר אותה. מתחלף יחד עם השאר.
            btn.setAttribute('aria-label', label);
            btn.setAttribute('aria-pressed', editing ? 'true' : 'false');
          }
          if (!input) return;
          if (editing) {
            input.removeAttribute('readonly');
            input.setAttribute('tabindex', '0');
            try { input.focus(); input.select(); } catch(_) {}
            // כניסה לעריכת השם — אותו רענון של כניסה לעריכת התוכן.
            this._refreshBeforeEdit(el);
          } else {
            input.setAttribute('readonly', 'readonly');
            input.setAttribute('tabindex', '-1');
            try { if (document.activeElement === input) input.blur(); } catch(_) {}
          }
        } catch(_) {}
      }

      _markTitleConflict(id, on){
        try {
          const entry = this.notes.get(String(id));
          if (!entry || !entry.el) return;
          entry.titleConflict = !!on;
          this._syncTitleConflict(entry.el);
        } catch(_) {}
      }

      _syncTitleConflict(el){
        try {
          const input = el.querySelector('.sticky-note-title');
          if (!input) return;
          const entry = this._getEntry(el);
          const conflicted = !!(entry && entry.titleConflict);
          input.classList.toggle('is-duplicate', conflicted);
          input.title = conflicted ? 'שם כזה כבר קיים בלוח הזה' : 'שם הפתק';
        } catch(_) {}
      }

      // ----- ביטול פעולה -----
      //
      // לפתקים אין היסטוריית גרסאות בשרת. התרחיש שזה מגן מפניו הוא ממשי:
      // בוחרים את כל הטקסט כדי להעתיק, ולוחצים "הדבק" במקום "העתק" — וכל
      // הפתק נמחק. בלי מנגנון כזה אין שום דרך חזרה.
      //
      // **טווח מכוון: הסשן הנוכחי.** המחסנית חיה בזיכרון ולא שורדת רענון.
      // התרחיש שהיא מכסה מתגלה מיד, ואחסון מקומי של עשרות גרסאות באורך
      // התקרה (``MAX_NOTE_CHARS``, ראו ``maxNoteChars``) היה אוכל את מכסת הדפדפן.

      _undoState(el){
        const entry = this._getEntry(el);
        if (!entry) return null;
        if (!entry.undo) {
          // ``last`` מאותחל לתוכן **שלפני** השינוי, ולא ל-null.
          //
          // באתחול ל-null, הקריאה הראשונה הייתה קובעת ``last`` לערך שכבר
          // השתנה — ואז "המצב הקודם" היה זהה לחדש ושום דבר לא נדחף
          // למחסנית. כלומר בדיוק התרחיש שהפיצ'ר נועד לו — בחירת-הכל
          // והדבקה — לא היה ניתן לביטול. נתפס בבדיקה: 21 תווים אחרי
          // ביטול במקום המקור המלא.
          const seed = (entry.data && typeof entry.data.content === 'string') ? entry.data.content : '';
          entry.undo = { stack: [], burstFrom: null, timer: null, last: seed };
        }
        return entry.undo;
      }

      // הקלדה רצופה היא פעולה אחת, לא מאה. צילום המצב נלקח **לפני** תחילת
      // ההתפרצות, ונדחף למחסנית רק אחרי שהמשתמש עצר — כך שהדבקה בודדת היא
      // בדיוק צעד אחד לבטל.
      _recordUndoBurst(el, textarea){
        try {
          const st = this._undoState(el);
          if (!st) return;
          const current = String(textarea.value == null ? '' : textarea.value);
          if (st.burstFrom === null) st.burstFrom = st.last;
          st.last = current;
          try { clearTimeout(st.timer); } catch(_) {}
          st.timer = setTimeout(() => {
            const from = st.burstFrom;
            st.burstFrom = null;
            st.timer = null;
            if (from !== null && from !== st.last) this._pushUndo(el, from);
            this._syncUndoButton(el);
          }, UNDO_BURST_MS);
          // הכפתור מתעורר כבר עכשיו, ולא בעוד 600 מילישניות
          this._syncUndoButton(el);
        } catch(_) {}
      }

      // כתיבה תכנותית ל-textarea (המשך רשימה, וכל מה שיבוא אחריו).
      //
      // ``input`` נורה רק על הקלדה של אדם. שינוי שנעשה בקוד חייב להירשם
      // בעצמו, אחרת המחסנית מפספסת אותו ו-``last`` נשאר על ערך שכבר לא
      // בשדה — מה שהופך את הביטול הבא לשחזור של טקסט שגוי.
      _noteProgrammaticEdit(el, textarea, before){
        try {
          const st = this._undoState(el);
          if (!st) return;
          const after = String(textarea.value == null ? '' : textarea.value);
          if (after === before) return;
          // סוגרים התפרצות פתוחה כדי שהצעד הזה לא ייבלע לתוכה
          try { clearTimeout(st.timer); } catch(_) {}
          st.timer = null;
          const from = (st.burstFrom !== null) ? st.burstFrom : before;
          st.burstFrom = null;
          st.last = after;
          if (from !== after) this._pushUndo(el, from);
          this._syncUndoButton(el);
        } catch(_) {}
      }

      /**
       * **כל מה שכתיבה תכנותית ל-textarea חייבת לעשות — במקום אחד.** ``input`` נורה רק על הקלדה של
       * אדם, ולכן מה שמאזין ה-``input`` עושה בהקלדה נעשה כאן בעצמו: רישום לביטול
       * (``_noteProgrammaticEdit``), בדיקת האורך (``_checkContentLength``) ושמירה (``_queueSave``).
       *
       * **עד שהמקום הזה נכתב, המשך הרשימה דילג על בדיקת האורך**: Enter שהוסיף תבליט יכול היה לעבור
       * את התקרה בלי שהאזהרה תופיע, עד ההקלדה הבאה. שלושה צעדים שכל קורא חייב לזכור הם בדיוק מה
       * שנשכח; לכן הם כאן, וכל כתיבה תכנותית — המשך הרשימה וכלי MD — עוברת דרכו.
       */
      _commitProgrammaticEdit(el, textarea, before){
        this._noteProgrammaticEdit(el, textarea, before);
        this._checkContentLength(el, textarea.value);
        this._queueSave(el, { content: textarea.value });
      }

      // תוכן סמכותי מהשרת מאפס את נקודת ההשוואה.
      //
      // בלי זה ``st.last`` נשאר על התוכן שלפני הסימון, העריכה הבאה דוחפת
      // אותו למחסנית, וביטול אחד היה מוחק את הסימון שהשרת אישר — כלומר
      // דורס כתיבה מאומתת בתוכן ישן.
      _resetUndoBaseline(el, content){
        try {
          const st = this._undoState(el);
          if (!st) return;
          try { clearTimeout(st.timer); } catch(_) {}
          st.timer = null;
          st.burstFrom = null;
          st.last = String(content == null ? '' : content);
          // ההתפרצות הממתינה נסגרה, ולכן העומק ירד. בלי הסנכרון הזה
          // הכפתור נשאר דלוק על מחסנית ריקה — לחיצה עליו לא עושה כלום,
          // וזה בדיוק סוג השקר שהכפתור הזה נבנה כדי לא לספר.
          this._syncUndoButton(el);
        } catch(_) {}
      }

      _pushUndo(el, snapshot){
        try {
          const st = this._undoState(el);
          if (!st) return;
          if (st.stack.length && st.stack[st.stack.length - 1] === snapshot) return;
          st.stack.push(snapshot);
          if (st.stack.length > UNDO_MAX_STEPS) st.stack.shift();
          this._syncUndoButton(el);
        } catch(_) {}
      }

      // האם יש התפרצות פתוחה שטרם נדחפה למחסנית.
      //
      // זה מה שהופך את התרחיש המרכזי לעביד: מיד אחרי הדבקה המחסנית עדיין
      // ריקה — הצילום ממתין ל-600 מילישניות של שקט — והכפתור היה מושבת
      // בדיוק ברגע שבו הוא הכי נחוץ.
      _hasPendingUndoBurst(st){
        return !!(st && st.burstFrom !== null && st.burstFrom !== st.last);
      }

      _syncUndoButton(el){
        try {
          const btn = el.querySelector('.sticky-note-undo');
          if (!btn) return;
          const st = this._undoState(el);
          const depth = st ? st.stack.length : 0;
          const pending = this._hasPendingUndoBurst(st) ? 1 : 0;
          btn.disabled = (depth + pending) === 0;
          btn.title = (depth + pending)
            ? `בטל שינוי אחרון (${depth + pending} צעדים שמורים)`
            : 'אין מה לבטל';
        } catch(_) {}
      }

      _undoLastChange(el){
        try {
          const st = this._undoState(el);
          const textarea = el.querySelector('.sticky-note-content');
          // תיבה נעולה (טיוטה מחכה להחלטה — ``_restoreHeldDraft``) אינה נערכת גם מהקוד.
          if (!st || !textarea || textarea.readOnly) return;
          // ההתפרצות הממתינה נסגרת **לפני** בדיקת המחסנית הריקה, לא אחריה:
          // מיד אחרי הדבקה היא כל מה שיש, והיציאה המוקדמת הייתה בולעת בדיוק
          // את התרחיש שהפיצ'ר נבנה בשבילו.
          try { clearTimeout(st.timer); } catch(_) {}
          st.timer = null;
          if (this._hasPendingUndoBurst(st)) {
            st.stack.push(st.burstFrom);
            if (st.stack.length > UNDO_MAX_STEPS) st.stack.shift();
          }
          st.burstFrom = null;
          if (!st.stack.length) return;

          const restored = st.stack.pop();
          textarea.value = restored;
          st.last = restored;
          const entry = this._getEntry(el);
          if (entry && entry.data) entry.data.content = restored;
          this._checkContentLength(el, restored);
          this._queueSave(el, { content: restored });
          this._syncTaskView(el);
          this._syncUndoButton(el);
        } catch(e) { console.warn('sticky note: undo failed', e); }
      }

      // ----- העתקה -----
      //
      // ``navigator.clipboard`` אינו זמין בהקשר לא-מאובטח ועלול להיחסם
      // בהרשאות. יש נפילה חיננית, ובכל מקרה **חיווי גלוי** — כפתור שנלחץ
      // ולא קורה כלום הוא בדיוק הכשל השקט שהפיצ'ר הזה לא מרשה לעצמו.
      /**
       * כתיבה לקליפבורד, עם הנפילה החיננית. **התשובה היחידה בקוד לשאלה
       * "איך מעתיקים"**, ושני הכפתורים — של הפתק ושל בלוק הקוד — עוברים
       * דרכה. מימוש שני היה נסחף בדיוק בקצה שקשה לבדוק: ההרשאה שנחסמה.
       */
      async _copyText(text){
        let ok = false;
        try {
          if (navigator.clipboard && window.isSecureContext) {
            await navigator.clipboard.writeText(String(text == null ? '' : text));
            ok = true;
          }
        } catch(_) { ok = false; }
        if (!ok) ok = this._copyViaFallback(String(text == null ? '' : text));
        return ok;
      }

      async _copyNoteContent(el){
        const textarea = el.querySelector('.sticky-note-content');
        const text = textarea ? String(textarea.value == null ? '' : textarea.value) : '';
        this._flashCopyResult(el, await this._copyText(text));
      }

      /**
       * מעתיק את מזהה הפתק — 24 התווים ש-``codekeeper_get_note`` מקבל, ותו לא.
       *
       * **המזהה נקרא כאן, ברגע הלחיצה, מהאלמנט** — ולא נלכד בכפתור כשהוא
       * נבנה. ``el.dataset.noteId`` הוא הזהות שכל המנהל שואל עליה
       * (``_getEntry``), ולכן מה שמועתק הוא מה שהפתק נושא ברגע הזה.
       *
       * מזהה שהשרת לא נתן (``isSavedNoteId``) אינו מועתק, כי ``codekeeper_get_note``
       * דוחה אותו ב-``invalid_note_id`` — סוכן שקיבל אותו לא יכול לעשות בו דבר.
       * במקומו מוצג אותו חיווי כשל של ההעתקה, עם ההסבר "הפתק עוד לא נשמר".
       * בלי כפתור מושבת, ובלי מסלול שמדליק אותו אחרי השמירה: הבדיקה רצה בכל
       * לחיצה מחדש.
       *
       * **היום הענף הזה אינו נפתח מהממשק.** פתק מוצג רק אחרי שהשרת החזיר לו
       * מזהה — ``createNote`` מרנדר רק תשובה שיש בה מזהה, ו-``loadNotes``
       * והקאש מרנדרים את מה שהשרת שלח — ולכן מזהה כזה מגיע רק מקאש פגום
       * ב-``localStorage``. מי שיוסיף יצירה אופטימית, עם מזהה זמני
       * עד שהשרת עונה, מקבל את ההתנהגות הנכונה בלי לגעת כאן — בתנאי שהמזהה
       * הקבוע נכתב ל-``el.dataset.noteId`` כשהוא מגיע.
       */
      async _copyNoteId(el, btn){
        const id = el && el.dataset ? el.dataset.noteId : '';
        if (!isSavedNoteId(id)) {
          this._flashCopyResult(el, false, btn, 'הפתק עוד לא נשמר');
          return;
        }
        this._flashCopyResult(el, await this._copyText(id), btn);
      }

      _copyViaFallback(text){
        try {
          const tmp = document.createElement('textarea');
          tmp.value = text;
          tmp.setAttribute('readonly', '');
          tmp.style.position = 'fixed';
          tmp.style.opacity = '0';
          document.body.appendChild(tmp);
          tmp.select();
          const ok = document.execCommand && document.execCommand('copy');
          document.body.removeChild(tmp);
          return !!ok;
        } catch(_) { return false; }
      }

      /**
       * חיווי הצלחה/כשל על הכפתור שנלחץ.
       *
       * ``explicitTarget`` נדרש מרגע שיש יותר מכפתור העתקה אחד בפתק:
       * בלי זה, לחיצה על כפתור של בלוק קוד הייתה מהבהבת את כפתור הפתק
       * — חיווי שמופיע במקום הלא נכון גרוע מחיווי שלא מופיע, כי הוא
       * אומר למשתמש שקרה משהו אחר.
       *
       * ``failTitle`` הוא ההסבר בכשל שהדפדפן אינו הסיבה שלו — "הפתק עוד לא
       * נשמר" של ``_copyNoteId``. בלעדיו ההסבר הוא הקליפבורד החסום.
       */
      _flashCopyResult(el, ok, explicitTarget, failTitle){
        try {
          // מחלקה יציבה ולא ה-title, שאותו הפונקציה הזו עצמה משנה
          // ``el &&`` אינו קישוט: אתר הקריאה של בלוק הקוד מעביר ``null``
          // כ-``el`` ואת הכפתור כיעד מפורש. בלי השמירה, שינוי עתידי
          // שיפיל את היעד המפורש היה זורק — והחיווי היה נעלם, עם שורה
          // בקונסול בלבד.
          const target = explicitTarget || (el && el.querySelector('.sticky-note-copy')) || el;
          // **ה-title המקורי נשמר ומשוחזר, ולא מוקלד מחדש.** הגרסה
          // הקודמת שחזרה ל-``'העתק את תוכן הפתק'`` בקבוע — נכון כשהיה
          // כפתור אחד, ומרגע שיש גם כפתור לבלוק קוד זו הייתה כתובת
          // שקרית: כשל בהעתקת קוד היה משנה את ההסבר של הכפתור לצמיתות
          // ל"תוכן הפתק".
          //
          // **ונלכד פעם אחת לכל חיווי, ולא בכל לחיצה.** לחיצה בזמן שהחיווי
          // של הקודמת עוד מוצג מבטלת את הטיימר שלה, וה-title שתשחזר הוא זה
          // שנלכד לפני הראשונה. עד אוקטובר 2026 כל לחיצה לכדה את ה-title של
          // אותו רגע — אחרי כשל, את הודעת הכשל עצמה — ושתי העתקות שנכשלו
          // ברצף השאירו את הכפתור עם ההודעה לתמיד. נמדד בכרומיום לפני התיקון.
          const live = this._copyFlashes.get(target);
          if (live) clearTimeout(live.timer);
          const title = live ? live.title : target.title;
          target.classList.remove('is-copy-done', 'is-copy-fail');
          target.classList.add(ok ? 'is-copy-done' : 'is-copy-fail');
          target.title = ok ? title : (failTitle || 'ההעתקה נחסמה בדפדפן — סמנו והעתיקו ידנית');
          const timer = setTimeout(() => {
            target.classList.remove('is-copy-done', 'is-copy-fail');
            target.title = title;
            this._copyFlashes.delete(target);
          }, 1800);
          this._copyFlashes.set(target, { timer, title });
        } catch(e) { console.warn('sticky note: copy feedback failed', e); }
      }

      // חיווי אורך. השרת דוחה תוכן שחורג מהתקרה ב-``content_too_long``,
      // אבל דחייה שמגיעה רק אחרי ניסיון שמירה היא מאוחרת מדי — המשתמש
      // כבר הדביק והמשיך. כאן זה נראה בזמן ההקלדה.
      _checkContentLength(el, text){
        try {
          let warn = el.querySelector('.sticky-note-warn');
          if (!contentOverCap(text)) {
            if (warn && warn.remove) warn.remove();
            el.classList.remove('has-length-error');
            return false;
          }
          if (!warn) {
            warn = createEl('div', 'sticky-note-warn');
            el.appendChild(warn);
          }
          // בקוד-פוינטים, כמו השרת — ראו ``codePointLength``.
          const len = codePointLength(text);
          const cap = maxNoteChars();
          // הניסוח מדויק לחוזה השרת: העדכון כולו נדחה, לא רק הזנב
          warn.textContent = `הפתק ארוך מהמותר: ${len} מתוך ${cap} תווים. יש לקצר אותו כדי שיישמר.`;
          el.classList.add('has-length-error');
          return true;
        } catch(_) { return false; }
      }

      async _onTaskToggle(el, box){
        const noteId = el.dataset.noteId;
        const entry = this.notes.get(noteId);
        if (!entry) return;
        const index = parseInt(box.dataset.taskIndex, 10);
        const desired = !!box.checked;
        // **עדכון מהשרת מחכה להחלטה** — הסימון היה נשלח על גוף שהמשתמש עוד לא ראה, ותשובת השרת (התוכן
        // החדש) הייתה מחליפה את השינויים המוחזקים. התיבה חוזרת, וההתראה שבפתק היא הצעד הבא.
        if (this._isSaveHeld(noteId)) {
          box.checked = !desired;
          return;
        }

        // לפני הכול: לרוקן שמירה תלויה. בלי זה, ``_queueSave`` שממתין
        // ב-debounce של חצי שנייה היה נוחת **אחרי** ה-toggle וכותב תוכן
        // ישן — כלומר מבטל אותו. באג סדר אמיתי, ושורה אחת מונעת אותו.
        let settled = false;
        try { settled = await this._flushFor(el); } catch(err) {
          console.warn('sticky note: flushing before a task toggle failed', noteId, err);
        }
        // **והתשובה של הריקון נבדקת** (K11). השמירה יכלה לקבל 409 ולהעלות התראה — אז הפתק מוחזק, והסימון היה
        // נשלח על גוף שהמשתמש עוד לא ראה; או להיכשל — אז מה שבתור עדיין לא בשרת, ותשובת השרת (התוכן אחרי
        // הסימון) הייתה מחליפה אותו במסך. בשני המקרים התיבה חוזרת: בראשון ההתראה היא הצעד הבא, ובשני — הודעת
        // הכשל של הסימון.
        if (!settled) {
          box.checked = !desired;
          if (!this._isSaveHeld(noteId)) this._showTaskError(el);
          return;
        }

        box.disabled = true;
        el.classList.add('is-task-pending');
        try {
          const resp = await fetch(`/api/sticky-notes/note/${encodeURIComponent(noteId)}/task`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ index, checked: desired, prev_updated_at: el.dataset.updatedAt || undefined })
          });
          const data = await resp.json().catch(() => null);

          if (resp.ok && data && data.ok) {
            // מרנדרים מחדש **מהתוכן שהשרת החזיר**, לא מהמצב שבמסך. כך
            // מיושרות גם סטיות אחרות שנוצרו בינתיים.
            this._applyServerContent(el, entry, data.content, data.updated_at);
            return;
          }

          // כשל. אמת השרת עדיפה על היפוך נאיבי: אם חזר תוכן — מרנדרים
          // ממנו. אחרת מחזירים את התיבה למצב הקודם.
          if (data && typeof data.content === 'string') {
            // **בלי האסימון:** תשובת כשל מביאה את הגוף בלבד, והשם שבשרת אולי השתנה גם הוא (409 אומר שמישהו
            // ערך מאז). אסימון שזז על חצי גרסה היה משאיר את השם הישן לתמיד — הדגימה לא הייתה רואה הבדל.
            // האסימון נשאר, והדגימה או השמירה הבאה מביאות את הפתק כולו דרך הפיוס.
            this._applyServerContent(el, entry, data.content, null);
          } else {
            box.checked = !desired;
          }
          this._showTaskError(el);
        } catch(_) {
          box.checked = !desired;
          this._showTaskError(el);
        } finally {
          box.disabled = false;
          el.classList.remove('is-task-pending');
        }
      }

      _applyServerContent(el, entry, content, updatedAt){
        if (typeof content !== 'string') return;
        const textarea = el.querySelector('.sticky-note-content');
        // התוכן שלפני — **לפני** שהוא נדרס. הוא הצעד שהמשתמש עשוי לרצות
        // לבטל, וההערה הקודמת כאן טענה שהמחסנית כבר שומרת אותו. היא לא:
        // סימון צ'קבוקס בפתק שלא נערך משאיר את המחסנית ריקה לגמרי, ואז
        // אין שום דרך לחזור מהסימון דרך כפתור הביטול.
        const before = textarea ? String(textarea.value == null ? '' : textarea.value) : null;
        // התפרצות הקלדה שעדיין פתוחה — הצילום שלה נלקח **לפני** ההקלדה,
        // ו-``_resetUndoBaseline`` עומד למחוק אותו. בלי לשמור אותו כאן,
        // תוכן שמגיע מהשרת באמצע הקלדה היה מוחק את נקודת הפתיחה, וביטול
        // היה מחזיר לסוף ההתפרצות במקום לתחילתה — כלומר ההקלדה כולה אבודה.
        const st = this._undoState(el);
        const burstFrom = this._hasPendingUndoBurst(st) ? st.burstFrom : null;
        if (textarea) textarea.value = content;
        if (entry && entry.data) entry.data.content = content;
        // **האסימון דרך המקום היחיד שמזיז אותו** (``_setNoteUpdatedAt``: ה-DOM, הרשומה והבסיס יחד). השמה
        // ל-``dataset`` לבדו השאירה את הבסיס על האסימון שלפני הסימון, והשמירה הבאה יצאה איתו — ונדחתה
        // ב-409 על כתיבה שלנו.
        if (updatedAt) this._setNoteUpdatedAt(String(el.dataset.noteId), updatedAt);
        this._markServerObserved(entry);
        // נקודת ההשוואה עוברת לתוכן הסמכותי, אחרת העריכה הבאה הייתה דוחפת
        // את התוכן הישן למחסנית וביטול היה מוחק כתיבה שהשרת אישר.
        this._resetUndoBaseline(el, content);
        // שני צעדים נפרדים, כי באמת קרו שני דברים: המשתמש הקליד, ואז
        // השרת שינה. הסדר הוא LIFO — הביטול הראשון מחזיר למה שהוקלד,
        // והשני למה שהיה לפני ההקלדה.
        if (burstFrom !== null && burstFrom !== before) this._pushUndo(el, burstFrom);
        if (before !== null && before !== content) this._pushUndo(el, before);
        // התוכן הזה הוא מה שהשרת מחזיק עכשיו — הבסיס של העריכה הבאה (``_noteBase``).
        if (entry) this._noteBase(entry).content = content;
        this._syncTaskView(el);
      }

      // ── הבסיס מהשרת, ופיוס עם מה שהשרת מחזיק ───────────────────────
      //
      // **למה זה קיים.** הפתק במסך הוא עותק של מה שנקרא מהשרת, והשמירה האוטומטית כותבת את **כל** הגוף.
      // עותק ישן שנשמר דורס כל מה שנכתב אחריו — עד נובמבר 2026 זה קרה בפועל: סוכן עדכן פתק דרך ה-MCP,
      // המשתמש נכנס לעריכה בלי לרענן, והעדכון נעלם. המנגנון שהיה אמור לעצור את זה כבר היה קיים —
      // ``prev_updated_at`` ו-409 בשרת — אבל הלקוח ענה ל-409 בשליחה חוזרת של אותו טקסט עם האסימון
      // החדש מהתשובה, כלומר הפך את העצירה לדריסה (``write-from-cached-read``).
      //
      // **הבסיס** (``entry.base``) הוא הגרסה בשרת שהעותק המקומי נשען עליה: הגוף, השם והאסימון
      // (``updated_at``). האסימון נשלח בכל שמירה (``prev_updated_at``), ו**זז רק כשהעותק המקומי באמת
      // מתיישר עם גרסה חדשה** — שמירה שאושרה, עדכון מהשרת שהוחל, או בחירה מפורשת של המשתמש ("התעלם").
      // אסימון שזז בלי זה הוא בדיוק מה שאפשר דריסה.
      //
      // **כל מה שמגיע מהשרת עובר בפונקציה אחת** — ``_reconcileServerNote`` — מכל מקור: הטעינה, הדגימה,
      // הרענון בכניסה לעריכה, ו-409 של שמירה. ארבעה מסלולים עם כללים משלהם היו נסחפים זה מזה (R6).

      /** הבסיס של פתק — נוצר מהרשומה אם עוד אין (פתק שנרשם בלי ``_renderNote``, כמו בבדיקות). */
      _noteBase(entry){
        if (!entry.base) {
          const data = entry.data || {};
          entry.base = {
            content: typeof data.content === 'string' ? data.content : '',
            title: canonicalTitleText(String(data.title || '')),
            updated_at: (entry.el && entry.el.dataset && entry.el.dataset.updatedAt) || data.updated_at || null,
          };
        }
        return entry.base;
      }

      /**
       * **רושם שדה של פתק — תיבת התוכן או שדה השם — למעקב** (``trackFieldValue``), ומחזיר אותו לערך המוכר **לפני כל
       * קלט של המשתמש**.
       *
       * ``beforeinput`` נורה לפני שהדפדפן משנה את השדה (Input Events Level 2, "beforeinput"). בלי ההחזרה שם, ערך שהגיע
       * לשדה בלי קלט **כשהשדה כבר בעריכה** — אחרי ההחזרה שבכניסה לעריכה — היה נשאר עד ההקלדה הבאה, ואירוע ה-``input``
       * שלה היה הופך אותו, יחד עם התו שהוקלד, ל"מה שהמשתמש הקליד": השמירה שולחת את כל מה שבשדה. נמדד בכרומיום —
       * ``test_text_that_reaches_a_field_in_edit_without_input_is_not_saved_with_the_next_keystroke``.
       */
      _trackNoteField(el, field){
        trackFieldValue(field);
        field.addEventListener('beforeinput', () => { this._healFields(el); }, true);
      }

      /**
       * **שדה בפתק מחזיק רק מה שהעמוד הציב בו או שהגיע באירוע קלט** (``trackFieldValue``). ערך אחר שנמצא בתיבת התוכן
       * או בשדה השם — למשל מה שהדפדפן החזיר לשדה מעמוד קודם — מוחלף כאן בערך המוכר. קוד של העמוד ממילא אינו קורא
       * ערך כזה (התכונה ``value`` שעל השדה מחזירה את המוכר); כאן הוא יוצא גם **מהמסך**, כך שהמשתמש אינו רואה אותו בפתק
       * ואינו מקליד מעליו.
       *
       * מי שקורא: ``_localFields`` (כל הכרעה על "מה במסך" עוברת בו — ``_dirtyFields``, ``_isTouched``, הטיוטות, השמירות),
       * ``_syncTaskView`` (התצוגה נבנית מהתיבה; והוא רץ בכניסה לעריכת התוכן, לפני שאפשר להקליד מעל הערך),
       * ``_setTitleEditing`` (הכניסה לעריכת השם), ``beforeinput`` של השדה (``_trackNoteField``), ו-``pageshow`` (הדפדפן
       * מסיים להחזיר ערכים לפני האירוע הזה — ``RestoreImmediately`` ב-``local_dom_window.cc`` של Blink,
       * ``chromium/chromium@d110e6c0``). ``true`` כשמשהו הוחזר. נרשם ב-console עם מזהה הפתק ושם השדה, בלי תוכן.
       */
      _healFields(el){
        if (!el || !el.querySelector) return false;
        let healed = false;
        for (const selector of NOTE_FIELD_SELECTORS) {
          const field = el.querySelector(selector);
          const tracked = field ? FIELD_VALUES.get(field) : null;
          if (!tracked || !tracked.heal()) continue;
          healed = true;
          console.warn('sticky note: a field held a value that neither the page nor an input event put there, and was set back',
            String(el.dataset && el.dataset.noteId), selector);
        }
        return healed;
      }

      /** ``_healFields`` לכל הפתקים שבמסך. */
      _healAllFields(){
        for (const entry of this.notes.values()) {
          if (entry && entry.el) this._healFields(entry.el);
        }
      }

      /** מה שבמסך עכשיו — הטקסט בתיבה והשם בשדה. **רק ערך שהגיע בדרך מוכרת** (``_healFields``). */
      _localFields(entry){
        const el = entry && entry.el;
        if (el) this._healFields(el);
        const textarea = el ? el.querySelector('.sticky-note-content') : null;
        const titleInput = el ? el.querySelector('.sticky-note-title') : null;
        return {
          content: textarea ? String(textarea.value == null ? '' : textarea.value) : String((entry.data && entry.data.content) || ''),
          title: canonicalTitleText(titleInput ? String(titleInput.value == null ? '' : titleInput.value) : String((entry.data && entry.data.title) || '')),
        };
      }

      /**
       * אילו שדות עריכה שונים מהבסיס — כלומר שינויים מקומיים שהשרת עוד לא מחזיק. כולל מה שבתור
       * ובאוויר: טקסט שכבר נשלח ולא אושר עדיין אינו בבסיס.
       */
      _dirtyFields(entry){
        const base = this._noteBase(entry);
        const local = this._localFields(entry);
        // שורות חדשות כמו בתיבה — ראו ``asTextareaValue``.
        return { content: asTextareaValue(local.content) !== asTextareaValue(base.content), title: local.title !== base.title };
      }

      /**
       * **האם יש בפתק שינוי שהשרת לא מחזיק** — שמירה בתור או באוויר, או טקסט במסך ששונה ממה שהשרת אישר.
       * החלק השני הוא שמירה שנדחתה: דחייה סופית (400, שם תפוס) מוציאה את המטען מהתור, והטקסט נשאר רק במסך —
       * בלי שמירה בתור, אבל גם לא בשרת. פתק שהשרת אמר שאינו קיים (``entry.serverGone``) — לשמירה אין לאן
       * להגיע, וזה לא נחשב.
       */
      _hasUnsavedLocalEdits(id){
        if (this._hasUnsentEdits(id)) return true;
        const entry = this.notes.get(String(id));
        if (!entry || !entry.el || entry.serverGone) return false;
        const dirty = this._dirtyFields(entry);
        return dirty.content || dirty.title;
      }

      /** השרת ענה שהפתק אינו קיים (404 על שמירה או על הקריאה שאחרי 409) — ראו ``_hasUnsavedLocalEdits``. */
      _markServerGone(id){
        const entry = this.notes.get(String(id));
        if (entry) entry.serverGone = true;
      }

      /**
       * **שמירה ששלחנו ועוד לא קיבלנו עליה תשובה** — נזכרת, כדי לזהות אחר כך שהגוף שבשרת הוא שלנו.
       *
       * תשובה יכולה ללכת לאיבוד אחרי שהשרת כבר כתב (רשת שנפלה, timeout), ושתי שמירות יכולות להיות
       * באוויר יחד. בשני המקרים האסימון בשרת זז בגלל הכתיבה **שלנו**, וה-409 שאחריה אינו עדכון ממקום
       * אחר. בלי הזיכרון הזה היינו מציגים למשתמש "יש עדכון חדש" על הטקסט שהוא עצמו כתב.
       */
      _rememberUnconfirmed(id, payload, sentToken){
        const entry = this.notes.get(String(id));
        if (!entry || !payload) return null;
        const hasContent = Object.prototype.hasOwnProperty.call(payload, 'content');
        const hasTitle = Object.prototype.hasOwnProperty.call(payload, 'title');
        if (!hasContent && !hasTitle) return null;
        const snap = {};
        if (hasContent) snap.content = String(payload.content == null ? '' : payload.content);
        if (hasTitle) snap.title = canonicalTitleText(String(payload.title == null ? '' : payload.title));
        // **האסימון שהשמירה נשאה** (``prev_updated_at`` מ-``_withToken``) **ומתי היא יצאה** — מהם ``_onSaveConfirmed``
        // יודע אם האישור שלה הזיז את האסימון בשרת, ו-``_unconfirmedMayLand`` — אם היא עוד יכולה לנחות. נשמרים עם
        // הטיוטה (``unconfirmedSnapshots``), כי ההכרעה הזו נמשכת גם אחרי שהעמוד נסגר.
        snap.sentToken = sentToken == null ? null : String(sentToken);
        snap.sentAt = Date.now();
        if (!entry.unconfirmed) entry.unconfirmed = [];
        entry.unconfirmed.push(snap);
        if (entry.unconfirmed.length > UNCONFIRMED_SENDS_MAX) entry.unconfirmed.shift();
        return snap;
      }

      /**
       * שמירה שנגמרה — יוצאת מהזיכרון. ``superseded`` (שמירה שאושרה **והזיזה את האסימון** — ``_onSaveConfirmed``): גם
       * כל מה שנשלח **לפניה** יוצא, כי כל שמירה כזו נשאה אסימון ישן מזה שבשרת עכשיו, והשרת ידחה אותה ב-409 אם תגיע.
       * אישור שלא הזיז את האסימון (השרת לא כתב כלום — ``drop_unchanged_edits`` ב-``update_note``) אינו חוסם אותן:
       * הן נושאות את אותו אסימון, ועוד יכולות לנחות. **ושמירה שיצאה בלי אסימון** (``sentToken === null`` — פתק שאין
       * לו אסימון בבסיס, ``_withToken``) נשארת גם אז: השרת בודק התנגשות רק כשיש ``prev_updated_at``, ולכן שום אסימון
       * חדש אינו חוסם אותה.
       */
      _forgetUnconfirmed(id, snap, superseded){
        const entry = this.notes.get(String(id));
        if (!entry || !snap || !entry.unconfirmed) return;
        const i = entry.unconfirmed.indexOf(snap);
        if (i === -1) return;
        if (!superseded) { entry.unconfirmed.splice(i, 1); return; }
        entry.unconfirmed = entry.unconfirmed.filter((s, k) => k > i || (k < i && s.sentToken === null));
      }

      /**
       * שמירה שהשרת אישר: הבסיס מתיישר עם מה שנשלח, והאסימון — עם מה שהשרת החזיר.
       *
       * **בטוח לאמץ את האסימון מהתשובה**, כי כל שמירה נושאת ``prev_updated_at``: הצלחה פירושה שאיש לא
       * ערך את הפתק מאז האסימון שלנו, אחרת השרת היה עונה 409. והאסימון שבתשובה הוא מה שנשמר במסד, באותה
       * מחרוזת שהדגימה תחזיר (``_stored_now`` בשרת) — אחרת כל שמירה שלנו הייתה נראית בדגימה הבאה כמו
       * עדכון ממקום אחר.
       */
      _onSaveConfirmed(id, payload, token, snap){
        // **השמירות שנשלחו לפניה יוצאות רק כשהאסימון זז** — האסימון שבתשובה שונה מזה שהשמירה נשאה. השרת לא מזיז
        // אותו על שמירה שלא משנה כלום, ואז שמירה קודמת של טקסט אחר, שנשלחה עם אותו אסימון (למשל כזו שנכשלה ברשת
        // אחרי שהשרת קיבל אותה), עוד יכולה לנחות. עד נובמבר 2026 כל אישור מחק אותה מהזיכרון, וכשהיא נחתה הפיוס ראה
        // בה עדכון ממקום אחר: היא הוחלה על המסך בלי שאלה, ומה שהמשתמש כתב אחריה אבד. בלי אסימון בתשובה — אין ממה
        // לדעת שהוא זז, והן נשארות.
        this._forgetUnconfirmed(id, snap, !!token && !!snap && String(token) !== snap.sentToken);
        const entry = this.notes.get(String(id));
        if (!entry) return;
        // השרת נצפה עכשיו — קריאה שיצאה לפני השמירה מתארת אותו לפניה (``_nextReadSeq``).
        this._markServerObserved(entry);
        const base = this._noteBase(entry);
        if (payload && Object.prototype.hasOwnProperty.call(payload, 'content')) {
          base.content = String(payload.content == null ? '' : payload.content);
        }
        if (payload && Object.prototype.hasOwnProperty.call(payload, 'title')) {
          base.title = canonicalTitleText(String(payload.title == null ? '' : payload.title));
        }
        if (token) this._setNoteUpdatedAt(String(id), String(token));
        // **טיוטה שנכתבה בהסתרת הלשונית** (``_persistDraftsThatWontSurviveClose``) נשענת על הבסיס שזז עכשיו. עדיין
        // יש טקסט שלא אושר — היא נכתבת מחדש על הבסיס החדש; אין — היא יוצאת. טיוטה שנשארת אחרי שהטקסט נשמר הייתה
        // מוצגת בטעינה הבאה מול גרסה חדשה יותר, למשל של סוכן, ומחזירה טקסט ישן. פתק מוחזק — הטיוטה שלו של
        // ``_syncHeldDraft``, ולא נוגעים בה כאן.
        //
        // **וכשהכתיבה מחדש נכשלת** (אחסון מלא — ``_writeHeldDraft`` מחזיר ``false`` ורושם שגיאה), ההכרעה היא לפי
        // מה שהטיוטה הישנה מכירה (``_draftKnowsSave``), בשדות שהיא עצמה משנה. מכירה את השמירה שאושרה — היא נשארת: הטעינה
        // הבאה תזהה את מה שבשרת כשמירה שלנו (``evaluateHeldDraft``), והטקסט שבה, שנכתב אחרי שהשמירה יצאה, עוד לא בשרת
        // — היא העותק היחיד שלו מחוץ לזיכרון. לא מכירה — היא יוצאת: בטעינה הבאה היא הייתה מוצגת, עם טקסט ישן, כטיוטה
        // שהפתק "השתנה בשרת" מאז שנכתבה — כשמה שהשתנה הוא השמירה של המשתמש עצמו. מה שבמסך עוד לא אבד: הוא נשלח
        // בשמירה הבאה, והסתרה נוספת תנסה לכתוב אותו שוב.
        //
        // **ואין מה לשמור, אבל שמירה קודמת ששונה ממה שבמסך עוד יכולה לנחות** (``_unconfirmedMayLand``) — הטיוטה נשארת,
        // ונכתבת מחדש כמו כשיש מה לשמור: אם השמירה ההיא תנחת אחרי שהעמוד נסגר, רק הטיוטה תזהה אותה כשלנו, והטעינה
        // הבאה תציע לשמור מעליה את מה שבמסך. זה המצב אחרי אישור שלא הזיז את האסימון (שמירה קודמת עם אותו אסימון לא
        // נמחקה מהזיכרון — ``_forgetUnconfirmed``). עד נובמבר 2026 היא נשארה כמו שהייתה, ויכלה להחזיק טקסט שהמשתמש כבר
        // החזיר. שמירה שלא שינתה טקסט (מיקום, גודל) אינה משנה את זה.
        if (entry.closeDraft && !entry.remote) {
          const dirty = this._dirtyFields(entry);
          if (!(dirty.content || dirty.title) && !this._unconfirmedMayLand(entry)) this._removeHeldDraft(entry);
          else if (!this._writeHeldDraft(entry) && !this._draftKnowsSave(entry, payload)) this._removeHeldDraft(entry);
        }
      }

      /**
       * **האם טיוטת הסגירה, כפי שהיא שמורה, מכירה את השמירה שאושרה — בכל שדה שהטיוטה עצמה משנה** — כלומר שהטעינה
       * הבאה לא תציג אותה כטיוטה שהפתק "השתנה בשרת" מאז שנכתבה, על מה שהשרת מחזיק עכשיו. אותה השוואה של
       * ``fieldsOfLandedSend``: לכל שדה עריכה שבשמירה, הערך שווה לשדה הזה באחת השמירות שהטיוטה מביאה איתה
       * (``entry.draftKnows``, מ-``_writeHeldDraft``). **שדה שהטיוטה לא משנה** (``entry.draftDirty`` — מה שבה שווה לבסיס
       * שלה) אינו נבדק: בטעינה הבאה הוא הולך אחרי השרת (``evaluateHeldDraft``). בלי זה, אישור של שמירת שם בלבד מחק טיוטה שהחזיקה גוף שעוד לא
       * בשרת — כשהכתיבה מחדש נכשלה (אחסון מלא), היא הייתה העותק היחיד שלו. כשלא ידוע אילו שדות היא משנה, כל שדה נבדק.
       * שמירה בלי שדה עריכה (מיקום, גודל) לא שינתה טקסט, והטיוטה נשארת נכונה מולה.
       */
      _draftKnowsSave(entry, payload){
        const known = (entry && entry.draftKnows) || [];
        const changed = (entry && entry.draftDirty) || { content: true, title: true };
        const sent = (field) => !!payload && Object.prototype.hasOwnProperty.call(payload, field);
        const knows = (field, value) => known.some((s) => Object.prototype.hasOwnProperty.call(s, field) && s[field] === value);
        if (sent('content') && changed.content && !knows('content', String(payload.content == null ? '' : payload.content))) return false;
        if (sent('title') && changed.title && !knows('title', canonicalTitleText(String(payload.title == null ? '' : payload.title)))) return false;
        return true;
      }

      /**
       * האם השמירות של הפתק מוחזקות — עדכון מהשרת מחכה להחלטה, בודקים עכשיו 409, **או שטיוטה מהאחסון מחכה בו להחלטה**
       * (``entry.heldDraft``, ``_restoreHeldDraft``). פתק כזה אינו שולח כלום: כל מי שבוחר מה נשלח שואל כאן, והשאלה נשאלת
       * שוב ברגע האחרון לפני הבקשה עצמה (``_sendUpdate``, ``_performSaveBatch``).
       */
      _isSaveHeld(id){
        const entry = this.notes.get(String(id));
        return !!(entry && (entry.remote || entry.resolving || entry.heldDraft));
      }

      /** למה הפתק מוחזק — ``'draft'`` כשטיוטה מהאחסון מחכה בו להחלטה, אחרת ``'held'`` (עדכון מהשרת). להודעות למשתמש. */
      _heldReason(id){
        const entry = this.notes.get(String(id));
        return (entry && entry.heldDraft) ? 'draft' : 'held';
      }

      /** האם יש לפתק שמירה בתור או באוויר — כלומר המקומי חדש יותר ממה שהשרת יודע. */
      _hasUnsentEdits(id){
        const key = String(id);
        return !!((this._pending && this._pending.has(key)) || (this._inFlight && this._inFlight.has(key)));
      }

      /** כתובת הפתק הבודד בשרת. ראו ``get_note`` ב-``webapp/sticky_notes_api.py``. */
      _noteUrl(id){
        return `/api/sticky-notes/note/${encodeURIComponent(String(id))}`;
      }

      /**
       * הפתק כמו שהשרת מחזיק אותו עכשיו. נפתר תמיד ל-``{ok, status, note}`` — ``note`` רק כשהתשובה היא
       * פתק אמיתי (U3: גוף שאינו אובייקט, או פתק בלי מזהה, הוא כשל ולא "אין").
       */
      async _fetchServerNote(id){
        // המספר נלקח **כשהקריאה יוצאת** — ראו ``_nextReadSeq``.
        const seq = this._nextReadSeq();
        const { result } = this._apiFetch(this._noteUrl(id));
        const res = await result;
        const headers = (res && res.headers) || null;
        const note = res && res.data && res.data.note;
        if (res && res.ok && note && typeof note === 'object' && !Array.isArray(note) && typeof note.id === 'string') {
          return { ok: true, status: res.status, note, seq, headers };
        }
        return { ok: false, status: (res && res.status) || 0, note: null, seq, headers };
      }

      /**
       * **המספר של קריאה מהשרת — לפי סדר היציאה.** קריאות של אותו פתק יוצאות מכמה מקורות (הדגימה, הרענון
       * בכניסה לעריכה, 409 של שמירה, הרשימה המלאה) וחוזרות בכל סדר. תשובה של קריאה שיצאה **לפני** הקריאה
       * שהמצב במסך כבר נשען עליה מתארת את השרת ברגע מוקדם יותר, ופיוס שלה היה מחזיר גרסה ישנה — למשל עדכון
       * שחיכה ללחיצה, שהיה מוחל אחרי שהרענון של הכניסה כבר הביא גרסה חדשה ממנו. ``_reconcileServerNote`` זורק
       * תשובה כזו (``'stale'``). ושמירה שאושרה, סימון משימה, ותשובה שמאשרת העברה לארכיון, נעיצה לעמוד הקבצים או הסרה
       * ממנו, הם מבט טרי על השרת מהצד שלנו: כל קריאה שיצאה לפניהם ישנה מהם (``_markServerObserved``). המחיר: תשובה שיצאה
       * קודם ונענתה אחרי — חדשה בפועל — נזרקת, והדגימה הבאה מביאה אותה.
       *
       * **מה זה לא מבטיח:** המספר מסדר לפי הרגע שבו הקריאה **יצאה**, ולא לפי הרגע שבו השרת קרא את הפתק. שתי קריאות שבאוויר
       * יחד יכולות להיקרא בשרת בסדר הפוך, סביב כתיבה ממקום אחר: זו שיצאה אחרונה נקראת לפני הכתיבה, ונענית אחרי
       * הראשונה. המספר שלה גבוה יותר, ולכן היא מוחלת, ומחזירה למסך את הגרסה שלפני הכתיבה, עם האסימון שלה (נמדד ב-node).
       * זה חולף: הדגימה הבאה רואה בשרת אסימון אחר מזה שבבסיס, ומביאה את החדשה (``_applyVersions``); ועריכה בינתיים
       * נשלחת עם האסימון הישן ונענית 409. ההכרעה לפי הסדר בשרת עצמו הייתה צריכה סדר על האסימונים, ואין כזה בקוד היום.
       */
      _nextReadSeq(){
        this._readSeq = (this._readSeq || 0) + 1;
        return this._readSeq;
      }

      /**
       * השרת נצפה עכשיו מהצד שלנו (שמירה שאושרה, סימון משימה, אישור של העברה לארכיון או של נעיצה והסרה בעמוד הקבצים) —
       * קריאה שיצאה לפני כן ישנה ממה שבמסך.
       */
      _markServerObserved(entry){
        if (entry) entry.readSeq = this._nextReadSeq();
      }

      /**
       * **האם הפתק עדיין שייך למשטח הזה** — לפי השדות שלו, כמו שהשרת החזיר אותם.
       *
       * העברה לארכיון מוחקת את שדות היעד (``archive_note_update`` ב-``sticky_notes_target.py``), ולכן
       * ``archived_at`` מכריע בכל משטח שאינו הארכיון. בלוח — גם ``board_id`` (פתק שהועבר ללוח אחר);
       * בעמוד הקבצים — הנעיצה. פתק על קובץ או בריפו אינו עובר בין קבצים בממשק, ולכן שם מספיק שאינו
       * בארכיון. המסננים בשרת (``board_notes_filter``, ``archived_notes_filter``,
       * ``files_page_pinned_filter``) הם ההגדרה; זו הקריאה שלהם על פתק אחד שכבר בידינו.
       */
      _noteBelongsHere(note){
        if (!note || typeof note !== 'object') return false;
        const archived = !!note.archived_at;
        if (this.archiveMode) return archived;
        if (archived) return false;
        if (this.filesPageMode) return !!note[FILES_PAGE_PIN_FIELD];
        if (this.boardId) return String(note.board_id || '') === String(this.boardId);
        return true;
      }

      /**
       * **מיקום סמן אחרי שהתוכן התחלף מתחתיו** — הקידומת והסיומת המשותפות נשארות במקומן, ומה שביניהן
       * הוא האזור שהשתנה.
       *
       * סמן בקידומת נשאר באותו היסט; סמן בסיומת נשאר באותו מרחק מהסוף; סמן בתוך האזור שהשתנה עובר לסוף
       * האזור בטקסט החדש — שם נגמר מה שהגיע מהשרת. הכול ביחידות UTF-16, כמו ``selectionStart``
       * (HTML Standard), ולכן אותה יחידה בכל הצדדים (H6). **ולעולם לא באמצע זוג surrogate**: קידומת
       * משותפת שנגמרת באמצע אימוג'י מתקצרת לפניו, וסמן שנחת בין שני החצאים זז לפני האימוג'י.
       */
      _mapOffsetAcrossReplace(oldText, newText, offset){
        const a = String(oldText == null ? '' : oldText);
        const b = String(newText == null ? '' : newText);
        const pos = clamp(Math.round(Number(offset) || 0), 0, a.length);
        const isHigh = (c) => c >= 0xD800 && c <= 0xDBFF;
        const isLow = (c) => c >= 0xDC00 && c <= 0xDFFF;
        const max = Math.min(a.length, b.length);
        let p = 0;
        while (p < max && a.charCodeAt(p) === b.charCodeAt(p)) p++;
        if (p > 0 && p < max && isHigh(a.charCodeAt(p - 1))) p--;
        let s = 0;
        while (s < max - p && a.charCodeAt(a.length - 1 - s) === b.charCodeAt(b.length - 1 - s)) s++;
        if (s > 0 && s < max - p && isLow(a.charCodeAt(a.length - s))) s--;
        let out;
        if (pos <= p) out = pos;
        else if (pos >= a.length - s) out = b.length - (a.length - pos);
        else out = b.length - s;
        out = clamp(out, 0, b.length);
        if (out > 0 && out < b.length && isLow(b.charCodeAt(out)) && isHigh(b.charCodeAt(out - 1))) out--;
        return out;
      }

      /**
       * **בסיס הביטול עובר לתוכן מהשרת, והמחסנית מתרוקנת.** ``_resetUndoBaseline`` לבדו מזיז את נקודת
       * ההשוואה, אבל המחסנית עדיין מחזיקה גרסאות שלפני העדכון — וביטול אחד היה מחזיר גרסה ישנה ושומר
       * אותה מעל העדכון, כלומר בדיוק את הדריסה. ההיסטוריה שלפני העדכון שייכת לגרסה שכבר אינה קיימת.
       */
      _resetUndoToServer(el, content){
        const st = this._undoState(el);
        if (st) st.stack = [];
        this._resetUndoBaseline(el, content);
      }

      /**
       * מחיל על המסך את מה שהשתנה בשרת, בשדות שמותר: ``fields.content``/``fields.title``.
       *
       * ``keepCaret`` — הרענון בכניסה לעריכה הגיע אחרי שהעריכה כבר התחילה, ולא הוקלד כלום: הסמן
       * והבחירה ממופים לטקסט החדש (``_mapOffsetAcrossReplace``), והתצוגה נשארת במצב עריכה.
       * ``undoStep`` — טקסט מקומי שהמשתמש בחר להחליף ("עדכן" על שינויים שלו): נשמר כצעד אחד בביטול.
       */
      _applyRemoteFields(entry, server, fields, opts){
        const el = entry.el;
        const base = this._noteBase(entry);
        const textarea = el.querySelector('.sticky-note-content');
        const titleInput = el.querySelector('.sticky-note-title');
        const pending = this._pending.get(String(el.dataset.noteId));
        if (fields.content && textarea) {
          const next = String(server.content == null ? '' : server.content);
          const before = String(textarea.value == null ? '' : textarea.value);
          // השמה ל-``value`` מזיזה את הבחירה לסוף הטקסט (HTML Standard, ה-setter של ``value``) — ולכן
          // ממפים אותה כשהיא חשובה: כניסה לעריכה (הסמן בתיבה), וחלונית כלי MD פתוחה (הסימון שהכלי ימלא).
          let selStart = null, selEnd = null;
          if ((opts && opts.keepCaret) || entry.mdTools) {
            selStart = this._mapOffsetAcrossReplace(before, next, textarea.selectionStart);
            selEnd = this._mapOffsetAcrossReplace(before, next, textarea.selectionEnd);
          }
          textarea.value = next;
          if (entry.data) entry.data.content = next;
          base.content = next;
          // תוכן שבתור מוחלף — הוא מבוסס על גרסה שכבר אינה, ושליחה שלו הייתה דורסת את העדכון.
          if (pending && Object.prototype.hasOwnProperty.call(pending, 'content')) delete pending.content;
          this._resetUndoToServer(el, next);
          if (opts && typeof opts.undoStep === 'string' && opts.undoStep !== next) this._pushUndo(el, opts.undoStep);
          if (selStart !== null) {
            textarea.selectionStart = selStart;
            textarea.selectionEnd = Math.max(selStart, selEnd);
          }
          this._checkContentLength(el, next);
          this._syncTaskView(el, { editing: !!entry.editing });
        }
        if (fields.title && titleInput) {
          const nextTitle = String(server.title == null ? '' : server.title);
          titleInput.value = nextTitle;
          if (entry.data) entry.data.title = nextTitle;
          base.title = canonicalTitleText(nextTitle);
          if (pending && Object.prototype.hasOwnProperty.call(pending, 'title')) delete pending.title;
          this._markTitleConflict(String(el.dataset.noteId), false);
          // שם אחר — המקום של החותמת בשורת השם נקבע מחדש (``_stampTitleRoom``).
          this._syncStamp(el);
        }
        if (pending && !Object.keys(pending).length) this._pending.delete(String(el.dataset.noteId));
        // שם אחר, או תוכן אחר בפתק בלי שם (ההצעה נגזרת ממנו) — גם בחלון המחיקה, אם הוא פתוח על הפתק הזה.
        if ((fields.content && textarea) || (fields.title && titleInput)) this._syncDeleteConfirm(el);
      }

      /** צבע שהשתנה בשרת — שדה שאינו עריכה, ולכן מוחל תמיד, אלא אם בחירת צבע מקומית עוד בתור. */
      _applyRemoteColor(entry, color){
        if (typeof color !== 'string' || !color) return false;
        const pending = this._pending.get(String(entry.el.dataset.noteId));
        if (pending && Object.prototype.hasOwnProperty.call(pending, 'color')) return false;
        if (noteColorHex(entry.data && entry.data.color) === noteColorHex(color)) return false;
        if (entry.data) entry.data.color = color;
        entry.el.style.backgroundColor = noteColorHex(color);
        // **צבע שהגיע באמצע זריקת צבע** (``_throwPaint``) — אחרי שהבחירה המקומית כבר נשמרה ויצאה מ-``_pending``. הקנבס
        // של המכחול מכסה את הנייר בצבע שלפני הבחירה וצובע אותו בצבע שנבחר, ולכן היה מסתיר את הצבע הזה עד סוף התנועה,
        // ואז קופץ אליו. הוא יורד מיד, והצבע שהגיע נראה כמו בלי התנועה.
        this._removePaintCover(entry.el);
        this._syncDeleteConfirm(entry.el);
        return true;
      }

      /**
       * **הפיוס: מה עושים עם הפתק כמו שהשרת מחזיק אותו עכשיו.** ``source``:
       *
       * - ``'poll'`` — הדגימה, או הטעינה של פתק שהמשתמש כבר נגע בו.
       * - ``'enter-edit'`` — הרענון שיוצא בכניסה לעריכה. רק כאן מותר להחליף תיבה שבפוקוס, ורק כשלא
       *   הוקלד בה כלום מאז — העריכה רק התחילה, ושום דבר לא הולך לאיבוד.
       * - ``'conflict'`` — 409 על שמירה.
       * - ``'exit-edit'`` — יציאה מעריכה כשעדכון חיכה.
       *
       * לכל שדה עריכה (גוף, שם): **שינוי זר** הוא ערך בשרת ששונה מהבסיס ואינו שמירה שלנו שעוד לא
       * אושרה. שינוי זר בשדה שהמשתמש לא נגע בו ואינו עורך — מוחל. בשדה שהוא עורך או ששינה — **אינו
       * נוגע בו**: העדכון נשמר ב-``entry.remote``, השמירות של הפתק מוחזקות, ובפתק מופיעה התראה
       * ("עדכן" / "התעלם"). האסימון זז רק כשאין שדה כזה. מחזיר את מה שקרה, לבדיקות ולדיבאג.
       *
       * ``seq`` — מספר הקריאה שהביאה את ``server`` (``_nextReadSeq``). תשובה של קריאה שיצאה לפני הקריאה
       * שהפתק כבר נשען עליה נזרקת (``'stale'``): היא מתארת את השרת ברגע מוקדם יותר. בלי ``seq`` (התראה
       * שנשמרה, טיוטה, בדיקות) אין השוואה.
       */
      _reconcileServerNote(server, source, seq){
        if (!server || typeof server !== 'object' || typeof server.id !== 'string') return 'invalid';
        const id = server.id;
        const entry = this.notes.get(id);
        if (!entry || !entry.el) return 'absent';
        // **תקצירי השרשורים — לפני בדיקת הסדר, ובלי לשאול עליה:** יש להם סדר משלהם, סימן השינוי (``threads_revision``)
        // שרק עולה, ו-``_applyThreadSummaries`` מחיל רק תקצירים חדשים ממה שמוצג. כך גם פתק שעבר את הפיוס בטעינת הרשימה
        // (פתק שהוצג מהקאש ונגעו בו) מקבל את הבועות שלו, ולא נשאר בלעדיהן עד רענון.
        this._applyServerThreads(entry, server);
        const hasSeq = typeof seq === 'number' && Number.isFinite(seq);
        if (hasSeq && (entry.readSeq || 0) > seq) return 'stale';
        // **התשובה נקלטה גם כשהפיוס שלה ממתין** — המספר נרשם לפני ההמתנה. אחרת קריאה ישנה ממנה, שנענתה בזמן
        // ההמתנה, הייתה נחשבת: למשל מורידה פתק שהתשובה הזו מראה שהוא שייך (``_applyFetchedNote``). הפיוס שממתין
        // רץ אחר כך עם אותו מספר, ואינו נזרק בגללו (``'stale'`` רק על מספר ישן מהרשום).
        if (hasSeq) entry.readSeq = seq;
        // **הלוח של הפתק — שדה מקום ולא עריכה, ולכן מוחל תמיד**, כמו הצבע, ורק אחרי בדיקת הסדר שמעל: תשובה ישנה אינה
        // מחזירה לוח קודם. מכאן שגם דגימה, וגם התשובה של ההעברה ללוח (``_afterBoardMoveAnswer``), מעדכנות אותו בפתק שנשאר
        // במסך — פתק לוח מעל עמוד הקבצים שהועבר ממקום אחר. בלי זה הרשומה זכרה את הלוח הקודם, וההעברה הבאה השמיטה מהחלון את
        // הלוח הלא נכון.
        // ``board_id`` בתשובה הוא מחרוזת תמיד (``_as_note_response``; ריקה לפתק שאינו פתק לוח); ערך אחר הוא קלט פגום (U3).
        if (entry.data && typeof server.board_id === 'string') entry.data.board_id = server.board_id;
        // **החותמת "הוחלט בלעדיך" — מצב ולא עריכה, ולכן מוחלת תמיד**, כמו הלוח והצבע, עם המספר של הקריאה: יש לה מונה
        // משלה (``entry.stampSeq``), ופיוס בלי מספר — עדכון שנשמר ומוחל ביציאה מעריכה — אינו נוגע בה (``_applyServerStamp``).
        this._applyServerStamp(entry, server, seq);
        // לחיצה באמצע — התצוגה שתחת האצבע היא זו שההיסט של הלחיצה מחושב מולה.
        if (this._deferWhilePressed(entry, server, source, seq)) return 'deferred';
        // טיוטה מהאחסון מחכה בפתק להחלטה — התיבה מציגה את מה שהשרת מחזיק, והטיוטה נבדקת מולו מחדש. הפיוס שמתחת, שמשווה
        // את התיבה לבסיס, אינו חל: מה שבתיבה אינו של המשתמש.
        if (entry.heldDraft) return this._reconcileUnderHeldDraft(entry, server);
        const adopted = { content: false, title: false };
        const outcome = this._reconcileFields(entry, server, source, adopted);
        if (outcome !== 'notified' && (adopted.content || adopted.title)) {
          // הבסיס התיישר לשמירה שלנו שנחתה, ואין החלטה פתוחה — גם כששדה אחר הוחל באותה קריאה ממקום אחר (``'applied'``).
          // מה שבמסך נשלח מעליה (``_sendScreenOverOwnSave``).
          this._sendScreenOverOwnSave(entry);
        }
        return outcome;
      }

      /**
       * הפיוס עצמו, שדה-שדה — ראו ``_reconcileServerNote``. ``adopted`` (אופציונלי) מתמלא בשדות שבהם הבסיס התיישר לשמירה
       * שלנו שנחתה — בנפרד מהתוצאה, כי באותה קריאה שדה אחר יכול להיות שינוי ממקום אחר (``'applied'``).
       */
      _reconcileFields(entry, server, source, adopted){
        const id = server.id;
        const base = this._noteBase(entry);
        this._applyRemoteColor(entry, server.color);
        const token = typeof server.updated_at === 'string' && server.updated_at ? server.updated_at : null;
        const remoteContent = String(server.content == null ? '' : server.content);
        const remoteTitle = canonicalTitleText(String(server.title == null ? '' : server.title));
        const remote = { content: remoteContent, title: remoteTitle };
        // **שמירה שלנו שנחתה** (התשובה עליה הלכה לאיבוד, או שתיים היו באוויר): הבסיס מתיישר איתה — **אם שמירה אחת מסבירה
        // את כל השדות שמתאימים לשמירות שלנו**, ורק כשהיא יכלה לנחות (``fieldsOfLandedSend``, מול האסימון שבבסיס לפני הפיוס).
        // שמירה שהאסימון שלה כבר זז הייתה נדחית ב-409, ומבין השמירות שנשאו את האסימון שבבסיס רק אחת יכלה לנחות: הראשונה
        // שנוחתת מזיזה אותו, ושאר אלה שנשאו אותו נדחות. לכן גוף שמתאים לשמירה אחת ושם שמתאים לשמירה אחרת הם צירוף שאף
        // שמירה לא כתבה — שניהם נשארים שינוי ממקום אחר, והמשתמש מקבל התראה. עד נובמבר 2026 כל שדה הותאם בנפרד ולפי הטקסט
        // בלבד, והבסיס התיישר בשקט גם לכתיבה של מישהו אחר.
        for (const f of fieldsOfLandedSend(entry.unconfirmed, base, remote)) {
          base[f] = remote[f];
          if (adopted) adopted[f] = true;
        }
        const foreign = { content: remoteContent !== base.content, title: remoteTitle !== base.title };
        if (!foreign.content && !foreign.title) {
          // שום שדה עריכה לא השתנה ממקום אחר — רק האסימון (שמירה שלנו), או כלום.
          const moved = !!token && token !== base.updated_at;
          if (moved) this._setNoteUpdatedAt(id, token);
          if (entry.remote) this._clearRemoteNotice(entry);
          return moved ? 'adopted' : 'same';
        }
        const dirty = this._dirtyFields(entry);
        const editing = { content: entry.editing === true, title: entry.titleEditing === true };
        const blocked = (f) => foreign[f] && (dirty[f] || (editing[f] && source !== 'enter-edit'));
        const apply = { content: foreign.content && !blocked('content'), title: foreign.title && !blocked('title') };
        if (apply.content || apply.title) {
          this._applyRemoteFields(entry, server, apply, { keepCaret: source === 'enter-edit' });
        }
        if (blocked('content') || blocked('title')) {
          this._showRemoteNotice(entry, server);
          return 'notified';
        }
        if (token) this._setNoteUpdatedAt(id, token);
        this._clearRemoteNotice(entry);
        this._afterRemoteApplied();
        return 'applied';
      }

      /**
       * עדכון מהשרת שמגיע **בזמן שהאצבע על הפתק** ממתין עד שהיא עוזבת, ועוד ``PRESS_SETTLE_MS``.
       *
       * ``_enterEditFromView`` לוקח את ההיסט מ-``data-charOffset`` של השורה שנלחצה, והוא נכון רק מול
       * התצוגה שעליה נלחץ. עדכון שבונה את התצוגה מחדש בין ``pointerdown`` ל-``click`` משאיר את הלחיצה
       * על צומת שכבר אינו בתצוגה — וההיסט שלו שייך לטקסט אחר. אחרי ההמתנה העדכון עובר את הפיוס כרגיל,
       * ואם הלחיצה נכנסה לעריכה — הוא פוגש פתק בעריכה.
       */
      _deferWhilePressed(entry, server, source, seq){
        if (!entry.pressed) return false;
        entry.deferredRemote = { server, source, seq };
        return true;
      }

      /**
       * לחיצה על הפתק התחילה — עדכון מהשרת יחכה עד שהיא נגמרת (``_deferWhilePressed``).
       *
       * **השחרור נשמע על החלון, ורק לאורך הלחיצה:** האצבע יכולה לעזוב מחוץ לפתק, ולכן ``pointerup`` /
       * ``pointercancel`` על ``window``; המאזין נרשם כאן ומסיר את עצמו בשחרור. מאזין קבוע שנרשם
       * באתחול היה נרשם רק אחרי שהרשימה מהשרת מגיעה (``_init`` ממתין לה), ופתק מהקאש שנלחץ קודם היה
       * נשאר "לחוץ" — כל עדכון אליו היה מחכה ללחיצה הבאה (נמדד, ``test_a_note_opened_for_editing_from_the_cache_*``);
       * ורישום לפני הטעינה היה רושם מאזינים גם במנהל שבוטל באמצעה.
       */
      _trackPress(el){
        const entry = this._getEntry(el);
        if (!entry || entry.pressed) return;
        entry.pressed = true;
        const release = () => {
          window.removeEventListener('pointerup', release, true);
          window.removeEventListener('pointercancel', release, true);
          this._releasePress(entry);
        };
        window.addEventListener('pointerup', release, true);
        window.addEventListener('pointercancel', release, true);
      }

      /** נקרא כשהאצבע עוזבת את הפתק. */
      _releasePress(entry){
        if (!entry || !entry.pressed) return;
        entry.pressed = false;
        if (!entry.deferredRemote) return;
        clearTimeout(entry.pressTimer);
        entry.pressTimer = setTimeout(() => {
          entry.pressTimer = null;
          const deferred = entry.deferredRemote;
          entry.deferredRemote = null;
          if (!deferred || entry.pressed || this._destroyed || this.notes.get(String(entry.el.dataset.noteId)) !== entry) return;
          // הלחיצה נכנסה לעריכה, והרענון של הכניסה כבר בדרך — הוא מביא מצב טרי יותר, ויחליף בלי התראה
          // כשלא הוקלד כלום. הפיוס של העדכון הישן לפניו היה מציג התראה לרגע, רק כדי שהרענון ימחק אותה.
          if (entry.refreshing) return;
          // ואם הרענון כבר **הסתיים** — הקריאה שלו יצאה אחרי הדגימה שחיכתה, ולכן הפיוס זורק את מה שחיכה
          // (``'stale'``, לפי ``seq``). בלי זה העדכון הישן היה מוחל מעל הגרסה שהרענון הביא.
          this._reconcileServerNote(deferred.server, deferred.source, deferred.seq);
        }, PRESS_SETTLE_MS);
      }

      // ── ההתראה "יש עדכון חדש לפתק" ──────────────────────────────────
      //
      // עדכון מהשרת לפתק שהמשתמש עורך, או ששינה ועוד לא נשמר, **אינו מחליף את מה שבמסך**. ההתראה יושבת
      // בתוך הפתק, מתחת לכותרת, עם שתי בחירות (הכרעת המשתמש):
      //
      // - **"עדכן"** — הגרסה מהשרת נכנסת. מה שהוקלד מאז הבסיס נשמר כצעד אחד בכפתור הביטול ↶.
      // - **"התעלם"** — הגרסה שבמסך מנצחת: השינויים שהמשתמש עשה (ויעשה) נשמרים מעל העדכון. בחירה
      //   מפורשת, ורק על הגרסה שבהתראה — עדכון חדש יותר מעלה התראה חדשה.
      //
      // בזמן שההתראה פתוחה השמירות של הפתק מוחזקות (``_isSaveHeld``), כדי ששום דבר לא ייכתב מעל העדכון
      // לפני שהמשתמש בחר. יציאה מעריכה בלי שינוי טוענת את העדכון לבד (``_afterEditExit``) — אין מה
      // לאבד. וסגירת הלשונית כשיש שינוי מוחזק מבקשת אישור (``_setupLifecycleGuards``).

      _showRemoteNotice(entry, server){
        entry.remote = server;
        // **"יש עדכון חדש" בפתק שמחכה בהודעה "אין חיבור לשרת"** — השרת ענה, והפתק לא יישמר עד שהמשתמש בוחר (``_isSaveHeld``).
        // ההודעה יורדת בלי "הפתק נשמר" (הכרעת המשתמש). כאן ולא רק ב-``_resolveSaveConflict``, כי ההתראה יכולה לעלות גם בפיוס
        // שנדחה עד שהאצבע עזבה את הפתק (``_deferWhilePressed``).
        this._offlineSaveAnswered(entry.el && entry.el.dataset ? entry.el.dataset.noteId : '', 'rejected');
        const el = entry.el;
        let bar = el.querySelector('.sticky-note-remote');
        if (!bar) {
          bar = createEl('div', 'sticky-note-remote', { role: 'group', 'aria-label': 'עדכון לפתק' });
          const text = createEl('span', 'sticky-note-remote-text', { role: 'status', 'aria-live': 'polite' });
          const update = createEl('button', 'sticky-note-remote-btn sticky-note-remote-update', { type: 'button' });
          update.textContent = 'עדכן';
          const ignore = createEl('button', 'sticky-note-remote-btn sticky-note-remote-ignore', { type: 'button' });
          // **הפוקוס נשאר בתיבה.** לחיצה על כפתור מעבירה פוקוס (ברירת המחדל של ``mousedown``), וה-``blur``
          // של העריכה היה טוען את העדכון לבד (``_afterEditExit``) — לפני שהמשתמש בחר "התעלם". אותו
          // מנגנון של העיפרון בשורת השם.
          [update, ignore].forEach((btn) => {
            btn.addEventListener('mousedown', (ev) => { ev.preventDefault(); ev.stopPropagation(); });
            btn.addEventListener('touchstart', (ev) => { ev.stopPropagation(); }, { passive: true });
          });
          update.addEventListener('click', (ev) => { ev.preventDefault(); ev.stopPropagation(); this._acceptRemote(el); });
          ignore.addEventListener('click', (ev) => { ev.preventDefault(); ev.stopPropagation(); this._ignoreRemote(el); });
          bar.appendChild(text);
          bar.appendChild(update);
          bar.appendChild(ignore);
          const header = el.querySelector('.sticky-note-header');
          if (header && header.nextSibling) el.insertBefore(bar, header.nextSibling);
          else el.appendChild(bar);
          el.classList.add('has-remote-update');
        }
        this._syncRemoteNotice(el);
        // מכאן הבחירה ממתינה, והטקסט שבמסך נשמר בדפדפן עד שהיא נעשית — גם אם הלשונית תיסגר.
        this._syncHeldDraft(entry);
      }

      /** הטקסט של ההתראה — לפי האם יש שינויים מקומיים שהעדכון יחליף. */
      _syncRemoteNotice(el){
        const entry = this._getEntry(el);
        const bar = el.querySelector('.sticky-note-remote');
        if (!entry || !entry.remote || !bar) return;
        const dirty = this._dirtyFields(entry);
        const changed = dirty.content || dirty.title;
        const text = bar.querySelector('.sticky-note-remote-text');
        const ignore = bar.querySelector('.sticky-note-remote-ignore');
        if (text) {
          // **``↶`` מחזיר רק טקסט** — מחסנית הביטול היא של התוכן (``_acceptRemote`` שומר בה את מה שהוקלד), ושם
          // שהשתנה מוחלף בלי דרך חזרה. ההתראה מבטיחה רק את מה שקורה.
          let message = 'יש עדכון חדש לפתק.';
          if (dirty.content && dirty.title) {
            message = 'יש עדכון חדש לפתק. עדכון יחליף את מה ששינית עכשיו — את הטקסט אפשר להחזיר עם ↶, את השם לא.';
          } else if (dirty.content) {
            message = 'יש עדכון חדש לפתק. עדכון יחליף את מה ששינית עכשיו (אפשר להחזיר עם ↶).';
          } else if (dirty.title) {
            message = 'יש עדכון חדש לפתק. עדכון יחליף את השם ששינית עכשיו.';
          }
          text.textContent = message;
        }
        if (ignore) {
          ignore.textContent = 'התעלם';
          ignore.title = changed ? 'השינויים שלי יישמרו מעל העדכון' : 'להמשיך עם הגרסה שבמסך';
        }
      }

      _clearRemoteNotice(entry){
        const hadDecision = !!entry.remote;
        entry.remote = null;
        const el = entry.el;
        const bar = el.querySelector('.sticky-note-remote');
        if (bar && bar.remove) bar.remove();
        el.classList.remove('has-remote-update');
        // הבחירה שחיכתה כאן נעשתה (או שכבר אין על מה להחליט) — הטיוטה יוצאת מהמאגר, ולא תוצג שוב בטעינה הבאה.
        // רק כשבאמת חיכתה בחירה בפתק הזה: עדכון שהוחל על פתק נקי בלשונית אחרת אינו נוגע בטיוטה של הלשונית
        // שבה המשתמש הקליד.
        if (hadDecision) this._removeHeldDraft(entry);
        // השמירות שהוחזקו ממשיכות — עכשיו עם האסימון שהתיישר.
        const id = String(el.dataset.noteId);
        if (this._pending.has(id)) {
          this._saveDebounced();
          this._ensureBackgroundAutoFlush();
        }
      }

      /** "עדכן": הגרסה מהשרת נכנסת, ומה שהוקלד נשמר כצעד אחד בביטול. */
      _acceptRemote(el){
        const entry = this._getEntry(el);
        const server = entry && entry.remote;
        if (!server) return;
        const dirty = this._dirtyFields(entry);
        const local = this._localFields(entry);
        this._applyRemoteFields(entry, server, { content: true, title: true }, {
          keepCaret: true,
          undoStep: dirty.content ? local.content : undefined,
        });
        if (typeof server.updated_at === 'string' && server.updated_at) this._setNoteUpdatedAt(String(server.id), server.updated_at);
        this._clearRemoteNotice(entry);
        this._afterRemoteApplied();
      }

      /**
       * "התעלם": הגרסה שבמסך מנצחת. הבסיס עובר לגרסה שבהתראה — אסימון כולל — כדי שהשמירה הבאה לא
       * תידחה עליה שוב, ומה שהמשתמש שינה נשלח. בלי שינוי מקומי לא נשלח כלום עכשיו: אין "שלי" לשמור,
       * וההקלדה הבאה היא שתישמר מעל העדכון.
       */
      _ignoreRemote(el){
        const entry = this._getEntry(el);
        const server = entry && entry.remote;
        if (!server) return;
        const dirty = this._dirtyFields(entry);
        const local = this._localFields(entry);
        const base = this._noteBase(entry);
        base.content = String(server.content == null ? '' : server.content);
        base.title = canonicalTitleText(String(server.title == null ? '' : server.title));
        if (typeof server.updated_at === 'string' && server.updated_at) this._setNoteUpdatedAt(String(server.id), server.updated_at);
        const id = String(el.dataset.noteId);
        const pending = this._pending.get(id) || {};
        const fragment = {};
        if (dirty.content && !Object.prototype.hasOwnProperty.call(pending, 'content')) fragment.content = local.content;
        if (dirty.title && !Object.prototype.hasOwnProperty.call(pending, 'title')) {
          const titleInput = el.querySelector('.sticky-note-title');
          fragment.title = titleInput ? titleInput.value : local.title;
        }
        this._clearRemoteNotice(entry);
        if (Object.keys(fragment).length) this._queueSave(el, fragment);
      }

      /** יציאה מעריכה: עדכון שחיכה נטען לבד כשאין שינוי מקומי שהוא יחליף. */
      _afterEditExit(el){
        const entry = this._getEntry(el);
        if (!entry || !entry.remote) return;
        this._reconcileServerNote(entry.remote, 'exit-edit');
      }

      /**
       * **האם סגירה עכשיו הייתה מאבדת שינוי** — השמירה בסגירה (``_flushPendingKeepalive``) אינה שולחת אותו,
       * או ששולחת אותו בבקשה שלא תמשיך אחרי שהעמוד נסגר:
       *
       * - פתק מוחזק (``_isSaveHeld``: עדכון שמחכה להחלטה, **או 409 שנבדק עכשיו**) עם שינוי מקומי — שדה עריכה
       *   ששונה מהבסיס, או כל מטען בתור (גם הזזה או צבע, שאינם שדות עריכה);
       * - פתק שיש לו מטען בתור **מאחורי שמירה שבאוויר** — שמירה אחת בכל רגע לכל פתק, ולכן המטען מחכה לתשובה
       *   שהעמוד הנסגר לא יקבל. השאלה של הדפדפן משאירה את העמוד חי, והתשובה מגיעה בזמן שהיא פתוחה;
       * - פתק ש**השמירה שבאוויר שלו אינה ``keepalive``** (``_inFlightWithoutKeepalive``) — הגוף לא נכנס במכסה
       *   (``sendSaveRequest``), והבקשה נקטעת עם העמוד. מאותה סיבה: השאלה משאירה את העמוד חי עד שהיא נחתת.
       *
       * פתק שהשמירה שלו יצאה בסגירה עצמה עם ``keepalive`` אינו כאן: היא ממשיכה גם אחרי שהעמוד נסגר.
       */
      _hasHeldLocalEdits(){
        for (const [id, entry] of this.notes.entries()) {
          if (!entry) continue;
          const key = String(id);
          if (this._isSaveHeld(key)) {
            if (this._pending.has(key)) return true;
            // טיוטה מהאחסון שמחכה להחלטה נשארת באחסון, והתיבה אינה של המשתמש — סגירה אינה מאבדת ממנה כלום.
            if (entry.heldDraft) continue;
            const dirty = this._dirtyFields(entry);
            if (dirty.content || dirty.title) return true;
          } else if (this._pending.has(key) && this._inFlight.has(key)) {
            return true;
          } else if (this._inFlightWithoutKeepalive(key)) {
            return true;
          }
        }
        return false;
      }

      /** האם לפתק יש שמירה באוויר בבקשה שאינה ``keepalive`` — כלומר שתיקטע אם העמוד ייסגר. ראו ``sendSaveRequest``. */
      _inFlightWithoutKeepalive(id){
        const record = this._inFlight && this._inFlight.get(String(id));
        return !!(record && record.flight && record.flight.keepalive === false);
      }

      /**
       * **האם השמירה שבאוויר נושאת את הטקסט שבמסך, ותמשיך אחרי סגירה** — ``keepalive``, וכל שדה עריכה שהשרת לא אישר
       * (``_dirtyFields``) נמצא בה באותו ערך. שמירה של מיקום או גודל בלבד, או של טקסט שהשתנה מאז, אינה נושאת אותו:
       * למשל הזזה של פתק שהשמירה הקודמת שלו נדחתה — הטקסט רק במסך, והשמירה שבאוויר היא של המיקום.
       */
      _inFlightCarriesLocalText(id){
        const key = String(id);
        const record = this._inFlight && this._inFlight.get(key);
        if (!record || !record.flight || record.flight.keepalive !== true) return false;
        const entry = this.notes.get(key);
        if (!entry) return false;
        const sent = (record.data && typeof record.data === 'object') ? record.data : {};
        const has = (field) => Object.prototype.hasOwnProperty.call(sent, field);
        const local = this._localFields(entry);
        const dirty = this._dirtyFields(entry);
        if (dirty.content && !(has('content')
            && asTextareaValue(String(sent.content == null ? '' : sent.content)) === asTextareaValue(local.content))) return false;
        if (dirty.title && !(has('title') && canonicalTitleText(String(sent.title == null ? '' : sent.title)) === local.title)) return false;
        return true;
      }

      /**
       * **האם שמירה שלנו שעוד לא אושרה, ששונה ממה שבמסך, עוד יכולה לנחות** (``entry.unconfirmed``). אם כן, השרת עלול
       * להחזיק אותה ולא את מה שבמסך — למשל שמירה שנכשלה ברשת (אולי השרת כתב, ואולי עוד יכתוב), ואחריה המשתמש החזיר את
       * הטקסט למה שהיה. **"יכולה לנחות" לפי האסימון** — ``sendCouldLand``, ההגדרה שגם הפיוס משתמש בה: האסימון שהיא נשאה
       * הוא של הבסיס עכשיו, או שהיא יצאה בלי אסימון. נצפתה כתיבה שהזיזה אותו (אישור, פיוס שיישר אליו, "עדכן" או
       * "התעלם") — היא כבר תידחה. **ובגבול זמן:** שמירה שיצאה לפני יותר מ-``HELD_DRAFT_MAX_AGE_MS`` אינה נחשבת, אחרת
       * שמירה שלא נחתה לעולם הייתה מחזיקה טיוטה לתמיד בפתק שאיש לא עורך. ההשוואה למסך כמו ב-``_inFlightCarriesLocalText``.
       */
      _unconfirmedMayLand(entry){
        const own = (entry && entry.unconfirmed) || [];
        if (!own.length) return false;
        return sendMayStillLand(own, this._noteBase(entry).updated_at, this._localFields(entry));
      }

      /**
       * **הטקסט שלא ישרוד את סגירת העמוד נשמר כטיוטה בדפדפן** — כשהלשונית מוסתרת או נסגרת
       * (``_setupLifecycleGuards``), אחרי שמה שבתור כבר נשלח. זה החצי של הטאבלט: שם סגירת לשונית אינה מציגה את
       * שאלת ``beforeunload`` (``_hasHeldLocalEdits``), וזו ההגנה היחידה.
       *
       * **מה נכתב:** כל פתק שבמסך שלו טקסט שהשרת לא אישר (``_dirtyFields``), חוץ מפתק שהטקסט שלו כבר בדרך —
       * בלי מטען בתור, ושמירה באוויר עם ``keepalive`` שנושאת אותו (``_inFlightCarriesLocalText``). כלומר: שמירה
       * שבאוויר בבקשה רגילה (גוף שלא נכנס במכסה), שמירה באוויר של משהו אחר (מיקום, טקסט קודם), ושמירה שנכשלה או
       * נדחתה. **ופתק שיש לו מטען בתור נכתב תמיד, גם כשמה שבמסך שווה לבסיס:** השמירה שבאוויר עוד עשויה לנחות,
       * ואז השרת יחזיק אותה ולא את מה שבמסך — למשל כשהמשתמש החזיר את הטקסט למה שהיה בזמן שהשמירה הייתה באוויר. זה
       * עובד בטעינה הבאה כי הטיוטה זוכרת את השמירות שבאוויר (``unconfirmedSnapshots``). פתק שעדכון מהשרת מחכה בו
       * להחלטה אינו כאן: ``_syncHeldDraft`` כבר כתב את הטיוטה שלו. **וגם לא פתק שטיוטה מהאחסון מחכה בו להחלטה**
       * (``entry.heldDraft``): התיבה שלו מציגה את מה שהשרת מחזיק ואינה מקור לטיוטה, והטיוטה שמחכה נשארת כמו שהיא.
       *
       * **"בדרך" אינו חל בשלושה מצבים, והטיוטה נכתבת גם כשהטקסט יוצא ב-``keepalive``:**
       *
       * - **כבר יש לפתק טיוטת סגירה מהסתרה קודמת** (``entry.closeDraft``) — היא נכתבת מחדש. אחרת היא נשארת עם טקסט
       *   ישן, ובלי השמירה שיוצאת עכשיו ברשימת השמירות שבאוויר. אם השמירה נוחתת אחרי שהעמוד נסגר, הטעינה הבאה מציגה
       *   את הטקסט הישן כטיוטה, מול הטקסט החדש של המשתמש עצמו — כאילו הפתק השתנה ממקום אחר. זה קורה
       *   כששום אישור (``_onSaveConfirmed``) לא עדכן את הטיוטה מאז שהטקסט שבמסך הוקלד: השמירות נכשלו בזמן שהלשונית
       *   חזרה, או שהמשתמש הקליד אחרי האישור האחרון והסתיר את הלשונית לפני שהשמירה הבאה יצאה.
       * - **השמירה האחרונה של הפתק נכשלה** (``_hasSaveFailed``, הסימון שהמשתמש רואה על הפתק). בלי רשת גם בקשת
       *   ``keepalive`` תיכשל אחרי שהעמוד נסגר, ובלי טיוטה הטקסט לא נמצא בשום מקום.
       * - **שמירה קודמת עוד יכולה לנחות** (``_unconfirmedMayLand``, החריג שמתואר למטה). אם היא נוחתת קודם, האסימון זז,
       *   ומה שיוצא עכשיו — עם האסימון של הבסיס — נדחה ב-409 אחרי שהעמוד נסגר. זה קורה גם כשהסימון של הכשל כבר נוקה,
       *   באישור שלא הזיז את האסימון. עד נובמבר 2026 לא נכתבה כאן טיוטה, והטעינה הבאה הציגה את השמירה הקודמת.
       *
       * **ופתק שאין במסך שלו כלום שהשרת לא אישר, ויש לו טיוטת סגירה מהסתרה קודמת — הטיוטה יוצאת.** היא מחזיקה טקסט
       * שהמשתמש כבר שינה, למשל מחק, והטעינה הבאה הייתה מציעה לשמור אותו שוב. **החריג:**
       * שמירה שלו שעוד לא אושרה, ששונה ממה שבמסך, עוד יכולה לנחות (``_unconfirmedMayLand`` — היא נשאה את האסימון
       * שבבסיס עכשיו, ויצאה בתוך תוחלת החיים של טיוטה) — למשל שמירה שנכשלה ברשת לפני שהמשתמש מחק, או כזו שנשארה בזיכרון
       * אחרי אישור שלא הזיז את האסימון. אז נכתבת טיוטה עם מה שבמסך, גם בלי טיוטה קודמת: אם היא תנחת
       * אחרי שהעמוד נסגר, הטעינה הבאה תזהה אותה כשלנו, ותציע לשמור מעליה את מה שבטיוטה. התנאי נשען על האסימון ולא על כך שהשמירה
       * האחרונה נכשלה: אחרי אישור שלא הזיז את האסימון הסימון של הכשל כבר נוקה, והשמירה ההיא עדיין יכולה לנחות. ושמירות
       * שאינן יכולות לנחות — למשל אחרי בחירה בהתראה שהזיזה את האסימון — אינן כותבות טיוטה:
       * טיוטה כזו הייתה מיותרת בכל סגירה, והייתה מסתירה בטעינה הבאה טיוטה אמיתית של לשונית אחרת (נמדד,
       * ``test_drafts_written_in_the_same_millisecond_are_ordered_reliably``).
       *
       * **הטיוטה אולי כבר מיותרת בטעינה הבאה** — אם השמירה נחתה לפני שהעמוד נסגר. זה מטופל בטעינה עצמה: טיוטה
       * שהשרת כבר מחזיק את מה שבה יוצאת מהאחסון בלי רצועה (``_restoreHeldDraft``). ובעמוד שנשאר חי, הטיוטה מתעדכנת או
       * יוצאת כשהשמירה מאושרת (``_onSaveConfirmed``) — טיוטה שנשארת אחרי שהטקסט נשמר הייתה מוצגת בטעינה הבאה מול
       * גרסה חדשה יותר, עם טקסט ישן.
       *
       * כתיבה שנכשלת כאן (אחסון מלא) משאירה טיוטה קודמת, אם יש: השמירה שבאוויר אולי לא תנחת, ואז הטיוטה הקודמת
       * היא הטקסט היחיד שנשאר מהעבודה. אחרי אישור המצב שונה, והטיוטה יוצאת — ראו ``_onSaveConfirmed``.
       */
      _persistDraftsThatWontSurviveClose(){
        for (const [id, entry] of this.notes.entries()) {
          if (!entry || !entry.el || entry.serverGone || !isSavedNoteId(id)) continue;
          // פתק שטיוטה מהאחסון מחכה בו להחלטה (``entry.heldDraft``): התיבה שלו אינה מקור לטיוטה, והטיוטה שמחכה נשארת
          // כמו שהיא — הסתרה, סגירה וניווט אינם מחליפים אותה במה שבתיבה.
          if (entry.remote || entry.heldDraft) continue;
          const key = String(id);
          if (!this._pending.has(key)) {
            const dirty = this._dirtyFields(entry);
            // שמירה קודמת ששונה ממה שבמסך ועוד יכולה לנחות — ראו החריג בתיעוד שמעל.
            const earlier = this._unconfirmedMayLand(entry);
            if (!dirty.content && !dirty.title && !earlier) {
              if (entry.closeDraft) this._removeHeldDraft(entry);
              continue;
            }
            // "בדרך" רק כששום שמירה קודמת אינה יכולה לנחות לפניה: שמירה כזו מזיזה את האסימון, ומה שיוצא עכשיו, עם
            // האסימון של הבסיס, נדחה ב-409 אחרי שהעמוד נסגר.
            if (this._inFlightCarriesLocalText(key) && !entry.closeDraft && !this._hasSaveFailed(key) && !earlier) continue;
          }
          if (this._writeHeldDraft(entry)) entry.closeDraft = true;
        }
      }

      /**
       * **רענון בכניסה לעריכה.** הכניסה עצמה מיידית — במגע על תיבה של פתק רגיל אין ממה לעכב אותה,
       * והפוקוס כבר בתיבה — והפתק נמשך ברקע. כשהתשובה מגיעה והמשתמש עוד לא שינה כלום, התוכן מתחלף
       * והסמן נשאר על אותו טקסט (``'enter-edit'`` ב-``_reconcileServerNote``); כשכבר שינה — התראה.
       *
       * **לא כשיש שמירה בתור או באוויר:** אז המקומי חדש יותר ממה שהשרת יודע, ואין מה להחליף. אם בכל
       * זאת השתנה משהו בשרת, השמירה תקבל 409 וההכרעה תגיע משם (``_resolveSaveConflict``). ורענון
       * שנכשל או מתעכב אינו חוסם כלום: נשאר מה שבמסך, הכשל נרשם בקונסול, וה-409 עדיין מגן על השמירה.
       */
      _refreshBeforeEdit(el){
        const id = el && el.dataset ? String(el.dataset.noteId || '') : '';
        const entry = this._getEntry(el);
        if (!entry || !isSavedNoteId(id) || entry.refreshing) return;
        // טיוטה שהוצגה מול הקאש ועוד לא נבדקה מול השרת — הרענון הוא קריאה טרייה, והוא מה שמכריע עליה (כמו הדגימה).
        // בלעדיה, מה שבתור או מוחזק חדש יותר ממה שהשרת יודע, ואין מה להחליף.
        const draftUnchecked = !!(entry.heldDraft && !entry.heldDraft.fresh);
        if (!draftUnchecked && (this._hasUnsentEdits(id) || this._isSaveHeld(id))) return;
        entry.refreshing = (async () => {
          try {
            const res = await this._fetchServerNote(id);
            if (this._destroyed || this.notes.get(id) !== entry) return;
            if (res.ok) {
              this._reconcileServerNote(res.note, 'enter-edit', res.seq);
            } else if (res.status === 404 || res.status === 401) {
              // נמחק או שהסשן נגמר — הדגימה מטפלת בשניהם (הורדה מהמסך / עצירה); כאן אין מה להחליף. אבל 404 הוא
              // ראיה ישירה שהפתק נמחק, ולכן טיוטה שמחכה בו להחלטה כבר אינה יכולה להישמר (``_markHeldDraftGone``).
              console.warn('sticky note: refresh before edit found no note', id, res.status);
              if (res.status === 404 && entry.heldDraft) this._markHeldDraftGone(entry);
            } else {
              console.warn('sticky note: refresh before edit failed — editing what is on screen', id, res.status);
            }
          } finally {
            entry.refreshing = null;
          }
        })();
      }

      // ── הדגימה: עדכון בזמן אמת ──────────────────────────────────────

      /** מפעיל את הדגימה של המשטח. פעם אחת, אחרי שהטעינה הראשונה קבעה מה במסך (הבסיס של ההשוואה). */
      _startLivePoll(){
        if (this._livePoll || this._destroyed) return;
        const VP = (typeof window !== 'undefined') ? window.VisiblePoll : null;
        if (!VP || typeof VP.create !== 'function') {
          // היעדר יכולת קבוע לכל חיי העמוד (תבנית שלא טענה את ``utils/visible-poll.js``) — לא כשל.
          console.warn('sticky notes: utils/visible-poll.js is not loaded — no live updates on this page');
          return;
        }
        this._livePoll = VP.create({
          name: 'sticky-notes',
          minMs: LIVE_POLL_MS,
          maxMs: LIVE_POLL_MAX_MS,
          fetchTimeoutMs: LIVE_POLL_TIMEOUT_MS,
          visibilityFloorMs: LIVE_POLL_RETURN_FLOOR_MS,
          windowFocus: true,
          run: (ctx) => this._livePollRun(ctx),
        });
        this._livePoll.start();
      }

      /** סבב אחד: דגימה, ואז החלה של מה שהשתנה. ראו ``VisiblePoll`` לחוזה של ``ctx``. */
      async _livePollRun(ctx){
        if (this.overlayMode) return this._livePollOverlay(ctx);
        // **המספר של הקריאה — כשהיא יוצאת** (``_nextReadSeq``): החותמת מוחלת מהדגימה בלי קריאה נוספת של הפתק, ותשובה של
        // כיבוי או "נראתה" שנענתה אחרי שהדגימה יצאה חדשה ממנה (``_applyServerStamp``).
        const seq = this._nextReadSeq();
        const res = await fetch(`${this._scopeUrl}?versions=1`, ctx.fetchOptions());
        if (!ctx.isCurrent()) return ctx.stale();
        if (res.status === 429) return ctx.rateLimited(res, LIVE_POLL_RATE_LIMIT_MS);
        if (res.status === 401) return ctx.sessionEnded();
        if (!res.ok) return ctx.fail(res.status);
        const body = await res.json();
        if (!ctx.isCurrent()) return ctx.stale();
        // גוף שאינו דגימה — "לא ידוע", לא "אין פתקים". רשימה ריקה **כן** אומרת אין (U3).
        if (!body || typeof body !== 'object' || body.ok !== true || !Array.isArray(body.notes)) return ctx.fail('bad body');
        ctx.succeeded();
        // **ההחלה אינה הבקשה.** באג כאן אינו "השרת לא ענה", ולכן נתפס כאן, נרשם כשגיאה בשם שלו, והדגימה
        // ממשיכה בקצב הרגיל — ולא נכנסת ל-backoff בשם של תקלת רשת (R10).
        try {
          await this._applyVersions(body.notes, ctx, seq);
        } catch (e) {
          console.error('[sticky-notes] applying server changes failed', e);
        }
        return LIVE_POLL_MS;
      }

      /**
       * מה שהדגימה מצאה, מול מה שבמסך. **שלושה סוגי הבדל:** פתק שהאסימון או הצבע שלו שונים — נמשך
       * ועובר את הפיוס; פתק שאין במסך — נמשך, ונכנס רק אם הוא באמת שייך למשטח; ופתק שבמסך ואינו
       * בדגימה — **נבדק ישירות לפני שהוא יורד**.
       *
       * הירידה היא מחיקה בעותק, ולכן היא נשענת על שלוש הגנות (``one-way-sync-orphans``): דגימה שלא
       * הכירה אף פתק מהמסך אינה מורידה כלום ומשאירה אזהרה (קריאה ריקה או של מקום אחר); כל פתק נבדק
       * לבד, והוא יורד רק על ראיה — 404, או שדות שאומרים שעזב (``_noteBelongsHere``) — ולא כי לא הופיע
       * ברשימה; ופתק שהמשתמש באמצע עבודה עליו (עריכה, שינוי שלא נשמר, שמירה בדרך) אינו יורד.
       */
      async _applyVersions(rows, ctx, seq){
        const remote = new Map();
        for (const row of rows) {
          if (!row || typeof row !== 'object' || typeof row.id !== 'string' || !isSavedNoteId(row.id)) continue;
          remote.set(row.id, {
            updated_at: typeof row.updated_at === 'string' ? row.updated_at : null,
            color: typeof row.color === 'string' ? row.color : null,
            // השורה עצמה — ``_applyServerStamp`` קורא ממנה את החותמת, ומבחין בין "אין חותמת" לבין שדה שלא הגיע.
            row,
          });
        }
        const toFetch = [];
        const missing = [];
        let overlap = 0;
        let localSaved = 0;
        for (const [id, entry] of this.notes.entries()) {
          if (!isSavedNoteId(id) || !entry || !entry.el) continue;
          localSaved += 1;
          const row = remote.get(id);
          // פתק שטיוטה מחכה בו להחלטה ואינו ברשימה — נבדק ישירות, גם כשהדגימה אינה מכירה אף פתק מהמסך: זו קריאה של פתק
          // אחד, והכרעה רק על ראיה ממנו (404, או השדות שלו — ``_applyFetchedNote``), ולא הורדה על סמך הרשימה.
          // בלעדיה פתק כזה שנמחק, כשהיה היחיד במשטח, נשאר עם "שמור טיוטה" שאין לו לאן לשמור. **וכך גם פתק שהשרת כבר
          // אישר שעזב** (``entry.leftOnServer`` — העברה לארכיון או הסרה מעמוד הקבצים, שהוא נשאר אחריהן בגלל עבודה שלא
          // נשמרה): בלוח שבו הוא היה היחיד הדגימה חוזרת ריקה, ובלי הקריאה הזו הוא היה נשאר במסך עד רענון.
          if (!row) { if (entry.heldDraft || entry.leftOnServer) toFetch.push(id); else missing.push(id); continue; }
          overlap += 1;
          // **החותמת "הוחלט בלעדיך" — מהדגימה עצמה, ובכל פתק**, גם כשטיוטה מחכה בו או שמירה בדרך: היא אינה עריכה ואינה
          // מזיזה את ``updated_at``, ולכן בלי זה חותמת שסוכן הדליק לא הייתה מופיעה עד רענון.
          this._applyServerStamp(entry, row.row, seq);
          // **פתק שטיוטה מחכה בו להחלטה מתעדכן כמו פתק שלא נגעו בו** — התיבה שלו מציגה את מה שהשרת מחזיק, ואין בה טקסט
          // מקומי שעדכון היה מחליף. וטיוטה שהוצגה מול הקאש ועוד לא נבדקה מול השרת נמשכת תמיד: הקריאה הטרייה מכריעה עליה.
          if (entry.heldDraft) {
            if (!entry.heldDraft.fresh || row.updated_at !== this._noteBase(entry).updated_at) toFetch.push(id);
            continue;
          }
          // שמירה בתור או באוויר, או הכרעה שבדרך: המקומי חדש יותר, וה-409 יכריע אם צריך.
          if (this._hasUnsentEdits(id) || this._isSaveHeld(id)) continue;
          const base = this._noteBase(entry);
          if (row.updated_at !== base.updated_at) { toFetch.push(id); continue; }
          if (row.color && noteColorHex(row.color) !== noteColorHex(entry.data && entry.data.color)) {
            if (this._applyRemoteColor(entry, row.color)) this._afterRemoteApplied();
          }
        }
        for (const id of remote.keys()) {
          if (!this.notes.has(id)) toFetch.push(id);
        }
        // דגימה שלא מכירה אף פתק ממה שבמסך — ריקה, חלקית או של מקום אחר — אינה ראיה שהם עזבו.
        const trustMissing = !(localSaved > 0 && overlap === 0);
        if (!trustMissing && missing.length) {
          console.warn(`[sticky-notes] the poll knows none of the ${missing.length} notes on screen — not removing any`);
        }
        const queue = toFetch.concat(trustMissing ? missing : []).slice(0, LIVE_POLL_MAX_FETCHES);
        for (const id of queue) {
          if (!ctx.isCurrent()) return;
          const res = await this._fetchServerNote(id);
          if (!ctx.isCurrent()) return;
          this._applyFetchedNote(id, res);
        }
        // **השרשורים — אחרי המשיכות:** פתק שנמשך כבר הביא איתו את התקצירים שלו (``_applyServerThreads``), ורק מה שעוד
        // מאחור מתרענן כאן.
        this._applyThreadsFromPoll(remote);
      }

      /**
       * **השרשורים מהדגימה.** תגובה של סוכן אינה מזיזה את ``updated_at`` של הפתק, ולכן הדגימה נושאת לכל פתק את סימן
       * השינוי של השרשורים שלו (``threads_revision``, שבשרת רק עולה). פתק שהסימן שלו גדול ממה שהבועות שלו משקפות
       * (``st.revision``), או שהן עוד לא משקפות שום סימן, מרענן את התקצירים — כעדכון מבחוץ, ולכן גם הקפיצה והטעינה השקטה
       * של חלונית פתוחה. **שורה בלי סימן אינה "אין שינוי"** — דגימה שבה השרת לא הצליח לקרוא את השרשורים
       * (``threads_unavailable``) אינה נושאת אותו, ואז אין כאן כלום: מה שמוצג נשאר, והדגימה הבאה תנסה שוב. פתק שהבועות
       * שלו עדכניות פורע חוב של החלונית הפתוחה שלו, אם נשאר כזה — טעינה שקטה שנכשלה (``_drainThreadReload``). ``remote`` —
       * המפה שבנה ``_applyVersions``. מחזיר את המזהים שמרעננים (לבדיקות).
       */
      _applyThreadsFromPoll(remote){
        const refreshed = [];
        for (const [id, info] of remote) {
          const entry = this.notes.get(id);
          const st = entry && entry.el && entry.threads;
          const revision = threadsRevisionOf(info && info.row ? info.row.threads_revision : null);
          if (!st || revision === null) continue;
          if (st.revision !== null && revision <= st.revision) {
            // הבועות עדכניות — אבל חלונית פתוחה שהטעינה שלה נכשלה עדיין חייבת אותה (``open.reloadWanted``).
            this._drainThreadReload(entry.el);
            continue;
          }
          refreshed.push(id);
          this._refreshThreadSummaries(entry.el, { live: true });
        }
        return refreshed;
      }

      /** פתק אחד שנמשך מהשרת — פיוס, כניסה למסך, או ירידה ממנו. */
      _applyFetchedNote(id, res){
        const entry = this.notes.get(id);
        // קריאה שיצאה לפני מה שהפתק כבר נשען עליו אינה ראיה לכלום — גם לא לכך שעזב (``_nextReadSeq``).
        if (entry && typeof res.seq === 'number' && (entry.readSeq || 0) > res.seq) return;
        const gone = (res.status === 404) || (res.ok && !this._noteBelongsHere(res.note));
        if (gone) {
          // **התשובה נקלטה גם כשהפתק נשאר** (עבודה עליו — ``_removeIfGone``): קריאה ישנה ממנה, שנענתה אחריה, אינה ראיה
          // לכלום — למשל גרסה שבה הפתק עוד שייך, שהייתה מגיעה לפיוס ומעלה "יש עדכון חדש" על מה שכבר אינו בשרת.
          if (entry && typeof res.seq === 'number') entry.readSeq = res.seq;
          // טיוטה מחכה בפתק להחלטה (``_restoreHeldDraft``) — גם פתק שעזב נבדק מולה. עזב למשטח אחר — הוא עדיין קיים,
          // והגרסה שלו מוצגת והטיוטה נבדקת מולה; נמחק — אין לשמירה לאן להגיע, והרצועה אומרת את זה
          // (``_markHeldDraftGone``). בשני המקרים הפתק נשאר במסך עד ההחלטה (``_noteInWork``).
          if (entry && entry.heldDraft) {
            if (res.ok) this._reconcileServerNote(res.note, 'poll', res.seq);
            else this._markHeldDraftGone(entry);
          }
          // ``res.ok`` — הפתק קיים, במקום אחר; ``404`` — נמחק.
          if (entry) this._removeIfGone(entry, res.ok);
          return;
        }
        if (!res.ok) {
          // קריאה שנכשלה אינה ראיה לכלום — הפתק נשאר כמו שהוא, והסבב הבא ינסה שוב.
          console.warn('sticky notes: reading a changed note failed', id, res.status);
          return;
        }
        if (entry) {
          // הקריאה מראה שהפתק שייך למשטח — גם אם השרת אמר קודם שהוא עזב (``entry.leftOnServer``): הוא חזר, למשל נעוץ
          // שוב או הוחזר מהארכיון, ואין עוד סיבה להוריד אותו כשהעבודה עליו נגמרת (``_completeLeaveIfDone``).
          entry.leftOnServer = false;
          // **ומצב הנעיצה — מהקריאה הזו**, אחרי בדיקת המספר למעלה, כך שקריאה ישנה אינה משנה אותו. זה השדה היחיד שבו
          // ההכרעה על השייכות נשענת על משהו שהלשונית כתבה בעצמה (תשובת 📎, ``_afterFilesPagePinAnswer``): בלי זה, פתק
          // שנשאר אחרי הסרה ונעוץ שוב ממקום אחר נשאר "לא נעוץ", ו-📎 הבא היה שולח נעיצה במקום הסרה.
          if (entry.data) entry.data[FILES_PAGE_PIN_FIELD] = filesPagePinStamp(res.note[FILES_PAGE_PIN_FIELD]);
          this._reconcileServerNote(res.note, 'poll', res.seq);
          return;
        }
        // פתק חדש במשטח (נוצר ממקום אחר — סוכן, לשונית, מכשיר). רק במשטח שמציג רשימה; בפתק שנפתח מעל
        // עמוד, הכרטיסים הם של העמוד.
        if (this.overlayMode || this.notes.has(id)) return;
        this._addNewNote(res.note, false);
        this._afterRemoteApplied();
      }

      /** האם המשתמש באמצע עבודה על הפתק — עריכה, שינוי שלא נשמר, שמירה בתור או באוויר, או החלטה פתוחה. */
      _noteInWork(entry){
        const id = String(entry.el.dataset.noteId);
        const dirty = this._dirtyFields(entry);
        return !!(this._isNoteEditing(entry) || dirty.content || dirty.title || this._hasUnsentEdits(id) || this._isSaveHeld(id));
      }

      /**
       * פתק שעזב את המשטח — יורד מהמסך, אלא אם המשתמש באמצע עבודה עליו (``_noteInWork``). ``stillOnServer`` — הקריאה
       * הראתה שהוא עזב ולא נמחק (``_removeNoteLocally``).
       */
      _removeIfGone(entry, stillOnServer){
        const id = String(entry.el.dataset.noteId);
        if (this._noteInWork(entry)) return;
        const opts = { stillOnServer: !!stillOnServer };
        if (this.overlayMode) {
          // הפתק הפתוח מעל העמוד נמחק או עזב ממקום אחר — הוא נסגר, והעמוד מוריד את הכרטיס.
          this._removeNoteLocally(entry.el, opts);
          this._overlayNoteGone(id);
          return;
        }
        this._removeNoteLocally(entry.el, opts);
        this._afterRemoteApplied();
      }

      /** בפתק שנפתח מעל עמוד: רק הפתק הפתוח נדגם, ובלי פתק פתוח אין בקשה בכלל. */
      async _livePollOverlay(ctx){
        const cur = this._openOverlay;
        const entry = cur ? this.notes.get(cur.id) : null;
        // פתק שטיוטה מחכה בו להחלטה נדגם כמו פתק שלא נגעו בו — ראו ``_applyVersions``.
        if (!entry || this._hasUnsentEdits(cur.id) || (this._isSaveHeld(cur.id) && !entry.heldDraft)) return LIVE_POLL_MS;
        const res = await this._fetchServerNote(cur.id);
        if (!ctx.isCurrent()) return ctx.stale();
        if (res.status === 401) return ctx.sessionEnded();
        // ``res.headers`` מ-``_apiFetch``: ההמתנה שהשרת ביקש (``Retry-After``) גוברת על הדקה כשהיא ארוכה ממנה.
        if (res.status === 429) return ctx.rateLimited(res, LIVE_POLL_RATE_LIMIT_MS);
        if (!res.ok && res.status !== 404) return ctx.fail(res.status || 'network');
        ctx.succeeded();
        try {
          this._applyFetchedNote(cur.id, res);
        } catch (e) {
          console.error('[sticky-notes] applying server changes failed', e);
        }
        return LIVE_POLL_MS;
      }

      /** אחרי שעדכון מהשרת הוחל: הקאש מתעדכן, כדי שטעינה הבאה לא תציג קודם את הגרסה הישנה. */
      _afterRemoteApplied(){
        if (!this._cacheKey) return;
        const notes = [];
        for (const entry of this.notes.values()) {
          if (!entry || !entry.data) continue;
          const base = this._noteBase(entry);
          // הקאש הוא מה שהשרת מחזיק — לא טקסט מקומי שעוד לא נשמר.
          notes.push(Object.assign({}, entry.data, { content: base.content, title: base.title, updated_at: base.updated_at }));
        }
        this._saveCache(notes);
      }

      // כשל שמירה חייב להיראות. עד היום הוא נכתב ל-``console`` בלבד, והפתק
      // המשיך להיראות שמור לגמרי — כולל במקרה שבו התוכן נדחה בגלל אורך.
      // כשל סופי מול כשל זמני.
      //
      // עד היום כל ``!resp.ok`` הוחזר ל-``pending``, וה-auto-flush ניסה
      // שוב לנצח. תוכן שנדחה ב-400 (ארוך מדי, b64 פגום) לא הופך לתקין
      // בניסיון הבא — זו לולאה חמה שגם מסתירה את הכשל מהמשתמש. 409 הוא
      // היוצא מן הכלל: הוא אומר שהפתק השתנה בשרת, והמטען חוזר לתור עד שהפיוס
      // מכריע (``_resolveSaveConflict``).
      _isPermanentFailure(status){
        const code = Number(status);
        return Number.isFinite(code) && code >= 400 && code < 500 && code !== 409 && code !== 408 && code !== 429;
      }

      _markSaveFailed(id){
        try {
          const entry = this.notes.get(String(id));
          if (entry && entry.el && entry.el.classList) entry.el.classList.add('has-save-error');
        } catch(_) {}
      }

      _clearSaveFailed(id){
        try {
          const entry = this.notes.get(String(id));
          if (entry && entry.el && entry.el.classList) entry.el.classList.remove('has-save-error');
        } catch(_) {}
      }

      /**
       * **שמירה של הפתק נכשלה — הכניסה היחידה של כל כשל אל ההודעה "אין חיבור לשרת"**, משני מסלולי השמירה (``_sendUpdate``,
       * ``_performSaveBatch``). ``payload`` — מה שהבקשה שנכשלה נשאה; ``status`` — הסטטוס של התשובה, או ``null`` לבקשה שלא
       * הושלמה (שגיאת רשת, תקרת זמן). מה נחשב ניתוק מכריע ``CkOfflineNotice.isDisconnectStatus``, ולא עותק כאן;
       * ``_isPermanentFailure`` אינו עונה על השאלה הזו — הוא מבדיל בין "לנסות שוב" ל"לא לנסות", ו-500 ו-429 נופלים אצלו יחד עם
       * 502. כל תשובה אחרת של השרת — "אין חיבור לשרת" כבר אינו נכון (``_offlineSaveAnswered``).
       *
       * **בעמוד שלא טוען את** ``offline-notice.js`` אין ממי לשאול מה נחשב ניתוק, ולכן כל כשל של שמירה שנשאה תוכן או שם מזהיר
       * (פעם אחת) — גם 503, ולא רק בקשה שלא הושלמה.
       */
      _offlineSaveFailed(id, payload, status){
        if (!this._offlineNoticeOn || this._destroyed) return;
        const api = window.CkOfflineNotice;
        if (!api) {
          if (carriesNoteText(payload)) this._warnOfflineNoticeMissing();
          return;
        }
        if (status == null || api.isDisconnectStatus(status)) this._onSaveDisconnected(id, payload);
        else this._offlineSaveAnswered(id, 'rejected');
      }

      /**
       * **שמירה של תוכן או שם נכשלה בגלל ניתוק** — הפתק נכנס להודעה, בשני תנאים יחד. **הבקשה שנכשלה נשאה תוכן או שם**: גרירה,
       * שינוי גודל וצבע נשמרים ונכשלים גם הם, ומקבלים רק את המסגרת האדומה (``_markSaveFailed``), שאינה סימן לניתוק — היא נדלקת
       * על כל כשל. **ובמסך עדיין יש תוכן או שם שלא נשמרו** (``_dirtyFields``). התנאי הראשון הוא מה שמבטיח שיש שמירה של הטקסט
       * בדרך, שתענה: פתק שהטקסט שלו נדחה בעבר לתמיד (למשל 400, ארוך מדי) נשאר עם טקסט שלא נשמר ושאיש לא ישלח שוב, וכשל של
       * גרירה שלו בזמן ניתוק היה מכניס אותו להודעה בלי שום דבר שיוציא אותו — ההודעה הייתה נשארת "אין חיבור לשרת" גם אחרי
       * שהחיבור חזר. הכשל יכול להגיע אחרי שהפתק יצא מהעריכה (``_flushFor`` ב-``blur``), וגם אז הוא נכנס, ונשאר עד שהוא נשמר.
       */
      _onSaveDisconnected(id, payload){
        if (!carriesNoteText(payload)) return;
        const key = String(id);
        const entry = this.notes.get(key);
        if (!entry || !entry.el) return;
        const dirty = this._dirtyFields(entry);
        if (!dirty.content && !dirty.title) return;
        const notice = this._offlineNoticeController();
        if (!notice) return;
        this._offlineIds.add(key);
        this._offlineEpisode.set(key, 'waiting');
        notice.offline();
      }

      /**
       * **שמירה של הפתק אושרה.** הפתק יוצא מההודעה כ"נשמר" רק כשהשמירה **נשאה תוכן או שם** (כמו ``_markTitleConflict``: אישור
       * של מיקום בלבד אינו אומר דבר על הטקסט) **ואין במסך תוכן או שם חדשים יותר** (``_dirtyFields``, אחרי ש-``_onSaveConfirmed``
       * יישר את הבסיס): כשהמשתמש המשיך להקליד בזמן שהשמירה הייתה באוויר, מה שאושר הוא טקסט ישן, והחדש עוד בתור — "הפתק נשמר"
       * עליו היה מוקדם. השמירה שלו כבר בדרך, והאישור שלה הוא שיוציא את הפתק.
       */
      _offlineSaveConfirmed(id, payload){
        if (!carriesNoteText(payload)) return;
        const key = String(id);
        if (!this._offlineIds.has(key)) return;
        const entry = this.notes.get(key);
        const dirty = entry && entry.el ? this._dirtyFields(entry) : { content: false, title: false };
        if (dirty.content || dirty.title) return;
        this._offlineSaveAnswered(key, 'saved');
      }

      /**
       * **השרת ענה על פתק שמחכה בהודעה** — ``'saved'`` (``_offlineSaveConfirmed``) או ``'rejected'``: ענה בלי לשמור — סטטוס
       * שאינו ניתוק, שם תפוס, 404 בקריאה שאחרי 409, או 409 שנגמר בהתראה "יש עדכון חדש" (``_showRemoteNotice``). בשני המקרים
       * "אין חיבור לשרת" כבר אינו נכון, והפתק יוצא מההודעה. 409 שהפיוס מצא בו שמירה שלנו שנחתה ממשיך לחכות לשמירה החוזרת
       * (``_resolveSaveConflict``).
       */
      _offlineSaveAnswered(id, outcome){
        const key = String(id);
        if (!this._offlineIds.delete(key)) return;
        this._offlineEpisode.set(key, outcome);
        this._settleOfflineNotice();
      }

      /**
       * ההודעה אחת לכל העמוד, גם כשכמה פתקים לא נשמרו, ויורדת כשהאחרון מביניהם יצא. **"מחובר שוב · הפתק נשמר" — רק כשכל
       * פתק שחיכה בה מאז שהיא עלתה נשמר** (``_offlineEpisode``), ולא רק האחרון: פתק שהשרת דחה בינתיים (למשל 500), או שירד
       * מהמסך, לא נשמר — "הפתק נשמר" היה אומר את ההפך על המסגרת האדומה שלו. אחרת היא יורדת בלי זה.
       */
      _settleOfflineNotice(){
        if (this._offlineIds.size) return;
        const outcomes = Array.from(this._offlineEpisode.values());
        this._offlineEpisode.clear();
        if (!this._offlineNotice) return;
        if (outcomes.length && outcomes.every((outcome) => outcome === 'saved')) this._offlineNotice.reconnected();
        else this._offlineNotice.dismiss();
      }

      /** אזהרה אחת בקונסול: משטח שההודעה שייכת לו, ו-``offline-notice.js`` אינו בעמוד — המסגרת האדומה נשארת הסימן היחיד. */
      _warnOfflineNoticeMissing(){
        if (this._offlineNoticeMissingWarned) return;
        this._offlineNoticeMissingWarned = true;
        console.warn('sticky note: offline-notice.js is not loaded on this page; a save that failed while disconnected shows only the red frame');
      }

      /**
       * הרכיב של ההודעה, בפעם הראשונה שצריך אותו. בלי ``offline-notice.js`` בעמוד — אזהרה אחת בקונסול, ובלי הודעה: המסגרת
       * האדומה נשארת הסימן. ``tests/sticky-notes-target.test.js`` בודק שהתבניות שבהיקף טוענות אותו.
       */
      _offlineNoticeController(){
        if (this._offlineNotice) return this._offlineNotice;
        if (this._destroyed) return null;
        const api = window.CkOfflineNotice;
        if (!api) {
          this._warnOfflineNoticeMissing();
          return null;
        }
        // על מסמך ההודעה יושבת בשוליים שמשני צדי הטקסט, ולכן בגרסה הצרה; בלוח ומעל עמוד הקבצים — ברחבה.
        const onDocument = this.fileId != null && !this.frameTarget;
        const notice = api.create({
          surface: 'note',
          variant: onDocument ? 'narrow' : 'wide',
          locate: api.cornerLocator(() => this._offlineObstacles()),
          host: () => this._dialogHost(),
        });
        this._offlineNotice = notice;
        return notice;
      }

      /**
       * **מה תופס פינה של המסך** — המלבנים שההודעה לא יושבת עליהם, בקואורדינטות החלון: הפתקים ומה שבולט מהם
       * (``.sticky-note-outside``, חוץ משני החיישנים השקופים), כל אחד חתוך לאזור שבו הוא באמת נראה (``_fixedLayerClip`` —
       * ``.board-surface`` גולל וחותך), ובשאר המשטחים גם מה שצף על העמוד (``OFFLINE_NOTICE_PAGE_CHROME``) והטקסט של המסמך
       * (``_anchorHost``). **מעל עמוד הקבצים** הפתק יושב בשכבה עם רקע (``.note-overlay``), ומה שמאחוריה אינו נחשב תפוס.
       */
      _offlineObstacles(){
        const rects = [];
        const add = (el, clip) => {
          const r = el.getBoundingClientRect();
          const box = clip ? this._fixedLayerClip(el) : null;
          const rect = box
            ? { left: Math.max(r.left, box.left), top: Math.max(r.top, box.top), right: Math.min(r.right, box.right), bottom: Math.min(r.bottom, box.bottom) }
            : { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
          if (rect.right > rect.left && rect.bottom > rect.top) rects.push(rect);
        };
        for (const entry of this.notes.values()) {
          const el = entry && entry.el;
          if (!el || !el.isConnected) continue;
          add(el, true);
          for (const part of el.querySelectorAll('.sticky-note-outside')) {
            if (part.matches(OFFLINE_NOTICE_SENSORS)) continue;
            add(part, true);
          }
        }
        if (this.overlayMode) return rects;
        for (const el of document.querySelectorAll(OFFLINE_NOTICE_PAGE_CHROME)) {
          if (getComputedStyle(el).visibility === 'hidden') continue;
          add(el, false);
        }
        if (this._anchorHost && this._anchorHost.isConnected) add(this._anchorHost, false);
        return rects;
      }

      /**
       * **האם השמירה האחרונה של הפתק נכשלה** — הסימון ש-``_markSaveFailed`` שם ו-``_clearSaveFailed`` מוריד, אותו
       * סימון שהמשתמש רואה על הפתק, ולא עותק שני שלו. סימון גנרי בכוונה: כל כשל (רשת, 5xx, דחייה) אומר שגם השמירה
       * הבאה אולי לא תגיע — ראו ``_persistDraftsThatWontSurviveClose``.
       */
      _hasSaveFailed(id){
        const entry = this.notes.get(String(id));
        return !!(entry && entry.el && entry.el.classList && entry.el.classList.contains('has-save-error'));
      }

      _showTaskError(el){
        try {
          el.classList.add('has-task-error');
          setTimeout(() => { try { el.classList.remove('has-task-error'); } catch(_) {} }, 2500);
        } catch(_) {}
      }

      // מצב המיקום של פתק, כערך אחד: 'surface' | 'anchored' | 'screen'.
      //
      // בפתק לוח השדה ``mode`` מגיע מהשרת ומנצח. בפתק קובץ אין שדה כזה,
      // והמצב נגזר מהסנטינלים בדיוק כמו קודם — ולכן מסלול הקובץ יוצא
      // ביט-זהה.
      //
      // למה בכלל שדה אמיתי ללוח: התנאי לזיהוי anchored מפיל לשם **כל**
      // מחרוזת שאינה סנטינל. בקובץ יש לזה משמעות; בלוח ``anchor_id`` הוא
      // שדה חסר-פשר, וכל ערך שיזלוג לשם — מגיבוי, מ-MCP, מבאג — היה
      // מעביר את הפתק למצב שבו ``_updateAnchoredNotePosition`` מחשב top
      // מעוגן ל-null. פתק שנעלם.
      _resolveMode(note){
        if (!note) return 'screen';
        // **פתק שנפתח מעל עמוד — תמיד צמוד למסך**, לפני כל שדה בפתק. הוא מוצג מעל הכרטיסים,
        // ואין משטח להיצמד אליו. ``line_start`` שסוכן כתב על פתק ארכיון
        // (``codekeeper_update_note`` עם ``line``) היה מעביר אותו כאן ל-``anchored``, כלומר
        // מיקום שמחושב מול עוגן שאינו קיים — פתק שנעלם; ו-``mode: "surface"`` של פתק לוח נעוץ
        // היה מצמיד אותו למשטח שאינו קיים בעמוד הקבצים.
        if (this.overlayMode) return 'screen';
        if (note.mode === 'surface' || note.mode === 'screen' || note.mode === 'anchored') {
          // 'anchored' דורש מקור שורות; בלעדיו אין למה להיצמד.
          if (note.mode === 'anchored' && !this._hasAnchorHost) return 'surface';
          return note.mode;
        }
        if (note.anchor_id === PIN_SENTINEL) return 'surface';
        const hasAnchor = !!(note.anchor_id && note.anchor_id !== PIN_SENTINEL && note.anchor_id !== FLOATING_SENTINEL);
        const hasLine = Number.isInteger(note.line_start) && note.line_start > 0;
        // התנאי מותנה ב-``!this._surfaceTarget`` ולא ב-``_hasAnchorHost``
        // בכוונה: כך מסלול הקובץ יוצא זהה בדיוק לקוד הקודם, גם במקרה הקצה
        // שבו ``#md-content`` חסר. בלוח ובריפו פשוט אין מצב anchored —
        // בריפו כי התצוגה היא CodeMirror, שאינו מרנדר שורות מחוץ למסך
        // ולכן אין DOM להיצמד אליו.
        if ((hasAnchor || hasLine) && !this._surfaceTarget) return 'anchored';
        return 'screen';
      }

      _applyPositionMode(el, note, opts){
        try {
          if (!el || !note) return;
          const scroll = getScrollOffsets();
          const rect = el.getBoundingClientRect();
          const currentAbsX = Math.round(rect.left + scroll.x);
          const currentAbsY = Math.round(rect.top + scroll.y);
          const currentViewportX = Math.round(rect.left);
          const currentViewportY = Math.round(rect.top);
          const resolved = this._resolveMode(note);
          const isPinned = resolved === 'surface';
          const isAnchored = resolved === 'anchored';
          if (isPinned) {
            el.classList.add('is-pinned');
            el.classList.remove('is-floating');
            el.style.position = 'absolute';
            let targetX = (typeof note.position?.x === 'number') ? note.position.x : currentAbsX;
            let targetY = (typeof note.position?.y === 'number') ? note.position.y : currentAbsY;
            if (!Number.isFinite(targetX)) targetX = currentAbsX;
            if (!Number.isFinite(targetY)) targetY = currentAbsY;
            // ``opts.posCtx`` מגיע מ-``_updatePinnedForScroll``, שמחשב את
            // ההיסט, את מלבן הגולל ואת הטווח האופקי **פעם אחת** לכל אירוע
            // גלילה. בלעדיו כל פתק היה מכריח חישובי פריסה משלו, בכל פריים
            // של גלילה.
            const ctx = (opts && opts.posCtx) || null;
            if (this._surfaceTarget) {
              // **רוחב בלבד.** המשטח גליל וגדל כלפי מטה, ולכן פתק גבוה
              // עדיין נגיש — בעוד שפתק רחב מהמשטח גולש ואין דרך להגיע
              // לידית שלו. אותה אסימטריה שכבר קיימת ב-``_clampToSurface``,
              // שחוסם את X ולא את Y.
              const parent = this.container;
              const surfaceW = parent && typeof parent.clientWidth === 'number' ? parent.clientWidth : null;
              if (Number.isFinite(surfaceW) && surfaceW > 0) {
                const fitted = this._resolveDisplaySize(el, note, { width: surfaceW }).fitted;
                el.style.width = fitted.width + 'px';
                el.style.height = fitted.height + 'px';
              }
              // ``targetX`` הוא מיקום שמור, ולכן הגבול הוא של מרחב האחסון:
              // בריפו — כל מה שהמסגרת מראה מהתוכן, בכל מיקום גלילה
              // (``_surfaceReach``).
              const reach = ctx ? ctx.reach : this._surfaceReach();
              const clamped = this._clampToSurface(el, targetX, targetY, note, reach);
              targetX = clamped.x; targetY = clamped.y;
            }
            // ההמרה ההפוכה ל-``_positionOrigin``: המיקום נשמר במרחב
            // התוכן, ומרונדר במרחב הקונטיינר. בלוח ובקובץ ההיסט אפס.
            const shift = ctx ? ctx.shift
              : (this._innerScrollSurface ? this._surfaceScrollShift() : { x: 0, y: 0 });
            el.style.left = (targetX + shift.x) + 'px';
            el.style.top = (targetY + shift.y) + 'px';
            el.dataset.pinned = 'true';
            if (this._innerScrollSurface) this._updatePinnedVisibility(el, ctx && ctx.scrollerRect);
            if (el.dataset && el.dataset.anchorId) { delete el.dataset.anchorId; }
            if (el.dataset && el.dataset.anchorLine) { delete el.dataset.anchorLine; }
            if (el.dataset && el.dataset.relYOffset) { delete el.dataset.relYOffset; }
          } else if (isAnchored) {
            el.classList.add('is-pinned');
            el.classList.remove('is-floating');
            el.style.visibility = '';   // מאותה סיבה כמו בענף הצף
            el.style.position = 'absolute';
            let targetX = (typeof note.position?.x === 'number') ? note.position.x : currentAbsX;
            if (!Number.isFinite(targetX)) targetX = currentAbsX;
            // **רוחב בלבד, ו-X בלבד** — המצב היחיד שלא הייתה לו מדיניות
            // גודל כלל, ולכן פתק מעוגן ברוחב 600 גלש במסך 320 כבר בטעינה:
            // ``_reflowWithinViewport`` מדלג על ``is-pinned``, שאותו הענף
            // הזה מוסיף, וב-CSS אין ``max-width`` על ``.sticky-note``.
            //
            // ה-``top`` **אינו** מוצמד: הוא נגזר מהעוגן ב-``_updateAnchoredNotePosition``,
            // והצמדתו לאזור התצוגה הייתה מנתקת את הפתק מהשורה שהוא מצביע
            // עליה. הגובה אינו מצטמצם מאותה סיבה שבמשטח — הפתק נגלל עם
            // המסמך, ולכן פתק גבוה נשאר נגיש בעוד שרחב אינו.
            const anchoredBox = this._viewportBox();
            const anchoredW = this._resolveDisplaySize(el, note, {
              width: anchoredBox.width - (NOTE_EDGE_GAP * 2),
            }).fitted.width;
            el.style.width = anchoredW + 'px';
            // **מרחב מסמך, לא viewport — והם מתלכדים כאן.** ``targetX``
            // נשמר כ-``rect.left + scroll.x``, כלומר במרחב המסמך, בעוד
            // שהגבול נמדד באזור התצוגה. נמדד בכרומיום על ``/md/<id>``:
            // ``documentElement.scrollWidth`` שווה ל-``clientWidth`` גם עם
            // בלוק קוד רחב, טבלה ברוחב 2864 ומילה בת 300 תווים — כולם
            // נבלמים ב-``overflow-x: auto`` פר-אלמנט — וטווח הגלילה
            // האופקית הוא 0 לשני הכיוונים. כלומר ``scroll.x`` הוא תמיד 0
            // כאן ושני המרחבים מתלכדים. **מי שיוסיף גלילה אופקית לעמוד
            // חייב להוסיף כאן את ההיסט.**
            //
            // ובלי ההצמדה הזו הפתק באמת אבוד: נמדד שפתק ב-``left: 1500px``
            // על מסך 420 יושב מחוץ למסך **ואינו מרחיב את שטח הגלילה** —
            // אין שום דרך להגיע אליו.
            targetX = clamp(Math.round(targetX), NOTE_EDGE_GAP,
                            Math.max(NOTE_EDGE_GAP, anchoredBox.width - anchoredW - NOTE_EDGE_GAP));
            el.style.left = targetX + 'px';
            if (el.dataset && el.dataset.pinned) { delete el.dataset.pinned; }
            if (note.anchor_id && note.anchor_id !== PIN_SENTINEL && note.anchor_id !== FLOATING_SENTINEL) {
              el.dataset.anchorId = String(note.anchor_id);
            } else if (Number.isInteger(note.line_start) && note.line_start > 0) {
              el.dataset.anchorLine = String(note.line_start);
            }
            // החישוב בפועל של top ייעשה ע"י _updateAnchoredNotePosition
          } else {
            el.classList.add('is-floating');
            el.classList.remove('is-pinned');
            // **ניקוי ההסתרה.** ``_updatePinnedVisibility`` מסתיר פתק נעוץ
            // שנגלל מחוץ לתחום; פתק שהוסתר כך ואז הועבר ל"צף" היה נשאר
            // בלתי נראה לתמיד — הענף הזה לא כתב ל-``visibility`` בכלל.
            el.style.visibility = '';
            el.style.position = 'fixed';
            if (el.dataset && el.dataset.pinned) { delete el.dataset.pinned; }
            let left = (typeof note.position?.x === 'number') ? note.position.x - scroll.x : currentViewportX;
            let top = (typeof note.position?.y === 'number') ? note.position.y - scroll.y : currentViewportY;
            if (!Number.isFinite(left)) left = currentViewportX;
            if (!Number.isFinite(top)) top = currentViewportY;
            // הענף הזה לא התייעץ בכוונה כלל ולא צמצם דבר, וכיסה על כך רק
            // בזכות ``_reflowWithinViewport`` שרץ אחריו — כלומר בכל קריאה
            // עם ``reflow: false`` הבאג היה חי. עכשיו שניהם *הם* אותה
            // פונקציה, ונבדלים רק במקור של x ו-y.
            this._fitAndClampToViewport(el, note, left, top);
            if (!opts || opts.reflow !== false) {
              this._reflowWithinViewport(el);
            }
          }
          // **ורוד = מוצמד למשטח שמתחתיו**, בקובץ ובלוח כאחד. בקובץ זה
          // המסמך, בלוח זה הלוח. שני סימנים שונים לאותה משמעות באותה
          // מערכת הם באג בפני עצמו.
          this._updatePinButtonState(el, isPinned);
        } catch(e) {
          console.warn('sticky note: applyPositionMode failed', e);
        }
      }

    _isPinned(el){
      const entry = this._getEntry(el);
      const anchorId = entry && entry.data ? (entry.data.anchor_id || '') : '';
      if (anchorId === PIN_SENTINEL) return true;
      return !!(el && el.dataset && el.dataset.pinned === 'true');
    }

    _pinNote(el){
      const entry = this._getEntry(el);
      if (!entry) return;
      // **המיקום נמדד במרחב היעד — ``surface``**, כמו ב-``_toggleBoardMode``. בעמוד ה-Markdown זה אותו
      // מרחב כמו כל מצב אחר (הקונטיינר הוא ה-body, ו-``_positionOrigin`` מחזיר את ראשית המסמך), ולכן שם
      // אין שינוי. בתצוגת ה-HTML המשטח הוא התוכן של המסגרת, ומדידה במרחב המצב הקודם הייתה מקפיצה את
      // הפתק בדיוק במרחק של המסגרת מראש העמוד, ועוד הגלילה בתוכה.
      const payload = this._notePayloadFromEl(el, 'surface');
      entry.data.position = payload.position;
      entry.data.size = payload.size;
      entry.data.anchor_id = PIN_SENTINEL;
      entry.data.anchor_text = '';
      entry.data.line_start = null;
      entry.data.line_end = null;
      if (el.dataset) {
        if (el.dataset.anchorLine) { delete el.dataset.anchorLine; }
        if (el.dataset.relYOffset) { delete el.dataset.relYOffset; }
      }
      this._applyPositionMode(el, entry.data, { reflow: false });
      const requestPayload = Object.assign({}, payload, { anchor_id: PIN_SENTINEL, anchor_text: null, line_start: null, line_end: null });
      this._queueSave(el, requestPayload);
      this._flushFor(el);
    }

    _unpinNote(el){
      const entry = this._getEntry(el);
      if (!entry) return;
      // במרחב היעד, ``screen`` — מאותה סיבה כמו ב-``_pinNote``.
      const payload = this._notePayloadFromEl(el, 'screen');
      entry.data.position = payload.position;
      entry.data.size = payload.size;
      // מסמנים את הפתק כ־floating מפורש, כדי שבטעינה הבאה המיגרציה הרכה
      // ב־_renderNote לא תעגן אותו מחדש ותדרוס את הבחירה של המשתמש.
      entry.data.anchor_id = FLOATING_SENTINEL;
      entry.data.anchor_text = '';
      entry.data.line_start = null;
      entry.data.line_end = null;
      if (el.dataset && el.dataset.pinned) { delete el.dataset.pinned; }
      if (el.dataset && el.dataset.anchorId) { delete el.dataset.anchorId; }
      if (el.dataset && el.dataset.anchorLine) { delete el.dataset.anchorLine; }
      if (el.dataset && el.dataset.relYOffset) { delete el.dataset.relYOffset; }
      this._applyPositionMode(el, entry.data, { reflow: true });
      this._queueSave(el, Object.assign({}, payload, { anchor_id: FLOATING_SENTINEL, anchor_text: null, line_start: null, line_end: null }));
      this._flushFor(el);
    }

    _syncEntryFromFragment(id, fragment){
      const entry = this.notes.get(id);
      if (!entry || !fragment) return;
      if (Object.prototype.hasOwnProperty.call(fragment, 'content')) {
        entry.data.content = fragment.content;
      }
      if (fragment.position && typeof fragment.position === 'object') {
        entry.data.position = Object.assign({}, entry.data.position || {}, fragment.position);
      }
      if (fragment.size && typeof fragment.size === 'object') {
        entry.data.size = Object.assign({}, entry.data.size || {}, fragment.size);
      }
      if (Object.prototype.hasOwnProperty.call(fragment, 'anchor_id')) {
        const val = fragment.anchor_id;
        entry.data.anchor_id = (val === null || val === undefined || val === '') ? '' : String(val);
      }
      if (Object.prototype.hasOwnProperty.call(fragment, 'anchor_text')) {
        const val = fragment.anchor_text;
        entry.data.anchor_text = val ? String(val) : '';
      }
      if (Object.prototype.hasOwnProperty.call(fragment, 'is_minimized')) {
        entry.data.is_minimized = !!fragment.is_minimized;
      }
      // השם. עד הארכיון איש לא קרא אותו מהרשומה — השדה בכותרת הוא שהציג אותו — ולכן לא
      // סונכרן. עכשיו ההעברה לארכיון שואלת "יש לפתק שם?" והכרטיס בעמוד הארכיון מתעדכן
      // ממנו בסגירה, ושניהם קוראים מכאן, כמו הצבע.
      if (Object.prototype.hasOwnProperty.call(fragment, 'title')) {
        entry.data.title = fragment.title == null ? '' : String(fragment.title);
      }
      // **מקום אחד שיודע מה הצבע של הפתק.** הפיתוי הוא לשמור אותו גם על
      // ``el.dataset`` כי הבורר צריך לדעת מה לסמן — וזה היה יוצר שני
      // ערכים שחייבים להישאר שווים. הרשומה היא כבר המקום שבו חיים מצב
      // הביטול וזיכרון הבלוקים הפתוחים, והבורר קורא משם.
      if (Object.prototype.hasOwnProperty.call(fragment, 'color')) {
        entry.data.color = fragment.color;
      }
    }

    _handleListContinuation(textarea){
      try {
        const val = textarea.value;
        const cur = textarea.selectionStart;
        const lineStart = val.lastIndexOf('\n', cur - 1) + 1;
        const line = val.slice(lineStart, cur);
        // תבניות: - [ ] , - [x] , - [X] , - , * , • , 1. , >
        const patterns = [
          { re: /^(\s*)- \[[ xX]\]\s*/, next: (m) => m[1] + '- [ ] ' },
          { re: /^(\s*)([-*])\s*/, next: (m) => m[1] + m[2] + ' ' },
          { re: /^(\s*)•\s*/, next: (m) => m[1] + '• ' },
          { re: /^(\s*)(\d+)\.\s*/, next: (m) => m[1] + (parseInt(m[2], 10) + 1) + '. ' },
          { re: /^(\s*)>\s*/, next: (m) => m[1] + '> ' },
        ];
        for (const p of patterns) {
          const match = line.match(p.re);
          if (match) {
            const textAfterMarker = line.slice(match[0].length);
            if (textAfterMarker.trim() === '') {
              // כפול אנטר → מחק את שורת הסמן הריקה ויוצא מהרשימה
              textarea.value = val.slice(0, lineStart) + val.slice(cur);
              textarea.selectionStart = textarea.selectionEnd = lineStart;
              return false;
            }
            return '\n' + p.next(match);
          }
        }
        return null;
      } catch (_) {
        return null;
      }
    }

    /**
     * מה בתוך הכותרת **אינו** משטח גרירה.
     *
     * שני סוגים בלבד, וכל אחד מסיבה משלו: כפתור — כי לחיצה עליו היא
     * פעולה, ושדה השם **בזמן עריכה** — כי אז הוא מקבל מגע בחזרה וצריך
     * למקם סמן. במצב הנעול השדה הוא ``pointer-events: none`` ואינו יכול
     * להיות יעד האירוע מלכתחילה, ולכן אין צורך לבדוק אותו שם.
     *
     * ``closest`` ולא השוואת ``target`` ישירה: לחיצה על אמוג'י בתוך
     * כפתור מחזירה את צומת הטקסט/הכפתור לפי הדפדפן, והשוואה ישירה
     * הייתה מפספסת בדיוק את המקרה שהיא נועדה לתפוס.
     */
    _isDragExempt(target){
      try {
        if (!target || typeof target.closest !== 'function') return false;
        if (target.closest('.sticky-note-btn')) return true;
        const title = target.closest('.sticky-note-title');
        if (title && !title.hasAttribute('readonly')) return true;
        return false;
      } catch(_) {
        // ספק ⇒ לא לגרור. גרירה שגויה מזיזה פתק בלי כוונת המשתמש;
        // גרירה שלא קרתה היא לכל היותר נגיעה שלא עשתה כלום.
        return true;
      }
    }

    /**
     * גרירת הפתק מהכותרת.
     *
     * **הידית היא הכותרת כולה, לא רק ``.sticky-note-drag``.** ``cursor: move``
     * מוצהר על ``.sticky-note-header``, כלומר הסמן הבטיח גרירה על כל רוחבה —
     * אבל המאזין ישב על ילד אחד בלבד. נמדד בכרומיום, נקודה-נקודה לרוחב
     * הכותרת: ריפוד הכותרת והרווחים בין הכפתורים החזירו ``cursor: move``
     * ו**לא** הזיזו את הפתק. בכותרת שגלשה לשתי שורות — המצב הרגיל בפתק עם
     * שם ארוך — כל שורת הכפתורים הפכה לשטח מת שנראה גריר.
     *
     * ``_isDragExempt`` הוא מה שמאפשר את ההרחבה: כפתור צריך להישאר כפתור,
     * ושדה השם בזמן עריכה צריך להישאר שדה. במצב הנעול השדה הוא
     * ``pointer-events: none`` וממילא אינו יעד האירוע.
     *
     * **ה-``preventDefault`` שב-``onDown`` הוא מה שחוסם גלילה במגע** מאז
     * שהידית היא הכותרת, ואין ל-``.sticky-note-header`` ``touch-action``
     * ב-CSS בכוונה: ``touch-action`` נחתכת עם האבות, ולכן ``none`` שם היה
     * משתק גם את הכפתורים וגם את שדה השם בעריכה, ו-``auto`` עליהם לא היה
     * מחזיר כלום. הסדר כאן הוא מה שעושה את ההבדל — ``_isDragExempt`` רץ
     * ראשון, ולכן החריגים לא מגיעים ל-``preventDefault`` כלל. ההסבר המלא
     * והמדידות: ההערה אצל ``.sticky-note-drag`` ב-``sticky-notes.css``.
     */
    /**
     * **גרירה או שינוי גודל של פתק בעיצומם — מחלקה ``sticky-note-gesture`` על הקונטיינר.**
     *
     * בשביל תצוגת ה-HTML: הפתקים יושבים מעל מסגרת, ועם הכפתור לחוץ, תנועה שמגיעה אל מעל המסגרת — ולא אל מעל
     * הפתק — הולכת למסמך שבתוכה ולא לחלון. נמדד בכרומיום (נובמבר 2026): מעשר תנועות בגרירה, רק הארבע שלפני
     * המסגרת הגיעו לחלון, וגם ``mouseup`` מעליה לא הגיע. בגרירה איטית הסמן נשאר מעל הפתק, שנע איתו; כשהעכבר
     * מקדים אותו — תנועה מהירה — הגרירה נעצרת, והפתק נשאר "תפוס". העמוד מנטרל את המסגרת לאירועי מצביע כל עוד
     * המחלקה קיימת (``html_preview.html``); המנהל אינו יודע שיש מסגרת, הוא רק מודיע שמחווה בעיצומה. במגע אין
     * צורך בזה — אירועי מגע ממשיכים ליעד שבו הנגיעה התחילה (נבדק בטאבלט מדומה). ``add``/``remove`` ולא
     * ``toggle``: אותה צורה שבה המנהל נוגע במחלקות בכל מקום.
     *
     * הסימון יורד בכל ``mouseup``/``touchend``/``touchcancel`` — כל פתק מאזין להם בחלון, ושחרור כלשהו מסיים כל
     * מחווה.
     *
     * **``touchcancel`` מבטל את המחווה, ולא מסיים אותה.** הדפדפן שולח אותו כשמגע נקטע באמצע — לפי MDN
     * (``touchcancel``): מעבר לאפליקציה אחרת או כפתור הבית, סיבוב המסך, דחיית כף יד, יותר מדי אצבעות — ובכרומיום לא
     * הגיע אחריו ``touchend`` (נמדד, נובמבר 2026). עד נובמבר 2026 לא היה לו מאזין: הגרירה נשארה "דלוקה",
     * כך שהנגיעה הבאה בכל מקום הזיזה את הפתק; טיימר הלחיצה הארוכה המשיך והחליף את 📌; והסימון נשאר, ולכן המסגרת
     * בתצוגת ה-HTML לא קיבלה נגיעות. מגע שנקטע אינו בחירה של המשתמש, ולכן הפתק חוזר למקום ולגודל שהיו לו לפני
     * המחווה, ושום דבר לא נשמר — המוצג, הזיכרון והשרת נשארים זהים.
     */
    _setGestureActive(on){
      const cl = this.container && this.container.classList;
      if (!cl) return;
      if (on) cl.add('sticky-note-gesture');
      else cl.remove('sticky-note-gesture');
    }

    _enableDrag(el, handle){
      let startX=0, startY=0, origLeft=0, origTop=0, startScrollX=0, startScrollY=0, dragging=false;
      let pressTimer=null, longPressHandled=false;
      // הסגנון שהיה לפני המחווה, כמו שהוא (גם ריק) — לזה חוזרים ב-``touchcancel`` (``_setGestureActive``).
      let startStyleLeft='', startStyleTop='';
      const onDown = (e)=>{
        if (this._isDragExempt(e.target)) return;
        this._setGestureActive(true);
        dragging = true;
        startStyleLeft = el.style.left; startStyleTop = el.style.top;
        const ev = e.touches ? e.touches[0] : e;
        startX = ev.clientX; startY = ev.clientY;
        const r = el.getBoundingClientRect();
        // חשב מיקום מוחלט בדף בעת התחלת גרירה כדי למנוע "קפיצה" במובייל
        const parsedLeft = parseInt(el.style.left || '', 10);
        const parsedTop = parseInt(el.style.top || '', 10);
        const scroll = getScrollOffsets();
        const isAbsolute = el.classList ? el.classList.contains('is-pinned') : false;
        // אותו מרחב קואורדינטות שבו נשמר ``position`` — אחרת נפילה לערך
        // הזה הייתה מקפיצה את הפתק בדיוק בהפרש בין המרחבים.
        const origin = isAbsolute ? this._positionOrigin(el) : { x: 0, y: 0 };
        const fallbackLeft = Math.round(r.left - origin.x);
        const fallbackTop = Math.round(r.top - origin.y);
        origLeft = Number.isFinite(parsedLeft) ? parsedLeft : fallbackLeft;
        origTop = Number.isFinite(parsedTop) ? parsedTop : fallbackTop;
        startScrollX = scroll.x; startScrollY = scroll.y;
        try { e.preventDefault(); } catch(_) {}
        longPressHandled = false;
        try { clearTimeout(pressTimer); } catch(_) {}
        pressTimer = setTimeout(() => {
          longPressHandled = true;
          // Toggle anchor on long-press without starting a drag
          this._toggleAnchor(el);
          dragging = false;
        }, LONG_PRESS_MS);
      };
      const onMove = (e)=>{
        if (!dragging) return;
        const ev = e.touches ? e.touches[0] : e;
        const dx = ev.clientX - startX; const dy = ev.clientY - startY;
        if (Math.abs(dx) > LONG_PRESS_SLOP_PX || Math.abs(dy) > LONG_PRESS_SLOP_PX) { try { clearTimeout(pressTimer); } catch(_) {} }
        const scroll = getScrollOffsets();
        const sx = scroll.x - startScrollX; const sy = scroll.y - startScrollY;
        let nx = Math.round(origLeft + dx + sx);
        let ny = Math.round(origTop + dy + sy);
        // חסימה כבר בזמן הגרירה, ולא רק בשמירה: אחרת אפשר לגרור את
        // הכותרת אל מעל קצה המשטח, ומשם אין דרך חזרה — הכותרת *היא*
        // ידית הגרירה.
        // שני המצבים נחסמים — כל אחד מול מסגרת הייחוס שלו.
        const floating = el.classList && el.classList.contains('is-floating');
        if (floating) {
          const c = this._clampToViewport(el, nx, ny);
          nx = c.x; ny = c.y;
        } else if (this._surfaceTarget && el.classList && el.classList.contains('is-pinned')) {
          const c = this._clampToSurface(el, nx, ny, null);
          nx = c.x; ny = c.y;
        }
        el.style.left = nx + 'px';
        el.style.top = ny + 'px';
      };
      const onUp = ()=>{
        this._setGestureActive(false);
        try { clearTimeout(pressTimer); } catch(_) {}
        if (!dragging) { dragging=false; return; }
        if (longPressHandled) { dragging=false; return; }
        dragging=false;
        const payload = this._notePayloadFromEl(el);
        const wasPinned = this._isPinned(el);
        const entry = this._getEntry(el);
        if (entry) {
          entry.data.position = payload.position;
          entry.data.size = payload.size;
        }
        if (wasPinned) {
          this._queueSave(el, Object.assign({}, payload, { anchor_id: PIN_SENTINEL, anchor_text: null }));
        } else {
          this._queueSave(el, payload);
        }
        this._flushFor(el);
        this._updateSurfaceExtent();
      };
      // מגע שנקטע: הפתק חוזר למקומו, בלי שמירה (``_setGestureActive``). אחרי לחיצה ארוכה ``dragging`` כבר כבוי,
      // ו-📌 כבר הוחלף — שם אין מה להחזיר.
      const onCancel = ()=>{
        this._setGestureActive(false);
        try { clearTimeout(pressTimer); } catch(_) {}
        if (!dragging) return;
        dragging = false;
        el.style.left = startStyleLeft;
        el.style.top = startStyleTop;
      };
      // ``touch-action`` מוצהר ב-CSS על ``.sticky-note-drag``, ולא כאן.
      //
      // סגנון inline גובר על גיליון סגנונות, ולכן ההצבה שהייתה כאן ביטלה
      // בשקט את ``.is-editing-title .sticky-note-drag { touch-action: auto }``
      // — הכלל שאמור להחזיר מגע לשדה השם בזמן עריכה. נמדד בכרומיום:
      // הערך נשאר ``none`` גם אחרי הוספת המחלקה. הצהרה אחת, במקום אחד.
      //
      // מאזיני ה-``window`` נרשמים דרך ``_on`` **בכוונה.** הם נרשמים פר
      // פתק (חמישה כאן, חמישה ב-``_enableResize``), ובלי הרישום הזה
      // ``destroy`` לא היה מכיר אותם: כל החלפת קובץ בדפדפן הריפו הייתה
      // משאירה עשר סגירות חיות לכל פתק, שמחזיקות את האלמנט ואת המנהל
      // המת בזיכרון וממשיכות לרוץ בכל תזוזת עכבר.
      handle.addEventListener('mousedown', onDown);
      this._on(window, 'mousemove', onMove, { passive: false });
      this._on(window, 'mouseup', onUp);
      handle.addEventListener('touchstart', onDown, { passive: false });
      this._on(window, 'touchmove', onMove, { passive: false });
      this._on(window, 'touchend', onUp);
      this._on(window, 'touchcancel', onCancel);
    }
    _toggleAnchor(el){
      try {
        if (!el) return;
        // בלוח ובריפו המצב בשדה ``mode``; בפתק על קובץ — גם בתצוגת ה-HTML — בסנטינלים (``_modeInField``).
        if (this._modeInField) { this._toggleBoardMode(el); return; }
        if (this._isPinned(el)) {
          this._unpinNote(el);
          return;
        }
        // חזרה להתנהגות הישנה: נעיצה מיידית למיקום מוחלט
        this._pinNote(el);
      } catch(e) {
        console.warn('sticky note: toggle pin failed', e);
      }
    }

    // בלוח, 📌 מחליף בין ``surface`` (יושב על הלוח וזז איתו) לבין ``screen``
    // (צף מול המסך ונשאר גלוי בגלילה).
    //
    // **זה שורש הבאג "הכפתור שבור".** ``_pinNote`` כותב סנטינל ל-
    // ``anchor_id``, אבל ``_resolveMode`` קורא את ``mode`` **ראשון** — ולכן
    // בפתק לוח הסנטינל לא שינה כלום. מה שכן קרה זה שהמיקום נשמר מחדש,
    // כלומר הפתק זז ולא נעץ. בדיוק מה שנצפה.
    _toggleBoardMode(el){
      const entry = this._getEntry(el);
      if (!entry || !entry.data) return;
      const current = this._resolveMode(entry.data);
      const next = current === 'screen' ? 'surface' : 'screen';
      // המיקום נמדד במרחב **היעד**: ``surface`` נמדד מול המשטח ו-``screen``
      // מול המסמך. מדידה במרחב המקור הייתה מקפיצה את הפתק בדיוק בהפרש.
      const payload = this._notePayloadFromEl(el, next);
      entry.data.mode = next;
      entry.data.position = payload.position;
      entry.data.size = payload.size;
      this._applyPositionMode(el, entry.data, { reflow: next === 'screen' });
      this._queueSave(el, Object.assign({}, payload, { mode: next }));
      this._flushFor(el);
    }

    _enableResize(el, handle){
      let startX=0, startY=0, startW=0, startH=0, resizing=false;
      // כמו בגרירה: הגודל שהיה לפני המחווה, לביטול ב-``touchcancel``.
      let startStyleWidth='', startStyleHeight='';
      const onDown = (e)=>{
        resizing = true;
        // אותה סיבה כמו בגרירה: מעל המסגרת של תצוגת ה-HTML העכבר "נבלע" בה (``_setGestureActive``).
        this._setGestureActive(true);
        startStyleWidth = el.style.width; startStyleHeight = el.style.height;
        const ev = e.touches ? e.touches[0] : e;
        startX = ev.clientX; startY = ev.clientY;
        const r = el.getBoundingClientRect();
        startW = r.width; startH = r.height;
        try { e.preventDefault(); } catch(_) {}
      };
      const onMove = (e)=>{
        if (!resizing) return;
        const ev = e.touches ? e.touches[0] : e;
        const dw = ev.clientX - startX; const dh = ev.clientY - startY;
        const nw = clamp(Math.round(startW + dw), 120, 1200);
        const nh = clamp(Math.round(startH + dh), 80, 1200);
        el.style.width = nw + 'px'; el.style.height = nh + 'px';
      };
      const onUp = ()=>{
        this._setGestureActive(false);
        if (!resizing) return; resizing=false;
        // **הנקודה היחידה שבה הכוונה מתעדכנת.** כאן המלבן המוצג *הוא*
        // הבחירה של המשתמש, ולכן הקריאה ממנו נכונה — בשונה מכל שאר
        // מסלולי השמירה, שרצים על גודל שאולי הוקטן להתאמת מסך.
        try {
          const r = el.getBoundingClientRect();
          this._setSizeIntent(el, r.width, r.height);
        } catch(_) {}
        // **הכוונה נקבעה — עכשיו מצמידים את המוצג.** ``onMove`` חוסם את
        // הרוחב ל-120..1200 בלי שום מודעות לגבולות, ולכן פתק שהוגדל ליד
        // הקצה גלש מעבר לו ואף אחד לא הצמיד עד אירוע ``resize``/גלילה —
        // שבלוח אין. נמדד בכרומיום: גלישה של 54px, עם ידית שינוי הגודל
        // עצמה מחוץ לחלון, כלומר אי אפשר לכווץ בחזרה.
        //
        // קריאה אחת מכסה את שלושת המצבים, כי הם כבר מאוחדים: המשטח מצמצם
        // לרוחב המשטח, המעוגן לרוחב אזור התצוגה, והצף עובר ל-
        // ``_fitAndClampToViewport``. ``reflow: false`` כי הענף הצף *הוא*
        // אותה פונקציה — קריאה נוספת היא עבודה כפולה.
        //
        // הסדר קובע: הכוונה נכתבת לפני, ולכן מה שהמשתמש בחר נשמר; המיקום
        // נקרא ב-``_notePayloadFromEl`` אחרי, ולכן מה שנשמר הוא המוצמד.
        try {
          const entry = this._getEntry(el);
          if (entry && entry.data) this._applyPositionMode(el, entry.data, { reflow: false });
        } catch(_) {}
        const payload = this._notePayloadFromEl(el);
        this._queueSave(el, payload); this._flushFor(el);
        // פתק שגדל כלפי מטה מאריך את המשטח, בדיוק כמו פתק שנגרר לשם
        this._updateSurfaceExtent();
      };
      // מגע שנקטע: הגודל חוזר, בלי שמירה ובלי לגעת בכוונה (``_setGestureActive``).
      const onCancel = ()=>{
        this._setGestureActive(false);
        if (!resizing) return;
        resizing = false;
        el.style.width = startStyleWidth;
        el.style.height = startStyleHeight;
      };
      try { handle.style.touchAction = 'none'; } catch(_) {}
      // דרך ``_on``, מאותו נימוק בדיוק כמו ב-``_enableDrag``.
      handle.addEventListener('mousedown', onDown);
      this._on(window, 'mousemove', onMove, { passive: false });
      this._on(window, 'mouseup', onUp);
      handle.addEventListener('touchstart', onDown, { passive: false });
      this._on(window, 'touchmove', onMove, { passive: false });
      this._on(window, 'touchend', onUp);
      this._on(window, 'touchcancel', onCancel);
    }

    _queueSave(el, fragment){
      const id = el.dataset.noteId;
      // **בפתק שנפתח מעל עמוד המיקום אינו נשמר**, והגודל כן. הפתק נפתח במרכז המסך בכל פעם
      // (``openOverlayNote``), ולכן גרירה שם היא לרגע הזה בלבד; שמירה שלה הייתה דורסת את
      // ``position_x``/``position_y`` — ובפתק לוח נעוץ, את המקום שלו בלוח. זה המקום היחיד שכל
      // מסלולי השמירה — גרירה, שינוי גודל, הצמדה — עוברים בו, ולכן הכלל כתוב פעם אחת.
      if (this.overlayMode && fragment && 'position' in fragment) {
        fragment = Object.assign({}, fragment);
        delete fragment.position;
        if (!Object.keys(fragment).length) return;
      }
      // **פתק שטיוטה מהאחסון מחכה בו להחלטה אינו מכניס טקסט לתור** (``_restoreHeldDraft``). התיבה והשם נעולים שם, ולכן
      // טקסט שמגיע לכאן אינו הקלדה של המשתמש — והוא היה יוצא לשרת ברגע שההחלטה משחררת את הפתק. זה המקום שכל עריכה
      // עוברת בו, ולכן הכלל כתוב כאן. הזזה, גודל וצבע נכנסים לתור כרגיל, ויוצאים אחרי ההחלטה.
      const waiting = this.notes.get(String(id));
      if (waiting && waiting.heldDraft && fragment
          && (Object.prototype.hasOwnProperty.call(fragment, 'content') || Object.prototype.hasOwnProperty.call(fragment, 'title'))) {
        console.warn('sticky note: text reached the save queue while a kept draft is waiting for a decision — not queued', id);
        fragment = Object.assign({}, fragment);
        delete fragment.content;
        delete fragment.title;
        if (!Object.keys(fragment).length) return;
      }
      // **בלי ``prev_updated_at`` בתור.** האסימון מצורף ברגע השליחה, מהבסיס של אותו רגע
      // (``_withToken``): הוא זז כשהבסיס מתיישר (שמירה שאושרה, עדכון שהוחל, "התעלם"), ואסימון
      // שנלכד בתור לפני כן היה ישן כבר כשהבקשה יוצאת.
      const pending = Object.assign({}, this._pending.get(id) || {}, fragment || {});
      delete pending.prev_updated_at;
      this._pending.set(id, pending);
      this._syncEntryFromFragment(id, pending);
      // עריכה בזמן שבחירה ממתינה — השמירה לשרת מוחזקת, והטיוטה בדפדפן מתעדכנת (``_syncHeldDraft``).
      const heldEntry = this.notes.get(String(id));
      if (heldEntry && heldEntry.remote) this._syncHeldDraft(heldEntry);
      // advance per-note pending version to avoid dropping newer edits after batch
      try {
        const nextSeq = (this._pendingSeq.get(id) || 0) + 1;
        this._pendingSeq.set(id, nextSeq);
      } catch(_) {}
      this._saveDebounced();
      this._ensureBackgroundAutoFlush();
    }

    /**
     * **השמירה כשהלשונית מוסתרת או נסגרת** — כל פתק שיש לו שמירה בתור יוצא **פעם אחת**, דרך המסלול הרגיל
     * (``_sendUpdate``): נרשם כשמירה באוויר, נזכר כשלא אושר, וה-``fetch`` שלו הוא ``keepalive`` כשהגוף נכנס
     * במכסה (``sendSaveRequest``) — אז הוא ממשיך גם אחרי שהעמוד נסגר. גוף שאינו נכנס יוצא בבקשה רגילה, והטקסט
     * שלו נשמר גם כטיוטה בדפדפן (``_persistDraftsThatWontSurviveClose``, מיד אחרי השליחה כאן).
     *
     * **עד נובמבר 2026 אותו מטען יצא כאן פעמיים:** ``PUT`` עם ``keepalive`` מכאן, ו-``_performSaveBatch``
     * מיד אחריו (``_flushDebounceTimer``), שניהם עם אותו אסימון. אחד מהם קיבל 409, והפיוס ראה בשרת את
     * הטקסט שהשני כתב — טקסט שאינו "שמירה שלנו שעוד לא אושרה", כי השליחה מכאן לא נזכרה — והציג למשתמש
     * שחזר ללשונית "יש עדכון חדש" על הטקסט שלו עצמו. ושמירה שכבר באוויר נשלחה כאן שוב.
     *
     * לא יוצאים כאן: פתק מוחזק (``_isSaveHeld``) — כשעדכון מהשרת מחכה בו להחלטה, האזהרה בסגירה מגינה עליו, ושליחה
     * הייתה נדחית ממילא ב-409; וכשטיוטה מהאחסון מחכה בו להחלטה, הסתרה, סגירה וניווט אינם שולחים ממנו כלום ואינם
     * משחררים אותו (``_restoreHeldDraft``); ופתק שיש לו שמירה באוויר — היא כבר יצאה, ומה שהוקלד אחריה יוצא כשהיא נגמרת. אם העמוד נסגר בתוך
     * זמן הסבב של השמירה ההיא, מה שהוקלד אחריה אינו נשלח — ונשאר כטיוטה בדפדפן (``_persistDraftsThatWontSurviveClose``).
     */
    _flushPendingKeepalive(){
      if (!this._pending || !this._pending.size) return;
      for (const [id, data] of Array.from(this._pending.entries())) {
        if (!data || this._isSaveHeld(id) || this._inFlight.has(String(id))) continue;
        if (!this.notes.has(String(id))) { this._dropOrphanSave(id); continue; }
        const seqAtSend = this._pendingSeq.get(id) || 0;
        this._pending.delete(id);
        try {
          this._sendUpdate(id, data, seqAtSend);
        } catch(err) {
          // ``_sendUpdate`` אינו זורק (הבקשה נתפסת בתוכו) — זו רשת ביטחון לחריגה סינכרונית, שמחזירה את המטען.
          console.warn('sticky note: lifecycle save failed', id, err);
          this._restorePending(id, data);
        }
      }
    }

    _clonePayload(data){
      if (!data || typeof data !== 'object') return data;
      try {
        return JSON.parse(JSON.stringify(data));
      } catch(_) {
        const shallow = Object.assign({}, data);
        try {
          if (data.position && typeof data.position === 'object') {
            shallow.position = Object.assign({}, data.position);
          }
        } catch(_) {}
        try {
          if (data.size && typeof data.size === 'object') {
            shallow.size = Object.assign({}, data.size);
          }
        } catch(_) {}
        return shallow;
      }
    }

    /**
     * ``flight`` — ``{keepalive}`` של הבקשה שנושאת את השמירה (``sendSaveRequest``): ``false`` אומר שהיא לא
     * תמשיך אחרי סגירת העמוד, ו-``_hasHeldLocalEdits`` ו-``_persistDraftsThatWontSurviveClose`` שואלים אותו.
     */
    _registerInFlight(id, data, promise, flight){
      let snapshot = null;
      try {
        snapshot = this._clonePayload(data);
      } catch(_) {
        snapshot = data;
      }
      this._inFlight.set(id, { data: snapshot, promise, flight: flight || null });
      if (promise && typeof promise.finally === 'function') {
        promise.finally(() => {
          const current = this._inFlight.get(id);
          if (current && current.promise === promise) {
            this._inFlight.delete(id);
            if ((!this._pending || this._pending.size === 0) && (!this._inFlight || this._inFlight.size === 0)) {
              this._stopBackgroundAutoFlush();
            } else if (this._pending.has(id) && !this._destroyed) {
              // עריכה שהוקלדה בזמן שהשמירה הייתה באוויר חיכתה לה (שמירה אחת בכל רגע לכל פתק) — עכשיו
              // היא יוצאת, עם האסימון שהשמירה הזו החזירה.
              this._saveDebounced();
              this._ensureBackgroundAutoFlush();
            }
            // פתק שהשרת כבר אישר שעזב, ונשאר במסך רק בגלל העבודה עליו — אולי היא נגמרה עכשיו.
            this._completeLeaveIfDone(id).catch((err) => {
              // הקריאה שמכריעה לא הסתיימה — הפתק נשאר, והדגימה תנסה שוב (``_applyVersions``). נרשם, כי זה לא צפוי.
              console.warn('sticky note: checking a note that left before removing it failed', id, err);
            });
          }
        }).catch(() => { /* הכשל עצמו מטופל אצל מי שממתין להבטחה; כאן רק הניקוי */ });
      }
    }

    /**
     * האסימון של הפתק — ``el.dataset.updatedAt``, הרשומה והבסיס, יחד. **נקרא רק כשהעותק המקומי מתיישר
     * עם הגרסה שהאסימון מתאר** (``_onSaveConfirmed``, ``_reconcileServerNote``, "עדכן"/"התעלם",
     * ``_applyServerContent``): אסימון שזז בלי זה הוא מה שמאפשר לשמירה הבאה לדרוס.
     */
    _setNoteUpdatedAt(id, iso){
      if (!iso) return;
      const entry = this.notes.get(id);
      if (!entry) return;
      if (entry.el) entry.el.dataset.updatedAt = String(iso);
      if (entry.data && typeof entry.data === 'object') entry.data.updated_at = iso;
      this._noteBase(entry).updated_at = String(iso);
    }

    /**
     * המטען לשליחה, עם האסימון של הבסיס **ברגע השליחה** — ראו ``_queueSave``.
     *
     * **בלי רשומה — ``null``, והמטען אינו נשלח.** האסימון חי בבסיס של הפתק, ומטען בלי אסימון עובר בשרת
     * בלי בדיקת התנגשות — כלומר דורס כל מה שהשתנה. פתק יורד מהמנהל רק כשאין לו שמירה בתור או החלטה
     * פתוחה, ו-``_removeNoteLocally`` מוציא את מה שנשאר מהתור, ולכן מטען בלי רשומה הוא באג — והתשובה
     * עליו היא לא לשלוח, לא לשלוח בלי הגנה (``silent-fallback-to-worse-path``).
     */
    _withToken(id, data){
      const entry = this.notes.get(String(id));
      if (!entry) return null;
      const out = Object.assign({}, data || {});
      delete out.prev_updated_at;
      const token = this._noteBase(entry).updated_at;
      if (token) out.prev_updated_at = token;
      return out;
    }

    /** מטען שנשאר בתור לפתק שאינו במנהל — יוצא מהתור, בלי שליחה. ראו ``_withToken``. */
    _dropOrphanSave(id){
      const key = String(id);
      if (this._pending.has(key)) {
        console.error('sticky note: a queued save for a note that is no longer here was dropped, not sent without its token', key);
      }
      this._pending.delete(key);
      this._pendingSeq.delete(key);
    }

    /**
     * **409 על שמירה — ההכרעה במקום אחד, לשני מסלולי השמירה** (``_sendUpdate``, ``_performSaveBatch``).
     *
     * 409 אומר שהפתק השתנה בשרת מאז האסימון שלנו. עד נובמבר 2026 הלקוח שלח שוב את אותו מטען עם
     * האסימון שבתשובה — כלומר דרס את מה שהשתנה (ובמסלול המרוכז: השאיר את המטען בתור עם האסימון החדש,
     * לדריסה בשמירה הבאה). עכשיו המטען חוזר לתור ומוחזק, הפתק נמשך מהשרת, ו**הפיוס מכריע**: שינוי שלנו
     * שנחת (תשובה שאבדה, שתי שמירות באוויר) מיישר את הבסיס, והמטען נשלח שוב עם האסימון הטרי; שינוי
     * זר בשדה שהמשתמש לא נגע בו — מוחל, ואז אותו דבר; ושינוי זר בשדה שהמשתמש שינה — התראה, ושום
     * דבר לא נכתב עד שהוא בוחר. גם מטען בלי שדות עריכה (הזזה, גודל, צבע) עובר כאן: שליחה שלו עם
     * האסימון שבתשובה הייתה מצליחה, והאסימון שחוזר ממנה היה מתיישב על טקסט מקומי שנשען על גרסה ישנה.
     */
    async _resolveSaveConflict(id, payload){
      const key = String(id);
      const entry = this.notes.get(key);
      this._restorePending(key, payload);
      if (!entry) return false;
      if (entry.resolving) return false;   // הכרעה אחת בכל רגע; המטען כבר בתור
      entry.resolving = true;
      let res = null;
      try {
        res = await this._fetchServerNote(key);
      } finally {
        entry.resolving = false;
      }
      if (this._destroyed || this.notes.get(key) !== entry) return false;
      if (res.ok) {
        const outcome = this._reconcileServerNote(res.note, 'conflict', res.seq);
        if (outcome !== 'notified' && this._pending.has(key)) {
          this._saveDebounced();
          this._ensureBackgroundAutoFlush();
        }
        return outcome !== 'notified';
      }
      if (res.status === 404) {
        // הפתק נמחק בשרת. מה שבתור לא יישמר לעולם — הסימון הגלוי של כשל השמירה אומר את זה.
        this._markSaveFailed(key);
        this._markServerGone(key);
        this._pending.delete(key);
        this._offlineSaveAnswered(key, 'rejected');
        return false;
      }
      // הקריאה נכשלה — "לא ידוע". המטען בתור, וה-auto-flush ינסה שוב (ושוב יגיע לכאן אם עדיין 409).
      console.warn('sticky note: reading the note after a save conflict failed', key, res.status);
      this._ensureBackgroundAutoFlush();
      return false;
    }

    // החזרת מטען **ישן** לתור אחרי כשל — וכאן ה**קיים** מנצח.
    //
    // זה השורש של אובדן תוכן שנמדד: ``_flushFor`` מוציא את המטען מהתור
    // לפני שהוא ממתין לרשת, ואם המשתמש הקליד בזמן ההמתנה נוצרה רשומה
    // חדשה. המיזוג הקודם (``_mergePending``) עשה ``Object.assign(חדש, ישן)`` —
    // כלומר הישן דרס את מה שהמשתמש בדיוק כתב.
    //
    // ``_mergePending`` שירת גם את הכוונה ההפוכה — אסימון טרי מתשובת 409 שחייב לדרוס את מה שבתור —
    // ומאז נובמבר 2026 אין בה צורך: האסימון אינו נשמר בתור, ומצורף ברגע השליחה (``_withToken``).
    _restorePending(id, payload){
      if (!id || !payload) return;
      // פתק שירד מהמנהל בזמן שהשמירה הייתה באוויר (נמחק, או שהשרת אישר שעזב) — המטען אינו חוזר לתור:
      // בלי רשומה אין לו אסימון, ושליחה בלעדיו הייתה דורסת (``_withToken``).
      if (!this.notes.has(String(id))) {
        console.warn('sticky note: a failed save of a note that is no longer here is not retried', String(id));
        return;
      }
      const restored = this._clonePayload(payload) || {};
      const existing = this._pending.get(id);
      // שדות מהעריכה החדשה גוברים; הישן רק ממלא מה שחסר
      const next = existing
        ? Object.assign(restored, this._clonePayload(existing) || {})
        : restored;
      this._pending.set(id, next);
      this._syncEntryFromFragment(id, next);
      try { this._saveDebounced(); } catch(_) {}
      this._ensureBackgroundAutoFlush();
    }

    _sendUpdate(id, data, seqAtSend){
      const original = this._clonePayload(data) || {};
      delete original.prev_updated_at;
      const url = `/api/sticky-notes/note/${encodeURIComponent(id)}`;
      // ההחלטה על ``keepalive`` נרשמת כאן, ונשמרת עם השמירה שבאוויר (``_registerInFlight``) — ראו ``sendSaveRequest``.
      const flight = { keepalive: null };
      const send = (payloadObj) => sendSaveRequest(url, 'PUT', payloadObj, flight);

      const attempt = async () => {
        // **העצירה נאכפת גם כאן, ברגע האחרון לפני הבקשה.** כל מי שקורא לכאן כבר שאל (``_isSaveHeld``), אבל פתק מוחזק —
        // ובפרט פתק שטיוטה מחכה בו להחלטה — אינו שולח כלום גם כשמישהו לא שאל, או שהמצב השתנה אחרי שהוא שאל. המטען
        // חוזר לתור, ויוצא כשהפתק משתחרר.
        if (this._isSaveHeld(id)) {
          this._restorePending(id, original);
          return false;
        }
        const withToken = this._withToken(id, original);
        if (!withToken) {
          this._dropOrphanSave(id);
          return false;
        }
        // נזכר לפני השליחה: אם התשובה תלך לאיבוד, הגוף שבשרת יזוהה כשלנו (``_rememberUnconfirmed``).
        const snap = this._rememberUnconfirmed(id, original, withToken.prev_updated_at);
        // **האם הבקשה הושלמה** — רק חריגה מ-``send`` היא בקשה שלא הושלמה (רשת, תקרת זמן), כלומר ניתוק. חריגה בעיבוד התשובה
        // היא באג, ו"אין חיבור לשרת" עליה היה מסתיר אותו (R10).
        let answered = false;
        try {
          const { resp, json } = await send(withContentB64(withToken));
          answered = true;
          // 409 נושא שני מובנים שונים לגמרי, ורק ``error`` מבדיל ביניהם. שם תפוס לא ייפתר לעולם
          // בניסיון חוזר — הוא דורש שהמשתמש יבחר שם אחר. התנגשות גרסה — ``_resolveSaveConflict``.
          if (resp.status === 409 && json && json.error === 'duplicate_title') {
            this._forgetUnconfirmed(id, snap);
            this._markTitleConflict(id, true);
            if ((this._pendingSeq.get(String(id)) || 0) === (seqAtSend || 0)) {
              this._pending.delete(String(id));
            }
            this._offlineSaveAnswered(id, 'rejected');
            return false;
          }
          if (resp.status === 409) {
            // השרת לא כתב כלום, ולכן המטען אינו "שמירה שאולי נחתה".
            this._forgetUnconfirmed(id, snap);
            return await this._resolveSaveConflict(id, original);
          }
          if (!resp.ok) {
            this._markSaveFailed(id);
            // ניתוק או תשובה של השרת — ``_offlineSaveFailed`` מכריע (ההודעה "אין חיבור לשרת").
            this._offlineSaveFailed(id, original, resp.status);
            if (!this._isPermanentFailure(resp.status)) {
              // כשל זמני — מחזירים לתור, אבל בלי לדרוס עריכה חדשה יותר. ``snap`` נשאר: 5xx יכול
              // להגיע אחרי שהשרת כבר כתב.
              this._restorePending(id, original);
            } else {
              this._forgetUnconfirmed(id, snap);
              if (Number(resp.status) === 404) this._markServerGone(id);
              if ((this._pendingSeq.get(String(id)) || 0) === (seqAtSend || 0)) {
                // כשל סופי לא ינוסה שוב — אבל רק אם לא הוקלד משהו חדש בינתיים. מחיקה עיוורת כאן
                // מוחקת בדיוק את מה שהמשתמש כתב.
                this._pending.delete(String(id));
              }
            }
            return false;
          }
          this._onSaveConfirmed(id, original, json && json.updated_at, snap);
          this._clearSaveFailed(id);
          // רק אם השם עצמו הוא מה שנשמר. שמירה מוצלחת של גרירה או שינוי גודל אינה אומרת דבר על
          // השם — הוא נשאר תפוס בשרת — וניקוי הסימון כאן היה מציג "נשמר" על שדה שהשרת לא קיבל.
          if ('title' in original) this._markTitleConflict(id, false);
          // ומאותה סיבה "הפתק נשמר" רק כשהתוכן או השם הם מה שנשמר, ושום טקסט חדש יותר לא מחכה (``_offlineSaveConfirmed``).
          this._offlineSaveConfirmed(id, original);
          return true;
        } catch(err) {
          // כשל רשת — "לא ידוע": השרת אולי כתב. ``snap`` נשאר, והמטען חוזר לתור.
          console.warn('save note failed', id, err);
          this._markSaveFailed(id);
          this._restorePending(id, original);
          if (!answered) this._offlineSaveFailed(id, original, null);
          return false;
        }
      };

      const promise = attempt();
      this._registerInFlight(id, original, promise, flight);
      return promise;
    }

    async _performSaveBatch(){
      try {
        if (!this._pending || this._pending.size === 0) {
          if (!this._inFlight || this._inFlight.size === 0) {
            this._stopBackgroundAutoFlush();
          }
          return;
        }
      } catch(_) {}
      // **בפירוק אין שליחה מכאן** — ``destroy`` מרוקן את התור בעצמו (``_flushAll``), ואחריו המנהל מת: טיימר
      // שנדרך מכשל של שמירה אחרונה לא יחיה אותו.
      if (this._destroyed) return;
      // מה נשאר בתור: פתק שעדכון מהשרת מחכה בו להחלטה, או שבודקים בו עכשיו 409 (``_isSaveHeld``); ופתק
      // **שיש לו שמירה באוויר** — שמירה אחת בכל רגע לכל פתק. שתי שמירות של אותו פתק עם אותו אסימון יכלו
      // להגיע לשרת בסדר הפוך: החדשה נשמרת, הישנה מקבלת 409 — והפיוס, שרואה את החדשה כבסיס, היה שולח את
      // הישנה שוב מעליה. מה שבתור יוצא כשהשמירה שבאוויר נגמרת (``_registerInFlight``). ומטען של פתק
      // שאינו במנהל יוצא מהתור בלי שליחה (``_withToken``).
      const entries = [];
      for (const [id, fragment] of Array.from(this._pending.entries())) {
        if (!this.notes.has(String(id))) { this._dropOrphanSave(id); continue; }
        if (this._isSaveHeld(id) || this._inFlight.has(String(id))) continue;
        entries.push([id, fragment]);
      }
      if (!entries.length) return;
      // capture snapshot with versions to avoid dropping newer edits queued during flight
      const built = entries.map(([id, fragment]) => {
        const payload = this._clonePayload(fragment) || {};
        delete payload.prev_updated_at;
        const withToken = this._withToken(id, payload);
        return {
          id: String(id),
          seq: (this._pendingSeq.get(String(id)) || 0),
          payload,
          withToken,
          // נזכר לפני השליחה, עם האסימון שהיא נושאת — ראו ``_rememberUnconfirmed``.
          sent: this._rememberUnconfirmed(id, payload, withToken && withToken.prev_updated_at),
        };
      });
      // **העצירה נאכפת שוב כאן, ברגע האחרון לפני הבקשה** — גם אחרי שהמטענים כבר נבנו. פתק שנעצר בינתיים (טיוטה מחכה
      // בו להחלטה, או עדכון מהשרת) יוצא מהבקשה, והמטען שלו נשאר בתור; שאר הפתקים יוצאים כרגיל. השמירה שלו לא יצאה,
      // ולכן היא גם אינה "שמירה שלנו שעוד לא אושרה".
      const snapshots = [];
      for (const s of built) {
        if (this._isSaveHeld(s.id)) { this._forgetUnconfirmed(s.id, s.sent); continue; }
        snapshots.push(s);
      }
      if (!snapshots.length) return;
      const batchPayload = snapshots.map(s => Object.assign({ id: s.id }, withContentB64(s.withToken)));
      const url = `/api/sticky-notes/batch`;
      // הבקשה המרוכזת **נרשמת כשמירה באוויר לכל פתק שבה**, בדיוק כמו ``_sendUpdate`` — אחרת ``_flushFor``
      // (יציאה מעריכה, סימון משימה, העברה לארכיון) היה שולח את אותו פתק שוב במקביל לה.
      // ההחלטה על ``keepalive`` אחת לבקשה כולה, ונרשמת לכל פתק שבה — ראו ``sendSaveRequest``.
      const flight = { keepalive: null };
      const run = async () => {
        let usedBatch = false;
        try {
          const { resp, json } = await sendSaveRequest(url, 'POST', { updates: batchPayload }, flight);
          if (resp.ok) {
            if (json && json.ok && Array.isArray(json.results)) {
              usedBatch = true;
              for (const result of json.results) {
                const id = String(result.id || '');
                if (!id) continue;
                const snap = snapshots.find(s => s.id === id) || null;
                const currentSeq = (this._pendingSeq.get(id) || 0);
                if (result.ok) {
                  this._onSaveConfirmed(id, snap ? snap.payload : null, result.updated_at, snap && snap.sent);
                  this._clearSaveFailed(id);
                  // כמו במסלול הבודד: רק שמירה שכללה שם מנקה את הסימון
                  if (snap && snap.payload && 'title' in snap.payload) this._markTitleConflict(id, false);
                  // וגם "הפתק נשמר" — באותה הכרעה של המסלול הבודד (``_offlineSaveConfirmed``).
                  this._offlineSaveConfirmed(id, snap ? snap.payload : null);
                  // clear pending only if no newer edits arrived during request
                  if (snap && currentSeq === snap.seq) {
                    this._pending.delete(id);
                  }
                } else if (Number(result.status) === 409 && result.error === 'duplicate_title') {
                  // שם תפוס — לא התנגשות גרסה, ולכן לא חוזר לתור
                  if (snap) this._forgetUnconfirmed(id, snap.sent);
                  this._markTitleConflict(id, true);
                  if (snap && currentSeq === snap.seq) this._pending.delete(id);
                  this._offlineSaveAnswered(id, 'rejected');
                } else if (Number(result.status) === 409) {
                  // התנגשות גרסה — אותה הכרעה של המסלול הבודד (``_resolveSaveConflict``). השרת לא כתב.
                  if (snap) {
                    this._forgetUnconfirmed(id, snap.sent);
                    await this._resolveSaveConflict(id, snap.payload);
                  }
                } else {
                  this._markSaveFailed(id);
                  // אותה הכרעה של המסלול הבודד: ניתוק או תשובה של השרת — ``_offlineSaveFailed``.
                  this._offlineSaveFailed(id, snap ? snap.payload : null, result.status);
                  if (this._isPermanentFailure(result.status)) {
                    // 400 לא יתוקן בניסיון חוזר. מפסיקים לנסות ומשאירים את
                    // הסימון הגלוי — אבל רק אם לא הוקלד משהו חדש בינתיים,
                    // בדיוק כמו במסלול ההצלחה.
                    if (snap) this._forgetUnconfirmed(id, snap.sent);
                    if (Number(result.status) === 404) this._markServerGone(id);
                    if (snap && currentSeq === snap.seq) {
                      this._pending.delete(id);
                    }
                  } else if (snap) {
                    // כשל זמני – מחזירים את התמונה, בלי לדרוס עריכה חדשה
                    this._restorePending(id, snap.payload);
                  }
                }
              }
            }
          }
        } catch(err) {
          // הבקשה המרוכזת נכשלה כולה (רשת, גוף פגום) — המסלול הבודד שמתחת שולח כל פתק לחוד, ולכן אין כאן
          // מה לדווח. מה שנזכר כ"שלא אושר" נשאר: ייתכן שהשרת כתב לפני שהחיבור נפל.
        }
        if (!usedBatch) {
          // Fallback to per-note PUT
          for (const [id] of entries){
            const current = this._pending.get(id);
            if (!current || this._isSaveHeld(id)) continue;
            // גרסת התור נלקחת **לפני** המחיקה, ומועברת הלאה — בדיוק כמו
            // ב-``_flushFor``. בלעדיה ``seqAtSend`` היה ``undefined``, כל
            // ההשוואות בענפי הכשל נפלו על 0, והשומר "אל תמחק עריכה חדשה
            // יותר" לא היה יכול להתאים לעולם.
            const seqAtSend = this._pendingSeq.get(id) || 0;
            this._pending.delete(id);
            await this._sendUpdate(id, current, seqAtSend);
          }
        }
      };
      const promise = run();
      for (const s of snapshots) this._registerInFlight(s.id, s.payload, promise, flight);
      await promise;
      if ((!this._pending || this._pending.size === 0) && (!this._inFlight || this._inFlight.size === 0)) {
        this._stopBackgroundAutoFlush();
      }
    }

    /**
     * שולח עכשיו את מה שבתור לפתק, וממתין לו. **מחזיר אם הפתק "סגור"** — אין לו שמירה בתור או באוויר,
     * ואין בו החלטה פתוחה. מי שעומד להוריד את הפתק מהמסך בודק את התשובה (``_settleBeforeLeaving``):
     * שמירה שנכשלה או עדכון שמחכה להחלטה הם סיבה לא לצאת, ולא פרט שאפשר לבלוע (K11).
     *
     * **שמירה אחת בכל רגע לכל פתק.** שמירה שכבר באוויר — בודדת או מרוכזת — קודמת: ממתינים לה, ורק אחר
     * כך שולחים את מה שהצטבר בתור, עם האסימון שהיא החזירה. ההמתנה חסומה, כי לכל שמירה יש תקרת זמן
     * (``saveRequestSignal``).
     */
    async _flushFor(el){
      const id = el.dataset.noteId;
      for (let round = 0; round < FLUSH_WAIT_ROUNDS; round++) {
        const flight = this._inFlight.get(id);
        if (!flight || !flight.promise || typeof flight.promise.then !== 'function') break;
        try { await flight.promise; } catch(_) { /* הכשל של השמירה ההיא טופל אצלה — כאן רק מחכים לה */ }
      }
      // עדכון מהשרת מחכה בפתק להחלטה — השמירה מוחזקת (``_isSaveHeld``), ונשלחת אחרי הבחירה. ושמירה שעדיין
      // באוויר אחרי ההמתנה — מה שבתור יוצא כשהיא נגמרת (``_registerInFlight``).
      const data = this._pending.get(id);
      if (data && !this._isSaveHeld(id) && !this._inFlight.has(String(id))) {
        // גרסת התור ברגע השליחה. כל עריכה נוספת מקדמת אותה, וכך אפשר
        // לדעת בכשל אם מה שבתור הוא עדיין מה ששלחנו או משהו חדש יותר.
        const seqAtSend = this._pendingSeq.get(id) || 0;
        this._pending.delete(id);
        await this._sendUpdate(id, data, seqAtSend);
      }
      if ((!this._pending || this._pending.size === 0) && (!this._inFlight || this._inFlight.size === 0)) {
        this._stopBackgroundAutoFlush();
      }
      // "סגור" = השרת מחזיק את מה שבמסך. לא רק "אין מה לשלוח": שמירה שנדחתה כבר אינה בתור, והטקסט שלה עדיין
      // לא בשרת (``_hasUnsavedLocalEdits``).
      return !this._hasUnsavedLocalEdits(id) && !this._isSaveHeld(id);
    }

    /**
     * **לפני שפתק יורד מהמסך** — סגירה של פתק מעל עמוד, העברה לארכיון, הסרה מעמוד הקבצים. מה שבתור נשלח
     * (שני סבבים, כמו ``_flushAll``: 409 שהוכרע מחזיר את המטען לתור לשליחה נוספת), והתשובה אומרת אם
     * מותר לצאת: ``'ok'``; ``'held'`` — עדכון מהשרת מחכה להחלטה בפתק; ``'draft'`` — טיוטה מהאחסון מחכה בו להחלטה
     * (``_heldReason``); ``'unsaved'`` — שמירה נכשלה.
     *
     * **פתק לא יורד עם שינוי שהשרת לא קיבל, או עם החלטה פתוחה** (הכרעת המשתמש). האסימון של המטען חי
     * בבסיס של הפתק, ופתק שירד מהמנהל היה משאיר בתור מטען בלי אסימון — כלומר מטען שדורס בשרת את מה
     * שהשתנה. ומי שעוצר אומר למשתמש למה (``_explainCannotLeave``).
     */
    async _settleBeforeLeaving(el){
      const id = el && el.dataset ? String(el.dataset.noteId || '') : '';
      if (!id) return 'ok';
      let settled = false;
      for (let round = 0; round < 2 && !settled; round++) {
        if (this._isSaveHeld(id)) break;
        try { settled = await this._flushFor(el); } catch(err) {
          console.warn('sticky note: flushing before leaving failed', id, err);
          settled = false;
        }
      }
      if (this._isSaveHeld(id)) return this._heldReason(id);
      return this._hasUnsavedLocalEdits(id) ? 'unsaved' : 'ok';
    }

    /** למה הפתק נשאר במסך — הודעה למשתמש, בעברית. ``action``: מה הוא ניסה לעשות. */
    _explainCannotLeave(why, action){
      const messages = {
        held: `יש עדכון חדש לפתק שמחכה להחלטה שלך — בחרו "עדכן" או "התעלם", ואז אפשר ${action}.`,
        draft: `יש לפתק טיוטה מקומית שמחכה להחלטה שלך — בחרו "שמור טיוטה" או "ותר על הטיוטה", ואז אפשר ${action}.`,
        unsaved: `השינויים בפתק עוד לא נשמרו, ולכן עוד אי אפשר ${action}. נסו שוב בעוד רגע.`,
      };
      this._notify(messages[why] || messages.unsaved, (why === 'held' || why === 'draft') ? 'info' : 'error');
    }

    _ensureBackgroundAutoFlush(){
      try {
        // מנהל שהתפרק אינו דורך טיימר חדש — שמירה אחרונה שנכשלה בזמן הפירוק הייתה מחיה אותו.
        if (this._autoFlushTimer || this._destroyed) return;
        this._autoFlushTimer = setInterval(() => {
          this._runAutoFlushTick();
        }, AUTO_SAVE_FORCE_INTERVAL_MS);
      } catch(err) {
        console.warn('sticky note: failed to start auto flush interval', err);
      }
    }

      _stopBackgroundAutoFlush(){
        if (!this._autoFlushTimer) return;
        if ((this._pending && this._pending.size > 0) || (this._inFlight && this._inFlight.size > 0)) return;
      try {
        clearInterval(this._autoFlushTimer);
      } catch(_) {}
      this._autoFlushTimer = null;
      this._autoFlushBusy = false;
    }

    _flushDebounceTimer(){
      if (!this._saveDebounced) return;
      try {
        let maybePromise = null;
        if (typeof this._saveDebounced.flush === 'function') {
          maybePromise = this._saveDebounced.flush();
        }
        const isPromise = maybePromise && typeof maybePromise.then === 'function';
        if (!isPromise && this._pending && this._pending.size > 0) {
          maybePromise = this._performSaveBatch();
        }
        if (maybePromise && typeof maybePromise.then === 'function') {
          maybePromise.catch(err => console.warn('sticky note: flush promise rejected', err));
        }
      } catch(err) {
        console.warn('sticky note: debounce flush failed', err);
      }
    }

    _runAutoFlushTick(){
      try {
        if (this._autoFlushBusy) return;
        if (!this._pending || this._pending.size === 0) {
          this._stopBackgroundAutoFlush();
          return;
        }
        this._autoFlushBusy = true;
        let op = null;
        try {
          if (this._saveDebounced && typeof this._saveDebounced.flush === 'function') {
            op = this._saveDebounced.flush();
          }
          if ((!op || typeof op.then !== 'function') && this._pending && this._pending.size > 0) {
            op = this._performSaveBatch();
          }
        } catch(err) {
          console.warn('sticky note: auto flush invoke failed', err);
          this._autoFlushBusy = false;
          return;
        }
        if (op && typeof op.then === 'function') {
          op.catch(err => console.warn('sticky note: auto flush promise failed', err))
            .finally(() => {
              this._autoFlushBusy = false;
              if (!this._pending || this._pending.size === 0) {
                this._stopBackgroundAutoFlush();
              }
            });
        } else {
          this._autoFlushBusy = false;
          if (!this._pending || this._pending.size === 0) {
            this._stopBackgroundAutoFlush();
          }
        }
      } catch(err) {
        console.warn('sticky note: auto flush tick failed', err);
        this._autoFlushBusy = false;
      }
    }

    /**
     * × — החלון "למחוק את הפתק?", במקום ``confirm`` של הדפדפן (הכרעת המשתמש, דצמבר 2026). ``fromBtn`` הוא ה-× שנלחץ:
     * החלון צומח ממנו, והמיקוד חוזר אליו בביטול.
     *
     * **המשטח של הערכה** — אותו משטח של חלון התזכורות בבועה (``.notif-popover`` ב-``base.html``, ו-``.sticky-confirm-card``
     * ב-``sticky-notes.css`` מסביר למה), ולא משטח קשיח כמו שאר החלונות של הפתק. השורה של הפתק נושאת את הצבע שלו ואת
     * השם שבמסך — מהשדה, ולא מהרשומה, כי שם שעוד לא נשמר הוא מה שהמשתמש רואה — ואם אין שם, את ההצעה של חלון הארכיון
     * (``_suggestNoteTitle``), ואם גם היא ריקה, "פתק ללא כותרת", כמו בחלון התזכורות.
     *
     * **"מחיקה" מחכה לשרת, והחלון נשאר פתוח בזמן הזה** (הכרעת המשתמש): "מוחק…", ושני הכפתורים כבויים. הצלחה סוגרת אותו
     * דרך ``_removeNoteLocally``; כשל משאיר אותו פתוח, עם הסיבה בתוכו ו"נסו שוב". ההמתנה תחומה בזמן, כי הבקשה
     * (``_sendNoteDelete``) עוברת ב-``_apiFetch`` — בלי תקרה, בקשה תקועה הייתה משאירה את החלון כבוי עד רענון
     * (``wait-without-own-deadline``).
     * בזמן שהמחיקה בדרך ביטול אינו אפשרי: Escape ונגיעה ברקע אינם עושים כלום.
     *
     * **``<dialog>`` שנפתח ב-``showModal()``**, כמו חלון הסיכום ב-``md-summary.js``: כל השאר בעמוד אינרטי ("every node that
     * is connected to document, with the exception of the subject element and its flat tree descendants, must become
     * inert" — HTML Standard, https://html.spec.whatwg.org/multipage/interaction.html#modal-dialogs-and-inert-subtrees),
     * ולכן ``Tab`` אינו יוצא ממנו אל העמוד ואף ``×`` אחר אינו נגיש מאחוריו (אחרי הכפתור האחרון המיקוד עובר לממשק של הדפדפן
     * עצמו, וחוזר לחלון); והחלון בשכבה העליונה, ולכן נראה גם מעל מסך מלא. ``aria-modal``
     * שהיה כאן על ``div`` הבטיח לקורא מסך בדיוק את זה, בלי שזה היה נכון. **הכול בצמתים, בלי ``innerHTML``**, כמו חלון השם.
     *
     * **Escape — שני מסלולים לאותה סגירה.** ``onKey`` תופס אותו בשלב הלכידה על ``document`` ואינו מבעבע, כי בארכיון ובעמוד
     * הקבצים ``Escape`` של העמוד סוגר את הפתק הפתוח; וה-``preventDefault`` שלו מבטל גם את בקשת הסגירה של הדפדפן ("If the web
     * developer cancels the event by calling preventDefault(), then nothing further happens" — שם, ``#close-requests``).
     * ``cancel`` מטופל בכל זאת, כי בקשת סגירה מגיעה גם בדרכים אחרות; ו-``close``, כי ``cancel`` אינו תמיד ניתן לביטול
     * (``canPreventClose`` שם) — חלון שהדפדפן סגר בעצמו עובר אז את אותו ניקוי.
     */
    _openDeleteConfirm(el, fromBtn){
      const id = el && el.dataset ? String(el.dataset.noteId || '') : '';
      // **מנהל שהתחיל להתפרק אינו פותח חלון.** ``destroy`` סוגר את החלון שלו בשורה הראשונה, ואז ממתין לריקון התור — ובזמן
      // הזה הפתקים עוד במסך, ו-× שלהם עוד מגיב. חלון שנפתח אז לא היה נסגר עוד, והעמוד היה נשאר אינרטי מאחוריו עד רענון.
      if (!id || this._destroyed) return;
      const entry = this._getEntry(el);
      // **מחיקה של הפתק הזה כבר בדרך** (``entry.deleting``, ``_deleteNoteEl``) — אין חלון שני. הנעילה של הפתק ולא של החלון:
      // חלון שנסגר בזמן שהמחיקה שלו בדרך (פירוק המנהל, פתק אחר) לא היה משאיר נעילה, ו-``×`` של אותו פתק היה שולח מחיקה שנייה.
      if (entry && entry.deleting) return;
      if (openDeleteConfirm) openDeleteConfirm.close({ returnFocus: false });

      // **הכיוון מוצהר על החלון**, ולא נלקח מהעמוד: במסך מלא הוא נתלה באלמנט שבמסך מלא (``_dialogHost``), שיכול
      // להיות משמאל לימין — כמו בחלון התזכורת.
      // ``<dialog>`` על כל המסך, שקוף, ובתוכו הרקע והכרטיס — כמו שאר החלונות כאן — כדי שהצמיחה תמשיך להניע את שניהם.
      const modal = createEl('dialog', 'sticky-confirm-modal', {
        dir: 'rtl', role: 'alertdialog',
        'aria-labelledby': 'stickyDeleteConfirmTitle', 'aria-describedby': 'stickyDeleteConfirmText',
      });
      const backdrop = createEl('div', 'sticky-confirm-backdrop');
      // ``tabindex="-1"``: בזמן ההמתנה שני הכפתורים כבויים, וכפתור כבוי מאבד את המיקוד — הוא עובר לכרטיס, ולא נופל מהחלון.
      // הטבעת על הכרטיס היא של הדפדפן (``:focus-visible``), בלי כלל שמסיר אותה: מי שלחץ "מחיקה" במקלדת רואה איפה המיקוד,
      // ומי שלחץ בעכבר או במגע — לא.
      const card = createEl('div', 'sticky-confirm-card', { tabindex: '-1' });
      // ``div`` ולא ``p``: ``dark-mode.css`` צובע כל ``p`` בערכות הכהות ובמיובאות בצבע המשני (``.sticky-confirm-card``).
      const head = createEl('div', 'sticky-confirm-title');
      const icon = createEl('span', 'sticky-confirm-icon');
      icon.appendChild(buildStrokeIcon(TRASH_ICON_SHAPES));
      const title = createEl('span', 'sticky-confirm-title-text', { id: 'stickyDeleteConfirmTitle' });
      title.textContent = 'למחוק את הפתק?';
      head.appendChild(icon); head.appendChild(title);
      const row = createEl('div', 'sticky-confirm-note');
      const swatch = createEl('span', 'sticky-confirm-swatch');
      const label = createEl('span', 'sticky-confirm-name', { dir: 'auto' });
      row.appendChild(swatch); row.appendChild(label);
      // השם והצבע — מהפתק כמו שהוא עכשיו, ושוב כשהשרת משנה אותם בזמן שהחלון פתוח (``_syncDeleteConfirm``).
      const showNote = () => {
        const shown = this._deleteConfirmNote(el);
        label.textContent = shown.name;
        swatch.style.backgroundColor = shown.hex;
      };
      showNote();
      const text = createEl('div', 'sticky-confirm-text', { id: 'stickyDeleteConfirmText' });
      text.textContent = 'הפתק יימחק לגמרי, לא ניתן לשחזר.';
      const status = createEl('div', 'sticky-confirm-status', { 'aria-live': 'polite' });
      status.hidden = true;
      const actions = createEl('div', 'sticky-confirm-actions');
      // הסדר של חלון התזכורות ושל "למחוק?" בתגובה: "ביטול" ואז "מחיקה", ובעמוד מימין לשמאל — המחיקה בקצה.
      const cancel = createEl('button', 'btn btn-secondary sticky-confirm-cancel', { type: 'button' });
      cancel.textContent = 'ביטול';
      const del = createEl('button', 'btn sticky-confirm-delete', { type: 'button' });
      del.textContent = 'מחיקה';
      actions.appendChild(cancel); actions.appendChild(del);
      card.appendChild(head); card.appendChild(row); card.appendChild(text);
      card.appendChild(status); card.appendChild(actions);
      modal.appendChild(backdrop); modal.appendChild(card);

      const dlg = { el, mgr: this, busy: false, close: null, refresh: showNote };
      const close = (opts) => {
        if (openDeleteConfirm !== dlg) return;
        openDeleteConfirm = null;
        document.removeEventListener('keydown', onKey, true);
        // ``close()`` מוציא אותו מהשכבה העליונה ומשחרר את העמוד; ה-``close`` שהוא שולח מגיע לכאן, ויוצא בשורה הראשונה.
        if (modal.open && typeof modal.close === 'function') modal.close();
        modal.remove();
        if (opts && opts.returnFocus && fromBtn && fromBtn.isConnected) fromBtn.focus({ preventScroll: true });
      };
      dlg.close = close;
      const cancelByUser = () => { if (!dlg.busy) close({ returnFocus: true }); };
      const onKey = (ev) => {
        if (ev.key !== 'Escape') return;
        ev.preventDefault();
        ev.stopPropagation();
        cancelByUser();
      };
      const confirmDelete = async () => {
        // מנהל שפורק אינו שולח מחיקה חדשה — ``destroy`` סוגר את החלון לפני כל לחיצה כזו, וזו ההגנה אם לא. מחיקה שכבר יצאה
        // אינה מבוטלת.
        if (dlg.busy || this._destroyed) return;
        dlg.busy = true;
        status.hidden = true;
        status.textContent = '';
        del.disabled = true;
        cancel.disabled = true;
        del.textContent = 'מוחק…';
        card.focus({ preventScroll: true });
        let answer = null;
        try {
          answer = await this._deleteNoteEl(el);
        } catch (err) {
          // **באג, ולא תקלה של השרת** — ``_deleteNoteEl`` מחזיר כשל של רשת ושל שרת כערך ואינו זורק. זה הגבול של הלחיצה, ולכן
          // לוג מלא ומצב משלו, ולא "המחיקה נכשלה": הודעת הרשת הייתה מתייגת את הבאג כתקלה צפויה (R10), וגם אומרת שהפתק לא
          // נמחק — כשהזריקה יכולה לבוא אחרי שהשרת כבר מחק אותו. "נסו שוב" בטוח: פתק שכבר נמחק עונה 404 ויורד בשקט.
          console.error('sticky note: the delete flow threw', id, err);
          answer = { gone: false, message: 'משהו השתבש, ולא ברור אם הפתק נמחק. נסו שוב, או רעננו את העמוד.' };
        } finally {
          dlg.busy = false;
          // **גם כשמשהו זרק**, הכפתורים נדלקים: חלון שנשאר "מוחק…" לתמיד הוא בדיוק מה שהתקרה של ``_apiFetch`` מונעת.
          if (!(answer && answer.gone)) {
            del.disabled = false;
            cancel.disabled = false;
            del.textContent = 'נסו שוב';
          }
        }
        // **הצלחה סוגרת את החלון כאן**, ולא רק דרך ``_removeNoteLocally``: הוא כבר סגר אותו כשהפתק ירד, אבל מחיקה שהצליחה
        // אינה תלויה בזה — אם הפתק לא ירד דרכו (התשובה הגיעה לרשומה שכבר אינה, ``_sendNoteDelete``), החלון לא נשאר "מוחק…"
        // עם שני כפתורים כבויים. ``close`` של חלון שכבר נסגר אינו עושה כלום.
        if (answer.gone) { close({ returnFocus: false }); return; }
        // **הכשל מגיע למשתמש גם כשהחלון כבר לא שלו** — נסגר באמצע: המנהל פורק, הדפדפן סגר אותו בעצמו, או שנפתח חלון של
        // מנהל אחר. בלי זה המחיקה נכשלת בשקט, והפתק נשאר במסך בלי שאיש אמר למה (K11).
        if (openDeleteConfirm !== dlg) { this._notify(answer.message, 'error'); return; }
        status.textContent = answer.message;
        status.hidden = false;
        del.focus({ preventScroll: true });
      };
      cancel.addEventListener('click', cancelByUser);
      backdrop.addEventListener('click', cancelByUser);
      del.addEventListener('click', confirmDelete);
      modal.addEventListener('cancel', (ev) => { ev.preventDefault(); cancelByUser(); });
      modal.addEventListener('close', () => close({ returnFocus: true }));
      document.addEventListener('keydown', onKey, true);
      openDeleteConfirm = dlg;
      // ``showModal`` זורק ``InvalidStateError`` על חלון שאינו מחובר (HTML Standard, "show a modal dialog", שלב 4), ולכן
      // הוא אחרי ההוספה. דפדפן בלי ``showModal`` — הכרעה סטטית על יכולת, וגם ה-DOM המדומה בבדיקות — פותח ``open`` רגיל,
      // כמו ב-``md-summary.js``.
      this._dialogHost().appendChild(modal);
      if (typeof modal.showModal === 'function') modal.showModal();
      else modal.setAttribute('open', '');
      this._growDeleteConfirm(card, backdrop, fromBtn);
      cancel.focus({ preventScroll: true });
    }

    /**
     * החלון צומח מה-× אל מקומו במרכז — ``flip-dialog`` של finesse, דרך ``AnimUtils.morphFromRect`` והתזמונים
     * ``MOTION.morph``, ``morphContent`` ו-``morphBackdrop``, כמו "קבצים אחרונים" ב-``base.html`` וחלון הסיכום ב-``md-summary.js``.
     * החלון כבר במקומו לפני שהתנועה מתחילה (הכלל הראשון של ``AnimUtils``), ולכן המיקוד ו-Escape עובדים מהרגע הראשון.
     * בלי ``AnimUtils``, כשביקשו פחות תנועה, או בלי מלבן ל-× — החלון פשוט מופיע. הסגירה מיידית.
     */
    _growDeleteConfirm(card, backdrop, fromBtn){
      const AU = window.AnimUtils;
      if (!AU || !AU.MOTION || typeof AU.morphFromRect !== 'function' || typeof AU.play !== 'function') return;
      if (!fromBtn || typeof AU.canAnimate !== 'function' || !AU.canAnimate(card)) return;
      const from = fromBtn.getBoundingClientRect();
      if (!from.width || !from.height) return;
      const radius = parseFloat(getComputedStyle(fromBtn).borderTopLeftRadius) || 0;
      AU.morphFromRect(card, from, radius, AU.MOTION.morph);
      AU.play(Array.from(card.children), [{ opacity: 0 }, { opacity: 1 }], AU.MOTION.morphContent);
      AU.play([backdrop], [{ opacity: 0 }, { opacity: 1 }], AU.MOTION.morphBackdrop);
    }

    /**
     * השם והצבע של הפתק בחלון "למחוק את הפתק?". השם הוא מה שבשדה, ולא מה שברשומה — שם שעוד לא נשמר הוא מה שהמשתמש
     * רואה — ואם אין שם, ההצעה של חלון הארכיון (``_suggestNoteTitle``), ואם גם היא ריקה, "פתק ללא כותרת", כמו בחלון
     * התזכורות. הצבע ב-``style`` מהפלטה (``noteColorHex``), כמו בבורר הצבע — כלל CSS לכל גוון היה מקור שני לאותה שאלה.
     */
    _deleteConfirmNote(el){
      const entry = this._getEntry(el);
      const data = (entry && entry.data) || {};
      const titleField = el.querySelector('.sticky-note-title');
      const bodyField = el.querySelector('.sticky-note-content');
      const name = canonicalTitleText(titleField ? titleField.value : '')
        || this._suggestNoteTitle(bodyField ? bodyField.value : (data.content || ''))
        || 'פתק ללא כותרת';
      return { name, hex: noteColorHex(data.color) };
    }

    /**
     * **השרת שינה את השם, את התוכן או את הצבע של פתק שחלון המחיקה שלו פתוח** — מהפיוס בטעינה (``loadNotes`` אינו בונה
     * מחדש פתק כזה), מהדגימה, או מ"עדכן". החלון מציג את הפתק כמו שהוא עכשיו, ולא כמו שהיה כשנפתח: זה מה שהמשתמש מאשר
     * למחוק. אותו חלון, ואותו מיקוד — רק הטקסט והצבע בשורה מתחלפים.
     */
    _syncDeleteConfirm(el){
      if (openDeleteConfirm && openDeleteConfirm.mgr === this && openDeleteConfirm.el === el) openDeleteConfirm.refresh();
    }

    /**
     * מוחק פתק בשרת, ו**רק אם השרת אישר** — מוריד אותו מהמשטח. מחזיר ``{gone: true}``, או ``{gone: false, message}``
     * עם הסיבה בעברית. **הוא אינו מודיע בעצמו** — מי שקרא מציג את ``message``: החלון בתוכו, או בטוסט (``_openDeleteConfirm``).
     *
     * **עד נובמבר 2026 הפתק ירד מהמסך בכל מקרה.** התשובה לא נקראה כלל: כשל רשת, 500 או כשל מסד הורידו את הפתק כאילו
     * נמחק, והוא חזר בטעינה הבאה — אישור שקרי על פעולה שלא קרתה (``CRITICAL-PATTERNS`` K11). מה שקובע הוא ``ok``
     * בתשובה, דרך ``_apiFetch``: 2xx **וגם** ``{ok: true}``, ועם תקרת זמן.
     *
     * **הצלחה — הפתק מתפורר** (``_crumbleNote``) ויורד מיד (``_noteLeftSurface``, שגם מוריד את הכרטיס בפתק שנפתח מעל
     * עמוד). **404 — הפתק כבר אינו קיים** (נמחק ממכשיר אחר), והמסך מתיישר עם השרת בשקט, בלי התפוררות: כמו פתק שנמחק
     * ממקום אחר והגיע בדגימה. ההתפוררות היא רק של המחיקה שהמשתמש עשה עכשיו, והשרת אישר.
     */
    _deleteNoteEl(el){
      const entry = this._getEntry(el);
      // **מחיקה אחת בכל רגע לכל פתק** — הקורא השני מקבל את אותה הבטחה, ולא בקשה שנייה. הנעילה יושבת על הרשומה, כמו
      // ``entry.archiving``, ומשתחררת כשהבקשה נגמרה, גם בכשל וגם כשמשהו זרק, כדי ש"נסו שוב" יוכל לשלוח שוב.
      if (entry && entry.deleting) return entry.deleting;
      const run = this._sendNoteDelete(el);
      if (!entry) return run;
      entry.deleting = run;
      const release = () => { if (entry.deleting === run) entry.deleting = null; };
      run.then(release, release);
      return run;
    }

    /**
     * הבקשה עצמה, והמסך אחריה — ראו ``_deleteNoteEl``.
     *
     * **המסך הוא של מי שהיה כאן כשהבקשה יצאה.** אחרי התשובה, כמו בכל המשך של ``await`` במנהל (``_refreshReminder``,
     * השרשורים): מנהל שפורק בינתיים (``destroy`` — החלפת קובץ בדפדפן הריפו), או פתק שכבר ירד בדרך אחרת (נמחק או עבר
     * ממקום אחר, והדגימה הורידה אותו), אינם נוגעים במסך — לא התפוררות, ולא הסרה. ההתפוררות הייתה רצה מעל הקובץ הבא,
     * וההסרה הייתה כותבת במנהל מת. התשובה עצמה חוזרת בכל זאת: מי שהמתין לה (``confirmDelete``) צריך לדעת אם הפתק נמחק,
     * וכשל מגיע בטוסט. בנייה מחדש של הפתק בזמן הזה אינה מחליפה את הרשומה — ``loadNotes`` מדלג עליה.
     */
    async _sendNoteDelete(el){
      const id = String(el.dataset.noteId || '');
      const entry = this._getEntry(el);
      const res = await this._apiFetch(`/api/sticky-notes/note/${encodeURIComponent(id)}`, { method: 'DELETE' }).result;
      if (res.status === 0) console.warn('sticky note: delete failed or timed out', id);
      const gone = res.ok || res.status === 404;
      const answer = gone ? { gone: true } : { gone: false, message: this._threadErrorMessage(res, false, 'delete') };
      if (this._destroyed || this._getEntry(el) !== entry) return answer;
      if (res.ok) {
        // **ההתפוררות היא קישוט, וההסרה היא המצב:** חריגה בבניית השכבה אינה משאירה במסך פתק שנמחק בשרת.
        try {
          this._crumbleNote(el);
        } catch (err) {
          console.warn('sticky note: the crumble could not run; the note is removed without it', id, err);
        }
        this._noteLeftSurface(el);
      } else if (res.status === 404) {
        this._noteLeftSurface(el);
      }
      return answer;
    }

    /**
     * **העתק של פתק שאינו פתק** — בשביל תנועה שמציירת אותו בשכבה משלה: ההתפוררות (``_crumbleNote``) והיציאה מהכפתור
     * (``_growNoteFrom``). בלי ``data-note-id`` ובלי שום ``id`` — הוא אינו נספר כפתק בשום שאילתה, ואין שני אלמנטים עם אותו
     * מזהה בעמוד. ממוקם ``absolute`` בפינה של מי שמחזיק אותו, בגודל של ``box``, ו-``animation: none`` — אחרת
     * ``noteAppear``, שרצה על כל ``.sticky-note`` חדש, הייתה "מכניסה" אותו. ``inert`` ו-``aria-hidden`` הם על השכבה.
     * מצב הגלילה מועתק אחרי שהשכבה בעמוד (``_copyScrollState``).
     */
    _inertNoteCopy(el, box){
      const ghost = el.cloneNode(true);
      ghost.removeAttribute('data-note-id');
      ghost.removeAttribute('id');
      for (const node of ghost.querySelectorAll('[id]')) node.removeAttribute('id');
      Object.assign(ghost.style, {
        position: 'absolute', left: '0', top: '0', width: `${box.width}px`, height: `${box.height}px`, margin: '0',
        animation: 'none',
      });
      return ghost;
    }

    /**
     * העתקה של אלמנט אינה מעתיקה את מצב הגלילה שלו — פתק ארוך שגלול באמצע היה קופץ לראש, ובלוק קוד או טבלה שגלולים
     * לרוחב היו קופצים להתחלה. ``scrollLeft`` עובר כמו שהוא: ההעתק באותו כיוון כמו המקור, ולכן אותו ערך הוא אותו מקום.
     * נקרא אחרי שההעתק בעמוד: לאלמנט שאינו מצויר אין גלילה.
     */
    _copyScrollState(el, ghost){
      const from = el.querySelectorAll('*'), to = ghost.querySelectorAll('*');
      from.forEach((node, i) => {
        const twin = to[i];
        if (!twin) return;
        if (node.scrollTop) twin.scrollTop = node.scrollTop;
        if (node.scrollLeft) twin.scrollLeft = node.scrollLeft;
      });
    }

    /**
     * **פתק שהמשתמש מחק מתפורר לכ-300 חתיכות שנסחפות שמאלה** — "נמחק לתמיד" (``.fx-dust``) ממילון התנועה של המשתמש ב-Ck,
     * בקוד שהמשתמש מסר בפתק "מחיקת פתק: התפוררות ל-300 חתיכות" (שם גם הוכרע ש-300 מתאים לגדלים של פתקים). המשמעות
     * במילון: רק למחיקה שאין ממנה חזרה — ולפתקים אין סל מחזור. לכן
     * ``_sendNoteDelete`` הוא המקום היחיד שקורא לכאן: ארכיון, העברה ללוח, הסרה מעמוד הקבצים וסגירה הם הפיכים, ופתק שנמחק
     * ממקום אחר יורד בשקט — כולם עוברים ב-``_removeNoteLocally``, ולא כאן.
     *
     * **הפתק עצמו אינו מונפש.** הוא יורד מהמנהל ומה-DOM מיד אחרי הקריאה (הכלל הראשון של ``AnimUtils``) — פתק שהיה נשאר
     * רשום עוד שנייה וחצי היה ממשיך להישמר ולהידגם כשהוא כבר אינו קיים בשרת. מה שמתפורר הוא העתק שלו (``cloneNode``)
     * וכ-300 חתיכות בצבע הנייר, בשכבה משלהן, שיורדת כשכל האנימציות נגמרו. ``fill`` נשאר על הרכיבים הזמניים האלה בלבד, ולכן
     * הכלל "שום דבר לא נשאר אחרי הסוף" נשמר: השכבה כולה יוצאת מה-DOM.
     *
     * **השכבה** (``.sticky-note-crumble``, ה-``z-index`` שלה ב-CSS):
     *
     * - **ב-``_dialogHost``, ולא במכל של הפתק.** בארכיון ובעמוד הקבצים המכל מוסתר מיד כשהפתק יורד (``onOverlayNoteGone``),
     *   ואבק שבתוכו היה נעלם באותו רגע; ובמסך מלא רק האלמנט שבמסך מלא מצויר.
     * - **``position: fixed``**: החתיכות עפות שמאלה, ובעמוד מימין לשמאל מה שיוצא משמאל מרחיב את הגלילה — עם ``absolute``
     *   העמוד התרחב ב-43 פיקסלים באמצע האנימציה, ועם ``fixed`` ב-0 (המדידה בפתק "מחיקת פתק: התפוררות ל-300 חתיכות" ב-Ck).
     * - **חתוכה לאזור שבו הפתק באמת נראה** (``_clipBoxOf``): ``.board-surface`` גולל וחותך את הפתקים, וכך גם התצוגה של
     *   HTML ודפדפן הריפו; שכבה שאינה נחתכת הייתה מקפיצה את החלק הגלול של הפתק מעל סרגל הלוח.
     * - **ההעתק אינו פתק**: אין לו ``data-note-id`` ולא ``id``, הוא ``inert`` ו-``aria-hidden``, ו-``_reflowWithinViewport``
     *   עובר על הרשומות של המנהל ולא על ``.sticky-note`` שבמכל — בתצוגת Markdown המכל הוא ``body``, שבו השכבה יושבת.
     *
     * הכמות, הכיוון והזמנים — ``MOTION.noteCrumble`` ב-``utils/animations.js``. בלי ``AnimUtils``, כשביקשו פחות תנועה, או
     * כשהפתק אינו נראה כלל — אין התפוררות, והפתק פשוט יורד.
     */
    _crumbleNote(el){
      const AU = window.AnimUtils;
      const t = AU && AU.MOTION ? AU.MOTION.noteCrumble : null;
      if (!t || typeof AU.canAnimate !== 'function' || !AU.canAnimate(el)) return;
      const box = el.getBoundingClientRect();
      if (!box.width || !box.height) return;
      const view = this._fixedLayerClip(el);
      if (view.right <= view.left || view.bottom <= view.top) return;
      const w = box.width, h = box.height;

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
      layer.style.cssText = `position:absolute;left:${box.left - view.left}px;top:${box.top - view.top}px;width:${w}px;height:${h}px`;
      frame.appendChild(layer);

      // ההעתק נמחק מימין לשמאל, בזמן שהחתיכות יוצאות מאותו קו.
      const ghost = this._inertNoteCopy(el, box);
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
      this._dialogHost().appendChild(frame);
      this._copyScrollState(el, ghost);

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
      // **האנימציה שנגמרת אחרונה** — כשהיא נגמרת או מבוטלת, כל השאר כבר נגמרו, והמסגרת יוצאת דרך ``_removeWhenDone``,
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
      this._removeWhenDone(frame, last.anim);
    }

    /**
     * מוריד פתק מהמנהל ומהמסך, **בלי לפנות לשרת** — אחרי מחיקה או העברה לארכיון שהשרת
     * כבר אישר.
     *
     * ``opts.stillOnServer`` — מי שקורא יודע שהפתק עדיין קיים בשרת: סגירה של פתק מעל עמוד, פתיחה של אחר במקומו, או
     * פתק שעזב את המשטח (ארכיון, הסרה מעמוד הקבצים). בלי זה — מחיקה, ``404``, או שלא ידוע — ההנחה היא שהוא אינו.
     */
    _removeNoteLocally(el, opts){
      const id = el.dataset.noteId;
      // עדכון שחיכה ללחיצה על הפתק הזה — אין לו עוד על מה לרוץ.
      const removed = this.notes.get(id);
      if (removed && removed.pressTimer) { clearTimeout(removed.pressTimer); removed.pressTimer = null; }
      // פתק שעוד יוצא מהכפתור — ההעתק יורד איתו, ולא ממשיך לעוף אל מקום שכבר אין בו פתק (``_growNoteFrom``).
      this._finishNoteGrowth(removed);
      // **הטיוטה של הרשומה הזו** (``entry.draftKey``, למשל טיוטת סגירה) — לפני ``el.remove()``, כי הכתיבה קוראת את מה
      // שבתיבה. בדרך כלל היא יוצאת איתו: אף טעינה לא מגיעה לטיוטה של פתק שנמחק — היא נמצאת רק לפי מזהה של פתק שמוצג
      // (``_listHeldDrafts``) — ולכן היא הייתה נשארת באחסון לתמיד, ותופסת מקום שהטיוטות של פתקים אחרים צריכות. פתק
      // שהמשתמש עדיין עובד עליו לא מגיע לכאן (ראו למטה) — חוץ ממחיקה, שבה הוא בחר לוותר על הטקסט — וטיוטות של לשוניות
      // אחרות נשארות שלהן.
      //
      // **חוץ מפתק שעדיין קיים בשרת, ששמירה קודמת שלו עוד יכולה לנחות** (``_unconfirmedMayLand``) — למשל שמירה שנכשלה
      // ברשת, ואחריה המשתמש החזיר את הטקסט. אין במסך שום דבר שאין בשרת, אבל הזיכרון של השמירה ההיא יורד עם הרשומה: אם
      // היא תנחת, הפתיחה הבאה של הפתק — מעל העמוד, בארכיון או בלוח — תציג אותה, ומה שהמשתמש החזיר יאבד. לכן נכתבת
      // טיוטה עם מה שבמסך, כמו בהסתרה (``_persistDraftsThatWontSurviveClose``), והפתיחה הבאה מזהה לפיה את השמירה
      // ההיא כשלנו, ומציעה לשמור מעליה את מה שבטיוטה. כתיבה שנכשלת (אחסון מלא) משאירה טיוטה קודמת, אם יש. עד נובמבר
      // 2026 הטיוטה נמחקה כאן תמיד.
      //
      // **ופתק שטיוטה מהאחסון מחכה בו להחלטה** (``removed.heldDraft``) אינו כותב טיוטה מהתיבה — היא אינה של המשתמש.
      // לכאן הוא מגיע רק במחיקה: שאר המסלולים עוצרים על פתק מוחזק (``_settleBeforeLeaving``, ``_noteInWork``). במחיקה
      // המשתמש ויתר על הפתק כולו, ואף טעינה לא תגיע עוד לטיוטה שלו — ולכן הטיוטה שהוצגה יוצאת איתו, אם היא עדיין מה
      // שהוצג (``_dropStoredDraft``). פתק שעדיין קיים בשרת משאיר אותה, והיא תוצג שוב כשהוא יוצג.
      if (removed && removed.heldDraft) {
        if (!(opts && opts.stillOnServer)) this._dropStoredDraft(removed.heldDraft);
        removed.heldDraft = null;
      } else if (removed) {
        const keep = !!(opts && opts.stillOnServer) && !removed.serverGone && isSavedNoteId(String(id))
          && this._unconfirmedMayLand(removed);
        if (keep) this._writeHeldDraft(removed);
        else this._removeHeldDraft(removed);
      }
      // טיימר ההתפרצות מחזיק הפניה ל-``el`` ול-``entry``. בלי הניקוי הזה
      // הוא ימשיך לרוץ אחרי שהפתק ירד מה-DOM.
      this._clearUndoTimer(el);
      // ומאותה סיבה המשקיפים של תיבת החיפוש, אם היא פתוחה.
      this._teardownNoteSearchOf(this._getEntry(el));
      // וגם של השרשורים — החיישן, מעקב הגודל, וטעינה שבאוויר.
      this._teardownThreadsOf(this._getEntry(el));
      // וצופה הגודל של החותמת "הוחלט בלעדיך" (``_observeStampSize``).
      this._unobserveStampSize(el);
      // **וחלון התזכורת שלו נסגר** (``this._openReminder``): הוא קשור לאלמנט הזה, וחלון שנשאר היה מציג מועד של פתק שכבר
      // אינו במסך — נמחק, או עבר מהמשטח — וכל לחיצה בו הייתה נגמרת ב"הפתק כבר לא קיים". כתיבה שבדרך מעדכנת אחר כך רשומה
      // שכבר אינה קיימת, ואינה מודיעה "נשמרה" (``afterSet`` בודק שהחלון שלה עדיין פתוח).
      if (this._openReminder && this._openReminder.el === el) this._openReminder.close({ returnFocus: false });
      // **ומאותה סיבה חלון אישור המחיקה שלו** (``openDeleteConfirm``): גם כשהמחיקה שלו הצליחה — כך הוא נסגר — וגם כשהפתק
      // ירד בדרך אחרת בזמן שהחלון פתוח (נמחק או הועבר ממכשיר אחר), ואז "מחיקה" בו הייתה שולחת בקשה על פתק שאינו במסך.
      if (openDeleteConfirm && openDeleteConfirm.el === el) openDeleteConfirm.close({ returnFocus: false });
      try { el.remove(); } catch(_) {}
      this.notes.delete(id);
      // **וההודעה "אין חיבור לשרת" כבר אינה מחכה לו** — היא תלויה מחוץ לפתק, ולכן אינה יורדת איתו לבד. כשהוא היה האחרון
      // שמחכה, היא יורדת בלי "הפתק נשמר".
      if (this._offlineIds.delete(String(id))) {
        this._offlineEpisode.set(String(id), 'removed');
        this._settleOfflineNotice();
      }
      // **מה שנשאר בתור לפתק יוצא איתו.** המסלולים שמורידים פתק שהמשתמש עדיין עובד עליו עוצרים קודם
      // (``_settleBeforeLeaving``, ואחרי הבקשה לשרת ``_leaveSurfaceAfterServer``), ולכן מה שנשאר כאן שייך לפתק
      // שהשרת כבר אישר שאינו כאן — נמחק, עבר לארכיון, או הוסר מעמוד הקבצים. מטען שהיה נשאר בתור היה נשלח בלי
      // אסימון (``_withToken``).
      this._pending.delete(String(id));
      this._pendingSeq.delete(String(id));
      // אורך המשטח נגזר מהפתקים שעליו. בלי הקריאה הזו מחיקת הפתק התחתון
      // משאירה ``min-height`` שמתאר מצב שכבר לא קיים.
      this._updateSurfaceExtent();
    }

    _clearUndoTimer(el){
      try {
        const entry = this._getEntry(el);
        const st = entry && entry.undo;
        if (!st || !st.timer) return;
        try { clearTimeout(st.timer); } catch(_) {}
        st.timer = null;
      } catch(_) {}
    }

    // **מסננת ומקור ה-x/y — ותו לא.** הצמצום, ההצמדה והכתיבה חיים
    // ב-``_fitAndClampToViewport``, המשותף עם הענף הצף.
    //
    // ``is-pinned`` מדולג בכוונה: הוא מסמן גם משטח וגם מעוגן, ובשניהם
    // המיקום נמדד מול מסגרת ייחוס אחרת מאזור התצוגה. הצמצום שלהם חי
    // בענפים שלהם ב-``_applyPositionMode``, שאליהם ``_reapplyPinnedLayout``
    // מגיע בשינוי גבולות.
    //
    // **בלי ``target`` — הפתקים שהמנהל רשם, ולא כל ``.sticky-note`` שבמכל.** ההעתק שמתפורר אחרי מחיקה (``_crumbleNote``)
    // נושא את המחלקה, ויושב ב-``_dialogHost`` — ``body``, שבתצוגת Markdown הוא גם המכל. גלילה בזמן ההתפוררות הייתה
    // כותבת לו מיקום וגודל של פתק.
    _reflowWithinViewport(target){
      const items = target ? [target] : Array.from(this.notes.values(), (entry) => entry.el);
      items.forEach(el => {
        if (!el || !(el instanceof HTMLElement)) return;
        if (el.classList.contains('is-pinned')) {
          return;
        }
        const rect = el.getBoundingClientRect();
        let x = parseInt(el.style.left || String(Math.round(rect.left)), 10);
        if (!Number.isFinite(x)) x = Math.round(rect.left);
        let y = parseInt(el.style.top || String(Math.round(rect.top)), 10);
        if (!Number.isFinite(y)) y = Math.round(rect.top);
        const entry = this._getEntry(el);
        this._fitAndClampToViewport(el, entry ? entry.data : null, x, y);
      });
    }

    _setupDomObservers(){
      try {
        const md = this._anchorHost;
        if (!md) return;

        // MutationObserver – שינויים מבניים ב־DOM (תוכן חדש/מוסר). משפיע על אינדקס
        // העוגנים עצמו ולכן מחייב rebuild + reposition.
        if (typeof MutationObserver !== 'undefined') {
          const mObs = new MutationObserver(() => {
            try { this._rebuildLineIndex(); this._updateAnchoredPositions(); } catch(_) {}
          });
          mObs.observe(md, { childList: true, subtree: true, characterData: true });
          this._domObserver = mObs;
        }

        // ResizeObserver – שינויי גובה/פריסה (פתיחת ::: details, טעינת תמונות, resize).
        // חשוב: קורא *רק* ל־_updateAnchoredPositions, לא ל־rebuild, כדי לא לסרוק את כל
        // האלמנטים עם [data-source-line] במסמכים ארוכים בכל פריים של אנימציה.
        // ה־_updateAnchoredPositions עובר רק על פתקים מעוגנים וקורא את ה־rect של העוגן
        // הספציפי שלהם on-the-fly, כך שהעלות פרופורציונלית למספר הפתקים בלבד.
        if (typeof ResizeObserver !== 'undefined') {
          let pending = false;
          const rObs = new ResizeObserver(() => {
            if (pending) return;
            pending = true;
            const run = () => {
              pending = false;
              try { this._updateAnchoredPositions(); } catch(_) {}
            };
            try { requestAnimationFrame(run); } catch(_) { run(); }
          });
          try { rObs.observe(md); } catch(_) {}
          this._resizeObserver = rObs;
        }
      } catch(_) {}
    }

    _rebuildLineIndex(){
      try {
        // סמנטיקה חדשה: Map<lineNumber, Element> במקום Map<lineNumber, Y>.
        // שמירת רפרנס בלבד – חישוב ה־Y נעשה on-demand דרך _getYForLine,
        // כדי להימנע מ־Layout Thrashing בזמן אנימציות resize.
        this._lineIndex = new Map();
        const md = (this._anchorHost || document);

        // ── MD preview: אלמנטים עם data-source-line מתוך ה־Source Mapping Plugin ──
        // ה־value של data-source-line הוא 0-based (מתוך token.map[0] של markdown-it).
        // אנחנו שומרים כמפתח את הערך +1 כדי לשמור על הקונבנציה 1-indexed שקיימת
        // בשאר הקוד (הבדיקות `line_start > 0`).
        const sourceLineNodes = md.querySelectorAll('[data-source-line]');
        sourceLineNodes.forEach((node) => {
          const raw = parseInt(node.getAttribute('data-source-line'), 10);
          if (!Number.isFinite(raw) || raw < 0) return;
          const key = raw + 1;
          if (!this._lineIndex.has(key)) this._lineIndex.set(key, node);
        });

        // ── Fallback: Pygments .linenos (לא בשימוש ב־MD preview, נשמר לתאימות) ──
        if (this._lineIndex.size === 0) {
          const sel = '.highlighttable .linenos pre > span, .highlighttable .linenos pre > a, .linenodiv pre > span, .linenodiv pre > a, .linenos span, .linenos a';
          const nodes = md.querySelectorAll(sel);
          nodes.forEach((node) => {
            const ln = this._extractLineNumberFromNode(node);
            if (!ln) return;
            if (!this._lineIndex.has(ln)) this._lineIndex.set(ln, node);
          });
        }
      } catch(_) {}
    }

    _extractLineNumberFromNode(node){
      try {
        const text = (node && node.textContent ? node.textContent.trim() : '');
        let num = parseInt(text, 10);
        if (Number.isFinite(num) && num > 0) return num;
        const href = node && node.getAttribute ? node.getAttribute('href') : null;
        if (href) {
          let m = href.match(/#(?:L|line-?)(\d+)$/i);
          if (!m) m = href.match(/#(\d+)$/);
          if (m) {
            num = parseInt(m[1], 10);
            if (Number.isFinite(num) && num > 0) return num;
          }
        }
        // fallback to index in parent
        const p = node && node.parentElement;
        if (p) {
          const idx = Array.from(p.children).indexOf(node);
          if (idx >= 0) return idx + 1;
        }
      } catch(_) {}
      return null;
    }

    _getYForLine(lineNum){
      if (!Number.isInteger(lineNum) || lineNum <= 0) return null;
      try {
        // קבל רפרנס מה־index; אם האלמנט התנתק מה־DOM, נרענן חיפוש טרי
        let node = this._lineIndex ? this._lineIndex.get(lineNum) : null;
        if (node && !node.isConnected) node = null;
        if (!node) {
          const md = (this._anchorHost || document);
          // MD preview: data-source-line הוא 0-based ולכן נחסר 1
          const sourceVal = lineNum - 1;
          if (sourceVal >= 0) {
            node = md.querySelector(`[data-source-line="${sourceVal}"]`);
          }
          if (!node) {
            // Fallback: Pygments linenos
            const sel = `.highlighttable .linenos pre > span:nth-child(${lineNum}), .highlighttable .linenos pre > a:nth-child(${lineNum}), .linenodiv pre > span:nth-child(${lineNum}), .linenodiv pre > a:nth-child(${lineNum}), .linenos span:nth-child(${lineNum}), .linenos a:nth-child(${lineNum})`;
            node = document.querySelector(sel);
          }
          if (node && this._lineIndex) this._lineIndex.set(lineNum, node);
        }
        if (node) {
          const scroll = getScrollOffsets();
          return Math.round(node.getBoundingClientRect().top + scroll.y);
        }
      } catch(_) {}
      return null;
    }

    _findNearestSourceLineElement(targetDocY){
      // מחזיר את האלמנט עם [data-source-line] שה־doc-Y שלו הכי קרוב ל־targetDocY.
      // בשימוש ל: (א) עיגון אוטומטי של פתקים חדשים; (ב) מיגרציה רכה של פתקים ישנים.
      try {
        const md = this._anchorHost;
        if (!md || !Number.isFinite(targetDocY)) return null;
        const nodes = md.querySelectorAll('[data-source-line]');
        if (!nodes.length) return null;
        const scroll = getScrollOffsets();
        let best = null;
        let bestDy = Infinity;
        nodes.forEach((node) => {
          const y = node.getBoundingClientRect().top + scroll.y;
          const dy = Math.abs(y - targetDocY);
          if (dy < bestDy) { bestDy = dy; best = node; }
        });
        return best;
      } catch(_) { return null; }
    }

    _getYForAnchor(anchorId){
      try {
        if (!anchorId) return null;
        const md = (this._anchorHost || document);
        let el = md.querySelector(`#${CSS.escape(anchorId)}`);
        if (!el) el = document.getElementById(anchorId);
        if (el) {
          const scroll = getScrollOffsets();
          return Math.round(el.getBoundingClientRect().top + scroll.y);
        }
      } catch(_) {}
      return null;
    }

    _currentVisibleLine(){
      try {
        const md = (this._anchorHost || document);
        const sel = '.highlighttable .linenos pre > span, .highlighttable .linenos pre > a, .linenodiv pre > span, .linenodiv pre > a, .linenos span, .linenos a';
        const nodes = Array.from(md.querySelectorAll(sel));
        if (!nodes.length) return null;
        const scroll = getScrollOffsets();
        const mid = scroll.y + Math.round((window.innerHeight || 600) * 0.5);
        let best = null; let bestDy = Infinity;
        nodes.forEach((node) => {
          const ln = this._extractLineNumberFromNode(node);
          if (!ln) return;
          const y = Math.round(node.getBoundingClientRect().top + scroll.y);
          const dy = Math.abs(y - mid);
          if (dy < bestDy) { bestDy = dy; best = ln; }
        });
        return best;
      } catch(_) { return null; }
    }

    _updateAnchoredNotePosition(el, note){
      try {
        const entry = this._getEntry(el);
        const data = entry ? entry.data : (note || null);
        if (!data) return;
        let anchorY = null;
        if (Number.isInteger(data.line_start) && data.line_start > 0) {
          anchorY = this._getYForLine(data.line_start);
        } else if (data.anchor_id && data.anchor_id !== PIN_SENTINEL && data.anchor_id !== FLOATING_SENTINEL) {
          anchorY = this._getYForAnchor(data.anchor_id);
        }
        if (anchorY == null) return;
        let rel = 0;
        try {
          if (el.dataset && typeof el.dataset.relYOffset !== 'undefined') {
            rel = parseInt(el.dataset.relYOffset || '0', 10) || 0;
          } else {
            const targetY = (typeof data.position?.y === 'number') ? data.position.y : (parseInt(el.style.top || '0', 10) || 0);
            rel = Math.round(targetY - anchorY);
            if (el.dataset) el.dataset.relYOffset = String(rel);
          }
        } catch(_) {}
        el.style.top = (anchorY + rel) + 'px';
      } catch(_) {}
    }

    _updateAnchoredPositions(){
      try {
        for (const [id, entry] of this.notes.entries()){
          if (!entry || !entry.el || !entry.data) continue;
          const d = entry.data;
          const isAnchored = (Number.isInteger(d.line_start) && d.line_start > 0) || (d.anchor_id && d.anchor_id !== PIN_SENTINEL && d.anchor_id !== FLOATING_SENTINEL);
          if (!isAnchored) continue;
          this._updateAnchoredNotePosition(entry.el, d);
        }
      } catch(_) {}
    }

    /**
     * מחזיר את מזהה הפתק שנלכד מה-URL בזמן טעינת הסקריפט.
     *
     * **קריאה בלבד — הצריכה קורית בנקודת ההתאמה**, ב-
     * ``_maybeScrollToNoteFromUrl``. ``init`` עושה ``await this.loadNotes()``
     * לפני ניסיון הגלילה, ו-``loadNotes`` נכשלת בשקט בשלושה מסלולים: חריגה
     * שנתפסת, ``_destroyed``, ו-``data.ok === false``. בכל אחד מהם ה-Map
     * נשאר ריק — וצריכה בקריאה הייתה שורפת את הכוונה על טעינה שנכשלה,
     * כלומר מאבדת אותה גם כשטעינה מאוחרת יותר הייתה מוצאת את הפתק.
     */
    _parseNoteIdFromUrl(){
      return pendingNoteIdFromUrl;
    }

    _maybeScrollToNoteFromUrl(){
      const id = this._parseNoteIdFromUrl();
      if (!id) return;
      // נסה מייד, ואם טרם נטען – נסה שוב לאחר דיליי קצר
      const attempt = (triesLeft) => {
        try {
          const entry = this.notes.get(id);
          if (entry && entry.data) {
            // **כאן הכוונה מומשה, ורק כאן היא נצרכת.** הסרתה לאחר התאמה
            // מונעת גלילה חוזרת במנהל הבא.
            if (pendingNoteIdFromUrl === id) pendingNoteIdFromUrl = '';
            this.scrollToNote(id);
            // **ושרשור, אם הקישור ביקש אחד** (לחיצה על התראת תגובה) — נצרך באותה נקודת
            // התאמה, ורק בה. ``scrollToNote`` כבר פתח פתק ממוזער, ולכן החלונית יכולה להיפתח.
            //
            // **ב-``try`` משלו, ועם לוג.** חריגה מכאן הייתה נבלעת ב-``catch`` שבסוף הניסיון,
            // מדלגת על ה-``return`` ומפעילה ניסיון נוסף — כלומר קריאה שנייה ל-``scrollToNote``
            // על פתק שכבר נמצא, בדיוק החזרה שההערה למטה מסבירה למה אסור. הניסיון החוזר
            // נועד לפתק שעוד לא נטען, וכשל בפתיחת החלונית אינו כזה: הפתק כבר מוצג, ורק
            // השרשור לא נפתח — ולכן הגלילה ממשיכה, והכשל נרשם.
            if (pendingThreadIdFromUrl) {
              const threadId = pendingThreadIdFromUrl;
              pendingThreadIdFromUrl = '';
              try {
                this._openThread(entry.el, threadId);
              } catch (err) {
                console.warn('sticky note: opening the linked thread failed', threadId, err);
              }
            }
            // **הפעולה פעם אחת, והאימות בנפרד.**
            //
            // "קראנו ל-``scrollToNote``" אינו "הגענו לפתק": המשטח גדל
            // לגובה הפתק האחרון **אחרי** שהפתקים נטענו, ולכן גלילה
            // שחושבה ברגע שהרשומה הופיעה נשענה על פריסה שטרם התייצבה,
            // והדף נשאר בראש. זו בדיוק הצורה שבה "עובד אצלי" נכשל אצל
            // מי שהלוח שלו גדול יותר.
            //
            // אבל התיקון אינו לקרוא ל-``scrollToNote`` שוב: היא גם פותחת
            // פתק ממוזער וגם מעלה אותו בערימה, ושתי אלה הן פעולה חד-פעמית
            // שאין טעם לחזור עליה — וגם ``behavior: 'smooth'`` שנקרא שוב
            // ושוב נלחם בעצמו. לכן ``_ensureInView`` מחזירה **רק את
            // הגלילה**. ``tests/sticky-notes-deep-link.test.js`` נועל את
            // ההבחנה הזו: הוא סופר קריאות ל-``scrollToNote``, ותפס את
            // הגרסה שחזרה על כולה.
            this._ensureInView(entry.el, 8);
            return;
          }
        } catch(_) {}
        if (triesLeft > 0) {
          setTimeout(() => attempt(triesLeft - 1), 200);
        }
      };
      attempt(8);
    }

    /**
     * פותח פתק ממוזער — **ושומר אותו פתוח**.
     *
     * השמירה אינה פרט טכני. פתק שנפתח לתצוגה בלבד היה נראה פתוח עכשיו
     * וחוזר להיות ממוזער בכניסה הבאה ללוח, והמשתמש — שלא הפעיל שום
     * מיזעור — היה מחפש אותו ולא מוצא. כלומר בדיוק הבלבול שהניווט הזה
     * בא למנוע.
     */
    _revealMinimized(entry){
      try {
        if (!entry || !entry.el || !entry.el.classList.contains('is-minimized')) return;
        entry.el.classList.remove('is-minimized');
        this._syncSearchButton(entry.el);
        // פתיחה מתוך הקוד אינה נגיעה: חותמת שעוד לא נראתה מוצגת עכשיו מעל הטקסט (``stampPlacement``).
        this._syncStamp(entry.el);
        // אותו מסלול שבו הכפתור בכותרת שומר, ולכן גם ``entry.data``
        // מתעדכן דרך ``_syncEntryFromFragment``.
        this._queueSave(entry.el, { is_minimized: false });
        // **השמירה קודם, ורק אחריה הבועות.** כל הפונקציה בתוך ``try`` שבולע, וכשל
        // בתצוגה שקדם לשמירה היה מוחק אותה בשקט — פתק שנפתח וחוזר להיות ממוזער.
        this._renderThreadRow(entry.el);
        this._syncThreadsButton(entry.el);
      } catch(_) {}
    }

    /**
     * מעלה פתק לקדמת הערימה. **הכלל: הפתק שהמשתמש יצר או נגע בו אחרון יושב מעל
     * כל השאר.**
     *
     * **מי קורא:** ``createNote``, על הפתק החדש; מאזין ה-``pointerdown`` ש-``_renderNote``
     * מחבר לכל פתק, כלומר כל נגיעה בו; ו-``scrollToNote``, ``_openThread``,
     * ``_openNewThread`` ו-``_toggleThreadMenu``, שמגיעים אליהם גם בלי נגיעה בפתק —
     * מקישור, מהתראת פוש או מהמקלדת. החלונית ורשימת "+N" הן ילדים של הפתק, וה-``z-index``
     * שלהן כלוא בתוכו, ולכן פתק שכן שמצויר אחריו היה מכסה אותן.
     *
     * **תמיד, ולא לפי כמה מהפתק מוסתר.** סף כזה היה מספר שרירותי לתחזק, בשביל התנהגות
     * שממילא נכונה תמיד.
     *
     * **תור ולא מונה.** כל הפתקים חולקים ``NOTE_BASE_Z``, כלומר מי שמצויר אחרון ב-DOM
     * יושב מלמעלה. פתק שהועלה מקבל את הבסיס ועוד המקום שלו בתור הפתקים שהועלו
     * (``entry.stackRank``), והתור ממוספר מחדש בכל העלאה. מקום ולא ערך אחד לכל מי
     * שהועלה: ערך אחד היה מחזיר את הסדר ביניהם לסדר ה-DOM, וההעלאה השנייה לא הייתה
     * עושה כלום. וממוספר מחדש ולא מונה שרק עולה, ולכן הערך הגבוה ביותר הוא
     * הבסיס ועוד מספר הפתקים שהועלו, ולא מספר הנגיעות. מונה שעולה באחד בכל העלאה —
     * הצורה הקודמת כאן — עובר בתוך כמה עשרות נגיעות את ה-``z-index`` של
     * ``.sticky-note-fab``, שיושב באותה שכבה, והפתק מכסה את הכפתור (נמדד בלוח,
     * בכרומיום 141, 18.10.2026). נגיעה בפתק שכבר למעלה אינה משנה דבר.
     *
     * **מה שזה עדיין לא פותר:** הגבול הוא מספר הפתקים ולא קבוע. כשמספיק פתקים
     * הועלו, הערך העליון עובר את ה-FAB, ופתק שיושב עליו מכסה אותו. הפתרון השורשי לזה
     * הוא שכבה נפרדת לפתקים, שינוי במבנה ה-DOM — ולכן אינו כאן.
     *
     * **שינוי תצוגה בלבד.** הסדר אינו נשמר: ``loadNotes`` מרנדר את כל הפתקים מחדש,
     * וכולם חוזרים לבסיס ולסדר שבו השרת החזיר אותם.
     */
    _raiseToFront(el){
      if (!el || !el.style) return;
      let entry = null;
      let top = 0;
      const raised = [];
      for (const e of this.notes.values()) {
        if (e.el === el) entry = e;
        if (e.stackRank > 0) {
          raised.push(e);
          if (e.stackRank > top) top = e.stackRank;
        }
      }
      if (!entry) return;
      if (entry.stackRank > 0 && entry.stackRank === top) return;
      const queue = raised.filter((e) => e !== entry).sort((a, b) => a.stackRank - b.stackRank);
      queue.push(entry);
      queue.forEach((e, i) => {
        e.stackRank = i + 1;
        e.el.style.zIndex = String(NOTE_BASE_Z + e.stackRank);
      });
    }

    /**
     * האלמנט של העוגן, או ``null``.
     *
     * **אלמנט ולא ``Y``, וזה כל ההבדל.** :js:func:`_getYForAnchor` מחזירה
     * מיקום במרחב המסמך, ומי שמקבל אותו חייב לדעת **את מי** לגלול —
     * ובדיוק שם נשברה הגלילה: ``window.scrollTo`` מגלגל את
     * ``document.scrollingElement``, שהוא ``<html>``, בעוד שבעמוד הלוח
     * נמדד בכרומיום שדווקא ``<body>`` הוא הגולל (``scrollHeight`` 3758 מול
     * ``clientHeight`` 800). כלומר הקריאה פנתה לאלמנט שאין לו לאן לזוז.
     *
     * ``scrollIntoView`` על האלמנט עצמו פותר את זה בשורש: הדפדפן מגלגל
     * **כל** אב שנדרש, ואינו צריך שנדע מי מהם. זה גם מייתר את הניסיון
     * לאתר את הגולל ביד — ניסיון שנכתב כאן קודם, וששתי מדידות רצופות
     * הפריכו: פעם אחת כי ``#boardSurface`` **מצהיר** ``overflow: auto``
     * אבל גדל לגובה תוכנו ולכן אינו נגלל כלל, ופעם שנייה כי בזמן שהוא
     * רץ הפריסה עוד לא גדלה, והתשובה הייתה נכונה לרגע הלא נכון.
     *
     * ``_getYForAnchor`` נשארת בשימוש במקומות אחרים ואינה משתנה.
     */
    _anchorElementFor(anchorId){
      try {
        if (!anchorId) return null;
        const md = (this._anchorHost || document);
        return md.querySelector(`#${CSS.escape(anchorId)}`) || document.getElementById(anchorId) || null;
      } catch(_) { return null; }
    }

    /** האלבמנט של שורה מסומנת, או ``null``. אותו מיפוי כמו :js:func:`_getYForLine`. */
    _lineElementFor(lineNum){
      try {
        if (!Number.isInteger(lineNum) || lineNum <= 0) return null;
        let node = this._lineIndex ? this._lineIndex.get(lineNum) : null;
        if (node && !node.isConnected) node = null;
        if (node) return node;
        const md = (this._anchorHost || document);
        const sourceVal = lineNum - 1;
        if (sourceVal >= 0) {
          node = md.querySelector(`[data-source-line="${sourceVal}"]`);
          if (node) return node;
        }
      } catch(_) {}
      return null;
    }

    /**
     * מוודא שהאלמנט אכן הגיע לתחום המסך, ומתקן אם לא.
     *
     * חוזרת על **הגלילה בלבד** — ראו את ההערה ב-
     * :js:func:`_maybeScrollToNoteFromUrl`.
     *
     * פתק משטח בגולל פנימי נבדק מול הגולל ומוחזר דרכו (:js:func:`_inInnerScroller`). בתצוגת ה-HTML זו גם ההמתנה
     * לדיווח: המיקום החדש מגיע מהמסגרת אחרי ההוראה, והניסיון הבא בודק אותו.
     */
    _ensureInView(el, triesLeft){
      try {
        if (!el) return;
        const inner = this._inInnerScroller(el);
        if (inner ? this._isShownInScroller(el) : this._isInViewport(el)) return;
        if (triesLeft <= 0) return;
        if (inner) {
          this._revealInScroller(el);
        } else {
          try { el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'smooth' }); }
          catch(_) { try { el.scrollIntoView(); } catch(__) {} }
        }
        setTimeout(() => this._ensureInView(el, triesLeft - 1), 200);
      } catch(_) {}
    }

    /**
     * **פתק משטח בגולל פנימי — דפדפן הריפו ותצוגת ה-HTML — מגיעים אליו דרך הגולל, ולא דרך ``scrollIntoView``.**
     *
     * הפתק יושב בקונטיינר, מחוץ לגולל, ומוזז לפי הגלילה שבו (``_positionOrigin``). ``scrollIntoView`` על הפתק לא
     * גלל את הגולל; הוא גלל את הקונטיינר, שהוא ``overflow: hidden`` — קופסה שקוד יכול לגלול. נמדד בכרומיום (נובמבר
     * 2026), בקישור ``?note=`` לפתק עמוק: בתצוגת ה-HTML המשטח נגלל ב-1360 והמסגרת כולה יצאה מהמסך; בדפדפן הריפו
     * הקונטיינר נגלל ב-2734, הקוד כולו יצא מהמסך והגולל נשאר בראש — ובשניהם הפתק נשאר מוסתר, בלי דרך לחזור. פתק
     * ``screen`` (``is-floating``) צף מול המסך, ואין לו מה לחפש בגולל.
     */
    _inInnerScroller(el){
      return !!(this._innerScrollSurface && el && el.classList && el.classList.contains('is-pinned'));
    }

    /**
     * גולל את הגולל הפנימי כך שהפתק במרכזו, ומביא את הקונטיינר לתוך המסך אם הוא מחוצה לו.
     *
     * המיקום של הפתק בתוכן נגזר מהמלבן שלו עכשיו — אותה המרה של ``_positionOrigin``, הפוכה: ראש הפתק ביחס לראש
     * הגולל, ועוד מה שכבר נגלל. ``scrollTo`` עם אובייקט: לגולל אלמנט (הריפו) זה ``Element.scrollTo``, ובתצוגת ה-HTML
     * זו הוראה למסגרת (``html-preview-notes.js``). רק הציר האנכי — ציר אופקי לא נמסר ולכן נשאר במקומו.
     *
     * בלי גולל, או בגולל בלי ``scrollTo`` — אין לאן לגלול, ולא חוזרים ל-``scrollIntoView``: זה בדיוק המסלול
     * שגולל את הקונטיינר. ``_ensureInView`` מנסה שוב, ובדפדפן הריפו הגולל חוזר אחרי שהעורך נבנה מחדש.
     */
    _revealInScroller(el){
      try {
        const sc = this._innerScroller();
        if (!sc || typeof sc.scrollTo !== 'function') return;
        const sr = sc.getBoundingClientRect();
        const er = el.getBoundingClientRect();
        const top = (Number(sc.scrollTop) || 0) + (er.top - sr.top) - (sr.height - er.height) / 2;
        sc.scrollTo({ top: Math.max(0, Math.round(top)) });
        if (this.container && !this._isInViewport(this.container)) {
          this.container.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        }
      } catch (err) {
        console.warn('sticky note: scrolling the inner scroller to the note failed', err);
      }
    }

    /** האם פתק משטח בגולל פנימי מוצג: לא מוסתר (``_updatePinnedVisibility``), חותך את הגולל, ובתוך המסך. */
    _isShownInScroller(el){
      try {
        if (el.style && el.style.visibility === 'hidden') return false;
        const sc = this._innerScroller();
        if (!sc) return false;
        const sr = sc.getBoundingClientRect();
        const er = el.getBoundingClientRect();
        return er.top < sr.bottom && er.bottom > sr.top && this._isInViewport(el);
      } catch(_) {
        // מדידה שנכשלה = "עוד לא מוצג": ``_ensureInView`` ינסה שוב, ומספר הניסיונות שלו חסום.
        return false;
      }
    }

    /** האם האלמנט נמצא בתוך תחום המסך כרגע. */
    _isInViewport(el){
      try {
        const r = el.getBoundingClientRect();
        const vh = window.innerHeight || document.documentElement.clientHeight || 0;
        return r.bottom > 0 && r.top < vh;
      } catch(_) { return false; }
    }

    scrollToNote(noteId){
      try {
        const entry = this.notes.get(String(noteId));
        if (!entry || !entry.el || !entry.data) return;
        const data = entry.data;

        // לפני הגלילה, ולא אחריה: פתק ממוזער או מוסתר מאחורי אחר הוא
        // פתק שהגעת אליו ועדיין לא מצאת.
        this._revealMinimized(entry);
        this._raiseToFront(entry.el);

        // אם יש עוגן – גלול לעוגן, אחרת לפתק עצמו
        let target = null;
        if (data.anchor_id && data.anchor_id !== PIN_SENTINEL && data.anchor_id !== FLOATING_SENTINEL) {
          target = this._anchorElementFor(String(data.anchor_id));
        }
        if (!target && Number.isInteger(data.line_start) && data.line_start > 0) {
          target = this._lineElementFor(Number(data.line_start));
        }
        if (!target) {
          // ודא שמיקום הפתק מעודכן ואז גלול לפתק
          this._updateAnchoredNotePosition(entry.el, data);
          target = entry.el;
        }
        if (target === entry.el && this._inInnerScroller(entry.el)) {
          // גולל פנימי — דרכו, ולא ``scrollIntoView`` (``_inInnerScroller``).
          this._revealInScroller(entry.el);
        } else {
          try {
            target.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'smooth' });
          } catch(_) {
            try { target.scrollIntoView(); } catch(__) {}
          }
        }
        // הדגשה קצרה להפניית תשומת לב
        try {
          entry.el.style.transition = 'box-shadow .2s ease';
          const old = entry.el.style.boxShadow;
          entry.el.style.boxShadow = '0 0 0 3px rgba(236, 72, 153, .6)';
          setTimeout(() => { entry.el.style.boxShadow = old || ''; }, 2400);
        } catch(_) {}
      } catch(_) {}
    }

    /**
     * מרוקן את תור השמירה של **כל** הפתקים, וממתין שהכתיבות ינחתו.
     *
     * ``_flushFor`` הוא פר-פתק; זו הגרסה שמכסה את כולם. נדרש לפני פירוק
     * המנהל — ראו :js:func:`destroy`.
     */
    async _flushAll(){
      // **כמה סבבים, לא אחד.** ``_sendUpdate`` מחזיר עריכה ל-``_pending``
      // בכשל חולף; סבב יחיד לא מנקז אותה, ו-``destroy`` — שמבטל את טיימר
      // ההתפרצות שהיה מנסה שוב — היה מוחק אותה. הסבב השני הוא הניסיון
      // החוזר. חסום ל-2 כדי לא לתלות את הפירוק על רשת שנפלה לגמרי.
      for (let round = 0; round < 2; round++){
        const els = [];
        try {
          for (const entry of this.notes.values()){
            if (entry && entry.el) els.push(entry.el);
          }
        } catch(_) {}
        for (const el of els){
          try { await this._flushFor(el); } catch(_) {}
        }
        try { if (!this._pending || this._pending.size === 0) break; } catch(_) { break; }
      }
    }

    /**
     * מפרק את המנהל — **אחרי** שכל מה שבתור נשמר.
     *
     * **סדר, לא נימוס.** תור השמירה עובד עם debounce, ולכן עריכה שנעשתה
     * רגע לפני החלפת קובץ עדיין ממתינה בתור. פירוק לפני ריקון היה מוחק
     * אותה יחד עם המנהל, והמשתמש היה מגלה שהעריכה האחרונה נעלמה — בלי
     * שום סימן. זו בדיוק תקלת הסדר שכבר נתפסה פעם, כשהצ'קבוקס נדרס על ידי
     * ``_queueSave`` תלוי ותוקנה ב-``_flushFor`` שקודם לו.
     *
     * ``await`` על הפירוק הוא מה שמאפשר למאזין להחליף יעד רק אחרי
     * שהכתיבות נחתו.
     */
    async destroy(){
      // מסומן מיד, כדי ש-``_init`` שעדיין באוויר יבטל את עצמו אחרי הטעינה.
      this._destroyed = true;
      // 0) **החלונות של הפתקים של המנהל הזה נסגרים מיד**, בלי להחזיר מיקוד לפתק שעומד לרדת: חלון אישור מחיקה שנשאר היה
      //    משאיר את העמוד אינרטי מאחוריו (``showModal``) עד רענון, וחלון תזכורת שנשאר — מועד של פתק שאינו. מחיקה שכבר יצאה
      //    אינה מבוטלת: היא נגמרת לבד, וכשל שלה מגיע בטוסט (``confirmDelete``).
      if (openDeleteConfirm && openDeleteConfirm.mgr === this) openDeleteConfirm.close({ returnFocus: false });
      if (this._openReminder) this._openReminder.close({ returnFocus: false });
      // 1) לרוקן את התור — **לפני** ביטול הטיימרים והניקוי.
      try { await this._flushAll(); } catch(_) {}
      // 1א) פתק שעדכון מהשרת מחכה בו להחלטה לא נשלח (``_flushAll`` מדלג עליו), ומה שהוקלד בו נשמר בדפדפן
      //     כדי שיחזור עם ההתראה כשהפתק יוצג שוב (``_persistHeldDrafts``).
      this._persistHeldDrafts();
      // 2) לעצור טיימרים ופריימים תלויים — וגם את הדגימה, שאחרת הייתה ממשיכה לשאול על משטח שכבר אינו.
      if (this._livePoll) { this._livePoll.destroy(); this._livePoll = null; }
      //    וההודעה "אין חיבור לשרת": היא תלויה מחוץ למכל, ולכן אינה יורדת עם הפתקים — היא מוסרת כאן, עם הטיימר של השורות
      //    והמאזינים שלה. שמירה שנגמרת אחרי הפירוק אינה בונה אותה מחדש (``_offlineNoticeController``).
      if (this._offlineNotice) { this._offlineNotice.destroy(); this._offlineNotice = null; }
      this._offlineIds.clear();
      this._offlineEpisode.clear();
      for (const entry of this.notes.values()) { if (entry && entry.pressTimer) clearTimeout(entry.pressTimer); }
      try { if (this._autoFlushTimer) clearInterval(this._autoFlushTimer); } catch(_) {}
      try {
        if (this._extentFrame && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(this._extentFrame);
      } catch(_) {}
      this._extentFrame = null;
      if (this._threadLayoutFrame && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(this._threadLayoutFrame);
      this._threadLayoutFrame = 0;
      try { this._saveDebounced && this._saveDebounced.cancel && this._saveDebounced.cancel(); } catch(_) {}
      // 3) להסיר כל מאזין שנרשם דרך ``_on``, ולנתק observers — אחרת כל
      //    החלפת קובץ הייתה מותירה מנהל מת שממשיך להאזין ל-scroll/resize.
      for (const h of this._boundHandlers.splice(0)){
        try { h.target.removeEventListener(h.type, h.fn, h.opts); }
        catch(_) { try { h.target.removeEventListener(h.type, h.fn); } catch(_) {} }
      }
      try { this._domObserver && this._domObserver.disconnect(); this._domObserver = null; } catch(_) {}
      try { this._resizeObserver && this._resizeObserver.disconnect(); this._resizeObserver = null; } catch(_) {}
      // המשקיפים של השרשורים — חיישני המקום, רוחב הפתקים וגודל החלונית. ``disconnect``
      // אינו זורק (DOM Standard), ולכן בלי ``try``.
      if (this._threadRoomObserver) { this._threadRoomObserver.disconnect(); this._threadRoomObserver = null; }
      if (this._threadSizeObserver) { this._threadSizeObserver.disconnect(); this._threadSizeObserver = null; }
      if (this._stampSizeObserver) { this._stampSizeObserver.disconnect(); this._stampSizeObserver = null; }
      if (this._threadPanelSizeObserver) { this._threadPanelSizeObserver.disconnect(); this._threadPanelSizeObserver = null; }
      // 4) להסיר את הפתקים ואת ה-FAB — ואת סימן המחווה, אם פירוק קרה באמצע גרירה (``_setGestureActive``).
      this._setGestureActive(false);
      this._clearAllNotes();
      try {
        const fab = this.container && this.container.querySelector
          ? this.container.querySelector('.sticky-note-fab')
          : null;
        if (fab && fab.remove) fab.remove();
      } catch(_) {}
    }

    _clearAllNotes(){
      try {
        for (const [id, entry] of this.notes.entries()){
          // אותו נימוק כמו במחיקת פתק בודד: טיימר ההתפרצות מחזיק הפניה
          // ל-``entry``, והוא ימשיך לרוץ אחרי שהאלמנט ירד מה-DOM.
          try { if (entry && entry.el) this._clearUndoTimer(entry.el); } catch(_) {}
          // פתק שעוד יוצא מהכפתור: בדפדפן הריפו פירוק הוא החלפת קובץ, וההעתק היה נוחת מעל הקובץ הבא (``_growNoteFrom``).
          this._finishNoteGrowth(entry);
          this._teardownNoteSearchOf(entry);
          this._teardownThreadsOf(entry);
          try { entry && entry.el && entry.el.remove && entry.el.remove(); } catch(_) {}
        }
      } catch(_) {}
      this.notes.clear();
      this._updateSurfaceExtent();
    }

    _loadCacheAndRender(){
      if (!this._cacheKey) return;   // הארכיון — אין לו קאש
      try {
        const raw = localStorage.getItem(this._cacheKey);
        if (!raw) return;
        const parsed = JSON.parse(raw);
        if (!parsed || !Array.isArray(parsed.notes)) return;
        const ts = Number(parsed.ts || 0);
        if (ts && (Date.now() - ts) > CACHE_TTL_MS) return;
        // ``_renderingFromCache`` — על טיוטה שנמצאה באחסון לא מכריעים מול הקאש (``_restoreHeldDraft``).
        this._renderingFromCache = true;
        try {
          (parsed.notes || []).forEach(n => this._renderNote(n));
        } finally {
          this._renderingFromCache = false;
        }
        this._renderedFromCache = true;
      } catch(_) {}
    }

    _saveCache(notesArray){
      if (!this._cacheKey) return;   // הארכיון — אין לו קאש
      try {
        // **הקאש אינו שומר שרשורים.** הוא מוצג לפני שהרשימה הטרייה מגיעה, ובועה ישנה
        // הייתה מציגה "מחכה לך" על שרשור שכבר נענה — מצב שאינו קיים. בלי שרשורים בקאש,
        // הבועות מופיעות רק מהשרת. **וגם לא את סימן השינוי שלהם** (``threads_revision``): פתק שמוצג מהקאש בלי בועות,
        // עם הסימן של הרשימה הקודמת, היה נראה לדגימה מעודכן — והבועות שלו לא היו מגיעות עד שמשהו בשרשורים משתנה.
        const notes = (Array.isArray(notesArray) ? notesArray : []).map((n) => {
          if (!n || typeof n !== 'object' || !('threads' in n || 'threads_revision' in n)) return n;
          const copy = Object.assign({}, n);
          delete copy.threads;
          delete copy.threads_revision;
          return copy;
        });
        const payload = { ts: Date.now(), notes };
        localStorage.setItem(this._cacheKey, JSON.stringify(payload));
      } catch(err) {
        // אחסון מלא או חסום (מצב פרטי). הקאש הוא רק מה שמוצג לפני שהרשימה מהשרת מגיעה, והטעינה
        // מיישרת אותו (``loadNotes``) — אבל קאש ישן הוא בדיוק מה שמציג גרסה ישנה, ולכן הכשל נרשם.
        console.warn('sticky notes: writing the local cache failed', err);
      }
    }
  }

  // Expose
  StickyMdRender.mixInto(StickyNotesManager.prototype);
  window.StickyNotesManager = StickyNotesManager;

  window.StickyNotesText = Object.freeze({ inlineCodeSegments, fillInlineCode });

  /**
   * **הקריאה של החותמת "הוחלט בלעדיך" — לכרטיס הסגור בעמוד הקבצים** (``note-cards.js``), שמציג טבעת כשהחותמת דולקת.
   * אותה פונקציה של הפתק, ולא עותק שלה: מה ש"דולקת" אומר נכתב פעם אחת.
   */
  window.StickyNotesStamp = Object.freeze({ decisionStampOf, stampPlacement, label: DECISION_STAMP_LABEL });
  // ההודעות כשפתק חדש לא נוצר — "שמור כפתק" (``md-summary.js``) קורא מכאן, ולא מעותק (``NOTE_CREATE_MESSAGES``).
  window.StickyNotesCreateMessages = NOTE_CREATE_MESSAGES;

  /**
   * **הדפיקה של "עצר ומחכה לך" — לכרטיס הסגור בעמוד הקבצים** (``note-cards.js``): אותו שעון משותף ואותו ניסוח של
   * הבועות, ולא עותק שלהם.
   */
  window.StickyNotesKnock = Object.freeze({ align: alignKnocks, label: KNOCK_LABEL });

  /**
   * הצורה שבה גוף של פתק נשלח לשרת (``withContentB64``: ``content_b64`` במקום ``content``). "שמור כפתק" של "סכם את
   * המסמך" (``md-summary.js``) יוצר פתק דרך אותו נתיב של הלוח, ושולח את הגוף באותה צורה — ולא בעותק שני של הקידוד.
   */
  window.StickyNotesTransport = Object.freeze({ withContentB64 });

  /**
   * מה שעמוד הקבצים צריך מהקובץ הזה כדי לפרוש את שורת הכרטיסים באותם מספרים שעמוד הלוח
   * בודק לפיהם נעיצה — ראו ``FILES_PAGE_CARD_W`` ו-``FILES_PAGE_ROW_WIDTH_KEY``.
   */
  window.StickyNotesFilesPage = Object.freeze({
    CARD_W: FILES_PAGE_CARD_W,
    CARD_GAP: FILES_PAGE_CARD_GAP,
    cardsThatFit: filesPageCardsThatFit,
    recordRowWidth: recordFilesPageRowWidth,
    deviceLimit: filesPageDeviceLimit,
  });

  // Minimal styles for reminder modal (scoped)
  try {
    const style = document.createElement('style');
    style.textContent = (
      '.sticky-reminder-modal{position:fixed;inset:0;z-index:99999;display:flex;align-items:center;justify-content:center;}'+
      '.sticky-reminder-backdrop{position:absolute;inset:0;background:rgba(0,0,0,.5);backdrop-filter:blur(2px);}'+
      '.sticky-reminder-card{position:relative;background:var(--card-bg,rgba(255,255,255,0.95));color:var(--text-primary,#1f2933);border-radius:14px;box-shadow:0 12px 32px rgba(0,0,0,.25);width:min(420px,92vw);padding:12px;}'+
      '.sticky-reminder-header{display:flex;align-items:center;justify-content:space-between;padding:6px 8px 8px;}'+
      '.sticky-reminder-title{font-weight:700;font-size:1.05rem;}'+
      '.sticky-reminder-close{border:none;background:transparent;font-size:20px;cursor:pointer;color:var(--text-muted,#555);}'+
      // המועד ו"בטל" (``_renderReminderWhen``): נדחפים אל ה-× ב-``margin-inline-start: auto`` — תכונה לוגית, ולכן בצד
      // השמאלי בחלון ``dir="rtl"`` בלי ``left`` פיזי. בלי צבע משלהם: יורשים את צבע הכרטיס, כמו הכותרת שלידם.
      // ``[hidden]`` במפורש, כי ``display:flex`` של הכלל גובר על ``display:none`` שהדפדפן נותן ל-``hidden``.
      '.sticky-reminder-when{display:flex;align-items:center;gap:6px;margin-inline-start:auto;margin-inline-end:10px;white-space:nowrap;font-variant-numeric:tabular-nums;}'+
      '.sticky-reminder-when[hidden]{display:none;}'+
      '.sr-cancel{padding:.15rem .4rem;border-radius:8px;border:1px solid var(--glass-border,rgba(0,0,0,.12));background:var(--bg-secondary,#f7fafc);color:var(--text-primary,#1f2933);cursor:pointer;line-height:1.2;}'+
      '.sr-cancel:hover{background:var(--bg-tertiary,#edf2f7);}'+
      '.sr-cancel:disabled{opacity:.5;cursor:default;}'+
      '.sticky-reminder-body{display:flex;flex-direction:column;gap:12px;padding:6px 8px 10px;}'+
      '.sticky-reminder-section{display:block;}'+
      '.sticky-reminder-subtitle{font-weight:600;margin-bottom:6px;}'+
      '.sticky-reminder-grid{display:grid;grid-template-columns:repeat(2,1fr);gap:6px;}'+
      '.sr-btn{padding:.5rem .75rem;border-radius:10px;border:1px solid var(--glass-border,rgba(0,0,0,.12));background:var(--bg-secondary,#f7fafc);color:var(--text-primary,#1f2933);cursor:pointer;}'+
      '.sr-btn:hover{background:var(--bg-tertiary,#edf2f7);}'+
      '.sticky-reminder-row{display:flex;gap:8px;align-items:center;}'+
      '.sr-dt{flex:1;min-width:0;padding:.5rem .6rem;border:1px solid var(--glass-border,#ddd);border-radius:8px;background:var(--bg-primary,#fff);color:var(--text-primary,inherit);}'+
      '.sr-save{padding:.5rem .75rem;border-radius:10px;border:1px solid var(--glass-border,rgba(0,0,0,.12));background:var(--primary,#667eea);color:var(--text-on-primary,#fff);cursor:pointer;}'
    );
    document.head.appendChild(style);
  } catch(_) {}

})();
