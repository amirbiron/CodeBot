"""
מנוע חיפוש מתקדם לקטעי קוד
Advanced Search Engine for Code Snippets
"""

import asyncio
import logging
import math
import re
import hashlib
from itertools import islice
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Set, Tuple, cast

try:
    # rapidfuzz מספק API דומה אך מהיר וללא קומפילציה
    from rapidfuzz import fuzz as _rf_fuzz, process as _rf_process
    fuzz = _rf_fuzz
    process = _rf_process
except Exception:  # pragma: no cover
    # נפילה שקטה ל-fuzzywuzzy אם rapidfuzz לא מותקן, לשמירה אחורה
    from fuzzywuzzy import fuzz as _fz_fuzz, process as _fz_process
    fuzz = _fz_fuzz
    process = _fz_process

from services import code_service as code_processor
from config import config
from database import db
from database.repository import HEAVY_FIELDS_EXCLUDE_PROJECTION
from file_versions import SEMANTIC_LATEST_VERSION_SORT_BY
# השגיאה והסיבה יושבות במודול בלי תלויות, כדי שהוובאפ יתפוס אותן גם כשהמודול הזה לא נטען
# (``search_errors.py``). מיוצאות מכאן הלאה: ``search_engine.SearchUnavailableError`` היא אותה מחלקה.
from search_errors import MEMORY_INDEX_DISABLED, SearchUnavailableError
from services.embedding_service import get_embedding_service
from services.chunking_service import piece_columns
from services.search_excerpt import Mark, MatchSpot, line_of_splitline, split_lines
from services.semantic_embedding_settings import get_embedding_settings_cached

logger = logging.getLogger(__name__)

# Structured events + metrics (safe fallbacks)
try:
    from observability import emit_event
except Exception:  # pragma: no cover
    def emit_event(event: str, severity: str = "info", **fields):
        return None

try:
    from metrics import track_performance, business_events_total
except Exception:  # pragma: no cover
    business_events_total = None
    from contextlib import contextmanager
    @contextmanager
    def track_performance(operation: str, labels=None):
        yield

try:
    from observability_instrumentation import traced, set_current_span_attributes
except Exception:  # pragma: no cover
    def traced(*_a, **_k):  # type: ignore
        def _inner(f):
            return f
        return _inner

    def set_current_span_attributes(*_a, **_k):  # type: ignore
        return None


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

class SearchType(Enum):
    """סוגי חיפוש"""
    TEXT = "text"
    REGEX = "regex"
    FUZZY = "fuzzy"
    SEMANTIC = "semantic"
    FUNCTION = "function"
    CONTENT = "content"

class SortOrder(Enum):
    """סדר מיון"""
    RELEVANCE = "relevance"
    DATE_DESC = "date_desc"
    DATE_ASC = "date_asc"
    NAME_ASC = "name_asc"
    NAME_DESC = "name_desc"
    SIZE_DESC = "size_desc"
    SIZE_ASC = "size_asc"

@dataclass
class SearchFilter:
    """מסנן חיפוש"""
    languages: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    date_from: Optional[datetime] = None
    date_to: Optional[datetime] = None
    min_size: Optional[int] = None
    max_size: Optional[int] = None
    has_functions: Optional[bool] = None
    has_classes: Optional[bool] = None
    file_pattern: Optional[str] = None

@dataclass
class SearchResult:
    """תוצאת חיפוש"""
    file_name: str
    content: str
    programming_language: str
    tags: List[str]
    created_at: datetime
    updated_at: datetime
    version: int
    relevance_score: float
    snippet_id: Optional[str] = None
    matches: List[Dict[str, Any]] = field(default_factory=list)
    #: איפה ההתאמה שהכרטיס מציג, ומה הוא מסמן (``locate_match``). ``None`` — ראש הקובץ, בלי סימון.
    match: Optional["MatchRule"] = None


@dataclass(frozen=True)
class MatchRule:
    """איך מוצאים בתוכן של תוצאה את ההתאמה שהכרטיס מציג, ומה מסמנים — לפי סוג החיפוש. ``locate_match`` מתרגם אותו.

    **המנוע לא בונה קטע.** הקטע נבנה ב-``services/search_excerpt.py``, רק לתוצאות של העמוד שמוצג
    (``api_search_global``, ``api_semantic_search``). ולכן גם מה שעולה עבודה לחשב — ניקוד של כל שורה ב"טקסט",
    יישור ב"מטושטש", חיפוש של שם פונקציה — נדחה עד שם, ורץ על עשר תוצאות ולא על כל קובץ שהתאים. עד דצמבר 2026
    כל סוג בנה כאן קטע (``_create_context_preview``) לכל מועמד, עוד לפני המיון והחיתוך לעמוד.

    ``kind``:

    - ``spot`` — המקום כבר ידוע (``spot``): "תוכן" — ההופעה הראשונה של המחרוזת; Regex — ההתאמה הראשונה, מהשורה
      שבה היא מתחילה עד זו שבה היא נגמרת. מסמנים את ``terms`` כמו שהם.
    - ``words`` — "טקסט": השורה ש-``_text_line_score`` בוחר, מהמילה הראשונה בה שהחיפוש מצא. מסמנים את ``terms``
      כמילים שלמות.
    - ``function`` — "פונקציות": ההופעה הראשונה של אחד מ-``names`` — שמות הפונקציות בקובץ שהתאימו.
    - ``fuzzy`` — "מטושטש" שמצא בתוכן: המקום ש-``partial_ratio_alignment`` מחזיר, והקטע שהוא מצא מסומן.
    - ``chunk`` — "חיפוש חכם": השורות של הנתח שנמצא (``lines``, בספירה של ``splitlines`` מ-1, כמו
      ``startLine``/``endLine`` ב-``snippet_chunks``), ו-``text`` — הנתח עצמו (``codeChunk``), שממנו נגזרת העמודה
      שבה הוא מתחיל (``_chunk_column``): שורה ארוכה מהתקציב של הנתחים מתפצלת לכמה נתחים עם אותו מספר שורה
      (``_split_oversized_line`` ב-``services/chunking_service.py``). בלי סימון.
    - ``none`` — ראש הקובץ, בלי סימון: "מטושטש" שמצא בשם הקובץ או בתגית.
    """

    kind: str
    terms: Tuple[str, ...] = ()
    spot: Optional[MatchSpot] = None
    names: Tuple[str, ...] = ()
    lines: Tuple[int, int] = (1, 1)
    text: str = ""


#: כמה ביטויים שונים מתוך ההתאמות של Regex נשלחים לסימון. ההתאמות עצמן — עד עשר (``_regex_search``).
_REGEX_MARK_TERMS = 10


def _lowered_spot(lowered: str, offset: int, end: Optional[int] = None) -> MatchSpot:
    """המקום של היסט שנמצא בתוכן אחרי ``lower()`` — וכשיש ``end``, של ההתאמה ``lowered[offset:end]``.
    ``lower()`` יכול לשנות את האורך של תו (``İ`` הופך לשני תווים), ולכן היסט בטקסט המוקטן לא תמיד נכון בטקסט
    המקורי. מספר השורה כן — ``lower()`` לא נוגע ב-``\\r`` וב-``\\n`` — ולכן המקום מחושב על הטקסט המוקטן עצמו. העמודה
    משמשת רק לחיתוך שורה ארוכה, ושם תו או שניים לא משנים."""
    if end is None:
        return MatchSpot.at_offset(lowered, offset)
    return MatchSpot.span(lowered, offset, end)


def _first_word_column(line: str, query_words: Sequence[str]) -> int:
    """העמודה של המילה הראשונה בשורה שאחת ממילות השאילתה היא אחד המונחים שלה — לפי אותו כלל של ``_text_line_score``
    (``_token_search_terms``). ``0`` כשאין כזו."""
    for token in _WORD_RE.finditer(line):
        terms = _token_search_terms(token.group())
        if any(word in terms for word in query_words):
            return token.start()
    return 0


def _chunk_column(line: str, chunk_text: str) -> int:
    """העמודה שבה נתח של "חיפוש חכם" מתחיל בשורה הראשונה שלו, ``line``.

    **המקום אינו שמור במסד** (``snippet_chunks`` שומר שורות בלבד), ולכן הוא נגזר מהנתח עצמו, לפי איך שהוא נחתך —
    ולא מההופעה הראשונה של הטקסט שלו, שיכולה להיות מוקדמת יותר באותה שורה:

    - נתח מתחיל תמיד בתחילת יחידה של ה-chunker: תחילת השורה, או תחילת חתיכה של שורה ארוכה מהתקציב.
      ``piece_columns`` מחזיר את המקומות האלה, מאותו חיתוך (``services/chunking_service.py``), והנתח מתחיל באחד מהם.
    - נתח שממשיך לשורה הבאה מגיע עד סוף השורה, ולכן השורה הראשונה שלו היא סוף ``line`` — ומבין המקומות, רק מי
      שמסתיים בסוף השורה.

    כשאף מקום לא מתאים — תקציב הצ'אנקים השתנה מאז האינדוקס, או מעבר דף ו-U+2028 בתוך שורה ארוכה, שה-chunker מפצל
    לפיהם (``splitlines``) והקטע לא — ההופעה הראשונה של השורה הראשונה של הנתח, ואם גם היא לא נמצאה, תחילת השורה.
    """
    chunk_lines = split_lines(chunk_text)
    head = chunk_lines[0]
    if not head:
        return 0
    starts = [column for column in piece_columns(line) if line.startswith(head, column)]
    if len(chunk_lines) > 1:
        starts = [column for column in starts if column + len(head) == len(line)]
    if starts:
        return starts[0]
    return max(0, line.find(head))


def locate_match(content: str, rule: Optional[MatchRule]) -> Tuple[Optional[MatchSpot], Mark]:
    """המקום של ההתאמה בתוכן, ומה לסמן — לפי ``rule`` (ראו ``MatchRule``). ``None`` במקום — ראש הקובץ."""
    if rule is None or rule.kind == "none":
        return None, Mark()
    if rule.kind == "spot":
        return rule.spot, Mark("literal", rule.terms)
    if rule.kind == "words":
        score = _text_line_score(list(rule.terms))
        lines = split_lines(content)
        best_line, best = 0, 0
        for index, line in enumerate(lines):
            value = score(line)
            if value > best:
                best_line, best = index, value
        # העמודה — בשביל שורה ארוכה מ-``MAX_LINE_CHARS``, שנחתכת סביבה: בלעדיה היא נחתכת מתחילתה, ומילה שאחרי
        # התו ה-2,000 לא מופיעה בכרטיס.
        column = _first_word_column(lines[best_line], rule.terms) if best else 0
        return MatchSpot.at_line(best_line, column), Mark("words", rule.terms)
    if rule.kind == "function":
        lowered = content.lower()
        offsets = [found for found in (lowered.find(name) for name in rule.names if name) if found >= 0]
        spot = _lowered_spot(lowered, min(offsets)) if offsets else None
        return spot, Mark("literal", rule.terms)
    if rule.kind == "fuzzy":
        align = getattr(fuzz, "partial_ratio_alignment", None)
        if align is None or not rule.terms:
            # הכרעה סטטית: ``fuzzywuzzy``, שהמנוע נופל אליו כש-``rapidfuzz`` לא מותקן, אינו מחזיר יישור.
            return None, Mark()
        lowered = content.lower()
        # ``dest_start``–``dest_end`` הם במחרוזת השנייה (rapidfuzz 3.14.1, ``fuzz_py.partial_ratio_alignment``:
        # "the score has been calculated between src[src_start:src_end] and dest[dest_start:dest_end]").
        alignment = align(rule.terms[0].lower(), lowered)
        if alignment is None or alignment.dest_end <= alignment.dest_start:
            return None, Mark()
        found = lowered[alignment.dest_start:alignment.dest_end]
        return _lowered_spot(lowered, alignment.dest_start), Mark("literal", (found,) if found.strip() else ())
    if rule.kind == "chunk":
        first = line_of_splitline(content, rule.lines[0])
        last = max(first, line_of_splitline(content, rule.lines[1]))
        lines = split_lines(content)
        column = _chunk_column(lines[first], rule.text) if rule.text and first < len(lines) else 0
        return MatchSpot(first, last, column), Mark()
    raise ValueError(f"MatchRule.kind לא מוכר: {rule.kind!r}")


# RRF (Reciprocal Rank Fusion) parameters
RRF_K = 60
TEXT_WEIGHT = 1.0
VECTOR_WEIGHT = 1.2

# RRF max score ≈ (1.2 + 1.0) / (60 + 1) ≈ 0.036
MIN_RRF_SCORE = 0.005


def _semantic_min_vector_score() -> float:
    """רף על ציון הווקטור **הגולמי**, לפני ה-fusion.

    חיפוש וקטורי לא עונה על "מה מתאים" אלא על "מה הכי קרוב", והוא תמיד ממלא
    את ה-``limit``. בלי רף, שאילתה עם שלוש תוצאות טובות מחזירה עוד שבע שנכנסו
    רק כי היה מקום.

    הרף חייב לשבת כאן ולא על ``rrfScore``: ציון ה-RRF הוא בסקאלה אחרת לגמרי
    (מקסימום ~0.036), וסף שנבחר בטעות על הסקאלה הלא נכונה כבר סינן פעם אחת
    את כל התוצאות. הציון של ``$vectorSearch`` הוא בטווח קבוע 0..1 (ול-cosine
    הוא ``(1 + cos) / 2``, שזו ה-``similarity`` שמוגדרת ב-``vector_index``).

    ברירת המחדל 0.0 = כבוי, עד שהערך יכויל על נתונים אמיתיים.
    """
    try:
        value = float(getattr(config, "SEMANTIC_MIN_VECTOR_SCORE", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if value <= 0.0:
        return 0.0
    return min(value, 1.0)


# התקרה הקשיחה של ``$vectorSearch.numCandidates``.
#
# התיעוד של ``$vectorSearch`` אינו נוקב במספר, ולכן הוא נמדד מול הקלאסטר:
# ``numCandidates: 10001`` מוחזר עם
# ``PlanExecutor error during aggregation :: caused by :: "numCandidates"
# must be within bounds [1..10000]``, ואילו ``10000`` עובר את הוולידציה הזו.
#
# למה זה משנה: ``semantic_search`` עוטף את ה-aggregation ב-``except`` שנופל
# לחיפוש טקסט. כלומר משתנה סביבה שגוי לא היה מחזיר שגיאה למשתמש — הוא היה
# מכבה את החיפוש הסמנטי **בשקט**, וזה בדיוק סוג הכשל שאין לו איתות.
SEMANTIC_NUM_CANDIDATES_HARD_MAX = 10000


def _semantic_num_candidates(limit: int) -> int:
    """כמה וקטורים ה-ANN באמת בוחן לפני שהוא מחזיר את ה-``limit`` הראשונים.

    ``limit * 20`` לבדו הוא מספר קבוע שאינו תלוי בגודל הקורפוס: עם ``limit=10``
    הוא 200 מועמדים, שהיו 5.7% מ-3,483 צ'אנקים — ואחרי הקטנת הצ'אנקים יהיו
    1.2% מ-17,000. כלומר אותו מספר בדיוק פוגע ברקול ככל שהקורפוס גדל, וזה
    היה נראה כאילו הצ'אנקים הקטנים הרעו את החיפוש.

    ה-20:1 של התיעוד נשמר כרצפה יחסית, ומעליו רצפה מוחלטת מהקונפיג.

    הערך הסופי נכלא בטווח ``[limit * 2, 10000]``:

    * **הרצפה** — שלב ה-``$vectorSearch`` מבקש ``limit * 2`` תוצאות; פחות
      מועמדים ממספר התוצאות המבוקש הוא בקשה חסרת משמעות.
    * **התקרה** — מגבלת Atlas. קונפיג גבוה מדי היה מפיל כל שאילתה, וה-``except``
      היה מסתיר את זה כנפילה שקטה לחיפוש טקסט.

    הכליאה גם מנטרלת קונפיג שבו הרצפה גבוהה מהתקרה: אין נתיב שבו ערך שגוי
    מכבה את החיפוש.
    """
    try:
        floor = int(getattr(config, "SEMANTIC_NUM_CANDIDATES", 1000) or 1000)
    except (TypeError, ValueError):
        floor = 1000
    try:
        ceiling = int(getattr(config, "SEMANTIC_NUM_CANDIDATES_MAX", 10000) or 10000)
    except (TypeError, ValueError):
        ceiling = 10000

    ceiling = max(1, min(ceiling, SEMANTIC_NUM_CANDIDATES_HARD_MAX))
    value = min(max(int(limit) * 20, floor), ceiling)
    # הרצפה של ``limit * 2`` גוברת על תקרה שהוגדרה נמוך מדי, אבל שום דבר
    # אינו גובר על המגבלה של Atlas עצמה.
    return max(1, min(max(value, int(limit) * 2), SEMANTIC_NUM_CANDIDATES_HARD_MAX))


def _get_semantic_raw_db():
    try:
        raw_db = getattr(db, "db", None)
        if raw_db is not None:
            return raw_db
    except Exception:
        pass
    try:
        from services.db_provider import get_db as _get_db  # local import
        return _get_db()
    except Exception:
        return None


async def semantic_search(
    user_id: int,
    query: str,
    limit: int = 20,
    language_filter: Optional[str] = None,
    min_score: float = MIN_RRF_SCORE,
) -> List[SearchResult]:
    """
    Hybrid semantic search (Text + Vector).
    """
    if not query or not query.strip():
        return []
    if not getattr(config, "SEMANTIC_SEARCH_ENABLED", True):
        return await _fallback_text_search(user_id, query, limit, language_filter)

    embedding_service = get_embedding_service()
    if not embedding_service.is_available():
        logger.warning("Embedding service unavailable, falling back to text search")
        return await _fallback_text_search(user_id, query, limit, language_filter)

    query_embedding = await embedding_service.generate_embedding(query)
    if not query_embedding:
        logger.warning("Failed to generate query embedding, falling back to text search")
        return await _fallback_text_search(user_id, query, limit, language_filter)

    # Embedding version gating (avoid mixing vectors across model changes).
    # Note: we keep the $vectorSearch filter unchanged (index supports only userId/language),
    # and gate vectors via a $match immediately after the vectorSearch stage.
    settings = get_embedding_settings_cached(allow_db=True)
    embedding_active_key = str(getattr(settings, "active_key", "") or "").strip()
    embedding_legacy_key = str(getattr(settings, "legacy_key", "") or "").strip()

    raw_db = _get_semantic_raw_db()
    if raw_db is None:
        logger.warning("Database unavailable, falling back to text search")
        return await _fallback_text_search(user_id, query, limit, language_filter)

    chunks_collection = getattr(raw_db, "snippet_chunks", None)
    if chunks_collection is None:
        logger.warning("snippet_chunks collection unavailable, falling back to text search")
        return await _fallback_text_search(user_id, query, limit, language_filter)

    pipeline = _build_hybrid_search_pipeline(
        user_id=user_id,
        query=query,
        query_embedding=query_embedding,
        limit=limit,
        language_filter=language_filter,
        embedding_active_key=embedding_active_key,
        embedding_legacy_key=embedding_legacy_key,
    )

    try:
        def _aggregate():
            return list(chunks_collection.aggregate(pipeline))

        raw_results = await asyncio.to_thread(_aggregate)
    except Exception as exc:
        logger.error("Hybrid search failed: %s", exc)
        return await _fallback_text_search(user_id, query, limit, language_filter)

    results = await _process_hybrid_results(raw_results, query, min_score, limit)
    return results


def _build_hybrid_search_pipeline(
    user_id: int,
    query: str,
    query_embedding: List[float],
    limit: int,
    language_filter: Optional[str] = None,
    *,
    embedding_active_key: str = "",
    embedding_legacy_key: str = "",
) -> List[Dict[str, Any]]:
    """
    Build MongoDB aggregation pipeline for hybrid search.
    """
    num_candidates = _semantic_num_candidates(limit)
    min_vector_score = _semantic_min_vector_score()
    base_filter: Dict[str, Any] = {"userId": user_id}
    if language_filter:
        base_filter["language"] = language_filter

    pipeline: List[Dict[str, Any]] = [
        {
            "$vectorSearch": {
                "index": "vector_index",
                "path": "chunkEmbedding",
                "queryVector": query_embedding,
                "numCandidates": num_candidates,
                "limit": limit * 2,
                "filter": base_filter,
            }
        },
        {
            "$addFields": {
                "vectorScore": {"$meta": "vectorSearchScore"},
                "searchType": "vector",
            }
        },
        # רף על הציון הגולמי של הווקטור. חל רק על הענף הווקטורי: בענף
        # הטקסטואלי שב-``$unionWith`` התאמה לקסיקלית היא כבר ראיה בפני עצמה.
        *(
            [{"$match": {"vectorScore": {"$gte": min_vector_score}}}]
            if min_vector_score > 0
            else []
        ),
        # Gate vector results by embedding model key to avoid mixing versions.
        # We cannot add embeddingModelKey to $vectorSearch.filter without updating Atlas index definition,
        # so we filter immediately after vectorSearch.
        {
            "$addFields": {
                "embeddingModelKeyEffective": {
                    "$ifNull": ["$embeddingModelKey", embedding_legacy_key or ""]
                }
            }
        },
        *(
            [{"$match": {"embeddingModelKeyEffective": embedding_active_key}}]
            if (embedding_active_key and embedding_legacy_key)
            else []
        ),
        {
            "$unionWith": {
                "coll": "snippet_chunks",
                "pipeline": [
                    {
                        "$search": {
                            "index": "default",
                            "compound": {
                                "must": [
                                    {
                                        "text": {
                                            "query": query,
                                            "path": "codeChunk",
                                            "fuzzy": {"maxEdits": 1},
                                        }
                                    }
                                ],
                                "filter": [
                                    {
                                        "equals": {
                                            "path": "userId",
                                            "value": user_id,
                                        }
                                    }
                                ]
                                + (
                                    [
                                        {
                                            "equals": {
                                                "path": "language",
                                                "value": language_filter,
                                            }
                                        }
                                    ]
                                    if language_filter
                                    else []
                                ),
                            },
                        }
                    },
                    {
                        "$addFields": {
                            "textScore": {"$meta": "searchScore"},
                            "searchType": "text",
                        }
                    },
                    {"$limit": limit * 2},
                ],
            }
        },
        {
            "$group": {
                "_id": {"snippetId": "$snippetId", "chunkIndex": "$chunkIndex"},
                "snippetId": {"$first": "$snippetId"},
                "userId": {"$first": "$userId"},
                "language": {"$first": "$language"},
                "codeChunk": {"$first": "$codeChunk"},
                "startLine": {"$first": "$startLine"},
                "endLine": {"$first": "$endLine"},
                "chunkIndex": {"$first": "$chunkIndex"},
                "vectorScore": {"$max": "$vectorScore"},
                "textScore": {"$max": "$textScore"},
            }
        },
        {
            "$setWindowFields": {
                "sortBy": {"vectorScore": -1},
                "output": {"vectorRank": {"$rank": {}}},
            }
        },
        {
            "$setWindowFields": {
                "sortBy": {"textScore": -1},
                "output": {"textRank": {"$rank": {}}},
            }
        },
        {
            "$addFields": {
                "rrfScore": {
                    "$add": [
                        {
                            "$cond": {
                                "if": {"$gt": ["$vectorScore", 0]},
                                "then": {
                                    "$multiply": [
                                        VECTOR_WEIGHT,
                                        {"$divide": [1, {"$add": [RRF_K, "$vectorRank"]}]},
                                    ]
                                },
                                "else": 0,
                            }
                        },
                        {
                            "$cond": {
                                "if": {"$gt": ["$textScore", 0]},
                                "then": {
                                    "$multiply": [
                                        TEXT_WEIGHT,
                                        {"$divide": [1, {"$add": [RRF_K, "$textRank"]}]},
                                    ]
                                },
                                "else": 0,
                            }
                        },
                    ]
                }
            }
        },
        {"$sort": {"rrfScore": -1}},
        {"$limit": limit},
        {
            "$lookup": {
                # ``user_id`` בתנאי ההצטרפות, ולא רק ``_id``: הפילטר של
                # ``$vectorSearch`` הוא על ה-``userId`` של **הצ'אנק**, וההצטרפות
                # לפי מזהה בלבד הייתה מחזירה את המסמך של בעליו האמיתי — כלומר
                # צ'אנק עם שיוך שגוי היה מציג שם קובץ ותיאור של משתמש אחר.
                # מהכתיבות שלנו זה לא יכול להיווצר, אבל תיחוט לדייר הוא תנאי
                # בכל שאילתה ולא רק בזו שנראית מסוכנת (``CRITICAL-PATTERNS.md`` K12).
                "from": "code_snippets",
                "let": {"snippet_id": "$snippetId", "owner_id": "$userId"},
                "pipeline": [
                    {
                        "$match": {
                            "$expr": {
                                "$and": [
                                    {"$eq": ["$_id", "$$snippet_id"]},
                                    {"$eq": ["$user_id", "$$owner_id"]},
                                ]
                            },
                            "is_active": True,
                        }
                    },
                    {"$project": dict(HEAVY_FIELDS_EXCLUDE_PROJECTION)},
                ],
                "as": "snippetDetails",
            }
        },
        {
            "$unwind": {
                "path": "$snippetDetails",
                "preserveNullAndEmptyArrays": True,
            }
        },
        {"$match": {"snippetDetails": {"$ne": None}}},
        {
            "$lookup": {
                "from": "code_snippets",
                "let": {
                    "file_name": "$snippetDetails.file_name",
                    "user_id": "$snippetDetails.user_id",
                },
                "pipeline": [
                    {
                        "$match": {
                            "$expr": {
                                "$and": [
                                    {"$eq": ["$file_name", "$$file_name"]},
                                    {"$eq": ["$user_id", "$$user_id"]},
                                    {"$eq": ["$is_active", True]},
                                ]
                            }
                        }
                    },
                    {"$sort": dict(SEMANTIC_LATEST_VERSION_SORT_BY)},
                    {"$limit": 1},
                    {"$project": {"_id": 1}},
                ],
                "as": "latestSnippet",
            }
        },
        {
            "$addFields": {
                "latestSnippetId": {"$arrayElemAt": ["$latestSnippet._id", 0]}
            }
        },
        {"$match": {"$expr": {"$eq": ["$snippetId", "$latestSnippetId"]}}},
        {
            "$project": {
                "snippetId": 1,
                "userId": 1,
                "language": 1,
                "codeChunk": 1,
                "startLine": 1,
                "endLine": 1,
                "chunkIndex": 1,
                "rrfScore": 1,
                "vectorScore": 1,
                "textScore": 1,
                "fileId": "$snippetDetails._id",
                "fileName": "$snippetDetails.file_name",
                "title": "$snippetDetails.file_name",
                "description": "$snippetDetails.description",
                "tags": "$snippetDetails.tags",
                "createdAt": "$snippetDetails.created_at",
                "updatedAt": "$snippetDetails.updated_at",
            }
        },
    ]

    return pipeline


async def _process_hybrid_results(
    raw_results: List[Dict[str, Any]],
    query: str,
    min_score: float,
    limit: int,
) -> List[SearchResult]:
    """
    Convert raw results into SearchResult objects.
    """
    results: List[SearchResult] = []
    seen_snippets: set = set()

    for doc in raw_results:
        snippet_id = str(doc.get("snippetId", ""))
        if snippet_id in seen_snippets:
            continue
        seen_snippets.add(snippet_id)

        score = doc.get("rrfScore", 0)
        if score < min_score:
            continue

        start_line = doc.get("startLine", 1)
        end_line = doc.get("endLine", 1)
        results.append(
            SearchResult(
                file_name=doc.get("fileName", "unknown"),
                content="",
                programming_language=doc.get("language", "unknown"),
                tags=doc.get("tags", []) or [],
                created_at=doc.get("createdAt", datetime.now(timezone.utc)),
                updated_at=doc.get("updatedAt", datetime.now(timezone.utc)),
                version=1,
                relevance_score=score,
                snippet_id=snippet_id or None,
                matches=[
                    {
                        "startLine": start_line,
                        "endLine": end_line,
                        "chunkIndex": doc.get("chunkIndex", 0),
                    }
                ],
                match=_chunk_rule(start_line, end_line, doc.get("codeChunk")),
            )
        )

        if len(results) >= limit:
            break

    return results


def _chunk_rule(start_line: Any, end_line: Any, chunk_text: Any = "") -> MatchRule:
    """``MatchRule`` של נתח מ-``snippet_chunks``. השורות והנתח מגיעים מהמסד, ולכן נבדקים לפני שהם נכנסים לחשבון
    (``CORE-PATTERNS.md`` U3): שורה שאינה מספר שלם חיובי — ראש הקובץ; נתח שאינו מחרוזת — בלי עמודה."""
    if isinstance(start_line, bool) or not isinstance(start_line, int) or start_line < 1:
        return MatchRule("none")
    if isinstance(end_line, bool) or not isinstance(end_line, int) or end_line < start_line:
        end_line = start_line
    return MatchRule("chunk", lines=(start_line, end_line), text=chunk_text if isinstance(chunk_text, str) else "")


async def _fallback_text_search(
    user_id: int,
    query: str,
    limit: int,
    language_filter: Optional[str],
) -> List[SearchResult]:
    """
    Fallback to regular text search when semantic search isn't available.
    """
    def _run():
        return search_engine.search(
            user_id=user_id,
            query=query,
            search_type=SearchType.FUZZY,
            limit=limit,
            filters=SearchFilter(languages=[language_filter] if language_filter else []),
        )

    return await asyncio.to_thread(_run)

def _memory_index_enabled() -> bool:
    """האם האינדקס בזיכרון (``SearchIndex``) פעיל.

    ברירת המחדל היא ``True``. הכיבוי נועד למי שמעדיף לוותר על החיפושים שנשענים
    על האינדקס במקום לשלם על בנייתו — סריקה מלאה של כל קבצי המשתמש, כולל
    ``code``, אחת ל-30 דקות לכל תהליך.
    """
    return bool(getattr(config, "SEARCH_MEMORY_INDEX_ENABLED", True))


def _memory_index_eager_build() -> bool:
    """האם לבנות את האינדקס גם בחיפושים שאינם קוראים ממנו.

    ברירת המחדל ``False``: ``CONTENT``, ``REGEX`` ו-``FUZZY`` אינם משלמים על
    בנייה שאיש לא יקרא את תוצאתה.

    ``True`` מחזיר את ההתנהגות הקודמת. היא לא הייתה חסרת ערך: ``suggest_completions``
    קורא את האינדקס דרך ``_get_ready_index``, שבמכוון **אינו** בונה אותו בעצמו —
    ולכן ההשלמה נהנתה מאינדקס שחיפוש ``CONTENT`` בנה כתופעת לוואי. עם ``False``
    ההשלמה מאבדת מילים מתוך תוכן הקבצים ושמות פונקציות; שמות קבצים, תגיות ושפות
    מגיעים ממקור אחר וממשיכים לעבוד.
    """
    return bool(getattr(config, "SEARCH_MEMORY_INDEX_EAGER_BUILD", False))


#: מילה בטקסט: רצף של אותיות, ספרות וקו תחתון. זה הפירוק של השאילתה ושל הקוד באינדקס.
_WORD_RE = re.compile(r"\b\w+\b")

#: מונח קצר מזה לא נכנס לאינדקס ולא לשאילתה.
_MIN_TERM_LENGTH = 2

#: הגבולות בין החלקים של שם בקוד: קו תחתון, אות קטנה או ספרה ← אות גדולה (``getUser``),
#: סוף של ראשי תיבות (``XMLParser`` ← ``XML`` + ``Parser``), וספרה ← אות (``v2token``).
#: אותם גבולות כמו ב-``_SECRET_QUERY_PARAM_RE`` ב-``telegram_api.py``, ועוד אחד: ראשי תיבות.
#: רגיש לאותיות גדולות וקטנות בכוונה, ולכן רץ על המילה לפני ההקטנה.
_IDENTIFIER_PART_BOUNDARY = re.compile(
    r"_+"
    r"|(?<=[a-z0-9])(?=[A-Z])"
    r"|(?<=[A-Z])(?=[A-Z][a-z])"
    r"|(?<=[0-9])(?=[A-Za-z])"
)

#: אותיות השימוש שנצמדות לראש מילה בעברית: ו, ה, ב, כ, ל, מ, ש.
_HEBREW_PREFIX_LETTERS = frozenset("ובהכלמש")

#: כמה אותיות שימוש לכל היותר יורדות מראש מילה: ``ושבקובץ`` ← ``קובץ``.
_HEBREW_PREFIX_MAX = 3


def _hebrew_prefix_variants(word: str) -> List[str]:
    """המילה בלי אותיות השימוש שבראשה, אחת אחרי השנייה: ``שבקובץ`` ← ``בקובץ``, ``קובץ``.

    לא נבדק שהאות היא באמת אות שימוש ולא חלק מהמילה. לכן ``מים`` נותן גם ``ים``, וחיפוש
    ``ים`` ימצא גם ``מים``. זה המחיר הידוע, והוא קטן מהחלופה: התאמה בתוך כל מילה.
    """
    variants: List[str] = []
    rest = word
    for _ in range(_HEBREW_PREFIX_MAX):
        if rest[:1] not in _HEBREW_PREFIX_LETTERS or len(rest) - 1 < _MIN_TERM_LENGTH:
            break
        rest = rest[1:]
        variants.append(rest)
    return variants


def _reads_memory_index(search_type: "SearchType") -> bool:
    """האם הסוג קורא מהאינדקס בזיכרון: ``TEXT``, ``FUNCTION``, וסוג לא מוכר, שהולך ל-``TEXT``.

    ``CONTENT``, ``REGEX`` ו-``FUZZY`` סורקים את הקבצים בעצמם.
    """
    return search_type not in (SearchType.CONTENT, SearchType.REGEX, SearchType.FUZZY)


def _token_search_terms(token: str) -> Set[str]:
    """המונחים שמילה אחת מהטקסט נמצאת לפיהם בחיפוש "טקסט".

    המילה עצמה, החלקים של שם בקוד (``getUserId`` ← ``get``, ``user``, ``id``), ובעברית גם
    בלי אותיות השימוש (``שבקובץ`` ← ``קובץ``). הכול באותיות קטנות. זה כל מה שהחיפוש מכיר:
    אין התאמה לחלק אחר של מילה, ולכן ``port`` לא מוצא את ``report``.
    """
    words = [token]
    # ``!= [token]`` ולא ``len > 1``: גם ``__init__`` מתפרק, לחלק אחד — ``init``.
    parts = [part for part in _IDENTIFIER_PART_BOUNDARY.split(token) if part]
    if parts != [token]:
        words.extend(parts)
    terms: Set[str] = set()
    for word in words:
        lowered = word.lower()
        if len(lowered) >= _MIN_TERM_LENGTH:
            terms.add(lowered)
        terms.update(_hebrew_prefix_variants(lowered))
    return terms


def _search_terms(text: str) -> Set[str]:
    """כל המונחים של טקסט, לפי ``_token_search_terms`` על כל מילה בו."""
    terms: Set[str] = set()
    for token in set(_WORD_RE.findall(text)):
        terms.update(_token_search_terms(token))
    return terms


def _text_line_score(query_words: List[str]) -> Callable[[str], int]:
    """כמה ממילות השאילתה נמצאות בשורה, לפי אותו כלל של החיפוש — לבחירת הקטע שמוצג.

    בלי זה הקטע היה נבחר לפי הופעה בתוך מילה, וחיפוש ``port`` היה מציג שורה עם ``report``.
    כל מונח של שורה הוא גם חלק מהשורה באותיות קטנות, ולכן שורה שאין בה אף מילה כמחרוזת
    לא מתפרקת בכלל.
    """

    def score(line: str) -> int:
        lowered = line.lower()
        candidates = [word for word in query_words if word in lowered]
        if not candidates:
            return 0
        terms = _search_terms(line)
        return sum(1 for word in candidates if word in terms)

    return score


#: מה ש"תוכן", Regex ו"מטושטש" קוראים מכל קובץ כשהם סורקים את הקבצים.
_FILE_SCAN_PROJECTION: Dict[str, int] = {
    "file_name": 1, "code": 1, "tags": 1, "programming_language": 1, "updated_at": 1,
}


def _iter_user_file_pages(user_id: int, projection: Dict[str, int]) -> Iterator[List[Dict]]:
    """הקבצים של המשתמש בעמודים של ``SEARCH_PAGE_SIZE``, לכל סוג שסורק את הקבצים עצמם.

    **כשל במסד זורק**, ולא נגמר ברשימה ריקה (``raise_on_error=True``): בלי זה סריקה
    שנכשלה נראתה כמו משתמש בלי קבצים, והחיפוש ענה "לא נמצאו תוצאות" על מסד שנפל.
    """
    page_size = int(getattr(config, "SEARCH_PAGE_SIZE", 200))
    offset = 0
    while True:
        files = db.get_user_files(
            user_id,
            limit=page_size,
            skip=offset,
            projection=projection,
            raise_on_error=True,
        )
        if not files:
            return
        offset += len(files)
        yield files


@dataclass(frozen=True)
class IndexMaps:
    """כל המפות של האינדקס, ומתי נבנו — עותק אחד, שמתפרסם בהצבה אחת (``SearchIndex.maps``).

    כל מפה היא מילה, שם פונקציה, שפה או תגית ← קבוצת הקבצים (``"<user_id>:<file_name>"``).
    """

    #: מילה כמו שהיא בקוד, באותיות קטנות. ממנה ההשלמה מציעה מילים, והחיפוש יודע מה הוא התאמה מדויקת.
    word_index: Dict[str, Set[str]]
    #: מונח חיפוש: המילה, החלקים של שם בקוד, ובעברית גם בלי אותיות השימוש (``_token_search_terms``).
    term_index: Dict[str, Set[str]]
    function_index: Dict[str, Set[str]]
    language_index: Dict[str, Set[str]]
    tag_index: Dict[str, Set[str]]
    last_update: datetime

    @classmethod
    def empty(cls) -> "IndexMaps":
        return cls(defaultdict(set), defaultdict(set), defaultdict(set), defaultdict(set), defaultdict(set),
                   datetime.min.replace(tzinfo=timezone.utc))


class SearchIndex:
    """אינדקס חיפוש בזיכרון התהליך, למשתמש אחד.

    **המפות מתפרסמות כעותק אחד** (``IndexMaps``), בהצבה אחת ל-``self._maps``. עד דצמבר 2026 כל מפה הוצבה
    לבד, ובין שתי הצבות קורא ראה מפה חדשה לצד מפה ישנה. מי שקורא יותר ממפה אחת לוקח את ``maps`` פעם
    אחת (``_text_search``); הגישה למפה בודדת (``word_index`` וכו') נשארת לשאר הקוראים.
    """

    def __init__(self):
        self._maps = IndexMaps.empty()

    @property
    def maps(self) -> IndexMaps:
        return self._maps

    @property
    def word_index(self) -> Dict[str, Set[str]]:
        return self._maps.word_index

    @property
    def term_index(self) -> Dict[str, Set[str]]:
        return self._maps.term_index

    @property
    def function_index(self) -> Dict[str, Set[str]]:
        return self._maps.function_index

    @property
    def language_index(self) -> Dict[str, Set[str]]:
        return self._maps.language_index

    @property
    def tag_index(self) -> Dict[str, Set[str]]:
        return self._maps.tag_index

    @property
    def last_update(self) -> datetime:
        return self._maps.last_update

    @last_update.setter
    def last_update(self, value: datetime) -> None:
        # גם זה עותק חדש בהצבה אחת, ולא שינוי של העותק שקוראים כבר מחזיקים.
        self._maps = replace(self._maps, last_update=value)

    @traced("search.index.rebuild")
    def rebuild_index(self, user_id: int):
        """בניית האינדקס מחדש"""
        try:
            emit_event("search_index_rebuild_start", severity="info", user_id=int(user_id))
        except Exception:
            pass
        try:
            hashed = _hash_identifier(user_id)
            if hashed:
                set_current_span_attributes({"user_id_hash": hashed})
        except Exception:
            pass
        
        logger.info(f"בונה אינדקס חיפוש עבור משתמש {user_id}")
        
        # **בונים במבנים מקומיים, ומפרסמים רק בסוף** (K15). עד דצמבר 2026 הבנייה ניקתה את
        # המבנים החיים ומילאה אותם במקום. חיפוש או השלמה שקראו בזמן הבנייה ראו אינדקס חלקי, ובנייה
        # שנכשלה השאירה אותו חלקי. עכשיו בנייה שנכשלת זורקת, והאינדקס הקודם נשאר כמו שהוא — שלם, עם
        # ``last_update`` הישן, ולכן החיפוש הבא מנסה לבנות שוב.
        word_index: Dict[str, Set[str]] = defaultdict(set)
        term_index: Dict[str, Set[str]] = defaultdict(set)
        function_index: Dict[str, Set[str]] = defaultdict(set)
        language_index: Dict[str, Set[str]] = defaultdict(set)
        tag_index: Dict[str, Set[str]] = defaultdict(set)

        with track_performance("search_index_rebuild", labels={"repo": ""}):
            # אינדוקס דורש את התוכן עצמו, לכן מבקשים code במפורש
            projection = {"file_name": 1, "programming_language": 1, "tags": 1, "code": 1}
            for files in _iter_user_file_pages(user_id, projection):
                for file_data in files:
                    # גישה בטוחה לשדות שעלולים להיות חסרים במסמכים ישנים/חלקיים
                    file_name_value = str(file_data.get('file_name') or '').strip()
                    if not file_name_value:
                        # אין טעם לאנדקס רשומה ללא שם קובץ
                        continue

                    file_key = f"{user_id}:{file_name_value}"

                    code_text: str = str(file_data.get('code') or '')

                    # המילים כמו שהן — להשלמה, לסטטיסטיקה ולניקוד של התאמה מדויקת — והמונחים
                    # שהחיפוש "טקסט" מוצא לפיהם (``_token_search_terms``).
                    for token in set(_WORD_RE.findall(code_text)):
                        lowered = token.lower()
                        if len(lowered) >= _MIN_TERM_LENGTH:
                            word_index[lowered].add(file_key)
                        for term in _token_search_terms(token):
                            term_index[term].add(file_key)

                    # אינדקס פונקציות (best-effort)
                    try:
                        language_for_parse = str(file_data.get('programming_language') or '').strip()
                        functions = code_processor.extract_functions(code_text, language_for_parse)
                        for func in functions:
                            func_name = str(func.get('name') or '').lower()
                            if func_name:
                                function_index[func_name].add(file_key)
                    except Exception:
                        # אל נעצור אינדוקס בגלל שגיאה בזיהוי פונקציות
                        pass

                    # אינדקס שפות
                    language_value = str(file_data.get('programming_language') or '').strip()
                    if language_value:
                        language_index[language_value].add(file_key)

                    # אינדקס תגיות
                    try:
                        for tag in list(file_data.get('tags') or []):
                            tag_value = str(tag or '').lower().strip()
                            if tag_value:
                                tag_index[tag_value].add(file_key)
                    except Exception:
                        # ``tags`` פגום במסמך ישן (לא רשימה) לא עוצר את האינדוקס של שאר הקובץ
                        pass

        # הצבה אחת: מי שקורא את ``maps`` מקבל את הישן כולו או את החדש כולו, ו-``last_update`` איתו.
        self._maps = IndexMaps(
            word_index=word_index,
            term_index=term_index,
            function_index=function_index,
            language_index=language_index,
            tag_index=tag_index,
            last_update=datetime.now(timezone.utc),
        )
        logger.info(f"אינדקס נבנה: {len(word_index)} מילים, {len(function_index)} פונקציות")
        try:
            emit_event(
                "search_index_rebuild_done",
                severity="info",
                user_id=int(user_id),
                words=int(len(word_index)),
                functions=int(len(function_index)),
            )
        except Exception:
            pass
        try:
            set_current_span_attributes({
                "words_indexed": int(len(word_index)),
                "functions_indexed": int(len(function_index)),
            })
        except Exception:
            pass
    
    def should_rebuild(self, max_age_minutes: int = 30) -> bool:
        """בדיקה אם צריך לבנות אינדקס מחדש"""
        age = datetime.now(timezone.utc) - self.last_update
        return age.total_seconds() > (max_age_minutes * 60)

#: השדות ש-``_create_search_result`` באמת קורא — לא אחד יותר.
#:
#: ⚠️ ``code`` נכלל **במכוון**, בניגוד לכלל ה-Smart Projection שב-CLAUDE.md
#: (שאוסר למשוך אותו בשאילתות רשימה). זו אינה שאילתת רשימה: ``_apply_filters``
#: נשען על ``result.content`` לשלושה מסננים — גודל, פונקציות ומחלקות —
#: ו-``_sort_results`` על אורכו ב-``SIZE_ASC``/``SIZE_DESC``. בלי ``code``
#: הם היו מסננים וממיינים על מחרוזת ריקה, כלומר תשובות שגויות בשקט.
#:
#: מה שכן נחסך: ``snippetEmbedding`` (~3KB למסמך) שאיש אינו קורא מ-``SearchResult``.
SEARCH_RESULT_PROJECTION: Dict[str, int] = {
    "_id": 1,
    "file_name": 1,
    "code": 1,
    "programming_language": 1,
    "tags": 1,
    "version": 1,
    "created_at": 1,
    "updated_at": 1,
}


class AdvancedSearchEngine:
    """מנוע חיפוש מתקדם"""
    
    def __init__(self):
        self.indexes: Dict[int, SearchIndex] = {}
        self.stop_words = {
            'the', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for',
            'of', 'with', 'by', 'is', 'are', 'was', 'were', 'be', 'been',
            'את', 'של', 'על', 'עם', 'אל', 'מן', 'כמו', 'לא', 'לו', 'היא', 'הוא'
        }
    
    def get_index(self, user_id: int) -> SearchIndex:
        """קבלת אינדקס למשתמש (בונה אותו אם אינו קיים או התיישן).

        כאשר ``SEARCH_MEMORY_INDEX_ENABLED`` כבוי מוחזר אינדקס ריק **בלי** בנייה
        ובלי לשמור אותו ב-``self.indexes``. החיפושים שנשענים עליו (TEXT ו-FUNCTION) לא
        מגיעים לכאן אז: ``search`` זורק ``SearchUnavailableError`` לפניהם.

        בנייה שנכשלה זורקת הלאה, והאינדקס נשאר כמו שהיה (``rebuild_index``).
        """

        if not _memory_index_enabled():
            return SearchIndex()

        if user_id not in self.indexes:
            self.indexes[user_id] = SearchIndex()
        
        index = self.indexes[user_id]
        if index.should_rebuild():
            index.rebuild_index(user_id)
        
        return index

    def _get_index_for_search(self, user_id: int) -> SearchIndex:
        """עטיפה מדודה סביב ``get_index`` עבור ענפי החיפוש שצורכים את האינדקס."""

        with track_performance("search_index_get", labels={"repo": ""}):
            return self.get_index(user_id)
    
    @traced("search_engine.search")
    def search(self, user_id: int, query: str, search_type: SearchType = SearchType.TEXT,
               filters: Optional[SearchFilter] = None, sort_order: SortOrder = SortOrder.RELEVANCE,
               limit: int = 50, *, raise_on_error: bool = False) -> List[SearchResult]:
        """חיפוש מתקדם.

        **ערוץ הכשל.** רשימה ריקה אומרת "לא נמצאו תוצאות" — אבל רק עם ``raise_on_error=True``:
        אז כשל זורק הלאה, והקורא מבדיל בין השניים. בלעדיו (ברירת המחדל) כשל נרשם בלוג, נשלח
        ``search_error``, ומוחזרת רשימה ריקה. ``SearchUnavailableError`` זורקת בשני המקרים: סוג
        שלא זמין בשרת אינו כשל ואינו "לא נמצא".
        """
        
        try:
            user_hash = _hash_identifier(user_id)
            attrs = {
                "query.length": int(len(query or "")),
                "search.type": str(search_type.value if isinstance(search_type, SearchType) else search_type),
                "limit": int(limit),
            }
            if user_hash:
                attrs["user_id_hash"] = user_hash
            if filters:
                attrs["filters.applied"] = True
            set_current_span_attributes(attrs)
        except Exception:
            pass

        try:
            try:
                emit_event(
                    "search_request",
                    severity="info",
                    user_id=int(user_id),
                    query_length=int(len(query or "")),
                    type=str(search_type.value if isinstance(search_type, SearchType) else search_type),
                )
            except Exception:
                pass
            if not query.strip():
                try:
                    set_current_span_attributes({"results_count": 0})
                except Exception:
                    pass
                return []
            
            reason = self.unavailable_reason(search_type)
            if reason is not None:
                raise SearchUnavailableError(reason)
            reads_index = _reads_memory_index(search_type)

            # חימום מקדים של האינדקס, גם עבור סוגים שאינם קוראים ממנו.
            # כבוי כברירת מחדל; מודלק רק כדי להשאיר אותו חם עבור
            # suggest_completions (ראו _memory_index_eager_build).
            if _memory_index_eager_build() and not reads_index:
                try:
                    self._get_index_for_search(user_id)
                except Exception:
                    # החימום הוא בשביל ההשלמה, והחיפוש הזה לא קורא מהאינדקס. בנייה שנכשלה לא
                    # מפילה אותו, והאינדקס הקודם נשאר (``rebuild_index`` מפרסם רק בסוף).
                    logger.warning(
                        "search index warm-up failed",
                        exc_info=True,
                        extra={"event": "search_index_warmup_failed"},
                    )

            # ביצוע החיפוש לפי סוג.
            #
            # האינדקס בזיכרון נבנה רק בענפים שקוראים ממנו: TEXT ו-FUNCTION.
            # CONTENT, REGEX ו-FUZZY סורקים את ה-DB בעצמם ואינם נוגעים בו, ולכן
            # בנייה עבורם הייתה סריקה מלאה נוספת של כל קבצי המשתמש (כולל code)
            # שאיש אינו קורא — ו-CONTENT הוא ברירת המחדל של החיפוש ב-WebApp.
            with track_performance("search_execute", labels={"repo": ""}):
                if search_type == SearchType.TEXT:
                    index = self._get_index_for_search(user_id)
                    candidates = self._text_search(query, index, user_id)
                elif search_type == SearchType.REGEX:
                    candidates = self._regex_search(query, user_id)
                elif search_type == SearchType.FUZZY:
                    candidates = self._fuzzy_search(query, user_id)
                elif search_type == SearchType.FUNCTION:
                    index = self._get_index_for_search(user_id)
                    candidates = self._function_search(query, index, user_id)
                elif search_type == SearchType.CONTENT:
                    candidates = self._content_search(query, user_id)
                else:
                    index = self._get_index_for_search(user_id)
                    candidates = self._text_search(query, index, user_id)
            
            # החלת מסננים
            if filters:
                with track_performance("search_filter", labels={"repo": ""}):
                    candidates = self._apply_filters(candidates, filters)
            
            # מיון
            with track_performance("search_sort", labels={"repo": ""}):
                candidates = self._sort_results(candidates, sort_order)
            
            # הגבלת תוצאות
            results = candidates[:limit]
            try:
                emit_event(
                    "search_done",
                    severity="info",
                    user_id=int(user_id),
                    results_count=int(len(results)),
                )
                if business_events_total is not None:
                    business_events_total.labels(metric="search").inc()
            except Exception:
                pass
            try:
                set_current_span_attributes({"results_count": int(len(results))})
            except Exception:
                pass
            return results

        except SearchUnavailableError:
            raise
        except Exception as e:
            try:
                set_current_span_attributes({"status": "error", "error_signature": type(e).__name__})
            except Exception:
                pass
            if raise_on_error:
                # הקורא מדווח: ב-WebApp, ``api_search_global`` שולח ``search_error`` ול-Sentry.
                raise
            logger.error(f"שגיאה בחיפוש: {e}")
            try:
                emit_event("search_error", severity="error", error=str(e))
            except Exception:
                pass
            return []
    
    def text_query_words(self, query: str) -> List[str]:
        """המילים ש"טקסט" מחפש: באותיות קטנות, בלי מילות עצירה ובלי מילה של תו אחד, כל מילה פעם אחת.

        השאילתה לא מתפרקת לחלקים של שם בקוד: ``getUserId`` מחפש את השם השלם. החלקים היו
        מוסיפים ``get``, ובחיפוש שמספיקה בו מילה אחת הוא היה מוצא כמעט כל קובץ.
        """
        words: List[str] = []
        for token in _WORD_RE.findall(query):
            word = token.lower()
            if len(word) >= _MIN_TERM_LENGTH and word not in self.stop_words and word not in words:
                words.append(word)
        return words

    def unavailable_reason(self, search_type: SearchType) -> Optional[str]:
        """למה הסוג הזה לא זמין בשרת הזה, או ``None`` כשהוא זמין — הכלל של ``search``, במקום אחד.

        ``search`` זורק ``SearchUnavailableError`` עם הסיבה הזו. ``api_search_global`` שואל לפני הקאש
        של התשובות, כדי שתשובה שנשמרה כשהסוג היה זמין לא תוגש אחרי שהוא כבר לא זמין.
        """
        if _reads_memory_index(search_type) and not _memory_index_enabled():
            return MEMORY_INDEX_DISABLED
        return None

    def words_search_differs(self, query: str) -> bool:
        """האם "טקסט" על אותה שאילתה יחפש משהו אחר מ"תוכן" — כדי להציע אותו כשתוכן לא מצא.

        לא כשהשאילתה היא מילה אחת בדיוק: כל מה ש"טקסט" מוצא לפיה (המילה, חלק של שם, מילה עם
        אותיות שימוש) מכיל אותה כמחרוזת, ו"תוכן" כבר לא מצא אותה. וגם לא כשהאינדקס כבוי, כי אז
        "טקסט" לא זמין.
        """
        if self.unavailable_reason(SearchType.TEXT) is not None:
            return False
        words = self.text_query_words(query)
        return bool(words) and words != [query.strip().lower()]

    def _text_search(self, query: str, index: SearchIndex, user_id: int) -> List[SearchResult]:
        """חיפוש "טקסט": כל מילה בשאילתה בנפרד, כמילה שלמה.

        מילה שלמה לפי ``_token_search_terms``: גם חלק של שם בקוד, וגם מילה עברית בלי אותיות
        השימוש שבראשה — ולא חלק אחר של מילה. מספיק שמילה אחת תופיע; כל מילה מוסיפה לניקוד של
        הקובץ 2.0 כשהיא מופיעה בו כמו שהיא, ו-1.0 כשהיא רק חלק של שם או בלי אותיות שימוש.
        """
        query_words = self.text_query_words(query)
        if not query_words:
            return []

        # עותק אחד לכל החיפוש: ``term_index`` ו-``word_index`` מאותה בנייה (``IndexMaps``).
        maps = index.maps
        file_scores: Dict[str, float] = defaultdict(float)
        for word in query_words:
            # ``get`` ולא ``[]``: האינדקס הוא ``defaultdict``, ו-``[]`` על מילה שאינה בו היה מוסיף אותה.
            matching_files = maps.term_index.get(word)
            if not matching_files:
                continue
            exact_files = maps.word_index.get(word, ())
            for file_key in matching_files:
                file_scores[file_key] += 2.0 if file_key in exact_files else 1.0

        rule = MatchRule("words", terms=tuple(query_words))
        return self._results_from_scores(file_scores, user_id, lambda _file_key: rule)

    def _regex_search(self, pattern: str, user_id: int) -> List[SearchResult]:
        """חיפוש עם ביטויים רגולריים"""
        
        try:
            compiled_pattern = re.compile(pattern, re.IGNORECASE | re.MULTILINE)
        except re.error as e:
            logger.error(f"דפוס regex לא תקין: {e}")
            return []
        
        results = []
        for files in _iter_user_file_pages(user_id, _FILE_SCAN_PROJECTION):
            for file_data in files:
                content = str(file_data.get('code') or '')
                matches = list(compiled_pattern.finditer(content))
                
                if matches:
                    score = len(matches)
                    first = matches[0]
                    terms: List[str] = []
                    for found in matches[:10]:
                        text = found.group()
                        if text.strip() and text not in terms and len(terms) < _REGEX_MARK_TERMS:
                            terms.append(text)
                    rule = MatchRule("spot", terms=tuple(terms),
                                     spot=MatchSpot.span(content, first.start(), first.end()))
                    result = self._create_search_result(file_data, score, rule)
                    
                    # הוספת מידע על ההתאמות
                    result.matches = [
                        {
                            "start": match.start(),
                            "end": match.end(),
                            "text": match.group(),
                            "line": content[:match.start()].count('\n') + 1
                        }
                        for match in matches[:10]  # מקסימום 10 התאמות
                    ]
                    
                    results.append(result)
        
        return results
    
    def _fuzzy_search(self, query: str, user_id: int) -> List[SearchResult]:
        """חיפוש מטושטש (fuzzy) — סורק את ה-DB ואינו נשען על האינדקס בזיכרון."""

        results = []
        for files in _iter_user_file_pages(user_id, _FILE_SCAN_PROJECTION):
            for file_data in files:
                # חיפוש מטושטש בשם הקובץ
                name_value = str(file_data.get('file_name') or '')
                name_ratio = fuzz.partial_ratio(query.lower(), name_value.lower())
                
                # חיפוש מטושטש בתוכן
                content_value = str(file_data.get('code') or '')
                content_ratio = fuzz.partial_ratio(query.lower(), content_value.lower())
                
                # חיפוש מטושטש בתגיות
                try:
                    tags_list = [str(t or '') for t in (file_data.get('tags') or [])]
                except Exception:
                    tags_list = []
                tags_text = ' '.join(tags_list)
                tags_ratio = fuzz.partial_ratio(query.lower(), tags_text.lower())
                
                # ניקוד משולב
                max_ratio = max(name_ratio, content_ratio, tags_ratio)
                
                if max_ratio >= 60:  # סף מינימלי
                    score = max_ratio / 100.0
                    # המקום בתוכן רק כשהתוכן הוא שנתן את הציון. כשההתאמה בשם הקובץ או בתגית, אין מקום בתוכן:
                    # הכרטיס מציג את ראש הקובץ, בלי סימון.
                    rule = (MatchRule("fuzzy", terms=(query,)) if content_ratio >= max_ratio
                            else MatchRule("none"))
                    result = self._create_search_result(file_data, score, rule)
                    results.append(result)
        
        return results
    
    def _function_search(self, query: str, index: SearchIndex, user_id: int) -> List[SearchResult]:
        """חיפוש פונקציות"""
        
        query_lower = query.lower()
        file_scores: Dict[str, float] = defaultdict(float)
        # שמות הפונקציות שהתאימו, לכל קובץ — הכרטיס מציג את השורה שבה הראשון מהם מופיע (``locate_match``).
        file_names: Dict[str, List[str]] = defaultdict(list)
        
        # חיפוש בשמות פונקציות
        for func_name, files in index.function_index.items():
            if query_lower in func_name:
                similarity = fuzz.ratio(query_lower, func_name) / 100.0
                for file_key in files:
                    file_scores[file_key] += similarity * 2.0
                    file_names[file_key].append(func_name)
        
        # יצירת תוצאות
        return self._results_from_scores(
            file_scores, user_id,
            lambda file_key: MatchRule("function", terms=(query,), names=tuple(file_names[file_key])),
        )
    
    def _content_search(self, query: str, user_id: int) -> List[SearchResult]:
        """חיפוש "תוכן": השאילתה כמחרוזת רצופה, כמו שהוקלדה, בתוך הקוד — בלי הבדל בין אותיות גדולות לקטנות."""

        results = []
        query_lower = query.lower()
        for files in _iter_user_file_pages(user_id, _FILE_SCAN_PROJECTION):
            for file_data in files:
                content_value = str(file_data.get('code') or '')
                content_lower = content_value.lower()
                
                # ספירת הופעות
                occurrences = content_lower.count(query_lower)
                
                if occurrences > 0:
                    # חישוב ניקוד לפי תדירות ואורך המסמך
                    denom = max(1, len(content_value))
                    score = min(occurrences / (denom / 1000), 10.0)
                    
                    # ההופעה הראשונה, בטקסט המוקטן שבו היא נספרה (``_lowered_spot``), כולה — גם כשיש בשאילתה מעבר
                    # שורה.
                    found_at = content_lower.find(query_lower)
                    rule = MatchRule("spot", terms=(query,),
                                     spot=_lowered_spot(content_lower, found_at, found_at + len(query_lower)))
                    results.append(self._create_search_result(file_data, score, rule))
        
        return results
    
    def _apply_filters(self, results: List[SearchResult], filters: SearchFilter) -> List[SearchResult]:
        """החלת מסננים על התוצאות"""
        
        filtered = []
        
        for result in results:
            # מסנן שפות
            if filters.languages and result.programming_language not in filters.languages:
                continue
            
            # מסנן תגיות
            if filters.tags:
                if not any(tag in result.tags for tag in filters.tags):
                    continue
            
            # מסנן תאריך
            if filters.date_from and result.updated_at < filters.date_from:
                continue
            
            if filters.date_to and result.updated_at > filters.date_to:
                continue
            
            # מסנן גודל
            content_size = len(result.content)
            
            if filters.min_size and content_size < filters.min_size:
                continue
            
            if filters.max_size and content_size > filters.max_size:
                continue
            
            # מסנן פונקציות
            if filters.has_functions is not None:
                functions = code_processor.extract_functions(result.content, result.programming_language)
                has_functions = len(functions) > 0
                
                if filters.has_functions != has_functions:
                    continue
            
            # מסנן מחלקות
            if filters.has_classes is not None:
                has_classes = 'class ' in result.content.lower()
                
                if filters.has_classes != has_classes:
                    continue
            
            # מסנן דפוס שם קובץ
            if filters.file_pattern:
                if not re.search(filters.file_pattern, result.file_name, re.IGNORECASE):
                    continue
            
            filtered.append(result)
        
        return filtered
    
    def _sort_results(self, results: List[SearchResult], sort_order: SortOrder) -> List[SearchResult]:
        """מיון התוצאות"""
        
        if sort_order == SortOrder.RELEVANCE:
            return sorted(results, key=lambda x: x.relevance_score, reverse=True)
        
        elif sort_order == SortOrder.DATE_DESC:
            return sorted(results, key=lambda x: x.updated_at, reverse=True)
        
        elif sort_order == SortOrder.DATE_ASC:
            return sorted(results, key=lambda x: x.updated_at)
        
        elif sort_order == SortOrder.NAME_ASC:
            return sorted(results, key=lambda x: x.file_name.lower())
        
        elif sort_order == SortOrder.NAME_DESC:
            return sorted(results, key=lambda x: x.file_name.lower(), reverse=True)
        
        elif sort_order == SortOrder.SIZE_DESC:
            return sorted(results, key=lambda x: len(x.content), reverse=True)
        
        elif sort_order == SortOrder.SIZE_ASC:
            return sorted(results, key=lambda x: len(x.content))
        else:
            return results
    
    def _results_from_scores(self, file_scores: Dict[str, float], user_id: int,
                             rule_of: Callable[[str], MatchRule]) -> List[SearchResult]:
        """הופך ניקוד לכל קובץ לרשימת תוצאות, בשליפה מקובצת אחת למנה.

        ``_text_search`` ו-``_function_search`` החזיקו את הבלוק הזה פעמיים,
        מילה במילה, וכל אחד מהם שלף **קובץ-קובץ**. על 745 קבצים זה 745
        סיבובי רשת כדי להחזיר עשר תוצאות — 191.7 שניות בפרודקשן.

        **נפילה-לאחור רק על היעדר המתודה, לעולם לא על חריגה.** דמויות
        בדיקה ישנות בריפו חושפות ``get_latest_version`` בלבד, וזה מצב סטטי
        וידוע. חריגה אינה: נפילה-לאחור עליה הייתה הופכת כל תקלת מונגו
        חולפת לשליפה סדרתית של כל הקורפוס — כלומר מחזירה את הבאג ומחזיקה
        worker תפוס דקות. החריגה עולה ל-``search`` העוטפת, ובוובאפ, שקורא לה עם
        ``raise_on_error=True``, היא נגמרת בהודעת שגיאה למשתמש.

        ``rule_of(file_key)`` — איפה ההתאמה בקובץ, בשביל הקטע שהכרטיס מציג (``MatchRule``).
        """
        wanted = [
            file_key.split(':', 1)[1]
            for file_key, score in file_scores.items()
            if score > 0 and file_key.split(':', 1)[0] == str(user_id)
        ]
        if not wanted:
            return []

        fetch_many = getattr(db, "get_latest_versions_by_names", None)
        if fetch_many is None:
            # דמה ישנה בלבד. החריגה, אם תהיה, עולה הלאה גם כאן.
            docs = {}
            for file_name in wanted:
                file_data = db.get_latest_version(user_id, file_name)
                if file_data:
                    docs[file_name] = file_data
        else:
            docs = fetch_many(user_id, wanted, projection=SEARCH_RESULT_PROJECTION)

        results = []
        for file_key, score in file_scores.items():
            if score <= 0:
                continue
            user_id_str, file_name = file_key.split(':', 1)
            if user_id_str != str(user_id):
                continue
            file_data = docs.get(file_name)
            if file_data:
                results.append(self._create_search_result(file_data, score, rule_of(file_key)))
        return results

    def _create_search_result(self, file_data: Dict, score: float,
                              match: Optional[MatchRule] = None) -> SearchResult:
        """יצירת אובייקט תוצאת חיפוש"""
        
        # נרמול בטוח של שדות בעייתיים
        raw_tags = file_data.get('tags')
        safe_tags = list(raw_tags or [])

        raw_version = file_data.get('version')
        try:
            if isinstance(raw_version, bool):  # הגן מפני True/False שמתקבלים ממונגו לעתים
                safe_version = 1
            elif isinstance(raw_version, (int, float)):
                safe_version = int(raw_version)
            elif isinstance(raw_version, str):
                v = raw_version.strip()
                if v.isdigit():
                    safe_version = int(v)
                else:
                    # נסיון lenient: המרת מחרוזת מספרית לא שלמה (למשל "1.0")
                    safe_version = int(float(v))
            else:
                safe_version = 1
        except Exception:
            safe_version = 1

        # חילוץ snippet_id מה-ObjectId של המסמך
        raw_id = file_data.get('_id')
        snippet_id_str = str(raw_id) if raw_id else None

        code_content = str(file_data.get('code') or '')

        return SearchResult(
            file_name=str(file_data.get('file_name') or ''),
            content=code_content,
            programming_language=str(file_data.get('programming_language') or ''),
            tags=safe_tags,
            created_at=file_data.get('created_at') or datetime.now(timezone.utc),
            updated_at=file_data.get('updated_at') or datetime.now(timezone.utc),
            version=safe_version,
            relevance_score=float(score),
            snippet_id=snippet_id_str,
            match=match,
        )

    def _split_query_terms(self, query: str) -> Tuple[List[str], str]:
        """פיצול שאילתה למילים מלאות ול-prefix אחרון."""
        q = str(query or "")
        tokens = [t for t in re.findall(r"\b\w+\b", q.lower()) if t]
        if not tokens:
            return [], ""
        ends_with_word = bool(re.search(r"\w$", q))
        if ends_with_word:
            return tokens[:-1], tokens[-1]
        return tokens, ""

    def _add_suggestions_from_row(self, suggestions: Set[str], row: Dict[str, Any], prefix: str) -> None:
        if not prefix:
            return
        name = str(row.get("file_name") or "").strip()
        if name and name.lower().startswith(prefix):
            suggestions.add(name)
        lang = str(row.get("programming_language") or "").strip()
        if lang and lang.lower().startswith(prefix):
            suggestions.add(lang)
        try:
            for tag in list(row.get("tags") or []):
                tag_value = str(tag or "").strip()
                if tag_value and tag_value.lower().startswith(prefix):
                    suggestions.add(f"#{tag_value}")
        except Exception:
            pass
        desc = str(row.get("description") or "").strip()
        if desc:
            for token in re.findall(r"\b\w+\b", desc.lower()):
                if token.startswith(prefix):
                    suggestions.add(token)

    def _get_ready_index(self, user_id: int, max_age_minutes: int = 120) -> Optional[SearchIndex]:
        """מחזיר אינדקס אם כבר נבנה והוא טרי מספיק (ללא rebuild כבד)."""
        try:
            index = self.indexes.get(user_id)
        except Exception:
            return None
        if index is None:
            return None
        try:
            if index.should_rebuild(max_age_minutes=max_age_minutes):
                return None
        except Exception:
            return None
        return index
    
    def _suggest_from_text_search(
        self,
        user_id: int,
        completed_terms: List[str],
        prefix: str,
        limit: int = 10
    ) -> List[str]:
        """הצעות השלמה על בסיס $text לתנאים עם מילים מלאות."""
        if not completed_terms or not prefix:
            return []
        query_text = " ".join([t for t in completed_terms if t])
        if not query_text:
            return []
        try:
            candidate_limit = min(max(int(limit or 10) * 5, 20), 100)
        except Exception:
            candidate_limit = 20
        suggestions: Set[str] = set()

        # code_snippets דרך search_code ($text)
        try:
            search_code = getattr(db, "search_code", None)
            if callable(search_code):
                rows = search_code(user_id, query_text, limit=candidate_limit)
                for row in rows or []:
                    if isinstance(row, dict):
                        self._add_suggestions_from_row(suggestions, row, prefix)
        except Exception:
            pass

        # large_files ($text) - ללא שימוש ב-Regex
        try:
            coll = getattr(db, "large_files_collection", None)
            if coll is not None:
                match = {"user_id": user_id, "is_active": True, "$text": {"$search": query_text}}
                projection = {"file_name": 1, "programming_language": 1, "tags": 1, "description": 1}
                cursor = coll.find(match, projection)
                if isinstance(cursor, list):
                    rows = list(cursor)[:candidate_limit]
                else:
                    try:
                        cursor = cursor.limit(candidate_limit)
                    except Exception:
                        pass
                    try:
                        rows = list(islice(cursor, candidate_limit))
                    except Exception:
                        rows = list(cursor)[:candidate_limit]
                for row in rows or []:
                    if isinstance(row, dict):
                        self._add_suggestions_from_row(suggestions, row, prefix)
        except Exception:
            pass

        if not suggestions:
            return []
        out = sorted(suggestions, key=len)
        return out[:limit]

    def suggest_completions(self, user_id: int, partial_query: str, limit: int = 10) -> List[str]:
        """הצעות השלמה לחיפוש"""
        
        if len(partial_query) < 2:
            return []

        completed_terms, prefix = self._split_query_terms(partial_query)
        if not prefix:
            return []

        suggestions_set: Set[str] = set()

        # מקור מהיר: קאש של שמות קבצים/תגיות/שפות (ללא DB Regex)
        try:
            from autocomplete_manager import autocomplete
            try:
                for name in autocomplete.get_user_filenames(user_id):
                    if str(name).lower().startswith(prefix):
                        suggestions_set.add(str(name))
            except Exception:
                pass
            try:
                for tag in autocomplete.get_user_tags(user_id):
                    if str(tag).lower().startswith(prefix):
                        suggestions_set.add(f"#{tag}")
            except Exception:
                pass
            try:
                for lang in autocomplete.get_user_languages(user_id):
                    if str(lang).lower().startswith(prefix):
                        suggestions_set.add(str(lang))
            except Exception:
                pass
        except Exception:
            pass

        # הרחבה עם $text רק כשיש מילים מלאות (prefix בלבד לא נתמך ב-$text)
        suggestions_set.update(
            self._suggest_from_text_search(user_id, completed_terms, prefix, limit=limit)
        )

        # שימוש באינדקס בזיכרון רק אם כבר נבנה (בלי rebuild כבד)
        index = self._get_ready_index(user_id, max_age_minutes=120)
        if index is not None:
            try:
                for word in index.word_index.keys():
                    if str(word).lower().startswith(prefix):
                        suggestions_set.add(str(word))
            except Exception:
                pass
            try:
                for func_name in index.function_index.keys():
                    if str(func_name).lower().startswith(prefix):
                        suggestions_set.add(str(func_name))
            except Exception:
                pass
            try:
                for lang in index.language_index.keys():
                    if str(lang).lower().startswith(prefix):
                        suggestions_set.add(str(lang))
            except Exception:
                pass
            try:
                for tag in index.tag_index.keys():
                    if str(tag).lower().startswith(prefix):
                        suggestions_set.add(f"#{tag}")
            except Exception:
                pass

        if not suggestions_set:
            return []
        out = sorted(suggestions_set, key=len)
        return out[:limit]
    
    def get_search_statistics(self, user_id: int) -> Dict[str, Any]:
        """סטטיסטיקות חיפוש"""
        
        index = self.get_index(user_id)
        
        return {
            "indexed_words": len(index.word_index),
            "indexed_functions": len(index.function_index),
            "indexed_languages": len(index.language_index),
            "indexed_tags": len(index.tag_index),
            "last_update": index.last_update.isoformat(),
            "most_common_words": self._get_most_common_words(index, 10),
            "most_common_languages": self._get_most_common_languages(index),
            "most_common_tags": self._get_most_common_tags(index)
        }
    
    def _get_most_common_words(self, index: SearchIndex, limit: int) -> List[Tuple[str, int]]:
        """המילים הנפוצות ביותר"""
        
        word_counts = [(word, len(files)) for word, files in index.word_index.items()]
        word_counts.sort(key=lambda x: x[1], reverse=True)
        
        return word_counts[:limit]
    
    def _get_most_common_languages(self, index: SearchIndex) -> List[Tuple[str, int]]:
        """השפות הנפוצות ביותר"""
        
        lang_counts = [(lang, len(files)) for lang, files in index.language_index.items()]
        lang_counts.sort(key=lambda x: x[1], reverse=True)
        
        return lang_counts
    
    def _get_most_common_tags(self, index: SearchIndex) -> List[Tuple[str, int]]:
        """התגיות הנפוצות ביותר"""
        
        tag_counts = [(tag, len(files)) for tag, files in index.tag_index.items()]
        tag_counts.sort(key=lambda x: x[1], reverse=True)
        
        return tag_counts[:20]

class SearchQueryParser:
    """מפרש שאילתות חיפוש מתקדמות"""
    
    def __init__(self):
        # בנייה בטוחה של מפת אופרטורים ומסננים כדי למנוע AttributeError בזמן build של RTD
        ops: Dict[str, Any] = {}
        for name, fn in [("AND", "_and_operator"), ("OR", "_or_operator"), ("NOT", "_not_operator")]:
            if hasattr(self, fn):
                ops[name] = getattr(self, fn)
        for name, fn in [
            ("lang:", "_language_filter"),
            ("tag:", "_tag_filter"),
            ("func:", "_function_filter"),
            ("size:", "_size_filter"),
            ("date:", "_date_filter"),
        ]:
            if hasattr(self, fn):
                ops[name] = getattr(self, fn)
        self.operators = ops
    
    def parse_query(self, query: str) -> Dict[str, Any]:
        """פרסור שאילתת חיפוש מתקדמת"""
        
        # דוגמאות לשאילתות:
        # "python AND api"
        # "lang:python tag:web"
        # "func:connect size:>100"
        # "date:2024 NOT test"
        
        from typing import List, cast, TypedDict
        class _Parsed(TypedDict):
            terms: List[str]
            filters: SearchFilter
            operators: List[str]
        parsed: _Parsed = {
            'terms': [],
            'filters': SearchFilter(),
            'operators': []
        }
        
        # פרסור בסיסי (לצורך ההדגמה)
        tokens = query.split()
        
        for token in tokens:
            if ':' in token:
                # זה מסנן
                key, value = token.split(':', 1)
                self._apply_filter(parsed['filters'], key, value)
            elif token.upper() in ['AND', 'OR', 'NOT']:
                parsed['operators'].append(token.upper())
            else:
                parsed['terms'].append(token)
        
        from typing import cast, Dict, Any
        return cast(Dict[str, Any], parsed)
    
    def _apply_filter(self, filters: SearchFilter, key: str, value: str):
        """החלת מסנן"""
        
        if key == 'lang':
            filters.languages.append(value)
        elif key == 'tag':
            filters.tags.append(value)
        elif key == 'size':
            # פרסור size:>100, size:<50, size:100-500
            if value.startswith('>'):
                filters.min_size = int(value[1:])
            elif value.startswith('<'):
                filters.max_size = int(value[1:])
            elif '-' in value:
                min_val, max_val = value.split('-')
                filters.min_size = int(min_val)
                filters.max_size = int(max_val)
        # ועוד מסננים...

    # ===== Stubs בטוחים לאופרטורים כדי למנוע AttributeError בזמן build =====
    def _and_operator(self, left: Any, right: Any) -> Any:
        raise NotImplementedError("_and_operator is not implemented yet")

    def _or_operator(self, left: Any, right: Any) -> Any:
        raise NotImplementedError("_or_operator is not implemented yet")

    def _not_operator(self, operand: Any) -> Any:
        raise NotImplementedError("_not_operator is not implemented yet")

    # מסננים אופציונליים (stubs) — אם ייקראו בבנייה, יעלו שגיאה ברורה
    def _language_filter(self, filters: SearchFilter, value: str) -> None:
        filters.languages.append(value)

    def _tag_filter(self, filters: SearchFilter, value: str) -> None:
        filters.tags.append(value)

    def _function_filter(self, filters: SearchFilter, value: str) -> None:
        # מסנן סמלי בלבד כרגע; אינדקס פונקציות מופעל בצד המנוע
        filters.tags.append(f"func:{value}")

    def _size_filter(self, filters: SearchFilter, value: str) -> None:
        if value.startswith('>'):
            filters.min_size = int(value[1:])
        elif value.startswith('<'):
            filters.max_size = int(value[1:])
        elif '-' in value:
            min_val, max_val = value.split('-')
            filters.min_size = int(min_val)
            filters.max_size = int(max_val)

    def _date_filter(self, filters: SearchFilter, value: str) -> None:
        # Stub: פירוש תאריך בסיסי — שומר לסינון מאוחר יותר בצד המנוע אם ימומש
        try:
            # תאריכים מוחלטים או יחסיים ימומשו בהמשך
            pass
        except Exception:
            pass

# יצירת אינסטנס גלובלי
search_engine = AdvancedSearchEngine()
query_parser = SearchQueryParser()
