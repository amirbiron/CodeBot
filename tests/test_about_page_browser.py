"""עמוד האודות בדפדפן, מול האפליקציה האמיתית ותחת ה-CSP שלה (``_ABOUT_PAGE_CSP``).

מה שרק דפדפן רואה: שה-CSP לא חוסם דבר שהעמוד צריך, שהגופנים נטענים, שאין גלישה לרוחב, הניגודיות, התנועה בהדגמת הכיווניות, בסלוגן ובציור והמצב שלה בהפחתת תנועה, וההדפסה. מדולג כשאין Chromium (``chromium_executable`` ב-``tests/conftest.py``), ולכן אינו רץ ב-CI. הרקע: ``docs/webapp/about-page.rst``.
"""

from __future__ import annotations

from urllib.parse import urlsplit

import pytest

pytest.importorskip("playwright.sync_api")

from _browser_harness import poll  # noqa: E402 - ``wait_for_function`` נחסם ב-CSP של העמוד
from playwright.sync_api import sync_playwright  # noqa: E402

#: הפרות CSP נרשמות מהרגע הראשון של העמוד
_RECORD_VIOLATIONS = """
window.__csp = [];
document.addEventListener('securitypolicyviolation', (e) => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI));
"""

#: יחס הניגודיות (WCAG 2.x) של כל טקסט מול הרקע שמתחתיו, ומי שמתחת לסף שלו: 3 לטקסט גדול, 4.5 לשאר. ``paper`` — מול לבן, בלי הרקעים:
#: הדמיית ההדפסה של Chromium משאירה אותם ב-computed style, והמדפסת לא מדפיסה אותם
_LOW_CONTRAST = """(paper) => {
  const parse = (c) => { const m = c.match(/[\\d.]+/g).map(Number), k = c.startsWith('color(') ? 255 : 1; return [m[0] * k, m[1] * k, m[2] * k, m[3] ?? 1]; };
  const over = (f, b) => [0, 1, 2].map((i) => f[i] * f[3] + b[i] * (1 - f[3])).concat(1);
  const lum = (c) => { const [r, g, b] = c.map((x) => (x /= 255) <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const low = [];
  let checked = 0;
  document.querySelectorAll('body *').forEach((e) => {
    if (e.closest('script, style, svg') || !e.offsetParent || ![...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) return;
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

_STILL = "() => [...document.querySelectorAll('.bidi-line span')].every((s) => s.getAnimations().every((a) => a.playState === 'finished'))"
_LEFTS = "() => [...document.querySelectorAll('.bidi-line span')].map((s) => Math.round(s.getBoundingClientRect().left))"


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
def open_about(browser, admin_live_server):
    """פותח את העמוד כמבקר בלי סשן. בקשות לכל מארח אחר נקטעות (אחרי שה-CSP כבר בדק אותן), ונאספות ב-``page.external``."""
    contexts = []

    def _open(width: int, *, reduced: bool = True, broken: str | None = None):
        context = browser.new_context(viewport={"width": width, "height": 800}, locale="he-IL",
                                      reduced_motion="reduce" if reduced else "no-preference")
        contexts.append(context)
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
        page.add_init_script(_RECORD_VIOLATIONS)
        page.goto(f"{admin_live_server.base_url}/about", wait_until="load")
        page.evaluate("() => Promise.all([...document.fonts].map((f) => f.load().catch(() => null)))")
        return page

    yield _open
    for context in contexts:
        context.close()


def test_nothing_is_blocked_and_the_fonts_load(open_about):
    page = open_about(1280)

    assert page.evaluate("window.__csp") == []
    assert page.errors == []
    assert set(page.external) <= {"fonts.googleapis.com", "fonts.gstatic.com"}
    fonts = page.evaluate("() => [...document.fonts].map((f) => [f.family.replaceAll('\"', ''), f.status])")
    assert len(fonts) == 5 and all(status == "loaded" for _family, status in fonts), fonts
    # בקרה: אותה מדיניות חוסמת סקריפט inline, כלומר הרישום של ההפרות עובד
    page.evaluate("() => { const s = document.createElement('script'); s.textContent = 'window.__ran = 1'; document.body.append(s); }")
    page.wait_for_timeout(50)
    assert page.evaluate("window.__csp.length") == 1 and page.evaluate("window.__ran") is None


@pytest.mark.parametrize("width", [320, 390, 600, 768, 800, 1024, 1280, 1480])
def test_nothing_overflows_sideways(open_about, width):
    state = open_about(width).evaluate("""() => {
      const w = document.documentElement.clientWidth;
      const stage = document.querySelector('.bidi-stage').getBoundingClientRect(), line = document.querySelector('.bidi-line').getBoundingClientRect();
      return { overflow: document.documentElement.scrollWidth - w,
        outside: [...document.querySelectorAll('body *')].filter((e) => { const r = e.getBoundingClientRect(); return r.width && (r.left < -0.5 || r.right > w + 0.5); }).length,
        lineInStage: line.left >= stage.left && line.right <= stage.right,
        columns: getComputedStyle(document.querySelector('.answers')).gridTemplateColumns.split(' ').length,
        backLink: !!document.querySelector('.back-links a').offsetParent }; }""")

    assert state == {"overflow": 0, "outside": 0, "lineInStage": True, "columns": 2 if width >= 768 else 1, "backLink": True}


@pytest.mark.parametrize("media", ["screen", "print"])
def test_all_text_is_readable(open_about, media):
    """בהדפסה הדפדפן משמיט רקעים, ולכן טקסט בהיר על רקע כהה היה נעלם על הנייר."""
    page = open_about(1280)
    page.emulate_media(media=media)
    result = page.evaluate(_LOW_CONTRAST, media == "print")

    assert result["checked"] > 60, result
    assert result["low"] == []


def test_the_bidi_demo_plays_and_can_be_replayed(open_about):
    page = open_about(1280, reduced=False)
    line = page.locator(".bidi-line")
    assert line.get_attribute("dir") == "ltr"
    broken = page.evaluate(_LEFTS)

    line.scroll_into_view_if_needed()
    page.wait_for_selector('.bidi-line[dir="rtl"]')
    poll(page, _STILL, "המשפט הגיע למקום")
    fixed = page.evaluate(_LEFTS)
    assert broken == sorted(broken) and fixed == sorted(fixed, reverse=True), (broken, fixed)

    page.click('.bidi-switch button[data-dir="ltr"]')
    assert page.get_attribute('.bidi-switch button[data-dir="ltr"]', "aria-pressed") == "true"
    poll(page, _STILL, "המשפט הגיע למקום")
    assert page.evaluate(_LEFTS) == broken


def test_the_slogan_disconnects_once_when_it_is_reached(open_about):
    page = open_about(1280, reduced=False)
    share = "() => document.querySelector('.half-a').offsetWidth / document.querySelector('.wire').offsetWidth"
    assert page.get_attribute("#slogan", "class") == "slogan linked"
    assert page.evaluate(share) > 0.5

    page.locator("#slogan").scroll_into_view_if_needed()
    page.wait_for_selector("#slogan.play")
    poll(page, f"() => ({share})() < 0.5", "הכבל התנתק")


def test_with_reduced_motion_both_demos_show_their_final_state(open_about):
    page = open_about(1280)

    assert page.get_attribute(".bidi-line", "dir") == "rtl"
    assert page.get_attribute("#slogan", "class") == "slogan"
    assert page.evaluate("() => document.getAnimations().length") == 0


# ---------------------------------------------------------------------------
# הציור: עיגול שגדל לתמונה המלאה
# ---------------------------------------------------------------------------

ORIGINAL = "/static/images/about-amir.png"

#: מצב החלון: פתוח, איזה קובץ מוצג בו ובאיזה רוחב טבעי, ואיפה הפוקוס
_VIEWER = """() => {
  const v = document.getElementById('portrait-full'), img = v.querySelector('img');
  return { open: v.open, file: new URL(img.src).pathname, natural: img.naturalWidth, focusOnCircle: document.activeElement.id === 'portrait',
    circleShown: getComputedStyle(document.getElementById('portrait')).opacity === '1' };
}"""


def _original_size() -> tuple[int, int]:
    from pathlib import Path

    from PIL import Image

    with Image.open(Path(__file__).resolve().parents[1] / "webapp" / ORIGINAL.lstrip("/")) as image:
        return image.size


def test_the_original_drawing_loads_only_on_demand_and_is_shown_untouched(open_about):
    page = open_about(1280, reduced=False)
    page.mouse.move(5, 5)
    page.locator("#portrait").scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    assert ORIGINAL not in page.paths

    page.click("#portrait")
    poll(page, f"() => (({_VIEWER})()).file === '{ORIGINAL}'", "המקור מוצג")
    state = page.evaluate(_VIEWER)
    width, height = _original_size()
    assert state["open"] and state["natural"] == width
    # המידות שבתבנית וב-CSS הן של הקובץ: ציור שהוחלף באחר בגודל אחר נתפס כאן
    img = page.locator("#portrait-full img")
    assert (img.get_attribute("width"), img.get_attribute("height")) == (str(width), str(height))
    assert page.evaluate("window.__csp") == [] and page.errors == []


@pytest.mark.parametrize("width", [390, 1280])
def test_the_drawing_grows_out_of_the_circle_itself(open_about, width):
    """המצב הראשון של ההגדלה הוא מה שהעיגול מראה: הציור באותו מקום ובאותו גודל, והחלון העגול שלו הוא העיגול."""
    page = open_about(width, reduced=False)
    page.locator("#portrait").scroll_into_view_if_needed()
    gap = page.evaluate("""() => {
      const link = document.getElementById('portrait'), full = document.querySelector('#portrait-full img');
      link.click();
      const grow = full.getAnimations()[0];
      grow.pause();
      grow.currentTime = 0;
      const circle = link.getBoundingClientRect(), small = link.querySelector('img').getBoundingClientRect(), now = full.getBoundingClientRect();
      const scale = now.width / full.offsetWidth;
      const [top, right, bottom, left, round] = getComputedStyle(full).clipPath.match(/-?[\\d.]+(?=px)/g).map((n) => parseFloat(n) * scale);
      return { image: Math.max(Math.abs(now.left - small.left), Math.abs(now.top - small.top), Math.abs(now.width - small.width), Math.abs(now.height - small.height)),
        hole: Math.max(Math.abs(now.left + left - circle.left), Math.abs(now.top + top - circle.top), Math.abs(now.right - right - circle.right), Math.abs(now.bottom - bottom - circle.bottom)),
        round: Math.abs(round - circle.width / 2) };
    }""")
    assert all(px < 0.75 for px in gap.values()), gap


@pytest.mark.parametrize("how", ["image", "outside", "escape", "button"])
def test_the_drawing_closes_back_into_the_circle(open_about, how):
    page = open_about(1280, reduced=False)
    page.focus("#portrait")
    page.keyboard.press("Enter")
    poll(page, "() => document.querySelector('#portrait-full img').getAnimations().length === 0", "ההגדלה הסתיימה")
    assert page.evaluate(_VIEWER)["open"] and not page.evaluate(_VIEWER)["circleShown"]

    if how == "escape":
        page.keyboard.press("Escape")
    elif how == "outside":
        page.mouse.click(1200, 400)
    else:
        page.click("#portrait-full img" if how == "image" else ".portrait-close")
    # הסגירה היא תנועה חזרה, ולא היעלמות
    assert page.evaluate(_VIEWER)["open"]
    poll(page, "() => !document.getElementById('portrait-full').open", "החלון נסגר")
    poll(page, f"() => {{ const s = ({_VIEWER})(); return s.focusOnCircle && s.circleShown; }}", "העיגול חזר, עם הפוקוס")


def test_the_circle_is_back_in_the_same_frame_the_drawing_leaves(open_about):
    """פריים שבו גם העיגול וגם התמונה מוסתרים הוא הבהוב. נדגם בכל פריים של הסגירה."""
    page = open_about(1280, reduced=False)
    page.click("#portrait")
    poll(page, "() => document.querySelector('#portrait-full img').getAnimations().length === 0", "ההגדלה הסתיימה")
    frames = page.evaluate("""() => new Promise((done) => {
      const viewer = document.getElementById('portrait-full'), seen = { closing: 0, empty: 0, after: 0 };
      viewer.click();
      (function sample() {
        const circle = getComputedStyle(document.getElementById('portrait')).opacity === '1';
        if (viewer.open) seen.closing += 1; else seen.after += 1;
        if (!viewer.open && !circle) seen.empty += 1;
        return seen.after > 5 || seen.closing > 600 ? done(seen) : requestAnimationFrame(sample);
      })();
    })""")
    assert frames["closing"] > 3 and frames["after"] > 5, frames
    assert frames["empty"] == 0, frames


def test_a_click_in_the_middle_of_the_growth_turns_it_back(open_about):
    page = open_about(1280, reduced=False)
    page.evaluate("""() => { document.getElementById('portrait').click(); document.getElementById('portrait-full').click(); }""")
    poll(page, "() => !document.getElementById('portrait-full').open", "החלון נסגר")
    # ואפשר לפתוח שוב
    page.click("#portrait")
    assert page.evaluate(_VIEWER)["open"]


@pytest.mark.parametrize("then", ["stay", "close"])
def test_opening_again_before_the_close_event_arrives_starts_clean(open_about, then):
    """אירוע ``close`` נשלח אחרי הסגירה. פתיחה שהקדימה אותו לא מקבלת ממנו ניקוי, ולא נשארת עם תנועת הסגירה הקודמת.

    ה-``MutationObserver`` רץ מיד כשהחלון נסגר, לפני האירוע, ולכן התזמון קבוע ולא תלוי במהירות הלחיצה.
    """
    page = open_about(1280, reduced=False)
    page.click("#portrait")
    poll(page, "() => document.querySelector('#portrait-full img').getAnimations().length === 0", "ההגדלה הסתיימה")
    page.evaluate("""(then) => {
      const viewer = document.getElementById('portrait-full');
      window.__closeEvents = 0;
      viewer.addEventListener('close', () => { window.__closeEvents += 1; });
      new MutationObserver((_records, observer) => {
        if (viewer.open) return;
        observer.disconnect();
        window.__eventsBeforeReopening = window.__closeEvents;
        document.getElementById('portrait').click();
        if (then === 'close') viewer.click();
      }).observe(viewer, { attributes: true, attributeFilter: ['open'] });
      viewer.click();
    }""", then)
    poll(page, "() => window.__closeEvents > 0", "האירוע של הסגירה הראשונה הגיע")
    assert page.evaluate("window.__eventsBeforeReopening") == 0

    if then == "stay":
        poll(page, "() => document.querySelector('#portrait-full img').getAnimations().length === 0", "ההגדלה השנייה הסתיימה")
        state = page.evaluate(_VIEWER)
        assert state["open"] and not state["circleShown"]
        assert page.evaluate("() => { const i = document.querySelector('#portrait-full img'); return i.getBoundingClientRect().width === i.offsetWidth; }")
    else:
        poll(page, "() => !document.getElementById('portrait-full').open", "החלון נסגר")
        assert page.evaluate(_VIEWER)["circleShown"]


def test_without_the_original_the_small_version_stays_and_the_viewer_closes(open_about):
    page = open_about(1280, reduced=False, broken="about-amir.png")
    page.click("#portrait")
    poll(page, "() => document.querySelector('#portrait-full img').getAnimations().length === 0", "ההגדלה הסתיימה")
    state = page.evaluate(_VIEWER)
    assert ORIGINAL in page.paths
    assert state["file"].endswith("about-amir-640.webp") and state["natural"] == 640

    page.keyboard.press("Escape")
    poll(page, "() => !document.getElementById('portrait-full').open", "החלון נסגר")


def test_with_reduced_motion_the_drawing_opens_and_closes_without_animation(open_about):
    page = open_about(1280)
    page.click("#portrait")
    assert page.evaluate(_VIEWER)["open"] and page.evaluate("() => document.getAnimations().length") == 0

    page.click(".portrait-close")
    state = page.evaluate(_VIEWER)
    assert not state["open"] and state["focusOnCircle"] and state["circleShown"]


@pytest.mark.parametrize("size", [(320, 640), (800, 1280), (1280, 800)])
def test_the_full_drawing_fits_the_screen(open_about, size):
    page = open_about(size[0])
    page.set_viewport_size({"width": size[0], "height": size[1]})
    page.click("#portrait")
    box = page.locator("#portrait-full img").bounding_box()

    assert box["x"] >= 0 and box["y"] >= 0, box
    assert box["x"] + box["width"] <= size[0] and box["y"] + box["height"] <= size[1], box


def test_the_shared_footer_is_visible_under_the_public_editor(browser, admin_live_server):
    """הפוטר בעורך הציבורי נמצא מתחת לטקסט של העמוד, ונראה בלי לפתוח את הבלוק המתקפל שבו (הפרטים של ה-RTL)."""
    context = browser.new_context(viewport={"width": 1280, "height": 800}, locale="he-IL")
    try:
        page = context.new_page()
        page.route("**/*", lambda r: r.continue_() if urlsplit(r.request.url).hostname == "127.0.0.1" else r.abort())
        page.goto(f"{admin_live_server.base_url}/markdown-editor", wait_until="domcontentloaded")
        link = page.locator(".legal-footer a", has_text="אודות CodeKeeper")
        link.scroll_into_view_if_needed()
        assert link.is_visible() and not page.evaluate("document.querySelector('.md-editor-page__about details').open")
        link.click()
        page.wait_for_url("**/about")
        assert page.locator("h1").inner_text().split() == ["אודות", "CodeKeeper"]
    finally:
        context.close()
