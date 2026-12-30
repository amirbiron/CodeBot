"""גיבוי ל-Drive שאפשר להדליק ולשכוח: תיקייה משלו, ניקוי של הישנים אחרי כל גיבוי, והכרטיס שמראה מה יעבור לפח.

**איך זה נבדק.** הלקוח של גוגל אמיתי, ורק החיבור מוחלף ב-``_fake_drive.FakeDrive`` — דמה ברמת ה-HTTP. לכן השאילתה, שמות הפרמטרים וההעלאה בחלקים נבדקים כמו שהם יוצאים, ולא מול דמה שמקבלת הכול. הגיבוי רץ דרך ``_scan_drive_backups`` ו-``trigger_drive_backup_now``, והכרטיס דרך נקודות הקצה ש-``settings.html`` קורא להן. מסד: ``Repository`` אמיתי מעל ``_fake_mongo``.
"""

from __future__ import annotations

import io
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask
from pymongo.errors import AutoReconnect

import drive_owner
from _fake_drive import FakeDrive
from _fake_mongo import FakeDB

USER_ID = 4242
OTHER_USER = 4343
NOW = datetime(2026, 12, 30, 6, 0, tzinfo=timezone.utc)
OLD_FOLDER = "גיבויי_קודלי"
NEW_FOLDER = "גיבויי CodeKeeper"


class _DBM:
    """הצורה של ``DatabaseManager`` שהקוד פונה אליה — מעל ``Repository`` אמיתי ודמות מונגו."""

    def __init__(self):
        from database.repository import Repository

        self.db = FakeDB()
        self._repo = Repository(SimpleNamespace(db=self.db))

    def __getattr__(self, name):
        if name in {"get_drive_tokens", "save_drive_tokens", "delete_drive_tokens", "get_drive_prefs", "read_drive_prefs", "save_drive_prefs"}:
            return getattr(self._repo, name)
        raise AttributeError(name)


@pytest.fixture
def env(monkeypatch):
    import services.google_drive_service as gds
    import services.personal_backup_service as pbs
    import webapp.backup_scheduler as bs
    import webapp.drive_backup_api as api
    from webapp.drive_auth import drive_auth_bp

    clock = SimpleNamespace(now=NOW)
    dbm = _DBM()
    drive = FakeDrive(now=lambda: clock.now)
    events = []
    answer = SimpleNamespace(check=gds.ConnectionCheck(gds.CONNECTION_OK), export=lambda uid: io.BytesIO(b"PK-zip"))

    class _Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock.now.astimezone(tz)

    monkeypatch.setattr(bs, "_now_utc", lambda: clock.now)
    monkeypatch.setattr(api, "datetime", _Frozen)
    monkeypatch.setattr("webapp.drive_auth.datetime", _Frozen)
    monkeypatch.setattr(gds, "db", dbm)
    monkeypatch.setattr(gds, "_SERVICE_CACHE", {})
    monkeypatch.setattr(gds, "build_http", drive.http)
    monkeypatch.setattr(gds.time, "sleep", lambda *_a: None)
    monkeypatch.setattr(gds, "check_connection", lambda uid, *, owner: answer.check)
    monkeypatch.setattr(pbs.PersonalBackupService, "export_user_data", lambda self, uid: answer.export(uid))
    monkeypatch.setattr(bs, "emit_event", lambda event, severity="info", **fields: events.append((event, fields)))
    monkeypatch.setitem(sys.modules, "database", SimpleNamespace(db=dbm))
    assert dbm.save_drive_tokens(USER_ID, {"access_token": "ya29.web", "refresh_token": "1//web"}, owner=drive_owner.WEBAPP)

    app = Flask(__name__)
    app.secret_key = "test"
    app.register_blueprint(api.drive_backup_bp)
    app.register_blueprint(drive_auth_bp)
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = USER_ID

    def _prefs(owner=drive_owner.WEBAPP):
        return dbm.get_drive_prefs(USER_ID, owner=owner) or {}

    def _set(**values):
        assert dbm.save_drive_prefs(USER_ID, values, owner=drive_owner.WEBAPP)

    def _folder(name=NEW_FOLDER, **kw):
        folder_id = drive.folder(name, **kw)
        _set(backup_folder_id=folder_id)
        return folder_id

    def _backup(folder_id, days_ago, *, user=USER_ID, owner="webapp", kind="personal_backup", **kw):
        properties = {"ckKind": kind, "ckOwner": owner, "ckUserId": str(user)}
        return drive.add(parent=folder_id, created=NOW - timedelta(days=days_ago), **{"properties": properties, **kw})

    def _scan():
        bs._scan_drive_backups(dbm, clock.now.isoformat())

    return SimpleNamespace(
        gds=gds, bs=bs, dbm=dbm, drive=drive, clock=clock, events=events, answer=answer, client=client,
        prefs=_prefs, set=_set, folder=_folder, backup=_backup, scan=_scan,
        run=lambda: bs.trigger_drive_backup_now(USER_ID),
        card=lambda: client.get("/api/drive/backups").get_json(),
        status=lambda: client.get("/api/drive/status").get_json(),
    )


def _due(e, schedule="weekly", minutes_ago=1, **extra):
    e.set(schedule_key=schedule, schedule_next_at=(e.clock.now - timedelta(minutes=minutes_ago)).isoformat(), **extra)


def _trashed(e):
    return {file_id for file_id, f in e.drive.files.items() if f["trashed"]}


# --- הניקוי ---


def test_after_a_backup_only_old_backups_beyond_the_minimum_move_to_the_trash(env):
    e = env
    folder = e.folder()
    e.set(keep_backups=3)
    recent = [e.backup(folder, d) for d in (1, 5, 20, 29)]
    old = [e.backup(folder, d) for d in (31, 60, 200)]

    assert e.run() == {"ok": True, "failure": None}

    # הגיבוי החדש ושני הבאים אחריו הם 3 החדשים; 20 ו-29 נשארים כי עוד לא עבר עליהם חודש
    assert _trashed(e) == set(old)
    assert all(not e.drive.files[f]["trashed"] for f in recent)
    assert ("webapp_drive_backups_trashed", {"user_id": USER_ID, "trashed": 3}) in e.events
    # פח, ולא מחיקה סופית
    assert e.drive.ops("delete") == []


def test_the_minimum_counts_the_backup_that_was_just_uploaded(env):
    """10 גיבויים חודשיים ו-N=10: אחרי הגיבוי הבא יש 11, ולכן הישן ביותר עובר."""
    e = env
    folder = e.folder()
    ids = [e.backup(folder, 30 * n + 1) for n in range(1, 11)]

    e.run()

    assert _trashed(e) == {ids[-1]}


def test_the_new_backup_counts_even_when_the_list_does_not_show_it_yet(env, monkeypatch):
    e = env
    folder = e.folder()
    e.set(keep_backups=3)
    ids = [e.backup(folder, d) for d in (40, 50, 60)]
    real = e.gds.list_backups
    monkeypatch.setattr(e.gds, "list_backups", lambda *a, **k: [b for b in real(*a, **k) if b.id in ids])

    e.run()

    assert _trashed(e) == {ids[-1]}


def test_an_upload_that_failed_does_not_even_list_the_backups(env):
    e = env
    folder = e.folder()
    e.set(keep_backups=3)
    for d in (100, 200, 300, 400, 500):
        e.backup(folder, d)
    e.drive.fail = lambda op, target: (400, "badRequest") if op == "chunk" else None

    assert e.run() == {"ok": False, "failure": "upload_failed"}

    assert _trashed(e) == set()
    assert not [q for op, q in e.drive.ops("list") if "in parents" in q]


@pytest.mark.parametrize(
    "stranger",
    [
        {"properties": None},
        {"user": OTHER_USER},
        {"owner": "bot"},
        {"kind": "other"},
        {"trashed": True},
    ],
    ids=["no-mark", "another-user", "the-bot", "another-kind", "already-in-trash"],
)
def test_a_file_without_our_exact_mark_never_moves_and_is_never_shown(env, stranger):
    e = env
    folder = e.folder()
    e.set(keep_backups=3)
    file_id = e.backup(folder, 400, **stranger)
    for d in (1, 2, 3):
        e.backup(folder, d)

    e.run()

    assert not [entry for entry in e.drive.ops("update") if entry[1] == file_id]
    assert file_id not in {row["id"] for row in e.card()["backups"]}


def test_a_backup_the_user_moved_to_another_folder_is_kept_forever(env):
    e = env
    folder = e.folder()
    e.set(keep_backups=3)
    elsewhere = e.backup("my-own-folder", 900)
    old = [e.backup(folder, d) for d in (100, 200, 300, 400)]

    e.run()

    assert not e.drive.files[elsewhere]["trashed"]
    assert _trashed(e) == set(old[2:])


def test_a_mark_that_the_query_let_through_is_checked_again_on_every_file(env, monkeypatch):
    """הסימון נבדק גם על מה שחזר: תשובה שמכילה קובץ זר לא מעבירה אותו לפח."""
    e = env
    folder = e.folder()
    e.set(keep_backups=3)
    foreign = e.backup(folder, 400, user=OTHER_USER)
    mine = [e.backup(folder, d) for d in (100, 200, 300)]
    monkeypatch.setattr("_fake_drive._matches", lambda file, query: folder in file["parents"])

    e.run()

    assert _trashed(e) == {mine[-1]}
    assert not e.drive.files[foreign]["trashed"]


def test_every_page_is_read_before_anything_is_decided(env):
    e = env
    e.drive.page_size = 4
    folder = e.folder()
    ids = [e.backup(folder, 40 + n) for n in range(15)]

    e.run()

    # 10 החדשים הם הגיבוי שעלה ו-9 הבאים; 6 האחרונים עוברים. רשימה של עמוד אחד לא הייתה מגיעה אליהם
    assert _trashed(e) == set(ids[9:])
    assert len([q for op, q in e.drive.ops("list") if "in parents" in q]) == 4


@pytest.mark.parametrize("broken_page", [1, 2, 3])
def test_a_list_that_breaks_in_the_middle_means_no_cleanup_this_time(env, broken_page):
    e = env
    e.drive.page_size = 4
    folder = e.folder()
    for n in range(15):
        e.backup(folder, 40 + n)
    pages = []

    def _fail(op, target):
        if op == "list" and "in parents" in target:
            pages.append(target)
            return (403, "insufficientFilePermissions") if len(pages) == broken_page else None
        return None

    e.drive.fail = _fail

    assert e.run() == {"ok": True, "failure": None}

    assert _trashed(e) == set()
    assert ("webapp_drive_cleanup_failed", {"user_id": USER_ID, "reason": "list_failed", "failed": 0}) in e.events


def test_a_list_answer_that_cannot_be_read_means_no_cleanup(env):
    e = env
    folder = e.folder()
    ids = [e.backup(folder, 100 + n) for n in range(12)]
    e.drive.files[ids[3]]["createdTime"] = "yesterday"

    assert e.run()["ok"] is True

    assert _trashed(e) == set()


def test_a_backup_that_is_already_gone_is_not_a_failure(env):
    e = env
    folder = e.folder()
    e.set(keep_backups=3)
    ids = [e.backup(folder, d) for d in (100, 200, 300, 400, 500)]

    def _fail(op, target):
        return (404, "notFound") if op == "update" and target == ids[2] else None

    e.drive.fail = _fail
    e.run()

    assert _trashed(e) == set(ids[3:])
    assert not [ev for ev in e.events if ev[0] == "webapp_drive_cleanup_failed"]


def test_one_backup_that_cannot_move_does_not_stop_the_others(env):
    e = env
    folder = e.folder()
    e.set(keep_backups=3)
    ids = [e.backup(folder, d) for d in (100, 200, 300, 400, 500)]
    e.drive.fail = lambda op, target: (403, "insufficientFilePermissions") if op == "update" and target == ids[2] else None

    assert e.run() == {"ok": True, "failure": None}

    assert _trashed(e) == set(ids[3:])
    assert ("webapp_drive_cleanup_failed", {"user_id": USER_ID, "reason": "trash_failed", "failed": 1}) in e.events


def test_a_network_that_went_down_stops_the_cleanup_after_one_backup(env):
    """אחרי שגוגל לא ענה על אחד, גם הבא היה מחכה לאותו timeout."""
    e = env
    folder = e.folder()
    e.set(keep_backups=3)
    ids = [e.backup(folder, 100 + n) for n in range(8)]
    e.drive.fail = lambda op, target: ConnectionResetError("reset") if op == "update" else None

    assert e.run()["ok"] is True

    assert {target for _op, target in e.drive.ops("update")} == {ids[2]}
    assert _trashed(e) == set()


@pytest.mark.parametrize("where", ["list", "prefs", "bug"])
def test_a_cleanup_that_fails_never_uploads_the_backup_again(env, monkeypatch, where):
    """חריגה בניקוי שהייתה מגיעה ל-``except`` של הגיבוי הייתה מדווחת כשל, והניסיון החוזר היה מעלה אותו גיבוי שוב."""
    e = env
    folder = e.folder()
    e.backup(folder, 100)
    if where == "list":
        e.drive.fail = lambda op, target: OSError("no route") if op == "list" and "in parents" in target else None
    elif where == "prefs":
        def _down(*_a, **_k):
            raise AutoReconnect("primary stepped down")

        monkeypatch.setattr(e.dbm._repo, "read_drive_prefs", _down)
    else:
        monkeypatch.setattr(e.bs, "backups_to_remove", lambda *a, **k: 1 / 0)
    _due(e)

    e.scan()

    prefs = e.prefs()
    assert prefs["last_attempt_failure"] is None and prefs["last_backup_at"]
    assert prefs["consecutive_failures"] == 0
    assert prefs["schedule_next_at"] == (NOW + timedelta(days=7)).isoformat()
    e.clock.now = NOW + timedelta(hours=6)
    e.scan()
    assert len(e.drive.ops("chunk")) == 1
    reason = {"list": "list_failed", "prefs": "prefs_read_failed", "bug": "exception"}[where]
    assert [ev[1]["reason"] for ev in e.events if ev[0] == "webapp_drive_cleanup_failed"] == [reason]


def test_prefs_that_cannot_be_read_never_fall_back_to_the_default_minimum(env, monkeypatch):
    """המשתמש בחר 30. קריאה שנכשלה ונקראת כ"אין העדפות" הייתה מנקה לפי 10, ומעבירה לפח 20 גיבויים שביקש לשמור."""
    e = env
    folder = e.folder()
    e.set(keep_backups=30)
    for n in range(28):
        e.backup(folder, 40 + n)
    real_find_one = e.dbm.db.users.find_one

    def _find_one(q=None, projection=None, *a, **k):
        if projection == {"webapp_drive_prefs": 1}:
            raise AutoReconnect("primary stepped down")
        return real_find_one(q, projection, *a, **k)

    monkeypatch.setattr(e.dbm.db.users, "find_one", _find_one)

    e.run()

    assert _trashed(e) == set()


@pytest.mark.parametrize("stored", ["3", 0, -4, True, 2, 99, None])
def test_a_broken_minimum_in_the_prefs_cleans_by_the_default(env, monkeypatch, stored):
    e = env
    monkeypatch.setattr(e.bs, "DRIVE_BACKUP_MAX_PER_USER", 10)
    folder = e.folder()
    e.set(keep_backups=stored)
    ids = [e.backup(folder, 40 + n) for n in range(12)]

    e.run()

    assert _trashed(e) == set(ids[9:])
    assert e.status()["keep"]["value"] == 10


# --- התיקייה ---


def test_someone_who_already_backed_up_moves_to_the_new_folder_and_the_old_backups_stay(env):
    """``target_folder_id`` השמור מצביע ל"גיבויי_קודלי", והתיקייה קיימת — זה המצב של כל מי שגיבה עד היום."""
    e = env
    old_folder = e.drive.folder(OLD_FOLDER)
    e.set(target_folder_id=old_folder, keep_backups=3)
    old = [e.drive.add(parent=old_folder, created=NOW - timedelta(days=d)) for d in (1, 100, 200, 300, 400)]

    assert e.card() == {"ok": True, "folder": {"name": NEW_FOLDER, "link": None}, "backups": []}
    e.run()

    new_folder = e.prefs()["backup_folder_id"]
    assert e.drive.files[new_folder]["name"] == NEW_FOLDER and new_folder != old_folder
    assert e.drive.active(old_folder) == old
    assert len(e.drive.active(new_folder)) == 1
    assert [row["id"] for row in e.card()["backups"]] == e.drive.active(new_folder)


def test_a_renamed_folder_keeps_receiving_the_backups_and_shows_its_real_name(env):
    e = env
    e.run()
    folder = e.prefs()["backup_folder_id"]
    e.drive.files[folder]["name"] = "הגיבויים שלי"

    e.run()

    assert e.prefs()["backup_folder_id"] == folder
    assert len(e.drive.active(folder)) == 2
    assert e.card()["folder"] == {"name": "הגיבויים שלי", "link": f"https://drive.google.com/file/{folder}"}


@pytest.mark.parametrize("trouble", [OSError("timed out"), (503, "backendError"), (403, "userRateLimitExceeded")])
def test_a_passing_glitch_does_not_open_a_second_folder(env, trouble):
    """עד היום כל כשל בבדיקה של התיקייה נחשב "התיקייה איננה". אחרי שינוי שם, חיפוש לפי השם לא מוצא אותה, ולכן נפתחה תיקייה שנייה — והגיבויים הקודמים נשארו מאחור."""
    e = env
    e.run()
    folder = e.prefs()["backup_folder_id"]
    e.drive.files[folder]["name"] = "הגיבויים שלי"
    e.drive.fail = lambda op, target: trouble if op == "get" else None

    e.run()

    assert e.prefs()["backup_folder_id"] == folder
    assert len(e.drive.active(folder)) == 2


@pytest.mark.parametrize("gone", ["deleted", "trashed"])
def test_a_folder_the_user_removed_is_created_again(env, gone):
    e = env
    e.run()
    folder = e.prefs()["backup_folder_id"]
    if gone == "deleted":
        del e.drive.files[folder]
    else:
        e.drive.files[folder]["trashed"] = True

    assert e.card() == {"ok": True, "folder": {"name": NEW_FOLDER, "link": None}, "backups": []}
    e.run()

    assert e.prefs()["backup_folder_id"] != folder
    assert len(e.drive.active(e.prefs()["backup_folder_id"])) == 1


def test_the_bot_stays_in_its_own_folder(env):
    e = env
    e.run()
    assert e.dbm.save_drive_tokens(USER_ID, {"access_token": "ya29.bot", "refresh_token": "1//bot"}, owner=drive_owner.BOT)

    assert e.gds.upload_bytes(USER_ID, "BKP.zip", b"PK", owner=drive_owner.BOT)

    bot_folder = e.prefs(drive_owner.BOT)["target_folder_id"]
    assert e.drive.files[bot_folder]["name"] == OLD_FOLDER
    assert bot_folder != e.prefs()["backup_folder_id"]
    assert e.drive.files[e.drive.active(bot_folder)[0]]["appProperties"] == {"ckKind": "other", "ckOwner": "bot", "ckUserId": str(USER_ID)}


def test_every_request_has_an_http_connection_of_its_own(env):
    """``httplib2.Http`` אינו thread-safe, והכרטיס קורא רשימה בזמן שגיבוי יכול לרוץ. אותו שירות מהמטמון, ובכל זאת אף חיבור לא משרת שתי בקשות — חוץ מהחלקים של אותה העלאה."""
    e = env
    e.run()
    e.card()

    used = [connection.calls for connection in e.drive.https if connection.calls]
    assert len(e.gds._SERVICE_CACHE) == 1
    assert sorted(used)[:-1] == [1] * (len(used) - 1)
    assert max(used) == 2, "פתיחת ההעלאה והחלק היחיד שלה"


# --- לזכור גם גיבוי שנכשל ---


def test_a_scheduled_backup_that_failed_is_remembered_with_the_last_success(env):
    e = env
    e.run()
    success = NOW.isoformat()
    e.clock.now = NOW + timedelta(days=7)
    _due(e)
    e.answer.check = e.gds.ConnectionCheck(e.gds.CONNECTION_TRANSIENT)

    e.scan()

    assert e.status()["last"] == {"at": e.clock.now.isoformat(), "failure": "connection_failed", "last_success_at": success}


def test_a_failure_stays_on_the_card_after_the_retries_ran_out(env):
    """המונה מתאפס כשהניסיונות נגמרים, ולכן עד היום לא נשאר שום סימן לגיבוי שנכשל."""
    e = env
    _due(e, consecutive_failures=e.bs.RETRY_MAX_ATTEMPTS)
    e.answer.check = e.gds.ConnectionCheck(e.gds.CONNECTION_TRANSIENT)

    e.scan()

    status = e.status()
    assert e.prefs()["consecutive_failures"] == 0
    assert status["last"]["failure"] == "connection_failed"
    assert status["next"] == {"state": "scheduled", "at": (NOW + timedelta(days=7)).isoformat()}


@pytest.mark.parametrize("op", ["create", "chunk"])
def test_a_full_drive_has_a_reason_of_its_own(env, op):
    e = env
    e.folder()
    e.drive.fail = lambda got, target: (403, "storageQuotaExceeded") if got == op else None

    assert e.run() == {"ok": False, "failure": "storage_full"}

    assert e.status()["last"]["failure"] == "storage_full"
    assert ("webapp_drive_backup_failed", {"user_id": USER_ID, "reason": "storage_full"}) in e.events


def _refuse(e):
    e.answer.check = e.gds.ConnectionCheck(e.gds.CONNECTION_AUTH_REQUIRED, "invalid_grant")


def _unreachable(e):
    e.answer.check = e.gds.ConnectionCheck(e.gds.CONNECTION_UNKNOWN)


def _broken_export(e):
    def _raise(_uid):
        raise AutoReconnect("primary stepped down")

    e.answer.export = _raise


def _full(e):
    e.drive.fail = lambda op, target: (403, "storageQuotaExceeded") if op == "chunk" else None


def _refused_upload(e):
    e.drive.fail = lambda op, target: (400, "badRequest") if op == "chunk" else None


@pytest.mark.parametrize(
    ("arrange", "failure"),
    [(_refuse, "auth_required"), (_unreachable, "connection_failed"), (_broken_export, "exception"), (_full, "storage_full"), (_refused_upload, "upload_failed")],
)
def test_every_way_a_backup_fails_is_recorded(env, arrange, failure):
    """כל ערך של ``FAILURE_*``: ערך חדש שלא עובר ברישום לא היה מגיע לכרטיס."""
    e = env
    e.folder()
    arrange(e)

    assert e.run()["failure"] == failure

    assert (e.prefs()["last_attempt_at"], e.prefs()["last_attempt_failure"]) == (NOW.isoformat(), failure)
    assert "last_backup_at" not in e.prefs()


def test_the_list_of_failures_above_covers_every_failure_the_code_has():
    import webapp.backup_scheduler as bs

    declared = {value for name, value in vars(bs).items() if name.startswith("FAILURE_")}
    marks = [m for m in test_every_way_a_backup_fails_is_recorded.pytestmark if m.name == "parametrize"]
    assert {failure for _arrange, failure in marks[0].args[1]} == declared


def test_the_card_has_words_for_every_failure_and_for_every_state_of_next():
    """המילים של הכרטיס כתובות ב-JavaScript והערכים מגיעים מהשרת. ערך חדש בלי מילים היה מוצג כשגיאה כללית, או מפיל את הכרטיס."""
    import webapp.backup_scheduler as bs

    source = (Path(__file__).resolve().parents[1] / "webapp/static/js/drive-backup-card.js").read_text(encoding="utf-8")
    failures = source.split("const FAILURES = {", 1)[1].split("};", 1)[0]
    states = source.split("const [when, note] = {", 1)[1].split("}[next.state]", 1)[0]
    assert set(re.findall(r"^\s*(\w+):", failures, re.M)) == {value for name, value in vars(bs).items() if name.startswith("FAILURE_")}
    assert set(re.findall(r"^\s*(\w+): \(\)", states, re.M)) == {value for name, value in vars(bs).items() if name.startswith("NEXT_")}


# --- "הבא בתור" ---


def test_next_says_off_paused_due_running_retry_and_scheduled(env):
    e = env
    state = lambda: e.status()["next"]
    assert state() == {"state": "off", "at": None}
    e.set(schedule_key="off", schedule_next_at=None)
    assert state() == {"state": "off", "at": None}

    later = (NOW + timedelta(days=3)).isoformat()
    e.set(schedule_key="weekly", schedule_next_at=later)
    assert state() == {"state": "scheduled", "at": later}
    e.set(consecutive_failures=2)
    assert state() == {"state": "retry", "at": later}
    e.set(auth_required_at=NOW.isoformat())
    assert state() == {"state": "paused", "at": None}

    due = (NOW - timedelta(minutes=2)).isoformat()
    e.set(auth_required_at=None, schedule_next_at=due)
    assert state() == {"state": "due", "at": due}


def test_while_a_scheduled_backup_runs_the_stored_time_is_not_shown_as_a_date(env):
    """בזמן שגיבוי רץ ``schedule_next_at`` הוא הסנטינל של הסריקה: עכשיו ועוד ``SENTINEL_TTL_SECONDS``. עד היום שום דבר לא הבדיל בינו לבין מועד."""
    e = env
    e.folder()
    _due(e)
    seen = []

    def _export(_uid):
        seen.append(e.status()["next"])
        return io.BytesIO(b"PK")

    e.answer.export = _export
    e.scan()

    assert seen == [{"state": "running", "at": None}]
    assert e.status()["next"] == {"state": "scheduled", "at": (NOW + timedelta(days=7)).isoformat()}


def test_a_claim_whose_process_died_is_due_again(env):
    e = env
    e.set(schedule_key="weekly", schedule_next_at=NOW.isoformat(), schedule_claim=NOW.isoformat())
    e.clock.now = NOW + timedelta(seconds=1)
    assert e.status()["next"]["state"] == "due"


def test_a_schedule_the_user_picks_while_a_backup_runs_is_shown_as_a_time(env):
    e = env
    e.folder()
    _due(e)
    seen = []

    def _export(_uid):
        assert e.client.post("/api/drive/schedule", json={"schedule": "daily"}).status_code == 200
        seen.append(e.status()["next"]["state"])
        return io.BytesIO(b"PK")

    e.answer.export = _export
    e.scan()

    assert seen == ["scheduled"]


# --- הכרטיס: מה יעבור לפח ---


def _marked(card, keep):
    return {row["id"] for row in card["backups"] if row["trash_below"] is not None and keep < row["trash_below"]}


@pytest.mark.parametrize("schedule", ["daily", "every3", "weekly", "biweekly", "monthly"])
@pytest.mark.parametrize("keep", [3, 10, 17, 30])
def test_what_the_card_marks_is_exactly_what_the_next_backup_moves(env, schedule, keep):
    """הלב של הכרטיס. גיבויים בכל גיל, גם סביב הגבול של 30 יום נכון למועד הבא, והסריקה מגיעה כמה דקות אחרי המועד — כמו בייצור."""
    e = env
    folder = e.folder()
    planned = NOW + timedelta(days=2, hours=3)
    e.set(schedule_key=schedule, schedule_next_at=planned.isoformat(), keep_backups=keep)
    for n in range(35):
        e.backup(folder, n * 2.4)
    # שניה לפני הגבול ושנייה אחריו, ועוד אחד שיחצה אותו רק בין המועד לסריקה
    for seconds in (-1, 1, -120):
        e.drive.add(parent=folder, created=planned - timedelta(days=30, seconds=seconds), properties={"ckKind": "personal_backup", "ckOwner": "webapp", "ckUserId": str(USER_ID)})
    promised = _marked(e.card(), keep)

    e.clock.now = planned + timedelta(minutes=4)
    e.scan()

    assert _trashed(e) == promised
    assert promised, "בלי אף גיבוי שעובר ההשוואה לא אומרת כלום"


def test_the_card_counts_the_next_backup_itself(env):
    """הדוגמה מההחלטה: גיבוי חודשי, 10 גיבויים, N=10 — הישן ביותר כבר מופיע ב"יעברו לפח"."""
    e = env
    folder = e.folder()
    e.set(schedule_key="monthly", schedule_next_at=(NOW + timedelta(days=29)).isoformat())
    ids = [e.backup(folder, 30 * n + 1) for n in range(10)]

    card = e.card()

    assert _marked(card, 10) == {ids[-1]}
    assert _marked(card, 11) == set()
    assert [row["id"] for row in card["backups"]] == ids, "מהחדש לישן, כולל מי שעומד לעבור"


def test_without_a_schedule_the_card_shows_what_a_backup_right_now_would_move(env):
    e = env
    folder = e.folder()
    e.set(keep_backups=3)
    ids = [e.backup(folder, d) for d in (1, 2, 29.5, 31, 32)]

    promised = _marked(e.card(), 3)
    e.run()

    assert promised == set(ids[3:]) == _trashed(e)


def test_changing_the_schedule_changes_what_will_move(env):
    e = env
    folder = e.folder()
    ids = [e.backup(folder, 20 + n) for n in range(12)]
    marked = {}
    for schedule in ("daily", "monthly"):
        assert e.client.post("/api/drive/schedule", json={"schedule": schedule}).get_json()["ok"]
        marked[schedule] = _marked(e.card(), 10)

    # גיל 29–31 ביום של הגיבוי הבא מול 48–61 בעוד חודש
    assert marked["daily"] < marked["monthly"] == set(ids[9:])


def test_a_lower_minimum_moves_nothing_until_the_next_backup(env):
    e = env
    folder = e.folder()
    for n in range(12):
        e.backup(folder, 40 + n)

    assert e.client.post("/api/drive/keep", json={"keep": 3}).get_json() == {"ok": True, "keep": 3}
    assert _trashed(e) == set()
    assert e.status()["keep"] == {"value": 3, "min": 3, "max": 30}

    promised = _marked(e.card(), 3)
    e.run()
    assert _trashed(e) == promised and len(promised) == 10


@pytest.mark.parametrize("body", [{"keep": 2}, {"keep": 31}, {"keep": "10"}, {"keep": True}, {"keep": 10.5}, {"keep": None}, {}, [10], "10"])
def test_a_minimum_out_of_range_or_of_another_type_is_refused(env, body):
    e = env
    assert e.client.post("/api/drive/keep", json=body).status_code == 400
    assert "keep_backups" not in e.prefs()


def test_the_list_never_creates_a_folder_and_never_writes(env):
    e = env
    before = e.dbm.db.users.find_one({"user_id": USER_ID})

    assert e.card() == {"ok": True, "folder": {"name": NEW_FOLDER, "link": None}, "backups": []}

    assert e.drive.requests == [], "לפני הגיבוי הראשון אין מה לשאול את גוגל"
    assert e.dbm.db.users.find_one({"user_id": USER_ID}) == before


def test_the_size_that_drive_sends_as_text_becomes_a_number(env):
    e = env
    folder = e.folder()
    e.backup(folder, 1, size=8_388_608)
    e.drive.files[e.backup(folder, 2)]["size"] = "about 3"

    assert [row["size"] for row in e.card()["backups"]] == [8_388_608, None]


def test_a_connection_google_rejects_turns_the_whole_card_to_reconnect(env):
    e = env
    e.folder()
    _refuse(e)

    resp = e.client.get("/api/drive/backups")

    assert (resp.status_code, resp.get_json()) == (409, {"ok": False, "error": "auth_required"})
    assert e.status()["needs_reconnect"] is True


def test_google_that_does_not_answer_fails_only_the_list(env):
    e = env
    e.folder()
    e.drive.fail = lambda op, target: OSError("timed out") if op == "list" else None

    resp = e.client.get("/api/drive/backups")

    assert (resp.status_code, resp.get_json()) == (502, {"ok": False, "error": "unavailable"})
    assert e.status()["connected"] is True and e.status()["needs_reconnect"] is False


# --- שחזור העדפות Drive ---

#: מה שיצא מחשבון עם גיבוי שבועי.
BACKED_UP = {
    "schedule_key": "weekly", "schedule_next_at": "2026-12-01T00:00:00+00:00", "schedule_claim": "x", "keep_backups": 14,
    "last_backup_at": "2026-11-24T00:00:00+00:00", "last_attempt_at": "2026-11-24T00:00:00+00:00", "last_attempt_failure": None,
    "target_folder_id": "folder-of-another-account", "backup_folder_id": "folder-of-another-account", "drive_email": "a@example.com",
    "auth_required_at": "2026-11-30T00:00:00+00:00", "consecutive_failures": 4, "manual_backup_status": "running",
}


def _restore(e, prefs, user_id=USER_ID):
    from services.personal_backup_service import PersonalBackupService

    errors = []
    return PersonalBackupService(e.dbm)._restore_drive_prefs(user_id, dict(prefs), errors), errors


def test_restoring_to_an_account_without_drive_writes_no_schedule_and_says_so(env):
    e = env
    assert e.dbm.save_drive_prefs(OTHER_USER, {}, owner=drive_owner.WEBAPP)

    restored, errors = _restore(e, BACKED_UP, OTHER_USER)

    assert e.dbm.get_drive_prefs(OTHER_USER, owner=drive_owner.WEBAPP) == {"keep_backups": 14}
    assert restored is True
    assert errors == ["תדירות הגיבוי ל-Drive לא שוחזרה, כי החשבון הזה לא מחובר ל-Google Drive"]
    e.clock.now = NOW + timedelta(days=400)
    e.scan()
    assert e.drive.requests == [] and e.events == [], "הסריקה לא תופסת חשבון שלא מחובר"


def test_restoring_to_a_connected_account_brings_the_two_choices_with_a_new_time(env):
    e = env
    e.run()
    own = dict(e.prefs())

    restored, errors = _restore(e, BACKED_UP)

    assert (restored, errors) == (True, [])
    assert e.prefs() == {**own, "keep_backups": 14, "schedule_key": "weekly", "schedule_next_at": (NOW + timedelta(days=7)).isoformat(), "consecutive_failures": 0}


@pytest.mark.parametrize("schedule", ["off", None, "hourly", ["weekly"], {"key": "weekly"}])
def test_a_schedule_that_is_off_or_unknown_leaves_the_account_as_it_is(env, schedule):
    """"כבוי" נכתב גם בניתוק, ושחזור שלו היה מכבה בשקט גיבוי שפועל."""
    e = env
    assert e.client.post("/api/drive/schedule", json={"schedule": "daily"}).get_json()["ok"]
    before = dict(e.prefs())

    assert _restore(e, {"schedule_key": schedule}) == (False, [])
    assert e.prefs() == before


@pytest.mark.parametrize("keep", ["12", 0, -1, True, 31, None, [10]])
def test_a_broken_minimum_in_the_backup_is_not_written(env, keep):
    e = env
    assert _restore(e, {"keep_backups": keep}) == (False, [])
    assert "keep_backups" not in e.prefs()


def test_a_database_failure_while_restoring_the_choices_is_reported(env, monkeypatch):
    e = env

    def _down(*_a, **_k):
        raise AutoReconnect("primary stepped down")

    monkeypatch.setattr(e.dbm.db.users, "update_one", _down)

    restored, errors = _restore(e, BACKED_UP)

    assert restored is False
    assert len(errors) == 2 and all("שגיאה בשחזור" in line for line in errors)
