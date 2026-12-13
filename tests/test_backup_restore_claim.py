"""שחזור אחד לכל משתמש בכל רגע — בשני הראוטים של השחזור.

כל בדיקת "כבר קיים" של ``restore_user_data`` (זהות של פתק ושל שרשור, כפילות גוף, תקרות) היא קריאה ואז כתיבה,
בלי אינדקס ייחודי מאחוריה. היא נכונה רק כל עוד אין שני שחזורים מקבילים לאותו משתמש — ואת זה אוכפת התביעה ב-
``restore_jobs`` (``_claim_restore`` ב-``webapp/backup_api.py``, מעל האינדקס הייחודי
``restore_jobs_one_running_per_user``). **עד דצמבר 2026 רק הראוט האסינכרוני תבע**, ושחזור דרך ``/api/backup/restore``
רץ במקביל לשחזור אחר.

הבדיקות עוברות דרך הראוטים עצמם (``test_client`` של Flask), ובדיקת המקביליות שולחת שתי בקשות **במקביל**: השחזור
הראשון נעצר בתוך השירות עד שהשנייה נענתה. הדמה של ``restore_jobs`` מחקה את האינדקס הייחודי החלקי — ``insert_one``
של job רץ שני לאותו משתמש נדחה ב-``DuplicateKeyError``. מול האינדקס האמיתי — הטסט
``test_the_real_index_lets_one_restore_run_per_user`` ב-``tests/test_personal_backup_restore_mongo.py``.
"""

from __future__ import annotations

import ast
import threading
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask
from pymongo.errors import DuplicateKeyError

import webapp.backup_api as backup_api

USER = 4242
ROOT = Path(__file__).resolve().parents[1]
#: כמה זמן בדיקת המקביליות מחכה לבקשה השנייה. בקוד התקין היא נענית ב-409 מיד.
WAIT_SECONDS = 5


class _Jobs:
    """``restore_jobs`` — עם האכיפה של ``restore_jobs_one_running_per_user``: ייחודי על ``user_id``, רק ב-``running``."""

    def __init__(self):
        self.docs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def insert_one(self, doc):
        with self._lock:
            if doc.get("status") == "running" and any(
                d["user_id"] == doc["user_id"] and d.get("status") == "running" for d in self.docs.values()
            ):
                raise DuplicateKeyError("E11000 duplicate key error index: restore_jobs_one_running_per_user")
            self.docs[doc["_id"]] = dict(doc)

    def update_one(self, query, update):
        with self._lock:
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
                self.release.wait(WAIT_SECONDS)
            if self.raises:
                raise RuntimeError("boom")
            return {"ok": True, "restored": {}, "errors": []}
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
    monkeypatch.setattr(backup_api, "_get_db", lambda: SimpleNamespace(db=SimpleNamespace(restore_jobs=jobs)))
    monkeypatch.setattr(backup_api, "_get_backup_service", lambda: service)
    monkeypatch.setattr(backup_api, "_restore_executor", executor)
    app = Flask(__name__)
    app.secret_key = "test"
    app.register_blueprint(backup_api.backup_bp)
    return SimpleNamespace(app=app, jobs=jobs, service=service, executor=executor)


def _post(app, path="/api/backup/restore"):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = USER
    return client.post(path, data={"file": (BytesIO(b"PK"), "b.zip")}, content_type="multipart/form-data")


def _statuses(jobs):
    return sorted(doc["status"] for doc in jobs.docs.values())


def test_two_sync_restores_of_the_same_user_never_run_at_once(env):
    env.service.hold = True
    answers: dict[str, int] = {}

    first = threading.Thread(target=lambda: answers.setdefault("first", _post(env.app).status_code))
    first.start()
    assert env.service.entered.wait(WAIT_SECONDS)
    second = threading.Thread(target=lambda: answers.setdefault("second", _post(env.app).status_code))
    second.start()
    second.join(WAIT_SECONDS / 2)  # בקוד התקין — 409 מיד; בקוד הישן היא נכנסת לשירות ומחכה שם
    env.service.release.set()
    first.join(WAIT_SECONDS)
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
