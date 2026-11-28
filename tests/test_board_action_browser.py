"""``board-action`` בעמוד חיפוש הפתקים, בכרומיום מול הוובאפ האמיתי: "חפש" ו"ללוחות" נראים כמו שאר
הפעולות בעמודי הלוחות, בכל ערכה, ו"חפש" בגודל של השדה שלידו.

**למה דפדפן.** השאלה כאן היא מי מנצח במפל, ורק דפדפן עונה עליה: ``dark-mode.css`` ו-
``high-contrast.css`` נטענים אחרי ``note-boards.css`` וצובעים כל ``a`` וכל ``button``. השרת רואה רק
שהתגית קיימת — ``test_every_board_page_loads_note_boards_css_once`` ב-``tests/test_note_boards_ui.py``.

**עמוד החיפוש**, כי בו קישור וכפתור של ``board-action`` עומדים זה ליד זה בלי מסד ובלי API, ולכן
הקישור נמדד מול הכפתור, ולא מול ערכים שמוקלדים כאן. התיקון של הקישור (``a.board-action`` ב-
``note-boards.css``) חל באותה מידה על הקישורים של ``board-action`` בעמודי הלוחות האחרים.

מדולג כשאין Chromium (וב-CI אין: ראו ``docs/testing.rst``).
"""

from __future__ import annotations

import contextlib
from urllib.parse import urlsplit

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import sync_playwright  # noqa: E402

DESKTOP = {"width": 1280, "height": 800}
PHONE = {"width": 390, "height": 844}

SUBMIT = "#noteSearchSubmit"
LINK = ".notes-search-header a.board-action"
FIELD = "#noteSearchInput"

#: מה שהמשתמש רואה באלמנט: צבע, רקע, גבול, פינות, קו ושקיפות.
LOOK_JS = """(sel) => { const cs = getComputedStyle(document.querySelector(sel)); return {
  color: cs.color, background: cs.backgroundColor,
  border: [cs.borderTopWidth, cs.borderTopStyle, cs.borderTopColor].join(' '),
  radius: cs.borderTopLeftRadius, decoration: cs.textDecorationLine, opacity: cs.opacity}; }"""

#: הצבע שהערכה נותנת לקישור רגיל — קישור בדיקה שנוסף לאותה כותרת ומוסר מיד.
PLAIN_LINK_COLOR_JS = """() => {
  const probe = document.createElement('a'); probe.href = '#'; probe.textContent = 'x';
  document.querySelector('.notes-search-header').appendChild(probe);
  const color = getComputedStyle(probe).color; probe.remove(); return color; }"""

#: המלבן ומידות הטקסט של אלמנט.
BOX_JS = """(sel) => { const el = document.querySelector(sel); const r = el.getBoundingClientRect();
  return {top: r.top, bottom: r.bottom, height: r.height, width: r.width, fontSize: getComputedStyle(el).fontSize}; }"""

#: ``dark-mode.css`` מגדיר ``transition`` על הצבעים בערכות הכהות, ומדידה מיד אחרי החלפת ערכה תופסת
#: גוון באמצע המעבר (נמדד: הבדל של גוון אחד ב-RGB). כאן נבדק הערך הסופי, ולכן המעברים כבויים.
NO_TRANSITIONS = "*, *::before, *::after { transition: none !important; animation: none !important; }"


@contextlib.contextmanager
def search_page(server, executable, viewport):
    """עמוד החיפוש האמיתי, כאדמין של ``admin_live_server``. בקשות לכל מארח אחר נקטעות (גופנים
    ואייקונים מ-CDN), כמו ב-``open_admin_page`` של ``tests/_browser_harness.py``."""
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(executable_path=executable)
        except Exception as exc:  # pragma: no cover - תלוי בסביבה
            pytest.skip(f"אין Chromium זמין: {exc}")
        try:
            context = browser.new_context(viewport=viewport, locale="he-IL")
            context.add_cookies([{"name": "session", "value": server.session_cookie,
                                  "domain": "127.0.0.1", "path": "/"}])
            page = context.new_page()
            page.route("**/*", lambda route: route.abort()
                       if urlsplit(route.request.url).hostname != "127.0.0.1" else route.continue_())
            page.goto(f"{server.base_url}/notes/search", wait_until="load")
            page.add_style_tag(content=NO_TRANSITIONS)
            yield page
        finally:
            browser.close()


def _builtin_themes() -> list[str]:
    """הערכות המובנות, מ-``ALLOWED_UI_THEMES`` — בלי ``custom``, שהצבעים שלו תלויים במשתמש."""
    from webapp.app import ALLOWED_UI_THEMES

    return sorted(ALLOWED_UI_THEMES - {"custom"})


def test_the_boards_link_looks_like_the_search_button_in_every_theme(admin_live_server, chromium_executable):
    """"ללוחות" (קישור) ו"חפש" (כפתור) נושאים שניהם ``board-action``, ונראים אותו דבר: אותו רקע, גבול
    ופינות, ובלי קו מתחת לקישור — וכך גם בריחוף. הטקסט של הקישור בצבע של הכפתור, ולא בצבע של קישור.

    **חריג אחד, מכוון: ניגודיות גבוהה.** שם כל קישור צהוב ועם קו (``high-contrast.css``, ב-
    ``!important``), וזה נשאר: זה קישור. מה שנבדק שם הוא שהרקע והגבול הם של כפתור בערכה, ולכן הצהוב
    על שחור — ושהצבע הוא באמת הצבע שהערכה נותנת לקישור, לפי קישור רגיל שנוסף לעמוד.

    **שני דברים שנפלו כאן לפני התיקון:** בלי ``note-boards.css`` בעמוד, הכפתור היה בעיצוב של הדפדפן
    והקישור כחול עם קו; ועם הקובץ, ``[data-theme="dark"] a`` (ו-dim, ‏nebula) צבע את הקישור בצבע של
    קישור, והרקע של הקישור בניגודיות גבוהה נשאר בהיר, כך שהצהוב עליו כמעט לא נראה.
    """
    with search_page(admin_live_server, chromium_executable, DESKTOP) as page:
        for theme in _builtin_themes():
            page.evaluate("(t) => document.documentElement.setAttribute('data-theme', t)", theme)
            page.mouse.move(0, 0)
            button, link = page.evaluate(LOOK_JS, SUBMIT), page.evaluate(LOOK_JS, LINK)
            page.hover(SUBMIT)
            button_hover = page.evaluate(LOOK_JS, SUBMIT)
            page.hover(LINK)
            link_hover = page.evaluate(LOOK_JS, LINK)

            for key in ("background", "border", "radius", "opacity"):
                assert link[key] == button[key], (theme, key, link, button)
                assert link_hover[key] == button_hover[key], (theme, "hover", key, link_hover, button_hover)
            if theme == "high-contrast":
                page.mouse.move(0, 0)
                assert link["color"] == page.evaluate(PLAIN_LINK_COLOR_JS) != link["background"], (theme, link)
            else:
                assert link["color"] == button["color"], (theme, link, button)
                assert link_hover["color"] == button["color"], (theme, "hover", link_hover, button)
                assert link["decoration"] == link_hover["decoration"] == "none", (theme, link, link_hover)


def test_the_search_button_takes_the_size_of_the_field(admin_live_server, chromium_executable):
    """"חפש" ליד השדה: באותו גובה ובאותו גודל טקסט. ``.board-action`` לבדו נכתב לפעולות קטנות
    בכרטיסים, ולידו השדה הכפתור יצא נמוך בהרבה ובטקסט קטן יותר.

    **ובטלפון** הכפתור יורד לשורה משלו, ברוחב השדה ומתחתיו, בלי גלילה לרוחב — השורה המשותפת
    ממשיכה לעבוד גם כשהיא נשברת.
    """
    with search_page(admin_live_server, chromium_executable, DESKTOP) as page:
        button, field = page.evaluate(BOX_JS, SUBMIT), page.evaluate(BOX_JS, FIELD)
        assert abs(button["height"] - field["height"]) < 0.5, (button, field)
        assert abs(button["top"] - field["top"]) < 0.5, (button, field)
        assert button["fontSize"] == field["fontSize"], (button, field)

    with search_page(admin_live_server, chromium_executable, PHONE) as page:
        button, field = page.evaluate(BOX_JS, SUBMIT), page.evaluate(BOX_JS, FIELD)
        assert abs(button["width"] - field["width"]) < 0.5, (button, field)
        assert button["top"] >= field["bottom"], (button, field)
        assert button["fontSize"] == field["fontSize"], (button, field)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "בלי גלילה לרוחב"
