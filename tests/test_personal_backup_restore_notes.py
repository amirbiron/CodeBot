"""שחזור פתקים מגיבוי — כל סוג יעד חוזר שלם, ושום פתק לא נעלם בשקט.

הפערים שהטסטים כאן נכתבו בשבילם (דצמבר 2026), וכל אחד מהם היה שקט — בלי שורה אחת בסיכום השחזור:

- פתק על קובץ ופתק לוח חזרו **בלי השם**.
- פתק על **קובץ גדול** נעלם: הייצוא לא מצא את שם הקובץ, והשחזור דילג על פתק בלי שם.
- פתק על **קובץ בריפו** נעלם באותו דילוג.
- **שרשורי התגובות** לא נכנסו לגיבוי בכלל.
- פתק על קובץ לא נבדק מול **תקרת הפתקים** של המשתמש.
- ערכים מקובץ ה-ZIP (מיקום, תוכן) נכתבו למסד בלי בדיקה.

הדמה (``tests/_notes_mongo_fake.py``) מחקה את הסמנטיקה של מונגו שהשאילתות כאן נשענות עליה (שוויון ל-``None``,
``$type: date``, ``$in``). מה שדמה אינה יכולה להוכיח — אינדקס ייחודי אמיתי — נבדק כאן בדמה שזורקת
``DuplicateKeyError`` כמו שמונגו זורק.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from bson import ObjectId
from pymongo.errors import DuplicateKeyError

import note_threads as nt
import sticky_notes_target as snt
from _notes_mongo_fake import USER, _Coll, _DB
from services.personal_backup_service import FILE_SOURCE_LARGE, PersonalBackupService

OTHER = 99
NOW = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


class _Mirrors:
    """``repo_metadata`` — מה ש-``mirrored_repo_names`` שואל (``distinct('repo_name')``)."""

    def __init__(self, names=(), fails=False):
        self.names = list(names)
        self.fails = fails

    def distinct(self, field):
        assert field == "repo_name"
        if self.fails:
            raise RuntimeError("down")
        return list(self.names)


def _db(user_id=USER, *, mirrors=("CodeBot",)):
    db = _DB()
    db.code_snippets = _Coll()
    db.large_files = _Coll()
    db.repo_metadata = _Mirrors(mirrors)
    db.note_boards.docs.append({"_id": "d" * 24, "user_id": user_id, "name": "לוח עבודה", "is_default": True})
    return db


def _service(db, *, files=None, large=None):
    """``DatabaseManager`` מדומה: ``db`` הגולמי, ו-``get_file`` / ``get_large_file`` לפי שם."""
    files = files or {}
    large = large or {}
    manager = SimpleNamespace(
        db=db,
        get_file=lambda uid, name: files.get(name),
        get_large_file=lambda uid, name: large.get(name),
    )
    return PersonalBackupService(manager)


def _roundtrip(notes):
    """מה שהשחזור מקבל — אחרי סבב ב-JSON, כמו מתוך קובץ ה-ZIP."""
    return json.loads(json.dumps(notes, ensure_ascii=False, default=str))


def _restore(service, notes, user_id=OTHER):
    errors: list[str] = []
    stats: dict[str, int] = {}
    count = service._restore_sticky_notes(user_id, notes, errors, stats=stats)
    return count, errors, stats


# -- שם הפתק --------------------------------------------------------------------


def test_a_file_note_comes_back_with_its_title():
    source = _db()
    source.sticky_notes.docs.append({
        "_id": "a" * 24, "user_id": USER, "file_id": "f" * 24, "scope_id": "s", "file_name": "notes.md",
        "content": "גוף", "title": "שם הפתק", "created_at": NOW, "updated_at": NOW,
    })
    exported = _roundtrip(_service(source)._export_sticky_notes(USER))

    target = _db(OTHER)
    file_id = ObjectId()
    count, errors, _ = _restore(_service(target, files={"notes.md": {"_id": file_id, "file_name": "notes.md"}}), exported)

    assert (count, errors) == (1, [])
    [doc] = target.sticky_notes.docs
    assert doc["title"] == "שם הפתק"
    assert doc["file_id"] == str(file_id)
    assert doc["file_name"] == "notes.md"


def test_a_board_note_comes_back_with_its_title():
    target = _db(OTHER)
    note = {"board_name": "לוח עבודה", "board_id": "old", "content": "גוף", "title": "שם בלוח"}
    count, errors, _ = _restore(_service(target), _roundtrip([note]))

    assert (count, errors) == (1, [])
    assert target.sticky_notes.docs[0]["title"] == "שם בלוח"


def test_a_title_taken_on_the_board_restores_the_note_without_it():
    target = _db(OTHER)
    target.sticky_notes.docs.append(
        {"_id": "e" * 24, "user_id": OTHER, "board_id": "d" * 24, "content": "פתק אחר", "title": "שם"}
    )
    note = {"board_name": "לוח עבודה", "board_id": "old", "content": "גוף", "title": "שם"}
    count, errors, _ = _restore(_service(target), _roundtrip([note]))

    assert count == 1
    restored = target.sticky_notes.docs[-1]
    assert restored["content"] == "גוף"
    assert "title" not in restored  # ריק ← השדה אינו נכתב, כמו בכל מסלול שכותב שם
    assert len(errors) == 1 and "בלי השם" in errors[0] and "'שם'" in errors[0]


class _TitleIndex(_Coll):
    """``sticky_notes`` עם אינדקס שם ייחודי בלוח, כמו ``ONE_TITLE_PER_BOARD_INDEX`` במונגו — כולל שם שנתפס
    **אחרי** הבדיקה: ``find_one`` אינו רואה את המסמך שמחכה, ו-``insert_one`` כן."""

    def __init__(self, taken_after_check):
        super().__init__()
        self.taken_after_check = taken_after_check

    def insert_one(self, doc):
        for other in [*self.docs, *self.taken_after_check]:
            if doc.get("title") and (other.get("board_id"), other.get("title")) == (doc.get("board_id"), doc["title"]):
                raise DuplicateKeyError("E11000 duplicate key error")
        return super().insert_one(doc)


def test_a_title_that_is_taken_between_the_check_and_the_insert_is_dropped_once():
    target = _db(OTHER)
    target.sticky_notes = _TitleIndex([{"board_id": "d" * 24, "title": "שם"}])
    note = {"board_name": "לוח עבודה", "board_id": "old", "content": "גוף", "title": "שם"}
    count, errors, _ = _restore(_service(target), _roundtrip([note]))

    assert count == 1
    assert "title" not in target.sticky_notes.docs[0]
    assert len(errors) == 1 and "בלי השם" in errors[0]


# -- פתקי ריפו -------------------------------------------------------------------


def _repo_note(**extra):
    return {"repo_name": "CodeBot", "repo_path": "docs/x.rst", "content": "פתק ריפו", "title": "שם ריפו",
            "mode": "screen", "position_x": 40, **extra}


def test_a_repo_note_comes_back_when_the_repo_is_mirrored():
    target = _db(OTHER)
    count, errors, _ = _restore(_service(target), _roundtrip([_repo_note()]))

    assert (count, errors) == (1, [])
    [doc] = target.sticky_notes.docs
    assert (doc["repo_name"], doc["repo_path"], doc["title"], doc["mode"], doc["position_x"]) == (
        "CodeBot", "docs/x.rst", "שם ריפו", "screen", 40,
    )
    assert "file_id" not in doc and "board_id" not in doc


def test_repo_notes_on_a_repo_that_is_not_mirrored_are_skipped_with_one_line():
    target = _db(OTHER, mirrors=("Other",))
    notes = [_repo_note(), _repo_note(content="עוד אחד")]
    count, errors, _ = _restore(_service(target), _roundtrip(notes))

    assert count == 0
    assert target.sticky_notes.docs == []
    assert errors == ["דילגתי על 2 פתקים על קבצים בריפו CodeBot: הריפו אינו ממורר כאן"]


def test_repo_notes_are_skipped_when_the_mirror_list_cannot_be_read():
    target = _db(OTHER)
    target.repo_metadata = _Mirrors(fails=True)
    count, errors, _ = _restore(_service(target), _roundtrip([_repo_note()]))

    assert count == 0
    assert len(errors) == 1 and "לא הצלחתי לבדוק אילו ריפואים ממוררים" in errors[0]


def test_a_repo_note_title_taken_on_the_same_file_comes_back_without_it():
    target = _db(OTHER)
    target.sticky_notes.docs.append(
        {"_id": "e" * 24, "user_id": OTHER, "repo_name": "CodeBot", "repo_path": "docs/x.rst", "content": "x",
         "title": "שם ריפו"}
    )
    count, errors, _ = _restore(_service(target), _roundtrip([_repo_note()]))

    assert count == 1
    assert "title" not in target.sticky_notes.docs[-1]
    assert len(errors) == 1 and "בלי השם" in errors[0]


def test_the_repo_file_cap_applies_to_a_restore():
    target = _db(OTHER)
    target.sticky_notes.docs.extend(
        {"_id": f"{i:024x}", "user_id": OTHER, "repo_name": "CodeBot", "repo_path": "docs/x.rst", "content": str(i)}
        for i in range(snt.MAX_NOTES_PER_REPO_FILE)
    )
    count, errors, _ = _restore(_service(target), _roundtrip([_repo_note()]))

    assert count == 0
    assert len(errors) == 1 and "התקרה" in errors[0]


# -- פתקים על קובץ גדול ----------------------------------------------------------


def test_a_large_file_note_survives_export_and_restore():
    source = _db()
    large_id = ObjectId()
    source.large_files.docs.append({"_id": large_id, "user_id": USER, "file_name": "big.md"})
    # כך הוובאפ שומר פתק על קובץ גדול: ``_resolve_scope`` מחפש רק ב-``code_snippets``, ולכן אין לו שם ואין scope.
    source.sticky_notes.docs.append(
        {"_id": "a" * 24, "user_id": USER, "file_id": str(large_id), "content": "פתק על קובץ גדול"}
    )
    exported = _roundtrip(_service(source)._export_sticky_notes(USER))
    assert exported[0]["file_name"] == "big.md"
    assert exported[0]["file_source"] == FILE_SOURCE_LARGE

    target = _db(OTHER)
    new_large = ObjectId()
    count, errors, _ = _restore(_service(target, large={"big.md": {"_id": new_large}}), exported)

    assert (count, errors) == (1, [])
    [doc] = target.sticky_notes.docs
    assert doc["file_id"] == str(new_large)
    # אותה צורה של פתק שהוובאפ יוצר על קובץ גדול — רק ``file_id``.
    assert "scope_id" not in doc and "file_name" not in doc


def test_the_export_finds_the_files_of_unnamed_notes_in_one_query_per_collection():
    """R8: השמות נמצאים בשאילתה אחת לכל אוסף, ולא שאילתה לכל פתק."""
    source = _db()
    for i in range(5):
        oid = ObjectId()
        source.large_files.docs.append({"_id": oid, "user_id": USER, "file_name": f"big{i}.md"})
        source.sticky_notes.docs.append({"_id": f"{i + 1:024x}", "user_id": USER, "file_id": str(oid), "content": str(i)})
    exported = _service(source)._export_sticky_notes(USER)

    assert {note["file_name"] for note in exported} == {f"big{i}.md" for i in range(5)}
    assert sum(1 for call in source.code_snippets.calls if call[0] == "find") == 1
    assert sum(1 for call in source.large_files.calls if call[0] == "find") == 1


def test_an_old_backup_note_is_found_by_its_file_id_when_restored_in_the_same_account():
    """גיבוי שנוצר לפני התיקון: פתק על קובץ גדול יצא בלי שם. בשחזור לאותו חשבון ה-``file_id`` הישן עוד קיים."""
    db = _db(USER)
    large_id = ObjectId()
    db.large_files.docs.append({"_id": large_id, "user_id": USER, "file_name": "big.md"})
    old_backup = [{"file_id": str(large_id), "content": "פתק ישן"}]
    count, errors, _ = _restore(_service(db, large={"big.md": {"_id": large_id}}), old_backup, user_id=USER)

    assert (count, errors) == (1, [])
    assert db.sticky_notes.docs[0]["file_id"] == str(large_id)


def test_a_note_whose_file_cannot_be_found_is_reported_and_not_dropped_silently():
    target = _db(OTHER)
    count, errors, _ = _restore(_service(target), [{"file_id": str(ObjectId()), "content": "יתום"}])

    assert count == 0
    assert len(errors) == 1 and "יתום" in errors[0]


def test_a_note_with_no_target_at_all_is_reported():
    count, errors, _ = _restore(_service(_db(OTHER)), [{"content": "בלי יעד"}])

    assert count == 0
    assert len(errors) == 1 and "בלי יעד" in errors[0]


# -- תקרות וקלט חיצוני -----------------------------------------------------------


def test_file_notes_respect_the_user_cap_in_a_restore():
    target = _db(OTHER)
    target.sticky_notes.docs.extend(
        {"_id": f"{i:024x}", "user_id": OTHER, "board_id": "d" * 24, "content": str(i)}
        for i in range(snt.MAX_NOTES_PER_USER)
    )
    note = {"file_name": "notes.md", "content": "עוד פתק"}
    count, errors, _ = _restore(_service(target, files={"notes.md": {"_id": ObjectId()}}), [note])

    assert count == 0
    assert len(errors) == 1 and "בחשבון" in errors[0]


def test_geometry_from_the_backup_goes_through_the_same_bounds_as_the_webapp():
    """ערך שאינו מספר שנשמר במסד היה מפיל את ``_as_note_response`` — ואיתו את כל הפתקים של הלוח."""
    target = _db(OTHER)
    note = {"board_name": "לוח עבודה", "content": "גוף", "position_x": "abc", "width": 99999, "height": {"x": 1}}
    count, errors, _ = _restore(_service(target), [note])

    assert (count, errors) == (1, [])
    doc = target.sticky_notes.docs[0]
    assert (doc["position_x"], doc["width"], doc["height"]) == (
        snt.NOTE_POSITION_X_BOUNDS[0], snt.NOTE_WIDTH_BOUNDS[2], snt.NOTE_HEIGHT_BOUNDS[0],
    )


def test_content_that_is_not_text_is_refused_not_written():
    target = _db(OTHER)
    count, errors, _ = _restore(_service(target), [{"board_name": "לוח עבודה", "content": {"$gt": ""}}])

    assert count == 0
    assert target.sticky_notes.docs == []
    assert len(errors) == 1 and "אינו טקסט" in errors[0]


def test_content_longer_than_the_cap_is_refused_not_truncated():
    target = _db(OTHER)
    long_content = "א" * (snt.MAX_NOTE_CHARS + 1)
    count, errors, _ = _restore(_service(target), [{"board_name": "לוח עבודה", "content": long_content}])

    assert count == 0
    assert target.sticky_notes.docs == []
    assert len(errors) == 1


def test_a_board_mode_from_the_backup_is_only_surface_or_screen():
    target = _db(OTHER)
    _restore(_service(target), [{"board_name": "לוח עבודה", "content": "גוף", "mode": "anchored"}])

    assert target.sticky_notes.docs[0]["mode"] == snt.DEFAULT_BOARD_MODE


# -- שרשורי תגובות ---------------------------------------------------------------


def _thread(*bodies, status=nt.STATUS_OPEN):
    comments = [
        {"id": str(ObjectId()), "author": nt.user_author(), "body": body, "created_at": NOW}
        for body in bodies
    ]
    return {
        "user_id": USER, "status": status, "comments": comments, "created_at": NOW,
        "resolved_by": nt.user_author() if status == nt.STATUS_RESOLVED else None,
        "resolved_at": NOW if status == nt.STATUS_RESOLVED else None,
        # מונים שגויים בכוונה — השחזור מחשב אותם מחדש מהתגובות.
        "comment_count": 999, "body_bytes": 1, "last_author_kind": "agent",
    }


def test_threads_come_back_with_their_note_and_their_counters_are_recomputed():
    source = _db()
    note_id = "a" * 24
    source.sticky_notes.docs.append(
        {"_id": note_id, "user_id": USER, "board_id": "d" * 24, "content": "פתק עם שרשור", "created_at": NOW}
    )
    source._threads.docs.append({**_thread("ראשונה", "שנייה"), "note_id": note_id})
    source._threads.docs.append({**_thread("סגור", status=nt.STATUS_RESOLVED), "note_id": note_id})
    exported = _roundtrip(_service(source)._export_sticky_notes(USER))
    assert "_id" not in exported[0]
    assert len(exported[0]["threads"]) == 2

    target = _db(OTHER)
    count, errors, stats = _restore(_service(target), exported)

    assert (count, errors, stats) == (1, [], {"note_threads": 2})
    new_note_id = target.sticky_notes.docs[0]["_id"]
    threads = sorted(target._threads.docs, key=lambda t: t["comment_count"])
    assert [t["note_id"] for t in threads] == [new_note_id, new_note_id]
    assert all(t["user_id"] == OTHER for t in threads)
    first = threads[0]
    assert (first["status"], first["comment_count"], first["last_author_kind"]) == (nt.STATUS_RESOLVED, 1, nt.AUTHOR_USER)
    assert first["body_bytes"] == nt.body_wire_bytes("סגור")
    assert first["revision"] == 1
    assert [c["body"] for c in threads[1]["comments"]] == ["ראשונה", "שנייה"]


def test_a_thread_that_breaks_a_cap_is_refused_whole_and_reported():
    target = _db(OTHER)
    too_many = {"status": nt.STATUS_OPEN, "comments": [
        {"id": str(ObjectId()), "author": nt.user_author(), "body": str(i), "created_at": NOW.isoformat()}
        for i in range(nt.MAX_COMMENTS_PER_THREAD + 1)
    ]}
    note = {"board_name": "לוח עבודה", "content": "גוף", "threads": [too_many]}
    count, errors, stats = _restore(_service(target), _roundtrip([note]))

    assert (count, stats) == (1, {"note_threads": 0})
    assert target._threads.docs == []
    assert len(errors) == 1 and "שרשורי תגובות" in errors[0] and "התקרה" in errors[0]


def test_the_threads_of_a_note_that_already_exists_are_not_written_twice():
    target = _db(OTHER)
    note = {"board_name": "לוח עבודה", "content": "גוף", "threads": [_roundtrip(_thread("תגובה"))]}
    _restore(_service(target), _roundtrip([note]))
    count, errors, stats = _restore(_service(target), _roundtrip([note]))

    assert (count, errors, stats) == (0, [], {"note_threads": 0})
    assert len(target._threads.docs) == 1


def test_the_export_reads_all_threads_in_one_query():
    source = _db()
    for i in range(4):
        note_id = f"{i + 1:024x}"
        source.sticky_notes.docs.append({"_id": note_id, "user_id": USER, "board_id": "d" * 24, "content": str(i)})
        source._threads.docs.append({**_thread(f"t{i}"), "note_id": note_id})
    exported = _service(source)._export_sticky_notes(USER)

    assert all(len(note["threads"]) == 1 for note in exported)
    assert sum(1 for call in source._threads.calls if call[0] == "find") == 1


def test_a_database_failure_reading_threads_fails_the_export():
    """כשל מסד בקריאת השרשורים מכשיל את הגיבוי, ולא מייצא את הפתקים בלעדיהם: גיבוי חלקי שמדווח כהצלחה היה גורם
    לגיבוי המתוזמן לנקות גיבויים ישנים ושלמים בגללו."""
    from pymongo.errors import PyMongoError

    source = _db()
    source.sticky_notes.docs.append({"_id": "a" * 24, "user_id": USER, "board_id": "d" * 24, "content": "גוף"})

    class _Down(_Coll):
        def find(self, query, projection=None):
            raise PyMongoError("down")

    source._threads = _Down()
    with pytest.raises(PyMongoError):
        _service(source)._export_sticky_notes(USER)


def test_a_bug_reading_threads_fails_the_export_instead_of_dropping_every_note():
    """כל חריגה שאינה כשל מסד היא באג: עד היום ה-``except`` הגורף של הייצוא היה מחזיר רשימה ריקה —
    גיבוי בלי אף פתק שמדווח כהצלחה."""
    source = _db()
    source.sticky_notes.docs.append({"_id": "a" * 24, "user_id": USER, "board_id": "d" * 24, "content": "גוף"})

    class _Broken(_Coll):
        def find(self, query, projection=None):
            raise TypeError("bug")

    source._threads = _Broken()
    with pytest.raises(TypeError):
        _service(source)._export_sticky_notes(USER)


# -- זהות הפתק: שני פתקים עם אותו גוף, שחזור חוזר, שחזור לאותו חשבון ---------------------


def test_two_notes_with_the_same_body_on_the_same_board_both_come_back():
    """עד דצמבר 2026 הכפילות נבדקה לפי גוף ויעד בלבד, והפתק השני — עם השם שלו — דולג בשקט."""
    source = _db()
    for i, title in enumerate(("ראשון", "שני")):
        source.sticky_notes.docs.append(
            {"_id": f"{i + 1:024x}", "user_id": USER, "board_id": "d" * 24, "content": "", "title": title}
        )
    exported = _roundtrip(_service(source)._export_sticky_notes(USER))
    assert [note["backup_id"] for note in exported] == ["0" * 23 + "1", "0" * 23 + "2"]

    target = _db(OTHER)
    count, errors, _ = _restore(_service(target), exported)

    assert (count, errors) == (2, [])
    assert sorted(doc["title"] for doc in target.sticky_notes.docs) == ["ראשון", "שני"]
    assert {doc["restored_from"] for doc in target.sticky_notes.docs} == {"0" * 23 + "1", "0" * 23 + "2"}


def test_a_repeat_restore_fills_in_only_the_threads_that_did_not_make_it():
    note = {"backup_id": "a" * 24, "board_name": "לוח עבודה", "content": "גוף", "threads": [
        _roundtrip({**_thread("ראשון"), "backup_id": "1" * 24}),
        _roundtrip({**_thread("שני"), "backup_id": "2" * 24}),
    ]}
    target = _db(OTHER)

    class _FailsOnce(_Coll):
        def insert_one(self, doc):
            from pymongo.errors import PyMongoError
            if doc.get("restored_from") == "2" * 24 and not getattr(self, "failed", False):
                self.failed = True
                raise PyMongoError("blip")
            return super().insert_one(doc)

    target._threads = _FailsOnce()
    count, errors, stats = _restore(_service(target), _roundtrip([note]))
    assert (count, stats) == (1, {"note_threads": 1})
    assert len(errors) == 1 and "הכתיבה נכשלה" in errors[0]

    count, errors, stats = _restore(_service(target), _roundtrip([note]))
    assert (count, errors, stats) == (0, [], {"note_threads": 1})
    assert sorted(t["restored_from"] for t in target._threads.docs) == ["1" * 24, "2" * 24]

    count, errors, stats = _restore(_service(target), _roundtrip([note]))
    assert (count, errors, stats) == (0, [], {"note_threads": 0})
    assert len(target.sticky_notes.docs) == 1 and len(target._threads.docs) == 2


def test_restoring_into_the_same_account_leaves_the_original_note_alone():
    """הפתק המקורי עוד קיים (אותו ``_id``): השחזור אינו כותב עותק — גם אם הגוף נערך מאז הגיבוי — ואינו מכפיל את
    השרשורים שעליו."""
    db = _db(USER)
    note_id = "a" * 24
    db.sticky_notes.docs.append({"_id": note_id, "user_id": USER, "board_id": "d" * 24, "content": "גוף"})
    db._threads.docs.append({**_thread("תגובה"), "_id": "1" * 24, "note_id": note_id})
    exported = _roundtrip(_service(db)._export_sticky_notes(USER))
    db.sticky_notes.docs[0]["content"] = "גוף שנערך אחרי הגיבוי"

    count, errors, stats = _restore(_service(db), exported, user_id=USER)

    assert (count, errors, stats) == (0, [], {"note_threads": 0})
    assert len(db.sticky_notes.docs) == 1 and len(db._threads.docs) == 1


def test_an_identity_repeated_in_the_backup_is_reported_and_its_threads_stay_off_the_first_note():
    """הייצוא כותב כל ``_id`` פעם אחת. עד דצמבר 2026 הפתק השני עם אותה זהות נבלע בשקט, והשרשורים שלו נכתבו על
    הפתק הראשון — כאילו שניהם אותו פתק."""
    first = {"backup_id": "a" * 24, "board_name": "לוח עבודה", "content": "ראשון",
             "threads": [_roundtrip({**_thread("של הראשון"), "backup_id": "1" * 24})]}
    second = {"backup_id": "a" * 24, "board_name": "לוח עבודה", "content": "שני",
              "threads": [_roundtrip({**_thread("של השני"), "backup_id": "2" * 24})]}
    target = _db(OTHER)
    count, errors, stats = _restore(_service(target), _roundtrip([first, second]))

    assert (count, stats) == (1, {"note_threads": 1})
    assert [doc["content"] for doc in target.sticky_notes.docs] == ["ראשון"]
    assert [t["comments"][0]["body"] for t in target._threads.docs] == ["של הראשון"]
    assert len(errors) == 1 and "שני" in errors[0] and "יותר מפעם אחת" in errors[0]


def test_a_thread_repeated_inside_one_note_is_reported_by_name():
    note = {"backup_id": "a" * 24, "board_name": "לוח עבודה", "content": "גוף", "threads": [
        _roundtrip({**_thread("א"), "backup_id": "1" * 24}),
        _roundtrip({**_thread("ב"), "backup_id": "1" * 24}),
    ]}
    target = _db(OTHER)
    count, errors, stats = _restore(_service(target), _roundtrip([note]))

    assert (count, stats) == (1, {"note_threads": 1})
    assert len(errors) == 1 and "מופיע בגיבוי פעמיים" in errors[0]


def test_an_old_backup_without_identities_is_still_deduplicated_by_body():
    target = _db(OTHER)
    note = {"board_name": "לוח עבודה", "content": "גוף"}
    _restore(_service(target), [note])
    count, errors, _ = _restore(_service(target), [note])

    assert (count, errors) == (0, [])
    assert len(target.sticky_notes.docs) == 1


def test_a_note_from_a_new_backup_does_not_duplicate_one_restored_from_an_old_backup():
    """פתק ששוחזר פעם מגיבוי ישן (בלי ``restored_from``) נושא את הגוף **ואת זמן היצירה** של המקור — השחזור תמיד
    העתיק אותו — ולכן הגיבוי החדש של אותו פתק אינו מכפיל אותו."""
    target = _db(OTHER)
    created = NOW.isoformat()
    _restore(_service(target), [{"board_name": "לוח עבודה", "content": "גוף", "created_at": created}])
    count, errors, _ = _restore(_service(target), [
        {"backup_id": "a" * 24, "board_name": "לוח עבודה", "content": "גוף", "created_at": created},
    ])

    assert (count, errors) == (0, [])
    assert len(target.sticky_notes.docs) == 1


def test_a_local_note_with_the_same_body_does_not_swallow_a_note_from_the_backup():
    """עד דצמבר 2026 פתק מקומי אחר עם אותו גוף על אותו יעד — למשל פתק ריק על לוח ברירת המחדל — הספיק כדי שפתק
    מהגיבוי, עם זהות, ידולג בשקט. בלי אותו זמן יצירה, זה אינו אותו פתק."""
    target = _db(OTHER)
    target.sticky_notes.docs.append(
        {"_id": "e" * 24, "user_id": OTHER, "board_id": "d" * 24, "content": "", "created_at": NOW}
    )
    note = {"backup_id": "a" * 24, "board_name": "לוח עבודה", "content": "", "title": "מהגיבוי",
            "created_at": "2025-03-01T08:00:00+00:00"}
    count, errors, _ = _restore(_service(target), _roundtrip([note]))

    assert (count, errors) == (1, [])
    assert sorted(doc.get("title", "") for doc in target.sticky_notes.docs) == ["", "מהגיבוי"]


# -- גיבוי שהשחזור לא יקבל — נכשל בייצוא --------------------------------------------


def _export_service(db):
    # כל מה שהייצוא קורא: קריאה שנכשלת מפילה אותו, ולכן גם החלקים שהטסטים כאן לא בודקים חייבים להיות בדמה
    db.user_collections, db.collection_items = _Coll(), _Coll()
    db.file_bookmarks, db.user_preferences = _Coll(), _Coll()
    manager = SimpleNamespace(
        db=db,
        iter_latest_active_snippets=lambda uid, projection=None: iter(()),
        iter_latest_active_large_files=lambda uid, projection=None: iter(()),
        read_drive_prefs=lambda uid, *, owner: {},
    )
    return PersonalBackupService(manager)


def test_an_export_that_restore_would_refuse_fails_loudly(monkeypatch):
    import services.personal_backup_service as pbs

    db = _db()
    db.sticky_notes.docs.append({"_id": "a" * 24, "user_id": USER, "board_id": "d" * 24, "content": "א" * 400})
    monkeypatch.setattr(pbs, "MAX_SINGLE_FILE_SIZE", 300)

    with pytest.raises(pbs.BackupNotRestorable, match="metadata/sticky_notes.json"):
        _export_service(db).export_user_data(USER)


@pytest.mark.parametrize("limit", ["MAX_UNCOMPRESSED_SIZE", "MAX_RESTORE_ZIP_SIZE"])
def test_the_total_and_zip_limits_of_restore_apply_to_the_export(monkeypatch, limit):
    import services.personal_backup_service as pbs

    db = _db()
    db.sticky_notes.docs.append({"_id": "a" * 24, "user_id": USER, "board_id": "d" * 24, "content": "גוף"})
    monkeypatch.setattr(pbs, limit, 100)

    with pytest.raises(pbs.BackupNotRestorable):
        _export_service(db).export_user_data(USER)


def test_an_export_within_the_limits_restores_whole():
    import zipfile as _zipfile

    db = _db()
    db.sticky_notes.docs.append({"_id": "a" * 24, "user_id": USER, "board_id": "d" * 24, "content": "גוף", "title": "שם"})
    buffer = _export_service(db).export_user_data(USER)
    with _zipfile.ZipFile(buffer) as zf:
        assert "metadata/sticky_notes.json" in zf.namelist()

    target = _db(OTHER)
    restored = _service(target).restore_user_data(OTHER, buffer.getvalue())
    assert restored["ok"] and restored["restored"]["sticky_notes"] == 1, restored["errors"]
    assert target.sticky_notes.docs[0]["title"] == "שם"
