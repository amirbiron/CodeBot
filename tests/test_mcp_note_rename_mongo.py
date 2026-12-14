"""שינוי שם של פתק דרך ``codekeeper_update_note`` מול **מונגו אמיתי** — מה שהדמה אינה יכולה להוכיח.

- **שם תפוס** על לוח ועל קובץ בריפו נדחה ב-``duplicate_title``, ו**שום דבר לא נכתב**: לא השם, לא גוף
  שנשלח באותה קריאה, ולא גרסה בהיסטוריה. הדחייה היא של האינדקס הייחודי (``DuplicateKeyError`` מ-
  ``find_one_and_update``, נבדק במקור של pymongo 4.15.3, ``_check_command_response``), והדמה
  (``tests/_fake_mongo.py``) אינה אוכפת אינדקס כזה.
- **מסלול העדכון בונה את אינדקס הריפו בעצמו** (``BY-STACK/mongodb.md`` דפוס 9, סעיף 2): על מסד חדש, שאיש
  לא יצר בו פתק ריפו דרך ה-MCP, האינדקס ``one_title_per_repo_file_v1`` קיים אחרי העדכון ובמפרט המלא.
- **גיבוי בקוד כשהאינדקס לא אומת:** בלי אינדקס במסד, שם תפוס עדיין נדחה.
- **אותו שם על שני פתקים של קובץ שמור, ובארכיון** — עובר: אין שם ייחודיות.
- **מחיקת השם** היא ``$unset`` אמיתי בכל סוגי הפתקים, ופתק ארכיון בלי שם עדיין מופיע ברשימה של עמוד
  הארכיון בוובאפ (הכרטיס עצמו, ו"ללא שם" שהוא מציג, נבדקים ב-``tests/notes-archive.test.js``).
- **הגיזום רץ רק אחרי דריסה שקרתה:** כתיבה שנדחתה משאירה היסטוריה מלאה כמו שהייתה. עד דצמבר 2026 הגיזום
  רץ בתוך הצילום, ומחק את הגרסה הישנה ביותר גם כשהכתיבה אחריו נדחתה.

**הדילוג.** מדלגים רק כשאין שרת, ב-``mongo_reachable`` המשותף (``tests/_note_threads_harness.py``) — **בתוך
fixture ולא ב-``pytestmark``**, כדי שבדיקת הנגישות לא תפנה לרשת בכל איסוף (``bugbot-rules/
import-time-side-effects.md`` סעיף 3). ההחלטה לדלג עדיין נשענת על חריגה ולא על התצורה, בניגוד ל-
``TESTING-PATTERNS.md`` T4: ``tests/conftest.py`` מציב ל-``MONGODB_URL`` ערך ברירת מחדל, ו-``ci.yml`` מגדיר
אותו ב-PR לשירות שאינו נגיש (ההערה שם, ליד ``NOTE_FONTS_TEST_MONGO_URI``), ולכן כתובת מוגדרת אינה אומרת
שיש שרת. זו המגבלה של ה-harness המשותף, ולא של הקובץ הזה. הקובץ רץ בסוויטה שאחרי המיזוג (``deploy.yml``,
מונגו 8.0 עם ``ports``) ומקומית מול כל שרת נגיש. כל קלט ופלט כאן הולך למסד הזמני של ``temp_database``.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("pymongo")
pytest.importorskip("mcp")
flask = pytest.importorskip("flask")

from bson import ObjectId  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``. פונקציות, לא fixtures (T3).
from _note_threads_harness import insert_board, insert_note, mongo_reachable, temp_database  # noqa: E402

USER = 7
STAMP = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
#: ``NOTE_VERSION_RETENTION`` כתוב ביד — ראו את ה-docstring של ``tests/test_mcp_note_rename.py``.
FULL_HISTORY = 20


@pytest.fixture
def db():
    if not mongo_reachable():
        pytest.skip("דורש MONGODB_URL עם שרת מונגו נגיש")
    with temp_database("codebot_note_rename_it_") as database:
        yield database


@pytest.fixture
def backend(db):
    from mcp_server.backend import ProductionBackend

    return ProductionBackend(mongo_db=db)


@pytest.fixture
def mcp(monkeypatch, backend):
    """``build_mcp`` של הייצור מעל ``ProductionBackend`` ומעל המסד הזמני — הכלי כמו שהסוכן קורא לו."""
    import mcp.server.auth.middleware.auth_context as auth_context

    import mcp_server.server as srv

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setattr(srv, "current_user_id", lambda ctx=None: USER)
    monkeypatch.setattr(auth_context, "get_access_token", lambda: SimpleNamespace(scopes=["read", "write"]))
    return srv.build_mcp(backend)


def _call(mcp: Any, tool: str, **args: Any) -> dict:
    result = asyncio.run(mcp.call_tool(tool, args))
    blocks = result[0] if isinstance(result, tuple) else result
    return json.loads(blocks[0].text)


def _doc(db: Any, note_id: str) -> dict:
    return db.sticky_notes.find_one({"_id": ObjectId(note_id)})


def _note(db: Any, title: str | None, **target: Any) -> str:
    note_id = insert_note(db, USER, content="גוף", title=title, **target)
    db.sticky_notes.update_one({"_id": ObjectId(note_id)}, {"$set": {"updated_at": STAMP}})
    return note_id


def _target(db: Any, kind: str) -> dict:
    if kind == "board":
        return {"board_id": insert_board(db, USER, "לוח")}
    if kind == "repo":
        return {"repo_name": "CodeBot", "repo_path": "docs/a.rst"}
    if kind == "file":
        return {"file_id": str(ObjectId()), "file_name": "a.md", "scope_id": "scope-a"}
    if kind == "archive":
        return {"archived_at": STAMP}
    raise AssertionError(kind)  # pragma: no cover


def _seed_full_history(db: Any, note_id: str) -> list:
    """היסטוריה מלאה — גרסאות 1 עד ``FULL_HISTORY`` — ומחזירה את המספרים, כדי לראות אם משהו נגזם."""
    db.sticky_note_versions.insert_many([
        {"user_id": USER, "note_id": note_id, "version": n, "content": f"גרסה {n}", "length": 7,
         "saved_at": STAMP}
        for n in range(1, FULL_HISTORY + 1)
    ])
    return list(range(1, FULL_HISTORY + 1))


def _history(db: Any, note_id: str) -> list:
    return sorted(v["version"] for v in db.sticky_note_versions.find({"note_id": note_id}, {"version": 1}))


@pytest.mark.parametrize("with_body", [False, True], ids=["name", "name_and_body"])
@pytest.mark.parametrize("kind", ["board", "repo"])
def test_a_taken_name_is_refused_by_the_index_and_nothing_is_written(db, mcp, kind, with_body):
    """שם תפוס על אותו לוח או על אותו קובץ בריפו — ``duplicate_title``, והפתק נשאר בדיוק כמו שהיה: השם, הגוף
    ו-``updated_at``. כשנשלח גם גוף, ההיסטוריה המלאה נשארת כמו שהייתה — בלי הצילום של הכתיבה שנדחתה, ובלי
    שהגרסה הישנה ביותר נגזמה בגללו. מסד חדש: מסלול העדכון הוא שבונה את אינדקס הריפו, ובמפרט המלא."""
    from sticky_notes_target import ONE_TITLE_PER_BOARD_INDEX, ONE_TITLE_PER_REPO_FILE_INDEX

    target = _target(db, kind)
    _note(db, "תפוס", **target)
    mine = _note(db, "שלי", **target)
    history = _seed_full_history(db, mine) if with_body else []
    before = _doc(db, mine)

    args = {"title": "תפוס", "content": "גוף חדש"} if with_body else {"title": "תפוס"}
    res = _call(mcp, "codekeeper_update_note", note_id=mine, **args)

    assert res == {"ok": False, "error": "duplicate_title"}, res
    assert _doc(db, mine) == before
    assert _history(db, mine) == history
    want = ONE_TITLE_PER_BOARD_INDEX if kind == "board" else ONE_TITLE_PER_REPO_FILE_INDEX
    spec = db.sticky_notes.index_information().get(want["name"])
    assert spec is not None, sorted(db.sticky_notes.index_information())
    assert spec.get("unique") is True and dict(spec["partialFilterExpression"]) == want["partialFilterExpression"]
    assert [(k, v) for k, v in spec["key"]] == list(want["keys"])


@pytest.mark.parametrize("with_body", [False, True], ids=["name", "name_and_body"])
@pytest.mark.parametrize("kind", ["board", "repo"])
def test_without_a_confirmed_index_the_code_check_still_refuses_a_taken_name(
    db, mcp, backend, monkeypatch, kind, with_body
):
    """כשהאינדקס של היעד לא אומת (``_ensure_*`` מחזיר ``False``, ובמסד אין אינדקס שם כלל), הבדיקה בקוד היא
    שדוחה — לפני הצילום, ולכן גם כאן אין גרסה חדשה."""
    monkeypatch.setattr(type(backend), "_ensure_title_index", lambda self, coll: False)
    monkeypatch.setattr(type(backend), "_ensure_repo_title_index", lambda self, coll: False)
    target = _target(db, kind)
    _note(db, "תפוס", **target)
    mine = _note(db, "שלי", **target)
    before = _doc(db, mine)

    args = {"title": "תפוס", "content": "גוף חדש"} if with_body else {"title": "תפוס"}
    res = _call(mcp, "codekeeper_update_note", note_id=mine, **args)

    assert res == {"ok": False, "error": "duplicate_title"}, res
    names = set(db.sticky_notes.index_information())
    assert not names & {"one_title_per_board_v2", "one_title_per_repo_file_v1"}, names
    assert _doc(db, mine) == before
    assert _history(db, mine) == []


@pytest.mark.parametrize("kind", ["file", "archive"])
def test_the_same_name_on_a_saved_file_or_in_the_archive_is_allowed(db, mcp, kind):
    """על קובץ שמור אותו שם הוא עוד גרסה, ובארכיון אין ייחודיות — שני האינדקסים דורשים לוח או ריפו."""
    target = _target(db, kind)
    _note(db, "אותו שם", **target)
    mine = _note(db, "אחר", **target)

    res = _call(mcp, "codekeeper_update_note", note_id=mine, title="אותו שם")

    assert res["ok"] is True and res["note"]["title"] == "אותו שם", res
    assert db.sticky_notes.count_documents({"user_id": USER, "title": "אותו שם"}) == 2


@pytest.mark.parametrize("kind", ["file", "board", "repo", "archive"])
def test_an_empty_name_is_unset_in_the_document_on_every_kind(db, mcp, kind):
    mine = _note(db, "שם", **_target(db, kind))

    res = _call(mcp, "codekeeper_update_note", note_id=mine, title="")

    assert res["ok"] is True and "title" in res["note"] and res["note"]["title"] is None, res
    stored = _doc(db, mine)
    assert "title" not in stored and stored["content"] == "גוף", stored
    assert stored["updated_at"] > STAMP, stored


def test_an_archived_note_whose_name_was_removed_still_shows_on_the_archive_page(db, mcp, monkeypatch):
    """הארכיון מנווט לפי שם, ובוובאפ פתק בלי שם אינו נכנס אליו (``resolve_archive_title``). אחרי שה-MCP מחק
    את השם, הפתק עדיין ברשימה של עמוד הארכיון — עם ``title`` ריק, שהעמוד מציג כ"ללא שם"."""
    from webapp import sticky_notes_api

    mine = _note(db, "שם", archived_at=STAMP)
    assert _call(mcp, "codekeeper_update_note", note_id=mine, title="")["ok"] is True

    monkeypatch.setattr(sticky_notes_api, "get_db", lambda: db)
    monkeypatch.setattr(sticky_notes_api, "_current_user_is_admin", lambda: False)
    app = flask.Flask(__name__)
    app.secret_key = "test"
    app.register_blueprint(sticky_notes_api.sticky_notes_bp)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = USER

    res = client.get("/api/sticky-notes/archive")
    body = res.get_json()
    assert res.status_code == 200, body
    assert [(c["id"], c["title"]) for c in body["notes"]] == [(mine, "")], body


def test_an_overwrite_refused_after_the_snapshot_keeps_a_full_history_as_it_was(db, mcp, backend, monkeypatch):
    """כותב מקביל משנה את הגוף בין הצילום לדריסה, והדריסה נדחית ב-``conflict``. ההיסטוריה המלאה נשארת כמו
    שהייתה — הצילום נמחק, ושום גרסה לא נגזמה. עד דצמבר 2026 הגיזום רץ בתוך הצילום, ומחק את גרסה 1."""
    mine = _note(db, None, board_id=insert_board(db, USER, "לוח"))
    history = _seed_full_history(db, mine)
    real = type(backend)._snapshot_note

    def snapshot_then_a_concurrent_write(self, user_id, note):
        out = real(self, user_id, note)
        db.sticky_notes.update_one({"_id": note["_id"]}, {"$set": {"content": "נכתב במקביל"}})
        return out

    monkeypatch.setattr(type(backend), "_snapshot_note", snapshot_then_a_concurrent_write)

    res = _call(mcp, "codekeeper_note_str_replace", note_id=mine, old_string="גוף", new_string="גוף ערוך")

    assert res["ok"] is False and res["error"] == "conflict", res
    assert _doc(db, mine)["content"] == "נכתב במקביל"
    assert _history(db, mine) == history


def test_an_overwrite_that_happened_still_prunes_to_the_cap(db, mcp):
    """הגיזום לא נעלם, רק זז: דריסה שקרתה על היסטוריה מלאה מוסיפה גרסה ומוחקת את הישנה ביותר."""
    mine = _note(db, None, board_id=insert_board(db, USER, "לוח"))
    history = _seed_full_history(db, mine)

    res = _call(mcp, "codekeeper_update_note", note_id=mine, content="גוף חדש")

    assert res["ok"] is True and res["stored_as_sent"] is True, res
    assert _history(db, mine) == history[1:] + [FULL_HISTORY + 1]


def test_two_renames_to_one_free_name_at_once_leave_one_note_with_it(db, backend, monkeypatch):
    """שני עדכונים בבת אחת, של שני פתקים באותו לוח, לאותו שם פנוי. ``threading.Barrier`` עוצר את שניהם אחרי
    הבדיקה שלפני הכתיבה, כך ששניהם עוברים אותה לפני שאחד מהם כותב — החלון באמת פתוח (``testing.md`` §3).
    האינדקס הייחודי הוא שמכריע: אחד כותב, השני מקבל ``duplicate_title``, ובמסד יש פתק אחד בשם הזה."""
    import threading

    from mcp_server import handlers

    board = insert_board(db, USER, "לוח")
    first, second = _note(db, "א", board_id=board), _note(db, "ב", board_id=board)
    gate = threading.Barrier(2, timeout=10)
    real = type(backend)._title_taken_by_code

    def check_then_wait(self, *args, **kwargs):
        taken = real(self, *args, **kwargs)
        gate.wait()
        return taken

    monkeypatch.setattr(type(backend), "_title_taken_by_code", check_then_wait)
    results: dict = {}

    def rename(note_id: str) -> None:
        results[note_id] = handlers.update_note(backend, USER, note_id=note_id, title="משותף")

    threads = [threading.Thread(target=rename, args=(n,)) for n in (first, second)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)

    outcomes = sorted((r["ok"], r.get("error")) for r in results.values())
    assert outcomes == [(False, "duplicate_title"), (True, None)], results
    assert db.sticky_notes.count_documents({"user_id": USER, "board_id": board, "title": "משותף"}) == 1


def test_a_snapshot_is_pending_until_its_overwrite_happened(db, mcp, backend, monkeypatch):
    """הצילום נכתב עם ``pending: true`` לפני הדריסה, והדגל יורד רק אחרי שהדריסה הצליחה. צילום מלפני
    השינוי (בלי השדה) נחשב מאושר — ``_seed_full_history`` כותב כאלה, והגיזום סופר אותם."""
    mine = _note(db, None, board_id=insert_board(db, USER, "לוח"))
    real = type(backend)._snapshot_note
    seen: list = []

    def snapshot_and_look(self, user_id, note):
        ok, ref = real(self, user_id, note)
        seen.append(db.sticky_note_versions.find_one(ref))
        return ok, ref

    monkeypatch.setattr(type(backend), "_snapshot_note", snapshot_and_look)

    res = _call(mcp, "codekeeper_update_note", note_id=mine, content="גוף חדש")

    assert res["ok"] is True, res
    assert len(seen) == 1 and seen[0]["pending"] is True and seen[0]["content"] == "גוף", seen
    after = db.sticky_note_versions.find_one({"note_id": mine})
    assert after["version"] == seen[0]["version"] and "pending" not in after, after


def test_a_pending_snapshot_of_a_concurrent_write_is_not_counted_when_pruning(db, mcp):
    """שני עדכונים של אותו פתק באוויר: של B עוד ממתין (גרסה 21, ``pending``), ושל A מצליח (גרסה 22). הגיזום
    של A סופר רק צילומים מאושרים, ולכן מוחק את גרסה 1 בלבד ואינו נוגע בצילום של B. כשהכתיבה של B נדחית
    והצילום שלה נמחק, נשארות בדיוק ``FULL_HISTORY`` גרסאות. אילו הצילום הממתין נספר, הגיזום היה מוחק גם
    את גרסה 2, וההיסטוריה הייתה יורדת מתחת לתקרה."""
    mine = _note(db, None, board_id=insert_board(db, USER, "לוח"))
    _seed_full_history(db, mine)
    db.sticky_note_versions.insert_one({"user_id": USER, "note_id": mine, "version": FULL_HISTORY + 1,
                                        "content": "של B", "length": 4, "saved_at": STAMP, "pending": True})

    res = _call(mcp, "codekeeper_update_note", note_id=mine, content="גוף של A")

    assert res["ok"] is True, res
    assert _history(db, mine) == list(range(2, FULL_HISTORY + 3))
    db.sticky_note_versions.delete_one({"note_id": mine, "version": FULL_HISTORY + 1})  # B נדחתה
    assert len(_history(db, mine)) == FULL_HISTORY
