"""קריאת הקובץ של המשתמש מהמסד, לפיצ'רים ששולחים אותו למודל שפה: "שאל את המסמך" (``services/file_ask_service.py``)
ו"סכם את המסמך" (``services/file_summary_service.py``).

**הראוט קורא, והמודול הזה מגביל ומסווג.** הפונקציה שקוראת את הקובץ היא של הראוט (``_model_file_reader`` ב-
``webapp/app.py``: בדיקת הבעלות, קובץ רגיל או של ``large_files``, וגרסה ישנה כמו שהיא מוצגת). כאן — התקרה על הזמן של
הקריאה (:data:`FILE_DB_TIMEOUT_SECONDS`), והכשלים הצפויים כ-:class:`FileReadError` עם קוד יציב.

**החוזה ניטרלי, והתרגום בגבול של כל פיצ'ר.** :class:`FileReadError` אינה שייכת לאף פיצ'ר: כל שירות תופס אותה וזורק את
מחלקת השגיאה שלו עם אותו קוד ואותו סטטוס, וכך אף פיצ'ר לא תלוי בחוזה השגיאות של פיצ'ר אחר. עד 10.12.2026 הקריאה ישבה
ב"שאל", ו"סכם" תפס את ``FileAskError`` שלו.
"""

from __future__ import annotations

import logging
from typing import Callable, Optional, TypeVar

import pymongo
from pymongo.errors import ConnectionFailure, PyMongoError

from services.db_failure import ran_out_of_time

logger = logging.getLogger(__name__)

#: התקרה על קריאת הקובץ מהמסד, ב-``pymongo.timeout``. ללקוח של הוובאפ אין תקרה על קריאה מהרשת (``get_db`` קובע רק
#: ``serverSelectionTimeoutMS``), ולכן בלעדיה מסד תקוע היה מחזיק את הבקשה. אותו ערך כמו ``SEARCH_DB_TIMEOUT_SECONDS``
#: של החיפוש בתיעוד, לקריאה של מסמך אחד לפי ``_id``. ההמתנה של הדפדפן בכל פיצ'ר (``ASK_DEADLINE_MS`` ב-``md-ask.js``,
#: ``SUMMARY_DEADLINE_MS`` ב-``md-summary.js``) ארוכה מסכום התקרה הזו והתקרה על הקריאה למודל, והבדיקות של שני
#: השירותים משוות ביניהן.
FILE_DB_TIMEOUT_SECONDS = 5.0

_T = TypeVar("_T")


class FileReadError(Exception):
    """כשל צפוי של קריאת הקובץ, עם קוד יציב ל-API ולממשק ועם סטטוס ה-HTTP שלו. השירות שקרא תופס אותה וזורק את המחלקה
    שלו עם אותו ``code`` ואותו ``http_status``."""

    def __init__(self, code: str, http_status: int) -> None:
        super().__init__(code)
        self.code = code
        self.http_status = http_status


def read_user_file(read: Callable[[], Optional[_T]], label: str) -> _T:
    """מה ש-``read`` החזיר — הקובץ שהראוט קרא — או :class:`FileReadError`. ``label`` — הקידומת בלוג, של הפיצ'ר שקרא.

    ``read`` הוא של הראוט: ``None`` — אין למשתמש קובץ כזה (``file_not_found``); ``PyMongoError`` — כשל של המסד;
    ``FileReadError`` משלו — כשל שהראוט מזהה לפני הקריאה (מסד בצינון, ``database_unavailable``), והוא עובר כמו שהוא.
    חריגת זמן (``database_timeout``) ומסד שאינו זמין (``database_unavailable``) מקבלים קוד משלהם, וכל כשל אחר של המסד —
    באג — עולה כמו שהוא. הקריאה מוגבלת ב-:data:`FILE_DB_TIMEOUT_SECONDS`."""
    try:
        with pymongo.timeout(FILE_DB_TIMEOUT_SECONDS):
            value = read()
    except PyMongoError as exc:
        if ran_out_of_time(exc):
            raise FileReadError("database_timeout", 504) from exc
        if isinstance(exc, ConnectionFailure):
            logger.warning("%s: the database is unreachable (%s)", label, type(exc).__name__)
            raise FileReadError("database_unavailable", 503) from exc
        raise
    if value is None:
        raise FileReadError("file_not_found", 404)
    return value


def utf8_size(text: str) -> int:
    """הגודל של ``text`` בבתים של UTF-8 — היחידה של תקרות הגודל של הקובץ (``MAX_FILE_BYTES`` של כל פיצ'ר).
    ``surrogatepass``: surrogate בודד בטקסט שנשמר נספר כשלושה בתים, במקום לזרוק."""
    return len(text.encode("utf-8", "surrogatepass"))
