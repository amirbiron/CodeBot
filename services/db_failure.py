"""סיווג של כשל מונגו בשביל תשובה של API: "המסד איטי" מול "המסד לא זמין".

שני צרכנים: החיפוש בתיעוד והחילוץ (``services/docs_search_service.py``, ``services/docs_extract_service.py``), ו"שאל את
המסמך" (``services/file_ask_service.py``). כל אחד עוטף את הקריאה שלו ב-``pymongo.timeout`` ומחזיר על חריגת זמן קוד משלו
(``database_timeout``). הכלל כתוב כאן פעם אחת, כדי ששני העותקים לא יתרחקו זה מזה (R6). המודול טהור: בלי Flask ובלי
מסד, רק ההיררכיה של החריגות של pymongo.
"""

from __future__ import annotations

from pymongo.errors import PyMongoError, ServerSelectionTimeoutError


def ran_out_of_time(exc: PyMongoError) -> bool:
    """חריגת זמן של שאילתה: ``exc.timeout``, הסיווג של pymongo עצמה, ולא ניחוש לפי סוג החריגה. שרת שלא נמצא בכלל
    (``ServerSelectionTimeoutError``, שגם הוא ``timeout``) הוא מסד שאינו זמין, ולא שאילתה איטית — הקורא מחזיר עליו
    ``database_unavailable``."""
    return bool(exc.timeout) and not isinstance(exc, ServerSelectionTimeoutError)
