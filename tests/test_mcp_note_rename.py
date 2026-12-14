"""שינוי שם של פתק דרך ``codekeeper_update_note`` — מה נכתב, מה חוזר, ומה לא נוגע.

**דרך הממשק, מעל ``ProductionBackend`` אמיתי** (``testing.md`` §1): כל קריאה עוברת ב-session של
הפרוטוקול מול ``build_mcp`` של הייצור (``_Server`` מ-``tests/test_mcp_note_answer_shape.py``), ומה
שנשמר נקרא מהאוסף. רק האוספים הם הדמה המשותפת (``tests/_fake_mongo.py``), שמריצה ``$set`` ו-``$unset``
אבל **אינה אוכפת אינדקס ייחודי** — ולכן שם תפוס, ושם תפוס יחד עם גוף חדש, נבדקים מול מונגו אמיתי
(``tests/test_mcp_note_rename_mongo.py``), וגם מחיקת השם נבדקת שם שוב, מול ``$unset`` אמיתי.

הציפיות כתובות ביד ולא נגזרות מהקבועים (``MAX_NOTE_TITLE``): טסט שגוזר את הציפייה ואת הבדיקה מאותו
מקור עובר גם כשהמקור השתנה בטעות.
"""

from __future__ import annotations

import hashlib
from typing import Any

import pytest

pytest.importorskip("mcp")

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``. פונקציה ומחלקה, לא fixture (T3).
from _save_layer_harness import clear_local_cache  # noqa: E402
from test_mcp_note_answer_shape import STAMP, _Server, build_store  # noqa: E402


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.fixture
def server(monkeypatch):
    store = build_store(monkeypatch)
    yield _Server(monkeypatch, store)
    clear_local_cache()


def _versions(server: Any, note_id: str) -> list:
    return list(server.store.raw["sticky_note_versions"].find({"note_id": note_id}))


def _count_writes(server: Any, monkeypatch: Any) -> list:
    """כל ``find_one_and_update`` על אוסף הפתקים — כדי לדעת כמה כתיבות היו, ולא רק מה נשמר."""
    coll = server.notes()
    real = coll.find_one_and_update
    writes: list = []

    def counting(*args: Any, **kwargs: Any) -> Any:
        writes.append(args[1] if len(args) > 1 else kwargs.get("update"))
        return real(*args, **kwargs)

    monkeypatch.setattr(coll, "find_one_and_update", counting)
    return writes


async def test_a_rename_alone_changes_the_name_and_not_the_body(server):
    """השם מתעדכן, ``updated_at`` זז (שם הוא עריכה), הגוף לא נגע, אין גרסה חדשה, ו-``stored_as_sent``
    אינו בתשובה — כמו עדכון של צבע, כי לא נכתב גוף."""
    note_id = server.insert_note(board_id=await server.board(), title="ישן")

    res = await server.ok("codekeeper_update_note", note_id=note_id, title="חדש")

    assert res["note"]["id"] == note_id and res["note"]["title"] == "חדש", res
    assert res["note"]["content_sha256"] == _sha("גוף") and "stored_as_sent" not in res, res
    stored = server.stored(note_id)
    assert (stored["title"], stored["content"]) == ("חדש", "גוף")
    assert stored["updated_at"] > STAMP, stored
    assert _versions(server, note_id) == []


async def test_a_rename_with_a_body_stores_both_in_one_write(server, monkeypatch):
    """שם וגוף יחד — כתיבה אחת, שבה שניהם; הגוף הקודם נשמר כגרסה אחת."""
    note_id = server.insert_note(board_id=await server.board(), title="ישן")
    writes = _count_writes(server, monkeypatch)

    res = await server.ok("codekeeper_update_note", note_id=note_id, title="חדש", content="גוף חדש")

    assert res["note"]["title"] == "חדש" and res["stored_as_sent"] is True, res
    assert len(writes) == 1 and {"title", "content"} <= set(writes[0]["$set"]), writes
    stored = server.stored(note_id)
    assert (stored["title"], stored["content"]) == ("חדש", "גוף חדש")
    assert [v["content"] for v in _versions(server, note_id)] == ["גוף"]


async def test_the_same_name_again_writes_nothing_and_keeps_updated_at(server, monkeypatch):
    note_id = server.insert_note(board_id=await server.board(), title="שם")
    writes = _count_writes(server, monkeypatch)

    res = await server.ok("codekeeper_update_note", note_id=note_id, title="  שם ")

    assert res["note"]["title"] == "שם", res
    assert writes == []
    assert server.stored(note_id)["updated_at"] == STAMP


@pytest.mark.parametrize("empty", ["", "   "])
@pytest.mark.parametrize("kind", ["file", "board", "repo", "archive"])
async def test_an_empty_name_removes_it_on_every_kind_of_note(server, kind, empty):
    """מחרוזת ריקה, או רווחים בלבד, מוחקת את השם — בפתק על קובץ, בלוח, בריפו ובארכיון (בלי חריג
    לארכיון, הכרעת המשתמש 14.12.2026). השדה יורד מהמסמך ולא נשמר כ-``""``, והתשובה נושאת ``null``."""
    targets = {
        "file": {"file_id": "f" * 24, "file_name": "a.md", "scope_id": "scope"},
        "board": {"board_id": await server.board()},
        "repo": {"repo_name": "repo", "repo_path": "a.py"},
        "archive": {"archived_at": STAMP},
    }
    note_id = server.insert_note(title="שם", **targets[kind])

    res = await server.ok("codekeeper_update_note", note_id=note_id, title=empty)

    assert res["note"]["id"] == note_id and "title" in res["note"] and res["note"]["title"] is None, res
    stored = server.stored(note_id)
    assert "title" not in stored, stored
    assert stored["updated_at"] > STAMP and stored["content"] == "גוף", stored


async def test_an_empty_name_alone_on_a_note_without_one_is_still_an_update(server, monkeypatch):
    """שם ריק לבד, על פתק שאין לו שם: ``ok`` ולא ``no_fields_to_update``, ``title: null`` בתשובה — **ואין
    כתיבה בכלל**: אין מה למחוק, ו-``$unset`` על סמך הקריאה היה מוחק שם שכותב מקביל נתן בינתיים
    (``drop_unchanged_edits``). ``updated_at`` לא זז."""
    note_id = server.insert_note(board_id=await server.board())
    writes = _count_writes(server, monkeypatch)

    res = await server.ok("codekeeper_update_note", note_id=note_id, title="")

    assert res["note"]["id"] == note_id and "title" in res["note"] and res["note"]["title"] is None, res
    assert writes == []
    assert server.stored(note_id)["updated_at"] == STAMP


async def test_a_name_is_trimmed_joined_and_cut_like_on_create(server):
    """אותו נירמול של היצירה: קצוות נחתכים, השורות מתאחדות לשורה אחת, ומעל 80 תווים — 80. התשובה
    מחזירה את השם כפי שנשמר, לא כפי שנשלח."""
    board = await server.board()
    joined = server.insert_note(board_id=board, title="ישן")
    long = server.insert_note(board_id=board, title="ישן 2")

    res = await server.ok("codekeeper_update_note", note_id=joined, title="  שם   עם\nשורה  ")
    assert res["note"]["title"] == "שם עם שורה" == server.stored(joined)["title"], res

    res = await server.ok("codekeeper_update_note", note_id=long, title="א" * 100)
    assert res["note"]["title"] == "א" * 80 == server.stored(long)["title"], res


async def test_a_name_that_is_not_a_string_is_refused_and_nothing_is_written(server):
    """``title`` הוא ``str | None`` בכלי, ולכן מספר נדחה לפני שה-handler רץ. בלי זה, ``normalize_note_title``
    הייתה הופכת אותו ל"אין שם" — כלומר מוחקת את השם הקיים."""
    note_id = server.insert_note(board_id=await server.board(), title="שם")

    res = await server.call("codekeeper_update_note", note_id=note_id, title=123)

    # הנוסח של pydantic 2.12.3 (נמדד דרך הכלי): ``title`` ואחריו ``Input should be a valid string
    # [type=string_type ...]``. נבדקים השדה וסוג השגיאה, ולא כל ``tool_error`` — כדי שסירוב מסיבה אחרת
    # לא ייראה כאן כמו אימות הטיפוס.
    assert "title" in res.get("tool_error", "") and "string_type" in res["tool_error"], res
    stored = server.stored(note_id)
    assert stored["title"] == "שם" and stored["updated_at"] == STAMP, stored


async def test_the_title_parameter_opens_with_what_an_agent_must_know_before_sending(server):
    """תיאור הפרמטר ``title`` כמו שהלקוח מקבל אותו ב-``tools/list``: **מחיקה בשם ריק וייחודיות קודמות
    לפרטי הנירמול**, כי לקוח שמקצר תיאורי פרמטרים מציג רק את תחילתם, וסוכן שלא ראה את כלל הייחודיות
    שולח שם שנדחה בלי להבין למה. והתקרה היא המספר שבקוד — ``MAX_NOTE_TITLE`` — ולא מספר שהוקלד."""
    from mcp.shared.memory import create_connected_server_and_client_session

    from sticky_notes_target import MAX_NOTE_TITLE

    async with create_connected_server_and_client_session(server.mcp._mcp_server) as session:
        tools = (await session.list_tools()).tools
    schema = next(t for t in tools if t.name == "codekeeper_update_note").inputSchema
    doc = schema["properties"]["title"]["description"]

    details = doc.index("Trimmed")
    assert doc.index("empty string removes") < details and doc.index("unique") < details, doc
    assert doc.index("duplicate_title") < details, doc
    assert f"cut to {MAX_NOTE_TITLE} characters" in doc, doc


async def test_a_direct_call_with_a_name_that_is_not_a_string_writes_nothing(server):
    """קורא ישיר של ה-handler (לא דרך הכלי, שבו pydantic דוחה עוד קודם), מעל ``ProductionBackend`` אמיתי: שם
    שאינו מחרוזת נענה ``invalid_title``, והפתק נשאר כמו שהיה — גם השם וגם צבע שנשלח באותה קריאה. הסירוב
    הוא של ``title_update_fields``, אותה פונקציה ששני המסלולים של הוובאפ עוברים בה."""
    from mcp_server import handlers

    from test_mcp_note_answer_shape import USER

    note_id = server.insert_note(board_id=await server.board(), title="שם")
    for bad in (7, True, {"title": "x"}, ["x"]):
        res = handlers.update_note(server.backend, USER, note_id=note_id, title=bad, color="green_light")
        assert res == {"ok": False, "error": "invalid_title"}, (bad, res)
        stored = server.stored(note_id)
        assert (stored["title"], stored["color"], stored["updated_at"]) == ("שם", "yellow", STAMP), (bad, stored)

    # ``None`` ב-handler הוא "לא נשלח" — כמו בכלי, שבו ``title`` שחסר מגיע כ-``None`` — ולכן רק הצבע נכתב.
    res = handlers.update_note(server.backend, USER, note_id=note_id, title=None, color="green_light")
    assert res["ok"] is True and res["note"]["title"] == "שם", res
    assert server.stored(note_id)["color"] == "green_light"
