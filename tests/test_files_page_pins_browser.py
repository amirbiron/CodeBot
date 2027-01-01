"""נעיצת פתקים לעמוד הקבצים בכרומיום, מול הוובאפ האמיתי **ומונגו אמיתי** — הזרימה כולה, כמו שמשתמש עובר בה.

**למה מסד אמיתי:** הזרימה עוברת בין הלוח (📎 בתפריט ⋮) לעמוד הקבצים, וכל אחד מהם קורא את מה שהשני כתב.
כל המודולים של הוובאפ מגיעים למסד דרך ``webapp.app.get_db``, ולכן הוא היחיד שמוחלף — במסד זמני.

**מה נמדד:** נעיצה מהלוח והמתג המסומן; הכרטיס בעמוד הקבצים, הראשון שננעץ ראשון מימין; הפתק שנפתח
מעליו — במרכז, כחלון, עם ``inert`` על התוכן והמיקוד, ו-``Escape`` שמחזיר את המיקוד לכרטיס; הסרה
והעברה לארכיון מתוך הפתק הפתוח; בטלפון — כמה כרטיסים נכנסים ו-"+N" (שנקרא "+N" ולא "N+"), הרשימה שלו,
והנעיצה שנחסמת כשבמסך אין מקום; פס הכותרות בחלון נמוך ובזמן הכרזה; עמוד בלי נעוצים — זהה לעמוד שלפני
השינוי; מצב השגיאה; ושורה שאינה גולשת בשום רוחב.

**מה לא נבדק כאן:** מכשיר אמיתי — זו אמולציה בכרומיום.

מדולג כשאין Chromium, או כשאין שרת מונגו (``mongo_reachable`` מדלג רק על "אין שרת").
"""

from __future__ import annotations

import contextlib
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")
pytest.importorskip("pymongo")

from bson import ObjectId  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _browser_harness import poll  # noqa: E402
from _note_threads_harness import insert_board, mongo_reachable, temp_database  # noqa: E402

import sticky_notes_target as snt  # noqa: E402

pytestmark = pytest.mark.skipif(not mongo_reachable(), reason="דורש MONGODB_URL עם שרת מונגו נגיש")

#: המשתמש של ``admin_live_server`` (``ADMIN_USER_IDS=1``).
USER = 1
FIELD = "files_page_pinned_at"
DESKTOP = {"width": 1280, "height": 800}
PHONE = {"width": 390, "height": 844}
PHONE_LANDSCAPE = {"width": 844, "height": 390}


@pytest.fixture
def db(monkeypatch):
    import webapp.app as app_mod

    with temp_database("codebot_files_pins_browser_") as database:
        monkeypatch.setattr(app_mod, "get_db", lambda: database)
        yield database


@contextlib.contextmanager
def opened(server, executable, path, viewport=DESKTOP, *, local_storage=None, touch=False):
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(executable_path=executable)
        except Exception as exc:  # pragma: no cover - תלוי בסביבה
            pytest.skip(f"אין Chromium זמין: {exc}")
        try:
            context = browser.new_context(viewport=viewport, locale="he-IL", has_touch=touch)
            context.add_cookies([{"name": "session", "value": server.session_cookie,
                                  "domain": "127.0.0.1", "path": "/"}])
            if local_storage:
                script = "".join(f"localStorage.setItem({k!r}, {v!r});" for k, v in local_storage.items())
                context.add_init_script(f"try {{ {script} }} catch (e) {{}}")
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(f"{server.base_url}{path}", wait_until="load")
            page.js_errors = errors
            yield page
        finally:
            browser.close()


def board_note(db, board: str, title: str, *, pinned_minutes=None, y: int = 40, content=None) -> str:
    oid = ObjectId()
    now = datetime.now(timezone.utc)
    body = f"# {title}\nגוף" if content is None else content
    doc = {"_id": oid, "user_id": USER, "board_id": board, "content": body, "title": title,
           "color": "yellow", "mode": "surface", "position_x": 40, "position_y": y, "width": 420, "height": 300,
           "created_at": now, "updated_at": now}
    if pinned_minutes is not None:
        doc[FIELD] = now - timedelta(hours=1) + timedelta(minutes=pinned_minutes)
    db.sticky_notes.insert_one(doc)
    return str(oid)


def card_ids(page) -> list[str]:
    return page.evaluate("() => [...document.querySelectorAll('#filesPageCards > [data-note-id]')]"
                         ".map(c => c.getAttribute('data-note-id'))")


def wait_cards(page, count: int) -> None:
    # ``wait_for_function`` חסום ב-CSP של העמודים (``unsafe-eval``) — התנאי נדגם (``poll``).
    poll(page, f"() => document.querySelectorAll('#filesPageCards > [data-note-id]').length === {count}",
         f"{count} כרטיסים בשורה")


def open_card(page, note_id: str):
    page.locator(f'#filesPageCards [data-note-id="{note_id}"]').click()
    note = page.locator(f'.sticky-note.is-overlay-open[data-note-id="{note_id}"]')
    note.wait_for(state="visible", timeout=10000)
    note.evaluate("e => Promise.all(e.getAnimations().map(a => a.finished))")
    return note


def menu_item(page, note, item: str):
    note.locator(".sticky-note-more").click()
    return page.locator(f'.sticky-note-menu-item[data-menu-item="{item}"]')


def test_pin_from_the_board_and_open_it_on_the_files_page(db, admin_live_server, chromium_executable):
    board = insert_board(db, USER)
    first = board_note(db, board, "ראשון", pinned_minutes=0, y=40)
    second = board_note(db, board, "שני", y=400)

    with opened(admin_live_server, chromium_executable, f"/boards/{board}") as page:
        note = page.locator(f'.sticky-note[data-note-id="{second}"]')
        note.wait_for(state="visible", timeout=10000)
        item = menu_item(page, note, "files-page-pin")
        assert item.get_attribute("role") == "menuitemcheckbox"
        assert item.get_attribute("aria-checked") == "false"
        item.click()
        poll(page, "() => !!document.querySelector('.ck-toast')", "הודעה")
        assert isinstance(db.sticky_notes.find_one({"_id": ObjectId(second)})[FIELD], datetime)
        assert menu_item(page, note, "files-page-pin").get_attribute("aria-checked") == "true"
        assert page.js_errors == []

    with opened(admin_live_server, chromium_executable, "/files") as page:
        wait_cards(page, 2)
        assert card_ids(page) == [first, second], "הראשון שננעץ ראשון"
        # מימין לשמאל: הראשון קרוב לכותרת, כלומר מימין לשני
        rights = page.evaluate("() => [...document.querySelectorAll('#filesPageCards > [data-note-id]')]"
                               ".map(c => c.getBoundingClientRect().right)")
        assert rights[0] > rights[1]
        stored_before = db.sticky_notes.find_one({"_id": ObjectId(first)})

        el = open_card(page, first)
        info = page.evaluate("""() => {
            const n = document.querySelector('.sticky-note.is-overlay-open'); const r = n.getBoundingClientRect();
            return {role: n.getAttribute('role'), left: r.left, width: r.width, vw: innerWidth,
                    inert: document.querySelector('main.main-content').inert, focused: document.activeElement === n,
                    pin: !!n.querySelector('.sticky-note-pin')};
        }""")
        assert info["role"] == "dialog" and info["inert"] is True and info["focused"] is True
        assert abs(info["left"] - (info["vw"] - info["width"]) / 2) <= 1, info
        assert info["width"] == 420, "הגודל השמור"
        assert info["pin"] is False, "אין 📌 בפתק שנפתח מעל עמוד"
        items = menu_item(page, el, "files-page-pin")
        assert items.get_attribute("aria-checked") == "true"
        page.keyboard.press("Escape")   # התפריט
        page.keyboard.press("Escape")   # הפתק
        poll(page, "() => document.getElementById('filesPageNoteOverlay').hidden", "השכבה נסגרה")
        page.wait_for_timeout(300)
        state = page.evaluate("() => ({inert: document.querySelector('main.main-content').inert, "
                              "focus: document.activeElement && document.activeElement.getAttribute('data-note-id')})")
        assert state == {"inert": False, "focus": first}, state
        stored_after = db.sticky_notes.find_one({"_id": ObjectId(first)})
        # הפתיחה מעל העמוד אינה נוגעת במקום של הפתק בלוח ובמצב שלו
        for key in ("position_x", "position_y", "mode", "board_id"):
            assert stored_after.get(key) == stored_before.get(key), key
        assert page.js_errors == []


def test_unpin_and_archive_from_the_opened_note_take_the_card_down(db, admin_live_server, chromium_executable):
    board = insert_board(db, USER)
    a = board_note(db, board, "להסרה", pinned_minutes=0)
    b = board_note(db, board, "לארכיון", pinned_minutes=1)

    with opened(admin_live_server, chromium_executable, "/files") as page:
        wait_cards(page, 2)
        el = open_card(page, a)
        menu_item(page, el, "files-page-pin").click()
        wait_cards(page, 1)
        assert card_ids(page) == [b]
        assert FIELD not in db.sticky_notes.find_one({"_id": ObjectId(a)})
        assert db.sticky_notes.find_one({"_id": ObjectId(a)})["board_id"] == board, "נשאר בלוח"
        assert page.evaluate("() => document.getElementById('filesPageNoteOverlay').hidden") is True
        # המיקוד עבר לכרטיס שנשאר. השורה נבנתה מחדש בהסרה, ולכן אלמנט השכן שנשמר לפניה כבר לא היה
        # ב-DOM — ועד התיקון המיקוד נפל ל-``body``.
        assert page.evaluate(
            "() => document.activeElement && document.activeElement.getAttribute('data-note-id')"
        ) == b

        el = open_card(page, b)
        menu_item(page, el, "archive").click()
        poll(page, "() => document.getElementById('filesPageNotes').hidden", "האזור ירד")
        stored = db.sticky_notes.find_one({"_id": ObjectId(b)})
        assert isinstance(stored.get("archived_at"), datetime) and FIELD not in stored
        assert page.js_errors == []


def test_a_colour_picked_on_the_opened_note_is_thrown_above_it(db, admin_live_server, chromium_executable):
    """🎨 בפתק שנפתח מעל עמוד הקבצים: הטיפה שעפה אל הפתק מצוירת מעליו ומעל הרקע המעומעם — השכבה של הזריקה מעל
    ``.note-overlay`` (``drop_is_on_top`` ב-``tests/test_sticky_note_paint_browser.py``)."""
    from test_sticky_note_paint_browser import drop_is_on_top

    board = insert_board(db, USER)
    a = board_note(db, board, "לצביעה", pinned_minutes=0)
    with opened(admin_live_server, chromium_executable, "/files") as page:
        wait_cards(page, 1)
        el = open_card(page, a)
        el.locator(".sticky-note-color").click()
        page.locator('.sticky-color-modal .sticky-color-swatch[data-color-id="pink_light"]').click()
        seen = drop_is_on_top(page)
        assert seen["ok"], seen
        assert page.js_errors == []


def stored(page, db, note_id: str, check, what: str) -> None:
    """מחכה שהמסמך במסד יקיים את ``check`` — השמירה יוצאת אחרי ה-``blur``, ברקע — ונכשל עם ``what``."""
    for _ in range(100):
        doc = db.sticky_notes.find_one({"_id": ObjectId(note_id)})
        if doc and check(doc):
            return
        page.wait_for_timeout(100)
    raise AssertionError(f"{what}: {db.sticky_notes.find_one({'_id': ObjectId(note_id)})}")


#: נקודה על הרקע של השכבה, הרחק מהפתק שבמרכז המסך.
BACKDROP_POINT = (12, DESKTOP["height"] - 12)

#: מה שבמיקוד ומה שמוצג בפתק הפתוח — מתוך מה שהדפדפן מצייר, ולא מהרשומה של המנהל.
NOTE_STATE_JS = """e => ({
  open: e.isConnected && !document.getElementById('filesPageNoteOverlay').hidden,
  focusOnNote: document.activeElement === e,
  viewShown: !e.querySelector('.sticky-note-tasks').hidden,
  editingTitle: e.classList.contains('is-editing-title'),
})"""


@pytest.mark.parametrize("touch", [False, True], ids=["mouse", "touch"])
def test_a_tap_on_the_backdrop_while_editing_leaves_editing_and_a_second_one_closes(
        db, admin_live_server, chromium_executable, touch):
    """בעריכה, הנגיעה הראשונה ברקע יוצאת לתצוגה — עם השמירה הרגילה — והפתק נשאר פתוח; השנייה סוגרת.
    עד התיקון כל נגיעה ברקע סגרה את הפתק, ולא הייתה דרך לראות את התצוגה בנגיעה אחת. **גם במגע**
    (``touchscreen.tap``, כמו בטאבלט): שם הדפדפן מעביר את הפוקוס בסדר אחר מעכבר."""
    board = insert_board(db, USER)
    a = board_note(db, board, "עריכה", pinned_minutes=0)

    def tap_backdrop(page):
        if touch:
            page.touchscreen.tap(*BACKDROP_POINT)
        else:
            page.mouse.click(*BACKDROP_POINT)

    with opened(admin_live_server, chromium_executable, "/files", touch=touch) as page:
        wait_cards(page, 1)
        note = open_card(page, a)
        if touch:
            note.locator(".sticky-note-tasks").tap()
        else:
            note.locator(".sticky-note-tasks").click()
        poll(page, "() => document.activeElement && document.activeElement.classList.contains('sticky-note-content')",
             "נכנסו לעריכה")
        page.keyboard.press("End")
        page.keyboard.type(" נוסף")

        tap_backdrop(page)
        state = note.evaluate(NOTE_STATE_JS)
        assert state == {"open": True, "focusOnNote": True, "viewShown": True, "editingTitle": False}, state
        stored(page, db, a, lambda d: d["content"].endswith(" נוסף"), "היציאה מעריכה שמרה את התוכן")

        tap_backdrop(page)
        note.wait_for(state="detached", timeout=10000)
        assert page.evaluate("() => document.getElementById('filesPageNoteOverlay').hidden") is True
        assert page.js_errors == []


def test_a_plain_text_note_and_the_title_also_leave_editing_first(db, admin_live_server, chromium_executable):
    """הכרעת המשתמש: גם בפתק טקסט רגיל, שאין לו תצוגה מרונדרת, וגם בעריכת השם — נגיעה אחת אינה סוגרת."""
    board = insert_board(db, USER)
    a = board_note(db, board, "רגיל", pinned_minutes=0, content="שורה רגילה בלי מארקדאון")

    with opened(admin_live_server, chromium_executable, "/files") as page:
        wait_cards(page, 1)
        note = open_card(page, a)
        note.locator(".sticky-note-content").click()
        page.mouse.click(*BACKDROP_POINT)
        state = note.evaluate(NOTE_STATE_JS)
        assert (state["open"], state["focusOnNote"]) == (True, True), state

        note.locator(".sticky-note-edit-title").click()
        poll(page, "() => document.activeElement && document.activeElement.classList.contains('sticky-note-title')",
             "נכנסו לעריכת השם")
        page.keyboard.press("End")
        page.keyboard.type(" חדש")
        page.mouse.click(*BACKDROP_POINT)
        state = note.evaluate(NOTE_STATE_JS)
        assert (state["open"], state["editingTitle"], state["focusOnNote"]) == (True, False, True), state
        stored(page, db, a, lambda d: d.get("title") == "רגיל חדש", "השם נשמר")

        page.mouse.click(*BACKDROP_POINT)
        note.wait_for(state="detached", timeout=10000)
        assert page.js_errors == []


def test_on_a_phone_the_row_shows_what_fits_and_plus_n_opens_the_rest(db, admin_live_server, chromium_executable):
    board = insert_board(db, USER)
    ids = [board_note(db, board, f"נעוץ {i}", pinned_minutes=i) for i in range(4)]

    with opened(admin_live_server, chromium_executable, "/files", PHONE) as page:
        wait_cards(page, 1)
        more = page.locator("#filesPageCards .files-page-more")
        assert more.inner_text() == "+3"
        # "+N" ולא "N+": הטקסט נקרא משמאל לימין גם במסמך RTL
        first_char_left = page.evaluate("""() => {
            const b = document.querySelector('#filesPageCards .files-page-more'); const r = document.createRange();
            r.setStart(b.firstChild, 0); r.setEnd(b.firstChild, 1); const plus = r.getBoundingClientRect().left;
            r.setStart(b.firstChild, 1); r.setEnd(b.firstChild, 2); return plus < r.getBoundingClientRect().left;
        }""")
        assert first_char_left is True
        assert page.evaluate("() => { const r = document.getElementById('filesPageCards'); return r.scrollWidth <= r.clientWidth; }")
        more.click()
        listed = page.evaluate("() => [...document.querySelectorAll('.files-page-more-list [data-note-id]')]"
                               ".map(c => c.getAttribute('data-note-id'))")
        assert listed == ids[1:]
        page.locator(f'.files-page-more-list [data-note-id="{ids[2]}"]').click()
        page.locator(f'.sticky-note.is-overlay-open[data-note-id="{ids[2]}"]').wait_for(state="visible", timeout=10000)
        stored = page.evaluate("() => Number(localStorage.getItem('sticky-notes:files-page-row-width'))")
        assert 300 < stored < 390, stored
        assert page.js_errors == []


def test_a_phone_with_no_room_cannot_pin_another_note(db, admin_live_server, chromium_executable):
    """שני כרטיסים נכנסים בשורה בטלפון: אחרי שהעמוד מדד אותה, נעיצה שלישית מהטלפון נחסמת — ומהמחשב לא."""
    board = insert_board(db, USER)
    for i in range(2):
        board_note(db, board, f"נעוץ {i}", pinned_minutes=i, y=40 + i * 340)
    third = board_note(db, board, "שלישי", y=760)

    with opened(admin_live_server, chromium_executable, "/files", PHONE) as page:
        wait_cards(page, 2)
        page.goto(f"{admin_live_server.base_url}/boards/{board}", wait_until="load")
        note = page.locator(f'.sticky-note[data-note-id="{third}"]')
        note.wait_for(state="attached", timeout=10000)
        note.scroll_into_view_if_needed()
        menu_item(page, note, "files-page-pin").click()
        poll(page, "() => !!document.querySelector('.ck-toast')", "הודעה")
        toast = page.evaluate("() => document.querySelector('.ck-toast').textContent")
        assert "במסך הזה" in toast, toast
        assert FIELD not in db.sticky_notes.find_one({"_id": ObjectId(third)})

    with opened(admin_live_server, chromium_executable, f"/boards/{board}") as page:
        note = page.locator(f'.sticky-note[data-note-id="{third}"]')
        note.wait_for(state="visible", timeout=10000)
        menu_item(page, note, "files-page-pin").click()
        poll(page, "() => !!document.querySelector('.ck-toast')", "הודעה")
        assert isinstance(db.sticky_notes.find_one({"_id": ObjectId(third)})[FIELD], datetime)


def test_a_short_window_and_an_announcement_turn_the_cards_into_a_strip(db, admin_live_server, chromium_executable):
    board = insert_board(db, USER)
    for i in range(3):
        board_note(db, board, f"נעוץ {i}", pinned_minutes=i)

    with opened(admin_live_server, chromium_executable, "/files", PHONE_LANDSCAPE) as page:
        wait_cards(page, 3)
        assert page.evaluate("() => document.getElementById('filesPageNotes').dataset.mode") == "strip"
        heights = page.evaluate("() => [...document.querySelectorAll('#filesPageCards > [data-note-id]')]"
                                ".map(c => Math.round(c.getBoundingClientRect().height))")
        assert max(heights) < 40, heights

    db.announcements.insert_one({"text": "הכרזה לבדיקה", "is_active": True, "paths": ["/files"],
                                 "updated_at": datetime.now(timezone.utc)})
    with opened(admin_live_server, chromium_executable, "/files") as page:
        poll(page, "() => document.getElementById('announcementBanner').getAttribute('aria-hidden') === 'false'",
             "ההכרזה מוצגת")
        poll(page, "() => document.getElementById('filesPageNotes').dataset.mode === 'strip'", "פס כותרות")


def test_without_pins_the_page_looks_like_before(db, admin_live_server, chromium_executable):
    """נמדד על הקוד שלפני הפתקים הנעוצים באותו מסך (1280×800): הכותרת 103–162, והחיפוש מתחיל ב-194. מינואר 2027 הכול 4 פיקסלים
    למטה: הכפתורים בסרגל העליון ב-Heebo ולא ב-Arial, ולכן הוא גבוה יותר."""
    with opened(admin_live_server, chromium_executable, "/files") as page:
        page.wait_for_timeout(800)
        box = page.evaluate("""() => {
            const t = document.querySelector('h1.page-title').getBoundingClientRect();
            const s = document.querySelector('.search-and-filters').getBoundingClientRect();
            return {hidden: document.getElementById('filesPageNotes').hidden, top: Math.round(t.top),
                    bottom: Math.round(t.bottom), search: Math.round(s.top)};
        }""")
        assert box == {"hidden": True, "top": 107, "bottom": 166, "search": 198}, box
        assert page.evaluate("() => !!document.getElementById('hw-font')") is False, "הגופן לא נטען בלי כרטיסים"


def test_a_failed_load_says_so_and_retry_brings_the_cards(db, admin_live_server, chromium_executable):
    board = insert_board(db, USER)
    note = board_note(db, board, "נעוץ", pinned_minutes=0)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chromium_executable)
        try:
            context = browser.new_context(viewport=DESKTOP, locale="he-IL")
            context.add_cookies([{"name": "session", "value": admin_live_server.session_cookie,
                                  "domain": "127.0.0.1", "path": "/"}])
            page = context.new_page()
            page.route("**/api/sticky-notes/files-page", lambda route: route.fulfill(status=500, body="{}"))
            page.goto(f"{admin_live_server.base_url}/files", wait_until="load")
            page.locator('[data-testid="files-notes-state-error"]').wait_for(state="visible", timeout=10000)
            # טקסט על רקע העמוד יורש את צבע העמוד — כמו הכותרת שלידו
            same = page.evaluate("() => getComputedStyle(document.getElementById('filesPageNotesError')).color === "
                                 "getComputedStyle(document.querySelector('h1.page-title')).color")
            assert same is True
            page.unroute("**/api/sticky-notes/files-page")
            page.locator("#filesPageNotesRetry").click()
            wait_cards(page, 1)
            assert card_ids(page) == [note]
            assert page.locator('[data-testid="files-notes-state-error"]').is_hidden()
        finally:
            browser.close()


@pytest.mark.parametrize("width", [390, 768, 1024, 1366])
def test_the_row_never_overflows(db, admin_live_server, chromium_executable, width):
    """כמה פתקים שמשתמש יכול לנעוץ לכל היותר (``MAX_FILES_PAGE_PINNED_NOTES``) — המקרה הגרוע לשורה."""
    board = insert_board(db, USER)
    for i in range(snt.MAX_FILES_PAGE_PINNED_NOTES):
        board_note(db, board, f"נעוץ עם שם ארוך מאוד שנחתך {i}", pinned_minutes=i)

    with opened(admin_live_server, chromium_executable, "/files", {"width": width, "height": 900}) as page:
        poll(page, "() => document.querySelectorAll('#filesPageCards > *').length > 0", "השורה נבנתה")
        page.wait_for_timeout(300)
        result = page.evaluate("""() => {
            const r = document.getElementById('filesPageCards'); const box = r.getBoundingClientRect();
            const kids = [...r.children].map(c => c.getBoundingClientRect());
            return {overflow: r.scrollWidth - r.clientWidth,
                    inside: kids.every(k => k.left >= box.left - 0.5 && k.right <= box.right + 0.5),
                    font: getComputedStyle(document.querySelector('#filesPageCards .archive-card-title')).fontFamily};
        }""")
        assert result["overflow"] <= 0 and result["inside"], result
        assert "Gveret Levin" in result["font"]


# ---------------------------------------------------------------------------
# "עצר ומחכה לך" על כרטיס נעוץ
# ---------------------------------------------------------------------------
#
# הכרטיס הסגור דופק כשבפתק שרשור שסוכן עצר בו ומחכה לתשובה (``blocked_on_user`` מ-``GET /api/sticky-notes/files-page``,
# ``markKnock`` ב-``note-cards.js``): נקודה אדומה בפינה השמאלית של הפס העליון, והחותמת "הוחלט בלעדיך" לידה. בפס
# הכותרות וברשימה של "+N" — בלי סימון. הנקודה דופקת בשעון של הבועות (``window.StickyNotesKnock.align``).

import note_threads as nt  # noqa: E402

AGENT = nt.agent_author(client="claude-code", working_on="מיגרציה של הטבלה")
STAMP_LABEL = "יש בפתק החלטות שהתקבלו בלעדיך"
KNOCK_LABEL = "עצר ומחכה לך"

#: כל אנימציה שנגמרת (כניסה, מעבר) נגמרה. **ולא "רק הדפיקות רצות"**: בעמוד הקבצים רצות כל הזמן גם אנימציות שאינן
#: של השינוי — הריחוף של החותמת על הכרטיס, הספינר, אייקון השאלות — ולכן התנאי הוא על מה שאמור להיגמר.
SETTLED_JS = """() => !document.getAnimations().some(a => a.playState === 'running'
    && a.effect.getComputedTiming().iterations !== Infinity)"""

#: הכרטיס, הפס, הנקודה והחותמת — **במחצית המחזור**, כשהנקודה במנוחה (בלי ``scale``), ואחר כך האנימציה חוזרת לשעון
#: המשותף (``startTime = 0``, כמו ש-``alignKnocks`` מציב). מה שהאנימציה הייתה לפני כן נקרא קודם.
KNOCK_CARD_JS = """(nid) => {
  const card = document.querySelector(`#filesPageCards [data-note-id="${nid}"]`);
  const dot = card.querySelector('.files-page-card-knock');
  const anims = dot ? dot.getAnimations().map(a => ({name: a.animationName, state: a.playState, start: a.startTime,
    duration: a.effect.getComputedTiming().duration})) : [];
  if (dot) for (const a of dot.getAnimations()) a.currentTime = a.effect.getComputedTiming().duration / 2;
  const r = (n) => { if (!n) return null; const b = n.getBoundingClientRect();
    return {left: b.left, top: b.top, right: b.right, bottom: b.bottom, width: b.width, height: b.height}; };
  const cs = dot && getComputedStyle(dot);
  const out = {card: r(card), band: r(card.querySelector('.archive-card-band')), dot: r(dot),
    stamp: r(card.querySelector('.files-page-card-stamp')), anims, label: card.getAttribute('aria-label'),
    ariaHidden: dot && dot.getAttribute('aria-hidden'), fill: cs && cs.backgroundColor,
    ring: cs && cs.borderTopColor, paper: getComputedStyle(card).backgroundColor,
    dir: getComputedStyle(card).direction};
  if (dot) for (const a of dot.getAnimations()) a.startTime = 0;
  return out;
}"""

KNOCKING_JS = ("() => document.getAnimations()"
               ".filter(a => String(a.animationName || '').startsWith('sticky-knock')).length")


def blocked_thread(db, note_id: str) -> None:
    """שרשור שהתגובה היחידה בו של סוכן שסימן אותה "עצר ומחכה לך" — כמו ש-``codekeeper_comment_note`` כותב."""
    res = nt.create_thread(db[nt.NOTE_THREADS_COLLECTION], user_id=USER, note_id=note_id, author=AGENT,
                           body="לפני שאמשיך: למחוק את הטבלה הישנה, או להשאיר גיבוי?", blocks_on_user=True)
    assert res["ok"], res


def test_a_pinned_card_with_a_blocked_thread_knocks_in_the_left_corner_of_its_band(
        db, admin_live_server, chromium_executable):
    """נקודה בגודל של הבועות (10px ועוד טבעת 2px בצבע הנייר), צמודה לראש הכרטיס — בגובה הפס כולו — ו-10px מהקצה
    השמאלי; החותמת "הוחלט בלעדיך", כשגם היא דולקת, לצידה ולא עליה. שני כרטיסים שדופקים — בשעון אחד. כרטיס בלי שרשור
    שעצר — בלי נקודה. השם הנגיש אומר את שני הסימונים, והנקודה עצמה מוסתרת מקוראי מסך. בתנועה מופחתת — שקטה."""
    board = insert_board(db, USER)
    both = board_note(db, board, "גם וגם", pinned_minutes=0)
    knock = board_note(db, board, "רק מחכה", pinned_minutes=1, y=380)
    plain = board_note(db, board, "שקט", pinned_minutes=2, y=720)
    db.sticky_notes.update_one({"_id": ObjectId(both)}, {"$set": {
        snt.DECISION_STAMP_FIELD: datetime.now(timezone.utc),
        snt.DECISION_STAMP_ID_FIELD: snt.new_decision_stamp_id(),
    }})
    blocked_thread(db, both)
    blocked_thread(db, knock)

    with opened(admin_live_server, chromium_executable, "/files") as page:
        wait_cards(page, 3)
        poll(page, SETTLED_JS, "כל מה שנגמר — נגמר")
        a, b, c = (page.evaluate(KNOCK_CARD_JS, nid) for nid in (both, knock, plain))

        assert a["dir"] == "rtl", a
        assert a["dot"] is not None and b["dot"] is not None, ("אין נקודה על כרטיס של פתק שעצר", a, b)
        # 10px ועוד טבעת של 2px מכל צד — 14px, בדיוק גובה הפס. הפס (שהנקודה ממוקמת בתוכו) מתחיל בתוך המסגרת של
        # הכרטיס (1px), ולכן המדידה מול הפס.
        assert abs(a["dot"]["width"] - 14) < 0.5 and abs(a["dot"]["height"] - 14) < 0.5, a
        assert abs(a["dot"]["top"] - a["band"]["top"]) < 0.5, a
        assert abs(a["dot"]["bottom"] - a["band"]["bottom"]) < 0.5, a
        assert a["band"]["top"] - a["card"]["top"] <= 1, ("הפס בראש הכרטיס", a)
        assert abs(a["dot"]["left"] - a["band"]["left"] - 10) < 0.5, ("10px מהקצה השמאלי", a)
        assert a["fill"] == "rgb(255, 93, 79)", a
        assert a["ring"] == a["paper"], ("הטבעת בצבע הנייר של הכרטיס", a)
        # החותמת לצד הנקודה, מימין לה, ולא עליה
        assert a["stamp"]["left"] >= a["dot"]["right"] + 5, a
        assert a["ariaHidden"] == "true", a
        assert a["label"] == f"גם וגם — {KNOCK_LABEL} — {STAMP_LABEL}", a

        for card in (a, b):
            expected = {"name": "sticky-knock-dot", "state": "running", "start": 0, "duration": 6000}
            assert card["anims"] == [expected], card
        assert b["label"] == f"רק מחכה — {KNOCK_LABEL}", b
        assert b["stamp"] is None, b
        assert c["dot"] is None and c["anims"] == [] and c["label"] is None, c
        assert page.js_errors == []

        page.emulate_media(reduced_motion="reduce")
        assert page.evaluate(KNOCKING_JS) == 0
        assert page.evaluate(f"() => getComputedStyle(document.querySelector('[data-note-id=\"{both}\"] "
                             ".files-page-card-knock')).animationName") == "none"


def test_the_strip_and_the_plus_n_list_carry_no_knock(db, admin_live_server, chromium_executable):
    """בפס הכותרות (חלון נמוך) ובטלפון, שבו הכרטיס שעצר — השלישי — מאחורי "+N": אין נקודה גלויה ואין דפיקה — לא על
    הכרטיס, לא על "+N" ולא על השורה שלו ברשימה. השם הנגיש של הכרטיס עדיין אומר "עצר ומחכה לך"."""
    board = insert_board(db, USER)
    board_note(db, board, "שקט", pinned_minutes=0)
    board_note(db, board, "גם שקט", pinned_minutes=1, y=380)
    waiting = board_note(db, board, "מחכה", pinned_minutes=2, y=720)
    blocked_thread(db, waiting)

    with opened(admin_live_server, chromium_executable, "/files", PHONE_LANDSCAPE) as page:
        wait_cards(page, 3)
        assert page.evaluate("() => document.getElementById('filesPageNotes').dataset.mode") == "strip"
        poll(page, SETTLED_JS, "כל מה שנגמר — נגמר")
        assert page.evaluate(KNOCKING_JS) == 0
        chip = page.evaluate("""(nid) => { const c = document.querySelector(`#filesPageCards [data-note-id="${nid}"]`);
            const d = c.querySelector('.files-page-card-knock');
            return {visible: !!d && d.getBoundingClientRect().width > 0, label: c.getAttribute('aria-label')}; }""",
                             waiting)
        assert chip == {"visible": False, "label": f"מחכה — {KNOCK_LABEL}"}, chip

    with opened(admin_live_server, chromium_executable, "/files", PHONE) as page:
        poll(page, "() => !!document.querySelector('#filesPageCards .files-page-more')", "+N בשורה")
        assert waiting not in card_ids(page)
        more = page.locator("#filesPageCards .files-page-more")
        poll(page, SETTLED_JS, "כל מה שנגמר — נגמר")
        assert page.evaluate(KNOCKING_JS) == 0
        more_marked = page.evaluate("() => { const m = document.querySelector('#filesPageCards .files-page-more');"
                                    " return !!m.querySelector('.files-page-card-knock')"
                                    " || m.getAnimations().length > 0; }")
        assert more_marked is False
        more.click()
        page.locator(f'.files-page-more-list [data-note-id="{waiting}"]').wait_for(state="visible", timeout=10000)
        poll(page, SETTLED_JS, "הרשימה נפתחה")
        assert page.evaluate(KNOCKING_JS) == 0
        listed = page.evaluate("""(nid) => {
            const c = document.querySelector(`.files-page-more-list [data-note-id="${nid}"]`);
            const d = c.querySelector('.files-page-card-knock');
            return {visible: !!d && d.getBoundingClientRect().width > 0, label: c.getAttribute('aria-label')}; }""",
                               waiting)
        assert listed == {"visible": False, "label": f"מחכה — {KNOCK_LABEL}"}, listed
        assert page.js_errors == []
