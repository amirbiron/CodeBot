"""שחזור פתקים ושרשורים מגיבוי — מול מונגו אמיתי.

מה שהדמה ב-``tests/test_personal_backup_restore_notes.py`` אינה יכולה להוכיח:

- **שרשור שנכתב בכותבים האמיתיים** (``create_thread``, ``add_comment``, ``resolve_thread``, ``delete_comment``)
  חוזר מהגיבוי באותה צורה ועם אותם מונים — ``restore_threads`` מחשב אותם מחדש, והם חייבים להתאים למה שהכותבים
  שמרו.
- **האינדקס הייחודי האמיתי** של השם בלוח ובקובץ בריפו (``ensure_title_index``, ``ensure_repo_title_index``):
  פתק ששמו כבר תפוס חוזר בלי השם, גם כשהבדיקה המקדימה לא ראתה את ההתנגשות והמסד הוא שדחה
  (``DuplicateKeyError`` של pymongo, ולא חריגה שהדמה המציאה).

**הדילוג — כמו בכל קובץ שנשען על ``_note_threads_harness``** (``tests/test_note_archive_mongo.py`` ועוד):
``mongo_reachable``, שמדלג רק על ``ServerSelectionTimeoutError`` / ``ConnectionFailure`` ומעלה כל חריגה אחרת.
לא "``MONGODB_URL`` ריק" לבדו, כפי ש-``TESTING-PATTERNS.md`` T4 ממליץ: ``tests/conftest.py`` מגדיר אותו תמיד לערך
דמה (``setdefault``), ובג'וב ``unit-tests`` הוא מצביע על מארח שאינו נפתר — ושם הקובץ היה נכשל במקום לדלג.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

pytest.importorskip("pymongo")

from bson import ObjectId  # noqa: E402

import note_threads as nt  # noqa: E402
import sticky_notes_target as snt  # noqa: E402
from _note_threads_harness import insert_board, insert_note, mongo_reachable, temp_database  # noqa: E402
from services import personal_backup_service as pbs  # noqa: E402

pytestmark = pytest.mark.skipif(not mongo_reachable(), reason="דורש MONGODB_URL עם שרת מונגו נגיש")

USER = 501
OTHER = 502
NOW = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def db():
    with temp_database("ck_backup_restore_") as database:
        yield database


def _service(db):
    """``DatabaseManager`` מדומה מעל מסד אמיתי — ``get_file`` / ``get_large_file`` באותן שאילתות של ``Repository``."""
    return pbs.PersonalBackupService(SimpleNamespace(
        db=db,
        get_file=lambda uid, name: db.code_snippets.find_one(
            {"user_id": uid, "file_name": name, "is_active": True}, sort=[("version", -1)]
        ),
        get_large_file=lambda uid, name: db.large_files.find_one(
            {"user_id": uid, "file_name": name, "is_active": True}
        ),
    ))


def _export(db, user_id=USER):
    return json.loads(json.dumps(_service(db)._export_sticky_notes(user_id), ensure_ascii=False, default=str))


def _restore(db, notes, user_id=OTHER):
    errors: list[str] = []
    stats: dict[str, int] = {}
    count = _service(db)._restore_sticky_notes(user_id, notes, errors, stats=stats)
    return count, errors, stats


def test_threads_written_by_the_real_writers_come_back_with_the_same_shape(db):
    board = insert_board(db, USER, "לוח")
    note = insert_note(db, USER, content="פתק עם שרשורים", board_id=board)
    coll = db[nt.NOTE_THREADS_COLLECTION]
    agent = nt.agent_author(client="claude-code", working_on="הגיבוי")

    first = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="שאלה", now=NOW)
    nt.add_comment(coll, user_id=USER, note_id=note, thread_id=first["thread_id"], author=agent, body="תשובה", now=NOW)
    nt.resolve_thread(coll, user_id=USER, note_id=note, thread_id=first["thread_id"], author=agent, body="סגור", now=NOW)
    second = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="ימחק", now=NOW)
    nt.delete_comment(coll, user_id=USER, note_id=note, thread_id=second["thread_id"], comment_id=second["comment_id"])
    before = {row["comments"][0].get("body", ""): row for row in coll.find({"note_id": note})}

    exported = _export(db)
    insert_board(db, OTHER, "לוח")
    count, errors, stats = _restore(db, exported)

    assert (count, errors, stats) == (1, [], {"note_threads": 2})
    new_note = db.sticky_notes.find_one({"user_id": OTHER})
    after = {row["comments"][0].get("body", ""): row for row in coll.find({"note_id": str(new_note["_id"])})}
    assert set(after) == set(before)
    for key, original in before.items():
        restored = after[key]
        assert restored["user_id"] == OTHER
        for field in ("status", "resolved_by", "resolved_at", "last_author_kind", "last_at", "comment_count",
                      "body_bytes", "created_at"):
            assert restored.get(field) == original.get(field), (key, field)
        assert restored.get("deleted_count", 0) == original.get("deleted_count", 0), key
        assert [c.get("body") for c in restored["comments"]] == [c.get("body") for c in original["comments"]]
        assert [c.get("author") for c in restored["comments"]] == [c.get("author") for c in original["comments"]]
        assert nt.thread_revision(restored) == 1
        assert nt.live_comment_count(restored) == nt.live_comment_count(original)


def test_a_board_note_with_a_taken_title_comes_back_without_it(db):
    assert snt.ensure_title_index(db.sticky_notes)
    board = insert_board(db, USER, "לוח")
    insert_note(db, USER, content="מהגיבוי", title="שם", board_id=board)
    exported = _export(db)

    target_board = insert_board(db, OTHER, "לוח")
    insert_note(db, OTHER, content="כבר כאן", title="שם", board_id=target_board)
    count, errors, _ = _restore(db, exported)

    assert count == 1
    restored = db.sticky_notes.find_one({"user_id": OTHER, "content": "מהגיבוי"})
    assert restored is not None and "title" not in restored
    assert len(errors) == 1 and "בלי השם" in errors[0]


def test_the_database_refusing_a_title_after_the_check_still_restores_the_note(db, monkeypatch):
    """השם נתפס בין הבדיקה לכתיבה: הבדיקה אומרת "פנוי", והאינדקס האמיתי דוחה ב-``DuplicateKeyError``."""
    assert snt.ensure_title_index(db.sticky_notes)
    board = insert_board(db, USER, "לוח")
    insert_note(db, USER, content="מהגיבוי", title="שם", board_id=board)
    exported = _export(db)
    target_board = insert_board(db, OTHER, "לוח")
    insert_note(db, OTHER, content="כבר כאן", title="שם", board_id=target_board)
    monkeypatch.setattr(snt, "title_is_taken", lambda *a, **k: False)

    count, errors, _ = _restore(db, exported)

    assert count == 1
    restored = db.sticky_notes.find_one({"user_id": OTHER, "content": "מהגיבוי"})
    assert restored is not None and "title" not in restored
    assert len(errors) == 1 and "בלי השם" in errors[0]


def test_a_repo_note_and_its_title_come_back_on_a_mirrored_repo(db):
    assert snt.ensure_repo_title_index(db.sticky_notes)
    db.repo_metadata.insert_one({"repo_name": "CodeBot"})
    insert_note(db, USER, content="פתק ריפו", title="שם", repo_name="CodeBot", repo_path="docs/x.rst", mode="screen")
    exported = _export(db)

    count, errors, _ = _restore(db, exported)

    assert (count, errors) == (1, [])
    restored = db.sticky_notes.find_one({"user_id": OTHER})
    assert (restored["repo_name"], restored["repo_path"], restored["title"], restored["mode"]) == (
        "CodeBot", "docs/x.rst", "שם", "screen",
    )


def test_a_large_file_note_comes_back_on_the_large_file(db):
    large = db.large_files.insert_one({"user_id": USER, "file_name": "big.md", "is_active": True}).inserted_id
    insert_note(db, USER, content="פתק על קובץ גדול", file_id=str(large))
    exported = _export(db)
    assert exported[0]["file_source"] == pbs.FILE_SOURCE_LARGE

    target_large = db.large_files.insert_one({"user_id": OTHER, "file_name": "big.md", "is_active": True}).inserted_id
    count, errors, _ = _restore(db, exported)

    assert (count, errors) == (1, [])
    restored = db.sticky_notes.find_one({"user_id": OTHER})
    assert restored["file_id"] == str(target_large)
    assert "scope_id" not in restored


def test_the_exported_note_carries_its_id_as_an_identity_and_not_as_a_target(db):
    board = insert_board(db, USER, "לוח")
    note_id = insert_note(db, USER, content="גוף", board_id=board)

    [note] = _export(db)
    assert "_id" not in note
    assert note["backup_id"] == note_id


def test_restoring_into_the_same_account_skips_the_original_and_fills_in_missing_threads(db):
    """מול ObjectId אמיתי: הזהות של הפתק המקורי (``str(_id)``) נמצאת בשאילתה של ``_known_note_identities``, ולכן
    הפתק אינו נכתב שוב; שרשור שנמחק אחרי הגיבוי חוזר אליו, והשרשור שעוד קיים — לא מוכפל."""
    board = insert_board(db, USER, "לוח")
    note = insert_note(db, USER, content="גוף", board_id=board)
    coll = db[nt.NOTE_THREADS_COLLECTION]
    kept = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="נשאר", now=NOW)
    gone = nt.create_thread(coll, user_id=USER, note_id=note, author=nt.user_author(), body="נמחק", now=NOW)
    exported = _export(db)
    coll.delete_one({"_id": ObjectId(gone["thread_id"])})

    count, errors, stats = _restore(db, exported, user_id=USER)

    assert (count, errors, stats) == (0, [], {"note_threads": 1})
    assert db.sticky_notes.count_documents({"user_id": USER}) == 1
    bodies = sorted(row["comments"][0]["body"] for row in coll.find({"note_id": note}))
    assert bodies == ["נמחק", "נשאר"]
    assert coll.find_one({"_id": ObjectId(kept["thread_id"])})["comments"][0]["body"] == "נשאר"


def test_a_repeat_restore_into_another_account_writes_nothing_twice(db):
    board = insert_board(db, USER, "לוח")
    note = insert_note(db, USER, content="גוף", board_id=board)
    nt.create_thread(db[nt.NOTE_THREADS_COLLECTION], user_id=USER, note_id=note, author=nt.user_author(), body="א", now=NOW)
    exported = _export(db)
    insert_board(db, OTHER, "לוח")

    first = _restore(db, exported)
    second = _restore(db, exported)

    assert (first[0], first[2], second[0], second[2]) == (1, {"note_threads": 1}, 0, {"note_threads": 0})
    assert db.sticky_notes.count_documents({"user_id": OTHER}) == 1
    assert db[nt.NOTE_THREADS_COLLECTION].count_documents({"user_id": OTHER}) == 1


def test_an_old_regular_file_note_is_named_by_its_file_id(db):
    """פתק ישן על קובץ רגיל שאין לו ``scope_id`` ולא ``file_name``: הייצוא מוצא את השם ב-``code_snippets`` לפי
    ה-ObjectId. עד דצמבר 2026 החיפוש השווה מחרוזת ל-ObjectId, ולא מצא אף פעם."""
    file_id = ObjectId()
    db.code_snippets.insert_one({"_id": file_id, "user_id": USER, "file_name": "old.md", "is_active": True})
    insert_note(db, USER, content="ישן", file_id=str(file_id))

    [note] = _export(db)
    assert note["file_name"] == "old.md"
    assert "file_source" not in note


def test_collections_come_back_archived_in_order_with_folders_and_item_fields(db):
    """ייצוא ← JSON ← שחזור, דרך ``CollectionsManager`` האמיתי: מה שנקרא בחזרה מהמסד הוא מה שהיה."""
    from database.collections_manager import ALLOWED_TAGS, CollectionsManager

    mgr = CollectionsManager(db)
    tag = sorted(ALLOWED_TAGS)[0]
    created = mgr.create_collection(user_id=USER, name="ישן", sort_order=4)["collection"]
    assert mgr.update_collection(USER, created["id"], is_archived=True)["ok"]
    assert mgr.create_folder(USER, created["id"], "תיקייה", "📁")["ok"]
    assert mgr.add_items(USER, created["id"], [
        {"source": "regular", "file_name": "a.py", "note": "הערה", "folder": "תיקייה", "tags": [tag],
         "pinned": True, "custom_order": 3},
    ])["ok"]
    exported = json.loads(json.dumps(_service(db)._export_collections(USER), ensure_ascii=False, default=str))

    errors: list[str] = []
    collections, items = _service(db)._restore_collections(OTHER, exported, errors)

    assert (collections, items, errors) == (1, 1, [])
    restored = mgr.collections.find_one({"user_id": OTHER, "name": "ישן"})
    assert (restored["is_archived"], restored["sort_order"]) == (True, 4)
    assert [folder["name"] for folder in restored["folders"]] == ["תיקייה"]
    item = mgr.items.find_one({"user_id": OTHER, "collection_id": restored["_id"]})
    assert (item["folder"], item["tags"], item["pinned"], item["custom_order"], item["note"]) == (
        "תיקייה", [tag], True, 3, "הערה",
    )


def test_the_real_index_lets_one_restore_run_per_user(db, monkeypatch, caplog):
    """התביעה שמונעת שני שחזורים מקבילים לאותו משתמש (``_claim_restore``) — מול האינדקס האמיתי, ובמקביל.

    ``create_index`` על אינדקס זהה שכבר קיים אינו זורק — ולכן ``_ensure_restore_indexes`` רושם כשל כשגיאה, ולא
    כ"כבר קיים". קריאה שנייה כאן מוכיחה שזה אינו מייצר רעש בכל עלייה."""
    import logging
    import threading

    from flask import Flask

    import webapp.backup_api as backup_api

    # ``_claim_restore`` מחזיר תשובת Flask כשאינו תובע, ולכן כל קריאה כאן רצה בתוך הקשר של אפליקציה — כמו בראוט.
    app = Flask(__name__)

    monkeypatch.setattr(backup_api, "_get_db", lambda: SimpleNamespace(db=db, has_real_database=True))
    monkeypatch.setattr(backup_api, "_restore_indexes_ready", False)
    with caplog.at_level(logging.ERROR, logger=backup_api.logger.name):
        assert backup_api._ensure_restore_indexes() is True
        assert backup_api._ensure_restore_indexes() is True
    assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []
    index = db.restore_jobs.index_information()["restore_jobs_one_running_per_user"]
    assert (index["unique"], index["partialFilterExpression"]) == (True, {"status": "running"})

    barrier = threading.Barrier(8)
    claims: list = []

    def _claim():
        with app.app_context():
            barrier.wait()
            claims.append(backup_api._claim_restore(USER))

    threads = [threading.Thread(target=_claim) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    won = [restore_id for restore_id, _refusal in claims if restore_id]
    assert (len(claims), len(won)) == (8, 1)
    assert sorted(refusal[1] for restore_id, refusal in claims if not restore_id) == [409] * 7

    with app.app_context():
        assert backup_api._claim_restore(OTHER)[0]  # משתמש אחר — תביעה משלו
        backup_api._finish_restore_job(won[0], {"ok": True, "restored": {}, "errors": []})
        assert db.restore_jobs.find_one({"_id": won[0]})["status"] == "done"
        assert backup_api._claim_restore(USER)[0]


def test_a_summary_too_large_for_the_job_still_releases_the_claim(db, monkeypatch):
    """סיכום שעובר את תקרת המסמך במונגו (16MB) — ``DocumentTooLarge`` האמיתי, שאינו ``PyMongoError``. התביעה בכל זאת
    משתחררת, עם שורה אחת במקום הרשימה."""
    from flask import Flask

    import webapp.backup_api as backup_api

    monkeypatch.setattr(backup_api, "_get_db", lambda: SimpleNamespace(db=db, has_real_database=True))
    monkeypatch.setattr(backup_api, "_restore_indexes_ready", False)
    with Flask(__name__).app_context():
        restore_id, refusal = backup_api._claim_restore(USER)
        assert refusal is None
        huge = {"ok": True, "restored": {"files": 1}, "errors": ["x" * 1024] * (17 * 1024)}

        backup_api._finish_restore_job(restore_id, huge)

        job = db.restore_jobs.find_one({"_id": restore_id})
        assert job["status"] == "done"
        assert job["result"]["errors"] == [f"הסיכום המלא של השחזור לא נשמר ({17 * 1024} הודעות). מה ששוחזר נמצא בחשבון."]
        assert backup_api._claim_restore(USER)[0]


def test_a_summary_with_a_lone_surrogate_still_releases_the_claim_in_the_real_database(db, monkeypatch):
    """הקידוד האמיתי של bson זורק ``UnicodeEncodeError`` על surrogate בודד — ש-``json.loads`` מייצר מגיבוי ערוך. הכתיבה
    הקטנה, עם ההודעה שמוחלפת לצורה שאפשר לקודד, עוברת, והתביעה משתחררת."""
    from flask import Flask

    import webapp.backup_api as backup_api

    monkeypatch.setattr(backup_api, "_get_db", lambda: SimpleNamespace(db=db, has_real_database=True))
    monkeypatch.setattr(backup_api, "_restore_indexes_ready", False)
    bad = json.loads('"\\ud800"')
    with Flask(__name__).app_context():
        restore_id, refusal = backup_api._claim_restore(USER)
        assert refusal is None
        backup_api._finish_restore_job(restore_id, {"ok": False, "error": f"שגיאה '{bad}'", "errors": [f"פתק '{bad}'"]})

        job = db.restore_jobs.find_one({"_id": restore_id})
        assert (job["status"], job["result"]["error"]) == ("error", "שגיאה '?'")
        assert backup_api._claim_restore(USER)[0]


def test_an_old_backup_restore_is_recognized_by_its_creation_time_in_the_real_database(db):
    """הפתק ששוחזר פעם מגיבוי ישן נשמר עם זמן היצירה מהגיבוי — אצל השחזור הישן כ-``datetime`` בלי אזור זמן. ההתאמה
    לפי ``created_at`` חייבת לתפוס אותו מול מונגו אמיתי, ולא לתפוס פתק מקומי עם אותו גוף."""
    board = insert_board(db, OTHER, "לוח")
    created = datetime(2025, 3, 1, 8, 0, 0, 123000)
    db.sticky_notes.insert_one({"user_id": OTHER, "board_id": board, "content": "גוף", "created_at": created})
    db.sticky_notes.insert_one({"user_id": OTHER, "board_id": board, "content": "ריק", "created_at": NOW})
    notes = [
        {"backup_id": "a" * 24, "board_name": "לוח", "content": "גוף", "created_at": "2025-03-01T08:00:00.123000+00:00"},
        {"backup_id": "b" * 24, "board_name": "לוח", "content": "ריק", "created_at": "2025-04-01T08:00:00+00:00"},
    ]

    count, errors, _ = _restore(db, notes)

    assert (count, errors) == (1, [])
    assert sorted(n["content"] for n in db.sticky_notes.find({"user_id": OTHER})) == ["גוף", "ריק", "ריק"]
