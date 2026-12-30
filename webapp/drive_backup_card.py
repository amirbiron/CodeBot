"""הנתונים של הכרטיס "גיבוי אוטומטי ל-Drive" בעמוד ההגדרות.

שתי קריאות נפרדות. ``card_status`` נגזרת מההעדפות השמורות בלבד, ולכן הכרטיס מוצג מיד. ``load_drive_backups`` שואלת את גוגל, והכרטיס מבקש אותה אחרי שהוא כבר על המסך: גוגל איטי או לא עונה — רק הרשימה מציגה הודעה.

מה שמחושב כאן לא מחושב שוב ב-JavaScript: באיזה מצב "הבא בתור", ומה יעבור לפח בגיבוי הבא.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from drive_owner import WEBAPP as DRIVE_OWNER, drive_fields
from file_dates import parse_backup_time
from services.backup_retention import KEEP_MAX, KEEP_MIN, rank_backups
from webapp import backup_scheduler as scheduler

#: הרשימה לא נטענה: גוגל דחה את החיבור, וצריך להתחבר מחדש.
LIST_AUTH_REQUIRED = "auth_required"
#: הרשימה לא נטענה מכל סיבה אחרת. הפרטים בשורת ``drive_call_failed``.
LIST_UNAVAILABLE = "unavailable"


class BackupListUnavailable(Exception):
    """רשימת הגיבויים לא נטענה מ-Drive. ``reason`` הוא ``LIST_AUTH_REQUIRED`` או ``LIST_UNAVAILABLE``."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _last_attempt(prefs: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """"גיבוי אחרון": מתי נגמר הניסיון האחרון, סיבת הכשל שלו (``None`` בהצלחה), ומתי גיבוי הצליח לאחרונה. ``None`` כשעוד לא היה גיבוי.

    מי שגיבה לפני שהניסיונות נרשמו מוכר רק לפי ``last_backup_at``, שנכתב רק בהצלחה.
    """
    succeeded_at = parse_backup_time(prefs.get("last_backup_at"))
    attempted_at = parse_backup_time(prefs.get(scheduler.LAST_ATTEMPT_AT_KEY))
    if attempted_at is None:
        return {"at": _iso(succeeded_at), "failure": None, "last_success_at": _iso(succeeded_at)} if succeeded_at else None
    failure = prefs.get(scheduler.LAST_ATTEMPT_FAILURE_KEY)
    return {"at": _iso(attempted_at), "failure": failure if isinstance(failure, str) else None, "last_success_at": _iso(succeeded_at)}


def card_status(prefs: Dict[str, Any], *, now: datetime) -> Dict[str, Any]:
    """כל מה שהכרטיס מציג בלי לשאול את גוגל."""
    state, next_at = scheduler.drive_schedule_state(prefs, now)
    return {
        "last": _last_attempt(prefs),
        "next": {"state": state, "at": _iso(next_at)},
        "keep": {"value": scheduler.drive_backups_to_keep(prefs), "min": KEEP_MIN, "max": KEEP_MAX},
        "retention_days": scheduler.DRIVE_BACKUP_RETENTION_DAYS,
        "folder_name": drive_fields(DRIVE_OWNER).folder_name,
    }


def drive_backup_rows(prefs: Dict[str, Any], backups: List[Any], *, now: datetime) -> List[Dict[str, Any]]:
    """השורות של הרשימה, מהחדש לישן, עם מה שהגיבוי הבא יעשה לכל אחת.

    ``trash_below`` הוא המספר שמתחתיו הגיבוי יעבור לפח: הגיבוי הבא מעביר אותו רק אם "לשמור לפחות" **קטן** ממנו, ו-``None`` אומר שהוא לא עובר בשום בחירה. כך הבורר מעדכן את הכרטיס מיד, והדפדפן רק משווה שני מספרים.

    החישוב הוא של אותה מדיניות שהניקוי מריץ (``rank_backups``), על הרשימה כפי שתהיה אז: הגיבוי הבא עצמו נספר בה והוא החדש ביותר, והגיל נבדק נכון למועד שלו — אותו מועד שהניקוי יקבל כ-``planned_at``. כשאין מועד הבא (התזמון כבוי, או שגיבוי רץ עכשיו), החישוב הוא לפי גיבוי שרץ עכשיו.
    """
    _state, next_at = scheduler.drive_schedule_state(prefs, now)
    as_of = next_at or now
    by_id = {backup.id: backup for backup in backups}
    upcoming = object()
    items = [(upcoming, max(as_of, now))] + [(backup.id, backup.created_at) for backup in backups]
    ranked = rank_backups(items, retention_days=scheduler.DRIVE_BACKUP_RETENTION_DAYS, now=as_of)
    return [
        {
            "id": entry.id,
            "created_at": _iso(by_id[entry.id].created_at),
            "size": by_id[entry.id].size,
            "trash_below": entry.rank if entry.expired else None,
        }
        for entry in ranked
        if entry.id is not upcoming
    ]


def load_drive_backups(db, user_id: int, *, now: datetime) -> Dict[str, Any]:
    """הגיבויים שב-Drive עכשיו, והתיקייה שלהם: ``{"folder": {"name", "link"}, "backups": [...]}``.

    **קריאה בלבד ב-Drive:** לא יוצרת תיקייה. לפני הגיבוי הראשון, וגם כשהתיקייה נמחקה או בפח, הרשימה ריקה והתיקייה מוצגת בשם ברירת המחדל בלי קישור.

    ``check_connection`` קודם, כמו בגיבוי: הוא מחדש את הטוקן ומבדיל בין חיבור שנדחה לבין תקלה חולפת. חיבור שנדחה נרשם גם כאן (``record_drive_auth_required``), כדי שהכרטיס יבקש להתחבר מחדש עכשיו ולא רק אחרי הגיבוי הבא שייכשל.

    זורקת ``BackupListUnavailable`` כשהרשימה לא נטענה; כשל מסד עולה כ-``PyMongoError``.
    """
    from services.google_drive_service import CONNECTION_AUTH_REQUIRED, CONNECTION_OK, KIND_PERSONAL_BACKUP, DriveCallFailed, check_connection, get_folder, list_backups

    prefs = db.read_drive_prefs(user_id, owner=DRIVE_OWNER)
    fields = drive_fields(DRIVE_OWNER)
    nothing_yet = {"folder": {"name": fields.folder_name, "link": None}, "backups": []}
    folder_id = prefs.get(fields.folder_id_key)
    if not isinstance(folder_id, str) or not folder_id:
        return nothing_yet
    check = check_connection(user_id, owner=DRIVE_OWNER)
    if check.status == CONNECTION_AUTH_REQUIRED:
        scheduler.record_drive_auth_required(db, user_id)
        raise BackupListUnavailable(LIST_AUTH_REQUIRED)
    if check.status != CONNECTION_OK:
        raise BackupListUnavailable(LIST_UNAVAILABLE)
    try:
        folder = get_folder(user_id, folder_id, owner=DRIVE_OWNER)
        if folder is None:
            return nothing_yet
        backups = list_backups(user_id, owner=DRIVE_OWNER, kind=KIND_PERSONAL_BACKUP, folder_id=folder_id)
    except DriveCallFailed as e:
        raise BackupListUnavailable(LIST_UNAVAILABLE) from e
    return {
        "folder": {"name": folder.name, "link": folder.web_view_link},
        "backups": drive_backup_rows(prefs, backups, now=now),
    }
