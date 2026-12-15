"""
Note Reminder State — מתי תזכורת נחשבת פעילה, ומי מכריע את זה.

לתזכורת של פתק יש שני שדות שמתארים את אותה עובדה: ``status``, שהוא עמודת
מחזור החיים, ו-``ack_at``, שמסמן שהמשתמש כבר ראה אותה. כל עוד שניהם נכתבים
בנפרד הם נסחפים — וזה בדיוק מה שקרה: ``reminders_ack`` כתב ``ack_at`` ולא
נגע ב-``status``, ולכן תזכורת שנצפתה ונסגרה נשארה ``pending`` לנצח. כרטיס
הדשבורד, שסופר לפי ``status`` בלבד, דיווח כל תזכורת שנצפתה כ"בהמתנה" כשאף
אחת מהן לא המתינה לכלום. במדידה מול המסד, ביום שהבאג נמצא, **כל** המסמכים
באוסף היו במצב הזה — כלומר לא מקרה קצה אלא ההתנהגות היחידה שהייתה.

**גם הכתיבה עוברת כאן.** :func:`armed_fields`, :func:`snoozed_fields` ו-
:func:`acknowledge_fields` הן שלושת המעברים במחזור החיים, ואתרי הכתיבה
במסלולים מחזיקים רק את שדות הזהות (משתמש, פתק, קובץ). קבוע מצב שמשתנה משנה
כך גם מה נקרא וגם מה נכתב; לפני כן שני אתרי כתיבה החזיקו מחרוזות משלהם,
ותזכורות חדשות היו מפסיקות להתאים לפילטר בשקט.

המודול הזה הוא המקום היחיד שיודע מהי "תזכורת פעילה", והוא טהור בכוונה: בלי
Flask, בלי pymongo, בלי ``get_db``. כך ``webapp/sticky_notes_api``,
``webapp/app`` ו-``webapp/push_api`` — שלושת הצרכנים — מייבאים את אותה
הגדרה, בדיוק כמו ש-``sticky_notes_target`` עושה ליעד הפתק.

**למה פונקציה ולא קבוע.** הפילטר הורכב ביד בשמונה מקומות, בחמש וריאציות
שונות: חלקן בדקו ``ack_at``, חלקן לא, וההבדל לא נראה בקריאת אף אתר בנפרד.
:func:`active_reminder_filter` מחזירה מילון חדש בכל קריאה — הקורא מרחיב
אותו לפי הצורך (משתמש, זמן) בלי לשנות את המקור המשותף. קבוע ברמת מודול היה
משותף בהפניה, ומרחיב אחד היה מזהם את כל השאר.
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

from file_dates import as_utc, parse_stored_instant, stored_instant


#: התזכורת נוצרה וממתינה למועדה.
REMINDER_STATUS_PENDING = "pending"

#: המשתמש דחה אותה; ``remind_at`` הוזז קדימה ו-``ack_at`` אופס.
REMINDER_STATUS_SNOOZED = "snoozed"

#: **המצב הסופי, והשדה שחסר עד היום.** בלעדיו ``status`` לא סינן כלום:
#: לא היה לו ערך שלישי, ולכן ``status in (pending, snoozed)`` היה נכון על
#: כל מסמך באוסף. מי שסינן לפיו בלבד קיבל את הכול וחשב שסינן.
REMINDER_STATUS_ACKED = "acked"

#: המצבים שבהם תזכורת עדיין במחזור החיים הפעיל.
ACTIVE_REMINDER_STATUSES: Tuple[str, ...] = (
    REMINDER_STATUS_PENDING,
    REMINDER_STATUS_SNOOZED,
)


def active_reminder_filter() -> Dict[str, Any]:
    """תנאי ה"תזכורת פעילה" — שני השדות יחד, תמיד.

    ``status`` לבדו אינו מספיק גם אחרי התיקון: מסמך שנכתב לפני שהמצב הסופי
    היה קיים נשאר ``pending`` עם ``ack_at`` מלא, ויישאר כזה עד שהמיגרציה
    תרוץ. ``ack_at`` לבדו אינו מספיק כי ``snooze`` מאפס אותו בכוונה — תזכורת
    דחויה היא פעילה שוב. רק שניהם יחד מתארים את מה שהקוראים באמת שואלים.

    :returns: מילון חדש בכל קריאה, בטוח להרחבה במקום.
    """
    return {
        "status": {"$in": list(ACTIVE_REMINDER_STATUSES)},
        "ack_at": None,
    }


def is_active_reminder(doc: Any) -> bool:
    """אותו תנאי של :func:`active_reminder_filter`, על מסמך שכבר בזיכרון.

    יש קורא שאינו יכול לשאול את המסד: מי שקיבל מסמך מתוך פעולת כתיבה
    (``find_one_and_update`` או ``find_one_and_delete`` שמחזירים את המסמך שלפני)
    ורוצה לדעת אם מה שהוחלף או נמחק היה תזכורת פעילה (``note_reminder_store``).
    שאילתה נוספת הייתה עונה על מסמך אחר מזה שהכתיבה פגשה.

    **אותה סמנטיקה של מונגו, לא של פייתון:** ``{"ack_at": None}`` תופס גם מסמך
    שאין בו השדה, ולכן ``doc.get("ack_at") is None``; ו-``status`` חסר אינו
    מתאים ל-``$in``, ולכן ``None`` אינו ברשימה. ``tests/test_note_reminder_store_mongo.py``
    משווה את שני התנאים מול מונגו אמיתי, כדי שלא ייפרדו.

    :param doc: המסמך, או ``None`` (אין מסמך — ולכן גם אין תזכורת פעילה).
    """
    if not isinstance(doc, dict):
        return False
    return doc.get("status") in ACTIVE_REMINDER_STATUSES and doc.get("ack_at") is None


def armed_fields(remind_at: datetime, now: datetime) -> Dict[str, Any]:
    """השדות שדורכים תזכורת — קביעה ראשונה או קביעה מחדש, אותה כתיבה.

    ``ack_at`` מתאפס בכוונה: קביעה מחדש פותחת גם תזכורת שכבר אושרה, וזה
    המסלול היחיד שעושה זאת. ``needs_push`` נדרך כדי שהשליחה תצא שוב.

    :param remind_at: המועד, מודע-אזור, באחריות הקורא.
    :param now: חותמת הכתיבה, מודעת-אזור.
    """
    return {
        "status": REMINDER_STATUS_PENDING,
        "remind_at": remind_at,
        "snooze_until": None,
        "ack_at": None,
        "updated_at": now,
        "needs_push": True,
    }


def snoozed_fields(until: datetime, now: datetime) -> Dict[str, Any]:
    """השדות שדוחים תזכורת **פעילה** ל-``until``.

    אין כאן ``ack_at``: הדחייה חלה רק תחת :func:`active_reminder_filter`, שכבר
    דורש שהוא ריק, ולכן איפוס שלו היה כתיבה מתה. תזכורת שאושרה נפתחת מחדש
    דרך :func:`armed_fields`, לא דרך דחייה.
    """
    return {
        "status": REMINDER_STATUS_SNOOZED,
        "remind_at": until,
        "snooze_until": until,
        "updated_at": now,
        "needs_push": True,
    }


def acknowledge_fields(now: Any) -> Dict[str, Any]:
    """השדות שסוגרים תזכורת — **את שניהם, באותה כתיבה**.

    זו הנקודה שבה הסחיפה נולדה, ולכן היא הפכה לפונקציה: מי שסוגר תזכורת
    אינו יכול לכתוב ``ack_at`` ולשכוח את ``status``, כי אין לו את המילון
    החלקי בכלל. הקורא מעביר את המילון הזה כמו שהוא ל-``$set`` יחיד, וכך
    מונגו מחילה את שניהם אטומית על המסמך.

    :param now: חותמת הזמן לכתיבה — מודעת-אזור, באחריות הקורא.
    """
    return {
        "status": REMINDER_STATUS_ACKED,
        "ack_at": now,
        "updated_at": now,
    }


def seconds_until(value: Any, now: datetime) -> Optional[int]:
    """כמה שניות נותרו עד ``value`` — או ``None`` כשאין מה למדוד.

    **התיוג קורה כאן, ובכוונה.** מונגו מחזירה ערך נאיבי אלא אם הלקוח נבנה
    עם ``tz_aware``, והחיסור בין ערך נאיבי לערך מודע־אזור זורק ``TypeError``
    בפייתון. הבדיקה אינה קישוט: היא ההבדל בין חישוב נכון לבין חריגה שתיבלע
    למעלה ותחזיר 500 על מסלול שנקרא בכל טעינת עמוד.

    ערך שכבר עבר מוחזר כ-``0`` ולא כמספר שלילי — הקורא מתרגם את זה
    ל"שאל שוב מיד", וזו התשובה הנכונה לתזכורת שמועדה חלף.

    **ומעוגל כלפי מעלה.** ``int`` חתך מטה, ולכן הלקוח התעורר רגע לפני המועד,
    לא מצא כלום, קיבל ``0``, ורצפת הדקה שלו הפכה את זה לכמעט דקה של איחור
    בבועה — כמעט בכל יקיצה מתוזמנת. התיוג של ערך נאיבי עובר דרך
    :func:`file_dates.as_utc`, אותו כלל שכל שאר הקוראים משתמשים בו.

    :param value: חותמת מהמסד, מודעת־אזור או נאיבית (שאז היא UTC).
    :param now: ההווה, מודע־אזור.
    """
    if not isinstance(value, datetime):
        return None
    return max(0, math.ceil((as_utc(value) - as_utc(now)).total_seconds()))


def occurrence_key(value: datetime) -> datetime:
    """המועד כפי שהמסד שומר אותו: UTC מודע-אזור, ברזולוציית מילישניות.

    מפתח שמשווים לערך שנקרא מהמסד חייב לעבור את אותו חיתוך שהמסד עושה, אחרת אישור שנושא מחרוזת מדויקת יותר
    מהמסד לא יתאים לעולם. הכלל עצמו — :func:`file_dates.stored_instant`, המקום היחיד שלו.
    """
    return stored_instant(value)


def parse_remind_at(raw: Any) -> Optional[datetime]:
    """המועד שההתראה או החלונית נשאו, כמפתח להתאמה מול המסד.

    ``None`` או מחרוזת ריקה ← אין קשירה: לקוח ישן, או התראה שהוצגה לפני שהמועד נוסף לה. מחרוזת ISO ← המפתח
    (:func:`occurrence_key`). כל דבר אחר זורק ``ValueError``, והמסלול עונה 400: קלט פסול אינו "בלי קשירה", אחרת שגיאה
    בלקוח הייתה סוגרת תזכורת שרירותית. הפענוח והנרמול — :func:`file_dates.parse_stored_instant`, שם גם הנימוק
    ל-``OverflowError`` שהופך ל-``ValueError``.
    """
    return parse_stored_instant(raw, field="remind_at")
