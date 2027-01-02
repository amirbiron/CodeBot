// החוט האדום שתופר את הפתקים: הוא נשלף מחור בפתק אחד, נכנס לחור בפתק הבא, ובקצה שלו מחט. הוא נמשך תוך כדי גלילה, ואף
// פעם לא נסוג.
//
// **כל הגאומטריה היא בפיקסלים של הלוח, מהפינה השמאלית העליונה שלו** — הפרשים בין מלבנים שנמדדו, ב-SVG שממלא את הלוח
// (H7, ה-false positive של מערכת צירים משלה). העמוד הוא מימין לשמאל: הפתק הבא בשורה יושב משמאל לקודם. הצורות והמספרים —
// מההדגמה שאושרה (``home-notes-demo.html`` ב-Ck).

const SVG_NS = 'http://www.w3.org/2000/svg';

/** כמה טורים יש עכשיו ללוח: 3, 2 (טאבלט לאורך) או 1 (טלפון). נקרא מ-``home-notes.css``, שבו נקודות השבירה. */
export const columnsOf = (board) => Number(getComputedStyle(board).getPropertyValue('--home-columns'));

/** כמה עמוק בתוך הפתק החור, בפיקסלים מהקצה שלו. */
const HOLE_INSET = 8;

/** מאיפה לאן, לפי הסדר. הקטע האחרון חוזר מהסשן הבא למסמך. */
const ROUTE = [['hero', 'end'], ['end', 'doc'], ['doc', 'plan'], ['plan', 'thread'], ['thread', 'find'], ['find', 'next'], ['next', 'doc']];

function shape(parent, tag, attributes) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes)) el.setAttribute(name, value);
  parent.append(el);
  return el;
}

/** המחט: הקצה החד ב-``(0, 0)``, והחור שלה מאחור. מצוירת כשהיא מצביעה ימינה. */
function needle(svg) {
  const group = shape(svg, 'g', { class: 'home-needle' });
  shape(group, 'path', { d: 'M4 0C-10 -6.2 -44 -7 -58 -5.4Q-66 -4 -66 0Q-66 4 -58 5.4C-44 7 -10 6.2 4 0Z', fill: '#e9eef2', stroke: '#1d2327', 'stroke-width': 1.6 });
  shape(group, 'rect', { x: -60, y: -1.9, width: 15, height: 3.8, rx: 1.9, fill: '#232a2e' });
  shape(group, 'path', { d: 'M-38 -2.6L-8 -1.2', stroke: '#fff', 'stroke-width': 1.6, 'stroke-linecap': 'round' });
  return group;
}

const curve = ([x1, y1], [cx1, cy1], [cx2, cy2], [x2, y2]) => `M${x1} ${y1}C${cx1} ${cy1} ${cx2} ${cy2} ${x2} ${y2}`;

/**
 * המסלול של קטע אחד: ``{d, shadow, start, end}``. ``a`` ו-``b`` — המלבנים של שני הפתקים.
 * הצל הוא אותה עקומה, כמה פיקסלים למטה; בחזרה למסמך ברוחב של שני טורים הוא בדיוק תחת החוט.
 */
function path(link, a, b, first, columns) {
  const phone = columns === 1, narrow = columns < 3;
  const sewn = (start, c1, c2, end) => ({
    start, end, d: curve(start, c1, c2, end),
    shadow: curve([start[0], start[1] + 5], [c1[0], c1[1] + 7], [c2[0], c2[1] + 7], [end[0], end[1] + 5]),
  });

  if (link.back && narrow) {
    // שני טורים: החוט עולה ברווח שביניהם, ולא מעל פתק.
    const gap = b.right + (first.left - b.right) / 2;
    const start = [a.left + a.width * 0.84, a.top + HOLE_INSET], end = [b.right - HOLE_INSET, b.top + b.height * 0.72];
    const d = `M${start[0]} ${start[1]}C${start[0]} ${start[1] - 56} ${gap} ${start[1] - 20} ${gap} ${start[1] - 96}`
      + `L${gap} ${end[1] + 80}C${gap} ${end[1] + 20} ${gap - 4} ${end[1]} ${end[0]} ${end[1]}`;
    return { start, end, d, shadow: d };
  }
  if (link.back) {
    const start = [a.left + a.width * 0.36, a.top + HOLE_INSET], end = [b.left + b.width * 0.2, b.bottom - HOLE_INSET];
    const reach = Math.max(70, Math.abs(end[1] - start[1]) * 0.9);
    return sewn(start, [start[0], start[1] - reach], [end[0], end[1] + reach], end);
  }
  if (link.from === 'hero') {
    const start = [a.right - HOLE_INSET, a.top + a.height * 0.5], end = [b.left + b.width * (narrow ? 0.8 : 0.6), b.top + HOLE_INSET];
    return sewn(start, [start[0] + Math.max(70, (end[0] - start[0]) * 0.9), start[1] - 20],
      [end[0] + (narrow ? 34 : 0), end[1] - Math.max(150, (end[1] - start[1]) * 0.62)], end);
  }
  if (a.left >= b.right - 20 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 60) {
    // הפתק הבא באותה שורה, משמאל.
    const start = [a.left + HOLE_INSET, a.top + a.height * 0.42], end = [b.right - HOLE_INSET, b.top + Math.min(b.height * 0.4, 150)];
    const reach = Math.max(50, (start[0] - end[0]) * 0.75);
    return sewn(start, [start[0] - reach, start[1] + 46], [end[0] + reach, end[1] - 46], end);
  }
  // הפתק הבא בשורה שמתחת.
  const start = [a.left + a.width * (phone ? 0.72 : 0.3), a.bottom - HOLE_INSET];
  const end = [b.left + b.width * (phone ? 0.24 : 0.3), b.top + HOLE_INSET];
  const reach = Math.max(54, Math.abs(end[1] - start[1]) * 0.85);
  return sewn(start, [start[0], start[1] + reach], [end[0], end[1] - reach], end);
}

/**
 * ``board`` — הלוח; ``svg`` — השכבה הריקה שבתבנית; ``label`` — "והמסמך מתעדכן"; ``noteBox(id)`` — האלמנט שהחוט מחובר אליו
 * עכשיו (הפתק, או המקום הריק שהוא השאיר); ``draggedDown(id)`` — כמה פיקסלים הוא נגרר למטה מהמקום שלו (שלילי: למעלה);
 * ``onReach(id)`` — החוט הגיע לפתק.
 *
 * מחזיר ``{draw}``: למדוד ולצייר שוב. מי שקורא אחראי לקרוא לו בכל שינוי בפריסה או בחלון (``settle`` ב-``page.mjs``); רק
 * הגלילה נקלטת כאן לבד.
 */
export function createRedThread({ board, svg, label, noteBox, draggedDown, onReach }) {
  const calm = window.matchMedia('(prefers-reduced-motion: reduce)');
  const links = ROUTE.map(([from, to]) => ({
    from, to, back: from === 'next', reached: false,
    shade: shape(svg, 'path', { class: 'home-thread-shade' }),
    line: shape(svg, 'path', { class: 'home-thread-line' }),
    out: shape(svg, 'circle', { class: 'home-thread-hole', r: 4 }),
    in: shape(svg, 'circle', { class: 'home-thread-hole', r: 4 }),
  }));
  const tip = needle(svg);

  // כמה קטעים נתפרו (שבר — באמצע קטע), ועד איפה הגלילה כבר הגיעה. בהפחתת תנועה החוט מצויר כולו מההתחלה.
  let sewn = calm.matches ? links.length : 0;
  let target = sewn;
  let frame = 0;

  const live = () => links.filter((link) => !link.skip);

  function measure() {
    const origin = board.getBoundingClientRect(), columns = columnsOf(board);
    const box = (id) => {
      const r = noteBox(id).getBoundingClientRect();
      return { left: r.left - origin.left, right: r.right - origin.left, top: r.top - origin.top, bottom: r.bottom - origin.top, width: r.width, height: r.height };
    };
    const first = box('end');
    for (const link of links) {
      link.skip = columns === 1 && (link.back || link.from === 'hero');
      const route = path(link, box(link.from), box(link.to), first, columns);
      link.line.setAttribute('d', route.d);
      link.shade.setAttribute('d', route.shadow);
      link.restY = route.start[1] - draggedDown(link.from);
      link.length = link.line.getTotalLength();
      link.shadeLength = link.shade.getTotalLength();
      link.inTheGap = link.back && columns < 3;
      for (const [hole, [x, y]] of [[link.out, route.start], [link.in, route.end]]) {
        hole.setAttribute('cx', x);
        hole.setAttribute('cy', y);
      }
    }
  }

  function show() {
    const route = live(), reach = Math.min(sewn, route.length);
    tip.style.opacity = 0;
    for (const link of links) {
      const i = route.indexOf(link);
      const part = i < 0 ? 0 : Math.max(0, Math.min(1, reach - i));
      for (const [line, length] of [[link.line, link.length], [link.shade, link.shadeLength]]) {
        line.style.strokeDasharray = `${length * part} ${length + 9}`;
        line.style.opacity = part ? 1 : 0;
      }
      link.out.style.opacity = part > 0 ? 1 : 0;
      link.in.style.opacity = part >= 1 ? 1 : 0;
      if (part >= 1 && !link.reached) {
        link.reached = true;
        if (!calm.matches) onReach(link.to);
      }
      const atTheEnd = i === route.length - 1 && reach >= route.length;
      if (part > 0 && (part < 1 || atTheEnd)) {
        const at = part * link.length, p = link.line.getPointAtLength(at), behind = link.line.getPointAtLength(Math.max(0, at - 16));
        const turn = Math.atan2(p.y - behind.y, p.x - behind.x) * 180 / Math.PI;
        tip.setAttribute('transform', `translate(${p.x} ${p.y}) rotate(${turn})`);
        tip.style.opacity = 1;
      }
    }
    const last = links.at(-1);
    label.classList.toggle('is-on', !last.skip && reach >= route.length);
    if (!last.skip) {
      const p = last.line.getPointAtLength(last.inTheGap ? 104 : last.length * 0.5);
      label.style.left = `${p.x}px`;
      label.style.top = `${p.y}px`;
    }
  }

  function step() {
    frame = 0;
    sewn += (target - sewn) * 0.09;
    if (Math.abs(target - sewn) < 0.004) sewn = target;
    show();
    if (sewn !== target) frame = requestAnimationFrame(step);
  }

  /**
   * עד איפה החוט צריך להגיע לפי הגלילה. רק קדימה: מי שגולל בחזרה רואה את מה שכבר נתפר.
   *
   * **הקצב נקבע לפי המקומות של הפתקים בלוח** (``restY``), **ולא לפי המקום שאליו גררו אותם.** בלוח הפתק האחרון תמיד מתחת
   * לפתיחה, ולכן הטווח חיובי. לפי המקום שעל המסך, "הסשן הבא" שנגרר אל ראש הלוח הפך את הטווח לשלילי, והחוט נעצר.
   */
  function follow() {
    const route = live();
    if (calm.matches) {
      sewn = target = links.length;
      show();
      return;
    }
    const from = route[0].restY, to = route.at(-1).restY;
    const line = window.innerHeight * 0.76 - board.getBoundingClientRect().top;
    target = Math.max(target, Math.min(route.length, Math.max(0, (line - from) / (to - from + 60)) * route.length));
    if (!frame && target !== sewn) frame = requestAnimationFrame(step);
  }

  const draw = () => { measure(); show(); follow(); };

  // **בשלב הלכידה:** ב-``base.html`` מי שגולל הוא ``body`` ולא החלון, ואירוע ``scroll`` של אלמנט לא מבעבע. מאזין רגיל על
  // ``window`` לא היה נקרא אף פעם, והחוט לא היה זז.
  document.addEventListener('scroll', follow, { passive: true, capture: true });
  calm.addEventListener('change', draw);
  draw();

  return { draw };
}
