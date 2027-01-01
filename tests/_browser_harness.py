"""מגע אמיתי, דגימת תנאי והקמת עמוד — לבדיקות הדפדפן שרצות בעמוד אמיתי במגע של טאבלט.

**למה קובץ משותף.** כמה קובצי דפדפן צריכים בדיוק את אותם כלים, והם נכתבו
לראשונה בתוך ``tests/test_repo_notes_browser.py``. עותק שני היה נסחף מהראשון ביום
שאחד מהם מתוקן — למשל ביום שמישהו מגלה פרט נוסף בפרוטוקול המגע.

**ומה אין כאן, בכוונה: הרמת הדפדפן.** היא נשארת בקובצי ``*_browser.py``, כי
``tests/test_browser_suite_is_gated_once.py`` מוודא שרק שם, ובשער שב-``tests/conftest.py``,
מרימים דפדפן. ``open_admin_page`` מקבלת דפדפן שכבר הורם, ומקימה בו רק את העמוד.
"""

from __future__ import annotations

import json
import struct
import time
import zlib
from urllib.parse import urlsplit

#: כמה מחכים לתנאי שתלוי ברשת, ברינדור או בגלילה חלקה. ``wait_for_function`` חסום:
#: ה-CSP של העמודים אוסר ``unsafe-eval``, ולכן תנאים נדגמים מכאן.
WAIT_S = 15.0


def poll(page, js: str, what: str, arg=None):
    """דוגם תנאי בדף עד שהוא מתקיים, או נכשל עם ``what`` — לעולם לא תלוי לנצח.

    התנאי מתקיים כשהסקריפט מחזיר ``true``, או מילון שה-``ok`` שבו אמת. כל ערך אחר
    הוא המצב שנצפה, והאחרון שבהם נכנס להודעת הכישלון: כישלון אומר מה נמדד, ולא
    רק מה לא קרה.
    """
    deadline = time.monotonic() + WAIT_S
    while True:
        value = page.evaluate(js, arg)
        if value is True or (isinstance(value, dict) and value.get("ok")):
            return value
        if time.monotonic() > deadline:
            raise AssertionError(f"לא התקיים תוך {WAIT_S} שניות: {what} — נצפה לאחרונה: {value!r}")
        time.sleep(0.1)


#: הפרות CSP נאספות ב-``window.__csp`` מהרגע הראשון של העמוד. נכנס ב-``add_init_script``, לפני הניווט.
RECORD_CSP_VIOLATIONS_JS = """
window.__csp = [];
document.addEventListener('securitypolicyviolation', (e) => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI));
"""

#: ``({ paper, skip }) => {checked, low}``: יחס הניגודיות (WCAG 2.x) של כל טקסט מול הרקע שמתחתיו, ומי שמתחת לסף שלו: 3 לטקסט גדול, 4.5 לשאר.
#: ``paper`` — מול לבן, בלי הרקעים: הדמיית ההדפסה של Chromium משאירה אותם ב-computed style, והמדפסת לא מדפיסה אותם. ``skip`` — בוררים של
#: טקסט ששקוף בכוונה.
LOW_CONTRAST_JS = """({ paper, skip }) => {
  const parse = (c) => { const m = c.match(/[\\d.]+/g).map(Number), k = c.startsWith('color(') ? 255 : 1; return [m[0] * k, m[1] * k, m[2] * k, m[3] ?? 1]; };
  const over = (f, b) => [0, 1, 2].map((i) => f[i] * f[3] + b[i] * (1 - f[3])).concat(1);
  const lum = (c) => { const [r, g, b] = c.map((x) => (x /= 255) <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const low = [];
  let checked = 0;
  document.querySelectorAll('body *').forEach((e) => {
    if (e.closest(['script, style, svg', ...skip].join()) || !e.offsetParent || ![...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) return;
    let bg = [255, 255, 255, 1];
    const chain = [];
    for (let p = e; p; p = p.parentElement) chain.push(p);
    if (!paper) chain.reverse().forEach((p) => { const c = parse(getComputedStyle(p).backgroundColor); if (c[3] > 0) bg = over(c, bg); });
    const s = getComputedStyle(e), px = parseFloat(s.fontSize), large = px >= 24 || (px >= 18.66 && +s.fontWeight >= 700);
    const a = lum(over(parse(s.color), bg)), b = lum(bg), ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    checked += 1;
    if (ratio < (large ? 3 : 4.5)) low.push(e.textContent.trim().slice(0, 30) + ' ' + ratio.toFixed(2));
  });
  return { checked, low };
}"""


class Touch:
    """מגע דרך צינור הקלט של הדפדפן, ולא ``TouchEvent`` שנבנה ב-JS — שאינו מפעיל גלילה.

    מקור: ``Input.dispatchTouchEvent`` בהגדרות הפרוטוקול שנשלחות עם
    Playwright 1.49 (``driver/package/types/protocol.d.ts``): ``touchEnd`` חייב
    להגיע בלי נקודות מגע, ו-``x``/``y`` הם פיקסלי CSS ביחס לאזור התצוגה.
    """

    def __init__(self, cdp):
        self.cdp = cdp

    # **שלושת השלבים של נגיעה, כל אחד לחוד** — למי שבודק מה קורה באמצעה, כשהאצבע
    # עוד על המסך (למשל: פתק שנגרר כבר עלה מעל שכניו). ``swipe`` ו-``tap`` בנויים מהם.

    def start(self, x, y):
        self.cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})

    def move(self, x, y):
        self.cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x, "y": y}]})

    def end(self):
        self.cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

    def swipe(self, x, y, dx, dy, steps=8):
        self.start(x, y)
        for i in range(1, steps + 1):
            self.move(x + dx * i / steps, y + dy * i / steps)
        self.end()

    def tap(self, x, y):
        self.start(x, y)
        self.end()


#: מרכז האלמנט, ומה הדפדפן מוצא בנקודה הזו. ``ok`` רק כשאף אנימציה אינה מזיזה
#: אותו: הכותרות של ``md_preview.html`` נכנסות באנימציה (``#md-content > *``), והקישור
#: שליד כותרת זז ומשנה גודל בזמנה — נגיעה שנמדדה באמצעה פספסה אותו. גם חלוניות
#: התפריטים של הסרגל העליון נפתחות במעבר, ותוכן ההמבורגר נפתח בגובה שגדל.
#:
#: **"מזיזה" היא אנימציה שרצה**, ולא כל מה ש-``getAnimations()`` מחזיר: אנימציה
#: שהסתיימה עם ``forwards`` נשארת ברשימה במצב ``finished``. כך כרטיסי עמוד הקבצים
#: (``.stagger-feed > *`` ב-``animations.css``): נמדד ``slideUpFade`` במצב ``finished``
#: גם שנייה וחצי אחרי הטעינה, ובלי הבדיקה הזו אף כפתור בכרטיס לא היה מקבל נגיעה.
#: ``paused`` ו-``finished`` הם המצבים שבהם ``currentTime`` אינו מתקדם (MDN,
#: ``Animation.playState``).
#:
#: **ומה שזז בלי אנימציה משלו:** אלמנט שאח שלו משנה גובה זז בזרימה, ואף אנימציה אינה על
#: אב שלו. לכן גם המלבן נמדד בשני פריימים רצופים ומושווה — אותה הגדרה של "יציב" כמו
#: ב-Playwright 1.49 (``_stableRafCount``, ו-``rafCountForStablePosition`` של כרומיום הוא 1:
#: אותו מלבן בשני פריימים רצופים). נמדד ב-28.11.2026: צעד בצ'קליסט "צעדים ראשונים" שנסגר בקפיץ
#: הזיז את הצעד שמתחתיו מ-750 ל-652 כש-``moving`` היה false, והנגיעה פתחה את הצעד שאחריו.
CENTER_JS = """async ([sel, index]) => {
  const el = document.querySelectorAll(sel)[index];
  const frame = () => new Promise((resolve) => requestAnimationFrame(resolve));
  await frame();
  const before = el.getBoundingClientRect();
  await frame();
  const r = el.getBoundingClientRect();
  const still = r.left === before.left && r.top === before.top
    && r.width === before.width && r.height === before.height;
  const moving = document.getAnimations().some(a => a.playState === 'running'
    && a.effect && a.effect.target && a.effect.target.contains(el));
  const x = r.left + r.width / 2, y = r.top + r.height / 2;
  const onScreen = y >= 0 && y <= innerHeight && x >= 0 && x <= innerWidth;
  const hit = onScreen ? document.elementFromPoint(x, y) : null;
  return {ok: !moving && still, x, y, onScreen, hitsIt: !!hit && (hit === el || el.contains(hit))};
}"""


#: **"הכול נרגע": אין אנימציה שרצה ועוד תסתיים.** אנימציה בלי סוף היא מצב ולא מעבר, והמתנה שהיא תיגמר לא נגמרת: בתפריט ה-🚀
#: שבסרגל העליון, האייקון של "ערכת נושא" מחליף צבע כל הזמן (``colorShift`` ב-``base.html``), גם כשהתפריט סגור. ביטוי JS של
#: פונקציה ``(animation) => boolean``, לשימוש ב-``getAnimations().some(...)``.
STILL_GOING_JS = "((a) => a.playState === 'running' && a.effect && a.effect.getComputedTiming().endTime !== Infinity)"


#: **איפה הדפדפן צייר תו.** ביטוי JS של פונקציה ``(el, i) => DOMRect``: המלבן של התו במיקום ``i`` בטקסט של ``el``
#: (כמו ב-``el.textContent``, גם כשהטקסט מפוצל לכמה צמתים), או ``null`` כשאין תו כזה. ``CHAR_X_JS`` ו-``ONE_LINE_JS``
#: בנויים עליו; משבצים אותם בתוך סקריפט מדידה (``"const x = " + CHAR_X_JS``). עבר לכאן מ-
#: ``tests/test_md_auto_dir_browser.py`` כשבדיקה שנייה הייתה צריכה אותו (``tests/test_sticky_inline_code_dir_browser.py``).
CHAR_RECT_JS = """(el, i) => {
  const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  let n, seen = 0;
  while ((n = w.nextNode())) {
    if (i < seen + n.data.length) {
      const r = document.createRange();
      r.setStart(n, i - seen); r.setEnd(n, i - seen + 1);
      return r.getBoundingClientRect();
    }
    seen += n.data.length;
  }
  return null;
}"""

#: ``(el, i) => x``: המרכז האופקי, בפיקסלי CSS, של התו במיקום ``i``, או ``null``. כך בודקים סדר על המסך ולא ב-DOM:
#: ב-``--flag`` המקף הראשון צריך להיות משמאל ל-``f``, ובשם קובץ עברי הסיומת משמאל לשם.
CHAR_X_JS = """(el, i) => {
  const b = (""" + CHAR_RECT_JS + """)(el, i);
  return b ? b.left + b.width / 2 : null;
}"""

#: ``(el) => bool``: האם הטקסט של ``el`` כולו על שורת מסך אחת — התו הראשון והאחרון באותו גובה. **תנאי מקדים להשוואה
#: של ``CHAR_X_JS``**: בטקסט שנשבר לכמה שורות, תו בשורה השנייה יכול להיות מכל צד של תו בראשונה, וההשוואה אינה אומרת
#: דבר. כך קרה בבניית ``tests/test_sticky_inline_code_dir_browser.py``: שם קובץ בכותרת של כרטיס צר נשבר לשלוש שורות,
#: ובדיקת סדר אחת עברה בו במקרה.
ONE_LINE_JS = """(el) => {
  const rect = (""" + CHAR_RECT_JS + """);
  const first = rect(el, 0), last = rect(el, el.textContent.length - 1);
  if (!first || !last) return false;
  const mid = (b) => (b.top + b.bottom) / 2;
  return Math.abs(mid(first) - mid(last)) < first.height / 2;
}"""


#: ``(el) => {...}``: **הצורה של שם קובץ עברי שמפורק** (``FileName.parts`` ב-``utils/file-name.js``: עברית, ואחריה
#: חלק לטיני לפני הסיומת). השם מתחיל בצד ימין, החלק הלטיני האחרון משמאל לעברית, הנקודה משמאל לחלק הלטיני, והסיומת
#: משמאל לנקודה — כלומר הסיומת בקצה השמאלי. בלי הפירוק הנקודה והסיומת נדבקות לחלק הלטיני ויושבות בקצה הימני שלו,
#: באמצע השם. ``one_line`` — תנאי מקדים לשאר (``ONE_LINE_JS``). משותף ל-``tests/test_sticky_inline_code_dir_browser.py``,
#: ל-``tests/test_md_auto_dir_browser.py`` ול-``tests/test_file_name_display_browser.py``.
FILE_NAME_SHAPE_JS = """(el) => {
  const x = (""" + CHAR_X_JS + """);
  const t = el.textContent, dot = t.lastIndexOf('.');
  let hebrew = -1, tail = -1;
  for (let i = dot - 1; i >= 0; i--) if (/\\p{Script=Hebrew}/u.test(t[i])) { hebrew = i; break; }
  for (let i = hebrew + 1; i < dot; i++) if (/\\p{Script=Latin}/u.test(t[i])) { tail = i; break; }
  return {
    one_line: (""" + ONE_LINE_JS + """)(el),
    starts_right: hebrew === 0 || x(el, 0) > x(el, hebrew),
    tail_left_of_hebrew: x(el, tail) < x(el, hebrew),
    dot_left_of_tail: x(el, dot) < x(el, tail),
    extension_left_of_dot: x(el, dot + 1) < x(el, dot),
  };
}"""

#: ``(el) => [{text, left, right}]``: **הטקסט של ``el`` כפי שהוא נראה, שורת מסך אחר שורת מסך** — התווים של כל שורה לפי
#: המיקום שלהם, **משמאל לימין**, והקצוות של השורה בפיקסלי CSS. מילה בעברית יוצאת לכן הפוכה (``shown_rtl``). כך משווים
#: סדר של שורה שלמה, ולא של זוגות תווים כמו ב-``CHAR_X_JS``.
SHOWN_ROWS_JS = """(el) => {
  const rows = [];
  const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = w.nextNode())) {
    for (let i = 0; i < n.data.length; i++) {
      const r = document.createRange();
      r.setStart(n, i); r.setEnd(n, i + 1);
      const b = r.getBoundingClientRect();
      if (!b.width) continue;
      const mid = (b.top + b.bottom) / 2;
      let row = rows.find((x) => Math.abs(x.mid - mid) < b.height / 2);
      if (!row) rows.push(row = {mid, chars: []});
      row.chars.push([b.left, b.right, n.data[i]]);
    }
  }
  return rows.map(({chars}) => {
    chars.sort((a, b) => a[0] - b[0]);
    const ink = chars.filter((c) => c[2].trim());
    return {text: chars.map((c) => c[2]).join('').trim(),
            left: ink.length ? ink[0][0] : 0, right: ink.length ? ink[ink.length - 1][1] : 0};
  }).filter((row) => row.text);
}"""


def shown_rtl(text: str) -> str:
    """מילים בעברית כפי שהן נראות כשקוראים את השורה משמאל לימין (``SHOWN_ROWS_JS``)."""
    return text[::-1]


#: **כתובות בקישורים, כפי שצוירו** (``RtlCode.isUrlLink``): ``([root, texts]) => {ok, links}``, ולכל טקסט של קישור ב-``texts``
#: — השורות שלו (``rows``), השורות של הבלוק שמכיל אותו (``line``: פסקה, תא, או שורת פתק), הקצה השמאלי של התוכן בבלוק,
#: וה-``href``. מחרוזת עד שכולם רונדרו, ל-``poll``. משותף לכל המשטחים: ``tests/test_url_link_browser.py``, הייצוא המעוצב,
#: תגובה בשרשור ופתק בתוך Claude.
URL_STATE_JS = """([root, texts]) => {
  const c = document.querySelector(root);
  if (!c) return 'no root';
  const rowsOf = """ + SHOWN_ROWS_JS + """;
  const all = [...c.querySelectorAll('a')];
  const links = {};
  for (const text of texts) {
    const a = all.find((x) => x.textContent === text);
    if (!a) return 'not rendered yet: ' + text;
    const rows = rowsOf(a);
    if (!rows.length) return 'not laid out yet: ' + text;
    const block = a.closest('p, li, td, .sticky-task-line');
    const s = getComputedStyle(block);
    links[text] = {rows, line: rowsOf(block), href: a.getAttribute('href'),
      content_left: block.getBoundingClientRect().left + parseFloat(s.paddingLeft) + parseFloat(s.borderLeftWidth)};
  }
  return {ok: true, links};
}"""


def assert_wrapped_from_the_left(link: dict) -> None:
    """כתובת ב-``URL_STATE_JS`` שנשברה לכמה שורות: כולן מתחילות מאותו מקום, בקצה השמאלי של התוכן."""
    lefts = [row["left"] for row in link["rows"]]
    assert len(lefts) > 1, f"הכתובת לא נשברה, ואין מה למדוד: {link}"
    assert max(lefts) - min(lefts) < 3 and abs(min(lefts) - link["content_left"]) < 3, link


def struck_through(page, link) -> bool:
    """האם מצויר קו לאורך כל הקישור ``link`` (locator), באמצע הגובה של הטקסט — **לפי הפיקסלים**: קו חוצה של אב לא עובר לתוך
    ``inline-block``, ו-``getComputedStyle`` של הקישור לא מגלה את זה. הקו התחתון של קישור נמצא מתחת לטווח שנבדק."""
    from io import BytesIO

    from PIL import Image

    link.scroll_into_view_if_needed()
    box = link.bounding_box()
    page.mouse.move(0, 0)
    shot = Image.open(BytesIO(page.screenshot(clip=box))).convert("RGB")
    paper = max(shot.getcolors(shot.width * shot.height))[1]
    rows = range(int(shot.height * 0.35), int(shot.height * 0.75))
    return any(
        sum(max(abs(a - b) for a, b in zip(shot.getpixel((x, y)), paper)) > 25 for x in range(shot.width)) > shot.width * 0.95
        for y in rows
    )


#: בוחר את כל התוכן של האלמנט הראשון ב-``selector`` שהטקסט שלו הוא ``text``. ``false`` כשאין כזה.
_SELECT_FOR_COPY_JS = """([selector, text]) => {
  const el = [...document.querySelectorAll(selector)].find((e) => e.textContent === text);
  if (!el) return false;
  const range = document.createRange();
  range.selectNodeContents(el);
  const sel = getSelection();
  sel.removeAllRanges();
  sel.addRange(range);
  return true;
}"""


def copied_to_clipboard(page, origin: str, selector: str, text: str) -> str:
    """**העתקה אמיתית ללוח:** בוחר את האלמנט שהטקסט שלו ``text``, לוחץ Ctrl+C כמו משתמש, וקורא את הלוח בחזרה
    (``navigator.clipboard.readText``). כך בודקים שהעתקה מחזירה את הטקסט כמו שנכתב — בלי תווי כיווניות נסתרים,
    וגם כשהוא מפוצל לכמה צמתים.

    ``origin`` מקבל הרשאת קריאה וכתיבה ללוח (``BrowserContext.grant_permissions``, ‏Playwright 1.49.0), והקריאה
    דורשת הקשר מאובטח — ``localhost`` או ``127.0.0.1`` מספיקים. נמדד בכרומיום 153 ב-13.11.2026: שם קובץ עברי
    שהסיומת שלו ב-``<bdi>`` חזר מהלוח זהה למקור.
    """
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=origin)
    assert page.evaluate(_SELECT_FOR_COPY_JS, [selector, text]), f"לא נמצא {selector} עם הטקסט {text!r}"
    page.keyboard.press("Control+C")
    return page.evaluate("() => navigator.clipboard.readText()")


def tap_on(page, touch, sel: str, index: int = 0) -> None:
    """נגיעה באלמנט שעל המסך, כשהוא כבר לא זז. אלמנט שאינו על המסך הוא כישלון הבדיקה, לא דילוג.

    ``hitsIt`` הוא תנאי מקדים ולא ההוכחה שהנגיעה הגיעה: במגע הדפדפן יכול להצמיד
    נגיעה לכפתור סמוך, ולכן מי שבודק **לאן** הגיעה נגיעה מודד את זה מהאירוע עצמו.
    """
    c = poll(page, CENTER_JS, f"{sel}[{index}] הפסיק לזוז", [sel, index])
    assert c["onScreen"] and c["hitsIt"], f"{sel}[{index}] אינו על המסך במקום שאפשר לגעת בו: {c}"
    touch.tap(c["x"], c["y"])


def finger_tap(cdp, x: float, y: float, radius: float = 1) -> None:
    """נגיעה קצרה באצבע ברוחב ``radius`` פיקסלים, דרך CDP. ``page.touchscreen.tap`` שולח אצבע ברדיוס 1, ולכן הוא לא רואה
    את מה ש-Chromium עושה לאצבע אמיתית: מצמיד נגיעה שליד אלמנט אל האלמנט עצמו."""
    point = {"x": x, "y": y, "radiusX": radius, "radiusY": radius}
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [point]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


#: נקודות בשטח המת סביב העורך: צמוד אליו מכל צד (בטווח של אצבע רחבה), ובאמצע השטח שבינו לבין קצה המסך. נקודה שיש בה
#: כפתור, שדה או תצוגה חיה אינה שטח מת, והיא לא נכנסת. ``inside`` — שני פיקסלים בתוך העורך, משני צדדיו.
AROUND_THE_EDITOR_JS = """() => {
  const el = [...document.querySelectorAll('.codemirror-container, textarea[name="code"]')].find((e) => e.offsetParent);
  el.scrollIntoView({block: 'center'});
  const r = el.getBoundingClientRect(), midX = (r.left + r.right) / 2, midY = (r.top + r.bottom) / 2, all = {};
  for (const d of [2, 5, 9]) {
    all[`left ${d}`] = [r.left - d, midY];
    all[`right ${d}`] = [r.right + d, midY];
    all[`below ${d}`] = [midX, r.bottom + d];
    all[`above ${d}`] = [midX, r.top - d];
  }
  all['left, far'] = [r.left / 2, midY];
  all['right, far'] = [(r.right + innerWidth) / 2, midY];
  all['left, screen edge'] = [3, midY];
  all['right, screen edge'] = [innerWidth - 3, midY];
  const dead = Object.fromEntries(Object.entries(all).filter(([, [x, y]]) => {
    const hit = document.elementFromPoint(x, y);
    return hit && !el.contains(hit) && !hit.closest('button, a, input, select, label, .split-panel--preview');
  }));
  return {dead, inside: [[r.left + 2.5, midY], [r.right - 2.5, midY]]};
}"""

IN_THE_EDITOR_JS = """() => {
  const a = document.activeElement;
  return !!a && (a.isContentEditable || a.matches('textarea[name="code"]'));
}"""


def assert_the_dead_area_is_sealed(page, radius: float) -> None:
    """נגיעה באצבע ברוחב ``radius`` בכל נקודה מתה סביב העורך לא מכניסה את הסמן אליו (בטאבלט זה פותח מקלדת), ונגיעה 2
    פיקסלים בתוך העורך כן — אחרת הבדיקה הייתה עוברת גם על עורך שאינו מגיב."""
    cdp = page.context.new_cdp_session(page)
    points = page.evaluate(AROUND_THE_EDITOR_JS)
    assert len(points["dead"]) >= 8, f"התנאי של הבדיקה: יש שטח מת סביב העורך — {points['dead']}"

    def enters(x, y) -> bool:
        page.evaluate("() => { document.activeElement.blur(); getSelection().removeAllRanges(); }")
        finger_tap(cdp, x, y, radius)
        page.wait_for_timeout(120)
        return page.evaluate(IN_THE_EDITOR_JS)

    entered = {name: at for name, at in points["dead"].items() if enters(*at)}
    assert not entered, f"נגיעה מחוץ לעורך (אצבע {radius}) נכנסה אליו: {entered}"
    # צד אחד לפחות: בצד של מספרי השורות יש פס, ולא טקסט
    assert any([enters(*at) for at in points["inside"]]), "בקרה: נגיעה בתוך העורך נכנסת אליו"


#: איזה פתק מצויר למעלה באמצע החפיפה של שני פתקים — מה שהמשתמש רואה שם ונוגע בו.
#:
#: **לא ``z-index``:** הוא פרט מימוש, והשאלה היא מה הדפדפן מוצא בנקודה (``elementFromPoint``).
#: החלונית, הבועות והכותרת הם ילדים של הפתק, ולכן ``closest`` מחזיר את הפתק בכל אחד מהם.
#: ``ok: false`` כשהמלבנים אינם חופפים: נקודה מחוץ לחפיפה הייתה עונה בלי לבדוק את הסדר.
TOP_NOTE_IN_OVERLAP_JS = """([a, b]) => {
  const box = (id) => {
    const r = document.querySelector(`.sticky-note[data-note-id="${id}"]`).getBoundingClientRect();
    return {left: r.left, right: r.right, top: r.top, bottom: r.bottom};
  };
  const ra = box(a), rb = box(b);
  const left = Math.max(ra.left, rb.left), right = Math.min(ra.right, rb.right);
  const top = Math.max(ra.top, rb.top), bottom = Math.min(ra.bottom, rb.bottom);
  if (left >= right || top >= bottom) return {ok: false, why: 'הפתקים אינם חופפים', a: ra, b: rb};
  const x = (left + right) / 2, y = (top + bottom) / 2;
  const hit = document.elementFromPoint(x, y);
  const note = hit && hit.closest('.sticky-note');
  return {ok: true, x, y, top: note ? note.dataset.noteId : null,
          hit: hit ? (hit.className || hit.tagName) : null};
}"""


def top_note_in_overlap(page, a: str, b: str) -> dict:
    """מה מצויר באמצע החפיפה של הפתקים ``a`` ו-``b``: ``top`` הוא מזהה הפתק שלמעלה.

    פתקים שאינם חופפים הם כישלון של הבדיקה ולא תשובה — ראו ``TOP_NOTE_IN_OVERLAP_JS``.
    """
    res = page.evaluate(TOP_NOTE_IN_OVERLAP_JS, [a, b])
    assert res["ok"], f"בקרה: {res}"
    return res


def png_bytes(width: int, height: int) -> bytes:
    """PNG אדום בגודל נתון, בלי ספרייה — לתמונה ש-``route`` מגיש מ"אתר אחר": חתימה, ‏IHDR, ‏IDAT ו-IEND."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    rows = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def open_admin_page(browser, server, path: str, *, viewport: dict, local_storage: dict | None = None):
    """עמוד אמיתי של אדמין במגע של טאבלט, בדפדפן ש**כבר** הורם. מחזיר ``(page, Touch)``.

    ``server`` הוא ``admin_live_server``, וה-session שלו נכנס כעוגייה. ``local_storage``
    נזרע לפני הטעינה, ולכן העמוד עולה כמו אצל משתמש שבחר בהגדרות האלה בעבר. בקשות
    לכל מארח אחר נקטעות, כך שגופנים וסקריפטים מ-CDN אינם נטענים — מי שנשען עליהם
    צריך לדעת את זה.
    """
    context = browser.new_context(
        viewport=viewport, device_scale_factor=2, is_mobile=True, has_touch=True, locale="he-IL",
    )
    context.add_cookies([{
        "name": "session", "value": server.session_cookie,
        "domain": "127.0.0.1", "path": "/",
    }])
    page = context.new_page()
    if local_storage:
        page.add_init_script(
            "try{"
            + "".join(f"localStorage.setItem({json.dumps(k)},{json.dumps(v)});" for k, v in local_storage.items())
            + "}catch(e){}"
        )
    page.route("**/*", lambda route: route.abort()
               if urlsplit(route.request.url).hostname != "127.0.0.1" else route.continue_())
    page.goto(f"{server.base_url}{path}", wait_until="load")
    return page, Touch(context.new_cdp_session(page))


def open_visitor_page(browser, url: str, *, width: int, height: int = 800, reduced: bool = True, broken: str | None = None, init: str = ""):
    """עמוד ציבורי כמו אצל מבקר בלי סשן, בדפדפן ש**כבר** הורם. סוגרים את ``page.context`` בסוף.

    בקשות לכל מארח אחר נקטעות (אחרי שה-CSP כבר בדק אותן) ונאספות ב-``page.external``, ולכן גופנים מ-Google Fonts אינם נטענים. ``page.paths`` הוא הנתיבים שהתבקשו מהשרת, ``page.errors`` שגיאות ה-JS, ו-``window.__csp`` ההפרות של ה-CSP. ``broken`` — סיומת של נתיב שהבקשה אליו נכשלת. ``init`` — סקריפט שרץ לפני העמוד.
    """
    context = browser.new_context(viewport={"width": width, "height": height}, locale="he-IL",
                                  reduced_motion="reduce" if reduced else "no-preference")
    page = context.new_page()
    page.external, page.errors, page.paths = [], [], []

    def route(r):
        if urlsplit(r.request.url).hostname == "127.0.0.1":
            path = urlsplit(r.request.url).path
            page.paths.append(path)
            return r.abort() if broken and path.endswith(broken) else r.continue_()
        page.external.append(urlsplit(r.request.url).hostname)
        return r.abort()

    page.route("**/*", route)
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.add_init_script(RECORD_CSP_VIOLATIONS_JS + init)
    page.goto(url, wait_until="load")
    return page
