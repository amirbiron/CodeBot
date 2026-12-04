"""מתי התזכורת — הזמן שסוכן מוסר ל-``codekeeper_set_note_reminder``, מפוענח ונבדק לפני כל נגיעה במסד.

**לשרת אין אזור זמן של המשתמש.** הוובאפ מקבל אותו מהדפדפן בכל קביעה, ושום דבר לא נשמר על המשתמש.
לכן סוכן מוסר זמן בדיוק באחת משתי דרכים:

- **דקות מעכשיו** (``in_minutes``) — השרת מחשב לפי השעון שלו. זו הדרך לסוכן שאינו יודע מה השעה
  אצל המשתמש, או באיזה אזור הוא.
- **שעון קיר מקומי עם שם אזור זמן** (``local_time`` + ``time_zone``) — ``YYYY-MM-DDTHH:MM`` ושם IANA.
  ההמרה ל-UTC נעשית כאן, כדי שמעבר שעון קיץ יטופל במקום אחד, ולא בכל סוכן שמחשב offset לתאריך
  עתידי לפי היום.

**למה לא ``_parse_when_to_utc`` של הוובאפ.** הוא נכתב לדפדפן, שתמיד שולח ``datetime-local`` ו-``tz``
תקין, ושלושה דברים שאינם מפריעים שם הם תזכורת בשעה שגויה כאן: הוא חותך את המחרוזת ל-16 תווים, כך
ש-offset או ``Z`` נזרקים בשקט והשעה נקראת כמקומית; על אזור זמן שלא נמצא הוא נופל בשקט ל-UTC; והוא
מקבל גם טקסט חופשי. כאן כל אחד מהם הוא סירוב — ו**אין ברירת מחדל לאזור הזמן**: ברירת מחדל שקטה היא
תזכורת בשעה שגויה, בלי שום סימן, למשתמש שאינו באזור הזה.

**אזור זמן לצד דקות מעכשיו — מותר, ומשמש רק להד.** הדקות אינן תלויות באזור, ולכן הוא אינו משנה את
המועד; הוא רק מוסיף לתשובה את השעה המקומית, שסוכן יכול למסור למשתמש ("בעוד 90 דקות, ב-14:30").
אזור לא מוכר נדחה גם כאן: הוא סימן שמשהו אחר בקריאה שגוי.

**שעה מקומית שאינה קיימת, או שקיימת פעמיים** (מעבר שעון). ``datetime.replace(tzinfo=...)`` משאיר
``fold=0`` (PEP 495), ולכן בחור של האביב השעה נקראת לפי ה-offset שלפני המעבר, ובחפיפה של הסתיו
— המופע הראשון. נמדד על ``Asia/Jerusalem``, בפייתון 3.11 וב-3.13: ``2027-03-26T02:30`` ← 00:30 UTC,
שחוזר כ-``03:30+03:00``; ``2027-10-31T01:30`` ← 22:30 UTC, שחוזר כ-``01:30+03:00``. **ההד בתשובה מחושב
מהמועד, ולא מהקלט** (:func:`local_echo`), ולכן הסטייה נראית לסוכן במקום להיבלע.

**מודול קל**, כמו כל מודול בחבילה (הכלל שבראש ``mcp_server/__init__.py``): ספריית התקן בלבד.
"""

from __future__ import annotations

import functools
import re
import zoneinfo
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

__all__ = [
    "LOCAL_TIME_FORMAT",
    "MAX_IN_MINUTES",
    "MIN_IN_MINUTES",
    "REMINDER_MAX_DAYS",
    "ReminderTime",
    "local_echo",
    "resolve_reminder_time",
]

#: כמה ימים קדימה אפשר לקבוע. **ההחלטה היא "עד שנה"**, ו-366 ולא 365: "באותו תאריך בשנה הבאה" חוצה
#: לפעמים 29 בפברואר, ובקשה כזו אינה טעות. מעבר לזה — סירוב (``time_too_far``), כדי שטעות בשנה תיענה
#: בסירוב ולא בתזכורת שלא תגיע.
REMINDER_MAX_DAYS = 366

MIN_IN_MINUTES = 1
#: הדקות שמגיעות לתקרה בדיוק — נגזר מ-:data:`REMINDER_MAX_DAYS`, כדי ששתי הדרכים יסורבו באותו גבול.
MAX_IN_MINUTES = REMINDER_MAX_DAYS * 24 * 60

#: הצורה של ``local_time``, כמו שהיא מוצגת לסוכן בתיאור הפרמטר ובסירוב.
LOCAL_TIME_FORMAT = "YYYY-MM-DDTHH:MM"
_LOCAL_TIME_STRPTIME = "%Y-%m-%dT%H:%M"

#: ``[0-9]`` ולא ``\d``: ``\d`` של פייתון תופס גם ספרות של כתבים אחרים (``٢٠٢٦``).
_LOCAL_TIME_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}")
#: אותה צורה (אולי עם שניות), ואחריה ``Z`` או offset — הצורה שסוכן כותב כשהוא כבר המיר בעצמו.
_LOCAL_TIME_WITH_OFFSET_RE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?"
    r"(?:[Zz]|[+-][0-9]{2}(?::?[0-9]{2})?)"
)

#: שמות שיש בספריית אזורי הזמן ואינם אזור של משתמש: ``localtime`` הוא אזור הזמן של **השרת** (קישור
#: במערכת, ``/usr/share/zoneinfo/localtime``), ו-``Factory`` הוא "-00", אזור "לא ידוע". שניהם הם
#: בדיוק ברירת המחדל השקטה שההחלטה אוסרת, בשם אחר.
_NOT_A_USER_ZONE = frozenset({"localtime", "Factory"})


@functools.lru_cache(maxsize=1)
def _user_time_zones() -> frozenset[str]:
    """שמות אזורי הזמן שאפשר למסור — רשימת היתר, ולא ניסיון של ``ZoneInfo`` על כל מחרוזת.

    ``ZoneInfo`` על מחרוזת שרירותית זורק חמישה סוגים של חריגות (``ValueError`` על נתיב מוחלט, על
    ``..`` ועל תו null; ``ZoneInfoNotFoundError``; ``OSError`` על שם ארוך מדי — נמדד בפייתון 3.13),
    ונוגע במערכת הקבצים. כאן השם נבדק קודם מול ``zoneinfo.available_timezones()`` — כל המפתחות
    בספריית ``tzdata`` ובנתיב ``TZPATH``, בלי ``posixrules`` ובלי ``right/`` ו-``posix/``
    (``Lib/zoneinfo/_tzpath.py``) — ורק שם מתוך הרשימה מגיע ל-``ZoneInfo``.

    **נשמר בזיכרון אחרי הקריאה הראשונה**: הפונקציה פותחת קבצים בכל קריאה (כ-22ms, 599 שמות, נמדד).
    ``lru_cache`` מפרסם את התוצאה רק אחרי שהיא חושבה, ושתי קריאות מקבילות ראשונות מחשבות אותה פעמיים
    ומקבלות אותה רשימה.
    """
    return frozenset(zoneinfo.available_timezones() - _NOT_A_USER_ZONE)


@dataclass(frozen=True)
class ReminderTime:
    """המועד שנקבע, ואזור הזמן להד בתשובה (``None`` כשלא נמסר)."""

    remind_at: datetime
    zone: ZoneInfo | None


def local_echo(value: Any, zone: ZoneInfo | None) -> str | None:
    """המועד בשעון הקיר של ``zone``, ``YYYY-MM-DDTHH:MM`` עם ה-offset — או ``None`` כשאין אזור או מועד.

    **מחושב מהמועד ולא מהקלט**: שעה שנפלה בחור של מעבר שעון חוזרת כשעה שאחריו, והחפיפה חוזרת עם
    ה-offset שנבחר — ובשני המקרים הסוכן רואה מה נקבע ולא מה ששלח. ערך נאיבי הוא UTC (כמו כל ערך
    מהמסד, ``file_dates.as_utc``).
    """
    if zone is None or not isinstance(value, datetime):
        return None
    aware = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    return aware.astimezone(zone).isoformat(timespec="minutes")


def _now_answer(now: datetime, zone: ZoneInfo | None) -> dict[str, Any]:
    """השעה של השרת, לסירוב על מועד: סוכן בלי שעון יכול לתקן ממנה."""
    out: dict[str, Any] = {"utc": now.astimezone(timezone.utc).isoformat(timespec="seconds")}
    local = local_echo(now, zone)
    if local is not None:
        out["local_time"] = local
    return out


def _zone_or_refusal(time_zone: Any) -> ZoneInfo | dict[str, Any]:
    zones = _user_time_zones()
    if not zones:
        # בלי ספריית אזורי זמן כל שם היה נענה ``unknown_time_zone`` — ותולה בסוכן טעות שאינה שלו.
        # ``tzdata`` ב-``requirements/base.txt`` הוא מה שמונע את זה בשרת בלי ספרייה של המערכת.
        return {
            "ok": False,
            "error": "time_zones_unavailable",
            "hint": "the server cannot read time zones right now — pass in_minutes instead",
        }
    if not isinstance(time_zone, str) or time_zone not in zones:
        return {
            "ok": False,
            "error": "unknown_time_zone",
            "hint": 'an IANA time zone name, exactly as written there, such as "Asia/Jerusalem" or '
            '"America/New_York"',
        }
    return ZoneInfo(time_zone)


def resolve_reminder_time(
    *, in_minutes: Any, local_time: Any, time_zone: Any, now: datetime
) -> ReminderTime | dict[str, Any]:
    """המועד שהסוכן ביקש — או **סירוב**, בלי לגעת במסד.

    :param now: ההווה של הקריאה, מודע-אזור. הקורא מעביר את אותו רגע גם לכתיבה ולחישוב הזמן שנותר.
    :returns: :class:`ReminderTime`, או מילון סירוב (``ok: False``) — הקורא מזהה אותו ב-``isinstance``.

    **הסדר הוא החוזה:** קודם הצורה של הבקשה (שתי הדרכים יחד, אף אחת), אחר כך אזור הזמן, ורק אז
    הערך — כך שקריאה עם כמה טעויות נענית על הטעות שמכריעה את השאר. צירופים סותרים נדחים במפורש
    ולא מוכרעים בשקט.

    ``in_minutes`` נבדק כאן שוב (``int`` שאינו ``bool``) גם אחרי ``StrictInt`` בסכימה: הסכימה חלה רק על
    מי שמגיע דרך ``tools/call``, וה-handler נקרא גם ישירות. ``bool`` הוא תת-טיפוס של ``int`` בפייתון,
    ולכן הוא מוחרג במפורש.
    """
    if in_minutes is not None and local_time is not None:
        return {
            "ok": False,
            "error": "in_minutes_and_local_time",
            "hint": "pass exactly one: in_minutes, or local_time with time_zone",
        }
    if in_minutes is None and local_time is None:
        return {
            "ok": False,
            "error": "time_required",
            "hint": "pass in_minutes, or local_time with time_zone",
        }

    zone: ZoneInfo | None = None
    if time_zone is not None:
        resolved = _zone_or_refusal(time_zone)
        if isinstance(resolved, dict):
            return resolved
        zone = resolved

    if in_minutes is not None:
        if (
            isinstance(in_minutes, bool)
            or not isinstance(in_minutes, int)
            or not MIN_IN_MINUTES <= in_minutes <= MAX_IN_MINUTES
        ):
            return {"ok": False, "error": "invalid_in_minutes", "min": MIN_IN_MINUTES, "max": MAX_IN_MINUTES}
        return ReminderTime(remind_at=now + timedelta(minutes=in_minutes), zone=zone)

    if zone is None:
        return {
            "ok": False,
            "error": "local_time_needs_time_zone",
            "hint": "pass time_zone with local_time (an IANA name); if you do not know the user's "
            "time zone, ask them or use in_minutes",
        }
    if not isinstance(local_time, str) or not _LOCAL_TIME_RE.fullmatch(local_time):
        if isinstance(local_time, str) and _LOCAL_TIME_WITH_OFFSET_RE.fullmatch(local_time):
            return {
                "ok": False,
                "error": "local_time_has_offset",
                "hint": f"pass the wall-clock time alone ({LOCAL_TIME_FORMAT}) and its zone in time_zone; "
                "the server converts it, including daylight saving time",
            }
        return {"ok": False, "error": "invalid_local_time", "expected": LOCAL_TIME_FORMAT}
    try:
        wall = datetime.strptime(local_time, _LOCAL_TIME_STRPTIME)
    except ValueError:
        # הצורה נכונה והתאריך אינו קיים (חודש 13, 30 בפברואר, 24:00).
        return {"ok": False, "error": "invalid_local_time", "expected": LOCAL_TIME_FORMAT}
    try:
        remind_at = wall.replace(tzinfo=zone).astimezone(timezone.utc)
    except OverflowError:
        # תאריך בקצה הטווח של ``datetime`` שההמרה שלו יוצאת ממנו (``0001-01-01T00:30`` ב-
        # ``Asia/Jerusalem``, ``9999-12-31T23:59`` ב-``America/New_York`` — נמדד). שניהם רחוקים מכל
        # מועד מותר, ולכן הסירוב הוא של המועד ולא של הצורה, לפי הצד של הטווח שבו הם נפלו.
        if wall.year <= now.year:
            return {"ok": False, "error": "time_in_past", "now": _now_answer(now, zone)}
        return {"ok": False, "error": "time_too_far", "max_days": REMINDER_MAX_DAYS, "now": _now_answer(now, zone)}
    if remind_at <= now:
        return {"ok": False, "error": "time_in_past", "now": _now_answer(now, zone)}
    if remind_at > now + timedelta(days=REMINDER_MAX_DAYS):
        return {
            "ok": False,
            "error": "time_too_far",
            "max_days": REMINDER_MAX_DAYS,
            "now": _now_answer(now, zone),
        }
    return ReminderTime(remind_at=remind_at, zone=zone)
