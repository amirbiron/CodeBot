"""ההודעות בסיכום השחזור בעמוד ההגדרות — נמדד בדפדפן אמיתי, דרך זרימת השחזור כמו שהמשתמש עובר אותה.

עד דצמבר 2026 הסיכום הציג רק "N שגיאות (ראה console)", ומטאבלט אין console — כלומר כל פתק, קובץ או אוסף
שלא חזר, והסיבה, לא היו גלויים למשתמש. עכשיו הן רשימה שנפתחת במקום (``buildRestoreMessages`` /
``toggleRestoreMessages`` ב-``webapp/templates/settings.html``, ``expand-card`` של finesse).

**הזרימה אמיתית, והשרת מדומה:** הטסט בוחר קובץ ב-``#restore-file-input``, מאשר את חלון ה-``confirm``, ושתי
הבקשות של העמוד (``/api/backup/restore-async`` ו-``/api/backup/restore-progress/<id>``) נענות מ-``page.route``
בצורה ש-``webapp/backup_api.py`` מחזיר. כך נבדק בדיוק הקוד שרץ אחרי שחזור, ולא פונקציה שנקראת ישירות.

הטסט מדולג בשקט כשאין Chromium.
"""

from __future__ import annotations

import json
from io import BytesIO

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")
Image = pytest.importorskip("PIL.Image")

from playwright.sync_api import sync_playwright  # noqa: E402

from _browser_harness import poll  # noqa: E402

LONG_NAME = "קובץ-" + "א" * 160 + ".md"
MESSAGES = [
    "הפתק 'שם' שוחזר בלי השם: השם תפוס בלוח 'לוח' (או שלא ניתן היה לבדוק)",
    f"דילגתי על פתקית: הקובץ לא נמצא ({LONG_NAME})",
    '<img src=x onerror="window.__restoreXss=1">',
]


@pytest.fixture(scope="module")
def browser(chromium_executable):
    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch(executable_path=chromium_executable) if chromium_executable else pw.chromium.launch()
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"אין Chromium זמין: {exc}")
        with b:
            yield b


def _restored_page(browser, server, *, width=1280, theme=None, messages=MESSAGES):
    """עמוד ההגדרות אחרי שחזור שהסתיים עם ``messages`` — דרך הכפתור, החלון והפולינג של העמוד עצמו."""
    context = browser.new_context(viewport={"width": width, "height": 900})
    context.add_cookies([{"name": "session", "value": server.session_cookie, "domain": "127.0.0.1", "path": "/"}])
    page = context.new_page()
    uncaught: list[str] = []
    page.on("pageerror", lambda exc: uncaught.append(str(exc)))
    page.on("dialog", lambda dialog: dialog.accept())
    result = {"ok": True, "restored": {"sticky_notes": 3, "note_threads": 2}, "errors": list(messages)}
    page.route("**/api/backup/restore-async", lambda route: route.fulfill(
        status=200, content_type="application/json", body=json.dumps({"ok": True, "restore_id": "r1"})))
    page.route("**/api/backup/restore-progress/r1", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({"ok": True, "status": "done", "progress": 100, "step": "", "result": result}, ensure_ascii=False)))
    response = page.goto(f"{server.base_url}/settings", wait_until="load")
    assert response is not None and response.status == 200
    if theme:
        page.evaluate("t => document.documentElement.setAttribute('data-theme', t)", theme)
    page.set_input_files("#restore-file-input", files=[{"name": "b.zip", "mimeType": "application/zip", "buffer": b"PK"}])
    poll(page, "() => !!document.querySelector('#restore-status [data-testid=restore-messages]')"
               " || document.getElementById('restore-status').innerText",
         "סיכום השחזור עם ההודעות")
    return context, page, uncaught


def _state(page):
    return page.evaluate("""() => {
        const box = document.querySelector('[data-testid=restore-messages]');
        const toggle = box.querySelector('button');
        const list = box.querySelector('ul');
        return {
            expanded: toggle.getAttribute('aria-expanded'),
            listShown: !list.hidden && list.getBoundingClientRect().height > 0,
            label: toggle.innerText.trim(),
            rows: Array.from(list.children).map(li => li.textContent),
        };
    }""")


def test_the_summary_shows_the_threads_line_and_a_closed_messages_list(browser, admin_live_server):
    context, page, uncaught = _restored_page(browser, admin_live_server)
    try:
        summary = page.inner_text("#restore-status")
        assert "שרשורי תגובות: 2" in summary
        assert "console" not in summary
        state = _state(page)
        assert state["expanded"] == "false" and state["listShown"] is False
        assert state["label"] == "3 הודעות על השחזור"
        assert uncaught == []
    finally:
        context.close()


def test_the_toggle_opens_and_closes_the_list(browser, admin_live_server):
    context, page, uncaught = _restored_page(browser, admin_live_server)
    try:
        page.click("[data-testid=restore-messages] button")
        state = _state(page)
        assert state["expanded"] == "true" and state["listShown"] is True
        assert state["rows"] == MESSAGES
        # החץ מגיע ל-180° בסוף הסיבוב — הכלל של ה-CSS, ש-``rotateFrom`` מנפיש אליו.
        poll(page, """() => {
            const m = new DOMMatrixReadOnly(getComputedStyle(document.querySelector('.restore-messages-chevron')).transform);
            return Math.round(Math.atan2(m.b, m.a) * 180 / Math.PI) === 180
                || getComputedStyle(document.querySelector('.restore-messages-chevron')).transform;
        }""", "החץ מסתובב ל-180°")
        page.click("[data-testid=restore-messages] button")
        state = _state(page)
        assert state["expanded"] == "false" and state["listShown"] is False
        assert uncaught == []
    finally:
        context.close()


def test_a_message_is_shown_as_text_and_never_as_html(browser, admin_live_server):
    context, page, _uncaught = _restored_page(browser, admin_live_server)
    try:
        page.click("[data-testid=restore-messages] button")
        assert page.evaluate("() => document.querySelectorAll('[data-testid=restore-messages] img').length") == 0
        assert page.evaluate("() => window.__restoreXss") is None
        assert _state(page)["rows"][2] == MESSAGES[2]
    finally:
        context.close()


def test_a_long_unbroken_name_wraps_on_a_phone(browser, admin_live_server):
    context, page, _uncaught = _restored_page(browser, admin_live_server, width=390)
    try:
        page.click("[data-testid=restore-messages] button")
        sizes = page.evaluate("""() => {
            const row = document.querySelectorAll('[data-testid=restore-messages] li')[1];
            return {rowScroll: row.scrollWidth, rowClient: row.clientWidth,
                    pageScroll: document.documentElement.scrollWidth, pageClient: document.documentElement.clientWidth};
        }""")
        assert sizes["rowScroll"] <= sizes["rowClient"], sizes
        assert sizes["pageScroll"] <= sizes["pageClient"], sizes
    finally:
        context.close()


def _luminance(rgb):
    def channel(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("theme", ["rose-pine-dawn", "dark", "high-contrast"])
def test_the_messages_are_readable_in_light_and_dark_themes(browser, admin_live_server, theme):
    """WCAG 4.5:1 בין צבע הטקסט לרקע **שמצויר** מאחורי השורה — נדגם מצילום, כי הרקע שקוף-למחצה מעל רקע העמוד.

    ``rose-pine-dawn`` הוא המקרה שבגללו הטקסט ב-``--text-primary`` ולא ב-``--warning``, ו-``high-contrast`` הוא
    הערכה שבה ``docs/webapp/theming_and_css.rst`` דורש 4.5:1. **``classic`` אינו כאן בכוונה:** נמדד 2.66:1 לשורה,
    ו-2.84:1 לתווית "עדכן קבצים קיימים" שבאותו כרטיס (13.12.2026) — זו הניגודיות של הטקסט הלבן של הערכה על הרקע
    הסגול שלה, בכל העמוד, ולא בחירה של הרכיב הזה.
    """
    context, page, _uncaught = _restored_page(browser, admin_live_server, theme=theme)
    try:
        page.click("[data-testid=restore-messages] button")
        page.wait_for_timeout(700)  # סוף האנימציה — הצילום אינו תופס שורה באמצע הדהייה
        row = page.locator("[data-testid=restore-messages] li").first
        text_rgb = page.evaluate("""el => {
            const c = getComputedStyle(el).color.match(/[\\d.]+/g).map(Number);
            return c.slice(0, 3);
        }""", row.element_handle())
        shot = Image.open(BytesIO(row.screenshot())).convert("RGB")
        background = max(shot.getcolors(shot.width * shot.height), key=lambda pair: pair[0])[1]
        ratio = _contrast(text_rgb, background)
        assert ratio >= 4.5, f"{theme}: {ratio:.2f}:1 (טקסט {text_rgb}, רקע {background})"
    finally:
        context.close()
