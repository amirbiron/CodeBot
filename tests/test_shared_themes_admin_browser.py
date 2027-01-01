"""הכרטיס "ניהול ערכות ציבוריות (אדמין)" בהגדרות: מתחת לשם של כל ערכה מופיע המזהה שלה.

**למה דפדפן.** הרשימה נבנית ב-JavaScript אינליין ב-``settings.html`` מתוך ``/api/themes/list``, והתקלה הייתה בין השניים:
הכרטיס קרא שדה שהתשובה אינה מחזירה, ולכן המקום נשאר ריק בלי שום שגיאה. בדיקה של ה-API לבדו, או של ה-HTML שהשרת מחזיר,
לא רואה את זה. מדולג כשאין Chromium או כשאין מונגו.
"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import sync_playwright  # noqa: E402

THEMES = {"ocean_mist": "ערפל ים", "paper_light": "נייר בהיר"}


@pytest.fixture
def settings_page(wired_mongo, admin_live_server, chromium_executable):
    db = wired_mongo.get_db()
    db.shared_themes.insert_many([
        {"_id": slug, "name": name, "is_active": True, "colors": {"--primary": "#667eea"}}
        for slug, name in THEMES.items()
    ])
    with sync_playwright() as pw:
        try:
            browser = (
                pw.chromium.launch(executable_path=chromium_executable)
                if chromium_executable
                else pw.chromium.launch()
            )
        except Exception as exc:  # pragma: no cover - כשל חולף בהרמה, אחרי שהשער אמר שיש דפדפן
            pytest.skip(f"אין Chromium זמין: {exc}")
        with browser, browser.new_context(viewport={"width": 1280, "height": 900}) as context:
            context.add_cookies([{
                "name": "session", "value": admin_live_server.session_cookie,
                "domain": "127.0.0.1", "path": "/",
            }])
            page = context.new_page()
            page.goto(f"{admin_live_server.base_url}/settings", wait_until="domcontentloaded")
            page.wait_for_selector("#sharedThemesAdminList .admin-shared-theme-item", timeout=15000)
            yield page


def test_every_public_theme_shows_its_id_under_its_name(settings_page):
    shown = settings_page.evaluate(
        "() => Object.fromEntries("
        "Array.from(document.querySelectorAll('#sharedThemesAdminList .admin-shared-theme-item'),"
        " (row) => [row.querySelector('code').innerText.trim(), row.querySelector('strong').innerText.trim()]))")
    assert shown == THEMES
