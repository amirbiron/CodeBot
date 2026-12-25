"""מונה יומי במונגו: "כמה פעמים היום", עד תקרה, לפי היום בשעון ישראל.

הצרכנים: המכסה היומית של היועץ (``services/advisor_store.py``), והמכסות של כלי ה-AI בעורך הציבורי
(``services/editor_ai_quota.py``) — של משתמש מחובר, של כתובת אחת ושל כל האורחים יחד. לכל אחד אוסף, מפתח ותקרה משלו;
הכלל — פעולה אטומית אחת, ויום קלנדרי בישראל — כתוב כאן פעם אחת (R6). עד 25.12.2026 הוא ישב בתוך ``take_daily_question``
של היועץ.

**המסמך:** ``_id`` = ``"<מפתח>:<YYYY-MM-DD>"``, ‏``count``, ‏``day``, ‏``created_at`` ומה שהצרכן מוסיף ב-``fields``. התאריך
במפתח, ולכן האיפוס בחצות אינו נשען על מחיקה: מחר הוא מסמך אחר. את הישנים מוחק אינדקס TTL על ``created_at``, שכל צרכן
מצהיר עליו במודול האוסף שלו (``advisor_collections.py``, ``editor_ai_collections.py``).

**ערוץ הכשל הוא חריגה:** כל כשל של המסד, וגם מסד no-op שלא מחזיר מסמך, הוא :class:`DailyCounterError`, והסיבה המקורית
ב-``__cause__``. ``None`` מ-:func:`take` אומר דבר אחד בלבד — התקרה מלאה.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, Mapping, Optional

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from utils import TimeUtils


class DailyCounterError(RuntimeError):
    """המונה לא נקרא או לא נכתב. הסיבה המקורית, כשיש, ב-``__cause__``."""


def israel_day(now: datetime) -> str:
    """התאריך בשעון ישראל, בצורה ``YYYY-MM-DD`` — "היום" של המונה.

    השרת רץ ב-UTC, ובלי ההמרה היום היה מתחלף בשתיים או שלוש בלילה.
    """
    return TimeUtils.to_israel_time(now).date().isoformat()


def seconds_until_next_day(now: datetime) -> int:
    """כמה שניות נשארו עד חצות הבאה בישראל, מעוגל למעלה — מתי המונה של היום מפסיק להיות "היום".

    החיסור ב-UTC ולא בין שתי שעות מקומיות: פייתון מחסר שני ערכים עם אותו ``tzinfo`` לפי השעון שעל הקיר, ובלילה שבו
    השעון זז היה חסר או עודף של שעה.
    """
    local = TimeUtils.to_israel_time(now)
    midnight = datetime.combine(local.date() + timedelta(days=1), time.min, tzinfo=local.tzinfo)
    remaining = midnight.astimezone(timezone.utc) - local.astimezone(timezone.utc)
    return -(-remaining // timedelta(seconds=1))


def _document_id(key: str, now: datetime) -> str:
    return f"{key}:{israel_day(now)}"


def take(collection: Any, key: str, limit: int, *, now: datetime,
         fields: Optional[Mapping[str, Any]] = None) -> Optional[int]:
    """סופר פעם אחת ב-``key`` של היום. מחזיר כמה נספרו עד עכשיו, כולל זו — או ``None`` כשהתקרה כבר מלאה, ואז לא נספר דבר.

    בדיקה ורישום בפעולה אטומית אחת. המסנן תופס את המסמך של היום רק כשנשאר בו מקום, ו-``upsert`` יוצר אותו בפעם הראשונה
    של היום. כשהתקרה מלאה המסנן לא תופס, ה-``upsert`` מנסה ליצור מסמך שני עם אותו ``_id``, ומונגו דוחה אותו — ``_id``
    ייחודי תמיד, בלי אינדקס שצריך ליצור. אותה דחייה מגיעה גם כשקריאה מקבילה יצרה את המסמך רגע לפני, ולכן אחריה יש ניסיון
    אחד בלי ``upsert``: הוא מצליח רק אם עדיין נשאר מקום.

    ``fields`` — שדות מזהים שנכתבים רק כשהמסמך נוצר.
    """
    selector = {"_id": _document_id(key, now), "count": {"$lt": limit}}
    created: Dict[str, Any] = {**(fields or {}), "day": israel_day(now), "created_at": now}
    try:
        try:
            doc = collection.find_one_and_update(
                selector,
                {"$inc": {"count": 1}, "$setOnInsert": created},
                upsert=True,
                return_document=ReturnDocument.AFTER,
            )
        except DuplicateKeyError:
            retry = collection.find_one_and_update(
                selector, {"$inc": {"count": 1}}, return_document=ReturnDocument.AFTER
            )
            return None if retry is None else retry["count"]
    except PyMongoError as exc:
        raise DailyCounterError("the daily counter could not be updated") from exc
    # עם upsert ו-AFTER מונגו מחזיר תמיד מסמך; None מגיע רק ממסד no-op
    if doc is None:
        raise DailyCounterError("the daily counter update returned no document")
    return doc["count"]


def read(collection: Any, key: str, *, now: datetime) -> int:
    """כמה נספרו היום ב-``key``, בלי לספור. ``0`` כשעוד אין מסמך להיום."""
    try:
        doc = collection.find_one({"_id": _document_id(key, now)}, {"_id": 0, "count": 1})
    except PyMongoError as exc:
        raise DailyCounterError("the daily counter could not be read") from exc
    return doc["count"] if doc else 0
