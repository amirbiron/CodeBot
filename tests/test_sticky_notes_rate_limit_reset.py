"""האיפוס של מגבלת הקצב של ראוטי הפתקים מול בקשה שבאמצע — בשני חוטים אמיתיים.

``_rate_limit_check`` קורא את רשימת הבקשות של המשתמש, מחשב, ואחר כך כותב אותה בחזרה. בדיקות דפדפן
מריצות שרת אמיתי שמטפל בבקשות בחוטים משלו, ולכן בקשה יכולה להיות באמצע בדיוק כשהפיקסצ'ר ב-
``conftest.py`` מאפס בין טסטים. בלי מנעול משותף, הכתיבה של הבקשה מחזירה את **הרשימה שנקראה לפני
האיפוס** — עד תקרת הראוט — והטסט הבא מקבל 429 על משהו שלא הוא עשה.

**הבדיקה מכריחה את הסדר הזה ולא מקווה לו** (``claude-md-snippets/testing.md`` §3): המילון מוחלף
במילון שה-``get`` שלו עוצר אחרי הקריאה, עד שהבדיקה משחררת אותו, והאיפוס נשלח בחוט אחר בדיוק שם.
"""

from __future__ import annotations

import threading
import time

import pytest

pytest.importorskip("flask")


class _PausingLog(dict):
    """מילון ש-``get`` שלו מחזיק את מה שנקרא, מודיע, ומחכה לאות לפני שהוא מחזיר אותו."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.read_done = threading.Event()
        self.go = threading.Event()

    def get(self, key, default=None):
        value = super().get(key, default)
        self.read_done.set()
        assert self.go.wait(10), "הבדיקה לא שחררה את הקריאה"
        return value


def test_a_reset_during_a_request_is_not_undone_by_the_request(monkeypatch):
    """בקשה קוראת רשימה מלאה כמעט עד התקרה, ובאמצע — האיפוס. אחרי ששניהם נגמרו המגבלה ריקה, כי
    האיפוס מחכה שהבקשה תסיים. נופל בלי המנעול: האיפוס עובר מיד, והבקשה כותבת בחזרה את הרשימה הישנה."""
    import webapp.sticky_notes_api as api

    key = (7, "search")
    log = _PausingLog({key: [time.time()] * 50})
    monkeypatch.setattr(api, "_RATE_LOG", log)

    check = threading.Thread(target=api._rate_limit_check, args=(7, "search", 60))
    check.start()
    assert log.read_done.wait(10), "הבקשה לא הגיעה לקריאה"

    reset = threading.Thread(target=api.reset_rate_limits_for_tests)
    reset.start()
    # בלי מנעול האיפוס נגמר כאן מיד; עם מנעול הוא מחכה לבקשה, וההמתנה פשוט עוברת.
    reset.join(1.0)
    log.go.set()
    check.join(10)
    reset.join(10)

    assert not check.is_alive() and not reset.is_alive()
    assert dict(log) == {}, f"הבקשה החזירה את מה שנקרא לפני האיפוס: {len(log.get(key) or [])} רשומות"


def test_without_a_reset_the_request_is_counted():
    """המצב התקין, עוגן לבדיקה שמעל: בלי איפוס, בקשה שהתקבלה נרשמת במגבלה, ובקשה מעל התקרה נדחית."""
    import webapp.sticky_notes_api as api

    api.reset_rate_limits_for_tests()
    assert api._rate_limit_check(7, "search", 2) == (True, 0)
    assert api._rate_limit_check(7, "search", 2) == (True, 0)
    allowed, retry_after = api._rate_limit_check(7, "search", 2)
    assert allowed is False and retry_after >= 1
    assert len(api._RATE_LOG[(7, "search")]) == 2
