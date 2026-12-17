"""``note_threads`` מול **מונגו אמיתי** — מה שסטאב אינו יכול לבדוק.

האטומיות, התקרות שבפילטר תחת כתיבות מקבילות, הבידוד בין משתמשים, ``$slice`` במסד,
ובחירת האינדקס — כולם התנהגות של המסד ולא של הקוד. סטאב שמחזיר את מה שכתבנו אליו היה
מאשר כל אחד מהם גם כשהוא שבור.

מתי הן רצות: כש-``MONGODB_URL`` מוגדר והשרת נענה — אותו כלל של
``tests/test_note_boards_mongo.py`` (ראו שם למה ב-CI של ה-PR הן מדלגות ואחרי מיזוג רצות).
**מדלגים רק על "אין שרת"** (``ServerSelectionTimeoutError``, ``ConnectionFailure``): שגיאת
תצורה או אימות היא כשל, לא דילוג.

**בטיחות מחיקה:** כל טסט עובד על מסד עם שם ייחודי בתחילית ``codebot_threads_it_``, וה-
teardown מוחק רק מסד שמתחיל בה.
"""

from __future__ import annotations

import ast
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

pytest.importorskip("pymongo")

from bson import ObjectId  # noqa: E402

# ``tests`` אינו חבילה — ראה את ה-docstring של ``tests/conftest.py``.
from _note_threads_harness import mongo_reachable, temp_database  # noqa: E402

import note_threads as nt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
USER, OTHER = 7, 99

pytestmark = pytest.mark.skipif(not mongo_reachable(), reason="דורש MONGODB_URL עם שרת מונגו נגיש")


@pytest.fixture
def db():
    """מסד חד-פעמי, ``tz_aware=True`` כמו בייצור (``database/manager.py``)."""
    with temp_database("codebot_threads_it_") as database:
        yield database


@pytest.fixture
def coll(db):
    return db[nt.NOTE_THREADS_COLLECTION]


def _note() -> str:
    return str(ObjectId())


def _agent(working_on: str = "אפיון שרשורי תגובות", client: str = "claude-code") -> dict:
    return nt.agent_author(client=client, working_on=working_on)


def _create(coll, note_id: str, *, user_id: int = USER, author=None, body: str = "פתיחה") -> str:
    res = nt.create_thread(coll, user_id=user_id, note_id=note_id, author=author or _agent(), body=body)
    assert res["ok"] is True, res
    return res["thread_id"]


def _doc(coll, thread_id: str) -> dict:
    return coll.find_one({"_id": ObjectId(thread_id)})


# -- יצירה ------------------------------------------------------------------------


def test_a_new_thread_is_stored_open_with_its_first_comment_and_read_back(coll):
    note = _note()
    res = nt.create_thread(coll, user_id=USER, note_id=note, author=_agent(), body="גוף  \r\n&amp;")

    assert res["ok"] is True and res["action"] == "created"
    stored = _doc(coll, res["thread_id"])
    # התשובה היא הקריאה החוזרת — אותו מסמך שבמסד.
    assert res["thread"] == stored
    assert stored["user_id"] == USER and stored["note_id"] == note
    assert stored["status"] == "open" and stored["resolved_by"] is None and stored["resolved_at"] is None
    assert stored["last_author_kind"] == "agent"
    assert stored["comment_count"] == 1
    assert stored["body_bytes"] == nt.body_wire_bytes("גוף  \r\n&amp;")
    (comment,) = stored["comments"]
    assert comment["body"] == "גוף  \r\n&amp;"  # בדיוק כפי שנשלח
    assert comment["author"] == {"kind": "agent", "client": "claude-code", "working_on": "אפיון שרשורי תגובות"}
    assert comment["id"] == res["comment_id"]
    assert stored["created_at"] == stored["last_at"] == comment["created_at"]
    assert stored["created_at"].tzinfo is not None
    assert nt.stored_comment(res) == comment


def test_an_invalid_body_writes_nothing(coll):
    note = _note()
    for body in ("", "  \n", "x" * (nt.MAX_COMMENT_CHARS + 1), None):
        res = nt.create_thread(coll, user_id=USER, note_id=note, author=_agent(), body=body)
        assert res["ok"] is False, body
    assert coll.count_documents({}) == 0


# -- תשובה, פתיחה מחדש, סגירה ------------------------------------------------------------


def test_answering_a_resolved_thread_reopens_it_and_records_the_author_in_one_write(coll):
    """**האטומיות של הפתיחה מחדש — נבדקת במבנה, לא בהסתברות.**

    האפיון: "תגובה חדשה היא ``$push`` אחד שמעדכן באותה פעולה אטומית גם את
    ``last_author_kind``, את ``last_at`` ואת הסטטוס". מרוץ שהיה חושף מצב ביניים אינו
    משתחזר בוודאות, ולכן הטסט עוטף את האוסף האמיתי ורושם **כל כתיבה**: התשובה חייבת להיות
    כתיבה אחת שנושאת את התגובה, את הכותב האחרון ואת הסטטוס יחד. מימוש בשתי כתיבות (דחיפה
    ואחריה עדכון סטטוס) נופל כאן — זו המוטציה שהטסט נבנה עליה.
    """
    note = _note()
    tid = _create(coll, note, author=_agent())
    assert nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent())["ok"]

    writes = []

    class _Recording:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            attr = getattr(self._inner, name)
            if name in ("update_one", "update_many", "find_one_and_update", "replace_one",
                        "insert_one", "find_one_and_replace", "bulk_write"):
                def recorded(*args, **kwargs):
                    writes.append((name, args, kwargs))
                    return attr(*args, **kwargs)
                return recorded
            return attr

    res = nt.add_comment(_Recording(coll), user_id=USER, note_id=note, thread_id=tid,
                         author=nt.user_author(), body="עדיין לא עובד")

    assert res["ok"] is True and res["action"] == "replied"
    assert [w[0] for w in writes] == ["find_one_and_update"]
    update = writes[0][1][1]
    assert update["$push"]["comments"]["body"] == "עדיין לא עובד"
    assert update["$set"]["status"] == "open"
    assert update["$set"]["resolved_by"] is None and update["$set"]["resolved_at"] is None
    assert update["$set"]["last_author_kind"] == "user"
    stored = _doc(coll, tid)
    assert (stored["status"], stored["last_author_kind"], stored["resolved_by"]) == ("open", "user", None)
    assert stored["last_at"] == stored["comments"][-1]["created_at"]


def test_answering_without_reopening_keeps_it_resolved_but_moves_the_last_author(coll):
    note = _note()
    tid = _create(coll, note)
    nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent(), body="סיכום")
    before = _doc(coll, tid)

    res = nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=nt.user_author(),
                         body="תודה", reopen=False)

    stored = _doc(coll, tid)
    assert res["ok"] is True
    assert stored["status"] == "resolved" and stored["resolved_by"] == before["resolved_by"]
    assert stored["last_author_kind"] == "user" and stored["comment_count"] == 3


def test_resolving_records_who_and_when_and_a_summary_in_the_same_write(coll):
    note = _note()
    tid = _create(coll, note)
    who = _agent(working_on="סגירת שרשור", client="Gemini")

    res = nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid, author=who, body="נפתר ב-PR 28")

    stored = _doc(coll, tid)
    assert res["ok"] is True and res["action"] == "resolved"
    assert stored["status"] == "resolved"
    assert stored["resolved_by"] == {"kind": "agent", "client": "Gemini", "working_on": "סגירת שרשור"}
    assert stored["resolved_at"] == stored["last_at"] == stored["comments"][-1]["created_at"]
    assert stored["comments"][-1]["body"] == "נפתר ב-PR 28" and stored["comment_count"] == 2
    assert nt.stored_comment(res)["body"] == "נפתר ב-PR 28"


def test_resolving_a_resolved_thread_writes_nothing_not_even_the_summary(coll):
    note = _note()
    tid = _create(coll, note)
    nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent())
    before = _doc(coll, tid)

    res = nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent(), body="שוב")

    assert res == {"ok": False, "error": "already_resolved"}
    assert _doc(coll, tid) == before


def test_resolving_without_a_summary_leaves_the_last_author_alone(coll):
    note = _note()
    tid = _create(coll, note, author=nt.user_author())

    nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent())

    stored = _doc(coll, tid)
    assert stored["last_author_kind"] == "user" and stored["comment_count"] == 1


def test_reopen_only_opens_a_resolved_thread_and_adds_no_comment(coll):
    note = _note()
    tid = _create(coll, note)
    assert nt.reopen_thread(coll, user_id=USER, note_id=note, thread_id=tid) == {"ok": False, "error": "not_resolved"}
    nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent())

    res = nt.reopen_thread(coll, user_id=USER, note_id=note, thread_id=tid)

    stored = _doc(coll, tid)
    assert res["ok"] is True and res["action"] == "reopened"
    assert (stored["status"], stored["resolved_by"], stored["resolved_at"]) == ("open", None, None)
    assert stored["comment_count"] == 1


# -- תקרות -------------------------------------------------------------------------


def test_a_full_thread_refuses_and_writes_nothing(coll):
    note = _note()
    tid = _create(coll, note)
    for i in range(nt.MAX_COMMENTS_PER_THREAD - 1):
        assert nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent(), body=f"#{i}")["ok"]
    before = _doc(coll, tid)

    res = nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent(), body="עוד אחת")

    assert res == {"ok": False, "error": "thread_full", "max": nt.MAX_COMMENTS_PER_THREAD}
    assert _doc(coll, tid) == before and len(before["comments"]) == nt.MAX_COMMENTS_PER_THREAD
    # וגם סגירה עם סיכום — היא תגובה, ולכן בתקרה; סגירה בלי סיכום עדיין אפשרית.
    assert nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent(),
                             body="סיכום")["error"] == "thread_full"
    assert nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent())["ok"] is True


def test_a_thread_past_its_byte_budget_refuses_and_writes_nothing(coll):
    note = _note()
    big = "\x01" * nt.MAX_COMMENT_CHARS  # שישה בתים לתו ב-JSON
    tid = _create(coll, note, body=big)
    while True:
        res = nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent(), body=big)
        if not res["ok"]:
            break
    stored = _doc(coll, tid)
    assert res == {"ok": False, "error": "thread_too_long", "max_bytes": nt.MAX_THREAD_BODY_BYTES}
    assert stored["body_bytes"] == sum(nt.body_wire_bytes(c["body"]) for c in stored["comments"])
    assert stored["body_bytes"] + nt.body_wire_bytes(big) > nt.MAX_THREAD_BODY_BYTES >= stored["body_bytes"]


def test_concurrent_answers_cannot_pass_the_comment_cap_together(coll):
    """**במקביל, לא ברצף** (testing.md §3): 60 תשובות מקבילות לשרשור עם תגובה אחת.

    התקרה יושבת בפילטר, ולכן בדיוק ``MAX - 1`` מצליחות והשאר עונות ``thread_full`` —
    ומה שבמסד עקבי: המונה שווה למספר התגובות. בדיקה-ואז-כתיבה בקוד הייתה עוברת את התקרה.
    """
    note = _note()
    tid = _create(coll, note)
    barrier = threading.Barrier(60)

    def answer(i: int) -> dict:
        barrier.wait()
        return nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent(), body=f"#{i}")

    with ThreadPoolExecutor(max_workers=60) as pool:
        results = list(pool.map(answer, range(60)))

    stored = _doc(coll, tid)
    assert sum(r["ok"] for r in results) == nt.MAX_COMMENTS_PER_THREAD - 1
    assert {r.get("error") for r in results if not r["ok"]} == {"thread_full"}
    assert stored["comment_count"] == len(stored["comments"]) == nt.MAX_COMMENTS_PER_THREAD
    assert stored["body_bytes"] == sum(nt.body_wire_bytes(c["body"]) for c in stored["comments"])
    # הגרסה עלתה פעם אחת לכל כתיבה שהצליחה, ולא לכל ניסיון: היצירה, ועוד MAX - 1 תשובות.
    assert nt.thread_revision(stored) == 1 + sum(r["ok"] for r in results)


def test_concurrent_resolve_and_answer_never_leave_a_half_state(coll):
    """סגירה ותשובה מקבילות, שוב ושוב: בכל רגע ``status`` ו-``resolved_by`` מסכימים."""
    note = _note()
    tid = _create(coll, note)
    for _round in range(15):
        barrier = threading.Barrier(2)

        def resolve():
            barrier.wait()
            return nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent())

        def answer():
            barrier.wait()
            return nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=nt.user_author(), body="?")

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(resolve), pool.submit(answer)]
            for f in futures:
                f.result()
        stored = _doc(coll, tid)
        assert (stored["status"] == "open") == (stored["resolved_by"] is None) == (stored["resolved_at"] is None)


# -- עריכה ומחיקה של תגובה ----------------------------------------------------------------


def _counters_match_the_array(doc: dict) -> None:
    """השדות הנגזרים מהתגובות שווים למה שבמערך — מה ששום כתיבה אינה רשאית לשבש."""
    comments = doc["comments"]
    assert doc["comment_count"] == len(comments)
    assert doc.get("deleted_count", 0) == sum(1 for c in comments if nt.is_deleted_comment(c))
    assert doc["body_bytes"] == sum(nt.body_wire_bytes(c["body"]) for c in comments if not nt.is_deleted_comment(c))
    last = comments[-1]
    assert doc["last_at"] == last["created_at"]
    assert doc["last_author_kind"] == (None if nt.is_deleted_comment(last) else last["author"]["kind"])


def _three(coll, note: str) -> tuple[str, list[str]]:
    """שרשור: משתמש, סוכן, משתמש — בזמנים שונים, כדי ש"האחרון" יהיה חד-משמעי."""
    from datetime import datetime, timedelta, timezone

    t0 = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
    res = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="שאלה", now=t0)
    tid = res["thread_id"]
    ids = [res["comment_id"]]
    for minutes, author, body in ((1, _agent(), "תשובה של סוכן"), (2, nt.user_author(), "תודה 🙂")):
        r = nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=author, body=body,
                           now=t0 + timedelta(minutes=minutes))
        assert r["ok"], r
        ids.append(r["comment_id"])
    return tid, ids


def test_editing_replaces_the_body_marks_it_edited_and_is_not_activity(coll):
    """העריכה מחליפה את הגוף ורושמת ``edited_at`` — ו**אינה פעילות**: ``last_at``, ``last_author_kind``
    והסטטוס לא זזים, ו-``created_at`` של התגובה נשאר. התשובה מחזירה את התגובה שנערכה, ולא את האחרונה
    במערך (``$elemMatch`` ולא ``$slice: -1``)."""
    from datetime import datetime, timezone

    note = _note()
    tid, (first, _agent_id, _last) = _three(coll, note)
    before = _doc(coll, tid)
    when = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

    res = nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=first,
                          body="שאלה מנוסחת אחרת, ארוכה יותר", now=when)

    stored = _doc(coll, tid)
    assert res["ok"] is True and res["action"] == "edited"
    edited = stored["comments"][0]
    assert edited["body"] == "שאלה מנוסחת אחרת, ארוכה יותר"
    assert edited["edited_at"] == when and edited["created_at"] == before["comments"][0]["created_at"]
    assert nt.stored_comment(res) == edited, "התשובה היא התגובה שנערכה, כפי שנשמרה"
    for key in ("last_at", "last_author_kind", "status", "resolved_by", "comment_count"):
        assert stored[key] == before[key], key
    assert stored["comments"][1:] == before["comments"][1:]
    _counters_match_the_array(stored)


def test_editing_does_not_move_the_thread_in_the_display_order(coll):
    """שני שרשורים פתוחים: עריכה בזה שהפעילות האחרונה בו ישנה יותר אינה מקדימה אותו."""
    from datetime import datetime, timedelta, timezone

    note = _note()
    t0 = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
    older = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="ישן", now=t0)
    newer = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="חדש",
                             now=t0 + timedelta(minutes=5))
    order = lambda: [str(r["_id"]) for r in nt.display_order(nt.list_threads(coll, user_id=USER, note_id=note))]  # noqa: E731
    assert order() == [newer["thread_id"], older["thread_id"]]

    assert nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=older["thread_id"],
                           comment_id=older["comment_id"], body="ישן, ערוך",
                           now=t0 + timedelta(minutes=30))["ok"]

    assert order() == [newer["thread_id"], older["thread_id"]]


def test_editing_a_resolved_thread_leaves_it_resolved(coll):
    note = _note()
    tid, (first, _a, _b) = _three(coll, note)
    assert nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid, author=nt.user_author())["ok"]

    assert nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=first, body="ערוך")["ok"]

    assert _doc(coll, tid)["status"] == "resolved"


def test_an_agent_comment_cannot_be_edited_and_nothing_is_written(coll):
    """הכלל "עורכים רק תגובה של המשתמש" בפילטר ובסיווג — לא רק בממשק."""
    note = _note()
    tid, (_first, agent_id, _last) = _three(coll, note)
    before = _doc(coll, tid)

    res = nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=agent_id, body="שכתוב")

    assert res == {"ok": False, "error": "comment_not_editable"}
    assert _doc(coll, tid) == before


def test_an_edit_with_the_same_body_writes_nothing_and_is_not_marked_edited(coll):
    note = _note()
    tid, (first, _a, _b) = _three(coll, note)
    before = _doc(coll, tid)

    res = nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=first, body="שאלה")

    assert res["ok"] is True and res["action"] == "unchanged"
    assert _doc(coll, tid) == before and "edited_at" not in before["comments"][0]


def test_an_edit_that_grows_past_the_byte_budget_refuses_but_shrinking_is_always_allowed(coll):
    note = _note()
    big = "\x01" * nt.MAX_COMMENT_CHARS  # שישה בתים לתו ב-JSON
    res = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="קצר")
    tid, short_id = res["thread_id"], res["comment_id"]
    while nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=nt.user_author(), body=big)["ok"]:
        pass
    before = _doc(coll, tid)
    assert before["body_bytes"] + nt.body_wire_bytes(big) > nt.MAX_THREAD_BODY_BYTES

    grown = nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=short_id, body=big)
    assert grown == {"ok": False, "error": "thread_too_long", "max_bytes": nt.MAX_THREAD_BODY_BYTES}
    assert _doc(coll, tid) == before

    big_id = before["comments"][1]["id"]
    assert nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=big_id, body="קוצר")["ok"]
    _counters_match_the_array(_doc(coll, tid))


def test_edit_refuses_a_body_the_new_comment_rules_refuse(coll):
    note = _note()
    tid, (first, _a, _b) = _three(coll, note)
    before = _doc(coll, tid)
    for body, error in (("  \n", "empty_body"), ("x" * (nt.MAX_COMMENT_CHARS + 1), "body_too_long"), (5, "invalid_body")):
        assert nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=first,
                               body=body)["error"] == error
    assert _doc(coll, tid) == before


def test_deleting_one_of_several_removes_it_and_recomputes_from_the_comment_before(coll):
    """מחיקת האחרונה מחשבת מחדש את ``last_author_kind`` ואת ``last_at`` מהתגובה שלפניה — כאן הסוכן,
    ולכן השרשור עובר מ"מחכה לסוכן" ל"מחכה לך". מחיקה באמצע אינה משנה את השניים. ``body_bytes`` מהגוף
    שהיה במסד."""
    note = _note()
    tid, (first, agent_id, last) = _three(coll, note)
    assert [p["note_id"] for p in nt.pending_for_agent(coll, user_id=USER)] == [note]

    res = nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=last)

    stored = _doc(coll, tid)
    assert (res["ok"], res["action"], res["removed"], res["comment_id"], res["deleted_comment_id"]) == (
        True, "comment_deleted", True, None, last)
    assert [c["id"] for c in stored["comments"]] == [first, agent_id]
    assert stored["last_author_kind"] == "agent" and stored["deleted_count"] == 0
    assert nt.awaits_user(stored) and nt.pending_for_agent(coll, user_id=USER) == []
    _counters_match_the_array(stored)

    # של סוכן, באמצע: המשתמש הוא בעל הפתק, ולכן גם זו נמחקת.
    assert nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=agent_id)["removed"] is True
    stored = _doc(coll, tid)
    assert [c["id"] for c in stored["comments"]] == [first] and stored["last_author_kind"] == "user"
    _counters_match_the_array(stored)


def test_deleting_the_only_comment_leaves_a_placeholder_that_waits_for_nobody(coll):
    """התגובה היחידה מוחלפת ב"התגובה נמחקה": ``id``, ``created_at`` ו-``deleted_at`` בלבד — הגוף והכותב
    נמחקו מהמסד. השרשור נשאר במקומו ובמספרו, ואינו מחכה לאף אחד: לא בפריימר ולא "מחכה לך". הבועה
    מציגה 0 (``live_comment_count``), ו"התגובה נמחקה" אינה נמחקת ואינה נערכת."""
    from datetime import datetime, timezone

    note = _note()
    res = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="ממתין לסוכן")
    tid, only = res["thread_id"], res["comment_id"]
    later = _create(coll, note, author=nt.user_author(), body="שרשור שני")
    assert [p["note_id"] for p in nt.pending_for_agent(coll, user_id=USER)] == [note, note]
    created = _doc(coll, tid)["comments"][0]["created_at"]
    when = datetime(2026, 12, 2, 8, 0, tzinfo=timezone.utc)

    res = nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=only, now=when)

    stored = _doc(coll, tid)
    assert (res["ok"], res["removed"], res["comment_id"]) == (True, False, only)
    assert stored["comments"] == [{"id": only, "created_at": created, "deleted_at": when}]
    assert nt.is_deleted_comment(stored["comments"][0]) and nt.stored_comment(res) == stored["comments"][0]
    assert (stored["comment_count"], stored["deleted_count"], stored["body_bytes"]) == (1, 1, 0)
    assert stored["last_author_kind"] is None and stored["last_at"] == created
    assert nt.live_comment_count(stored) == 0 and not nt.awaits_user(stored)
    assert [str(p["note_id"]) for p in nt.pending_for_agent(coll, user_id=USER)] == [note], "רק השרשור השני"
    assert [(str(t["_id"]), t["number"]) for t in nt.list_threads(coll, user_id=USER, note_id=note)] == [
        (tid, 1), (later, 2)], "המספרים לא זזים"
    _counters_match_the_array(stored)

    for again in (nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=only),
                  nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=only, body="x")):
        assert again == {"ok": False, "error": "comment_not_found"}
    assert _doc(coll, tid) == stored


def test_writing_after_the_placeholder_keeps_it_and_the_thread_waits_again(coll):
    """"התגובה נמחקה" נשארת כשנכתבת אחריה תגובה (הכרעת המשתמש), והשרשור מחכה שוב לפי מי שכתב. מחיקת
    התגובה החדשה מחזירה אותו ל"התגובה נמחקה" בלבד — ולא יוצרת שנייה."""
    note = _note()
    res = nt.create_thread(coll, user_id=USER, note_id=note, author=_agent(), body="שאלה של סוכן")
    tid = res["thread_id"]
    nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=res["comment_id"])

    answer = nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=nt.user_author(), body="חזרה")

    stored = _doc(coll, tid)
    assert [nt.is_deleted_comment(c) for c in stored["comments"]] == [True, False]
    assert stored["last_author_kind"] == "user" and nt.live_comment_count(stored) == 1
    assert [p["note_id"] for p in nt.pending_for_agent(coll, user_id=USER)] == [note]
    _counters_match_the_array(stored)

    assert nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=tid,
                             comment_id=answer["comment_id"])["removed"] is True
    stored = _doc(coll, tid)
    assert [nt.is_deleted_comment(c) for c in stored["comments"]] == [True]
    assert stored["last_author_kind"] is None and nt.pending_for_agent(coll, user_id=USER) == []
    _counters_match_the_array(stored)


def test_a_delete_is_one_write_that_recomputes_the_derived_fields_in_the_database(coll):
    """**במבנה, לא בהסתברות** — כמו בדיקת הפתיחה מחדש למעלה: מחיקה היא כתיבה אחת, עדכון ב-pipeline
    שמחשב את ``comment_count``, ``deleted_count``, ``last_at`` ו-``last_author_kind`` מהמערך שנשאר. מימוש
    שמוריד ואחר כך מעדכן מונים בכתיבה שנייה — או מחשב אותם בפייתון ממה שנקרא — נופל כאן."""
    note = _note()
    tid, (_first, _agent_id, last) = _three(coll, note)
    writes = []

    class _Recording:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            attr = getattr(self._inner, name)
            if name in ("update_one", "update_many", "find_one_and_update", "replace_one", "bulk_write"):
                def recorded(*args, **kwargs):
                    writes.append((name, args, kwargs))
                    return attr(*args, **kwargs)
                return recorded
            return attr

    assert nt.delete_comment(_Recording(coll), user_id=USER, note_id=note, thread_id=tid, comment_id=last)["ok"]

    assert [w[0] for w in writes] == ["find_one_and_update"]
    pipeline = writes[0][1][1]
    assert isinstance(pipeline, list), "עדכון ב-pipeline, שמחשב מהמערך במסד"
    derived = next(stage["$set"] for stage in pipeline if "comment_count" in stage.get("$set", {}))
    assert {"comment_count", "deleted_count", "last_at", "last_author_kind", "body_bytes"} <= set(derived)
    assert all(isinstance(derived[key], dict) for key in ("comment_count", "deleted_count", "last_at",
                                                           "last_author_kind")), "ביטויים, לא ערכים מפייתון"
    # וגם הגרסה — באותה כתיבה, מהערך שבמסד (``_revised``), ולא מספר שנקרא קודם.
    assert any(isinstance(stage.get("$set", {}).get("revision"), dict) for stage in pipeline), pipeline


def test_edit_and_delete_refuse_bad_ids_and_reach_no_other_user_or_note(coll):
    note, other_note = _note(), _note()
    tid, (first, _a, _b) = _three(coll, note)
    foreign_tid = _create(coll, note, user_id=OTHER, author=nt.user_author())
    elsewhere = _create(coll, other_note, author=nt.user_author())
    before = list(coll.find({}).sort("_id", 1))

    for op in (
        lambda **kw: nt.edit_comment(coll, user_id=USER, body="x", **kw),
        lambda **kw: nt.delete_comment(coll, user_id=USER, **kw),
    ):
        assert op(note_id=note, thread_id=tid, comment_id={"$ne": ""}) == {"ok": False, "error": "invalid_comment_id"}
        assert op(note_id=note, thread_id=tid, comment_id="a" * 23) == {"ok": False, "error": "invalid_comment_id"}
        assert op(note_id=note, thread_id="xyz", comment_id=first) == {"ok": False, "error": "invalid_thread_id"}
        assert op(note_id=note, thread_id=tid, comment_id=str(ObjectId())) == {"ok": False, "error": "comment_not_found"}
        foreign_comment = coll.find_one({"_id": ObjectId(foreign_tid)})["comments"][0]["id"]
        assert op(note_id=note, thread_id=foreign_tid, comment_id=foreign_comment) == {
            "ok": False, "error": "thread_not_found"}
        sibling_comment = coll.find_one({"_id": ObjectId(elsewhere)})["comments"][0]["id"]
        assert op(note_id=note, thread_id=elsewhere, comment_id=sibling_comment) == {
            "ok": False, "error": "thread_not_found"}
    assert list(coll.find({}).sort("_id", 1)) == before


def test_concurrent_edits_of_one_comment_keep_the_byte_counter_true(coll):
    """**במקביל** (testing.md §3): עשר עריכות של אותה תגובה, באורכים שונים. הכתיבה האחרונה מנצחת,
    ו-``body_bytes`` שווה בדיוק לסכום הגופים — ההפרש נלקח מהגוף שבאמת היה במסד, וה-CAS על הגוף מכשיל
    עריכה שחישבה הפרש מגוף שכבר הוחלף."""
    note = _note()
    tid, (first, _a, _b) = _three(coll, note)
    revision_before = nt.thread_revision(_doc(coll, tid))
    barrier = threading.Barrier(10)

    def edit(i: int) -> dict:
        barrier.wait()
        return nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=first,
                               body="ש" * (5 + 37 * i))

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(edit, range(10)))

    assert all(r["ok"] or r["error"] == "conflict" for r in results), results
    assert any(r["ok"] for r in results)
    stored = _doc(coll, tid)
    _counters_match_the_array(stored)
    # עריכה ששיגרה CAS שלא תפס וניסתה שוב לא העלתה את הגרסה פעמיים: רק כתיבה שתפסה נספרת.
    assert nt.thread_revision(stored) == revision_before + sum(r["action"] == "edited" for r in results if r["ok"])


def test_concurrent_edit_and_delete_never_leave_the_counters_wrong(coll):
    """עריכה ומחיקה של אותה תגובה בו זמנית, שוב ושוב: בכל סבב המונים שווים למערך, ואם המחיקה ניצחה —
    העריכה עונה ``comment_not_found`` ולא כותבת לתוך "התגובה נמחקה"."""
    for _round in range(10):
        note = _note()
        res = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="יחידה")
        tid, only = res["thread_id"], res["comment_id"]
        barrier = threading.Barrier(2)

        def edit():
            barrier.wait()
            return nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=only,
                                   body="ערוכה וארוכה יותר")

        def delete():
            barrier.wait()
            return nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=only)

        with ThreadPoolExecutor(max_workers=2) as pool:
            edited, deleted = pool.submit(edit), pool.submit(delete)
            edited, deleted = edited.result(), deleted.result()
        stored = _doc(coll, tid)
        assert deleted["ok"] is True, deleted
        assert stored["comments"][0].keys() == {"id", "created_at", "deleted_at"}, stored["comments"]
        assert edited["ok"] or edited["error"] in ("comment_not_found", "conflict"), edited
        _counters_match_the_array(stored)
        # היצירה, המחיקה, והעריכה — אם תפסה לפני המחיקה.
        assert nt.thread_revision(stored) == 2 + (1 if edited["ok"] else 0)


def test_concurrent_deletes_of_the_last_two_leave_exactly_one_placeholder(coll):
    """שתי התגובות האחרונות נמחקות בו זמנית: ההכרעה "האם זו היחידה" נעשית בתוך העדכון, מהמערך שבמסד —
    ולכן נשארת "התגובה נמחקה" אחת, ולא שרשור ריק ולא שתיים."""
    for _round in range(10):
        note = _note()
        res = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="א")
        tid = res["thread_id"]
        second = nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent(), body="ב")
        barrier = threading.Barrier(2)

        def delete(cid: str) -> dict:
            barrier.wait()
            return nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=cid)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(delete, [res["comment_id"], second["comment_id"]]))
        stored = _doc(coll, tid)
        assert all(r["ok"] for r in results), results
        assert sorted(r["removed"] for r in results) == [False, True]
        assert [nt.is_deleted_comment(c) for c in stored["comments"]] == [True]
        _counters_match_the_array(stored)
        assert nt.thread_revision(stored) == 4  # יצירה, תשובה, ושתי המחיקות


# -- גרסת השרשור -------------------------------------------------------------------------


def test_every_writer_moves_the_revision_by_exactly_one_and_answers_with_it(coll):
    """**כל כותב, נקרא בחזרה מהמסד** (``derived-field-added-to-one-writer``: הטסט המבני בודק שהכתיבה
    עוברת ב-``_revised``, וזה בודק שהתוצאה נכתבה). והגרסה בתשובה היא זו שבמסד — מה שהלקוח משווה."""
    note = _note()
    steps: list[tuple[str, dict]] = []
    created = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="שאלה")
    tid = created["thread_id"]
    steps.append(("create_thread", created))
    agent = nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent(), body="תשובה")
    steps.append(("add_comment", agent))
    steps.append(("resolve_thread + summary", nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid,
                                                               author=_agent(), body="סיכום")))
    steps.append(("reopen_thread", nt.reopen_thread(coll, user_id=USER, note_id=note, thread_id=tid)))
    steps.append(("resolve_thread", nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid,
                                                     author=nt.user_author())))
    steps.append(("add_comment, reopen=False", nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid,
                                                              author=nt.user_author(), body="בלי לפתוח",
                                                              reopen=False)))
    steps.append(("reopen_thread", nt.reopen_thread(coll, user_id=USER, note_id=note, thread_id=tid)))
    steps.append(("edit_comment", nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=tid,
                                                 comment_id=created["comment_id"], body="שאלה מתוקנת")))
    steps.append(("delete_comment (removed)", nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=tid,
                                                               comment_id=agent["comment_id"])))
    for expected, (writer, res) in enumerate(steps, start=1):
        assert res["ok"] is True, (writer, res)
        assert nt.thread_revision(res["thread"]) == expected, writer
    assert nt.thread_revision(_doc(coll, tid)) == len(steps)

    # "התגובה נמחקה" — הצורה השנייה של המחיקה, אותה עלייה.
    lonely = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="יחידה")
    placeholder = nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=lonely["thread_id"],
                                    comment_id=lonely["comment_id"])
    assert placeholder["removed"] is False
    assert nt.thread_revision(placeholder["thread"]) == nt.thread_revision(_doc(coll, lonely["thread_id"])) == 2

    # הסגירה שבהעברה לארכיון: כל שרשור פתוח שנסגר — אחת לכל אחד; שרשור שכבר נפתר אינו נכתב.
    other = _create(coll, note)
    nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=other, author=_agent())
    before = {t: nt.thread_revision(_doc(coll, t)) for t in (tid, lonely["thread_id"], other)}
    assert nt.resolve_open_threads(coll, user_id=USER, note_id=note, author=nt.user_author()) == 2
    after = {t: nt.thread_revision(_doc(coll, t)) for t in before}
    assert after == {tid: before[tid] + 1, lonely["thread_id"]: before[lonely["thread_id"]] + 1, other: before[other]}


def test_a_refused_or_unchanged_write_leaves_the_revision_alone(coll):
    """רק כתיבה שקרתה מעלה את הגרסה: סירוב, וגוף זהה לשמור, אינם כתיבה."""
    note = _note()
    tid, (mine, theirs, _last) = _three(coll, note)
    revision = nt.thread_revision(_doc(coll, tid))
    current = _doc(coll, tid)["comments"][0]["body"]
    attempts = {
        "unchanged": nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=mine, body=current),
        "comment_not_editable": nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=theirs,
                                                body="לא שלי"),
        "not_resolved": nt.reopen_thread(coll, user_id=USER, note_id=note, thread_id=tid),
        "invalid_comment_id": nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id="x"),
        "thread_not_found": nt.add_comment(coll, user_id=OTHER, note_id=note, thread_id=tid, author=_agent(),
                                           body="משתמש אחר"),
    }
    assert attempts["unchanged"]["action"] == "unchanged"
    assert nt.thread_revision(attempts["unchanged"]["thread"]) == revision
    for code, res in attempts.items():
        assert res.get("error", "unchanged") == code, res
    assert nt.thread_revision(_doc(coll, tid)) == revision
    nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent())
    again = nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent(), body="שוב")
    assert again["error"] == "already_resolved"
    assert nt.thread_revision(_doc(coll, tid)) == revision + 1  # רק הסגירה הראשונה


def test_a_thread_written_before_revisions_counts_from_zero(coll):
    """מסמך בלי השדה (נכתב לפני שנוסף) נקרא כאפס, וכל אחת מצורות הכתיבה כותבת עליו 1 — ``$inc`` על
    שדה חסר, ו-``$ifNull`` ב-pipeline של המחיקה. לכן אין צורך במיגרציה."""
    note = _note()
    tid, (_mine, _theirs, last) = _three(coll, note)
    others = [_create(coll, note) for _ in range(2)]
    coll.update_many({}, {"$unset": {"revision": ""}})  # הכנה ישירה: מסמכים מלפני השדה
    assert {nt.thread_revision(_doc(coll, t)) for t in [tid, *others]} == {0}

    deleted = nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=last)
    assert nt.thread_revision(deleted["thread"]) == 1
    replied = nt.add_comment(coll, user_id=USER, note_id=note, thread_id=others[0], author=nt.user_author(), body="y")
    assert nt.thread_revision(replied["thread"]) == 1
    edited = nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=others[0], comment_id=replied["comment_id"],
                             body="y2")
    assert nt.thread_revision(edited["thread"]) == 2
    nt.resolve_open_threads(coll, user_id=USER, note_id=note, author=nt.user_author())
    assert [nt.thread_revision(_doc(coll, t)) for t in (tid, others[0], others[1])] == [2, 3, 1]


def test_load_thread_reads_state_comments_and_revision_from_one_document_within_scope(coll):
    """השרשור כולו מקריאה אחת — אותו מסמך שבמסד — ותחום למשתמש ולפתק כמו כל קריאה אחרת."""
    note, elsewhere = _note(), _note()
    tid, _ids = _three(coll, note)
    doc = nt.load_thread(coll, user_id=USER, note_id=note, thread_id=tid)
    assert doc == _doc(coll, tid)
    assert len(doc["comments"]) == 3 and nt.thread_revision(doc) == 3
    assert nt.load_thread(coll, user_id=OTHER, note_id=note, thread_id=tid) is None
    assert nt.load_thread(coll, user_id=USER, note_id=elsewhere, thread_id=tid) is None
    assert nt.load_thread(coll, user_id=USER, note_id=note, thread_id="not-an-id") is None


# -- תחום: משתמש ופתק --------------------------------------------------------------------


def test_a_thread_of_another_user_or_another_note_is_not_found_and_untouched(coll):
    """``thread_id`` של משתמש אחר — גם כשהקורא נוקב ב-``note_id`` הנכון — ושל פתק אחר של
    אותו משתמש: "לא נמצא", ושום דבר לא נכתב. התחום בפילטר, לא בבדיקה אחריו."""
    note, other_note = _note(), _note()
    foreign = _create(coll, note, user_id=OTHER)
    mine_elsewhere = _create(coll, other_note)
    before = list(coll.find({}).sort("_id", 1))

    for tid, note_id in ((foreign, note), (mine_elsewhere, note)):
        for res in (
            nt.add_comment(coll, user_id=USER, note_id=note_id, thread_id=tid, author=_agent(), body="x"),
            nt.resolve_thread(coll, user_id=USER, note_id=note_id, thread_id=tid, author=_agent(), body="x"),
            nt.reopen_thread(coll, user_id=USER, note_id=note_id, thread_id=tid),
        ):
            assert res == {"ok": False, "error": "thread_not_found"}, (tid, res)
    assert list(coll.find({}).sort("_id", 1)) == before


def test_reads_never_cross_users(coll):
    """כל קריאה כאן מסננת ``user_id`` — כולן, ולא רק אחת: ה-docstring בראש המודול אומר "כל
    שאילתה", וטענה כזו נבדקת על כל הפונקציות שהיא מכסה."""
    note = _note()
    theirs = _create(coll, note, user_id=OTHER, author=nt.user_author())
    mine = _create(coll, note)

    assert [str(t["_id"]) for t in nt.list_threads(coll, user_id=USER, note_id=note)] == [mine]
    assert list(nt.load_comments(coll, user_id=USER, note_id=note, thread_ids=[theirs, mine])) == [mine]
    assert nt.open_thread_counts(coll, user_id=USER, note_ids=[note]) == {note: 1}
    assert nt.pending_for_agent(coll, user_id=USER) == []  # של OTHER ממתין, לא של USER
    assert nt.delete_note_threads(coll, user_id=USER, note_id=note) == 1
    assert coll.count_documents({"user_id": OTHER}) == 1


def test_reads_and_delete_of_one_note_never_reach_another_note_of_the_same_user(coll):
    """הפעולות על פתק אחד תחומות גם ל-``note_id``: מזהה שרשור של פתק אחר של אותו משתמש אינו
    חוזר, ושרשורי הפתק האחר אינם נמחקים. (הכתיבות על שרשור — בטסט שמעל.)"""
    note, other_note = _note(), _note()
    here = _create(coll, note)
    elsewhere = _create(coll, other_note)

    assert [str(t["_id"]) for t in nt.list_threads(coll, user_id=USER, note_id=note)] == [here]
    assert list(nt.load_comments(coll, user_id=USER, note_id=note, thread_ids=[here, elsewhere])) == [here]
    assert nt.delete_note_threads(coll, user_id=USER, note_id=note) == 1
    assert [str(t["_id"]) for t in nt.list_threads(coll, user_id=USER, note_id=other_note)] == [elsewhere]


def test_the_count_and_the_primer_query_span_notes_by_design(coll):
    """שתי הקריאות שעוברות על כמה פתקים תחומות למשתמש ולא לפתק אחד: הספירה סופרת בדיוק את
    הפתקים שהועברו לה, ושורת הפריימר רואה את כל הפתקים של המשתמש."""
    note, other_note = _note(), _note()
    _create(coll, note, author=nt.user_author())
    _create(coll, other_note, author=nt.user_author())

    assert nt.open_thread_counts(coll, user_id=USER, note_ids=[note]) == {note: 1}
    assert nt.open_thread_counts(coll, user_id=USER, note_ids=[note, other_note]) == {note: 1, other_note: 1}
    assert sorted(row["note_id"] for row in nt.pending_for_agent(coll, user_id=USER)) == sorted([note, other_note])


# -- קריאה ---------------------------------------------------------------------------------


def test_threads_are_numbered_by_creation_and_comments_tail_in_the_database(coll):
    note = _note()
    first = _create(coll, note, body="1")
    second = _create(coll, note, body="2")
    for i in range(14):
        nt.add_comment(coll, user_id=USER, note_id=note, thread_id=first, author=_agent(), body=f"c{i}")

    listed = nt.list_threads(coll, user_id=USER, note_id=note)
    assert [(str(t["_id"]), t["number"]) for t in listed] == [(first, 1), (second, 2)]
    assert all("comments" not in t for t in listed)

    tails = nt.load_comments(coll, user_id=USER, note_id=note, thread_ids=[first, second], tail=3)
    assert [c["body"] for c in tails[first]] == ["c11", "c12", "c13"]
    assert [c["body"] for c in tails[second]] == ["2"]
    full = nt.load_comments(coll, user_id=USER, note_id=note, thread_ids=[first], tail=None)
    assert len(full[first]) == 15


def test_pending_is_open_threads_whose_last_comment_is_the_users_newest_first(coll):
    a, b, c, d = _note(), _note(), _note(), _note()
    _create(coll, a, author=nt.user_author())                       # ממתין
    t_b = _create(coll, b, author=nt.user_author())                 # הסוכן ענה — לא ממתין
    nt.add_comment(coll, user_id=USER, note_id=b, thread_id=t_b, author=_agent(), body="טופל")
    t_c = _create(coll, c, author=_agent())                         # המשתמש ענה — ממתין
    nt.add_comment(coll, user_id=USER, note_id=c, thread_id=t_c, author=nt.user_author(), body="?")
    t_d = _create(coll, d, author=nt.user_author())                 # נפתר — לא ממתין
    nt.resolve_thread(coll, user_id=USER, note_id=d, thread_id=t_d, author=nt.user_author())

    assert [p["note_id"] for p in nt.pending_for_agent(coll, user_id=USER)] == [c, a]


# -- אינדקסים ------------------------------------------------------------------------------


class _Dbm:
    """``DatabaseManager`` מינימלי מעל מסד הבדיקה — ``safe_create_index`` האמיתי."""

    def __init__(self, db):
        self.db = db

    def safe_create_index(self, *args, **kwargs):
        from database.manager import DatabaseManager

        return DatabaseManager.safe_create_index(self, *args, **kwargs)


def test_the_declared_indexes_exist_and_the_queries_use_them(db, coll):
    """ההצהרה האמיתית (``DatabaseManager._create_note_threads_indexes``) מול ``mongod``, ו-
    ``explain`` על שתי השאילתות שהאינדקסים נועדו להן: לא ``COLLSCAN``."""
    from database.manager import DatabaseManager

    dbm = _Dbm(db)
    results = DatabaseManager._create_note_threads_indexes(dbm, dbm.safe_create_index)
    assert results == {nt.NOTE_THREADS_BY_NOTE_INDEX: True, nt.NOTE_THREADS_PENDING_INDEX: True}
    names = {ix["name"] for ix in coll.list_indexes()}
    assert {nt.NOTE_THREADS_BY_NOTE_INDEX, nt.NOTE_THREADS_PENDING_INDEX} <= names

    note = _note()
    _create(coll, note)

    def winning_index(cursor) -> str:
        plan = cursor.explain()["queryPlanner"]["winningPlan"]
        text = str(plan)
        assert "COLLSCAN" not in text, plan
        return text

    by_note = winning_index(coll.find(nt.thread_scope(USER, note), {"comments": 0}))
    assert nt.NOTE_THREADS_BY_NOTE_INDEX in by_note
    pending = winning_index(coll.find({"user_id": USER, "status": "open", "last_author_kind": "user"}))
    assert nt.NOTE_THREADS_PENDING_INDEX in pending


def test_every_service_declares_the_indexes_at_startup():
    """``_create_indexes`` — המסלול ששני השירותים עוברים בעלייה — קורא להצהרה.

    נבדק ב-AST ולא בהרצה: ``_create_indexes`` בונה עשרות אינדקסים על אוספים אחרים.
    """
    source = (ROOT / "database" / "manager.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    create = next(node for node in ast.walk(tree)
                  if isinstance(node, ast.FunctionDef) and node.name == "_create_indexes")
    called = {node.func.attr for node in ast.walk(create)
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
    assert "_create_note_threads_indexes" in called


# -- "עצר ומחכה לך": הסימון, השדה הנגזר וסימן השינוי ---------------------------------------------


def _blocked(coll, tid: str) -> bool:
    return nt.blocked_on_user(_doc(coll, tid))


def test_the_last_comment_decides_through_every_writer(coll):
    """השדה הנגזר ``last_blocks_on_user`` נכתב באותה פעולה של כל כתיבה שמשנה את התגובה האחרונה — מול מונגו אמיתי,
    כולל ה-pipeline של המחיקה, שמחשב אותו מהתגובה שנשארה אחרונה. "עצר ומחכה לך" נגזר ממנו, ולכן כל אחת מהכתיבות כאן
    מדליקה או מכבה אותו לבד, בלי כיבוי ידני."""
    note = _note()
    res = nt.create_thread(coll, user_id=USER, note_id=note, author=_agent(), body="עצרתי: א או ב?",
                           blocks_on_user=True)
    tid, first = res["thread_id"], res["comment_id"]
    doc = _doc(coll, tid)
    assert doc[nt.LAST_BLOCKS_ON_USER_FIELD] is True and doc["comments"][0][nt.BLOCKS_ON_USER_FIELD] is True
    assert _blocked(coll, tid)

    # תשובה של הסוכן בלי סימון — עכשיו היא האחרונה: "מחכה לך", אבל לא "עצר".
    plain = nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent(), body="ממשיך.")
    assert plain["ok"] and _doc(coll, tid)[nt.LAST_BLOCKS_ON_USER_FIELD] is False
    assert not _blocked(coll, tid) and nt.awaits_user(_doc(coll, tid))
    assert nt.BLOCKS_ON_USER_FIELD not in _doc(coll, tid)["comments"][1]

    # שוב מסומנת — ומחיקה שלה מחזירה את ההכרעה לתגובה שנשארה אחרונה (בלי סימון).
    marked = nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent(), body="ועכשיו?",
                            blocks_on_user=True)
    assert _blocked(coll, tid)
    assert nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=marked["comment_id"])["ok"]
    doc = _doc(coll, tid)
    assert doc[nt.LAST_BLOCKS_ON_USER_FIELD] is False and not _blocked(coll, tid) and nt.awaits_user(doc)

    # מחיקה של תגובה שאינה האחרונה אינה משנה כלום: האחרונה עדיין מסומנת.
    nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent(), body="שוב?", blocks_on_user=True)
    assert nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=first)["ok"]
    assert _doc(coll, tid)[nt.LAST_BLOCKS_ON_USER_FIELD] is True and _blocked(coll, tid)

    # עריכה אינה פעילות — גם לא כאן: תגובה של המשתמש שנערכת אינה נוגעת בשדה.
    mine = nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=nt.user_author(), body="א")
    assert _doc(coll, tid)[nt.LAST_BLOCKS_ON_USER_FIELD] is False and not nt.awaits_user(_doc(coll, tid))
    assert nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=mine["comment_id"],
                           body="א, ערוך")["action"] == "edited"
    assert _doc(coll, tid)[nt.LAST_BLOCKS_ON_USER_FIELD] is False


def test_a_closing_summary_turns_it_off_and_reopening_follows_the_last_comment(coll):
    """סגירה עם משפט סיכום — הסיכום הוא האחרון ואינו מסומן, ולכן השדה נכבה באותה פעולה; פתיחה מחדש אחריה אינה
    מחזירה דפיקה. סגירה **בלי** סיכום אינה משנה את התגובה האחרונה — ופתיחה מחדש מחזירה את השרשור לחכות, כי התגובה
    האחרונה עדיין המסומנת (הכלל: המצב נגזר מהתגובה האחרונה)."""
    note = _note()
    tid = nt.create_thread(coll, user_id=USER, note_id=note, author=_agent(), body="?",
                           blocks_on_user=True)["thread_id"]
    assert nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid, author=nt.user_author(),
                             body="סגור — הוחלט ב-Ck.")["ok"]
    doc = _doc(coll, tid)
    assert doc["status"] == nt.STATUS_RESOLVED and doc[nt.LAST_BLOCKS_ON_USER_FIELD] is False
    assert nt.reopen_thread(coll, user_id=USER, note_id=note, thread_id=tid)["ok"]
    assert not _blocked(coll, tid)

    other = nt.create_thread(coll, user_id=USER, note_id=note, author=_agent(), body="?",
                             blocks_on_user=True)["thread_id"]
    assert nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=other, author=nt.user_author())["ok"]
    assert not _blocked(coll, other) and _doc(coll, other)[nt.LAST_BLOCKS_ON_USER_FIELD] is True
    assert nt.reopen_thread(coll, user_id=USER, note_id=note, thread_id=other)["ok"]
    assert _blocked(coll, other)


def test_the_module_refuses_a_mark_that_cannot_wait_and_a_mark_by_the_user(coll):
    """המודול — הכותב היחיד — אוכף בעצמו: תשובה עם ``reopen=False`` אינה יכולה לחכות (סירוב, ושום דבר לא נכתב), ו"עצר
    ומחכה לך" הוא של סוכן בלבד — סימון של תגובת משתמש, או ערך שאינו ``bool``, הוא באג אצל הקורא ועולה."""
    note = _note()
    tid = _create(coll, note)
    before = _doc(coll, tid)
    res = nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent(), body="?", reopen=False,
                         blocks_on_user=True)
    assert res == {"ok": False, "error": "blocks_on_user_with_reopen_false"}
    assert _doc(coll, tid) == before
    with pytest.raises(ValueError):
        nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=nt.user_author(), body="?",
                       blocks_on_user=True)
    with pytest.raises(ValueError):
        nt.create_thread(coll, user_id=USER, note_id=note, author=_agent(), body="?", blocks_on_user="yes")
    assert _doc(coll, tid) == before


def test_the_signal_rises_on_every_write_and_is_answered_from_the_index_alone(db, coll):
    """סימן השינוי של פתק (``note_thread_signals``) — סכום הגרסאות — עולה בכל כתיבה בשרשורים שלו: יצירה, תשובה,
    עריכה, מחיקה, סגירה, פתיחה מחדש והסגירה שבהעברה לארכיון. **והשאילתה של הדגימה אינה קוראת אף מסמך שרשור**: ההיטלה
    היא ``note_id`` ו-``revision``, שניהם במפתח של האינדקס — ``PROJECTION_COVERED`` ו-``totalDocsExamined`` 0."""
    from database.manager import DatabaseManager

    dbm = _Dbm(db)
    DatabaseManager._create_note_threads_indexes(dbm, dbm.safe_create_index)
    note, other = _note(), _note()
    signal = lambda: nt.note_thread_signals(coll, user_id=USER, note_ids=[note, other]).get(note, 0)  # noqa: E731
    seen = [signal()]
    res = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="א")
    tid = res["thread_id"]
    seen.append(signal())
    nt.add_comment(coll, user_id=USER, note_id=note, thread_id=tid, author=_agent(), body="ב")
    seen.append(signal())
    nt.edit_comment(coll, user_id=USER, note_id=note, thread_id=tid, comment_id=res["comment_id"], body="א2")
    seen.append(signal())
    second = nt.create_thread(coll, user_id=USER, note_id=note, author=_agent(), body="ג", blocks_on_user=True)
    seen.append(signal())
    nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=second["thread_id"], comment_id=second["comment_id"])
    seen.append(signal())
    nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=tid, author=nt.user_author())
    seen.append(signal())
    nt.reopen_thread(coll, user_id=USER, note_id=note, thread_id=tid)
    seen.append(signal())
    nt.resolve_open_threads(coll, user_id=USER, note_id=note, author=nt.user_author())
    seen.append(signal())
    assert seen == sorted(set(seen)) and len(seen) == 9, seen       # עולה בכל אחת, ואף פעם לא חוזר
    assert nt.note_thread_signals(coll, user_id=USER, note_ids=[other]) == {}        # פתק בלי שרשורים — אין שורה
    assert seen[-1] == nt.threads_signal(nt.list_threads(coll, user_id=USER, note_id=note))  # אותו כלל של התקצירים

    plan = coll.find({"user_id": USER, "note_id": {"$in": [note, other]}},
                     {"_id": 0, "note_id": 1, "revision": 1}).explain()
    stats = plan["executionStats"]
    winning = str(plan["queryPlanner"]["winningPlan"])
    assert "PROJECTION_COVERED" in winning and nt.NOTE_THREADS_BY_NOTE_INDEX in winning, winning
    assert stats["totalDocsExamined"] == 0, stats


def test_the_retired_index_is_dropped_only_once_its_replacement_exists(db, coll, monkeypatch):
    """האינדקס ``(user_id, note_id)`` שהוחלף מופל בעלייה — **רק כשהאינדקס שמחליף אותו נוצר**. כשהיצירה נכשלת
    (``safe_create_index`` מחזיר ``False``) הישן נשאר, כדי שהאוסף לא יישאר בלי אינדקס על ``(user_id, note_id)``."""
    from database.manager import DatabaseManager

    (old, new), = nt.NOTE_THREADS_RETIRED_INDEXES.items()
    coll.create_index([("user_id", 1), ("note_id", 1)], name=old)
    dbm = _Dbm(db)

    real = dbm.safe_create_index
    monkeypatch.setattr(dbm, "safe_create_index", lambda *a, **kw: False if kw.get("name") == new else real(*a, **kw))
    results = DatabaseManager._create_note_threads_indexes(dbm, dbm.safe_create_index)
    names = {ix["name"] for ix in coll.list_indexes()}
    assert results[new] is False and old in names and new not in names

    monkeypatch.setattr(dbm, "safe_create_index", real)
    results = DatabaseManager._create_note_threads_indexes(dbm, dbm.safe_create_index)
    names = {ix["name"] for ix in coll.list_indexes()}
    assert results[new] is True and new in names and old not in names
    # ועלייה נוספת — אין מה להפיל, ואין כשל.
    assert DatabaseManager._drop_retired_note_threads_indexes(dbm, results) == []
