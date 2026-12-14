"""העברת פתק ללוח בכרומיום, מול הוובאפ האמיתי **ומונגו אמיתי** — הזרימה כמו שמשתמש עובר בה.

**מה נמדד:** ⋮ ← "העבר ללוח אחר" ← חלון עם הלוחות בלי הנוכחי ← בחירה ← הפתק יורד מהלוח, הודעה עם קישור, והמסד מחזיק את
הלוח החדש, שם עם סיומת כשהשם תפוס, ובמיקום ובגודל **של פתק חדש מ-➕** — שנמדד באותו דפדפן, על לוח היעד שנפתח מלמעלה
(ההנחה שאושרה: "המיקום שפתק חדש מ-➕ היה מקבל בלוח היעד אילו נפתח מלמעלה, בלי גלילה"). והקישור בהודעה נוחת בלוח
החדש עם הפתק. בעמוד הארכיון — "החזר ללוח". ובכל ערכה — הניגודיות של שורת לוח בחלון, נמדדת בפיקסלים: הכפתורים בחלון
הם ``button``, וערכת הניגודיות הגבוהה צובעת כל ``button`` (``high-contrast.css``, ``!important``). ובטלפון — החלון
כולו בתוך המסך, וכפתור "ביטול" נגיש גם כשיש הרבה לוחות.

**מה לא נבדק כאן:** מכשיר אמיתי — זו אמולציה בכרומיום.

מדולג כשאין Chromium (``chromium_executable``), או כשאין שרת מונגו נגיש (``mongo_reachable``, כמו
``tests/test_note_archive_browser.py``). למה לא לפי "המשתנה לא הוגדר" — בראש ``tests/test_note_board_move_mongo.py``.
"""

from __future__ import annotations

import contextlib
import os
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")
pytest.importorskip("pymongo")

from bson import ObjectId  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _note_threads_harness import insert_board, insert_note, mongo_reachable, temp_database  # noqa: E402

pytestmark = pytest.mark.skipif(not mongo_reachable(), reason="דורש MONGODB_URL עם שרת מונגו נגיש")

#: המשתמש של ``admin_live_server`` (``ADMIN_USER_IDS=1``).
USER = 1
DESKTOP = {"width": 1280, "height": 800}
PHONE = {"width": 390, "height": 844}
THEMES = ("classic", "ocean", "rose-pine-dawn", "dark", "dim", "nebula", "high-contrast")
#: לצילומי המסך שמצורפים ל-PR — תיקייה זמנית בלבד, ולעולם לא בעץ הקוד (כמו ``ARCHIVE_SHOTS_DIR``).
SHOTS = os.environ.get("BOARD_MOVE_SHOTS_DIR", "").strip()


@pytest.fixture
def db(monkeypatch):
    import webapp.app as app_mod

    with temp_database("codebot_board_move_browser_") as database:
        monkeypatch.setattr(app_mod, "get_db", lambda: database)
        yield database


@contextlib.contextmanager
def opened(server, executable, path, viewport=DESKTOP, *, mobile=False):
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(executable_path=executable)
        except Exception as exc:  # pragma: no cover - תלוי בסביבה
            pytest.skip(f"אין Chromium זמין: {exc}")
        try:
            context = browser.new_context(viewport=viewport, device_scale_factor=2 if mobile else 1,
                                          is_mobile=mobile, has_touch=mobile, locale="he-IL")
            context.add_cookies([{"name": "session", "value": server.session_cookie,
                                  "domain": "127.0.0.1", "path": "/"}])
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(f"{server.base_url}{path}", wait_until="load")
            page.js_errors = errors
            yield page
        finally:
            browser.close()


def _luminance(rgb) -> float:
    def channel(c: float) -> float:
        c /= 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(float(c)) for c in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(locator) -> float:
    """יחס הניגודיות (WCAG 2.x) בין צבע הטקסט לרקע **כפי שצויר** — הרקע מהצבע השכיח בצילום של האלמנט, כמו
    ב-``tests/test_note_archive_browser.py``: רקע שנקבע בכלל של ערכה (``!important``) נראה כאן כמו שהוא נראה."""
    import io

    from PIL import Image

    image = Image.open(io.BytesIO(locator.screenshot())).convert("RGB")
    background = max(image.getcolors(image.width * image.height), key=lambda hit: hit[0])[1]
    channels = [float(v) for v in locator.evaluate("e => getComputedStyle(e).color.match(/[\\d.]+/g)")]
    alpha = channels[3] if len(channels) > 3 else 1.0
    text = [alpha * c + (1 - alpha) * b for c, b in zip(channels[:3], background)]
    lighter, darker = sorted((_luminance(text), _luminance(background)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def shot(page, name: str) -> None:
    if SHOTS:
        page.screenshot(path=os.path.join(SHOTS, f"{name}.png"))


def board_note(page, note_id: str):
    note = page.locator(f'#boardSurface .sticky-note[data-note-id="{note_id}"]')
    note.wait_for(state="visible", timeout=20000)
    return note


def open_picker(page, note, label: str):
    note.locator(".sticky-note-more").click()
    page.locator(f'.sticky-note-menu-item[aria-label="{label}"]').click()
    picker = page.locator(".sticky-board-picker-card")
    picker.wait_for(state="visible")
    picker.locator(".sticky-board-picker-item").first.wait_for(state="visible", timeout=10000)
    return picker


def picker_names(picker) -> list[str]:
    return picker.locator(".sticky-board-picker-name").all_inner_texts()


def test_moving_a_note_to_another_board_lands_it_like_a_new_note_there(admin_live_server, chromium_executable, db):
    here = insert_board(db, USER, "כאן")
    there = insert_board(db, USER, "שם")
    note = insert_note(db, USER, board_id=here, title="רעיונות", content="# רעיונות\nגוף",
                       width=300, height=220, position_x=700, position_y=500)
    insert_note(db, USER, board_id=there, title="רעיונות", content="תפוס")

    with opened(admin_live_server, chromium_executable, f"/boards/{here}") as page:
        el = board_note(page, note)
        picker = open_picker(page, el, "העבר ללוח אחר")
        names = picker_names(picker)
        assert "כאן" not in names and "שם" in names, names
        shot(page, "1-picker")
        picker.locator(".sticky-board-picker-item", has_text="שם").click()

        el.wait_for(state="detached", timeout=10000)
        link = page.locator(".ck-toast .ck-toast__link")
        link.wait_for(state="visible")
        assert link.get_attribute("href") == f"/note/{note}"
        assert "רעיונות (2)" in page.locator(".ck-toast").first.inner_text()
        shot(page, "2-moved-toast")
        assert page.js_errors == []

    moved = db.sticky_notes.find_one({"_id": ObjectId(note)})
    assert moved["board_id"] == there and moved["title"] == "רעיונות (2)"
    assert moved["mode"] == "surface"

    # ➕ על לוח היעד, שנפתח מלמעלה בלי גלילה — באותו מסך. הפתק שהועבר נחת בדיוק כמוהו.
    with opened(admin_live_server, chromium_executable, f"/boards/{there}") as page:
        page.locator(".sticky-note-fab").click()
        page.wait_for_function(
            "() => document.querySelectorAll('#boardSurface .sticky-note').length === 3", timeout=10000)
    created = db.sticky_notes.find_one(
        {"board_id": there, "_id": {"$nin": [ObjectId(note)]}, "title": {"$exists": False}})
    assert created is not None
    for field in ("position_x", "position_y", "width", "height"):
        assert moved[field] == created[field], (field, moved[field], created[field])

    # הקישור בהודעה — הקישור הקבוע — נוחת בלוח החדש, עם הפתק ועם השם החדש
    with opened(admin_live_server, chromium_executable, f"/note/{note}") as page:
        page.wait_for_url(f"**/boards/{there}**")
        landed = board_note(page, note)
        # השם הוא ``input`` (``.sticky-note-title``), ולכן נקרא מהערך שלו ולא מהטקסט של הפתק
        assert landed.locator(".sticky-note-title").input_value() == "רעיונות (2)"


def test_restoring_from_the_archive_page(admin_live_server, chromium_executable, db):
    target = insert_board(db, USER, "יעד")
    oid = ObjectId()
    when = datetime.now(timezone.utc) - timedelta(hours=1)
    db.sticky_notes.insert_one({"_id": oid, "user_id": USER, "content": "# בארכיון\nגוף", "title": "בארכיון",
                                "color": "yellow", "width": 320, "height": 240, "archived_at": when,
                                "created_at": when, "updated_at": when})

    with opened(admin_live_server, chromium_executable, "/boards/archive") as page:
        card = page.locator(f'.archive-card[data-note-id="{oid}"]')
        card.wait_for(state="visible", timeout=20000)
        card.click()
        note = page.locator(f'.sticky-note.is-overlay-open[data-note-id="{oid}"]')
        note.wait_for(state="visible", timeout=10000)
        picker = open_picker(page, note, "החזר ללוח")
        assert page.locator(".sticky-board-picker-title").inner_text() == "לאיזה לוח להחזיר את הפתק?"
        picker.locator(".sticky-board-picker-item", has_text="יעד").click()
        card.wait_for(state="detached", timeout=10000)
        assert page.js_errors == []

    stored = db.sticky_notes.find_one({"_id": oid})
    assert "archived_at" not in stored and stored["board_id"] == target and stored["updated_at"] == when.replace(
        microsecond=when.microsecond // 1000 * 1000)


@pytest.mark.parametrize("theme", THEMES)
def test_the_picker_stays_readable_in_every_theme(theme, admin_live_server, chromium_executable, db):
    here = insert_board(db, USER, "כאן")
    insert_board(db, USER, "לוח עם שם ארוך מספיק כדי לבדוק")
    note = insert_note(db, USER, board_id=here, title="שם", content="x")

    with opened(admin_live_server, chromium_executable, f"/boards/{here}") as page:
        page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        picker = open_picker(page, board_note(page, note), "העבר ללוח אחר")
        page.wait_for_timeout(100)
        item = picker.locator(".sticky-board-picker-item").first
        assert contrast(item.locator(".sticky-board-picker-name")) >= 4.5
        assert contrast(item.locator(".sticky-board-picker-count")) >= 4.5
        assert contrast(page.locator(".sticky-board-picker-title")) >= 4.5
        assert contrast(picker.locator(".sticky-archive-cancel")) >= 4.5

        # **ושורת הסטטוס**, כשהרשימה לא נטענה. עד הריוויו היא הייתה ``p``, ו-``dark-mode.css`` צובע כל ``p`` בערכות
        # הכהות — טקסט בהיר על הכרטיס הבהיר. הרשימה נכשלת כאן בכוונה, אחרי שהעמוד עצמו כבר טען את הלוחות.
        page.keyboard.press("Escape")
        picker.wait_for(state="detached")
        page.route("**/api/note-boards", lambda route: route.fulfill(
            status=500, content_type="application/json", body='{"ok": false}'))
        board_note(page, note).locator(".sticky-note-more").click()
        page.locator('.sticky-note-menu-item[aria-label="העבר ללוח אחר"]').click()
        status = page.locator(".sticky-board-picker-status > span")
        status.wait_for(state="visible", timeout=10000)
        assert status.inner_text() == "לא הצלחתי לטעון את הלוחות."
        assert contrast(status) >= 4.5


def test_on_a_phone_the_picker_fits_and_cancel_stays_reachable(admin_live_server, chromium_executable, db):
    here = insert_board(db, USER, "כאן")
    for i in range(25):
        insert_board(db, USER, f"לוח {i:02d}")
    note = insert_note(db, USER, board_id=here, title="שם", content="x", width=200, height=160)

    with opened(admin_live_server, chromium_executable, f"/boards/{here}", PHONE, mobile=True) as page:
        picker = open_picker(page, board_note(page, note), "העבר ללוח אחר")
        box = picker.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= PHONE["width"], box
        assert box["y"] >= 0 and box["y"] + box["height"] <= PHONE["height"], box
        shot(page, "3-phone-picker")
        cancel = picker.locator(".sticky-archive-cancel").bounding_box()
        assert cancel["y"] + cancel["height"] <= PHONE["height"], cancel
        picker.locator(".sticky-archive-cancel").tap()
        picker.wait_for(state="detached")
    assert db.sticky_notes.find_one({"_id": ObjectId(note)})["board_id"] == here
