"""המסלול שהמשתמש עובר בפועל: מהיסטוריה אל גרסה, ומשתי גרסאות אל דיף.

**למה דפדפן ולא ``test_client``.** שורות ההיסטוריה נבנות ב-JavaScript
מתוך תשובת ה-API, בתוך סקריפט אינליין ב-``view_file.html``. בדיקה שקוראת
את ה-HTML של התבנית רואה את **הקוד** ולא את **השורות**, ולכן היא עוברת
גם כשהקישור מפסיק להיווצר. בדיקת מוטציה הראתה את זה במפורש: החלפת
התנאי שבונה את הקישור ב-``false`` לא הפילה אף בדיקה אחרת.

זו גם הרצת המסלול המרכזי מקצה לקצה — פתיחת היסטוריה, מעבר לגרסה ישנה,
וסימון שתי גרסאות להשוואה.

**וגם הצבעים של החלון**, ושל "העבר לסל" שיושב על אותה קופסה: שניהם מהערכה, ולכן הם נמדדים בעמוד הקובץ עצמו, עם ערכה
שהשרת מגיש — הטקסט והרקע מגיעים משני מקומות שונים, ורק הדפדפן מחבר ביניהם.
"""

from __future__ import annotations

import pytest
from bson import ObjectId

pytest.importorskip("playwright")

from playwright.sync_api import sync_playwright  # noqa: E402

from _browser_harness import poll  # noqa: E402

#: ``admin_live_server`` בונה session למשתמש 1, ולכן הקבצים שלו.
USER_ID = 1
FILE_NAME = "history.py"


@pytest.fixture
def seeded(wired_mongo):
    db = wired_mongo.get_db()
    db.code_snippets.delete_many({})
    db.large_files.delete_many({})
    ids = {}
    for version in (1, 2, 3):
        oid = ObjectId()
        db.code_snippets.insert_one({
            "_id": oid, "user_id": USER_ID, "file_name": FILE_NAME,
            "code": f"print({version})\n", "programming_language": "python",
            "version": version, "is_active": True,
        })
        ids[version] = str(oid)
    return ids


@pytest.fixture
def context(admin_live_server, chromium_executable):
    with sync_playwright() as pw:
        try:
            browser = (
                pw.chromium.launch(executable_path=chromium_executable)
                if chromium_executable
                else pw.chromium.launch()
            )
        except Exception as exc:  # pragma: no cover
            pytest.skip(f"אין Chromium זמין: {exc}")

        with browser, browser.new_context(
            viewport={"width": 1280, "height": 900},
        ) as ctx:
            ctx.add_cookies([{
                "name": "session", "value": admin_live_server.session_cookie,
                "domain": "127.0.0.1", "path": "/",
            }])
            yield ctx


def _open_history(context, server, file_id):
    """עמוד הקובץ, וחלון ההיסטוריה פתוח עליו עם השורות שלו."""
    p = context.new_page()
    p.goto(f"{server.base_url}/file/{file_id}", wait_until="domcontentloaded")
    # המודאל נפתח דרך תפריט ה"עוד", ו-``openHistoryModal`` הוא
    # הגלובל שהתפריט קורא לו.
    p.evaluate("window.openHistoryModal && window.openHistoryModal()")
    p.wait_for_selector(".history-modal__item", timeout=10000)
    return p


@pytest.fixture
def page(context, seeded, admin_live_server):
    return _open_history(context, admin_live_server, seeded[3])


def test_a_history_row_is_a_link_to_that_version(page, seeded):
    href = page.get_attribute(
        ".history-modal__item:last-child .history-modal__title a", "href")
    assert href, "שורת ההיסטוריה אינה מקשרת לשום מקום"
    assert href.endswith(f"/file/{seeded[1]}"), (
        f"הקישור מצביע על {href} ולא על הגרסה שהשורה מתארת")


def test_the_current_version_row_is_not_a_link(page):
    """השורה שמתארת את העמוד שאנחנו כבר עליו אינה מקושרת."""
    assert page.query_selector(
        ".history-modal__item.is-current .history-modal__title a") is None


def test_opening_an_old_version_shows_the_banner(page, seeded):
    page.click(".history-modal__item:last-child .history-modal__title a")
    page.wait_for_load_state("domcontentloaded")
    assert page.url.endswith(f"/file/{seeded[1]}")
    banner = page.wait_for_selector(".version-banner", timeout=10000)
    assert "גרסה 1 מתוך 3" in banner.inner_text()


def test_selecting_two_versions_opens_a_diff_between_them(page, seeded):
    boxes = page.query_selector_all(".history-modal__select")
    assert len(boxes) == 3, f"נמצאו {len(boxes)} תיבות סימון"
    # הרשימה ממוינת יורד: [0] היא גרסה 3 ו-[2] היא גרסה 1.
    boxes[0].check()
    boxes[2].check()
    page.click(".history-modal__compare button")
    page.wait_for_load_state("domcontentloaded")
    assert f"/compare/{seeded[3]}" in page.url, f"נווטנו ל-{page.url}"
    assert "left=1" in page.url and "right=3" in page.url, page.url


def test_a_third_selection_replaces_the_oldest(page):
    boxes = page.query_selector_all(".history-modal__select")
    boxes[0].check()
    boxes[1].check()
    boxes[2].check()
    checked = [b for b in page.query_selector_all(".history-modal__select")
               if b.is_checked()]
    assert len(checked) == 2, "אפשר לסמן יותר משתי גרסאות להשוואה"


def test_restoring_from_the_banner_creates_a_new_version(page, seeded, wired_mongo):
    """הפעולה המרכזית של הבאנר, מקצה לקצה.

    השחזור הוא ``POST`` ולא קישור: פעולה שמשנה מצב מאחורי ``GET`` נורית
    על ידי prefetch, היסטוריה וסורקי תצוגה מקדימה של קישורים.
    """
    page.click(".history-modal__item:last-child .history-modal__title a")
    page.wait_for_selector("#versionBannerRestore", timeout=10000)
    page.click("#versionBannerRestore")
    # ``wait_for_url`` ולא ``wait_for_function``: ה-CSP של העמוד אינו
    # מתיר ``unsafe-eval``, ולכן הערכת מחרוזת כ-JavaScript נחסמת — וטוב
    # שכך. ההמתנה כאן היא על הכתובת, בלי להריץ קוד בדף.
    page.wait_for_url(lambda url: seeded[1] not in url, timeout=15000)

    db = wired_mongo.get_db()
    versions = sorted(d["version"] for d in
                      db.code_snippets.find({"file_name": FILE_NAME}, {"version": 1}))
    assert versions == [1, 2, 3, 4], f"גרסאות אחרי שחזור: {versions}"

    newest = db.code_snippets.find_one({"file_name": FILE_NAME, "version": 4})
    assert newest["code"] == "print(1)\n", "הגרסה החדשה אינה נושאת את תוכן גרסה 1"
    # העמוד שאליו הגענו הוא הגרסה החדשה, ולכן בלי באנר.
    assert page.query_selector(".version-banner") is None


def test_a_missing_restore_script_says_so_instead_of_doing_nothing(page, seeded):
    """כפתור שלא עושה כלום ובלי הודעה הוא הכשל שאסור כאן.

    כל עוד ה-``fetch`` היה inline הוא לא יכול היה להיעלם. מאז שהוא
    ב-``restore-version.js``, "הקובץ לא נטען" הוא מצב אפשרי — והמשתמש
    צריך לראות אותו.
    """
    page.click(".history-modal__item:last-child .history-modal__title a")
    page.wait_for_selector("#versionBannerRestore", timeout=10000)
    page.evaluate("delete window.restoreFileVersion")

    page.click("#versionBannerRestore")
    page.wait_for_selector(
        "text=רכיב השחזור לא נטען", timeout=5000,
    )
    # והכי חשוב: לא נוצרה גרסה חדשה בשקט.
    assert page.url.endswith(f"/file/{seeded[1]}")


# -- הצבעים של החלונות ------------------------------------------------------------------------------------------------

#: ערכה ציבורית בהירה, במסמך שהשרת קורא. הגוונים של Pen Paper Coffee — הערכה שבה הטקסט בחלון כמעט לא נקרא.
LIGHT_THEME = {
    "_id": "light_paper", "name": "Light Paper", "is_active": True,
    "colors": {
        "--bg-primary": "#f8f6f1", "--bg-secondary": "#ebe8df", "--bg-tertiary": "#e0dad3", "--card-bg": "#ebe8df",
        "--text-primary": "#2b3f6a", "--text-secondary": "#616161", "--primary": "#6e4e44",
    },
}
#: שני החלונות שיושבים על ``.glass-modal__surface``, והכותרת של כל אחד.
WINDOWS = {"historyModal": "historyModalTitle", "trashConfirmModal": "trashModalTitle"}
#: השורות של המשטח בתבנית, והצבעים הקבועים שהיו בו לפני שעבר לטוקנים של הערכה.
SURFACE_RULE = (
    "    background: var(--bg-secondary);\n"
    "    color: var(--text-primary);\n"
    "    border: 1px solid var(--glass-border);\n"
)
FIXED_SURFACE_RULE = (
    "    background: rgba(18, 26, 48, 0.96);\n"
    "    border: 1px solid rgba(255, 255, 255, 0.12);\n"
)


def _rgb(hex_color: str) -> str:
    return "rgb({}, {}, {})".format(*(int(hex_color[i:i + 2], 16) for i in (1, 3, 5)))


def _choose_theme(db, token: str) -> None:
    db.shared_themes.insert_one(dict(LIGHT_THEME))
    db.users.insert_one({"user_id": USER_ID, "ui_prefs": {"theme": token}})


def _window_colours(page, window: str) -> dict:
    """הרקע של המשטח והצבע של הכותרת, כשהחלון פתוח ומוצג."""
    page.evaluate(
        "(id) => { for (const m of document.querySelectorAll('.glass-modal')) m.hidden = m.id !== id; }", window)
    page.wait_for_selector(f"#{window} .glass-modal__surface", state="visible")
    poll(page, "(id) => document.getElementById(id).getAnimations({ subtree: true }).length === 0",
         "המעברים נגמרו", window)
    return page.evaluate(
        "([id, title]) => ({ theme: document.documentElement.getAttribute('data-theme'),"
        " background: getComputedStyle(document.querySelector(`#${id} .glass-modal__surface`)).backgroundColor,"
        " text: getComputedStyle(document.getElementById(title)).color })", [window, WINDOWS[window]])


LIGHT_WINDOW = {
    "theme": "shared:light_paper",
    "background": _rgb(LIGHT_THEME["colors"]["--bg-secondary"]),
    "text": _rgb(LIGHT_THEME["colors"]["--text-primary"]),
}


@pytest.mark.parametrize("window", WINDOWS)
def test_the_windows_take_the_colours_of_a_light_public_theme(context, seeded, admin_live_server, wired_mongo, window):
    _choose_theme(wired_mongo.get_db(), "shared:light_paper")
    page = _open_history(context, admin_live_server, seeded[3])
    assert _window_colours(page, window) == LIGHT_WINDOW


@pytest.mark.parametrize("window", WINDOWS)
def test_with_the_old_fixed_surface_the_window_is_not_the_theme(
    context, seeded, admin_live_server, wired_mongo, window,
):
    """ריצת בקרה: אותה מדידה, כשהעמוד מוגש עם הכחול הקבוע שהיה — והיא רואה אותו."""
    _choose_theme(wired_mongo.get_db(), "shared:light_paper")

    replaced = []

    def with_the_fixed_colour(route):
        response = route.fetch()
        html = response.text()
        replaced.append(html.count(SURFACE_RULE))
        route.fulfill(response=response, body=html.replace(SURFACE_RULE, FIXED_SURFACE_RULE))

    # בלי ``assert`` בתוך ה-handler: חריגה שם משאירה את הבקשה תלויה, והכישלון היה מגיע כ-timeout של הניווט.
    context.route("**/file/*", with_the_fixed_colour)
    page = _open_history(context, admin_live_server, seeded[3])
    assert replaced == [1], "בקרה: הכלל של המשטח נמצא בעמוד והוחלף"
    got = _window_colours(page, window)
    assert got["theme"] == LIGHT_WINDOW["theme"], got
    assert got["background"] == "rgba(18, 26, 48, 0.96)", got


@pytest.mark.parametrize("window", WINDOWS)
def test_in_high_contrast_the_windows_are_solid_black(context, seeded, admin_live_server, wired_mongo, window):
    """ל-High Contrast אין ``--bg-secondary``: בלי הכלל ב-``high-contrast.css`` החלון שקוף, והעמוד נראה דרכו."""
    _choose_theme(wired_mongo.get_db(), "high-contrast")
    page = _open_history(context, admin_live_server, seeded[3])
    assert _window_colours(page, window) == {
        "theme": "high-contrast", "background": "rgb(0, 0, 0)", "text": "rgb(255, 255, 255)"}
