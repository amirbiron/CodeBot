import asyncio
import logging
import os
import threading
import time
from types import SimpleNamespace
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple, Protocol

from bson import ObjectId

from file_versions import SEMANTIC_LATEST_VERSION_SORT_BY

try:
    from pymongo import MongoClient, IndexModel, ASCENDING, DESCENDING, TEXT
    from pymongo import monitoring as _pymongo_monitoring
    from pymongo.errors import ConnectionFailure
    _PYMONGO_AVAILABLE = True
except Exception:  # ModuleNotFoundError או כל שגיאה בזמן import
    _PYMONGO_AVAILABLE = False

    class MongoClient:  # runtime stub לשימוש במצבים ללא pymongo
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

    class ConnectionFailure(Exception):  # type: ignore[no-redef]  # runtime stub: בלי pymongo אין מסד, ו-_require_real_database עדיין זורק
        pass

        def __getitem__(self, name: str) -> Any:
            return SimpleNamespace()

        @property
        def admin(self) -> Any:
            class _Admin:
                def command(self, *_args: Any, **_kwargs: Any) -> Any:
                    return {"ok": 1}

            return _Admin()

    class IndexModel:  # runtime stub
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

    ASCENDING = 1
    DESCENDING = -1
    TEXT = "text"


class CollectionLike(Protocol):
    def insert_one(self, *args: Any, **kwargs: Any) -> Any: ...
    def update_one(self, *args: Any, **kwargs: Any) -> Any: ...
    def update_many(self, *args: Any, **kwargs: Any) -> Any: ...
    def delete_one(self, *args: Any, **kwargs: Any) -> Any: ...
    def delete_many(self, *args: Any, **kwargs: Any) -> Any: ...
    def find_one(self, *args: Any, **kwargs: Any) -> Any: ...
    def find(self, *args: Any, **kwargs: Any) -> Any: ...
    def aggregate(self, *args: Any, **kwargs: Any) -> Any: ...
    def count_documents(self, *args: Any, **kwargs: Any) -> int: ...
    def create_index(self, *args: Any, **kwargs: Any) -> Any: ...
    def create_indexes(self, *args: Any, **kwargs: Any) -> Any: ...
    def list_indexes(self, *args: Any, **kwargs: Any) -> Any: ...
    def drop_index(self, *args: Any, **kwargs: Any) -> Any: ...
    # ``Collection.with_options`` של pymongo: עותק של האוסף עם הגדרות אחרות, מעל אותם
    # נתונים. ``Repository.find_version_by_id`` מבקש דרכו ``ReadPreference.PRIMARY``.
    def with_options(self, *args: Any, **kwargs: Any) -> "CollectionLike": ...


class DBLike(Protocol):
    def __getitem__(self, name: str) -> CollectionLike: ...
    def __getattr__(self, name: str) -> CollectionLike: ...


def _noop_update_result() -> SimpleNamespace:
    """תוצאת ``update_one`` / ``update_many`` כשאין מסד: עדכון שלא תאם אף מסמך, עם כל התכונות של ``pymongo.results.UpdateResult``.

    קוראים בודקים ``matched_count`` ו-``upserted_id`` כדי לדעת אם משהו נכתב, ותוצאה בלי השדות האלה הפילה אותם ב-``AttributeError`` במקום תשובת השגיאה שהם מחזירים כשלא נכתב כלום. ``tests/test_database_noop.py`` משווה את השדות לתכונות של ``UpdateResult`` בגרסה המותקנת.
    """
    return SimpleNamespace(
        acknowledged=True,
        matched_count=0,
        modified_count=0,
        upserted_id=None,
        did_upsert=False,
        raw_result={"n": 0, "nModified": 0},
    )


class _StubCollection:
    """מימוש מינימלי שתואם את PyMongo לצורך אתחול מוקדם והימנעות מ-None."""

    class _StubCursor:
        """Cursor מדומה שתומך בשרשור sort/limit/skip ומחזיר 0 מסמכים."""

        def sort(self, *args: Any, **kwargs: Any) -> "_StubCollection._StubCursor":
            return self

        def limit(self, *args: Any, **kwargs: Any) -> "_StubCollection._StubCursor":
            return self

        def skip(self, *args: Any, **kwargs: Any) -> "_StubCollection._StubCursor":
            return self

        def __iter__(self):
            return iter(())

    def insert_one(self, *args: Any, **kwargs: Any) -> Any:
        return SimpleNamespace(inserted_id=None)

    def update_one(self, *args: Any, **kwargs: Any) -> Any:
        return _noop_update_result()

    def update_many(self, *args: Any, **kwargs: Any) -> Any:
        return _noop_update_result()

    def delete_one(self, *args: Any, **kwargs: Any) -> Any:
        return SimpleNamespace(deleted_count=0)

    def delete_many(self, *args: Any, **kwargs: Any) -> Any:
        return SimpleNamespace(deleted_count=0)

    def find_one(self, *args: Any, **kwargs: Any) -> Any:
        return None

    def find_one_and_update(self, *args: Any, **kwargs: Any) -> Any:
        return None

    def aggregate(self, *args: Any, **kwargs: Any) -> Any:
        return []

    def count_documents(self, *args: Any, **kwargs: Any) -> int:
        return 0

    def create_index(self, *args: Any, **kwargs: Any) -> Any:
        return None

    def create_indexes(self, *args: Any, **kwargs: Any) -> Any:
        return None

    def list_indexes(self, *args: Any, **kwargs: Any) -> Any:
        return []

    def drop_index(self, *args: Any, **kwargs: Any) -> Any:
        return None

    def find(self, *args: Any, **kwargs: Any) -> Any:
        # חיקוי PyMongo cursor כדי לתמוך בשרשור (find().sort().limit()) גם במצב Stub
        return _StubCollection._StubCursor()

    def distinct(self, *args: Any, **kwargs: Any) -> Any:
        return []

    def with_options(self, *args: Any, **kwargs: Any) -> "_StubCollection":
        # כמו ב-pymongo, אותם נתונים (כאן: אין נתונים) עם הגדרות אחרות — שאין להן משמעות בסטאב.
        return self

from config import config
# מפרט אינדקס ה-TTL של סל המיחזור — מודול שורש טהור, כדי שגם הוובאפ יבדוק מולו.
from file_deletion import (
    RECYCLE_BIN_COLLECTIONS,
    RECYCLE_BIN_TTL_EXPIRE_AFTER_SECONDS,
    RECYCLE_BIN_TTL_FIELD,
    RECYCLE_BIN_TTL_INDEX_NAME,
    RECYCLE_BIN_TTL_PARTIAL_FILTER,
)
from mcp_uploads import MCP_UPLOADS_COLLECTION, mcp_uploads_indexes
# שרשורי התגובות על פתקים — המפרט במודול השורש הטהור שגם הכותבים משתמשים בו.
from note_threads import NOTE_THREADS_COLLECTION, NOTE_THREADS_RETIRED_INDEXES, note_threads_indexes
from note_reminder_store import NOTE_REMINDERS_COLLECTION, note_reminders_indexes
from drive_owner import WEBAPP as DRIVE_OWNER_WEBAPP, drive_fields
# זיכרון השיחה והמכסה היומית של מצב היועץ — המפרט במודול השורש הטהור שגם הכותב משתמש בו.
from advisor_collections import advisor_indexes
from editor_ai_collections import editor_ai_indexes
# קישורי השיתוף של ייצוא ה-HTML המעוצב — המפרט במודול השורש הטהור שגם הוובאפ (הכותב) משתמש בו.
from styled_shares import STYLED_SHARES_COLLECTION, styled_shares_indexes
try:
    # Structured logging events
    from observability import emit_event
except Exception:  # pragma: no cover
    def emit_event(event: str, severity: str = "info", **fields):
        return None

logger = logging.getLogger(__name__)
_MONGO_MONITORING_REGISTERED = False

# הגבלת מספר קבצים נעוצים
MAX_PINNED_FILES = 8


def _get_raw_db():
    try:
        from database import db as _db_manager  # local import to avoid circular
    except Exception:
        _db_manager = None
    try:
        raw_db = getattr(_db_manager, "db", None) if _db_manager is not None else None
        if raw_db is not None:
            return raw_db
    except Exception:
        pass
    try:
        from services.db_provider import get_db as _get_db  # fallback
        return _get_db()
    except Exception:
        return None


def _get_files_collection(raw_db):
    try:
        return raw_db.code_snippets
    except Exception:
        return getattr(raw_db, "code_snippets", getattr(raw_db, "files", None))


def _to_binary_vector(values: Any) -> Any:
    """ממיר וקטור embedding ל-BSON BinData subtype 9 (float32).

    למה: מערך BSON שומר כל מספר כ-double (8 בייט), ובנוסף שם מפתח ("0",
    "1", ... "767") ובייט טיפוס לכל איבר — כ-9.9KB לווקטור של 768 מימדים.
    אותו וקטור כ-BinData float32 הוא 768×4 + 2 בייט תקורה = 3,074 בייט.

    מקור: ``Binary.from_vector`` / ``BinaryVectorDtype`` ב-pymongo (נוספו
    ב-4.10; הריפו מצמיד 4.15.3). Atlas Vector Search קורא את שתי הצורות
    תחת אותו ``path``, כך שהמעבר אינו דורש אינדקס חדש ואינו שובר את
    המסמכים הישנים בזמן ה-re-index.

    בכשל — מחזיר את הערך כמו שהוא. מסמך עם מערך עדיין נקרא על ידי Atlas,
    ולכן פולבק כאן עולה מקום ולא נכונות.
    """
    if values is None:
        return None
    try:
        from bson.binary import Binary, BinaryVectorDtype
    except Exception:  # pragma: no cover - סביבה בלי bson
        return values
    if isinstance(values, Binary):
        return values
    try:
        return Binary.from_vector([float(v) for v in values], BinaryVectorDtype.FLOAT32)
    except Exception as exc:
        emit_event("embedding_vector_encode_failed", severity="warn", error=str(exc))
        return values


def _get_snippet_chunks_collection(raw_db):
    try:
        return raw_db.snippet_chunks
    except Exception:
        return getattr(raw_db, "snippet_chunks", None)


async def get_snippets_needing_processing(limit: int = 50) -> List[Dict[str, Any]]:
    """
    Fetch snippets that require embedding/chunking processing.

    שתי שאילתות ולא ``$or`` אחד, **בכוונה**: קודם קבצים עם דגל מפורש (קובץ
    שנשמר עכשיו, או קובץ ששוחזר מסל המיחזור), ורק אם נשאר מקום בבאץ' —
    ה-backlog של קבצים שנחתכו בגרסת chunker ישנה. בלי התעדוף הזה, re-index
    מלא של הקורפוס (שעות) היה חוסם קובץ שנשמר לפני רגע.

    אין ``sort``: ה-projection כולל את ``code`` המלא, ומיון בזיכרון על קורפוס
    של עשרות מגה-בייט מתקרב לתקרת ה-32MB של מונגו.
    """
    raw_db = _get_raw_db()
    if raw_db is None:
        return []
    files_collection = _get_files_collection(raw_db)
    if files_collection is None:
        return []

    try:
        from services.chunking_service import CHUNKER_VERSION
    except Exception:  # pragma: no cover - סביבה בלי שכבת ה-chunking
        CHUNKER_VERSION = None

    def _fetch() -> List[Dict[str, Any]]:
        projection = {
            "_id": 1,
            "user_id": 1,
            "file_name": 1,
            "code": 1,
            "content": 1,
            "description": 1,
            "tags": 1,
            "programming_language": 1,
            # חשוב: בלי זה ה-EmbeddingWorker לא יראה את הדגלים ולא יבצע reindex אחרי שדרוג מודל
            "needs_embedding": 1,
            "needs_chunking": 1,
            "contentHash": 1,
            "chunkCount": 1,
            "chunkerVersion": 1,
            "version": 1,
        }

        out: List[Dict[str, Any]] = []
        seen: set = set()

        def _collect(query: Dict[str, Any], remaining: int) -> None:
            if remaining <= 0:
                return
            cursor = files_collection.find(query, projection).limit(remaining)
            for doc in cursor:
                if not isinstance(doc, dict):
                    continue
                doc_id = doc.get("_id")
                if doc_id in seen:
                    continue
                seen.add(doc_id)
                out.append(doc)

        _collect(
            {
                "is_active": True,
                "$or": [
                    {"needs_embedding": True},
                    {"needs_chunking": True},
                    {"contentHash": {"$exists": False}},
                ],
            },
            limit,
        )

        if CHUNKER_VERSION is not None:
            # ``$ne`` תופס גם מסמכים שאין בהם את השדה בכלל — כלומר כל מה
            # שנחתך לפני שהגרסה הוצגה.
            _collect(
                {"is_active": True, "chunkerVersion": {"$ne": CHUNKER_VERSION}},
                limit - len(out),
            )

        return out

    return await asyncio.to_thread(_fetch)


async def save_snippet_chunks(
    user_id: int,
    snippet_id: ObjectId,
    chunks: List[Dict[str, Any]],
) -> int:
    """
    Save snippet chunks (always clears existing chunks first).

    Args:
        user_id: user id
        snippet_id: original snippet id
        chunks: chunks with embeddings

    Returns:
        number of chunks saved
    """
    raw_db = _get_raw_db()
    if raw_db is None:
        return 0
    chunks_collection = _get_snippet_chunks_collection(raw_db)
    if chunks_collection is None:
        return 0

    def _save() -> int:
        chunks_collection.delete_many({"userId": user_id, "snippetId": snippet_id})
        if not chunks:
            return 0
        now = datetime.now(timezone.utc)
        documents = []
        for chunk in chunks:
            # Optional semantic metadata (used to avoid mixing embeddings across model versions)
            embedding_meta: Dict[str, Any] = {}
            for k in ("embeddingModelKey", "embeddingModel", "embeddingApiVersion", "embeddingDim"):
                try:
                    v = chunk.get(k)
                except Exception:
                    v = None
                if v is None:
                    continue
                embedding_meta[k] = v
            documents.append(
                {
                    "userId": user_id,
                    "snippetId": snippet_id,
                    "language": chunk.get("language", "unknown"),
                    "chunkIndex": chunk["chunkIndex"],
                    "codeChunk": chunk["codeChunk"],
                    "startLine": chunk["startLine"],
                    "endLine": chunk["endLine"],
                    "chunkEmbedding": _to_binary_vector(chunk["chunkEmbedding"]),
                    **embedding_meta,
                    "createdAt": now,
                    "updatedAt": now,
                }
            )
        result = chunks_collection.insert_many(documents)
        try:
            return len(result.inserted_ids)
        except Exception:
            return 0

    return await asyncio.to_thread(_save)


# גודל באץ' לשאילתות ``$in``. שומר על מסמכי בקשה קטנים בהרבה מתקרת
# ה-16MB של מונגו, גם במחיקה מרובה של אלפי שמות.
_CHUNK_ID_BATCH = 500


def delete_snippet_chunks(
    user_id: int,
    *,
    snippet_ids: Optional[List[Any]] = None,
    file_name: Optional[str] = None,
    file_names: Optional[List[str]] = None,
    exclude_snippet_id: Optional[Any] = None,
    older_than_version: Optional[int] = None,
) -> int:
    """מוחק צ'אנקים סמנטיים של סניפטים, ומחזיר כמה נמחקו.

    למה סינכרוני: כל הקוראים (``database/repository.py`` ו-``webapp/app.py``)
    הם סינכרוניים. ``save_snippet_chunks`` הוא async כי ה-worker אסינכרוני.

    אפשר להעביר ``snippet_ids`` ישירות, או ``file_name``/``file_names`` — ואז
    נאספים כאן ה-``_id``-ים של אותם שמות קובץ, כי ``delete_file`` וההעברה לסל
    פועלים לפי שם ולא לפי מזהה. ריבוי שמות נאסף בשאילתת ``$in`` אחת ולא
    בלולאה: מחיקה מרובה של 1,000 קבצים הייתה מייצרת 2,000 פעולות סדרתיות.

    ``older_than_version`` הוא **תנאי המחיקה**, ולא רק אופטימיזציה. בנתיב
    שמירת גרסה חדשה, "מחק הכל חוץ ממני" הוא TOCTOU: כששתי שמירות של אותו
    קובץ חופפות, הניקוי של הגרסה הישנה יכול לרוץ **אחרי** שהגרסה החדשה כבר
    נשמרה, ולמחוק את הצ'אנקים שלה. הגרסה החדשה כבר סומנה ``chunkerVersion``
    נוכחי, ולכן היא לא תיבחר שוב לעולם — הקובץ נעלם מהחיפוש הסמנטי לצמיתות,
    וג'וב הניקוי אינו עוזר כי הוא מוחק ואינו בונה. הפתרון: התנאי נכנס
    לשאילתה עצמה (``version < N``) במקום להסתמך על סדר ההרצה.
    ראו ``CORE-PATTERNS.md`` U1 ו-``bugbot-rules/race-toctou.md``.

    ערוץ הכשל: הפונקציה **לא זורקת**. היא מחזירה ``0`` גם כשאין DB וגם
    כשלא נמחק דבר. זו מחיקה אופורטוניסטית — קובץ בלי צ'אנקים הוא מצב תקין
    לגמרי (למשל קובץ שה-worker עדיין לא הגיע אליו) — ולכן ``0`` אינו כשל
    ואין לגזור ממנו הודעת שגיאה. כשלים אמיתיים נרשמים כאירוע.
    """
    raw_db = _get_raw_db()
    if raw_db is None:
        return 0
    chunks_collection = _get_snippet_chunks_collection(raw_db)
    if chunks_collection is None:
        return 0

    ids: List[Any] = list(snippet_ids or [])

    names: List[str] = [str(n) for n in (file_names or []) if n]
    if file_name:
        names.append(str(file_name))
    names = list(dict.fromkeys(names))  # dedup, סדר נשמר

    if names:
        files_collection = _get_files_collection(raw_db)
        if files_collection is not None:
            query: Dict[str, Any] = {"user_id": user_id, "file_name": {"$in": names}}
            if older_than_version is not None:
                # מסמך בלי ``version`` אינו נתפס כאן, וזה הכיוון הבטוח:
                # עדיף להשאיר צ'אנק יתום (הג'וב היומי ינקה אותו) מאשר למחוק
                # את הצ'אנקים של הגרסה הפעילה.
                query["version"] = {"$lt": int(older_than_version)}
            try:
                for doc in files_collection.find(query, {"_id": 1}):
                    if isinstance(doc, dict) and doc.get("_id") is not None:
                        ids.append(doc["_id"])
            except Exception as exc:
                emit_event(
                    "snippet_chunks_delete_error",
                    severity="warn",
                    stage="collect_ids",
                    error=str(exc),
                )
                return 0

    if exclude_snippet_id is not None:
        ids = [i for i in ids if i != exclude_snippet_id]

    # dedup תוך שמירת סדר (ObjectId ניתן ל-hash)
    seen: set = set()
    unique_ids: List[Any] = []
    for i in ids:
        try:
            if i in seen:
                continue
            seen.add(i)
        except TypeError:  # מזהה לא-hashable — נכלול אותו כמו שהוא
            pass
        unique_ids.append(i)

    if not unique_ids:
        return 0

    deleted = 0
    for start in range(0, len(unique_ids), _CHUNK_ID_BATCH):
        batch = unique_ids[start:start + _CHUNK_ID_BATCH]
        try:
            result = chunks_collection.delete_many(
                {"userId": user_id, "snippetId": {"$in": batch}}
            )
        except Exception as exc:
            emit_event(
                "snippet_chunks_delete_error",
                severity="warn",
                stage="delete",
                snippets=len(batch),
                error=str(exc),
            )
            return deleted
        deleted += int(getattr(result, "deleted_count", 0) or 0)

    if deleted:
        emit_event(
            "snippet_chunks_deleted",
            snippets=len(unique_ids),
            chunks=deleted,
        )
    return deleted


def mark_snippets_for_reindex(snippet_ids: List[Any]) -> int:
    """מסמן סניפטים לעיבוד סמנטי מחדש, ומחזיר כמה מסמכים עודכנו.

    משמש בשחזור מסל המיחזור: הצ'אנקים נמחקו בזמן המחיקה, ולכן הקובץ
    המשוחזר צריך לעבור chunking ו-embedding מחדש כדי לחזור לחיפוש הסמנטי.
    לא זורקת; מחזירה ``0`` כשאין DB או כשלא עודכן דבר.
    """
    ids = [i for i in (snippet_ids or []) if i is not None]
    if not ids:
        return 0

    raw_db = _get_raw_db()
    if raw_db is None:
        return 0
    files_collection = _get_files_collection(raw_db)
    if files_collection is None:
        return 0

    try:
        result = files_collection.update_many(
            {"_id": {"$in": ids}},
            {"$set": {"needs_embedding": True, "needs_chunking": True}},
        )
    except Exception as exc:
        emit_event(
            "snippet_chunks_reindex_mark_error",
            severity="warn",
            snippets=len(ids),
            error=str(exc),
        )
        return 0

    modified = int(getattr(result, "modified_count", 0) or 0)
    if modified:
        emit_event("snippet_chunks_marked_for_reindex", snippets=modified)
    return modified


async def is_latest_active_snippet(
    user_id: int,
    file_name: str,
    snippet_id: Any,
) -> bool:
    """האם המסמך הזה הוא הגרסה הפעילה האחרונה של הקובץ.

    למה זה נחוץ: שמירת גרסה חדשה אינה מכבה את הקודמת — ``is_active`` שלה
    נשאר ``True`` — ולכן ``get_snippets_needing_processing`` רואה גם גרסאות
    היסטוריות. בלי הבדיקה הזו כל גרסה הייתה עוברת chunking ו-embedding מלאים
    (קריאות רשת בתשלום), רק כדי שהצינור בחיפוש יזרוק אותה בשלב מאוחר.

    סדר ההשוואה הוא ``file_versions.SEMANTIC_LATEST_VERSION_SORT_BY`` — אותו קבוע
    שצינור החיפוש וג'וב הניקוי קוראים, כי כולם מכריעים על אותם צ'אנקים (רשימת
    הקוראים — ב-docstring של הקבוע).

    בספק — מחזירה ``True``. עדיף לעבד קובץ מיותר מאשר לדלג על קובץ אמיתי.
    """
    if not file_name or snippet_id is None:
        return True

    raw_db = _get_raw_db()
    if raw_db is None:
        return True
    files_collection = _get_files_collection(raw_db)
    if files_collection is None:
        return True

    def _check() -> bool:
        try:
            doc = files_collection.find_one(
                {"user_id": user_id, "file_name": file_name, "is_active": True},
                {"_id": 1},
                sort=list(SEMANTIC_LATEST_VERSION_SORT_BY.items()),
            )
        except Exception:
            return True
        if not isinstance(doc, dict) or doc.get("_id") is None:
            return True
        return doc.get("_id") == snippet_id

    return await asyncio.to_thread(_check)


async def update_snippet_embedding_status(
    snippet_id: ObjectId,
    content_hash: str,
    chunk_count: int,
    *,
    needs_embedding: Optional[bool] = None,
    needs_chunking: Optional[bool] = None,
    embedding_model_key: Optional[str] = None,
    embedding_model: Optional[str] = None,
    embedding_api_version: Optional[str] = None,
    embedding_dim: Optional[int] = None,
    chunker_version: Optional[int] = None,
) -> bool:
    """
    Update embedding status for a snippet.

    ``chunker_version`` נכתב **רק** כשהוא מועבר, וה-worker מעביר אותו רק
    בנתיבים שבהם הטיפול במסמך באמת הסתיים. זו הנקודה שמונעת "רשומה שמתארת
    מצב שלא קרה": אם היינו כותבים אותו בכל עדכון, קובץ שנכשל היה נראה
    כאילו נחתך בגרסה החדשה ולא היה נבחר שוב לעולם.

    ``snippetEmbedding`` לא נכתב מכאן מאז 8.11.2026 — ראו ``SNIPPET_SEMANTIC_FIELDS`` ב-
    ``database/schemas.py``.
    """
    raw_db = _get_raw_db()
    if raw_db is None:
        return False
    files_collection = _get_files_collection(raw_db)
    if files_collection is None:
        return False

    def _update() -> bool:
        resolved_needs_embedding = False if needs_embedding is None else needs_embedding
        resolved_needs_chunking = False if needs_chunking is None else needs_chunking
        update_doc: Dict[str, Any] = {
            "$set": {
                "needs_embedding": resolved_needs_embedding,
                "needs_chunking": resolved_needs_chunking,
                "contentHash": content_hash,
                "chunkCount": chunk_count,
                "embeddingUpdatedAt": datetime.now(timezone.utc),
            }
        }
        # Optional semantic metadata
        if embedding_model_key:
            update_doc["$set"]["embeddingModelKey"] = str(embedding_model_key)
        if embedding_model:
            update_doc["$set"]["embeddingModel"] = str(embedding_model)
        if embedding_api_version:
            update_doc["$set"]["embeddingApiVersion"] = str(embedding_api_version)
        if embedding_dim:
            try:
                update_doc["$set"]["embeddingDim"] = int(embedding_dim)
            except Exception:
                pass
        if chunker_version is not None:
            try:
                update_doc["$set"]["chunkerVersion"] = int(chunker_version)
            except (TypeError, ValueError):
                pass
        result = files_collection.update_one({"_id": snippet_id}, update_doc)
        try:
            return result.modified_count > 0
        except Exception:
            return False

    return await asyncio.to_thread(_update)


def _normalize_pinned_orders(self, user_id: int) -> int:
    """איפוס סדר נעיצות לרצף תקין והסרת כפילויות/עודפים מעבר למקסימום."""
    try:
        cursor = self.collection.find(
            {
                "user_id": user_id,
                "is_pinned": True,
                "is_active": True,
            },
            {
                "_id": 1,
                "file_name": 1,
                "version": 1,
                "pin_order": 1,
                "pinned_at": 1,
            },
        ).sort([("file_name", 1), ("version", -1)])
        pinned = list(cursor)
    except Exception as e:
        logger.error(f"שגיאה ב-normalize_pinned_orders: {e}")
        return 0

    seen_files = set()
    keep: List[Dict[str, Any]] = []
    drop_ids: List[Any] = []
    for doc in pinned:
        file_name = doc.get("file_name")
        if not file_name:
            continue
        if file_name in seen_files:
            if doc.get("_id") is not None:
                drop_ids.append(doc.get("_id"))
            continue
        seen_files.add(file_name)
        keep.append(doc)

    keep.sort(key=lambda d: (
        int(d.get("pin_order", 0) or 0),
        d.get("pinned_at") or datetime.min.replace(tzinfo=timezone.utc),
        str(d.get("_id") or "")
    ))

    if len(keep) > MAX_PINNED_FILES:
        overflow = keep[MAX_PINNED_FILES:]
        for doc in overflow:
            if doc.get("_id") is not None:
                drop_ids.append(doc.get("_id"))
        keep = keep[:MAX_PINNED_FILES]

    for idx, doc in enumerate(keep):
        try:
            self.collection.update_one(
                {"_id": doc.get("_id")},
                {"$set": {"pin_order": idx}},
            )
        except Exception:
            pass

    if drop_ids:
        try:
            unique_drop_ids = list({doc_id for doc_id in drop_ids if doc_id is not None})
            if unique_drop_ids:
                self.collection.update_many(
                    {"_id": {"$in": unique_drop_ids}},
                    {"$set": {
                        "is_pinned": False,
                        "pinned_at": None,
                        "pin_order": 0,
                    }},
                )
        except Exception:
            pass

    return len(keep)


def toggle_pin(self, user_id: int, file_name: str) -> dict:
    """
    נעיצה/ביטול נעיצה של קובץ לדשבורד

    Args:
        user_id: מזהה המשתמש
        file_name: שם הקובץ

    Returns:
        dict עם:
        - success: bool - האם הפעולה הצליחה
        - is_pinned: bool - המצב החדש
        - error: str - הודעת שגיאה (אם יש)
    """
    try:
        try:
            snippet = self.collection.find_one(
                {
                    "user_id": user_id,
                    "file_name": file_name,
                    "is_active": True
                },
                sort=[("version", -1)],
            )
        except TypeError:
            snippet = self.collection.find_one({
                "user_id": user_id,
                "file_name": file_name,
                "is_active": True
            })

        if not snippet:
            return {"success": False, "error": "הקובץ לא נמצא"}

        pinned_doc = None
        try:
            pinned_doc = self.collection.find_one(
                {
                    "user_id": user_id,
                    "file_name": file_name,
                    "is_active": True,
                    "is_pinned": True
                },
                {"pin_order": 1}
            )
        except TypeError:
            pinned_doc = self.collection.find_one(
                {
                    "user_id": user_id,
                    "file_name": file_name,
                    "is_active": True,
                    "is_pinned": True
                }
            )
        current_pinned = bool(pinned_doc) or bool(snippet.get("is_pinned", False))

        # אם רוצים לנעוץ - בדוק מגבלת כמות
        if not current_pinned:
            pinned_count = get_pinned_count(self, user_id)
            if pinned_count >= MAX_PINNED_FILES:
                return {
                    "success": False,
                    "error": f"ניתן לנעוץ עד {MAX_PINNED_FILES} קבצים. הסר נעיצה מקובץ אחר."
                }

            # קבע סדר - אחרון בתור
            next_order = pinned_count

            now = datetime.now(timezone.utc)
            self.collection.update_many(
                {"user_id": user_id, "file_name": file_name, "is_active": True},
                {"$set": {
                    "is_pinned": False,
                    "pinned_at": None,
                    "pin_order": 0,
                }}
            )
            # ``pinned_at`` מתעד את הנעיצה. ``updated_at`` נשאר על העריכה
            # האחרונה של התוכן — נעיצה אינה עריכה. בלי ההפרדה הזו קובץ שמעולם
            # לא נערך היה מציג "עודכן" (``file_was_edited``), וכל גרסאותיו היו
            # מציפות את היסטוריית הפעולות בדשבורד ברגע הנעיצה או הסרתה.
            self.collection.update_one(
                {"_id": snippet.get("_id")},
                {"$set": {
                    "is_pinned": True,
                    "pinned_at": now,
                    "pin_order": next_order,
                }}
            )

            # בדיקה נוספת נגד רייס קונדישנס + איפוס סדר
            new_count = get_pinned_count(self, user_id)
            if new_count > MAX_PINNED_FILES:
                self.collection.update_many(
                    {"user_id": user_id, "file_name": file_name, "is_active": True},
                    {"$set": {
                        "is_pinned": False,
                        "pinned_at": None,
                        "pin_order": 0,
                    }}
                )
                _normalize_pinned_orders(self, user_id)
                return {
                    "success": False,
                    "error": f"ניתן לנעוץ עד {MAX_PINNED_FILES} קבצים. הסר נעיצה מקובץ אחר."
                }

            _normalize_pinned_orders(self, user_id)

            logger.info(f"קובץ {file_name} נעוץ לדשבורד עבור משתמש {user_id}")
            return {"success": True, "is_pinned": True}

        else:
            # ביטול נעיצה
            self.collection.update_many(
                {"user_id": user_id, "file_name": file_name, "is_active": True},
                {"$set": {
                    "is_pinned": False,
                    "pinned_at": None,
                    "pin_order": 0,
                }}
            )
            _normalize_pinned_orders(self, user_id)

            logger.info(f"קובץ {file_name} הוסר מנעוצים עבור משתמש {user_id}")
            return {"success": True, "is_pinned": False}

    except Exception as e:
        logger.error(f"שגיאה ב-toggle_pin: {e}")
        return {"success": False, "error": str(e)}


def get_pinned_files(self, user_id: int) -> List[Dict]:
    """
    קבלת כל הקבצים הנעוצים של משתמש

    Returns:
        רשימת קבצים נעוצים ממוינים לפי סדר
    """
    try:
        # Smart Projection - ללא שדות כבדים!
        try:
            from .repository import HEAVY_FIELDS_EXCLUDE_PROJECTION
            projection: Dict[str, int] = dict(HEAVY_FIELDS_EXCLUDE_PROJECTION)
        except Exception:
            projection = {
                # שדות קלים בלבד
                "file_name": 1,
                "programming_language": 1,
                "tags": 1,
                "description": 1,
                "pinned_at": 1,
                "pin_order": 1,
                "updated_at": 1,
                "file_size": 1,
                "lines_count": 1,
                "_id": 1
                # ⚠️ ללא: code, content, raw_data
            }

        # NOTE:
        # `is_pinned: true` אמור להופיע רק על הגרסה האחרונה של הקובץ (נכפה ב-toggle_pin וב-save_code_snippet),
        # ולכן אין צורך ב-$sort/$group/$first על כל הגרסאות של המשתמש.
        query = {
            "user_id": user_id,
            "is_active": True,
            "is_pinned": True,
        }

        # הגנה: אם יש דאטה ישן/תקול שבו כמה גרסאות עדיין נעוצות, נמשוך קצת יותר ונסנן כפילויות לפי file_name.
        soft_limit = MAX_PINNED_FILES * 3
        cursor = (
            self.collection.find(query, projection)
            .sort([("pin_order", 1), ("pinned_at", -1), ("version", -1)])
            .limit(soft_limit)
        )
        docs = list(cursor or [])

        # Dedup by file_name (keep first by sort order)
        out: List[Dict[str, Any]] = []
        seen = set()
        for d in docs:
            fn = (d or {}).get("file_name")
            if not fn or fn in seen:
                continue
            seen.add(fn)
            out.append(d)
            if len(out) >= MAX_PINNED_FILES:
                break
        return out

    except Exception as e:
        logger.error(f"שגיאה ב-get_pinned_files: {e}")
        return []


def get_pinned_count(self, user_id: int) -> int:
    """ספירת קבצים נעוצים"""
    try:
        # NOTE:
        # ברירת המחדל: is_pinned אמור להיות true רק על גרסה אחת לכל file_name,
        # אבל אם יש "dirty data" (כמה גרסאות עדיין נעוצות) count_documents ייתן ספירה גבוהה מדי
        # ויחסום נעיצה חדשה בטעות. לכן נספור ייחודי לפי file_name.
        query = {"user_id": user_id, "is_active": True, "is_pinned": True}
        try:
            names = self.collection.distinct("file_name", query) or []
            return int(len(names))
        except Exception:
            # fallback: אם distinct נכשל, נחזור לספירת מסמכים (ייתכן overcount בדאטה מלוכלך)
            return int(self.collection.count_documents(query) or 0)
    except Exception as e:
        logger.error(f"שגיאה בספירת נעוצים: {e}")
        return 0


def is_pinned(self, user_id: int, file_name: str) -> bool:
    """בדיקה אם קובץ נעוץ"""
    try:
        snippet = self.collection.find_one(
            {"user_id": user_id, "file_name": file_name, "is_active": True, "is_pinned": True},
            {"_id": 1}
        )
        return bool(snippet)
    except Exception as e:
        logger.error(f"שגיאה ב-is_pinned: {e}")
        return False


def reorder_pinned(self, user_id: int, file_name: str, new_order: int) -> bool:
    """
    שינוי סדר קובץ נעוץ (drag & drop בעתיד)

    Args:
        user_id: מזהה המשתמש
        file_name: שם הקובץ להזזה
        new_order: המיקום החדש (0-based)

    Returns:
        True אם הצליח
    """
    try:
        snippet = self.collection.find_one({
            "user_id": user_id,
            "file_name": file_name,
            "is_pinned": True,
            "is_active": True
        })

        if not snippet:
            return False

        old_order = snippet.get("pin_order", 0)
        pinned_count = get_pinned_count(self, user_id)

        # וידוא גבולות
        new_order = max(0, min(new_order, pinned_count - 1))

        if old_order == new_order:
            return True

        # עדכון סדרים של קבצים אחרים
        if new_order > old_order:
            # הזזה למטה - הקטן סדר של כל מי שבאמצע
            self.collection.update_many(
                {
                    "user_id": user_id,
                    "is_pinned": True,
                    "is_active": True,
                    "pin_order": {"$gt": old_order, "$lte": new_order}
                },
                {"$inc": {"pin_order": -1}}
            )
        else:
            # הזזה למעלה - הגדל סדר של כל מי שבאמצע
            self.collection.update_many(
                {
                    "user_id": user_id,
                    "is_pinned": True,
                    "is_active": True,
                    "pin_order": {"$gte": new_order, "$lt": old_order}
                },
                {"$inc": {"pin_order": 1}}
            )

        # עדכון הקובץ עצמו
        self.collection.update_many(
            {"user_id": user_id, "file_name": file_name, "is_active": True},
            {"$set": {"pin_order": new_order}}
        )

        return True

    except Exception as e:
        logger.error(f"שגיאה ב-reorder_pinned: {e}")
        return False


# --- שכבת ה-no-op ---------------------------------------------------------
#
# ברמת המודול ולא בתוך ``connect()``: כשהמחלקות האלה היו מוגדרות בתוך
# closure הן נבנו מחדש בכל קריאה, ולא היה שום מקום שממנו טסט יכול היה
# להגיע אליהן — כלומר שכבת ה-no-op לא הייתה ניתנת לבדיקה כלל.
class NoOpCursor(list):
    """קורסור ריק שתומך בשרשור כמו של PyMongo.

    ``find()`` שהחזיר ``[]`` נראה תמים, אבל כל קורא שכותב
    ``find(...).limit(n)`` — הצורה הרגילה מול PyMongo — קיבל
    ``AttributeError`` על ``list``. במצב no-op הקוד אמור לקבל
    "אין נתונים", לא לקרוס.
    """

    def limit(self, *_args, **_kwargs):
        return self

    def skip(self, *_args, **_kwargs):
        return self

    def sort(self, *_args, **_kwargs):
        return self

    def batch_size(self, *_args, **_kwargs):
        return self


class NoOpCollection:
    def insert_one(self, *args, **kwargs):
        return SimpleNamespace(inserted_id=None)
    def update_one(self, *args, **kwargs):
        return _noop_update_result()
    def update_many(self, *args, **kwargs):
        return _noop_update_result()
    def delete_one(self, *args, **kwargs):
        return SimpleNamespace(deleted_count=0)
    def delete_many(self, *args, **kwargs):
        return SimpleNamespace(deleted_count=0)
    def find_one(self, *args, **kwargs):
        return None
    def find_one_and_update(self, *args, **kwargs):
        return None
    def aggregate(self, *args, **kwargs):
        return []
    def count_documents(self, *args, **kwargs):
        # Mimic PyMongo API; in no-op mode we report zero
        return 0
    def create_index(self, *args, **kwargs):
        return None
    def create_indexes(self, *args, **kwargs):
        return None
    def list_indexes(self, *args, **kwargs):
        return []
    def drop_index(self, *args, **kwargs):
        return None
    def find(self, *args, **kwargs):
        return NoOpCursor()


class NoOpDB:
    def __init__(self):
        self._collections: Dict[str, NoOpCollection] = {}
    def __getitem__(self, name: str) -> NoOpCollection:
        if name not in self._collections:
            self._collections[name] = NoOpCollection()
        return self._collections[name]
    def __getattr__(self, name: str) -> NoOpCollection:
        # מאפשר גישה בסגנון נקודה: db.users, db.large_files, וכו'
        if name.startswith('_'):
            raise AttributeError(name)
        return self.__getitem__(name)
    @property
    def name(self) -> str:
        return "noop_db"


class DatabaseManager:
    """אחראי על חיבור MongoDB והגדרת אינדקסים."""

    # --- Profiler hard-disable (Kill Switch) ---
    # דגל "קשיח" ברמת הקוד:
    # - True  => הפרופיילר יכול לעבוד (ועדיין נשלט ע"י ENV כמו PROFILER_ENABLED)
    # - False => הפרופיילר כבוי לחלוטין, גם אם ENV אומר להפעיל
    ENABLE_PROFILING: bool = True

    # --- Diagnostics: instance counter (sanity check for accidental re-creation) ---
    _INSTANCES_CREATED: int = 0

    client: Optional[Any]
    db: Optional[DBLike]
    collection: CollectionLike
    large_files_collection: CollectionLike
    backup_ratings_collection: Optional[CollectionLike]
    internal_shares_collection: Optional[CollectionLike]
    community_library_collection: Optional[CollectionLike]
    snippets_collection: Optional[CollectionLike]
    shared_themes_collection: Optional[CollectionLike]
    _repo: Optional[Any]

    def __init__(self):
        try:
            type(self)._INSTANCES_CREATED += 1
        except Exception:
            pass
        self.client = None
        self.db = None
        # תאימות לשכבות שמצפות ל-db_name (למשל JobTracker במדריכים)
        self.db_name = ""
        # אתחול לאובייקטים שאינם None כדי לעמוד בטייפים
        self.collection = _StubCollection()
        self.large_files_collection = _StubCollection()
        self.backup_ratings_collection = _StubCollection()
        self.internal_shares_collection = _StubCollection()
        self.community_library_collection = _StubCollection()
        self.snippets_collection = _StubCollection()
        self.shared_themes_collection = _StubCollection()
        self._repo = None
        self._db_connected = False
        self._reconnect_timer: Optional[threading.Timer] = None
        self.connect()

    @classmethod
    def instances_created(cls) -> int:
        try:
            return int(getattr(cls, "_INSTANCES_CREATED", 0) or 0)
        except Exception:
            return 0

    def connect(self):
        # Docs build / CI: אפשר לנטרל חיבור למסד כדי למנוע שגיאות בזמן בניית דוקס
        disable_db = str(os.getenv("DISABLE_DB", "")).lower() in {"1", "true", "yes"} or \
                     str(os.getenv("SPHINX_MOCK_IMPORTS", "")).lower() in {"1", "true", "yes"}

        def _init_noop_collections():
            self.client = None
            self.db = NoOpDB()
            try:
                self.db_name = str(getattr(self.db, "name", "") or "noop_db")
            except Exception:
                self.db_name = "noop_db"
            self.collection = NoOpCollection()
            self.large_files_collection = NoOpCollection()
            self.backup_ratings_collection = NoOpCollection()
            self.internal_shares_collection = NoOpCollection()
            self.community_library_collection = NoOpCollection()
            self.snippets_collection = NoOpCollection()
            self.shared_themes_collection = NoOpCollection()

        # אם pymongo לא מותקן (למשל בסביבת בדיקות קלה) — עבור למצב no-op
        if not _PYMONGO_AVAILABLE:
            _init_noop_collections()
            # Intentional disable: mark as "connected" so the app doesn't
            # try to wait for background reconnect.
            self._db_connected = True
            emit_event("db_disabled", reason="pymongo_not_available")
            return

        if disable_db:
            _init_noop_collections()
            # Intentional disable: mark as "connected" so the app doesn't
            # try to wait for background reconnect.
            self._db_connected = True
            emit_event("db_disabled", reason="docs_or_ci_mode")
            return

        try:
            # Register slow command listener once (best-effort)
            global _MONGO_MONITORING_REGISTERED
            if not _MONGO_MONITORING_REGISTERED:
                try:
                    outer_self = self

                    def _profiler_enabled() -> bool:
                        try:
                            # Hard-disable flag in code (even if ENV says enabled)
                            if not bool(getattr(outer_self, "ENABLE_PROFILING", True)):
                                return False
                            v = os.getenv("PROFILER_ENABLED", "true")
                            return str(v).strip().lower() in {"1", "true", "yes", "y", "on"}
                        except Exception:
                            # Fail-safe: אם יש תקלה בקריאת ENV, נשאיר כבוי (כדי לא להעמיס)
                            return False

                    def _profiler_threshold_ms() -> float:
                        # PROFILER_SLOW_THRESHOLD_MS controls recording into the profiler.
                        # It should NOT control slow_mongo log emission (that is controlled by DB_SLOW_MS).
                        raw = os.getenv("PROFILER_SLOW_THRESHOLD_MS", "").strip()
                        if raw:
                            try:
                                return float(raw)
                            except Exception:
                                return 1000.0
                        # Backward-compat: if profiler threshold isn't set but legacy DB_SLOW_MS is set (>0),
                        # use it as a reasonable profiler threshold.
                        raw2 = os.getenv("DB_SLOW_MS", "").strip()
                        if raw2:
                            try:
                                v = float(raw2)
                                if v > 0:
                                    return v
                            except Exception:
                                pass
                        # שיכוך כאבים: ברירת מחדל 1000ms כדי לא לתעד כל latency "רגיל" ברשת איטית
                        return 1000.0

                    def _slow_mongo_log_threshold_ms() -> float:
                        # DB_SLOW_MS controls the slow_mongo warning log.
                        # Docs/Config Inspector define default as 0 (disabled).
                        raw = os.getenv("DB_SLOW_MS", "").strip()
                        if not raw:
                            return 0.0
                        try:
                            return float(raw)
                        except Exception:
                            return 0.0

                    def _get_profiler_service():
                        # Lazy import to avoid hard dependency / circular imports at startup
                        try:
                            from services.query_profiler_service import PersistentQueryProfilerService  # type: ignore
                        except Exception:
                            return None
                        svc = getattr(outer_self, "_profiler_service", None)
                        if svc is not None:
                            return svc
                        try:
                            svc = PersistentQueryProfilerService(
                                db_manager=outer_self,
                                slow_threshold_ms=int(_profiler_threshold_ms() or 1000),
                            )
                            setattr(outer_self, "_profiler_service", svc)
                            return svc
                        except Exception:
                            return None

                    def _extract_collection_and_query(command_name: str, command: Dict[str, Any]) -> tuple[str, Dict[str, Any]]:
                        cmd = command or {}
                        coll = ""
                        query: Dict[str, Any] = {}

                        try:
                            if command_name in {"find", "aggregate", "count", "distinct"}:
                                coll = str(cmd.get(command_name) or "")
                            elif command_name in {"insert", "update", "delete", "findAndModify"}:
                                # These commands store collection name under the command key
                                coll = str(cmd.get(command_name) or "")
                        except Exception:
                            coll = ""

                        try:
                            if command_name == "find":
                                query = cmd.get("filter") or cmd.get("query") or {}
                            elif command_name == "aggregate":
                                pipeline = cmd.get("pipeline")
                                query = {"pipeline": pipeline} if isinstance(pipeline, list) else {}
                            elif command_name == "update":
                                updates = cmd.get("updates") or []
                                if isinstance(updates, list) and updates:
                                    first = updates[0] if isinstance(updates[0], dict) else {}
                                    query = first.get("q") or {}
                            elif command_name == "delete":
                                deletes = cmd.get("deletes") or []
                                if isinstance(deletes, list) and deletes:
                                    first = deletes[0] if isinstance(deletes[0], dict) else {}
                                    query = first.get("q") or {}
                            elif command_name == "findAndModify":
                                query = cmd.get("query") or {}
                        except Exception:
                            query = {}

                        if not isinstance(query, dict):
                            query = {"raw": str(query)}
                        return coll, query

                    class _SlowMongoListener(_pymongo_monitoring.CommandListener):  # type: ignore[attr-defined]
                        def __init__(self):
                            # שומר הקשר בין התחלת בקשה לסיומה
                            self._requests = {}

                        def started(self, event):  # type: ignore[override]
                            try:
                                request_id = getattr(event, "request_id", None)
                                if request_id is None:
                                    return

                                cmd_name = str(getattr(event, "command_name", "") or "")
                                if cmd_name.lower() == "explain":
                                    return

                                command = getattr(event, "command", None) or {}
                                if not isinstance(command, dict):
                                    return

                                # חילוץ המידע כבר בהתחלה - כשהוא זמין
                                coll, query = _extract_collection_and_query(cmd_name, command)

                                # שמירה בהקשר הבקשה
                                if coll:
                                    self._requests[request_id] = {
                                        "coll": coll,
                                        "query": query,
                                        "cmd_name": cmd_name,
                                        "db": str(getattr(event, "database_name", "") or ""),
                                    }
                            except Exception:
                                pass

                        def succeeded(self, event):  # type: ignore[override]
                            # שליפת הקשר הבקשה
                            request_id = getattr(event, "request_id", None)
                            req_data = self._requests.pop(request_id, None) if request_id is not None else None

                            try:
                                dur_ms = float(getattr(event, 'duration_micros', 0) or 0) / 1000.0
                                # --- slow_mongo warning log (controlled by DB_SLOW_MS) ---
                                slow_log_ms = float(_slow_mongo_log_threshold_ms() or 0.0)
                                if slow_log_ms and dur_ms > slow_log_ms:
                                    try:
                                        logger.warning(
                                            'slow_mongo',
                                            extra={
                                                'cmd': getattr(event, 'command_name', ''),
                                                'db': getattr(event, 'database_name', ''),
                                                'ms': round(dur_ms, 1),
                                            },
                                        )
                                    except Exception:
                                        pass

                                # --- Query Performance Profiler (independent of DB_SLOW_MS) ---
                                try:
                                    if not _profiler_enabled():
                                        return

                                    profiler_slow_ms = float(_profiler_threshold_ms() or 0.0)
                                    if profiler_slow_ms and dur_ms <= profiler_slow_ms:
                                        return

                                    # אם אין לנו את המידע מ-started, אי אפשר להקליט
                                    if not req_data:
                                        return

                                    coll = req_data["coll"]
                                    # מניעת רקורסיה
                                    if coll in outer_self.profiler_guard_collections():
                                        return

                                    profiler = _get_profiler_service()
                                    if profiler is None:
                                        return

                                    client_info = {
                                        "db": req_data["db"],
                                        "cmd": req_data["cmd_name"],
                                    }

                                    # רישום סינכרוני. ה-CommandListener של pymongo הוא סינכרוני,
                                    # ולכן הרישום נעשה כאן ישירות.
                                    #
                                    # קודם לכן הקוד תיזמן קורוטינה: create_task כשנראתה לולאה
                                    # רצה, ואחרת asyncio.run. תחת gevent הלולאה ה"רצה" שנראית
                                    # עלולה להיות של גרינלט אחר (מצב ה-loop של asyncio נשמר
                                    # ברמת ה-OS thread, וגרינלטים חולקים thread) — והמשימה
                                    # נתלתה על לולאה שנסגרת מיד. התוצאה: הרשומה אבדה בשקט,
                                    # בלי חריגה ובלי לוג. אומת בשחזור.
                                    profiler.record_slow_query_sync(
                                        collection=coll,
                                        operation=req_data["cmd_name"],
                                        query=req_data["query"],
                                        execution_time_ms=float(dur_ms),
                                        client_info=client_info,
                                    )
                                except Exception as e:
                                    # החזרת לוג שגיאה למקרה הצורך
                                    logger.error(f"Profiler Error: {str(e)}")
                            except Exception:
                                pass

                        def failed(self, event):  # type: ignore[override]
                            # ניקוי זיכרון במקרה של כישלון
                            request_id = getattr(event, "request_id", None)
                            if request_id is not None:
                                self._requests.pop(request_id, None)
                    _pymongo_monitoring.register(_SlowMongoListener())  # type: ignore[attr-defined]
                    _MONGO_MONITORING_REGISTERED = True
                except Exception:
                    pass
            # קריאת ערכים מה-ENV דרך config, עם ברירות מחדל שמרניות
            kwargs = dict(
                maxPoolSize=getattr(config, "MONGODB_MAX_POOL_SIZE", 50),
                minPoolSize=getattr(config, "MONGODB_MIN_POOL_SIZE", 5),
                maxIdleTimeMS=getattr(config, "MONGODB_MAX_IDLE_TIME_MS", 30_000),
                waitQueueTimeoutMS=getattr(config, "MONGODB_WAIT_QUEUE_TIMEOUT_MS", 5_000),
                serverSelectionTimeoutMS=getattr(config, "MONGODB_SERVER_SELECTION_TIMEOUT_MS", 5_000),
                socketTimeoutMS=getattr(config, "MONGODB_SOCKET_TIMEOUT_MS", 20_000),
                connectTimeoutMS=getattr(config, "MONGODB_CONNECT_TIMEOUT_MS", 10_000),
                retryWrites=getattr(config, "MONGODB_RETRY_WRITES", True),
                retryReads=getattr(config, "MONGODB_RETRY_READS", True),
                tz_aware=True,
                tzinfo=timezone.utc,
            )
            # אפשר appName אם ניתן
            appname = getattr(config, "MONGODB_APPNAME", None)
            if appname:
                kwargs["appname"] = appname

            # דחיסה (compressors) — רשימת קומפרסורים מופרדת בפסיקים
            try:
                compressors_raw = (
                    getattr(config, "MONGODB_COMPRESSORS", None)
                    or os.getenv("MONGODB_COMPRESSORS", "")
                )
                if compressors_raw:
                    compressors_list = [c.strip() for c in str(compressors_raw).split(",") if c and str(c).strip()]
                    if compressors_list:
                        kwargs["compressors"] = compressors_list
            except Exception:
                pass

            # heartbeatFrequencyMS — תדירות דופק השרת
            try:
                hb = int(getattr(config, "MONGODB_HEARTBEAT_FREQUENCY_MS", 10_000))
                if hb and hb > 0:
                    kwargs["heartbeatFrequencyMS"] = hb
            except Exception:
                pass

            mongo_url = getattr(config, "MONGODB_URL", None) or os.getenv("MONGODB_URL")
            if not mongo_url:
                raise RuntimeError("MONGODB_URL is not configured")

            database_name = getattr(config, "DATABASE_NAME", None) or os.getenv("DATABASE_NAME", "code_keeper_bot")
            try:
                self.db_name = str(database_name or "")
            except Exception:
                self.db_name = ""

            # Retry with exponential backoff for transient network / Atlas issues
            try:
                max_retries = max(int(os.getenv("MONGODB_CONNECT_MAX_RETRIES", "4")), 1)
            except (ValueError, TypeError):
                max_retries = 4
            try:
                retry_base_delay = float(os.getenv("MONGODB_CONNECT_RETRY_BASE_DELAY", "2"))
            except (ValueError, TypeError):
                retry_base_delay = 2.0

            last_err: Optional[Exception] = None
            for attempt in range(1, max_retries + 1):
                try:
                    self.client = MongoClient(
                        mongo_url,
                        **kwargs,
                    )
                    self.db = self.client[database_name]
                    self.collection = self.db.code_snippets
                    self.large_files_collection = self.db.large_files
                    self.backup_ratings_collection = self.db.backup_ratings
                    self.internal_shares_collection = self.db.internal_shares
                    # Shared Themes public catalog
                    try:
                        self.shared_themes_collection = self.db.shared_themes
                    except Exception:
                        self.shared_themes_collection = None
                    # Community Library public catalog
                    try:
                        self.community_library_collection = self.db.community_library_items
                    except Exception:
                        self.community_library_collection = None
                    # Snippets library collection
                    try:
                        self.snippets_collection = self.db.snippets
                    except Exception:
                        self.snippets_collection = None
                    self.client.admin.command('ping')
                    last_err = None
                    break
                except Exception as conn_err:
                    last_err = conn_err
                    # Close stale client to avoid orphaned threads
                    try:
                        if self.client is not None:
                            self.client.close()
                    except Exception:
                        pass
                    if attempt < max_retries:
                        delay = retry_base_delay * (2 ** (attempt - 1))
                        emit_event(
                            "db_connection_retry",
                            severity="warn",
                            attempt=attempt,
                            max_retries=max_retries,
                            delay=delay,
                            error=str(conn_err),
                        )
                        time.sleep(delay)

            if last_err is not None:
                raise last_err

            # יצירת אינדקסים קריטיים (בנייה ברקע) לשיפור ביצועים ולמניעת COLLSCAN
            self._create_indexes()
            self._db_connected = True
            emit_event("db_connected", severity="info")
        except Exception as e:
            # Graceful degradation: fall back to NoOp so the app can start,
            # then attempt to reconnect in the background.
            _init_noop_collections()
            self._db_connected = False
            emit_event(
                "db_connection_fallback_noop",
                severity="error",
                error=str(e),
                will_retry_in_background=True,
            )
            self._schedule_background_reconnect(kwargs if 'kwargs' in dir() else {}, mongo_url if 'mongo_url' in dir() else None, database_name if 'database_name' in dir() else None)

    def _schedule_background_reconnect(
        self,
        kwargs: Dict[str, Any],
        mongo_url: Optional[str],
        database_name: Optional[str],
        delay: float = 5.0,
        max_bg_attempts: int = 10,
        _attempt: int = 1,
    ) -> None:
        """רץ ברקע ומנסה להתחבר מחדש ל-MongoDB בלי לחסום את האפליקציה."""
        if not mongo_url or not database_name:
            return

        def _try_reconnect():
            try:
                client = MongoClient(mongo_url, **kwargs)
                client.admin.command('ping')
                # Build all new state into locals first — if anything fails,
                # self stays in NoOp mode (no partial/corrupted state).
                db = client[database_name]
                new_db_name = str(database_name or "")
                new_collections = {
                    "collection": db.code_snippets,
                    "large_files_collection": db.large_files,
                    "backup_ratings_collection": db.backup_ratings,
                    "internal_shares_collection": db.internal_shares,
                    "shared_themes_collection": db.shared_themes,
                    "community_library_collection": db.community_library_items,
                    "snippets_collection": db.snippets,
                }
                # Swap onto self atomically (as atomic as Python allows).
                self.client = client
                self.db = db
                self.db_name = new_db_name
                for attr, col in new_collections.items():
                    setattr(self, attr, col)
                self._db_connected = True
                self._repo = None  # Reset so it re-creates with live DB
                try:
                    self._create_indexes()
                except Exception:
                    pass
                emit_event("db_reconnected_background", severity="info", attempt=_attempt)
            except Exception as e:
                emit_event(
                    "db_background_reconnect_failed",
                    severity="warn",
                    attempt=_attempt,
                    max_attempts=max_bg_attempts,
                    error=str(e),
                )
                try:
                    client.close()
                except Exception:
                    pass
                # Never give up: main.py now does a passive wait instead of SystemExit,
                # so if we stop scheduling here the app would spin forever without any
                # active reconnect attempt. Exponential backoff is capped at 300s, so
                # load stays bounded. We emit a one-time escalation event when the
                # historical max is crossed, for observability.
                if _attempt == max_bg_attempts:
                    emit_event(
                        "db_background_reconnect_escalating",
                        severity="error",
                        attempt=_attempt,
                        note="continuing with capped backoff",
                    )
                next_delay = min(delay * 1.5, 300.0)
                self._schedule_background_reconnect(
                    kwargs, mongo_url, database_name,
                    delay=next_delay, max_bg_attempts=max_bg_attempts,
                    _attempt=_attempt + 1,
                )

        timer = threading.Timer(delay, _try_reconnect)
        timer.daemon = True
        timer.name = f"mongodb-reconnect-{_attempt}"
        self._reconnect_timer = timer
        timer.start()

    @property
    def is_connected(self) -> bool:
        """האם אין על מה לחכות: יש חיבור, **או** שהמסד נוטרל בכוונה.

        בניטרול מכוון ``connect()`` מאתחל קולקציות NoOp ומחזיר כאן ``True``, ולולאת
        ההמתנה שב-``main()`` נשענת על זה כדי לא לחכות לחיבור שלא יגיע. לכן זו אינה
        התשובה ל"האם כתיבה מגיעה למסד" — לזה ``has_real_database``.
        """
        return self._db_connected

    @property
    def has_real_database(self) -> bool:
        """האם כתיבה מגיעה למסד אמיתי: מחובר, והמסד אינו ``NoOpDB``.

        במצב NoOp כל כתיבה "מצליחה" בלי לעשות דבר, ולכן מי שמדווח למשתמש על פעולה
        שבוצעה בודק את זה ולא את ``is_connected`` (K11).

        הדגל נקרא לפני המסד: החיבור מחדש ברקע מציב את ``_db_connected`` אחרון,
        ולכן מי שרואה אותו דלוק רואה כבר את המסד החדש. ``is not None`` ולא אמת
        בוליאנית, כי ``Database`` של pymongo זורק על ``bool()``.
        """
        if not self._db_connected:
            return False
        db = self.db
        return db is not None and not isinstance(db, NoOpDB)

    # --- Lazy repository accessor to avoid circular imports ---
    def _get_repo(self):
        if self._repo is None:
            from .repository import Repository  # local import to avoid circular dependency
            self._repo = Repository(self)
        return self._repo

    def safe_create_index(
        self,
        collection_name: str,
        keys: List[Tuple[str, int]],
        *,
        name: Optional[str] = None,
        unique: bool = False,
        background: bool = True,
        enforce: bool = False,
        partial_filter_expression: Optional[Dict[str, Any]] = None,
        expire_after_seconds: Optional[int] = None,
    ) -> bool:
        """יוצר אינדקס בצורה בטוחה וב-Background.

        מטרות:
        - להימנע מקריסה אם קיים אינדקס *זהה* עם שם אחר (IndexOptionsConflict / "already exists")
        - לא להסתיר תקלות אמיתיות (חיבור/הרשאות/duplicate keys וכו')
        - לאפשר "אכיפה" (drop+create) רק לאינדקסים קריטיים כשיש mismatch אמיתי

        Returns:
            ``True`` אם האינדקס נמצא במצב המבוקש בסוף הקריאה (נוצר, כבר קיים, או
            עודכן), ו-``False`` בכל כשל. **הפונקציה אינה זורקת**, ולכן זה ערוץ
            הכשל היחיד שלה: קורא שמפיל אינדקס קיים לפני הקריאה חייב לבדוק את
            הערך הזה, אחרת כשל משאיר אותו בלי אינדקס בלי שאף חריגה תסמן זאת
            (דפוס K11 ב-amir-bug-patterns). רוב הקוראים מתעלמים ממנו בכוונה —
            אינדקס שלא נוצר הוא איטיות, לא אובדן נתונים.

        Args:
            partial_filter_expression: אופציונלי - תנאי סינון לאינדקס חלקי (Partial Index).
                                       מאפשר לאנדקס רק חלק מהמסמכים לפי פילטר.
            expire_after_seconds: אופציונלי - יוצר אינדקס TTL שמוחק מסמכים אחרי X שניות.
                                  שם הפרמטר ב-pymongo הוא ``expireAfterSeconds``
                                  (מקור: pymongo/synchronous/collection.py, create_index).
                                  ⚠️ אינדקס TTL מוחק נתונים בפועל — לא להוסיף בלי כוונה מפורשת.
                                  אם כבר קיים אינדקס TTL על אותו מפתח באורך חלון אחר —
                                  **גם בשם אחר** — הוא מתעדכן ב-``collMod`` והשם שלו נשמר.
                                  אינדקס TTL חייב להיות חד-שדה: *"TTL indexes are
                                  single-field indexes. Compound indexes do not support TTL
                                  and ignore the expireAfterSeconds option"*
                                  (מקור: https://www.mongodb.com/docs/manual/core/index-ttl/).
        """
        db = getattr(self, "db", None)
        if db is None:
            return False

        try:
            collection = db[collection_name]
        except Exception as e:
            emit_event(
                "db_create_index_error",
                severity="warn",
                collection=collection_name,
                index_name=name or "",
                error=f"failed_to_get_collection: {e}",
            )
            return False

        # ולידציה מקדימה של keys כדי לא לקרוס על int(v)
        desired_keys: List[Tuple[str, int]] = []
        invalid_count = 0
        for k, v in (keys or []):
            if k is None:
                continue
            try:
                direction = int(v)
            except (TypeError, ValueError):
                invalid_count += 1
                continue
            desired_keys.append((str(k), direction))

        if not desired_keys:
            emit_event(
                "db_create_index_skipped",
                severity="warn",
                collection=collection_name,
                index_name=name or "",
                reason="no_valid_keys",
                invalid_keys_count=invalid_count,
            )
            return False

        if invalid_count:
            emit_event(
                "db_create_index_invalid_keys",
                severity="warn",
                collection=collection_name,
                index_name=name or "",
                invalid_keys_count=invalid_count,
            )

        def _existing_indexes() -> List[Dict[str, Any]]:
            try:
                out = list(collection.list_indexes())
                return [idx for idx in out if isinstance(idx, dict)]
            except Exception:
                return []

        def _index_matches(idx: Dict[str, Any]) -> bool:
            try:
                key_doc = idx.get("key", {})
                if isinstance(key_doc, dict):
                    existing_keys = [(str(k), int(v)) for k, v in list(key_doc.items())]
                else:
                    return False

                if existing_keys != desired_keys:
                    return False

                # unique הוא אופציה קריטית (אם אנחנו מבקשים unique חייב להיות unique)
                existing_unique = bool(idx.get("unique", False))
                if bool(unique) != existing_unique:
                    return False

                # partialFilterExpression: partial index vs non-partial are different indexes
                existing_partial = idx.get("partialFilterExpression")
                if partial_filter_expression is not None:
                    # We want a partial index - existing must have same filter
                    if existing_partial != partial_filter_expression:
                        return False
                else:
                    # We want a non-partial index - existing must not be partial
                    if existing_partial is not None:
                        return False

                # TTL: אינדקס עם expireAfterSeconds שונה הוא אינדקס אחר לכל דבר.
                # בלי ההשוואה הזו, שינוי retention היה נבלע בשקט ("כבר קיים") והנתונים
                # היו ממשיכים להימחק לפי הערך הישן.
                existing_expire = idx.get("expireAfterSeconds")
                if expire_after_seconds is not None:
                    if existing_expire is None or int(existing_expire) != int(expire_after_seconds):
                        return False
                else:
                    if existing_expire is not None:
                        return False

                return True
            except Exception:
                return False

        def _ttl_sibling(idx: Dict[str, Any]) -> bool:
            """אינדקס קיים על אותו מפתח בדיוק, שנבדל מהמבוקש רק בחלון ה-TTL.

            זה המקרה שבו מונגו מחזיר IndexOptionsConflict בלי קשר לשם שביקשנו,
            ולכן ``drop_index(name)`` של מסלול ה-``enforce`` לא נוגע בו: השם הישן
            הוא אחר (``metrics_ttl``, ``ttl_cleanup_ts``, ``plain_ts``), ההפלה
            נכשלת בשקט, והיצירה החוזרת מתנגשת שוב. התוצאה היא TTL שלא חל לעולם.

            **כולל אינדקס שאינו TTL בכלל.** התיעוד של ``collMod`` אינו אומר
            במפורש שאפשר להמיר אינדקס רגיל ל-TTL, ולכן זה **נמדד** מול mongod
            7.0.14: ``collMod`` על ``{ts: 1}`` רגיל החזיר
            ``{'expireAfterSeconds_new': 100, 'ok': 1.0}``, ו-``list_indexes``
            אישר שהאינדקס נושא מאז TTL. באותה מדידה, ניסיון ליצור TTL על אותו
            מפתח בשם אחר נדחה בקוד 85 — כלומר בלי ההמרה, אינדקס רגיל בשם אחר
            חוסם את ה-TTL לצמיתות.
            """
            try:
                if expire_after_seconds is None:
                    return False
                key_doc = idx.get("key", {})
                if not isinstance(key_doc, dict):
                    return False
                if [(str(k), int(v)) for k, v in list(key_doc.items())] != desired_keys:
                    return False
                if bool(idx.get("unique", False)) != bool(unique):
                    return False
                if idx.get("partialFilterExpression") != partial_filter_expression:
                    return False
                existing_expire = idx.get("expireAfterSeconds")
                if existing_expire is None:
                    return True
                return int(existing_expire) != int(expire_after_seconds)
            except Exception:
                return False

        def _collmod_ttl(existing_name: str) -> bool:
            """מעדכן ``expireAfterSeconds`` של אינדקס קיים דרך ``collMod``.

            זה המנגנון היחיד שמתועד לשינוי TTL של אינדקס קיים:
            *"You cannot use createIndex() to change the value of expireAfterSeconds
            of an existing index. Instead, use the collMod database command"*
            (מקור: https://www.mongodb.com/docs/manual/core/index-ttl/).
            צורת הפקודה — ``{collMod: <coll>, index: {keyPattern: <spec>,
            expireAfterSeconds: <number>}}`` — מ-
            https://www.mongodb.com/docs/manual/reference/command/collMod/.

            **האימות הוא קריאה חוזרת של מצב האינדקס, לא ערך ההחזרה של הפקודה.**
            ``expireAfterSeconds_old`` מוחזר רק "if the index had a value before",
            כלומר תשובה בלי השדות האלה אינה בהכרח כשל ואינה בהכרח הצלחה. מי
            שקובע הוא ``list_indexes`` אחרי הפקודה.
            """
            try:
                db.command(
                    {
                        "collMod": collection_name,
                        "index": {
                            "keyPattern": {k: v for k, v in desired_keys},
                            "expireAfterSeconds": int(expire_after_seconds or 0),
                        },
                    }
                )
            except Exception as mod_e:
                emit_event(
                    "db_index_ttl_collmod_error",
                    severity="warn",
                    collection=collection_name,
                    index_name=existing_name,
                    error=str(mod_e),
                )
                return False

            for idx in _existing_indexes():
                if str(idx.get("name", "")) != existing_name:
                    continue
                try:
                    applied = int(idx.get("expireAfterSeconds"))
                except (TypeError, ValueError):
                    applied = None
                if applied == int(expire_after_seconds or 0):
                    emit_event(
                        "db_index_ttl_updated",
                        severity="info",
                        collection=collection_name,
                        index_name=existing_name,
                        expire_after_seconds=int(expire_after_seconds or 0),
                    )
                    return True
                break

            emit_event(
                "db_index_ttl_collmod_unverified",
                severity="error",
                collection=collection_name,
                index_name=existing_name,
                expire_after_seconds=int(expire_after_seconds or 0),
            )
            return False

        try:
            index_kwargs: Dict[str, Any] = {
                "name": name,
                "unique": unique,
                "background": background,
            }
            if partial_filter_expression is not None:
                index_kwargs["partialFilterExpression"] = partial_filter_expression
            if expire_after_seconds is not None:
                index_kwargs["expireAfterSeconds"] = int(expire_after_seconds)
            collection.create_index(desired_keys, **index_kwargs)
            emit_event(
                "db_index_created",
                severity="info",
                collection=collection_name,
                index_name=name or "",
            )
            return True
        except Exception as e:
            # ננסה לזהות "קונפליקט אופציות/שם" בצורה מדויקת, בלי לתפוס כל חריגה כ"הכל בסדר"
            code = getattr(e, "code", None)
            msg = str(e or "")
            msg_l = msg.lower()

            is_conflict = bool(
                code in {85, 86}
                or "indexoptionsconflict" in msg_l
                or "indexkeyspecsconflict" in msg_l
                or "already exists" in msg_l
            )

            if is_conflict:
                # אם כבר קיים אינדקס זהה (גם אם בשם אחר) — נחשב הצלחה ונמשיך
                for idx in _existing_indexes():
                    if _index_matches(idx):
                        emit_event(
                            "db_index_exists",
                            severity="info",
                            collection=collection_name,
                            index_name=str(idx.get("name", "")),
                        )
                        return True

                # הבדל שכולו באורך חלון ה-TTL: מעדכנים את האינדקס הקיים במקום
                # להפיל ולבנות מחדש. זה תופס גם אינדקס בשם אחר לגמרי — בדיוק
                # המקרה שמסלול ה-enforce שלמטה, שמפיל לפי שם, לא יכול לתפוס.
                # ⚠️ מגודר ב-``enforce`` בדיוק כמו ה-drop+create שאחריו. שינוי
                # חלון TTL מוחק מסמכים, והמרת אינדקס רגיל ל-TTL מתחילה למחוק
                # מסמכים שעד עכשיו לא נמחקו — זו הפעולה ההרסנית ביותר בפונקציה
                # הזו, ולכן היא אינה יכולה להיות היחידה שהדגל אינו שומר עליה.
                blocking_name = ""
                if enforce:
                    for idx in _existing_indexes():
                        if not _ttl_sibling(idx):
                            continue
                        blocking_name = str(idx.get("name", ""))
                        if _collmod_ttl(blocking_name):
                            return True
                        break

                # mismatch אמיתי: לאינדקסים קריטיים ננסה לאכוף drop+create.
                # מפילים את האינדקס **החוסם** ולא את השם שביקשנו: כש-collMod
                # נכשל או לא אומת, החוסם הוא לרוב בשם אחר, והפלה לפי השם המבוקש
                # הייתה נכשלת ("index not found") והיצירה החוזרת מתנגשת שוב —
                # כלומר בדיוק הלולאה השקטה שהמסלול הזה קיים כדי לשבור.
                drop_target = blocking_name or name
                if enforce and name and drop_target:
                    try:
                        collection.drop_index(drop_target)
                        emit_event(
                            "db_index_dropped",
                            severity="warn",
                            collection=collection_name,
                            index_name=drop_target,
                            reason="enforce_recreate_on_conflict",
                        )
                    except Exception as drop_e:
                        emit_event(
                            "db_drop_index_error",
                            severity="warn",
                            collection=collection_name,
                            index_name=drop_target,
                            error=str(drop_e),
                        )

                    try:
                        recreate_kwargs: Dict[str, Any] = {
                            "name": name,
                            "unique": unique,
                            "background": background,
                        }
                        if partial_filter_expression is not None:
                            recreate_kwargs["partialFilterExpression"] = partial_filter_expression
                        if expire_after_seconds is not None:
                            recreate_kwargs["expireAfterSeconds"] = int(expire_after_seconds)
                        collection.create_index(desired_keys, **recreate_kwargs)
                        emit_event(
                            "db_index_created",
                            severity="info",
                            collection=collection_name,
                            index_name=name,
                        )
                        return True
                    except Exception as e2:
                        emit_event(
                            "db_create_index_error",
                            severity="error",
                            collection=collection_name,
                            index_name=name,
                            error=str(e2),
                        )
                        return False

                emit_event(
                    "db_create_index_conflict",
                    severity="warn",
                    collection=collection_name,
                    index_name=name or "",
                    error=msg,
                )
                return False

            emit_event(
                "db_create_index_error",
                severity="warn",
                collection=collection_name,
                index_name=name or "",
                error=msg,
            )
            return False

    def profiler_guard_collections(self) -> frozenset:
        """אוספים שה-``CommandListener`` לא רשאי להקליט.

        בלי המגן הזה, הכתיבה של הפרופיילר עצמו היא פקודת מונגו שמפעילה את
        ה-listener, שכותב שוב — רקורסיה. שם האוסף נלקח מ-
        ``PersistentQueryProfilerService.COLLECTION_NAME`` ולא קשיח, כדי ששינוי
        של הקבוע לא ישאיר את המגן מאחור.

        ⚠️ **מוטמן רק כשהייבוא הצליח.** הטמנה של קבוצה חלקית הייתה תקלה שקטה:
        ``_get_profiler_service`` מנסה לייבא מחדש בכל קריאה, ולכן כשל חולף
        בעליית התהליך (למשל ייבוא מעגלי) היה מייצר מאוחר יותר פרופיילר חי עם
        מגן שאינו מכיר את האוסף שלו — כלומר בדיוק הרקורסיה שהמגן קיים כדי למנוע.

        המתודה יושבת כאן ולא כפונקציה פנימית ב-``connect`` כדי שאפשר יהיה
        לבדוק אותה; הכשל הזה שרד בדיוק כי היא לא הייתה נגישה לבדיקה.
        """
        cached = getattr(self, "_profiler_guard_cache", None)
        if cached is not None:
            return cached

        try:
            from services.query_profiler_service import PersistentQueryProfilerService  # type: ignore
        except Exception:
            # בלי השירות אין למי להקליט; מחזירים מגן חלקי בלי להטמין אותו,
            # כדי שהקריאה הבאה תנסה שוב.
            return frozenset({"system.profile"})

        guard = frozenset({"system.profile", str(PersistentQueryProfilerService.COLLECTION_NAME)})
        setattr(self, "_profiler_guard_cache", guard)
        return guard

    def _create_profiler_indexes(self, safe_create_index) -> None:
        """אינדקסים לאוסף ``slow_queries_log`` שהפרופיילר כותב אליו.

        **האינדקסים נגזרים מהשאילתות שקיימות בקוד, לא מהתיעוד.** אלה השאילתות:

        =============================================  ===========================  ==========================
        שאילתה                                          איפה                         מה משרת אותה
        =============================================  ===========================  ==========================
        ``find({}, sort=execution_time_ms desc)``       ``get_slow_queries``         ``slow_queries_duration``
        ``find({collection}, sort=execution_time_ms)``  ``get_slow_queries``         ``slow_queries_coll_dur``
        ``count/aggregate({timestamp: {$gte}})``        ``_calculate_summary_sync``  ``ttl_cleanup``
        ``aggregate($match timestamp >= since)``        ``get_pattern_statistics``   ``ttl_cleanup``
        ``find({timestamp: {$gte}}, sort=<בחירה>)``     ``get_slow_queries_page``    ``ttl_cleanup`` + מיון בזיכרון
        =============================================  ===========================  ==========================

        ``<בחירה>`` הוא אחד מארבעת השדות ב-``SLOW_QUERY_SORT_FIELDS`` —
        ``execution_time_ms``, ‏``timestamp``, ‏``collection`` או ``operation`` —
        ועליו תמיד ``_id`` כמפתח משני (tiebreaker לעימוד). המשתמש בוחר את
        השדה בלחיצה על כותרת בטבלה, ולכן אין כאן "שדה המיון" יחיד.

        שם השדה ``timestamp`` נלקח מהכותב עצמו (``_persist_record``) ומהקוראים — לא מנוחש.

        **המיון בטבלה נבחר על ידי המשתמש, והחלון מסנן לפי ``timestamp``.** זה
        אומר שהצורה החדשה היא טווח על ``timestamp`` + מיון על שדה אחר, ולכן
        המיון **חוסם** — ואין אינדקס שמסיר את זה, כי טווח בתחילית שובר את סדר
        המיון (כלל ה-ESR). נמדד ב-``executionStats`` מול הקלאסטר: 58,913 בייט
        למיון לפי משך ו-40,380 למיון לפי זמן, מול תקרה של 33,554,432 — 0.18%,
        בלי spill, 0ms. ה-TTL של שבעה ימים והסף של שנייה הם מה שחוסם את
        הגידול, ולכן **לא נוצר אינדקס נוסף**.

        שני אינדקסים שהתיעוד הבטיח בעבר **אינם נוצרים**, כי אין להם קורא:

        - ``collection_timestamp`` — הטבלה **כן** ממיינת לפי ``timestamp`` מאז
          ``get_slow_queries_page``, אבל זו אינה הסיבה שהאינדקס לא נוצר. הסיבה היא
          שהמיון תמיד מלווה ב**טווח** על ``timestamp`` (חלון הזמן), וטווח בתחילית
          שובר את סדר המיון — כלל ה-ESR. כלומר גם אינדקס כזה לא היה מונע את המיון
          בזיכרון, וארבעת שדות המיון האפשריים היו דורשים ארבעה אינדקסים שאף אחד
          מהם לא היה עוזר. המחיר נמדד למעלה: 0.18% מהתקרה.
        - ``query_pattern`` על ``query_id`` — ``query_id`` רק נכתב ומוצג; אף שאילתה אינה
          מסננת לפיו (``get_pattern_statistics`` מקבצת לפיו ב-``$group``, וזה לא משתמש
          באינדקס). אינדקס בלי קורא עולה בכתיבה ולא מחזיר דבר.

        ⚠️ ``ttl_cleanup`` הוא אינדקס TTL: ברגע שהוא נוצר, MongoDB תמחק כל רשומה ישנה
        מ-7 ימים בסבב הניקוי הבא (עד דקה). זו מחיקת נתונים בפועל, במכוון.
        """
        try:
            from services.query_profiler_service import PersistentQueryProfilerService  # type: ignore
            collection_name = PersistentQueryProfilerService.COLLECTION_NAME
            ttl_seconds = int(PersistentQueryProfilerService.TTL_SECONDS)
        except Exception as import_e:
            # השירות אינו זמין (סביבה מינימלית) — אין טעם ליצור אינדקסים לאוסף שאיש לא כותב אליו.
            # נרשם, כי כשל ייבוא **חולף** בעלייה נראה בדיוק אותו דבר ומשאיר את
            # האוסף בלי TTL עד הריסטארט הבא.
            emit_event(
                "db_index_setup_skipped",
                severity="warn",
                collection="slow_queries_log",
                reason="profiler_service_import_failed",
                error=str(import_e),
            )
            return

        # ``enforce=True``: אינדקס TTL קיים עם ``expireAfterSeconds`` אחר אינו מתעדכן
        # בקריאה חוזרת ל-``create_index`` — מונגו מחזיר IndexOptionsConflict וה-retention
        # הישן נשאר. בלי אכיפה, שינוי של TTL_SECONDS היה מזוהה ולא מוחל.
        # (החלופה העדינה יותר היא ``collMod``, שאינה נתמכת ב-safe_create_index.)
        safe_create_index(
            collection_name,
            [("timestamp", ASCENDING)],
            name="ttl_cleanup",
            expire_after_seconds=ttl_seconds,
            enforce=True,
        )
        # ברירת המחדל של הדשבורד: בלי סינון, ממוין לפי משך יורד.
        safe_create_index(
            collection_name,
            [("execution_time_ms", DESCENDING)],
            name="slow_queries_duration",
        )
        # סינון לפי collection עם אותו מיון (Equality ← Sort).
        safe_create_index(
            collection_name,
            [("collection", ASCENDING), ("execution_time_ms", DESCENDING)],
            name="slow_queries_coll_dur",
        )

    def _create_metrics_indexes(self, safe_create_index) -> None:
        """אינדקסים לאוסף ``service_metrics`` — כולל ה-TTL שחוסם את גודלו.

        שני אינדקסים, ולכל אחד קורא:

        - ``metrics_type_ts`` על ``(ts, type)`` — כל הקריאות עוברות דרך
          ``_build_time_match``, שמסנן ``type`` ואז טווח על ``ts``.
        - ``metrics_ttl`` על ``ts`` בלבד — חלון השמירה. **חייב להיות אינדקס נפרד
          וחד-שדה**: התיעוד אומר שאינדקס מורכב מתעלם מ-``expireAfterSeconds``
          (https://www.mongodb.com/docs/manual/core/index-ttl/), ומול mongod
          7.0.14 נמדד שהשרת בכלל דוחה יצירה כזו. כך או כך, TTL שנוסף על
          ``metrics_type_ts`` אינו מוחק דבר.

        שם האוסף וחלון השמירה נקראים מ-``monitoring.metrics_storage`` — המודול
        שהוא **הכותב היחיד** לאוסף הזה. אם הוא אינו ניתן לייבוא, אין בתהליך הזה
        מי שיכתוב לאוסף, ואין טעם ליצור לו אינדקסים.

        לפני היצירה מופלים שרידי TTL מגרסאות קודמות (``stale_ttl_indexes``) —
        בראשם ``ttl_cleanup`` על ``timestamp``, שדה שאין לו כותב באוסף. אינדקס
        כזה אינו מוחק דבר ואינו חוסם דבר, ולכן אף אחד לא מרגיש בו; הוא רק
        מתוחזק בכל כתיבה. ההפלה כאן, ולא רק ב-endpoint התחזוקה, כי ה-endpoint
        ידני — ושריד שמחכה להרצה ידנית מחכה לנצח.

        ⚠️ ה-TTL מוחק נתונים בפועל. מה שנמחק מעבר לחלון כולל את המסמכים הישנים
        בצורת ``type: "request"`` (מסמך לכל בקשה), שמזינים את
        ``aggregate_latency_percentiles`` ואת ``find_by_request_id``. **אין להם
        כותב בעץ הנוכחי** — הכותב היחיד מייצר ``request_agg`` ואינו שומר
        ``request_id`` — ושני הקוראים של האחוזונים מעבירים תמיד חלון זמן חסום,
        ולכן הם מקבלים ``{}`` כבר היום. המחיקה אינה מורידה יכולת פעילה.
        """
        try:
            from monitoring.metrics_storage import (  # type: ignore
                METRICS_TTL_INDEX_NAME,
                metrics_collection_name,
                metrics_ttl_seconds,
                stale_ttl_indexes,
            )
            from services.index_maintenance import restore_dropped_index  # type: ignore
        except Exception as import_e:
            # ⚠️ לא ``return`` שקט. כשל ייבוא חולף בעליית התהליך — ייבוא מעגלי,
            # מודול שעוד לא נטען — מייצר בדיוק את המצב של אישיו #3331: אוסף בלי
            # TTL, בלי שאף אחד יודע. אותו דפוס כבר תועד כאן ב-
            # ``profiler_guard_collections``.
            emit_event(
                "db_index_setup_skipped",
                severity="error",
                collection="service_metrics",
                reason="metrics_storage_import_failed",
                error=str(import_e),
            )
            return

        collection_name = metrics_collection_name()

        # שרידי TTL מגרסאות קודמות של endpoint התחזוקה. ההפלה כאן ולא רק שם, כי
        # ה-endpoint ידני: אינדקס ``ttl_cleanup`` על ``timestamp`` — שדה שאין לו
        # שום כותב באוסף — אינו מוחק דבר, אינו חוסם דבר, ולכן אף אחד לא מרגיש
        # בו. בלי ההפלה הזו הוא נשאר לנצח ומתוחזק בכל כתיבה. אינו מוחק נתונים.
        db = getattr(self, "db", None)
        try:
            metrics_coll = db[collection_name] if db is not None else None
        except Exception:
            metrics_coll = None

        # ⚠️ ההגדרה של כל אינדקס שמופל **נשמרת לפני ההפלה**. הסדר כאן הוא drop
        # ואז create, ולכן כשל ביצירה היה משאיר את האוסף בלי שום TTL — מצב גרוע
        # מזה שלפני העלייה, ועם אירוע ``warn`` בלבד. זו אותה ערובה בדיוק ש-
        # ``restore_dropped_index`` נותן לשני ה-endpointים של התחזוקה.
        dropped: List[Tuple[str, Dict[str, Any]]] = []
        if metrics_coll is not None:
            try:
                info_before = metrics_coll.index_information() or {}
            except Exception:
                info_before = {}
            for stale in stale_ttl_indexes(metrics_coll, keep_name=METRICS_TTL_INDEX_NAME):
                meta = info_before.get(stale)
                try:
                    metrics_coll.drop_index(stale)
                    if isinstance(meta, dict):
                        dropped.append((stale, dict(meta)))
                    emit_event(
                        "db_index_dropped",
                        severity="warn",
                        collection=collection_name,
                        index_name=stale,
                        reason="stale_ttl_index",
                    )
                except Exception as drop_e:
                    emit_event(
                        "db_drop_index_error",
                        severity="warn",
                        collection=collection_name,
                        index_name=stale,
                        error=str(drop_e),
                    )

        safe_create_index(
            collection_name,
            [("ts", DESCENDING), ("type", ASCENDING)],
            name="metrics_type_ts",
        )
        created = safe_create_index(
            collection_name,
            [("ts", ASCENDING)],
            name=METRICS_TTL_INDEX_NAME,
            expire_after_seconds=metrics_ttl_seconds(),
            enforce=True,
        )

        if not created and metrics_coll is not None:
            # החזרת האוסף למצב שבו מצאנו אותו: חלון שמירה ישן עדיף על אוסף
            # שגדל בלי שום חסם. הניסיון הבא בעלייה הבאה יעשה את זה שוב.
            for stale, meta in dropped:
                emit_event(
                    "db_index_restore_after_failed_create",
                    severity="error",
                    collection=collection_name,
                    index_name=stale,
                    result=restore_dropped_index(metrics_coll, stale, meta),
                )

    def _create_job_runs_indexes(self, safe_create_index) -> None:
        """אינדקסים לאוסף ``job_runs``, מתוך ``database/job_runs_collection.py``.

        ההגדרות יושבות שם ולא כאן כדי שיהיה להן מקום אחד. עד אישיו #3331 הקובץ
        ההוא לא יובא מאף מקום: התיעוד הבטיח TTL של 7 ימים, ובמסד לא היה שום
        אינדקס TTL ו-318 אלף מסמכים חיכו שם בלי מחיקה.
        """
        try:
            from .job_runs_collection import JOB_RUNS_COLLECTION, job_runs_indexes
        except Exception as import_e:
            # לא ``return`` שקט: בלי ההגדרות אין TTL, וזה בדיוק המצב שאישיו
            # #3331 מתאר — הפעם בלי אפילו שורת לוג אחת שתסגיר אותו.
            emit_event(
                "db_index_setup_skipped",
                severity="error",
                collection="job_runs",
                reason="job_runs_collection_import_failed",
                error=str(import_e),
            )
            return

        for spec in job_runs_indexes():
            keys = spec.get("keys") or []
            if not keys:
                continue
            safe_create_index(
                JOB_RUNS_COLLECTION,
                list(keys),
                name=spec.get("name"),
                unique=bool(spec.get("unique", False)),
                enforce=bool(spec.get("enforce", False)),
                expire_after_seconds=spec.get("expire_after_seconds"),
            )

    def _create_recycle_bin_ttl_indexes(self, safe_create_index) -> Dict[str, bool]:
        """אינדקס ה-TTL שמרוקן את סל המיחזור, בכל אחת מ-``RECYCLE_BIN_COLLECTIONS``.

        זה אינדקס של **התנהגות**, לא של ביצועים: אף שורת קוד שלנו אינה מוחקת
        את מה שבסל, ובלעדיו העמוד ``/trash`` ממשיך להציג "נמחק סופית ב-" על
        תאריכים שעברו. לכן הוא יושב במסלול שרץ בכל עלייה — לא רק בפקודת אדמין,
        ולא ברשימה שמצמצמים לפי מהירות שאילתות. כך הוא נעלם פעם אחת: PR #2525
        כתב את הרשימה מחדש בלעדיו, והאשכול שהוקם אחריו מעולם לא קיבל אותו.
        המפרט עצמו יושב ב-``file_deletion.py``.

        ⚠️ **ביצירה הראשונה — וגם אחרי כל פער שבו האינדקס חסר — מונגו מוחק
        בסבב הראשון את כל מה שתאריכו כבר עבר, בבת אחת** (*"After you create a
        TTL index, it might have a very large number of qualifying documents to
        delete at once"*, https://www.mongodb.com/docs/manual/core/index-ttl/).
        זו החלטה ולא תאונה: התאריך הוצג למשתמש, וזו ההבטחה. נשקלה דחייה
        לפריטים שכבר עברו, והוחלט שלא.

        ``safe_create_index`` אינו זורק; כשל חוזר כ-``False`` (דפוס K11). אצל
        אינדקס ביצועים מתעלמים ממנו בכוונה — כאן הכשל הוא הבטחה שבורה, ולכן
        הוא יוצא כאירוע ברמת error.

        Returns:
            ``{שם קולקציה: האם האינדקס במצב המבוקש בסוף הקריאה}``.
        """
        results: Dict[str, bool] = {}
        for collection_name in RECYCLE_BIN_COLLECTIONS:
            ok = bool(
                safe_create_index(
                    collection_name,
                    [(RECYCLE_BIN_TTL_FIELD, ASCENDING)],
                    name=RECYCLE_BIN_TTL_INDEX_NAME,
                    background=True,
                    # אינדקס קיים בשם הזה שאינו במפרט — בלי המסנן, כפי שנוצר עד
                    # היום (בעלייה עד #2525, ואחר כך ב-``/recycle_backfill``), או
                    # בלי TTL בכלל — מתנגש. בלי enforce הישן נשאר, הפונקציה
                    # מחזירה False, וה-TTL לעולם לא נבנה.
                    enforce=True,
                    partial_filter_expression=dict(RECYCLE_BIN_TTL_PARTIAL_FILTER),
                    expire_after_seconds=RECYCLE_BIN_TTL_EXPIRE_AFTER_SECONDS,
                )
            )
            if not ok:
                emit_event(
                    "db_recycle_bin_ttl_index_missing",
                    severity="error",
                    collection=collection_name,
                    index_name=RECYCLE_BIN_TTL_INDEX_NAME,
                )
            results[collection_name] = ok
        return results

    def ensure_recycle_bin_ttl_indexes(self) -> Dict[str, bool]:
        """הכניסה מבחוץ לאותה פונקציה — ``/recycle_backfill`` מדווח לפיה."""
        return DatabaseManager._create_recycle_bin_ttl_indexes(self, self.safe_create_index)

    def _create_mcp_uploads_indexes(self, safe_create_index) -> Dict[str, bool]:
        """האינדקסים של ``mcp_uploads`` — ההעלאות הממתינות של ``PUT /api/agent/upload``.

        ה-TTL הוא אינדקס של **התנהגות**, כמו זה של סל המיחזור שמעל: אף שורת קוד
        שלנו אינה מוחקת העלאה שלא נצרכה. לכן הוא כאן, במסלול שרץ בכל עלייה —
        וגם בעליית שירות ה-MCP, שהוא הכותב היחיד לאוסף. המפרט יושב ב-
        ``mcp_uploads.py``.

        ``safe_create_index`` אינו זורק; כשל חוזר כ-``False`` (דפוס K11), ולכן
        כשל של אינדקס ``required`` יוצא כאירוע ברמת error. **השירות אינו סומך על
        התוצאה הזו כדי לקבל העלאות:** ``ProductionBackend.upload_storage_ready``
        קורא לפונקציה הזו ואז מאמת את ה-TTL בקריאה חוזרת של ``list_indexes``.

        Returns:
            ``{שם אינדקס: האם הוא במצב המבוקש בסוף הקריאה}``.
        """
        results: Dict[str, bool] = {}
        for spec in mcp_uploads_indexes():
            ok = bool(
                safe_create_index(
                    MCP_UPLOADS_COLLECTION,
                    list(spec["keys"]),
                    name=spec["name"],
                    unique=bool(spec.get("unique", False)),
                    background=True,
                    enforce=bool(spec.get("enforce", False)),
                    expire_after_seconds=spec.get("expire_after_seconds"),
                )
            )
            if not ok and spec.get("required"):
                emit_event(
                    "db_mcp_uploads_index_missing",
                    severity="error",
                    collection=MCP_UPLOADS_COLLECTION,
                    index_name=spec["name"],
                )
            results[spec["name"]] = ok
        return results

    def ensure_mcp_uploads_indexes(self) -> Dict[str, bool]:
        """הכניסה מבחוץ לאותה פונקציה — שער המוכנות של שירות ה-MCP קורא לה."""
        return DatabaseManager._create_mcp_uploads_indexes(self, self.safe_create_index)

    def _create_styled_shares_indexes(self, safe_create_index) -> Dict[str, bool]:
        """האינדקסים של ``styled_shares`` — קישורי השיתוף של ייצוא ה-HTML המעוצב.

        את האוסף כותב רק הוובאפ, והוא עובר כאן בכל עלייה. האינדקסים שמסומנים ``required`` הם של **התנהגות**:
        ה-TTL הוא היחיד שמוחק קישור שפקע (הקורא רק מסתיר אותו ב-404), והייחודי הוא מה שמבטיח ש-``token`` מוביל
        למסמך אחד. לכן כשל של אינדקס ``required`` יוצא כאירוע ברמת error, וכשל של אינדקס ביצועים לא. המפרט
        ב-``styled_shares.py``.

        ⚠️ **ביצירה הראשונה מונגו מוחק בבת אחת את כל הקישורים הזמניים שכבר פקעו**
        (https://www.mongodb.com/docs/manual/core/index-ttl/). זו החלטה ולא תאונה: קישור כזה כבר עונה 404
        מאז שפקע, ומה שנמחק הוא רק ה-HTML שנשאר במסד. קישור קבוע (``expires_at`` הוא ``None``) אינו נמחק.

        ``safe_create_index`` אינו זורק; כשל חוזר כ-``False`` (דפוס K11).

        Returns:
            ``{שם אינדקס: האם הוא במצב המבוקש בסוף הקריאה}``.
        """
        results: Dict[str, bool] = {}
        for spec in styled_shares_indexes():
            ok = bool(
                safe_create_index(
                    STYLED_SHARES_COLLECTION,
                    list(spec["keys"]),
                    name=spec["name"],
                    unique=bool(spec.get("unique", False)),
                    background=True,
                    enforce=bool(spec.get("enforce", False)),
                    expire_after_seconds=spec.get("expire_after_seconds"),
                )
            )
            if not ok and spec.get("required"):
                emit_event(
                    "db_styled_shares_index_missing",
                    severity="error",
                    collection=STYLED_SHARES_COLLECTION,
                    index_name=spec["name"],
                )
            results[spec["name"]] = ok
        return results

    @staticmethod
    def _create_declared_indexes(specs, safe_create_index, missing_event: str) -> Dict[str, bool]:
        """יוצר את האינדקסים שב-``specs`` (כל אחד עם שם האוסף שלו), ומדווח ב-``missing_event`` על כשל של אינדקס ``required``.

        ``required`` הוא אינדקס של **התנהגות** — TTL שאף שורת קוד שלנו אינה מחליפה — ולכן הכשל שלו הוא אירוע ברמת error.
        ``safe_create_index`` אינו זורק; כשל חוזר כ-``False`` (דפוס K11).

        Returns:
            ``{שם אינדקס: האם הוא במצב המבוקש בסוף הקריאה}``.
        """
        results: Dict[str, bool] = {}
        for spec in specs:
            ok = bool(
                safe_create_index(
                    spec["collection"],
                    list(spec["keys"]),
                    name=spec["name"],
                    background=True,
                    enforce=bool(spec.get("enforce", False)),
                    expire_after_seconds=spec.get("expire_after_seconds"),
                )
            )
            if not ok and spec.get("required"):
                emit_event(
                    missing_event,
                    severity="error",
                    collection=spec["collection"],
                    index_name=spec["name"],
                )
            results[spec["name"]] = ok
        return results

    def _create_advisor_indexes(self, safe_create_index) -> Dict[str, bool]:
        """האינדקסים של מצב היועץ — זיכרון השיחה והמכסה היומית.

        את שני האוספים כותב רק הבוט, והוא עובר כאן בכל עלייה. שני ה-TTL הם אינדקסים של **התנהגות**: אף שורת קוד שלנו
        אינה מוחקת מהאוספים, ואת המחיקה של זיכרון השיחה מבטיחה הודעת הפתיחה של היועץ. המפרט ב-``advisor_collections.py``,
        והיצירה והדיווח ב-``_create_declared_indexes``.
        """
        return DatabaseManager._create_declared_indexes(
            advisor_indexes(), safe_create_index, "db_advisor_index_missing"
        )

    def _create_editor_ai_indexes(self, safe_create_index) -> Dict[str, bool]:
        """האינדקס של המכסות היומיות של כלי ה-AI בעורך הציבורי.

        את האוסף כותב רק הוובאפ, והוא עובר כאן בכל עלייה. את המחיקה אחרי יומיים מבטיחה מדיניות הפרטיות, ורק ה-TTL עושה
        אותה. המפרט ב-``editor_ai_collections.py``, והיצירה והדיווח ב-``_create_declared_indexes``.
        """
        return DatabaseManager._create_declared_indexes(
            editor_ai_indexes(), safe_create_index, "db_editor_ai_index_missing"
        )

    def _create_note_threads_indexes(self, safe_create_index) -> Dict[str, bool]:
        """האינדקסים של ``note_threads`` — שרשורי התגובות על פתקים.

        את האוסף כותבים שני שירותים (שירות ה-MCP והוובאפ), ושניהם עוברים כאן בעלייה, ולכן
        ההצהרה כאן ולא אצל אחד מהם — אותו נימוק של ``push_events``. המפרט יושב ב-
        ``note_threads.py``, המודול שגם הכותבים משתמשים בו.

        אינדקסי ביצועים בלבד (בלי ``unique``, TTL או פילטר חלקי): כשל הוא איטיות ולא
        שינוי התנהגות, ולכן ``safe_create_index`` שאינו זורק מספיק כאן, והתוצאה חוזרת
        לטסטים ולא מפעילה אירוע.

        **אינדקס שהוחלף מופל אחרי היצירה** (``note_threads.NOTE_THREADS_RETIRED_INDEXES``) — ראו
        :meth:`_drop_retired_note_threads_indexes`.

        Returns:
            ``{שם אינדקס: האם הוא במצב המבוקש בסוף הקריאה}``.
        """
        results: Dict[str, bool] = {}
        for spec in note_threads_indexes():
            results[spec["name"]] = bool(
                safe_create_index(
                    NOTE_THREADS_COLLECTION,
                    list(spec["keys"]),
                    name=spec["name"],
                    background=True,
                )
            )
        DatabaseManager._drop_retired_note_threads_indexes(self, results)
        return results

    def _drop_retired_note_threads_indexes(self, results: Dict[str, bool]) -> List[str]:
        """מפיל מ-``note_threads`` אינדקס שהוחלף — **רק כשזה שמחליף אותו במצב המבוקש** (``results``).

        האינדקס ``(user_id, note_id)`` הוחלף ב-``(user_id, note_id, revision)``, שהוא הרחבה שלו: כל השאילתות שהשתמשו
        בישן משתמשות בתחילית של החדש. בלי ההפלה הישן היה נשאר באשכול לנצח — מתוחזק בכל כתיבה, ותופס זיכרון — כי
        ההצהרה בעלייה רק יוצרת. **הסדר הוא יצירה ואז הפלה,** ולא להפך: כשהיצירה נכשלה (``results`` אומר ``False``) הישן
        נשאר, כדי שהאוסף לא יישאר בלי אינדקס על ``(user_id, note_id)`` — ערך ההחזרה של ``safe_create_index`` הוא ערוץ
        הכשל היחיד שלו (K11). זו הסרה מכוונת של אינדקס ביצועים שהתיישן, ולא הפלה זמנית: אין מה לשחזר אחריה
        (``mongo-index-and-operator-traps`` §10).

        שני השירותים עוברים כאן בעלייה, ולכן ההפלה יכולה לרוץ פעמיים, או כשהשירות השני עוד רץ בגרסה הקודמת: אינדקס
        שכבר איננו מדולג, וגרסה קודמת שעולה שוב יוצרת אותו מחדש — והעלייה הבאה של הגרסה הזו מפילה אותו שוב.
        רק ``PyMongoError`` נתפס, ונרשם כאירוע (``db_drop_index_error``): כשל כאן משאיר אינדקס מיותר, ולא אוסף
        בלי אינדקס.

        Returns:
            שמות האינדקסים שהופלו בקריאה הזו.
        """
        from pymongo.errors import PyMongoError

        db = getattr(self, "db", None)
        wanted = {old: new for old, new in NOTE_THREADS_RETIRED_INDEXES.items() if results.get(new) is True}
        if db is None or not wanted:
            return []
        collection = db[NOTE_THREADS_COLLECTION]
        try:
            existing = {ix.get("name") for ix in collection.list_indexes()}
        except PyMongoError as e:
            emit_event(
                "db_drop_index_error",
                severity="warn",
                collection=NOTE_THREADS_COLLECTION,
                index_name=",".join(sorted(wanted)),
                error=f"list_indexes_failed: {e}",
            )
            return []
        dropped: List[str] = []
        for old, new in wanted.items():
            if old not in existing:
                continue
            try:
                collection.drop_index(old)
            except PyMongoError as e:
                emit_event(
                    "db_drop_index_error",
                    severity="warn",
                    collection=NOTE_THREADS_COLLECTION,
                    index_name=old,
                    error=str(e),
                )
                continue
            dropped.append(old)
            emit_event(
                "db_index_dropped",
                severity="warn",
                collection=NOTE_THREADS_COLLECTION,
                index_name=old,
                reason=f"replaced_by:{new}",
            )
        return dropped

    def _create_note_reminders_indexes(self, safe_create_index) -> Dict[str, bool]:
        """האינדקס של ``note_reminders`` שהכתיבה והביטול של תזכורת נשענים עליו (``user_note_idx``).

        מאז דצמבר 2026 לאוסף שני כותבים — הוובאפ ושירות ה-MCP, שדרכו סוכן קובע ומבטל תזכורת — ושניהם
        עוברים כאן בעלייה, ולכן ההצהרה כאן ולא ב-``_ensure_indexes`` של הוובאפ, שם הוא נבנה עד אז
        (``BY-STACK/mongodb.md``, "אינדקס שמוצהר במקום שהכותב אינו עובר בו"). אותו נימוק של
        ``push_events`` ושל ``note_threads``. המפרט יושב ב-``note_reminder_store.py``, המודול שגם
        הכותבים משתמשים בו. אינדקס ביצועים בלבד, בלי ``unique``: כשל הוא איטיות ולא שינוי התנהגות.

        Returns:
            ``{שם אינדקס: האם הוא במצב המבוקש בסוף הקריאה}``.
        """
        results: Dict[str, bool] = {}
        for spec in note_reminders_indexes():
            results[spec["name"]] = bool(
                safe_create_index(
                    NOTE_REMINDERS_COLLECTION,
                    list(spec["keys"]),
                    name=spec["name"],
                    background=True,
                )
            )
        return results

    def _create_indexes(self):
        """צור *רק* את האינדקסים הקריטיים (ברקע) למניעת COLLSCAN.

        דרישה: להימנע מיצירת אינדקסים נוספים מעבר לרשימה האופטימלית שהוגדרה.

        **והרשימה מכילה גם אינדקסים של התנהגות, שאינם אופטימיזציה:** TTL שמוחק
        מסמכים ו-``unique`` ששומר על שלמות. צמצום לפי "איזו שאילתה הוא מאיץ"
        מפיל בדיוק אותם, כי אין להם שאילתה — כך נעלם ב-PR #2525 אינדקס ה-TTL של
        סל המיחזור (``_create_recycle_bin_ttl_indexes``), והסל הפסיק להתרוקן.
        """
        db = getattr(self, "db", None)

        if db is None:
            return

        # תאימות לטסטים: יש בדיקות שקוראות ל-DatabaseManager._create_indexes(self_like)
        # עם אובייקט דמה (למשל SimpleNamespace) שאין עליו safe_create_index.
        safe_create_index = getattr(self, "safe_create_index", None)
        if not callable(safe_create_index):
            # ``-> bool`` ולא ``-> None``: העוקף חייב להעביר הלאה את ערך ההחזרה,
            # כי ``_create_metrics_indexes`` נשען עליו כדי לדעת אם ליישם שחזור.
            def safe_create_index(*args: Any, **kwargs: Any) -> bool:
                return DatabaseManager.safe_create_index(self, *args, **kwargs)

        # תיקון השגיאה ב-users: לא מבצעים בדיקה בוליאנית על Collection (PyMongo זורק חריגה)
        # note_reminders - אינדקס מותאם לשאילתת הפולינג (push_api.py)
        # קריטי: אינדקס חלקי לא תומך ב-$ne/$not ב-partialFilterExpression.
        # לכן אנחנו מאנדקסים רק מסמכים "חדשים" עם needs_push=True.
        safe_create_index(
            "note_reminders",
            # remind_at ראשון כדי לאפשר sort+limit יעילים על due reminders
            [("remind_at", ASCENDING), ("status", ASCENDING)],
            name="push_polling_optimized_idx",
            background=True,
            enforce=True,
            partial_filter_expression={"ack_at": None, "needs_push": True},
        )
        # note_reminders - אינדקס לשאילתת /reminders/summary (sticky_notes_api.py)
        # השאילתה מסננת לפי: user_id, ack_at=null, status, remind_at
        safe_create_index(
            "note_reminders",
            [("user_id", ASCENDING), ("status", ASCENDING), ("remind_at", ASCENDING)],
            name="user_reminders_summary_idx",
            background=True,
            enforce=True,
            partial_filter_expression={"ack_at": None},
        )
        # אינדקס חלקי פשוט יותר לתאימות
        safe_create_index(
            "note_reminders",
            [("status", ASCENDING), ("remind_at", ASCENDING)],
            name="push_polling_partial_idx",
            background=True,
            enforce=False,
            partial_filter_expression={"ack_at": None},
        )
        # אינדקס ישן לתאימות לאחור (לא חלקי)
        safe_create_index(
            "note_reminders",
            [("status", ASCENDING), ("remind_at", ASCENDING), ("last_push_success_at", ASCENDING)],
            name="push_polling_idx",
            background=True,
            enforce=False,  # לא לאכוף - אם קיים, לא למחוק
        )
        # note_reminders - האינדקס שהכתיבה והביטול של תזכורת נשענים עליו. שני כותבים (הוובאפ
        # ושירות ה-MCP), ולכן ההצהרה כאן ולא אצל אחד מהם.
        DatabaseManager._create_note_reminders_indexes(self, safe_create_index)

        # push_events - תור ההתראות שמקורן בכתיבה דרך שירות ה-MCP.
        #
        # האינדקסים יושבים כאן ולא ב-webapp/push_api.py, ובכוונה: את התור
        # **כותב** שירות ה-MCP ו**קורא** ה-WebApp, ושני השירותים מייבאים את
        # database ולכן שניהם מגיעים לפונקציה הזו. ‏_ensure_indexes ב-
        # push_api.py רץ רק בצד ה-WebApp, ואינדקס שנבנה שם בלבד חסר בדיוק
        # בפריסה שבה רק ה-MCP עלה.
        safe_create_index(
            "push_events",
            # needs_push ראשון — שוויון לפני מיון, כדי שהסבב ימיין לפי
            # created_at בתוך האינדקס במקום למיין בזיכרון.
            [("needs_push", ASCENDING), ("created_at", ASCENDING)],
            name="push_events_pending_idx",
            background=True,
            enforce=True,
        )
        # ניקוי אוטומטי: התור חולף מטבעו, ואירוע שלא נשלח תוך שבוע מתאר
        # כתיבה שאבד בה העניין. בלי זה האוסף גדל בלי גבול.
        # אינדקס TTL חייב להיות חד-שדה, ולכן הוא נפרד מזה שלמעלה ואינו
        # מתנגש איתו (מפתח אחר).
        safe_create_index(
            "push_events",
            [("created_at", ASCENDING)],
            name="push_events_ttl",
            background=True,
            enforce=True,
            expire_after_seconds=7 * 24 * 60 * 60,
        )

        # mcp_uploads - העלאות ממתינות של שירות ה-MCP. כמו push_events, את האוסף
        # כותב שירות ה-MCP, ולכן ההצהרה כאן, במסלול שכל שירות עובר בעלייה.
        DatabaseManager._create_mcp_uploads_indexes(self, safe_create_index)

        # מצב היועץ — זיכרון השיחה והמכסה היומית. כותב אחד (הבוט), ושני TTL של התנהגות.
        DatabaseManager._create_advisor_indexes(self, safe_create_index)

        # המכסות של כלי ה-AI בעורך הציבורי. כותב אחד (הוובאפ), ו-TTL של התנהגות.
        DatabaseManager._create_editor_ai_indexes(self, safe_create_index)

        # styled_shares - קישורי השיתוף של ייצוא ה-HTML המעוצב. כותב אחד (הוובאפ), TTL וייחודי של התנהגות, ואינדקס ביצועים לרשימת הקישורים של קובץ.
        DatabaseManager._create_styled_shares_indexes(self, safe_create_index)

        # note_threads - שרשורי התגובות על פתקים. שני כותבים (שירות ה-MCP והוובאפ),
        # ולכן ההצהרה כאן ולא אצל אחד מהם.
        DatabaseManager._create_note_threads_indexes(self, safe_create_index)

        # service_metrics
        DatabaseManager._create_metrics_indexes(self, safe_create_index)

        # job_runs — ההגדרות יושבות ב-database/job_runs_collection.py.
        DatabaseManager._create_job_runs_indexes(self, safe_create_index)

        # slow_queries_log - האוסף שהפרופיילר כותב אליו.
        # קריאה לא-קשורה (unbound) כמו שאר הקובץ, כדי לתמוך גם ב-self דמה מטסטים
        # שאין עליו את המתודה (ראה שים התאימות למעלה).
        DatabaseManager._create_profiler_indexes(self, safe_create_index)

        # scheduler_jobs — בלי אינדקס, בכוונה. האוסף שימש את ה-jobstore ``persistent`` של APScheduler, שהוסר
        # (``docs/whats-new/2026-10.rst``, 2026-10-11), ואין קוד שקורא ממנו מסמכים או כותב אליו. האוסף עצמו, ומה שכבר
        # נוצר עליו במסד, נשארים כמו שהם. מסלול האדמין ``/admin/resolve-naming-conflicts`` עוד יוצר עליו אינדקס
        # כשמריצים אותו ידנית.

        # job_trigger_requests - אינדקס על status למניעת COLLSCAN בזמן polling
        safe_create_index(
            "job_trigger_requests",
            [("status", ASCENDING)],
            name="status_idx",
        )

        # announcements - אינדקס על is_active כדי למנוע COLLSCAN במסכים ציבוריים/אדמין
        safe_create_index(
            "announcements",
            [("is_active", ASCENDING)],
            name="announcements_is_active_idx",
        )

        # file_bookmarks — האינדקס user_id+file_id מנוהל ב-BookmarksManager._ensure_indexes()

        # recent_opens - אינדקס משולב user_id+file_name לשליפה מהירה של "נפתח לאחרונה"
        safe_create_index(
            "recent_opens",
            [("user_id", ASCENDING), ("file_name", ASCENDING)],
            name="recent_opens_user_file_name_idx",
        )

        # sticky_notes - שני אינדקסים: לפי user_id+_id ולפי file_id
        safe_create_index(
            "sticky_notes",
            [("user_id", ASCENDING), ("_id", ASCENDING)],
            name="sticky_notes_user_id_id_idx",
        )
        safe_create_index(
            "sticky_notes",
            [("file_id", ASCENDING)],
            name="sticky_notes_file_id_idx",
        )

        # markdown_images - אינדקס משולב snippet_id+user_id
        safe_create_index(
            "markdown_images",
            [("snippet_id", ASCENDING), ("user_id", ASCENDING)],
            name="markdown_images_snippet_user_idx",
        )

        # users
        safe_create_index(
            "users",
            [("drive_prefs.schedule", ASCENDING)],
            name="users_drive_schedule",
        )
        # users — הסריקה של גיבויי ה-Drive של הוובאפ (``_drive_claim_filter`` ב-webapp/backup_scheduler.py) רצה כל כמה דקות.
        # שוויון קודם (schedule_key, ``$in``) וטווח אחריו (schedule_next_at). tests/test_webapp_drive_scan_index.py משווה בין השניים.
        _webapp_drive_prefs = drive_fields(DRIVE_OWNER_WEBAPP).prefs
        safe_create_index(
            "users",
            [(f"{_webapp_drive_prefs}.schedule_key", ASCENDING), (f"{_webapp_drive_prefs}.schedule_next_at", ASCENDING)],
            name="users_webapp_drive_schedule",
        )
        safe_create_index(
            "users",
            [("user_id", ASCENDING)],
            name="user_id_unique",
            unique=True,
        )

        # shared_themes - ערכות נושא ציבוריות
        safe_create_index("shared_themes", [("is_active", ASCENDING)], name="shared_themes_is_active_idx")
        safe_create_index("shared_themes", [("created_at", DESCENDING)], name="shared_themes_created_at_desc_idx")
        safe_create_index("shared_themes", [("created_by", ASCENDING)], name="shared_themes_created_by_idx")

        # הוספת אינדקסים קטנים שחונקים CPU (לפי התדירות/סינונים)
        # enforce=True לוודא שהאינדקסים נוצרים גם אם יש קונפליקט
        safe_create_index(
            "visual_rules",
            [("enabled", ASCENDING)],
            name="visual_rules_enabled_idx",
            enforce=True,
        )
        safe_create_index(
            "alerts_silences",
            [("active", ASCENDING), ("until_ts", ASCENDING)],
            name="alerts_silences_active_until_idx",
            enforce=True,
        )
        safe_create_index(
            "alerts_log",
            [("_key", ASCENDING)],
            name="alerts_log_key_idx",
            unique=True,  # _key צריך להיות ייחודי
            enforce=True,
        )
        safe_create_index(
            "alert_types_catalog",
            [("alert_type", ASCENDING)],
            name="alert_types_catalog_type_idx",
            unique=True,  # alert_type צריך להיות ייחודי
            enforce=True,
        )

        # code_snippets - אינדקס מורכב לרשימות משתמש (משפר פילטר user_id+is_active ומיון לפי created_at)
        # אינדקס קריטי: אם יש mismatch אמיתי בשם הזה, ננסה drop+create בצורה מבוקרת.
        safe_create_index(
            "code_snippets",
            [("user_id", ASCENDING), ("is_active", ASCENDING), ("created_at", DESCENDING)],
            name="user_active_created_at_idx",
            enforce=True,
        )

        # code_snippets - אינדקס קריטי לשליפת "הגרסה האחרונה לכל קובץ" (Killer Query)
        # תומך ב:
        # 1) match לפי user_id + is_active
        # 2) sort לפי file_name (ASC) + version (DESC)
        # 3) group לפי file_name עם $first כדי לקחת את הגרסה האחרונה
        safe_create_index(
            "code_snippets",
            [("user_id", ASCENDING), ("is_active", ASCENDING), ("file_name", ASCENDING), ("version", DESCENDING)],
            name="idx_snippets_latest_version",
            enforce=True,
        )

        # code_snippets - מספר הגרסה הבא נשאל על **כל** המצבים, כולל מסמכים
        # בסל המיחזור, כי מחיקה רכה אינה מוחקת והם יכולים לחזור בשחזור.
        # ``idx_snippets_latest_version`` אינו משרת את השאילתה הזו:
        # ``is_active`` הוא המפתח השני בו, והשאילתה מדלגת עליו — ולכן אין
        # תחילית תואמת.
        safe_create_index(
            "code_snippets",
            [("user_id", ASCENDING), ("file_name", ASCENDING), ("version", DESCENDING)],
            name="idx_snippets_version_any_state",
        )

        # large_files - אותו מפתח שמשרת את "הגרסה האחרונה לכל קובץ" ב-
        # ``code_snippets``, כאן בלי ``version``: ל-``LargeFile`` אין שדה כזה
        # (``database/models.py``). המפתח הזה משרת את שני הצדדים של צינור
        # הסל (``recycle_bin_rows_pipeline`` ב-``file_deletion.py``): את
        # ה-``$match`` על ``is_active: False`` עם המיון לפי ``file_name``
        # בענף ה-``$unionWith``, ואת ה-``$lookup`` שמחפש גרסה **פעילה**
        # באותו שם. בלעדיו ה-``$lookup`` הוא סריקת קולקציה לכל שורה בסל.
        safe_create_index(
            "large_files",
            [("user_id", ASCENDING), ("is_active", ASCENDING), ("file_name", ASCENDING)],
            name="idx_large_files_user_active_name",
        )

        # פקיעת סל המיחזור, ב-code_snippets וב-large_files. אינדקס של התנהגות
        # ולא של ביצועים — מי שמצמצם את הרשימה הזו, שלא יוריד אותו. ההסבר המלא
        # ב-docstring של הפונקציה.
        DatabaseManager._create_recycle_bin_ttl_indexes(self, safe_create_index)

        # NOTE:
        # אינדקס נעוצים `user_pinned_pin_order_idx` נוצר ומטופל ב-webapp (ensure_code_snippets_indexes)
        # כדי למנוע כפילות והסטה של "מקור אמת" בין שני מנגנוני אתחול שונים.

        # snippet_chunks - הקולקציה של החיפוש הסמנטי.
        # עד כה האינדקס נוצר רק ב-``scripts/migrate_semantic_search.py`` (סקריפט חד-פעמי),
        # ובקלאסטר הנוכחי הוא לא קיים בפועל — נותר רק ``_id_``. לכן כל מחיקת צ'אנקים
        # סורקת את כל הקולקציה. כאן זה הופך לחלק מהאתחול הרגיל.
        # כל השאילתות שלנו על הקולקציה הזו נושאות **גם** ``userId`` וגם ``snippetId``
        # (``save_snippet_chunks``, ``delete_snippet_chunks``, וג'וב ניקוי היתומים),
        # ולכן אינדקס אחד בסדר הזה מספיק. סינון לפי ``language`` נעשה בתוך אינדקסי
        # Atlas Search/Vector Search ולא ב-B-tree, ולכן אין אינדקס נפרד עבורו.
        safe_create_index(
            "snippet_chunks",
            [("userId", ASCENDING), ("snippetId", ASCENDING)],
            name="snippet_chunks_user_snippet_idx",
        )

        # code_snippets - אינדקס TEXT לחיפוש גלובלי ($text)
        # חשוב: זה אינדקס "כבד" כי הוא כולל גם code, אבל הוא קריטי כדי ש-$text יעבוד מהר
        # (ובמקום ליפול ל-$regex שמעמיס יותר).
        try:
            code_snippets = db.code_snippets
            code_snippets.create_indexes(
                [
                    IndexModel(
                        [("file_name", TEXT), ("description", TEXT), ("tags", TEXT), ("code", TEXT)],
                        name="search_text_idx",
                        background=True,
                    )
                ]
            )
            emit_event(
                "db_text_index_created",
                severity="info",
                collection="code_snippets",
                index_name="search_text_idx",
            )
        except Exception as e:
            msg = str(e or "")
            msg_l = msg.lower()
            code = getattr(e, "code", None)
            is_conflict = bool(
                code in {85, 86}
                or "indexoptionsconflict" in msg_l
                or "indexkeyspecsconflict" in msg_l
                or "already exists" in msg_l
            )
            if is_conflict:
                emit_event(
                    "db_text_index_exists",
                    severity="info",
                    collection="code_snippets",
                    index_name="search_text_idx",
                    error=msg,
                )
            else:
                emit_event(
                    "db_create_indexes_error",
                    severity="warn",
                    collection="code_snippets",
                    index_name="search_text_idx",
                    error=msg,
                )

        # code_snippets - "הגרסה האחרונה של קובץ" ו-"גרסה מסוימת של קובץ".
        # ‏Equality ← Sort: ``user_id`` ו-``file_name`` הם שוויון ו-
        # ``version`` הוא שדה המיון, ולכן הוא אחרון. ``is_active`` אינו
        # במפתח בכוונה — הוא מסנן מעטים מתוך קבוצה שכבר צומצמה לקובץ
        # אחד, ובמפתח הוא היה שובר את סדר ה-ESR מול המיון.
        #
        # בלוק נפרד מאינדקס ה-TEXT שלמעלה, ולא ``IndexModel`` נוסף באותה
        # קריאה: ``create_indexes`` הוא אטומי מבחינת השגיאה, ולכן
        # התנגשות על אינדקס קיים אחד הייתה מונעת את יצירת השני בשקט.
        try:
            db.code_snippets.create_indexes(
                [
                    IndexModel(
                        [("user_id", ASCENDING), ("file_name", ASCENDING), ("version", DESCENDING)],
                        name="user_file_version_idx",
                        background=True,
                    )
                ]
            )
            emit_event(
                "db_index_created",
                severity="info",
                collection="code_snippets",
                index_name="user_file_version_idx",
            )
        except Exception as e:
            msg = str(e or "")
            msg_l = msg.lower()
            code = getattr(e, "code", None)
            is_conflict = bool(
                code in {85, 86}
                or "indexoptionsconflict" in msg_l
                or "indexkeyspecsconflict" in msg_l
                or "already exists" in msg_l
            )
            emit_event(
                "db_index_exists" if is_conflict else "db_create_indexes_error",
                severity="info" if is_conflict else "warn",
                collection="code_snippets",
                index_name="user_file_version_idx",
                error=msg,
            )

        # large_files - אינדקס TEXT לחיפוש מהיר בתוכן קבצים גדולים
        # כולל user_id + is_active כדי לצמצם סריקה לאחר התאמת $text
        try:
            large_files = db.large_files
            desired_name = "large_files_content_text_idx"
            desired_keys = [("user_id", ASCENDING), ("is_active", ASCENDING), ("content", TEXT)]

            def _matches_large_files_text(idx: Dict[str, Any]) -> bool:
                try:
                    key_doc = idx.get("key", {})
                    if not isinstance(key_doc, dict):
                        return False
                    if int(key_doc.get("user_id", 0)) != 1:
                        return False
                    if int(key_doc.get("is_active", 0)) != 1:
                        return False
                    weights = idx.get("weights", {})
                    if not isinstance(weights, dict):
                        return False
                    return "content" in weights
                except Exception:
                    return False

            try:
                existing_indexes = list(large_files.list_indexes())
            except Exception:
                existing_indexes = []

            match_found = False
            for idx in existing_indexes:
                if isinstance(idx, dict) and _matches_large_files_text(idx):
                    match_found = True
                    break

            if match_found:
                emit_event(
                    "db_text_index_exists",
                    severity="info",
                    collection="large_files",
                    index_name=desired_name,
                )
            else:
                # אם קיימת אינדקס טקסט אחר על content, נחליף אותו כדי לאפשר compound עם user_id
                for idx in existing_indexes:
                    if not isinstance(idx, dict):
                        continue
                    weights = idx.get("weights")
                    if isinstance(weights, dict) and "content" in weights:
                        old_name = str(idx.get("name") or "")
                        if not old_name:
                            continue
                        try:
                            large_files.drop_index(old_name)
                            emit_event(
                                "db_index_dropped",
                                severity="warn",
                                collection="large_files",
                                index_name=old_name,
                                reason="text_index_mismatch",
                            )
                        except Exception as drop_e:
                            emit_event(
                                "db_drop_index_error",
                                severity="warn",
                                collection="large_files",
                                index_name=old_name,
                                error=str(drop_e),
                            )
                large_files.create_indexes(
                    [
                        IndexModel(
                            desired_keys,
                            name=desired_name,
                            background=True,
                        )
                    ]
                )
                emit_event(
                    "db_text_index_created",
                    severity="info",
                    collection="large_files",
                    index_name=desired_name,
                )
        except Exception as e:
            msg = str(e or "")
            msg_l = msg.lower()
            code = getattr(e, "code", None)
            is_conflict = bool(
                code in {85, 86}
                or "indexoptionsconflict" in msg_l
                or "indexkeyspecsconflict" in msg_l
                or "already exists" in msg_l
            )
            if is_conflict:
                emit_event(
                    "db_text_index_exists",
                    severity="info",
                    collection="large_files",
                    index_name="large_files_content_text_idx",
                    error=msg,
                )
            else:
                emit_event(
                    "db_create_indexes_error",
                    severity="warn",
                    collection="large_files",
                    index_name="large_files_content_text_idx",
                    error=msg,
                )

        # Snippets library collection: שמירה על תאימות לטסטים/קוד שקיים.
        # לא מוסיפים אינדקסים נוספים מעבר לרשימה האופטימלית — כאן אנו רק מוודאים
        # קריאה ל-create_indexes באופן בטוח (האינדקס _id_ קיים תמיד).
        try:
            snippets_coll = getattr(self, "snippets_collection", None)
            if snippets_coll is not None:
                snippets_coll.create_indexes(
                    [
                        IndexModel(
                            [("_id", ASCENDING)],
                            name="_id_",
                            background=True,
                        )
                    ]
                )
        except Exception:
            # best-effort בלבד
            pass

    def close(self):
        # Cancel any pending background reconnect timer
        timer = getattr(self, '_reconnect_timer', None)
        if timer is not None:
            timer.cancel()
            self._reconnect_timer = None
        if self.client:
            self.client.close()
        self._db_connected = False

    def close_connection(self):
        self.close()

    # --- Backward-compatible CRUD API delegating to Repository ---
    # התאמות שמיות כדי להתאים לדוקס הישנים: שמרנו שמות מתודות היסטוריים
    # שממפות למימושים בפועל ב-Repository.

    # --- Aliases for "snippet" nomenclature ---
    def save_snippet(self, snippet) -> bool:
        return self._get_repo().save_code_snippet(snippet)

    def search_snippets(self, user_id: int, search_term: str = "", programming_language: Optional[str] = None, tags: Optional[List[str]] = None, limit: int = 20) -> List[Dict]:
        return self._get_repo().search_code(
            user_id,
            query=search_term,
            programming_language=programming_language,
            tags=tags,
            limit=limit,
        )

    def get_snippet(self, user_id: int, file_name: str) -> Optional[Dict]:
        return self._get_repo().get_file(user_id, file_name)

    def get_user_snippets(self, user_id: int, limit: int = 50) -> List[Dict]:
        return self._get_repo().get_user_files(user_id, limit)

    def delete_snippet(self, user_id: int, file_name: str) -> bool:
        return self._get_repo().delete_file(user_id, file_name)

    def delete_all_user_snippets(self, user_id: int) -> int:
        # מממש כמחיקה רכה של כל הקבצים הפעילים של המשתמש
        try:
            files = [doc.get('file_name') for doc in (self._get_repo().get_user_files(user_id, limit=1000) or []) if isinstance(doc, dict)]
            if not files:
                return 0
            return int(self._get_repo().soft_delete_files_by_names(user_id, files) or 0)
        except Exception:
            return 0

    def get_user_statistics(self, user_id: int) -> Dict[str, Any]:
        return self._get_repo().get_user_stats(user_id)

    def get_global_statistics(self) -> Dict[str, Any]:
        # מימוש בסיסי: אגרגציה גלובלית על כל הקבצים הפעילים
        try:
            pipeline = [
                {"$match": {"is_active": True}},
                {"$group": {
                    "_id": None,
                    "total_files": {"$sum": 1},
                    "languages": {"$addToSet": "$programming_language"},
                }},
            ]
            res = list(self.collection.aggregate(pipeline, allowDiskUse=True)) if self.collection else []
            if res:
                out = dict(res[0])
                out.pop('_id', None)
                return out
            return {"total_files": 0, "languages": []}
        except Exception:
            return {"total_files": 0, "languages": []}
    def save_code_snippet(self, snippet) -> bool:
        return self._get_repo().save_code_snippet(snippet)

    def save_code_snippet_returning_id(self, snippet) -> Optional[Any]:
        """ה-``_id`` שנכתב, או ``None`` בכשל — ראו ``Repository``."""
        return self._get_repo().save_code_snippet_returning_id(snippet)

    def find_version_by_id(self, doc_id: Any, user_id: int) -> Optional[Dict]:
        """מסמך הגרסה לפי ``_id`` ו-``user_id``, מה-primary ובלי קאש — ראו ``Repository``."""
        return self._get_repo().find_version_by_id(doc_id, user_id)

    def save_file(self, user_id: int, file_name: str, code: str, programming_language: str, extra_tags: Optional[List[str]] = None) -> bool:
        return self._get_repo().save_file(user_id, file_name, code, programming_language, extra_tags)

    def get_latest_version(self, user_id: int, file_name: str) -> Optional[Dict]:
        return self._get_repo().get_latest_version(user_id, file_name)

    def get_latest_version_fresh(
        self, user_id: int, file_name: str, *, raise_on_error: bool = False
    ) -> Optional[Dict]:
        """גרסה אחרונה ישירות מה-DB, בלי קאש.

        לשימוש בכל read-modify-write (עריכה, הוספה לסוף) ובכל מקום שמדווח
        ללקוח מה נשמר בפועל — שם ערך מקאש הוא פשוט תשובה שגויה.

        ``raise_on_error`` עובר כמו שהוא ל-``Repository._fetch_latest_version``, וערוץ הכשל
        מתועד שם. ה-facade של הבוט מבקש ``True``; ``_latest_fresh`` ב-MCP קורא בברירת המחדל.
        """
        return self._get_repo()._fetch_latest_version(
            user_id, file_name, raise_on_error=raise_on_error
        )

    def get_latest_version_ids_fresh(self, user_id: int, file_name: str) -> Optional[List[Dict]]:
        """ראש הסדר של הקריאה לפי שם — עד שני מסמכים, ``_id`` ו-``version`` בלבד — מה-primary ובלי קאש.

        ``[]`` כשאין גרסה פעילה, ``None`` בשגיאת מסד. ראו ``Repository._fetch_latest_version_ids``;
        הקורא היחיד הוא ``_is_latest_field`` ב-``mcp_server/backend.py``.
        """
        return self._get_repo()._fetch_latest_version_ids(user_id, file_name)

    def get_file(self, user_id: int, file_name: str) -> Optional[Dict]:
        return self._get_repo().get_file(user_id, file_name)

    def get_all_versions(self, user_id: int, file_name: str) -> List[Dict]:
        return self._get_repo().get_all_versions(user_id, file_name)

    def get_version(self, user_id: int, file_name: str, version: int) -> Optional[Dict]:
        return self._get_repo().get_version(user_id, file_name, version)

    def get_user_files(
        self,
        user_id: int,
        limit: int = 50,
        *,
        skip: int = 0,
        projection: Optional[Dict[str, int]] = None,
        raise_on_error: bool = False,
    ) -> List[Dict]:
        """הגרסה האחרונה של כל קובץ — ``Repository.get_user_files``, דרך הקאש הקצר שלו.

        עם ``raise_on_error=True``, במצב NoOp נזרק ``ConnectionFailure`` (``_require_real_database``) לפני
        הקריאה וגם לפני הקאש: ``NoOpCollection`` "מצליחה" ומחזירה ריק, ובלי זה מסד שנפל היה נראה
        כמו משתמש בלי קבצים — ונשמר כך בקאש. החיפוש בוובאפ קורא כך (``_iter_user_file_pages``). בלי
        הדגל ההתנהגות לא השתנתה.
        """
        if raise_on_error:
            self._require_real_database("get_user_files")
        return self._get_repo().get_user_files(
            user_id, limit, skip=skip, projection=projection, raise_on_error=raise_on_error
        )

    def get_user_files_fresh(
        self,
        user_id: int,
        limit: int = 50,
        *,
        skip: int = 0,
        projection: Optional[Dict[str, int]] = None,
        raise_on_error: bool = False,
    ) -> List[Dict]:
        """רשימת הקבצים ישירות מה-DB, בלי קאש — כמו ``get_latest_version_fresh``.

        לכל מסלול שמוחק או כותב לפי הרשימה: מה שהקאש זוכר יכול להחסיר קובץ שנוצר בינתיים.
        ``raise_on_error`` עובר כמו שהוא ל-``Repository._fetch_user_files``, וערוץ הכשל מתועד שם.
        """
        return self._get_repo()._fetch_user_files(
            user_id, limit, skip=skip, projection=projection, raise_on_error=raise_on_error
        )

    def get_latest_versions_by_names(
        self,
        user_id: int,
        file_names: List[str],
        *,
        projection: Optional[Dict[str, int]] = None,
        chunk_size: int = 250,
    ) -> Dict[str, Dict]:
        return self._get_repo().get_latest_versions_by_names(
            user_id, file_names, projection=projection, chunk_size=chunk_size)

    def _require_real_database(self, operation: str) -> None:
        """זורק ``ConnectionFailure`` כשאין מסד אמיתי (``has_real_database``), לפני קריאה שמצהירה על שלמות.

        במצב NoOp — המסד נוטרל, או שהחיבור נכשל בעלייה ועדיין לא חזר — כל קולקציה "מצליחה" ומחזירה ריק (``NoOpCollection``). לרוב הקוראים זה מקובל, אבל ל"כל הקבצים של המשתמש" ריק הוא שקר: ייצוא בלי קבצים נראה בדיוק כמו גיבוי של משתמש שאין לו קבצים, והורדת הגיבוי ו"גבה עכשיו" לדיסק היו מקבלים ZIP ריק כהצלחה (K11). הגיבויים המתוזמנים לא מגיעים לכאן במצב הזה: התפיסה שלהם (``find_one_and_update``) מחזירה ``None``, ובדיקת החיבור של Drive לא מוצאת טוקנים. ``ConnectionFailure`` ולא שגיאה משלנו: "connection to the database cannot be made" הוא המצב עצמו, והקוראים שתופסים ``PyMongoError`` מטפלים בו כמו בכל כשל מסד.
        """
        if not self.has_real_database:
            raise ConnectionFailure(f"{operation}: no real database (NoOp mode)")

    def iter_latest_active_snippets(
        self,
        user_id: int,
        *,
        projection: Dict[str, Any],
        chunk_size: int = 250,
    ) -> Iterator[Dict]:
        """``Repository.iter_latest_active_snippets`` — וזורק ``ConnectionFailure`` כשאין מסד אמיתי (``_require_real_database``), כבר בקריאה ולא באיטרציה."""
        self._require_real_database("iter_latest_active_snippets")
        return self._get_repo().iter_latest_active_snippets(user_id, projection=projection, chunk_size=chunk_size)

    def iter_latest_active_large_files(
        self,
        user_id: int,
        *,
        projection: Dict[str, Any],
        chunk_size: int = 250,
    ) -> Iterator[Dict]:
        """``Repository.iter_latest_active_large_files`` — וזורק ``ConnectionFailure`` כשאין מסד אמיתי (``_require_real_database``), כבר בקריאה ולא באיטרציה."""
        self._require_real_database("iter_latest_active_large_files")
        return self._get_repo().iter_latest_active_large_files(user_id, projection=projection, chunk_size=chunk_size)

    def get_user_file_names(self, user_id: int, limit: int = 1000) -> List[str]:
        """עטיפה נוחה לשמות הקבצים הייחודיים של המשתמש (גרסה אחרונה לכל קובץ).

        משתמש ב־Repository למימוש בפועל.
        """
        return self._get_repo().get_user_file_names(user_id, limit)

    def search_code(self, user_id: int, query: str, programming_language: Optional[str] = None, tags: Optional[List[str]] = None, limit: int = 20) -> List[Dict]:
        return self._get_repo().search_code(user_id, query, programming_language, tags, limit)

    def get_user_files_by_repo(self, user_id: int, repo_tag: str, page: int = 1, per_page: int = 50) -> Tuple[List[Dict], int]:
        return self._get_repo().get_user_files_by_repo(user_id, repo_tag, page, per_page)

    # רשימת "שאר הקבצים" בעימוד אמיתי מה-DB (ללא repo:*)
    def get_regular_files_paginated(self, user_id: int, page: int = 1, per_page: int = 10) -> Tuple[List[Dict], int]:
        return self._get_repo().get_regular_files_paginated(user_id, page, per_page)

    # Repo tags helpers
    def get_repo_tags_with_counts(self, user_id: int, max_tags: int = 100) -> List[Dict]:
        return self._get_repo().get_repo_tags_with_counts(user_id, max_tags)

    def delete_file(self, user_id: int, file_name: str) -> bool:
        return self._get_repo().delete_file(user_id, file_name)

    def soft_delete_files_by_names(self, user_id: int, file_names: List[str]) -> int:
        return self._get_repo().soft_delete_files_by_names(user_id, file_names)

    def soft_delete_files_by_ids(self, user_id: int, file_ids):
        return self._get_repo().soft_delete_files_by_ids(user_id, file_ids)

    def get_file_by_id(self, file_id: str) -> Optional[Dict]:
        return self._get_repo().get_file_by_id(file_id)

    def get_user_stats(self, user_id: int) -> Dict[str, Any]:
        return self._get_repo().get_user_stats(user_id)

    def rename_file(self, user_id: int, old_name: str, new_name: str) -> bool:
        return self._get_repo().rename_file(user_id, old_name, new_name)

    def update_file_metadata(self, user_id: int, **kwargs: Any) -> Dict[str, Any]:
        """עדכון ``description``/``tags`` בלי גרסה חדשה — ראו ``Repository``.

        ה-kwargs מועברים כמות שהם ולא נמנים כאן בכוונה: מניה הייתה מקום
        שני לסנכרן, והפרמטר שיתווסף הוא זה שהיה נשמט ממנה בשקט.
        """
        return self._get_repo().update_file_metadata(user_id, **kwargs)

    # Favorites API wrappers
    def toggle_favorite(self, user_id: int, file_name: str) -> Optional[bool]:
        return self._get_repo().toggle_favorite(user_id, file_name)

    def get_favorites(self, user_id: int, language: Optional[str] = None, sort_by: str = "date", limit: int = 50) -> List[Dict]:
        return self._get_repo().get_favorites(user_id, language=language, sort_by=sort_by, limit=limit)

    def get_favorites_count(self, user_id: int) -> int:
        return self._get_repo().get_favorites_count(user_id)

    def is_favorite(self, user_id: int, file_name: str) -> bool:
        return self._get_repo().is_favorite(user_id, file_name)

    # Pinned files API wrappers
    def toggle_pin(self, user_id: int, file_name: str) -> dict:
        return toggle_pin(self, user_id, file_name)

    def get_pinned_files(self, user_id: int) -> List[Dict]:
        return get_pinned_files(self, user_id)

    def get_pinned_count(self, user_id: int) -> int:
        return get_pinned_count(self, user_id)

    def is_pinned(self, user_id: int, file_name: str) -> bool:
        return is_pinned(self, user_id, file_name)

    def reorder_pinned(self, user_id: int, file_name: str, new_order: int) -> bool:
        return reorder_pinned(self, user_id, file_name, new_order)

    # Large files API
    def save_large_file(self, large_file) -> bool:
        return self._get_repo().save_large_file(large_file)

    def get_large_file(self, user_id: int, file_name: str) -> Optional[Dict]:
        return self._get_repo().get_large_file(user_id, file_name)

    def get_large_file_by_id(self, file_id: str) -> Optional[Dict]:
        return self._get_repo().get_large_file_by_id(file_id)

    def get_user_large_files(self, user_id: int, page: int = 1, per_page: int = 8) -> Tuple[List[Dict], int]:
        return self._get_repo().get_user_large_files(user_id, page, per_page)

    def delete_large_file(self, user_id: int, file_name: str) -> bool:
        return self._get_repo().delete_large_file(user_id, file_name)

    def delete_large_file_by_id(self, file_id: str) -> bool:
        return self._get_repo().delete_large_file_by_id(file_id)

    def get_all_user_files_combined(self, user_id: int) -> Dict[str, List[Dict]]:
        return self._get_repo().get_all_user_files_combined(user_id)

    # Backup ratings API
    def save_backup_rating(self, user_id: int, backup_id: str, rating: str) -> bool:
        return self._get_repo().save_backup_rating(user_id, backup_id, rating)

    def get_backup_rating(self, user_id: int, backup_id: str) -> Optional[str]:
        return self._get_repo().get_backup_rating(user_id, backup_id)

    def delete_backup_ratings(self, user_id: int, backup_ids: List[str]) -> int:
        return self._get_repo().delete_backup_ratings(user_id, backup_ids)

    # Backup notes API (מאוחסן יחד עם דירוגים באותה קולקציה)
    def save_backup_note(self, user_id: int, backup_id: str, note: str) -> bool:
        return self._get_repo().save_backup_note(user_id, backup_id, note)

    def get_backup_note(self, user_id: int, backup_id: str) -> Optional[str]:
        return self._get_repo().get_backup_note(user_id, backup_id)

    # Users and tokens
    def save_github_token(self, user_id: int, token: str) -> bool:
        return self._get_repo().save_github_token(user_id, token)

    def get_github_token(self, user_id: int) -> Optional[str]:
        return self._get_repo().get_github_token(user_id)

    def delete_github_token(self, user_id: int) -> bool:
        return self._get_repo().delete_github_token(user_id)

    def save_selected_repo(self, user_id: int, repo_name: str) -> bool:
        return self._get_repo().save_selected_repo(user_id, repo_name)

    def get_selected_repo(self, user_id: int) -> Optional[str]:
        return self._get_repo().get_selected_repo(user_id)

    def save_selected_folder(self, user_id: int, folder_path: Optional[str]) -> bool:
        return self._get_repo().save_selected_folder(user_id, folder_path)

    def get_selected_folder(self, user_id: int) -> Optional[str]:
        return self._get_repo().get_selected_folder(user_id)

    def save_user(self, user_id: int, username: Optional[str] = None) -> bool:
        return self._get_repo().save_user(user_id, username)

    def get_user(self, user_id: Any) -> Optional[Dict[str, Any]]:
        """Sanity helper: fetch user document by user_id (PyMongo).

        נועד בעיקר לניסויי latency/בדיקות תפעוליות, כדי לוודא שאין יצירה חוזרת של MongoClient.
        """
        db = getattr(self, "db", None)
        if db is None:
            return None
        try:
            uid = int(user_id)
        except Exception:
            return None
        try:
            coll = getattr(db, "users", None)
        except Exception:
            coll = None
        if coll is None or not hasattr(coll, "find_one"):
            return None
        try:
            doc = coll.find_one({"user_id": uid})
        except Exception:
            return None
        return doc if isinstance(doc, dict) else None

    # Google Drive tokens & preferences — ``owner`` הוא השירות (ראו drive_owner.py), בלי ברירת מחדל
    def save_drive_tokens(self, user_id: int, token_data: Dict[str, Any], *, owner: str) -> bool:
        return self._get_repo().save_drive_tokens(user_id, token_data, owner=owner)

    def get_drive_tokens(self, user_id: int, *, owner: str) -> Optional[Dict[str, Any]]:
        return self._get_repo().get_drive_tokens(user_id, owner=owner)

    def delete_drive_tokens(self, user_id: int, *, owner: str, prefs: Optional[Dict[str, Any]] = None) -> bool:
        return self._get_repo().delete_drive_tokens(user_id, owner=owner, prefs=prefs)

    def save_drive_prefs(self, user_id: int, prefs: Dict[str, Any], *, owner: str) -> bool:
        return self._get_repo().save_drive_prefs(user_id, prefs, owner=owner)

    def get_drive_prefs(self, user_id: int, *, owner: str) -> Optional[Dict[str, Any]]:
        return self._get_repo().get_drive_prefs(user_id, owner=owner)

    def read_drive_prefs(self, user_id: int, *, owner: str) -> Dict[str, Any]:
        return self._get_repo().read_drive_prefs(user_id, owner=owner)

    def get_users_with_active_drive_schedule(self) -> List[Dict[str, Any]]:
        """Return all users who have an active drive backup schedule (של הבוט בלבד)."""
        return self._get_repo().get_users_with_active_drive_schedule()

    # Image generation preferences (Telegram /image)
    def save_image_prefs(self, user_id: int, prefs: Dict[str, Any]) -> bool:
        return self._get_repo().save_image_prefs(user_id, prefs)

    def get_image_prefs(self, user_id: int) -> Optional[Dict[str, Any]]:
        return self._get_repo().get_image_prefs(user_id)

