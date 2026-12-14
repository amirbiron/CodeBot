"""העברת פתק ללוח מול **מונגו אמיתי** — מה שהדמה ב-``tests/test_note_board_move.py`` אינה יכולה להוכיח.

- **האינדקס הייחודי** ``one_title_per_board_v2``, כמו ש-``_ensure_indexes`` בונה אותו: שם תפוס בלוח היעד נדחה
  ב-``DuplicateKeyError`` גם מ-``find_one_and_update`` (נבדק במקור של pymongo 4.15.3, ``_check_command_response``),
  וההעברה בוחרת שם אחר.
- **המרוץ.** שתי העברות של אותו פתק בבת אחת — רק אחת כותבת. ``threading.Barrier`` מכריח את שתיהן לעבור את הקריאה
  לפני שאחת מהן כותבת, כך שהחלון באמת פתוח (``claude-md-snippets/testing.md``, סעיף 3).
- **הבאג שנכנס למשימה:** מחיקת לוח והחזרת יתומים, כשהשם של פתק תפוס בלוח ברירת המחדל. עד דצמבר 2026 שניהם כתבו
  ``update_many`` בלי בדיקת שם: המחיקה נכשלה ב-500, והיתום נשאר יתום. שוחזר מול מונגו 8.0.4 לפני התיקון.
- **התוכנית** של השאילתה שבוחרת שם: ``IXSCAN`` על האינדקס הייחודי, בלי לקרוא מסמכים מעבר לשמות שנבדקו (R8).

**מדלגים כשאין שרת — ב-``mongo_reachable`` המשותף, כמו הקבצים השכנים** (``tests/test_note_archive_mongo.py``,
``tests/test_files_page_pins_mongo.py``). "המשתנה לא הוגדר" אינו אות שאפשר לדלג לפיו כאן: ``tests/conftest.py`` מציב
ל-``MONGODB_URL`` ערך ברירת מחדל, ו-``ci.yml`` מגדיר אותו ב-PR לשירות שאינו נגיש (האזהרה שם, ליד
``NOTE_FONTS_TEST_MONGO_URI``). כלומר הכתובת מוגדרת תמיד, וטסט שהיה מדלג רק כשהיא חסרה היה נופל בכל PR — ועם
``--maxfail=1`` עוצר את כל ההרצה. הקובץ **רץ בסוויטה שאחרי המיזוג** (``deploy.yml``, מונגו 8.0 עם ``ports``),
ומקומית מול כל שרת נגיש. ``mongo_reachable`` תופס רק ``ServerSelectionTimeoutError`` ו-``ConnectionFailure``, ולכן
אימות שגוי מכשיל ולא מדלג; כשל TLS מול שרת נגיש עדיין נראה כאן כמו "אין שרת" — המגבלה ש-``TESTING-PATTERNS.md`` T4
מתאר, והיא של ה-harness המשותף ולא של הקובץ הזה.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("pymongo")
flask = pytest.importorskip("flask")

from bson import ObjectId  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _note_threads_harness import insert_board, mongo_reachable, temp_database  # noqa: E402

import note_boards  # noqa: E402

USER = 7
NOW = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)

pytestmark = pytest.mark.skipif(not mongo_reachable(), reason="דורש MONGODB_URL עם שרת מונגו נגיש")


@pytest.fixture
def db():
    with temp_database("codebot_board_move_it_") as database:
        yield database


@pytest.fixture
def api(db, monkeypatch):
    """שני הבלופרינטים האמיתיים — הפתקים והלוחות — מול המסד הזמני, עם ``_ensure_indexes`` האמיתי."""
    from webapp import note_boards_api, sticky_notes_api

    monkeypatch.setattr(sticky_notes_api, "get_db", lambda: db)
    monkeypatch.setattr(note_boards_api, "get_db", lambda: db)
    monkeypatch.setattr(sticky_notes_api, "_current_user_is_admin", lambda: False)
    sticky_notes_api._ensure_indexes()
    assert sticky_notes_api._INDEX_READY, "הבנייה של _ensure_indexes לא הושלמה מול מסד הבדיקה"
    assert sticky_notes_api._TITLE_INDEX_OK, "האינדקס הייחודי של השם לא אומת — הבדיקות כאן היו בודקות את הגיבוי בקוד"

    app = flask.Flask(__name__)
    app.secret_key = "test"
    app.register_blueprint(sticky_notes_api.sticky_notes_bp)
    app.register_blueprint(note_boards_api.note_boards_bp)

    def client(user_id: int = USER):
        c = app.test_client()
        with c.session_transaction() as sess:
            sess["user_id"] = user_id
        return c

    return SimpleNamespace(client=client, db=db)


def _note(db: Any, board: str | None, title: str | None = None, **extra: Any) -> str:
    doc: dict = {"user_id": USER, "content": "גוף", "created_at": NOW, "updated_at": NOW,
                 "position_x": 900, "width": 260, "mode": "screen"}
    if board is not None:
        doc["board_id"] = board
    if title is not None:
        doc["title"] = title
    doc.update(extra)
    return str(db.sticky_notes.insert_one(doc).inserted_id)


def _doc(db: Any, oid: str) -> dict:
    return db.sticky_notes.find_one({"_id": ObjectId(oid)})


def _move(client: Any, oid: str, board: Any) -> Any:
    return client.post(f"/api/sticky-notes/note/{oid}/board", json={"board_id": board})


def test_the_real_unique_index_makes_a_taken_title_get_a_suffix(api):
    a, b = insert_board(api.db, USER, "א"), insert_board(api.db, USER, "ב")
    oid = _note(api.db, a, "רעיונות")
    _note(api.db, b, "רעיונות")

    res = _move(api.client(), oid, b)
    body = res.get_json()
    assert res.status_code == 200, body
    assert body["note"]["title"] == "רעיונות (2)" and body["title_changed"] is True
    stored = _doc(api.db, oid)
    assert stored["board_id"] == b and stored["updated_at"] == NOW


def test_a_title_taken_between_the_choice_and_the_write_is_refused_by_the_index_and_chosen_again(api, monkeypatch):
    """הכותב המקביל מוכנס **אחרי** שהשם נבחר ולפני הכתיבה — המסד דוחה ב-``DuplicateKeyError``, והשם נבחר שוב."""
    a, b = insert_board(api.db, USER, "א"), insert_board(api.db, USER, "ב")
    oid = _note(api.db, a, "שם")
    real = note_boards._first_free_title
    raced: list = []

    def racing(coll, user_id, board_id, base):
        chosen = real(coll, user_id, board_id, base)
        if not raced:
            raced.append(chosen)
            _note(api.db, board_id, chosen)
        return chosen

    monkeypatch.setattr(note_boards, "_first_free_title", racing)
    res = _move(api.client(), oid, b)

    assert raced == ["שם"]
    assert res.status_code == 200, res.get_json()
    assert _doc(api.db, oid)["title"] == "שם (2)"


def test_two_parallel_moves_of_the_same_note_write_once(api, monkeypatch):
    a, b, c = (insert_board(api.db, USER, n) for n in ("א", "ב", "ג"))
    oid = _note(api.db, a, "שם")
    barrier = threading.Barrier(2, timeout=10)
    real = note_boards._first_free_title

    def after_the_read(coll, user_id, board_id, base):
        barrier.wait()  # שתי הבקשות קראו את הפתק בלוח א, ורק עכשיו כותבות
        return real(coll, user_id, board_id, base)

    monkeypatch.setattr(note_boards, "_first_free_title", after_the_read)
    results: dict = {}

    def run(target: str) -> None:
        res = _move(api.client(), oid, target)
        results[target] = (res.status_code, res.get_json())

    threads = [threading.Thread(target=run, args=(t,)) for t in (b, c)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)

    statuses = sorted(code for code, _ in results.values())
    assert statuses == [200, 409], results
    loser = next(body for code, body in results.values() if code == 409)
    assert loser["error"] == "note_moved_elsewhere"
    winner = next(t for t, (code, _) in results.items() if code == 200)
    assert _doc(api.db, oid)["board_id"] == winner
    assert api.db.sticky_notes.count_documents({"user_id": USER}) == 1


def test_restoring_from_the_archive_into_a_board_where_the_title_is_taken(api):
    b = insert_board(api.db, USER, "ב")
    oid = _note(api.db, None, "שם", archived_at=NOW)
    _note(api.db, b, "שם")

    res = _move(api.client(), oid, b)
    assert res.status_code == 200, res.get_json()
    stored = _doc(api.db, oid)
    assert "archived_at" not in stored and stored["board_id"] == b and stored["title"] == "שם (2)"


def test_deleting_a_board_whose_note_title_is_taken_on_the_default_board(api):
    """הבאג: ``update_many`` בלי בדיקת שם נדחה באינדקס, והמחיקה נכשלה ב-500 — בלי דרך למחוק את הלוח."""
    default_id = note_boards.ensure_default_board(api.db, USER)
    other = insert_board(api.db, USER, "אחר")
    _note(api.db, default_id, "רעיונות")
    moving = _note(api.db, other, "רעיונות")
    plain = _note(api.db, other, "אחר")
    untitled = _note(api.db, other)

    res = api.client().delete(f"/api/note-boards/{other}")
    body = res.get_json()

    assert res.status_code == 200, body
    assert body["moved"] == 3
    assert api.db.note_boards.count_documents({"_id": ObjectId(other)}) == 0
    assert _doc(api.db, moving)["title"] == "רעיונות (2)"
    assert _doc(api.db, plain)["title"] == "אחר"
    for oid in (moving, plain, untitled):
        stored = _doc(api.db, oid)
        assert stored["board_id"] == default_id
        # מחיקת לוח אינה מזיזה את הפתקים על המשטח, ואינה עריכה
        assert (stored["position_x"], stored["width"], stored["updated_at"]) == (900, 260, NOW)


def test_orphans_whose_title_is_taken_on_the_default_board_are_reattached(api):
    """הבאג: היתום נשאר יתום, והניסיון נכשל שוב בכל טעינה של רשימת הלוחות."""
    default_id = note_boards.ensure_default_board(api.db, USER)
    _note(api.db, default_id, "רעיונות")
    first = _note(api.db, str(ObjectId()), "רעיונות")
    second = _note(api.db, str(ObjectId()), "רעיונות")

    moved = note_boards.reattach_orphan_notes(api.db, USER, [default_id], default_id)

    assert moved == 2
    titles = sorted(_doc(api.db, oid)["title"] for oid in (first, second))
    assert titles == ["רעיונות (2)", "רעיונות (3)"]
    assert all(_doc(api.db, oid)["board_id"] == default_id for oid in (first, second))


def test_the_title_lookup_is_answered_by_the_unique_index(api):
    """R8: השאילתה שבוחרת שם היא ``IXSCAN`` על ``one_title_per_board_v2``, וקוראת רק את המועמדים שתפוסים."""
    from sticky_notes_target import ONE_TITLE_PER_BOARD_INDEX, TITLE_SUFFIX_BATCH, title_candidates

    b = insert_board(api.db, USER, "ב")
    for i in range(50):
        _note(api.db, b, f"שם אחר {i}")
    _note(api.db, b, "שם")
    candidates = title_candidates("שם", 1, TITLE_SUFFIX_BATCH)

    explain = api.db.command(
        "explain",
        {"find": "sticky_notes", "filter": {"user_id": USER, "board_id": b, "title": {"$in": candidates}},
         "projection": {"title": 1, "_id": 0}},
        verbosity="executionStats",
    )
    plan = str(explain["queryPlanner"]["winningPlan"])
    assert "IXSCAN" in plan and ONE_TITLE_PER_BOARD_INDEX["name"] in plan
    assert explain["executionStats"]["totalDocsExamined"] <= 1
    assert note_boards._first_free_title(api.db.sticky_notes, USER, b, "שם") == "שם (2)"
