"""שרשורי תגובות בגיבוי האישי — ``threads_for_backup``, ``thread_backup_record`` ו-``restore_threads``.

השחזור כותב לאוסף ``note_threads`` רק דרך ``restore_threads`` (``tests/test_note_threads_single_writer.py``),
והרשומה שהוא מקבל מגיעה מקובץ ZIP שאפשר לערוך ביד — כלומר קלט חיצוני. מה שנבדק כאן: כל שדה נגזר מחושב
מחדש מהתגובות ולא נלקח מהגיבוי, שרשור פסול נדחה כולו ולא נחתך, והצורה שנשמרת זהה לזו שהכתיבה הרגילה שומרת.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from bson import ObjectId

import note_threads as nt
from _notes_mongo_fake import USER, _Coll

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
NOTE_ID = "a" * 24


def _comment(body, *, author=None, **extra):
    return {"id": str(ObjectId()), "author": author or nt.user_author(), "body": body, "created_at": NOW, **extra}


def _record(*comments, status=nt.STATUS_OPEN, **extra):
    record = {"status": status, "comments": list(comments), "created_at": NOW, **extra}
    return json.loads(json.dumps(record, default=str))


def _restore(*records):
    coll = _Coll()
    result = nt.restore_threads(coll, user_id=USER, note_id=NOTE_ID, threads=list(records))
    return coll, result


def test_a_restored_thread_has_the_shape_of_a_written_one():
    agent = nt.agent_author(client="claude-code", working_on="הגיבוי")
    coll, result = _restore(_record(_comment("שאלה"), _comment("תשובה", author=agent)))

    assert result == {"restored": 1, "already": 0, "refused": []}
    [doc] = coll.docs
    assert (doc["user_id"], doc["note_id"], doc["status"]) == (USER, NOTE_ID, nt.STATUS_OPEN)
    assert doc["comment_count"] == 2
    assert doc["body_bytes"] == nt.body_wire_bytes("שאלה") + nt.body_wire_bytes("תשובה")
    assert doc["last_author_kind"] == nt.AUTHOR_AGENT
    assert doc["last_at"] == NOW
    assert doc["revision"] == 1
    assert (doc["resolved_by"], doc["resolved_at"]) == (None, None)
    assert "deleted_count" not in doc
    assert doc["comments"][1]["author"] == agent


def test_derived_fields_in_the_backup_are_ignored():
    record = _record(_comment("א"), comment_count=50, body_bytes=1, last_author_kind="agent", revision=9)
    coll, _ = _restore(record)

    doc = coll.docs[0]
    assert (doc["comment_count"], doc["body_bytes"], doc["last_author_kind"], doc["revision"]) == (
        1, nt.body_wire_bytes("א"), nt.AUTHOR_USER, 1,
    )


def test_a_resolved_thread_keeps_who_resolved_it():
    agent = nt.agent_author(client="Gemini", working_on="סגירה")
    coll, result = _restore(_record(_comment("א"), status=nt.STATUS_RESOLVED, resolved_by=agent, resolved_at=NOW))

    assert result["restored"] == 1
    doc = coll.docs[0]
    assert doc["resolved_by"] == agent
    assert doc["resolved_at"] == NOW


def test_a_resolved_thread_without_a_resolver_is_refused():
    coll, result = _restore(_record(_comment("א"), status=nt.STATUS_RESOLVED))

    assert result == {"restored": 0, "already": 0, "refused": ["invalid_resolution"]}
    assert coll.docs == []


def test_the_deleted_comment_placeholder_comes_back_without_body_or_author():
    placeholder = {"id": str(ObjectId()), "created_at": NOW, "deleted_at": NOW}
    coll, result = _restore(_record(placeholder, _comment("אחריה")))

    assert result["restored"] == 1
    doc = coll.docs[0]
    assert doc["comments"][0] == {"id": placeholder["id"], "created_at": NOW, "deleted_at": NOW}
    assert doc["deleted_count"] == 1
    assert nt.live_comment_count(doc) == 1
    assert doc["body_bytes"] == nt.body_wire_bytes("אחריה")


def test_a_thread_whose_last_comment_is_the_placeholder_has_no_last_author():
    """כמו ``_delete_comment_pipeline``: "התגובה נמחקה" אינה נושאת כותב."""
    placeholder = {"id": str(ObjectId()), "created_at": NOW, "deleted_at": NOW}
    coll, _ = _restore(_record(placeholder))

    assert coll.docs[0]["last_author_kind"] is None


def test_one_bad_comment_refuses_the_whole_thread():
    coll, result = _restore(_record(_comment("טובה"), _comment("")), _record(_comment("שרשור אחר")))

    assert result == {"restored": 1, "already": 0, "refused": ["invalid_comment"]}
    assert [doc["comments"][0]["body"] for doc in coll.docs] == ["שרשור אחר"]


def test_an_author_that_is_not_a_user_or_a_valid_agent_is_refused():
    bad_agent = {"kind": "agent", "client": "x", "working_on": ""}
    _coll, result = _restore(_record(_comment("א", author=bad_agent)))

    assert result["refused"] == ["invalid_comment"]


def test_the_caps_refuse_rather_than_truncate():
    too_many = _record(*[_comment(str(i)) for i in range(nt.MAX_COMMENTS_PER_THREAD + 1)])
    long_body = _record(_comment("א" * (nt.MAX_COMMENT_CHARS + 1)))
    per_comment = "ב" * nt.MAX_COMMENT_CHARS
    too_heavy = _record(*[_comment(per_comment) for _ in range(nt.MAX_THREAD_BODY_BYTES // nt.body_wire_bytes(per_comment) + 1)])
    coll, result = _restore(too_many, long_body, too_heavy)

    assert result == {"restored": 0, "already": 0, "refused": ["too_many_comments", "invalid_comment", "thread_too_long"]}
    assert coll.docs == []


def test_duplicate_or_malformed_comment_ids_are_replaced():
    same = str(ObjectId())
    coll, _ = _restore(_record(_comment("א", id=same), _comment("ב", id=same), _comment("ג", id="not-hex")))

    ids = [c["id"] for c in coll.docs[0]["comments"]]
    assert ids[0] == same
    assert len(set(ids)) == 3
    assert all(nt.parse_thread_id(cid) == cid for cid in ids)


def test_records_that_are_not_threads_are_refused():
    _coll, result = _restore("x", {"status": "maybe", "comments": [_comment("א")]}, {"status": "open", "comments": []})

    assert result == {"restored": 0, "already": 0, "refused": ["invalid_thread", "invalid_status", "invalid_comments"]}


# הלוך-חזור מול הכותבים האמיתיים (``create_thread`` ו-``add_comment`` צריכים מונגו אמיתי):
# ``test_threads_written_by_the_real_writers_come_back_with_the_same_shape`` ב-``tests/test_personal_backup_restore_mongo.py``.


# -- זמנים פגומים, זהות, סדר, ותגובה פגומה במסד -----------------------------------


def test_a_malformed_edited_at_refuses_the_thread_instead_of_dropping_the_edit():
    """עד דצמבר 2026 ``edited_at`` פגום נשמט בשקט, והתגובה חזרה כאילו לא נערכה."""
    _coll, result = _restore(_record(_comment("א", edited_at="לא תאריך")))

    assert result == {"restored": 0, "already": 0, "refused": ["invalid_comment"]}


def test_a_time_that_overflows_utc_is_refused_instead_of_raising():
    """``0001-01-01T00:00+05:00`` נקרא, וההמרה ל-UTC יוצאת מטווח השנים (``OverflowError``). השרשור נדחה כמו כל
    זמן פגום, ושאר השרשורים של הפתק ממשיכים."""
    bad = _record({"id": str(ObjectId()), "author": nt.user_author(), "body": "א",
                   "created_at": "0001-01-01T00:00:00+05:00"})
    coll, result = _restore(bad, _record(_comment("תקין")))

    assert result == {"restored": 1, "already": 0, "refused": ["invalid_comment"]}
    assert coll.docs[0]["comments"][0]["body"] == "תקין"


def test_a_malformed_thread_created_at_refuses_the_thread_instead_of_replacing_it():
    """עד דצמבר 2026 ``created_at`` פגום של השרשור הוחלף בשקט בזמן התגובה הראשונה — כל זמן פגום אחר נדחה."""
    early = datetime(2026, 1, 1, tzinfo=timezone.utc)
    coll, result = _restore(_record(_comment("א"), created_at="לא תאריך"))

    assert result == {"restored": 0, "already": 0, "refused": ["invalid_thread"]}
    assert coll.docs == []

    # ``created_at`` חסר — נגזר מהתגובה הראשונה, כי ``create_thread`` כותב את שניהם מאותו שעון.
    missing = _record({**_comment("ב"), "created_at": early})
    del missing["created_at"]
    coll, result = _restore(missing)

    assert result == {"restored": 1, "already": 0, "refused": []}
    assert coll.docs[0]["created_at"] == early


def test_an_identity_repeated_inside_one_note_is_refused_not_counted_as_already():
    """הייצוא כותב כל ``_id`` פעם אחת; זהות שחוזרת היא רשומה פגומה, ולא "כבר שוחזר" שנבלע בשקט."""
    first = _record(_comment("א"), backup_id="1" * 24)
    second = _record(_comment("ב"), backup_id="1" * 24)
    coll, result = _restore(first, second)

    assert result == {"restored": 1, "already": 0, "refused": ["duplicate_backup_id"]}
    assert [doc["comments"][0]["body"] for doc in coll.docs] == ["א"]


def test_an_existing_note_gets_only_the_threads_it_lacks():
    coll = _Coll([
        {"_id": "f" * 24, "user_id": USER, "note_id": NOTE_ID, "restored_from": "1" * 24, "comments": []},
        {"_id": "2" * 24, "user_id": USER, "note_id": NOTE_ID, "comments": []},  # המקורי — שחזור לאותו חשבון
    ])
    records = [_record(_comment(body), backup_id=bid) for body, bid in (("א", "1" * 24), ("ב", "2" * 24), ("ג", "3" * 24))]
    result = nt.restore_threads(coll, user_id=USER, note_id=NOTE_ID, threads=records, existing_note=True)

    assert result == {"restored": 1, "already": 2, "refused": []}
    assert coll.docs[-1]["restored_from"] == "3" * 24
    assert coll.docs[-1]["comments"][0]["body"] == "ג"


def test_an_existing_note_does_not_take_a_thread_it_cannot_identify():
    coll = _Coll()
    result = nt.restore_threads(coll, user_id=USER, note_id=NOTE_ID, threads=[_record(_comment("א"))], existing_note=True)

    assert result == {"restored": 0, "already": 0, "refused": ["unidentified"]}
    assert coll.docs == []


class _NoSortColl(_Coll):
    """``find`` שמחזיר רשימה רגילה, בלי ``sort`` — מיון במסד היה נופל כאן."""

    def find(self, query, projection=None):
        return list(super().find(query, projection))


def test_threads_for_backup_orders_by_creation_without_sorting_in_the_database():
    early, late = datetime(2026, 1, 1, tzinfo=timezone.utc), datetime(2026, 2, 1, tzinfo=timezone.utc)
    coll = _NoSortColl([
        {"_id": "3" * 24, "user_id": USER, "note_id": NOTE_ID, "status": "open", "created_at": late, "comments": []},
        {"_id": "2" * 24, "user_id": USER, "note_id": NOTE_ID, "status": "open", "created_at": early, "comments": []},
        {"_id": "1" * 24, "user_id": USER, "note_id": NOTE_ID, "status": "open", "created_at": early, "comments": []},
    ])
    exported = nt.threads_for_backup(coll, user_id=USER, note_ids=[NOTE_ID])

    assert [record["backup_id"] for record in exported[NOTE_ID]] == ["1" * 24, "2" * 24, "3" * 24]


def test_a_stored_comment_that_is_not_a_mapping_fails_the_export():
    """השמטה הייתה מייצרת גיבוי שחסרה בו תגובה, ומדווח כהצלחה."""
    import pytest

    with pytest.raises(TypeError):
        nt.thread_backup_record({"_id": "1" * 24, "status": "open", "comments": [_comment("א"), "not a comment"]})


def test_the_mark_goes_out_with_the_comment_and_the_last_mark_is_computed_on_restore():
    """"עצר ומחכה לך": הסימון יוצא לגיבוי עם התגובה (``_BACKUP_COMMENT_FIELDS``), ובשחזור חוזר איתה — והשדה הנגזר על
    השרשור (``last_blocks_on_user``) מחושב מהתגובה האחרונה, ולא נלקח מהגיבוי, כמו כל שדה נגזר. תגובה בלי סימון — בלי
    השדה, וגם ``False`` מפורש הוא "לא סומנה"."""
    agent = nt.agent_author(client="claude-code", working_on="הגיבוי")
    marked = _comment("עצרתי: א או ב?", author=agent, blocks_on_user=True)
    exported = nt.thread_backup_record({"_id": "1" * 24, "status": "open", "created_at": NOW,
                                        "comments": [_comment("שאלה"), marked]})
    assert [c.get("blocks_on_user") for c in exported["comments"]] == [None, True]

    coll, result = _restore(json.loads(json.dumps(exported, default=str)),
                            _record(_comment("שאלה", blocks_on_user=False), _comment("ב", author=agent,
                                    blocks_on_user=True), _comment("ממשיך", author=agent), last_blocks_on_user=True))
    assert result["refused"] == [], result
    first, second = coll.docs
    assert first["comments"][1][nt.BLOCKS_ON_USER_FIELD] is True and nt.blocked_on_user(first)
    assert first[nt.LAST_BLOCKS_ON_USER_FIELD] is True
    # בגיבוי הערוך השדה הנגזר אומר ``True``, אבל התגובה האחרונה אינה מסומנת — מה שנכתב הוא מה שהתגובות אומרות.
    assert second[nt.LAST_BLOCKS_ON_USER_FIELD] is False and not nt.blocked_on_user(second)
    assert nt.BLOCKS_ON_USER_FIELD not in second["comments"][0]
    assert [c.get(nt.BLOCKS_ON_USER_FIELD) for c in second["comments"]] == [None, True, None]


def test_a_mark_that_the_writers_would_never_store_refuses_the_thread():
    """סימון שהכתיבה הרגילה אוסרת — על תגובה של המשתמש — או ערך שאינו בוליאני, הם רשומה ערוכה או פגומה: השרשור כולו
    נדחה, כמו בכל ערך שנמצא ואינו תקין, ולא נשמר עם מצב שהכותבים לא היו כותבים."""
    agent = nt.agent_author(client="claude-code", working_on="הגיבוי")
    coll, result = _restore(_record(_comment("שלי", blocks_on_user=True)),
                            _record(_comment("של סוכן", author=agent, blocks_on_user="true")))
    assert coll.docs == [] and result["refused"] == ["invalid_comment", "invalid_comment"], result
