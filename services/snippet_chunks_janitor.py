"""ניקוי צ'אנקים סמנטיים יתומים מהקולקציה ``snippet_chunks``.

למה צריך ג'וב ולא רק ניקוי בזמן מחיקה
--------------------------------------
מסלולי המחיקה מנקים את הצ'אנקים שלהם (ראו ``database/manager.py``
``delete_snippet_chunks``), אבל שני מקורות של יתומים אינם עוברים דרך קוד
אפליקציה בכלל:

1. **פקיעת סל המיחזור** נעשית ב-TTL index על ``deleted_expires_at``
   (``DatabaseManager._create_recycle_bin_ttl_indexes``; המפרט ב-``file_deletion.py``).
   מונגו מוחק את מסמך הקובץ בצד השרת, ואף שורת קוד שלנו לא רצה — אז אין
   למי לנקות את הצ'אנקים.
2. **גרסאות שהוחלפו** — שמירת גרסה חדשה אינה מכבה את הגרסה הקודמת, ולכן
   בלי הכלל שכאן כל גרסה היסטורית נשארת מאונדקסת. הצינור בחיפוש זורק אותה
   רק אחרי ``$vectorSearch``, כלומר אחרי שכבר תפסה מקומות ב-ANN.

בנוסף, הג'וב מנקה את מה שכבר הצטבר בפרודקשן לפני שהניקוי בזמן מחיקה נכנס.

הגדרת "יתום" זהה לכלל שהחיפוש אוכף (``search_engine._build_hybrid_search_pipeline``):
צ'אנק שייך לקובץ רק אם הקובץ קיים, פעיל, **והוא הגרסה האחרונה** של
``(user_id, file_name)`` לפי ``file_versions.SEMANTIC_LATEST_VERSION_SORT_BY`` —
אותו קבוע שהחיפוש קורא, כך ששתי ההגדרות אינן יכולות להיסחף.

מה עוצר מחיקה של הכול
---------------------
הג'וב מוחק עותק (צ'אנקים) לפי מה שהמקור (``code_snippets``) כבר לא מכיר, ולכן
קריאה של המקור שלא מתארת את העולם הנכון היא בדיוק מה שמוחק צ'אנקים חיים
(``amir-bug-patterns`` ``bugbot-rules/one-way-sync-orphans.md``). ההגנות:

- **קריאה שנכשלה** בכל שלב שלפני המחיקה עוצרת את הריצה בלי למחוק כלום.
- **כל הקריאות מה-primary, במפורש** (``ReadPreference.PRIMARY``, כמו
  ``Repository.find_version_by_id``): ``readPreference`` בכתובת החיבור היה יכול
  להפנות אותן למשני שמפגר, שבו גרסה שנשמרה זה עתה עדיין חסרה.
- **חפיפה:** כשיש צ'אנקים ואף אחד מהקבצים שהם מצביעים עליהם לא נמצא, הקריאה
  כנראה הגיעה למסד או לאוסף הלא נכונים — לא מוחקים כלום, והריצה מסומנת כשל.
- **קובץ פעיל שהשאילתה של הגרסה האחרונה לא החזירה** אינו נמחק, אלא נספר
  (``quarantined_latest_missing``). היעדרו מהתשובה אינו ראיה שהצ'אנקים שלו
  יתומים.
- **מה שנמחק נספר לפי קריאה חוזרת,** ולא לפי מה שהמחיקה החזירה. אצווה שנכשלה,
  או שנשארו בה צ'אנקים, נספרת ונרשמת, והמעבר ממשיך לשאר האצוות.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Iterable, List, Tuple

from pymongo import ReadPreference
from pymongo.errors import PyMongoError

from file_versions import SEMANTIC_LATEST_VERSION_SORT_BY

logger = logging.getLogger(__name__)

try:  # Structured logging events
    from observability import emit_event
except Exception:  # pragma: no cover
    def emit_event(event: str, severity: str = "info", **fields: Any) -> None:
        return None

# גודל הבאץ' למחיקה ולשליפות ``$in``. שומר על מסמכי בקשה קטנים בהרבה
# מתקרת ה-16MB של מונגו, גם כשמספר הצ'אנקים גדל פי כמה.
DEFAULT_BATCH_SIZE = 500


def _get_raw_db():
    try:
        from services.semantic_embedding_settings import get_raw_db_best_effort
        return get_raw_db_best_effort()
    except Exception:
        return None


def _get_collection(raw_db, name: str):
    try:
        return raw_db[name]
    except Exception:
        return getattr(raw_db, name, None)


def _from_primary(collection):
    """האוסף, עם קריאות מה-primary במפורש (``Collection.with_options``, pymongo 4.15.3).

    בלי עטיפה ב-``try``: אוסף שאין לו ``with_options`` הוא באג או דמה חסרה, והוא
    צריך ליפול — לא להפוך בשקט לקריאה בלי ההגנה (``RECURRING-PATTERNS.md`` R10).
    """
    return collection.with_options(read_preference=ReadPreference.PRIMARY)


def _batched(items: List[Any], size: int) -> Iterable[List[Any]]:
    for start in range(0, len(items), size):
        yield items[start:start + size]


def _is_object_id(value: Any) -> bool:
    """האם ה-``snippetId`` הוא ObjectId, כמו שכותב ``save_snippet_chunks``.

    מסמך עם מזהה מסוג אחר (מחרוזת, למשל, ממיגרציה ישנה) לא יימצא ב-``$lookup``
    לפי ``_id`` — כלומר ייראה יתום ויימחק. זה בדיוק סוג הכשל השקט שאסור לנו,
    ולכן מסמכים כאלה נספרים ומדווחים ולעולם לא נמחקים כאן.
    """
    try:
        from bson import ObjectId
    except Exception:
        # בלי bson אי אפשר להבחין — ולכן **שום דבר** אינו נחשב מזהה תקין,
        # והג'וב לא ימחק כלום. החזרת ``True`` כאן הייתה הופכת את הכשל
        # לפתוח: כל מזהה היה נכנס למסלול המחיקה בדיוק כשאין לנו יכולת
        # לאמת אותו.
        return False
    return isinstance(value, ObjectId)


def _latest_version_pipeline(names_by_user: Dict[Any, List[str]]) -> List[Dict[str, Any]]:
    """הצינור שבוחר, לכל ``(user_id, file_name)`` ב-``names_by_user``, את המזהה של הגרסה הפעילה האחרונה.

    השלבים, וסדרם אינו קוסמטי:

    1. ``$match`` — ``$or`` **בשורש**, ענף לכל משתמש: שוויון על ``user_id`` ועל
       ``is_active``, ו-``$in`` על השמות של המשתמש הזה בלבד. כל ענף הוא התחילית של
       ``idx_snippets_latest_version`` (``user_id, is_active, file_name, version↓``),
       והמתכנן מריץ סריקת אינדקס לכל ענף ומאחד אותן (``OR`` של ``IXSCAN``) — בלי
       סריקת אוסף, ובלי המכפלה של ``$in`` על משתמשים × ``$in`` על שמות, שהייתה קוראת
       גם קבצים של משתמש אחר באותו שם. ``is_active`` בתוך כל ענף ולא מעל ה-``$or``,
       כדי שה-``$or`` יישאר בשורש.
    2. ``$project`` **צמוד ל-** ``$match``, היטלת הכללה: רק שם הקובץ, המשתמש ושדות
       המיון ממשיכים (ו-``_id``, שנכלל תמיד). גוף הקוד אינו נכנס לקיבוץ
       (``amir-bug-patterns`` ``BY-STACK/mongodb.md`` דפוס 5).
    3. ``$group`` עם המצבר ``$top``: לכל קובץ נשמר בזיכרון מזהה אחד, הראשון לפי
       ``SEMANTIC_LATEST_VERSION_SORT_BY`` (https://www.mongodb.com/docs/manual/reference/operator/aggregation/top/).

    **``$top`` ולא ``$sort`` ואחריו ``$first`` — וזו הייתה התקלה.** הצינור הקודם
    מיין לפני הקיבוץ את כל הגרסאות הפעילות של עד 500 קבצים, עם גוף הקוד, ו-
    ``$in`` על רשימת המשתמשים שלף גם קבצים של משתמשים אחרים באותו שם. אף אינדקס
    אינו נותן את הסדר הזה (``updated_at`` ו-``_id`` אינם בו), ולכן כל תוכנית
    מועמדת דרשה מיון חוסם על המסמכים המלאים. ב-Atlas Flex התקרה למיון כזה היא
    32MB, ו-``allowDiskUse`` אינו נתמך שם
    (https://www.mongodb.com/docs/atlas/reference/flex-limitations/): ב-7.12.2026 הריצה
    נפלה בשגיאה 292 (``QueryExceededMemoryLimitNoDiskUseAllowed``, "error while
    multiplanner was selecting best plan"), ולא ניקתה כלום. שוחזר
    מקומית באותו יום מול MongoDB 8.0.16 עם האינדקסים של הפרודקשן ותקרת מיון מוקטנת:
    הצינור הקודם נפל באותה שגיאה, וזה רץ בלי שלב ``SORT`` ב-``explain``. ``$top``
    בוחר אותה גרסה ש-``find_one`` עם ``sort=`` של אותו קבוע בוחר — כלומר זו של
    ``database.manager.is_latest_active_snippet`` — גם כש-``version`` או
    ``updated_at`` חסרים או ``None``. שלושתם — התקציב, התוכנית וההסכמה — מקובעים
    ב-``tests/test_snippet_chunks_janitor_mongo.py``.

    אותה צורה כבר רצה ב-``note_threads.comment_search_pipeline`` וב-
    ``Repository._iter_latest_by_name``. בלי ``allowDiskUse``: הקיבוץ מחזיק לכל היותר
    רשומה קטנה אחת לכל שם במנה, ו-Flex מתעלם מהדגל ממילא.
    """
    keep: Dict[str, int] = {"user_id": 1, "file_name": 1}
    keep.update({field: 1 for field in SEMANTIC_LATEST_VERSION_SORT_BY if field != "_id"})
    return [
        {"$match": {"$or": [
            {"user_id": user_id, "is_active": True, "file_name": {"$in": list(names)}}
            for user_id, names in names_by_user.items()
        ]}},
        {"$project": keep},
        {"$group": {
            "_id": {"user_id": "$user_id", "file_name": "$file_name"},
            "latest": {"$top": {
                "sortBy": dict(SEMANTIC_LATEST_VERSION_SORT_BY),
                "output": "$_id",
            }},
        }},
    ]


def _latest_versions(
    files: Any,
    wanted: Iterable[Tuple[Any, str]],
    batch_size: int,
) -> Dict[Tuple[Any, str], Any]:
    """``(user_id, file_name)`` ← המזהה של הגרסה הפעילה האחרונה, לכל זוג ב-``wanted``.

    **מנה של זוגות, ולא של משתמש:** הזוגות נשלחים במנות של ``batch_size``, ובתוך מנה הם
    מקובצים לענף לכל משתמש (:func:`_latest_version_pipeline`). כך מספר השאילתות הוא
    ``ceil(זוגות / batch_size)`` — לא גדל עם מספר המשתמשים — ו-``user_id`` נשאר
    שוויון בכל ענף.

    ערוץ הכשל: ``PyMongoError`` עולה, גם באמצע איטרציה על התוצאות — הקורא עוצר
    ולא ממשיך עם מפה חלקית. זוג שהשאילתה לא החזירה פשוט אינו במפה, והקורא
    מחליט מה לעשות בו.
    """
    names_by_user: Dict[Any, set] = {}
    for user_id, file_name in wanted:
        names_by_user.setdefault(user_id, set()).add(file_name)

    pairs = [(user_id, name) for user_id, names in names_by_user.items() for name in sorted(names)]

    latest: Dict[Tuple[Any, str], Any] = {}
    for batch in _batched(pairs, batch_size):
        batch_by_user: Dict[Any, List[str]] = {}
        for user_id, name in batch:
            batch_by_user.setdefault(user_id, []).append(name)
        for row in files.aggregate(_latest_version_pipeline(batch_by_user)):
            key = (row or {}).get("_id") or {}
            latest[(key.get("user_id"), str(key.get("file_name")))] = row.get("latest")
    return latest


def cleanup_orphan_snippet_chunks(
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """מוחק צ'אנקים שאין להם קובץ פעיל ועדכני, ומחזיר סיכום.

    Returns:
        dict עם ``chunk_groups`` (כמה זוגות ``userId+snippetId`` נבדקו),
        ``orphan_snippets``, ``deleted_chunks`` (לפי ספירה לפני המחיקה ואחריה),
        ``skipped_non_objectid``, ``ownership_mismatch``,
        ``quarantined_no_file_name``, ``quarantined_latest_missing``,
        ``delete_failed_batches``, ``undeleted_chunks``, ו-``ok`` שמסמן אם הריצה
        הושלמה. ``ok=False`` פירושו שהריצה נעצרה מוקדם או שהמחיקה לא הושלמה, עם
        הסיבה ב-``reason`` — ולא שאין מה לנקות.

    ערוצי הכשל: כשל של המסד (``PyMongoError``) בכל אחד מהשלבים מדווח ב-``ok=False``,
    עם ``reason`` של השלב. חריגה אחרת היא באג, והיא עולה (``RECURRING-PATTERNS.md``
    R10) — ``main.py`` רושם אותה עם traceback.
    """
    summary: Dict[str, Any] = {
        "ok": False,
        "chunk_groups": 0,
        "orphan_snippets": 0,
        "deleted_chunks": 0,
        "skipped_non_objectid": 0,
        "ownership_mismatch": 0,
        "quarantined_no_file_name": 0,
        "quarantined_latest_missing": 0,
        "delete_failed_batches": 0,
        "undeleted_chunks": 0,
        "dry_run": bool(dry_run),
    }

    raw_db = _get_raw_db()
    if raw_db is None:
        summary["reason"] = "no_db"
        return summary

    chunks = _get_collection(raw_db, "snippet_chunks")
    files = _get_collection(raw_db, "code_snippets")
    if chunks is None or files is None:
        summary["reason"] = "missing_collection"
        return summary
    chunks = _from_primary(chunks)
    files = _from_primary(files)

    # --- 1. אילו (userId, snippetId) מיוצגים בכלל בצ'אנקים ------------------
    group_pipeline = [
        {"$group": {
            "_id": {"userId": "$userId", "snippetId": "$snippetId"},
            "chunks": {"$sum": 1},
        }},
    ]
    try:
        # ``allowDiskUse`` כדי שהשלב הזה לא ייפול על תקרת ה-100MB של
        # ``$group`` כשהקולקציה גדלה — הוא רץ **לפני** כל ה-batching, ולכן
        # כשלון בו עוצר את הניקוי כולו. סטאבים בטסטים לא בהכרח מקבלים את
        # הפרמטר, ולכן יש נפילה חזרה לקריאה בלעדיו.
        try:
            groups = list(chunks.aggregate(group_pipeline, allowDiskUse=True))
        except TypeError:
            groups = list(chunks.aggregate(group_pipeline))
    except PyMongoError as exc:
        logger.warning("snippet_chunks janitor: group failed: %s", exc)
        emit_event("snippet_chunks_cleanup_error", severity="warn", stage="group", error=str(exc))
        summary["reason"] = "group_failed"
        return summary

    pairs: List[Tuple[Any, Any]] = []
    for g in groups:
        key = (g or {}).get("_id") or {}
        user_id = key.get("userId")
        snippet_id = key.get("snippetId")
        if snippet_id is None:
            continue
        if not _is_object_id(snippet_id):
            summary["skipped_non_objectid"] += 1
            continue
        pairs.append((user_id, snippet_id))

    summary["chunk_groups"] = len(pairs)
    if not pairs:
        summary["ok"] = True
        return summary

    snippet_ids = [sid for _u, sid in pairs]

    # --- 2. אילו סניפטים בכלל קיימים, ומה השם/הגרסה שלהם -------------------
    existing: Dict[Any, Dict[str, Any]] = {}
    try:
        for batch in _batched(snippet_ids, batch_size):
            cursor = files.find(
                {"_id": {"$in": batch}},
                {"user_id": 1, "file_name": 1, "is_active": 1, "version": 1},
            )
            for doc in cursor:
                if isinstance(doc, dict) and doc.get("_id") is not None:
                    existing[doc["_id"]] = doc
    except PyMongoError as exc:
        logger.warning("snippet_chunks janitor: lookup failed: %s", exc)
        emit_event("snippet_chunks_cleanup_error", severity="warn", stage="lookup", error=str(exc))
        summary["reason"] = "lookup_failed"
        return summary

    # חפיפה: יש צ'אנקים, ואף אחד מהקבצים שלהם לא נמצא. זה לא "הכול יתום" — זו
    # קריאה שכנראה לא מתארת את העותק הזה (מסד או אוסף אחר). לא מוחקים כלום, וכל
    # ריצה כזו נכשלת ברעש, גם במחיר שבמקרה הנדיר שבו כל הקבצים באמת נעלמו
    # הצ'אנקים יישארו.
    if not existing:
        logger.warning(
            "snippet_chunks janitor: none of the %s chunk groups points at an existing snippet; nothing deleted",
            len(pairs),
        )
        emit_event(
            "snippet_chunks_cleanup_error",
            severity="warn",
            stage="overlap",
            chunk_groups=len(pairs),
        )
        summary["reason"] = "no_overlap"
        return summary

    # --- 3. מי הגרסה הפעילה האחרונה לכל (user_id, file_name) ---------------
    wanted: List[Tuple[Any, str]] = []
    for doc in existing.values():
        if not bool(doc.get("is_active", False)):
            continue
        file_name = doc.get("file_name")
        if file_name:
            wanted.append((doc.get("user_id"), str(file_name)))
    wanted = list({w for w in wanted})

    latest: Dict[Tuple[Any, str], Any] = {}
    if wanted:
        try:
            latest = _latest_versions(files, wanted, batch_size)
        except PyMongoError as exc:
            logger.warning("snippet_chunks janitor: latest-version scan failed: %s", exc)
            emit_event(
                "snippet_chunks_cleanup_error", severity="warn", stage="latest", error=str(exc)
            )
            summary["reason"] = "latest_failed"
            return summary

    # --- 4. מי יתום -------------------------------------------------------
    orphans_by_user: Dict[Any, List[Any]] = {}
    for user_id, snippet_id in pairs:
        doc = existing.get(snippet_id)
        if doc is None:
            keep = False  # הקובץ נמחק סופית / פקע ב-TTL
        elif not bool(doc.get("is_active", False)):
            keep = False  # הקובץ בסל המיחזור
        elif doc.get("user_id") != user_id:
            # הצ'אנק מתויג למשתמש אחד והסניפט שייך לאחר. זה לא יכול להיווצר
            # מהכתיבות שלנו (``save_snippet_chunks`` לוקח את שניהם מאותו
            # מסמך), אבל אם זה קורה — **חייבים** למחוק: הפילטר של
            # ``$vectorSearch`` הוא על ``userId`` של הצ'אנק, ולכן צ'אנק כזה
            # היה צף בתוצאות של המשתמש הלא נכון. ראו ``CRITICAL-PATTERNS.md``
            # K12. השארתו היא הסיכון, לא מחיקתו.
            keep = False
            summary["ownership_mismatch"] += 1
            emit_event(
                "snippet_chunks_ownership_mismatch",
                severity="anomaly",
                chunk_user_id=user_id,
                snippet_user_id=doc.get("user_id"),
            )
        elif not str(doc.get("file_name") or "").strip():
            # מסמך פעיל בלי שם קובץ אינו נכנס לשלב "הגרסה האחרונה", ולכן
            # ``latest`` לעולם לא יכיל אותו — והיעדר המפתח **אינו** ראיה
            # שהצ'אנקים שלו יתומים. רשומה פגומה נשמרת ומדווחת; לא נמחקת.
            keep = True
            summary["quarantined_no_file_name"] += 1
        else:
            key = (doc.get("user_id"), str(doc.get("file_name")))
            if key not in latest:
                # המסמך היה פעיל בשלב 2, והשאילתה של שלב 3 לא החזירה אף גרסה
                # פעילה בשמו. זה יכול להיות קובץ שנזרק לסל בין השלבים — ואז הוא
                # יתנקה בריצה הבאה — וזה יכול להיות קריאה שלא תיארה אותו (שם
                # שנשמר בטיפוס אחר, באג בפיצול). היעדר המפתח אינו ראיה, ולכן
                # שומרים ומדווחים, כמו ברשומה בלי שם.
                keep = True
                summary["quarantined_latest_missing"] += 1
            else:
                keep = latest[key] == snippet_id
        if not keep:
            orphans_by_user.setdefault(user_id, []).append(snippet_id)

    summary["orphan_snippets"] = sum(len(v) for v in orphans_by_user.values())
    if summary["quarantined_latest_missing"]:
        logger.warning(
            "snippet_chunks janitor: %s active snippets were missing from the latest-version scan and were kept",
            summary["quarantined_latest_missing"],
        )
    if not orphans_by_user or dry_run:
        summary["ok"] = True
        return summary

    # --- 5. מחיקה --------------------------------------------------------
    # תמיד עם ``userId`` וגם ``snippetId``: זה מה שהאינדקס
    # ``snippet_chunks_user_snippet_idx`` משרת, וזה גם מונע מחיקה חוצת-משתמשים.
    #
    # מה שנמחק נספר לפי המצב: ספירה לפני המחיקה ואחריה, על אותו מסנן, ולא לפי
    # ``deleted_count`` שהמחיקה החזירה (``CRITICAL-PATTERNS.md`` K11). אצווה
    # שנכשלה, או שנשארו בה צ'אנקים, נספרת ונרשמת, והמעבר ממשיך לשאר האצוות.
    deleted = 0
    for user_id, ids in orphans_by_user.items():
        for batch in _batched(ids, batch_size):
            query = {"userId": user_id, "snippetId": {"$in": batch}}
            try:
                before = chunks.count_documents(query)
                chunks.delete_many(query)
                after = chunks.count_documents(query)
            except PyMongoError as exc:
                logger.warning("snippet_chunks janitor: delete failed: %s", exc)
                emit_event(
                    "snippet_chunks_cleanup_error",
                    severity="warn",
                    stage="delete",
                    error=str(exc),
                )
                summary["delete_failed_batches"] += 1
                continue
            deleted += max(0, before - after)
            if after:
                logger.warning(
                    "snippet_chunks janitor: %s orphan chunks were still there after the delete", after
                )
                emit_event(
                    "snippet_chunks_cleanup_error",
                    severity="warn",
                    stage="delete_verify",
                    remaining=after,
                )
                summary["delete_failed_batches"] += 1
                summary["undeleted_chunks"] += after

    summary["deleted_chunks"] = deleted
    if summary["delete_failed_batches"]:
        summary["reason"] = "delete_failed"
        return summary
    summary["ok"] = True

    emit_event(
        "snippet_chunks_cleanup_done",
        chunk_groups=summary["chunk_groups"],
        orphan_snippets=summary["orphan_snippets"],
        deleted_chunks=deleted,
        skipped_non_objectid=summary["skipped_non_objectid"],
        ownership_mismatch=summary["ownership_mismatch"],
        quarantined_no_file_name=summary["quarantined_no_file_name"],
        quarantined_latest_missing=summary["quarantined_latest_missing"],
    )
    if summary["skipped_non_objectid"]:
        # לא מוחקים אותם, אבל גם לא בולעים: מישהו צריך להסתכל.
        logger.warning(
            "snippet_chunks janitor: %s chunk groups have a non-ObjectId snippetId and were skipped",
            summary["skipped_non_objectid"],
        )
    return summary
