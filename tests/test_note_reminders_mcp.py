"""תזכורת לפתק דרך כלי ה-MCP — ``codekeeper_set_note_reminder`` ו-``codekeeper_cancel_note_reminder``,
מול מונגו אמיתי.

**דרך הממשק שהסוכן מפעיל** (``testing.md`` §1): session אמיתי של הפרוטוקול מול ``build_mcp`` —
``initialize`` ואז ``tools/call`` — מעל ``ProductionBackend`` אמיתי ומסד אמיתי, כמו
``tests/test_note_threads_mcp.py``. כך גם שתי השכבות שמשנות ארגומנטים לפני שגוף הכלי רץ
(``StrictInt``, ``pre_parse_json``) נבדקות כמו שהן.

**והטסט המרכזי הוא שקילות הכותבים:** לאותו פתק ולאותו מועד, המסמך שהכלי כותב והמסמך שהראוט של
הוובאפ כותב זהים שדה-שדה, חוץ מחותמות הכתיבה — לפתק על קובץ, לפתק לוח, לפתק בארכיון ולפתק ריפו.
זה מה שמאפשר לשולח הפוש לא לדעת מי כתב, ואחריו — מקצה לקצה — השולח שולף את מה שהכלי כתב, ובונה
ממנו את אותה התראה.

סדר הקובץ הוא סדר הסיכון: השער קודם, אחר כך מה שנכתב, ומה שהשולח עושה איתו.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("pymongo")
pytest.importorskip("mcp")

from bson import ObjectId  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _note_threads_harness import insert_board, insert_file, insert_note, mongo_reachable, temp_database  # noqa: E402

from note_reminder_state import acknowledge_fields, occurrence_key  # noqa: E402

USER, OTHER, ADMIN = 7, 99, 1
JLM = "Asia/Jerusalem"
SET, CANCEL = "codekeeper_set_note_reminder", "codekeeper_cancel_note_reminder"

pytestmark = pytest.mark.skipif(not mongo_reachable(), reason="דורש MONGODB_URL עם שרת מונגו נגיש")


@pytest.fixture
def db():
    with temp_database("codebot_reminders_mcp_it_") as database:
        yield database


class _Server:
    """``build_mcp`` אמיתי מעל ``ProductionBackend`` אמיתי — ומי שואל, משתנה בין קריאות."""

    def __init__(self, monkeypatch: Any, db: Any) -> None:
        import mcp.server.auth.middleware.auth_context as auth_context

        import mcp_server.server as srv
        from mcp_server.backend import ProductionBackend

        self.db = db
        self.user = USER
        self.scopes = ["read", "write"]
        monkeypatch.setenv("ENVIRONMENT", "production")
        monkeypatch.setattr(srv, "current_user_id", lambda ctx=None: self.user)
        monkeypatch.setattr(srv, "is_admin_user", lambda uid: uid == ADMIN)
        monkeypatch.setattr(auth_context, "get_access_token", lambda: SimpleNamespace(scopes=list(self.scopes)))
        self.backend = ProductionBackend(mongo_db=db)
        self.mcp = srv.build_mcp(self.backend)

    async def call(self, tool: str, **arguments: Any) -> dict:
        from mcp import types
        from mcp.shared.memory import create_connected_server_and_client_session

        async with create_connected_server_and_client_session(
            self.mcp._mcp_server, client_info=types.Implementation(name="claude-code", version="1.0"),
        ) as session:
            result = await session.call_tool(tool, arguments)
        text = result.content[0].text
        if result.isError:
            return {"tool_error": text}
        return json.loads(text)

    def reminders(self) -> list[dict]:
        return list(self.db.note_reminders.find({}).sort("_id", 1))


@pytest.fixture
def server(monkeypatch, db):
    return _Server(monkeypatch, db)


def _board_note(db, user_id: int = USER, **kwargs) -> str:
    return insert_note(db, user_id, board_id=insert_board(db, user_id), **kwargs)


def _future_local(days: int = 3, hour: int = 9) -> str:
    """שעון קיר עתידי בירושלים, בצורה שהכלי מקבל — יחסית להיום, כדי שהטסט לא יתיישן."""
    from zoneinfo import ZoneInfo

    day = datetime.now(ZoneInfo(JLM)) + timedelta(days=days)
    return day.replace(hour=hour, minute=0).strftime("%Y-%m-%dT%H:%M")


# == השער — קודם לכל ===============================================================================


async def test_another_users_note_is_not_found_and_nothing_is_written_or_cancelled(server, db):
    """פתק של משתמש אחר: ``not_found`` — בקביעה ובביטול — ושום דבר לא נכתב ולא נמחק, גם לא התזכורת
    שהמשתמש האחר קבע לעצמו על אותו פתק. השער נבדק על הפתק לפני כל כתיבה, גם בביטול."""
    foreign = _board_note(db, OTHER)
    server.user = OTHER
    assert (await server.call(SET, note_id=foreign, in_minutes=60))["ok"] is True
    before = server.reminders()

    server.user = USER
    assert await server.call(SET, note_id=foreign, in_minutes=30) == {"ok": False, "error": "not_found"}
    assert await server.call(CANCEL, note_id=foreign) == {"ok": False, "error": "not_found"}
    assert server.reminders() == before


async def test_a_repo_note_is_not_found_for_a_non_admin_and_open_to_the_admin(server, db):
    """פתק ריפו פתוח לאדמין בלבד — אותו שער של ``codekeeper_get_note``, ומאותו קוד."""
    mine = insert_note(db, USER, repo_name="CodeBot", repo_path="a.py")
    assert await server.call(SET, note_id=mine, in_minutes=30) == {"ok": False, "error": "not_found"}
    assert await server.call(CANCEL, note_id=mine) == {"ok": False, "error": "not_found"}
    assert server.reminders() == []

    admins = insert_note(db, ADMIN, repo_name="CodeBot", repo_path="a.py")
    server.user = ADMIN
    assert (await server.call(SET, note_id=admins, in_minutes=30))["ok"] is True
    assert (await server.call(CANCEL, note_id=admins))["cancelled"] is not None


async def test_a_read_only_token_is_refused_before_anything_touches_the_database(server, db, monkeypatch):
    note = _board_note(db)
    server.scopes = ["read"]

    def _no_database(*_a, **_k):
        raise AssertionError("נגיעה במסד לפני בדיקת ההרשאה")

    for name in ("get_note", "set_note_reminder", "cancel_note_reminder"):
        monkeypatch.setattr(server.backend, name, _no_database)
    for tool, args in ((SET, {"in_minutes": 30}), (CANCEL, {})):
        res = await server.call(tool, note_id=note, **args)
        assert "insufficient_scope" in res["tool_error"], (tool, res)
    assert server.reminders() == []


async def test_a_malformed_note_id_is_refused_before_the_gate(server, db):
    for tool, args in ((SET, {"in_minutes": 30}), (CANCEL, {})):
        assert await server.call(tool, note_id="not-an-id", **args) == {"ok": False, "error": "invalid_note_id"}


# == שקילות הכותבים ================================================================================


def _route_client(db, monkeypatch, user_id: int):
    """הראוט האמיתי של הוובאפ מעל אותו מסד — ה-blueprint, עם ``get_db`` שמחזיר את מסד הבדיקה."""
    from flask import Flask

    import webapp.sticky_notes_api as sticky_mod

    monkeypatch.setattr(sticky_mod, "get_db", lambda: db)
    app = Flask(__name__)
    app.secret_key = "test-secret"
    app.register_blueprint(sticky_mod.sticky_notes_bp)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["user_data"] = {"first_name": "Test"}
    return client


_WRITE_STAMPS = ("_id", "created_at", "updated_at")


def _without_stamps(doc: dict) -> dict:
    return {k: v for k, v in doc.items() if k not in _WRITE_STAMPS}


def _targets(db) -> dict[str, tuple[int, str]]:
    file_id = insert_file(db, USER, "a.md")
    return {
        "file": (USER, insert_note(db, USER, file_id=file_id, file_name="a.md")),
        "board": (USER, _board_note(db)),
        "archive": (USER, insert_note(db, USER, title="בארכיון", archived_at=datetime(2026, 11, 1, tzinfo=timezone.utc))),
        "repo": (ADMIN, insert_note(db, ADMIN, repo_name="CodeBot", repo_path="docs/a.md")),
    }


async def test_the_tool_writes_the_same_document_the_webapp_writes(server, db, monkeypatch):
    """לכל סוג פתק: הראוט כותב, המסמך נשמר בצד, נמחק — והכלי כותב לאותו פתק ולאותו שעון קיר. שני
    המסמכים זהים בכל שדה חוץ מ-``_id`` ומחותמות הכתיבה. כך השולח אינו צריך לדעת מי כתב."""
    when = _future_local()
    for kind, (owner, note) in _targets(db).items():
        route = _route_client(db, monkeypatch, owner)
        r = route.post(f"/api/sticky-notes/note/{note}/reminder", json={"at": when, "tz": JLM})
        assert r.status_code == 200, (kind, r.get_json())
        [by_route] = server.reminders()
        db.note_reminders.delete_many({})

        server.user = owner
        res = await server.call(SET, note_id=note, local_time=when, time_zone=JLM)
        assert res["ok"] is True, (kind, res)
        [by_tool] = server.reminders()
        db.note_reminders.delete_many({})

        assert _without_stamps(by_tool) == _without_stamps(by_route), kind
        assert set(by_tool) == set(by_route), kind
        assert by_tool["board_id"] or by_tool["file_id"] or kind in ("archive", "repo"), kind


async def test_a_reminder_set_by_the_tool_is_cancelled_by_the_webapp_and_the_other_way(server, db, monkeypatch):
    """שני הכותבים חולקים את התחום (``reminder_scope``): כל אחד מבטל את מה שהשני קבע."""
    note = _board_note(db)
    route = _route_client(db, monkeypatch, USER)

    assert (await server.call(SET, note_id=note, in_minutes=30))["ok"] is True
    assert route.delete(f"/api/sticky-notes/note/{note}/reminder").status_code == 200
    assert server.reminders() == []

    assert route.post(f"/api/sticky-notes/note/{note}/reminder", json={"preset": "1h", "tz": JLM}).status_code == 200
    res = await server.call(CANCEL, note_id=note)
    assert res["ok"] is True and res["cancelled"] is not None
    assert server.reminders() == []


async def test_deleting_the_note_in_the_webapp_removes_a_reminder_the_tool_set(server, db, monkeypatch):
    note = _board_note(db)
    assert (await server.call(SET, note_id=note, in_minutes=30))["ok"] is True
    assert _route_client(db, monkeypatch, USER).delete(f"/api/sticky-notes/note/{note}").status_code == 200
    assert server.reminders() == []


# == מקצה לקצה: השולח ======================================================================================


def _due_and_payloads(db, monkeypatch, at: datetime) -> list[dict]:
    """``_send_due_once`` האמיתי ברגע ``at`` — ומה שהוא היה שולח, דרך ``_build_reminder_payload`` האמיתי.

    רק המסירה עצמה (``_send_for_user``) מוחלפת, כי היא יוצאת לרשת. הזמן מוקפא ל-``at`` ב-``freezegun``,
    בלי pymongo ו-bson — שלהם השעון האמיתי, אחרת בחירת השרת ממתינה לנצח לשעון שעומד. מצב הקאש של
    הסריקה הישנה ברמת המודול מאופס דרך ``monkeypatch``, שמחזיר אותו בסוף (T3).
    """
    from freezegun import freeze_time

    import webapp.push_api as push_api

    monkeypatch.setattr(push_api, "get_db", lambda: db)
    monkeypatch.setattr(push_api, "_legacy_scan_cached_has_missing", None)
    monkeypatch.setattr(push_api, "_legacy_scan_cached_at_ts", 0.0)
    picked: list[dict] = []
    monkeypatch.setattr(push_api, "_send_for_user", lambda uid, items: picked.extend(items))
    with freeze_time(at, ignore=["pymongo", "bson"]):
        push_api._send_due_once()
    return [push_api._build_reminder_payload(db, item) for item in picked]


async def test_the_sender_picks_up_a_reminder_the_tool_set_and_builds_the_same_notification(server, db, monkeypatch):
    """הכלי כותב; כשמגיע המועד ``_send_due_once`` שולף את המסמך, ו-``_build_reminder_payload`` בונה ממנו
    את אותה התראה שהוא בונה לתזכורת שהראוט של הוובאפ קבע לאותו פתק ולאותו מועד."""
    note = _board_note(db, title="לבדוק את הדיפלוי")
    when = _future_local(days=1)
    res = await server.call(SET, note_id=note, local_time=when, time_zone=JLM)
    stored = datetime.fromisoformat(res["reminder"]["remind_at"])

    assert _due_and_payloads(db, monkeypatch, stored - timedelta(minutes=1)) == [], "נשלח לפני המועד"
    [by_tool] = _due_and_payloads(db, monkeypatch, stored + timedelta(minutes=1))
    assert by_tool["data"]["note_id"] == note
    assert by_tool["data"]["remind_at"] == stored.isoformat()
    assert "לבדוק את הדיפלוי" in by_tool["notification"]["body"]  # השם של הפתק, דרך ``note_label``

    db.note_reminders.delete_many({})
    route = _route_client(db, monkeypatch, USER)
    assert route.post(f"/api/sticky-notes/note/{note}/reminder", json={"at": when, "tz": JLM}).status_code == 200
    [by_route] = _due_and_payloads(db, monkeypatch, stored + timedelta(minutes=1))
    assert by_tool == by_route


# == מה שנכתב, ומה שחוזר ===============================================================================


async def test_the_answer_is_the_reminder_as_the_database_holds_it(server, db):
    note = _board_note(db)
    before = datetime.now(timezone.utc)
    res = await server.call(SET, note_id=note, in_minutes=90, time_zone=JLM)
    after = datetime.now(timezone.utc)

    assert res["ok"] is True and res["replaced"] is None
    [doc] = server.reminders()
    assert res["reminder"]["remind_at"] == doc["remind_at"].isoformat()
    assert res["reminder"]["local_time"] == doc["remind_at"].astimezone(
        __import__("zoneinfo").ZoneInfo(JLM)).isoformat(timespec="minutes")
    assert 90 * 60 - 1 <= res["reminder"]["in_seconds"] <= 90 * 60 + 1
    assert before + timedelta(minutes=90) - timedelta(seconds=1) <= doc["remind_at"] <= after + timedelta(minutes=90)
    assert set(res) == {"ok", "reminder", "replaced"}, "note_id ו-time_zone הם הד של מה שהסוכן שלח"


async def test_without_a_zone_there_is_no_local_time_in_the_answer(server, db):
    res = await server.call(SET, note_id=_board_note(db), in_minutes=5)
    assert set(res["reminder"]) == {"remind_at", "in_seconds"}


async def test_a_local_time_in_the_spring_gap_answers_the_shifted_time(server, db, monkeypatch):
    """הד מחושב מהמועד שנשמר: 02:30 שאינו קיים ב-26.03.2027 חוזר כ-03:30 — סטייה גלויה."""
    import mcp_server.handlers as handlers

    monkeypatch.setattr(handlers, "_now", lambda: datetime(2027, 3, 1, 9, 0, tzinfo=timezone.utc))
    res = await server.call(SET, note_id=_board_note(db), local_time="2027-03-26T02:30", time_zone=JLM)
    assert res["ok"] is True, res
    assert res["reminder"]["local_time"] == "2027-03-26T03:30+03:00"
    assert res["reminder"]["remind_at"] == "2027-03-26T00:30:00+00:00"


async def test_setting_again_replaces_and_says_what_it_replaced(server, db):
    note = _board_note(db)
    first = await server.call(SET, note_id=note, in_minutes=60, time_zone=JLM)
    second = await server.call(SET, note_id=note, in_minutes=120, time_zone=JLM)

    assert second["replaced"] == {"remind_at": first["reminder"]["remind_at"],
                                  "local_time": first["reminder"]["local_time"]}
    [doc] = server.reminders()
    assert doc["remind_at"].isoformat() == second["reminder"]["remind_at"]


async def test_a_reminder_the_user_already_acknowledged_is_not_reported_as_replaced(server, db):
    note = _board_note(db)
    await server.call(SET, note_id=note, in_minutes=60)
    db.note_reminders.update_one({"note_id": note}, {"$set": acknowledge_fields(datetime.now(timezone.utc))})
    assert (await server.call(SET, note_id=note, in_minutes=30))["replaced"] is None


async def test_cancel_reports_what_it_cancelled_and_then_null(server, db):
    note = _board_note(db)
    set_ = await server.call(SET, note_id=note, in_minutes=60)
    db.note_reminders.insert_one({"user_id": USER, "note_id": note, "status": "pending", "ack_at": None,
                                  "remind_at": datetime.now(timezone.utc) + timedelta(days=2)})  # כפול

    first = await server.call(CANCEL, note_id=note)
    assert first == {"ok": True, "cancelled": {"remind_at": set_["reminder"]["remind_at"]}}
    assert server.reminders() == [], "גם הכפול נמחק"
    assert await server.call(CANCEL, note_id=note) == {"ok": True, "cancelled": None}


async def test_a_note_deleted_between_the_write_and_the_recheck_leaves_no_reminder(server, db, monkeypatch):
    """דטרמיניסטי, בלי ``sleep``: מיד אחרי הכתיבה של הכלי ולפני הבדיקה החוזרת, הפתק נמחק (רק הפתק — כמו
    ``delete_note`` שהספיק למחוק את הפתק ועוד לא את התזכורות). הבדיקה החוזרת מוצאת שהוא חסר ומוחקת את
    מה שנכתב: ``not_found``, ושום תזכורת לא נשארת. הסדר ההפוך — מחיקה לפני הכתיבה — נבדק ב-
    ``tests/test_note_reminder_store_mongo.py``."""
    note = _board_note(db)
    real = server.backend._reminders_coll

    class _DeletedRightAfter:
        def __init__(self, coll):
            self._coll = coll

        def find_one_and_update(self, *args, **kwargs):
            out = self._coll.find_one_and_update(*args, **kwargs)
            db.sticky_notes.delete_one({"_id": ObjectId(note)})
            return out

        def delete_many(self, *args, **kwargs):
            return self._coll.delete_many(*args, **kwargs)

    monkeypatch.setattr(server.backend, "_reminders_coll", lambda: _DeletedRightAfter(real()))
    assert await server.call(SET, note_id=note, in_minutes=30) == {"ok": False, "error": "not_found"}
    assert server.reminders() == []


# == הזמן, כמו שהוא עובר בפרוטוקול ======================================================================


async def test_minutes_as_sent_over_the_protocol(server, db):
    """מה ש-``StrictInt`` ו-``pre_parse_json`` עושים לפני שגוף הכלי רץ (``Ck-MCP-Handoff``, "הערך שהכלי
    מקבל אינו תמיד הערך שנשלח"). ``true`` ומחרוזת של ספרה נדחים בסכמה, לפני הכלי: ``pre_parse_json``
    מחליף מחרוזת רק ב-``None``, ברשימה או במילון שיוצאים ממנה, ולכן ``"5"`` מגיע כמחרוזת ו-``strict``
    דוחה אותה (נמדד ב-``mcp`` 1.28.1, דרך ``call_tool``). אפס ושלילי נדחים בכלי, עם הגבולות. ושום דבר
    לא נכתב בכל הדחיות."""
    note = _board_note(db)
    for bad in (True, "5"):
        res = await server.call(SET, note_id=note, in_minutes=bad)
        assert "in_minutes" in res.get("tool_error", ""), (bad, res)
    for bad in (0, -5):
        res = await server.call(SET, note_id=note, in_minutes=bad)
        assert res["error"] == "invalid_in_minutes" and res["min"] == 1, res
    assert server.reminders() == []

    res = await server.call(SET, note_id=note, in_minutes=5)
    assert res["ok"] is True and 299 <= res["reminder"]["in_seconds"] <= 301


async def test_time_refusals_reach_the_agent_and_write_nothing(server, db):
    note = _board_note(db)
    cases = [
        ({"local_time": "2026-12-04T14:30Z", "time_zone": JLM}, "local_time_has_offset"),
        ({"local_time": _future_local(), "time_zone": "Mars/Olympus"}, "unknown_time_zone"),
        ({"local_time": _future_local()}, "local_time_needs_time_zone"),
        ({"local_time": "2020-01-01T09:00", "time_zone": JLM}, "time_in_past"),
        ({"local_time": _future_local(days=400), "time_zone": JLM}, "time_too_far"),
        ({"in_minutes": 5, "local_time": _future_local(), "time_zone": JLM}, "in_minutes_and_local_time"),
        ({}, "time_required"),
    ]
    for args, error in cases:
        res = await server.call(SET, note_id=note, **args)
        assert res.get("error") == error, (args, res)
    past = await server.call(SET, note_id=note, local_time="2020-01-01T09:00", time_zone=JLM)
    assert set(past["now"]) == {"utc", "local_time"}
    assert server.reminders() == []


async def test_a_local_time_with_its_zone_is_stored_at_that_instant(server, db):
    note = _board_note(db)
    when = _future_local(days=2, hour=14)
    res = await server.call(SET, note_id=note, local_time=when, time_zone=JLM)
    from zoneinfo import ZoneInfo

    expected = datetime.strptime(when, "%Y-%m-%dT%H:%M").replace(tzinfo=ZoneInfo(JLM)).astimezone(timezone.utc)
    [doc] = server.reminders()
    assert doc["remind_at"] == occurrence_key(expected)
    assert res["reminder"]["local_time"].startswith(when)
