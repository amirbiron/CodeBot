"""עמוד הבית בכרומיום, מול האפליקציה האמיתית ותחת ה-CSP שלה: הפתקים כמו שהגולש פוגש אותם.

מה שרק דפדפן רואה: שה-HTML שהשרת שולח הוא מה שהמנוע של הפתקים היה בונה בעמוד, גרירה באצבע, כתיבה, שם, צבע, סימון משימה, מחיקה והחזרה — ומה שנשאר אחרי רענון; ההתפוררות והמכחול על פתק מוטה; החוט; כל הערכות; הפחתת תנועה, אחסון חסום ופגום, ובלי JavaScript. מה שהשרת שולח נבדק ב-``tests/test_home_page.py``, והשמירה עצמה ב-``tests/home-notes.test.js``; שניהם רצים ב-CI.

**מי שגולל כאן הוא** ``body`` ולא החלון (``base.html``), ולכן הגלילה נמדדת ב-``document.body.scrollTop``.

מדולג כשאין Chromium (``chromium_executable`` ב-``tests/conftest.py``), ולכן אינו רץ ב-CI. הרקע: ``docs/webapp/home-page.rst``.
"""

from __future__ import annotations

import json
import re

import pytest

pytest.importorskip("playwright.sync_api")

from _browser_harness import LOW_CONTRAST_JS, Touch, open_visitor_page, poll  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
from test_sticky_note_delete_confirm_browser import BUILTIN, IMPORTED_THEMES, _imported_vars  # noqa: E402

from sticky_notes_target import NOTE_COLORS  # noqa: E402

#: המסך של אמיר: טאבלט לרוחב ולאורך. והטלפון.
WIDE, TALL, PHONE = 1376, 846, 390
KEY = "ck-home-notes"
NOTE_IDS = ("hero", "play", "end", "doc", "plan", "thread", "find", "next", "code", "md", "look", "rtl", "bot")

#: הדפדפן חוסם כל גישה לאחסון, כמו ב-Chrome כשחוסמים את כל ה-cookies.
BLOCKED_STORAGE = "Object.defineProperty(window, 'localStorage', { get() { throw new DOMException('denied', 'SecurityError'); } });"

#: המלבן של פתק, ואת מי רואים בו.
RECT_JS = """(sel) => { const r = document.querySelector(sel).getBoundingClientRect();
  return { x: r.x, y: r.y, w: r.width, h: r.height, right: r.right, bottom: r.bottom }; }"""
STORED_JS = f"() => JSON.parse(localStorage.getItem('{KEY}'))"
SETTLED_JS = "() => !document.querySelector('.sticky-note-crumble, .sticky-note-throw, .sticky-note-paint')"


def _rgb(color_id: str) -> tuple[int, int, int]:
    value = NOTE_COLORS[color_id]["hex"].lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def _stored(state) -> str:
    """סקריפט ששם ``state`` באחסון לפני שהעמוד עולה. רק בפעם הראשונה, כדי שרענון יראה את מה שהעמוד עצמו שמר."""
    return (f"try {{ if (!sessionStorage.getItem('seeded')) {{ sessionStorage.setItem('seeded', '1');"
            f" localStorage.setItem('{KEY}', {json.dumps(state if isinstance(state, str) else json.dumps(state))}); }} }} catch {{}}")


def _theme(name: str) -> str:
    return f"localStorage.setItem('user_theme', '{name}'); localStorage.setItem('dark_mode_preference', '{name}');"


@pytest.fixture(scope="module")
def browser(chromium_executable):
    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch(executable_path=chromium_executable) if chromium_executable else pw.chromium.launch()
        except Exception as exc:  # pragma: no cover - כשל חולף בהרמה, אחרי שהשער אמר שיש דפדפן
            pytest.skip(f"אין Chromium זמין: {exc}")
        try:
            yield b
        finally:
            b.close()


@pytest.fixture
def home(browser, admin_live_server):
    """פותח את עמוד הבית כמבקר בלי סשן. בסוף: בלי שגיאות JS, בלי חסימות של ה-CSP ובלי גלילה לרוחב."""
    pages = []

    def _open(width: int = WIDE, *, height: int = 920, reduced: bool = False, init: str = ""):
        page = open_visitor_page(browser, f"{admin_live_server.base_url}/", width=width, height=height, reduced=reduced, init=init)
        pages.append(page)
        page.evaluate("() => document.fonts.ready.then(() => true)")
        return page

    yield _open
    for page in pages:
        problems = (page.errors, page.evaluate("() => window.__csp"), page.evaluate(
            "() => [document.documentElement.scrollWidth, document.body.scrollWidth].filter((w) => w > innerWidth)"))
        page.context.close()
        assert problems == ([], [], []), problems


def _note(note_id: str, rest: str = "") -> str:
    return f"#home-note-{note_id} {rest}".strip()


def _act(page, note_id: str, act: str) -> None:
    page.click(_note(note_id, f'[data-act="{act}"]'))


# --- מה שהשרת שולח ---------------------------------------------------------------------------------------------------


def test_the_served_notes_are_what_the_engine_builds_in_the_browser(home):
    """ה-HTML נבנה מראש ב-node, מעל DOM מדומה (``mini-dom.mjs``). כאן כל הפתקים עולים עם טקסט אחר, ואז "להחזיר הכול למקור": המנוע האמיתי, בדפדפן אמיתי, בונה אותם מהטקסט המקורי, והעץ זהה צומת-צומת למה שהשרת שלח. ``other`` — בקרה: לפני כן באמת הוצג משהו אחר. ההבדל היחיד הוא תיבות הסימון, שהשרת שולח כבויות."""
    page = home(init=_stored({note_id: {"text": "משהו אחר"} for note_id in NOTE_IDS}))
    result = page.evaluate("""async () => {
      const served = new DOMParser().parseFromString(await (await fetch('/')).text(), 'text/html');
      served.querySelectorAll('.home-note .sticky-task-box').forEach((box) => { box.disabled = false; });
      const bodies = [...document.querySelectorAll('.home-note .sticky-note-tasks')];
      const expected = [...served.querySelectorAll('.home-note .sticky-note-tasks')];
      const other = bodies.map((b, i) => !b.isEqualNode(expected[i]));
      document.getElementById('homeRestoreAll').click();
      return bodies.map((b, i) => ({ same: b.isEqualNode(expected[i]), other: other[i], served: expected[i].innerHTML.length }));
    }""")
    assert len(result) == len(NOTE_IDS)
    assert all(r["same"] and r["other"] and r["served"] > 100 for r in result), result


def test_without_javascript_every_note_can_be_read(browser, admin_live_server):
    context = browser.new_context(viewport={"width": WIDE, "height": 920}, java_script_enabled=False)
    page = context.new_page()
    page.goto(f"{admin_live_server.base_url}/", wait_until="load")
    for note_id in NOTE_IDS:
        assert page.locator(_note(note_id, ".sticky-note-tasks")).is_visible(), note_id
    assert page.locator("h1").inner_text() == "CodeKeeper"
    controls = page.locator(".home-board :is(button, input[type=checkbox])").all()
    assert len(controls) > 60
    useless = [c.evaluate("(e) => e.outerHTML") for c in controls if c.is_visible() and c.is_enabled()]
    assert useless == [], "פקד שנראה פעיל ולא עושה כלום"
    context.close()


def test_the_handwriting_comes_from_the_site(home):
    """הגופן מהאתר, בטעינה מוקדמת, ופעם אחת: בקשה שנייה לאותו קובץ הייתה אומרת שהכתובת או ה-``crossorigin`` בטעינה המוקדמת לא תואמים לגיליון."""
    page = home()
    fonts = [path for path in page.paths if "gveret-levin" in path and path.endswith(".woff2")]
    assert len(fonts) == 2 and len(set(fonts)) == 2, fonts
    assert page.evaluate("() => document.fonts.check(\"20px 'Gveret Levin'\", 'אAz')")
    assert not [host for host in page.external if "font" in host], page.external
    # התווים של הכפתורים אינם ב-Heebo, ולכן אין סיבה להוריד את הסמלים ואת המתמטיקה שלו
    assert not [path for path in page.paths if re.search(r"heebo-(math|symbols)", path)], page.paths


# --- גרירה -----------------------------------------------------------------------------------------------------------

#: איפה החוט יוצא מפתק: החור הראשון של הקטע השני (מ"הבעיה" למסמך), בקואורדינטות החלון.
HOLE_JS = """() => { const r = document.querySelectorAll('.home-thread-hole')[2].getBoundingClientRect();
  return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; }"""


#: בלי שתי החסימות של הגלילה בגרירה: ``preventDefault`` על ``touchstart`` (``page.mjs``) ו-``touch-action`` על הידית (``sticky-notes.css``).
NOTHING_STOPS_SCROLLING_JS = """() => { const real = Event.prototype.preventDefault;
  Event.prototype.preventDefault = function () { if (this.type !== 'touchstart') real.call(this); };
  document.head.append(Object.assign(document.createElement('style'), { textContent: '.home-board * { touch-action: auto !important; }' })); }"""


@pytest.mark.parametrize("variant", ["the-code", "control-nothing-stops-scrolling"])
def test_a_finger_drags_a_note_down_and_the_thread_follows(home, variant):
    """גרירה כלפי **מטה**, שבלי חסימה הדפדפן קורא כגלילה ומבטל את המגע באמצע (ריצת הבקרה). הפתק זז בדיוק כמו האצבע, העמוד לא נגלל, והחור של החוט זז איתו. אחרי רענון הפתק איפה שהונח."""
    page = home(reduced=True)
    if variant != "the-code":
        page.evaluate(NOTHING_STOPS_SCROLLING_JS)
    page.evaluate("() => { const r = document.querySelector('#home-note-end .home-note').getBoundingClientRect(); document.body.scrollTop += r.top - 400; }")
    before, hole, scroll = page.evaluate(RECT_JS, _note("end", ".home-note")), page.evaluate(HOLE_JS), page.evaluate("() => document.body.scrollTop")
    touch = Touch(page.context.new_cdp_session(page))
    # לא בקצה השמאלי של הכותרת: אחרי הגרירה הראשונה מופיע שם "החזר מקור"
    x, y = before["x"] + 150, before["y"] + 18
    assert page.evaluate("([x, y]) => !!document.elementFromPoint(x, y).closest('#home-note-end .sticky-note-drag')", [x, y]), "בקרה: האצבע על הכותרת"
    touch.swipe(x, y, -120, -150, steps=6)
    page.wait_for_timeout(150)
    after = page.evaluate(RECT_JS, _note("end", ".home-note"))
    moved = (round(after["x"] - before["x"]), round(after["y"] - before["y"]))
    # ועכשיו למטה
    touch.swipe(x - 120, y - 150, 40, 190, steps=6)
    page.wait_for_timeout(150)
    down = page.evaluate(RECT_JS, _note("end", ".home-note"))
    moved_down = (round(down["x"] - after["x"]), round(down["y"] - after["y"]))
    scrolled = page.evaluate("() => document.body.scrollTop") - scroll
    if variant != "the-code":
        assert scrolled != 0 or moved_down != (40, 190), ("בקרה: בלי החסימה הגרירה נשברת", moved, moved_down, scrolled)
        return
    assert (moved, moved_down, scrolled) == ((-120, -150), (40, 190), 0)
    hole_after = page.evaluate(HOLE_JS)
    assert abs(hole_after["x"] - hole["x"] + 80) < 1.5 and abs(hole_after["y"] - hole["y"] - 40) < 1.5, (hole, hole_after)
    assert page.evaluate(STORED_JS) == {"end": {"x": -80, "y": 40}}

    page.reload(wait_until="load")
    offset = page.evaluate("() => getComputedStyle(document.querySelector('#home-note-end .home-note')).translate")
    assert offset == "-80px 40px"


@pytest.mark.parametrize("act", ["copy", "color", "delete", "rename", "undo"])
@pytest.mark.parametrize("width", [WIDE, TALL])
def test_a_swipe_that_starts_on_a_button_of_the_note_scrolls_the_page(home, width, act):
    """הכפתורים אינם חלק מהגרירה — גם לא ✎ ו"החזר מקור", שיושבים בתוך הידית — ולכן האצבע גוללת מהם את העמוד כמו מכל מקום אחר, והפתק לא זז, והכפתור לא נלחץ."""
    changed = {"end": {"color": "ivory"}}
    page = home(width, reduced=True, init=_stored(changed))
    page.evaluate("() => { const r = document.querySelector('#home-note-end .home-note').getBoundingClientRect(); document.body.scrollTop += r.top - 500; }")
    scroll = page.evaluate("() => document.body.scrollTop")
    button = page.evaluate(RECT_JS, _note("end", f'[data-act="{act}"]'))
    Touch(page.context.new_cdp_session(page)).swipe(button["x"] + button["w"] / 2, button["y"] + button["h"] / 2, 0, -200)
    poll(page, f"() => document.body.scrollTop > {scroll} + 100", "העמוד נגלל")
    assert page.evaluate(STORED_JS) == changed and page.locator(".sticky-color-modal").count() == 0
    assert not page.locator(_note("end", ".sticky-note-title")).is_editable()


def test_a_mouse_drags_too_and_a_phone_does_not_drag_at_all(home):
    page = home(reduced=True)
    box = page.evaluate(RECT_JS, _note("hero", ".home-note"))
    page.mouse.move(box["x"] + 40, box["y"] + 20)
    page.mouse.down()
    page.mouse.move(box["x"] + 90, box["y"] + 70, steps=4)
    assert page.evaluate("() => document.querySelector('#home-note-hero .home-note').classList.contains('is-held')")
    page.mouse.up()
    assert page.evaluate(STORED_JS) == {"hero": {"x": 50, "y": 50}}

    phone = home(PHONE, reduced=True, init=_stored({"hero": {"x": 50, "y": 50}}))
    box = phone.evaluate(RECT_JS, _note("hero", ".home-note"))
    assert box["x"] >= 0 and box["right"] <= PHONE, ("מיקום שנשמר במסך רחב לא חל בטלפון", box)
    phone.mouse.move(box["x"] + 40, box["y"] + 20)
    phone.mouse.down()
    phone.mouse.move(box["x"] + 90, box["y"] + 70, steps=4)
    phone.mouse.up()
    assert phone.evaluate(RECT_JS, _note("hero", ".home-note")) == box


@pytest.mark.parametrize("width", [WIDE, TALL])
def test_a_note_that_was_left_far_away_can_still_be_grabbed(home, width):
    """מיקום שנשמר במסך רחב יותר, או נערך ביד, לא מוציא את הפתק מהמסך: הכותרת היא הדרך היחידה להחזיר אותו (H7)."""
    page = home(width, reduced=True, init=_stored({"end": {"x": -5000, "y": -9000}, "plan": {"x": 5000, "y": 90000}}))
    board = page.evaluate(RECT_JS, "#homeBoard")
    for note_id in ("end", "plan"):
        header = page.evaluate(RECT_JS, _note(note_id, ".sticky-note-header"))
        inside = min(header["right"], width) - max(header["x"], 0)
        assert inside >= 60, (note_id, header)
        assert board["y"] - 5 <= header["y"] <= board["bottom"] - 60, (note_id, header, board)


def test_when_the_board_gets_shorter_a_note_at_its_bottom_moves_up_with_it(home):
    """פתק שנגרר עד תחתית הלוח נשאר בתוכו גם כשפתק **אחר** מתקצר: כאן בלוק מתקפל שנפתח ונסגר ב"עברית"."""
    page = home(reduced=True, init=_stored({"end": {"y": 90000}}))
    inside = """() => { const top = document.querySelector('#home-note-end .home-note').getBoundingClientRect().top;
      return Math.round(document.getElementById('homeBoard').getBoundingClientRect().bottom - top); }"""
    height = "() => Math.round(document.getElementById('homeBoard').offsetHeight)"
    closed, at_first = page.evaluate(height), page.evaluate(inside)
    page.evaluate("() => document.querySelectorAll('#home-note-rtl details').forEach((d) => { d.open = true; })")
    page.wait_for_timeout(200)
    assert page.evaluate(height) > closed + 60, "בקרה: הפתיחה מאריכה את הלוח"
    assert abs(page.evaluate(inside) - at_first) <= 2, "והפתק יורד עם התחתית"
    page.evaluate("() => document.querySelectorAll('#home-note-rtl details').forEach((d) => { d.open = false; })")
    page.wait_for_timeout(200)
    assert page.evaluate(height) == closed
    assert abs(page.evaluate(inside) - at_first) <= 2 and at_first >= 60


# --- כתיבה, שם, משימה, והחזרה למקור ------------------------------------------------------------------------------------


def test_writing_renaming_and_ticking_are_kept_and_can_be_undone(home):
    """כל שינוי נשמר בדפדפן — רק מה שהשתנה — וחוזר אחרי רענון. "החזר מקור" מופיע רק בפתק שהשתנה, ו"להחזיר הכול למקור" רק כשיש שינוי."""
    page = home(reduced=True)
    assert page.evaluate("() => [...document.querySelectorAll('.home-undo, #homeRestoreAll')].every((b) => b.hidden)")

    # לחיצה על שורה פותחת את הכתיבה, עם הסמן בשורה שנלחצה
    page.click(_note("end", ".sticky-task-line.is-text >> nth=1"))
    field = page.locator(_note("end", "textarea"))
    assert field.evaluate("(t) => t.value.slice(t.selectionStart).startsWith('סוכן AI לומד')")
    field.fill("# שלי\n\n**מודגש** ו-<img src=x onerror=alert(1)>")
    field.press("Escape")
    body = page.locator(_note("end", ".sticky-note-tasks"))
    assert body.locator("h3").inner_text() == "שלי" and body.locator("strong").inner_text() == "מודגש"
    assert body.locator("img").count() == 0 and "<img src=x" in body.inner_text(), "הטקסט של הגולש עובר רק במנוע"
    assert page.evaluate("() => document.activeElement === document.querySelector('#home-note-end .sticky-note-tasks')")

    _act(page, "doc", "rename")
    page.keyboard.type("השם שלי")
    _act(page, "doc", "rename")
    title = page.locator(_note("doc", ".sticky-note-title"))
    assert title.input_value() == "השם שלי" and not title.is_editable(), "✔ סוגר את העריכה, ולא פותח אותה שוב"

    page.locator(_note("plan", ".sticky-task-box")).nth(2).check()
    stored = page.evaluate(STORED_JS)
    assert set(stored) == {"end", "doc", "plan"} and stored["doc"] == {"title": "השם שלי"}
    assert "- [x] סוכן הקוד מממש" in stored["plan"]["text"] and set(stored["plan"]) == {"text"}

    page.reload(wait_until="load")
    assert body.locator("h3").inner_text() == "שלי"
    assert title.input_value() == "השם שלי"
    assert page.locator(_note("plan", ".sticky-task-box")).nth(2).is_checked()
    shown = page.evaluate("() => [...document.querySelectorAll('.home-slot')].filter((s) => !s.querySelector('.home-undo').hidden).map((s) => s.dataset.note)")
    assert shown == ["end", "doc", "plan"]

    _act(page, "end", "undo")
    assert body.locator("h3").inner_text() == "הסשן נגמר"
    assert set(page.evaluate(STORED_JS)) == {"doc", "plan"}
    page.click("#homeRestoreAll")
    assert page.evaluate(STORED_JS) is None
    assert title.input_value() == "שיטת התיעוד"
    assert page.locator("#homeRestoreAll").is_hidden()


def test_two_tabs_keep_each_other_s_changes_and_show_them(home):
    """שתי לשוניות פתוחות: שינוי באחת מופיע מיד בשנייה, ושינוי בשנייה לא מוחק אותו."""
    first = home(reduced=True)
    second = first.context.new_page()
    second.goto(first.url, wait_until="load")
    first.locator(_note("plan", ".sticky-task-box")).nth(2).check()
    first.evaluate("() => document.querySelector('#home-note-end [data-act=\"delete\"]').click()")
    poll(second, "() => document.querySelectorAll('#home-note-plan .sticky-task-box')[2].checked && document.querySelector('#home-note-end').classList.contains('is-off')", "השינוי מהלשונית הראשונה מוצג בשנייה")
    assert second.locator("#homeRestoreAll").is_visible()

    second.click(_note("doc", '[data-act="rename"]'))
    second.keyboard.type("מהשנייה")
    second.keyboard.press("Enter")
    assert set(second.evaluate(STORED_JS)) == {"plan", "end", "doc"}
    poll(first, "() => document.querySelector('#home-note-doc .sticky-note-title').value === 'מהשנייה'", "ובחזרה")
    second.click("#homeRestoreAll")
    poll(first, "() => !document.querySelectorAll('#home-note-plan .sticky-task-box')[2].checked && !document.querySelector('#home-note-end').classList.contains('is-off') && document.querySelector('#homeRestoreAll').hidden", "להחזיר הכול — בשתיהן")
    second.close()


def test_a_change_in_another_window_leaves_the_other_notes_as_they_are(home):
    """שינוי בפתק אחד בחלון אחר לא בונה מחדש פתקים אחרים: תיבה שהמיקוד עליה נשארת במיקוד, ובלוק שנפתח נשאר פתוח."""
    first = home(reduced=True)
    second = first.context.new_page()
    second.goto(first.url, wait_until="load")
    first.evaluate("() => { document.querySelector('#home-note-rtl details').open = true; }")
    first.locator(_note("plan", ".sticky-task-box")).nth(2).click()   # גם אחרי סימון, שמשנה את הטקסט של הפתק עצמו
    second.click(_note("end", '[data-act="rename"]'))
    second.keyboard.type("מהשני")
    poll(first, "() => document.querySelector('#home-note-end .sticky-note-title').value === 'מהשני'", "השינוי הגיע")
    assert first.evaluate("() => document.activeElement === document.querySelectorAll('#home-note-plan .sticky-task-box')[2]")
    assert first.evaluate("() => document.querySelector('#home-note-rtl details').open")
    second.close()


def test_a_field_that_was_left_open_gets_what_was_written_in_the_other_window(home):
    """שני חלונות זה לצד זה, ושדה הכתיבה נשאר פתוח בראשון. מה שנכתב בשני מופיע בו, וההקלדה הבאה ממשיכה ממנו ולא מוחקת אותו."""
    first = home(reduced=True)
    second = first.context.new_page()
    second.goto(first.url, wait_until="load")
    first.click(_note("end", ".sticky-task-line.is-text >> nth=1"))
    field = first.locator(_note("end", "textarea"))
    second.click(_note("end", ".sticky-task-line.is-text >> nth=1"))
    second.locator(_note("end", "textarea")).fill("נכתב בשני")
    poll(first, "() => document.querySelector('#home-note-end textarea').value === 'נכתב בשני'", "הטקסט הגיע לשדה הפתוח")
    field.press("End")
    field.type(", ואז בראשון")
    assert first.evaluate(STORED_JS) == {"end": {"text": "נכתב בשני, ואז בראשון"}}
    field.press("Escape")
    assert first.locator(_note("end", ".sticky-note-tasks")).inner_text().strip() == "נכתב בשני, ואז בראשון"
    second.close()


def test_every_task_has_a_name_also_after_writing(home):
    page = home(reduced=True)
    page.get_by_role("checkbox", name="סוכן הקוד מממש", exact=True).check()
    page.click(_note("plan", ".sticky-task-line.is-text >> nth=0"))
    page.locator(_note("plan", "textarea")).fill("- [ ] לקנות **חלב** ולחם")
    page.keyboard.press("Escape")
    page.get_by_role("checkbox", name="לקנות חלב ולחם", exact=True).check()
    assert page.evaluate(STORED_JS)["plan"]["text"] == "- [x] לקנות **חלב** ולחם"


def test_a_tick_that_was_undone_does_not_come_back_after_a_reload(home):
    """הדפדפן מחזיר ערכים לשדות אחרי רענון, וגם אחרי "החזר מקור" המשימה נשארת כמו במקור."""
    page = home(reduced=True)
    box = page.locator(_note("plan", ".sticky-task-box")).nth(2)
    box.check()
    page.reload(wait_until="load")
    _act(page, "plan", "undo")
    page.reload(wait_until="load")
    page.wait_for_timeout(200)
    assert not box.is_checked()
    assert page.locator(_note("plan", ".home-undo")).is_hidden()


def test_a_tick_marks_the_task_that_was_clicked_and_not_one_inside_a_code_block(home):
    """שורה שנראית כמו משימה בתוך בלוק קוד או בכותרת של טבלה נשארת טקסט, ואינה תיבה. הסימון נכתב בשורה שנלחצה, ורק תו אחד בטקסט משתנה."""
    text = "```\n- [ ] בתוך קוד\n```\n\n- [ ] בכותרת | עמודה\n--- | ---\nא | ב\n\n- [ ] ראשונה\n- [x] שנייה\n\n::: details עוד\n- [ ] שלישית\n:::"
    page = home(reduced=True, init=_stored({"plan": {"text": text}}))
    boxes = page.locator(_note("plan", ".sticky-task-box"))
    assert boxes.count() == 3, "בקרה: רק שלוש מהשורות הן תיבות"
    expected = text
    for at, line, mark in ((0, "ראשונה", "x"), (1, "שנייה", " "), (2, "שלישית", "x"), (0, "ראשונה", " ")):
        page.evaluate("() => document.querySelectorAll('#home-note-plan details').forEach((d) => { d.open = true; })")
        boxes.nth(at).click()
        expected = re.sub(rf"- \[.\] {line}", f"- [{mark}] {line}", expected)
        assert page.evaluate(STORED_JS)["plan"]["text"] == expected, line


# --- מחיקה -----------------------------------------------------------------------------------------------------------

#: הפתק, ואחרי המחיקה ההעתק שלו בשכבת האבק: ארבע הפינות שלו על המסך. ``getBoxQuads`` לא קיים בכרומיום, ולכן הן מחושבות מהמרכז, מהגודל של הפריסה ומההטיה.
QUAD_JS = """(el) => { const r = el.getBoundingClientRect(); let tilt = 0;
  for (let p = el; p; p = p.parentElement) tilt += parseFloat(getComputedStyle(p).rotate) || 0;
  const a = tilt * Math.PI / 180, w = el.offsetWidth / 2, h = el.offsetHeight / 2, cx = r.x + r.width / 2, cy = r.y + r.height / 2;
  return [[-w, -h], [w, -h], [w, h], [-w, h]].flatMap(([x, y]) => [cx + x * Math.cos(a) - y * Math.sin(a), cy + x * Math.sin(a) + y * Math.cos(a)]); }"""


def _close(a, b, within: float) -> bool:
    return len(a) == len(b) and all(abs(x - y) <= within for x, y in zip(a, b))


@pytest.mark.parametrize("variant", ["the-code", "control-without-the-tilt"])
@pytest.mark.parametrize("note_id", ["hero", "thread", "find"])
def test_a_deleted_note_crumbles_from_exactly_where_it_was(home, note_id, variant):
    """האבק יוצא מהמקום המדויק של הפתק המוטה (ריצת הבקרה מבטלת את ההטיה של השכבה), העמוד לא זז, ובסוף לא נשארת שכבה. במקום הפתק — מקום ריק באותו גובה עם "להחזיר", והחוט מחובר אליו. מתחת לפתק הפתיחה כפתורי הכניסה נשארים."""
    init = ""
    if variant != "the-code":
        init = ("Element.prototype.appendChild = ((was) => function (node) {"
                " if (node.style && /rotate/.test(node.style.cssText) && this.className === 'sticky-note-crumble') node.style.rotate = '';"
                " return was.call(this, node); })(Element.prototype.appendChild);")
    page = home(init=init)
    page.locator(_note(note_id)).scroll_into_view_if_needed()
    page.wait_for_timeout(500)
    # עוצרים את התנועה ברגע שהיא מתחילה, כדי למדוד אותה במקום.
    state = page.evaluate("""(id) => {
      const quad = """ + QUAD_JS + """;
      const slot = document.getElementById('home-note-' + id), note = slot.querySelector('.home-note');
      const before = { quad: quad(note), slot: slot.offsetHeight, page: document.body.scrollHeight, top: document.body.scrollTop };
      slot.querySelector('[data-act="delete"]').click();
      document.getAnimations().forEach((a) => a.pause());
      const ghost = slot.querySelector('.sticky-note-crumble .sticky-note');
      const bits = slot.querySelectorAll('.sticky-note-crumble i').length;
      return { before, ghost: ghost && quad(ghost), bits, slot: slot.offsetHeight, page: document.body.scrollHeight, top: document.body.scrollTop,
        hidden: getComputedStyle(note).display, inert: slot.querySelector('.sticky-note-crumble').inert,
        focused: document.activeElement.dataset.act };
    }""", note_id)
    assert state["bits"] > 200 and state["hidden"] == "none" and state["inert"], state
    exact = _close(state["ghost"], state["before"]["quad"], 1.0)
    if variant != "the-code":
        assert not exact, ("בקרה: בלי ההטיה ההעתק לא יושב על הפתק", state)
        page.evaluate("() => document.getAnimations().forEach((a) => a.play())")
        poll(page, SETTLED_JS, "האבק שקע")
        return
    assert exact, state
    assert abs(state["slot"] - state["before"]["slot"]) <= 1 and abs(state["page"] - state["before"]["page"]) <= 1, state
    assert state["top"] == state["before"]["top"] and state["focused"] == "restore", state

    page.evaluate("() => document.getAnimations().forEach((a) => a.play())")
    poll(page, SETTLED_JS, "האבק שקע")
    assert page.evaluate("() => document.querySelectorAll('.home-slot .sticky-note').length") == len(NOTE_IDS)
    assert page.locator(_note(note_id, ".home-gone")).is_visible()
    if note_id == "hero":
        assert page.locator('[data-testid="home-actions-guest"] a').first.is_visible()
    assert page.evaluate(STORED_JS) == {note_id: {"off": True}}

    page.reload(wait_until="load")
    assert page.locator(_note(note_id, ".home-note")).is_hidden()
    _act(page, note_id, "restore")
    assert page.locator(_note(note_id, ".home-note")).is_visible() and page.evaluate(STORED_JS) is None


# --- צבע ------------------------------------------------------------------------------------------------------------

#: הפיקסלים של הקנבס בפינות ובאמצע: כל אחד מהם הישן או החדש.
CANVAS_JS = """(id) => { const c = document.querySelector(`#home-note-${id} .sticky-note-paint`); if (!c) return null;
  const g = c.getContext('2d'), at = (x, y) => [...g.getImageData(x, y, 1, 1).data].slice(0, 3);
  return [at(1, 1), at(c.width - 2, 1), at(1, c.height - 2), at(c.width - 2, c.height - 2)]; }"""


def _hold(page) -> None:
    page.evaluate("() => document.getAnimations().forEach((a) => a.pause())")


@pytest.mark.parametrize("theme", ["classic", "dark"])
@pytest.mark.parametrize("note_id", ["end", "hero"])
def test_a_picked_colour_flies_from_the_swatch_and_is_brushed_to_the_edges(home, note_id, theme):
    """הצבע נשמר מיד; הטיפה יוצאת מהמשבצת שנלחצה ונוחתת על הפתק; הקנבס בצבע הישן מכסה את כל הפתק המוטה, והמכחול מגיע עד כל הפינות שלו. בסוף לא נשאר קנבס. בערכה כהה ה-``transition`` של ``dark-mode.css`` על הצבע היה משקר למי שקורא אותו מהמסך."""
    page = home(init=_theme(theme))
    assert page.evaluate("() => document.documentElement.dataset.theme") == theme
    page.locator(_note(note_id)).scroll_into_view_if_needed()
    page.wait_for_timeout(500)
    old = page.evaluate("(id) => getComputedStyle(document.querySelector(`#home-note-${id} .home-note`)).backgroundColor", note_id)
    _act(page, note_id, "color")
    swatch = page.evaluate(RECT_JS, '.sticky-color-modal [data-color-id="green_light"]')
    x, y = swatch["x"] + 20, swatch["y"] + 20
    page.mouse.move(x, y)
    page.mouse.down()
    page.evaluate("() => addEventListener('click', () => queueMicrotask(() => setTimeout(() => document.getAnimations().forEach((a) => a.pause()))), { once: true, capture: true })")
    page.mouse.up()
    poll(page, "() => !!document.querySelector('.sticky-note-throw-dab')", "הטיפה יצאה")
    _hold(page)
    flight = page.evaluate("""(id) => { const dab = document.querySelector('.sticky-note-throw-dab');
      const at = (f) => { const m = /translate\\(([-\\d.]+)px, ([-\\d.]+)px\\)/.exec(f.transform); return [+m[1], +m[2]]; };
      const frames = dab.getAnimations()[0].effect.getKeyframes(), note = document.querySelector(`#home-note-${id} .home-note`);
      const to = at(frames.at(-1)), cover = note.querySelector('.sticky-note-paint');
      return { from: at(frames[0]), to, lands: document.elementsFromPoint(to[0], to[1]).includes(note),
        covers: cover.offsetWidth === note.clientWidth && cover.offsetHeight === note.clientHeight,
        style: note.style.backgroundColor, open: !!document.querySelector('.sticky-color-modal') }; }""", note_id)
    assert abs(flight["from"][0] - x) < 1 and abs(flight["from"][1] - y) < 1, (flight, x, y)
    assert flight["lands"] and flight["covers"] and not flight["open"], flight
    assert flight["style"] == "rgb({}, {}, {})".format(*_rgb("green_light"))
    assert page.evaluate(STORED_JS) == {note_id: {"color": "green_light"}}
    before = [int(n) for n in re.findall(r"\d+", old)]
    assert page.evaluate(CANVAS_JS, note_id) == [before] * 4, "הקנבס נולד בצבע הישן"

    # הפריים האחרון שצויר לפני שהקנבס יורד: כל ארבע הפינות כבר בצבע החדש.
    page.evaluate("""(id) => { window.__last = null; const canvas = document.querySelector(`#home-note-${id} .sticky-note-paint`);
      const g = canvas.getContext('2d'), put = g.putImageData.bind(g);
      g.putImageData = (...args) => { put(...args); const at = (x, y) => [...g.getImageData(x, y, 1, 1).data].slice(0, 3);
        window.__last = [at(1, 1), at(canvas.width - 2, 1), at(1, canvas.height - 2), at(canvas.width - 2, canvas.height - 2)]; };
      document.getAnimations().forEach((a) => a.play()); }""", note_id)
    poll(page, SETTLED_JS, "המכחול סיים")
    last = page.evaluate("() => window.__last")
    assert last and all(abs(c - e) <= 12 for corner in last for c, e in zip(corner, _rgb("green_light"))), last


def test_undoing_while_the_brush_is_moving_shows_the_original_at_once(home):
    """"החזר מקור" באמצע המכחול: הקנבס, שצובע את הצבע שבוטל, יורד מיד."""
    page = home()
    page.locator(_note("doc")).scroll_into_view_if_needed()
    page.wait_for_timeout(400)
    _act(page, "doc", "color")
    page.click('.sticky-color-modal [data-color-id="pink_light"]')
    poll(page, "() => !!document.querySelector('#home-note-doc .sticky-note-paint')", "הקנבס על הפתק")
    left = page.evaluate("""() => { document.querySelector('#home-note-doc [data-act="undo"]').click();
      const note = document.querySelector('#home-note-doc .home-note');
      return [note.querySelectorAll('.sticky-note-paint').length, note.style.backgroundColor]; }""")
    assert left == [0, "rgb({}, {}, {})".format(*_rgb("blue_light"))]
    poll(page, SETTLED_JS, "הטיפה ירדה")


def test_a_note_cut_by_the_screen_is_painted_where_it_is_seen(home):
    """פתק שרובו מתחת לקצה המסך: הצבע נוחת בחלק שרואים."""
    page = home(height=700)
    page.evaluate("() => { const r = document.querySelector('#home-note-plan .home-note').getBoundingClientRect(); document.body.scrollTop += r.top - innerHeight + 90; }")
    page.wait_for_timeout(900)
    _act(page, "plan", "color")
    page.evaluate("() => addEventListener('click', () => setTimeout(() => document.getAnimations().forEach((a) => a.pause())), { once: true, capture: true })")
    page.click('.sticky-color-modal [data-color-id="blue_light"]')
    poll(page, "() => !!document.querySelector('.sticky-note-throw-dab')", "הטיפה יצאה")
    to = page.evaluate("""() => { const f = document.querySelector('.sticky-note-throw-dab').getAnimations()[0].effect.getKeyframes().at(-1);
      const m = /translate\\(([-\\d.]+)px, ([-\\d.]+)px\\)/.exec(f.transform); return [+m[1], +m[2]]; }""")
    note = page.evaluate(RECT_JS, _note("plan", ".home-note"))
    assert note["y"] < to[1] < 700 and note["x"] < to[0] < note["right"], (to, note)
    page.evaluate("() => document.getAnimations().forEach((a) => a.play())")
    poll(page, SETTLED_JS, "המכחול סיים")


# --- החוט ------------------------------------------------------------------------------------------------------------

#: כמה קטעים נתפרו עד הסוף, והאם "והמסמך מתעדכן" מוצג.
SEWN_JS = """() => ({ holes: [...document.querySelectorAll('.home-thread-hole')].filter((h) => h.style.opacity === '1').length,
  label: document.querySelector('.home-thread-label').classList.contains('is-on') })"""


def test_the_thread_is_sewn_as_the_page_scrolls(home):
    """בהתחלה החוט בפתיחה, ובסוף הגלילה כל הקטעים תפורים. גלילה בחזרה לא פורמת אותו."""
    page = home()
    page.wait_for_timeout(600)
    start = page.evaluate(SEWN_JS)
    assert start["holes"] < 6 and not start["label"], start
    page.mouse.move(WIDE / 2, 500)
    page.mouse.wheel(0, 6000)
    poll(page, "() => { const s = (" + SEWN_JS + ")(); return s.label && s.holes === 14; }", "כל החוט נתפר")
    page.mouse.wheel(0, -6000)
    page.wait_for_timeout(400)
    assert page.evaluate(SEWN_JS) == {"holes": 14, "label": True}


def test_on_a_portrait_tablet_the_thread_back_to_the_document_passes_between_the_columns(home):
    """החוט שחוזר מ"הסשן הבא" למסמך עובר ברווח שבין הטורים: אף נקודה עליו, חוץ מהקצוות, אינה בתוך פתק."""
    page = home(TALL, reduced=True)
    over = page.evaluate("""() => {
      const line = [...document.querySelectorAll('.home-thread-line')].at(-1), origin = document.getElementById('homeBoard').getBoundingClientRect();
      const notes = [...document.querySelectorAll('.home-sewn .home-note')].map((n) => [n.closest('.home-slot').dataset.note, n.getBoundingClientRect()]);
      const length = line.getTotalLength(), hits = new Set();
      for (let at = 30; at < length - 30; at += 4) {
        const p = line.getPointAtLength(at), x = p.x + origin.left, y = p.y + origin.top;
        for (const [id, r] of notes) if (x > r.left + 2 && x < r.right - 2 && y > r.top + 2 && y < r.bottom - 2) hits.add(id);
      }
      return { length, hits: [...hits] };
    }""")
    assert over["length"] > 600 and over["hits"] == [], over


def test_on_a_phone_there_is_no_thread_from_the_opening_and_none_back(home):
    page = home(PHONE, reduced=True)
    state = page.evaluate("""() => ({ lines: [...document.querySelectorAll('.home-thread-line')].map((l) => l.style.opacity),
      label: getComputedStyle(document.querySelector('.home-thread-label')).display })""")
    assert state == {"lines": ["0", "1", "1", "1", "1", "1", "0"], "label": "none"}


def test_the_thread_stays_tied_to_a_note_that_was_deleted(home):
    page = home(reduced=True)
    _act(page, "doc", "delete")
    gap = page.evaluate("""() => { const h = [...document.querySelectorAll('.home-thread-hole')][3].getBoundingClientRect();
      const r = document.querySelector('#home-note-doc .home-gone').getBoundingClientRect();
      const x = h.x + h.width / 2, y = h.y + h.height / 2;
      return x >= r.left && x <= r.right && y >= r.top && y <= r.bottom; }""")
    assert gap is True


def test_a_note_that_was_dragged_and_deleted_leaves_its_gap_where_it_was(home):
    """"להחזיר" נשאר איפה שהגולש מחק, ולא במקום המקורי של הפתק, שיכול להיות מחוץ למסך — והפתק חוזר לשם. כשהמקום הריק יושב מעל פתק אחר, רק הכפתור תופס לחיצות."""
    page = home(reduced=True, init=_stored({"end": {"x": -460, "y": 330}}))
    middle = "(sel) => { const r = document.querySelector(sel).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2].map(Math.round); }"
    note, hole = page.evaluate(middle, _note("end", ".home-note")), page.evaluate(HOLE_JS)
    page.evaluate("() => document.querySelector('#home-note-end [data-act=\"delete\"]').click()")
    gap = page.evaluate(middle, _note("end", ".home-gone"))
    assert abs(gap[0] - note[0]) <= 1 and abs(gap[1] - note[1]) <= 1, (note, gap)
    after = page.evaluate(HOLE_JS)
    assert abs(after["x"] - hole["x"]) < 12 and abs(after["y"] - hole["y"]) < 12, ("החוט לא קופץ", hole, after)
    # וגם בביקור הבא: שם המקום הריק כבר מוצג כשהוא מקבל את המיקום שלו, ומעבר של ``translate`` — גם של 0.01ms, כמו בהפחתת
    # תנועה — היה נותן לחוט את המקום הקודם.
    page.reload(wait_until="load")
    page.wait_for_timeout(200)
    hole_in_gap = page.evaluate("""() => { const h = document.querySelectorAll('.home-thread-hole')[2].getBoundingClientRect(), g = document.querySelector('#home-note-end .home-gone').getBoundingClientRect();
      const x = h.x + h.width / 2, y = h.y + h.height / 2; return x > g.left && x < g.right && y > g.top && y < g.bottom; }""")
    assert hole_in_gap, "אחרי רענון החוט מחובר למקום הריק"
    page.evaluate("() => { document.body.scrollTop = 0; }")
    frame = page.evaluate("""() => { const r = document.querySelector('#home-note-end .home-gone').getBoundingClientRect();
      document.body.scrollTop += r.top - 300; const now = document.querySelector('#home-note-end .home-gone').getBoundingClientRect();
      return [[now.left + 12, now.top + 12], [now.right - 12, now.bottom - 12]].map(([x, y]) => document.elementFromPoint(x, y).closest('.home-gone') !== null); }""")
    assert frame == [False, False], "המסגרת לא חוסמת את מה שמתחתיה"
    _act(page, "end", "restore")
    page.evaluate("() => { document.querySelector('#home-note-end .home-note').getAnimations().forEach((a) => a.finish()); }")
    back = page.evaluate("(sel) => { const r = document.querySelector(sel).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2 + document.body.scrollTop].map(Math.round); }", _note("end", ".home-note"))
    assert abs(back[0] - note[0]) <= 1 and page.evaluate(STORED_JS) == {"end": {"x": -460, "y": 330}}


@pytest.mark.parametrize("width", [WIDE, TALL])
@pytest.mark.parametrize("note_id,moved", [("hero", {"x": -5000}), ("hero", {"x": 5000}), ("end", {"y": 90000}), ("end", {"x": -5000, "y": 90000})])
def test_restore_can_be_reached_also_when_only_the_edge_of_the_gap_is_on_the_board(home, width, note_id, moved):
    """פתק שנגרר עד הקצה ונמחק משאיר בתוך הלוח רק קצה של המקום הריק. "להחזיר" נשאר כולו בתוך הלוח, והלחיצה עליו עובדת."""
    page = home(width, reduced=True, init=_stored({note_id: moved}))
    page.evaluate("(sel) => document.querySelector(sel).click()", _note(note_id, '[data-act="delete"]'))
    # בהפחתת תנועה לכל אלמנט יש מעבר של 0.01ms, ולכן מודדים אחרי שהפריים הבא צויר
    page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
    board, button = page.evaluate(RECT_JS, "#homeBoard"), page.evaluate(RECT_JS, _note(note_id, '[data-act="restore"]'))
    assert button["x"] >= max(board["x"], 0) - 1 and button["right"] <= min(board["right"], width) + 1, (board, button)
    assert button["y"] >= board["y"] - 1 and button["bottom"] <= board["bottom"] + 1, (board, button)
    _act(page, note_id, "restore")
    assert page.locator(_note(note_id, ".home-note")).is_visible() and page.evaluate(STORED_JS) == {note_id: moved}


def test_dragging_the_last_note_above_the_first_does_not_stop_the_thread(home):
    """הקצב של החוט נקבע לפי המקומות של הפתקים בלוח. "הסשן הבא" שנגרר אל ראש הלוח לא עוצר אותו, ולא משנה את הקצב: באותה גלילה נתפר אותו מספר קטעים."""
    holes = {}
    for name, init in (("as-is", ""), ("dragged", _stored({"next": {"y": -3000}}))):
        page = home(init=init)
        sewn = []
        for scroll in (0, 500, 900, 1300, 9000):
            page.evaluate("(y) => { document.body.scrollTop = y; }", scroll)
            page.wait_for_timeout(1300)
            sewn.append(page.evaluate(SEWN_JS))
        holes[name] = sewn
    assert holes["as-is"][-1] == {"holes": 14, "label": True}
    assert holes["dragged"] == holes["as-is"], holes


def test_a_taller_window_sews_more_of_the_thread_without_scrolling(home):
    """החוט מתקדם עד מה שרואים, וגם חלון שרק נעשה גבוה יותר מראה יותר."""
    page = home(height=500)
    page.wait_for_timeout(1300)
    before = page.evaluate(SEWN_JS)["holes"]
    page.set_viewport_size({"width": WIDE, "height": 1700})
    poll(page, f"() => [...document.querySelectorAll('.home-thread-hole')].filter((h) => h.style.opacity === '1').length > {before}", "עוד קטעים נתפרו")
    assert page.evaluate("() => document.body.scrollTop") == 0


# --- "מגרש המשחקים", והאטב ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("width", [701, 760, TALL, 1080, 1081, WIDE, 1920])
def test_the_thread_passes_beside_the_playground_note(home, width):
    """הפתק לבד, בין הפתיחה לכותרת, והחוט מפתק הפתיחה יורד לידו בלי לגעת — גם משני הצדדים של נקודת השבירה. ``near`` — המרחק הקטן ביותר, לאורך כל הגובה של הפתק."""
    page = home(width, reduced=True)
    near = page.evaluate("""() => {
      const origin = document.getElementById('homeBoard').getBoundingClientRect(), line = document.querySelector('.home-thread-line');
      const note = document.querySelector('#home-note-play .home-note').getBoundingClientRect(), gaps = [];
      for (let at = 0; at <= line.getTotalLength(); at += 2) {
        const p = line.getPointAtLength(at), x = p.x + origin.left, y = p.y + origin.top;
        if (y > note.top && y < note.bottom) gaps.push(x < note.left ? note.left - x : x - note.right);
      }
      return gaps.length > 20 ? Math.min(...gaps) : null;
    }""")
    assert near is not None, "בקרה: החוט באמת עובר בגובה של הפתק"
    assert near >= 20, near


@pytest.mark.parametrize("width", [WIDE, TALL, PHONE])
def test_the_clip_does_not_cover_the_undo_button(home, width):
    """האטב מוחזק מעל הכותרת של פתק הפתיחה, ו"החזר מקור" מופיע שם כשהפתק השתנה."""
    page = home(width, reduced=True, init=_stored({"hero": {"color": "ivory"}}))
    clip, undo = page.evaluate(RECT_JS, _note("hero", ".home-clip")), page.evaluate(RECT_JS, _note("hero", ".home-undo"))
    assert undo["w"] > 40 and clip["x"] > undo["right"], (clip, undo)


@pytest.mark.parametrize("width", [WIDE, PHONE])
def test_the_playground_note_can_be_deleted_and_restored_in_its_place(home, width):
    """"להחזיר" של הפתק יושב באמצע המקום הריק שלו, ולא מקבל את המיקום של "להחזיר הכול למקור" שבכותרת שמתחתיו."""
    page = home(width, reduced=True)
    note = page.evaluate(RECT_JS, _note("play", ".home-note"))
    _act(page, "play", "delete")
    gap, button = page.evaluate(RECT_JS, _note("play", ".home-gone")), page.evaluate(RECT_JS, _note("play", '[data-act="restore"]'))
    assert abs(gap["h"] - note["h"]) < 8, (note, gap)
    assert gap["y"] < button["y"] and button["bottom"] < gap["bottom"], (gap, button)
    assert abs((button["x"] + button["right"]) - (gap["x"] + gap["right"])) < 2, (gap, button)
    _act(page, "play", "restore")
    assert page.locator(_note("play", ".home-note")).is_visible() and page.evaluate(STORED_JS) is None


# --- חלון הצבעים ---------------------------------------------------------------------------------------------------------


def test_the_keyboard_stays_in_the_colour_window(home):
    """``Tab`` לא מגיע לפקדים שמאחורי החלון — לא קדימה ולא אחורה — ו-``Escape`` סוגר, מחזיר את המיקוד ל-🎨 ומשחרר את העמוד. מחוץ לחלון מותר רק ``body``: אחרי הפקד האחרון המיקוד עובר לממשק של הדפדפן עצמו, וחוזר."""
    page = home(reduced=True)
    _act(page, "end", "color")
    where = "() => { const at = document.activeElement; return at === document.body ? 'browser' : at.closest('.sticky-color-modal') ? 'window' : at.outerHTML.slice(0, 90); }"
    assert page.evaluate(where) == "window"
    for key in ("Tab", "Shift+Tab"):
        seen = []
        for _ in range(14):
            page.keyboard.press(key)
            seen.append(page.evaluate(where))
        assert set(seen) <= {"window", "browser"} and seen.count("window") > 8, (key, seen)
    page.keyboard.press("Escape")
    assert page.locator(".sticky-color-modal").count() == 0
    assert page.evaluate("() => document.activeElement === document.querySelector('#home-note-end [data-act=\"color\"]')")
    _act(page, "end", "rename")
    assert page.locator(_note("end", ".sticky-note-title")).is_editable(), "העמוד לא נשאר מושבת"


# --- רוחבים, ערכות, הפחתת תנועה, ואחסון ----------------------------------------------------------------------------------


@pytest.mark.parametrize("width", [WIDE, TALL, PHONE])
def test_the_login_buttons_are_the_last_row_right_above_the_footer_links(home, width):
    """מתחת לכל הפתקים, וקרוב לקישורים שבתחתית יותר מאשר לפתק שמעליהם."""
    page = home(width, reduced=True)
    button, links = page.evaluate(RECT_JS, ".home-actions a:last-child"), page.evaluate(RECT_JS, ".legal-footer")
    first = page.evaluate(RECT_JS, ".home-actions a:first-child")
    lowest = page.evaluate("() => Math.max(...[...document.querySelectorAll('.home-note')].map((n) => n.getBoundingClientRect().bottom))")
    above, below = first["y"] - lowest, links["y"] - button["bottom"]
    assert 24 <= below < above, (above, below)


@pytest.mark.parametrize("width", [WIDE, TALL, PHONE])
def test_nothing_spills_sideways_and_every_note_is_on_the_screen(home, width):
    """הגלילה לרוחב עצמה נבדקת בסוף כל בדיקה (``home``). כאן — שאף פתק לא חתוך."""
    page = home(width, reduced=True)
    cut = page.evaluate("() => [...document.querySelectorAll('.home-note')].map((n) => n.getBoundingClientRect()).filter((r) => r.left < 0 || r.right > innerWidth).length")
    assert cut == 0


@pytest.mark.parametrize("theme", [*BUILTIN, *IMPORTED_THEMES])
def test_in_every_theme_the_text_can_be_read(home, theme):
    """הכותרות שעל הלוח בצבע של הערכה, והטקסט שעל הנייר בדיו של הפתק — גם בכותרות האמיתיות, ש-``dark-mode.css`` צובע בצבע הטקסט של הערכה. ``skip`` — מה שהצבע שלו אינו של העמוד הזה: הסרגל העליון, הפוטר המשותף, ועיצוב של הפתק שנבחר במוצר (קישור, ציטוט, תיבות, משימה שבוצעה, שרשור)."""
    imported = theme in IMPORTED_THEMES
    page = home(reduced=True, init="" if imported else _theme(theme))
    if imported:
        page.add_style_tag(content=_imported_vars(theme))
        page.evaluate("() => { document.documentElement.dataset.theme = 'custom'; document.documentElement.dataset.themeType = 'custom'; }")
        page.wait_for_timeout(450)
    else:
        assert page.evaluate("() => document.documentElement.dataset.theme") == theme
    skip = [".navbar", ".legal-footer", ".announcement-banner", ".sticky-md-link", ".sticky-md-quote", ".admonition-title", ".is-done",
            ".sticky-thread-panel", ".sticky-threads", ".sticky-note-actions", ".sticky-note-edit-title"]
    result = page.evaluate(LOW_CONTRAST_JS, {"paper": False, "skip": skip})
    # הלבן על הסגול של Classic הוא 4.33: שני הטוקנים של הערכה עצמה, כמו בלוח.
    known = [low for low in result["low"] if theme == "classic" and low.startswith("ככה ידע עובר")]
    assert result["checked"] > 60 and [low for low in result["low"] if low not in known] == [], result
    ink = page.evaluate("() => [...document.querySelectorAll('.home-note :is(h1, h3)')].map((h) => getComputedStyle(h).color)")
    assert set(ink) == {"rgb(34, 34, 34)"}, ink
    assert page.evaluate("() => getComputedStyle(document.querySelector('.home-undo').parentElement.querySelector('.sticky-note-title')).backgroundColor") in (
        "rgba(0, 0, 0, 0)", "rgb(0, 0, 0)" if theme == "high-contrast" else "rgba(0, 0, 0, 0)")


def test_with_reduced_motion_everything_changes_at_once(home):
    page = home(reduced=True)
    assert page.evaluate(SEWN_JS) == {"holes": 14, "label": True}, "החוט מצויר כולו מההתחלה"
    _act(page, "end", "delete")
    assert page.evaluate("() => document.querySelectorAll('.sticky-note-crumble').length") == 0
    assert page.locator(_note("end", ".home-gone")).is_visible()
    _act(page, "doc", "color")
    page.click('.sticky-color-modal [data-color-id="pink_light"]')
    assert page.evaluate(SETTLED_JS)
    assert page.evaluate("() => getComputedStyle(document.querySelector('#home-note-doc .home-note')).backgroundColor") == "rgb({}, {}, {})".format(*_rgb("pink_light"))


@pytest.mark.parametrize("init", [BLOCKED_STORAGE, _stored("{not json"), _stored([1, 2]), _stored({"end": {"x": "far", "color": "mauve", "text": 7, "off": "yes"}, "nobody": {"off": True}})],
                         ids=["blocked", "not-json", "a-list", "bad-fields"])
def test_blocked_or_broken_storage_leaves_a_working_page(home, init):
    """העמוד עולה כמו בביקור ראשון, ועובד. מה שלא תקין לא מוצג ולא נחשב שינוי."""
    page = home(reduced=True, init=init)
    assert page.evaluate("() => [...document.querySelectorAll('.home-slot')].every((s) => s.querySelector('.home-undo').hidden && !s.classList.contains('is-off'))")
    _act(page, "end", "delete")
    _act(page, "end", "restore")
    _act(page, "end", "rename")
    page.keyboard.type("עובד")
    page.keyboard.press("Enter")
    assert page.locator(_note("end", ".sticky-note-title")).input_value() == "עובד"


def test_the_thread_panel_closes_and_opens_from_its_bubble(home):
    page = home(reduced=True)
    bubble, panel = page.locator(_note("thread", ".sticky-thread-bubble")), page.locator("#home-thread-panel")
    assert panel.is_visible() and bubble.get_attribute("aria-expanded") == "true"
    page.click(_note("thread", ".sticky-thread-close"))
    assert panel.is_hidden() and bubble.get_attribute("aria-expanded") == "false"
    bubble.click()
    assert panel.is_visible()
