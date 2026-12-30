"""גיבוי שחסר בו מידע הוא גיבוי שנכשל: כשל בקריאה של כל חלק מפיל את הייצוא, אצל כל מי שמשתמש בו.

**מה נשבר.** קריאה שנכשלה באוספים, בסימניות, בלוחות, בפתקים או בהעדפות החזירה חלק ריק, והגיבוי דווח כהצלחה. ואחרי כל גיבוי שהצליח רץ ניקוי: קריאה שנכשלת בכל ריצה הייתה דוחקת בהדרגה את הגיבויים השלמים, עד שלא נשאר אף אחד.

``_BreakableDB`` הוא ``_fake_mongo`` שבו קולקציה אחת מפסיקה לענות. ``CollectionsManager`` ו-``BookmarksManager`` אמיתיים: הם תופסים את הכשל בעצמם ומחזירים ``ok: False``, וזה חלק ממה שנבדק.
"""

from __future__ import annotations

import json
import sys
import zipfile
from types import SimpleNamespace

import pytest
from bson import ObjectId
from flask import Flask
from pymongo.errors import AutoReconnect

from _fake_mongo import FakeDB

USER = 77


class _Down:
    """קולקציה שכל קריאה ממנה נכשלת, החל מהקריאה ה-``after`` (מ-0)."""

    def __init__(self, real, after=0):
        self._real = real
        self._left = after

    def _read(self, name):
        def _call(*args, **kwargs):
            if self._left > 0:
                self._left -= 1
                return getattr(self._real, name)(*args, **kwargs)
            raise AutoReconnect("primary stepped down")

        return _call

    def __getattr__(self, name):
        if name in {"find", "find_one", "aggregate", "count_documents"}:
            return self._read(name)
        return getattr(self._real, name)


class _BreakableDB:
    def __init__(self):
        self._real = FakeDB()
        self.down = {}

    def __getitem__(self, name):
        return self.down.get(name) or self._real[name]

    def __getattr__(self, name):
        return self[name]

    def take_down(self, name, after=0):
        self.down[name] = _Down(self._real[name], after)


class _Manager:
    def __init__(self, db):
        from database.repository import Repository

        self.db = db
        self._repo = Repository(SimpleNamespace(db=db))
        self.read_drive_prefs = self._repo.read_drive_prefs

    def iter_latest_active_snippets(self, user_id, projection=None):
        return iter([{"file_name": "a.py", "code": "print(1)"}])

    def iter_latest_active_large_files(self, user_id, projection=None):
        return iter(())


@pytest.fixture
def account():
    """חשבון עם פריט אחד מכל סוג."""
    db = _BreakableDB()
    collection, board, note = ObjectId(), ObjectId(), ObjectId()
    db.user_collections.insert_one({"_id": collection, "user_id": USER, "name": "אוסף", "is_active": True, "mode": "manual"})
    db.collection_items.insert_one({"collection_id": collection, "user_id": USER, "source": "regular", "file_name": "a.py"})
    db.file_bookmarks.insert_one({"user_id": USER, "file_id": "f", "file_name": "a.py", "file_path": "a.py", "line_number": 3, "note": "כאן"})
    db.note_boards.insert_one({"_id": board, "user_id": USER, "name": "לוח", "order": 1})
    db.sticky_notes.insert_one({"_id": note, "user_id": USER, "board_id": str(board), "content": "פתק"})
    db.user_preferences.insert_one({"user_id": USER, "attention_settings": {"enabled": True}})
    db.users.insert_one({"user_id": USER, "webapp_drive_prefs": {"schedule_key": "weekly"}})
    return db


def _export(db):
    from services.personal_backup_service import PersonalBackupService

    buffer = PersonalBackupService(_Manager(db)).export_user_data(USER)
    with zipfile.ZipFile(buffer) as zf:
        return {name: json.loads(zf.read(name)) for name in zf.namelist() if name.endswith(".json")}


def test_a_healthy_account_exports_every_part(account):
    """הצד התקין: בלי זה גם ייצוא שתמיד נופל היה עובר את כל הבדיקות שמתחת."""
    out = _export(account)
    assert out["backup_info.json"]["collections_count"] == out["backup_info.json"]["bookmarks_count"] == 1
    assert [item["file_name"] for item in out["metadata/collections.json"]["items"]] == ["a.py"]
    assert out["metadata/note_boards.json"][0]["name"] == out["metadata/sticky_notes.json"][0]["board_name"] == "לוח"
    assert out["metadata/preferences.json"]["attention_settings"] == {"enabled": True}
    assert out["metadata/drive_prefs.json"] == {"schedule_key": "weekly"}


@pytest.mark.parametrize(
    ("collection", "after"),
    [
        ("user_collections", 0),
        # הרשימה והספירה נקראו, וקריאת האוסף עצמו לפני הפריטים שלו נכשלת
        ("user_collections", 2),
        ("collection_items", 0),
        ("file_bookmarks", 0),
        ("note_boards", 0),
        # הלוחות עצמם נקראו, ורק קריאת השמות בשביל הפתקים נכשלת
        ("note_boards", 1),
        ("sticky_notes", 0),
        ("user_preferences", 0),
        ("users", 0),
    ],
)
def test_a_part_that_cannot_be_read_fails_the_whole_export(account, collection, after):
    from services.personal_backup_service import BackupReadFailed

    account.take_down(collection, after)
    with pytest.raises((AutoReconnect, BackupReadFailed)):
        _export(account)


def test_without_a_database_there_is_no_backup():
    from services.personal_backup_service import BackupReadFailed

    with pytest.raises(BackupReadFailed):
        _export(None)


def test_a_collection_deleted_between_the_two_reads_is_not_a_failure(account, monkeypatch):
    """האוסף היה ברשימה ונמחק לפני שהפריטים שלו נקראו. הוא לא בגיבוי — גם לא כאוסף ריק — וכל השאר כן."""
    from database.collections_manager import CollectionsManager

    second = ObjectId()
    account.user_collections.insert_one({"_id": second, "user_id": USER, "name": "נמחק", "is_active": True, "mode": "manual"})
    real = CollectionsManager.list_collections

    def _list_then_delete(self, *args, **kwargs):
        result = real(self, *args, **kwargs)
        account.user_collections.delete_one({"_id": second})
        return result

    monkeypatch.setattr(CollectionsManager, "list_collections", _list_then_delete)

    collections = _export(account)["metadata/collections.json"]
    assert [c["name"] for c in collections["collections"]] == ["אוסף"]
    assert len(collections["items"]) == 1


# --- שלושת הקוראים ---


@pytest.fixture
def callers(account, monkeypatch, tmp_path):
    import services.google_drive_service as gds
    import webapp.backup_api as backup_api
    import webapp.backup_scheduler as bs

    manager = _Manager(account)
    uploads = []
    monkeypatch.setitem(sys.modules, "database", SimpleNamespace(db=manager))
    monkeypatch.setattr(backup_api, "_get_db", lambda: manager)
    monkeypatch.setattr(bs, "DISK_BACKUP_DIR", str(tmp_path))
    monkeypatch.setattr(gds, "check_connection", lambda uid, *, owner: gds.ConnectionCheck(gds.CONNECTION_OK))
    monkeypatch.setattr(gds, "upload_bytes_outcome", lambda *a, **k: uploads.append(a) or gds.UploadOutcome(None))
    app = Flask(__name__)
    app.secret_key = "test"
    app.register_blueprint(backup_api.backup_bp)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = USER
    return SimpleNamespace(bs=bs, client=client, uploads=uploads, folder=tmp_path)


def test_the_download_the_disk_and_drive_all_report_a_failure(callers, account):
    c = callers
    # הפתקים נפלו; כל השאר תקין
    account.take_down("sticky_notes")

    download = c.client.get("/api/backup/export")
    assert (download.status_code, download.get_json()["ok"]) == (500, False)
    assert c.bs.trigger_disk_backup_now(USER) == {"ok": False}
    assert list(c.folder.iterdir()) == []
    assert c.bs.trigger_drive_backup_now(USER) == {"ok": False, "failure": "exception"}
    assert c.uploads == []


def test_a_backup_that_failed_never_cleans_the_whole_ones_from_the_disk(callers, account, monkeypatch):
    """הסיבה שהשלב הזה קודם לניקוי: גיבוי חסר שנחשב להצלחה היה מפעיל אותו."""
    import os

    c = callers
    monkeypatch.setattr(c.bs, "DISK_BACKUP_MAX_PER_USER", 1)
    whole = [c.folder / f"webapp_backup_{USER}_{n}.zip" for n in range(3)]
    for path in whole:
        path.write_bytes(b"PK")
        os.utime(path, (1, 1))
    account.take_down("note_boards")

    c.bs.trigger_disk_backup_now(USER)

    assert all(path.exists() for path in whole)
