"""מה מסירים מרשימת גיבויים — מדיניות אחת לגיבוי לדיסק ולגיבוי ל-Drive.

גיבוי מוסר רק כשמתקיימים **שני** התנאים יחד: הוא לא בין ``keep`` החדשים, וגם עברו עליו ``retention_days`` ימים. ``keep`` הוא לכן **מינימום** ולא מקסימום: בגיבוי יומי כל 30 הימים האחרונים נשארים גם כש-``keep`` הוא 10, כדי שגרסה מלפני כמה שבועות, מלפני תקלה שהתגלתה מאוחר, תהיה עדיין שם.

המודול טהור: הוא לא יודע מה זה דיסק או Drive, לא קורא שעון ולא מוחק. הוא לא מייבא את ``webapp``, כי גם הבוט אמור להשתמש בו.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable, List, Tuple, TypeVar

T = TypeVar("T")

#: הטווח של "לשמור לפחות" — מה שהמשתמש יכול לבחור בגיבוי ל-Drive, ומה שמתקבל כשהבחירה נקראת בחזרה (``stored_keep``). ההכרעה של אמיר, 30.12.2026.
KEEP_MIN = 3
KEEP_MAX = 30

#: המפתח בהעדפות ה-Drive שבו הבחירה של המשתמש נשמרת.
KEEP_PREFS_KEY = "keep_backups"


@dataclass(frozen=True)
class RankedBackup:
    """גיבוי אחד ברשימה: ``rank`` הוא המקום שלו מהחדש לישן (מ-1), ו-``expired`` אומר אם עברו עליו ימי השמירה."""

    id: Any
    rank: int
    expired: bool


def rank_backups(items: Iterable[Tuple[T, datetime]], *, retention_days: int, now: datetime) -> List[RankedBackup]:
    """מדרג את הגיבויים מהחדש לישן. ``items`` הם זוגות של מזהה וזמן יצירה.

    ``expired`` הוא גיל **גדול** מ-``retention_days`` ולא שווה לו. גיבויים מאותו רגע נשארים בסדר שבו הגיעו.
    """
    cutoff = now - timedelta(days=retention_days)
    newest_first = sorted(items, key=lambda item: item[1], reverse=True)
    return [RankedBackup(id=item_id, rank=rank, expired=created_at < cutoff) for rank, (item_id, created_at) in enumerate(newest_first, start=1)]


def backups_to_remove(items: Iterable[Tuple[T, datetime]], *, keep: int, retention_days: int, now: datetime) -> List[T]:
    """המזהים שהמדיניות מסירה, מהחדש לישן: מי שאינו בין ``keep`` החדשים **וגם** ``expired``."""
    ranked = rank_backups(items, retention_days=retention_days, now=now)
    return [backup.id for backup in ranked if backup.rank > keep and backup.expired]


def is_valid_keep(value: Any) -> bool:
    """האם ``value`` הוא מספר שלם בטווח ``KEEP_MIN``–``KEEP_MAX``. ``bool`` הוא ``int`` בפייתון, ולכן הוא נדחה במפורש."""
    return isinstance(value, int) and not isinstance(value, bool) and KEEP_MIN <= value <= KEEP_MAX


def stored_keep(value: Any, *, default: int) -> int:
    """המינימום לשמירה כפי שהוא נקרא מההעדפות: ``value`` אם הוא תקין (``is_valid_keep``), ואחרת ``default``.

    נבדק בכל קריאה ולא רק בשמירה: ההעדפות מגיעות גם מגיבוי ששוחזר, והמספר הזה קובע מה עובר לפח. ``default`` מגיע ממשתנה סביבה, ולכן גם הוא מוחזר בתוך הטווח.
    """
    if is_valid_keep(value):
        return value
    return min(max(default, KEEP_MIN), KEEP_MAX)
