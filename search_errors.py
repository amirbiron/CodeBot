"""השגיאות של מנוע החיפוש, במודול בלי תלויות.

``webapp/app.py`` מייבא את ``search_engine`` בתוך ``try``, כי המנוע תלוי במסד, ב-``rapidfuzz`` ובשירותים
אחרים, וכשהייבוא נכשל החיפוש הגלובלי עונה שהוא לא זמין. השגיאה שהוובאפ תופס חייבת להיות זמינה גם אז, ולכן
היא כאן ולא ב-``search_engine.py``: אחרת הוובאפ היה צריך עותק חלופי שלה, עם ממשק שעלול להיפרד מהמקור.
``search_engine`` מייבא מכאן ומייצא הלאה, כך ש-``search_engine.SearchUnavailableError`` הוא אותה מחלקה.
"""

#: הסיבה של ``SearchUnavailableError`` כשהאינדקס בזיכרון כבוי (``SEARCH_MEMORY_INDEX_ENABLED``),
#: והסוג שנבחר — ``TEXT`` או ``FUNCTION`` — קורא ממנו.
MEMORY_INDEX_DISABLED = "memory_index_disabled"


class SearchUnavailableError(Exception):
    """סוג החיפוש שנבחר לא זמין בשרת הזה — מצב שידוע מראש, ולא כשל.

    ``AdvancedSearchEngine.search`` זורק אותה תמיד, גם בלי ``raise_on_error``: אין חיפוש אחר שעונה
    במקומו, ורשימה ריקה הייתה נראית כמו "לא נמצאו תוצאות". ``reason`` אומר למה
    (``AdvancedSearchEngine.unavailable_reason``).
    """

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason
