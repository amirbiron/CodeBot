"""המכסות של כלי ה-AI בעורך הציבורי מול **מונגו אמיתי**: הספירה תחת בקשות מקבילות, והאינדקס שמוחק.

דמה לא יכולה לבדוק את אלה: שהתקרה נאכפת כשמאות בקשות מגיעות יחד — הדחייה של ``_id`` כפול היא של השרת — ומה השרת יצר
מהמפרט של האינדקס. הכללים עצמם, בלי שרת, ב-``tests/test_editor_tidy_route.py``.

רצות כש-``NOTE_FONTS_TEST_MONGO_URI`` מוגדר (``wired_mongo`` ב-``tests/conftest.py``), כמו ב-``ci.yml``.
"""

from __future__ import annotations

import threading
import types
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("flask")

from editor_ai_collections import USAGE_COLLECTION, USAGE_RETENTION_DAYS, editor_ai_indexes  # noqa: E402
from services import editor_ai_quota as quota  # noqa: E402
from services import editor_tidy_service as svc  # noqa: E402
from services import llm_call  # noqa: E402

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)


def _together(jobs):
    """מריץ את ``jobs`` בחוטים שמשתחררים יחד. ברצף, קוד שקורא ואז כותב היה עובר את הבדיקה."""
    barrier = threading.Barrier(len(jobs))
    results, errors = [], []

    def run(job):
        barrier.wait()
        try:
            results.append(job())
        except BaseException as exc:  # noqa: BLE001 — הבדיקה מדווחת על כל חריגה מחוט
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(job,)) for job in jobs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=50)
    assert errors == []
    return results


@pytest.fixture
def db(wired_mongo):
    return wired_mongo.get_db()


def test_six_uses_at_once_stop_at_five(db):
    results = _together([lambda: quota.count_user_use(db, 42, NOW).remaining for _ in range(6)])
    assert sorted(results) == [0, 0, 1, 2, 3, 4]
    [doc] = db[USAGE_COLLECTION].find()
    assert doc["_id"] == "user:42:2026-12-25" and doc["count"] == 5
    assert isinstance(doc["created_at"], datetime)  # שדה ה-TTL נשמר כתאריך, אחרת הוא לא פג


def test_201_guests_at_once_make_200_model_calls(wired_mongo, db, monkeypatch):
    """דרך הנתיב: 201 אורחים, כל אחד מכתובת משלו. בדיוק 200 מגיעים למודל, והבקשה שאחריהם מסורבת בלי לקרוא לו."""
    calls = []
    for name, value in (("API_KEY", "k"), ("BASE_URL", "https://llm.example.test/v1"), ("MODEL", "m")):
        monkeypatch.setenv(f"EDITOR_TIDY_{name}", value)
    monkeypatch.setattr(svc, "deadline_enforceable", lambda: True)
    monkeypatch.setattr(svc, "emit_event", lambda *a, **k: None)
    monkeypatch.setattr(svc.llm_call, "call_model_answer",
                        lambda *a, **k: calls.append(1) or llm_call.ModelAnswer("# טוב", "stop"))

    def guest(i):
        ip = f"198.51.{100 + i // 250}.{i % 250 + 1}"
        response = wired_mongo.app.test_client().post(
            "/api/markdown-editor/tidy", json={"text": "טקסט"}, headers={"CF-Connecting-IP": ip, "X-Forwarded-For": ip})
        return response.status_code, response.get_json().get("error")

    results = _together([lambda i=i: guest(i) for i in range(201)])
    assert results.count((200, None)) == 200 and results.count((429, "guest_ceiling_reached")) == 1
    assert len(calls) == 200
    assert guest(240) == (429, "guest_ceiling_reached") and len(calls) == 200


def test_one_address_at_once_stops_at_fifteen(db):
    results = _together([lambda: quota.take_guest_call(db, "192.0.2.1", "s", NOW) for _ in range(40)])
    assert results.count(None) == 15 and results.count(quota.CEILING_IP) == 25
    assert db[USAGE_COLLECTION].find_one({"_id": "guests:2026-12-25"})["count"] == 15


def test_the_counters_start_over_at_israel_midnight(db):
    before = datetime(2026, 12, 25, 21, 59, tzinfo=timezone.utc)
    for _ in range(6):
        quota.count_user_use(db, 1, before)
    assert quota.user_quota(db, 1, before).remaining == 0
    assert quota.user_quota(db, 1, before + timedelta(minutes=1)).remaining == 5


def test_startup_creates_the_ttl_index(db):
    """דרך ``DatabaseManager``, המסלול שכל עלייה עוברת בו, ומה שהשרת באמת יצר."""
    from database.manager import DatabaseManager

    fake = types.SimpleNamespace(db=db)
    create = types.MethodType(DatabaseManager.safe_create_index, fake)
    assert DatabaseManager._create_editor_ai_indexes(fake, create) == {"editor_ai_daily_usage_ttl": True}
    index = {ix["name"]: ix for ix in db[USAGE_COLLECTION].list_indexes()}["editor_ai_daily_usage_ttl"]
    assert dict(index["key"]) == {"created_at": 1} and index["expireAfterSeconds"] == USAGE_RETENTION_DAYS * 86400
    assert [spec["name"] for spec in editor_ai_indexes()] == ["editor_ai_daily_usage_ttl"]
