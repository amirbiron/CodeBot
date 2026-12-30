"""ה-ZIP כולו, הלוך וחזור, מול מונגו אמיתי: חשבון עם פריטים מכל סוג, גיבוי, שחזור למסד **ריק**, והשוואה.

הבדיקות האחרות של השחזור בודקות חלק אחד בכל פעם, ומעבירות אותו מהייצוא לשחזור ישירות. כאן עובר ה-ZIP עצמו, דרך ``export_user_data`` ו-``restore_user_data``, ולכן נבדק גם מה שביניהם: הסדר (לוחות לפני פתקים, קבצים לפני סימניות), השיוך של כל דבר למזהים חדשים, ויצירת הלוחות.

**ההשוואה היא בין שני גיבויים:** זה שיצא מהחשבון המקורי, וזה שיוצא מהחשבון המשוחזר. כל מה שהייצוא שומר נבדק, בלי רשימת שדות שמתיישנת. מוחרגים רק מזהים וזמני עדכון, שמשתנים בכוונה — וכל אחד מהם כתוב כאן בשמו.

רץ כש-``MONGODB_URL`` מצביע לשרת נגיש (``mongo_reachable``, כמו ב-``tests/test_personal_backup_restore_mongo.py``). ב-CI של ה-PR הוא מדלג.
"""

from __future__ import annotations

import json
import types
import zipfile
from datetime import datetime, timedelta, timezone
from io import BytesIO

import pytest

pytest.importorskip("pymongo")

import note_threads as nt  # noqa: E402
from _note_threads_harness import insert_board, insert_note, mongo_reachable, temp_database  # noqa: E402
from database.collections_manager import CollectionsManager  # noqa: E402
from database.manager import DatabaseManager  # noqa: E402
from database.models import CodeSnippet, LargeFile  # noqa: E402
from database.repository import Repository  # noqa: E402
from services.personal_backup_service import PersonalBackupService  # noqa: E402

pytestmark = pytest.mark.skipif(not mongo_reachable(), reason="דורש MONGODB_URL עם שרת מונגו נגיש")

USER = 6001
TARGET = 6002
THEN = datetime(2026, 3, 1, 9, 30, tzinfo=timezone.utc)


class _Manager:
    """``DatabaseManager`` מעל מסד זמני: המתודות שלו רצות כמו שהן, ו-``Repository`` אמיתי מאחוריהן."""

    def __init__(self, db):
        self.db = db
        self.collection = db.code_snippets
        self.large_files_collection = db.large_files
        self._db_connected = True
        self._repo = Repository(self)

    def _get_repo(self):
        return self._repo

    def __getattr__(self, name):
        attr = getattr(DatabaseManager, name, None)
        if isinstance(attr, property):
            return attr.fget(self)
        if callable(attr):
            return types.MethodType(attr, self)
        return getattr(self._repo, name)


@pytest.fixture
def source():
    with temp_database("ck_full_backup_src_") as db:
        yield _Manager(db)


@pytest.fixture
def target():
    with temp_database("ck_full_backup_dst_") as db:
        yield _Manager(db)


def _fill(manager):
    """חשבון עם מה שמשתמש אמיתי מחזיק. מה שיש לו כותב בקוד נכתב דרכו."""
    db = manager.db
    for name, code in (("main.py", "print('v1')"), ("main.py", "print('v2 — עברית')"), ("docs/readme.md", "# כותרת\n\nטקסט"), ("empty.txt", "x")):
        assert manager.save_code_snippet(CodeSnippet(user_id=USER, file_name=name, code=code, programming_language="python", description=f"תיאור {name}", tags=["א", "b"]))
    db.code_snippets.update_many({"file_name": "docs/readme.md"}, {"$set": {"is_favorite": True, "is_pinned": True, "pin_order": 2}})
    assert manager.save_large_file(LargeFile(user_id=USER, file_name="big.log", content="שורה\n" * 5000, programming_language="text", file_size=0, lines_count=0))

    collections = CollectionsManager(db)
    active = collections.create_collection(user_id=USER, name="פרויקט", description="מה שעובדים עליו", icon="📦", is_favorite=True)["collection"]["id"]
    assert collections.create_folder(USER, active, "קוד")["ok"]
    assert collections.add_items(USER, active, [
        {"source": "regular", "file_name": "main.py", "folder": "קוד", "note": "הראשי", "tags": ["🔥"], "pinned": True, "custom_order": 1},
        {"source": "large", "file_name": "big.log", "custom_order": 2},
    ])["ok"]
    archived = collections.create_collection(user_id=USER, name="ישן")["collection"]["id"]
    assert collections.update_collection(USER, archived, is_archived=True)["ok"]

    main_id = str(db.code_snippets.find_one({"file_name": "main.py", "version": 2})["_id"])
    base = {"user_id": USER, "file_id": main_id, "file_name": "main.py", "file_path": "main.py", "line_text_preview": "print", "valid": True, "created_at": THEN, "updated_at": THEN}
    db.file_bookmarks.insert_many([
        {**base, "line_number": 1, "note": "כאן", "color": "green"},
        {**base, "line_number": 1000001, "note": "", "color": "yellow", "anchor_id": "intro", "anchor_text": "מבוא", "anchor_type": "md_heading"},
    ])

    default = insert_board(db, USER, "הלוח שלי")
    db.note_boards.update_one({"name": "הלוח שלי"}, {"$set": {"is_default": True, "is_pinned": True}})
    work = insert_board(db, USER, "עבודה")
    empty = insert_board(db, USER, "ריק")
    for order, board in enumerate((default, work, empty)):
        db.note_boards.update_one({"name": {"$in": [["הלוח שלי", "עבודה", "ריק"][order]]}}, {"$set": {"order": order, "created_at": THEN, "updated_at": THEN}})
    insert_note(db, USER, content="על ברירת המחדל", board_id=default, minutes=1)
    talk = insert_note(db, USER, content="עם שרשור", title="שיחה", board_id=work, minutes=2)
    insert_note(db, USER, content="על קובץ", file_id=main_id, file_name="main.py", scope_id=f"user:{USER}:file:main.py", minutes=3)
    threads = db[nt.NOTE_THREADS_COLLECTION]
    opened = nt.create_thread(threads, user_id=USER, note_id=talk, author=nt.user_author(), body="שאלה", now=THEN)
    agent = nt.agent_author(client="claude-code", working_on="הגיבוי")
    nt.add_comment(threads, user_id=USER, note_id=talk, thread_id=opened["thread_id"], author=agent, body="תשובה", now=THEN + timedelta(minutes=5))

    db.user_preferences.insert_one({"user_id": USER, "attention_settings": {"enabled": True, "max_items_per_group": 7}})
    db.users.insert_one({"user_id": USER, "webapp_drive_tokens": {"access_token": "a"}, "webapp_drive_prefs": {"schedule_key": "weekly", "schedule_next_at": THEN.isoformat(), "keep_backups": 14, "last_backup_at": THEN.isoformat(), "backup_folder_id": "f"}})


def _backup(manager, user_id):
    return PersonalBackupService(manager).export_user_data(user_id).getvalue()


def _unpack(raw):
    with zipfile.ZipFile(BytesIO(raw)) as zf:
        return {name: json.loads(zf.read(name)) if name.endswith(".json") and not name.startswith(("files/", "large_files/")) else zf.read(name).decode("utf-8") for name in zf.namelist()}


#: מה שמשתנה בכוונה בכל שחזור: מזהים שהמסד מקצה, המשתמש, וזמן העדכון. ``slug`` נגזר מהשם בחשבון היעד.
_NEW_ON_EVERY_RESTORE = {"id", "_collection_id", "collection_id", "user_id", "file_id", "scope_id", "board_id", "backup_id", "restored_from", "updated_at", "slug"}


def _comparable(value, extra=()):
    skip = _NEW_ON_EVERY_RESTORE | set(extra)
    if isinstance(value, dict):
        return {key: _comparable(item, extra) for key, item in value.items() if key not in skip}
    if isinstance(value, list):
        return [_comparable(item, extra) for item in value]
    return value


def _by(rows, *keys):
    return sorted(rows, key=lambda row: [str(row.get(key)) for key in keys])


def test_a_whole_backup_restored_to_an_empty_database_is_the_same_account(source, target):
    _fill(source)
    raw = _backup(source, USER)
    original = _unpack(raw)
    target.db.users.insert_one({"user_id": TARGET, "webapp_drive_tokens": {"access_token": "b"}})

    result = PersonalBackupService(target).restore_user_data(TARGET, raw)

    assert result["ok"] and result["errors"] == []
    restored = _unpack(_backup(target, TARGET))

    # הקבצים עצמם, בית לבית — הגרסה האחרונה של כל אחד
    contents = [name for name in original if name.startswith(("files/", "large_files/"))]
    assert len(contents) == 4 and original["files/main.py"] == "print('v2 — עברית')"
    assert {name: restored[name] for name in contents} == {name: original[name] for name in contents}
    # הגרסאות לא בגיבוי, ולכן בחשבון חדש כל קובץ מתחיל מגרסה 1
    for part in ("regular_files", "large_files"):
        assert _comparable(restored["metadata/files.json"][part], ["version"]) == _comparable(original["metadata/files.json"][part], ["version"])

    before, after = original["metadata/collections.json"], restored["metadata/collections.json"]
    assert _comparable(_by(after["collections"], "name"), ["created_at"]) == _comparable(_by(before["collections"], "name"), ["created_at"])
    assert _comparable(_by(after["items"], "file_name"), ["added_at"]) == _comparable(_by(before["items"], "file_name"), ["added_at"])

    assert _comparable(_by(restored["metadata/bookmarks.json"], "line_number")) == _comparable(_by(original["metadata/bookmarks.json"], "line_number"))

    # לוח ברירת המחדל קיים כבר בחשבון היעד ושומר על השם שלו; כל השאר נוצרים, באותו סדר
    boards = [b for b in restored["metadata/note_boards.json"] if not b["is_default"]]
    assert [b["name"] for b in boards] == ["עבודה", "ריק"]
    assert [b["created_at"] for b in boards] == [b["created_at"] for b in original["metadata/note_boards.json"] if not b["is_default"]]
    assert [b["is_pinned"] for b in restored["metadata/note_boards.json"] if b["is_default"]] == [True]

    notes_before, notes_after = _by(original["metadata/sticky_notes.json"], "content"), _by(restored["metadata/sticky_notes.json"], "content")
    assert [n["content"] for n in notes_after] == ["על ברירת המחדל", "על קובץ", "עם שרשור"]
    for old, new in zip(notes_before, notes_after):
        for field in ("content", "title", "color", "created_at", "file_name"):
            assert new.get(field) == old.get(field), (old["content"], field)
    assert notes_after[2]["board_name"] == "עבודה"
    thread_before, thread_after = notes_before[2]["threads"], notes_after[2]["threads"]
    assert [[c["body"] for c in t["comments"]] for t in thread_after] == [[c["body"] for c in t["comments"]] for t in thread_before] == [["שאלה", "תשובה"]]

    assert _comparable(restored["metadata/preferences.json"]) == _comparable(original["metadata/preferences.json"])
    # מהעדפות Drive רק שתי הבחירות
    drive = restored["metadata/drive_prefs.json"]
    assert (drive.pop("schedule_key"), drive.pop("keep_backups")) == ("weekly", 14)
    assert datetime.fromisoformat(drive.pop("schedule_next_at")) > datetime.now(timezone.utc) + timedelta(days=6)
    assert drive == {"consecutive_failures": 0}

    counts = {key: value for key, value in original["backup_info.json"].items() if key.endswith("_count")}
    assert {key: value for key, value in restored["backup_info.json"].items() if key.endswith("_count")} == counts
