"""
Webapp Backup Scheduler — גיבויים אוטומטיים ל-Drive ולדיסק.

Thread daemon שרץ ברקע וסורק כל כמה דקות אם יש משתמשים
שצריכים גיבוי אוטומטי (לפי schedule_next_at).

גיבויי ה-Drive כאן הם של הוובאפ בלבד: הסריקה קוראת וכותבת רק את ההעדפות של הוובאפ, וההעלאה משתמשת בחיבור שלו (``drive_owner.WEBAPP``). את התזמון של הבוט מריץ הבוט — ראו drive_owner.py.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from pymongo.errors import PyMongoError

from drive_owner import WEBAPP as DRIVE_OWNER, drive_fields
from file_dates import parse_backup_time
from services.backup_retention import KEEP_PREFS_KEY, backups_to_remove, stored_keep

logger = logging.getLogger(__name__)

try:
    from observability import emit_event
except Exception:
    # כמו בשאר מודולי הוובאפ: בלי מודול התצפית המתזמן ממשיך לרוץ, וכל כשל גיבוי עדיין נרשם בלוג של המודול
    def emit_event(event: str, severity: str = "info", **fields):
        return None

# תדירויות (בשניות)
SCHEDULE_INTERVALS: Dict[str, int] = {
    "daily": 86400,
    "every3": 259200,
    "weekly": 604800,
    "biweekly": 1209600,
    "monthly": 2592000,
}

# כל כמה שניות הסורק רץ
SCAN_INTERVAL_SECONDS = int(os.getenv("BACKUP_SCAN_INTERVAL", "300"))  # 5 דקות

# נתיב דיסק לגיבויים (Render persistent disk)
DISK_BACKUP_DIR = os.getenv("WEBAPP_BACKUPS_DIR", "/var/data/repos/backups")

# Retention
DISK_BACKUP_RETENTION_DAYS = int(os.getenv("DISK_BACKUP_RETENTION_DAYS", "30"))
DISK_BACKUP_MAX_PER_USER = int(os.getenv("DISK_BACKUP_MAX_PER_USER", "10"))

DRIVE_BACKUP_RETENTION_DAYS = int(os.getenv("DRIVE_BACKUP_RETENTION_DAYS", "30"))
DRIVE_BACKUP_MAX_PER_USER = int(os.getenv("DRIVE_BACKUP_MAX_PER_USER", "10"))

# מקסימום גיבויים לכל סוג בסריקה אחת — מונע הרעבה של disk כש-drive תקוע
MAX_BACKUPS_PER_SCAN = int(os.getenv("MAX_BACKUPS_PER_SCAN", "10"))

_scheduler_thread: Optional[threading.Thread] = None
_scheduler_lock = threading.Lock()


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _compute_next_at(schedule_key: str, from_dt: Optional[datetime] = None) -> str:
    """חישוב הזמן הבא לגיבוי."""
    interval = SCHEDULE_INTERVALS.get(schedule_key, 86400)
    base = from_dt or _now_utc()
    next_dt = base + timedelta(seconds=interval)
    return next_dt.isoformat()


def _retry_next_at() -> str:
    """מחזיר timestamp של SCAN_INTERVAL קדימה — retry בסריקה הבאה, לא בלולאה הנוכחית."""
    return (_now_utc() + timedelta(seconds=SCAN_INTERVAL_SECONDS)).isoformat()


#: כמה כשלים רצופים מנוסים שוב לפני שמוותרים על המועד הנוכחי. ההמתנה לפני כל ניסיון גדלה (``_retry_delay_seconds``), ואחרי הניסיון האחרון הגיבוי עובר למועד הרגיל הבא של התזמון (``_compute_next_at``) והמונה מתאפס — מצב סופי לכשל שאינו חולף, במקום ניסיון כל ``SCAN_INTERVAL_SECONDS`` בלי סוף.
RETRY_MAX_ATTEMPTS = 6

#: מונה הכשלים הרצופים, בהעדפות של כל תזמון (``webapp_drive_prefs``, ``disk_backup_prefs``). מתאפס בהצלחה (``_record_success``), בהשהיה (``_pause_drive_schedule``), בוויתור, ובכל כתיבה של התזמון על ידי המשתמש (``user_schedule_values``).
_FAILURES_KEY = "consecutive_failures"


def user_schedule_values(schedule_key: str) -> Dict[str, Any]:
    """מה שכתיבה של תזמון על ידי המשתמש כותבת להעדפות — הפעלה, שינוי, כיבוי (``"off"``) וניתוק: התזמון, המועד הבא (``None`` כשהוא כבוי), ומונה כשלים שמתאפס.

    המונה סופר כשלים **רצופים של התזמון הנוכחי**. תזמון שהמשתמש כתב מחדש מתחיל לספור מאפס: בלי האיפוס, כשלים מלפני כיבוי היו נספרים אחרי הפעלה מחדש, והגיבוי היה מוותר אחרי פחות מ-``RETRY_MAX_ATTEMPTS`` ניסיונות. הכותבים: ``write_drive_schedule``, ‏``/api/disk-backup/schedule`` ב-``webapp/drive_backup_api.py``, והניתוק ב-``webapp/drive_auth.py`` — כל אחד בנתיב ההעדפות שלו.
    """
    return {
        "schedule_key": schedule_key,
        "schedule_next_at": _compute_next_at(schedule_key) if schedule_key in SCHEDULE_INTERVALS else None,
        _FAILURES_KEY: 0,
    }


def connected_user_filter(user_id: int) -> Dict[str, Any]:
    """פילטר שתואם את מסמך המשתמש רק כשיש לו חיבור Drive של הוובאפ (``access_token`` שמור ולא ריק).

    התנאי הזה יושב בפילטר של העדכון עצמו, ולא בקריאה שלפניו: ניתוק שנכנס בין בדיקה לכתיבה היה משאיר תזמון או גיבוי בלי חיבור. כשהעדכון לא תאם אף מסמך (``matched_count`` אפס), המשתמש לא מחובר.
    """
    return {"user_id": int(user_id), f"{drive_fields(DRIVE_OWNER).tokens}.access_token": {"$nin": [None, ""]}}


def write_drive_schedule(db, user_id: int, schedule_key: str) -> bool:
    """כותב את תדירות הגיבוי ל-Drive שהמשתמש בחר (``user_schedule_values``). תדירות פעילה נכתבת רק למשתמש מחובר (``connected_user_filter``), וכיבוי נכתב תמיד.

    מחזיר ``False`` כשאין מסמך שתאם — כלומר, בתדירות פעילה, החשבון לא מחובר והיא לא נכתבה. שגיאת מסד עולה כ-``PyMongoError``. הקוראים: ``/api/drive/schedule``, והשחזור של גיבוי אישי (``PersonalBackupService._restore_drive_prefs``).
    """
    prefs_field = drive_fields(DRIVE_OWNER).prefs
    query = connected_user_filter(user_id) if schedule_key != "off" else {"user_id": int(user_id)}
    # $set ישיר על שדות ספציפיים — לא read-modify-write שיכול לדרוס sentinel
    res = db.db.users.update_one(query, {"$set": {f"{prefs_field}.{key}": value for key, value in user_schedule_values(schedule_key).items()}})
    return bool(res.matched_count)


def _retry_delay_seconds(attempt: int) -> int:
    """ההמתנה לפני ניסיון חוזר מספר ``attempt`` (מ-1): ``SCAN_INTERVAL_SECONDS``, ומשם כפול 2 בכל ניסיון."""
    return SCAN_INTERVAL_SECONDS * (2 ** (attempt - 1))


def _stored_failures(prefs: Any) -> int:
    """מונה הכשלים כפי שנקרא מהמסמך שהתפיסה (``find_one_and_update``) החזירה — קריאה טרייה מהמסד, לא מקאש.

    ערך שאינו מספר שלם אי-שלילי — חסר, ``bool`` (שהוא ``int`` בפייתון), מחרוזת — נקרא כאפס. עד דצמבר 2026 שחזור של גיבוי אישי כתב את ההעדפות כמו שהן, ולכן ערך כזה יכול להיות במסד.
    """
    value = prefs.get(_FAILURES_KEY) if isinstance(prefs, dict) else None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def _after_failure(schedule_key: str, previous_failures: int) -> Tuple[Dict[str, Any], bool]:
    """מצב התזמון אחרי כשל: ``schedule_next_at`` והמונה, ו-``True`` כשהניסיונות מוצו (``RETRY_MAX_ATTEMPTS``) והגיבוי עבר למועד הרגיל הבא."""
    attempt = previous_failures + 1
    if attempt > RETRY_MAX_ATTEMPTS:
        return {"schedule_next_at": _compute_next_at(schedule_key), _FAILURES_KEY: 0}, True
    next_at = (_now_utc() + timedelta(seconds=_retry_delay_seconds(attempt))).isoformat()
    return {"schedule_next_at": next_at, _FAILURES_KEY: attempt}, False


def _finish_claim(db, user_id: int, prefs_field: str, held_sentinel: str, values: Dict[str, Any]) -> bool:
    """כותב את מצב התזמון אחרי הגיבוי (``values``, מפתחות בתוך ``prefs_field``) — רק אם הסריקה עדיין מחזיקה בו, כלומר ``schedule_next_at`` הוא עדיין הסנטינל שהיא כתבה בתפיסה.

    המשתמש יכול לשנות תזמון בזמן שגיבוי רץ (``/api/drive/schedule``, ``/api/disk-backup/schedule``). כתיבה לפי ``user_id`` בלבד דרסה את הבחירה שלו במועד שהסריקה חישבה; כאן הבחירה שלו נשארת, והגיבוי ירוץ במועד שהוא קבע. מחזיר ``True`` כשהמצב נכתב; שגיאת מסד עולה כ-``PyMongoError``.
    """
    res = db.db.users.update_one(
        {"user_id": int(user_id), f"{prefs_field}.schedule_next_at": held_sentinel},
        {"$set": {f"{prefs_field}.{key}": value for key, value in values.items()}},
    )
    if not res.matched_count:
        logger.info("Backup schedule %s of user %s changed during the backup; left as the user set it", prefs_field, user_id)
    return bool(res.matched_count)


def _record_success(db, user_id: int, prefs_field: str, held_sentinel: str, schedule_key: str, previous_failures: int) -> None:
    """גיבוי מתוזמן שהצליח: המועד הרגיל הבא והמונה מתאפס, בכתיבה מותנית בסנטינל (``_finish_claim``).

    כשהכתיבה המותנית לא תואמת — המשתמש קבע מועד בזמן שהגיבוי רץ, או שהתפיסה פגה ונתפסה שוב — המועד שבמסמך נשאר, אבל **הכשלים שהתפיסה הזו ספרה מתאפסים בכל זאת**: הגיבוי הצליח, ולכן הם כבר אינם רצופים. בלי זה הכשל הבא היה ממשיך לספור ממקום שכבר לא נכון, ועלול למצות את ``RETRY_MAX_ATTEMPTS`` מיד. האיפוס מותנה בכך שהמונה עדיין ``previous_failures`` — הערך שהתפיסה קראה: אם תפיסה חדשה יותר כבר רשמה כשל משלה (worker אחר, אחרי שהסנטינל פג), הספירה שלה נשארת. שגיאת מסד עולה כ-``PyMongoError``.
    """
    if _finish_claim(db, user_id, prefs_field, held_sentinel, {"schedule_next_at": _compute_next_at(schedule_key), _FAILURES_KEY: 0}):
        return
    if previous_failures:
        failures_field = f"{prefs_field}.{_FAILURES_KEY}"
        db.db.users.update_one({"user_id": int(user_id), failures_field: previous_failures}, {"$set": {failures_field: 0}})


def _record_failed_attempt(db, user_id: int, prefs_field: str, held_sentinel: str, schedule_key: str, previous_failures: int, *, target: str) -> None:
    """כשל של גיבוי מתוזמן: קובע את הניסיון הבא אחרי המתנה שגדלה (``_after_failure``), ואחרי ``RETRY_MAX_ATTEMPTS`` עובר למועד הרגיל ושולח ``webapp_backup_retries_exhausted`` (``target``: ``drive`` או ``disk``). הכתיבה מותנית בסנטינל (``_finish_claim``)."""
    values, exhausted = _after_failure(schedule_key, previous_failures)
    if _finish_claim(db, user_id, prefs_field, held_sentinel, values) and exhausted:
        emit_event(
            "webapp_backup_retries_exhausted",
            severity="warn",
            user_id=int(user_id),
            target=target,
            attempts=RETRY_MAX_ATTEMPTS,
        )


#: סיבות הכישלון של ``_perform_drive_backup``. הן גם ה-``reason`` של ``webapp_drive_backup_failed``.
FAILURE_AUTH_REQUIRED = "auth_required"
FAILURE_CONNECTION = "connection_failed"
FAILURE_UPLOAD = "upload_failed"
FAILURE_STORAGE_FULL = "storage_full"
FAILURE_EXCEPTION = "exception"


@dataclass(frozen=True)
class DriveBackupOutcome:
    """התוצאה של ``_perform_drive_backup``: ``failure`` הוא ``None`` בהצלחה, ואחרת אחד מ-``FAILURE_*`` — כדי שהקורא יבדיל בין חיבור שמת (``FAILURE_AUTH_REQUIRED``, שבו התזמון מושהה) לבין כשל שכדאי לנסות שוב."""

    ok: bool
    failure: Optional[str] = None


#: הניסיון האחרון לגבות ל-Drive, מתוזמן או "גבה עכשיו": מתי הוא נגמר, וסיבת הכשל שלו (אחד מ-``FAILURE_*``, ‏``None`` בהצלחה). נכתבים רק ב-``_record_drive_attempt``.
LAST_ATTEMPT_AT_KEY = "last_attempt_at"
LAST_ATTEMPT_FAILURE_KEY = "last_attempt_failure"

#: הסנטינל שהסריקה כתבה בתפיסה, לצד ``schedule_next_at``. כל עוד שניהם שווים, המועד השמור אינו מועד אלא סימון שגיבוי רץ. כל כתיבה של מועד אמיתי משנה רק את ``schedule_next_at``, ולכן הסימון מתבטל מעצמו ואין מי שצריך למחוק אותו.
_CLAIM_KEY = "schedule_claim"

#: הסימון בהעדפות של הוובאפ שגוגל דחה את החיבור — זמן הדחייה הראשונה, או ``None``. הממשק קורא אותו כ-``needs_reconnect`` (``/api/drive/status``).
_AUTH_REQUIRED_KEY = "auth_required_at"


def _emit_drive_backup_failed(
    user_id: int,
    *,
    reason: str,
    error_type: Optional[str] = None,
    connection_status: Optional[str] = None,
    oauth_error: Optional[str] = None,
) -> None:
    """אירוע ``webapp_drive_backup_failed`` — גיבוי Drive של הוובאפ (מתוזמן או "גבה עכשיו") שלא הועלה.

    ``reason`` הוא אחד מ-``FAILURE_*``: ``FAILURE_AUTH_REQUIRED`` כשגוגל דחה את החיבור (``oauth_error``), ``FAILURE_CONNECTION`` כשבדיקת החיבור לא עברה מסיבה אחרת (``connection_status`` מ-``check_connection``, ו-``oauth_error`` כשיש), ``FAILURE_STORAGE_FULL`` כש-Drive ענה שנגמר המקום בחשבון (``DRIVE_STORAGE_FULL``), ``FAILURE_UPLOAD`` כשההעלאה נכשלה מסיבה אחרת (בשורת ``drive_call_failed`` של ``services/google_drive_service.py``), או ``FAILURE_EXCEPTION`` עם ``error_type``. רמת ``warn`` ולא ``error``: כשל מתוזמן שאינו חיבור שמת מנוסה שוב אחרי המתנה שגדלה (``_record_failed_attempt``).

    המטען נבנה כאן עם מפתחות קבועים — ``tests/test_event_alert_dispatch.py`` אוסר להעביר ל-``emit_event`` ב-``**`` מטען שאי אפשר לקרוא את המפתחות שלו בנקודת הקריאה. שדה בלי ערך לא נכנס לאירוע.
    """
    payload: Dict[str, Any] = {"user_id": int(user_id), "reason": reason}
    if error_type is not None:
        payload["error_type"] = error_type
    if connection_status is not None:
        payload["connection_status"] = connection_status
    if oauth_error is not None:
        payload["oauth_error"] = oauth_error
    emit_event("webapp_drive_backup_failed", severity="warn", **payload)


def _auth_required_field() -> str:
    return f"{drive_fields(DRIVE_OWNER).prefs}.{_AUTH_REQUIRED_KEY}"


def record_drive_auth_required(db, user_id: int) -> None:
    """רושם בהעדפות של הוובאפ שגוגל דחה את החיבור (``_AUTH_REQUIRED_KEY``), כדי שהממשק יבקש להתחבר מחדש.

    נכתב רק כשאין כבר סימון — ``None`` בפילטר של מונגו תואם גם שדה חסר — ולכן הזמן הוא של הדחייה הראשונה. כשל מסד נרשם ולא עולה: הגיבוי כבר נכשל, ו"גבה עכשיו" אומר למשתמש להתחבר מחדש גם בלי הסימון. ההשהיה של גיבוי מתוזמן אינה נשענת על הכתיבה הזו: ``_pause_drive_schedule`` כותב את הסימון בעצמו, באותה כתיבה, כך שכשל כאן לא משאיר תזמון מושהה שהממשק מציג כ"מחובר".
    """
    field = _auth_required_field()
    try:
        db.db.users.update_one(
            {"user_id": int(user_id), field: None},
            {"$set": {field: _now_utc().isoformat()}},
        )
    except PyMongoError:
        logger.exception("Failed to record Drive auth_required for user %s", user_id)


def clear_drive_auth_required(db, user_id: int) -> None:
    """מוחק את הסימון ``_AUTH_REQUIRED_KEY`` כשהחיבור הוכח כחי: בדיקת חיבור שעברה (``_perform_drive_backup``), או חיבור מחדש (``resume_drive_schedule_after_reconnect``).

    הסימון מתאר את מה שגוגל ענה, ולכן הוא נמחק רק כשגוגל ענה אחרת, ולא בכל כתיבה של העדפות. כשל מסד נרשם ולא עולה: גיבוי שהחיבור שלו עבר אינו נכשל בגלל סימון תצוגה שלא נמחק.
    """
    field = _auth_required_field()
    try:
        db.db.users.update_one(
            {"user_id": int(user_id), field: {"$ne": None}},
            {"$set": {field: None}},
        )
    except PyMongoError:
        logger.exception("Failed to clear Drive auth_required for user %s", user_id)


def resume_drive_schedule_after_reconnect(db, user_id: int) -> None:
    """אחרי חיבור מחדש בוובאפ (``webapp/drive_auth.py``): מחזיר לפעולה תזמון שהושהה, ומוחק את הסימון.

    תזמון מושהה (``_pause_drive_schedule``) הוא ``schedule_key`` תקף עם ``schedule_next_at`` ריק — צירוף שרק ההשהיה כותבת: ``/api/drive/schedule`` כותב מועד לכל תזמון תקף, וניתוק וכיבוי כותבים ``off``. המועד החדש הוא עכשיו, כי הגיבוי שלא רץ כבר באיחור, והוא רץ בסריקה הבאה. תזמון שסריקה מחזיקה ברגע זה נושא סנטינל ולא ``None``, ולכן אינו נדרס — וגם לא יושהה אחרי החיבור הזה: ההשהיה מותנית בטוקנים שהסריקה תפסה (``_pause_drive_schedule``). כשל מסד נרשם ולא עולה, כי החיבור עצמו כבר נשמר; אז גם הסימון לא נמחק, כדי שתזמון שנשאר מושהה לא ייראה "מחובר".
    """
    prefs_field = drive_fields(DRIVE_OWNER).prefs
    try:
        db.db.users.update_one(
            {
                "user_id": int(user_id),
                f"{prefs_field}.schedule_key": {"$in": list(SCHEDULE_INTERVALS.keys())},
                f"{prefs_field}.schedule_next_at": None,
            },
            {"$set": {f"{prefs_field}.schedule_next_at": _now_utc().isoformat()}},
        )
    except PyMongoError:
        # הסימון נשאר: בלעדיו תזמון שנשאר מושהה היה נראה "מחובר", ושום דבר לא היה מחזיר אותו. כך המסך ממשיך לבקש חיבור מחדש
        logger.exception("Failed to resume Drive schedule after reconnect for user %s", user_id)
        return
    clear_drive_auth_required(db, user_id)


def _pause_drive_schedule(db, user_id: int, held_sentinel: str, held_tokens_obtained_at: Optional[str]) -> bool:
    """משהה את התזמון של משתמש שגוגל דחה את החיבור שלו: ``schedule_next_at`` ריק, ולכן מסנן התפיסה (``_drive_claim_filter``, ``$ne: None``) מדלג עליו עד ש-``resume_drive_schedule_after_reconnect`` מחזיר אותו.

    זה המצב הסופי שחסר עד כאן: גיבוי כזה נוסה שוב בכל סריקה, בלי סוף, וכל ניסיון בנה ZIP מלא. הכתיבה מותנית בסנטינל שהסריקה הזו כתבה בתפיסה (``held_sentinel``) — אם המשתמש שינה את התזמון בזמן שהבדיקה רצה, הערך שלו נשאר, והוא ייבדק במועד שלו בקריאה אחת לגוגל, בלי ZIP.

    **אין השהיה בלי סימון.** תזמון מושהה רץ שוב רק אחרי חיבור מחדש, והמשתמש יודע שצריך להתחבר מחדש רק מהסימון (``_AUTH_REQUIRED_KEY``, שהממשק קורא כ-``needs_reconnect``). לכן כל כתיבה של השהיה גם כותבת את הסימון, או דורשת בפילטר שהוא כבר שם — בלי להישען על ``record_drive_auth_required``, שכשל בו רק נרשם. הכתיבה הראשונה משהה ומסמנת כשאין סימון; השנייה, כשיש, משהה ומשאירה את זמן הדחייה הראשונה. כל אחת מהן אטומית עם התנאי שלה, ולכן גם חיבור מחדש שמוחק את הסימון בין שתיהן לא משאיר השהיה בלי סימון: אז שתיהן לא תואמות, הסנטינל נשאר עד שהוא פג (``SENTINEL_TTL_SECONDS``), והבדיקה הבאה רואה חיבור חי.

    **ההשהיה היא על הטוקנים שנדחו.** שתי הכתיבות מותנות גם ב-``obtained_at`` של הטוקנים, כפי שהסריקה ראתה אותו בתפיסה (``held_tokens_obtained_at``) — ``save_drive_tokens`` כותב ערך חדש בכל שמירה. חיבור מחדש בזמן הבדיקה שומר טוקנים חדשים, ``resume_drive_schedule_after_reconnect`` לא מוצא תזמון מושהה (הסנטינל עוד שם) ומוחק את הסימון; בלי התנאי הזה ההשהיה הייתה נכתבת אחריו, עם סימון חדש, על חיבור שכבר חי — והמשתמש היה מתבקש להתחבר שוב. עם התנאי שתי הכתיבות לא תואמות, הסנטינל פג, והבדיקה הבאה רצה עם הטוקנים החדשים.

    מחזיר ``True`` כשההשהיה נכתבה; שגיאת מסד עולה כ-``PyMongoError``.
    """
    fields = drive_fields(DRIVE_OWNER)
    next_at_field = f"{fields.prefs}.schedule_next_at"
    marker_field = _auth_required_field()
    # המונה מתאפס: אחרי חיבור מחדש מתחילים לספור כשלים מאפס
    paused = {next_at_field: None, f"{fields.prefs}.{_FAILURES_KEY}": 0}
    held = {"user_id": int(user_id), next_at_field: held_sentinel, f"{fields.tokens}.obtained_at": held_tokens_obtained_at}
    unmarked = db.db.users.update_one(
        {**held, marker_field: None},
        {"$set": {**paused, marker_field: _now_utc().isoformat()}},
    )
    if unmarked.matched_count:
        return True
    marked = db.db.users.update_one(
        {**held, marker_field: {"$ne": None}},
        {"$set": paused},
    )
    return bool(marked.matched_count)


def _perform_drive_backup(user_id: int, *, planned_at: Optional[datetime] = None) -> DriveBackupOutcome:
    """גיבוי מלא אישי ל-Drive: מעלה (``_upload_drive_backup``), רושם את הניסיון (``_record_drive_attempt``), ואחרי העלאה שהצליחה מנקה גיבויים ישנים (``_cleanup_drive_backups``).

    כל יציאה של ההעלאה עוברת ברישום. הרישום קודם לניקוי: הגיבוי כבר ב-Drive, ותהליך שנופל באמצע הניקוי לא צריך להשאיר אותו לא רשום. הניקוי לא משנה את התוצאה שמוחזרת.

    ``planned_at`` הוא המועד שבו הגיבוי היה אמור לרוץ, כשהסריקה מריצה אותו. "גבה עכשיו" לא מעביר אותו.
    """
    from database import db

    uid = int(user_id)
    outcome, file_id = _upload_drive_backup(db, uid)
    _record_drive_attempt(db, uid, outcome)
    if file_id is not None:
        _cleanup_drive_backups(db, uid, uploaded_id=file_id, planned_at=planned_at)
    return outcome


def _upload_drive_backup(db, user_id: int) -> Tuple[DriveBackupOutcome, Optional[str]]:
    """בונה את הגיבוי ומעלה אותו. מחזיר את התוצאה, ואת המזהה של הקובץ שעלה (``None`` בכשל). כל כשל נשלח גם כאירוע (``_emit_drive_backup_failed``).

    **קודם החיבור, אחר כך ה-ZIP.** ``check_connection`` מחדש את הטוקן מול גוגל לפני שנבנה משהו, כך שחיבור שמת עולה קריאה אחת לשרת הטוקנים ולא ייצוא מלא שנזרק אחרי שההעלאה נכשלה. כשגוגל דוחה את החיבור נכתב הסימון לממשק (``record_drive_auth_required``) ומוחזר ``FAILURE_AUTH_REQUIRED``; כשהבדיקה עוברת, סימון ישן נמחק (``clear_drive_auth_required``).

    החריגה הכללית בסוף היא גבול של ג'וב: היא נרשמת עם traceback ומובילה ל-``FAILURE_EXCEPTION``, מצב משלה, ולא לאחד ממצבי החיבור. גם ייצוא שלא הצליח לקרוא את כל הנתונים מגיע לשם (``PersonalBackupService.export_user_data``).
    """
    try:
        from services.personal_backup_service import PersonalBackupService
        from services.google_drive_service import CONNECTION_AUTH_REQUIRED, CONNECTION_OK, DRIVE_STORAGE_FULL, KIND_PERSONAL_BACKUP, check_connection, upload_bytes_outcome

        check = check_connection(user_id, owner=DRIVE_OWNER)
        if check.status == CONNECTION_AUTH_REQUIRED:
            record_drive_auth_required(db, user_id)
            _emit_drive_backup_failed(user_id, reason=FAILURE_AUTH_REQUIRED, oauth_error=check.oauth_error)
            return DriveBackupOutcome(False, FAILURE_AUTH_REQUIRED), None
        if check.status != CONNECTION_OK:
            _emit_drive_backup_failed(
                user_id,
                reason=FAILURE_CONNECTION,
                connection_status=check.status,
                oauth_error=check.oauth_error,
            )
            return DriveBackupOutcome(False, FAILURE_CONNECTION), None
        clear_drive_auth_required(db, user_id)

        service = PersonalBackupService(db)
        buffer = service.export_user_data(user_id)
        zip_bytes = buffer.getvalue()

        ts = _now_utc().strftime("%Y%m%d_%H%M%S")
        filename = f"codebot_full_backup_{user_id}_{ts}.zip"

        result = upload_bytes_outcome(user_id, filename, zip_bytes, owner=DRIVE_OWNER, kind=KIND_PERSONAL_BACKUP)
        if result.uploaded is not None:
            logger.info("Drive full backup uploaded for user %s (%d bytes)", user_id, len(zip_bytes))
            return DriveBackupOutcome(True), result.uploaded.file_id
        logger.warning("Drive full backup upload failed for user %s (drive_reason=%s)", user_id, result.drive_reason)
        if result.drive_reason == DRIVE_STORAGE_FULL:
            _emit_drive_backup_failed(user_id, reason=FAILURE_STORAGE_FULL)
            return DriveBackupOutcome(False, FAILURE_STORAGE_FULL), None
        _emit_drive_backup_failed(user_id, reason=FAILURE_UPLOAD)
        return DriveBackupOutcome(False, FAILURE_UPLOAD), None
    except Exception as e:
        logger.exception("Drive backup error for user %s", user_id)
        _emit_drive_backup_failed(user_id, reason=FAILURE_EXCEPTION, error_type=type(e).__name__)
        return DriveBackupOutcome(False, FAILURE_EXCEPTION), None


def _record_drive_attempt(db, user_id: int, outcome: DriveBackupOutcome) -> None:
    """רושם בהעדפות ה-Drive של הוובאפ איך נגמר הניסיון: מתי, ולמה נכשל (``None`` בהצלחה). בהצלחה גם ``last_backup_at``, באותה כתיבה.

    זה המקום היחיד שהממשק יודע ממנו על גיבוי מתוזמן שנכשל: ``manual_backup_status`` מתאר רק את "גבה עכשיו", ומונה הכשלים מתאפס כשהניסיונות נגמרים. כשל מסד נרשם ולא עולה — הגיבוי עצמו כבר הצליח או נכשל, וחריגה כאן הייתה מעלה אותו שוב.
    """
    now_iso = _now_utc().isoformat()
    values: Dict[str, Any] = {LAST_ATTEMPT_AT_KEY: now_iso, LAST_ATTEMPT_FAILURE_KEY: outcome.failure}
    if outcome.ok:
        values["last_backup_at"] = now_iso
    prefs_field = drive_fields(DRIVE_OWNER).prefs
    try:
        db.db.users.update_one({"user_id": user_id}, {"$set": {f"{prefs_field}.{key}": value for key, value in values.items()}})
    except PyMongoError:
        logger.warning("Failed to record the Drive backup attempt of user %s", user_id, exc_info=True)


def drive_backups_to_keep(prefs: Any) -> int:
    """"לשמור לפחות" של המשתמש, או ``DRIVE_BACKUP_MAX_PER_USER`` כשלא בחר או כשהערך השמור פגום (``stored_keep``)."""
    return stored_keep(prefs.get(KEEP_PREFS_KEY) if isinstance(prefs, dict) else None, default=DRIVE_BACKUP_MAX_PER_USER)


#: סיבות הכשל של ``_cleanup_drive_backups`` — ה-``reason`` של ``webapp_drive_cleanup_failed``.
CLEANUP_PREFS = "prefs_read_failed"
CLEANUP_LIST = "list_failed"
CLEANUP_TRASH = "trash_failed"
CLEANUP_EXCEPTION = "exception"


def _emit_drive_cleanup_failed(user_id: int, *, reason: str, failed: int = 0) -> None:
    """אירוע ``webapp_drive_cleanup_failed``: ``reason`` הוא אחד מ-``CLEANUP_*``, ו-``failed`` הוא כמה גיבויים לא עברו לפח ב-``CLEANUP_TRASH``."""
    emit_event("webapp_drive_cleanup_failed", severity="warn", user_id=user_id, reason=reason, failed=failed)


def _cleanup_drive_backups(db, user_id: int, *, uploaded_id: str, planned_at: Optional[datetime]) -> None:
    """מעביר לפח של Drive את הגיבויים שהמדיניות מסירה (``backups_to_remove``). רץ רק אחרי העלאה שהצליחה.

    **לא זורק, ולא משנה את תוצאת הגיבוי.** הגיבוי כבר עלה; חריגה שהייתה יוצאת מכאן הייתה מדווחת כשל, והניסיון החוזר היה מעלה אותו שוב. כל כשל נשלח כ-``webapp_drive_cleanup_failed``, והגיבוי הבא מנסה שוב.

    **בלי תמונה מלאה לא נוגעים בכלום:** כשאי אפשר לקרוא את ההעדפות (הבחירה של המשתמש הייתה נקראת כברירת המחדל), או כשהרשימה לא הושלמה (``list_backups`` זורקת), אין ניקוי בסבב הזה.

    **הקובץ שעלה עכשיו נספר תמיד**, גם אם הרשימה של Drive עוד לא מכירה אותו: בלעדיו גיבוי ישן היה תופס את המקום שלו.

    **הגיל נבדק נכון למועד שתוכנן** (``planned_at``) ולא לרגע שבו הניקוי רץ, כמה דקות אחריו. זה המועד שהכרטיס בהגדרות חישב לפיו מה יעבור לפח (``drive_backup_rows`` ב-``webapp/drive_backup_card.py``), ולכן מה שהוצג שם הוא מה שעובר.
    """
    from services.google_drive_service import KIND_PERSONAL_BACKUP, DriveCallFailed, list_backups, move_to_trash

    trashed = failed = 0
    try:
        prefs = db.read_drive_prefs(user_id, owner=DRIVE_OWNER)
        folder_id = prefs.get(drive_fields(DRIVE_OWNER).folder_id_key)
        if not isinstance(folder_id, str) or not folder_id:
            # ההעלאה שמרה כאן את התיקייה שלה; בלי מזהה אין איפה לחפש
            _emit_drive_cleanup_failed(user_id, reason=CLEANUP_PREFS)
            return
        now = _now_utc()
        created = {backup.id: backup.created_at for backup in list_backups(user_id, owner=DRIVE_OWNER, kind=KIND_PERSONAL_BACKUP, folder_id=folder_id, num_retries=2)}
        created.setdefault(uploaded_id, now)
        old = backups_to_remove(
            created.items(),
            keep=drive_backups_to_keep(prefs),
            retention_days=DRIVE_BACKUP_RETENTION_DAYS,
            now=min(planned_at, now) if planned_at is not None else now,
        )
        for file_id in old:
            try:
                trashed += move_to_trash(user_id, file_id, owner=DRIVE_OWNER, num_retries=2)
            except DriveCallFailed as e:
                failed += 1
                if e.http_status is None:
                    # גוגל לא ענה, או שהחיבור נדחה — הקובץ הבא ייפול על אותו דבר, אחרי אותה המתנה
                    break
        if failed:
            _emit_drive_cleanup_failed(user_id, reason=CLEANUP_TRASH, failed=failed)
    except PyMongoError:
        logger.exception("Drive cleanup could not read the prefs of user %s", user_id)
        _emit_drive_cleanup_failed(user_id, reason=CLEANUP_PREFS)
    except DriveCallFailed:
        # הסיבה כבר נרשמה בשורת drive_call_failed
        _emit_drive_cleanup_failed(user_id, reason=CLEANUP_LIST)
    except Exception:
        # גבול של ג'וב, עם מצב משלו: באג בניקוי לא הופך גיבוי שעלה לגיבוי שנכשל
        logger.exception("Drive cleanup error for user %s", user_id)
        _emit_drive_cleanup_failed(user_id, reason=CLEANUP_EXCEPTION)
    if trashed:
        logger.info("Moved %d old Drive backups of user %s to the Drive trash", trashed, user_id)
        emit_event("webapp_drive_backups_trashed", user_id=user_id, trashed=trashed)


def _perform_disk_backup(user_id: int) -> bool:
    """מבצע גיבוי לדיסק עבור משתמש."""
    try:
        from services.personal_backup_service import PersonalBackupService
        from database import db

        service = PersonalBackupService(db)
        buffer = service.export_user_data(int(user_id))
        zip_bytes = buffer.getvalue()

        # שמירה לדיסק
        backup_dir = Path(DISK_BACKUP_DIR)
        backup_dir.mkdir(parents=True, exist_ok=True)

        ts = _now_utc().strftime("%Y%m%d_%H%M%S_%f")
        filename = f"webapp_backup_{user_id}_{ts}.zip"
        filepath = backup_dir / filename
        filepath.write_bytes(zip_bytes)

        logger.info("Disk backup saved: %s (%d bytes)", filepath, len(zip_bytes))

        # ניקוי גיבויים ישנים
        _cleanup_disk_backups(user_id, backup_dir)
        return True

    except Exception:
        logger.exception("Disk backup error for user %s", user_id)
        return False


def _cleanup_disk_backups(user_id: int, backup_dir: Path):
    """מוחק מהדיסק את הגיבויים שהמדיניות מסירה (``backups_to_remove``): מעבר ל-``DISK_BACKUP_MAX_PER_USER`` החדשים, ורק אם עברו גם ``DISK_BACKUP_RETENTION_DAYS`` ימים. הזמן של גיבוי הוא זמן השינוי של הקובץ."""
    try:
        pattern = f"webapp_backup_{user_id}_*.zip"
        created = [(bp, datetime.fromtimestamp(bp.stat().st_mtime, tz=timezone.utc)) for bp in backup_dir.glob(pattern)]
        for bp in backups_to_remove(created, keep=DISK_BACKUP_MAX_PER_USER, retention_days=DISK_BACKUP_RETENTION_DAYS, now=_now_utc()):
            try:
                bp.unlink()
                logger.info("Cleaned up old backup: %s", bp.name)
            except Exception:
                logger.exception("Error cleaning up backup: %s", bp)
    except Exception:
        logger.exception("Error in disk backup cleanup for user %s", user_id)


# TTL ל-sentinel — אחרי כמה זמן claim שלא הושלם פוקע טבעית
SENTINEL_TTL_SECONDS = int(os.getenv("BACKUP_SENTINEL_TTL", "1800"))  # 30 דקות


def _sentinel_value() -> str:
    """מחזיר sentinel שפוקע טבעית אחרי SENTINEL_TTL.

    במקום ערך קבוע "2099", משתמשים ב-now + TTL.
    אם ה-backup מסתיים — הערך מוחלף בזמן הבא האמיתי.
    אם ה-process קרס — אחרי TTL הערך הופך ל-$lte now ונתפס מחדש.
    """
    return (_now_utc() + timedelta(seconds=SENTINEL_TTL_SECONDS)).isoformat()


def _scan_and_run():
    """סורק וממריץ גיבויים עם atomic claiming (multi-worker safe).

    משתמש ב-find_one_and_update כדי "לתפוס" כל משתמש אטומית —
    רק scheduler אחד יכול להריץ גיבוי לכל משתמש, גם עם N workers.
    """
    try:
        from database import db
    except Exception:
        logger.exception("Cannot import database for backup scheduler")
        return

    now = _now_utc()
    now_iso = now.isoformat()

    # --- Drive backups (atomic claim) ---
    try:
        _scan_drive_backups(db, now_iso)
    except Exception:
        logger.exception("Error scanning Drive schedules")

    # --- Disk backups (atomic claim) ---
    try:
        _scan_disk_backups(db, now_iso)
    except Exception:
        logger.exception("Error scanning Disk schedules")


def _drive_claim_filter(now_iso: str) -> dict:
    """הפילטר שבו הסריקה תופסת משתמש שהגיע זמן גיבוי ה-Drive שלו: תזמון של הוובאפ (``schedule_key``) ש-``schedule_next_at`` שלו עבר.

    הסריקה רצה כל ``SCAN_INTERVAL_SECONDS`` על אוסף המשתמשים, ולכן יש לה אינדקס משלה ב-``DatabaseManager._create_indexes`` — על שני השדות האלה, בסדר הזה: ``schedule_key`` (שוויון, ``$in``) ואחריו ``schedule_next_at`` (טווח). ``tests/test_webapp_drive_scan_index.py`` משווה בין השניים.
    """
    prefs_field = drive_fields(DRIVE_OWNER).prefs
    return {
        f"{prefs_field}.schedule_key": {"$in": list(SCHEDULE_INTERVALS.keys())},
        f"{prefs_field}.schedule_next_at": {"$lte": now_iso, "$ne": None},
    }


#: המצבים של "הבא בתור" (``drive_schedule_state``).
NEXT_OFF = "off"
NEXT_PAUSED = "paused"
NEXT_RUNNING = "running"
NEXT_DUE = "due"
NEXT_RETRY = "retry"
NEXT_SCHEDULED = "scheduled"


def drive_schedule_state(prefs: Dict[str, Any], now: datetime) -> Tuple[str, Optional[datetime]]:
    """מה אומר ``schedule_next_at`` השמור: אחד מ-``NEXT_*``, והמועד עצמו כשהוא באמת מועד.

    השדה מחזיק כמה דברים שונים, ומי שקורא רק אותו לא יכול לדעת איזה:

    - ``NEXT_OFF`` — אין תדירות פעילה.
    - ``NEXT_PAUSED`` — גוגל דחה את החיבור, והגיבויים ממתינים לחיבור מחדש (``_pause_drive_schedule``).
    - ``NEXT_RUNNING`` — סריקה מחזיקה בתזמון, והערך הוא הסנטינל שלה (``_CLAIM_KEY``). סנטינל שפג אומר שהתהליך נפל באמצע, והסריקה הבאה תתפוס את הגיבוי שוב — כלומר ``NEXT_DUE``.
    - ``NEXT_DUE`` — המועד הגיע, והגיבוי ירוץ בסריקה הבאה.
    - ``NEXT_RETRY`` — ניסיון חוזר אחרי כשל (``_record_failed_attempt``).
    - ``NEXT_SCHEDULED`` — המועד הרגיל.
    """
    schedule_key = prefs.get("schedule_key")
    if not isinstance(schedule_key, str) or schedule_key not in SCHEDULE_INTERVALS:
        return NEXT_OFF, None
    stored = prefs.get("schedule_next_at")
    at = parse_backup_time(stored)
    if prefs.get(_AUTH_REQUIRED_KEY) or at is None:
        return NEXT_PAUSED, None
    if at <= now:
        return NEXT_DUE, at
    if prefs.get(_CLAIM_KEY) == stored:
        return NEXT_RUNNING, None
    return (NEXT_RETRY if _stored_failures(prefs) else NEXT_SCHEDULED), at


def _scan_drive_backups(db, now_iso: str):
    """סורק ומריץ גיבויי Drive עם atomic claiming — רק תזמונים של הוובאפ.

    הוובאפ כותב את התזמון שלו כ-``schedule_key`` (``/api/drive/schedule``) ומחזיר אותו מאותו שדה (``/api/drive/status``), ולכן התפיסה מסננת עליו בלבד, כמו בגיבויי הדיסק. הצורות האחרות (``schedule``, ``schedule.key`` וכו') הן של הבוט — הבוט כותב ``schedule`` (``handlers/drive/menu.py``) ומריץ את התזמון שלו בעצמו — וסריקה שתפסה גם אותן היא שגרמה לשני המתזמנים להריץ את אותו תזמון. שחזור של גיבוי אישי כותב תדירות דרך ``write_drive_schedule``, כמו הממשק.
    """
    prefs_field = drive_fields(DRIVE_OWNER).prefs
    tokens_field = drive_fields(DRIVE_OWNER).tokens
    next_at_field = f"{prefs_field}.schedule_next_at"
    processed = 0
    while processed < MAX_BACKUPS_PER_SCAN:
        # תפוס אטומית משתמש שהגיע זמנו — מזיז schedule_next_at קדימה
        # כך ש-worker אחר לא יתפוס אותו. הסנטינל נשמר: הכתיבה שבסוף (_finish_claim, _pause_drive_schedule) נכתבת רק אם הוא עדיין שם
        sentinel = _sentinel_value()
        claimed = db.db.users.find_one_and_update(
            _drive_claim_filter(now_iso),
            # מזיז את next_at קדימה כ-placeholder עד שנחשב את הזמן האמיתי
            {"$set": {next_at_field: sentinel, f"{prefs_field}.{_CLAIM_KEY}": sentinel}},
            # obtained_at של הטוקנים (לא הטוקנים עצמם): ההשהיה מותנית בו, כדי שחיבור מחדש בזמן הבדיקה לא יושהה
            projection={"user_id": 1, prefs_field: 1, f"{tokens_field}.obtained_at": 1},
        )
        if not claimed:
            break  # אין עוד משתמשים שצריכים גיבוי Drive
        processed += 1

        uid = claimed.get("user_id")
        prefs = claimed.get(prefs_field) or {}
        schedule_key = prefs.get("schedule_key") if isinstance(prefs, dict) else None
        if not uid or not isinstance(schedule_key, str) or schedule_key not in SCHEDULE_INTERVALS:
            # החזרת sentinel — אחרת הגיבוי תקוע עד שה-sentinel פג
            _reset_drive_schedule(db, claimed)
            continue

        failures = _stored_failures(prefs)
        logger.info("Running scheduled Drive backup for user %s", uid)
        # הגבול של הגיבוי עצמו: _perform_drive_backup אינו זורק, וכל כשל בו חוזר כ-outcome.failure
        # המסמך שהתפיסה מחזירה הוא מלפני הכתיבה שלה, ולכן schedule_next_at שבו הוא המועד שתוכנן ולא הסנטינל
        outcome = _perform_drive_backup(uid, planned_at=parse_backup_time(prefs.get("schedule_next_at")))
        try:
            if outcome.failure == FAILURE_AUTH_REQUIRED:
                # מצב סופי: לא מנסים שוב עם חיבור שגוגל דחה — ממתינים לחיבור מחדש
                tokens_obtained_at = (claimed.get(tokens_field) or {}).get("obtained_at")
                if not _pause_drive_schedule(db, uid, sentinel, tokens_obtained_at):
                    logger.info("Drive schedule of user %s changed during the backup; left as the user set it", uid)
                continue
            if outcome.ok:
                _record_success(db, uid, prefs_field, sentinel, schedule_key, failures)
            else:
                _record_failed_attempt(db, uid, prefs_field, sentinel, schedule_key, failures, target="drive")
        except PyMongoError:
            # כשל בכתיבת התזמון אינו כשל של הגיבוי: לא סופרים ניסיון ולא מתזמנים ניסיון חוזר (עוד בדיקת חיבור ועוד אירוע כשל),
            # והסנטינל נשאר עד שהוא פג (SENTINEL_TTL_SECONDS) — ואז הסריקה תופסת את המשתמש שוב
            logger.exception("Failed to write the Drive schedule of user %s after the backup; the claim expires and is taken again", uid)


def _scan_disk_backups(db, now_iso: str):
    """סורק ומריץ גיבויי דיסק עם atomic claiming."""
    valid_keys = list(SCHEDULE_INTERVALS.keys())
    processed = 0
    while processed < MAX_BACKUPS_PER_SCAN:
        # הסנטינל נשמר: הכתיבה שבסוף הגיבוי (_finish_claim) נכתבת רק אם הוא עדיין שם
        sentinel = _sentinel_value()
        claimed = db.db.users.find_one_and_update(
            {
                "disk_backup_prefs.schedule_key": {"$in": valid_keys},
                "disk_backup_prefs.schedule_next_at": {"$lte": now_iso, "$ne": None},
            },
            {"$set": {"disk_backup_prefs.schedule_next_at": sentinel}},
            projection={"user_id": 1, "disk_backup_prefs": 1},
        )
        if not claimed:
            break
        processed += 1

        uid = claimed.get("user_id")
        disk_prefs = claimed.get("disk_backup_prefs") or {}
        schedule_key = disk_prefs.get("schedule_key")
        if not uid or not schedule_key or schedule_key not in SCHEDULE_INTERVALS:
            # החזרת sentinel — אחרת הגיבוי תקוע לנצח ב-2099
            _reset_disk_schedule(db, claimed)
            continue

        failures = _stored_failures(disk_prefs)
        logger.info("Running scheduled Disk backup for user %s", uid)
        # הגבול של הגיבוי עצמו: _perform_disk_backup אינו זורק, וכל כשל בו חוזר כ-False
        ok = _perform_disk_backup(uid)
        try:
            if ok:
                # last_backup_at מתאר את הגיבוי שנכתב לדיסק, ולכן הוא נכתב קודם ובנפרד מהתזמון: גם כשהמשתמש שינה את התזמון בינתיים, וגם כשכתיבת התזמון נכשלת
                try:
                    db.db.users.update_one({"user_id": uid}, {"$set": {"disk_backup_prefs.last_backup_at": _now_utc().isoformat()}})
                except PyMongoError:
                    logger.warning("Failed to update Disk last_backup_at for user %s", uid, exc_info=True)
                _record_success(db, uid, "disk_backup_prefs", sentinel, schedule_key, failures)
            else:
                _record_failed_attempt(db, uid, "disk_backup_prefs", sentinel, schedule_key, failures, target="disk")
        except PyMongoError:
            # כשל בכתיבת התזמון אינו כשל של הגיבוי: גיבוי שנכתב לדיסק לא נספר ככשל ולא מוביל ל-webapp_backup_retries_exhausted.
            # הסנטינל נשאר עד שהוא פג (SENTINEL_TTL_SECONDS), ואז הסריקה תופסת את המשתמש שוב
            logger.exception("Failed to write the Disk schedule of user %s after the backup; the claim expires and is taken again", uid)


def _reset_drive_schedule(db, claimed: dict):
    """מחזיר schedule_next_at מ-sentinel ל-retry delay (Drive, התזמון של הוובאפ)."""
    try:
        uid = claimed.get("user_id")
        if uid:
            db.db.users.update_one(
                {"user_id": uid},
                {"$set": {f"{drive_fields(DRIVE_OWNER).prefs}.schedule_next_at": _retry_next_at()}},
            )
    except Exception:
        logger.exception("Failed to reset Drive sentinel for user %s", claimed.get("user_id"))


def _reset_disk_schedule(db, claimed: dict):
    """מחזיר schedule_next_at מ-sentinel ל-retry delay (Disk)."""
    try:
        uid = claimed.get("user_id")
        if uid:
            db.db.users.update_one(
                {"user_id": uid},
                {"$set": {"disk_backup_prefs.schedule_next_at": _retry_next_at()}},
            )
    except Exception:
        logger.exception("Failed to reset Disk sentinel for user %s", claimed.get("user_id"))


def _scheduler_loop():
    """לולאת ה-scheduler הראשית."""
    logger.info("Backup scheduler started (scan every %ds)", SCAN_INTERVAL_SECONDS)
    # המתנה קצרה לתת לאפליקציה להתחיל
    time.sleep(30)
    while True:
        try:
            _scan_and_run()
        except Exception:
            logger.exception("Backup scheduler scan error")
        time.sleep(SCAN_INTERVAL_SECONDS)


def start_backup_scheduler():
    """מפעיל את ה-scheduler כ-daemon thread (קורא פעם אחת מ-app.py)."""
    global _scheduler_thread
    with _scheduler_lock:
        if _scheduler_thread is not None and _scheduler_thread.is_alive():
            return
        t = threading.Thread(target=_scheduler_loop, daemon=True, name="backup-scheduler")
        _scheduler_thread = t
        t.start()
        logger.info("Backup scheduler thread launched")


# --- פונקציות עזר לגיבוי מיידי (נקראות מה-API) ---

def trigger_drive_backup_now(user_id: int) -> dict:
    """מבצע גיבוי מיידי ל-Drive, ומחזיר ``{"ok": ..., "failure": ...}`` — ``failure`` הוא ``None`` או אחד מ-``FAILURE_*``, כדי ש"גבה עכשיו" יבקש להתחבר מחדש כשזו הסיבה.

    הערה: ``_perform_drive_backup`` כבר רושם את הניסיון ואת last_backup_at של הוובאפ,
    אז לא מעדכנים שוב כאן. גם כשהחיבור נדחה, התזמון אינו מושהה מכאן: אין כאן תפיסה של הסורק, והגיבוי המתוזמן הבא יגלה את הדחייה בעצמו, בקריאה אחת לגוגל, וישהה את עצמו.
    """
    outcome = _perform_drive_backup(user_id)
    return {"ok": outcome.ok, "failure": outcome.failure}


def trigger_disk_backup_now(user_id: int) -> dict:
    """מבצע גיבוי מיידי לדיסק."""
    ok = _perform_disk_backup(user_id)
    if ok:
        try:
            from database import db
            db.db.users.update_one(
                {"user_id": int(user_id)},
                {"$set": {"disk_backup_prefs.last_backup_at": _now_utc().isoformat()}},
            )
        except Exception:
            logger.warning("Failed to update Disk last_backup_at for user %s", user_id)
    return {"ok": ok}


def get_disk_backup_info(user_id: int) -> dict:
    """מחזיר מידע על גיבויי דיסק של המשתמש."""
    try:
        backup_dir = Path(DISK_BACKUP_DIR)
        if not backup_dir.exists():
            return {"count": 0, "total_size": 0, "backups": []}

        pattern = f"webapp_backup_{user_id}_*.zip"
        user_backups = sorted(backup_dir.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)

        backups = []
        total_size = 0
        for i, bp in enumerate(user_backups):
            try:
                stat = bp.stat()
                total_size += stat.st_size
                if i < 20:  # מחזירים רק 20 לתצוגה, אבל סוכמים את כולם
                    backups.append({
                        "name": bp.name,
                        "size": stat.st_size,
                        "created_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                    })
            except Exception:
                pass

        return {"count": len(user_backups), "total_size": total_size, "backups": backups}
    except Exception:
        logger.exception("Error getting disk backup info for user %s", user_id)
        return {"count": 0, "total_size": 0, "backups": []}
