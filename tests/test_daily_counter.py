"""המונה היומי המשותף (``services/daily_counter.py``) — מה שאפשר לבדוק בלי שרת: "היום" בשעון ישראל, וערוץ הכשל.

הספירה עצמה תחת בקשות מקבילות, שהיא הבטחה של השרת, ב-``tests/test_advisor_store_mongo.py`` וב-
``tests/test_editor_ai_quota_mongo.py``.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from pymongo.errors import OperationFailure

from _fake_mongo import FakeDB
from database.manager import NoOpDB
from services import daily_counter

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)


def test_the_day_is_the_israel_date():
    # 22.10.2026 — שעון קיץ בישראל, UTC+3
    assert daily_counter.israel_day(datetime(2026, 10, 22, 20, 59, tzinfo=timezone.utc)) == "2026-10-22"
    assert daily_counter.israel_day(datetime(2026, 10, 22, 21, 0, tzinfo=timezone.utc)) == "2026-10-23"
    # אחרי סוף שעון הקיץ — UTC+2
    winter = datetime(2026, 12, 1, 22, 0, tzinfo=timezone.utc)
    assert daily_counter.israel_day(winter) == "2026-12-02"
    assert daily_counter.israel_day(winter - timedelta(minutes=1)) == "2026-12-01"


@pytest.mark.parametrize("now, hours", [
    (datetime(2026, 12, 25, 22, 0, tzinfo=timezone.utc), 24),  # בדיוק חצות בישראל: היום החדש כולו
    (datetime(2026, 12, 25, 21, 0, tzinfo=timezone.utc), 1),
    # הלילה שבו שעון הקיץ נגמר (25.10.2026) הוא יום של 25 שעות, והלילה שבו הוא מתחיל (26.3.2027) — של 23
    (datetime(2026, 10, 24, 21, 0, tzinfo=timezone.utc), 25),
    (datetime(2027, 3, 25, 22, 0, tzinfo=timezone.utc), 23),
], ids=["midnight", "last-hour", "clock-back", "clock-forward"])
def test_the_time_to_the_next_day_is_real_time(now, hours):
    seconds = daily_counter.seconds_until_next_day(now)
    assert seconds == hours * 3600
    # וזה באמת הרגע שבו המונה מתחלף
    assert daily_counter.israel_day(now + timedelta(seconds=seconds - 1)) == daily_counter.israel_day(now)
    assert daily_counter.israel_day(now + timedelta(seconds=seconds)) != daily_counter.israel_day(now)


def test_counting_stops_at_the_limit_and_reading_does_not_count():
    counters = FakeDB()["counters"]
    assert daily_counter.read(counters, "k", now=NOW) == 0
    assert [daily_counter.take(counters, "k", 2, now=NOW, fields={"who": 7}) for _ in range(4)] == [1, 2, None, None]
    assert [daily_counter.read(counters, "k", now=NOW) for _ in range(2)] == [2, 2]
    [doc] = counters.docs
    assert doc == {"_id": "k:2026-12-25", "count": 2, "day": "2026-12-25", "created_at": NOW, "who": 7}
    # מפתח אחר ויום אחר הם מונים אחרים
    assert daily_counter.take(counters, "other", 2, now=NOW) == 1
    assert daily_counter.take(counters, "k", 2, now=NOW + timedelta(days=1)) == 1


class _Broken:
    def find_one(self, *_a, **_k):
        raise OperationFailure("boom")

    find_one_and_update = find_one


@pytest.mark.parametrize("call", [
    lambda c: daily_counter.take(c, "k", 5, now=NOW), lambda c: daily_counter.read(c, "k", now=NOW),
], ids=["take", "read"])
def test_a_database_failure_is_never_an_answer(call):
    with pytest.raises(daily_counter.DailyCounterError) as caught:
        call(_Broken())
    assert isinstance(caught.value.__cause__, OperationFailure)


def test_a_noop_database_does_not_count():
    """מסד no-op מחזיר ``None`` בלי לזרוק, ו-``None`` מ-``take`` אומר "התקרה מלאה" — ולכן זה כשל (K11)."""
    with pytest.raises(daily_counter.DailyCounterError):
        daily_counter.take(NoOpDB()["counters"], "k", 5, now=NOW)
