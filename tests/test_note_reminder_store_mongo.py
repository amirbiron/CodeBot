"""הכתיבה והביטול של תזכורת (``note_reminder_store.py``) מול מונגו אמיתי.

**למה מונגו אמיתי ולא דמה:** החוזה כאן הוא התנהגות של המסד — ``find_one_and_update`` עם ``upsert``
ו-``ReturnDocument.BEFORE`` (מה חוזר כשנוצר מסמך), מיון לפי ``ack_at`` שבו ``null`` קודם לתאריך,
חיתוך המיקרו-שניות של BSON, ו-``{"ack_at": None}`` שתופס גם שדה חסר. דמה שנכתבה ביד הייתה בודקת את
עצמה (``docs/testing.rst``, "בדיקות מול מונגו אמיתי").

הדילוג — דרך ``_note_threads_harness.mongo_reachable``, כמו שאר הטסטים של הפתקים מול מונגו.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("pymongo")

from bson import ObjectId  # noqa: E402
from pymongo.errors import PyMongoError  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _note_threads_harness import insert_board, insert_file, insert_note, mongo_reachable, temp_database  # noqa: E402

import note_reminder_store as store  # noqa: E402
from note_reminder_state import (  # noqa: E402
    acknowledge_fields,
    active_reminder_filter,
    is_active_reminder,
    occurrence_key,
)

USER = 7

pytestmark = pytest.mark.skipif(not mongo_reachable(), reason="דורש MONGODB_URL עם שרת מונגו נגיש")

NOW = datetime(2026, 12, 4, 10, 0, 0, 123456, tzinfo=timezone.utc)


@pytest.fixture
def db():
    with temp_database("codebot_reminder_store_it_") as database:
        yield database


def _note_doc(db, nid: str) -> dict:
    return db.sticky_notes.find_one({"_id": ObjectId(nid)})


def _arm(db, nid: str, when: datetime, *, now: datetime = NOW, user_id: int = USER, reminders=None, notes=None):
    return store.arm_note_reminder(
        reminders if reminders is not None else db.note_reminders,
        notes if notes is not None else db.sticky_notes,
        user_id=user_id, note=_note_doc(db, nid), remind_at=when, now=now,
    )


def _docs(db) -> list[dict]:
    return list(db.note_reminders.find({}).sort("_id", 1))


# == הכתיבה ======================================================================================


def test_the_first_arming_writes_identity_and_lifecycle_and_replaces_nothing(db):
    board = insert_board(db, USER)
    nid = insert_note(db, USER, board_id=board)
    when = NOW + timedelta(hours=2)

    assert _arm(db, nid, when) == {"ok": True, "replaced": None}

    [doc] = _docs(db)
    assert {k: doc[k] for k in ("user_id", "note_id", "file_id", "board_id")} == {
        "user_id": USER, "note_id": nid, "file_id": "", "board_id": board,
    }
    assert doc["status"] == "pending" and doc["ack_at"] is None and doc["snooze_until"] is None
    assert doc["needs_push"] is True
    # המועד כפי שהמסד מחזיק אותו — מילישניות — ו-``occurrence_key`` מחשב בדיוק אותו.
    assert doc["remind_at"] == occurrence_key(when)
    assert doc["created_at"] == occurrence_key(NOW) and doc["updated_at"] == occurrence_key(NOW)


def test_a_file_note_carries_its_file_id_and_no_board(db):
    file_id = insert_file(db, USER, "a.md")
    nid = insert_note(db, USER, file_id=file_id, file_name="a.md")
    _arm(db, nid, NOW + timedelta(hours=1))
    [doc] = _docs(db)
    assert (doc["file_id"], doc["board_id"]) == (file_id, "")


def test_a_file_id_that_is_null_is_stored_empty_not_as_the_word_none(db):
    """``str(None)`` היה כותב ``"None"`` — מזהה קובץ בשם הזה. ``reminder_identity_fields`` כותב ריק."""
    nid = insert_note(db, USER, board_id=insert_board(db, USER), file_id=None)
    _arm(db, nid, NOW + timedelta(hours=1))
    assert _docs(db)[0]["file_id"] == ""


def test_rearming_an_active_reminder_reports_it_and_keeps_one_document(db):
    nid = insert_note(db, USER, board_id=insert_board(db, USER))
    first, second = NOW + timedelta(hours=1), NOW + timedelta(days=1)
    _arm(db, nid, first)

    result = _arm(db, nid, second, now=NOW + timedelta(minutes=5))

    assert result["ok"] is True
    assert result["replaced"]["remind_at"] == occurrence_key(first)
    [doc] = _docs(db)
    assert doc["remind_at"] == occurrence_key(second)
    assert doc["created_at"] == occurrence_key(NOW), "קביעה מחדש אינה יצירה"


def test_rearming_a_due_reminder_that_was_never_acknowledged_reports_it(db):
    """"הוחלף" כולל תזכורת שמועדה עבר ועוד לא אושרה — היא עדיין בפעמון."""
    nid = insert_note(db, USER, board_id=insert_board(db, USER))
    _arm(db, nid, NOW - timedelta(minutes=30), now=NOW - timedelta(hours=1))

    result = _arm(db, nid, NOW + timedelta(hours=1))
    assert result["replaced"]["remind_at"] == occurrence_key(NOW - timedelta(minutes=30))


def test_rearming_after_the_user_acknowledged_reports_nothing_and_arms_again(db):
    nid = insert_note(db, USER, board_id=insert_board(db, USER))
    _arm(db, nid, NOW + timedelta(hours=1))
    db.note_reminders.update_one({"note_id": nid}, {"$set": acknowledge_fields(NOW + timedelta(hours=2))})

    result = _arm(db, nid, NOW + timedelta(days=1), now=NOW + timedelta(hours=3))

    assert result == {"ok": True, "replaced": None}
    [doc] = _docs(db)
    assert doc["status"] == "pending" and doc["ack_at"] is None and doc["needs_push"] is True


def test_with_a_duplicate_the_active_one_is_rearmed_not_an_arbitrary_one(db):
    """ל-``user_note_idx`` אין ``unique``. המסמך שאושר נוצר ראשון, ולכן בסדר הטבעי הוא היה נפגע; המיון
    (``ack_at`` ואז ``remind_at``) פוגע בפעיל — שהוא גם מה שהוחלף."""
    nid = insert_note(db, USER, board_id=insert_board(db, USER))
    acked = db.note_reminders.insert_one({
        "user_id": USER, "note_id": nid, "status": "acked", "ack_at": NOW - timedelta(days=2),
        "remind_at": NOW - timedelta(days=3)}).inserted_id
    active = db.note_reminders.insert_one({
        "user_id": USER, "note_id": nid, "status": "snoozed", "ack_at": None,
        "remind_at": NOW + timedelta(hours=4)}).inserted_id

    result = _arm(db, nid, NOW + timedelta(days=1))

    assert result["replaced"]["remind_at"] == occurrence_key(NOW + timedelta(hours=4))
    assert db.note_reminders.find_one({"_id": active})["remind_at"] == occurrence_key(NOW + timedelta(days=1))
    assert db.note_reminders.find_one({"_id": acked})["status"] == "acked", "הקביעה אינה נוגעת בכפול"


def test_the_read_answers_the_active_reminder_that_the_next_arming_replaces(db):
    """``active_note_reminder`` — המסמך הפעיל שיירה ראשון, באותו מיון של הקביעה (``_REPRESENTATIVE_SORT``): מסמך שאושר
    אינו פעיל גם כשהוא הוותיק, ובין שני פעילים — המוקדם, גם כשהוא נוצר אחרון (בסדר הטבעי היה חוזר המאוחר). והקביעה
    הבאה מחליפה בדיוק את המסמך שהקריאה הציגה — אחרת ⏰ בתפריט היה מציג מועד שקביעה לא נוגעת בו."""
    nid = insert_note(db, USER, board_id=insert_board(db, USER))
    db.note_reminders.insert_one({
        "user_id": USER, "note_id": nid, "status": "acked", "ack_at": NOW - timedelta(days=2),
        "remind_at": NOW - timedelta(days=3)})
    later = db.note_reminders.insert_one({
        "user_id": USER, "note_id": nid, "status": "pending", "ack_at": None,
        "remind_at": NOW + timedelta(days=2)}).inserted_id
    sooner = db.note_reminders.insert_one({
        "user_id": USER, "note_id": nid, "status": "snoozed", "ack_at": None,
        "remind_at": NOW + timedelta(hours=4), "snooze_until": NOW + timedelta(hours=4)}).inserted_id

    shown = store.active_note_reminder(db.note_reminders, user_id=USER, note_doc_id=ObjectId(nid))

    assert shown["_id"] == sooner
    assert set(shown) == {"_id", "status", "remind_at", "snooze_until"}, "ההיטלה — בלי שדות הזהות"
    _arm(db, nid, NOW + timedelta(days=5))
    assert db.note_reminders.find_one({"_id": sooner})["remind_at"] == occurrence_key(NOW + timedelta(days=5))
    assert db.note_reminders.find_one({"_id": later})["remind_at"] == occurrence_key(NOW + timedelta(days=2))


def test_the_read_is_none_without_an_active_reminder_and_never_another_users(db):
    nid = insert_note(db, USER, board_id=insert_board(db, USER))
    db.note_reminders.insert_one({
        "user_id": 99, "note_id": nid, "status": "pending", "ack_at": None, "remind_at": NOW + timedelta(hours=1)})
    db.note_reminders.insert_one({
        "user_id": USER, "note_id": nid, "status": "acked", "ack_at": NOW, "remind_at": NOW - timedelta(hours=1)})

    assert store.active_note_reminder(db.note_reminders, user_id=USER, note_doc_id=ObjectId(nid)) is None


def test_another_users_reminder_on_the_same_note_id_is_never_touched(db):
    nid = insert_note(db, USER, board_id=insert_board(db, USER))
    foreign = db.note_reminders.insert_one({
        "user_id": 99, "note_id": nid, "status": "pending", "ack_at": None,
        "remind_at": NOW + timedelta(hours=1)}).inserted_id

    assert _arm(db, nid, NOW + timedelta(days=1))["replaced"] is None
    assert db.note_reminders.find_one({"_id": foreign})["remind_at"] == occurrence_key(NOW + timedelta(hours=1))
    assert store.cancel_note_reminder(db.note_reminders, user_id=USER, note_doc_id=ObjectId(nid))["cancelled"]
    assert db.note_reminders.find_one({"_id": foreign}) is not None


def test_two_concurrent_armings_never_both_report_the_same_replaced_reminder(db):
    """"מה הוחלף נקרא בפעולת הכתיבה עצמה" — במקביל, לא ברצף (``testing.md`` §3). שתי קביעות על פתק
    שיש לו תזכורת A: אחת מדווחת על A, והשנייה על מה שהראשונה כתבה. קריאה נפרדת לפני הכתיבה הייתה
    נותנת לשתיהן את A."""
    nid = insert_note(db, USER, board_id=insert_board(db, USER))
    a = NOW + timedelta(hours=1)
    for round_ in range(10):
        db.note_reminders.delete_many({})
        _arm(db, nid, a)
        times = [NOW + timedelta(days=1, minutes=round_), NOW + timedelta(days=2, minutes=round_)]
        barrier = threading.Barrier(2)
        results: list = [None, None]

        def worker(i: int) -> None:
            barrier.wait()
            results[i] = _arm(db, nid, times[i])

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        replaced = sorted(r["replaced"]["remind_at"] for r in results)
        assert occurrence_key(a) in replaced, results
        assert len(set(replaced)) == 2, f"שתי קביעות דיווחו על אותה תזכורת: {results}"
        assert set(replaced) - {occurrence_key(a)} <= {occurrence_key(t) for t in times}


# == מחיקה באמצע ==================================================================================


class _Reminders:
    """האוסף האמיתי, עם רגע אחד שמוזרק לתוך הכתיבה — דטרמיניסטי, בלי ``sleep``."""

    def __init__(self, coll, *, before_write=None, after_write=None, delete_many=None):
        self._coll, self._before, self._after, self._delete_many = coll, before_write, after_write, delete_many

    def find_one_and_update(self, *args, **kwargs):
        if self._before:
            self._before()
        out = self._coll.find_one_and_update(*args, **kwargs)
        if self._after:
            self._after()
        return out

    def delete_many(self, *args, **kwargs):
        if self._delete_many:
            return self._delete_many(*args, **kwargs)
        return self._coll.delete_many(*args, **kwargs)


def _delete_note_like_the_webapp(db, nid: str) -> None:
    """מה ש-``delete_note`` עושה: הפתק קודם, ואחריו התזכורות שלו."""
    assert db.sticky_notes.delete_one({"_id": ObjectId(nid), "user_id": USER}).deleted_count == 1
    store.delete_note_reminders(db.note_reminders, user_id=USER, note_doc_id=ObjectId(nid))


@pytest.mark.parametrize("when", ["before_write", "after_write"])
def test_a_note_deleted_around_the_write_leaves_no_reminder(db, when):
    """``delete_note`` רץ בין הבדיקה של הקורא לכתיבה (הניקוי שלו לא מוצא כלום), או בין הכתיבה לבדיקה
    החוזרת: בשני הסדרים לא נשארת תזכורת, והתשובה ``not_found``."""
    nid = insert_note(db, USER, board_id=insert_board(db, USER))
    note = _note_doc(db, nid)
    hook = {when: lambda: _delete_note_like_the_webapp(db, nid)}
    result = store.arm_note_reminder(
        _Reminders(db.note_reminders, **hook), db.sticky_notes,
        user_id=USER, note=note, remind_at=NOW + timedelta(hours=1), now=NOW,
    )
    assert result == {"ok": False, "error": "not_found"}
    assert _docs(db) == []


def test_a_recheck_that_failed_keeps_the_reminder_and_leaves_a_trace(db, caplog):
    nid = insert_note(db, USER, board_id=insert_board(db, USER))

    class _Down:
        def find_one(self, *_a, **_k):
            raise PyMongoError("primary unavailable")

    class _Notes:
        def with_options(self, **_k):
            return _Down()

    with caplog.at_level(logging.WARNING, logger=store.logger.name):
        result = _arm(db, nid, NOW + timedelta(hours=1), notes=_Notes())
    assert result == {"ok": True, "replaced": None}
    assert len(_docs(db)) == 1
    assert any("could not recheck note" in r.getMessage() and r.exc_info for r in caplog.records)


def test_an_orphan_that_could_not_be_removed_is_an_error_not_an_answer(db):
    nid = insert_note(db, USER, board_id=insert_board(db, USER))

    def _cannot_delete(*_a, **_k):
        raise PyMongoError("reminders unavailable")

    reminders = _Reminders(db.note_reminders, after_write=lambda: db.sticky_notes.delete_one({"_id": ObjectId(nid)}),
                           delete_many=_cannot_delete)
    with pytest.raises(store.ReminderOrphanCleanupFailed) as caught:
        _arm(db, nid, NOW + timedelta(hours=1), reminders=reminders)
    assert isinstance(caught.value.__cause__, PyMongoError)


def test_a_write_that_failed_raises_with_the_database_error_as_its_cause(db):
    nid = insert_note(db, USER, board_id=insert_board(db, USER))

    class _Failing:
        def find_one_and_update(self, *_a, **_k):
            raise PyMongoError("mongo is down at db.internal:27017")

    with pytest.raises(store.ReminderWriteFailed) as caught:
        _arm(db, nid, NOW + timedelta(hours=1), reminders=_Failing())
    assert "db.internal" not in str(caught.value), "ההודעה יכולה להגיע לסוכן — בלי פרטי המסד"
    assert isinstance(caught.value.__cause__, PyMongoError)


# == הביטול ======================================================================================


def test_cancel_reports_the_active_reminder_and_removes_every_document(db):
    nid = insert_note(db, USER, board_id=insert_board(db, USER))
    _arm(db, nid, NOW + timedelta(hours=5))
    db.note_reminders.insert_one({"user_id": USER, "note_id": nid, "status": "pending", "ack_at": None,
                                  "remind_at": NOW + timedelta(hours=2)})  # כפול שיירה ראשון

    result = store.cancel_note_reminder(db.note_reminders, user_id=USER, note_doc_id=ObjectId(nid))

    assert result["ok"] is True
    assert result["cancelled"]["remind_at"] == occurrence_key(NOW + timedelta(hours=2))
    assert _docs(db) == []


def test_cancel_without_a_reminder_answers_null(db):
    nid = insert_note(db, USER, board_id=insert_board(db, USER))
    assert store.cancel_note_reminder(db.note_reminders, user_id=USER, note_doc_id=ObjectId(nid)) == {
        "ok": True, "cancelled": None}


def test_cancel_of_an_acknowledged_reminder_removes_it_and_answers_null(db):
    nid = insert_note(db, USER, board_id=insert_board(db, USER))
    _arm(db, nid, NOW + timedelta(hours=1))
    db.note_reminders.update_one({"note_id": nid}, {"$set": acknowledge_fields(NOW + timedelta(hours=2))})
    assert store.cancel_note_reminder(db.note_reminders, user_id=USER, note_doc_id=ObjectId(nid))["cancelled"] is None
    assert _docs(db) == []


# == קביעה וביטול יחד על אותו פתק ===================================================================
#
# החוזה, בפתק שיש לו מסמך אחד או אין לו (המצב הרגיל): ביטול וקביעה שרצים יחד נגמרים באחת משתי התוצאות
# של הרצה טורית — "קביעה ואז ביטול" או "ביטול ואז קביעה". התוצאה היא שלישייה: מה שהקביעה דיווחה
# שהחליפה, מה שהביטול דיווח שביטל, ואילו תזכורות נשארו. שתי התוצאות הטוריות **נמדדות** בהרצה טורית
# אמיתית על אותו מצב התחלתי, ולא נכתבות ביד. כשכבר יש כפול, הסדר הטורי אינו מובטח (ה-docstring של
# ``cancel_note_reminder``), ומה שכן מובטח שם — מסמך שנוצר באמצע הביטול נשאר — נבדק בטסט האחרון בפרק.

ARM_AT = NOW + timedelta(days=3)
OLD_AT = NOW + timedelta(hours=6)


def _outcome(db, armed, cancelled) -> tuple:
    def at(doc):
        return None if doc is None else doc["remind_at"]

    left = sorted(doc["remind_at"] for doc in db.note_reminders.find({}, {"remind_at": 1}))
    return (at(armed["replaced"]), at(cancelled["cancelled"]), tuple(left))


def _start(db, *, with_reminder: bool) -> str:
    db.note_reminders.delete_many({})
    db.sticky_notes.delete_many({})
    nid = insert_note(db, USER, board_id=insert_board(db, USER))
    if with_reminder:
        _arm(db, nid, OLD_AT)
    return nid


def _cancel(db, nid, reminders=None):
    return store.cancel_note_reminder(reminders if reminders is not None else db.note_reminders,
                                      user_id=USER, note_doc_id=ObjectId(nid))


def _serial_outcomes(db, *, with_reminder: bool) -> set:
    nid = _start(db, with_reminder=with_reminder)
    armed = _arm(db, nid, ARM_AT)
    arm_then_cancel = _outcome(db, armed, _cancel(db, nid))
    nid = _start(db, with_reminder=with_reminder)
    cancelled = _cancel(db, nid)
    cancel_then_arm = _outcome(db, _arm(db, nid, ARM_AT), cancelled)
    assert arm_then_cancel != cancel_then_arm, "שני הסדרים חייבים להיבדל, אחרת הטסט אינו מבחין"
    return {arm_then_cancel, cancel_then_arm}


class _CancelWithArmInside:
    """האוסף האמיתי, וקביעה שרצה **בתוך** הביטול, פעם אחת, ברגע שנבחר: אחרי שהביטול קרא את המסמכים
    (``after="snapshot"``), או אחרי המחיקה הראשונה שלו (``after="first_delete"``). דטרמיניסטי, בלי
    ``sleep``. ``find_one_and_delete`` נעטף גם בקוד שאינו קורא ל-``find`` — הקוד שלפני התיקון."""

    def __init__(self, coll, *, after: str, arm):
        self._coll, self._after, self._arm, self.armed = coll, after, arm, None

    def _fire(self, moment: str) -> None:
        if moment == self._after and self.armed is None:
            self.armed = self._arm()

    def find(self, *args, **kwargs):
        outer, cursor = self, self._coll.find(*args, **kwargs)

        class _Snapshot:
            def sort(self, spec):
                docs = list(cursor.sort(spec))  # השאילתה רצה כאן, ולא ב-``find``
                outer._fire("snapshot")
                return docs

        return _Snapshot()

    def find_one_and_delete(self, *args, **kwargs):
        out = self._coll.find_one_and_delete(*args, **kwargs)
        self._fire("first_delete")
        return out

    def delete_many(self, *args, **kwargs):
        return self._coll.delete_many(*args, **kwargs)


@pytest.mark.parametrize("with_reminder", [True, False], ids=["one-reminder", "no-reminder"])
@pytest.mark.parametrize("after", ["snapshot", "first_delete"])
def test_without_a_duplicate_an_arming_inside_a_cancel_ends_like_a_serial_order(db, after, with_reminder):
    """הקביעה רצה בכל אחת מנקודות השזירה של הביטול. עד התיקון, קביעה אחרי המחיקה הראשונה יצרה מסמך
    חדש, ו-``delete_many`` של הביטול מחק אותו: הקובע קיבל "נקבעה", והתזכורת לא נשארה."""
    expected = _serial_outcomes(db, with_reminder=with_reminder)
    nid = _start(db, with_reminder=with_reminder)
    wrapped = _CancelWithArmInside(db.note_reminders, after=after, arm=lambda: _arm(db, nid, ARM_AT))
    cancelled = _cancel(db, nid, reminders=wrapped)
    if wrapped.armed is None:  # בלי מסמכים אין מחיקה — הקביעה רצה אחרי הביטול
        wrapped.armed = _arm(db, nid, ARM_AT)
    assert _outcome(db, wrapped.armed, cancelled) in expected


@pytest.mark.parametrize("with_reminder", [True, False], ids=["one-reminder", "no-reminder"])
def test_without_a_duplicate_a_cancel_and_an_arming_in_parallel_end_like_a_serial_order(db, with_reminder):
    """אותו חוזה, בחוטים אמיתיים שמתחילים יחד (``testing.md`` §3), בכמה סבבים."""
    expected = _serial_outcomes(db, with_reminder=with_reminder)
    seen = set()
    for _round in range(25):
        nid = _start(db, with_reminder=with_reminder)
        barrier = threading.Barrier(2)
        results: dict = {}

        def arm() -> None:
            barrier.wait()
            results["armed"] = _arm(db, nid, ARM_AT)

        def cancel() -> None:
            barrier.wait()
            results["cancelled"] = _cancel(db, nid)

        threads = [threading.Thread(target=arm), threading.Thread(target=cancel)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        outcome = _outcome(db, results["armed"], results["cancelled"])
        assert outcome in expected, (outcome, expected)
        seen.add(outcome)
    assert seen  # כמה סדרים נראו בפועל תלוי בתזמון; החוזה הוא שאין תוצאה שלישית


def test_with_a_duplicate_a_reminder_created_during_the_cancel_survives_it(db):
    """כשכבר יש כפול, הסדר הטורי אינו מובטח — אבל זה כן: מסמך שנוצר אחרי שהביטול התחיל אינו נמחק בו.
    המסמך נוצר מיד אחרי המחיקה הראשונה (כמו כותב מקביל), כשהכפול עוד במסד. עד התיקון, ``delete_many``
    על התחום של הפתק מחק גם אותו. שני המסמכים שהיו לפני הביטול נמחקים."""
    nid = _start(db, with_reminder=True)
    db.note_reminders.insert_one({"user_id": USER, "note_id": nid, "status": "pending", "ack_at": None,
                                  "remind_at": OLD_AT + timedelta(hours=1)})  # הכפול
    before = {doc["_id"] for doc in db.note_reminders.find({}, {"_id": 1})}
    created: list = []

    def create_one():
        created.append(db.note_reminders.insert_one({
            "user_id": USER, "note_id": nid, "status": "pending", "ack_at": None,
            "remind_at": ARM_AT}).inserted_id)
        return {"replaced": None}

    _cancel(db, nid, reminders=_CancelWithArmInside(db.note_reminders, after="first_delete", arm=create_one))

    left = {doc["_id"] for doc in db.note_reminders.find({}, {"_id": 1})}
    assert len(before) == 2 and created
    assert left == set(created), "נמחק מסמך שנוצר אחרי שהביטול התחיל, או שנשאר מסמך שהיה לפניו"


# == "פעילה" — שני התנאים מסכימים ===============================================================


def test_the_in_memory_condition_agrees_with_the_query_on_every_shape(db):
    """``is_active_reminder`` הוא העותק של ``active_reminder_filter`` לזיכרון; כאן הם נבדקים זה מול זה,
    על המסד, על כל צירוף של ``status`` ו-``ack_at`` — כולל שדה חסר, שבמונגו ``None`` תופס."""
    statuses = ["pending", "snoozed", "acked", "other", None, "<missing>"]
    acks = [None, NOW, "<missing>"]
    for status in statuses:
        for ack in acks:
            doc: dict = {"user_id": USER, "note_id": str(ObjectId())}
            if status != "<missing>":
                doc["status"] = status
            if ack != "<missing>":
                doc["ack_at"] = ack
            oid = db.note_reminders.insert_one(doc).inserted_id
            stored = db.note_reminders.find_one({"_id": oid})
            matched = db.note_reminders.count_documents({"_id": oid, **active_reminder_filter()}) == 1
            assert is_active_reminder(stored) is matched, (status, ack)
    assert is_active_reminder(None) is False


# == האינדקס ======================================================================================


class _Dbm:
    """``DatabaseManager`` מינימלי מעל מסד הבדיקה — ``safe_create_index`` האמיתי."""

    def __init__(self, db):
        self.db = db

    def safe_create_index(self, *args, **kwargs):
        from database.manager import DatabaseManager

        return DatabaseManager.safe_create_index(self, *args, **kwargs)


def test_the_declared_index_exists_and_the_scope_query_uses_it(db):
    from database.manager import DatabaseManager

    dbm = _Dbm(db)
    assert DatabaseManager._create_note_reminders_indexes(dbm, dbm.safe_create_index) == {
        store.NOTE_REMINDERS_BY_NOTE_INDEX: True}
    nid = insert_note(db, USER, board_id=insert_board(db, USER))
    _arm(db, nid, NOW + timedelta(hours=1))
    plan = str(db.note_reminders.find(store.reminder_scope(USER, nid)).explain()["queryPlanner"]["winningPlan"])
    assert "COLLSCAN" not in plan and store.NOTE_REMINDERS_BY_NOTE_INDEX in plan, plan


def test_declaring_it_again_over_the_webapps_existing_index_is_a_no_op(db):
    """הוובאפ בנה את האינדקס בשם הזה במשך שנים (``IndexModel`` בלי ``background``). ההצהרה החדשה פוגשת
    אותו ואינה נכשלת ואינה יוצרת שני — אחרת מסד הייצור היה נשאר עם הכשל בכל עלייה."""
    from database.manager import DatabaseManager

    db.note_reminders.create_index([("user_id", 1), ("note_id", 1)], name=store.NOTE_REMINDERS_BY_NOTE_INDEX)
    dbm = _Dbm(db)
    assert DatabaseManager._create_note_reminders_indexes(dbm, dbm.safe_create_index) == {
        store.NOTE_REMINDERS_BY_NOTE_INDEX: True}
    names = [ix["name"] for ix in db.note_reminders.list_indexes()]
    assert names.count(store.NOTE_REMINDERS_BY_NOTE_INDEX) == 1 and len(names) == 2, names
