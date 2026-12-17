"""Pure tool handlers.

These are plain functions (no MCP / no Starlette imports) that validate and
clamp inputs, then delegate to a ``Backend``. Keeping them separate from the
FastMCP wiring makes the business logic trivially unit-testable.

Every handler takes an authoritative, server-derived ``user_id`` — callers must
never pass a client-supplied user id here.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import functools
import itertools
import json
import re
from typing import Annotated, Any, Callable, NamedTuple

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from . import answer_fit
from .answer_size import BYTE_BUDGET_REASON, OUTPUT_BYTE_BUDGET, list_item_cost

# תקרת התוכן מיובאת ולא מוקלדת. עד היום MCP והוובאפ החזיקו כל אחד את המספר
# שלו, כך ששינוי באחד היה משאיר את השני אוכף ערך אחר — ואז אותו פתק נדחה
# בערוץ אחד ומתקבל בשני.
from sticky_notes_target import MAX_NOTE_CHARS as MAX_NOTE_CONTENT
from sticky_notes_target import DEFAULT_NOTE_COLOR_ID, resolve_note_color

# המפרט של העלאות ה-MCP — מודול שורש טהור, בלי מסד ובלי MCP, ולכן מותר כאן.
from mcp_uploads import UPLOAD_TTL_SECONDS, UploadStorageUnavailable, is_upload_id

# תקרת האורך של תיאור קובץ — מודול שורש טהור (``typing`` בלבד), ולכן מותר כאן. עד
# #3489 הקבוע ישב ב-``database.repository``, והמודול הזה לא יכול היה לייבא אותו
# בלי לגרור את חבילת המסד — ולכן ``codekeeper_save_file`` לא אכף אותו כלל.
from file_description import description_length_error

# שרשורי התגובות על פתקים — המודל והכללים, מודול שורש טהור שמשותף עם הוובאפ.
from note_threads import (
    AUTHOR_AGENT,
    BLOCKS_ON_USER_FIELD,
    MAX_CLIENT_NAME_CHARS,
    MAX_COMMENT_CHARS,
    MAX_COMMENTS_PER_THREAD,
    MAX_WORKING_ON_CHARS,
    STATUS_OPEN,
    STATUS_RESOLVED,
    agent_author,
    blocks_on_user_error,
    comment_body_error,
    parse_thread_id,
    utf8_encodable,
    working_on_or_error,
)

# מתי התזכורת — הפענוח והבדיקה של הזמן שסוכן מוסר, ספריית התקן בלבד.
from .reminder_time import ReminderTime, local_echo, resolve_reminder_time

# המצב של תזכורת — מודול שורש טהור (``file_dates`` בלבד), ולכן מותר כאן.
from note_reminder_state import occurrence_key, seconds_until

MAX_PER_PAGE = 200
MAX_SEARCH_LIMIT = 100
MAX_COLLECTIONS_LIMIT = 500
# Fallback when the app config isn't importable (kept in sync with config.MAX_CODE_SIZE).
DEFAULT_MAX_CODE_SIZE = 100_000


# ``strict=True`` על פרמטרים מסוג ``int`` ו-``list[int]`` — **ולא** על דגלים מסוג ``bool``;
# למה לא, בהערה שמתחת ל-``StrictLines`` (#3472).
#
# נמדד מול Pydantic דרך FastMCP: ``list[int]`` **מקבל** ``[True, 5]`` וממיר
# אותו ל-``[1, 5]``, וגם ``["3", "9"]`` ו-``[3.0, 9]`` עוברים. במצב כזה
# ``lines=[True, 5]`` היה מחזיר בשקט את שורות 1‑5. אי אפשר לתפוס את זה
# בוולידציה שלנו, כי הערך שמגיע לכאן הוא כבר ``int`` אמיתי — ההמרה קורית
# בגבול, לפני שהקוד הזה רץ. לכן ההגנה חייבת לשבת בהצהרת הטיפוס.
#
# ``strict`` דוחה את שלושתם, **והסכימה שהלקוח רואה נשארת זהה**:
# ``{"anyOf": [{"items": {"type": "integer"}, "type": "array"}, {"type": "null"}]}``
# — בלי ``prefixItems``, ולכן בלי סיכון תאימות מול לקוחות.
StrictInt = Annotated[int, Field(strict=True)]
StrictLines = Annotated[list[StrictInt], Field(strict=True)]
# **ולדגל בוליאני אין צורה strict כאן — בכוונה, וזו הכרעה ולא שכחה** (#3472, WARN-002).
# ``toc`` היה ``StrictBool`` מ-#3470 ועד #3472 — הדגל היחיד בשרת שהוצהר strict — והוא
# הוחזר ל-``bool`` רגיל כמו ``outline``. שתי עובדות, שתיהן נקראו במקור ונמדדו:
#
# * **ל-``bool`` אין קריאה שגויה מקבילה ל-``lines=[True, 5]``.** שם ה-strict מונע
#   ערך שנקרא כמשהו אחר ממה שהתכוונו אליו — שורה 1 במקום ``True``. בדגל, ההמרה של
#   pydantic נותנת בדיוק את המשמעות שהלקוח התכוון אליה: ``"true"``, ``"yes"``, ``1``
#   ← ``True``; ``"false"``, ``"no"``, ``0`` ← ``False``; וכל השאר (``2``,
#   ``"maybe"``) — שגיאת ולידציה (``pydantic 2.12.3``, נמדד).
# * **``"true"`` מגיע לכלי כמחרוזת.** ``pre_parse_json`` של ה-SDK מפענח אותה ל-
#   ``True``, ו-``True`` הוא ``int``, ולכן הוא זורק את הפענוח ומשאיר את המחרוזת
#   (``mcp 1.28.1``, ``func_metadata.py``: ``isinstance(pre_parsed, str | int | float)``).
#   כלומר strict על דגל אינו מונע קריאה שגויה אלא **חוסם לקוח ששולח בוליאני כמחרוזת**
#   — וב-``toc`` זה חסם אותו בכניסה לפיצ'ר, בזמן ש-``outline=true`` אצלו עבד.
#
# מה שכן נשאר: רשת ``isinstance`` ב-:func:`file_read_request_error`, לקורא שעוקף את
# הסכימה ומגיע עם משהו שאינו ``bool``. מי שמוסיף דגל חדש — ``bool`` רגיל, והנימוק
# כאן ובמוסכמות ב-Handoff ("הערך שהכלי מקבל אינו תמיד הערך שנשלח").

# קריאה שנושאת ארגומנט ששמו אינו פרמטר של הכלי — מסורבת לפני שגוף הכלי רץ (#3484,
# ``AdminAwareFastMCP.call_tool`` ב-``server.py``). **אותה מילה שראוט ההורדה עונה**
# על פרמטר שאינו שלו (``mcp_server/downloads.py``, שמייבא אותה מכאן), עם ``allowed``
# בשניהם: סוכן שפגש אותה במקום אחד מזהה אותה בשני. ומאותה הכרעה של
# ``CONTEXT_LINES_WITHOUT_QUERY`` שלמטה: פרמטר שהתקבל ונזרק הוא שתיקה.
UNKNOWN_PARAMETER = "unknown_parameter"

# קודי השגיאה של קריאת טווח. אותם קודים בדיוק בשני הכלים.
LINE_RANGE_INVALID = "invalid_line_range"
LINE_RANGE_OUT_OF_BOUNDS = "range_out_of_bounds"

# קודי השגיאה של חיפוש בתוך קובץ (``codekeeper_get_file`` עם ``query``).
# ``QUERY_TOO_SHORT`` הוא אותו קוד שכבר מחזיר ``codekeeper_search_repo`` על
# שאילתה שאין בה די, כי זו אותה שאלה ואין סיבה לאוצר מילים שני.
QUERY_AND_LINES = "query_and_lines"
QUERY_TOO_SHORT = "query_too_short"
QUERY_INVALID = "invalid_query"

# שאילתה שפרוסה על יותר משורה אחת נדחית, ולא מוחזרת כ"אפס מופעים". הסיבה
# מבנית ולא נוחות: כל רשומה בתשובה עוגנת לשורה אחת — ``line``, ``snippet``,
# וההמשך ב-``lines=[line, line]`` — ולהתאמה שחוצה שורות אין ``line`` מוגדר.
# בלי הדחייה הזו ``query in text`` יכול להיות אמת בעוד התשובה מדווחת
# ``total: 0`` **כהצלחה**, כלומר תשובה שקרית שנראית בטוחה ואין בה שגיאה.
QUERY_MULTILINE = "query_multiline"

# ``context_lines`` ו-``max_results`` נושאים משמעות רק יחד עם ``query``.
# העברתם בלעדיו מקבלת סירוב מפורש ולא התעלמות שקטה — אותה הכרעה שמאחורי
# ``QUERY_AND_LINES``: פרמטר שהתקבל ונזרק הוא אותה שתיקה בדיוק. שני קודים
# ולא אחד, כדי שהקורא ידע איזה משני הפרמטרים נדחה.
CONTEXT_LINES_WITHOUT_QUERY = "context_lines_without_query"
MAX_RESULTS_WITHOUT_QUERY = "max_results_without_query"

# קודי השגיאה של קריאה לפי סעיף (``codekeeper_get_file`` עם ``section`` או
# ``toc``). **קוד לכל זוג מצבים ולא קוד אחד לכולם**, מאותה סיבה ש-
# ``QUERY_AND_LINES`` קיים: הקורא צריך לדעת **איזה** שניים מהפרמטרים שלו אינם
# מצטברים, ולא רק ש"משהו התנגש". ארבעת מצבי הקריאה — ``toc``, ``section``,
# ``query`` ו-``lines`` — אינם מצטברים אף אחד עם אחר.
TOC_AND_SECTION = "toc_and_section"
TOC_AND_QUERY = "toc_and_query"
TOC_AND_LINES = "toc_and_lines"
SECTION_AND_QUERY = "section_and_query"
SECTION_AND_LINES = "section_and_lines"


class ReadMode(NamedTuple):
    """מצב קריאה אחד של ``codekeeper_get_file``: שם הפרמטר, והאם הוא דגל.

    ``flag`` קובע איך יודעים שהמצב התבקש: דגל — כשערכו אמת (``toc=false`` אינו
    מצב); כל השאר — כשהפרמטר נשלח בכלל (``is not None``), גם עם ערך שיידחה.
    """

    param: str
    flag: bool


#: ארבעת מצבי הקריאה של ``codekeeper_get_file``, **בסדר שבו הם נבדקים**. זה המקור
#: היחיד לסדר (#3472, SUGG-005): ממנו נגזרים גם הזוגות שנדחים (``_EXCLUSIVE_READ_MODES``
#: למטה) וגם התווית באנליטיקס (``read_mode_properties`` ב-``mcp_server/analytics.py``,
#: שמייבא את זה). עד #3472 הסדר היה כתוב פעמיים — כאן, ושרשרת ``if`` באנליטיקס —
#: וסוכם ביניהם רק טסט; מצב חמישי שהיה נכנס לאחד מהם במקום אחר היה מתייג בשקט קריאה
#: שנדחתה במצב הלא נכון.
FILE_READ_MODES = (
    ReadMode("toc", flag=True),
    ReadMode("section", flag=False),
    ReadMode("query", flag=False),
    ReadMode("lines", flag=False),
)

#: הקוד של כל זוג מצבים שאינם מצטברים. **הטבלה אינה קובעת סדר** — הסדר נגזר מ-
#: :data:`FILE_READ_MODES` — אלא רק איזה קוד שייך לאיזה זוג, כדי שהקודים יישארו
#: קבועים שאפשר לחפש ב-``grep`` ולא מחרוזות שנבנות בזמן ריצה.
_PAIR_CODES = {
    ("toc", "section"): TOC_AND_SECTION,
    ("toc", "query"): TOC_AND_QUERY,
    ("toc", "lines"): TOC_AND_LINES,
    ("section", "query"): SECTION_AND_QUERY,
    ("section", "lines"): SECTION_AND_LINES,
    ("query", "lines"): QUERY_AND_LINES,
}

#: כל זוג מצבים שאינם מצטברים, **בסדר שבו הם נבדקים** — בקשה שנוקבת בשלושה
#: מצבים מקבלת את הזוג הראשון כאן שתואם, ותמיד אותו אחד. הזוגות הם כל הצירופים של
#: :data:`FILE_READ_MODES` בסדר שלו (``itertools.combinations`` שומר אותו), ולכן
#: הזוג שבקשה מקבלת נפתח במצב שקודם בסדר — אותו מצב שהאנליטיקס רואה ראשון.
#: ``QUERY_AND_LINES`` אחרון, וזה לא משנה דבר לבקשה שנוקבת רק בשניהם: היא מקבלת
#: אותו כמו קודם. **מצב חדש בלי קוד בטבלה נופל בייבוא** (``KeyError``), ולא בבקשה.
_EXCLUSIVE_READ_MODES = tuple(
    (first.param, second.param, _PAIR_CODES[(first.param, second.param)])
    for first, second in itertools.combinations(FILE_READ_MODES, 2)
)

# ``max_chars`` ו-``offset`` מעמדים **סעיף**, ובלי ``section`` אין מה לעמד — אותה
# הכרעה בדיוק כמו ``CONTEXT_LINES_WITHOUT_QUERY``: פרמטר שהתקבל ונזרק הוא
# התעלמות שקטה. שני קודים ולא אחד, כדי שהקורא ידע איזה מהשניים נדחה.
MAX_CHARS_WITHOUT_SECTION = "max_chars_without_section"
OFFSET_WITHOUT_SECTION = "offset_without_section"
# ``max_depth`` מגביל **מפה**, ובכלי הזה מפה יש רק במצב ``toc`` — או בתוך תשובת
# ``section_not_found`` של ``section``. בלי שניהם הוא פרמטר שהיה נזרק, ולכן סירוב
# ולא התעלמות — אותה הכרעה כמו ``MAX_CHARS_WITHOUT_SECTION``.
MAX_DEPTH_WITHOUT_TOC = "max_depth_without_toc"

# ``section`` שאינו מחרוזת — רשת מאחורי הסכימה, כמו ``QUERY_INVALID``. ו-``section``
# ריק או רווחים בלבד **אינו** "בלי ``section``": ב-``codekeeper_docs_get_section``
# הוא מחזיר את מפת הכותרות, אבל כאן המפה היא מצב נפרד (``toc=true``), וקריאה
# שביקשה סעיף ולא נקבה באף כותרת מקבלת סירוב שמפנה אליה — לא מפה בשקט.
SECTION_INVALID = "invalid_section"
SECTION_EMPTY = "empty_section"
# ``toc`` שאינו ``bool`` — רשת לקורא שאינו עובר בסכימה. דרך הסכימה ``toc`` הוא ``bool``
# רגיל, שממיר ``"true"``/``"false"`` כמו כל דגל אחר (ראו ההערה מעל ``StrictInt``);
# מי שעוקף אותה ומגיע עם מחרוזת נדחה כאן, ולא נקרא כמצב המפה.
TOC_INVALID = "invalid_toc"

# הסירובים שקורים **אחרי** קריאת הקובץ, כשהבקשה עצמה תקינה: הקובץ אינו Markdown,
# או שהוא גדול מכדי לפרסר אותו. ``too_large_for_sections`` ולא ``too_large`` של
# מראת הריפואים: שם ``status`` הוא הצלחה בלי תוכן, וכאן זה סירוב של המצב בלבד —
# הקובץ עצמו קריא, בקריאה מלאה או ב-``lines``.
NOT_MARKDOWN = "not_markdown"
TOO_LARGE_FOR_SECTIONS = "too_large_for_sections"

#: ההפניה שכל סירוב של מצב הסעיפים נושא כשהקובץ עצמו קריא — ``not_markdown``,
#: ``too_large_for_sections`` וסירובי הפרסר. **בקובץ שמור אין ריפו לתקן בו**:
#: ``inconsistent_line_endings`` ב-``codekeeper_docs_get_section`` מפנה בפועל
#: לתיקון הקובץ, וכאן מה שהקורא יכול לעשות מיד הוא לקרוא בדרך אחרת.
SECTIONS_UNAVAILABLE_HINT = 'read this file with lines=[start, end] or query="..." instead'

#: הפניה לסירובי צורת הבקשה, רק היכן שיש לקורא צעד ברור אחד.
_REQUEST_ERROR_HINTS = {
    SECTION_EMPTY: "pass toc=true for the heading map, then one of its titles as section",
}

# התקרות של חיפוש בתוך קובץ. **אותם מספרים בדיוק** כמו ב-
# ``repo_handlers.SEARCH_RESULTS_DEFAULT`` / ``SEARCH_RESULTS_MAX`` /
# ``CONTEXT_LINES_MAX``, כי ``query`` מחזיר את צורת התשובה של
# ``codekeeper_search_repo`` — ושתי תקרות שונות לאותה צורת תשובה הן בדיוק הסוג
# של הפער שמייצר באגים.
#
# **משוכפלים כאן ולא מיובאים, וזו הגבלה אמיתית ולא העדפה:** ``repo_handlers``
# מייבא ``_clamp`` מהמודול הזה, וייבוא הפוך היה מעגלי. אותה מוסכמה שכבר קיימת
# בין ``analytics.py`` ל-``server.py``. **תקציב הבתים כבר אינו ביניהם:** עד #3474
# הוא היה עותק רביעי כאן (``QUERY_OUTPUT_BYTE_BUDGET``), ועכשיו שני החיפושים
# מייבאים אותו מ-``answer_size``, המודול שאין לו תלויות פנימיות.
#
# **ומה שסוגר את הפער הוא אכיפה, לא זיכרון:**
# ``tests/test_mcp_file_query.py`` משווה את שני העותקים **וגם** מעגן כל אחד
# למספר ליטרלי שכתוב בטסט. שוויון לבדו אינו מספיק — הוא נשאר ירוק גם אם שני
# העותקים ישונו יחד לערך שגוי, כלומר אוכף עקביות ולא נכונות.
QUERY_RESULTS_DEFAULT = 50
QUERY_RESULTS_MAX = 100
QUERY_CONTEXT_LINES_MAX = 10
#: ``truncation_reason`` של תשובת ``query`` שנחתכה בתקרת המופעים שביקשו — אותה מילה
#: של ``codekeeper_search_repo``. הסיבה השנייה היא ``byte_budget``
#: (``answer_size.BYTE_BUDGET_REASON``), כשתקציב הבתים עצר לפני התקרה.
MAX_RESULTS_REASON = "max_results"

# תקרת הטקסט של רשומה אחת — **בבתים, ולא בתווים**.
#
# ``codekeeper_search_repo`` חותך ``[:500]`` תווים (``git_mirror_service``),
# והמספר 500 נלקח משם. מה שהוחלף היא **היחידה**: תו עברי הוא שני בתים ותו CJK
# שלושה, ולכן חסם בתווים אינו אומר דבר על גודל התשובה בפועל — נמדד בפרויקט
# הזה שעמוד שנחסם ב-200 תווים לרשומה הגיע ל-323,000 בתים מול תקציב של 256,000.
# החיתוך עצמו נעשה על גבול תו ולעולם לא באמצע אחד; ראו :func:`clip_to_bytes`.
QUERY_SNIPPET_MAX_BYTES = 500


def normalize_line_range(lines: Any) -> tuple[int, int] | str:
    """מאמת ``lines=[start, end]`` ומחזיר ``(start, end)`` או קוד שגיאה.

    **הפונקציה הזו היא המקור היחיד לסמנטיקה של הטווח**, ושני הכלים
    (``codekeeper_get_file`` ו-``codekeeper_get_repo_file``) קוראים לה — כדי
    שלא תיווצר אסימטריה ביניהם. אימות האורך נעשה כאן ולא בהצהרת הטיפוס, כי
    ``strict`` אינו אוכף אורך (נמדד: ``[3, 9, 12]`` עובר).

    1-indexed וכולל את שני הקצוות. ``end`` שחורג מסוף הקובץ מקוצץ על ידי
    הקורא, אחרי שהוא יודע כמה שורות יש בפועל.
    """
    if not isinstance(lines, (list, tuple)) or len(lines) != 2:
        return LINE_RANGE_INVALID
    start, end = lines
    # ``bool`` הוא תת-מחלקה של ``int``; ההגנה האמיתית היא ב-``StrictLines``,
    # וזו רשת נוספת לקוראים שאינם עוברים דרך הסכימה.
    if isinstance(start, bool) or isinstance(end, bool):
        return LINE_RANGE_INVALID
    if not isinstance(start, int) or not isinstance(end, int):
        return LINE_RANGE_INVALID
    if start <= 0 or end <= 0 or start > end:
        return LINE_RANGE_INVALID
    return (start, end)


def count_lines(text: str) -> int:
    """ספירת השורות שכל שדות ה-``lines`` בתשובות ה-MCP מדווחים לפיה.

    ``split("\n")`` ולא ``splitlines()``, כדי שהמספר יתאים לשדות שכבר
    יושבים לצידו באותה תשובה: ``file.lines`` נספר ב-
    ``content.count("\n") + 1`` (``services/git_mirror_service.py``), ו-
    ``file.lines_count`` של קובץ שמור נספר ב-``len(content.split("\n"))``
    (``database/models.py``, ``database/repository.py``). שתי הצורות זהות
    לחלוטין — נמדד על כל מקרי הקצה, כולל מחרוזת ריקה ושורות ריקות רצופות.

    ``splitlines()`` היה נותן מספר קטן ב-1 לכל קובץ שנגמר בשורה ריקה, כלומר
    כמעט כל קובץ קוד, ואז אותה תשובה הייתה נושאת שני מספרים סותרים.

    **החיתוך חייב להשתמש באותה חלוקה** (ראו :func:`apply_line_range`):
    ספירה לפי ``split`` עם חיתוך לפי ``splitlines`` הייתה מדווחת על שורה
    אחרונה שקיימת ואז מסרבת להחזיר אותה.

    קובץ ריק הוא ``0`` ולא ``1``, גם זה כדי להתיישר: ``git_mirror_service``
    מגן ב-``if content else 0``, ו-``database/repository.py`` באותה צורה.
    """
    return len(text.split("\n")) if text else 0


def apply_line_range(text: str, start: int, end: int) -> dict[str, Any] | str:
    """חותך ``text`` לטווח ומחזיר את הקטע יחד עם בלוק ה-``range``.

    מחזיר קוד שגיאה כש-``start`` מעבר לסוף הקובץ — שם קיצוץ היה מחזיר קטע
    ריק שנראה כמו תשובה תקינה. ``end`` שחורג כן מקוצץ, ומסומן ב-``truncated``.

    החלוקה זהה לזו של :func:`count_lines`, כדי ש-``total_lines`` ומספר
    המשבצות שאפשר לבקש יהיו אותו מספר.
    """
    all_lines = text.split("\n") if text else []
    total = len(all_lines)
    if start > total:
        return LINE_RANGE_OUT_OF_BOUNDS
    clipped_end = min(end, total)
    return {
        "text": "\n".join(all_lines[start - 1 : clipped_end]),
        "range": {
            "start": start,
            "end": clipped_end,
            "total_lines": total,
            "truncated": clipped_end < end,
        },
    }


def clip_to_bytes(text: str, max_bytes: int) -> str:
    """חותך ``text`` לכל היותר ``max_bytes`` בתים ב-UTF-8, **על גבול תו**.

    ``text.encode("utf-8")[:n]`` לבדו מחזיר רצף בתים פגום כשהגבול נוחת באמצע
    תו רב-בייטי — והוא אינו זורק שם, אלא אצל הצרכן שמנסה לפענח אותו, רחוק
    מהמקום שגרם לזה. הפענוח כאן מיידי, ולכן מה שיוצא הוא תמיד מחרוזת תקינה.

    ``errors="ignore"`` מפיל **רק** את הסיומת החתוכה ולא יותר: הקלט הוא ``str``
    ולכן ה-UTF-8 שנוצר ממנו תקין לכל אורכו, והחלק הלא-תקין היחיד שיכול להיווצר
    מחיתוך הוא רצף חלקי בזנב.
    """
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode("utf-8", errors="ignore")


def file_query_error(query: Any) -> str | None:
    """מחזיר את **קוד השגיאה** של ``query``, או ``None`` כשהיא שמישה.

    הכיוון הזה נאמר במפורש כי הוא הפוך לאינטואיציה: ערך אמיתי פירושו סירוב,
    ו-``None`` פירושו שהכול תקין. הקורא כותב ``if err:`` ולא ``if not err:``.

    ``isinstance`` ולא הסתמכות על הסכימה: מול ``pydantic 2.12.3`` הטיפוס
    ``str | None`` אכן דוחה ``int``/``float``/``bool``/``list``/``dict``
    (נמדד), אבל זו רשת נוספת לקוראים שאינם עוברים דרך הסכימה — בדיוק כמו
    הבדיקה המקבילה ב-:func:`normalize_line_range`.

    **מחרוזת ריקה או רווחים בלבד נדחות, ולא נקראות כ"בלי פרמטר".** ``query``
    ריק מתאים לכל מיקום בקובץ ואינו מבקש דבר; קריאתו כהיעדר הייתה מחזירה את
    הקובץ המלא לקורא שביקש מופעים — כלומר תשובה תקינה שאין בה שום סימן שמה
    שביקש לא קרה.

    **מה שנבדק הוא ``strip()``, ומה שמחפשים הוא המקור.** ‏``query`` אינו מקוצץ
    לפני החיפוש: חיפוש של הזחה (``"    return"``) הוא שימוש אמיתי, וקיצוץ היה
    משנה בשקט את מה שהקורא ביקש. זו סטייה מכוונת מ-``codekeeper_search_repo``,
    שכן מקצץ.

    **שאילתה רב-שורתית נדחית כ-**\\ ``query_multiline``. ההתאמה ב-
    :func:`scan_file_query` נעשית שורה אחר שורה, ולכן מחרוזת שיש בה
    ``\\n`` אינה יכולה להתאים לעולם — ואפס מופעים הוא **הצלחה** מוצהרת.
    צירוף שתי ההחלטות האלה מייצר "לא נמצא" על ביטוי שכן נמצא בקובץ, וזה
    בדיוק מה שסוכן מייצר כשהוא מדביק קטע מקובץ שקרא לפני רגע. נבחרה דחייה
    ולא תמיכה, כי צורת התשובה עצמה עוגנת-שורה.
    """
    if not isinstance(query, str):
        return QUERY_INVALID
    if not query.strip():
        return QUERY_TOO_SHORT
    if "\n" in query:
        return QUERY_MULTILINE
    return None


def file_section_error(section: Any) -> str | None:
    """קוד השגיאה של ``section`` עצמו, או ``None`` כשהוא שמיש.

    אותו כיוון כמו :func:`file_query_error`, ומאותה סיבה ``isinstance`` ולא
    הסתמכות על הסכימה — רשת לקורא שאינו עובר דרכה. ו-``section`` ריק או רווחים
    בלבד נדחה, ולא נקרא כ"בלי ``section``": ראו ``SECTION_EMPTY``.

    **מה שאינו כאן: תקרת האורך.** היא נבדקת בפונקציה המשותפת שעונה על הסעיף
    (``mcp_server/docs_handlers.py``), כדי ש-``codekeeper_docs_get_section``,
    ``codekeeper_read_batch`` וכלי הקבצים יקבלו אותה ממקום אחד.

    **ולכן "ריק" נבדק רק עד התקרה — קודם אורך, אחר כך תוכן** (#3472, SUGG-001). זה
    הכלל המתועד של הבדיקה המשותפת ("המבחן הוא האורך, לא התוכן"), וב-
    ``codekeeper_docs_get_section`` ``section`` של רווחים ארוך מהתקרה הוא
    ``section_too_long``. עד #3472 הבדיקה כאן קדמה לה, ואותו קלט קיבל כאן
    ``empty_section`` — שני כלים שחולקים את אותה פונקציית מענה, ושתי שגיאות לאותו
    קלט. עכשיו רווחים שארוכים מהתקרה עוברים הלאה, ונדחים שם, כמו כל ``section``
    ארוך: ``section_too_long``, עם המטא-דאטה של הקובץ. רווחים קצרים — ``empty_section``
    כמו קודם, וזה ההבדל המכוון מכלי התיעוד (שם הם מפת הכותרות).

    ``MAX_SECTION_CHARS`` מיובא **בתוך הפונקציה**: ``docs_handlers`` מייבא את ``_clamp``
    מהמודול הזה, וייבוא ברמת המודול היה מעגלי. עותק שני של התקרה כאן — הדרך שבה
    הפתרון בקבועי ``QUERY_*`` — היה עוד מספר שצריך לזכור לסנכרן; התקרה נחוצה כאן רק
    בזמן ריצה, ורק על ``section`` של רווחים, ולכן ייבוא בזמן הקריאה פוטר מהעותק.
    """
    if not isinstance(section, str):
        return SECTION_INVALID
    if not section.strip():
        from .docs_handlers import MAX_SECTION_CHARS

        if len(section) <= MAX_SECTION_CHARS:
            return SECTION_EMPTY
    return None


def file_read_request_error(
    *,
    query: Any,
    lines: Any,
    context_lines: Any,
    max_results: Any,
    section: Any = None,
    toc: Any = False,
    max_chars: Any = None,
    offset: Any = None,
    max_depth: Any = None,
) -> str | None:
    """קוד השגיאה של **צורת הבקשה** של ``codekeeper_get_file``, או ``None`` אם היא תקינה.

    כל הסירובים של צורת הבקשה — ``query``, ``lines``, ``section`` ו-``toc`` —
    במקום אחד, כדי שיהיה להם בעל בית יחיד ולא שני עותקים שיכולים להיפרד.
    שתי השכבות קוראות לה: ``get_file`` כאן, ו-:meth:`ProductionBackend.get_file`
    בראש המתודה — כך שגם קורא שאינו עובר דרך שכבת ה-handlers מקבל סירוב ולא
    התעלמות שקטה מאחד הפרמטרים. (עד PR ג של "קריאה לפי סעיף" היא נקראה
    ``file_query_request_error``, כשהיא כיסתה רק את משפחת ``query``.)

    **הבדיקה הזו קודמת לשאלה איזה קובץ התבקש**, ובכוונה. בקשה פגומה פגומה
    בלי קשר לקובץ שהיא נוקבת בו, וקריאה בלי ``file_name`` ובלי ``file_id``
    מחזירה ``{"found": false}`` — תשובה על **קובץ**. מי שגם שכח לנקוב בקובץ
    וגם העביר ``query`` יחד עם ``lines`` היה מקבל "הקובץ אינו קיים" על קריאה
    שלא נקבה בשום קובץ, והולך לחפש קובץ במקום לתקן את הקריאה.

    **הסדר, והוא אינו שרירותי:** זוגות מצבים שאינם מצטברים
    (``_EXCLUSIVE_READ_MODES``), ואחריהם פרמטרים שבאו בלי המצב שלהם, ורק בסוף
    הערך של כל מצב. זה הסדר שהיה כאן למשפחת ``query`` לפני שהמצבים האחרים
    נוספו — ``query`` ריק יחד עם ``lines`` הוא ``query_and_lines`` ולא
    ``query_too_short`` — ולכן אף בקשה שנשלחה לפני התוספת אינה מקבלת תשובה
    אחרת. ``toc`` שאינו ``bool`` נדחה לפני כולם, כי בלעדיו אין איך לדעת אם
    המצב התבקש.

    **מה שאינו כאן:** אימות ``lines`` לבדו. ``range_out_of_bounds`` נגזר
    מאורך הקובץ, כלומר דורש את המסמך, ופיצול אימות הטווח לשתי נקודות היה
    גרוע משאיפתו למקום אחד. הוא נשאר ב-:func:`apply_line_range`. וגם מה
    שנגזר מהקובץ עצמו — ``not_markdown``, ``too_large_for_sections`` וסירובי
    הפרסר — נבדק ב-backend אחרי הקריאה.
    """
    if not isinstance(toc, bool):
        return TOC_INVALID
    # "התבקש" נגזר מ-``FILE_READ_MODES``, כמו הזוגות: דגל — כשהוא אמת, כל השאר — כשנשלח.
    # מצב שיתווסף שם בלי ערך כאן נופל ב-``KeyError`` בכל קריאה, ולא נבלע.
    sent = {"toc": toc, "section": section, "query": query, "lines": lines}
    requested = {
        mode.param: (sent[mode.param] is True) if mode.flag else (sent[mode.param] is not None)
        for mode in FILE_READ_MODES
    }
    for first, second, code in _EXCLUSIVE_READ_MODES:
        if requested[first] and requested[second]:
            return code

    if query is None:
        # ``context_lines`` ו-``max_results`` מתארים **איך להציג מופעים**,
        # ובלי ``query`` אין מופעים. ``None`` פירושו "לא נשלח": ההצמדה
        # ב-:func:`get_file` מדלגת עליו במכוון כדי שההבחנה תשרוד עד לכאן.
        if context_lines is not None:
            return CONTEXT_LINES_WITHOUT_QUERY
        if max_results is not None:
            return MAX_RESULTS_WITHOUT_QUERY
    if section is None:
        # אותו היגיון בדיוק ל-``max_chars`` ול-``offset``: הם מעמדים סעיף.
        if max_chars is not None:
            return MAX_CHARS_WITHOUT_SECTION
        if offset is not None:
            return OFFSET_WITHOUT_SECTION
        # **אחרי שני אלה, ולכן אף בקשה שאינה נושאת ``max_depth`` אינה מקבלת תשובה
        # אחרת.** ``toc`` כבר ``bool`` כאן (נבדק בראש הפונקציה).
        if max_depth is not None and not toc:
            return MAX_DEPTH_WITHOUT_TOC

    if query is not None:
        return file_query_error(query)
    if section is not None:
        return file_section_error(section)
    return None


def file_read_refusal(code: str) -> dict[str, Any]:
    """תשובת הסירוב על קוד שהחזירה :func:`file_read_request_error` — אותה צורה בשתי השכבות.

    ``{"ok": False, "error": code}``, ועם ``hint`` רק כשיש לקורא צעד ברור אחד
    (``_REQUEST_ERROR_HINTS``). פונקציה אחת ולא שני מילונים שנבנים ביד, כדי
    שההפניה לא תופיע בשכבה אחת ותיעדר בשנייה.
    """
    refusal: dict[str, Any] = {"ok": False, "error": code}
    hint = _REQUEST_ERROR_HINTS.get(code)
    if hint:
        refusal["hint"] = hint
    return refusal


def scan_file_query(
    text: str,
    query: str,
    *,
    max_results: int,
    context_lines: int,
    byte_budget: int,
) -> dict[str, Any]:
    """מוצא את השורות שבהן ``query`` מופיע, בצורת התשובה של ``search_repo``.

    מחזיר ``{"count", "total", "results", "truncated"}`` — אותם שמות שדות, ולכל
    פגיעה ``line`` ו-``snippet``, ועם ``context_lines`` גם ``context_before``
    ו-``context_after``. ``total`` הוא כל המופעים בקובץ ו-``count`` הוא כמה
    מהם הוחזרו בפועל — אותה משמעות בדיוק כמו שם. כש-``truncated`` דלוק מצטרף
    ``truncation_reason``: :data:`MAX_RESULTS_REASON` כשהתקרה שביקשו עצרה, ו-
    ``byte_budget`` כשהתקציב עצר לפניה — אותו כלל של החיפוש בריפו.

    **``byte_budget`` הוא המקום לרשומות בלבד**, כפי שהן יושבות ברשימה בראש
    התשובה (``list_item_cost``). את המעטפת — הקובץ, השאילתה, המונים והדגלים —
    הקורא בונה ומודד, ומוריד מהתקציב לפני שהוא קורא לכאן
    (``backend._apply_query_to_file``). עד #3474 נמדדו כאן רשומות דחוסות מול
    התקציב כולו, והתשובה שנשלחה עברה אותו.

    **ומה שאינו זהה, כדי שלא יוסק מהשורה שמעל:** כאן ``total`` קיים תמיד,
    כי סריקת קובץ בודד מסתיימת תמיד. ב-``codekeeper_search_repo`` הסריקה
    היא על ריפו שלם, ולכן יש לה תקרת ספירה ו-timeout — וכשהספירה נקטעת
    חוזר שם ``total_at_least`` במקום ``total``, עם סיבה משלה. ``total_at_least``
    אינו קיים כאן, ואין לו מה לתאר. חסר כאן גם ``path``, כי מדובר בקובץ אחד.

    **הנחת כניסה:** ``query`` עבר את :func:`file_query_error`. השער יושב בקורא,
    לפני הקריאה למסד, כדי ששאילתה פסולה לא תשלם קריאת מסמך שלם.

    **סריקת מחרוזת, לא רג'קס ולא stemming.** כאן תו מיוחד הוא תו, ותו לא —
    וזה גם החוזה של ``codekeeper_search_repo``, שמתאים מילולית כברירת מחדל
    ועובר ל-``-E`` רק כש-``regex=true`` נמסר במפורש. מה שנשאר שונה הוא
    ``codekeeper_search_code``, שהוא ``$text`` של מונגו ומתאים למילים שלמות.

    **ההתאמה אינה רגישה לרישיות**, כמו ב-``codekeeper_search_repo`` שמריץ
    ``git grep -i``. ‏``casefold`` ולא ``lower``, אותה בחירה כמו ``symbol=``
    באאוטליין. ‏``casefold`` יכול לשנות אורך (``ß`` ← ``ss``), וזה לא משנה
    כאן: מה שנבדק הוא הכלה בשורה, ואין שימוש במיקום שהוא מחזיר.

    **הפיצול לשורות זהה ל-**\\ :func:`count_lines` **ול-**\\
    :func:`apply_line_range` — ``split("\\n")``. זה מה שמבטיח שכל ``line``
    שחוזר מכאן הוא שורה שאפשר באמת לבקש ב-``lines=[line, line]``; פיצול אחר
    היה מייצר מפה שמצביעה לשומקום.
    """
    lines = text.split("\n") if text else []
    needle = query.casefold()
    hits = [i for i, line in enumerate(lines) if needle in line.casefold()]
    total = len(hits)

    results: list[dict[str, Any]] = []
    used = 0
    stopped_by_budget = False
    # חריגה מתקרת המופעים היא התנהגות מוצהרת ולא חיתוך שקט: ``truncated``
    # נדלק לפני הלולאה, כי הוא נגזר מ-``total`` ולא ממה שהספיק להיכנס.
    truncated = total > max_results
    for idx in hits[:max_results]:
        row: dict[str, Any] = {
            "line": idx + 1,
            "snippet": _snippet(lines[idx]),
        }
        # שני המפתחות מתווספים אך ורק כשביקשו הקשר, בדיוק כמו ב-
        # ``repo_backend.search`` — תשובה בלי ``context_lines`` נושאת את אותם
        # מפתחות בשני הכלים.
        if context_lines > 0:
            row["context_before"] = [_snippet(x) for x in lines[max(0, idx - context_lines) : idx]]
            row["context_after"] = [_snippet(x) for x in lines[idx + 1 : idx + 1 + context_lines]]
        # נמדד כפי שהרשומה יושבת בתשובה שנשלחת — ``list_item_cost``, עם ההזחה
        # והפסיק שלפניה — ולא ב-``json.dumps`` הדחוס. המדידה הדחוסה החטיאה את
        # ההזחה של כל שורה פנימית ברשומה, ותשובה שנמדדה בתוך התקציב יצאה
        # גדולה ממנו (#3474).
        used += list_item_cost(row)
        if used > byte_budget:
            truncated = True
            stopped_by_budget = True
            break
        results.append(row)

    answer: dict[str, Any] = {
        "count": len(results),
        "total": total,
        "results": results,
        "truncated": truncated,
    }
    # הסיבה רק כשמשהו באמת נחתך, ותמיד כשכן — אותו כלל של ``codekeeper_search_repo``.
    if truncated:
        answer["truncation_reason"] = (
            BYTE_BUDGET_REASON if stopped_by_budget else MAX_RESULTS_REASON
        )
    return answer


def _snippet(line: str) -> str:
    """שורה אחת כפי שהיא נכנסת לתשובה: מקוצצת ברווחים, ואז חסומה בבתים.

    ``strip()`` הוא מה ש-``codekeeper_search_repo`` עושה לכל שורה שהוא מחזיר
    (``git_mirror_service``), והטקסט המלא של השורה זמין ממילא ב-``lines=``.
    """
    return clip_to_bytes(line.strip(), QUERY_SNIPPET_MAX_BYTES)


def _clamp(value: Any, lo: int, hi: int, default: int) -> int:
    try:
        ivalue = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, ivalue))


def list_files(backend: Any, user_id: int, *, page: int = 1, per_page: int = 50) -> dict[str, Any]:
    return backend.list_files(
        user_id,
        page=_clamp(page, 1, 10**9, 1),
        per_page=_clamp(per_page, 1, MAX_PER_PAGE, 50),
    )


def search_code(
    backend: Any, user_id: int, *, query: str, language: str | None = None, limit: int = 20
) -> list[dict[str, Any]]:
    query = (query or "").strip()
    if not query:
        return []
    return backend.search_code(
        user_id,
        query=query,
        language=(language or None),
        limit=_clamp(limit, 1, MAX_SEARCH_LIMIT, 20),
    )


def get_file(
    backend: Any,
    user_id: int,
    *,
    file_name: str | None = None,
    file_id: str | None = None,
    version: int | None = None,
    lines: Any = None,
    query: Any = None,
    context_lines: Any = None,
    max_results: Any = None,
    section: Any = None,
    toc: Any = False,
    max_chars: Any = None,
    offset: Any = None,
    max_depth: Any = None,
) -> dict[str, Any] | None:
    # **צורת הבקשה נבדקת לפני השאלה איזה קובץ התבקש.** ראו
    # :func:`file_read_request_error` — שם גם הנימוק, וגם מה שאינו שם.
    # אותה פונקציה בדיוק נקראת שוב בראש ``ProductionBackend.get_file``,
    # כדי שקורא שאינו עובר דרך כאן יקבל את אותו סירוב; היא טהורה, ולכן
    # הקריאה הכפולה עולה השוואה אחת ולא נגיעה במסד.
    request_error = file_read_request_error(
        query=query,
        lines=lines,
        context_lines=context_lines,
        max_results=max_results,
        section=section,
        toc=toc,
        max_chars=max_chars,
        offset=offset,
        max_depth=max_depth,
    )
    if request_error:
        return file_read_refusal(request_error)
    if not file_name and not file_id:
        return None
    # ההצמדה יושבת כאן ולא ב-backend, כמו כל שאר ההצמדות בשכבה הזו: ערך מחוץ
    # לטווח נצמד ואינו מכשיל את הקריאה.
    #
    # **``None`` עובר כמות שהוא ואינו נצמד ל-0 או ל-50.** זה מה שמבדיל "לא
    # נשלח" מ"נשלח בדיוק הערך הזה", והסירוב ב-backend על ``context_lines``
    # או ``max_results`` בלי ``query`` נשען על ההבחנה הזו. הצמדה של ערך חסר
    # לברירת מחדל הייתה מוחקת אותה כאן, שורה אחת לפני מי שצריך אותה.
    return backend.get_file(
        user_id,
        file_name=file_name,
        file_id=file_id,
        version=version,
        lines=lines,
        query=query,
        context_lines=(
            None if context_lines is None else _clamp(context_lines, 0, QUERY_CONTEXT_LINES_MAX, 0)
        ),
        max_results=(
            None
            if max_results is None
            else _clamp(max_results, 1, QUERY_RESULTS_MAX, QUERY_RESULTS_DEFAULT)
        ),
        # ``max_chars`` ו-``offset`` עוברים **כמות שהם**, ובלי הצמדה כאן. הם נצמדים
        # בפונקציה שעונה על הסעיף — ``docs_handlers.answer_section``, אותה אחת ש-
        # ``codekeeper_docs_get_section`` עובר בה — והצמדה שנייה כאן הייתה עותק של
        # אותם גבולות. ``None`` נשמר מאותה סיבה כמו ``context_lines``. וכך גם
        # ``max_depth`` (``docs_handlers._depth_limit``).
        section=section,
        toc=toc,
        max_chars=max_chars,
        offset=offset,
        max_depth=max_depth,
    )


def list_versions(backend: Any, user_id: int, *, file_name: str) -> list[dict[str, Any]]:
    if not file_name:
        return []
    return backend.list_versions(user_id, file_name=file_name)


def list_collections(backend: Any, user_id: int, *, limit: int = 100) -> dict[str, Any]:
    return backend.list_collections(user_id, limit=_clamp(limit, 1, MAX_COLLECTIONS_LIMIT, 100))


def get_collection(backend: Any, user_id: int, *, collection_id: str) -> dict[str, Any]:
    if not collection_id:
        return {"ok": False, "error": "missing_collection_id"}
    return backend.get_collection(user_id, collection_id=collection_id)


def get_collection_items(
    backend: Any,
    user_id: int,
    *,
    collection_id: str,
    page: int = 1,
    per_page: int = 50,
    folder: str | None = None,
) -> dict[str, Any]:
    if not collection_id:
        return {"ok": False, "error": "missing_collection_id"}
    return backend.get_collection_items(
        user_id,
        collection_id=collection_id,
        page=_clamp(page, 1, 10**9, 1),
        per_page=_clamp(per_page, 1, MAX_PER_PAGE, 50),
        folder=folder,
    )


def max_code_size() -> int:
    """The app's per-file size gate (characters, not bytes), with a safe fallback.

    Public, because ``mcp_server/app.py`` derives the request-body cap from it
    (``limits.request_bytes_for``): one lookup of ``MAX_CODE_SIZE`` serves both
    gates, so the two cannot drift apart.
    """
    try:
        from config import config as _cfg

        return int(getattr(_cfg, "MAX_CODE_SIZE", DEFAULT_MAX_CODE_SIZE))
    except Exception:
        return DEFAULT_MAX_CODE_SIZE


#: מה שנאמר על טקסט שאי אפשר לקודד כ-UTF-8 — משפט אחד, לסירוב על הטקסט שנשמר
#: (:func:`_not_utf8_text`) ולסירוב על זוג (``invalid_edit`` ב-:func:`multi_edit_file`).
#: ה-escape נכתב במילים: escape שכתוב כ-escape בתוך hint עלול להגיע לסוכן כתו.
_LONE_SURROGATE = (
    "a lone surrogate: half of a surrogate pair, which UTF-8 cannot encode and the store "
    "cannot keep. A JSON escape made of a backslash, u and a value from D800 to DFFF "
    "produces one when its other half is missing"
)


def _not_utf8_text(text: str) -> dict[str, Any] | None:
    """הסירוב על טקסט של קובץ שאי אפשר לקודד כ-UTF-8 — או ``None``. לפני השער, ולפני כל כתיבה.

    **מה זה סוגר.** מחרוזת של פייתון יכולה לשאת surrogate בודד — כך מפוענח escape של
    חצי זוג ב-JSON, בתעבורה או בקובץ זוגות שהועלה — ו-UTF-8 אינו יכול לקודד אותו. המסד
    לא ישמור טקסט כזה: מקודד ה-BSON של pymongo זורק ``UnicodeEncodeError`` עוד לפני
    שמשהו נשלח (נמדד על ``pymongo 4.15.3``, ב-``bson.encode`` וב-``pymongo.message._op_msg``),
    ``save_code_snippet_returning_id`` תופס ומחזיר ``None``, והכלי עונה ``save_failed``.
    כלומר בלי הבדיקה כאן הסירוב מגיע מאוחר ובלי סיבה — **אחרי** שהשער כבר שרף העלאה
    (``upload_consumed``), עם אירוע ברמת error על קלט של לקוח, ועם hint שאומר להעלות שוב
    את אותו קובץ. כאן הוא מגיע לפני השער, אומר למה, וההעלאה נשארת.

    **אותה מילה של הראוט** (``invalid_utf8`` ב-``mcp_server/uploads.py``): שם בתים שאינם
    UTF-8, כאן טקסט ש-UTF-8 אינו יכול לשאת — אותו מצב משני הכיוונים.

    **הכלל עצמו כתוב פעם אחת**, ב-``note_threads.utf8_encodable``, שגוף של תגובה על פתק
    כבר נבדק בו. גוף של פתק, תיאור ושם קובץ אינם נבדקים בו עדיין — זה לא נסגר כאן.

    **הדמה של הטסטים אינה מסרבת כמו BSON**, ולכן בלי הבדיקה הטסטים ראו כשל אחר מזה של
    הייצור: גרסה שנכתבה, ואז ``UnicodeEncodeError`` בחישוב ה-hash של הקריאה החוזרת.
    ``tests/test_mcp_uploads.py`` מקבע גם מה BSON עושה, כדי שהטענה הזו לא תישען על זיכרון.
    """
    if utf8_encodable(text):
        return None
    return {
        "ok": False,
        "error": "invalid_utf8",
        "hint": f"the text to save holds {_LONE_SURROGATE}. Nothing was written.",
    }


# ---------------------------------------------------------------------------
# ``upload_id`` — תוכן שעלה ב-``PUT /api/agent/upload`` (``mcp_server/uploads.py``)
# במקום לעבור inline דרך המודל.
#
# **הסדר בגוף הכלי:** שם הקובץ ← בדיוק אחד מהשניים (התוכן או ``upload_id``) ←
# צורת המזהה ← **שליפה ובדיקת שלמות**, שאינן צורכות (העלאה משובשת מושלכת כאן,
# ונענית ``upload_corrupted``) ← המסלול הקיים כמו שהוא על הטקסט (תוכן ריק, התקרה,
# זיהוי שפה, ``file_exists``) ← **מחיקה, והיא השער** ← ורק אז השמירה.
#
# **המחיקה היא השער לחד-פעמיות.** ``delete_one`` אטומי, ולכן משתי צריכות של
# אותו מזהה — גם מקבילות, גם מחוץ לתור הכתיבה — רק אחת שומרת. ומכיוון שהשער בא
# אחרי כל הבדיקות, ``file_exists`` ו-``existence_check_unavailable`` אינם שורפים
# את ההעלאה. **המחיר**, בכוונה: כשל של השמירה עצמה אחרי המחיקה שורף אותה, והתשובה
# אומרת זאת (``upload_consumed``). החלופה — למחוק אחרי שמירה — משאירה העלאה חיה
# אחרי שמירה שהצליחה, ו-``append_file`` שנשלח שוב כי התשובה אבדה בדרך היה מוסיף
# את התוכן פעמיים, בשקט.
#
# **ב-``codekeeper_multi_edit_file`` ההעלאה אינה תוכן הקובץ אלא רשימת הזוגות**
# (``edits_upload_id``), והסדר הוא אותו סדר: שליפה ובדיקת שלמות ← פענוח ה-JSON,
# פעם אחת (:func:`_edits_from_upload`) ← המסלול הקיים של ``edits`` כמו שהוא ←
# השער ← השמירה. מה שמשתנה בין הכלים הוא רק השמות שהסירובים נוקבים בהם, והם
# ב-:class:`_UploadParam`.
# ---------------------------------------------------------------------------


class _UploadParam(NamedTuple):
    """איך כלי אחד קורא להעלאה שלו — השמות שסירוב על ההעלאה נוקב בהם.

    העוזרים שמתחת כתובים פעם אחת לכל כלי שמקבל העלאה. עד ``edits_upload_id`` כל
    הכלים קראו לפרמטר ``upload_id`` וההעלאה הייתה התוכן, ולכן ``upload_id`` ו-"send
    the content inline" היו מוקלדים בתוך ה-hint-ים. ב-``codekeeper_multi_edit_file``
    הפרמטר נקרא אחרת וההעלאה היא רשימת הזוגות — סוכן שקורא שם ``upload_id`` מחפש
    פרמטר שאין בכלי, ו-"inline" שולח אותו בחזרה ל-``edits``, בדיוק המקום שממנו ברח.

    **קוד נקרא על שם הפרמטר רק כשהוא מתאר פרמטר** (``code_and_upload_id``,
    ``invalid_edits_upload_id``). ``upload_not_found``, ``upload_corrupted`` ו-
    ``upload_storage_unavailable`` מתארים את ההעלאה, ונשארים משותפים לכל הכלים.

    ``name`` — הפרמטר שנושא את המזהה. ``instead_of`` — הפרמטר שההעלאה באה במקומו.
    ``otherwise`` — מה הסוכן עושה כשאין לו העלאה שמישה, כסוף משפט ב-hint.
    """

    name: str
    instead_of: str
    otherwise: str


_SEND_THE_CONTENT_INLINE = "send the content inline"
_CODE_UPLOAD = _UploadParam("upload_id", "code", _SEND_THE_CONTENT_INLINE)
_CONTENT_UPLOAD = _UploadParam("upload_id", "content", _SEND_THE_CONTENT_INLINE)
#: לא "send the edits inline": מי שהעלה זוגות עשה זאת כי המחרוזות שלהם אינן עוברות
#: בבטחה בתוך ``edits``. **וגם לא "use codekeeper_edit_file":** מה שעושים בלי העלאה
#: תלוי בטקסט — escape של יוניקוד שנועד להיות טקסט דורש בדיקה לפני שכותבים אותו בכלי
#: כלשהו — והכלל הזה כתוב פעם אחת, בתיאור הפרמטר (``_edits_upload_id_param_doc`` ב-
#: ``mcp_server/server.py``). ה-hint מפנה לשם, ואינו עותק שני שלו.
_EDITS_UPLOAD = _UploadParam(
    "edits_upload_id",
    "edits",
    "follow the steps the edits_upload_id parameter gives for writing without an upload",
)


def _upload_again(param: _UploadParam) -> str:
    """מה עושים עם העלאה שסורבה על **התוכן שלה**: אי אפשר לתקן העלאה, רק להעלות חדשה.

    נוקב בשם הפרמטר של הכלי (:class:`_UploadParam`), מאותו נימוק שמעליה. בלי נקודה בסוף —
    הקורא משרשר.
    """
    return (
        "An upload cannot be changed: fix the file, upload it again and pass the new id in "
        f"{param.name}"
    )


def _fix_the_uploaded_text(param: _UploadParam) -> str:
    """ה-``after`` של סירוב השער של escape של יוניקוד על טקסט שבא מ-``upload_id`` (שמירה והוספה).

    **לא "שלח שוב":** אותה העלאה נספרת תמיד אותו דבר — היא עלתה כבתים, ולא עברה בשום שכבה
    שממירה. כלומר הקובץ עצמו אינו מחזיק את ה-escapes שהוצהרו, וזה המקרה שהשער הזה הוא
    היחיד שרואה: קובץ מקומי שנכתב בלקוח שממיר כבר מחזיק את התו, והשוואת hash מולו אינה
    רואה דבר, כי שני הצדדים עברו אותה המרה. **וההעלאה נשארת:** הספירה רצה אחרי
    :func:`_load_upload` ולפני :func:`_consume_upload`. תנאי הזוגיות חל כמו שהוא — הקובץ
    אינו מפוענח, ושני לוכסנים בו נשמרים כשניים.
    """
    return (
        "The upload is still there, unused. It is counted as uploaded, byte for byte, so the file "
        "itself does not hold the escapes declared: a file written through a client that turns "
        f"escapes into characters holds the characters. {DOUBLED_BACKSLASH_IN_WORDS}. "
        f"{_upload_again(param)}. If the file cannot be written with the escapes as text, tell "
        "the user that this text cannot be written from this client"
    )


def _both_sent(param: _UploadParam) -> dict[str, Any]:
    return {
        "ok": False,
        "error": f"{param.instead_of}_and_{param.name}",
        "hint": f"pass either the {param.instead_of} parameter or {param.name}, not both",
    }


def _invalid_upload_id(upload_id: Any, param: _UploadParam) -> dict[str, Any] | None:
    """סירוב על מזהה העלאה שאינו בצורת מזהה — או ``None``. בלי להדהד את הערך."""
    if is_upload_id(upload_id):
        return None
    return {
        "ok": False,
        "error": f"invalid_{param.name}",
        "hint": f"pass {param.name} exactly as PUT /api/agent/upload returned it",
    }


def _upload_not_found(param: _UploadParam) -> dict[str, Any]:
    """תשובה אחת לפגה, לנצרכה ולשל משתמש אחר — בלי לגלות איזו (כמו ``get_note``)."""
    return {
        "ok": False,
        "error": "upload_not_found",
        "hint": (
            "no pending upload with this id: an upload lasts "
            f"{UPLOAD_TTL_SECONDS // 60} minutes and the first save that uses it uses it up. "
            f"Nothing was written. Upload the file again, or {param.otherwise}."
        ),
    }


def _upload_storage_unavailable(param: _UploadParam) -> dict[str, Any]:
    """אחסון ההעלאות לא ענה. אותה מילה של הראוט (503), כי זה אותו מצב."""
    return {
        "ok": False,
        "error": "upload_storage_unavailable",
        "hint": (
            "the upload storage did not answer; nothing was written. Retry in a minute — "
            f"if it answers upload_not_found, upload the file again — or {param.otherwise}."
        ),
    }


def _upload_corrupted() -> dict[str, Any]:
    """הטקסט שנשלף אינו מה שהגיע, ולכן לא נכתב כלום — ההחלטה של :func:`_load_upload`.

    ה-hint אינו טוען שההעלאה נמחקה: המחיקה היא ניקיון שתוצאתו לא תמיד ידועה
    (``ProductionBackend.discard_upload``), ומה שהסוכן צריך הוא מה שכן ודאי.
    """
    return {
        "ok": False,
        "error": "upload_corrupted",
        "hint": (
            "the stored upload does not match the hash taken when it arrived, so it was not "
            "used and nothing was written: upload the file again."
        ),
    }


class _PendingUpload(NamedTuple):
    """העלאה שנשלפה **ונבדקה** ועוד לא נצרכה — מה ש-:func:`_load_upload` מחזיר כשאין סירוב.

    נבנית רק שם, ורק אחרי שה-hash של ``text`` הושווה ל-hash שנשמר כשההעלאה הגיעה.
    לכן כל מה שבא אחריה בגוף הכלי — התקרה, ``file_exists``, ``conflict``, השער —
    רואה טקסט שכבר אומת. ``test_every_upload_is_checked_as_it_is_read_and_consumed_at_one_gate``
    מקבע שאין מקום אחר שבונה אותה.

    ``param`` — איך הכלי קורא להעלאה הזו (:class:`_UploadParam`). הוא נוסע איתה,
    ולכן גם הסירוב של השער (:func:`_consume_upload`) נוקב באותם שמות של השליפה.
    """

    upload_id: str
    text: str
    size_bytes: int
    param: _UploadParam


def _load_upload(
    backend: Any, user_id: int, upload_id: Any, *, tool: str, param: _UploadParam
) -> _PendingUpload | dict[str, Any]:
    """ההעלאה, או הסירוב שיש להחזיר — לעולם לא שניהם. בודקת צורה, שולפת ומוודאת שלמות — **אינה צורכת**.

    שני טיפוסים שונים ולא זוג ``(העלאה, סירוב)``: הקורא מבחין ביניהם ב-``isinstance``,
    ולכן אין מצב שבו שניהם ``None`` או ששניהם קיימים.

    **השלמות נבדקת כאן, ברגע שהטקסט חוזר מהאחסון — לפני כל החלטה שנשענת עליו.**
    ``stored_as_sent`` משווה את הטקסט שנשלף למה שנכתב, ולכן נשאר ``true`` גם על טקסט
    שהשתבש באחסון הזמני: שניהם כבר משובשים. כאן ה-hash של מה שנשלף מושווה לזה שחושב
    כשההעלאה הגיעה (:func:`_upload_integrity_problem`). הבדיקה הייתה קודם רק לפני
    המחיקה, אחרי השערים של הכלי, ושם טקסט משובש קיבל מהם תשובה על טקסט שלא נשלח
    (``code_too_large`` על אורך שאינו של ההעלאה, ``file_exists``, ``conflict``),
    וההעלאה נשארה חיה, בלי שורת לוג, עד שפקעה.

    **זה לא TOCTOU:** הבדיקה והשימוש הם על אותו עותק בזיכרון — מה שנשמר לבסוף הוא
    ``text`` שנבדק כאן — והשער (:func:`_consume_upload`) מכריע רק שההעלאה נצרכת
    פעם אחת, לא איזה טקסט נכתב.

    העלאה שאינה תואמת מושלכת (``discard_upload`` — ניקיון, לא השער), והתשובה
    ``upload_corrupted`` — בלי קשר למה שהמחיקה עשתה: העלאה משובשת נשארת משובשת גם
    אם צורך מקביל מחק אותה בינתיים, וגם אם האחסון לא ענה והיא תפקע ב-TTL. ``tool``
    הוא לשורת ה-``ERROR`` שלה, ו-``param`` — השמות שהסירובים נוקבים בהם.
    """
    bad = _invalid_upload_id(upload_id, param)
    if bad is not None:
        return bad
    try:
        found = backend.find_upload(user_id, upload_id)
    except UploadStorageUnavailable:
        return _upload_storage_unavailable(param)
    if found is None:
        return _upload_not_found(param)
    text = found["text"]
    size_bytes = found["bytes"]
    problem = _upload_integrity_problem(text, found["content_sha256"])
    if problem is not None:
        backend.discard_upload(
            user_id, upload_id, tool=tool, reason=problem, size_bytes=size_bytes, chars=len(text)
        )
        return _upload_corrupted()
    return _PendingUpload(upload_id=upload_id, text=text, size_bytes=size_bytes, param=param)


def _upload_integrity_problem(text: str, stored_sha256: object) -> str | None:
    """למה ``text`` שנשלף אינו מה שהגיע — או ``None`` כשהוא כן.

    ``stored_sha256`` — מה שנשמר עם ההעלאה כשהגיעה, **כמו שנקרא מהמסד ובלי בדיקה**:
    שם יכול לשבת כל דבר. הוא חושב בראוט על הטקסט שהגיע
    (``ProductionBackend.create_upload``), באותה פונקציה שמחשבת כאן,
    ``_content_sha256`` — ההגדרה של ``file.content_sha256``.
    ``"stored_hash_invalid"``: מה שנשמר אינו 64 ספרות הקס, ולכן אין מול מה לבדוק.
    ``"hash_mismatch"``: הטקסט שנשלף שונה ממה שהגיע. **ההשוואה מדויקת**, בלי רישיות:
    הערך נכתב רק ב-``create_upload``, מ-``hexdigest`` — כלומר תמיד באותיות קטנות — ומה
    שנשמר בצורה אחרת לא נכתב שם.
    """
    # ``backend`` מייבא את המודול הזה ברמה העליונה, ולכן הייבוא ההפוך בתוך הפונקציה —
    # כמו ``_file_meta`` למטה.
    from .backend import _content_sha256

    if not (isinstance(stored_sha256, str) and _SHA256_HEX.fullmatch(stored_sha256)):
        return "stored_hash_invalid"
    if stored_sha256 != _content_sha256(text):
        return "hash_mismatch"
    return None


def _consume_upload(
    backend: Any, user_id: int, upload: _PendingUpload, *, tool: str
) -> dict[str, Any] | None:
    """השער: ``None`` כשההעלאה נצרכה עכשיו, בקריאה הזו — אחרת הסירוב, ולא שומרים.

    הטקסט כבר אומת ב-:func:`_load_upload`, ו-:class:`_PendingUpload` נבנית רק שם.
    ``False`` מהמחיקה פירושו שמישהו צרך אותה בין השליפה לכאן, או שפקעה בינתיים.

    **זו הדרך היחידה לצרוך העלאה**, וכל כלי שמקבל ``upload_id`` עובר בה:
    ``test_every_upload_is_checked_as_it_is_read_and_consumed_at_one_gate`` מקבע.
    """
    try:
        consumed = backend.consume_upload(
            user_id, upload.upload_id, tool=tool, size_bytes=upload.size_bytes, chars=len(upload.text)
        )
    except UploadStorageUnavailable:
        return _upload_storage_unavailable(upload.param)
    return None if consumed else _upload_not_found(upload.param)


def _upload_used_up(res: dict[str, Any]) -> dict[str, Any]:
    """תשובת שמירה שנכשלה **אחרי** שהשער עבר: ההעלאה נשרפה, והתשובה אומרת זאת."""
    note = "this attempt used up the upload: upload the file again before you retry"
    hint = res.get("hint")
    return {
        **res,
        "upload_consumed": True,
        "hint": f"{hint}; {note}" if isinstance(hint, str) and hint else note,
    }


def _over_the_description_ceiling(refusal: dict[str, int]) -> str:
    """החצי המשותף של שתי ההודעות על תיאור ארוך מהתקרה — המספרים והיחידה.

    משפט אחד לשני הערוצים (הסימון של ``codekeeper_save_file`` והסירוב של
    ``codekeeper_update_file_description``), כי "תווים, לא בתים" הוא בדיוק מה שהיה חסר
    בסירוב עד #3489: סוכן עם 413 תווים עבריים (625 בתים) לא ידע מ-``max`` לבדו אם
    הטקסט המקוצר שלו נכנס. המספרים — מהמילון שהחזירה ``description_length_error``.
    את נושא המשפט ("the description is", "which is") מוסיף מי שקורא לפונקציה,
    כי כל הודעה פותחת אחרת.
    """
    return (
        f"{refusal['actual_chars']:,} characters, over the "
        f"{refusal['max_chars']:,}-character ceiling (characters, not bytes)"
    )


def _description_not_saved(refusal: dict[str, int]) -> dict[str, Any]:
    """מה ש-``codekeeper_save_file`` מוסיף כשהתיאור ארוך מהתקרה: הקובץ נשמר, התיאור לא.

    **סימון ולא סירוב**, באותה תבנית של ``stored_as_sent``: הכתיבה קרתה, ו-``ok:
    false`` היה שולח את הסוכן לשלוח שוב את כל התוכן — עד ``MAX_CODE_SIZE`` תווים —
    בגלל מטא-דאטה, ולהתנגש ב-``file_exists`` על הקובץ שכבר נשמר. ולכן גם ההפניה היא
    לכלי שמעדכן תיאור בלבד, ולא לשמירה חוזרת.

    ``max_chars`` ו-``actual_chars`` מהפונקציה המשותפת, באותם שמות של הסירוב של
    ``codekeeper_update_file_description`` — ערוץ אחד לא אמור לדבר אחרת מהשני על
    אותה תקרה.
    """
    return {
        "description_saved": False,
        **refusal,
        "message": "The file was saved without this description, which is "
        + _over_the_description_ceiling(refusal) + ".",
        "hint": (
            f"Shorten it to at most {refusal['max_chars']:,} characters and set it with "
            "codekeeper_update_file_description; the file itself does not need to be saved again."
        ),
    }


def _saved_description(res: dict[str, Any], sent: str) -> dict[str, Any]:
    """``description_saved`` של שמירה שהתיאור שלה **נשלח** לכתיבה — לפי מה שנקרא חזרה.

    **קרא את המצב, אל תהדהד את הבקשה** (K11 ב-``amir-bug-patterns``): ה-backend קרא
    את המסמך שנכתב לפי ה-``_id`` שה-insert החזיר, ו-``file.description`` הוא מה
    שנשמר בפועל. ``stored_as_sent: null`` (:data:`STORED_AS_SENT`) הוא הסימן שהקריאה
    החוזרת לא הצליחה (``ProductionBackend.save_file``) — ואז גם על התיאור אין מה לומר,
    ו-``null`` כאן הוא אותו "לא ידוע", ולא ``true`` שנגזר מהבקשה. ``false`` כאן — בלי
    שדות התקרה — פירושו שמה שנקרא חזרה אינו מה שנשלח: עדכון תיאור מקביל שנחת בין
    הכתיבה לקריאה, או שכבה בדרך שמשנה אותו; ``file.description`` אומר מה כן נשמר.
    """
    if res.get(STORED_AS_SENT) is None:
        return {"description_saved": None}
    stored = (res.get("file") or {}).get("description")
    return {"description_saved": stored == sent}


def save_file(
    backend: Any,
    user_id: int,
    *,
    file_name: str,
    code: str = "",
    language: str | None = None,
    description: str = "",
    upload_id: str | None = None,
    expected_unicode_escapes: int | None = None,
) -> dict[str, Any]:
    """Validate + normalize a save request, then delegate to the backend.

    All app imports are lazy/guarded so this module stays trivially importable
    (and unit-testable) without the config/services stack.

    ``upload_id`` — התוכן מהעלאה במקום ``code``; הסדר והשער — בהערה שמעל
    :func:`_both_sent`. התוכן עובר את **אותו** מסלול בדיוק: שום מסלול מקביל.

    ``expected_unicode_escapes`` — השער של escape של יוניקוד על ``code`` (ההערה מעל
    ``UNICODE_ESCAPE_RE``), לפני בדיקת הקיום — הקריאה הראשונה מהמסד. עם ``upload_id``
    הספירה היא על הטקסט שנשלף, אחרי :func:`_load_upload` ולפני :func:`_consume_upload`:
    סירוב משאיר את ההעלאה חיה, וה-``hint`` אומר לתקן את הקובץ (:func:`_fix_the_uploaded_text`).
    צורת הערך נבדקת עוד לפני שליפת ההעלאה.

    **תקרת התיאור (#3489).** תיאור ארוך מ-``FILE_DESCRIPTION_MAX_CHARS`` תווים אינו
    נשמר, והקובץ כן: התשובה נושאת ``description_saved: false`` עם ``max_chars``,
    ``actual_chars``, ``message`` ו-``hint`` (:func:`_description_not_saved`). תיאור
    שנשלח לכתיבה נושא ``description_saved`` לפי מה שנקרא חזרה (:func:`_saved_description`).
    בלי תיאור — אין שדה, כי אין על מה לדווח. **ואין כאן תיאור קודם להשוות אליו**, כי
    הכלי יוצר קובץ חדש בלבד — שם תפוס נדחה ב-``file_exists`` עוד לפני שמגיעים לכאן.
    בשמירה מקבילה שעוקפת את הבדיקה (ראו "החסימה היא מעקה" למטה) התיאור ייפול גם
    כשהוא זהה לזה של הגרסה שנכתבה באמצע — הכיוון הזהיר, והתשובה אומרת אותו.
    """
    name = (file_name or "").strip()
    if not name:
        return {"ok": False, "error": "missing_file_name"}
    bad_count = _invalid_expected_unicode_escapes(
        expected_unicode_escapes, UNICODE_ESCAPES_COUNTED["codekeeper_save_file"]
    )
    if bad_count is not None:
        return bad_count
    upload: _PendingUpload | None = None
    if upload_id is not None:
        if isinstance(code, str) and code != "":
            return _both_sent(_CODE_UPLOAD)
        loaded = _load_upload(
            backend, user_id, upload_id, tool="codekeeper_save_file", param=_CODE_UPLOAD
        )
        if isinstance(loaded, dict):
            return loaded
        upload = loaded
        code = upload.text
    if not isinstance(code, str) or code == "":
        return {
            "ok": False,
            "error": "empty_code",
            "hint": "send the content in the code parameter, or upload the file first and pass upload_id",
        }

    # Reject oversize content (the large-file path is non-versioned; out of scope
    # here). Mirror the app's own gate, which counts characters, not bytes.
    max_size = max_code_size()
    if len(code) > max_size:
        return {"ok": False, "error": "code_too_large", "max": max_size}
    # טקסט שהמסד לא יכול להחזיק נדחה כאן, עם הסיבה — ולא כ-``save_failed`` אחרי השער.
    not_text = _not_utf8_text(code)
    if not_text is not None:
        return not_text
    # השער של escape של יוניקוד — לפני בדיקת הקיום, ולפני שער ההעלאה (ה-docstring).
    refused = _unicode_escapes_refusal(
        "codekeeper_save_file",
        expected_unicode_escapes,
        code,
        after=_RESEND_THE_CALL if upload is None else _fix_the_uploaded_text(upload.param),
    )
    if refused is not None:
        return refused

    # Auto-detect the language when the caller didn't specify one.
    lang = (language or "").strip()
    if not lang:
        try:
            from services.code_service import detect_language

            lang = detect_language(code, name) or "text"
        except Exception:
            lang = "text"

    # שמירה על שם שכבר קיים נחסמת, ובכוונה. היא הייתה יוצרת גרסה חדשה,
    # והתוכן הקודם היה נעלם משני המקומות שבהם מחפשים אותו: החיפוש מקבץ
    # לגרסה האחרונה לכל שם קובץ, וגם עמוד הקובץ מציג אותה בלבד. כלומר
    # קובץ ותיק שבמקרה חולק שם עם מה שנשמר עכשיו הופך לבלתי נגיש —
    # אובדן שקט, בלי שהכותב יודע שדרס משהו.
    #
    # לעריכה של קובץ קיים יש כלים ייעודיים, והם משמרים את ההיסטוריה.
    #
    # **החסימה היא מעקה, לא נעילה.** שתי בקשות מקבילות לאותו שם יכולות
    # שתיהן לראות שאין קובץ ולעבור. אין לכך תיקון אטומי במודל הזה: מסמכים
    # רבים חולקים ``(user_id, file_name)`` בכוונה — זה בדיוק מה שגרסה היא —
    # ולכן אינדקס ייחודי היה שובר את הגרסאות. גם לפני החסימה כל שמירה יצרה
    # גרסה חדשה, כך שתוצאת המרוץ אינה גרועה מהמצב הקודם.
    #
    # **וכשל בבדיקה אינו "אין קובץ".** ``None`` כאן משמעו שלא הצלחנו לברר,
    # והשמירה נחסמת עם קוד נפרד. זה הפוך מההתנהגות הראשונה שנכתבה כאן,
    # ובכוונה: המסלול המתירני מסתיר תוכן קיים בדיוק ברגע שההגנה אמורה
    # לפעול, ובתמורה הוא אינו באמת משאיר את הכלי עובד — שמירה בזמן שהמסד
    # אינו עונה נכשלת ממילא בשכבת ה-DB, שגם היא מסרבת לנחש מספר גרסה.
    try:
        # בדיקת קיום ולא טעינת הקובץ: ``get_file`` מחזיר את המסמך המלא
        # כולל התוכן, וזה מחיר מיותר על שאלת כן/לא בכל שמירה — אבל לא רק
        # מחיר. ``get_file`` בולע כשלים ומחזיר ``None`` גם על "אין קובץ"
        # וגם על "השאילתה נפלה", ולכן הוא **אינו** יכול לשמש כאן אפילו
        # כפולבק: backend שאינו יודע לענות בזול אינו יודע לענות באמינות.
        checker = getattr(backend, "file_exists", None)
        if not callable(checker):
            existing = None
        else:
            answer = checker(user_id, file_name=name)
            existing = None if answer is None else bool(answer)
    except Exception:
        existing = None
    if existing is None:
        return {
            "ok": False,
            "error": "existence_check_unavailable",
            "file_name": name,
            "message": (
                f"לא הצלחתי לברר אם '{name}' כבר קיים, ולכן לא שמרתי. זו "
                "תקלת בירור ולא תשובה — אל תסיקו שהקובץ אינו קיים. נסו שוב "
                "בעוד רגע, או השתמשו ב-codekeeper_edit_file / "
                "codekeeper_append_file אם התכוונתם לערוך קובץ קיים."
            ),
        }
    if existing:
        return {
            "ok": False,
            "error": "file_exists",
            "file_name": name,
            "message": (
                f"הקובץ '{name}' כבר קיים. שמירה עליו הייתה מסתירה את התוכן "
                "הקיים מהחיפוש ומעמוד הקובץ. לעריכה השתמשו ב-"
                "codekeeper_edit_file (החלפת קטע) או ב-codekeeper_append_file "
                "(הוספה בסוף), או שמרו בשם אחר. ואם רק התיאור הוא מה שרציתם "
                "לעדכן — codekeeper_update_file_description עושה זאת בלי "
                "לגעת בתוכן ובלי ליצור גרסה."
            ),
        }

    if upload is not None:
        refusal = _consume_upload(backend, user_id, upload, tool="codekeeper_save_file")
        if refusal is not None:
            return refusal
    # ``strip`` — אותה נורמליזציה של ``codekeeper_update_file_description`` ושל הראוט
    # בוובאפ, והתקרה נמדדת על מה שייכתב, כלומר אחריה. תיאור ארוך מהתקרה אינו
    # עוצר את השמירה: הקובץ נשמר בלי תיאור, והתשובה אומרת זאת (ה-docstring).
    # בלי ``previous_description``: הכלי יוצר רק קובץ חדש (שם תפוס נדחה ב-``file_exists``
    # למעלה), ולכן אין תיאור קודם שזהות אליו תתיר תיאור ארוך.
    sent_description = (description or "").strip()
    description_refusal = description_length_error(sent_description)
    res = backend.save_file(
        user_id,
        file_name=name,
        code=code,
        programming_language=lang,
        description=sent_description if description_refusal is None else "",
        tool="codekeeper_save_file",
    )
    if upload is not None and not res.get("ok"):
        return _upload_used_up(res)
    # בשמירה שנכשלה אין מה לומר על התיאור — ``ok: false`` כבר אומר ששום דבר לא נשמר.
    if not res.get("ok") or not sent_description:
        return res
    if description_refusal is not None:
        return {**res, **_description_not_saved(description_refusal)}
    return {**res, **_saved_description(res, sent_description)}


def _apply_edit(
    code: str,
    old_string: str,
    new_string: str,
    replace_all: bool,
    *,
    max_size: int,
) -> tuple[str | None, int, str | None]:
    """Pure exact find-and-replace (native Edit-tool semantics).

    Returns ``(new_code, occurrences, error)`` — exactly one of new_code/error
    is set. ``occurrences`` is how many matches were found, so an
    ``ambiguous_match`` error can report the count.

    **``max_size`` נבדק לפני שהתוצאה נבנית, ולא אחריה.** אורך התוצאה ידוע מראש:
    ``str.count`` ו-``str.replace`` סופרים את אותם מופעים שאינם חופפים משמאל
    לימין, ולכן הוא ``len(code) + count * (len(new_string) - len(old_string))``
    בדיוק — וזה גם החשבון שלפיו ``str.replace`` עצמו מקצה את התוצאה (``replace``
    ב-``Objects/unicodeobject.c``, נקרא ב-CPython 3.11.15). בדיקה אחרי ``replace``
    הייתה מגיעה מאוחר מדי: ``replace_all`` על ``"a"`` עם ``new_string`` של אלף
    תווים, בקובץ של מאה אלף ``a``, בונה מחרוזת של מאה מיליון תווים לפני שמישהו
    מודד אותה — בקשה של כמה קילובייטים שמכלה את הזיכרון של תהליך ה-MCP כולו.
    ובבאץ' של ``codekeeper_multi_edit_file`` הזוגות מוחלים זה על תוצאת זה, כך
    שבלי הבדיקה כאן זוג שמחליף את ``"a"`` ב-``"aa"`` כופל את הטקסט בכל שלב.
    ``code_too_large`` כאן הוא אותו קוד ש-:func:`_resave_edited` מחזיר על
    התוצאה הסופית, כי זו אותה תקרה; קורא שהתקרה שלו אחרת מתרגם אותו לקוד שלו.

    **``max_size`` הוא חובה, בלי ברירת מחדל** (#3495). כשהבדיקה נוספה (#3494)
    הוא היה אופציונלי, ו-``None`` פירושו היה "בלי תקרה" — ו-``note_str_replace``
    נשאר הקורא שלא העביר אותו, ובנה את התוצאה לפני שמדד אותה. עכשיו קורא ששכח
    נכשל בקריאה עצמה, ו-mypy מסמן אותו ב-``call-arg`` לפני שהקוד רץ (נמדד ב-1.18.2
    וב-2.4.0) — קוד שהשער של mypy ב-``.github/workflows/ci.yml`` חוסם עליו. כל
    קורא מעביר את התקרה שלו: ``max_code_size()`` בכלי הקבצים, ``MAX_NOTE_CONTENT``
    ב-``note_str_replace``.
    """
    if old_string == "":
        return None, 0, "empty_old_string"
    if old_string == new_string:
        return None, 0, "old_and_new_identical"
    count = code.count(old_string)
    if count == 0:
        return None, 0, "no_match"
    if count > 1 and not replace_all:
        return None, count, "ambiguous_match"
    if len(code) + count * (len(new_string) - len(old_string)) > max_size:
        return None, count, "code_too_large"
    return code.replace(old_string, new_string), count, None


def _load_editable(backend: Any, user_id: int, name: str) -> tuple[dict[str, Any] | None, str]:
    """Fetch the latest version of ``name`` for editing. Returns (doc, code)."""
    doc = backend.get_file(user_id, file_name=name, file_id=None, version=None)
    if not doc:
        return None, ""
    code = doc.get("code")
    return doc, code if isinstance(code, str) else ""


def _resave_edited(
    backend: Any,
    user_id: int,
    *,
    name: str,
    doc: dict[str, Any],
    new_code: str,
    tool: str,
    consume: Callable[[], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Persist an edited body as a new version, preserving the file's metadata.

    Language, description and tags are carried over from the fetched version so
    an edit never resets them; the same size gate as ``save_file`` applies to
    the resulting body.

    ``new_code`` הוא מה שהכלי **מתכוון** לשמור, וה-backend משווה אליו את מה שנשמר
    בפועל (``stored_as_sent``). ``tool`` הוא שם הכלי בשורת הלוג כשהשניים שונים.

    ``consume`` — שער החד-פעמיות של ``upload_id`` (:func:`_consume_upload`): רץ
    אחרי בדיקת התקרה ולפני השמירה, כך שהעלאה שהתוצאה שלה גדולה מדי אינה נשרפת.
    סירוב שלו חוזר כמו שהוא, ושמירה שנכשלת אחריו אומרת שההעלאה נצרכה.

    **כל מה שידוע על הטקסט לפני הכתיבה נבדק לפני השער:** התקרה, ושאפשר לקודד אותו
    כ-UTF-8 (:func:`_not_utf8_text`). זו הנקודה שכל כלי עריכה עובר בה, ולכן כלי עריכה
    שייכתב מחר מקבל את שתי הבדיקות בלי שמישהו יזכור להוסיף אותן.
    """
    max_size = max_code_size()
    if len(new_code) > max_size:
        return {"ok": False, "error": "code_too_large", "max": max_size}
    not_text = _not_utf8_text(new_code)
    if not_text is not None:
        return not_text
    if consume is not None:
        refusal = consume()
        if refusal is not None:
            return refusal
    res = backend.save_file(
        user_id,
        file_name=name,
        code=new_code,
        programming_language=str(doc.get("programming_language") or doc.get("language") or "text"),
        description=str(doc.get("description") or ""),
        tags=list(doc.get("tags") or []),
        tool=tool,
    )
    if consume is not None and not res.get("ok"):
        return _upload_used_up(res)
    return res


#: שם השדה בתשובת כתיבה שאומר אם **מה שנשמר זהה למה שהכלי התכוון לשמור**: ``true`` — זהה;
#: ``false`` — שונה, ולצידו ``content_diff``; ``null`` — הקריאה החוזרת נכשלה. את ``true`` ו-``false``
#: מכריע ``backend._content_verdict``, ואת ``null`` כותבים שני הקוראים שאין להם מסמך שנקרא חזרה
#: (``ProductionBackend.save_file`` ו-``ProductionBackend._created_note_answer``). השדה מופיע רק
#: כשהקריאה כתבה גוף.
#:
#: **עד דצמבר 2026 השם היה ``content_changed``, בקוטביות הפוכה** — ``false`` היה התוצאה הטובה
#: (``docs/whats-new/2026-12.rst``). השם ההוא נקרא באופן טבעי כ"האם התוכן השתנה בעקבות הפעולה", ולפי
#: הקריאה הזו ``false`` ביצירה של פתק נראה כמו "התוכן לא נכתב": כך קרא אותו סוכן בפועל, והציע לתקן.
#: סוכן שמבין "לא נכתב" כותב שוב — פתק שני, או ``codekeeper_note_str_replace`` חוזר, שאינו
#: אידמפוטנטי. השם מגיע צמוד לערך בכל תשובה, והתיאור של הכלי לא, ולכן השם הוא שאומר מה פירוש הערך.
#:
#: **השם מבטיח יותר ממה שההשוואה בודקת:** "as sent" הוא מה שהכלי **קיבל** (ובעריכה ובהוספה — מה
#: שהכלי בנה ממנו), ולא מה שהסוכן שלח. שינוי שקרה בדרך אל הכלי — escape של יוניקוד שהלקוח הפך לתו —
#: נשאר ``true``. לכן משפט הגבול ``_WRITE_HASH_SCOPE_DOC`` ב-``server.py`` יושב בכל תיאור שנושא את
#: השם, ותיאורי הפרמטרים שמזכירים את המקרה של ה-escape אומרים שהשדה נשאר ``true`` גם אז.
#:
#: **הקבוע הוא המקור היחיד של השם:** ה-backend כותב לפיו, :func:`_save_verification` מעביר לפיו,
#: ותיאורי הכלים ב-``server.py`` נבנים ממנו. שם שנכתב שוב ביד ברשימה של "העבר אם קיים" לא היה זורק
#: שגיאה כשהשם משתנה — השדה היה פשוט נעלם מהתשובה.
STORED_AS_SENT = "stored_as_sent"

#: מה שתשובת השמירה אומרת על **מה שנשמר**, ועובר כמות שהוא לתשובה של כל כלי שבונה את
#: התשובה שלו ביד ולא מעביר את תשובת ה-backend כמו שהיא — לצד ``file`` או ``note``, שנושאים את
#: ``content_sha256``.
_SAVE_VERIFICATION_FIELDS = (STORED_AS_SENT, "content_diff")


def _save_verification(res: dict[str, Any]) -> dict[str, Any]:
    """השדות של :data:`_SAVE_VERIFICATION_FIELDS` שתשובת הכתיבה **נשאה** — ולא יותר.

    העוזר היחיד שמעביר אותם, לכלי הקבצים (:func:`_resaved_answer`) ולכלי הפתקים שבונים את
    התשובה ביד, כדי שרשימת השמות לא תיכתב שוב בכל כלי. מפתח שתשובת הכתיבה לא החזירה לא
    מומצא כאן: ``None`` שמופיע בלי שה-backend אמר אותו היה נקרא "לא הצלחנו לאמת", והיעדר
    השדה אומר שהקריאה לא כתבה גוף.
    """
    return {key: res[key] for key in _SAVE_VERIFICATION_FIELDS if key in res}


def _resaved_answer(res: dict[str, Any], **fields: Any) -> dict[str, Any]:
    """תשובת ההצלחה של כלי העריכה: השדות של הכלי, ``file``, ומה שהשמירה אימתה.

    עוזר אחד לכל הכלים שעוברים ב-:func:`_resave_edited`, כי התשובה שלהם נבנית
    ביד ולא מועברת כמו שהיא: שדה שיתווסף לתשובת השמירה היה מגיע אחרת רק לכלי
    שמישהו זכר לעדכן. מה שהשמירה אימתה עובר ב-:func:`_save_verification`.
    """
    answer: dict[str, Any] = {"ok": True, **fields, "file": res.get("file")}
    answer.update(_save_verification(res))
    return answer


# ---------------------------------------------------------------------------
# השער האופטימי של כלי העריכה — ``expected_content_sha256``.
#
# **מה הוא סוגר.** סוכן קורא קובץ (לפעמים בכמה שלבים: מפה, סעיף, טווח), בונה
# עריכה, ושולח אותה. אם בינתיים נכתב הקובץ — סשן אחר, הוובאפ, הבוט — העריכה
# נבנית על בסיס שהסוכן לא ראה, בלי שום סימן. עם הפרמטר, מה שהסוכן ראה מושווה
# לגרסה שהעריכה עומדת להיבנות עליה, לפני שדבר מוחל.
#
# **למה hash ולא ``version``.** ה-hash משתנה בכל כתיבה לתוכן, גם כזו שאינה
# מעלה גרסה: ``check_file_sync`` ב-``database/bookmarks_manager.py`` כותב
# ``code`` במקום (``update_one``). ו-``codekeeper_get_file`` מחזיר אותו בכל מצב
# קריאה — גם ``toc`` ו-``section`` — כך שסוכן שקרא בכמה שלבים מחזיק אותו.
#
# **מה הוא אינו סוגר, במפורש.** גוף הכלי רץ על העובד היחיד של תור הכתיבה
# (``_WRITE_POOL`` ב-``mcp_server/server.py``), ולכן בין כותבי MCP הבדיקה
# והכתיבה אינן משתלבות. כתיבה מהוובאפ או מהבוט — תהליכים אחרים — עדיין יכולה
# לנחות בין הבדיקה ל-``insert``. זה מצמצם את החלון ואינו סוגר אותו; הסגירה
# היא אינדקס ייחודי ועדכון מותנה, הכיוון שמתואר ב-#3391.
# ---------------------------------------------------------------------------

#: הצורה של ``hexdigest()`` של sha256: 64 ספרות הקס. טווחים מפורשים ולא ``\d``,
#: כי ``\d`` על ``str`` תופס גם ספרות שאינן ASCII.
_SHA256_HEX = re.compile(r"[0-9a-fA-F]{64}")


#: איפה מוצאים את ה-hash שהשער מצפה לו — לכל משפחת כלים, כי ההפניה בתשובה היא מה שהקורא עושה
#: אחריה: כלי הקבצים קוראים ב-``codekeeper_get_file``, והתצוגה של פתק מקבלת אותו מ-``codekeeper_show_note``.
_FILE_SHA256_HINT = "pass file.content_sha256 exactly as codekeeper_get_file returned it: 64 hex digits"
_NOTE_SHA256_HINT = "pass note.content_sha256 exactly as codekeeper_show_note returned it: 64 hex digits"


def _invalid_expected_sha256(expected: Any, *, hint: str = _FILE_SHA256_HINT) -> dict[str, Any] | None:
    """סירוב על ``expected_content_sha256`` שאינו בצורת hash — או ``None``.

    **קוד משלו ולא ``conflict``:** שגיאת כתיב הייתה נקראת אחרת כ"הקובץ השתנה",
    והסוכן היה קורא אותו מחדש ושולח שוב את אותו ערך שגוי. נבדק לפני כל קריאה
    מהמסד. ספרות הקס בשתי הרישיות מתקבלות — זה אותו מספר — וההשוואה ב-
    :func:`_changed_since_read` אינה תלויה ברישיות. הערך עצמו אינו מוחזר. ``hint`` —
    מאיפה הקורא לוקח את הערך הנכון (:data:`_FILE_SHA256_HINT` לכלי הקבצים).
    """
    if expected is None:
        return None
    if isinstance(expected, str) and _SHA256_HEX.fullmatch(expected):
        return None
    return {
        "ok": False,
        "error": "invalid_expected_content_sha256",
        "hint": hint,
    }


def _changed_since_read(doc: dict[str, Any], expected: str | None) -> dict[str, Any] | None:
    """``conflict`` כשהגרסה שהעריכה עומדת להיבנות עליה אינה זו שהסוכן קרא.

    רץ מיד אחרי :func:`_load_editable`, לפני שדבר מוחל. ה-hash שמושווה הוא
    ``content_sha256`` שה-backend כבר צירף ל-``doc`` — ``_full`` ב-
    ``mcp_server/backend.py``, הנקודה האחת שמחשבת אותו, ואותה פונקציה שממנה
    ``codekeeper_get_file`` מחזיר אותו — ולא חישוב שני כאן.

    ``doc`` בלי ``content_sha256`` הוא backend שהפר את החוזה, ולא "אין מה
    להשוות": ``TypeError`` בקול, כמו ``_full`` על תוכן שאינו מחרוזת. נפילה
    ל"עבור בלי בדיקה" הייתה כותבת בדיוק במקרה שבו הסוכן ביקש שלא.

    ``file`` בסירוב הוא המטא-דאטה בלי התוכן (``_file_meta`` — המקום היחיד שבונה
    ``file`` כזה), עם ``version`` ו-``content_sha256`` הנוכחיים. הייבוא עצל כי
    ``backend`` מייבא את המודול הזה בטעינה.
    """
    if expected is None:
        return None
    current = doc.get("content_sha256")
    if not isinstance(current, str):
        raise TypeError(
            "the stored version carries no content_sha256, so expected_content_sha256 "
            "cannot be checked"
        )
    if expected.lower() == current.lower():
        return None
    from .backend import _file_meta

    return {
        "ok": False,
        "error": "conflict",
        "file": _file_meta(doc),
        "hint": "the file changed since you read it; nothing was written. Re-read it with "
        "codekeeper_get_file (every mode carries file.content_sha256), rebuild the edit "
        "on the current content, and send it again",
    }


# ---------------------------------------------------------------------------
# השער של escape של יוניקוד — ``expected_unicode_escapes``.
#
# **מה הוא סוגר.** סוכן שעובד עם escape של יוניקוד **כטקסט** — לוכסן הפוך, ``u`` וארבע
# ספרות הקס, למשל בדוגמת קוד — שולח אותו ב-``new_string``, כדי לכתוב אותו, או ב-
# ``old_string``, כדי למצוא אותו בקובץ. יש לקוחות שהופכים אותו לתו לפני שהקריאה יוצאת:
# נמדד באפליקציית Claude (13–14.11.2026) על כל escape של תו שאינו תו בקרה, ובסשן Claude
# Code (14.11.2026) לפעמים כן ולפעמים לא, מקריאה לקריאה. ב-``new_string`` הכלי מקבל את
# התו, שומר את התו, ו-``stored_as_sent`` הוא ``true`` — הוא משווה את מה שהכלי **קיבל**
# למה שנשמר. ב-``old_string`` הכלי מחפש את התו במקום את הטקסט: בדרך כלל ``no_match``,
# אבל כשהתו קיים בקובץ, ההחלפה נעשית במקום הלא נכון, בלי שום סימן. המקום היחיד שיודע
# מה הגיע הוא השרת, ברגע הקריאה ולפני השמירה: הסוכן מצהיר כמה escapes כאלה יש בשתי
# המחרוזות שהוא התכוון לשלוח, השרת סופר את אותה תבנית במה שהגיע, ומספר אחר הוא סירוב —
# בלי קריאה מהמסד ובלי כתיבה.
#
# **הצהרה אחת לכל המחרוזות שהקריאה מתאימה או כותבת, ולא אחת לכל מחרוזת.** שער שאפשר
# להפעיל על מחרוזת אחת ולשכוח את השנייה משאיר את החשיפה במקומה. בכלי עם שתי מחרוזות
# (``old_string`` ו-``new_string``) הסירוב נושא גם כמה הגיע בכל אחת, כדי שהסוכן יידע איזו
# הומרה.
#
# **בכל כלי כתיבה, והגוף בלבד** (#3692). מה כל כלי סופר — ``UNICODE_ESCAPES_COUNTED``
# שמתחת, הבעלים היחיד: הגוף של כל handler סופר לפיו, ותיאורי הפרמטר ב-``mcp_server/server.py``
# נבנים ממנו. **נספר מה שהקריאה כותבת לגוף או מתאימה מולו** — ``code``, ``content``,
# ``body``, ו-``old_string`` עם ``new_string``. ``title``, ``description``, ``anchor_text``,
# ``working_on`` ושמות אינם נספרים: escape כמעט אינו מופיע שם, וכל מחרוזת נוספת מאריכה
# תיאור שכל סוכן קורא בכל סשן. המחיר ידוע: escape שהומר בכותרת או בתיאור נשמר בשקט.
# בכלי הפתקים אין מסלול קובץ, ולכן שם השער הוא ההגנה היחידה — והמקרה שפתח את הנושא היה
# פתק.
#
# **החוזה: escape שנכתב בקריאה נספר כטקסט.** מי שרוצה להתאים או לכתוב את התו עצמו שולח
# את התו, לא את ה-escape שלו. הסיבה: סכום אינו רואה מחרוזת אחת שאיבדה escape ושנייה
# ש"הרוויחה" אחד — וזה קורה רק כשכותבים escape כדי לקבל תו. אז ה-escape שלא הומר נשאר
# בקריאה כטקסט שלא הוצהר, ומכסה על זה שהומר. אותו דבר בתוך מחרוזת אחת עם שני escapes.
#
# **לוכסן כפול אינו escape, ואינו נספר** (#3692). נספר רק escape שמספר הלוכסנים שלפני
# הלוכסן שלו זוגי — אפס בכלל זה — כמו ב-JSON, שבו שני לוכסנים הם לוכסן אחד כטקסט. עד
# #3692 התבנית מצאה את הרצף שמתחיל בלוכסן השני: נמדד מהאפליקציה (19.11.2026), על שם קובץ
# שאינו קיים, ש-``new_string`` עם שני לוכסנים, ``u`` וארבע ספרות, והצהרה על 1, עבר את השער
# והגיע ל-``not_found`` — על קובץ קיים היו נשמרים שבעה תווים במקום שישה, עם
# ``stored_as_sent: true``. וזה העיקוף הטבעי של סוכן שסורב ("אכפיל את הלוכסן"), שתיאור
# ``edits_upload_id`` אף מלמד שבקובץ כותבים שני לוכסנים. הזוגיות היא גם מה שבסכנת המרה:
# צורה עם שני לוכסנים הגיעה כמו שהיא בכל המדידות; שלושה לוכסנים לא נמדדו, והזוגיות מכריעה
# (לוכסן כטקסט ואחריו escape). השינוי רק מצמצם פרמטר שכבר פרוס: מה שעבר בטעות מסורב.
#
# **למה סירוב לפני הכתיבה ולא אימות אחריה.** אימות אחרי מגלה כשהתוכן השגוי כבר נשמר:
# גרסה והתראה, ועוד גרסה והתראה לביטול — והביטול עצמו עובר באותו ערוץ שהמיר.
#
# **מה הוא אינו סוגר, במפורש.** (א) קריאה שמפרה את החוזה שמעל. (ב) escape של הלוכסן
# ההפוך עצמו (``u005C``) שאחריו ``u`` וארבע ספרות: כשהוא מומר נוצר במקומו רצף חדש,
# והספירה נשארת כמו שהייתה. (ג) לוכסן שאינו escape של יוניקוד (לוכסן ואחריו ``n``) אינו
# נספר כלל. (ד) בלי הפרמטר אין שום בדיקה. (ה) מחרוזות שאינן הגוף — למעלה.
# ``tests/test_mcp_multi_edit.py`` מקבע את (א) ואת (ב), כדי שהם יישארו מגבלות ידועות ולא
# הפתעות.
# ---------------------------------------------------------------------------

#: הצורה: לוכסן הפוך, ``u`` וארבע ספרות הקס — מה שפענוח של escape הופך לתו. טווחים
#: מפורשים ולא ``\d``, מהנימוק שמעל ``_SHA256_HEX``.
_UNICODE_ESCAPE_SHAPE = r"\\u[0-9a-fA-F]{4}"

#: מה נספר: הצורה, כשלפני הלוכסן שלה מספר זוגי של לוכסנים — אפס בכלל זה (ההערה שמעל).
#: ``(?<!\\)`` מעגן את ההתאמה לתחילת רצף הלוכסנים, ו-``(?:\\\\)*`` אוכל את הזוגות שבו.
#: **בלי backtracking שגדל:** בכל מקום שאינו תחילת רצף ה-lookbehind נכשל מיד, ובתחילת רצף
#: החזרה לאחור היא לכל היותר באורך הרצף — כלומר הסריקה לינארית באורך הטקסט.
#: **הבעלים היחיד של שתי התבניות** (R6 ב-amir-bug-patterns).
UNICODE_ESCAPE_RE = re.compile(r"(?<!\\)(?:\\\\)*" + _UNICODE_ESCAPE_SHAPE)

#: הצורה לבדה, בלי תנאי הזוגיות — **לשומר על תיאורי הכלים** ב-``tests/test_mcp_server_build.py``,
#: ולא לספירה. תיאור כותב escape במילים, ולכן אסורה בו כל צורה, גם כזו שאחרי לוכסן ואינה נספרת.
UNICODE_ESCAPE_SHAPE_RE = re.compile(_UNICODE_ESCAPE_SHAPE)

#: שני הקודים של השער. קבועים ולא מחרוזות בגוף, כי תיאורי הכלים ב-``mcp_server/server.py``
#: נוקבים בהם, ונבנים מהם.
UNICODE_ESCAPES_MISMATCH = "unicode_escapes_mismatch"
EXPECTED_UNICODE_ESCAPES_INVALID = "invalid_expected_unicode_escapes"

#: אותה תבנית **במילים** — לתיאורי הכלים ול-``hint``-ים. במילים ולא כ-escape, כי טקסט
#: שנושא escape עלול להגיע לסוכן כתו, בדיוק מהסיבה שהשער קיים.
UNICODE_ESCAPE_IN_WORDS = "a backslash, u and four hex digits"

#: תנאי הזוגיות **במילים**, לסוכן — בתיאור הפרמטר של ``codekeeper_edit_file`` וב-``hint`` של
#: כל סירוב שבו מה שנספר הוא מה שהגיע (ולא קובץ JSON שמפוענח, שבו לוכסן כטקסט נכתב כשניים).
#: "שני לוכסנים" ולא הכלל המלא: זו הצורה שסוכן כותב כשהוא מנסה לעקוף סירוב, והכלל המלא
#: (מספר זוגי של לוכסנים) כתוב בהערה שמעל ``UNICODE_ESCAPE_RE`` וב-``docs/mcp-server-state.rst``.
DOUBLED_BACKSLASH_IN_WORDS = (
    "Two backslashes and u are not an escape and are not counted; doubling the backslash is "
    "no way through: it is saved doubled"
)

#: מה כל כלי סופר — **הבעלים היחיד** (ההערה שמעל ``UNICODE_ESCAPE_RE``): הגוף של כל handler
#: מעביר את המחרוזות לפי הסדר הזה (:func:`_unicode_escapes_refusal`), וכך הן נקראות בסירוב
#: (``received_in_<שם>``), ב-``hint`` ובתיאור הפרמטר שנבנה מהן ב-``mcp_server/server.py``.
#: ב-``codekeeper_multi_edit_file`` ההצהרה יושבת בכל זוג (``EditPair``), ונספרות שתי
#: המחרוזות של הזוג. כלי כתיבה שאינו כאן רשום בחריגים, עם הסיבה, בשומר המבני
#: ``test_every_write_tool_carries_the_escapes_gate_or_says_why_not`` ב-``tests/test_mcp_server_build.py``.
UNICODE_ESCAPES_COUNTED: dict[str, tuple[str, ...]] = {
    "codekeeper_edit_file": ("old_string", "new_string"),
    "codekeeper_multi_edit_file": ("old_string", "new_string"),
    "codekeeper_save_file": ("code",),
    "codekeeper_append_file": ("content",),
    "codekeeper_create_note": ("content",),
    "codekeeper_create_board_note": ("content",),
    "codekeeper_create_repo_note": ("content",),
    "codekeeper_update_note": ("content",),
    "codekeeper_note_str_replace": ("old_string", "new_string"),
    "codekeeper_comment_note": ("body",),
}


def _counted_strings(names: tuple[str, ...]) -> tuple[str, bool]:
    """שמות המחרוזות כפי שמשפט נוקב בהן, והאם הן רבות — ``("old_string and new_string", True)``."""
    return " and ".join(names), len(names) > 1


def expected_unicode_escapes_rule(names: tuple[str, ...]) -> str:
    """המשפט הראשון של תיאור הפרמטר, **משמות המחרוזות שהכלי סופר** — הכלל כולו, כי לקוח
    שמקצר תיאור פרמטר לכ-120 תווים רואה רק אותו.

    במחרוזת אחת "number" ובשתיים "total": מה שמושווה בשתיים הוא סכום.
    """
    strings, many = _counted_strings(names)
    if many:
        return (
            f"How many Unicode escapes meant as text {strings} hold together; with another "
            "total, nothing is written"
        )
    return (
        f"How many Unicode escapes meant as text {strings} holds; with another number, "
        "nothing is written"
    )


#: המשפט של ``codekeeper_edit_file`` — **נוסח אחד** לפרמטר שלו ולשדה של הזוג ב-``EditPair``.
EXPECTED_UNICODE_ESCAPES_RULE = expected_unicode_escapes_rule(UNICODE_ESCAPES_COUNTED["codekeeper_edit_file"])


def unicode_escapes_mismatch_keys(names: tuple[str, ...]) -> tuple[str, ...]:
    """השדות המספריים של ``unicode_escapes_mismatch``, לכלי שסופר את ``names`` — בסדר הזה.

    **הבעלים של שמות השדות:** הסירוב נבנה מהם (:func:`_mismatched_unicode_escapes`), ה-``hint``
    נוקב בהם, ותיאור הפרמטר ב-``mcp_server/server.py`` מונה אותם. ``received_in_<שם>`` רק
    כשיש יותר ממחרוזת אחת; במחרוזת אחת ``received`` הוא כבר מה שהגיע בה.
    """
    if len(names) > 1:
        return ("expected", "received", *(f"received_in_{name}" for name in names))
    return ("expected", "received")


def _escapes_counted(names: tuple[str, ...]) -> str:
    """מה שכל ``hint`` של השער אומר על המספרים, בשמות המחרוזות שהכלי סופר."""
    strings, many = _counted_strings(names)
    counted = (
        f"expected is the number declared, and received counts, in {strings} as "
        f"{'they' if many else 'it'} reached the tool, every place that holds {UNICODE_ESCAPE_IN_WORDS}"
    )
    if not many:
        return counted
    each = " and ".join(unicode_escapes_mismatch_keys(names)[2:])
    return f"{counted}; {each} say how many arrived in each"


_ESCAPES_SEND_ONCE_MORE = (
    "A client can turn such an escape into its character before the tool sees it, and that "
    "can differ from call to call: if the number you declared is right, send {what} once "
    "more. Refused again: tell the user that this text cannot be written from this client"
)

#: מה עושים אחרי סירוב על מחרוזות שהגיעו בארגומנטים של הקריאה: תנאי הזוגיות, ושליחה אחת נוספת.
_RESEND_THE_CALL = f"{DOUBLED_BACKSLASH_IN_WORDS}. " + _ESCAPES_SEND_ONCE_MORE.format(what="the same call")

#: קוד הסירוב על הצהרה בלי המחרוזת שהיא סופרת — ``.format(<שם המחרוזת>)``. קוד משלו ולא
#: ``unicode_escapes_mismatch``: ה-``hint`` של mismatch אומר לשלוח שוב, וכאן אין מה לשלוח.
#: נקרא על שם הפרמטר החסר, כמו ``context_lines_without_query``.
EXPECTED_UNICODE_ESCAPES_WITHOUT_TEXT = "expected_unicode_escapes_without_{}"


def _declared_without_text(name: str) -> dict[str, Any]:
    """``expected_unicode_escapes`` נשלח, והקריאה אינה נושאת את ``name`` שהוא סופר.

    ב-``codekeeper_update_note`` בלי ``content``, וב-``codekeeper_comment_note`` שסוגר שרשור
    בלי ``body``. נדחה לפני כל קריאה מהמסד, ושום דבר לא נכתב — גם לא השדות האחרים של
    הקריאה, כמו צבע שנשלח איתו: הסוכן התכוון לגוף, והקריאה אינה מה שהתכוון אליו.
    """
    return {
        "ok": False,
        "error": EXPECTED_UNICODE_ESCAPES_WITHOUT_TEXT.format(name),
        "hint": (
            f"expected_unicode_escapes counts the Unicode escapes in {name}, and this call sends no "
            f"{name}: there is nothing to count. Nothing was written. Send the call without "
            f"expected_unicode_escapes, or with the {name} it was meant for"
        ),
    }


def _invalid_expected_unicode_escapes(expected: Any, names: tuple[str, ...]) -> dict[str, Any] | None:
    """סירוב על ``expected_unicode_escapes`` שאינו מספר שלם, 0 ומעלה — או ``None``.

    **קוד משלו ולא ``unicode_escapes_mismatch``**, מאותו נימוק של
    :func:`_invalid_expected_sha256`: ערך פגום שנענה "המספר אינו תואם" היה שולח את
    הסוכן לשלוח שוב את אותו ערך.

    **``bool`` נדחה במפורש.** בפייתון ``True`` הוא ``int``, ו-``True`` שנקרא "escape
    אחד" הוא בדיוק הקריאה השגויה שמעל ``StrictInt``. דרך MCP זה אינו מגיע לכאן — הכלי
    מצהיר ``StrictInt``, וה-SDK דוחה ``true``, ``"2"`` ו-``2.0`` לפני הגוף (נמדד,
    ``pydantic 2.12.3`` ו-``mcp 1.28.1``) — והרשת היא לקורא שעוקף את הסכימה. מספר
    שלילי **כן** מגיע לכאן דרך MCP. בזוג של ``codekeeper_multi_edit_file`` אותו כלל
    יושב במודל (``EditPair``), ונענה ``invalid_edit``.

    ``names`` — המחרוזות שהכלי סופר (``UNICODE_ESCAPES_COUNTED``), כדי שה-``hint`` ינקוב בהן.
    אין תקרה עליונה: מספר גדול ממה שהמחרוזות יכולות להכיל פשוט אינו תואם.
    """
    if expected is None:
        return None
    if isinstance(expected, int) and not isinstance(expected, bool) and expected >= 0:
        return None
    strings, many = _counted_strings(names)
    return {
        "ok": False,
        "error": EXPECTED_UNICODE_ESCAPES_INVALID,
        "hint": f"pass a whole number, 0 or more: how many times {strings} "
        f"{'together hold' if many else 'holds'}, as text, {UNICODE_ESCAPE_IN_WORDS}. Nothing was written",
    }


def _count_unicode_escapes(text: str) -> int:
    """כמה פעמים ``UNICODE_ESCAPE_RE`` נמצאת ב-``text`` — בלי לבנות רשימה של ההתאמות."""
    return sum(1 for _ in UNICODE_ESCAPE_RE.finditer(text))


def _mismatched_unicode_escapes(expected: int | None, strings: dict[str, str]) -> dict[str, int] | None:
    """המספרים של ``unicode_escapes_mismatch`` — או ``None`` כשאין מה לסרב עליו.

    ``strings`` — שם ← טקסט, לכל מחרוזת שהקריאה מתאימה או כותבת, בסדר של
    ``UNICODE_ESCAPES_COUNTED``. ``None`` כשאין הצהרה — אז אין בדיקה — או כשהסכום שהגיע
    הוא זה שהוצהר. **``0`` הוא הצהרה, לא היעדר הצהרה:** "אין כאן אף escape" נבדק כמו כל
    מספר, ולכן ההשוואה היא ל-``None`` ולא לערך שקרי.

    **כל המחרוזות נספרות, והסכום הוא שמושווה** — ההערה שמעל ``UNICODE_ESCAPE_RE``. כשיש
    יותר ממחרוזת אחת, לצד הסכום חוזר מה שהגיע בכל אחת (``received_in_<שם>``): בלי זה סירוב
    אומר שמשהו הומר, ולא איפה. במחרוזת אחת ``received`` הוא כבר זה.

    חוזרים מספרים בלבד, לעולם לא טקסט מהמחרוזות. **המפתחות חוזרים כמילון אחד, שהקורא
    פורש לתוך הסירוב שלו:** הקוראים בונים סירוב בצורות שונות (לזוג יש ``index``), ושדה
    שיתווסף כאן מגיע לכולם בלי שמישהו יזכור להוסיף אותו. ה-``hint`` נוסף אצל הקורא, כי
    מה שעושים אחרי הסירוב תלוי בדרך שבה המחרוזות הגיעו.
    """
    if expected is None:
        return None
    counts = [_count_unicode_escapes(text) for text in strings.values()]
    received = sum(counts)
    if received == expected:
        return None
    values = (expected, received, *counts) if len(counts) > 1 else (expected, received)
    return dict(zip(unicode_escapes_mismatch_keys(tuple(strings)), values, strict=True))


def _unicode_escapes_refusal(tool: str, expected: Any, *texts: str, after: str) -> dict[str, Any] | None:
    """השער של ``tool``: ``invalid_expected_unicode_escapes``, ``unicode_escapes_mismatch`` — או ``None``.

    **הנקודה האחת שכל כלי עם מחרוזות ברמה העליונה עובר בה** — כלי הקבצים וכלי הפתקים.
    ``texts`` הן המחרוזות שהקריאה מתאימה או כותבת, **בסדר של ``UNICODE_ESCAPES_COUNTED[tool]``**,
    ומשם השמות שבסירוב וב-``hint``; מספר אחר של מחרוזות הוא קורא שהפר את החוזה, ונופל
    בקול (``TypeError``) ולא נספר על שמות אחרים. ``codekeeper_multi_edit_file`` אינו עובר
    כאן: ההצהרה שלו יושבת בכל זוג, והסירוב שלו נושא ``index``.

    ``after`` — מה עושים אחרי הסירוב, לפי הדרך שבה הטקסט הגיע: ארגומנטים של הקריאה
    (``_RESEND_THE_CALL``) או העלאה (:func:`_fix_the_uploaded_text`).

    בודק גם את צורת הערך, כך שקורא ששכח לבדוק אותה מוקדם אינו עונה mismatch על ``-1``;
    כלי שקורא מהמסד לפני הספירה — ההעלאה — בודק את הצורה גם לפני הקריאה.
    """
    names = UNICODE_ESCAPES_COUNTED[tool]
    if len(texts) != len(names):
        raise TypeError(f"{tool} counts {names}, and {len(texts)} strings were passed")
    bad = _invalid_expected_unicode_escapes(expected, names)
    if bad is not None:
        return bad
    counts = _mismatched_unicode_escapes(expected, dict(zip(names, texts)))
    if counts is None:
        return None
    return {
        "ok": False,
        "error": UNICODE_ESCAPES_MISMATCH,
        **counts,
        "hint": f"nothing was written: {_escapes_counted(names)}. {after}",
    }


def edit_file(
    backend: Any,
    user_id: int,
    *,
    file_name: str,
    old_string: str,
    new_string: str,
    replace_all: bool = False,
    expected_content_sha256: str | None = None,
    expected_unicode_escapes: int | None = None,
) -> dict[str, Any]:
    """Server-side find-and-replace on the latest version of an existing file.

    The client sends only the changed snippet (old/new) — never the whole file.
    The result goes through the same append-only versioned save path, so the
    pre-edit version stays recoverable via ``list_versions``.

    ``expected_content_sha256`` הוא השער האופטימי המשותף לכלי העריכה — ראו את
    ההערה מעל :func:`_invalid_expected_sha256`. בלעדיו אין שום בדיקה נוספת.

    ``expected_unicode_escapes`` — השער של escape של יוניקוד, בהערה מעל
    ``UNICODE_ESCAPE_RE``. הוא נבדק על הארגומנטים בלבד, ולכן **לפני** הקריאה מהמסד:
    סירוב שלו אינו עולה קריאה, ואינו כותב דבר. גם בלעדיו אין שום בדיקה נוספת.
    """
    name = (file_name or "").strip()
    if not name:
        return {"ok": False, "error": "missing_file_name"}
    if not isinstance(old_string, str) or not isinstance(new_string, str):
        return {"ok": False, "error": "invalid_arguments"}
    bad_expected = _invalid_expected_sha256(expected_content_sha256)
    if bad_expected is not None:
        return bad_expected
    refused = _unicode_escapes_refusal(
        "codekeeper_edit_file", expected_unicode_escapes, old_string, new_string, after=_RESEND_THE_CALL
    )
    if refused is not None:
        return refused
    doc, code = _load_editable(backend, user_id, name)
    if doc is None:
        return {"ok": False, "error": "not_found"}
    if code == "":
        return {"ok": False, "error": "empty_file"}
    changed = _changed_since_read(doc, expected_content_sha256)
    if changed is not None:
        return changed
    max_size = max_code_size()
    new_code, occurrences, err = _apply_edit(
        code, old_string, new_string, bool(replace_all), max_size=max_size
    )
    if err is not None or new_code is None:
        out: dict[str, Any] = {"ok": False, "error": err or "edit_failed"}
        if err == "ambiguous_match":
            out["occurrences"] = occurrences
            out["hint"] = "pass a longer unique old_string, or set replace_all=true"
        if err == "code_too_large":
            out["max"] = max_size
        return out
    res = _resave_edited(
        backend, user_id, name=name, doc=doc, new_code=new_code, tool="codekeeper_edit_file"
    )
    if not res.get("ok"):
        return res
    return _resaved_answer(res, replacements=occurrences)


def append_file(
    backend: Any,
    user_id: int,
    *,
    file_name: str,
    content: str = "",
    expected_content_sha256: str | None = None,
    upload_id: str | None = None,
    expected_unicode_escapes: int | None = None,
) -> dict[str, Any]:
    """Append ``content`` to the end of an existing file (as a new version).

    A newline separator is inserted when the current body doesn't end with one,
    so an appended section always starts on a fresh line.

    ``expected_content_sha256`` — אותו שער כמו ב-:func:`edit_file`.

    ``upload_id`` — הטקסט מהעלאה במקום ``content``, באותו סדר של
    :func:`save_file`; השער רץ בתוך :func:`_resave_edited`, אחרי בדיקת התקרה על
    הקובץ המלא. **כאן החד-פעמיות היא ההבטחה עצמה:** הוספה שנשלחה שוב כי התשובה
    אבדה בדרך נענית ``upload_not_found``, והקובץ מכיל את הטקסט פעם אחת.

    ``expected_unicode_escapes`` — השער של escape של יוניקוד על ``content``, לפני שהקובץ
    נקרא מהמסד; עם ``upload_id`` — על הטקסט שנשלף, באותו סדר של :func:`save_file`.
    """
    name = (file_name or "").strip()
    if not name:
        return {"ok": False, "error": "missing_file_name"}
    bad_count = _invalid_expected_unicode_escapes(
        expected_unicode_escapes, UNICODE_ESCAPES_COUNTED["codekeeper_append_file"]
    )
    if bad_count is not None:
        return bad_count
    upload: _PendingUpload | None = None
    if upload_id is not None:
        if isinstance(content, str) and content != "":
            return _both_sent(_CONTENT_UPLOAD)
        loaded = _load_upload(
            backend, user_id, upload_id, tool="codekeeper_append_file", param=_CONTENT_UPLOAD
        )
        if isinstance(loaded, dict):
            return loaded
        upload = loaded
        content = upload.text
    if not isinstance(content, str) or content == "":
        return {
            "ok": False,
            "error": "empty_content",
            "hint": "send the text in the content parameter, or upload the file first and pass upload_id",
        }
    bad_expected = _invalid_expected_sha256(expected_content_sha256)
    if bad_expected is not None:
        return bad_expected
    refused = _unicode_escapes_refusal(
        "codekeeper_append_file",
        expected_unicode_escapes,
        content,
        after=_RESEND_THE_CALL if upload is None else _fix_the_uploaded_text(upload.param),
    )
    if refused is not None:
        return refused
    doc, code = _load_editable(backend, user_id, name)
    if doc is None:
        return {"ok": False, "error": "not_found"}
    if code == "":
        return {"ok": False, "error": "empty_file"}
    changed = _changed_since_read(doc, expected_content_sha256)
    if changed is not None:
        return changed
    sep = "" if code.endswith("\n") else "\n"
    res = _resave_edited(
        backend,
        user_id,
        name=name,
        doc=doc,
        new_code=code + sep + content,
        tool="codekeeper_append_file",
        consume=None
        if upload is None
        else functools.partial(_consume_upload, backend, user_id, upload, tool="codekeeper_append_file"),
    )
    if not res.get("ok"):
        return res
    return _resaved_answer(res, appended_chars=len(content))


# ---------------------------------------------------------------------------
# ``codekeeper_multi_edit_file`` — כמה עריכות בקובץ אחד, בגרסה אחת.
#
# **הסמנטיקה היא של כמה קריאות עוקבות ל-``codekeeper_edit_file``, מקופלות
# לשמירה אחת:** הזוגות מוחלים בסדר שנשלחו, כל זוג על התוצאה של קודמו, דרך אותו
# :func:`_apply_edit`, ורק בסוף יש :func:`_resave_edited` אחד. "כולם או כלום"
# אינו מנגנון נוסף אלא תוצאה של המבנה: כל התוצאה נבנית בזיכרון, ויש ``insert``
# אחד — זוג שנכשל, או שמירה שמסרבת, משאירים את המסד כמו שהיה.
# ---------------------------------------------------------------------------


def validation_problems(exc: ValidationError) -> list[dict[str, Any]]:
    """מה נכשל ואיפה — בלי להדהד את הערך שנשלח.

    הערך יכול להיות תוכן של קובץ, ו-``str(exc)`` של pydantic **כן** נושא אותו
    (``input_value=...``) — ולכן החריגה עצמה לעולם אינה יוצאת מכאן, רק הרשימה.
    **שתי שכבות, וכל אחת מהן לבדה מספיקה:** ``include_input=False`` מוריד את
    הערך מהרשומות, ומכל רשומה מועתקים רק ``loc`` (אינדקסים ושמות שדות) ו-``msg``
    (סוג הבעיה). נמדד במוטציות: ``include_input=True`` לבדו אינו מדליף, והעברת
    הרשומות כמו שהן, עם הערך, כן. משותף ל-``invalid_item`` של
    ``codekeeper_read_batch`` ול-``invalid_edit`` כאן, כדי ששני הסירובים לא
    יבנו את אותה רשימה בשני נוסחים.
    """
    return [
        {"loc": list(err.get("loc") or ()), "msg": err.get("msg")}
        for err in exc.errors(include_url=False, include_context=False, include_input=False)
    ]


# זוג עריכה אחד — הארגומנטים של ``codekeeper_edit_file`` בלי ``file_name``.
#
# ``extra="forbid"`` ו-``strict=True``, כמו ``SectionItem`` ב-``read_batch``: מפתח זר,
# ``replace_all`` שאינו בוליאני של JSON (``"true"``, ``1``), או מחרוזת שאינה מחרוזת —
# סירוב גלוי שמצביע על הזוג והשדה, ולא קריאה שגויה. זה שונה מהכלל של דגל ברמה העליונה
# (ההערה מעל ``StrictInt``): שם ה-SDK ממיר ``"true"`` לבוליאני בכוונה, וכאן הטיפוס מוצהר
# בתוך אובייקט JSON.
#
# **שטוח בכוונה** — בלי מודל מקונן ובלי ``Enum`` — כדי שהסכימה שלו לא תישא
# ``$defs``/``$ref``, שאף כלי בשרת הזה אינו מפרסם.
#
# **ההסבר כאן ולא ב-docstring, כי ה-docstring מתפרסם.** ``model_json_schema`` מעתיק
# אותו ל-``description`` של הסכימה שהלקוח רואה (נמדד, pydantic 2.12.3), ולכן הוא שורה
# אחת שמיועדת לסוכן, באנגלית כמו שאר תיאורי הכלים.
#
# **``expected_unicode_escapes`` — השער של escape של יוניקוד, לכל זוג בנפרד** (ההערה מעל
# ``UNICODE_ESCAPE_RE``). ``int | None`` ולא ``0`` כברירת מחדל: אפס הוא הצהרה ("אין כאן
# אף escape"), ו"לא נשלח" פירושו שאין בדיקה. ``strict`` של המודל דוחה כאן ``true``,
# ``"2"`` ו-``2.0``, ו-``ge=0`` דוחה מספר שלילי — שניהם כ-``invalid_edit`` עם הזוג והשדה
# (נמדד, ``pydantic 2.12.3``).
class EditPair(BaseModel):
    """One edit: the arguments of codekeeper_edit_file without file_name."""

    model_config = ConfigDict(extra="forbid", strict=True)

    old_string: str
    new_string: str
    replace_all: bool = False
    expected_unicode_escapes: int | None = Field(
        default=None, ge=0, description=f"{EXPECTED_UNICODE_ESCAPES_RULE}."
    )


#: הזוג כפי שהוא נכתב בתיאורים וב-``hint``-ים: השדות מהמודל עצמו, ושדה רשות מסומן
#: ``?``. **נגזר ולא מוקלד** (``prose-restates-code-fact`` ב-amir-bug-patterns): הצורה
#: נכתבה ביד בשלושה מקומות, ושדה שנוסף למודל היה נשאר מחוץ לשלושתם.
#: ``FieldInfo.is_required`` — ``pydantic/fields.py``, 2.12.3.
EDIT_PAIR_SHAPE = (
    "{"
    + ", ".join(
        name if field.is_required() else f"{name}?"
        for name, field in EditPair.model_fields.items()
    )
    + "}"
)


#: המאמת של הרשימה כולה, בקריאה אחת — ולכן ``loc`` של כל שגיאה נפתח באינדקס
#: הזוג, וכל הבעיות המבניות חוזרות בתשובה אחת.
#:
#: **נבנה בייבוא, ונבדק במקור שהשימוש הראשון אינו בונה דבר לא מוגן** (K15). ב-
#: ``pydantic 2.12.3`` הבנאי קורא ל-``_init_core_attrs(force=False)``, ובלי
#: ``defer_build`` בונה שם את ה-validator ומסמן ``pydantic_complete``, ו-
#: ``validate_python`` רק קורא לו (``pydantic/type_adapter.py``). ב-``pydantic-core
#: 2.41.4`` השדה העצל היחיד במסלול הזה הוא השם של ``ListValidator``, ‏
#: ``OnceLock<String>`` שנבנה ב-``get_or_init`` (``src/validators/list.rs``) — ו-
#: ``OnceLock`` של Rust מבטיח שרק מאתחל אחד רץ גם כשכמה חוטים ניגשים יחד.
#: ב-``model.rs``, ‏``model_fields.rs``, ‏``string.rs`` ו-``bool.rs`` אין מצב עצל.
_EDITS_ADAPTER: TypeAdapter[list[EditPair]] = TypeAdapter(list[EditPair])

#: הסכימה שהלקוח רואה לזוג — **נגזרת מהמודל שהגוף מאמת לפיו**, כך שהחוזה
#: המוצהר והאכיפה אינם יכולים להיפרד (כמו ``ITEM_JSON_SCHEMA`` ב-``read_batch``).
EDIT_PAIR_JSON_SCHEMA: dict[str, Any] = EditPair.model_json_schema()

#: כמה זוגות קריאה אחת נושאת. **נדחה ולא נחתך** (``too_many_edits``): באץ' שנחתך
#: היה מחיל חלק מהעריכות ומדווח הצלחה — בדיוק החצי-מוחל שהכלי בא למנוע.
#:
#: **למה 50.** העבודה על כל זוג היא ``count`` ו-``replace`` על מחרוזת בזיכרון של
#: עד ``max_code_size()`` תווים — לינארית במספר הזוגות ובגודל הקובץ — ותקרת גוף
#: הבקשה (``limits.request_bytes_for``) כבר חוסמת את הקלט עצמו. הדיווח שהוליד את
#: הכלי היה ארבע עריכות לעדכון לוגי אחד; 50 גבוה מכל עדכון כזה, ונמוך מספיק
#: שאיש לא יבנה על הכלי מסלול כתיבה מלא. גם הצמיחה בין הזוגות חסומה: כל זוג
#: נבדק מול ``max_code_size()`` לפני שהתוצאה שלו נבנית (:func:`_apply_edit`).
#:
#: **ובמגבלת הקצב הקריאה שוקלת 1, לא מספר הזוגות** — בניגוד ל-
#: ``codekeeper_read_batch``, שנשקל כמספר הפריטים כי כל פריט שם הוא קריאה ופרסור.
#: כאן יש קריאה אחת מהמסד ושמירה אחת, והזוגות הם פעולות מחרוזת. לכן אין לכלי
#: הזה ענף ב-``AdminAwareFastMCP.call_tool``.
MAX_EDIT_PAIRS = 50

#: שם הכלי, כפי שהוא נרשם בשורות הלוג של השמירה ושל ההעלאה.
_MULTI_EDIT_TOOL = "codekeeper_multi_edit_file"

#: מה שכל סירוב של זוג אומר, מעבר לקוד שלו — ואחריו איך שולחים שוב, לפי הדרך שבה
#: הזוגות הגיעו: ב-``edits`` שולחים שוב את הבאץ'; העלאה אי אפשר לתקן, רק להעלות חדשה.
_NOTHING_WRITTEN = "nothing was written: the batch is all or nothing. "
_RESEND_THE_BATCH = "Fix this pair and send the whole batch again"
_UPLOAD_THE_EDITS_AGAIN = _upload_again(_EDITS_UPLOAD)

# ---------------------------------------------------------------------------
# ``edits_upload_id`` — רשימת הזוגות כקובץ JSON שעלה ב-``PUT /api/agent/upload``.
#
# **מה זה סוגר.** ``edits`` הוא רשימה, ולכן נשאר ב-``pre_parse_json`` של ה-SDK
# (ההערה בחתימת הכלי ב-``mcp_server/server.py``): רשימה שהלקוח שלח כמחרוזת JSON
# מפוענחת שם. המחרוזות שבתוך הזוגות עוברות אז שני פענוחי JSON — של התעבורה ושל
# ``pre_parse_json`` — וכשהרשימה נשלחה כמערך, אחד. נמדד דרך ``call_tool`` וגם דרך
# ``POST /mcp`` על ``mcp 1.28.1``, עם ``new_string`` שנכתב לוכסן-לוכסן-``u200F``:
# מערך ← ששת התווים; מחרוזת עם escape כפול ← ששת התווים; מחרוזת עם escape יחיד ←
# התו U+200F עצמו. השרת דטרמיניסטי לכל צורה, ואינו יכול לדעת איזו מהן הלקוח שלח
# ולמה המודל התכוון — ואסור לו לנחש. קובץ שעולה כבתים אינו עובר באף אחת מהשכבות
# האלה: נשאר פענוח JSON אחד, כאן, וכותב הקובץ יודע בדיוק מהו.
# ``tests/test_mcp_uploads.py`` מקבע את שלוש הצורות ואת הפענוח היחיד.
#
# **הפענוח היחיד אינו מייתר את ה-escape של JSON.** הקובץ הוא JSON, ולכן לוכסן
# מילולי נכתב בו כשני לוכסנים. מי שכותב לוכסן יחיד לפני ``u200F`` מקבל את התו —
# דטרמיניסטי, ושגוי אם התכוון לטקסט. תיאור הפרמטר אומר זאת.
# ---------------------------------------------------------------------------

#: מה שקובץ הזוגות צריך להיות — משפט אחד לכל הסירובים של :func:`_edits_from_upload`.
_EDITS_UPLOAD_SHAPE = (
    f"The uploaded file must be JSON: one array of {EDIT_PAIR_SHAPE} "
    "objects, UTF-8 without a byte-order mark. Nothing was written. "
    + _UPLOAD_THE_EDITS_AGAIN
)


def _invalid_edits_upload(problem: str, **position: int) -> dict[str, Any]:
    """הסירוב על קובץ זוגות שאינו מערך JSON. ``position`` — מספרים בלבד, לעולם לא טקסט מהקובץ."""
    return {
        "ok": False,
        "error": "invalid_edits_upload",
        **position,
        "hint": f"{problem} {_EDITS_UPLOAD_SHAPE}",
    }


def _edits_from_upload(text: str) -> list[Any] | dict[str, Any]:
    """הרשימה שבקובץ הזוגות, או הסירוב ``invalid_edits_upload`` — לעולם לא שניהם.

    **JSON מפוענח כאן פעם אחת בדיוק** — ההערה שמעל. מה שחוזר הוא רשימה כמו זו
    שמגיעה ב-``edits``, ומכאן אותו קוד מאמת אותה (:func:`refuse_edits`,
    ``_EDITS_ADAPTER``): אין כאן שום ולידציה של הזוגות עצמם.

    ``dict`` שחוזר מכאן הוא תמיד הסירוב: קובץ שהוא אובייקט JSON נענה באותו סירוב,
    ואינו מוחזר.

    **מה נתפס, ולמה בדיוק זה** (R10 ב-amir-bug-patterns — לא ``except Exception``). בתוך
    ה-``try`` יש רק ``json.loads`` על ``str``, ושלוש החריגות הן שלוש הדרכים שבהן
    הוא אומר "זה אינו JSON שאני מפענח" — נמדד בחוט עובד ב-CPython 3.11.18, 3.12.3
    ו-3.13.18:

    * ``json.JSONDecodeError`` — טקסט שאינו JSON; גם קובץ שנפתח ב-BOM, שהראוט שומר
      כתו (``loads`` ב-``Lib/json/__init__.py``: "Unexpected UTF-8 BOM"). נושאת
      ``lineno``, ``colno`` ו-``pos``, ורק הם יוצאים: ``msg`` נושא בפענוח של פייתון
      טהור תו מהקובץ (``"Invalid control character {0!r} at"`` ב-``Lib/json/decoder.py``).
    * ``ValueError`` שאינה ``JSONDecodeError`` — מספר שלם ארוך מתקרת ההמרה של
      פייתון (``sys.get_int_max_str_digits()``; 4,300 ספרות בשלוש הגרסאות שנמדדו).
      אין לה מיקום.
    * ``RecursionError`` — קינון עמוק מתקרת הרקורסיה. זוג חוקי יושב בעומק 2.

    ``TypeError`` — ``text`` שאינו מחרוזת — אינה נתפסת: זה חוזה שנשבר, לא קובץ פגום.
    """
    try:
        decoded = json.loads(text)
    except json.JSONDecodeError as exc:
        return _invalid_edits_upload(
            "The uploaded file is not valid JSON: line and column (1-based, in characters; "
            "position is the 0-based offset) are where the parser stopped. A backslash meant "
            "as text is written as two backslashes in JSON.",
            line=exc.lineno,
            column=exc.colno,
            position=exc.pos,
        )
    except (ValueError, RecursionError):
        return _invalid_edits_upload(
            "The uploaded file could not be parsed as JSON: it nests too deep, or holds a "
            "number too long to convert."
        )
    if not isinstance(decoded, list):
        return _invalid_edits_upload("The uploaded file is JSON, but not an array.")
    return decoded


def _fix_the_upload(refusal: dict[str, Any]) -> dict[str, Any]:
    """סירוב על **מבנה** הרשימה שבאה מהעלאה — עם מה שעושים איתו.

    ``missing_edits``, ``too_many_edits`` ו-``invalid_edit`` אינם נושאים ``hint``
    כשהרשימה הגיעה ב-``edits``: שם הסוכן שולח שוב את אותו ארגומנט, מתוקן. העלאה אי
    אפשר לתקן, ולכן הסירוב אומר זאת — אחרת הסוכן שולח שוב את אותו מזהה ומקבל את
    אותה תשובה.
    """
    return {**refusal, "hint": f"{_NOTHING_WRITTEN}{_UPLOAD_THE_EDITS_AGAIN}"}


def refuse_edits(edits: list[Any]) -> dict[str, Any] | None:
    """הסירוב של הקריאה כולה על אורך הרשימה — או ``None``.

    אותה צורה כמו ``refuse_items`` של ``codekeeper_read_batch``: רשימה ריקה היא
    סירוב ולא באץ' ריק שהצליח, ורשימה מעל התקרה נדחית ולא נחתכת.
    """
    if not edits:
        return {"ok": False, "error": "missing_edits"}
    if len(edits) > MAX_EDIT_PAIRS:
        return {"ok": False, "error": "too_many_edits", "count": len(edits), "max": MAX_EDIT_PAIRS}
    return None


def _pair_refusal(
    index: int,
    err: str | None,
    occurrences: int,
    *,
    old_string: str,
    stored: str,
    max_size: int,
    uploaded: bool,
) -> dict[str, Any]:
    """הסירוב של זוג שנכשל: הקוד של ``codekeeper_edit_file``, ``index``, והסבר.

    ב-``no_match`` וב-``ambiguous_match`` שני מספרים, ולעולם לא טקסט:
    ``occurrences`` — כמה פעמים ``old_string`` נמצא בטקסט **אחרי** הזוגות
    שלפניו, ו-``occurrences_in_stored_version`` — כמה פעמים בגרסה כפי שנשמרה.
    כשהם שונים, זוג קודם בבאץ' שינה את מה שהזוג הזה מחפש, וזה המקרה שסוכן יוצר
    בטעות: הוא מקבל "לא נמצא" על מחרוזת שהוא בטוח שקיימת. ה-``count`` הנוסף רץ
    רק כאן, במסלול הכשל.

    ``uploaded`` — הזוגות באו מ-``edits_upload_id``, ולכן "שלח שוב את הבאץ'" אינו
    מה שהסוכן יכול לעשות: ההעלאה נשארת כמו שהיא, והוא מעלה קובץ מתוקן.
    """
    out: dict[str, Any] = {"ok": False, "error": err or "edit_failed", "index": index}
    hint = _NOTHING_WRITTEN + (_UPLOAD_THE_EDITS_AGAIN if uploaded else _RESEND_THE_BATCH)
    if err in ("no_match", "ambiguous_match"):
        in_stored = stored.count(old_string)
        out["occurrences"] = occurrences
        out["occurrences_in_stored_version"] = in_stored
        if occurrences != in_stored:
            hint += (". An earlier pair in this batch changed the text this pair looks for: "
                     "occurrences counts the text after the pairs before it, "
                     "occurrences_in_stored_version the file as stored")
        if err == "ambiguous_match":
            hint += ". Pass a longer unique old_string, or set replace_all=true on this pair"
    if err == "code_too_large":
        out["max"] = max_size
    out["hint"] = hint
    return out


def multi_edit_file(
    backend: Any,
    user_id: int,
    *,
    file_name: str,
    edits: list[Any],
    expected_content_sha256: str | None = None,
    edits_upload_id: str | None = None,
) -> dict[str, Any]:
    """Several exact find-and-replace edits on one existing file, saved as ONE new version.

    **הסדר, וזו כל ההכרעה:** כל מה שזול ומקומי רץ **לפני** הקריאה של הקובץ מהמסד —
    ``missing_file_name``, אורך הרשימה, המבנה של **כל** הזוגות, השער של escape של
    יוניקוד בכל זוג שהצהיר ``expected_unicode_escapes`` (ההערה מעל ``UNICODE_ESCAPE_RE``),
    והצורה של ``expected_content_sha256`` — כך שקלט פגום אינו עולה קריאה, וזוג פגום
    במקום השלישי נענה מיד, לפני שזוג ראשון מוחל. אחרי הקריאה: ``not_found``,
    ``empty_file``, השער (צריך את התוכן), הזוגות בסדרם, ושמירה אחת. אותו סדר
    כמו ב-:func:`edit_file`.

    ``edits`` שאינו רשימה אינו נענה כאן: הסכימה של הכלי מבטיחה רשימה, וה-SDK
    דוחה כל דבר אחר לפני שהגוף רץ — כמו ``items`` של ``codekeeper_read_batch``.
    גם "לא נשלח" מגיע לכאן כרשימה ריקה, מברירת המחדל של הסכימה, ולא כ-``None``.

    ``edits_upload_id`` — הרשימה מקובץ JSON שהועלה במקום ``edits``, **באותו מסלול
    ולא במסלול שני**, בתבנית של :func:`append_file`: בדיוק אחד מהשניים ←
    :func:`_load_upload` (צורת המזהה, שליפה, שלמות — בלי לצרוך) ← פענוח ה-JSON,
    פעם אחת (:func:`_edits_from_upload`) ← ומכאן הקוד שלמעלה כמו שהוא, על הרשימה
    שפוענחה ← והשער :func:`_consume_upload` בתוך :func:`_resave_edited`, אחרי כל
    הבדיקות ורגע לפני השמירה. לכן כל סירוב שלפני השער — זוג פגום, ``no_match``,
    ``not_found``, ``conflict`` — משאיר את ההעלאה חיה, וכשל של השמירה עצמה שורף
    אותה ואומר זאת (``upload_consumed``). ההעלאה היא שנקראת מהמסד לפני בדיקות
    הרשימה, כי הרשימה בתוכה; הקובץ עצמו עדיין נקרא רק אחריהן. למה הפרמטר קיים —
    בהערה שמעל :func:`_edits_from_upload`.
    """
    name = (file_name or "").strip()
    if not name:
        return {"ok": False, "error": "missing_file_name"}
    if not isinstance(edits, list):
        raise TypeError("edits must be a list; the tool's schema guarantees one")
    upload: _PendingUpload | None = None
    if edits_upload_id is not None:
        if edits:
            return _both_sent(_EDITS_UPLOAD)
        loaded = _load_upload(
            backend, user_id, edits_upload_id, tool=_MULTI_EDIT_TOOL, param=_EDITS_UPLOAD
        )
        if isinstance(loaded, dict):
            return loaded
        upload = loaded
        decoded = _edits_from_upload(upload.text)
        if isinstance(decoded, dict):
            return decoded
        edits = decoded
    refusal = refuse_edits(edits)
    if refusal is not None:
        return refusal if upload is None else _fix_the_upload(refusal)
    try:
        pairs = _EDITS_ADAPTER.validate_python(edits)
    except ValidationError as exc:
        problems = validation_problems(exc)
        # ``loc`` של כל בעיה נפתח באינדקס הזוג (הרשימה אומתה כולה); ``index`` הוא
        # הזוג הראשון שנכשל, כמו בסירוב של זוג שלא התאים.
        refusal = {
            "ok": False,
            "error": "invalid_edit",
            "index": min(problem["loc"][0] for problem in problems),
            "problems": problems,
        }
        return refusal if upload is None else _fix_the_upload(refusal)
    # זוג שאחת המחרוזות שלו אינה טקסט ש-UTF-8 יכול לקודד: אותו סירוב של זוג פגום, עם
    # ``index`` והשדה, לפני שהקובץ נקרא ולפני השער. :func:`_resave_edited` היה דוחה את
    # התוצאה ממילא (``invalid_utf8``), אבל בלי לומר איזה זוג מתוך חמישים.
    not_text = [
        {"loc": [index, field], "msg": f"The string holds {_LONE_SURROGATE}"}
        for index, pair in enumerate(pairs)
        for field in ("old_string", "new_string")
        if not utf8_encodable(getattr(pair, field))
    ]
    if not_text:
        refusal = {
            "ok": False,
            "error": "invalid_edit",
            "index": not_text[0]["loc"][0],
            "problems": not_text,
        }
        return refusal if upload is None else _fix_the_upload(refusal)
    # השער של escape של יוניקוד, לכל זוג שהצהיר מספר — על הארגומנטים בלבד, ולכן לפני
    # שהקובץ נקרא ולפני השער של ההעלאה. הזוג הראשון שאינו תואם, עם ``index``, כמו כל
    # סירוב של זוג. מה שעושים אחריו תלוי בדרך שבה הזוגות הגיעו: רשימה שנשלחה ב-``edits``
    # עברה בלקוח, ושליחה נוספת יכולה להגיע אחרת; קובץ שהועלה מפוענח כאן פעם אחת, ולכן
    # אותו קובץ ייענה תמיד אותו דבר — מתקנים אותו ומעלים שוב.
    pair_strings = UNICODE_ESCAPES_COUNTED[_MULTI_EDIT_TOOL]
    for index, pair in enumerate(pairs):
        counts = _mismatched_unicode_escapes(
            pair.expected_unicode_escapes, dict(zip(pair_strings, (pair.old_string, pair.new_string)))
        )
        if counts is None:
            continue
        if upload is None:
            # "as a JSON array": רשימה שנשלחה כמחרוזת מפוענחת פעמיים, וזו סיבה שנייה —
            # עקבית, לא מקרית — לכך שה-escape הגיע כתו (ההערה מעל ``_edits_from_upload``).
            after = f"{DOUBLED_BACKSLASH_IN_WORDS}. " + _ESCAPES_SEND_ONCE_MORE.format(
                what="the whole batch, as a JSON array,"
            )
        else:
            # בלי ``DOUBLED_BACKSLASH_IN_WORDS``: בקובץ ה-JSON לוכסן כטקסט **נכתב** כשניים, ומה
            # שנספר הוא המחרוזת אחרי הפענוח. "להכפיל את הלוכסן" הוא כאן הדרך הנכונה, לא עיקוף.
            after = (
                "The uploaded file is decoded exactly once, so there a backslash meant as "
                f"text is written as two backslashes. {_UPLOAD_THE_EDITS_AGAIN}"
            )
        return {
            "ok": False,
            "error": UNICODE_ESCAPES_MISMATCH,
            "index": index,
            **counts,
            "hint": f"{_NOTHING_WRITTEN}In this pair {_escapes_counted(pair_strings)}. {after}",
        }
    bad_expected = _invalid_expected_sha256(expected_content_sha256)
    if bad_expected is not None:
        return bad_expected
    doc, stored = _load_editable(backend, user_id, name)
    if doc is None:
        return {"ok": False, "error": "not_found"}
    if stored == "":
        return {"ok": False, "error": "empty_file"}
    changed = _changed_since_read(doc, expected_content_sha256)
    if changed is not None:
        return changed
    max_size = max_code_size()
    code = stored
    replacements = 0
    for index, pair in enumerate(pairs):
        new_code, occurrences, err = _apply_edit(
            code, pair.old_string, pair.new_string, pair.replace_all, max_size=max_size
        )
        if err is not None or new_code is None:
            return _pair_refusal(
                index, err, occurrences, old_string=pair.old_string, stored=stored,
                max_size=max_size, uploaded=upload is not None,
            )
        code = new_code
        # החלפות בפועל ולא זוגות: זוג עם ``replace_all`` שפגע בשבעה מופעים תורם
        # שבעה — בדיוק כמו ``replacements`` של ``codekeeper_edit_file``.
        replacements += occurrences
    res = _resave_edited(
        backend,
        user_id,
        name=name,
        doc=doc,
        new_code=code,
        tool=_MULTI_EDIT_TOOL,
        consume=None
        if upload is None
        else functools.partial(_consume_upload, backend, user_id, upload, tool=_MULTI_EDIT_TOOL),
    )
    if not res.get("ok"):
        return res
    return _resaved_answer(res, edits_applied=len(pairs), replacements=replacements)


def update_file_description(
    backend: Any, user_id: int, *, file_name: str, description: str
) -> dict[str, Any]:
    """Replace an existing file's ``description`` — **no new version is written**.

    Unlike :func:`edit_file` and :func:`append_file`, which round-trip the body
    through the versioned save path, this is a metadata ``$set`` on the file's
    latest version. Three consequences the caller has to know, and the tool
    description says all three out loud:

    - No version is created, so ``codekeeper_list_versions`` will not show this
      change and the call itself keeps **no copy of the previous description**.
      It is returned in the response for that reason: an earlier version carries
      the same text only if the description reached the latest version by being
      copied from it, and one set on the latest version itself survives only in
      the response.
    - Earlier versions keep the description each one carried. Reading one back
      by number returns what it carried at the time.
    - The file's content and version number do not move.

    **It also stamps the description as checked.** The write sets
    ``description_set_at_version`` to the version being updated, which is
    what resets ``description_age_versions`` to 0 — even when the text
    sent is identical to the one stored. That is deliberate: calling this
    tool means someone compared the description against the current
    content, which is exactly what the age is a proxy for. An edit
    carrying the description forward makes no such claim, and there the
    stamp stays where it was. The reply says ``unchanged: true`` when the
    text did not move, so "only the stamp changed" is visible rather than
    inferred. Clearing the description removes the stamp instead of
    zeroing it — a file with no description has no age.

    **The length ceiling is enforced in the write, not here** (#3489). It is
    ``FILE_DESCRIPTION_MAX_CHARS`` in ``file_description.py``, and
    ``update_file_metadata_in`` refuses a longer description as
    ``description_too_long`` with ``max_chars`` and ``actual_chars`` — **unless it
    is the text already stored**, which passes at any length and resets the
    stamp like any identical text does. "Already stored" has to be decided
    against the document being updated, in the same atomic write, so it cannot
    be decided here; this handler only adds the ``message`` that names the unit
    (:func:`_over_the_description_ceiling`), the half the agent was missing.

    Rejecting rather than clipping is the same call :func:`_note_content_error`
    makes: an agent does not see the stored result, so a silent truncation is
    data loss it will never learn about.
    """
    name = (file_name or "").strip()
    if not name:
        return {"ok": False, "error": "missing_file_name"}
    # mypy מסמן את השורה הבאה ``unreachable``, כי החתימה מצהירה ``str``.
    # הבדיקה נשארת מאותה סיבה שהיא נשארת ב-:func:`edit_file` וב-
    # :func:`append_file` — ושם היא מייצרת בדיוק את אותה הערה: ההצהרה
    # אינה אכיפה בזמן ריצה, והערך מגיע מחוץ לתהליך
    # (``bugbot-rules/external-input-isinstance.md``). כאן היא גם מגנה
    # קונקרטית על ה-``.strip()`` שמיד אחריה, שהיה זורק ``AttributeError``
    # במקום להחזיר קוד שגיאה.
    if not isinstance(description, str):
        return {"ok": False, "error": "invalid_description"}
    # ``strip`` בלבד, ובמכוון לא יותר: זו בדיוק הנורמליזציה שהראוט בוובאפ
    # מפעיל, ותיאור שנכתב בשני הערוצים צריך להיראות אותו דבר. מחרוזת ריקה
    # אחרי ה-strip היא בקשה תקפה — "נקה את התיאור" — ולא שגיאה.
    cleaned = description.strip()
    res = backend.update_file_description(
        user_id, file_name=name, description=cleaned
    )
    if not isinstance(res, dict) or not res.get("ok"):
        # ערוץ הכשל של מסלול הכתיבה הוא ערך ההחזרה ולא חריגה, ולכן הבדיקה
        # הזו היא מה שמפריד בין "עודכן" לבין "לא נזרקה חריגה"
        # (``CRITICAL-PATTERNS.md`` K11). ``isinstance`` כלול כי backend
        # שמחזיר ``None`` היה עובר ``.get`` בחריגה ולא בקוד שגיאה.
        if not isinstance(res, dict):
            return {"ok": False, "error": "update_failed"}
        if res.get("error") == "description_too_long":
            # המספרים מהכתיבה עצמה; ההודעה — היחידה, שהסוכן לא יכול לנחש.
            return {**res, "message": "Nothing was written: the description is "
                    + _over_the_description_ceiling(res) + "."}
        return res
    previous_description = (res.get("previous") or {}).get("description")
    return {
        "ok": True,
        "file_name": res.get("file_name") or name,
        # מספר הגרסה מוחזר כדי לומר במפורש שהוא **לא** זז. הוא נקרא
        # מהמסמך שנכתב, לא מהבקשה.
        "version": res.get("version"),
        "previous_description": previous_description,
        "description": cleaned,
        "version_created": False,
        # **הקריאה הזו מסמנת את התיאור כנבדק, גם כשהטקסט לא זז.** היא
        # מאפסת את ``description_age_versions``, כי היא אישור מפורש
        # שהתיאור הושווה לתוכן הנוכחי — בניגוד להעתקה האוטומטית שעריכה
        # עושה, שאינה אומרת דבר על התוכן. ``unchanged`` קיים כדי שההבדל
        # יהיה גלוי: ``true`` פירושו ששום דבר לא השתנה **מלבד** החותמת,
        # ולא שהקריאה לא עשתה כלום.
        #
        # ההשוואה היא מול הערך שנקרא מהמסמך שנכתב, ולא מול מה שהקורא
        # חשב שכתוב שם.
        "unchanged": previous_description == cleaned,
    }


# -- sticky notes ----------------------------------------------------------

MAX_NOTES_PER_SCOPE = 200
MAX_ANCHOR_TEXT = 256
MAX_NOTE_LINE = 1_000_000
#: ברירת המחדל היא **המזהה** ולא ה-``hex``. הגוון עצמו חי ב-
#: ``sticky_notes_target.NOTE_COLORS``, ולכן החלפתו אינה נוגעת כאן.
DEFAULT_NOTE_COLOR = DEFAULT_NOTE_COLOR_ID
# sentinel של הוובאפ לפתק "צף": בלעדיו ה-JS מעגן פתק חדש אוטומטית לשורה הקרובה
NOTE_FLOATING_ANCHOR = "__floating__"

_NOTE_ID_RE = re.compile(r"^[0-9a-fA-F]{24}$")


def _clean_note_id(note_id: Any) -> str | None:
    """מזהה פתק בצורתו **הקנונית** — או ``None`` כשאינו בצורת ObjectId.

    ``_NOTE_ID_RE`` מקבל גם הקסה גדולה, ו-``str(ObjectId)`` היא תמיד קטנה —
    וזו הצורה ש-``sticky_note_versions.note_id`` מחזיק. מזהה שהוקלד באותיות
    גדולות עבר את השער, מצא את הפתק (``ObjectId`` סלחני) ואז חיפש היסטוריה
    שלעולם לא תימצא: ``version_not_found`` על גרסה שקיימת (נתפס בסקירה של
    #3456). אותה מלכודת בדיוק של ``_canonical_board_id`` ב-backend, ומאותו
    נימוק — ולכן שער אחד לכל כלי שמקבל ``note_id``, ולא ``.match`` בכל אחד.
    """
    nid = str(note_id or "").strip()
    if not _NOTE_ID_RE.match(nid):
        return None
    return nid.lower()


def _note_color_or_error(color: str | None, *, default: str | None) -> Any:
    """הצבע לכתיבה, או **תשובת שגיאה** כשסופק ערך שאי אפשר לפענח.

    עד כאן ערך לא תקין נבלע: ביצירה הוא הוחלף בברירת המחדל, ובעדכון הוא
    נשמט — ובשני המקרים הסוכן קיבל ``ok``. סוכן שמקבל ``ok`` על צבע שלא
    הוחל **מדווח למשתמש דבר לא נכון**, וזה בדיוק סוג האישור השקרי
    ש-``CRITICAL-PATTERNS`` K11 מתאר: ערוץ הכשל היה קיים, ואיש לא קרא בו.

    **ההבחנה היא בין "לא ביקשתי צבע" לבין "ביקשתי צבע שאינו קיים".**
    ``None`` ומחרוזת ריקה (או רווחים בלבד) הם הראשון, ולכן נופלים
    ל-``default`` בשקט — זה אינו בקשה שנכשלה. כל ערך אחר שאינו נפתר הוא
    השני, והוא חוזר כשגיאה **עם רשימת המזהים התקינים**, כדי שהסוכן יוכל
    לתקן בניסיון הבא במקום לנחש.

    הצורה זהה ל-``invalid_mode`` שלצידה — ``error`` עם ``allowed`` —
    ולא שם חדש לאותו סוג תשובה.

    :returns: מחרוזת הצבע, ``default``, או מילון שגיאה. הקורא מזהה את
        השלישי ב-``isinstance(..., dict)`` ומחזיר אותו מיד.
    """
    from sticky_notes_target import NOTE_COLOR_ORDER

    if not isinstance(color, str) or not color.strip():
        return default
    resolved = resolve_note_color(color, default=None)
    if not resolved:
        return {"ok": False, "error": "invalid_color", "allowed": list(NOTE_COLOR_ORDER)}
    return resolved


#: הסירוב על ``decided_without_you=false``. **רק המשתמש מכבה את החותמת "הוחלט בלעדיך"**, ידנית מהממשק, אחרי שטיפל
#: בהחלטות — סוכן שהיה מכבה אותה היה מסיר את הסימן בדיוק מההחלטות שהמשתמש עוד לא ראה. התיאור של הפרמטר
#: (``server._DECIDED_WITHOUT_YOU_PARAM_DOC``) נבנה מהקבוע הזה.
DECIDED_WITHOUT_YOU_USER_ONLY = "decided_without_you_user_only"

_DECIDED_WITHOUT_YOU_USER_ONLY_HINT = (
    "Only the user turns the decided-without-you stamp off, by hand in the web UI, once they have "
    "handled the decisions. Send decided_without_you=true to light it, or leave it out."
)


def _decision_stamp_request(value: Any) -> tuple[bool, dict[str, Any] | None]:
    """``decided_without_you`` כמו שהגיע לכלי — ``(להדליק?, סירוב)``.

    ``None`` — לא נשלח: לא מדליקים ולא נוגעים. **רק ``True`` ממש מדליק** (כמו ``is_admin is True`` בשער של פתקי
    הריפו): דרך הכלי pydantic כבר המיר ``"true"`` ו-``1`` ל-``True``, ומי שקורא ל-handler ישירות ושולח ערך אחר אינו
    "מדליק". כל ערך אחר — ``False`` ומעלה — נדחה ב-:data:`DECIDED_WITHOUT_YOU_USER_ONLY`, **לפני כל קריאה וכתיבה**,
    ושום שדה אחר מאותה קריאה לא נכתב: כיבוי בידי סוכן אינו "בקשה ריקה" שאפשר להתעלם ממנה.
    """
    if value is None:
        return False, None
    if value is True:
        return True, None
    return False, {
        "ok": False, "error": DECIDED_WITHOUT_YOU_USER_ONLY, "hint": _DECIDED_WITHOUT_YOU_USER_ONLY_HINT,
    }


def _stamp_kwargs(light: bool) -> dict[str, Any]:
    """הארגומנט של ה-backend — **רק כשמדליקים.** בלי הדלקה הקריאה ל-backend זהה לזו שלפני שהחותמת נוספה, ולכן
    backends מוחלפים (הדמויות בטסטים, שהחתימה שלהן צרה) ממשיכים לקבל בדיוק את מה שקיבלו. ``ProductionBackend``
    מקבל את הפרמטר בכל מתודת כתיבה, עם ברירת מחדל ``False``."""
    return {"decided_without_you": True} if light else {}


def _note_content_error(content: Any) -> dict[str, Any] | None:
    """The refusal for a note body sent to be written — or ``None``: then it is
    saved **exactly as sent**.

    **No cleaning, the same rule as files** (``docs/quality/code-normalization.md``).
    Until October 2026 every body went through ``html.unescape``, CRLF folding,
    control-character removal and ``.strip()``, so ``&amp;`` typed by the user was
    stored as ``&`` and ``&copy=`` inside a URL became ``©=``. The escape belongs
    to whoever displays the text.

    **Emptiness is judged on a stripped copy, and the original is what is stored.**
    A body of whitespace only is still refused (``empty_content``), but leading
    and trailing whitespace of a real body is kept. The length is measured on what
    is stored, not on the copy.

    Rejecting rather than clipping: an agent does not see the stored result, so a
    silent truncation is data loss it will never learn about.
    """
    if not isinstance(content, str):
        # Through MCP this never happens: FastMCP validates ``content: str`` against
        # the tool signature before the handler runs, and refuses a number, an
        # object or ``null`` (mcp 1.28.1, ``func_metadata.call_fn_with_arg_validation``;
        # measured). The check is for a direct caller of the handler, which would
        # otherwise fail on ``.strip()`` — and it answers with the webapp's code.
        return {"ok": False, "error": "invalid_content"}
    if not content.strip():
        return {"ok": False, "error": "empty_content"}
    if len(content) > MAX_NOTE_CONTENT:
        return {"ok": False, "error": "content_too_long", "max": MAX_NOTE_CONTENT}
    return None


def _valid_note_line(line: Any) -> int | None:
    """Coerce a 1-indexed source line; None on invalid."""
    try:
        line_i = int(line)
    except (TypeError, ValueError):
        return None
    if not 1 <= line_i <= MAX_NOTE_LINE:
        return None
    return line_i


def _clean_anchor_text(anchor_text: Any) -> str | None:
    # בדיוק מה שהוובאפ עושה: ``strip`` וקיטום קוסמטי — זו תווית ולא תוכן משתמש
    # שאסור לאבד. בלי פענוח: עד אוקטובר 2026 עברה כאן ``html.unescape``.
    text = anchor_text.strip() if isinstance(anchor_text, str) else ""
    return text[:MAX_ANCHOR_TEXT] or None


def list_notes(
    backend: Any, user_id: int, *, file_name: str, include_content: bool = True
) -> dict[str, Any]:
    """List the user's sticky notes attached to ``file_name`` (read-only).

    ``include_content`` הוא פרמטר תוספתי: ברירת המחדל מחזירה בדיוק את מה
    שהכלי החזיר לפניו. **רק ``False`` מפורש** מוריד את הגוף מהשורות —
    ערך שאינו בוליאני נופל לצד המלא, שהוא ההתנהגות הישנה ולא הצורה החדשה.
    """
    name = (file_name or "").strip()
    if not name:
        return {"ok": False, "error": "missing_file_name"}
    return backend.list_notes(user_id, file_name=name, include_content=include_content is not False)


def create_note(
    backend: Any,
    user_id: int,
    *,
    file_name: str,
    content: str,
    line: int | None = None,
    color: str | None = None,
    anchor_text: str | None = None,
    expected_unicode_escapes: int | None = None,
    decided_without_you: bool | None = None,
) -> dict[str, Any]:
    """Attach a sticky note to an existing file.

    With ``line`` the note anchors to that 1-indexed source line; without it the
    note is created floating (explicit sentinel — otherwise the web client
    auto-anchors it to the nearest line on first render).

    ``expected_unicode_escapes`` — השער של escape של יוניקוד על ``content`` (ההערה מעל
    ``UNICODE_ESCAPE_RE``), אחרי שאר הבדיקות ולפני היצירה; סירוב אינו יוצר פתק.
    ``decided_without_you`` — :func:`_decision_stamp_request`: הפתק נולד עם החותמת "הוחלט בלעדיך" דולקת.
    """
    light, refused = _decision_stamp_request(decided_without_you)
    if refused is not None:
        return refused
    name = (file_name or "").strip()
    if not name:
        return {"ok": False, "error": "missing_file_name"}

    refused = _note_content_error(content)
    if refused:
        return refused

    line_i: int | None = None
    if line is not None:
        line_i = _valid_note_line(line)
        if line_i is None:
            return {"ok": False, "error": "invalid_line", "min": 1, "max": MAX_NOTE_LINE}

    # מזהה מהפלטה **או** ``hex`` חופשי; ``hex`` שתואם גוון של הפלטה נשמר
    # כמזהה שלה. ערך שסופק ואינו נפתר עוצר את היצירה בשגיאה.
    color_s = _note_color_or_error(color, default=DEFAULT_NOTE_COLOR)
    if isinstance(color_s, dict):
        return color_s

    refused = _unicode_escapes_refusal(
        "codekeeper_create_note", expected_unicode_escapes, content, after=_RESEND_THE_CALL
    )
    if refused is not None:
        return refused

    return backend.create_note(
        user_id,
        file_name=name,
        content=content,
        line=line_i,
        color=color_s,
        anchor_text=_clean_anchor_text(anchor_text),
        anchor_id=None if line_i else NOTE_FLOATING_ANCHOR,
        **_stamp_kwargs(light),
    )


#: מזהה לוח הוא ObjectId, בדיוק כמו ``note_id``.
_BOARD_ID_RE = _NOTE_ID_RE


def list_boards(backend: Any, user_id: int) -> dict[str, Any]:
    """List the user's note boards (read-only)."""
    return backend.list_boards(user_id)


def list_board_notes(
    backend: Any, user_id: int, *, board_id: str, include_content: bool = True
) -> dict[str, Any]:
    """List the sticky notes sitting on one board (read-only).

    ``include_content`` — אותו כלל בדיוק כמו ב-:func:`list_notes`.
    """
    bid = (board_id or "").strip()
    if not _BOARD_ID_RE.match(bid):
        return {"ok": False, "error": "invalid_board_id"}
    return backend.list_board_notes(
        user_id, board_id=bid, include_content=include_content is not False
    )


def create_board_note(
    backend: Any,
    user_id: int,
    *,
    board_id: str,
    content: str,
    color: str | None = None,
    mode: str | None = None,
    title: str | None = None,
    expected_unicode_escapes: int | None = None,
    decided_without_you: bool | None = None,
) -> dict[str, Any]:
    """Attach a sticky note to a board (a surface that belongs to no file).

    ``decided_without_you`` — :func:`_decision_stamp_request`, כמו ב-:func:`create_note`.

    ``expected_unicode_escapes`` — השער של escape של יוניקוד על ``content``, כמו ב-
    :func:`create_note`: אחרי שאר הבדיקות ולפני היצירה. ``title`` אינו נספר (ההערה מעל
    ``UNICODE_ESCAPE_RE``).

    ``mode`` בוחר בין ``surface`` (יושב על הלוח, ברירת המחדל) לבין
    ``screen`` (צף מול המסך). ``anchored`` אינו חוקי כאן — הוא דורש שורות
    מקור, ובלוח אין כאלה; פתק כזה היה מחשב מיקום מול עוגן שאינו קיים.
    ``mode_sent`` אומר ל-backend אם הסוכן בחר ``mode`` — רק אז הוא חוזר בתשובה.
    """
    from sticky_notes_target import (
        DEFAULT_BOARD_MODE, is_valid_board_mode, normalize_mode, normalize_note_title,
    )

    light, refused = _decision_stamp_request(decided_without_you)
    if refused is not None:
        return refused
    bid = (board_id or "").strip()
    if not _BOARD_ID_RE.match(bid):
        return {"ok": False, "error": "invalid_board_id"}

    refused = _note_content_error(content)
    if refused:
        return refused

    if mode is not None and not is_valid_board_mode(mode):
        return {"ok": False, "error": "invalid_mode", "allowed": ["surface", "screen"]}

    # אותה ולידציה בדיוק כמו ב-``create_note``
    color_s = _note_color_or_error(color, default=DEFAULT_NOTE_COLOR)
    if isinstance(color_s, dict):
        return color_s

    refused = _unicode_escapes_refusal(
        "codekeeper_create_board_note", expected_unicode_escapes, content, after=_RESEND_THE_CALL
    )
    if refused is not None:
        return refused

    return backend.create_board_note(
        user_id,
        board_id=bid,
        content=content,
        color=color_s,
        mode=normalize_mode(mode, DEFAULT_BOARD_MODE),
        title=normalize_note_title(title),
        mode_sent=mode is not None,
        **_stamp_kwargs(light),
    )


# -- פתקי ריפו: היעד השלישי ------------------------------------------------
#
# **ולידציית שם הריפו כאן היא בדיקת צורה, ולא הדפוס הקנוני.** המודול הזה
# טהור, ו-``REPO_NAME_PATTERN`` יושב במודול שמייבא ``subprocess``. הבדיקה
# הסמכותית ממילא ב-backend — מול רשימת הריפואים הממוררים בפועל, שהיא מקור
# אמת חזק מכל דפוס.
MAX_REPO_NAME = 100

#: תקרת תוצאות חיפוש. הכלי חוצה שלושה יעדים, ותשובה ארוכה מזו כבר לא
#: עוזרת לאתר פתק — היא רק דוחפת את השאר מהקשר. ולכן תיאור הפרמטר ``limit``
#: (``server._build_search_notes_limit_doc``, שנבנה משלושת הקבועים) שולח סוכן
#: שקיבל ``truncated`` לחפש מחרוזת ספציפית יותר, ולא לבקש יותר תוצאות: אין עמוד הבא.
MIN_NOTE_SEARCH_RESULTS = 1
MAX_NOTE_SEARCH_RESULTS = 50
DEFAULT_NOTE_SEARCH_RESULTS = 20


def _clean_repo_name(repo_name: Any) -> str | None:
    """שם ריפו כשהוא תקין בצורתו, אחרת ``None``.

    ``/`` נדחה כי שם עם לוכסן היה נראה כמו ``owner/repo`` ומייצר יעד שאינו
    מתלכד עם מה ש-``repo_metadata`` מחזיק — כלומר פתק שלעולם לא יימצא.
    """
    name = str(repo_name or "").strip()
    if not name or "/" in name or len(name) > MAX_REPO_NAME:
        return None
    return name


def list_repo_notes(backend: Any, user_id: int, *, repo_name: str, repo_path: str) -> dict[str, Any]:
    """List the sticky notes on one file inside a mirrored repository (read-only)."""
    from sticky_notes_target import normalize_repo_path

    name = _clean_repo_name(repo_name)
    if name is None:
        return {"ok": False, "error": "invalid_repo_name"}

    # **הנרמול קורה כאן, לפני ה-backend.** ``repo_files`` שומר נתיבים בצורת
    # git הגולמית, ו-``normalize_repo_path`` מתכנס בדיוק אליה — כולל דחיית
    # ``..``. בלי המעבר הזה נתיב שכתוב ``./a/../b.py`` היה שאילתה שאינה
    # מוצאת דבר, בלי שום שגיאה.
    path = normalize_repo_path(repo_path)
    if not path:
        return {"ok": False, "error": "invalid_repo_path"}

    return backend.list_repo_notes(user_id, repo_name=name, repo_path=path)


def create_repo_note(
    backend: Any,
    user_id: int,
    *,
    repo_name: str,
    repo_path: str,
    content: str,
    color: str | None = None,
    mode: str | None = None,
    title: str | None = None,
    expected_unicode_escapes: int | None = None,
    decided_without_you: bool | None = None,
) -> dict[str, Any]:
    """Attach a sticky note to a file inside a mirrored repository.

    ``expected_unicode_escapes`` — השער של escape של יוניקוד על ``content``, כמו ב-
    :func:`create_note`. ``decided_without_you`` — :func:`_decision_stamp_request`, כמו שם.

    היעד הוא הזוג ``(repo_name, repo_path)`` **בלי ענף**: פתק שנרשם כשהיית
    על ``main`` מופיע גם כשאתה על ענף PR — זו אותה שורת קוד.

    ``mode`` זהה לזה של הלוח: ``surface``/``screen``. ``anchored`` אינו
    חוקי — התצוגה בדפדפן הריפו היא CodeMirror, שאינו מרנדר שורות מחוץ
    למסך, ולכן אין לו DOM להיצמד אליו.
    """
    from sticky_notes_target import (
        DEFAULT_BOARD_MODE, is_valid_board_mode, normalize_mode, normalize_note_title,
        normalize_repo_path,
    )

    light, refused = _decision_stamp_request(decided_without_you)
    if refused is not None:
        return refused
    # **אותם שערים בדיוק כמו במסלול הקריאה, ובאותו סדר.** שני מסלולים
    # שגוזרים שערים שונים הם שני מושגים שונים של "יעד חוקי".
    name = _clean_repo_name(repo_name)
    if name is None:
        return {"ok": False, "error": "invalid_repo_name"}
    path = normalize_repo_path(repo_path)
    if not path:
        return {"ok": False, "error": "invalid_repo_path"}

    refused = _note_content_error(content)
    if refused:
        return refused

    if mode is not None and not is_valid_board_mode(mode):
        return {"ok": False, "error": "invalid_mode", "allowed": ["surface", "screen"]}

    color_s = _note_color_or_error(color, default=DEFAULT_NOTE_COLOR)
    if isinstance(color_s, dict):
        return color_s

    refused = _unicode_escapes_refusal(
        "codekeeper_create_repo_note", expected_unicode_escapes, content, after=_RESEND_THE_CALL
    )
    if refused is not None:
        return refused

    return backend.create_repo_note(
        user_id,
        repo_name=name,
        repo_path=path,
        content=content,
        color=color_s,
        mode=normalize_mode(mode, DEFAULT_BOARD_MODE),
        title=normalize_note_title(title),
        mode_sent=mode is not None,
        **_stamp_kwargs(light),
    )


def list_repo_note_paths(backend: Any, user_id: int, *, repo_name: str) -> dict[str, Any]:
    """Which files inside a mirrored repo carry sticky notes (read-only).

    **מפה, לא תוכן.** ``list_repo_notes`` דורש ``repo_name`` **וגם**
    ``repo_path`` מדויק — כלומר צריך כבר לדעת איפה הפתק כדי למצוא אותו.
    בלי הכלי הזה כל פתקי הריפו הם לשימוש עצמי בלבד: מי שלא רשם אותם אינו
    יכול לגלות אותם.

    אותה ולידציית שם כמו ב-``list_repo_notes``, ומאותה סיבה: שם עם ``/``
    מייצר יעד שאינו מתלכד עם ``repo_metadata``, כלומר שאילתה שלעולם לא
    תמצא דבר.
    """
    name = _clean_repo_name(repo_name)
    if not name:
        return {"ok": False, "error": "invalid_repo_name"}
    return backend.list_repo_note_paths(user_id, repo_name=name)


def add_to_collection(
    backend: Any,
    user_id: int,
    *,
    collection_id: str,
    file_name: str,
    folder: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """Attach an existing saved file to an existing collection.

    **כלי נפרד, ולא פרמטר ל-``save_file``.** שמירה שמצליחה ושיוך שנכשל
    הם הצלחה חלקית של שתי פעולות שנקשרו לאחת — ואז הודעת ההצלחה מתארת
    מחצית ממה שקרה. שני כלים נותנים לכל פעולה תשובה כנה משלה; המחיר הוא
    קריאה שנייה.

    האימות עצמו חי ב-backend, לצד השאילתה שהוא מגן עליה.
    """
    cid = (collection_id or "").strip()
    if not _NOTE_ID_RE.match(cid):
        return {"ok": False, "error": "invalid_collection_id"}
    name = (file_name or "").strip()
    if not name:
        return {"ok": False, "error": "missing_file_name"}
    return backend.add_to_collection(
        user_id, collection_id=cid, file_name=name, folder=folder, note=note
    )


def _write_note_body(
    backend: Any,
    user_id: int,
    nid: str,
    *,
    current_body: str,
    new_body: Any,
    for_note_view: bool,
    light_stamp: bool = False,
) -> dict[str, Any]:
    """**הכתיבה של גוף פתק שנבנה על גוף שנקרא** — החלק המשותף ל-:func:`note_str_replace` ול-
    :func:`save_note_from_view`, כדי שהעריכה מהתצוגה בתוך Claude לא תהיה מסלול כתיבה שלישי.

    1. :func:`_note_content_error` על הגוף החדש — הבדיקה של כל כלי שכותב פתק (ריק, לא מחרוזת,
       ארוך מ-``MAX_NOTE_CONTENT``). ``backend.update_note`` אינו בודק אורך, ולכן היא כאן.
    2. ``backend.update_note`` עם ``expected_content=current_body``: הדריסה מותנית בכך שהגוף
       שנקרא הוא עדיין הגוף שבמסד (המסנן של ``find_one_and_update`` נושא אותו), ולפניה נשמרת
       הגרסה הקודמת בהיסטוריה — רק כשהתוכן באמת משתנה.
    3. ``conflict`` מקבל ``hint`` — הפתק השתנה בין הקריאה לכתיבה.

    התשובה היא של ``backend.update_note`` כמו שהיא — ``ok``, ``note`` מהמסמך שהכתיבה השאירה,
    ``stored_as_sent`` — או הסירוב. ``for_note_view`` — **חובה ובלי ברירת מחדל**, כדי שכל קורא
    יחליט: ``True`` רק בשמירה מהתצוגה, שהתשובה שלה חוזרת לדף ונושאת את הגוף
    (``backend._note_write_answer``); ``False`` בכלי שהמודל רואה, שהתשובה שלו בלי הגוף.
    ``light_stamp`` — הגוף והחותמת "הוחלט בלעדיך" נכתבים יחד, באותה כתיבה מותנית (:func:`note_str_replace`).
    """
    refused = _note_content_error(new_body)
    if refused:
        return refused
    res = backend.update_note(
        user_id, note_id=nid, fields={"content": new_body}, expected_content=current_body,
        for_note_view=for_note_view, **_stamp_kwargs(light_stamp),
    )
    if not res.get("ok") and res.get("error") == "conflict":
        res = dict(res)
        res["hint"] = "the note changed since it was read — re-read it and retry"
    return res


def note_str_replace(
    backend: Any,
    user_id: int,
    *,
    note_id: str,
    old_string: str,
    new_string: str,
    replace_all: bool = False,
    expected_unicode_escapes: int | None = None,
    decided_without_you: bool | None = None,
) -> dict[str, Any]:
    """Exact find-and-replace inside one sticky note.

    **אותו** ``_apply_edit`` **של** ``edit_file``, ובכוונה: שתי מימושים
    של "מצא והחלף" נבדלים בדיוק במקרי הקצה — התאמה מרובה, מחרוזת ריקה,
    ישן שווה לחדש — ואלה בדיוק המקרים שבהם ההבדל עולה בנתונים. גם נוסחי
    השגיאה זהים, כדי שסוכן שלמד אחד יכיר את השני.

    **התקרה נבדקת לפני שהתוצאה נבנית** — ``max_size=MAX_NOTE_CONTENT``, ו-
    ``code_too_large`` שחוזר מ-:func:`_apply_edit` נענה ``content_too_long`` עם
    ``max``, התשובה שהכלי נתן גם לפני #3495 על תוצאה ארוכה מדי שאינה רווחים בלבד.
    הבדיקה שאחרי ההחלפה היא :func:`_note_content_error`, של כל כלי שכותב פתק, ונשארת
    כרשת על מה שנכתב, ואינה ההגנה: :func:`_apply_edit` מחשב את אורך התוצאה בדיוק,
    ולכן גוף שחוזר ממנו כבר בתוך התקרה. ומכאן הסדר בין
    שני הסירובים, וזה השינוי היחיד בתשובה: תוצאה של רווחים בלבד שארוכה מהתקרה היא
    ``content_too_long`` (עד #3495 — ``empty_content``, כי בדיקת הריקות רצה
    ראשונה), ורק בתוך התקרה ``empty_content``.

    הקריאה עוברת דרך ``update_note``, ולכן היא יורשת את הצילום שנשמר
    לפני הדריסה — וזו הסיבה שהסדר בין השניים אינו הפיך: ``str_replace``
    בלי היסטוריה היה מוסיף עוד מסלול שדורס בלי ממה לשחזר.

    **‏read-modify-write נושא שער אופטימי.** הגוף שנקרא כאן מועבר
    ל-``update_note`` כ-``expected_content``, והדריסה מותנית בכך שהוא
    עדיין הגוף שבמסד. בלעדיו שתי עריכות חופפות היו קוראות את אותו גוף,
    שתיהן מדווחות הצלחה, והאחרונה מוחקת את עריכת הראשונה — הצילום היה
    משמר את הגוף **הישן**, לא את העריכה שאבדה. המפסיד מקבל ``conflict``:
    קריאה חוזרת של הפתק וניסיון נוסף הם התשובה הנכונה, לא ניצחון שקרי.

    ``expected_unicode_escapes`` — השער של escape של יוניקוד על ``old_string`` ועל
    ``new_string`` יחד, כמו ב-:func:`edit_file` ובאותם שמות שדות בסירוב. על הארגומנטים
    בלבד, ולכן לפני שהפתק נקרא: סירוב אינו עולה קריאה, ואינו כותב דבר.

    ``decided_without_you`` — :func:`_decision_stamp_request`: ההחלפה והחותמת נכתבות יחד, בכתיבה אחת
    (``backend.update_note``), ופתק בארכיון — ``note_archived`` בלי שום כתיבה.
    """
    light, refused = _decision_stamp_request(decided_without_you)
    if refused is not None:
        return refused
    nid = _clean_note_id(note_id)
    if nid is None:
        return {"ok": False, "error": "invalid_note_id"}
    if not isinstance(old_string, str) or not isinstance(new_string, str):
        return {"ok": False, "error": "invalid_arguments"}
    refused = _unicode_escapes_refusal(
        "codekeeper_note_str_replace", expected_unicode_escapes, old_string, new_string,
        after=_RESEND_THE_CALL,
    )
    if refused is not None:
        return refused

    current = backend.get_note(user_id, note_id=nid)
    if not isinstance(current, dict) or not current.get("ok"):
        return {"ok": False, "error": str((current or {}).get("error") or "not_found")}
    body = str((current.get("note") or {}).get("content") or "")
    if body == "":
        return {"ok": False, "error": "empty_note"}

    # ``old_string`` ו-``new_string`` כמו שנשלחו, בדיוק כמו ב-``edit_file``: הגוף
    # נשמר כמו שנשלח, ולכן אין צורה אחרת שצריך להשוות אליה. עד אוקטובר 2026
    # שניהם עברו ``html.unescape`` וקיפול CRLF, ו-``new_string`` עם ``&amp;``
    # נשמר כ-``&``.
    new_body, occurrences, err = _apply_edit(
        body, old_string, new_string, bool(replace_all), max_size=MAX_NOTE_CONTENT
    )
    if err == "code_too_large":
        # אותה תקרה בקוד של הפתקים — התשובה של כל כלי פתק שמקבל תוכן ארוך מדי.
        return {"ok": False, "error": "content_too_long", "max": MAX_NOTE_CONTENT}
    if err is not None or new_body is None:
        out: dict[str, Any] = {"ok": False, "error": err or "edit_failed"}
        if err == "ambiguous_match":
            out["occurrences"] = occurrences
            out["hint"] = "pass a longer unique old_string, or set replace_all=true"
        return out
    # הגוף שנבנה עובר באותה בדיקה של כל כלי שכותב פתק, ``_note_content_error``, ולא
    # בעותק שלה: ריקנות על עותק אחרי ``strip``, ואורך כרשת על מה שנכתב, כי
    # ``backend.update_note`` אינו בודק אורך. האורך אינו ההגנה כאן — ``_apply_edit``
    # כבר סירב לפני שהתוצאה נבנתה, וכל עוד החשבון שם מדויק הוא אינו נדלק.
    res = _write_note_body(
        backend, user_id, nid, current_body=body, new_body=new_body, for_note_view=False, light_stamp=light,
    )
    if not res.get("ok"):
        return res
    # ``stored_as_sent`` (ו-``content_diff`` כשהוא ``false``) עוברים כמו שה-backend
    # מדד אותם על המסמך שהכתיבה השאירה — ראו ``ProductionBackend.update_note``.
    out = {"ok": True, "replacements": occurrences, "note": res.get("note")}
    out.update(_save_verification(res))
    return out


def is_repo_note(target: Any, fields: Any) -> bool:
    """האם פתק יושב על קובץ בריפו משוקף — **ההגדרה היחידה**, לשער ולכל מי שמסנן לפיו.

    ``target`` הוא היעד מ-``note_target_ref``, ו-``fields`` הוא הפתק (המסמך עצמו, או
    הסריאליזציה שלו — באותם שמות שדות). **כל** שדה ריפו הופך את הפתק לפתק ריפו, גם כשהיעד
    השלם אינו חוקי (``target: "unknown"``): השער נסגר על חצי יעד, ולא נפתח בגללו.
    """
    fields = fields if isinstance(fields, dict) else {}
    return target == "repo" or bool(fields.get("repo_name")) or bool(fields.get("repo_path"))


def _readable_note(
    backend: Any, user_id: int, *, note_id: str, is_admin: bool, with_version: bool,
    for_note_view: bool,
) -> dict[str, Any]:
    """**השער של פתק בודד** — מה ש-``backend.get_note`` החזיר, או הסירוב.

    קוד אחד לכלים: ``codekeeper_get_note`` ו-``codekeeper_show_note`` קוראים דרכו, ו-
    ``codekeeper_comment_note`` ו-``codekeeper_note_view_save`` עוברים בו **לפני כל כתיבה**. כך
    "ההרשאה של תגובה זהה לזו של קריאה" נכון מבנית ולא מתוך תיאום (האפיון: "ההרשאה זהה לזו של
    get_note, ומאותו קוד"), וכך גם מה שהתצוגה מציגה הוא בדיוק מה שהיא יכולה לשמור.

    - הבעלות יושבת במסנן של ``backend.get_note`` — פתק של משתמש אחר הוא ``not_found``.
    - פתק ריפו (:func:`is_repo_note`) פתוח לאדמין בלבד; לכל אחר ``not_found`` — אותה
      תשובה כמו לפתק של מישהו אחר ולמזהה שאינו קיים, כך שהסירוב אינו מגלה שהמזהה קיים.
    - ``is_admin`` הוא **חובה ובלי ברירת מחדל** (K12 §3), ורק ``True`` ממש פותח.

    ``note_id`` הוא המזהה הקנוני (:func:`_clean_note_id`). התשובה היא ``backend.get_note``
    כמו שהוא — ``ok``, ``note``, שדות היעד, ``version`` כשביקשו — או מילון סירוב.
    ``for_note_view`` (חובה, כמו ``with_version``) עובר ל-``backend.get_note``: ``True`` רק
    בקריאה של ``codekeeper_show_note``, שהדף שלה צובע לפי ``color`` ב-``hex``.

    **השער קורא את שדות הריפו משני המקומות — מחוץ ל-``note`` ובתוכו** (:func:`_note_location`). בפתק
    ריפו תקין הוא נסגר כבר לפי ``target: "repo"``, והשדות יושבים בחוץ, ליד ``target`` (``backend._as_note``
    עם ``target_inside=False``). השדות מכריעים רק בפתק שהיעד שלו אינו חוקי (``target: "unknown"`` — חצי
    יעד ריפו), ושם הם בתוך ``note``, כי בחוץ אין שדות. ``_note_location`` היא ההגדרה האחת של "איפה הפתק
    יושב", שגם בדיקת היתמות ב-:func:`_note_with_target` קוראת — ושם השדות שבחוץ הם מה שנשלח למניפסט.
    שער שהיה קורא רק את מה שמחוץ ל-``note`` היה נפתח על חצי יעד ריפו.
    """
    current = backend.get_note(
        user_id, note_id=note_id, with_version=with_version, for_note_view=for_note_view)
    if not isinstance(current, dict) or not current.get("ok"):
        refused: dict[str, Any] = {
            "ok": False, "error": str((current or {}).get("error") or "not_found"),
        }
        if isinstance(current, dict) and current.get("hint"):
            refused["hint"] = str(current["hint"])
        return refused
    if is_repo_note(current.get("target"), _note_location(current)) and is_admin is not True:
        return {"ok": False, "error": "not_found"}
    return current


def _note_location(current: dict[str, Any]) -> dict[str, Any]:
    """שדות היעד של פתק מתשובה של ``backend.get_note`` — מ-``note`` ומחוץ לו יחד.

    היעד חוזר פעם אחת: בפתק עם יעד חוקי — מחוץ ל-``note``, ליד ``target``; בפתק שהיעד שלו אינו
    חוקי — בתוך ``note`` (ה-docstring של ``backend._as_note``). מי שצריך לדעת איפה הפתק יושב
    (השער, בדיקת היתמות) קורא כאן ולא ממקום אחד מהשניים.
    """
    note = current.get("note")
    inside: dict[str, Any] = note if isinstance(note, dict) else {}
    outside = {key: value for key, value in current.items() if key not in ("ok", "note", "version")}
    return {**inside, **outside}


def get_note(
    backend: Any,
    user_id: int,
    *,
    note_id: str,
    is_admin: bool,
    part: Any = "all",
    thread_id: Any = None,
) -> dict[str, Any]:
    """Read ONE sticky note by id — the current body, where it sits, and its version.

    **אותה קריאה-לפי-מזהה של** ``note_str_replace`` (``backend.get_note``),
    ולא מסלול שני: מה שהכלי הזה מחזיר הוא בדיוק הגוף שהעריכה תיבדק מולו.

    **ההרשאה נבדקת לפי סוג הפתק, לפני שתוכן כלשהו חוזר.** פתק על קובץ ועל
    לוח — של הקורא בלבד, וזה כבר במסנן של ``backend.get_note``. פתק על קובץ
    בריפו משוקף חסום לאדמין, כמו ``list_repo_notes``; מי שאינו אדמין מקבל
    ``not_found`` — אותה תשובה כמו לפתק של מישהו אחר ולמזהה שאינו קיים,
    כך שהסירוב אינו מגלה שהמזהה קיים. השער נסגר גם על מסמך שנושא רק חצי
    יעד ריפו (``target: "unknown"``): כל שדה ריפו שהוא הופך את הפתק לריפו
    לעניין השער, ולא רק יעד שלם.

    ``is_admin`` הוא **חובה ובלי ברירת מחדל** (K12 §3): קורא ששכח להחליט
    נופל בקריאה, לא לצד המתיר. ורק ``True`` ממש פותח — ערך "אמיתי" שאינו
    בוליאני נשאר סגור, כמו ``_declares_write``.

    **הגוף חוזר בדיוק כפי שהוא מאוחסן** — כמו בכל כלי פתקים, מאז שאף אחד מהם
    אינו מפענח (עד אוקטובר 2026 כלי הרשימה הריצו ``html.unescape``, והכלי הזה
    עקף זאת בשדה ``stored_content`` שנמחק). ``note.content_sha256`` הוא ה-hash
    של הגוף הזה, באותה הגדרה של ``file.content_sha256``.
    ``version`` הוא מספר הגוף **הנוכחי** — המספר ש-``get_note_version``
    יקרא אותו בו — ומגיע **מאותה קריאה** של הגוף (``with_version=True``):
    ה-backend מוכיח ששום כתיבה לא נגעה בפתק בין קריאת הגוף לקריאת
    ההיסטוריה, ופתק שזז ברצף חוזר כ-``conflict`` עם רמז — לא כזוג שאולי
    אינו תואם. גוף ריק נושא ``version: null``: ההיסטוריה אינה מצלמת אותו,
    ולכן אין מספר שיחזיר אותו. פתק ריפו נושא ``orphaned: true`` כשהנתיב
    כבר אינו בעץ המשוקף, באותו כלל של ``list_repo_notes``.

    **שרשורי התגובות** (``note_threads``) באים אחרי הפתק, ב-``threads``, ונקראים **אחרי**
    הקריאה העקבית ומחוץ לה: אין קשר של גרסה בין גוף הפתק לשרשור, והלולאה החוזרת של
    ``backend.get_note`` אינה צריכה לשאת אותם. ``part`` בוחר מה חוזר
    (:data:`NOTE_PARTS`): ``"all"`` — הפתק, ואחריו השרשורים הפתוחים עם התגובות האחרונות
    שלהם והשרשורים שנפתרו כשורה מקופלת; ``"threads"`` — בלי גוף הפתק, כל השרשורים במלואם,
    ועם ``thread_id`` שרשור אחד. הבנייה, התקציב והסימנים — :func:`_with_threads`.
    """
    nid = _clean_note_id(note_id)
    if nid is None:
        return {"ok": False, "error": "invalid_note_id"}
    if part not in NOTE_PARTS:
        return {"ok": False, "error": "invalid_part", "allowed": list(NOTE_PARTS)}
    tid: str | None = None
    if thread_id is not None:
        tid = parse_thread_id(thread_id)
        if tid is None:
            return {"ok": False, "error": "invalid_thread_id"}
        if part != "threads":
            return {"ok": False, "error": "thread_id_needs_part_threads",
                    "hint": 'pass part="threads" together with thread_id'}

    # הגרסה מתארת את הגוף, ולכן היא נקראת רק כשהגוף חוזר.
    current = _readable_note(
        backend, user_id, note_id=nid, is_admin=is_admin, with_version=part == "all",
        for_note_view=False,
    )
    if not current.get("ok"):
        return current

    if part == "all":
        out = _note_with_target(backend, current)
    else:
        # בלי הגוף: מזהה, שם, והיעד — כדי שהקורא יידע על איזה פתק מדובר. השם חוזר רק כשיש
        # לפתק שם, באותו כלל של ``note`` (``backend._NOTE_FIELDS``): שדה נעדר הוא "אין".
        note = current.get("note") or {}
        out = {"ok": True, "note_id": nid}
        if "title" in note:
            out["title"] = note["title"]
        out.update({k: v for k, v in current.items() if k not in ("ok", "note", "version")})
    return _with_threads(backend, user_id, out, note_id=nid, part=part, thread_id=tid)


def _note_with_target(backend: Any, current: dict[str, Any]) -> dict[str, Any]:
    """הפתק ואיפה הוא יושב — מתשובה של :func:`_readable_note` שכבר עברה את השער.

    **צורה אחת לשני כלים:** ``codekeeper_get_note`` (``part="all"``) ו-``codekeeper_show_note``
    בונים את התשובה כאן, ולכן הפתק שהתצוגה ב-Claude מציגה הוא בדיוק הפתק שהקריאה מחזירה.
    היעד חוזר בארגומנטים שכלי הרשימה המתאים דורש — כמו פגיעת חיפוש — ו-``version``, כשנקרא
    (``with_version=True``), עובר כמו שהוא, מאותה קריאה תחומה כמו הגוף. פתק ריפו נושא
    ``orphaned: true`` כשהנתיב כבר אינו בעץ המשוקף, באותו כלל של ``list_repo_notes``.
    """
    note = dict(current.get("note") or {})
    out: dict[str, Any] = {"ok": True, "note": note}
    out.update({k: v for k, v in current.items() if k not in ("ok", "note")})
    where = _note_location(current)
    if is_repo_note(current.get("target"), where) and backend.repo_path_orphaned(
        repo_name=str(where.get("repo_name") or ""), repo_path=str(where.get("repo_path") or "")
    ):
        out["orphaned"] = True
    return out


def show_note(
    backend: Any,
    user_id: int,
    *,
    note_id: str,
    is_admin: bool,
    can_write: bool,
    layout_debug: bool = False,
    section: Any = None,
    query: Any = None,
    marks: Any = None,
) -> dict[str, Any]:
    """פתק **אחד** להצגה בתוך Claude — הגוף של ``codekeeper_show_note`` (MCP App).

    **אותו שער ואותה צורה כמו** ``codekeeper_get_note``: :func:`_readable_note` (בעלות במסנן,
    פתק ריפו לאדמין בלבד, ``not_found`` אחיד שאינו מגלה שהמזהה קיים), ואחריו
    :func:`_note_with_target`. ההבדל: **בלי שרשורים ובלי ``version``.** התצוגה מציגה
    את הפתק בלבד, וזה גם מה שהמודל ולקוח שאינו מציג תצוגה מקבלים — הטקסט המלא של הפתק,
    כפי שהמפרט של MCP Apps דורש מכלי שיש לו תצוגה. והצבע: ``color`` ב-``hex`` תמיד ולא
    ``color_id`` (``for_note_view=True``), כי הדף צובע את הפתק לפיו. ``is_admin`` הוא חובה ובלי
    ברירת מחדל, מאותה סיבה כמו ב-:func:`get_note` (K12 §3).

    **``editable``** — האם החיבור יכול לשמור (``can_write``, מ-``auth.has_write_scope``). התצוגה
    מציעה עריכה רק כשהוא ``True``; גם הוא חובה ובלי ברירת מחדל, כדי שקורא ששכח אותו ייכשל ולא
    יציג כפתור שכל לחיצה עליו נדחית. ה-hash שהעריכה נבנית עליו כבר בפתק (``content_sha256``).

    **``layout_debug``** — מצב מדידה: התצוגה מציגה מספרים חיים על הפריסה, לבדיקה במכשיר שאין בו כלי
    פיתוח (``updateDebug`` ב-``mcp_server/apps/note_view.js``). השדה נכנס לתשובה רק כשהתבקש, ורק
    כ-``True`` — תשובה רגילה לא משתנה.

    **``section`` / ``query`` — הכרטיס נפתח בקטע הנכון, עם סימון** (:func:`_note_highlight`). צורת
    הבקשה נבדקת **לפני** קריאת הפתק, באותן פונקציות של ``codekeeper_get_file``: שני הפרמטרים יחד הם
    ``section_and_query``, ו-:func:`file_section_error` / :func:`file_query_error` דוחות ערך ריק,
    ``query`` רב-שורתי וכן הלאה. סימון שלא נמצא הוא **סירוב, ולא כרטיס בלי סימון** — אחרת הסוכן היה
    חושב שהסימון עבד.

    **``marks`` — כמה סימונים בכרטיס אחד** (:func:`_note_marks_answer`): רשימה של פריטים, כל אחד
    ``{"section": ...}`` או ``{"query": ...}``, באותן התאמות של ``section`` ו-``query``. הרשימה נבדקת לפני
    קריאת הפתק (:func:`_parse_marks`), וגם הצירוף שלה עם ``section`` או ``query`` (:data:`MARKS_AND_SECTION`,
    :data:`MARKS_AND_QUERY`) — מיזוג היה פותח שאלות של סדר ושל כפילויות (החלטת המשתמש). **כשלפחות פריט אחד
    סומן — כרטיס עם מה שסומן, ודיווח על השאר** בטקסט של התשובה, שהוא מה שהמודל קורא. **כשאף פריט לא סומן —
    סירוב בלי כרטיס**, מאותו נימוק כמו בפריט יחיד (החלטת המשתמש): :data:`MARKS_NOT_FOUND` כשכולם נבדקו מול הפתק
    ונדחו, והסירוב של הפריט עצמו כשאחד מהם לא נבדק. ורשימה של פריט אחד שלא סומן עונה **בדיוק**
    את התשובה של ``section`` או ``query`` היום.
    """
    if section is not None and query is not None:
        return file_read_refusal(SECTION_AND_QUERY)
    items: list[SectionMark | QueryMark] | None = None
    if marks is not None:
        if section is not None:
            return {"ok": False, "error": MARKS_AND_SECTION}
        if query is not None:
            return {"ok": False, "error": MARKS_AND_QUERY}
        parsed_marks = _parse_marks(marks)
        if isinstance(parsed_marks, dict):
            return parsed_marks
        items = parsed_marks
    shape = file_query_error(query) if query is not None else (
        file_section_error(section) if section is not None else None)
    if shape:
        return file_read_refusal(shape)
    nid = _clean_note_id(note_id)
    if nid is None:
        return {"ok": False, "error": "invalid_note_id"}
    current = _readable_note(
        backend, user_id, note_id=nid, is_admin=is_admin, with_version=False, for_note_view=True)
    if not current.get("ok"):
        return current
    out = _note_with_target(backend, current)
    if section is not None or query is not None:
        found = _note_highlight(out.get("note"), nid, section=section, query=query)
        if found.get("ok") is False:
            return found
        out["highlight"] = found["highlight"]
    out["editable"] = can_write is True
    if layout_debug is True:
        out["layout_debug"] = True
    if items is not None:
        return _note_marks_answer(out, nid, items)
    return out


#: הקוד כש-``query`` של ``codekeeper_show_note`` לא נמצא בפתק — אותו שם, באותה משמעות, כמו
#: ``old_string`` שלא נמצא ב-``codekeeper_note_str_replace``: הטקסט אינו בפתק.
SHOW_NOTE_NO_MATCH = "no_match"

# ``marks`` של ``codekeeper_show_note`` — כמה סימונים בכרטיס אחד (:func:`show_note`). **קוד לכל צירוף שנדחה**,
# כמו :data:`SECTION_AND_QUERY`: הקורא צריך לדעת איזה פרמטר שלו התנגש עם הרשימה.
MARKS_AND_SECTION = "marks_and_section"
MARKS_AND_QUERY = "marks_and_query"
#: רשימה ריקה — סירוב ולא כרטיס בלי סימון, כמו ``missing_edits`` של ``codekeeper_multi_edit_file``.
MISSING_MARKS = "missing_marks"
#: רשימה מעל :data:`SHOW_NOTE_MAX_MARKS` — **נדחית ולא נחתכת** (``silent-truncation-at-sink``): חיתוך היה מסמן חלק
#: מהרשימה, והסוכן היה מניח שסומן הכול.
TOO_MANY_MARKS = "too_many_marks"
#: פריט שאינו ``{"section": ...}`` ואינו ``{"query": ...}`` — עם ``index`` ו-``problems``, כמו ``invalid_edit``.
INVALID_MARK = "invalid_mark"
#: אף פריט ברשימה של כמה פריטים לא סומן, **וכולם נבדקו מול הפתק ונדחו** (:data:`_CHECKED_MARK_REFUSALS`) — סירוב בלי
#: כרטיס (החלטת המשתמש), עם דיווח לכל פריט. פריט שלא נבדק אינו "לא נמצא" (:func:`_note_marks_answer`).
MARKS_NOT_FOUND = "marks_not_found"

#: **כמה סימונים כרטיס אחד נושא** (החלטת המשתמש, 14.12.2026). הסוכן מסמן כך את החלקים של פתק שהוא מסביר בבת אחת;
#: עשרה הם יותר מכל הסבר כזה, ופחות ממה שהופך את הכרטיס לחיפוש. העבודה לכל פריט קטנה — פרסור אחד של הפתק לכל
#: הקטעים, וסריקה של עד ``MAX_NOTE_CHARS`` לכל ביטוי — ולכן הקריאה נשקלת 1 במגבלת הקצב, כמו ``section`` ו-``query``.
SHOW_NOTE_MAX_MARKS = 10


# פריט אחד של ``marks`` — **שני מודלים שטוחים, ופריט תקין מתאים בדיוק לאחד מהם**: ``extra="forbid"`` דוחה פריט
# שנושא גם ``section`` וגם ``query``, ושדה חובה דוחה פריט ריק. ``strict=True``, כמו ``EditPair``: ערך שאינו מחרוזת
# הוא ``invalid_mark`` עם האינדקס והשדה. ההסבר כאן ולא ב-docstring, כי ה-docstring מתפרסם בסכימה (ההערה מעל
# ``EditPair``). הערך עצמו — ריק, רב-שורתי — נבדק אחר כך בפונקציות של ``section`` ו-``query`` (:func:`_parse_marks`).
class SectionMark(BaseModel):
    """Frame a section: its heading, matched exactly as codekeeper_get_file section=."""

    model_config = ConfigDict(extra="forbid", strict=True)

    section: str


class QueryMark(BaseModel):
    """Highlight a phrase: every occurrence, matched exactly as codekeeper_get_file query=."""

    model_config = ConfigDict(extra="forbid", strict=True)

    query: str


#: המאמת של הרשימה כולה — ``loc`` של כל שגיאה נפתח באינדקס הפריט. נבנה בייבוא ושלם כשהוא נבנה, כמו
#: ``_EDITS_ADAPTER`` (הנימוק שם, K15).
_MARKS_ADAPTER: TypeAdapter[list[SectionMark | QueryMark]] = TypeAdapter(list[SectionMark | QueryMark])

#: הסכימה שהלקוח רואה לפריט — **נגזרת משני המודלים שמאמתים אותו**, כמו ``ITEM_JSON_SCHEMA`` של
#: ``codekeeper_read_batch``: ``oneOf`` בתוך ``properties``, בלי ``$defs``/``$ref``.
MARK_JSON_SCHEMA: dict[str, Any] = {
    "oneOf": [SectionMark.model_json_schema(), QueryMark.model_json_schema()]
}


def _parse_marks(marks: Any) -> list[SectionMark | QueryMark] | dict[str, Any]:
    """הפריטים של ``marks``, אחרי כל בדיקות הצורה — או הסירוב. **לפני קריאת הפתק**, כמו ``section`` ו-``query``.

    הסדר: רשימה בכלל, ריקה (:data:`MISSING_MARKS`), מעל התקרה (:data:`TOO_MANY_MARKS`, עם ``count`` ו-``max``),
    צורה של כל פריט (:data:`INVALID_MARK`, עם ``index`` של הראשון שנכשל ו-``problems`` בלי הערך שנשלח —
    :func:`validation_problems`), ולבסוף הערך של כל פריט, **באותן פונקציות של ``section`` ו-``query``**
    (:func:`file_section_error`, :func:`file_query_error`): אותו קוד שהפרמטר היחיד היה מקבל, ועם ``index``.
    """
    if not isinstance(marks, list):
        return {"ok": False, "error": INVALID_MARK,
                "problems": [{"loc": [], "msg": "marks must be a list of {section} or {query} items"}]}
    if not marks:
        return {"ok": False, "error": MISSING_MARKS}
    if len(marks) > SHOW_NOTE_MAX_MARKS:
        return {"ok": False, "error": TOO_MANY_MARKS, "count": len(marks), "max": SHOW_NOTE_MAX_MARKS}
    try:
        items = _MARKS_ADAPTER.validate_python(marks)
    except ValidationError as exc:
        problems = validation_problems(exc)
        return {"ok": False, "error": INVALID_MARK,
                "index": min(problem["loc"][0] for problem in problems), "problems": problems}
    for index, item in enumerate(items):
        shape = (file_section_error(item.section) if isinstance(item, SectionMark)
                 else file_query_error(item.query))
        if shape:
            return {**file_read_refusal(shape), "index": index}
    return items


#: השדות של סירוב על פריט שאינם נכנסים לדיווח עליו ב-``not_marked`` (:func:`_mark_report`): המעטפת (``ok``,
#: ``note_id``, ``includes``), מפת הכותרות — שחוזרת פעם אחת לכל התשובה — ההד של מה שהתבקש, ו-``hint`` של פריט יחיד.
#: **בלי הד, בכוונה:** הפריט מזוהה ב-``index``, והד של עשרה פריטים ארוכים היה גדל עם הבקשה ולא עם הפתק.
_MARK_REPORT_DROPS = ("ok", "note_id", "includes", "toc", "toc_truncated", "requested", "hint")

#: **הקודים של סימון שנבדק מול הפתק ונדחה בגלל מה שכתוב בו** — ולא של סימון שלא נבדק: כותרת שאינה בפתק
#: (``section_not_found``), כותרת שמופיעה בו יותר מפעם אחת (``ambiguous_section`` — היא כן בפתק, ואין לסמן מופע אחד
#: מהם; ``candidates`` אומרים איפה, ו-``query`` מסמן לפי הטקסט), וטקסט שאינו בו (:data:`SHOW_NOTE_NO_MATCH`). רק כשכל
#: פריט שלא סומן נדחה באחד מהם התשובה היא :data:`MARKS_NOT_FOUND` (:func:`_note_marks_answer`). **רשימה סגורה, בכוונה**
#: (``amir-bug-patterns`` R10, "ענף ברירת המחדל של מסווג"): כל קוד אחר — סירוב של הפרסר (``too_many_sections`` ושאר
#: ``parse_with_refusals``), ``section_too_long``, ``answer_too_large`` — אומר שהסימון לא נבדק מול הפתק בכלל, ותווית
#: "לא נמצא" הייתה שולחת את הסוכן לחפש כותרת אחרת במקום לתקן את מה שבאמת נכשל. שני הראשונים הם הקודים של
#: ``docs_handlers.answer_section``, ו-``test_the_checked_refusals_are_the_codes_answer_section_returns`` משווה אליהם.
_CHECKED_MARK_REFUSALS = frozenset({"section_not_found", "ambiguous_section", SHOW_NOTE_NO_MATCH})

#: מה ש-``not_marked`` אומר לסוכן, פעם אחת בתשובה — לפי מה שהתשובה נושאת (:func:`_not_marked_hint`).
_NOT_MARKED_HINT = (
    "not_marked lists the marks that are not in the view, by their index in marks: the view marks the rest."
)
_NOT_MARKED_OTHERS_HINT = (
    "This is the refusal of the mark at index, as section= or query= would answer it alone; not_marked lists the other "
    "marks, by their index in marks."
)
_TOC_HINT = "toc is the note's heading map."


def _mark_report(refusal: dict[str, Any]) -> dict[str, Any]:
    """הדיווח על פריט אחד שלא סומן — הסירוב שהפריט היה מקבל לבדו, בלי :data:`_MARK_REPORT_DROPS`."""
    return {key: value for key, value in refusal.items() if key not in _MARK_REPORT_DROPS}


def _not_marked_hint(*, refused_alone: bool, toc: bool) -> str:
    """ה-``hint`` של תשובה עם ``not_marked``: מה ``not_marked`` הוא, ו-``toc`` — רק כשהוא בתשובה."""
    hint = _NOT_MARKED_OTHERS_HINT if refused_alone else _NOT_MARKED_HINT
    return f"{hint} {_TOC_HINT}" if toc else hint


def _note_marks_answer(out: dict[str, Any], note_id: str, items: list[SectionMark | QueryMark]) -> dict[str, Any]:
    """התשובה של ``codekeeper_show_note`` עם ``marks`` — מ-``out``, התשובה שהכלי היה מחזיר בלי סימון.

    כל פריט נענה באותה פונקציה של פריט יחיד (:func:`_mark_results`), ואז:

    - **פריט אחד שלא סומן — הסירוב שלו, כמו שהוא.** זו התשובה של ``section`` או ``query`` היום (החלטת המשתמש).
    - **לפחות פריט אחד סומן** — ``out`` עם ``marks``: מה שסומן, **בסדר הבקשה**, כל אחד עם ``index`` ועם השדות של
      ``highlight`` (``kind`` ו-``title``/``line_range``, או ``kind`` ו-``query``). הסדר בפתק נקבע בכרטיס: לביטוי
      השרת אינו מחזיר מיקומים, והמופעים שלו מפוזרים בין הקטעים (``applyMark`` ב-``note_view.js``).
    - **אף פריט לא סומן, וכולם נבדקו מול הפתק ונדחו בגלל מה שכתוב בו** (:data:`_CHECKED_MARK_REFUSALS`) —
      :data:`MARKS_NOT_FOUND`, בלי הפתק (החלטת המשתמש).
    - **אף פריט לא סומן, ולפחות אחד לא נבדק** — סירוב של הפרסר, ``section_too_long`` — **הסירוב של הראשון מהם בסדר
      הבקשה, כמו שהוא**, עם ``index``: התשובה שהפרמטר היחיד היה מקבל עליו. ``marks_not_found`` היה אומר "לא נמצא" על
      סימון שלא נבדק בכלל — בפתק שהפרסר דוחה, רשימה של שתי כותרות קיימות הייתה עונה "לא נמצא", כשכותרת אחת עונה
      ``too_many_sections``.
    - **ובכל אחד מהשלושה האחרונים, כשמשהו לא סומן** — ``not_marked``: לכל פריט אחר, לפי ה-``index`` שלו כמחרוזת, הסירוב
      שהוא היה מקבל לבדו (:func:`_mark_report`), עם הקוד שלו; ומפת הכותרות פעם אחת, כשקטע לא נמצא — היא זהה לכל
      הקטעים, כי הפתק אחד. ``not_marked`` הוא מילון ולא רשימה כדי שהרשימות שבתוכו — ``suggestions`` ו-``candidates`` —
      יהיו במסלול של מפתחות, שהוא מה ש-``answer_fit.fit_lists`` חותך.

    **התקרה המוצהרת:** התשובה עוברת ``fit_lists`` — מפת הכותרות נחתכת ראשונה, אחריה ההצעות והמועמדים של כל פריט —
    ובלי חיתוך שקט: כל רשימה שנחתכה נושאת ``*_truncated``. מה שאינו רשימה — הפתק, וההד של הביטויים והכותרות שנמצאו,
    שהכרטיס צריך — אינו נחתך, ותשובה שגם כך אינה נכנסת היא ``answer_too_large`` (``answer_fit.too_large``).

    **מה נרשם בפנקס של הקריאה** (הכלל ליד ``answer_fit.Attempt``: רק מה שהלקוח קיבל). כל פריט נענה ב-``attempt``
    משלו — גם פריט יחיד, כך שיש מסלול אחד — ומה שנשמר נקבע לפי מה שיוצא. **פריט יחיד שנדחה — הסירוב שלו יוצא כמו
    שהוא**, ולכן מה שנרשם בו נשמר. **ברשימה, סירוב של פריט שלא נבדק יוצא שלם** — בראש התשובה או ב-``not_marked`` —
    ולכן מה שנרשם בו נשמר, אחרי שידוע שהתשובה נכנסת; **סירוב של פריט שנבדק ונדחה הוא חומר גלם** — מפת הכותרות שלו
    נזרקת או עוברת לראש התשובה, והרשימות שלו נחתכות שוב — ולכן מה שנרשם בו נזרק, ומה שנרשם הוא החיתוך של
    ``fit_lists`` על התשובה שיוצאת. חיתוך שכבר קרה בתשובה של פריט עדיין גלוי ללקוח: ``*_truncated`` עובר לדיווח. ופריט
    שסומן לא מוסר מתשובת ``answer_section`` דבר מלבד הכותרת והשורות, ולכן מה שנרשם בו נזרק.
    """
    wanted = [("section", item.section) if isinstance(item, SectionMark) else ("query", item.query) for item in items]
    attempts: list[answer_fit.Attempt] = []
    results = _mark_results(out.get("note"), note_id, wanted, attempts=attempts)
    if len(results) == 1 and results[0].get("ok") is False:
        return attempts[0].keep(results[0])
    found = [{"index": index, **result["highlight"]}
             for index, result in enumerate(results) if result.get("ok") is not False]
    missing = {str(index): result for index, result in enumerate(results) if result.get("ok") is False}
    failed = [index for index, result in enumerate(results)
              if result.get("ok") is False and result.get("error") not in _CHECKED_MARK_REFUSALS]
    answer: dict[str, Any]
    if found:
        answer = {**out, "marks": found}
    elif failed:
        answer = {**{key: value for key, value in results[failed[0]].items() if key != "hint"}, "index": failed[0]}
        del missing[str(failed[0])]
    else:
        answer = {"ok": False, "error": MARKS_NOT_FOUND, "note_id": note_id}
    cuts: tuple[answer_fit.Cut, ...] = ()
    if missing:
        answer["not_marked"] = {key: _mark_report(refusal) for key, refusal in missing.items()}
        mapped = next((refusal for refusal in missing.values() if isinstance(refusal.get("toc"), list)), None)
        if mapped is not None:
            answer["toc"] = mapped["toc"]
            answer["toc_truncated"] = mapped.get("toc_truncated") is True
        answer["hint"] = _not_marked_hint(refused_alone=not found, toc=mapped is not None)
        cuts = (("toc", "toc_truncated"),) + tuple(
            (("not_marked", key, name), f"{name}_truncated")
            for name in ("suggestions", "candidates") for key in answer["not_marked"])
    fitted, size = answer_fit.fit_lists(answer, cuts=cuts, budget=OUTPUT_BYTE_BUDGET, record=True)
    if fitted is None:
        return {"ok": False, "note_id": note_id, **answer_fit.too_large(size)}
    for index in failed:
        attempts[index].keep(fitted)
    return fitted


def _mark_results(
    note: Any, note_id: str, wanted: list[tuple[str, str]], *, attempts: list[answer_fit.Attempt] | None = None,
) -> list[dict[str, Any]]:
    """תשובה לכל פריט, בסדר — ``{"ok": True, "highlight": {...}}`` או הסירוב שלו. **הפונקציה האחת** של
    :func:`_note_highlight` (פריט יחיד) ושל :func:`_note_marks_answer` (רשימה), כדי שפריט ברשימה ייענה בדיוק כמו
    הפרמטר היחיד. ``wanted`` — ``("section", כותרת)`` או ``("query", טקסט)``. הפתק מפורסר **פעם אחת לכל הקטעים**, ורק
    כשיש קטע; סירוב של הפרסר הוא התשובה של כל קטע.

    ``attempts`` — רשימה: כל פריט נענה בתוך ``answer_fit.attempt`` משלו, והניסיונות נוספים אליה בסדר הפריטים, כדי
    שהקורא יחליט לפי מה שיוצא מה מהם נשמר בפנקס (:func:`_note_marks_answer`). ``None`` — הכול נרשם כרגיל: זה
    :func:`_note_highlight`, של ``section`` ו-``query``, שהתשובה שלו יוצאת תמיד.
    """
    content = note.get("content") if isinstance(note, dict) else None
    text = content if isinstance(content, str) else ""
    context = {"note_id": note_id}
    parsed: Any = None
    results: list[dict[str, Any]] = []
    for kind, value in wanted:
        with (answer_fit.attempt() if attempts is not None else contextlib.nullcontext()) as trial:
            if kind == "query":
                found = scan_file_query(text, value, max_results=1, context_lines=0, byte_budget=OUTPUT_BYTE_BUDGET)
                if not found["total"]:
                    results.append({
                        "ok": False, "error": SHOW_NOTE_NO_MATCH, "note_id": note_id,
                        "hint": "query does not appear in this note — check the text, or show the note without query.",
                    })
                else:
                    results.append({"ok": True, "highlight": {"kind": "query", "query": value}})
            else:
                from . import docs_handlers
                from services import md_parser

                if parsed is None:
                    parsed = docs_handlers.parse_with_refusals(md_parser, text, context)
                if isinstance(parsed, dict):
                    results.append(parsed)
                else:
                    answer = docs_handlers.answer_section(docs_handlers.LoadedDocument(parsed, context), section=value)
                    if answer.get("ok") is False:
                        results.append(answer)
                    else:
                        results.append({"ok": True, "highlight": {
                            "kind": "section", "title": answer["section"], "line_range": list(answer["line_range"]),
                        }})
        if attempts is not None:
            attempts.append(trial)
    return results


def _note_highlight(note: Any, note_id: str, *, section: Any, query: Any) -> dict[str, Any]:
    """מה הכרטיס של ``codekeeper_show_note`` מסמן — ``{"ok": True, "highlight": {...}}`` — או הסירוב.

    **``section``: אותה פונקציה של** ``codekeeper_get_file``. הגוף מפורסר ב-
    ``docs_handlers.parse_with_refusals`` ונענה ב-``docs_handlers.answer_section``, כמו קובץ
    Markdown שמור (``_apply_sections_to_file`` ב-``mcp_server/backend.py``) — ולכן התאמת הכותרת,
    כותרת שמופיעה פעמיים (``ambiguous_section`` עם מועמדים) וכותרת שלא נמצאה (``section_not_found``
    עם הצעות ומפת כותרות) הן אותן תשובות בשני הכלים. מה שנלקח מהתשובה הוא ``line_range`` — הקטע
    כולו, מהכותרת ועד הכותרת הבאה מאותה רמה או גבוהה ממנה, בלי קשר לעימוד של הטקסט — ושם הכותרת.
    השורות ממוספרות מ-1, ב-``split("\\n")`` — הפיצול של ``md_parser`` ושל ``lines=``.

    **``query``: אותה סריקה של** ``codekeeper_get_file`` (:func:`scan_file_query`) — מחרוזת מילולית,
    בלי רגישות לרישיות, שורה אחר שורה. ההבדל המכוון: שם אפס מופעים הוא הצלחה עם רשימה ריקה, וכאן
    הוא :data:`SHOW_NOTE_NO_MATCH`, כי כרטיס בלי סימון היה נראה לסוכן כמו סימון שעבד. מה הכרטיס מסמן
    בפועל — ``TextHighlight`` על הטקסט המוצג; ראו ``applyMark`` ב-``note_view.js``.

    הגוף הוא :func:`_mark_results` על פריט אחד — אותה פונקציה שעונה על כל פריט של ``marks``. ``docs_handlers``
    מיובא שם **בתוך הפונקציה**: הוא מייבא מהמודול הזה, וייבוא ברמת המודול היה מעגלי — אותו נימוק כמו ב-
    :func:`file_section_error`.
    """
    return _mark_results(note, note_id, [("query", query) if query is not None else ("section", section)])[0]


def save_note_from_view(
    backend: Any,
    user_id: int,
    *,
    note_id: Any,
    content: Any,
    expected_content_sha256: Any,
    is_admin: bool,
) -> dict[str, Any]:
    """שמירה של פתק שנערך **בתצוגה בתוך Claude** — הגוף של ``codekeeper_note_view_save``.

    **לא מסלול כתיבה שלישי.** הסדר הוא של :func:`note_str_replace` — קריאה, בדיקה שהגוף לא
    השתנה, וכתיבה מותנית — דרך אותו :func:`_write_note_body`: אותה בדיקת גוף, אותה דריסה
    מותנית בתוכן, ואותה גרסה בהיסטוריה לפני הדריסה. ההבדלים:

    - **השער הוא של התצוגה** (:func:`_readable_note`): מה שאפשר לראות ב-``codekeeper_show_note``
      אפשר לשמור, ופתק ריפו פתוח לאדמין בלבד.
    - **הגרסה שהעריכה נבנתה עליה היא ``expected_content_sha256``, והיא חובה** — ה-``content_sha256``
      שהתצוגה קיבלה עם הפתק. בלעדיה העריכה הייתה דורסת עדכון שהגיע מהוובאפ או מסוכן בזמן
      שהמשתמש הקליד. hash שאינו תואם לגוף שבמסד הוא ``conflict``, ושום דבר לא נכתב.
    - **הגוף נשלח שלם** — זו תיבת טקסט, לא מצא-והחלף.
    - **התשובה נושאת את הגוף**, בניגוד לכל כלי כתיבה שהמודל רואה: היא חוזרת לדף ולא למודל, והדף
      מעדכן ממנה את הגרסה שהוא מחזיק (``for_note_view=True``, ראו ``backend._note_write_answer``).

    ``conflict`` יכול להגיע משני מקומות: מההשוואה כאן (הפתק השתנה מאז שהתצוגה קיבלה אותו), או
    מהכתיבה המותנית (השתנה בין הקריאה כאן לכתיבה). בשניהם התצוגה קוראת את הפתק מחדש.
    """
    nid = _clean_note_id(note_id)
    if nid is None:
        return {"ok": False, "error": "invalid_note_id"}
    bad_expected = (
        _invalid_expected_sha256(expected_content_sha256, hint=_NOTE_SHA256_HINT)
        if expected_content_sha256 is not None
        else {"ok": False, "error": "invalid_expected_content_sha256", "hint": _NOTE_SHA256_HINT}
    )
    if bad_expected:
        return bad_expected
    current = _readable_note(
        backend, user_id, note_id=nid, is_admin=is_admin, with_version=False, for_note_view=False)
    if not current.get("ok"):
        return current
    note = current.get("note") if isinstance(current.get("note"), dict) else {}
    body = note.get("content")
    stored = note.get("content_sha256")
    # גוף שאינו מחרוזת אינו מקבל hash (``_as_note_hashed``), ולכן אין מול מה לוודא — ``conflict``
    # ולא דריסה: הכרעה סגורה, כמו כל שער כאן.
    if not isinstance(body, str) or not isinstance(stored, str) or stored.lower() != expected_content_sha256.lower():
        return {
            "ok": False,
            "error": "conflict",
            "hint": "the note changed since the view received it — read it again",
        }
    res = _write_note_body(backend, user_id, nid, current_body=body, new_body=content, for_note_view=True)
    if not res.get("ok"):
        return res
    out: dict[str, Any] = {"ok": True, "note": res.get("note")}
    out.update(_save_verification(res))
    return out


# -- שרשורי תגובות על פתקים ----------------------------------------------------
#
# המודל והכללים יושבים ב-``note_threads`` (מודול שורש טהור, משותף עם הוובאפ); כאן
# החיווט של ה-MCP: הקלט מהסוכן, השער, והתשובה בתוך ``OUTPUT_BYTE_BUDGET``.

#: הערכים של ``part`` ב-``codekeeper_get_note``. הראשון הוא ברירת המחדל.
NOTE_PARTS = ("all", "threads")

#: כמה תגובות אחרונות מוצגות לכל שרשור פתוח בקריאת ברירת המחדל (``part="all"``).
#: שרשור טיפוסי הוא שניים-שלושה סבבים (האפיון), ולכן הוא מוצג במלואו; שרשור ארוך מזה
#: מציג את האחרונות ואת ``earlier_comments``, ו-``part="threads"`` קורא אותו שלם.
NOTE_THREAD_DEFAULT_TAIL = 10

_THREADS_HINT_ALL = (
    'Resolved threads are collapsed, and earlier_comments counts comments not shown. Read a '
    'thread in full with part="threads" and thread_id; part="threads" alone lists every thread '
    "without the note body."
)
_THREADS_HINT_PART = (
    'A thread without "comments" did not fit this reply: read it with thread_id.'
)
_THREADS_UNAVAILABLE_HINT = "the comment threads could not be read right now — try again"


@functools.cache
def _thread_cost_bounds() -> tuple[int, int, int, int]:
    """חסמים עליונים על מה ששורת שרשור מוסיפה לרשימה ``threads`` — כפי שהיא נשלחת.

    ``(שורה מקופלת, בסיס של שורה עם תגובות, תוספת לכל תגובה בלי גוף, גוף תגובה)``.
    נמדדים על שורה ותגובה **במקרה הגרוע** — הנפתר (``resolved_by`` מלא), עם שם לקוח
    ו-``working_on`` בתקרה ובתווי בקרה (שש בתים כל אחד ב-JSON) — דרך אותו
    ``list_item_cost`` שבו כל רשימה בשרת נמדדת, ולא נספרים ביד. גוף התגובה נספר בנפרד,
    מ-``body_bytes`` השמור, ולכן כאן התגובה נמדדת עם גוף ריק.

    **לתגובה יש שתי צורות** (``ProductionBackend._as_comment``): תגובה, וכשנערכה — עם
    ``edited_at``, וכשסוכן סימן אותה "עצר ומחכה לך" — עם ``blocks_on_user`` (הכבדה נמדדת עם שניהם); ו"התגובה
    נמחקה" — ``id``, ``created_at`` ו-``deleted_at``, בלי כותב ובלי גוף.
    התוספת לכל תגובה היא הכבדה מבין שתיהן, כפי שהן נמדדות, ולא הנחה על איזו מהן כבדה: שדה שיתווסף
    לאחת מהן נכנס לחסם מעצמו, כל עוד הוא נוסף גם כאן.
    """
    from .answer_size import list_item_cost

    when = "2026-10-13T18:37:37.076000+00:00"
    who = {
        "kind": AUTHOR_AGENT,
        "client": "\x00" * MAX_CLIENT_NAME_CHARS,
        "working_on": "\x00" * MAX_WORKING_ON_CHARS,
    }
    row = {
        "id": "f" * 24, "number": 10**9, "status": STATUS_RESOLVED,
        "comment_count": MAX_COMMENTS_PER_THREAD, "last_author_kind": AUTHOR_AGENT,
        "last_at": when, "created_at": when, "resolved_by": who, "resolved_at": when,
        "earlier_comments": MAX_COMMENTS_PER_THREAD,
    }
    shapes = (
        {"id": "f" * 24, "author": who, "body": "", "created_at": when, "edited_at": when,
         BLOCKS_ON_USER_FIELD: True},
        {"id": "f" * 24, "created_at": when, "deleted_at": when},
    )
    collapsed = list_item_cost(row, depth=0)
    base = step = 0
    for comment in shapes:
        one = list_item_cost({**row, "comments": [comment]}, depth=0)
        two = list_item_cost({**row, "comments": [comment, comment]}, depth=0)
        step = max(step, two - one)
        base = max(base, one - (two - one))
    body_max = MAX_COMMENT_CHARS * len("\\u0000") + len('""')
    return collapsed, base, step, body_max


#: הסיכומים של שרשור — כולם נגזרים מרשימת התגובות: הספירה היא מספר התגובות, הכותב והזמן
#: האחרונים הם של התגובה האחרונה, ו-``created_at`` של השרשור הוא הזמן של התגובה הראשונה
#: (``note_threads.create_thread`` כותב את אותו רגע לשלושתם).
_THREAD_SUMMARY_KEYS = ("comment_count", "last_author_kind", "last_at", "created_at")


def _thread_row(meta: dict[str, Any], *, comments: list | None = None, earlier: int = 0) -> dict[str, Any]:
    """שורת שרשור בתשובה. ``comments`` חסר — השורה מקופלת (אין מפתח ``comments`` בכלל).

    **הסיכומים (:data:`_THREAD_SUMMARY_KEYS`) חוזרים רק כשלא כל התגובות של השרשור בשורה**: שורה
    מקופלת (שרשור שנפתר ב-``part="all"``, או שלא נכנס בתקציב), או שורה עם ``earlier_comments``.
    שם הם כל מה שידוע על מה שלא הוצג — למשל שמישהו הגיב בשרשור אחרי שנסגר. כשכל התגובות בשורה
    הם כפילות שלהן. ``resolved_by`` ו-``resolved_at`` חוזרים בכל שרשור שנפתר.

    **הצורה הרזה נבנית כאן, לפני המדידה** (``_with_threads`` מודד את השורות שנבנו כאן), ולא
    כהשמטה אחריה: ``fit_lists`` רושם את מה שנמדד, ו-``answer_fits_match_what_was_sent`` ב-
    ``tests/conftest.py`` נופל כשמה שנמדד אינו מה שנשלח. החסמים של :func:`_thread_cost_bounds`
    נמדדים על השורה הכבדה ביותר — מקופלת, עם כל הסיכומים — ולכן נשארים חסם עליון.
    """
    row: dict[str, Any] = {
        "id": meta.get("id"),
        "number": meta.get("number"),
        "status": meta.get("status"),
    }
    if comments is None or earlier:
        row.update({key: meta.get(key) for key in _THREAD_SUMMARY_KEYS})
    if meta.get("status") == STATUS_RESOLVED:
        row["resolved_by"] = meta.get("resolved_by")
        row["resolved_at"] = meta.get("resolved_at")
    if comments is not None:
        if earlier:
            row["earlier_comments"] = earlier
        row["comments"] = comments
    return row


def _plan_threads(
    meta_rows: list[dict[str, Any]], *, part: str, room: int
) -> tuple[list[tuple[dict[str, Any], int]], int, int]:
    """אילו שרשורים יוצגו עם תגובות ואילו מקופלים — **לפני** שתגובה כלשהי נקראת מהמסד.

    לכל שרשור, בסדר התצוגה: כמה תגובות הוא מבקש (``part="all"``: הפתוח — עד
    :data:`NOTE_THREAD_DEFAULT_TAIL` האחרונות, הנפתר — אף אחת; ``part="threads"`` — כולן),
    והאם החסם העליון שלו נכנס במקום שנשאר (:func:`_thread_cost_bounds`, וגופי התגובות
    מהמונה ``body_bytes`` השמור). שרשור שאינו נכנס עם תגובותיו מוצג מקופל; וכשגם שורה
    מקופלת אינה נכנסת, הוא — וכל מה שאחריו — יורד מהרשימה.

    כך מה שנקרא מהמסד הוא מה שנשלח (``work-disproportionate-to-answer``): שרשור שלא
    ייכנס אינו נשלף, גם כשיש עשרות כאלה.

    :returns: ``([(meta, כמה תגובות לטעון — 0 למקופל), ...], withheld, dropped)`` —
        כמה שרשורים הוצגו בלי התגובות שביקשו בגלל התקציב, וכמה ירדו מהרשימה.
    """
    collapsed, base, step, body_max = _thread_cost_bounds()
    plan: list[tuple[dict[str, Any], int]] = []
    withheld = 0
    used = 0
    for index, meta in enumerate(meta_rows):
        count = meta.get("comment_count") if isinstance(meta.get("comment_count"), int) else 0
        if part == "threads":
            want = count
        else:
            want = min(count, NOTE_THREAD_DEFAULT_TAIL) if meta.get("status") == STATUS_OPEN else 0
        if want > 0:
            stored = meta.get("body_bytes")
            bodies = want * body_max
            if isinstance(stored, int) and stored >= 0:
                bodies = min(bodies, stored)
            cost = base + want * step + bodies
            if used + cost <= room:
                plan.append((meta, want))
                used += cost
                continue
            withheld += 1
        if used + collapsed > room:
            return plan, withheld, len(meta_rows) - index
        plan.append((meta, 0))
        used += collapsed
    return plan, withheld, 0


def _with_threads(
    backend: Any, user_id: int, out: dict[str, Any], *, note_id: str, part: str, thread_id: str | None
) -> dict[str, Any]:
    """``out`` ועוד ``threads`` — בתוך ``OUTPUT_BYTE_BUDGET``, עם סימן על כל מה שלא הוצג.

    התשובה של ``get_note`` הייתה חסומה מראש (גוף פתק עד ``MAX_NOTE_CHARS``), והשרשורים
    שוברים את זה — לכן הם נבנים כאן מול התקציב, **כפי שהתשובה נשלחת**:

    - :func:`_plan_threads` מחליט מה מוצג, מהמונים השמורים; רק אחר כך התגובות נקראות
      (``backend.note_thread_comments``), ורק לשרשורים שיוצגו איתן.
    - שרשור שהוצג בלי (כל) התגובות שביקש נושא ``earlier_comments``; תשובה שבה שרשור
      הוצג מקופל **בגלל התקציב** נושאת ``comments_truncated``, ותשובה שבה שרשורים ירדו
      מהרשימה — ``threads_truncated``. כל חיתוך כזה נרשם (``answer_fit.cut``), כמו כל
      חיתוך בשרת (``tests/conftest.py``, ``answer_fits_match_what_was_sent``).
    - ``threads_hint`` כשמשהו לא הוצג במלואו — איך לקרוא אותו.
    - ``fit_lists`` בסוף הוא רשת: החסמים עליונים, ולכן היא אינה אמורה לחתוך.

    שרשור יחיד (``thread_id``) תמיד נכנס: ``MAX_THREAD_BODY_BYTES`` נבחר בדיוק כך
    (``tests/test_note_threads_mcp.py`` בונה את השרשור הגרוע ביותר ומודד).

    כשל בקריאת השרשורים: ב-``part="all"`` הפתק חוזר עם ``threads: null`` ו-
    ``threads_error`` — "לא ידוע", ולא "אין שרשורים"; ב-``part="threads"`` — סירוב.
    """
    from .answer_fit import cut, fit_lists, too_large
    from .answer_size import NONEMPTY_LIST_BYTES, OUTPUT_BYTE_BUDGET, wire_json

    meta_rows = backend.note_threads(user_id, note_id=note_id)
    if meta_rows is None:
        if part == "threads":
            return {"ok": False, "error": "threads_unavailable", "hint": _THREADS_UNAVAILABLE_HINT}
        return {**out, "threads": None, "threads_error": "threads_unavailable"}

    if thread_id is not None:
        meta_rows = [meta for meta in meta_rows if meta.get("id") == thread_id]
        if not meta_rows:
            return {"ok": False, "error": "thread_not_found",
                    "hint": 'list this note\'s threads with part="threads"'}

    hint = _THREADS_HINT_ALL if part == "all" else _THREADS_HINT_PART
    worst_head = {**out, "threads": [], "threads_truncated": True, "comments_truncated": True,
                  "threads_hint": hint}
    room = OUTPUT_BYTE_BUDGET - len(wire_json(worst_head)) - NONEMPTY_LIST_BYTES
    plan, withheld, dropped = _plan_threads(meta_rows, part=part, room=room)

    full = [str(meta["id"]) for meta, want in plan if want and want >= int(meta.get("comment_count") or 0)]
    tails = [str(meta["id"]) for meta, want in plan if want and want < int(meta.get("comment_count") or 0)]
    comments: dict[str, list] = {}
    for ids, tail in ((full, None), (tails, NOTE_THREAD_DEFAULT_TAIL)):
        if not ids:
            continue
        loaded = backend.note_thread_comments(user_id, note_id=note_id, thread_ids=ids, tail=tail)
        if loaded is None:
            if part == "threads":
                return {"ok": False, "error": "threads_unavailable", "hint": _THREADS_UNAVAILABLE_HINT}
            return {**out, "threads": None, "threads_error": "threads_unavailable"}
        comments.update(loaded)

    rows: list[dict[str, Any]] = []
    partial = False
    for meta, want in plan:
        count = int(meta.get("comment_count") or 0)
        if not want:
            rows.append(_thread_row(meta))
            # שורה מקופלת היא "לא הכול" — חוץ משרשור ריק (שאין לו מה להציג).
            partial = partial or count > 0
            continue
        shown = list(comments.get(str(meta["id"])) or [])
        earlier = max(count - len(shown), 0)
        partial = partial or earlier > 0
        rows.append(_thread_row(meta, comments=shown, earlier=earlier))

    answer = {**out, "threads": rows}
    if withheld:
        answer["comments_truncated"] = True
        cut(withheld=withheld, of=len(meta_rows))
    if dropped:
        answer["threads_truncated"] = True
        cut(returned=len(rows), of=len(meta_rows))
    if partial or withheld or dropped:
        answer["threads_hint"] = hint
    fitted, size = fit_lists(answer, cuts=(("threads", "threads_truncated"),),
                             budget=OUTPUT_BYTE_BUDGET, record=True)
    if fitted is None:
        return {"ok": False, **too_large(size),
                "hint": 'read the threads without the note body: part="threads"'}
    return fitted


#: ההפניה לכל סירוב של :func:`comment_note` שיש לו המשך — קוד ← משפט.
_COMMENT_HINTS = {
    "thread_full": "this thread is full — start a new thread on the note (omit thread_id)",
    "thread_too_long": "this thread is too long — start a new thread on the note (omit thread_id)",
    "thread_not_found": 'list this note\'s threads with codekeeper_get_note part="threads"',
    "already_resolved": "the thread is already resolved — reply with thread_id to reopen it",
    "conflict": "the thread kept changing while this was written — read it and try again",
    "blocks_on_user_with_resolve": (
        "closing a thread cannot wait for an answer — reply without resolve to wait for the user, "
        "or close it without blocks_on_user"
    ),
    "blocks_on_user_with_reopen_false": (
        "a reply that leaves the thread resolved cannot wait for an answer — leave reopen at its "
        "default to reopen the thread, or reply without blocks_on_user"
    ),
}

#: הסירוב על סימון "עצר ומחכה לך" על פתק בארכיון — אותו קוד של החותמת "הוחלט בלעדיך" (``note_archived``). ``hint``
#: אומר מה כן אפשר: תגובה רגילה על פתק בארכיון עדיין נכתבת, כמו לפני שהסימון נוסף.
_BLOCKS_ON_ARCHIVED_NOTE_HINT = (
    "This note is in the archive, so no comment on it can wait for the user (blocks_on_user), and nothing "
    "of this call was written. A comment without blocks_on_user is still possible."
)


def comment_note(
    backend: Any,
    user_id: int,
    *,
    note_id: Any,
    working_on: Any,
    body: Any = None,
    thread_id: Any = None,
    resolve: Any = False,
    reopen: Any = True,
    blocks_on_user: Any = False,
    client: Any,
    is_admin: bool,
    expected_unicode_escapes: Any = None,
) -> dict[str, Any]:
    """תגובה על פתק: שרשור חדש, תשובה בשרשור, או סגירה — הכלי ``codekeeper_comment_note``.

    | ארגומנטים | מה קורה |
    | ``body`` בלי ``thread_id`` | שרשור חדש על הפתק |
    | ``body`` + ``thread_id`` | תשובה. שרשור שנפתר נפתח מחדש — אלא אם ``reopen=False`` |
    | ``thread_id`` + ``resolve=True`` | סגירה; ``body`` אופציונלי, כמשפט סיכום |

    **``blocks_on_user=True`` — "עצר ומחכה לך"** (``note_threads.BLOCKS_ON_USER_FIELD``): התגובה הזו עצרה את העבודה של
    הסוכן עד שהמשתמש יענה, והבועה שלה דופקת בוובאפ. נדלק רק ב-``True`` ממש, כמו ``resolve``. מותר רק עם ``body``,
    בשרשור חדש או בתשובה: עם ``resolve`` או עם ``reopen=False`` — סירוב בשלב הקלט
    (``note_threads.blocks_on_user_error``), ועל פתק בארכיון — ``note_archived`` אחרי השער, ושום דבר לא נכתב.

    **הסדר הוא החוזה.** קודם הקלט (``note_id``, ``working_on``, הגוף, ``thread_id``) — בלי
    לגעת במסד; אחר כך **השער של הפתק** (:func:`_readable_note`, אותו קוד של
    ``codekeeper_get_note``): פתק של משתמש אחר, ופתק ריפו למי שאינו אדמין, עונים
    ``not_found`` ושום דבר לא נכתב. השער נבדק על הפתק **לפני כל כתיבה**, ולא נגזר מקיום
    ``thread_id`` — ``thread_id`` של משתמש אחר הוא בדיוק IDOR (הלקח של 4.13). ורק אחרי
    השער — הכתיבה עצמה, שגם היא תחומה ל-``(user_id, note_id)``, כך ש-``thread_id`` של פתק
    אחר עונה ``thread_not_found``.

    ``client`` הוא שם הלקוח **מהחיבור** (``client_identity.connected_client_name``), ולעולם
    לא פרמטר של הכלי; ``working_on`` הוא מה שהסוכן אומר על עצמו, ולכן הוא נבדק כאן.
    ``resolve`` נדלק רק ב-``True`` ממש, ו-``reopen`` נכבה רק ב-``False`` ממש — ערך שאינו
    בוליאני אינו משנה את ברירת המחדל.

    ``expected_unicode_escapes`` — השער של escape של יוניקוד על ``body`` (ההערה מעל
    ``UNICODE_ESCAPE_RE``), עם בדיקות הקלט ולפני השער של הפתק. **הצהרה בלי ``body``** — סגירה
    בלי משפט סיכום — נענית בסירוב משלה (:func:`_declared_without_text`), ולא נסגר דבר.
    ``working_on`` אינו נספר.
    """
    nid = _clean_note_id(note_id)
    if nid is None:
        return {"ok": False, "error": "invalid_note_id"}
    doing = working_on_or_error(working_on)
    if isinstance(doing, dict):
        return doing
    resolving = resolve is True
    tid: str | None = None
    if thread_id is not None:
        tid = parse_thread_id(thread_id)
        if tid is None:
            return {"ok": False, "error": "invalid_thread_id"}
    elif resolving:
        return {"ok": False, "error": "resolve_needs_thread_id",
                "hint": "resolve closes an existing thread: pass its thread_id"}
    if body is None and not resolving:
        return {"ok": False, "error": "body_required"}
    if body is not None:
        refused = comment_body_error(body)
        if refused:
            return refused
    blocking = blocks_on_user is True
    if blocking:
        refused = blocks_on_user_error(resolve=resolving, reopen=reopen is not False)
        if refused:
            return {**refused, "hint": _COMMENT_HINTS[str(refused["error"])]}
    counted = UNICODE_ESCAPES_COUNTED["codekeeper_comment_note"]
    bad_count = _invalid_expected_unicode_escapes(expected_unicode_escapes, counted)
    if bad_count is not None:
        return bad_count
    if body is None:
        if expected_unicode_escapes is not None:
            return _declared_without_text(counted[0])
    else:
        escapes_refused = _unicode_escapes_refusal(
            "codekeeper_comment_note", expected_unicode_escapes, body, after=_RESEND_THE_CALL
        )
        if escapes_refused is not None:
            return escapes_refused

    current = _readable_note(
        backend, user_id, note_id=nid, is_admin=is_admin, with_version=False, for_note_view=False)
    if not current.get("ok"):
        return current
    # **סימון על פתק בארכיון — סירוב, ושום דבר לא נכתב.** ``archived_at`` שאינו ``None`` הוא ההגדרה של פתק בארכיון
    # (``active_notes_filter``), והשער מחזיר אותו בתוך ``note`` רק כשהוא קיים (``_NOTE_FIELDS``: ``WHEN_SET``). תגובה
    # בלי סימון על פתק כזה נכתבת כמו קודם. **הבדיקה והכתיבה אינן אטומיות** — השרשורים באוסף אחר — וזה מתועד
    # ב-``docs/mcp-server-state.rst``, בסעיף ``mcp-note-threads-blocked``.
    note = current.get("note")
    if blocking and isinstance(note, dict) and note.get("archived_at") is not None:
        return {"ok": False, "error": "note_archived", "hint": _BLOCKS_ON_ARCHIVED_NOTE_HINT}

    target_ref = {key: current.get(key) for key in ("target", "file_name", "file_id", "board_id",
                                                     "repo_name", "repo_path") if current.get(key)}
    result = backend.comment_note(
        user_id,
        note_id=nid,
        thread_id=tid,
        author=agent_author(client=client, working_on=doing),
        body=body,
        resolve=resolving,
        reopen=reopen is not False,
        blocks_on_user=blocking,
        target_ref=target_ref,
    )
    if not result.get("ok") and result.get("error") in _COMMENT_HINTS and "hint" not in result:
        return {**result, "hint": _COMMENT_HINTS[str(result["error"])]}
    return result


def _now() -> _dt.datetime:
    """עכשיו, ב-UTC — הרגע היחיד שקביעת תזכורת נמדדת ממנו. פונקציה ולא קריאה ישירה, כמו ``_now`` של
    ``token_store`` ו-``oauth_store``: הטסטים של מעבר שעון מחליפים אותה, ולא את ``datetime`` כולו."""
    return _dt.datetime.now(_dt.timezone.utc)


def _reminder_answer(doc: Any, zone: Any) -> dict[str, Any] | None:
    """תזכורת שהוחלפה או בוטלה, לתשובה: ``remind_at`` (UTC), ו-``local_time`` כשנמסר אזור זמן.

    ``doc`` הוא המסמך שהכתיבה עצמה החזירה (``note_reminder_store``), או ``None`` כשלא הייתה תזכורת
    פעילה — ואז התשובה ``None``. ``remind_at`` שאינו תאריך (מסמך פגום) חוזר ``null`` ולא מופל.
    """
    if not isinstance(doc, dict):
        return None
    value = doc.get("remind_at")
    stored = occurrence_key(value) if isinstance(value, _dt.datetime) else None
    out: dict[str, Any] = {"remind_at": stored.isoformat() if stored is not None else None}
    local = local_echo(stored, zone)
    if local is not None:
        out["local_time"] = local
    return out


def set_note_reminder(
    backend: Any,
    user_id: int,
    *,
    note_id: Any,
    in_minutes: Any = None,
    local_time: Any = None,
    time_zone: Any = None,
    is_admin: bool,
) -> dict[str, Any]:
    """קובע תזכורת לפתק — הכלי ``codekeeper_set_note_reminder``.

    **הסדר הוא החוזה, כמו ב-:func:`comment_note`.** קודם הקלט — ``note_id`` והזמן
    (``reminder_time.resolve_reminder_time``) — בלי לגעת במסד; אחר כך **השער של הפתק**
    (:func:`_readable_note`, אותו קוד של ``codekeeper_get_note``): פתק של משתמש אחר, ופתק ריפו למי
    שאינו אדמין, עונים ``not_found`` ושום דבר לא נכתב. ורק אחרי השער — הכתיבה, שהיא
    ``note_reminder_store.arm_note_reminder``, אותה פונקציה שהראוט של הוובאפ קורא לה.

    **רגע אחד לכל הקריאה** (``now``): ממנו נגזרים הדקות מעכשיו, הבדיקה שהמועד עתידי ושאינו רחוק
    מדי, חותמות הכתיבה, וכמה זמן נשאר — כך שהתשובה עקבית עם עצמה.

    **התשובה מתארת את מה שנשמר:** ``reminder.remind_at`` הוא המועד כפי שהמסד מחזיק אותו —
    ``occurrence_key``, ברזולוציית המילישניות של BSON, אותו מפתח שאישור התזכורת נשען עליו — ו-
    ``local_time`` נגזר ממנו ולא מהקלט (``reminder_time.local_echo``), כך ששעה שנפלה במעבר שעון
    נראית בתשובה כסטייה. ``in_seconds`` — כמה נשאר, מעוגל כלפי מעלה (``seconds_until``): המספר
    היחסי אין לו אזור זמן, ולכן הוא מה שמגלה טעות באזור. ``replaced`` — התזכורת הפעילה שהקביעה
    החליפה, מתוך פעולת הכתיבה עצמה, או ``null``. ``time_zone`` ו-``note_id`` אינם חוזרים: הסוכן שלח
    אותם.
    """
    nid = _clean_note_id(note_id)
    if nid is None:
        return {"ok": False, "error": "invalid_note_id"}
    now = _now()
    when = resolve_reminder_time(in_minutes=in_minutes, local_time=local_time, time_zone=time_zone, now=now)
    if not isinstance(when, ReminderTime):
        return when

    current = _readable_note(
        backend, user_id, note_id=nid, is_admin=is_admin, with_version=False, for_note_view=False)
    if not current.get("ok"):
        return current

    result = backend.set_note_reminder(user_id, note_id=nid, remind_at=when.remind_at, now=now)
    if not result.get("ok"):
        return result
    stored = occurrence_key(when.remind_at)
    reminder: dict[str, Any] = {"remind_at": stored.isoformat()}
    local = local_echo(stored, when.zone)
    if local is not None:
        reminder["local_time"] = local
    reminder["in_seconds"] = seconds_until(stored, now)
    return {"ok": True, "reminder": reminder, "replaced": _reminder_answer(result.get("replaced"), when.zone)}


def cancel_note_reminder(backend: Any, user_id: int, *, note_id: Any, is_admin: bool) -> dict[str, Any]:
    """מבטל את התזכורת של פתק — הכלי ``codekeeper_cancel_note_reminder``.

    **השער לפני כל כתיבה, גם כאן** (:func:`_readable_note`): ביטול הוא מחיקה, ומזהה של פתק שאינו של
    הקורא הוא ``not_found`` ושום דבר לא נמחק — גם לא תזכורת של משתמש אחר שנושאת את אותו ``note_id``.
    הביטול עצמו הוא ``note_reminder_store.cancel_note_reminder``, אותה פונקציה של הוובאפ.

    ``cancelled`` — התזכורת הפעילה שבוטלה, מתוך פעולת המחיקה עצמה, או ``null`` כשלא הייתה. ``null``
    הוא ``ok: true``, כי המצב הסופי הוא מה שביקשו; אבל הוא שם, כדי שסוכן ששלח מזהה של פתק אחר יראה
    שלא בוטל דבר.
    """
    nid = _clean_note_id(note_id)
    if nid is None:
        return {"ok": False, "error": "invalid_note_id"}
    current = _readable_note(
        backend, user_id, note_id=nid, is_admin=is_admin, with_version=False, for_note_view=False)
    if not current.get("ok"):
        return current
    result = backend.cancel_note_reminder(user_id, note_id=nid)
    if not result.get("ok"):
        return result
    return {"ok": True, "cancelled": _reminder_answer(result.get("cancelled"), None)}


def list_note_versions(backend: Any, user_id: int, *, note_id: str) -> dict[str, Any]:
    """Previous revisions of a note — metadata only, newest first."""
    nid = _clean_note_id(note_id)
    if nid is None:
        return {"ok": False, "error": "invalid_note_id"}
    return backend.list_note_versions(user_id, note_id=nid)


def get_note_version(backend: Any, user_id: int, *, note_id: str, version: int) -> dict[str, Any]:
    """Read the content of one previous revision."""
    nid = _clean_note_id(note_id)
    if nid is None:
        return {"ok": False, "error": "invalid_note_id"}
    try:
        ver = int(version)
    except (TypeError, ValueError):
        return {"ok": False, "error": "invalid_version"}
    if ver < 1:
        return {"ok": False, "error": "invalid_version"}
    return backend.get_note_version(user_id, note_id=nid, version=ver)


def search_notes(
    backend: Any,
    user_id: int,
    *,
    query: str,
    is_admin: bool,
    limit: int | None = None,
    search_content: bool = False,
    include_archived: bool = False,
) -> dict[str, Any]:
    """Find sticky notes across the targets (read-only) — the archive only on request.

    **שם כברירת מחדל; תוכן בבקשה מפורשת.** חיפוש השם נשען על
    ``user_title_idx``; הרחבתו לתוכן מוסיפה פרדיקט שאין עליו אינדקס —
    מונגו מתיר אינדקס טקסט אחד לכל אוסף, וזו החלטה חד-כיוונית שלא נשרפת
    כאן. הסריקה נשארת חסומה ל-``user_id`` ולכן אינה COLLSCAN.

    **הדגל קיים בגלל פתק בלי שם.** רוב הפתקים נכתבים בלי כותרת, ולכן היו
    בלתי-נראים לחיפוש לחלוטין — לא "קשים למציאה", אלא בלתי-ניתנים
    למציאה.

    **אורך השאילתה נבדק מול היעד.** תקרת ``MAX_NOTE_TITLE`` נגזרת מכך
    ששאילתה ארוכה משם אפשרי לעולם לא תתפוס דבר — נימוק שאינו חל על
    התוכן, שמגיע עד ``MAX_NOTE_CONTENT``. בדיקה אחת לשני מרחבים הייתה
    פוסלת חיפושים לגיטימיים בגוף הפתק.

    ``limit`` **נחתך ולא נדחה**: מספר גדול מדי הוא בקשה לרוחב, לא שגיאה. מה
    שנאכף בפועל חוזר בתשובה כ-``limit``, מה-backend שמריץ את השאילתה איתו.

    **הארכיון מוסתר בלי ``include_archived``** — בפילטר המשותף
    (``note_search_filter``), כמו בחיפוש של הוובאפ בלי התיבה "כלול ארכיון".
    רק ``True`` עובר הלאה: הכלי מקבל ``bool`` ו-pydantic מפענח אותו, אבל
    ה-handler נקרא גם ישירות, ו-``"false"`` הוא אמת לפי ``bool()``.

    **עם ``search_content`` גם התגובות בשרשורים נבדקות**, באותה מחט של הגוף, ופגיעה
    שנמצאה בתגובה נושאת ``thread_match`` — אבל רק על פתק ש-``codekeeper_get_note``
    היה מחזיר לקורא, ולכן ``is_admin`` הוא **חובה ובלי ברירת מחדל** (K12 §3), כמו
    ב-:func:`get_note`. הכללים — ``backend.search_notes``.
    """
    from sticky_notes_target import MAX_NOTE_TITLE, canonical_title_text, note_search_needle_error

    # **מחט לכל יעד, כי היעדים נשמרו אחרת.**
    #
    # שם עובר ``canonical_title_text`` בכתיבה: כיווץ רצפי רווחים ואיחוד
    # לשורה אחת. תוכן נשמר כמו שנשלח (``_note_content_error``), ולכן מחט
    # התוכן היא השאילתה אחרי ``strip`` בלבד — בלי פענוח, שאחרת ``&amp;``
    # היה מחפש ``&``. מחט אחת לשני הפרדיקטים שוברת בדיוק אחד מהם: מחט
    # קנונית מפספסת תוכן רב-שורתי, ומחט גולמית מפספסת שם שנשמר מכווץ —
    # כלומר הדלקת הדגל הייתה **מורידה** התאמות-שם במקום רק להוסיף
    # התאמות-גוף. זה בדיוק הכשל השקט ש-``repo_notes_filter`` מתעד: נכתב
    # בצורה אחת, מחופש בצורה אחרת.
    #
    # **בלי קיצוץ** באף מחט, כי אחריו בדיקת האורך שמתחת הייתה תמיד
    # שקרית: ``normalize_note_title`` כבר חתך ל-80.
    raw_query = query if isinstance(query, str) else ""
    title_needle = canonical_title_text(raw_query)
    content_needle = raw_query.strip() if search_content else ""
    # מחט השם נבדקת מול תקרת השם; ארוכה ממנה — אין שם כזה, והענף מושמט
    # (בחיפוש-שם-בלבד זו שאילתה שלעולם לא תתפוס, ולכן שגיאה מפורשת).
    if len(title_needle) > MAX_NOTE_TITLE:
        if not search_content:
            return {"ok": False, "error": "query_too_long", "max": MAX_NOTE_TITLE}
        title_needle = ""
    if search_content and len(content_needle) > MAX_NOTE_CONTENT:
        return {"ok": False, "error": "query_too_long", "max": MAX_NOTE_CONTENT}
    # בדיקת הריקנות רצה **אחרי** ההשמטות, ועל המחטים שבאמת יישלחו. היום שתיהן
    # נגזרות מאותה שאילתה אחרי ``strip``, ולכן מחט שם שהושמטה כי היא ארוכה
    # משאירה תמיד מחט תוכן לא ריקה. עד אוקטובר 2026 מחט התוכן עברה ניקוי שיכול
    # היה לרוקן אותה (שאילתה של תווי בקרה), ובדיקה מוקדמת הייתה מפילה את בונה
    # השאילתה על שתי מחטים ריקות במקום להיענות ב-``empty_query``.
    if not title_needle and not content_needle:
        return {"ok": False, "error": "empty_query"}
    # שאילתה שאי אפשר להפוך ל-``$regex`` (NUL) — אותה בדיקה ואותו קוד כמו
    # בחיפוש של הוובאפ, ולפני שהמסד דוחה אותה בחריגה.
    needle_error = note_search_needle_error(raw_query)
    if needle_error:
        return {"ok": False, "error": needle_error}

    return backend.search_notes(
        user_id,
        query=title_needle,
        limit=_clamp(
            limit, MIN_NOTE_SEARCH_RESULTS, MAX_NOTE_SEARCH_RESULTS, DEFAULT_NOTE_SEARCH_RESULTS
        ),
        is_admin=is_admin is True,
        search_content=bool(search_content),
        content_query=content_needle or None,
        include_archived=include_archived is True,
    )


def update_note(
    backend: Any,
    user_id: int,
    *,
    note_id: str,
    content: str | None = None,
    title: str | None = None,
    line: int | None = None,
    color: str | None = None,
    anchor_text: str | None = None,
    is_minimized: bool | None = None,
    expected_unicode_escapes: int | None = None,
    decided_without_you: bool | None = None,
) -> dict[str, Any]:
    """Partial update of a sticky note by its id (in place). When the content changes,
    ``backend.update_note`` keeps the previous body as a version first.

    ``decided_without_you`` — :func:`_decision_stamp_request`. **הדלקה לבדה היא עדכון תקין** (ולא
    ``no_fields_to_update``): היא נכתבת בלי שום שדה אחר, ואינה מזיזה את ``updated_at``. ומה שנשלח איתה נכתב איתה
    באותה כתיבה. פתק בארכיון — ``backend.update_note``.

    ``title`` — שם חדש, כמו שנשלח. ``backend.update_note`` מעביר אותו ב-``title_update_fields``
    (``sticky_notes_target``), אותה פונקציה של ``update_note`` ו-``batch`` בוובאפ: נירמול כמו ביצירה, ו**מה
    שיוצא ריק — מחרוזת ריקה, או רווחים בלבד — מוחק את השם**. לכן גם שם ריק לבד הוא עדכון ולא
    ``no_fields_to_update``. ייחודיות השם וההכרעה על ``duplicate_title`` — ``backend.update_note``.
    ``title`` אינו נספר בשער ה-escape (ההערה מעל ``UNICODE_ESCAPE_RE``).

    **טיפוס שאינו ``str`` נדחה ב-``invalid_title`` לפני כל כתיבה** — לא כאן, אלא ב-``title_update_fields``
    שה-backend קורא לה: שם הגבול נשמר לכל הכותבים, גם לשני המסלולים של הוובאפ, שאין בהם pydantic.
    דרך הכלי זה ממילא לא מגיע לכאן: הפרמטר ``str | None``, ו-pydantic דוחה מספר לפני שה-handler רץ
    (``string_type``, נמדד דרך הכלי ב-pydantic 2.12.3, ``tests/test_mcp_note_rename.py``).

    ``expected_unicode_escapes`` — השער של escape של יוניקוד על ``content`` (ההערה מעל
    ``UNICODE_ESCAPE_RE``), לפני הכתיבה — ``backend.update_note`` הוא גם הקריאה. **הצהרה בלי
    ``content``** נענית בסירוב משלה (:func:`_declared_without_text`), ולא נכתב אף שדה אחר
    שנשלח איתה."""
    light, refused = _decision_stamp_request(decided_without_you)
    if refused is not None:
        return refused
    nid = _clean_note_id(note_id)
    if nid is None:
        return {"ok": False, "error": "invalid_note_id"}
    counted = UNICODE_ESCAPES_COUNTED["codekeeper_update_note"]
    bad_count = _invalid_expected_unicode_escapes(expected_unicode_escapes, counted)
    if bad_count is not None:
        return bad_count
    if expected_unicode_escapes is not None and content is None:
        return _declared_without_text(counted[0])

    fields: dict[str, Any] = {}
    if content is not None:
        refused = _note_content_error(content)
        if refused:
            return refused
        fields["content"] = content
    if title is not None:
        fields["title"] = title
    if line is not None:
        line_i = _valid_note_line(line)
        if line_i is None:
            return {"ok": False, "error": "invalid_line", "min": 1, "max": MAX_NOTE_LINE}
        # מעבר לעיגון-שורה מנקה עוגני כותרת/sentinel — כמו הקליינט של הוובאפ
        fields.update({"line_start": line_i, "anchor_id": None, "line_end": None})
    if color is not None:
        # **ולא "נשמט בשקט"**, שהיה משאיר את הפתק בצבעו הישן ומחזיר ``ok``.
        # ``default=None`` כאן פירושו מחרוזת ריקה = "לא ביקשתי לשנות צבע";
        # ערך שאינו נפתר עוצר את העדכון **כולו**, ולכן שום שדה אחר באותה
        # קריאה אינו נכתב למחצה.
        color_s = _note_color_or_error(color, default=None)
        if isinstance(color_s, dict):
            return color_s
        if color_s:
            fields["color"] = color_s
    if anchor_text is not None:
        fields["anchor_text"] = _clean_anchor_text(anchor_text)
    if is_minimized is not None:
        fields["is_minimized"] = bool(is_minimized)

    if not fields and not light:
        return {"ok": False, "error": "no_fields_to_update"}
    if content is not None:
        refused = _unicode_escapes_refusal(
            "codekeeper_update_note", expected_unicode_escapes, content, after=_RESEND_THE_CALL
        )
        if refused is not None:
            return refused
    return backend.update_note(user_id, note_id=nid, fields=fields, **_stamp_kwargs(light))
