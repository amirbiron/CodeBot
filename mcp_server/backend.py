"""Data-access layer for the MCP tools.

Tools/handlers depend on a duck-typed "backend" (any object exposing the read
methods below), so they can be unit-tested with a fake. ``ProductionBackend``
wraps the real in-process database layer (``database.db`` +
``CollectionsManager``) and is imported lazily so this module stays light.

All read paths are ``user_id``-scoped. The one method that touches a
non-user-scoped DB call (``get_file_by_id``) re-checks ownership here.

Per the project's "Smart Projection" rule, list/search results never carry the
heavy ``code``/``content`` fields — full content is returned only by
``get_file`` for an explicit single-file fetch.
"""

from __future__ import annotations

import datetime as _dt
import enum as _enum
import hashlib
import os
import threading
import time as _time
import logging
import uuid as _uuid
from typing import Any, Callable

from .handlers import (
    MAX_RESULTS_REASON,
    NOT_MARKDOWN,
    QUERY_RESULTS_DEFAULT,
    SECTIONS_UNAVAILABLE_HINT,
    STORED_AS_SENT,
    TOO_LARGE_FOR_SECTIONS,
    apply_line_range,
    count_lines,
    file_read_refusal,
    file_read_request_error,
    normalize_line_range,
    scan_file_query,
)
# קריאה לפי סעיף בקובץ שמור עוברת **באותן פונקציות** של ``codekeeper_docs_get_section``
# — המיפוי של סירובי הפרסר ובניית התשובה — ולא בעותק שלהן. כל הייבואים כאן קלים
# במובן של ``mcp_server/__init__.py``: אין בהם מסד, רשת או קובץ בזמן ייבוא
# (``services.md_parser`` בונה מופע ``markdown-it`` אחד ומחמם אותו, ו-``server.py``
# כבר מייבא את כולם ממילא). התקרה מיובאת ולא מועתקת, כמו ב-``server.py``, ו-
# תקציב הבתים והמדידה שלו מגיעים מ-``answer_size`` — ממקום אחד עם ``read_batch``.
from . import docs_handlers
from .answer_size import (
    ANSWER_TOO_LARGE,
    BYTE_BUDGET_REASON,
    NONEMPTY_LIST_BYTES,
    OUTPUT_BYTE_BUDGET,
    envelope_bytes,
    list_item_cost,
    wire_json,
    with_values,
)
from .answer_fit import attempt, cut, fit_read, fit_refusal, too_large, with_note
from services import md_parser
from services.git_mirror_service import MAX_FILE_SIZE_FOR_DISPLAY
from services.markdown_files import is_markdown_file

# מודול שורש טהור (``datetime`` ו-``typing`` בלבד), ולכן ייבוא ישיר ולא עצל:
# הוא אינו גורר את שכבת המסד. ראו ``file_dates.py``.
from file_dates import as_utc, version_created_at

# המפרט של העלאות ה-MCP — אותו סוג מודול שורש טהור, ומאותה סיבה ייבוא ישיר.
from mcp_uploads import (
    MCP_UPLOADS_COLLECTION,
    UPLOAD_EXPIRES_FIELD,
    UPLOAD_TTL_SECONDS,
    UploadStorageUnavailable,
    is_upload_ttl_index,
    new_upload_id,
)

# גיל התיאור — אותו סוג מודול שורש טהור בדיוק, ולכן אותו ייבוא ישיר.
from file_description import DESCRIPTION_SET_AT_VERSION_FIELD, description_age_field
from file_versions import is_active_version

# שרשורי התגובות על פתקים — המודל והכללים, אותו סוג מודול שורש טהור (משותף עם הוובאפ).
import note_threads

# הכתיבה והביטול של תזכורת פתק — מודול שורש טהור בזמן הייבוא, משותף עם הוובאפ.
import note_reminder_store

# ``DuplicateKeyError`` נדרש כדי להבחין בין "שם תפוס" לבין תקלה אמיתית.
# אותה תבנית ייבוא עמיד שבה משתמש ``webapp/sticky_notes_api``: בסביבות
# בדיקה בלי pymongo, מחלקה מקומית שלא תיזרק לעולם עדיפה על ייבוא שמפיל
# את המודול כולו.
#
# ``PyMongoError`` הוא הבסיס של כל שגיאות pymongo — רשת, בחירת שרת, פקודה שנכשלה
# (נבדק במקור של pymongo 4.15.3, ``pymongo/errors.py``). הקריאה החוזרת אחרי שמירה
# תופסת רק אותו: תקלת מסד היא "לא הצלחתי לקרוא", אבל ``AttributeError`` או
# ``TypeError`` הם באג, ותפיסה שלהם הייתה מציגה באג קבוע כתקלה רגעית.
try:  # type: ignore
    from pymongo.errors import DuplicateKeyError as _DuplicateKeyError  # type: ignore
    from pymongo.errors import PyMongoError as _PyMongoError
except Exception:  # pragma: no cover
    class _DuplicateKeyError(Exception):  # type: ignore
        pass

    class _PyMongoError(Exception):  # type: ignore
        pass


logger = logging.getLogger(__name__)


def _push_events_enabled() -> bool:
    """האם לרשום אירועי התראה על כתיבה דרך ה-MCP. ברירת המחדל: כן.

    הדגל נקרא כאן, **בצד הכותב**, ולא בצד השולח. אירוע שכובה אינו נרשם כלל
    ולא נרשם-ומסונן, ולכן כיבוי אינו מותיר תור שמתמלא בלי שאף אחד קורא ממנו.

    אותה צורת פענוח כמו ``PUSH_NOTIFICATIONS_ENABLED`` ב-``webapp/push_api.py``.
    """
    return os.getenv("MCP_PUSH_NOTIFICATIONS_ENABLED", "true").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


_HEAVY_FIELDS = ("code", "content", "raw_data", "raw_content")

#: תשתית החיפוש הסמנטי, שאינה עניינו של מי שקורא קובץ.
#:
#: ``snippetEmbedding`` לבדו הוא 768 מספרים — כ-9KB בכל תשובה, בלי קשר לגודל
#: הקובץ. הוא היה יוצא גם כשמבקשים שש שורות, וגדול פי כמה מהקובץ עצמו: בדיוק
#: ההפך ממה ש-``lines`` נועד לחסוך. השאר קטנים, אבל אף אחד מהם אינו אומר דבר
#: לצרכן — הם הנהלת חשבונות של ה-EmbeddingWorker.
#:
#: **אף אחד מהם לא נשלף מכאן.** ``snippetEmbedding`` כבר לא נכתב, ונשאר רק
#: במסמכים שעובדו לפני כן (ההסבר ליד ``SNIPPET_SEMANTIC_FIELDS``); הווקטור
#: שהחיפוש קורא הוא ``chunkEmbedding`` באוסף ``snippet_chunks``, בתוך
#: ``$vectorSearch`` (``search_engine.py``). את דגלי העיבוד (``needs_embedding``,
#: ``contentHash``, ``chunkCount`` וכו׳) שולף ``services/embedding_worker.py``
#: דרך projection ייעודי משלו (``database/manager.py``), ולא דרך הכלים כאן.
#:
#: **הרשימה משוכפלת במכוון מ-``SNIPPET_SEMANTIC_FIELDS`` שב-``database/schemas.py``.**
#: ייבוא ישיר היה מריץ את ``database/__init__.py``, שבונה ``DatabaseManager()``
#: בזמן טעינת המודול — בניגוד לכלל שבראש החבילה, שלפיו מודול כאן מייבא רק
#: תלויות קלות. מה שמחזיק את שתי הרשימות צמודות הוא טסט שדורש **שוויון מלא**
#: בשני הכיוונים, כדי ששדה שנוסף שם לא ידלוף לכאן, ושדה שהוסר שם לא יישאר
#: כאן תלוי באוויר.
_SEMANTIC_FIELDS = (
    "snippetEmbedding",
    "needs_embedding",
    "needs_chunking",
    "contentHash",
    "embeddingUpdatedAt",
    "embeddingModelKey",
    "embeddingModel",
    "embeddingApiVersion",
    "embeddingDim",
    "chunkCount",
    "chunkerVersion",
)

class _NoteFieldRule(_enum.Enum):
    """מתי שדה של פתק חוזר בצורה המלאה של פתק (:func:`_as_note`) — ההכרעה על כל שדה.

    **הצורה נבנית כרשימה של מה שחוזר, ולא כ"כל השדות פחות מה שיורד"** — אותו עיקרון של
    :func:`_as_note_ref` ושל :func:`_as_note_summary`: שדה חדש שנכנס ל-:data:`_NOTE_FIELDS`
    חייב כלל, ובלי כלל הוא פשוט לא חוזר. ``tests/test_mcp_note_answer_shape.py`` מחזיק את
    ההכרעות כתובות ביד, ושדה שאין עליו הכרעה שם מפיל אותו.

    **שדה נעדר ו-``null`` הם שני דברים** (``docs/mcp-server.rst``, "אוצר המילים של התשובה"):
    שדה נעדר פירושו "לא רלוונטי לפתק הזה", ו-``null`` פירושו ערך ריק בשדה רלוונטי. לכן ההכרעה
    היא לפי **סוג הפתק** (``sticky_notes_target.note_target_kind``) ולפי מה שהקריאה כתבה, ולא
    לפי "הערך הוא ``null``": ``line_start: null`` בפתק קובץ אומר "צף, לא מעוגן לשורה".
    """

    #: חוזר תמיד.
    ALWAYS = "always"
    #: הגוף — בקריאה ובתשובה שהתצוגה בתוך Claude קוראת, ולא בתשובת כתיבה לסוכן.
    BODY = "body"
    #: חוזר רק כשיש בו ערך (לא ``None`` ולא מחרוזת ריקה) — ארכיון, נעיצה.
    WHEN_SET = "when_set"
    #: חוזר כשיש בו ערך — **וגם כשהקריאה כתבה אותו**, ואז ``null`` כשנמחק: השם. מי ששלח ``title``
    #: ב-``codekeeper_update_note`` רואה **בתשובה מוצלחת** מה נשמר אחרי הנירמול, או ``null`` כשהשם נמחק —
    #: גם כשלא היה שם למחוק — בלי קריאה נוספת (הכרעת המשתמש, 14.12.2026). סירוב (``duplicate_title``) אינו
    #: נושא ``note`` כלל. בכל קריאה אחרת — כמו ``WHEN_SET``.
    WHEN_SET_OR_WRITTEN = "when_set_or_written"
    #: הצבע, פעם אחת — ראו :func:`_note_color_fields`.
    COLOR = "color"
    #: עיגון לקובץ — רק בפתק על קובץ, ושם תמיד (``null`` הוא ערך שם).
    FILE_ANCHOR = "file_anchor"
    #: שדה יעד של לוח / של ריפו — רק בפתק מהסוג הזה, ורק כשהיעד אינו חוזר מחוץ ל-``note``.
    BOARD_TARGET = "board"
    REPO_TARGET = "repo"
    #: מצב ממשק — רק כשהקריאה עצמה כתבה אותו (השדה נשלח בה).
    UI_STATE = "ui_state"


#: שדות הפתק שנחשפים ל-MCP, ועל כל אחד הכלל שלו — **בסדר שבו הם חוזרים**. רזה במכוון: בלי
#: מיקום וגודל בפיקסלים, שהם עניין ויזואלי.
#:
#: **למה שדות היעד כאן בכלל.** תשובת כתיבה מחזירה את הפתק בלי ``target`` חיצוני, ובלי
#: ``board_id`` או ``repo_name``/``repo_path`` בתוך ``note`` עדכון היה מדווח על פתק שאינו יושב
#: בשום מקום. בקריאה (``codekeeper_get_note``, ``codekeeper_show_note``) וברשימות היעד כבר חוזר
#: מחוץ ל-``note`` — ``target`` עם שדות הזיהוי, או ראש הרשימה — ולכן שם הם אינם חוזרים בתוכו:
#: היעד מופיע פעם אחת בכל תשובה. ``archived_at``: פתק בארכיון אינו נושא אף שדה יעד אחר, ו-
#: ``note_target_ref`` של ארכיון אינו נושא שדות, ולכן החותמת חוזרת בתוך ``note``. אותו שדה בתשובת
#: הוובאפ (``webapp/sticky_notes_api._as_note_response``).
#:
#: ``files_page_pinned_at`` (``sticky_notes_target.FILES_PAGE_PIN_FIELD``) — מתי פתק הלוח ננעץ
#: לראש עמוד הקבצים. אינו יעד, אבל הוא עוד מקום שבו הפתק נראה, וסוכן שקורא פתק צריך לראות אותו
#: כמו שהדפדפן רואה.
#:
#: ``decided_without_you_at`` (``sticky_notes_target.DECISION_STAMP_FIELD``) — מתי סוכן הדליק על הפתק את
#: החותמת "הוחלט בלעדיך", כלומר שיש בו החלטות מוצר שהמשתמש עוד לא הכריע עליהן. חוזר רק כשהיא דולקת, כדי שסוכן
#: שקורא את הפתק ידע שההחלטות שבו עוד פתוחות. **"נראתה"** (``DECISION_STAMP_SEEN_FIELD``) **אינו כאן**: הוא מצב של
#: הממשק — איפה החותמת מוצגת — ואינו משנה את מה שהסוכן עושה עם הפתק.
#:
#: **``is_minimized`` ו-``mode`` הם מצב ממשק**, שאינו משנה את מה שהסוכן עושה עם הפתק, ולכן הם
#: חוזרים רק בקריאה שכתבה אותם — שם הסוכן רוצה לראות שהשינוי נקלט.
_NOTE_FIELDS: dict[str, _NoteFieldRule] = {
    "title": _NoteFieldRule.WHEN_SET_OR_WRITTEN,
    "color": _NoteFieldRule.COLOR,
    "board_id": _NoteFieldRule.BOARD_TARGET,
    "repo_name": _NoteFieldRule.REPO_TARGET,
    "repo_path": _NoteFieldRule.REPO_TARGET,
    "line_start": _NoteFieldRule.FILE_ANCHOR,
    "anchor_text": _NoteFieldRule.FILE_ANCHOR,
    "archived_at": _NoteFieldRule.WHEN_SET,
    "files_page_pinned_at": _NoteFieldRule.WHEN_SET,
    "decided_without_you_at": _NoteFieldRule.WHEN_SET,
    "is_minimized": _NoteFieldRule.UI_STATE,
    "mode": _NoteFieldRule.UI_STATE,
    "created_at": _NoteFieldRule.ALWAYS,
    "updated_at": _NoteFieldRule.ALWAYS,
    "content": _NoteFieldRule.BODY,
}

#: הסירוב על הדלקה של החותמת "הוחלט בלעדיך" על פתק בארכיון — אותו קוד של הוובאפ (``409 note_archived`` בנעיצה
#: ובהעברה). ``hint`` אומר לסוכן מה כן אפשר: הארכיון אינו מקום להחלטות למימוש, ופתק שחוזר ממנו ללוח חוזר בלי חותמת.
_STAMP_ON_ARCHIVED_NOTE_HINT = (
    "This note is in the archive, which is no place for decisions waiting to be implemented, so the "
    "decided_without_you stamp cannot be lit on it and nothing of this call was written. Write the "
    "decisions in a note on a board or a file instead."
)


def _stamp_on_archived_note() -> dict[str, Any]:
    return {"ok": False, "error": "note_archived", "hint": _STAMP_ON_ARCHIVED_NOTE_HINT}


#: הסוג של כל כלל יעד, בשמות של ``sticky_notes_target.note_target_kind``.
_TARGET_RULE_KIND = {
    _NoteFieldRule.FILE_ANCHOR: "file",
    _NoteFieldRule.BOARD_TARGET: "board",
    _NoteFieldRule.REPO_TARGET: "repo",
}

class _EnforcedIndex(_enum.Enum):
    """זהות אינדקס אכיפה — במקום שם מחרוזתי שנפתר ב-``getattr``.

    הערך הוא זוג: התווית שמופיעה בלוגים, ומה קורה כל עוד האינדקס לא אומת. שניהם
    כאן כדי שאין שני מקורות אמת לשם, ושאף אינדקס לא יירשם בלי שנאמר מה המחיר של
    היעדרו — ההודעה המשותפת הקודמת ("falling back to a code check") הייתה נכונה
    לאינדקסי השם בלבד, ונרשמה כך גם על גרסאות הפתקים, שבהן הצילום פשוט נדחה.

    **השם אינו "של פתקים", ובכוונה.** המנוע נכתב לפתקים, וגם העלאות ה-MCP נשענות
    עליו (``UPLOAD_TTL``): שם שמצהיר על תחום אחד היה מזמין שינוי לצורכי פתקים
    שמשנה בשקט גם את ההעלאות.
    """

    BOARD_TITLE = ("one_title_per_board", "falling back to a code check")
    REPO_TITLE = ("one_title_per_repo_file", "falling back to a code check")
    NOTE_VERSIONS = ("one_number_per_note_version", "note snapshots are refused")
    UPLOAD_TTL = ("uploads_expire_on_time", "uploads are refused (503)")

    @property
    def label(self) -> str:
        return self.value[0]

    @property
    def meanwhile(self) -> str:
        return self.value[1]


class _IndexGate:
    """מצב הבנייה של אינדקס אכיפה יחיד.

    ``ok`` ו-``retry_at`` יושבים יחד **בכוונה**: הם זוג שנע כיחידה אחת,
    ופיצולם לשני דגלים נפרדים הוא בדיוק מה שמאפשר למישהו לשתף בטעות את
    האחד בין שני אינדקסים ולא את השני.
    """

    __slots__ = ("ok", "retry_at")

    def __init__(self) -> None:
        self.ok = False
        self.retry_at = 0.0


#: שדות הזיהוי שפגיעת חיפוש קוראת מהפתק — **בלי הגוף ובלי תצוגה מקדימה**. הקטע מתגובה
#: (``thread_match``) אינו מכאן: הוא בא מאוסף השרשורים. ראו :func:`_as_note_ref`.
#:
#: **``archived_at`` כאן כי זה שדה הזיהוי של יעד הארכיון**, ו-``note_target_ref``
#: קורא את המסמך שההיטלה הזו החזירה: בלעדיו פגיעה בפתק ארכיון הייתה יוצאת
#: ``target: "unknown"``.
_NOTE_REF_FIELDS = (
    "title", "file_name", "file_id", "board_id", "repo_name", "repo_path", "archived_at",
    "updated_at",
)


def _json_safe(value: Any) -> Any:
    """Recursively convert Mongo/BSON types to JSON-friendly values."""
    if isinstance(value, (_dt.datetime, _dt.date)):
        try:
            return value.isoformat()
        except Exception:
            return str(value)
    if type(value).__name__ == "ObjectId":  # avoid importing bson
        return str(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


def _clean(doc: dict[str, Any], *, include_code: bool = False) -> dict[str, Any]:
    """Serialize a file document. Drops heavy fields unless ``include_code``.

    שדות החיפוש הסמנטי יורדים **תמיד**, גם עם ``include_code``: הם אינם תוכן
    הקובץ אלא תשתית שמתלווה אליו, ומי שביקש את הקוד לא ביקש אותה.

    **גיל התיאור מחושב כאן, ובמכוון במקום אחד ולא בכל כלי בנפרד.**
    ‏``_clean`` הוא הצוואר שכל מסמך קובץ עובר דרכו בשרת הזה —
    ‏``list_files``, ``search_code`` ו-``list_versions`` ישירות, ו-``get_file``
    ו-``save_file`` דרך ``_full``. חישוב בכל קורא היה מוסיף לכל כלי
    חדש דרישה לזכור, והכלי שישכח יחזיר קובץ בלי שום סימן שמשהו חסר בו.
    ההחלטה מתי השדה מופיע בכלל יושבת ב-``file_description``, ליד החישוב.

    **החותמת הגולמית עצמה יורדת מהתשובה.** ``description_age_versions``
    נגזר ממנה וממספר הגרסה, ושני שדות שאומרים את אותו דבר הם רעש שסוכן
    צריך להכריע ביניהם. החותמת היא פרט אחסון, לא ממשק.
    """
    out: dict[str, Any] = {}
    for key, val in (doc or {}).items():
        if key == "_id":
            out["id"] = str(val)
            continue
        if key in _SEMANTIC_FIELDS or key == DESCRIPTION_SET_AT_VERSION_FIELD:
            continue
        if not include_code and key in _HEAVY_FIELDS:
            continue
        out[key] = _json_safe(val)
    # Friendlier alias without dropping the original field.
    if "programming_language" in out:
        out.setdefault("language", out["programming_language"])
    # מה-doc הגולמי ולא מ-``out``: החותמת כבר ירדה ממנו שתי שורות למעלה.
    out.update(description_age_field(doc))
    return out


def _apply_range_to_file(out: dict[str, Any], lines: Any) -> dict[str, Any]:
    """חותך את תוכן הקובץ לטווח שביקשו, בעזרת אותו עוזר משותף.

    **``code`` הוא הטקסט הקנוני.** ``_full`` כבר מבטיח את זה: קטע רגיל
    (``CodeSnippet``) נושא ``code`` בלבד, קובץ גדול (``LargeFile``) נושא
    ``content`` בלבד ו-``_full`` מעתיק אותו ל-``code``. מסמך שנושא את שניהם
    עם ערכים שונים אינו קיים באף אחד משני המודלים. לכן החיתוך נעשה תמיד
    מ-``code``, ו-``content`` — אם הוא קיים — מקבל את אותו ערך חתוך, כדי
    ששני השדות לא ייפרדו בתשובה.

    שגיאת טווח מוחזרת כמעטפת ``{"ok": false, ...}``, ולכן ``get_file`` שב-
    ``server.py`` מזהה אותה ומעביר אותה כמות שהיא במקום ``{"found": true}``.
    """
    bounds = normalize_line_range(lines)
    if isinstance(bounds, str):
        return {"ok": False, "error": bounds}
    sliced = apply_line_range(out.get("code") or "", *bounds)
    if isinstance(sliced, str):
        return {"ok": False, "error": sliced}
    out["code"] = sliced["text"]
    if "content" in out:
        out["content"] = sliced["text"]
    out["range"] = sliced["range"]
    return out


#: ההפניה של סירוב על קריאה מלאה של קובץ שמור שאינו נכנס בתקציב, לפי סוג הקובץ.
#: ב-Markdown הדרך הזולה היא המפה ואז סעיף; בכל קובץ — טווח שורות, או רק השורות שמכילות
#: מחרוזת. ``range.total_lines`` בכל תשובת טווח אומר כמה שורות יש, ולכן אין צורך במספר כאן.
_WHOLE_FILE_HINT_MARKDOWN = (
    "The whole file does not fit in one answer. Read its heading map with toc=true, then "
    "one section with section=\"...\"; or read it in parts with lines=[start, end] "
    "(every answer says total_lines)."
)
_WHOLE_FILE_HINT = (
    "The whole file does not fit in one answer. Read it in parts with lines=[start, end] "
    "(every answer says total_lines), or only the lines that match a string with query=\"...\"."
)
#: שורה אחת שגם לבדה אינה נכנסת: אין טווח קטן יותר, אבל ``query`` מחזיר אותה כקטע חסום.
_LINE_TOO_LARGE_HINT = (
    "Line {line} alone does not fit in one answer, together with the file's metadata. "
    "query=\"...\" returns the lines that match a string, each clipped to a short snippet."
)
#: ``query`` שגם מופע אחד שלו אינו נכנס — קורה רק כשהמטא-דאטה של הקובץ עצמה גדולה.
_QUERY_TOO_LARGE_HINT = (
    "Not even one match fits in one answer next to the file's metadata. Lower "
    "context_lines, or read a line range with lines=[start, end]."
)


def file_read_answer(answer: dict[str, Any], *, ranged: bool) -> dict[str, Any]:
    """התשובה של ``codekeeper_get_file`` על קריאה מלאה או על טווח — בתוך התקציב.

    ``answer`` הוא ``{"found": true, "file": doc}`` שהכלי בונה (``server.py``), ו-
    ``doc`` הוא מה ש-:meth:`ProductionBackend.get_file` מחזיר בשני המצבים האלה: הקובץ
    עם התוכן, ובטווח גם ``range``. המעטפת נבנית שם ולא כאן, כי כאן — ב-backend — כל
    ``file`` בלי תוכן נבנה ב-:func:`_file_meta` (``tests/test_mcp_content_sha256.py``
    סורק את זה), ו-``file`` שיש בו תוכן הוא מה ש-:func:`_full` החזיר.

    **התקציב חל כאן ולא ב-``get_file`` עצמו**, כי ``get_file`` הוא גם הקריאה ש-
    ``edit_file`` ו-``append_file`` בונים עליה (``handlers._load_editable``), והם
    צריכים את התוכן כולו — לא תשובה לסוכן.

    * **תשובה שנכנסת** חוזרת כמו שהייתה עד היום, ``{"found": true, "file": doc}``,
      בית-בית.
    * **טווח שאינו נכנס** נגמר מוקדם על גבול שורה (``answer_fit.fit_line_range``):
      ``range.end`` האמיתי, ``range.truncated`` ו-``range.truncation_reason:
      "byte_budget"``, וממשיכים מ-``end + 1``. בקובץ גדול (``LargeFile``) התוכן יושב
      גם ב-``code`` וגם ב-``content`` (:func:`_full`), ולכן שניהם נחתכים יחד ושניהם
      נספרים. שורה ראשונה שגם לבדה אינה נכנסת — ``answer_too_large``.
    * **קריאה מלאה שאינה נכנסת** — ``answer_too_large`` עם ``bytes`` (גודל התשובה
      שהייתה נשלחת, נמדד ולא מוערך), ``max``, ``file`` (המטא-דאטה בלי התוכן, עם
      ``content_sha256`` של הקובץ המלא) והפניה לפי סוג הקובץ. המדידה מסדרלת את
      התשובה פעם אחת, וזה פרופורציונלי למה שכבר נעשה: המסמך נטען כולו מהמסד, ו-
      ``_full`` כבר חישב hash על כל התוכן.

    ``ranged`` הוא מה שהכלי ביקש (``lines is not None``), ולא ``range`` במסמך — ראו
    ``answer_fit.fit_read``, השגרה האחת ששני כלי הקריאה עוברים בה. כל סירוב עובר
    ``answer_fit.fit_refusal`` עם :data:`_FILE_REFUSAL_CUTS`, כמו כל סירוב אחר על קובץ שמור,
    והכול עובר :func:`_fit_with_file_meta`: כשהמטא-דאטה היא מה שמונע מהתשובה לצאת, היא
    יורדת גם מתשובה מוצלחת, עם הסימן והרמז.
    """
    def build(doc: dict[str, Any], note: str | None) -> dict[str, Any]:
        # המעטפת היא זו ש-``server.py`` בנה, עם המסמך שהשלב הזה נותן — ``_full`` כמו שהוא,
        # או בלי התגיות/התיאור (:func:`_fit_with_file_meta`); ``content_sha256`` לא משתנה.
        attempt_answer = with_values(answer, {("file",): doc})
        if note:
            attempt_answer = {**attempt_answer, "hint": note}
        text_paths = tuple(
            ("file", key) for key in ("code", "content") if isinstance(doc.get(key), str))

        def refuse(size: int, start: int | None) -> dict[str, Any]:
            if start is None:
                described = doc
                markdown = is_markdown_file(doc.get("programming_language"), doc.get("file_name"))
                hint = _WHOLE_FILE_HINT_MARKDOWN if markdown else _WHOLE_FILE_HINT
            else:
                # הסירוב מתאר את הקובץ, לא את הטווח שלא חזר.
                described = {key: value for key, value in doc.items() if key != "range"}
                hint = _LINE_TOO_LARGE_HINT.format(line=start)
            return fit_refusal({
                "ok": False, **too_large(size), "file": _file_meta(described),
                "hint": with_note(hint, note) if note else hint,
            }, _FILE_REFUSAL_CUTS, _FILE_REFUSAL_NOTES)

        return fit_read(attempt_answer, ranged=ranged, text_paths=text_paths,
                        range_path=("file", "range"), refuse=refuse)

    return _fit_with_file_meta(answer["file"], build)


def _apply_query_to_file(
    out: dict[str, Any], query: str, *, context_lines: int, max_results: int, note: str | None = None
) -> dict[str, Any]:
    """מחליף את תוכן הקובץ ב**מופעים** של ``query`` בתוכו.

    אותה תבנית שבה ``outline=true`` מחזיר מפה במקום תוכן ב-
    ``codekeeper_get_repo_file``: המטא-דאטה של הקובץ נשארת, התוכן יורד,
    ובמקומו נכנסים השדות של ``codekeeper_search_repo`` — ``query``, ``count``,
    ``total``, ``results`` ו-``truncated``, באותם שמות בדיוק.

    **התוכן יורד, וזה כל הרעיון.** ``_HEAVY_FIELDS`` הוא אותה רשימה שמסירה את
    התוכן בכל מסלול רשימה/חיפוש אחר בשרת הזה, ולא רשימה שנייה שצריך לזכור
    לעדכן: שדה תוכן חדש שיתווסף לה יורד גם מכאן. ``file`` הוא :func:`_file_meta`,
    ולכן הוא נושא את ``content_sha256`` של הקובץ המלא ולא של המופעים.

    **החיתוך נעשה מ-``code``**, מאותו נימוק בדיוק שכתוב ב-
    :func:`_apply_range_to_file` — ``_full`` כבר מבטיח שהוא הטקסט הקנוני.

    **המעטפת מלאה ולא מסמך.** ``get_file`` ב-``server.py`` עוטף מסמך רגיל
    ב-``{"found": true, "file": ...}``; כאן המעטפת נבנית כאן, ולכן היא נושאת
    ``status`` שמסמן במפורש שזו תשובת מופעים. ``found`` נשאר במקומו כדי
    שצרכן קיים שמסתעף עליו ימשיך לעבוד.

    **תקציב הבתים חל על התשובה כולה, כפי שהיא נשלחת** (#3474). המעטפת נמדדת קודם,
    במקרה הגרוע שלה, והרשומות מקבלות רק את מה שנשאר — כל אחת כפי שהיא יושבת ברשימה
    (``handlers.scan_file_query``). עד #3474 נמדדו רק הרשומות, דחוסות, מול התקציב
    כולו, ותשובה שנמדדה בתוכו יצאה 259,168 בתים. כשגם מופע אחד אינו נכנס — מה
    שקורה רק כשהמטא-דאטה של הקובץ עצמה גדולה — ``answer_too_large``, דרך
    ``answer_fit.fit_refusal`` כמו כל סירוב על קובץ שמור.
    """
    code = out.get("code") or ""
    head = {"found": True, "status": "query", "file": _file_meta(out), "query": query}
    if note:
        # לפני השמורה, כך שגם הרמז נמדד בתקציב (:func:`_fit_with_file_meta`).
        head["hint"] = note
    # **המעטפת במקרה הגרוע, לפני שנכנסת רשומה אחת** — אותה שמורה של ``read_batch._reserve``:
    # ``count`` בתקרה, ``total`` בכל שורות הקובץ (אין יותר מופעים משורות), הדגל דלוק,
    # והסיבה הארוכה מבין השתיים. כך המונים והדגלים האמיתיים לעולם אינם ארוכים ממה
    # שנשמר, ומה שנשאר לרשומות נמדד מול התשובה כפי שהיא נשלחת (#3474).
    worst = {**head, "count": max_results, "total": count_lines(code), "results": [],
             "truncated": True,
             "truncation_reason": max((BYTE_BUDGET_REASON, MAX_RESULTS_REASON), key=len)}
    room = OUTPUT_BYTE_BUDGET - len(wire_json(worst)) - NONEMPTY_LIST_BYTES
    found = scan_file_query(
        code, query, max_results=max_results, context_lines=context_lines, byte_budget=room)
    answer = {**head, **found}
    if found["results"] or not found["total"]:
        size = len(wire_json(answer))
        if size <= OUTPUT_BYTE_BUDGET:
            if answer.get("truncation_reason") == BYTE_BUDGET_REASON:
                # החיתוך נרשם כאן, כשהוא נכנס לתשובה שחוזרת — לא ב-``scan_file_query``,
                # שהתוצאה שלו עוד עשויה להיזרק (הסריקה השנייה למטה, בדרך לסירוב).
                answer["truncation_reason"] = cut(returned=answer["count"], of=answer["total"])
            return answer
    else:
        # יש מופעים ואף אחד מהם לא נכנס. תשובה עם ``count: 0`` ו-``truncated`` הייתה
        # אומרת "יש, אבל לא אראה לך" בלי דרך להמשיך, ולכן זה סירוב — ו-``bytes`` הוא מה
        # שהתשובה הקטנה ביותר שנושאת מופע הייתה צריכה, כמו ב-``section_too_large``.
        first = scan_file_query(code, query, max_results=1, context_lines=context_lines,
                                byte_budget=OUTPUT_BYTE_BUDGET)["results"]
        size = len(wire_json(worst)) + NONEMPTY_LIST_BYTES + sum(map(list_item_cost, first))
    return fit_refusal({
        "ok": False, **too_large(size), "file": _file_meta(out), "query": query,
        "hint": with_note(_QUERY_TOO_LARGE_HINT, note) if note else _QUERY_TOO_LARGE_HINT,
    }, _FILE_REFUSAL_CUTS, _FILE_REFUSAL_NOTES)


#: מה שסירוב על קובץ שמור מוותר עליו במטא-דאטה כדי להיכנס ב-``OUTPUT_BYTE_BUDGET``
#: — ``answer_fit.fit_refusal``, בסדר הזה:
#:
#: * ``tags`` — נחתכות מהסוף, דרך אותו ``answer_fit.fit_lists`` של המפה וההצעות, עם
#:   ``tags_truncated`` לצד התגיות (#3472, SUGG-002).
#: * ``description`` — **יורד שלם**, ובמקומו ``description_bytes``: מספר בתי ה-UTF-8
#:   שלו. מחרוזת אינה נחתכת, כי חיתוך של מחרוזת בלי סימן הוא
#:   ``silent-truncation-at-sink``, ושדה ה-``*_bytes`` מופיע רק כשהתיאור ירד — כך
#:   שהוא הסימן. עד #3460 התיאור נשאר, וסירוב עם תיאור של 200,000 תווים עבריים
#:   יצא 400,523 בתים.
#:
#: ``file_name`` אינו ברשימה: הוא הזהות של הסירוב. ושני הגדולים אינם גדולים היום
#: מסיבה טובה: על התגיות אין תקרה בשום ערוץ (``upload_file_web`` ומסלולי העריכה
#: בוובאפ אינם מגבילים אותן), ותיאור ארוך מ-``FILE_DESCRIPTION_MAX_CHARS`` עדיין
#: נכנס דרך חלק מהערוצים — מי אוכף אותו ואיך, כתוב ליד הקבוע ב-``file_description.py``.
#: השורש בכותבים, ב-#3489. הרשימה כאן היא הרשת שבצד הקריאה, והיא נשארת גם אחרי:
#: מסמכים ישנים כבר שמורים.
#:
#: **וגם תשובה מוצלחת, כשהמטא-דאטה היא מה שעומד בינה לבין התקציב** (WARN-001 בריוויו Han
#: על #3492) — :func:`_fit_with_file_meta`. עד שם רק סירוב ויתר עליהן, ותיאור של 200,000
#: תווים נעל את הקובץ בכל צורה של הכלי. בכל מקרה מה שירד מגיע עם סימן (``tags_truncated``,
#: ``description_bytes``), ותיאור שירד מגיע גם עם :data:`_DESCRIPTION_LEFT_OUT`.
_FILE_REFUSAL_CUTS = (
    (("file", "tags"), "tags_truncated"),
    (("file", "description"), "description_bytes"),
)

#: המשפט שכל תשובה על קובץ שמור נושאת כשהתיאור ירד ממנה — מוצלחת או סירוב — ב-``hint``.
#: הוא מפנה **החוצה**, לכלי שמתקן את התיאור: סירוב שמפנה לצורה אחרת של אותו כלי, שנתקלת
#: באותו תיאור, הוא מעגל (``lines`` שמפנה ל-``query`` שמפנה ל-``lines``).
_DESCRIPTION_LEFT_OUT = (
    "The file's description was left out: it does not fit in one answer next to the rest "
    "(file.description_bytes says how big it is). codekeeper_update_file_description "
    "replaces it with a shorter one."
)
#: ``notes`` של ``answer_fit.fit_refusal``: התיאור שיורד מסירוב מביא איתו את המשפט.
_FILE_REFUSAL_NOTES = {"description_bytes": _DESCRIPTION_LEFT_OUT}
#: הסירובים שנגרמים מגודל — אלה ש-:func:`_fit_with_file_meta` מנסה שוב בלי המטא-דאטה.
#: ``not_markdown`` או ``section_not_found`` אינם תלויים בגודל, ואין מה לנסות.
_SIZE_REFUSALS = frozenset({ANSWER_TOO_LARGE, docs_handlers.SECTION_TOO_LARGE})


def _file_meta_levels(doc: dict[str, Any]) -> list[tuple[dict[str, Any], str | None]]:
    """המסמך בלי המטא-דאטה שמותר לוותר עליה, שלב אחרי שלב — ומשפט הרמז של כל שלב.

    באותו סדר של :data:`_FILE_REFUSAL_CUTS`: קודם התגיות (``tags: []`` ו-``tags_truncated``),
    ואז גם התיאור (יורד שלם, ``description_bytes`` במקומו, ו-:data:`_DESCRIPTION_LEFT_OUT`).
    שדה שאין בו מה לוותר — חסר, ריק, או לא מהטיפוס שנשמר — אינו יוצר שלב, ולכן מסמך בלי
    שניהם אינו מנוסה שוב. המסמך הוא הפלט של ``_full`` בלי שני שדות מטא-דאטה בלבד:
    ``content_sha256`` והתוכן נשארים כמו שהם.
    """
    levels: list[tuple[dict[str, Any], str | None]] = []
    current = doc
    note: str | None = None
    tags = doc.get("tags")
    if isinstance(tags, list) and tags:
        current = {**current, "tags": [], "tags_truncated": True}
        levels.append((current, note))
    description = doc.get("description")
    if isinstance(description, str) and description:
        current = {key: value for key, value in current.items() if key != "description"}
        current["description_bytes"] = len(description.encode("utf-8"))
        note = _DESCRIPTION_LEFT_OUT
        levels.append((current, note))
    return levels


def _metadata_outweighs(answer: dict[str, Any]) -> bool:
    """האם המטא-דאטה שמותר לוותר עליה, **כפי שהיא בתשובה**, גדולה מכל שאר התשובה.

    תשובה שנחתכה בתקציב ממלאת אותו, ולכן מה שהמטא-דאטה תופסת נלקח מהתוכן. כשהיא גדולה
    משאר התשובה כולה — התוכן שחזר קטן ממנה — התשובה היא בעיקר מטא-דאטה, והקריאה כמעט
    חסרת ערך: תיאור של 220,000 בתים השאיר בערך 36,000 לשורות. תיאור קצר רחוק מזה מאוד,
    ולכן קריאת המשך רגילה של קובץ גדול אינה משתנה. המדידה על התשובה עצמה (חסומה בתקציב):
    ה-``file`` שבה, מוחלף בשלב האחרון של :func:`_file_meta_levels` **עליו**.

    **ה-``file`` הזה כבר הותאם, ולא בהכרח נושא את המטא-דאטה של המסמך.** ב-``section_not_found``
    וב-``ambiguous_section`` התגיות נחתכות ראשונות (``refusal_cuts``), וסירוב יכול להוריד גם את
    התיאור — ואז אין בו שום שלב. מטא-דאטה שכבר אינה בתשובה שוקלת בה אפס, ולכן ``False``. עד
    הריוויו השני על #3492 הפונקציה לקחה ``[-1]`` בלי לבדוק, וקובץ Markdown עם תגית אחת ומפה
    גדולה החזיר ``IndexError`` גולמי במקום ``section_not_found``.
    """
    levels = _file_meta_levels(answer["file"])
    if not levels:
        return False
    stripped_file = levels[-1][0]
    whole = len(wire_json(answer))
    rest = len(wire_json(with_values(answer, {("file",): stripped_file})))
    return whole - rest > rest


def _fit_with_file_meta(
    doc: dict[str, Any], build: Callable[[dict[str, Any], str | None], dict[str, Any]]
) -> dict[str, Any]:
    """תשובה על קובץ שמור, כשהמטא-דאטה שלו היא מה שמונע ממנה לצאת (WARN-001, ריוויו Han על #3492).

    ``build(doc, note)`` בונה את התשובה — קריאה מלאה, טווח, ``query``, מפה או סעיף — ומתאים
    אותה לתקציב בעצמו. ``note`` הוא משפט הרמז כשהתיאור ירד, ו-``build`` שם אותו ב-``hint``.
    הכלל, בסדר הזה:

    * **(א) תשובה שנכנסת כמו שהיא** — חוזרת כמו שהיא, בית-בית.
    * **(ב) המטא-דאטה לבדה דוחפת אותה מעל התקציב** — בלי התגיות, ואם צריך גם בלי התיאור, היא
      נכנסת שלמה: חוזרת כך, עם הסימנים והרמז.
    * **(ג) התוכן עצמו גדול מדי** — התשובה עם המטא-דאטה נשארת (טווח שנחתך על גבול שורה, עמוד
      שנגמר מוקדם), **אלא אם** היא סירוב — המטא-דאטה לא השאירה מקום אפילו לשורה אחת או למופע
      אחד — **או** שהמטא-דאטה גדולה מכל שאר התשובה (:func:`_metadata_outweighs`). בשני אלה
      חוזרת התשובה בלי המטא-דאטה.

    ההרחבה האחרונה נוספה אחרי שהכלל (א)–(ג) אושר: תיאור של 200–256KB השאיר שורות בודדות
    לתשובה, והסוכן לא ידע למה. עכשיו גם תשובה כזו נושאת את הסימן ואת הרמז — אבל רק כשהתיאור
    באמת גדול מהתוכן, כך שקובץ עם תיאור קצר אינו משתנה. מה שנחתך או סורב בניסיון שנזרק אינו
    נרשם (``answer_fit.attempt``).
    """
    with attempt() as first:
        answer = build(doc, None)
    refused = answer.get("ok") is False and answer.get("error") in _SIZE_REFUSALS
    levels = _file_meta_levels(doc)
    if not levels or not (refused or first.cut):
        return first.keep(answer)
    for level_doc, note in levels:
        with attempt() as other:
            alternative = build(level_doc, note)
        if not other.cut and not (alternative.get("ok") is False and alternative.get("error") in _SIZE_REFUSALS):
            return other.keep(alternative)  # (ב)
    if refused or _metadata_outweighs(answer):
        return other.keep(alternative)  # (ג)
    return first.keep(answer)


def _apply_sections_to_file(
    out: dict[str, Any],
    *,
    section: str | None,
    max_chars: Any,
    offset: Any,
    max_depth: Any = None,
    note: str | None = None,
) -> dict[str, Any]:
    """מפת הכותרות (``section is None``) או סעיף אחד, במקום תוכן הקובץ.

    **כל העבודה על המסמך היא של** ``codekeeper_docs_get_section``: הפרסור ומיפוי
    הסירובים ב-``docs_handlers.parse_with_refusals``, והתאמת הכותרת, החיתוך,
    העימוד ובניית התשובה ב-``docs_handlers.answer_section``. מה שנוסף כאן הוא רק
    מה שייחודי לקובץ שמור, ובסדר הזה:

    1. **רק Markdown** — לפי הכלל של הוובאפ (``services.markdown_files``). קובץ
       אחר מקבל ``not_markdown`` שמפנה ל-``lines``/``query``, ולא את הקובץ המלא
       בשקט: קורא שביקש מפה וקיבל תוכן לא היה יודע שמה שביקש לא קרה.
    2. **תקרת גודל לפני הפרסור**, בבתים של UTF-8 מול ``MAX_FILE_SIZE_FOR_DISPLAY``
       — אותה תקרה שמראת הריפואים אוכפת לפני שהיא מגישה קובץ לפרסור. מאגר הקריאות
       מקצה לכל חוט את עלות הפרסור של הקלט הגדול ביותר שפרסור מקבל
       (``_PARSE_COST_BYTES`` ב-``server.py``), ובלי הבדיקה הזו קובץ שמור גדול
       ממנה היה הקלט הראשון שעובר אותו. בתים ולא תווים: העלות נמדדה לכל **בית**
       קלט, ותו עברי הוא שני בתים — ספירת תווים הייתה מעבירה קובץ עברי כפול.
    3. פרסור. סירוב של הפרסר חוזר כמו ב-docs, ועם ``hint`` שמפנה ל-``lines``/``query``:
       בקובץ שמור אין ריפו לתקן בו.
    4. **מקום למעטפת.** הצלחה עטופה ב-``found`` וב-``status`` (``toc`` או
       ``section``), ו-``answer_section`` חותך את עמוד הסעיף אל התקציב **פחות
       המעטפת** (``reserve_bytes``) — כך שהתשובה כפי שהיא יוצאת מכאן נכנסת ב-
       ``OUTPUT_BYTE_BUDGET``, ולא רק מה שהיה לפני העטיפה. גודל המעטפת נמדד באותה
       פונקציה שמודדת את התשובה (``answer_size.envelope_bytes``, על ``wire_json``), על
       המעטפת עצמה, ולא נספר ביד.
       אותו תקציב חל על מפת הכותרות, שהרשימה שלה נחתכת מהסוף עד שהיא נכנסת.
       ``section_too_large`` — סעיף שגם עמוד ריק שלו אינו נכנס — ו-``answer_too_large``
       — תשובה שגם בלי אף פריט ברשימות שלה אינה נכנסת — מקבלים את אותו ``hint``
       של שלב 3.
    5. **כל סירוב יוצא דרך** ``answer_fit.fit_refusal`` **עם**
       :data:`_FILE_REFUSAL_CUTS` — אחרי שה-``hint`` כבר בתוכו, כדי שגם הוא נמדד
       בתקציב. תשובה מוצלחת אינה עוברת שם; כשהמטא-דאטה היא מה שמונע ממנה לצאת, היא
       יורדת לפני הבנייה (:func:`_fit_with_file_meta`), ו-``note`` — המשפט על התיאור שירד —
       נכנס למעטפת לפני שהיא נמדדת.

    ``context`` הוא ``{"file": <מטא-דאטה>}`` — :func:`_file_meta`, כמו ב-
    :func:`_apply_query_to_file` — ולכן כל תשובה, גם סירוב, אומרת איזה קובץ ואיזו
    גרסה נקראו, ונושאת את ``content_sha256`` של הקובץ המלא. ``file`` נבנה **לפני**
    ``answer_section``, ולכן ה-hash נמדד בתקציב יחד עם כל השאר ולא נוסף אחריו.
    מעבר למעטפת, הפלט של ``answer_section`` נשאר כמו שהוא.

    תוכן שאינו מחרוזת לא מגיע לכאן: :func:`_full` כבר נפל עליו בקול.
    """
    context = {"file": _file_meta(out)}

    def refuse(refusal: dict[str, Any]) -> dict[str, Any]:
        if note:
            refusal = {**refusal, "hint": with_note(refusal.get("hint"), note)}
        return fit_refusal(refusal, _FILE_REFUSAL_CUTS, _FILE_REFUSAL_NOTES)

    if not is_markdown_file(out.get("programming_language"), out.get("file_name")):
        return refuse(
            {"ok": False, "error": NOT_MARKDOWN, **context, "hint": SECTIONS_UNAVAILABLE_HINT})

    code = out["code"]
    size = len(code.encode("utf-8"))
    if size > MAX_FILE_SIZE_FOR_DISPLAY:
        return refuse({
            "ok": False,
            "error": TOO_LARGE_FOR_SECTIONS,
            "bytes": size,
            "max": MAX_FILE_SIZE_FOR_DISPLAY,
            **context,
            "hint": SECTIONS_UNAVAILABLE_HINT,
        })

    # המודול ולא ``md_parser.parse_document``: ``parse_with_refusals`` פותר את
    # הפונקציה בזמן הקריאה, ולכן מי שמחליף אותה בטסט רואה את זה גם כאן.
    parsed = docs_handlers.parse_with_refusals(md_parser, code, context)
    if isinstance(parsed, dict):
        parsed["hint"] = SECTIONS_UNAVAILABLE_HINT
        return refuse(parsed)

    # רק מה שנשלח עובר הלאה; מה שלא — מקבל את ברירת המחדל של ``answer_section``,
    # שהיא של ``codekeeper_docs_get_section``. ההצמדה היא שלה, במקום אחד.
    paging = {
        name: value
        for name, value in (("max_chars", max_chars), ("offset", offset))
        if value is not None
    }
    envelope = {"found": True, "status": "toc" if section is None else "section"}
    if note:
        envelope["hint"] = note
    reserve = envelope_bytes(envelope)
    answer = docs_handlers.answer_section(
        docs_handlers.LoadedDocument(parsed, context),
        section=section,
        # ``None`` — "לא נשלח" — הוא גם ברירת המחדל שם, ולכן עובר כמו שהוא; ההצמדה שם.
        max_depth=max_depth,
        reserve_bytes=reserve,
        refusal_cuts=_FILE_REFUSAL_CUTS,
        refusal_notes=_FILE_REFUSAL_NOTES,
        **paging,
    )
    if answer.get("ok") is False:
        if answer.get("error") in (docs_handlers.SECTION_TOO_LARGE, ANSWER_TOO_LARGE):
            # לפני מה שכבר שם: ``answer_section`` שם ב-``hint`` רק את המשפט על תיאור
            # שירד מהסירוב (``refusal_notes``), והוא צריך להישאר.
            existing = answer.get("hint")
            answer["hint"] = (with_note(SECTIONS_UNAVAILABLE_HINT, existing) if existing
                              else SECTIONS_UNAVAILABLE_HINT)
        # ``section_not_found`` / ``ambiguous_section`` — כמו שהם, עם ה-TOC וההצעות. שוב
        # דרך ``refuse`` כי ה-``hint`` נוסף אחרי ש-``answer_section`` כבר התאים אותו.
        return refuse(answer)
    return {**envelope, **answer}


def _full(doc: dict[str, Any]) -> dict[str, Any]:
    """Serialize a single file WITH content (regular ``code`` or large ``content``).

    **הנקודה האחת שמחשבת ``content_sha256``**: sha256 בהקס על בתי ה-UTF-8 של
    ``code`` כפי שהוא יוצא מכאן, בלי שום נרמול (BOM, ‏CRLF וירידת שורה בסוף
    נשארים). כל תשובה שמתארת קובץ שמור **בודד** עוברת כאן — ``get_file`` בכל
    מצביו, ותשובות הכתיבה, שקוראות חזרה את מה שנכתב. החישוב קורה לפני כל
    חיתוך, ולכן ה-hash הוא תמיד של הקובץ המלא, גם כשחוזר רק טווח או רק מופעים.

    **ולא ב-:func:`_clean`, אף שהוא הצוואר המשותף.** ``_clean`` משרת גם רשימות, ו-
    ``get_all_versions`` שמאחורי ``list_versions`` מושך את התוכן של כל הגרסאות
    בלי היטלה. חישוב "כשיש תוכן" שם היה נותן hash לכל גרסה ברשימה, ונוכחות השדה
    הייתה תלויה בהיטלה של כל שאילתה. כאן ההחלטה היא של הפונקציה ולא של השאילתה.

    **תוכן שאינו מחרוזת נופל בקול**, ב-``TypeError`` שנושא רק את שם הטיפוס. אין
    מסלול שמירה שכותב דבר כזה, ולכן זה חוזה שנשבר — ולא קלט שיתורגם בשקט ל"קובץ
    ריק" עם hash של מחרוזת ריקה. זה חל גם על שדה חסר (``NoneType``): הכותבים ל-
    ``code_snippets`` — ``Repository.save_code_snippet_returning_id`` והראוטים שכותבים
    ``code_snippets.insert_one`` ב-``webapp/app.py`` — כותבים ``code``, והקריאות שמזינות
    את ``get_file`` (``get_file_by_id``, ``get_version`` ו-``_fetch_latest_version`` ב-
    ``Repository``) מושכות את המסמך בלי היטלה.
    """
    out = _clean(doc, include_code=True)
    if not out.get("code") and out.get("content"):
        out["code"] = out["content"]
    code = out.get("code")
    if not isinstance(code, str):
        raise TypeError(f"stored file content is {type(code).__name__}, not str")
    out["content_sha256"] = _content_sha256(code)
    return out


def _content_sha256(text: str) -> str:
    """sha256 בהקס על בתי ה-UTF-8 של ``text`` — מה שסוכן מחשב מקומית כדי להשוות.

    בדיוק ``hashlib.sha256(text.encode("utf-8")).hexdigest()``, הנוסח שתיאורי הכלים
    נותנים לסוכן. ``encode`` בלי ``errors``: מחרוזת שאינה Unicode תקין לא עוברת
    קידוד BSON ולכן לא נשמרת, וכאן היא הייתה נופלת ולא מגובבת חלקית.
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _live_upload(user_id: int, upload_id: str) -> dict[str, Any]:
    """המסנן של העלאה **חיה** של משתמש: המזהה, הבעלים, ו-``expires_at > now``.

    **מסנן אחד, לשליפה ולמחיקה.** שער חד-פעמיות שמסנן אחרת מהשליפה שלפניו היה
    מוחק — או לא מוחק — משהו אחר ממה שנבדק. ``expires_at`` נבדק כאן ולא רק
    במונגו, כי המחיקה של TTL עצלה (``mcp_uploads.UPLOAD_TTL_EXPIRE_AFTER_SECONDS``),
    ו-``now`` טרי בכל קריאה: העלאה שפקעה בין השליפה למחיקה אינה נצרכת.
    """
    return {
        "upload_id": upload_id,
        "user_id": int(user_id),
        UPLOAD_EXPIRES_FIELD: {"$gt": _dt.datetime.now(_dt.timezone.utc)},
    }


def _upload_storage_error(operation: str) -> UploadStorageUnavailable:
    """רושם שגיאת pymongo של אחסון ההעלאות ומחזיר את החריגה שהקוראים תופסים.

    נקרא רק מתוך ``except _PyMongoError``, ולכן ``exc_info`` הוא החריגה ההיא.
    ``exc_info`` של pymongo נבדק מול 4.15.3 — בלי סיסמה מכתובת החיבור (ראו
    ``save_file``). בלי מזהה ההעלאה ובלי התוכן.
    """
    logger.warning("mcp upload storage: could not %s", operation, exc_info=True)
    return UploadStorageUnavailable(operation)


def _file_meta(out: dict[str, Any]) -> dict[str, Any]:
    """אובייקט ``file`` של תשובה שאינה מחזירה את התוכן: ``_full`` בלי ``_HEAVY_FIELDS``.

    **המקום היחיד ב-backend שבונה ``file`` בלי תוכן.** ``query``, ``toc``/``section``
    ותשובות הכתיבה עוברים כאן, ולכן ``content_sha256`` — ש-``_full`` כבר חישב על
    הקובץ המלא — נשאר בכולם. ``tests/test_mcp_content_sha256.py`` נופל על ``file``
    שנבנה ב-backend בדרך אחרת.

    **וההסרה עצמה היא :func:`_strip_heavy`, ולא עותק שלה** (#3472, SUGG-006): עד
    #3472 הפונקציה הזו החזיקה נוסח שטוח משלה של אותה שורה. על מסמך קובץ של היום — שדות
    שטוחים, ו-``tags`` רשימת מחרוזות — שתי הצורות מחזירות אותו דבר בדיוק; מה שנוסף
    הוא ששדה כבד שיתווסף מחר בתוך אובייקט מקונן יורד גם מכאן.
    """
    return _strip_heavy(out)


def _unverified_saved_file(inserted_id: Any, *, file_name: str, version: Any) -> dict[str, Any]:
    """``file`` מינימלי לתשובת כתיבה שהקריאה החוזרת שלה נכשלה — **בלי hash, במכוון**.

    הכתיבה קרתה (יש ``_id``), אבל אין בידינו את מה שנשמר. hash שהיה נבנה כאן
    היה חייב לבוא מהקלט, וזה בדיוק ה-hash שתמיד "תקין" — הכשל שהשדה בא לתפוס.
    לכן ``stored_as_sent`` הוא ``null`` והשדות הם רק מה שידוע בלי לקרוא: המזהה
    שה-insert החזיר, השם, ומספר הגרסה ש-``Repository`` קבע וכתב.

    נקרא רק מ-:meth:`ProductionBackend.save_file` — וזה נאכף באותו טסט של :func:`_file_meta`.
    """
    return {"id": str(inserted_id), "file_name": file_name, "version": version}


#: עד כמה code points מכל צד של החלון שהשתנה מוחזרים ב-``content_diff``.
CONTENT_DIFF_MAX_CODE_POINTS = 32

#: גודל הבלוק (בתווים) בחיפוש הקידומת והסיומת המשותפות של :func:`_content_diff`.
_DIFF_SCAN_BLOCK = 1 << 14


def _common_prefix_len(a: str, b: str) -> int:
    """אורך הקידומת המשותפת: סריקה בבלוקים, ואז חיפוש בינארי בתוך הבלוק שנבדל.

    כל השוואה היא השוואת slice שרצה ב-C. חיפוש בינארי על כל הקידומת היה מעתיק
    ומשווה בכל צעד את כל מה שלפני האמצע, כלומר עד הקובץ כולו בכל צעד; כאן כל
    צעד של החיפוש נוגע בבלוק אחד בלבד.
    """
    n = min(len(a), len(b))
    start = 0
    while start < n and a[start:start + _DIFF_SCAN_BLOCK] == b[start:start + _DIFF_SCAN_BLOCK]:
        start += _DIFF_SCAN_BLOCK
    if start >= n:
        return n
    lo, hi = start, min(start + _DIFF_SCAN_BLOCK, n)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if a[start:mid] == b[start:mid]:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _common_suffix_len(a: str, b: str, limit: int) -> int:
    """אורך הסיומת המשותפת, עד ``limit`` — כך שהיא לא חופפת את הקידומת המשותפת."""
    len_a, len_b = len(a), len(b)
    done = 0
    while done < limit:
        size = min(_DIFF_SCAN_BLOCK, limit - done)
        if a[len_a - done - size:len_a - done] != b[len_b - done - size:len_b - done]:
            break
        done += size
    if done >= limit:
        return limit
    lo, hi = done, min(done + _DIFF_SCAN_BLOCK, limit)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if a[len_a - mid:len_a - done] == b[len_b - mid:len_b - done]:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _code_points(text: str) -> list[str]:
    return [f"U+{ord(ch):04X}" for ch in text[:CONTENT_DIFF_MAX_CODE_POINTS]]


def _content_diff(intended: str, stored: str) -> dict[str, Any]:
    """סיכום זול של ההבדל בין מה שהכלי התכוון לשמור לבין מה שנשמר. לא diff.

    הקידומת המשותפת והסיומת המשותפת נחתכות, ומה שנשאר ביניהן הוא **החלון**
    שהשתנה. ``line`` הוא מספר השורה של תחילת החלון במונחים של ``lines=``,
    ו-``offset_bytes`` הוא המיקום שלו בבתי UTF-8. מכל צד חוזרים מספר הבתים ועד
    :data:`CONTENT_DIFF_MAX_CODE_POINTS` code points בכתיב ``U+XXXX``.

    **ההשוואה היא תו מול תו, בלי לדעת מה נרמול כלשהו עושה**, ולכן היא תופסת גם
    שינוי שאף אחד עוד לא חשב עליו. על ``str`` תקין זה שקול להשוואה בית מול בית.

    **הסיכום נושא קטעים מהתוכן, ולכן יוצא רק בתשובה לסוכן** — לעולם לא בחריגה
    (הודעת חריגה יוצאת ל-PostHog כ-``$mcp_error_message``, ``mcp_server/analytics.py``)
    ולא בשורת הלוג.
    """
    prefix = _common_prefix_len(intended, stored)
    suffix = _common_suffix_len(intended, stored, min(len(intended), len(stored)) - prefix)
    intended_window = intended[prefix:len(intended) - suffix]
    stored_window = stored[prefix:len(stored) - suffix]
    return {
        "line": intended.count("\n", 0, prefix) + 1,
        "offset_bytes": len(intended[:prefix].encode("utf-8")),
        "intended_bytes": len(intended_window.encode("utf-8")),
        "stored_bytes": len(stored_window.encode("utf-8")),
        "intended_code_points": _code_points(intended_window),
        "stored_code_points": _code_points(stored_window),
        "code_points_truncated": (
            len(intended_window) > CONTENT_DIFF_MAX_CODE_POINTS
            or len(stored_window) > CONTENT_DIFF_MAX_CODE_POINTS
        ),
        "intended_total_bytes": len(intended.encode("utf-8")),
        "stored_total_bytes": len(stored.encode("utf-8")),
    }


def _content_verdict(intended: str, stored: str, *, op: str, where: str) -> dict[str, Any]:
    """``stored_as_sent`` של תשובת כתיבה, ו-``content_diff`` כשהגוף שנשמר שונה.

    **המקום היחיד שמכריע את זה, לקבצים ולפתקים** (``save_file`` ו-
    :func:`_note_write_answer`), כדי שהחוזה לא ייסחף בין שני סוגי הכתיבה. שם השדה
    הוא ``handlers.STORED_AS_SENT``, ושם גם למה הוא נקרא כך ומה היה שמו עד דצמבר 2026.

    ``stored`` הוא הגוף כפי שנקרא מהמסד אחרי הכתיבה, ו-``intended`` הוא מה
    שהכלי התכוון לשמור. כשהם זהים תו-בתו — ``stored_as_sent: true``. אחרת
    ``false``, עם :func:`_content_diff` ושורת ``WARNING`` אחת בלי תוכן. בלי
    השורה אף אחד חוץ מהסוכן לא יודע שהרשת תפסה משהו: PostHog רושם תשובה מגוף
    כלי כהצלחה, ו-``$mcp_response`` נחסם בשער הפרטיות (``mcp_server/analytics.py``).

    ``op`` הוא מי שכתב: שם הכלי בקבצים, שם הפעולה ב-backend בפתקים. ``where``
    מזהה את המסמך בשורה: ``_id``, ובקבצים גם הגרסה. המצב השלישי, ``null``, אינו
    כאן: הוא של הקורא, כשאין מסמך שנקרא חזרה.
    """
    if stored == intended:
        return {STORED_AS_SENT: True}
    diff = _content_diff(intended, stored)
    # בלי code points ובלי תוכן — רק מספרים ומיקום. השמות הם המפתחות של
    # ``content_diff``, כדי שמי שקורא את הלוג ומי שקורא את התשובה ידברו באותן מילים.
    logger.warning(
        "mcp write %s: stored content differs from what the tool meant to save "
        "(%s line=%d offset_bytes=%d intended_bytes=%d stored_bytes=%d "
        "intended_total_bytes=%d stored_total_bytes=%d)",
        op, where, diff["line"], diff["offset_bytes"],
        diff["intended_bytes"], diff["stored_bytes"],
        diff["intended_total_bytes"], diff["stored_total_bytes"],
    )
    return {STORED_AS_SENT: False, "content_diff": diff}


def _strip_heavy(value: Any) -> Any:
    """Recursively drop heavy content fields from an already-serialized value."""
    if isinstance(value, dict):
        return {k: _strip_heavy(v) for k, v in value.items() if k not in _HEAVY_FIELDS}
    if isinstance(value, list):
        return [_strip_heavy(v) for v in value]
    return value


def _note_color_fields(raw_color: Any, *, as_hex: bool) -> dict[str, Any]:
    """הצבע של פתק בצורה המלאה — **פעם אחת**: ``color_id`` כשהצבע בפלטה, ואחרת ``color`` (hex).

    שניהם נגזרים מערך אחד במסמך (מזהה פלטה או ``hex`` legacy), באותן פונקציות של
    ``webapp/sticky_notes_api._as_note_response``, ולכן אינם יכולים להיסחף זה מזה. ``color_id``
    ו-``color`` של אותו צבע הם אותה עובדה פעמיים, ולכן בצורה המלאה חוזר אחד מהם.

    ``as_hex`` — התשובות שהתצוגה בתוך Claude קוראת (``codekeeper_show_note``,
    ``codekeeper_note_view_save``): הדף צובע את הפתק לפי ``color``, ולכן שם חוזר תמיד ``hex``
    ורק הוא. החלופה — טבלת הפלטה בתוך הדף — הייתה עותק שני שלה.

    השורה הרזה (:func:`_as_note_summary`) אינה עוברת כאן, ונושאת את שניהם; פגיעת חיפוש
    (:func:`_as_note_ref`) אינה נושאת צבע כלל.
    """
    from sticky_notes_target import note_color_hex, note_color_id

    palette_id = note_color_id(raw_color)
    if palette_id and not as_hex:
        return {"color_id": palette_id}
    return {"color": note_color_hex(raw_color)}


def _as_note(
    doc: dict[str, Any] | None,
    *,
    body: bool,
    target_inside: bool,
    color_hex: bool = False,
    sent: Any = (),
) -> dict[str, Any]:
    """הצורה המלאה של פתק לתשובת MCP — **ממה שחוזר**, לפי :data:`_NOTE_FIELDS`.

    ``body`` — האם ``content`` חוזר. בקריאה כן; בתשובת כתיבה לסוכן לא: הוא שלח את הגוף בעצמו,
    ו-``content_sha256`` עם ``stored_as_sent`` כבר אומרים אם מה שנשמר הוא מה ששלח.
    ``target_inside`` — האם שדות היעד של הלוח והריפו חוזרים בתוך ``note``. ``False`` כשהתשובה
    כבר נושאת את היעד מחוץ לו (``target`` של ``get_note``, ראש הרשימה), ``True`` בתשובת כתיבה,
    שאין בה ``target`` חיצוני. ``color_hex`` — :func:`_note_color_fields`. ``sent`` — שמות
    השדות שהקריאה עצמה כתבה; מצב ממשק חוזר רק כשהוא ביניהם, והשם חוזר תמיד כשהוא ביניהם
    (``null`` כשנמחק — :attr:`_NoteFieldRule.WHEN_SET_OR_WRITTEN`).

    **פתק שהיעד שלו אינו חוקי** (``unknown`` — חצי יעד ריפו, או שני יעדים) מחזיר בתוך ``note``
    כל שדה יעד ועיגון שיש בו ערך: ``note_target_ref`` שלו אינו נושא שדות, ולכן אין מקום אחר
    שבו הם חוזרים — ושער פתקי הריפו (``handlers._readable_note``) נסגר על חצי יעד.

    ``content`` חוזר **כמו שהוא שמור**, בלי פענוח. עד אוקטובר 2026 עבר כאן ``html.unescape``,
    בשביל פתקים שהוובאפ שמר מקודדים ב-2025; כשהוסר לא נשאר במסד אף פתק כזה (המדידה ב-
    ``docs/whats-new/2026-10.rst``, 10.10.2026), והוא הציג כל ``&amp;`` שהוקלד כ-``&``.
    """
    from sticky_notes_target import note_target_kind

    doc = doc or {}
    kind = note_target_kind(doc)
    written = frozenset(sent)
    out: dict[str, Any] = {"id": str(doc.get("_id") or "")}
    for key, rule in _NOTE_FIELDS.items():
        value = doc.get(key)
        if rule is _NoteFieldRule.ALWAYS:
            show = True
        elif rule is _NoteFieldRule.BODY:
            show = body
        elif rule is _NoteFieldRule.WHEN_SET:
            show = value is not None and value != ""
        elif rule is _NoteFieldRule.WHEN_SET_OR_WRITTEN:
            show = (value is not None and value != "") or key in written
        elif rule is _NoteFieldRule.COLOR:
            out.update(_note_color_fields(value, as_hex=color_hex))
            continue
        elif rule in _TARGET_RULE_KIND:
            if kind == "unknown":
                show = value is not None and value != ""
            else:
                show = kind == _TARGET_RULE_KIND[rule] and (
                    target_inside or rule is _NoteFieldRule.FILE_ANCHOR
                )
        elif rule is _NoteFieldRule.UI_STATE:
            show = key in written
        else:  # pragma: no cover — כלל חדש ב-``_NoteFieldRule`` בלי ענף כאן
            raise AssertionError(f"no branch for note field rule {rule!r}")
        if show:
            out[key] = _json_safe(value)
    return out


def _as_listed_note(doc: dict[str, Any] | None) -> dict[str, Any]:
    """שורה של רשימת פתקים עם גופים (``include_content=true``) — הגוף, בלי שדות היעד.

    היעד כבר בראש התשובה של כלי הרשימה (``file_name``, ``board_id``, או ``repo_name`` ו-
    ``repo_path``), וכל הפתקים ברשימה יושבים עליו, ולכן הוא אינו חוזר בכל שורה.
    """
    return _as_note(doc, body=True, target_inside=False)


def _as_note_hashed(doc: dict[str, Any] | None, **shape: Any) -> dict[str, Any]:
    """:func:`_as_note` ועוד ``content_sha256`` — לפתק בודד: ``get_note`` ותשובות הכתיבה.

    ה-hash הוא :func:`_content_sha256` של הגוף כמו שהוא שמור, אותה פונקציה של
    ``file.content_sha256`` בקבצים — **גם כשהגוף עצמו אינו חוזר** (תשובת כתיבה): הוא מה שמאמת
    את הכתיבה בלי להחזיר את הטקסט. כלי הרשימה אינם נושאים אותו: הם מחזירים פתקים רבים, ו-hash
    לכל אחד הוא עבודה שאיש לא ביקש. גוף שאינו מחרוזת אינו מקבל hash.
    """
    note = _as_note(doc, **shape)
    body = (doc or {}).get("content")
    if isinstance(body, str):
        note["content_sha256"] = _content_sha256(body)
    return note


def _note_write_answer(
    stored: dict[str, Any],
    *,
    intended: str | None,
    op: str,
    sent: Any = (),
    for_note_view: bool = False,
) -> dict[str, Any]:
    """תשובת כתיבה של פתק — **ממה שנשמר**, לא ממה שביקשו לשמור.

    ``stored`` הוא המסמך כפי שהמסד מחזיק אותו אחרי הכתיבה: בעדכון — מה ש-
    ``find_one_and_update`` החזיר עם ``ReturnDocument.AFTER``, כלומר המצב
    שהכתיבה **הזו** השאירה, גם כשהוובאפ כותב לאותו פתק במקביל; בעדכון שאין בו מה
    לכתוב (``drop_unchanged_edits`` הוציא הכול) — הפתק כמו שנקרא לפני ההחלטה; ביצירה — קריאה
    חוזרת לפי ה-``_id`` שה-insert החזיר (:meth:`ProductionBackend._created_note_answer`).
    ``intended`` הוא הגוף שהכלי התכוון לשמור, או ``None`` כשהכתיבה לא נגעה
    בגוף (צבע, שורה) — ואז אין מה להשוות. ``sent`` — שמות השדות שהקריאה כתבה (:func:`_as_note`).

    **אותו חוזה של קבצים** (``save_file``, שמחזיר ``_file_meta`` — מטא-דאטה בלי התוכן): ``note``
    הוא :func:`_as_note_hashed` של המסמך ששמור **בלי הגוף**, עם ``content_sha256`` ושדות היעד,
    ו-``stored_as_sent`` (ו-``content_diff``) באים מ-:func:`_content_verdict`, אותה פונקציה
    שקבצים עוברים בה. גם כשמה שנשמר שונה ממה שנשלח הגוף אינו חוזר — ``content_diff`` אומר איפה,
    ו-``codekeeper_get_note`` קורא את הפתק כולו. המצב השלישי, ``null``, נבנה אצל הקורא כשאין
    מסמך שנקרא חזרה. **הגוף עדיין נקרא מהמסד ונבדק** — ממנו ה-hash וההכרעה; רק התשובה קטנה.

    ``for_note_view`` — התשובה של ``codekeeper_note_view_save``, שחוזרת לדף של התצוגה בתוך Claude
    ולא למודל: הדף בודק ``note.content`` ומעדכן ממנו את הגרסה שהוא מחזיק, וצובע לפי ``color``
    (``readNote`` ב-``mcp_server/apps/note_view.js``). לכן שם הגוף חוזר, והצבע ב-``hex``. רק
    ``handlers.save_note_from_view`` מדליק אותו — דגל פנימי, לא פרמטר של כלי.

    כשהכתיבה **כתבה** גוף והמסמך שחזר ממנה נושא גוף שאינו מחרוזת —
    ``TypeError``: הכתיבה שלנו שמה שם מחרוזת, ו-``stored_as_sent: false`` היה מכסה על
    חוזה שנשבר.
    """
    note = _as_note_hashed(
        stored, body=for_note_view, target_inside=True, color_hex=for_note_view, sent=sent
    )
    answer: dict[str, Any] = {"ok": True, "note": note}
    if intended is None:
        return answer
    body = stored.get("content")
    if not isinstance(body, str):
        raise TypeError(f"stored note content is {type(body).__name__}, not str")
    answer.update(_content_verdict(intended, body, op=op, where=f"_id={stored.get('_id')}"))
    return answer


def _as_note_ref(doc: dict[str, Any] | None, thread_hit: dict[str, Any] | None = None) -> dict[str, Any]:
    """פגיעת חיפוש: זהות וניווט — ועל פגיעה בשרשור, גם הקטע מהתגובה.

    **האינווריאנטה:** שדות הזיהוי של פגיעה הם בדיוק רשימת הארגומנטים של
    כלי הרשימה שמתאים ליעד שלה — ``file_name`` ל-``list_notes``,
    ``board_id`` ל-``list_board_notes``, ו-``repo_name``+``repo_path``
    ל-``list_repo_notes``. מי שקיבל פגיעה יכול תמיד להמשיך ממנה.

    **סריאלייזר נפרד ולא ``_as_note`` פחות ``content``** — "לזכור להסיר את
    השדה הכבד" הוא בדיוק מצב הכשל ש-Smart Projection נועד למנוע: שדה כבד
    חדש שייכנס ל-``_NOTE_FIELDS`` היה נשפך לכל תוצאת חיפוש בשקט.

    **החריגה המכוונת — ``thread_match``.** פגיעה שיש לה התאמה בתגובה בשרשור
    (``note_threads.search_comments``) אומרת את זה, גם כשהגוף תאם: מזהה השרשור,
    הסטטוס שלו, והקטע מהתגובה שבו נמצאה ההתאמה — כדי שהסוכן ידע למה הפתק חזר
    כשהמילה אינה בגוף, ויקרא את השרשור ב-``codekeeper_get_note`` עם
    ``part="threads"`` ו-``thread_id``. **הקטע הוא התוכן היחיד שיוצא כאן**, והוא
    מוגבל באורך (``note_threads.COMMENT_SNIPPET_CHARS``). ``thread_hit`` מגיע רק על
    פתק שהקורא רשאי לקרוא — השער יושב ב-:meth:`ProductionBackend.search_notes`,
    לפני שאילתת הפתקים. בלי ``thread_hit`` המפתח אינו בפגיעה.
    """
    from sticky_notes_target import note_target_ref

    doc = doc or {}
    out: dict[str, Any] = {"id": str(doc.get("_id") or "")}
    out["title"] = _json_safe(doc.get("title"))
    # ``note_target_ref`` לעולם אינו זורק — שורה פגומה אחת אינה הורגת חיפוש
    out.update(_json_safe(note_target_ref(doc)))
    out["updated_at"] = _json_safe(doc.get("updated_at"))
    if thread_hit:
        out["thread_match"] = {
            "thread_id": str(thread_hit.get("thread_id") or ""),
            "status": thread_hit.get("status"),
            "snippet": str(thread_hit.get("snippet") or ""),
        }
    return out


#: ההפניה של רשימת פתקים מלאה שאינה נכנסת בתקציב: המצב הרזה נכנס כמעט תמיד (עד
#: ``MAX_NOTES_PER_BOARD`` פתקים עם כותרת בתקרה שלה), ואחריו פתק-פתק לפי מזהה.
_NOTES_TOO_LARGE_HINT = (
    "The notes do not fit in one answer with their bodies. Call again with "
    "include_content=false to list them without bodies (content_bytes is each one's size), "
    "then read the ones you need with codekeeper_get_note by id."
)
#: גם בלי גופים הרשימה אינה נכנסת — רק כשהתקרה הרכה על מספר הפתקים נפרצה.
_LEAN_NOTES_TOO_LARGE_HINT = (
    "Even without bodies the notes do not fit in one answer. Find the ones you need with "
    "codekeeper_search_notes, then read each with codekeeper_get_note by id."
)

#: כמה שורות רשימת פתקים מחזירה לכל היותר — אותה תקרה בשלושת כלי הרשימה,
#: ובצינור הרזה. מספר אחד ולא ארבעה ``limit(500)`` שמסונכרנים בתקווה.
NOTES_LIST_LIMIT = 500


def _lean_notes_pipeline(query: dict[str, Any]) -> list[dict[str, Any]]:
    """הצינור של ``include_content=false``: **הגוף אינו יוצא מהמסד בכלל.**

    ``find`` בלי היטלה היה מושך עד ``NOTES_LIST_LIMIT`` גופים של עד
    ``MAX_NOTE_CHARS`` תווים כדי להחזיר את אותו מספר של מספרים — בדיוק "עבודה שאינה פרופורציונלית לתשובה" (R8), וזה
    מה שריוויוור תפס ב-PR #3456. כאן הגודל מחושב **במסד**: ``$strLenBytes``
    סופר את בתי ה-UTF-8 של הגוף המאוחסן — היחידה שבה ``OUTPUT_BYTE_BUDGET``
    נמדד, ובפתק עברי פי שניים מספירת תווים (H6: בתים הם היחידה הנכונה
    לגודל תעבורה) — ו-``$project`` מוריד את ``content`` לפני ``$sort``, כך
    שהגוף אינו נגרר דרך המיון (R8 §2). ``$sort`` ואחריו ``$limit`` נשארים
    צמודים, כדי שהמנוע יאחד אותם למיון-עם-תקרה.

    **השמירה על גוף שאינו מחרוזת נעשית ב-``$type``, לא ב-``$ifNull``.**
    ``$strLenBytes`` על ערך שאינו מחרוזת מפיל את השאילתה כולה — לא שורה
    אחת — ולכן ``null``/חסר/מספר מחזירים ``content_bytes: null`` ("לא ידוע",
    לא "ידוע שריק"). אף כותב אינו שומר גוף כזה, אבל השדה מגיע מהמסד.

    מקורות: ``$strLenBytes`` — https://www.mongodb.com/docs/manual/reference/operator/aggregation/strLenBytes/
    ("returns the number of UTF-8 encoded bytes"; on null or missing —
    error); ``$type`` — https://www.mongodb.com/docs/manual/reference/operator/aggregation/type/
    (``"string"``/``"null"``/``"missing"``, works inside ``$project``).
    נמדד מול mongod 8.0 אמיתי (ראו ``tests/test_note_boards_mongo.py``);
    ``mongomock`` אינו מכיר ``$type`` כביטוי, ולכן הצינור אינו נבדק מולו.

    פונקציה טהורה ברמת המודול, כמו :func:`_notes_scope_filter` — כדי שטסט
    יוכל לעגן את הצורה המדויקת: ההיטלה לפני המיון, ובלי ``content``.
    """
    return [
        {"$match": dict(query)},
        {
            "$project": {
                "title": 1,
                "color": 1,
                "updated_at": 1,
                "created_at": 1,
                # החותמת "הוחלט בלעדיך" — שדה קטן, כדי שסוכן שסורק לוח יראה אילו פתקים מחכים להכרעה.
                "decided_without_you_at": 1,
                "content_bytes": {
                    "$cond": [
                        {"$eq": [{"$type": "$content"}, "string"]},
                        {"$strLenBytes": "$content"},
                        None,
                    ]
                },
            }
        },
        {"$sort": {"created_at": 1}},
        {"$limit": NOTES_LIST_LIMIT},
    ]


#: השדות של השורה הרזה (``include_content=false``), בסדר שבו הם חוזרים —
#: **המקור היחיד** של הרשימה. :func:`_as_note_summary` בונה את השורה וטסט
#: משווה את המפתחות שלה לכאן; תיאורי הכלים ב-``mcp_server/server.py`` נגזרים
#: מכאן ולא מקלידים את הרשימה, כך ששדה שיתווסף מופיע אצל הסוכן מאליו.
LEAN_NOTE_FIELDS: tuple[str, ...] = (
    "id", "title", "color", "color_id", "content_bytes", "updated_at", "open_threads", "decided_without_you_at"
)


def _as_note_summary(doc: dict[str, Any] | None) -> dict[str, Any]:
    """שורת פתק **בלי הגוף** — מה ש-``include_content=false`` מחזיר ברשימה.

    **סריאלייזר משלו ולא ``_as_note`` פחות ``content``**, מאותו נימוק שכתוב
    ב-:func:`_as_note_ref`: "לזכור להסיר את השדה הכבד" הוא בדיוק מצב הכשל
    ש-Smart Projection נועד למנוע. מה שכן יש כאן הוא הזהות, הצבע, מועד
    העדכון — ו**גודל** הגוף, כדי שהקורא יחליט אילו פתקים לקרוא. המפתחות,
    בסדר הזה, הם :data:`LEAN_NOTE_FIELDS`.

    ``content_bytes`` **אינו מחושב כאן.** הוא מגיע מהשורה שהצינור
    :func:`_lean_notes_pipeline` החזיר — המסד מדד אותו, בבתים של UTF-8 על
    הגוף המאוחסן, שהוא בדיוק גודל ה-``content`` ש-``get_note`` יחזיר לאותו
    פתק. שורה בלי השדה (מי שהעביר לכאן מסמך מלא בטעות) מדווחת ``None`` —
    "לא ידוע" — ולא מודדת בעצמה: מדידה שנייה בפייתון הייתה עותק שני של
    אותו כלל, שנסחף ביום שבו אחד מהם ישתנה.

    ``open_threads`` — כמה שרשורי תגובות פתוחים יש על הפתק — **גם הוא אינו מחושב כאן.**
    :meth:`ProductionBackend._with_open_threads` מצמיד אותו לשורות בשאילתה אחת לכל הרשימה;
    שורה בלעדיו, או כשהספירה נכשלה, מדווחת ``None`` — "לא ידוע", ולא אפס.

    ``decided_without_you_at`` — מתי סוכן הדליק את החותמת "הוחלט בלעדיך", ו-``None`` כשאין חותמת. **בשורה הזו
    המפתח קבוע** (:data:`LEAN_NOTE_FIELDS`), ולכן חותמת כבויה היא ``None`` ולא מפתח נעדר — כמו ``title`` של פתק
    בלי שם כאן. בצורה המלאה (:data:`_NOTE_FIELDS`) הוא נעדר כשהחותמת כבויה.
    """
    from sticky_notes_target import note_color_hex, note_color_id

    doc = doc or {}
    raw_color = doc.get("color")
    return {
        "id": str(doc.get("_id") or ""),
        "title": _json_safe(doc.get("title")),
        # אותו זוג נגזר כמו ב-``_as_note``, מאותו ערך אחד במסמך.
        "color": note_color_hex(raw_color),
        "color_id": note_color_id(raw_color),
        "content_bytes": _json_safe(doc.get("content_bytes")),
        "updated_at": _json_safe(doc.get("updated_at")),
        "open_threads": _json_safe(doc.get("open_threads")),
        "decided_without_you_at": _json_safe(doc.get("decided_without_you_at")),
    }


def _notes_scope_filter(
    user_id: int, scope_id: str | None, related_ids: list[str]
) -> dict[str, Any]:
    """The webapp-parity notes query: by scope_id, plus file_id for legacy notes.

    Module-level and pure so tests can assert the exact query shape.
    """
    clauses: list[dict[str, Any]] = []
    if scope_id:
        clauses.append({"scope_id": scope_id})
    if related_ids:
        clauses.append({"file_id": {"$in": list(related_ids)}})
    if not clauses:
        # בלי אף clause השאילתה הייתה ``{"user_id": uid}`` — כלומר **כל**
        # הפתקים של המשתמש, ולא הפתקים של הקובץ שהתבקש. היום זה לא נגיש,
        # כי scope_id תמיד מחושב משם קובץ לא-ריק; משנוספו פתקי לוח, פתק
        # שאינו שייך לשום קובץ היה נשאב לתשובה. שאילתה שלא תופסת דבר היא
        # התשובה הנכונה ל"אין לי לפי מה לחפש".
        return {"user_id": int(user_id), "_id": {"$in": []}}
    return {"user_id": int(user_id), "$or": clauses}


def _latest_fresh(dbm: Any, user_id: int, file_name: str) -> dict[str, Any] | None:
    """Latest version straight from the DB, bypassing the read cache.

    Edits are read-modify-write: a cached body would make every edit rebuild
    from a stale base, and a cached version number would hand two versions the
    same value.

    **No fallback to the cached getter.** A DB manager without
    ``get_latest_version_fresh`` fails here with ``AttributeError``. Falling back
    to ``get_latest_version`` turned this into a cached read without a trace —
    in production the real manager has the method, so the fallback only ever
    ran against an old test double, which then tested exactly the stale path
    this function exists to avoid (``silent-fallback-to-worse-path`` in
    amir-bug-patterns).

    A failed query does not raise here: this calls the door with its default,
    and ``Repository._fetch_latest_version`` then returns ``None`` both for a
    missing file and for a query that failed. Each of the four callers reads
    that ``None`` as a missing file — ``create_note`` and
    ``add_to_collection`` answer ``file_not_found``, ``get_file`` finds nothing,
    and ``save_file`` reports ``created`` for a file that exists. The bot's
    facade passes ``raise_on_error=True``. Doing the same here needs an MCP
    error code of its own and a refusal that does not carry pymongo's message,
    which names the database hosts.
    """
    return dbm.get_latest_version_fresh(user_id, file_name)


def _is_latest_field(dbm: Any, user_id: int, doc: dict[str, Any]) -> dict[str, Any]:
    """``file.is_latest`` של קריאה לפי ``file_id`` — כמילון למיזוג, או ``{}`` כשהשדה נעדר.

    ``file_id`` מזהה מסמך גרסה אחד ולא קובץ, ולכן "האם זו הגרסה האחרונה" היא שאלה על
    **זהות המסמך**: האם זה המסמך שקריאה לפי השם הייתה מחזירה ברגע זה. התשובה באה מ-
    ``get_latest_version_ids_fresh`` (``Repository._fetch_latest_version_ids``): ראש הסדר של
    הקריאה לפי שם — אותו מסנן ואותו מיון — עד שני מסמכים, ``_id`` ו-``version`` בלבד, מה-primary
    ובלי קאש. בלי התוכן: :func:`_latest_fresh` מושכת את המסמך כולו, וכאן צריך רק מזהה.

    * ``True`` — ``_id`` שווה לראשון: זו הגרסה שקריאה לפי השם מחזירה.
    * ``False`` — ``_id`` שונה: קריאה לפי השם מחזירה גרסה פעילה אחרת.
    * ``None`` (``null``) — אי אפשר לקבוע. שלושה מקרים: השאילתה נכשלה (``None``); אין גרסה
      פעילה בשם (``[]``) — על גרסה פעילה זה קורה רק כשהקובץ עבר לסל בין שתי הקריאות; ו**תיקו**:
      שני מסמכים פעילים עם המספר העליון, והגרסה שנקראה היא אחד מהם. הקריאה לפי השם ממיינת לפי
      ``version`` בלבד, ולכן בתיקו לא מוגדר איזה מהם היא מחזירה, ו-``True`` לאחד מהם היה ניחוש.
      לא ``False``, שהיה שולח את הסוכן לקרוא שוב לפי שם בלי סיבה, ולא ``{}``, שנראה כמו גרסה
      בסל. הקריאה עצמה אינה נכשלת — המסמך כבר בידינו.
    * ``{}`` — הגרסה שנקראה בסל (``is_active`` כבר אומר את זה בתשובה). ``False`` היה מטעה: גם
      לקובץ שבסל יש גרסה אחרונה. "בסל" הוא :func:`file_versions.is_active_version`, אותו מסנן
      שהקריאה לפי השם מוציאה בו גרסאות — ולכן גם אין בשבילה שאילתה.

    **``_id`` ולא מספר הגרסה.** מספר גרסה אינו מזהה: שני מסמכים פעילים יכולים לחלוק מספר,
    והשוואת מספרים הייתה מחזירה ``True`` לשניהם. המספר משמש כאן רק לזיהוי תיקו.

    **מה-primary ולא מהקאש:** גרסה שנדרסה לפני רגע הייתה מסומנת "אחרונה" מקאש, או ממשני, שעוד
    זוכרים אותה. המסמך שנקרא לפי איידי עצמו יכול לבוא מכל שרת — הזהות שלו לא משתנה.
    """
    if not is_active_version(doc):
        return {}
    heads = dbm.get_latest_version_ids_fresh(user_id, doc.get("file_name"))
    if not heads:
        return {"is_latest": None}
    latest = heads[0]
    tied = len(heads) > 1 and heads[1].get("version") == latest.get("version")
    if tied and doc.get("version") == latest.get("version"):
        return {"is_latest": None}
    return {"is_latest": latest.get("_id") == doc.get("_id")}


class ProductionBackend:
    """Backend backed by the real in-process ``database`` layer.

    Heavy imports (``database``) happen lazily on first use so importing this
    module never drags in the whole application.
    """

    #: Guards the lazy paths whose construction is not free. Tool bodies run on
    #: worker threads since #3379, so two reads can reach an unbuilt lazy field
    #: at the same moment; before that the event loop made every body exclusive
    #: and the question could not arise. It is held only while something is
    #: being built — nothing on the read or write path takes it.
    #:
    #: **On the class and not the instance, deliberately.** The tests in this
    #: repository build backends with ``ProductionBackend.__new__(...)`` in
    #: several places, which never runs ``__init__``; a lock created there would
    #: be missing exactly where a fake is used. One lock shared by every backend
    #: in the process costs nothing, because the only thing it serializes is
    #: first-time construction, and production has one backend.
    _lazy_lock = threading.Lock()

    def __init__(
        self, db_manager: Any = None, mongo_db: Any = None, collections_manager: Any = None
    ) -> None:
        self._dbm = db_manager
        self._mongo = mongo_db
        self._cm = collections_manager
        self._notes_idx_done = False

    # -- lazy wiring -------------------------------------------------------
    def _require_dbm(self) -> Any:
        """The database module, imported on first use.

        Deliberately not locked, and that is a decision rather than an
        oversight. The guard is the value itself, so there is no window where
        one is set and the other is not, and the "construction" is an ``import``
        that Python has already cached — two threads racing here bind the same
        module object twice and nothing else happens.
        """
        if self._dbm is None:
            from database import db as _db  # lazy heavy import

            self._dbm = _db
        return self._dbm

    def _collections(self) -> Any:
        """The collections manager, built on first use — under a lock.

        **Locked because the constructor is not free.**
        ``CollectionsManager.__init__`` calls ``_ensure_indexes``, which issues
        ``create_indexes`` against Mongo and then runs a one-time migration
        guarded by a class attribute (``_migration_done``) that is itself a
        check-then-act. Two threads arriving together would both send the index
        round trips and could both enter that migration, running its
        ``update_many`` backfills over the whole collection twice. The data ends
        up the same — the migration is idempotent — but the work is real, and
        since #3379 two reads can arrive together where before the loop kept
        them apart.

        The publication order needs no fixing: the guard *is* the value, and it
        is assigned only after the constructor returns, so a failure leaves it
        unset and the next call genuinely retries.

        Tests that inject ``collections_manager`` never reach this path at all.
        """
        if self._cm is not None:
            return self._cm
        with self._lazy_lock:
            # Re-checked inside: the thread that waited here may be looking at a
            # field the holder already filled.
            if self._cm is None:
                from database.collections_manager import CollectionsManager  # lazy

                mongo = (
                    self._mongo
                    if self._mongo is not None
                    else getattr(self._require_dbm(), "db", None)
                )
                if mongo is None:
                    raise RuntimeError("MongoDB handle unavailable for collections")
                self._cm = CollectionsManager(mongo)
        return self._cm

    # -- files -------------------------------------------------------------
    def list_files(self, user_id: int, *, page: int = 1, per_page: int = 50) -> dict[str, Any]:
        files, total = self._require_dbm().get_regular_files_paginated(user_id, page, per_page)
        return {
            "files": [_clean(f) for f in (files or [])],
            "total": int(total or 0),
            "page": page,
            "per_page": per_page,
        }

    def search_code(
        self, user_id: int, *, query: str, language: str | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        rows = self._require_dbm().search_code(
            user_id, query, programming_language=language, limit=limit
        )
        return [_clean(r) for r in (rows or [])]

    def get_file(
        self,
        user_id: int,
        *,
        file_name: str | None = None,
        file_id: str | None = None,
        version: int | None = None,
        lines: Any = None,
        query: Any = None,
        context_lines: int | None = None,
        max_results: int | None = None,
        section: str | None = None,
        toc: bool = False,
        max_chars: Any = None,
        offset: Any = None,
        max_depth: Any = None,
    ) -> dict[str, Any] | None:
        # ארבעה מצבי קריאה שאינם מצטברים, וכולם נבדקים **לפני** הקריאה למסד:
        # בקשה פסולה לא צריכה לשלם טעינת מסמך שלם רק כדי להיפסל בסוף. זו
        # אותה החלטה ואותו מיקום כמו ``outline_and_lines`` ב-``repo_backend``,
        # והיא יושבת ב-backend ולא ב-``handlers`` כדי שגם קורא שאינו עובר דרך
        # שכבת ה-handlers יקבל את הסירוב ולא התעלמות שקטה מאחד הפרמטרים.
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
        dbm = self._require_dbm()
        # ``file.is_latest`` — רק בקריאה לפי ``file_id``: מי שמעביר ``file_name`` (עם
        # ``version`` או בלעדיו) יודע איזו גרסה ביקש, ואילו איידי נגרר לפעמים מסשן
        # קודם. נוסף פעם אחת על הפלט של ``_full``, ומשם עובר לכל מצבי הקריאה ולסירובים
        # שנושאים ``file`` (``_file_meta`` שומר כל שדה שאינו תוכן).
        is_latest: dict[str, Any] = {}
        if file_id:
            doc = dbm.get_file_by_id(file_id)
            # get_file_by_id is NOT user-scoped -> enforce ownership explicitly.
            if not doc or int(doc.get("user_id", -1)) != int(user_id):
                return None
            is_latest = _is_latest_field(dbm, user_id, doc)
        elif file_name and version is not None:
            doc = dbm.get_version(user_id, file_name, int(version))
        elif file_name:
            # טרי במכוון: edit_file/append_file בונים על התוכן הזה, וקריאה
            # מקאש הופכת אותם לעריכה על גבי גרסה ישנה.
            doc = _latest_fresh(dbm, user_id, file_name)
        else:
            return None
        if not doc:
            return None
        out = _full(doc)
        out.update(is_latest)
        if query is not None:
            return _fit_with_file_meta(out, lambda doc, note: _apply_query_to_file(
                doc,
                query,
                context_lines=0 if context_lines is None else context_lines,
                max_results=QUERY_RESULTS_DEFAULT if max_results is None else max_results,
                note=note,
            ))
        # ``toc`` ו-``section`` רצים **אחרי** בחירת המסמך, כמו ``query``: ``version``
        # ו-``file_id`` בוחרים איזו גרסה, והמצב אומר מה להחזיר ממנה.
        if toc or section is not None:
            return _fit_with_file_meta(out, lambda doc, note: _apply_sections_to_file(
                doc, section=section, max_chars=max_chars, offset=offset,
                max_depth=max_depth, note=note))
        if lines is None:
            return out
        return _apply_range_to_file(out, lines)

    def file_exists(self, user_id: int, *, file_name: str) -> bool | None:
        """Does the user already have a file by this name?

        A projected query, not ``get_file``: existence is a yes/no question and
        loading the whole document — content included — to answer it costs the
        full file on every save.

        **The contract:** ``True``/``False`` when the answer is known, and
        ``None`` when it could not be determined. The distinction is not
        cosmetic. ``False`` on a failed lookup reads as "no such file", so the
        caller writes under a name that may well be taken — burying the existing
        content at exactly the moment the guard was meant to fire.

        **Only a query this method owns can answer it.** There is deliberately
        no ``get_file`` fallback: that path ends at
        ``Repository._fetch_latest_version``, which catches its own failures and
        returns ``None`` — the very conflation this contract exists to remove.
        Reading it as "no such file" would put the ambiguity back one layer
        down. No raw handle therefore means ``None``, not ``False``. Production
        never reaches that branch anyway: ``mcp_server.app.create_app`` refuses
        to start without Mongo and always passes ``mongo_db``.

        ``is_active: True`` is part of the question, not an oversight: a name
        sitting in the trash does **not** block a save. Reusing the name of a
        discarded file is allowed, and the version numbering already spans the
        trash so the new document cannot collide with it.

        Same shape as :func:`sticky_notes_target.repo_file_exists`, down to the
        ``{"_id": 1}`` projection and the ``None``-on-failure contract — and its
        caller treats ``None`` the same way, refusing to write rather than
        reading a failed lookup as permission.
        """
        try:
            coll = self._raw_mongo()["code_snippets"]
        except Exception:
            return None
        try:
            doc = coll.find_one(
                {"user_id": int(user_id), "file_name": file_name, "is_active": True},
                {"_id": 1},
            )
        except Exception:
            return None
        return doc is not None

    def list_versions(self, user_id: int, *, file_name: str) -> list[dict[str, Any]]:
        """היסטוריית הגרסאות של קובץ, מטא-דאטה בלבד.

        ``version_created_at`` נגזר **לפני** ``_clean``, וזה לא סידור
        שרירותי: ``_clean`` ממיר ``_id`` למחרוזת ``id``, ואיתה נעלמת חותמת
        הזמן שבתוך ה-ObjectId — הנפילה האחורה למסמכים שנכתבו לפני שהשדה
        קיים. אחרי הניקוי כבר אין ממה לגזור.
        """
        out: list[dict[str, Any]] = []
        for raw in (self._require_dbm().get_all_versions(user_id, file_name) or []):
            cleaned = _clean(raw)
            cleaned["version_created_at"] = _json_safe(version_created_at(raw))
            out.append(cleaned)
        return out

    # -- agent primer ------------------------------------------------------
    def get_agent_instructions(self, user_id: int) -> str:
        """The free-text "instructions for the agent" the user edits in the webapp.

        Stored on ``user_preferences`` — the same per-user document the webapp
        already writes (``attention_settings`` et al.), so the two services share
        one collection instead of one calling the other over HTTP.
        """
        doc = self._raw_mongo()["user_preferences"].find_one(
            {"user_id": int(user_id)}, {"agent_instructions": 1, "_id": 0}
        )
        value = (doc or {}).get("agent_instructions")
        return value if isinstance(value, str) else ""

    def recent_files(self, user_id: int, *, limit: int = 3) -> list[dict[str, Any]]:
        """The last-saved file names + when. Deliberately a cheap query.

        NOT ``get_regular_files_paginated``: that one runs a two-stage ``$group``
        over every file the user owns plus a separate ``$count`` (repository.py)
        — far too heavy for an endpoint hit on every session start. This is a
        plain indexed ``find``: sorting by ``created_at`` lands exactly on the
        existing ``user_active_created_at_idx`` compound index, and since every
        save writes a NEW version document, ``created_at DESC`` *is* the true
        save order.

        Scans a small window and de-dupes by name in Python, because several
        consecutive versions of one file would otherwise fill all the slots.
        """
        want = max(int(limit or 0), 0)
        if not want:
            return []
        window = max(want * 7, 20)  # מרווח לגרסאות חוזרות של אותו קובץ
        out: list[dict[str, Any]] = []
        # ה-try עוטף גם את האיטרציה, ולא רק את בניית הקורסור: קורסור pymongo הוא
        # עצל, והשאילתה יוצאת לרשת רק כאן. AutoReconnect/ExecutionTimeout מגיעים
        # באיטרציה — לעטוף רק את ``find()`` היה משאיר בדיוק אותם בחוץ.
        try:
            rows = (
                self._raw_mongo()["code_snippets"]
                .find(
                    {"user_id": int(user_id), "is_active": True},
                    {"file_name": 1, "created_at": 1, "updated_at": 1, "_id": 0},
                )
                .sort("created_at", -1)
                .limit(window)
            )
            seen: set[str] = set()
            for row in rows:
                name = str((row or {}).get("file_name") or "").strip()
                if not name or name in seen:
                    continue
                seen.add(name)
                saved_at = row.get("created_at") or row.get("updated_at")
                out.append({"file_name": name, "saved_at": saved_at})
                if len(out) >= want:
                    break
        except Exception:
            logger.warning("recent files lookup failed", exc_info=True)
            return []
        return out

    # -- write (save) ------------------------------------------------------
    def save_file(
        self,
        user_id: int,
        *,
        file_name: str,
        code: str,
        programming_language: str,
        description: str = "",
        tags: list[str] | None = None,
        tool: str,
    ) -> dict[str, Any]:
        """Create a new file or append a new version of an existing one.

        Reuses the same write path the bot/webapp use (``save_code_snippet`` →
        append-only versioning, auto-computed ``file_size``/``lines_count``), so
        an update never overwrites: prior versions remain visible via
        ``list_versions``. Returns metadata only — the heavy ``code`` is never
        echoed back (Smart Projection).

        **התשובה מתארת את מה שנשמר, לא את מה שביקשו לשמור.** אחרי הכתיבה המסמך
        נקרא חזרה לפי ה-``_id`` שה-insert החזיר (``find_version_by_id``: בלי קאש,
        מה-primary, ורק של המשתמש הזה), עובר ב-:func:`_full` — ומשם
        ``content_sha256`` — ומושווה ל-``code``, התוכן שהכלי התכוון לשמור: בשמירה
        מה שנשלח, בעריכה הקובץ אחרי ההחלפה, ובהוספה התוכן הקודם, המפריד והתוספת.
        לפי ``_id`` ולא לפי שם: אם הבוט או הוובאפ שמרו גרסה משלהם בין הכתיבה לקריאה,
        "הגרסה האחרונה" הייתה התוכן **שלהם**, וההשוואה הייתה נדלקת על שינוי שהכלי לא עשה.

        שלושה מצבים, וכולם ``ok: true`` — הכתיבה קרתה, וכשל שהיה גורם לסוכן לנסות
        שוב היה יוצר גרסה כפולה:

        - ``stored_as_sent: true`` — מה שנשמר זהה למה שהכלי התכוון לשמור.
        - ``stored_as_sent: false`` — עם ``content_diff`` (:func:`_content_diff`) ושורת
          ``WARNING`` אחת בלי תוכן, שתיהן מ-:func:`_content_verdict`, המקום שמכריע את זה
          גם לפתקים. בלי השורה אף אחד חוץ מהסוכן לא יודע שהרשת תפסה
          משהו: PostHog רושם תשובה מגוף כלי כהצלחה, ו-``$mcp_response`` נחסם בשער
          הפרטיות (``mcp_server/analytics.py``).
        - ``stored_as_sent: null`` — הקריאה החוזרת נכשלה בשגיאת מסד, או לא מצאה את
          המסמך. ``file`` מינימלי בלי hash (:func:`_unverified_saved_file`) ושורת
          ``WARNING``. חריגה שאינה של המסד היא באג, ועולה הלאה.
          **אין נפילה לחישוב hash מהקלט** — זה ה-hash שתמיד "תקין".

        ``tool`` הוא שם הכלי בשורות הלוג. הוא פרמטר חובה, כדי שקורא חדש שישכח אותו
        ייכשל מיד ולא ייצר שורות שלא אומרות מי כתב.
        """
        from database.models import CodeSnippet  # lazy heavy import (see _require_dbm)

        dbm = self._require_dbm()
        # נקשרת **לפני** הכתיבה: מנהל מסד בלי הקריאה הזו נופל כאן, לפני שנכתב
        # דבר. בתוך ה-try למטה אותו ``AttributeError`` היה הופך ל"קריאה חוזרת
        # נכשלה" על כל שמירה — פגם קבוע שנראה כמו תקלה רגעית.
        read_back = dbm.find_version_by_id
        # Captured before the save so we can report create vs. update honestly.
        prev = _latest_fresh(dbm, user_id, file_name)
        created = prev is None
        snippet = CodeSnippet(
            user_id=int(user_id),
            file_name=file_name,
            code=code,
            programming_language=programming_language,
            description=description or "",
            tags=list(tags or []),
        )
        inserted_id = dbm.save_code_snippet_returning_id(snippet)
        if inserted_id is None:
            return {"ok": False, "error": "save_failed"}
        # ‏``Repository`` קבע את מספר הגרסה על ``snippet`` לפני שכתב אותו.
        version = snippet.version
        # רק אחרי שהשמירה הצליחה — ראו :meth:`_emit_push_event`. ולפני הקריאה
        # החוזרת, כי כשל שלה אינו מבטל שמירה שכבר קרתה.
        self._emit_push_event(
            user_id, file_name=file_name, file_id=str(inserted_id), created=created
        )
        try:
            stored = read_back(inserted_id, int(user_id))
        except _PyMongoError:
            # שגיאת מסד בלבד: ``find_version_by_id`` אינה בולעת, וחריגה של pymongo
            # ממנה היא "לא הצלחתי לקרוא" — בדיוק המצב ש-``null`` מתאר. כל חריגה
            # אחרת היא באג ועולה הלאה (ראו הייבוא של ``_PyMongoError``): דמה בלי
            # ``with_options`` הייתה אחרת מדווחת ``null`` על כל שמירה, וטסט שבודק
            # רק ``ok`` היה עובר עליה. ``exc_info`` נבדק מול pymongo 4.15.3 — לא
            # סיסמה מכתובת החיבור ולא ערכי הסינון — ומקובע בטסט על הסיסמה ב-
            # ``tests/test_mcp_stored_as_sent_log.py``.
            logger.warning(
                "mcp write %s: could not read back the saved version (_id=%s version=%s)",
                tool, inserted_id, version, exc_info=True,
            )
            stored = None
        else:
            if stored is None:
                logger.warning(
                    "mcp write %s: the saved version was not found on read-back (_id=%s version=%s)",
                    tool, inserted_id, version,
                )
        if stored is None:
            return {
                "ok": True,
                "created": created,
                "file": _unverified_saved_file(inserted_id, file_name=file_name, version=version),
                STORED_AS_SENT: None,
            }
        out = _full(stored)
        answer: dict[str, Any] = {"ok": True, "created": created, "file": _file_meta(out)}
        answer.update(
            _content_verdict(code, out["code"], op=tool, where=f"_id={inserted_id} version={version}")
        )
        return answer

    def update_file_description(
        self, user_id: int, *, file_name: str, description: str
    ) -> dict[str, Any]:
        """Set an existing file's ``description`` **without saving a new version**.

        Delegates straight to ``DatabaseManager.update_file_metadata``, which is
        the same path ``POST /api/file/<id>/quick-update`` in the webapp takes —
        the "quick description edit" the file page already offers. Nothing here
        re-implements the write; if the two ever have to diverge, that argument
        belongs in one function rather than in two copies of it.

        **No push event, unlike :meth:`save_file`.** The notification says an
        agent *saved a file*, and this neither creates a version nor touches the
        content. Firing it here would put a "file saved" notice on something the
        user would not recognise as a save. See ``docs/deployment/workers.rst``.

        No ``getattr`` probe on the manager, deliberately: a db manager without
        this method cannot serve the tool, and a silent fallback would answer
        "updated" for a write that never happened
        (``bugbot-rules/silent-fallback-to-worse-path.md``). It raises, and the
        test doubles carry the method instead.
        """
        return self._require_dbm().update_file_metadata(
            user_id, file_name=file_name, description=description
        )

    def _emit_push_event(
        self, user_id: int, *, file_name: str, file_id: str, created: bool
    ) -> None:
        """רושם אירוע התראה על שמירת קובץ, לאיסוף על ידי שולח הפוש של ה-WebApp.

        **נקרא רק אחרי ששמירה הצליחה.** רשומה שמתארת כתיבה ונכתבת גם במסלול
        שבו הכתיבה נכשלה היא רשומה שמשקרת, ואין קוד שגיאה שיתפוס את הפער.

        השליחה עצמה אינה קורית בתהליך הזה. ה-WebApp מריץ שולח יחיד תחת נעילת
        ``flock`` ומחזיק את מפתחות ה-VAPID; שליחה מכאן הייתה עוקפת את שניהם.
        מה שנכתב כאן הוא **בקשה** בתור, ולכן הפער בין הרישום לשליחה הוא
        התכנון ולא באג.

        ``user_id`` מגיע מהטוקן המאומת של הקריאה (‏``current_user_id``) ולעולם
        לא מארגומנט של הכלי — הוא קובע למי תישלח ההתראה.

        כשל ברישום **אינו מפיל את השמירה**: הקובץ כבר נשמר, וההתראה היא תוצר
        לוואי שלה. אבל הוא גם אינו שקט — בלי שורת הלוג, תור שהפסיק להתמלא
        נראה בדיוק כמו סוכן שלא כתב כלום. (הרישום עצמו — :meth:`_insert_push_event`.)
        """
        self._insert_push_event(
            {
                "user_id": int(user_id),
                "kind": "file_saved",
                "file_name": file_name,
                # ‏``file_id`` הוא בדיוק המזהה שה-insert כתב
                # (``save_code_snippet_returning_id``), ולכן הוא מצביע על
                # הגרסה של הכותב הזה גם כששני כותבים שומרים את אותו שם.
                #
                # ‏``created`` עדיין נגזר מקריאה **לפי שם** לפני השמירה: בשתי
                # שמירות מקבילות לאותו שם שתיהן יכולות לראות "אין קובץ"
                # ולדווח "חדש". שתיהן גרסאות של אותו קובץ ושל אותו משתמש,
                # ולכן הקישור בהתראה נוחת במקום הנכון והנזק הוא בכותרת.
                # ‏``save_file`` מחזיר את אותו ``created`` ללקוח ה-MCP עם
                # אותה חשיפה בדיוק — ההתראה אינה מוסיפה אותה.
                "file_id": file_id,
                "created": bool(created),
                "created_at": _dt.datetime.now(_dt.timezone.utc),
                "needs_push": True,
            }
        )

    def _insert_push_event(self, event: dict[str, Any]) -> None:
        """רושם בקשת התראה אחת לאוסף ``push_events`` — **הדרך היחידה** שבה השירות כותב לתור.

        שני הסוגים — ``file_saved`` (:meth:`_emit_push_event`) ו-``note_comment``
        (:meth:`comment_note`) — עוברים כאן, ולכן שניהם כפופים לאותו דגל
        (:func:`_push_events_enabled`, שנקרא בצד הכותב) ולאותו טיפול בכשל: רישום שנכשל אינו
        מפיל את הכתיבה שכבר קרתה, אבל נרשם ללוג, כדי שתור שהפסיק להתמלא לא ייראה כמו שקט.
        הקוראים מגיעים לכאן רק אחרי כתיבה שהצליחה.
        """
        if not _push_events_enabled():
            return
        try:
            self._raw_mongo()["push_events"].insert_one(event)
        except Exception:
            logger.warning("push event insert failed (kind=%s)", event.get("kind"), exc_info=True)

    # -- collections -------------------------------------------------------
    def list_collections(self, user_id: int, *, limit: int = 100) -> dict[str, Any]:
        return self._collections().list_collections(user_id, limit=limit)

    def get_collection(self, user_id: int, *, collection_id: str) -> dict[str, Any]:
        return self._collections().get_collection(user_id, collection_id)

    def get_collection_items(
        self,
        user_id: int,
        *,
        collection_id: str,
        page: int = 1,
        per_page: int = 50,
        folder: str | None = None,
    ) -> dict[str, Any]:
        result = self._collections().get_collection_items(
            user_id, collection_id, page=page, per_page=per_page, folder_filter=folder
        )
        # Defense-in-depth: collection items are file *references* (no code today),
        # but never let a heavy content field slip through if the manager changes.
        if isinstance(result, dict) and isinstance(result.get("items"), list):
            result["items"] = [_strip_heavy(item) for item in result["items"]]
        return result

    # -- העלאות ממתינות (``PUT /api/agent/upload``) -------------------------
    #
    # הראוט (``mcp_server/uploads.py``) כותב, ו-``codekeeper_save_file`` /
    # ``codekeeper_append_file`` צורכים. המפרט — ``mcp_uploads.py``.
    #
    # **ערוץ הכשל: ``UploadStorageUnavailable``.** שגיאת pymongo בלבד מתורגמת
    # אליה, ונרשמת כאן פעם אחת; כל חריגה אחרת היא באג ועולה כמו שהיא — אותה
    # הכרעה של הקריאה החוזרת ב-``save_file``, ומאותה סיבה: באג שמוצג כתקלה
    # רגעית נראה כמו משהו שיעבור מעצמו.
    def _uploads_coll(self) -> Any:
        return self._raw_mongo()[MCP_UPLOADS_COLLECTION]

    def _confirm_upload_ttl(self, coll: Any) -> bool:
        """הבנאי של שער ``UPLOAD_TTL``: בונה דרך ההצהרה היחידה, ומאמת בקריאה חוזרת.

        ``ensure_mcp_uploads_indexes`` היא אותה פונקציה שרצה בכל עלייה, ולכן אין
        כאן מפרט שני. **ערך ההחזרה שלה אינו ההכרעה**, בכוונה: כשל שלה כבר יצא
        שם כאירוע ברמת error, וההכרעה היא ``list_indexes`` — הדגל נדלק רק כשהמסד
        עצמו מראה TTL במפרט, ולא כי פונקציה אמרה שבנתה אותו
        (``docs/performance-sticky-notes.rst``, "הדגל נכתב רק אחרי אימות בקריאה
        חוזרת"; ``_ensure_versions_index`` עושה אותו דבר).
        """
        self._require_dbm().ensure_mcp_uploads_indexes()
        return any(is_upload_ttl_index(row) for row in coll.list_indexes())

    def upload_storage_ready(self) -> bool:
        """האם מותר לקבל העלאה: ה-TTL שמוחק העלאות שלא נצרכו **אומת** במסד.

        בלעדיו "חמש העלאות ממתינות" הוא חסם על הנייר — הספירה מדלגת על מה
        שפקע, והתוכן נשאר לצמיתות. לכן fail-closed, עם ניסיון בנייה חוזר אחרי
        ``_INDEX_RETRY_SECONDS`` — אותו מנוע ואותה הכרעה של צילומי הפתקים
        (``snapshot_failed``). אחרי שאומת פעם אחת בתהליך, זו בדיקת דגל בלבד.
        """
        return self._ensure_enforced_index(
            self._uploads_coll(), _EnforcedIndex.UPLOAD_TTL, self._confirm_upload_ttl
        )

    def pending_upload_expiries(self, user_id: int, *, limit: int) -> list[_dt.datetime]:
        """מועדי הפקיעה של ההעלאות החיות של המשתמש, מהקרוב לרחוק — עד ``limit``.

        שאילתה אחת לשתי השאלות של מכסת הממתינות: האם הגענו לתקרה (חזרו
        ``limit`` מועדים), ומתי יתפנה מקום (הראשון). נשען על האינדקס
        ``(user_id, expires_at)``: שוויון, ואז טווח ומיון על אותו שדה.
        """
        query = {
            "user_id": int(user_id),
            UPLOAD_EXPIRES_FIELD: {"$gt": _dt.datetime.now(_dt.timezone.utc)},
        }
        try:
            docs = list(
                self._uploads_coll()
                .find(query, {UPLOAD_EXPIRES_FIELD: 1, "_id": 0})
                .sort(UPLOAD_EXPIRES_FIELD, 1)
                .limit(int(limit))
            )
        except _PyMongoError as exc:
            raise _upload_storage_error("count pending uploads") from exc
        return [as_utc(doc[UPLOAD_EXPIRES_FIELD]) for doc in docs]

    def create_upload(self, user_id: int, *, text: str, size_bytes: int) -> dict[str, Any]:
        """שומר העלאה ומחזיר ``{"upload_id", "content_sha256"}``.

        ``content_sha256`` מחושב ב-:func:`_content_sha256` — ההגדרה של
        ``file.content_sha256``, ולכן ה-hash שהסוכן מקבל עכשיו הוא מה ש-
        ``file.content_sha256`` יהיה אחרי שמירה ב-``codekeeper_save_file``. אחרי הוספה
        ``file.content_sha256`` הוא של הקובץ כולו (``_UPLOAD_HASH_AFTER_APPEND`` ב-
        ``server.py``). והוא נשמר עם ההעלאה: ``_load_upload`` ב-``handlers.py``
        משווה אליו את הטקסט ברגע שהוא נשלף, לפני כל בדיקה אחרת. ``size_bytes``
        הוא אורך הבתים שהגיעו; פענוח UTF-8 קפדני מחזיר בדיוק אותם בתים בקידוד
        חוזר, ולכן זה גם האורך של ``text`` ב-UTF-8.

        שורת ה-``INFO`` כאן היא הנראות היחידה של העלאה בייצור: PostHog אינו רואה
        ראוטים, וסירובים אינם נרשמים (#3432). בלי המזהה ובלי התוכן.
        """
        now = _dt.datetime.now(_dt.timezone.utc)
        upload_id = new_upload_id()
        content_sha256 = _content_sha256(text)
        try:
            result = self._uploads_coll().insert_one(
                {
                    "upload_id": upload_id,
                    "user_id": int(user_id),
                    "text": text,
                    "bytes": int(size_bytes),
                    "chars": len(text),
                    "content_sha256": content_sha256,
                    "created_at": now,
                    # מועד המחיקה עצמו — ``expireAfterSeconds`` הוא 0, ולכן משך
                    # החיים מוגדר רק כאן (ראו ``mcp_uploads.UPLOAD_EXPIRES_FIELD``).
                    UPLOAD_EXPIRES_FIELD: now + _dt.timedelta(seconds=UPLOAD_TTL_SECONDS),
                }
            )
        except _PyMongoError as exc:
            raise _upload_storage_error("store an upload") from exc
        # כתיבה שלא אושרה (``w=0``) אינה עדות שנשמר דבר, ומזהה שיימסר עליה היה
        # נענה ``upload_not_found`` בצריכה. ``acknowledged`` הוא ``False`` רק שם
        # (``pymongo/results.py``, ``_WriteResult.acknowledged``).
        if not result.acknowledged:
            logger.warning("mcp upload storage: the insert was not acknowledged (w=0)")
            raise UploadStorageUnavailable("store an upload: the write was not acknowledged")
        logger.info(
            "mcp upload: stored %d bytes, %d chars for user %s", int(size_bytes), len(text), user_id
        )
        return {"upload_id": upload_id, "content_sha256": content_sha256}

    def find_upload(self, user_id: int, upload_id: str) -> dict[str, Any] | None:
        """ההעלאה החיה של המשתמש — ``{"text", "bytes", "content_sha256"}`` — או ``None``.

        ``None`` אחד לשלושה מצבים — פגה, נצרכה, של משתמש אחר — **בלי לגלות
        איזה**, כמו ``get_note`` על פתק של אחר. אינה צורכת: ``file_exists`` ו-
        ``existence_check_unavailable`` שבאים אחריה אינם שורפים את ההעלאה.

        טקסט שאינו מחרוזת נופל בקול (``TypeError``, עם שם הטיפוס בלבד), כמו
        ``_full``: אין כותב שכותב דבר כזה, ולכן זה חוזה שנשבר.

        ``content_sha256`` — מה שנשמר עם ההעלאה כשהגיעה, **כמו שנקרא ובלי בדיקה**,
        ``None`` כשהשדה חסר. ההשוואה שלו לטקסט היא של ``_load_upload`` ב-
        ``handlers.py``, מיד אחרי השליפה, ושם hash פגום הוא העלאה פסולה ולא חוזה שנשבר:
        התשובה היא ``upload_corrupted``, כמו על טקסט שהשתבש.
        """
        try:
            doc = self._uploads_coll().find_one(
                _live_upload(user_id, upload_id), {"text": 1, "bytes": 1, "content_sha256": 1, "_id": 0}
            )
        except _PyMongoError as exc:
            raise _upload_storage_error("read an upload") from exc
        if doc is None:
            return None
        text = doc.get("text")
        if not isinstance(text, str):
            raise TypeError(f"stored upload text is {type(text).__name__}, not str")
        return {"text": text, "bytes": int(doc.get("bytes") or 0), "content_sha256": doc.get("content_sha256")}

    def _delete_live_upload(self, user_id: int, upload_id: str, *, operation: str) -> bool:
        """**המקום היחיד שמוחק העלאה.** ``True`` רק כשהמחיקה הזו מחקה אותה.

        ``delete_one`` אטומי במסד, ולכן משתי מחיקות מקבילות של אותו מזהה רק אחת
        רואה ``deleted_count == 1``. אותו מסנן של :meth:`find_upload`
        (:func:`_live_upload`). ``operation`` הוא לשורת ה-WARNING של שגיאת מסד.
        """
        try:
            return self._uploads_coll().delete_one(_live_upload(user_id, upload_id)).deleted_count == 1
        except _PyMongoError as exc:
            # כולל ``InvalidOperation`` על כתיבה שלא אושרה — ``deleted_count``
            # אינו זמין שם (``pymongo/results.py``), ולכן אין כאן עדות למחיקה.
            raise _upload_storage_error(operation) from exc

    def consume_upload(
        self, user_id: int, upload_id: str, *, tool: str, size_bytes: int, chars: int
    ) -> bool:
        """מוחק את ההעלאה — **השער לחד-פעמיות**. ``True`` רק כשהמחיקה הזו מחקה אותה.

        משתי צריכות מקבילות של אותו מזהה רק אחת רואה ``True``; השנייה רואה ``False``
        ואינה שומרת. זה נכון גם מחוץ לתור הכתיבה של התהליך, כי המחיקה אטומית במסד
        (:meth:`_delete_live_upload`).

        ``tool``, ``size_bytes`` ו-``chars`` הם לשורת ה-``INFO`` בלבד.
        """
        consumed = self._delete_live_upload(user_id, upload_id, operation="consume an upload")
        if consumed:
            logger.info(
                "mcp upload: consumed by %s (%d bytes, %d chars) for user %s",
                tool, int(size_bytes), int(chars), user_id,
            )
        return consumed

    def discard_upload(
        self, user_id: int, upload_id: str, *, tool: str, reason: str, size_bytes: int, chars: int
    ) -> None:
        """מוחק העלאה שהטקסט השמור שלה אינו מה שהגיע — ניקיון, **לא** השער.

        ``_load_upload`` ב-``handlers.py`` כבר החליט שההעלאה פסולה, והתשובה לסוכן
        (``upload_corrupted``) אינה תלויה במה שקורה כאן. לכן שגיאת מסד אינה עולה: היא
        נרשמת כבר ב-:func:`_upload_storage_error`, השורה כאן אומרת "deleted: unknown",
        וההעלאה פוקעת ב-TTL. באג — כל חריגה שאינה של pymongo — עולה כמו שהוא.

        שורת ``ERROR`` אחת, בלי המזהה ובלי התוכן — כמו שורות ה-``INFO`` של העלאה ושל
        צריכה. בלעדיה אחסון שמשבש העלאות נראה בדיוק כמו סוכן שהעלה שוב. ``consumed``
        אינו נרשם, כי ההעלאה לא נצרכה לשמירה.
        """
        try:
            deleted = "yes" if self._delete_live_upload(user_id, upload_id, operation="discard an upload") else "no"
        except UploadStorageUnavailable:
            deleted = "unknown (the upload storage did not answer; the upload expires with its TTL)"
        logger.error(
            "mcp upload: %s refused a corrupted upload (%s; %d bytes, %d chars) for user %s — deleted: %s",
            tool, reason, int(size_bytes), int(chars), user_id, deleted,
        )

    # -- sticky notes ------------------------------------------------------
    def _raw_mongo(self) -> Any:
        mongo = self._mongo if self._mongo is not None else getattr(self._require_dbm(), "db", None)
        if mongo is None:
            raise RuntimeError("MongoDB handle unavailable for sticky notes")
        return mongo

    def _notes_coll(self) -> Any:
        coll = self._raw_mongo()["sticky_notes"]
        # **כל אינדקסי השאילתה, לא רק זה של ה-scope.** ה-MCP הוא כותב מלא
        # של פתקים — קובץ, לוח, וקובץ בריפו — ובנה עד היום אינדקס אחד.
        # פריסה שבה הוא רץ בלי הוובאפ הותירה כל שאילתת לוח וריפו בסריקת
        # אוסף.
        #
        # **המפרטים זהים בייט-לבייט לאלה שבוובאפ** (``_ensure_indexes``):
        # מונגו דוחה ב-code 85/86 אינדקס בשם קיים עם מפתחות אחרים, כלומר
        # סטייה של תו אחד הופכת את הבוטסטראפ השני לכשל שקט לצמיתות.
        # חד-פעמי, ולא מפיל כלי.
        # **הדגל נקבע אחרי הלולאה ותחת נעילה, ולא לפניה.** קודם הוא נקבע
        # ראשון, ולכן קורא מקביל שנכנס באמצע היה מדלג על הבנייה וממשיך
        # לשאילתה בלי שהאינדקס קיים — חלון שנפתח כשגופי הכלים ירדו מלולאת
        # האירועים ב-#3379, וקודם לכן הלולאה מנעה אותו. הנעילה מונעת גם את
        # הריצה הכפולה של ה-``create_index``.
        #
        # מה שלא השתנה, ובכוונה: כשל ביצירת אינדקס נרשם ואינו נבנה שוב
        # בתהליך הזה. זו התנהגות קיימת, ושינוי שלה הוא החלטה בפני עצמה.
        if not self._notes_idx_done:
            with self._lazy_lock:
                if not self._notes_idx_done:
                    for keys, name in (
                        ([("user_id", 1), ("scope_id", 1)], "user_scope_idx"),
                        ([("user_id", 1), ("board_id", 1)], "user_board_idx"),
                        ([("user_id", 1), ("repo_name", 1), ("repo_path", 1)], "user_repo_idx"),
                        # חיפוש לפי שם חוצה את שלושת היעדים, ולכן אינו יכול
                        # להישען על אף אחד משני האינדקסים הייחודיים:
                        # ה-``partialFilter`` שלהם דורש ``board_id``, או
                        # ``repo_name`` **וגם** ``repo_path`` — פרדיקטים
                        # שהחיפוש אינו נושא.
                        ([("user_id", 1), ("title", 1)], "user_title_idx"),
                        # **האינדקס שהחיפוש כאן באמת צריך.** ``search_notes``
                        # ממיין ב-``updated_at`` יורד, ו-``explain`` על
                        # השאילתה הזו הראה שמונגו בוחרת ב-``updated_desc``
                        # ולכן סורקת את הפתקים של **כל** המשתמשים. כאן ולא
                        # רק בוובאפ, כי זה החיפוש שרץ, ופריסה של ה-MCP בלי
                        # הוובאפ הייתה משאירה אותו בסריקה החוצה.
                        ([("user_id", 1), ("updated_at", -1)], "user_updated_idx"),
                        # הארכיון: תקרת המשתמש נספרת דרכו (``active_notes_filter``),
                        # וגם כאן — כלומר בלי האינדקס, פריסה של ה-MCP בלי הוובאפ
                        # הייתה סופרת כל יצירת פתק בקריאת מסמכים.
                        ([("user_id", 1), ("archived_at", -1), ("_id", -1)], "user_archived_idx"),
                        # החיפוש בלי הארכיון (``note_search_filter``): בלעדיו תוכנית
                        # של מילה נדירה נשמרת במטמון ומשרתת גם מילה נפוצה — הנימוק
                        # והמדידה ליד ``_QUERY_INDEX_SPECS`` בוובאפ.
                        ([("user_id", 1), ("archived_at", 1), ("updated_at", -1)], "user_archived_updated_idx"),
                        # הפתקים הנעוצים לעמוד הקבצים. ה-MCP אינו נועץ ואינו קורא את הרשימה,
                        # והאינדקס כאן לפי הכלל שכל אינדקס פתקים נוגע בשלושה מקומות
                        # (``docs/dev/sticky_notes_extending_backend.rst``, בסוף הסעיף על
                        # החיפוש): אותו מפרט בדיוק כמו ב-``_QUERY_INDEX_SPECS`` של הוובאפ, כך
                        # שסדר העלייה של שני השירותים אינו משנה את מה שנבנה.
                        ([("user_id", 1), ("files_page_pinned_at", 1), ("_id", 1)], "files_page_pinned_idx"),
                    ):
                        try:
                            coll.create_index(keys, name=name)
                        except Exception:
                            logger.warning(
                                "sticky notes index %s creation failed (non-fatal)",
                                name,
                                exc_info=True,
                            )
                    self._notes_idx_done = True
        # ``create_board_note`` מחזיר ``duplicate_title`` על סמך דחייה של
        # המסד. אם האינדקס אינו שם — והוא נוצר עד היום רק בוובאפ — ההבטחה
        # ריקה. פריסה של ה-MCP בלי הוובאפ היא בדיוק המקרה הזה.
        #
        # **הבנייה אינה חד-פעמית כמו השכנה שמעל.** דגל "ניסינו" שנדלק לפני
        # הניסיון הופך כשל חולף אחד — נפילת רשת בעליית התהליך — לתהליך שלם
        # שרץ בלי אכיפה עד שיופעל מחדש. כאן מנסים שוב, עם השהיה, עד שהאינדקס
        # מאומת בקריאה חוזרת.
        self._ensure_title_index(coll)
        return coll

    #: כמה להמתין בין ניסיונות בנייה כושלים, בשניות
    _INDEX_RETRY_SECONDS = 60.0

    def _ensure_enforced_index(
        self, coll: Any, which: _EnforcedIndex, builder: Callable[[Any], bool]
    ) -> bool:
        """המנוע המשותף לאינדקסי האכיפה. מחזיר האם האילוץ **חי** כרגע.

        לכל אינדקס :class:`_IndexGate` משלו, כלומר זוג דגלים **עצמאי**. זה
        לא סגנון: דגל משותף היה נותן לכשל של האחד לחסום את הניסיון של
        השני, ולהצלחה של האחד להדליק אכיפה שלא אומתה עבור השני — כלומר
        ``duplicate_title`` שמובטח ולא קיים.

        **הזהות היא ``_EnforcedIndex`` והבנאי הוא פונקציה**, ולא שמות
        מחרוזתיים שנפתרים ב-``getattr``. ההבדל אינו קוסמטי: שם מוטעה של
        דגל היה נקרא כ-``False`` לתמיד, כלומר האינדקס היה נבנה מחדש בכל
        קירור — דרדור שקט לכל חיי התהליך במקום שגיאת תכנות. עכשיו טעות
        בשם היא ``NameError`` באתר הקריאה.

        **בלי נעילה, ובכוונה.** ``retry_at`` נקבע **לפני** הבנייה, ולכן קורא
        שמגיע בזמן שחוט אחר בונה מקבל ``False`` מיד — "לא מאומת עדיין" — ואינו
        ממתין. זו הבחירה ההפוכה מנעילה סביב הבדיקה והבנייה, והיא נובעת מהתקלה
        שבגללה הפתקים קיבלו דגלי מוכנות: בנייה של אינדקסים במסלול הבקשה, תחת
        מנעול משותף, שהבקשות הצטברו מאחוריו (``docs/performance-sticky-notes.rst``).
        כאן זה היה חוט שממתין לכל אורך בנייה איטית — ובראוט ההעלאה, חוט מהמאגר
        של anyio, שמשרת גם את אימות ה-PAT. המחיר: בקשה מקבילה לבנייה הראשונה
        נדחית (fail-closed) במקום להמתין לתוצאה. היא אינה משתמשת באילוץ שלא
        אומת, ולכן אין כאן פרסום של שומר לפני ערך — יש סירוב מוקדם.
        """
        gates = self.__dict__.setdefault("_enforced_index_gates", {})
        gate = gates.get(which)
        if gate is None:
            gate = gates[which] = _IndexGate()

        if gate.ok:
            return True
        now = _time.monotonic()
        if now < gate.retry_at:
            return False
        gate.retry_at = now + self._INDEX_RETRY_SECONDS
        try:
            gate.ok = bool(builder(coll))
        except Exception:
            gate.ok = False
            logger.error("%s index creation failed", which.label, exc_info=True)
        if not gate.ok:
            logger.error("%s index not confirmed — %s", which.label, which.meanwhile)
        return gate.ok

    def _ensure_title_index(self, coll: Any) -> bool:
        """בונה ומאמת את אינדקס שם-פתק-בלוח. מחזיר האם האילוץ **חי** כרגע."""
        from sticky_notes_target import ensure_title_index

        return self._ensure_enforced_index(coll, _EnforcedIndex.BOARD_TITLE, ensure_title_index)

    def _ensure_repo_title_index(self, coll: Any) -> bool:
        """אח מקביל לפתקי ריפו — "שם אחד לכל קובץ בריפו".

        **אינו נקרא מ-**``_notes_coll``, אלא ממסלולי הכתיבה שנותנים שם —
        ``create_repo_note``, ושינוי שם ב-``update_note`` (:meth:`_title_taken_by_code`):
        ההבטחה ``duplicate_title`` נאמרת רק במסלולי הכתיבה, ולכן רק הם
        משלמים על אימותה. אינדקס הלוח, לעומתו, עדיין נבנה מ-``_notes_coll``
        גם במסלולי קריאה — חוב קיים שקדם ל-PR הזה ולא נגרר לכאן.
        """
        from sticky_notes_target import ensure_repo_title_index

        return self._ensure_enforced_index(coll, _EnforcedIndex.REPO_TITLE, ensure_repo_title_index)

    def _title_taken_by_code(
        self, coll: Any, user_id: int, note: dict[str, Any], title: str, *, exclude_id: Any
    ) -> bool:
        """שם לפתק — חדש או קיים — האם הוא תפוס, **בבדיקת קוד, ורק כשהאינדקס של היעד לא אומת**.

        **המקום היחיד שמחליט** על הגיבוי לאכיפת השם, לשלושת מסלולי הכתיבה שנותנים שם: ``create_board_note``,
        ``create_repo_note``, ושינוי שם ב-``update_note``. ``note`` הוא הפתק שהשם נכתב אליו — המסמך החדש ביצירה,
        או הפתק כמו שנקרא בעדכון — וההכרעה לפי סוג היעד שלו (``note_target_kind``, ולא לפי נוכחות שדה
        בודד — ה-docstring שלה). במצב התקין האינדקס מאומת, הפונקציה מחזירה ``False`` בלי שאילתה, והמסד
        הוא שדוחה שם תפוס בכתיבה עצמה.

        * **לוח** — :meth:`_ensure_title_index`, ואם לא אומת — ``title_is_taken``.
        * **ריפו** — :meth:`_ensure_repo_title_index`, ואם לא אומת — ``repo_title_is_taken``. **הקריאה
          כאן היא גם מה שבונה את האינדקס במסלולי הכתיבה:** ההבטחה ``duplicate_title`` נאמרת בהם, ולכן
          רק הם משלמים על אימותה (``docs/dev/sticky_notes_extending_backend.rst``, "אכיפה שנבנית רק בצד
          אחד"). אינדקס הלוח נבנה כבר מ-``_notes_coll``.
        * **קובץ וארכיון** — אין ייחודיות, ובמכוון: על קובץ אותו שם הוא עוד גרסה, ושני האינדקסים
          דורשים לוח או קובץ בריפו.

        ``exclude_id`` — הפתק עצמו בעדכון (``None`` ביצירה), בתוך השאילתה (ההסבר ב-``title_is_taken``).
        כשל שאילתה הוא "תפוס" (fail-closed, שם).

        **ולמה גיבוי ולא דחייה.** ההצעה החוזרת היא לדחות ב-``title_index_unavailable`` כשהאינדקס אינו
        מאומת, כי בין הבדיקה לכתיבה יש חלון TOCTOU. החלון אמיתי — אבל:

        1. הוובאפ עושה בדיוק את אותו גיבוי (``_title_conflict`` ו-``_repo_title_conflict`` ב-``webapp/sticky_notes_api``).
           דחייה כאן בלבד הייתה יוצרת פער בין הכותבים, וזה סוג הבאג שכל היעד הזה נבנה כדי לסגור.
        2. שתי בדיקות הקוד מחזירות ``True`` על כשל שאילתה, ולכן בתקלת מסד הן כבר דוחות. מה שנשאר:
           אינדקס באמת חסר **וגם** שתי כתיבות מקבילות עם אותו שם — והמחיר שני פתקים עם אותו שם.
        3. דחייה הופכת תקלת אינדקס חולפת להשבתה מלאה של פתקים עם שם.

        תיקון אמיתי הוא אכיפה אטומית, והיא חייבת לחול על **כל** הכותבים במנגנון אחד. ראו
        ``_enforce_note_quotas`` לאותה הכרעה בתקרות.
        """
        from sticky_notes_target import note_target_kind, repo_title_is_taken, title_is_taken

        kind = note_target_kind(note)
        if kind == "board":
            if self._ensure_title_index(coll):
                return False
            return title_is_taken(
                coll, user_id=user_id, board_id=note.get("board_id"), title=title,
                exclude_id=exclude_id,
            )
        if kind == "repo":
            if self._ensure_repo_title_index(coll):
                return False
            return repo_title_is_taken(
                coll, user_id=user_id, repo_name=note.get("repo_name"),
                repo_path=note.get("repo_path"), title=title, exclude_id=exclude_id,
            )
        return False

    # -- מסלול היצירה המשותף ---------------------------------------------
    #
    # שני החלקים שמתחת חולצו כי **סטייה בהם עולה באכיפה, לא בסגנון.** זה
    # בדיוק סוג הכשל שה-PR הזה תיקן במקום אחר: אכיפה שקיימת אצל כותב אחד
    # ולא אצל השני. תקרה שתשתנה במסלול הלוח ולא במסלול הריפו — או ברירת
    # מחדל ויזואלית שתיפרד — היא באג שאיש לא רואה.
    #
    # ``create_note`` (פתק על קובץ) **לא נגרר לכאן במכוון**: היעד שלו אינו
    # נבנה דרך ``build_note_target``, והתקרה שלו היא soft-cap שמעביר על
    # כשל ספירה — שתי החלטות שונות מהותית. איחוד היה מסתיר את ההבדל
    # במקום לתעד אותו.

    def _enforce_note_quotas(self, coll: Any, specs: Any) -> dict[str, Any] | None:
        """בודק את התקרות לפי הסדר. מחזיר מילון שגיאה, או ``None`` אם עברו.

        ``specs`` הוא רצף של ``(query, cap, exempt)``. **``exempt`` הוא
        פר-תקרה ולא פר-קריאה** — מדיניות הפטור אינה תכונה של הקורא אלא של
        התקרה עצמה, וכל מסלול יצירה מצהיר עליה בעצמו. הפונקציה הזו אינה
        קובעת אותה ואינה מניחה עליה דבר.

        (ולמה זה נדרש: התקרה ללוח פטורה לאדמין, והתקרה לקובץ בריפו נאכפת
        עליו — התקרה השנייה שומרת על צורת התוכן ולא על משאבים. שתי
        המדיניות חיות זו לצד זו, ולכן דגל יחיד לכל הקריאה לא היה מספיק.)

        **כשל ספירה דוחה.** תקרה שנפתחת לרווחה בדיוק כשהמסד מתקשה אינה
        תקרה. הקוד המוחזר נגזר מ**מצב הספירה** ולא מטקסט החריגה — טקסט של
        חריגה בתשובה הוא דלף ממתין.

        **ידוע ולא מטופל כאן:** בין הספירה ל-``insert_one`` יש חלון שבו שתי
        בקשות מקבילות עוברות.

        זו הכרעה, לא השמטה. ``webapp/sticky_notes_api`` אוכף את אותן תקרות
        באותו רצף ``count_documents`` → ``check_note_quota`` → ``insert_one``,
        ולכן אטומיות שתתווסף כאן בלבד תיצור **פער בין הכותבים** — בדיוק
        סוג הבאג שמנגנון האינדקסים המשותף נבנה כדי לסגור.

        ולמונגו אין דרך להביע "לכל היותר N מסמכים שתואמים לפילטר": תיקון
        אמיתי הוא מונה אטומי או reservation, כלומר **מצב חדש** — מסמך מונה
        לכל (משתמש, משטח), backfill לקיימים, הפחתה מפצה בכל מחיקת פתק,
        ויישוב כשהמונה נסחף. הריפו גם אינו משתמש בטרנזקציות בשום מקום, כך
        שהחלופה הטרנזקציונית מניחה replica set שלא אומת. זה שינוי חוצה-
        שירותים בפני עצמו, לא פרט מימוש של יעד פתק חדש.
        """
        from sticky_notes_target import NoteQuotaError, check_note_quota

        for query, cap, exempt in specs:
            try:
                existing: int | None = int(coll.count_documents(query))
            except Exception:
                existing = None  # ``None`` = "לא ידוע", ו-check_note_quota דוחה עליו
            try:
                check_note_quota(existing, cap, is_admin=exempt)
            except NoteQuotaError:
                code = "note_quota_unknown" if existing is None else "too_many_notes"
                return {"ok": False, "error": code, "max": cap, "count": existing}
        return None

    @staticmethod
    def _new_note_doc(
        user_id: int,
        *,
        target: dict[str, Any],
        content: str,
        color: str,
        mode: str,
        title: str,
        decided_without_you: bool = False,
    ) -> dict[str, Any]:
        """שלד פתק חדש — ברירות המחדל הוויזואליות במקום אחד.

        ``target`` מגיע מ-``build_note_target``, שמריץ את האילוץ "בדיוק יעד
        אחד" **לפני** שהוא מחזיר; לכן אי אפשר להרכיב כאן מסמך לא חוקי.

        שם ריק ← השדה כלל אינו נכתב. זה לא קוסמטי: האינדקס הייחודי משתמש
        ב-``partialFilterExpression`` עם ``$exists``, ולכן שני פתקים עם
        ``title: ""`` היו מתנגשים זה בזה.

        ``decided_without_you`` — הפתק נולד עם החותמת "הוחלט בלעדיך" דולקת, באותה כתיבה
        (``sticky_notes_target.decision_stamp_insert_fields``).
        """
        from sticky_notes_target import decision_stamp_insert_fields

        now = _dt.datetime.now(_dt.timezone.utc)
        return {
            "user_id": int(user_id),
            **target,
            "content": content,
            **({"title": title} if title else {}),
            # מיקום וגודל. עד אוקטובר 2026 אלה היו ברירות המחדל של הוובאפ, ופתק מה-MCP
            # נראה כמו פתק שנוצר ביד. מאז פתק חדש בוובאפ במסך רחב נפתח גדול יותר
            # (``NEW_NOTE_W``/``NEW_NOTE_H`` ב-``webapp/static/js/sticky-notes.js``), וכאן
            # הגודל נשאר כמו שהיה: סוכן אינו יודע באיזה מסך הפתק יוצג.
            "position_x": 120,
            "position_y": 120,
            "width": 260,
            "height": 200,
            "color": color,
            "is_minimized": False,
            "mode": mode,
            **decision_stamp_insert_fields(now if decided_without_you else None),
            "created_at": now,
            "updated_at": now,
        }

    @staticmethod
    def _primary_reader(coll: Any) -> Any:
        """``coll`` לקריאה מה-primary — לקריאה החוזרת של :meth:`_created_note_answer`.

        ``ReadPreference.PRIMARY`` דרך ``Collection.with_options`` (pymongo 4.15.3), כמו
        ``Repository.find_version_by_id``. בלי זה הקריאה יורשת את ה-read preference
        של הלקוח, ומשני שעוד לא ראה את הכתיבה היה עונה "לא נמצא".

        **נקשר לפני ה-insert, באותו נימוק של ``read_back`` ב-``save_file``:** אוסף בלי
        ``with_options`` נופל כאן, לפני שנכתב דבר. אחרי ה-insert אותה חריגה הייתה
        נראית לסוכן כיצירה שנכשלה, והוא היה יוצר פתק שני.
        """
        from pymongo import ReadPreference

        return coll.with_options(read_preference=ReadPreference.PRIMARY)

    @staticmethod
    def _created_note_answer(
        read_back: Any, user_id: int, note: dict[str, Any], res: Any, *, op: str, sent: Any = ()
    ) -> dict[str, Any]:
        """תשובת יצירה של פתק — **מקריאה חוזרת** לפי ה-``_id`` שה-insert החזיר.

        עד כאן היצירה החזירה את ``note`` — המסמך שביקשנו לכתוב — ולכן שכבה
        שהייתה משנה את הגוף בדרך לא הייתה נראית בתשובה. התשובה נבנית ב-
        :func:`_note_write_answer` ממה שנקרא; ``op`` הוא שם הפעולה בשורת הלוג,
        ו-``read_back`` הוא האוסף מ-:meth:`_primary_reader`. ``sent`` — שמות השדות שהסוכן
        בחר בקריאה, ל-:func:`_as_note` (מצב ממשק חוזר רק כשנבחר).

        **למה כאן קריאה נפרדת, ובעדכון לא:** ``insert_one`` מחזיר רק את ה-``_id``,
        ולא את המסמך. זו אותה קריאה חוזרת של ``save_file`` בקבצים: לפי ``_id``
        ו-``user_id``, מה-primary. כתיבה מקבילה לאותו פתק, בחלון שבין ה-insert
        לקריאה, אפשרית רק ממי שכבר קיבל את המזהה שלו מרשימה. ואם היא בכל זאת
        קרתה, ``stored_as_sent: false`` מתאר נכון את מה שיושב במסד.

        **כשהקריאה החוזרת נכשלת בשגיאת מסד, או לא מוצאת את הפתק,** הכתיבה
        עדיין קרתה, ולכן ``ok: true`` — סוכן שהיה מקבל ``ok: false`` היה יוצר
        פתק שני. ``note`` נושא אז רק ``id``, ``stored_as_sent`` הוא ``null``,
        ונרשמת שורת ``WARNING``. **אין hash מהקלט** — hash כזה תמיד "תקין".
        חריגה שאינה של המסד היא באג ועולה הלאה.
        """
        inserted_id = res.inserted_id
        try:
            stored = read_back.find_one({"_id": inserted_id, "user_id": int(user_id)})
        except _PyMongoError:
            # שגיאת מסד בלבד — "לא הצלחתי לקרוא", בדיוק המצב ש-``null`` מתאר.
            # ``exc_info`` של pymongo אינו נושא את ערכי הסינון (ראו ``save_file``).
            logger.warning(
                "mcp write %s: could not read back the created note (_id=%s)",
                op, inserted_id, exc_info=True,
            )
            stored = None
        else:
            if stored is None:
                logger.warning(
                    "mcp write %s: the created note was not found on read-back (_id=%s)",
                    op, inserted_id,
                )
        if stored is None:
            return {"ok": True, "note": {"id": str(inserted_id)}, STORED_AS_SENT: None}
        return _note_write_answer(stored, intended=note["content"], op=op, sent=sent)

    def _related_file_ids(self, user_id: int, file_name: str) -> list[str]:
        """כל מזהי הגרסאות של השם הזה — לפריטת שאילתת הוובאפ (פתקי legacy בלי scope_id)."""
        try:
            rows = self._raw_mongo()["code_snippets"].find(
                {"user_id": int(user_id), "file_name": file_name}, {"_id": 1}
            )
            return [str(r["_id"]) for r in rows if r and r.get("_id") is not None]
        except Exception:
            logger.warning("related file ids lookup failed", exc_info=True)
            return []

    def list_notes(
        self, user_id: int, *, file_name: str, include_content: bool = True
    ) -> dict[str, Any]:
        """List notes for a file (pure read — no backfill, unlike the webapp GET).

        ``include_content=False`` עובר ב-:meth:`_list_note_rows` דרך הצינור
        הרזה: הגוף אינו יוצא מהמסד, וגודלו מגיע ממנו — ראו
        :func:`_lean_notes_pipeline`.
        """
        from sticky_notes_scope import make_scope_id  # מודול טהור בשורש הריפו

        scope_id = make_scope_id(int(user_id), file_name)
        related = self._related_file_ids(user_id, file_name)
        query = _notes_scope_filter(user_id, scope_id, related)
        return self._notes_answer(
            {"ok": True, "file_name": file_name}, query, include_content=include_content,
            user_id=int(user_id))

    def _notes_answer(
        self, head: dict[str, Any], query: dict[str, Any], *, include_content: bool, user_id: int
    ) -> dict[str, Any]:
        """תשובת כלי רשימת פתקים (``list_notes`` / ``list_board_notes``), בתוך התקציב.

        ``head`` הם השדות שלפני ``count`` ו-``notes`` — מי הקובץ או הלוח. התשובה נמדדת
        כפי שהיא נשלחת: המעטפת במקרה הגרוע (``count`` בתקרת :data:`NOTES_LIST_LIMIT`),
        ואחריה כל שורה כפי שהיא יושבת ברשימה (``list_item_cost``), תוך כדי הקריאה מהמסד.

        **רשימה שאינה נכנסת — סירוב, לא חיתוך**, ו**הקריאה נעצרת** ברגע שהתקציב עבר:
        אין סיבה למשוך מהמסד את שאר הגופים של תשובה שלא תישלח. חיתוך היה משאיר פתקים
        בחוץ בלי שום דרך לבקש אותם, כי לכלים האלה אין עימוד — וזה בדיוק החסם ש-
        ``codekeeper_get_note`` נבנה בשבילו. לכן ``answer_too_large`` עם ``bytes`` —
        כמה התשובה שקלה **כשהקריאה נעצרה**, כלומר חסם תחתון על גודלה המלא, וגדול
        מ-``max`` — והפניה: במצב המלא ל-``include_content=false`` ואז ``get_note``
        לכל פתק; במצב הרזה — שגם הוא אינו נכנס רק כשהתקרה הרכה על מספר הפתקים נפרצה —
        ל-``codekeeper_search_notes``.

        ``list_repo_notes`` אינו עובר כאן, ואינו מצהיר על תקרת תשובה: אין לו מצב רזה,
        ו-``MAX_NOTES_PER_REPO_FILE`` פתקים של ``MAX_NOTE_CHARS`` תווים כל אחד הם יותר
        מהתקציב — סירוב היה חוסם אותו לגמרי. החשבון ב-``docs/mcp-server.rst``, בטבלת הקבועים.
        """
        worst = {**head, "count": NOTES_LIST_LIMIT, "notes": []}
        room = OUTPUT_BYTE_BUDGET - len(wire_json(worst)) - NONEMPTY_LIST_BYTES
        notes = self._list_note_rows(
            query, include_content=include_content, byte_budget=room, user_id=user_id)
        if isinstance(notes, int):
            return {
                "ok": False, **too_large(notes + len(wire_json(worst)) + NONEMPTY_LIST_BYTES),
                **{k: v for k, v in head.items() if k != "ok"},
                "hint": _NOTES_TOO_LARGE_HINT if include_content else _LEAN_NOTES_TOO_LARGE_HINT,
            }
        return {**head, "count": len(notes), "notes": notes}

    def _list_note_rows(
        self,
        query: dict[str, Any],
        *,
        include_content: bool,
        byte_budget: int | None = None,
        user_id: int | None = None,
    ) -> list[dict[str, Any]] | int:
        """שורות רשימת פתקים, מסודרות לפי יצירה, עד :data:`NOTES_LIST_LIMIT`.

        המסלול המלא הוא ``find`` בלי היטלה — כלי הרשימה מחזירים את הגוף, וזו
        התנהגותם מאז ומתמיד. המסלול הרזה הוא :func:`_lean_notes_pipeline`, שבו
        הגוף נשאר במסד. שני המסלולים חולקים שאילתה, מיון ותקרה — כאן, פעם
        אחת, ולא בכל כלי רשימה בנפרד.

        עם ``byte_budget`` — המקום לשורות ברשימה שבראש התשובה — כל שורה נמדדת כפי
        שהיא נשלחת (``list_item_cost``), והקריאה מהסמן **נעצרת** בשורה שעוברת אותו:
        אז חוזר מספר הבתים שנצברו עד שם (``int``) במקום הרשימה. ראו
        :meth:`_notes_answer`.

        **במסלול הרזה השורות נאספות לפני המדידה**, כי ``open_threads`` נספר בשאילתה
        אחת על כל המזהים (:meth:`_with_open_threads`) — לא קריאה לכל פתק. השורות שם
        קטנות (בלי גוף, עד :data:`NOTES_LIST_LIMIT`), ולכן העצירה המוקדמת, שנועדה לא
        למשוך גופים שלא יישלחו, אינה חוסכת שם דבר. ``user_id`` נדרש במסלול הזה.

        שורה במסלול המלא היא :func:`_as_listed_note` — בלי שדות היעד, שכבר בראש התשובה.
        """
        coll = self._notes_coll()
        serialize: Callable[[Any], dict[str, Any]]
        if include_content:
            rows: Any = coll.find(query).sort("created_at", 1).limit(NOTES_LIST_LIMIT)
            serialize = _as_listed_note
        else:
            if user_id is None:
                raise ValueError("the lean notes listing needs user_id for open_threads")
            rows = self._with_open_threads(int(user_id), list(coll.aggregate(_lean_notes_pipeline(query))))
            serialize = _as_note_summary
        notes: list[dict[str, Any]] = []
        used = 0
        for raw in rows:
            note = serialize(raw)
            if byte_budget is not None:
                used += list_item_cost(note)
                if used > byte_budget:
                    return used
            notes.append(note)
        return notes

    def create_note(
        self,
        user_id: int,
        *,
        file_name: str,
        content: str,
        line: int | None,
        color: str,
        anchor_text: str | None,
        anchor_id: str | None,
        decided_without_you: bool = False,
    ) -> dict[str, Any]:
        """Insert a webapp-schema note attached to an existing file.

        ``decided_without_you`` — הפתק נולד עם החותמת "הוחלט בלעדיך" דולקת, באותה כתיבה, כמו ב-:meth:`_new_note_doc`.
        """
        from .handlers import MAX_NOTES_PER_SCOPE
        from sticky_notes_scope import make_scope_id
        from sticky_notes_target import decision_stamp_insert_fields

        # Fresh, not the cached getter: the note is bound to the name and the
        # ``_id`` read here, and a cached hit still points at a file the webapp
        # has renamed or saved a newer version of since.
        doc = _latest_fresh(self._require_dbm(), int(user_id), file_name)
        if not doc:
            return {
                "ok": False,
                "error": "file_not_found",
                "hint": "save the file first with codekeeper_save_file",
            }
        canonical_name = str(doc.get("file_name") or file_name)
        scope_id = make_scope_id(int(user_id), canonical_name)
        related = self._related_file_ids(user_id, canonical_name)

        coll = self._notes_coll()
        try:
            existing = int(coll.count_documents(_notes_scope_filter(user_id, scope_id, related)))
        except Exception:
            existing = 0  # המגן הוא soft-cap; כשל ספירה לא חוסם יצירה
        if existing >= MAX_NOTES_PER_SCOPE:
            return {
                "ok": False,
                "error": "too_many_notes",
                "max": MAX_NOTES_PER_SCOPE,
                "count": existing,
            }

        now = _dt.datetime.now(_dt.timezone.utc)
        note = {
            "user_id": int(user_id),
            "file_id": str(doc.get("_id") or ""),
            "content": content,
            # מיקום וגודל — כמו ב-``_new_note_doc``, ומאותה סיבה: הם כבר אינם הגודל
            # של פתק חדש בוובאפ במסך רחב (``NEW_NOTE_W``/``NEW_NOTE_H``).
            "position_x": 120,
            "position_y": 120,
            "width": 260,
            "height": 200,
            "color": color,
            "is_minimized": False,
            "line_start": line,
            "line_end": None,
            "anchor_id": anchor_id,
            "anchor_text": anchor_text,
            "scope_id": scope_id,
            "file_name": canonical_name,
            **decision_stamp_insert_fields(now if decided_without_you else None),
            "created_at": now,
            "updated_at": now,
        }
        read_back = self._primary_reader(coll)
        res = coll.insert_one(note)
        return self._created_note_answer(read_back, user_id, note, res, op="create_note")

    # -- note boards -------------------------------------------------------
    #
    # הלוחות הם משטח שני לאותם פתקים, ולכן כל מה שכאן נשען על אותם מודולים
    # טהורים שהוובאפ משתמש בהם — ``note_boards`` ו-``sticky_notes_target``.
    # אין כאן לוגיקה חדשה, רק חיווט: כלל שמופיע פעמיים מתפצל בסוף.

    def _boards_coll(self) -> Any:
        return self._raw_mongo()["note_boards"]

    def _owned_board(self, user_id: int, board_id: str) -> dict[str, Any] | None:
        """הלוח, אם הוא של המשתמש. אחרת ``None``.

        **בעלות נבדקת לפני כל נגיעה בפתקים.** בלי זה ``board_id`` שרירותי
        היה מחזיר את הפתקים של מישהו אחר — הפילטר על ``user_id`` בשאילתת
        הפתקים מגן, אבל הסתמכות על הגנה במורד הזרם היא בדיוק סוג ההנחה
        שנשברת כשמישהו משנה את השאילתה.
        """
        from bson import ObjectId  # lazy heavy import

        try:
            oid = ObjectId(str(board_id))
        except Exception:
            return None
        doc = self._boards_coll().find_one({"_id": oid, "user_id": int(user_id)})
        return doc if isinstance(doc, dict) else None

    @staticmethod
    def _canonical_board_id(board: dict[str, Any]) -> str:
        """המזהה **כפי שהמסד מחזיק אותו**, ולא כפי שהקורא הקליד.

        ``ObjectId`` מקבל גם הקסה גדולה, אבל ``str(ObjectId)`` תמיד קטנה —
        וזה מה שהוובאפ שומר ומחפש לפיו. פתק שנוצר עם ``6A88...`` נשמר
        באותיות גדולות ו**נעלם מהלוח**: הוובאפ מחפש ``6a88...`` ולא מוצא
        כלום. שוחזר מול מונגו אמיתי לפני התיקון.
        """
        return str(board.get("_id"))

    def list_boards(self, user_id: int) -> dict[str, Any]:
        """לוחות המשתמש, עם מונה פתקים. יוצר את לוח ברירת המחדל אם אין."""
        from note_boards import ensure_default_board, list_boards as _list

        db = self._raw_mongo()
        # רשימה חלקית עדיפה על כלי שנופל — אבל כשל שקט כאן פירושו שמשתמש
        # נשאר בלי לוח ברירת מחדל ואיש לא ידע. מדווחים ללוג וגם בתשובה.
        default_board_error: str | None = None
        try:
            ensure_default_board(db, int(user_id))
        except Exception as exc:
            default_board_error = type(exc).__name__
            logger.warning(
                "ensure_default_board failed for user %s: %s", user_id, type(exc).__name__
            )
        rows = _list(db, int(user_id))

        # ``None`` = הספירה נכשלה ואיננו יודעים. ``0`` = ידוע שהלוח ריק.
        # ערבוב השניים הוא בדיוק הכשל שנמנע בוובאפ: "לא זמין" שנראה כמו
        # "ריק" גורם למשתמש להאמין שאיבד פתקים.
        counts: dict[str, int] | None = {}
        try:
            for row in self._notes_coll().aggregate([
                {"$match": {"user_id": int(user_id), "board_id": {"$in": [str(r.get("_id")) for r in rows]}}},
                {"$group": {"_id": "$board_id", "n": {"$sum": 1}}},
            ]):
                counts[str(row.get("_id"))] = int(row.get("n") or 0)
        except Exception:
            counts = None  # לא ידוע — ולא אפס

        boards = [
            {
                "id": str(b.get("_id")),
                "name": str(b.get("name") or ""),
                "is_default": bool(b.get("is_default")),
                "note_count": None if counts is None else counts.get(str(b.get("_id")), 0),
            }
            for b in rows
        ]
        out: dict[str, Any] = {"ok": True, "count": len(boards), "boards": boards}
        if default_board_error:
            out["default_board_error"] = default_board_error
        return out

    def list_board_notes(
        self, user_id: int, *, board_id: str, include_content: bool = True
    ) -> dict[str, Any]:
        """פתקי לוח יחיד (קריאה טהורה).

        ``include_content=False`` — אותו מסלול רזה של :meth:`list_notes`, דרך
        :meth:`_list_note_rows`.
        """
        from sticky_notes_target import board_notes_filter

        board = self._owned_board(user_id, board_id)
        if board is None:
            return {"ok": False, "error": "board_not_found"}

        canonical = self._canonical_board_id(board)
        query = board_notes_filter(int(user_id), canonical)
        return self._notes_answer(
            {"ok": True, "board_id": canonical, "board_name": str(board.get("name") or "")},
            query, include_content=include_content, user_id=int(user_id))

    def create_board_note(
        self,
        user_id: int,
        *,
        board_id: str,
        content: str,
        color: str,
        mode: str,
        title: str = "",
        mode_sent: bool = False,
        decided_without_you: bool = False,
    ) -> dict[str, Any]:
        """פתק חדש על לוח.

        ``mode_sent`` — האם הסוכן בחר ``mode`` בקריאה (``mode`` עצמו מגיע תמיד, עם ברירת המחדל
        כשלא נבחר). מצב ממשק חוזר בתשובה רק כשהקריאה קבעה אותו (:data:`_NOTE_FIELDS`).
        ``decided_without_you`` — :meth:`_new_note_doc`.

        התקרה נאכפת ב-``check_note_quota``, שדוחה גם כשהספירה **נכשלה**.
        זו סטייה מכוונת מ-``create_note`` של הקובץ, שם כשל ספירה מעביר את
        היצירה (soft-cap). תקרה שנפתחת לרווחה בדיוק כשהמסד מתקשה היא לא
        תקרה — והוובאפ כבר מתנהג כך בפתקי לוח.
        """
        from sticky_notes_target import (
            MAX_NOTES_PER_BOARD,
            MAX_NOTES_PER_USER,
            active_notes_filter,
            board_notes_filter,
            build_note_target,
        )

        board = self._owned_board(user_id, board_id)
        if board is None:
            return {"ok": False, "error": "board_not_found"}

        # פטור אדמין — אותה החלטה שכבר נאכפת בוובאפ. בלעדיו אותו משתמש
        # פטור דרך הדפדפן ונחסם דרך MCP, וזו הפתעה ולא מדיניות.
        try:
            from user_roles import is_admin
            is_admin_user = bool(is_admin(int(user_id)))
        except Exception:
            is_admin_user = False  # ספק ← לא פטור

        canonical = self._canonical_board_id(board)
        coll = self._notes_coll()
        # התקרה ללוח פטורה לאדמין, בדיוק כמו התקרה למשתמש — בשונה מהתקרה
        # לקובץ בריפו, שנאכפת על כולם.
        denied = self._enforce_note_quotas(coll, (
            (board_notes_filter(int(user_id), canonical), MAX_NOTES_PER_BOARD, is_admin_user),
            # פתקי הארכיון אינם נספרים בתקרת המשתמש — ההגדרה ב-``active_notes_filter``.
            (active_notes_filter(int(user_id)), MAX_NOTES_PER_USER, is_admin_user),
        ))
        if denied is not None:
            return denied

        note = self._new_note_doc(
            user_id,
            target=build_note_target(board_id=canonical),
            content=content,
            color=color,
            mode=mode,
            title=title,
            decided_without_you=decided_without_you,
        )
        # גיבוי לאכיפה כשהאינדקס לא אומת (:meth:`_title_taken_by_code`). במצב התקין האינדקס
        # מאומת, ואין כאן שום שאילתה נוספת.
        if title and self._title_taken_by_code(coll, int(user_id), note, title, exclude_id=None):
            return {"ok": False, "error": "duplicate_title"}

        read_back = self._primary_reader(coll)
        try:
            res = coll.insert_one(note)
        except _DuplicateKeyError:
            # שם תפוס בלוח — התנגשות ולא תקלה. נתפס לפי **הטיפוס** ולא לפי
            # שם המחלקה: השוואת מחרוזת הייתה נשענת על שם שהדרייבר חופשי
            # לשנות, והייתה תופסת גם כל חריגה זרה שבמקרה נקראת כך. תפיסה
            # לפי טיפוס מכסה גם תת-מחלקות. (חריגה **עוטפת** — כזו שמחזיקה
            # DuplicateKeyError בתוכה — אינה נתפסת כאן בשום שיטה, וגם
            # ההשוואה לשם לא הייתה תופסת אותה.)
            return {"ok": False, "error": "duplicate_title"}
        return self._created_note_answer(
            read_back, user_id, note, res, op="create_board_note", sent=("mode",) if mode_sent else ())

    # -- פתקי ריפו: היעד השלישי ------------------------------------------
    def list_repo_notes(self, user_id: int, *, repo_name: str, repo_path: str) -> dict[str, Any]:
        """פתקים על קובץ בריפו ממורר (קריאה טהורה).

        **סימון היתומים נעשה בקריאה, ואינו מסתיר דבר.** ``orphaned`` נדלק
        **רק** כש-``repo_file_exists`` החזיר ``False`` מפורש; ``None``
        פירושו "השאילתה נכשלה", וקריאה כזו לעולם אינה מסמנת קובץ חי
        כמיותם. הפתקים עצמם מוחזרים בכל מקרה — קובץ שנמחק מהריפו אינו
        סיבה להעלים את מה שנכתב עליו.

        **בלי ``try/except`` סביב השאילתה**, בדיוק כמו ב-``list_board_notes``:
        רשימה ריקה על שאילתה שנכשלה נראית כמו "אין פתקים", וזה בדיוק הכשל
        שדורס קאש ומוליך את הקורא למסקנה הפוכה.
        """
        from sticky_notes_target import normalize_repo_path, repo_notes_filter

        clean_repo = str(repo_name or "")
        clean_path = normalize_repo_path(repo_path)
        query = repo_notes_filter(int(user_id), clean_repo, clean_path)
        notes = self._list_note_rows(query, include_content=True)

        out: dict[str, Any] = {
            "ok": True,
            "repo_name": clean_repo,
            "repo_path": clean_path,
            "count": len(notes),
            "notes": notes,
        }
        if self.repo_path_orphaned(repo_name=clean_repo, repo_path=clean_path):
            out["orphaned"] = True
        return out

    def repo_path_orphaned(self, *, repo_name: str, repo_path: str) -> bool:
        """האם נתיב של פתק ריפו כבר אינו בעץ המשוקף — הכלל היחיד של "מיותם".

        ``True`` **רק** כש-``repo_file_exists`` החזיר ``False`` מפורש. ``None``
        פירושו "השאילתה נכשלה", וקריאה כזו לעולם אינה מסמנת קובץ חי כמיותם.
        משותף ל-:meth:`list_repo_notes` ול-``get_note``, כדי ששני הכלים לא
        יגזרו שני מושגים של יתמות מאותו מניפסט.
        """
        from sticky_notes_target import repo_file_exists

        exists = repo_file_exists(self._raw_mongo(), str(repo_name or ""), str(repo_path or ""))
        return exists is False

    def create_repo_note(
        self,
        user_id: int,
        *,
        repo_name: str,
        repo_path: str,
        content: str,
        color: str,
        mode: str,
        title: str = "",
        mode_sent: bool = False,
        decided_without_you: bool = False,
    ) -> dict[str, Any]:
        """פתק חדש על קובץ בריפו ממורר.

        ``mode_sent`` ו-``decided_without_you`` — כמו ב-:meth:`create_board_note`.

        **שני השערים לפני התקרות הם fail-closed:** מניפסט שלא נענה מחזיר
        ``repo_list_unavailable``/``repo_file_unavailable`` ולא "לא קיים".
        ההבדל אינו סמנטי בלבד — "לא קיים" מזמין את הקורא לתקן את הנתיב,
        וזו עצה שגויה כשהמסד פשוט לא ענה.
        """
        from sticky_notes_target import (
            MAX_NOTES_PER_REPO_FILE,
            MAX_NOTES_PER_USER,
            active_notes_filter,
            build_note_target,
            mirrored_repo_names,
            normalize_repo_path,
            repo_file_exists,
            repo_notes_filter,
        )

        clean_repo = str(repo_name or "")
        clean_path = normalize_repo_path(repo_path)
        db = self._raw_mongo()

        known = mirrored_repo_names(db)
        if known is None:
            return {"ok": False, "error": "repo_list_unavailable"}
        if clean_repo not in known:
            return {"ok": False, "error": "repo_not_found", "repo_name": clean_repo}

        exists = repo_file_exists(db, clean_repo, clean_path)
        if exists is None:
            return {"ok": False, "error": "repo_file_unavailable"}
        if exists is False:
            return {"ok": False, "error": "repo_file_not_found", "repo_path": clean_path}

        try:
            from user_roles import is_admin
            is_admin_user = bool(is_admin(int(user_id)))
        except Exception:
            is_admin_user = False  # ספק ← לא פטור

        coll = self._notes_coll()
        # ה-``False`` בתקרה-לקובץ אינו שריד לניקוי:
        # :data:`MAX_NOTES_PER_REPO_FILE` נאכפת **גם על אדמין** (ראו
        # הדוקסטרינג שלה), וכל הקוראים למשטח הזה הם אדמינים — כלומר
        # "תיקון" ל-``is_admin_user`` היה הופך אותה לתקרה שאינה נאכפת על
        # איש. זה ההבדל היחיד מהמסלול של הלוח.
        denied = self._enforce_note_quotas(coll, (
            (repo_notes_filter(int(user_id), clean_repo, clean_path), MAX_NOTES_PER_REPO_FILE, False),
            (active_notes_filter(int(user_id)), MAX_NOTES_PER_USER, is_admin_user),
        ))
        if denied is not None:
            return denied

        note = self._new_note_doc(
            user_id,
            target=build_note_target(repo_name=clean_repo, repo_path=clean_path),
            content=content,
            color=color,
            mode=mode,
            title=title,
            decided_without_you=decided_without_you,
        )
        # גיבוי לאכיפה כשהאינדקס לא אומת — אותה פונקציה של הלוח ושל שינוי שם
        # (:meth:`_title_taken_by_code`, ושם גם למה גיבוי ולא דחייה). מסלול הכתיבה הזה הוא גם מה
        # שבונה את אינדקס הריפו.
        if title and self._title_taken_by_code(coll, int(user_id), note, title, exclude_id=None):
            return {"ok": False, "error": "duplicate_title"}

        read_back = self._primary_reader(coll)
        try:
            res = coll.insert_one(note)
        except _DuplicateKeyError:
            return {"ok": False, "error": "duplicate_title"}
        return self._created_note_answer(
            read_back, user_id, note, res, op="create_repo_note", sent=("mode",) if mode_sent else ())

    #: השדות שמעידים שכתיבה כלשהי נגעה בפתק. **שלושתם יחד**, ומאותו נימוק
    #: שכתוב במסלול הכשל של :meth:`update_note`: תוכן לבדו הוא ABA (כותב
    #: שהחזיר את הגוף הקודם), חותמת לבדה נקטמת למילישניות, ורק ``write_id``
    #: — אסימון שנוצר לכתיבה אחת ואינו חוזר — מכריע בוודאות במסלול ה-MCP.
    _NOTE_TOUCH_FIELDS = ("content", "updated_at", "write_id")

    #: כמה פעמים לקרוא את הפתק שוב כשהוא זז בין קריאת הגוף לקריאת ההיסטוריה.
    #: אחרי שלושה ניסיונות שבכולם הפתק זז, מישהו כותב בו ברצף, והתשובה
    #: הישרה היא ``conflict`` ולא ניחוש.
    _CONSISTENT_READ_RETRIES = 3

    @classmethod
    def _note_untouched(cls, before: dict[str, Any], after: dict[str, Any] | None) -> bool:
        """האם שום כתיבה לא נגעה בפתק בין שתי קריאות שלו.

        ההגדרה היחידה של "לא נגעו": :meth:`update_note` משתמש בה כדי להוכיח
        שכתיבה שנכשלה לא קרתה, ו-:meth:`get_note` כדי להוכיח שהגוף שקרא
        והגרסה שחישב מתארים את אותו רגע.
        """
        return after is not None and all(
            after.get(k) == before.get(k) for k in cls._NOTE_TOUCH_FIELDS
        )

    def _owned_note_row(self, user_id: int, oid: Any) -> dict[str, Any] | None:
        """המסמך של פתק, אם הוא של הקורא — הקריאה-לפי-מזהה היחידה של פתק.

        הבעלות יושבת **במסנן** ולא בבדיקה אחריו, ולכן פתק של משתמש אחר הוא
        ``None`` — אותה תשובה כמו למזהה שאינו קיים, כדי שהסירוב לא יגלה
        שהמזהה תפוס.
        """
        row = self._notes_coll().find_one({"_id": oid, "user_id": int(user_id)})
        return row if isinstance(row, dict) else None

    def get_note(
        self, user_id: int, *, note_id: str, with_version: bool = False, for_note_view: bool = False
    ) -> dict[str, Any]:
        """פתק בודד לפי מזהה, תחום לבעלות — **הקריאה-לפי-מזהה היחידה** של פתק.

        שני קוראים, ומסלול קריאה אחד: ``note_str_replace`` (עריכת מצא-והחלף
        היא read-modify-write, וכלי הרשימה מחייבים לדעת **איפה** הפתק יושב —
        בדיוק מה שהקורא אינו יודע כשיש בידו ``note_id`` בלבד), והכלי
        ``codekeeper_get_note``, שמבקש גם ``with_version``.

        התשובה נושאת, לצד ``note`` (הסריאליזציה של :func:`_as_note`, שבה
        ``content`` הוא הגוף כמו שהוא שמור), שני דברים שאין ב-``_as_note``:

        - **היעד**, בצורה של :func:`sticky_notes_target.note_target_ref` —
          ``target`` ואיתו בדיוק הארגומנטים של כלי הרשימה המתאים, אותה
          מוסכמה של פגיעת חיפוש. פתק קובץ ישן שנושא ``file_id`` בלבד מקבל
          ``file_name`` דרך :meth:`_backfill_file_names`, מאותה סיבה שהחיפוש
          עושה זאת: פגיעה בלי ``file_name`` היא מבוי סתום. **היעד חוזר רק כאן**:
          ``note`` נבנה עם ``target_inside=False``, ושדות הלוח והריפו אינם חוזרים בתוכו.
        - ``note.content_sha256`` — :func:`_content_sha256` של הגוף ששמור, אותו
          hash שתשובות הכתיבה נושאות (:func:`_note_write_answer`). כך סוכן יכול
          לוודא שהגוף שקרא הוא הגוף שכתב, בלי להשוות את כל הטקסט. עד אוקטובר
          2026 עמד כאן ``stored_content``, הגוף בלי הפענוח שעבר אז ב-``_as_note``;
          כשהפענוח הוסר הוא נעשה זהה ל-``note.content``, ונמחק.

        **``with_version`` — הגוף והגרסה מתארים את אותו רגע, וזה נאכף ולא
        מונח.** הגרסה יושבת באוסף אחר (``sticky_note_versions``), ולכן היא
        קריאה שנייה; ``update_note`` שרץ בין השתיים היה מצמיד לגוף הישן את
        המספר של הגוף החדש, ו-``get_note_version`` עם המספר ההוא היה מחזיר
        גוף אחר מזה שהתשובה נשאה (נתפס בסקירה של #3456). לכן הקריאה
        **תחומה משני הצדדים**: הפתק נקרא, ההיסטוריה נקראת, והפתק נקרא שוב —
        ורק אם שום כתיבה לא נגעה בו בין השתיים (:meth:`_note_untouched`, אותה
        הוכחה משולשת של ``update_note``) הזוג מוחזר. פתק שזז — קוראים שוב,
        עד :data:`_CONSISTENT_READ_RETRIES` פעמים; פתק שזז בכולן מחזיר
        ``conflict``, כי מישהו כותב בו ברצף והתשובה הישרה היא "קרא שוב" ולא
        זוג שאולי אינו תואם. ומה שהחלון הזה **אינו** סוגר: הצילום נכתב לפני
        הדריסה, ולכן בין השניים ההיסטוריה כבר מחזיקה את הגוף הנוכחי בעוד
        הפתק עצמו טרם זז — את זה סוגר :meth:`_version_of_body`, שמזהה את
        המצב הזה לפי התוכן.

        ``for_note_view`` — הקריאה של ``codekeeper_show_note``: הדף של התצוגה צובע לפי ``color``,
        ולכן הצבע חוזר ב-``hex`` (:func:`_note_color_fields`).
        """
        from bson import ObjectId  # lazy heavy import
        from sticky_notes_target import note_target_ref

        try:
            oid = ObjectId(str(note_id))
        except Exception:
            return {"ok": False, "error": "invalid_note_id"}
        row = self._owned_note_row(user_id, oid)
        if row is None:
            return {"ok": False, "error": "not_found"}

        version: int | None = None
        if with_version:
            for _attempt in range(self._CONSISTENT_READ_RETRIES):
                version = self._version_of_body(int(user_id), str(oid), row.get("content"))
                again = self._owned_note_row(user_id, oid)
                if again is None:
                    return {"ok": False, "error": "not_found"}  # נמחק בין הקריאות
                if self._note_untouched(row, again):
                    break
                row = again
            else:
                return {
                    "ok": False,
                    "error": "conflict",
                    "hint": "the note is being edited right now — read it again",
                }

        self._backfill_file_names(int(user_id), [row])
        out: dict[str, Any] = {
            "ok": True,
            "note": _as_note_hashed(row, body=True, target_inside=False, color_hex=for_note_view),
            **_json_safe(note_target_ref(row)),
        }
        if with_version:
            out["version"] = version
        return out

    # -- שרשורי תגובות על פתקים -------------------------------------------------
    #
    # הכללים והפעולות יושבים ב-``note_threads`` (מודול שורש טהור, משותף עם הוובאפ);
    # כאן רק החיווט למסד ולתשובות של ה-MCP. **השער של הפתק אינו כאן** — הוא ב-
    # ``handlers._readable_note``, ורץ לפני כל קריאה למתודות האלה.

    def _threads_coll(self) -> Any:
        return self._raw_mongo()[note_threads.NOTE_THREADS_COLLECTION]

    @staticmethod
    def _as_author(author: Any) -> Any:
        """הכותב של תגובה, או מי שסגר שרשור (``resolved_by``), לתשובה — **השדות לפי הסוג**.

        סוכן — ``kind``, ``client`` ו-``working_on``, כמו שנשמרו: הם אומרים מי כתב ועל מה עבד.
        ``client: null`` של סוכן נשאר — הוא "סוכן ששמו לא ידוע" (PostHog לא מוגדר, או לקוח שאינו
        שולח את ``Mcp-Session-Id``; ``docs/mcp-server-state.rst``, "מי כתב"). משתמש — ``kind`` בלבד:
        ``client`` ו-``working_on`` שלו תמיד ``null`` (``note_threads.user_author``), ושדה שאינו
        רלוונטי לסוג הכותב נעדר. ההכרעה לפי ``kind`` ולא לפי הערך, כדי שה-``null`` של סוכן לא ייעלם.

        הערך מגיע מהמסד: מה שאינו מילון, או מילון עם ``kind`` שאינו מוכר, חוזר כמו שהוא.
        """
        if not isinstance(author, dict):
            return _json_safe(author)
        if author.get("kind") == note_threads.AUTHOR_USER:
            return {"kind": note_threads.AUTHOR_USER}
        return _json_safe(author)

    @classmethod
    def _as_thread_meta(cls, doc: dict[str, Any]) -> dict[str, Any]:
        """שורת שרשור **בלי התגובות**, בצורה שאפשר לשלוח (תאריכים ב-ISO עם אזור זמן).

        ``resolved_by`` עובר ב-:meth:`_as_author`. זו המטא-דאטה שממנה נבנית שורת השרשור בקריאה
        (``handlers._thread_row``) ותשובת הכתיבה (:meth:`_public_thread`); כל אחת בוחרת ממנה.
        """
        out: dict[str, Any] = {"id": str(doc.get("_id") or "")}
        for key in ("number", "status", "comment_count", "body_bytes", "last_author_kind",
                    "last_at", "created_at", "resolved_by", "resolved_at"):
            if key in doc:
                out[key] = cls._as_author(doc[key]) if key == "resolved_by" else _json_safe(doc[key])
        return out

    @classmethod
    def _as_comment(cls, comment: Any) -> dict[str, Any]:
        """תגובה כפי שהיא נשמרה — מזהה, כותב (:meth:`_as_author`), גוף ומועד. הגוף חוזר בדיוק
        כפי שנשמר.

        **תגובה שהמשתמש ערך נושאת ``edited_at``** — כך סוכן שפעל לפי הנוסח הקודם רואה שהוא
        השתנה. ושדה שאינו רלוונטי נעדר, כמו ב-:meth:`_as_author`: תגובה שלא נערכה — בלי
        ``edited_at``. **תגובה שסוכן סימן "עצר ומחכה לך"** נושאת ``blocks_on_user: true``
        (``note_threads.BLOCKS_ON_USER_FIELD``), ותגובה שלא סומנה — בלעדיו, באותו כלל. **"התגובה נמחקה"**
        (``note_threads.is_deleted_comment``) חוזרת כ-``id``, ``created_at`` ו-``deleted_at`` בלבד: הכותב והגוף נמחקו
        מהמסד. שתי הצורות נמדדות ב-``handlers._thread_cost_bounds``, ושדה חדש כאן חייב להיכנס גם לשם.
        """
        comment = comment if isinstance(comment, dict) else {}
        if note_threads.is_deleted_comment(comment):
            return {
                "id": _json_safe(comment.get("id")),
                "created_at": _json_safe(comment.get("created_at")),
                "deleted_at": _json_safe(comment.get("deleted_at")),
            }
        out = {
            "id": _json_safe(comment.get("id")),
            "author": cls._as_author(comment.get("author")),
            "body": _json_safe(comment.get("body")),
            "created_at": _json_safe(comment.get("created_at")),
        }
        if comment.get("edited_at") is not None:
            out["edited_at"] = _json_safe(comment.get("edited_at"))
        if comment.get(note_threads.BLOCKS_ON_USER_FIELD) is True:
            out[note_threads.BLOCKS_ON_USER_FIELD] = True
        return out

    def note_threads(self, user_id: int, *, note_id: str) -> list[dict[str, Any]] | None:
        """השרשורים של פתק, **בלי התגובות**, בסדר התצוגה — או ``None`` כשהמסד לא ענה.

        ממוספרים לפי יצירה (``note_threads.list_threads``) ומסודרים לתצוגה — הפתוחים קודם
        (``note_threads.display_order``). ``body_bytes`` נשאר בשורה: ממנו מתוכנן התקציב לפני
        שתגובה נקראת. ``None`` הוא "לא ידוע" ולא "אין שרשורים"; שגיאת מסד בלבד נתפסת —
        באג עולה הלאה.
        """
        try:
            rows = note_threads.list_threads(self._threads_coll(), user_id=int(user_id), note_id=note_id)
        except _PyMongoError:
            logger.warning("note threads: reading the threads of a note failed", exc_info=True)
            return None
        return [self._as_thread_meta(row) for row in note_threads.display_order(rows)]

    def note_thread_comments(
        self, user_id: int, *, note_id: str, thread_ids: list[str], tail: int | None
    ) -> dict[str, list[dict[str, Any]]] | None:
        """התגובות של השרשורים המבוקשים — כולן, או ``tail`` האחרונות (נחתך במסד)."""
        try:
            loaded = note_threads.load_comments(
                self._threads_coll(), user_id=int(user_id), note_id=note_id,
                thread_ids=thread_ids, tail=tail)
        except _PyMongoError:
            logger.warning("note threads: reading comments failed (%d threads)", len(thread_ids),
                           exc_info=True)
            return None
        return {tid: [self._as_comment(c) for c in comments] for tid, comments in loaded.items()}

    def _with_open_threads(self, user_id: int, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """מצמיד לכל שורה רזה את ``open_threads`` — **שאילתה אחת לכל הרשימה**.

        לא ``$lookup`` בתוך :func:`_lean_notes_pipeline`: ``note_threads.note_id`` הוא מחרוזת
        מול ``_id`` שהוא ``ObjectId``, צורת הצינור מעוגנת בטסט, ובעיקר — כשל של הספירה
        כאן משאיר את הרשימה עם ``open_threads: null`` ("לא ידוע"), במקום להפיל אותה כולה.
        אותו כלל של ``note_count`` ב-:meth:`list_boards`: ``None`` אינו אפס.
        """
        from bson import ObjectId  # lazy heavy import

        ids = [str(row["_id"]) for row in rows if isinstance(row.get("_id"), ObjectId)]
        try:
            counts: dict[str, int] | None = note_threads.open_thread_counts(
                self._threads_coll(), user_id=int(user_id), note_ids=ids)
        except _PyMongoError:
            logger.warning("note threads: counting open threads for a notes list failed (%d notes)",
                           len(ids), exc_info=True)
            counts = None
        for row in rows:
            row["open_threads"] = None if counts is None else counts.get(str(row.get("_id")), 0)
        return rows

    def comment_note(
        self,
        user_id: int,
        *,
        note_id: str,
        thread_id: str | None,
        author: dict[str, Any],
        body: str | None,
        resolve: bool,
        reopen: bool,
        target_ref: dict[str, Any],
        blocks_on_user: bool = False,
    ) -> dict[str, Any]:
        """הכתיבה של ``codekeeper_comment_note`` — **אחרי** שהשער של הפתק עבר (``handlers``).

        ``blocks_on_user`` — התגובה מסומנת "עצר ומחכה לך" (שרשור חדש או תשובה; ``handlers`` כבר סירב לצירוף עם סגירה,
        עם ``reopen=False`` ועם פתק בארכיון). הסימון חוזר ב-``comment.blocks_on_user`` **מהתגובה כפי שנשמרה**, ולא
        מהבקשה — אותו כלל של ``body_sha256``.

        הפעולה עצמה היא אחת מארבע הפעולות של ``note_threads`` (שרשור חדש, תשובה, סגירה),
        ותשובת הכלי נבנית ממה שהמסד החזיר אחריה — לא ממה שביקשו לכתוב: ``comment`` נושא
        את ``body_sha256`` של הגוף **השמור** (אותה הגדרה של ``content_sha256``), ו-``null``
        כשאי אפשר היה לקרוא אותו בחזרה.

        **התשובה אינה מהדהדת את מה שהסוכן שלח, או יודע בלי לשאול**: לא ``note_id`` ולא ``action``
        (שניהם נגזרים מהארגומנטים), לא ``kind`` של הכותב (תמיד ``agent``) ולא ``working_on`` שנשלח
        באותה קריאה, ולא את אותו זמן פעמיים (הזמן הוא ``comment.created_at``, ובסגירה
        ``thread.resolved_at``). מהכותב נשאר ``client`` בלבד — השדה היחיד שהסוכן לא
        שלח (הוא נקבע מהחיבור), וכשהוא ``null`` התגובה מוצגת בוובאפ "סוכן" — ב-``comment.author``,
        ובסגירה בלי תגובה ב-``thread.resolved_by``. מה השרשור מחזיר — :meth:`_public_thread`.

        **אירוע התראה נרשם רק אחרי כתיבה מוצלחת, ורק כשנכתבה תגובה של סוכן** — סגירה בלי
        סיכום אינה תגובה. כשל ברישום אינו מפיל את התגובה (:meth:`_insert_push_event`).
        """
        coll = self._threads_coll()
        common = {"user_id": int(user_id), "note_id": note_id, "author": author}
        if thread_id is None:
            result = note_threads.create_thread(coll, body=body, blocks_on_user=blocks_on_user, **common)
        elif resolve:
            result = note_threads.resolve_thread(coll, thread_id=thread_id, body=body, **common)
        else:
            result = note_threads.add_comment(coll, thread_id=thread_id, body=body, reopen=reopen,
                                              blocks_on_user=blocks_on_user, **common)
        if not result.get("ok"):
            return result

        stored = note_threads.stored_comment(result)
        comment_id = result.get("comment_id")
        if comment_id and author.get("kind") == note_threads.AUTHOR_AGENT:
            self._insert_push_event(note_threads.note_comment_push_event(
                user_id=int(user_id), note_id=note_id, thread_id=str(result["thread_id"]),
                comment_id=str(comment_id), author=author, target_ref=target_ref))

        thread = result.get("thread")
        out: dict[str, Any] = {
            "ok": True,
            "thread": (self._public_thread(thread, action=str(result.get("action")),
                                           comment_written=comment_id is not None)
                       if isinstance(thread, dict)
                       else {"id": str(result.get("thread_id"))}),
        }
        if comment_id is None:
            out["comment"] = None
        elif stored is None:
            out["comment"] = {"id": str(comment_id), "body_sha256": None}
        else:
            body_text = stored.get("body")
            out["comment"] = {
                "id": str(stored.get("id")),
                "author": self._own_author(stored.get("author")),
                "created_at": _json_safe(stored.get("created_at")),
                "body_sha256": _content_sha256(body_text) if isinstance(body_text, str) else None,
            }
            if stored.get(note_threads.BLOCKS_ON_USER_FIELD) is True:
                # מהתגובה כפי שנשמרה: כך הסוכן רואה שהסימון נקלט, ולא רק שביקש אותו.
                out["comment"][note_threads.BLOCKS_ON_USER_FIELD] = True
            if result.get("action") == "resolved":
                # משפט סיכום נכתב באותה פעולה של הסגירה ובאותו רגע (``note_threads.resolve_thread``),
                # והזמן של סגירה הוא ``thread.resolved_at`` — לא אותו זמן פעמיים.
                del out["comment"]["created_at"]
        return out

    @staticmethod
    def _own_author(author: Any) -> Any:
        """הכותב של מה שהקריאה הזו כתבה, לתשובת הכתיבה — ``client`` בלבד.

        ``kind`` הוא תמיד ``agent`` ו-``working_on`` הוא מה שהסוכן שלח באותה קריאה, ולכן שניהם הד.
        ``client`` נקבע מהחיבור ולא נשלח, וזו הדרך היחידה של הסוכן לדעת איך התגובה שלו מזוהה —
        ולכן הוא נשאר גם כשהוא ``null``. הערך מגיע מהמסד: מה שאינו מילון חוזר כמו שהוא.
        """
        if not isinstance(author, dict):
            return _json_safe(author)
        return {"client": _json_safe(author.get("client"))}

    @classmethod
    def _public_thread(cls, doc: dict[str, Any], *, action: str, comment_written: bool) -> dict[str, Any]:
        """מצב השרשור אחרי כתיבה, לתשובת הכלי — **רק מה שהסוכן אינו יודע**, ממה שהמסד החזיר.

        - ``id`` תמיד: בלעדיו אי אפשר להגיב בשרשור חדש.
        - **שרשור חדש** (``created``) — רק ``id``: הוא תמיד פתוח, עם תגובה אחת, והזמן שלו הוא הזמן
          של התגובה. ``number`` אינו כאן כלל: הוא אינו נשמר במסד אלא נגזר בקריאה, מסדר היצירה של
          כל השרשורים של הפתק (``note_threads._numbered``), ותשובת כתיבה רואה שרשור אחד.
        - **תשובה וסגירה** — ``status`` (האם השרשור נפתח מחדש או נשאר סגור) ו-``comment_count``
          (גבוה ממה שהסוכן קרא — מישהו הגיב בינתיים). ``last_author_kind`` ו-``last_at`` אינם
          חוזרים: אחרי תגובה הם הד שלה, ובסגירה בלי תגובה ``comment_count`` כבר אומר אם מישהו
          הגיב.
        - **שרשור שנשאר סגור** — ``resolved_at``, ומי סגר: בתשובה עם ``reopen=false`` זה מי שסגר
          קודם (:meth:`_as_author`); בסגירה שהקריאה הזו עשתה — ``client`` בלבד (:meth:`_own_author`),
          ורק כשלא נכתבה תגובה, כי אחרת ``comment.author`` כבר נושא אותו.
        """
        meta = cls._as_thread_meta(doc)
        out: dict[str, Any] = {"id": meta.get("id")}
        if action == "created":
            return out
        out["status"] = meta.get("status")
        out["comment_count"] = meta.get("comment_count")
        if meta.get("status") == note_threads.STATUS_RESOLVED:
            out["resolved_at"] = meta.get("resolved_at")
            if action != "resolved":
                out["resolved_by"] = meta.get("resolved_by")
            elif not comment_written:
                out["resolved_by"] = cls._own_author(doc.get("resolved_by"))
        return out

    # -- תזכורת לפתק -------------------------------------------------------------
    #
    # הכתיבה והביטול יושבים ב-``note_reminder_store`` (מודול שורש, משותף עם הוובאפ); כאן רק החיווט
    # למסד. **השער של הפתק אינו כאן** — הוא ב-``handlers._readable_note``, ורץ לפני כל קריאה למתודות
    # האלה, ו-``note_id`` שמגיע לכאן הוא המזהה הקנוני (``handlers._clean_note_id``).

    def _reminders_coll(self) -> Any:
        return self._raw_mongo()[note_reminder_store.NOTE_REMINDERS_COLLECTION]

    def set_note_reminder(
        self, user_id: int, *, note_id: str, remind_at: _dt.datetime, now: _dt.datetime
    ) -> dict[str, Any]:
        """הכתיבה של ``codekeeper_set_note_reminder`` — **אחרי** שהשער של הפתק עבר.

        מסמך הפתק נקרא כאן שוב, גולמי ולפי הבעלות (:meth:`_owned_note_row`), כי שדות הזהות של
        התזכורת (``file_id``, ``board_id``) נגזרים ממנו ב-``note_reminder_store`` — בדיוק כמו שהראוט
        של הוובאפ מעביר את המסמך ש-``_ensure_user_owns_note`` קרא. פתק שנמחק בין השער לקריאה הזו
        הוא ``not_found``; פתק שנמחק אחרי הכתיבה נתפס בבדיקה החוזרת שם, ושום תזכורת לא נשארת.

        כשל של המסד עולה כחריגה של ``note_reminder_store``, שההודעה שלה קבועה ובלי פרטי המסד — כמו
        כשל של כל כתיבת פתק אחרת כאן, שעולה מהכלי.
        """
        from bson import ObjectId  # lazy heavy import

        oid = ObjectId(note_id)
        row = self._owned_note_row(user_id, oid)
        if row is None:
            return {"ok": False, "error": "not_found"}
        return note_reminder_store.arm_note_reminder(
            self._reminders_coll(), self._notes_coll(),
            user_id=int(user_id), note=row, remind_at=remind_at, now=now,
        )

    def cancel_note_reminder(self, user_id: int, *, note_id: str) -> dict[str, Any]:
        """הביטול של ``codekeeper_cancel_note_reminder`` — **אחרי** שהשער של הפתק עבר.

        התחום הוא ה-``_id`` של הפתק (``ObjectId`` של המזהה הקנוני, ש-``str`` שלו הוא אותו מזהה) — אותו
        ``note_id`` שהקביעה שומרת. כשל של המסד עולה כמו שהוא.
        """
        from bson import ObjectId  # lazy heavy import

        return note_reminder_store.cancel_note_reminder(
            self._reminders_coll(), user_id=int(user_id), note_doc_id=ObjectId(note_id))

    def pending_note_threads(
        self, user_id: int, *, limit: int, include_repo_notes: bool, preview_chars: int
    ) -> dict[str, Any] | None:
        """הפתקים שמחכה עליהם תגובה לסוכן — לשורת הפריימר. ``None`` כשהמסד לא ענה.

        שרשור "ממתין" הוא פתוח, והתגובה האחרונה בו של המשתמש
        (``note_threads.pending_for_agent``). הפריטים הם **פתקים** ולא שרשורים — פתק עם שני
        שרשורים ממתינים מופיע פעם אחת — לפי השרשור הממתין החדש ביותר שלהם.

        **רק פתקים ש-``codekeeper_get_note`` היה מחזיר לקורא הזה:** פתק שנמחק (שרשור יתום)
        אינו נספר, ופתק ריפו נספר רק כש-``include_repo_notes`` — אותו שער של
        ``handlers.is_repo_note``. ``total`` הוא מספר הפתקים האלה במדויק, כדי ש"ועוד N"
        יהיה נכון; ``items`` הם ה-``limit`` הראשונים, כל אחד עם מה שהשורה צריכה: ``note_id``,
        ``title``, ``preview`` (תחילת הגוף, ``$substrCP`` במסד — הגוף עצמו אינו נשלף), ומיקום.

        כל השאילתות קטנות ונושאות היטלה: השרשורים הממתינים (``note_id`` ו-``last_at``),
        הפתקים שלהם (בלי גוף), ושמות הלוחות של הפריטים המוצגים.
        """
        from bson import ObjectId  # lazy heavy import
        from note_boards import board_names_by_id
        from sticky_notes_target import note_target_ref

        from .handlers import is_repo_note

        uid = int(user_id)
        try:
            order: list[str] = []
            for row in note_threads.pending_for_agent(self._threads_coll(), user_id=uid):
                nid = row.get("note_id")
                if note_threads.is_canonical_note_id(nid) and nid not in order:
                    order.append(nid)
            if not order:
                return {"total": 0, "items": []}
            found = self._notes_coll().aggregate([
                {"$match": {"_id": {"$in": [ObjectId(nid) for nid in order]}, "user_id": uid}},
                {"$project": {
                    # שדות הזיהוי של כל ארבעת היעדים — ``note_target_ref`` קורא מכאן
                    # איפה הפתק יושב, ובלי ``archived_at`` פתק בארכיון היה "unknown".
                    "title": 1, "file_name": 1, "file_id": 1, "board_id": 1,
                    "repo_name": 1, "repo_path": 1, "archived_at": 1,
                    "preview": {"$cond": [
                        {"$eq": [{"$type": "$content"}, "string"]},
                        {"$substrCP": ["$content", 0, int(preview_chars)]},
                        None,
                    ]},
                }},
            ])
            notes = {str(doc["_id"]): doc for doc in found}
        except _PyMongoError:
            logger.warning("primer: reading the notes that wait for an agent failed", exc_info=True)
            return None

        visible: list[dict[str, Any]] = []
        for nid in order:
            doc = notes.get(nid)
            if doc is None:
                continue  # שרשור יתום — הפתק נמחק
            ref = note_target_ref(doc)
            if is_repo_note(ref.get("target"), doc) and include_repo_notes is not True:
                continue
            visible.append({"note_id": nid, "doc": doc, "ref": ref})

        shown = visible[: max(int(limit), 0)]
        board_names: dict[str, str] = {}
        board_ids = [
            item["ref"].get("board_id") for item in shown
            if item["ref"].get("target") == "board" and item["ref"].get("board_id")
        ]
        if board_ids:
            # ``note_boards.board_names_by_id`` — אותה שליפה של כרטיס "פתקים אחרונים" בדשבורד.
            # מזהה פגום מדולג שם, והפריט שלו יוצג בלי שם לוח.
            try:
                board_names = board_names_by_id(self._boards_coll(), uid, board_ids)
            except _PyMongoError:
                # שם הלוח הוא קישוט של השורה; בלעדיו הפריט עדיין נושא את ה-note_id.
                logger.warning("primer: reading board names failed", exc_info=True)
        self._backfill_file_names(uid, [item["doc"] for item in shown])

        items = []
        for item in shown:
            doc, ref = item["doc"], item["ref"]
            items.append({
                "note_id": item["note_id"],
                "title": doc.get("title") if isinstance(doc.get("title"), str) else "",
                "preview": doc.get("preview") if isinstance(doc.get("preview"), str) else "",
                "target": ref.get("target"),
                "board_name": board_names.get(str(ref.get("board_id") or "")),
                "file_name": doc.get("file_name") if isinstance(doc.get("file_name"), str) else None,
                "repo_name": ref.get("repo_name"),
                "repo_path": ref.get("repo_path"),
            })
        return {"total": len(visible), "items": items}

    @staticmethod
    def _snapshot_worthy(content: Any) -> bool:
        """האם גוף כזה נכנס להיסטוריה — ההגדרה היחידה, לצילום ולמספור כאחד.

        גוף ריק (או שאינו מחרוזת) אינו מידע שאפשר לאבד, ולכן
        :meth:`_snapshot_note` אינו מצלם אותו. ומכאן, ובאותו מקום: גוף כזה
        גם **אינו נושא מספר** — מספר שההיסטוריה לעולם לא תיתן לו הוא
        הבטחה ריקה (נתפס בסקירה של #3456: הצילום דילג על גוף ריק בעוד
        המספור נתן לו ``1``, שני כללים לאותה שאלה).
        """
        return isinstance(content, str) and bool(content)

    @staticmethod
    def _newest_snapshot(
        coll: Any, user_id: int, note_id: str, *, fields: dict[str, int]
    ) -> dict[str, Any] | None:
        """הגרסה החדשה ביותר של פתק בהיסטוריה — השאילתה היחידה שקוראת אותה."""
        return coll.find_one(
            {"user_id": int(user_id), "note_id": str(note_id)},
            fields,
            sort=[("version", -1)],
        )

    @staticmethod
    def _number_after(newest: dict[str, Any] | None) -> int:
        """המספר שבא אחרי הגרסה החדשה ביותר: ``1`` כשאין היסטוריה."""
        return int((newest or {}).get("version") or 0) + 1

    def _version_of_body(self, user_id: int, note_id: str, body: Any) -> int | None:
        """המספר שבו ``get_note_version`` מחזיר **את הגוף הזה** — עכשיו או
        אחרי הדריסה הבאה.

        - גוף שאינו נכנס להיסטוריה (:meth:`_snapshot_worthy`) — ``None``:
          אין מספר שיחזיר אותו, ולא ממציאים אחד.
        - הגרסה החדשה ביותר כבר מחזיקה בדיוק את הגוף הזה — מספרה. זה החלון
          שבין הצילום לדריסה ב-:meth:`update_note` (הצילום נכתב **לפני**
          הדריסה, בכוונה), וגם צילום שנשאר אחרי כתיבה שנכשלה בספק; בשניהם
          הגוף כבר ניתן לקריאה במספר ההוא, ו"החדשה ביותר ועוד אחת" היה מספר
          של גוף אחר.
        - אחרת — המספר שהצילום הבא ייתן לו: :meth:`_number_after` על
          :meth:`_newest_snapshot`, אותם שני חלקים שבהם :meth:`_snapshot_note`
          בוחר מספר לצילום. חלקים משותפים, לא עותק של החשבון.

        ההשוואה היא של תוכן, וזה **אינו** ה-ABA של מסלול הכשל: השאלה כאן
        טקסטואלית מטבעה — "האם הטקסט הזה כבר שמור במספר הזה" — ולא "האם
        מישהו כתב". על "האם מישהו כתב" עונה :meth:`_note_untouched` סביב
        הקריאה הזו.
        """
        if not self._snapshot_worthy(body):
            return None
        newest = self._newest_snapshot(
            self._note_versions_coll(), user_id, note_id, fields={"version": 1, "content": 1}
        )
        if newest is not None and newest.get("content") == body:
            return int(newest.get("version") or 0)
        return self._number_after(newest)

    #: כמה גרסאות קודמות נשמרות לכל פתק.
    #:
    #: **מספר חדש שאין לו תקדים בריפו** — קבצים אינם חסומים בכלל. פתק הוא
    #: עד 20K תווים, ועד 1000 פתקים למשתמש; בלי תקרה, עריכה חוזרת של פתק
    #: אחד הייתה מייצרת צמיחה בלתי חסומה באוסף שנועד להיות רשת ביטחון.
    #: **ומכאן גם המגבלה שחייבת להיאמר:** אחרי 20 עריכות המקור נדחף
    #: החוצה, ולכן ``destructiveHint`` נשאר ``True``.
    NOTE_VERSION_RETENTION = 20

    def _ensure_versions_index(self, coll: Any) -> bool:
        """בונה ומאמת את האינדקס הייחודי של גרסאות הפתקים.

        ההחזרה היא **אימות בקריאה חוזרת**, לא ערך ההחזרה של הבנייה:
        ``create_index`` על אינדקס קיים בשם זהה מחזיר בשקט, ולכן רק
        ``index_information`` מעיד שהאילוץ באמת חי וייחודי.
        """
        coll.create_index(
            [("user_id", 1), ("note_id", 1), ("version", -1)],
            name="note_version_idx",
            unique=True,
        )
        spec = (coll.index_information() or {}).get("note_version_idx") or {}
        return bool(spec.get("unique"))

    def _note_versions_coll(self) -> Any:
        """אוסף גרסאות הפתקים, עם אכיפת אינדקס דרך מנוע ה-gate המשותף.

        **אוסף נפרד, ולא מערך מוטבע במסמך הפתק.** שלוש פונקציות הרשימה —
        ``list_notes``, ``list_board_notes`` ו-``list_repo_notes`` — עושות
        ``find(query)`` **בלי פרויקציה**, ולכן מערך היסטוריה מוטבע היה
        נגרר לתוך כל רשימת פתקים. זו הפרה של חוק ה-Smart Projection בשלושה
        מסלולים חמים בבת אחת, ובגודל שגדל עם כל עריכה.

        האינדקס הייחודי אינו קוסמטי: הוא מה שהופך מספר גרסה כפול משתי
        כתיבות מקבילות לשגיאה שנתפסת — ו-``_snapshot_note`` מתרגם אותה
        לניסיון חוזר עם המספר הבא. ולכן הבנייה עוברת דרך
        ``_ensure_enforced_index``, **לא** דרך דגל "ניסינו" חד-פעמי: דגל
        שנדלק לפני הניסיון הופך כשל רשת חולף אחד בעליית התהליך לתהליך
        שלם שכותב גרסאות בלי האילוץ שההבטחה נשענת עליו.
        """
        coll = self._raw_mongo()["sticky_note_versions"]
        self._ensure_enforced_index(coll, _EnforcedIndex.NOTE_VERSIONS, self._ensure_versions_index)
        return coll

    #: כמה פעמים לנסות שוב כששני צילומים מקבילים התנגשו על אותו מספר גרסה
    _SNAPSHOT_RETRIES = 3

    def _snapshot_note(
        self, user_id: int, note: dict[str, Any]
    ) -> tuple[bool, dict[str, Any] | None]:
        """שומר את התוכן הנוכחי של הפתק כגרסה קודמת.

        מחזיר ``(הצליח, ייחוס)``: הייחוס — ``{user_id, note_id, version}``
        — הוא מה שמאפשר לקורא **לפצות**: הצילום נכתב לפני הדריסה, ואם
        הדריסה אחריו לא קרתה (מחיקה מקבילה, קונפליקט, כשל כתיבה), גרסה
        שמתארת החלפה שלא התרחשה חייבת להימחק — אחרת ההיסטוריה מעידה על
        אירוע שלא היה, וכל ניסיון חוזר מוסיף כפילות.

        **ערך ההצלחה נבדק אצל הקורא, והוא אינו קישוט.** ``update_note``
        דורס במקום; אם הצילום נכשל ובכל זאת נדרוס, איבדנו את הפתק בשקט
        בדיוק כמו לפני התיקון — רק שהפעם הבטחנו למשתמש שיש רשת. לכן כשל
        כאן עוצר את העדכון.

        **התנגשות מספר גרסה אינה כשל.** שני צילומים מקבילים קוראים את
        אותו מקסימום ומנסים את אותו ``nxt``; האינדקס הייחודי דוחה את
        השני, וכאן זה מתורגם לקריאה חוזרת של המקסימום וניסיון עם המספר
        הבא — לא לדחיית העריכה כולה.

        **הצילום אינו גוזם.** הגיזום (:meth:`_prune_note_versions`) רץ ב-``update_note`` רק אחרי
        שהדריסה קרתה: גיזום כאן, לפני הכתיבה, היה מוחק את הגרסה הישנה ביותר גם כשהכתיבה אחריו
        נדחית והצילום הזה נמחק.
        """
        content = note.get("content")
        if not self._snapshot_worthy(content):
            # אין מה לצלם. זו הצלחה, לא כשל: פתק ריק אינו מידע שאפשר לאבד —
            # ומאותו כלל, ``_version_of_body`` אינו נותן לו מספר.
            return True, None
        coll = self._raw_mongo()["sticky_note_versions"]
        # **בלי אינדקס מאומת — אין צילום, ולכן אין עדכון.** כל ההבטחה
        # ("כפילות נתפסת ומתורגמת לניסיון חוזר") נשענת על האילוץ הייחודי;
        # צילום בלעדיו יכול לייצר שתי גרסאות עם אותו מספר, בשקט — היסטוריה
        # שקרית שמתחזה לרשת ביטחון. עצירה עד שה-gate מאשר (עם הניסיון
        # החוזר וההשהיה שלו) היא fail-closed, באותו היגיון שבו כשל צילום
        # עוצר את הדריסה. קריאות (רשימה/שליפה/גיזום) אינן חסומות — הן
        # אינן זקוקות לאילוץ.
        if not self._ensure_enforced_index(coll, _EnforcedIndex.NOTE_VERSIONS, self._ensure_versions_index):
            logger.error("note snapshot refused: unique version index unconfirmed")
            return False, None
        nid = str(note.get("_id"))
        for _attempt in range(self._SNAPSHOT_RETRIES):
            try:
                nxt = self._number_after(
                    self._newest_snapshot(coll, int(user_id), nid, fields={"version": 1})
                )
                coll.insert_one(
                    {
                        "user_id": int(user_id),
                        "note_id": nid,
                        "version": nxt,
                        "content": content,
                        # האורך נשמר בכתיבה כדי שרשימת הגרסאות לא תצטרך
                        # לקרוא את הגוף (עד ``MAX_NOTE_CHARS`` תווים) רק כדי
                        # למדוד אותו. **בתווים** — לא בבתים כמו ``content_bytes``
                        # של הרשימה הרזה; תיאור הכלי והתיעוד נוקבים ביחידה.
                        "length": len(content),
                        "saved_at": _dt.datetime.now(_dt.timezone.utc),
                        # **ממתין עד שהדריסה קרתה** (:attr:`_SNAPSHOT_PENDING`): ``update_note`` מוריד את
                        # הדגל רק אחרי כתיבה שהצליחה, והגיזום אינו סופר ואינו מוחק צילום ממתין.
                        self._SNAPSHOT_PENDING: True,
                    }
                )
            except _DuplicateKeyError:
                continue  # צילום מקביל תפס את המספר — ננסה עם הבא
            except Exception:
                logger.error("note snapshot failed for %s", nid, exc_info=True)
                return False, None
            return True, {"user_id": int(user_id), "note_id": nid, "version": nxt}
        logger.error("note snapshot for %s kept colliding on version numbers", nid)
        return False, None

    #: שדה הצילום שאומר "הדריסה שלי עוד לא אושרה". נכתב ``True`` ב-:meth:`_snapshot_note`, יורד ב-
    #: :meth:`_confirm_snapshot` אחרי דריסה שהצליחה, ומסנן את :meth:`_prune_note_versions`. **הוא כוונה ולא
    #: מצב** (``state-record-without-state-change``, ה-False positives): הוא יורד רק במסלול שבו הדריסה
    #: קרתה, ולכן הפער היחיד בינו לבין המצב הוא צילום שנשאר ממתין אחרי דריסה שקרתה — כלומר עודף
    #: היסטוריה, ולא מחיקה.
    _SNAPSHOT_PENDING = "pending"

    def _confirm_snapshot(self, ref: dict[str, Any]) -> None:
        """הדריסה שהצילום הזה נכתב לפניה **קרתה** — מוריד את :attr:`_SNAPSHOT_PENDING`. Best-effort.

        כשל משאיר את הצילום ממתין: הוא נשאר בהיסטוריה וקריא כמו כל גרסה, ורק הגיזום אינו סופר אותו
        ואינו מוחק אותו — עודף, ולא חוסר. לכן כשל כאן אינו משנה את תשובת הקורא, ונרשם בלוג.
        """
        try:
            self._note_versions_coll().update_one(dict(ref), {"$unset": {self._SNAPSHOT_PENDING: ""}})
        except _PyMongoError:
            logger.warning("note snapshot confirm failed; it stays out of pruning: %s", ref, exc_info=True)

    def _discard_snapshot(self, ref: dict[str, Any] | None) -> None:
        """מפצה על צילום שהדריסה אחריו לא קרתה. Best-effort.

        כשל כאן משאיר גרסה עודפת — עדות כוזבת קלה בהרבה מאובדן תוכן,
        ולכן אינו משנה את תשובת הקורא.
        """
        if not ref:
            return
        try:
            self._note_versions_coll().delete_one(dict(ref))
        except Exception:
            logger.warning("orphan snapshot cleanup failed: %s", ref, exc_info=True)

    def _prune_note_versions(self, user_id: int, note_id: str) -> None:
        """מוחק גרסאות מעבר ל-:data:`NOTE_VERSION_RETENTION` האחרונות.

        נקרא מ-:meth:`update_note` **אחרי** דריסה שקרתה, ולא מ-:meth:`_snapshot_note` — ההסבר שם.

        **רק צילומים שהדריסה שלהם אושרה נספרים, ורק הם נמחקים** (:attr:`_SNAPSHOT_PENDING`). צילום ממתין
        שייך לכתיבה שעוד באוויר — עדכון מקביל של אותו פתק — ואם היא תידחה הוא יימחק. אילו נספר, הגיזום
        של הכתיבה שהצליחה היה מוחק גרסה ישנה כדי לפנות לו מקום, ואחרי שהוא נמחק ההיסטוריה הייתה יורדת
        מתחת לתקרה. צילום שנשאר ממתין לתמיד — הכתיבה שלו נכשלה בלי הוכחה שלא קרתה (ה-``except`` הכללי
        שם), או שהאישור נכשל — אינו נגזם: היסטוריה ארוכה מהתקרה היא **עודף** מידע ולא חוסר. צילום מלפני
        דצמבר 2026 אינו נושא את השדה, ונחשב מאושר.

        כשל בגיזום אינו מפיל את העדכון, מאותה סיבה: התוצאה היא היסטוריה ארוכה מהתקרה. הכיוון ההפוך היה
        מצדיק עצירה.
        """
        try:
            coll = self._note_versions_coll()
            confirmed = {
                "user_id": int(user_id), "note_id": note_id, self._SNAPSHOT_PENDING: {"$ne": True},
            }
            keep = list(
                coll.find(confirmed, {"version": 1})
                .sort("version", -1)
                .limit(int(self.NOTE_VERSION_RETENTION))
            )
            if len(keep) < int(self.NOTE_VERSION_RETENTION):
                return
            floor = int(keep[-1].get("version") or 0)
            coll.delete_many({**confirmed, "version": {"$lt": floor}})
        except Exception:
            logger.warning("note version prune failed for %s", note_id, exc_info=True)

    def list_note_versions(self, user_id: int, *, note_id: str) -> dict[str, Any]:
        """מטא-דאטה של הגרסאות הקודמות — **בלי תוכן**, כמו ``list_versions``.

        אינו נשען על קיום הפתק: היסטוריה של פתק שנמחק עדיין שייכת
        למשתמש, והבעלות נשמרת במסמך הגרסה עצמו.
        """
        # ``length`` נשמר בזמן הצילום בדיוק בשביל השורה הזו: פרויקציה בלי
        # ``content``, כדי שרשימת מטא-דאטה לא תגרור עד 20 גופים מלאים.
        rows = list(
            self._note_versions_coll()
            .find(
                {"user_id": int(user_id), "note_id": str(note_id)},
                {"version": 1, "saved_at": 1, "length": 1},
            )
            .sort("version", -1)
            .limit(int(self.NOTE_VERSION_RETENTION))
        )
        return {
            "ok": True,
            "note_id": str(note_id),
            "count": len(rows),
            "versions": [
                {
                    "version": int(r.get("version") or 0),
                    "saved_at": _json_safe(r.get("saved_at")),
                    "length": int(r.get("length") or 0),
                }
                for r in rows
            ],
        }

    def get_note_version(self, user_id: int, *, note_id: str, version: int) -> dict[str, Any]:
        """תוכן של גרסה קודמת אחת — המקבילה ל-``get_file(version=)``."""
        row = self._note_versions_coll().find_one(
            {"user_id": int(user_id), "note_id": str(note_id), "version": int(version)}
        )
        if not row:
            return {"ok": False, "error": "version_not_found"}
        return {
            "ok": True,
            "note_id": str(note_id),
            "version": int(row.get("version") or 0),
            "saved_at": _json_safe(row.get("saved_at")),
            "content": str(row.get("content") or ""),
        }

    def list_repo_note_paths(self, user_id: int, *, repo_name: str) -> dict[str, Any]:
        """הנתיבים בריפו שיש עליהם פתקים, עם ספירה — מפת גילוי.

        בלי זה ``list_repo_notes`` דורש לדעת את הנתיב המדויק מראש, כלומר
        צריך לדעת איפה הפתק כדי למצוא אותו.
        """
        from sticky_notes_target import repo_note_paths_pipeline

        rows = list(self._notes_coll().aggregate(repo_note_paths_pipeline(int(user_id), repo_name)))
        paths = [
            {"repo_path": str(r.get("_id") or ""), "note_count": int(r.get("count") or 0)}
            for r in rows
            if r.get("_id")
        ]
        return {
            "ok": True,
            "repo_name": str(repo_name or ""),
            "count": len(paths),
            "paths": paths,
        }

    def add_to_collection(
        self,
        user_id: int,
        *,
        collection_id: str,
        file_name: str,
        folder: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """משייך קובץ קיים לאוסף קיים.

        **שלושה שערים, ושלושתם נדרשים בגלל אותו כשל.**
        ``CollectionsManager.add_items`` אינה מאמתת שהאוסף קיים או שייך
        לקורא: היא כותבת את הפריט עם ה-``collection_id`` שקיבלה, ורק עדכון
        המונים בסוף תחום לבעלות — ונכשל בשקט. כלומר היא מחזירה
        ``{"ok": True, "added": 1}`` על אוסף שאינו קיים, ומשאירה פריט יתום.
        זהו בדיוק K11: ערך חזרה חיובי על כשל, שמסתיים בהודעת ✅.

        לכן: בעלות **לפני**, קיום הקובץ **לפני**, וספירת מה שנכתב **אחרי**.
        """
        cm = self._collections()
        owned = cm.get_collection(int(user_id), str(collection_id))
        if not isinstance(owned, dict) or not owned.get("ok"):
            return {"ok": False, "error": "collection_not_found"}

        name = str(file_name or "").strip()
        doc = _latest_fresh(self._require_dbm(), int(user_id), name)
        if not doc:
            return {"ok": False, "error": "file_not_found"}

        item: dict[str, Any] = {"file_name": name, "source": "regular"}
        if folder is not None:
            item["folder"] = folder
        if note is not None:
            item["note"] = note
        res = cm.add_items(int(user_id), str(collection_id), [item])
        if not isinstance(res, dict) or not res.get("ok"):
            # ``res`` שאינו dict (True, מחרוזת) הוא כשל חוזה — אין ממנו
            # ``error`` לחלץ, וניסיון ``.get`` עליו היה מפיל את הכלי.
            err = res.get("error") if isinstance(res, dict) else None
            return {"ok": False, "error": str(err or "add_failed")}
        added = int(res.get("added") or 0)
        updated = int(res.get("updated") or 0)
        if added == 0 and updated == 0:
            # ``add_items`` מדלגת בשקט על פריט בעייתי ועדיין מחזירה ok.
            return {"ok": False, "error": "not_added"}
        return {
            "ok": True,
            "collection_id": str(collection_id),
            "file_name": name,
            "added": added,
            "updated": updated,
        }

    def search_notes(
        self,
        user_id: int,
        *,
        query: str,
        limit: int,
        is_admin: bool,
        search_content: bool = False,
        content_query: str | None = None,
        include_archived: bool = False,
    ) -> dict[str, Any]:
        """חיפוש פתקים חוצה את היעדים — שם, ואופציונלית גם גוף ותגובות; הארכיון רק בבקשה.

        ``query`` הוא מחט **השם** (קנונית) ו-``content_query`` מחט
        **התוכן** (משמרת רווחים ושורות) — שתי מחטים כי שני היעדים נשמרו
        אחרת; ההסבר המלא ב-:func:`sticky_notes_target.note_search_filter`.

        **הפרויקציה נושאת משקל ואינה קוסמטיקה:** היא אוכפת "בלי תוכן"
        בגבול המסד ולא בסמך הסריאלייזר, ובכך גם מנתקת את עלות ההעברה
        מגודל גוף הפתק (עד 20K תווים למסמך) וגם מקטינה את קלט המיון.

        **התקרה נאכפת עם שורת סנטינל** — ``limit(want + 1)`` — כדי
        שה-``truncated`` יהיה עובדה ולא ניחוש: שורה נוספת שחזרה היא ראיה
        שיש עוד, ולא הערכה מתוך ספירה שווה לתקרה.

        ``searched_archive`` בתשובה אומר אם פתקי הארכיון נכללו — כמו
        ``searched_content`` לגוף — כדי שקורא שקיבל רשימה בלי פתק שהוא מכיר
        ידע שהארכיון לא נבדק, ולא יסיק שהפתק אינו קיים.

        **``limit`` בתשובה הוא ``want``** — המספר שהשאילתה רצה איתו, ולא מה
        שהלקוח שלח: ה-handler הצמיד אותו לפני כן (``handlers.search_notes``),
        ובלי ההד סוכן ששלח יותר מ-``MAX_NOTE_SEARCH_RESULTS`` וקיבל את התקרה עם
        ``truncated`` לא יודע שבקשתו הוצמדה, ומנסה שוב עם מספר גדול יותר. השדה מופיע בכל תשובה מוצלחת, ולא רק כשהערך
        הוצמד, כדי שגם מי שלא שלח ``limit`` יראה את ברירת המחדל.

        **התגובות בשרשורים הולכות יחד עם הגוף** (הכרעת המשתמש): רק עם
        ``search_content`` — חיפוש השם לבדו אינו נוגע בהן — ובאותה מחט של הגוף
        (``content_query``, ובלעדיה מחט השם, כמו בפילטר). החיפוש בהן
        (``note_threads.search_comments``) רץ **לפני** שאילתת הפתקים, והמזהים שנמצאו
        נכנסים לפילטר כענף נוסף — ולכן התקרה וה-``truncated`` נספרים על פתקים, ושרשור
        יתום, פתק בארכיון וכמה תגובות באותו פתק אינם תופסים מקום.

        **ההרשאה של פתק ריפו חלה על הפגיעות בתגובות, לפני השאילתה עם התקרה**
        (:meth:`_readable_thread_hits`): עד היום פגיעה הייתה הפניה בלי תוכן, וקטע
        מתגובה הוא תוכן. ``is_admin`` הוא **חובה ובלי ברירת מחדל** (K12 §3), כמו
        בשער של ``codekeeper_get_note``.

        **כשל של המסד בחיפוש בתגובות אינו מפיל את החיפוש** (הכרעת המשתמש): הפתקים
        חוזרים לפי השם והגוף, ו-``searched_threads: false`` — לצד ``searched_content:
        true`` — אומר שהתגובות לא נבדקו, כדי שסוכן שלא מצא פתק לא יסיק שהוא אינו קיים.
        רק ``PyMongoError``, והכשל נרשם בלוג; באג אחר עולה (R10).
        """
        from sticky_notes_target import note_search_filter

        uid = int(user_id)
        want = int(limit)
        thread_hits: dict[str, dict[str, Any]] = {}
        searched_threads = False
        if search_content:
            needle = content_query if content_query is not None else query
            try:
                found = note_threads.search_comments(self._threads_coll(), user_id=uid, needle=str(needle or ""))
                thread_hits = self._readable_thread_hits(uid, found, is_admin=is_admin)
                searched_threads = True
            except _PyMongoError:
                logger.warning("search_notes: searching the thread comments failed", exc_info=True)
                thread_hits = {}
        projection = {key: 1 for key in _NOTE_REF_FIELDS}
        rows = list(
            self._notes_coll()
            .find(
                note_search_filter(
                    uid,
                    query,
                    search_content=bool(search_content),
                    content_needle=content_query,
                    include_archived=include_archived is True,
                    comment_note_ids=list(thread_hits),
                ),
                projection,
            )
            .sort("updated_at", -1)
            .limit(want + 1)
        )
        truncated = len(rows) > want
        if truncated:
            rows = rows[:want]
        self._backfill_file_names(uid, rows)
        out: dict[str, Any] = {
            "ok": True,
            "query": str(query or ""),
            "searched_content": bool(search_content),
            "searched_threads": searched_threads,
            "searched_archive": include_archived is True,
            "limit": want,
            "count": len(rows),
            "truncated": truncated,
            "notes": [_as_note_ref(r, thread_hits.get(str(r.get("_id")))) for r in rows],
        }
        if content_query is not None:
            out["content_query"] = str(content_query)
        return out

    def _readable_thread_hits(
        self, user_id: int, hits: dict[str, dict[str, Any]], *, is_admin: bool
    ) -> dict[str, dict[str, Any]]:
        """הפגיעות בתגובות על פתקים ש-``codekeeper_get_note`` היה מחזיר לקורא — ורק הן.

        **השער של פתק בודד, על רשימה** — התקדים הוא :meth:`pending_note_threads`. הבעלות כבר
        במסנן (``search_comments`` תחום ל-``user_id``, וגם שאילתת הפתקים), ולכן מה שנשאר הוא פתק
        ריפו (``handlers.is_repo_note``, ההגדרה היחידה), שפתוח לאדמין בלבד. רק ``True`` ממש פותח.

        **לפני שאילתת הפתקים ולא אחריה:** פגיעה שיורדת כאן אינה נכנסת לענף של המזהים, ולכן היא
        אינה תופסת מקום בתקרה, ו-``truncated`` נשאר עובדה. סינון אחרי השאילתה היה מחזיר פחות
        תוצאות ממה שיש, או ``truncated`` שמשקר. ופתק ריפו שנמצא גם בגוף נשאר בתוצאה כמו היום —
        כהפניה — רק בלי ``thread_match``.

        הקריאה קטנה: לפי ``_id`` של הפתקים שנמצאו בתגובות, עם שדות היעד בלבד
        (``TARGET_FIELDS`` — יעד שיתווסף נקרא מאליו). פתק שאינו נמצא (שרשור יתום) יורד גם הוא.
        כשל של המסד עולה לקורא.
        """
        if not hits:
            return {}
        if is_admin is True:
            return dict(hits)
        from bson import ObjectId  # lazy heavy import
        from sticky_notes_target import TARGET_FIELDS, note_target_ref

        from .handlers import is_repo_note

        found = self._notes_coll().find(
            {"_id": {"$in": [ObjectId(nid) for nid in hits]}, "user_id": int(user_id)},
            {name: 1 for names in TARGET_FIELDS.values() for name in names},
        )
        readable: dict[str, dict[str, Any]] = {}
        for doc in found:
            nid = str(doc.get("_id"))
            if nid in hits and not is_repo_note(note_target_ref(doc).get("target"), doc):
                readable[nid] = hits[nid]
        return readable

    def _backfill_file_names(self, user_id: int, rows: list[dict[str, Any]]) -> None:
        """משלים ``file_name`` לפגיעות חיפוש שנשמרו לפני שהשדה היה קיים.

        **בלי זה האינווריאנטה של תוצאת החיפוש שקרית.** ההבטחה היא ששדות
        הזיהוי של פגיעה הם בדיוק הארגומנטים של כלי הרשימה המתאים, אבל
        ``codekeeper_list_notes`` מקבל ``file_name`` בלבד — ופתק legacy
        נושא ``file_id`` בלבד. פגיעה כזו הייתה מבוי סתום: הסוכן רואה שהפתק
        קיים ואין לו דרך לקרוא אותו.

        **שאילתה אחת ל-``$in``, ורק כשיש חסרים.** לא לולאה פר-פגיעה: N+1
        על מסלול חיפוש הוא בדיוק מה שחוק ה-Smart Projection נועד למנוע.

        כשל שליפה אינו מפיל את החיפוש — הפגיעה פשוט נשארת עם ``file_id``
        בלבד, כפי שהייתה בלעדי המילוי.
        """
        # **רשימה לכל מזהה, לא שורה אחת.** כמה פתקים על אותו קובץ הם המקרה
        # הרגיל, לא הקצה; מילון ``{file_id: row}`` היה שומר רק את האחרון
        # ומשאיר את כל השאר בלי נתיב ניווט — כלומר בדיוק המבוי הסתום
        # שהמילוי הזה נועד לסגור, רק בשקט יותר.
        missing: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            if isinstance(r, dict) and r.get("file_id") and not r.get("file_name"):
                missing.setdefault(str(r["file_id"]), []).append(r)
        if not missing:
            return
        try:
            from bson import ObjectId  # lazy heavy import

            oids = []
            for raw in missing:
                try:
                    oids.append(ObjectId(raw))
                except Exception:
                    continue  # מזהה פגום — פגיעה אחת פחות, לא חיפוש שנפל
            if not oids:
                return
            found = self._raw_mongo()["code_snippets"].find(
                {"_id": {"$in": oids}, "user_id": int(user_id)}, {"file_name": 1}
            )
            for doc in found:
                name = doc.get("file_name")
                if not name:
                    continue
                for row in missing.get(str(doc.get("_id")), ()):
                    row["file_name"] = name
        except Exception:
            logger.warning("file name backfill for search hits failed", exc_info=True)

    @staticmethod
    def _archived_since_read(read_back: Any, oid: Any, user_id: int) -> bool:
        """אחרי כתיבה מותנית שלא תפסה: האם הפתק קיים ובארכיון (``archived_at`` שאינו ``None`` — ההגדרה של
        ``active_notes_filter``). קריאה שנכשלה עולה הלאה, כמו כל כשל מסד בכתיבה עצמה: "לא ידוע" אינו "לא בארכיון".

        ``read_back`` — האוסף מ-:meth:`_primary_reader`, שנקשר **לפני** הכתיבה: משני שמפגר עוד לא ראה את ההעברה לארכיון,
        והסירוב היה יוצא ``not_found`` במקום ``note_archived``."""
        row = read_back.find_one({"_id": oid, "user_id": int(user_id)}, {"archived_at": 1})
        return row is not None and row.get("archived_at") is not None

    def update_note(
        self,
        user_id: int,
        *,
        note_id: str,
        fields: dict[str, Any],
        expected_content: str | None = None,
        for_note_view: bool = False,
        decided_without_you: bool = False,
    ) -> dict[str, Any]:
        """Partial in-place update by ObjectId, ownership enforced in the filter.

        ``expected_content`` הוא שער אופטימי למסלולי read-modify-write:
        כשהוא נתון, הדריסה מותנית בכך שהגוף במסד עדיין שווה למה שהקורא
        קרא. בלעדיו שתי עריכות ``str_replace`` חופפות קוראות את אותו גוף,
        כל אחת מחשבת החלפה משלה, והאחרונה דורסת את הראשונה — שתיהן
        מדווחות הצלחה ועריכה אחת נעלמת. עם השער, המפסידה מקבלת
        ``conflict`` מפורש במקום ניצחון שקרי. ``update_note`` הכללי
        (עדכון-שדות, לא read-modify-write) אינו משתמש בו בכוונה.

        **התשובה מתארת את מה שנשמר** (:func:`_note_write_answer`): ``note`` נבנה
        מהמסמך שהכתיבה עצמה החזירה, עם ``note.content_sha256`` ובלי הגוף. וכשהעדכון כתב
        גוף, גם ``stored_as_sent`` — השוואה בין הגוף ששמור לבין
        ``fields["content"]``. השדות שב-``fields`` הם מה שהקריאה כתבה, ולכן מצב ממשק שנשלח
        (``is_minimized``) חוזר, וגם השם — ``null`` כשנמחק (:data:`_NOTE_FIELDS`). ``for_note_view`` —
        :func:`_note_write_answer`.

        **``updated_at`` זז רק כשהגוף או השם משתנים** (``sticky_notes_target.drop_unchanged_edits``):
        גוף או שם ששווים למה ששמור יוצאים מהעדכון, ושינוי צבע, שורה או מזעור אינו עריכה. כשלא נשאר
        מה לכתוב — אין כתיבה, והתשובה בנויה מהפתק כמו שנקרא.

        **השם** (``fields["title"]``) מגיע כבר אחרי ``normalize_note_title`` (``handlers.update_note``).
        מחרוזת ריקה מוחקת אותו ב-``$unset`` ולא נשמרת כ-``""``, מאותה סיבה כמו ביצירה ובוובאפ (ההסבר
        ב-``normalize_note_title``), בכל סוג פתק — גם בארכיון. שם חדש על פתק לוח או ריפו כפוף לאינדקס
        הייחודי של אותו יעד, ושם תפוס נענה ``duplicate_title`` **בלי שום כתיבה**: לא השם, לא שאר
        השדות, ולא גרסה בהיסטוריה (:meth:`_title_taken_by_code`, ושורת ה-``except`` של הכתיבה).

        **``decided_without_you`` מדליק את החותמת "הוחלט בלעדיך"** (``sticky_notes_target.decision_stamp_lit``),
        באותה כתיבה של שאר השדות — גם כשהיא כל מה שנשלח. זו אינה עריכה: ``updated_at`` לא זז בגללה ואין צילום.
        **על פתק בארכיון — ``note_archived``, ושום דבר מהקריאה לא נכתב**, גם לא גוף שנשלח איתה: הארכיון אינו מקום
        להחלטות למימוש. הבדיקה כפולה, כמו בכל כתיבה מותנית כאן: לפני הצילום, מול הפתק שנקרא; ובכתיבה עצמה, שהמסנן
        שלה דורש פתק פעיל (``active_notes_filter``) — העברה לארכיון שנחתה בין השתיים מחטיאה את הכתיבה, והפתק נקרא
        שוב כדי לומר למה.
        """
        from bson import ObjectId  # lazy heavy import
        from pymongo import ReturnDocument
        from sticky_notes_target import (
            NoteTitleTypeError,
            StampWrite,
            active_notes_filter,
            decision_stamp_lit,
            drop_unchanged_edits,
            title_update_fields,
        )

        try:
            oid = ObjectId(str(note_id))
        except Exception:
            return {"ok": False, "error": "invalid_note_id"}

        coll = self._notes_coll()
        note = coll.find_one({"_id": oid, "user_id": int(user_id)})
        if not note:
            return {"ok": False, "error": "not_found"}

        # **``expected_content`` מושווה לגוף כמו שהוא שמור, ומסנן הכתיבה נושא
        # את אותו ערך.** הקורא קיבל את הגוף בדיוק כך, כי ``_as_note`` אינו
        # מפענח אותו. עד אוקטובר 2026 ההשוואה קיבלה גם את הגרסה אחרי
        # ``html.unescape``, כי זה מה ש-``_as_note`` החזיר אז. המסנן נושא את
        # הערך שנשלף הרגע, וזה מה שסוגר את חלון המרוץ שבין הקריאה לכתיבה.
        raw_stored = note.get("content")
        if expected_content is not None and expected_content != raw_stored:
            # הפתק כבר השתנה מאז שהקורא קרא אותו — עוד לפני שצילמנו.
            return {"ok": False, "error": "conflict"}
        # **הדלקה על פתק בארכיון — לפני הצילום ולפני כל כתיבה.** ``archived_at`` שאינו ``None`` הוא ההגדרה של
        # ``active_notes_filter`` על מסמך שבידינו (חסר או ``null`` = פעיל) — אותו תנאי שמסנן הכתיבה נושא למטה.
        if decided_without_you and note.get("archived_at") is not None:
            return _stamp_on_archived_note()

        # **הצילום לפני הדריסה, וכשל בו עוצר אותה.** זו הנקודה שאכלה פתק
        # בפועל: העדכון מחליף את התוכן כולו, ועד היום לא היה ממה לשחזר.
        # אם הצילום נכשל ובכל זאת נדרוס — איבדנו את הפתק בשקט, רק שהפעם
        # אחרי שהבטחנו רשת ביטחון. כל כלי שעובר כאן יורש את ההגנה.
        #
        # **ורק כשהתוכן באמת משתנה.** צילום על עדכון-זהה אינו רשת אלא
        # רעש: הוא מכפיל את אותו גוף בהיסטוריה, וכשהתקרה מלאה — דוחף
        # החוצה גרסה ישנה שעוד אפשר היה לשחזר, בתמורה לעותק של מה שכבר
        # יש. שינוי צבע/שורה בלבד ממילא אינו נוגע בגוף.
        snap_ref: dict[str, Any] | None = None
        # **השם עובר ב-``title_update_fields``** — הנירמול של היצירה, ושם ריק ל-``$unset`` ולא ``""`` —
        # אותה פונקציה של ``update_note`` ו-``batch`` בוובאפ. ``drop_unchanged_edits`` מוציא אחר כך
        # מחיקה של שם שאינו שמור, וסופר מחיקה כעריכה רק כשהיה שם למחוק.
        # שם שאינו מחרוזת נדחה ב-``invalid_title`` — לפני הצילום ולפני כל כתיבה, ולכן אף שדה אחר מאותה
        # קריאה לא נכתב (ההסבר ב-``title_update_fields``). דרך הכלי pydantic דוחה אותו עוד קודם.
        set_fields = {k: v for k, v in fields.items() if k != "title"}
        unset_fields: dict[str, Any] = {}
        if "title" in fields:
            try:
                title_set, title_unset = title_update_fields(fields["title"])
            except NoteTitleTypeError:
                return {"ok": False, "error": "invalid_title"}
            set_fields.update(title_set)
            unset_fields.update(title_unset)
        # ``drop_unchanged_edits`` — אותו כלל של הוובאפ: שדה עריכה ששווה למה ששמור יוצא מהעדכון
        # (ולא נכתב בחזרה על כתיבה מקבילה), ו-``updated_at`` זז רק כשהתוכן או השם באמת משתנים.
        # שינוי צבע, שורה או מזעור אינו עריכה (``sticky_notes_target.NOTE_EDIT_FIELDS``).
        edit = drop_unchanged_edits(note, set_fields, unset_fields)
        # **שם תפוס נבדק לפני הצילום**, כי אחרי הצילום כבר יש מה לפצות עליו. רק כשהשם באמת משתנה
        # (שם ששווה למה ששמור כבר יצא מ-``set_fields``), ורק כשהאינדקס של היעד לא אומת — במצב
        # התקין זו קריאה מהדגל, בלי שאילתה, והמסד הוא שדוחה (ה-``except`` של הכתיבה).
        if "title" in edit.set_fields and self._title_taken_by_code(
            coll, int(user_id), note, edit.set_fields["title"], exclude_id=oid
        ):
            return {"ok": False, "error": "duplicate_title"}
        content_changes = "content" in edit.edited
        if content_changes:
            ok, snap_ref = self._snapshot_note(int(user_id), note)
            if not ok:
                return {"ok": False, "error": "snapshot_failed"}

        updates = dict(edit.set_fields)
        # backfill לפתק legacy בלי scope_id — רק במסלול הכתיבה (list נשאר קריאה טהורה)
        if not note.get("scope_id"):
            fname = note.get("file_name")
            if not fname and note.get("file_id"):
                try:
                    ref = self._raw_mongo()["code_snippets"].find_one(
                        {"_id": ObjectId(str(note["file_id"])), "user_id": int(user_id)},
                        {"file_name": 1},
                    )
                    fname = (ref or {}).get("file_name")
                except Exception:
                    fname = None
            if fname:
                from sticky_notes_scope import make_scope_id

                sid = make_scope_id(int(user_id), str(fname))
                if sid:
                    updates["scope_id"] = sid
                    updates["file_name"] = str(fname)

        if edit.edited:
            updates["updated_at"] = _dt.datetime.now(_dt.timezone.utc)
        # **החותמת — מצב ולא עריכה**: לא נספרת ב-``edit.edited``, ולכן אינה מזיזה את ``updated_at`` ואינה מצלמת.
        # השדות שלה נכתבים רק מהפונקציה של השכבה הטהורה, שמחזירה את שניהם יחד (``DECISION_STAMP_FIELDS``).
        stamp = decision_stamp_lit(_dt.datetime.now(_dt.timezone.utc)) if decided_without_you else StampWrite({}, {})
        updates.update(stamp.set_fields)
        if not updates and not edit.unset_fields:
            # שום דבר לא משתנה — למשל אותו תוכן שנשלח שוב. אין כתיבה (וגם אין צילום: התוכן לא
            # משתנה), והתשובה מתארת את הפתק כמו שנקרא לפני רגע — אותו מסמך שההחלטה נשענה עליו.
            return _note_write_answer(
                note,
                intended=fields["content"] if "content" in fields else None,
                op="update_note",
                sent=fields,
                for_note_view=for_note_view,
            )
        # **אסימון כתיבה ייחודי, ולא חותמת זמן.** ``updated_at`` נראה כמו
        # אסימון פעולה אבל אינו כזה: מונגו קוטם ל-מילישניות — נמדד, שתי
        # כתיבות במרחק 3 מיקרו-שניות חוזרות **זהות** — ולכן שתי עריכות
        # באותה מילישנייה נושאות את אותה חותמת. ``write_id`` נכתב פעם
        # אחת לקריאה הזו ולעולם אינו חוזר על עצמו; רק הוא מבדיל בוודאות
        # בין "הכתיבה שלנו נגעה במסמך" לבין "אף אחד לא נגע".
        #
        # נכתב רק כשיש צילום להגן עליו — זה המסלול היחיד שקורא אותו.
        our_write_id = _uuid.uuid4().hex if snap_ref is not None else None
        if our_write_id is not None:
            updates["write_id"] = our_write_id
        write_filter: dict[str, Any] = {"_id": oid, "user_id": int(user_id)}
        if expected_content is not None:
            write_filter["content"] = raw_stored
        read_back = None
        if decided_without_you:
            # רק על פתק פעיל — ההגדרה האחת של "לא בארכיון" (ההסבר ב-docstring). והאוסף לקריאה שמסווגת כתיבה שלא תפסה
            # (``_archived_since_read``) נקשר כאן, לפני הכתיבה.
            write_filter.update(active_notes_filter(int(user_id)))
            read_back = self._primary_reader(coll)
        # **התשובה נבנית מהמסמך שהכתיבה עצמה מחזירה, ולא מקריאה אחריה.**
        # ``find_one_and_update`` עם ``ReturnDocument.AFTER`` מחזיר, באותה פעולה
        # אטומית, את המסמך כפי שהכתיבה הזו השאירה אותו, ו-``None`` כשהמסנן לא
        # התאים לאף מסמך. הפקודה רצה תמיד מול ה-primary (pymongo 4.15.3,
        # ``synchronous/collection.py``, ``_find_and_modify``). קריאה נפרדת אחרי
        # הכתיבה הייתה יכולה לתפוס כתיבה מקבילה של הוובאפ לאותו פתק, ולדווח
        # עליה כאילו זה מה שהכלי שמר.
        #
        # ``$set`` רק כשיש בו משהו: מחיקת שם בלבד על פתק שאין לו שם היא ``$unset`` לבד (``updated_at``
        # לא זז, כי לא היה מה למחוק — ``drop_unchanged_edits``).
        ops: dict[str, Any] = {}
        if updates:
            ops["$set"] = updates
        unset_ops = {**edit.unset_fields, **stamp.unset_fields}
        if unset_ops:
            ops["$unset"] = unset_ops
        try:
            stored = coll.find_one_and_update(write_filter, ops, return_document=ReturnDocument.AFTER)
        except Exception as exc:
            # **שם תפוס — תשובה של השרת, ולא חיבור שנפל.** האינדקס הייחודי דחה את הכתיבה כולה (pymongo
            # 4.15.3 מתרגם קוד 11000 ל-``DuplicateKeyError`` גם ב-findAndModify — ``_check_command_response``
            # ב-``pymongo/helpers_shared.py``), ולכן שום שדה לא נכתב, והצילום מתאר דריסה שלא קרתה: הוא
            # נמחק בלי קריאה חוזרת, כמו בענף ``stored is None`` שמתחת. **גם ניסיון חוזר של הדרייבר אינו
            # משנה את זה:** אילו הניסיון הראשון היה נכתב, הפתק הזה היה מחזיק את השם, ואף פתק אחר לא היה
            # יכול לתפוס אותו לפני הניסיון השני — כלומר הדחייה אומרת שהשם תפוס על ידי פתק אחר, ושהכתיבה
            # שלנו לא קרתה. נתפס לפי הטיפוס, ורק כשהכתיבה הזו קבעה שם — האינדקסים הייחודיים היחידים על
            # ``sticky_notes`` הם אינדקסי השם, אבל ``DuplicateKeyError`` בכתיבה שלא נגעה בשם אינו "שם
            # תפוס", והוא ממשיך במסלול הכללי.
            if isinstance(exc, _DuplicateKeyError) and "title" in updates:
                self._discard_snapshot(snap_ref)
                return {"ok": False, "error": "duplicate_title"}
            # **חריגה אינה ראיה שהכתיבה לא קרתה.** כשל רשת יכול ליפול אחרי
            # שהשרת כבר כתב — ומחיקת הצילום אז משאירה תוכן חדש בלי גרסה
            # לשחזור, בדיוק האובדן שהמנגנון קיים למנוע. מוחקים רק כשקריאה
            # חוזרת **מוכיחה** ששום כתיבה לא נגעה במסמך; בכל ספק — הצילום
            # נשאר, כי גרסה עודפת קלה מאובדן.
            #
            # **שוויון-תוכן לבדו אינו הוכחה — ABA.** אם הכתיבה שלנו כן
            # קרתה וכותב מקביל החזיר את הגוף ל-``raw_stored``, קריאת התוכן
            # לבדה הייתה "מוכיחה" שדבר לא קרה.
            #
            # **וגם חותמת הזמן אינה מספיקה,** כי היא אינה ייחודית: מונגו
            # קוטם ל-מילישניות, ולכן שחזור מקביל באותה מילישנייה מחזיר
            # גם את התוכן וגם את החותמת לערכיהם המקוריים. לכן ההוכחה
            # נשענת על ``write_id`` — אסימון שנוצר לקריאה הזו בלבד:
            #
            # * הכתיבה שלנו נגעה במסמך  ⇒ ``write_id`` הוא **שלנו**, שונה
            #   מזה שקראנו ⇒ הצילום נשמר.
            # * כותב אחר נגע במסמך      ⇒ הוא החליף ``write_id`` (מסלול
            #   ה-MCP) או את התוכן/החותמת (הוובאפ) ⇒ מצב עמום, נשמר.
            # * שלושתם זהים למה שקראנו ⇒ **דבר לא נגע במסמך**, כלומר
            #   הכתיבה שלנו לא קרתה ⇒ הצילום מפוצה.
            #
            # אף מסלול בקוד אינו כותב ``write_id`` ישן בחזרה, ולכן אין
            # דרך לזייף את הענף השלישי.
            try:
                after = coll.find_one(
                    {"_id": oid, "user_id": int(user_id)},
                    {k: 1 for k in self._NOTE_TOUCH_FIELDS},
                )
                if self._note_untouched(note, after):
                    self._discard_snapshot(snap_ref)
            except Exception:
                logger.warning("post-failure note verification failed; keeping snapshot")
            raise
        if stored is None:
            # הפתק השתנה או נעלם בין הקריאה לכתיבה. בלי הבדיקה הזו היינו
            # מחזירים ``ok`` על כתיבה שלא כתבה דבר, ומשאירים גרסה יתומה.
            self._discard_snapshot(snap_ref)
            if read_back is not None and self._archived_since_read(read_back, oid, int(user_id)):
                # הפתק הועבר לארכיון בין הקריאה לכתיבה — זו הסיבה שהמסנן לא תפס, ולא "נמחק" או "השתנה".
                return _stamp_on_archived_note()
            return {
                "ok": False,
                "error": "conflict" if expected_content is not None else "not_found",
            }
        # **הגיזום רק עכשיו, אחרי שהדריסה קרתה** — ולא בתוך הצילום. כשההיסטוריה מלאה, גיזום שרץ לפני
        # הכתיבה מוחק את הגרסה הישנה ביותר; אם הכתיבה אחריו נדחית (שם תפוס, ``conflict``), הצילום החדש
        # נמחק — וההיסטוריה איבדה גרסה תמורת שום דבר. כאן הוא רץ רק כשנוספה גרסה שבאמת מתארת דריסה.
        if snap_ref is not None:
            self._confirm_snapshot(snap_ref)
            self._prune_note_versions(int(user_id), str(snap_ref["note_id"]))
        return _note_write_answer(
            stored,
            intended=fields["content"] if "content" in fields else None,
            op="update_note",
            sent=fields,
            for_note_view=for_note_view,
        )
