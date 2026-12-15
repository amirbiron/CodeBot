"""החותמת "הוחלט בלעדיך" בוובאפ — "נראתה", כיבוי, ומה שכל תשובה לדפדפן נושאת. רץ ב-CI.

הראוטים נבדקים מול הדמה המשותפת עם הסמנטיקה של מונגו (``tests/_notes_mongo_fake.py``): שוויון ל-``None`` שתופס
גם שדה חסר, ``find_one_and_update`` שמחזיר ``None`` כשהמסנן לא תפס, ומשני שמפגר כשבדיקה מבקשת. **הדפדפן שולח בחזרה
את האסימון שהשרת שלח** (``stamp_id``), ולכן כל בדיקה כאן לוקחת אותו מתשובה של השרת — הפתק המלא, הדגימה או הכרטיס —
ולא בונה אותו ביד. **והדלקה חדשה נבנית ב-``decision_stamp_lit``** (``_relight``), כמו שה-MCP כותב אותה: בדיקה שמחליפה
רק את הזמן הייתה בודקת את הזהות הישנה.
"""

from __future__ import annotations

import datetime as dt

import pytest

flask = pytest.importorskip("flask")

import sticky_notes_target as snt  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _notes_mongo_fake import USER, _Coll, _DB, make_client  # noqa: E402

AT = snt.DECISION_STAMP_FIELD
SID = snt.DECISION_STAMP_ID_FIELD
SEEN = snt.DECISION_STAMP_SEEN_FIELD
NOW = dt.datetime(2026, 12, 15, 9, 0, tzinfo=dt.timezone.utc)
LIT = dt.datetime(2026, 12, 15, 8, 30, 12, 345000, tzinfo=dt.timezone.utc)
#: האסימון של ההדלקה שבפתק — בצורה של ``new_decision_stamp_id``.
TOKEN = "0123456789abcdef0123456789abcdef"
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


def _lit(**extra):
    """פתק שהחותמת שלו דולקת — ההדלקה ``LIT`` / ``TOKEN``."""
    return _note(**{AT: LIT, SID: TOKEN, **extra})


def _relight(doc, at):
    """סוכן מדליק שוב — הכתיבה של ה-MCP עצמה (``decision_stamp_lit``), על המסמך שבמסד. מחזיר את האסימון החדש."""
    write = snt.decision_stamp_lit(at)
    doc.update(write.set_fields)
    for field in write.unset_fields:
        doc.pop(field, None)
    return write.set_fields[SID]


def _shown(client, oid=OID) -> str:
    """ההדלקה כמו שהדפדפן קיבל אותה — האסימון מהפתק המלא."""
    body = client.get(f"/api/sticky-notes/note/{oid}").get_json()
    return body["note"][SID]


def _seen(client, stamp_id, oid=OID):
    return client.post(f"/api/sticky-notes/note/{oid}/decision-stamp/seen", json={"stamp_id": stamp_id})


def _clear(client, stamp_id, oid=OID):
    return client.post(f"/api/sticky-notes/note/{oid}/decision-stamp/clear", json={"stamp_id": stamp_id})


# -- מה שהדפדפן מקבל --------------------------------------------------------------------


def test_every_answer_carries_the_same_lighting(client):
    """הפתק המלא, רשימת הלוח, הדגימה והכרטיס בעמוד הקבצים — אותו אסימון, ואותו זמן בשלוש ספרות אחרי הנקודה."""
    client.db.note_boards.docs.append({"_id": BOARD, "user_id": USER, "name": "לוח"})
    client.db.sticky_notes.docs.append(_lit(**{snt.FILES_PAGE_PIN_FIELD: NOW}))

    full = client.get(f"/api/sticky-notes/note/{OID}").get_json()["note"]
    listed = client.get(f"/api/sticky-notes/board/{BOARD}").get_json()["notes"][0]
    polled = client.get(f"/api/sticky-notes/board/{BOARD}?versions=1").get_json()["notes"][0]
    card = client.get("/api/sticky-notes/files-page").get_json()["notes"][0]

    assert full[SID] == TOKEN and full[AT] == "2026-12-15T08:30:12.345+00:00"
    for row in (listed, polled, card):
        assert (row[SID], row[AT], row["decided_without_you_seen"]) == (TOKEN, full[AT], False), row


def test_a_note_without_a_stamp_says_so(client):
    client.db.sticky_notes.docs.append(_note())
    note = client.get(f"/api/sticky-notes/note/{OID}").get_json()["note"]
    assert note[AT] is None and note[SID] is None and note["decided_without_you_seen"] is False


@pytest.mark.parametrize(
    "bad",
    [
        {AT: "2026-12-15T08:30:12Z", SID: TOKEN}, {AT: True, SID: TOKEN}, {AT: 5, SID: TOKEN},
        # חותמת בלי אסימון תקין הייתה חותמת שאי אפשר לכבות
        {AT: LIT}, {AT: LIT, SID: "x"}, {AT: LIT, SID: 5},
    ],
)
def test_a_stamp_without_a_date_and_a_token_is_no_stamp(client, bad):
    """``decision_stamp_state`` — זמן (רק ``datetime``) ואסימון תקין יחד, ו"נראתה" בלי חותמת אינו "נראתה"."""
    client.db.sticky_notes.docs.append(_note(**bad, **{SEEN: NOW}))
    note = client.get(f"/api/sticky-notes/note/{OID}").get_json()["note"]
    assert note[AT] is None and note[SID] is None and note["decided_without_you_seen"] is False


def test_the_poll_reads_the_stamp_without_the_body(client):
    client.db.note_boards.docs.append({"_id": BOARD, "user_id": USER, "name": "לוח"})
    client.db.sticky_notes.docs.append(_lit(**{SEEN: NOW}))
    row = client.get(f"/api/sticky-notes/board/{BOARD}?versions=1").get_json()["notes"][0]
    assert row["decided_without_you_seen"] is True and row[SID] == TOKEN and "content" not in row
    [(_, _query, projection)] = [c for c in client.db.sticky_notes.calls if c[0] == "find"]
    assert projection.get(AT) == projection.get(SID) == projection.get(SEEN) == 1 and "content" not in projection


# -- "נראתה" --------------------------------------------------------------------------


def test_seen_is_written_on_the_shown_lighting_and_is_not_an_edit(client):
    client.db.sticky_notes.docs.append(_lit())
    res = _seen(client, _shown(client))
    body = res.get_json()
    stored = client.db.sticky_notes.docs[0]
    assert res.status_code == 200 and body["outcome"] == "seen", body
    assert isinstance(stored[SEEN], dt.datetime) and stored[AT] == LIT and stored[SID] == TOKEN
    assert body["decided_without_you_seen"] is True and body[SID] == TOKEN
    assert body[AT] == "2026-12-15T08:30:12.345+00:00"
    assert stored["updated_at"] == NOW


def test_seen_twice_writes_once(client):
    client.db.sticky_notes.docs.append(_lit())
    shown = _shown(client)
    assert _seen(client, shown).get_json()["outcome"] == "seen"
    first = client.db.sticky_notes.docs[0][SEEN]
    again = _seen(client, shown).get_json()
    assert again["outcome"] == "already_seen" and again["decided_without_you_seen"] is True
    assert client.db.sticky_notes.docs[0][SEEN] == first


def test_seen_on_an_old_lighting_does_not_mark_the_new_one(client):
    """סוכן הדליק שוב אחרי שהמסך הציג את ההדלקה הקודמת: הנגיעה אינה מסמנת את החדשה כנראתה."""
    client.db.sticky_notes.docs.append(_lit())
    shown = _shown(client)
    fresh = _relight(client.db.sticky_notes.docs[0], LIT + dt.timedelta(minutes=3))
    body = _seen(client, shown).get_json()
    assert body["outcome"] == "relit" and body["decided_without_you_seen"] is False
    assert body[SID] == fresh and body[AT] == "2026-12-15T08:33:12.345+00:00"
    assert SEEN not in client.db.sticky_notes.docs[0]


# -- כיבוי ----------------------------------------------------------------------------


def test_clearing_removes_every_field_and_is_not_an_edit(client, monkeypatch):
    events = []
    monkeypatch.setattr(client.api, "emit_event", lambda name, **fields: events.append((name, fields)))
    client.db.sticky_notes.docs.append(_lit(**{SEEN: NOW}))
    res = _clear(client, _shown(client))
    body = res.get_json()
    stored = client.db.sticky_notes.docs[0]
    assert res.status_code == 200 and body["outcome"] == "cleared", body
    assert not {AT, SID, SEEN} & set(stored) and stored["updated_at"] == NOW
    assert body[AT] is None and body[SID] is None and body["decided_without_you_seen"] is False
    assert [name for name, _ in events] == ["sticky_note_decision_stamp_cleared"]
    assert events[0][1]["note_id"] == OID


def test_clearing_an_old_lighting_leaves_the_new_one_lit(client, monkeypatch):
    """הכיבוי חל על ההדלקה שהמסך הציג. הדלקה חדשה נשארת, והתשובה מחזירה אותה — כדי שהחותמת תוצג מחדש."""
    events = []
    monkeypatch.setattr(client.api, "emit_event", lambda name, **fields: events.append(name))
    client.db.sticky_notes.docs.append(_lit())
    shown = _shown(client)
    fresh = _relight(client.db.sticky_notes.docs[0], LIT + dt.timedelta(minutes=3))
    body = _clear(client, shown).get_json()
    assert body["outcome"] == "relit" and body[SID] == fresh and body[AT] == "2026-12-15T08:33:12.345+00:00"
    assert client.db.sticky_notes.docs[0][SID] == fresh and events == []


def test_two_lightings_in_one_millisecond_are_two_lightings(client, monkeypatch):
    """**הזהות היא האסימון, ולא הזמן.** סוכן מדליק שוב באותה מילישנייה בדיוק — הזמן במסד זהה — והמסך עוד מציג את
    ההדלקה הראשונה. הכיבוי וה"נראתה" ממנו אינם נוגעים בשנייה. כשהזמן היה הזהות, שתי ההדלקות היו נראות כאחת, והכיבוי
    היה מכבה החלטות שהמשתמש עוד לא ראה."""
    events = []
    monkeypatch.setattr(client.api, "emit_event", lambda name, **fields: events.append(name))
    client.db.sticky_notes.docs.append(_note())
    stored = client.db.sticky_notes.docs[0]
    # שתי ההדלקות נכתבות כמו שסוכן כותב אותן (``decision_stamp_lit``), באותו רגע בדיוק
    first = _relight(stored, LIT)
    shown = _shown(client)
    fresh = _relight(stored, LIT)
    assert shown == first and stored[AT] == LIT and fresh != shown  # אותו זמן, הדלקה אחרת

    seen = _seen(client, shown).get_json()
    cleared = _clear(client, shown).get_json()
    assert seen["outcome"] == cleared["outcome"] == "relit"
    assert cleared[SID] == fresh and cleared["decided_without_you_seen"] is False
    assert stored[SID] == fresh and stored[AT] == LIT and SEEN not in stored and events == []


def test_a_lighting_between_the_screen_and_the_write_is_relit(client, monkeypatch):
    """ההדלקה החדשה נוחתת ממש לפני הכתיבה — המסנן (ההדלקה שהוצגה) אינו תופס, והכיבוי אינו כותב."""
    client.db.sticky_notes.docs.append(_lit())
    shown = _shown(client)
    coll = client.db.sticky_notes
    real = coll.find_one_and_update
    fresh = []

    def racing(query, update, projection=None, return_document=None):
        fresh.append(_relight(coll.docs[0], LIT + dt.timedelta(seconds=1)))
        return real(query, update, projection=projection, return_document=return_document)

    monkeypatch.setattr(coll, "find_one_and_update", racing)
    body = _clear(client, shown).get_json()
    assert body["outcome"] == "relit" and coll.docs[0][SID] == fresh[0] == body[SID]


@pytest.mark.parametrize("route, already", [(_seen, "already_seen"), (_clear, "already_cleared")])
def test_the_read_after_a_missed_write_is_from_the_primary(client, route, already):
    """**הקריאה שמסווגת כתיבה שלא תפסה — מה-primary.** ה-read preference יכול להגיע מ-``MONGODB_URL``; משני שמפגר
    עוד מחזיק את ההדלקה שהמסך הציג, ובלי primary התשובה הייתה ``already_*`` עם ההדלקה הישנה — במקום ``relit``. הדמה
    מדמה משני כזה (``lagging_secondary``): קריאה רגילה עונה מהצילום, ורק מבט שביקש ``ReadPreference.PRIMARY`` —
    מהמסד."""
    import copy

    from pymongo import ReadPreference

    client.db.sticky_notes.docs.append(_lit())
    shown = _shown(client)
    coll = client.db.sticky_notes
    coll.lagging_secondary = copy.deepcopy(coll.docs)  # המשני לא ראה את ההדלקה החדשה
    fresh = _relight(coll.docs[0], LIT + dt.timedelta(minutes=3))
    body = route(client, shown).get_json()
    assert body["outcome"] == "relit" and body["outcome"] != already
    assert body[SID] == fresh and body["decided_without_you_seen"] is False
    assert ("with_options", ReadPreference.PRIMARY) in coll.calls


def test_clearing_twice_is_already_cleared(client):
    client.db.sticky_notes.docs.append(_lit())
    shown = _shown(client)
    assert _clear(client, shown).get_json()["outcome"] == "cleared"
    again = _clear(client, shown)
    assert again.status_code == 200 and again.get_json()["outcome"] == "already_cleared"


def test_archiving_drops_the_stamp_so_a_later_clear_is_already_cleared(client):
    client.db.sticky_notes.docs.append(_lit(title="שם", **{SEEN: NOW}))
    shown = _shown(client)
    res = client.post(f"/api/sticky-notes/note/{OID}/archive", json={})
    assert res.status_code == 200, res.get_json()
    stored = client.db.sticky_notes.docs[0]
    assert not {AT, SID, SEEN} & set(stored) and res.get_json()["note"][SID] is None
    assert _clear(client, shown).get_json()["outcome"] == "already_cleared"


# -- קלט ובעלות --------------------------------------------------------------------------


@pytest.mark.parametrize("route", [_seen, _clear])
def test_a_note_of_another_user_or_that_does_not_exist_is_404(client, route):
    client.db.sticky_notes.docs.append(_lit(user_id=USER + 1))
    res = route(client, TOKEN)
    assert res.status_code == 404 and res.get_json()["error"] == "note_not_found"
    assert client.db.sticky_notes.docs[0][SID] == TOKEN and SEEN not in client.db.sticky_notes.docs[0]


@pytest.mark.parametrize("path", ["seen", "clear"])
@pytest.mark.parametrize(
    "body, error",
    [
        ({}, "missing_stamp_id"),
        ({"stamp_id": ""}, "missing_stamp_id"),
        ({"stamp_id": None}, "missing_stamp_id"),
        # הגוף של לקוח מלפני האסימון — הזמן אינו הזהות
        ({"lit_at": "2026-12-15T08:30:12.345+00:00"}, "missing_stamp_id"),
        ({"stamp_id": "2026-12-15T08:30:12.345+00:00"}, "invalid_stamp_id"),
        ({"stamp_id": "yesterday"}, "invalid_stamp_id"),
        ({"stamp_id": 12}, "invalid_stamp_id"),
        ({"stamp_id": [TOKEN]}, "invalid_stamp_id"),
        ({"stamp_id": TOKEN.upper()}, "invalid_stamp_id"),
        # אופרטור של מונגו במקום אסימון היה הופך את "אותה הדלקה" לתנאי שתופס כל הדלקה
        ({"stamp_id": {"$ne": None}}, "invalid_stamp_id"),
    ],
)
def test_the_shown_lighting_is_external_input(client, path, body, error):
    client.db.sticky_notes.docs.append(_lit())
    res = client.post(f"/api/sticky-notes/note/{OID}/decision-stamp/{path}", json=body)
    assert res.status_code == 400 and res.get_json()["error"] == error
    assert client.db.sticky_notes.docs[0] == _lit()


@pytest.mark.parametrize("path", ["seen", "clear"])
def test_a_body_that_is_not_an_object_is_400(client, path):
    res = client.post(f"/api/sticky-notes/note/{OID}/decision-stamp/{path}", json=["x"])
    assert res.status_code == 400 and res.get_json()["error"] == "invalid_payload"


@pytest.mark.parametrize("path", ["seen", "clear"])
def test_a_bad_note_id_is_400(client, path):
    res = client.post(f"/api/sticky-notes/note/zzz/decision-stamp/{path}", json={"stamp_id": TOKEN})
    assert res.status_code == 400 and res.get_json()["error"] == "invalid_note_id"


def test_a_failed_read_after_a_missed_write_is_500_and_not_success(client, monkeypatch):
    from types import SimpleNamespace

    client.db.sticky_notes.docs.append(_note())
    coll = client.db.sticky_notes

    def down(*a, **k):
        raise RuntimeError("db down")

    # הקריאה החוזרת עוברת במבט מה-primary (``with_options``), ולכן הכשל מוזרק שם
    monkeypatch.setattr(coll, "with_options", lambda **kw: SimpleNamespace(find_one=down))
    res = _clear(client, TOKEN)
    assert res.status_code == 500


# -- גיבוי: הייצוא והשחזור, מסלול מלא ----------------------------------------------------


def test_the_stamp_and_seen_survive_an_export_and_a_restore():
    """הייצוא ממיר את שני הזמנים ל-ISO (``_export_sticky_notes``), והשחזור מחזיר אותם עם הפתק
    (``_restored_note_doc``), עם אסימון חדש. מהמסד ← ZIP ← מסד, דרך JSON, כמו בגיבוי אמיתי."""
    import json
    from types import SimpleNamespace

    from services.personal_backup_service import PersonalBackupService, _restored_note_doc

    raw = _DB()
    raw.sticky_notes = _Coll([_lit(**{SEEN: NOW})])
    raw.note_boards = _Coll([{"_id": BOARD, "user_id": USER, "name": "לוח"}])
    raw.code_snippets = _Coll()
    exported = json.loads(json.dumps(
        PersonalBackupService(SimpleNamespace(db=raw))._export_sticky_notes(USER), ensure_ascii=False))

    assert exported[0][AT] == LIT.isoformat() and exported[0][SEEN] == NOW.isoformat()
    doc = _restored_note_doc(exported[0], kind="board", target={"board_id": BOARD}, user_id=USER, now=NOW)
    assert doc[AT] == LIT and doc[SEEN] == NOW
    assert snt.decision_stamp_state(doc).stamp_id == doc[SID] != TOKEN
