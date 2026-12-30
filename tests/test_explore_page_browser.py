"""עמוד הנחיתה בדפדפן, מול האפליקציה האמיתית ותחת ה-CSP שלה (``_STANDALONE_PAGE_CSP``).

מה שרק דפדפן רואה: שה-CSP לא חוסם דבר שהעמוד צריך, שאין גלילה לרוחב, הכותרת שמתפוררת והשכבות שנשמרות בין ביקורים, הפחתת תנועה, הצד של ה-💫, הרווחים בפוטר והניגודיות. מדולג כשאין Chromium (``chromium_executable`` ב-``tests/conftest.py``), ולכן אינו רץ ב-CI. הרקע: ``docs/webapp/explore-page.rst``.

הגופנים מ-Google Fonts לא נטענים כאן (``open_visitor_page``), והטקסט בגופן החלופי — כמו אצל מבקר שהם נחסמו אצלו.
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip("playwright.sync_api")

from _browser_harness import (  # noqa: E402 - ``poll``, כי ``wait_for_function`` נחסם ב-CSP של העמוד
    CHAR_RECT_JS,
    LOW_CONTRAST_JS,
    open_visitor_page,
    poll,
)
from playwright.sync_api import sync_playwright  # noqa: E402

#: הדפדפן חוסם כל גישה לאחסון, כמו ב-Chrome כשחוסמים את כל ה-cookies
_BLOCKED_STORAGE = (
    "Object.defineProperty(window, 'localStorage', { get() { throw new DOMException('denied', 'SecurityError'); } });"
)

#: הכותרת, השכבות בבקבוק (תווית לכל שכבה), הכפתור, ומה כתוב ליד הבקבוק שבסוף העמוד
_STATE = """() => ({
  title: document.getElementById('gone').textContent,
  layers: document.querySelectorAll('#jar .tag').length,
  busy: document.getElementById('end').disabled,
  keep: document.getElementById('keep').textContent,
})"""

PROMISE = "וכל השכבות יחכו לכם כאן"

#: הגופן של הכותרת מגיע רק כשקוראים ל-``window.__fontArrived()``, כמו ברשת איטית
_SLOW_FONT = (
    "FontFaceSet.prototype.load = () => new Promise((resolve) => { window.__fontArrived = () => resolve([]); });"
)


def _stored(state) -> str:
    """סקריפט ששם ``state`` באחסון לפני שהעמוד עולה, במפתח ``KEY`` של ``explore.js``."""
    return f"localStorage.setItem('ck-sand-v1', JSON.stringify({json.dumps(state)}));"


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
def open_explore(browser, admin_live_server):
    """פותח את העמוד כמבקר בלי סשן, ומחכה שהחול יצויר."""
    contexts = []

    def _open(width: int, *, reduced: bool = True, init: str = "", ready: bool = True):
        page = open_visitor_page(
            browser, f"{admin_live_server.base_url}/explore", width=width, reduced=reduced, init=init
        )
        contexts.append(page.context)
        if ready:
            page.wait_for_selector("#gone.sandy")
        return page

    yield _open
    for context in contexts:
        context.close()


def test_nothing_is_blocked_and_nothing_breaks(open_explore):
    page = open_explore(1280)

    assert page.evaluate("window.__csp") == []
    assert page.errors == []
    assert set(page.external) == {"fonts.googleapis.com"}
    # הסקריפט כותב מאפייני ``style`` ב-HTML שהוא בונה, והמדיניות מתירה אותם: הבקבוקים במדף בצורות שונות
    shapes = page.evaluate(
        "() => [...document.querySelectorAll('.shelf .flask')].map((f) => getComputedStyle(f).aspectRatio)"
    )
    assert len(shapes) == 4 and len(set(shapes)) == 4, shapes
    # בקרה: אותה מדיניות חוסמת סקריפט inline, כלומר הרישום של ההפרות עובד
    page.evaluate(
        "() => { const s = document.createElement('script'); s.textContent = 'window.__ran = 1'; document.body.append(s); }"
    )
    page.wait_for_timeout(50)
    assert page.evaluate("window.__csp.length") == 1 and page.evaluate("window.__ran") is None


@pytest.mark.parametrize("width", [320, 390, 600, 768, 820, 1024, 1280, 1480])
def test_nothing_scrolls_sideways(open_explore, width):
    """העמוד חותך את מה שיוצא לצדדים (``overflow-x: clip``), ולכן נבדק גם שאין טקסט, כפתור או קישור שנחתך. החותמת "הוחלט בלעדיך" בולטת החוצה בכוונה."""
    state = open_explore(width).evaluate(
        """() => {
      const w = document.documentElement.clientWidth;
      scrollTo(200, 0); scrollTo(-200, 0);
      const outside = [...document.querySelectorAll('a, button, h1 span, h2, h3, p, dt, dd, li, strong, .tag')].filter((e) => !e.matches('.stamp'))
        .filter((e) => { const r = e.getBoundingClientRect(); return r.width && (r.left < -0.5 || r.right > w + 0.5); });
      return { scrolled: scrollX, overflow: document.documentElement.scrollWidth - w, outside: outside.map((e) => e.textContent.trim().slice(0, 30)) }; }"""
    )

    assert state == {"scrolled": 0, "overflow": 0, "outside": []}


def test_the_headline_crumbles_on_its_own_and_the_layer_waits_for_the_next_visit(open_explore):
    page = open_explore(1280, reduced=False)
    first = page.evaluate(_STATE)
    assert first["title"] == "הסשן נגמר." and first["layers"] == 3, first

    poll(
        page,
        f"() => {{ const s = ({_STATE})(); return s.title === 'סשן חדש.' && !s.busy ? true : s; }}",
        "הכותרת התפוררה והסשן הסתיים",
    )
    done = page.evaluate(_STATE)
    assert done["layers"] == 4 and PROMISE in done["keep"], done

    page.reload(wait_until="load")
    page.wait_for_selector("#gone.sandy")
    back = page.evaluate(_STATE)
    assert back["title"] == "סשן חדש." and back["layers"] == 4 and PROMISE in back["keep"], back
    # מי שחוזר לא מקבל עוד שכבה בלי שלחץ
    page.wait_for_timeout(2500)
    assert page.evaluate(_STATE) == back
    assert page.errors == []


def test_with_reduced_motion_nothing_crumbles_until_the_button_adds_the_layer_at_once(open_explore):
    page = open_explore(1280)
    first = page.evaluate(_STATE)
    page.wait_for_timeout(2500)
    assert page.evaluate(_STATE) == first and first["layers"] == 3, first

    # הלחיצה והקריאה באותו צעד: השכבה כבר שם כשהלחיצה חוזרת
    after = page.evaluate(f"() => {{ document.getElementById('end').click(); return ({_STATE})(); }}")
    assert after["layers"] == 4 and after["title"] == "סשן חדש." and not after["busy"], after


def test_without_storage_the_page_works_and_does_not_promise_to_remember(open_explore):
    page = open_explore(1280, init=_BLOCKED_STORAGE)
    page.click("#end")
    state = page.evaluate(_STATE)

    assert page.errors == []
    assert state["layers"] == 4 and "נוספה לו שכבה אחת" in state["keep"], state
    assert PROMISE not in state["keep"], state


def test_a_click_before_the_page_is_ready_does_nothing_and_the_button_works_after(open_explore):
    page = open_explore(1280, init=_SLOW_FONT, ready=False)
    assert page.evaluate("() => { const end = document.getElementById('end'); end.click(); return end.disabled; }")
    assert page.errors == []

    page.evaluate("window.__fontArrived()")
    page.wait_for_selector("#gone.sandy")
    page.click("#end")
    assert page.evaluate(_STATE)["layers"] == 4 and page.errors == []


#: שלוש שכבות שממלאות את הבקבוק
_FULL = {"layers": [{"f": f, "s": 5 + f, "n": 0.3} for f in (0, 1, 2)], "mine": 3, "turn": 3}


@pytest.mark.parametrize(
    ("before", "after"),
    [
        pytest.param(
            None, {"title": "סשן חדש.", "button": "לסיים גם את הסשן הזה", "layers": 4, "mine": 1}, id="ending"
        ),
        pytest.param(_FULL, {"title": "סשן חדש.", "button": "לסיים את הסשן", "layers": 0, "mine": 0}, id="new bottle"),
    ],
)
def test_turning_the_screen_in_the_middle_does_not_lose_the_click(open_explore, before, after):
    """סיבוב של טאבלט באמצע התנועה: מה שהלחיצה ביקשה נשמר, והעמוד נפרס מחדש."""
    page = open_explore(1280, reduced=False, init=_stored(before) if before else "")
    page.evaluate("document.getElementById('end').click()")
    assert page.evaluate(_STATE)["busy"]
    page.set_viewport_size({"width": 800, "height": 1280})

    poll(page, f"() => !({_STATE})().busy", "הכפתור חזר")
    state = page.evaluate(
        f"""() => {{ const s = ({_STATE})(), saved = JSON.parse(localStorage.getItem('ck-sand-v1'));
          return {{ title: s.title, button: document.getElementById('end').textContent, layers: s.layers, mine: saved && saved.mine,
            saved: saved && saved.layers.length, shift: document.getElementById('jar').style.transform }}; }}"""
    )
    assert state == {**after, "saved": after["layers"], "shift": ""}
    assert page.errors == []


@pytest.mark.parametrize(
    "state",
    [
        pytest.param({"layers": [{"f": "toString", "s": 1, "n": 0.1}], "mine": 1, "turn": 1}, id="inherited name"),
        pytest.param({"layers": [{"f": 0, "s": "1", "n": "0.1"}], "mine": 1, "turn": 1}, id="text numbers"),
        pytest.param({"layers": [{"f": 0, "s": 1, "n": 0.1}], "mine": 1, "turn": -1}, id="negative turn"),
        pytest.param({"layers": [None], "mine": 1, "turn": 1}, id="missing layer"),
    ],
)
def test_a_broken_saved_state_is_ignored(open_explore, state):
    """שמירה פגומה מתנהגת כמו ביקור ראשון, ולא מפילה את העמוד. והאחסון עצמו עובד, ולכן ההבטחה לזכור נשארת."""
    page = open_explore(1280, init=_stored(state))
    first = page.evaluate(_STATE)
    assert first["title"] == "הסשן נגמר." and first["layers"] == 3, first

    page.click("#end")
    assert PROMISE in page.evaluate(_STATE)["keep"] and page.errors == []


@pytest.mark.parametrize("reduced", [True, False])
def test_the_stamp_goes_away_when_it_is_pressed(open_explore, reduced):
    page = open_explore(1280, reduced=reduced)
    shown = "() => getComputedStyle(document.getElementById('stamp')).visibility"
    assert page.evaluate(shown) == "visible"

    after = page.evaluate(f"() => {{ document.getElementById('stamp').click(); return ({shown})(); }}")
    # בלי הפחתת תנועה החותמת נלחצת לעיני המבקר, ורק אז נעלמת
    assert after == ("hidden" if reduced else "visible")
    poll(page, f"() => ({shown})() === 'hidden'", "החותמת ירדה")


@pytest.mark.parametrize("width", [390, 1280])
def test_the_emoji_is_to_the_right_of_the_name(open_explore, width):
    """בלי ה-``<bdi dir="ltr">`` סביב שניהם האימוג'י קופץ לשמאל. והקישור בגודל של השם, ולא של שאר הקישורים בסרגל."""
    state = open_explore(width).evaluate(
        """() => {
      const link = document.querySelector('nav b a'), name = document.createRange();
      name.selectNode(link.querySelector('bdi').firstChild);
      return { gap: link.querySelector('span').getBoundingClientRect().left - name.getBoundingClientRect().left,
        same: getComputedStyle(link).font === getComputedStyle(link.parentElement).font }; }"""
    )

    assert state["gap"] > 50 and state["same"], state


def test_there_is_a_space_before_the_english_name_in_the_footer(open_explore):
    """ "הקוד ב-GitHub", ולא "הקודב-GitHub": ב-HTML הרווח תמיד שם, ומי שמוחק אותו הוא ``display: inline-flex`` על הקישור. לכן נמדד המרחק על המסך, מול הרווח שבין "ב-GitHub," ל"רישיון"."""
    gaps = open_explore(1280).evaluate(
        """() => {
      const link = [...document.querySelectorAll('footer a')].find((a) => a.textContent.startsWith('הקוד')), text = link.textContent;
      const box = (""" + CHAR_RECT_JS + """);
      const before = text.indexOf(' '), after = text.indexOf(' ', before + 1);
      return [before, after].map((i) => box(link, i - 1).left - box(link, i + 1).right); }"""
    )

    assert gaps[0] > 2 and abs(gaps[0] - gaps[1]) < 2, gaps


@pytest.mark.parametrize("width", [390, 1280])
def test_all_text_is_readable(open_explore, width):
    """בלי ``#gone``: הטקסט שלו שקוף בכוונה, והחול מצויר מעליו."""
    result = open_explore(width).evaluate(LOW_CONTRAST_JS, {"paper": False, "skip": ["#gone"]})

    assert result["checked"] > 60, result
    assert result["low"] == []
