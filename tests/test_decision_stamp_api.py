"""החותמת "הוחלט בלעדיך" בוובאפ — "נראתה", כיבוי, ומה שכל תשובה לדפדפן נושאת. רץ ב-CI.

הראוטים נבדקים מול הדמה המשותפת עם הסמנטיקה של מונגו (``tests/_notes_mongo_fake.py``): שוויון ל-``None`` שתופס
גם שדה חסר, ו-``find_one_and_update`` שמחזיר ``None`` כשהמסנן לא תפס. **הדפדפן שולח בחזרה את המחרוזת שהשרת שלח**
(``lit_at``), ולכן כל בדיקה כאן לוקחת אותה מתשובה של השרת — הפתק המלא, הדגימה או הכרטיס — ולא בונה אותה ביד:
בדיקה שבונה את המחרוזת בעצמה הייתה עוברת גם כשהפורמט בתשובה ובפענוח נסחפו זה מזה.
"""

from __future__ import annotations

import datetime as dt

import pytest

flask = pytest.importorskip("flask")

import sticky_notes_target as snt  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _notes_mongo_fake import USER, _Coll, _DB, make_client  # noqa: E402

AT = snt.DECISION_STAMP_FIELD
SEEN = snt.DECISION_STAMP_SEEN_FIELD
NOW = dt.datetime(2026, 12, 15, 9, 0, tzinfo=dt.timezone.utc)
LIT = dt.datetime(2026, 12, 15, 8, 30, 12, 345000, tzinfo=dt.timezone.utc)
OID = "a" * 24
BOARD = "b" * 24


@pytest.fixture
def client(monkeypatch):
    return make_client(monkeypatch, flask)


def _note(oid=OID, **extra):
    doc = {
        "_id": oid, "user_id": USER, "board_id": BOARD, "content": "תוכנית", "color": "yellow", "mode": "surface",
        "width": 300, "height": 240, "created_at": NOW, "updated_at": NOW,
    }
    doc.update(extra)
    return doc


def _shown(client, oid=OID) -> str:
    """ההדלקה כמו שהדפדפן קיבל אותה — מהפתק המלא."""
    body = client.get(f"/api/sticky-notes/note/{oid}").get_json()
    return body["note"][AT]


def _seen(client, lit_at, oid=OID):
    return client.post(f"/api/sticky-notes/note/{oid}/decision-stamp/seen", json={"lit_at": lit_at})


def _clear(client, lit_at, oid=OID):
    return client.post(f"/api/sticky-notes/note/{oid}/decision-stamp/clear", json={"lit_at": lit_at})


# -- מה שהדפדפן מקבל --------------------------------------------------------------------


def test_every_answer_carries_the_same_lighting_string(client):
    """הפתק המלא, רשימת הלוח, הדגימה והכרטיס בעמוד הקבצים — אותה מחרוזת, בשלוש ספרות אחרי הנקודה."""
    client.db.note_boards.docs.append({"_id": BOARD, "user_id": USER, "name": "לוח"})
    client.db.sticky_notes.docs.append(_note(**{AT: LIT, snt.FILES_PAGE_PIN_FIELD: NOW}))

    full = _shown(client)
    listed = client.get(f"/api/sticky-notes/board/{BOARD}").get_json()["notes"][0]
    polled = client.get(f"/api/sticky-notes/board/{BOARD}?versions=1").get_json()["notes"][0]
    card = client.get("/api/sticky-notes/files-page").get_json()["notes"][0]

    assert full == "2026-12-15T08:30:12.345+00:00"
    assert listed[AT] == polled[AT] == card[AT] == full
    assert listed["decided_without_you_seen"] is polled["decided_without_you_seen"] is card["decided_without_you_seen"] is False


def test_a_note_without_a_stamp_says_so(client):
    client.db.sticky_notes.docs.append(_note())
    note = client.get(f"/api/sticky-notes/note/{OID}").get_json()["note"]
    assert note[AT] is None and note["decided_without_you_seen"] is False


@pytest.mark.parametrize("bad", ["2026-12-15T08:30:12Z", True, 5])
def test_a_stamp_that_is_not_a_date_is_no_stamp(client, bad):
    """``decision_stamp_state`` — רק ``datetime`` נחשב, ו"נראתה" בלי חותמת אינו "נראתה"."""
    client.db.sticky_notes.docs.append(_note(**{AT: bad, SEEN: NOW}))
    note = client.get(f"/api/sticky-notes/note/{OID}").get_json()["note"]
    assert note[AT] is None and note["decided_without_you_seen"] is False


def test_the_poll_reads_the_stamp_without_the_body(client):
    client.db.note_boards.docs.append({"_id": BOARD, "user_id": USER, "name": "לוח"})
    client.db.sticky_notes.docs.append(_note(**{AT: LIT, SEEN: NOW}))
    row = client.get(f"/api/sticky-notes/board/{BOARD}?versions=1").get_json()["notes"][0]
    assert row["decided_without_you_seen"] is True and "content" not in row
    [(_, _query, projection)] = [c for c in client.db.sticky_notes.calls if c[0] == "find"]
    assert projection.get(AT) == 1 and projection.get(SEEN) == 1 and "content" not in projection


# -- "נראתה" --------------------------------------------------------------------------


def test_seen_is_written_on_the_shown_lighting_and_is_not_an_edit(client):
    client.db.sticky_notes.docs.append(_note(**{AT: LIT}))
    res = _seen(client, _shown(client))
    body = res.get_json()
    stored = client.db.sticky_notes.docs[0]
    assert res.status_code == 200 and body["outcome"] == "seen", body
    assert isinstance(stored[SEEN], dt.datetime) and stored[AT] == LIT
    assert body["decided_without_you_seen"] is True and body[AT] == "2026-12-15T08:30:12.345+00:00"
    assert stored["updated_at"] == NOW


def test_seen_twice_writes_once(client):
    client.db.sticky_notes.docs.append(_note(**{AT: LIT}))
    shown = _shown(client)
    assert _seen(client, shown).get_json()["outcome"] == "seen"
    first = client.db.sticky_notes.docs[0][SEEN]
    again = _seen(client, shown).get_json()
    assert again["outcome"] == "already_seen" and again["decided_without_you_seen"] is True
    assert client.db.sticky_notes.docs[0][SEEN] == first


def test_seen_on_an_old_lighting_does_not_mark_the_new_one(client):
    """סוכן הדליק שוב אחרי שהמסך הציג את ההדלקה הקודמת: הנגיעה אינה מסמנת את החדשה כנראתה."""
    client.db.sticky_notes.docs.append(_note(**{AT: LIT}))
    shown = _shown(client)
    relit = LIT + dt.timedelta(minutes=3)
    client.db.sticky_notes.docs[0][AT] = relit
    body = _seen(client, shown).get_json()
    assert body["outcome"] == "relit" and body["decided_without_you_seen"] is False
    assert body[AT] == "2026-12-15T08:33:12.345+00:00"
    assert SEEN not in client.db.sticky_notes.docs[0]


# -- כיבוי ----------------------------------------------------------------------------


def test_clearing_removes_both_fields_and_is_not_an_edit(client, monkeypatch):
    events = []
    monkeypatch.setattr(client.api, "emit_event", lambda name, **fields: events.append((name, fields)))
    client.db.sticky_notes.docs.append(_note(**{AT: LIT, SEEN: NOW}))
    res = _clear(client, _shown(client))
    body = res.get_json()
    stored = client.db.sticky_notes.docs[0]
    assert res.status_code == 200 and body["outcome"] == "cleared", body
    assert AT not in stored and SEEN not in stored and stored["updated_at"] == NOW
    assert body[AT] is None and body["decided_without_you_seen"] is False
    assert [name for name, _ in events] == ["sticky_note_decision_stamp_cleared"]
    assert events[0][1]["note_id"] == OID


def test_clearing_an_old_lighting_leaves_the_new_one_lit(client, monkeypatch):
    """הכיבוי חל על ההדלקה שהמסך הציג. הדלקה חדשה נשארת, והתשובה מחזירה אותה — כדי שהחותמת תוצג מחדש."""
    events = []
    monkeypatch.setattr(client.api, "emit_event", lambda name, **fields: events.append(name))
    client.db.sticky_notes.docs.append(_note(**{AT: LIT}))
    shown = _shown(client)
    relit = LIT + dt.timedelta(minutes=3)
    client.db.sticky_notes.docs[0][AT] = relit
    body = _clear(client, shown).get_json()
    assert body["outcome"] == "relit" and body[AT] == "2026-12-15T08:33:12.345+00:00"
    assert client.db.sticky_notes.docs[0][AT] == relit and events == []


def test_a_lighting_between_the_screen_and_the_write_is_relit(client, monkeypatch):
    """ההדלקה החדשה נוחתת ממש לפני הכתיבה — המסנן (ההדלקה שהוצגה) אינו תופס, והכיבוי אינו כותב."""
    client.db.sticky_notes.docs.append(_note(**{AT: LIT}))
    shown = _shown(client)
    coll = client.db.sticky_notes
    real = coll.find_one_and_update
    relit = LIT + dt.timedelta(seconds=1)

    def racing(query, update, projection=None, return_document=None):
        coll.docs[0][AT] = relit
        return real(query, update, projection=projection, return_document=return_document)

    monkeypatch.setattr(coll, "find_one_and_update", racing)
    body = _clear(client, shown).get_json()
    assert body["outcome"] == "relit" and coll.docs[0][AT] == relit


def test_clearing_twice_is_already_cleared(client):
    client.db.sticky_notes.docs.append(_note(**{AT: LIT}))
    shown = _shown(client)
    assert _clear(client, shown).get_json()["outcome"] == "cleared"
    again = _clear(client, shown)
    assert again.status_code == 200 and again.get_json()["outcome"] == "already_cleared"


def test_archiving_drops_the_stamp_so_a_later_clear_is_already_cleared(client):
    client.db.sticky_notes.docs.append(_note(title="שם", **{AT: LIT, SEEN: NOW}))
    shown = _shown(client)
    res = client.post(f"/api/sticky-notes/note/{OID}/archive", json={})
    assert res.status_code == 200, res.get_json()
    stored = client.db.sticky_notes.docs[0]
    assert AT not in stored and SEEN not in stored and res.get_json()["note"][AT] is None
    assert _clear(client, shown).get_json()["outcome"] == "already_cleared"


# -- קלט ובעלות --------------------------------------------------------------------------


@pytest.mark.parametrize("route", [_seen, _clear])
def test_a_note_of_another_user_or_that_does_not_exist_is_404(client, route):
    client.db.sticky_notes.docs.append(_note(user_id=USER + 1, **{AT: LIT}))
    res = route(client, "2026-12-15T08:30:12.345+00:00")
    assert res.status_code == 404 and res.get_json()["error"] == "note_not_found"
    assert AT in client.db.sticky_notes.docs[0] and SEEN not in client.db.sticky_notes.docs[0]


@pytest.mark.parametrize("path", ["seen", "clear"])
@pytest.mark.parametrize(
    "body, error",
    [
        ({}, "missing_lit_at"),
        ({"lit_at": ""}, "missing_lit_at"),
        ({"lit_at": None}, "missing_lit_at"),
        ({"lit_at": "yesterday"}, "invalid_lit_at"),
        ({"lit_at": 12}, "invalid_lit_at"),
        ({"lit_at": ["2026-12-15T08:30:12.345+00:00"]}, "invalid_lit_at"),
        ({"lit_at": "0001-01-01T00:00:00+03:00"}, "invalid_lit_at"),
    ],
)
def test_the_shown_lighting_is_external_input(client, path, body, error):
    client.db.sticky_notes.docs.append(_note(**{AT: LIT}))
    res = client.post(f"/api/sticky-notes/note/{OID}/decision-stamp/{path}", json=body)
    assert res.status_code == 400 and res.get_json()["error"] == error
    assert client.db.sticky_notes.docs[0] == _note(**{AT: LIT})


@pytest.mark.parametrize("path", ["seen", "clear"])
def test_a_body_that_is_not_an_object_is_400(client, path):
    res = client.post(f"/api/sticky-notes/note/{OID}/decision-stamp/{path}", json=["x"])
    assert res.status_code == 400 and res.get_json()["error"] == "invalid_payload"


@pytest.mark.parametrize("path", ["seen", "clear"])
def test_a_bad_note_id_is_400(client, path):
    res = client.post(f"/api/sticky-notes/note/zzz/decision-stamp/{path}",
                      json={"lit_at": "2026-12-15T08:30:12.345+00:00"})
    assert res.status_code == 400 and res.get_json()["error"] == "invalid_note_id"


def test_a_failed_read_after_a_missed_write_is_500_and_not_success(client, monkeypatch):
    client.db.sticky_notes.docs.append(_note())
    coll = client.db.sticky_notes

    def down(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(coll, "find_one", down)
    res = _clear(client, "2026-12-15T08:30:12.345+00:00")
    assert res.status_code == 500


# -- גיבוי: הייצוא והשחזור, מסלול מלא ----------------------------------------------------


def test_the_stamp_and_seen_survive_an_export_and_a_restore():
    """הייצוא ממיר את שני השדות ל-ISO (``_export_sticky_notes``), והשחזור מחזיר אותם עם הפתק
    (``_restored_note_doc``). מהמסד ← ZIP ← מסד, דרך JSON, כמו בגיבוי אמיתי."""
    import json
    from types import SimpleNamespace

    from services.personal_backup_service import PersonalBackupService, _restored_note_doc

    raw = _DB()
    raw.sticky_notes = _Coll([_note(**{AT: LIT, SEEN: NOW})])
    raw.note_boards = _Coll([{"_id": BOARD, "user_id": USER, "name": "לוח"}])
    raw.code_snippets = _Coll()
    exported = json.loads(json.dumps(
        PersonalBackupService(SimpleNamespace(db=raw))._export_sticky_notes(USER), ensure_ascii=False))

    assert exported[0][AT] == LIT.isoformat() and exported[0][SEEN] == NOW.isoformat()
    doc = _restored_note_doc(exported[0], kind="board", target={"board_id": BOARD}, user_id=USER, now=NOW)
    assert doc[AT] == LIT and doc[SEEN] == NOW
