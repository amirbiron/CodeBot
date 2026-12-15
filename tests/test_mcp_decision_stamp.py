"""החותמת "הוחלט בלעדיך" דרך ה-MCP — ההדלקה בחמשת הכלים, הסירובים, ומה חוזר לסוכן.

**דרך הפרוטוקול, מעל ``ProductionBackend`` אמיתי**, כמו ``tests/test_mcp_note_answer_shape.py`` שממנו נלקחים
האוספים והשרת (``build_store``, ``_Server`` — פונקציה ומחלקה, לא fixtures). מה שנשמר נקרא מהאוסף, ולא מהתשובה:
התשובה נבנית ממה שהכתיבה השאירה, וזה מה שנבדק מולה.

מה שלא כאן: השכבה הטהורה והטסט המבני של הכותבים — ``tests/test_decision_stamp.py``; הראוטים של הוובאפ ("נראתה"
וכיבוי) — ``tests/test_decision_stamp_api.py``.
"""

from __future__ import annotations

import datetime as dt

import pytest

pytest.importorskip("mcp")

from bson import ObjectId  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _save_layer_harness import clear_local_cache  # noqa: E402
from test_mcp_note_answer_shape import STAMP, _Server, build_store  # noqa: E402

AT = "decided_without_you_at"
SEEN = "decided_without_you_seen_at"


@pytest.fixture
def store(monkeypatch):
    yield build_store(monkeypatch)
    clear_local_cache()


@pytest.fixture
def server(monkeypatch, store):
    return _Server(monkeypatch, store)


def _lit(doc: dict) -> bool:
    return isinstance(doc.get(AT), dt.datetime)


async def _note_on_each_tool(server) -> dict:
    """פתק שנכתב עם ``decided_without_you=true`` בכל אחד מחמשת הכלים — ``{כלי: מזהה}``."""
    board = await server.board()
    await server.ok("codekeeper_save_file", file_name="a.md", code="# a\n")
    out = {}
    out["codekeeper_create_note"] = (await server.ok(
        "codekeeper_create_note", file_name="a.md", content="תוכנית", decided_without_you=True))["note"]["id"]
    out["codekeeper_create_board_note"] = (await server.ok(
        "codekeeper_create_board_note", board_id=board, content="תוכנית", decided_without_you=True))["note"]["id"]
    out["codekeeper_create_repo_note"] = (await server.ok(
        "codekeeper_create_repo_note", repo_name="repo", repo_path="a.py", content="תוכנית",
        decided_without_you=True))["note"]["id"]
    plain = server.insert_note(board_id=board)
    await server.ok("codekeeper_update_note", note_id=plain, decided_without_you=True)
    out["codekeeper_update_note"] = plain
    replaced = server.insert_note(board_id=board, content="אחת שתיים")
    await server.ok("codekeeper_note_str_replace", note_id=replaced, old_string="אחת", new_string="שלוש",
                    decided_without_you=True)
    out["codekeeper_note_str_replace"] = replaced
    return out


async def test_every_writing_tool_lights_the_stamp_unseen(server):
    for tool, note_id in (await _note_on_each_tool(server)).items():
        stored = server.stored(note_id)
        assert _lit(stored) and SEEN not in stored, (tool, stored)
        read = (await server.ok("codekeeper_get_note", note_id=note_id))["note"]
        assert read[AT] == stored[AT].isoformat() and SEEN not in read, (tool, read)


async def test_the_write_answer_carries_when_it_was_lit(server):
    board = await server.board()
    res = await server.ok("codekeeper_create_board_note", board_id=board, content="x", decided_without_you=True)
    assert res["note"][AT] == server.stored(res["note"]["id"])[AT].isoformat()


async def test_the_tools_list_offers_the_parameter_on_all_five_with_one_description(server):
    from mcp import types
    from mcp.shared.memory import create_connected_server_and_client_session

    async with create_connected_server_and_client_session(
        server.mcp._mcp_server, client_info=types.Implementation(name="claude-code", version="1.0"),
    ) as session:
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
    writers = ("codekeeper_create_note", "codekeeper_create_board_note", "codekeeper_create_repo_note",
               "codekeeper_update_note", "codekeeper_note_str_replace")
    descriptions = set()
    for name in writers:
        prop = tools[name].inputSchema["properties"]["decided_without_you"]
        descriptions.add(prop["description"])
    assert len(descriptions) == 1
    (doc,) = descriptions
    assert doc.startswith("Set true when this note holds product decisions")
    assert "decided_without_you_user_only" in doc and "note_archived" in doc
    # רק הכלים שכותבים פתק
    assert "decided_without_you" not in tools["codekeeper_get_note"].inputSchema["properties"]


@pytest.mark.parametrize("value", [False, "false", 0])
async def test_false_is_refused_and_nothing_of_the_call_is_written(server, value):
    """רק המשתמש מכבה. ``false`` — גם כשבאה איתו כתיבה אחרת — נדחה, והפתק לא השתנה בכלל."""
    board = await server.board()
    note_id = server.insert_note(board_id=board, content="גוף")
    before = server.stored(note_id)
    for tool, args in (
        ("codekeeper_update_note", {"note_id": note_id, "content": "חדש"}),
        ("codekeeper_note_str_replace", {"note_id": note_id, "old_string": "גוף", "new_string": "חדש"}),
    ):
        res = await server.call(tool, decided_without_you=value, **args)
        assert res["ok"] is False and res["error"] == "decided_without_you_user_only", (tool, res)
        assert "web UI" in res["hint"]
    assert server.stored(note_id) == before
    count = server.notes().count_documents({})
    res = await server.call("codekeeper_create_board_note", board_id=board, content="x", decided_without_you=value)
    assert res["error"] == "decided_without_you_user_only" and server.notes().count_documents({}) == count


async def test_a_note_in_the_archive_cannot_be_stamped_and_nothing_is_written(server):
    archived = server.insert_note(archived_at=STAMP, title="בארכיון", content="אחת")
    before = server.stored(archived)
    for tool, args in (
        ("codekeeper_update_note", {"note_id": archived}),
        ("codekeeper_update_note", {"note_id": archived, "content": "חדש"}),
        ("codekeeper_note_str_replace", {"note_id": archived, "old_string": "אחת", "new_string": "שתיים"}),
    ):
        res = await server.call(tool, decided_without_you=True, **args)
        assert res["ok"] is False and res["error"] == "note_archived" and res["hint"], (tool, res)
    assert server.stored(archived) == before
    assert server.store.raw["sticky_note_versions"].count_documents({}) == 0


async def test_a_note_archived_between_the_read_and_the_write_is_note_archived(server, monkeypatch):
    """ההעברה לארכיון נוחתת אחרי שהפתק נקרא ולפני הכתיבה: המסנן (פתק פעיל) לא תופס, ושום דבר לא נכתב —
    גם לא הגוף שנשלח, וגם לא גרסה בהיסטוריה (הצילום שנכתב לפני הכתיבה נמחק)."""
    board = await server.board()
    note_id = server.insert_note(board_id=board, content="ישן")
    coll = server.notes()
    real = coll.find_one_and_update

    def archive_first(q, u, *a, **k):
        coll.update_one({"_id": ObjectId(note_id)}, {"$set": {"archived_at": STAMP}, "$unset": {"board_id": ""}})
        return real(q, u, *a, **k)

    monkeypatch.setattr(coll, "find_one_and_update", archive_first)
    res = await server.call("codekeeper_update_note", note_id=note_id, content="חדש", decided_without_you=True)
    assert res["ok"] is False and res["error"] == "note_archived", res
    stored = server.stored(note_id)
    assert stored["content"] == "ישן" and not _lit(stored)
    assert server.store.raw["sticky_note_versions"].count_documents({}) == 0


async def test_lighting_alone_is_an_update_that_does_not_edit(server):
    """הדלקה לבדה — לא ``no_fields_to_update``; ``updated_at`` לא זז, ואין גרסה."""
    board = await server.board()
    note_id = server.insert_note(board_id=board)
    res = await server.ok("codekeeper_update_note", note_id=note_id, decided_without_you=True)
    stored = server.stored(note_id)
    assert _lit(stored) and stored["updated_at"] == STAMP and res["note"]["updated_at"] == STAMP.isoformat()
    assert server.store.raw["sticky_note_versions"].count_documents({}) == 0
    assert "stored_as_sent" not in res  # לא נכתב גוף


async def test_lighting_with_a_body_is_one_write(server, monkeypatch):
    """הגוף והחותמת באותה כתיבה — כתיבה אחת לפתק, והגוף הקודם נשמר כגרסה."""
    board = await server.board()
    note_id = server.insert_note(board_id=board, content="ישן")
    coll = server.notes()
    writes = []
    real = coll.find_one_and_update

    def counted(q, u, *a, **k):
        writes.append(u)
        return real(q, u, *a, **k)

    monkeypatch.setattr(coll, "find_one_and_update", counted)
    await server.ok("codekeeper_update_note", note_id=note_id, content="חדש", decided_without_you=True)
    (update,) = writes
    assert update["$set"]["content"] == "חדש" and AT in update["$set"] and update["$unset"] == {SEEN: ""}
    stored = server.stored(note_id)
    assert stored["content"] == "חדש" and _lit(stored) and stored["updated_at"] != STAMP
    assert server.store.raw["sticky_note_versions"].count_documents({}) == 1


async def test_lighting_again_after_the_user_saw_it_brings_it_back_unseen(server):
    board = await server.board()
    seen_at = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)
    note_id = server.insert_note(board_id=board, **{AT: STAMP, SEEN: seen_at})
    await server.ok("codekeeper_update_note", note_id=note_id, decided_without_you=True)
    stored = server.stored(note_id)
    assert SEEN not in stored and stored[AT] != STAMP


async def test_the_lean_row_says_which_notes_wait_and_the_search_does_not(server):
    board = await server.board()
    lit = server.insert_note(board_id=board, title="מחכה", **{AT: STAMP})
    plain = server.insert_note(board_id=board, title="רגיל")
    rows = {row["id"]: row for row in (await server.ok(
        "codekeeper_list_board_notes", board_id=board, include_content=False))["notes"]}
    assert rows[lit][AT] == STAMP.isoformat() and rows[plain][AT] is None
    full = {row["id"]: row for row in (await server.ok("codekeeper_list_board_notes", board_id=board))["notes"]}
    assert full[lit][AT] == STAMP.isoformat() and AT not in full[plain]
    # פגיעת חיפוש — הסריאלייזר שלה (``_as_note_ref``) נבנה מרשימה מפורשת, והשדה אינו בה. הדמה המשותפת אינה
    # מממשת ``$regex``, ולכן הפגיעה נבנית כאן מהמסמך עצמו ולא דרך ``codekeeper_search_notes``.
    from mcp_server.backend import _as_note_ref

    hit = _as_note_ref(server.stored(lit))
    assert hit["id"] == lit and hit["title"] == "מחכה" and AT not in hit


async def test_seen_never_reaches_the_agent(server):
    board = await server.board()
    note_id = server.insert_note(board_id=board, **{AT: STAMP, SEEN: STAMP})
    read = (await server.ok("codekeeper_get_note", note_id=note_id))["note"]
    assert read[AT] == STAMP.isoformat() and SEEN not in read
    row = (await server.ok("codekeeper_list_board_notes", board_id=board, include_content=False))["notes"][0]
    assert SEEN not in row
