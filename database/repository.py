import logging
import hashlib
import time
from dataclasses import asdict
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple, Protocol, runtime_checkable, Callable, TypeVar, cast

# יצירת טיפוס ObjectId שמתאים גם לריצה ללא חבילת bson
try:
    from bson import ObjectId as _RealObjectId
except Exception:
    class _RealObjectId(str):  # fallback מינימלי עבור טסטים ללא bson
        pass

ObjectId = _RealObjectId

@runtime_checkable
class _CacheLike(Protocol):
    def invalidate_user_cache(self, user_id: int) -> int: ...
    def invalidate_file_related(self, file_id: str, user_id: Optional[int] = None) -> int: ...
    def delete_pattern(self, pattern: str) -> int: ...

# Fallback cache that implements the minimal interface used here
class _NullCache:
    def invalidate_user_cache(self, *args: Any, **kwargs: Any) -> int:
        return 0
    def invalidate_file_related(self, *args: Any, **kwargs: Any) -> int:
        return 0
    def delete_pattern(self, *args: Any, **kwargs: Any) -> int:
        return 0

# ייבוא חסין לאובייקט cache — הטסטים לעיתים ממקפים את המודול `cache_manager`
# נשתמש ב-Protocol ו-non-optional binding עם fallback כדי לשמר טיפוסים חזקים.
try:  # נסה להביא את cache (גם אם המודול ממוקף)
    from cache_manager import cache as _cache_instance  # type: ignore
    cache: _CacheLike = cast(_CacheLike, _cache_instance)
except Exception:  # pragma: no cover - fallback ללא-אופ
    cache: _CacheLike = _NullCache()

# נסה להביא את הדקורטור cached; אם חסר נגדיר no-op typed בהתאם ל-signature
P_ = TypeVar("P_")  # placeholder only for fallback typing
R_ = TypeVar("R_")
try:
    from cache_manager import cached  # type: ignore  # mypy ignores external stubs for decorators
except Exception:  # pragma: no cover - דקורטור no-op במקרה שחסר
    def cached(expire_seconds: int = 300, key_prefix: str = "default"):
        def _decorator(func: Callable[..., R_]) -> Callable[..., R_]:
            return func
        return _decorator

from .manager import (
    DatabaseManager,
    delete_snippet_chunks,
    mark_snippets_for_reindex,
)
# תאריכי קובץ — מודול שורש טהור, ראו file_dates.py
from file_dates import VERSION_CREATED_AT_FIELD, inherited_created_at
# הגרסה האחרונה של קובץ — מודול שורש טהור, אותו כלל שרשימת הקבצים בוובאפ בוחרת בו. ראו file_versions.py
from file_versions import ACTIVE_VERSION_FILTER, LATEST_VERSION_SORT_BY, is_active_version
# גיל התיאור ותקרת האורך שלו — מודול שורש טהור, ראו file_description.py
from file_description import (
    DESCRIPTION_SET_AT_VERSION_FIELD,
    description_length_error,
    description_stamp_for_new_version,
)
# מחיקה רכה — מודול שורש טהור, אותה שאילתה שהוובאפ מריץ על חיבור משלו.
from file_deletion import (
    RECYCLE_BIN_COLLECTIONS,
    SINGLE_ACTIVE_COLLECTIONS,
    RestoreConflict,
    SoftDeleteResult,
    purge_files_by_names,
    recycle_bin_count_stages,
    recycle_bin_page_stages,
    recycle_bin_rows_pipeline,
    resolve_owned_file_names,
    resolve_trashed_file_names,
    restore_files_by_names,
    soft_delete_files_by_names as _shared_soft_delete_by_names,
)
# ירושת סימון המועדף — מודול שורש בלי חיבור משלו, אותו כלל שכותבי הוובאפ מריצים.
from file_favorite import favorite_fields_for_new_version
# חיבור Drive לכל שירות — מודול שורש טהור, אותו מיפוי שהוובאפ משתמש בו.
from drive_owner import BOT, drive_fields
from config import config
try:
    from observability import emit_event
except Exception:  # pragma: no cover
    def emit_event(event: str, severity: str = "info", **fields):
        return None
from .models import CodeSnippet, LargeFile

#: המיון של "הגרסה האחרונה" בקריאה לפי שם (``Repository._fetch_latest_version`` ו-
#: ``Repository._fetch_latest_version_ids``): ``version`` בלבד, **בלי שובר שוויון** — האינדקס
#: ``idx_snippets_latest_version`` משרת אותו בלי מיון בזיכרון. מי שצריך לדעת שיש תיקו קורא
#: שני מסמכים (``_fetch_latest_version_ids``). זה **לא** ``LATEST_VERSION_SORT_BY`` של
#: הוובאפ והגיבוי — ההבדל מתועד בראש ``file_versions.py``.
_LATEST_BY_NAME_SORT: List[Tuple[str, int]] = [("version", -1)]

logger = logging.getLogger(__name__)

# ===================== List projections (performance) =====================
# שדות "כבדים" שאין צורך להחזיר במסכי רשימות/עימוד.
# המטרה: להקטין payload מה-DB ולהפחית הקצאות זיכרון בפייתון.
#
# הערה: אפשר להחזיר אותם במפורש ע"י העברת projection מפורש (include) בקריאות ייעודיות.
_HEAVY_FIELDS_EXCLUDE_PROJECTION: Dict[str, int] = {
    "code": 0,        # CodeSnippet
    "content": 0,     # LargeFile
    "raw_data": 0,    # future-proof / backward-compat (אם קיים בפריטים מסוימים)
    "raw_content": 0, # future-proof
    # וקטור המטא-דאטה של החיפוש הסמנטי: ~3KB למסמך (float32) ואף מסך אינו
    # קורא אותו. הוא נשמר כ-``bson.binary.Binary``, ולכן מסלול שיעשה עליו
    # ``jsonify`` יזרוק ``TypeError`` — כמערך הוא היה עובר בשקט ורק מנפח
    # את התשובה.
    "snippetEmbedding": 0,
}

# Alias ציבורי לשימוש בשכבות אחרות (למשל Webapp) בלי להסתמך על שם פרטי עם _.
# חשוב: לא לשנות את המשתנה הפנימי ישירות ממודולים חיצוניים.
HEAVY_FIELDS_EXCLUDE_PROJECTION: Dict[str, int] = dict(_HEAVY_FIELDS_EXCLUDE_PROJECTION)

#: סנטינל ל"הארגומנט לא נשלח", עבור פרמטרים ש-``None`` הוא ערך תקף שלהם.
#: ``update_file_metadata`` משתמש בו כדי להבדיל בין "אל תיגע בתיאור" לבין
#: "נקה את התיאור" — שתי בקשות שונות שגם ``None`` וגם ``""`` היו מאחדות.
_UNSET: Any = object()

# תקרת האורך של ``description`` (``FILE_DESCRIPTION_MAX_CHARS``) יושבת ב-
# ``file_description.py`` מאז #3489, ולא כאן: גם ``mcp_server/handlers.py`` אוכף
# אותה וגם תיאורי כלי ה-MCP נבנים ממנה, והשכבה ההיא בנויה להיות ניתנת לייבוא
# בלי חבילת ה-database. כאן נאכף הכלל דרך ``description_length_error``.


def update_file_metadata_in(
    collection: Any,
    user_id: int,
    *,
    file_id: Any = None,
    file_name: Optional[str] = None,
    description: Any = _UNSET,
    tags: Any = _UNSET,
    versioned: bool = True,
) -> Dict[str, Any]:
    """עדכון ``description``/``tags`` על מסמך גרסה קיים — **בלי גרסה חדשה**.

    זה המסלול של "עדכון מהיר" בוובאפ (``POST /api/file/<id>/quick-update``)
    ושל ``codekeeper_update_file_description`` ב-MCP, ושניהם קוראים לכאן.
    עד שהפונקציה נכתבה הראוט החזיק ``update_one`` משלו, והכלי ב-MCP היה
    נולד לתוך העותק השני של אותה כתיבה.

    **למה ברמת המודול ולא מתודה של ``Repository``.** הוובאפ פותח חיבור
    מונגו משלו (``webapp.app.get_db``) ואינו עובר דרך ה-``DatabaseManager``
    הגלובלי שב-``database/__init__.py`` — בפרודקשן שניהם מצביעים לאותו
    מסד, אבל הם שני אובייקטים. מסלול משותף שהיה מניח מנהל אחד היה כותב
    למקום שהקורא לא התכוון אליו. ``collection`` כפרמטר הוא מה שמאפשר
    לשני החיבורים להזין את אותה לוגיקה — וגם מה שמאפשר לבדוק את צורת
    השאילתה בלי לבנות מנהל.

    **מה הפונקציה עושה ומה במפורש אינה עושה:**

    - היא כותבת ``$set`` על **מסמך אחד**, ואינה יוצרת גרסה. לכן הערך
      הקודם **אינו** נשמר בשום מקום — ``get_all_versions`` לא יראה אותו,
      ואין ממה לשחזר.
    - כשהזיהוי הוא ``file_name``, המסמך הנבחר הוא זה של הגרסה הגבוהה
      ביותר. **גרסאות קודמות נשארות עם הערך הישן**, וקריאה מפורשת של
      גרסה ישנה (``get_version``) תחזיר אותו. זה עקבי עם מה שהמשתמש
      רואה: החיפוש (``_search_code_cached``) והרשימות
      (``get_regular_files_paginated``) מקבצות לגרסה האחרונה לכל שם
      ומציגות את ה-``description`` שלה.

    **``_UNSET`` ולא ``None``.** ``None`` ו-``""`` הם ערכים לגיטימיים
    לתיאור — "נקה את התיאור" היא בקשה אמיתית שהוובאפ שולח. סנטינל נפרד
    הוא הדרך היחידה להבדיל בינה לבין "השדה לא נשלח".

    **``versioned=False`` — לאוסף ``large_files``**, שבו קובץ הוא מסמך אחד בלי גרסאות.
    שני דברים נגזרים מזה: אין ``version`` ולכן לא נכתבת חותמת, והמסנן של "פעיל" הוא
    ``{"$ne": False}`` ולא ``True`` — כמו בכל קריאה של קובץ גדול בוובאפ (``_user_file_filters``
    ב-``webapp/app.py``). קובץ גדול שנשמר לפני השדה ``is_active`` נפתח בעמוד, ועם ``True``
    שמירת התיאור שלו הייתה עונה ``not_found`` (נמדד מול MongoDB 8.0.4).
    ושם מזהים קובץ רק ב-``file_id``. השם אינו ייחודי, ובלי ``version`` אין לפי מה לבחור
    מסמך אחד מכמה, ולכן ``file_name`` לבדו נענה ``missing_target`` ולא כותב למסמך מקרי.

    **הנורמליזציה שייכת לקורא, לא לכאן** — ``strip``, למשל, הוא החלטה של הערוץ.
    מה שכן נבדק כאן הוא **טיפוס**: ערך שאינו מחרוזת (או רשימת
    מחרוזות, לתגיות) נדחה בקוד שגיאה ואינו מומר בשקט — ראו
    ``bugbot-rules/external-input-isinstance.md`` ב-``amir-bug-patterns``.

    **ותקרת האורך — כאן, כי היא עובדה על השדה, ובתוך הכתיבה ולא לפניה.**
    תיאור ארוך מ-``FILE_DESCRIPTION_MAX_CHARS`` (``file_description.py``) נדחה
    ב-``description_too_long`` עם ``max_chars`` ו-``actual_chars`` — **אלא אם הוא
    זהה לתיאור שכבר שמור**, ואז הקריאה עושה את מה שהיא עושה לכל טקסט זהה:
    מאפסת את החותמת (#3489). "זהה" נבדק מול המסמך שמתעדכן, **באותה פעולה
    אטומית**: כל שדה שנכתב עטוף ב-``$cond`` על ``$description`` של המסמך, כך
    שכשהתיאור השמור אחר, כל שדה מקבל את הערך שכבר יש לו, ושום דבר אינו זז —
    מונגו מדווח עליה ``modified_count`` 0, ושדה שחסר במסמך אינו נוסף כ-``null``
    (נמדד: הכתיבה מול MongoDB 8.0.32 מקומי; הביטויים של השלב גם מול אשכול
    הייצור, 8.0.34, באגרגציה לקריאה בלבד על מסמכים סינתטיים). קריאה של התיאור
    לפני הכתיבה הייתה מחזירה את חלון ה-TOCTOU ש-``find_one_and_update`` נבחר
    כדי לסגור, ו"זהה" בפילטר לא היה
    עובד: עם המיון לפי גרסה הוא היה תופס גרסה **ישנה** שנושאת את אותו טקסט,
    כשהאחרונה כבר נושאת אחר. כך ב-MCP וכך בראוט של הוובאפ: שניהם מתרגמים את
    הסירוב לתשובה שלהם, ואף אחד מהם אינו חותך.

    **``find_one_and_update`` ולא בדיקת בעלות ואז ``update_one``.** הצורה
    השנייה היא מה שהראוט בוובאפ עשה, ויש בה חלון TOCTOU: בין ה-``find_one``
    ל-``update_one`` המסמך יכול להימחק או לעבור לסל. כאן הבעלות
    (``user_id``) ומצב הפעילות (``is_active``) יושבים **בתוך הפילטר של
    הכתיבה עצמה**, ולכן אין רגע שבו ההרשאה נבדקה על מסמך אחד והכתיבה
    נחתה על אחר. ``return_document`` נשאר בברירת המחדל ``False``
    (pymongo 4.15.3 — ``Collection.find_one_and_update``), כלומר מוחזר
    המסמך **שלפני** העדכון — וזה מה שנותן את הערך הקודם בלי קריאה שנייה
    שיכולה כבר לראות מצב אחר.

    ``projection`` אינו קישוט: בלעדיו מונגו מחזירה את המסמך **כולו**,
    כולל ``code`` — משיכת קובץ שלם בשביל עדכון שדה טקסט אחד, בניגוד לחוק
    ה-Smart Projection.

    מחזירה ``{"ok": True, ...}`` עם ``previous`` ו-``updated_fields``, או
    ``{"ok": False, "error": ...}``. **ערוץ הכשל הוא ערך ההחזרה ולעולם
    לא חריגה** — קורא שמדווח הצלחה חייב לבדוק את ``ok`` ולא להסתפק
    בכך שלא נזרקה חריגה (``CRITICAL-PATTERNS.md`` K11).
    """
    updates: Dict[str, Any] = {}
    # ``None`` — התיאור בתקרה, או שלא נשלח תיאור. אחרת — הסירוב, אם יתברר
    # שהתיאור השמור אינו זהה לזה (ראו "ותקרת האורך" למעלה).
    over_ceiling: Optional[Dict[str, int]] = None
    if description is not _UNSET:
        if not isinstance(description, str):
            return {"ok": False, "error": "invalid_description"}
        # **דחייה ולא חיתוך, וזה לא סותר את "הנורמליזציה שייכת לקורא".**
        # התקרה היא עובדה על השדה ולכן היא נאכפת כאן, פעם אחת; מה שנשאר
        # לקורא הוא **מה לעשות איתה**. בלי תיאור קודם: האם הטקסט ארוך מהתקרה.
        # ההשוואה לתיאור השמור קורית בכתיבה עצמה, למטה.
        over_ceiling = description_length_error(description)
        updates["description"] = description
    if tags is not _UNSET:
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            return {"ok": False, "error": "invalid_tags"}
        updates["tags"] = list(tags)
    if not updates:
        return {"ok": False, "error": "no_fields"}

    # ``updated_at`` נחתם **רק כשהתיאור נכלל**. הוא מציין מתי התוכן,
    # התיאור או השם השתנו; תגיות הן מטא-דאטה כמו מועדפים ונעיצה, ושינוי
    # שלהן אינו "עריכה" של הקובץ. זה החוזה שהראוט בוובאפ מקיים היום,
    # והוא נשמר כאן מילה במילה — ראו ``docs/database/detailed-schema.rst``
    # ואת ``tests/test_webapp_metadata_routes_keep_updated_at.py``.
    if "description" in updates:
        updates["updated_at"] = datetime.now(timezone.utc)

    # ``update`` הוא **pipeline** כשהתיאור נכלל, ו-``$set`` רגיל אחרת.
    #
    # למה pipeline: החותמת שנכתבת כאן היא מספר הגרסה של המסמך שמתעדכן,
    # ו-``$set`` רגיל אינו יכול להתייחס לשדה אחר באותו מסמך. החלופה —
    # לקרוא את הגרסה ואז לכתוב — הייתה מחזירה בדיוק את חלון ה-TOCTOU
    # ש-``find_one_and_update`` נבחר כדי לסגור, על אותו מסמך שיכול
    # להימחק או לעבור לסל בין שתי הפעולות.
    #
    # **``$literal`` על הערכים שמגיעים מבחוץ, וזה לא קישוט.** בתוך
    # pipeline מחרוזת שמתחילה ב-``$`` היא **נתיב שדה**, לא טקסט: תיאור
    # כמו ``"$version"`` או ``"$code"`` היה נכתב כערך של אותו שדה במסמך
    # במקום כטקסט שהמשתמש הקליד. ``$literal`` הוא מה שמחזיר אותם להיות
    # נתונים (``bugbot-rules/external-input-isinstance.md`` — ערך חיצוני
    # שמוזרק למחרוזת עם דקדוק).
    #
    # **תיאור ריק מסיר את החותמת** (``$$REMOVE``) ולא מאפס אותה: "נקה את
    # התיאור" משאיר קובץ בלי תיאור, וחותמת על תיאור שאינו קיים הייתה
    # מייצרת גיל 0 על כלום. ``$$REMOVE`` הוא הערך שגורם ל-``$set``
    # להשמיט את השדה, וכך המסמך חוזר בדיוק למצב של קובץ שמעולם לא היה
    # לו תיאור.
    #
    # ``tags``-בלבד אינו נוגע בחותמת כלל, מאותה סיבה שהוא אינו חותם
    # ``updated_at``: הוא אינו נגיעה בתיאור.
    #
    # **תיאור ארוך מהתקרה — כל שדה בתנאי אחד:** ``$description`` של המסמך
    # שמתעדכן שווה לטקסט שנשלח. כשכן — אותם ערכים כמו לכל טקסט זהה, כלומר
    # החותמת מתאפסת; כשלא — כל שדה מקבל את הערך שכבר יש לו (``"$" + key``),
    # ומעל הכתיבה עולה הסירוב. תנאי אחד לכל השדות, כי התיאור, החותמת שלו,
    # ``updated_at`` והתגיות זזים יחד או לא זזים בכלל
    # (``bugbot-rules/linked-field-atomicity.md`` ב-``amir-bug-patterns``). התיאור
    # שנשלח אינו ריק כאן (הוא ארוך מהתקרה), ולכן ``$$REMOVE`` לעולם אינו בתוך התנאי.
    update: Any
    if "description" in updates:
        stage: Dict[str, Any] = {
            key: ({"$literal": value} if key in ("description", "tags") else value)
            for key, value in updates.items()
        }
        if versioned:
            stage[DESCRIPTION_SET_AT_VERSION_FIELD] = (
                "$version" if updates["description"] else "$$REMOVE"
            )
        if over_ceiling is not None:
            unchanged_text = {"$eq": ["$description", {"$literal": updates["description"]}]}
            stage = {
                key: {"$cond": [unchanged_text, value, "$" + key]}
                for key, value in stage.items()
            }
        update = [{"$set": stage}]
    else:
        update = {"$set": updates}

    sort: Optional[List[Tuple[str, int]]] = None
    active: Any = True if versioned else {"$ne": False}
    if file_id is not None:
        try:
            oid = file_id if isinstance(file_id, ObjectId) else ObjectId(str(file_id))
        except Exception:
            return {"ok": False, "error": "invalid_file_id"}
        query: Dict[str, Any] = {"_id": oid, "user_id": int(user_id), "is_active": active}
    elif file_name and versioned:
        query = {"user_id": int(user_id), "file_name": str(file_name), "is_active": active}
        # ``idx_snippets_latest_version`` הוא
        # ``(user_id, is_active, file_name, version DESC)`` — שלושת
        # הראשונים שוויון והרביעי הוא בדיוק המיון הזה, כלומר התאמה מלאה
        # ואין צורך באינדקס נוסף.
        sort = [("version", -1)]
    else:
        return {"ok": False, "error": "missing_target"}

    try:
        previous = collection.find_one_and_update(
            query,
            update,
            projection={
                "_id": 1,
                "file_name": 1,
                "version": 1,
                "description": 1,
                "tags": 1,
            },
            sort=sort,
        )
    except Exception as e:
        emit_event("db_update_file_metadata_error", severity="error", error=str(e))
        return {"ok": False, "error": "update_failed"}

    if not previous:
        return {"ok": False, "error": "not_found"}

    # ``previous`` הוא המסמך **שלפני** אותה פעולה אטומית, כלומר בדיוק המסמך
    # שה-``$cond`` נבדק מולו — ולכן ההכרעה כאן היא ההכרעה שם, ולא קריאה שנייה
    # שיכולה כבר לראות מצב אחר. תיאור שמור שאינו הטקסט הזה ← שום שדה לא זז,
    # ואין גם מה לנקות בקאש.
    if over_ceiling is not None and description_length_error(
        updates["description"], previous.get("description")
    ) is not None:
        return {"ok": False, "error": "description_too_long", **over_ceiling}

    doc_id = str(previous.get("_id"))
    try:
        cache.invalidate_file_related(file_id=doc_id, user_id=int(user_id))
    except Exception:
        # כשל ניקוי אינו מבטל כתיבה שכבר קרתה, אבל גם אינו שקט: בלי שורת
        # הלוג, קאש שהפסיק להתרענן נראה בדיוק כמו קאש תקין.
        logger.warning("update_file_metadata: cache invalidation failed", exc_info=True)

    return {
        "ok": True,
        "file_id": doc_id,
        "file_name": previous.get("file_name"),
        "version": previous.get("version"),
        # שתי רשימות, ולא אחת: ``updated_fields`` הוא מה שהקורא **ביקש**
        # לשנות, ו-``set_fields`` הוא מה ש-``$set`` באמת נשא — כלומר גם
        # ``updated_at``, שאיש לא ביקש והוא נגזרת. איחודן היה מכריח כל
        # צרכן לבחור אחת מהמשמעויות ולהסתפק בה, והראוט בוובאפ מחזיר
        # דווקא את השנייה מאז שנכתב.
        # ``set_fields`` נגזר מ-``stage`` ולא מ-``updates`` כשיש pipeline,
        # כי מאז שהחותמת נכתבת שם הם כבר לא אותו דבר — ורשימה שמתיימרת
        # לתאר את מה שנכתב ומחסירה שדה היא בדיוק ה"רשומה שמתארת מצב
        # ואינה תואמת לו" מ-``state-record-without-state-change``.
        "updated_fields": [k for k in updates if k != "updated_at"],
        "set_fields": list(update[0]["$set"].keys()) if isinstance(update, list)
        else list(updates.keys()),
        "previous": {
            "description": previous.get("description"),
            "tags": previous.get("tags"),
        },
    }


def transfer_pin_to_new_version(
    collection: Any,
    user_id: int,
    *,
    file_name: str,
    new_version_id: Any,
    previous_file_name: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """מעביר את סימון הנעיצה לגרסה שזה עתה נכתבה, ומסיר אותו מהשאר.

    **למה ברמת המודול.** בדיוק כמו :func:`update_file_metadata_in`: הוובאפ
    פותח חיבור מונגו משלו ואינו עובר דרך ה-``DatabaseManager``, ולכן
    ה-``collection`` הוא פרמטר. עד שהפונקציה נכתבה היו לכתיבה הזו **שני**
    מימושים — אחד ב-``save_code_snippet`` ואחד בראוט העריכה — ושניהם
    נסחפו: אחד מהם הוסיף ל-``$set`` גם ``updated_at``, וכך כל שמירה של
    קובץ נעוץ חתמה את שעתה על **כל** ההיסטוריה שלו. שני עותקים של אותה
    כתיבה הם בדיוק המקום שבו סטייה כזאת חיה בלי שאיש רואה אותה.

    **מה נכתב, ומה במפורש לא.** נכתבים ``is_pinned``, ``pinned_at``
    ו-``pin_order`` בלבד. ‏``updated_at`` **אינו** נכתב: נעיצה אינה עריכה
    של הקובץ, זה החוזה ב-``docs/database/detailed-schema.rst``, וזה מה
    ש-``toggle_pin`` ו-``toggle_favorite`` כבר מקיימים. גרסה ישנה היא
    היסטוריה — התוכן שלה לא זז, ולכן גם החותמת שלה לא.

    **הפילטר כולל** ``is_pinned: True`` בכוונה: רק שורות שנושאות את הדגל
    צריכות ניקוי, וכך שמירה של קובץ נעוץ אינה נוגעת בעשרות מסמכי היסטוריה
    שאין בהם מה לשנות.

    ``previous_file_name`` הוא לשמירה ששינתה גם את שם הקובץ: הנעיצה שיושבת
    על השם הישן לא תיתפס בשאילתה של השם החדש.

    **ערוץ הכשל הוא ערך ההחזרה.** מוחזרת רשימת שגיאות (ריקה בהצלחה),
    ולעולם לא נזרקת חריגה — הקובץ כבר נשמר, וכשל בניקוי נעיצה אינו מבטל
    שמירה שקרתה. אבל הוא גם אינו שקט: הקורא **חייב** לבדוק את הרשימה,
    כי ``update_many`` מדווח כשל בערך החזרה ובחריגה כאחד, וקובץ שנשאר עם
    שתי גרסאות נעוצות שובר את ``get_pinned_files``
    (‏``CRITICAL-PATTERNS.md`` K11).
    """
    errors: List[Dict[str, Any]] = []
    unpin_fields = {"is_pinned": False, "pinned_at": None, "pin_order": 0}
    names: List[Tuple[str, str]] = [("current_name", str(file_name))]
    if previous_file_name and str(previous_file_name) != str(file_name):
        names.append(("previous_name", str(previous_file_name)))
    for scope, name in names:
        try:
            collection.update_many(
                {
                    "user_id": user_id,
                    "file_name": name,
                    "is_pinned": True,
                    "is_active": True,
                    "_id": {"$ne": new_version_id},
                },
                {"$set": dict(unpin_fields)},
            )
        except Exception as exc:
            logger.warning(
                "transfer_pin_to_new_version failed for %s (%s)", name, scope, exc_info=True
            )
            errors.append({"scope": scope, "file_name": name, "error": str(exc)})
    return errors


def _latest_version_projection_stage(projection: Optional[Dict[str, int]]) -> Dict[str, Any]:
    """שלב ה-``$project`` לשאילתות "הגרסה האחרונה לכל קובץ".

    שלוש התנהגויות, וכולן קיימות מסיבה:

    1. **בלי היטלה** ⟵ ברירת המחדל היא החרגת השדות הכבדים, לא מסמך מלא.
       השאילתות האלה מחזירות מאות מסמכים; ברירת מחדל שמושכת ``code``
       ו-``snippetEmbedding`` סותרת את כלל ה-Smart Projection בדיוק במקום
       שהוא הכי חשוב בו.
    2. **היטלת include** ⟵ ``file_name`` נכפה. הקוראים בונים את התשובה
       לפי השדה הזה, והיטלה שאינה כוללת אותו הייתה מחזירה תוצאה ריקה
       **בלי חריגה ובלי לוג** — כשל שנראה בדיוק כמו "אין תוצאות".
    3. **היטלת exclude** ⟵ השדות הכבדים מתמזגים פנימה, כדי שהחרגה
       ממוקדת לא תבטל בשקט את ההחרגה הגורפת.

    ``_id`` חריג במונגו ומותר לשלב אותו עם include/exclude, ולכן הוא אינו
    נספר בזיהוי הסוג.

    ההיגיון הזה חי כאן ולא בשתי המתודות שצורכות אותו: הוא נכתב במקור
    ב-``get_user_files``, וכשנולדה ``get_latest_versions_by_names`` הוא לא
    שוכפל אליה — מה שהחזיר בדיוק את שלוש התקלות שלמעלה.
    """
    if not (projection and isinstance(projection, dict)):
        return {"$project": dict(_HEAVY_FIELDS_EXCLUDE_PROJECTION)}

    proj = dict(projection)
    if _is_include_projection(proj):
        proj.setdefault("file_name", 1)
    else:
        try:
            proj.update(_HEAVY_FIELDS_EXCLUDE_PROJECTION)
        except Exception:
            pass
    return {"$project": proj}


def _is_include_projection(projection: Dict[str, Any]) -> bool:
    """האם ההיטלה היא הכללה: שדה כלשהו מלבד ``_id`` שערכו 1.

    ``_id`` מותר במונגו בשתי הצורות, ולכן אינו נספר. ערך שאינו 0 או 1 (ביטוי) אינו מכריע.
    הבדיקה עברה לכאן מ-``_latest_version_projection_stage``, כדי שגם ``_keep_sort_keys`` ו-
    ``_carries_heavy_fields`` יכריעו לפיה ולא לפי עותק שלה.

    **חריגה בהשוואה נבלעת כ"לא הכללה", ובכוונה:** זה הצד הבטוח בכל הקוראים —
    ``_latest_version_projection_stage`` ממזג אז את החרגת השדות הכבדים, ו-``_carries_heavy_fields``
    עונה "לא" ולכן אין שלב שני. ההתנהגות הזו קיימת מאז שהבדיקה נכתבה.
    """
    try:
        return any((k != "_id") and (int(v) == 1) for k, v in projection.items() if v in (0, 1))
    except Exception:
        return False


def _carries_heavy_fields(projection: Dict[str, Any]) -> bool:
    """האם ההיטלה מביאה שדה כבד (``_HEAVY_FIELDS_EXCLUDE_PROJECTION``). רק הכללה יכולה — להחרגה
    ``_latest_version_projection_stage`` ממזג את כל הכבדים."""
    return _is_include_projection(projection) and any(
        projection.get(field) for field in _HEAVY_FIELDS_EXCLUDE_PROJECTION
    )


def _keep_sort_keys(projection: Dict[str, Any], sort: Dict[str, int]) -> Tuple[Dict[str, Any], List[str]]:
    """``projection`` כמו שהיא, ובתוספת שדות ``sort`` שהיא הייתה מורידה — ומי מהם להוריד אחרי המיון.

    ההיטלה עוברת אל **לפני** המיון (``_latest_per_file_page``), ושם היטלה שאינה מביאה את שדה
    המיון הייתה ממיינת לפי שדה חסר — בלי חריגה, בסדר שרירותי, ועם ``$limit`` גם על קבוצה אחרת
    של קבצים. בפועל זה קורה: ``batch_commands`` מבקש ``{"file_name": 1}`` בלבד, והגיבוי ל-Drive
    וחיפוש הקבצים מבקשים רשימה בלי ``updated_at``. שדה שנוסף כאן יורד אחרי ה-``$limit``, ולכן
    התשובה זהה למה שהייתה כשההיטלה ישבה אחרי המיון.
    """
    kept = dict(projection)
    helpers: List[str] = []
    include = _is_include_projection(kept)
    for key in sort:
        if key == "_id":
            continue
        if include and key not in kept:
            kept[key] = 1
            helpers.append(key)
        elif not include and key in kept and not kept[key]:
            del kept[key]
            helpers.append(key)
    return kept, helpers


#: המיון שבוחר את הגרסה האחרונה של כל קובץ ב-``_latest_per_file_page``: ``$first`` של כל ``file_name``
#: אחריו הוא ה-``version`` הגבוה. בלי שובר שוויון, כמו ``_LATEST_BY_NAME_SORT``.
_LATEST_PER_FILE_SORT: Dict[str, int] = {"file_name": 1, "version": -1}

#: השדות של ה-``match`` היחיד שבו מונגו מקפלת את ``_LATEST_PER_FILE_SORT`` ואת ה-``$group`` שאחריו ל-
#: ``DISTINCT_SCAN`` על ``idx_snippets_latest_version`` (``database/manager.py``): שוויון על שני השדות
#: הראשונים של האינדקס, ותו לא. ראו ``_match_folds_into_distinct_scan``.
_DISTINCT_SCAN_MATCH_FIELDS = frozenset({"user_id", "is_active"})


def _match_folds_into_distinct_scan(match: Dict[str, Any]) -> bool:
    """האם ``_latest_per_file_page`` רשאי להשאיר את ההיטלה אחרי הקיבוץ: ``match`` שכולו שוויון על
    ``_DISTINCT_SCAN_MATCH_FIELDS``.

    רק בצורה הזו נמדד ``DISTINCT_SCAN``. כל צורה אחרת — שדה נוסף, או אופרטור במקום ערך — הולכת למסלול
    שבו ההיטלה צמודה ל-``$match``, ושם התשובה זהה, ולכל היותר ממוינת בזיכרון על מסמכים קטנים. כלומר
    טעות כאן לכיוון "לא" עולה מעט, וטעות לכיוון "כן" היא שגיאה 292. ולכן זו רשימת היתר ולא רשימת
    חסימה: שדה שיתווסף ל-``match`` בעתיד ייפול למסלול הבטוח בלי שמישהו יזכור לעדכן כאן.
    """
    return set(match) == _DISTINCT_SCAN_MATCH_FIELDS and not any(
        isinstance(value, dict) for value in match.values()
    )


def _latest_per_file_page(
    match: Dict[str, Any],
    *,
    sort: Dict[str, int],
    limit: int,
    skip: int = 0,
    projection: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """צינור "הגרסה האחרונה לכל קובץ", ממוין ומעומד — **ואף מיון בו לא מחזיק את הקוד**.

    ``_LATEST_PER_FILE_SORT`` ואחריו ``$group`` עם ``$first`` בוחרים את הגרסה הגבוהה של כל קובץ, ו-
    **המיון השני** — לפי ``sort`` — מסדר את העמוד. שני המיונים חוסמים בזיכרון, ולכן שניהם צריכים
    לקבל מסמכים בלי השדות הכבדים. איפה ההיטלה יושבת תלוי ב-``match``, ויש שני מסלולים:

    **1. ``match`` שמתקפל (``_match_folds_into_distinct_scan``) — ההיטלה אחרי הקיבוץ.** מונגו מקפלת
    את המיון הראשון ואת הקיבוץ ל-``DISTINCT_SCAN`` על ``idx_snippets_latest_version``: אין שם מיון
    בזיכרון בכלל, ונקרא מסמך אחד לכל קובץ. ``$project`` לפני המיון הראשון היה **מבטל** את זה — נמדד
    באותו סקריפט של מסלול 2 (הצורה "מוקדם"): בלי ``DISTINCT_SCAN``, והמיון הראשון חוזר ומקבל את כל
    הגרסאות. המיון השני מחזיק
    ``skip + limit`` מסמכים, כי מונגו מאחדת לתוכו את ה-``$skip`` וה-``$limit`` שאחריו, ולכן ההיטלה
    לפניו: נמדד ב-explain על האשכול ב-17.10.2026, למשתמש הראשי (836 קבצים), ש-``get_user_file_names``
    עם ``limit=1000`` החזיק 20,106,444 בתים במיון (``totalDataSizeSortedBytesEstimate``) כשההיטלה
    ישבה אחריו, ו-153,253 כשהיא לפניו — אותה תוצאה, ו-``DISTINCT_SCAN`` נשמר.

    **2. כל ``match`` אחר — ההיטלה צמודה ל-``$match``, לפני המיון הראשון.** ``$text`` של
    ``search_code``, תגית הריפו של ``get_user_files_by_repo``, ``is_favorite`` של ``get_favorites``,
    ושפה. כאן אין ``DISTINCT_SCAN``, ומונגו ממיינת לפי ``_LATEST_PER_FILE_SORT`` בזיכרון את **כל
    הגרסאות** שמתאימות. כשההיטלה ישבה אחרי הקיבוץ, המיון הזה קיבל אותן מלאות, עם הקוד: ``$first:
    "$$ROOT"`` מבקש את המסמך כולו, ומונגו לא הורידה ממנו שדות בעצמה (נמדד — ראו למטה). ככה נפלו הצעות
    החיפוש בפרודקשן ב-28.11.2026: אירועי ``db_search_code_error`` עם שגיאה 292
    (``QueryExceededMemoryLimitNoDiskUseAllowed``). ב-``$text`` זה קורה תמיד, כי התוצאות מגיעות
    מאינדקס הטקסט ולא בסדר של השם. בשדות האחרים זה תלוי באינדקס שמונגו בוחרת: כשהיא בוחרת ב-
    ``idx_snippets_latest_version`` הסדר מגיע ממנו, וכשהיא בוחרת באינדקס שאינו נותן את הסדר לפי שם —
    נמדד עם ``user_favorite`` במועדפים ועם ``user_tags`` בתצוגת הריפו — המיון חוזר; ובמועדפים נמדד
    שהבחירה משתנה עם כמות הנתונים. ההקדמה אינה משנה את התשובה: ה-
    ``$group`` בוחר לפי ``file_name`` ו-``version`` בלבד, וכל שדה אחר שהיה נגרר דרכו היה יורד בהיטלה
    ממילא. המדידה, לפני ואחרי: ``scripts/measure_latest_page_sort.py``. ב-28.11.2026, מקומית על MongoDB
    8.0.38 בתנאים של Flex ועל 1,800 גרסאות עם כ-36MB של קוד, ``search_code`` בצורה הקודמת החזיק במיון
    הזה 45,238,000 בתים ונפל על 292, ואחרי ההקדמה — 713,420 בתים, בלי שגיאה ועם אותה תשובה.

    בשני המסלולים מעל התקרה מונגו מחזירה שגיאה 292 — ``allowDiskUse`` לא חל ב-Flex
    (https://www.mongodb.com/docs/atlas/reference/flex-limitations/) — והקוראים תופסים את החריגה
    ומחזירים ריק, בשקט. ``get_regular_files_paginated`` מחזיק צינור משלו, כי יש בו ``$match`` על
    התגיות אחרי הקיבוץ.

    שדה שהמיונים צריכים וההיטלה הייתה מורידה — שדה של ``sort``, ובמסלול 2 גם ``file_name`` ו-
    ``version`` — נשאר עד אחרי ה-``$limit`` ויורד ב-``$unset`` (``_keep_sort_keys``).

    **לא לבד כשההיטלה מביאה שדה כבד**: אז המיון היה מחזיק אותו בכל מקרה. בשביל זה
    ``Repository._latest_per_file_rows``.
    """
    pick_latest: List[Dict[str, Any]] = [
        {"$sort": dict(_LATEST_PER_FILE_SORT)},
        {"$group": {"_id": "$file_name", "latest": {"$first": "$$ROOT"}}},
        {"$replaceRoot": {"newRoot": "$latest"}},
    ]
    if _match_folds_into_distinct_scan(match):
        kept, helpers = _keep_sort_keys(projection, sort)
        stages: List[Dict[str, Any]] = [{"$match": match}, *pick_latest, {"$project": kept}]
    else:
        kept, helpers = _keep_sort_keys(projection, {**_LATEST_PER_FILE_SORT, **sort})
        stages = [{"$match": match}, {"$project": kept}, *pick_latest]
    stages.append({"$sort": dict(sort)})
    if skip > 0:
        stages.append({"$skip": int(skip)})
    stages.append({"$limit": int(limit)})
    if helpers:
        stages.append({"$unset": helpers})
    return stages

# Optional performance instrumentation
try:
    from metrics import track_performance
except Exception:  # pragma: no cover
    from contextlib import contextmanager

    @contextmanager
    def track_performance(_operation: str, labels=None):
        yield

try:
    from metrics import record_db_operation  # type: ignore
except Exception:  # pragma: no cover
    def record_db_operation(*_a, **_k):  # type: ignore
        return None

try:
    from observability_instrumentation import traced, set_current_span_attributes
except Exception:  # pragma: no cover
    def traced(*_a, **_k):  # type: ignore
        def _inner(f):
            return f
        return _inner

    def set_current_span_attributes(*_a, **_k):  # type: ignore
        return None


def _instrument_db(operation_name: str, *, failed: Optional[Callable[[Any], bool]] = None):
    """מטריקת זמן וסטטוס לפעולת מסד.

    ``failed`` אומר מה מסמן כשל בערך ההחזרה, לפונקציה שערוץ הכשל שלה אינו ``False``.
    בלעדיו רק ``bool`` נקרא ככשל, ופונקציה שמחזירה ``None`` בכשל הייתה נרשמת ``ok``
    גם כשהפעולה לא קרתה — מטריקה שאומרת "הצליח" על כתיבה שלא נכתבה.
    """
    def _decorator(func: Callable[..., Any]):
        if getattr(func, "_db_metrics_wrapped", False):
            return func

        def _wrapper(self, *args, **kwargs):
            start = time.perf_counter()
            status = "ok"
            try:
                result = func(self, *args, **kwargs)
                if failed is not None:
                    status = "fail" if failed(result) else "ok"
                elif isinstance(result, bool):
                    status = "ok" if result else "fail"
                return result
            except Exception:
                status = "error"
                raise
            finally:
                try:
                    record_db_operation(operation_name, max(0.0, time.perf_counter() - start), status=status)
                except Exception:
                    # מטריקה בלבד: כשל ברישום שלה אינו אמור להפיל פעולת מסד שכבר
                    # הסתיימה, ואין לו קורא שיכול לעשות משהו אחר עם הכשל.
                    pass

        _wrapper.__name__ = getattr(func, "__name__", f"wrapped_{operation_name}")
        _wrapper.__doc__ = getattr(func, "__doc__", None)
        _wrapper._db_metrics_wrapped = True  # type: ignore[attr-defined]
        return _wrapper

    return _decorator


def _hash_identifier(value: Any) -> str:
    try:
        text = str(value).strip()
    except Exception:
        return ""
    if not text:
        return ""
    try:
        return hashlib.sha256(text.encode("utf-8", "ignore")).hexdigest()[:16]
    except Exception:
        return ""


def _merged_dict(base: Any, incoming: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    merged: Dict[str, Any] = {}
    try:
        if isinstance(base, dict):
            merged.update(base)
    except Exception:
        pass
    if incoming:
        try:
            merged.update(dict(incoming))
        except Exception:
            merged.update({k: incoming[k] for k in incoming})
    return merged


def _sync_in_memory_user_field(collection: Any, field_name: str, merged: Dict[str, Any], existing_field: Any = None) -> None:
    def _apply(target: Any) -> bool:
        if isinstance(target, dict):
            target.clear()
            target.update(merged)
            return True
        return False

    try:
        if _apply(existing_field):
            return
    except Exception:
        pass

    candidate_attrs = ("_doc", "doc", "data", "_data", "state")
    for attr in candidate_attrs:
        try:
            container = getattr(collection, attr, None)
        except Exception:
            continue
        if not isinstance(container, dict):
            continue
        slot = container.get(field_name)
        if _apply(slot):
            return
        container[field_name] = dict(merged)
        return


def _drive_prefs_set_paths(prefs_field: str, prefs: Dict[str, Any]) -> Dict[str, Any]:
    """הופך העדפות Drive לנתיבי ``$set`` (``<prefs_field>.<key>``), כך שכל כתיבה משנה רק את המפתחות שלה.

    המפתח נכנס לנתיב העדכון, ולכן מפתח שאינו מחרוזת, ריק, מכיל נקודה או מתחיל ב-``$`` נדחה ב-``ValueError``: נקודה הייתה הופכת אותו לנתיב מקונן, ו-``$`` לאופרטור. מפתח עליון בלבד — ערך שהוא מילון נכתב כמו שהוא.
    """
    paths: Dict[str, Any] = {}
    for key, value in prefs.items():
        if not isinstance(key, str) or not key or "." in key or key.startswith("$"):
            raise ValueError(f"invalid Drive prefs key (type {type(key).__name__})")
        paths[f"{prefs_field}.{key}"] = value
    return paths


class Repository:
    """CRUD נקי עבור אוספים במאגר הנתונים."""

    def __init__(self, manager: DatabaseManager):
        self.manager = manager

    def save_code_snippet(self, snippet: CodeSnippet) -> bool:
        """שומר גרסה חדשה ומחזיר אם היא נכתבה — :meth:`save_code_snippet_returning_id` כ-``bool``.

        הקוראים שצריכים רק "נשמר או לא" (הבוט, הוובאפ, השחזור) נשארים על החוזה הזה.
        מי שצריך את המסמך שנכתב — כדי לקרוא אותו חזרה לפי ``_id`` — קורא לגרסה
        שמחזירה את המזהה. המטריקה נרשמת שם, פעם אחת לכל שמירה בשני המסלולים.
        """
        return self.save_code_snippet_returning_id(snippet) is not None

    @_instrument_db("db.save_code_snippet", failed=lambda inserted_id: inserted_id is None)
    def save_code_snippet_returning_id(self, snippet: CodeSnippet) -> Optional[Any]:
        """שומר גרסה חדשה ומחזיר את ה-``_id`` שנכתב, או ``None`` כשהשמירה לא קרתה.

        **ערוץ הכשל הוא ``None``, ולא חריגה** — אותו חוזה של ``save_code_snippet``
        (``False``), כי זה אותו מסלול: חריגת מסד נרשמת כאירוע ומוחזרת ככשל.

        **למה המזהה יוצא החוצה.** ה-MCP קורא את מה שנשמר בחזרה כדי להוכיח את השמירה
        (``content_sha256``). קריאה "לפי שם הקובץ" הייתה מחזירה את הגרסה האחרונה —
        ואם הבוט או הוובאפ שמרו גרסה משלהם באמצע, את התוכן **שלהם**. המזהה שה-insert
        כתב הוא הדרך היחידה לקרוא בדיוק את המסמך הזה, ולכן הוא מוחזר כמו שהוא
        (``InsertOneResult.inserted_id``), בלי המרה למחרוזת וחזרה.
        """
        try:
            # התוכן נשמר בדיוק כמו שהגיע. ניקוי של קוד מודבק שייך לכניסה של
            # הבוט (``code_service.clean_pasted_code``), לא לשכבה שכל כניסה עוברת
            # בה — ``tests/test_content_cleaning_stays_in_the_bot.py``.
            # במכוון לא דרך הגרסה המקוּשה: ערך ישן כאן מייצר שתי גרסאות עם
            # אותו מספר, ואז העריכה הבאה נבנית שוב על גבי הבסיס הישן.
            existing = self._fetch_latest_version(snippet.user_id, snippet.file_name)
            # שתי שאלות נפרדות, ובכוונה. **המספור** נשאל על כל המסמכים
            # כולל אלה שבסל, אחרת שמירה בזמן שהקובץ בסל מתנגשת עם גרסה
            # שתחזור לחיים בשחזור. **הירושה** נשארת על הגרסה הפעילה
            # האחרונה, כי קובץ חדש שקיבל שם ממוחזר אינו אמור לרשת את
            # התאריך והמועדפים של קובץ אחר שנמחק.
            max_version = self._max_version_any_state(
                snippet.user_id, snippet.file_name)
            if max_version is None:
                # לא ידוע אינו אפס. כתיבה עם מספר מנוחש הייתה יוצרת גרסה
                # כפולה, ואז התוכן הישן גובר בבחירה לפי הגרסה הגבוהה —
                # כלומר אובדן שקט של מה שנשמר עכשיו. עדיף כשל גלוי.
                emit_event("db_save_aborted_unknown_version", severity="error",
                           file_name=str(snippet.file_name))
                return None
            snippet.version = max_version + 1
            if existing:
                # תאריך היצירה שייך לקובץ, לא לשורה: גרסה חדשה יורשת אותו
                # מהגרסה הקודמת, אחרת "נוצר" היה מציג את זמן העריכה האחרונה.
                snippet.created_at = inherited_created_at(snippet.created_at, existing)
                # הגרסה החדשה יורשת את המצב של הקובץ — איזושהי גרסה פעילה
                # מסומנת — אלא אם הקורא סימן מפורשות. הכלל משותף לכל שבעת
                # מסלולי הכתיבה, ונקרא מהמסד ולא מ-``existing``: ראו file_favorite.py.
                if not bool(getattr(snippet, 'is_favorite', False)):
                    inherited = favorite_fields_for_new_version(
                        self.manager.collection, snippet.user_id, snippet.file_name)
                    snippet.is_favorite = inherited['is_favorite']
                    snippet.favorited_at = inherited['favorited_at']
                # שמור סטטוס נעיצה מהגרסה הקודמת אם לא סופק מפורשות
                try:
                    prev_is_pinned = bool(existing.get('is_pinned', False))
                    if prev_is_pinned and not bool(getattr(snippet, 'is_pinned', False)):
                        snippet.is_pinned = True
                        try:
                            snippet.pinned_at = existing.get('pinned_at')
                        except Exception:
                            pass
                        try:
                            snippet.pin_order = int(existing.get('pin_order', 0) or 0)
                        except Exception:
                            snippet.pin_order = 0
                except Exception:
                    pass
            # רק גרסה חדשה של קובץ קיים היא עריכה. כשאין גרסה קודמת משאירים
            # את מה שהמודל קבע — created_at לקובץ חדש, או הערך מהגיבוי
            # בשחזור. דריסה כאן הייתה מוחקת את updated_at המשוחזר.
            if existing:
                snippet.updated_at = datetime.now(timezone.utc)
            # הוסף שדות מטא קלים למסכי רשימות כדי לא למשוך `code` רק בשביל סטטיסטיקות.
            # זה שומר תאימות למסמכים ישנים (ללא שדות אלו) ומשפר ביצועים למסמכים חדשים.
            doc = asdict(snippet)
            try:
                code_str = str(getattr(snippet, "code", "") or "")
            except Exception:
                code_str = ""
            try:
                doc["file_size"] = int(len(code_str.encode("utf-8", errors="ignore"))) if code_str else 0
            except Exception:
                doc["file_size"] = 0
            try:
                # עקביות עם מסלולי MongoDB ($split על '\n') ועם LargeFile: ספירה לפי '\n'
                doc["lines_count"] = int(len(code_str.split('\n'))) if code_str else 0
            except Exception:
                doc["lines_count"] = 0
            # זמן כתיבת השורה, ולא ``snippet.updated_at``. השניים נפרדים
            # דווקא במסלול שהכי קל לטעות בו: שחזור מגיבוי מעביר
            # ``updated_at`` היסטורי מהגיבוי, והשורה עצמה נכתבת עכשיו.
            # ההיסטוריה חייבת להישאר מסודרת לפי סדר הכתיבה בפועל, אחרת
            # גרסה 5 תוצג כמוקדמת מגרסה 4. ראו ``file_dates.version_created_at``.
            doc[VERSION_CREATED_AT_FIELD] = datetime.now(timezone.utc)
            # מתי התיאור נקבע. נגזר מהשוואה בין מה שנשמר עכשיו למה שהיה
            # בגרסה הקודמת, **ולא מועבר על ידי הקורא** — כך אין מסלול
            # כתיבה שיכול לשכוח אותו. ראו ``file_description.py``.
            #
            # ``existing`` ולא ``prev``-כלשהו: זו הגרסה הפעילה האחרונה,
            # אותה אחת שממנה נורשים כבר ``created_at`` והנעיצה.
            description_stamp = description_stamp_for_new_version(
                existing, doc.get("description"), doc.get("version")
            )
            if description_stamp is not None:
                # ``None`` פירושו "אל תכתוב את השדה". שדה חסר הוא מה
                # שמסלולי הקריאה מתרגמים לגיל ``null``, וכתיבת ``None``
                # הייתה מגיעה לאותה תוצאה בדרך ארוכה יותר.
                doc[DESCRIPTION_SET_AT_VERSION_FIELD] = description_stamp

            result = self.manager.collection.insert_one(doc)
            if result.inserted_id:
                # גרסה חדשה מייתרת את הצ'אנקים הסמנטיים של הגרסאות הקודמות.
                # שמירה כאן *אינה* מכבה את הגרסה הקודמת (``is_active`` שלה נשאר
                # True), ולכן בלי המחיקה הזו כל גרסה היסטורית נשארת מאונדקסת,
                # מתחרה על מקומות ה-ANN, ונזרקת רק בשלב מאוחר בצינור החיפוש.
                #
                # ``older_than_version`` ולא "הכל חוץ ממני": כששתי שמירות של
                # אותו קובץ חופפות, הניקוי של הגרסה הישנה יכול לרוץ **אחרי**
                # שהחדשה כבר נשמרה ולמחוק דווקא את הצ'אנקים שלה — והיא לא
                # תיבחר שוב, כי ה-worker כבר סימן אותה. ראו את ה-docstring של
                # ``delete_snippet_chunks``.
                delete_snippet_chunks(
                    snippet.user_id,
                    file_name=snippet.file_name,
                    exclude_snippet_id=result.inserted_id,
                    older_than_version=getattr(snippet, "version", None),
                )
                # אם הקובץ נעוץ, ודא שרק הגרסה החדשה נשארת נעוצה.
                # המסלול משותף עם ראוט העריכה בוובאפ — ראו
                # ``transfer_pin_to_new_version``, ובפרט למה ``updated_at``
                # אינו נכתב שם.
                if bool(doc.get("is_pinned", False)):
                    unpin_errors = transfer_pin_to_new_version(
                        self.manager.collection,
                        snippet.user_id,
                        file_name=snippet.file_name,
                        new_version_id=result.inserted_id,
                    )
                    if unpin_errors:
                        # הכשל אינו מבטל שמירה שכבר קרתה, אבל הוא גם אינו
                        # נבלע: קובץ עם שתי גרסאות נעוצות שובר את
                        # ``get_pinned_files``, ובלי האירוע הזה אין שום סימן.
                        emit_event(
                            "save_snippet_unpin_failed",
                            severity="warning",
                            user_id=int(snippet.user_id),
                            file_name=str(snippet.file_name),
                            errors=unpin_errors,
                        )
                # Invalidate user-level and file-related caches
                try:
                    cache.invalidate_user_cache(snippet.user_id)
                except Exception:
                    pass
                # עדיפות ל-ID ייחודי אם קיים; fallback לשם קובץ
                try:
                    file_identifier = str(getattr(snippet, 'id', '') or getattr(snippet, '_id', '') or '')
                except Exception:
                    file_identifier = ''
                if not file_identifier:
                    file_identifier = str(snippet.file_name)
                try:
                    cache.invalidate_file_related(file_id=file_identifier, user_id=snippet.user_id)
                except Exception:
                    pass
                from autocomplete_manager import autocomplete
                autocomplete.invalidate_cache(snippet.user_id)
                return result.inserted_id
            return None
        except Exception as e:
            emit_event("db_save_code_snippet_error", severity="error", error=str(e))
            return None

    def find_version_by_id(self, doc_id: Any, user_id: int) -> Optional[Dict]:
        """מסמך הגרסה עם ה-``_id`` הזה בדיוק — ורק אם הוא של ``user_id``.

        **בשביל מה:** לקרוא בחזרה את מה ש-:meth:`save_code_snippet_returning_id` כתב,
        כדי שתשובת השמירה תתאר את המסמך שנשמר ולא את מה שביקשו לשמור.

        - **``user_id`` הוא חלק מהשאילתה ולא בדיקה אחריה.** היום היא נקראת רק עם מזהה
          שהקוד עצמו הכניס, אבל פונקציה ציבורית שמאתרת לפי ``_id`` בלבד היא בדיוק
          המבנה שמאפשר לקורא הבא, עם מזהה שהגיע מבחוץ, להגיע למסמך של משתמש אחר.
        - **בלי קאש.** ``find_one`` ישיר על האוסף — לא ``get_latest_version``, שעטופה
          ב-``@cached``.
        - **מה-primary, במפורש** (``ReadPreference.PRIMARY``, pymongo 4.15.3,
          ``Collection.with_options``). בלי זה הקריאה יורשת את ה-read preference של
          הלקוח, ו-``readPreference`` בכתובת החיבור היה יכול להפנות אותה למשני שעוד
          לא ראה את הכתיבה.
        - ``doc_id`` משמש כמו שהוא — ה-``inserted_id`` של ה-insert — בלי המרה.

        **ערוץ הכשל:** ``None`` פירושו "אין מסמך כזה של המשתמש הזה". **שגיאת מסד נזרקת**
        ואינה נבלעת, כדי שהקורא יוכל להבדיל בין "לא נמצא" לבין "לא הצלחתי לקרוא".
        """
        # ייבוא עצל, כמו ``bson`` בראש המודול: המודול נשאר ניתן לייבוא בסביבה בלי pymongo.
        from pymongo import ReadPreference

        return self.manager.collection.with_options(
            read_preference=ReadPreference.PRIMARY
        ).find_one({"_id": doc_id, "user_id": user_id})

    # --- Favorites API ---
    def _validate_file_name(self, file_name: str) -> bool:
        try:
            if not file_name or len(file_name) > 255:
                return False
            if any(ch in file_name for ch in ['/', '\\', '<', '>', ':', '"', '|', '?', '*']):
                return False
            return True
        except Exception:
            return False

    def toggle_favorite(self, user_id: int, file_name: str) -> Optional[bool]:
        """הוספה/הסרה של קובץ מהמועדפים. מחזיר המצב החדש או None בשגיאה."""
        try:
            if not isinstance(user_id, int) or user_id <= 0 or not self._validate_file_name(file_name):
                return None
            # שליפת גרסה אחרונה (לבדיקת קיום/בעלות) ללא שימוש בדקורטור cache כדי לא לזהם קאש לפני העדכון
            snippet = None
            try:
                docs_list = getattr(self.manager.collection, 'docs')
                if isinstance(docs_list, list):
                    candidates = [d for d in docs_list if isinstance(d, dict) and d.get('user_id') == user_id and d.get('file_name') == file_name]
                    if candidates:
                        snippet = max(candidates, key=lambda d: int(d.get('version', 0) or 0))
            except Exception:
                snippet = None
            if snippet is None:
                try:
                    snippet = self.manager.collection.find_one(
                        {"user_id": user_id, "file_name": file_name, "is_active": True},
                        sort=[("version", -1)],
                    )
                except Exception:
                    snippet = None
            if not snippet or int(snippet.get("user_id", 0) or 0) != int(user_id):
                return None

            # חישוב מצב נוכחי "ברמת קובץ":
            # ייתכן שבנתונים קיימים is_favorite נשמר רק על גרסאות ישנות.
            # אם נסתכל רק על הגרסה האחרונה – נקבל לוגיקה הפוכה ("הסר" עושה "הוסף").
            curr_state = False
            try:
                docs_list = getattr(self.manager.collection, 'docs')
                if isinstance(docs_list, list):
                    candidates = [d for d in docs_list if isinstance(d, dict) and d.get('user_id') == user_id and d.get('file_name') == file_name]
                    # קובץ נחשב מועדף אם *כל גרסה שהיא* מסומנת כמועדפת
                    curr_state = any(bool(d.get('is_favorite', False)) for d in candidates)
            except Exception:
                pass
            if curr_state is False:
                try:
                    fav_q = {
                        "user_id": user_id,
                        "file_name": file_name,
                        "is_favorite": True,
                        "is_active": True,
                    }
                    try:
                        fav_doc = self.manager.collection.find_one(fav_q, {"_id": 1})
                    except TypeError:
                        fav_doc = self.manager.collection.find_one(fav_q)
                    curr_state = bool(fav_doc)
                except Exception:
                    pass
            new_state = not curr_state
            now = datetime.now(timezone.utc)
            # ``updated_at`` מציין מתי התוכן של הקובץ השתנה, וסימון מועדף
            # אינו משנה אותו. ``favorited_at`` הוא השדה שמתעד את הפעולה הזו.
            # חתימה כאן הייתה גורמת לקובץ שמעולם לא נערך להציג "עודכן"
            # (``file_was_edited``) ולקפוץ לראש "עודכן לאחרונה".
            #
            # השדות מוגדרים פעם אחת, כי הם נכתבים בשלושה מקומות: ה-``$set``
            # ושני מסלולי ה-fallback לאחסון in-memory שמתחת. שלושה עותקים
            # נפרדים היו מבטיחים שתיקון באחד לא יגיע לשניים האחרים.
            favorite_fields = {
                "is_favorite": new_state,
                "favorited_at": (now if new_state else None),
            }
            update = {"$set": dict(favorite_fields)}
            # חשוב: עדכן *כל הגרסאות* של אותו קובץ כדי למנוע מצב שבו:
            # - ישנה גרסה ישנה עם is_favorite=True
            # - הגרסה האחרונה עם is_favorite=False
            # ואז רשימת המועדפים עדיין מציגה את הקובץ, ולחיצה על "הסר" עושה "הוסף".
            query = {
                "user_id": user_id,
                "file_name": file_name,
                "is_active": True,
            }
            # עדכון באמצעות update_many אם זמין; בסביבת in-memory ייתכן שהמתודה לא קיימת
            class _UpdateResult:
                def __init__(self, matched: int = 0, modified: int = 0) -> None:
                    self.matched_count = matched
                    self.modified_count = modified

            try:
                res = self.manager.collection.update_many(query, update)
            except Exception:
                res = _UpdateResult(0, 0)
            matched = int(getattr(res, 'matched_count', 0) or 0)
            # Fallback נוסף לסביבת טסטים: עדכון ישיר של המסמך ברשימת docs אם קיימת
            if matched <= 0 and hasattr(self.manager.collection, 'docs'):
                try:
                    docs_list = getattr(self.manager.collection, 'docs')
                    candidates = [d for d in docs_list if isinstance(d, dict) and d.get('user_id') == user_id and d.get('file_name') == file_name]
                    if candidates:
                        # עדכון כל המסמכים של אותו קובץ (כל הגרסאות)
                        for d in candidates:
                            d.update(favorite_fields)
                        matched = 1
                except Exception:
                    pass
            # עדכון ישיר גם באחסון in-memory עבור סביבת טסטים (ללא קשר ל-matched)
            if hasattr(self.manager.collection, 'docs'):
                try:
                    docs_list = getattr(self.manager.collection, 'docs')
                    # עדכן את כל המסמכים של אותו קובץ כדי להבטיח עקביות בין כל הגרסאות והשליפות בסטאב
                    for d in docs_list:
                        if not isinstance(d, dict):
                            continue
                        if int(d.get('user_id', -1) or -1) != int(user_id):
                            continue
                        if str(d.get('file_name') or '') != str(file_name):
                            continue
                        d.update(favorite_fields)
                except Exception:
                    pass
            try:
                cache.invalidate_user_cache(user_id)
            except Exception:
                pass
            try:
                # אין לנו _id כאן — נשתמש ב-file_name כמזהה דטרמיניסטי למפתחות הקשורים
                cache.invalidate_file_related(file_id=str(file_name), user_id=user_id)
            except Exception:
                pass
            matched = int(getattr(res, 'matched_count', 0) or 0)
            # די בהצלחה אם יש התאמות; במקרים מסוימים modified עשוי להיות 0 (למשל אותה ערך)
            # בסביבת סטאב עדכנו ישירות ב-docs, לכן נחזיר new_state גם אם matched==0
            if matched <= 0 and not hasattr(self.manager.collection, 'docs'):
                return None
            return new_state
        except Exception as e:
            emit_event("db_toggle_favorite_error", severity="error", error=str(e))
            return None

    def get_favorites(self, user_id: int, *, language: Optional[str] = None, sort_by: str = "date", limit: int = 50) -> List[Dict]:
        """החזרת רשימת מועדפים אחרונים בגרסה האחרונה לכל קובץ."""
        try:
            # Primary fast-path for test/CI in-memory collections
            try:
                docs_list = getattr(self.manager.collection, 'docs')
                if isinstance(docs_list, list):
                    sort_by_eff = (sort_by or "date").lower()
                    sort_key_eff = {
                        "date": "favorited_at",
                        "name": "file_name",
                        "language": "programming_language",
                    }.get(sort_by_eff, "favorited_at")
                    filtered_items: List[Dict[str, Any]] = []
                    for d in docs_list:
                        if not isinstance(d, dict):
                            continue
                        if int(d.get('user_id', -1) or -1) != int(user_id):
                            continue
                        if not bool(d.get('is_favorite', False)):
                            continue
                        if d.get('is_active') is False:
                            continue
                        if language and str(d.get('programming_language') or '').lower() != str(language).lower():
                            continue
                        filtered_items.append(d)
                    latest_by_name: Dict[str, Dict[str, Any]] = {}
                    for d in filtered_items:
                        name = str(d.get('file_name') or '')
                        prev = latest_by_name.get(name)
                        if prev is None or int(d.get('version', 0) or 0) > int(prev.get('version', 0) or 0):
                            latest_by_name[name] = d
                    items = list(latest_by_name.values())
                    def _key(d: Dict[str, Any]):
                        val = d.get(sort_key_eff)
                        return (val is None, val)
                    items.sort(key=_key, reverse=(sort_key_eff == 'favorited_at'))
                    items = items[: max(1, int(limit or 50))]
                    results_out: List[Dict[str, Any]] = []
                    for d in items:
                        results_out.append({
                            '_id': d.get('_id'),
                            'file_name': d.get('file_name'),
                            'programming_language': d.get('programming_language'),
                            'tags': d.get('tags'),
                            'description': d.get('description'),
                            'favorited_at': d.get('favorited_at'),
                            'updated_at': d.get('updated_at'),
                            'code': d.get('code'),
                        })
                    return results_out
            except Exception:
                pass
            sort_by = (sort_by or "date").lower()
            sort_options = {
                "date": ("favorited_at", -1),
                "name": ("file_name", 1),
                "language": ("programming_language", 1),
            }
            sort_key, sort_dir = sort_options.get(sort_by, ("favorited_at", -1))
            match: Dict[str, Any] = {"user_id": user_id, "is_favorite": True, "is_active": True}
            if language:
                match["programming_language"] = language
            # ``code`` הוא חלק מהתשובה — הייצוא של המועדפים בבוט שומר אותו — ולכן שני שלבים
            # (``_latest_per_file_rows``): המיון מחזיק מזהה ושדה מיון, והקוד נשלף אחריו, רק לדף.
            rows = self._latest_per_file_rows(
                match,
                sort={sort_key: sort_dir},
                limit=max(1, int(limit or 50)),
                projection={"_id": 1, "file_name": 1, "programming_language": 1, "tags": 1, "description": 1, "favorited_at": 1, "updated_at": 1, "code": 1},
            )
            if rows:
                return rows
            # Fallback לפייתון עבור סביבות סטאב/טסט
            try:
                docs_list = getattr(self.manager.collection, 'docs')
                if isinstance(docs_list, list):
                    filtered_items: List[Dict[str, Any]] = []
                    for d in docs_list:
                        if not isinstance(d, dict):
                            continue
                        if int(d.get('user_id', -1) or -1) != int(user_id):
                            continue
                        if not bool(d.get('is_favorite', False)):
                            continue
                        ia = d.get('is_active')
                        if ia is False:
                            continue
                        if language and str(d.get('programming_language') or '').lower() != str(language).lower():
                            continue
                        filtered_items.append(d)
                    # אחרון לכל שם קובץ
                    latest_by_name: Dict[str, Dict[str, Any]] = {}
                    for d in filtered_items:
                        name = str(d.get('file_name') or '')
                        prev = latest_by_name.get(name)
                        if prev is None or int(d.get('version', 0) or 0) > int(prev.get('version', 0) or 0):
                            latest_by_name[name] = d
                    items = list(latest_by_name.values())
                    # מיון
                    def _key(d: Dict[str, Any]):
                        val = d.get(sort_key)
                        return (val is None, val)
                    items.sort(key=_key, reverse=(sort_dir < 0))
                    # תיחום
                    items = items[: max(1, int(limit or 50))]
                    # הקרנה
                    results_out: List[Dict[str, Any]] = []
                    for d in items:
                        results_out.append({
                            '_id': d.get('_id'),
                            'file_name': d.get('file_name'),
                            'programming_language': d.get('programming_language'),
                            'tags': d.get('tags'),
                            'description': d.get('description'),
                            'favorited_at': d.get('favorited_at'),
                            'updated_at': d.get('updated_at'),
                            'code': d.get('code'),
                        })
                    return results_out
            except Exception:
                pass
            return []
        except Exception as e:
            emit_event("db_get_favorites_error", severity="error", error=str(e))
            return []

    def get_favorites_count(self, user_id: int) -> int:
        """ספירת מספר שמות הקבצים הייחודיים המסומנים כמועדפים, פעילים בלבד.

        נספר distinct לפי file_name אחרי סינון ל-user_id, is_favorite=True, ומניעת is_active=False.
        """
        try:
            # Primary fast-path for test/CI in-memory collections
            try:
                docs_list = getattr(self.manager.collection, 'docs', None)
                if isinstance(docs_list, list):
                    names = set()
                    for d in docs_list:
                        if not isinstance(d, dict):
                            continue
                        if int(d.get('user_id', -1) or -1) != int(user_id):
                            continue
                        if not bool(d.get('is_favorite', False)):
                            continue
                        if d.get('is_active') is False:
                            continue
                        names.add(str(d.get('file_name') or ''))
                    return len(names)
            except Exception:
                pass
            match = {
                "user_id": user_id,
                "is_favorite": True,
                "is_active": True,
            }
            pipeline = [
                {"$match": match},
                {"$group": {"_id": "$file_name"}},
                {"$count": "count"},
            ]
            try:
                res = list(self.manager.collection.aggregate(pipeline, allowDiskUse=True))
            except Exception:
                res = []
            if res and isinstance(res[0], dict):
                try:
                    return int(res[0].get("count", 0) or 0)
                except Exception:
                    pass
            # Fallback: אם $count לא נתמך/נכשל — ספר ידנית את כמות הפריטים הייחודיים
            try:
                docs_list = getattr(self.manager.collection, 'docs', None)
                if isinstance(docs_list, list):
                    names = set()
                    for d in docs_list:
                        if not isinstance(d, dict):
                            continue
                        if int(d.get('user_id', -1) or -1) != int(user_id):
                            continue
                        if not bool(d.get('is_favorite', False)):
                            continue
                        ia = d.get('is_active')
                        if ia is False:
                            continue
                        names.add(str(d.get('file_name') or ''))
                    return len(names)
                # אם אין docs-list, נסה שוב aggregate בלי $count
                pipeline2 = [
                    {"$match": match},
                    {"$group": {"_id": "$file_name"}},
                ]
                rows = list(self.manager.collection.aggregate(pipeline2, allowDiskUse=True))
                # ספירה בטוחה: רק פריטים דיקט עם מפתח _id נחשבים
                return len([r for r in rows if isinstance(r, dict) and ("_id" in r)])
            except Exception:
                return 0
        except Exception as e:
            emit_event("db_get_favorites_count_error", severity="error", error=str(e))
            return 0

    def is_favorite(self, user_id: int, file_name: str) -> bool:
        try:
            # קובץ נחשב מועדף אם קיימת *איזושהי* גרסה פעילה מסומנת is_favorite=True
            try:
                docs_list = getattr(self.manager.collection, 'docs', None)
                if isinstance(docs_list, list):
                    for d in docs_list:
                        if not isinstance(d, dict):
                            continue
                        if int(d.get('user_id', -1) or -1) != int(user_id):
                            continue
                        if str(d.get('file_name') or '') != str(file_name):
                            continue
                        if d.get('is_active') is False:
                            continue
                        if bool(d.get('is_favorite', False)):
                            return True
                    return False
            except Exception:
                pass
            q = {
                "user_id": user_id,
                "file_name": file_name,
                "is_favorite": True,
                "is_active": True,
            }
            try:
                doc = self.manager.collection.find_one(q, {"_id": 1})
            except TypeError:
                doc = self.manager.collection.find_one(q)
            return bool(doc)
        except Exception as e:
            emit_event("db_is_favorite_error", severity="error", error=str(e))
            return False

    def save_file(self, user_id: int, file_name: str, code: str, programming_language: str, extra_tags: Optional[List[str]] = None) -> bool:
        # Preserve existing description and tags when creating a new version during edits
        # מהמסד ולא דרך ``get_latest_version``: מה שנקרא כאן **נכתב** לגרסה
        # החדשה, והגרסה המקוּשה יכולה להיות ישנה — תיאור או תגיות ששונו בוובאפ
        # היו חוזרים לקדמותם בשמירה הבאה מהבוט. זה החוזה שכתוב ב-docstring של
        # ``get_latest_version``, ואותו לקח כמו ב-``tests/test_edit_file_accumulates.py``.
        try:
            existing = self._fetch_latest_version(user_id, file_name)
        except Exception:
            existing = None
        prev_description = ""
        prev_tags: List[str] = []
        if isinstance(existing, dict) and existing:
            try:
                prev_description = (existing.get('description') or "")
            except Exception:
                prev_description = ""
            try:
                prev_tags = list(existing.get('tags') or [])
            except Exception:
                prev_tags = []
        # Merge tags with special handling for repo:* —
        # keep exactly one repo tag: prefer the last from extra_tags if present, otherwise keep the existing one
        merged_tags: List[str] = []
        try:
            prev_list: List[str] = list(prev_tags or [])
            extra_list: List[str] = list(extra_tags or [])

            # Split previous tags
            prev_non_repo: List[str] = []
            prev_repo: List[str] = []
            for tag in prev_list:
                if not isinstance(tag, str):
                    continue
                ts = tag.strip()
                if not ts:
                    continue
                if ts.lower().startswith('repo:'):
                    prev_repo.append(ts)
                else:
                    if ts not in prev_non_repo:
                        prev_non_repo.append(ts)

            # Split extra tags
            extra_non_repo: List[str] = []
            extra_repo: List[str] = []
            for tag in extra_list:
                if not isinstance(tag, str):
                    continue
                ts = tag.strip()
                if not ts:
                    continue
                if ts.lower().startswith('repo:'):
                    extra_repo.append(ts)
                else:
                    if ts not in extra_non_repo:
                        extra_non_repo.append(ts)

            # Compose non-repo tags: previous + extra (deduplicated, order preserved)
            composed_non_repo: List[str] = []
            for ts in prev_non_repo + extra_non_repo:
                if ts not in composed_non_repo:
                    composed_non_repo.append(ts)

            # Choose repo tag: prefer extra last, else keep existing last
            chosen_repo = extra_repo[-1] if extra_repo else (prev_repo[-1] if prev_repo else None)
            merged_tags = composed_non_repo + ([chosen_repo] if chosen_repo else [])
        except Exception:
            # Fallback: keep previous tags as-is on error
            try:
                merged_tags = list(prev_tags or [])
            except Exception:
                merged_tags = []
        # אין כאן סימון מועדף, במכוון: ``save_code_snippet`` מחיל את הכלל
        # המשותף של file_favorite.py, שמצב המועדף הוא של הקובץ ולא של גרסה.
        # עותק של הכלל שישב כאן קרא את ``existing`` דרך הקאש, והחזיר לחיים
        # סימון שכבר הוסר אם השמירה הגיעה לפני שהקאש פג.
        snippet = CodeSnippet(
            user_id=user_id,
            file_name=file_name,
            code=code,
            programming_language=programming_language,
            description=prev_description,
            tags=merged_tags,
        )
        return self.save_code_snippet(snippet)

    @cached(expire_seconds=180, key_prefix="latest_version")
    def get_latest_version(self, user_id: int, file_name: str) -> Optional[Dict]:
        """הגרסה האחרונה של קובץ, דרך קאש קצר.

        לקריאה בלבד. מי שצריך ערך טרי — למשל חישוב מספר הגרסה הבאה — חייב
        לקרוא ל-``_fetch_latest_version`` ישירות.
        """
        return self._fetch_latest_version(user_id, file_name)

    @_instrument_db("db.get_latest_version")
    def _max_version_any_state(self, user_id: int, file_name: str) -> Optional[int]:
        """מספר הגרסה הגבוה ביותר לקובץ — **כולל מסמכים בסל המיחזור**.

        מספר גרסה חייב להיות ייחודי לכל ``(user_id, file_name)`` בלי קשר
        ל-``is_active``, כי מחיקה רכה אינה מוחקת: המסמכים נשארים ויכולים
        לחזור לחיים בשחזור מהסל.

        בלי זה, שמירה בזמן שהקובץ בסל לא רואה את הגרסאות המחוקות ומקבלת
        ``version = 1``; שחזור מהסל מחזיר את הישנות, ואז הבחירה לפי הגרסה
        הגבוהה ביותר נותנת לתוכן **הישן** לגבור על מה שנשמר אחריו.

        **החוזה:** ``0`` כשאין אף מסמך (ואז ``+1`` נותן גרסה 1), ו-``None``
        כשלא הצלחנו לברר. ההבחנה אינה קוסמטית: ``0`` בכשל היה נותן
        ``version = 1`` בזמן שהגרסה הפעילה היא 5 — מספר כפול, ואז התוכן
        הישן גובר בבחירה לפי הגרסה הגבוהה. כלומר בדיוק הבאג שהפונקציה
        נכתבה כדי למנוע. הקורא מכריע מה לעשות עם ``None``.
        """
        try:
            docs_list = getattr(self.manager.collection, 'docs', None)
            if isinstance(docs_list, list):
                versions = [
                    int(d.get('version', 0) or 0) for d in docs_list
                    if isinstance(d, dict)
                    and d.get('user_id') == user_id
                    and d.get('file_name') == file_name
                ]
                if versions:
                    return max(versions)
                return 0
        except Exception:
            pass
        try:
            # היטלה ל-``version`` בלבד: בלעדיה השאילתה מושכת את המסמך
            # המלא **כולל** ``code`` בכל שמירה, רק כדי לקרוא מספר אחד.
            doc = self.manager.collection.find_one(
                {"user_id": user_id, "file_name": file_name},
                {"version": 1},
                sort=[("version", -1)],
            )
            return int((doc or {}).get('version', 0) or 0)
        except Exception as e:
            emit_event("db_max_version_error", severity="error", error=str(e))
            return None

    @staticmethod
    def _latest_by_name_filter(user_id: int, file_name: str) -> Dict[str, Any]:
        """מי מועמד להיות "הגרסה האחרונה" של שם — המסנן של :meth:`_fetch_latest_version`
        ושל :meth:`_fetch_latest_version_ids`, במקום אחד, כדי ששתי השאילתות יענו על אותה שאלה."""
        return {"user_id": user_id, "file_name": file_name, **ACTIVE_VERSION_FILTER}

    @staticmethod
    def _in_memory_latest_order(docs_list: List[Any], user_id: int, file_name: str) -> List[Dict]:
        """הסדר של :data:`_LATEST_BY_NAME_SORT` על אוסף בזיכרון (טסטים) — אותו מסנן ואותו מיון.

        ``sorted`` יציב גם עם ``reverse=True``, ולכן בין מסמכים עם אותו ``version`` נשמר סדר
        ההכנסה, והראשון הוא בדיוק מה ש-``max`` החזיר כאן עד היום.
        """
        candidates = [
            d for d in docs_list
            if isinstance(d, dict)
            and d.get('user_id') == user_id
            and d.get('file_name') == file_name
            and is_active_version(d)
        ]
        return sorted(candidates, key=lambda d: int(d.get('version', 0) or 0), reverse=True)

    def _fetch_latest_version_ids(self, user_id: int, file_name: str) -> Optional[List[Dict]]:
        """ראש הסדר של הקריאה לפי שם — עד **שני** מסמכים, ``_id`` ו-``version`` בלבד — מה-primary ובלי קאש.

        **בשביל מה:** ``file.is_latest`` ב-MCP (``_is_latest_field`` ב-``mcp_server/backend.py``)
        צריך לדעת איזה מסמך הקריאה לפי השם מחזירה, ולא את התוכן שלו. :meth:`_fetch_latest_version`
        מושך את המסמך כולו — עד ``MAX_CODE_SIZE`` תווים — רק כדי שישוו לו ``_id``.

        - **אותו מסנן ואותו מיון של** :meth:`_fetch_latest_version`: :meth:`_latest_by_name_filter`
          ו-:data:`_LATEST_BY_NAME_SORT`, ובאוסף בזיכרון :meth:`_in_memory_latest_order`.
        - **שניים ולא אחד:** המיון הוא לפי ``version`` בלבד, ובשני מסמכים פעילים עם אותו מספר
          עליון לא מוגדר איזה מהם הקריאה לפי שם מחזירה. השני הוא מה שמראה לקורא שיש תיקו.
          שובר שוויון בשאילתה עצמה (``LATEST_VERSION_SORT_BY``) אינו נתמך באינדקס
          ``idx_snippets_latest_version``, שאין בו ``_id``: כל קריאה לפי שם הייתה שולפת את כל
          הגרסאות של הקובץ כדי למיין אותן.
        - **מה-primary, במפורש** (``ReadPreference.PRIMARY``, pymongo 4.15.3,
          ``Collection.with_options``), כמו :meth:`find_version_by_id`: ``readPreference`` בכתובת
          החיבור היה יכול להפנות את השאלה "מי האחרונה" למשני שעוד לא ראה את השמירה האחרונה.
        - ``find(filter, projection, sort=..., limit=2)`` — הפרמטרים של ``Cursor`` ב-pymongo 4.15.3.

        **ערוץ הכשל:** ``[]`` — אין גרסה פעילה בשם הזה. ``None`` — השאילתה נכשלה בשגיאת מסד
        (``PyMongoError``), ונרשם ``db_get_latest_version_error`` עם ``stage="latest_ids"``.
        חריגה אחרת היא באג, ועולה הלאה.
        """
        docs_list = getattr(self.manager.collection, 'docs', None)
        if isinstance(docs_list, list):
            ordered = self._in_memory_latest_order(docs_list, user_id, file_name)
            return [{"_id": d.get("_id"), "version": d.get("version")} for d in ordered[:2]]
        # ייבוא עצל, כמו ב-``find_version_by_id``: המודול נשאר ניתן לייבוא בלי pymongo.
        from pymongo import ReadPreference
        from pymongo.errors import PyMongoError

        try:
            return list(
                self.manager.collection.with_options(read_preference=ReadPreference.PRIMARY).find(
                    self._latest_by_name_filter(user_id, file_name),
                    {"_id": 1, "version": 1},
                    sort=_LATEST_BY_NAME_SORT,
                    limit=2,
                )
            )
        except PyMongoError as e:
            emit_event("db_get_latest_version_error", severity="error", error=str(e), stage="latest_ids")
            return None

    def _fetch_latest_version(
        self, user_id: int, file_name: str, *, raise_on_error: bool = False
    ) -> Optional[Dict]:
        """קריאה ישירה מה-DB, בלי קאש.

        מספר גרסה הוא בדיוק סוג הנתון שאסור לקחת מקאש: ערך ישן מייצר שתי
        גרסאות עם אותו מספר, והקובץ הפעיל נבחר לפי המספר הגבוה ביותר.

        **ערוץ הכשל.** בכל מקרה נרשם אירוע ``db_get_latest_version_error``. כברירת מחדל
        הפונקציה מחזירה אז ``None`` — אותו ערך כמו לקובץ שאינו קיים — וכך נשארים הגטר
        המקוּש ושאר הקוראים הוותיקים. עם ``raise_on_error=True`` החריגה עולה הלאה כמו
        שהיא (``PyMongoError`` מהשאילתה), ו-``None`` אומר רק "אין קובץ כזה". מסלול שכותב
        או מחליט לפי התשובה ("השם תפוס") צריך את המצב הזה: אצלו כשל שנקרא כ"אין" הוא
        הרשאה לכתוב בשם תפוס.
        """
        failure: Optional[Exception] = None
        try:
            # Fast-path for in-memory collections in tests
            docs_list = getattr(self.manager.collection, 'docs', None)
            if isinstance(docs_list, list):
                try:
                    # אותו מסנן ואותו מיון כמו השאילתה למטה (``_in_memory_latest_order``). עד
                    # #3649 המסלול הזה לא סינן ``is_active``, והחזיר גרסה שבסל כ"אחרונה" —
                    # הטסטים ראו קובץ אחר מהייצור.
                    ordered = self._in_memory_latest_order(docs_list, user_id, file_name)
                    if ordered:
                        return dict(ordered[0])
                except Exception as e:
                    # Emit and proceed to DB fallback to keep behavior consistent
                    emit_event("db_get_latest_version_error", severity="error", error=str(e), stage="fast_path")

            # DB fallback
            try:
                return self.manager.collection.find_one(
                    self._latest_by_name_filter(user_id, file_name),
                    sort=_LATEST_BY_NAME_SORT,
                )
            except Exception as e:
                emit_event("db_get_latest_version_error", severity="error", error=str(e), stage="db_fallback")
                failure = e
        except Exception as e:
            emit_event("db_get_latest_version_error", severity="error", error=str(e), stage="outer")
            failure = e
        # מחוץ ל-``try`` החיצוני: זריקה מתוך הפנימי הייתה נתפסת בו ונרשמת פעם שנייה.
        if raise_on_error and failure is not None:
            raise failure
        return None

    def get_file(self, user_id: int, file_name: str) -> Optional[Dict]:
        try:
            return self.manager.collection.find_one(
                {"user_id": user_id, "file_name": file_name, "is_active": True},
                sort=[("version", -1)],
            )
        except Exception as e:
            emit_event("db_get_file_error", severity="error", error=str(e))
            return None

    @_instrument_db("db.get_all_versions")
    def get_all_versions(self, user_id: int, file_name: str) -> List[Dict]:
        try:
            return list(self.manager.collection.find(
                {"user_id": user_id, "file_name": file_name, "is_active": True},
                sort=[("version", -1)],
            ))
        except Exception as e:
            emit_event("db_get_all_versions_error", severity="error", error=str(e))
            return []

    def get_version(self, user_id: int, file_name: str, version: int) -> Optional[Dict]:
        try:
            return self.manager.collection.find_one(
                {"user_id": user_id, "file_name": file_name, "version": version, "is_active": True}
            )
        except Exception as e:
            emit_event("db_get_version_error", severity="error", error=str(e), file_name=file_name, version=int(version))
            return None

    @cached(expire_seconds=120, key_prefix="user_files")
    def get_user_files(
        self,
        user_id: int,
        limit: int = 50,
        *,
        skip: int = 0,
        projection: Optional[Dict[str, int]] = None,
        raise_on_error: bool = False,
    ) -> List[Dict]:
        """הגרסה האחרונה של כל קובץ של המשתמש, דרך קאש קצר — ``_fetch_user_files`` בלי הקאש.

        לתצוגה בלבד, כמו ``get_latest_version``. מסלול שמוחק או כותב לפי הרשימה קורא
        ל-``_fetch_user_files``: קובץ שנוצר בוובאפ אחרי שהרשימה נכנסה לקאש אינו בה עד
        שהקאש פג, וכתיבה לפיה מדלגת עליו בלי שום סימן.

        ``raise_on_error`` עובר כמו שהוא ל-``_fetch_user_files``. עם ``True`` כשל זורק, ולכן
        גם לא נכנס לקאש: ``cached`` שומר רק ערך שחזר. הוא חלק מהמפתח של הקאש, כך שרשימה
        שנשמרה בלעדיו לא מוגשת למי שביקש אותו. החיפוש בוובאפ קורא כך (``_iter_user_file_pages``
        ב-``search_engine.py``), כדי שמסד שנכשל ייגמר בהודעת שגיאה ולא ב"לא נמצאו תוצאות".
        """
        return self._fetch_user_files(
            user_id, limit, skip=skip, projection=projection, raise_on_error=raise_on_error
        )

    @traced("db.get_user_files")
    @_instrument_db("db.get_user_files")
    def _fetch_user_files(
        self,
        user_id: int,
        limit: int = 50,
        *,
        skip: int = 0,
        projection: Optional[Dict[str, int]] = None,
        raise_on_error: bool = False,
    ) -> List[Dict]:
        """החזרת גרסה אחרונה לכל `file_name` של המשתמש עם תמיכה בעימוד והקרנה — ישירות מה-DB, בלי קאש.

        - limit: מספר פריטים מקסימלי להחזרה.
        - skip: דילוג על מספר פריטים לאחר קיבוץ לפי `file_name` (עימוד אמיתי).
        - projection: מילון שדות להחזרה (1/0). אם לא סופק, יוחזר המסמך המלא.

        **ערוץ הכשל** — כמו ב-``_fetch_latest_version``: בכל מקרה נרשם אירוע
        ``db_get_user_files_error``. כברירת מחדל מוחזר אז ``[]``, אותו ערך כמו למשתמש בלי
        קבצים. עם ``raise_on_error=True`` החריגה עולה הלאה, ו-``[]`` אומר רק "אין קבצים" —
        מה שמסלול שמוחק לפי הרשימה צריך.
        """
        try:
            eff_limit = max(1, int(limit or 50))
            eff_skip = max(0, int(skip or 0))
            try:
                attrs: Dict[str, Any] = {
                    "user_id_hash": _hash_identifier(user_id),
                    "limit": eff_limit,
                    "skip": eff_skip,
                    "projection": bool(projection),
                }
                set_current_span_attributes(attrs)
            except Exception:
                pass
            # הקרנה: ראו ``_latest_version_projection_stage`` — אותו היגיון
            # משמש גם את ``get_latest_versions_by_names``. היא יושבת **לפני** המיון
            # (``_latest_per_file_page``), והגיבוי ל-Drive, שמבקש ``code``, עובר בשני שלבים.
            with track_performance("db_get_user_files"):
                rows = self._latest_per_file_rows(
                    {"user_id": user_id, "is_active": True},
                    sort={"updated_at": -1},
                    limit=eff_limit,
                    skip=eff_skip,
                    projection=_latest_version_projection_stage(projection)["$project"],
                )
            try:
                set_current_span_attributes({"results_count": int(len(rows))})
            except Exception:
                pass
            return rows
        except Exception as e:
            emit_event("db_get_user_files_error", severity="error", error=str(e))
            if raise_on_error:
                raise
            return []

    def _latest_per_file_rows(
        self,
        match: Dict[str, Any],
        *,
        sort: Dict[str, int],
        limit: int,
        skip: int = 0,
        projection: Dict[str, Any],
    ) -> List[Dict]:
        """הדף של "הגרסה האחרונה לכל קובץ", בלי שהמיון יחזיק שדה כבד — **גם כשהתשובה מביאה אותו**.

        היטלה בלי שדה כבד: צינור אחד (``_latest_per_file_page``). היטלה שמביאה שדה כבד — הגיבוי
        ל-Drive מבקש ``code`` לכל הקבצים, ו-``get_favorites`` מחזיר אותו — עוברת בשני שלבים, כמו
        ``_iter_latest_by_name``: **מי** — אותו צינור, עם ``_id`` ושדות המיון בלבד; **מה** —
        ``find`` לפי ``_id``, עם ההיטלה המלאה. כך המיון מחזיק מזהה ותאריך לכל קובץ, ולא את הקוד שלו.
        זה נכון לשני המיונים רק מאז שב-``match`` שאינו מתקפל ההיטלה צמודה ל-``$match``
        (``_latest_per_file_page``, מסלול 2): עד אז, במועדפים, המיון שבוחר את הגרסה האחרונה קיבל את
        הגרסאות מלאות בכל פעם שמונגו בחרה ב-``user_favorite``.

        הסדר הוא של שלב א: ``find`` עם ``$in`` אינו מבטיח סדר, ולכן התוצאות מסודרות לפי רשימת
        המזהים. ``match`` חל שוב בשלב ב, ולכן מסמך שהפסיק להתאים בין השלבים — נמחק, או הוסר
        מהמועדפים — פשוט לא יחזור.

        **ערוץ הכשל: זריקה.** כל קורא עוטף כמו שעטף את הצינור שהיה לו.
        """
        coll = self.manager.collection
        if not _carries_heavy_fields(projection):
            return list(coll.aggregate(
                _latest_per_file_page(match, sort=sort, limit=limit, skip=skip, projection=projection),
                allowDiskUse=True,
            ))
        heads = coll.aggregate(
            _latest_per_file_page(match, sort=sort, limit=limit, skip=skip,
                                  projection={key: 1 for key in sort}),
            allowDiskUse=True,
        )
        ids = [head["_id"] for head in heads if isinstance(head, dict) and head.get("_id") is not None]
        if not ids:
            return []
        found = {doc.get("_id"): doc for doc in coll.find({**match, "_id": {"$in": ids}}, dict(projection))}
        return [found[doc_id] for doc_id in ids if doc_id in found]

    @traced("db.get_latest_versions_by_names")
    @_instrument_db("db.get_latest_versions_by_names")
    def get_latest_versions_by_names(
        self,
        user_id: int,
        file_names: List[str],
        *,
        projection: Optional[Dict[str, int]] = None,
        chunk_size: int = 250,
    ) -> Dict[str, Dict]:
        """הגרסה האחרונה של **כמה** קבצים, בשליפה אחת למנה.

        נולדה מחיפוש שלקח 191.7 שניות: ``search_engine`` שלף כל קובץ מתאים
        בשאילתה נפרדת, וכל שליפה כזו היא שלוש קפיצות רשת (GET ל-Redis,
        ``find_one`` בלי היטלה, SETEX). על 745 קבצים זה 745 סיבובים כדי
        להחזיר עשר תוצאות, כי ``limit`` מוחל רק בסוף.

        הצינור זהה בצורתו ל-``get_user_files``, פלוס ``$in``. נמדד מול
        הקלאסטר: ``DISTINCT_SCAN`` על ``idx_snippets_latest_version``
        (``user_id, is_active, file_name, version↓``), בלי מיון חוסם
        ובדיוק מסמך אחד לכל שם.

        **``chunk_size`` הוא בקרת סיבובי רשת, לא בקרת תוכנית.** נמדד
        ב-``explain`` מול הקלאסטר עם **250 שמות** (לא 200): התוכנית נשארה
        ``DISTINCT_SCAN`` ו-``maxScansToExplodeReached`` נשאר ``false``.
        הסף שמגביל פיצוק ``$in`` לסריקות ממוינות נפרדות אינו הכובל כאן, כי
        ``DISTINCT_SCAN`` מטפלת בגבולות ה-``$in`` ישירות. האילוץ האמיתי הוא
        גודל פקודת ה-BSON, ו-745 שמות הם ~37KB מול תקרה של 16MB.

        מכיוון שהעלות הדומיננטית היא הסיבוב עצמו ולא זמן השרת, **מנה גדולה
        עדיפה**. 250 הוא הגודל הגדול ביותר שנמדד בפועל; מעליו לא נמדד.

        **אין ``@cached`` כאן, במכוון.** מפתח שנגזר מרשימת מאות שמות אינו
        חוזר על עצמו, והקאש הוא חלק מהעלות שהמתודה הזו נועדה להסיר.

        ⚠️ **המתודה אינה בולעת חריגות**, בשונה מ-``get_user_files``. הקורא
        היחיד הוא מסלול החיפוש, ושם נפילה-לאחור על כשל הייתה חוזרת לשליפה
        קובץ-קובץ — כלומר מחזירה את 191 השניות ומחזיקה worker תפוס שלוש
        דקות. כשל מהיר ומדווח עדיף; ``AdvancedSearchEngine.search`` כבר
        עוטפת, ובוובאפ, שקורא לה עם ``raise_on_error=True``, הכשל נגמר
        בהודעת שגיאה למשתמש.

        :returns: מיפוי ``{file_name: doc}``. שם שאין לו גרסה פעילה פשוט
            נעדר מהמיפוי, בדיוק כמו ``None`` מ-``get_latest_version``.
        """
        names = [n for n in dict.fromkeys(file_names or []) if n]
        if not names:
            return {}

        step = max(1, int(chunk_size or 250))
        try:
            set_current_span_attributes({
                "user_id_hash": _hash_identifier(user_id),
                "names_count": len(names),
                "chunk_size": step,
            })
        except Exception:
            pass

        out: Dict[str, Dict] = {}
        with track_performance("db_get_latest_versions_by_names"):
            for start in range(0, len(names), step):
                chunk = names[start:start + step]
                pipeline: List[Dict[str, Any]] = [
                    {"$match": {
                        "user_id": user_id,
                        "is_active": True,
                        "file_name": {"$in": chunk},
                    }},
                    {"$sort": {"file_name": 1, "version": -1}},
                    {"$group": {"_id": "$file_name", "latest": {"$first": "$$ROOT"}}},
                    {"$replaceRoot": {"newRoot": "$latest"}},
                ]
                pipeline.append(_latest_version_projection_stage(projection))
                for doc in self.manager.collection.aggregate(pipeline, allowDiskUse=True):
                    name = doc.get("file_name")
                    if name:
                        out[name] = doc
        return out

    def iter_latest_active_snippets(
        self,
        user_id: int,
        *,
        projection: Dict[str, Any],
        chunk_size: int = 250,
    ) -> Iterator[Dict]:
        """הגרסה האחרונה של כל קובץ קוד של המשתמש, **עם התוכן**, מסמך אחר מסמך — לייצוא (הגיבוי האישי).

        "האחרונה" לפי ``LATEST_VERSION_SORT_BY`` (``file_versions.py``), הכלל של רשימת הקבצים בוובאפ: הגיבוי שומר את הגרסה שהמשתמש רואה. שובר השוויון אינו תיאורטי — ב-17.10.2026 היה בפרודקשן קובץ עם חמש גרסאות פעילות באותו ``version``. הצינור הקודם של הגיבוי לקח ``$first`` אחרי מיון לפי ``version`` בלבד, ובקובץ כזה יכול היה לגבות גרסה אחרת מזו שברשימה.

        **שני שלבים, ובכוונה** — ראו ``_iter_latest_by_name``.

        **מה זה מחליף.** הצינור הקודם מיין בסופו את המסמכים **המלאים**, עם הקוד, לפי ``file_name``. מיון כזה חוסם בזיכרון, ובאשכול Flex תקרת המיון היא 33,554,432 בתים ו-``allowDiskUse`` לא חל (ראו ``_latest_version_per_file_stages`` ב-``webapp/app.py``, ו-``BY-STACK/mongodb.md`` דפוס 5 ב-amir-bug-patterns). נמדד ב-``explain`` על האשכול, ב-17.10.2026: 20,885,063 בתים במיון למשתמש הראשי (``totalDataSizeSortedBytesEstimate``), כ-62% מהתקרה. מעבר לה הצינור נכשל בשגיאה 292, והגיבוי היה חוזר ריק.
        """
        return self._iter_latest_by_name(
            self.manager.collection,
            user_id,
            sort_by=LATEST_VERSION_SORT_BY,
            projection=projection,
            chunk_size=chunk_size,
        )

    def iter_latest_active_large_files(
        self,
        user_id: int,
        *,
        projection: Dict[str, Any],
        chunk_size: int = 250,
    ) -> Iterator[Dict]:
        """כל קובץ גדול פעיל של המשתמש, **עם התוכן**, מסמך אחר מסמך — לייצוא (הגיבוי האישי).

        ב-``large_files`` אין גרסאות: ``save_large_file`` מכבה את המסמך הקודם ואז מכניס חדש. אבל זה קורה בקוד ולא במסד — אין אינדקס ייחודי שמונע שני מסמכים פעילים באותו שם, ושתי שמירות מקבילות יכולות להשאיר שניים (``bugbot-rules/single-active-invariant-in-code.md``). לכן גם כאן בוחרים אחד לכל שם, במפורש: ה-``_id`` הגבוה, כלומר ההכנסה האחרונה. ב-17.10.2026 לא היה בפרודקשן אף שם עם שני מסמכים פעילים.

        **מה זה מחליף.** ``get_user_large_files`` ואחריו ``get_large_file`` לכל קובץ: שאילתה לכל קובץ, ושתי הפונקציות מחזירות ריק בכשל — כך שקובץ שהשליפה שלו נכשלה נכתב לגיבוי בלי תוכן, והגיבוי דווח כהצלחה.
        """
        return self._iter_latest_by_name(
            self.manager.large_files_collection,
            user_id,
            sort_by={"_id": -1},
            projection=projection,
            chunk_size=chunk_size,
        )

    @staticmethod
    def _iter_latest_by_name(
        collection: Any,
        user_id: int,
        *,
        sort_by: Dict[str, int],
        projection: Dict[str, Any],
        chunk_size: int,
    ) -> Iterator[Dict]:
        """מסמך פעיל אחד לכל ``file_name`` — הראשון לפי ``sort_by`` — עם ``projection``, בלי להחזיק את כולם בזיכרון.

        **שלב א — מי.** צינור שבוחר לכל ``file_name`` את ה-``_id`` של המסמך הראשון לפי ``sort_by``. ההיטלה צמודה ל-``$match`` ומשאירה רק את ``file_name`` ואת שדות ``sort_by``, ו-``$top`` שומר לכל שם מזהה אחד בלבד. ``$group`` הוא שלב חוסם עם תקרה של 100MB (תיעוד ``$group``, סעיף Memory Restrictions), אבל מה שהוא מחזיק כאן הוא שם ומזהה לכל קובץ, ולא תוכן. נמדד ב-``explain`` על האשכול, ב-17.10.2026, למשתמש הראשי: 836 קבצים מתוך 1,325 גרסאות פעילות, 19ms, בלי ``usedDisk``. המחיר: השרת קורא את **כל** הגרסאות הפעילות (``docBytesRead`` 66,994,668), כי ``_id`` אינו באינדקס — אותו מחיר שצינור רשימת הקבצים בוובאפ (``_latest_version_per_file_stages``) משלם. הצינור הקודם קרא דרך ``DISTINCT_SCAN`` רק את הגרסה האחרונה של כל קובץ (20,644,101 בתים), אבל ``$first`` אחרי מיון לפי ``version`` לבד אינו יכול לשבור שוויון לפי ``_id``: הוספת ``_id`` למיון מבטלת את הקיפול, כי הוא אינו באינדקס, ומחזירה מיון חוסם על המסמכים המלאים.

        **שלב ב — מה.** המסמכים עצמם, ב-``find`` לפי ``_id`` במנות של ``chunk_size``, ומוחזרים אחד-אחד. הזיכרון בצד שלנו חסום בגודל מנת הסמן — עד 101 מסמכים במנה הראשונה, ו-16MiB לכל מנה (תיעוד MongoDB, Cursor Batches) — ולא בגודל כל הקוד של המשתמש. ``chunk_size`` מגביל רק את אורך רשימת ה-``$in``, כמו ב-``get_latest_versions_by_names``.

        ``user_id`` ו-``is_active`` נבדקים שוב בשלב ב: מזהה מהשלב הראשון לא יחזיר מסמך של משתמש אחר, ומסמך שנמחק בין השלבים פשוט לא יחזור. גרסה שנשמרה בין השלבים לא תיכנס — התמונה היא של רגע שלב א. מסמך בלי ``file_name`` (מחרוזת לא ריקה) אינו מוחזר: אין שם לשחזר אותו אליו, וגם הייצוא הקודם דילג עליו. הסדר: לפי ``file_name`` בין המנות; בתוך מנה הוא אינו מובטח.

        **ערוץ הכשל: זריקה, בזמן האיטרציה.** זו פונקציית generator, ולכן שום שאילתה לא רצה עד הבקשה הראשונה, וחריגת מסד עולה מתוך הלולאה של הקורא. ייצוא שנכשל באמצע אסור שיחזור כרשימה קצרה — גיבוי חסר שנראה שלם הוא בדיוק מה שהייצוא הקודם החזיר כשהשאילתה שלו נכשלה.
        """
        keep: Dict[str, int] = {"file_name": 1}
        keep.update({field: 1 for field in sort_by if field != "_id"})
        heads = collection.aggregate(
            [
                {"$match": {"user_id": user_id, "is_active": True}},
                {"$project": keep},
                {"$group": {
                    "_id": "$file_name",
                    "latest_id": {"$top": {"sortBy": dict(sort_by), "output": "$_id"}},
                }},
            ],
            allowDiskUse=True,
        )
        latest = sorted(
            (head["_id"], head["latest_id"])
            for head in heads
            if isinstance(head.get("_id"), str) and head["_id"] and head.get("latest_id") is not None
        )
        ids = [doc_id for _name, doc_id in latest]
        step = max(1, int(chunk_size))
        for start in range(0, len(ids), step):
            yield from collection.find(
                {"_id": {"$in": ids[start:start + step]}, "user_id": user_id, "is_active": True},
                dict(projection),
            )

    def search_code(self, user_id: int, query: str, programming_language: Optional[str] = None, tags: Optional[List[str]] = None, limit: int = 20) -> List[Dict]:
        """חיפוש בקבצים השמורים. מחזיר ``[]`` בכשל, כמו תמיד.

        **הכשל אינו נכנס לקאש, וזו כל הסיבה שהפונקציה מפוצלת.**
        ``@cached`` מדלג רק על ``None`` (``cache_manager.py`` — ``if result
        is None``), ולכן ה-``[]`` שהוחזר מתוך ``except`` נשמר ל-300 שניות
        וכשל חולף של מסד הפך ל"לא נמצא" שנמשך חמש דקות. הפיצול מוציא את
        ה-``except`` **מחוץ** לפונקציה המקושטת: חריגה עולה דרך הדקורטור,
        והשמירה שלו פשוט אינה מגיעה — הקריאה ל-``func`` שם אינה בתוך
        ``try``, כך שכלום לא נכתב, לא לרימוט ולא לפולבק המקומי.

        **החוזה לא זז.** החתימה, ערך ההחזרה ואירוע ``db_search_code_error``
        זהים, ושמונת הקוראים (``main.py``, ``search_engine.py``, הפסאדות)
        אינם מושפעים. שינוי החוזה עצמו — שהקורא יידע להבדיל בין "לא נמצא"
        לבין "השאילתה נדחתה" — הוא אישו נפרד.

        **ולמה לא פרמטר לדקורטור:** ל-``cached`` יש ארבעה shims של no-op
        בריפו (כאן למעלה, וכן ב-``code_processor``, ``lazy_loader``
        ו-``autocomplete_manager``) שמקבלים שני פרמטרים בלבד, וכל אחד מהם
        היה נשבר ב-``TypeError`` במסלול שבו ``cache_manager`` אינו נטען.
        """
        try:
            return self._search_code_cached(user_id, query, programming_language, tags, limit)
        except Exception as e:
            emit_event("db_search_code_error", severity="error", error=str(e))
            return []

    @cached(expire_seconds=300, key_prefix="search_code")
    @traced("db.search_code")
    @_instrument_db("db.search_code")
    def _search_code_cached(self, user_id: int, query: str, programming_language: Optional[str] = None, tags: Optional[List[str]] = None, limit: int = 20) -> List[Dict]:
        """הגוף עצמו. **זורק בכשל**, ולכן הדקורטור אינו שומר כלום.

        ``key_prefix`` נשאר ``search_code``, ולכן דפוס הניקוי
        ``search_code:*:<user_id>:*`` ב-``invalidate_user_cache`` ממשיך
        להתאים — נבדק מול ``_make_key`` עצמו לפני ואחרי. ‏``@traced``
        ו-``@_instrument_db`` נושאים שמות מפורשים, ולכן תוויות הטלמטריה
        אינן זזות גם הן.
        """
        try:
            attrs: Dict[str, Any] = {
                "user_id_hash": _hash_identifier(user_id),
                "query.length": int(len(query or "")),
                "language": str(programming_language or "") or None,
                "tags_count": len(tags or []),
                "limit": int(limit),
            }
            attrs = {k: v for k, v in attrs.items() if v not in (None, "")}
            set_current_span_attributes(attrs)
        except Exception:
            pass
        search_filter: Dict[str, Any] = {"user_id": user_id, "is_active": True}
        if query:
            search_filter["$text"] = {"$search": query}
        if programming_language:
            search_filter["programming_language"] = programming_language
        if tags:
            search_filter["tags"] = {"$in": tags}
        # תוצאות חיפוש הן רשימה — אין צורך להחזיר את שדה code המלא כאן. ההיטלה
        # צמודה ל-``$match``, לפני שני המיונים: ``match`` עם ``$text`` אינו מתקפל ל-
        # ``DISTINCT_SCAN``, וכשההיטלה ישבה אחרי הקיבוץ המיון שלפניו החזיק את כל
        # הגרסאות המתאימות עם הקוד — שגיאה 292 בהצעות החיפוש ב-28.11.2026
        # (``_latest_per_file_page``, מסלול 2).
        #
        # ``version`` והחותמת הם שני מספרים, והם כאן כדי ש-
        # ``codekeeper_search_code`` יוכל לגזור מהם את גיל התיאור
        # (``file_description.description_age_versions``). בלעדיהם
        # הגיל היה ``null`` בכל תוצאת חיפוש — כלומר השדה קיים ואינו
        # אומר דבר במסלול שהוא הכי נחוץ בו.
        with track_performance("db_search_code"):
            rows = self._latest_per_file_rows(
                search_filter,
                sort={"updated_at": -1},
                limit=limit,
                projection={
                    "_id": 1,
                    "file_name": 1,
                    "programming_language": 1,
                    "updated_at": 1,
                    "description": 1,
                    "tags": 1,
                    "is_favorite": 1,
                    "favorited_at": 1,
                    "version": 1,
                    DESCRIPTION_SET_AT_VERSION_FIELD: 1,
                },
            )
        try:
            set_current_span_attributes({"results_count": int(len(rows))})
        except Exception:
            pass
        return rows

    @cached(expire_seconds=20, key_prefix="files_by_repo")
    @traced("db.get_user_files_by_repo")
    @_instrument_db("db.get_user_files_by_repo")
    def get_user_files_by_repo(self, user_id: int, repo_tag: str, page: int = 1, per_page: int = 50) -> Tuple[List[Dict], int]:
        """מחזיר קבצים לפי תגית ריפו עם דפדוף, וכן ספירת סה"כ קבצים (distinct לפי file_name)."""
        try:
            skip = max(0, (page - 1) * per_page)
            try:
                attrs: Dict[str, Any] = {
                    "user_id_hash": _hash_identifier(user_id),
                    "repo_tag": str(repo_tag),
                    "page": int(page),
                    "per_page": int(per_page),
                }
                set_current_span_attributes(attrs)
            except Exception:
                pass
            match_stage = {"user_id": user_id, "tags": repo_tag, "is_active": True}

            # שלוף פריטים בעמוד — ההיטלה לפני המיון (``_latest_per_file_page``)
            with track_performance("db_get_user_files_by_repo_items", labels={"repo": str(repo_tag)}):
                items = self._latest_per_file_rows(
                    match_stage,
                    sort={"updated_at": -1},
                    limit=per_page,
                    skip=skip,
                    projection={
                        "_id": 1,
                        "file_name": 1,
                        "programming_language": 1,
                        "updated_at": 1,
                        "description": 1,
                        "tags": 1,
                    },
                )

            # ספירת סה"כ (distinct שמות קבצים)
            count_pipeline = [
                {"$match": match_stage},
                {"$group": {"_id": "$file_name"}},
                {"$count": "count"},
            ]
            with track_performance("db_get_user_files_by_repo_count", labels={"repo": str(repo_tag)}):
                cnt_res = list(self.manager.collection.aggregate(count_pipeline, allowDiskUse=True))
            total = int((cnt_res[0]["count"]) if cnt_res else 0)
            try:
                set_current_span_attributes({"results_count": int(len(items)), "total_count": total})
            except Exception:
                pass
            return items, total
        except Exception as e:
            emit_event("db_get_user_files_by_repo_error", severity="error", error=str(e))
            return [], 0

    @cached(expire_seconds=20, key_prefix="regular_files")
    @_instrument_db("db.get_regular_files_paginated")
    def get_regular_files_paginated(self, user_id: int, page: int = 1, per_page: int = 10) -> Tuple[List[Dict], int]:
        """רשימת "שאר הקבצים" (ללא תגיות שמתחילות ב-"repo:") עם עימוד אמיתי וספירה.

        מחזיר מסמכים מגרסה אחרונה לכל `file_name`, עם שדות מטא־דאטה בלבד לתפריטים:
        _id, file_name, programming_language, updated_at, description, tags,
        version ו-``description_set_at_version`` (שני האחרונים הם מה שגיל
        התיאור נגזר מהם — ראו ``file_description.py``).
        """
        try:
            req_page = max(1, int(page or 1))
            per_page = max(1, int(per_page or 10))

            # ספירה (distinct לפי file_name לאחר סינון) — תחילה, כדי לאפשר עימוד מהודק ללא רה-פצ' של הקורא
            count_pipeline = [
                {"$match": {"user_id": user_id, "is_active": True}},
                {"$sort": {"file_name": 1, "version": -1}},
                {"$group": {"_id": "$file_name", "latest": {"$first": "$$ROOT"}}},
                {"$replaceRoot": {"newRoot": "$latest"}},
                {"$match": {
                    "$or": [
                        {"tags": {"$exists": False}},
                        {"tags": {"$eq": []}},
                        {"tags": {"$not": {"$elemMatch": {"$regex": "^repo:"}}}},
                    ]
                }},
                {"$group": {"_id": "$file_name"}},
                {"$count": "count"},
            ]
            with track_performance("db_regular_files_count"):
                cnt = list(self.manager.collection.aggregate(count_pipeline, allowDiskUse=True))
            total = int((cnt[0].get("count") if cnt else 0) or 0)

            # הידוק עמוד חוקי בהתאם לספירה
            total_pages = (total + per_page - 1) // per_page if total > 0 else 1
            page_used = min(max(1, req_page), total_pages)
            skip = (page_used - 1) * per_page

            # שליפת פריטים לעמוד החוקי (לאחר הידוק), חד-פעמי
            items_pipeline = [
                {"$match": {"user_id": user_id, "is_active": True}},
                {"$sort": {"file_name": 1, "version": -1}},
                {"$group": {"_id": "$file_name", "latest": {"$first": "$$ROOT"}}},
                {"$replaceRoot": {"newRoot": "$latest"}},
                {"$match": {
                    "$or": [
                        {"tags": {"$exists": False}},
                        {"tags": {"$eq": []}},
                        {"tags": {"$not": {"$elemMatch": {"$regex": "^repo:"}}}},
                    ]
                }},
                # ההיטלה **לפני** המיון, ולא אחריו. ``$skip`` + ``$limit``
                # מאוחדים לתוך המיון, והוא מחזיק בזיכרון ``skip + per_page``
                # מסמכים — שלמים, כל עוד ההיטלה אחריו. נמדד על הקלאסטר ב-
                # 23.9.2026, אצל המשתמש הראשי: עמוד ראשון של 50 — 1,716,112
                # בתים (``totalDataSizeSortedBytesEstimate`` ב-explain). בעמוד
                # האחרון המיון מחזיק את הגרסה האחרונה של כל הקבצים עם הגוף
                # שלהם — עד 19,114,802 בתים (``$bsonSize``), מול תקרת מיון של
                # 33,554,432 באשכול (``internalQueryMaxBlockingSortMemoryUsageBytes``).
                # והסוכן לא היה רואה את הכשל: ה-``except`` שמתחת רושם
                # ``db_get_regular_files_paginated_error`` ומחזיר ``([], 0)``,
                # כלומר "אין קבצים".
                #
                # ``version`` והחותמת — ראו ההערה באותה היטלה ב-
                # ``_search_code_cached``: בלעדיהם ``codekeeper_list_files``
                # מחזיר גיל ``null`` לכל קובץ.
                {"$project": {
                    "_id": 1,
                    "file_name": 1,
                    "programming_language": 1,
                    "updated_at": 1,
                    "description": 1,
                    "tags": 1,
                    "version": 1,
                    DESCRIPTION_SET_AT_VERSION_FIELD: 1,
                }},
                # ``_id`` שובר שוויון, כדי שקבצים עם אותו ``updated_at`` לא
                # יקפצו בין עמודים (``docs/database/cursor-pagination.rst``).
                {"$sort": {"updated_at": -1, "_id": -1}},
                {"$skip": skip},
                {"$limit": per_page},
            ]
            with track_performance("db_regular_files_items"):
                items = list(self.manager.collection.aggregate(items_pipeline, allowDiskUse=True))
            return items, total
        except Exception as e:
            emit_event("db_get_regular_files_paginated_error", severity="error", error=str(e))
            return [], 0

    def _invalidate_after_soft_delete(self, user_id: int, file_names: List[str]) -> None:
        """אינוולידציית הקאש אחרי מחיקה רכה — במקום אחד, לשלושת המסלולים.

        שלושתם חיסלו את אותם שלושה מפתחות בשלושה עותקים שכבר הספיקו לסטות
        זה מזה. הכשלים נבלעים בכוונה: זו מחיקה אופורטוניסטית, ומפתח שאינו
        קיים אינו כשל (ראו ``bugbot-rules/return-value-failure-unchecked.md``
        §4 ב-``amir-bug-patterns`` — שם ההבחנה בין 0 שהוא כשל ל-0 שהוא תקין).
        """
        try:
            cache.invalidate_user_cache(user_id)
        except Exception:
            pass
        for name in file_names:
            try:
                cache.invalidate_file_related(file_id=str(name), user_id=user_id)
            except Exception:
                pass
        try:
            cache.delete_pattern(f"collections_*:{str(user_id)}:*")
        except Exception:
            pass

    def _soft_delete(self, user_id: int, file_names: List[str]) -> SoftDeleteResult:
        """המחיקה עצמה — שאילתה, צ'אנקים סמנטיים, קאש.

        השאילתה עצמה יושבת ב-``file_deletion`` שבשורש, כי הוובאפ מריץ
        אותה על חיבור אחר ואינו יכול לעבור דרך ה-repository. ראו את
        ה-docstring שם.
        """
        outcome = _shared_soft_delete_by_names(
            self.manager.collection,
            user_id,
            file_names,
            ttl_days=int(getattr(config, "RECYCLE_TTL_DAYS", 30)),
        )
        if not outcome.versions:
            return outcome
        # הצ'אנקים הסמנטיים של הקובץ יורדים יחד איתו. הם אינם מוצגים
        # בתוצאות ממילא (``$lookup`` בצינור החיפוש מסנן ``is_active``),
        # אבל בלי המחיקה הזו הם נשארים לנצח: פקיעת סל המיחזור נעשית
        # ב-TTL index בצד השרת (``DatabaseManager._create_recycle_bin_ttl_indexes``),
        # שאף קוד אפליקציה לא רואה.
        # השחזור מסמן את הקובץ לעיבוד מחדש (ראו ``restore_file_by_id``).
        # שאילתה אחת ל-``$in``, לא לולאה: מחיקה מרובה של 1,000 קבצים
        # הייתה מייצרת 2,000 פעולות סדרתיות מול מונגו.
        delete_snippet_chunks(user_id, file_names=list(outcome.file_names))
        self._invalidate_after_soft_delete(user_id, list(outcome.file_names))
        return outcome

    def delete_file(self, user_id: int, file_name: str) -> bool:
        """מעביר לסל את כל הגרסאות הפעילות של הקובץ."""
        try:
            return bool(self._soft_delete(user_id, [file_name]))
        except Exception as e:
            emit_event("db_delete_file_error", severity="error", error=str(e))
            return False

    def soft_delete_files_by_names(self, user_id: int, file_names: List[str]) -> int:
        """מחיקה רכה למספר קבצים לפי שמות; מחזיר את מספר **מסמכי הגרסה**.

        המונה הוא מסמכים ולא קבצים, כי כך הוא נקרא היום
        (``delete_all_user_snippets``). מי שצריך ספירת קבצים משתמש
        ב-``soft_delete_files_by_ids`` שמחזיר את שניהם בנפרד.
        """
        if not file_names:
            return 0
        try:
            return int(self._soft_delete(user_id, list(file_names)).versions)
        except Exception as e:
            emit_event("db_soft_delete_files_by_names_error", severity="error", error=str(e))
            return 0

    def soft_delete_files_by_ids(
        self, user_id: int, file_ids: Sequence[Any]
    ) -> Optional[Dict[str, Any]]:
        """מעביר לסל את הקבצים שהמזהים שייכים להם — **כל** הגרסאות.

        המזהה מזהה **גרסה**, והקובץ הוא ``(user_id, file_name)``: מסכי
        הרשימה מקבצים לפי שם ומוסרים את ה-``_id`` של הגרסה האחרונה בלבד.
        קודמתה, ``delete_file_by_id``, סיננה לפי המזהה הזה — ולכן מחקה
        גרסה אחת והשאירה את הקובץ חי ברשימה, גרסה אחת אחורה. היא גם לא
        תחמה למשתמש כלל; כאן הבעלות נאכפת בשאילתה.

        מחזיר ``{"files": int, "versions": int, "missing": int}``, או
        ``None`` אם הפעולה נכשלה. ``None`` הוא "לא ידוע" ולא "לא נמחק
        דבר" — כדי שהקורא לא ידווח ✅ על כשל (``CRITICAL-PATTERNS.md`` K11).
        """
        try:
            oids: List[Any] = []
            for fid in file_ids or []:
                try:
                    oids.append(ObjectId(str(fid)))
                except Exception:
                    # מזהה לא חוקי אינו קובץ חסר של המשתמש — הוא קלט פגום.
                    # נספר כ-missing ולא נכשיל את שאר הקבוצה.
                    continue
            unique = list(dict.fromkeys(oids))
            names, found = resolve_owned_file_names(
                self.manager.collection, user_id, unique)
            missing = len(list(dict.fromkeys(file_ids or []))) - len(found)
            outcome = self._soft_delete(user_id, names)
            return {
                "files": outcome.files,
                "versions": outcome.versions,
                "missing": max(0, missing),
            }
        except Exception as e:
            emit_event("db_soft_delete_files_by_ids_error", severity="error", error=str(e))
            return None

    def get_file_by_id(self, file_id: str) -> Optional[Dict]:
        try:
            return self.manager.collection.find_one({"_id": ObjectId(file_id)})
        except Exception as e:
            emit_event("db_get_file_by_id_error", severity="error", error=str(e))
            return None

    def update_file_metadata(
        self,
        user_id: int,
        *,
        file_id: Any = None,
        file_name: Optional[str] = None,
        description: Any = _UNSET,
        tags: Any = _UNSET,
    ) -> Dict[str, Any]:
        """עדכון ``description``/``tags`` בלי גרסה חדשה, על ה-collection של המנהל.

        עטיפה דקה מעל :func:`update_file_metadata_in`, שם יושבת הלוגיקה
        והתיעוד המלא. הפיצול קיים כי הוובאפ מחזיק **חיבור מונגו משלו**
        (``webapp.app.get_db``) ואינו עובר דרך ה-``DatabaseManager``
        הגלובלי — ולכן מסלול משותף חייב לקבל את ה-collection כפרמטר
        במקום להניח אחד.
        """
        return update_file_metadata_in(
            self.manager.collection,
            user_id,
            file_id=file_id,
            file_name=file_name,
            description=description,
            tags=tags,
        )

    @cached(expire_seconds=600, key_prefix="user_stats")
    def get_user_stats(self, user_id: int) -> Dict[str, Any]:
        try:
            pipeline = [
                {"$match": {"user_id": user_id, "is_active": True}},
                {"$group": {
                    "_id": "$file_name",
                    "versions": {"$sum": 1},
                    "programming_language": {"$first": "$programming_language"},
                    "latest_update": {"$max": "$updated_at"},
                }},
                {"$group": {
                    "_id": None,
                    "total_files": {"$sum": 1},
                    "total_versions": {"$sum": "$versions"},
                    "languages": {"$addToSet": "$programming_language"},
                    "latest_activity": {"$max": "$latest_update"},
                }},
            ]
            with track_performance("db_get_user_stats"):
                result = list(self.manager.collection.aggregate(pipeline, allowDiskUse=True))
            if result:
                stats = result[0]
                stats.pop('_id', None)
                return stats
            return {"total_files": 0, "total_versions": 0, "languages": [], "latest_activity": None}
        except Exception as e:
            emit_event("db_get_user_stats_error", severity="error", error=str(e))
            return {}

    def rename_file(self, user_id: int, old_name: str, new_name: str) -> bool:
        try:
            # "השם תפוס" נשאל את המסד ולא את ``get_latest_version``: הקאש אינו
            # שומר ``None``, ולכן "תפוס" שנמחק או ששמו שונה בוובאפ היה נשאר "תפוס"
            # עד שהקאש פג — וסירוב לשם פנוי. ``raise_on_error``: בדיקה שנכשלה אינה
            # "פנוי". החריגה מגיעה ל-``except`` שבסוף, שרושם ``db_rename_file_error``
            # ומחזיר ``False`` — לפני ``update_many``, שאחרת היה מצרף את הקובץ לשם תפוס.
            existing = self._fetch_latest_version(user_id, new_name, raise_on_error=True)
            if existing and new_name != old_name:
                logger.warning(f"File {new_name} already exists for user {user_id}")
                try:
                    emit_event("db_rename_conflict", severity="warn", user_id=int(user_id), new_name=str(new_name))
                except Exception:
                    pass
                return False
            # אסוף _ids לפני ה-rename כי אחרי זה file_name כבר ישתנה
            old_file_ids = None
            try:
                old_file_ids = [
                    str(d['_id']) for d in
                    self.manager.collection.find({'user_id': int(user_id), 'file_name': old_name}, {'_id': 1})
                    if d
                ]
            except Exception:
                pass
            # השם מוחלף בכל הגרסאות, כי שם הקובץ הוא המפתח שמקשר ביניהן.
            # ‏``updated_at`` **אינו** נכתב כאן: הוא מתעד מתי התוכן של אותה
            # גרסה נערך, וגרסה מלפני חודשיים לא נערכה עכשיו. חתימה על כל
            # ההיסטוריה הייתה הופכת את כל שורות "גרסה N — <זמן>" לאותו רגע.
            # הגרסה **האחרונה** כן מקבלת חותמת חדשה, כי עבורה השם הוא חלק
            # מהקובץ הנוכחי — ראו ``docs/database/detailed-schema.rst``.
            now_utc = datetime.now(timezone.utc)
            result = self.manager.collection.update_many(
                {"user_id": user_id, "file_name": old_name, "is_active": True},
                {"$set": {"file_name": new_name}},
            )
            # קריאה ואז כתיבה לפי ``_id``, ולא ``update_one(..., sort=...)``:
            # ‏pymongo 4.15.3 אמנם מקבל ``sort``, אבל התיעוד שלו מצהיר
            # "only supported on MongoDB 8.0 and above" — תלות בגרסת שרת
            # בשביל חותמת תצוגה. החלון בין הקריאה לכתיבה אינו מזיק: שמירה
            # שנכנסת בתוכו כותבת ממילא ``updated_at`` משלה.
            try:
                latest = self.manager.collection.find_one(
                    {"user_id": user_id, "file_name": new_name, "is_active": True},
                    {"_id": 1},
                    sort=[("version", -1)],
                )
                if latest and latest.get("_id") is not None:
                    self.manager.collection.update_one(
                        {"_id": latest["_id"]}, {"$set": {"updated_at": now_utc}}
                    )
            except Exception:
                # השם כבר הוחלף; חסרה רק החותמת על הגרסה האחרונה. לא מבטלים
                # שינוי שם שהצליח, אבל גם לא בולעים — בלי השורה הזאת "עודכן
                # לאחרונה" שמפסיק להתרענן נראה בדיוק כמו התנהגות תקינה.
                logger.warning(
                    "rename_file: latest-version updated_at not refreshed for %s", new_name,
                    exc_info=True,
                )
            # Update collection_items references so collections stay intact after rename
            try:
                coll = getattr(self.manager.db, 'collection_items', None)
                if coll is not None:
                    coll.update_many(
                        {"user_id": int(user_id), "file_name": str(old_name)},
                        {"$set": {"file_name": str(new_name), "updated_at": datetime.now(timezone.utc)}}
                    )
                try:
                    cache.invalidate_user_cache(int(user_id))
                except Exception:
                    pass
                # invalidate collections caches as rename affects smart/manual collections
                try:
                    uid = str(user_id)
                    cache.delete_pattern(f"collections_*:{uid}:*")
                except Exception:
                    pass
            except Exception:
                pass
            # Update sticky notes scope_id so notes follow the file after rename
            try:
                from sticky_notes_scope import sync_sticky_notes_on_rename
                sync_sticky_notes_on_rename(self.manager.db, int(user_id), old_name, new_name, old_file_ids=old_file_ids)
            except Exception:
                pass
            return bool(result.modified_count and result.modified_count > 0)
        except Exception as e:
            emit_event("db_rename_file_error", severity="error", error=str(e), old_name=old_name, new_name=new_name)
            return False

    # Large files operations
    def save_large_file(self, large_file: LargeFile) -> bool:
        try:
            existing = self.get_large_file(large_file.user_id, large_file.file_name)
            if existing:
                # לפני המחיקה, לא אחריה: אחרי delete_large_file המסמך כבר לא פעיל.
                large_file.created_at = inherited_created_at(large_file.created_at, existing)
                # שמירה מחדש על קובץ קיים היא עריכה. השחזור מגיבוי כן מעביר
                # updated_at היסטורי, ולכן הרענון כאן אינו מיותר.
                large_file.updated_at = datetime.now(timezone.utc)
                self.delete_large_file(large_file.user_id, large_file.file_name)
            result = self.manager.large_files_collection.insert_one(asdict(large_file))
            return bool(result.inserted_id)
        except Exception as e:
            emit_event("db_save_large_file_error", severity="error", error=str(e))
            return False

    def get_large_file(self, user_id: int, file_name: str) -> Optional[Dict]:
        try:
            return self.manager.large_files_collection.find_one(
                {"user_id": user_id, "file_name": file_name, "is_active": True}
            )
        except Exception as e:
            emit_event("db_get_large_file_error", severity="error", error=str(e))
            return None

    def get_large_file_by_id(self, file_id: str) -> Optional[Dict]:
        try:
            return self.manager.large_files_collection.find_one({"_id": ObjectId(file_id)})
        except Exception as e:
            emit_event("db_get_large_file_by_id_error", severity="error", error=str(e))
            return None

    def get_user_large_files(self, user_id: int, page: int = 1, per_page: int = 8) -> Tuple[List[Dict], int]:
        try:
            skip = (page - 1) * per_page
            total_count = self.manager.large_files_collection.count_documents({"user_id": user_id, "is_active": True})
            query = {"user_id": user_id, "is_active": True}
            # רשימת קבצים גדולים: אל תחזיר content (כבד) ברירת מחדל.
            try:
                cursor = self.manager.large_files_collection.find(
                    query,
                    dict(_HEAVY_FIELDS_EXCLUDE_PROJECTION),
                    sort=[("created_at", -1)],
                )
            except TypeError:
                # תאימות ל-stubs שלא תומכים בפרמטר projection
                cursor = self.manager.large_files_collection.find(
                    query,
                    sort=[("created_at", -1)],
                )
            # תמיכה ב-mocks שמחזירים list במקום Cursor
            if isinstance(cursor, list):
                files = cursor[skip: skip + per_page]
            else:
                files = list(cursor.skip(skip).limit(per_page))
            return files, int(total_count)
        except Exception as e:
            emit_event("db_get_user_large_files_error", severity="error", error=str(e))
            return [], 0

    def delete_large_file(self, user_id: int, file_name: str) -> bool:
        try:
            now = datetime.now(timezone.utc)
            ttl_days = int(getattr(config, 'RECYCLE_TTL_DAYS', 30))
            expires = now + timedelta(days=max(1, ttl_days))
            result = self.manager.large_files_collection.update_many(
                {"user_id": user_id, "file_name": file_name, "is_active": True},
                {"$set": {
                    "is_active": False,
                    "deleted_at": now,
                    "deleted_expires_at": expires,
                }},
            )
            return bool(result.modified_count and result.modified_count > 0)
        except Exception as e:
            emit_event("db_delete_large_file_error", severity="error", error=str(e))
            return False

    def delete_large_file_by_id(self, file_id: str) -> bool:
        try:
            now = datetime.now(timezone.utc)
            ttl_days = int(getattr(config, 'RECYCLE_TTL_DAYS', 30))
            expires = now + timedelta(days=max(1, ttl_days))
            # נאתר user_id לפני העדכון לצורך אינוולידציית cache
            user_id_for_invalidation: Optional[int] = None
            try:
                pre_doc = self.manager.large_files_collection.find_one({"_id": ObjectId(file_id), "is_active": True}, {"user_id": 1})
                if isinstance(pre_doc, dict):
                    user_id_for_invalidation = pre_doc.get("user_id")
            except Exception:
                pass
            result = self.manager.large_files_collection.update_many(
                {"_id": ObjectId(file_id), "is_active": True},
                {"$set": {
                    "is_active": False,
                    "deleted_at": now,
                    "deleted_expires_at": expires,
                }},
            )
            ok = bool(result.modified_count and result.modified_count > 0)
            if ok and user_id_for_invalidation is not None:
                try:
                    cache.invalidate_user_cache(int(user_id_for_invalidation))
                except Exception:
                    pass
                try:
                    uid = str(user_id_for_invalidation)
                    cache.delete_pattern(f"collections_*:{uid}:*")
                except Exception:
                    pass
            return ok
        except Exception as e:
            emit_event("db_delete_large_file_by_id_error", severity="error", error=str(e))
            return False

    # --- Recycle bin operations ---
    def _recycle_bin_collections(self) -> Dict[str, Any]:
        """שתי הקולקציות שהסל יושב בהן, לפי שם.

        מילון ולא שני פרמטרים, ובמכוון: ``logical-entity-vs-version-document``
        §4 — פעולה גורפת חייבת למנות **במפורש** את כל האחסונים. לולאה על
        :data:`RECYCLE_BIN_COLLECTIONS` הופכת את "כיסית את שתיהן?" לדבר
        שהקוד אומר, ולא לדבר שהקורא צריך לזכור. זה גם מה שמחליף את התבנית
        "נסה את הראשונה, ואם 0 נסה את השנייה" — שמאחדת "המזהה לא נמצא" עם
        "נמצא ולא השתנה דבר".
        """
        return {
            RECYCLE_BIN_COLLECTIONS[0]: self.manager.collection,
            RECYCLE_BIN_COLLECTIONS[1]: self.manager.large_files_collection,
        }

    def _resolve_recycled(self, user_id: int, file_id: str):
        """מזהה גרסה ← ``(שם הקולקציה, ה-collection, שם הקובץ)``.

        המזהה שהממשק מחזיק הוא **ידית** לשורה, לא כתובת הפעולה: השורה
        מייצגת קובץ, ולכן הפעולה מתורגמת לשם לפני שהיא רצה. אותו תפקיד
        בדיוק שהמזהה ממלא ב-``resolve_owned_file_names`` במסלול המחיקה.

        מחזיר ``None`` כשהמזהה אינו של מסמך שבסל של המשתמש הזה — בעלות
        ו"בסל" נאכפים בשאילתה, ולא בבדיקה שאפשר לשכוח.
        """
        oid = ObjectId(file_id)
        for name, collection in self._recycle_bin_collections().items():
            names, _found = resolve_trashed_file_names(collection, user_id, [oid])
            if names:
                return name, collection, names[0]
        return None

    # --- Recycle bin operations ---
    def list_deleted_files(self, user_id: int, page: int = 1, per_page: int = 20) -> Tuple[List[Dict], int]:
        """שורה אחת לכל **קובץ** בסל, בעימוד של המסד.

        עד אוקטובר 2026 כאן נשלף **כל** הסל לזיכרון משתי הקולקציות, מוזג,
        מוין בפייתון ונחתך ב-``combined[start:end]`` — שורה לכל מסמך גרסה.
        הקיבוץ, האיחוד והעימוד יושבים עכשיו ב-``recycle_bin_rows_pipeline``,
        שגם הוובאפ מריץ, כי שני העותקים כבר הספיקו לסטות: פונקציית המיון
        שהייתה כאן החזירה ``None`` למסמך בלי ``deleted_at``, ההשוואה
        ל-``datetime`` זרקה, וה-``except`` החזיר סל **ריק**.

        **ערוץ הכשל: זריקה.** החריגה נרשמת כאירוע ועולה הלאה. ‏``([], 0)``
        הוא סל ריק אמיתי, ולכן כשל שהיה חוזר בצורה הזו נראה בבוט כמו "0
        קבצים". ה-facade (``FilesFacade.list_deleted_files``) מעביר חריגות
        בכוונה, ``_call_files_api`` בבוט הופך אותן ל-``None``, ו-
        ``show_recycle_bin`` מציג ❌.
        """
        try:
            pipeline = recycle_bin_rows_pipeline(user_id)
            collection = self.manager.collection
            rows = list(collection.aggregate(
                pipeline + recycle_bin_page_stages(page=page, per_page=per_page)))
            counted = list(collection.aggregate(pipeline + recycle_bin_count_stages()))
            # ``$count`` אינו מחזיר שורה כשאין תוצאות, ולכן ``[0]`` ישר
            # היה זורק על סל ריק.
            total = int((counted[0] or {}).get("total", 0)) if counted else 0
            return rows, total
        except Exception as e:
            emit_event("db_list_deleted_files_error", severity="error", error=str(e))
            raise

    def restore_file_by_id(self, user_id: int, file_id: str) -> bool:
        """מחזיר מהסל את הקובץ שהמזהה שייך לו.

        מה חוזר תלוי באוסף שבו נמצא המזהה (``file_deletion.restore_files_by_names``):
        ב-``code_snippets`` — **כל** הגרסאות שבסל, כי המחיקה מורידה את כולן
        יחד ושחזור של אחת היה מחזיר היסטוריה קטועה. ב-``large_files`` —
        **רוויזיה אחת**, זו שנמחקה אחרונה, כי שם מסמך הוא הקובץ
        (``file_deletion.SINGLE_ACTIVE_COLLECTIONS``); ושחזור מעל קובץ גדול
        פעיל באותו שם נדחה ומחזיר ``False``.

        החתימה נשמרת ``(user_id, file_id) -> bool`` כי היא חוזה עם
        ``files_facade`` ועם הראוטים.
        """
        try:
            resolved = self._resolve_recycled(user_id, file_id)
            if resolved is None:
                return False
            source, collection, file_name = resolved
            try:
                restored, restored_ids = restore_files_by_names(
                    collection, user_id, [file_name], source=source)
            except RestoreConflict:
                # לא כשל של המסד אלא סירוב צפוי: לשם כבר יש קובץ פעיל, ושחזור
                # היה יוצר עותק שני שלו. אין מה לרשום — הסירוב חוזר לבוט,
                # שמציג על ``False`` את "❌ שגיאת שחזור".
                return False
            if not restored:
                return False
            # מזהה **אחד** ולא כולם: ``services/embedding_worker`` מוותר על
            # כל גרסה שאינה האחרונה ומסיים אותה באפס צ'אנקים, ולכן סימון
            # של N גרסאות קונה N סבבי worker ואפס תוצאה. הראשון הוא הגבוה —
            # ``restore_files_by_names`` ממיין. ובאוסף של פעיל-אחד-לכל-שם אין
            # מה לסמן: הסימון מעדכן את ``code_snippets`` בלבד.
            if source not in SINGLE_ACTIVE_COLLECTIONS:
                mark_snippets_for_reindex(restored_ids[:1])
            self._invalidate_after_soft_delete(user_id, list(restored))
            return True
        except Exception as e:
            emit_event("db_restore_file_by_id_error", severity="error", error=str(e))
            return False

    def purge_file_by_id(self, user_id: int, file_id: str) -> bool:
        """מוחק לצמיתות את הקובץ שהמזהה שייך לו — כל גרסאותיו.

        ``is_active: False`` נשאר במסנן בתוך ``purge_files_by_names``, והוא
        מה שמגן על הגרסאות הפעילות של קובץ שחלקו עוד חי.
        """
        try:
            resolved = self._resolve_recycled(user_id, file_id)
            if resolved is None:
                return False
            _name, collection, file_name = resolved
            purged, purged_ids = purge_files_by_names(collection, user_id, [file_name])
            if not purged:
                return False
            # ‏``snippet_ids`` ולא ``file_names``: הצורה שלפי שם מתרגמת שם
            # למזהים בשאילתה משלה **בלי** לסנן ``is_active``, ולכן בקובץ
            # שחלק מגרסאותיו פעילות היא הייתה מוחקת גם את הצ'אנקים שלהן.
            # ב-``large_files`` הקריאה היא no-op בלתי-מזיק.
            delete_snippet_chunks(int(user_id), snippet_ids=list(purged_ids))
            self._invalidate_after_soft_delete(user_id, list(purged))
            return True
        except Exception as e:
            emit_event("db_purge_file_by_id_error", severity="error", error=str(e))
            return False

    def get_all_user_files_combined(self, user_id: int) -> Dict[str, List[Dict]]:
        try:
            regular_files = self.get_user_files(user_id, limit=100)
            large_files, _ = self.get_user_large_files(user_id, page=1, per_page=100)
            return {"regular_files": regular_files, "large_files": large_files}
        except Exception as e:
            emit_event("db_get_all_user_files_combined_error", severity="error", error=str(e))
            return {"regular_files": [], "large_files": []}

    # --- Repo tags and names helpers (מטא־דאטה בלבד) ---
    @cached(expire_seconds=30, key_prefix="repo_tags_counts")
    def get_repo_tags_with_counts(self, user_id: int, max_tags: int = 100) -> List[Dict]:
        """מחזיר רשימת תגיות repo: עם ספירת קבצים ייחודיים לכל תגית (distinct file_name)."""
        try:
            # שלבים גנריים; נמנע משימוש ב-$or ב-$match לטובת תאימות בסטאבים: נסנן is_active בפייתון
            pipeline = [
                {"$match": {"user_id": user_id}},
                {"$project": {"tags": 1, "file_name": 1, "is_active": 1}},
                {"$unwind": {"path": "$tags", "preserveNullAndEmptyArrays": False}},
                {"$match": {"tags": {"$regex": "^repo:"}}},
                {"$project": {"tag": "$tags", "file_name": 1, "is_active": 1}},
            ]
            rows = list(self.manager.collection.aggregate(pipeline, allowDiskUse=True))

            if not rows:
                return []

            # מצב 1: השורות מכילות file_name → סופרים distinct לפי (tag,file_name) ומסננים is_active=False בלבד
            if any(isinstance(r, dict) and ("file_name" in r) for r in rows):
                seen_pairs = set()
                counts: Dict[str, int] = {}
                for r in rows:
                    if not isinstance(r, dict):
                        continue
                    if r.get("is_active", True) is False:
                        continue
                    tag = r.get("tag")
                    fname = r.get("file_name")
                    if not tag or not fname:
                        continue
                    key = (str(tag), str(fname))
                    if key in seen_pairs:
                        continue
                    seen_pairs.add(key)
                    counts[str(tag)] = counts.get(str(tag), 0) + 1
                out = [{"tag": t, "count": c} for t, c in sorted(counts.items(), key=lambda x: x[0])]
                return out[:max(1, int(max_tags or 100))]

            # מצב 2: ה־aggregate מוחזר כבר כספירה/תגיות (צורות שונות) – נרמול לצורה אחידה
            normalized: List[Dict] = []
            for it in rows:
                if isinstance(it, dict):
                    tag_val = None
                    if "tag" in it and isinstance(it.get("tag"), str):
                        tag_val = it.get("tag")
                    elif "_id" in it:
                        _idv = it.get("_id")
                        if isinstance(_idv, str):
                            tag_val = _idv
                        elif isinstance(_idv, dict):
                            tag_val = _idv.get("tag") or str(_idv)
                    if tag_val is None:
                        continue
                    try:
                        cnt_val = int(it.get("count") or 0)
                    except Exception:
                        cnt_val = 0
                    normalized.append({"tag": tag_val, "count": cnt_val})
                elif isinstance(it, str):
                    normalized.append({"tag": it, "count": 1})
            # מיון ותיחום
            normalized.sort(key=lambda d: d.get("tag", ""))
            return normalized[:max(1, int(max_tags or 100))]
        except Exception as e:
            emit_event("db_get_repo_tags_with_counts_error", severity="error", error=str(e))
            return []

    @cached(expire_seconds=20, key_prefix="repo_file_names")
    def get_user_file_names_by_repo(self, user_id: int, repo_tag: str) -> List[str]:
        """מחזיר רשימת שמות קבצים ייחודיים תחת תגית ריפו (ללא תוכן)."""
        try:
            # הימנעות מ-$or; נסנן is_active בפייתון ונחזיר distinct ממוין
            pipeline = [
                {"$match": {"user_id": user_id, "tags": repo_tag}},
                {"$project": {"file_name": 1, "is_active": 1}},
                {"$sort": {"file_name": 1}},
            ]
            rows = list(self.manager.collection.aggregate(pipeline, allowDiskUse=True))
            names: List[str] = []
            seen = set()
            for r in rows:
                if not isinstance(r, dict):
                    continue
                if r.get("is_active", True) is False:
                    continue
                fn = r.get("file_name")
                if not fn or fn in seen:
                    continue
                seen.add(fn)
                names.append(fn)
            return names
        except Exception as e:
            emit_event("db_get_user_file_names_by_repo_error", severity="error", error=str(e))
            return []

    @cached(expire_seconds=120, key_prefix="user_file_names")
    def get_user_file_names(self, user_id: int, limit: int = 1000) -> List[str]:
        """שמות קבצים אחרונים (distinct לפי file_name), ממוינים לפי updated_at של הגרסה האחרונה."""
        try:
            # ההיטלה לפני המיון (``_latest_per_file_page``) — כאן נמדדה הבעיה: 20MB במיון כדי
            # להחזיר שמות.
            with track_performance("db_get_user_file_names"):
                docs = self._latest_per_file_rows(
                    {"user_id": user_id, "is_active": True},
                    sort={"updated_at": -1},
                    limit=max(1, int(limit or 1000)),
                    projection={"_id": 0, "file_name": 1},
                )
            return [d.get("file_name") for d in docs if isinstance(d, dict) and d.get("file_name")]
        except Exception as e:
            emit_event("db_get_user_file_names_error", severity="error", error=str(e))
            return []

    @cached(expire_seconds=120, key_prefix="user_tags_flat")
    def get_user_tags_flat(self, user_id: int) -> List[str]:
        """כל התגיות הייחודיות למשתמש (כולל repo:), ללא תוכן וללא כפילויות."""
        try:
            pipeline = [
                {"$match": {"user_id": user_id, "is_active": True}},
                {"$unwind": {"path": "$tags", "preserveNullAndEmptyArrays": False}},
                {"$group": {"_id": "$tags"}},
                {"$project": {"_id": 0, "tag": "$_id"}},
                {"$sort": {"tag": 1}},
            ]
            with track_performance("db_get_user_tags_flat"):
                docs = list(self.manager.collection.aggregate(pipeline, allowDiskUse=True))
            return [d.get("tag") for d in docs if isinstance(d, dict) and d.get("tag")]
        except Exception as e:
            emit_event("db_get_user_tags_flat_error", severity="error", error=str(e))
            return []

    # Users auxiliary data
    @_instrument_db("db.save_github_token")
    def save_github_token(self, user_id: int, token: str) -> bool:
        try:
            from secret_manager import encrypt_secret
            enc = encrypt_secret(token)
            stored = enc if enc else token
            users_collection = self.manager.db.users
            result = users_collection.update_one(
                {"user_id": user_id},
                {"$set": {"github_token": stored, "updated_at": datetime.now(timezone.utc)},
                 "$setOnInsert": {"created_at": datetime.now(timezone.utc)}},
                upsert=True,
            )
            return bool(result.acknowledged)
        except Exception as e:
            emit_event("db_save_github_token_error", severity="error", error=str(e))
            return False

    @_instrument_db("db.get_github_token")
    def get_github_token(self, user_id: int) -> Optional[str]:
        try:
            users_collection = self.manager.db.users
            user = users_collection.find_one({"user_id": user_id})
            if user and "github_token" in user:
                stored = user["github_token"]
                try:
                    from secret_manager import decrypt_secret
                    dec = decrypt_secret(stored)
                    return dec if dec else stored
                except Exception:
                    return stored
            return None
        except Exception as e:
            emit_event("db_get_github_token_error", severity="error", error=str(e))
            return None

    @_instrument_db("db.delete_github_token")
    def delete_github_token(self, user_id: int) -> bool:
        try:
            users_collection = self.manager.db.users
            result = users_collection.update_one(
                {"user_id": user_id},
                {"$unset": {"github_token": ""}, "$set": {"updated_at": datetime.now(timezone.utc)}},
            )
            return bool(result.acknowledged)
        except Exception as e:
            emit_event("db_delete_github_token_error", severity="error", error=str(e))
            return False

        
    @_instrument_db("db.save_selected_repo")
    def save_selected_repo(self, user_id: int, repo_name: str) -> bool:
        try:
            users_collection = self.manager.db.users
            result = users_collection.update_one(
                {"user_id": user_id},
                {"$set": {"selected_repo": repo_name, "updated_at": datetime.now(timezone.utc)},
                 "$setOnInsert": {"created_at": datetime.now(timezone.utc)}},
                upsert=True,
            )
            return bool(result.acknowledged)
        except Exception as e:
            emit_event("db_save_selected_repo_error", severity="error", error=str(e))
            return False

    @_instrument_db("db.get_selected_repo")
    def get_selected_repo(self, user_id: int) -> Optional[str]:
        try:
            users_collection = self.manager.db.users
            user = users_collection.find_one({"user_id": user_id})
            if user and "selected_repo" in user:
                return user["selected_repo"]
            return None
        except Exception as e:
            emit_event("db_get_selected_repo_error", severity="error", error=str(e))
            return None

    @_instrument_db("db.save_selected_folder")
    def save_selected_folder(self, user_id: int, folder_path: Optional[str]) -> bool:
        """
        שמירת תיקיית יעד נבחרת (יחסית לשורש הריפו).

        - None/"" → root (נשמר כ-$unset כדי לשמור מסמך נקי)
        - מחרוזת אחרת → נשמרת בשדה selected_folder
        """
        try:
            users_collection = self.manager.db.users
            now_utc = datetime.now(timezone.utc)
            raw = (folder_path or "").strip()
            # normalize slashes (do not allow leading/trailing '/')
            folder = raw.strip("/")
            if not folder:
                result = users_collection.update_one(
                    {"user_id": user_id},
                    {
                        "$unset": {"selected_folder": ""},
                        "$set": {"updated_at": now_utc},
                        "$setOnInsert": {"created_at": now_utc},
                    },
                    upsert=True,
                )
                return bool(result.acknowledged)
            result = users_collection.update_one(
                {"user_id": user_id},
                {
                    "$set": {"selected_folder": folder, "updated_at": now_utc},
                    "$setOnInsert": {"created_at": now_utc},
                },
                upsert=True,
            )
            return bool(result.acknowledged)
        except Exception as e:
            emit_event("db_save_selected_folder_error", severity="error", error=str(e))
            return False

    @_instrument_db("db.get_selected_folder")
    def get_selected_folder(self, user_id: int) -> Optional[str]:
        """החזרת תיקיית יעד נבחרת (None = root)."""
        try:
            users_collection = self.manager.db.users
            user = users_collection.find_one({"user_id": user_id})
            if not user:
                return None
            val = user.get("selected_folder")
            if val is None:
                return None
            # normalize empty string to None
            s = str(val).strip().strip("/")
            return s or None
        except Exception as e:
            emit_event("db_get_selected_folder_error", severity="error", error=str(e))
            return None

    def save_user(self, user_id: int, username: Optional[str] = None) -> bool:
        try:
            users_collection = self.manager.db.users
            now_utc = datetime.now(timezone.utc)
            username_s = (username or "").strip()
            if username_s:
                username_s = username_s[:64]
            else:
                username_s = ""
            set_on_insert = {
                "user_id": user_id,
                "created_at": now_utc,
            }
            update_set = {"last_activity": now_utc}
            # חשוב: לא לשמור username אם הוא None/ריק כדי לא להיתקע על unique index של null/"".
            if username_s:
                # הערה: לא לשים את אותו שדה גם ב-$setOnInsert וגם ב-$set
                # כי MongoDB יזרוק: "Updating the path 'username' would create a conflict at 'username'".
                update_set["username"] = username_s
                update_set["updated_at"] = now_utc
                # הגנה: אם בעתיד ייכנס username גם ל-defaults של insert, נמנע קונפליקט.
                if "username" in set_on_insert:
                    del set_on_insert["username"]
            result = users_collection.update_one(
                {"user_id": user_id},
                {"$setOnInsert": set_on_insert, "$set": update_set},
                upsert=True,
            )
            return bool(result.acknowledged)
        except Exception as e:
            emit_event("db_save_user_error", severity="error", error=str(e))
            return False

    # --- Google Drive tokens & preferences ---
    # לכל שירות (הבוט, הוובאפ) חיבור והעדפות משלו — ``owner`` בוחר את השדות דרך
    # ``drive_owner.drive_fields`` ואין לו ברירת מחדל. השדות נקבעים לפני ה-``try``,
    # כדי ש-``owner`` לא מוכר יעלה כ-``ValueError`` ולא ייבלע כשגיאת מסד.
    def save_drive_tokens(self, user_id: int, token_data: Dict[str, Any], *, owner: str) -> bool:
        field = drive_fields(owner).tokens
        try:
            users_collection = self.manager.db.users
            # Encrypt sensitive fields
            from secret_manager import encrypt_secret
            enc_access = encrypt_secret(token_data.get("access_token", "") or "")
            enc_refresh = encrypt_secret(token_data.get("refresh_token", "") or "")
            stored = {
                "access_token": enc_access if enc_access else token_data.get("access_token"),
                "refresh_token": enc_refresh if enc_refresh else token_data.get("refresh_token"),
                "token_type": token_data.get("token_type"),
                "expiry": token_data.get("expiry"),
                "scope": token_data.get("scope"),
                "expires_in": token_data.get("expires_in"),
                "obtained_at": datetime.now(timezone.utc).isoformat(),
            }
            result = users_collection.update_one(
                {"user_id": user_id},
                {"$set": {field: stored, "updated_at": datetime.now(timezone.utc)}},
                upsert=True,
            )
            return bool(result.acknowledged)
        except Exception as e:
            emit_event("db_save_drive_tokens_error", severity="error", error=str(e), owner=owner)
            return False

    def get_drive_tokens(self, user_id: int, *, owner: str) -> Optional[Dict[str, Any]]:
        field = drive_fields(owner).tokens
        try:
            users_collection = self.manager.db.users
            user = users_collection.find_one({"user_id": user_id})
            if not user:
                return None
            data = user.get(field)
            if not data:
                return None
            # Decrypt
            from secret_manager import decrypt_secret
            acc = data.get("access_token")
            ref = data.get("refresh_token")
            acc_dec = decrypt_secret(acc) if acc else None
            ref_dec = decrypt_secret(ref) if ref else None
            out = dict(data)
            if acc_dec:
                out["access_token"] = acc_dec
            if ref_dec:
                out["refresh_token"] = ref_dec
            return out
        except Exception as e:
            emit_event("db_get_drive_tokens_error", severity="error", error=str(e), owner=owner)
            return None

    def delete_drive_tokens(self, user_id: int, *, owner: str, prefs: Optional[Dict[str, Any]] = None) -> bool:
        """מוחק את החיבור של ``owner``.

        ``prefs``, כשניתן, נכתב להעדפות של אותו שירות **באותה כתיבה** (נתיבים מ-``_drive_prefs_set_paths``): ניתוק שגם מכבה תזמון לא יכול להיעצר באמצע ולהשאיר תזמון בלי חיבור. מפתח לא תקין ב-``prefs`` עולה כ-``ValueError`` לפני הכתיבה; כשל מסד מוחזר כ-``False``.
        """
        fields = drive_fields(owner)
        prefs_paths = _drive_prefs_set_paths(fields.prefs, prefs or {})
        try:
            users_collection = self.manager.db.users
            res = users_collection.update_one(
                {"user_id": user_id},
                {"$unset": {fields.tokens: ""}, "$set": {**prefs_paths, "updated_at": datetime.now(timezone.utc)}},
            )
            return bool(res.acknowledged)
        except Exception as e:
            emit_event("db_delete_drive_tokens_error", severity="error", error=str(e), owner=owner)
            return False

    def save_drive_prefs(self, user_id: int, prefs: Dict[str, Any], *, owner: str) -> bool:
        """כותב את המפתחות שב-``prefs`` להעדפות ה-Drive של ``owner``, ומשאיר את שאר ההעדפות כמו שהן.

        כל מפתח נכתב בנתיב משלו (``$set`` על ``<field>.<key>``, דרך ``_drive_prefs_set_paths``), בלי לקרוא קודם את ההעדפות: כתיבה שקוראת את כולן וכותבת את כולן חזרה דורסת עדכון שנכתב ביניהן — למשל תזמון שנקבע בזמן שגיבוי רץ. מפתח לא תקין עולה כ-``ValueError`` לפני הכתיבה; כשל מסד מוחזר כ-``False``.
        """
        field = drive_fields(owner).prefs
        prefs_paths = _drive_prefs_set_paths(field, prefs or {})
        try:
            users_collection = self.manager.db.users
            res = users_collection.update_one(
                {"user_id": user_id},
                {"$set": {**prefs_paths, "updated_at": datetime.now(timezone.utc)}},
                upsert=True,
            )
            return bool(res.acknowledged)
        except Exception as e:
            emit_event("db_save_drive_prefs_error", severity="error", error=str(e), owner=owner)
            return False

    def read_drive_prefs(self, user_id: int, *, owner: str) -> Dict[str, Any]:
        """העדפות ה-Drive של ``owner``, ומילון ריק כשאין — **וכשל מסד עולה לקורא**, בניגוד ל-``get_drive_prefs``, שמחזירה ``None`` גם בלי העדפות וגם בכשל.

        למי שאסור לו לקבל כשל כ"אין העדפות": הייצוא של הגיבוי האישי (גיבוי בלי ההעדפות שמדווח כהצלחה), הניקוי ב-Drive (המינימום לשמירה שהמשתמש בחר היה נקרא כברירת המחדל, וגיבויים שביקש לשמור היו עוברים לפח) והרשימה שבכרטיס.
        """
        field = drive_fields(owner).prefs
        user = self.manager.db.users.find_one({"user_id": user_id}, {field: 1})
        prefs = user.get(field) if isinstance(user, dict) else None
        return prefs if isinstance(prefs, dict) else {}

    def get_drive_prefs(self, user_id: int, *, owner: str) -> Optional[Dict[str, Any]]:
        field = drive_fields(owner).prefs
        try:
            users_collection = self.manager.db.users
            user = users_collection.find_one({"user_id": user_id})
            if not user:
                return None
            return user.get(field)
        except Exception as e:
            emit_event("db_get_drive_prefs_error", severity="error", error=str(e), owner=owner)
            return None

    def get_users_with_active_drive_schedule(self) -> List[Dict[str, Any]]:
        """
        Return all users who have an active drive backup schedule.
        Used by the rescheduler to restore jobs after restart.

        התזמון של הבוט בלבד (``drive_owner.BOT``): את התזמון של הוובאפ מריץ ``webapp/backup_scheduler.py`` מהשדות שלו.
        """
        prefs_field = drive_fields(BOT).prefs
        sched_keys = {"daily", "every3", "weekly", "biweekly", "monthly"}

        def _has_active_schedule(drive_prefs: Any) -> bool:
            """
            Drive schedule historically appeared in a few JSON shapes.
            We avoid a heavy $or query in MongoDB and instead normalize/filter in Python.
            """
            if not isinstance(drive_prefs, dict):
                return False

            candidates: List[str] = []

            # New format: drive_prefs.schedule = "daily" | ...
            schedule = drive_prefs.get("schedule")
            if isinstance(schedule, str):
                candidates.append(schedule)
            # Legacy formats: drive_prefs.schedule = {"key": "..."} | {"value": "..."} | {"name": "..."}
            elif isinstance(schedule, dict):
                for k in ("key", "value", "name"):
                    v = schedule.get(k)
                    if isinstance(v, str):
                        candidates.append(v)

            # Additional legacy shapes
            for k in ("schedule_key", "scheduleKey"):
                v = drive_prefs.get(k)
                if isinstance(v, str):
                    candidates.append(v)

            return any(c in sched_keys for c in candidates)

        try:
            users_collection = self.manager.db.users
            # במקום $or כבד (שגורם ל-COLLSCAN), נביא "קנדידטים" בצורה רחבה
            # ונבצע את סינון ה-JSON המדויק בפייתון.
            wide_query = {prefs_field: {"$exists": True, "$ne": None}}
            projection = {"user_id": 1, prefs_field: 1}
            wide_results = list(users_collection.find(wide_query, projection))
            filtered = [doc for doc in wide_results if _has_active_schedule((doc or {}).get(prefs_field))]
            logger.info(
                "get_users_with_active_drive_schedule candidates=%s active=%s",
                len(wide_results),
                len(filtered),
            )
            return filtered
        except Exception as e:
            emit_event("db_get_users_with_active_drive_schedule_error", severity="error", error=str(e))
            logger.exception("get_users_with_active_drive_schedule error=%s", e)
            return []

    # --- Image generation preferences ---
    @traced("db.save_image_prefs")
    @_instrument_db("db.save_image_prefs")
    def save_image_prefs(self, user_id: int, prefs: Dict[str, Any]) -> bool:
        try:
            users_collection = self.manager.db.users
            # merge with existing prefs
            existing = users_collection.find_one({"user_id": user_id}) or {}
            existing_field = existing.get("image_prefs")
            merged = _merged_dict(existing_field, prefs or {})
            res = users_collection.update_one(
                {"user_id": user_id},
                {"$set": {"image_prefs": merged, "updated_at": datetime.now(timezone.utc)}},
                upsert=True,
            )
            try:
                _sync_in_memory_user_field(users_collection, "image_prefs", merged, existing_field)
            except Exception:
                pass
            return bool(getattr(res, "acknowledged", False))
        except Exception as e:
            emit_event("db_save_image_prefs_error", severity="error", error=str(e))
            return False

    @traced("db.get_image_prefs")
    @_instrument_db("db.get_image_prefs")
    def get_image_prefs(self, user_id: int) -> Optional[Dict[str, Any]]:
        try:
            users_collection = self.manager.db.users
            user = users_collection.find_one({"user_id": user_id})
            if not user:
                return None
            prefs = user.get("image_prefs")
            if isinstance(prefs, dict):
                return dict(prefs)
            return {}
        except Exception as e:
            emit_event("db_get_image_prefs_error", severity="error", error=str(e))
            return None

    # --- Backup ratings ---
    def save_backup_rating(self, user_id: int, backup_id: str, rating: str) -> bool:
        try:
            coll = self.manager.backup_ratings_collection
            if coll is None:
                logger.warning("backup_ratings_collection is not initialized")
                try:
                    emit_event("db_backup_ratings_coll_uninitialized", severity="warn")
                except Exception:
                    pass
                return False
            doc = {
                "user_id": user_id,
                "backup_id": backup_id,
                "rating": rating,
                "created_at": datetime.now(timezone.utc),
                "updated_at": datetime.now(timezone.utc),
            }
            coll.update_one(
                {"user_id": user_id, "backup_id": backup_id},
                {"$set": {"rating": rating, "updated_at": datetime.now(timezone.utc)},
                 "$setOnInsert": {"created_at": datetime.now(timezone.utc)}},
                upsert=True,
            )
            return True
        except Exception as e:
            emit_event("db_save_backup_rating_error", severity="error", error=str(e))
            return False

    def get_backup_rating(self, user_id: int, backup_id: str) -> Optional[str]:
        try:
            coll = self.manager.backup_ratings_collection
            if coll is None:
                return None
            doc = coll.find_one({"user_id": user_id, "backup_id": backup_id})
            if doc:
                return doc.get("rating")
            return None
        except Exception as e:
            emit_event("db_get_backup_rating_error", severity="error", error=str(e))
            return None

    def delete_backup_ratings(self, user_id: int, backup_ids: List[str]) -> int:
        try:
            coll = self.manager.backup_ratings_collection
            if coll is None:
                return 0
            res = coll.delete_many({"user_id": user_id, "backup_id": {"$in": backup_ids}})
            return int(res.deleted_count or 0)
        except Exception as e:
            emit_event("db_delete_backup_ratings_error", severity="error", error=str(e))
            return 0

    # --- Backup notes ---
    def save_backup_note(self, user_id: int, backup_id: str, note: str) -> bool:
        """שומר או מעדכן הערה עבור גיבוי (מאוחד עם מסמך הדירוג)."""
        try:
            coll = self.manager.backup_ratings_collection
            if coll is None:
                logger.warning("backup_ratings_collection is not initialized")
                try:
                    emit_event("db_backup_ratings_coll_uninitialized", severity="warn")
                except Exception:
                    pass
                return False
            now = datetime.now(timezone.utc)
            coll.update_one(
                {"user_id": user_id, "backup_id": backup_id},
                {"$set": {"note": (note or "")[:1000], "updated_at": now}, "$setOnInsert": {"created_at": now}},
                upsert=True,
            )
            return True
        except Exception as e:
            emit_event("db_save_backup_note_error", severity="error", error=str(e))
            return False

    def get_backup_note(self, user_id: int, backup_id: str) -> Optional[str]:
        try:
            coll = self.manager.backup_ratings_collection
            if coll is None:
                return None
            doc = coll.find_one({"user_id": user_id, "backup_id": backup_id})
            if doc:
                return doc.get("note")
            return None
        except Exception as e:
            emit_event("db_get_backup_note_error", severity="error", error=str(e))
            return None

    # --- Snippet library (public catalog with approvals) ---
    def _normalize_snippet_identifier(self, value: Any) -> Optional[Any]:
        if value in (None, ""):
            return None
        try:
            if isinstance(value, ObjectId):
                return value
        except Exception:
            pass
        try:
            return ObjectId(str(value))
        except Exception:
            coll = getattr(self.manager, "snippets_collection", None)
            try:
                docs = getattr(coll, "docs", None)
                if isinstance(docs, list):
                    return str(value)
            except Exception:
                pass
            return None

    def create_snippet_proposal(self, *, title: str, description: str, code: str, language: str, user_id: int, username: Optional[str] = None) -> Optional[str]:
        try:
            coll = getattr(self.manager, 'snippets_collection', None)
            if coll is None:
                return None
            now = datetime.now(timezone.utc)
            doc = {
                "title": (title or "").strip()[:180],
                "description": (description or "").strip()[:1000],
                "code": code or "",
                "language": (language or "").strip()[:40],
                "user_id": int(user_id),
                "username": (username or "")[:64],
                "status": "pending",
                "submitted_at": now,
                "approved_at": None,
                "approved_by": None,
                "rejection_reason": None,
            }
            res = coll.insert_one(doc)
            inserted = getattr(res, 'inserted_id', None)
            return str(inserted) if inserted else None
        except Exception as e:
            emit_event("db_create_snippet_proposal_error", severity="error", error=str(e))
            return None

    def approve_snippet(self, item_id: str, admin_id: int) -> bool:
        try:
            coll = getattr(self.manager, 'snippets_collection', None)
            if coll is None:
                return True  # no-op success in tests
            normalized_id = self._normalize_snippet_identifier(item_id)
            if normalized_id is None:
                emit_event("db_approve_snippet_error", severity="error", error="invalid_snippet_id", item_id=str(item_id))
                return False
            q = {"_id": normalized_id}
            upd = {"$set": {
                "status": "approved",
                "approved_at": datetime.now(timezone.utc),
                "approved_by": int(admin_id),
                "rejection_reason": None,
            }}
            res = coll.update_one(q, upd)
            return bool(getattr(res, 'modified_count', 0) or getattr(res, 'matched_count', 0))
        except Exception as e:
            emit_event("db_approve_snippet_error", severity="error", error=str(e))
            return False

    def reject_snippet(self, item_id: str, admin_id: int, reason: str) -> bool:
        try:
            coll = getattr(self.manager, 'snippets_collection', None)
            if coll is None:
                return True
            reason_s = (reason or "").strip()[:300]
            normalized_id = self._normalize_snippet_identifier(item_id)
            if normalized_id is None:
                emit_event("db_reject_snippet_error", severity="error", error="invalid_snippet_id", item_id=str(item_id))
                return False
            q = {"_id": normalized_id}
            upd = {"$set": {
                "status": "rejected",
                "approved_at": None,
                "approved_by": int(admin_id),
                "rejection_reason": reason_s,
            }}
            res = coll.update_one(q, upd)
            return bool(getattr(res, 'modified_count', 0) or getattr(res, 'matched_count', 0))
        except Exception as e:
            emit_event("db_reject_snippet_error", severity="error", error=str(e))
            return False

    def list_pending_snippets(self, *, limit: int = 20, skip: int = 0) -> List[Dict[str, Any]]:
        try:
            coll = getattr(self.manager, 'snippets_collection', None)
            if coll is None:
                return []
            cursor = coll.find({"status": "pending"}, sort=[("submitted_at", 1)])
            rows = list(cursor) if not isinstance(cursor, list) else cursor
            return rows[skip: skip + max(0, int(limit or 0))] if limit else rows
        except Exception:
            return []

    def list_public_snippets(self, *, q: Optional[str] = None, language: Optional[str] = None, page: int = 1, per_page: int = 30) -> Tuple[List[Dict[str, Any]], int]:
        try:
            coll = getattr(self.manager, 'snippets_collection', None)
            if coll is None:
                return [], 0
            try:
                page = max(1, int(page or 1))
                per_page = max(1, min(int(per_page or 30), 60))
            except Exception:
                page, per_page = 1, 30
            base_match: Dict[str, Any] = {"status": "approved"}
            if language:
                base_match["language"] = language

            # חיפוש טקסטואלי: נעדיף $text (אינדקס טקסט) וניפול ל-$regex אם לא נתמך/נכשל.
            # חשוב: בסביבות טסט יש collections סטאב שלא תומכים ב-$text וגם לא זורקים חריגה,
            # לכן נשתמש ב-$text רק אם מדובר בקולקשן אמיתי של PyMongo.
            raw_q = str(q).strip() if q is not None else ""
            use_text = bool(raw_q)
            try:
                from pymongo.collection import Collection as _PyMongoCollection  # type: ignore
                use_text = use_text and isinstance(coll, _PyMongoCollection)
            except Exception:
                # אם אין PyMongo או אי אפשר לזהות – ניפול ל-$regex (בטוח יותר בסביבות סטאב)
                use_text = False
            match: Dict[str, Any] = dict(base_match)
            if use_text:
                match["$text"] = {"$search": raw_q}
            elif raw_q:
                # Stub/compat path: regex contains
                match = dict(base_match)
                regex = {"$regex": raw_q, "$options": "i"}
                match["$or"] = [{"title": regex}, {"description": regex}, {"code": regex}]

            def _fallback_to_regex() -> Dict[str, Any]:
                m = dict(base_match)
                regex = {"$regex": str(q).strip(), "$options": "i"}
                m["$or"] = [{"title": regex}, {"description": regex}, {"code": regex}]
                return m

            try:
                total = int(coll.count_documents(match))
            except Exception:
                if use_text:
                    match = _fallback_to_regex()
                    try:
                        total = int(coll.count_documents(match))
                    except Exception:
                        total = 0
                else:
                    total = 0
            skip = (page - 1) * per_page
            try:
                cursor = coll.find(match, sort=[("approved_at", -1)])
                applied_skip = False
                applied_limit = False

                if isinstance(cursor, list):
                    rows_candidate = list(cursor)
                else:
                    try:
                        cursor = cursor.skip(skip)
                        applied_skip = True
                    except Exception:
                        pass
                    try:
                        cursor = cursor.limit(per_page)
                        applied_limit = True
                    except Exception:
                        pass
                    rows_candidate = list(cursor)

                rows = rows_candidate
                if not applied_skip:
                    rows = rows[skip:]
                if not applied_limit:
                    rows = rows[:per_page]
            except Exception:
                if use_text:
                    try:
                        match = _fallback_to_regex()
                        cursor = coll.find(match, sort=[("approved_at", -1)])
                        applied_skip = False
                        applied_limit = False

                        if isinstance(cursor, list):
                            rows_candidate = list(cursor)
                        else:
                            try:
                                cursor = cursor.skip(skip)
                                applied_skip = True
                            except Exception:
                                pass
                            try:
                                cursor = cursor.limit(per_page)
                                applied_limit = True
                            except Exception:
                                pass
                            rows_candidate = list(cursor)

                        rows = rows_candidate
                        if not applied_skip:
                            rows = rows[skip:]
                        if not applied_limit:
                            rows = rows[:per_page]
                    except Exception:
                        rows = []
                else:
                    rows = []
            out: List[Dict[str, Any]] = []
            for r in rows:
                try:
                    out.append({
                        "id": str(r.get("_id")) if r.get("_id") is not None else None,
                        "title": r.get("title"),
                        "description": r.get("description"),
                        "code": r.get("code"),
                        "language": r.get("language"),
                        "username": r.get("username"),
                        "approved_at": r.get("approved_at"),
                    })
                except Exception:
                    continue
            return out, total
        except Exception as e:
            emit_event("db_list_public_snippets_error", severity="error", error=str(e))
            return [], 0
