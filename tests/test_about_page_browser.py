"""עמוד האודות בדפדפן, מול האפליקציה האמיתית ותחת ה-CSP שלה (``_ABOUT_PAGE_CSP``).

מה שרק דפדפן רואה: שה-CSP לא חוסם דבר שהעמוד צריך, שהגופנים נטענים, שאין גלישה לרוחב, הניגודיות, שתי התנועות והמצב שלהן בהפחתת תנועה, וההדפסה. מדולג כשאין Chromium (``chromium_executable`` ב-``tests/conftest.py``), ולכן אינו רץ ב-CI. הרקע: ``docs/webapp/about-page.rst``.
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

    def _open(width: int, *, reduced: bool = True):
        context = browser.new_context(viewport={"width": width, "height": 800}, locale="he-IL",
                                      reduced_motion="reduce" if reduced else "no-preference")
        contexts.append(context)
        page = context.new_page()
        page.external, page.errors = [], []

        def route(r):
            if urlsplit(r.request.url).hostname == "127.0.0.1":
                return r.continue_()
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


def test_the_shared_footer_is_visible_under_the_public_editor(browser, admin_live_server):
    """הפוטר בעורך הציבורי נמצא מתחת לבלוק המתקפל, ונראה גם כשהוא סגור."""
    context = browser.new_context(viewport={"width": 1280, "height": 800}, locale="he-IL")
    try:
        page = context.new_page()
        page.route("**/*", lambda r: r.continue_() if urlsplit(r.request.url).hostname == "127.0.0.1" else r.abort())
        page.goto(f"{admin_live_server.base_url}/markdown-editor", wait_until="domcontentloaded")
        link = page.locator(".legal-footer a", has_text="אודות CodeKeeper")
        link.scroll_into_view_if_needed()
        assert link.is_visible() and not page.evaluate("document.querySelector('details.md-editor-page__about').open")
        link.click()
        page.wait_for_url("**/about")
        assert page.locator("h1").inner_text().split() == ["אודות", "CodeKeeper"]
    finally:
        context.close()
