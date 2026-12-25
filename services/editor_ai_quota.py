"""המכסות היומיות של כלי ה-AI בעורך הציבורי (``/markdown-editor``) — משותפות לכל הכלים שם, ולא רק ל"תעשה סדר".

**שתי מכסות של האדם, ושתי תקרות שמגינות על הכסף.**

- **המכסה האישית** — :data:`USER_DAILY_LIMIT` למשתמש מחובר, במונה במסד; :data:`GUEST_DAILY_LIMIT` לאורח, בעוגייה חתומה
  שלו (:func:`dump_guest_cookie`), בלי מזהה אורח ובלי רשומה במסד. היא נספרת רק אחרי שהטקסט הוחלף בעורך, בבקשה נפרדת של
  הדפדפן: בלי מסירה לא מורידים מהמכסה, ובספק הולכים לקראת המשתמש (החלטת המשתמש מ-24.12.2026). לכן לפני הקריאה למודל רק
  קוראים אותה, וכשל, ניתוק, תשובה קטועה, טקסט שאין מה לשנות בו וסגירה באמצע לא נספרים — בלי טיפול מיוחד בכל מקרה. שני
  טאבים שעוברים יחד את המכסה באחד הם בסדר.
- **התקרות של האורחים** — :data:`IP_DAILY_LIMIT` לכתובת ו-:data:`GUESTS_DAILY_LIMIT` לכל האורחים יחד
  (:func:`take_guest_call`). הן סופרות כל קריאה למודל, לפניה, גם כזו שנכשלת — גם היא עולה — ושימוש לא מוחזר אליהן. עוגייה
  אפשר למחוק ולהתחיל מ-3 שוב, ובשביל זה הן כאן.

**הכתובת לא נשמרת ולא נרשמת:** המפתח של המונה שלה הוא HMAC של התאריך ושל הכתובת, ולכן הוא מתחלף כל יום
(:func:`_ip_counter_key`).

המונים ב-``services/daily_counter.py``, האוסף והמחיקה שלו ב-``editor_ai_collections.py``. "יום" הוא יום קלנדרי בשעון
ישראל. כל כשל של המסד הוא :class:`QuotaUnavailable`; הקורא מחליט מה זה אומר — לפני קריאה למודל זה סירוב, כי אי אפשר
לדעת כמה נשאר.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Optional

import pymongo
from itsdangerous import BadData, URLSafeSerializer

from editor_ai_collections import USAGE_COLLECTION
from services import daily_counter

logger = logging.getLogger(__name__)

USER_DAILY_LIMIT = 5
GUEST_DAILY_LIMIT = 3
IP_DAILY_LIMIT = 15
GUESTS_DAILY_LIMIT = 200

#: התקרה על כל פנייה למסד מכאן, ב-``pymongo.timeout``: ללקוח של הוובאפ אין תקרה על קריאה מהרשת (``get_db``). המונה הוא
#: מסמך אחד לפי ``_id``, ואחת הפניות היא בזמן הטעינה של העמוד הציבורי, ולכן קצרה מזו של קריאת קובץ
#: (``FILE_DB_TIMEOUT_SECONDS`` ב-``services/user_file_read.py``).
DB_TIMEOUT_SECONDS = 2.0

GUEST_COOKIE_NAME = "editor_ai_uses"
#: יממה. התאריך שבתוך העוגייה הוא שקובע מתי הספירה מתאפסת, וזה רק הזמן שהדפדפן שומר אותה.
GUEST_COOKIE_MAX_AGE_SECONDS = 24 * 60 * 60
#: מפריד את החתימה של העוגייה הזו מחתימות אחרות באותו ``SECRET_KEY`` (העוגייה של ה-session): ערך שנחתם שם לא תקף כאן.
_GUEST_COOKIE_SALT = "editor-ai-guest-uses"

_GUESTS_COUNTER_KEY = "guests"

#: מה מלא, כש-:func:`take_guest_call` מסרבת — ללוג ולאירוע בלבד. הגולש רואה אותה הודעה על שתיהן.
CEILING_IP = "ip"
CEILING_ALL_GUESTS = "all_guests"


class QuotaUnavailable(RuntimeError):
    """המונה לא נקרא או לא נכתב, ולכן לא ידוע כמה נשאר."""


@dataclass(frozen=True)
class Quota:
    """המכסה האישית של מי ששלח את הבקשה: ``limit`` ליום, ``used`` כמה כבר נספרו, ו-``guest`` — אורח ולא משתמש מחובר."""

    limit: int
    used: int
    guest: bool

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)

    def as_json(self, now: datetime) -> Dict[str, Any]:
        """מה שהדפדפן מקבל. ``resets_in`` — כמה שניות עד חצות בישראל, כדי שעמוד שנשאר פתוח מאתמול לא יגיד שהמכסה של היום
        נגמרה."""
        return {
            "limit": self.limit,
            "remaining": self.remaining,
            "guest": self.guest,
            "resets_in": daily_counter.seconds_until_next_day(now),
        }


def _collection(db: Any) -> Any:
    if db is None:
        raise QuotaUnavailable("no database handle")
    return db[USAGE_COLLECTION]


def _user_counter_key(user_id: int) -> str:
    return f"user:{user_id}"


def _ip_counter_key(network: str, secret: str, now: datetime) -> str:
    """``network`` הוא מ-``webapp.visitor_ip.visitor_network``. התאריך בתוך ה-HMAC, ולכן אי אפשר לקשר בין המונים של אותה
    כתובת בשני ימים; והמפתח הסודי הוא שמונע לגלות כתובת בניסוי של כולן."""
    message = f"editor-ai-ip:{daily_counter.israel_day(now)}:{network}"
    return "ip:" + hmac.new(secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------------------------------------- המכסה האישית


def user_quota(db: Any, user_id: int, now: datetime) -> Quota:
    """המכסה של משתמש מחובר, בלי לספור."""
    try:
        with pymongo.timeout(DB_TIMEOUT_SECONDS):
            used = daily_counter.read(_collection(db), _user_counter_key(user_id), now=now)
    except daily_counter.DailyCounterError as exc:
        raise QuotaUnavailable("the user's quota could not be read") from exc
    return Quota(limit=USER_DAILY_LIMIT, used=used, guest=False)


def count_user_use(db: Any, user_id: int, now: datetime) -> Quota:
    """סופר שימוש אחד של משתמש מחובר, ומחזיר את המכסה אחריו. מכסה שכבר מלאה (שני טאבים) נשארת מלאה."""
    try:
        with pymongo.timeout(DB_TIMEOUT_SECONDS):
            used = daily_counter.take(_collection(db), _user_counter_key(user_id), USER_DAILY_LIMIT, now=now)
    except daily_counter.DailyCounterError as exc:
        raise QuotaUnavailable("the user's use could not be counted") from exc
    return Quota(limit=USER_DAILY_LIMIT, used=USER_DAILY_LIMIT if used is None else used, guest=False)


def _guest_serializer(secret: str) -> URLSafeSerializer:
    return URLSafeSerializer(secret, salt=_GUEST_COOKIE_SALT)


def guest_quota(cookie: Optional[str], secret: str, now: datetime) -> Quota:
    """המכסה של אורח, מהעוגייה שלו. בלי עוגייה, עם חתימה לא תקינה או עם עוגייה של יום אחר — עוד לא נספר לו דבר היום."""
    used = 0
    if cookie:
        try:
            payload = _guest_serializer(secret).loads(cookie)
        except BadData:  # הבסיס של ``BadSignature`` ושל ``BadPayload`` (itsdangerous 2.2.0, ``exc.py``)
            payload = None
        # החתימה מוכיחה שאנחנו כתבנו את הערך, ולא שהוא נכתב בצורה של היום — גרסה קודמת של הקוד יכלה לכתוב אחרת
        if isinstance(payload, dict) and payload.get("day") == daily_counter.israel_day(now):
            count = payload.get("used")
            if isinstance(count, int) and not isinstance(count, bool) and count > 0:
                used = count
    return Quota(limit=GUEST_DAILY_LIMIT, used=used, guest=True)


def count_guest_use(quota: Quota) -> Quota:
    """המכסה של האורח אחרי עוד שימוש אחד. הספירה עצמה היא העוגייה שהראוט שולח (:func:`dump_guest_cookie`)."""
    return Quota(limit=quota.limit, used=min(quota.limit, quota.used + 1), guest=True)


def dump_guest_cookie(quota: Quota, secret: str, now: datetime) -> str:
    """הערך של העוגייה: התאריך וכמה נספרו, חתומים."""
    return _guest_serializer(secret).dumps({"day": daily_counter.israel_day(now), "used": quota.used})


# ---------------------------------------------------------------------------------------------- התקרות של האורחים


def take_guest_call(db: Any, network: Optional[str], secret: str, now: datetime) -> Optional[str]:
    """סופר קריאה אחת של אורח למודל, לפני שהיא נשלחת. ``None`` — מותר; ``CEILING_*`` — התקרה הזו מלאה, ואין לקרוא למודל.

    **הכתובת קודם:** כתובת שסיימה את שלה לא מגיעה למונה המשותף, ולכן לא יכולה לרוקן אותו לאחרים. קריאה שהתקרה המשותפת
    סירבה לה כבר נספרה לכתובת, וזה לא משנה כלום: עד חצות גם שאר האורחים מסורבים.

    ``network`` הוא ``None`` כשאין כתובת לספור לפיה (``visitor_network``). אז סופרים רק במונה המשותף, ונרשמת אזהרה: מונה
    אחד לכל מי שאין לו כתובת היה חוסם את כל האורחים אחרי :data:`IP_DAILY_LIMIT`.
    """
    collection = _collection(db)
    try:
        with pymongo.timeout(DB_TIMEOUT_SECONDS):
            if network is None:
                logger.warning("editor ai: CF-Connecting-IP is missing or invalid; the per-address ceiling was skipped")
            elif daily_counter.take(collection, _ip_counter_key(network, secret, now), IP_DAILY_LIMIT, now=now) is None:
                return CEILING_IP
            if daily_counter.take(collection, _GUESTS_COUNTER_KEY, GUESTS_DAILY_LIMIT, now=now) is None:
                return CEILING_ALL_GUESTS
    except daily_counter.DailyCounterError as exc:
        raise QuotaUnavailable("the guest ceilings could not be counted") from exc
    return None
