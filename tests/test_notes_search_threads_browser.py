"""עמוד חיפוש הפתקים בכרומיום — תוצאה שנמצאה בתגובה בשרשור, כמו שמשתמש רואה אותה.

**שני חלקים, ובכוונה.**

*הממשק מול תשובה ידועה.* ה-API של החיפוש מוחלף בתשובה קבועה (``page.route``), והעמוד האמיתי — עם
``notes_search.js``, ``text-highlight.js`` ו-``notes-search.css`` כמו שהם נטענים מהתבנית — מצייר
אותה. כאן נמדד מה שרק דפדפן רואה: שה"שרשור" יושב בתחתית התוצאה, שהמילה מודגשת בקטע, שהקו של הבלוק
בצד הימני בעמוד RTL (``border-inline-start``), שהקישור הוא זה שהשרת בנה, שהרמז "המילה מופיעה בהמשך
הפתק" אינו מוצג על פתק שנמצא רק בתגובה, ושההודעה מופיעה כשהתגובות לא נבדקו. העמוד עצמו אינו ניגש
למסד (``webapp/routes/notes_search.py``), ולכן החלק הזה אינו צריך מונגו.

*מקצה לקצה.* מול השרת והמסד האמיתיים: תגובה שנכתבה דרך ``note_threads`` נמצאת בעמוד. מדולג כשאין
שרת מונגו (``mongo_reachable`` מדלג רק על "אין שרת").
"""

from __future__ import annotations

import contextlib
import json
import os

import pytest

pytest.importorskip("playwright", reason="playwright אינו מותקן")

from playwright.sync_api import expect, sync_playwright  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _browser_harness import open_admin_page  # noqa: E402
from _note_threads_harness import insert_board, insert_note, mongo_reachable, temp_database  # noqa: E402

import note_threads as nt  # noqa: E402

#: המשתמש של ``admin_live_server`` (``ADMIN_USER_IDS=1``).
USER = 1
TABLET = {"width": 1024, "height": 1366}
WORD = "מיגרציה"

#: לשם צילומי מסך שמצורפים ל-PR — תיקייה זמנית בלבד, ולעולם לא בעץ הקוד (כמו ``ARCHIVE_SHOTS_DIR``).
SHOTS = os.environ.get("NOTES_SEARCH_SHOTS_DIR", "").strip()


def shot(page, name: str) -> None:
    if SHOTS:
        page.locator(".notes-search-results").screenshot(path=os.path.join(SHOTS, f"{name}.png"))


@contextlib.contextmanager
def search_page(server, executable, answer: dict | None = None, *, q: str = WORD):
    """עמוד החיפוש, פתוח על ``q``. ``answer`` — התשובה שה-API מחזיר; ``None`` — ה-API האמיתי."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=executable)
        try:
            page, _touch = open_admin_page(browser, server, "/notes/search", viewport=TABLET)
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            if answer is not None:
                page.route("**/api/sticky-notes/search?*", lambda route: route.fulfill(
                    status=200, content_type="application/json", body=json.dumps(answer)))
            page.goto(f"{server.base_url}/notes/search?q={q}", wait_until="load")
            page.js_errors = errors
            yield page
        finally:
            browser.close()


def _hit(note_id: str, **over) -> dict:
    hit = {"id": note_id, "url": f"/note/{note_id}", "title": "", "preview": "תחילת הגוף בלי המילה",
           "preview_truncated": True, "body_match": False, "thread_match": None, "color": "#ffffcc",
           "color_id": "yellow", "updated_at": None, "target": "board", "board_id": "b1"}
    hit.update(over)
    return hit


def _answer(*hits: dict, **over) -> dict:
    answer = {"ok": True, "query": WORD, "color_id": "", "include_archived": False, "count": len(hits),
              "truncated": False, "results": list(hits)}
    answer.update(over)
    return answer


THREAD = {"thread_id": "6a8cfe7e35f97a799c443650", "status": "open", "snippet": f"הוחלט על {WORD} ביום שני",
          "snippet_cut_start": True, "snippet_cut_end": False}


def test_a_comment_hit_shows_the_thread_at_the_bottom_with_the_word_highlighted(admin_live_server, chromium_executable):
    """"שרשור" בתחתית התוצאה, הקטע עם המילה מודגשת, הקו בצד הימני (RTL), והקישור — שהשרת בנה, עם
    השרשור — הוא מה שהתוצאה פותחת. והרמז "המילה מופיעה בהמשך הפתק" אינו מוצג: המילה אינה בגוף."""
    url = "/note/6a8cfe7e35f97a799c443601?thread=6a8cfe7e35f97a799c443650"
    answer = _answer(_hit("6a8cfe7e35f97a799c443601", url=url, thread_match=THREAD))

    with search_page(admin_live_server, chromium_executable, answer) as page:
        thread = page.get_by_test_id("notes-search-thread-open")
        expect(thread).to_have_count(1, timeout=10000)
        link = page.locator(".notes-search-link")
        assert link.get_attribute("href") == url
        # הבלוק הוא הילד האחרון של גוף התוצאה — "בתחתית".
        assert link.locator(".notes-search-body > :last-child").get_attribute("data-testid") == \
            "notes-search-thread-open"
        assert thread.locator(".notes-search-thread-label").inner_text() == "שרשור"
        assert thread.locator(".notes-search-thread-snippet").inner_text() == f"…הוחלט על {WORD} ביום שני"
        assert thread.locator("mark.notes-search-mark").all_inner_texts() == [WORD]
        assert page.locator(".notes-search-hint").count() == 0
        # ``border-inline-start`` בעמוד RTL — הצד הימני, ולא השמאלי.
        widths = thread.evaluate("e => { const s = getComputedStyle(e);"
                                 " return [s.borderRightWidth, s.borderLeftWidth]; }")
        assert widths == ["2px", "0px"], widths
        shot(page, "1-thread-open")
        assert page.js_errors == []


def test_a_resolved_thread_says_so_and_a_body_hit_keeps_the_hint(admin_live_server, chromium_executable):
    """שרשור סגור — "שרשור · סגור". ופתק שהגוף שלו תאם, מעבר ל-200 התווים, עדיין מקבל את הרמז —
    עוגן: הרמז לא נעלם לגמרי, הוא רק כבר לא מופיע על פתק שנמצא בתגובה."""
    answer = _answer(
        _hit("6a8cfe7e35f97a799c443601", thread_match={**THREAD, "status": "resolved"}),
        _hit("6a8cfe7e35f97a799c443602", body_match=True),
    )

    with search_page(admin_live_server, chromium_executable, answer) as page:
        expect(page.get_by_test_id("notes-search-thread-resolved")).to_have_count(1, timeout=10000)
        assert page.get_by_test_id("notes-search-thread-resolved").locator(
            ".notes-search-thread-label").inner_text() == "שרשור · סגור"
        hints = page.locator(".notes-search-hint")
        assert hints.count() == 1
        assert hints.first.evaluate("e => e.closest('a').getAttribute('href')") == "/note/6a8cfe7e35f97a799c443602"
        shot(page, "2-thread-resolved-and-body-hint")
        assert page.js_errors == []


def test_when_the_comments_were_not_searched_the_page_says_so(admin_live_server, chromium_executable):
    """הכרעת המשתמש: תוצאות בלי השרשורים, עם הודעה בעמוד."""
    answer = _answer(_hit("6a8cfe7e35f97a799c443602", body_match=True), threads_unavailable=True)

    with search_page(admin_live_server, chromium_executable, answer) as page:
        msg = page.locator("#noteSearchMsg")
        expect(msg).to_contain_text("לא ניתן היה לחפש הפעם בתגובות שבשרשורים", timeout=10000)
        assert msg.inner_text().startswith("נמצאו 1 פתקים.")
        assert page.js_errors == []


@pytest.fixture
def db(monkeypatch):
    if not mongo_reachable():
        pytest.skip("דורש MONGODB_URL עם שרת מונגו נגיש")
    import webapp.app as app_mod

    with temp_database("codebot_search_threads_browser_") as database:
        monkeypatch.setattr(app_mod, "get_db", lambda: database)
        yield database


def test_end_to_end_a_comment_written_on_a_note_is_found_on_the_page(admin_live_server, chromium_executable, db):
    """מול השרת והמסד האמיתיים: תגובה שנכתבה דרך הכותב היחיד לאוסף נמצאת בעמוד, עם הקטע, והקישור
    פותח את השרשור. עוגן: פתק בלי המילה, לא בגוף ולא בתגובה, אינו ברשימה."""
    board = insert_board(db, USER)
    note = insert_note(db, USER, board_id=board, content="גוף בלי המילה")
    insert_note(db, USER, board_id=board, content="גם כאן בלי")
    created = nt.create_thread(db[nt.NOTE_THREADS_COLLECTION], user_id=USER, note_id=note,
                               author=nt.user_author(), body=f"הוחלט על {WORD}")
    assert created["ok"] is True, created

    with search_page(admin_live_server, chromium_executable) as page:
        expect(page.locator(".notes-search-link")).to_have_count(1, timeout=10000)
        assert page.locator(".notes-search-link").get_attribute("href") == \
            f"/note/{note}?thread={created['thread_id']}"
        assert page.get_by_test_id("notes-search-thread-open").locator("mark").all_inner_texts() == [WORD]
        assert page.js_errors == []
