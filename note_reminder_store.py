"""Note Reminder Store — הכתיבה, הביטול והקריאה של תזכורת פתק, פעם אחת, לכל מי שנוגע בה.

לתזכורת של פתק יש שני כותבים: הוובאפ (``set_note_reminder`` ו-``delete_note_reminder`` ב-
``webapp/sticky_notes_api.py``, מחלון ה-🔔), ושרת ה-MCP (``codekeeper_set_note_reminder`` ו-
``codekeeper_cancel_note_reminder``), שדרכו סוכן קובע ומבטל. שולח הפוש (``push_api._send_due_once``)
אינו שואל מי כתב: הוא שולף לפי מועד ומצב. לכן החוזה כאן הוא **שהמסמך זהה, מי שלא יכתוב אותו**.

**למה מודול ולא שני מימושים.** ``note_reminder_state`` כבר מחזיק את שדות מחזור החיים
(:func:`note_reminder_state.armed_fields`), אבל שדות הזהות — ``user_id``, ``note_id``, ``file_id``,
``board_id`` — נכתבו ביד בתוך הראוט. כלי שהיה מעתיק אותם היה אתר כתיבה שני, וזו בדיוק הסחיפה
ש-``note_reminder_state`` נכתב כדי למנוע, בחצי השני של המסמך (``derived-field-added-to-one-writer``).
``board_id`` הוא הדוגמה: הוא נוסף לכתיבה באיחור, ובלעדיו התראה על פתק לוח לא ידעה לאן להיפתח.
``tests/test_note_reminder_store_single_writer.py`` סורק את הריפו ונופל על כתיבה של שדות הזהות או
של הדריכה ל-``note_reminders`` מכל מקום אחר.

**טהור בזמן הייבוא**, כמו ``note_threads``: בלי Flask ובלי pymongo ברמת המודול, ובלי תופעת לוואי
בייבוא — שרת ה-MCP מייבא כאן (הכלל שבראש ``mcp_server/__init__.py``). הפעולות מקבלות את האוספים
בהזרקה, ו-``pymongo`` נטען בתוכן. ``note_reminder_state`` נשאר טהור לגמרי, בלי אוספים, כמו שהוא
מצהיר על עצמו.

**מה שמוחלף ומה שבוטל נקראים מתוך הכתיבה עצמה.** הקביעה היא ``find_one_and_update`` עם
``ReturnDocument.BEFORE``, והביטול מוחק כל מסמך ב-``find_one_and_delete``: המסמך שחוזר הוא בדיוק
המסמך שהפעולה פגשה. קריאה נפרדת לפני הכתיבה הייתה יכולה לדווח על תזכורת שמישהו שינה בינתיים.
"הוחלף" ו"בוטל" הם רק מסמך שעונה ל-:func:`note_reminder_state.is_active_reminder` — גם תזכורת שמועדה
עבר ועוד לא אושרה, ולא מסמך שכבר אושר. **הביטול מוחק רק את המסמכים שהיו כשהתחיל**
(:func:`cancel_note_reminder`), ולכן תזכורת שנוצרה אחריו נשארת; בפתק שיש לו מסמך אחד או אין לו,
קביעה וביטול שרצים יחד נגמרים כאילו רצו בזה אחר זה, באחד משני הסדרים. כשכבר יש כפול — לא מובטח.

**תזכורת אחת לפתק היא כוונה ולא אכיפה.** ל-``user_note_idx`` אין ``unique``, ושתי קביעות מקבילות
יכולות להשאיר שני מסמכים לאותו פתק (תור הכתיבה של ה-MCP מסדר רק כותבי MCP, ומול הוובאפ החלון
נשאר). הפעולות כאן ממוינות לפי :data:`_REPRESENTATIVE_SORT`, כך שכשיש כפול, הן פוגעות במסמך
הפעיל שיירה ראשון ולא במסמך שרירותי — ו-:func:`active_note_reminder` מציגה את אותו מסמך. הקביעה
אינה נוגעת בכפול; הביטול מוחק את כולם. אילוץ במסד (אינדקס ייחודי) הוא מה שהיה סוגר את החלון, והוא
מחוץ לתחום כרגע.

**והקריאה כאן, ליד הכתיבה.** :func:`active_note_reminder` היא המקום היחיד שקורא את התזכורת של
פתק — הראוט ``get_note_reminder`` של הוובאפ, והתשובות של הקביעה והביטול, שמחזירות את המצב שנשאר
אחרי הכתיבה. שאילתה משלה בכל ראוט הייתה עוד עותק של "מהי התזכורת הפעילה ומי הנציג" (R6).

**ההרשאה אינה כאן.** הקורא בודק לפני הקריאה שהפתק שייך למשתמש (הוובאפ — ``_ensure_user_owns_note``;
ה-MCP — השער של ``codekeeper_get_note``, ``handlers._readable_note``), ו-``user_id`` מגיע תמיד מהזהות
המאומתת. כל פעולה כאן תחומה ל-``(user_id, note_id)`` (:func:`reminder_scope`).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Mapping

from note_reminder_state import active_reminder_filter, armed_fields, is_active_reminder

__all__ = [
    "NOTE_REMINDERS_BY_NOTE_INDEX",
    "NOTE_REMINDERS_COLLECTION",
    "ReminderOrphanCleanupFailed",
    "ReminderStoreError",
    "ReminderWriteFailed",
    "active_note_reminder",
    "arm_note_reminder",
    "cancel_note_reminder",
    "delete_note_reminders",
    "note_reminders_indexes",
    "reminder_identity_fields",
    "reminder_scope",
]

logger = logging.getLogger(__name__)

NOTE_REMINDERS_COLLECTION = "note_reminders"

#: האינדקס שכל פעולה כאן נשענת עליו (``reminder_scope``). השם הוא השם שהוובאפ בנה תמיד, כדי
#: שההצהרה ב-``DatabaseManager._create_indexes`` תפגוש את האינדקס הקיים ולא תיצור שני.
NOTE_REMINDERS_BY_NOTE_INDEX = "user_note_idx"

#: איזה מסמך הקביעה והביטול פוגשים כשיש יותר מאחד לאותו פתק: הפעיל, ומבין הפעילים זה שיירה ראשון.
#: ``ack_at`` ריק (או חסר) ממוין לפני תאריך — ``null`` קודם לתאריכים בסדר ההשוואה של BSON — ולכן
#: מסמך שלא אושר בא ראשון; ואחריו ``remind_at`` עולה, אותו סדר של ``get_note_reminder``.
_REPRESENTATIVE_SORT = [("ack_at", 1), ("remind_at", 1)]

#: מה שחוזר מהמסמך שלפני הכתיבה: מה שמכריע אם הוא היה פעיל, והמועד שמדווח עליו.
_REPORTED_FIELDS = {"_id": 0, "status": 1, "ack_at": 1, "remind_at": 1}

#: מה ש-:func:`active_note_reminder` מחזירה מהתזכורת הפעילה — המזהה, המצב והמועדים. ``ack_at`` אינו
#: כאן: המסנן כבר דורש שהוא ריק.
_ACTIVE_FIELDS = {"_id": 1, "status": 1, "remind_at": 1, "snooze_until": 1}


class ReminderStoreError(Exception):
    """הבסיס של שתי החריגות כאן. הודעה קבועה ובלי פרטי המסד — היא יכולה להגיע לסוכן כטקסט."""


class ReminderWriteFailed(ReminderStoreError):
    """הכתיבה עצמה נכשלה: לא נכתב דבר שאפשר לסמוך עליו. החריגה של המסד ב-``__cause__``."""


class ReminderOrphanCleanupFailed(ReminderStoreError):
    """הפתק נמחק בין הבדיקה לכתיבה, והמחיקה של התזכורת שנכתבה נכשלה: נשארה תזכורת יתומה."""


def reminder_scope(user_id: int, note_doc_id: Any) -> dict[str, Any]:
    """המסנן של התזכורות של פתק אחד של משתמש אחד — ``(user_id, note_id)`` של ``note_reminders``.

    **``note_id`` נגזר מה-``_id`` של מסמך הפתק, ולא מהמחרוזת שהגיעה מהקורא.** ``ObjectId``
    מקבל hex באותיות גדולות, ו-``str`` שלו תמיד בקטנות; עד נובמבר 2026 ``set_note_reminder``
    שמר את מה שהלקוח שלח, ו-``delete_note``, שמוחק לפי ``str(oid)``, לא מצא תזכורת שנקבעה דרך
    כתובת באותיות גדולות — והיא נשארה יתומה. הקורא מעביר את ה-``_id`` של הפתק כמו שהוא: את
    מה שקריאת הפתק החזירה (גם פתק ישן שה-``_id`` שלו מחרוזת), או את ה-``oid`` שנמחק. זו אותה
    צורה ש-``note_threads.thread_scope`` שומר לשרשורים.
    """
    return {"user_id": int(user_id), "note_id": str(note_doc_id)}


def reminder_identity_fields(user_id: int, note: Mapping[str, Any]) -> dict[str, Any]:
    """שדות הזהות של תזכורת, נגזרים ממסמך הפתק — **המקום היחיד שבונה אותם**.

    ``file_id`` ו-``board_id`` הם מה שה-Service Worker וההתראה נושאים (``push_api._build_reminder_payload``).
    לפתק לוח אין ``file_id``, ולפתק על קובץ אין ``board_id``; שדה שאין ערך נכתב כמחרוזת ריקה, ולא
    ``"None"`` — ``str(None)`` היה הופך פתק שה-``file_id`` שלו ``null`` למזהה קובץ בשם ``None``.
    """
    return {
        **reminder_scope(user_id, note["_id"]),
        "file_id": str(note.get("file_id") or ""),
        "board_id": str(note.get("board_id") or ""),
    }


def note_reminders_indexes() -> list[dict[str, Any]]:
    """הגדרת האינדקס שהפעולות כאן נשענות עליו, בצורה ש-``safe_create_index`` מקבלת.

    ``DatabaseManager._create_indexes`` מצהיר עליו בכל עלייה, בשני השירותים — שניהם כותבים לאוסף
    (``BY-STACK/mongodb.md``, "אינדקס שמוצהר במקום שהכותב אינו עובר בו"). עד דצמבר 2026 הוא נבנה
    רק ב-``_ensure_indexes`` של הוובאפ. אינדקס ביצועים בלבד, בלי ``unique``: כשל ביצירה הוא איטיות.
    """
    return [
        {
            "keys": [("user_id", 1), ("note_id", 1)],
            "name": NOTE_REMINDERS_BY_NOTE_INDEX,
        },
    ]


def arm_note_reminder(
    reminders: Any,
    notes: Any,
    *,
    user_id: int,
    note: Mapping[str, Any],
    remind_at: datetime,
    now: datetime,
) -> dict[str, Any]:
    """קובע את התזכורת של הפתק ל-``remind_at`` — קביעה ראשונה, או החלפה של הקיימת.

    :param reminders: האוסף ``note_reminders``.
    :param notes: האוסף ``sticky_notes``, לבדיקה החוזרת שאחרי הכתיבה.
    :param note: מסמך הפתק כמו שנקרא מהמסד, **אחרי** שהקורא בדק שהוא של ``user_id``.
    :param remind_at: המועד, מודע-אזור.
    :param now: חותמת הכתיבה, מודעת-אזור.
    :returns: ``{"ok": True, "replaced": <מסמך>|None}`` — ``replaced`` הוא המסמך שלפני הכתיבה
        (``status``, ``ack_at``, ``remind_at``) כשהוא היה תזכורת פעילה; או ``{"ok": False,
        "error": "not_found"}`` כשהפתק נמחק בין הבדיקה לכתיבה, ואז לא נשארת תזכורת.
    :raises ReminderWriteFailed: הכתיבה נכשלה.
    :raises ReminderOrphanCleanupFailed: הפתק נמחק, והתזכורת שנכתבה לא נמחקה.

    **הבדיקה החוזרת אחרי הכתיבה.** הקורא בדק שהפתק קיים ורק אחר כך קרא לכאן — check-then-act.
    ``delete_note`` שרץ ביניהם מוחק את הפתק ואת התזכורות שלו עוד לפני שהתזכורת נכתבה, והיא הייתה
    נשארת יתומה. ``delete_note`` מוחק את הפתק **לפני** התזכורות, ולכן הקריאה כאן סוגרת את החלון:
    אם הניקוי שלו רץ לפני הכתיבה, הפתק כבר חסר כשקוראים כאן, ומוחקים את מה שנכתב; ואם אחריה,
    הוא מחק אותה בעצמו. **מה-primary במפורש** (``Collection.with_options``, pymongo 4.15.3, כמו
    ``find_version_by_id`` ב-``database/repository.py``): משני שמפגר יכול לא לראות פתק שזה עתה נוצר,
    ואז הניקוי היה מוחק תזכורת חיה. האוסף לקריאה הזו נקשר **לפני** הכתיבה, באותו נימוק של
    ``ProductionBackend._primary_reader``: אוסף בלי ``with_options`` נופל לפני שנכתב דבר.
    **וקריאה שנכשלה אינה "אין פתק"**: לא מוחקים, התזכורת נשארת כמו שנכתבה, ונשארת עקבה בלוג.
    """
    from pymongo import ReadPreference, ReturnDocument
    from pymongo.errors import PyMongoError

    scope = reminder_scope(user_id, note["_id"])
    fields = {
        **reminder_identity_fields(user_id, note),
        # שדות מחזור החיים מגיעים מהמודול, כדי שקבוע שמשתנה ישנה גם את הכתיבה.
        **armed_fields(remind_at, now),
    }
    read_back = notes.with_options(read_preference=ReadPreference.PRIMARY)
    try:
        before = reminders.find_one_and_update(
            scope,
            {"$set": fields, "$setOnInsert": {"created_at": now}},
            projection=_REPORTED_FIELDS,
            sort=_REPRESENTATIVE_SORT,
            upsert=True,
            return_document=ReturnDocument.BEFORE,
        )
    except PyMongoError as exc:
        raise ReminderWriteFailed("writing the note reminder failed") from exc

    note_gone = False
    try:
        note_gone = read_back.find_one({"_id": note["_id"], "user_id": int(user_id)}, {"_id": 1}) is None
    except PyMongoError:
        logger.warning(
            "note reminders: could not recheck note %s after setting its reminder", note["_id"], exc_info=True
        )
    if note_gone:
        try:
            reminders.delete_many(scope)
        except PyMongoError as exc:
            raise ReminderOrphanCleanupFailed(
                "the note was deleted while its reminder was being set, and removing that reminder failed"
            ) from exc
        return {"ok": False, "error": "not_found"}
    return {"ok": True, "replaced": before if is_active_reminder(before) else None}


def cancel_note_reminder(reminders: Any, *, user_id: int, note_doc_id: Any) -> dict[str, Any]:
    """מבטל את התזכורת של הפתק — כל מסמך שהיה לו כשהביטול התחיל, גם כפול משתי קביעות מקבילות.

    :returns: ``{"ok": True, "cancelled": <מסמך>|None}`` — ``cancelled`` הוא התזכורת הפעילה שבוטלה
        (``status``, ``ack_at``, ``remind_at``), או ``None`` כשלא הייתה תזכורת פעילה. ``None`` אינו
        כשל: המצב הסופי הוא מה שביקשו. אבל הוא שם, כדי שקורא ששלח מזהה של פתק אחר יראה שלא בוטל דבר.

    **קודם המזהים, ואז מחיקה של כל מזהה בנפרד** — ולא ``delete_many`` על התחום. בפתק שיש לו מסמך אחד
    או אין לו, ביטול וקביעה שרצים יחד חייבים להיגמר כאילו רצו בזה אחר זה, באחד משני הסדרים. ``delete_many`` על התחום
    אחרי המחיקה הראשונה שבר את זה: קביעה שהגיעה ביניהן לא מצאה מסמך, יצרה חדש, ודיווחה שנקבעה — ו-
    ``delete_many`` מחק אותו. הקובע קיבל "נקבעה", הביטול דיווח על התזכורת הישנה, ולא נשארה תזכורת:
    תוצאה שאף סדר טורי אינו נותן. מזהה של מסמך שנוצר אחרי הצילום אינו ברשימה, ולכן תזכורת כזו
    נשארת — כמו בסדר "ביטול ואז קביעה". מסמך מהצילום שקביעה עדכנה במקום (אותו ``_id``) נמחק
    בגרסתו העדכנית, וזה מה ש-``find_one_and_delete`` מחזיר — כמו בסדר "קביעה ואז ביטול".

    הצילום ממוין לפי :data:`_REPRESENTATIVE_SORT`, ומה שמדווח הוא המסמך הראשון בסדר הזה שנמחק והיה
    פעיל — אותו נציג שהקביעה פוגעת בו. **כשכבר יש כפול** (שתי קביעות מקבילות, ``user_note_idx`` בלי
    ``unique``) וקביעה רצה באמצע הביטול, אין סדר טורי שמובטח: בלי טרנזקציה אין מחיקה אטומית של כמה
    מסמכים. מה שכן מובטח גם שם — מסמך שנוצר אחרי שהביטול התחיל אינו נמחק. כשל של המסד עולה כמו שהוא.
    """
    scope = reminder_scope(user_id, note_doc_id)
    snapshot = [doc["_id"] for doc in reminders.find(scope, {"_id": 1}).sort(_REPRESENTATIVE_SORT)]
    cancelled = None
    for doc_id in snapshot:
        # ``None`` — מישהו אחר כבר מחק אותו (ביטול מקביל, או מחיקת הפתק); אין כאן מה לדווח עליו.
        gone = reminders.find_one_and_delete({**scope, "_id": doc_id}, projection=_REPORTED_FIELDS)
        if cancelled is None and is_active_reminder(gone):
            cancelled = gone
    return {"ok": True, "cancelled": cancelled}


def active_note_reminder(reminders: Any, *, user_id: int, note_doc_id: Any) -> dict[str, Any] | None:
    """התזכורת הפעילה של הפתק — המסמך (``_id``, ``status``, ``remind_at``, ``snooze_until``), או ``None``.

    **"פעילה" היא** :func:`note_reminder_state.active_reminder_filter` — **גם תזכורת שמועדה עבר ועוד
    לא אושרה**, אותה הגדרה ש-``replaced`` ו-``cancelled`` מדווחים לפיה. מי שמציג רק תזכורת עתידית
    (פריט התזכורת ב-``NOTE_MENU_ITEMS`` של ``sticky-notes.js``) מחיל את זה על המועד שחזר, ולא שואל
    כאן שאלה שנייה.

    **כשיש כפול** (שתי קביעות מקבילות, ``user_note_idx`` בלי ``unique``), חוזר המסמך הראשון לפי
    :data:`_REPRESENTATIVE_SORT` — אותו אובייקט מיון של הקביעה ושל הביטול, ולכן זה המסמך שקביעה הבאה
    תחליף, ולא מסמך שרירותי (``unsorted-representative``). בתוך המסנן ``ack_at`` תמיד ריק, ולכן בפועל
    זה ``remind_at`` עולה: המועד שיירה ראשון.

    ``note_doc_id`` הוא ה-``_id`` של מסמך הפתק, כמו ב-:func:`reminder_scope`. כשל של המסד עולה כמו
    שהוא: הקורא מבחין בין "אין תזכורת" לבין "לא נקרא".
    """
    return reminders.find_one(
        {**active_reminder_filter(), **reminder_scope(user_id, note_doc_id)},
        _ACTIVE_FIELDS,
        sort=_REPRESENTATIVE_SORT,
    )


def delete_note_reminders(reminders: Any, *, user_id: int, note_doc_id: Any) -> int:
    """מוחק את כל התזכורות של פתק שנמחק — כמה נמחקו. כשל של המסד עולה כמו שהוא.

    הקורא היחיד הוא ``delete_note`` בוובאפ, **רק אחרי** שהפתק עצמו נמחק (``deleted_count == 1``):
    בסדר ההפוך, מחיקה שנכשלה הייתה מוחקת תזכורת של פתק שנשאר. אותו סדר של
    ``note_threads.delete_note_threads``.
    """
    return int(reminders.delete_many(reminder_scope(user_id, note_doc_id)).deleted_count)
