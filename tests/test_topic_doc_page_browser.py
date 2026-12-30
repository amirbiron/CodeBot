"""עמוד השיטה בדפדפן, מול האפליקציה האמיתית ותחת ה-CSP שלה (``_STANDALONE_PAGE_CSP``).

מה שרק דפדפן רואה: מעבר על כל השלבים בלי חסימות ובלי שגיאות, גרירה, מקלדת, הפחתת תנועה, שאין גלילה לרוחב, הניגודיות, וההורדה עצמה בלחיצה. מדולג כשאין Chromium (``chromium_executable`` ב-``tests/conftest.py``), ולכן אינו רץ ב-CI. הרקע: ``docs/webapp/topic-doc-page.rst``.

הגופנים מ-Google Fonts לא נטענים כאן (``open_visitor_page``), והטקסט בגופן החלופי — כמו אצל מבקר שהם נחסמו אצלו.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")

from _browser_harness import (  # noqa: E402 - ``poll``, כי ``wait_for_function`` נחסם ב-CSP של העמוד
    LOW_CONTRAST_JS,
    open_visitor_page,
    poll,
)
from playwright.sync_api import sync_playwright  # noqa: E402

METHOD_FILE = Path(__file__).resolve().parents[1] / "webapp" / "static" / "downloads" / "topic-doc-method.md"

#: הדברים שקרו בסשן, לפי הסדר שלהם בעמוד (``ITEMS`` ב-``topic-doc.js``): האם שומרים כל אחד מהם
KEEP = (False, True, True, False, True, False)

#: השלב שמוצג, כמה דברים כבר מוינו, וכמה שורות כבר נכתבו במסמך
_STATE = """() => ({
  stage: [...document.querySelectorAll('.stage')].findIndex((s) => !s.hidden),
  sorted: document.querySelectorAll('#ticks i:is(.left, .decision, .trap, .rejected)').length,
  written: document.querySelectorAll('#rows1 .row:not(.empty)').length,
})"""

#: מה יוצא לצדדים: הגלילה עצמה, וטקסט, כפתור או קישור שנחתך. העמוד חותך את מה שבולט (``overflow-x: clip``), ולכן הגלילה לבדה לא מספיקה
_SIDEWAYS = """() => {
  const w = document.documentElement.clientWidth;
  scrollTo(200, scrollY); scrollTo(-200, scrollY);
  const outside = [...document.querySelectorAll('a, button, h1, h2, h3, p, li, strong, small, text')].filter((e) => !e.closest('.sr') && !e.matches('.bar li span'))
    .filter((e) => { const r = e.getBoundingClientRect(); return r.width > 1 && (r.left < -0.5 || r.right > w + 0.5); });
  return { scrolled: scrollX, overflow: document.documentElement.scrollWidth - w, outside: outside.map((e) => e.textContent.trim().slice(0, 30)) }; }"""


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
def open_page(browser, admin_live_server):
    """פותח עמוד ציבורי כמבקר בלי סשן."""
    contexts = []

    def _open(path: str = "/topic-doc", *, width: int = 1280, height: int = 800, reduced: bool = True):
        page = open_visitor_page(
            browser, f"{admin_live_server.base_url}{path}", width=width, height=height, reduced=reduced
        )
        contexts.append(page.context)
        return page

    yield _open
    for context in contexts:
        context.close()


def _sort(page, act) -> None:
    """ממיין את כל הדברים, כשכל אחד נשמר או נזרק ב-``act(page, keep)``. מחכה שהשלט הבא יגיע לפני הפעולה הבאה."""
    for at, keep in enumerate(KEEP):
        poll(page, f"() => ({_STATE})().sorted === {at}", f"הדבר ה-{at + 1} מוכן למיון")
        poll(page, "() => !document.getElementById('sign').getAnimations().length", "השלט הפסיק לזוז")
        act(page, keep)
    poll(page, "() => !document.getElementById('done1').hidden", "המיון הסתיים")


def _click(page, keep: bool) -> None:
    page.click("#keep" if keep else "#skip")


def _wait_for_end(page, to: str) -> None:
    poll(page, f"""() => !!document.querySelector('#end [data-to="{to}"]')""", "הסוכן הגיע לסוף הדרך")


def _walk(page, *, on_step=lambda step: None) -> None:
    """כל הדרך, מהפתיחה עד הקובץ להורדה. ``on_step`` נקרא בכל תחנה, כשהיא הפסיקה להשתנות."""
    on_step("intro")
    page.click("#go1")
    on_step("sorting")
    _sort(page, _click)
    on_step("sorted")
    page.click("#go2")
    _wait_for_end(page, "with")
    on_step("without")
    page.click('#end [data-to="with"]')
    _wait_for_end(page, "3")
    on_step("with")
    page.click('#end [data-to="3"]')
    poll(page, "() => document.querySelectorAll('#checks .in').length === 3", "הצ'קליסט הושלם")
    on_step("take")


@pytest.mark.parametrize("reduced", [True, False])
def test_the_whole_way_works_under_the_policy(open_page, reduced):
    page = open_page(reduced=reduced)
    states = {}
    _walk(page, on_step=lambda step: states.update({step: page.evaluate(_STATE)}))

    assert states["sorting"] == {"stage": 1, "sorted": 0, "written": 0}
    # שלושה מתוך השישה נכנסים למסמך, ורק הם
    assert states["sorted"] == {"stage": 1, "sorted": len(KEEP), "written": sum(KEEP)}
    assert [states[step]["stage"] for step in ("without", "with", "take")] == [2, 2, 3]
    assert page.evaluate("window.__csp") == []
    assert page.errors == []
    assert set(page.external) == {"fonts.googleapis.com"}
    # בקרה: אותה מדיניות חוסמת סקריפט inline, כלומר הרישום של ההפרות עובד
    page.evaluate(
        "() => { const s = document.createElement('script'); s.textContent = 'window.__ran = 1'; document.body.append(s); }"
    )
    poll(page, "() => window.__csp.length === 1 && window.__ran === undefined", "החסימה נרשמה")


@pytest.mark.parametrize("width", [320, 390, 600, 641, 768, 900, 1024, 1280, 1480])
def test_nothing_scrolls_sideways(open_page, width):
    page = open_page(width=width)
    found = {}
    _walk(page, on_step=lambda step: found.update({step: page.evaluate(_SIDEWAYS)}))

    assert len(found) == 6
    assert {step: state for step, state in found.items() if state != {"scrolled": 0, "overflow": 0, "outside": []}} == {}


def test_a_wrong_answer_explains_and_stays(open_page):
    page = open_page()
    page.click("#go1")
    before = page.evaluate("document.getElementById('what').textContent")
    page.click("#keep")  # צבע של כפתור הוא רעש

    assert "רעש" in page.inner_text("#note")
    assert page.evaluate(_STATE) == {"stage": 1, "sorted": 0, "written": 0}
    assert page.evaluate("document.getElementById('what').textContent") == before


@pytest.mark.parametrize("width", [390, 1280])
def test_the_sign_can_be_dragged_left_to_keep_and_right_to_skip(open_page, width):
    """השלט הולך עם המצביע ולא הפוך ממנו (``bugbot-rules/rtl-geometry-and-clamp.md``), בעמוד שכולו מימין לשמאל."""
    page = open_page(width=width)
    page.click("#go1")
    moved = []

    def drag(page, keep: bool) -> None:
        left = "() => document.getElementById('sign').getBoundingClientRect().left"
        box = page.locator("#sign").bounding_box()
        x, y, dx = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, -100 if keep else 100
        start = page.evaluate(left)
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + dx, y, steps=4)
        moved.append((page.evaluate(left) - start) / dx)
        page.mouse.up()

    _sort(page, drag)
    # הזזה מלאה עם המצביע; הסיבוב הקטן של השלט מזיז את הקצה שלו בעוד כמה פיקסלים
    assert len(moved) == len(KEEP) and all(0.8 < ratio < 1.2 for ratio in moved), moved
    assert page.evaluate(_STATE)["written"] == sum(KEEP)


def test_the_whole_way_works_from_the_keyboard(open_page):
    """Tab ו-Enter בלבד. הפוקוס עובר לכותרת של כל שלב, ומשם הכפתור הבא במרחק של Tab אחד או שניים."""
    page = open_page()

    def press(selector: str) -> None:
        for _ in range(4):
            if page.evaluate("(s) => document.activeElement.matches(s)", selector):
                return page.keyboard.press("Enter")
            page.keyboard.press("Tab")
        raise AssertionError((selector, page.evaluate("document.activeElement.outerHTML.slice(0, 120)")))

    def press_answer(page, keep: bool) -> None:
        # אחרי החלטה הפוקוס נשאר על הכפתור שנלחץ: "שמור" אחרי "דלג" הוא צעד אחד אחורה
        if keep and page.evaluate("document.activeElement.id") == "skip":
            page.keyboard.press("Shift+Tab")
        press("#keep" if keep else "#skip")

    def focus() -> str:
        return page.evaluate("document.activeElement.id")

    press("#go1")
    assert focus() == "t1"
    _sort(page, press_answer)
    assert focus() == "t1b"
    press("#go2")
    assert focus() == "t2"
    _wait_for_end(page, "with")
    press('[data-to="with"]')
    assert focus() == "t2"
    _wait_for_end(page, "3")
    press('[data-to="3"]')
    assert focus() == "t3" and page.evaluate(_STATE)["stage"] == 3


def test_with_reduced_motion_nothing_moves(open_page):
    """אין תנועה, והשלט שנזרק מתחלף מיד: הקריאה באה צעד אחד אחרי הלחיצה, בלי להמתין."""
    page = open_page()
    running = "document.getAnimations().filter((a) => a instanceof CSSAnimation || !(a instanceof CSSTransition)).length"
    assert page.evaluate(running) == 0
    page.click("#go1")
    after = page.evaluate(
        f"async () => {{ document.getElementById('skip').click(); await new Promise((r) => setTimeout(r)); return ({_STATE})(); }}"
    )
    assert after["sorted"] == 1, after
    assert page.evaluate(running) == 0
    # בקרה: בלי ההעדפה, הפתיחה זזה
    assert open_page(reduced=False).evaluate(running) > 0


def _last_step(page, *, reduced: bool = False) -> None:
    """מגיע לשלב האחרון מהר, בלי תנועה. התנועה חוזרת רגע לפניו, חוץ מב-``reduced``."""
    page.click("#go1")
    _sort(page, _click)
    page.click("#go2")
    _wait_for_end(page, "with")
    page.click('#end [data-to="with"]')
    _wait_for_end(page, "3")
    if not reduced:
        page.emulate_media(reduced_motion="no-preference")
    page.click('#end [data-to="3"]')


_CHECKED = "() => document.querySelectorAll('#checks .in').length === 3"

#: הכפתור של ההורדה, כולו על המסך
_DOWNLOAD_SEEN = "() => { const r = document.querySelector('.take .key').getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }"


@pytest.mark.parametrize(("width", "height"), [(1480, 830), (1280, 720), (1024, 768), (800, 1280)])
def test_the_last_step_scrolls_to_the_download_after_the_checklist_is_done(open_page, width, height):
    page = open_page(width=width, height=height)
    # נרשם בתוך העמוד, ברגע שהסעיף האחרון מסומן: הגלילה מתחילה מיד אחריו, ודגימה מבחוץ הייתה יכולה לאחר
    page.evaluate(
        f"""() => new MutationObserver((_, o) => {{ if (({_CHECKED})()) {{ window.__atDone = scrollY; o.disconnect(); }} }})
          .observe(document.getElementById('checks'), {{ subtree: true, attributes: true, attributeFilter: ['class'] }})"""
    )
    _last_step(page)
    assert not page.evaluate(_DOWNLOAD_SEEN), "התנאי של הבדיקה: הכפתור מתחת לקצה המסך"

    poll(page, _DOWNLOAD_SEEN, "העמוד גלל אל הכפתור")
    assert page.evaluate("window.__atDone") == 0, "הגלילה חיכתה לסוף הצ'קליסט"
    # משהו ממה שקראו נשאר על המסך
    assert page.evaluate("() => document.querySelector('#checks li:last-child').getBoundingClientRect().bottom > document.getElementById('bar').offsetHeight")


@pytest.mark.parametrize("act", ["press", "wheel", "key"])
def test_whoever_already_touched_the_page_is_not_scrolled(open_page, act):
    page = open_page(width=1480, height=830)
    _last_step(page)
    if act == "press":
        page.click("#t3")
    elif act == "wheel":
        page.mouse.wheel(0, 30)
        poll(page, "() => scrollY === 30", "הגלגלת גללה")
    else:
        page.keyboard.press("Shift")
    at = page.evaluate("scrollY")

    poll(page, _CHECKED, "הצ'קליסט הושלם")
    page.wait_for_timeout(2500)
    assert page.evaluate("scrollY") == at


@pytest.mark.parametrize(("width", "height", "reduced"), [(390, 844, False), (1480, 830, True)])
def test_a_phone_and_reduced_motion_are_not_scrolled(open_page, width, height, reduced):
    """בטלפון הסוף רחוק יותר ממסך, והגלילה הייתה מדלגת מעל הפרומפט."""
    page = open_page(width=width, height=height)
    _last_step(page, reduced=reduced)
    poll(page, _CHECKED, "הצ'קליסט הושלם")
    page.wait_for_timeout(2500)
    assert page.evaluate("scrollY") == 0


def test_starting_over_empties_the_document(open_page):
    page = open_page()
    _walk(page)
    page.click("#restart")
    assert page.evaluate(_STATE) == {"stage": 0, "sorted": 0, "written": 0}
    page.click("#go1")
    _sort(page, _click)
    assert page.evaluate(_STATE)["written"] == sum(KEEP) and page.errors == []


def test_the_prompt_is_copied_as_one_text(open_page, admin_live_server):
    page = open_page()
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=admin_live_server.base_url)
    _walk(page)
    page.click("#copy")
    poll(page, "() => document.querySelector('#copy span').textContent === 'הועתק'", "הכפתור מאשר")

    copied = page.evaluate("navigator.clipboard.readText()")
    lines = page.locator("#checks p").all_inner_texts()
    assert len(lines) == 3 and copied == " ".join(lines), copied


@pytest.mark.parametrize("path", ["/topic-doc", "/explore"])
def test_the_button_downloads_the_file(open_page, path):
    page = open_page(path)
    if path == "/topic-doc":
        _walk(page)
    with page.expect_download() as info:
        page.get_by_role("link", name="להורדת קובץ md").click()

    assert info.value.suggested_filename == METHOD_FILE.name
    assert Path(info.value.path()).read_bytes() == METHOD_FILE.read_bytes()
    assert page.evaluate("window.__csp") == [] and page.errors == []


@pytest.mark.parametrize("width", [390, 1280])
def test_every_button_and_link_has_a_name_for_a_screen_reader(open_page, width):
    """בטלפון הטקסט של "חזרה" מוסתר מהעין, והוא השם היחיד של הכפתור: החץ שלידו מוסתר מקורא מסך. ``display: none`` היה מוחק גם את השם."""
    page = open_page(width=width)
    trees = {}
    _walk(page, on_step=lambda step: trees.update({step: page.locator("body").aria_snapshot()}))

    nameless = {step: re.findall(r"^\s*- (?:button|link)(?![^\n]*\").*$", tree, flags=re.M) for step, tree in trees.items()}
    assert {step: found for step, found in nameless.items() if found} == {}
    assert all('- button "חזרה"' in tree for step, tree in trees.items() if step != "intro"), trees
    # בקרה: בטלפון המילה באמת לא נראית, ובמסך רחב כן
    assert (page.locator("#back span").bounding_box()["width"] <= 1) is (width == 390)


@pytest.mark.parametrize("width", [390, 1280])
def test_all_text_is_readable(open_page, width):
    """במצב בהיר בלבד: הבדיקה לא רואה רקע של SVG, ובמצב כהה היא מודדת את הטקסט שעל השלט הלבן מול הרקע הכהה שמאחוריו."""
    page = open_page(width=width)
    results = {}
    _walk(page, on_step=lambda step: results.update({step: page.evaluate(LOW_CONTRAST_JS, {"paper": False, "skip": []})}))

    assert min(r["checked"] for r in results.values()) >= 5, results
    assert {step: r["low"] for step, r in results.items() if r["low"]} == {}
