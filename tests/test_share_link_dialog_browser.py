"""חלון השיתוף (``share-link.js``) ותצוגת הדפדפן של קובץ HTML משותף — בכרומיום, מול הוובאפ האמיתי ומונגו אמיתי.

**למה דפדפן.** שלושה דברים כאן אינם נראים ב-HTML שהשרת מחזיר: (1) שהסקריפטים של קובץ משותף רצים בתוך המסגרת של עמוד
השיתוף ולא בניווט ישיר לכתובת הגולמית — ההכרעה נשענת על ``Sec-Fetch-Dest``, שרק הדפדפן שולח; (2) מה החלון מעתיק, ומה
הוא עושה כשהבקשה נכשלת או כשההעתקה נחסמת — עד דצמבר 2026 כשל העתיק את הכתובת הפרטית של העמוד; (3) שהחלון הוא הכרטיס של
הערכה, בכל ערכה מובנית ובארבע הערכות המיובאות של המשתמש. בדיקות השרת: ``tests/test_public_share_html_view.py``.

**העמוד.** בבדיקות החלון וההתנהגות — הוובאפ האמיתי (``admin_live_server``, משתמש 1) מול מסד ייעודי (``wired_mongo``).
בבדיקות הצבעים — עמוד שמורכב מה-CSS האמיתי בסדר ש-``base.html`` טוען אותו, כמו חלון המחיקה של פתק
(``tests/test_sticky_note_delete_confirm_browser.py``, שממנו נלקחו הערכות המיובאות), והחלון מרונדר מהמאקרו עצמו.

מדולג כשאין Chromium (``chromium_executable``) או כשאין מונגו (``wired_mongo``). אינו רץ ב-CI.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from bson import ObjectId

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import sync_playwright  # noqa: E402

from _browser_harness import poll  # noqa: E402
from _css_rules import template_css  # noqa: E402
from test_sticky_note_delete_confirm_browser import (  # noqa: E402
    BUILTIN, IMPORTED_THEMES, _imported_vars, _theme_attrs,
)

from webapp import app as webapp_app  # noqa: E402
from webapp import html_preview_frame  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = REPO_ROOT / "webapp" / "static"
BASE_TEMPLATE = REPO_ROOT / "webapp" / "templates" / "base.html"
MIME = {".js": "application/javascript", ".css": "text/css", ".svg": "image/svg+xml"}

#: ``admin_live_server`` בונה session למשתמש 1, ולכן הקבצים שלו.
USER_ID = 1
#: הקובץ המשותף: פסקה, וסקריפט שמסמן שהוא רץ. ``data-ran`` נקרא מתוך המסגרת.
PAGE_HTML = ("<!doctype html><html><body><p id=\"hello\">שלום</p>"
             "<script>document.body.dataset.ran = '1';</script></body></html>")

#: ``navigator.clipboard.writeText`` בשליטת הבדיקה: נרשם ב-``__copied``. ``__clipDeny`` — כמה קריאות הבאות נדחות ב-
#: ``NotAllowedError``, כמו שהדפדפן דוחה העתקה שאינה מותרת (MDN, ``Clipboard.writeText``). ``__clipHold`` — ההעתקה
#: הבאה אינה נגמרת עד ``__clipRelease()``, כדי שלחיצה תגיע באמצע ההעתקה. ``window.open`` נרשם ואינו פותח חלון.
CLIPBOARD_STUB = """
window.__copied = []; window.__clipDeny = 0; window.__clipHold = false; window.__clipRelease = null; window.__opened = [];
Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: (t) => {
  window.__copied.push(String(t));
  if (window.__clipDeny > 0) { window.__clipDeny -= 1; return Promise.reject(new DOMException('blocked', 'NotAllowedError')); }
  if (window.__clipHold) { window.__clipHold = false; return new Promise((r) => { window.__clipRelease = r; }); }
  return Promise.resolve();
} } });
window.open = (url) => { window.__opened.push(String(url)); return null; };
"""


# -- תשתית ----------------------------------------------------------------------------------------------------------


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
def seeded(wired_mongo):
    """קובץ HTML של משתמש 1, וקובץ Python, ומחזיר את המזהים."""
    db = wired_mongo.get_db()
    for name in ("code_snippets", "large_files", "internal_shares"):
        db[name].delete_many({})
    ids = {}
    for key, file_name, lang, code in (("html", "page.html", "html", PAGE_HTML), ("py", "demo.py", "python", "x = 1\n")):
        oid = ObjectId()
        db.code_snippets.insert_one({"_id": oid, "user_id": USER_ID, "file_name": file_name, "code": code,
                                     "programming_language": lang, "version": 1, "is_active": True})
        ids[key] = str(oid)
    return ids


@pytest.fixture
def owner(browser, admin_live_server):
    """דף של הבעלים, עם ``navigator.clipboard`` ו-``window.open`` בשליטת הבדיקה."""
    ctx = browser.new_context(viewport={"width": 1024, "height": 1366})
    ctx.add_cookies([{"name": "session", "value": admin_live_server.session_cookie,
                      "domain": "127.0.0.1", "path": "/"}])
    ctx.add_init_script(CLIPBOARD_STUB)
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    try:
        yield page
    finally:
        ctx.close()


@pytest.fixture
def guest(browser):
    ctx = browser.new_context(viewport={"width": 1024, "height": 1366})
    page = ctx.new_page()
    try:
        yield page
    finally:
        ctx.close()


def _open_dialog_from(page, selector):
    page.click(selector)
    poll(page, "() => { const d = document.getElementById('shareLinkModal'); return !!d && d.open && d.matches(':modal'); }",
         "החלון נפתח כ-modal")


def _status(page):
    return page.evaluate("() => { const s = document.querySelector('[data-share-status]');"
                         " return { text: s.textContent, kind: s.getAttribute('data-kind'), hidden: s.hidden }; }")


def _local(server, url):
    """הכתובת שהועתקה, על השרת של הבדיקה: ``WEBAPP_URL`` של הסביבה יכול להיות כתובת אחרת."""
    parts = urlsplit(url)
    return f"{server.base_url}{parts.path}" + (f"?{parts.query}" if parts.query else "")


# -- הקישור מתצוגת הדפדפן, והתצוגה הציבורית ----------------------------------------------------------------------


def test_the_browser_view_copies_a_link_that_opens_the_browser_view(owner, guest, admin_live_server, seeded, wired_mongo):
    page = owner
    page.goto(f"{admin_live_server.base_url}/html/{seeded['html']}", wait_until="domcontentloaded")
    _open_dialog_from(page, "[data-share-open]")
    page.click("[data-share-permanent='false']")

    poll(page, "() => window.__copied.length === 1 && document.querySelector('[data-share-permanent=\"false\"]')"
               ".classList.contains('is-copied')", "הקישור הועתק, וה-✓ על הכפתור שנלחץ")
    copied = page.evaluate("window.__copied[0]")
    parts = urlsplit(copied)
    assert parts.query == "view=html", copied
    share_id = parts.path.rsplit("/", 1)[-1]
    stored = wired_mongo.get_db().internal_shares.find_one({"share_id": share_id})
    assert stored and stored["code"] == PAGE_HTML and stored.get("is_permanent") is False
    assert _status(page)["kind"] == "success"
    # אחרי האישור החלון נסגר, והמיקוד חוזר לכפתור שפתח אותו
    poll(page, "() => !document.getElementById('shareLinkModal').open", "החלון נסגר אחרי האישור")
    assert page.evaluate("document.activeElement && document.activeElement.hasAttribute('data-share-open')")
    assert not page.errors, page.errors

    # הקישור, אצל אורח: תצוגת הדפדפן, והקובץ בתוך המסגרת
    guest.goto(_local(admin_live_server, copied), wait_until="load")
    frame_el = guest.wait_for_selector("#previewFrame")
    assert frame_el.get_attribute("src") == f"/share/{share_id}/raw_html"
    frame = frame_el.content_frame()
    frame.wait_for_selector("#hello")
    assert frame.inner_text("#hello") == "שלום"
    assert frame.evaluate("document.body.dataset.ran || null") is None, "בלי 'אפשר JS' הסקריפט של הקובץ חסום"


def _guest_frame_ran(guest, server, share_id):
    guest.goto(f"{server.base_url}/share/{share_id}?view=html", wait_until="load")
    guest.check("#toggleJs")
    frame = poll(guest, "() => { const f = document.getElementById('previewFrame');"
                        " return { ok: f.src.includes('allow=scripts'), src: f.src }; }", "המסגרת נטענה עם allow")
    assert frame["ok"]
    el = guest.wait_for_selector("#previewFrame")
    content = el.content_frame()
    # **המסמך החדש, ולא זה שלפני "אפשר JS".** ``src`` כבר השתנה, אבל המסגרת עוד יכולה להחזיק את המסמך הקודם — וגם בו
    # יש ``#hello``, כך ש-``wait_for_selector`` לבדו היה עונה ממנו, והבדיקה הייתה קוראת ``data-ran`` מהמסמך בלי
    # הסקריפטים. ``wait_for_url`` מחכה לניווט של המסגרת עצמה ולטעינה שלו (Playwright 1.49.0, ``Frame.wait_for_url``).
    content.wait_for_url(re.compile(r"[?&]allow=scripts(?:&|$)"))
    content.wait_for_selector("#hello")
    return content.evaluate("document.body.dataset.ran || null")


def _direct_ran(guest, server, share_id):
    guest.goto(f"{server.base_url}/share/{share_id}/raw_html?allow=scripts", wait_until="load")
    guest.wait_for_selector("#hello")
    return guest.evaluate("document.body.dataset.ran || null")


def _share_id(owner, server, file_id):
    resp = owner.request.post(f"{server.base_url}/api/share/{file_id}",
                              data=json.dumps({"type": "temporary", "permanent": False}),
                              headers={"Content-Type": "application/json"})
    assert resp.ok, resp.text()
    return urlsplit(resp.json()["url"]).path.rsplit("/", 1)[-1]


def test_the_files_scripts_run_inside_the_share_frame_and_not_when_opened_directly(
        owner, guest, admin_live_server, seeded):
    """הכרעת המשתמש (דצמבר 2026): "אפשר JS" בעמוד השיתוף מריץ את הסקריפטים בתוך המסגרת, וקישור ישיר לכתובת הגולמית
    — גם עם ``?allow=scripts`` — מגיש את הקובץ בלי סקריפטים. ההבחנה היא ``Sec-Fetch-Dest``, שהדפדפן שולח בעצמו."""
    share_id = _share_id(owner, admin_live_server, seeded["html"])

    assert _guest_frame_ran(guest, admin_live_server, share_id) == "1"
    assert _direct_ran(guest, admin_live_server, share_id) is None


def test_without_the_fetch_dest_check_a_direct_link_runs_the_files_scripts(
        owner, guest, admin_live_server, seeded, monkeypatch):
    """ריצת בקרה: כש"ביקשו סקריפטים" לבדו מכריע (בלי ``Sec-Fetch-Dest``), הקישור הישיר מריץ אותם — הבדיקה שמעל נופלת."""
    monkeypatch.setattr(html_preview_frame, "public_share_scripts_enabled", lambda *, requested, fetch_dest: requested)
    share_id = _share_id(owner, admin_live_server, seeded["html"])

    assert _direct_ran(guest, admin_live_server, share_id) == "1"


# -- כשל: לא מעתיקים שום דבר אחר ------------------------------------------------------------------------------------


def _fail_share_api(page, status=500, body=None):
    page.route("**/api/share/**", lambda route: route.fulfill(
        status=status, content_type="application/json",
        body=json.dumps(body if body is not None else {"ok": False, "error": "שגיאה בשמירה"})))


@pytest.mark.parametrize("path, opener", [
    ("/file/{py}", "#fileActionsMenuButton"),
    ("/html/{html}", "[data-share-open]"),
], ids=["file-page-menu", "browser-view"])
def test_a_failed_share_copies_nothing_and_says_why(owner, admin_live_server, seeded, path, opener):
    """עד דצמבר 2026 כשל ביצירה העתיק את ``window.location.href`` — הכתובת הפרטית של העמוד — והודיע "הקישור הועתק!"."""
    page = owner
    _fail_share_api(page)
    page.goto(admin_live_server.base_url + path.format(**seeded), wait_until="domcontentloaded")
    if opener == "#fileActionsMenuButton":
        page.click(opener)
        _open_dialog_from(page, "[data-menu-action='share']")
    else:
        _open_dialog_from(page, opener)
    page.click("[data-share-permanent='true']")

    poll(page, "() => document.querySelector('[data-share-status]').getAttribute('data-kind') === 'error'",
         "החלון אומר שהיצירה נכשלה")
    assert page.evaluate("window.__copied") == []
    assert "שגיאה בשמירה" in _status(page)["text"]
    assert page.evaluate("document.getElementById('shareLinkModal').open") is True
    assert page.evaluate("Array.from(document.querySelectorAll('[data-share-permanent]')).every((b) => !b.disabled)")


def test_a_share_that_never_answers_gives_the_buttons_back(owner, admin_live_server, seeded):
    """בקשה תלויה — חיבור half-open — אינה משאירה את הכפתורים כבויים: יש לה תקרת זמן (``VisiblePoll.deadlineSignal``).
    התקרה מקוצרת בעותק של ``share-link.js``, ובקשה שלא נענית נשארת תלויה עד שהסיגנל מבטל אותה."""
    page = owner
    src = (STATIC_DIR / "js" / "share-link.js").read_text(encoding="utf-8")
    line = "const REQUEST_DEADLINE_MS = 15 * 1000;"
    assert src.count(line) == 1
    page.route("**/static/js/share-link.js*", lambda route: route.fulfill(
        status=200, content_type="application/javascript", body=src.replace(line, "const REQUEST_DEADLINE_MS = 300;")))
    held = []
    page.route("**/api/share/**", lambda route: held.append(route))  # לעולם אינו עונה
    page.goto(f"{admin_live_server.base_url}/html/{seeded['html']}", wait_until="domcontentloaded")
    _open_dialog_from(page, "[data-share-open]")
    page.click("[data-share-permanent='false']")

    poll(page, "() => document.querySelector('[data-share-status]').getAttribute('data-kind') === 'error'",
         "הבקשה נחתכה בתקרה")
    assert "בזמן" in _status(page)["text"]
    assert page.evaluate("Array.from(document.querySelectorAll('[data-share-permanent]')).every((b) => !b.disabled)")
    assert page.evaluate("window.__copied") == []
    assert len(held) == 1
    # הבקשה התלויה משתחררת כאן, ולא נשארת פתוחה עד סגירת ההקשר. הדף כבר ביטל אותה (התקרה), ולכן התשובה אינה מגיעה לאף אחד.
    held[0].fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "url": "/share/late"}))
    page.wait_for_timeout(200)
    assert page.evaluate("window.__copied") == [], "תשובה שהגיעה אחרי התקרה אינה מעתיקה"


#: שתי השורות שמונעות לחיצה שנייה בזמן ההמתנה — ריצת הבקרה מסירה את שתיהן.
BUSY_GUARD = "if (!t || state.busy) return;"
BUSY_DISABLES = "p.choices.concat(p.fallbackCopy ? [p.fallbackCopy] : []).forEach((b) => { b.disabled = busy; });"


def _second_click_during_the_request(page, server, file_id, *, script=None):
    if script is not None:
        page.route("**/static/js/share-link.js*", lambda route: route.fulfill(
            status=200, content_type="application/javascript", body=script))
    held = []
    page.route("**/api/share/**", lambda route: held.append(route))
    page.goto(f"{server.base_url}/html/{file_id}", wait_until="domcontentloaded")
    _open_dialog_from(page, "[data-share-open]")
    page.click("[data-share-permanent='false']")
    poll(page, "() => document.querySelector('[data-share-status]').getAttribute('data-kind') === 'busy'", "בהמתנה")
    page.click("[data-share-permanent='true']", force=True)
    page.wait_for_timeout(200)
    for route in held:
        route.continue_()
    return held


def test_a_second_click_while_the_link_is_on_its_way_sends_nothing(owner, admin_live_server, seeded, wired_mongo):
    """בזמן שהבקשה בדרך שני הכפתורים כבויים (``busy``): לחיצה כפולה, או לחיצה על הקישור הקבוע מיד אחרי הזמני, אינה
    יוצרת שיתוף שני. הבקשה מוחזקת עד שהבדיקה משחררת אותה, כדי שהלחיצה השנייה תגיע באמצע ולא אחרי."""
    held = _second_click_during_the_request(owner, admin_live_server, seeded["html"])

    assert len(held) == 1
    poll(owner, "() => window.__copied.length === 1", "הקישור הועתק")
    assert wired_mongo.get_db().internal_shares.count_documents({}) == 1


def test_without_the_busy_guard_a_second_click_creates_a_second_share(owner, admin_live_server, seeded):
    """ריצת בקרה: בלי הכיבוי ובלי בדיקת ``busy`` — הלחיצה השנייה שולחת בקשה שנייה, והבדיקה שמעל נופלת."""
    src = (STATIC_DIR / "js" / "share-link.js").read_text(encoding="utf-8")
    assert src.count(BUSY_GUARD) == 1 and src.count(BUSY_DISABLES) == 1
    mutated = src.replace(BUSY_GUARD, "if (!t) return;").replace(BUSY_DISABLES, "")

    held = _second_click_during_the_request(owner, admin_live_server, seeded["html"], script=mutated)

    assert len(held) == 2


#: כמה כפתורים בחלון כבויים עכשיו — שני הקישורים ו"העתק".
_DISABLED_JS = """() => Array.from(document.querySelectorAll('[data-share-permanent], [data-share-fallback-copy]'))
  .filter((b) => b.disabled).length"""


def test_a_click_while_the_link_is_being_copied_starts_nothing(owner, admin_live_server, seeded, wired_mongo):
    """הפעולה נעולה עד שההעתקה נגמרה, ולא רק עד שהשרת ענה. עד שזה תוקן הכפתורים חזרו מיד אחרי התשובה: לחיצה על הקישור
    הקבוע בזמן שהזמני עוד הועתק התחילה פעולה שנייה, וההעתקה של הראשון דרכה טיימר שסגר את החלון באמצע השנייה."""
    page = owner
    page.goto(f"{admin_live_server.base_url}/html/{seeded['html']}", wait_until="domcontentloaded")
    _open_dialog_from(page, "[data-share-open]")
    page.evaluate("window.__clipHold = true")
    requests = []
    page.on("request", lambda r: requests.append(r.url) if "/api/share/" in r.url else None)
    page.click("[data-share-permanent='false']")

    poll(page, "() => typeof window.__clipRelease === 'function'", "ההעתקה התחילה ומחכה")
    assert page.evaluate(_DISABLED_JS) == 3, "בזמן ההעתקה כל הכפתורים כבויים"
    page.click("[data-share-permanent='true']", force=True)
    page.wait_for_timeout(200)
    assert len(requests) == 1

    page.evaluate("window.__clipRelease()")
    poll(page, "() => document.querySelector('[data-share-permanent=\"false\"]').classList.contains('is-copied')",
         "הקישור הזמני הועתק")
    assert page.evaluate("window.__copied.length") == 1
    assert wired_mongo.get_db().internal_shares.count_documents({}) == 1


def test_copy_of_the_shown_link_is_locked_while_it_copies(owner, admin_live_server, seeded):
    """"העתק" ליד קישור שמוצג — אותה נעילה: לחיצה נוספת בזמן ההעתקה אינה מעתיקה שוב, וכשל משחרר את הכפתורים."""
    page = owner
    page.goto(f"{admin_live_server.base_url}/html/{seeded['html']}", wait_until="domcontentloaded")
    _open_dialog_from(page, "[data-share-open]")
    page.evaluate("window.__clipDeny = 1")
    page.click("[data-share-permanent='false']")
    poll(page, "() => !document.querySelector('[data-share-fallback]').hidden", "הקישור מוצג בחלון")
    assert page.evaluate(_DISABLED_JS) == 0, "אחרי העתקה שנחסמה הכפתורים חוזרים — אפשר להעתיק ידנית או לנסות שוב"

    page.evaluate("window.__clipHold = true")
    page.click("[data-share-fallback-copy]")
    poll(page, "() => typeof window.__clipRelease === 'function'", "ההעתקה הידנית התחילה ומחכה")
    page.click("[data-share-fallback-copy]", force=True)
    page.wait_for_timeout(200)
    assert page.evaluate("window.__copied.length") == 2, "לחיצה בזמן ההעתקה אינה מעתיקה שוב"

    page.evaluate("window.__clipRelease()")
    poll(page, "() => document.querySelector('[data-share-fallback-copy]').classList.contains('is-copied')", "הועתק")


def test_a_blocked_clipboard_shows_the_link_with_a_copy_button(owner, admin_live_server, seeded):
    """הקישור נוצר, וההעתקה האוטומטית נחסמה: הקישור מוצג בחלון, ו"העתק" — לחיצה חדשה — מעתיק אותו."""
    page = owner
    page.goto(f"{admin_live_server.base_url}/html/{seeded['html']}", wait_until="domcontentloaded")
    _open_dialog_from(page, "[data-share-open]")
    page.evaluate("window.__clipDeny = 1")
    page.click("[data-share-permanent='false']")

    poll(page, "() => !document.querySelector('[data-share-fallback]').hidden", "הקישור מוצג בחלון")
    shown = page.input_value("[data-share-fallback-input]")
    assert urlsplit(shown).query == "view=html" and "/share/" in shown
    page.click("[data-share-fallback-copy]")
    poll(page, "() => document.querySelector('[data-share-fallback-copy]').classList.contains('is-copied')",
         "העתק — הועתק")
    assert page.evaluate("window.__copied") == [shown, shown]


def test_escape_closes_the_dialog_and_stays_on_the_file_page(owner, admin_live_server, seeded):
    """מאזין המקלדת של עמוד הקובץ חוזר אחורה ב-Escape, אלא אם שכבה פתוחה (``_escapeIsTakenByOpenLayer``)."""
    page = owner
    page.goto(f"{admin_live_server.base_url}/healthz")
    url = f"{admin_live_server.base_url}/file/{seeded['py']}"
    page.goto(url, wait_until="domcontentloaded")
    page.click("#fileActionsMenuButton")
    _open_dialog_from(page, "[data-menu-action='share']")
    page.keyboard.press("Escape")

    poll(page, "() => !document.getElementById('shareLinkModal').open", "החלון נסגר")
    page.wait_for_timeout(300)
    assert page.url == url


def test_telegram_after_a_failed_share_sends_nothing_and_says_why(owner, admin_live_server, seeded):
    page = owner
    _fail_share_api(page)
    page.goto(f"{admin_live_server.base_url}/file/{seeded['py']}", wait_until="domcontentloaded")
    page.click("[data-share-telegram]")

    poll(page, "() => !!document.querySelector('.ck-toast--error')", "טוסט של כשל")
    assert page.evaluate("window.__opened") == []


def test_telegram_shares_a_temporary_link_to_the_code_view(owner, admin_live_server, seeded, wired_mongo):
    page = owner
    page.goto(f"{admin_live_server.base_url}/file/{seeded['py']}", wait_until="domcontentloaded")
    page.click("[data-share-telegram]")

    opened = poll(page, "() => ({ ok: window.__opened.length === 1, opened: window.__opened })", "חלון הטלגרם")["opened"][0]
    parts = urlsplit(opened)
    assert parts.netloc == "t.me" and parts.path == "/share/url"
    q = parse_qs(parts.query)
    shared = urlsplit(q["url"][0])
    assert shared.query == "", "תצוגת הקוד — בלי view"
    assert "demo.py" in q["text"][0]
    share_id = shared.path.rsplit("/", 1)[-1]
    assert wired_mongo.get_db().internal_shares.find_one({"share_id": share_id})["is_permanent"] is False


# -- הצבעים: החלון הוא הכרטיס של הערכה ------------------------------------------------------------------------------


def _dialog_markup():
    from flask import render_template_string

    with webapp_app.app.test_request_context():
        return render_template_string(
            '{% from "components/share_link_modal.html" import share_link_modal with context %}'
            "{{ share_link_modal(dialog_file, 'html') }}",
            dialog_file={"id": "0123456789abcdef0123ab41", "file_name": "עמוד הנחיתה.html"},
            static_version="t", public_share_ttl_label="7 ימים")


def theme_page_html(theme, *, base_css=None):
    """העמוד של בדיקות הצבעים — מיוצא גם לסקריפט צילומי המסך."""
    base = template_css(BASE_TEMPLATE) if base_css is None else base_css
    sheets = "\n".join(f'<link rel="stylesheet" href="/static/css/{n}">' for n in ("high-contrast.css", "dark-mode.css"))
    custom = f"<style>{_imported_vars(theme)}</style>" if theme in IMPORTED_THEMES else ""
    return f"""<!doctype html>
<html dir="rtl" lang="he" {_theme_attrs(theme)}><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>{base}</style>
{sheets}
{custom}
</head><body>
<script src="/static/js/utils/visible-poll.js"></script>
<script src="/static/js/utils/animations.js"></script>
{_dialog_markup()}
<script>window.ShareLink.open();</script>
</body></html>"""


def open_theme_page(browser, theme, *, base_css=None, viewport=(1024, 1366), scale=1):
    ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, device_scale_factor=scale)
    html = theme_page_html(theme, base_css=base_css)

    def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/page.html":
            route.fulfill(status=200, content_type="text/html", body=html)
            return
        target = (STATIC_DIR / path.removeprefix("/static/")).resolve()
        if not path.startswith("/static/") or not target.is_file() or STATIC_DIR.resolve() not in target.parents:
            route.fulfill(status=404, body="")
            return
        route.fulfill(status=200, content_type=MIME.get(target.suffix, "text/plain"), body=target.read_bytes())

    try:
        page = ctx.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.route("**/*", serve)
        page.goto("http://share.test/page.html")
        page.wait_for_selector(".share-link-card")
        # ``.btn`` נושא ``transition: all 0.3s`` (``base.html``), וגיליונות הערכה שנטענים אחרי הסגנון הראשון מתחילים מעבר
        # של הצבע. מדידה באמצע המעבר מודדת צבע ביניים — כך נמדד ב-morass 1.77:1 לפני שהמעבר נגמר.
        poll(page, "() => document.getAnimations().every((a) => a.playState === 'finished')", "המעברים נגמרו")
        return ctx, page
    except BaseException:
        ctx.close()
        raise


#: הצבעים בחלון כמו שהם מצוירים, ויחסי הניגודיות של כל טקסט בו מול מה שמתחתיו (WCAG 2.1) — אותה שיטה של ``COLOURS_JS``
#: ב-``tests/test_sticky_note_delete_confirm_browser.py``. ``surface`` — הכרטיס של הערכה על הרקע שלה: מה שהחלון אמור להיות.
COLOURS_JS = """() => {
  const card = document.querySelector('.share-link-card');
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const ctx = cv.getContext('2d', { willReadFrequently: true });
  const over = (paint, under) => {
    ctx.clearRect(0, 0, 1, 1); ctx.fillStyle = under; ctx.fillRect(0, 0, 1, 1);
    if (paint) { ctx.fillStyle = paint; ctx.fillRect(0, 0, 1, 1); }
    const d = ctx.getImageData(0, 0, 1, 1).data; return `rgb(${d[0]}, ${d[1]}, ${d[2]})`;
  };
  const lum = (c) => { const m = c.match(/\\d+/g).map(Number).slice(0, 3).map((v) => { v /= 255;
    return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
    return 0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2]; };
  const ratio = (a, b) => { const x = lum(a), y = lum(b);
    return Math.round(((Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)) * 100) / 100; };
  const cs = (e) => getComputedStyle(e);
  const layer = (el, under) => { let bg = over(cs(el).backgroundColor, under);
    const g = cs(el).backgroundImage.match(/linear-gradient\\((rgba?\\([^)]*\\)|color\\([^)]*\\))/);
    return g ? over(g[1], bg) : bg; };
  const root = cs(document.documentElement);
  const surface = over(root.getPropertyValue('--card-bg').trim(),
                       over(root.getPropertyValue('--bg-primary').trim(), 'rgb(128, 128, 128)'));
  const bg = layer(card, 'rgb(128, 128, 128)');
  const row = card.querySelector('.share-link-file'); const rowBg = layer(row, bg);
  const text = (el, under) => ratio(over(cs(el).color, under), under);
  const button = (b) => { const under = layer(b, bg); return ratio(over(cs(b).color, under), under); };
  return {
    bg, surface, rowBg, luminance: Math.round(lum(bg) * 100) / 100,
    title: text(card.querySelector('.share-link-title-text'), bg),
    text: text(card.querySelector('.share-link-text'), bg),
    name: text(card.querySelector('.share-link-file-name'), rowBg),
    view: text(card.querySelector('.share-link-file-view'), rowBg),
    temporary: button(card.querySelector('[data-share-permanent="false"]')),
    permanent: button(card.querySelector('[data-share-permanent="true"]')),
    close: text(card.querySelector('.share-link-close'), bg),
    paragraphs: card.querySelectorAll('p, h1, h2, h3').length,
  };
}"""


def _colours(browser, theme, **opts):
    ctx, page = open_theme_page(browser, theme, **opts)
    try:
        assert not page.errors, page.errors
        return page.evaluate(COLOURS_JS)
    finally:
        ctx.close()


@pytest.mark.parametrize("theme", BUILTIN + tuple(IMPORTED_THEMES))
def test_the_share_dialog_takes_the_theme_colours(browser, theme):
    """החלון הוא הכרטיס של הערכה — בכל ערכה מובנית ובארבע הערכות המיובאות — וכל טקסט בו קריא, 4.5:1 לפחות מול מה
    שמצויר מתחתיו. Classic — שמנת בהירה, כמו חלון התזכורות; ניגודיות גבוהה — שחור. עד דצמבר 2026: ``#1f2a44`` בכל ערכה."""
    c = _colours(browser, theme)
    if theme == "classic":
        assert c["luminance"] >= 0.8, c
    elif theme == "high-contrast":
        assert c["bg"] == "rgb(0, 0, 0)", c
    else:
        assert c["bg"] == c["surface"], c
    if theme != "high-contrast":
        assert c["rowBg"] != c["bg"], c
    assert c["paragraphs"] == 0, c
    low = {k: c[k] for k in ("title", "text", "name", "view", "temporary", "permanent", "close") if c[k] < 4.5}
    assert not low, (low, c)


SURFACE_GROUP = "        .share-link-card,\n        .desc-dialog-card,"


def test_without_the_shared_surface_the_dialog_is_not_the_theme_card(browser):
    """ריצת בקרה: בלי ``.share-link-card`` בבורר המקובץ של ``base.html`` — החלון אינו הכרטיס של הערכה."""
    base = template_css(BASE_TEMPLATE)
    assert base.count(SURFACE_GROUP) == 1, "בקרה: הבורר המקובץ נמצא"
    c = _colours(browser, "everforest", base_css=base.replace(SURFACE_GROUP, "        .desc-dialog-card,"))
    assert c["bg"] != c["surface"], c
