"""שחזור אחד לכל משתמש בו-זמנית — בשני הראוטים של השחזור.

כל בדיקת "כבר קיים" של ``restore_user_data`` (זהות של פתק ושל שרשור, כפילות גוף, תקרות) היא קריאה ואז כתיבה,
בלי אינדקס ייחודי מאחוריה. היא נכונה רק כל עוד אין שני שחזורים מקבילים לאותו משתמש — ואת זה אוכפת התביעה ב-
``restore_jobs`` (``_claim_restore`` ב-``webapp/backup_api.py``, מעל האינדקס הייחודי
``restore_jobs_one_running_per_user``). **עד דצמבר 2026 רק הראוט האסינכרוני תבע**, ושחזור דרך ``/api/backup/restore``
רץ במקביל לשחזור אחר.

הבדיקות עוברות דרך הראוטים עצמם (``test_client`` של Flask), ובדיקת המקביליות שולחת שתי בקשות **במקביל**: השחזור
הראשון נעצר בתוך השירות עד שהשנייה נענתה. הדמה של ``restore_jobs`` מחקה את האינדקס הייחודי החלקי — ``insert_one``
של job רץ שני לאותו משתמש נדחה ב-``DuplicateKeyError`` — ואת ``create_index`` / ``index_information`` שהתביעה מאמתת
לפני שהיא תובעת. מול האינדקס האמיתי — הטסטים ``test_the_real_index_lets_one_restore_run_per_user`` ו-
``test_a_summary_too_large_for_the_job_still_releases_the_claim`` ב-``tests/test_personal_backup_restore_mongo.py``.

**הדגל ``_restore_indexes_ready`` הוא מצב של המודול**, ולכן הפיקסצ'ר מאפס אותו לכל טסט (``monkeypatch``), כדי שטסט
שאימת אינדקסים לא יעביר את הטסט הבא בלי לאמת (``TESTING-PATTERNS.md`` T3).
"""

from __future__ import annotations

import ast
import threading
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask
from pymongo.errors import DocumentTooLarge, DuplicateKeyError, OperationFailure, PyMongoError

import webapp.backup_api as backup_api

USER = 4242
ROOT = Path(__file__).resolve().parents[1]
#: כמה זמן בדיקת המקביליות מחכה לבקשה השנייה. בקוד התקין היא נענית ב-409 מיד.
WAIT_SECONDS = 5
#: כמה זמן השחזור הראשון נשאר עצור לכל היותר — **יותר** מ-``WAIT_SECONDS``, כדי שלא ישתחרר מעצמו בזמן שהטסט עוד מחכה
#: לשנייה (אז התביעה הייתה פנויה, והשנייה הייתה מקבלת 200 בלי שום באג). השחרור הרגיל הוא ``release.set()``.
HOLD_SECONDS = WAIT_SECONDS * 4


class _Jobs:
    """``restore_jobs`` — עם האכיפה של ``restore_jobs_one_running_per_user``: ייחודי על ``user_id``, רק ב-``running``.

    ``index_fails`` — ``create_index`` נכשל כמו שמונגו נכשל (``OperationFailure``). ``insert_fails`` — כשל מסד בתביעה.
    ``update_failures`` — חריגות לזרוק בעדכונים הבאים, לפי הסדר (למשל ``DocumentTooLarge``, שאינו ``PyMongoError``).
    """

    def __init__(self):
        self.docs: dict[str, dict] = {}
        self.indexes: dict[str, dict] = {}
        self.index_fails = False
        self.insert_fails = False
        self.update_failures: list[Exception] = []
        self.create_index_calls = 0
        self._lock = threading.Lock()

    def create_index(self, key, **options):
        self.create_index_calls += 1
        if self.index_fails:
            raise OperationFailure("Index with name: restore_jobs_ttl already exists with different options", code=85)
        self.indexes[options["name"]] = {k: v for k, v in options.items() if k != "name"}

    def index_information(self):
        return {name: dict(spec) for name, spec in self.indexes.items()}

    def insert_one(self, doc):
        with self._lock:
            if self.insert_fails:
                raise PyMongoError("connection closed")
            if doc.get("status") == "running" and any(
                d["user_id"] == doc["user_id"] and d.get("status") == "running" for d in self.docs.values()
            ):
                raise DuplicateKeyError("E11000 duplicate key error index: restore_jobs_one_running_per_user")
            self.docs[doc["_id"]] = dict(doc)

    def update_one(self, query, update):
        with self._lock:
            if self.update_failures:
                raise self.update_failures.pop(0)
            doc = self.docs.get(query["_id"])
            if doc is not None:
                doc.update(update["$set"])

    def find_one(self, query):
        doc = self.docs.get(query["_id"])
        return dict(doc) if doc and doc["user_id"] == query["user_id"] else None


class _Service:
    """``PersonalBackupService`` — רושם כמה שחזורים רצים בו-זמנית. ``hold`` עוצר שחזור בתוך השירות עד ``release``."""

    def __init__(self, *, raises=False):
        self.raises = raises
        self.answer = {"ok": True, "restored": {}, "errors": []}
        self.running = 0
        self.most_at_once = 0
        self.calls = 0
        self.entered = threading.Event()
        self.release = threading.Event()
        self.hold = False
        self._lock = threading.Lock()

    def restore_user_data(self, user_id, zip_bytes, *, overwrite=False, progress_cb=None):
        with self._lock:
            self.calls += 1
            self.running += 1
            self.most_at_once = max(self.most_at_once, self.running)
        self.entered.set()
        try:
            if self.hold:
                self.release.wait(HOLD_SECONDS)
            if self.raises:
                raise RuntimeError("boom")
            return self.answer
        finally:
            with self._lock:
                self.running -= 1


class _HeldExecutor:
    """``_restore_executor`` שאינו מריץ — השחזור האסינכרוני "רץ" עד שהטסט משחרר אותו."""

    def __init__(self):
        self.submitted = []

    def submit(self, fn, *args):
        self.submitted.append((fn, args))


@pytest.fixture
def env(monkeypatch):
    jobs = _Jobs()
    service = _Service()
    executor = _HeldExecutor()
    dbm = SimpleNamespace(db=SimpleNamespace(restore_jobs=jobs), has_real_database=True)
    monkeypatch.setattr(backup_api, "_get_db", lambda: dbm)
    monkeypatch.setattr(backup_api, "_get_backup_service", lambda: service)
    monkeypatch.setattr(backup_api, "_restore_executor", executor)
    monkeypatch.setattr(backup_api, "_restore_indexes_ready", False)
    app = Flask(__name__)
    app.secret_key = "test"
    app.register_blueprint(backup_api.backup_bp)
    return SimpleNamespace(app=app, jobs=jobs, service=service, executor=executor, dbm=dbm)


def _post(app, path="/api/backup/restore", body=b"PK"):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = USER
    return client.post(path, data={"file": (BytesIO(body), "b.zip")}, content_type="multipart/form-data")


def _statuses(jobs):
    return sorted(doc["status"] for doc in jobs.docs.values())


def test_two_sync_restores_of_the_same_user_never_run_at_once(env):
    """השנייה נשלחת בזמן שהראשונה עצורה בתוך השירות, והראשונה משתחררת **רק אחרי** שהשנייה נענתה — לפי אות מפורש,
    לא לפי זמן. בקוד הישן השנייה נכנסת לשירות ומחכה שם, האות לא מגיע, והטסט נכשל במפורש."""
    env.service.hold = True
    answers: dict[str, int] = {}
    second_answered = threading.Event()

    def _second():
        answers["second"] = _post(env.app).status_code
        second_answered.set()

    first = threading.Thread(target=lambda: answers.setdefault("first", _post(env.app).status_code))
    second = threading.Thread(target=_second)
    try:
        first.start()
        assert env.service.entered.wait(WAIT_SECONDS)
        second.start()
        assert second_answered.wait(WAIT_SECONDS), "the second restore did not answer while the first was running"
    finally:
        env.service.release.set()
        first.join(WAIT_SECONDS)
        if second.is_alive() or second.ident is not None:
            second.join(WAIT_SECONDS)

    assert env.service.most_at_once == 1
    assert answers == {"first": 200, "second": 409}
    assert _statuses(env.jobs) == ["done"]


def test_a_sync_restore_waits_for_a_running_async_one(env):
    assert _post(env.app, "/api/backup/restore-async").status_code == 200
    response = _post(env.app)

    assert response.status_code == 409
    assert response.get_json()["error"] == backup_api._RESTORE_RUNNING_ERROR
    assert env.service.calls == 0

    # השחזור האסינכרוני מסתיים ← התביעה משתחררת, והשחזור הבא מתקבל.
    fn, args = env.executor.submitted[0]
    fn(*args)
    assert _post(env.app).status_code == 200
    assert _statuses(env.jobs) == ["done", "done"]


def test_a_sync_restore_that_fails_releases_the_claim(env):
    env.service.raises = True
    assert _post(env.app).status_code == 500
    assert _statuses(env.jobs) == ["error"]

    env.service.raises = False
    assert _post(env.app).status_code == 200


@pytest.mark.parametrize("path", ["/api/backup/restore", "/api/backup/restore-async"])
def test_a_restore_the_service_refused_releases_the_claim_as_an_error(env, path):
    """``{"ok": false}`` מהשירות (ZIP פגום, גדול מדי) אינו חריגה — הוא אינו נכנס ל-``except``, ובכל זאת ה-job ``error``."""
    env.service.answer = {"ok": False, "error": "קובץ ZIP לא תקין"}
    assert _post(env.app, path).status_code == 200
    if env.executor.submitted:
        fn, args = env.executor.submitted.pop()
        fn(*args)

    [job] = env.jobs.docs.values()
    assert (job["status"], job["result"]["error"]) == ("error", "קובץ ZIP לא תקין")
    env.service.answer = {"ok": True, "restored": {}, "errors": []}
    assert _post(env.app).status_code == 200


# -- כשאי אפשר לתבוע: 503 עם JSON, והשירות אינו נקרא ------------------------------------


@pytest.mark.parametrize("path", ["/api/backup/restore", "/api/backup/restore-async"])
def test_a_database_failure_in_the_claim_answers_503_json(env, path):
    """עד דצמבר 2026 הכשל עלה מחוץ ל-``try`` של הראוט, והוובאפ החזיר את דף ה-HTML של השגיאה — שהממשק אינו יודע לקרוא."""
    env.jobs.insert_fails = True
    response = _post(env.app, path)

    assert (response.status_code, response.get_json()) == (
        503, {"ok": False, "error": backup_api._RESTORE_UNAVAILABLE_ERROR},
    )
    assert env.service.calls == 0 and env.executor.submitted == []


@pytest.mark.parametrize("path", ["/api/backup/restore", "/api/backup/restore-async"])
def test_no_restore_runs_without_the_indexes_and_the_next_one_tries_again(env, path):
    """הכרעת המשתמש: בלי האינדקסים — בלי שחזור. השחזור הבא מנסה שוב ליצור אותם, ואחרי שהצליח אינו מנסה עוד."""
    env.jobs.index_fails = True
    for _attempt in range(2):  # כשל אינו "מרעיל" את הדגל: גם הניסיון השני מנסה, נכשל, ומסרב
        response = _post(env.app, path)
        assert (response.status_code, response.get_json()["error"]) == (503, backup_api._RESTORE_UNAVAILABLE_ERROR)
    assert env.jobs.docs == {} and env.service.calls == 0 and env.jobs.create_index_calls == 2

    env.jobs.index_fails = False
    assert _post(env.app, path).status_code == 200
    calls = env.jobs.create_index_calls
    env.executor.submitted.clear()
    env.jobs.docs.clear()
    assert _post(env.app, path).status_code == 200
    assert env.jobs.create_index_calls == calls


@pytest.mark.parametrize("path", ["/api/backup/restore", "/api/backup/restore-async"])
def test_without_a_real_database_no_restore_runs_and_the_indexes_stay_unverified(env, path):
    """מצב NoOp: ``insert_one`` "מצליח" בלי לכתוב, ו-``create_index`` מחזיר ``None`` בלי לעשות דבר. תביעה כזו אינה
    תביעה — ``503``, והאינדקסים אינם מסומנים כמוכנים, כדי שהקריאה הראשונה אחרי שהחיבור חוזר תאמת אותם."""
    env.dbm.has_real_database = False
    response = _post(env.app, path)

    assert (response.status_code, response.get_json()["error"]) == (503, backup_api._RESTORE_UNAVAILABLE_ERROR)
    assert backup_api._ensure_restore_indexes() is False
    assert backup_api._restore_indexes_ready is False
    assert (env.jobs.docs, env.jobs.create_index_calls, env.service.calls) == ({}, 0, 0)

    env.dbm.has_real_database = True  # החיבור חזר
    assert _post(env.app, path).status_code == 200
    assert backup_api._restore_indexes_ready is True

    # ואחרי שהאינדקסים כבר אומתו: מנהל שעבר ל-NoOp עדיין אינו תובע — הבדיקה רצה בכל תביעה, לא רק באימות.
    env.dbm.has_real_database = False
    env.executor.submitted.clear()
    env.jobs.docs.clear()
    assert _post(env.app, path).status_code == 503
    assert env.jobs.docs == {}


def test_indexes_that_read_back_with_another_spec_keep_restores_refused(env, monkeypatch):
    """``create_index`` שלא זרק אינו אימות: אינדקס בשם הזה עם מפרט אחר (למשל בלי ``unique``) אינו ההגנה."""
    original = env.jobs.create_index

    def _without_unique(key, **options):
        options.pop("unique", None)
        original(key, **options)

    monkeypatch.setattr(env.jobs, "create_index", _without_unique)
    assert _post(env.app).status_code == 503
    assert backup_api._restore_indexes_ready is False


# -- שחרור התביעה כשהכתיבה של הסוף נכשלת -----------------------------------------------


def test_a_summary_the_job_cannot_hold_is_replaced_by_one_line_and_the_claim_is_released(env):
    """תביעה שלא שוחררה חוסמת את המשתמש עד ה-TTL. ``DocumentTooLarge`` יורש מ-``bson.errors.InvalidDocument`` ולא
    מ-``PyMongoError`` — ולכן הוא נתפס בנפרד."""
    env.service.answer = {"ok": True, "restored": {"files": 3}, "errors": ["שורה"] * 7}
    env.jobs.update_failures = [DocumentTooLarge("'update' command document too large")]
    response = _post(env.app)

    assert response.get_json()["errors"] == ["שורה"] * 7  # התשובה עצמה מלאה
    [job] = env.jobs.docs.values()
    assert job["status"] == "done"
    assert job["result"]["restored"] == {"files": 3}
    assert job["result"]["errors"] == ["הסיכום המלא של השחזור לא נשמר (7 הודעות). מה ששוחזר נמצא בחשבון."]
    assert _post(env.app).status_code == 200


def test_a_summary_with_a_lone_surrogate_still_releases_the_claim(env):
    """``json.loads`` מייצר surrogate בודד מ-``"\\ud800"`` בגיבוי ערוך, והוא נכנס להודעות דרך שם של פתק. bson זורק עליו
    ``UnicodeEncodeError`` — לא ``PyMongoError`` ולא ``InvalidDocument``. עד דצמבר 2026 הוא עלה מתוך ה-``finally`` של
    הראוט: התשובה הפכה ל-500, והתביעה נשארה תפוסה עד ה-TTL."""
    env.service.answer = {"ok": False, "error": "שגיאה בפתק '\ud800'", "errors": ["שגיאה בשחזור הפתק '\ud800'"]}
    env.jobs.update_failures = [UnicodeEncodeError("utf-8", "\ud800", 0, 1, "surrogates not allowed")]
    response = _post(env.app)

    assert response.status_code == 200
    [job] = env.jobs.docs.values()
    assert job["status"] == "error"
    assert job["result"]["error"] == "שגיאה בפתק '?'"
    assert job["result"]["errors"] == ["הסיכום המלא של השחזור לא נשמר (1 הודעות). מה ששוחזר נמצא בחשבון."]


def test_when_both_writes_fail_the_claim_waits_for_the_ttl_and_says_so(env, caplog):
    env.jobs.update_failures = [PyMongoError("down"), PyMongoError("down")]
    with caplog.at_level("ERROR", logger=backup_api.logger.name):
        assert _post(env.app).status_code == 200

    assert _statuses(env.jobs) == ["running"]
    assert any("stays claimed until the TTL" in r.getMessage() for r in caplog.records)


# -- תקרת גוף הבקשה מול תקרת הקובץ ----------------------------------------------------------


def test_the_body_cap_leaves_room_for_the_multipart_envelope(env, monkeypatch):
    """ZIP בגודל התקרה בדיוק עובר; בית אחד מעליה — לא. עד דצמבר 2026 גוף הבקשה נבדק מול תקרת הקובץ עצמה, ולכן ZIP
    קרוב לתקרה, שהייצוא אישר, נדחה בגלל המעטפת."""
    monkeypatch.setattr(backup_api, "MAX_UPLOAD_SIZE", 1000)
    monkeypatch.setattr(backup_api, "_RESTORE_BODY_CAP", 1000 + 4 * 1024, raising=False)

    assert _post(env.app, body=b"x" * 1000).status_code == 200
    assert _post(env.app, body=b"x" * 1001).status_code == 413


def test_a_request_body_over_its_cap_is_refused_before_any_claim(env, monkeypatch):
    """הקובץ בגודל המותר, אבל שדה נוסף מעלה את **גוף הבקשה** מעל ``_RESTORE_BODY_CAP`` — ``413``, ושום תביעה לא נוצרת."""
    monkeypatch.setattr(backup_api, "MAX_UPLOAD_SIZE", 1000)
    monkeypatch.setattr(backup_api, "_RESTORE_BODY_CAP", 1000 + 4 * 1024)
    client = env.app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = USER
    response = client.post(
        "/api/backup/restore",
        data={"file": (BytesIO(b"x" * 1000), "b.zip"), "padding": "y" * (5 * 1024)},
        content_type="multipart/form-data",
    )

    assert response.status_code == 413
    assert (env.jobs.docs, env.service.calls) == ({}, 0)


# -- אין קורא שלישי שעוקף את התביעה ---------------------------------------------------

_SKIP_DIRS = frozenset({"tests", ".git", "node_modules", "venv", ".venv", "site-packages", "__pycache__", "docs"})

#: הפונקציות שקוראות ל-``restore_user_data``, ומי תובע לפני כל אחת מהן.
KNOWN_CALLERS = {
    ("webapp/backup_api.py", "restore_backup"): "restore_backup",
    ("webapp/backup_api.py", "_run_restore_in_background"): "restore_backup_async",
}


def _functions_calling(tree: ast.AST, attr: str) -> set[str]:
    found = set()
    for func in ast.walk(tree):
        if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for node in ast.walk(func):
                if isinstance(node, ast.Call) and isinstance(node.func, (ast.Attribute, ast.Name)):
                    name = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id
                    if name == attr:
                        found.add(func.name)
    return found


def test_every_caller_of_restore_user_data_is_behind_the_claim():
    """קורא חדש של ``restore_user_data`` חייב לתבוע קודם (``_claim_restore``) — אחרת שני שחזורים מקבילים לאותו
    משתמש כותבים פעמיים כל מה שהשירות בודק לפני שהוא כותב. הוסיפו אותו כאן רק אחרי שהוא תובע."""
    callers = set()
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT)
        if any(part in _SKIP_DIRS for part in rel.parts):
            continue
        source = path.read_text(encoding="utf-8")
        if "restore_user_data" not in source:
            continue
        for name in _functions_calling(ast.parse(source), "restore_user_data"):
            callers.add((rel.as_posix(), name))

    assert callers == set(KNOWN_CALLERS)
    tree = ast.parse((ROOT / "webapp/backup_api.py").read_text(encoding="utf-8"))
    claiming = _functions_calling(tree, "_claim_restore")
    assert set(KNOWN_CALLERS.values()) <= claiming
