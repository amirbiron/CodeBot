"""החותמת "הוחלט בלעדיך" בכרומיום אמיתי — המקום, התנועה, הניגודיות והערכות.

**למה דפדפן.** ההיגיון — איזה מקום, מתי נשלח "נראתה" ומה הכיבוי עושה עם התשובה — נבדק ב-node
(``tests/sticky-notes-target.test.js``, הבלוק "חותמת"). כאן מה שרק דפדפן עונה עליו: איפה החותמת יושבת בפתק RTL, האם יש
לה מקום בשורת השם (``_stampTitleRoom`` מודד ``scrollWidth`` וגובה כותרת), שהריחוף והקשת לא יוצאים מגבולות הפתק, שהתנועה
לא משאירה אחריה כלום, ניגודיות הדיו על כל נייר, ערכת הניגודיות הגבוהה, והפחתת תנועה.

**העמוד.** העמוד הסינתטי של ``tests/test_sticky_note_search_browser.py`` — ה-CSS וה-JS מהדיסק, ``fetch`` מדומה — עם
``utils/animations.js`` (``with_animations``), כי התנועה עוברת ב-``AnimUtils``. "נראתה" והכיבוי נענים כאן כמו שהראוטים
עונים (``STAMP_ANSWER_JS``); הראוטים עצמם נבדקים ב-``tests/test_decision_stamp_api.py``.

**מה לא נבדק כאן:** מכשיר אמיתי (טאבלט או טלפון), פיירפוקס וספארי, והדגימה של עדכון בזמן אמת (העמוד הסינתטי אינו טוען
``utils/visible-poll.js``; ההחלה של החותמת מהדגימה — ב-node).

מדולג כשאין Chromium.
"""

from __future__ import annotations

import pytest

from sticky_notes_target import NOTE_COLOR_ORDER

pytest.importorskip("playwright", reason="playwright אינו מותקן")

# העזרים והפיקסצ'רים של העמוד הסינתטי, ולא עותק שלהם — כמו ב-``tests/test_sticky_note_copy_id_browser.py``.
from test_sticky_note_search_browser import NotePage, browser, note, playwright_instance  # noqa: E402,F401

NID = "6ad28b63a89ec90949f8f0aa"
LIT = "2026-12-15T08:30:12.345+00:00"
#: האסימונים של ההדלקה ושל הדלקה חוזרת — בצורה של ``new_decision_stamp_id``.
TOKEN = "0123456789abcdef0123456789abcdef"
RETOKEN = "fedcba9876543210fedcba9876543210"
TEXT = "## תוכנית מימוש\nשורה ראשונה של תוכנית עם טקסט עברי\nשורה שנייה של טקסט בעברית\n- פריט"
LONG_NAME = "שם ארוך מאוד מאוד של תוכנית מימוש לחותמת הזו"

#: ``fetch`` שעונה על "נראתה" ועל כיבוי כמו הראוטים: המצב אחרי הכתיבה. ``window.__stampAnswer`` — עקיפה לבדיקה אחת, ו-
#: ``window.__stampStatus`` — סטטוס אחר מ-200 (בקשה שנכשלה).
STAMP_ANSWER_JS = """() => {
  const inner = window.fetch;
  window.fetch = async (url, opts) => {
    const m = /\\/decision-stamp\\/(seen|clear)$/.exec(String(url));
    if (m) {
      const body = JSON.parse(String(opts.body));
      window.__requests.push({ url: String(url), method: opts.method, body });
      const answer = window.__stampAnswer || (m[1] === 'seen'
        ? { ok: true, outcome: 'seen', decided_without_you_id: body.stamp_id, decided_without_you_seen: true }
        : { ok: true, outcome: 'cleared', decided_without_you_at: null, decided_without_you_id: null,
            decided_without_you_seen: false });
      const status = window.__stampStatus || 200;
      return { ok: status >= 200 && status < 300, status, json: async () => answer };
    }
    return inner(url, opts);
  };
}"""

#: מצב החותמת בפתק — המלבנים (פתק, כותרת, גוף, שלושת המקומות) ומה שעף.
STATE_JS = """(nid) => {
  const el = document.querySelector(`.sticky-note[data-note-id="${nid}"]`);
  const rect = (node) => { if (!node || getComputedStyle(node).display === 'none') return null;
    const b = node.getBoundingClientRect(); return { left: b.left, top: b.top, right: b.right, bottom: b.bottom,
    width: b.width, height: b.height }; };
  const shown = (s) => [...el.querySelectorAll(s)].find(n => n.getClientRects().length) || null;
  return {
    note: rect(el), header: rect(el.querySelector('.sticky-note-header')),
    body: rect(shown('.sticky-note-tasks') || shown('.sticky-note-content')),
    over: rect(el.querySelector('.sticky-stamp-over')), ring: rect(el.querySelector('.sticky-stamp-ring')),
    title: rect(el.querySelector('.sticky-stamp-title')),
    faces: [...el.querySelectorAll('.sticky-stamp-face')].filter(f => f.getClientRects().length).map(rect),
    flying: el.querySelectorAll('.sticky-stamp-ghost, .sticky-stamp-spark').length,
  };
}"""


def stamped(nid=NID, *, seen=False, lit=LIT, **kw):
    return note(nid, TEXT, decided_without_you_at=lit, decided_without_you_id=TOKEN if lit else None,
                decided_without_you_seen=seen, **kw)


def open_page(browser, notes, **opts) -> NotePage:  # noqa: F811
    np = NotePage(browser, notes, with_animations=True, **opts)
    np.page.evaluate(STAMP_ANSWER_JS)
    assert np.errors == [], np.errors
    return np


def state(np, nid=NID) -> dict:
    return np.page.evaluate(STATE_JS, nid)


def stamp_posts(np) -> list:
    return np.page.evaluate("() => window.__requests.filter(r => /decision-stamp/.test(r.url))")


def inside(inner, outer, slack=0.5) -> bool:
    return (inner["left"] >= outer["left"] - slack and inner["right"] <= outer["right"] + slack
            and inner["top"] >= outer["top"] - slack and inner["bottom"] <= outer["bottom"] + slack)


def touch_body(np, nid=NID):
    """נגיעה בגוף הפתק — בפינה הימנית התחתונה, הרחק מהחותמת."""
    body = state(np, nid)["body"]
    np.page.mouse.click(body["right"] - 20, body["bottom"] - 20)


def settle(np, nid=NID):
    """מחכה שהתנועה תיגמר — ואז אין במסך שום רוח ושום ניצוץ."""
    np.page.wait_for_function(
        """(nid) => !document.querySelector(`.sticky-note[data-note-id="${nid}"]`)
              .querySelector('.sticky-stamp-ghost, .sticky-stamp-spark')""", arg=nid, timeout=5000)


# ---------------------------------------------------------------------------
# המקום
# ---------------------------------------------------------------------------


def test_unseen_it_sits_over_the_text_in_the_corner_where_hebrew_lines_end(browser):  # noqa: F811
    """מעל הטקסט, בפינה העליונה של הגוף — בעמוד RTL השמאלית, שבה השורות נגמרות בקצה לא אחיד — ומתחת לכותרת."""
    np = open_page(browser, [stamped(w=300, h=240)])
    try:
        s = state(np)
        assert s["over"] and not s["ring"], s
        assert s["over"]["left"] - s["body"]["left"] < 16, ("בקצה השמאלי", s)
        assert s["over"]["top"] >= s["header"]["bottom"], ("מתחת לכותרת", s)
        assert abs(s["over"]["width"] - 44) < 0.5, s
    finally:
        np.ctx.close()


@pytest.mark.parametrize("width", [260, 420])
@pytest.mark.parametrize("title", ["", "שם קצר"])
def test_seen_it_goes_to_the_name_row_when_there_is_room_and_does_not_push_the_header(browser, width, title):  # noqa: F811
    """פתק ברוחב 260 (ברירת המחדל הישנה) וברוחב רגיל, בלי שם ועם שם קצר: שורת השם, והכותרת לא זזה."""
    np = open_page(browser, [stamped(w=width, title=title)])
    try:
        before = state(np)["header"]["height"]
        touch_body(np)
        settle(np)
        s = state(np)
        assert s["title"] and not s["over"] and not s["ring"], s
        assert s["header"]["height"] == before, ("הכותרת לא גבהה", before, s)
        assert inside(s["title"], s["header"]), s
    finally:
        np.ctx.close()


def test_in_the_name_row_it_is_exactly_as_tall_as_the_edit_button(browser):  # noqa: F811
    """**בגובה של ✎ ושל #, ולא בגובה הגופן.** ``.sticky-stamp`` מציב ``line-height: 1``, ובלי ``line-height: normal`` על
    החותמת בשורת השם ``1lh`` שלה היה 13 פיקסלים מול 15 של ✎ (נמדד בכרומיום). ההשוואה לכפתורים עצמם, ולא למספר."""
    np = open_page(browser, [stamped(w=300, seen=True)])
    try:
        sizes = np.page.evaluate("""(nid) => {
          const el = document.querySelector(`.sticky-note[data-note-id="${nid}"]`);
          const h = (s) => el.querySelector(s).getBoundingClientRect().height;
          // הפנים מסובבות (ריחוף), ולכן המלבן שלהן גדול מהעיגול — ``offsetHeight`` הוא גודל הפריסה, בלי ``transform``.
          return { stamp: h('.sticky-stamp-title'), edit: h('.sticky-note-edit-title'), copy: h('.sticky-note-copy-id'),
                   face: el.querySelector('.sticky-stamp-title .sticky-stamp-face').offsetHeight };
        }""", NID)
        assert abs(sizes["stamp"] - sizes["edit"]) < 0.5 and abs(sizes["stamp"] - sizes["copy"]) < 0.5, sizes
        assert abs(sizes["face"] - sizes["edit"]) < 0.5, ("העיגול עצמו בגובה השורה", sizes)
    finally:
        np.ctx.close()


@pytest.mark.parametrize("seen_answer", [200, 500])
def test_a_long_name_leaves_no_room_so_it_becomes_the_small_ring(browser, seen_answer):  # noqa: F811
    """**וגם כש"נראתה" נכשל בשרת** (500): אז אין תשובה שמציבה את החותמת שוב, והמקום שנקבע בנגיעה הוא מה שנשאר. עד
    שזה נבדק, המדידה של שורת השם השאירה שם חותמת גלויה לצד הטבעת, ותשובת השרת הסתירה את זה (נמדד בכרומיום)."""
    np = open_page(browser, [stamped(w=260, title=LONG_NAME)])
    np.page.evaluate("(status) => { window.__stampStatus = status; }", seen_answer)
    try:
        cut = np.page.evaluate("() => { const i = document.querySelector('.sticky-note-title'); "
                               "return i.scrollWidth - i.clientWidth; }")
        touch_body(np)
        settle(np)
        s = state(np)
        after = np.page.evaluate("() => { const i = document.querySelector('.sticky-note-title'); "
                                 "return i.scrollWidth - i.clientWidth; }")
        assert s["ring"] and not s["title"], s
        assert after == cut, ("השם לא קוצר עוד", cut, after)
        assert abs(s["ring"]["width"] - 18) < 0.5, s
        assert s["ring"]["top"] >= s["header"]["bottom"] and s["ring"]["left"] - s["body"]["left"] < 16, s
    finally:
        np.ctx.close()


@pytest.mark.parametrize("title, where", [("ממוזער", "title"), (LONG_NAME, None)])
def test_a_minimized_note_shows_it_in_the_name_row_or_not_at_all(browser, title, where):  # noqa: F811
    np = open_page(browser, [stamped(w=260, title=title, minimized=True)])
    try:
        s = state(np)
        assert not s["over"] and not s["ring"], s
        assert bool(s["title"]) is (where == "title"), s
    finally:
        np.ctx.close()


@pytest.mark.parametrize("how", ["click", "keyboard"])
def test_a_click_on_the_stamp_of_a_minimized_note_clears_it_in_one_request(browser, how):  # noqa: F811
    """פתק ממוזער שהחותמת שלו עוד לא נראתה: היא כבר בשורת השם, ככפתור. **הלחיצה עליה מכבה — בבקשה אחת**, בלי "נראתה"
    לפניה: בדפדפן ה-``pointerdown`` מגיע ללכידה של הפתק קודם, והיעד שלו הוא הפנים שבתוך הכפתור (``closest``). עד שזה
    תוקן הנגיעה שלחה "נראתה", והכיבוי של אותה לחיצה נבלע."""
    np = open_page(browser, [stamped(w=300, minimized=True)])
    try:
        assert state(np)["title"], "בקרה: החותמת בשורת השם"
        if how == "click":
            np.page.click(np.sel(NID, ".sticky-stamp-title"))
        else:
            np.page.focus(np.sel(NID, ".sticky-stamp-title"))
            np.page.keyboard.press("Enter")
        np.page.wait_for_function(
            "() => window.__requests.some(r => /decision-stamp\\/clear$/.test(r.url))", timeout=5000)
        np.page.wait_for_timeout(200)
        assert [p["url"].rsplit("/", 1)[-1] for p in stamp_posts(np)] == ["clear"], stamp_posts(np)
        assert not state(np)["title"]
    finally:
        np.ctx.close()


# ---------------------------------------------------------------------------
# התנועה
# ---------------------------------------------------------------------------


HOVER_LIFT_JS = """(sel) => {
  // **ההרמה בתחילת מחזור הריחוף** (``stamp-hover`` ב-0%): ``translateY`` מתוך המטריצה, אחרי שהאנימציה הוצבה על 0.
  const face = document.querySelector(sel + ' .sticky-stamp-face');
  const anim = face.getAnimations().find((a) => a.animationName === 'stamp-hover');
  anim.pause(); anim.currentTime = 0;
  const m = new DOMMatrixReadOnly(getComputedStyle(face).transform);
  return { lift: m.m42, size: parseFloat(getComputedStyle(face).getPropertyValue('--stamp-size')) };
}"""


@pytest.mark.parametrize("seen, sel, size", [(False, ".sticky-stamp-over", 44), (True, ".sticky-stamp-title", 15)])
def test_the_hover_is_derived_from_the_size(browser, seen, sel, size):  # noqa: F811
    """**לגודל מקור אחד** (``--stamp-size``), והריחוף נגזר ממנו: 12 פיקסלים בחותמת של 44 שמעל הטקסט, ובאותו יחס בקטנות.
    ביטוי ``calc`` שגוי ב-keyframes אינו שגיאה — הריחוף פשוט נעצר — ולכן ההרמה נמדדת, ולא רק שהחותמת בתוך הפתק."""
    np = open_page(browser, [stamped(w=300, seen=seen)])
    try:
        got = np.page.evaluate(HOVER_LIFT_JS, np.sel(NID, sel))
        assert abs(got["size"] - size) < 0.5, got
        assert abs(got["lift"] - (-12 * got["size"] / 44)) < 0.05, got
    finally:
        np.ctx.close()


def _hover_stays_inside(np, nid=NID):
    """שבע דגימות לאורך מחזור ריחוף אחד (2.6 שניות): כל פנים של חותמת בתוך הפתק."""
    for _ in range(7):
        s = state(np, nid)
        for face in s["faces"]:
            assert inside(face, s["note"]), ("יצאה מהפתק", face, s["note"])
        np.page.wait_for_timeout(380)


@pytest.mark.parametrize("unclipped", [False, True])
def test_the_hover_and_the_flight_never_leave_the_note(browser, unclipped):  # noqa: F811
    """מעל הטקסט, בקשת ובשורת השם — וגם בפתק שאינו חותך (``.is-unclipped``, חיפוש פתוח), שבו כל ילד נחתך לעצמו."""
    np = open_page(browser, [stamped(w=260, h=200)])
    try:
        if unclipped:
            np.page.evaluate("(nid) => window.__mgr._openNoteSearch(document.querySelector("
                             "`.sticky-note[data-note-id=\"${nid}\"]`))", NID)
            assert np.page.evaluate("() => document.querySelector('.sticky-note').classList.contains('is-unclipped')")
            clip = np.page.evaluate("() => getComputedStyle(document.querySelector('.sticky-stamp-layer')).clipPath")
            assert clip == "inset(0px)", clip
        _hover_stays_inside(np)
        touch_body(np)
        for _ in range(6):
            s = state(np)
            ghosts = np.page.evaluate("() => [...document.querySelectorAll('.sticky-stamp-ghost')].map(g => { "
                                      "const b = g.getBoundingClientRect(); return {left: b.left, top: b.top, "
                                      "right: b.right, bottom: b.bottom}; })")
            for g in ghosts:
                assert inside(g, s["note"], slack=1), ("הרוח יצאה מהפתק", g, s["note"])
            np.page.wait_for_timeout(80)
        settle(np)
        _hover_stays_inside(np)
    finally:
        np.ctx.close()


def test_the_first_touch_flies_it_with_sparks_and_leaves_nothing_behind(browser):  # noqa: F811
    np = open_page(browser, [stamped(w=300)])
    try:
        touch_body(np)
        assert state(np)["flying"] > 0, "בקרה: הקשת והניצוצות רצים"
        posts = stamp_posts(np)
        assert [p["url"].rsplit("/", 1)[-1] for p in posts] == ["seen"] and posts[0]["body"] == {"stamp_id": TOKEN}
        settle(np)
        s = state(np)
        assert s["flying"] == 0 and s["title"], s
        layer = np.page.evaluate("() => document.querySelector('.sticky-stamp-layer').children.length")
        assert layer == 0, "בשכבה לא נשאר דבר"
    finally:
        np.ctx.close()


def test_clearing_presses_it_away_and_relit_brings_it_back_over_the_text(browser):  # noqa: F811
    np = open_page(browser, [stamped(w=300, seen=True)])
    try:
        np.page.click(np.sel(NID, ".sticky-stamp-title"))
        s = state(np)
        assert not s["title"] and s["flying"] == 1, ("ירדה מיד, ורק הרוח של הנעיצה נשארה", s)
        settle(np)
        assert [p["url"].rsplit("/", 1)[-1] for p in stamp_posts(np)] == ["clear"]
        assert state(np)["flying"] == 0
    finally:
        np.ctx.close()
    np = open_page(browser, [stamped(w=300, seen=True)])
    try:
        np.page.evaluate("(token) => { window.__stampAnswer = { ok: true, outcome: 'relit', "
                         "decided_without_you_id: token, decided_without_you_seen: false }; }", RETOKEN)
        np.page.click(np.sel(NID, ".sticky-stamp-title"))
        np.page.wait_for_function("() => !!document.querySelector('.sticky-stamp-over')")
        assert state(np)["over"]
    finally:
        np.ctx.close()


def test_reduced_motion_no_hover_no_flight_and_it_still_moves(browser):  # noqa: F811
    np = open_page(browser, [stamped(w=300)], context_opts={"reduced_motion": "reduce"})
    try:
        running = np.page.evaluate("() => document.querySelector('.sticky-stamp-face').getAnimations().length")
        assert running == 0, running
        touch_body(np)
        s = state(np)
        assert s["flying"] == 0 and s["title"] and not s["over"], s
    finally:
        np.ctx.close()


# ---------------------------------------------------------------------------
# הדיו והערכות
# ---------------------------------------------------------------------------


def _luminance(rgb):
    def chan(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * chan(r) + 0.7152 * chan(g) + 0.0722 * chan(b)


def _contrast(a, b):
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _rgb(css):
    nums = css[css.index("(") + 1:css.index(")")].replace("/", " ").replace(",", " ").split()
    return tuple(int(float(n)) for n in nums[:3])


@pytest.mark.parametrize("theme", [None, "dark"])
def test_the_ink_reads_on_every_paper(browser, theme):  # noqa: F811
    """הדיו מול כל נייר ב-``NOTE_COLOR_ORDER`` — מעל 4.5:1, וגם בערכה כהה, שבה הנייר נשאר בהיר. המספרים של
    ``pink_light`` ו-``yellow`` (6.5 ו-8) הם של האפיון, ונבדקים כאן בטווח."""
    notes = [stamped(f"{i:024x}", color=c, x=10 + (i % 4) * 230, y=10 + (i // 4) * 250, w=220)
             for i, c in enumerate(NOTE_COLOR_ORDER)]
    np = open_page(browser, notes, viewport=(960, 540), theme=theme)
    try:
        found = np.page.evaluate("() => [...document.querySelectorAll('.sticky-note')].map(n => [n.dataset.noteId, "
                                 "getComputedStyle(n).backgroundColor, "
                                 "getComputedStyle(n.querySelector('.sticky-stamp-face')).color])")
        ratios = {}
        for (nid, paper, ink), color in zip(found, NOTE_COLOR_ORDER):
            ratios[color] = round(_contrast(_rgb(paper), _rgb(ink)), 2)
        assert all(r >= 4.5 for r in ratios.values()), ratios
        assert 6.3 <= ratios["pink_light"] <= 6.7 and 7.8 <= ratios["yellow"] <= 8.3, ratios
    finally:
        np.ctx.close()


def test_high_contrast_the_buttons_join_the_theme_and_over_the_text_it_stays_ink(browser):  # noqa: F811
    """הכרעת המשתמש — המימוש הפשוט: בשורת השם ובטבעת החותמת היא כפתור, והערכה צובעת אותה כמו את השכנים (רקע שחור,
    דיו לבנה). מעל הטקסט היא אינה כפתור, ולכן נשארת חלולה, בדיו הסגולה, ואינה מסתירה את הטקסט."""
    notes = [stamped("a" * 24, w=300, x=10), stamped("b" * 24, w=300, x=330, seen=True, title="שם")]
    np = open_page(browser, notes, theme="high-contrast", viewport=(700, 500))
    try:
        over = np.page.evaluate("() => { const o = document.querySelector('.sticky-stamp-over'); "
                                "return [getComputedStyle(o).backgroundColor, "
                                "getComputedStyle(o.querySelector('.sticky-stamp-face')).color]; }")
        title = np.page.evaluate("() => { const t = document.querySelector('.sticky-stamp-title'); "
                                 "const n = document.querySelector('.sticky-note-copy-id'); "
                                 "return [getComputedStyle(t).backgroundColor, getComputedStyle(t).color, "
                                 "getComputedStyle(n).backgroundColor]; }")
        assert over[0] in ("rgba(0, 0, 0, 0)", "transparent"), over
        assert _rgb(over[1]) == (0x5B, 0x2F, 0xB8), over
        assert title[0] == title[2] == "rgb(0, 0, 0)" and title[1] == "rgb(255, 255, 255)", title
    finally:
        np.ctx.close()


# ---------------------------------------------------------------------------
# הכרטיס הסגור בעמוד הקבצים
# ---------------------------------------------------------------------------

#: כרטיס נעוץ כמו שעמוד הקבצים בונה אותו (``buildItem`` ב-``files-page-notes.js``), בשורה עם המידות שהעמוד מציב
#: עליה. ``note-cards.js`` ו-``note-cards.css`` נטענים לעמוד הסינתטי, שכבר טען את ``sticky-notes.js`` — ממנו הכרטיס קורא
#: את החותמת (``window.StickyNotesStamp``).
CARD_JS = """async (lit) => {
  await new Promise((resolve) => {
    const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/css/note-cards.css';
    css.onload = resolve; document.head.appendChild(css);
  });
  await new Promise((resolve) => {
    const s = document.createElement('script'); s.src = '/js/note-cards.js'; s.onload = resolve; document.head.appendChild(s);
  });
  const row = document.createElement('div');
  row.className = 'files-page-cards note-cards';
  row.style.cssText = 'display:flex;gap:12px;padding:20px;';
  row.style.setProperty('--files-page-card-w', '168px');
  row.style.setProperty('--files-page-card-h', '96px');
  document.body.appendChild(row);
  const card = window.NoteCards.buildCard({ id: 'c1', title: 'תוכנית מימוש לחותמת', color: '#ffdbdf',
    decided_without_you_id: lit }, { variant: 'files-page-card', decisionStamp: true });
  row.appendChild(card);
}"""

CARD_STATE_JS = """() => {
  const card = document.querySelector('.files-page-card');
  const r = (n) => { const b = n.getBoundingClientRect(); return { left: b.left, top: b.top, right: b.right, bottom: b.bottom }; };
  return { card: r(card), band: r(card.querySelector('.archive-card-band')),
           face: r(card.querySelector('.files-page-card-stamp .sticky-stamp-face')),
           ring: r(card.querySelector('.files-page-card-stamp')),
           label: card.getAttribute('aria-label') };
}"""


def test_a_pinned_card_carries_a_small_ring_on_the_left_of_its_band_that_stays_inside(browser):  # noqa: F811
    np = open_page(browser, [stamped(w=260)])
    try:
        np.page.evaluate(CARD_JS, TOKEN)
        for _ in range(7):
            s = np.page.evaluate(CARD_STATE_JS)
            assert inside(s["face"], s["card"]), ("הטבעת יצאה מהכרטיס", s)
            np.page.wait_for_timeout(380)
        s = np.page.evaluate(CARD_STATE_JS)
        assert s["face"]["left"] - s["card"]["left"] < 16, ("בצד השמאלי", s)
        # הטבעת עצמה, ולא הפנים: הפנים מסובבות בריחוף, והמלבן שלהן גדול מהעיגול.
        assert abs((s["ring"]["right"] - s["ring"]["left"]) - 18) < 0.5, s
        assert s["label"] == "תוכנית מימוש לחותמת — יש בפתק החלטות שהתקבלו בלעדיך", s
    finally:
        np.ctx.close()


# ---------------------------------------------------------------------------
# מקצה לקצה: הדפדפן מול הראוטים האמיתיים
# ---------------------------------------------------------------------------
#
# העמוד של ``tests/test_sticky_notes_live_sync_browser.py`` (``LivePage``): ``sticky-notes.js`` ו-``visible-poll.js`` מהדיסק,
# וכל בקשה ל-``/api/sticky-notes/...`` עוברת ל-blueprint האמיתי מול הדמה של המסד. כאן "נראתה" והכיבוי כותבים באמת,
# הדגימה (``?versions=1``) היא של השרת, והמחרוזת של ההדלקה עושה את כל הדרך — מהמסד, דרך הדף, ובחזרה לראוט. "סוכן
# מדליק" הוא כתיבה ישירה למסמך בדמה, מהפונקציה של השכבה הטהורה, כמו ש-``ProductionBackend.update_note`` כותב.

flask = pytest.importorskip("flask")

import datetime as dt  # noqa: E402

import sticky_notes_target as snt  # noqa: E402
from _notes_mongo_fake import USER, make_client  # noqa: E402
from test_sticky_notes_live_sync_browser import BOARD, BOARD_MANAGER, LivePage, _doc  # noqa: E402

LIVE = "4" * 24
VISIBLE_STAMP_JS = """(nid) => { const el = document.querySelector(`.sticky-note[data-note-id="${nid}"]`);
  const on = (s) => { const n = el.querySelector(s); return !!n && getComputedStyle(n).display !== 'none'; };
  return on('.sticky-stamp-over') ? 'over' : on('.sticky-stamp-title') ? 'title' : on('.sticky-stamp-ring') ? 'ring' : 'none'; }"""


@pytest.fixture
def live_client(monkeypatch):
    """אותו ``client`` של ``tests/test_sticky_notes_live_sync_browser.py`` — מוגדר כאן ולא מיובא (fixture אינו מיובא)."""
    c = make_client(monkeypatch, flask)
    c.db.note_boards.docs.append({"_id": BOARD, "user_id": USER, "name": "לוח"})
    c.pages = []
    yield c
    for lp in c.pages:
        lp.close()


def _agent_lights(lp, nid, at=None):
    """סוכן מדליק — הכתיבה של השכבה הטהורה (``decision_stamp_lit``), כמו ש-``ProductionBackend.update_note`` כותב."""
    lp.doc(nid).update(snt.decision_stamp_lit(at or dt.datetime.now(dt.timezone.utc)).as_update()["$set"])
    lp.doc(nid).pop(snt.DECISION_STAMP_SEEN_FIELD, None)


def _wait_where(lp, nid, where, timeout=8000):
    lp.page.wait_for_function(f"(nid) => ({VISIBLE_STAMP_JS})(nid) === {where!r}", arg=nid, timeout=timeout)


def test_end_to_end_lit_by_an_agent_shown_by_the_poll_seen_on_touch_and_cleared_by_a_click(browser, live_client):  # noqa: F811
    live_client.db.sticky_notes.docs.append(_doc(LIVE, "תוכנית מימוש"))
    lp = LivePage(browser, live_client, BOARD_MANAGER)
    lp.wait_note(LIVE)
    assert lp.page.evaluate(VISIBLE_STAMP_JS, LIVE) == "none"
    updated_at = lp.doc(LIVE)["updated_at"]

    _agent_lights(lp, LIVE)
    lp.poll_now()
    _wait_where(lp, LIVE, "over")

    body = lp.page.eval_on_selector(lp.sel(LIVE, ".sticky-note-content"), "e => { const b = e.getBoundingClientRect(); "
                                    "return [b.right - 20, b.bottom - 20]; }")
    lp.page.mouse.click(*body)
    for _ in range(50):
        if isinstance(lp.doc(LIVE).get(snt.DECISION_STAMP_SEEN_FIELD), dt.datetime):
            break
        lp.page.wait_for_timeout(100)
    assert isinstance(lp.doc(LIVE).get(snt.DECISION_STAMP_SEEN_FIELD), dt.datetime), "\"נראתה\" נכתב במסד"
    lp.close()

    again = LivePage(browser, live_client, BOARD_MANAGER)
    again.wait_note(LIVE)
    where = again.page.evaluate(VISIBLE_STAMP_JS, LIVE)
    assert where in ("title", "ring"), ("בטעינה הבאה היא לא חוזרת מעל הטקסט", where)
    again.page.click(again.sel(LIVE, f".sticky-stamp-{where}"))
    _wait_where(again, LIVE, "none")
    for _ in range(50):
        if snt.DECISION_STAMP_FIELD not in again.doc(LIVE):
            break
        again.page.wait_for_timeout(100)
    stored = again.doc(LIVE)
    assert not set(snt.DECISION_STAMP_FIELDS) & set(stored), stored
    assert stored["updated_at"] == updated_at, "שום שלב לא הזיז את updated_at"
    again.poll_now()
    assert again.page.evaluate(VISIBLE_STAMP_JS, LIVE) == "none", "הדגימה לא מחזירה אותה"
    assert not again.errors, again.errors


@pytest.mark.parametrize("same_millisecond", [False, True])
def test_end_to_end_a_click_on_an_old_lighting_does_not_clear_a_new_one(
        browser, live_client, same_millisecond):  # noqa: F811
    """הסוכן מדליק שוב בזמן שהמסך עוד מציג את ההדלקה הקודמת — **גם באותה מילישנייה בדיוק**: הזהות היא האסימון, ולא
    הזמן, ולכן הלחיצה אינה מכבה את ההדלקה החדשה."""
    seen_at = dt.datetime(2026, 12, 15, 8, 0, tzinfo=dt.timezone.utc)
    first_at = dt.datetime(2026, 12, 15, 7, 0, 0, 123000, tzinfo=dt.timezone.utc)
    # ההדלקה הראשונה נכתבת כמו שסוכן כותב אותה (``decision_stamp_lit``), ואז נראתה
    first = snt.decision_stamp_lit(first_at).set_fields
    live_client.db.sticky_notes.docs.append(_doc(LIVE, "תוכנית", **first, **{snt.DECISION_STAMP_SEEN_FIELD: seen_at}))
    lp = LivePage(browser, live_client, BOARD_MANAGER)
    lp.wait_note(LIVE)
    where = lp.page.evaluate(VISIBLE_STAMP_JS, LIVE)
    assert where in ("title", "ring"), where
    _agent_lights(lp, LIVE, first_at if same_millisecond else None)  # בלי דגימה: המסך עוד מציג את ההדלקה הקודמת
    relit = lp.doc(LIVE)[snt.DECISION_STAMP_ID_FIELD]
    assert relit != first[snt.DECISION_STAMP_ID_FIELD]
    assert (lp.doc(LIVE)[snt.DECISION_STAMP_FIELD] == first_at) is same_millisecond
    lp.page.click(lp.sel(LIVE, f".sticky-stamp-{where}"))
    _wait_where(lp, LIVE, "over")
    assert lp.doc(LIVE)[snt.DECISION_STAMP_ID_FIELD] == relit, "ההדלקה החדשה נשארה במסד"
    assert not lp.errors, lp.errors
