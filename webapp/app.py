#!/usr/bin/env python3
"""
Code Keeper Bot - Web Application
אפליקציית ווב לניהול וצפייה בקטעי קוד
"""

import os
import copy
import logging
import hashlib
import hmac
import json
import math
import time
import mimetypes
import uuid
import socket

from datetime import datetime, timezone
from functools import wraps, lru_cache
from types import SimpleNamespace
from typing import Optional, Dict, Any, Callable, List, Tuple, Union
from concurrent.futures import ThreadPoolExecutor

from flask import Flask, Blueprint, render_template, jsonify, request, session, redirect, url_for, send_file, abort, Response, g, flash, make_response, send_from_directory
from markupsafe import Markup
import threading
import atexit
import time as _time
from werkzeug.http import http_date, parse_date
from werkzeug.utils import secure_filename
from werkzeug.security import safe_join
from urllib.parse import urlparse, urlunparse, quote as url_quote
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge
from flask_compress import Compress
from pymongo import MongoClient, DESCENDING, ASCENDING
from pymongo.errors import PyMongoError
from pygments import highlight
from pygments.lexers import TextLexer, get_lexer_by_name, guess_lexer
from pygments.util import ClassNotFound
from pygments.formatters import HtmlFormatter
from pygments.styles import get_style_by_name
from bs4 import BeautifulSoup
from markdown import Markdown
from bson import ObjectId
from bson.binary import Binary
from bson.errors import InvalidId
from datetime import timedelta
import re
import sys
from pathlib import Path
import secrets
import yaml
import threading
import base64
import traceback
import asyncio


# --- שם אחד למודול ---
# הקובץ הזה הוא המודול ``webapp.app``, וכך מייבאים אותו בכל הקוד (``from webapp.app import get_db``
# ועוד). פייתון מזהה מודול לפי השם שלו ולא לפי הקובץ, ולכן קובץ שנטען בשם אחר — ``app`` מתוך
# ``webapp/``, או ``__main__`` בהרצה ישירה — נטען שוב במלואו ברגע שמישהו מבקש ``webapp.app``, וכל
# מה שרץ כאן בזמן טעינה רץ פעמיים: תהליכי הרקע, התראת העלייה, רישום ה-jobs. מכאן והלאה שום דבר
# לא רץ בעותק שנטען בשם אחר, וייבוא ממודול שבשורש הריפו לא עולה מעל הבלוק הזה: בהרצה ישירה
# השורש נכנס לנתיב החיפוש רק בתוכו.
if __name__ == "__main__":
    # ``python app.py`` / ``python webapp/app.py``: טוענים את הקובץ פעם אחת, בשמו, ומריצים ממנו
    # את שרת הפיתוח. ההמשך של העותק הזה, ``__main__``, לא רץ.
    _repo_root = str(Path(__file__).resolve().parents[1])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)
    # דרך importlib ולא ``from webapp.app import run_dev_server``: ייבוא של שם מתוך הקובץ שבו הוא
    # מוגדר, בהמשך אותו קובץ, נראה ל-mypy כשם שלא קיים ([attr-defined], ששלב ה-mypy ב-CI נכשל עליו).
    import importlib

    importlib.import_module("webapp.app").run_dev_server()
    raise SystemExit(0)
if __name__ != "webapp.app":
    raise ImportError(
        f"webapp/app.py נטען בשם {__name__!r} ולא כ-'webapp.app', ולכן כל ייבוא של webapp.app היה טוען "
        "אותו פעם נוספת. בגוניקורן: webapp.app:app עם --pythonpath לשורש הריפו, כמו ש-scripts/start_webapp.sh "
        "מפעיל — ו-WEBAPP_WSGI_APP לא מוגדר ל-app:app. בהרצה מקומית: python app.py."
    )


# Cache עבור בדיקות persistent login
_persistent_login_cache = {}
_persistent_login_cache_lock = threading.Lock()


def _check_persistent_login_cached(user_id: str) -> bool:
    """בדיקת persistent login עם cache של 60 שניות"""
    now = time.time()
    token = request.cookies.get(REMEMBER_COOKIE_NAME)
    if not token:
        return False

    # cache key כולל גם את ה-token (חלק ממנו) כדי להימנע מזיהום בין מכשירים
    cache_key = f"persistent_{user_id}_{token[:16]}"

    # בדיקת Cache (בנעילה כדי למנוע race / dict-size-change)
    with _persistent_login_cache_lock:
        if cache_key in _persistent_login_cache:
            cached_value, expires_at = _persistent_login_cache[cache_key]
            if expires_at > now:
                return cached_value

    # Cache miss - בדיקה מול DB
    has_persistent = False
    try:
        db = get_db()
        doc = db.remember_tokens.find_one({'token': token, 'user_id': user_id})
        if doc:
            exp = doc.get('expires_at')
            if isinstance(exp, datetime):
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=timezone.utc)
                has_persistent = exp > datetime.now(timezone.utc)
            else:
                try:
                    dt = datetime.fromisoformat(str(exp))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    has_persistent = dt > datetime.now(timezone.utc)
                except Exception:
                    has_persistent = False
    except Exception:
        has_persistent = False

    # שמירה ב-cache
    with _persistent_login_cache_lock:
        _persistent_login_cache[cache_key] = (has_persistent, now + 60)

        # ניקוי cache ישן (בטוח)
        if len(_persistent_login_cache) > 1000:
            keys_to_remove = [k for k, v in list(_persistent_login_cache.items()) if v[1] < now]
            for k in keys_to_remove:
                _persistent_login_cache.pop(k, None)

    return has_persistent


# --- Logging: honor LOG_LEVEL for the WebApp process ---
def _env_log_level_name(default: str = "INFO") -> str:
    raw = os.getenv("LOG_LEVEL")
    value = (str(raw or "")).strip()
    if not value:
        return str(default or "INFO").strip().upper() or "INFO"
    upper = value.upper()
    if upper == "WARN":
        return "WARNING"
    if upper == "FATAL":
        return "CRITICAL"
    if upper.isdigit():
        return upper
    if upper in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        return upper
    return str(default or "INFO").strip().upper() or "INFO"


_WEBAPP_LOG_LEVEL_NAME = _env_log_level_name("INFO")
try:
    _WEBAPP_LOG_LEVEL = int(_WEBAPP_LOG_LEVEL_NAME) if _WEBAPP_LOG_LEVEL_NAME.isdigit() else getattr(logging, _WEBAPP_LOG_LEVEL_NAME, logging.INFO)
except Exception:
    _WEBAPP_LOG_LEVEL_NAME = "INFO"
    _WEBAPP_LOG_LEVEL = logging.INFO

_root_logger = logging.getLogger()
if not _root_logger.handlers:
    logging.basicConfig(
        level=_WEBAPP_LOG_LEVEL,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )
else:
    _root_logger.setLevel(_WEBAPP_LOG_LEVEL)


# שורש הריפו, לנתיבי קבצים (OPENAPI_SPEC_PATH). הוא כבר בנתיב החיפוש: ``webapp.app`` נטען
# רק כשהשורש בנתיב, וההרצה הישירה מכניסה אותו בבלוק שבראש הקובץ.
ROOT_DIR = str(Path(__file__).resolve().parents[1])

# Best-effort: keep redaction + structlog level in sync with LOG_LEVEL.
try:
    from utils import install_sensitive_filter  # noqa: E402
    install_sensitive_filter()
except Exception:
    pass
try:
    from observability import setup_structlog_logging as _setup_structlog_logging  # noqa: E402
    _setup_structlog_logging(_WEBAPP_LOG_LEVEL_NAME)
except Exception:
    pass

from http_sync import request as http_request  # noqa: E402

# תקרת אורך פתק, לשימוש בתבניות. כמו כל ייבוא ממודול שבשורש הריפו, לא עולה מעל בלוק השם
# שבראש הקובץ — tests/test_webapp_import_paths.py נופל אם כן.
from sticky_notes_target import MAX_NOTE_CHARS as MAX_NOTE_CHARS_FOR_TEMPLATES  # noqa: E402
# ותקרת אורך תגובה בשרשור על פתק — מאותה סיבה, למונה התווים של החלונית.
from note_threads import MAX_COMMENT_CHARS as MAX_THREAD_COMMENT_CHARS_FOR_TEMPLATES  # noqa: E402
from note_reminder_state import active_reminder_filter  # noqa: E402
# השם שבו פתק מוצג בשורה אחת — אותה פונקציה של התראת הפוש וחלונית הפעמון.
from sticky_notes_target import NOTE_LABEL_FIELDS, note_label  # noqa: E402
# איפה פתק יושב (כרטיס "פתקים אחרונים"): סוג היעד ושדותיו, ושמות הלוחות. והכרטיס מציג רק פתקים
# שאינם בארכיון — באותו פילטר שסופר את תקרת הפתקים ושמסתיר את הארכיון בחיפוש.
from sticky_notes_target import TARGET_FIELDS, active_notes_filter, note_target_ref  # noqa: E402
from note_boards import board_names_by_id  # noqa: E402

from utils import TimeUtils, detect_language_from_filename  # noqa: E402
# פענוח ה-CRLF ששליחת טופס HTML מוסיפה לערך של textarea. זה לא ניקוי של תוכן:
# הוובאפ שומר בדיוק את מה שהמשתמש כתב (ראו services/line_endings.py).
from services.line_endings import decode_form_newlines  # noqa: E402
# קישור שמוביל לעמוד נפתח בלשונית חדשה, ברנדרר של מצב הקריאה ושל גיבוי התצוגה החיה (``_render_markdown_preview``).
from services.md_link_target import LinkTargetExtension  # noqa: E402
# מה נחשב Markdown — הכלל של הוובאפ, שגם שרת ה-MCP קורא (ראו services/markdown_files.py).
from services.markdown_files import (  # noqa: E402
    MARKDOWN_FILE_SUFFIXES as _MARKDOWN_FILE_SUFFIXES,
    MARKDOWN_LANGUAGES as _MARKDOWN_LANGUAGES,
    is_markdown_file as _is_markdown_file_shared,
)
# אזהרה לצד קוד שמוצג, כשיש בו תווים שמשנים את סדר התצוגה (ראו services/code_service.py).
from services.code_service import bidi_warning_for_display  # noqa: E402
# קישורי השיתוף של ייצוא ה-HTML המעוצב — שם האוסף והאינדקסים שלו (מודול שורש טהור, ראו styled_shares.py).
from styled_shares import (  # noqa: E402
    STYLED_SHARES_COLLECTION,
    STYLED_SHARE_DELETE_KEY_HASH_FIELD,
    STYLED_SHARE_FORMAT_MARKDOWN,
    STYLED_SHARE_MAX_MARKDOWN_BYTES,
    STYLED_SHARE_ORIGIN_FIELD,
    STYLED_SHARE_ORIGIN_PUBLIC_EDITOR,
    STYLED_SHARE_TOKEN_RE,
    markdown_share_fields,
    new_styled_share_secret,
    styled_share_delete_key_hash,
)
# כללי תאריכי קובץ — מודול שורש טהור. חייב להיות אחרי הכנת ה-sys.path
# שלמעלה, ראו tests/test_webapp_import_paths.py.
from file_dates import (  # noqa: E402
    VERSION_CREATED_AT_FIELD,
    inherited_created_at,
    file_was_edited,
    version_created_at,
)
# הגרסה האחרונה של קובץ — מודול שורש טהור, אותו כלל שהגיבוי האישי בוחר בו. ראו file_versions.py
from file_versions import LATEST_VERSION_SORT_BY  # noqa: E402
# גיל התיאור — מודול שורש טהור, אותו כלל בדיוק שמסלול השמירה של הבוט
# ושל ה-MCP מריץ. ראו file_description.py, ובפרט למה הוא כאן ולא ב-
# ``database.repository``: ייבוא משם ברמת המודול מפיל את ``import
# webapp.app`` בסביבה בלי ``MONGODB_URL``, ויש טסט שאוכף את זה.
from file_description import (  # noqa: E402
    DESCRIPTION_SET_AT_VERSION_FIELD,
    FILE_DESCRIPTION_MAX_CHARS,
    description_length_error,
    format_length_refusal,
    description_stamp_for_new_version,
    normalized_version,
)
# מחיקה רכה — מודול שורש טהור, אותה שאילתה שהבוט מריץ. ראו file_deletion.py
from file_deletion import (  # noqa: E402
    RECYCLE_BIN_COLLECTIONS,
    RECYCLE_BIN_TTL_FIELD,
    SINGLE_ACTIVE_COLLECTIONS,
    RestoreConflict,
    is_recycle_bin_ttl_index,
    purge_files_by_names,
    recycle_bin_count_stages,
    recycle_bin_page_stages,
    recycle_bin_rows_pipeline,
    resolve_owned_file_names,
    resolve_trashed_file_names,
    restore_files_by_names,
    soft_delete_files_by_names as _soft_delete_files_by_names,
)
# ירושת סימון המועדף לגרסה חדשה — מודול שורש בלי חיבור משלו, אותו כלל
# שמסלול השמירה של הבוט ושל ה-MCP מריץ. ראו file_favorite.py.
from file_favorite import favorite_fields_for_new_version, file_is_favorite  # noqa: E402
# חיתוך שורת תגיות ונרמול העדכון המהיר — מודול שורש טהור, החיתוך היחיד
# לעריכה, להעלאה ול-quick-update. ראו file_tags.py.
from file_tags import normalize_quick_update_tags, split_tags_text  # noqa: E402
# כתובת הוובאפ — מודול שורש טהור, הקורא היחיד של ``WEBAPP_URL``, בלי ברירת מחדל. ראו webapp_url.py.
from webapp_url import approval_notice, log_webapp_url_status, webapp_base_url_for_request, webapp_url_status  # noqa: E402
from user_stats import user_stats  # noqa: E402
from webapp.size_format import format_file_size as _format_file_size_shared
# שם קובץ בשורה עברית (הפילטר ``file_name``) — התאום של ``utils/file-name.js``. ראו file_name_display.py.
from webapp.file_name_display import TEMPLATE_FILTERS as _FILE_NAME_TEMPLATE_FILTERS  # noqa: E402
from webapp.activity_tracker import log_user_event  # noqa: E402
from webapp.config_radar import build_config_radar_snapshot  # noqa: E402
# המסגרת של תצוגת ה-HTML: ה-CSP של ``/raw_html`` ומדווח הגלילה שהפתקים נשענים עליו.
from webapp import html_preview_frame  # noqa: E402
# הצ'קליסט "צעדים ראשונים" בדשבורד: שמות הדגלים ב-``ui_prefs`` ש-``/api/ui_prefs`` כותב,
# והרישום של בחירת ערכה "רק במכשיר הזה".
from webapp import first_steps  # noqa: E402
from webapp.gallery import GALLERY_SLIDES, share_image as gallery_share_image  # noqa: E402
from webapp.sentry_privacy import hide_request_text, unwanted_integrations, without_visitor_details  # noqa: E402
from webapp.visitor_ip import visitor_network  # noqa: E402
from webapp.legacy_host_redirect import (  # noqa: E402
    legacy_redirect_config,
    legacy_redirect_for,
    log_legacy_redirect_status,
)
from webapp.markdown_editor import THEME_ID as MARKDOWN_EDITOR_THEME_ID, demo_text as markdown_editor_demo_text  # noqa: E402
from webapp.markdown_editor import LIGHT_THEME_ID as MARKDOWN_EDITOR_LIGHT_THEME_ID  # noqa: E402
from webapp.markdown_editor import (  # noqa: E402
    EXPORT_THEME_IDS as MARKDOWN_EDITOR_EXPORT_THEME_IDS,
    PUBLIC_SHARE_DAILY_LIMIT as MARKDOWN_EDITOR_PUBLIC_SHARE_DAILY_LIMIT,
    PUBLIC_SHARE_DAILY_WINDOW as MARKDOWN_EDITOR_PUBLIC_SHARE_DAILY_WINDOW,
    PUBLIC_SHARE_MAX_BODY_BYTES as MARKDOWN_EDITOR_PUBLIC_SHARE_MAX_BODY_BYTES,
    PUBLIC_SHARE_RATE_LIMIT as MARKDOWN_EDITOR_PUBLIC_SHARE_RATE_LIMIT,
    export_hljs_fallback_css as markdown_editor_hljs_fallback_css,
    export_themes as markdown_editor_export_themes,
    katex_inline_css as markdown_editor_katex_css,
)
from services import editor_ai_quota  # noqa: E402
from services import editor_tidy_service as editor_tidy  # noqa: E402
from services import observability_dashboard as observability_service  # noqa: E402
from services.diff_service import get_diff_service, DiffMode  # noqa: E402
from services.db_health_service import (  # noqa: E402
    SyncDatabaseHealthService,
    InvalidCollectionNameError,
    CollectionAccessDeniedError,
    MAX_SKIP,
    clean_db_health_filter_value,
)
from services.query_profiler_service import (  # noqa: E402
    # ייבוא ברמת המודול ולא בתוך הפונקציה: שם מחלקה ב-``except`` מוערך רק כשחריגה
    # מגיעה לשם, ולכן שם שאינו קיים היה מתגלה כ-NameError רק בזמן כשל אמיתי.
    ExplainTimeoutError as _ProfilerExplainTimeout,
    ProfilerInputError as _ProfilerInputError,
    ProfilerPagingError,
    PROFILER_WINDOW_HOURS,
)
from services.git_mirror_service import get_mirror_service  # noqa: E402
from services.styled_export_service import (  # noqa: E402
    COPY_CODE_SCRIPT_CSP_HASH,
    EDITOR_EXPORT_CONTENT_MARKER_TEXT,
    export_mermaid_theme,
    generate_css_variables,
    get_export_theme,
    list_export_presets,
    markdown_to_html,
    render_editor_export_skeleton,
    render_public_editor_share_page,
    render_styled_export_skeleton,
    render_styled_html,
    render_styled_share_page,
    styled_export_filename,
    styled_export_title,
    styled_share_csp,
    styled_share_page_csp,
)
from services.theme_parser_service import (  # noqa: E402
    MD_DOC_THEME_UI_CONDITION,
    build_md_doc_theme_css,
    exclude_md_doc_theme_from_hljs_css,
    parse_vscode_theme,
    validate_theme_json,
)


# --- Observability: הרצת פעולות כבדות בת׳רד (תואם Flask sync) ---
_OBSERVABILITY_THREADPOOL = ThreadPoolExecutor(
    max_workers=max(2, min(16, int(os.getenv('OBSERVABILITY_THREADPOOL_WORKERS') or 6))),
    thread_name_prefix='observability',
)


def _run_observability_blocking(func, *args, **kwargs):
    """מריץ פונקציה כבדה בת׳רד ומחזיר תוצאה (ללא async/await)."""
    return _OBSERVABILITY_THREADPOOL.submit(func, *args, **kwargs).result()

# קונפיגורציה מרכזית (Pydantic Settings)
try:  # שמירה על יציבות גם בסביבות דוקס/CI
    from config import config as cfg
except Exception:  # pragma: no cover
    cfg = None

# --- Smart Projection (Performance) ---
# ברירת מחדל למסכי רשימות: אל תמשוך שדות "כבדים" מה-DB.
# חשוב: מסכי צפייה/עריכה של קובץ בודד עדיין מושכים מסמך מלא.
try:  # prefer the canonical list projection from repository layer
    from database.repository import HEAVY_FIELDS_EXCLUDE_PROJECTION as _HEAVY_FIELDS_EXCLUDE_PROJECTION  # type: ignore
except Exception:  # pragma: no cover - fallback for minimal environments
    # חייב להישאר זהה לקבוע הקנוני ב-database/repository.py. חסר כאן בעבר raw_data,
    # כלומר בסביבה מינימלית שדה כבד היה נמשך בשאילתות רשימה בלי שאיש ישים לב.
    _HEAVY_FIELDS_EXCLUDE_PROJECTION = {
        "code": 0, "content": 0, "raw_data": 0, "raw_content": 0, "snippetEmbedding": 0,
    }

LIST_EXCLUDE_HEAVY_PROJECTION: Dict[str, int] = dict(_HEAVY_FIELDS_EXCLUDE_PROJECTION)

# --- Semantic chunk cleanup ---
# מסלולי סל המיחזור כאן כותבים ישירות ל-``db.code_snippets`` ואינם עוברים דרך
# ``database/repository.py``, ולכן הם צריכים את אותם helpers בעצמם. בסביבה
# מינימלית (בלי שכבת ה-DB) נופלים ל-no-op כדי לא להפיל את טעינת המודול.
try:
    from database.manager import (  # type: ignore
        delete_snippet_chunks as _delete_snippet_chunks,
        mark_snippets_for_reindex as _mark_snippets_for_reindex,
    )
except Exception:  # pragma: no cover - fallback for minimal environments
    def _delete_snippet_chunks(*_args: Any, **_kwargs: Any) -> int:
        return 0

    def _mark_snippets_for_reindex(*_args: Any, **_kwargs: Any) -> int:
        return 0


def _clear_superseded_chunks(doc: Dict[str, Any], inserted_id: Any) -> None:
    """מוחק את הצ'אנקים הסמנטיים של הגרסאות הקודמות של אותו קובץ.

    שמירת גרסה חדשה ב-WebApp אינה מכבה את הגרסה הקודמת (``is_active`` שלה
    נשאר True), ולכן בלי הקריאה הזו כל גרסה היסטורית נשארת מאונדקסת ומתחרה
    על מקומות ה-ANN. הקריאה נעשית **אחרי** הכנסה מוצלחת בלבד: מחיקה לפני
    ההכנסה הייתה מוציאה את הגרסה הנוכחית מהחיפוש הסמנטי אם ההכנסה תיכשל,
    ושום דבר לא היה מחזיר אותה.

    ``user_id``/``file_name`` נקראים מהמסמך עצמו כדי שאותה קריאה תתאים לכל
    מסלולי השמירה ב-WebApp, שלכל אחד מהם שמות משתנים משלו.

    המחיקה מוגבלת ל-``version`` נמוך מזה של המסמך שנכתב, ולא ל"הכל חוץ
    ממני": כששתי שמירות של אותו קובץ חופפות, ניקוי של הישנה יכול לרוץ אחרי
    שהחדשה כבר נשמרה ולמחוק דווקא את הצ'אנקים שלה. בלי ``version`` במסמך
    לא מוחקים כלום — הג'וב היומי ינקה את הגרסאות הישנות.
    """
    if not inserted_id:
        return
    try:
        user_id = int(doc.get('user_id'))
        file_name = str(doc.get('file_name') or '')
        version = int(doc.get('version'))
    except (TypeError, ValueError):
        return
    if not file_name:
        return
    _delete_snippet_chunks(
        user_id,
        file_name=file_name,
        exclude_snippet_id=inserted_id,
        older_than_version=version,
    )

# --- Smart Projection helpers ---
# מסמכים חדשים יכולים להכיל file_size/lines_count (נשמרים בזמן שמירה).
# למסמכים ישנים: נחשב ב-DB (בלי להחזיר את `code`) באמצעות $strLenBytes/$split.
_MONGO_FILE_SIZE_FROM_CODE = {
    '$cond': {
        'if': {'$and': [
            {'$ne': ['$code', None]},
            {'$eq': [{'$type': '$code'}, 'string']},
        ]},
        'then': {'$strLenBytes': '$code'},
        'else': 0,
    }
}
_MONGO_LINES_COUNT_FROM_CODE = {
    '$cond': {
        'if': {'$and': [
            {'$ne': ['$code', None]},
            {'$eq': [{'$type': '$code'}, 'string']},
        ]},
        # הערה: $split שומר תאימות טובה מספיק למסך רשימה (לא מושלם לעומת splitlines()).
        'then': {'$size': {'$split': ['$code', '\n']}},
        'else': 0,
    }
}
_MONGO_ADD_SIZE_LINES_STAGE = {
    '$addFields': {
        'file_size': {'$ifNull': ['$file_size', _MONGO_FILE_SIZE_FROM_CODE]},
        'lines_count': {'$ifNull': ['$lines_count', _MONGO_LINES_COUNT_FROM_CODE]},
    }
}


#: "הקובץ אינו ריק", לפי ``file_size`` השמור. ``None`` מתאים גם לשדה חסר
#: (https://www.mongodb.com/docs/manual/tutorial/query-for-null-fields/),
#: ומסמך בלי גודל שמור נחשב לא-ריק: אי אפשר לדעת את גודלו בלי למשוך את
#: ``code``, והסתרת קובץ של משתמש גרועה מהצגתו. ב-23.9.2026 לכל 1,406
#: המסמכים במסד היה ``file_size`` שמור (קיבוץ לפי ``$type`` של השדה על כל
#: ``code_snippets``), ולכן זו רשת ביטחון ולא מקרה חי.
_NON_EMPTY_FILE_MATCH: Dict[str, Any] = {
    '$or': [{'file_size': {'$gt': 0}}, {'file_size': None}],
}


def _latest_version_per_file_stages(
    match: Dict[str, Any],
    *,
    non_empty_only: bool = True,
    favorites_only: bool = False,
    file_match: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """שלבי "הגרסה האחרונה לכל שם קובץ" — שורה אחת לכל קובץ, בלי גוף הקובץ.

    כל עריכה יוצרת מסמך חדש ב-``code_snippets``, ולכן מסך רשימה חייב לקבץ
    לפי ``file_name`` ולקחת את ה-``version`` הגבוה. ``match`` מסנן **גרסאות**
    לפני הקיבוץ (משתמש, פעיל, שפה, חיפוש, קטגוריה).

    **הסדר כאן הוא כל העניין: רק ``$match`` רשאי לבוא לפני ההיטלה.** כך מונגו
    מחיל את הורדת השדות הכבדים כבר בשכבת השאילתה, והמסמכים שמגיעים לקיבוץ
    קטנים באמת. שלב אחר באמצע — עד 23.9.2026 ישב שם ``$addFields`` שחישב
    גודל מתוך ``$code`` — מבטל את זה: ההיטלה רצה אז כשלב בצינור, ושם היא
    **לא** מקטינה את מה שהשלב הבא נספר עליו. נמדד ב-23.9.2026 על הקלאסטר
    ‏(MongoDB 8.0.32, Atlas Flex), ב-``explain`` במצב ``executionStats``,
    בשדה ``totalDataSizeSortedBytesEstimate`` של שלב המיון: מיון של אותם 79
    מסמכים נספר 2,585,634 בתים בצורה הישנה ו-93,939 כשההיטלה צמודה ל-
    ``$match``. אצל המשתמש הראשי הגודל המלא של כל הגרסאות היה 35,776,968
    בתים (``$bsonSize``), מעל תקרת המיון של האשכול
    (``internalQueryMaxBlockingSortMemoryUsageBytes``, 33,554,432 לפי
    ``serverParameters`` שב-explain), ו"שאר קבצים" החזיר 500 עם שגיאה 292.

    ``allowDiskUse`` **אינו** מציל כאן: *"Atlas Free clusters and Flex
    clusters don't support writing temporary files to disk. Atlas ignores
    the ``allowDiskUse`` option"*
    (https://www.mongodb.com/docs/atlas/reference/free-shared-limitations/).

    **קיבוץ בלי מיון מקדים.** ``$top`` בוחר את הגרסה הגבוהה בתוך הקיבוץ
    עצמו (MongoDB 5.2 ומעלה), כך שאין מיון שחוסם על כל הגרסאות — הזיכרון
    גדל עם מספר הקבצים ולא עם מספר הגרסאות. ``_id`` שובר שוויון בין שתי
    גרסאות עם אותו מספר, כפי שתיעוד ``$top`` ממליץ. על הנתונים המלאים
    בפרודקשן, באותה מדידה, הצינור של "כל הקבצים" רץ ב-26ms
    (``executionTimeMillis``), והמיון של העמוד הראשון נספר 23,738 בתים. גם
    בעמוד האחרון הוא לא יכול לעבור בהרבה את המטא-דאטה של כל הגרסאות בלי
    השדות הכבדים — 838,899 בתים ב-``$bsonSize``, פחות מ-3% מהתקרה.

    **החרגה ולא רשימת שדות מותרים.** ``LIST_EXCLUDE_HEAVY_PROJECTION``
    מוריד את הכבדים ומשאיר את השאר, ולכן שדה שיתווסף למסמך יגיע לרשימה
    בלי שמישהו יזכור להוסיף אותו כאן.

    ``non_empty_only`` — לסנן קבצים ריקים לפי ``_NON_EMPTY_FILE_MATCH``.
    הסינון חל על הגרסאות **לפני** הקיבוץ, כך שנבחרת הגרסה האחרונה
    הלא-ריקה. **כבוי אצל מי שלא סינן קודם** (רשימת הריפואים, הווידג'ט,
    המועדפים, תצוגת ריפו): הוספת הסינון הייתה משנה את קבוצת התוצאות.

    ``favorites_only`` — הכלל ברמת הקובץ של ``file_favorite.py``: קובץ
    נכנס אם **איזושהי** גרסה פעילה שלו מסומנת, והשורה היא הגרסה האחרונה
    שלו גם כשהיא עצמה לא מסומנת. ``favorited_at`` של השורה הוא הסימון
    האחרון בקובץ. סינון ``is_favorite`` בתוך ``match`` היה בוחר את האחרונה
    **מבין המסומנות** — ובפרודקשן נמצאו שני קבצים שבהם זו גרסה ישנה.

    ``file_match`` — תנאים על **הקובץ**, שנבדקים על הגרסה שהשורה מציגה (האחרונה),
    אחרי הקיבוץ. כאן יושבים מסנני הקטגוריה — תגית ריפו, "שאר קבצים": אותה שאלה
    ש-``repo_pipeline`` ב-``files()`` (רשימת הריפואים) שואל כשהוא משייך קובץ
    לריפו לפי הגרסה האחרונה שלו. ב-
    ``match`` הם סיננו **גרסאות**, ו-``$top`` בחר את האחרונה **מבין המתאימות**:
    קובץ שעבר לריפו אחר הוצג גם בישן, בגרסה הישנה, וקובץ ידני שיובא אחר כך
    מ-GitHub המשיך להופיע ב"שאר קבצים". מאותה סיבה יושב כאן גם החיפוש בשם,
    בתיאור ובתגיות (``_files_search_file_match``), מאז שהוחלף בו ה-``$text``,
    שמונגו מחייבת ב-``$match`` הראשון. לפני הקיבוץ נשארים רק התחום (משתמש,
    גרסאות פעילות, שפה, ובנפתחו לאחרונה — השמות) וסינון הקבצים הריקים
    (``non_empty_only``, וראו את ההערה ליד ``recent_stages`` ב-``files()``).
    """
    stages: List[Dict[str, Any]] = [{'$match': match}]
    if non_empty_only:
        stages.append({'$match': dict(_NON_EMPTY_FILE_MATCH)})
    stages.append({'$project': dict(LIST_EXCLUDE_HEAVY_PROJECTION)})
    group: Dict[str, Any] = {
        '_id': '$file_name',
        'latest': {'$top': {'sortBy': dict(LATEST_VERSION_SORT_BY), 'output': '$$ROOT'}},
    }
    if favorites_only:
        # ``$max`` מתעלם מ-null כל עוד יש ערך אחר, ובוליאני משווה לפי סדר
        # BSON (false < true) — https://www.mongodb.com/docs/manual/reference/operator/aggregation/max/
        group['is_favorite'] = {'$max': {'$eq': ['$is_favorite', True]}}
        group['favorited_at'] = {
            '$max': {'$cond': [{'$eq': ['$is_favorite', True]}, '$favorited_at', None]},
        }
        stages.append({'$group': group})
        stages.append({'$match': {'is_favorite': True}})
        # הערך מהמסמך האחרון בממוזג גובר (תיעוד ``$mergeObjects``), ולכן
        # הסימון ברמת הקובץ דורס את מה שכתוב על הגרסה עצמה.
        stages.append({'$replaceRoot': {'newRoot': {'$mergeObjects': [
            '$latest', {'is_favorite': True, 'favorited_at': '$favorited_at'},
        ]}}})
    else:
        stages.append({'$group': group})
        stages.append({'$replaceRoot': {'newRoot': '$latest'}})
    if file_match:
        stages.append({'$match': dict(file_match)})
    return stages


def _files_search_file_match(search_query: str) -> Optional[Dict[str, Any]]:
    """התיבה "חיפוש לפי שם, תיאור או תגית" בעמוד הקבצים — תנאי על **הקובץ**.

    כל מילה בשאילתה (מופרדות ברווחים) חייבת להופיע באחד משלושה: שם הקובץ,
    התיאור, או אחת התגיות — חלק ממילה מספיק, ובלי הבדל בין אותיות גדולות
    לקטנות. ``#`` בתחילת מילה יורד, כדי ש-``#python`` ימצא את התגית ``python``.
    ``None`` כשאין מילים — אין מה לסנן.

    **תוכן הקובץ אינו נבדק, בכוונה.** עד אוקטובר 2026 התיבה הריצה ``$text`` על
    ``search_text_idx``, שכולל גם את ``code`` — ולכן, בניגוד לטקסט שבתיבה, היא
    מצאה קבצים שהמילה מופיעה רק בקוד שלהם, בלי להראות איפה, והקובץ שהמילה
    בתגית שלו נקבר ביניהם. ``$text`` גם מתאים רק מילה שלמה: ``view`` לא מצא את
    ``view_file.html``. חיפוש בתוכן הוא תפקיד התיבה הראשונה (החיפוש הגלובלי),
    שמראה גם איפה המילה בקוד.

    **התנאי נבדק על הגרסה שהשורה מציגה** — הוא נכנס ל-``file_match`` של
    :func:`_latest_version_per_file_stages`, אחרי הקיבוץ. ב-``$match`` שלפני
    הקיבוץ הוא היה מסנן **גרסאות**: קובץ שתגית הייתה רק בגרסה ישנה שלו נמצא,
    ומוצגת הייתה דווקא הגרסה הישנה. אחרי הקיבוץ השדות הכבדים כבר בחוץ, והסינון
    קורא בדיוק את המסמכים שפתיחת העמוד בלי חיפוש כבר קוראת (``totalDocsExamined``
    ב-``explain``, MongoDB 8.0 מקומי על נתונים סינתטיים, 25.10.2026).

    המילים עוברות ``re.escape``: ``a.b`` מחפש נקודה, ולא "כל תו". ``re.escape``
    משאיר NUL כמו שהוא, ו-``$regex`` של מונגו דוחה ביטוי שיש בו NUL ("Regular
    expression cannot contain an embedded null byte", קוד 2 — נמדד מול MongoDB
    8.0 מקומי) — ``/files?q=%00`` הפיל את העמוד. לכן NUL נכתב ``\\x00``: אותו
    תו, בכתיב ש-PCRE מכיר, בלי NUL במחרוזת עצמה.
    """
    patterns = [
        re.escape(term).replace('\x00', r'\x00')
        for term in (t.lstrip('#') for t in (search_query or '').split())
        if term
    ]
    clauses = [
        {'$or': [
            {'file_name': {'$regex': pattern, '$options': 'i'}},
            {'description': {'$regex': pattern, '$options': 'i'}},
            {'tags': {'$regex': pattern, '$options': 'i'}},
        ]}
        for pattern in patterns
    ]
    if not clauses:
        return None
    return clauses[0] if len(clauses) == 1 else {'$and': clauses}


def _all_of(*conditions: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """תנאי אחד שכל התנאים שאינם ``None`` חייבים להתקיים בו — או ``None`` כשאין אף אחד."""
    present = [c for c in conditions if c]
    if not present:
        return None
    return present[0] if len(present) == 1 else {'$and': present}


def _attach_file_size_and_lines(doc: Dict[str, Any], code_value: Any) -> None:
    """מוסיף file_size/lines_count למסמכי CodeSnippet שנכתבים ישירות ל-DB."""
    try:
        if doc.get("file_size") is not None and doc.get("lines_count") is not None:
            return
    except Exception:
        # אם doc לא מתנהג כמו dict סטנדרטי ננסה בכל זאת
        pass

    size_bytes = 0
    lines_count = 0
    try:
        if isinstance(code_value, (bytes, bytearray)):
            size_bytes = int(len(code_value))
            try:
                text = bytes(code_value).decode("utf-8", errors="ignore")
            except Exception:
                text = ""
            # עקביות עם מסלולי MongoDB: ספירה לפי '\n' (כולל newline בסוף).
            lines_count = int(len(text.split('\n'))) if text else 0
        else:
            try:
                text = "" if code_value is None else str(code_value)
            except Exception:
                text = ""
            if text:
                try:
                    size_bytes = int(len(text.encode("utf-8", errors="ignore")))
                except Exception:
                    size_bytes = 0
                try:
                    lines_count = int(len(text.split('\n')))
                except Exception:
                    lines_count = 0
    except Exception:
        size_bytes = 0
        lines_count = 0

    try:
        if doc.get("file_size") is None:
            doc["file_size"] = int(size_bytes)
    except Exception:
        doc["file_size"] = int(size_bytes)
    try:
        if doc.get("lines_count") is None:
            doc["lines_count"] = int(lines_count)
    except Exception:
        doc["lines_count"] = int(lines_count)


def _attach_description_stamp(doc: Dict[str, Any], *previous_docs: Any) -> None:
    """מוסיף את חותמת גיל התיאור למסמך גרסה שנכתב ישירות ל-DB.

    האח של :func:`_attach_file_size_and_lines`, ומאותה סיבה בדיוק: חמישה
    ראוטים בקובץ הזה כותבים ``code_snippets.insert_one`` בעצמם ואינם
    עוברים ב-``save_code_snippet``, ולכן כל שדה נגזר צריך כאן נקודה אחת
    שכולם קוראים לה. **הכלל עצמו אינו כאן** — הוא ב-``file_description``,
    ומשם מריצים אותו גם הבוט וגם ה-MCP; מה שכאן הוא רק החיבור אליו.

    ``previous_docs`` נבדקים לפי הסדר והראשון שהוא ``dict`` מנצח, בדיוק
    כמו ב-``inherited_created_at`` — ומאותה סיבה: הראוטים מחזיקים כמה
    מועמדים ל"המסמך הקודם" (הגרסה האחרונה, המסמך שנטען לעמוד, הגרסה
    שמשחזרים), ומיזוג ביניהם היה מאפשר למסמך בלי תיאור לדרוס את זה שיש
    לו. **המועמד הנכון הוא הגרסה שהתיאור הוצג ממנה עד עכשיו.**

    ``None`` מהכלל פירושו "אל תכתוב את השדה", ולכן אין כאן ענף ``else``
    שכותב ``None``: מסמך בלי השדה הוא מה שמסלולי הקריאה מתרגמים לגיל
    ``null``.
    """
    previous: Any = None
    for candidate in previous_docs:
        if isinstance(candidate, dict):
            previous = candidate
            break
    stamp = description_stamp_for_new_version(
        previous, doc.get("description"), doc.get("version")
    )
    if stamp is not None:
        doc[DESCRIPTION_SET_AT_VERSION_FIELD] = stamp


DEFAULT_LANGUAGE_CHOICES = [
    "python",
    "javascript",
    "typescript",
    "html",
    "css",
    "sql",
    "json",
    "markdown",
    "xml",
    "shell",
    "bash",
    "go",
    "java",
    "yaml",
    "csharp",
]


def _load_supported_languages_from_config() -> List[str]:
    try:
        configured = list((cfg.SUPPORTED_LANGUAGES if cfg else []) or [])
        if configured:
            return configured
    except Exception:
        pass
    return list(DEFAULT_LANGUAGE_CHOICES)


def _build_language_choices(user_langs: Optional[List[str]] = None) -> List[str]:
    """איחוד שפות: נתונים קיימים של המשתמש + ברירת מחדל מהקונפיג."""
    dedup: Dict[str, str] = {}

    def _add_languages(candidates: List[str]) -> None:
        for lang in candidates or []:
            if not lang:
                continue
            lang_str = str(lang).strip()
            if not lang_str:
                continue
            if lang_str.lower() == "text":
                continue
            key = lang_str.lower()
            dedup.setdefault(key, lang_str)

    _add_languages(user_langs or [])
    _add_languages(_load_supported_languages_from_config())

    return [dedup[key] for key in sorted(dedup.keys())]


def _cfg_or_env(attr: str, default: Any = None, *, env_name: str | None = None) -> Any:
    """משיג ערך מהקונפיג או מהסביבה, כולל תמיכה ב-Stubs פשוטים בטסטים."""
    env_key = env_name or attr
    value = None
    if cfg is not None:
        value = getattr(cfg, attr, None)
    if value in (None, '') and env_key:
        env_val = os.getenv(env_key)
        if env_val not in (None, ''):
            value = env_val
    if value in (None, ''):
        value = default
    return value

# Search engine & types
# מחוץ ל-``try``: מודול בלי תלויות, כדי ש-``api_search_global`` יכיר את השגיאה גם כשהמנוע לא נטען.
from search_errors import SearchUnavailableError

try:
    from search_engine import (
        search_engine,
        SearchType,
        SearchFilter,
        SortOrder,
        semantic_search,
        locate_match,
    )
    from services.search_excerpt import ExcerptBudget
except Exception:
    # בלי המנוע, החיפוש הגלובלי עונה שהוא לא זמין (``api_search_global``), ולא מחליף אותו בחיפוש
    # אחר. השורה הזו היא המקום היחיד שאומר למה.
    logging.getLogger(__name__).exception("search engine failed to import; global search is unavailable")
    search_engine = None
    class _Missing:
        pass
    SearchType = _Missing
    SearchFilter = _Missing
    SortOrder = _Missing
    semantic_search = None
    locate_match = None
    ExcerptBudget = None

# Structured logging (optional and safe-noop fallbacks)
try:
    from observability import (
        emit_event,
        bind_request_id,
        generate_request_id,
        bind_user_context,
        bind_command,
        get_observability_context,
    )
except Exception:  # pragma: no cover
    def emit_event(event: str, severity: str = "info", **fields):
        return None
    def bind_request_id(request_id: str) -> None:
        return None
    def generate_request_id() -> str:
        try:
            return str(int(time.time() * 1000))[-8:]
        except Exception:
            return ""
    def bind_user_context(*_a, **_k):
        return None
    def bind_command(_identifier: str | None = None) -> None:
        return None
    def get_observability_context() -> Dict[str, Any]:
        return {}

# Alertmanager forwarding (optional)
try:
    from alert_forwarder import forward_alerts as _forward_alerts
except Exception:  # pragma: no cover
    def _forward_alerts(_alerts):
        return None

# Optional monitoring & resilience
try:
    from prometheus_client import Counter, Histogram, Gauge, generate_latest, REGISTRY
except Exception:
    Counter = Histogram = Gauge = generate_latest = REGISTRY = None
try:
    from tenacity import retry, stop_after_attempt, wait_exponential
except Exception:
    retry = stop_after_attempt = wait_exponential = None
try:
    import sentry_sdk
    from sentry_sdk.integrations.flask import FlaskIntegration
    _SENTRY_AVAILABLE = True
except Exception:
    _SENTRY_AVAILABLE = False
# Cache (Redis) – שימוש במנהל הקאש המרכזי של הפרויקט
try:
    from cache_manager import cache  # noqa: E402
except Exception:
    from typing import Any, Optional, Dict, Union
    class _NoCache:
        is_enabled: bool = False
        def get(self, key: str) -> None:  # pragma: no cover - fallback only
            return None
        def set(self, key: str, value: Any, expire_seconds: int = 60) -> bool:  # pragma: no cover - fallback only
            return False
        def set_dynamic(self, key: str, value: Any, content_type: str, context: Optional[Dict[str, Any]] = None) -> bool:  # pragma: no cover - fallback only
            return False
        def delete(self, key: str) -> bool:  # pragma: no cover - fallback only
            return False
        def delete_pattern(self, pattern: str) -> int:  # pragma: no cover - fallback only
            return 0
        def invalidate_user_cache(self, user_id: int) -> int:  # pragma: no cover - fallback only
            return 0
        def clear_all(self) -> int:  # pragma: no cover - fallback only
            return 0
        def invalidate_file_related(self, file_id: str, user_id: Optional[Union[int, str]] = None) -> int:  # pragma: no cover - fallback only
            return 0
        def clear_stale(self, max_scan: int = 1000, ttl_seconds_threshold: int = 60) -> int:  # pragma: no cover - fallback only
            return 0
        def get_stats(self) -> Dict[str, Any]:  # pragma: no cover - fallback only
            return {"enabled": False}
    cache = _NoCache()

# יצירת האפליקציה
app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY', 'dev-secret-key-change-in-production')
app.permanent_session_lifetime = timedelta(days=30)  # סשן נשמר ל-30 יום
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 31536000  # שנה לסטטיקה
# הקובץ להורדה (``static/downloads/``) מוגש כ-``text/markdown``. Flask לוקח את הסוג של קובץ סטטי מ-``mimetypes`` (``send_file``, נקרא ב-Werkzeug 3.1.9), וב-Python 3.11 הסיומת ``.md`` לא נמצאת בטבלה המובנית שלו: בלי השורה הזו הסוג תלוי בקובץ ``mime.types`` של השרת, וכשאין כזה הוא ``application/octet-stream``.
mimetypes.add_type('text/markdown', '.md')
app.config['COMPRESS_ALGORITHM'] = ['br', 'gzip']
app.config['COMPRESS_LEVEL'] = 6
app.config['COMPRESS_BR_LEVEL'] = 5
Compress(app)


# ראשון מבין ה-``before_request``, ולכן רשום כאן, מיד אחרי יצירת האפליקציה: בקשה שמופנית לא מגיעה להתחברות
# האוטומטית מ-``remember_me`` (שאילתה למסד), למגבלת הקצב או ל-handler — למשל ``GET`` של פעולת אדמין לא רץ בכתובת
# הישנה. Flask מריץ את ה-``before_request`` של האפליקציה לפי סדר הרישום, ותשובה שאחד מהם מחזיר עוצרת את השאר
# (``Flask.preprocess_request``). ``tests/test_legacy_host_redirect.py`` בודק שהוא ראשון.
@app.before_request
def _redirect_legacy_host():
    """מפנה דף שנפתח בכתובת ישנה של ה-WebApp לאותו נתיב ב-``WEBAPP_URL``. מה מופנה ומה לא — ב-``webapp/legacy_host_redirect.py``."""
    decision = legacy_redirect_for(request)
    if decision is None:
        return None
    location, status_code = decision
    return redirect(location, code=status_code)


@app.get("/favicon.ico")
def favicon():
    """favicon ברירת מחדל (לכל האתר). דפים ספציפיים יכולים להגדיר icon אחר ב-HTML."""
    return send_from_directory(app.static_folder, "favicon.ico", mimetype="image/x-icon", max_age=31536000)


@app.get("/google7bb000f75b7bf329.html")
def google_site_verification():
    """קובץ אימות הבעלות על האתר ב-Google Search Console (שיטת "HTML file upload") — ציבורי, בלי התחברות.

    גוגל מוריד את הקובץ בלי סשן ובלי לעקוב אחרי הפניות, ודורש שהתוכן לא ישתנה. הוא גם חוזר לבדוק מדי פעם, ומחיקה של הנתיב מבטלת את האימות. מקור: https://support.google.com/webmasters/answer/9008080 (נקרא באוקטובר 2026). הנתיב והתוכן מוצמדים ב-``tests/test_google_site_verification.py``.
    """
    return Response("google-site-verification: google7bb000f75b7bf329.html", mimetype="text/html")


# OpenTelemetry (best-effort, fail-open)
try:
    from observability_otel import setup_telemetry as _setup_otel  # type: ignore

    _setup_otel(
        service_name=str(os.getenv("OTEL_SERVICE_NAME") or "codebot-webapp"),
        service_version=os.getenv("SERVICE_VERSION") or os.getenv("RENDER_GIT_COMMIT") or None,
        environment=os.getenv("ENVIRONMENT") or os.getenv("ENV") or None,
        flask_app=app,
    )
except Exception:
    pass
# לוגר מודולרי לשימוש פנימי
logger = logging.getLogger(__name__)

# Jobs Monitor: רישום Jobs מוכרים ל-UI/API (fail-open)
try:
    from services.register_jobs import register_all_jobs  # noqa: E402

    register_all_jobs()
except Exception:
    pass

# --- Embedding model health-check (best-effort, background) ---
# כדי לא להיתקע על מודל שירד מהמדף (404), נריץ בדיקה קצרה ונאפשר שדרוג אוטומטי + סימון reindex.
_EMBEDDING_HEALTH_THREAD: Optional[threading.Thread] = None
_EMBEDDING_HEALTH_LOCK = threading.Lock()


def _maybe_start_embedding_health_check() -> None:
    """מרים את הבדיקה ב-thread, כשהחיפוש הסמנטי פעיל ויש ``GEMINI_API_KEY``.

    נקרא רק מתהליך השרת של הוובאפ — הבלוק שאחרי ``_is_webapp_runtime``, ולא בכל ייבוא של הקובץ.
    """
    global _EMBEDDING_HEALTH_THREAD
    enabled = True
    if cfg is not None:
        enabled = bool(getattr(cfg, "SEMANTIC_SEARCH_ENABLED", True))
    if not enabled:
        return
    if not str(os.getenv("GEMINI_API_KEY", "") or "").strip():
        return

    with _EMBEDDING_HEALTH_LOCK:
        if _EMBEDDING_HEALTH_THREAD is not None and _EMBEDDING_HEALTH_THREAD.is_alive():
            return

        def _runner():
            try:
                from services.semantic_embedding_health import (
                    sync_probe_and_upgrade,
                )

                sync_probe_and_upgrade()
            except Exception:
                # גבול ה-thread: חריגה כאן הייתה מסתיימת בשקט עם ה-thread. נרשמת עם traceback.
                logger.warning("Embedding health-check thread failed", exc_info=True)

        t = threading.Thread(target=_runner, daemon=True, name="embedding-healthcheck")
        _EMBEDDING_HEALTH_THREAD = t
        t.start()

# --- Background warmup: heavy observability reports (fire & forget) ---
_OBS_WARMUP_THREAD: Optional[threading.Thread] = None
_OBS_WARMUP_LOCK = threading.Lock()
_OBS_WARMUP_STOP_EVENT = threading.Event()


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return float(default)
    try:
        return float(str(raw).strip())
    except Exception:
        return float(default)


def _parse_timerange_seconds(raw: str | None, default_seconds: int) -> int:
    """Parse '24h'/'7d'/'30d' style duration to seconds (best-effort)."""
    if not raw:
        return int(default_seconds)
    text = str(raw).strip().lower()
    if not text:
        return int(default_seconds)
    try:
        if text.endswith("ms"):
            value = float(text[:-2])
            seconds = max(0.001, value / 1000.0)
        elif text.endswith("s"):
            seconds = float(text[:-1])
        elif text.endswith("m"):
            seconds = float(text[:-1]) * 60.0
        elif text.endswith("h"):
            seconds = float(text[:-1]) * 3600.0
        elif text.endswith("d"):
            seconds = float(text[:-1]) * 86400.0
        else:
            seconds = float(text)
    except Exception:
        return int(default_seconds)
    return max(1, int(seconds))


def _observability_warmup_ranges() -> List[str]:
    raw = os.getenv("OBSERVABILITY_WARMUP_RANGES", "24h,7d,30d")
    parts = [p.strip() for p in str(raw or "").split(",")]
    ranges = [p for p in parts if p]
    return ranges or ["24h", "7d", "30d"]


def _should_autostart_observability_warmup() -> bool:
    # Feature flag
    if not _env_bool("OBSERVABILITY_WARMUP_ENABLED", True):
        return False

    # Avoid noisy side-effects in unit tests unless explicitly forced
    if os.getenv("PYTEST_CURRENT_TEST") and not _env_bool("OBSERVABILITY_WARMUP_AUTOSTART", False):
        return False

    # Flask dev reloader imports modules twice; start only in the "real" (child) process.
    #
    # Werkzeug sets WERKZEUG_RUN_MAIN="true" only in the child process that serves requests.
    # The parent reloader process typically has it *unset* (None), which looks identical to many
    # production setups (gunicorn/uwsgi) where it's also unset.
    #
    # לכן אנחנו מזהים "סביבת reloader" לפי דגלים של flask-run/debug, ורק אז דורשים WERKZEUG_RUN_MAIN="true".
    wrm = os.getenv("WERKZEUG_RUN_MAIN")
    if wrm not in (None, ""):
        # When explicitly present, only allow the child ("true"/"1").
        if str(wrm).strip().lower() not in {"true", "1"}:
            return False
    else:
        # If it is unset, allow in production, but block in the reloader parent process.
        flask_run_from_cli = str(os.getenv("FLASK_RUN_FROM_CLI") or "").strip().lower() in {"true", "1"}
        flask_debug = str(os.getenv("FLASK_DEBUG") or "").strip().lower() in {"true", "1"}
        flask_env = str(os.getenv("FLASK_ENV") or "").strip().lower()
        likely_reloader_parent = flask_run_from_cli or flask_debug or (flask_env == "development")
        if likely_reloader_parent:
            return False

    return True


def _run_observability_warmup(stop_event: threading.Event) -> None:
    """Warm up the heavy observability aggregations cache and DB RAM."""
    delay_seconds = max(0.0, _env_float("OBSERVABILITY_WARMUP_DELAY_SECONDS", 5.0))
    budget_seconds = max(0.0, _env_float("OBSERVABILITY_WARMUP_BUDGET_SECONDS", 20.0))
    slow_endpoints_limit = max(1, min(20, int(_env_float("OBSERVABILITY_WARMUP_SLOW_LIMIT", 5.0))))

    # Delay: allow the server to start accepting requests first.
    if delay_seconds > 0:
        stop_event.wait(delay_seconds)
    if stop_event.is_set():
        return

    logger.info("🔥 Starting Background Cache Warmup...")

    t0 = _time.monotonic()
    try:
        for range_val in _observability_warmup_ranges():
            if budget_seconds and (_time.monotonic() - t0) > budget_seconds:
                logger.info("⏱️ Warmup budget exceeded; stopping early")
                break
            if stop_event.is_set():
                break

            logger.info("⏳ Warming up report: %s...", range_val)
            now = datetime.now(timezone.utc)
            seconds = _parse_timerange_seconds(range_val, default_seconds=24 * 3600)
            start_dt = now - timedelta(seconds=seconds)

            # Direct service call (no HTTP) to populate internal cache and DB RAM.
            observability_service.fetch_aggregations(
                start_dt=start_dt,
                end_dt=now,
                slow_endpoints_limit=slow_endpoints_limit,
            )

        logger.info("✅ Background Cache Warmup Completed!")
    except Exception as e:
        # Fail-open: warmup is best-effort and should never crash the process.
        logger.warning("⚠️ Warmup failed (non-critical): %s", e, exc_info=True)


def start_background_observability_warmup() -> None:
    """Start warmup thread once (non-blocking)."""
    global _OBS_WARMUP_THREAD
    if not _should_autostart_observability_warmup():
        return
    try:
        with _OBS_WARMUP_LOCK:
            if _OBS_WARMUP_THREAD is not None and _OBS_WARMUP_THREAD.is_alive():
                return
            _OBS_WARMUP_STOP_EVENT.clear()
            _OBS_WARMUP_THREAD = threading.Thread(
                target=_run_observability_warmup,
                args=(_OBS_WARMUP_STOP_EVENT,),
                name="observability_warmup",
                daemon=True,
            )
            _OBS_WARMUP_THREAD.start()
    except Exception:
        # Fail-open: never block startup due to warmup scheduling.
        return


def _stop_background_observability_warmup() -> None:
    try:
        _OBS_WARMUP_STOP_EVENT.set()
    except Exception:
        return


atexit.register(_stop_background_observability_warmup)
# זמני (חירום): ביטול Warmup בזמן startup כדי לשחרר עומס DB.
# כדי להפעיל מחדש בלי שינוי קוד: DISABLE_STARTUP_WARMUP=false
if str(os.getenv("DISABLE_STARTUP_WARMUP", "true")).lower() not in {"1", "true", "yes", "on"}:
    start_background_observability_warmup()


# --- Backup restore jobs TTL index ---
try:
    from webapp.backup_api import _ensure_restore_indexes  # noqa: E402
    _ensure_restore_indexes()
except Exception:
    pass

# --- תהליכוני רקע: רק בתהליך השרת של הוובאפ ---
# חשוב: מתזמן הגיבויים ושולח הפושים חייבים לרוץ רק בתוך תהליך ה-webapp עצמו
# (gunicorn/flask), ולא כש-module זה מיובא מתהליך אחר — הבוט ב-main.py שעושה
# `from webapp.app import get_db`, סקריפטים, ותהליכי הטסטים. אחרת קם עותק נוסף
# בשירות שאין לו את המשאבים: למתזמן חסר ה-persistent disk (PermissionError על
# /var/data), ולשולח חסרים מפתחות ה-VAPID.

#: שמות ה-console script של שרתי WSGI/ASGI שטוענים את ``webapp.app:app``, כפי שהם רשומים
#: ב-``entry_points.txt`` של כל חבילה (gunicorn 23.0.0, uvicorn 0.38.0, flask 3.1.2,
#: hypercorn 0.18.0, waitress 3.0.2). ``scripts/start_webapp.sh`` מריץ את gunicorn.
_WEBAPP_SERVER_SCRIPTS = frozenset({"gunicorn", "uvicorn", "hypercorn", "waitress-serve", "flask"})
#: אותם שרתים כשהם מורצים ב-``python -m <חבילה>``: אז ``sys.argv[0]`` הוא הנתיב המלא
#: ל-``<חבילה>/__main__.py``, ולכל החמש יש קובץ כזה.
_WEBAPP_SERVER_PACKAGES = frozenset({"gunicorn", "uvicorn", "hypercorn", "waitress", "flask"})


def _is_webapp_runtime() -> bool:
    """האם התהליך הזה הוא שרת הוובאפ — לפי ``sys.argv[0]`` בלבד.

    **ההשוואה היא לשם קובץ ההרצה, לא לתווים בנתיב.** עד התיקון הזה נבדק אם
    אחת המילים "gunicorn", "flask" וכו' מופיעה **איפשהו** ב-``sys.argv[0]``,
    כך שסקריפט כמו ``/srv/flask-migrations/reindex.py`` היה נחשב לשרת ומרים את
    מתזמן הגיבויים ואת שולח הפושים. עכשיו נבדק רק שם הקובץ עצמו מול
    ``_WEBAPP_SERVER_SCRIPTS``, או — כשהוא ``__main__.py`` של ``python -m`` —
    שם החבילה שהוא יושב בה, מול ``_WEBAPP_SERVER_PACKAGES``.

    בכוונה בלי דגלי override: כל צרכן מחליט בעצמו אם לאפשר עקיפה, ובשם
    משלו. ``FORCE_BACKUP_SCHEDULER`` היה כאן, וכך היה מפעיל בשקט גם את שולח
    הפושים, בעוד שהתיעוד שלו מבטיח רק את מתזמן הגיבויים.
    """
    entry = (sys.argv[0] or "") if sys.argv else ""
    if not entry:
        return False
    # הרצה ישירה של הקובץ הזה (python app.py / python webapp/app.py / נתיב מלא)
    try:
        if os.path.realpath(entry) == os.path.realpath(__file__):
            return True
    except Exception:
        pass
    # שרת WSGI/ASGI שטוען את webapp.app:app
    entry_path = entry.lower().replace("\\", "/")
    name = os.path.basename(entry_path)
    if name == "__main__.py":
        return os.path.basename(os.path.dirname(entry_path)) in _WEBAPP_SERVER_PACKAGES
    return name in _WEBAPP_SERVER_SCRIPTS

# כתובת הוובאפ: INFO כשהיא תקינה, ERROR כשהיא חסרה או פגומה — רק בשרת הוובאפ, כי גם הבוט מייבא את
# ``webapp.app`` (חימום הקאש), והוא כותב את השורה שלו בעצמו (``main()``). מוצג גם ב-``/health``.
if _is_webapp_runtime():
    log_webapp_url_status(logger, service="webapp")
    log_legacy_redirect_status(logger)

try:
    if str(os.getenv("DISABLE_BACKUP_SCHEDULER", "")).lower() not in {"1", "true", "yes"}:
        # FORCE_BACKUP_SCHEDULER: override מפורש לסביבות לא סטנדרטיות, שבהן הזיהוי נכשל
        _force_backup = str(os.getenv("FORCE_BACKUP_SCHEDULER", "")).lower() in {"1", "true", "yes"}
        if _force_backup or _is_webapp_runtime():
            from webapp.backup_scheduler import start_backup_scheduler  # noqa: E402
            start_backup_scheduler()
        else:
            logger.info(
                "Skipping backup scheduler: webapp.app imported from non-webapp process (argv0=%s)",
                (sys.argv[0] if sys.argv else "<empty>"),
            )
except Exception:
    pass

# החוטים של הריפואים (``start_webapp_repo_threads`` ב-``services/repo_sync_service.py``): מילוי ה-mirrors החסרים
# בדיסק, ואחריו ה-worker של הסנכרון, שמחכה למילוי לפני שהוא תופס ג'ובים. רק בשרת הוובאפ, שהדיסק שלו. ה-worker עולה
# כאן ולא רק כשמגיע webhook, כדי שג'ובים ממתינים ייתפסו גם בשירות שה-webhooks לא מגיעים אליו. כשל לא מפיל את
# העלייה, אבל נרשם — בלעדיו ריפו שחסר בדיסק נשאר חסר בלי שום סימן.
if _is_webapp_runtime():
    try:
        from services.repo_sync_service import start_webapp_repo_threads  # noqa: E402

        start_webapp_repo_threads()
    except Exception:
        logger.warning("Failed to start the repo mirror fill and the sync worker", exc_info=True)

# בדיקת מודל ה-embedding מול Gemini (``_maybe_start_embedding_health_check``) — רק בשרת הוובאפ. עד נובמבר 2026 היא
# קמה בכל ייבוא של הקובץ: בבוט, שמריץ בעלייה בדיקה משלו (``maybe_upgrade_embedding_model_on_startup`` ב-``main.py``);
# בסקריפטים שמייבאים מכאן רק את ``get_db``; ובתהליך הטסטים — עם בקשה אמיתית ל-Gemini כשהמפתח מוגדר בסביבה. כשהמודל
# מחזיר 404 הבדיקה גם משדרגת מודל ומסמנת את כל הקבצים לאינדוקס מחדש, כך שזו לא רק בקשת רשת מיותרת.
if _is_webapp_runtime():
    try:
        _maybe_start_embedding_health_check()
    except Exception:
        logger.warning("Failed to start the embedding health-check", exc_info=True)
else:
    logger.info(
        "Skipping embedding health-check: webapp.app imported from non-webapp process (argv0=%s)",
        (sys.argv[0] if sys.argv else "<empty>"),
    )


# --- Observability: Alert Tags indexes warmup (best-effort) ---
def start_background_alert_tags_indexes() -> None:
    """מנסה להבטיח אינדקסים ל-alert_tags ברקע (לא חוסם את השרת)."""
    # אל תרוץ ב-CI/Docs (לפי אותו כלל גלובלי)
    if str(os.getenv("DISABLE_DB", "")).lower() in {"1", "true", "yes"}:
        return
    if str(os.getenv("SPHINX_MOCK_IMPORTS", "")).lower() in {"1", "true", "yes"}:
        return
    try:
        from monitoring import alert_tags_storage  # type: ignore
    except Exception:
        return
    try:
        t = threading.Thread(target=alert_tags_storage.ensure_indexes, daemon=True, name="alert_tags_indexes")
        t.start()
    except Exception:
        return


start_background_alert_tags_indexes()

# --- Startup metrics instrumentation (נרשם רק בזמן עלייה) ---
_STARTUP_METRICS_MS: Dict[str, float] = {}
_STARTUP_METRICS_LOCK = threading.Lock()
_STARTUP_METRICS_LOGGED = False


def _record_startup_metric(name: str, duration_seconds: float | None, *, accumulate: bool = False) -> None:
    """שומר מדידה (במילי-שניות) עבור שלב העלייה – ללא תקורה בזמן ריצה."""
    if duration_seconds is None:
        return
    try:
        duration_ms = max(0.0, float(duration_seconds) * 1000.0)
    except Exception:
        return
    updated_value: float | None = None
    try:
        with _STARTUP_METRICS_LOCK:
            if accumulate:
                updated_value = duration_ms + _STARTUP_METRICS_MS.get(name, 0.0)
                _STARTUP_METRICS_MS[name] = updated_value
            else:
                existing = _STARTUP_METRICS_MS.get(name)
                if existing is None or duration_ms > existing:
                    _STARTUP_METRICS_MS[name] = duration_ms
                    updated_value = duration_ms
                else:
                    updated_value = existing
    except Exception:
        return
    try:
        record_startup_stage_metric(name, updated_value)
    except Exception:
        pass


def _emit_startup_metrics_log(total_ms: float | None = None) -> None:
    """מדפיס לוג מובנה בסיום העלייה בפורמט שניתן לניתוח."""
    global _STARTUP_METRICS_LOGGED
    with _STARTUP_METRICS_LOCK:
        if _STARTUP_METRICS_LOGGED:
            return
        _STARTUP_METRICS_LOGGED = True
        metrics_snapshot = dict(_STARTUP_METRICS_MS)
    try:
        templates_ms = metrics_snapshot.get('templates')
        mongo_ms = metrics_snapshot.get('mongo') or metrics_snapshot.get('mongo_ping')
        indexes_ms = (
            metrics_snapshot.get('indexes_recent', 0.0) +
            metrics_snapshot.get('indexes_code', 0.0) +
            metrics_snapshot.get('indexes_announcements', 0.0)
        )
        ordered_parts: list[str] = []
        for label, value in (
            ('mongo', mongo_ms),
            ('templates', templates_ms),
            ('indexes', indexes_ms),
        ):
            if value and value > 0.0:
                ordered_parts.append(f"{label}={int(round(value))}ms")
        if total_ms is None:
            try:
                total_ms = max(0.0, (_time.perf_counter() - get_boot_monotonic()) * 1000.0)
            except Exception:
                total_ms = 0.0
        ordered_parts.append(f"total={int(round(total_ms or 0.0))}ms")
        try:
            record_startup_total_metric(total_ms)
        except Exception:
            pass
        logger.info("[startup-metrics] %s", " ".join(ordered_parts))
    except Exception:
        pass

# --- Static asset version (for cache-busting of PWA manifest/icons) ---
_MANIFEST_PATH = (Path(__file__).parent / 'static' / 'manifest.json')
_STATIC_VERSION_SOURCE = "init"

def _compute_static_version() -> str:
    """Return a short version string to bust caches for static assets.

    Preference order:
    1) ASSET_VERSION env (exported by start_webapp.sh)
    2) APP_VERSION env (explicit override)
    3) VCS commit env (Render/Heroku/etc.)
    4) SHA1(first 8) of manifest.json contents
    5) Hourly rolling timestamp
    """
    global _STATIC_VERSION_SOURCE
    version_candidates = [
        ("ASSET_VERSION", os.getenv("ASSET_VERSION")),
        ("APP_VERSION", os.getenv("APP_VERSION")),
        ("RENDER_GIT_COMMIT", os.getenv("RENDER_GIT_COMMIT")),
        ("SOURCE_VERSION", os.getenv("SOURCE_VERSION")),
        ("GIT_COMMIT", os.getenv("GIT_COMMIT")),
        ("HEROKU_SLUG_COMMIT", os.getenv("HEROKU_SLUG_COMMIT")),
    ]
    for source_name, value in version_candidates:
        if value:
            _STATIC_VERSION_SOURCE = source_name.lower()
            return str(value)[:8]  # קיצור כדי לשמור על מחרוזת קצרה ויציבה
    try:
        p = _MANIFEST_PATH
        if p.is_file():
            h = hashlib.sha1(p.read_bytes()).hexdigest()  # nosec - not for security
            _STATIC_VERSION_SOURCE = "manifest_sha"
            return h[:8]
    except Exception:
        pass
    try:
        _STATIC_VERSION_SOURCE = "hourly_timestamp"
        return str(int(_time.time() // 3600))
    except Exception:
        _STATIC_VERSION_SOURCE = "default_dev"
        return "dev"

_STATIC_VERSION = _compute_static_version()
try:
    logger.info("[static-version] using=%s source=%s", _STATIC_VERSION, _STATIC_VERSION_SOURCE)
except Exception:
    pass

def _env_int(name: str, default: int) -> int:
    try:
        raw = os.getenv(name)
        if raw is None or raw.strip() == '':
            return default
        value = int(raw)
        if value <= 0:
            return default
        return value
    except Exception:
        return default

MARKDOWN_IMAGE_LIMIT = _env_int('MARKDOWN_IMAGE_LIMIT', 6)
MARKDOWN_IMAGE_MAX_BYTES = _env_int('MARKDOWN_IMAGE_MAX_BYTES', 2 * 1024 * 1024)
ALLOWED_MARKDOWN_IMAGE_TYPES = {'image/png', 'image/jpeg', 'image/webp', 'image/gif'}

# מזהי השיתוף של מדריך המשתמש (``/share/welcome``). פעם מודאל הפתיחה קישר אליהם,
# וקישורים שכבר נשלחו ממשיכים להפנות לכאן. הערכים ההיסטוריים נשמרים כאליאסים מאותה
# סיבה – בפועל נטען את המדריך המעודכן מקובץ USER_GUIDE.md בכל בקשה.
WELCOME_GUIDE_PRIMARY_SHARE_ID = "welcome"
WELCOME_GUIDE_SECONDARY_SHARE_ID = "welcome-quickstart"
WELCOME_GUIDE_SHARE_ALIASES = {
    WELCOME_GUIDE_PRIMARY_SHARE_ID,
    WELCOME_GUIDE_SECONDARY_SHARE_ID,
    "JjvpJFTXZO0oHtoC",
    "sdVOAx6hUGsH4Anr",
}
USER_GUIDE_PATH = Path(__file__).parent / 'USER_GUIDE.md'
WELCOME_GUIDE_FILE_NAME = "CodeKeeper-WebApp-Guide-v2.md"
WELCOME_GUIDE_DESCRIPTION = "מדריך משתמש מעודכן ל-Code Keeper WebApp (גרסה 2.0)"

# Weekly Tip feature flag (env/config override)
def _to_bool(val, default: bool = True) -> bool:
    try:
        if isinstance(val, bool):
            return val
        s = str(val).strip().lower()
        if s in ("0", "false", "no", "off", "none", ""):  # treat empty as false only if explicitly provided
            return False
        if s in ("1", "true", "yes", "on"):  # common truthy strings
            return True
        return default
    except Exception:
        return default

_WEEKLY_TIP_ENABLED_RAW = _cfg_or_env('WEEKLY_TIP_ENABLED', default='true')
WEEKLY_TIP_ENABLED = _to_bool(_WEEKLY_TIP_ENABLED_RAW, default=True)

# Guards for first-request and DB init race conditions
_FIRST_REQUEST_LOCK = threading.Lock()
_FIRST_REQUEST_RECORDED = False


def _build_request_span_attrs() -> Dict[str, str]:
    attrs: Dict[str, str] = {"component": "flask.webapp"}
    try:
        method = getattr(request, "method", "")
        if method:
            attrs["http.method"] = str(method).upper()
    except Exception:
        pass
    try:
        endpoint = getattr(request, "endpoint", "") or ""
        if endpoint:
            attrs["endpoint"] = endpoint
    except Exception:
        pass
    try:
        path = getattr(request, "path", "") or ""
        if path:
            attrs["http.target"] = path
    except Exception:
        pass
    try:
        rid = getattr(request, "_req_id", None)
        if not rid:
            rid = request.headers.get("X-Request-ID")
        if rid:
            attrs["request_id"] = str(rid)
    except Exception:
        pass
    try:
        ctx = get_observability_context() or {}
        if isinstance(ctx, dict):
            if ctx.get("command"):
                attrs["command"] = str(ctx["command"])
            if ctx.get("user_id"):
                attrs["user_id_hash"] = str(ctx["user_id"])
            if ctx.get("chat_id"):
                attrs["chat_id_hash"] = str(ctx["chat_id"])
    except Exception:
        pass
    return {k: v for k, v in attrs.items() if v not in ("", None)}


@app.before_request
def _otel_start_request_span():
    try:
        attrs = _build_request_span_attrs()
        span_cm = start_span("web.request", attrs)
    except Exception:
        setattr(g, "_otel_span_cm", None)
        setattr(g, "_otel_span", None)
        setattr(g, "_otel_response_status", None)
        setattr(g, "_otel_cache_hit", None)
        return
    span = span_cm.__enter__()
    setattr(g, "_otel_span_cm", span_cm)
    setattr(g, "_otel_span", span)
    setattr(g, "_otel_response_status", None)
    setattr(g, "_otel_cache_hit", None)
    if span is not None:
        try:
            set_current_span_attributes({"component": "flask.webapp"})
        except Exception:
            pass
# --- OpenTelemetry (optional, fail-open) ---
try:
    from observability_otel import setup_telemetry as _setup_otel
    _setup_otel(
        service_name="code-keeper-webapp",
        service_version=os.getenv("APP_VERSION", ""),
        environment=os.getenv("ENVIRONMENT", os.getenv("ENV", "production")),
        flask_app=app,
    )
except Exception:
    pass

# Manual tracing decorator (fail-open)
try:
    from observability_instrumentation import traced, start_span, set_current_span_attributes
except Exception:  # pragma: no cover
    def traced(*_a, **_k):
        def _inner(f):
            return f
        return _inner

    class _NoSpan:
        def __enter__(self):  # pragma: no cover
            return None

        def __exit__(self, *_exc):  # pragma: no cover
            return False

    def start_span(*_a, **_k):  # type: ignore
        return _NoSpan()

    def set_current_span_attributes(*_a, **_k):  # type: ignore
        return None
# --- Correlation ID across services (request_id) ---
try:
    from observability import generate_request_id as _gen_rid, bind_request_id as _bind_rid
except Exception:
    def _gen_rid():
        return ""
    def _bind_rid(_rid: str) -> None:
        return None

# --- Lightweight preload of heavy dependencies/templates (non-blocking) ---
def _preload_heavy_assets_async() -> None:
    """Preload non-critical assets to reduce first-hit latency.

    Runs in a background thread to avoid blocking app import.
    """
    try:
        import threading as _thr
        def _job():
            job_started = _time.perf_counter()
            # Preload Pygments lexers/formatters (import and simple use)
            try:
                from pygments.lexers import get_lexer_by_name as _g
                _t0 = _time.perf_counter()
                for _name in ("python", "javascript", "bash", "json"):
                    try:
                        _ = _g(_name)
                    except Exception:
                        pass
                duration = max(0.0, float(_time.perf_counter() - _t0))
                try:
                    record_dependency_init("pygments_lexers", duration)
                except Exception:
                    pass
                try:
                    _record_startup_metric('lexers', duration)
                except Exception:
                    pass
            except Exception:
                pass
            # Warm up Jinja by preloading hot templates (compile without request context)
            try:
                _t1 = _time.perf_counter()
                with app.app_context():
                    # Preload a few hot templates (best-effort)
                    for _tpl in ("files.html", "view_file.html", "dashboard.html", "md_preview.html", "login.html"):
                        try:
                            _ = app.jinja_env.get_template(_tpl)
                        except Exception:
                            pass
                duration = max(0.0, float(_time.perf_counter() - _t1))
                try:
                    record_dependency_init("jinja_precompile", duration)
                except Exception:
                    pass
                try:
                    _record_startup_metric('templates', duration)
                except Exception:
                    pass
            except Exception:
                pass
            # Optionally attempt DB ping + init in background (best-effort)
            try:
                _t0 = _time.perf_counter()
                # Use a short‑lived client to avoid mutating the global shared client
                if MONGODB_URL:
                    _tmp_client = MongoClient(
                        MONGODB_URL,
                        serverSelectionTimeoutMS=2000,
                        tz_aware=True,
                        tzinfo=timezone.utc,
                    )
                    try:
                        # Best‑effort ping; ignore failures silently
                        _ = _tmp_client.admin.command('ping')
                    except Exception:
                        pass
                    finally:
                        try:
                            _tmp_client.close()
                        except Exception:
                            pass
                    try:
                        _ = get_db()
                    except Exception:
                        pass
                duration = max(0.0, float(_time.perf_counter() - _t0))
                try:
                    record_dependency_init("mongodb_ping", duration)
                except Exception:
                    pass
                try:
                    _record_startup_metric('mongo_ping', duration)
                except Exception:
                    pass
            except Exception:
                pass
            # Signal startup completion at the end of preload sequence
            total_ms = max(0.0, float((_time.perf_counter() - job_started) * 1000.0))
            try:
                mark_startup_complete()
            finally:
                try:
                    _emit_startup_metrics_log(total_ms=total_ms)
                except Exception:
                    pass
        _thr.Thread(target=_job, name="preload-assets", daemon=True).start()
    except Exception:
        # Never block on preload failures
        try:
            mark_startup_complete()
        finally:
            try:
                _emit_startup_metrics_log()
            except Exception:
                pass

# --- API blueprints registration ---
try:
    from webapp.bookmarks_api import bookmarks_bp  # noqa: E402
    app.register_blueprint(bookmarks_bp)
except Exception:
    # אם יש כשל בייבוא (למשל בזמן דוקס/CI בלי תלותים), אל תפיל את השרת
    pass

# Personal Backup API (Export/Restore)
try:
    from webapp.backup_api import backup_bp  # noqa: E402
    app.register_blueprint(backup_bp)
except Exception:
    # אל תפיל את השרת אם ה-Blueprint אינו זמין (למשל בסביבת דוקס/CI)
    pass

# Google Drive Auth (OAuth redirect flow)
try:
    from webapp.drive_auth import drive_auth_bp  # noqa: E402
    app.register_blueprint(drive_auth_bp)
except Exception:
    pass

# Drive & Disk Backup API (schedule, trigger, status)
try:
    from webapp.drive_backup_api import drive_backup_bp  # noqa: E402
    app.register_blueprint(drive_backup_bp)
except Exception:
    pass

# GitHub Webhooks (Repo Sync Engine) - לפי המדריך
try:
    from webapp.routes.webhooks import webhooks_bp  # noqa: E402
    app.register_blueprint(webhooks_bp)
except Exception:
    # אל תפיל את השרת אם ה-Blueprint אינו זמין (למשל בסביבת דוקס/CI)
    pass

# Repo Browser UI/API (Repo Sync Engine) - לפי המדריך
try:
    from webapp.routes.repo_browser import repo_bp  # noqa: E402
    app.register_blueprint(repo_bp)
except Exception:
    # אל תפיל את השרת אם ה-Blueprint אינו זמין (למשל בסביבת דוקס/CI)
    pass

# Files API (Layered Architecture Pilot - Issue #2871)
try:
    from webapp.routes.files_routes import files_bp  # noqa: E402
    app.register_blueprint(files_bp)
except Exception:
    # אל תפיל את השרת אם ה-Blueprint אינו זמין (למשל בסביבת דוקס/CI)
    pass

# Auth Routes (Layered Architecture - Issue #2871 Step 3)
try:
    from webapp.routes.auth_routes import auth_bp  # noqa: E402
    app.register_blueprint(auth_bp)
except Exception:
    pass

# Settings Routes (Layered Architecture - Issue #2871 Step 3)
try:
    from webapp.routes.settings_routes import settings_bp  # noqa: E402
    app.register_blueprint(settings_bp)
except Exception:
    pass

# Dashboard Routes (Layered Architecture - Issue #2871 Step 3)
try:
    from webapp.routes.dashboard_routes import dashboard_bp  # noqa: E402
    app.register_blueprint(dashboard_bp)
except Exception:
    pass

# Themes API (Presets/Import/Export) - לפי המדריך
try:
    from webapp.themes_api import themes_bp  # noqa: E402
    app.register_blueprint(themes_bp)
except Exception:
    # אל תפיל את השרת אם ה-Blueprint אינו זמין (למשל בסביבת דוקס/CI)
    pass

# Sticky Notes API (Markdown inline notes)
try:
    from webapp.sticky_notes_api import sticky_notes_bp, kickoff_index_warmup  # noqa: E402
    app.register_blueprint(sticky_notes_bp)
    # זמני (חירום): ביטול Warmup בזמן startup כדי לשחרר עומס DB.
    # כדי להפעיל מחדש בלי שינוי קוד: DISABLE_STARTUP_WARMUP=false
    if str(os.getenv("DISABLE_STARTUP_WARMUP", "true")).lower() not in {"1", "true", "yes", "on"}:
        try:
            kickoff_index_warmup()
        except Exception:
            pass
except Exception:
    # אל תפיל את היישום אם ה-Blueprint אינו זמין (למשל בסביבת דוקס/CI)
    pass

# Note Boards API (לוחות פתקים — פתקים שאינם צמודים לקובץ).
# ראוטי הפתקים של הלוח יושבים ב-sticky_notes_bp שלמעלה; כאן רק הלוחות עצמם.
try:
    from webapp.note_boards_api import note_boards_bp  # noqa: E402
    app.register_blueprint(note_boards_bp)
except Exception as _e:
    # לא מפילים את היישום (סביבות דוקס/CI ללא תלויות), אבל גם לא בולעים
    # בשקט: רישום שנכשל פירושו שהפיצ'ר פשוט לא קיים, וזה חייב להיראות
    # בלוג ברמת error ולא להתגלות כ-404 מסתורי.
    try:
        logger.error("note_boards_api blueprint not registered: %s", _e, exc_info=True)
    except Exception:
        pass

# Note Boards UI (עמודי הלוחות עצמם)
try:
    from webapp.boards_ui import boards_ui  # noqa: E402
    app.register_blueprint(boards_ui)
except Exception as _e:
    try:
        logger.error("boards_ui blueprint not registered: %s", _e, exc_info=True)
    except Exception:
        pass

# עמוד חיפוש הפתקים. התוצאות עצמן מגיעות מ-``sticky_notes_bp``.
try:
    from webapp.routes.notes_search import notes_search_bp  # noqa: E402
    app.register_blueprint(notes_search_bp)
except Exception as _e:
    try:
        logger.error("notes_search blueprint not registered: %s", _e, exc_info=True)
    except Exception:
        pass

# Web Push API (public key + subscribe/unsubscribe)
try:
    from webapp.push_api import push_bp, start_sender_if_enabled  # noqa: E402
    app.register_blueprint(push_bp)
    # הפעלת שולח פושים ברקע — רק בתהליך השרת של הוובאפ, באותו שומר כמו מתזמן
    # הגיבויים (``_is_webapp_runtime``), ורק אם מאופשר בקונפיג. עד כאן הוא קם
    # בכל ייבוא: בבוט (ג'וב חימום הקאש ב-main.py) הוא רץ כל דקה ונכשל על מפתח
    # VAPID חסר (``push_send_missing_vapid_private`` בלוג של שירות הבוט), ובתהליכי
    # הטסטים הוא החזיק את ``_DB_INIT_LOCK`` בזמן חיפוש שרת מונגו — ונתקע לתמיד
    # כשהחיפוש התחיל בתוך ``freeze_time``, ואיתו כל טסט שחיכה לנעילה (CI של
    # #3585). ההחלטה מי שולח: ``docs/deployment/workers.rst``.
    try:
        if _is_webapp_runtime():
            start_sender_if_enabled()
        else:
            logger.info(
                "Skipping push sender: webapp.app imported from non-webapp process (argv0=%s)",
                (sys.argv[0] if sys.argv else "<empty>"),
            )
    except Exception:
        # עליית האפליקציה אינה נופלת על שולח הפושים — אבל הכשל נרשם, כי בלעדיו
        # אין שום סימן לכך שתזכורות הפסיקו להישלח. ``start_sender_if_enabled``
        # מעלה לכאן כשל בהרמת ה-thread, ולא בולע אותו בעצמו.
        logger.warning("Failed to start push sender", exc_info=True)
except Exception:
    # סביבת דוקס/CI ללא תלויות לא צריכה להיכשל על ייבוא זה
    pass

# Code Tools API (format/lint/fix)
try:
    from webapp.code_tools_api import code_tools_bp  # noqa: E402
    app.register_blueprint(code_tools_bp)
except Exception as e:
    try:
        logger.warning(f"Failed to register code_tools_bp: {e}")
    except Exception:
        pass

# JSON Formatter API (format/minify/validate/fix)
try:
    from webapp.json_formatter_api import json_formatter_bp  # noqa: E402
    app.register_blueprint(json_formatter_bp)
except Exception as e:
    try:
        logger.warning(f"Failed to register json_formatter_bp: {e}")
    except Exception:
        pass

# זיהוי הרצה תחת pytest בזמן import (גם בזמן איסוף טסטים)
_IS_PYTEST = bool(os.getenv("PYTEST_CURRENT_TEST")) or ("pytest" in sys.modules) or os.getenv("PYTEST") == "1" or os.getenv("PYTEST_RUNNING") == "1"

# Collections (My Collections) API
try:
    from config import config as _cfg
except Exception:
    _cfg = None

try:
    # קביעת זמינות הפיצ'ר: ברירת מחדל True, אלא אם הקונפיג מכבה במפורש.
    enabled = True if _cfg is None else bool(getattr(_cfg, 'FEATURE_MY_COLLECTIONS', True))
    # ב-PyTest – נכפה enable כדי להבטיח רישום ה-Blueprint גם אם config חסר/מכובה
    if _IS_PYTEST:
        enabled = True

    if enabled:
        from webapp.collections_api import collections_bp  # noqa: E402
        # רישום יחיד וקנוני של ה-API בנתיב /api/collections
        app.register_blueprint(collections_bp, url_prefix="/api/collections")
        try:
            from webapp.workspace_api import workspace_bp  # noqa: E402
            app.register_blueprint(workspace_bp, url_prefix="/api/workspace")
        except Exception as _workspace_err:
            try:
                logger.info("workspace_api blueprint not registered: %s", _workspace_err)
            except Exception:
                pass
        # רישום דפי UI (server-rendered) הטעונים למסלול /collections
        try:
            from webapp.collections_ui import collections_ui  # noqa: E402
            app.register_blueprint(collections_ui)
        except Exception as _e:
            try:
                logger.info("collections_ui blueprint not registered: %s", _e)
            except Exception:
                pass
except Exception as e:
    # בפרודקשן – לא נרשום Blueprint דיאגנוסטי, רק נרשום ללוג
    try:
        logger.error("Failed to register collections blueprint: %s", e, exc_info=True)
    except Exception:
        pass
    if _IS_PYTEST:
        # ב-PyTest – אם הייבוא נכשל, נרשום Blueprint דיאגנוסטי שמחזיר 503 במקום 404
        try:
            from flask import Blueprint  # ייבוא לוקלי כדי לא לזהם טופ-לבל

            diagnostic_bp = Blueprint('collections_diagnostic', __name__)

            # נתיבים לוכדים לכל ה-API תחת /api/collections
            @diagnostic_bp.route('', defaults={'_path': ''}, methods=['GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'OPTIONS'])
            @diagnostic_bp.route('/<path:_path>', methods=['GET', 'POST', 'PUT', 'DELETE', 'PATCH', 'OPTIONS'])
            def _collections_unavailable(_path: str = ""):
                # שימוש ב-jsonify שכבר יובא בטופ-לבל
                return jsonify({
                    'ok': False,
                    'error': 'collections_api_unavailable',
                    'diagnostic': True
                }), 503

            app.register_blueprint(diagnostic_bp, url_prefix="/api/collections")
            try:
                logger.info("Registered diagnostic collections blueprint for pytest")
            except Exception:
                pass
        except Exception:
            # אם גם הרישום הדיאגנוסטי נכשל – נכשיל את הטסט כדי לא להסתיר תקלה אמיתית
            raise

# Community Library API/UI (feature-flagged)
try:
    _enabled_comm = True if _cfg is None else bool(getattr(_cfg, 'COMMUNITY_LIBRARY_ENABLED', True))
    if _IS_PYTEST:
        _enabled_comm = True
    if _enabled_comm:
        try:
            from webapp.community_library_api import community_lib_bp  # type: ignore  # noqa: E402
            app.register_blueprint(community_lib_bp)
        except Exception as _e:
            try:
                logger.info("community_library_api not registered: %s", _e)
            except Exception:
                pass
        try:
            from webapp.community_library_ui import community_library_ui  # type: ignore  # noqa: E402
            app.register_blueprint(community_library_ui)
        except Exception as _e:
            try:
                logger.info("community_library_ui not registered: %s", _e)
            except Exception:
                pass
        # Snippet Library API/UI
        try:
            from webapp.snippet_library_api import snippets_bp  # type: ignore  # noqa: E402
            app.register_blueprint(snippets_bp)
        except Exception as _e:
            try:
                logger.info("snippets_api not registered: %s", _e)
            except Exception:
                pass
        try:
            # UI blueprint may be optional; register if available
            from webapp.snippet_library_ui import snippet_library_ui  # type: ignore  # noqa: E402
            app.register_blueprint(snippet_library_ui)
        except Exception as _e:
            try:
                logger.info("snippet_library_ui not registered: %s", _e)
            except Exception:
                pass
except Exception:
    pass

# Visual Rules API (Visual Rule Engine)
try:
    from webapp.rules_api import rules_bp  # noqa: E402
    app.register_blueprint(rules_bp, url_prefix="/api/rules")
except Exception as _e:
    # אל תפיל את היישום אם ה-Blueprint אינו זמין (למשל בסביבת דוקס/CI)
    try:
        logger.info("rules_api blueprint not registered: %s", _e)
    except Exception:
        pass

# --- Metrics helpers (import guarded to avoid hard deps in docs/CI) ---
try:
    from metrics import (
        record_request_outcome,
        record_http_request,
        record_request_queue_delay,
        get_boot_monotonic,
        mark_startup_complete,
        note_first_request_latency,
        record_dependency_init,
        get_avg_response_time_seconds,
        update_health_gauges,
        record_startup_stage_metric,
        record_startup_total_metric,
        note_request_started,
        note_request_finished,
        note_deployment_started,
        note_deployment_shutdown,
     )
    _METRICS_AVAILABLE = True
except Exception:  # pragma: no cover
    _METRICS_AVAILABLE = False
    def record_request_outcome(status_code: int, duration_seconds: float, **_kwargs) -> None:
        return None
    def record_http_request(method: str, endpoint: str, status_code: int, duration_seconds: float) -> None:
        return None
    def record_request_queue_delay(method: str, endpoint: str | None, delay_seconds: float, **_kwargs) -> None:
        return None
    def get_boot_monotonic() -> float:
        return 0.0
    def mark_startup_complete() -> None:
        return None
    def note_first_request_latency(_d: float | None = None) -> None:
        return None
    def record_dependency_init(_name: str, _dur: float) -> None:
        return None
    def get_avg_response_time_seconds() -> float:
        return 0.0
    def update_health_gauges(**_kwargs) -> None:
        return None
    def record_startup_stage_metric(_stage: str, _duration_ms: float | None) -> None:
        return None
    def record_startup_total_metric(_duration_ms: float | None) -> None:
        return None
    def note_request_started() -> None:
        return None
    def note_request_finished() -> None:
        return None
    def note_deployment_started(_summary: str = "Service starting up") -> None:
        return None
    def note_deployment_shutdown(_summary: str = "Service shutting down") -> None:
        return None

# Trigger preload only after metrics helpers are available
_preload_heavy_assets_async()

try:
    note_deployment_started("webapp service starting up")
except Exception:
    pass

# --- Search: metrics, limiter (lightweight, optional) ---
def _no_op(*args, **kwargs):
    return None

try:
    from flask_limiter import Limiter
    from flask_limiter.util import get_remote_address
    _LIMITER_AVAILABLE = True
except Exception:
    Limiter = None
    # fall back to a simple remote address accessor if limiter not installed
    get_remote_address = lambda: request.remote_addr if request else ""
    _LIMITER_AVAILABLE = False

# Prometheus metrics (idempotent registration)
def _get_existing_metric(name: str):
    try:
        if REGISTRY is not None and hasattr(REGISTRY, '_names_to_collectors'):
            return REGISTRY._names_to_collectors.get(name)
    except Exception:
        return None
    return None
class _MetricNoop:
    def labels(self, *a, **k): return self
    def inc(self, *a, **k): return None
    def observe(self, *a, **k): return None
    def set(self, *a, **k): return None
def _ensure_metric(name: str, create_fn):
    existing = _get_existing_metric(name)
    if existing:
        return existing
    try:
        return create_fn()
    except Exception:
        existing = _get_existing_metric(name)
        if existing:
            return existing
        return _MetricNoop()

if Counter and Histogram and Gauge:
    search_counter = _ensure_metric('search_requests_total', lambda: Counter('search_requests_total', 'Total number of search requests', ['search_type', 'status']))
    search_duration = _ensure_metric('search_duration_seconds', lambda: Histogram('search_duration_seconds', 'Search request duration in seconds'))
    search_results_count = _ensure_metric('search_results_count', lambda: Histogram('search_results_count', 'Number of results returned'))
    search_cache_hits = _ensure_metric('search_cache_hits_total', lambda: Counter('search_cache_hits_total', 'Total number of cache hits'))
    search_cache_misses = _ensure_metric('search_cache_misses_total', lambda: Counter('search_cache_misses_total', 'Total number of cache misses'))
    active_indexes_gauge = _ensure_metric('search_active_indexes', lambda: Gauge('search_active_indexes', 'Number of active search indexes'))
    impersonation_sessions_total = _ensure_metric(
        'admin_impersonation_sessions_total',
        lambda: Counter(
            'admin_impersonation_sessions_total',
            'Total admin impersonation sessions started',
            ['admin_id']
        )
    )
    impersonation_duration_seconds = _ensure_metric(
        'admin_impersonation_duration_seconds',
        lambda: Histogram(
            'admin_impersonation_duration_seconds',
            'Duration of admin impersonation sessions',
            buckets=[60, 300, 600, 1800, 3600]
        )
    )
else:
    search_counter = _MetricNoop()
    search_duration = _MetricNoop()
    search_results_count = _MetricNoop()
    search_cache_hits = _MetricNoop()
    search_cache_misses = _MetricNoop()
    active_indexes_gauge = _MetricNoop()
    impersonation_sessions_total = _MetricNoop()
    impersonation_duration_seconds = _MetricNoop()

# Optional Sentry init (non-fatal if missing)
try:
    if _SENTRY_AVAILABLE and getattr(__import__('config'), 'config').SENTRY_DSN:
        # Install sensitive data redaction on all handlers before Sentry hooks logging
        try:
            from utils import install_sensitive_filter
            install_sensitive_filter()
        except Exception:
            pass
        def _sentry_before_send(event, hint):
            """מה שיוצא ל-Sentry מכל אירוע, של שגיאה ושל דגימת ביצועים: בלי הפרטים של הגולש ובלי סודות.

            פרטי הבקשה יורדים ב-``without_visitor_details``. את הסודות מנקה telegram_api.scrub_sentry_event
            (ניקוי עמוק + fail-closed), אותה נקודה שגם הבוט משתמש בה.
            """
            try:
                from telegram_api import scrub_sentry_event  # type: ignore

                event = scrub_sentry_event(without_visitor_details(event))
            except Exception:
                event = None
            if event is None:
                try:
                    logger.warning("sentry event dropped: token redaction failed", extra={"event": "sentry_redaction_failed"})
                except Exception:  # nosec B110 — הגנה על מסלול הדיווח עצמו; האירוע כבר הופל
                    pass
                return None
            return event

        from observability import sentry_environment

        sentry_sdk.init(
            dsn=getattr(__import__('config'), 'config').SENTRY_DSN,
            integrations=[FlaskIntegration()],
            disabled_integrations=unwanted_integrations(),
            traces_sample_rate=0.05,
            environment=sentry_environment(),
            before_send=_sentry_before_send,
            # ה-spans של transactions נושאים כתובות HTTP מלאות (כולל טוקן ב-URL)
            # ואינם עוברים דרך before_send — מנקים אותם באותו מסלול fail-closed
            before_send_transaction=_sentry_before_send,
            # גוף הבקשה לא יוצא מאף נתיב. ברירת המחדל (``medium``) מצרפת גוף JSON של עד 10KB לכל אירוע, וגם לדגימת
            # הביצועים של בקשה שהצליחה — והמנקה מוחק טוקנים, לא את הטקסט של המשתמש. ``docs/security.rst``.
            max_request_body_size="never",
            # ערכי המשתנים של ה-stack הם גם התוכן של הקבצים של המשתמשים. סוג השגיאה, ההודעה והשורות בקוד נשארים.
            include_local_variables=False,
        )
except Exception:
    # האתר עולה גם בלי Sentry, אבל לא בשקט: כשהשגיאה נבלעה כאן, הוא היה כבוי ואיש לא ידע
    logger.exception("sentry init failed", extra={"event": "sentry_init_failed"})

"""Rate limiting backend setup

Preference order:
1) Redis via REDIS_URL (TLS supported by driver) when available
2) In-memory fallback (per-process; acceptable for local/dev and tests)
3) Disabled if flask_limiter is unavailable
"""
def _client_rate_key():
    """Rate-limit key: prefer user_id; else leftmost X-Forwarded-For; else remote_addr.

    זה מצמצם false-positives בפלטפורמות Proxy (למשל Render/Cloudflare) ומונע הגבלת
    משתמשים שונים תחת אותו IP פנימי.
    """
    try:
        if 'user_id' in session:
            return str(session.get('user_id'))
        # Try the leftmost IP from X-Forwarded-For
        try:
            xff = (request.headers.get('X-Forwarded-For') or '').split(',')
            for raw in xff:
                ip = (raw or '').strip()
                if ip:
                    return ip
        except Exception:
            pass
        return get_remote_address()
    except Exception:
        try:
            return request.remote_addr or ""
        except Exception:
            return ""

_RATE_LIMIT_EXEMPT_USER_IDS = {6865105071}  # החרגה לפיתוח (לא מוגבל בכלל)

def _is_rate_limit_exempt_user() -> bool:
    """האם המשתמש הנוכחי מוחרג מכל ה-rate limits (אדמין או allowlist)."""
    try:
        uid_raw = session.get("user_id")
        uid = int(uid_raw) if uid_raw is not None else None
    except Exception:
        uid = None
    if uid is None:
        return False
    if uid in _RATE_LIMIT_EXEMPT_USER_IDS:
        return True
    try:
        return bool(is_admin(int(uid)))
    except Exception:
        return False

if _LIMITER_AVAILABLE:
    try:
        # Resolve storage URI: prefer Redis when configured
        _storage_uri = "memory://"
        try:
            from config import config as _cfg
        except Exception:
            _cfg = None
        if _cfg is not None and getattr(_cfg, 'REDIS_URL', None):
            _storage_uri = str(getattr(_cfg, 'REDIS_URL'))
        elif os.getenv('REDIS_URL'):
            _storage_uri = os.getenv('REDIS_URL') or "memory://"

        limiter = Limiter(
            app=app,
            key_func=_client_rate_key,
            default_limits=["200 per day", "50 per hour"],
            storage_uri=_storage_uri,
            strategy=(getattr(_cfg, 'RATE_LIMIT_STRATEGY', 'moving-window') if _cfg else 'moving-window'),
            swallow_errors=True,  # don't crash the app if backend unavailable
        )

        # ==========================================================
        # Rate limit exemptions (dev/admin)
        # ==========================================================
        # מטרת ההחרגה: לאפשר פיתוח שוטף בלי להיחסם ע"י Rate Limiting
        # ולהחריג אדמינים מכל Endpoint.
        @limiter.request_filter
        def _rate_limit_exempt_filter() -> bool:
            return _is_rate_limit_exempt_user()
    except Exception:
        limiter = None
else:
    limiter = None

# ה-webhook של GitHub מוחרג מהמגבלה הגורפת (blanket-policy-silent-block §7). המפתח של המגביל הוא
# ה-IP, ו-GitHub שולח מכמה כתובות קבועות: בלי ההחרגה, משלוחים של push ושל סטטוסי פריסה נספרים יחד
# מול "50 per hour" ונחסמים ב-429 — וסנכרון או אינדוקס מתפספסים בלי שום עקבה אצלנו. כל בקשה שם
# נבדקת בחתימה לפני כל עבודה. בבלוק נפרד ולא בתוך ה-``try`` שלמעלה, כדי שכשל כאן לא יאפס את המגביל.
# ה-Blueprint נרשם למעלה בתוך ``try`` משלו; כשהוא לא נרשם, אין מה להחריג.
_github_webhooks_bp = app.blueprints.get("webhooks")
if limiter is not None and _github_webhooks_bp is not None:
    limiter.exempt(_github_webhooks_bp)

# הגדרות
MONGODB_URL = _cfg_or_env('MONGODB_URL')
DATABASE_NAME = _cfg_or_env('DATABASE_NAME', default='code_keeper_bot')
BOT_TOKEN = _cfg_or_env('BOT_TOKEN')


def _webapp_base_url() -> str:
    """כתובת הבסיס המלאה של הוובאפ, בלי לוכסן בסוף — :func:`webapp_url.webapp_base_url_for_request`: ``WEBAPP_URL``, ואם אין כתובת תקינה — הכתובת שהבקשה הגיעה אליה.

    למקום שצריך כתובת מלאה ולא נתיב, בתשובה לאותה בקשה: קישור שיתוף שחוזר ליוצר, ותגיות התצוגה המקדימה בעמוד ציבורי (``og:url``, ``og:image``), שוואטסאפ דורש בהן כתובת מלאה. דורש הקשר בקשה. מודולים של הוובאפ שאינם מייבאים את הקובץ הזה (``drive_auth``, ``collections_api``, ``snippet_library_api``) קוראים ישירות ל-``webapp_base_url_for_request``, כך שהנפילה לכתובת הבקשה נשארת במקום אחד.
    """
    return webapp_base_url_for_request(request)


_DOCS_URL_RAW = _cfg_or_env('DOCUMENTATION_URL', default='https://amirbiron.github.io/CodeBot/')
DOCUMENTATION_URL = (_DOCS_URL_RAW.rstrip('/') + '/') if _DOCS_URL_RAW else 'https://amirbiron.github.io/CodeBot/'

BOT_USERNAME = os.getenv('BOT_USERNAME', 'my_code_keeper_bot')
BOT_USERNAME_CLEAN = (BOT_USERNAME or '').lstrip('@')
_ttl_env = os.getenv('PUBLIC_SHARE_TTL_DAYS', '7')

# --- Cache TTLs (seconds) for heavy endpoints/pages ---
def _int_env(name: str, default: int, lo: int = 30, hi: int = 180) -> int:
    try:
        val = int(os.getenv(name, str(default)))
        return max(lo, min(hi, val))
    except Exception:
        return default

FILES_PAGE_CACHE_TTL = _int_env('FILES_PAGE_CACHE_TTL', 90, lo=30, hi=180)
MD_PREVIEW_CACHE_TTL = _int_env('MD_PREVIEW_CACHE_TTL', 120, lo=60, hi=180)
API_STATS_CACHE_TTL = _int_env('API_STATS_CACHE_TTL', 120, lo=60, hi=180)

# --- External uptime monitoring (Option 2 from issue #730) ---
# Provider options: 'betteruptime' (Better Stack), 'uptimerobot', 'statuscake', 'pingdom'
UPTIME_PROVIDER = (os.getenv('UPTIME_PROVIDER') or '').strip().lower()  # e.g., 'betteruptime'
UPTIME_API_KEY = os.getenv('UPTIME_API_KEY', '')
UPTIME_MONITOR_ID = os.getenv('UPTIME_MONITOR_ID', '')
# Public status page URL (if you have one externally)
UPTIME_STATUS_URL = os.getenv('UPTIME_STATUS_URL', '')
# Optional widget (Better Uptime / Better Stack announcement widget)
UPTIME_WIDGET_SCRIPT_URL = os.getenv('UPTIME_WIDGET_SCRIPT_URL', 'https://uptime.betterstack.com/widgets/announcement.js')
UPTIME_WIDGET_ID = os.getenv('UPTIME_WIDGET_ID', '')  # the widget data-id
# Cache TTL (seconds) for external uptime API calls
try:
    UPTIME_CACHE_TTL_SECONDS = max(30, int(os.getenv('UPTIME_CACHE_TTL_SECONDS', '120')))
except Exception:
    UPTIME_CACHE_TTL_SECONDS = 120
try:
    PUBLIC_SHARE_TTL_DAYS = max(1, int(_ttl_env))
except Exception:
    PUBLIC_SHARE_TTL_DAYS = 7

#: חלון הייצוא המעוצב בעמוד הקובץ (``export_modal.html``) בונה את הקובץ בדפדפן, באותו מנוע כמו התצוגה החיה.
#: ``0`` מחזיר אותו לבנייה בשרת (``/export/styled/<file_id>``), שנשארה כמו שהיא — דרך חזרה בלי דיפלוי של קוד.
#: עובר לתבנית דרך ``inject_globals``.
STYLED_EXPORT_BROWSER_RENDER = _env_bool('STYLED_EXPORT_BROWSER_RENDER', True)


def _hebrew_day_count(days: int) -> str:
    """מספר ימים בעברית תקנית: "יום אחד", "יומיים", "7 ימים".

    משמש את התווית של הקישור הזמני במודאל השיתוף (``public_share_ttl_label``
    ב-``inject_globals``), שנגזרת מ-``PUBLIC_SHARE_TTL_DAYS`` ואינה מוקלדת בתבנית.
    """
    if days == 1:
        return 'יום אחד'
    if days == 2:
        return 'יומיים'
    return f'{days} ימים'

# ימי השהות בסל המחזור — ערך אחד לכל מסלולי המחיקה, בבוט ובווב.
#
# היו כאן שניים: עמוד הקובץ הבטיח 30 יום ומחיקה מרובה נתנה 7, כי כל אחד
# קרא מקור אחר — הקבוע הזה מול ``config.RECYCLE_TTL_DAYS``. אותה פעולה
# בדיוק, שני מספרים. הקריאה עוברת דרך ``config`` ולא דרך ``os.getenv``
# בנפרד, כדי שלא ייווצר שוב מסלול קריאה שני שיכול לסטות.
try:
    RECYCLE_TTL_DAYS = max(1, int(getattr(cfg, 'RECYCLE_TTL_DAYS', 30)))
except Exception:
    RECYCLE_TTL_DAYS = 30

#: התקרה שהראוט מקבל מהלקוח. חייבת להיות לפחות ברירת המחדל, אחרת היא
#: הייתה חותכת אותה בשקט.
RECYCLE_TTL_DAYS_MAX = max(30, RECYCLE_TTL_DAYS)
FILE_HISTORY_MAX_VERSIONS = 25

# הגדרת חיבור קבוע (Remember Me)
try:
    PERSISTENT_LOGIN_DAYS = max(30, int(os.getenv('PERSISTENT_LOGIN_DAYS', '180')))
except Exception:
    PERSISTENT_LOGIN_DAYS = 180
REMEMBER_COOKIE_NAME = 'remember_me'

# --- Admin Impersonation ---
IMPERSONATION_SESSION_KEY = 'admin_impersonation_active'
IMPERSONATION_ORIGINAL_ADMIN_KEY = 'admin_impersonation_original_user_id'

 

# חיבור ל-MongoDB
client = None
db = None

# Cache לנתוני healthz (מדידת אינדקסים) כדי לעמוד בדרישת 300ms
_HEALTHZ_INDEX_CACHE_TTL_SECONDS = 60
_HEALTHZ_INDEX_CACHE: Dict[str, Any] = {'ts': 0.0, 'count': 0}
_HEALTHZ_INDEX_CACHE_LOCK = threading.Lock()
_HEALTHZ_CRITICAL_COLLECTIONS: Tuple[str, ...] = (
    'code_snippets',
    'recent_opens',
    'collections',
    'users',
)


def _sample_critical_index_count(db_ref) -> tuple[int, float]:
    """מודד מספר אינדקסים בסיסי עבור אוספים קריטיים (עם cache קצר)."""
    if db_ref is None:
        return (0, 0.0)
    now_ts = time.time()
    with _HEALTHZ_INDEX_CACHE_LOCK:
        cached_ts = float(_HEALTHZ_INDEX_CACHE.get('ts') or 0.0)
        if (now_ts - cached_ts) < _HEALTHZ_INDEX_CACHE_TTL_SECONDS:
            return (int(_HEALTHZ_INDEX_CACHE.get('count') or 0), 0.0)
    start = _time.perf_counter()
    total_indexes = 0
    for coll_name in _HEALTHZ_CRITICAL_COLLECTIONS:
        try:
            info = db_ref[coll_name].index_information()
            total_indexes += len(info or {})
        except Exception:
            continue
    duration = max(0.0, float(_time.perf_counter() - start))
    with _HEALTHZ_INDEX_CACHE_LOCK:
        _HEALTHZ_INDEX_CACHE['ts'] = now_ts
        _HEALTHZ_INDEX_CACHE['count'] = total_indexes
    return (total_indexes, duration)


#: התכונה על ``g`` שמחזיקה את מסמך המשתמש של הבקשה — ``(user_id, doc)``, ראו ``_request_user_doc``.
_REQUEST_USER_DOC_ATTR = '_request_user_doc'


def _request_user_doc(user_id: Any) -> Optional[Dict[str, Any]]:
    """מסמך המשתמש של הבקשה — נשלף פעם אחת, וכל מי שצריך אותו באותה בקשה קורא מכאן.

    ``inject_globals`` צריך אותו בכל דף, אבל הוא רץ רק בזמן הרינדור, **אחרי** שגוף הראוט כבר
    רץ. ראוט שצריך את אותו מסמך לפני כן — הדשבורד, שקורא ממנו את הדגלים של הצ'קליסט "צעדים
    ראשונים" (``webapp/first_steps.py``) — היה שולף אותו פעם שנייה. כאן השניים חולקים שליפה
    אחת, שנזכרת על ``g`` יחד עם ה-``user_id`` שלה.

    מחזיר את המסמך (מילון ריק כשאין למשתמש מסמך), או ``None`` כשהשליפה לא הצליחה: ``get_db``
    החזיר ``None`` (חלון הצינון שלו), או שהמסד נכשל — כל ``PyMongoError``, ולא רק ניתוק. כל
    הקוראים מתייחסים ל-``None`` כברירות מחדל בטוחות: ``inject_globals`` מרנדר בהעדפות ברירת
    המחדל, הדשבורד בלי כרטיס "צעדים ראשונים", ועמוד ההגדרות בלי הקישור "הצג שוב". לפני שהם
    נוספו, ``inject_globals`` בלע את אותה שגיאה בכל דף, ושליפה צרה יותר כאן הייתה מפילה דווקא את
    שני הדפים האלה — בגלל תוספת. **``None`` אינו "אין העדפות"** — קורא שמחליט לפי דגל, כמו הסתרת
    הצ'קליסט, צריך להבחין בין השניים. גם הכשל נזכר עד סוף הבקשה: ניסיון אחד לבקשה. באג, כלומר
    חריגה שאינה של המסד, לא נתפס כאן ועולה לקורא.

    מחוץ להקשר בקשה אין ``g``, והפונקציה פשוט אינה זוכרת — כמו ``_resolve_files_compact_view``.
    """
    try:
        cached = getattr(g, _REQUEST_USER_DOC_ATTR)
    except (RuntimeError, AttributeError):
        # ``RuntimeError`` — אין הקשר בקשה; ``AttributeError`` — יש, וטרם נשלף.
        cached = None
    if cached is not None and cached[0] == user_id:
        return cached[1]

    doc: Optional[Dict[str, Any]] = None
    try:
        db_ref = get_db()
        if db_ref is not None:
            doc = db_ref.users.find_one({'user_id': user_id}) or {}
    except PyMongoError:
        logger.warning("user document fetch failed", exc_info=True)
        doc = None

    try:
        setattr(g, _REQUEST_USER_DOC_ATTR, (user_id, doc))
    except RuntimeError:
        pass  # מחוץ להקשר בקשה — אין מה לזכור
    return doc


#: ראוטים שמגישים קובץ מ-``static/``: זה של Flask, ו-:func:`favicon`. קובץ שחסר בהם מקבל 404 קצר בטקסט ולא עמוד מעוצב (:func:`not_found`). לפי שם ה-endpoint.
STATIC_FILE_ENDPOINTS = frozenset({'static', 'favicon'})

#: עמודים שנראים אותו דבר לכל מבקר, והקבצים שהם טוענים (:data:`STATIC_FILE_ENDPOINTS`), ולכן הבקשה אליהם לא נוגעת במסד — גם כשהמבקר מחובר, כשיש לו cookie של "זכור אותי", או כשבחר ערכה ציבורית. :func:`inject_globals` נותן לתבנית שלהם רק את ``static_version``, ו-:func:`try_persistent_login` לא משחזר בהם התחברות (היא תשוחזר בעמוד הבא). בלי הקבצים ברשימה, ה-CSS של העמוד היה משחזר את ההתחברות במקומו, ופונה למסד. עמוד שגיאה מעוצב הוא החריג: הוא מקבל את כל המשתנים, גם כשהבקשה שנכשלה היא לאחד מאלה (:func:`_render_error_page`). לפי שם ה-endpoint.
VISITOR_INDEPENDENT_ENDPOINTS = frozenset({'about', 'explore', 'topic_doc'}) | STATIC_FILE_ENDPOINTS

#: המפתח על ``g`` שאומר ל-:func:`inject_globals` שמה שמרונדר עכשיו הוא עמוד שגיאה, ולא העמוד שהתבקש.
_ERROR_PAGE_ATTR = '_rendering_error_page'


def _request_static_version() -> str:
    """ה-``static_version`` של התבניות: של הדיפלוי, ועם ``?nc=1`` / ``?no_cache=1`` — חדש בכל בקשה, לרענון בכוח."""
    try:
        no_cache_param = (request.args.get('no_cache') or request.args.get('nc') or '').strip().lower()
        force_bust = no_cache_param in ('1', 'true', 'yes')
    except Exception:
        force_bust = False

    try:
        return _STATIC_VERSION + ('.' + str(int(_time.time())) if force_bust else '')
    except Exception:
        return _STATIC_VERSION


@app.context_processor
def inject_globals():
    """הזרקת משתנים גלובליים לכל התבניות"""
    if request.endpoint in VISITOR_INDEPENDENT_ENDPOINTS and not g.get(_ERROR_PAGE_ATTR):
        return {'static_version': _request_static_version()}

    user_id = session.get('user_id')
    user_doc: Dict[str, Any] = {}
    db_ref = None
    if user_id:
        try:
            db_ref = get_db()
            user_doc = _request_user_doc(user_id) or {}
        except Exception:
            # fail-soft כמו כל בלוק כאן: דף בלי העדפות המשתמש עדיף על 500.
            logger.warning("inject_globals: user document unavailable", exc_info=True)
            user_doc = {}

    # קביעת גודל גופן מהעדפות משתמש/קוקי
    font_scale = 1.0
    try:
        cookie_val = request.cookies.get('ui_font_scale')
        if cookie_val:
            try:
                v = float(cookie_val)
                if 0.85 <= v <= 1.6:
                    font_scale = v
            except Exception:
                pass
        if user_id and user_doc:
            try:
                v = float(((user_doc.get('ui_prefs') or {}).get('font_scale')) or font_scale)
                if 0.85 <= v <= 1.6:
                    font_scale = v
            except Exception:
                pass
    except Exception:
        pass

    # ערכת נושא
    try:
        from webapp.ui_theme_defaults import get_default_ui_theme_parts

        theme = get_default_ui_theme_parts()[2]
    except Exception:
        theme = "classic"
    theme_scope = _normalize_theme_scope(request.cookies.get('ui_theme_scope'))
    use_cookie_theme = False
    theme_raw = ''
    try:
        theme_raw, theme_scope, use_cookie_theme, _ = _resolve_theme_raw_token(
            user_id,
            user_doc=user_doc,
        )
    except Exception:
        theme_raw = theme

    theme_type, theme_id, theme = _parse_theme_token(theme_raw)

    # Shared Theme — מהעדפת המשתמש, מה-cookie, או מ-``DEFAULT_UI_THEME``.
    # ערכה ציבורית היא מידע ציבורי, ולכן הטעינה שלה אינה תלויה בהתחברות.
    shared_theme = None
    if theme_type == "shared":
        shared_theme = _load_shared_theme_for_request(theme_id, user_id=user_id, db_ref=db_ref)
        if shared_theme is None:
            theme = "classic"
            theme_type = "builtin"

    # ערכת נושא מותאמת (אם קיימת) — מועברת לתבניות כדי לאפשר injection ב-base.html
    # תומך גם במבנה חדש (custom_themes[]) וגם בישן (custom_theme).
    custom_theme = None
    custom_theme_id = ""

    # =====================================================
    # ADMIN IMPERSONATION - חישוב בזמן אמת
    # =====================================================

    # 1. שליפת האמת האבסולוטית (לא תלויה ב-Impersonation)
    actual_is_admin = False
    actual_is_premium = False
    try:
        if user_id:
            actual_is_admin = bool(is_admin(int(user_id)))
            actual_is_premium = bool(is_premium(int(user_id)))
    except Exception:
        pass

    # 2. בדיקת מצב Impersonation עם Fail-Safe
    #    - ?force_admin=1 → עקיפה לשעת חירום
    #    - דגל פעיל + המשתמש אדמין באמת → מצב פעיל
    force_admin_override = request.args.get('force_admin') == '1'
    impersonation_flag = session.get(IMPERSONATION_SESSION_KEY, False)

    if force_admin_override:
        # 🆘 מנגנון מילוט: האדמין הוסיף ?force_admin=1 ל-URL
        user_is_impersonating = False
    else:
        # מצב Impersonation פעיל רק אם:
        # א. הדגל פעיל בסשן
        # ב. המשתמש אכן אדמין (הגנה מפני מניפולציה)
        user_is_impersonating = bool(impersonation_flag and actual_is_admin)

    # 3. חישוב הסטטוס האפקטיבי לתצוגה
    #    - אם מתחזים → לא אדמין, לא פרימיום (רואים כמשתמש רגיל)
    #    - אחרת → הסטטוס האמיתי
    if user_is_impersonating:
        effective_is_admin = False
        effective_is_premium = False
    else:
        effective_is_admin = actual_is_admin
        effective_is_premium = actual_is_premium

    # 4. user_is_admin משמש את ה-UI (מקבל את הערך האפקטיבי)
    user_is_admin = effective_is_admin
    def _normalize_custom_theme_doc(doc: dict, *, force_active: bool = False) -> dict:
        tdoc = dict(doc or {})
        if not isinstance(tdoc.get('variables'), dict):
            tdoc = {**tdoc, 'variables': {}}
        if not isinstance(tdoc.get('syntax_css', ''), str):
            tdoc = {**tdoc, 'syntax_css': ''}
        if not isinstance(tdoc.get('syntax_colors'), dict):
            tdoc = {**tdoc, 'syntax_colors': {}}
        if force_active:
            tdoc = {**tdoc, 'is_active': True}
        return tdoc

    try:
        if user_id and user_doc:
            themes = user_doc.get('custom_themes')
            # בחירה לפי מזהה (כשנבחר custom:<id> במכשיר הנוכחי)
            if theme_type == "custom" and theme_id and isinstance(themes, list):
                for tdoc in themes:
                    if not isinstance(tdoc, dict):
                        continue
                    t_id = str(tdoc.get('id') or '').strip()
                    if t_id and t_id == str(theme_id).strip():
                        custom_theme = _normalize_custom_theme_doc(tdoc, force_active=True)
                        custom_theme_id = t_id
                        break

            # מבנה חדש (מערך) – עדיפות
            if not custom_theme and isinstance(themes, list) and themes:
                for tdoc in themes:
                    if isinstance(tdoc, dict) and tdoc.get('is_active'):
                        custom_theme = _normalize_custom_theme_doc(tdoc)
                        custom_theme_id = str(tdoc.get('id') or '').strip()
                        break

            # Fallback למבנה ישן (אובייקט בודד)
            if not custom_theme:
                ct = user_doc.get('custom_theme')
                if isinstance(ct, dict) and ct:
                    custom_theme = _normalize_custom_theme_doc(ct, force_active=(theme_type == "custom"))
                    ct_id = str(ct.get('id') or '').strip()
                    if ct_id:
                        custom_theme_id = ct_id
    except Exception:
        custom_theme = None
        custom_theme_id = ""

    # Safety: אל תאפשר theme=custom בלי custom_theme פעיל.
    try:
        ct_active = bool(custom_theme and isinstance(custom_theme, dict) and custom_theme.get('is_active'))
    except Exception:
        ct_active = False
    if theme == 'custom' and not ct_active:
        theme = 'classic'
        theme_type = "builtin"

    static_ver = _request_static_version()

    ui_theme_custom_id = custom_theme_id if theme == "custom" else ""

    # גופן הפתקים. ``fail-soft`` כמו שאר ההזרקה כאן: תקלה בהכרעה מחזירה
    # ברירת מחדל ואינה מפילה רינדור של כל עמוד באתר.
    try:
        note_fonts, note_fonts_scope = _resolve_note_fonts(user_id, user_doc)
    except Exception:
        note_fonts, note_fonts_scope = _note_fonts_default(), THEME_SCOPE_GLOBAL

    # גודל הטקסט בפתק. אותה הזרקה fail-soft, ואותו ``user_doc``.
    try:
        note_font_size, note_font_size_scope = _resolve_note_font_size(user_id, user_doc)
    except Exception:
        note_font_size, note_font_size_scope = NOTE_FONT_SIZE_DEFAULT, THEME_SCOPE_GLOBAL

    # התצוגה המצומצמת בעמוד הקבצים. ``user_doc`` כבר נשלף למעלה, ולכן אין
    # כאן קריאה נוספת למסד. fail-soft כמו שכניו: תקלה מחזירה את התצוגה המלאה.
    try:
        files_compact_view = _resolve_files_compact_view(user_id, user_doc)
    except Exception:
        files_compact_view = False

    return {
        'bot_username': BOT_USERNAME_CLEAN,
        'ui_font_scale': font_scale,
        'ui_theme': theme,
        'ui_theme_scope': theme_scope,
        'note_fonts': note_fonts,
        'note_fonts_scope': note_fonts_scope,
        'note_font_size': note_font_size,
        'note_font_size_scope': note_font_size_scope,
        # ברירת המחדל עצמה, ולא ההכרעה של המשתמש: הלוח מכריע בדפדפן, לפי ``localStorage``, ונופל לכאן.
        'note_font_size_default': NOTE_FONT_SIZE_DEFAULT,
        'files_compact_view': files_compact_view,
        'ui_theme_custom_id': ui_theme_custom_id,
        'custom_theme': custom_theme,
        'shared_theme': shared_theme,
        # הרשאות (אפקטיביות - לשימוש ה-UI)
        'user_is_admin': user_is_admin,
        'user_is_premium': effective_is_premium,
        
        # --- Admin Impersonation ---
        'user_is_impersonating': user_is_impersonating,
        'actual_is_admin': actual_is_admin,
        'can_impersonate': actual_is_admin,
        # Feature flags
        'announcement_enabled': WEEKLY_TIP_ENABLED,
        'weekly_tip_enabled': WEEKLY_TIP_ENABLED,
        # גרסה סטטית לצירוף לסטטיקה (cache-busting)
        'static_version': static_ver,
        # קישור לתיעוד (לשימוש בתבניות)
        'documentation_url': DOCUMENTATION_URL,
        # תקרת אורך פתק — מגיעה ל-JS מכאן ולא מוקלדת שם. בלי זה היו שני
        # מספרים שמסונכרנים בתקווה, ופער ביניהם נראה למשתמש כחיתוך בלי הסבר.
        'max_note_chars': MAX_NOTE_CHARS_FOR_TEMPLATES,
        # תקרת תגובה בשרשור על פתק (``note_threads.MAX_COMMENT_CHARS``) — מונה התווים
        # בחלונית קורא אותה מכאן, באותו נימוק כמו ``max_note_chars`` שמעל.
        'max_thread_comment_chars': MAX_THREAD_COMMENT_CHARS_FOR_TEMPLATES,
        # ימי השהות בסל — מאותה סיבה בדיוק: המודאל בעמוד הקובץ הבטיח "30
        # יום" כמספר מוקלד, ולכן שינוי בקונפיג לא היה מגיע אליו.
        'recycle_ttl_days': RECYCLE_TTL_DAYS,
        # תוקף הקישור הזמני במודאל השיתוף, מאותה סיבה: המודאל אמר רק "זמני",
        # ומספר מוקלד לידו היה נשאר מאחור ברגע ש-``PUBLIC_SHARE_TTL_DAYS`` משתנה.
        'public_share_ttl_label': _hebrew_day_count(PUBLIC_SHARE_TTL_DAYS),
        # חלון הייצוא המעוצב: האם הקובץ נבנה בדפדפן, וטקסט ההערה שהשלד מחזיק במקום התוכן (מאותו קבוע שהשלד
        # נבנה ממנו). כאן ולא בכל אחת מקריאות ה-render של עמוד הקובץ, כדי שלא יהיו כמה עותקים שצריך לזכור.
        'styled_export_browser_render': STYLED_EXPORT_BROWSER_RENDER,
        'styled_export_content_marker': EDITOR_EXPORT_CONTENT_MARKER_TEXT,
        # External uptime config for templates (non-sensitive only)
        'uptime_provider': UPTIME_PROVIDER,
        'uptime_status_url': UPTIME_STATUS_URL,
        'uptime_widget_script_url': UPTIME_WIDGET_SCRIPT_URL,
        'uptime_widget_id': UPTIME_WIDGET_ID,
    }

    
# --- Theme helpers (single source of truth) ---
ALLOWED_UI_THEMES = {
    'classic',
    'ocean',
    'high-contrast',
    'dark',
    'dim',
    'rose-pine-dawn',
    'nebula',
    'custom',
}

THEME_SCOPE_GLOBAL = "global"
THEME_SCOPE_DEVICE = "device"
_THEME_SCOPE_VALUES = {THEME_SCOPE_GLOBAL, THEME_SCOPE_DEVICE}
_THEME_ID_SAFE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")

from webapp.ui_theme_defaults import get_default_ui_theme_parts, get_default_ui_theme_raw


def _normalize_theme_scope(value: Optional[str]) -> str:
    v = str(value or "").strip().lower()
    return v if v in _THEME_SCOPE_VALUES else THEME_SCOPE_GLOBAL


def _device_scoped_theme_cookie() -> str:
    """הערכה שנבחרה "רק במכשיר הזה" במכשיר של הבקשה, מנורמלת — או ``''`` כשאין כזו.

    ערכה במצב ``device`` אינה נכתבת למסד: היא ה-cookie ``ui_theme`` לצד ``ui_theme_scope``
    ששווה ל-``THEME_SCOPE_DEVICE``. זה הכלל לשאלה "האם ה-cookie מכריע את הערכה", ומי שצריך
    אותו קורא כאן ולא את שני ה-cookies בעצמו: ``_resolve_theme_raw_token``,
    ``_etag_needs_user_doc``, והדשבורד, שמעביר את התשובה לצעד הערכה של הצ'קליסט "צעדים
    ראשונים" (``webapp/routes/dashboard_routes.py``).
    """
    if _normalize_theme_scope(request.cookies.get('ui_theme_scope')) != THEME_SCOPE_DEVICE:
        return ''
    return (request.cookies.get('ui_theme') or '').strip().lower()


def _stored_theme_pref(user_doc: Any) -> str:
    """הערכה ששמורה במסמך המשתמש (``ui_prefs.theme``), מנורמלת — או ``''`` כשאין.

    זו הבחירה "לכל המכשירים". ``_resolve_theme_raw_token`` קורא כאן, וגם הדשבורד, שמעביר את
    התשובה לצעד הערכה של הצ'קליסט "צעדים ראשונים" — כדי ששניהם יסכימו מה נחשב ערכה שמורה.
    השדות נבדקים בטיפוס שלהם: המסמך מגיע מהמסד, ומסמך שנערך ביד יכול לשאת בהם כל דבר.
    """
    if not isinstance(user_doc, dict):
        return ''
    prefs = user_doc.get('ui_prefs')
    if not isinstance(prefs, dict):
        return ''
    theme = prefs.get('theme')
    return theme.strip().lower() if isinstance(theme, str) else ''


# ─── גופן הפתקים, לפי משטח ──────────────────────────────────────────────
#
# שלושת המשטחים שמארחים פתקים. **הסדר הזה הוא הקידוד ל-cookie**, ולכן
# ``NOTE_FONT_SURFACES`` הוא המקום **היחיד** בקוד שיודע אותו: הקידוד
# והפענוח שניהם נגזרים ממנו, ומשטח רביעי בעתיד **נספח בסוף** ולא נדחף
# באמצע. צימוד משמעות למיקום הוא בדיוק מה שנשך ב-``MD_INLINE_RE``, הרג'קס
# שקרא פעם את המארקדאון בשורה של פתק, שם הוספה באמצע הייתה מזיזה בשקט את
# כל האינדקסים שאחריה.
NOTE_FONT_SURFACES = ("repo", "md", "board")

# ``[01]{3}`` ולא JSON: הכתיבה ל-cookie למטה מאמתת כל ערך מול
# ``re.fullmatch`` כהקשחה מול CodeQL, בדיוק כמו ``font_scale`` ו-``theme``.
# שלושה ביטים הם הערך הצר ביותר שאפשר לאמת ב-regex יחיד.
_NOTE_FONTS_COOKIE_RE = re.compile(r"[01]{%d}" % len(NOTE_FONT_SURFACES))


def _note_fonts_default() -> Dict[str, bool]:
    return {name: False for name in NOTE_FONT_SURFACES}


def _encode_note_fonts(fonts: Optional[Dict[str, Any]]) -> str:
    """dict ← מחרוזת ביטים, לפי ``NOTE_FONT_SURFACES``."""
    src = fonts if isinstance(fonts, dict) else {}
    return "".join("1" if src.get(name) else "0" for name in NOTE_FONT_SURFACES)


def _decode_note_fonts(raw: Optional[str]) -> Optional[Dict[str, bool]]:
    """מחרוזת ביטים ← dict. ``None`` כשהערך אינו תקין — לא זריקה.

    מוחזר ``None`` ולא ברירת מחדל, כדי שהקורא יבחין בין "המכשיר הזה לא
    אמר כלום" לבין "המכשיר הזה אמר: הכל רגיל". ההבחנה הזו היא כל ההבדל
    בהכרעת התחולה: הראשון נופל ל-DB, השני גובר עליו.
    """
    val = str(raw or "").strip()
    if not _NOTE_FONTS_COOKIE_RE.fullmatch(val):
        return None
    return {name: val[i] == "1" for i, name in enumerate(NOTE_FONT_SURFACES)}


def _resolve_note_fonts(
    user_id: Optional[int],
    user_doc: Optional[Dict[str, Any]],
) -> tuple[Dict[str, bool], str]:
    """מחזיר ``(fonts, scope)`` — ערך המכשיר גובר רק במצב ``device``.

    זו אותה הכרעה בדיוק שמבצע ``_resolve_theme_raw_token`` עבור ערכת
    הנושא: cookie של המכשיר גובר **רק** כשה-cookie של התחולה אומר
    ``device``; בכל מקרה אחר ה-DB הוא המקור. במצב ``device`` הערך אינו
    נכתב ל-DB כלל, ולכן טאבלט וטלפון אינם דורסים זה את זה.

    ``_resolve_theme_raw_token`` **לא** עבר לכאן במכוון — זה היה מרחיב
    דיף של פיצ'ר לנגיעה במסלול הערכות. הוא המקור לצורה, לא נצרך ממנה.
    """
    scope = _normalize_theme_scope(request.cookies.get('ui_note_fonts_scope'))
    device_fonts = _decode_note_fonts(request.cookies.get('ui_note_fonts'))

    if scope == THEME_SCOPE_DEVICE and device_fonts is not None:
        return device_fonts, scope

    # שליפה עצלה **רק** כשההכרעה הגיעה לכאן: במצב ``device`` עם ערך תקין
    # אין קריאה למסד כלל. ``_resolve_theme_raw_token`` עושה בדיוק את זה.
    if user_id and user_doc is None:
        try:
            user_doc = get_db().users.find_one(
                {'user_id': int(user_id)}, {'ui_prefs.note_fonts': 1}
            ) or {}
        except Exception:
            user_doc = None

    if user_id and isinstance(user_doc, dict):
        stored = (user_doc.get('ui_prefs') or {}).get('note_fonts')
        if isinstance(stored, dict):
            # ``is True`` ולא ``bool()``: ``bool("false")`` הוא ``True``, וכך
            # מסמך שנערך ביד או שנכתב לפני שהוולידציה נוספה היה מדליק את
            # הגופן דווקא כשהערך אומר את ההפך. הוולידציה ב-``/api/ui_prefs``
            # סוגרת את הדלת קדימה; זה מגן על מה שכבר בפנים.
            return {name: stored.get(name) is True for name in NOTE_FONT_SURFACES}, scope

    return _note_fonts_default(), scope


# ─── גודל הטקסט בפתק, מעמוד ההגדרות ─────────────────────────────────────
#
# **הגדרה אחת לשני משטחים** — דפדפן הריפו וקבצי Markdown — ולא אחת לכל
# אחד. הלוחות **אינם** כאן: להם בורר משלהם במודאל הלוח, שנשמר
# ב-``localStorage`` לכל לוח בנפרד. **אבל ברירת המחדל של שניהם היא אחת** —
# ``NOTE_FONT_SIZE_DEFAULT`` שלמטה — ראו שם.
#
# הערכים הם הטוקנים ש-``STICKY_NOTE_FONT_MENUS.settings`` מציע
# ב-``_note_fonts_head.html``, ומי ששומר על שני המקורות מיושרים הוא
# בדיקה שמשווה ביניהם — בדיוק כמו הבורר שבמודאל הלוח מול המפה.
#
# **``mid`` ו-``lg`` אינם כאן בכוונה.** הם גדלים מהסולם שלפני אוקטובר
# 2026, ויש משתמשים ששמרו אותם — ב-``ui_prefs.note_font_size`` וב-cookie
# ``ui_note_font_size``. כאן הם נדחים כמו כל ערך לא מוכר: ``_decode_note_font_size``
# מחזירה ``None``, ושמירה חדשה שלהם נענית 400. cookie כזה במצב ``device``
# נופל לבחירה המשותפת שבמסד, ושדה כזה במסד — לברירת המחדל. הנימוק
# לשמות החדשים, ולמה אין להחזיר את הישנים, ליד ``STICKY_NOTE_FONT_SIZES``.
NOTE_FONT_SIZE_VALUES = ("normal", "large", "xlarge")

#: הגודל של מי שעוד לא בחר — **בעמוד ההגדרות ובכל לוח**. המקום היחיד שקובע אותו: ``inject_globals``
#: מעביר אותו לתבניות כ-``note_font_size_default``, ו-``_note_fonts_head.html`` מרנדר אותו
#: ל-``window.STICKY_NOTE_FONT_SIZE_DEFAULT``, שממנו הלוח קורא בכל מקום שבו חסרה בחירה.
#:
#: **"גדול מאוד" מנובמבר 2026, לבקשת המשתמש; עד אז "רגיל".** בחירה שנשמרה נשארת: בעמוד ההגדרות כל
#: בחירה נשמרת במסד וב-cookie, גם "רגיל". בלוח, עד אותו שינוי, "רגיל" נשמר כהיעדר מפתח — ולכן לוח
#: שבחרו בו "רגיל" עבר ל"גדול מאוד" כמו לוח שלא בחרו בו כלום. מאז הלוח שומר כל בחירה, כדי ששינוי
#: עתידי כאן לא יגיע לבחירה של אף אחד.
NOTE_FONT_SIZE_DEFAULT = "xlarge"


def _decode_note_font_size(raw: Any) -> Optional[str]:
    """טוקן גודל תקין, או ``None`` כשלא נאמר כלום או שהערך פגום.

    ``None`` ולא ברירת מחדל, מאותה סיבה בדיוק כמו ב-``_decode_note_fonts``:
    "המכשיר הזה לא אמר כלום" נופל ל-DB, ואילו "המכשיר הזה אמר: רגיל" גובר
    עליו. פענוח שמחזיר ברירת מחדל בשני המקרים מוחק את ההבחנה.

    **בדיקת הטיפוס באה ראשונה, ולא כנימוס.** הערך מגיע מ-cookie או מגוף
    JSON — כלומר מחוץ לתהליך — ו-``.strip()`` על מה שאינו מחרוזת זורק.
    """
    if not isinstance(raw, str):
        return None
    val = raw.strip()
    return val if val in NOTE_FONT_SIZE_VALUES else None


def _resolve_note_font_size(
    user_id: Optional[int],
    user_doc: Optional[Dict[str, Any]],
) -> tuple[str, str]:
    """מחזיר ``(size, scope)`` — ערך המכשיר גובר רק במצב ``device``.

    אותה הכרעה בדיוק כמו ``_resolve_note_fonts``, על cookie משלה: המשתמש
    ביקש בורר תחולה **נפרד** לגודל, כדי שיוכל להחזיק גודל אחד בטאבלט
    וכתב יד בכל המכשירים.
    """
    scope = _normalize_theme_scope(request.cookies.get('ui_note_font_size_scope'))
    device_size = _decode_note_font_size(request.cookies.get('ui_note_font_size'))

    if scope == THEME_SCOPE_DEVICE and device_size is not None:
        return device_size, scope

    # שליפה עצלה **רק** כשההכרעה הגיעה לכאן, כמו אצל שכנתה.
    if user_id and user_doc is None:
        try:
            user_doc = get_db().users.find_one(
                {'user_id': int(user_id)}, {'ui_prefs.note_font_size': 1}
            ) or {}
        except Exception:
            user_doc = None

    if user_id and isinstance(user_doc, dict):
        # ``isinstance`` על ``ui_prefs`` ולא ``or {}``: מסמך שנערך ביד יכול
        # להחזיק שם מחרוזת, ול-מחרוזת אין ``.get``.
        prefs = user_doc.get('ui_prefs')
        stored = _decode_note_font_size(
            prefs.get('note_font_size') if isinstance(prefs, dict) else None
        )
        if stored is not None:
            return stored, scope

    return NOTE_FONT_SIZE_DEFAULT, scope


def _note_fonts_etag_key(
    user_id: Optional[int],
    *,
    user_doc: Optional[Dict[str, Any]] = None,
) -> str:
    """מפתח קצר שמייצג את גופן הפתקים הנוכחי, ל-ETag ולמפתח הקאש.

    **למה זה נחוץ:** ``_note_fonts_head.html`` מרנדר את ההעדפה **לתוך
    ה-HTML**. בלי שהיא תיכנס לוולידטור, שינוי ההגדרה אינו משנה את ה-ETag,
    השרת מחזיר 304, והדפדפן מציג את העמוד הישן עם הדגל הישן — בלי קשר
    לשאלה אם קאש ה-Redis דלוק, כי מסלול ה-304 אינו נוגע בו.

    ``theme`` כבר נמצא ב-ETag ובמפתח הקאש מאותה סיבה בדיוק; זה אותו כלל
    שמוחל על הערך השני שמרונדר פר-משתמש.

    **המפתח נושא את שתי ההעדפות של גופן הפתקים** — כתב היד וגודל הטקסט —
    כי שתיהן מרונדרות לתוך אותו ``head``. הגודל שהתווסף מאוחר יותר היה
    נופל בדיוק לאותה מלכודת אילו נשאר בחוץ.
    """
    try:
        fonts, _ = _resolve_note_fonts(user_id, user_doc)
        size, _ = _resolve_note_font_size(user_id, user_doc)
        return "nf:" + _encode_note_fonts(fonts) + ":" + size
    except Exception:
        return "nf:" + _encode_note_fonts(None) + ":" + NOTE_FONT_SIZE_DEFAULT


# ─── ערכת המסמך ─────────────────────────────────────────────────────────
#
# ערכה מותאמת או ציבורית שחלה רק על כרטיס "תצוגת Markdown" ב-``/md/<id>``, בזמן שהממשק סביבו נשאר בערכה
# הפעילה. ההעדפה היא **מצביע** לערכה — ``custom:<id>`` או ``shared:<slug>``, הפורמט של ``ui_prefs.theme`` — ולא
# העתק שלה, ולכן עריכה של הערכה בבונה הערכות מגיעה למסמך מעצמה. התחולה כמו של גודל הטקסט בפתק: במצב ``device``
# הבחירה ב-cookie של המכשיר בלבד, ובכל מצב אחר במסד. ה-CSS נבנה ב-``build_md_doc_theme_css``
# (``services/theme_parser_service.py``), והתנאי שבו הוא חל כתוב שם בבורר ``MD_DOC_THEME_ROOT_SELECTOR``.
# docs/webapp/custom_themes_guide.rst, md-doc-theme.

#: השדה תחת ``ui_prefs``. חסר = אין ערכת מסמך.
MD_DOC_THEME_PREF = "md_doc_theme"
MD_DOC_THEME_COOKIE = "ui_md_doc_theme"
MD_DOC_THEME_SCOPE_COOKIE = "ui_md_doc_theme_scope"
#: הערך ב-cookie של המכשיר שאומר "כבויה במכשיר הזה". בלעדיו כיבוי במצב ``device`` לא היה יכול לגבור על בחירה
#: ששמורה במסד: cookie חסר פירושו "המכשיר לא אמר כלום", וההכרעה נופלת למסד.
MD_DOC_THEME_DEVICE_OFF = "none"


def _decode_md_doc_theme(raw: Any) -> Optional[str]:
    """``custom:<id>`` או ``shared:<slug>`` מנורמל; ``""`` לכבויה (רק ``MD_DOC_THEME_DEVICE_OFF``); ``None`` כשלא נאמר
    כלום או שהערך פגום.

    ``None`` ולא ``""`` על ערך פגום, מאותה סיבה כמו ב-``_decode_note_font_size``: "המכשיר לא אמר כלום" נופל למסד,
    ו"המכשיר אמר: כבויה" גובר עליו. ולא ``_parse_theme_token``: הוא מחזיר את ערכת ברירת המחדל על ערך פגום, ואם היא
    ציבורית ערך פגום היה נקרא כבחירה בה; וערכה מובנית אינה ערכת מסמך. הבדיקה של המזהה — ``_THEME_ID_SAFE_RE``, כמו שם.
    הערך מגיע מ-cookie, מגוף JSON או מהמסד, ולכן הטיפוס נבדק לפני כל דבר.
    """
    if not isinstance(raw, str):
        return None
    val = raw.strip().lower()
    if val == MD_DOC_THEME_DEVICE_OFF:
        return ""
    kind, sep, theme_id = val.partition(":")
    if sep and kind in ("custom", "shared") and _THEME_ID_SAFE_RE.fullmatch(theme_id):
        return f"{kind}:{theme_id}"
    return None


def _resolve_md_doc_theme_token(
    user_id: Optional[int],
    user_doc: Optional[Dict[str, Any]] = None,
    *,
    strict: bool = False,
) -> tuple[str, str, Optional[Dict[str, Any]]]:
    """``(token, scope, user_doc)`` — ``token`` ריק כשאין ערכת מסמך; ערך המכשיר גובר רק במצב ``device``.

    אותה הכרעה כמו ``_resolve_note_font_size``. מסמך המשתמש נשלף רק כשההכרעה מגיעה למסד, דרך ``_request_user_doc`` —
    השליפה ש-``inject_globals`` עושה ממילא באותה בקשה — והוא מוחזר, כדי שמי שטוען את הערכה לא ישלוף שוב. ``user_doc``
    שמועבר חייב לכלול את ``ui_prefs.md_doc_theme`` ואת ``custom_themes`` (``ETAG_USER_PROJECTION`` כולל את שניהם).
    כשל במסד — ``_request_user_doc`` כבר רושם אותו ומחזיר ``None`` — מחזיר "אין ערכת מסמך": העמוד מוצג בערכת הממשק.

    ``strict`` הופך את הכשל הזה ל-``MdDocThemeUnavailable``, בשביל מי שמציג את הבחירה עצמה ולא את המסמך
    (``api_md_doc_theme_state``): שם "אין ערכת מסמך" היה מוצג כ"ללא", כשהתשובה האמיתית היא "לא ידוע". הכרעה שנגמרת
    ב-cookie של המכשיר אינה פונה למסד, ולכן אינה נכשלת גם ב-``strict``.
    """
    scope = _normalize_theme_scope(request.cookies.get(MD_DOC_THEME_SCOPE_COOKIE))
    device_value = _decode_md_doc_theme(request.cookies.get(MD_DOC_THEME_COOKIE))
    if scope == THEME_SCOPE_DEVICE and device_value is not None:
        return device_value, scope, user_doc

    if user_id and user_doc is None:
        user_doc = _request_user_doc(user_id)
        if user_doc is None and strict:
            # ``_request_user_doc`` מחזיר ``None`` רק כשהמסד לא ענה (מסמך חסר הוא ``{}``), והוא כבר רשם את הכשל.
            raise MdDocThemeUnavailable("user_doc")
    if not isinstance(user_doc, dict):
        return "", scope, user_doc
    # ``isinstance`` על ``ui_prefs`` ולא ``or {}``: מסמך שנערך ביד יכול להחזיק שם מחרוזת.
    prefs = user_doc.get('ui_prefs')
    stored = _decode_md_doc_theme(prefs.get(MD_DOC_THEME_PREF) if isinstance(prefs, dict) else None)
    return stored or "", scope, user_doc


class MdDocThemeUnavailable(Exception):
    """המסד לא ענה בטעינת ערכת המסמך — שונה מ"הערכה לא קיימת", שהוא ``None``."""


def _load_md_doc_theme(
    user_id: Optional[int],
    token: str,
    user_doc: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """הערכה ש-``token`` מצביע עליה: ``{token, name, variables, syntax_css, updated_at}``, או ``None`` כשאין כזו.

    שני ערוצים, כי לקוראים יש שתי החלטות שונות: ``None`` — אין ``token``, או שהערכה לא קיימת (נמחקה, או ערכה ציבורית
    שכובתה); ``MdDocThemeUnavailable`` — המסד לא ענה, ואי אפשר לדעת. העמוד מציג בשני המקרים את המסמך בערכת הממשק
    (``_resolve_md_doc_theme``), אבל ``/api/ui_prefs`` עונה 404 על הראשון ו-503 על השני — "לא נמצא" ו"נשבר" לא
    נראים אותו דבר. ערכה אישית נקראת מ-``custom_themes`` במסמך המשתמש; ציבורית — טרייה מ-``shared_themes``, כי
    ה-ETag של העמוד נגזר מה-``updated_at`` שלה (הנימוק ב-``_get_shared_theme_cached``).
    """
    kind, _, theme_id = (token or "").partition(":")
    if kind == "custom" and theme_id:
        if user_doc is None and user_id:
            user_doc = _request_user_doc(user_id)
        if user_doc is None:
            # ``_request_user_doc`` מחזיר ``None`` רק כשהמסד לא ענה, והוא כבר רשם את הכשל.
            raise MdDocThemeUnavailable(token)
        themes = user_doc.get('custom_themes') if isinstance(user_doc, dict) else None
        if not isinstance(themes, list):
            return None
        for tdoc in themes:
            if isinstance(tdoc, dict) and str(tdoc.get('id') or '').strip() == theme_id:
                variables = tdoc.get('variables')
                syntax_css = tdoc.get('syntax_css')
                return {
                    'token': token,
                    'name': str(tdoc.get('name') or ''),
                    'variables': variables if isinstance(variables, dict) else {},
                    'syntax_css': syntax_css if isinstance(syntax_css, str) else '',
                    'updated_at': tdoc.get('updated_at'),
                }
        return None
    if kind == "shared" and theme_id:
        db_ref = get_db()
        if db_ref is None:
            # ``get_db`` מחזיר ``None`` בחלון הצינון שאחרי כשל התחברות, והכשל עצמו כבר נרשם שם.
            raise MdDocThemeUnavailable(token)
        try:
            doc = db_ref.shared_themes.find_one({'_id': theme_id, 'is_active': True})
        except PyMongoError as exc:
            raise MdDocThemeUnavailable(token) from exc
        theme = _shared_theme_from_doc(doc)
        if theme is None:
            return None
        return {
            'token': token,
            'name': str(theme.get('name') or ''),
            'variables': theme.get('colors') or {},
            'syntax_css': theme.get('syntax_css') or '',
            'updated_at': doc.get('updated_at') if isinstance(doc, dict) else None,
        }
    return None


def _resolve_md_doc_theme(
    user_id: Optional[int],
    user_doc: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """ערכת המסמך של הבקשה — ``_load_md_doc_theme`` על מה ש-``_resolve_md_doc_theme_token`` הכריע — או ``None``.

    הכרעה אחת לבקשה, שממנה נגזרים גם ה-ETag ומפתח הקאש של ``/md/<id>`` וגם ה-CSS שמרונדר — כך שהם לא יכולים לתאר
    שני מצבים שונים.
    """
    token, _, user_doc = _resolve_md_doc_theme_token(user_id, user_doc)
    if not token:
        return None
    try:
        return _load_md_doc_theme(user_id, token, user_doc)
    except MdDocThemeUnavailable as exc:
        # המסמך מוצג בערכת הממשק במקום בערכה שנבחרה לו — נרשם, כדי שאפשר יהיה לספור כמה פעמים זה קרה.
        logger.warning(
            "md doc theme %s: DB unavailable (%s); showing the document in the UI theme",
            token,
            type(exc.__cause__).__name__ if exc.__cause__ else "no connection",
        )
        return None


def _md_doc_theme_etag_key(theme: Optional[Dict[str, Any]]) -> str:
    """מפתח קצר לערכת המסמך, ל-ETag ולמפתח הקאש של ``/md/<id>``; ``""`` כשאין.

    ה-CSS שלה מרונדר לתוך ה-HTML, ולכן בלי המפתח בחירה, כיבוי או עריכה של הערכה היו מחזירים 304 עם המראה הישן — אותו
    נימוק כמו ב-``_note_fonts_etag_key``. ``updated_at`` מקודם בכל עריכה של ערכה אישית (``update_theme``) ושל ציבורית.
    בלעדיו — בלי חותמת, ולא ``_safe_dt_from_doc``, שמחזיר את השעה הנוכחית על ``None`` ומשנה את המפתח בכל בקשה.
    """
    if not theme:
        return ""
    stamp = ""
    updated_at = theme.get('updated_at')
    if updated_at is not None:
        stamp = _safe_dt_from_doc(updated_at).isoformat()
    return f"dt:{theme.get('token')}:{stamp}"


def _md_doc_theme_template_context(theme: Optional[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    """מה ש-``md_preview.html`` ו-``base.html`` מקבלים: ``{name, css}``, או ``None`` כשאין ערכת מסמך."""
    if not theme:
        return None
    return {
        'name': theme.get('name') or '',
        'css': build_md_doc_theme_css(theme.get('variables'), theme.get('syntax_css')),
    }


#: מפתח ההעדפה של התצוגה המצומצמת בעמוד הקבצים, תחת ``ui_prefs``.
#: השם צר בכוונה. ``webapp/FEATURE_SUGGESTIONS/DISPLAY_MODES_SPECIFICATION.md``
#: מציע ``display_mode`` עם ``focus``/``classic``/``power``, אבל זו טיוטה
#: שלא מומשה ושני המצבים שלה שונים לגמרי — ``focus`` מסתיר גם את כל
#: הכפתורים ומוסיף רקע מטושטש, ו-``power`` הופך את הרשימה לטבלה ו**מוסיף**
#: מידע. שם רחב היה מצהיר על מימוש שלא קרה, ומתנגש ביום שהאפיון ההוא ייבנה.
FILES_COMPACT_VIEW_PREF = "files_compact_view"


def _resolve_files_compact_view(
    user_id: Optional[int],
    user_doc: Optional[Dict[str, Any]] = None,
) -> bool:
    """האם עמוד הקבצים מוצג במצב מצומצם. ברירת המחדל היא ``False``.

    **הכרעה אחת לכל בקשה, ולא רק פונקציה אחת.** ``/files`` בונה את מפתח
    הקאש לפני הרינדור, ו-``inject_globals`` מזין את התבנית — שתי קריאות
    נפרדות באותה בקשה. אילו כל אחת הייתה קוראת את המסד בנפרד, שינוי העדפה
    שנוחת בין השתיים היה גורם ל-HTML של מצב אחד להישמר תחת התגית של המצב
    השני, והמשתמש היה רואה בדיוק את ההפך ממה שביקש עד שה-TTL פוקע. לכן
    התוצאה נשמרת על ``g`` — ההיקף היחיד שמובטח שהוא בדיוק בקשה אחת.

    מחוץ להקשר בקשה (בדיקות יחידה) אין ``g``, והפונקציה פשוט אינה זוכרת.

    **בלי בורר תחולה global/device ובלי cookie**, בשונה מגופן הפתקים: אין כאן
    צורך אמיתי בהעדפה שונה פר-מכשיר, וכל cookie חדש היה נכנס לרשימת
    ``needs_cookie_update`` שב-``/api/ui_prefs`` — שומר שכבר בלע בשקט את
    ``ui_note_fonts`` כשהוא נשכח.

    ``is True`` ולא ``bool()``: ``bool("false")`` הוא ``True``, ולכן מסמך
    שנערך ביד או שנכתב לפני שהוולידציה נוספה היה מדליק את המצב דווקא כשהערך
    אומר את ההפך. אותו שיקול בדיוק כמו ב-``_resolve_note_fonts``.
    """
    cache_attr = '_files_compact_view'
    try:
        cached = getattr(g, cache_attr)
    except (RuntimeError, AttributeError):
        # ``RuntimeError`` — אין הקשר בקשה; ``AttributeError`` — יש, וטרם נקבע.
        cached = None
    if cached is not None:
        return cached

    resolved = False
    if user_id:
        # שליפה מוקרנת ועצלה, כמו ב-``_resolve_note_fonts``: הקורא שכבר מחזיק
        # את מסמך המשתמש (``inject_globals``) אינו משלם על קריאה שנייה.
        if user_doc is None:
            try:
                user_doc = get_db().users.find_one(
                    {'user_id': int(user_id)}, {f'ui_prefs.{FILES_COMPACT_VIEW_PREF}': 1}
                ) or {}
            except Exception:
                user_doc = None
        if isinstance(user_doc, dict):
            resolved = (user_doc.get('ui_prefs') or {}).get(FILES_COMPACT_VIEW_PREF) is True

    try:
        setattr(g, cache_attr, resolved)
    except RuntimeError:
        pass  # מחוץ להקשר בקשה — אין מה לזכור
    return resolved


def _parse_theme_token(raw: Optional[str]) -> tuple[str, str, str]:
    """מפרק ערכת נושא: (type, id, theme_attr)."""
    default_type, default_id, default_attr = get_default_ui_theme_parts()
    val = str(raw or "").strip()
    if not val:
        return default_type, default_id, default_attr
    low = val.lower()
    if low.startswith("shared:"):
        theme_id = low.split(":", 1)[1].strip()
        if theme_id and _THEME_ID_SAFE_RE.fullmatch(theme_id):
            return "shared", theme_id, f"shared:{theme_id}"
        return default_type, default_id, default_attr
    if low.startswith("custom:"):
        theme_id = low.split(":", 1)[1].strip()
        if theme_id and _THEME_ID_SAFE_RE.fullmatch(theme_id):
            return "custom", theme_id, "custom"
        return default_type, default_id, default_attr
    if low == "custom":
        return "custom", "", "custom"
    if low in ALLOWED_UI_THEMES:
        return "builtin", low, low
    return default_type, default_id, default_attr


def _resolve_theme_raw_token(
    user_id: Optional[int],
    *,
    user_doc: Optional[Dict[str, Any]] = None,
    projection: Optional[Dict[str, int]] = None,
) -> Tuple[str, str, bool, Optional[Dict[str, Any]]]:
    """מחזיר theme_raw לפי cookie/DB, כולל scope ומסמך משתמש (אם נשלף)."""
    theme_scope = _normalize_theme_scope(request.cookies.get('ui_theme_scope'))
    cookie_theme = (request.cookies.get('ui_theme') or '').strip().lower()
    use_cookie_theme = bool(_device_scoped_theme_cookie())
    theme_raw = cookie_theme or ''

    if user_id and not use_cookie_theme:
        if user_doc is None:
            try:
                db_ref = get_db()
                if projection is None:
                    projection = {'ui_prefs.theme': 1}
                elif 'ui_prefs.theme' not in projection:
                    projection = dict(projection)
                    projection['ui_prefs.theme'] = 1
                user_doc = db_ref.users.find_one(
                    {'user_id': int(user_id)},
                    projection,
                ) or {}
            except Exception:
                user_doc = None
        pref = _stored_theme_pref(user_doc)
        if pref:
            theme_raw = pref

    if not theme_raw:
        theme_raw = get_default_ui_theme_raw()
    return theme_raw, theme_scope, use_cookie_theme, user_doc


# ─── ערכה ציבורית (shared:<slug>) לרינדור ───────────────────────────────

#: כמה זמן מבקר שאינו מחובר מקבל ערכה ציבורית מהזיכרון בלי לפנות למסד. זה
#: גם הגבול לכמה זמן מבקר עוד רואה ערכה אחרי שאדמין ערך או כיבה אותה: אין
#: ניקוי בזמן כתיבה, ומה שמגביל את ההתיישנות הוא הערך הזה.
_SHARED_THEME_CACHE_TTL_SECONDS = 60.0
#: ``theme_id`` ← (מועד תפוגה לפי ``_time.monotonic()``, הערכה המנורמלת)
_SHARED_THEME_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_SHARED_THEME_CACHE_LOCK = threading.Lock()


def _shared_theme_from_doc(doc: Any) -> Optional[Dict[str, Any]]:
    """ממיר מסמך מ-``shared_themes`` למבנה ``shared_theme`` שהתבניות קוראות.

    ``None`` כשאין מסמך תקין. כל שדה נבדק בטיפוס שלו: הוא מגיע מהמסד,
    ומסמך שנערך ביד יכול לשאת שם כל דבר.
    """
    if not isinstance(doc, dict) or not doc.get("_id"):
        return None
    colors = doc.get("colors", {})
    if not isinstance(colors, dict):
        colors = {}
    syntax_css = doc.get("syntax_css", "")
    if not isinstance(syntax_css, str):
        syntax_css = ""
    syntax_colors = doc.get("syntax_colors", {})
    if not isinstance(syntax_colors, dict):
        syntax_colors = {}
    return {
        "id": doc.get("_id"),
        "name": doc.get("name"),
        "description": doc.get("description", ""),
        "colors": colors,
        "syntax_css": syntax_css,
        "syntax_colors": syntax_colors,
        "is_featured": bool(doc.get("is_featured", False)),
    }


def _fetch_shared_theme(db_ref, theme_id: str) -> Optional[Dict[str, Any]]:
    """שליפה טרייה של ערכה ציבורית פעילה.

    ``None`` — אין ערכה פעילה בשם הזה (לא קיימת, או ש-``is_active`` כבוי).
    כשל במסד **זורק** ואינו מתורגם ל-``None``, כדי ש"לא נמצא" ו"נשבר" לא
    ייראו אותו דבר.
    """
    doc = db_ref.shared_themes.find_one({"_id": theme_id, "is_active": True})
    return _shared_theme_from_doc(doc)


def _get_shared_theme_cached(theme_id: str) -> Optional[Dict[str, Any]]:
    """ערכה ציבורית למבקר שאינו מחובר, דרך קאש בזיכרון של התהליך.

    החוזה הוא של ``_fetch_shared_theme``: ערכה, או ``None`` כשאין ערכה
    פעילה, וכשל במסד זורק. יוצא אחד: ``get_db()`` מחזיר ``None`` בחלון
    הצינון שאחרי כשל התחברות (ה-docstring שלו), וזה חוזר מכאן כ-``None``.
    הכשל עצמו כבר נרשם ב-``get_db`` ברגע שקרה, ורישום שלו שוב בכל בקשה
    בתוך החלון היה רק רעש.

    **נשמרת רק ערכה שנמצאה.** ``theme_id`` יכול להגיע מ-cookie שהלקוח שולט
    בו, וקאש של "לא נמצא" היה גדל לפי מה שנשלח אליו. כך מספר הרשומות חסום
    במספר הערכות הפעילות בספרייה, וכשל אף פעם אינו נזכר כ"לא קיים".

    **ולמה רק למבקר.** עמודי הקובץ, ה-md וה-reader מחשבים ETag מ-``updated_at``
    טרי (``_get_theme_etag_key``). גוף שנבנה מהקאש תחת ETag טרי היה נשמר
    בדפדפן, ובבקשה הבאה הוא היה מקבל 304 על הצבעים הישנים, גם אחרי שהקאש
    פג. העמודים האלה דורשים התחברות, ולכן מבקר אינו מגיע אליהם.
    """
    now = _time.monotonic()
    with _SHARED_THEME_CACHE_LOCK:
        hit = _SHARED_THEME_CACHE.get(theme_id)
    if hit is not None and hit[0] > now:
        # עותק: מי שמשנה את מה שקיבל לא ישנה את מה שהבקשה הבאה תקבל
        return copy.deepcopy(hit[1])

    db_ref = get_db()
    if db_ref is None:
        return None
    theme = _fetch_shared_theme(db_ref, theme_id)
    with _SHARED_THEME_CACHE_LOCK:
        if theme is None:
            # הערכה נמחקה או כובתה מאז שנשמרה — לא משאירים רשומה שפגה
            _SHARED_THEME_CACHE.pop(theme_id, None)
        else:
            _SHARED_THEME_CACHE[theme_id] = (
                _time.monotonic() + _SHARED_THEME_CACHE_TTL_SECONDS,
                theme,
            )
    return copy.deepcopy(theme) if theme is not None else None


def _load_shared_theme_for_request(
    theme_id: str,
    *,
    user_id: Optional[int],
    db_ref,
) -> Optional[Dict[str, Any]]:
    """הערכה הציבורית לרינדור הבקשה הנוכחית, או ``None`` ← ``classic``.

    אינו זורק: ``inject_globals`` רץ בכל רינדור, וחריגה כאן הייתה מפילה כל
    עמוד באתר. משתמש מחובר נקרא טרי דרך ``db_ref`` שכבר נפתח לבקשה, ומבקר
    דרך ``_get_shared_theme_cached`` (שם גם הנימוק לחלוקה).
    """
    if not theme_id:
        return None
    try:
        if user_id:
            if db_ref is None:
                # המסד כבר נכשל בבקשה הזו, בשליפת המשתמש בראש
                # ``inject_globals``. ניסיון נוסף כאן היה רק עוד המתנה.
                return None
            return _fetch_shared_theme(db_ref, theme_id)
        return _get_shared_theme_cached(theme_id)
    except PyMongoError as exc:
        logger.warning(
            "shared theme %r: DB read failed (%s); rendering classic",
            theme_id,
            type(exc).__name__,
        )
    except Exception:
        # לא תקלת מסד אלא באג או תצורה (למשל ``MONGODB_URL`` חסר) — נרשם
        # עם traceback ובתווית משלו, כדי שלא ייספר כתקלת מסד.
        logger.exception("shared theme %r: unexpected error; rendering classic", theme_id)
    return None


# NOTE:
# כל הלוגיקה של Themes API (כולל validation + activate) הועברה ל-`webapp/themes_api.py`
# כדי למנוע פיצול בין `app.py` לבין Blueprint ייעודי.
#


def get_custom_theme(user_id) -> Optional[Dict[str, Any]]:
    """
    טען את הערכה המותאמת הפעילה של המשתמש.
    תומך גם במבנה הישן (custom_theme) וגם בחדש (custom_themes[]).
    """
    if not user_id:
        return None
    try:
        db_ref = get_db()
        user_doc = db_ref.users.find_one(
            {"user_id": user_id},
            {"custom_theme": 1, "custom_themes": 1},
        )
        if not user_doc:
            return None

        # מבנה חדש (מערך) – עדיפות
        themes = user_doc.get("custom_themes")
        if isinstance(themes, list) and themes:
            for theme in themes:
                if isinstance(theme, dict) and theme.get("is_active"):
                    if not isinstance(theme.get("variables"), dict):
                        theme = {**theme, "variables": {}}
                    if not isinstance(theme.get("syntax_css", ""), str):
                        theme = {**theme, "syntax_css": ""}
                    if not isinstance(theme.get("syntax_colors"), dict):
                        theme = {**theme, "syntax_colors": {}}
                    return theme

        # Fallback למבנה ישן (אובייקט בודד)
        old_theme = user_doc.get("custom_theme")
        if isinstance(old_theme, dict) and old_theme.get("is_active"):
            if not isinstance(old_theme.get("variables"), dict):
                old_theme = {**old_theme, "variables": {}}
            if not isinstance(old_theme.get("syntax_css", ""), str):
                old_theme = {**old_theme, "syntax_css": ""}
            if not isinstance(old_theme.get("syntax_colors"), dict):
                old_theme = {**old_theme, "syntax_colors": {}}
            return old_theme

        return None
    except Exception as e:
        logger.warning("get_custom_theme failed: %s", e)
        return None

def get_current_theme() -> str:
    """קובע את ערכת הנושא הנוכחית לפי cookie ו/או העדפות משתמש (DB).
    נופל חזרה ל-classic אם הערך לא חוקי.
    """
    t = get_default_ui_theme_raw()
    try:
        uid = session.get('user_id')
        theme_raw, _, _, _ = _resolve_theme_raw_token(uid)
        if theme_raw:
            t = theme_raw
    except Exception:
        pass
    _, _, theme_attr = _parse_theme_token(t)

    # Shared themes (shared:<id>) אינם חלק מ-ALLOWED_UI_THEMES, אבל הם ערכים תקינים ל-UI.
    try:
        if str(theme_attr).lower().startswith("shared:"):
            return theme_attr
    except Exception:
        pass

    if theme_attr not in ALLOWED_UI_THEMES:
        # אם ברירת המחדל היא builtin – נחזור אליה; אם היא shared – נאפשר גם אותה; אחרת fallback ל-classic
        _, _, default_attr = get_default_ui_theme_parts()
        try:
            if default_attr in ALLOWED_UI_THEMES or str(default_attr).lower().startswith("shared:"):
                return default_attr
        except Exception:
            pass
        return "classic"

    return theme_attr

@lru_cache(maxsize=32)
def _style_exists(style: str) -> bool:
    """בודק אם style של Pygments זמין בהתקנה הנוכחית."""
    if not style:
        return False
    try:
        get_style_by_name(style)
        return True
    except ClassNotFound:
        return False

@lru_cache(maxsize=32)
def get_pygments_style(theme_name: str) -> str:
    """מיפוי ערכת נושא ל־Pygments style עם נפילה חכמה ל-default.

    הערה: במצב כהה נעדיף ערכות כהות זמינות כדי למנוע טקסט כהה על רקע כהה
    במקרה שבו ערכות כמו github-dark אינן מותקנות בסביבת הריצה.
    """
    theme = (theme_name or '').strip().lower()
    preferred = 'github'
    # custom themes נחשבים כהים כברירת מחדל (רוב הערכות המיובאות הן כהות)
    if theme in ('dark', 'dim', 'nebula', 'custom'):
        preferred = 'github-dark'
    elif theme == 'high-contrast':
        preferred = 'monokai'

    for candidate in (preferred, 'monokai', 'friendly', 'default'):
        if candidate == 'default' or _style_exists(candidate):
            return candidate

    return 'default'


def _connect_cooldown_seconds() -> float:
    """כמה זמן לא מנסים להתחבר שוב אחרי כשל. נקרא בכל פעם, כדי שאפשר יהיה
    לכוון בזמן ריצה בלי לטעון מחדש את המודול."""
    try:
        raw = str(os.getenv("MONGODB_CONNECT_RETRY_COOLDOWN_SECONDS", "30")).strip()
        return max(0.0, float(raw)) if raw else 30.0
    except Exception:
        return 30.0


def _connect_is_cooling_down() -> bool:
    at = globals().get("_DB_LAST_CONNECT_FAILURE_AT")
    if at is None:
        return False
    cooldown = _connect_cooldown_seconds()
    if cooldown <= 0:
        return False
    # שעון מונוטוני: שינוי שעון מערכת לא יאריך או יקצר את החלון.
    return (_time.monotonic() - float(at)) < cooldown


def _note_connect_failure() -> None:
    globals()["_DB_LAST_CONNECT_FAILURE_AT"] = _time.monotonic()


def _note_connect_success() -> None:
    globals()["_DB_LAST_CONNECT_FAILURE_AT"] = None


def get_db():
    """מחזיר חיבור למסד הנתונים.

    **סדר הפרסום של הגלובלים הוא חלק מהחוזה, לא סגנון.** ``client`` הוא
    השומר של המסלול המהיר (``if client is None``) — מי שרואה אותו מאותחל
    מדלג על הנעילה ומחזיר את ``db`` כמו שהוא. לכן החיבור נבנה במשתנים
    מקומיים, ושני הגלובלים נכתבים רק כשהוא מוכן, כשהשומר אחרון.

    בלי זה נפתחו שני חורים, ושניהם החזירו ``None`` במקום מסד:

    1. **מרוץ.** ``server_info()`` הוא סיבוב רשת שלם. קורא מקביל שנכנס
       באמצעו ראה ``client`` כבר מוצב ואת ``db`` עדיין ``None``.
    2. **הרעלה קבועה.** אם ``server_info()`` נכשל, הגלובל ``client`` נשאר
       מוצב על לקוח שבור. ה-``except`` זרק הלאה, אבל כל קריאה עתידית כבר
       דילגה על האתחול והחזירה ``None`` — כלומר תקלת רשת חולפת אחת שיתקה
       את התהליך עד ריסטארט.

    **חלון הצינון, ולמה הוא לא קישוט.** ההרעלה שמעל הייתה גם מפסק: אחרי
    הכשל הראשון כל קריאה חזרה מיד, בלי לנסות להתחבר. הבעיה בה מעולם לא
    הייתה המהירות אלא ש**היא לנצח**. הסרתה לבדה גררה את הקצה השני — כל
    קריאה מנסה מחדש ומשלמת ``serverSelectionTimeoutMS`` שלם. נמדד מול
    כתובת שאינה נפתרת, 20 קריאות: **5 שניות** בקוד הישן מול **111** בלעדיו.
    בסוויטה זה חצה את ``timeout = 60`` שב-``pytest.ini``, ו-``timeout_method
    = thread`` הרג עובד xdist שלם.

    לכן הכשל נרשם עם **זמן**, ובתוך ``MONGODB_CONNECT_RETRY_COOLDOWN_SECONDS``
    (ברירת מחדל 30) הקריאה חוזרת מיד עם ``None`` — בדיוק כמו הקוד הישן. אחרי
    שהחלון עובר, ההתחברות מנוסה שוב באמת. מפסק עם זמן פתיחה **סופי**.

    ⚠️ ערך ההחזרה ``None`` הוא חוזה קיים, לא חדש: מתוך 211 אתרי הקריאה
    בקוד הייצור, 96 אינם עטופים ב-``try``. שינויו ל"זורק תמיד" הוא ריפקטור
    נפרד, ואינו חלק מהתיקון הזה.
    """
    global client, db
    # Proper double-checked locking: perform initialization under the lock
    if client is None:
        if _connect_is_cooling_down():
            # כשל טרי: חוזרים מיד, בלי לשלם עוד timeout של בחירת שרת.
            return None
        _db_lock = globals().setdefault("_DB_INIT_LOCK", threading.Lock())
        with _db_lock:
            if client is None:
                if _connect_is_cooling_down():
                    # נכשל בזמן שחיכינו לנעילה — לא מנסים שוב מיד.
                    return None
                if not MONGODB_URL:
                    raise Exception("MONGODB_URL is not configured")
                _new_client = None
                try:
                    # חשוב: ב-ENV יש MONGODB_SERVER_SELECTION_TIMEOUT_MS, אבל בעבר לא חיווטנו אותו לכאן
                    # ולכן בפועל נשאר timeout קשיח של 5 שניות.
                    try:
                        _raw_ms = str(os.getenv("MONGODB_SERVER_SELECTION_TIMEOUT_MS", "5000")).strip()
                        _server_selection_timeout_ms = int(_raw_ms) if _raw_ms else 5000
                    except Exception:
                        _server_selection_timeout_ms = 5000
                    # החזר אובייקטי זמן tz-aware כדי למנוע השוואות naive/aware
                    _t0 = _time.perf_counter()
                    _new_client = MongoClient(
                        MONGODB_URL,
                        serverSelectionTimeoutMS=_server_selection_timeout_ms,
                        tz_aware=True,
                        tzinfo=timezone.utc,
                    )
                    # בדיקת חיבור
                    _new_client.server_info()
                    duration = max(0.0, float(_time.perf_counter() - _t0))
                    _new_db = _new_client[DATABASE_NAME]
                    # פרסום: קודם הערך, ורק אחריו השומר שמגן עליו
                    db = _new_db
                    client = _new_client
                    _new_client = None
                    _note_connect_success()
                    try:
                        record_dependency_init("mongodb", duration)
                    except Exception:
                        pass
                    try:
                        _record_startup_metric('mongo', duration)
                    except Exception:
                        pass
                except Exception:
                    # הלקוח לא פורסם, ולכן איש לא יחזיק בו — סוגרים אותו כאן
                    # כדי שכשל חוזר לא ידלוף חיבורים ו-monitor threads.
                    if _new_client is not None:
                        try:
                            _new_client.close()
                        except Exception:
                            pass
                    _note_connect_failure()
                    logger.exception("Failed to connect to MongoDB")
                    raise
    # מחוץ לנעילה: הבטח אינדקסים פעם אחת, ללא קריאה חוזרת ל-get_db
    try:
        ensure_recent_opens_indexes()
    except Exception:
        pass
    try:
        ensure_code_snippets_indexes()
    except Exception:
        pass
    # אינדקסים לבאנרי הכרזות (Announcements)
    try:
        ensure_announcements_indexes()
    except Exception:
        pass
    # אינדקסים למשתמשים (Themes)
    try:
        ensure_users_indexes()
    except Exception:
        pass
    # אינדקסים לערכות ציבוריות (Shared Themes)
    try:
        ensure_shared_themes_indexes()
    except Exception:
        pass
    return db


# --- Graceful MongoClient shutdown on process exit ---
def _close_mongo_client_on_exit() -> None:
    try:
        global client
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
            finally:
                client = None
    except Exception:
        pass

atexit.register(_close_mongo_client_on_exit)

# --- Ensure indexes for recent_opens once per process ---
_recent_opens_indexes_ready = False

def ensure_recent_opens_indexes() -> None:
    """יוצר אינדקסים נחוצים לאוסף recent_opens פעם אחת בתהליך."""
    global _recent_opens_indexes_ready
    if _recent_opens_indexes_ready:
        return
    _start = _time.perf_counter()
    _did_work = False
    try:
        # השתמש ב-db גלובלי אם כבר מאותחל; אל תקרא get_db() כדי להימנע מ-deadlock בזמן אתחול
        _db = db if db is not None else None
        if _db is None:
            return
        _did_work = True
        coll = _db.recent_opens
        try:
            from pymongo import ASCENDING, DESCENDING
            coll.create_index([('user_id', ASCENDING), ('file_name', ASCENDING)], name='user_file_unique', unique=True)
            coll.create_index([('user_id', ASCENDING), ('last_opened_at', DESCENDING)], name='user_last_opened_idx')
        except Exception:
            # גם אם יצירת אינדקס נכשלה, לא נכשיל את היישום
            pass
        _recent_opens_indexes_ready = True
    except Exception:
        # אין להפיל את השרת במקרה של בעיית DB בתחילת חיים
        pass
    finally:
        if _did_work:
            try:
                _record_startup_metric('indexes_recent', max(0.0, float(_time.perf_counter() - _start)), accumulate=True)
            except Exception:
                pass


# --- Ensure indexes for announcements once per process ---
_announcements_indexes_ready = False

def ensure_announcements_indexes() -> None:
    """יוצר אינדקסים לאוסף announcements פעם אחת בתהליך.

    אינדקסים:
    - (is_active, updated_at)
    - created_at desc
    """
    global _announcements_indexes_ready
    if _announcements_indexes_ready:
        return
    _start = _time.perf_counter()
    _did_work = False
    try:
        _db = db if db is not None else None
        if _db is None:
            return
        _did_work = True
        coll = _db.announcements
        try:
            from pymongo import ASCENDING, DESCENDING
            coll.create_index([('is_active', ASCENDING), ('updated_at', DESCENDING)], name='active_updated_idx', background=True)
            coll.create_index([('created_at', DESCENDING)], name='created_desc_idx', background=True)
        except Exception:
            pass
        _announcements_indexes_ready = True
    except Exception:
        pass
    finally:
        if _did_work:
            try:
                _record_startup_metric('indexes_announcements', max(0.0, float(_time.perf_counter() - _start)), accumulate=True)
            except Exception:
                pass


# --- Ensure indexes for users (themes) once per process ---
_users_indexes_ready = False


def ensure_users_indexes() -> None:
    """יוצר אינדקסים לאוסף users עבור Themes פעם אחת בתהליך.

    אינדקסים:
    - (user_id, custom_themes.is_active)
    - (user_id, custom_themes.id)
    """
    global _users_indexes_ready
    if _users_indexes_ready:
        return
    _start = _time.perf_counter()
    _did_work = False
    try:
        _db = db if db is not None else None
        if _db is None:
            return
        _did_work = True
        coll = _db.users
        try:
            from pymongo import ASCENDING

            coll.create_index(
                [('user_id', ASCENDING), ('custom_themes.is_active', ASCENDING)],
                name='user_custom_themes_active',
                background=True,
            )
            coll.create_index(
                [('user_id', ASCENDING), ('custom_themes.id', ASCENDING)],
                name='user_custom_themes_id',
                background=True,
            )
        except Exception:
            pass
        _users_indexes_ready = True
    except Exception:
        pass
    finally:
        if _did_work:
            try:
                _record_startup_metric('indexes_users', max(0.0, float(_time.perf_counter() - _start)), accumulate=True)
            except Exception:
                pass


# --- Ensure indexes for shared_themes once per process ---
_shared_themes_indexes_ready = False


def ensure_shared_themes_indexes() -> None:
    """יוצר אינדקסים לאוסף shared_themes פעם אחת בתהליך.

    אינדקסים:
    - (is_active)
    - (created_at DESC)
    - (created_by)
    """
    global _shared_themes_indexes_ready
    if _shared_themes_indexes_ready:
        return
    _start = _time.perf_counter()
    _did_work = False
    try:
        _db = db if db is not None else None
        if _db is None:
            return
        _did_work = True
        coll = _db.shared_themes
        try:
            from pymongo import ASCENDING, DESCENDING

            coll.create_index(
                [("is_active", ASCENDING)],
                name="shared_themes_is_active_idx",
                background=True,
            )
            coll.create_index(
                [("created_at", DESCENDING)],
                name="shared_themes_created_at_desc_idx",
                background=True,
            )
            coll.create_index(
                [("created_by", ASCENDING)],
                name="shared_themes_created_by_idx",
                background=True,
            )
        except Exception:
            pass
        _shared_themes_indexes_ready = True
    except Exception:
        pass
    finally:
        if _did_work:
            try:
                _record_startup_metric(
                    "indexes_shared_themes",
                    max(0.0, float(_time.perf_counter() - _start)),
                    accumulate=True,
                )
            except Exception:
                pass

# --- HTTP caching helpers (ETag / Last-Modified) ---
def _safe_dt_from_doc(value) -> datetime:
    """Normalize a datetime-like value from Mongo into tz-aware datetime (UTC)."""
    try:
        if isinstance(value, datetime):
            dt = value
        elif value is not None:
            # ISO string or other repr
            dt = datetime.fromisoformat(str(value))
        else:
            dt = datetime.now(timezone.utc)
    except Exception:
        dt = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _file_last_modified(doc: Dict[str, Any]) -> datetime:
    """מתי הייצוג שהעמוד מגיש השתנה לאחרונה.

    ``updated_at`` לבדו אינו מספיק: הוא מציין מתי **התוכן** נערך, ואילו
    העמוד מרנדר גם את מצב המועדף והנעיצה. פעולות המטא-דאטה האלה אינן
    נוגעות ב-``updated_at`` (ראו ``docs/database/detailed-schema.rst``),
    ולכן בלי השדות שלהן דפדפן ששולח רק ``If-Modified-Since`` היה מקבל 304
    עם מצב ישן. ``If-None-Match`` גובר לפי RFC 7232 §3.3 ולכן המסלול הזה
    נדיר — אבל הוא קיים, ו-``curl -z`` מגיע דרכו.
    """
    candidates = [doc.get('updated_at'), doc.get('favorited_at'), doc.get('pinned_at')]
    stamps = [_safe_dt_from_doc(v) for v in candidates if v is not None]
    if not stamps:
        return _safe_dt_from_doc(doc.get('created_at'))
    return max(stamps)


#: הפרויקציה שהילפרי ה-ETag צריכים. מוגדרת פעם אחת כדי שקורא שרוצה
#: לשלוף את המסמך **בעצמו** ולחסוך שאילתה יוכל לבקש בדיוק את מה שהם
#: קוראים — בלי לנחש ובלי שהרשימות ייסחפו זו מזו.
ETAG_USER_PROJECTION = {
    'ui_prefs.theme': 1,
    'ui_prefs.note_fonts': 1,
    'ui_prefs.note_font_size': 1,
    # ערכת המסמך של ``/md/<id>`` (``_resolve_md_doc_theme``): הבחירה, וממנה הערכה עצמה ב-``custom_themes``.
    f'ui_prefs.{MD_DOC_THEME_PREF}': 1,
    'custom_themes': 1,
    'custom_theme': 1,
}


def _etag_needs_user_doc() -> bool:
    """האם מישהו מהוולידטורים באמת יזדקק למסמך המשתמש בבקשה הזו.

    שני ההילפרים נופלים ל-DB רק כשה-cookie אינו מכריע: ערכה במצב
    ``device`` עם ערך תקף, וגופן במצב ``device`` עם ערך שנפרס בהצלחה.
    כששניהם מוכרעים מה-cookie — אין למסד מה לתרום, והשליפה המשותפת
    היא עלות מיותרת על המסלול החם ביותר.
    """
    theme_decided = bool(_device_scoped_theme_cookie())
    fonts_decided = (
        _normalize_theme_scope(request.cookies.get('ui_note_fonts_scope')) == THEME_SCOPE_DEVICE
        and _decode_note_fonts(request.cookies.get('ui_note_fonts')) is not None
    )
    # **גם הגודל.** הוא נכנס ל-``_note_fonts_etag_key``, ולכן הכרעה
    # שמדלגת על המסד בזמן שהוא עדיין תלוי בו הייתה מחשבת מפתח לפי ברירת
    # המחדל — כלומר ETag שלא זז אחרי שינוי ההגדרה, שזה הכשל שהמפתח נועד
    # למנוע מלכתחילה.
    size_decided = (
        _normalize_theme_scope(request.cookies.get('ui_note_font_size_scope')) == THEME_SCOPE_DEVICE
        and _decode_note_font_size(request.cookies.get('ui_note_font_size')) is not None
    )
    return not (theme_decided and fonts_decided and size_decided)


def _get_theme_etag_key(
    user_id: Optional[int],
    *,
    user_doc: Optional[Dict[str, Any]] = None,
) -> str:
    """מפתח קצר שמייצג את ערכת הנושא הנוכחית (כולל שינויי גרסה).

    ``user_doc`` חוסך שליפה כשהקורא כבר החזיק את המסמך. חייב להיות
    מסמך שנשלף עם ``ETAG_USER_PROJECTION`` (או רחב ממנה).
    """
    theme_raw = get_default_ui_theme_raw()
    try:
        theme_raw, _, _, user_doc = _resolve_theme_raw_token(
            user_id,
            user_doc=user_doc,
            projection={'ui_prefs.theme': 1, 'custom_themes': 1, 'custom_theme': 1},
        )
    except Exception:
        theme_raw = get_default_ui_theme_raw()
        user_doc = None

    theme_type, theme_id, theme_attr = _parse_theme_token(theme_raw)
    base = theme_attr if theme_attr in ALLOWED_UI_THEMES else 'classic'
    if theme_type == 'shared' and theme_id:
        base = f"shared:{theme_id}"
    elif theme_type == 'custom' and theme_id:
        base = f"custom:{theme_id}"
    elif theme_type == 'custom':
        base = 'custom'

    version_parts = []
    if theme_type == 'custom':
        updated_at = None
        theme_ident = ''
        if user_id and user_doc is None:
            try:
                db_ref = get_db()
                user_doc = db_ref.users.find_one(
                    {'user_id': int(user_id)},
                    {'custom_themes': 1, 'custom_theme': 1},
                ) or {}
            except Exception:
                user_doc = None
        found_custom = False
        if isinstance(user_doc, dict):
            themes = user_doc.get('custom_themes')
            if theme_id and isinstance(themes, list):
                for tdoc in themes:
                    if isinstance(tdoc, dict) and str(tdoc.get('id') or '').strip() == theme_id:
                        updated_at = tdoc.get('updated_at')
                        found_custom = True
                        break
            if updated_at is None and isinstance(themes, list):
                for tdoc in themes:
                    if isinstance(tdoc, dict) and tdoc.get('is_active'):
                        updated_at = tdoc.get('updated_at')
                        if not theme_id:
                            theme_ident = str(tdoc.get('id') or '').strip()
                        found_custom = True
                        break
            if updated_at is None:
                ct = user_doc.get('custom_theme')
                if isinstance(ct, dict) and (ct.get('is_active') or theme_id):
                    updated_at = ct.get('updated_at')
                    if not theme_id:
                        theme_ident = str(ct.get('id') or '').strip()
                    found_custom = True
        if not found_custom:
            base = 'classic'
        if theme_ident:
            version_parts.append(theme_ident)
        if updated_at:
            try:
                updated_str = _safe_dt_from_doc(updated_at).isoformat()
            except Exception:
                updated_str = str(updated_at)
            if updated_str:
                version_parts.append(updated_str)
    elif theme_type == 'shared' and theme_id:
        try:
            db_ref = get_db()
            doc = db_ref.shared_themes.find_one(
                {'_id': theme_id, 'is_active': True},
                {'updated_at': 1},
            ) or {}
            if not doc:
                base = 'classic'
            else:
                updated_at = doc.get('updated_at')
                if updated_at:
                    updated_str = _safe_dt_from_doc(updated_at).isoformat()
                    if updated_str:
                        version_parts.append(updated_str)
        except Exception:
            base = 'classic'

    if version_parts:
        return f"{base}|{'|'.join(version_parts)}"
    return base


def _etag_tags(tags: Any) -> List[str]:
    """התגיות כפי שהן נכנסות לוולידטור — רשימת מחרוזות שאפשר לסדר ב-JSON.

    הרשימה כמו שהיא, כולל הסדר: העמוד מציג אותן בסדר הזה. ערך שאינו רשימה
    (מסמך ישן, ``None``) נכנס כרשימה ריקה, ופריט שאינו מחרוזת — כמחרוזת,
    כדי ש-``json.dumps`` לא ייפול ויגרור את ה-ETag ל-fallback מבוסס-זמן.
    """
    if not isinstance(tags, list):
        return []
    return [t if isinstance(t, str) else str(t) for t in tags]


def _compute_file_etag(doc: Dict[str, Any], *, variant: str = '') -> str:
    """Compute a weak ETag for a file document based on updated_at and raw content.

    We intentionally include only fields that impact the rendered output to keep
    the validator stable but sensitive to relevant changes.
    """
    try:
        updated_at = doc.get('updated_at')
        if isinstance(updated_at, datetime):
            updated_str = updated_at.isoformat()
        elif updated_at is not None:
            updated_str = str(updated_at)
        else:
            updated_str = ''
    except Exception:
        updated_str = ''
    raw_code = _display_text(doc)
    file_name = (doc.get('file_name') or '')
    version = str(doc.get('version') or '')
    # Hash a compact JSON string of identifying fields + content digest
    try:
        payload_data = {
            'u': updated_str,
            'n': file_name,
            'v': version,
            'sha': hashlib.sha256(raw_code.encode('utf-8')).hexdigest(),
            # מצב מועדף/נעוץ מרונדר לתוך ה-HTML (תוויות הכפתורים,
            # ``aria-pressed``, ``data-is-pinned``), ולכן הוא חלק מהפלט ולא
            # רק מטא-דאטה. עד כה הוא נעדר מכאן, ונכונות הקאש ניצלה רק בגלל
            # ש-toggle_favorite/toggle_pin הזיזו את ``updated_at`` — תופעת
            # לוואי של חותמת שמשמעותה "התוכן נערך". משנרשם כאן, הוולידטור
            # נשען על מה שהעמוד באמת מציג.
            'f': '1' if doc.get('is_favorite') else '0',
            'p': '1' if doc.get('is_pinned') else '0',
            # התגיות מרונדרות לתוך העמוד, ושינוי שלהן **בכוונה** אינו מזיז את
            # ``updated_at`` — לא ב-``quick-update`` ולא בתיוג מרובה (תגיות הן
            # מטא-דאטה, כמו מועדף ונעיצה). בלי השדה הזה ``If-None-Match`` קיבל
            # 304 אחרי שינוי תגיות, והדפדפן הציג את התגיות הישנות — ומודאל
            # התגיות נפתח איתן, כך ששמירה דרסה את החדשות.
            't': _etag_tags(doc.get('tags')),
            # גרסת ה-deploy: בלעדיה קובץ שלא נערך מחזיר ETag זהה בין deploys,
            # והדפדפן מקבל 304 ומציג תבנית ישנה (בלי אלמנטים חדשים).
            'sv': _STATIC_VERSION,
        }
        if variant:
            payload_data['var'] = variant
        payload = json.dumps(payload_data, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
        tag = hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]
        return f'W/"{tag}"'
    except Exception:
        # Fallback: time-based weak tag
        return f'W/"{int(time.time())}"'


def _user_file_filters(user_id: int, obj_id: ObjectId) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """המסננים של "הקובץ הזה של המשתמש הזה": מסמך רגיל לפי בעלות, ו-``large_files`` לפי בעלות ובלי מסמך שכובה.
    מקום אחד לכלל, לשתי הפונקציות שקוראות קובץ לפי מזהה (:func:`_get_user_any_file_by_id`,
    :func:`_find_user_any_file_by_id`)."""
    return (
        {'_id': obj_id, 'user_id': user_id},
        {'_id': obj_id, 'user_id': user_id, 'is_active': {'$ne': False}},
    )


def _get_user_any_file_by_id(db_ref, user_id: int, file_id: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """שליפת קובץ לפי ObjectId ממסמך רגיל או large_files, עם וידוא בעלות משתמש.

    מחזיר (doc, kind) כאשר kind הוא "regular" או "large" או "" אם לא נמצא.

    **כשל של המסד נבלע כאן ומוחזר כ"לא נמצא"**, ונרשם בלוג. כך התנהגו כל הקוראים הוותיקים, ואחדים מהם מתעדים את
    זה (``_resolve_latest_user_file``). קורא חדש שצריך להבדיל בין "אין קובץ" לבין "המסד נכשל" — למשל כדי לא לענות
    "הקובץ לא נמצא" על קובץ שקיים — קורא ל-:func:`_find_user_any_file_by_id`, שמעלה את הכשל.
    """
    if not file_id:
        return None, ""
    try:
        obj_id = ObjectId(file_id)
    except (InvalidId, TypeError):
        return None, ""
    regular_filter, large_filter = _user_file_filters(user_id, obj_id)
    try:
        doc = db_ref.code_snippets.find_one(regular_filter)
        if isinstance(doc, dict):
            return doc, "regular"
    except Exception:
        logger.warning("could not read a file from code_snippets; answering as not found", exc_info=True)
    try:
        large_coll = getattr(db_ref, 'large_files', None)
        if large_coll is None:
            return None, ""
        doc = large_coll.find_one(large_filter)
        if isinstance(doc, dict):
            return doc, "large"
    except Exception:
        logger.warning("could not read a file from large_files; answering as not found", exc_info=True)
    return None, ""


def _find_user_any_file_by_id(db_ref, user_id: int, file_id: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """כמו :func:`_get_user_any_file_by_id` — אותם מסננים ואותה תשובה — אבל **כשל של המסד עולה** (``PyMongoError``)
    ולא מוחזר כ"לא נמצא". ``(None, "")`` הוא רק מזהה שאינו ``ObjectId``, או קובץ שאין למשתמש."""
    if not file_id:
        return None, ""
    try:
        obj_id = ObjectId(file_id)
    except (InvalidId, TypeError):
        return None, ""
    regular_filter, large_filter = _user_file_filters(user_id, obj_id)
    doc = db_ref.code_snippets.find_one(regular_filter)
    if isinstance(doc, dict):
        return doc, "regular"
    # הכרעה סטטית על היעדר יכולת (דמות בדיקה בלי האוסף), כמו ב-``_get_user_any_file_by_id`` — לא נפילה על כשל.
    large_coll = getattr(db_ref, 'large_files', None)
    if large_coll is None:
        return None, ""
    doc = large_coll.find_one(large_filter)
    if isinstance(doc, dict):
        return doc, "large"
    return None, ""


def _display_text(doc: Dict[str, Any]) -> str:
    """הטקסט של קובץ כמו שתצוגת הקובץ מציגה אותו: ``code``, ואם אין — ``content`` (במסמך של ``large_files``).
    התצוגה של ה-Markdown, "שאל את המסמך" וה-ETag של הקובץ קוראים כולם מכאן, כדי שהטקסט שמוצג יהיה הטקסט שנשלח
    ונמדד."""
    return doc.get('code') or doc.get('content') or ''


_SOURCE_URL_SCHEMES = {'http', 'https'}


def _normalize_source_url_value(raw: str) -> Tuple[Optional[str], Optional[str]]:
    """מאמת ומנרמל קישור מקור של משתמש (http/https בלבד)."""
    value = (raw or '').strip()
    if not value:
        return None, None

    candidate = value
    if candidate.startswith('//'):
        candidate = f'https:{candidate}'
    elif '://' not in candidate:
        candidate = f'https://{candidate}'

    if any(ch.isspace() for ch in candidate):
        return None, 'קישור למקור לא יכול להכיל רווחים'

    try:
        parsed = urlparse(candidate)
    except Exception:
        return None, 'קישור למקור אינו תקין'

    scheme = (parsed.scheme or '').lower()
    if scheme not in _SOURCE_URL_SCHEMES:
        return None, 'ניתן להזין רק קישורי http או https'

    netloc = (parsed.netloc or '').strip()
    if not netloc or ' ' in netloc:
        return None, 'שם המארח בקישור אינו תקין'

    cleaned = urlunparse((
        scheme,
        netloc,
        parsed.path or '',
        parsed.params or '',
        parsed.query or '',
        parsed.fragment or '',
    ))
    return cleaned, None


def _extract_source_hostname(url: str) -> str:
    """מחזיר שם מארח לתצוגה בלחצן הקישור."""
    if not url:
        return ''
    try:
        parsed = urlparse(url)
    except Exception:
        return ''
    host = (parsed.netloc or '').strip()
    if not host:
        return ''
    host = host.split('@')[-1]
    if ':' in host:
        host = host.split(':', 1)[0]
    return host


# --- Ensure indexes for code_snippets once per process ---
_code_snippets_indexes_ready = False

def ensure_code_snippets_indexes() -> None:
    """יוצר אינדקסים קריטיים עבור אוסף code_snippets פעם אחת בתהליך.

    אינדקסים:
    - (user_id, created_at)
    - (user_id, programming_language)
    - (user_id, tags)
    - (user_id, is_favorite)
    - Text index על (file_name, description, tags) – אם אין כבר.
    """
    global _code_snippets_indexes_ready
    if _code_snippets_indexes_ready:
        return
    _start = _time.perf_counter()
    _did_work = False
    try:
        # השתמש ב-db גלובלי אם כבר מאותחל; אל תקרא get_db() כדי להימנע מ-deadlock בזמן אתחול
        _db = db if db is not None else None
        if _db is None:
            return
        _did_work = True
        coll = _db.code_snippets
        try:
            from pymongo import ASCENDING, DESCENDING
            # זוגות פשוטים
            try:
                coll.create_index([('user_id', ASCENDING), ('created_at', DESCENDING)], name='user_created_at', background=True)
            except Exception:
                pass
            try:
                coll.create_index([('user_id', ASCENDING), ('programming_language', ASCENDING)], name='user_lang', background=True)
            except Exception:
                pass
            try:
                coll.create_index([('user_id', ASCENDING), ('tags', ASCENDING)], name='user_tags', background=True)
            except Exception:
                pass
            try:
                coll.create_index([('user_id', ASCENDING), ('is_favorite', ASCENDING)], name='user_favorite', background=True)
            except Exception:
                pass
            # אינדקסים לשדות מטא חדשים (מסייעים לפילטרים/מיונים עתידיים כמו min_size/max_size)
            try:
                coll.create_index([('user_id', ASCENDING), ('file_size', ASCENDING)], name='user_file_size', background=True)
            except Exception:
                pass
            try:
                coll.create_index([('user_id', ASCENDING), ('lines_count', ASCENDING)], name='user_lines_count', background=True)
            except Exception:
                pass
            # אינדקסים לתמיכה ב-"גרסה אחרונה לכל file_name" (פייפליינים עם sort+group)
            try:
                coll.create_index(
                    [('user_id', ASCENDING), ('file_name', ASCENDING), ('version', DESCENDING)],
                    name='user_file_version_desc',
                    background=True,
                )
            except Exception:
                pass
            # אינדקסים למיונים נפוצים במסכי רשימות
            try:
                coll.create_index([('user_id', ASCENDING), ('updated_at', DESCENDING)], name='user_updated_at', background=True)
            except Exception:
                pass
            try:
                coll.create_index(
                    [('user_id', ASCENDING), ('is_favorite', ASCENDING), ('favorited_at', DESCENDING)],
                    name='user_favorite_favorited_at',
                    background=True,
                )
            except Exception:
                pass
            try:
                # Pinned files (Dashboard): ensure correct index by name.
                # If an older deployment created this index name with a different key order,
                # drop+recreate best-effort to avoid silently keeping a suboptimal index.
                desired_name = 'user_pinned_pin_order_idx'
                desired_keys = [
                    ('user_id', ASCENDING),
                    ('is_active', ASCENDING),
                    ('is_pinned', ASCENDING),
                    ('pin_order', ASCENDING),
                    ('pinned_at', DESCENDING),
                ]
                try:
                    info = coll.index_information() or {}
                    meta = info.get(desired_name) if isinstance(info, dict) else None
                    existing_key = meta.get('key') if isinstance(meta, dict) else None
                    if existing_key and existing_key != desired_keys:
                        try:
                            coll.drop_index(desired_name)
                        except Exception:
                            pass
                except Exception:
                    pass
                coll.create_index(desired_keys, name=desired_name, background=True)
            except Exception:
                pass

            # Text index – רק אם לא קיים כבר אינדקס מסוג text
            try:
                has_text = False
                try:
                    for ix in coll.list_indexes():
                        for k, spec in ix.to_dict().get('key', {}).items():
                            if str(spec).lower() == 'text':
                                has_text = True
                                break
                        if has_text:
                            break
                except Exception:
                    # Fallback ל-index_information()
                    try:
                        for _name, info in (coll.index_information() or {}).items():
                            key = info.get('key') or []
                            for pair in key:
                                if isinstance(pair, (list, tuple)) and len(pair) >= 2 and str(pair[1]).lower() == 'text':
                                    has_text = True
                                    break
                            if has_text:
                                break
                    except Exception:
                        has_text = False
                if not has_text:
                    coll.create_index([
                        ('file_name', 'text'),
                        ('description', 'text'),
                        ('tags', 'text'),
                    ], name='text_file_desc_tags', background=True)
            except Exception:
                pass
        except Exception:
            # אם pymongo לא נטען/סביבת Docs – לא נכשיל
            pass
        _code_snippets_indexes_ready = True
    except Exception:
        # אין להפיל את האפליקציה במקרה של בעיית DB בתחילת חיים
        pass
    finally:
        if _did_work:
            try:
                _record_startup_metric('indexes_code', max(0.0, float(_time.perf_counter() - _start)), accumulate=True)
            except Exception:
                pass

# (הוסר שימוש ב-before_first_request; ראה הקריאה בתוך get_db למניעת שגיאה בפלאסק 3)


# --- Cursor encoding helpers for pagination ---
def _encode_cursor(created_at: datetime, oid: ObjectId) -> str:
    try:
        dt = created_at if isinstance(created_at, datetime) else _safe_dt_from_doc(created_at)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ts = int(dt.timestamp())
    except Exception:
        ts = int(time.time())
    try:
        raw = json.dumps({'t': ts, 'id': str(oid)}, separators=(',', ':'), sort_keys=True).encode('utf-8')
        return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')
    except Exception:
        return ''


def _decode_cursor(cursor: str) -> tuple[datetime | None, ObjectId | None]:
    if not cursor:
        return (None, None)
    try:
        padding = '=' * (-len(cursor) % 4)
        data = base64.urlsafe_b64decode((cursor + padding).encode('ascii'))
        obj = json.loads(data.decode('utf-8'))
        ts = int(obj.get('t'))
        oid_str = str(obj.get('id') or '')
        last_dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        last_oid = ObjectId(oid_str) if oid_str else None
        return (last_dt, last_oid)
    except Exception:
        return (None, None)

# --- Simple in-process cache for external uptime calls ---
_uptime_cache_lock = threading.Lock()
_uptime_cache: Dict[str, Any] = {
    'data': None,
    'provider': None,
    'fetched_at': 0.0,
}

def _get_uptime_cached() -> Optional[Dict[str, Any]]:
    now_ts = time.time()
    with _uptime_cache_lock:
        data = _uptime_cache.get('data')
        ts = float(_uptime_cache.get('fetched_at') or 0)
        if data and (now_ts - ts) < UPTIME_CACHE_TTL_SECONDS:
            return data
    return None

def _set_uptime_cache(payload: Dict[str, Any]) -> None:
    with _uptime_cache_lock:
        _uptime_cache['data'] = payload
        _uptime_cache['provider'] = UPTIME_PROVIDER
        _uptime_cache['fetched_at'] = time.time()

def _fetch_uptime_from_betteruptime() -> Optional[Dict[str, Any]]:
    if not (UPTIME_API_KEY and UPTIME_MONITOR_ID):
        return None
    try:
        # SLA endpoint per issue suggestion
        url = f'https://uptime.betterstack.com/api/v2/monitors/{UPTIME_MONITOR_ID}/sla'
        headers = {'Authorization': f'Bearer {UPTIME_API_KEY}'}
        resp = http_request('GET', url, headers=headers, timeout=8)
        if resp.status_code != 200:
            return None
        body = resp.json() if resp.content else {}
        # Normalize output
        availability = None
        try:
            availability = float(((body or {}).get('data') or {}).get('availability') or 0)
        except Exception:
            availability = None
        result = {
            'provider': 'betteruptime',
            'uptime_percentage': round(availability, 2) if isinstance(availability, (int, float)) else None,
            'raw': body,
            'status_url': UPTIME_STATUS_URL or None,
        }
        return result
    except Exception:
        return None

def _fetch_uptime_from_uptimerobot() -> Optional[Dict[str, Any]]:
    """Fetch uptime from UptimeRobot.

    Notes:
    - UptimeRobot v2 מחזיר שדה custom_uptime_ratios (לא ranges) כשמבקשים יחסי זמינות
      עבור X ימים אחרונים. ערך '1' משמע 24 שעות אחרונות.
    - נתמוך גם ב-custom_uptime_ranges אם יוחזר (תאימות עתידית/ישנה).
    """
    if not UPTIME_API_KEY:
        return None
    try:
        url = 'https://api.uptimerobot.com/v2/getMonitors'
        payload = {
            'api_key': UPTIME_API_KEY,
            # יחס זמינות ל-1 יום (24 שעות)
            'custom_uptime_ratios': '1',
            'format': 'json',
        }
        # אם זה לא מפתח monitor‑specific (שמתחיל ב-'m'), ונמסר מזהה monitor – נשלח אותו
        try:
            api_key_is_monitor_specific = str(UPTIME_API_KEY).strip().lower().startswith('m')
        except Exception:
            api_key_is_monitor_specific = False
        if UPTIME_MONITOR_ID and not api_key_is_monitor_specific:
            payload['monitors'] = UPTIME_MONITOR_ID
        # שמירה על זמן תגובה קצר בעמוד הבית – timeout אגרסיבי כדי לא לחסום את ה-WSGI
        resp = http_request('POST', url, data=payload, timeout=3)
        if resp.status_code != 200:
            return None
        body = resp.json() if resp.content else {}
        monitors = (body or {}).get('monitors') or []
        uptime_percentage = None
        if (body or {}).get('stat') == 'fail':
            return None
        if monitors:
            # נסה את כל הוריאציות הידועות
            val = (
                monitors[0].get('custom_uptime_ratio') or
                monitors[0].get('custom_uptime_ratios') or
                monitors[0].get('custom_uptime_range') or
                monitors[0].get('custom_uptime_ranges')
            )
            try:
                if isinstance(val, str):
                    # custom_uptime_ratios יכול להיות "99.99" או "99.99-..." – ניקח את הראשון
                    first = val.split('-')[0].strip()
                    uptime_percentage = round(float(first), 2)
                elif isinstance(val, (int, float)):
                    uptime_percentage = round(float(val), 2)
            except Exception:
                uptime_percentage = None
        return {
            'provider': 'uptimerobot',
            'uptime_percentage': uptime_percentage,
            'raw': body,
            'status_url': UPTIME_STATUS_URL or None,
        }
    except Exception:
        return None

def fetch_external_uptime() -> Optional[Dict[str, Any]]:
    """Fetch uptime according to configured provider with basic caching."""
    # Return from cache if fresh
    cached = _get_uptime_cached()
    if cached is not None:
        return cached
    result: Optional[Dict[str, Any]] = None
    provider = (UPTIME_PROVIDER or '').strip().lower()
    if provider == 'betteruptime':
        result = _fetch_uptime_from_betteruptime()
    elif provider == 'uptimerobot':
        result = _fetch_uptime_from_uptimerobot()
    elif provider in {'statuscake', 'pingdom'}:
        # Not implemented: fall back to None to avoid errors
        result = None
    if result is not None:
        _set_uptime_cache(result)
    return result


@lru_cache(maxsize=1)
def _load_user_guide_markdown() -> Optional[Tuple[str, datetime]]:
    """טוען את קובץ המדריך המקומי ומחזיר את התוכן והזמן האחרון שבו עודכן."""
    try:
        content = USER_GUIDE_PATH.read_text(encoding='utf-8')
    except FileNotFoundError:
        try:
            logger.warning("USER_GUIDE markdown file missing", extra={'path': str(USER_GUIDE_PATH)})
        except Exception:
            pass
        return None
    except Exception:
        try:
            logger.exception("Failed reading USER_GUIDE markdown", extra={'path': str(USER_GUIDE_PATH)})
        except Exception:
            pass
        return None
    try:
        updated_at = datetime.fromtimestamp(USER_GUIDE_PATH.stat().st_mtime, timezone.utc)
    except Exception:
        updated_at = datetime.now(timezone.utc)
    return content, updated_at


def _get_builtin_share_doc(share_id: str) -> Optional[Dict[str, Any]]:
    """בניית מסמך שיתוף מובנה מהמדריך המקומי (למזהי welcome)."""
    if not share_id or share_id not in WELCOME_GUIDE_SHARE_ALIASES:
        return None
    loaded = _load_user_guide_markdown()
    if not loaded:
        return None
    code, updated_at = loaded
    return {
        'share_id': share_id,
        'file_name': WELCOME_GUIDE_FILE_NAME,
        'code': code,
        'language': 'markdown',
        'description': WELCOME_GUIDE_DESCRIPTION,
        'created_at': updated_at,
        'updated_at': updated_at,
        'views': 0,
        'is_builtin': True,
    }


def get_internal_share(share_id: str, *, count_view: bool = True) -> Optional[Dict[str, Any]]:
    """שליפת שיתוף פנימי מה-DB (internal_shares) עם בדיקת תוקף — המסמך המלא, כולל ``code``.

    **שיתוף הוא תצוגה של קובץ בודד, ולכן התוכן המלא נמשך תמיד.** זה המקרה
    שכלל ה-Smart Projection ב-CLAUDE.md מחריג במפורש ("משיכת תוכן מלא ...
    עבור צפייה או עריכה של קובץ בודד"). מ-#2235 ועד התיקון הזה העמוד הציבורי
    קרא את המסמך בלי ``code`` והציג רק את תחילת הקובץ, ושיתוף שנוצר בבוט —
    שנשמר בלי תצוגה מקדימה — הוצג ריק.

    ``count_view=False`` — בלי ``$inc`` על ``views``: לבקשה שהיא חלק מצפייה שכבר נספרה. המסגרת של תצוגת הדפדפן
    הציבורית (``public_share_raw_html``) נטענת מתוך ``/share/<id>?view=html``, שכבר ספר את הכניסה, ונטענת שוב בכל
    הדלקה וכיבוי של "אפשר JS".
    """
    builtin_doc = _get_builtin_share_doc(share_id)
    if builtin_doc:
        return builtin_doc
    try:
        db = get_db()
        coll = db.internal_shares
        doc = coll.find_one({"share_id": share_id})
        if not doc:
            return None
        # TTL אמור לטפל במחיקה, אבל אם עדיין לא נמחק — נבדוק תוקף ידנית באופן חסין tz
        exp = doc.get("expires_at")
        if isinstance(exp, datetime):
            exp_aware = exp if exp.tzinfo is not None else exp.replace(tzinfo=timezone.utc)
            now_utc = datetime.now(timezone.utc)
            if exp_aware < now_utc:
                return None
        elif isinstance(exp, str):
            try:
                exp_dt = datetime.fromisoformat(exp)
                exp_aware = exp_dt if exp_dt.tzinfo is not None else exp_dt.replace(tzinfo=timezone.utc)
                if exp_aware < datetime.now(timezone.utc):
                    return None
            except Exception:
                pass
        if count_view:
            try:
                coll.update_one({"_id": doc["_id"]}, {"$inc": {"views": 1}})
            except Exception:
                # מונה הצפיות אינו מוצג בשום מסך, ואינו שווה עמוד שיתוף שנכשל: כשל בכתיבה שלו אינו משנה דבר שמישהו רואה.
                pass
        return doc
    except Exception as e:
        logger.exception("Error fetching internal share")
        return None


def _shared_code_or_none(doc: Dict[str, Any]) -> Optional[str]:
    """התוכן שעמוד שיתוף ציבורי מציג, או ``None`` כשאין בשיתוף תוכן להציג.

    ``None`` מוביל ל-404 אצל הקוראים (``public_share``, ``public_reader_mode``),
    ולא לעמוד ריק: עמוד ריק עם 200 נראה בדיוק כמו קובץ ריק, וזה מה שהסתיר את
    שיתופי הבוט שהוצגו ריקים מ-#2235. המקרה הצפוי היחיד הוא שיתוף שנוצר לפני
    שהשיתוף התחיל לשמור את התוכן המלא, ולכן הוא נספר באירוע
    ``share_without_content`` — בלי ``share_id``, שהוא הטוקן שפותח את הקישור.
    קובץ ריק (``""``) הוא תוכן תקין ומוצג כמו שהוא.
    """
    code = doc.get('code')
    if isinstance(code, str):
        return code
    emit_event(
        'share_without_content',
        severity='warn',
        code_type=type(code).__name__,
        has_source_file=bool(doc.get('source_file_id')),
    )
    return None

# Telegram Login Widget Verification
def verify_telegram_auth(auth_data: Dict[str, Any]) -> bool:
    """מאמת את הנתונים מ-Telegram Login Widget

    DEPRECATED: Use webapp.routes.auth_routes._verify_telegram_auth instead.
    That version has better error handling for missing BOT_TOKEN.
    This function will be removed when route migration is complete.
    """
    check_hash = auth_data.get('hash')
    if not check_hash:
        return False
    
    # יצירת data-check-string
    data_items = []
    for key, value in sorted(auth_data.items()):
        if key != 'hash':
            data_items.append(f"{key}={value}")
    
    data_check_string = '\n'.join(data_items)
    
    # חישוב hash
    secret_key = hashlib.sha256(BOT_TOKEN.encode()).digest()
    calculated_hash = hmac.new(
        secret_key,
        data_check_string.encode(),
        hashlib.sha256
    ).hexdigest()
    
    # בדיקת תוקף
    if calculated_hash != check_hash:
        return False
    
    # בדיקת זמן (עד שעה מהחתימה)
    auth_date = int(auth_data.get('auth_date', 0))
    if (time.time() - auth_date) > 3600:
        return False
    
    return True

def login_required(f):
    """דקורטור לבדיקת התחברות"""
    try:
        is_async = asyncio.iscoroutinefunction(f)  # type: ignore[attr-defined]
    except Exception:
        is_async = False

    if is_async:
        @wraps(f)
        async def decorated_function(*args, **kwargs):
            if 'user_id' not in session:
                try:
                    wants_json = (
                        (request.path or '').startswith('/api/') or
                        ('application/json' in (request.headers.get('Accept') or ''))
                    )
                except Exception:
                    wants_json = False
                if wants_json:
                    return jsonify({'error': 'נדרש להתחבר'}), 401
                next_url = request.full_path if request.query_string else request.path
                return redirect(url_for('auth.login', next=next_url))
            return await f(*args, **kwargs)
        return decorated_function

    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            # אם זו בקשת API או שהלקוח מצפה ל-JSON – נחזיר 401 JSON כדי שה-frontend יפנה ל-/login
            try:
                wants_json = (
                    (request.path or '').startswith('/api/') or
                    ('application/json' in (request.headers.get('Accept') or ''))
                )
            except Exception:
                wants_json = False
            if wants_json:
                return jsonify({'error': 'נדרש להתחבר'}), 401
            # אחרת: הפניה רגילה לעמוד ההתחברות, עם next לחזרה
            next_url = request.full_path if request.query_string else request.path
            return redirect(url_for('auth.login', next=next_url))
        return f(*args, **kwargs)
    return decorated_function


def get_current_user_id() -> Optional[int]:
    """פונקציה תואמת-מדריך להחזרת מזהה משתמש נוכחי (או None אם לא מחובר)."""
    try:
        uid = session.get('user_id')
        if uid is None:
            return None
        return int(uid)
    except Exception:
        return None


# --- Compare API - API להשוואת קבצים (לפי המדריך) ---
compare_bp = Blueprint('compare', __name__, url_prefix='/api/compare')


def _default_compare_pair(versions, fallback: int):
    """שתי הגרסאות שמוצגות כשלא ביקשו אחרות — כלל אחד לעמוד ול-API.

    **נגזר מהקבוצה ולא מחשבון.** ``current_version - 1`` מניח שהמספור
    רציף, והוא אינו: העברה לסל ואז שמירה מחדש משאירה את הגרסאות
    הישנות לא פעילות ויוצרת מספר חדש, ומחיקת גרסה בודדת מייצרת חור
    באמצע. עבור ``{2, 7, 9}`` החשבון נותן 8, שאינה קיימת — הדיף חוזר
    400 והרשימה הנפתחת מסמנת משהו אחר.

    הפונקציה טהורה ומקבלת מספרים, כי לשני הקוראים יש מקור אחר: העמוד
    כבר מחזיק את כל הרשימה, וה-API שולף רק את שתי העליונות. מה שאסור
    שיהיה שונה הוא **הכלל**, לא הדרך להשיג את הנתונים.
    """
    ordered = sorted({v for v in versions if v is not None}, reverse=True)
    if not ordered:
        return max(1, fallback - 1), fallback
    right = ordered[0]
    left = ordered[1] if len(ordered) > 1 else right
    return left, right


def _compare_version_arg(
    name: str,
    default: int,
    available: Optional[set] = None,
) -> Tuple[Optional[int], Optional[str]]:
    """קריאת ``left``/``right`` מהכתובת — כלל אחד לעמוד ול-API.

    ``request.args.get(name, type=int, default=...)`` נראה כמו אימות
    ואינו כזה: ב-Flask המרה כושלת מחזירה את ברירת המחדל **בשקט**,
    כלומר ``?left=abc`` הציג דיף של גרסה אחרת בלי לומר דבר. מספר גרסה
    שהגיע מהכתובת הוא טקסט של מישהו, לא נתון.

    ``available`` נמסר רק כשקבוצת הגרסאות כבר בידי הקורא (העמוד שולף
    אותה ממילא). ה-API אינו שולף רשימה רק כדי לאמת — שם הקיום נבדק
    ממילא ב-``diff_service.compare_versions``, שמחזיר ``None`` כשאחד
    הצדדים חסר.

    מחזיר ``(value, error)``: בדיוק אחד מהם אינו ``None``.
    """
    raw = request.args.get(name)
    if raw is None or raw == '':
        return default, None
    value = normalized_version(raw)
    if value is None:
        return None, f"פרמטר {name} אינו מספר גרסה תקין"
    if available is not None and value not in available:
        return None, f"גרסה {value} אינה קיימת לקובץ הזה"
    return value, None


@compare_bp.route('/versions/<file_id>', methods=['GET'])
def compare_versions(file_id: str):
    """
    השוואה בין גרסאות של קובץ.

    Query params:
        - left: מספר גרסה שמאלית (ברירת מחדל: גרסה אחרונה - 1)
        - right: מספר גרסה ימנית (ברירת מחדל: גרסה אחרונה)

    Returns:
        JSON עם תוצאת ההשוואה
    """
    user_id = get_current_user_id()
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    from database import db as _db
    db = _db

    # קבלת הקובץ לפי ID
    file_doc = db.get_file_by_id(file_id)
    if not file_doc:
        return jsonify({"error": "File not found"}), 404

    if file_doc.get("user_id") != user_id:
        return jsonify({"error": "Forbidden"}), 403

    file_name = file_doc.get("file_name")

    # "הגרסה הנוכחית" היא של **הקובץ**, לא של המסמך שב-URL: ``file_id``
    # יכול להיות ה-``_id`` של גרסה ישנה, כי כל גרסה היא מסמך משלה. בלי
    # זה, בקשה בלי פרמטרים על מזהה של גרסה ישנה הייתה מחזירה דיף אחר
    # מזה שהעמוד מציג על אותו קובץ — אותה שאלה, שתי תשובות.
    #
    # **והשאילתה רצה רק כשצריך אותה.** ``current_version`` משמש אך ורק
    # כברירת מחדל לפרמטר חסר, והממשק שולח תמיד את שניהם; שליפה בכל
    # בקשה הייתה עבודה שאיש לא קורא את תוצאתה.
    current_version = normalized_version(file_doc.get("version")) or 1
    default_left, default_right = max(1, current_version - 1), current_version
    if not request.args.get('left') or not request.args.get('right'):
        # **שתיים, לא אחת.** ברירת המחדל היא זוג, ו"הגרסה שלפני" אינה
        # ``האחרונה - 1`` כשהמספור אינו רציף. ההיטלה היא ``version``
        # בלבד ו-``limit(2)`` — עדיין שאילתה אחת על אותו אינדקס.
        try:
            top = list(
                get_db().code_snippets.find(
                    {"user_id": user_id, "file_name": file_name, "is_active": True},
                    {"version": 1},
                    sort=[("version", DESCENDING)],
                ).limit(2)
            )
        except Exception:
            logger.warning("could not resolve the compare defaults",
                           extra={"file_name": file_name}, exc_info=True)
            top = []
        if top:
            default_left, default_right = _default_compare_pair(
                (normalized_version(d.get("version")) for d in top), current_version
            )

    # קבלת פרמטרים
    version_left, err_left = _compare_version_arg('left', default_left)
    version_right, err_right = _compare_version_arg('right', default_right)
    error = err_left or err_right
    if error:
        return jsonify({"error": error}), 400

    # חישוב ההשוואה
    diff_service = get_diff_service(db)
    result = diff_service.compare_versions(user_id, file_name, version_left, version_right)

    if not result:
        return jsonify({
            "error": f"אחת מהגרסאות אינה קיימת לקובץ הזה ({version_left} או {version_right})"
        }), 400

    return jsonify(result.to_dict())


@compare_bp.route('/files', methods=['POST'])
def compare_files():
    """
    השוואה בין שני קבצים שונים.

    Body (JSON):
        - left_file_id: מזהה קובץ שמאלי
        - right_file_id: מזהה קובץ ימני

    Returns:
        JSON עם תוצאת ההשוואה
    """
    user_id = get_current_user_id()
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json() or {}
    left_id = data.get('left_file_id')
    right_id = data.get('right_file_id')

    if not left_id or not right_id:
        return jsonify({"error": "Missing file IDs"}), 400

    from database import db as _db
    db = _db

    diff_service = get_diff_service(db)
    result = diff_service.compare_files(user_id, left_id, right_id)

    if not result:
        return jsonify({"error": "Could not compare files"}), 400

    return jsonify(result.to_dict())


@compare_bp.route('/diff', methods=['POST'])
def compare_raw():
    """
    השוואה בין שני טקסטים גולמיים.

    Body (JSON):
        - left_content: תוכן שמאלי
        - right_content: תוכן ימני

    Returns:
        JSON עם תוצאת ההשוואה
    """
    user_id = get_current_user_id()
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json() or {}
    left_content = data.get('left_content', '')
    right_content = data.get('right_content', '')

    diff_service = get_diff_service()
    result = diff_service.compute_diff(left_content, right_content)

    return jsonify(result.to_dict())


app.register_blueprint(compare_bp)

# before_request: אם אין סשן אבל יש cookie "remember_me" תקף — נבצע התחברות שקופה
@app.before_request
def try_persistent_login():
    if request.endpoint in VISITOR_INDEPENDENT_ENDPOINTS:
        return
    try:
        if 'user_id' in session:
            return
        token = request.cookies.get(REMEMBER_COOKIE_NAME)
        if not token:
            return
        db = get_db()
        doc = db.remember_tokens.find_one({
            'token': token
        })
        if not doc:
            return
        # בדיקת תוקף
        exp = doc.get('expires_at')
        now = datetime.now(timezone.utc)
        if isinstance(exp, datetime):
            if exp < now:
                return
        else:
            try:
                if datetime.fromisoformat(str(exp)) < now:
                    return
            except Exception:
                return
        # שחזור סשן בסיסי
        user_id = int(doc.get('user_id'))
        user = db.users.find_one({'user_id': user_id}) or {}
        session['user_id'] = user_id
        session['user_data'] = {
            'id': user_id,
            'first_name': user.get('first_name', ''),
            'last_name': user.get('last_name', ''),
            'username': user.get('username', ''),
            'photo_url': '',
            'is_admin': is_admin(user_id),
            'is_premium': is_premium(user_id),
        }
        session.permanent = True
    except Exception:
        # אל תכשיל בקשות בגלל כשל חיבור/פרסר
        pass


# --- Queue delay (request queueing) instrumentation ---
_QUEUE_DELAY_HEADERS = ("X-Queue-Start", "X-Request-Start")
_QUEUE_DELAY_EPOCH_RE = re.compile(r"(-?\d+(?:\.\d+)?)")


def _queue_delay_warn_threshold_ms() -> int:
    try:
        return max(0, int(float(os.getenv("QUEUE_DELAY_WARN_MS", "500") or 500)))
    except Exception:
        return 500


def _parse_request_start_to_epoch_seconds(raw: str | None) -> float | None:
    """Parse ingress timestamp headers into epoch seconds (best-effort)."""
    try:
        text = str(raw or "").strip()
    except Exception:
        return None
    if not text:
        return None
    if text.lower().startswith("t="):
        text = text.split("=", 1)[1].strip()
    m = _QUEUE_DELAY_EPOCH_RE.search(text)
    if not m:
        return None
    token = m.group(1)
    if not token:
        return None
    if "." in token:
        try:
            value = float(token)
        except Exception:
            return None
        return value if value > 0 else None
    try:
        value_int = int(token)
    except Exception:
        return None
    if value_int <= 0:
        return None
    digits = len(token.lstrip("+-"))
    if digits <= 10:
        return float(value_int)
    if digits <= 13:
        return float(value_int) / 1_000.0
    if digits <= 16:
        return float(value_int) / 1_000_000.0
    return float(value_int) / 1_000_000_000.0


def _compute_queue_delay_ms(headers, *, now_epoch_seconds: float) -> tuple[int, str | None]:
    for header_name in _QUEUE_DELAY_HEADERS:
        try:
            raw = headers.get(header_name)
        except Exception:
            raw = None
        if not raw:
            continue
        ts = _parse_request_start_to_epoch_seconds(raw)
        if ts is None:
            continue
        try:
            delay_ms = int(round(max(0.0, float(now_epoch_seconds - float(ts)) * 1000.0)))
        except Exception:
            delay_ms = 0
        return delay_ms, header_name
    return 0, None


def _bind_queue_delay_context(queue_delay_ms: int, source_header: str | None) -> None:
    """Bind queue delay to structlog contextvars (best-effort)."""
    try:
        import structlog  # type: ignore

        payload: Dict[str, Any] = {"queue_delay": int(queue_delay_ms)}
        if source_header:
            payload["queue_delay_source"] = str(source_header)
        structlog.contextvars.bind_contextvars(**payload)
    except Exception:
        return


@app.before_request
def _correlation_bind():
    """Bind a short request_id to structlog context and store for response header."""
    try:
        # Queue delay must be captured as early as possible (before business logic).
        try:
            now_epoch = float(time.time())
            q_ms, q_src = _compute_queue_delay_ms(request.headers, now_epoch_seconds=now_epoch)
            setattr(g, "_queue_delay_ms", int(q_ms))
            setattr(g, "_queue_delay_source", q_src)
            _bind_queue_delay_context(int(q_ms), q_src)
        except Exception:
            setattr(g, "_queue_delay_ms", 0)
            setattr(g, "_queue_delay_source", None)

        try:
            incoming = str(request.headers.get("X-Request-ID", "")).strip()
        except Exception:
            incoming = ""
        rid = incoming or (_gen_rid() or "")
        if rid:
            try:
                _bind_rid(rid)
            except Exception:
                pass
            try:
                # attach to request for after_request header
                setattr(request, "_req_id", rid)
            except Exception:
                pass
            try:
                set_current_span_attributes({"request_id": rid})
            except Exception:
                pass
        try:
            uid = session.get("user_id") if "user_id" in session else None
        except Exception:
            uid = None
        try:
            bind_user_context(user_id=uid)
        except Exception:
            pass
        try:
            ctx = get_observability_context() or {}
        except Exception:
            ctx = {}
        try:
            updates: Dict[str, Any] = {}
            if isinstance(ctx, dict):
                if ctx.get("user_id"):
                    updates["user_id_hash"] = ctx["user_id"]
                if ctx.get("chat_id"):
                    updates["chat_id_hash"] = ctx["chat_id"]
            if updates:
                set_current_span_attributes(updates)
        except Exception:
            pass
        try:
            method = getattr(request, "method", "") or ""
            endpoint = getattr(request, "endpoint", "") or ""
            path_hint = getattr(request, "path", "") or ""
            identifier = endpoint or path_hint
            if identifier:
                cmd = f"webapp:{method.upper()}:{identifier}" if method else f"webapp:{identifier}"
                bind_command(cmd)
                try:
                    set_current_span_attributes({"command": cmd})
                except Exception:
                    pass
        except Exception:
            pass
    except Exception:
        pass


@app.after_request
def _add_request_id_header(resp):
    try:
        rid = getattr(request, "_req_id", "")
        if rid:
            resp.headers["X-Request-ID"] = rid
    except Exception:
        pass
    return resp


@app.before_request
def _metrics_start_timer():  # minimal, best-effort
    try:
        request._metrics_start = _time.perf_counter( )
        setattr(g, "_otel_cache_hit", None)
        note_request_started()
    except Exception:
        pass


@app.after_request
def _metrics_after(resp):
    try:
        start = float(getattr(request, "_metrics_start", 0.0) or 0.0)
        if start:
            dur = max(0.0, float(_time.perf_counter() - start))
            status = int(getattr(resp, "status_code", 0) or 0)
            endpoint = getattr(request, "endpoint", None)
            path_label = getattr(request, "path", "")
            method_label = getattr(request, "method", "GET")
            handler_label = endpoint or path_label
            cache_flag = getattr(g, "_otel_cache_hit", None)
            record_request_outcome(
                status,
                dur,
                source="webapp",
                handler=handler_label,
                method=method_label,
                path=path_label,
                cache_hit=cache_flag,
            )
            # חשוב: /triage משתמש ב-alert_manager. בפועל ייתכן שהמודול metrics (או ה-bridge שלו)
            # לא מזין את alert_manager בסביבה מסוימת, ולכן כאן אנחנו מדווחים תמיד (best-effort).
            # כדי למנוע רעש, אנחנו עדיין מסננים נתיבים סטטיים/בריאות כאשר הבקשה "ok".
            try:
                from alert_manager import note_request as _am_note_request  # type: ignore

                # דילוג על רעש (סטטי/בריאות) רק כשהבקשה "ok". שגיאות עדיין נרשמות.
                try:
                    p = str(path_label or "")
                except Exception:
                    p = ""
                is_static = p.startswith("/static/")
                silent_paths = {"/metrics", "/health", "/healthz", "/favicon.ico"}
                is_silent_ok = (p in silent_paths) and int(status) < 400
                if (not is_static) or int(status) >= 400:
                    if not is_silent_ok:
                        ctx: Dict[str, Any] = {
                            "path": p,
                            "method": str(method_label or ""),
                        }
                        try:
                            if endpoint:
                                ctx["endpoint"] = str(endpoint)
                        except Exception:
                            pass
                        try:
                            rid = getattr(request, "_req_id", None)
                            if rid:
                                ctx["request_id"] = str(rid)
                        except Exception:
                            pass
                        try:
                            q_ms = int(getattr(g, "_queue_delay_ms", 0) or 0)
                        except Exception:
                            q_ms = 0
                        if q_ms > 0:
                            ctx["queue_delay_ms"] = int(q_ms)
                        ctx = {k: v for k, v in (ctx or {}).items() if v not in (None, "", {})}
                        _am_note_request(int(status), float(dur), source="internal", context=(ctx or None))
            except Exception:
                pass
            try:
                method = getattr(request, "method", "GET")
                record_http_request(method, endpoint, status, dur, path=path_label)
            except Exception:
                pass
            # Queue delay instrumentation (best-effort)
            try:
                q_ms = int(getattr(g, "_queue_delay_ms", 0) or 0)
            except Exception:
                q_ms = 0
            try:
                q_src = getattr(g, "_queue_delay_source", None)
            except Exception:
                q_src = None
            try:
                record_request_queue_delay(method_label, endpoint, float(q_ms) / 1000.0)
            except Exception:
                pass
            try:
                # Silence noisy monitoring endpoints when request is "ok".
                # - For health/metrics: skip only successes (<400) but keep 4xx/5xx.
                # - For favicon: also skip 404/4xx noise, keep 5xx.
                # - For root availability probes: skip HEAD / when "ok" (<400), but keep 4xx/5xx.
                silent_paths = {"/metrics", "/health", "/healthz", "/favicon.ico"}
                is_silent_path = path_label in silent_paths
                is_root_check = (path_label == "/" and str(method_label).upper() == "HEAD")
                should_silence = False
                if is_silent_path or is_root_check:
                    ok_threshold = 500 if path_label == "/favicon.ico" else 400
                    should_silence = int(status) < int(ok_threshold)
                if not should_silence:
                    rid = getattr(request, "_req_id", "") or ""
                    access_fields: Dict[str, Any] = {
                        "request_id": str(rid),
                        "method": method_label,
                        "path": path_label,
                        "handler": handler_label,
                        "status_code": int(status),
                        "duration_ms": int(float(dur) * 1000),
                        "queue_delay": int(q_ms),
                    }
                    if q_src:
                        access_fields["queue_delay_source"] = str(q_src)
                    emit_event("access_logs", severity="info", **access_fields)
            except Exception:
                pass
            try:
                threshold = _queue_delay_warn_threshold_ms()
                if threshold > 0 and int(q_ms) >= int(threshold):
                    warn_fields: Dict[str, Any] = {
                        "request_id": str(getattr(request, "_req_id", "") or ""),
                        "queue_delay": int(q_ms),
                        "threshold_ms": int(threshold),
                        "method": method_label,
                        "path": path_label,
                        "handler": handler_label,
                    }
                    if q_src:
                        warn_fields["queue_delay_source"] = str(q_src)
                    emit_event("queue_delay_high", severity="warning", **warn_fields)
            except Exception:
                pass
            # מדידת זמן "בקשה ראשונה" מול זמן אתחול התהליך
            try:
                global _FIRST_REQUEST_RECORDED
                if not _FIRST_REQUEST_RECORDED:
                    with _FIRST_REQUEST_LOCK:
                        if not _FIRST_REQUEST_RECORDED:
                            note_first_request_latency()
                            _FIRST_REQUEST_RECORDED = True
            except Exception:
                pass
    except Exception:
        pass
    return resp


@app.after_request
def _impersonation_action_event(resp):
    try:
        method = str(getattr(request, "method", "") or "").upper()
        if method in ("GET", "HEAD", "OPTIONS"):
            return resp
        if not is_impersonating_safe():
            return resp
        endpoint = getattr(request, "endpoint", None) or getattr(request, "path", "") or "unknown"
        target_id = None
        try:
            view_args = getattr(request, "view_args", None) or {}
            for key in ("file_id", "id", "snippet_id", "collection_id", "share_id"):
                if key in view_args:
                    target_id = view_args.get(key)
                    break
        except Exception:
            target_id = None
        emit_event(
            "action_performed_while_impersonating",
            severity="info",
            user_id=session.get("user_id"),
            action=endpoint,
            target_id=target_id,
        )
    except Exception:
        pass
    return resp


@app.teardown_request
def _metrics_teardown(_exc):
    try:
        note_request_finished()
    except Exception:
        pass


@app.after_request
def _otel_record_response(resp):
    try:
        setattr(g, "_otel_response_status", int(getattr(resp, "status_code", 0) or 0))
    except Exception:
        setattr(g, "_otel_response_status", None)
    span = getattr(g, "_otel_span", None)
    if span is not None:
        try:
            span.set_attribute("http.status_code", int(getattr(resp, "status_code", 0) or 0))  # type: ignore[attr-defined]
        except Exception:
            pass
        try:
            cache_hit_flag = getattr(g, "_otel_cache_hit", None)
            if cache_hit_flag is not None:
                span.set_attribute("cache_hit", bool(cache_hit_flag))  # type: ignore[attr-defined]
        except Exception:
            pass
        try:
            code = int(getattr(resp, "status_code", 0) or 0)
            span.set_attribute("status", "error" if code >= 500 else "ok")  # type: ignore[attr-defined]
        except Exception:
            pass
    return resp


@app.teardown_request
def _otel_teardown_request(exc):
    span_cm = getattr(g, "_otel_span_cm", None)
    if span_cm is None:
        return
    span = getattr(g, "_otel_span", None)
    if span is not None and exc is not None:
        try:
            span.set_attribute("status", "error")  # type: ignore[attr-defined]
            span.set_attribute("error_signature", type(exc).__name__)  # type: ignore[attr-defined]
        except Exception:
            pass
    status_code = getattr(g, "_otel_response_status", None)
    if span is not None and status_code is not None:
        try:
            span.set_attribute("http.status_code", int(status_code))  # type: ignore[attr-defined]
        except Exception:
            pass
    cache_hit_flag = getattr(g, "_otel_cache_hit", None)
    if span is not None and cache_hit_flag is not None:
        try:
            span.set_attribute("cache_hit", bool(cache_hit_flag))  # type: ignore[attr-defined]
        except Exception:
            pass
    if exc is None:
        span_cm.__exit__(None, None, None)
    else:
        span_cm.__exit__(type(exc), exc, getattr(exc, "__traceback__", None))
    setattr(g, "_otel_span_cm", None)
    setattr(g, "_otel_span", None)
    setattr(g, "_otel_response_status", None)
    setattr(g, "_otel_cache_hit", None)


# --- Slow request logging (server-side) ---
@app.after_request
def _log_slow_request(resp):
    try:
        start = float(getattr(request, "_metrics_start", 0.0) or 0.0)
        if not start:
            return resp
        dur_ms = ( _time.perf_counter() - start ) * 1000.0
        try:
            slow_ms = float(os.getenv("SLOW_MS", "0") or 0)
        except Exception:
            slow_ms = 0.0
        if slow_ms and dur_ms > slow_ms:
            try:
                logger.warning(
                    "slow_request",
                    extra={
                        "path": getattr(request, "path", "") or "",
                        "method": getattr(request, "method", "GET"),
                        "status": int(getattr(resp, "status_code", 0) or 0),
                        "ms": round(dur_ms, 1),
                    },
                )
            except Exception:
                pass
    except Exception:
        pass
    return resp

# --- Default CSP for HTML pages (allows CodeMirror ESM + workers) ---
@app.after_request
def _add_default_csp(resp):
    """Set a safe, permissive-enough CSP for HTML pages by default.

    - Allows dynamic ESM imports from common CDNs used by the webapp
    - Allows blob: for workers required by some CodeMirror features
    - Keeps frame-ancestors restricted to self

    Note: Route-specific responses that already set CSP (e.g. raw HTML preview)
    remain authoritative; we only add this header if it's missing.
    """
    try:
        if 'Content-Security-Policy' not in resp.headers:
            content_type = resp.headers.get('Content-Type', '')
            if isinstance(content_type, str) and 'text/html' in content_type:
                resp.headers['Content-Security-Policy'] = (
                    "default-src 'self'; "
                    "base-uri 'self'; "
                    "frame-ancestors 'self'; "
                    # Scripts: allow our origin, inline (for small in-page helpers), blob workers, and ESM from CDNs
                    "script-src 'self' 'unsafe-inline' blob: https://cdn.jsdelivr.net https://unpkg.com https://esm.sh https://telegram.org; "
                    # Workers used by some CM6 language/tooling integrations
                    "worker-src 'self' blob:; "
                    # Styles: local + inline + Google Fonts CSS (כתב היד של הפתקים) + Bootstrap Icons from cdnjs
                    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdnjs.cloudflare.com https://cdn.jsdelivr.net; "
                    # Fonts: local (הגופן של האתר ו-Font Awesome) + Google Fonts + Bootstrap Icons from cdnjs + data: (icons)
                    "font-src 'self' https://fonts.gstatic.com https://cdnjs.cloudflare.com data:; "
                    # תמונות: מהאתר, ‏data/blob (תמונות ממוזערות ותצוגות מקדימות), ומכל כתובת http/https. תמונה
                    # שהמשתמש כתב במסמך Markdown (``![alt](url)``) היא חלק מהמסמך, ו-markdown-it מרנדר אותה ל-``<img>``
                    # בכל עמוד שמציג Markdown של המשתמש — ``md_preview.html`` ו-``MarkdownLiveRenderer`` ב-
                    # ``webapp/static/js/live-preview.js``, שמשמש כמה עמודים. כשהמדיניות התירה רק את האתר עצמו, תמונה מאתר
                    # אחר נחסמה בדפדפן בלי שום עקבה בשרת, בכל העמודים האלה. זו אותה החלטה כמו בייצוא ובקישור השיתוף
                    # המעוצב (``editor_export_meta_csp`` ו-``styled_share_page_csp`` ב-``services/styled_export_service.py``).
                    # ההיתר כאן ולא לכל עמוד לחוד, כי ההגבלה לא הגנה על שום עמוד: עם ``'unsafe-inline'`` ב-``script-src``
                    # ובלי ``form-action`` במדיניות הזו, מי שמזריק HTML כבר יכול להריץ קוד ולשלוח מידע החוצה בלי תמונה,
                    # ורשימת עמודים הייתה נשכחת בעמוד ה-Markdown הבא.
                    "img-src 'self' data: blob: http: https:; "
                    # XHR/fetch for ESM modules and assets
                    "connect-src 'self' https://cdn.jsdelivr.net https://unpkg.com https://esm.sh https://oauth.telegram.org https://telegram.org; "
                    # Frames: allow Telegram OAuth widget iframes
                    "frame-src 'self' https://oauth.telegram.org https://telegram.org;"
                )
    except Exception:
        # Never break responses due to header set failures
        pass
    return resp


@app.after_request
def _disable_html_cache(resp):
    """Force browsers to revalidate HTML responses unless ETag is present."""
    try:
        content_type = resp.headers.get('Content-Type', '')
        if isinstance(content_type, str) and 'text/html' in content_type:
            # Respect explicit cache directives set by endpoints.
            if 'Cache-Control' in resp.headers:
                return resp
            # Allow ETag-based revalidation for pages that set validators.
            if 'ETag' in resp.headers:
                resp.headers['Cache-Control'] = 'private, max-age=0, must-revalidate'
                return resp
            resp.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
            resp.headers['Pragma'] = 'no-cache'
            resp.headers['Expires'] = '0'
    except Exception:
        # Never fail the response if header manipulation crashes
        pass
    return resp


# --- X-Content-Type-Options: nosniff on every response ---
@app.after_request
def _add_nosniff(resp):
    """הדפדפן מאמין לסוג התוכן שהשרת הצהיר עליו, ולא מנחש.

    בלי הכותרת, Chromium מריץ כסקריפט תשובה של ``text/plain`` שנטענה ב-``<script src>`` מהאתר שלנו — למשל
    ``/share/<id>/download``, שמגיש את הטקסט שבעל השיתוף כתב. ``script-src 'self'`` לא עוצר את זה, כי הכתובת באמת מהאתר
    שלנו. עם הכותרת הדפדפן מסרב להריץ סקריפט שהסוג שלו אינו JavaScript, ולהחיל גיליון סגנון שהסוג שלו אינו
    ``text/css``. הפירוט, והמדידה, ב-``docs/security.rst``.

    ‏``setdefault``: נתיב שכבר קבע את הכותרת בעצמו (``raw_html``, ``raw_svg``) נשאר עם מה שקבע, בלי עותק שני.
    """
    resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
    return resp


# --- Service Worker: served at root scope (/sw.js) ---
@app.route('/sw.js')
def service_worker_js():
    try:
        from pathlib import Path
        p = (Path(__file__).parent / 'static' / 'sw.js')
        if not p.is_file():
            return Response('/* no service worker */', mimetype='application/javascript')
        content = p.read_text(encoding='utf-8')
        resp = Response(content)
        try:
            resp.headers['Content-Type'] = 'application/javascript; charset=utf-8'
            # Service Worker MUST update quickly; avoid any caching.
            resp.headers['Cache-Control'] = 'no-store, max-age=0, must-revalidate'
            resp.headers['Pragma'] = 'no-cache'
            resp.headers['Expires'] = '0'
            # Ensure root scope is allowed even if served from /sw.js
            resp.headers['Service-Worker-Allowed'] = '/'
        except Exception:
            pass
        return resp
    except Exception:
        return Response('// sw error', mimetype='application/javascript')

# === Alertmanager Webhook endpoint (optional integration) ===
# מאפשר להפנות התראות מ-Alertmanager ישירות לבוט/טלגרם דרך alert_forwarder
@app.route('/alertmanager/webhook', methods=['POST'])
def alertmanager_webhook():
    try:
        # --- DEBUG START ---
        # חשוב: לא מדפיסים סודות ללוגים. אנחנו משחירים ערכים רגישים.
        import os
        import secrets as _secrets
        import logging
        logger = logging.getLogger(__name__)

        def _mask_secret(value: object) -> str:
            try:
                s = ('' if value is None else str(value)).strip()
                if not s:
                    return '<empty>'
                if len(s) <= 4:
                    return '*' * len(s)
                return f"{s[:2]}{'*' * (len(s) - 4)}{s[-2:]}"
            except Exception:
                return '<unavailable>'

        # שליפת נתונים לדיבוג
        # (ב-Flask אין request.query; משתמשים ב-request.args)
        req_secret = (
            request.args.get("secret")
            or request.args.get("token")
            or request.headers.get("X-Alertmanager-Token")
        )
        env_secret = os.getenv("ALERTMANAGER_WEBHOOK_SECRET")
        client_ip = (
            (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            or (request.remote_addr or "")
        )

        logger.warning(f"🚨 DEBUG WEBHOOK: Client IP={client_ip}")
        logger.warning(f"🚨 DEBUG WEBHOOK: Received Secret={_mask_secret(req_secret)}")
        logger.warning(f"🚨 DEBUG WEBHOOK: Expected Secret={_mask_secret(env_secret)}")
        logger.warning(
            f"🚨 DEBUG WEBHOOK: IP allowlist configured={bool(os.getenv('ALERTMANAGER_IP_ALLOWLIST'))}"
        )
        # --- DEBUG END ---

        # --- Basic authentication/guard ---
        env_secret = (os.getenv('ALERTMANAGER_WEBHOOK_SECRET') or '').strip()

        def secrets_match(req: object, env: object) -> bool:
            """Compare webhook secrets in constant-time (best effort)."""
            return _secrets.compare_digest(
                ('' if req is None else str(req)).strip(),
                ('' if env is None else str(env)).strip(),
            )

        # --- תחילת התיקון ---
        # ביטלנו את בדיקת ה-IP כי היא חוסמת סתם. סומכים רק על הסיסמה.
        # allow_ips = {... from ALERTMANAGER_IP_ALLOWLIST ...}
        # if allow_ips and not is_ip_allowed(...):
        #     return 403
        # --- סוף התיקון ---

        # מוודאים שרק בדיקת הסיסמה נשארת (אם מוגדרת סיסמה ב-ENV)
        if env_secret and not secrets_match(req_secret, env_secret):
            logger.warning("🚨 DEBUG WEBHOOK: Wrong secret for /alertmanager/webhook")
            return jsonify({"status": "forbidden"}), 403

        payload = request.get_json(silent=True) or {}
        alerts = payload.get('alerts') or []
        if isinstance(alerts, list) and alerts:
            try:
                _forward_alerts(alerts)
            except Exception:
                pass
            return jsonify({"status": "ok", "forwarded": len(alerts)}), 200
        return jsonify({"status": "no_alerts"}), 200
    except Exception:
        return jsonify({"status": "error"}), 200

def admin_required(f):
    """
    דקורטור לבדיקת הרשאות אדמין.
    
    - חוסם גישה במצב Impersonation (למעט Fail-Safe)
    - מאפשר עקיפה דרך ?force_admin=1
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('auth.login'))

        # בדיקה אם המשתמש הוא אדמין (הסטטוס האמיתי)
        try:
            uid = int(session['user_id'])
        except Exception:
            abort(403)

        if not is_admin(uid):
            abort(403)

        # 🆘 Fail-Safe: עקיפה דרך URL
        force_admin = request.args.get('force_admin') == '1'

        # במצב Impersonation - חסום גישה לעמודי אדמין (אלא אם Fail-Safe)
        if is_impersonating_safe() and not force_admin:
            flash('מצב צפייה כמשתמש פעיל - אין גישה לעמודי אדמין. לעקיפה: הוסף ?force_admin=1', 'warning')
            return redirect(url_for('dashboard.dashboard'))

        return f(*args, **kwargs)
    return decorated_function


def admin_api_required(f):
    """אותה הרשאה כמו :func:`admin_required`, לראוטים שמחזירים JSON.

    סירוב חוזר כ-JSON עם קוד, ולא כהפניה לעמוד ההתחברות או כעמוד שגיאה — ``fetch`` שמקבל
    הפניה היה עוקב אחריה ומקבל HTML. במצב התחזות הסירוב הוא ``403`` (בלי ``flash``), ו-
    ``?force_admin=1`` עוקף אותו כמו בעמודים, דרך :func:`is_impersonating_safe`.
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return jsonify({'ok': False, 'error': 'login_required'}), 401
        try:
            uid = int(session['user_id'])
        except (TypeError, ValueError):
            return jsonify({'ok': False, 'error': 'admin_only'}), 403
        if not is_admin(uid):
            return jsonify({'ok': False, 'error': 'admin_only'}), 403
        if is_impersonating_safe():
            return jsonify({'ok': False, 'error': 'impersonation_active'}), 403
        return f(*args, **kwargs)
    return decorated_function


def premium_or_admin_required(f):
    """דקורטור לבדיקת הרשאות Premium או אדמין"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('auth.login'))

        try:
            uid = int(session['user_id'])
        except Exception:
            abort(403)

        if not (is_admin(uid) or is_premium(uid)):
            abort(403)

        return f(*args, **kwargs)
    return decorated_function

# ``is_admin``/``is_premium`` חיים ב-``user_roles`` — מודול טהור בשורש. הם
# מיוצאים כאן בשמם כדי שכל מי שכבר עושה ``from webapp.app import is_admin``
# (themes_api, routes/repo_browser, routes/auth_routes) ימשיך לעבוד.
# הסיבה להוצאה: הלוגיקה הייתה משוכפלת מילה במילה גם ב-``code_tools_api``,
# ובנוסף ``sticky_notes_api`` זקוק לה — ו-``app`` מייבא אותו, כך שייבוא הפוך
# היה יוצר מעגל.
from user_roles import is_admin, is_premium  # noqa: E402,F401


# --- Admin Impersonation Functions ---

def is_impersonating_raw() -> bool:
    """
    בודק אם הדגל הגולמי של Impersonation פעיל בסשן.
    
    ⚠️ לא לשימוש ישיר ב-UI! השתמש ב-is_impersonating_safe() שכולל Fail-Safe.
    """
    return bool(session.get(IMPERSONATION_SESSION_KEY, False))


def is_impersonating_safe() -> bool:
    """
    בודק אם מצב Impersonation פעיל, עם מנגנון מילוט (Fail-Safe).
    
    - אם ?force_admin=1 ב-URL → תמיד מחזיר False (עקיפה לשעת חירום)
    - אם הדגל פעיל אבל המשתמש לא אדמין באמת → מחזיר False (הגנה)
    - אחרת → מחזיר את מצב הדגל
    """
    # 🆘 Fail-Safe: עקיפה דרך URL לשעת חירום
    if request.args.get('force_admin') == '1':
        return False
    
    # בדיקה שהדגל פעיל
    if not is_impersonating_raw():
        return False
    
    # הגנה: וידוא שהמשתמש אכן אדמין (מונע מניפולציה בסשן)
    user_id = session.get('user_id')
    if user_id is None:
        return False
    
    try:
        if not is_admin(int(user_id)):
            # משתמש לא-אדמין עם דגל Impersonation? משהו לא בסדר - נקה
            session.pop(IMPERSONATION_SESSION_KEY, None)
            return False
    except Exception:
        return False
    
    return True


def can_impersonate() -> bool:
    """בודק אם המשתמש הנוכחי יכול להפעיל מצב Impersonation (רק אדמינים)."""
    user_id = session.get('user_id')
    if user_id is None:
        return False
    
    try:
        # בודק את הסטטוס האמיתי (לא האפקטיבי!)
        return is_admin(int(user_id))
    except Exception:
        return False


def start_impersonation() -> bool:
    """
    מפעיל מצב Impersonation. מחזיר True אם הצליח.
    
    ⚠️ חשוב: לא נוגעים ב-session['user_data']!
    כל הלוגיקה מחושבת בזמן אמת ב-Context Processor.
    """
    if not can_impersonate():
        return False
    
    user_id = session.get('user_id')
    
    # שומרים רק את הדגל - לא משנים user_data!
    session[IMPERSONATION_SESSION_KEY] = True
    session[IMPERSONATION_ORIGINAL_ADMIN_KEY] = user_id
    session['impersonation_started_at'] = time.time()
    
    return True


def stop_impersonation() -> bool:
    """
    מפסיק מצב Impersonation ומחזיר לסטטוס רגיל.
    
    ⚠️ חשוב: לא נוגעים ב-session['user_data']!
    """
    if not is_impersonating_raw():
        return False
    
    # ניקוי דגלי Impersonation בלבד
    session.pop(IMPERSONATION_SESSION_KEY, None)
    session.pop(IMPERSONATION_ORIGINAL_ADMIN_KEY, None)
    session.pop('impersonation_started_at', None)
    
    return True


def _parse_iso_arg(name: str) -> Optional[datetime]:
    raw = request.args.get(name)
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        if text.endswith('Z'):
            text = text[:-1] + '+00:00'
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        raise ValueError(f"invalid_{name}")


def _parse_duration_to_seconds(raw: Optional[str], default_seconds: int, *, allow_none: bool = False) -> int:
    if not raw:
        return default_seconds
    text = str(raw).strip().lower()
    if not text:
        return default_seconds
    try:
        if text.endswith('ms'):
            value = float(text[:-2])
            seconds = max(0.001, value / 1000.0)
        elif text.endswith('s'):
            seconds = float(text[:-1])
        elif text.endswith('m'):
            seconds = float(text[:-1]) * 60.0
        elif text.endswith('h'):
            seconds = float(text[:-1]) * 3600.0
        elif text.endswith('d'):
            seconds = float(text[:-1]) * 86400.0
        else:
            seconds = float(text)
    except Exception:
        if allow_none:
            return default_seconds
        raise ValueError("invalid_duration")
    return max(1, int(seconds))


def _resolve_time_window(default_hours: int = 24) -> Tuple[Optional[datetime], Optional[datetime]]:
    start_dt = _parse_iso_arg('start_time')
    end_dt = _parse_iso_arg('end_time')
    timerange = str(request.args.get('timerange') or request.args.get('range') or '').strip().lower()

    if start_dt and end_dt:
        if end_dt < start_dt:
            raise ValueError("invalid_timerange")
        return start_dt, end_dt

    now = datetime.now(timezone.utc)
    if timerange:
        if timerange == 'custom':
            if not (start_dt and end_dt):
                raise ValueError("custom_range_requires_start_and_end")
            if end_dt < start_dt:
                raise ValueError("invalid_timerange")
            return start_dt, end_dt
        duration_seconds = _parse_duration_to_seconds(timerange, default_hours * 3600)
        return now - timedelta(seconds=duration_seconds), now

    duration_seconds = default_hours * 3600
    return now - timedelta(seconds=duration_seconds), now


def _parse_pagination() -> Tuple[int, int]:
    try:
        page = max(1, int(request.args.get('page', 1)))
    except Exception:
        page = 1
    try:
        per_page = int(request.args.get('per_page', 50))
    except Exception:
        per_page = 50
    per_page = max(1, min(200, per_page))
    return page, per_page


def _log_webapp_user_activity() -> bool:
    """Best-effort logging של שימוש ב-WebApp לצורכי סטטיסטיקות. מחזיר True אם נרשמה פעילות."""
    try:
        user_id = session.get('user_id')
    except Exception:
        user_id = None
    if not user_id:
        return False
    username = None
    try:
        user_data = session.get('user_data') or {}
        if isinstance(user_data, dict):
            username = user_data.get('username')
    except Exception:
        username = None

    try:
        logged = log_user_event(int(user_id), username=username)
        return bool(logged)
    except Exception:
        return False


@app.route('/admin/impersonate/start', methods=['POST'])
@login_required
def admin_impersonate_start():
    """הפעלת מצב צפייה כמשתמש רגיל (Impersonation)."""
    if not can_impersonate():
        return jsonify({'ok': False, 'error': 'לא מורשה'}), 403
    
    if start_impersonation():
        emit_event(
            'admin_impersonation_started',
            severity='info',
            user_id=session.get('user_id'),
        )
        try:
            impersonation_sessions_total.labels(admin_id=str(session.get('user_id'))).inc()
        except Exception:
            pass
        # 🔄 Cache-Control: מונע בעיות Cache בדפדפן
        resp = make_response(jsonify({'ok': True, 'message': 'מצב צפייה כמשתמש הופעל'}))
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        resp.headers['Pragma'] = 'no-cache'
        resp.headers['Expires'] = '0'
        return resp
    
    return jsonify({'ok': False, 'error': 'לא ניתן להפעיל מצב צפייה'}), 400


@app.route('/admin/impersonate/stop', methods=['POST'])
@login_required
def admin_impersonate_stop():
    """כיבוי מצב צפייה כמשתמש רגיל."""
    started_at = session.get('impersonation_started_at')
    if stop_impersonation():
        elapsed_time = None
        try:
            if started_at:
                elapsed_time = max(0.0, float(time.time() - float(started_at)))
        except Exception:
            elapsed_time = None
        emit_event(
            'admin_impersonation_stopped',
            severity='info',
            user_id=session.get('user_id'),
            duration_seconds=elapsed_time,
        )
        try:
            if elapsed_time is not None:
                impersonation_duration_seconds.observe(float(elapsed_time))
        except Exception:
            pass
        # 🔄 Cache-Control
        resp = make_response(jsonify({'ok': True, 'message': 'מצב צפייה כמשתמש הופסק'}))
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        resp.headers['Pragma'] = 'no-cache'
        resp.headers['Expires'] = '0'
        return resp
    
    return jsonify({'ok': False, 'error': 'לא במצב צפייה'}), 400


@app.route('/admin/impersonate/status', methods=['GET'])
@login_required
def admin_impersonate_status():
    """מחזיר סטטוס מצב ה-Impersonation הנוכחי."""
    actual_admin = can_impersonate()
    currently_impersonating = is_impersonating_safe()
    
    return jsonify({
        'ok': True,
        'is_impersonating': currently_impersonating,
        'can_impersonate': actual_admin,
        'actual_is_admin': actual_admin,
        # effective = actual אם לא מתחזים, אחרת False
        'effective_admin': False if currently_impersonating else actual_admin,
    })


@app.route('/db-health')
def db_health_page():
    """דף דשבורד בריאות מסד הנתונים (Admin בלבד)."""
    try:
        user_id = session.get('user_id')
    except Exception:
        user_id = None

    # דרישת המוצר: ללא הרשאה מתאימה => 403 (גם אם לא מחובר)
    try:
        uid_int = int(user_id) if user_id is not None else None
    except Exception:
        uid_int = None
    if not uid_int or not is_admin(uid_int):
        abort(403)

    token = str(os.getenv("DB_HEALTH_TOKEN", "") or "").strip()
    if not token:
        abort(403)

    return render_template('db_health.html', db_health_token=token)


@app.route('/admin/db-health')
def admin_db_health_page():
    """Alias תאימות לנתיב אדמין: מפנה ל-/db-health."""
    # שמור את אותה התנהגות הרשאות (403) כמו הדף בפועל
    return db_health_page()


# --- Query Performance Profiler (Admin UI + API) ---
def _profiler_token() -> str:
    return str(os.getenv("PROFILER_AUTH_TOKEN", "") or "").strip()


def _profiler_allowed_ips() -> List[str]:
    raw = str(os.getenv("PROFILER_ALLOWED_IPS", "") or "").strip()
    if not raw:
        return []
    return [ip.strip() for ip in raw.split(",") if ip.strip()]


def _profiler_is_authorized() -> bool:
    """גישה לפרופיילר. **סשן אדמין נדרש בכל מסלול.**

    מה שקורה בפועל, ולא מה שהשמות מרמזים:

    - אדמין מחובר ← מאושר, בלי שהטוקן נבדק בכלל. ``PROFILER_ALLOWED_IPS``,
      אם הוגדר, חל גם עליו.
    - אין סשן אדמין ← נדחה, גם עם ``X-Profiler-Token`` תקין: כל המסלולים
      מסתיימים בבדיקת האדמין שלמטה.

    כלומר ``PROFILER_AUTH_TOKEN`` אינו פותח גישה ואינו חוסם אותה. זו סתירה
    בין הכוונה המקורית להתנהגות, והיא מתועדת כאן ולא "מתוקנת" בשקט —
    שינוי היה מרפה בדיקת הרשאות, וזו החלטת מוצר.
    """
    # Admin override (משאיר UI נוח לסביבה פנימית)
    try:
        uid = session.get("user_id")
        if uid is not None and is_admin(int(uid)):
            # עדיין נכבד allowlist IP אם מוגדר
            allowed_ips = _profiler_allowed_ips()
            if allowed_ips:
                client_ip = request.remote_addr or ""
                return client_ip in allowed_ips
            return True
    except Exception:
        pass

    token = _profiler_token()
    if token:
        provided = str(request.headers.get("X-Profiler-Token", "") or "").strip()
        try:
            if not hmac.compare_digest(provided, token):
                return False
        except Exception:
            return False

    allowed_ips = _profiler_allowed_ips()
    if allowed_ips:
        client_ip = request.remote_addr or ""
        if client_ip not in allowed_ips:
            return False

    # בדיקת האדמין אינה מותנית בדבר: כל מי שהגיע לכאן — עם טוקן תקין או בלעדיו —
    # נדחה אם אינו אדמין. זה המקום שהופך את הטוקן לחסר השפעה (ראו ה-docstring).
    try:
        uid = session.get("user_id")
        return bool(uid is not None and is_admin(int(uid)))
    except Exception:
        return False


_WEBAPP_PROFILER_SERVICE = None
_WEBAPP_PROFILER_RATE_LIMITER = None


def _get_webapp_profiler_service():
    """מחזיר service יציב ל-WebApp (Flask)."""
    global _WEBAPP_PROFILER_SERVICE
    if _WEBAPP_PROFILER_SERVICE is not None:
        return _WEBAPP_PROFILER_SERVICE

    _db = get_db()
    _client = globals().get("client")

    class _ManagerLike:
        client = _client
        db = _db

    try:
        from services.query_profiler_service import PersistentQueryProfilerService  # type: ignore
    except Exception as e:
        raise RuntimeError(f"QueryProfilerService unavailable: {e}") from e

    try:
        # שיכוך כאבים: ברירת מחדל גבוהה יותר כדי להימנע מרעש/עומס בלוגים
        threshold_ms = int(float(os.getenv("PROFILER_SLOW_THRESHOLD_MS", "1000") or 1000))
    except Exception:
        threshold_ms = 1000

    _WEBAPP_PROFILER_SERVICE = PersistentQueryProfilerService(_ManagerLike(), slow_threshold_ms=threshold_ms)
    return _WEBAPP_PROFILER_SERVICE


def _get_webapp_profiler_rate_limiter():
    global _WEBAPP_PROFILER_RATE_LIMITER
    if _WEBAPP_PROFILER_RATE_LIMITER is not None:
        return _WEBAPP_PROFILER_RATE_LIMITER
    try:
        from services.query_profiler_service import RateLimiter  # type: ignore
    except Exception:
        return None
    try:
        limit = int(float(os.getenv("PROFILER_RATE_LIMIT", "60") or 60))
    except Exception:
        limit = 60
    _WEBAPP_PROFILER_RATE_LIMITER = RateLimiter(requests_per_minute=limit)
    return _WEBAPP_PROFILER_RATE_LIMITER


def _profiler_rate_limit_ok() -> bool:
    limiter = _get_webapp_profiler_rate_limiter()
    if limiter is None:
        return True
    # אדמין/משתמש מוחרג: אין מגבלת קצב בכלל
    if _is_rate_limit_exempt_user():
        return True
    try:
        client_id = str(request.headers.get("X-Profiler-Client") or request.remote_addr or "unknown")
        return limiter.is_allowed(client_id)
    except Exception:
        return True


@app.route("/admin/profiler")
@admin_required
def admin_profiler_page():
    """דשבורד Query Performance Profiler (Admin בלבד)."""
    # token אופציונלי: אם מוגדר, נשתמש בו בבקשות JS כדי להגן על ה-API
    return render_template("profiler_dashboard.html", profiler_token=_profiler_token())


def _profiler_raw_to_extended_json(raw):
    """``query_raw`` בקידוד Extended JSON, מוכן ל-``jsonify``.

    ``json.loads(json_util.dumps(x))`` מחזיר dict רגיל שבו הטיפוסים מיוצגים
    כאובייקטים (``{"$date": …}``), ולכן ``jsonify`` פולט אותם כמו שהם.
    ``None`` נשאר ``None`` — אין ערכים, אין מה לקודד.
    """
    if raw is None:
        return None
    from bson import json_util

    return json.loads(json_util.dumps(raw))


def _serialize_slow_query(q) -> Dict[str, Any]:
    return {
        "query_id": q.query_id,
        "collection": q.collection,
        "operation": q.operation,
        "query_shape": q.query_shape,
        # הערכים האמיתיים — רק לשאילתות שזוהו כשל משתמש מורשה, ורק כשהוא עדיין
        # ברשימה (השירות מסנן בקריאה). ``raw_withheld_reason`` אומר למה אין.
        #
        # **Extended JSON ולא JSON רגיל.** ``jsonify`` היה הופך ``datetime``
        # למחרוזת HTTP-date, ומונגו שמשווה מחרוזת לשדה תאריך אינו מתאים לאף
        # מסמך — נמדד: 1,157 מסמכים מול 0. הניתוח היה רץ על שאילתה אחרת
        # ומחזיר דוח שנראה מצוין ומסקנתו הפוכה. ``{"$date": …}`` נושא את
        # הטיפוס ושורד את המסע חזרה. האידיום זהה ל-``/admin/db-*`` בקובץ הזה.
        "query_raw": _profiler_raw_to_extended_json(getattr(q, "query_raw", None)),
        "raw_withheld_reason": getattr(q, "raw_withheld_reason", None),
        "execution_time_ms": q.execution_time_ms,
        "timestamp": q.timestamp.isoformat() if getattr(q, "timestamp", None) else None,
    }


def _serialize_stage(stage) -> Dict[str, Any]:
    return {
        "stage": stage.stage.value,
        "index_name": stage.index_name,
        "direction": stage.direction,
        "filter_condition": stage.filter_condition,
        "input_stage": _serialize_stage(stage.input_stage) if stage.input_stage else None,
        "children": [_serialize_stage(c) for c in stage.children],
    }


def _serialize_explain_plan(plan) -> Dict[str, Any]:
    return {
        "query_id": plan.query_id,
        "collection": plan.collection,
        "query_shape": plan.query_shape,
        "winning_plan": _serialize_stage(plan.winning_plan),
        "rejected_plans": [_serialize_stage(p) for p in plan.rejected_plans],
        "stats": {
            "execution_time_ms": plan.stats.execution_time_ms,
            "docs_examined": plan.stats.docs_examined,
            "docs_returned": plan.stats.docs_returned,
            "keys_examined": plan.stats.keys_examined,
            "index_used": plan.stats.index_used,
            "is_covered_query": plan.stats.is_covered_query,
            "efficiency_ratio": round(plan.stats.efficiency_ratio, 4),
        }
        if plan.stats
        else None,
        "timestamp": plan.timestamp.isoformat(),
    }


def _serialize_aggregation_explain(plan) -> Dict[str, Any]:
    return {
        "query_id": plan.query_id,
        "collection": plan.collection,
        "pipeline_shape": plan.pipeline_shape,
        "stages": [
            {
                "stage_name": s.stage_name,
                "execution_time_ms": s.execution_time_ms,
                "docs_examined": s.docs_examined,
                "n_returned": s.n_returned,
                "uses_disk": s.uses_disk,
                "memory_usage_bytes": s.memory_usage_bytes,
                "index_used": s.index_used,
                "lookup_collection": s.lookup_collection,
                "lookup_strategy": s.lookup_strategy,
            }
            for s in plan.stages
        ],
        "total_execution_time_ms": plan.total_execution_time_ms,
        "timestamp": plan.timestamp.isoformat(),
    }


def _serialize_recommendation(rec) -> Dict[str, Any]:
    return {
        "id": rec.id,
        "title": rec.title,
        "description": rec.description,
        "severity": rec.severity.value,
        "category": rec.category,
        "suggested_action": rec.suggested_action,
        "estimated_improvement": rec.estimated_improvement,
        "code_example": rec.code_example,
        "documentation_link": rec.documentation_link,
    }


def _profiler_window_hours_arg() -> int:
    """חלון הזמן מה-query string, או ברירת המחדל המשותפת.

    **אותו חלון בדיוק לשלושת האנדפוינטים** — הסיכום, טבלת השאילתות וטבלת
    הדפוסים. קודם כל אחד הכריע לעצמו (הכרטיס 24 שעות, הטבלה בלי חלון,
    הדפוסים שבעה ימים), ולכן "מוצגות X מתוך Y" ספר שתי אוכלוסיות שונות.
    ``PROFILER_WINDOW_HOURS`` הוא המקור היחיד, וה-``_window_hours`` בשירות
    מגביל את הערך; כאן רק ממירים ונופלים בחזרה לברירת המחדל על קלט לא-מספרי.
    """
    raw = request.args.get("hours")
    if not raw:
        return PROFILER_WINDOW_HOURS
    try:
        return int(raw)
    except (TypeError, ValueError):
        return PROFILER_WINDOW_HOURS


def _serialize_query_pattern(pattern: Dict[str, Any]) -> Dict[str, Any]:
    """שורת דפוס לתצוגה. ה-``_id`` של ה-``$group`` מקונן, ומשוטח כאן."""
    key = pattern.get("_id") if isinstance(pattern.get("_id"), dict) else {}
    last_seen = pattern.get("last_seen")
    return {
        "query_id": str(key.get("query_id") or ""),
        "collection": str(key.get("collection") or ""),
        "operation": str(key.get("operation") or ""),
        "count": int(pattern.get("count") or 0),
        "avg_time_ms": round(float(pattern.get("avg_time_ms") or 0), 2),
        "max_time_ms": round(float(pattern.get("max_time_ms") or 0), 2),
        "query_shape": pattern.get("query_shape") if isinstance(pattern.get("query_shape"), dict) else {},
        "last_seen": last_seen.isoformat() if isinstance(last_seen, datetime) else None,
    }


@app.route("/api/profiler/slow-queries", methods=["GET"])
def api_profiler_slow_queries():
    if not _profiler_is_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    if not _profiler_rate_limit_ok():
        return jsonify({"status": "error", "message": "rate_limited"}), 429
    try:
        limit = int(request.args.get("limit", "50"))
    except Exception:
        limit = 50
    collection = request.args.get("collection")

    # ``min_time`` **מסנן אילו שורות מוצגות**, ולכן ערך פסול בו הוא 400 ולא
    # התעלמות שקטה: טבלה שמתעלמת מהסינון שביקשו מחזירה 200 עם שורות שגויות.
    # ``nan`` נדחה במפורש — ``{"$gte": nan}`` מתאים לאפס מסמכים במונגו, כלומר
    # "טבלה ריקה בלי סיבה". ``limit`` לעומתו נשאר סלחני כפי שהיה: ערך פסול שם
    # מחזיר 50 שורות במקום 20, ולא שורות אחרות.
    #
    # **``?min_time=`` ריק פירושו "לא נשלח", ולא "ערך פסול".** מחרוזת ריקה
    # אינה מספר שגוי — היא היעדר ערך, וממשק שבונה query string משדה ריק שולח
    # בדיוק את זה. זו גם המוסכמת בשני המקומות האחרים שמטפלים בפרמטר: ב-``main``
    # (``float(min_time) if min_time else None``) ובראוט של הבוט
    # (``handlers/profiler_handler.py``). ההחלטה כתובה כאן כדי שלא תיראה מקרית,
    # והיא מכוסה בטסט.
    min_time_raw = request.args.get("min_time")
    min_time = None
    if min_time_raw:
        try:
            min_time = float(min_time_raw)
        except (TypeError, ValueError):
            return jsonify({"status": "error", "message": "invalid_min_time"}), 400
        if not math.isfinite(min_time):
            return jsonify({"status": "error", "message": "invalid_min_time"}), 400

    try:
        svc = _get_webapp_profiler_service()
        page = svc.get_slow_queries_page(
            limit=limit,
            collection_filter=collection,
            min_execution_time_ms=min_time,
            hours=_profiler_window_hours_arg(),
            sort_field=request.args.get("sort", "execution_time_ms"),
            sort_direction=request.args.get("dir", "desc"),
            cursor=request.args.get("cursor"),
        )
    except ProfilerPagingError as exc:
        # מיון או קורסור פסולים הם **קלט משתמש**, ולכן 400 ולא 500. הקורסור
        # מגיע מה-URL ואפשר לערוך אותו ביד; ``ProfilerPagingError`` היא הערוץ
        # היחיד שדרכו הוא נדחה, וכל צורת פגם אחרת שם הופכת אליה בשירות.
        return jsonify({"status": "error", "message": "invalid_paging", "detail": str(exc)}), 400
    except Exception:
        logger.exception("api_profiler_slow_queries_failed")
        return jsonify({"status": "error", "message": "internal_error"}), 500

    records = page["records"]
    return jsonify({
        "status": "success",
        "data": [_serialize_slow_query(q) for q in records],
        "count": len(records),
        # ``total`` נספר על חלון הזמן בלבד ולא על פילטר הדף — אחרת הוא היה
        # קטן בכל לחיצה על "טען עוד", והכותרת "מוצגות X מתוך Y" הייתה מייצרת
        # בדיוק את הפער שהיא נועדה לסגור.
        "total": page["total"],
        "next_cursor": page["next_cursor"],
    })


@app.route("/api/profiler/patterns", methods=["GET"])
def api_profiler_patterns():
    """דפוסי השאילתות שחוזרים בחלון — הנתונים שכרטיס "דפוסים ייחודיים" סופר."""
    if not _profiler_is_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    if not _profiler_rate_limit_ok():
        return jsonify({"status": "error", "message": "rate_limited"}), 429
    try:
        limit = int(request.args.get("limit", "50"))
    except Exception:
        limit = 50
    try:
        svc = _get_webapp_profiler_service()
        result = svc.get_pattern_statistics(hours=_profiler_window_hours_arg(), limit=limit)
    except Exception:
        logger.exception("api_profiler_patterns_failed")
        return jsonify({"status": "error", "message": "internal_error"}), 500

    return jsonify({
        "status": "success",
        "data": [_serialize_query_pattern(p) for p in result["patterns"]],
        "count": len(result["patterns"]),
        "total": result["total"],
    })


@app.route("/api/profiler/summary", methods=["GET"])
def api_profiler_summary():
    if not _profiler_is_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    if not _profiler_rate_limit_ok():
        return jsonify({"status": "error", "message": "rate_limited"}), 429
    try:
        svc = _get_webapp_profiler_service()
        summary = svc.get_summary(hours=_profiler_window_hours_arg())
        return jsonify({"status": "success", "data": summary})
    except Exception:
        logger.exception("api_profiler_summary_failed")
        return jsonify({"status": "error", "message": "internal_error"}), 500


#: הודעות למשתמש לפי ``error_code`` של ``ProfilerInputError``.
#: ההודעה של ``BROKEN_QUERY_SHAPE`` נשמרת מילה במילה מהגרסה הקודמת.
#: ⚠️ המפה הזו חייבת להישאר זהה לזו שב-``handlers/profiler_handler.py``,
#: ולכסות כל ``error_code`` שהשירות מגדיר. שני הדברים נאכפים בטסטים.
_PROFILER_INPUT_MESSAGES = {
    "PROFILER_INPUT_ERROR": "הבקשה לפרופיילר אינה תקינה.",
    "BROKEN_QUERY_SHAPE": "השאילתה מכילה נרמול שבור מגרסה ישנה. יש להשתמש בשאילתה המקורית או להקליט מחדש.",
    "INVALID_VERBOSITY": "רמת פירוט לא נתמכת ל-explain. בחר queryPlanner, executionStats או allPlansExecution.",
}

#: הודעה לקוד שאין לו ערך במפה. **לא** ``str(exc)``: טקסט חריגה באנגלית בפופאפ
#: עברי אינו הודעה למשתמש, וחשוב מכך — ``or str(exc)`` הפך את המפה מחוזה לרשות,
#: כך שקוד חדש בלי הודעה לא היה נכשל בשום מקום. הפער נאכף עכשיו בטסט.
_PROFILER_INPUT_FALLBACK_MESSAGE = "הבקשה לפרופיילר אינה תקינה."

#: מדיניות ה-timeout. משוכפלת ב-``handlers/profiler_handler.py``, והטסטים משווים
#: את **התגובות בפועל** של שתי המסגרות ולא את הקבועים — קבועים זהים אינם מוכיחים
#: שהתגובה משתמשת בהם.
_PROFILER_TIMEOUT_MESSAGE = (
    "ה-explain חרג ממגבלת הזמן. נסה שוב עם queryPlanner, או הגדל את PROFILER_EXPLAIN_MAX_TIME_MS."
)
_PROFILER_TIMEOUT_STATUS = 504


def _profiler_input_error_response(exc):
    """מתרגם שגיאת קלט של הפרופיילר ל-400 עם ``error_code``.

    קודם הראוטים זיהו את סוג השגיאה בחיפוש מחרוזת בתוך הודעת החריגה, ולכן כל
    ולידציה חדשה נפלה אוטומטית ל-500 עם stack trace.
    """
    code = str(getattr(exc, "error_code", "") or "PROFILER_INPUT_ERROR")
    message = _PROFILER_INPUT_MESSAGES.get(code)
    if message is None:
        # פער במפה. ההודעה המקורית לא נשלחת ללקוח, אבל גם לא נעלמת.
        logger.warning(
            "profiler_input_error_without_message",
            extra={"error_code": code, "error": str(exc)},
        )
        message = _PROFILER_INPUT_FALLBACK_MESSAGE
    return jsonify({"status": "error", "message": message, "error_code": code}), 400


#: הניב שבו גוף השאילתה נשלח. **מוצהר בבקשה ולא מוסק** — ראו ``_profiler_decode``.
PROFILER_ENCODING_JSON = "json"
PROFILER_ENCODING_EJSON = "extended_json"
PROFILER_ENCODINGS = frozenset({PROFILER_ENCODING_JSON, PROFILER_ENCODING_EJSON})


def _profiler_decode(value, encoding: str):
    """מפענח גוף שאילתה לפי הניב שהבקשה הצהירה עליו.

    **למה לא Extended JSON תמיד, על כל בקשה.** נמדד ש-``json_util.loads``
    בולע תווי דגל שאינו מכיר: השלד המנורמל
    ``{"$regex": "<value>", "$options": "<value>"}`` הופך אצלו ל-
    ``Regex('<value>', re.LOCALE|re.UNICODE)`` — כלומר רץ, ומחזיר אפס תוצאות.
    היום אותו קלט מייצר שגיאה **רועשת** ממונגו
    (``invalid flag in regex options: <``). החלפה גורפת הייתה הופכת שגיאה
    שרואים לתשובה שגויה בשקט, וזה בדיוק מה שהמנגנון הזה קיים כדי למנוע.

    לכן ברירת המחדל היא ``json``, זהה להתנהגות הקודמת עבור שאילתה שמוקלדת
    ביד ועבור ניתוח על השלד; רק מי שיודע שהוא נושא Extended JSON מצהיר על כך.
    """
    if encoding != PROFILER_ENCODING_EJSON:
        return value
    from bson import json_util

    try:
        return json_util.loads(json.dumps(value))
    except Exception as exc:
        raise ValueError("extended_json_decode_failed") from exc


@app.route("/api/profiler/explain", methods=["POST"])
def api_profiler_explain():
    if not _profiler_is_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    if not _profiler_rate_limit_ok():
        return jsonify({"status": "error", "message": "rate_limited"}), 429
    try:
        body = request.get_json(force=True, silent=False) or {}
    except Exception:
        return jsonify({"status": "error", "message": "invalid_json"}), 400
    collection = body.get("collection")
    query = body.get("query", {}) or {}
    pipeline = body.get("pipeline")
    verbosity = body.get("verbosity", "queryPlanner")
    encoding = body.get("encoding", PROFILER_ENCODING_JSON)
    if not collection:
        return jsonify({"status": "error", "message": "collection is required"}), 400
    # ``isinstance`` **לפני** בדיקת החברות, ולא רק בגלל קפדנות: ``x in frozenset``
    # קורא ל-``hash(x)``, ורשימה או מילון מגוף JSON זורקים שם ``TypeError`` —
    # נמדד — כלומר 500 במקום 400 על קלט לא תקין. זה מופע של ``CORE-PATTERNS``
    # U3: פעולה שמניחה טיפוס על ערך שהגיע מחוץ לתהליך.
    if not isinstance(encoding, str) or encoding not in PROFILER_ENCODINGS:
        return jsonify({"status": "error", "message": "invalid_encoding"}), 400
    try:
        query = _profiler_decode(query, encoding)
        if isinstance(pipeline, list):
            pipeline = _profiler_decode(pipeline, encoding)
    except ValueError:
        return jsonify({"status": "error", "message": "invalid_encoding"}), 400
    try:
        svc = _get_webapp_profiler_service()
        if isinstance(pipeline, list):
            explain = svc.get_aggregation_explain(collection=collection, pipeline=pipeline, verbosity=verbosity)
            return jsonify({"status": "success", "data": _serialize_aggregation_explain(explain)})
        explain = svc.get_explain_plan(collection=collection, query=query, verbosity=verbosity)
        return jsonify({"status": "success", "data": _serialize_explain_plan(explain)})
    except _ProfilerExplainTimeout as e:
        # תקרת הזמן של ה-explain. בלי הענף הזה זו הייתה תשובת 500 גנרית, שאי אפשר
        # להבחין בינה לבין קריסה — והמשתמש לא היה יודע שהפתרון הוא queryPlanner.
        logger.warning("api_profiler_explain_explain_timeout", extra={"error": str(e)})
        return jsonify({
            "status": "error",
            "message": _PROFILER_TIMEOUT_MESSAGE,
            "error_code": "EXPLAIN_TIMEOUT"
        }), _PROFILER_TIMEOUT_STATUS
    except _ProfilerInputError as e:
        # כל שגיאת קלט של הפרופיילר, לפי טיפוס ולא לפי טקסט ההודעה.
        return _profiler_input_error_response(e)
    except ValueError:
        logger.exception("api_profiler_explain_failed")
        return jsonify({"status": "error", "message": "internal_error"}), 500
    except Exception:
        logger.exception("api_profiler_explain_failed")
        return jsonify({"status": "error", "message": "internal_error"}), 500


@app.route("/api/profiler/recommendations", methods=["POST"])
def api_profiler_recommendations():
    if not _profiler_is_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    if not _profiler_rate_limit_ok():
        return jsonify({"status": "error", "message": "rate_limited"}), 429
    try:
        body = request.get_json(force=True, silent=False) or {}
    except Exception:
        return jsonify({"status": "error", "message": "invalid_json"}), 400
    collection = body.get("collection")
    query = body.get("query", {}) or {}
    pipeline = body.get("pipeline")
    verbosity = body.get("verbosity", "queryPlanner")
    encoding = body.get("encoding", PROFILER_ENCODING_JSON)
    if not collection:
        return jsonify({"status": "error", "message": "collection is required"}), 400
    # ``isinstance`` **לפני** בדיקת החברות, ולא רק בגלל קפדנות: ``x in frozenset``
    # קורא ל-``hash(x)``, ורשימה או מילון מגוף JSON זורקים שם ``TypeError`` —
    # נמדד — כלומר 500 במקום 400 על קלט לא תקין. זה מופע של ``CORE-PATTERNS``
    # U3: פעולה שמניחה טיפוס על ערך שהגיע מחוץ לתהליך.
    if not isinstance(encoding, str) or encoding not in PROFILER_ENCODINGS:
        return jsonify({"status": "error", "message": "invalid_encoding"}), 400
    try:
        query = _profiler_decode(query, encoding)
        if isinstance(pipeline, list):
            pipeline = _profiler_decode(pipeline, encoding)
    except ValueError:
        return jsonify({"status": "error", "message": "invalid_encoding"}), 400
    try:
        svc = _get_webapp_profiler_service()
        if isinstance(pipeline, list):
            explain = svc.get_aggregation_explain(collection=collection, pipeline=pipeline, verbosity=verbosity)
            recommendations = svc.analyze_aggregation_and_recommend(explain)
            return jsonify(
                {
                    "status": "success",
                    "data": {
                        "aggregation_explain": _serialize_aggregation_explain(explain),
                        "recommendations": [_serialize_recommendation(r) for r in recommendations],
                    },
                }
            )
        explain = svc.get_explain_plan(collection=collection, query=query, verbosity=verbosity)
        recommendations = svc.generate_recommendations(explain)
        return jsonify(
            {
                "status": "success",
                "data": {
                    "explain": _serialize_explain_plan(explain),
                    "recommendations": [_serialize_recommendation(r) for r in recommendations],
                },
            }
        )
    except _ProfilerExplainTimeout as e:
        # תקרת הזמן של ה-explain. בלי הענף הזה זו הייתה תשובת 500 גנרית, שאי אפשר
        # להבחין בינה לבין קריסה — והמשתמש לא היה יודע שהפתרון הוא queryPlanner.
        logger.warning("api_profiler_recommendations_explain_timeout", extra={"error": str(e)})
        return jsonify({
            "status": "error",
            "message": _PROFILER_TIMEOUT_MESSAGE,
            "error_code": "EXPLAIN_TIMEOUT"
        }), _PROFILER_TIMEOUT_STATUS
    except _ProfilerInputError as e:
        # כל שגיאת קלט של הפרופיילר, לפי טיפוס ולא לפי טקסט ההודעה.
        return _profiler_input_error_response(e)
    except ValueError:
        logger.exception("api_profiler_recommendations_failed")
        return jsonify({"status": "error", "message": "internal_error"}), 500
    except Exception:
        logger.exception("api_profiler_recommendations_failed")
        return jsonify({"status": "error", "message": "internal_error"}), 500


@app.route("/api/profiler/analyze", methods=["POST"])
def api_profiler_analyze():
    """Alias 1:1 למדריך: POST /api/profiler/analyze -> recommendations."""
    return api_profiler_recommendations()


@app.route("/api/profiler/collection/<name>/stats", methods=["GET"])
def api_profiler_collection_stats(name: str):
    if not _profiler_is_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    if not _profiler_rate_limit_ok():
        return jsonify({"status": "error", "message": "rate_limited"}), 429
    try:
        svc = _get_webapp_profiler_service()
        stats = svc.get_collection_stats(name)
        return jsonify({"status": "success", "data": stats})
    except Exception:
        logger.exception("api_profiler_collection_stats_failed")
        return jsonify({"status": "error", "message": "internal_error"}), 500


def _db_health_token() -> str:
    return str(os.getenv("DB_HEALTH_TOKEN", "") or "").strip()


def _db_health_is_authorized() -> bool:
    """אימות Bearer token עבור /api/db/* (הגנה על מידע רגיש)."""
    token = _db_health_token()
    if not token:
        return False
    auth = str(request.headers.get("Authorization", "") or "")
    if not auth.startswith("Bearer "):
        # fallback: admin session (webapp)
        try:
            uid = session.get("user_id")
            if uid is not None and is_admin(int(uid)) and not is_impersonating_safe():
                return True
        except Exception:
            pass
        return False
    provided = auth[7:].strip()
    try:
        return hmac.compare_digest(provided, token)
    except Exception:
        return False


def _maintenance_cleanup_is_authorized() -> bool:
    """אימות token עבור Endpoint תחזוקה.

    מאפשר token גם ב-query string (?token=...) כדי לתמוך בהרצה מדפדפן/טאבלט
    ללא יכולת לשלוח Headers מותאמים אישית.

    חשוב: אנחנו לא מרחיבים את ההתנהגות הזו ל-/api/db/* כדי לא להחליש אבטחה שם.
    """
    token = _db_health_token()
    if not token:
        return False

    auth = str(request.headers.get("Authorization", "") or "")
    provided = ""
    if auth.startswith("Bearer "):
        provided = auth[7:].strip()
    else:
        try:
            provided = str(request.args.get("token") or "").strip()
        except Exception:
            provided = ""

    if not provided:
        return False
    try:
        return hmac.compare_digest(provided, token)
    except Exception:
        return False


_WEBAPP_DB_HEALTH_SERVICE = None

# Throttling ל-collStats (Per-process). מגן על DB מפני הרצות תכופות.
_DB_HEALTH_COLLECTIONS_LAST_REQUEST_MONO: Optional[float] = None
_DB_HEALTH_COLLECTIONS_COOLDOWN_LOCK = threading.Lock()


def _get_webapp_db_health_service():
    """מחזיר service יציב ל-WebApp (Flask).

    הערה: ב-Flask תחת WSGI, שימוש ב-Motor יכול להישבר בגלל event loop שונה בין בקשות.
    לכן אנחנו משתמשים בגרסה סינכרונית כדי להימנע מ-asyncio ב-WSGI.
    """
    global _WEBAPP_DB_HEALTH_SERVICE
    current_service = _WEBAPP_DB_HEALTH_SERVICE
    if current_service is not None:
        if isinstance(current_service, SyncDatabaseHealthService):
            # בדוק שה-service עדיין תקף (ה-client לא None)
            try:
                if current_service._client is not None:
                    return current_service
                # אם ה-client הוא None, נאתחל מחדש
                logger.warning("db_health_service_client_is_none, reinitializing")
            except Exception:
                pass  # אם יש שגיאה, נאתחל מחדש
        # Avoid closing a new instance created by another thread.
        if current_service is _WEBAPP_DB_HEALTH_SERVICE:
            _WEBAPP_DB_HEALTH_SERVICE = None
            close_fn = getattr(current_service, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    logger.warning("db_health_service_close_failed", exc_info=True)

    # ודא שה-client/db של ה-WebApp מאותחל
    _db = get_db()
    _client = globals().get("client")

    # שימוש ב-instance attributes במקום class attributes לאמינות
    class _ManagerLike:
        def __init__(self, mongo_client, mongo_db):
            self.client = mongo_client
            self.db = mongo_db

    if _client is None:
        logger.error("db_health_service: client is None after get_db()")

    _WEBAPP_DB_HEALTH_SERVICE = SyncDatabaseHealthService(_ManagerLike(_client, _db))
    return _WEBAPP_DB_HEALTH_SERVICE


@app.route('/api/db/pool', methods=['GET'])
def api_db_pool():
    """GET /api/db/pool - מצב Connection Pool."""
    if not _db_health_token():
        return jsonify({"error": "disabled"}), 403
    if not _db_health_is_authorized():
        return jsonify({"error": "unauthorized"}), 401
    try:
        svc = _get_webapp_db_health_service()
        pool = svc.get_pool_status()
        return jsonify(pool.to_dict())
    except Exception as e:
        logger.exception("api_db_pool_failed")
        return jsonify({"error": "failed", "message": "internal_error"}), 500


@app.route('/api/db/ops', methods=['GET'])
def api_db_ops():
    """GET /api/db/ops - פעולות איטיות פעילות."""
    if not _db_health_token():
        return jsonify({"error": "disabled"}), 403
    if not _db_health_is_authorized():
        return jsonify({"error": "unauthorized"}), 401
    try:
        threshold = int(request.args.get("threshold_ms", "1000"))
    except Exception:
        threshold = 1000
    include_system = str(request.args.get("include_system", "")).lower() == "true"
    try:
        svc = _get_webapp_db_health_service()
        ops = svc.get_current_operations(threshold_ms=threshold, include_system=include_system)
        return jsonify(
            {
                "count": len(ops),
                "threshold_ms": threshold,
                "operations": [op.to_dict() for op in ops],
            }
        )
    except Exception as e:
        logger.exception("api_db_ops_failed")
        return jsonify({"error": "failed", "message": "internal_error"}), 500


@app.route('/api/db/collections', methods=['GET'])
def api_db_collections():
    """GET /api/db/collections - סטטיסטיקות collections."""
    if not _db_health_token():
        return jsonify({"error": "disabled"}), 403
    if not _db_health_is_authorized():
        return jsonify({"error": "unauthorized"}), 401

    # Cooldown: הגנה על collStats (כבד) מפני הרצות תכופות.
    try:
        cooldown_sec = int(os.getenv("DB_HEALTH_COLLECTIONS_COOLDOWN_SEC", "30"))
    except Exception:
        cooldown_sec = 30
    cooldown_sec = max(0, cooldown_sec)

    start_mono = time.monotonic()
    if cooldown_sec > 0:
        # אדמין/משתמש מוחרג: לא נחסום עם cooldown בזמן פיתוח/תחזוקה
        if _is_rate_limit_exempt_user():
            cooldown_sec = 0

        global _DB_HEALTH_COLLECTIONS_LAST_REQUEST_MONO
        with _DB_HEALTH_COLLECTIONS_COOLDOWN_LOCK:
            last = _DB_HEALTH_COLLECTIONS_LAST_REQUEST_MONO
            if last is not None:
                elapsed = start_mono - float(last)
                if elapsed < cooldown_sec:
                    remaining = max(0.0, float(cooldown_sec) - elapsed)
                    retry_after_sec = max(1, int(math.ceil(remaining)))
                    logger.info(
                        "api_db_collections_rate_limited",
                        extra={
                            "retry_after_sec": retry_after_sec,
                            "cooldown_sec": cooldown_sec,
                        },
                    )
                    resp = jsonify({"error": "rate_limited", "retry_after_sec": retry_after_sec})
                    resp.status_code = 429
                    resp.headers["Retry-After"] = str(retry_after_sec)
                    return resp

            # Mark-as-started כדי למנוע הרצות מקביליות (per-process).
            _DB_HEALTH_COLLECTIONS_LAST_REQUEST_MONO = start_mono

    collection = request.args.get("collection")
    try:
        svc = _get_webapp_db_health_service()
        stats = svc.get_collection_stats(collection_name=collection)
        duration_ms = int((time.monotonic() - start_mono) * 1000)
        logger.info(
            "api_db_collections_loaded",
            extra={
                "duration_ms": duration_ms,
                "count": len(stats),
                "collection": collection or "",
            },
        )
        return jsonify({"count": len(stats), "collections": [s.to_dict() for s in stats]})
    except Exception as e:
        logger.exception("api_db_collections_failed")
        return jsonify({"error": "failed", "message": "internal_error"}), 500


@app.route('/api/db/<collection>/documents', methods=['GET'])
def api_db_collection_documents(collection: str):
    """GET /api/db/{collection}/documents - שליפת מסמכים מ-collection."""
    if not _db_health_token():
        return jsonify({"error": "disabled"}), 403
    if not _db_health_is_authorized():
        return jsonify({"error": "unauthorized"}), 401

    # פרסור פרמטרים עם ברירות מחדל
    try:
        skip = int(request.args.get("skip", "0"))
        limit = int(request.args.get("limit", "20"))
    except Exception:
        return jsonify({"error": "invalid_params", "message": "skip and limit must be integers"}), 400

    if skip < 0 or limit < 1:
        return jsonify({"error": "invalid_params", "message": "skip >= 0, limit >= 1"}), 400
    if skip > MAX_SKIP:
        return jsonify({"error": "invalid_params", "message": f"skip cannot exceed {MAX_SKIP}"}), 400

    filters: Dict[str, Any] = {}
    user_id_raw = clean_db_health_filter_value(request.args.get("userId") or request.args.get("user_id"), 40)
    status_raw = clean_db_health_filter_value(request.args.get("status"), 40)
    file_id_raw = clean_db_health_filter_value(request.args.get("fileId") or request.args.get("file_id"), 120)
    sort_raw = clean_db_health_filter_value(request.args.get("sort"), 20)

    sort_value = sort_raw or None

    if user_id_raw:
        try:
            filters["user_id"] = int(user_id_raw)
        except Exception:
            filters["user_id"] = user_id_raw
    if status_raw:
        filters["status"] = status_raw
    if file_id_raw:
        filters["file_id"] = file_id_raw

    try:
        svc = _get_webapp_db_health_service()
        result = svc.get_documents(
            collection_name=collection,
            skip=skip,
            limit=limit,
            filters=filters or None,
            sort=sort_value,
        )
        return jsonify(result)
    except InvalidCollectionNameError as e:
        return jsonify({"error": "invalid_collection_name", "message": str(e)}), 400
    except CollectionAccessDeniedError as e:
        return jsonify({"error": "access_denied", "message": str(e)}), 403
    except Exception:
        logger.exception("api_db_collection_documents_failed")
        return jsonify({"error": "failed", "message": "internal_error"}), 500


@app.route('/api/db/health', methods=['GET'])
def api_db_health():
    """GET /api/db/health - סיכום בריאות כללי."""
    if not _db_health_token():
        return jsonify({"error": "disabled"}), 403
    if not _db_health_is_authorized():
        return jsonify({"error": "unauthorized"}), 401
    try:
        svc = _get_webapp_db_health_service()
        summary = svc.get_health_summary()
        return jsonify(summary)
    except Exception as e:
        logger.exception("api_db_health_failed")
        return jsonify({"error": "failed", "message": "internal_error"}), 500


def _profiler_persistence() -> tuple[str, int]:
    """שם האוסף וזמן השמירה של הפרופיילר, מהמקור היחיד שמגדיר אותם.

    שניהם מוגדרים על ``PersistentQueryProfilerService`` ונקראים משם גם ב-
    ``DatabaseManager._create_profiler_indexes``. שם האוסף היה קשיח כאן קודם
    (``db.slow_queries_log``), כך ששינוי של ``COLLECTION_NAME`` היה מותיר את
    התחזוקה מנקה את האוסף הישן בזמן שהחדש מתנפח בלי בקרה.
    """
    from services.query_profiler_service import PersistentQueryProfilerService  # type: ignore

    return (
        str(PersistentQueryProfilerService.COLLECTION_NAME),
        int(PersistentQueryProfilerService.TTL_SECONDS),
    )


def _metrics_persistence() -> tuple[str, int, str]:
    """שם האוסף, חלון השמירה ושם אינדקס ה-TTL של ``service_metrics``.

    כולם נקראים מ-``monitoring/metrics_storage.py`` — הכותב היחיד לאוסף — ולא
    קשיחים כאן. שם האוסף ניתן להגדרה ב-``METRICS_COLLECTION``, ושם קשיח כאן היה
    מנקה את האוסף הלא נכון; חלון השמירה היה ``86400`` קשיח, בסתירה לטווחים
    שהדשבורד וה-warmup מבקשים.
    """
    from monitoring.metrics_storage import (  # type: ignore
        METRICS_TTL_INDEX_NAME,
        metrics_collection_name,
        metrics_ttl_seconds,
    )

    return (metrics_collection_name(), int(metrics_ttl_seconds()), str(METRICS_TTL_INDEX_NAME))


@app.route("/api/debug/maintenance_cleanup", methods=["GET"])
def api_debug_maintenance_cleanup():
    """GET /api/debug/maintenance_cleanup

    Endpoint תחזוקה קבוע:
    - מחיקה מלאה של slow_queries_log + service_metrics
    - הגדרת TTL:
      - slow_queries_log.timestamp => PersistentQueryProfilerService.TTL_SECONDS
      - service_metrics.ts => monitoring.metrics_storage.metrics_ttl_seconds()
    - ניקוי אינדקסים ב-code_snippets להשארת מינימום קריטי

    שני הערכים נקראים ממי שמגדיר אותם, ולא קשיחים כאן. קודם היה כאן ``86400``
    קשיח — 24 שעות — בזמן שהדשבורד מציע טווח של 30 יום וה-warmup שואל 30 יום
    אחורה בכל עלייה. כלומר הרצה אחת של ה-endpoint הזה הייתה מרוקנת בשקט את שתי
    התצוגות האלה. אותו ערך מייצר גם את האינדקס ב-
    ``DatabaseManager._create_metrics_indexes``.

    ה-TTL על ``service_metrics.timestamp`` הוסר: **אף כותב אינו מייצר שדה בשם
    ``timestamp`` באוסף הזה** (הכותב היחיד הוא ``monitoring/metrics_storage.py``
    והוא כותב ``ts``), ולכן האינדקס ההוא עלה בכל כתיבה ולא מחק מסמך אחד.

    הרשאות:
    - דורש DB_HEALTH_TOKEN
    - מאפשר Bearer header, או query param (?token=...) רק ב-endpoint הזה.
    """
    if not _db_health_token():
        return jsonify({"error": "disabled"}), 403
    if not _maintenance_cleanup_is_authorized():
        return jsonify({"error": "unauthorized"}), 401

    preview = str(request.args.get("preview") or "").lower() in {"1", "true", "yes", "on"}

    def _ensure_ttl_index(coll: Any, *, field: str, expire_seconds: int, index_name: str) -> dict:
        """מוודא שקיים אינדקס TTL עם החלון המבוקש.

        ⚠️ הסדר הוא drop ואז create, ולכן **כשל ביצירה משאיר את האוסף בלי TTL
        בכלל** — מצב גרוע מזה שלפני הקריאה. לכן ההגדרה שהופלה נשמרת, ומשוחזרת
        אם היצירה נכשלה.
        """
        info_before: dict = {}
        try:
            info_before = coll.index_information() or {}
        except Exception:
            info_before = {}

        existing_meta = info_before.get(index_name) if isinstance(info_before, dict) else None
        if isinstance(existing_meta, dict):
            try:
                existing_expire = existing_meta.get("expireAfterSeconds")
                existing_key = existing_meta.get("key")
                if existing_expire == int(expire_seconds) and existing_key == [(field, 1)]:
                    return {
                        "name": index_name,
                        "field": field,
                        "expireAfterSeconds": int(expire_seconds),
                        "status": "exists",
                    }
            except Exception:
                pass

        # drop conflicting index with same name (best-effort)
        dropped_meta = None
        if not preview:
            try:
                coll.drop_index(index_name)
                dropped_meta = existing_meta if isinstance(existing_meta, dict) else None
            except Exception:
                pass

        try:
            created_name = None
            if not preview:
                created_name = coll.create_index(
                    [(field, 1)],
                    name=index_name,
                    expireAfterSeconds=int(expire_seconds),
                    background=True,
                )
            return {
                "name": str(created_name or index_name),
                "field": field,
                "expireAfterSeconds": int(expire_seconds),
                "status": "planned" if preview else "created",
            }
        except Exception as e:
            return {
                "name": index_name,
                "field": field,
                "expireAfterSeconds": int(expire_seconds),
                "status": "error",
                "error": str(e),
                "restored_previous_index": restore_dropped_index(coll, index_name, dropped_meta),
            }

    def _should_keep_code_snippets_index(index_name: str, meta: Any) -> bool:
        if index_name in {"_id_", "search_text_idx", "unique_file_name", "user_id", "user_updated_at"}:
            return True
        if not isinstance(meta, dict):
            return False
        key = meta.get("key")
        # single-field user_id index (name can vary: user_id_1, user_id_idx, etc.)
        if key in ([("user_id", 1)], [("user_id", -1)]):
            return True
        # default UI sort index: (user_id, updated_at desc)
        if key in (
            [("user_id", 1), ("updated_at", -1)],
            [("updated_at", -1), ("user_id", 1)],
            [("user_id", -1), ("updated_at", -1)],
            [("updated_at", -1), ("user_id", -1)],
        ):
            return True
        # unique (user_id, file_name)
        try:
            if bool(meta.get("unique")) and key in (
                [("user_id", 1), ("file_name", 1)],
                [("file_name", 1), ("user_id", 1)],
                [("user_id", 1), ("file_name", -1)],
                [("file_name", -1), ("user_id", 1)],
                [("user_id", -1), ("file_name", 1)],
                [("file_name", 1), ("user_id", -1)],
                [("user_id", -1), ("file_name", -1)],
                [("file_name", -1), ("user_id", -1)],
            ):
                return True
        except Exception:
            pass
        return False

    try:
        # ⚠️ מוקדם בכוונה, ובתוך ה-try: ה-endpoint הזה מוחק מסמכים ומפיל
        # אינדקסים. כל מה שיכול להיכשל בלי לגעת ב-DB חייב להיכשל **לפני**
        # הפעולות ההרסניות, אחרת כשל בייבוא מחזיר 500 אחרי שהנתונים כבר נמחקו
        # והאינדקס הישן הופל. ובתוך ה-try כדי שהכשל יחזור כ-JSON ולא כדף HTML
        # של Flask — זה ה-endpoint שלקוחות מצפים ממנו לחוזה JSON קבוע.
        from monitoring.metrics_storage import stale_ttl_indexes  # type: ignore
        from services.index_maintenance import (  # type: ignore
            drop_indexes_recording,
            restore_dropped_index,
            restore_indexes,
        )

        profiler_collection, profiler_ttl_seconds = _profiler_persistence()
        metrics_collection, metrics_ttl_seconds_value, metrics_ttl_index = _metrics_persistence()

        db = get_db()
        slow_queries_coll = db[profiler_collection]
        service_metrics_coll = db[metrics_collection]

        # Purge logs
        deleted_slow = 0
        deleted_metrics = 0
        if not preview:
            slow_res = slow_queries_coll.delete_many({})
            metrics_res = service_metrics_coll.delete_many({})
            deleted_slow = int(getattr(slow_res, "deleted_count", 0) or 0)
            deleted_metrics = int(getattr(metrics_res, "deleted_count", 0) or 0)

        service_metrics_pre_drop: dict[str, Any]
        # שרידי TTL מגרסאות קודמות: זה שחוסם את היצירה (אותו מפתח, שם אחר),
        # וגם זה שאינו חוסם ואינו מוחק — ``ttl_cleanup`` על ``timestamp``, שדה
        # שאין לו כותב באוסף. השני לא נראה לאף אחד והיה נשאר לנצח.
        stale = stale_ttl_indexes(service_metrics_coll, keep_name=metrics_ttl_index)
        pre_drop_recorded: list = []
        if preview:
            service_metrics_pre_drop = {"planned_drop": stale}
        else:
            # ⚠️ ההגדרות נשמרות לפני ההפלה. אחד השרידים הוא לרוב אינדקס TTL
            # **עובד** בשם אחר, וכשל ביצירה שאחריו היה משאיר את האוסף עם פחות
            # ממה שהיה לו כשנכנסנו.
            dropped_pre, pre_drop_recorded = drop_indexes_recording(service_metrics_coll, stale)
            service_metrics_pre_drop = {"dropped": dropped_pre}

        # TTL indexes
        ttl_results = {
            profiler_collection: _ensure_ttl_index(
                slow_queries_coll,
                field="timestamp",
                # מקור אמת יחיד. אותו אינדקס נוצר גם ב-DatabaseManager._create_profiler_indexes;
                # אם שני המקומות יתפצלו, כל הרצת תחזוקה תפיל ותיצור אותו מחדש.
                expire_seconds=profiler_ttl_seconds,
                index_name="ttl_cleanup",
            ),
            "service_metrics_ts": _ensure_ttl_index(
                service_metrics_coll,
                field="ts",
                expire_seconds=metrics_ttl_seconds_value,
                index_name=metrics_ttl_index,
            ),
        }
        # כשל ביצירה: מחזירים את מה שהפלנו, כדי שהאוסף לא יישאר בלי שום TTL.
        # ``_ensure_ttl_index`` מחזיר רק את האינדקס ש**הוא** הפיל (לפי השם
        # המבוקש), ולכן השרידים שהופלו כאן צריכים את המסלול הזה.
        metrics_entry = ttl_results.get("service_metrics_ts")
        if pre_drop_recorded and isinstance(metrics_entry, dict) and metrics_entry.get("status") == "error":
            service_metrics_pre_drop["restored"] = restore_indexes(service_metrics_coll, pre_drop_recorded)

        ttl_results["service_metrics_pre_drop"] = service_metrics_pre_drop

        # code_snippets indexes cleanup
        code_snippets = db.code_snippets
        try:
            idx_info = code_snippets.index_information() or {}
        except Exception:
            idx_info = {}

        indexes_before = sorted([str(k) for k in (idx_info or {}).keys()])
        indexes_before_details: dict[str, dict] = {}
        for k, meta in (idx_info or {}).items():
            if not isinstance(meta, dict):
                continue
            name = str(k)
            indexes_before_details[name] = {
                "key": meta.get("key"),
                "unique": bool(meta.get("unique")) if "unique" in meta else False,
                "expireAfterSeconds": meta.get("expireAfterSeconds"),
                "weights": meta.get("weights"),
                "default_language": meta.get("default_language"),
            }
        dropped: list[str] = []
        kept: list[str] = []
        drop_errors: dict[str, str] = {}

        for name, meta in sorted((idx_info or {}).items(), key=lambda kv: str(kv[0])):
            idx_name = str(name)
            if _should_keep_code_snippets_index(idx_name, meta):
                kept.append(idx_name)
                continue
            try:
                if preview:
                    dropped.append(idx_name)  # planned
                else:
                    code_snippets.drop_index(idx_name)
                    dropped.append(idx_name)
            except Exception as e:
                drop_errors[idx_name] = str(e)

        # Ensure critical UI sort index exists (user_id + updated_at desc)
        ensured: dict[str, Any] = {"name": "user_updated_at", "key": [("user_id", 1), ("updated_at", -1)]}
        if preview:
            ensured["status"] = "planned"
        else:
            try:
                code_snippets.create_index(
                    [("user_id", 1), ("updated_at", -1)],
                    name="user_updated_at",
                    background=True,
                )
                ensured["status"] = "created_or_exists"
            except Exception as e:
                ensured["status"] = "error"
                ensured["error"] = str(e)

        try:
            idx_info_after = code_snippets.index_information() or {}
        except Exception:
            idx_info_after = {}
        indexes_after = sorted([str(k) for k in (idx_info_after or {}).keys()])

        # ⚠️ ``ok`` נגזר מהתוצאה ולא קבוע. קודם הוא היה ``True`` תמיד, גם כשיצירת
        # ה-TTL נכשלה — כלומר 200 ו"הכל בסדר" על אוסף שנשאר בלי אינדקס TTL. זה
        # דפוס K11: הכשל מדווח בערך החזרה, ואף אחד לא בודק אותו.
        ttl_failed = sorted(
            key
            for key, entry in ttl_results.items()
            if isinstance(entry, dict) and entry.get("status") == "error"
        )

        return jsonify(
            {
                "ok": not ttl_failed,
                "ttl_failures": ttl_failed,
                "preview": preview,
                "deleted_documents": {
                    # שם האוסף בפועל, לא מחרוזת קשיחה: ``METRICS_COLLECTION``
                    # מסיט את הכותב, והדיווח היה מייחס את המחיקה לאוסף אחר.
                    profiler_collection: deleted_slow,
                    metrics_collection: deleted_metrics,
                    "total": deleted_slow + deleted_metrics,
                },
                "ttl": ttl_results,
                "indexes": {
                    "collection": "code_snippets",
                    "before": indexes_before,
                    "before_details": indexes_before_details,
                    "after": indexes_after,
                    "dropped": dropped,
                    "kept": kept,
                    "drop_errors": drop_errors,
                    "ensured": ensured,
                },
            }
        ), (200 if not ttl_failed else 500)
    except Exception:
        logger.exception("api_debug_maintenance_cleanup_failed")
        return jsonify({"ok": False, "error": "failed", "message": "internal_error"}), 500


@app.route('/admin/stats')
@admin_required
def admin_stats_page():
    """מסך אדמין להצגת פעילות משתמשים במערכת."""
    fallback_summary = {'total_users': 0, 'active_today': 0, 'active_week': 0}
    try:
        summary_raw = user_stats.get_all_time_stats() or {}
        summary = {
            'total_users': int(summary_raw.get('total_users') or 0),
            'active_today': int(summary_raw.get('active_today') or 0),
            'active_week': int(summary_raw.get('active_week') or 0),
        }
        weekly_users = user_stats.get_weekly_stats() or []
        weekly_limit = 100
        displayed_users = weekly_users[:weekly_limit]
        total_actions = sum(int(u.get('total_actions') or 0) for u in displayed_users)
        return render_template(
            'admin_stats.html',
            summary=summary,
            weekly_users=displayed_users,
            weekly_limit=weekly_limit,
            total_actions=total_actions,
            generated_at=format_datetime_display(datetime.now(timezone.utc)),
        )
    except Exception:
        logger.exception("Error in admin stats page")
        return render_template(
            'admin_stats.html',
            summary=fallback_summary,
            weekly_users=[],
            weekly_limit=0,
            total_actions=0,
            error="אירעה שגיאה בטעינת הנתונים. נסה שוב מאוחר יותר.",
            generated_at=format_datetime_display(datetime.now(timezone.utc)),
        ), 500


@app.route('/admin/observability')
@admin_required
def admin_observability_page():
    """מסך Observability Dashboard המציג התראות, גרפים ואגרגציות."""
    return render_template(
        'admin_observability.html',
        default_range='24h',
        default_page=1,
    )


@app.route('/admin/rules')
@admin_required
def admin_rules_page():
    """מסך אדמין למנוע כללים ויזואלי (Visual Rule Engine)."""
    return render_template('admin_rules.html')


#: הטאבים של ``/admin/mcp``, לפי ``data-panel`` בתבנית. הערך מגיע משורת
#: השאילתה, ולכן הוא עובר רשימה לבנה ולא נכתב לדף כמו שהוא.
_MCP_TABS = ("health", "navigation", "missing")

#: באיזה טאב יושבת כל טבלה שאפשר למיין. קישור מיון חייב להחזיר את המשתמש
#: לטאב שבו הטבלה נמצאת — אחרת הלחיצה מקפיצה אותו לטאב הראשון, והטבלה
#: שאותה מיין נעלמת מהמסך.
_MCP_TABLE_TAB = {"tools": "health", "sessions": "navigation"}


def _mcp_arg(value, allowed, default=""):
    """בוחר ערך מרשימה לבנה, או מחזיר את ברירת המחדל.

    **בדיקת הטיפוס קודמת לבדיקת החברות, וזה לא נימוס.** ``in`` על מילון
    או קבוצה מחשב ``hash(value)``, וערך לא-hashable זורק ``TypeError``
    במקום להחזיר ``False`` — כלומר 500 לפני שהוולידציה הספיקה לומר מה לא
    תקין. ``request.args.get`` מחזיר מחרוזת היום, והגבול נבדק בגבול.
    """
    if isinstance(value, str) and value in allowed:
        return value
    return default


@app.route('/admin/mcp')
@admin_required
def admin_mcp_page():
    """מסך אדמין לנתוני MCP analytics מ-PostHog.

    ארבעת האנדפוינטים נקראים בצד השרת, כי המפתח של PostHog אינו יכול להגיע
    לדפדפן. השירות לעולם אינו זורק ומדווח כשל ב-``error_code``, ולכן כל טאב
    מקבל את המצב שלו בנפרד: אנדפוינט אחד שנכשל אינו מחשיך את האחרים.

    **המיון נעשה כאן ולא בדפדפן.** טבלת הסשנים מציגה חלק מהאוכלוסייה, ומיון
    של מה שנטען בלבד היה מחזיר את המקסימום מתוך אותו חלק ומציג אותו
    כמקסימום — בלי שום סימן על המסך שהשורה שחיפשו לא נטענה כלל. לכן בקשת
    מיון מושכת את כל השורות (``NAVIGATION_SORT_FETCH_LIMIT``), ממיינת, ורק
    אז חותכת חזרה לגודל התצוגה.
    """
    from dataclasses import replace as _replace

    from services.mcp_analytics_service import (
        ENDPOINT_MISSING_CAPABILITIES,
        ENDPOINT_NAVIGATION_COST,
        ENDPOINT_TOOL_FAILURES,
        ENDPOINT_TOOL_HEALTH,
        NAVIGATION_COST_LIMIT,
        NAVIGATION_SORT_FETCH_LIMIT,
        NAVIGATION_SORT_FIELDS,
        SORT_ASC,
        SORT_DESC,
        TOOL_FAILURES_LIMIT,
        TOOL_HEALTH_SORT_FIELDS,
        EndpointResult,
        TableSort,
        get_mcp_analytics_service,
        sort_endpoint,
        with_latency_ratio,
    )

    generated_at = format_datetime_display(datetime.now(timezone.utc))
    service = get_mcp_analytics_service()

    # --- מה ביקשו בשורת השאילתה ---
    # לכל טבלה זוג פרמטרים משלה. פרמטר ``sort`` אחד משותף היה דו-משמעי:
    # לשתי הטבלאות יש עמודה בשם ``errors``, ואי אפשר לדעת על מי הכוונה.
    active_tab = _mcp_arg(request.args.get("tab"), _MCP_TABS, "health")
    sort_state = {
        "tools": (
            _mcp_arg(request.args.get("tools_sort"), TOOL_HEALTH_SORT_FIELDS),
            _mcp_arg(request.args.get("tools_dir"), (SORT_ASC, SORT_DESC), SORT_DESC),
        ),
        "sessions": (
            _mcp_arg(request.args.get("sessions_sort"), NAVIGATION_SORT_FIELDS),
            _mcp_arg(request.args.get("sessions_dir"), (SORT_ASC, SORT_DESC), SORT_DESC),
        ),
    }

    def mcp_sort_href(table, field=""):
        """הקישור שאליו מצביעה כותרת עמודה, או צ'יפ האיפוס (``field`` ריק).

        שלושה מצבים ולא שניים: עמודה חדשה מתחילה ביורד, לחיצה שנייה הופכת
        לעולה, ולחיצה שלישית **חוזרת לברירת המחדל** — כי "להפוך כיוון" לבדו
        אינו מאפשר לבטל מיון.

        המצב של הטבלה השנייה נשמר בקישור: מי שמיין את טבלת הכלים ואז מיין
        את הסשנים לא אמור לגלות שהמיון הראשון נמחק.
        """
        current_field, current_direction = sort_state[table]
        if not field or (current_field == field and current_direction == SORT_ASC):
            chosen, direction = "", SORT_DESC
        elif current_field != field:
            chosen, direction = field, SORT_DESC
        else:
            chosen, direction = field, SORT_ASC

        wanted = dict(sort_state)
        wanted[table] = (chosen, direction)
        params = {"tab": _MCP_TABLE_TAB[table]}
        for name, (name_field, name_direction) in wanted.items():
            if name_field:
                params[f"{name}_sort"] = name_field
                params[f"{name}_dir"] = name_direction
        return url_for("admin_mcp_page", **params)

    # נבנה לפני הבלוק כדי שהקישורים יופיעו גם כשהשליפה נכשלת: הם אינם תלויים
    # בנתונים, והם בדיוק מה שאדמין צריך כשהעמוד לא הצליח להביא אותם.
    try:
        posthog_links = service.posthog_links()
    except Exception:
        logger.exception("Error building PostHog links for the MCP page")
        posthog_links = {}

    common = {
        "navigation_limit": NAVIGATION_COST_LIMIT,
        "failures_limit": TOOL_FAILURES_LIMIT,
        "posthog_links": posthog_links,
        "generated_at": generated_at,
        "active_tab": active_tab,
        "sort_href": mcp_sort_href,
    }

    try:
        # התקרה הגדולה נדרשת רק כשמיינו: במסלול ברירת המחדל שום דבר לא זז.
        sessions_field, sessions_direction = sort_state["sessions"]
        results = service.get_dashboard(
            navigation_limit=NAVIGATION_SORT_FETCH_LIMIT if sessions_field else None
        )

        tool_health = results[ENDPOINT_TOOL_HEALTH]
        # עמודת היחס נגזרת כאן ולא ב-PostHog, ולכן היא מתווספת לפני המיון —
        # אחרת אי אפשר למיין לפיה.
        if tool_health.ok and tool_health.rows:
            tool_health = _replace(tool_health, rows=with_latency_ratio(tool_health.rows))
        navigation_cost = results[ENDPOINT_NAVIGATION_COST]

        tools_field, tools_direction = sort_state["tools"]
        tools_sort = TableSort()
        if tools_field and tool_health.ok:
            tool_health, tools_sort = sort_endpoint(
                tool_health,
                tools_field,
                TOOL_HEALTH_SORT_FIELDS[tools_field],
                tools_direction,
            )

        sessions_sort = TableSort()
        if sessions_field and navigation_cost.ok:
            navigation_cost, sessions_sort = sort_endpoint(
                navigation_cost,
                sessions_field,
                NAVIGATION_SORT_FIELDS[sessions_field],
                sessions_direction,
                display_limit=NAVIGATION_COST_LIMIT,
            )

        return render_template(
            'admin_mcp.html',
            tool_health=tool_health,
            tool_failures=results[ENDPOINT_TOOL_FAILURES],
            navigation_cost=navigation_cost,
            missing_capabilities=results[ENDPOINT_MISSING_CAPABILITIES],
            tools_sort=tools_sort,
            sessions_sort=sessions_sort,
            **common,
        )
    except Exception:
        logger.exception("Error in admin MCP analytics page")
        # השירות לא אמור להגיע לכאן; אם הגיע, העמוד עדיין נטען עם הודעה
        # במקום 500 גנרי — כמו בשאר עמודי האדמין.
        failed = EndpointResult(
            error_code="unavailable",
            error_detail="אירעה שגיאה בטעינת הנתונים. נסה שוב מאוחר יותר.",
        )
        return render_template(
            'admin_mcp.html',
            tool_health=failed,
            tool_failures=failed,
            navigation_cost=failed,
            missing_capabilities=failed,
            tools_sort=TableSort(),
            sessions_sort=TableSort(),
            **common,
        ), 500


@app.route('/admin/config-inspector')
@admin_required
def admin_config_inspector_page():
    """דף Config Inspector לאדמינים: סקירה של משתני סביבה וקונפיגורציה."""
    from services.config_inspector_service import ConfigStatus, get_config_service

    # קבלת פרמטרים לסינון
    category = request.args.get("category", "")
    status = request.args.get("status", "")

    # המרת סטטוס לאנום
    status_filter = None
    if status:
        try:
            status_filter = ConfigStatus(status)
        except ValueError:
            status_filter = None

    # קבלת הנתונים מהשירות
    service = get_config_service()
    overview = service.get_config_overview(
        category_filter=category or None,
        status_filter=status_filter,
    )
    category_summary = service.get_category_summary()
    missing_required = service.validate_required()
    # עמוד 2: משתני שירותים אחרים (bot/mcp/scripts) — מטא-דאטה בלבד, בלי Status/Active Value
    other_services = service.get_other_services_entries()

    return render_template(
        "admin_config_inspector.html",
        overview=overview,
        category_summary=category_summary,
        missing_required=missing_required,
        other_services=other_services,
        selected_category=category,
        selected_status=status,
        statuses=[s.value for s in ConfigStatus],
    )


# ---------------------------------------------------------------------------
# אינדקס התיעוד — העמוד וה-API שלו (``services/docs_index_service.py``)
#
# העמוד הוא שלד, והנתונים נטענים מ-``/api/docs-index``. כל ראוט API עובר ב-``admin_api_required``
# (חוסם גם התחזות), ופעולה שמשנה מצב היא ``POST`` עם גוף JSON בלבד.
# ---------------------------------------------------------------------------


@app.route('/admin/docs-index')
@admin_required
def admin_docs_index_page():
    """עמוד האדמין של אינדקס החיפוש בתיעוד: מצב, קומיטים, Atlas, תוכנית, ואישור או עצירה."""
    from services import docs_index_service as docs_index

    return render_template(
        'admin_docs_index.html',
        approval_threshold=docs_index.APPROVAL_THRESHOLD_CHUNKS,
    )


def _docs_index_db():
    """המסד לראוטי האינדקס, או סירוב ``(payload, 503)``. ``get_db`` מחזיר ``None`` בזמן צינון אחרי כשל חיבור.

    הסירוב הוא המילון והסטטוס, ולא ``jsonify``: ראוט מחזיר אותו כמו שהוא, ו-Flask הופך מילון ל-JSON באותה קריאה של
    ``jsonify`` (``make_response`` ← ``self.json.response``, נבדק ב-Flask 3.1.2). ככה ``api_search_docs_extract`` קורא
    את הקוד מהמילון, בלי לפרסר בחזרה תשובה שנבנתה כאן.
    """
    db = get_db()
    if db is None:
        return None, ({'ok': False, 'error': 'database_unavailable'}, 503)
    return db, None


def _docs_index_json_body():
    """גוף JSON של בקשת ``POST``, או תשובת סירוב.

    ‏``Content-Type`` של JSON הוא חובה: בקשה כזאת מאתר אחר עוברת preflight ונעצרת שם (אין CORS),
    וטופס רגיל לא יכול לשלוח אותה. אין כאן הגנת CSRF אחרת. הסירוב הוא ``(payload, status)``, כמו ב-``_docs_index_db``.
    """
    if not request.is_json:
        return None, ({'ok': False, 'error': 'json_required'}, 415)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return None, ({'ok': False, 'error': 'invalid_json'}, 400)
    return body, None


def _model_failure_responder(retry_makes_sense: Callable[[str], bool]) -> Callable[[Dict[str, Any], int], Any]:
    """תשובת הכשל של נתיב שקורא למודל שפה — "חלץ" (``api_search_docs_extract``), "שאל" (``api_file_ask``) ו"סכם את
    המסמך" (``api_file_summary``): פונקציה שמחזירה את הסירוב כמו שהוא, עם ``retry`` — האם כדאי לנסות שוב על אותה
    בקשה, לפי ``retry_makes_sense`` של השירות. הדפדפן מוריד את כפתור הניסיון החוזר כשהוא שקר.

    ``payload['error']`` בלי ברירת מחדל, בכוונה: כל סירוב בנתיבים האלה נבנה עם ``error`` (``payload()`` של השגיאה של
    השירות, :func:`_docs_index_json_body` ו-:func:`_docs_index_db`), וסירוב בלעדיו הוא חוזה שבור. ``KeyError`` מגיע ל-
    ``handle_exception`` עם traceback; קוד מומצא היה עונה ``retry: true`` ומסתיר את השבירה ככשל רגיל."""

    def failed(payload: Dict[str, Any], status: int) -> Any:
        return jsonify({**payload, 'retry': retry_makes_sense(payload['error'])}), status

    return failed


def _docs_index_audit(action: str, result: str) -> None:
    """אירוע לכל פעולה של אדמין בעמוד, עם מזהה המשתמש."""
    emit_event(
        'docs_index_admin_action',
        severity='info',
        action=action,
        result=result,
        user_id=int(session['user_id']),
    )


@app.route('/api/docs-index', methods=['GET'])
@admin_api_required
def api_docs_index_status():
    """המצב שהעמוד מציג. קריאה בלבד; בלי רשת חוץ מ-Atlas (``list_search_indexes``)."""
    from services import docs_index_service as docs_index

    db, failure = _docs_index_db()
    if failure is not None:
        return failure
    try:
        status = docs_index.status_for_admin(db)
    except PyMongoError:
        logger.exception("docs index: could not read the status")
        return jsonify({'ok': False, 'error': 'database_unavailable'}), 503
    return jsonify({'ok': True, **docs_index.jsonable(status)})


@app.route('/api/docs-index/plan', methods=['GET'])
@admin_api_required
def api_docs_index_plan():
    """תוכנית "יבשה" מהקובץ הראשי: מה מעבר יעשה, בלי Gemini ובלי כתיבה."""
    from services import docs_index_service as docs_index
    from services.docs_export_client import ExportFetchError

    db, failure = _docs_index_db()
    if failure is not None:
        return failure
    try:
        plan = docs_index.plan_for_admin(db)
    except ExportFetchError as exc:
        return jsonify({'ok': False, 'error': exc.code, 'detail': exc.detail}), 502
    except PyMongoError:
        logger.exception("docs index: could not compute a plan")
        return jsonify({'ok': False, 'error': 'database_unavailable'}), 503
    return jsonify({'ok': True, 'plan': docs_index.jsonable(plan)})


@app.route('/api/docs-index/start', methods=['POST'])
@admin_api_required
def api_docs_index_start():
    """מאשר תוכנית ומריץ אותה. ``fingerprint`` הוא טביעת האצבע שהאדמין ראה, והמעבר רץ רק אם
    התוכנית שהוא מחשב מחדש זהה לה (או כשהיא השתנתה לתוכנית שאינה דורשת אישור)."""
    from services import docs_index_service as docs_index

    body, failure = _docs_index_json_body()
    if failure is not None:
        return failure
    fingerprint = body.get('fingerprint')
    if not docs_index.is_fingerprint(fingerprint):
        return jsonify({'ok': False, 'error': 'fingerprint_invalid'}), 400
    db, failure = _docs_index_db()
    if failure is not None:
        return failure
    try:
        result = docs_index.request_pass(
            db,
            trigger=docs_index.TRIGGER_APPROVED,
            approved_fingerprint=fingerprint,
            requested_by=int(session['user_id']),
        )
    except PyMongoError:
        logger.exception("docs index: could not request an approved pass")
        return jsonify({'ok': False, 'error': 'database_unavailable'}), 503
    _docs_index_audit('start', result)
    return jsonify({'ok': True, 'status': result}), 202


@app.route('/api/docs-index/check', methods=['POST'])
@admin_api_required
def api_docs_index_check():
    """"בדוק עכשיו": מעבר כמו המעבר האוטומטי — עם שומר העלות, ומהקובץ הראשי."""
    from services import docs_index_service as docs_index

    _body, failure = _docs_index_json_body()
    if failure is not None:
        return failure
    db, failure = _docs_index_db()
    if failure is not None:
        return failure
    try:
        result = docs_index.request_pass(
            db, trigger=docs_index.TRIGGER_MANUAL_CHECK, requested_by=int(session['user_id'])
        )
    except PyMongoError:
        logger.exception("docs index: could not request a check")
        return jsonify({'ok': False, 'error': 'database_unavailable'}), 503
    _docs_index_audit('check', result)
    return jsonify({'ok': True, 'status': result}), 202


@app.route('/api/docs-index/stop', methods=['POST'])
@admin_api_required
def api_docs_index_stop():
    """עוצר את המעבר לפני האצווה הבאה, ומוחק את הבקשה שממתינה אחריו. ``409`` — אין מעבר חי."""
    from services import docs_index_service as docs_index

    _body, failure = _docs_index_json_body()
    if failure is not None:
        return failure
    db, failure = _docs_index_db()
    if failure is not None:
        return failure
    try:
        stopped = docs_index.request_stop(db)
    except PyMongoError:
        logger.exception("docs index: could not request a stop")
        return jsonify({'ok': False, 'error': 'database_unavailable'}), 503
    _docs_index_audit('stop', 'requested' if stopped else 'no_live_pass')
    if not stopped:
        return jsonify({'ok': False, 'error': 'no_live_pass'}), 409
    return jsonify({'ok': True, 'status': 'stop_requested'}), 202


@app.route('/api/search/docs', methods=['POST'])
@admin_api_required
def api_search_docs():
    """חיפוש בתיעוד, לאדמין: גוף ``{"query": ..., "limit": ...}``, ותשובה עם הסעיפים הקרובים.

    הלוגיקה והקודים ב-``services/docs_search_service.py``. אין כאן מגבלת קצב: אדמינים פטורים מכל
    מגבלה באפליקציה (``_rate_limit_exempt_filter``), ואת הקצב מול Gemini מגביל השער של התהליך.
    """
    from services import docs_index_service as docs_index
    from services import docs_search_service as docs_search

    body, failure = _docs_index_json_body()
    if failure is not None:
        return failure
    db, failure = _docs_index_db()
    if failure is not None:
        return failure
    try:
        result = docs_search.search_docs(db, body.get('query'), limit=body.get('limit', docs_search.DEFAULT_LIMIT))
    except docs_search.DocsSearchError as exc:
        return jsonify(exc.payload()), exc.http_status
    except PyMongoError:
        logger.exception("docs search: the database failed")
        return jsonify({'ok': False, 'error': 'database_unavailable'}), 503
    return jsonify({'ok': True, **docs_index.jsonable(result)}), 200


@app.route('/api/search/docs/extract', methods=['POST'])
@admin_api_required
def api_search_docs_extract():
    """"חלץ" מעל התוצאות של החיפוש בתיעוד, לאדמין: גוף ``{"query": ..., "section_ids": [...]}``, ותשובה עם הקטע
    שמודל השפה בחר מתוך הסעיפים, או ``found: false``.

    הלוגיקה, הקודים והאירוע ב-``services/docs_extract_service.py``. כשל של המסד שאינו "לא זמין" או "איטי" הוא
    באג ולא נתפס כאן: הוא מגיע ל-``handle_exception``, שרושם אותו עם ה-traceback. אין מגבלת קצב משלו, כמו
    בחיפוש: אדמינים פטורים מכל מגבלה באפליקציה (``_rate_limit_exempt_filter``).
    """
    from services import docs_extract_service as docs_extract
    from services import docs_search_service as docs_search

    # לכל כשל ``retry`` (:func:`_model_failure_responder`). ``admin_api_required`` עונה לפני הראוט ובלי השדה — והדפדפן
    # מתייחס לתשובה בלי ``retry`` כאל כשל שכדאי לנסות שוב.
    failed = _model_failure_responder(docs_extract.retry_makes_sense)

    body, failure = _docs_index_json_body()
    if failure is None:
        db, failure = _docs_index_db()
    if failure is not None:
        payload, status = failure
        return failed(payload, status)
    try:
        result = docs_extract.extract(db, body.get('query'), body.get('section_ids'))
    except docs_search.DocsSearchError as exc:
        return failed(exc.payload(), exc.http_status)
    return jsonify({'ok': True, **result}), 200


def docs_extract_offered() -> bool:
    """לתבנית של עמוד הקבצים: האם להציג את הכפתור "חלץ" (``is_offered`` ב-``services/docs_extract_service.py``).
    נקראת רק לאדמין, מתוך ``files.html``."""
    from services import docs_extract_service as docs_extract

    return docs_extract.is_offered()


app.jinja_env.globals['docs_extract_offered'] = docs_extract_offered


@app.route('/admin/cache-inspector')
def admin_cache_inspector_page():
    """
    דף Cache Inspector לאדמינים.
    מציג סקירה של Redis cache עם אפשרויות חיפוש ומחיקה.
    """
    # דרישת המוצר: ללא הרשאה מתאימה => 403 (גם אם לא מחובר)
    if not _require_admin_user():
        abort(403)

    from services.cache_inspector_service import (
        get_cache_inspector_service,
        CacheKeyStatus,
    )

    # קבלת פרמטרים
    pattern = request.args.get("pattern", "*")
    limit_str = request.args.get("limit", "100")

    try:
        limit = min(int(limit_str), 500)
    except ValueError:
        limit = 100

    # קבלת הנתונים מהשירות
    service = get_cache_inspector_service()
    overview = service.get_overview(pattern=pattern, limit=limit)
    prefixes = service.get_key_prefixes()

    # רינדור התבנית
    return render_template(
        "admin_cache_inspector.html",
        overview=overview,
        prefixes=prefixes,
        selected_pattern=pattern,
        selected_limit=limit,
        statuses=[s.value for s in CacheKeyStatus],
    )


@app.route('/admin/cache-inspector/delete', methods=['POST'])
def admin_cache_delete_handler():
    """
    API למחיקת מפתח/תבנית מה-cache.
    """
    # בדיקת הרשאות אדמין
    if not _require_admin_user():
        return jsonify({"error": "Admin access required"}), 403

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid JSON"}), 400

    key = data.get("key")
    pattern = data.get("pattern")

    from services.cache_inspector_service import get_cache_inspector_service

    service = get_cache_inspector_service()

    if key:
        # מחיקת מפתח בודד
        success = service.delete_key(str(key))
        return jsonify(
            {
                "success": bool(success),
                "message": f"Key '{key}' deleted" if success else "Delete failed",
            }
        )

    if pattern:
        # מחיקת תבנית
        pattern_str = str(pattern)
        if pattern_str in ("*", "**"):
            return jsonify(
                {
                    "error": "Cannot delete all keys. Use Clear All button.",
                }
            ), 400

        deleted = service.delete_pattern(pattern_str)
        return jsonify(
            {
                "success": True,
                "deleted_count": int(deleted),
                "message": f"{deleted} keys deleted",
            }
        )

    return jsonify({"error": "No key or pattern provided"}), 400


@app.route('/admin/cache-inspector/clear-all', methods=['POST'])
def admin_cache_clear_all_handler():
    """
    API לניקוי כל ה-cache (דורש אישור).
    """
    # בדיקת הרשאות אדמין
    if not _require_admin_user():
        return jsonify({"error": "Admin access required"}), 403

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid JSON"}), 400

    confirm = data.get("confirm", False)
    if not confirm:
        return jsonify(
            {
                "error": "Confirmation required",
                "message": "Send confirm: true to clear all cache",
            }
        ), 400

    from services.cache_inspector_service import get_cache_inspector_service

    service = get_cache_inspector_service()
    deleted = service.clear_all(confirm=True)

    return jsonify(
        {
            "success": True,
            "deleted_count": int(deleted),
            "message": f"Cache cleared: {deleted} keys deleted",
        }
    )


@app.route('/admin/cache-inspector/key/<path:key>')
def admin_cache_key_details_handler(key: str):
    """
    API לקבלת פרטים מלאים על מפתח.
    """
    # בדיקת הרשאות אדמין
    if not _require_admin_user():
        return jsonify({"error": "Admin access required"}), 403

    if not key:
        return jsonify({"error": "Key required"}), 400

    from services.cache_inspector_service import get_cache_inspector_service

    service = get_cache_inspector_service()
    details = service.get_key_details(key)

    if details is None:
        return jsonify({"error": "Key not found"}), 404

    return jsonify(details)


@app.route('/api/cache/stats')
def api_cache_stats_handler():
    """
    API לסטטיסטיקות cache (ציבורי למוניטורינג).
    """
    # רמת הגנה: רק סטטיסטיקות כלליות, ללא מפתחות
    from services.cache_inspector_service import get_cache_inspector_service

    service = get_cache_inspector_service()
    stats = service.get_cache_stats()

    return jsonify(
        {
            "enabled": bool(stats.enabled),
            "used_memory": stats.used_memory,
            "hit_rate": stats.hit_rate,
            "total_keys": int(stats.total_keys),
            "connected_clients": int(stats.connected_clients),
            "uptime_seconds": int(stats.uptime_seconds),
        }
    )


@app.route('/admin/drills')
@admin_required
def admin_drills_page():
    """מסך Drill Mode להרצת תרגולים והיסטוריה."""
    return render_template('admin_drills.html')


# --- Background Jobs Monitor UI + API ---
@app.route('/jobs/monitor')
@admin_required
def jobs_monitor_page():
    """מסך ניטור Jobs שרצים ברקע."""
    # העברת token לצורך קריאות API מאומתות
    token = os.getenv("DB_HEALTH_TOKEN", "")
    return render_template('jobs_monitor.html', db_health_token=token)


def _job_run_doc_to_dict(doc: Dict[str, Any], include_logs: bool = False) -> Dict[str, Any]:
    logs = []
    if include_logs:
        for log in (doc.get("logs") or [])[:]:
            try:
                ts = log.get("timestamp")
                ts_s = ts.isoformat() if ts else None
            except Exception:
                ts_s = None
            logs.append(
                {
                    "timestamp": ts_s,
                    "level": log.get("level"),
                    "message": log.get("message"),
                }
            )

    started_at = doc.get("started_at")
    ended_at = doc.get("ended_at")
    try:
        started_s = started_at.isoformat() if started_at else None
    except Exception:
        started_s = None
    try:
        ended_s = ended_at.isoformat() if ended_at else None
    except Exception:
        ended_s = None

    duration_seconds = None
    try:
        if started_at and ended_at:
            duration_seconds = float((ended_at - started_at).total_seconds())
    except Exception:
        duration_seconds = None

    out = {
        "run_id": doc.get("run_id"),
        "job_id": doc.get("job_id"),
        "started_at": started_s,
        "ended_at": ended_s,
        "status": doc.get("status"),
        "progress": int(doc.get("progress") or 0),
        "total_items": int(doc.get("total_items") or 0),
        "processed_items": int(doc.get("processed_items") or 0),
        "error_message": doc.get("error_message"),
        # ‏``failure_reason`` מבדיל בין ג'וב שנפל בקוד שלו לבין הרצה שנסגרה
        # מבחוץ כי התהליך שהתחיל אותה נעלם (``orphaned``). הכותב היחיד הוא
        # ``services/job_orphan_reconciler.py``; מי שמציג את ההבחנה היום הוא
        # ``chatops/jobs_commands.py`` — ``jobs_monitor.html`` עדיין לא.
        "failure_reason": doc.get("failure_reason"),
        # איזה מופע כתב את ההרצה (``JobTracker.owner_id``). מוחזר לאבחון בלבד:
        # אף תבנית או שאילתה אינה קוראת אותו עדיין, ולמסמכים שנכתבו לפני
        # שהשדה נוסף הוא ``null`` — אין backfill.
        "owner_id": doc.get("owner_id"),
        "trigger": doc.get("trigger"),
        "user_id": doc.get("user_id"),
        "duration_seconds": duration_seconds,
    }
    if include_logs:
        out["logs"] = logs
    return out


_BOT_JOBS_API_BASE_CACHE: Dict[str, Any] = {"base": "", "checked_at": 0.0}


def _probe_bot_jobs_api_base(base_url: str) -> bool:
    """בדיקה מהירה האם Bot Jobs API נגיש (best-effort)."""
    base = str(base_url or "").strip()
    if not base:
        return False
    base = base.rstrip("/")
    for path in ("/healthz", "/health"):
        try:
            resp = http_request("GET", base + path, timeout=1.5)
            status = int(getattr(resp, "status_code", 0) or 0)
            if status in (200, 204):
                return True
        except Exception:
            continue
    return False


def _get_bot_jobs_api_base_url() -> str:
    """מחזיר base URL ל-Bot Jobs API כדי לאפשר Trigger/סטטוס נכון (עם cache קצר)."""
    try:
        now = float(time.time())
    except Exception:
        now = 0.0

    # Cache קצר כדי להימנע מ-probe בכל בקשה
    try:
        if (now - float(_BOT_JOBS_API_BASE_CACHE.get("checked_at") or 0.0)) < 10.0:
            return str(_BOT_JOBS_API_BASE_CACHE.get("base") or "").strip()
    except Exception:
        pass

    # אם הוגדר מפורשות – השתמש בו גם בלי probe.
    configured = ""
    for key in ("BOT_JOBS_API_BASE_URL", "BOT_API_BASE_URL"):
        v = (os.getenv(key) or "").strip()
        if v:
            configured = v.rstrip("/")
            break
    if configured:
        chosen = configured
    else:
        # בלי BOT_JOBS_API_BASE_URL מפורש לא ננסה "לנחש" (זה יכול להוביל לקריאה לעצמנו).
        chosen = ""

    try:
        _BOT_JOBS_API_BASE_CACHE["base"] = chosen
        _BOT_JOBS_API_BASE_CACHE["checked_at"] = now
    except Exception:
        pass

    return chosen


def _bot_jobs_api_headers() -> Dict[str, str] | None:
    token = (os.getenv("DB_HEALTH_TOKEN") or "").strip()
    if not token:
        return None
    return {"Authorization": f"Bearer {token}"}


def _bot_jobs_api_is_explicitly_configured() -> bool:
    return bool((os.getenv("BOT_JOBS_API_BASE_URL") or os.getenv("BOT_API_BASE_URL") or "").strip())


def _fetch_bot_jobs_enabled_map(bot_api_base: str) -> Dict[str, bool]:
    """מנסה למשוך /api/jobs מה-bot כדי לקבל enabled אמיתי (כולל ENV של הבוט)."""
    base = str(bot_api_base or "").strip().rstrip("/")
    if not base:
        return {}
    url = base + "/api/jobs"
    try:
        resp = http_request("GET", url, timeout=2, headers=_bot_jobs_api_headers())
        status = int(getattr(resp, "status_code", 0) or 0)
        if status < 200 or status >= 300:
            return {}
        try:
            payload = resp.json()
        except Exception:
            return {}
        jobs = payload.get("jobs") if isinstance(payload, dict) else None
        if not isinstance(jobs, list):
            return {}
        out: Dict[str, bool] = {}
        for j in jobs:
            if not isinstance(j, dict):
                continue
            jid = str(j.get("job_id") or "").strip()
            if not jid:
                continue
            out[jid] = bool(j.get("enabled"))
        return out
    except Exception:
        return {}


@app.route('/api/jobs', methods=['GET'])
@admin_required
def api_jobs_list():
    """GET /api/jobs - רשימת כל ה-jobs"""
    from services.job_registry import JobRegistry

    registry = JobRegistry()
    bot_api_base = _get_bot_jobs_api_base_url()
    # חשוב: כדי למנוע recursion deadlock, לא נבצע HTTP call אם ה-base לא הוגדר מפורשות.
    bot_enabled_map = (
        _fetch_bot_jobs_enabled_map(bot_api_base)
        if (bot_api_base and _bot_jobs_api_is_explicitly_configured())
        else {}
    )
    jobs_by_id = {}
    for job in registry.list_all():
        enabled_local = registry.is_enabled(job.job_id)
        enabled = bool(bot_enabled_map.get(job.job_id, enabled_local))
        # can_trigger: מאפשר הפעלה ידנית אם יש callback מוגדר
        can_trigger = bool(job.callback_name)
        jobs_by_id[job.job_id] = {
            "job_id": job.job_id,
            "name": job.name,
            "description": job.description,
            "category": job.category.value,
            "type": job.job_type.value,
            "interval_seconds": job.interval_seconds,
            "enabled": enabled,
            "can_trigger": can_trigger,
            "env_toggle": job.env_toggle,
        }

    def _dynamic_job_stub(jid: str) -> dict:
        # Default: show in UI but disable trigger (we can't guarantee it exists in JobQueue)
        cat = "other"
        typ = "on_demand"
        name = jid
        desc = "Job דינמי (נוצר מהרצה/פעולת משתמש)"
        if jid.startswith("drive_"):
            cat = "sync"
            typ = "repeating"
            name = "גיבוי Drive (דינמי)"
            desc = "גיבוי Drive מתוזמן עבור משתמש"
        elif jid.startswith("reminder_"):
            cat = "other"
            typ = "once"
            name = "תזכורת (דינמי)"
            desc = "שליחת תזכורת בודדת"
        elif jid.startswith("batch_"):
            cat = "batch"
            typ = "on_demand"
            name = "Batch (דינמי)"
            desc = "עיבוד Batch עבור משתמש"
        return {
            "job_id": jid,
            "name": name,
            "description": desc,
            "category": cat,
            "type": typ,
            "interval_seconds": None,
            "enabled": True,
            "can_trigger": False,
            "env_toggle": None,
        }

    # Merge in jobs discovered from DB (so the monitor shows user actions too)
    try:
        from datetime import datetime, timezone, timedelta

        db = get_db()
        since = datetime.now(timezone.utc) - timedelta(days=7)
        pipeline = [
            {"$match": {"started_at": {"$gte": since}}},
            {"$group": {"_id": "$job_id", "last_started_at": {"$max": "$started_at"}}},
            {"$sort": {"last_started_at": -1}},
            {"$limit": 300},
        ]
        for row in db.job_runs.aggregate(pipeline):
            jid = row.get("_id")
            if isinstance(jid, str) and jid and jid not in jobs_by_id:
                jobs_by_id[jid] = _dynamic_job_stub(jid)
    except Exception:
        pass

    return jsonify({"jobs": list(jobs_by_id.values())})


@app.route('/api/jobs/active', methods=['GET'])
@admin_required
def api_jobs_active():
    """GET /api/jobs/active - הרצות פעילות והרצות אחרונות"""
    from datetime import timedelta

    try:
        db = get_db()
        now = datetime.now(timezone.utc)
        five_minutes_ago = now - timedelta(minutes=5)

        # הרצות שעדיין רצות כרגע
        running_cursor = db.job_runs.find({"status": "running"}).sort("started_at", DESCENDING).limit(20)
        running_runs = [_job_run_doc_to_dict(doc) for doc in (running_cursor or [])]

        # הרצות שהסתיימו ב-5 דקות האחרונות (completed/failed/skipped)
        recent_cursor = db.job_runs.find({
            "status": {"$in": ["completed", "failed", "skipped"]},
            "ended_at": {"$gte": five_minutes_ago}
        }).sort("ended_at", DESCENDING).limit(30)
        recent_runs = [_job_run_doc_to_dict(doc) for doc in (recent_cursor or [])]

        return jsonify({
            "active_runs": running_runs,
            "recent_runs": recent_runs,
        })
    except Exception:
        logger.exception("api_jobs_active_failed")
        return jsonify({"active_runs": [], "recent_runs": []})


@app.route('/api/jobs/<job_id>', methods=['GET'])
@admin_required
def api_job_detail(job_id: str):
    """GET /api/jobs/{job_id} - פרטי job ספציפי"""
    from services.job_registry import JobRegistry

    registry = JobRegistry()
    bot_api_base = _get_bot_jobs_api_base_url()
    bot_enabled_map = (
        _fetch_bot_jobs_enabled_map(bot_api_base)
        if (bot_api_base and _bot_jobs_api_is_explicitly_configured())
        else {}
    )
    job = registry.get(job_id)
    if not job:
        # Allow showing dynamic jobs that exist only in DB history.
        job_payload = {
            "job_id": job_id,
            "name": job_id,
            "description": "Job דינמי (נוצר מהרצה/פעולת משתמש)",
            "category": ("sync" if job_id.startswith("drive_") else ("batch" if job_id.startswith("batch_") else "other")),
            "type": ("repeating" if job_id.startswith("drive_") else ("once" if job_id.startswith("reminder_") else "on_demand")),
            "interval_seconds": None,
            "enabled": True,
            "can_trigger": False,
            "source_file": "",
        }
    else:
        enabled_local = registry.is_enabled(job.job_id)
        enabled = bool(bot_enabled_map.get(job.job_id, enabled_local))
        # can_trigger: מאפשר הפעלה ידנית אם יש callback מוגדר
        can_trigger = bool(job.callback_name)
        job_payload = {
            "job_id": job.job_id,
            "name": job.name,
            "description": job.description,
            "category": job.category.value,
            "type": job.job_type.value,
            "interval_seconds": job.interval_seconds,
            "enabled": enabled,
            "can_trigger": can_trigger,
            "source_file": job.source_file,
        }

    try:
        db = get_db()
        active = list(
            db.job_runs.find({"job_id": job_id, "status": "running"}).sort("started_at", DESCENDING).limit(20)
        )
        history = list(
            db.job_runs.find({"job_id": job_id}).sort("started_at", DESCENDING).limit(20)
        )
    except Exception:
        active = []
        history = []

    return jsonify(
        {
            "job": job_payload,
            "active_runs": [_job_run_doc_to_dict(d) for d in active],
            "history": [_job_run_doc_to_dict(d) for d in history],
        }
    )


@app.route('/api/jobs/runs/<run_id>', methods=['GET'])
@admin_required
def api_job_run_detail(run_id: str):
    """GET /api/jobs/runs/{run_id} - פרטי הרצה"""
    try:
        db = get_db()
        doc = db.job_runs.find_one({"run_id": run_id})
    except Exception:
        doc = None
    if not doc:
        return jsonify({"error": "Run not found"}), 404
    return jsonify({"run": _job_run_doc_to_dict(doc, include_logs=True)})


@app.route('/api/jobs/<job_id>/trigger', methods=['POST'])
@admin_required
def api_job_trigger(job_id: str):
    """POST /api/jobs/{job_id}/trigger - הפעלה ידנית"""
    from services.job_registry import JobRegistry

    registry = JobRegistry()
    job = registry.get(job_id)
    if not job:
        logging.warning("api_job_trigger: job_not_found job_id=%s", job_id)
        return jsonify({"error": "Job not found"}), 404

    # אסטרטגיה 1: ניסיון להפעיל דרך Bot API (אם מוגדר)
    bot_api_base = _get_bot_jobs_api_base_url()
    logging.info(
        "api_job_trigger: job_id=%s bot_api_base=%s explicitly_configured=%s",
        job_id,
        bot_api_base or "(none)",
        _bot_jobs_api_is_explicitly_configured(),
    )

    if bot_api_base:
        url = bot_api_base.rstrip("/") + f"/api/jobs/{job_id}/trigger"
        logging.info("api_job_trigger: trying Bot API url=%s", url)
        try:
            headers = _bot_jobs_api_headers()
            resp = http_request(
                "POST",
                url,
                service="bot",
                endpoint="/api/jobs/{job_id}/trigger",
                headers=headers,
                timeout=5,
            )
            status = int(getattr(resp, "status_code", 0) or 0)
            logging.info("api_job_trigger: Bot API response status=%s", status)
            if 200 <= status < 300:
                try:
                    payload = resp.json()
                except Exception:
                    payload = {"message": (resp.text or "").strip(), "job_id": job_id}
                return jsonify(payload), status
            # אם Bot API החזיר שגיאה, ננסה את האסטרטגיה הבאה
            logging.warning("api_job_trigger: Bot API returned error status=%s, falling back", status)
        except Exception as bot_err:
            logging.warning("api_job_trigger: Bot API failed error=%s, falling back to DB", bot_err)

    # אסטרטגיה 2: יצירת בקשת trigger בדאטאבייס שהבוט יעבד
    logging.info("api_job_trigger: using DB fallback for job_id=%s", job_id)
    try:
        trigger_id = _create_pending_job_trigger(job_id, job.name)
        if trigger_id:
            logging.info("api_job_trigger: created pending trigger trigger_id=%s job_id=%s", trigger_id, job_id)
            return jsonify({
                "message": f"בקשת הפעלה נוצרה עבור {job.name}",
                "job_id": job_id,
                "trigger_id": trigger_id,
                "status": "pending",
                "note": "הבוט יעבד את הבקשה בהקדם (תוך דקה לכל היותר)",
            }), 202  # Accepted
        else:
            logging.error("api_job_trigger: _create_pending_job_trigger returned None")
    except Exception:
        logging.exception("Failed to create pending trigger for job %s", job_id)

    return jsonify({
        "error": "trigger_unavailable",
        "message": "לא ניתן להפעיל את הג'וב כרגע. ודא שהבוט פעיל.",
    }), 503


def _create_pending_job_trigger(job_id: str, job_name: str) -> Optional[str]:
    """יצירת בקשת trigger בדאטאבייס לעיבוד על ידי הבוט."""
    try:
        db = get_db()
        trigger_id = str(uuid.uuid4())[:12]
        now = datetime.now(timezone.utc)
        doc = {
            "trigger_id": trigger_id,
            "job_id": job_id,
            "job_name": job_name,
            "status": "pending",
            "created_at": now,
            "processed_at": None,
            "result": None,
            "error": None,
        }
        db.job_trigger_requests.insert_one(doc)
        logging.info("Created pending job trigger: %s for job %s", trigger_id, job_id)
        return trigger_id
    except Exception as e:
        logging.exception("Failed to create pending job trigger: %s", e)
        return None


@app.route('/api/jobs/triggers/pending', methods=['GET'])
@admin_required
def api_pending_triggers():
    """GET /api/jobs/triggers/pending - בקשות trigger ממתינות"""
    try:
        db = get_db()
        cursor = db.job_trigger_requests.find(
            {"status": "pending"}
        ).sort("created_at", DESCENDING).limit(50)
        triggers = []
        for doc in cursor:
            triggers.append({
                "trigger_id": doc.get("trigger_id"),
                "job_id": doc.get("job_id"),
                "job_name": doc.get("job_name"),
                "status": doc.get("status"),
                "created_at": doc.get("created_at").isoformat() if doc.get("created_at") else None,
            })
        return jsonify({"pending_triggers": triggers})
    except Exception:
        return jsonify({"pending_triggers": []})


@app.route('/admin/observability/replay')
@admin_required
def admin_observability_replay_page():
    """ציר זמן Incident Replay עם אפשרות לשיתוף טווח זמן."""
    timerange = request.args.get('timerange') or request.args.get('range') or '3h'
    start_arg = request.args.get('start') or request.args.get('start_time')
    end_arg = request.args.get('end') or request.args.get('end_time')
    focus_ts = request.args.get('focus_ts')
    return render_template(
        'observability_replay.html',
        default_range=timerange,
        initial_start=start_arg,
        initial_end=end_arg,
        initial_focus=focus_ts,
    )


# --- Snippet library admin UI ---
try:
    from services import snippet_library_service as _snip_service  # type: ignore
except Exception:
    _snip_service = None  # type: ignore


def _get_snippets_collection_and_repo():
    """מאחזר את אוסף הסניפטים ואת ה-Repository לשימוש בכלי האדמין."""
    try:
        from database import db as _db
    except Exception:
        return None, None
    coll = getattr(_db, 'snippets_collection', None)
    if coll is None:
        coll = getattr(getattr(_db, 'db', None), 'snippets', None)
    repo = None
    try:
        repo = _db._get_repo()
    except Exception:
        repo = None
    return coll, repo


def _collect_snippets_stats(coll):
    """החזרת נתוני מצב בסיסיים עבור דף האדמין."""
    stats = {"approved": 0, "pending": 0, "total": 0}
    if coll is None:
        return stats
    try:
        stats["approved"] = int(coll.count_documents({"status": "approved"}))
    except Exception:
        stats["approved"] = 0
    try:
        stats["pending"] = int(coll.count_documents({"status": "pending"}))
    except Exception:
        stats["pending"] = 0
    try:
        stats["total"] = int(coll.count_documents({}))
    except Exception:
        stats["total"] = stats["approved"]
    return stats


def _build_snippet_export_payload(coll, *, include_pending: bool = False) -> List[Dict[str, Any]]:
    """בונה רשימת אובייקטים לייצוא JSON מתוך אוסף Mongo."""
    if coll is None:
        return []
    query: Dict[str, Any] = {}
    if include_pending:
        query["status"] = {"$in": ["approved", "pending"]}
    else:
        query["status"] = "approved"
    try:
        cursor = coll.find(
            query,
            {
                "title": 1,
                "description": 1,
                "language": 1,
                "status": 1,
            },
        )
    except Exception:
        return []
    try:
        rows = list(cursor)
    except Exception:
        rows = []

    def _norm(value: Any, *, limit: int | None = None) -> str:
        try:
            text = str(value or "").strip()
        except Exception:
            text = ""
        if limit and len(text) > limit:
            text = text[:limit]
        return text

    payload: List[Dict[str, Any]] = []
    for doc in rows:
        item = {
            "id": str(doc.get("_id")) if doc.get("_id") is not None else "",
            "title": _norm(doc.get("title"), limit=180),
            "language": _norm(doc.get("language"), limit=40),
            "description": _norm(doc.get("description"), limit=1000),
            "status": _norm(doc.get("status"), limit=20) or "approved",
        }
        payload.append(item)
    payload.sort(key=lambda it: (it.get("language", ""), it.get("title", "")))
    return payload


def _sanitize_snippet_field(value: Any, *, limit: int | None = None) -> str:
    """נירמול טקסטי זהה לזה של שירות הסניפטים (Fallback במקרה שאין)."""
    if _snip_service is not None and hasattr(_snip_service, "_sanitize_text"):
        try:
            return _snip_service._sanitize_text(value, limit or 180)  # type: ignore[attr-defined]
        except Exception:
            pass
    try:
        text = str(value or "").strip()
    except Exception:
        text = ""
    if limit and len(text) > limit:
        text = text[:limit]
    return text


def _apply_snippet_json_import(
    coll,
    repo,
    payload: List[Any],
    *,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """מיישם עדכוני JSON (בעיקר כותרות) ומחזיר סיכום תרצה."""
    errors_list: List[str] = []
    summary: Dict[str, Any] = {
        "total": len(payload),
        "updated": 0,
        "skipped": 0,
        "errors": errors_list,
        "dry_run": dry_run,
    }
    if coll is None or not payload:
        return summary

    normalizer = None
    if repo is not None:
        normalizer = getattr(repo, "_normalize_snippet_identifier", None)

    def _normalize_id(raw_id: Any):
        candidate = str(raw_id or "").strip()
        if not candidate:
            return None
        if callable(normalizer):
            try:
                normalized = normalizer(candidate)
                if normalized is not None:
                    return normalized
            except Exception:
                pass
        try:
            return ObjectId(candidate)
        except Exception:
            return None

    max_errors = 20

    for idx, entry in enumerate(payload):
        if not isinstance(entry, dict):
            summary["skipped"] += 1
            if len(errors_list) < max_errors:
                errors_list.append(f"#{idx + 1}: האיבר אינו אובייקט JSON")
            continue
        raw_id = entry.get("id") or entry.get("_id")
        if not raw_id:
            summary["skipped"] += 1
            if len(errors_list) < max_errors:
                errors_list.append(f"#{idx + 1}: חסר שדה 'id'")
            continue
        normalized_id = _normalize_id(raw_id)
        if normalized_id is None:
            summary["skipped"] += 1
            if len(errors_list) < max_errors:
                errors_list.append(f"#{idx + 1}: מזהה לא תקין ({raw_id})")
            continue

        updates: Dict[str, Any] = {}
        if "title" in entry:
            updates["title"] = _sanitize_snippet_field(entry.get("title"), limit=180)
        if "description" in entry:
            updates["description"] = _sanitize_snippet_field(entry.get("description"), limit=1000)
        if "language" in entry:
            updates["language"] = _sanitize_snippet_field(entry.get("language"), limit=40)
        if "code" in entry:
            try:
                updates["code"] = str(entry.get("code") or "")
            except Exception:
                updates["code"] = ""

        if not updates:
            summary["skipped"] += 1
            continue

        if dry_run:
            summary["updated"] += 1
            continue

        try:
            result = coll.update_one({'_id': normalized_id}, {'$set': updates})
        except Exception as exc:
            summary["skipped"] += 1
            if len(errors_list) < max_errors:
                errors_list.append(f"#{idx + 1}: שגיאת DB ({exc})")
            continue

        modified = int(getattr(result, "modified_count", 0) or 0)
        matched = int(getattr(result, "matched_count", 0) or 0)
        if modified or matched:
            summary["updated"] += 1
        else:
            summary["skipped"] += 1
            if len(errors_list) < max_errors:
                errors_list.append(f"#{idx + 1}: לא נמצא סניפט עם המזהה {raw_id}")

    return summary


@app.route('/admin/snippets/pending')
@admin_required
def admin_snippets_pending():
    items = []
    try:
        if _snip_service is not None:
            items = _snip_service.list_pending_snippets(limit=200, skip=0)
    except Exception:
        items = []
    return render_template('admin_snippets_pending.html', items=items)


@app.route('/admin/snippets/approve')
@admin_required
def admin_snippet_approve():
    item_id = request.args.get('id') or ''
    try:
        if _snip_service is not None and item_id:
            # שלוף user_id לפני שינוי הסטטוס כדי למנוע החטאות לאחר עדכון
            pre_uid = 0
            doc = None
            try:
                from database import db as _db
                coll = getattr(_db, 'snippets_collection', None)
                if coll is None:
                    coll = getattr(_db.db, 'snippets')
                normalized_id = _db._get_repo()._normalize_snippet_identifier(item_id)
                doc = coll.find_one({'_id': normalized_id}) if (normalized_id is not None and coll is not None) else None
                pre_uid = int((doc or {}).get('user_id') or 0)
            except Exception:
                pre_uid = 0

            ok = _snip_service.approve_snippet(item_id, int(session.get('user_id')))
            # שליחת הודעה ידידותית למגיש הסניפט (כמו בבוט)
            if ok:
                uid = pre_uid
                if uid <= 0:
                    # fallback: נסה לאחר עדכון אם לא הצלחנו קודם
                    try:
                        from database import db as _db
                        coll = getattr(_db, 'snippets_collection', None)
                        if coll is None:
                            coll = getattr(_db.db, 'snippets')
                        normalized_id = _db._get_repo()._normalize_snippet_identifier(item_id)
                        post_doc = coll.find_one({'_id': normalized_id}) if (normalized_id is not None and coll is not None) else None
                        uid = int((post_doc or {}).get('user_id') or 0)
                    except Exception:
                        uid = 0
                if uid > 0:
                    try:
                        # הודעה למשתמש אחר (מי שהגיש) — הקישור מ-WEBAPP_URL בלבד, ובלעדיו ההודעה בלי קישור.
                        text = approval_notice("🎉 איזה כיף! הסניפט שלך אושר והתווסף לספריית הסניפטים.", "/snippets")
                        # BYPASS: שליחה ישירה לטלגרם ללא מנוע כללים
                        # סיבה: הודעת מוצר למשתמש (BOT_TOKEN, chat_id=user_id) ולא "התראת מערכת" שמנוהלת ע"י Rule Engine
                        # TODO: לשקול בעתיד שכבת Notification Service מאוחדת (user_notifications) אם ירצו ניהול כללי/השקטה גם להודעות מוצר
                        import os as _os
                        bot_token = _os.getenv('BOT_TOKEN', '')
                        if bot_token:
                            try:
                                try:
                                    from http_sync import request as _http_request  # type: ignore
                                except Exception:  # pragma: no cover
                                    _http_request = None  # type: ignore
                                api = f"https://api.telegram.org/bot{bot_token}/sendMessage"
                                payload = {"chat_id": uid, "text": text}
                                if _http_request is not None:
                                    from telegram_api import parse_telegram_json_from_response, require_telegram_ok

                                    resp = _http_request('POST', api, json=payload, timeout=5)
                                    body = parse_telegram_json_from_response(resp, url=api)
                                    require_telegram_ok(body, url=api)
                                else:  # pragma: no cover
                                    import requests as _requests  # type: ignore
                                    from telegram_api import parse_telegram_json_from_response, require_telegram_ok

                                    resp = _requests.post(api, json=payload, timeout=5)
                                    body = parse_telegram_json_from_response(resp, url=api)
                                    require_telegram_ok(body, url=api)
                            except Exception:
                                pass
                    except Exception:
                        pass
    except Exception:
        pass
    return redirect(url_for('admin_snippets_pending'))


@app.route('/admin/snippets/reject')
@admin_required
def admin_snippet_reject():
    item_id = request.args.get('id') or ''
    reason = request.args.get('reason') or ''
    try:
        if _snip_service is not None and item_id:
            # שלוף user_id לפני שינוי הסטטוס כדי להבטיח שיודיעו למגיש הנכון
            pre_uid = 0
            try:
                from database import db as _db
                coll = getattr(_db, 'snippets_collection', None)
                if coll is None:
                    coll = getattr(_db.db, 'snippets')
                normalized_id = _db._get_repo()._normalize_snippet_identifier(item_id)
                pre_doc = coll.find_one({'_id': normalized_id}) if (normalized_id is not None and coll is not None) else None
                pre_uid = int((pre_doc or {}).get('user_id') or 0)
            except Exception:
                pre_uid = 0

            ok = _snip_service.reject_snippet(item_id, int(session.get('user_id')), reason)
            # שליחת הודעה ידידותית למגיש הסניפט (כמו בבוט)
            if ok:
                uid = pre_uid
                if uid <= 0:
                    try:
                        from database import db as _db
                        coll = getattr(_db, 'snippets_collection', None)
                        if coll is None:
                            coll = getattr(_db.db, 'snippets')
                        normalized_id = _db._get_repo()._normalize_snippet_identifier(item_id)
                        post_doc = coll.find_one({'_id': normalized_id}) if (normalized_id is not None and coll is not None) else None
                        uid = int((post_doc or {}).get('user_id') or 0)
                    except Exception:
                        uid = 0
                if uid > 0:
                    try:
                        text = (
                            "🙂 תודה על ההגשה! כרגע ההצעה לא אושרה.\n"
                            f"סיבה: {reason or '—'}\n"
                            "נשמח לשינויים קטנים ולהגשה מחדש."
                        )
                        # BYPASS: שליחה ישירה לטלגרם ללא מנוע כללים
                        # סיבה: הודעת מוצר למשתמש (BOT_TOKEN, chat_id=user_id) ולא "התראת מערכת" שמנוהלת ע"י Rule Engine
                        # TODO: לשקול בעתיד שכבת Notification Service מאוחדת (user_notifications) אם ירצו ניהול כללי/השקטה גם להודעות מוצר
                        import os as _os
                        bot_token = _os.getenv('BOT_TOKEN', '')
                        if bot_token:
                            try:
                                try:
                                    from http_sync import request as _http_request  # type: ignore
                                except Exception:  # pragma: no cover
                                    _http_request = None  # type: ignore
                                api = f"https://api.telegram.org/bot{bot_token}/sendMessage"
                                payload = {"chat_id": uid, "text": text}
                                if _http_request is not None:
                                    from telegram_api import parse_telegram_json_from_response, require_telegram_ok

                                    resp = _http_request('POST', api, json=payload, timeout=5)
                                    body = parse_telegram_json_from_response(resp, url=api)
                                    require_telegram_ok(body, url=api)
                                else:  # pragma: no cover
                                    import requests as _requests  # type: ignore
                                    from telegram_api import parse_telegram_json_from_response, require_telegram_ok

                                    resp = _requests.post(api, json=payload, timeout=5)
                                    body = parse_telegram_json_from_response(resp, url=api)
                                    require_telegram_ok(body, url=api)
                            except Exception:
                                pass
                    except Exception:
                        pass
    except Exception:
        pass
    return redirect(url_for('admin_snippets_pending'))


@app.route('/admin/snippets/view')
@admin_required
def admin_snippet_view():
    item_id = request.args.get('id') or ''
    doc = None
    try:
        if _snip_service is not None and item_id:
            # גישה ישירה לקולקציה כדי להביא את גוף הקוד המלא
            from database import db as _db
            coll = getattr(_db, 'snippets_collection', None)
            if coll is None:
                coll = getattr(_db.db, 'snippets')
            # שימוש בנרמול מזהה דרך ה-Repository
            normalized_id = _db._get_repo()._normalize_snippet_identifier(item_id)
            if normalized_id is not None and coll is not None:
                raw = coll.find_one({'_id': normalized_id})
                if isinstance(raw, dict):
                    doc = {
                        'title': raw.get('title', ''),
                        'description': raw.get('description', ''),
                        'language': raw.get('language', 'text'),
                        'username': raw.get('username', ''),
                        'code': raw.get('code', ''),
                        'status': raw.get('status', ''),
                        'submitted_at': raw.get('submitted_at'),
                        'approved_at': raw.get('approved_at'),
                    }
    except Exception:
        doc = None
    return render_template('admin_snippet_view.html', item=doc, item_id=item_id)


@app.route('/admin/snippets/delete', methods=['POST'])
@admin_required
def admin_snippet_delete():
    item_id = request.args.get('id') or request.form.get('id') or ''
    try:
        from database import db as _db
        coll = getattr(_db, 'snippets_collection', None)
        if coll is None:
            coll = getattr(_db.db, 'snippets')
        normalized_id = _db._get_repo()._normalize_snippet_identifier(item_id)
        if normalized_id is not None and coll is not None:
            coll.delete_one({'_id': normalized_id})
    except Exception:
        pass
    return redirect(url_for('admin_snippets_pending'))


# --- Community Library: Pending management (Admin) ---
@app.route('/admin/community/pending')
@admin_required
def admin_community_pending():
    items = []
    try:
        from services import community_library_service as _cl_service  # type: ignore
    except Exception:
        _cl_service = None  # type: ignore
    try:
        if _cl_service is not None:
            items = _cl_service.list_pending(limit=200, skip=0)
    except Exception:
        items = []
    return render_template('admin_community_pending.html', items=items)


@app.route('/admin/community/approve')
@admin_required
def admin_community_approve():
    item_id = request.args.get('id') or ''
    try:
        from services import community_library_service as _cl_service  # type: ignore
    except Exception:
        _cl_service = None  # type: ignore
    try:
        if _cl_service is not None and item_id:
            # שליפת מזהה משתמש קודם לאישור (לצורך הודעה)
            pre_uid = 0
            try:
                from database import db as _db
                coll = getattr(_db, 'community_library_collection', None)
                if coll is None:
                    coll = getattr(_db.db, 'community_library_items')
                try:
                    from services.community_library_service import ObjectId as _CLObjectId  # type: ignore
                except Exception:
                    _CLObjectId = None  # type: ignore
                q = {'_id': (_CLObjectId(item_id) if _CLObjectId is not None else item_id)}
                doc = coll.find_one(q) if coll is not None else None
                pre_uid = int((doc or {}).get('user_id') or 0)
            except Exception:
                pre_uid = 0

            _cl_service.approve_item(item_id, int(session.get('user_id')))

            # שליחת הודעת Telegram ידידותית למגיש/ה (best-effort)
            try:
                uid = pre_uid
                if uid <= 0:
                    from database import db as _db
                    coll = getattr(_db, 'community_library_collection', None)
                    if coll is None:
                        coll = getattr(_db.db, 'community_library_items')
                    try:
                        from services.community_library_service import ObjectId as _CLObjectId  # type: ignore
                    except Exception:
                        _CLObjectId = None  # type: ignore
                    q = {'_id': (_CLObjectId(item_id) if _CLObjectId is not None else item_id)}
                    post_doc = coll.find_one(q) if coll is not None else None
                    uid = int((post_doc or {}).get('user_id') or 0)
                if uid > 0:
                    # הודעה למשתמש אחר (מי שהגיש) — הקישור מ-WEBAPP_URL בלבד, ובלעדיו ההודעה בלי קישור.
                    text = approval_notice("🎉 איזה כיף! הבקשה שלך אושרה ונוספה לאוסף הקהילה.", "/community-library")
                    bot_token = os.getenv('BOT_TOKEN', '')
                    if bot_token:
                        try:
                            try:
                                from http_sync import request as _http_request  # type: ignore
                            except Exception:  # pragma: no cover
                                _http_request = None  # type: ignore
                            api = f"https://api.telegram.org/bot{bot_token}/sendMessage"
                            payload = {"chat_id": uid, "text": text}
                            if _http_request is not None:
                                from telegram_api import parse_telegram_json_from_response, require_telegram_ok

                                resp = _http_request('POST', api, json=payload, timeout=5)
                                body = parse_telegram_json_from_response(resp, url=api)
                                require_telegram_ok(body, url=api)
                            else:  # pragma: no cover
                                import requests as _requests  # type: ignore
                                from telegram_api import parse_telegram_json_from_response, require_telegram_ok

                                resp = _requests.post(api, json=payload, timeout=5)
                                body = parse_telegram_json_from_response(resp, url=api)
                                require_telegram_ok(body, url=api)
                        except Exception:
                            pass
            except Exception:
                pass
    except Exception:
        pass
    return redirect(url_for('admin_community_pending'))


@app.route('/admin/community/reject')
@admin_required
def admin_community_reject():
    item_id = request.args.get('id') or ''
    reason = request.args.get('reason') or ''
    try:
        from services import community_library_service as _cl_service  # type: ignore
    except Exception:
        _cl_service = None  # type: ignore
    try:
        if _cl_service is not None and item_id:
            pre_uid = 0
            try:
                from database import db as _db
                coll = getattr(_db, 'community_library_collection', None)
                if coll is None:
                    coll = getattr(_db.db, 'community_library_items')
                try:
                    from services.community_library_service import ObjectId as _CLObjectId  # type: ignore
                except Exception:
                    _CLObjectId = None  # type: ignore
                q = {'_id': (_CLObjectId(item_id) if _CLObjectId is not None else item_id)}
                doc = coll.find_one(q) if coll is not None else None
                pre_uid = int((doc or {}).get('user_id') or 0)
            except Exception:
                pre_uid = 0

            _cl_service.reject_item(item_id, int(session.get('user_id')), reason)

            # הודעת דחייה בטלגרם (best‑effort)
            try:
                uid = pre_uid
                if uid <= 0:
                    from database import db as _db
                    coll = getattr(_db, 'community_library_collection', None)
                    if coll is None:
                        coll = getattr(_db.db, 'community_library_items')
                    try:
                        from services.community_library_service import ObjectId as _CLObjectId  # type: ignore
                    except Exception:
                        _CLObjectId = None  # type: ignore
                    q = {'_id': (_CLObjectId(item_id) if _CLObjectId is not None else item_id)}
                    post_doc = coll.find_one(q) if coll is not None else None
                    uid = int((post_doc or {}).get('user_id') or 0)
                if uid > 0:
                    text = (
                        "🙂 תודה על ההגשה! כרגע הבקשה לא אושרה.\n"
                        f"סיבה: {reason or '—'}\n"
                        "נשמח לשינויים קטנים ולהגשה מחדש."
                    )
                    bot_token = os.getenv('BOT_TOKEN', '')
                    if bot_token:
                        try:
                            try:
                                from http_sync import request as _http_request  # type: ignore
                            except Exception:  # pragma: no cover
                                _http_request = None  # type: ignore
                            api = f"https://api.telegram.org/bot{bot_token}/sendMessage"
                            payload = {"chat_id": uid, "text": text}
                            if _http_request is not None:
                                from telegram_api import parse_telegram_json_from_response, require_telegram_ok

                                resp = _http_request('POST', api, json=payload, timeout=5)
                                body = parse_telegram_json_from_response(resp, url=api)
                                require_telegram_ok(body, url=api)
                            else:  # pragma: no cover
                                import requests as _requests  # type: ignore
                                from telegram_api import parse_telegram_json_from_response, require_telegram_ok

                                resp = _requests.post(api, json=payload, timeout=5)
                                body = parse_telegram_json_from_response(resp, url=api)
                                require_telegram_ok(body, url=api)
                        except Exception:
                            pass
            except Exception:
                pass
    except Exception:
        pass
    return redirect(url_for('admin_community_pending'))

@app.route('/admin/snippets/edit', methods=['GET', 'POST'])
@admin_required
def admin_snippet_edit():
    item_id = request.args.get('id') or request.form.get('id') or ''
    from database import db as _db
    coll = getattr(_db, 'snippets_collection', None)
    if coll is None:
        coll = getattr(_db.db, 'snippets')
    normalized_id = _db._get_repo()._normalize_snippet_identifier(item_id) if item_id else None
    if request.method == 'POST' and normalized_id is not None and coll is not None:
        try:
            upd = {
                'title': request.form.get('title') or '',
                'description': request.form.get('description') or '',
                'language': request.form.get('language') or 'text',
                'code': request.form.get('code') or '',
            }
            coll.update_one({'_id': normalized_id}, {'$set': upd})
            return redirect(url_for('admin_snippet_view', id=item_id))
        except Exception:
            pass
    # GET: load current
    doc = None
    try:
        if normalized_id is not None and coll is not None:
            raw = coll.find_one({'_id': normalized_id})
            if isinstance(raw, dict):
                doc = {
                    'title': raw.get('title', ''),
                    'description': raw.get('description', ''),
                    'language': raw.get('language', 'text'),
                    'code': raw.get('code', ''),
                }
    except Exception:
        doc = None
    return render_template('admin_snippet_edit.html', item=doc, item_id=item_id)


# --- Admin: Import multiple snippets from Markdown (UI) ---
@app.route('/admin/snippets/import', methods=['GET', 'POST'])
@admin_required
def admin_snippets_import():
    """Admin UI to import multiple snippets from a pasted Markdown document or a URL (incl. GitHub/Gist).

    On POST:
      - If source_url provided and content empty: fetch content from URL (best-effort, supports GitHub/Gist raw).
      - Parse markdown into (title, description, code, language) tuples.
      - If dry_run: render preview with counts without persisting.
      - Else: persist each snippet via repository and auto-approve by default.
    """
    from flask import request
    import re as _re
    import dataclasses as _dc
    import textwrap as _textwrap
    from typing import List as _List, Optional as _Optional, Tuple as _Tuple

    # Lazy imports to avoid top-level deps
    try:
        from urllib.parse import urlparse as _urlparse
        from urllib.request import Request as _Request, urlopen as _urlopen
    except Exception:  # pragma: no cover
        _urlparse = None  # type: ignore
        _Request = None  # type: ignore
        _urlopen = None  # type: ignore

    @_dc.dataclass
    class _ParsedSnippet:
        title: str
        description: str
        code: str
        language: str

    _FENCE_START_RE = _re.compile(r"^```([a-zA-Z0-9_+-]*)\s*$")
    _FENCE_END_RE = _re.compile(r"^```\s*$")

    def _strip_leading_decorations(text: str) -> str:
        t = text or ""
        while t and (t[0] in ('✅', '•', '*', '-', '–', '—', ' ', '\t')):
            t = t[1:].lstrip(' \t')
        return t

    def _match_header(line: str) -> _Optional[str]:
        """Match markdown header ##..#### without heavy regex to avoid ReDoS."""
        if not line:
            return None
        # Up to 3 leading spaces
        s = line
        lead = 0
        while lead < len(s) and lead < 3 and s[lead] == ' ':
            lead += 1
        s = s[lead:]
        # Count '#'
        i = 0
        while i < len(s) and s[i] == '#':
            i += 1
        if 2 <= i <= 4 and i < len(s) and s[i].isspace():
            title = s[i:].strip()
            return _strip_leading_decorations(title)
        return None

    def _extract_why(line: str) -> _Optional[str]:
        if not line:
            return None
        s = line.lstrip()
        prefix = "**למה זה שימושי:**"
        if s.startswith(prefix):
            return s[len(prefix):].strip()
        return None

    def _guess_language(value: str, fallback: str = "text") -> str:
        value = (value or "").strip().lower()
        if not value:
            return fallback
        mapping = {
            "py": "python",
            "js": "javascript",
            "ts": "typescript",
            "sh": "bash",
            "shell": "bash",
            "yml": "yaml",
            "md": "markdown",
            "golang": "go",
            "html5": "html",
            "css3": "css",
        }
        return mapping.get(value, value)

    def _maybe_to_raw_url(url: str) -> str:
        """Accept only GitHub file/blobs and Gist URLs and strictly parse."""
        try:
            parsed = _urlparse(url) if _urlparse else None
        except Exception:
            return ""
        if not parsed or not (parsed.scheme and parsed.netloc and parsed.path):
            return ""
        host = parsed.netloc.lower()
        path = parsed.path or ""
        if host == "github.com" and "/blob/" in path:
            parts = path.strip("/").split("/")
            if len(parts) >= 5:
                owner, repo, _blob, branch = parts[:4]
                rest_segments = parts[4:]
                # Allow dots in names (file extensions), forbid empty/"."/".." segments
                safe_re = r"^[A-Za-z0-9._\-]+$"
                if (
                    _re.match(safe_re, owner)
                    and _re.match(safe_re, repo)
                    and _re.match(safe_re, branch)
                    and all((_re.match(safe_re, p) and p not in ("", ".", "..")) for p in rest_segments)
                ):
                    tail = "/".join(rest_segments)
                    return f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{tail}"
                else:
                    return ""
        if host == "gist.github.com":
            parts = path.strip("/").split("/")
            if len(parts) >= 2:
                user, gist_id = parts[:2]
                safe_re = r"^[A-Za-z0-9._\-]+$"
                if _re.match(safe_re, user) and _re.match(safe_re, gist_id):
                    return f"https://gist.githubusercontent.com/{user}/{gist_id}/raw"
                else:
                    return ""
        return ""

    def _is_allowed_url(url: str) -> bool:
        """Allow only hardcoded raw GitHub/Gist hosts with HTTPS."""
        try:
            parsed = _urlparse(url) if _urlparse else None
        except Exception:
            return False
        if not parsed or not (parsed.scheme and parsed.netloc):
            return False
        scheme = parsed.scheme.lower()
        host = parsed.netloc.lower()
        if scheme != "https":
            return False
        # Disallow any URL containing '@', port other than 443, or fragments/queries
        if "@" in host or (":" in host and not host.endswith(":443")):
            return False
        if parsed.query or parsed.fragment:
            return False
        return host in {"raw.githubusercontent.com", "gist.githubusercontent.com"}

    def _fetch_url(url: str, timeout: int = 20) -> str:
        if _Request is None or _urlopen is None:
            raise RuntimeError("URL fetching is unavailable on this server")
        req = _Request(url, headers={"User-Agent": "CodeBot/WebApp-Importer"})
        with _urlopen(req, timeout=timeout) as resp:  # type: ignore[arg-type]
            data = resp.read()
            return data.decode("utf-8", errors="replace")

    def _parse_markdown(md: str) -> _List[_ParsedSnippet]:
        lines = (md or "").splitlines()
        results: _List[_ParsedSnippet] = []
        current_title: _Optional[str] = None
        current_description: _Optional[str] = None
        i = 0
        while i < len(lines):
            line = lines[i]
            # Header lines (##..#### Title)
            hdr = _match_header(line)
            if hdr is not None:
                current_title = hdr
                current_description = None
                i += 1
                continue
            # Why line ("**למה זה שימושי:** ...")
            why = _extract_why(line)
            if why is not None:
                current_description = why
                i += 1
                continue
            m_fence = _FENCE_START_RE.match(line)
            if m_fence:
                lang = _guess_language(m_fence.group(1) or "text")
                code_lines: _List[str] = []
                i += 1
                while i < len(lines):
                    if _FENCE_END_RE.match(lines[i]):
                        break
                    code_lines.append(lines[i])
                    i += 1
                if i < len(lines) and _FENCE_END_RE.match(lines[i]):
                    i += 1
                title = (current_title or "סניפט ללא כותרת").strip()
                description = (current_description or "מתוך מסמך מיובא").strip()
                description = description.replace("\n", " ").strip()
                if len(description) > 160:
                    description = description[:157].rstrip() + "..."
                code_text = "\n".join(code_lines).rstrip("\n")
                if len(code_text) > 150_000:
                    code_text = code_text[:150_000] + "\n# ... trimmed ..."
                results.append(_ParsedSnippet(title=title, description=description, code=code_text, language=lang))
                continue
            i += 1
        return results

    def _persist(snippets: _List[_ParsedSnippet], *, auto_approve: bool, dry_run: bool) -> _Tuple[int, int, int]:
        from database import db as _db
        def _exists_title_ci(title: str) -> bool:
            try:
                coll = getattr(_db, 'snippets_collection', None)
                if coll is None:
                    return False
                q = {"title": {"$regex": f"^{_re.escape(title)}$", "$options": "i"}}
                doc = coll.find_one(q)
                return bool(doc)
            except Exception:
                return False
        created = approved = skipped = 0
        for snip in snippets:
            if _exists_title_ci(snip.title):
                skipped += 1
                continue
            if dry_run:
                created += 1
                if auto_approve:
                    approved += 1
                continue
            try:
                res = _db._get_repo().create_snippet_proposal(
                    title=snip.title,
                    description=snip.description,
                    code=snip.code,
                    language=snip.language,
                    user_id=int(session.get('user_id') or 0),
                    username=(session.get('user_data') or {}).get('username') if isinstance(session.get('user_data'), dict) else None,
                )
                if res:
                    created += 1
                    if auto_approve:
                        ok = _db._get_repo().approve_snippet(res, int(session.get('user_id') or 0))
                        if ok:
                            approved += 1
                else:
                    skipped += 1
            except Exception:
                skipped += 1
        return created, approved, skipped

    if request.method == 'GET':
        return render_template('admin_snippets_import.html', result=None)

    # POST
    source_url = (request.form.get('source_url') or '').strip()
    content = request.form.get('content') or ''
    # HTML checkbox: when unchecked the key is absent -> should be False
    auto_approve = str(request.form.get('auto_approve') or '').lower() in {'on', '1', 'true', 'yes'}
    dry_run = (request.form.get('dry_run') or '') == 'on'

    text = content
    if not text and source_url:
        maybe_raw_url = _maybe_to_raw_url(source_url)
        if not maybe_raw_url or not _is_allowed_url(maybe_raw_url):
            err = "ניתן לייבא רק מ‑GitHub/Gist באמצעות מזהה חוקי (לא URL שרירותי)"
            return render_template('admin_snippets_import.html', error=err, result=None, source_url=source_url, content=content, auto_approve=auto_approve, dry_run=dry_run)
        try:
            text = _fetch_url(maybe_raw_url)
        except Exception as e:
            err = f"שגיאה בטעינת ה‑URL: {e}"
            return render_template('admin_snippets_import.html', error=err, result=None, source_url=source_url, content=content, auto_approve=auto_approve, dry_run=dry_run)

    if not text.strip():
        return render_template('admin_snippets_import.html', error="לא התקבל תוכן או URL", result=None, source_url=source_url, content=content, auto_approve=auto_approve, dry_run=dry_run)

    snippets = _parse_markdown(text)
    if not snippets:
        return render_template('admin_snippets_import.html', error="לא נמצאו סניפטים במסמך", result=None, source_url=source_url, content=content, auto_approve=auto_approve, dry_run=dry_run)

    created, approved, skipped = _persist(snippets, auto_approve=auto_approve, dry_run=dry_run)
    summary = {
        'parsed': len(snippets),
        'created': created,
        'approved': approved,
        'skipped': skipped,
        'auto_approve': auto_approve,
        'dry_run': dry_run,
        'titles': [s.title for s in snippets],
    }
    return render_template('admin_snippets_import.html', result=summary, error=None, source_url=source_url, content=content, auto_approve=auto_approve, dry_run=dry_run)


@app.route('/admin/snippets/translate', methods=['GET', 'POST'])
@admin_required
def admin_snippets_translate():
    coll, repo = _get_snippets_collection_and_repo()
    builtin_count = len(getattr(_snip_service, "BUILTIN_SNIPPETS", [])) if _snip_service is not None else 0
    stats = _collect_snippets_stats(coll)
    error = None
    import_result = None
    default_dry_run = True
    if request.method == 'POST':
        default_dry_run = bool(request.form.get('dry_run'))
        uploaded = request.files.get('json_file')
        if coll is None:
            error = "אוסף הסניפטים אינו זמין כרגע (יתכן ששרת ה-DB לא מחובר)."
        elif uploaded is None or not uploaded.filename:
            error = "נא לבחור קובץ JSON לייבוא."
        else:
            raw_bytes = uploaded.read()
            max_size = 5_000_000  # ~5MB
            if not raw_bytes:
                error = "הקובץ שנבחר ריק."
            elif len(raw_bytes) > max_size:
                error = "קובץ גדול מדי (עד 5MB). נסו לפצל או להסיר שדות מיותרים."
            else:
                try:
                    payload = json.loads(raw_bytes.decode('utf-8'))
                except Exception as exc:
                    error = f"JSON לא תקין: {exc}"
                else:
                    if not isinstance(payload, list):
                        error = "הקובץ חייב להכיל מערך של אובייקטים (list)."
                    else:
                        dry_run = bool(request.form.get('dry_run'))
                        import_result = _apply_snippet_json_import(coll, repo, payload, dry_run=dry_run)
                        default_dry_run = dry_run
    return render_template(
        'admin_snippets_translate.html',
        stats=stats,
        builtin_count=builtin_count,
        error=error,
        import_result=import_result,
        default_dry_run=default_dry_run,
    )


@app.route('/admin/snippets/export-json')
@admin_required
def admin_snippets_export_json():
    coll, _ = _get_snippets_collection_and_repo()
    include_pending = request.args.get('include_pending') == '1'
    payload = _build_snippet_export_payload(coll, include_pending=include_pending)
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    # התאריך בשם הקובץ הוא תווית לקריאת אדם, ולכן בשעון ישראל כמו כל תצוגה
    export_day = TimeUtils.to_israel_time(datetime.now(timezone.utc)).strftime('%Y%m%d')
    file_name = f"snippets-export-{export_day}.json"
    response = Response(body, mimetype='application/json; charset=utf-8')
    response.headers['Content-Disposition'] = f'attachment; filename="{file_name}"'
    return response


# --- Community library admin: minimal Edit/Delete ---
@app.route('/admin/community/delete', methods=['POST'])
@admin_required
def admin_community_delete():
    item_id = request.args.get('id') or request.form.get('id') or ''
    try:
        from bson import ObjectId  # type: ignore
    except Exception:
        ObjectId = None  # type: ignore
    try:
        from database import db as _db
        coll = getattr(_db, 'community_library_collection', None)
        if coll is None:
            coll = getattr(_db.db, 'community_library_items')
        if coll is not None and item_id:
            q = {'_id': ObjectId(item_id)} if ObjectId is not None else {'_id': item_id}
            coll.delete_one(q)
    except Exception:
        pass
    return redirect(url_for('community_library_page'))


@app.route('/admin/community/edit', methods=['GET', 'POST'])
@admin_required
def admin_community_edit():
    from flask import request
    try:
        from bson import ObjectId  # type: ignore
    except Exception:
        ObjectId = None  # type: ignore
    item_id = request.args.get('id') or request.form.get('id') or ''
    from database import db as _db
    coll = getattr(_db, 'community_library_collection', None)
    if coll is None:
        coll = getattr(_db.db, 'community_library_items')
    if request.method == 'POST' and coll is not None and item_id:
        try:
            q = {'_id': ObjectId(item_id)} if ObjectId is not None else {'_id': item_id}
            upd = {
                'title': request.form.get('title') or '',
                'description': request.form.get('description') or '',
                'url': request.form.get('url') or '',
            }
            coll.update_one(q, {'$set': upd})
            return redirect(url_for('community_library_page'))
        except Exception:
            pass
    # GET: load current
    doc = None
    try:
        if coll is not None and item_id:
            q = {'_id': ObjectId(item_id)} if ObjectId is not None else {'_id': item_id}
            raw = coll.find_one(q)
            if isinstance(raw, dict):
                doc = {
                    'title': raw.get('title', ''),
                    'description': raw.get('description', ''),
                    'url': raw.get('url', ''),
                }
    except Exception:
        doc = None
    return render_template('admin_community_edit.html', item=doc, item_id=item_id)


# --- Announcements: Admin UI + Public API ---
def _normalize_announcement_link(raw: str) -> str:
    try:
        v = (raw or "").strip()
        if not v:
            return ""
        # קישור פנימי מותר: מתחיל ב-
        if v.startswith('/'):
            return v
        # קישור חיצוני: https בלבד
        if v.lower().startswith('https://'):
            return v
        return ""
    except Exception:
        return ""

def _announcement_doc_to_json(doc: Dict[str, Any]) -> Dict[str, Any]:
    return {
        'id': str(doc.get('_id')),
        'text': str(doc.get('text') or ''),
        'link': (doc.get('link') or None) if str(doc.get('link') or '').strip() else None,
    }


def _normalize_announcement_paths(raw: str) -> list[str]:
    """מקבל מחרוזת עם פסיקים/שורות ומחזיר רשימת נתיבים תקינים שיתאימו ע"פ כללים פשוטים.

    כללים:
    - חייב להתחיל ב-'/'
    - רווחים ייגזרו
    - תו '*' מותר בסוף התבנית (prefix match), למשל: '/files*'
    - תווים אחרים יישמרו כפי שהם (ללא Regex)
    """
    try:
        parts = []
        for token in str(raw or '').replace('\n', ',').replace('\r', ',').split(','):
            s = (token or '').strip()
            if not s:
                continue
            if not s.startswith('/'):
                continue
            parts.append(s)
        # הסר כפילויות תוך שמירה על סדר
        seen = set()
        uniq = []
        for p in parts:
            if p in seen:
                continue
            seen.add(p)
            uniq.append(p)
        return uniq
    except Exception:
        return []


def _runtime_env_segment() -> str:
    """ממפה ENV לקטגוריה לוגית: 'prod' או 'dev'."""
    try:
        name = (os.getenv('ENVIRONMENT') or os.getenv('ENV') or 'production').strip().lower()
        if name in {'dev', 'development', 'local'}:
            return 'dev'
        return 'prod'
    except Exception:
        return 'prod'


def _path_matches(pattern: str, current_path: str) -> bool:
    try:
        pat = str(pattern or '').strip()
        path = str(current_path or '/').strip()
        if not pat.startswith('/'):
            return False
        if pat.endswith('*'):
            prefix = pat[:-1]
            return path.startswith(prefix)
        return path == pat
    except Exception:
        return False


def _announcement_matches_context(doc: Dict[str, Any], current_path: str) -> bool:
    """בודק התאמת הכרזה לנתיב ולסביבה. ברירת מחדל: רק /login ו-/files."""
    try:
        # התאמת סביבה
        env_rule = str(doc.get('env') or 'all').strip().lower()
        env_seg = _runtime_env_segment()
        if env_rule not in {'all', 'prod', 'dev'}:
            env_rule = 'all'
        if env_rule != 'all' and env_rule != env_seg:
            return False

        # התאמת נתיב
        paths: list[str] = list(doc.get('paths') or [])
        # אם אין כלל paths — ברירת מחדל רק לעמודים הראשיים
        default_paths = ['/login', '/files']
        rules = paths if len(paths) > 0 else default_paths
        for pat in rules:
            if _path_matches(str(pat), current_path):
                return True
        return False
    except Exception:
        return False


@app.route('/api/v1/announcements/active', methods=['GET'])
def api_active_announcement():
    # אנדפוינט מחזיר את ההכרזה הפעילה או null; עם debug=1 לאדמין מוחזר הסבר מפורט
    try:
        _db = get_db()
    except Exception:
        return jsonify(None)
    try:
        current_path = (request.args.get('path') or request.path or '/').strip()
        debug_flag = str((request.args.get('debug') or '').strip().lower()) in {'1', 'true', 'yes'}
        try:
            uid = int(session.get('user_id') or 0)
        except Exception:
            uid = 0
        admin_view = bool(uid and is_admin(uid) and debug_flag)

        doc = _db.announcements.find_one({'is_active': True}, sort=[('updated_at', DESCENDING)])
        if not doc:
            resp = jsonify(None)
            if admin_view:
                try:
                    resp.headers['X-Announcement-Reason'] = 'no_active_doc'
                    resp.headers['X-Announcement-Path'] = str(current_path)
                    resp.headers['X-Announcement-Env-Seg'] = _runtime_env_segment()
                except Exception:
                    pass
            return resp, 200

        matches = _announcement_matches_context(doc, current_path)
        if not matches:
            resp = jsonify(None)
            if admin_view:
                try:
                    resp.headers['X-Announcement-Reason'] = 'context_mismatch'
                    resp.headers['X-Announcement-Env-Rule'] = str(doc.get('env') or 'all')
                    resp.headers['X-Announcement-Env-Seg'] = _runtime_env_segment()
                    resp.headers['X-Announcement-Paths'] = ','.join(list(doc.get('paths') or []))
                    resp.headers['X-Announcement-Path'] = str(current_path)
                except Exception:
                    pass
            return resp, 200

        payload = _announcement_doc_to_json(doc)
        resp = jsonify(payload)
        if admin_view:
            try:
                resp.headers['X-Announcement-Reason'] = 'ok'
                resp.headers['X-Announcement-Env-Rule'] = str(doc.get('env') or 'all')
                resp.headers['X-Announcement-Env-Seg'] = _runtime_env_segment()
                resp.headers['X-Announcement-Paths'] = ','.join(list(doc.get('paths') or []))
                resp.headers['X-Announcement-Path'] = str(current_path)
                resp.headers['X-Announcement-Id'] = payload.get('id', '')
            except Exception:
                pass
        return resp, 200
    except Exception:
        return jsonify(None)


@app.route('/admin/announcements', methods=['GET'])
@admin_required
def admin_announcements_index():
    items: list[dict] = []
    try:
        _db = get_db()
        cur = _db.announcements.find({}, sort=[('created_at', DESCENDING)])
        for d in cur:
            try:
                items.append({
                    '_id': str(d.get('_id')),
                    'text': str(d.get('text') or ''),
                    'link': str(d.get('link') or ''),
                    'is_active': bool(d.get('is_active', False)),
                    'paths': list(d.get('paths') or []),
                    'env': str(d.get('env') or 'all'),
                    'created_at': d.get('created_at'),
                    'updated_at': d.get('updated_at'),
                })
            except Exception:
                pass
    except Exception:
        items = []
    return render_template('admin_announcements.html', items=items)


@app.route('/admin/announcements/new', methods=['GET', 'POST'])
@admin_required
def admin_announcements_new():
    if request.method == 'GET':
        return render_template('admin_announcements.html', create_mode=True, items=None)
    # POST: create
    text = (request.form.get('text') or '').strip()
    link = _normalize_announcement_link(request.form.get('link') or '')
    paths_raw = request.form.get('paths') or ''
    paths = _normalize_announcement_paths(paths_raw)
    env_rule = (request.form.get('env') or 'all').strip().lower()
    env_rule = env_rule if env_rule in {'all', 'prod', 'dev'} else 'all'
    is_active = str(request.form.get('is_active') or '').lower() in {'on', '1', 'true', 'yes'}
    if not text:
        return render_template('admin_announcements.html', create_mode=True, error='חובה להזין טקסט להכרזה', form={'text': text, 'link': link, 'is_active': is_active})
    try:
        _db = get_db()
    except Exception:
        return render_template('admin_announcements.html', create_mode=True, error='שגיאת מסד נתונים')
    now = datetime.now(timezone.utc)
    try:
        if is_active:
            try:
                _db.announcements.update_many({'is_active': True}, {'$set': {'is_active': False, 'updated_at': now}})
            except Exception:
                pass
        doc = {
            'text': text[:280],
            'link': link,
            'is_active': bool(is_active),
            'created_at': now,
            'updated_at': now,
            'paths': paths,
            'env': env_rule,
        }
        _db.announcements.insert_one(doc)
    except Exception:
        return render_template('admin_announcements.html', create_mode=True, error='שמירת ההכרזה נכשלה')
    return redirect(url_for('admin_announcements_index'))


@app.route('/admin/announcements/edit', methods=['GET', 'POST'])
@admin_required
def admin_announcements_edit():
    try:
        _db = get_db()
    except Exception:
        return redirect(url_for('admin_announcements_index'))
    item_id = (request.args.get('id') or request.form.get('id') or '').strip()
    from bson import ObjectId  # type: ignore
    if request.method == 'POST':
        text = (request.form.get('text') or '').strip()
        link = _normalize_announcement_link(request.form.get('link') or '')
        paths_raw = request.form.get('paths') or ''
        paths = _normalize_announcement_paths(paths_raw)
        env_rule = (request.form.get('env') or 'all').strip().lower()
        env_rule = env_rule if env_rule in {'all', 'prod', 'dev'} else 'all'
        is_active = str(request.form.get('is_active') or '').lower() in {'on', '1', 'true', 'yes'}
        if not text:
            return render_template('admin_announcements.html', edit_mode=True, error='חובה להזין טקסט', item_id=item_id)
        now = datetime.now(timezone.utc)
        try:
            if is_active:
                try:
                    _db.announcements.update_many({'is_active': True, '_id': {'$ne': ObjectId(item_id)}}, {'$set': {'is_active': False, 'updated_at': now}})
                except Exception:
                    pass
            _db.announcements.update_one(
                {'_id': ObjectId(item_id)},
                {'$set': {
                    'text': text[:280],
                    'link': link,
                    'is_active': bool(is_active),
                    'updated_at': now,
                    'paths': paths,
                    'env': env_rule,
                }}
            )
        except Exception:
            return render_template('admin_announcements.html', edit_mode=True, error='עדכון נכשל', item_id=item_id)
        return redirect(url_for('admin_announcements_index'))
    # GET: load existing
    try:
        doc = _db.announcements.find_one({'_id': ObjectId(item_id)})
        if not isinstance(doc, dict):
            return redirect(url_for('admin_announcements_index'))
        item = {
            '_id': str(doc.get('_id')),
            'text': str(doc.get('text') or ''),
            'link': str(doc.get('link') or ''),
            'is_active': bool(doc.get('is_active', False)),
            'paths': ', '.join([str(p) for p in (doc.get('paths') or [])]) if isinstance(doc.get('paths'), (list, tuple)) else '',
            'env': str(doc.get('env') or 'all'),
        }
        return render_template('admin_announcements.html', edit_mode=True, item=item)
    except Exception:
        return redirect(url_for('admin_announcements_index'))


@app.route('/admin/announcements/delete', methods=['POST'])
@admin_required
def admin_announcements_delete():
    try:
        _db = get_db()
    except Exception:
        return redirect(url_for('admin_announcements_index'))
    item_id = (request.args.get('id') or request.form.get('id') or '').strip()
    try:
        from bson import ObjectId  # type: ignore
        _db.announcements.delete_one({'_id': ObjectId(item_id)})
    except Exception:
        pass
    return redirect(url_for('admin_announcements_index'))


@app.route('/admin/announcements/activate')
@admin_required
def admin_announcements_activate():
    try:
        _db = get_db()
    except Exception:
        return redirect(url_for('admin_announcements_index'))
    item_id = (request.args.get('id') or '').strip()
    if not item_id:
        return redirect(url_for('admin_announcements_index'))
    now = datetime.now(timezone.utc)
    try:
        from bson import ObjectId  # type: ignore
        _db.announcements.update_many({'is_active': True}, {'$set': {'is_active': False, 'updated_at': now}})
        _db.announcements.update_one({'_id': ObjectId(item_id)}, {'$set': {'is_active': True, 'updated_at': now}})
    except Exception:
        pass
    return redirect(url_for('admin_announcements_index'))


@app.route('/admin/force-index-creation')
@admin_required
def force_index_creation():
    """
    Endpoint לבדיקת/יצירת אינדקס active_recent_fixed על code_snippets.
    אם האינדקס כבר קיים - מחזיר את המצב הנוכחי.
    שם עקבי עם database/manager.py.
    """
    import json
    from bson import json_util
    
    results = {}
    try:
        from pymongo import IndexModel, ASCENDING, DESCENDING

        db = get_db()
        collection = db.code_snippets

        # בדיקה אם האינדקס כבר קיים
        existing_indexes = list(collection.list_indexes())
        index_names = [idx.get("name") for idx in existing_indexes]
        
        # שם עקבי עם manager.py
        target_index_name = "active_recent_fixed"
        old_index_name = "active_recent_idx"
        
        # מחיקת האינדקס הישן אם קיים
        if old_index_name in index_names:
            try:
                collection.drop_index(old_index_name)
                results['dropped_old'] = f"✅ Dropped old index '{old_index_name}'"
            except Exception:
                pass
        
        if target_index_name in index_names:
            # האינדקס כבר קיים - זה טוב!
            results['status'] = f"✅ Index '{target_index_name}' already exists!"
            results['message'] = (
                "האינדקס כבר קיים ועובד. "
                "הבעיה היא לא האינדקס - הבעיה היא דפוס השאילתות עם $or. "
                "לך ל-/admin/fix-is-active?action=migrate כדי לתקן את הנתונים."
            )
        else:
            # ניסיון ליצור את האינדקס
            model = IndexModel(
                [("is_active", ASCENDING), ("created_at", DESCENDING)],
                name=target_index_name,
                background=True
            )
            try:
                collection.create_indexes([model])
                results['status'] = f"✅ Index '{target_index_name}' created successfully!"
            except Exception as create_err:
                err_str = str(create_err)
                if "IndexOptionsConflict" in err_str or "already exists" in err_str.lower():
                    results['status'] = f"✅ Index already exists (different name)"
                    results['message'] = "האינדקס כבר קיים. הבעיה היא בדפוס השאילתות, לא באינדקס."
                else:
                    raise create_err

        # החזרת רשימת האינדקסים
        results['indexes'] = json.loads(json_util.dumps(list(collection.list_indexes())))
        results['next_step'] = "הרץ /admin/fix-is-active?action=migrate כדי לתקן את הנתונים"

        return jsonify(results)

    except Exception as e:
        logger.exception("force_index_creation_failed")
        return jsonify({"error": str(e), "status": "failed"}), 500


@app.route('/admin/create-job-trigger-index')
@admin_required
def create_job_trigger_index():
    """
    יצירת אינדקס על job_trigger_requests.status
    למניעת COLLSCAN בזמן polling.
    """
    import json
    from bson import json_util

    results = {}
    try:
        from pymongo import IndexModel, ASCENDING

        db = get_db()
        collection = db.job_trigger_requests

        # בדיקה אם האינדקס כבר קיים
        existing_indexes = list(collection.list_indexes())
        index_names = [idx.get("name") for idx in existing_indexes]

        target_index_name = "status_idx"

        if target_index_name in index_names:
            results['status'] = f"✅ Index '{target_index_name}' already exists!"
            results['message'] = "האינדקס כבר קיים - הבעיה אמורה להיפתר."
        else:
            # יצירת האינדקס
            model = IndexModel(
                [("status", ASCENDING)],
                name=target_index_name,
                background=True
            )
            try:
                collection.create_indexes([model])
                results['status'] = f"✅ Index '{target_index_name}' created successfully!"
                results['message'] = "האינדקס נוצר - ה-COLLSCAN אמור להיעלם."
            except Exception as create_err:
                err_str = str(create_err)
                if "IndexOptionsConflict" in err_str or "already exists" in err_str.lower():
                    results['status'] = f"✅ Index already exists (different name)"
                else:
                    raise create_err

        # החזרת רשימת האינדקסים
        results['indexes'] = json.loads(json_util.dumps(list(collection.list_indexes())))

        return jsonify(results)

    except Exception as e:
        logger.exception("create_job_trigger_index_failed")
        return jsonify({"error": str(e), "status": "failed"}), 500


@app.route('/admin/create-global-search-index')
@admin_required
def create_global_search_index():
    """
    יצירת אינדקס TEXT לחיפוש גלובלי על code_snippets.
    מאפשר להפעיל בנייה יזומה ולבדוק אם יש פעולת Index Build פעילה.
    """
    import json
    from bson import json_util

    results = {}
    try:
        from pymongo import IndexModel, TEXT

        db = get_db()
        collection = db.code_snippets

        target_index_name = "search_text_idx"

        # שליחת פקודת יצירה (idempotent בפועל; אם כבר קיים - לא אמור להזיק)
        model = IndexModel(
            [("file_name", TEXT), ("description", TEXT), ("tags", TEXT), ("code", TEXT)],
            name=target_index_name,
            background=True,
        )
        try:
            collection.create_indexes([model])
            results["status"] = f"✅ Command Sent for {target_index_name}"
        except Exception as create_err:
            err_str = str(create_err or "")
            err_l = err_str.lower()
            code = getattr(create_err, "code", None)
            is_conflict = bool(
                code in {85, 86}
                or "indexoptionsconflict" in err_l
                or "indexkeyspecsconflict" in err_l
                or "already exists" in err_l
            )
            if is_conflict:
                results["status"] = f"✅ Index '{target_index_name}' already exists (or equivalent)"
                results["message"] = err_str
            else:
                raise

        # רשימת אינדקסים עדכנית
        results["indexes"] = json.loads(json_util.dumps(list(collection.list_indexes())))

        # בדיקת פעולות בניית אינדקסים פעילות (best-effort; תלוי הרשאות/Atlas tier)
        building_ops = []
        building_error = None
        try:
            current_ops = db.command({"currentOp": 1, "command.createIndexes": {"$exists": True}})
            for op in current_ops.get("inprog", []) or []:
                cmd = op.get("command") or {}
                if cmd.get("createIndexes") == "code_snippets":
                    building_ops.append(op)
        except Exception as e:
            # fallback תואם Shared Tier
            try:
                ops = db.command({"currentOp": 1, "active": True})
                for op in ops.get("inprog", []) or []:
                    cmd = op.get("command") or {}
                    msg = op.get("msg", "")
                    # ב-fallback נספור רק אם זו בניית אינדקס של code_snippets (ולא כל "Index Build" כללי)
                    if cmd.get("createIndexes") == "code_snippets" or ("Index Build" in (msg or "") and "code_snippets" in (msg or "")):
                        building_ops.append(op)
            except Exception as e2:
                building_error = f"{e} | {e2}"

        results["building_ops"] = {
            "active_count": len(building_ops),
            "status": "✅ אין בנייה פעילה" if not building_ops else f"⏳ {len(building_ops)} פעולות בנייה פעילות",
            "operations": json.loads(json_util.dumps(building_ops)) if building_ops else [],
        }
        if building_error:
            results["building_ops"]["error"] = building_error

        return jsonify(results)

    except Exception as e:
        logger.exception("create_global_search_index_failed")
        return jsonify({"error": str(e), "status": "failed"}), 500


@app.route('/admin/verify-indexes')
@admin_required
def verify_indexes():
    """
    סקריפט אימות אינדקסים מקיף.
    בודק:
    1. פעולות בניית אינדקסים פעילות (currentOp)
    2. אינדקסים בקולקשן users (לבדיקת user_id)
    3. אינדקסים בקולקשן note_reminders
    4. אינדקסים בקולקציות קריטיות נוספות
    5. אינדקס ה-TTL שמרוקן את סל המיחזור, וכמה פריטים שתאריכם עבר עדיין בסל
    """
    import json
    from bson import json_util

    results = {
        "current_index_builds": {},
        "users_indexes": {},
        "note_reminders_indexes": {},
        "job_trigger_requests_indexes": {},
        "code_snippets_indexes": {},
        "recycle_bin_ttl": {},
        "summary": {}
    }

    try:
        db = get_db()

        # 1. בדיקת פעולות בניית אינדקסים פעילות
        try:
            current_ops = db.command({
                "currentOp": 1,
                "command.createIndexes": {"$exists": True}
            })
            in_progress = current_ops.get("inprog", [])
            results["current_index_builds"] = {
                "active_count": len(in_progress),
                "status": "✅ אין פעולות בנייה פעילות" if not in_progress else f"⏳ {len(in_progress)} פעולות בנייה פעילות",
                "operations": json.loads(json_util.dumps(in_progress)) if in_progress else []
            }
        except Exception as e:
            results["current_index_builds"] = {"error": str(e)}

        # 2. אינדקסים בקולקשן users
        try:
            users_indexes = list(db.users.list_indexes())
            has_user_id_idx = any(
                "user_id" in str(idx.get("key", {})) 
                for idx in users_indexes
            )
            results["users_indexes"] = {
                "count": len(users_indexes),
                "has_user_id_index": has_user_id_idx,
                "status": "✅ קיים אינדקס על user_id" if has_user_id_idx else "⚠️ חסר אינדקס על user_id!",
                "indexes": json.loads(json_util.dumps(users_indexes))
            }
        except Exception as e:
            results["users_indexes"] = {"error": str(e)}

        # 3. אינדקסים בקולקשן note_reminders
        try:
            reminders_indexes = list(db.note_reminders.list_indexes())
            results["note_reminders_indexes"] = {
                "count": len(reminders_indexes),
                "status": f"✅ {len(reminders_indexes)} אינדקסים קיימים",
                "indexes": json.loads(json_util.dumps(reminders_indexes))
            }
        except Exception as e:
            results["note_reminders_indexes"] = {"error": str(e)}

        # 4. אינדקסים בקולקשן job_trigger_requests
        try:
            job_indexes = list(db.job_trigger_requests.list_indexes())
            has_status_idx = any(
                "status" in str(idx.get("key", {})) 
                for idx in job_indexes
            )
            results["job_trigger_requests_indexes"] = {
                "count": len(job_indexes),
                "has_status_index": has_status_idx,
                "status": "✅ קיים אינדקס על status" if has_status_idx else "⚠️ חסר אינדקס על status!",
                "indexes": json.loads(json_util.dumps(job_indexes))
            }
        except Exception as e:
            results["job_trigger_requests_indexes"] = {"error": str(e)}

        # 5. אינדקסים בקולקשן code_snippets
        try:
            snippets_indexes = list(db.code_snippets.list_indexes())
            has_active_idx = any(
                "is_active" in str(idx.get("key", {})) and "created_at" in str(idx.get("key", {}))
                for idx in snippets_indexes
            )
            results["code_snippets_indexes"] = {
                "count": len(snippets_indexes),
                "has_is_active_created_at_index": has_active_idx,
                "status": "✅ קיים אינדקס מורכב על is_active + created_at" if has_active_idx else "⚠️ חסר אינדקס מורכב!",
                "indexes": json.loads(json_util.dumps(snippets_indexes))
            }
        except Exception as e:
            results["code_snippets_indexes"] = {"error": str(e)}

        # 6. אינדקס ה-TTL של סל המיחזור. אינדקס של התנהגות: בלעדיו אף פריט בסל
        # לא נמחק, והעמוד /trash מציג "נמחק סופית ב-" על תאריכים שעברו. המפרט
        # וההשוואה אליו יושבים ב-file_deletion.py; מסלול העלייה יוצר את האינדקס
        # (DatabaseManager._create_recycle_bin_ttl_indexes), וכאן רק בודקים.
        # "עבר ועדיין בסל" אמור להיות 0: תהליך ה-TTL של מונגו רץ פעם בדקה
        # (https://www.mongodb.com/docs/manual/core/index-ttl/), ולכן מספר קטן
        # לרגע הוא תקין ומספר שנשאר הוא אינדקס שאינו עובד.
        now_utc = datetime.now(timezone.utc)
        for coll_name in RECYCLE_BIN_COLLECTIONS:
            try:
                on_field = [
                    dict(idx) for idx in db[coll_name].list_indexes()
                    if RECYCLE_BIN_TTL_FIELD in dict(idx.get("key") or {})
                ]
                matching = [idx.get("name") for idx in on_field if is_recycle_bin_ttl_index(idx)]
                overdue = db[coll_name].count_documents(
                    {"is_active": False, RECYCLE_BIN_TTL_FIELD: {"$lt": now_utc}}
                )
                results["recycle_bin_ttl"][coll_name] = {
                    "ttl_index_present": bool(matching),
                    "ttl_index_names": matching,
                    "indexes_on_field": json.loads(json_util.dumps(on_field)),
                    "overdue_still_in_trash": int(overdue),
                    "status": (
                        "✅ אינדקס ה-TTL קיים ותואם למפרט" if matching
                        else "⚠️ חסר אינדקס TTL — פריטים בסל לא יימחקו לעולם"
                    ),
                }
            except Exception as e:
                results["recycle_bin_ttl"][coll_name] = {"error": str(e)}

        # סיכום
        warnings = []
        if not results.get("users_indexes", {}).get("has_user_id_index"):
            warnings.append("חסר אינדקס על users.user_id")
        if not results.get("job_trigger_requests_indexes", {}).get("has_status_index"):
            warnings.append("חסר אינדקס על job_trigger_requests.status")
        if not results.get("code_snippets_indexes", {}).get("has_is_active_created_at_index"):
            warnings.append("חסר אינדקס מורכב על code_snippets")
        for coll_name in RECYCLE_BIN_COLLECTIONS:
            section = results["recycle_bin_ttl"].get(coll_name, {})
            # "לא הצלחתי לבדוק" אינו "חסר" — ערבוב ביניהם שולח לתקן את הדבר הלא נכון.
            if "error" in section:
                warnings.append(f"לא ניתן לבדוק את אינדקס ה-TTL של סל המיחזור ב-{coll_name}")
            elif not section.get("ttl_index_present"):
                warnings.append(f"חסר אינדקס TTL לסל המיחזור ב-{coll_name}")
        
        results["summary"] = {
            "all_critical_indexes_present": len(warnings) == 0,
            "warnings": warnings if warnings else ["✅ כל האינדקסים הקריטיים קיימים!"],
            "builds_in_progress": results.get("current_index_builds", {}).get("active_count", 0)
        }

        return jsonify(results)

    except Exception as e:
        logger.exception("verify_indexes_failed")
        return jsonify({"error": str(e), "status": "failed"}), 500


@app.route('/admin/create-users-index')
@admin_required
def create_users_index():
    """
    יצירת אינדקס על users.user_id
    למניעת COLLSCAN בזמן update לפי user_id.
    """
    import json
    from bson import json_util

    results = {}
    try:
        from pymongo import IndexModel, ASCENDING

        db = get_db()
        collection = db.users

        # בדיקה אם האינדקס כבר קיים
        existing_indexes = list(collection.list_indexes())
        
        # בדיקה אם יש אינדקס על user_id
        has_user_id_idx = any(
            idx.get("key", {}).get("user_id") is not None
            for idx in existing_indexes
        )

        if has_user_id_idx:
            results['status'] = "✅ Index on 'user_id' already exists!"
            results['message'] = "האינדקס כבר קיים - אין צורך ליצור חדש."
        else:
            # יצירת האינדקס
            model = IndexModel(
                [("user_id", ASCENDING)],
                name="user_id_idx",
                background=True
            )
            try:
                collection.create_indexes([model])
                results['status'] = "✅ Index 'user_id_idx' created successfully!"
                results['message'] = "האינדקס נוצר - ה-COLLSCAN על users אמור להיעלם."
            except Exception as create_err:
                err_str = str(create_err)
                if "IndexOptionsConflict" in err_str or "already exists" in err_str.lower():
                    results['status'] = "✅ Index already exists (different name)"
                else:
                    raise create_err

        # החזרת רשימת האינדקסים
        results['indexes'] = json.loads(json_util.dumps(list(collection.list_indexes())))

        return jsonify(results)

    except Exception as e:
        logger.exception("create_users_index_failed")
        return jsonify({"error": str(e), "status": "failed"}), 500


@app.route('/admin/fix-is-active')
@admin_required
def fix_is_active():
    """
    🚨 CRITICAL: תיקון הבעיה האמיתית של Slow Queries!
    
    הבעיה (היסטורית): השאילתות השתמשו ב-$or/exists לצורך תאימות לאחור,
    וזה מנע שימוש יעיל באינדקסים.
    
    הפתרון:
    1. מיגרציה: הוספת is_active: true לכל המסמכים שחסר להם השדה
    2. לאחר מכן: השאילתות יוכלו להשתמש בפילטר ישיר {is_active: true}
    
    פרמטרים (query string):
    - action=status: רק בדיקת סטטוס (ברירת מחדל)
    - action=migrate: הרצת המיגרציה (מוגבל לבאטש בכל קריאה)
    - batch_size=N: גודל באטש (ברירת מחדל: 5000, מקסימום: 10000)
    """
    import json
    from bson import json_util
    
    results = {}
    action = request.args.get('action', 'status')
    
    try:
        batch_size = min(10000, max(100, int(request.args.get('batch_size', 5000))))
    except (ValueError, TypeError):
        batch_size = 5000
    
    try:
        db = get_db()
        
        # בדיקת שתי הקולקציות
        collections_to_check = ['code_snippets', 'large_files']
        
        for coll_name in collections_to_check:
            collection = db[coll_name]
            
            # ספירת מסמכים לפני המיגרציה
            missing_count_before = collection.count_documents({"is_active": {"$exists": False}})
            total_count = collection.count_documents({})
            
            results[coll_name] = {
                "total_documents": total_count,
                "missing_before_migration": missing_count_before,
            }
            
            if action == 'migrate' and missing_count_before > 0:
                # מיגרציה עם באטצ'ינג אמיתי:
                # MongoDB update_many לא תומך ב-limit, אז נשתמש ב-find + update עם $in
                from bson import ObjectId
                
                # שליפת IDs של מסמכים שחסר להם is_active (מוגבל לבאטש)
                docs_to_update = list(collection.find(
                    {"is_active": {"$exists": False}},
                    {"_id": 1},
                ).limit(batch_size))
                
                ids_to_update = [doc["_id"] for doc in docs_to_update]
                
                if ids_to_update:
                    # עדכון רק המסמכים שנבחרו
                    result = collection.update_many(
                        {"_id": {"$in": ids_to_update}},
                        {"$set": {"is_active": True}},
                    )
                    results[coll_name]["migrated_count"] = result.modified_count
                else:
                    results[coll_name]["migrated_count"] = 0
                
                results[coll_name]["action"] = "migrate"
                results[coll_name]["batch_size_used"] = batch_size
            else:
                results[coll_name]["migrated_count"] = 0
                results[coll_name]["action"] = "status_only"
            
            # ספירה מחודשת אחרי המיגרציה (לדיוק בסיכום)
            missing_count_after = collection.count_documents({"is_active": {"$exists": False}})
            has_is_active_count = collection.count_documents({"is_active": {"$exists": True}})
            
            results[coll_name]["missing_after_migration"] = missing_count_after
            results[coll_name]["with_is_active"] = has_is_active_count
            results[coll_name]["percentage_fixed"] = round((has_is_active_count / total_count * 100) if total_count > 0 else 100, 2)
        
        # סיכום כללי - משתמש בספירות אחרי המיגרציה
        total_missing_after = sum(r.get("missing_after_migration", 0) for r in results.values() if isinstance(r, dict))
        total_migrated = sum(r.get("migrated_count", 0) for r in results.values() if isinstance(r, dict))
        
        results["summary"] = {
            "total_missing_after_migration": total_missing_after,
            "total_migrated_this_call": total_migrated,
            "ready_for_optimized_queries": total_missing_after == 0,
            "batch_size": batch_size,
            "next_step": (
                "✅ כל המסמכים מכילים is_active - אפשר לעדכן את השאילתות לפילטר ישיר!"
                if total_missing_after == 0
                else f"⚠️ עדיין יש {total_missing_after} מסמכים ללא is_active. הרץ ?action=migrate שוב."
            ),
        }
        
        if action == 'migrate':
            results["summary"]["action_taken"] = "migrate"
            if total_missing_after > 0:
                results["summary"]["recommendation"] = (
                    f"המשך להריץ ?action=migrate עד שכל המסמכים יתוקנו. "
                    f"תיקנתי {total_migrated} מסמכים בקריאה זו, נותרו {total_missing_after}."
                )
        
        return jsonify(results)
        
    except Exception as e:
        logger.exception("fix_is_active_failed")
        return jsonify({"error": str(e), "status": "failed"}), 500


@app.route('/admin/diagnose-slow-queries')
@admin_required
def diagnose_slow_queries():
    """
    אבחון מפורט של בעיית השאילתות האיטיות.
    מציג:
    1. מצב האינדקסים
    2. כמה מסמכים חסר להם is_active
    3. דוגמת explain על שאילתה טיפוסית
    """
    import json
    from bson import json_util
    
    results = {"diagnosis": {}, "indexes": {}, "explain_test": {}}
    
    try:
        db = get_db()
        collection = db.code_snippets
        
        # 1. מצב האינדקסים
        indexes = list(collection.list_indexes())
        results["indexes"] = {
            "count": len(indexes),
            "list": json.loads(json_util.dumps(indexes)),
        }
        
        # 2. בדיקת מסמכים חסרי is_active
        missing_is_active = collection.count_documents({"is_active": {"$exists": False}})
        total = collection.count_documents({})
        results["diagnosis"]["missing_is_active"] = missing_is_active
        results["diagnosis"]["total_documents"] = total
        results["diagnosis"]["percentage_with_is_active"] = round(((total - missing_is_active) / total * 100) if total > 0 else 100, 2)
        
        # 3. בדיקת explain על שאילתה טיפוסית
        # לאחר המיגרציה: משתמשים בפילטר פשוט וידידותי לאינדקסים
        slow_query = {"is_active": True}
        
        # explain באמצעות db.command (תואם PyMongo 4.x)
        try:
            explain_slow = db.command(
                "explain",
                {"find": "code_snippets", "filter": slow_query},
                verbosity="queryPlanner"
            )
            winning_plan = explain_slow.get("queryPlanner", {}).get("winningPlan", {})
            slow_result = {
                "query": str(slow_query),
                "winning_plan_stage": winning_plan.get("stage", "UNKNOWN"),
                "index_used": winning_plan.get("indexName"),
                "full_explain": json.loads(json_util.dumps(winning_plan)),
            }
            # שמירה על מפתח חדש + תאימות לאחור (כדי לא לשבור מי שעוקב אחרי ה-json)
            results["explain_test"]["slow_query_direct"] = slow_result
            results["explain_test"]["slow_query_with_or"] = slow_result
        except Exception as e:
            err_obj = {"error": str(e)}
            results["explain_test"]["slow_query_direct"] = err_obj
            results["explain_test"]["slow_query_with_or"] = err_obj
        
        # explain על שאילתה מהירה (פילטר ישיר)
        fast_query = {"is_active": True}
        try:
            explain_fast = db.command(
                "explain",
                {"find": "code_snippets", "filter": fast_query},
                verbosity="queryPlanner"
            )
            winning_plan = explain_fast.get("queryPlanner", {}).get("winningPlan", {})
            results["explain_test"]["fast_query_direct"] = {
                "query": str(fast_query),
                "winning_plan_stage": winning_plan.get("stage", "UNKNOWN"),
                "index_used": winning_plan.get("indexName"),
                "full_explain": json.loads(json_util.dumps(winning_plan)),
            }
        except Exception as e:
            results["explain_test"]["fast_query_direct"] = {"error": str(e)}
        
        # 4. המלצות
        results["recommendations"] = []
        
        if missing_is_active > 0:
            results["recommendations"].append({
                "priority": "CRITICAL",
                "issue": f"יש {missing_is_active} מסמכים ללא שדה is_active",
                "solution": "הרץ /admin/fix-is-active?action=migrate כדי להוסיף is_active לכל המסמכים",
            })
        
        try:
            if results["explain_test"].get("slow_query_direct", {}).get("winning_plan_stage") == "COLLSCAN":
                results["recommendations"].append({
                    "priority": "HIGH",
                    "issue": "נמצא COLLSCAN ב-explain (אין שימוש באינדקס)",
                    "solution": "ודא שהשאילתה משתמשת בפילטרים שמובילים את האינדקס (למשל user_id+is_active) ושקיים אינדקס מתאים",
                })
        except Exception:
            pass
        
        if missing_is_active == 0:
            results["recommendations"].append({
                "priority": "INFO",
                "status": "✅ כל המסמכים מכילים is_active!",
                "next_step": "עכשיו צריך לעדכן את הקוד להשתמש בפילטר ישיר במקום $or",
            })
        
        return jsonify(results)
        
    except Exception as e:
        logger.exception("diagnose_slow_queries_failed")
        return jsonify({"error": str(e), "status": "failed"}), 500


@app.route('/admin/fix-all-now')
@admin_required
def fix_all_now():
    """
    🚀 תיקון חד-פעמי מלא:
    1. תיקון כל המסמכים החסרים (is_active)
    2. מחיקת האינדקס ההפוך
    3. יצירת האינדקס הנכון
    """
    import json
    from bson import json_util
    
    results = {"steps": []}
    
    try:
        from pymongo import IndexModel, ASCENDING, DESCENDING
        
        db = get_db()
        
        # === שלב 1: תיקון המסמכים החסרים ===
        for coll_name in ['code_snippets', 'large_files']:
            collection = db[coll_name]
            missing_before = collection.count_documents({"is_active": {"$exists": False}})
            
            if missing_before > 0:
                result = collection.update_many(
                    {"is_active": {"$exists": False}},
                    {"$set": {"is_active": True}},
                )
                results["steps"].append({
                    "action": f"fix_missing_is_active_{coll_name}",
                    "status": "✅ success",
                    "documents_fixed": result.modified_count,
                })
            else:
                results["steps"].append({
                    "action": f"fix_missing_is_active_{coll_name}",
                    "status": "✅ already clean",
                    "documents_fixed": 0,
                })
        
        # === שלב 2: מחיקת אינדקסים ישנים/מתנגשים ===
        collection = db.code_snippets
        old_index_names = ["active_recent_idx", "active_recent_v2"]  # שמות ישנים למחיקה
        
        for old_index_name in old_index_names:
            try:
                collection.drop_index(old_index_name)
                results["steps"].append({
                    "action": "drop_old_index",
                    "index_name": old_index_name,
                    "status": "✅ dropped",
                })
            except Exception as e:
                err_str = str(e).lower()
                if "not found" in err_str or "doesn't exist" in err_str:
                    pass  # לא קיים, זה בסדר
                else:
                    results["steps"].append({
                        "action": "drop_old_index",
                        "index_name": old_index_name,
                        "status": f"❌ error: {str(e)}",
                    })
        
        # === שלב 3: יצירת האינדקס הנכון ===
        new_index_name = "active_recent_fixed"
        collection = db.code_snippets
        
        # מחיקת האינדקס הישן אם קיים (יכול להיות בסדר הלא נכון)
        try:
            collection.drop_index(new_index_name)
            results["steps"].append({
                "action": "drop_old_fixed_index",
                "index_name": new_index_name,
                "status": "✅ dropped old version",
            })
        except Exception:
            pass  # לא קיים, זה בסדר
        
        try:
            # ⚠️ חשוב: שימוש ב-create_index עם רשימת tuples (לא dict!) כדי לשמור על הסדר
            # is_active חייב להיות ראשון!
            collection.create_index(
                [("is_active", 1), ("created_at", -1)],
                name=new_index_name,
                background=True
            )
            results["steps"].append({
                "action": "create_correct_index",
                "index_name": new_index_name,
                "key_order": [("is_active", 1), ("created_at", -1)],
                "status": "✅ created with correct order",
            })
        except Exception as e:
            err_str = str(e)
            if "already exists" in err_str.lower() or "IndexOptionsConflict" in err_str:
                results["steps"].append({
                    "action": "create_correct_index",
                    "index_name": new_index_name,
                    "status": "✅ already exists",
                })
            else:
                results["steps"].append({
                    "action": "create_correct_index",
                    "index_name": new_index_name,
                    "status": f"❌ error: {str(e)}",
                })
        
        # === סיכום ===
        # בדיקה סופית - בודק את שתי הקולקציות
        missing_code_snippets = db.code_snippets.count_documents({"is_active": {"$exists": False}})
        missing_large_files = db.large_files.count_documents({"is_active": {"$exists": False}})
        total_missing_after = missing_code_snippets + missing_large_files
        
        indexes_after = list(db.code_snippets.list_indexes())
        
        # מציאת האינדקס החדש
        new_index_info = None
        for idx in indexes_after:
            if idx.get("name") == new_index_name:
                new_index_info = idx
                break
        
        results["final_status"] = {
            "missing_is_active_code_snippets": missing_code_snippets,
            "missing_is_active_large_files": missing_large_files,
            "total_missing_is_active": total_missing_after,
            "new_index_exists": new_index_info is not None,
            "new_index_key_order": dict(new_index_info.get("key", {})) if new_index_info else None,
            "success": total_missing_after == 0 and new_index_info is not None,
        }
        
        if results["final_status"]["success"]:
            results["message"] = "🎉 הכל תוקן! האינדקס בסדר הנכון והנתונים מלאים."
        else:
            results["message"] = "⚠️ חלק מהתיקונים לא הצליחו. בדוק את הפרטים."
        
        return jsonify(results)
        
    except Exception as e:
        logger.exception("fix_all_now_failed")
        return jsonify({"error": str(e), "status": "failed"}), 500


@app.route('/admin/resolve-naming-conflicts')
@admin_required
def resolve_naming_conflicts():
    """
    🛠️ תיקון אינדקסים לפי הדרישות החדשות:
    
    1. code_snippets: מחיקת אינדקס מתנגש ויצירת user_file_version_desc
       {file_name: 1, user_id: 1, version: -1}
    2. job_trigger_requests: מחיקת status_idx ויצירת אינדקס משולב
       {status: 1, created_at: -1}
    3. scheduler_jobs: יצירת אינדקס על next_run_time
       {next_run_time: 1}
    4. code_snippets: וידוא active_recent_fixed בסדר הנכון
       {is_active: 1, created_at: -1}
    """
    import json
    from bson import json_util
    
    results = {"steps": [], "collections_fixed": []}
    
    try:
        from pymongo import IndexModel, ASCENDING, DESCENDING
        
        db = get_db()
        
        # === 1. code_snippets: user_file_version_desc ===
        collection = db.code_snippets
        target_name = "user_file_version_desc"
        
        # שלב 1: מחיקה מפורשת של האינדקס הקיים (גם אם יש לו את אותו השם אבל סדר שונה)
        try:
            collection.drop_index(target_name)
            results["steps"].append({
                "action": "drop_existing_index",
                "collection": "code_snippets",
                "index_name": target_name,
                "status": "✅ dropped (was in wrong order: user_id, file_name, version)"
            })
        except Exception as e:
            err = str(e)
            if "not found" in err.lower() or "ns not found" in err.lower():
                results["steps"].append({
                    "action": "drop_existing_index",
                    "collection": "code_snippets",
                    "index_name": target_name,
                    "status": "ℹ️ index did not exist, proceeding to create"
                })
            else:
                results["steps"].append({
                    "action": "drop_existing_index",
                    "collection": "code_snippets",
                    "index_name": target_name,
                    "status": f"⚠️ drop error (may not exist): {err}"
                })
        
        # שלב 2: יצירת האינדקס בסדר הנכון - file_name ראשון!
        # הסדר הנכון שה-Manager מצפה לו: file_name, user_id, version
        try:
            collection.create_index(
                [("file_name", ASCENDING), ("user_id", ASCENDING), ("version", DESCENDING)],
                name=target_name,
                background=True
            )
            results["steps"].append({
                "action": "create_index",
                "collection": "code_snippets",
                "index_name": target_name,
                "key_order": {"file_name": 1, "user_id": 1, "version": -1},
                "expected_order": "file_name → user_id → version (CORRECT)",
                "status": "✅ created with correct order"
            })
            results["collections_fixed"].append("code_snippets:user_file_version_desc")
        except Exception as e:
            err = str(e)
            results["steps"].append({
                "action": "create_index",
                "collection": "code_snippets",
                "index_name": target_name,
                "status": f"❌ error: {err}"
            })
        
        # === 2. job_trigger_requests: מחיקת status_idx ויצירת אינדקס משולב ===
        try:
            jtr_collection = db.job_trigger_requests
            
            # מחיקת האינדקס הישן
            try:
                jtr_collection.drop_index("status_idx")
                results["steps"].append({
                    "action": "drop_index",
                    "collection": "job_trigger_requests",
                    "index_name": "status_idx",
                    "status": "✅ dropped"
                })
            except Exception as e:
                err = str(e).lower()
                if "not found" in err or "doesn't exist" in err:
                    results["steps"].append({
                        "action": "drop_index",
                        "collection": "job_trigger_requests",
                        "index_name": "status_idx",
                        "status": "⚠️ not found (already dropped?)"
                    })
                else:
                    results["steps"].append({
                        "action": "drop_index",
                        "collection": "job_trigger_requests",
                        "index_name": "status_idx",
                        "status": f"❌ error: {str(e)}"
                    })
            
            # יצירת האינדקס המשולב החדש
            new_jtr_index = "status_created_idx"
            try:
                jtr_collection.create_index(
                    [("status", ASCENDING), ("created_at", DESCENDING)],
                    name=new_jtr_index,
                    background=True
                )
                results["steps"].append({
                    "action": "create_index",
                    "collection": "job_trigger_requests",
                    "index_name": new_jtr_index,
                    "key_order": {"status": 1, "created_at": -1},
                    "status": "✅ created"
                })
                results["collections_fixed"].append("job_trigger_requests:status_created_idx")
            except Exception as e:
                err = str(e)
                if "already exists" in err.lower() or "IndexOptionsConflict" in err:
                    results["steps"].append({
                        "action": "create_index",
                        "collection": "job_trigger_requests",
                        "index_name": new_jtr_index,
                        "status": "✅ already exists"
                    })
                else:
                    results["steps"].append({
                        "action": "create_index",
                        "collection": "job_trigger_requests",
                        "index_name": new_jtr_index,
                        "status": f"❌ error: {err}"
                    })
        except Exception as e:
            results["steps"].append({
                "action": "job_trigger_requests_setup",
                "status": f"❌ collection error: {str(e)}"
            })
        
        # === 3. scheduler_jobs: אינדקס על next_run_time ===
        try:
            sched_collection = db.scheduler_jobs
            sched_index_name = "next_run_time_idx"
            
            try:
                sched_collection.create_index(
                    [("next_run_time", ASCENDING)],
                    name=sched_index_name,
                    background=True
                )
                results["steps"].append({
                    "action": "create_index",
                    "collection": "scheduler_jobs",
                    "index_name": sched_index_name,
                    "key_order": {"next_run_time": 1},
                    "status": "✅ created"
                })
                results["collections_fixed"].append("scheduler_jobs:next_run_time_idx")
            except Exception as e:
                err = str(e)
                if "already exists" in err.lower() or "IndexOptionsConflict" in err:
                    results["steps"].append({
                        "action": "create_index",
                        "collection": "scheduler_jobs",
                        "index_name": sched_index_name,
                        "status": "✅ already exists"
                    })
                else:
                    results["steps"].append({
                        "action": "create_index",
                        "collection": "scheduler_jobs",
                        "index_name": sched_index_name,
                        "status": f"❌ error: {err}"
                    })
        except Exception as e:
            results["steps"].append({
                "action": "scheduler_jobs_setup",
                "status": f"❌ collection error: {str(e)}"
            })
        
        # === 4. code_snippets: וידוא active_recent_fixed ===
        collection = db.code_snippets
        active_idx_name = "active_recent_fixed"
        
        # מחיקה אם קיים (כדי ליצור מחדש בסדר הנכון)
        try:
            collection.drop_index(active_idx_name)
            results["steps"].append({
                "action": "drop_for_recreate",
                "collection": "code_snippets",
                "index_name": active_idx_name,
                "status": "✅ dropped for recreation"
            })
        except Exception:
            pass  # לא קיים, זה בסדר
        
        try:
            # is_active חייב להיות ראשון!
            collection.create_index(
                [("is_active", ASCENDING), ("created_at", DESCENDING)],
                name=active_idx_name,
                background=True
            )
            results["steps"].append({
                "action": "create_index",
                "collection": "code_snippets",
                "index_name": active_idx_name,
                "key_order": {"is_active": 1, "created_at": -1},
                "status": "✅ created with correct order"
            })
            results["collections_fixed"].append("code_snippets:active_recent_fixed")
        except Exception as e:
            err = str(e)
            results["steps"].append({
                "action": "create_index",
                "collection": "code_snippets",
                "index_name": active_idx_name,
                "status": f"❌ error: {err}"
            })
        
        # === סיכום: רשימת אינדקסים עדכנית ===
        results["current_indexes"] = {}
        
        for coll_name in ["code_snippets", "job_trigger_requests", "scheduler_jobs"]:
            try:
                coll = db[coll_name]
                indexes = list(coll.list_indexes())
                results["current_indexes"][coll_name] = json.loads(json_util.dumps(indexes))
            except Exception as e:
                results["current_indexes"][coll_name] = {"error": str(e)}
        
        results["message"] = f"✅ תיקון הסתיים. {len(results['collections_fixed'])} אינדקסים נוצרו/עודכנו."
        results["success"] = len([s for s in results["steps"] if "✅" in s.get("status", "")]) > 0
        
        return jsonify(results)
        
    except Exception as e:
        logger.exception("resolve_naming_conflicts_failed")
        return jsonify({"error": str(e), "status": "failed"}), 500


@app.route('/admin/check-op')
@admin_required
def check_mongo_ops():
    """
    🔍 בדיקת פעולות MongoDB שרצות כרגע (כמו בניית אינדקסים).
    
    מחזיר מידע על:
    - פעולות בניית אינדקסים (Index Builds)
    - זמן ריצה של כל פעולה
    
    📝 הערה: גרסה תואמת ל-Atlas Shared Tier (ללא $all).
    """
    try:
        db = get_db()
        
        # פקודה בסיסית שעובדת ב-Atlas Shared Tier
        ops = db.command({"currentOp": 1, "active": True})
        
        in_progress = []
        for op in ops.get('inprog', []):
            # טיפול בטוח ב-command למניעת TypeError/AttributeError
            # (command יכול להיות None, לא רק missing)
            command = op.get('command') or {}
            msg = op.get('msg', '')
            
            # זיהוי בניית אינדקסים או פקודות רלוונטיות
            is_index = "createIndexes" in command or "Index Build" in msg
            
            if is_index or msg:
                in_progress.append({
                    "msg": msg or "Processing...",
                    "collection": command.get("createIndexes") or "N/A",
                    "progress": op.get('progress', {}),
                    "secs_running": op.get('secs_running'),
                    "opid": op.get('opid')
                })
        
        return jsonify({
            "status": "success",
            "active_index_builds": in_progress,
            "raw_ops_count": len(ops.get('inprog', []))
        })
    except Exception as e:
        logger.exception("check_mongo_ops_failed")
        return jsonify({
            "status": "error", 
            "message": f"Atlas/Auth Error: {str(e)}"
        }), 500


# ===== Global Content Search API =====
def _search_limiter_decorator(rule: str):
    """Wrap limiter.limit if available; return no-op otherwise."""
    if limiter is None:
        def _wrap(fn):
            return fn
        return _wrap
    try:
        return limiter.limit(rule)
    except Exception:
        def _wrap(fn):
            return fn
        return _wrap

def _limiter_exempt():
    """Return limiter.exempt if available; else identity decorator.

    מאפשר להחריג endpoints כמו /metrics ו-/health(z) ממגבלות הקצב.
    """
    if limiter is None:
        def _wrap(fn):
            return fn
        return _wrap
    try:
        return limiter.exempt
    except Exception:
        def _wrap(fn):
            return fn
        return _wrap

@app.errorhandler(429)
def _ratelimit_handler(e):
    try:
        # Metrics + structured log (best-effort, never break response)
        try:
            from metrics import rate_limit_blocked
        except Exception:
            rate_limit_blocked = None
        try:
            emit_event(
                "rate_limit_blocked",
                severity="warning",
                path=str(getattr(request, 'path', '')),
                remote=str(getattr(request, 'remote_addr', '')),
            )
        except Exception:
            pass
        try:
            if rate_limit_blocked is not None:
                # scope: נתיב, limit: לא ידוע ברמת handler – נסמן "route"
                scope = str(getattr(request, 'path', '') or 'route')
                rate_limit_blocked.labels(source="webapp", scope=scope, limit="route").inc()
        except Exception:
            pass
        payload = {
            "error": "rate_limit_exceeded",
            "message": "יותר מדי בקשות. אנא נסה שוב מאוחר יותר.",
            "retry_after": getattr(e, 'description', None),
        }
        return jsonify(payload), 429
    except Exception:
        return jsonify({"error": "rate_limit_exceeded"}), 429


def _safe_retry(*dargs, **dkwargs):
    """Wrap tenacity.retry if available, else identity decorator."""
    if retry is None or stop_after_attempt is None or wait_exponential is None:
        def _wrap(fn):
            return fn
        return _wrap
    return retry(*dargs, **dkwargs)


def _get_search_index_count() -> int:
    try:
        if search_engine and hasattr(search_engine, 'indexes'):
            return len(getattr(search_engine, 'indexes'))
    except Exception:
        pass
    return 0


# In-memory cache for search responses (bounded by TTL externally via redis cache_manager in future)
_memory_search_cache: dict[str, dict[str, dict]] = {}

def _cache_get(uid: int, key: str):
    try:
        bucket = _memory_search_cache.get(str(uid))
        if isinstance(bucket, dict):
            entry = bucket.get(key)
            if isinstance(entry, dict):
                ts = float(entry.get('ts') or 0)
                # TTL: 5 minutes
                if (time.time() - ts) > 300:
                    try:
                        del bucket[key]
                    except Exception:
                        pass
                    return None
                return entry.get('results')
    except Exception:
        return None
    return None


def _cache_set(uid: int, key: str, value: dict):
    try:
        bucket = _memory_search_cache.setdefault(str(uid), {})
        if isinstance(bucket, dict):
            bucket[key] = {'results': value, 'ts': time.time()}
    except Exception:
        pass


@_safe_retry(
    stop=stop_after_attempt(3) if stop_after_attempt else None,
    wait=wait_exponential(multiplier=1, min=1, max=8) if wait_exponential else None,
)
@app.route("/api/search/semantic", methods=["POST"])
@login_required
@_search_limiter_decorator("30 per minute")
async def api_semantic_search():
    """
    Semantic search for code snippets.
    """
    if semantic_search is None:
        return jsonify({"error": "Semantic search is unavailable"}), 503

    try:
        data = request.get_json() or {}
        query = (data.get("query") or "").strip()

        if not query:
            return jsonify({"error": "Query is required"}), 400

        if len(query) > 500:
            return jsonify({"error": "Query too long (max 500 chars)"}), 400

        try:
            limit = min(int(data.get("limit", 20)), 50)
        except Exception:
            limit = 20

        language = data.get("language")
        if isinstance(language, list):
            language = language[0] if language else None

        # העמוד שמוצג: הדפדפן מבקש את כל התוצאות מההתחלה ועד סוף העמוד, וחותך אצלו (``performGlobalSearch``).
        # השרת בונה קטע רק לתוצאות של העמוד הזה. ``page``/``per_page`` מגיעים בגוף הבקשה, ולכן נבדקים כמספר שלם
        # חיובי; בלעדיהם — כל מה שחוזר הוא עמוד אחד.
        def _positive_int(value, default):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                return default
            return value

        per_page = _positive_int(data.get("per_page"), max(1, limit))
        page = _positive_int(data.get("page"), 1)
        # ``limit`` הוא כמה תוצאות חוזרות מההתחלה, ו-``page``/``per_page`` — איזה חלק מהן מוצג. העמוד חייב להיות
        # בתוך מה שחוזר, אחרת אין לו תוצאות ואין לו קטעים: לכן ``limit`` הוא לפחות עד סוף העמוד, באותה תקרה.
        limit = min(50, max(limit, page * per_page))

        user_id = get_current_user_id()
        if not user_id:
            return jsonify({"error": "נדרש להתחבר"}), 401

        results = await semantic_search(
            user_id=user_id,
            query=query,
            limit=limit,
            language_filter=language,
        )
        page_start = (page - 1) * per_page
        page_results = results[page_start:page_start + per_page]

        # התוכן של הקבצים בעמוד, בשאילתה אחת, ורק של המשתמש. נתח של "חיפוש חכם" אינו מחזיק את הקובץ, והקטע בנוי
        # מיחידות שלמות של הקובץ. תוצאה של הגיבוי ל"מטושטש" כבר מחזיקה את התוכן, ואינה נקראת שוב.
        # **כשהמסד לא עונה — התוצאות בלי קטע, ולא 500.** התוצאות כבר בידינו, והקטע הוא תוספת עליהן: ``get_db``
        # שמחזיר ``None`` (חלון הצינון שלו) או ``PyMongoError`` משאירים את ``contents`` ריק, ונרשמים. באג — חריגה
        # שאינה של המסד — עולה, כמו קודם.
        wanted = []
        for r in page_results:
            if not r.content and r.snippet_id and ObjectId.is_valid(r.snippet_id):
                wanted.append(ObjectId(r.snippet_id))
        contents = {}
        if wanted:
            # ``get_db`` בתוך ה-``try``: חיבור ראשון שנכשל זורק את החריגה של pymongo (``server_info``), ורק בחלון
            # הצינון שאחריו הוא מחזיר ``None``.
            try:
                db_ref = get_db()
                if db_ref is None:
                    logger.warning("semantic search: database unavailable; results are sent without excerpts")
                else:
                    for doc in db_ref.code_snippets.find(
                        {"_id": {"$in": wanted}, "user_id": user_id},
                        {"code": 1, "programming_language": 1},
                    ):
                        contents[str(doc["_id"])] = doc
            except PyMongoError:
                logger.exception("semantic search: reading the page contents failed; results are sent "
                                 "without excerpts")
                contents = {}
        page_excerpts, _budget = _page_excerpts(page_results, contents)
        excerpt_of = {id(r): excerpt for r, excerpt in zip(page_results, page_excerpts)}

        def _result_file_id(result_obj):
            snippet_id = getattr(result_obj, "snippet_id", None)
            if snippet_id:
                return str(snippet_id)
            # Fallback: try to find the file by name in the database
            file_name = getattr(result_obj, 'file_name', '')
            if file_name:
                try:
                    db_ref = get_db()
                    doc = db_ref.code_snippets.find_one(
                        {"user_id": user_id, "file_name": file_name, "is_active": True},
                        sort=[("version", -1)],
                    )
                    if doc and doc.get('_id'):
                        return str(doc['_id'])
                except Exception:
                    pass
            return ""

        return jsonify(
            {
                "results": [
                    {
                        "file_id": _result_file_id(r),
                        "file_name": r.file_name,
                        "language": r.programming_language,
                        "tags": r.tags,
                        "score": round(r.relevance_score, 4),
                        # רק לתוצאות של העמוד שמוצג (``page``, ``per_page``); לשאר — ``None``.
                        "excerpt": excerpt_of.get(id(r)),
                        "matches": r.matches,
                        "updated_at": safe_iso(
                            getattr(r, "updated_at", datetime.now(timezone.utc))
                        ),
                    }
                    for r in results
                ],
                "total": len(results),
                "query": query,
                "search_type": "semantic",
            }
        )
    except Exception as exc:
        logger.error("Semantic search error: %s", exc)
        return jsonify({"error": "Search failed"}), 500


#: הגרסה של מה שתשובת ``/api/search/global`` אומרת, כחלק ממפתח הקאש שלה. מעלים אותה בכל שינוי במה שחיפוש
#: מחזיר על אותה בקשה, כדי שתשובה שנשמרה לפני השינוי לא תוגש אחריו — עד שהיא פגה (``search_results`` ב-
#: ``DynamicTTL.BASE_TTL``). 2 — דצמבר 2026: בלי הגיבוי במונגו, ו"טקסט" לפי מילה שלמה. 3 — דצמבר 2026: הקטע של
#: כרטיס הוא ``excerpt`` (``services/search_excerpt.py``) במקום ``snippet`` ו-``highlights``.
_SEARCH_RESPONSE_CACHE_VERSION = 3


def _page_excerpts(results, contents=None) -> tuple:
    """הקטע של כל כרטיס בעמוד, לפי הסדר (``Excerpt.to_json``), בתקציב אחד לכל התשובה (``ExcerptBudget``).

    ``contents`` — התוכן לפי ``snippet_id``, לתוצאה שהמנוע לא מחזיק את התוכן שלה ("חיפוש חכם"). תוצאה בלי
    תוכן מקבלת ``None``, והכרטיס שלה מוצג בלי קטע. מחזיר גם את התקציב, בשביל האירוע של התשובה.

    ``ExcerptBudget`` ו-``locate_match`` מיובאים באותו ``try`` של ``search_engine`` ו-``semantic_search``, ולכן הם
    ``None`` רק כששניהם ``None`` — ושני הקוראים עונים "לא זמין" לפני שהם מגיעים לכאן.
    """
    budget = ExcerptBudget()
    out = []
    for r in results:
        content = r.content
        language = r.programming_language
        if not content and contents is not None:
            doc = contents.get(r.snippet_id or "")
            if doc is not None:
                content = doc.get("code") if isinstance(doc.get("code"), str) else ""
                language = doc.get("programming_language") or language
        if not content:
            out.append(None)
            continue
        spot, mark = locate_match(content, r.match)
        excerpt = budget.build(content, markdown=_is_markdown_file(language, r.file_name), spot=spot, mark=mark)
        out.append(excerpt.to_json())
    return out, budget


@app.route('/api/search/global', methods=['POST'])
@login_required
@_search_limiter_decorator("30 per minute")
@traced("search.global")
def api_search_global():
    """חיפוש גלובלי בתוכן כל הקבצים של המשתמש."""
    start_time = time.time()
    user_id = session['user_id']
    try:
        setattr(g, "_otel_cache_hit", False)
    except Exception:
        pass
    try:
        # Soft-warning ב-80% מניצול ההגבלה (למיטב היכולת; תלוי במימוש limiter)
        try:
            if limiter is not None and hasattr(limiter, 'current_limit'):
                # Flask-Limiter 3.x אינו מספק API יציב לשאילת ניצול; נסתפק באירוע/מטריקה בזמן תגובה 429.
                pass
            else:
                # אין מידע על ניצול ברמת Flask; נשאיר לשכבת הבוט.
                pass
        except Exception:
            pass
        # בקשות חיפוש מזוהות ע"י request_id לתחקור קל יותר
        try:
            request_id = generate_request_id()
            bind_request_id(request_id)
        except Exception:
            request_id = ""

        payload = request.get_json(silent=True) or {}
        query = (payload.get('query') or '').strip()
        if not query:
            try:
                search_counter.labels(search_type='invalid', status='error').inc()
            except Exception:
                pass
            return jsonify({'error': 'נא להזין טקסט לחיפוש'}), 400
        if len(query) > 500:
            try:
                search_counter.labels(search_type='invalid', status='error').inc()
            except Exception:
                pass
            return jsonify({'error': 'השאילתה ארוכה מדי (מקסימום 500 תווים)'}), 400

        search_type_str = (payload.get('search_type') or 'content').strip().lower()
        # בלי המנוע אין חיפוש. עד דצמבר 2026 ענה כאן ``$text`` של מונגו במקומו — חיפוש אחר, שמפרק
        # את השאילתה למילים — בלי שהמשתמש ידע. למה המנוע לא נטען: הלוג של הייבוא בראש הקובץ.
        if not search_engine:
            try:
                search_counter.labels(search_type=search_type_str, status='unavailable').inc()
            except Exception:
                pass
            return jsonify({'error': 'החיפוש לא זמין כרגע בשרת.'}), 503
        st_map = {
            'content': SearchType.CONTENT,
            'regex': SearchType.REGEX,
            'fuzzy': SearchType.FUZZY,
            'function': SearchType.FUNCTION,
            'text': SearchType.TEXT,
        }
        search_type = st_map.get(search_type_str, SearchType.CONTENT)

        def _type_unavailable():
            # למשל "טקסט" כשהאינדקס בזיכרון כבוי (``SEARCH_MEMORY_INDEX_ENABLED``). זו הגדרה של השרת,
            # ולא כשל, ולכן אין כאן ``search_error``.
            try:
                search_counter.labels(search_type=search_type_str, status='unavailable').inc()
            except Exception:
                pass
            return jsonify({'error': 'סוג החיפוש הזה לא זמין בשרת הזה.'}), 503

        # לפני הקאש: תשובה שנשמרה כשהסוג היה זמין לא מוגשת אחרי שהוא כבר לא זמין.
        if search_engine.unavailable_reason(search_type) is not None:
            return _type_unavailable()

        # Filters
        filter_data = payload.get('filters') or {}
        try:
            filters = SearchFilter(
                languages=list(filter_data.get('languages') or []),
                tags=list(filter_data.get('tags') or []),
                date_from=filter_data.get('date_from'),
                date_to=filter_data.get('date_to'),
                min_size=filter_data.get('min_size'),
                max_size=filter_data.get('max_size'),
                has_functions=filter_data.get('has_functions'),
                has_classes=filter_data.get('has_classes'),
                file_pattern=filter_data.get('file_pattern'),
            )
        except Exception:
            filters = None

        # Regex validation if relevant
        if search_type_str == 'regex':
            # סינון בסיסי למניעת ReDoS על דפוסים מסוכנים
            def _is_regex_safe(p: str) -> bool:
                try:
                    # אורך מרבי
                    if len(p) > 200:
                        return False
                    # מניעת כוכב כפול על תחומים רחבים (.*.*)
                    if re.search(r"\.(\*)[^\n]*\.(\*)", p):
                        return False
                    # מניעת כמתים מקוננים (דפוסים ידועים לקטסטרופה)
                    if re.search(r"\([^)]{0,64}[+*]{1,2}\)\s*[+*]{1,2}", p):
                        return False
                    # כמתים מספריים גדולים
                    for m in re.finditer(r"\{\s*(\d{2,})\s*(?:,\s*(\d+)\s*)?\}", p):
                        lo = int(m.group(1) or 0)
                        hi = int(m.group(2)) if m.group(2) else lo
                        if lo > 100 or hi > 200:
                            return False
                    # קומפילציה בסיסית בלבד
                    re.compile(p)
                    return True
                except Exception:
                    return False
            if not _is_regex_safe(query):
                try:
                    search_counter.labels(search_type='regex', status='invalid_pattern').inc()
                except Exception:
                    pass
                return jsonify({'error': 'ביטוי רגולרי לא מאושר'}), 400

        # Sorting
        sort_str = (payload.get('sort') or 'relevance').strip().lower()
        so_map = {
            'relevance': SortOrder.RELEVANCE,
            'date_desc': SortOrder.DATE_DESC,
            'date_asc': SortOrder.DATE_ASC,
            'name_asc': SortOrder.NAME_ASC,
            'name_desc': SortOrder.NAME_DESC,
            'size_desc': SortOrder.SIZE_DESC,
            'size_asc': SortOrder.SIZE_ASC,
        }
        sort_order = so_map.get(sort_str, SortOrder.RELEVANCE)

        # Pagination
        try:
            page = max(1, int(payload.get('page') or 1))
        except Exception:
            page = 1
        try:
            # 10 ולא 20: תואם ל-``DEFAULT_RESULTS_PER_PAGE`` ב-
            # ``webapp/static/js/global_search.js`` ול-``selected`` שב-
            # ``files.html``. הלקוח תמיד שולח ``limit``, ולכן זו נפילה-לאחור
            # בלבד — אבל ברירת מחדל שאינה תואמת הייתה מחזירה 20 למי שקורא
            # ל-API ישירות בזמן שהמסך מבטיח 10.
            limit = min(100, max(1, int(payload.get('limit') or 10)))
        except Exception:
            limit = 10

        # Redis-backed dynamic cache key
        should_cache = getattr(cache, 'is_enabled', False)
        cache_key = None
        if should_cache:
            try:
                cache_payload = json.dumps({'v': _SEARCH_RESPONSE_CACHE_VERSION, 'q': query, 't': search_type_str, 'f': filter_data, 's': sort_str, 'p': page, 'l': limit}, sort_keys=True, ensure_ascii=False).encode('utf-8')
                key_hash = hashlib.sha256(cache_payload).hexdigest()[:24]
                cache_key = f"api:search:{user_id}:{key_hash}"
                cached = cache.get(cache_key)
                if isinstance(cached, dict) and cached:
                    try:
                        search_cache_hits.inc()
                        search_counter.labels(search_type=search_type_str, status='cache_hit').inc()
                    except Exception:
                        pass
                    try:
                        setattr(g, "_otel_cache_hit", True)
                    except Exception:
                        pass
                    return jsonify(dict(cached, cached=True))
            except Exception:
                cache_key = None

        try:
            search_cache_misses.inc()
        except Exception:
            pass

        # Execute search
        total_limit = min(1000, limit * page)
        # רשימה ריקה כאן היא "לא נמצאו תוצאות", ותו לא: כשל במנוע זורק (``raise_on_error``) ונגמר
        # בהודעת שגיאה ב-``except`` שבסוף. עד דצמבר 2026 רשימה ריקה — מכל סיבה — עברה לחיפוש
        # ``$text`` של מונגו, שמפרק את השאילתה למילים, וכך "תוכן" שלא מצא את המחרוזת הציג קבצים עם
        # חלק מהמילים בלי לומר את זה.
        try:
            results = search_engine.search(
                user_id,
                query,
                search_type=search_type,
                filters=filters,
                sort_order=sort_order,
                limit=total_limit,
                raise_on_error=True,
            )
        except SearchUnavailableError:
            # ``unavailable_reason`` כבר נבדק לפני הקאש, וזה אותו כלל (``search`` שואל אותו). נשאר כאן
            # כי זה החוזה של ``search``, ולא כי צפוי להגיע לכאן.
            return _type_unavailable()

        # לוג אינפורמטיבי על החיפוש שבוצע (ללא הדלפת תוכן השאילתה)
        try:
            emit_event(
                "search_request",
                severity="info",
                request_id=request_id,
                user_id=int(user_id),
                query_length=int(len(query)),
                search_type=str(search_type_str),
                sort=str(sort_str),
                page=int(page),
                limit=int(limit),
                total_limit=int(total_limit),
            )
        except Exception:
            pass

        # Metrics
        try:
            search_results_count.observe(len(results) if isinstance(results, list) else 0)
            active_indexes_gauge.set(_get_search_index_count())
        except Exception:
            pass

        # Slice for page
        start_idx = (page - 1) * limit
        end_idx = start_idx + limit
        page_results = results[start_idx:end_idx] if isinstance(results, list) else []
        # הקטע של כל כרטיס — רק לתוצאות של העמוד, אחרי המיון והחיתוך.
        page_excerpts, excerpt_budget = _page_excerpts(page_results)

        # Build response
        def _safe_getattr(obj, name, default=None):
            try:
                return getattr(obj, name, default)
            except Exception:
                return default

        # Resolve DB ids for links + מטא-דאטה (best-effort; don't fail search if DB unavailable)
        try:
            db = get_db()
        except Exception:
            db = None
        # Log politely when DB is unavailable, but continue gracefully
        try:
            if db is None:
                emit_event(
                    "search_db_unavailable",
                    severity="warning",
                    request_id=request_id if 'request_id' in locals() else "",
                    user_id=int(user_id),
                )
        except Exception:
            pass

        def _resolve_doc_meta(fn: str) -> Dict[str, Any]:
            """החזרת {_id, file_size, lines_count} עבור הקובץ (גרסה אחרונה פעילה)."""
            if db is None:
                return {}
            try:
                return dict(db.code_snippets.find_one(
                    {
                        'user_id': user_id,
                        'file_name': fn,
                        'is_active': {'$ne': False},
                    },
                    {
                        '_id': 1,
                        'file_size': 1,
                        'lines_count': 1,
                    },
                    sort=[('version', DESCENDING), ('updated_at', DESCENDING), ('_id', DESCENDING)],
                ) or {})
            except Exception:
                return {}

        resp = {
            'success': True,
            'query': query,
            'total_results': len(results) if isinstance(results, list) else 0,
            'page': page,
            'per_page': limit,
            'search_time': round(time.time() - start_time, 3),
            'cached': False,
            # "תוכן" לא מצא את המחרוזת, ו"טקסט" על אותה שאילתה יחפש משהו אחר — כל מילה בנפרד.
            # הדפדפן מציע אז לחפש כך (``displayResults`` ב-``global_search.js``). רק כשהסוג שנשלח
            # הוא באמת "תוכן": גם "חיפוש חכם" מגיע לכאן כ"תוכן", כשהבקשה שלו נכשלת בדפדפן.
            'words_search_suggested': bool(
                search_type_str == 'content'
                and not results
                and search_engine.words_search_differs(query)
            ),
            'results': [
                {
                    'file_id': (lambda fn: (lambda doc: (str(doc.get('_id')) if isinstance(doc, dict) and doc.get('_id') else hashlib.sha256(f"{user_id}:{fn}".encode('utf-8')).hexdigest()))(
                        _resolve_doc_meta(fn)
                    ))(_safe_getattr(r, 'file_name', '')),
                    'file_name': _safe_getattr(r, 'file_name', ''),
                    'language': _safe_getattr(r, 'programming_language', ''),
                    'tags': _safe_getattr(r, 'tags', []) or [],
                    'score': round(float(_safe_getattr(r, 'relevance_score', 0.0) or 0.0), 2),
                    'excerpt': excerpt,
                    'matches': (_safe_getattr(r, 'matches', []) or [])[:5],
                    'updated_at': safe_iso((_safe_getattr(r, 'updated_at', datetime.now(timezone.utc)) or datetime.now(timezone.utc)), field='updated_at'),
                    # עקביות: לא מחזירים `code` או `content`. מחזירים מטא בלבד.
                    # נעדיף שדות שמגיעים מה-result (במנוע/ב-fallback) ואם חסר – ניקח מה-DB.
                    'file_size': int(_safe_getattr(r, 'file_size', 0) or 0),
                    'lines_count': int(_safe_getattr(r, 'lines_count', 0) or 0),
                    # תאימות לאחור: `size` נשאר, אבל עכשיו הוא size-bytes ולא אורך תוכן שנשלף.
                    'size': int(_safe_getattr(r, 'file_size', 0) or 0),
                }
                for r, excerpt in zip(page_results, page_excerpts)
            ],
        }

        # Cache set (redis dynamic if available; else skip)
        try:
            if cache_key:
                cache.set_dynamic(
                    cache_key,
                    resp,
                    "search_results",
                    {
                        "user_id": user_id,
                        "user_tier": session.get("user_tier", "regular"),
                        "access_frequency": "high" if len(query) <= 16 else "low",
                        "endpoint": "api_search_global",
                    },
                )
        except Exception:
            pass
        try:
            search_counter.labels(search_type=search_type_str, status='success').inc()
        except Exception:
            pass

        # לוג סיכום
        try:
            emit_event(
                "search_response",
                severity="info",
                request_id=request_id,
                user_id=int(user_id),
                results_count=int(resp.get('total_results', 0)),
                page_results=int(len(resp.get('results') or [])),
                duration_ms=int(round((time.time() - start_time) * 1000)),
                cache_hit=False,
                # כמה מהזמן הלך לקטעים המרונדרים, והאם התקציב שלהם נגמר (``EXCERPT_PARSE_BUDGET_SECONDS``).
                excerpt_ms=int(round(excerpt_budget.spent * 1000)),
                excerpt_budget_exhausted=bool(excerpt_budget.spent >= excerpt_budget.seconds),
            )
        except Exception:
            pass
        return jsonify(resp)

    except Exception as e:
        # לוג שגיאה מובנה עבור תחקור
        try:
            emit_event(
                "search_error",
                severity="error",
                request_id=request_id if 'request_id' in locals() else "",
                user_id=int(user_id),
                error=str(e),
            )
        except Exception:
            pass
        try:
            search_counter.labels(search_type='unknown', status='error').inc()
        except Exception:
            pass
        try:
            if _SENTRY_AVAILABLE:
                sentry_sdk.capture_exception(e)
        except Exception:
            pass
        # אל נחשוף פרטי חריגה חוצה
        return jsonify({'error': 'אירעה שגיאה בחיפוש'}), 500
    finally:
        try:
            search_duration.observe(time.time() - start_time)
        except Exception:
            pass


@app.route('/api/search/suggestions', methods=['GET'])
@login_required
@traced("search.suggestions")
def api_search_suggestions():
    """הצעות השלמה אוטומטיות לחיפוש על בסיס אינדקס המנוע."""
    try:
        q = (request.args.get('q') or '').strip()
        if len(q) < 2 or not search_engine:
            return jsonify({'suggestions': []})

        # Try dynamic cache (fast path)
        uid = session['user_id']
        key = None
        try:
            if getattr(cache, 'is_enabled', False):
                payload = json.dumps({'q': q}, sort_keys=True, ensure_ascii=False)
                h = hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]
                key = f"api:search_suggest:{uid}:{h}"
                cached = cache.get(key)
                if isinstance(cached, dict) and 'suggestions' in cached:
                    return jsonify(cached)
        except Exception:
            key = None

        suggestions = search_engine.suggest_completions(uid, q, limit=10)
        resp = {'suggestions': suggestions}
        try:
            if key:
                cache.set_dynamic(key, resp, 'search_results', {'user_id': uid, 'endpoint': 'api_search_suggestions'})
        except Exception:
            pass
        return jsonify(resp)
    except Exception:
        return jsonify({'suggestions': []})


@app.route('/metrics')
@_limiter_exempt()
def metrics_endpoint():
    """Prometheus metrics endpoint (unified across services)."""
    try:
        from metrics import metrics_endpoint_bytes, metrics_content_type
    except Exception:
        def metrics_endpoint_bytes():
            return b"metrics disabled"
        def metrics_content_type():
            return "text/plain; charset=utf-8"
    try:
        # Update local gauges that depend on app state (best-effort)
        try:
            if 'active_indexes_gauge' in globals():
                active_indexes_gauge.set(_get_search_index_count())
        except Exception:
            pass
        payload = metrics_endpoint_bytes()
        return Response(payload, mimetype=metrics_content_type())
    except Exception:
        return Response("metrics unavailable", mimetype='text/plain', status=503)


@app.route('/healthz')
@_limiter_exempt()
def healthz():
    """בדיקת עומק מהירה (תחת 300ms) עבור Load Balancer וניטור חיצוני."""
    start = _time.perf_counter()
    payload: Dict[str, Any] = {
        "status": "ok",
        "mongo": "unknown",
        "indexes": 0,
        "latency_ms": 0.0,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "static_version": _STATIC_VERSION,
        "static_version_source": _STATIC_VERSION_SOURCE,
    }
    errors: List[str] = []
    latency_breakdown: Dict[str, float] = {}
    avg_rt_ms = 0.0
    mongo_latency_ms: float | None = None

    # זמן תגובה ממוצע של שכבת ה-Web (EWMA) – מסייע לזהות רגרסיה כללית
    try:
        avg_rt_ms = max(0.0, float(get_avg_response_time_seconds()) * 1000.0)
        if avg_rt_ms > 0.0:
            latency_breakdown["app_avg"] = round(avg_rt_ms, 2)
    except Exception:
        pass

    db_ref = db if db is not None else None
    if not MONGODB_URL:
        payload["status"] = "error"
        payload["mongo"] = "missing"
        errors.append("mongo_url_missing")
    else:
        if db_ref is None:
            try:
                db_ref = get_db()
            except Exception:
                db_ref = None
                payload["mongo"] = "error"
                errors.append("mongo_init_failed")
        if db_ref is not None:
            # פינג קצר למסד הנתונים
            try:
                ping_start = _time.perf_counter()
                db_ref.command('ping')
                mongo_latency_ms = max(0.0, float(_time.perf_counter() - ping_start) * 1000.0)
                latency_breakdown["mongo_ping"] = round(mongo_latency_ms, 2)
                payload["mongo"] = "connected"
            except Exception:
                payload["mongo"] = "error"
                errors.append("mongo_ping_failed")
            # ספירת אינדקסים קריטיים (עם cache קצר כדי לשמור על SLA של 300ms)
            try:
                indexes_count, indexes_duration = _sample_critical_index_count(db_ref)
                payload["indexes"] = int(indexes_count)
                if indexes_duration > 0.0:
                    latency_breakdown["indexes_scan"] = round(indexes_duration * 1000.0, 2)
            except Exception:
                payload["indexes"] = 0
                errors.append("index_sample_failed")

    payload["latency_ms"] = round(max(0.0, float((_time.perf_counter() - start) * 1000.0)), 2)
    if latency_breakdown:
        payload["latency_breakdown_ms"] = latency_breakdown
    if errors:
        payload["errors"] = errors
        if payload["status"] == "ok":
            payload["status"] = "error"
    status_code = 200 if payload["status"] == "ok" else 503
    try:
        ping_value = mongo_latency_ms if payload.get("mongo") == "connected" else None
        update_health_gauges(
            mongo_connected=payload.get("mongo") == "connected",
            ping_ms=ping_value,
            indexes_total=payload.get("indexes"),
            latency_ewma_ms=avg_rt_ms,
        )
    except Exception:
        pass
    return jsonify(payload), status_code


@app.route('/api/search/health')
def api_search_health():
    """בדיקת תקינות פשוטה של מנוע החיפוש (ללא גישה לנתוני משתמש)."""
    try:
        _ = _get_search_index_count()
        return jsonify({'status': 'ok', 'indexes': _}), 200
    except Exception:
        return jsonify({'status': 'error'}), 503


def format_file_size(size_bytes: float | int) -> str:
    """מעצב גודל קובץ לתצוגה ידידותית.

    הכלל עצמו יושב ב-``webapp/size_format.py`` — מקור אמת אחד, כדי שכרטיס קובץ
    ופריט באוסף לא יציגו את אותו גודל בשתי צורות. השם נשאר כאן כי הוא נקרא
    מעשרות מקומות בקובץ הזה ומהתבניות.
    """
    return _format_file_size_shared(size_bytes)

def _is_markdown_file(language: str | None, file_name: str | None) -> bool:
    """בודק אם קובץ הוא Markdown לפי שפה או סיומת שם קובץ.

    הכלל עצמו יושב ב-``services/markdown_files.py`` — מקור אמת אחד, כי שרת
    ה-MCP מחליט לפיו אם אפשר לקרוא קובץ לפי סעיף, ותצוגה שחולקת על המפה של
    הסוכן על אותו קובץ היא בדיוק מה שעותק שני היה מייצר. השם נשאר כאן כי הוא
    נקרא ממקומות רבים בקובץ הזה.
    """
    return _is_markdown_file_shared(language, file_name)


def is_binary_file(content: str | bytes, filename: str = "") -> bool:
    """בודק אם קובץ הוא בינארי"""
    # רשימת סיומות בינאריות
    binary_extensions = {
        '.exe', '.dll', '.so', '.dylib', '.bin', '.dat',
        '.pdf', '.doc', '.docx', '.xls', '.xlsx',
        '.jpg', '.jpeg', '.png', '.gif', '.bmp', '.ico',
        '.mp3', '.mp4', '.avi', '.mov', '.wav',
        '.zip', '.rar', '.7z', '.tar', '.gz',
        '.pyc', '.pyo', '.class', '.o', '.a'
    }
    
    # בדיקה לפי סיומת
    if filename:
        ext = os.path.splitext(filename.lower())[1]
        if ext in binary_extensions:
            return True
    
    # בדיקה לפי תוכן
    if content:
        try:
            # נסיון לקרוא כ-UTF-8
            if isinstance(content, bytes):
                content.decode('utf-8')
            # בדיקת תווים בינאריים
            null_count = content.count('\0') if isinstance(content, str) else content.count(b'\0')
            if null_count > 0:
                return True
        except UnicodeDecodeError:
            return True
    
    return False


# אמוג'י לכל שפה — משמש כ-fallback לשפות שאין להן עדיין אייקון מצויר
LANG_EMOJI_ICONS = {
    'python': '🐍',
    'javascript': '📜',
    'typescript': '📘',
    'java': '☕',
    'cpp': '⚙️',
    'c': '🔧',
    'csharp': '🎯',
    'go': '🐹',
    'rust': '🦀',
    'ruby': '💎',
    'php': '🐘',
    'swift': '🦉',
    'kotlin': '🎨',
    'html': '🌐',
    'css': '🎨',
    'sql': '🗄️',
    'bash': '🖥️',
    'shell': '🐚',
    'dockerfile': '🐳',
    'yaml': '📋',
    'json': '📊',
    'xml': '📄',
    'markdown': '📝',
    'env': '🔐',
    'dotenv': '🔐',
    'gitignore': '🚫',
    'dockerignore': '🚫',
    'makefile': '🔨',
    'nginx': '🔀',
    'text': '📄',
    # לא שפה, אבל מוצג באותה שורה: קובץ שלא ניתן להציג את תוכנו
    'binary': '🔒',
}


def get_language_icon(language: Optional[str]) -> str:
    """מחזיר אייקון עבור שפת תכנות/קטגוריה"""
    normalized = (language or '').strip().lower()
    return LANG_EMOJI_ICONS.get(normalized, '📄')


# ============================================================
# אייקוני שפה מצוירים (SVG)
# ============================================================
# מקור האמת היחיד לאייקוני שפה בכל ה-Webapp. הספרייט עצמו יושב ב-
# templates/components/lang_sprite.html ומוזרק פעם אחת ב-base.html.
# בצד ה-JS יש מקבילה מדויקת — window.langIcon() ב-base.html.
# שפה שאין לה אייקון מצויר נופלת חזרה לאמוג'י של get_language_icon.

# השפות שיש להן <symbol id="lang-..."> בספרייט.
# הספרייט נבנה על ידי scripts/build_lang_sprite.py, ו-tests/test_lang_icons.py
# מוודא שהרשימה כאן והספרייט תמיד תואמים.
LANG_ICON_SLUGS = frozenset({
    'bash', 'c', 'cpp', 'csharp', 'css', 'dockerfile', 'dockerignore', 'env',
    'gitignore', 'go', 'html', 'java', 'javascript', 'json', 'kotlin',
    'makefile', 'markdown', 'nginx', 'php', 'python', 'ruby', 'rust', 'sql',
    'swift', 'text', 'typescript', 'xml', 'yaml',
})

# האייקון שמקבל כל קובץ שהשפה שלו לא מזוהה
LANG_ICON_FALLBACK_SLUG = 'text'

# הגדלים שבהם מוצג אייקון שפה, לפי סוג המקום שבו הוא יושב.
# מרוכזים כאן ולא מפוזרים בין התבניות ל-JS, כי כוונון ויזואלי נעשה
# תמיד על כל המקומות יחד — וכשהמספרים ישבו בנפרד, אותו מסך קיבל
# בטעות שני גדלים שונים בשני מסלולי רינדור.
LANG_ICON_SIZES = {
    'file_row': 44,   # דף הקבצים, כרטיסים נעוצים, עמוד הקובץ
    'list': 32,       # דשבורד, קבצים משותפים, סל מיחזור, מודאלים
    'timeline': 28,   # אירועי קבצים בטיימליין הפעילות
    'search': 28,     # תוצאות החיפוש הגלובלי
    'compact': 22,    # ספריית הסניפטים
}

# שמות נרדפים שחולקים אייקון עם שפה אחרת — חוסך ציור אייקון כפול
LANG_ICON_ALIASES = {
    'sh': 'bash',
    'shell': 'bash',
    'zsh': 'bash',
    'dotenv': 'env',
    'yml': 'yaml',
    'py': 'python',
    'js': 'javascript',
    'jsx': 'javascript',
    'ts': 'typescript',
    'tsx': 'typescript',
    'rb': 'ruby',
    'rs': 'rust',
    'c++': 'cpp',
    'c#': 'csharp',
    'cs': 'csharp',
    'kt': 'kotlin',
    'kts': 'kotlin',
    'golang': 'go',
    'node': 'javascript',
    'nodejs': 'javascript',
    'html5': 'html',
    'css3': 'css',
    'md': 'markdown',
    'docker': 'dockerfile',
    # שפות סגנון שנשענות על אייקון ה-CSS
    'scss': 'css',
    'sass': 'css',
    'less': 'css',
    'txt': 'text',
    'plaintext': 'text',
}


def get_language_slug(language: Optional[str]) -> str:
    """מחזיר את מזהה האייקון המצויר לשפה, או מחרוזת ריקה אם אין לה אייקון"""
    normalized = (language or '').strip().lower()
    normalized = LANG_ICON_ALIASES.get(normalized, normalized)
    return normalized if normalized in LANG_ICON_SLUGS else ''


def lang_icon(
    language: Optional[str],
    size: int = 32,
    css_class: str = '',
    decorative: bool = True,
) -> Markup:
    """מחזיר את האייקון של השפה, מוכן להטמעה בתבנית.

    סדר העדיפויות:
    1. יש אייקון מצויר לשפה — מחזירים אותו.
    2. אין אייקון אבל יש לשפה אמוג'י ייחודי במפה (למשל 🔒 לקובץ בינארי) —
       שומרים על הסמל הזה במקום לאבד מידע.
    3. שפה שלא מוכרת בכלל — אייקון ה-text, כדי שלא תתקבל תערובת של
       אמוג'י ואייקונים באותה רשימה.

    בניגוד לאמוג'י, ל-SVG אין ירושה של גודל מ-font-size ולכן הגודל נמסר
    במפורש בפיקסלים.

    decorative: ברירת המחדל היא אייקון מוסתר מקוראי מסך, כי בכל מקום
    שבו הוא מוצג היום מופיע לצדו גם שם הקובץ עם הסיומת או תגית השפה,
    כך שהקראה נוספת רק מכפילה את המידע. העבירו False רק אם האייקון
    הוא הסימן היחיד לשפה.
    """
    try:
        px = max(8, min(256, int(size)))
    except (TypeError, ValueError):
        px = 32

    extra = f' {css_class}' if css_class else ''
    normalized = (language or '').strip().lower()
    slug = get_language_slug(language)

    if not slug and normalized not in LANG_EMOJI_ICONS:
        slug = get_language_slug(LANG_ICON_FALLBACK_SLUG)

    # התבניות למטה הן מחרוזות קבועות, וכל הערכים מוזרקים דרך Markup.format
    # שמבריח אותם אוטומטית. זו הסיבה שאין כאן escape ידני — ושאין דרך
    # להזריק HTML דרך שם מחלקה או שם שפה.
    if not slug:
        # לשפה יש סמל ייחודי משלה אף שאין לה אייקון מצויר
        return Markup(
            '<span class="lang-icon lang-icon--emoji{extra}" '
            'style="font-size:{px}px;line-height:1" aria-hidden="true">'
            '{emoji}</span>'
        ).format(extra=extra, px=px, emoji=LANG_EMOJI_ICONS.get(normalized, '📄'))

    if decorative:
        label = Markup('aria-hidden="true"')
    else:
        label = Markup('role="img" aria-label="{slug}"').format(slug=slug)

    return Markup(
        '<svg class="lang-icon{extra}" width="{px}" height="{px}" '
        'viewBox="0 0 64 64" {label}>'
        '<use href="#lang-{slug}"></use></svg>'
    ).format(extra=extra, px=px, label=label, slug=slug)


def lang_icon_data() -> Dict[str, Any]:
    """הנתונים שצד הלקוח צריך כדי לבנות את אותם אייקונים בדיוק.

    מוזרק פעם אחת ב-base.html כדי שלא תהיה מפת שפות משוכפלת בקוד ה-JS —
    כל שינוי כאן משפיע על השרת ועל הדפדפן יחד.
    """
    return {
        'slugs': sorted(LANG_ICON_SLUGS),
        'aliases': LANG_ICON_ALIASES,
        'emoji': LANG_EMOJI_ICONS,
        'fallback': LANG_ICON_FALLBACK_SLUG,
        'sizes': LANG_ICON_SIZES,
    }


# זמין בכל תבנית בלי import — {{ lang_icon(file.language, 32) }}
app.jinja_env.globals['lang_icon'] = lang_icon
app.jinja_env.globals['lang_slug'] = get_language_slug
app.jinja_env.globals['lang_icon_data'] = lang_icon_data
app.jinja_env.globals['LANG_ICON_SIZES'] = LANG_ICON_SIZES
# התקרה של תיאור קובץ, לתיבות שבתבניות. גלובל ולא משתנה של ראוט: ה-macro ב-
# ``components/description_field.html`` נטען ב-``{% from ... import %}``, ובלי ``with context``
# הוא רואה רק את הגלובלים.
app.jinja_env.globals['FILE_DESCRIPTION_MAX_CHARS'] = FILE_DESCRIPTION_MAX_CHARS
# ``base.html`` קורא לה רק בעמוד שיש בו ערכת מסמך (``md_doc_theme``), על ה-``syntax_css`` של ערכת הממשק. global ולא
# filter: Jinja בודק שפילטר קיים כבר בהידור, גם בענף שלא נלקח, וטסטים שמרנדרים את ``base.html`` בסביבה משלהם היו נופלים.
app.jinja_env.globals['exclude_md_doc_theme_from_hljs_css'] = exclude_md_doc_theme_from_hljs_css
# מודאל הערכות שב-``base.html`` בודק בו אם ערכת מסמך חלה עם ערכת הממשק הנוכחית — מהמקום שהבורר של הכרטיס נבנה ממנו.
app.jinja_env.globals['md_doc_theme_ui_condition'] = MD_DOC_THEME_UI_CONDITION


def resolve_file_language(language: Optional[str], file_name: str = "") -> str:
    """מחליט על שפה לתצוגה לפי שדה השפה והסיומת בפועל.

    שני הערכים מגיעים בדרך כלל מהמסד (קובץ, או מסמך שיתוף ב-``internal_shares``), ולכן ערך שאינו מחרוזת נחשב חסר —
    בלי ``isinstance``, שפה שנשמרה כמספר הייתה מפילה את העמוד הציבורי ב-``AttributeError`` (500) במקום להציג אותו.
    """
    lang = language.strip().lower() if isinstance(language, str) else ''
    if (not lang or lang == 'text') and isinstance(file_name, str) and file_name:
        try:
            detected = detect_language_from_filename(file_name)
        except Exception:
            detected = ''
        lang = (detected or '').strip().lower()
    return lang or 'text'


# המרה בטוחה למחרוזת ISO8601; לא מפילה על טיפוס שגוי
def safe_iso(value, field: str = "") -> str:
    if isinstance(value, str):
        return value  # כבר בפורמט טקסטואלי
    try:
        return value.isoformat( )
    except Exception:
        try:
            # אזהרה תחקורית – לא מפילה את הזרימה
            logger.warning(
                "Non-datetime value in isoformat field=%s type=%s",
                field,
                type(value).__name__,
            )
        except Exception:
            pass
        try:
            return str(value)
        except Exception:
            return ""

def _to_display_datetime(value) -> Optional[datetime]:
    """ממיר ערך תאריך (datetime או מחרוזת ISO) לשעון ישראל, או None אם אין.

    כל תצוגת תאריך בוובאפ עוברת דרך כאן, כדי שלא ייווצר מצב שבו מסך אחד
    מראה שעון ישראל ומסך אחר מראה UTC עבור אותו קובץ.
    """
    if isinstance(value, datetime):
        return TimeUtils.to_israel_time(value)
    if isinstance(value, str) and value:
        try:
            return TimeUtils.to_israel_time(datetime.fromisoformat(value))
        except Exception:
            return None
    return None


# עיצוב תאריך בטוח לתצוגה ללא נפילה לברירת מחדל של עכשיו
def format_datetime_display(value) -> str:
    try:
        dt = _to_display_datetime(value)
        return dt.strftime('%d/%m/%Y %H:%M') if dt else ''
    except Exception:
        return ''

# מסנן Jinja להצגת שעה:דקות (HH:MM) בלבד
@app.template_filter('hhmm')
def format_time_hhmm(value) -> str:
    try:
        dt = _to_display_datetime(value)
        return dt.strftime('%H:%M') if dt else ''
    except Exception:
        return ''

# ``{{ file.file_name|file_name }}`` — שם קובץ כ-``<bdi>``, עם הסיומת בקצה השמאלי כשהיא הייתה נדבקת לחלק הלטיני.
# הפילטרים והשמות שלהם מוגדרים ב-``webapp/file_name_display.py`` (``TEMPLATE_FILTERS``), וטסטים שמרנדרים תבניות
# בסביבת Jinja משלהם מוסיפים אותם משם — כך השם כתוב פעם אחת.
for _filter_name, _filter_func in _FILE_NAME_TEMPLATE_FILTERS.items():
    app.add_template_filter(_filter_func, _filter_name)


# מסנן Jinja להצגת תאריך כולל (DD/MM/YYYY HH:MM)
@app.template_filter('datetime_display')
def jinja_datetime_display(value) -> str:
    return format_datetime_display(value)


@app.template_filter('validation_summary')
def jinja_validation_summary(value):
    """מקצר הודעת ולידציה של Pydantic לשורה קריאה — ראו ``mcp_analytics_service``.

    עטיפה דקה בכוונה: הלוגיקה והבדיקות חיות במודול השירות, ולא בקובץ הזה.
    ``import`` מקומי כדי לא לגרור את השירות לכל טעינה של האפליקציה.
    """
    from services.mcp_analytics_service import summarize_validation_message

    return summarize_validation_message(value)

# מסנן Jinja לתאימות למדריכים/תבניות: alias ל-datetime_display
@app.template_filter('format_datetime')
def jinja_format_datetime(value) -> str:
    return format_datetime_display(value)

# מסנן Jinja חכם: אם היום – מציג HH:MM, אחרת DD/MM HH:MM
@app.template_filter('day_hhmm')
def format_day_hhmm(value) -> str:
    try:
        dt = _to_display_datetime(value)
        if not dt:
            return ''
        # "היום" נמדד גם הוא בשעון ישראל. בהשוואה מול UTC, כל מה שקרה
        # אחרי חצות בישראל היה נראה כאילו קרה אתמול.
        now = TimeUtils.to_israel_time(datetime.now(timezone.utc))
        if dt.date() == now.date():
            return dt.strftime('%H:%M')
        return dt.strftime('%d/%m %H:%M')
    except Exception:
        return ''
# Routes

@app.route('/', methods=['HEAD'])
@_limiter_exempt()
def index_head():
    """בדיקת דופק קלה ל-HEAD / בלי IO/Template.

    חשוב: Flask ממפה HEAD אוטומטית ל-GET ולכן בלי מסלול ייעודי היינו מריצים
    את `index()` (כולל רינדור התבנית) גם עבור בדיקות דופק/Health.
    """
    return Response(status=200)


@app.route('/', methods=['GET'])
@_limiter_exempt()
def index():
    """דף הבית. ``base_url`` לתגיות התצוגה המקדימה של הקישור (``og:url``, ``og:image``), שצריכות כתובת מלאה — כמו בגלריה."""
    return render_template(
        'index.html',
        bot_username=BOT_USERNAME_CLEAN,
        logged_in=('user_id' in session),
        user=session.get('user_data', {}),
        base_url=_webapp_base_url(),
    )


@app.route('/privacy', methods=['GET'])
def privacy_policy():
    """מדיניות הפרטיות — עמוד ציבורי, בלי התחברות.

    הכתובת רשומה כקישור למדיניות הפרטיות בפרויקט ה-Google Cloud של חיבור ה-Drive (הבוט והוובאפ), ונמסרת גם בהגשה של שרת ה-MCP לספריית המחברים של Anthropic, ולכן הנתיב לא משתנה. הוא רשום כאן ולא ב-Blueprint: הרישום של ה-Blueprints עטוף ב-``except Exception: pass``, וכשל בייבוא היה מעלים את העמוד בשקט. העובדות שהעמוד מצהיר עליהן מוצמדות ב-``tests/test_privacy_page.py``; הרקע ב-``docs/services/google_drive_service.rst`` (``drive-privacy-page``), ולסעיף של המחבר ב-``docs/mcp-server.rst`` (``mcp-privacy-page``).
    """
    return render_template('privacy.html')


#: הערכה של עמוד האודות, מתוך ``EXPORT_PRESETS`` — ערכה שבקוד, ולא הערכה הציבורית שבמסד (``MARKDOWN_EDITOR_THEME_ID``): העיצוב של העמוד נבנה עליה, וכשהמסד לא זמין הוא היה עולה בצבעים אחרים.
ABOUT_THEME_ID = 'everforest-dark'

#: ה-CSP של העמודים העצמאיים, שלא יורשים מ-``base.html``: עמוד האודות, עמוד הנחיתה ועמוד השיטה. מחמיר מהמדיניות הגורפת (``_add_default_csp``, שלא דורסת כותרת קיימת). אין בהם סקריפט inline, טופס, מסגרת או קריאה לשרת, והם טוענים רק קבצים מהאתר, ובעמוד הנחיתה ובעמוד השיטה גם גופנים מ-Google Fonts. ``'unsafe-inline'`` ב-``style-src`` הוא בשביל בלוק משתני הערכה ב-``about.html``, ומאפייני ה-``style`` ש-``explore.js``, ``topic-doc.js`` והתבנית ``topic_doc.html`` כותבים ב-HTML וב-SVG. עמוד שיוסיף טופס, תמונה מאתר אחר או ``fetch`` — ההיתר נכתב כאן, אחרת הדפדפן חוסם בלי שום עקבה בשרת.
_STANDALONE_PAGE_CSP = (
    "default-src 'none'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self'; "
    "base-uri 'none'; "
    "form-action 'none'; "
    "frame-ancestors 'self'"
)


@app.route('/about', methods=['GET'])
@_limiter_exempt()
def about():
    """עמוד האודות — מי בונה את CodeKeeper, ומה קורה עם המידע ששומרים בו. ציבורי, בלי התחברות ובלי מסד (:data:`VISITOR_INDEPENDENT_ENDPOINTS`).

    רשום כאן ולא ב-Blueprint, מאותה סיבה כמו :func:`privacy_policy`. פטור ממגבלת הקצב הגורפת כמו ``/gallery``. העובדות שהעמוד מצהיר עליהן מוצמדות ב-``tests/test_about_page.py``; התיעוד ב-``docs/webapp/about-page.rst``.
    """
    response = make_response(render_template(
        'about.html',
        base_url=_webapp_base_url(),
        theme_css=generate_css_variables(get_export_theme(ABOUT_THEME_ID)['variables']),
    ))
    response.headers['Content-Security-Policy'] = _STANDALONE_PAGE_CSP
    return response


@app.route('/explore', methods=['GET'])
@_limiter_exempt()
def explore():
    """עמוד הנחיתה — מה CodeKeeper עושה, למי שהגיע מקישור בקבוצה. ציבורי, בלי התחברות ובלי מסד (:data:`VISITOR_INDEPENDENT_ENDPOINTS`).

    רשום כאן ולא ב-Blueprint, מאותה סיבה כמו :func:`privacy_policy`. פטור ממגבלת הקצב הגורפת מאותה סיבה כמו :func:`gallery`. המספרים שהעמוד מצהיר עליהם מוצמדים ב-``tests/test_explore_page.py``; התיעוד ב-``docs/webapp/explore-page.rst``.
    """
    response = make_response(render_template('explore.html', base_url=_webapp_base_url()))
    response.headers['Content-Security-Policy'] = _STANDALONE_PAGE_CSP
    return response


@app.route('/topic-doc', methods=['GET'])
@_limiter_exempt()
def topic_doc():
    """עמוד השיטה — הדגמה אינטראקטיבית של מסמכי הנושא, וקובץ עם השיטה המלאה להורדה. ציבורי, בלי התחברות ובלי מסד (:data:`VISITOR_INDEPENDENT_ENDPOINTS`).

    רשום כאן ולא ב-Blueprint, מאותה סיבה כמו :func:`privacy_policy`. פטור ממגבלת הקצב הגורפת מאותה סיבה כמו :func:`gallery`. העובדות שהקובץ להורדה מצהיר עליהן מוצמדות ב-``tests/test_topic_doc_page.py``; התיעוד ב-``docs/webapp/topic-doc-page.rst``.
    """
    response = make_response(render_template('topic_doc.html', base_url=_webapp_base_url()))
    response.headers['Content-Security-Policy'] = _STANDALONE_PAGE_CSP
    return response


@lru_cache(maxsize=None)
def _static_content_version(filename: str) -> str:
    """שמונה התווים הראשונים של SHA-256 של התוכן של קובץ תחת ``static/`` — ה-``?v=`` של :func:`static_url_by_content`.

    הנתיב מחובר ב-``safe_join``, כמו ש-Flask מחבר אותו כשהוא מגיש את הקובץ (``send_static_file`` ← ``send_from_directory``, נקרא ב-Flask 3.1.2 וב-Werkzeug 3.1.9), כך שה-hash הוא של הקובץ שמוגש בכתובת. שם שיוצא מ-``static/`` זורק ``ValueError``. נקרא בבקשה הראשונה ולא בזמן ייבוא, ונשמר בזיכרון של התהליך: הקבצים משתנים רק בדיפלוי, ודיפלוי מעלה תהליך חדש. ``lru_cache`` לא שומר חריגה (קובץ חסר), ולכן הבקשה הבאה תנסה שוב. בלי תקרה, כי השמות מגיעים רק מהקוד — תבניות ו-``GALLERY_SLIDES`` — ולא מהבקשה.
    """
    path = safe_join(app.static_folder, filename)
    if path is None:
        raise ValueError(f"_static_content_version: {filename!r} אינו נתיב תחת static/")
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:8]


def static_url_by_content(filename: str) -> str:
    """הנתיב של קובץ תחת ``static/``, עם ``?v=`` שנגזר מהתוכן שלו (:func:`_static_content_version`) ולא מהדיפלוי.

    לתמונות שגורם חיצוני שומר לפי הכתובת שלהן: צילומי הגלריה, שגוגל מאנדקס (בעמוד וב-:func:`sitemap_xml`), ותמונות ה-``og:image`` של העמודים הציבוריים, שוואטסאפ וטלגרם שומרים את התצוגה המקדימה לפיהן. ``static_version`` (``_STATIC_VERSION``) מתחלף בכל דיפלוי, ואיתו הייתה מתחלפת הכתובת של תמונה שלא השתנתה; גוגל ממליץ להפנות לתמונה תמיד באותה כתובת (https://developers.google.com/search/docs/appearance/google-images). כאן הכתובת משתנה רק כשהקובץ משתנה — ולכן צילום שהוחלף באותו שם עדיין מגיע למבקרים, למרות ``SEND_FILE_MAX_AGE_DEFAULT`` של שנה. ``?nc=1`` (``inject_globals``) לא משפיע על הכתובות האלה. זמינה בכל תבנית, בשם הזה.
    """
    return url_for('static', filename=filename) + '?v=' + _static_content_version(filename)


app.jinja_env.globals['static_url_by_content'] = static_url_by_content


@app.route('/gallery', methods=['GET'])
@_limiter_exempt()
def gallery():
    """גלריית צילומי מסך — עמוד ציבורי, בלי התחברות, לקישור מפוסטים, מה-README ומהיועץ בבוט.

    הצילומים והכיתובים ב-``GALLERY_SLIDES`` (``webapp/gallery.py``), והמעבר ביניהם בדפדפן, לפי ה-hash (``/gallery#3``). פטור ממגבלת הקצב הגורפת כמו ``/``: המפתח של המגביל הוא ה-IP, וקישור שמתפרסם בקבוצה מביא הרבה מבקרים, חלקם מאחורי אותה כתובת של ספק סלולר. התמונות עצמן מוגשות מ-``static``, ש-Flask-Limiter לא סופר בכלל (``__check_all_limits_exempt`` ב-``flask_limiter/_extension.py``, נקרא בגרסה 4.0.0). העובדות שהעמוד נשען עליהן מוצמדות ב-``tests/test_gallery_page.py``.
    """
    return render_template(
        'gallery.html',
        slides=GALLERY_SLIDES,
        share_image=gallery_share_image(GALLERY_SLIDES[0]),
        base_url=_webapp_base_url(),
    )


@app.route('/markdown-editor', methods=['GET'])
@_limiter_exempt()
def markdown_editor():
    """עורך Markdown ותצוגה חיה — עמוד ציבורי, בלי התחברות, לגולשים שמגיעים מחיפוש.

    הנתונים ב-``webapp/markdown_editor.py``; התיעוד ב-``docs/webapp/markdown-editor.rst``. פטור ממגבלת הקצב
    הגורפת מאותה סיבה כמו ``/gallery``.

    **הערכה.** לעמוד שתי ערכות ציבוריות משלו, כהה (``MARKDOWN_EDITOR_THEME_ID``) ובהירה (``MARKDOWN_EDITOR_LIGHT_THEME_ID``),
    לכל גולש, גם מחובר. **שתיהן נשלחות, והדפדפן בוחר** (הבלוק ``page_theme_choice`` ב-``markdown_editor.html``): השרת לא יודע אם
    המכשיר כהה. הן נטענות כמו ערכה ציבורית של מבקר (``_load_shared_theme_for_request`` בלי משתמש — דרך הקאש, ובלי
    לזרוק), ומועברות לתבנית במפורש: ערך שמועבר ל-``render_template`` גובר על מה ש-``inject_globals`` מחזיר
    (``Flask.update_template_context``, נקרא ב-Flask 3.1.2). ``custom_theme`` מאופס, כי צבעי התחביר של ערכה
    מותאמת של המשתמש כתובים על ``[data-theme-type="custom"]``, שחל גם על ערכה ציבורית.

    כשערכה חסרה — נמחקה, כובתה, או שהמסד לא זמין — נרשמת אזהרה, והעמוד מוצג בשנייה, בלי הכפתור שמחליף (``page_themes``
    ריק). כששתיהן חסרות הוא עולה בערכה הרגילה של האתר.
    """
    page_themes = []
    for mode, theme_id in (("dark", MARKDOWN_EDITOR_THEME_ID), ("light", MARKDOWN_EDITOR_LIGHT_THEME_ID)):
        theme = _load_shared_theme_for_request(theme_id, user_id=None, db_ref=None)
        # ערכה בלי צבעים היא כמו ערכה חסרה: ``base.html`` לא מחיל אותה, וההחלפה אליה הייתה משאירה עמוד בלי צבעים
        if theme is None or not theme.get("colors"):
            logger.warning(
                "markdown_editor: shared theme %r (%s) unavailable; rendering the page without it", theme_id, mode,
            )
            continue
        page_themes.append({"mode": mode, "theme": theme})
    theme_context = {}
    if page_themes:
        first = page_themes[0]
        theme_context = {
            'ui_theme': f'shared:{first["theme"]["id"]}',
            'shared_theme': first["theme"],
            'custom_theme': None,
            'ui_theme_custom_id': '',
            'page_theme_mode': first["mode"],
            'page_themes': page_themes if len(page_themes) > 1 else [],
        }
    return render_template(
        'markdown_editor.html',
        demo_text=markdown_editor_demo_text(),
        base_url=_webapp_base_url(),
        export_themes=markdown_editor_export_themes(),
        export_content_marker=EDITOR_EXPORT_CONTENT_MARKER_TEXT,
        # "צור קישור" בודק את הגודל בדפדפן לפני השליחה, מול אותה תקרה שהשרת אוכף (``markdown_editor_create_share``)
        share_max_bytes=STYLED_SHARE_MAX_MARKDOWN_BYTES,
        tidy=_editor_tidy_page_context(),
        **theme_context,
    )


#: ה-CSP של השלד, כשנכנסים לכתובת שלו ישירות (העמוד עצמו קורא אותו ב-``fetch`` כטקסט, ושם CSP לא חל). מחמיר
#: מהמדיניות הגורפת של העמודים (``_add_default_csp``, שלא דורסת כותרת קיימת): השלד הוא עמוד סטטי שמריץ רק את סקריפט
#: ההעתקה, לפי ה-hash שלו. אין בו טפסים, תמונות מבחוץ או תוספים; אם יידרשו — ההיתר נכתב כאן.
_MARKDOWN_EDITOR_SKELETON_CSP = (
    "default-src 'none'; "
    f"script-src '{COPY_CODE_SCRIPT_CSP_HASH}'; "
    "style-src 'unsafe-inline'; "
    "font-src data:; "
    "img-src data:; "
    "base-uri 'none'; "
    "form-action 'none'; "
    "frame-ancestors 'self'"
)


@lru_cache(maxsize=2 * len(MARKDOWN_EDITOR_EXPORT_THEME_IDS))
def _markdown_editor_export_skeleton_html(theme_id: str, include_math: bool) -> str:
    """השלד של ערכה אחת, עם KaTeX או בלעדיו. נשמר בזיכרון של התהליך: הוא נגזר רק מקוד (``EXPORT_PRESETS``,
    התבנית והבאנדל של התצוגה), ולכן משתנה רק בדיפלוי. חריגה (למשל ``katex_inline_css``) אינה נשמרת."""
    return render_editor_export_skeleton(
        get_export_theme(theme_id),
        katex_css=markdown_editor_katex_css() if include_math else "",
    )


@app.route('/api/markdown-editor/export-skeleton/<theme_id>', methods=['GET'])
def markdown_editor_export_skeleton(theme_id: str):
    """השלד של הייצוא ל-HTML מעוצב מהעורך הציבורי: העמוד המעוצב של הערכה, בלי תוכן ובלי שום קלט של הגולש.

    ציבורי, בלי התחברות. הדפדפן מרנדר את המסמך ומכניס אותו לשלד, כך שהטקסט לא נשלח לשרת. ``theme_id`` מתוך
    רשימה סגורה (``EXPORT_THEME_IDS`` ב-``webapp/markdown_editor.py``), ו-``math`` הוא ``1`` או חסר — כל ערך אחר
    מקבל 404. ``math=1`` מוסיף את ה-CSS והגופנים של KaTeX, כדי שמסמך בלי נוסחה יישאר קטן.

    **קאש:** הכתובת קבועה, אז ``no-cache`` עם ``ETag`` — הדפדפן שומר עותק ובודק מול השרת בכל ייצוא, ומקבל 304
    כשלא השתנה (``stale-asset-cache-policy``). מגבלת הקצב היא הגורפת: זו פעולה, לא עמוד שסורקים נכנסים אליו.
    התיעוד: ``docs/webapp/markdown-editor.rst``.
    """
    if theme_id not in MARKDOWN_EDITOR_EXPORT_THEME_IDS:
        abort(404)
    math = request.args.get('math')
    if math not in (None, '1'):
        abort(404)
    response = make_response(_markdown_editor_export_skeleton_html(theme_id, math == '1'))
    response.headers['Content-Type'] = 'text/html; charset=utf-8'
    response.headers['Content-Security-Policy'] = _MARKDOWN_EDITOR_SKELETON_CSP
    response.headers['Cache-Control'] = 'no-cache'
    response.add_etag()
    return response.make_conditional(request)


def _public_editor_refusal(code: str, status: int):
    """סירוב של ראוטי העורך הציבורי — הקישור הציבורי וכלי ה-AI: ``{"ok": false, "error": <קוד>}``. הדפדפן מתרגם את הקוד
    להודעה בעברית (``markdown-editor-export.js``, ‏``editor-tidy.js``), וכל סיבה מקבלת קוד משלה — כדי שהגולש ידע אם לקצר את
    המסמך, לחכות או לבחור ערכה."""
    return jsonify({'ok': False, 'error': code}), status


@app.route('/api/markdown-editor/share', methods=['POST'])
@_search_limiter_decorator(MARKDOWN_EDITOR_PUBLIC_SHARE_RATE_LIMIT)
@traced("markdown_editor.share_create")
def markdown_editor_create_share():
    """"צור קישור" בעורך הציבורי: שומר את הטקסט ונותן קישור קבוע לעמוד מעוצב, בלי התחברות.

    זו הפעולה היחידה בעמוד ששומרת את הטקסט בשרת, ורק בלחיצה ("תעשה סדר", ``markdown_editor_tidy``, שולח אותו בלי לשמור).
    נשמר הטקסט ולא HTML: ה-HTML היה מגיע מהדפדפן, ואפשר
    לשלוח לשרת כל דבר. מי שפותח את הקישור מקבל את השלד של הערכה, והרינדור נעשה אצלו, באותו מנוע ועם אותן הגנות של
    העורך (``public_shared_styled``, ``render_public_editor_share_page``). המסמך באוסף ``styled_shares``, עם ``origin`` =
    ``STYLED_SHARE_ORIGIN_PUBLIC_EDITOR`` (``styled_shares.py``).

    **הבדיקות, מהזולה ליקרה.** ראשונה המגבלה לכל גולש (``MARKDOWN_EDITOR_PUBLIC_SHARE_RATE_LIMIT``, 429): העטיפה של
    הדקורטור של Flask-Limiter בודקת אותה לפני שהיא קוראת לראוט (``_limits.py``, נקרא ב-4.0.0), ולכן כל בקשה נספרת בה,
    גם כזו שנדחית אחר כך. אחריה, בגוף הראוט: ``Content-Type`` של JSON (415) — טופס מאתר אחר לא יכול לשלוח אותו, ובקשת
    JSON מאתר אחר נעצרת ב-preflight, כך שאתר זר לא יוצר קישורים מהדפדפן של מבקר; תקרה על הגוף לפני הקריאה
    (``MARKDOWN_EDITOR_PUBLIC_SHARE_MAX_BODY_BYTES``, 413); הצורה של כל שדה (400); ערכה מהרשימה הסגורה (400); התקרה על
    הטקסט בבתים של UTF-8 (``STYLED_SHARE_MAX_MARKDOWN_BYTES``, 413 — סירוב ולא חיתוך); ואז התקרה הכוללת במסד
    (``MARKDOWN_EDITOR_PUBLIC_SHARE_DAILY_LIMIT``, 429), שמגבילה את קצב הגידול ולא את הגודל הכולל.

    **מה חוזר:** ``share_url`` ו-``delete_url`` — הקישור לעמוד, וקישור לעורך עם מפתח המחיקה אחרי ``#``. החלק שאחרי ``#``
    לא נשלח לשרת כשפותחים את הקישור, ולכן המפתח לא מגיע ללוגים. במסד רק ה-hash שלו. ``no-store``, כי בתשובה המפתח.
    """
    if not request.is_json:
        return _public_editor_refusal('json_required', 415)
    # התקרה על הבקשה הזו בלבד (Flask 3.1: ``Request.max_content_length`` אפשר לקבוע לבקשה). Werkzeug 3.1.9 בודק אותה
    # מול ``Content-Length`` לפני הקריאה, ועוצר גוף בלי ``Content-Length`` כשהוא עובר אותה (``get_input_stream``
    # ב-``werkzeug/wsgi.py``). החריגה אינה ``ValueError``, ולכן ``silent=True`` לא בולע אותה.
    request.max_content_length = MARKDOWN_EDITOR_PUBLIC_SHARE_MAX_BODY_BYTES
    try:
        body = request.get_json(silent=True)
    except RequestEntityTooLarge:
        return _public_editor_refusal('document_too_large', 413)
    if not isinstance(body, dict):
        return _public_editor_refusal('invalid_request', 400)
    markdown_text = body.get('markdown')
    theme_id = body.get('theme')
    if not isinstance(markdown_text, str) or not isinstance(theme_id, str):
        return _public_editor_refusal('invalid_request', 400)
    if theme_id not in MARKDOWN_EDITOR_EXPORT_THEME_IDS:
        return _public_editor_refusal('unknown_theme', 400)
    if not markdown_text.strip():
        return _public_editor_refusal('empty_document', 400)
    try:
        markdown_bytes = len(markdown_text.encode('utf-8'))
    except UnicodeEncodeError:
        # surrogate בודד (``"\ud800"`` ב-JSON): אינו טקסט, ולא היה נשמר במסד
        return _public_editor_refusal('invalid_request', 400)
    # בבתים ולא בתווים: התקרה היא על הנפח שנשמר ושנשלח למי שפותח, ועברית היא שני בתים לאות
    if markdown_bytes > STYLED_SHARE_MAX_MARKDOWN_BYTES:
        return _public_editor_refusal('document_too_large', 413)

    now = datetime.now(timezone.utc)
    try:
        collection = get_db()[STYLED_SHARES_COLLECTION]
        recent = collection.count_documents({
            STYLED_SHARE_ORIGIN_FIELD: STYLED_SHARE_ORIGIN_PUBLIC_EDITOR,
            'created_at': {'$gte': now - MARKDOWN_EDITOR_PUBLIC_SHARE_DAILY_WINDOW},
        })
    except Exception:
        # בלי הספירה אין תקרה, ולכן לא יוצרים (fail-closed)
        logger.exception("markdown_editor_create_share: counting recent public shares failed")
        return _public_editor_refusal('server_error', 500)
    if recent >= MARKDOWN_EDITOR_PUBLIC_SHARE_DAILY_LIMIT:
        emit_event('public_editor_share_rejected', severity='warning', reason='daily_limit', recent=recent)
        return _public_editor_refusal('daily_limit_reached', 429)

    token = new_styled_share_secret()
    delete_key = new_styled_share_secret()
    try:
        result = collection.insert_one({
            'token': token,
            STYLED_SHARE_ORIGIN_FIELD: STYLED_SHARE_ORIGIN_PUBLIC_EDITOR,
            'theme_id': theme_id,
            **markdown_share_fields(markdown_text, get_export_theme(theme_id)),
            STYLED_SHARE_DELETE_KEY_HASH_FIELD: styled_share_delete_key_hash(delete_key),
            'created_at': now,
            # קבוע: ``None`` ולא תאריך, ולכן ה-TTL של האוסף מדלג עליו (``STYLED_SHARE_EXPIRES_FIELD``)
            'expires_at': None,
            'is_permanent': True,
            'view_count': 0,
        })
        # קוראים את המסמך בחזרה לפי ה-``_id`` שהכתיבה החזירה, ולא מניחים שנשמר מה שביקשנו
        stored = collection.find_one({'_id': result.inserted_id}, {'_id': 0, 'token': 1})
    except Exception:
        logger.exception("markdown_editor_create_share: storing the public share failed")
        return _public_editor_refusal('server_error', 500)
    if not stored or stored.get('token') != token:
        logger.error("markdown_editor_create_share: the stored public share could not be read back")
        return _public_editor_refusal('server_error', 500)

    # בלי ``token`` ובלי המפתח: שניהם פותחים את הקישור או מוחקים אותו
    emit_event('public_editor_share_created', severity='info', theme_id=theme_id, markdown_bytes=markdown_bytes)
    base_url = _webapp_base_url()
    response = jsonify({
        'ok': True,
        'share_url': base_url + url_for('public_shared_styled', token=token),
        'delete_url': f"{base_url}{url_for('markdown_editor')}#delete={token}.{delete_key}",
    })
    response.headers['Cache-Control'] = 'no-store'
    return response


#: תקרת הגוף של בקשת המחיקה (המזהה, בצורה של ``STYLED_SHARE_TOKEN_RE``) ושל בקשת המחיקה של אדמין (קישור שהודבק).
_PUBLIC_SHARE_DELETE_MAX_BODY_BYTES = 4096


@app.route('/api/markdown-editor/share/delete', methods=['POST'])
@traced("markdown_editor.share_delete")
def markdown_editor_delete_share():
    """מחיקה של קישור מהעורך הציבורי במפתח המחיקה שהיוצר קיבל (``delete_url`` של ``markdown_editor_create_share``).

    ``token`` בגוף, והמפתח בכותרת ``Authorization: Bearer <מפתח>`` — לא בכתובת ולא בגוף. את ``Authorization`` Sentry מסיר
    בעצמו כש-``send_default_pii`` כבוי (``SENSITIVE_ENV_KEYS`` ו-``_filter_headers`` ב-``integrations/_wsgi_common.py``, נקרא
    ב-sentry-sdk 2.42.1), והמנקה שלנו (``scrub_sentry_event``) מזהה סוד לפי צורה, ולא לפי שם של שדה ב-JSON. כך כשל במסד
    באמצע מחיקה לא שולח את המפתח ל-Sentry. מאז 25.12.2026 גם גוף הבקשה לא יוצא (``max_request_body_size`` ב-
    ``sentry_sdk.init``), והכותרת נשארה: היא לא תלויה בהגדרה של ספרייה אחרת. המחיקה מסננת לפי המזהה, ה-``origin``
    וה-hash של המפתח יחד, ובודקת ב-``deleted_count`` שבאמת נמחק מסמך; מפתח שגוי וקישור שכבר נמחק נענים אותו דבר
    (404). ``POST`` עם ``Content-Type`` של JSON, מאותה סיבה כמו ``api_revoke_styled_share``. מגבלת הקצב היא הגורפת:
    ניחוש של מפתח בן 256 ביט אינו אפשרי, והמגבלה רק שומרת על המסד.
    """
    if not request.is_json:
        return _public_editor_refusal('json_required', 415)
    request.max_content_length = _PUBLIC_SHARE_DELETE_MAX_BODY_BYTES
    try:
        body = request.get_json(silent=True)
    except RequestEntityTooLarge:
        return _public_editor_refusal('invalid_request', 400)
    token = body.get('token') if isinstance(body, dict) else None
    scheme, _space, key = (request.headers.get('Authorization') or '').partition(' ')
    if scheme != 'Bearer':
        key = None
    if not (
        isinstance(token, str) and isinstance(key, str)
        and STYLED_SHARE_TOKEN_RE.fullmatch(token) and STYLED_SHARE_TOKEN_RE.fullmatch(key)
    ):
        return _public_editor_refusal('invalid_request', 400)
    try:
        result = get_db()[STYLED_SHARES_COLLECTION].delete_one({
            'token': token,
            STYLED_SHARE_ORIGIN_FIELD: STYLED_SHARE_ORIGIN_PUBLIC_EDITOR,
            STYLED_SHARE_DELETE_KEY_HASH_FIELD: styled_share_delete_key_hash(key),
        })
    except Exception:
        logger.exception("markdown_editor_delete_share: delete failed")
        return _public_editor_refusal('server_error', 500)
    # ``delete_one`` אינו זורק כשלא נמצא מסמך — ``deleted_count`` הוא שאומר אם משהו נמחק
    if result.deleted_count != 1:
        return _public_editor_refusal('not_found', 404)
    emit_event('public_editor_share_deleted', severity='info')
    return jsonify({'ok': True})


# --- כלי ה-AI בעורך הציבורי -----------------------------------------------------------------------------------------
# פתוחים לכל גולש, גם בלי התחברות. מי שיש לו ``user_id`` ב-session נספר כמשתמש מחובר, וכל השאר — גם מי שהסשן שלו פג —
# כאורח. הכללים של הספירה ב-``services/editor_ai_quota.py``.


def _editor_ai_user_id() -> Optional[int]:
    user_id = session.get('user_id')
    return None if user_id is None else int(user_id)


def _editor_ai_db():
    """המסד לספירת המכסות, או ``None`` כשהוא לא זמין — גם כש-``get_db`` זורק על חיבור שנכשל, וגם כשאין מסד מוגדר."""
    if not MONGODB_URL:
        return None
    try:
        return get_db()
    except PyMongoError as exc:
        logger.warning("editor ai: the database is unreachable (%s)", type(exc).__name__)
        return None


def _editor_ai_quota(now: datetime) -> editor_ai_quota.Quota:
    """המכסה האישית של מי ששלח את הבקשה, בלי לספור. ``QuotaUnavailable`` — של משתמש מחובר בלבד: של אורח היא בעוגייה."""
    user_id = _editor_ai_user_id()
    if user_id is not None:
        return editor_ai_quota.user_quota(_editor_ai_db(), user_id, now)
    return editor_ai_quota.guest_quota(request.cookies.get(editor_ai_quota.GUEST_COOKIE_NAME), app.secret_key, now)


def _editor_tidy_page_context() -> Optional[Dict[str, Any]]:
    """מה שהתבנית של העורך צריכה ל"תעשה סדר", או ``None`` כשהכלי לא מוגדר בשרת והכפתור לא מוצג.

    ``quota`` הוא ``None`` לאדמין, שאין לו מכסה, וכשהמסד לא זמין — אז העמוד עולה כרגיל, והחלון מוצג בלי המספר."""
    if not editor_tidy.is_offered():
        return None
    quota = None
    if not _is_rate_limit_exempt_user():
        now = datetime.now(timezone.utc)
        try:
            quota = _editor_ai_quota(now).as_json(now)
        except editor_ai_quota.QuotaUnavailable:
            logger.warning("markdown_editor: the AI quota is unavailable; the page is rendered without it")
    return {
        'max_chars': editor_tidy.MAX_TEXT_CHARS,
        'user_limit': editor_ai_quota.USER_DAILY_LIMIT,
        'quota': quota,
    }


def _admit_editor_ai_call() -> None:
    """המכסות, רגע לפני קריאה למודל: ``EditorTidyError`` כשאין לקרוא לו. אדמין פטור, כמו מכל מגבלה באתר.

    המכסה האישית רק נקראת כאן — היא נספרת אחרי שהטקסט הוחלף, ב-``markdown_editor_count_ai_use``. התקרות של האורחים נספרות
    כאן, לכל קריאה. כשהמסד לא זמין מסרבים: אי אפשר לדעת כמה נשאר."""
    if _is_rate_limit_exempt_user():
        return
    now = datetime.now(timezone.utc)
    try:
        quota = _editor_ai_quota(now)
        if quota.remaining <= 0:
            raise editor_tidy.EditorTidyError('daily_quota_reached', 429, extra={'quota': quota.as_json(now)})
        if not quota.guest:
            return
        ceiling = editor_ai_quota.take_guest_call(
            _editor_ai_db(), visitor_network(request.headers), app.secret_key, now
        )
    except editor_ai_quota.QuotaUnavailable as exc:
        raise editor_tidy.EditorTidyError('quota_unavailable', 503) from exc
    if ceiling is not None:
        raise editor_tidy.EditorTidyError('guest_ceiling_reached', 429, detail=ceiling)


@app.route('/api/markdown-editor/tidy', methods=['POST'])
@traced("markdown_editor.tidy")
def markdown_editor_tidy():
    """"תעשה סדר" בעורך הציבורי: גוף ``{"text": ...}``, ותשובה עם אותו טקסט מסודר כמסמך Markdown, או ``unchanged`` כשאין מה
    לשנות. בלי התחברות, ובלי לשמור דבר.

    הלוגיקה, הקודים, האירוע והסדר של הבדיקות ב-``services/editor_tidy_service.py``; כאן רק מה שתלוי בבקשה. ``Content-Type``
    של JSON הוא חובה: טופס מאתר אחר לא יכול לשלוח אותו, ובקשת JSON מאתר אחר נעצרת ב-preflight — בלי זה אתר זר היה מבזבז
    את המכסות מהדפדפן של הגולש. ואחריו התקרה על הגוף, לפני שהוא נקרא.

    המגבלה הגורפת של Flask-Limiter חלה גם כאן. היא מה שעוצר משתמש מחובר שעוקף את הדפדפן ולא מדווח על שימוש.
    """
    hide_request_text()
    if not request.is_json:
        return _public_editor_refusal('json_required', 415)
    request.max_content_length = editor_tidy.MAX_BODY_BYTES
    try:
        body = request.get_json(silent=True)
    except RequestEntityTooLarge:
        return _public_editor_refusal('text_too_long', 413)
    if not isinstance(body, dict):
        return _public_editor_refusal('invalid_request', 400)
    try:
        document = editor_tidy.tidy(body.get('text'), _admit_editor_ai_call)
    except editor_tidy.EditorTidyError as exc:
        return jsonify(exc.payload()), exc.http_status
    response = jsonify({'ok': True, 'unchanged': True} if document is None
                       else {'ok': True, 'unchanged': False, 'text': document})
    response.headers['Cache-Control'] = 'no-store'
    return response


@app.route('/api/markdown-editor/ai-use', methods=['POST'])
@traced("markdown_editor.ai_use")
def markdown_editor_count_ai_use():
    """סופר שימוש אחד בכלי AI של העורך, ומחזיר את המכסה אחריו. הדפדפן קורא לו מיד אחרי שהטקסט הוחלף בעורך, בלי הטקסט.

    למשתמש מחובר — במסד; לאורח — בעוגייה חתומה, שנוצרת כאן בפעם הראשונה ולא בכניסה לעמוד. לאדמין אין מכסה (``null``).
    כשל של המסד הוא סירוב, והשימוש לא נספר. ``Content-Type`` של JSON הוא חובה, מאותה סיבה כמו ב-``markdown_editor_tidy``;
    הגוף עצמו לא נקרא."""
    if not request.is_json:
        return _public_editor_refusal('json_required', 415)
    if _is_rate_limit_exempt_user():
        return jsonify({'ok': True, 'quota': None})
    now = datetime.now(timezone.utc)
    user_id = _editor_ai_user_id()
    if user_id is not None:
        try:
            quota = editor_ai_quota.count_user_use(_editor_ai_db(), user_id, now)
        except editor_ai_quota.QuotaUnavailable:
            logger.warning("markdown_editor_count_ai_use: the use was not counted", exc_info=True)
            return _public_editor_refusal('quota_unavailable', 503)
        return jsonify({'ok': True, 'quota': quota.as_json(now)})
    quota = editor_ai_quota.count_guest_use(_editor_ai_quota(now))
    response = jsonify({'ok': True, 'quota': quota.as_json(now)})
    response.set_cookie(
        editor_ai_quota.GUEST_COOKIE_NAME,
        editor_ai_quota.dump_guest_cookie(quota, app.secret_key, now),
        max_age=editor_ai_quota.GUEST_COOKIE_MAX_AGE_SECONDS,
        secure=True,
        httponly=True,
        samesite='Lax',
    )
    return response


def _styled_share_token_from_link(value: str) -> str | None:
    """המזהה מתוך קישור לעמוד קישור מעוצב שהודבק בעמוד האדמין — או המזהה עצמו — ו-``None`` כשאין.

    הנתיב נבדק מול טבלת הראוטים של האפליקציה עצמה (``url_map``), ולא מול מחרוזת של הנתיב: כך אין עותק שני שלו, ושינוי
    שלו לא ישבור את המחיקה בשקט. שם השרת בקישור אינו נבדק — המזהה הוא מה שמזהה את הקישור.
    """
    candidate = value.strip()
    if STYLED_SHARE_TOKEN_RE.fullmatch(candidate):
        return candidate
    # קישור בלי ``https://`` (``example.com/shared/...``) — בלי הסכמה ``urlparse`` היה קורא את שם השרת כחלק מהנתיב
    try:
        path = urlparse(candidate if '://' in candidate else f'https://{candidate}').path
    except ValueError:
        # מארח פגום — סוגר מרובע שלא נסגר (``Invalid IPv6 URL`` ב-``urlsplit``, נמדד ב-Python 3.13): אין כאן קישור,
        # והקורא עונה ``invalid_link``
        return None
    try:
        endpoint, args = app.url_map.bind('localhost').match(path, method='GET')
    except HTTPException:
        # ``NotFound``, ``MethodNotAllowed`` ו-``RequestRedirect`` (לוכסן בסוף) — כולם ``HTTPException`` ב-Werkzeug 3.1.9
        return None
    token = args.get('token') if endpoint == 'public_shared_styled' else None
    return token if isinstance(token, str) and STYLED_SHARE_TOKEN_RE.fullmatch(token) else None


@app.route('/admin/styled-shares', methods=['GET'])
@admin_required
def admin_styled_shares():
    """עמוד אדמין למחיקה של קישור מעוצב שדווח — מהעורך הציבורי, או של משתמש מחובר: מדביקים את הקישור ומוחקים."""
    return render_template('admin_styled_shares.html')


@app.route('/admin/styled-shares/delete', methods=['POST'])
@admin_api_required
@traced("admin.styled_share_delete")
def admin_delete_styled_share():
    """מוחק קישור מעוצב לפי הקישור שהודבק (``_styled_share_token_from_link``), כל קישור באוסף.

    ``find_one_and_delete`` מחזיר את המסמך שנמחק, או ``None`` כשלא היה — ולכן ידוע גם אם נמחק משהו וגם מאיפה הוא נוצר,
    לאירוע הביקורת. ``Content-Type`` של JSON הוא חובה, כמו בשאר המחיקות.
    """
    if not request.is_json:
        return _public_editor_refusal('json_required', 415)
    request.max_content_length = _PUBLIC_SHARE_DELETE_MAX_BODY_BYTES
    try:
        body = request.get_json(silent=True)
    except RequestEntityTooLarge:
        return _public_editor_refusal('invalid_link', 400)
    link = body.get('link') if isinstance(body, dict) else None
    token = _styled_share_token_from_link(link) if isinstance(link, str) else None
    if token is None:
        return _public_editor_refusal('invalid_link', 400)
    try:
        deleted = get_db()[STYLED_SHARES_COLLECTION].find_one_and_delete(
            {'token': token}, projection={'_id': 0, STYLED_SHARE_ORIGIN_FIELD: 1},
        )
    except Exception:
        logger.exception("admin_delete_styled_share: delete failed")
        return _public_editor_refusal('server_error', 500)
    if deleted is None:
        return _public_editor_refusal('not_found', 404)
    origin = deleted.get(STYLED_SHARE_ORIGIN_FIELD)
    origin = origin if origin == STYLED_SHARE_ORIGIN_PUBLIC_EDITOR else 'file'
    # מי מחק — ה-``user_id`` המטושטש שכל שורה בבקשה נושאת (``bind_user_context``). מזהה מפורש כאן היה נרשם כמו שהוא
    emit_event('styled_share_admin_deleted', severity='warning', origin=origin)
    return jsonify({'ok': True, 'origin': origin})


#: הדפים הציבוריים שמופיעים ב-``sitemap.xml``, לפי שם ה-endpoint.
SITEMAP_ENDPOINTS = ('index', 'markdown_editor', 'gallery', 'about', 'explore', 'topic_doc')


@app.route('/robots.txt', methods=['GET'])
@_limiter_exempt()
def robots_txt():
    """``robots.txt`` לסורקים: הכול פתוח חוץ מ-``/api/``, והפניה ל-``sitemap.xml``.

    הסטטיקה לא חסומה בכוונה — גוגל צריך את ה-CSS וה-JS כדי לרנדר עמוד (הדוגמה ב-robots-txt-spec של Google
    Search Central). ``Sitemap:`` דורש כתובת מלאה (sitemaps.org, Google). פטור ממגבלת הקצב: סורק שולח הרבה
    בקשות מכתובת אחת, ובלי הפטור היה מקבל 429.
    """
    sitemap_url = _webapp_base_url() + url_for('sitemap_xml')
    body = f"User-agent: *\nDisallow: /api/\n\nSitemap: {sitemap_url}\n"
    return Response(body, mimetype='text/plain')


@app.route('/sitemap.xml', methods=['GET'])
@_limiter_exempt()
def sitemap_xml():
    """``sitemap.xml`` של הדפים הציבוריים (:data:`SITEMAP_ENDPOINTS`), לפי פרוטוקול sitemaps.org.

    כל ``<loc>`` הוא כתובת מלאה, עם escaping של ``& < > ' "`` כמו שהפרוטוקול דורש. פטור ממגבלת הקצב כמו
    ``robots.txt``.

    ב-``<url>`` של הגלריה יש ``<image:image>`` עם ``<image:loc>`` לכל צילום ב-``GALLERY_SLIDES``, לפי הסדר — הרחבת ה-image sitemap של גוגל (https://developers.google.com/search/docs/crawling-indexing/sitemaps/image-sitemaps). ב-HTML שהשרת שולח (``gallery.html``) יש ``<img>`` אחד, עם הצילום הראשון, ואת השאר ה-JS מחליף בדפדפן; גוגל מוצא תמונות לפי ה-``src`` של ``<img>``, וכאן הוא מקבל כתובת ישירה לכל צילום. הכתובת היא זו שבעמוד (:func:`static_url_by_content`). רק ``image:loc``: את ``image:caption``, ``image:title``, ``image:license`` ו-``image:geo_location`` גוגל הסיר ב-2022 (https://developers.google.com/search/blog/2022/05/spring-cleaning-sitemap-extensions), ואת התיאור של התמונה הוא לוקח מה-``alt`` ומהטקסט בעמוד.
    """
    from xml.sax.saxutils import escape as xml_escape

    def loc(url: str) -> str:
        return xml_escape(url, {"'": '&apos;', '"': '&quot;'})

    base_url = _webapp_base_url()
    page_images = {
        'gallery': [base_url + static_url_by_content('gallery/' + slide.image) for slide in GALLERY_SLIDES],
    }
    entries = ''.join(
        '<url><loc>{}</loc>{}</url>'.format(
            loc(base_url + url_for(endpoint)),
            ''.join(
                '<image:image><image:loc>{}</image:loc></image:image>'.format(loc(src))
                for src in page_images.get(endpoint, ())
            ),
        )
        for endpoint in SITEMAP_ENDPOINTS
    )
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
        ' xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">'
        f'{entries}</urlset>\n'
    )
    return Response(body, mimetype='application/xml')

# NOTE: Route migrated to auth_bp (webapp/routes/auth_routes.py)
# @app.route('/login')
def _legacy_login():
    """דף התחברות - LEGACY: use auth_bp.login instead"""
    return render_template('login.html', bot_username=BOT_USERNAME_CLEAN)

# NOTE: Route migrated to auth_bp (webapp/routes/auth_routes.py)
# @app.route('/auth/telegram', methods=['GET', 'POST'])
def _legacy_telegram_auth():
    """טיפול באימות Telegram"""
    auth_data = dict(request.args) if request.method == 'GET' else request.get_json()
    
    if not verify_telegram_auth(auth_data):
        return jsonify({'error': 'Invalid authentication'}), 401
    
    # שמירת נתוני המשתמש בסשן
    user_id = int(auth_data['id'])
    try:
        db = get_db()
    except Exception:
        db = None
    now_utc = datetime.now(timezone.utc)
    if db is not None:
        try:
            db.users.update_one(
                {'user_id': user_id},
                {
                    '$set': {
                        'user_id': user_id,
                        'first_name': auth_data.get('first_name', ''),
                        'last_name': auth_data.get('last_name', ''),
                        'username': auth_data.get('username', ''),
                        'photo_url': auth_data.get('photo_url', ''),
                        'updated_at': now_utc,
                    },
                    '$setOnInsert': {
                        'created_at': now_utc,
                    },
                },
                upsert=True,
            )
        except Exception:
            pass
        try:
            from database.collections_manager import CollectionsManager
            CollectionsManager(db).ensure_default_collections(user_id)
        except Exception:
            pass
    session['user_id'] = user_id
    session['user_data'] = {
        'id': user_id,
        'first_name': auth_data.get('first_name', ''),
        'last_name': auth_data.get('last_name', ''),
        'username': auth_data.get('username', ''),
        'photo_url': auth_data.get('photo_url', ''),
        'is_admin': is_admin(user_id),
        'is_premium': is_premium(user_id),
    }
    
    # הפוך את הסשן לקבוע לכל המשתמשים (30 יום)
    session.permanent = True
    
    # אפשר להוסיף כאן הגדרות נוספות לאדמינים בעתיד
    
    return redirect(url_for('dashboard.dashboard'))

# NOTE: Route migrated to auth_bp (webapp/routes/auth_routes.py)
# @app.route('/auth/token')
def _legacy_token_auth():
    """טיפול באימות עם טוקן מהבוט"""
    token = request.args.get('token')
    user_id = request.args.get('user_id')
    
    if not token or not user_id:
        return render_template('404.html'), 404
    
    try:
        db = get_db()
        # חיפוש הטוקן במסד נתונים
        token_doc = db.webapp_tokens.find_one({
            'token': token,
            'user_id': int(user_id)
        })
        
        if not token_doc:
            return render_template('login.html', 
                                 bot_username=BOT_USERNAME_CLEAN,
                                 error="קישור ההתחברות לא תקף או פג תוקפו")
        
        # בדיקת תוקף
        if token_doc['expires_at'] < datetime.now(timezone.utc):
            # מחיקת טוקן שפג תוקפו
            db.webapp_tokens.delete_one({'_id': token_doc['_id']})
            return render_template('login.html', 
                                 bot_username=BOT_USERNAME_CLEAN,
                                 error="קישור ההתחברות פג תוקף. אנא בקש קישור חדש מהבוט.")
        
        # מחיקת הטוקן לאחר שימוש (חד פעמי)
        db.webapp_tokens.delete_one({'_id': token_doc['_id']})
        
        # שליפת פרטי המשתמש
        now_utc = datetime.now(timezone.utc)
        user = db.users.find_one({'user_id': int(user_id)}) or {}
        try:
            db.users.update_one(
                {'user_id': int(user_id)},
                {
                    '$set': {
                        'user_id': int(user_id),
                        'first_name': user.get('first_name') or token_doc.get('first_name', ''),
                        'last_name': user.get('last_name') or token_doc.get('last_name', ''),
                        'username': token_doc.get('username', user.get('username', '')),
                        'photo_url': user.get('photo_url', ''),
                        'updated_at': now_utc,
                    },
                    '$setOnInsert': {
                        'created_at': now_utc,
                    },
                },
                upsert=True,
            )
        except Exception:
            pass
        try:
            from database.collections_manager import CollectionsManager
            CollectionsManager(db).ensure_default_collections(int(user_id))
        except Exception:
            pass
        
        # שמירת נתוני המשתמש בסשן
        user_id_int = int(user_id)
        session['user_id'] = user_id_int
        session['user_data'] = {
            'id': user_id_int,
            'first_name': user.get('first_name', token_doc.get('first_name', '')),
            'last_name': user.get('last_name', token_doc.get('last_name', '')),
            'username': token_doc.get('username', ''),
            'photo_url': user.get('photo_url', ''),
            'is_admin': is_admin(user_id_int),
            'is_premium': is_premium(user_id_int),
        }
        
        # הפוך את הסשן לקבוע לכל המשתמשים (30 יום)
        session.permanent = True

        # אפשר להוסיף כאן הגדרות נוספות לאדמינים בעתיד

        return redirect(url_for('dashboard.dashboard'))

    except Exception as e:
        logger.exception("Error in token auth")
        return render_template('login.html', 
                             bot_username=BOT_USERNAME_CLEAN,
                             error="שגיאה בהתחברות. אנא נסה שנית.")

# NOTE: Route migrated to auth_bp (webapp/routes/auth_routes.py)
# @app.route('/logout')
def _legacy_logout():
    """התנתקות - LEGACY: use auth_bp.logout instead"""
    try:
        token = request.cookies.get(REMEMBER_COOKIE_NAME)
        if token:
            try:
                db = get_db()
                db.remember_tokens.delete_one({'token': token})
            except Exception:
                pass
    except Exception:
        pass
    resp = redirect(url_for('index'))
    try:
        resp.delete_cookie(REMEMBER_COOKIE_NAME)
    except Exception:
        pass
    session.clear()
    return resp


_TIMELINE_GROUP_META: Dict[str, Dict[str, str]] = {
    'files': {'title': 'קבצים', 'icon': '📁', 'accent': 'timeline-accent-code'},
    'push': {'title': 'התראות פוש', 'icon': '📣', 'accent': 'timeline-accent-push'},
}
_TIMELINE_LIMITS = {'files': 12, 'push': 8}
_MIN_DT = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _normalize_dt(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except Exception:
            return None
    return None


def _format_relative(dt: Optional[datetime]) -> str:
    if not isinstance(dt, datetime):
        return "לא ידוע"
    try:
        return TimeUtils.format_relative_time(dt)
    except Exception:
        try:
            return format_datetime_display(dt)
        except Exception:
            return "לא ידוע"


def _format_calendar_hint(dt: Optional[datetime]) -> str:
    if not isinstance(dt, datetime):
        return ""
    try:
        localized = TimeUtils.to_israel_time(dt)
    except Exception:
        localized = dt
    return localized.strftime('%d/%m %H:%M')


def _finalize_events(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    finalized: List[Dict[str, Any]] = []
    for ev in items:
        cleaned = dict(ev)
        cleaned.pop('_dt', None)
        finalized.append(cleaned)
    return finalized


def _summarize_group(title: str, total_count: int, recent_count: int) -> str:
    if total_count <= 0:
        return f"אין פעילות {title.lower()} עדיין"
    if recent_count > 0:
        return f"{recent_count} פעולות {title.lower()} השבוע"
    return f"{total_count} פעולות אחרונות"


def _dashboard_note_title(note: Dict[str, Any]) -> str:
    """השם שבו הדשבורד מציג פתק — בכרטיס הפוש, בציר הזמן וב"פתקים אחרונים".

    ``sticky_notes_target.note_label``, אותה פונקציה של התראת הפוש וחלונית הפעמון: שם
    הפתק, ובלעדיו השורה הראשונה שלו. עד נובמבר 2026 כאן היה עותק משלו
    (``_extract_note_preview``) שלקח תמיד את השורה הראשונה, גם כשלפתק יש שם. מה שנשאר
    לדשבורד הוא רק הטקסט לפתק שאין בו כלום להציג.
    """
    return note_label(note) or "פתק ללא תוכן"


def _lookup_notes_map(db, user_id: int, note_ids: List[Any]) -> Dict[str, Dict[str, Any]]:
    note_ids_clean = [str(n) for n in (note_ids or []) if str(n).strip()]
    if not note_ids_clean:
        return {}
    object_ids: List[Any] = []
    plain_ids: List[str] = []
    for note_id in note_ids_clean:
        try:
            object_ids.append(ObjectId(note_id))
        except Exception:
            plain_ids.append(note_id)
    # ``NOTE_LABEL_FIELDS`` — השדות ש-``_dashboard_note_title`` קורא. עד נובמבר 2026 ההיטלה
    # לא כללה את ``title``, ולכן גם פונקציה שמכירה שמות לא הייתה מקבלת אותו מכאן.
    projection = {**NOTE_LABEL_FIELDS, 'file_id': 1, 'updated_at': 1, 'color': 1}
    results: Dict[str, Dict[str, Any]] = {}
    try:
        if object_ids:
            cursor = db.sticky_notes.find({'_id': {'$in': object_ids}, 'user_id': int(user_id)}, projection)
            for doc in cursor or []:
                results[str(doc.get('_id'))] = doc
    except Exception:
        # הפתקים חסרים במפה: ציר הזמן מציג "פתק ללא שם", וכרטיס הפוש מציג כאילו אין שליחה
        # אחרונה או תזכורת הבאה (``_note_summary`` מחזיר ``None`` לפתק שלא נמצא). עקבה
        # בלוג, כדי שכשל קריאה לא ייראה רק כמו פתק שנמחק.
        logger.warning("dashboard: notes lookup failed", exc_info=True)
    try:
        if plain_ids:
            cursor = db.sticky_notes.find({'_id': {'$in': plain_ids}, 'user_id': int(user_id)}, projection)
            for doc in cursor or []:
                results[str(doc.get('_id'))] = doc
    except Exception:
        logger.warning("dashboard: notes lookup by legacy id failed", exc_info=True)
    return results


def _lookup_files_map(db, user_id: int, file_ids: List[Any]) -> Dict[str, str]:
    """שמות הקבצים לפי ``file_id`` — לפתקים על קובץ שלא שמור בהם ``file_name``.

    שני מקרים כאלה: פתק ישן, ופתק על קובץ גדול — ``_resolve_scope`` ב-
    ``webapp/sticky_notes_api.py`` מחפש את השם רק ב-``code_snippets``, ולכן כשהפתק נוצר על
    קובץ גדול השם לא נמצא ולא נשמר בו. לכן החיפוש כאן בודק את ``code_snippets``, ואת מה שלא
    נמצא שם — ב-``large_files``, ושניהם רק בקבצים של ``user_id``. עד נובמבר 2026 הוא בדק רק
    את ``code_snippets`` ובלי ``user_id``, ופתק על קובץ גדול הוצג בדשבורד "ללא קובץ".

    שתי השאילתות בהיטלה של ``file_name`` בלבד: מסמך של קובץ גדול מחזיק את כל התוכן. מזהה
    שאינו ``ObjectId`` מדולג (``InvalidId`` — על מחרוזת זה הדבר היחיד ש-``ObjectId`` זורק),
    וקובץ בלי שם חסר במפה. **כשל של המסד עולה לקורא** (``PyMongoError``) ואינו נבלע כאן.
    """
    pending: Dict[str, Any] = {}
    for fid in file_ids or []:
        text = str(fid or '').strip()
        if not text or text in pending:
            continue
        try:
            pending[text] = ObjectId(text)
        except InvalidId:
            continue
    files: Dict[str, str] = {}
    uid = int(user_id)
    for coll in (getattr(db, 'code_snippets', None), getattr(db, 'large_files', None)):
        if coll is None or not pending:
            continue
        query = {'_id': {'$in': list(pending.values())}, 'user_id': uid}
        for doc in coll.find(query, {'file_name': 1}) or []:
            key = str(doc.get('_id'))
            name = doc.get('file_name')
            if isinstance(name, str) and name.strip():
                files[key] = name.strip()
            # נמצא — גם בלי שם. אין טעם לחפש אותו גם בקבצים הגדולים.
            pending.pop(key, None)
    return files


def _build_timeline_event(
    group: str,
    *,
    title: str,
    subtitle: str,
    dt: Any,
    # אמוג'י כמחרוזת, או Markup של אייקון מצויר עבור אירועי קבצים
    icon: Union[str, Markup],
    # שפת הקובץ, לאירועי קבצים בלבד. צד הלקוח בונה ממנה את האייקון
    # בעצמו כשהוא מוסיף שורות ב"טען עוד", ולכן אין צורך ב-HTML ב-JSON.
    icon_lang: Optional[str] = None,
    badge: Optional[str] = None,
    badge_variant: Optional[str] = None,
    href: Optional[str] = None,
    status: Optional[str] = None,
    meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    normalized_dt = _normalize_dt(dt)
    return {
        '_dt': normalized_dt,
        'group': group,
        'icon': icon,
        'icon_lang': icon_lang,
        'title': title,
        'subtitle': subtitle or '',
        'badge': badge,
        'badge_variant': badge_variant,
        'href': href,
        'status': status,
        'meta': meta or {},
        'timestamp': normalized_dt.isoformat() if normalized_dt else None,
        'relative_time': _format_relative(normalized_dt),
        'accent': _TIMELINE_GROUP_META.get(group, {}).get('accent', ''),
    }


#: השדות שאירוע קובץ בטיימליין קורא. ``code`` לעולם אינו נשלף לרשימה,
#: לפי כלל ה-Smart Projection ב-``CLAUDE.md``.
_TIMELINE_FILE_PROJECTION = {
    'file_name': 1,
    'programming_language': 1,
    'updated_at': 1,
    'created_at': 1,
    'version': 1,
    'description': 1,
}


def _timeline_recent_files_query(user_id: int, recent_cutoff: datetime,
                                 active_query: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """שאילתת הקבצים של שבעת הימים האחרונים.

    ה-``$or`` מכסה מסמכים ישנים שבהם ``updated_at`` חסר או ``None``,
    ואז נשענים על ``created_at``.
    """
    base = active_query or {'user_id': user_id, 'is_active': True}
    query = dict(base) if isinstance(base, dict) else {'user_id': user_id, 'is_active': True}
    query['$or'] = [
        {'updated_at': {'$gte': recent_cutoff}},
        {'updated_at': {'$exists': False}, 'created_at': {'$gte': recent_cutoff}},
        {'updated_at': None, 'created_at': {'$gte': recent_cutoff}},
    ]
    return query


def _aggregate_snippets(db, pipeline: List[Dict[str, Any]]):
    """``aggregate`` על ``code_snippets`` עם ``allowDiskUse``, ועם נפילה לאחור.

    ``allowDiskUse`` מיותר בשרת בתצורת ברירת מחדל (``allowDiskUseByDefault``
    הוא ``true``) אבל מגן על שרת שהוקשח עם ``false``. הנפילה לאחור על
    ``TypeError`` היא לסטאבים ולמוקים ש-``aggregate`` שלהם אינו מקבל את
    הפרמטר — אותה תאימות שכבר קיימת ב-``_aggregate_code_snippets``, וכאן
    היא מוגדרת פעם אחת במקום להישכף.
    """
    try:
        return db.code_snippets.aggregate(pipeline, allowDiskUse=True)
    except TypeError:
        return db.code_snippets.aggregate(pipeline)


def _timeline_latest_files(db, match: Dict[str, Any], *, skip: int = 0, limit: int) -> List[Dict[str, Any]]:
    """הגרסה האחרונה לכל שם קובץ, ולא מסמך גרסה לכל שורה.

    כל עריכה יוצרת מסמך חדש ב-``code_snippets``, ולכן ``find`` ישיר מציף
    את הפיד בשורה לכל גרסה. הקיבוץ הוא גם מה שהופך את ה-``skip`` לנכון:
    ה-offset שמגיע מהלקוח סופר **אירועים שהוצגו** — כלומר קבצים — ודילוג
    על אותו מספר מסמכי גרסה היה מחזיר את הגרסאות הישנות של אותו קובץ.
    """
    pipeline: List[Dict[str, Any]] = [
        {'$match': match},
        {'$project': dict(_TIMELINE_FILE_PROJECTION)},
        {'$sort': {'file_name': 1, 'version': -1}},
        {'$group': {'_id': '$file_name', 'latest': {'$first': '$$ROOT'}}},
        {'$replaceRoot': {'newRoot': '$latest'}},
        # מפתח מיון עם נפילה ל-``created_at``. ה-``$match`` מכליל קובץ
        # שאין לו ``updated_at`` (שניים מענפי ה-``$or``), אבל מונגו משווה
        # שדה חסר כאילו היה ``null``, ו-``null`` נמוך מ-``Date`` בסדר
        # ההשוואה של BSON — כך שקובץ כזה היה שוקע מתחת לכולם במיון יורד.
        # ``$ifNull`` מטפל בשני המקרים: הוא מתייחס לשדה חסר ול-undefined
        # כאל null. זה גם מה שהבנאי כבר עושה כדי להציג את התאריך.
        {'$addFields': {'_sort_at': {'$ifNull': ['$updated_at', '$created_at']}}},
        # שובר שוויון על ``_id``: ``$sort`` אינו יציב, ומסמכים עם מפתח מיון
        # זהה עלולים לחזור בסדר אחר בכל ריצה. עם ``$skip`` זה מתורגם
        # לשורות כפולות בדף אחד וחסרות בבא. זו גם המוסכמה המתועדת ב-
        # ``docs/database/cursor-pagination.rst``: מיון משני לפי ``_id``
        # באותו כיוון.
        {'$sort': {'_sort_at': -1, '_id': -1}},
    ]
    if skip:
        pipeline.append({'$skip': int(skip)})
    pipeline.append({'$limit': int(limit)})
    # ``allowDiskUse`` הוא מוסכמה בקובץ הזה. בשרת בתצורת ברירת מחדל הוא
    # מיותר — ``allowDiskUseByDefault`` הוא ``true`` — אבל הוא כן מגן על
    # שרת שהוקשח עם ``false``, ושם ``$group`` על היסטוריית גרסאות גדולה
    # היה נכשל.
    return list(_aggregate_snippets(db, pipeline) or [])


def _timeline_latest_files_page(db, match: Dict[str, Any], *, skip: int = 0,
                                limit: int) -> Tuple[List[Dict[str, Any]], bool]:
    """עמוד קבצים, ולצידו **עובדה** אם קיים עוד אחריו.

    שולף שורה אחת מעבר לעמוד ומחזיר רק את גודל העמוד; קיומה של השורה
    העודפת הוא התשובה. זה מחליף אומדן בעובדה: קודם הסקנו "יש עוד" מכך
    שהעמוד התמלא, ולכן מספר קבצים שהוא כפולה מדויקת של גודל העמוד הציג
    לחיצה נוספת שחוזרת ריקה.

    השורה העודפת נשלפת תמיד ולא רק כשהספירה נכשלה, כי היא גם מכריעה
    מרוץ: קובץ שנוסף בין הספירה לשליפה גורם לספירה לומר "אין עוד" בעוד
    שיש. הכיוון הזה הוא המזיק — הוא **מסתיר** מהמשתמש קבצים.
    """
    docs = _timeline_latest_files(db, match, skip=skip, limit=int(limit) + 1)
    return docs[: int(limit)], len(docs) > int(limit)


def _timeline_recent_files_count(db, match: Dict[str, Any]) -> Optional[int]:
    """כמה **קבצים** בטווח, לא כמה מסמכים.

    המונה הזה מזין את כפתור "טען עוד", ולכן הוא חייב להיספר באותה יחידה
    שבה נספרות השורות המוצגות.

    **החוזה:** ``None`` פירושו *לא הצלחנו לספור* — ולא "אפס קבצים".
    ההבחנה הזו נחוצה כי צד הלקוח מסיר את הכפתור כשהוא מקבל אפס
    (``dashboard.html``: ``parseInt(remaining || '0')`` ואז ``rem <= 0``),
    כך שכשל ספירה שנבלע לאפס היה מסתיר מהמשתמש קבצים שכן קיימים.
    הקוראים מחליטים מה לעשות עם ``None`` — ראו ``_timeline_more_files``.
    """
    try:
        rows = list(_aggregate_snippets(db, [
            {'$match': match},
            {'$group': {'_id': '$file_name'}},
            {'$count': 'n'},
        ]))
    except PyMongoError:
        # לא נבלע בשקט: הקורא צריך לדעת שהמספר אינו ידוע, ואנחנו צריכים
        # לדעת שזה קרה.
        logger.warning("timeline recent files count failed", exc_info=True)
        return None
    return int(rows[0].get('n', 0)) if rows else 0


def _timeline_more_files(counted: Optional[int], *, shown_total: int,
                         has_more: bool) -> int:
    """כמה קבצים נותרו מעבר למה שכבר הוצג.

    ``has_more`` מגיע מה-look-ahead ולכן הוא **עובדה** ולא אומדן: יש או
    אין שורה נוספת אחרי העמוד. כשהספירה ידועה היא נותנת מספר לתווית
    הכפתור, וכשאינה ידועה די בעובדה עצמה.

    ה-``max`` אינו קישוט: ספירה שאומרת "אין עוד" בזמן שה-look-ahead מצא
    שורה נוספת פירושה מרוץ (קובץ שנוסף בין שתי השאילתות), ואז עדיף
    להראות כפתור מיותר מאשר להסתיר קבצים.
    """
    from_lookahead = 1 if has_more else 0
    if counted is not None:
        return max(max(0, int(counted) - int(shown_total)), from_lookahead)
    return from_lookahead


def _build_file_timeline_event(doc: Dict[str, Any]) -> Dict[str, Any]:
    """אירוע טיימליין אחד עבור מסמך קובץ.

    מוגדר פעם אחת כי גם הטיימליין הראשי וגם ``/api/dashboard/activity/files``
    בונים את אותה שורה בדיוק; שני עותקים נפרדים כבר גרמו לכך ששינוי באחד
    לא הגיע לשני.
    """
    dt = doc.get('updated_at') or doc.get('created_at')
    version = doc.get('version') or 1
    action = "נוצר" if version == 1 else "עודכן"
    file_name = doc.get('file_name') or "ללא שם"
    language = resolve_file_language(doc.get('programming_language'), file_name)
    details: List[str] = []
    if doc.get('programming_language'):
        details.append(doc['programming_language'])
    elif language and language != 'text':
        details.append(language)
    if version:
        details.append(f"גרסה {version}")
    description = (doc.get('description') or "").strip()
    subtitle = description if description else (" · ".join(details) if details else "ללא פרטים נוספים")
    file_badge = doc.get('programming_language') or (language if language and language != 'text' else None)
    return _build_timeline_event(
        'files',
        title=f"{action} {file_name}",
        subtitle=subtitle,
        dt=dt,
        # אירוע קובץ בטיימליין מציג את שפת הקובץ, ולכן אייקון מצויר ולא
        # אמוג'י. שאר סוגי האירועים ממשיכים עם אמוג'י.
        icon=lang_icon(language, LANG_ICON_SIZES['timeline']),
        icon_lang=language,
        badge=file_badge,
        badge_variant='code',
        href=f"/file/{doc.get('_id')}",
        # ``action`` ו-``file_name`` בנפרד מ-``title``: הדשבורד בונה את השם כ-``<bdi>`` משלו (הפילטר ``file_name``
        # בתבנית, ``FileName.element`` ב"טען עוד"), כדי ששם עברי שנגמר בחלק לטיני יוצג עם הסיומת בקצה השמאלי.
        # ``title`` נשאר המחרוזת המלאה, מאותם שני ערכים.
        meta={'details': " · ".join(details), 'action': action, 'file_name': file_name},
    )


def _build_activity_timeline(db, user_id: int, active_query: Optional[Dict[str, Any]] = None, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    recent_cutoff = now - timedelta(days=7)
    events: Dict[str, List[Dict[str, Any]]] = {k: [] for k in _TIMELINE_GROUP_META}
    errors: List[str] = []
    # ``None`` = לא ידוע, ולא אפס. ראו ``_timeline_recent_files_count``.
    files_recent_total: Optional[int] = None
    files_has_more = False

    # Files activity
    try:
        # טווח 7 ימים: הכפתור "טען עוד" אמור להרחיב עד שבוע אחורה בלבד.
        file_query_recent = _timeline_recent_files_query(user_id, recent_cutoff, active_query)
        files_recent_total = _timeline_recent_files_count(db, file_query_recent)
        cursor, files_has_more = _timeline_latest_files_page(
            db, file_query_recent, limit=_TIMELINE_LIMITS['files'])
    except Exception:
        cursor = []
        errors.append('files')
    for doc in cursor or []:
        events['files'].append(_build_file_timeline_event(doc))

    # Push/reminder events
    push_docs: List[Dict[str, Any]] = []
    try:
        # בכוונה בלי ``active_reminder_filter()``: הטיימליין מציג היסטוריה, ותזכורת
        # שאושרה או נדחתה היא אירוע בדיוק כמו תזכורת שממתינה. שאר הקוראים —
        # הבועה, הכרטיס, השליחה — שואלים "מה פעיל", וזו שאלה אחרת.
        cursor = db.note_reminders.find(
            {'user_id': user_id},
            {'note_id': 1, 'status': 1, 'remind_at': 1, 'updated_at': 1, 'ack_at': 1, 'last_push_success_at': 1},
        ).sort('updated_at', DESCENDING).limit(_TIMELINE_LIMITS['push'])
        push_docs = list(cursor or [])
    except Exception:
        errors.append('push')
    note_ids = [doc.get('note_id') for doc in push_docs if doc.get('note_id')]
    notes_map = _lookup_notes_map(db, user_id, note_ids)
    for doc in push_docs:
        note_id = str(doc.get('note_id', ''))
        note_doc = notes_map.get(note_id)
        note_preview = _dashboard_note_title(note_doc) if note_doc else "פתק ללא שם"
        remind_at = _normalize_dt(doc.get('remind_at'))
        last_push = _normalize_dt(doc.get('last_push_success_at'))
        ack_at = _normalize_dt(doc.get('ack_at'))
        status = str(doc.get('status') or 'pending').lower()
        # ההשמות שלמטה מערבבות ``datetime`` עם ערך אופציונלי מהמסמך, ולכן
        # הטיפוס מוצהר. עד שלולאת הקבצים עברה לפונקציה משלה היא הייתה
        # ההשמה הראשונה כאן, ו-mypy הסיק ``Any`` במקרה.
        dt: Any
        if ack_at:
            badge, variant = "נסגר", "success"
            subtitle = "התזכורת טופלה"
            dt = ack_at
        elif last_push and (not remind_at or last_push >= remind_at):
            badge, variant = "נשלח", "success"
            subtitle = "התראה נשלחה"
            dt = last_push
        elif status == 'snoozed':
            badge, variant = "מושהה", "warning"
            subtitle = "נדחה על ידי המשתמש"
            dt = remind_at or doc.get('updated_at')
        elif remind_at and remind_at > now:
            badge, variant = "מתוכנן", "info"
            subtitle = f"תוזמן ל-{_format_calendar_hint(remind_at)}"
            dt = remind_at
        else:
            badge, variant = "ממתין", "warning"
            subtitle = "בהמתנה למשלוח"
            dt = remind_at or doc.get('updated_at')

        href = None
        file_id = note_doc.get('file_id') if note_doc else None
        if file_id:
            href = f"/file/{file_id}"

        events['push'].append(
            _build_timeline_event(
                'push',
                title=f"תזכורת לפתק {note_preview}",
                subtitle=subtitle,
                dt=dt,
                icon='📣',
                badge=badge,
                badge_variant=variant,
                href=href,
                status=status,
            )
        )

    # Sort groups and build summaries
    feed: List[Dict[str, Any]] = []
    filters: List[Dict[str, Any]] = [{'id': 'all', 'label': 'הכול', 'count': 0}]
    groups_payload: List[Dict[str, Any]] = []
    for group_id, meta in _TIMELINE_GROUP_META.items():
        sorted_items = sorted(events[group_id], key=lambda ev: ev.get('_dt') or _MIN_DT, reverse=True)
        events[group_id] = sorted_items
        feed.extend(sorted_items)
        recent_count = sum(1 for ev in sorted_items if isinstance(ev.get('_dt'), datetime) and ev['_dt'] >= recent_cutoff)
        group_payload: Dict[str, Any] = {
            'id': group_id,
            'title': meta['title'],
            'icon': meta['icon'],
            'summary': _summarize_group(meta['title'], len(sorted_items), recent_count),
            'events': _finalize_events(sorted_items),
        }
        if group_id == 'files':
            shown = len(sorted_items)
            remaining = _timeline_more_files(
                files_recent_total, shown_total=shown, has_more=files_has_more)
            # התבנית מחשבת ``total_recent - shown`` לתווית הכפתור, ולכן
            # היא צריכה מספר שלם. כשהספירה אינה ידועה אנחנו נותנים לה
            # ``shown + remaining`` — כלומר את מה שאנחנו כן יודעים.
            group_payload['total_recent'] = shown + remaining
            group_payload['shown'] = shown
            group_payload['has_more'] = bool(remaining > 0)
        groups_payload.append(group_payload)
        filters.append({'id': group_id, 'label': meta['title'], 'count': len(sorted_items)})

    feed_sorted = sorted(feed, key=lambda ev: ev.get('_dt') or _MIN_DT, reverse=True)
    filters[0]['count'] = len(feed_sorted)

    return {
        'groups': groups_payload,
        'feed': _finalize_events(feed_sorted[:30]),
        'filters': filters,
        'compact_limit': 5,
        'has_events': any(events[group] for group in events),
        'updated_at': now.isoformat(),
        'errors': errors,
    }


def _build_files_need_attention(
    db,
    user_id: int,
    max_items: int = 10,
    dismissed_ids: Optional[List[str]] = None
) -> Dict[str, Any]:
    """
    בונה נתונים עבור ווידג'ט "קבצים שדורשים טיפול": קבצים שחסר להם תיאור או תגיות.

    עד נובמבר 2026 הייתה בווידג'ט גם קבוצה שנייה, "לא עודכן זמן רב" (קבצים שלא עודכנו 60 יום), והיא הוסרה לפי
    בקשת המשתמש — ואיתה השאילתה והספירה שלה בכל טעינה של הדשבורד.

    Args:
        db: חיבור למסד הנתונים
        user_id: מזהה המשתמש
        max_items: מקסימום פריטים להצגה
        dismissed_ids: רשימת מזהים שהמשתמש דחה (להסתרה זמנית)

    Returns:
        מילון עם נתוני הווידג'ט
    """
    from database.repository import HEAVY_FIELDS_EXCLUDE_PROJECTION
    
    dismissed_ids = dismissed_ids or []
    dismissed_oids = []
    for did in dismissed_ids:
        try:
            dismissed_oids.append(ObjectId(did))
        except Exception:
            pass
    
    missing_metadata: List[Dict[str, Any]] = []
    result: Dict[str, Any] = {
        'missing_metadata': missing_metadata,
        'total_missing': 0,
        'shown_missing': 0,
        'has_items': False,
        'settings': {
            'max_items': max_items
        }
    }
    
    # === בסיס שאילתה משותף ===
    base_query: Dict[str, Any] = {
        'user_id': user_id,
        'is_active': True
    }
    
    # === Projection קל (בלי code/content) ===
    # משתמשים בהחרגת שדות כבדים בלבד כדי להימנע מערבוב inclusion/exclusion
    projection = dict(HEAVY_FIELDS_EXCLUDE_PROJECTION)

    def _latest_files_pipeline(match_extra: Optional[Dict[str, Any]], sort_after: Dict[str, int]) -> List[Dict[str, Any]]:
        pipeline = _latest_version_per_file_stages(base_query, non_empty_only=False)
        if dismissed_oids:
            pipeline.append({'$match': {'_id': {'$nin': dismissed_oids}}})
        if match_extra:
            pipeline.append({'$match': match_extra})
        pipeline.append({'$sort': sort_after})
        # ``projection`` נשאר גם אחרי שהבנאי כבר החריג את הכבדים: הוא זול
        # (המסמכים כאן כבר קלים) והוא החוזה של הפונקציה כלפי הקורא.
        pipeline.append({'$project': projection})
        return pipeline

    def _count_latest(match_extra: Optional[Dict[str, Any]]) -> Optional[int]:
        # רק סופר — אבל עדיין צריך את מסמך הגרסה האחרונה, כי הסינונים
        # שאחרי הקיבוץ (``dismissed_oids`` על ``_id``, ו-``match_extra`` על
        # ``description``/``tags``) חלים עליו ולא על כל גרסה.
        # ``$project {file_name: 1}`` היה מוחק בדיוק את השדות האלה, והספירה
        # הייתה יוצאת אפס.
        pipeline = _latest_version_per_file_stages(base_query, non_empty_only=False)
        if dismissed_oids:
            pipeline.append({'$match': {'_id': {'$nin': dismissed_oids}}})
        if match_extra:
            pipeline.append({'$match': match_extra})
        pipeline.append({'$count': 'count'})
        try:
            docs = list(db.code_snippets.aggregate(pipeline, allowDiskUse=True))
        except Exception:
            # **אפס ו"לא ידוע" הם לא אותו דבר.** קודם הוחזר כאן ``0``, והמשתמש
            # ראה "0 קבצים דורשים תשומת לב" — תשובה שנראית לגיטימית לגמרי אחרי
            # שהשאילתה נכשלה. ``None`` אומר "לא הצלחנו לספור", והתבנית מציגה
            # זאת במקום להציג נתון שגוי כעובדה.
            logger.warning("files_need_attention.count_failed", exc_info=True)
            return None
        if docs and isinstance(docs[0], dict):
            return int(docs[0].get('count') or 0)
        return 0
    
    # =====================================================
    # קבוצה 1: קבצים חסרי תיאור או תגיות
    # =====================================================
    # תנאי: description ריק/חסר או tags ריק/חסר
    missing_query = dict(base_query)
    missing_query['$or'] = [
        # תיאור חסר או ריק
        {'description': {'$exists': False}},
        {'description': None},
        {'description': ''},
        # תגיות חסרות או ריקות
        {'tags': {'$exists': False}},
        {'tags': None},
        {'tags': []},
    ]
    
    # ספירה כוללת (רק הגרסה האחרונה לכל קובץ)
    result['total_missing'] = _count_latest(missing_query)
    
    # שליפה מוגבלת (רק הגרסה האחרונה לכל קובץ)
    missing_pipeline = _latest_files_pipeline(missing_query, {'updated_at': -1})
    missing_docs = list(db.code_snippets.aggregate(
        missing_pipeline + [{'$limit': max_items}],
        allowDiskUse=True
    ))
    
    result['shown_missing'] = len(missing_docs)
    
    for doc in missing_docs:
        reasons = []
        desc = (doc.get('description') or '').strip()
        tags = doc.get('tags') or []
        
        if not desc:
            reasons.append('חסר תיאור')
        if not tags:
            reasons.append('חסרות תגיות')
        
        missing_metadata.append({
            'id': str(doc['_id']),
            'file_name': doc.get('file_name', ''),
            'language': doc.get('programming_language', 'text'),
            'icon': get_language_icon(doc.get('programming_language', '')),
            # התיאור **המלא**, כי הערך הזה הוא מה שחלון העריכה המהירה נפתח איתו. עד ינואר
            # 2027 נמסרו 100 התווים הראשונים, והחלון שמר אותם במקום התיאור.
            'description': desc,
            'tags': tags[:5],  # לתצוגה ברשימה בלבד
            'tags_full': tags,  # כל התגיות - לשימוש ב-quick edit
            'tags_count': len(tags),
            'updated_at': doc.get('updated_at'),
            'reasons': reasons,
            'reason_text': ' + '.join(reasons) if reasons else 'חסר מידע'
        })
    
    result['has_items'] = bool(result['missing_metadata'])
    
    return result


def _get_active_dismissals(db, user_id: int) -> List[str]:
    """
    שולף את רשימת ה-file_ids שהמשתמש דחה ועדיין לא פגו.
    
    Returns:
        רשימת מזהי קבצים (כ-strings)
    """
    from datetime import datetime, timezone
    
    now = datetime.now(timezone.utc)
    
    try:
        # שליפת כל הדחיות שעדיין בתוקף (כולל דחיות "לתמיד")
        dismissals = db.attention_dismissals.find(
            {
                'user_id': user_id,
                '$or': [
                    {'forever': True},
                    {'expires_at': {'$gt': now}}
                ]
            },
            {'file_id': 1}
        )
        
        return [str(d['file_id']) for d in dismissals if d.get('file_id')]
    except Exception as e:
        logger.warning(f"Failed to get dismissals for user {user_id}: {e}")
        return []


def _build_push_card(db, user_id: int, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    push_enabled = (os.getenv('PUSH_NOTIFICATIONS_ENABLED', 'true').strip().lower() in {'1', 'true', 'yes', 'on'})
    variants = [user_id, str(user_id)]

    try:
        subs_count = db.push_subscriptions.count_documents({'user_id': {'$in': variants}})
    except Exception:
        subs_count = 0

    last_subscribed = None
    if subs_count:
        try:
            cur = db.push_subscriptions.find({'user_id': {'$in': variants}}, {'updated_at': 1}).sort('updated_at', DESCENDING).limit(1)
            docs = list(cur or [])
            if docs:
                last_subscribed = _normalize_dt(docs[0].get('updated_at'))
        except Exception:
            last_subscribed = None

    try:
        # ``status`` לבדו ספר גם תזכורות שהמשתמש כבר ראה וסגר — וכיוון
        # ש-``reminders_ack`` לא נגע ב-``status``, זה היה **כל** המסמכים
        # באוסף. הכרטיס דיווח 23 "בהמתנה" בזמן שאף אחת לא המתינה.
        pending_count = db.note_reminders.count_documents(
            dict(active_reminder_filter(), user_id=user_id)
        )
    except Exception:
        # מאז #3430 אפס הוא גם הערך הבריא, ולכן כשל שמוצג כ-0 נראה בדיוק כמו
        # "הכול נקי". "לא ידוע" מפורש בכרטיס, ועקבה בלוג — כמו בשאר מסלולי
        # התזכורות.
        logger.warning("push card: pending reminders count failed", exc_info=True)
        pending_count = None

    last_push_doc = None
    try:
        cur = db.note_reminders.find(
            {'user_id': user_id, 'last_push_success_at': {'$ne': None}},
            {'note_id': 1, 'last_push_success_at': 1}
        ).sort('last_push_success_at', DESCENDING).limit(1)
        docs = list(cur or [])
        if docs:
            last_push_doc = docs[0]
    except Exception:
        last_push_doc = None

    next_reminder_doc = None
    try:
        cur = db.note_reminders.find(
            dict(active_reminder_filter(), user_id=user_id, remind_at={'$gte': now}),
            {'note_id': 1, 'remind_at': 1}
        ).sort('remind_at', 1).limit(1)
        docs = list(cur or [])
        if docs:
            next_reminder_doc = docs[0]
    except Exception:
        next_reminder_doc = None

    note_ids = []
    if last_push_doc and last_push_doc.get('note_id'):
        note_ids.append(last_push_doc['note_id'])
    if next_reminder_doc and next_reminder_doc.get('note_id'):
        note_ids.append(next_reminder_doc['note_id'])
    notes_map = _lookup_notes_map(db, user_id, note_ids)

    status_variant = 'success'
    if not push_enabled:
        status_text = "התראות הושבתו ברמת המערכת"
        status_variant = 'danger'
    elif subs_count <= 0:
        status_text = "עוד לא הופעל בדפדפן הזה"
        status_variant = 'warning'
    elif subs_count == 1:
        status_text = "מופעל בדפדפן אחד"
    else:
        status_text = f"מופעל ב-{subs_count} דפדפנים"

    def _note_summary(doc, *, prefer_future: bool = False):
        if not doc:
            return None
        note = notes_map.get(str(doc.get('note_id')))
        if not note:
            return None
        remind_dt = _normalize_dt(doc.get('remind_at'))
        push_dt = _normalize_dt(doc.get('last_push_success_at'))
        if prefer_future:
            timestamp = remind_dt or push_dt
            if remind_dt and remind_dt >= now:
                relative = _format_relative(remind_dt)
            elif remind_dt:
                relative = "ממתין לשליחה"
            else:
                relative = "לא ידוע"
        else:
            timestamp = push_dt or remind_dt
            relative = _format_relative(timestamp) if timestamp else "לא ידוע"
        return {
            'title': _dashboard_note_title(note),
            'relative_time': relative,
            'timestamp': timestamp.isoformat() if timestamp else None,
        }

    last_push = None
    if last_push_doc:
        last_push = _note_summary(last_push_doc)
    next_reminder = None
    if next_reminder_doc:
        next_reminder = _note_summary(next_reminder_doc, prefer_future=True)

    return {
        'feature_enabled': push_enabled,
        'subscriptions': subs_count,
        'status_text': status_text,
        'status_variant': status_variant,
        'last_subscription': _format_relative(last_subscribed) if last_subscribed else None,
        'pending_count': pending_count,
        'last_push': last_push,
        'next_reminder': next_reminder,
        'cta_href': '/settings#push',
        'cta_label': 'נהל התראות',
    }


#: המילה שלפני שם הלוח בשורת המיקום של "פתקים אחרונים": "לוח רעיונות". שם שכבר נפתח
#: במילה הזו — כמו "לוח עבודה", השם של לוח ברירת המחדל (``note_boards.DEFAULT_BOARD_NAME``) —
#: מוצג כמו שהוא, בלי "לוח לוח עבודה".
_BOARD_LOCATION_WORD = 'לוח'


def _board_location_label(name: Any) -> str:
    """שורת המיקום של פתק לוח: שם הלוח, עם "לוח" לפניו אם השם לא נפתח בה. בלי שם — "לוח"."""
    words = str(name or '').split()
    if not words:
        return _BOARD_LOCATION_WORD
    if words[0] == _BOARD_LOCATION_WORD:
        return ' '.join(words)
    return ' '.join([_BOARD_LOCATION_WORD, *words])


def _dashboard_note_location(
    ref: Dict[str, Any], board_names: Dict[str, str], file_names: Dict[str, str]
) -> str:
    """איפה הפתק יושב, בשורה שמתחת לשם שלו בכרטיס "פתקים אחרונים".

    ``ref`` הוא ``sticky_notes_target.note_target_ref`` של הפתק — אותה הכרעה של הקישור הקבוע
    (``webapp/boards_ui.note_permalink``), ולכן השורה מתארת את המקום שהקישור פותח. עד נובמבר
    2026 הכרטיס הכיר רק פתקים על קובץ, וכל פתק אחר — לוח, ריפו, ארכיון — הוצג "ללא קובץ".

    * לוח — שם הלוח (:func:`_board_location_label`), מ-``board_names``.
    * קובץ — השם ששמור בפתק, שהוא גם השם שהקישור פותח את הגרסה האחרונה שלו
      (``_note_file_target``). פתק בלי שם שמור — מ-``file_names`` (:func:`_lookup_files_map`).
    * קובץ בריפו — ``ריפו: <ריפו>/<נתיב>``.
    * מסמך בלי יעד תקין (``"unknown"``) — "מיקום לא ידוע", ולא ניחוש.

    **אין כאן ענף לארכיון, כי פתק ארכיון אינו מגיע לכרטיס** — :func:`_build_notes_snapshot` שולף
    ב-``active_notes_filter``. עד נובמבר 2026 הכרטיס הציג גם אותם, עם השורה "ארכיון".
    """
    kind = ref.get('target')
    if kind == 'board':
        return _board_location_label(board_names.get(str(ref.get('board_id') or '')))
    if kind == 'file':
        return ref.get('file_name') or file_names.get(str(ref.get('file_id') or '')) or 'קובץ'
    if kind == 'repo':
        return f"ריפו: {ref.get('repo_name')}/{ref.get('repo_path')}"
    return 'מיקום לא ידוע'


#: השדות שהכרטיס קורא מכל פתק: מה שהשם שלו צריך (``NOTE_LABEL_FIELDS``), שדות היעד של כל
#: הסוגים — נגזרים מ-``TARGET_FIELDS``, כדי שסוג יעד שיתווסף ייכנס מעצמו ולא ייפול ל"מיקום לא
#: ידוע" — וזמן העדכון.
_NOTES_SNAPSHOT_PROJECTION: Dict[str, int] = {
    **NOTE_LABEL_FIELDS,
    **{field: 1 for fields in TARGET_FIELDS.values() for field in fields},
    'updated_at': 1,
}


def _build_notes_snapshot(db, user_id: int, limit: int = 10) -> Dict[str, Any]:
    """כרטיס "פתקים אחרונים": הפתקים שעודכנו לאחרונה — לכל אחד שם, מיקום, זמן וקישור.

    "עודכנו" לפי ``updated_at``, שזז רק כשהתוכן או השם משתנים (``sticky_notes_target.NOTE_EDIT_FIELDS``):
    פתק שרק נפתח ממזעור, הוזז או נצבע אינו קופץ לראש הכרטיס.

    **רק פתקים שאינם בארכיון** — ``sticky_notes_target.active_notes_filter``, הפילטר שסופר את תקרת
    הפתקים ושמסתיר את הארכיון בחיפוש, ולא נוסח משלו. פתק שהועבר לארכיון עזב את הלוח או הקובץ שלו,
    ומקומו בעמוד הארכיון. עד נובמבר 2026 הכרטיס שלף ``{'user_id': ...}``, ופתק ארכיון הופיע בו עם
    השורה "ארכיון". הצורה — שני שוויונות ומיון ב-``updated_at`` עם תקרה — היא של חיפוש הפתקים, ולה
    נבנה ``user_archived_updated_idx`` (``webapp/sticky_notes_api._QUERY_INDEX_SPECS``).

    **שלוש שאילתות לכל היותר, ולא אחת לכל פתק:** הפתקים, שמות הלוחות שלהם
    (``note_boards.board_names_by_id``), ושמות הקבצים רק לפתקים על קובץ שאין בהם שם שמור
    (:func:`_lookup_files_map`).

    הקישור הוא הקישור הקבוע ``/note/<id>``: ``webapp/boards_ui.note_permalink`` מחליט לאן
    לפתוח, לפי סוג הפתק. עד נובמבר 2026 היה כאן רק "פתח קובץ" לפתקים על קובץ, ל-``/file/``
    של הגרסה שעליה הפתק נוצר. ובאותו שינוי הוסרה השורה "ועוד N פתקים ממתינים", יחד עם
    הספירה שמאחוריה: היא ספרה את כל הפתקים של המשתמש, ולא פתקים שממתינים למשהו.

    כשל בקריאת שמות הלוחות או הקבצים (``PyMongoError``) נרשם בלוג, והשורה מוצגת בלי השם.
    """
    try:
        cursor = db.sticky_notes.find(
            active_notes_filter(user_id), _NOTES_SNAPSHOT_PROJECTION
        ).sort('updated_at', DESCENDING).limit(limit)
        note_docs = list(cursor or [])
    except PyMongoError:
        # הכרטיס מוצג ריק. עקבה בלוג, כדי שכשל קריאה לא ייראה רק כמו משתמש בלי פתקים.
        logger.warning("dashboard: recent notes lookup failed", exc_info=True)
        note_docs = []

    refs = [note_target_ref(note) for note in note_docs]
    board_names: Dict[str, str] = {}
    board_ids = [ref.get('board_id') for ref in refs if ref.get('target') == 'board']
    if board_ids:
        try:
            board_names = board_names_by_id(db.note_boards, int(user_id), board_ids)
        except PyMongoError:
            logger.warning("dashboard: board names lookup failed", exc_info=True)
    file_names: Dict[str, str] = {}
    unnamed_file_ids = [
        ref.get('file_id') for ref in refs if ref.get('target') == 'file' and not ref.get('file_name')
    ]
    if unnamed_file_ids:
        try:
            file_names = _lookup_files_map(db, int(user_id), unnamed_file_ids)
        except PyMongoError:
            logger.warning("dashboard: file names lookup failed", exc_info=True)

    notes_payload: List[Dict[str, Any]] = []
    for note, ref in zip(note_docs, refs):
        dt = _normalize_dt(note.get('updated_at'))
        note_id = str(note.get('_id'))
        notes_payload.append({
            'id': note_id,
            'title': _dashboard_note_title(note),
            'location': _dashboard_note_location(ref, board_names, file_names),
            # הסוג של ``location`` (``note_target_ref``: ``file`` / ``board`` / ``repo`` / ``unknown`` — ארכיון אינו מגיע לכאן) —
            # בפתק על קובץ הכרטיס בונה את השם בפילטר ``file_name``, וכל מיקום אחר נשאר טקסט.
            'location_kind': ref.get('target'),
            'url': f"/note/{url_quote(note_id, safe='')}",
            'timestamp': dt.isoformat() if dt else None,
            'relative_time': _format_relative(dt),
        })

    return {
        'notes': notes_payload,
        'has_notes': bool(notes_payload),
    }


# נתיב לקובץ whats_new
_WHATS_NEW_PATH = Path(__file__).parent.parent / 'config' / 'whats_new.yaml'

# Cache לטעינת whats_new עם TTL
_whats_new_cache: Dict[str, Any] = {}
_whats_new_cache_time: float = 0
_whats_new_cache_lock = threading.Lock()
_WHATS_NEW_CACHE_TTL = 300  # 5 דקות


def _load_whats_new_cached() -> List[Dict[str, Any]]:
    """טוען את כל הפיצ'רים מקובץ YAML (עם cache)"""
    global _whats_new_cache, _whats_new_cache_time
    
    now = time.time()
    
    # בדיקת cache (בנעילה)
    with _whats_new_cache_lock:
        if _whats_new_cache and (now - _whats_new_cache_time) < _WHATS_NEW_CACHE_TTL:
            return _whats_new_cache.get('features', [])
    
    try:
        if not _WHATS_NEW_PATH.exists():
            return []
        
        with open(_WHATS_NEW_PATH, 'r', encoding='utf-8') as f:
            data = yaml.safe_load(f)
        
        features = data.get('features', []) if data else []
        
        # עיבוד הנתונים
        processed_features = []
        for feat in features:
            if not isinstance(feat, dict):
                continue
            
            title = feat.get('title', '')
            if not title:
                continue
            
            # עיבוד תאריך
            date_str = feat.get('date', '')
            relative_time = ''
            feat_date = None
            if date_str:
                try:
                    feat_date = datetime.strptime(str(date_str), '%Y-%m-%d').replace(tzinfo=timezone.utc)
                    relative_time = _format_relative(feat_date)
                except (ValueError, TypeError):
                    relative_time = str(date_str)
            
            processed_features.append({
                'title': title,
                'description': feat.get('description', ''),
                'icon': feat.get('icon', '✨'),
                'date': date_str,
                'date_obj': feat_date,
                'relative_time': relative_time,
                'link': feat.get('link'),
                'badge': feat.get('badge'),
            })
        
        # שמירה ב-cache (בנעילה)
        with _whats_new_cache_lock:
            _whats_new_cache = {'features': processed_features}
            _whats_new_cache_time = now
        
        return processed_features
        
    except Exception as e:
        logger.warning(f"Failed to load whats_new.yaml: {e}")
        return []


def _load_whats_new(limit: int = 5, offset: int = 0, max_days: int = 180) -> Dict[str, Any]:
    """טוען פיצ'רים חדשים עם תמיכה ב-pagination והגבלת ימים"""
    all_features = _load_whats_new_cached()
    
    # סינון לפי תאריך (רק פיצ'רים מהימים האחרונים)
    cutoff_date = datetime.now(timezone.utc) - timedelta(days=max_days)
    filtered_features = []
    for feat in all_features:
        feat_date = feat.get('date_obj')
        # אם אין תאריך או התאריך בטווח - כולל
        if feat_date is None or feat_date >= cutoff_date:
            # הסר את date_obj מהתוצאה (לא צריך ב-template)
            clean_feat = {k: v for k, v in feat.items() if k != 'date_obj'}
            filtered_features.append(clean_feat)
    
    total = len(filtered_features)
    features_slice = filtered_features[offset:offset + limit]
    next_offset = offset + len(features_slice)
    remaining = max(0, total - next_offset)
    
    return {
        'features': features_slice,
        'has_features': bool(features_slice),
        'total': total,
        'offset': offset,
        'next_offset': next_offset,
        'remaining': remaining,
        'has_more': remaining > 0,
    }


# NOTE: Route migrated to dashboard_bp (webapp/routes/dashboard_routes.py)
# @app.route('/dashboard')
# @login_required
def _legacy_dashboard():
    """דשבורד עם סטטיסטיקות - LEGACY: use dashboard_bp.dashboard instead"""
    try:
        db = get_db()
        user_id = session['user_id']

        # בדיקה אם המשתמש אדמין (סטטוס אפקטיבי)
        actual_is_admin = False
        try:
            actual_is_admin = bool(is_admin(int(user_id)))
        except Exception:
            actual_is_admin = False
        if is_impersonating_safe():
            user_is_admin = False
        else:
            user_is_admin = actual_is_admin
        
        # שליפת סטטיסטיקות - רק קבצים פעילים
        active_query = {
            'user_id': user_id,
            'is_active': True
        }
        total_files = db.code_snippets.count_documents(active_query)
        
        # חישוב נפח כולל
        pipeline = [
            {'$match': {
                'user_id': user_id,
                'is_active': True
            }},
            {'$project': {
                'code_size': {
                    '$cond': {
                        'if': {'$and': [
                            {'$ne': ['$code', None]},
                            {'$eq': [{'$type': '$code'}, 'string']}
                        ]},
                        'then': {'$strLenBytes': '$code'},
                        'else': 0
                    }
                }
            }},
            {'$group': {
                '_id': None,
                'total_size': {'$sum': '$code_size'}
            }}
        ]
        size_result = list(db.code_snippets.aggregate(pipeline))
        total_size = size_result[0]['total_size'] if size_result else 0
        
        # שפות פופולריות
        languages_pipeline = [
            {'$match': {
                'user_id': user_id,
                'is_active': True
            }},
            {'$group': {
                '_id': '$programming_language',
                'count': {'$sum': 1}
            }},
            {'$sort': {'count': -1}},
            {'$limit': 5}
        ]
        top_languages = list(db.code_snippets.aggregate(languages_pipeline))
        
        # פעילות אחרונה
        recent_files = list(db.code_snippets.find(
            {
                'user_id': user_id,
                'is_active': True
            },
            {'file_name': 1, 'programming_language': 1, 'created_at': 1}
        ).sort('created_at', DESCENDING).limit(5))
        
        # עיבוד הנתונים לתצוגה
        for file in recent_files:
            file['_id'] = str(file['_id'])
            language = resolve_file_language(file.get('programming_language'), file.get('file_name', ''))
            file['language'] = language
            file['icon'] = get_language_icon(language)
            if 'created_at' in file:
                file['created_at_formatted'] = format_datetime_display(file['created_at'])
        
        stats = {
            'total_files': total_files,
            'total_size': format_file_size(total_size),
            'top_languages': [
                {
                    'name': lang['_id'] or 'לא מוגדר',
                    'count': lang['count'],
                    'icon': get_language_icon(lang['_id'] or '')
                }
                for lang in top_languages
            ],
            'recent_files': recent_files
        }

        # 📌 קבצים נעוצים לדשבורד
        pinned_files = []
        max_pinned = 8
        try:
            from database.manager import get_pinned_files as _get_pinned_files, MAX_PINNED_FILES
            pin_manager = SimpleNamespace(collection=db.code_snippets)
            pinned_files = _get_pinned_files(pin_manager, user_id)
            max_pinned = MAX_PINNED_FILES
        except Exception:
            pinned_files = []
        pinned_data = []
        for p in pinned_files:
            pinned_data.append({
                "id": str(p.get("_id", "")),
                "file_name": p.get("file_name", ""),
                "language": p.get("programming_language", ""),
                "icon": get_language_icon(p.get("programming_language", "")),
                "tags": (p.get("tags") or [])[:3],
                "description": (p.get("description", "") or "")[:50],
                "lines": p.get("lines_count", 0)
            })

        # ========== חדש: קבצים מהקומיט האחרון (אדמין בלבד) ==========
        last_commit = None
        if user_is_admin:
            try:
                repo_name = os.getenv("REPO_NAME", "CodeBot")
                git_service = get_mirror_service()

                if git_service.mirror_exists(repo_name):
                    last_commit = git_service.get_last_commit_info(repo_name)

                    # הוספת מידע נוסף מה-DB
                    if last_commit:
                        metadata = db.repo_metadata.find_one({"repo_name": repo_name})
                        if metadata:
                            last_commit["sync_time"] = metadata.get("last_sync_time")
                            last_commit["sync_status"] = metadata.get("sync_status", "unknown")
                        try:
                            raw_date = str(last_commit.get("date") or "").strip()
                        except Exception:
                            raw_date = ""
                        if raw_date:
                            local_dt = None
                            try:
                                normalized = raw_date.replace("Z", "+00:00")
                                local_dt = TimeUtils.to_israel_time(datetime.fromisoformat(normalized))
                            except Exception:
                                local_dt = None
                            if local_dt is not None:
                                last_commit["date_israel"] = local_dt
                                last_commit["date_israel_str"] = local_dt.strftime("%d/%m/%Y %H:%M")
            except Exception as e:
                logger.warning(f"Failed to get last commit info: {e}")
                last_commit = None
        # ================================================================
        
        activity_timeline = _build_activity_timeline(db, user_id, active_query)
        push_card = _build_push_card(db, user_id)
        notes_snapshot = _build_notes_snapshot(db, user_id)
        whats_new = _load_whats_new(limit=5)
        
        # === ווידג'ט: קבצים שדורשים טיפול ===
        # שליפת דחיות פעילות
        dismissed_ids = _get_active_dismissals(db, user_id)
        
        # בניית נתוני הווידג'ט
        files_need_attention = _build_files_need_attention(
            db,
            user_id,
            max_items=10,
            dismissed_ids=dismissed_ids
        )

        return render_template('dashboard.html',
                             user=session['user_data'],
                             stats=stats,
                             activity_timeline=activity_timeline,
                             push_card=push_card,
                             notes_snapshot=notes_snapshot,
                             whats_new=whats_new,
                             files_need_attention=files_need_attention,
                             bot_username=BOT_USERNAME_CLEAN,
                             pinned_files=pinned_data,
                             max_pinned=max_pinned,
                             # חדש:
                             user_is_admin=user_is_admin,
                             last_commit=last_commit,
                             repo_name=os.getenv("REPO_NAME", "CodeBot"))
                             
    except Exception as e:
        logger.exception("Error in dashboard")
        import traceback
        traceback.print_exc()
        # נסה להציג דשבורד ריק במקרה של שגיאה
        fallback_timeline = {
            'groups': [],
            'feed': [],
            'filters': [{'id': 'all', 'label': 'הכול', 'count': 0}],
            'compact_limit': 5,
            'has_events': False,
            'updated_at': datetime.now(timezone.utc).isoformat()
        }
        fallback_card = {'feature_enabled': False, 'subscriptions': 0, 'status_text': "לא זמין", 'status_variant': 'danger', 'pending_count': 0, 'last_push': None, 'next_reminder': None, 'cta_href': '/settings#push', 'cta_label': 'נהל התראות'}
        fallback_notes = {'notes': [], 'has_notes': False}
        fallback_attention = {
            'missing_metadata': [],
            'total_missing': 0,
            'shown_missing': 0,
            'has_items': False,
            'settings': {
                'max_items': 10
            }
        }

        return render_template('dashboard.html',
                             user=session.get('user_data', {}),
                             stats={
                                 'total_files': 0,
                                 'total_size': '0 B',
                                 'top_languages': [],
                                 'recent_files': []
                             },
                             pinned_files=[],
                             max_pinned=8,
                             activity_timeline=fallback_timeline,
                             push_card=fallback_card,
                             notes_snapshot=fallback_notes,
                             whats_new={'features': [], 'has_features': False, 'total': 0},
                             files_need_attention=fallback_attention,
                             error="אירעה שגיאה בטעינת הנתונים. אנא נסה שוב.",
                             bot_username=BOT_USERNAME_CLEAN,
                             user_is_admin=False,
                             last_commit=None,
                             repo_name=os.getenv("REPO_NAME", "CodeBot"))

@app.route('/files')
@app.route('/files', endpoint='files_page')
@login_required
@traced("files.list")
def files():
    """רשימת כל הקבצים של המשתמש"""
    db = get_db()
    user_id = session['user_id']
    logger.info(
        "FILES_HANDLER_ENTERED build=%s host=%s pid=%s request_id=%s",
        _STATIC_VERSION,
        socket.gethostname(),
        os.getpid(),
        getattr(g, "request_id", None),
    )
    # --- Cache: בדיקת HTML שמור לפי משתמש ופרמטרים ---
    should_cache = getattr(cache, 'is_enabled', False)
    
    # פרמטרים לחיפוש ומיון
    search_query = request.args.get('q', '')
    language_filter = request.args.get('lang', '')
    category_filter = request.args.get('category', '')
    # ברירת מחדל: חדש ביותר (ולא "ישן ביותר") — עבור "כל הקבצים", "קבצים גדולים", "שאר הקבצים"
    raw_sort = (request.args.get('sort') or '').strip()
    sort_by = raw_sort or '-created_at'
    repo_name = request.args.get('repo', '').strip()
    page = int(request.args.get('page', 1))
    cursor_token = (request.args.get('cursor') or '').strip()
    per_page = 20


    # החלת ברירות מחדל למיון לפני בניית מפתח הקאש
    try:
        # קטגוריית "נפתחו לאחרונה": לפי זמן פתיחה אחרון אם לא סופק מיון במפורש
        if (category_filter or '').strip().lower() == 'recent' and not raw_sort:
            sort_by = '-last_opened_at'
    except Exception:
        pass
    try:
        # קטגוריית "מועדפים": לפי זמן הוספה למועדפים (חדש -> ישן) אם לא סופק מיון במפורש
        if (category_filter or '').strip().lower() == 'favorites' and not raw_sort:
            sort_by = '-favorited_at'
    except Exception:
        pass
    # התצוגה המצומצמת נקראת **לפני** בדיקת הקאש, כי היא חלק מהמפתח שלו.
    files_compact_view = _resolve_files_compact_view(user_id)

    # הכנת מפתח Cache ייחודי לפרמטרים
    #
    # **הדגל בתחילית ולא בתוך** ``_params``\\ **, וזה לא סגנון.** העמוד הזה
    # שומר את ה-HTML המרונדר, ושתי התצוגות מייצרות HTML שונה. אילו הדגל היה
    # רק בתוך ``_params``, ענף ה-``except`` שמתחתיו — שנופל למפתח קבוע אחד —
    # היה מגיש לשתיהן את אותו HTML. בתחילית שני המסלולים מבדילים.
    #
    # ולמה בכלל במפתח ולא בביטול קאש בעת שינוי ההעדפה: מפתח שמתאר את התוכן
    # אינו צריך פעולה שיכולה להיכשל. ``delete_pattern`` שמחזיר 0 בלי בדיקה
    # הוא דפוס שכבר עלה בריפו הזה (ראו K11 ב-``CLAUDE.md``). ומה שכן מוחק את
    # ``web:files:user:*`` — ``CacheManager.invalidate_user_cache`` (דרך התבנית
    # ``*:user:<id>:*``) ו-``invalidate_file_related`` — אינו נקרא משינוי העדפת
    # תצוגה (``api_ui_prefs``). התקדים לצורה הזו הוא
    # ``_note_fonts_etag_key``, שנוצר בדיוק כדי שהעדפה שמרונדרת לתוך ה-HTML
    # תיכנס לוולידטור ולמפתח.
    _compact_tag = 'c' if files_compact_view else 'f'
    # **וגם גופן הפתקים, מאותה סיבה בדיוק.** העמוד כולל את ``_note_fonts_head.html``
    # בשביל הפתק שנפתח מעל הכרטיסים הנעוצים, כלומר כתב היד וגודל הטקסט מרונדרים לתוך
    # ה-HTML ששומרים כאן. בלי המפתח הזה, שינוי ההגדרה היה מוגש עם הדגל הישן עד שה-TTL
    # פוקע. מסמך המשתמש נשלף רק כשה-cookies אינם מכריעים.
    #
    # **ודרך ``_request_user_doc`` — אותו מסמך שהרינדור קורא.** ``inject_globals`` מרנדר את
    # ההעדפה מהמסמך של הבקשה; שליפה נפרדת כאן הייתה שאילתה שנייה בכל cache miss, ושינוי
    # העדפה בין שתי השליפות היה שומר HTML של מסמך אחד תחת מפתח של מסמך אחר. הפונקציה גם
    # מכסה את ``get_db()`` שמחזיר ``None`` בחלון הצינון שלו — בלי זה ``.users`` זרק
    # ``AttributeError``, ועמוד שיכול היה לצאת מהקאש נפל ב-500. שליפה שלא הצליחה (``None``)
    # היא ברירות המחדל (``{}``) — בדיוק מה ש-``inject_globals`` מרנדר באותו מצב.
    _fonts_user_doc = None
    if user_id and _etag_needs_user_doc():
        _fonts_user_doc = _request_user_doc(user_id) or {}
    _fonts_tag = _note_fonts_etag_key(user_id, user_doc=_fonts_user_doc)
    try:
        _params = {
            'q': search_query,
            'lang': language_filter,
            'category': category_filter,
            'sort': sort_by,
            'repo': repo_name,
            'page': page,
            'cursor': (cursor_token[:32] if cursor_token else ''),
        }
        _raw = json.dumps(_params, sort_keys=True, ensure_ascii=False)
        _hash = hashlib.sha256(_raw.encode('utf-8')).hexdigest()[:24]
        files_cache_key = f"web:files:user:{user_id}:{_compact_tag}:{_fonts_tag}:{_hash}"
    except Exception:
        files_cache_key = f"web:files:user:{user_id}:{_compact_tag}:{_fonts_tag}:fallback"

    if should_cache:
        try:
            cached_html = cache.get(files_cache_key)
            if isinstance(cached_html, str) and cached_html:
                return cached_html
        except Exception:
            pass
    # הערה: ברירות המחדל למיון עבור recent/favorites כבר הוחלו לפני בניית מפתח הקאש
    
    # בניית שאילתה - לאחר המיגרציה: משתמשים בפילטר ישיר ויעיל לאינדקסים
    query = {
        'user_id': user_id,
        '$and': [{'is_active': True}],
    }

    # תיבת "חיפוש לפי שם, תיאור או תגית": תנאי על הקובץ, שנבדק על הגרסה שהשורה
    # מציגה — ראו ``_files_search_file_match``. עד אוקטובר 2026 כאן רץ ``$text``
    # (שכולל גם את הקוד), ואיתו נפילה שקטה ל-``$regex`` כשהאינדקס חסר — ובה תגית
    # נמצאה רק בהתאמה מלאה ובאותיות קטנות.
    search_file_match = _files_search_file_match(search_query)

    def _aggregate_code_snippets(curr_pipeline: List[Dict[str, Any]]):
        """ה-``aggregate`` של העמוד, דרך ``_aggregate_snippets``.

        ``allowDiskUse`` מועבר שם, אבל באשכול של הפרודקשן (Atlas Flex) מתעלמים
        ממנו — מה שמחזיק את הרשימות בתוך תקרת הזיכרון הוא צורת הצינור ב-
        ``_latest_version_per_file_stages``, לא הדגל.

        **אין כאן מסלול עוקף ל-292, במכוון.** עד 23.9.2026 "כל הקבצים" תפס את
        השגיאה ועבר ל-``find`` שסרק עד 4,000 מסמכים במנות ובחר גרסה לפי סדר
        ``created_at`` ולא לפי מספר הגרסה. כך הוא הסתיר 17 יום צינור שנכשל
        בכל טעינה, וזה שנחשף היה "שאר קבצים", שלא היה לו מסלול כזה. כשל כאן
        עולה כשגיאה (``bugbot-rules/silent-fallback-to-worse-path.md``).
        """
        return _aggregate_snippets(db, curr_pipeline)
    
    if language_filter:
        query['programming_language'] = language_filter
    
    # סינון לפי קטגוריה. הקטגוריה היא של **הקובץ**, ולכן היא נבדקת על הגרסה
    # שהשורה מציגה — אחרי הקיבוץ, דרך ``file_match`` של הבנאי — ולא נכנסת ל-
    # ``query``, שמסנן גרסאות. ראו ``_latest_version_per_file_stages``.
    category_file_match: Optional[Dict[str, Any]] = None
    if category_filter:
        if category_filter == 'repo':
            # תצוגת "לפי ריפו":
            # אם נבחר ריפו ספציפי -> מסנן לקבצים של אותו ריפו; אחרת -> נציג רשימת ריפואים ונחזור מיד
            if repo_name:
                category_file_match = {'tags': f'repo:{repo_name}'}
            else:
                # הפקה של רשימת ריפואים מתוך תגיות שמתחילות ב- repo:
                # חשוב: לא מושפעת מחיפוש/שפה כדי להציג את כל הריפואים של המשתמש
                base_active_query = {
                    'user_id': user_id,
                    'is_active': True,
                }
                # מיישר ללוגיקה של הבוט: קבוצה לפי file_name (הגרסה האחרונה בלבד), ואז חילוץ תגית repo: אחת
                # אין כאן ``non_empty_only``: הצינור הזה מעולם לא סינן לפי
                # ``file_size``, והוספת הסינון הייתה משנה את רשימת הריפואים.
                repo_pipeline = _latest_version_per_file_stages(
                    base_active_query, non_empty_only=False,
                ) + [
                    {'$match': {'tags': {'$elemMatch': {'$regex': r'^repo:', '$options': 'i'}}}},
                    {'$project': {
                        'repo_tag': {
                            '$arrayElemAt': [
                                {
                                    '$filter': {
                                        'input': '$tags',
                                        'as': 't',
                                        'cond': {'$regexMatch': {'input': '$$t', 'regex': '^repo:', 'options': 'i'}}
                                    }
                                },
                                -1
                            ]
                        }
                    }},
                    {'$group': {'_id': '$repo_tag', 'count': {'$sum': 1}}},
                    {'$sort': {'_id': 1}},
                ]
                repos_raw = list(_aggregate_code_snippets(repo_pipeline))
                repos_list = []
                for r in repos_raw:
                    try:
                        repo_full = str(r.get('_id') or '')
                        # strip leading 'repo:' if present
                        name = repo_full.split(':', 1)[1] if ':' in repo_full else repo_full
                        repos_list.append({'name': name, 'count': int(r.get('count') or 0)})
                    except Exception:
                        continue
                # רשימת שפות לפילטר - רק מקבצים פעילים
                languages = db.code_snippets.distinct(
                    'programming_language',
                    {
                        'user_id': user_id,
                        'is_active': True,
                    }
                )
                languages = sorted([lang for lang in languages if lang]) if languages else []
                html = render_template('files.html',
                                     user=session['user_data'],
                                     files=[],
                                     repos=repos_list,
                                     total_count=len(repos_list),
                                     languages=languages,
                                     search_query=search_query,
                                     language_filter=language_filter,
                                     category_filter=category_filter,
                                     selected_repo='',
                                     sort_by=sort_by,
                                     page=1,
                                     total_pages=1,
                                     has_prev=False,
                                     has_next=False,
                                     bot_username=BOT_USERNAME_CLEAN)
                if should_cache:
                    try:
                        cache.set_dynamic(
                            files_cache_key,
                            html,
                            "file_list",
                            {
                                "user_id": user_id,
                                "user_tier": session.get("user_tier", "regular"),
                                "access_frequency": "high",
                                "endpoint": "files",
                            },
                        )
                    except Exception:
                        try:
                            cache.set(files_cache_key, html, FILES_PAGE_CACHE_TTL)
                        except Exception:
                            pass
                return html
        elif category_filter == 'zip':
            # הוסר מה‑UI; נשיב מיד לרשימת קבצים רגילה כדי למנוע שימוש ב‑Mongo לאחסון גיבויים
            return redirect(url_for('files'))
        elif category_filter == 'large':
            # קבצים גדולים: יישור להגדרת הבוט — משתמשים באוסף large_files (לא לפי 100KB ב-code_snippets)
            large_coll = getattr(db, 'large_files', None)
            # ב-``large_files`` אין גרסאות — מסמך הוא קובץ — ולכן תנאי החיפוש נכנס
            # לשאילתה עצמה, ולא אחרי קיבוץ.
            large_query = _all_of(query, search_file_match)
            if large_coll is not None:
                sort_dir = -1 if sort_by.startswith('-') else 1
                sort_field_local = sort_by.lstrip('-') or 'created_at'
                try:
                    total_count = int(large_coll.count_documents(large_query) or 0)
                except PyMongoError:
                    # הרשימה שאחריה תרוץ ותיכשל בקול אם הבעיה במסד. ספירה שנכשלה
                    # לבד מוצגת כאפס — ונרשמת, כדי שלא תיבלע.
                    logger.warning(
                        "files.large_count_failed request_id=%s",
                        getattr(g, "request_id", None), exc_info=True,
                    )
                    total_count = 0
                # ``find`` רק בונה סמן; הפנייה למסד קורית כשעוברים עליו, למטה.
                cursor = large_coll.find(large_query, LIST_EXCLUDE_HEAVY_PROJECTION)
                cursor = cursor.sort(sort_field_local, sort_dir)
                files_cursor = cursor.skip((page - 1) * per_page).limit(per_page)
            else:
                # fallback היסטורי: סינון לפי 100KB מתוך code_snippets
                pipeline = [
                    {'$match': large_query},
                    _MONGO_ADD_SIZE_LINES_STAGE,
                    {'$match': {'file_size': {'$gte': 102400}}}  # 100KB
                ]
                files_cursor = _aggregate_code_snippets(pipeline + [
                    {'$project': LIST_EXCLUDE_HEAVY_PROJECTION},
                    {'$sort': {sort_by.lstrip('-'): -1 if sort_by.startswith('-') else 1}},
                    {'$skip': (page - 1) * per_page},
                    {'$limit': per_page}
                ])
                count_result = list(_aggregate_code_snippets(pipeline + [{'$count': 'total'}]))
                total_count = count_result[0]['total'] if count_result else 0
        elif category_filter == 'favorites':
            # "מועדפים" אינו מסנן גרסאות כאן, במכוון. הכלל הוא ברמת הקובץ —
            # קובץ נכנס אם איזושהי גרסה פעילה שלו מסומנת, ומוצגת הגרסה
            # האחרונה שלו — והבנאי מחיל אותו אחרי הקיבוץ (``favorites_only``).
            # ``is_favorite: True`` בשאילתה היה בוחר את האחרונה מבין המסומנות.
            pass
        elif category_filter == 'other':
            # שאר הקבצים (לא מסומנים כריפו/גיטהאב, לא ZIP)
            category_file_match = {'$and': [
                {'$nor': [
                    {'tags': 'source:github'},
                    {'tags': {'$elemMatch': {'$regex': r'^repo:', '$options': 'i'}}}
                ]},
                {'file_name': {'$not': {'$regex': r'\.zip$', '$options': 'i'}}},
                {'is_archive': {'$ne': True}},
            ]}
        elif category_filter == 'recent':
            # תצוגת "נפתחו לאחרונה" – נשתמש באוסף recent_opens
            # נחזיר מוקדם תבנית שמחכה ל-files_list שנבנה מטבלת recent_opens
            pass
    
    # איך בונים שורה לכל קובץ. הספירה והשליפה משתמשות באותן אפשרויות בדיוק,
    # כדי ש"מציג X מתוך Y" יספור את מה שמוצג — קבצים, לא גרסאות. עד 23.9.2026
    # מועדפים ותצוגת ריפו ספרו ב-``count_documents``, כלומר גרסאות. הסינון של
    # קבצים ריקים נשאר רק היכן שהיה קודם: "כל הקבצים" ו"שאר הקבצים".
    latest_opts: Dict[str, Any] = {
        'non_empty_only': category_filter in ('', 'other'),
        'favorites_only': category_filter == 'favorites',
        # הקטגוריה והחיפוש — שניהם שאלות על הקובץ, ולכן שניהם אחרי הקיבוץ.
        'file_match': _all_of(category_file_match, search_file_match),
    }

    # ספירת סך הכל. ``recent`` סופר בעצמו אחרי השליפה, ו-``large`` כבר ספר.
    if category_filter not in ('large', 'recent'):
        count_tail = [{'$count': 'total'}]
        try:
            count_result = list(_aggregate_code_snippets(
                _latest_version_per_file_stages(query, **latest_opts) + count_tail))
        except PyMongoError:
            # הרשימה עצמה עוד תרוץ ותיכשל בקול אם הבעיה במסד. ספירה
            # שנכשלה לבד מוצגת כאפס — ונרשמת, כדי שלא תיבלע.
            logger.warning(
                "files.count_failed category=%s request_id=%s",
                category_filter or 'all', getattr(g, "request_id", None), exc_info=True,
            )
            count_result = []
        total_count = count_result[0]['total'] if count_result else 0

    # קטגוריה מיוחדת: recent
    if category_filter == 'recent':
        # שליפת שמות קבצים אחרונים לפי user_id והזמן האחרון שנפתחו
        try:
            recent_docs = list(db.recent_opens.find({'user_id': user_id}, {'file_name': 1, 'last_opened_at': 1, '_id': 0}))
        except Exception:
            recent_docs = []

        if not recent_docs:
            # אין קבצים שנפתחו לאחרונה
            languages = db.code_snippets.distinct(
                'programming_language',
                {
                    'user_id': user_id,
                    'is_active': True,
                }
            )
            languages = sorted([lang for lang in languages if lang]) if languages else []
            html = render_template('files.html',
                                 user=session['user_data'],
                                 files=[],
                                 total_count=0,
                                 languages=languages,
                                 search_query=search_query,
                                 language_filter=language_filter,
                                 category_filter=category_filter,
                                 sort_by=sort_by,
                                 page=page,
                                 total_pages=1,
                                 has_prev=False,
                                 has_next=False,
                                 bot_username=BOT_USERNAME_CLEAN)
            if should_cache:
                try:
                    cache.set_dynamic(
                        files_cache_key,
                        html,
                        "file_list",
                        {
                            "user_id": user_id,
                            "user_tier": session.get("user_tier", "regular"),
                            "access_frequency": "high",
                            "endpoint": "files",
                        },
                    )
                except Exception:
                    try:
                        cache.set(files_cache_key, html, FILES_PAGE_CACHE_TTL)
                    except Exception:
                        pass
            return html

        # מיפוי שם->זמן פתיחה אחרון ומערך שמות
        recent_map = {}
        file_names = []
        for r in recent_docs:
            fname = (r.get('file_name') or '').strip()
            if not fname:
                continue
            file_names.append(fname)
            recent_map[fname] = r.get('last_opened_at')

        # בניית שאילתה עם כל המסננים שכבר חושבו + סינון לשמות שנפתחו לאחרונה
        recent_query = {
            'user_id': user_id,
            '$and': [{'is_active': True}],
        }
        # החיפוש — אותו תנאי על הקובץ כמו בשאר הקטגוריות, אחרי הקיבוץ (למטה)
        if language_filter:
            recent_query['programming_language'] = language_filter
        # צמצום לשמות שנפתחו לאחרונה
        recent_query['file_name'] = {'$in': file_names or ['__none__']}

        # אגרגציה: גרסה אחרונה לכל שם קובץ + פלטר לתוכן לא ריק
        sort_field_local = sort_by.lstrip('-') if sort_by else 'last_opened_at'
        sort_dir = -1 if (sort_by or '').startswith('-') else 1

        # סינון "לא ריק" חייב להתבצע לפני ה-group כדי לבחור את הגרסה האחרונה
        # *הלא-ריקה*, ולא לפסול קובץ רק בגלל שהגרסה האחרונה ריקה. הבנאי שומר
        # על הסדר הזה, ובנוסף מוריד את השדות הכבדים לפני המיון והקיבוץ.
        recent_stages = _latest_version_per_file_stages(recent_query, file_match=search_file_match)
        # מיון: אם מיון לפי last_opened_at – נטפל בפייתון; אחרת נמיין ב-DB
        if sort_field_local in {'file_name', 'created_at', 'updated_at'}:
            recent_stages.append({'$sort': {sort_field_local: sort_dir}})

        try:
            latest_items = list(_aggregate_code_snippets(recent_stages))
        except PyMongoError:
            # העמוד מציג רשימה ריקה, וזה נראה בדיוק כמו "לא נפתח כלום".
            # עד 23.9.2026 השורה הזו לא השאירה עקבות: כשהצינור חרג
            # מתקרת המיון, "נפתחו לאחרונה" פשוט התרוקן.
            logger.exception("files.recent_list_failed request_id=%s", getattr(g, "request_id", None))
            latest_items = []

        # מיון לפי זמן פתיחה אחרון (במידה ונדרש)
        if sort_field_local not in {'file_name', 'created_at', 'updated_at'}:
            # treat as last_opened_at
            latest_items.sort(key=lambda d: (recent_map.get(d.get('file_name') or ''), (d.get('file_name') or '')), reverse=(sort_dir == -1))

        # פג'ינציה
        total_count = len(latest_items)
        total_pages = (total_count + per_page - 1) // per_page if total_count > 0 else 1
        page = max(1, min(page, total_pages))
        start = (page - 1) * per_page
        end = start + per_page
        page_items = latest_items[start:end]

        # המרה לפורמט תבנית
        files_list = []
        for latest in page_items:
            fname = latest.get('file_name') or ''
            lang_display = resolve_file_language(latest.get('programming_language'), fname)
            try:
                size_bytes = int(latest.get('file_size') or 0)
            except Exception:
                size_bytes = 0
            try:
                lines_count = int(latest.get('lines_count') or 0)
            except Exception:
                lines_count = 0
            files_list.append({
                'id': str(latest.get('_id')),
                'file_name': fname,
                'language': lang_display,
                'icon': get_language_icon(lang_display),
                'description': latest.get('description', ''),
                'tags': latest.get('tags', []),
                'size': format_file_size(size_bytes),
                'lines': lines_count,
                'created_at': format_datetime_display(latest.get('created_at')),
                'updated_at': format_datetime_display(latest.get('updated_at')),
                'was_edited': file_was_edited(latest.get('created_at'), latest.get('updated_at')),
                'last_opened_at': format_datetime_display(recent_map.get(fname)),
            })

        # רשימת שפות לפילטר - רק מקבצים פעילים
        languages = db.code_snippets.distinct(
            'programming_language',
            {
                'user_id': user_id,
                'is_active': True,
            }
        )
        languages = sorted([lang for lang in languages if lang]) if languages else []

        return render_template('files.html',
                             user=session['user_data'],
                             files=files_list,
                             total_count=total_count,
                             languages=languages,
                             search_query=search_query,
                             language_filter=language_filter,
                             category_filter=category_filter,
                             sort_by=sort_by,
                             page=page,
                             total_pages=total_pages,
                             has_prev=page > 1,
                             has_next=page < total_pages,
                             bot_username=BOT_USERNAME_CLEAN)

    # שימוש בסיסי: במצב ברירת מחדל אין פג'ינציית cursor
    use_cursor = False

    # כל קטגוריה שנשלפת מ-``code_snippets`` עוברת באותו בנאי: שורה אחת לכל
    # קובץ, בגרסה האחרונה שלו. ``_id`` שובר שוויון בכל מיון, כדי שקבצים עם
    # אותו ערך לא יקפצו בין עמודים (``docs/database/cursor-pagination.rst``).
    if not category_filter:
        sort_dir = -1 if sort_by.startswith('-') else 1
        sort_field_local = sort_by.lstrip('-')
        # בסיס הפייפליין: גרסה אחרונה לכל file_name ותוכן לא ריק
        # סינון "לא ריק" לפני ה-group: אחרת, אם הגרסה האחרונה ריקה, נקבל
        # אי-התאמה בין ``total_count`` לבין הרשימה בפועל.
        base_pipeline = _latest_version_per_file_stages(query, **latest_opts)
        next_cursor_token = None
        use_cursor = (sort_field_local == 'created_at')
        if use_cursor:
            last_dt, last_oid = _decode_cursor(cursor_token)
            pipeline = list(base_pipeline)
            if last_dt is not None and last_oid is not None:
                if sort_dir == -1:
                    # דפדוף קדימה (חדש->ישן): הביא ישנים יותר מ-anchor
                    pipeline.append({'$match': {
                        '$or': [
                            {'created_at': {'$lt': last_dt}},
                            {'$and': [
                                {'created_at': {'$eq': last_dt}},
                                {'_id': {'$lt': last_oid}},
                            ]}
                        ]
                    }})
                else:
                    # דפדוף קדימה (ישן->חדש)
                    pipeline.append({'$match': {
                        '$or': [
                            {'created_at': {'$gt': last_dt}},
                            {'$and': [
                                {'created_at': {'$eq': last_dt}},
                                {'_id': {'$gt': last_oid}},
                            ]}
                        ]
                    }})
            # מיון יציב + חיתוך ל-page+1 כדי לזהות אם יש עוד
            pipeline.append({'$sort': {'created_at': sort_dir, '_id': sort_dir}})
            pipeline.append({'$limit': per_page + 1})
            docs = list(_aggregate_code_snippets(pipeline))
            if len(docs) > per_page:
                anchor = docs[per_page - 1]
                try:
                    next_cursor_token = _encode_cursor(anchor.get('created_at') or datetime.now(timezone.utc), anchor.get('_id'))
                except Exception:
                    next_cursor_token = None
                docs = docs[:per_page]
            files_cursor = docs
        else:
            pipeline = list(base_pipeline)
            pipeline.append({'$sort': {sort_field_local: sort_dir, '_id': sort_dir}})
            pipeline.append({'$skip': (page - 1) * per_page})
            pipeline.append({'$limit': per_page})
            files_cursor = _aggregate_code_snippets(pipeline)
    elif category_filter != 'large':
        # "שאר קבצים", מועדפים, ריפו ספציפי. עד 23.9.2026 כל מה שאינו "שאר
        # קבצים" עבר כאן בעימוד לפי **מסמכים** — שורה לכל גרסה — ומועדפים
        # הציגו 65 שורות ל-30 קבצים.
        sort_dir = -1 if sort_by.startswith('-') else 1
        sort_field_local = sort_by.lstrip('-')
        pipeline = _latest_version_per_file_stages(query, **latest_opts) + [
            {'$sort': {sort_field_local: sort_dir, '_id': sort_dir}},
            {'$skip': (page - 1) * per_page},
            {'$limit': per_page},
        ]
        files_cursor = _aggregate_code_snippets(pipeline)
    
    files_list = []
    for file in files_cursor:
        fname = file.get('file_name') or ''
        lang_display = resolve_file_language(file.get('programming_language'), fname)
        try:
            size_bytes = int(file.get('file_size') or 0)
        except Exception:
            size_bytes = 0
        try:
            lines_count = int(file.get('lines_count') or 0)
        except Exception:
            lines_count = 0
        files_list.append({
            'id': str(file['_id']),
            'file_name': fname,
            'language': lang_display,
            'icon': get_language_icon(lang_display),
            'description': file.get('description', ''),
            'tags': file.get('tags', []),
            'size': format_file_size(size_bytes),
            'lines': lines_count,
            'created_at': format_datetime_display(file.get('created_at')),
            'updated_at': format_datetime_display(file.get('updated_at')),
            'was_edited': file_was_edited(file.get('created_at'), file.get('updated_at'))
        })
    
    # רשימת שפות לפילטר - רק מקבצים פעילים
    if category_filter == 'large' and getattr(db, 'large_files', None) is not None:
        try:
            large_coll = getattr(db, 'large_files', None)
            languages = large_coll.distinct(
                'programming_language',
                {
                    'user_id': user_id,
                    'is_active': True,
                }
            ) if large_coll is not None else []
        except Exception:
            languages = []
    else:
        languages = db.code_snippets.distinct(
            'programming_language',
            {
                'user_id': user_id,
                'is_active': True,
            }
        )
    # סינון None וערכים ריקים ומיון
    languages = sorted([lang for lang in languages if lang]) if languages else []
    
    # חישוב עמודים
    total_pages = (total_count + per_page - 1) // per_page
    
    # שמירה על הקשר ריפו שנבחר (אם קיים) כדי לא לשבור עימוד/מסננים
    selected_repo_value = repo_name if (category_filter == 'repo' and repo_name) else ''

    html = render_template('files.html',
                         user=session['user_data'],
                         files=files_list,
                         total_count=total_count,
                         languages=languages,
                         search_query=search_query,
                         language_filter=language_filter,
                         category_filter=category_filter,
                         sort_by=sort_by,
                         page=page,
                         total_pages=total_pages,
                         has_prev=page > 1,
                         has_next=page < total_pages,
                         cursor_mode=use_cursor,
                         next_cursor=(next_cursor_token if 'next_cursor_token' in locals() else None),
                         selected_repo=selected_repo_value,
                         bot_username=BOT_USERNAME_CLEAN)
    if should_cache:
        try:
            cache.set(files_cache_key, html, FILES_PAGE_CACHE_TTL)
        except Exception:
            pass
    return html


@app.route('/trash')
@login_required
@traced("files.recycle_bin_page")
def trash_page():
    """דף סל המיחזור — שורה אחת לכל **קובץ**, לא לכל מסמך גרסה.

    עד אוקטובר 2026 כאן נשלף כל הסל משתי הקולקציות, מוין בפייתון ונחתך
    ב-``combined[start:end]``. הקיבוץ, האיחוד והעימוד יושבים עכשיו
    ב-``recycle_bin_rows_pipeline`` שבשורש, ואותו קוד בדיוק מריץ גם הבוט
    דרך ``Repository.list_deleted_files`` — שני העותקים שהיו כאן כבר
    הספיקו לסטות זה מזה.

    הכשל אינו סל ריק: שאילתה שנפלה מרנדרת מצב שגיאה ונרשמת, כדי שתקלה
    לא תיראה למשתמש כמו "מחקתי הכול".
    """
    db = get_db()
    user_id = session['user_id']

    try:
        page = int(request.args.get('page', 1))
    except Exception:
        page = 1
    page = max(1, page)
    per_page = 20

    pipeline = recycle_bin_rows_pipeline(user_id)
    failed = False
    rows: list[dict] = []
    total_count = 0
    try:
        counted = list(_aggregate_snippets(db, pipeline + recycle_bin_count_stages()))
        # ``$count`` אינו מחזיר שורה כשאין תוצאות.
        total_count = int((counted[0] or {}).get('total', 0)) if counted else 0
        total_pages = (total_count + per_page - 1) // per_page if total_count > 0 else 1
        page = max(1, min(page, total_pages))
        rows = list(_aggregate_snippets(
            db, pipeline + recycle_bin_page_stages(page=page, per_page=per_page)))
    except Exception:
        logger.exception("trash.list_failed")
        failed = True
        total_pages = 1
        page = 1

    items: list[dict] = []
    for doc in rows:
        fname = str(doc.get('file_name') or '')
        lang_display = resolve_file_language(doc.get('language'), fname)
        is_large = doc.get('source') == RECYCLE_BIN_COLLECTIONS[1]
        items.append({
            'id': str(doc.get('_id') or ''),
            'file_name': fname,
            'language': lang_display,
            'deleted_at': format_datetime_display(doc.get('deleted_at')),
            'expires_at': format_datetime_display(doc.get('expires_at')),
            # מספר מסמכי הגרסה **שבסל**, ולא מספר הגרסאות של הקובץ:
            # לקובץ שחלקו עוד פעיל יש גם גרסאות שאינן כאן. ובקובץ גדול 0 —
            # אלה רוויזיות, והשחזור מחזיר אחת מהן בלבד
            # (``file_deletion.SINGLE_ACTIVE_COLLECTIONS``), ולכן השורה לא
            # מצהירה על מספר שהכפתור לא מקיים.
            'versions': 0 if is_large else int(doc.get('versions') or 0),
            'kind': ('גדול' if is_large else 'רגיל'),
        })

    return render_template(
        'trash.html',
        user=session['user_data'],
        items=items,
        total_count=total_count,
        page=page,
        total_pages=total_pages,
        has_prev=page > 1,
        has_next=page < total_pages,
        recycle_ttl_days=RECYCLE_TTL_DAYS,
        load_failed=failed,
    )


def _bidi_warning_for_highlighted_code(code: str, lexer: Any) -> str:
    """האזהרה לצד קוד ש-Pygments מרנדר, עם מספרי השורות שהעמוד מציג.

    העמוד ממספר את הטקסט **אחרי** העיבוד המקדים של ה-lexer. נקרא מ-Pygments
    2.19.2 (``Lexer._preprocess_lexer_input``): BOM בהתחלה נמחק, CRLF ו-CR בודד
    הופכים ל-LF, ו-``stripall`` חותך רווחים ושורות ריקות מההתחלה. מספור של
    הקוד הגולמי היה מפנה לשורה הלא נכונה בדיוק בקובץ שבו זה חשוב, ולכן
    המספרים נגזרים מהטוקנים שה-lexer עצמו מפיק — אותו זרם ש-``highlight``
    מרנדר. הטוקניזציה הנוספת רצה רק כשבדיקה זולה על הקוד הגולמי מצאה תו כזה.
    """
    if not bidi_warning_for_display(code):
        return ""
    rendered = "".join(value for _token, value in lexer.get_tokens(code))
    return bidi_warning_for_display(rendered)


@app.route('/file/<file_id>')
@login_required
def view_file(file_id):
    """צפייה בקובץ בודד"""
    db = get_db()
    user_id = session['user_id']

    # הרשאות UI (לכפתורים/מודאלים) - Premium/Admin
    actual_is_admin = False
    actual_is_premium = False
    try:
        uid_int = int(user_id)
        actual_is_admin = bool(is_admin(uid_int))
        actual_is_premium = bool(is_premium(uid_int))
    except Exception:
        actual_is_admin = False
        actual_is_premium = False
    if is_impersonating_safe():
        user_is_admin = False
        user_is_premium = False
    else:
        user_is_admin = actual_is_admin
        user_is_premium = actual_is_premium
    
    try:
        file, kind = _get_user_any_file_by_id(db, user_id, file_id)
    except Exception as e:
        logger.exception("DB error fetching file", extra={"file_id": file_id, "user_id": user_id, "error": str(e)})
        abort(500)
    
    if not file:
        abort(404)
    is_large = (kind == "large")

    # מצב הגרסה של המסמך המוצג. ``is_read_only_version`` ולא "ישנה":
    # גם קובץ בסל וגם מצב שלא ניתן לוודא נסגרים בדיוק באותו אופן.
    # כשל בשאילתה מוחזר כמצב ``unknown``
    # ולא מפיל את העמוד: הקובץ עצמו כבר נשלף בהצלחה, ואין סיבה להחליף
    # תצוגה תקינה ב-500. מה שכן נסגר הוא הפעולות שמשנות מצב.
    version_context = _file_version_context(db, user_id, file, kind)
    is_read_only_version = bool(version_context)

    # מועדף הוא מצב של הקובץ ולא של הגרסה שנפתחה — אותה שאלה שרשימת
    # המועדפים שואלת (``file_favorite.file_is_favorite``). כשל בשאילתה הוא מצב
    # לא ידוע (``None``): נרשם, והכפתור לא מוצג. זה הכלל של
    # ``_file_version_context``: הקובץ כבר נשלף ואין סיבה ל-500, אבל גם אין
    # להציג כפתור שהתווית שלו אולי הפוכה — התנאי על ``favoriteBtn`` ב-
    # ``view_file.html``, שגם לא מציג כפתור לקובץ גדול.
    # מחושב כאן, לפני ה-ETag, כי הוא חלק ממה שהעמוד מציג.
    favorite_state: Optional[bool] = bool(file.get('is_favorite', False))
    if not is_large:
        try:
            favorite_state = file_is_favorite(db.code_snippets, user_id, file['file_name'])
        except Exception:
            favorite_state = None
            logger.warning(
                "view_file.favorite_state_failed request_id=%s",
                getattr(g, "request_id", None),
                exc_info=True,
            )

    skip_activity = False
    try:
        skip_activity = bool(session.pop('_skip_view_activity_once', False))
    except Exception:
        skip_activity = False
    if not skip_activity:
        # נשאר גם בגרסה ישנה: הרשומה היא "המשתמש היה פעיל בוובאפ",
        # ברמת המשתמש ובלי קשר לקובץ או לגרסה.
        _log_webapp_user_activity()

    clear_edit_draft_for_id = ''
    try:
        clear_edit_draft_for_id = str(session.pop(_EDIT_CLEAR_DRAFT_SESSION_KEY, '') or '')
    except Exception:
        clear_edit_draft_for_id = ''

    # עדכון רשימת "נפתחו לאחרונה" (MRU) עבור המשתמש הנוכחי — לפני בדיקות Cache.
    # צפייה בגרסה ישנה מדלגת: ``last_opened_file_id`` נקרא מאוחר יותר
    # כדי לפתוח את הקובץ (ראו ``api_recent_files``), וכתיבת ה-``_id``
    # הישן כאן הייתה הופכת את "נפתחו לאחרונה" למצביע על הגרסה הישנה.
    # צפייה בגרסה ישנה היא הצצה, לא פתיחת הקובץ.
    if not is_read_only_version:
        try:
            ensure_recent_opens_indexes()
            coll = db.recent_opens
            now = datetime.now(timezone.utc)
            coll.update_one(
                {'user_id': user_id, 'file_name': file.get('file_name')},
                {'$set': {
                    'user_id': user_id,
                    'file_name': file.get('file_name'),
                    'last_opened_at': now,
                    'last_opened_file_id': file.get('_id'),
                    'language': (file.get('programming_language') or 'text'),
                    'updated_at': now,
                }, '$setOnInsert': {'created_at': now}},
                upsert=True
            )
        except Exception:
            # אין לכשיל את הדף אם אין DB או אם יש כשל אינדקס/עדכון
            pass
    # HTTP cache validators (ETag / Last-Modified)
    theme_key = _get_theme_etag_key(user_id)
    # הבאנר נושא את מספר הגרסה האחרונה, שמשתנה בכל שמירה חדשה ואינו
    # נגזר מהמסמך שמוצג. בלי שהוא ייכנס לוולידטור, ``If-None-Match``
    # היה מחזיר 304 ומגיש "גרסה N מתוך M" ישן.
    etag_variant = theme_key
    if version_context:
        etag_variant = "{}|{}{}".format(
            theme_key,
            version_context.get('state'),
            version_context.get('latest_version') or '',
        )
    # מצב המועדף שהעמוד מציג הוא של הקובץ, ויכול להשתנות בלי שהמסמך המוצג
    # ישתנה (למשל הסרה מהרשימה של קובץ שרק גרסה ישנה שלו מסומנת). ה-ETag
    # הוא הוולידטור היחיד לעמוד הזה (ראו ההערה על ``If-Modified-Since``
    # מתחת), ולכן המצב נכנס אליו — כולל "לא ידוע".
    etag_variant = "{}|fav:{}".format(etag_variant, {None: 'u', True: '1', False: '0'}[favorite_state])
    # ``STYLED_EXPORT_BROWSER_RENDER`` נכתב לתוך העמוד (``data-browser-render`` בחלון הייצוא), ושינוי שלו הוא דיפלוי
    # בלי קוד חדש. בלעדיו כאן, עמוד שמור היה מקבל 304 וממשיך במסלול שכובה — והמתג לא היה מחזיר אותו לאחור.
    etag_variant = "{}|ser:{}".format(etag_variant, '1' if STYLED_EXPORT_BROWSER_RENDER else '0')
    etag = _compute_file_etag(file, variant=etag_variant)
    last_modified_dt = _file_last_modified(file)
    last_modified_str = http_date(last_modified_dt)
    inm = request.headers.get('If-None-Match')
    if inm and inm == etag:
        resp = Response(status=304)
        resp.headers['ETag'] = etag
        resp.headers['Last-Modified'] = last_modified_str
        return resp
    # ``If-Modified-Since`` לבדו אינו משמש כאן לוולידציה, ובכוונה.
    # העמוד מרנדר את מצב המועדף והנעיצה לתוך ה-HTML, ואין שדה שמתעד
    # **מתי המצב הזה השתנה**: ``favorited_at`` אומר מתי סומן, ולכן אחרי
    # הסרת סימון הוא מתאפס — וה-``Last-Modified`` הנגזר ממנו נסוג אחורה.
    # לקוח שמחזיק את הערך המאוחר היה מקבל 304 עם כוכב תקוע. ה-ETag כן
    # מכיל את המצב עצמו, ולכן הוא הוולידטור היחיד לעמוד הזה.
    # ``Last-Modified`` ממשיך להישלח כמידע.


    # הדגשת syntax
    code = (file.get('code') or file.get('content') or '')
    language = resolve_file_language(file.get('programming_language'), file.get('file_name', ''))
    
    # הגבלת גודל תצוגה - 1MB
    MAX_DISPLAY_SIZE = 1024 * 1024  # 1MB
    if len(code.encode('utf-8')) > MAX_DISPLAY_SIZE:
        html = render_template('view_file.html',
                             user=session['user_data'],
                             user_is_admin=user_is_admin,
                             is_premium=user_is_premium,
                             clear_edit_draft_for_id=clear_edit_draft_for_id,
                             version_context=version_context,
                             is_read_only_version=is_read_only_version,
                             file={
                                 'id': str(file['_id']),
                                 'file_name': file['file_name'],
                                 'language': language,
                                 'icon': get_language_icon(language),
                                 'description': file.get('description', ''),
                                 'tags': file.get('tags', []),
                                 'size': format_file_size(len(code.encode('utf-8'))),
                                 'lines': len(code.split('\n')) if code else 0,
                                 'created_at': format_datetime_display(file.get('created_at')),
                                 'updated_at': format_datetime_display(file.get('updated_at')),
                                 'was_edited': file_was_edited(file.get('created_at'), file.get('updated_at')),
                                 'version': (file.get('version', 1) if not is_large else None),
                                 'is_large': is_large,
                                 'can_pin': False,
                                 'is_favorite': favorite_state,
                                 'is_pinned': bool(file.get('is_pinned', False)),
                                 'source_url': file.get('source_url') or '',
                                 'source_url_host': _extract_source_hostname(file.get('source_url')),
                             },
                             highlighted_code='<div class="alert alert-info" style="text-align: center; padding: 3rem;"><i class="fas fa-file-alt" style="font-size: 3rem; margin-bottom: 1rem;"></i><br>הקובץ גדול מדי לתצוגה (' + format_file_size(len(code.encode('utf-8'))) + ')<br><br>ניתן להוריד את הקובץ לצפייה מקומית</div>',
                             syntax_css='')
        resp = Response(html, mimetype='text/html; charset=utf-8')
        resp.headers['ETag'] = etag
        resp.headers['Last-Modified'] = last_modified_str
        return resp
    
    # בדיקה אם הקובץ בינארי
    if is_binary_file(code, file.get('file_name', '')):
        html = render_template('view_file.html',
                             user=session['user_data'],
                             user_is_admin=user_is_admin,
                             is_premium=user_is_premium,
                             clear_edit_draft_for_id=clear_edit_draft_for_id,
                             version_context=version_context,
                             is_read_only_version=is_read_only_version,
                             file={
                                 'id': str(file['_id']),
                                 'file_name': file['file_name'],
                                 'language': 'binary',
                                 'icon': '🔒',
                                 'description': file.get('description', ''),
                                 'tags': file.get('tags', []),
                                 'size': format_file_size(len(code.encode('utf-8')) if code else 0),
                                 'lines': 0,
                                 'created_at': format_datetime_display(file.get('created_at')),
                                 'updated_at': format_datetime_display(file.get('updated_at')),
                                 'was_edited': file_was_edited(file.get('created_at'), file.get('updated_at')),
                                 'version': (file.get('version', 1) if not is_large else None),
                                 'is_large': is_large,
                                 'can_pin': False,
                                 'is_favorite': favorite_state,
                                 'is_pinned': bool(file.get('is_pinned', False)),
                                 'source_url': file.get('source_url') or '',
                                 'source_url_host': _extract_source_hostname(file.get('source_url')),
                             },
                             highlighted_code='<div class="alert alert-warning" style="text-align: center; padding: 3rem;"><i class="fas fa-lock" style="font-size: 3rem; margin-bottom: 1rem;"></i><br>קובץ בינארי - לא ניתן להציג את התוכן<br><br>ניתן להוריד את הקובץ בלבד</div>',
                             syntax_css='')
        resp = Response(html, mimetype='text/html; charset=utf-8')
        resp.headers['ETag'] = etag
        resp.headers['Last-Modified'] = last_modified_str
        return resp
    
    try:
        lexer = get_lexer_by_name(language, stripall=True)
    except ClassNotFound:
        try:
            lexer = guess_lexer(code)
        except ClassNotFound:
            lexer = get_lexer_by_name('text')
    
    _theme = get_current_theme()
    style_name = get_pygments_style(_theme)
    formatter = HtmlFormatter(
        style=style_name,
        linenos=True,
        cssclass='source',
        lineanchors='line',
        anchorlinenos=True
    )
    try:
        highlighted_code = highlight(code, lexer, formatter)
        css = formatter.get_style_defs('.source')
        # אם מסיבה כלשהי אין טקסט נראה – נרים חריגה כדי להפעיל נפילת noclasses
        import re as _re
        text_only = _re.sub(r'<[^>]+>', '', highlighted_code or '').strip()
        if not text_only:
            raise ValueError('empty highlighted rendering')
    except Exception:
        formatter = HtmlFormatter(
            noclasses=True,
            linenos=True,
            cssclass='source',
            lineanchors='line',
            anchorlinenos=True
        )
        highlighted_code = highlight(code, lexer, formatter)
        css = ''
    
    file_data = {
        'id': str(file['_id']),
        'file_name': file['file_name'],
        'language': language,
        'icon': get_language_icon(language),
        'description': file.get('description', ''),
        'tags': file.get('tags', []),
        'size': format_file_size(len(code.encode('utf-8'))),
        'lines': len(code.split('\n')) if code else 0,
        'created_at': format_datetime_display(file.get('created_at')),
        'updated_at': format_datetime_display(file.get('updated_at')),
        'was_edited': file_was_edited(file.get('created_at'), file.get('updated_at')),
        'version': (file.get('version', 1) if not is_large else None),
        'is_large': is_large,
        'can_pin': not is_large,
        'is_favorite': favorite_state,
        'is_pinned': bool(file.get('is_pinned', False)),
        'source_url': file.get('source_url') or '',
        'source_url_host': _extract_source_hostname(file.get('source_url')),
    }
    if not is_large:
        markdown_images = []
        try:
            cursor = db.markdown_images.find(
                {'snippet_id': file['_id'], 'user_id': user_id}
            ).sort('order', ASCENDING)
            for img in cursor:
                markdown_images.append({
                    'id': str(img.get('_id')),
                    'file_name': img.get('file_name') or 'image',
                    'size': format_file_size(int(img.get('size') or 0)),
                    'content_type': img.get('content_type') or '',
                    'url': url_for('get_markdown_image', file_id=file_id, image_id=str(img.get('_id')))
                })
        except Exception:
            markdown_images = []
        if markdown_images:
            file_data['markdown_images'] = markdown_images
    
    html = render_template('view_file.html',
                         user=session['user_data'],
                         user_is_admin=user_is_admin,
                         is_premium=user_is_premium,
                         clear_edit_draft_for_id=clear_edit_draft_for_id,
                         version_context=version_context,
                         is_read_only_version=is_read_only_version,
                         file=file_data,
                         highlighted_code=highlighted_code,
                         syntax_css=css,
                         raw_code=code,
                         bidi_warning=_bidi_warning_for_highlighted_code(code, lexer))
    resp = Response(html, mimetype='text/html; charset=utf-8')
    resp.headers['ETag'] = etag
    resp.headers['Last-Modified'] = last_modified_str
    return resp


@app.route('/compare/<file_id>')
@login_required
def compare_versions_page(file_id: str):
    """דף השוואת גרסאות של קובץ."""
    user_id = get_current_user_id()

    from database import db as _db
    db = _db

    file_doc = db.get_file_by_id(file_id)
    if not file_doc or file_doc.get("user_id") != user_id:
        abort(404)

    # קבלת כל הגרסאות
    all_versions = db.get_all_versions(user_id, file_doc.get("file_name"))
    # הרשימה הנפתחת מציגה "גרסה N — <זמן>", ולכן היא צריכה את זמן שמירת
    # הגרסה ולא את ``updated_at`` של הקובץ. הערך מחושב כאן ולא בתבנית כי
    # ‏Jinja אינו המקום לכלל סמנטי — ראו ``file_dates.version_created_at``.
    # עותק ולא עדכון במקום: המסמכים מגיעים מהשכבה שמתחת, ושכבה שתתחיל
    # להחזיר אותם מקאש הייתה מקבלת כאן זיהום שקט.
    all_versions = [
        {**doc, VERSION_CREATED_AT_FIELD: version_created_at(doc)}
        for doc in (all_versions or [])
        if isinstance(doc, dict)
    ]

    # "הגרסה הנוכחית" היא של **הקובץ**, לא של המסמך שב-URL. ``file_id``
    # יכול להיות ה-``_id`` של גרסה ישנה (כל גרסה היא מסמך עם מזהה
    # משלה), ואז ``file_doc["version"]`` היה נותן ברירות מחדל שמחושבות
    # מול מסמך ישן. ``all_versions`` כבר ממוין יורד ומסונן לפעילים.
    current_version = None
    if all_versions:
        current_version = normalized_version(all_versions[0].get("version"))
    if current_version is None:
        current_version = normalized_version(file_doc.get("version")) or 1

    available = {
        v for v in (normalized_version(d.get("version")) for d in all_versions)
        if v is not None
    }

    # **ברירות המחדל נגזרות מהקבוצה ולא מחשבון.** ``current_version - 1``
    # מניח שהמספור רציף, והוא אינו: העברה לסל ואז שמירה מחדש משאירה
    # את 1–3 לא פעילות ויוצרת גרסה 4, ואז ``available == {4}`` בזמן
    # שהחשבון נותן 3. לגרסה 3 אין ``<option>``, הדפדפן מסמן את 4,
    # וה-JS מבקש ``?left=3`` ומקבל 400 — בדיוק הסתירה בין הרשימה לדיף
    # שה-PR הזה בא לסגור. ערך שנגזר מהקבוצה אינו יכול לצאת ממנה.
    default_left, default_right = _default_compare_pair(available, current_version)

    # שני הערכים נקבעים **פעם אחת** ומוזנים גם לרשימות הנפתחות וגם
    # ל-``CompareView.init``. קודם הם חושבו בשלושה מקומות בנפרד — כאן,
    # ב-``selected`` שבתבנית וב-``compare.js`` — ושלוש תשובות לאותה
    # שאלה הן שלוש דרכים להראות רשימה שאומרת דבר אחד ודיף שמראה אחר.
    selected_left, err_left = _compare_version_arg(
        'left', default_left, available or None)
    selected_right, err_right = _compare_version_arg(
        'right', default_right, available or None)
    if err_left or err_right:
        # הפניה לכתובת הקנונית ולא רינדור שקט של ערכים אחרים: הכתובת
        # ומה שמוצג בה לא אמורים לסתור זה את זה.
        return redirect(url_for('compare_versions_page', file_id=file_id))

    return render_template(
        'compare.html',
        file=file_doc,
        versions=all_versions,
        current_version=current_version,
        selected_left=selected_left,
        selected_right=selected_right,
    )


@app.route('/compare')
@login_required
def compare_files_page():
    """דף השוואת קבצים שונים."""
    user_id = get_current_user_id()

    left_id = request.args.get('left')
    right_id = request.args.get('right')

    from database import db as _db
    db = _db

    # קבלת רשימת הקבצים לבחירה
    user_files = db.get_user_files(
        user_id,
        limit=100,
        projection={
            "_id": 1,
            "file_name": 1,
            "programming_language": 1,
            "updated_at": 1,
            "file_size": 1,
            "lines_count": 1,
        },
    )

    # חישוב שפות מובילות לסינון מהיר (Top 5)
    lang_counts: Dict[str, int] = {}
    files: List[Dict[str, Any]] = []
    for f in (user_files or []):
        try:
            lang = f.get("programming_language") or "other"
        except Exception:
            lang = "other"
        try:
            lang_counts[lang] = lang_counts.get(lang, 0) + 1
        except Exception:
            pass

        # התאמה מינימלית כדי ש-{{ files | tojson }} יעבוד גם עם ObjectId/Datetime
        ff: Dict[str, Any] = dict(f or {})
        try:
            ff["_id"] = str(ff.get("_id", ""))
        except Exception:
            ff["_id"] = str(getattr(f, "_id", "") or "")
        updated_at = ff.get("updated_at")
        try:
            if hasattr(updated_at, "isoformat"):
                ff["updated_at"] = updated_at.isoformat()
            elif updated_at is None:
                ff["updated_at"] = ""
            else:
                ff["updated_at"] = str(updated_at)
        except Exception:
            ff["updated_at"] = str(updated_at) if updated_at is not None else ""
        files.append(ff)

    top_languages = sorted(lang_counts.keys(), key=lambda x: -lang_counts[x])[:5]

    return render_template(
        'compare_files.html',
        files=files,
        selected_left=left_id,
        selected_right=right_id,
        top_languages=top_languages,
    )


@app.route('/compare/paste')
@login_required
def compare_paste_page():
    """דף השוואת קוד בהדבקה - ללא צורך בקבצים שמורים."""
    return render_template('compare_paste.html')


@app.route('/tools/code')
@login_required
def code_tools_page():
    """דף ייעודי לכלי קוד (Playground) עם Diff מקצועי."""
    return render_template('code_tools.html')


@app.route('/tools/json')
@login_required
def json_formatter_page():
    """דף JSON Formatter."""
    return render_template('json_formatter.html')


@app.route('/file/<file_id>/images/<image_id>')
@login_required
def get_markdown_image(file_id, image_id):
    db = get_db()
    user_id = session['user_id']
    try:
        snippet_id = ObjectId(file_id)
        image_obj_id = ObjectId(image_id)
    except (InvalidId, TypeError):
        abort(404)

    try:
        image_doc = db.markdown_images.find_one({
            '_id': image_obj_id,
            'snippet_id': snippet_id,
            'user_id': user_id,
        })
    except PyMongoError:
        image_doc = None

    if not image_doc:
        abort(404)

    data = image_doc.get('data')
    if data is None:
        abort(404)

    try:
        payload = bytes(data)
    except Exception:
        abort(404)

    content_type = image_doc.get('content_type') or 'application/octet-stream'
    resp = Response(payload, mimetype=content_type)
    resp.headers['Cache-Control'] = 'private, max-age=86400'
    filename = image_doc.get('file_name') or 'image'
    try:
        resp.headers['Content-Disposition'] = f'inline; filename="{filename}"'
    except Exception:
        pass
    return resp


def _get_user_file_by_id(db_ref, user_id: int, file_id: str) -> Optional[Dict[str, Any]]:
    """שליפת קובץ לפי ObjectId תוך וידוא בעלות משתמש."""
    if not file_id:
        return None
    try:
        obj_id = ObjectId(file_id)
    except (InvalidId, TypeError):
        return None
    try:
        return db_ref.code_snippets.find_one({'_id': obj_id, 'user_id': user_id})
    except Exception:
        return None


#: הסדר שקובע מהי "הגרסה האחרונה" של קובץ — **אובייקט מיון אחד**, ולא העתקים עם הערה.
#: ``version`` לבדו אינו מכריע: אין אינדקס ייחודי על ``(user_id, file_name, version)``, ושתי
#: שמירות מקבילות יכולות לקבל אותו מספר — ואז ``find_one`` היה מחזיר אחת מהן בלי שמישהו
#: קבע איזו. ``updated_at`` ואז ``_id`` מכריעים, כמו ב-``database/manager.py`` (בדיקת
#: "האם זו הגרסה האחרונה" של מסלול האינדוקס).
_LATEST_VERSION_SORT = [('version', DESCENDING), ('updated_at', DESCENDING), ('_id', DESCENDING)]


def _latest_active_version_doc(
    db_ref,
    user_id: int,
    file_name: str,
    projection: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """הגרסה הפעילה האחרונה של קובץ — הגדרה אחת לכל הריפו, במיון :data:`_LATEST_VERSION_SORT`.

    הכלל הזה היה כתוב פה פעמיים (``api_file_history`` ו-
    ``api_restore_file_version``), ועמוד הקובץ היה מוסיף עותק שלישי.
    ``projection`` קיים כדי שהעותק היחיד ישרת גם קורא שצריך את המסמך
    המלא (השחזור קורא ממנו שפה ותיאור) וגם קורא שצריך רק מספר — בלי
    ששני הקוראים יחזיקו כל אחד את הפילטר והמיון שלו.

    השגיאה **אינה** נבלעת: מי שקורא לכאן מסיק מהתשובה "זו הגרסה
    האחרונה או לא", ו-``None`` על כשל היה אומר "כן, האחרונה" על מסמך
    ישן — כלומר עמוד גרסה ישנה בלי באנר ועם כפתורי עריכה ומחיקה.
    """
    if not file_name:
        return None
    query = {
        'user_id': user_id,
        'file_name': file_name,
        'is_active': True,
    }
    if projection is None:
        return db_ref.code_snippets.find_one(query, sort=_LATEST_VERSION_SORT)
    return db_ref.code_snippets.find_one(query, projection, sort=_LATEST_VERSION_SORT)


def _resolve_file_doc_by_name(
    db_ref,
    user_id: int,
    file_name: str,
    projection: Dict[str, Any],
) -> Tuple[Optional[Dict[str, Any]], str]:
    """הקובץ הרגיל ששמו ``file_name``, כפי שמשתמש שמחזיק רק את השם מתכוון אליו — ``(doc, state)``.

    * ``'active'`` — ``doc`` הוא הגרסה הפעילה האחרונה (:func:`_latest_active_version_doc`).
    * ``'in_recycle_bin'`` — אין גרסה פעילה, ו-``doc`` הוא הגרסה האחרונה מבין אלה שבסל.
    * ``'not_found'`` — אין למשתמש קובץ בשם הזה ב-``code_snippets``. ``doc`` הוא ``None``.

    שני הקוראים: ``api_resolve_file_by_name`` (JSON — טופס השמירה והתצוגה המקדימה באוספים)
    ו-``open_file_by_name`` (הפניה — הקישורים באוספים). ההגדרה כאן אחת, כדי ש"קיים",
    "בסל" ו"לא קיים" יהיו אותה תשובה בשניהם.

    **שגיאת מסד עולה, ואינה נבלעת לתוך "לא נמצא".** ``api_resolve_file_by_name`` תפס עד
    נובמבר 2026 כל חריגה בשתי השאילתות והמשיך כאילו לא נמצא כלום. טופס השמירה
    (``resolveExisting`` ב-``file-form-manager.js``) קרא את זה כ"אין קובץ בשם הזה" ושמר
    בלי לשאול אם לדרוס; תשובת שגיאה מביאה אותו לשאלה "לא הצלחנו לבדוק" שנבנתה בשביל זה.

    ``projection`` חל על שתי השאילתות: הקוראים צריכים מזהה ומטא-דאטה, ולא את התוכן.
    """
    doc = _latest_active_version_doc(db_ref, user_id, file_name, projection)
    if doc:
        return doc, 'active'
    trashed_doc = db_ref.code_snippets.find_one(
        {
            'user_id': user_id,
            'file_name': file_name,
            '$or': [
                {'is_active': False},
                {'deleted_at': {'$exists': True}},
                {'deleted_expires_at': {'$exists': True}},
            ],
        },
        projection,
        sort=_LATEST_VERSION_SORT,
    )
    if trashed_doc:
        return trashed_doc, 'in_recycle_bin'
    return None, 'not_found'


def _file_view_endpoint(language: Any, file_name: Any) -> str:
    """התצוגה המרונדרת של קובץ, שעליה יושבים הפתקים שלו: ``md_preview`` או ``html_preview``.

    **Markdown קודם**, כי עד נובמבר 2026 זו הייתה התצוגה היחידה של פתקי קובץ: קובץ שעונה על שני הכללים (שפה אחת,
    סיומת של השני) ממשיך להיפתח איפה שנפתח עד היום. קובץ שאינו אף אחד מהשניים — גם הוא ``md_preview``, כמו
    קודם, והראוט ההוא מפנה אותו לעמוד הקובץ.
    """
    if _is_markdown_file(language, file_name):
        return 'md_preview'
    if _is_html_file(language, file_name):
        return 'html_preview'
    return 'md_preview'


#: השדות שהקישור הקבוע קורא ממסמך הקובץ: המזהה, והשפה והשם שקובעים את התצוגה (:func:`_file_view_endpoint`).
#: בלי ``code`` — קובץ גדול יכול להחזיק מגהבייטים.
_NOTE_TARGET_FILE_PROJECTION = {'_id': 1, 'file_name': 1, 'programming_language': 1}


def _note_file_target(db_ref, user_id: int, note: Dict[str, Any]) -> Tuple[str, str]:
    """לאן הקישור הקבוע של פתק על קובץ (``/note/<id>``) מפנה: ``(מזהה, endpoint)``.

    **המזהה** — הגרסה הפעילה האחרונה של **הקובץ**, ולא הגרסה שעליה הפתק נוצר. **ה-endpoint** — התצוגה שעליה
    הפתקים של הקובץ יושבים (:func:`_file_view_endpoint`): ``/md/`` לקובץ Markdown, ``/html/`` לקובץ HTML. שניהם
    נקבעים מאותו מסמך, באותן שאילתות — ההיטלה (:data:`_NOTE_TARGET_FILE_PROJECTION`) מביאה גם את השפה והשם. עד
    נובמבר 2026 ההפניה הייתה תמיד ל-``/md/``, כשהפתקים ישבו רק על תצוגת Markdown.

    פתק על קובץ מזוהה עם הקובץ לפי השם (``file_name`` ו-``scope_id``, ששינוי שם מעדכן —
    ``sync_sticky_notes_on_rename``, אחרי שינוי שם בבוט או של קובץ גדול בוובאפ; בוובאפ, שמירה
    של קובץ רגיל בשם חדש יוצרת קובץ חדש), ואילו ``file_id`` שבפתק הוא רק הגרסה שהייתה האחרונה
    כשהפתק נוצר: כל שמירה יוצרת מסמך חדש עם מזהה חדש. הפניה לפי ``file_id`` הובילה,
    מהתראה ומהפעמון, לגרסה ישנה של הקובץ.

    **בזמן הקריאה, ולא בכתיבה.** הפתקים אינם מתעדכנים בכל שמירה: קבצים נשמרים מכמה מסלולים,
    ומסלול אחד ששוכח לעדכן היה מחזיר את הבאג בשקט — וזו גם כתיבה למסד על כל שמירה, בשביל
    פתקים שרובם לא ייפתחו.

    * ``file_id`` הוא קובץ גדול של המשתמש (``large_files``) — הוא עצמו, **לפני** כל חיפוש לפי
      שם: לקובץ גדול אין גרסאות, והחיפוש לפי שם רואה רק את ``code_snippets`` — כלומר קובץ
      רגיל באותו שם היה נבחר במקומו. בכל מצב, גם בסל, כמו קודם.
    * יש ``file_name`` — הגרסה האחרונה לפי השם (:func:`_latest_active_version_doc`).
    * אין (פתק ישן) — השם נגזר מהמסמך שב-``file_id``, תחום ל-``user_id``.
    * אין גרסה פעילה (הקובץ בסל, מזהה פגום) — ה-``file_id`` השמור, כמו קודם, כדי שהקישור
      לא יישבר.

    כשל של המסד (``PyMongoError``) מחזיר גם הוא את ה-``file_id`` השמור, עם אזהרה בלוג:
    קישור לגרסה ישנה, עם הבאנר שלה, עדיף על קישור שבור. חריגה אחרת עולה.

    **התצוגה כשלא נקרא מסמך** — הסל, מזהה פגום, כשל של המסד: לפי השם בלבד (שפה לא ידועה). קובץ ``.html`` עדיין
    נפתח ב-``/html/``; קובץ HTML שהשם שלו בלי הסיומת נפתח ב-``/md/``, כמו כל פתק עד היום.
    """
    stored = str(note.get('file_id') or '')
    raw_name = note.get('file_name')
    name = raw_name.strip() if isinstance(raw_name, str) else ''
    try:
        stored_oid = ObjectId(stored)
    except (InvalidId, TypeError):
        stored_oid = None
    try:
        large_coll = getattr(db_ref, 'large_files', None)
        if stored_oid is not None and large_coll is not None:
            large_doc = large_coll.find_one({'_id': stored_oid, 'user_id': user_id}, _NOTE_TARGET_FILE_PROJECTION)
            if large_doc is not None:
                return stored, _file_view_endpoint(large_doc.get('programming_language'),
                                                   large_doc.get('file_name') or name)
        if not name and stored_oid is not None:
            stored_doc = db_ref.code_snippets.find_one(
                {'_id': stored_oid, 'user_id': user_id}, {'file_name': 1}
            )
            stored_name = (stored_doc or {}).get('file_name')
            name = stored_name.strip() if isinstance(stored_name, str) else ''
        latest = _latest_active_version_doc(db_ref, user_id, name, _NOTE_TARGET_FILE_PROJECTION) if name else None
    except PyMongoError:
        logger.warning("note permalink: latest file version lookup failed", exc_info=True)
        return stored, _file_view_endpoint(None, name)
    if isinstance(latest, dict) and latest.get('_id') is not None:
        return str(latest['_id']), _file_view_endpoint(latest.get('programming_language'),
                                                       latest.get('file_name') or name)
    return stored, _file_view_endpoint(None, name)


def _reject_when_not_latest_version(db_ref, user_id: int, file_id: str):
    """``None`` כשמותר להמשיך, או תשובת שגיאה כשהמסמך אינו הגרסה האחרונה.

    מיועד לראוטים שכותבים על **מסמך** בזמן שהמשתמש התכוון ל**קובץ**.
    ראוטים שכבר ממוענים לישות אינם צריכים את זה: ``api_toggle_favorite``
    ו-``api_toggle_pin`` משתמשים ב-``_id`` רק כדי לגזור ``file_name``,
    ואז מריצים ``update_many`` על ``user_id`` + ``file_name`` — ולכן הם
    נכונים גם כשהמזהה שייך לגרסה ישנה.

    כשל בשליפה **אינו** מאשר את הפעולה: אם אי אפשר לקבוע מהי הגרסה
    האחרונה, הכתיבה נחסמת. זה הצד השמרני, כי הכתיבה כאן אינה יוצרת
    גרסה ואין ממה לשחזר.
    """
    try:
        doc = db_ref.code_snippets.find_one(
            {'_id': ObjectId(file_id), 'user_id': user_id},
            {'version': 1, 'file_name': 1, 'is_active': 1},
        )
    except (InvalidId, TypeError):
        return None  # מזהה פגום — ``update_file_metadata_in`` מדווח עליו
    except Exception:
        logger.warning("could not verify the target version before a metadata write",
                       extra={"file_id": file_id}, exc_info=True)
        return jsonify({'ok': False, 'error': 'לא ניתן לאמת את גרסת הקובץ'}), 503

    if not isinstance(doc, dict):
        return None  # לא נמצא — הפונקציה שמתחת מחזירה 404 עם הודעה משלה

    if doc.get('is_active') is False:
        # קובץ בסל: אין לו "גרסה פעילה אחרונה", ולכן השוואת המספרים
        # למטה הייתה מאשרת את הכתיבה. היא נחסמת ממילא בפילטר של
        # ``update_file_metadata_in``, אבל שם היא חוזרת כ"לא נמצא" —
        # תשובה שאינה אומרת למשתמש שהקובץ בסל.
        return jsonify({
            'ok': False,
            'error': 'הקובץ נמצא בסל המיחזור; שחזרו אותו לפני עדכון',
        }), 409

    current = normalized_version(doc.get('version'))
    if current is None:
        return None  # אוסף בלי מספור גרסאות

    try:
        latest = _latest_active_version_doc(
            db_ref, user_id, (doc.get('file_name') or '').strip(), {'version': 1})
    except Exception:
        logger.warning("could not resolve the latest version before a metadata write",
                       extra={"file_id": file_id}, exc_info=True)
        return jsonify({'ok': False, 'error': 'לא ניתן לאמת את גרסת הקובץ'}), 503

    latest_version = normalized_version((latest or {}).get('version'))
    if latest_version is not None and latest_version > current:
        return jsonify({
            'ok': False,
            'error': 'הבקשה מתייחסת לגרסה ישנה של הקובץ; עדכנו את הגרסה העדכנית',
        }), 409
    return None


def _file_version_context(
    db_ref,
    user_id: int,
    doc: Dict[str, Any],
    kind: str,
) -> Optional[Dict[str, Any]]:
    """ההקשר שהבאנר בראש עמוד הקובץ צריך — או ``None`` כשאין מה להציג.

    שלושה מצבים, ורק שניים מהם מחזירים ערך:

    * ``trashed`` — המסמך אינו פעיל. העברה לסל מסמנת ``is_active: False``
      ל**כל** הגרסאות של אותו שם קובץ יחד (ראו ``file_deletion``), ולכן
      אין לקובץ כזה "גרסה אחרונה פעילה" ו"גרסה N מתוך M" היה שקר.
      הפעולה הנכונה היא שחזור הקובץ מהסל, ולא הוספת גרסה חדשה לקובץ
      שאמור להיות מחוק.
    * ``old`` — יש גרסה פעילה מאוחרת יותר. זה הבאנר המלא.
    * ``duplicate`` — מסמך פעיל **נוסף** עם אותו מספר גרסה כמו הנוכחית: שתי שמירות מקבילות
      קיבלו אותו מספר (אין אינדקס ייחודי עליו), ו-:data:`_LATEST_VERSION_SORT` בחר את השני.
      ההכרעה היא לפי ``_id`` מול המסמך הנבחר — לא לפי המספר, שבתיקו היה מסמן את שניהם
      כנוכחיים בזמן שהקישור הקבוע של פתק מפנה רק לאחד. אין כאן השוואה ושחזור: שניהם
      עובדים לפי מספר גרסה, ובתיקו הוא אינו מבחין בין המסמכים.
    * ``unknown`` — השאילתה נכשלה. **לא נבלע ולא 500:** העמוד עצמו
      נשלף בהצלחה ואין סיבה להפיל אותו, אבל גם אין דרך לומר "זו הגרסה
      העדכנית". לכן הכשל הופך למצב מוצהר — הבאנר אומר שלא ניתן לוודא,
      והפעולות שמשנות מצב נסגרות בדיוק כמו בגרסה ישנה.
    * ``None`` — זו הגרסה העדכנית, או שאין כאן מושג של גרסה בכלל.

    ``large_files`` הוא אוסף דריסה ואין בו שדה ``version``; לכן לא רק
    שהתשובה היא ``None``, אלא שהשאילתה על הגרסה האחרונה אינה רצה עבורו.
    """
    if kind != "regular":
        return None

    if doc.get('is_active') is False:
        return {'state': 'trashed'}

    current = normalized_version(doc.get('version'))
    if current is None:
        return None

    file_name = (doc.get('file_name') or '').strip()
    try:
        latest = _latest_active_version_doc(
            db_ref,
            user_id,
            file_name,
            {'version': 1},
        )
    except Exception:
        logger.warning(
            "could not resolve the latest version; showing the page as unverified",
            extra={"file_name": file_name, "user_id": user_id},
            exc_info=True,
        )
        return {'state': 'unknown', 'version': current}
    latest_version = normalized_version((latest or {}).get('version'))
    if latest_version is None or latest_version < current:
        return None
    if latest_version == current:
        if latest.get('_id') == doc.get('_id'):
            return None
        return {
            'state': 'duplicate',
            'version': current,
            'latest_version': latest_version,
            'latest_file_id': str(latest.get('_id')),
        }

    return {
        'state': 'old',
        'version': current,
        'latest_version': latest_version,
        'latest_file_id': str(latest.get('_id')),
        # ``version_created_at`` ולא ``updated_at``: השני הוא שדה של הקובץ
        # ובר-שינוי. הפורמוט עובר דרך ``format_datetime_display`` כדי
        # שהתאריך יומר לאזור התצוגה ולא רק יתויג — ראו PR #3228.
        'saved_at': format_datetime_display(version_created_at(doc)),
    }


def _latest_file_doc_by_id(
    db_ref,
    user_id: int,
    file_id: str,
) -> Tuple[Optional[Dict[str, Any]], str, str]:
    """המסמך שמחזיק את התוכן העדכני של **הקובץ** ש-``file_id`` שייך אליו.

    ``file_id`` הוא ``_id`` של מסמך, וכל שמירה של קובץ רגיל יוצרת מסמך חדש
    עם ``_id`` חדש. מזהה שנכתב לדף כשהדף נטען — בכרטיס בעמוד הקבצים, או
    בשורה באוסף — מצביע לכן על הגרסה שהייתה האחרונה **אז**, ומאז ייתכן
    שנשמרה גרסה חדשה (מהבוט, מטאב אחר, מסוכן דרך ה-MCP). מי ששואל "מה יש
    בקובץ" — התצוגה המקדימה בכרטיס וההעתקה ממנה — צריך את הגרסה הפעילה
    האחרונה, ולכן המזהה משמש כאן רק כדי לגזור את שם הקובץ, כמו ב-
    ``api_toggle_favorite``.

    מחזיר ``(doc, kind, problem)``:

    * ``problem`` ריק — ``doc`` הוא המסמך העדכני, ו-``kind`` כמו ב-
      ``_get_user_any_file_by_id``.
    * ``'in_recycle_bin'`` — המסמך שבמזהה אינו פעיל, ואין לקובץ גרסה פעילה.
    * ``'not_found'`` — אין למשתמש מסמך כזה. גם כשל של המסד בשליפה הראשונה
      מגיע לכאן, כי ``_get_user_any_file_by_id`` בולע אותו ומחזיר "לא נמצא".

    ``large_files`` נשמר במקום ואין בו גרסאות, ולכן שם המסמך הוא הקובץ.
    מסמך שאינו בסל ושאין בשמו גרסה פעילה — למשל מסמך ישן בלי השדה
    ``is_active`` — הוא הקובץ עצמו, כמו ב-``_file_version_context``.

    כשל בשליפת הגרסה האחרונה **עולה** (``PyMongoError`` מ-
    ``_latest_active_version_doc``): החלופה — להחזיר את המסמך שבמזהה — היא
    בדיוק התוכן הישן שהפונקציה הזו קיימת כדי לא להחזיר.
    """
    doc, kind = _get_user_any_file_by_id(db_ref, user_id, file_id)
    if not doc:
        return None, "", "not_found"
    if kind != "regular":
        return doc, kind, ""

    file_name = (doc.get('file_name') or '').strip()
    latest = _latest_active_version_doc(db_ref, user_id, file_name, {'_id': 1})
    if latest is None:
        if doc.get('is_active') is False:
            return None, "", "in_recycle_bin"
        return doc, kind, ""
    if latest.get('_id') == doc.get('_id'):
        return doc, kind, ""

    fresh = db_ref.code_snippets.find_one({'_id': latest.get('_id'), 'user_id': user_id})
    if not isinstance(fresh, dict):
        # הגרסה נמחקה בין שתי השאילתות.
        return None, "", "not_found"
    return fresh, kind, ""


_LIVE_PREVIEW_MAX_BYTES = 200 * 1024  # 200KB כדי למנוע תקיעות ברינדור
_LIVE_PREVIEW_ALLOWED_SCHEMES = {"http", "https", "mailto", "tel"}
_LIVE_PREVIEW_ALLOWED_DATA_PREFIXES = ("data:image/",)
_LIVE_PREVIEW_BASE_ALLOWED_TAGS = {
    "p",
    "strong",
    "em",
    "ul",
    "ol",
    "li",
    "pre",
    "code",
    "blockquote",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "table",
    "thead",
    "tbody",
    "tfoot",
    "tr",
    "td",
    "th",
    "hr",
    "br",
    "span",
    "div",
    "img",
    "a",
    "kbd",
    "mark",
    "del",
    "ins",
    "code",
}
_LIVE_PREVIEW_HTML_ALLOWED_TAGS = _LIVE_PREVIEW_BASE_ALLOWED_TAGS.union(
    {
        # מבנה מסמך HTML בסיסי
        "html",
        "head",
        "body",
        "title",
        "meta",
        # תגיות מבניות
        "section",
        "article",
        "header",
        "footer",
        "nav",
        "main",
        "figure",
        "figcaption",
        "video",
        "audio",
        "source",
        "canvas",
        "svg",
        "path",
        "circle",
        "rect",
        "line",
        "polyline",
        "polygon",
        "g",
        "defs",
        "use",
        "small",
        "sup",
        "sub",
        "label",
        "input",
        "textarea",
        "button",
        "select",
        "option",
        "form",
        "fieldset",
        "legend",
        "details",
        "summary",
        "dl",
        "dt",
        "dd",
        "style",
    }
)
_LIVE_PREVIEW_GLOBAL_ATTRS = {
    "class",
    "id",
    "dir",
    "lang",
    "title",
    "role",
    "tabindex",
    "aria-label",
    "aria-hidden",
    "aria-expanded",
    "aria-controls",
    "aria-describedby",
    "aria-live",
}
_LIVE_PREVIEW_ELEMENT_ATTRS = {
    # מבנה מסמך HTML
    "html": {"lang", "dir"},
    # הערה: http-equiv הוסר כי מאפשר open redirect דרך meta refresh
    "meta": {"charset", "name", "content", "property"},
    # קישורים ותמונות
    "a": {"href", "target", "rel"},
    "img": {"src", "alt", "title", "width", "height", "loading"},
    # קוד וטבלאות
    "code": {"class"},
    "pre": {"class"},
    "table": {"class"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan", "scope"},
    # מדיה
    "video": {"controls", "autoplay", "loop", "muted", "poster"},
    "audio": {"controls", "autoplay", "loop", "muted"},
    "source": {"src", "type"},
    # SVG
    "svg": {"xmlns", "width", "height", "viewBox", "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin"},
    "path": {"d", "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin"},
    "rect": {"x", "y", "width", "height", "rx", "ry", "fill", "stroke", "stroke-width"},
    "circle": {"cx", "cy", "r", "fill", "stroke", "stroke-width"},
    "line": {"x1", "y1", "x2", "y2", "stroke", "stroke-width"},
    "polyline": {"points", "fill", "stroke", "stroke-width"},
    "polygon": {"points", "fill", "stroke", "stroke-width"},
    "g": {"fill", "stroke", "transform"},
    # הערה: xlink:href הוסר כי עוקף סניטציית URL
    "use": {"href"},
    # טפסים
    "button": {"type", "disabled"},
    "input": {"type", "name", "value", "placeholder", "checked", "disabled"},
    "textarea": {"name", "rows", "cols", "placeholder", "disabled"},
    "select": {"name", "multiple", "size", "disabled"},
    "option": {"value", "selected", "disabled"},
    "form": {"method", "action"},
}
_LIVE_PREVIEW_BLOCKED_TAGS = {"script", "iframe", "embed", "object", "base", "link"}
_LIVE_PREVIEW_URL_ATTRS = {
    "href": False,
    "src": True,
    "poster": True,
    "action": False,
}
# SVG attributes שדורשים case-preservation (lowercase -> correct case)
_LIVE_PREVIEW_CASE_SENSITIVE_ATTRS = {
    "viewbox": "viewBox",
}
_PYGMENTS_PREVIEW_FORMATTER = HtmlFormatter(style="friendly", cssclass="codehilite", wrapcode=True)
_PYGMENTS_PREVIEW_CSS = _PYGMENTS_PREVIEW_FORMATTER.get_style_defs(".codehilite")


def _is_safe_preview_url(value: str, *, allow_data_uri: bool) -> bool:
    val = (value or "").strip()
    if not val:
        return False
    lowered = val.lower()
    if lowered.startswith("javascript:"):
        return False
    if lowered.startswith("//"):
        return False
    if lowered.startswith("data:"):
        if not allow_data_uri:
            return False
        return any(lowered.startswith(prefix) for prefix in _LIVE_PREVIEW_ALLOWED_DATA_PREFIXES)
    if lowered.startswith(("#", "./", "../")):
        return True
    if lowered.startswith("/"):
        return True
    parsed = urlparse(val)
    if parsed.scheme:
        return parsed.scheme.lower() in _LIVE_PREVIEW_ALLOWED_SCHEMES
    return True


def _sanitize_preview_html(
    raw_html: str,
    *,
    profile: str,
) -> str:
    """
    Sanitizes HTML שמוחזר לתצוגה חיה.

    profile:
        - "markdown": מכלול תגיות בסיסי, ללא style.
        - "html": מאפשר תגיות מבניות ו-attribs נוספים.
        - "code": זהה ל-markdown אך אוכף div/span עם class.
    """
    if not raw_html:
        return ""
    allowed_tags = _LIVE_PREVIEW_BASE_ALLOWED_TAGS if profile in {"markdown", "code"} else _LIVE_PREVIEW_HTML_ALLOWED_TAGS
    allow_inline_styles = profile == "html"
    soup = BeautifulSoup(raw_html, "html.parser")
    for blocked in _LIVE_PREVIEW_BLOCKED_TAGS:
        for element in soup.find_all(blocked):
            element.decompose()
    for tag in soup.find_all(True):
        name = (tag.name or "").lower()
        if name not in allowed_tags:
            tag.unwrap()
            continue
        cleaned_attrs: Dict[str, Any] = {}
        tag_attrs = dict(tag.attrs or {})
        allowed_for_tag = _LIVE_PREVIEW_ELEMENT_ATTRS.get(name, set())
        # יצירת set של lowercase לבדיקה
        allowed_for_tag_lower = {a.lower() for a in allowed_for_tag}
        for attr_name, attr_value in tag_attrs.items():
            attr_lower = attr_name.lower()
            if attr_lower.startswith("on"):
                continue
            if attr_lower == "style" and not allow_inline_styles:
                continue
            if attr_lower not in allowed_for_tag_lower and attr_lower not in _LIVE_PREVIEW_GLOBAL_ATTRS:
                if attr_lower.startswith("aria-") or attr_lower.startswith("data-"):
                    pass
                elif not (allow_inline_styles and attr_lower == "style"):
                    continue
            value = attr_value
            if isinstance(value, list):
                # BeautifulSoup מחזיר class כרשימה - צריך לאחד את כל הערכים
                value = ' '.join(str(v) for v in value)
            value_str = str(value)
            if attr_lower in _LIVE_PREVIEW_URL_ATTRS:
                allow_data = _LIVE_PREVIEW_URL_ATTRS[attr_lower]
                if not _is_safe_preview_url(value_str, allow_data_uri=allow_data):
                    continue
            # שמירה על casing מקורי עבור SVG attributes כמו viewBox
            final_attr_name = _LIVE_PREVIEW_CASE_SENSITIVE_ATTRS.get(attr_lower, attr_lower)
            cleaned_attrs[final_attr_name] = value_str
        tag.attrs = cleaned_attrs
    return soup.decode()


def _render_markdown_preview(text: str) -> Tuple[str, str]:
    md = Markdown(
        extensions=[
            "extra",
            "codehilite",
            "tables",
            "sane_lists",
            "toc",
            "admonition",
            # קישור שמוביל לעמוד נפתח בלשונית חדשה — אותו כלל כמו בכל רנדרר בדפדפן (``services/md_link_target.py``)
            LinkTargetExtension(),
        ],
        # ברירת המחדל של ``codehilite`` היא לנחש שפה לבלוק בלי תג (``guess_lang``, Markdown 3.9). כאן לא מנחשים, כמו בתצוגת
        # המסמך (``safe-highlight.js``), כדי שאותו מסמך לא ייצבע במצב הקריאה אחרת.
        extension_configs={"codehilite": {"guess_lang": False}},
        output_format="html5",
    )
    try:
        md.preprocessors.deregister("html_block")
    except Exception:
        pass
    try:
        md.inlinePatterns.deregister("html")
    except Exception:
        try:
            md.inlinePatterns.deregister("inlinehtml")
        except Exception:
            pass
    rendered = md.convert(text or "")
    sanitized = _sanitize_preview_html(rendered, profile="markdown")
    return sanitized, _PYGMENTS_PREVIEW_CSS


def _render_code_preview(text: str, language: str) -> Tuple[str, str]:
    code = text or ""
    lexer = None
    try:
        if language:
            lexer = get_lexer_by_name(language, stripall=False)
    except ClassNotFound:
        lexer = None
    if lexer is None:
        try:
            lexer = guess_lexer(code)
        except Exception:
            lexer = TextLexer()
    highlighted = highlight(code, lexer, _PYGMENTS_PREVIEW_FORMATTER)
    sanitized = _sanitize_preview_html(highlighted, profile="code")
    return sanitized, _PYGMENTS_PREVIEW_CSS


def _render_html_preview(text: str) -> str:
    return _sanitize_preview_html(text or "", profile="html")


def _resolve_preview_mode(language: str, mode_hint: str) -> str:
    normalized_hint = (mode_hint or "").strip().lower()
    if normalized_hint in {"markdown", "html", "code"}:
        return normalized_hint
    if language in _MARKDOWN_LANGUAGES:
        return "markdown"
    if language in {"html", "htm"}:
        return "html"
    return "code"


def _normalize_preview_language(language: Optional[str], file_name: Optional[str]) -> str:
    lang = (language or "").strip().lower()
    if not lang or lang == "text":
        try:
            detected = detect_language_from_filename(file_name or "")
        except Exception:
            detected = None
        if detected:
            lang = detected.lower()
    return lang or "text"


@app.route('/api/preview/live', methods=['POST'])
@login_required
@traced("preview.live")
def api_live_preview():
    """
    רינדור לייב של תוכן העורך עבור מצב Split View.

    התגובה מחזירה HTML מסונן + מידע עזר (CSS ל-Pygments וכו').
    """
    start = time.perf_counter()
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        payload = {}
    content = payload.get('content')
    if not isinstance(content, str):
        return jsonify({'ok': False, 'error': 'missing_content'}), 400
    normalized_content = content.replace('\r\n', '\n')
    if not normalized_content.strip():
        return jsonify({'ok': False, 'error': 'empty_content'}), 400
    try:
        payload_size = len(normalized_content.encode('utf-8'))
    except Exception:
        payload_size = len(normalized_content)
    if payload_size > _LIVE_PREVIEW_MAX_BYTES:
        return jsonify({'ok': False, 'error': 'content_too_large', 'limit': _LIVE_PREVIEW_MAX_BYTES}), 413
    language = _normalize_preview_language(payload.get('language'), payload.get('file_name'))
    resolved_mode = _resolve_preview_mode(language, payload.get('mode'))
    html = ''
    css_bundle: List[str] = []
    presentation = 'fragment'
    try:
        if resolved_mode == 'markdown':
            html, css = _render_markdown_preview(normalized_content)
            if css:
                css_bundle.append(css)
        elif resolved_mode == 'html':
            html = _render_html_preview(normalized_content)
            presentation = 'iframe'
        else:
            html, css = _render_code_preview(normalized_content, language)
            if css:
                css_bundle.append(css)
    except Exception as exc:
        try:
            logger.exception("live_preview_render_failed", extra={'mode': resolved_mode, 'error': str(exc)})
        except Exception:
            pass
        return jsonify({'ok': False, 'error': 'render_failed'}), 500
    duration_ms = int((time.perf_counter() - start) * 1000)
    meta: Dict[str, Any] = {
        'language': language,
        'mode': resolved_mode,
        'bytes': payload_size,
        'characters': len(normalized_content),
        'duration_ms': duration_ms,
    }
    if css_bundle:
        meta['styles'] = css_bundle
    return jsonify({
        'ok': True,
        'mode': resolved_mode,
        'presentation': presentation,
        'html': html,
        'meta': meta,
    })


@app.route('/api/file/<file_id>/preview')
@login_required
@traced("file.preview")
def file_preview(file_id):
    """מחזיר preview (עד 20 שורות ראשונות) של קובץ קוד כ-HTML מודגש.

    שימושי להצגה מהירה בתוך כרטיס בעמוד הקבצים, ללא ניווט לעמוד מלא.

    התצוגה היא של הגרסה הפעילה האחרונה של הקובץ, גם כש-``file_id`` שייך
    לגרסה ישנה יותר — ראו ``_latest_file_doc_by_id``. התשובה מחזירה את
    ``version`` ואת ``file_id`` של מה שהוצג, כדי שהכרטיס יאמר איזו גרסה
    זו ו"פתח דף מלא" יפתח אותה.
    """
    db = get_db()
    if db is None:
        # ``get_db`` מחזיר ``None`` כשאין חיבור. בלי הבדיקה, ``_get_user_any_file_by_id``
        # היה מחזיר "לא נמצא" על קובץ שקיים.
        return jsonify({'ok': False, 'error': 'service_unavailable'}), 503
    user_id = session['user_id']

    # שליפת הקובץ למשתמש הנוכחי (רגיל או large_files)
    try:
        file, kind, problem = _latest_file_doc_by_id(db, user_id, file_id)
    except PyMongoError as e:
        logger.exception("DB error fetching file preview", extra={
            "file_id": file_id,
            "user_id": user_id,
            "error": str(e),
        })
        return jsonify({'ok': False, 'error': 'Database error'}), 500

    if not file:
        return jsonify({'ok': False, 'error': problem}), 404

    code = (file.get('code') or file.get('content') or '') or ''
    language = (file.get('programming_language') or 'text').lower()

    if not code.strip():
        return jsonify({'ok': False, 'error': 'File is empty'}), 400

    # אם נשמר כ-text אבל הסיומת .md – תייג כ-markdown לתצוגה נכונה
    try:
        if (not language or language == 'text') and str(file.get('file_name') or '').lower().endswith('.md'):
            language = 'markdown'
    except Exception:
        pass

    # הגבלת גודל עבור preview כדי להגן על הלקוח (נמדד בבייטים)
    MAX_PREVIEW_SIZE = 100 * 1024  # 100KB
    try:
        size_bytes = len(code.encode('utf-8', errors='replace'))
    except Exception:
        # הגנה קיצונית: אם אירעה תקלה חריגה, נ fallback לאורך התווים
        size_bytes = len(code)
    if size_bytes > MAX_PREVIEW_SIZE:
        return jsonify({'ok': False, 'error': 'File too large for preview', 'size': size_bytes}), 413

    # מניעת תצוגת קבצים בינאריים
    if is_binary_file(code, file.get('file_name', '')):
        return jsonify({'ok': False, 'error': 'Binary file cannot be previewed'}), 400

    # בניית קטע התצוגה – 20 שורות ראשונות
    lines = code.split('\n')
    total_lines = len(lines)
    preview_lines = min(20, total_lines)
    preview_code = '\n'.join(lines[:preview_lines])

    # הדגשת תחביר
    try:
        lexer = get_lexer_by_name(language, stripall=True)
    except ClassNotFound:
        try:
            lexer = guess_lexer(preview_code)
        except ClassNotFound:
            lexer = get_lexer_by_name('text')

    _theme = get_current_theme()
    style_name = get_pygments_style(_theme)
    formatter = HtmlFormatter(
        style=style_name,
        linenos=False,
        cssclass='preview-highlight',
        nowrap=False,
    )
    try:
        highlighted_html = highlight(preview_code, lexer, formatter)
        css = formatter.get_style_defs('.preview-highlight')
        import re as _re
        text_only = _re.sub(r'<[^>]+>', '', highlighted_html or '').strip()
        if not text_only:
            raise ValueError('empty highlighted preview')
    except Exception:
        formatter = HtmlFormatter(
            noclasses=True,
            linenos=False,
            cssclass='preview-highlight',
            nowrap=False,
        )
        highlighted_html = highlight(preview_code, lexer, formatter)
        css = ''

    return jsonify({
        'ok': True,
        'highlighted_html': highlighted_html,
        'syntax_css': css,
        'total_lines': total_lines,
        'preview_lines': preview_lines,
        'language': language,
        'has_more': total_lines > preview_lines,
        'file_id': str(file.get('_id')),
        'version': normalized_version(file.get('version')) if kind == 'regular' else None,
    })


@app.route('/api/file/<file_id>/content')
@login_required
@traced("file.content")
def api_file_content(file_id):
    """התוכן המלא של הקובץ — של הגרסה הפעילה האחרונה, בשביל העתקה ללוח.

    הצרכן הוא כפתור ההעתקה בתצוגה המקדימה של כרטיס
    (``webapp/static/js/card-preview.js``). הוא קורא לכאן **ברגע הלחיצה** עם
    המזהה שבכרטיס, ומקבל את מה ששמור עכשיו — גם אם התצוגה נפתחה לפני שנשמרה
    גרסה חדשה. למה המזהה לבדו אינו מספיק: ``_latest_file_doc_by_id``.

    ``Cache-Control: no-store``: זה התוכן הפרטי של הקובץ, ותשובה שנשמרה
    במטמון הייתה מחזירה את מה ששמור **אז**.
    """
    db = get_db()
    if db is None:
        return jsonify({'ok': False, 'error': 'service_unavailable'}), 503
    user_id = session['user_id']

    try:
        doc, kind, problem = _latest_file_doc_by_id(db, user_id, file_id)
    except PyMongoError:
        logger.exception("DB error resolving the latest version for copy", extra={"file_id": file_id})
        return jsonify({'ok': False, 'error': 'db_error'}), 500

    if not doc:
        return jsonify({'ok': False, 'error': problem}), 404

    resp = jsonify({
        'ok': True,
        'code': (doc.get('code') or doc.get('content') or ''),
        'version': normalized_version(doc.get('version')) if kind == 'regular' else None,
    })
    resp.headers['Cache-Control'] = 'no-store'
    return resp


def _read_back_file_tags(user_id: int, doc_id: Any) -> Optional[List[str]]:
    """התגיות של המסמך כפי שהן שמורות **עכשיו**, בקריאה חוזרת מהמסד.

    זה מה ש-``quick-update`` מחזיר בשדה ``tags``, ולא את מה שנשלח לכתיבה:
    הלקוח מציג אותו במקום מה שהמשתמש הקליד, כי השרת מנרמל
    (``file_tags.normalize_quick_update_tags``). קוראים את המצב ולא מהדהדים
    את הבקשה — אותה תבנית כמו ``mcp_server/backend.py:save_file``.

    ``None`` כשאי אפשר לקרוא: שגיאת מסד (נרשמת), מסמך שנעלם בין הכתיבה
    לקריאה, או ``tags`` שאינו רשימת מחרוזות. הכתיבה עצמה כבר קרתה ונבדקה
    (``ok``), ולכן זה אינו כשל של הבקשה — הלקוח שמקבל ``None`` טוען את העמוד
    מחדש במקום להציג ניחוש.

    **``PyMongoError`` ולא ``Exception``:** ``None`` הוא המצב של "המסד לא נתן
    לקרוא". באג — מזהה פגום, חתימה שהשתנתה, דמה בלי ``find_one`` — אינו
    המצב הזה, והוא עולה הלאה במקום לקבל את התווית שלו
    (``RECURRING-PATTERNS.md`` R10).
    """
    try:
        doc = get_db().code_snippets.find_one(
            {'_id': ObjectId(str(doc_id)), 'user_id': user_id},
            {'tags': 1},
        )
    except PyMongoError:
        logger.warning("quick update: reading the stored tags back failed",
                       extra={"file_id": str(doc_id)}, exc_info=True)
        return None
    if not isinstance(doc, dict):
        return None
    tags = doc.get('tags')
    if tags is None:
        return []
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        return None
    return tags


@app.route('/api/file/<file_id>/quick-update', methods=['POST'])
@login_required
def api_file_quick_update(file_id):
    """
    עדכון מהיר של תיאור ו/או תגיות לקובץ.
    Body: { "description": "...", "tags": "tag1, #tag2" }

    ``tags`` הוא שורת טקסט — כך שולחים אותו מודאל התגיות בעמוד הקובץ
    והעריכה המהירה בדשבורד — או רשימת מחרוזות. החיתוך והנרמול:
    ``file_tags.normalize_quick_update_tags``. כשהתגיות נכללו בעדכון, התשובה
    נושאת ``tags`` — התגיות כפי שנשמרו, בקריאה חוזרת מהמסד
    (``_read_back_file_tags``), או ``null`` כשהקריאה החוזרת נכשלה.

    ``updated_at`` נחתם **רק כשהתיאור נכלל בעדכון**. הוא מציין מתי התוכן,
    התיאור או השם השתנו, ותגיות הן מטא-דאטה — כמו מועדפים ונעיצה — ולכן
    שינוי שלהן אינו "עריכה" של הקובץ. ראו ``docs/database/detailed-schema.rst``.

    **מה שנגזר מזה:** מתוך שתי קבוצות "דורש טיפול", רק אחת מושפעת. קובץ
    שנמצא שם בגלל תיאור או תגיות חסרים יוצא משם ברגע שהם נוספים, בלי קשר
    לחותמת. קובץ שנמצא שם בגלל "לא עודכן זמן רב" (``updated_at`` ישן, ורק
    לקבצים שכבר יש להם תיאור ותגיות) **יישאר שם** אחרי שינוי תגיות בלבד.
    להסרה מהרשימה בלי לזייף עריכה יש מסלול ייעודי:
    ``POST /api/file/<file_id>/dismiss-attention``.

    **הכתיבה עצמה יושבת ב-**\\ ``database.repository.update_file_metadata_in``,
    לא כאן. הראוט אחראי על מה ששייך ל-HTTP — פענוח ה-body, נורמליזציה של
    הקלט, ותרגום קוד שגיאה לסטטוס — ומעביר הלאה ערכים מוכנים. עד ש-
    ``codekeeper_update_file_description`` נוסף ב-MCP, "כאן" היה המקום
    היחיד שכתב תיאור בלי גרסה; משנוסף כלי שני, המשך החזקת ``update_one``
    מקומי היה אומר שני עותקים של אותה כתיבה, שרק אחד מהם יקבל את התיקון
    הבא.

    **תיאור ארוך מ-**\\ ``FILE_DESCRIPTION_MAX_CHARS`` **נדחה ואינו נחתך:** 400 עם הודעה,
    ``max_chars`` ו-``actual_chars``, ושום שדה לא נכתב — גם לא התגיות שנשלחו איתו. טקסט
    שזהה לתיאור השמור עובר בכל אורך. עד ינואר 2027 הראוט חתך ל-500 וענה "נשמר".

    **קובץ גדול — התיאור בלבד.** הוא יושב ב-``large_files``, ולכן כשהמזהה אינו ב-
    ``code_snippets`` הכתיבה הולכת לשם. בקשה שנושאת תגיות לא מגיעה לשם: "עדכן תגיות" אינו
    מוצע לקובץ גדול (``view_file.html``), ו-``_read_back_file_tags`` קוראת רק מ-``code_snippets``.
    """
    try:
        # ייבוא בתוך הראוט, כמו ``from database import db as _db`` בשאר
        # הקובץ. **נמדד ולא הונח:** ייבוא ברמת המודול הפיל את
        # ``import webapp.app`` בסביבה בלי ``MONGODB_URL`` — היום הוא עובר
        # שם, וה-``try/except`` סביב ``HEAVY_FIELDS_EXCLUDE_PROJECTION``
        # בראש הקובץ קיים בדיוק בשביל המצב הזה.
        #
        # ובלי ``try/except`` סביבו, בניגוד לאותו projection: קבוע אפשר
        # לשכפל ועדיין לקבל התנהגות נכונה, ופונקציה — לא. כשל ייבוא כאן
        # יגיע כ-500, ולא כ"נשמר" על כתיבה שלא קרתה.
        from database.repository import update_file_metadata_in

        user_id = session['user_id']

        data = request.get_json() or {}
        if not isinstance(data, dict):
            # גוף JSON שאינו אובייקט (רשימה, מספר) — עד כאן ``data.get`` נפל
            # עליו ב-500 (``bugbot-rules/external-input-isinstance.md``).
            return jsonify({'ok': False, 'error': 'גוף הבקשה אינו תקין'}), 400
        # dict ולא שני משתנים עם סנטינל: שדה שלא נשלח פשוט אינו נמצא כאן,
        # וברירת המחדל של הפונקציה (``_UNSET``) נשארת בתוקף. כך גם אין
        # צורך לייבא שם פרטי ממודול אחר.
        fields: Dict[str, Any] = {}

        if 'description' in data:
            raw_description = data.get('description')
            if raw_description is None:
                raw_description = ''
            if not isinstance(raw_description, str):
                # מספר או רשימה נפלו עד כאן ב-``strip`` ל-500.
                return jsonify({'ok': False, 'error': 'תיאור לא תקין'}), 400
            fields['description'] = raw_description.strip()

        if 'tags' in data:
            # שורת טקסט (כמו שהמודאלים שולחים) או רשימת מחרוזות. החיתוך
            # והנרמול ב-``file_tags.normalize_quick_update_tags``; ``None`` הוא
            # ערוץ הכשל שלה — צורה לא תקינה נדחית, ואינה מומרת בשקט.
            clean_tags = normalize_quick_update_tags(data.get('tags'))
            if clean_tags is None:
                return jsonify({'ok': False, 'error': 'תגיות לא תקינות'}), 400
            fields['tags'] = clean_tags

        # **הכתיבה כאן ממוענת למסמך, והמסך קורא את הישות.**
        # ``update_file_metadata_in`` עושה ``$set`` על המסמך שזוהה
        # ולא יוצרת גרסה, בעוד שהרשימות והחיפוש מקבצות לגרסה האחרונה
        # לכל שם קובץ. לכן תיאור שנכתב על מסמך שאינו הגרסה האחרונה
        # **נשמר ואינו מוצג בשום מסך** — שינוי שנעלם בלי הודעת שגיאה.
        # זה ``bugbot-rules/logical-entity-vs-version-document.md`` §1.
        #
        # הסתרת הכפתור בעמוד של גרסה ישנה אינה ההגנה: היא מה שהמשתמש
        # רואה, וזה מה שמכריע.
        guard = _reject_when_not_latest_version(get_db(), user_id, file_id)
        if guard is not None:
            return guard

        db = get_db()
        result = update_file_metadata_in(
            db.code_snippets,
            user_id,
            file_id=file_id,
            **fields,
        )
        # "לא נמצא" ב-``code_snippets`` הוא התשובה הרגילה על קובץ גדול, ולא כשל.
        # כשל של המסד חוזר כ-``update_failed`` ואינו מגיע לכאן.
        large_coll = getattr(db, 'large_files', None)
        if result.get('error') == 'not_found' and 'tags' not in fields and large_coll is not None:
            result = update_file_metadata_in(
                large_coll,
                user_id,
                file_id=file_id,
                versioned=False,
                **fields,
            )

        if not result.get('ok'):
            # ``ok`` נבדק ולא רק "לא נזרקה חריגה": ערוץ הכשל של הפונקציה
            # הוא ערך ההחזרה, ודיווח הצלחה בלי הבדיקה הזו הוא בדיוק
            # ``CRITICAL-PATTERNS.md`` K11.
            error = result.get('error')
            if error == 'not_found':
                return jsonify({'ok': False, 'error': 'הקובץ לא נמצא'}), 404
            if error == 'invalid_file_id':
                return jsonify({'ok': False, 'error': 'מזהה לא תקין'}), 400
            if error == 'no_fields':
                return jsonify({'ok': False, 'error': 'לא סופקו שדות לעדכון'}), 400
            if error == 'description_too_long':
                return jsonify({
                    'ok': False,
                    'error': f"התיאור ארוך מדי: {format_length_refusal(result)}. שום דבר לא נשמר.",
                    'max_chars': result['max_chars'],
                    'actual_chars': result['actual_chars'],
                }), 400
            logger.error("quick update failed: %s", error)
            return jsonify({'ok': False, 'error': 'שגיאה בעדכון'}), 500

        # ``set_fields`` ולא ``updated_fields``: הראוט החזיר מאז שנכתב את
        # **כל** מה ש-``$set`` נשא, כולל ``updated_at``. שמירה על הצורה
        # הזו היא החוזה כלפי לקוח קיים, גם אם ``updated_fields`` הוא השם
        # המדויק יותר למה שהמבקש ביקש.
        payload: Dict[str, Any] = {
            'ok': True,
            'updated_fields': result.get('set_fields') or []
        }
        if 'tags' in fields:
            payload['tags'] = _read_back_file_tags(user_id, result.get('file_id'))
        return jsonify(payload)

    except Exception as e:
        logger.exception(f"Error in quick update: {e}")
        return jsonify({'ok': False, 'error': 'שגיאה בעדכון'}), 500


@app.route('/api/file/<file_id>/dismiss-attention', methods=['POST'])
@login_required
def api_file_dismiss_attention(file_id):
    """
    דוחה קובץ מרשימת "דורש טיפול" (הסתרה זמנית).
    Body: { "days": 30 } - מספר ימים להסתרה (ברירת מחדל: 30)
    
    אפשרויות מומלצות: 7, 30, 90 ימים.
    """
    try:
        user_id = session['user_id']
        db = get_db()
        
        try:
            oid = ObjectId(file_id)
        except Exception:
            return jsonify({'ok': False, 'error': 'מזהה לא תקין'}), 400
        
        # וידוא בעלות
        doc = db.code_snippets.find_one({
            '_id': oid,
            'user_id': user_id,
            'is_active': True
        }, {'_id': 1})
        
        if not doc:
            return jsonify({'ok': False, 'error': 'הקובץ לא נמצא'}), 404
        
        data = request.get_json() or {}
        is_forever = bool(data.get('forever'))
        now = datetime.now(timezone.utc)
        
        if is_forever:
            update = {
                '$set': {
                    'dismissed_at': now,
                    'forever': True
                },
                '$unset': {
                    'expires_at': '',
                    'days': ''
                }
            }
        else:
            days = min(max(int(data.get('days', 30)), 1), 365)  # 1-365 ימים
            expires_at = now + timedelta(days=days)
            update = {
                '$set': {
                    'dismissed_at': now,
                    'expires_at': expires_at,
                    'days': days,
                    'forever': False
                }
            }
        
        # שמירה ב-collection ייעודי
        db.attention_dismissals.update_one(
            {'user_id': user_id, 'file_id': oid},
            update,
            upsert=True
        )
        
        payload = {'ok': True, 'forever': is_forever}
        if not is_forever:
            payload.update({
                'dismissed_until': expires_at.isoformat(),
                'days': days
            })
        return jsonify(payload)
        
    except Exception as e:
        logger.exception(f"Error in dismiss attention: {e}")
        return jsonify({'ok': False, 'error': 'שגיאה בדחייה'}), 500


@app.route('/api/file/<file_id>/history', methods=['GET'])
@login_required
def api_file_history(file_id):
    """היסטוריית גרסאות עבור קובץ ספציפי."""
    db = get_db()
    user_id = session['user_id']
    file_doc = _get_user_file_by_id(db, user_id, file_id)
    if not file_doc:
        return jsonify({'ok': False, 'error': 'קובץ לא נמצא'}), 404

    file_name = (file_doc.get('file_name') or '').strip()
    if not file_name:
        return jsonify({'ok': False, 'error': 'שם קובץ חסר'}), 400

    try:
        # תיקון: למסמכים ישנים/חסרים, lines_count/file_size לא קיימים ולכן ה-UI מציג "0".
        # נחשב ב-DB לפי `code` (בלי להחזיר את `code`) בדומה למסכי רשימה אחרים.
        mongo_code_is_string = {
            '$and': [
                {'$ne': ['$code', None]},
                {'$eq': [{'$type': '$code'}, 'string']},
            ]
        }
        mongo_file_size_from_code = {
            '$cond': {
                'if': mongo_code_is_string,
                'then': {'$strLenBytes': '$code'},
                'else': 0,
            }
        }
        mongo_lines_count_from_code = {
            '$cond': {
                'if': mongo_code_is_string,
                # התאמה בסיסית: טקסט ריק => 0 שורות (בדומה ל-splitlines()).
                'then': {
                    '$cond': [
                        {'$eq': ['$code', '']},
                        0,
                        {'$size': {'$split': ['$code', '\n']}},
                    ]
                },
                'else': 0,
            }
        }
        add_size_lines_stage = {
            '$addFields': {
                'file_size': {
                    '$cond': [
                        {'$gt': [{'$ifNull': ['$file_size', 0]}, 0]},
                        {'$ifNull': ['$file_size', 0]},
                        mongo_file_size_from_code,
                    ]
                },
                'lines_count': {
                    '$cond': [
                        {'$gt': [{'$ifNull': ['$lines_count', 0]}, 0]},
                        {'$ifNull': ['$lines_count', 0]},
                        mongo_lines_count_from_code,
                    ]
                },
            }
        }
        pipeline = [
            {'$match': {
                'user_id': user_id,
                'file_name': file_name,
                'is_active': True,
            }},
            {'$sort': {'version': -1}},
            {'$limit': FILE_HISTORY_MAX_VERSIONS},
            add_size_lines_stage,
            # Smart projection: מטא-דאטה בלבד (בלי `code`/`content`)
            {'$project': {
                '_id': 1,
                'version': 1,
                'created_at': 1,
                'updated_at': 1,
                # מתי השורה הזאת נכתבה. ``_id`` נשאר בהיטלה כי הוא הנפילה
                # האחורה למסמכים שנוצרו לפני שהשדה קיים — ראו
                # ``file_dates.version_created_at``.
                VERSION_CREATED_AT_FIELD: 1,
                'description': 1,
                'file_size': 1,
                'lines_count': 1,
            }},
        ]
        docs = list(db.code_snippets.aggregate(pipeline))
    except Exception:
        return jsonify({'ok': False, 'error': 'שגיאה בטעינת היסטוריה'}), 500

    versions: List[Dict[str, Any]] = []
    # "מהי הגרסה האחרונה" נקרא מהפונקציה המשותפת ולא נגזר מהשורה
    # הראשונה של הרשימה הזאת. שתי דרכים לענות על אותה שאלה הן שתי
    # דרכים להיסחף, וכאן הסחיפה הייתה מסמנת ``is_current`` על גרסה
    # שאינה הנוכחית. ההיטלה היא ``version`` בלבד.
    try:
        latest_doc = _latest_active_version_doc(db, user_id, file_name, {'version': 1})
    except Exception:
        latest_doc = None
    latest_version = normalized_version((latest_doc or {}).get('version')) or 0
    # ``is_current`` לפי ``_id`` של המסמך שנבחר, ולא לפי המספר: שתי שמירות מקבילות יכולות
    # לקבל אותו מספר גרסה, ואז השוואת מספרים סימנה את שתי השורות כנוכחיות.
    latest_id = (latest_doc or {}).get('_id')
    for doc in docs:
        version_number = int(doc.get('version') or 0)
        try:
            size_bytes = int(doc.get('file_size') or 0)
        except Exception:
            size_bytes = 0
        try:
            line_count = int(doc.get('lines_count') or 0)
        except Exception:
            line_count = 0
        versions.append({
            'id': str(doc.get('_id')),
            'version': version_number,
            'is_current': latest_id is not None and doc.get('_id') == latest_id,
            'created_at': format_datetime_display(doc.get('created_at')),
            'updated_at': format_datetime_display(doc.get('updated_at')),
            # ``version_created_at`` ולא ``updated_at``: השני הוא שדה של
            # הקובץ ובר-שינוי (עדכון תיאור כותב אותו מחדש), ולכן שורת
            # היסטוריה שנשענת עליו מתארת רגע שאינו שמירת הגרסה.
            'version_created_at': format_datetime_display(version_created_at(doc)),
            'iso_created': safe_iso(doc.get('created_at'), 'created_at'),
            'iso_updated': safe_iso(doc.get('updated_at'), 'updated_at'),
            'iso_version_created': safe_iso(version_created_at(doc), 'version_created_at'),
            'line_count': line_count,
            'size': format_file_size(size_bytes),
            'file_size': size_bytes,
            'lines_count': line_count,
            'description': (doc.get('description') or '').strip(),
        })

    return jsonify({
        'ok': True,
        'file_name': file_name,
        'versions': versions,
        'latest_version': latest_version,
    })


@app.route('/api/file/<file_id>/restore', methods=['POST'])
@login_required
def api_restore_file_version(file_id):
    """שחזור גרסה: מוסיף גרסה חדשה המבוססת על גרסה קודמת."""
    db = get_db()
    user_id = session['user_id']
    payload = request.get_json(silent=True) or {}
    try:
        version_num = int(payload.get('version') or 0)
    except Exception:
        version_num = 0
    if version_num < 1:
        return jsonify({'ok': False, 'error': 'מספר גרסה לא חוקי'}), 400

    file_doc = _get_user_file_by_id(db, user_id, file_id)
    if not file_doc:
        return jsonify({'ok': False, 'error': 'קובץ לא נמצא'}), 404

    file_name = (file_doc.get('file_name') or '').strip()
    if not file_name:
        return jsonify({'ok': False, 'error': 'שם קובץ חסר'}), 400

    try:
        version_doc = db.code_snippets.find_one({
            'user_id': user_id,
            'file_name': file_name,
            'version': version_num,
        })
    except Exception:
        version_doc = None
    if not version_doc:
        return jsonify({'ok': False, 'error': 'הגרסה לא נמצאה'}), 404

    try:
        # מסמך מלא בכוונה: השחזור קורא מכאן גם שפה וגם תיאור.
        latest_doc = _latest_active_version_doc(db, user_id, file_name)
    except Exception:
        latest_doc = None

    latest_version = int((latest_doc or {}).get('version') or 0)
    next_version = latest_version + 1

    code_value = version_doc.get('code') or ''
    if not isinstance(code_value, str):
        code_value = str(code_value or '')

    language = (
        version_doc.get('programming_language')
        or (latest_doc or {}).get('programming_language')
        or file_doc.get('programming_language')
        or 'text'
    )
    description = version_doc.get('description')
    if description is None:
        description = (latest_doc or {}).get('description') or file_doc.get('description') or ''

    tags = version_doc.get('tags')
    if not isinstance(tags, list):
        try:
            tags = list(tags or [])
        except Exception:
            tags = []
    if not tags:
        try:
            tags = list((latest_doc or {}).get('tags') or [])
        except Exception:
            tags = []

    now = datetime.now(timezone.utc)
    new_doc: Dict[str, Any] = {
        'user_id': user_id,
        'file_name': file_name,
        'code': code_value,
        'programming_language': language,
        'description': description,
        'tags': tags,
        'version': next_version,
        'created_at': inherited_created_at(now, latest_doc, version_doc, file_doc),
        'updated_at': now,
        # שורה חדשה שנכתבת עכשיו, גם אם התוכן שלה מגרסה ישנה.
        VERSION_CREATED_AT_FIELD: now,
        'is_active': True,
        # המצב של הקובץ, מכל הגרסאות הפעילות שלו — ראו file_favorite.py
        **favorite_fields_for_new_version(db.code_snippets, user_id, file_name),
    }
    source_url = version_doc.get('source_url') or file_doc.get('source_url')
    if source_url:
        new_doc['source_url'] = source_url
    _attach_file_size_and_lines(new_doc, code_value)
    # ``latest_doc`` ראשון ולא ``version_doc``: מה שנשווה אליו הוא התיאור
    # ש**הוצג** עד עכשיו, כלומר זה של הגרסה האחרונה. שחזור של גרסה ישנה
    # שנשאה תיאור אחר הוא שינוי תיאור לכל דבר, ואמור לאפס את הגיל.
    _attach_description_stamp(new_doc, latest_doc, file_doc)

    try:
        res = db.code_snippets.insert_one(new_doc)
    except Exception:
        return jsonify({'ok': False, 'error': 'שמירת הגרסה נכשלה'}), 500

    _clear_superseded_chunks(new_doc, getattr(res, 'inserted_id', None))

    inserted_id = str(getattr(res, 'inserted_id', '') or '')
    try:
        cache.invalidate_user_cache(int(user_id))
        cache.invalidate_file_related(file_id=file_name, user_id=user_id)
    except Exception:
        pass

    try:
        _log_webapp_user_activity()
        session['_skip_view_activity_once'] = True
    except Exception:
        pass

    return jsonify({
        'ok': True,
        'file_id': inserted_id,
        'version': next_version,
    })


@app.route('/api/file/<file_id>/trash', methods=['POST'])
@login_required
def api_file_move_to_trash(file_id):
    """העברה רכה לסל המיחזור מתוך עמוד הקובץ."""
    db = get_db()
    user_id = session['user_id']
    file_doc = _get_user_file_by_id(db, user_id, file_id)
    if not file_doc:
        return jsonify({'ok': False, 'error': 'קובץ לא נמצא'}), 404

    file_name = (file_doc.get('file_name') or '').strip()
    if not file_name:
        return jsonify({'ok': False, 'error': 'שם קובץ חסר'}), 400

    if not bool(file_doc.get('is_active', True)):
        return jsonify({'ok': False, 'error': 'הקובץ כבר הועבר לסל'}), 409

    now = datetime.now(timezone.utc)
    ttl_days = RECYCLE_TTL_DAYS

    try:
        outcome = _soft_delete_files_by_names(
            db.code_snippets, user_id, [file_name], ttl_days=ttl_days, now=now)
    except Exception:
        return jsonify({'ok': False, 'error': 'שגיאה בהעברה לסל'}), 500

    modified_count = outcome.versions
    if not modified_count:
        return jsonify({'ok': False, 'error': 'לא נמצאה גרסה פעילה'}), 409

    # ראו ``Repository.delete_file``: הצ'אנקים הסמנטיים יורדים עם הקובץ,
    # והשחזור מסמן אותו לבנייה מחדש.
    _delete_snippet_chunks(int(user_id), file_name=file_name)

    try:
        cache.invalidate_user_cache(int(user_id))
        cache.delete_pattern(f"collections_*:{int(user_id)}:*")
    except Exception:
        pass
    try:
        _log_webapp_user_activity()
    except Exception:
        pass

    message = f'הקובץ הועבר לסל המיחזור ל-{ttl_days} ימים'
    return jsonify({'ok': True, 'message': message, 'affected': modified_count})


@app.route('/api/trash/<file_id>/restore', methods=['POST'])
@login_required
@traced("files.recycle_bin_restore")
def api_recycle_bin_restore(file_id: str):
    """שחזור **קובץ** מסל המיחזור — כל גרסאותיו שבסל.

    המזהה הוא ידית לשורה ולא כתובת הפעולה: השורה מייצגת קובץ, ולכן
    המזהה מתורגם לשם לפני השחזור. שחזור של גרסה אחת היה מחזיר קובץ עם
    היסטוריה קטועה — התאום ההפוך של הבאג שהמחיקה תוקנה ממנו.
    """
    db = get_db()
    user_id = session['user_id']
    try:
        oid = ObjectId(file_id)
    except Exception:
        return jsonify({'ok': False, 'error': 'Invalid file id'}), 400

    for coll_name in RECYCLE_BIN_COLLECTIONS:
        collection = getattr(db, coll_name, None)
        if collection is None:
            continue
        try:
            names, _found = resolve_trashed_file_names(collection, user_id, [oid])
            if not names:
                continue
            restored, restored_ids = restore_files_by_names(
                collection, user_id, names, source=coll_name)
        except RestoreConflict:
            # לפני ה-``except Exception``: זה סירוב צפוי ולא תקלה. לשם כבר
            # יש קובץ פעיל, ושחזור היה יוצר עותק שני שלו.
            return jsonify({'ok': False, 'error': 'קיים כבר קובץ פעיל בשם הזה'}), 409
        except Exception:
            logger.exception("trash.restore_failed")
            return jsonify({'ok': False, 'error': 'שגיאה בשחזור'}), 500
        if not restored:
            continue

        # מזהה **אחד** ולא כולם: ``services/embedding_worker`` מוותר על כל
        # גרסה שאינה האחרונה ומסיים אותה באפס צ'אנקים, ולכן סימון של N
        # גרסאות קונה N סבבי worker ואפס תוצאה. הראשון הוא הגבוה —
        # ``restore_files_by_names`` ממיין. ובאוסף של פעיל-אחד-לכל-שם אין מה
        # לסמן: הסימון מעדכן את ``code_snippets`` בלבד.
        if coll_name not in SINGLE_ACTIVE_COLLECTIONS:
            _mark_snippets_for_reindex(restored_ids[:1])
        try:
            cache.invalidate_user_cache(int(user_id))
            cache.delete_pattern(f"collections_*:{int(user_id)}:*")
        except Exception:
            pass
        # ``restored`` נספר בקבצים ו-``versions`` במסמכים — אותה הפרדה
        # שה-API של המחיקה המרובה כבר מצהיר עליה.
        return jsonify({
            'ok': True,
            'files': len(restored),
            'file_name': restored[0],
            'restored': len(restored_ids),
        })

    return jsonify({'ok': False, 'error': 'not_found'}), 404


@app.route('/api/trash/<file_id>/purge', methods=['POST'])
@login_required
@traced("files.recycle_bin_purge")
def api_recycle_bin_purge(file_id: str):
    """מחיקה סופית של **קובץ** מסל המיחזור — כל גרסאותיו שבסל.

    ``is_active: False`` נשאר במסנן בתוך ``purge_files_by_names``, והוא מה
    שמגן על הגרסאות הפעילות של קובץ שחלקו עוד חי.
    """
    db = get_db()
    user_id = session['user_id']
    try:
        oid = ObjectId(file_id)
    except Exception:
        return jsonify({'ok': False, 'error': 'Invalid file id'}), 400

    for coll_name in RECYCLE_BIN_COLLECTIONS:
        collection = getattr(db, coll_name, None)
        if collection is None:
            continue
        try:
            names, _found = resolve_trashed_file_names(collection, user_id, [oid])
            if not names:
                continue
            purged, purged_ids = purge_files_by_names(collection, user_id, names)
        except Exception:
            logger.exception("trash.purge_failed")
            return jsonify({'ok': False, 'error': 'שגיאה במחיקה'}), 500
        if not purged:
            continue

        # ‏``snippet_ids`` ולא ``file_names``: הצורה שלפי שם מתרגמת שם
        # למזהים בשאילתה משלה **בלי** לסנן ``is_active``, ולכן בקובץ שחלק
        # מגרסאותיו פעילות היא הייתה מוחקת גם את הצ'אנקים שלהן.
        _delete_snippet_chunks(int(user_id), snippet_ids=list(purged_ids))
        try:
            cache.invalidate_user_cache(int(user_id))
            cache.delete_pattern(f"collections_*:{int(user_id)}:*")
        except Exception:
            pass
        return jsonify({
            'ok': True,
            'files': len(purged),
            'file_name': purged[0],
            'deleted': len(purged_ids),
        })

    return jsonify({'ok': False, 'error': 'not_found'}), 404


@app.route('/api/files/recent')
@login_required
def api_recent_files():
    """מחזיר רשימת קבצים שנפתחו לאחרונה עבור המשתמש הנוכחי בלבד.

    מדלג על רשומות חסרות או לא תקפות (ללא מזהה קובץ, או קובץ שלא קיים/לא פעיל),
    ומחזיר לכל היותר 10 פריטים תקינים בפורמט:
    [{id, filename, language, size, accessed_at}]
    """
    try:
        db = get_db()
        user_id = session['user_id']
        ensure_recent_opens_indexes()

        # שלוף יותר מ-10 כדי לפצות על דילוג פריטים לא תקינים
        raw_cursor = db.recent_opens.find(
            {'user_id': user_id},
            {
                'last_opened_file_id': 1,
                'file_name': 1,
                'language': 1,
                'last_opened_at': 1,
            },
        ) \
            .sort('last_opened_at', DESCENDING) \
            .limit(30)

        results = []
        seen_ids = set()
        for rdoc in raw_cursor:
            if len(results) >= 10:
                break
            try:
                last_file_id = rdoc.get('last_opened_file_id')
                file_name_hint = (rdoc.get('file_name') or '').strip()

                file_doc = None
                # נסה לפי מזהה אחרון
                if last_file_id:
                    try:
                        q = {
                            '_id': last_file_id,
                            'user_id': user_id,
'is_active': True
                        }
                        file_doc = db.code_snippets.find_one(
                            q,
                            {
                                'file_name': 1,
                                'programming_language': 1,
                                'file_size': 1,
                                'lines_count': 1,
                            },
                        )
                    except Exception:
                        file_doc = None

                # fallback: אם אין מסמך לפי מזהה – נסה לפי שם הקובץ העדכני
                if file_doc is None and file_name_hint:
                    try:
                        file_doc = db.code_snippets.find_one(
                            {
                                'user_id': user_id,
                                'file_name': file_name_hint,
'is_active': True
                            },
                            {
                                'file_name': 1,
                                'programming_language': 1,
                                'file_size': 1,
                                'lines_count': 1,
                            },
                            sort=[('version', DESCENDING), ('updated_at', DESCENDING), ('_id', DESCENDING)]
                        )
                    except Exception:
                        file_doc = None

                # אם עדיין אין קובץ תקין – דלג (מונע לינקים שבורים)
                if not file_doc or not file_doc.get('_id'):
                    continue

                fid = file_doc.get('_id')
                # הימנע מכפילויות באותו id
                sid = str(fid)
                if sid in seen_ids:
                    continue
                seen_ids.add(sid)

                # שים לב: לא מושכים `code` רק כדי לחשב גודל — זה כבד מאוד על DB.
                # אם `file_size` לא קיים (מסמכים ישנים) נחזיר 0; זה עדיף על האטה/תקיעות.
                try:
                    size_bytes = int(file_doc.get('file_size') or 0)
                except Exception:
                    size_bytes = 0
                try:
                    lines_count = int(file_doc.get('lines_count') or 0)
                except Exception:
                    lines_count = 0
                lang = (file_doc.get('programming_language') or rdoc.get('language') or 'text')

                results.append({
                    'id': sid,
                    'filename': str(file_doc.get('file_name') or file_name_hint or ''),
                    'language': str(lang).lower(),
                    'size': size_bytes,
                    'file_size': size_bytes,
                    'lines_count': lines_count,
                    'accessed_at': (rdoc.get('last_opened_at') or datetime.now(timezone.utc)).isoformat(),
                })
            except Exception:
                # שמור עמידות – דלג על מסמך בעייתי
                continue

        return jsonify(results)
    except Exception as e:
        try:
            logger.exception("Error fetching recent files", extra={"error": str(e)})
        except Exception:
            pass
        return jsonify({'error': 'Failed to fetch recent files'}), 500

@app.route('/api/files/resolve')
@login_required
def api_resolve_file_by_name():
    """Resolve latest active file id by exact file_name for current user.

    Returns JSON: {ok: bool, id?: str, language?: str, file_name?: str}

    ההכרעה בין קיים, בסל ולא קיים — ב-:func:`_resolve_file_doc_by_name`. שגיאת מסד מגיעה
    לכאן כ-``internal_error`` (500), ולא כ-``not_found``.
    """
    try:
        db = get_db()
        user_id = session['user_id']
        name = (request.args.get('name') or '').strip()
        if not name:
            return jsonify({'ok': False, 'error': 'missing name'}), 400

        doc, state = _resolve_file_doc_by_name(db, user_id, name, {
            '_id': 1, 'file_name': 1, 'programming_language': 1, 'deleted_at': 1, 'deleted_expires_at': 1,
        })
        if state == 'in_recycle_bin':
            return jsonify({
                'ok': False,
                'error': 'in_recycle_bin',
                'file_name': doc.get('file_name'),
                'deleted_at': safe_iso(doc.get('deleted_at'), 'deleted_at'),
                'recycle_expires_at': safe_iso(doc.get('deleted_expires_at'), 'deleted_expires_at'),
            })
        if state == 'not_found':
            return jsonify({'ok': False, 'error': 'not_found'})

        lang = (doc.get('programming_language') or 'text').lower()
        return jsonify({'ok': True, 'id': str(doc.get('_id')), 'file_name': doc.get('file_name'), 'language': lang})
    except Exception:
        logger.exception('api_resolve_file_by_name failed')
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


#: סוג התצוגה הישירה (``view``, הכפתור 🌐 באוספים) ← ה-endpoint שמגיש אותה. המיפוי גר רק כאן:
#: הדפדפן שולח את הסוג, והכתובת נבנית ב-``url_for`` מהראוט עצמו.
_DIRECT_VIEW_ENDPOINTS = {'md': 'md_preview', 'html': 'html_preview', 'svg': 'svg_preview'}


@app.route('/file/by-name')
@login_required
def open_file_by_name():
    """קישור לקובץ לפי השם — ומשם הפניה לגרסה שלו, ברגע הלחיצה.

    כרטיס באוסף מחזיק את **שם** הקובץ ולא מזהה: כל שמירה יוצרת מסמך עם ``_id`` חדש. עד
    נובמבר 2026 הדף שאל את ``/api/files/resolve`` מה המזהה, ורק אחרי התשובה עבר אליו.
    ניווט שמתחיל אחרי המתנה לרשת אינו יכול לפתוח לשונית חדשה באמינות — הדפדפן מרשה
    ``window.open`` רק זמן קצר אחרי הלחיצה, וכל מנוע קובע כמה (WHATWG, "transient activation
    duration") — ולכן הבירור עבר לכאן, והדף פותח את הכתובת הזו מיד בלחיצה: שם הקובץ הוא
    קישור עם ``target="_blank"``, ו-🌐 קורא ל-``window.open`` בלי המתנה (``openDirectView``
    ב-``collections.js``). אותו דפוס כמו ``note_permalink`` (``/note/<id>``).

    * ``name`` — שם הקובץ. חסר: 400.
    * ``view`` — אופציונלי: סוג תצוגה מתוך :data:`_DIRECT_VIEW_ENDPOINTS`. ערך אחר: 400.

    לאן מפנים — לפי :func:`_resolve_file_doc_by_name`:

    * קובץ פעיל — לתצוגה שביקשו (בלי ``view``: עמוד הקובץ), בגרסה הפעילה האחרונה.
    * קובץ בסל — לעמוד הקובץ, **גם כשביקשו תצוגה**: הבאנר "הקובץ נמצא בסל המיחזור"
      (``_version_banner.html``) מוצג בו, ובתצוגת ה-HTML וה-SVG אין אותו.
    * אין קובץ — 404.

    שגיאת מסד אינה נתפסת כאן: ``handle_exception`` רושם אותה עם traceback ומחזיר 500.
    """
    name = (request.args.get('name') or '').strip()
    if not name:
        abort(400)
    view = (request.args.get('view') or '').strip()
    endpoint = 'view_file'
    if view:
        endpoint = _DIRECT_VIEW_ENDPOINTS.get(view)
        if endpoint is None:
            abort(400)

    doc, state = _resolve_file_doc_by_name(get_db(), session['user_id'], name, {'_id': 1})
    if state == 'not_found':
        abort(404)
    if state == 'in_recycle_bin':
        endpoint = 'view_file'
    return redirect(url_for(endpoint, file_id=str(doc['_id'])))


def _sync_sticky_notes_after_rename(db, user_id: int, old_name: str, new_name: str, new_file_id: str = '', old_file_ids=None) -> None:
    """העברת פתקים דביקים לשם הקובץ החדש לאחר שינוי שם."""
    try:
        from sticky_notes_scope import sync_sticky_notes_on_rename
        sync_sticky_notes_on_rename(db, user_id, old_name, new_name, old_file_ids=old_file_ids, new_file_id=new_file_id)
    except Exception:
        pass


def _sync_collection_items_after_web_rename(db, user_id: int, old_name: str, new_name: str) -> None:
    """Ensure My Collections reflect renamed files when שינוי שם נעשה מהווב."""
    if not old_name or not new_name or old_name == new_name:
        return
    coll = getattr(db, 'collection_items', None)
    if coll is None:
        return
    try:
        coll.update_many(
            {"user_id": int(user_id), "file_name": str(old_name)},
            {"$set": {"file_name": str(new_name), "updated_at": datetime.now(timezone.utc)}},
        )
    except Exception as exc:  # pragma: no cover - best effort
        try:
            logger.warning(
                "collections rename sync failed",
                extra={"user_id": user_id, "old_name": old_name, "new_name": new_name, "error": str(exc)},
            )
        except Exception:
            pass
        return
    try:
        cache.invalidate_user_cache(int(user_id))
    except Exception:
        pass
    try:
        cache.delete_pattern(f"collections_*:{int(user_id)}:*")
    except Exception:
        pass

#: הפרמטר שעמוד העריכה מוסיף לכתובת של עמוד הקובץ כשהקובץ נשמר והתיאור לא, כי הוא ארוך מהתקרה.
#: הערך הוא האורך שנשלח. **את ההודעה מציג הדפדפן** (``_description_kept_notice.html`` מגיעה מוסתרת,
#: ו-``description-field.js`` ממלא בה את המספר), והשרת אינו קורא את הפרמטר: שני העמודים שמפנים
#: אליהם מוגשים מקאש — 304 לפי ETag, ותצוגת ה-Markdown גם מ-Redis — והמפתחות שלהם אינם כוללים את
#: הכתובת, ולכן הודעה שהשרת היה מציג לפי הפרמטר הייתה נשמרת בהם, או נעדרת מהם. אחרי שמירה של
#: קובץ גדול אין הפניה, ועמוד העריכה עצמו מציג את אותה תבנית (``description_kept_chars``).
#: ולא דגל ב-``session``: תשובה של בקשה מקבילה מחזירה את ה-cookie שלפני הכתיבה
#: (``bugbot-rules/cookie-session-last-write-wins.md`` ב-``amir-bug-patterns``), וההודעה היא הסימן
#: היחיד לכך שהתיאור לא נשמר.
DESCRIPTION_KEPT_PARAM = 'description_kept'
app.jinja_env.globals['DESCRIPTION_KEPT_PARAM'] = DESCRIPTION_KEPT_PARAM


def _stored_description_if_untouched(sent: str, *stored_descriptions: Any) -> str:
    """התיאור השמור כמו שהוא, כשמה שחזר מהטופס הוא אותו טקסט; אחרת — מה שנשלח.

    תיאור שעובר דרך ``textarea`` ו-``strip`` חוזר בלי רווחים בקצוות ועם LF במקום CRLF או CR. בלי ההשוואה
    הזו שמירה שלא נגעה בתיאור הייתה כותבת אותו בצורה אחרת ומאפסת את החותמת שלו, ותיאור ישן שארוך מהתקרה
    היה נדחה כאילו המשתמש כתב אותו עכשיו.
    """
    for stored in stored_descriptions:
        if isinstance(stored, str) and stored.replace('\r\n', '\n').replace('\r', '\n').strip() == sent:
            return stored
    return sent


@app.route('/edit/<file_id>', methods=['GET', 'POST'])
@login_required
def edit_file_page(file_id):
    """עריכת קובץ קיים: טופס עריכה ושמירת גרסה חדשה."""
    db = get_db()
    user_id = session['user_id']
    try:
        file, kind = _get_user_any_file_by_id(db, user_id, file_id)
    except Exception as e:
        logger.exception("DB error fetching file for edit", extra={"file_id": file_id, "user_id": user_id, "error": str(e)})
        abort(500)
    if not file:
        abort(404)
    is_large = (kind == "large")

    original_file_name = str(file.get('file_name') or '')
    error = None
    success = None
    description_kept_chars = None

    # --- Large files: עדכון במקום (ללא "גרסאות") ---
    if request.method == 'POST' and is_large:
        try:
            file_name = (request.form.get('file_name') or '').strip()
            content = decode_form_newlines(request.form.get('code') or '')
            language = (request.form.get('language') or '').strip() or (file.get('programming_language') or 'text')
            description = decode_form_newlines(request.form.get('description') or '').strip()
            raw_tags = (request.form.get('tags') or '').strip()
            tags = split_tags_text(raw_tags) if raw_tags else list(file.get('tags') or [])
            description = _stored_description_if_untouched(description, file.get('description'))
            description_refusal = description_length_error(description, file.get('description'))
            if description_refusal is not None:
                description = file.get('description') or ''

            raw_source_url = (request.form.get('source_url') or '').strip()
            source_url_state = (request.form.get('source_url_touched') or '').strip().lower()
            source_url_was_edited = source_url_state == 'edited'

            if not file_name:
                error = 'יש להזין שם קובץ'
            # ``strip`` רק לשאלה אם יש תוכן. התוכן עצמו נשמר כמו שהוא.
            if not content.strip() and not error:
                error = 'יש להזין תוכן קוד'

            update_doc: Dict[str, Any] = {}
            if not error and source_url_was_edited:
                if raw_source_url:
                    clean_source_url, source_url_err = _normalize_source_url_value(raw_source_url)
                    if source_url_err:
                        error = source_url_err
                    else:
                        update_doc['source_url'] = clean_source_url or ''
                else:
                    update_doc['source_url'] = ''

            if not error:
                now = datetime.now(timezone.utc)
                update_doc.update({
                    'file_name': file_name,
                    'content': content,
                    'programming_language': language,
                    'description': description,
                    'tags': tags,
                    'file_size': len(content.encode('utf-8')),
                    'lines_count': len(content.split('\n')),
                    'updated_at': now,
                })
                large_coll = getattr(db, 'large_files', None)
                if large_coll is None:
                    error = "לא ניתן לערוך קבצים גדולים בסביבה זו (large_files לא זמין)."
                else:
                    res = large_coll.update_one(
                        {'_id': ObjectId(file_id), 'user_id': user_id, 'is_active': {'$ne': False}},
                        {'$set': update_doc},
                    )
                    acknowledged = bool(getattr(res, "acknowledged", False))
                    matched = int(getattr(res, "matched_count", 0) or 0)
                    modified = int(getattr(res, "modified_count", 0) or 0)
                    if not acknowledged:
                        error = "❌ השמירה נכשלה (DB לא אישר את העדכון)."
                    elif matched <= 0:
                        # לדוגמה: הקובץ הועבר לסל/סומן כלא-פעיל בזמן שהמשתמש ערך
                        error = "⚠️ הקובץ כבר לא זמין לעריכה (ייתכן שנמחק/הועבר לסל). רענן את הדף ונסה שוב."
                    else:
                        try:
                            _sync_collection_items_after_web_rename(db, user_id, original_file_name, file_name)
                        except Exception:
                            pass
                        if original_file_name and original_file_name != file_name:
                            try:
                                _sync_sticky_notes_after_rename(db, user_id, original_file_name, file_name, str(file_id), old_file_ids=[str(file_id)])
                            except Exception:
                                pass
                        try:
                            cache.invalidate_user_cache(int(user_id))
                        except Exception:
                            pass
                        success = "✅ נשמר" if modified > 0 else "✅ נשמר (ללא שינוי)"
                        if description_refusal is not None:
                            description_kept_chars = description_refusal['actual_chars']
                        try:
                            refreshed = large_coll.find_one(
                                {'_id': ObjectId(file_id), 'user_id': user_id, 'is_active': {'$ne': False}}
                            )
                            if isinstance(refreshed, dict):
                                file = refreshed
                        except Exception:
                            pass
        except Exception as exc:
            logger.exception("Error saving large file", extra={"file_id": file_id, "user_id": user_id, "error": str(exc)})
            error = "אירעה שגיאה בשמירה"

    if request.method == 'POST' and not is_large:
        try:
            file_name = (request.form.get('file_name') or '').strip()
            code = decode_form_newlines(request.form.get('code') or '')
            language = (request.form.get('language') or '').strip() or (file.get('programming_language') or 'text')
            description = decode_form_newlines(request.form.get('description') or '').strip()
            raw_tags = (request.form.get('tags') or '').strip()
            # רק מה שבטופס. מה שממלא שדה ריק נקבע למטה, אחרי שידוע לאיזה
            # שם הגרסה נשמרת — ראו ``name_changed``.
            tags = split_tags_text(raw_tags) if raw_tags else []
            raw_source_url = request.form.get('source_url') or ''
            source_url_value = raw_source_url.strip()
            source_url_state = (request.form.get('source_url_touched') or '').strip().lower()
            source_url_was_edited = source_url_state == 'edited'
            clean_source_url = None
            source_url_removed = False
            markdown_image_payloads: List[Dict[str, Any]] = []
            deleted_image_obj_ids: List[ObjectId] = []
            try:
                deleted_raw = (request.form.get('deleted_images') or '').strip()
            except Exception:
                deleted_raw = ''
            if deleted_raw:
                deleted_ids: List[str] = []
                try:
                    parsed = json.loads(deleted_raw)
                    if isinstance(parsed, list):
                        deleted_ids = [str(x) for x in parsed if str(x).strip()]
                except Exception:
                    # fallback: "a,b,c" / "a b c"
                    try:
                        deleted_ids = [p.strip() for p in re.split(r'[,\s]+', deleted_raw) if p.strip()]
                    except Exception:
                        deleted_ids = []
                for raw_id in deleted_ids:
                    try:
                        deleted_image_obj_ids.append(ObjectId(raw_id))
                    except Exception:
                        continue
            if source_url_value:
                clean_source_url, source_url_err = _normalize_source_url_value(source_url_value)
                if source_url_err:
                    error = source_url_err
                elif clean_source_url:
                    source_url_value = clean_source_url
            elif source_url_was_edited:
                source_url_removed = True
            if source_url_was_edited:
                file['source_url'] = source_url_value

            if not file_name and not error:
                error = 'יש להזין שם קובץ'
            # ``strip`` רק לשאלה אם יש תוכן. התוכן עצמו נשמר כמו שהוא.
            if not code.strip() and not error:
                error = 'יש להזין תוכן קוד'
            if not error:
                # זיהוי שפה בסיסי אם לא סופק
                if not language or language == 'text':
                    try:
                        from utils import detect_language_from_filename as _dl
                        language = _dl(file_name) or 'text'
                    except Exception:
                        language = 'text'

                # נסיון ניחוש שפה לפי תוכן כאשר נותר text
                if language == 'text' and code:
                    try:
                        lex = None
                        try:
                            lex = guess_lexer(code)
                        except Exception:
                            lex = None
                        if lex is not None:
                            lex_name = (getattr(lex, 'name', '') or '').lower()
                            aliases = [a.lower() for a in getattr(lex, 'aliases', []) or []]
                            cand = lex_name or (aliases[0] if aliases else '')
                            def _normalize_lang(name: str) -> str:
                                n = name.lower()
                                if 'python' in n or n in {'py'}:
                                    return 'python'
                                if n in {'javascript', 'js', 'node', 'nodejs'} or 'javascript' in n:
                                    return 'javascript'
                                if n in {'typescript', 'ts'}:
                                    return 'typescript'
                                if n in {'c++', 'cpp', 'cxx'}:
                                    return 'cpp'
                                if n == 'c':
                                    return 'c'
                                if n in {'c#', 'csharp'}:
                                    return 'csharp'
                                if n in {'go', 'golang'}:
                                    return 'go'
                                if n in {'rust', 'rs'}:
                                    return 'rust'
                                if 'java' in n:
                                    return 'java'
                                if 'kotlin' in n:
                                    return 'kotlin'
                                if n in {'ruby', 'rb'}:
                                    return 'ruby'
                                if n in {'php'}:
                                    return 'php'
                                if n in {'swift'}:
                                    return 'swift'
                                if n in {'html', 'htm'}:
                                    return 'html'
                                if n in {'css', 'scss', 'sass', 'less'}:
                                    return 'css'
                                if n in {'bash', 'sh', 'shell', 'zsh'}:
                                    return 'bash'
                                if n in {'sql'}:
                                    return 'sql'
                                if n in {'yaml', 'yml'}:
                                    return 'yaml'
                                if n in {'json'}:
                                    return 'json'
                                if n in {'xml'}:
                                    return 'xml'
                                if 'markdown' in n or n in {'md'}:
                                    return 'markdown'
                                return 'text'
                            guessed = _normalize_lang(cand)
                            if guessed != 'text':
                                language = guessed
                    except Exception:
                        pass

                # חיזוק מיפוי: אם הסיומת .md והשפה עדיין לא זוהתה כ-markdown – תיוג כ-markdown
                try:
                    if isinstance(file_name, str) and file_name.lower().endswith('.md') and (not language or language.lower() == 'text'):
                        language = 'markdown'
                except Exception:
                    pass

                # עדכון שם קובץ לפי השפה (אם אין סיומת או .txt)
                try:
                    lang_to_ext = {
                        'python': 'py',
                        'javascript': 'js',
                        'typescript': 'ts',
                        'java': 'java',
                        'cpp': 'cpp',
                        'c': 'c',
                        'csharp': 'cs',
                        'go': 'go',
                        'rust': 'rs',
                        'ruby': 'rb',
                        'php': 'php',
                        'swift': 'swift',
                        'kotlin': 'kt',
                        'html': 'html',
                        'css': 'css',
                        'sql': 'sql',
                        'bash': 'sh',
                        'shell': 'sh',
                        'yaml': 'yaml',
                        'json': 'json',
                        'xml': 'xml',
                        'markdown': 'md',
                        'scss': 'scss',
                        'sass': 'sass',
                        'less': 'less',
                    }
                    lang_key = (language or 'text').lower()
                    target_ext = lang_to_ext.get(lang_key)
                    if target_ext:
                        base, curr_ext = os.path.splitext(file_name or '')
                        curr_ext_lower = curr_ext.lower()
                        wanted_dot_ext = f'.{target_ext}'
                        if base:
                            if curr_ext_lower == '':
                                file_name = f"{base}{wanted_dot_ext}"
                            elif curr_ext_lower in {'.txt', '.text'} and curr_ext_lower != wanted_dot_ext:
                                file_name = f"{base}{wanted_dot_ext}"
                except Exception:
                    pass

                # **שם אחר הוא קובץ אחר.** השמירה כותבת מסמך תחת השם שבטופס,
                # והקובץ שנערך נשאר פעיל עם כל הגרסאות שלו. לכן מה שהשמירה
                # ממלאת בעצמה, מעבר לטופס, נלקח רק מהקובץ ש**אליו** היא
                # נשמרת. בשם זהה — הגרסה האחרונה ואחריה המסמך שנטען לעמוד,
                # כמו תמיד. בשם שעדיין לא קיים — כלום: זה קובץ חדש בגרסה 1,
                # עם תאריך יצירה של עכשיו ובלי מועדף, נעיצה, פתקים או אוספים.
                # ובשם שכבר תפוס על ידי קובץ אחר — הגרסה האחרונה של הקובץ
                # ההוא בלבד, כי השמירה נכנסת כגרסה הבאה שלו. מהקובץ שנערך לא
                # עובר דבר. עד 4.11.2026 כל אלה עברו ממנו, והקובץ החדש קיבל
                # את תאריך היצירה שלו — ולכן לא הופיע בראש ``/files`` — את
                # הפתקים שלו ואת השיוך שלו לאוספים.
                #
                # נקבע כאן, אחרי ההתאמות של השם למעלה, כי זה השם שנכתב בפועל.
                name_changed = bool(original_file_name) and file_name != original_file_name

                # קבע גרסה חדשה על סמך שם הקובץ לאחר העדכון
                try:
                    prev = db.code_snippets.find_one(
                        {
                            'user_id': user_id,
                            'file_name': file_name,
'is_active': True
                        },
                        sort=[('version', -1)]
                    )
                except Exception:
                    prev = None
                # המסמכים הקודמים של הקובץ שהגרסה הזו נשמרת אליו, לפי הסדר —
                # כל מה שלמטה ממלא ממנו: תאריך היצירה, חותמת התיאור, תיאור
                # ותגיות שהשדה שלהם נשאר ריק, וקישור המקור.
                own_previous_docs = (prev,) if name_changed else (prev, file)
                own_previous = next((d for d in own_previous_docs if d), None)
                version = int((prev or {}).get('version', 0) or 0) + 1
                # תיאור ארוך מהתקרה אינו נשמר, והקובץ כן: הוא נחשב כמו שדה ריק, כלומר
                # התיאור הקודם של הקובץ שאליו שומרים נשאר. ההודעה מוצגת בעמוד שאליו
                # מפנים למטה. ההשוואה היא גם מול ``file``, המסמך שנטען לעמוד: תיאור
                # ישן וארוך שהגיע ממנו כמו שהוא הוא העתקה, גם בשמירה בשם אחר.
                previous_descriptions = ((prev or {}).get('description'), file.get('description'))
                description = _stored_description_if_untouched(description, *previous_descriptions)
                description_refusal = description_length_error(description, *previous_descriptions)
                if description_refusal is not None:
                    description = ''
                if not description:
                    try:
                        description = (own_previous or {}).get('description') or ''
                    except Exception:
                        description = ''
                if not tags and not name_changed:
                    # שדה תגיות ריק בשמירה באותו שם מקבל את התגיות של המסמך
                    # שנטען לעמוד, כמו לפני ``name_changed``.
                    tags = list(file.get('tags') or [])
                if not tags:
                    try:
                        tags = list((own_previous or {}).get('tags') or [])
                    except Exception:
                        tags = []

                # תמונות ל-Markdown (כמו במסך יצירה): נשמרות כ-attachments לפי גרסה
                # חשוב: ה-Frontend מאפשר לצרף תמונות גם כשנבחרה שפת Markdown ב-Dropdown,
                # גם אם שם הקובץ לא מסתיים ב-.md/.markdown. כדי למנוע איבוד מידע, נאסוף תמונות גם לפי השפה.
                try:
                    lang_value = str(language or request.form.get('language') or '').strip().lower()
                except Exception:
                    lang_value = ''
                # הכלל "שפה או סיומת" עצמו — ``_is_markdown_file``, ולא עותק שלו כאן.
                should_collect_images = _is_markdown_file(lang_value, file_name)
                if not error and should_collect_images:
                    # נשאיל תמונות קיימות מהגרסה הנוכחית (אלא אם המשתמש סימן למחיקה)
                    carry_payloads: List[Dict[str, Any]] = []
                    try:
                        query: Dict[str, Any] = {'snippet_id': file.get('_id'), 'user_id': user_id}
                        if deleted_image_obj_ids:
                            query['_id'] = {'$nin': deleted_image_obj_ids}
                        cursor = db.markdown_images.find(query).sort('order', 1)
                        for doc in cursor:
                            data = doc.get('data')
                            if data is None:
                                continue
                            try:
                                raw = bytes(data)
                            except Exception:
                                raw = b''
                            if not raw:
                                continue
                            carry_payloads.append({
                                'filename': doc.get('file_name') or 'image',
                                'content_type': (doc.get('content_type') or 'application/octet-stream'),
                                'size': int(doc.get('size') or len(raw)),
                                'data': raw,
                            })
                    except Exception:
                        carry_payloads = []

                    try:
                        incoming_images = request.files.getlist('md_images')
                    except Exception:
                        incoming_images = []
                    valid_images = [img for img in incoming_images if getattr(img, 'filename', '').strip()]
                    # מגבלת כמות: קיימות (שלא נמחקו) + חדשות
                    if (carry_payloads or valid_images) and (len(carry_payloads) + len(valid_images)) > MARKDOWN_IMAGE_LIMIT:
                        error = f'ניתן לצרף עד {MARKDOWN_IMAGE_LIMIT} תמונות'
                    if not error:
                        markdown_image_payloads.extend(carry_payloads)
                        for img in valid_images:
                            if error:
                                break
                            try:
                                data = img.read()
                            except Exception:
                                data = b''
                            if not data:
                                continue
                            if len(data) > MARKDOWN_IMAGE_MAX_BYTES:
                                max_mb = max(1, MARKDOWN_IMAGE_MAX_BYTES // (1024 * 1024))
                                error = f'כל תמונה מוגבלת ל-{max_mb}MB'
                                break
                            safe_name = secure_filename(img.filename or '') or f'image_{len(markdown_image_payloads) + 1}.png'
                            content_type = (img.mimetype or '').lower()
                            if content_type not in ALLOWED_MARKDOWN_IMAGE_TYPES:
                                guessed_type = mimetypes.guess_type(safe_name)[0] or ''
                                content_type = guessed_type.lower() if guessed_type else content_type
                            if content_type not in ALLOWED_MARKDOWN_IMAGE_TYPES:
                                error = 'ניתן להעלות רק תמונות PNG, JPG, WEBP או GIF'
                                break
                            markdown_image_payloads.append({
                                'filename': safe_name,
                                'content_type': content_type,
                                'size': len(data),
                                'data': data,
                            })
                        if error:
                            markdown_image_payloads = []

                # אם ולידציית תמונות (או כל ולידציה אחרת) קבעה error – לא נשמור גרסה חדשה
                if not error:
                    now = datetime.now(timezone.utc)
                    pinned_info = None
                    pinned_source_name = None
                    try:
                        # בשם אחר הנעיצה נשאלת על השם שאליו נשמרים בלבד: הקובץ
                        # שנערך נשאר נעוץ כמו שהיה, ו-``transfer_pin_to_new_version``
                        # למטה לא נוגע בו.
                        if not name_changed and bool(file.get('is_pinned', False)):
                            pinned_info = file
                            pinned_source_name = file.get('file_name') or original_file_name or file_name
                        else:
                            candidate_name = file_name if name_changed else (original_file_name or file.get('file_name') or file_name)
                            if candidate_name:
                                try:
                                    pinned_info = db.code_snippets.find_one(
                                        {
                                            'user_id': user_id,
                                            'file_name': candidate_name,
                                            'is_active': True,
                                            'is_pinned': True,
                                        },
                                        sort=[('version', -1)],
                                    )
                                except TypeError:
                                    pinned_info = db.code_snippets.find_one({
                                        'user_id': user_id,
                                        'file_name': candidate_name,
                                        'is_active': True,
                                        'is_pinned': True,
                                    })
                                if pinned_info:
                                    pinned_source_name = pinned_info.get('file_name') or candidate_name
                    except Exception:
                        pinned_info = None
                        pinned_source_name = None
                    if pinned_info is None:
                        try:
                            # ``prev`` הוא תמיד של השם שאליו נשמרים, ולכן גם בשם
                            # אחר זו הנעיצה של הקובץ שהגרסה נכנסת אליו.
                            if bool((prev or {}).get('is_pinned', False)):
                                pinned_info = prev
                                pinned_source_name = (prev or {}).get('file_name') or original_file_name or file_name
                        except Exception:
                            pinned_info = None
                            pinned_source_name = None

                    new_doc = {
                        'user_id': user_id,
                        'file_name': file_name,
                        'code': code,
                        'programming_language': language,
                        'description': description,
                        'tags': tags,
                        'version': version,
                        'created_at': inherited_created_at(now, *own_previous_docs),
                        'updated_at': now,
                        VERSION_CREATED_AT_FIELD: now,
                        'is_active': True,
                        # עד 23.9.2026 המסלול הזה לא העביר את הסימון, וכל עריכה
                        # בדפדפן כתבה גרסה לא מסומנת. רק השם שאליו נשמרים
                        # נשאל: בשם אחר זה קובץ אחר (``name_changed``), והוא
                        # אינו יורש את הסימון של הקובץ שנערך — ראו file_favorite.py.
                        **favorite_fields_for_new_version(db.code_snippets, user_id, file_name),
                    }
                    _attach_file_size_and_lines(new_doc, code)
                    # אותם מסמכים קודמים, באותו סדר, שמהם נבחר ``created_at``
                    # ממש למעלה. בקובץ חדש אין כאלה, ולכן התיאור שבטופס נחשב
                    # "נקבע עכשיו".
                    _attach_description_stamp(new_doc, *own_previous_docs)
                    if pinned_info:
                        new_doc['is_pinned'] = True
                        try:
                            pinned_at = pinned_info.get('pinned_at')
                        except Exception:
                            pinned_at = None
                        new_doc['pinned_at'] = pinned_at if pinned_at is not None else now
                        try:
                            new_doc['pin_order'] = int(pinned_info.get('pin_order', 0) or 0)
                        except Exception:
                            new_doc['pin_order'] = 0
                    prev_source = None
                    try:
                        prev_source = (own_previous or {}).get('source_url')
                    except Exception:
                        prev_source = None
                    if clean_source_url:
                        new_doc['source_url'] = clean_source_url
                    elif not source_url_removed and prev_source:
                        new_doc['source_url'] = prev_source
                    try:
                        res = db.code_snippets.insert_one(new_doc)
                        if res and getattr(res, 'inserted_id', None):
                            _clear_superseded_chunks(new_doc, res.inserted_id)
                            if new_doc.get('is_pinned'):
                                # אותה כתיבה בדיוק שמסלול השמירה של הבוט
                                # וה-MCP מריץ — ראו ``transfer_pin_to_new_version``
                                # ב-``database/repository.py``. עד שהיא אוחדה
                                # היו כאן שני עותקים שנסחפו זה מזה, ואחד מהם
                                # חתם ``updated_at`` על כל ההיסטוריה של הקובץ.
                                from database.repository import transfer_pin_to_new_version
                                unpin_errors: List[Dict[str, Any]] = transfer_pin_to_new_version(
                                    db.code_snippets,
                                    user_id,
                                    file_name=file_name,
                                    new_version_id=res.inserted_id,
                                    previous_file_name=pinned_source_name,
                                )
                                if unpin_errors:
                                    try:
                                        emit_event(
                                            "edit_file_unpin_failed",
                                            severity="warning",
                                            user_id=int(user_id),
                                            file_id=str(res.inserted_id),
                                            file_name=str(file_name),
                                            pinned_source_name=str(pinned_source_name or ""),
                                            errors=unpin_errors,
                                        )
                                    except Exception:
                                        pass
                                    try:
                                        logger.warning(
                                            "Failed to unpin previous pinned docs after edit",
                                            extra={
                                                "user_id": int(user_id),
                                                "file_id": str(res.inserted_id),
                                                "file_name": str(file_name),
                                                "pinned_source_name": str(pinned_source_name or ""),
                                                "errors": unpin_errors,
                                            },
                                        )
                                    except Exception:
                                        pass
                            try:
                                # איפוס טיוטת עריכה מקומית רק לאחר שמירה מוצלחת (redirect ל-view)
                                session[_EDIT_CLEAR_DRAFT_SESSION_KEY] = str(file_id)
                            except Exception:
                                pass
                            if markdown_image_payloads:
                                try:
                                    _save_markdown_images(db, user_id, res.inserted_id, markdown_image_payloads)
                                except Exception:
                                    pass
                            if name_changed:
                                # בשם אחר נוסף קובץ לרשימות. הפתקים והשיוך
                                # לאוספים נשארים על הקובץ שנערך, שעדיין קיים,
                                # ולכן אין כאן העברה — רק ביטול הקאש, כדי שהקובץ
                                # החדש יופיע ב-``/files`` מיד ולא אחרי
                                # ``FILES_PAGE_CACHE_TTL``. עד 4.11.2026 הביטול הזה
                                # הגיע כתופעת לוואי של העברת האוספים.
                                _invalidate_user_cache_after_write(user_id, "edit_new_name")
                            view_args: Dict[str, Any] = {'file_id': str(res.inserted_id)}
                            if description_refusal is not None:
                                view_args[DESCRIPTION_KEPT_PARAM] = description_refusal['actual_chars']
                            # קבצי Markdown – מפנים ישירות לתצוגת Markdown במקום תצוגת קוד
                            if _is_markdown_file(language, file_name):
                                if _log_webapp_user_activity():
                                    session['_skip_view_activity_once'] = True
                                return redirect(url_for('md_preview', **view_args))
                            if _log_webapp_user_activity():
                                session['_skip_view_activity_once'] = True
                            return redirect(url_for('view_file', **view_args))
                        error = 'שמירת הקובץ נכשלה'
                    except Exception as _e:
                        error = f'שמירת הקובץ נכשלה: {_e}'
        except Exception as e:
            error = f'שגיאה בעריכה: {e}'

    # טופס עריכה (GET או POST עם שגיאה)
    try:
        user_langs = db.code_snippets.distinct('programming_language', {'user_id': user_id}) if db is not None else []
    except Exception:
        user_langs = []
    languages = _build_language_choices(user_langs)

    # המרה לנתונים לתבנית
    code_value = file.get('code') or file.get('content') or ''
    file_data = {
        'id': str(file.get('_id')),
        'file_name': file.get('file_name') or '',
        'language': file.get('programming_language') or 'text',
        'description': file.get('description') or '',
        'tags': file.get('tags') or [],
        'version': (file.get('version', 1) if not is_large else None),
        'is_large': bool(is_large),
        'source_url': file.get('source_url') or '',
    }

    # תמונות Markdown לגרסה הנוכחית (לצורך תצוגה/מחיקה ב-edit) — רק לקבצים רגילים
    existing_images: List[Dict[str, Any]] = []
    if not is_large:
        try:
            cursor = db.markdown_images.find(
                {'snippet_id': file.get('_id'), 'user_id': user_id}
            ).sort('order', 1)
            for img in cursor:
                existing_images.append({
                    'id': str(img.get('_id')),
                    'url': url_for('get_markdown_image', file_id=file_id, image_id=str(img.get('_id'))),
                    'name': img.get('file_name') or 'image',
                })
        except Exception:
            existing_images = []

    return render_template('edit_file.html',
                         user=session['user_data'],
                         file=file_data,
                         code_value=code_value,
                         languages=languages,
                         existing_images=existing_images,
                         error=error,
                         success=success,
                         description_kept_chars=description_kept_chars,
                         bot_username=BOT_USERNAME_CLEAN)

@app.route('/download/<file_id>')
@login_required
@traced("files.download")
def download_file(file_id):
    """הורדת קובץ"""
    db = get_db()
    user_id = session['user_id']
    
    try:
        file, _kind = _get_user_any_file_by_id(db, user_id, file_id)
    except Exception as e:
        logger.exception("DB error fetching file for download", extra={"file_id": file_id, "user_id": user_id, "error": str(e)})
        abort(500)
    
    if not file:
        abort(404)
    
    # קביעת סיומת קובץ
    language = file.get('programming_language', 'txt')
    extensions = {
        'python': 'py',
        'javascript': 'js',
        'typescript': 'ts',
        'java': 'java',
        'cpp': 'cpp',
        'c': 'c',
        'csharp': 'cs',
        'go': 'go',
        'rust': 'rs',
        'ruby': 'rb',
        'php': 'php',
        'swift': 'swift',
        'kotlin': 'kt',
        'html': 'html',
        'css': 'css',
        'sql': 'sql',
        'bash': 'sh',
        'shell': 'sh',
        'dockerfile': 'dockerfile',
        'yaml': 'yaml',
        'json': 'json',
        'xml': 'xml',
        'markdown': 'md'
    }
    
    ext = extensions.get(language.lower(), 'txt')
    filename = file['file_name']
    if not filename.endswith(f'.{ext}'):
        filename = f"{filename}.{ext}"
    
    # יצירת קובץ זמני והחזרתו
    from io import BytesIO
    body = (file.get('code') or file.get('content') or '')
    file_content = BytesIO(str(body).encode('utf-8'))
    file_content.seek(0)
    
    return send_file(
        file_content,
        as_attachment=True,
        download_name=filename,
        mimetype='text/plain'
    )

# "יש לקובץ תצוגת דפדפן" — הכלל ב-``webapp/html_preview_frame.py`` (``is_html_file``), והוא גם מה שהתבניות מקבלות.
_is_html_file = html_preview_frame.is_html_file
for _global_name, _global_func in html_preview_frame.TEMPLATE_GLOBALS.items():
    app.add_template_global(_global_func, _global_name)


@app.route('/html/<file_id>')
@login_required
def html_preview(file_id):
    """תצוגת דפדפן לקובץ HTML בתוך iframe עם sandbox, ועליה הפתקים של הקובץ.

    המסגרת טוענת את ``/raw_html`` עם :data:`webapp.html_preview_frame.REPORT_SCROLL_PARAM`, כדי שהפתקים ינועו עם
    הגלילה בתוכה; "חלון חדש" טוען אותו בלי הפרמטר. ``type`` ההודעות של המדווח עובר לדף מכאן, ולא נכתב בו פעם שנייה.
    """
    db = get_db()
    user_id = session['user_id']
    try:
        file, kind = _get_user_any_file_by_id(db, user_id, file_id)
    except Exception:
        abort(404)
    if not file:
        abort(404)

    language = (file.get('programming_language') or '').lower()
    file_name = file.get('file_name') or 'index.html'
    # מציגים תצוגת דפדפן רק לקבצי HTML
    if not _is_html_file(language, file_name):
        return redirect(url_for('view_file', file_id=file_id))

    file_data = {
        'id': str(file.get('_id')),
        'file_name': file_name,
        'language': language or 'html',
        # קובץ גדול (``large_files``) — בלי כפתור השיתוף: ``create_public_share`` משתף רק מ-``code_snippets``.
        'is_large': kind == 'large',
    }
    frame = {
        'src': url_for('raw_html', file_id=file_data['id'], **{html_preview_frame.REPORT_SCROLL_PARAM: '1'}),
        'new_window_src': url_for('raw_html', file_id=file_data['id']),
        'scroll_message_type': html_preview_frame.SCROLL_MESSAGE_TYPE,
        'scroll_request_type': html_preview_frame.SCROLL_REQUEST_TYPE,
        'scroll_command_type': html_preview_frame.SCROLL_COMMAND_TYPE,
    }
    return render_template('html_preview.html', user=session.get('user_data', {}), file=file_data, frame=frame,
                           bot_username=BOT_USERNAME_CLEAN)

@app.route('/raw_html/<file_id>')
@login_required
def raw_html(file_id):
    """מחזיר את ה-HTML הגולמי להצגה בתוך ה-iframe (אותו דומיין)."""
    db = get_db()
    user_id = session['user_id']
    try:
        file, _kind = _get_user_any_file_by_id(db, user_id, file_id)
    except Exception:
        abort(404)
    if not file:
        abort(404)

    code = (file.get('code') or file.get('content') or '')
    # קביעת מצב הרצה: ברירת מחדל ללא סקריפטים
    scripts_enabled = html_preview_frame.scripts_requested(request.args)
    # מדווח הגלילה — רק למסגרת של ``/html/<id>``, שהפתקים שמעליה נעים לפיו. "חלון חדש" אינו שולח את הפרמטר
    # ומקבל את הקובץ כמו שהוא. שלושת המצבים וה-CSP של כל אחד: ``webapp/html_preview_frame.py``.
    # שים לב: בכל המצבים ה-iframe נשאר בסנדבוקס ללא allow-forms/allow-popups/allow-same-origin.
    report_scroll = request.args.get(html_preview_frame.REPORT_SCROLL_PARAM) == '1'
    # קובץ עם CSP משלו חוסם את המדווח ממילא, ו-``allow-scripts`` רק היה מסתיר את ה-``<noscript>`` שלו — לכן בלי "אפשר
    # JS" הוא מוגש בלי מדווח, כמו ב"חלון חדש" (``declares_own_csp``).
    if report_scroll and not scripts_enabled and html_preview_frame.declares_own_csp(str(code)):
        report_scroll = False
    reporter_nonce = html_preview_frame.new_reporter_nonce() if (report_scroll and not scripts_enabled) else None
    csp = html_preview_frame.raw_html_csp(scripts_enabled=scripts_enabled, reporter_nonce=reporter_nonce)
    if report_scroll:
        code = html_preview_frame.with_scroll_reporter(str(code), nonce=reporter_nonce,
                                                       file_scripts_enabled=scripts_enabled)

    resp = Response(code, mimetype='text/html; charset=utf-8')
    resp.headers['Content-Security-Policy'] = csp
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['Referrer-Policy'] = 'no-referrer'
    resp.headers['Cache-Control'] = 'no-store'
    return resp


# --- תצוגת SVG ---------------------------------------------------------------
# סיומות שנחשבות קובץ SVG לצורך כפתור התצוגה 🌐
_SVG_FILE_EXTENSIONS = ('.svg',)
# תגית ה-<svg> הפותחת, לזיהוי ולהשלמת xmlns חסר
_SVG_OPEN_TAG_RE = re.compile(r'<svg\b[^>]*>', re.IGNORECASE)
_SVG_XMLNS_RE = re.compile(r'\bxmlns\s*=', re.IGNORECASE)
# ספרייט אייקונים – קובץ שכולו <symbol> לא מצייר כלום עד שמפנים אליו ב-<use>
_SVG_SYMBOL_RE = re.compile(r'<symbol\b', re.IGNORECASE)
# בלוקים שלא מציירים בעצמם, אלא רק מגדירים תוכן לשימוש חוזר
_SVG_HIDDEN_BLOCK_RE = re.compile(r'<(defs|symbol)\b[^>]*>.*?</\1\s*>', re.IGNORECASE | re.DOTALL)
# הרכיבים ש-SVG באמת מצייר איתם
_SVG_DRAWABLE_RE = re.compile(
    r'<(path|circle|ellipse|rect|line|polyline|polygon|text|image|use|foreignObject)\b',
    re.IGNORECASE,
)


def _is_svg_file(file_name: Optional[str]) -> bool:
    """האם הקובץ הוא SVG, לפי הסיומת בלבד.

    זיהוי השפה האוטומטי מסמן קבצי SVG כ-xml (כי מבחינת תוכן זה באמת XML),
    ולכן אי אפשר להסתמך עליו כדי להבדיל בין SVG לבין XML רגיל.
    """
    if not isinstance(file_name, str):
        return False
    return file_name.strip().lower().endswith(_SVG_FILE_EXTENSIONS)


def _ensure_svg_xmlns(code: str) -> str:
    """משלים xmlns חסר בתגית ה-<svg> הפותחת.

    SVG שנטען כתמונה נפרס כ-XML, ובלי ה-namespace הדפדפן מסרב לצייר אותו.
    זה קורה הרבה כשמעתיקים SVG מתוך JSX או מתוך דף HTML, שם ה-namespace
    מיותר ולכן נשמט. משלימים אותו כאן כדי שהתצוגה לא תישבר בגלל פרט טכני.
    """
    text = code or ''
    match = _SVG_OPEN_TAG_RE.search(text)
    if not match:
        return text
    open_tag = match.group(0)
    if _SVG_XMLNS_RE.search(open_tag):
        return text
    # הזרקה מיד אחרי "<svg" – ארבעת התווים הראשונים של התגית
    patched = open_tag[:4] + ' xmlns="http://www.w3.org/2000/svg"' + open_tag[4:]
    return text[:match.start()] + patched + text[match.end():]


def _is_svg_sprite(code: str) -> bool:
    """האם ה-SVG הוא ספרייט – כלומר לא יצייר כלום בתצוגה רגילה.

    לא מספיק לחפש <symbol>: קובץ רגיל יכול להחזיק symbol בתוך <defs> ובכל
    זאת לצייר משהו בעצמו. לכן מסירים קודם את הבלוקים שלא מציירים, ורק אם
    לא נשאר אף רכיב מצויר מדובר בספרייט.
    """
    text = code or ''
    if not _SVG_SYMBOL_RE.search(text):
        return False
    visible = _SVG_HIDDEN_BLOCK_RE.sub('', text)
    return not _SVG_DRAWABLE_RE.search(visible)


@app.route('/svg/<file_id>')
@login_required
def svg_preview(file_id):
    """תצוגה מרונדרת של קובץ SVG, עם אפשרות להחליף רקע."""
    db = get_db()
    user_id = session['user_id']
    try:
        file, _kind = _get_user_any_file_by_id(db, user_id, file_id)
    except Exception:
        abort(404)
    if not file:
        abort(404)

    # מציגים תצוגת SVG רק לקבצי SVG. בלי ברירת מחדל לשם – קובץ בלי שם לא
    # יעבור את הבדיקה ב-/raw_svg, והתוצאה תהיה עמוד עם תמונה שבורה.
    file_name = file.get('file_name')
    if not _is_svg_file(file_name):
        return redirect(url_for('view_file', file_id=file_id))

    code = str(file.get('code') or file.get('content') or '')
    file_data = {
        'id': str(file.get('_id')),
        'file_name': file_name,
        'language': (file.get('programming_language') or 'xml').lower(),
        # ספרייט נראה כמו תצוגה ריקה, ולכן מתריעים עליו מראש
        'is_sprite': _is_svg_sprite(code),
    }
    return render_template('svg_preview.html', user=session.get('user_data', {}), file=file_data, bot_username=BOT_USERNAME_CLEAN)


@app.route('/raw_svg/<file_id>')
@login_required
def raw_svg(file_id):
    """מחזיר את ה-SVG הגולמי לטעינה בתוך <img> בעמוד התצוגה.

    התגובה מוגשת כ-image/svg+xml: בהקשר של <img> הדפדפן מרנדר SVG במצב
    סטטי מאובטח – בלי סקריפטים, בלי משאבים חיצוניים ובלי אינטראקטיביות.
    כותרת ה-CSP מוסיפה שכבה שנייה, ומגנה גם כשפותחים את הכתובת ישירות.
    """
    db = get_db()
    user_id = session['user_id']
    try:
        file, _kind = _get_user_any_file_by_id(db, user_id, file_id)
    except Exception:
        abort(404)
    if not file:
        abort(404)

    if not _is_svg_file(file.get('file_name')):
        abort(404)

    code = _ensure_svg_xmlns(str(file.get('code') or file.get('content') or ''))
    csp = \
        "sandbox; " \
        "default-src 'none'; " \
        "base-uri 'none'; " \
        "form-action 'none'; " \
        "connect-src 'none'; " \
        "img-src data:; " \
        "style-src 'unsafe-inline'; " \
        "font-src data:; " \
        "object-src 'none'; " \
        "frame-ancestors 'self'; " \
        "script-src 'none'"

    resp = Response(code, content_type='image/svg+xml; charset=utf-8')
    resp.headers['Content-Security-Policy'] = csp
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['Referrer-Policy'] = 'no-referrer'
    resp.headers['Cache-Control'] = 'no-store'
    resp.headers['Content-Disposition'] = 'inline'
    return resp


@app.route('/md/<file_id>')
@login_required
def md_preview(file_id):
    """תצוגת Markdown מעוצבת ועשירה, עם הרחבות GFM/KaTeX/Mermaid.

    מציג קבצי Markdown (.md) בדפדפן ברינדור עשיר. לא מבצע הרצת סקריפטים מהתוכן.
    הרינדור עצמו מתבצע בצד הלקוח באמצעות ספריות CDN (markdown-it + plugins),
    ומופעלות תוספות ביצועים כגון טעינה עצלה לתמונות ו-render מדורג למסמכים ארוכים.
    """
    db = get_db()
    user_id = session['user_id']
    try:
        file, _kind = _get_user_any_file_by_id(db, user_id, file_id)
    except Exception:
        abort(404)
    if not file:
        abort(404)

    # אותו הקשר בדיוק כמו בעמוד הקובץ, ומאותה פונקציה — הבאנר הוא תבנית
    # אחת שנכללת משני העמודים, ולכן גם המידע שמזין אותו מגיע ממקום אחד.
    version_context = _file_version_context(db, user_id, file, _kind)
    is_read_only_version = bool(version_context)

    file_name = (file.get('file_name') or '').strip()
    language = (file.get('programming_language') or '').strip().lower()
    # אם סומן כ-text אך הסיומת .md – התייחס אליו כ-markdown
    if (not language or language == 'text') and file_name.lower().endswith('.md'):
        language = 'markdown'
    code = _display_text(file)
    # הכפתור "שאל את המסמך" מרונדר לתוך ה-HTML ואינו נגזר מהמסמך שמוצג, ולכן הוא נכנס לוולידטור ולמפתח הקאש, כמו
    # הערכה וגופן הפתקים: בלעדיו, משתמש שהפך לפרימיום — או אדמין שנכנס למצב צפייה כמשתמש — היה מקבל 304 עם הכפתור
    # הישן. הוא נוסף רק כשהכפתור מוצג, כך שמי שאינו מקבל אותו מקבל את אותו ETag ואותו מפתח כמו קודם.
    file_ask_shown = _file_ask_shown(user_id)
    # "סכם את המסמך" — אותה סיבה ואותו טיפול כמו "שאל", עם וריאנט ופרמטר משלו.
    file_summary_shown = _file_summary_shown(user_id)

    # כיבוי קאש יזום לפי פרמטר no_cache/nc
    try:
        _no_cache_param = (request.args.get('no_cache') or request.args.get('nc') or '').strip().lower()
        force_no_cache = _no_cache_param in ('1', 'true', 'yes')
    except Exception:
        force_no_cache = False

    # --- HTTP cache validators (ETag / Last-Modified) ---
    # **שליפה אחת לשני הוולידטורים.** ``/md/<id>`` הוא מסלול חם, וכל
    # בקשה עוברת כאן — כולל בקשות ולידציה שיסתיימו ב-304. שני ההילפרים
    # קוראים את אותו מסמך משתמש, ולכן הוא נשלף פעם אחת ומועבר לשניהם
    # במקום ששניהם יפנו למסד בנפרד.
    #
    # **ולא שולפים כשאיש לא צריך:** ``_resolve_theme_raw_token`` מדלג על
    # המסד כשה-cookie של הערכה תקף ובמצב ``device``, ו-``_resolve_note_fonts``
    # מדלג באותם תנאים. כששני ה-scopes הם ``device`` עם cookies תקינים —
    # אפס שאילתות, כפי שהיה לפני ההוספה.
    _etag_user_doc = None
    if user_id and _etag_needs_user_doc():
        try:
            _etag_user_doc = get_db().users.find_one(
                {'user_id': int(user_id)}, ETAG_USER_PROJECTION
            ) or {}
        except Exception:
            _etag_user_doc = None

    theme_key = _get_theme_etag_key(user_id, user_doc=_etag_user_doc)
    # ``note_fonts`` בוולידטור: העמוד הזה מרנדר את ההעדפה לתוך ה-HTML,
    # ובלי זה שינוי ההגדרה מחזיר את אותו ETag ← 304 ← הדגל הישן.
    note_fonts_key = _note_fonts_etag_key(user_id, user_doc=_etag_user_doc)
    # מצב הבאנר בוולידטור מאותה סיבה כמו ``theme`` ו-``note_fonts``:
    # הוא מרונדר לתוך ה-HTML ואינו נגזר מהמסמך שמוצג, ולכן בלעדיו
    # ``If-None-Match`` היה מחזיר 304 עם "גרסה N מתוך M" ישן.
    _banner_key = ""
    if version_context:
        _banner_key = "{}{}".format(
            version_context.get('state'),
            version_context.get('latest_version') or '',
        )
    # ערכת המסמך — אותה סיבה: ה-CSS שלה מרונדר לתוך ה-HTML. הכרעה אחת שממנה נגזרים גם המפתחות וגם הרינדור
    # (``_resolve_md_doc_theme``). המפתח נוסף רק כשיש ערכת מסמך, כך שמי שאין לו אחת מקבל את אותו ETag כמו קודם.
    md_doc_theme = _resolve_md_doc_theme(user_id, user_doc=_etag_user_doc)
    md_doc_theme_key = _md_doc_theme_etag_key(md_doc_theme)
    _etag_variant = f"{theme_key}|{note_fonts_key}|{_banner_key}"
    if md_doc_theme_key:
        _etag_variant += f"|{md_doc_theme_key}"
    if file_ask_shown:
        _etag_variant += "|ask"
    if file_summary_shown:
        _etag_variant += "|summary"
    etag = _compute_file_etag(file, variant=_etag_variant)
    last_modified_dt = _file_last_modified(file)
    last_modified_str = http_date(last_modified_dt)
    inm = request.headers.get('If-None-Match')
    if not force_no_cache and inm and inm == etag:
        resp = Response(status=304)
        resp.headers['ETag'] = etag
        resp.headers['Last-Modified'] = last_modified_str
        return resp
    # **``If-Modified-Since`` אינו מכריע כאן, לפי התקן עצמו.**
    #
    # RFC 9110 §13.1.3: *"A recipient MUST ignore the If-Modified-Since
    # header field if the resource does not have a modification date
    # available."* — ולייצוג הזה אין כזה. ``last_modified_dt`` הוא תאריך
    # **הקובץ**, בעוד שה-HTML תלוי גם בערכת הנושא וגם בגופן הפתקים, שהם
    # פר-משתמש ופר-מכשיר ואין להם תאריך שינוי. לקוח ששלח ``IMS`` בלבד
    # אחרי שינוי גופן היה מקבל 304 עם הדגל הישן.
    #
    # אותה סעיף גם מגדיר את התכלית של ``IMS``: *"to allow efficient
    # updates of a cached representation **that does not have an entity
    # tag**"* — ולעמוד הזה **יש** ETag, שכן מקודד את ההעדפות. הוולידטור
    # החזק כבר עושה את העבודה, והחלש רק יכול לטעות.
    #
    # ``Last-Modified`` ממשיך להישלח כמטא-דאטה; ה-``after_request`` שם
    # ``private, max-age=0, must-revalidate``, ולכן קאש משותף אינו
    # רשאי להשתמש בו כהיוריסטיקה.

    # --- Cache: תוצר ה-HTML של תצוגת Markdown (תבנית) ---
    should_cache = getattr(cache, 'is_enabled', False)
    md_cache_key = None
    # עמוד של גרסה ישנה אינו נשמר בקאש. ה-HTML שלו נושא את מספר הגרסה
    # האחרונה, שמשתנה בכל שמירה ואינו חלק מהמפתח — ייצוג שתלוי במשהו
    # שמחוץ למפתח אינו אמור להישמר. הוספת המספר למפתח הייתה פיצוי על
    # הצימוד; זה מנתק אותו. עמוד הגרסה הנוכחית אינו נושא באנר ולכן
    # ממשיך להישמר בדיוק כמו קודם, עם אותו מפתח.
    if should_cache and not force_no_cache and not is_read_only_version:
        try:
            # בתצוגה זו התוכן מגיע כתוכן גולמי ומעובד בצד לקוח; ה-HTML תלוי רק בפרמטרים הללו
            _params = {
                'file_name': file_name,
                'lang': 'markdown',
                'theme': theme_key,
                # אותה החלטה כמו ב-ETag שלמעלה. הבלוק הזה רץ רק כשקאש
                # ה-Redis דלוק; ה-ETag רץ תמיד. שניהם מקודדים את אותו
                # ערך, כדי שלא ייווצר פער בין שני הוולידטורים.
                'nf': note_fonts_key,
                # גרסת deploy במפתח: אחרת ה-HTML המרונדר הישן מוגש עד פקיעת ה-TTL (30 דק')
                'sv': _STATIC_VERSION,
            }
            # ערכת המסמך — אותו ערך כמו ב-ETag, ורק כשיש כזו, כדי שמפתח של מי שאין לו לא ישתנה.
            if md_doc_theme_key:
                _params['dt'] = md_doc_theme_key
            # "שאל את המסמך" — אותה החלטה כמו ב-ETag שלמעלה, ומאותה סיבה.
            if file_ask_shown:
                _params['ask'] = 1
            if file_summary_shown:
                _params['summary'] = 1
            _raw = json.dumps(_params, sort_keys=True, ensure_ascii=False)
            _hash = hashlib.sha256(_raw.encode('utf-8')).hexdigest()[:24]
            md_cache_key = f"web:md_preview:user:{user_id}:{file_id}:{_hash}"
            cached_html = cache.get(md_cache_key)
            if isinstance(cached_html, str) and cached_html:
                resp = Response(cached_html, mimetype='text/html; charset=utf-8')
                resp.headers['ETag'] = etag
                resp.headers['Last-Modified'] = last_modified_str
                return resp
        except Exception:
            try:
                fallback_hash = hashlib.sha256(str(theme_key).encode('utf-8')).hexdigest()[:12]
            except Exception:
                fallback_hash = "theme"
            md_cache_key = f"web:md_preview:user:{user_id}:{file_id}:{fallback_hash}:fallback"

    # הצג תצוגת Markdown רק אם זה אכן Markdown
    if not _is_markdown_file(language, file_name):
        return redirect(url_for('view_file', file_id=file_id))

    file_data = {
        'id': str(file.get('_id')),
        'file_name': file_name or 'README.md',
        'language': 'markdown',
        # קובץ גדול (``large_files``) — בלי כפתורי השיתוף: ``create_public_share`` משתף רק מ-``code_snippets``.
        'is_large': _kind == 'large',
    }
    # העבר את התוכן ללקוח בתור JSON כדי למנוע בעיות escaping
    # בדיקת הרשאת אדמין כדי לאפשר פיצ'רים ייעודיים בצד לקוח (ללא שינוי תוכן)
    actual_is_admin = False
    try:
        actual_is_admin = bool(is_admin(int(user_id)))
    except Exception:
        actual_is_admin = False
    if is_impersonating_safe():
        user_is_admin = False
    else:
        user_is_admin = actual_is_admin

    html = render_template(
        'md_preview.html',
        user=session.get('user_data', {}),
        file=file_data,
        version_context=version_context,
        # הדגל מגיע מהשרת ואינו נגזר מחדש בכל תבנית: ``/md/<גרסה ישנה>``
        # הציג באנר שאומר "פעולות העריכה מושבתות" ולצידו כפתור "ערוך"
        # פעיל, כי הגזירה נכתבה ב-``view_file.html`` בלבד.
        is_read_only_version=is_read_only_version,
        md_code=code,
        bot_username=BOT_USERNAME_CLEAN,
        can_save_shared=False,
        is_admin=user_is_admin,
        md_doc_theme=_md_doc_theme_template_context(md_doc_theme),
        file_ask_shown=file_ask_shown,
        file_summary_shown=file_summary_shown,
    )
    # אפשרות לעקיפת קאש לדף הזה לפי פרמטר no_cache/nc — לאחר הרנדר אך לפני אחסון בקאש
    if force_no_cache:
        resp = Response(html, mimetype='text/html; charset=utf-8')
        resp.headers['ETag'] = etag
        resp.headers['Last-Modified'] = last_modified_str
        resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate'
        resp.headers['Pragma'] = 'no-cache'
        return resp

    if should_cache and md_cache_key and not force_no_cache:
        try:
            cache.set_dynamic(
                md_cache_key,
                html,
                "markdown_render",
                {
                    "user_id": user_id,
                    "user_tier": session.get("user_tier", "regular"),
                    "last_modified_hours_ago": max(0.0, (datetime.now(timezone.utc) - (file.get('updated_at') or last_modified_dt)).total_seconds() / 3600.0) if file else 24,
                    "endpoint": "md_preview",
                },
            )
        except Exception:
            try:
                cache.set(md_cache_key, html, MD_PREVIEW_CACHE_TTL)
            except Exception:
                pass
    resp = Response(html, mimetype='text/html; charset=utf-8')
    resp.headers['ETag'] = etag
    resp.headers['Last-Modified'] = last_modified_str
    return resp


def _model_button_shown(user_id: Any, offered) -> bool:
    """האם להציג בתצוגת ה-Markdown כפתור של פיצ'ר שקורא למודל שפה — "שאל את המסמך" ו"סכם את המסמך" — כש-``offered``
    הוא ``is_offered`` של השירות שלו.

    פרימיום או אדמין, **בערכים האפקטיביים** — כמו ``user_is_premium`` ו-``user_is_admin`` של ``inject_globals``: במצב
    צפייה כמשתמש (``is_impersonating_safe``) הכפתור לא מוצג. וההגדרות מוגדרות, גם אם חלקית (``offered()``, כמו "חלץ").
    הנתיב של כל פיצ'ר בודק את הערכים האמיתיים (:func:`_premium_or_admin`). הכלל כתוב כאן פעם אחת לשני הכפתורים.
    """
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return False
    if is_impersonating_safe():
        return False
    return (is_admin(uid) or is_premium(uid)) and offered()


def _premium_or_admin(user_id: Any) -> bool:
    """האם המשתמש פרימיום או אדמין **בערכים האמיתיים** (``is_admin`` / ``is_premium`` מ-``user_roles``) — הבדיקה של
    הנתיבים שקוראים למודל שפה מתצוגת ה-Markdown (``api_file_ask``, ``api_file_summary``). כל נתיב מסרב בעצמו, ב-JSON
    (``not_premium``, 403), ולא ``premium_or_admin_required``: הוא מפנה להתחברות או מחזיר עמוד שגיאה, וזה לא מתאים
    לנקודת קצה שהדפדפן קורא ב-``fetch``."""
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return False
    return is_admin(uid) or is_premium(uid)


def _model_file_reader(user_id: Any, file_id: str):
    """הקריאה של הקובץ שמוצג, לשירות של פיצ'ר שקורא למודל שפה (``read_user_file`` ב-``services/user_file_read.py``):
    פונקציה שמחזירה את הטקסט שלו באותו כלל של התצוגה (``_display_text``), או ``None`` כשאין למשתמש קובץ כזה.

    **המסד נלקח רק כשהשירות קורא את הקובץ** — אחרי שהבקשה, ההגדרות והתהליך נבדקו. כך בקשה לא תקינה או הגדרות חסרות
    מקבלות את הקוד שלהן גם כשהמסד בצינון (``get_db`` מחזיר ``None``), ולא ``database_unavailable``; את הכשל הזה הפונקציה
    זורקת כ-``FileReadError``, ש-``read_user_file`` מעביר כמו שהוא. עם בדיקת הבעלות, קובץ רגיל או של ``large_files``,
    וגרסה ישנה בדיוק כמו שהיא מוצגת (``_find_user_any_file_by_id``) — ולא ``_get_user_any_file_by_id``, שבולעת כשל של
    המסד ועונה "לא נמצא", והתשובה הייתה אומרת "הקובץ לא נמצא" — בלי ניסיון חוזר — על קובץ שקיים.
    """
    from services.user_file_read import FileReadError

    def read():
        db, db_failure = _docs_index_db()
        if db_failure is not None:
            payload, status = db_failure
            raise FileReadError(payload['error'], status)
        doc, _kind = _find_user_any_file_by_id(db, user_id, file_id)
        return _display_text(doc) if doc else None

    return read


def _file_ask_shown(user_id: Any) -> bool:
    """האם להציג בתצוגת ה-Markdown את הכפתור "שאל את המסמך" (``services/file_ask_service.py``) — הכלל של
    :func:`_model_button_shown`. הנתיב עצמו (``api_file_ask``) בודק את הערכים האמיתיים."""
    from services import file_ask_service as file_ask

    return _model_button_shown(user_id, file_ask.is_offered)


def _file_summary_shown(user_id: Any) -> bool:
    """האם להציג בתצוגת ה-Markdown את הכפתור "סכם את המסמך" (``services/file_summary_service.py``) — הכלל של
    :func:`_model_button_shown`. הנתיב עצמו (``api_file_summary``) בודק את הערכים האמיתיים."""
    from services import file_summary_service as file_summary

    return _model_button_shown(user_id, file_summary.is_offered)


@app.route('/api/file/<file_id>/ask', methods=['POST'])
@login_required
def api_file_ask(file_id):
    """"שאל את המסמך" בתצוגת ה-Markdown, לפרימיום ומעלה: גוף ``{"question": ...}``, ותשובה עם המקומות בקובץ שעונים
    על השאלה, או ``found: false``.

    הלוגיקה, הקודים והאירוע ב-``services/file_ask_service.py``. הקובץ נקרא כאן ולא נשלח מהדפדפן (:func:`_model_file_reader`),
    והטקסט באותו כלל של התצוגה (``_display_text``).

    **ההרשאה נבדקת על הערכים האמיתיים** (:func:`_premium_or_admin`), עם סירוב ב-JSON (``not_premium``, 403).
    **אין מגבלת קצב משלו:** המגבלה הגורפת של Flask-Limiter (``default_limits``)
    חלה עליו, ומשתמשי פרימיום אינם פטורים ממנה (``_is_rate_limit_exempt_user`` פוטר רק אדמין ורשימת היתר). כשל של
    המסד שאינו "לא זמין" או "איטי" הוא באג ולא נתפס כאן: הוא מגיע ל-``handle_exception``, שרושם אותו עם ה-traceback.
    """
    from services import file_ask_service as file_ask

    failed = _model_failure_responder(file_ask.retry_makes_sense)

    user_id = session['user_id']
    if not _premium_or_admin(user_id):
        return failed({'ok': False, 'error': 'not_premium'}, 403)
    body, failure = _docs_index_json_body()
    if failure is not None:
        payload, status = failure
        return failed(payload, status)

    try:
        result = file_ask.ask(body.get('question'), _model_file_reader(user_id, file_id))
    except file_ask.FileAskError as exc:
        return failed(exc.payload(), exc.http_status)
    return jsonify({'ok': True, **result}), 200


@app.route('/api/file/<file_id>/summary', methods=['POST'])
@login_required
def api_file_summary(file_id):
    """"סכם את המסמך" בתצוגת ה-Markdown, לפרימיום ומעלה: גוף ``{"instructions": ..., "level": ...}``, ותשובה עם הסיכום.

    הלוגיקה, הקודים והאירוע ב-``services/file_summary_service.py``. הקובץ נקרא כאן ולא נשלח מהדפדפן
    (:func:`_model_file_reader`, כמו ב-``api_file_ask``), והטקסט באותו כלל של התצוגה (``_display_text``). התשובה:
    ``{"ok": true, "summary": ...}``. את הפתק יוצר הדפדפן על המסמך שמוצג (``md-summary.js``), ולכן אין בתשובה שם קובץ
    או קישור.

    **ההרשאה נבדקת על הערכים האמיתיים** (:func:`_premium_or_admin`), עם סירוב ב-JSON (``not_premium``, 403). **אין
    מגבלת קצב משלו**, כמו ``api_file_ask``: המגבלה הגורפת של Flask-Limiter חלה עליו.
    """
    from services import file_summary_service as file_summary

    failed = _model_failure_responder(file_summary.retry_makes_sense)

    user_id = session['user_id']
    if not _premium_or_admin(user_id):
        return failed({'ok': False, 'error': 'not_premium'}, 403)
    body, failure = _docs_index_json_body()
    if failure is not None:
        payload, status = failure
        return failed(payload, status)

    try:
        result = file_summary.summarize(body.get('instructions'), body.get('level'),
                                        _model_file_reader(user_id, file_id))
    except file_summary.FileSummaryError as exc:
        return failed(exc.payload(), exc.http_status)
    return jsonify({'ok': True, **result}), 200


@app.route('/read/<path:filename>')
@login_required
def reader_mode(filename):
    """Reader mode for markdown files by file name."""
    db = get_db()
    user_id = session['user_id']
    name = (filename or '').strip()
    if not name:
        abort(404)

    try:
        doc = db.code_snippets.find_one(
            {
                'user_id': user_id,
                'file_name': name,
                'is_active': True,
            },
            sort=[('version', DESCENDING), ('updated_at', DESCENDING), ('_id', DESCENDING)],
        )
    except Exception as e:
        logger.exception("DB error fetching file for reader mode", extra={
            "file_name": name,
            "user_id": user_id,
            "error": str(e),
        })
        abort(500)

    if not doc:
        abort(404)

    theme_key = _get_theme_etag_key(user_id)
    etag = _compute_file_etag(doc, variant=theme_key)
    last_modified_dt = _file_last_modified(doc)
    last_modified_str = http_date(last_modified_dt)
    inm = request.headers.get('If-None-Match')
    if inm and inm == etag:
        resp = Response(status=304)
        resp.headers['ETag'] = etag
        resp.headers['Last-Modified'] = last_modified_str
        return resp
    ims = request.headers.get('If-Modified-Since')
    # RFC 7232 §3.3: אם קיים If-None-Match, מתעלמים מ-If-Modified-Since (אחרת 304 מיושן)
    if ims and not inm:
        try:
            ims_dt = parse_date(ims)
        except Exception:
            ims_dt = None
        if ims_dt is not None and last_modified_dt.replace(microsecond=0) <= ims_dt:
            resp = Response(status=304)
            resp.headers['ETag'] = etag
            resp.headers['Last-Modified'] = last_modified_str
            return resp

    file_name = (doc.get('file_name') or 'README.md').strip() or 'README.md'
    language = (doc.get('programming_language') or '').strip().lower()
    if (not language or language == 'text') and file_name.lower().endswith('.md'):
        language = 'markdown'
    if not _is_markdown_file(language, file_name):
        return redirect(url_for('view_file', file_id=str(doc.get('_id'))))

    code = (doc.get('code') or doc.get('content') or '')
    rendered_html, pygments_css = _render_markdown_preview(code)
    back_url = url_for('md_preview', file_id=str(doc.get('_id')))

    html = render_template(
        'reader_mode.html',
        title=file_name,
        subtitle=None,
        content=rendered_html,
        pygments_css=pygments_css,
        back_url=back_url,
    )
    resp = Response(html, mimetype='text/html; charset=utf-8')
    resp.headers['ETag'] = etag
    resp.headers['Last-Modified'] = last_modified_str
    return resp


# ============================================
# Styled HTML Export Routes
# ============================================


@app.route('/export/styled/<file_id>', methods=['GET', 'POST'])
@login_required
@premium_or_admin_required
@traced("export.styled_html")
def export_styled_html(file_id):
    """
    ייצוא קובץ Markdown כ-HTML מעוצב להורדה.

    GET Query params:
        theme: מזהה ערכת הנושא (default: tech-guide-dark)
        preview: אם '1', מחזיר HTML לתצוגה מקדימה במקום להורדה

    POST Form data:
        vscode_json: תוכן JSON של ערכת VS Code (לייבוא ישיר)
        preview: אם '1', מחזיר HTML לתצוגה מקדימה
    """
    db = get_db()
    user_id = session['user_id']

    # שליפת הקובץ
    try:
        file, _kind = _get_user_any_file_by_id(db, user_id, file_id)
    except Exception as e:
        logger.exception("DB error fetching file for export", extra={"file_id": file_id, "user_id": user_id, "error": str(e)})
        abort(500)

    if not file:
        abort(404)

    # וידוא שזה קובץ Markdown
    language = (file.get('programming_language') or '').lower()
    file_name = file.get('file_name') or ''  # טיפול גם ב-None וגם בחסר

    if not _is_markdown_file(language, file_name):
        flash('ייצוא HTML מעוצב זמין רק לקבצי Markdown', 'warning')
        return redirect(url_for('view_file', file_id=file_id))

    theme = _styled_export_theme_from_request(db, user_id)

    # המרת Markdown ל-HTML
    raw_content = file.get('code') or file.get('content') or ''

    # בדיקה אם המשתמש רוצה TOC
    include_toc = request.args.get('toc') == '1' or request.form.get('toc') == '1'
    html_content, toc_html = markdown_to_html(raw_content, include_toc=include_toc)

    # רינדור HTML מלא
    title = styled_export_title(file.get('file_name'))
    rendered_html = render_styled_html(
        content_html=html_content,
        title=title,
        theme=theme,
        toc_html=toc_html,
    )

    # תצוגה מקדימה או הורדה
    # תומך גם ב-GET query param וגם ב-POST form field
    is_preview = (
        request.args.get('preview') == '1' or
        request.form.get('preview') == '1'
    )

    if is_preview:
        # לתצוגה מקדימה - מחזירים HTML ישיר
        return rendered_html

    # הורדה - מחזירים כקובץ להורדה
    response = make_response(rendered_html)
    response.headers['Content-Type'] = 'text/html; charset=utf-8'

    # 🔒 סניטציה של שם הקובץ — כלל אחד עם הייצוא בדפדפן (``styled_export_filename``)
    response.headers['Content-Disposition'] = f'attachment; filename="{styled_export_filename(title)}"'

    return response


def _styled_export_theme_from_request(db, user_id):
    """הערכה של ייצוא מעוצב לפי הבקשה — לייצוא בשרת (``export_styled_html``) ולשלד של הייצוא בדפדפן.

    ב-POST: ערכת VS Code חד-פעמית מ-``vscode_json`` שבטופס, ובלעדיה ``tech-guide-dark``. ב-GET: ``theme`` מה-query,
    כולל ערכות המשתמש מהמסד.
    """
    if request.method == 'POST':
        vscode_json = request.form.get('vscode_json')
        if vscode_json:
            return get_export_theme('vscode-import', vscode_json=vscode_json)
        return get_export_theme('tech-guide-dark')
    theme_id = request.args.get('theme', 'tech-guide-dark')
    user_data = db.users.find_one({"user_id": int(user_id)}, {"custom_themes": 1})
    user_themes = user_data.get("custom_themes", []) if user_data else []
    return get_export_theme(theme_id, user_themes=user_themes)


@app.route('/export/styled/<file_id>/skeleton', methods=['GET', 'POST'])
@login_required
@premium_or_admin_required
@traced("export.styled_skeleton")
def export_styled_skeleton(file_id):
    """השלד של הייצוא של המחוברים, כשהמסמך מרונדר בדפדפן: העמוד המעוצב של הערכה, עם הערת HTML במקום התוכן.

    הדפדפן (``export-modal.js``) מרנדר את הקובץ באותו מנוע כמו התצוגה החיה ומכניס אותו לשלד — כמו בעורך הציבורי,
    ומאותה סיבה: מנוע אחד לכל הייצוא. בשלד אין את תוכן הקובץ, רק שם הקובץ (בבאנר וב-``<title>``) והעיצוב של הערכה —
    ובכל זאת הוא תחת אותן הרשאות של הייצוא שבשרת: התחברות, פרימיום, וקובץ Markdown של המשתמש.

    הערכה כמו בייצוא שבשרת (``_styled_export_theme_from_request``), ו-``math`` הוא ``1`` (עם ה-CSS של KaTeX) או חסר.
    ``X-Export-Filename`` — שם הקובץ שיורד, מקודד ב-URL (``styled_export_filename``): כותרת HTTP היא latin-1, ושם
    הקובץ בעברית.
    """
    db = get_db()
    user_id = session['user_id']
    try:
        file, _kind = _get_user_any_file_by_id(db, user_id, file_id)
    except Exception as e:
        logger.exception("DB error fetching file for export skeleton", extra={"file_id": file_id, "user_id": user_id, "error": str(e)})
        abort(500)
    if not file:
        abort(404)
    if not _is_markdown_file((file.get('programming_language') or '').lower(), file.get('file_name') or ''):
        abort(400)
    math = request.values.get('math')
    if math not in (None, '1'):
        abort(404)

    title = styled_export_title(file.get('file_name'))
    html = render_styled_export_skeleton(
        _styled_export_theme_from_request(db, user_id),
        title,
        katex_css=markdown_editor_katex_css() if math == '1' else "",
        hljs_fallback_css=markdown_editor_hljs_fallback_css(),
    )
    response = make_response(html)
    response.headers['Content-Type'] = 'text/html; charset=utf-8'
    # השלד נושא את שם הקובץ ואת ערכות המשתמש — לא נשמר בשום מטמון
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Content-Security-Policy'] = _MARKDOWN_EDITOR_SKELETON_CSP
    response.headers['X-Export-Filename'] = url_quote(styled_export_filename(title))
    return response


@app.route('/api/export/themes')
@login_required
@premium_or_admin_required
def api_export_themes():
    """
    מחזיר רשימת ערכות נושא זמינות לייצוא.

    Returns:
        JSON עם:
        - presets: ערכות מוכנות מראש
        - user_themes: ערכות המשתמש
    """
    db = get_db()
    user_id = session['user_id']

    # Presets. ``mermaid_theme`` — ערכת ה-Mermaid של הקובץ: הדפדפן מרנדר את התרשימים לפני שהוא מבקש את השלד
    presets = [dict(p, mermaid_theme=export_mermaid_theme(p)) for p in list_export_presets()]

    # ערכות המשתמש
    user_data = db.users.find_one({"user_id": int(user_id)}, {"custom_themes": 1})
    user_themes: list[dict] = []

    if user_data and user_data.get("custom_themes"):
        for theme in user_data["custom_themes"]:
            if not isinstance(theme, dict):
                continue
            user_themes.append({
                "id": theme.get("id"),
                "name": theme.get("name", "My Theme"),
                "description": theme.get("description", ""),
                "category": "custom",
                # לערכת משתמש אין קטגוריה שמורה, ולכן ההכרעה לפי ``--bg-primary`` שלה
                "mermaid_theme": export_mermaid_theme(
                    {"variables": theme.get("variables") if isinstance(theme.get("variables"), dict) else {}}
                ),
            })

    return jsonify({
        "ok": True,
        "presets": presets,
        "user_themes": user_themes,
    })


@app.route('/api/export/parse-vscode', methods=['POST'])
@login_required
@premium_or_admin_required
def api_parse_vscode_theme():
    """
    מפרסר JSON של ערכת VS Code ומחזיר CSS Variables.

    Body (JSON):
        json_content: תוכן הקובץ JSON

    Returns:
        JSON עם name, variables, syntax_css
    """
    data = request.get_json()
    if not data or not data.get('json_content'):
        return jsonify({"ok": False, "error": "Missing json_content"}), 400

    json_content = data['json_content']

    # וולידציה
    is_valid, error_msg = validate_theme_json(json_content)
    if not is_valid:
        return jsonify({"ok": False, "error": error_msg}), 400

    # פרסור
    try:
        parsed = parse_vscode_theme(json_content)
        return jsonify({
            "ok": True,
            "name": parsed.get("name", "VS Code Theme"),
            "type": parsed.get("type", "dark"),
            "variables": parsed.get("variables", {}),
            "syntax_css": parsed.get("syntax_css", ""),
            "mermaid_theme": export_mermaid_theme({"category": parsed.get("type")}),
        })
    except Exception as e:
        logger.exception("Failed to parse VS Code theme")
        return jsonify({"ok": False, "error": "Failed to parse VS Code theme"}), 400


@app.route('/api/export/styled/<file_id>/share', methods=['POST'])
@login_required
@premium_or_admin_required
@traced("export.styled_share")
def api_create_styled_share(file_id):
    """
    יוצר קישור שיתוף ציבורי ל-HTML מעוצב.

    Body (JSON):
        theme: מזהה ערכת הנושא (default: tech-guide-dark)
        vscode_json: תוכן JSON של ערכת VS Code (אופציונלי)

    Returns:
        JSON עם share_url, token, expires_at
    """
    try:
        db = get_db()
        user_id = session['user_id']

        # בדיקת קובץ
        try:
            file, _kind = _get_user_any_file_by_id(db, user_id, file_id)
        except Exception as e:
            logger.exception("DB error fetching file for styled share", extra={"file_id": file_id, "user_id": user_id, "error": str(e)})
            return jsonify({'ok': False, 'error': 'שגיאה בשרת'}), 500

        if not file:
            return jsonify({'ok': False, 'error': 'קובץ לא נמצא'}), 404

        # וידוא שזה קובץ Markdown
        language = (file.get('programming_language') or '').lower()
        file_name = file.get('file_name') or ''

        if not _is_markdown_file(language, file_name):
            return jsonify({'ok': False, 'error': 'ייצוא HTML מעוצב זמין רק לקבצי Markdown'}), 400

        # פרסור הבקשה. גוף שאינו אובייקט, או שדה מסוג אחר מהמצופה, הם בקשה שגויה (400) — ולא 500, ולא ניחוש:
        # ``theme`` נבדק מול מילון (``theme_id in EXPORT_PRESETS``), ורשימה שם זורקת ``TypeError``; ו-``permanent`` חייב
        # להיות boolean, כי ``bool("false")`` הוא ``True`` — קישור זמני היה נשמר כקבוע, בלי תוקף.
        data = request.get_json(silent=True)
        if data is None:
            data = {}
        theme_id = data.get('theme', 'tech-guide-dark') if isinstance(data, dict) else None
        vscode_json = data.get('vscode_json') if isinstance(data, dict) else None
        is_permanent = data.get('permanent', False) if isinstance(data, dict) else None
        if (
            not isinstance(theme_id, str)
            or not isinstance(vscode_json, (str, type(None)))
            or not isinstance(is_permanent, bool)
        ):
            return jsonify({'ok': False, 'error': 'בקשה לא תקינה', 'code': 'invalid_request'}), 400

        # הטקסט של הגרסה ששותפה. קובץ גדול (``large_files``) שומר אותו ב-``content`` ולא ב-``code``,
        # כמו במסלול ההורדה של ``export_styled_html`` — בלי זה שיתוף של קובץ גדול שמר עמוד ריק.
        markdown_content = file.get('code') or file.get('content') or ''
        # הצורה השנייה (``styled_shares.py``): הטקסט ותמונה של הערכה, והדפדפן של מי שפותח מרנדר — באותו מנוע כמו
        # ההורדה מעמוד הקובץ. ``STYLED_EXPORT_BROWSER_RENDER`` כבוי מחזיר גם את השיתוף לצורה הראשונה, כמו קודם.
        browser_share = STYLED_EXPORT_BROWSER_RENDER
        if browser_share and len(markdown_content.encode('utf-8')) > STYLED_SHARE_MAX_MARKDOWN_BYTES:
            return jsonify({
                'ok': False,
                'error': 'הקובץ גדול מכדי לשתף אותו כקישור מעוצב. אפשר להוריד אותו כ-HTML מעוצב ולשלוח את הקובץ.',
                'code': 'file_too_large_to_share',
            }), 413
        try:
            if vscode_json:
                theme = get_export_theme('vscode-import', vscode_json=vscode_json)
            else:
                # שליפת ערכות המשתמש כדי לתמוך גם בערכות אישיות
                user_data = db.users.find_one({"user_id": int(user_id)}, {"custom_themes": 1})
                user_themes = (user_data.get("custom_themes") or []) if user_data else []
                theme = get_export_theme(theme_id, user_themes=user_themes)

            if browser_share:
                # הטקסט והערכה כמו ש-``get_export_theme`` החזיר אותה, כולה — אותה פונקציה של הקישור מהעורך הציבורי
                share_content = markdown_share_fields(markdown_content, theme)
            else:
                html_content, toc_html = markdown_to_html(markdown_content, include_toc=False)
                share_content = {
                    'styled_html': render_styled_html(
                        content_html=html_content,
                        title=styled_export_title(file_name),
                        theme=theme,
                        toc_html=toc_html,
                    ),
                }
        except Exception as e:
            logger.exception("Failed to build styled share", extra={"file_id": file_id, "theme_id": theme_id})
            return jsonify({'ok': False, 'error': 'שגיאה ביצירת HTML מעוצב'}), 500

        # יצירת token ושמירה ב-DB
        token = new_styled_share_secret()
        now = datetime.now(timezone.utc)
        expires_at = None if is_permanent else now + timedelta(days=PUBLIC_SHARE_TTL_DAYS)

        db[STYLED_SHARES_COLLECTION].insert_one({
            'token': token,
            'source_file_id': ObjectId(file_id),
            'user_id': int(user_id),
            'file_name': file_name,
            'theme_id': theme_id,
            **share_content,
            'created_at': now,
            'expires_at': expires_at,
            'is_permanent': is_permanent,
            'view_count': 0,
        })

        share_url = f"{_webapp_base_url()}/shared/styled/{token}"

        return jsonify({
            'ok': True,
            'share_url': share_url,
            'token': token,
            'expires_at': expires_at.isoformat() if expires_at else None,
            'is_permanent': is_permanent,
        })
    except Exception as e:
        logger.exception("Failed to create styled share", extra={"file_id": file_id})
        return jsonify({'ok': False, 'error': 'שגיאה לא צפויה'}), 500


#: כמה קישורים מעוצבים מוצגים לקובץ בחלון הייצוא, מהחדש לישן.
STYLED_SHARES_LIST_LIMIT = 50


@app.route('/api/export/styled/<file_id>/shares')
@login_required
@traced("export.styled_share_list")
def api_list_styled_shares(file_id):
    """הקישורים המעוצבים שהמשתמש יצר לקובץ — לרשימה בחלון הייצוא, שממנה אפשר להעתיק קישור או לבטל אותו.

    **לפי הישות, ולא לפי הגרסה:** הקישורים של המשתמש לאותו שם קובץ, גם אלה שנוצרו מגרסה אחרת שלו — ``file_id`` רק
    מאתר את הקובץ ואת השם שלו. עד ``STYLED_SHARES_LIST_LIMIT`` החדשים; קישור שפג ועוד לא נמחק (ה-TTL רץ פעם בדקה) נספר
    במגבלה ואינו מוצג. בלי ``premium_or_admin_required``:
    מי שכבר אינו פרימיום עדיין רואה ומבטל קישורים שיצר.
    """
    db = get_db()
    user_id = session['user_id']
    try:
        file, _kind = _get_user_any_file_by_id(db, user_id, file_id)
    except Exception:
        logger.exception("DB error fetching file for styled share list", extra={"file_id": file_id})
        return jsonify({'ok': False, 'error': 'שגיאה בשרת'}), 500
    if not file:
        return jsonify({'ok': False, 'error': 'קובץ לא נמצא'}), 404

    try:
        docs = list(
            db[STYLED_SHARES_COLLECTION]
            .find(
                {'user_id': int(user_id), 'file_name': file.get('file_name') or ''},
                # בלי הטקסט, ה-HTML והערכה: הרשימה צריכה רק את מה שמוצג בה
                {'_id': 0, 'token': 1, 'created_at': 1, 'expires_at': 1, 'is_permanent': 1, 'view_count': 1},
            )
            .sort('created_at', -1)
            .limit(STYLED_SHARES_LIST_LIMIT)
        )
    except Exception:
        logger.exception("DB error listing styled shares", extra={"file_id": file_id})
        return jsonify({'ok': False, 'error': 'שגיאה בשרת'}), 500

    now = datetime.now(timezone.utc)
    base_url = _webapp_base_url()
    shares = []
    for doc in docs:
        token = doc.get('token')
        if not isinstance(token, str):
            continue
        created_at = doc.get('created_at')
        expires_at = doc.get('expires_at')
        is_permanent = bool(doc.get('is_permanent'))
        expires_label = None
        if not is_permanent:
            # הלקוח של המסד הוא ``tz_aware``; ערך שאינו תאריך מודע אינו קישור בתוקף (כמו בעמוד הקישור עצמו)
            if not isinstance(expires_at, datetime) or expires_at.tzinfo is None or expires_at <= now:
                continue
            days_left = max(1, math.ceil((expires_at - now).total_seconds() / 86400))
            expires_label = f"עוד {_hebrew_day_count(days_left)}"
        shares.append({
            'token': token,
            'share_url': f"{base_url}/shared/styled/{token}",
            'created_at': created_at.isoformat() if isinstance(created_at, datetime) else None,
            'is_permanent': is_permanent,
            'expires_label': expires_label,
            'view_count': doc.get('view_count') if isinstance(doc.get('view_count'), int) else 0,
        })
    return jsonify({'ok': True, 'shares': shares})


@app.route('/api/export/styled/shares/<token>/revoke', methods=['POST'])
@login_required
@traced("export.styled_share_revoke")
def api_revoke_styled_share(token):
    """מבטל קישור מעוצב: מוחק את המסמך, ומי שיפתח את הקישור יקבל 404 (העמוד מוגש עם ``no-cache``, ולכן גם עותק שמור).

    רק בעל הקישור — המחיקה מסננת גם לפי ``user_id``, וקישור של משתמש אחר נענה כמו קישור שאינו קיים. ``POST`` ולא
    ``GET``: פעולה בלתי הפיכה, שאסור שתרוץ מטעינה מוקדמת של קישור או מסורק תצוגה מקדימה.
    """
    # ``Content-Type`` של JSON הוא חובה, כמו ב-``_docs_index_json_body``: טופס מאתר אחר לא יכול לשלוח אותו, ובקשת JSON
    # מאתר אחר נעצרת ב-preflight (אין CORS). בלי זה, עמוד זר שמכיר את הקישור (הוא ציבורי) היה מבטל אותו בטופס שנשלח
    # מעצמו בזמן שבעליו מחובר — ה-cookie של ה-session נשלח בלי ``SameSite``.
    if not request.is_json:
        return jsonify({'ok': False, 'error': 'json_required'}), 415
    db = get_db()
    user_id = session['user_id']
    try:
        result = db[STYLED_SHARES_COLLECTION].delete_one({'token': token, 'user_id': int(user_id)})
    except Exception:
        logger.exception("DB error revoking styled share")
        return jsonify({'ok': False, 'error': 'שגיאה בשרת'}), 500
    # ``delete_one`` אינו זורק כשלא נמצא מסמך — ``deleted_count`` הוא שאומר אם משהו בוטל
    if result.deleted_count != 1:
        return jsonify({'ok': False, 'error': 'הקישור לא נמצא', 'code': 'not_found'}), 404
    return jsonify({'ok': True})


@app.route('/api/share/<file_id>', methods=['POST'])
@login_required
@traced("share.create_single")
def create_public_share(file_id):
    """יוצר קישור ציבורי לשיתוף הקובץ ומחזיר את ה-URL."""
    try:
        db = get_db()
        user_id = session['user_id']

        try:
            file = db.code_snippets.find_one({
                '_id': ObjectId(file_id),
                'user_id': user_id
            })
        except Exception:
            return jsonify({'ok': False, 'error': 'קובץ לא נמצא'}), 404

        if not file:
            return jsonify({'ok': False, 'error': 'קובץ לא נמצא'}), 404

        payload = {}
        try:
            payload = request.get_json(silent=True) or {}
        except Exception:
            payload = {}

        share_type = ''
        try:
            share_type = str(payload.get('type') or payload.get('mode') or payload.get('variant') or request.args.get('type') or request.args.get('variant') or request.args.get('mode') or '').strip().lower()
        except Exception:
            share_type = ''

        # אין יותר "מצב" שיתוף: עד התיקון הזה נשמר כאן ``mode`` (``download`` או
        # ``preview``), וקבע רק אם ``/share/<id>/download`` מגיש קובץ. מאז שכל
        # שיתוף שומר את התוכן המלא ההורדה פתוחה לכולם, ושדה שנשמר בלי שאיש קורא
        # אותו היה מתאר הרשאה שאינה קיימת. שיתופים ישנים עדיין נושאים אותו.
        permanent_flag = False
        if share_type in {'permanent', 'forever'}:
            permanent_flag = True
        elif isinstance(payload.get('permanent'), bool):
            permanent_flag = payload.get('permanent')
        elif isinstance(payload.get('permanent'), str):
            try:
                permanent_flag = payload.get('permanent').strip().lower() in {'1', 'true', 'yes'}
            except Exception:
                permanent_flag = False
        elif request.args.get('permanent') is not None:
            try:
                permanent_flag = str(request.args.get('permanent')).strip().lower() in {'1', 'true', 'yes'}
            except Exception:
                permanent_flag = False

        share_id = secrets.token_urlsafe(12)
        now = datetime.now(timezone.utc)
        expires_at = None if permanent_flag else now + timedelta(days=PUBLIC_SHARE_TTL_DAYS)

        doc: Dict[str, Any] = {
            'share_id': share_id,
            'created_at': now,
            'views': 0,
            'is_permanent': permanent_flag,
            'source_file_id': ObjectId(file_id),
            'source_user_id': int(user_id),
        }
        # **השיתוף הוא צילום של הגרסה הזו בדיוק, עם התוכן המלא.** ה-``_id``
        # שהגיע מהממשק הוא מסמך גרסה, והוא נבחר במכוון: ``/md/<id>`` של
        # גרסה ישנה משתף את מה שהמשתמש רואה, ועריכה או מחיקה של הקובץ אחר
        # כך אינן משנות את הקישור. כך גם השיתוף שנוצר בבוט
        # (``integrations.CodeSharingService._create_internal_share``), ולכן
        # העמוד הציבורי קורא את שני הסוגים באותו מסלול.
        #
        # ``file`` כבר נשלף מלא בתחילת הפונקציה — שאילתה נוספת לא הייתה
        # חוסכת דבר. עד התיקון הזה נשמרו כאן רק 2000 התווים הראשונים, והקישור
        # הציבורי הציג קובץ קטוע (#2235).
        code = file.get('code') or ''
        if not isinstance(code, str):
            code = str(code or '')
        # מטא-דאטה שאינו מספר נשמר כ-0, כלומר "לא ידוע": ``public_share``
        # מחשב אז את הגודל ואת מספר השורות מהתוכן עצמו, שנשמר כאן במלואו.
        try:
            size_bytes = int(file.get('file_size') or len(code.encode('utf-8', errors='ignore')))
        except Exception:
            size_bytes = 0
        try:
            lines_count = int(file.get('lines_count') or (len(code.split('\n')) if code else 0))
        except Exception:
            lines_count = 0
        doc.update({
            'file_name': file.get('file_name') or 'snippet.txt',
            'code': code,
            'language': (file.get('programming_language') or 'text'),
            'description': file.get('description') or '',
            'file_size': size_bytes,
            'lines_count': lines_count,
        })
        if not permanent_flag and expires_at is not None:
            doc['expires_at'] = expires_at

        coll = db.internal_shares
        # ניסיון ליצור אינדקסים רלוונטיים (בטוח לקרוא מספר פעמים)
        try:
            from pymongo import ASCENDING, DESCENDING
            coll.create_index([('share_id', ASCENDING)], name='share_id_unique', unique=True)
            coll.create_index([('created_at', DESCENDING)], name='created_at_desc')
            coll.create_index([('expires_at', ASCENDING)], name='expires_ttl', expireAfterSeconds=0)
        except Exception:
            pass

        try:
            coll.insert_one(doc)
        except Exception:
            return jsonify({'ok': False, 'error': 'שגיאה בשמירה'}), 500

        share_url = f"{_webapp_base_url()}/share/{share_id}"

        response_payload = {
            'ok': True,
            'url': share_url,
            'share_id': share_id,
            'is_permanent': permanent_flag,
        }
        if expires_at is not None:
            response_payload['expires_at'] = expires_at.isoformat()

        return jsonify(response_payload)
    except Exception:
        return jsonify({'ok': False, 'error': 'שגיאה לא צפויה'}), 500


@app.route('/api/shared/save', methods=['POST'])
@login_required
def api_save_shared_file():
    try:
        payload = request.get_json(silent=True) or {}
        share_id = str(payload.get('share_id') or '').strip()
        if not share_id:
            return jsonify({'ok': False, 'error': 'share_id נדרש'}), 400

        share_doc = get_internal_share(share_id)
        if not share_doc:
            return jsonify({'ok': False, 'error': 'השיתוף לא נמצא'}), 404

        raw_code = share_doc.get('code', '')
        if not raw_code:
            return jsonify({'ok': False, 'error': 'השיתוף אינו כולל תוכן מלא'}), 400
        code = raw_code if isinstance(raw_code, str) else str(raw_code or '')

        requested_name = str(payload.get('file_name') or share_doc.get('file_name') or '').strip()
        if not requested_name:
            requested_name = 'מדריך WebApp'
        safe_name = requested_name
        name_path = Path(safe_name)
        if not name_path.suffix:
            safe_name = f"{safe_name}.md"
        elif name_path.suffix.lower() not in _MARKDOWN_FILE_SUFFIXES:
            safe_name = f"{name_path.stem}.md"

        language = (share_doc.get('language') or 'markdown').lower()
        if not language or language == 'text':
            language = 'markdown'

        user_id = session['user_id']
        db = get_db()
        now_utc = datetime.now(timezone.utc)

        try:
            prev = db.code_snippets.find_one(
                {
                    'user_id': user_id,
                    'file_name': safe_name,
'is_active': True
                },
                sort=[('version', -1)],
            )
        except Exception:
            prev = None

        version = int((prev or {}).get('version', 0) or 0) + 1
        description = share_doc.get('description') or (prev or {}).get('description') or ''
        try:
            tags = list((prev or {}).get('tags') or [])
        except Exception:
            tags = []

        snippet_doc = {
            'user_id': user_id,
            'file_name': safe_name,
            'code': code,
            'programming_language': language,
            'description': description,
            'tags': tags,
            'version': version,
            'created_at': inherited_created_at(now_utc, prev),
            'updated_at': now_utc,
            VERSION_CREATED_AT_FIELD: now_utc,
            'is_active': True,
            **favorite_fields_for_new_version(db.code_snippets, user_id, safe_name),
        }
        _attach_file_size_and_lines(snippet_doc, code)
        _attach_description_stamp(snippet_doc, prev)

        try:
            res = db.code_snippets.insert_one(snippet_doc)
        except Exception as exc:
            logger.exception("Failed to save shared guide", extra={'share_id': share_id, 'user_id': user_id, 'error': str(exc)})
            return jsonify({'ok': False, 'error': 'שמירת המדריך נכשלה'}), 500

        _clear_superseded_chunks(snippet_doc, getattr(res, 'inserted_id', None))

        inserted_id = str(getattr(res, 'inserted_id', '') or '')

        try:
            cache.invalidate_user_cache(user_id)
            cache.invalidate_file_related(file_id=safe_name, user_id=user_id)
        except Exception:
            pass

        _log_webapp_user_activity()

        return jsonify({'ok': True, 'file_id': inserted_id, 'file_name': safe_name, 'version': version})
    except Exception:
        return jsonify({'ok': False, 'error': 'שגיאה לא צפויה'}), 500


_UPLOAD_CLEAR_DRAFT_SESSION_KEY = 'upload_should_clear_draft'
_EDIT_CLEAR_DRAFT_SESSION_KEY = 'edit_should_clear_draft_for_file_id'
_PWA_SHARE_PAYLOAD_SESSION_KEY = 'pwa_share_payload_token'
_PWA_SHARE_PAYLOAD_TTL_SECONDS = 15 * 60
_PWA_SHARE_PAYLOAD_TEXT_LIMIT = 200_000
_PWA_SHARE_PAYLOAD_TITLE_LIMIT = 300
_PWA_SHARE_PAYLOAD_URL_LIMIT = 2000
_PWA_SHARE_PAYLOAD_CACHE_PREFIX = 'webapp:pwa_share'
_PWA_SHARE_PAYLOAD_DB_COLLECTION = 'pwa_share_payloads'

_pwa_share_payload_lock = threading.Lock()
_pwa_share_payload_store: Dict[str, Dict[str, Any]] = {}
_pwa_share_payload_index_lock = threading.Lock()
_pwa_share_payload_index_ready = False


def _limit_share_value(value: Any, max_len: int, *, strip: bool = True) -> Tuple[str, bool]:
    try:
        raw = '' if value is None else str(value)
    except Exception:
        raw = ''
    if strip:
        raw = raw.strip()
    if max_len and len(raw) > max_len:
        return raw[:max_len], True
    return raw, False


def _cleanup_pwa_share_payload_store(now_ts: Optional[float] = None) -> None:
    now = float(now_ts if now_ts is not None else time.time())
    with _pwa_share_payload_lock:
        expired = [key for key, item in _pwa_share_payload_store.items() if float(item.get('expires_at') or 0) <= now]
        for key in expired:
            _pwa_share_payload_store.pop(key, None)


def _ensure_pwa_share_payload_indexes(db) -> None:
    global _pwa_share_payload_index_ready
    if _pwa_share_payload_index_ready:
        return
    with _pwa_share_payload_index_lock:
        if _pwa_share_payload_index_ready:
            return
        try:
            coll = db[_PWA_SHARE_PAYLOAD_DB_COLLECTION]
            coll.create_index([('token', ASCENDING)], name='token_unique', unique=True)
            coll.create_index([('expires_at', ASCENDING)], name='expires_ttl', expireAfterSeconds=0)
        except Exception:
            return
        _pwa_share_payload_index_ready = True


def _store_pwa_share_payload_db(token: str, payload: Dict[str, Any]) -> bool:
    try:
        db = get_db()
    except Exception:
        return False
    try:
        _ensure_pwa_share_payload_indexes(db)
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=_PWA_SHARE_PAYLOAD_TTL_SECONDS)
        db[_PWA_SHARE_PAYLOAD_DB_COLLECTION].insert_one({
            'token': token,
            'payload': payload,
            'created_at': now,
            'expires_at': expires_at,
        })
        return True
    except Exception:
        return False


def _pop_pwa_share_payload_db(token: str) -> Optional[Dict[str, Any]]:
    try:
        db = get_db()
    except Exception:
        return None
    try:
        coll = db[_PWA_SHARE_PAYLOAD_DB_COLLECTION]
        doc = coll.find_one_and_delete({'token': token})
    except Exception:
        return None
    if not doc:
        return None
    expires_at = doc.get('expires_at')
    if isinstance(expires_at, datetime):
        try:
            exp = expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp <= datetime.now(timezone.utc):
                return None
        except Exception:
            return None
    payload = doc.get('payload')
    return payload if isinstance(payload, dict) else None


def _store_pwa_share_payload(payload: Dict[str, Any]) -> str:
    last_token = ''
    for _ in range(3):
        token = secrets.token_urlsafe(12)
        last_token = token
        cache_key = f"{_PWA_SHARE_PAYLOAD_CACHE_PREFIX}:{token}"
        stored = False
        if getattr(cache, 'is_enabled', False):
            try:
                stored = bool(cache.set(cache_key, payload, _PWA_SHARE_PAYLOAD_TTL_SECONDS))
            except Exception:
                stored = False
        if not stored:
            stored = _store_pwa_share_payload_db(token, payload)
        if stored:
            return token
    token = last_token or secrets.token_urlsafe(12)
    now = time.time()
    with _pwa_share_payload_lock:
        _pwa_share_payload_store[token] = {
            'payload': payload,
            'expires_at': now + _PWA_SHARE_PAYLOAD_TTL_SECONDS,
        }
    _cleanup_pwa_share_payload_store(now)
    return token


def _pop_pwa_share_payload(token: str) -> Optional[Dict[str, Any]]:
    safe_token = (token or '').strip()
    if not safe_token:
        return None
    cache_key = f"{_PWA_SHARE_PAYLOAD_CACHE_PREFIX}:{safe_token}"
    if getattr(cache, 'is_enabled', False):
        try:
            payload = cache.get(cache_key)
        except Exception:
            payload = None
        if isinstance(payload, dict) and payload:
            try:
                cache.delete(cache_key)
            except Exception:
                pass
            return payload
    payload = _pop_pwa_share_payload_db(safe_token)
    if payload:
        return payload
    now = time.time()
    with _pwa_share_payload_lock:
        item = _pwa_share_payload_store.pop(safe_token, None)
    if not item:
        return None
    if float(item.get('expires_at') or 0) <= now:
        return None
    payload = item.get('payload')
    return payload if isinstance(payload, dict) else None


def _suggest_share_filename(title: str, url: str) -> str:
    candidates: List[str] = []
    if isinstance(title, str) and title.strip():
        candidates.append(title.strip())
    if isinstance(url, str) and url.strip():
        try:
            parsed = urlparse(url.strip())
            if parsed.path:
                last_segment = parsed.path.rsplit('/', 1)[-1]
                if last_segment:
                    candidates.append(last_segment)
        except Exception:
            pass
    max_len = 120
    for candidate in candidates:
        safe_name = secure_filename(candidate)
        safe_name = safe_name.strip("._-")
        if not safe_name:
            continue
        base, ext = os.path.splitext(safe_name)
        if not ext:
            ext = ".txt"
            base = base or safe_name
        if not base:
            continue
        max_base_len = max_len - len(ext)
        if max_base_len < 1:
            return (base + ext)[:max_len]
        if len(base) > max_base_len:
            base = base[:max_base_len]
        final_name = f"{base}{ext}"
        return final_name
    return "shared-snippet.txt"


def _build_share_prefill(payload: Dict[str, Any]) -> Dict[str, Any]:
    try:
        title = str(payload.get('title') or '').strip()
    except Exception:
        title = ''
    try:
        text = str(payload.get('text') or '')
    except Exception:
        text = ''
    try:
        url = str(payload.get('url') or '').strip()
    except Exception:
        url = ''
    file_name_value = _suggest_share_filename(title, url) if (title or url or text) else ''
    language_value = ''
    if file_name_value:
        try:
            language_value = detect_language_from_filename(file_name_value) or ''
        except Exception:
            language_value = ''
    code_value = text or url or title or ''
    return {
        'file_name': file_name_value,
        'description': title,
        'code': code_value,
        'source_url': url,
        'language': language_value,
        'truncated': bool(payload.get('truncated')),
    }


def _save_markdown_images(db, user_id, snippet_id, images_payload):
    if not images_payload:
        return
    docs = []
    now = datetime.now(timezone.utc)
    for idx, payload in enumerate(images_payload):
        data = payload.get('data')
        if not data:
            continue
        docs.append({
            'user_id': user_id,
            'snippet_id': snippet_id,
            'file_name': payload.get('filename'),
            'content_type': payload.get('content_type') or 'application/octet-stream',
            'size': payload.get('size') or len(data),
            'order': idx,
            'created_at': now,
            'data': Binary(data),
        })
    if not docs:
        return
    try:
        db.markdown_images.insert_many(docs)
    except Exception as exc:
        logger.exception("Failed to save markdown images", extra={
            'snippet_id': str(snippet_id),
            'user_id': user_id,
            'error': str(exc),
        })


@app.route('/share', methods=['POST'])
def pwa_share_target():
    """יעד Share Target של ה-PWA — קולט title/text/url ומפנה למסך שמירה."""
    try:
        payload_src = request.form or {}
    except Exception:
        payload_src = {}
    if not payload_src:
        try:
            payload_src = request.get_json(silent=True) or {}
        except Exception:
            payload_src = {}
    title, title_truncated = _limit_share_value(payload_src.get('title'), _PWA_SHARE_PAYLOAD_TITLE_LIMIT, strip=True)
    text, text_truncated = _limit_share_value(payload_src.get('text'), _PWA_SHARE_PAYLOAD_TEXT_LIMIT, strip=False)
    url, url_truncated = _limit_share_value(payload_src.get('url'), _PWA_SHARE_PAYLOAD_URL_LIMIT, strip=True)
    # הטקסט לא מנורמל כאן: הוא רק ממלא את ה-textarea בעמוד ההעלאה, ו-/upload
    # מפענח את ה-CRLF של השליחה כשהמשתמש שומר.
    if not (title or text or url):
        flash('לא התקבל תוכן לשיתוף', 'error')
        return redirect(url_for('upload_file_web'), code=303)
    payload = {'title': title, 'text': text, 'url': url}
    if title_truncated or text_truncated or url_truncated:
        payload['truncated'] = True
    token = _store_pwa_share_payload(payload)
    session[_PWA_SHARE_PAYLOAD_SESSION_KEY] = token
    return redirect(url_for('upload_file_web', share_token=token), code=303)


@app.route('/upload/from-repo')
@admin_required
def upload_from_repo():
    """פתיחת עמוד העלאה עם תוכן קובץ מהריפו - לעריכה מהירה או העתקת קטעים.

    **אדמין בלבד, כמו דפדפן הקוד שמקשר לכאן.** הראוט קורא מאותן מראות, וכל קובץ בהן נגיש
    לפי שם ריפו ונתיב. עד אוקטובר 2026 הוא היה מוגן ב-``login_required`` בלבד, ומשתמש מחובר
    שאינו אדמין קיבל כאן קבצים שדפדפן הקוד חוסם בפניו.
    """
    from services.git_mirror_service import get_mirror_service

    file_path = request.args.get('path', '').strip()
    if not file_path:
        return redirect(url_for('upload_file_web'))

    # שליפת שם הריפו מ-query param (נשלח מדפדפן הריפו), ברירת מחדל CodeBot
    import re as _re
    repo_name = request.args.get('repo', '').strip()
    if not repo_name or not _re.match(r'^[a-zA-Z0-9][a-zA-Z0-9_-]{0,99}$', repo_name):
        repo_name = 'CodeBot'

    # קריאת הקובץ מהריפו הנכון
    git_service = get_mirror_service()
    content = git_service.get_file_content(repo_name, file_path)

    if content is None:
        flash('הקובץ לא נמצא בריפו', 'error')
        return redirect(url_for('upload_file_web'))

    # זיהוי שפה לפי סיומת
    ext = file_path.split('.')[-1].lower() if '.' in file_path else 'text'
    lang_map = {
        'py': 'python', 'js': 'javascript', 'ts': 'typescript',
        'html': 'html', 'css': 'css', 'json': 'json',
        'md': 'markdown', 'yml': 'yaml', 'yaml': 'yaml',
        'sh': 'shell', 'sql': 'sql'
    }
    language = lang_map.get(ext, 'text')

    # שם הקובץ מהנתיב
    file_name = file_path.split('/')[-1]

    # בניית URL למקור על-פי מטא-דאטה של הריפו (לא hard-coded)
    db = get_db()
    repo_meta = db.repo_metadata.find_one({"repo_name": repo_name}) if db is not None else None
    repo_url = (repo_meta or {}).get("repo_url", "") if repo_meta else ""
    default_branch = (repo_meta or {}).get("default_branch", "main") if repo_meta else "main"
    if repo_url:
        # הסרת .git מהסוף אם קיים
        source_url = repo_url.rstrip('/').removesuffix('.git')
        source_url = f'{source_url}/blob/{default_branch}/{url_quote(file_path, safe="/")}'
    else:
        source_url = ''

    # שליפת שפות קיימות
    user_id = session['user_id']
    try:
        raw_languages = db.code_snippets.distinct('programming_language', {'user_id': user_id}) if db is not None else []
    except Exception:
        raw_languages = []
    languages = _build_language_choices(raw_languages)

    return render_template(
        'upload.html',
        bot_username=BOT_USERNAME_CLEAN,
        user=session['user_data'],
        languages=languages,
        error=None,
        success=None,
        file_name_value=file_name,
        language_value=language,
        description_value=f'מקור: {file_path}',
        tags_value='',
        code_value=content,
        source_url_value=source_url,
        clear_local_draft=True,
        from_repo=True,  # flag להראות שזה מגיע מהריפו
    )


@app.route('/upload', methods=['GET', 'POST'])
@login_required
@traced("files.upload_web")
def upload_file_web():
    """העלאת קובץ חדש דרך הווב-אפליקציה."""
    db = get_db()
    user_id = session['user_id']
    error = None
    success = None
    should_clear_local_draft = bool(session.pop(_UPLOAD_CLEAR_DRAFT_SESSION_KEY, False))
    # החזקת ערכי טופס לשחזור במקרה של שגיאה ולרינדור ראשוני
    file_name_value = ''
    language_value = 'text'
    description_value = ''
    tags_value = ''
    code_value = ''
    source_url_value = ''
    if request.method == 'GET':
        share_token = (request.args.get('share_token') or '').strip()
        if share_token:
            session.pop(_PWA_SHARE_PAYLOAD_SESSION_KEY, None)
        else:
            share_token = str(session.pop(_PWA_SHARE_PAYLOAD_SESSION_KEY, '') or '')
        share_payload = _pop_pwa_share_payload(share_token) if share_token else None
        if share_payload:
            prefill = _build_share_prefill(share_payload)
            file_name_value = prefill.get('file_name') or file_name_value
            description_value = prefill.get('description') or description_value
            code_value = prefill.get('code') or code_value
            source_url_value = prefill.get('source_url') or source_url_value
            if prefill.get('language'):
                language_value = prefill.get('language') or language_value
            if prefill.get('truncated'):
                flash('התוכן לשיתוף קוצץ כדי להתאים למגבלת שיתוף', 'warning')
    if request.method == 'POST':
        try:
            file_name = (request.form.get('file_name') or '').strip()
            code = decode_form_newlines(request.form.get('code') or '')
            language = (request.form.get('language') or '').strip() or 'text'
            description = decode_form_newlines(request.form.get('description') or '').strip()
            raw_tags = (request.form.get('tags') or '').strip()
            tags = split_tags_text(raw_tags) if raw_tags else []
            raw_source_url = request.form.get('source_url') or ''
            source_url_value = raw_source_url.strip()
            source_url_state = (request.form.get('source_url_touched') or '').strip().lower()
            source_url_was_edited = source_url_state == 'edited'
            clean_source_url = None
            source_url_removed = False
            markdown_image_payloads: List[Dict[str, Any]] = []
            if source_url_value:
                clean_source_url, source_url_err = _normalize_source_url_value(source_url_value)
                if source_url_err:
                    error = source_url_err
                elif clean_source_url:
                    source_url_value = clean_source_url
            elif source_url_was_edited:
                source_url_removed = True

            # שמור את הערכים שהוזנו לצורך שחזור בטופס
            file_name_value = file_name
            language_value = language or 'text'
            description_value = description
            tags_value = raw_tags
            code_value = code

            # אם הועלה קובץ — נקרא ממנו ונשתמש בשמו אם אין שם קובץ בשדה
            try:
                uploaded = request.files.get('code_file')
            except Exception:
                uploaded = None
            had_upload_too_large = False
            if uploaded and hasattr(uploaded, 'filename') and uploaded.filename:
                # הגבלת גודל בסיסית (עד ~2MB)
                data = uploaded.read()
                max_bytes = 2 * 1024 * 1024
                if data and len(data) > max_bytes:
                    # שמור תצוגה מקוצרת כדי לא לאבד לגמרי את התוכן, אבל הצג שגיאה
                    had_upload_too_large = True
                    error = 'קובץ גדול מדי (עד 2MB)'
                    preview = data[: min(len(data), 256 * 1024)]  # תצוגה עד 256KB
                    try:
                        code_preview = preview.decode('utf-8', errors='replace')
                    except Exception:
                        try:
                            code_preview = preview.decode('latin-1', errors='replace')
                        except Exception:
                            code_preview = ''
                    code_value = code_preview
                    if not file_name:
                        file_name = uploaded.filename or ''
                else:
                    try:
                        code = data.decode('utf-8')
                    except Exception:
                        try:
                            code = data.decode('latin-1')
                        except Exception:
                            code = ''
                    if not file_name:
                        file_name = uploaded.filename or ''

            # התוכן נשמר כמו שהגיע, אחרי פענוח בלבד. מהטופס — ה-CRLF של השליחה
            # (``decode_form_newlines``). מקובץ שהועלה — הבתים לטקסט, למעלה: UTF-8,
            # ואם הם אינם UTF-8 תקין אז latin-1. BOM ו-CRLF שהיו בקובץ נשמרים. קובץ
            # בקידוד אחר, למשל עברית ב-Windows-1255, נשמר לכן כג'יבריש.
            if not had_upload_too_large:
                code_value = code  # ערך השחזור בטופס: תוכן הקובץ שהועלה, אלא אם היה גדול מדי

            if not file_name and not error:
                error = 'יש להזין שם קובץ'
            # ``strip`` רק לשאלה אם יש תוכן. התוכן עצמו נשמר כמו שהוא.
            if not code.strip() and not error:
                error = 'יש להזין תוכן קוד'
            if not error:
                # זיהוי שפה בסיסי אם לא סופק
                if not language or language == 'text':
                    try:
                        from utils import detect_language_from_filename as _dl
                        language = _dl(file_name) or 'text'
                    except Exception:
                        language = 'text'

                # אם עדיין לא זוהתה שפה (או הוגדרה כ-text) ננסה לנחש לפי התוכן
                if language == 'text' and code:
                    try:
                        lex = None
                        try:
                            lex = guess_lexer(code)
                        except Exception:
                            lex = None
                        if lex is not None:
                            lex_name = (getattr(lex, 'name', '') or '').lower()
                            aliases = [a.lower() for a in getattr(lex, 'aliases', []) or []]
                            cand = lex_name or (aliases[0] if aliases else '')
                            # מיפוי שמות/כינויים של Pygments לשפה פנימית
                            def _normalize_lang(name: str) -> str:
                                n = name.lower()
                                if 'python' in n or n in {'py'}:
                                    return 'python'
                                if n in {'javascript', 'js', 'node', 'nodejs'} or 'javascript' in n:
                                    return 'javascript'
                                if n in {'typescript', 'ts'}:
                                    return 'typescript'
                                if n in {'c++', 'cpp', 'cxx'}:
                                    return 'cpp'
                                if n == 'c':
                                    return 'c'
                                if n in {'c#', 'csharp'}:
                                    return 'csharp'
                                if n in {'go', 'golang'}:
                                    return 'go'
                                if n in {'rust', 'rs'}:
                                    return 'rust'
                                if 'java' in n:
                                    return 'java'
                                if 'kotlin' in n:
                                    return 'kotlin'
                                if n in {'ruby', 'rb'}:
                                    return 'ruby'
                                if n in {'php'}:
                                    return 'php'
                                if n in {'swift'}:
                                    return 'swift'
                                if n in {'html', 'htm'}:
                                    return 'html'
                                if n in {'css', 'scss', 'sass', 'less'}:
                                    # נעדיף css כשלא ברור
                                    return 'css'
                                if n in {'bash', 'sh', 'shell', 'zsh'}:
                                    return 'bash'
                                if n in {'sql'}:
                                    return 'sql'
                                if n in {'yaml', 'yml'}:
                                    return 'yaml'
                                if n in {'json'}:
                                    return 'json'
                                if n in {'xml'}:
                                    return 'xml'
                                if 'markdown' in n or n in {'md'}:
                                    return 'markdown'
                                return 'text'
                            guessed = _normalize_lang(cand)
                            if guessed != 'text':
                                language = guessed
                    except Exception:
                        pass

                # חיזוק מיפוי: אם הסיומת .md והשפה עדיין לא זוהתה כ-markdown – תיוג כ-markdown
                try:
                    if isinstance(file_name, str) and file_name.lower().endswith('.md') and (not language or language.lower() == 'text'):
                        language = 'markdown'
                except Exception:
                    pass

                # עדכון שם קובץ כך שיתאם את השפה (סיומת מתאימה)
                try:
                    lang_to_ext = {
                        'python': 'py',
                        'javascript': 'js',
                        'typescript': 'ts',
                        'java': 'java',
                        'cpp': 'cpp',
                        'c': 'c',
                        'csharp': 'cs',
                        'go': 'go',
                        'rust': 'rs',
                        'ruby': 'rb',
                        'php': 'php',
                        'swift': 'swift',
                        'kotlin': 'kt',
                        'html': 'html',
                        'css': 'css',
                        'sql': 'sql',
                        'bash': 'sh',
                        'shell': 'sh',
                        'yaml': 'yaml',
                        'json': 'json',
                        'xml': 'xml',
                        'markdown': 'md',
                        'scss': 'scss',
                        'sass': 'sass',
                        'less': 'less',
                        # שפות נוספות יישארו ללא שינוי
                    }
                    lang_key = (language or 'text').lower()
                    target_ext = lang_to_ext.get(lang_key)
                    if target_ext:
                        base, curr_ext = os.path.splitext(file_name or '')
                        curr_ext_lower = curr_ext.lower()
                        wanted_dot_ext = f'.{target_ext}'
                        if not base:
                            # שם ריק – לא נשנה כאן
                            pass
                        elif curr_ext_lower == '':
                            file_name = f"{base}{wanted_dot_ext}"
                        elif curr_ext_lower in {'.txt', '.text'} and curr_ext_lower != wanted_dot_ext:
                            file_name = f"{base}{wanted_dot_ext}"
                        # אם קיימת סיומת לא-טקסט ואחרת – נשאיר כפי שהיא כדי לכבד את שם הקובץ שהוזן
                except Exception:
                    pass
                # שמירה ישירה במסד (להימנע מתלות ב-BOT_TOKEN של שכבת הבוט)
                # חשוב: ה-Frontend מאפשר לצרף תמונות כששפת הטופס היא Markdown, גם אם הסיומת אינה .md.
                # כדי למנוע איבוד מידע, נאסוף תמונות גם לפי השפה שנשלחה בטופס.
                try:
                    lang_value = str(language or request.form.get('language') or '').strip().lower()
                except Exception:
                    lang_value = ''
                # הכלל "שפה או סיומת" עצמו — ``_is_markdown_file``, ולא עותק שלו כאן.
                should_collect_images = _is_markdown_file(lang_value, file_name)
                if not error and should_collect_images:
                    try:
                        incoming_images = request.files.getlist('md_images')
                    except Exception:
                        incoming_images = []
                    valid_images = [img for img in incoming_images if getattr(img, 'filename', '').strip()]
                    if valid_images:
                        if len(valid_images) > MARKDOWN_IMAGE_LIMIT:
                            error = f'ניתן לצרף עד {MARKDOWN_IMAGE_LIMIT} תמונות'
                        else:
                            for img in valid_images:
                                if error:
                                    break
                                try:
                                    data = img.read()
                                except Exception:
                                    data = b''
                                if not data:
                                    continue
                                if len(data) > MARKDOWN_IMAGE_MAX_BYTES:
                                    max_mb = max(1, MARKDOWN_IMAGE_MAX_BYTES // (1024 * 1024))
                                    error = f'כל תמונה מוגבלת ל-{max_mb}MB'
                                    break
                                safe_name = secure_filename(img.filename or '') or f'image_{len(markdown_image_payloads) + 1}.png'
                                content_type = (img.mimetype or '').lower()
                                if content_type not in ALLOWED_MARKDOWN_IMAGE_TYPES:
                                    guessed_type = mimetypes.guess_type(safe_name)[0] or ''
                                    content_type = guessed_type.lower() if guessed_type else content_type
                                if content_type not in ALLOWED_MARKDOWN_IMAGE_TYPES:
                                    error = 'ניתן להעלות רק תמונות PNG, JPG, WEBP או GIF'
                                    break
                                markdown_image_payloads.append({
                                    'filename': safe_name,
                                    'content_type': content_type,
                                    'size': len(data),
                                    'data': data,
                                })
                            if error:
                                markdown_image_payloads = []
                if not error:
                    try:
                        # קבע גרסה חדשה על בסיס האחרונה הפעילה
                        prev = db.code_snippets.find_one(
                            {
                                'user_id': user_id,
                                'file_name': file_name,
'is_active': True
                            },
                            sort=[('version', -1)]
                        )
                    except Exception:
                        prev = None
                    # כאן, בשונה מעמוד העריכה, הטופס חוזר עם כל מה שהוקלד — ולכן שגיאה, ושום
                    # דבר לא נכתב. שם שכבר קיים הוא גרסה חדשה של אותו קובץ, ותיאור שזהה לשלו עובר.
                    description_refusal = description_length_error(
                        description, (prev or {}).get('description'))
                    if description_refusal is not None:
                        error = (f"התיאור ארוך מדי: {format_length_refusal(description_refusal)}. "
                                 "הקובץ לא נשמר; קצרו את התיאור ונסו שוב.")
                if not error:
                    version = int((prev or {}).get('version', 0) or 0) + 1
                    if not description:
                        try:
                            description = (prev or {}).get('description') or ''
                        except Exception:
                            description = ''
                    prev_tags = []
                    try:
                        prev_tags = list((prev or {}).get('tags') or [])
                    except Exception:
                        prev_tags = []
                    # אל תוסיף תגיות repo:* כברירת מחדל בעת העלאה חדשה; שמור רק תגיות רגילות אם המשתמש לא הקליד
                    safe_prev_tags = [t for t in prev_tags if not (isinstance(t, str) and t.strip().lower().startswith('repo:'))]
                    final_tags = tags if tags else safe_prev_tags

                    now = datetime.now(timezone.utc)
                    doc = {
                        'user_id': user_id,
                        'file_name': file_name,
                        'code': code,
                        'programming_language': language,
                        'description': description,
                        'tags': final_tags,
                        'version': version,
                        'created_at': inherited_created_at(now, prev),
                        'updated_at': now,
                        VERSION_CREATED_AT_FIELD: now,
                        'is_active': True,
                        **favorite_fields_for_new_version(db.code_snippets, user_id, file_name),
                    }
                    _attach_file_size_and_lines(doc, code)
                    _attach_description_stamp(doc, prev)
                    if clean_source_url:
                        doc['source_url'] = clean_source_url
                    elif not source_url_removed:
                        prev_source = (prev or {}).get('source_url')
                        if prev_source:
                            doc['source_url'] = prev_source
                    try:
                        res = db.code_snippets.insert_one(doc)
                    except Exception as _e:
                        res = None
                    if res and getattr(res, 'inserted_id', None):
                        _clear_superseded_chunks(doc, res.inserted_id)
                        if markdown_image_payloads:
                            try:
                                _save_markdown_images(db, user_id, res.inserted_id, markdown_image_payloads)
                            except Exception:
                                pass
                        session[_UPLOAD_CLEAR_DRAFT_SESSION_KEY] = True
                        # קבצי Markdown – מפנים ישירות לתצוגת Markdown במקום תצוגת קוד
                        if _is_markdown_file(language, file_name):
                            if _log_webapp_user_activity():
                                session['_skip_view_activity_once'] = True
                            return redirect(url_for('md_preview', file_id=str(res.inserted_id)))
                        if _log_webapp_user_activity():
                            session['_skip_view_activity_once'] = True
                        return redirect(url_for('view_file', file_id=str(res.inserted_id)))
                    error = 'שמירת הקובץ נכשלה'
        except Exception as e:
            error = f'שגיאה בהעלאה: {e}'
    # שליפת שפות קיימות + השלמה לברירת מחדל
    try:
        raw_languages = db.code_snippets.distinct('programming_language', {'user_id': user_id}) if db is not None else []
    except Exception:
        raw_languages = []
    languages = _build_language_choices(raw_languages)
    return render_template(
        'upload.html',
        bot_username=BOT_USERNAME_CLEAN,
        user=session['user_data'],
        languages=languages,
        error=error,
        success=success,
        # ערכי טופס לשחזור
        file_name_value=file_name_value,
        language_value=language_value,
        description_value=description_value,
        tags_value=tags_value,
        code_value=code_value,
        source_url_value=source_url_value,
        clear_local_draft=should_clear_local_draft,
    )

@app.route('/api/favorite/toggle/<file_id>', methods=['POST'])
@login_required
def api_toggle_favorite(file_id):
    """טוגל מועדפים עבור **קובץ**: ``file_id`` משמש רק למציאת שם הקובץ ולבדיקת הבעלות.

    המצב הנוכחי הוא של הקובץ (``file_favorite.file_is_favorite``), והעדכון חל על
    כל הגרסאות הפעילות שלו — לא על המסמך שנפתח.
    """
    try:
        db = get_db()
        user_id = session['user_id']
        try:
            src = db.code_snippets.find_one({'_id': ObjectId(file_id), 'user_id': user_id})
        except Exception:
            src = None
        if not src:
            return jsonify({'ok': False, 'error': 'קובץ לא נמצא'}), 404

        file_name = src.get('file_name')
        if not file_name:
            return jsonify({'ok': False, 'error': 'שם קובץ חסר'}), 400

        # המצב של הקובץ ולא של הגרסה שנפתחה — אותה שאלה שרשימת המועדפים
        # שואלת. בקובץ שרק גרסה ישנה שלו מסומנת, הגרסה שנפתחה (האחרונה) לא
        # מסומנת, והלחיצה "הוסיפה" במקום להסיר. ראו file_favorite.py.
        current = file_is_favorite(db.code_snippets, user_id, file_name)
        new_state = not current
        now = datetime.now(timezone.utc)

        # עדכן את הגרסאות הפעילות האחרונות עבור אותו שם קובץ
        q = {
            'user_id': user_id,
            'file_name': file_name,
            'is_active': True
        }
        try:
            db.code_snippets.update_many(q, {
                '$set': {
                    # ``favorited_at`` מתעד את הפעולה. ``updated_at`` מציין
                    # מתי התוכן, התיאור או השם השתנו, וסימון מועדף אינו משנה
                    # אף אחד מהם — ראו ``docs/database/detailed-schema.rst``.
                    'is_favorite': new_state,
                    'favorited_at': (now if new_state else None),
                }
            })
        except Exception:
            return jsonify({'ok': False, 'error': 'לא ניתן לעדכן מועדפים'}), 500

        _invalidate_user_cache_after_write(user_id, "favorite")
        return jsonify({'ok': True, 'state': new_state})
    except Exception:
        return jsonify({'ok': False, 'error': 'שגיאה לא צפויה'}), 500


@app.route('/api/pin/toggle/<file_id>', methods=['POST'])
@login_required
def api_toggle_pin(file_id):
    """
    API לנעיצה/ביטול נעיצה של קובץ

    Returns:
        JSON: {ok: bool, is_pinned: bool, error?: str, count: int}
    """
    try:
        db = get_db()
        user_id = session['user_id']

        # מצא את הקובץ לפי ID
        try:
            snippet = db.code_snippets.find_one({'_id': ObjectId(file_id), 'user_id': user_id})
        except Exception:
            snippet = None
        if not snippet:
            return jsonify({"ok": False, "error": "הקובץ לא נמצא"}), 404

        file_name = snippet.get("file_name")
        if not file_name:
            return jsonify({"ok": False, "error": "שם קובץ חסר"}), 400

        from database.manager import toggle_pin as _toggle_pin, get_pinned_count as _get_pinned_count
        pin_manager = SimpleNamespace(collection=db.code_snippets)
        result = _toggle_pin(pin_manager, user_id, file_name)

        if not result.get("success"):
            # אל תחזיר פרטי שגיאה פנימיים ללקוח (אבל שמור הודעות עסקיות)
            raw_error = result.get("error", "") or ""
            if raw_error.startswith("ניתן לנעוץ עד"):
                client_error = raw_error
            else:
                client_error = "שגיאה בעת עדכון סטטוס נעיצה"
            return jsonify({
                "ok": False,
                "error": client_error
            }), 400

        return jsonify({
            "ok": True,
            "is_pinned": result.get("is_pinned", False),
            "count": _get_pinned_count(pin_manager, user_id)
        })

    except Exception as e:
        # Log full exception details on the server, but return a generic message to the client
        # הודעת שגיאה כללית בלבד ללקוח
        logger.exception("Error in api_toggle_pin")
        return jsonify({"ok": False, "error": "שגיאה פנימית בשרת"}), 500


@app.route('/api/pinned', methods=['GET'])
@login_required
def api_get_pinned_files():
    """
    API לקבלת רשימת קבצים נעוצים

    Returns:
        JSON: {ok: bool, files: list, count: int}
    """
    try:
        db = get_db()
        user_id = session['user_id']
        from database.manager import get_pinned_files as _get_pinned_files
        pin_manager = SimpleNamespace(collection=db.code_snippets)
        pinned = _get_pinned_files(pin_manager, user_id)

        # הכנת נתונים לתצוגה
        files = []
        for p in pinned:
            files.append({
                "id": str(p.get("_id", "")),
                "file_name": p.get("file_name", ""),
                "language": p.get("programming_language", ""),
                "icon": get_language_icon(p.get("programming_language", "")),
                "tags": (p.get("tags") or [])[:3],
                "description": (p.get("description", "") or "")[:50],
                "pinned_at": p.get("pinned_at"),
                "updated_at": p.get("updated_at"),
                "size": format_file_size(p.get("file_size", 0)),
                "lines": p.get("lines_count", 0)
            })

        return jsonify({
            "ok": True,
            "files": files,
            "count": len(files)
        })

    except Exception as e:
        logger.error(f"Error in api_get_pinned_files: {e}")
        return jsonify({"ok": False, "error": "אירעה שגיאה בעת טעינת הקבצים הנעוצים"}), 500


def _bulk_set_favorite(state: bool):
    """הוספה או הסרה ממועדפים לקבוצת **קבצים** — כל הגרסאות הפעילות של כל אחד.

    המזהים מזהים **גרסה**, והסימון הוא של **קובץ**: הרשימות מוסרות לממשק את
    ה-``_id`` של הגרסה האחרונה בלבד, וסימון לפי מזהה נגע בגרסה אחת. "הסר
    ממועדפים" השאיר כך את הגרסאות הקודמות מסומנות, והקובץ נשאר ברשימה — כי
    הרשימה מכניסה קובץ אם איזושהי גרסה פעילה שלו מסומנת (``file_favorite.py``).
    אותה המרה למזהי שם כמו במחיקה המרובה, והבעלות נאכפת בתוך השאילתה.

    ``updated`` סופר **קבצים**, כי ``bulk-actions.js`` מדפיס אותו כ-"N קבצים".
    קובץ שכל גרסאותיו בסל אינו נספר ואינו מסומן. מגבלה ידועה, כמו במחיקה
    המרובה: בקשה מקבילה שמוחקת את אותו קובץ בין הספירה לכתיבה תיספר כאן.
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'error': 'Invalid request body'}), 400
    file_ids = data.get('file_ids')
    if not isinstance(file_ids, list) or not file_ids:
        return jsonify({'success': False, 'error': 'No files selected'}), 400
    if len(file_ids) > 100:
        return jsonify({'success': False, 'error': 'Too many files (max 100)'}), 400
    if not all(isinstance(fid, str) for fid in file_ids):
        return jsonify({'success': False, 'error': 'Invalid file id'}), 400
    try:
        object_ids = list(dict.fromkeys(ObjectId(fid) for fid in file_ids))
    except Exception:
        return jsonify({'success': False, 'error': 'Invalid file id'}), 400

    db = get_db()
    user_id = session['user_id']
    file_names, found_ids = resolve_owned_file_names(db.code_snippets, user_id, object_ids)
    if len(found_ids) != len(object_ids):
        return jsonify({'success': False, 'error': 'Some files not found'}), 404

    live_names = list(db.code_snippets.distinct(
        'file_name', {'user_id': user_id, 'file_name': {'$in': file_names}, 'is_active': True},
    ))
    if live_names:
        # ``favorited_at`` מתעד את הפעולה, ו-``updated_at`` לא זז: סימון אינו
        # שינוי בקובץ עצמו — ראו ``docs/database/detailed-schema.rst``.
        res = db.code_snippets.update_many(
            {'user_id': user_id, 'file_name': {'$in': live_names}, 'is_active': True},
            {'$set': {
                'is_favorite': state,
                'favorited_at': (datetime.now(timezone.utc) if state else None),
            }},
        )
        if int(getattr(res, 'matched_count', 0) or 0) == 0:
            # הקבצים נמחקו בין הספירה לכתיבה. דיווח "N קבצים עודכנו" על
            # כתיבה שלא נגעה בכלום הוא בדיוק K11.
            return jsonify({'success': False, 'error': 'Files changed, refresh and retry'}), 409
        _invalidate_user_cache_after_write(user_id, "favorite")
    return jsonify({'success': True, 'updated': len(live_names)})


def _invalidate_user_cache_after_write(user_id: int, what: str) -> None:
    """ביטול הקאש של המשתמש אחרי כתיבה שמשנה את רשימות הקבצים — רק אחרי כתיבה שנגעה במשהו.

    ``what`` הוא שם הכתיבה, ונכנס לשורת הלוג בכשל
    (``files.<what>_cache_invalidation_failed``). שני סוגי כתיבה קוראים לפונקציה:

    - **סימון מועדף** (``"favorite"``). עמוד המועדפים נשמר כ-HTML בקאש (``files``,
      המפתח ``web:files:user:<id>:…``), וגם ``Repository.get_latest_version`` שומר
      את הגרסה האחרונה עם הסימון שלה. בלי הביטול, קובץ שהוסר ממועדפים חזר לרשימה
      ברענון עד שהקאש פג.
    - **שמירה בשם אחר בעמוד העריכה** (``"edit_new_name"``), שכותבת קובץ חדש. בלי
      הביטול הוא הופיע ב-``/files`` רק אחרי ``FILES_PAGE_CACHE_TTL``.

    **``CacheManager.invalidate_user_cache`` בלבד, ולא ``invalidate_file_related``
    לכל קובץ.** הסימון לא יושב באף קאש של קובץ בודד: ``md_preview.html`` לא
    מציג אותו, ו-``view_file`` אינו נשמר בקאש. ולקובץ חדש אין עדיין קאש משלו. וקריאה לכל קובץ הייתה מכפילה
    במספר הקבצים את העלות של ניקוי אחד — סריקה לכל תבנית, ראו
    ``CacheManager.delete_patterns``.

    **העלות.** הקריאה סינכרונית, כמו בשאר המסלולים בוובאפ שמבטלים קאש (למשל
    ``api_restore_file_version``), והזמן שלה גדל עם גודל ה-Redis
    (``_SCAN_COUNT`` ב-``cache_manager.py``). הפתרון השורשי, ניקוי בלי סריקה,
    הוא #3402 — וכשהוא ייכנס הקריאה הזו תתקצר בלי שינוי כאן.

    **כשל בניקוי אינו הופך את הכתיבה לכשל.** הכתיבה כבר הצליחה, ותשובת שגיאה
    הייתה שולחת את המשתמש ללחוץ שוב — ובטוגל, לחיצה נוספת מחזירה את הסימון
    שהוא הרגע הסיר; ובעריכה, "שמירת הקובץ נכשלה" על שמירה שנכתבה הייתה שולחת
    לשמור שוב, כלומר גרסה כפולה. לכן חריגה נרשמת ללוג ולא עולה, והקאש פג לבד.
    ה-``except`` רחב בכוונה: המצב שאחריו — "הקאש לא נוקה, והוא יפוג" — נכון
    לכל כשל של הניקוי, גם לבאג בו, והשורה נושאת את ה-traceback. זה אותו כלל
    שכבר כתוב בטסטים של שכבת המסד: "הקאש הוא ניקוי אופורטוניסטי"
    (``tests/test_repository_invalidation_and_list_branch.py``).
    """
    try:
        cache.invalidate_user_cache(int(user_id))
    except Exception:
        logger.warning(
            "files.%s_cache_invalidation_failed request_id=%s",
            what,
            getattr(g, "request_id", None),
            exc_info=True,
        )


@app.route('/api/files/bulk-favorite', methods=['POST'])
@login_required
@traced("files.bulk_favorite")
def api_files_bulk_favorite():
    """הוספה למועדפים לקבוצת קבצים של המשתמש — ראו ``_bulk_set_favorite``."""
    try:
        return _bulk_set_favorite(True)
    except Exception:
        logger.exception("files.bulk_favorite_failed request_id=%s", getattr(g, "request_id", None))
        return jsonify({'success': False, 'error': 'שגיאה לא צפויה'}), 500

@app.route('/api/files/bulk-unfavorite', methods=['POST'])
@login_required
@traced("files.bulk_unfavorite")
def api_files_bulk_unfavorite():
    """הסרה ממועדפים לקבוצת קבצים של המשתמש — ראו ``_bulk_set_favorite``."""
    try:
        return _bulk_set_favorite(False)
    except Exception:
        logger.exception("files.bulk_unfavorite_failed request_id=%s", getattr(g, "request_id", None))
        return jsonify({'success': False, 'error': 'שגיאה לא צפויה'}), 500

@app.route('/api/files/bulk-tag', methods=['POST'])
@login_required
@traced("files.bulk_tag")
def api_files_bulk_tag():
    """הוספת תגיות לקבוצת קבצים של המשתמש ללא כפילויות."""
    try:
        data = request.get_json(silent=True) or {}
        file_ids = list(data.get('file_ids') or [])
        tags = list(data.get('tags') or [])
        if not file_ids:
            return jsonify({'success': False, 'error': 'No files selected'}), 400
        if len(file_ids) > 100:
            return jsonify({'success': False, 'error': 'Too many files (max 100)'}), 400
        # נרמול תגיות – מחרוזות לא ריקות בלבד
        safe_tags = []
        for t in tags:
            try:
                s = str(t).strip()
            except Exception:
                s = ''
            if s:
                safe_tags.append(s)
        # הסר כפילויות תוך שמירה על סדר יחסי
        seen = set()
        norm_tags = [x for x in safe_tags if not (x in seen or seen.add(x))]
        if not norm_tags:
            return jsonify({'success': False, 'error': 'No tags provided'}), 400

        try:
            object_ids = [ObjectId(fid) for fid in file_ids]
        except Exception:
            return jsonify({'success': False, 'error': 'Invalid file id'}), 400

        db = get_db()
        user_id = session['user_id']

        q = {
            '_id': {'$in': object_ids},
            'user_id': user_id,
            'is_active': True
        }
        # ``$addToSet`` בלבד. תיוג הוא מטא-דאטה, ו-``updated_at`` מציין מתי
        # התוכן, התיאור או השם השתנו — ``file_was_edited`` נגזרת ממנו והפיד
        # בדשבורד ממיין לפיו. חתימה כאן הקפיצה כל קובץ שתויג לראש "עודכן
        # לאחרונה" וסימנה אותו כ"עודכן" בלי שנגעו בתוכן.
        res = db.code_snippets.update_many(q, {
            '$addToSet': {'tags': {'$each': norm_tags}},
        })
        # ``matched_count`` ולא ``modified_count``: הלקוח מציג את המספר הזה
        # ומחליט לפיו אם לרענן את העמוד, והשאלה שלו היא "על כמה קבצים
        # התגיות נמצאות עכשיו" — קובץ שכבר נשא אותן נספר. עד עכשיו ה-``$set``
        # הפך כל התאמה למודיפיקציה, ולכן זה בדיוק המספר שהוחזר גם קודם.
        matched = int(getattr(res, 'matched_count', 0) or 0)
        return jsonify({'success': True, 'updated': matched})
    except Exception:
        return jsonify({'success': False, 'error': 'שגיאה לא צפויה'}), 500

@app.route('/api/files/create-zip', methods=['POST'])
@login_required
@traced("files.create_zip")
def api_files_create_zip():
    """יצירת קובץ ZIP עם קבצים נבחרים של המשתמש."""
    try:
        data = request.get_json(silent=True) or {}
        file_ids = list(data.get('file_ids') or [])
        if not file_ids:
            return jsonify({'success': False, 'error': 'No files selected'}), 400
        if len(file_ids) > 100:
            return jsonify({'success': False, 'error': 'Too many files (max 100)'}), 400

        try:
            object_ids = [ObjectId(fid) for fid in file_ids]
        except Exception:
            return jsonify({'success': False, 'error': 'Invalid file id'}), 400

        db = get_db()
        user_id = session['user_id']

        # שליפת הקבצים השייכים למשתמש בלבד (רגילים + קבצים גדולים)
        docs_by_id: Dict[ObjectId, Dict[str, Any]] = {}
        found_ids: set[ObjectId] = set()

        cursor = db.code_snippets.find({
            '_id': {'$in': object_ids},
            'user_id': user_id,
            'is_active': True
        }, {'_id': 1, 'file_name': 1, 'code': 1})
        for doc in cursor:
            if isinstance(doc, dict) and doc.get('_id') is not None:
                docs_by_id[doc['_id']] = doc
                found_ids.add(doc['_id'])

        remaining_ids = [oid for oid in object_ids if oid not in found_ids]
        large_coll = getattr(db, 'large_files', None)
        if remaining_ids and large_coll is not None:
            cursor = large_coll.find({
                '_id': {'$in': remaining_ids},
                'user_id': user_id,
                'is_active': True
            }, {'_id': 1, 'file_name': 1, 'content': 1})
            for doc in cursor:
                if isinstance(doc, dict) and doc.get('_id') is not None:
                    docs_by_id.setdefault(doc['_id'], doc)

        from io import BytesIO
        import zipfile

        zip_buffer = BytesIO()
        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
            for oid in object_ids:
                doc = docs_by_id.get(oid)
                if not doc:
                    continue
                filename = (doc.get('file_name') or f"file_{str(doc.get('_id'))}.txt").strip() or f"file_{str(doc.get('_id'))}.txt"
                try:
                    # מניעת שמות תיקיה מסוכנים
                    filename = filename.replace('..', '_').replace('/', '_').replace('\\', '_')
                except Exception:
                    filename = f"file_{str(doc.get('_id'))}.txt"
                content = doc.get('code')
                if content is None:
                    content = doc.get('content')
                if isinstance(content, bytes):
                    try:
                        content = content.decode('utf-8', errors='ignore')
                    except Exception:
                        content = ''
                if not isinstance(content, str):
                    content = ''
                zf.writestr(filename, content)

        zip_buffer.seek(0)
        ts = int(time.time())
        return send_file(zip_buffer, mimetype='application/zip', as_attachment=True, download_name=f'code_files_{ts}.zip')
    except Exception:
        return jsonify({'success': False, 'error': 'שגיאה לא צפויה'}), 500

@app.route('/api/files/create-share-link', methods=['POST'])
@login_required
@traced("share.create_multi")
def api_files_create_share_link():
    """יוצר קישור שיתוף ציבורי לקבצים נבחרים ומחזיר URL."""
    try:
        data = request.get_json(silent=True) or {}
        file_ids = list(data.get('file_ids') or [])
        if not file_ids:
            return jsonify({'success': False, 'error': 'No files selected'}), 400
        if len(file_ids) > 100:
            return jsonify({'success': False, 'error': 'Too many files (max 100)'}), 400

        try:
            object_ids = [ObjectId(fid) for fid in file_ids]
        except Exception:
            return jsonify({'success': False, 'error': 'Invalid file id'}), 400

        db = get_db()
        user_id = session['user_id']

        # אימות שהקבצים שייכים למשתמש
        owned_count = db.code_snippets.count_documents({
            '_id': {'$in': object_ids},
            'user_id': user_id
        })
        if owned_count != len(object_ids):
            return jsonify({'success': False, 'error': 'Some files not found'}), 404

        token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(days=PUBLIC_SHARE_TTL_DAYS)

        db.share_links.insert_one({
            'token': token,
            'file_ids': object_ids,
            'user_id': user_id,
            'created_at': now,
            'expires_at': expires_at,
            'view_count': 0,
        })

        share_url = f"{_webapp_base_url()}/shared/{token}"
        return jsonify({'success': True, 'share_url': share_url, 'expires_at': expires_at.isoformat(), 'token': token})
    except Exception:
        return jsonify({'success': False, 'error': 'שגיאה לא צפויה'}), 500

@app.route('/api/files/bulk-delete', methods=['POST'])
@login_required
@traced("files.bulk_delete")
def api_files_bulk_delete():
    """מחיקה רכה (soft delete) לקבוצת קבצים – מסמן is_active=False עם תוקף שחזור.

    קלט JSON:
    - file_ids: List[str]
    - ttl_days: Optional[int] – אם לא סופק, יילקח מ־``RECYCLE_TTL_DAYS`` (ברירת מחדל 30)
    """
    try:
        data = request.get_json(silent=True) or {}
        file_ids = list(data.get('file_ids') or [])
        # ברירת מחדל אחת (RECYCLE_TTL_DAYS); ערך לא חוקי חוזר אליה
        raw_ttl = data.get('ttl_days')
        if raw_ttl is None or str(raw_ttl).strip() == '':
            ttl_days = RECYCLE_TTL_DAYS
        else:
            try:
                ttl_days = int(raw_ttl)
            except Exception:
                ttl_days = RECYCLE_TTL_DAYS
        if ttl_days < 1:
            ttl_days = RECYCLE_TTL_DAYS
        if ttl_days > RECYCLE_TTL_DAYS_MAX:
            ttl_days = RECYCLE_TTL_DAYS_MAX

        if not file_ids:
            return jsonify({'success': False, 'error': 'No files selected'}), 400
        # המרה ל-ObjectId והסרת כפילויות לשמירה על לוגיקה עקבית בספירה/אימות
        try:
            object_ids = [ObjectId(fid) for fid in file_ids]
        except Exception:
            return jsonify({'success': False, 'error': 'Invalid file id'}), 400
        # שמור סדר אך הסר כפילויות
        unique_object_ids = list(dict.fromkeys(object_ids))
        if len(unique_object_ids) > 100:
            return jsonify({'success': False, 'error': 'Too many files (max 100)'}), 400

        db = get_db()
        user_id = session['user_id']
        now = datetime.now(timezone.utc)

        # המזהים מזהים **גרסה**, והמחיקה היא של **קובץ**: העמוד מוסר את
        # ה-``_id`` של הגרסה האחרונה בלבד (הפייפליין מקבץ לפי ``file_name``),
        # ולכן המרה לשמות היא מה שמונע השארת הגרסאות שמתחת פעילות.
        # הבעלות נאכפת בתוך השאילתה, ולא בבדיקה נפרדת.
        file_names, found_ids = resolve_owned_file_names(
            db.code_snippets, user_id, unique_object_ids)
        if len(found_ids) != len(unique_object_ids):
            return jsonify({'success': False, 'error': 'Some files not found'}), 404

        outcome = _soft_delete_files_by_names(
            db.code_snippets, user_id, file_names, ttl_days=ttl_days, now=now)

        # ``skipped`` נספר בקבצים, כמו ``deleted``: קובץ שכל גרסאותיו כבר
        # בסל אינו מוחזר על ידי המחיקה, ולכן הוא ההפרש.
        skipped_already_deleted = len(file_names) - outcome.files

        if outcome.files:
            # לפי שם ולא לפי ``snippet_ids``: הצ'אנקים של הגרסאות הישנות
            # היו נשארים באינדקס הסמנטי בזמן שהקובץ יושב בסל.
            _delete_snippet_chunks(int(user_id), file_names=list(outcome.file_names))
        return jsonify({
            'success': True,
            # ``deleted`` נספר בקבצים ולא במסמכים: ``multi-select.js`` מדפיס
            # אותו כ-"N קבצים הועברו לסל", וקובץ בן שש גרסאות אינו שישה קבצים.
            'deleted': outcome.files,
            'versions': outcome.versions,
            'skipped_already_deleted': skipped_already_deleted,
            'requested': len(unique_object_ids),
            'message': f'הקבצים הועברו לסל המחזור ל-{ttl_days} ימים'
        })
    except Exception:
        return jsonify({'success': False, 'error': 'שגיאה לא צפויה'}), 500

@app.route('/api/stats')
@login_required
def api_stats():
    """API לקבלת סטטיסטיקות"""
    db = get_db()
    user_id = session['user_id']

    # --- Cache: JSON סטטיסטיקות לפי משתמש ופרמטרים ---
    should_cache = getattr(cache, 'is_enabled', False)
    try:
        _params = {
            # לעתיד: אם יתווספו פילטרים לסטטיסטיקות ב-query string
        }
        _raw = json.dumps(_params, sort_keys=True, ensure_ascii=False)
        _hash = hashlib.sha256(_raw.encode('utf-8')).hexdigest()[:16]
        stats_cache_key = f"api:stats:user:{user_id}:{_hash}"
    except Exception:
        stats_cache_key = f"api:stats:user:{user_id}:v1"

    if should_cache:
        try:
            cached_json = cache.get(stats_cache_key)
            if isinstance(cached_json, dict) and cached_json:
                # ETag בסיסי לפי hash של גוף ה‑JSON השמור בקאש
                try:
                    etag = 'W/"' + hashlib.sha256(json.dumps(cached_json, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()[:16] + '"'
                    inm = request.headers.get('If-None-Match')
                    if inm and inm == etag:
                        return Response(status=304)
                    resp = jsonify(cached_json)
                    resp.headers['ETag'] = etag
                    return resp
                except Exception:
                    return jsonify(cached_json)
        except Exception:
            pass
    
    active_query = {
        'user_id': user_id,
'is_active': True
    }
    
    stats = {
        'total_files': db.code_snippets.count_documents(active_query),
        'languages': list(db.code_snippets.distinct('programming_language', active_query)),
        'recent_activity': []
    }
    
    recent = db.code_snippets.find(
        active_query,
        {'file_name': 1, 'created_at': 1}
    ).sort('created_at', DESCENDING).limit(10)
    
    for item in recent:
        stats['recent_activity'].append({
            'file_name': item['file_name'],
            'created_at': item.get('created_at', datetime.now()).isoformat()
        })
    
    if should_cache:
        try:
            cache.set_dynamic(
                stats_cache_key,
                stats,
                "user_stats",
                {
                    "user_id": user_id,
                    "user_tier": session.get("user_tier", "regular"),
                    "endpoint": "api_stats",
                    "access_frequency": "high",
                },
            )
        except Exception:
            try:
                cache.set(stats_cache_key, stats, API_STATS_CACHE_TTL)
            except Exception:
                pass
    # הוספת ETag לתגובה גם כאשר לא שוחזר מהקאש
    try:
        etag = 'W/"' + hashlib.sha256(json.dumps(stats, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()[:16] + '"'
        inm = request.headers.get('If-None-Match')
        if inm and inm == etag:
            return Response(status=304)
        resp = jsonify(stats)
        resp.headers['ETag'] = etag
        return resp
    except Exception:
        return jsonify(stats)


# NOTE: Route migrated to dashboard_bp (webapp/routes/dashboard_routes.py)
# @app.route('/api/dashboard/last-commit-files', methods=['GET'])
# @login_required
def _legacy_api_dashboard_last_commit_files():
    """API: טעינת 'טען עוד' לקבצי הקומיט האחרון (Admin only)."""
    user_id = session.get("user_id")
    try:
        if user_id is None or not is_admin(int(user_id)):
            return jsonify({"ok": False, "error": "admin_only"}), 403
    except Exception:
        return jsonify({"ok": False, "error": "admin_only"}), 403

    sha = (request.args.get("sha") or "").strip()
    raw_offset = request.args.get("offset", "0")
    raw_limit = request.args.get("limit", "50")
    try:
        offset = int(raw_offset)
    except Exception:
        offset = 0
    try:
        limit = int(raw_limit)
    except Exception:
        limit = 50

    offset = max(0, offset)
    limit = max(1, min(200, limit))

    db = get_db()
    repo_name = os.getenv("REPO_NAME", "CodeBot")
    git_service = get_mirror_service()

    if not git_service.mirror_exists(repo_name):
        return jsonify({"ok": False, "error": "mirror_not_found"}), 404

    try:
        last_commit = git_service.get_last_commit_info(repo_name, ref=sha or "HEAD", offset=offset, max_files=limit)
        if not last_commit:
            return jsonify({"ok": False, "error": "commit_not_found"}), 404

        # אפשר להחזיר גם sync_time/סטטוס אם נרצה בעתיד, כרגע מספיק קבצים + total
        return jsonify(
            {
                "ok": True,
                "sha": last_commit.get("sha"),
                "files": last_commit.get("files") or [],
                "total_files": int(last_commit.get("total_files") or 0),
                "truncated": bool(last_commit.get("truncated")),
                "offset": offset,
            }
        )
    except Exception as e:
        logger.warning(f"Failed to load last commit files: {e}")
        return jsonify({"ok": False, "error": "load_failed"}), 500


# NOTE: Route migrated to dashboard_bp (webapp/routes/dashboard_routes.py)
# @app.route('/api/dashboard/activity/files', methods=['GET'])
# @login_required
def _legacy_api_dashboard_activity_files():
    """API: טען עוד 12 אירועי קבצים לפיד אחרון (עד 7 ימים אחורה)."""
    user_id = session.get("user_id")
    try:
        user_id_int = int(user_id) if user_id is not None else None
    except Exception:
        user_id_int = None
    if not user_id_int:
        return jsonify({"ok": False, "error": "unauthorized"}), 401

    raw_offset = request.args.get("offset", "0")
    raw_limit = request.args.get("limit", "12")
    try:
        offset = int(raw_offset)
    except Exception:
        offset = 0
    try:
        limit = int(raw_limit)
    except Exception:
        limit = 12

    offset = max(0, offset)
    limit = max(1, min(50, limit))

    now = datetime.now(timezone.utc)
    recent_cutoff = now - timedelta(days=7)

    db = get_db()
    base_query = {
        'user_id': user_id_int,
        'is_active': True,
    }
    recent_query: Dict[str, Any] = dict(base_query)
    recent_query['$or'] = [
        {'updated_at': {'$gte': recent_cutoff}},
        {'updated_at': {'$exists': False}, 'created_at': {'$gte': recent_cutoff}},
        {'updated_at': None, 'created_at': {'$gte': recent_cutoff}},
    ]

    try:
        total_recent = int(db.code_snippets.count_documents(recent_query))
    except Exception:
        total_recent = 0

    try:
        cursor = (
            db.code_snippets.find(
                recent_query,
                {'file_name': 1, 'programming_language': 1, 'updated_at': 1, 'created_at': 1, 'version': 1, 'description': 1},
            )
            .sort('updated_at', DESCENDING)
            .skip(offset)
            .limit(limit)
        )
        docs = list(cursor or [])
    except Exception as e:
        logger.warning(f"Failed to fetch timeline files: {e}")
        return jsonify({"ok": False, "error": "load_failed"}), 500

    items: List[Dict[str, Any]] = []
    for doc in docs:
        dt = doc.get('updated_at') or doc.get('created_at')
        version = doc.get('version') or 1
        is_new = version == 1
        action = "נוצר" if is_new else "עודכן"
        file_name = doc.get('file_name') or "ללא שם"
        language = resolve_file_language(doc.get('programming_language'), file_name)
        title = f"{action} {file_name}"
        details: List[str] = []
        if doc.get('programming_language'):
            details.append(doc['programming_language'])
        elif language and language != 'text':
            details.append(language)
        if version:
            details.append(f"גרסה {version}")
        description = (doc.get('description') or "").strip()
        subtitle = description if description else (" · ".join(details) if details else "ללא פרטים נוספים")
        href = f"/file/{doc.get('_id')}"
        file_badge = doc.get('programming_language') or (language if language and language != 'text' else None)
        items.append(
            _build_timeline_event(
                'files',
                title=title,
                subtitle=subtitle,
                dt=dt,
                # אירוע קובץ בטיימליין מציג את שפת הקובץ, ולכן אייקון
                # מצויר ולא אמוג'י. שאר סוגי האירועים ממשיכים עם אמוג'י.
                icon=lang_icon(language, LANG_ICON_SIZES['timeline']),
                icon_lang=language,
                badge=file_badge,
                badge_variant='code',
                href=href,
                meta={'details': " · ".join(details)},
            )
        )

    # שמירה על אחידות פורמט מול הדשבורד
    finalized = _finalize_events(sorted(items, key=lambda ev: ev.get('_dt') or _MIN_DT, reverse=True))
    next_offset = offset + len(finalized)
    remaining = max(0, total_recent - next_offset)

    return jsonify(
        {
            "ok": True,
            "events": finalized,
            "total_recent": total_recent,
            "offset": offset,
            "next_offset": next_offset,
            "remaining": remaining,
            "has_more": bool(remaining > 0),
        }
    )


# NOTE: Route migrated to dashboard_bp (webapp/routes/dashboard_routes.py)
# @app.route('/api/dashboard/whats-new', methods=['GET'])
# @login_required
def _legacy_api_dashboard_whats_new():
    """API: טען עוד פיצ'רים חדשים (pagination)."""
    try:
        offset = max(0, int(request.args.get('offset', 0)))
        limit = min(10, max(1, int(request.args.get('limit', 5))))
        max_days = min(180, max(7, int(request.args.get('max_days', 30))))
    except (ValueError, TypeError):
        offset = 0
        limit = 5
        max_days = 30

    data = _load_whats_new(limit=limit, offset=offset, max_days=max_days)
    
    return jsonify({
        "ok": True,
        "features": data['features'],
        "total": data['total'],
        "offset": data['offset'],
        "next_offset": data['next_offset'],
        "remaining": data['remaining'],
        "has_more": data['has_more'],
    })


@app.route('/api/stats/logs', methods=['GET'])
@login_required
def api_stats_logs():
    """API לוגים קצר (לטובת Observability/UI) – מחזיר רשומות מצומצמות ובטוחות."""
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    try:
        try:
            limit = int(request.args.get('limit') or 120)
        except Exception:
            limit = 120
        limit = max(1, min(500, limit))

        def _fetch() -> List[Dict[str, Any]]:
            rows: List[Dict[str, Any]] = []
            try:
                import internal_alerts as _ia  # type: ignore
            except Exception:
                _ia = None  # type: ignore
            if _ia is None or not hasattr(_ia, 'get_recent_alerts'):
                return rows
            try:
                raw = _ia.get_recent_alerts(limit=max(20, limit))  # type: ignore[attr-defined]
            except Exception:
                raw = []
            mask = getattr(observability_service, "_mask_text", None)
            for rec in (raw or [])[:limit]:
                if not isinstance(rec, dict):
                    continue
                ts = rec.get('timestamp') or rec.get('ts') or rec.get('time') or rec.get('created_at')
                severity = rec.get('severity') or rec.get('level') or rec.get('status') or 'info'
                message = rec.get('message') or rec.get('summary') or rec.get('event') or rec.get('name') or ''
                source = rec.get('source') or rec.get('service') or rec.get('component') or ''
                try:
                    msg_text = str(message or '')
                except Exception:
                    msg_text = ''
                if callable(mask):
                    try:
                        msg_text = str(mask(msg_text) or '')
                    except Exception:
                        pass
                msg_text = (msg_text[:500] + '…') if len(msg_text) > 500 else msg_text
                rows.append({
                    'timestamp': ts,
                    'severity': str(severity or 'info'),
                    'message': msg_text,
                    'source': str(source or ''),
                })
            return rows

        logs = _run_observability_blocking(_fetch)
        return jsonify({'ok': True, 'logs': logs, 'count': len(logs)})
    except Exception:
        logger.exception("api_stats_logs_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500

@app.route('/theme-preview')
def theme_preview():
    """תצוגה מקדימה של ערכות נושא מוצעות"""
    return render_template('theme_preview.html', static_version=_STATIC_VERSION)

@app.route('/font-preview')
@login_required
def font_preview():
    """תצוגה מקדימה והשוואת פונטים לקוד (Fira Code vs JetBrains Mono)"""
    return render_template('font_preview.html', static_version=_STATIC_VERSION)

# NOTE: Route migrated to settings_bp (webapp/routes/settings_routes.py)
# @app.route('/settings')
# @login_required
def _legacy_settings():
    """דף הגדרות - LEGACY: use settings_bp.settings instead"""
    user_id = session['user_id']
    user_data = session.get('user_data') or {}
    if not isinstance(user_data, dict):
        user_data = {}
    session['user_data'] = user_data

    # ✅ Fallback ל-DB אם אין ב-session (sessions ישנים)
    user_is_admin = user_data.get('is_admin')
    if user_is_admin is None:
        user_is_admin = is_admin(user_id)
        user_data['is_admin'] = user_is_admin
        session.modified = True

    user_is_premium = user_data.get('is_premium')
    if user_is_premium is None:
        user_is_premium = is_premium(user_id)
        user_data['is_premium'] = user_is_premium
        session.modified = True

    if is_impersonating_safe():
        effective_is_admin = False
        effective_is_premium = False
    else:
        effective_is_admin = bool(user_is_admin)
        effective_is_premium = bool(user_is_premium)

    # ✅ בדיקת persistent token עם cache
    has_persistent = _check_persistent_login_cached(user_id)

    # דגל פוש
    push_enabled = os.getenv('PUSH_NOTIFICATIONS_ENABLED', 'true').strip().lower() in {'1', 'true', 'yes', 'on'}

    return render_template(
        'settings.html',
        user=user_data,
        is_admin=effective_is_admin,
        is_premium=effective_is_premium,
        persistent_login_enabled=has_persistent,
        persistent_days=PERSISTENT_LOGIN_DAYS,
        push_enabled=push_enabled
    )


# NOTE: Route migrated to settings_bp (webapp/routes/settings_routes.py)
# @app.route('/settings/push-debug')
# @login_required
def _legacy_settings_push_debug():
    """עמוד דיבוג פשוט ל-Web Push (למי שאין DevTools)."""
    user_id = session.get('user_id')
    user_data = session.get('user_data') or {}
    if not isinstance(user_data, dict):
        user_data = {}
    try:
        if not is_admin(user_id):
            return redirect('/settings#push')
    except Exception:
        return redirect('/settings#push')

    push_enabled = os.getenv('PUSH_NOTIFICATIONS_ENABLED', 'true').strip().lower() in {'1', 'true', 'yes', 'on'}

    # Server config signals (do not expose secrets)
    vapid_public = (os.getenv("VAPID_PUBLIC_KEY") or "").strip()
    vapid_private = (os.getenv("VAPID_PRIVATE_KEY") or "").strip()
    remote_enabled_env = (os.getenv("PUSH_REMOTE_DELIVERY_ENABLED") or "").strip()
    remote_url = (os.getenv("PUSH_DELIVERY_URL") or "").strip()
    remote_token_set = bool((os.getenv("PUSH_DELIVERY_TOKEN") or "").strip())

    # Runtime package versions (helps diagnose dependency/caching issues)
    def _dist_version(*names: str) -> str:
        try:
            from importlib import metadata  # py3.8+

            for n in names:
                try:
                    v = metadata.version(n)
                    if v:
                        return str(v)
                except metadata.PackageNotFoundError:
                    continue
                except Exception:
                    continue
        except Exception:
            pass
        return "unknown"

    py_vapid_version = _dist_version("py-vapid", "py_vapid")
    pywebpush_version = _dist_version("pywebpush")
    cryptography_version = _dist_version("cryptography")

    subs_count = None
    subs_error = ""
    try:
        db = get_db()
        # Match the same user_id handling used by push_api (int/str variants).
        variants: set = set()
        try:
            variants.add(user_id)
        except Exception:
            pass
        try:
            variants.add(int(user_id))  # type: ignore[arg-type]
        except Exception:
            pass
        try:
            variants.add(str(user_id or ""))
        except Exception:
            pass
        variants_list = [v for v in variants if v not in (None, "")]
        if not variants_list:
            variants_list = [user_id]
        subs_count = int(db.push_subscriptions.count_documents({"user_id": {"$in": variants_list}}))
    except Exception as e:
        subs_error = str(e)

    ua = ""
    try:
        ua = str(request.headers.get("User-Agent") or "")
    except Exception:
        ua = ""

    actual_is_admin = bool(user_data.get('is_admin', False))
    actual_is_premium = bool(user_data.get('is_premium', False))
    if is_impersonating_safe():
        effective_is_admin = False
        effective_is_premium = False
    else:
        effective_is_admin = actual_is_admin
        effective_is_premium = actual_is_premium

    return render_template(
        'settings_push_debug.html',
        user=user_data,
        is_admin=effective_is_admin,
        is_premium=effective_is_premium,
        push_enabled=push_enabled,
        vapid_public_set=bool(vapid_public),
        vapid_private_set=bool(vapid_private),
        remote_enabled_env=remote_enabled_env,
        remote_url=remote_url,
        remote_token_set=remote_token_set,
        py_vapid_version=py_vapid_version,
        pywebpush_version=pywebpush_version,
        cryptography_version=cryptography_version,
        subs_count=subs_count,
        subs_error=subs_error,
        user_agent=ua,
        static_version=_STATIC_VERSION,
    )


# NOTE: Route migrated to settings_bp (webapp/routes/settings_routes.py)
# @app.route('/settings/push-test', methods=['POST'])
# @login_required
def _legacy_settings_push_test():
    """POST שמחזיר JSON של /api/push/test (ללא DevTools)."""
    try:
        # Reuse the existing API handler to keep behavior consistent.
        from webapp.push_api import test_push as _test_push  # type: ignore
        resp = _test_push()
        # resp can be (response, status) in some paths, normalize.
        if isinstance(resp, tuple) and len(resp) >= 1:
            return resp
        return resp
    except Exception:
        # Do not leak traceback; return simple JSON
        return jsonify({"ok": False, "error": "internal_error"}), 500


# NOTE: Route migrated to settings_bp (webapp/routes/settings_routes.py)
# @app.route('/settings/theme-builder')
# @login_required
def _legacy_theme_builder():
    """דף בונה ערכת נושא מותאמת אישית (זמין לכל משתמש מחובר)."""
    user_id = session['user_id']
    actual_is_admin = False
    actual_is_premium = False
    try:
        uid_int = int(user_id)
        actual_is_admin = bool(is_admin(uid_int))
        actual_is_premium = bool(is_premium(uid_int))
    except Exception:
        actual_is_admin = False
        actual_is_premium = False
    if is_impersonating_safe():
        user_is_admin = False
        user_is_premium = False
    else:
        user_is_admin = actual_is_admin
        user_is_premium = actual_is_premium

    return render_template(
        'settings/theme_builder.html',
        user=session.get('user_data', {}),
        is_admin=user_is_admin,
        is_premium=user_is_premium,
        saved_theme=None,
    )


# NOTE: Route migrated to settings_bp (webapp/routes/settings_routes.py)
# @app.route('/settings/theme-gallery')
# @login_required
def _legacy_theme_gallery():
    """דף ייעודי: גלריית Presets + ייבוא ערכות (VS Code/JSON)."""
    user_id = session['user_id']
    actual_is_admin = False
    actual_is_premium = False
    try:
        uid_int = int(user_id)
        actual_is_admin = bool(is_admin(uid_int))
        actual_is_premium = bool(is_premium(uid_int))
    except Exception:
        actual_is_admin = False
        actual_is_premium = False
    if is_impersonating_safe():
        user_is_admin = False
        user_is_premium = False
    else:
        user_is_admin = actual_is_admin
        user_is_premium = actual_is_premium
    return render_template(
        'settings/theme_gallery.html',
        user=session.get('user_data', {}),
        is_admin=user_is_admin,
        is_premium=user_is_premium,
    )

@app.route('/health')
@_limiter_exempt()
def health():
    """בדיקת תקינות"""
    health_data = {
        'status': 'checking',
        'message': 'Web app is running!',
        'version': '2.0.0',
        'database': 'unknown',
        'config': {},
        'timestamp': datetime.now(timezone.utc).isoformat()
    }
    
    # בדיקת משתני סביבה
    _webapp_url_status = webapp_url_status()
    health_data['config'] = {
        'MONGODB_URL': 'configured' if MONGODB_URL else 'missing',
        'BOT_TOKEN': 'configured' if BOT_TOKEN else 'missing',
        'BOT_USERNAME': BOT_USERNAME or 'missing',
        'DATABASE_NAME': DATABASE_NAME,
        # הכתובת כמו שהשירות מבין אותה, ו-``configured`` / ``missing`` / ``invalid``. חסרה או פגומה — הוובאפ
        # בונה קישורים מהכתובת שהבקשה הגיעה אליה (``webapp_base_url_for_request``), וזה הסימון שזה קורה.
        'WEBAPP_URL': _webapp_url_status.url,
        'WEBAPP_URL_STATUS': _webapp_url_status.state,
    }
    if _webapp_url_status.problem:
        health_data['config']['WEBAPP_URL_PROBLEM'] = _webapp_url_status.problem
    # ההפניה מכתובת ישנה (``webapp/legacy_host_redirect.py``): ``off`` / ``on`` / ``invalid``, הקוד כשהיא פעילה, והבעיה
    # כשהתצורה פגומה — אז שום דבר לא מופנה. המעבר מ-302 ל-301 נבדק כאן.
    _legacy_redirect = legacy_redirect_config()
    health_data['config']['WEBAPP_LEGACY_REDIRECT'] = _legacy_redirect.state
    if _legacy_redirect.status_code:
        health_data['config']['WEBAPP_LEGACY_REDIRECT_CODE'] = _legacy_redirect.status_code
    if _legacy_redirect.problem:
        health_data['config']['WEBAPP_LEGACY_REDIRECT_PROBLEM'] = _legacy_redirect.problem

    # בדיקת חיבור למסד נתונים
    try:
        if not MONGODB_URL:
            health_data['database'] = 'not configured'
            health_data['status'] = 'unhealthy'
            health_data['error'] = 'MONGODB_URL is not configured'
        else:
            db = get_db()
            db.command('ping')
            health_data['database'] = 'connected'
            health_data['status'] = 'healthy'
    except Exception as e:
        health_data['database'] = 'error'
        health_data['status'] = 'unhealthy'
        # אל נחשוף פירוט חריגה
        health_data['error'] = 'unhealthy'
    
    return jsonify(health_data)


@app.route('/api/cache/stats', methods=['GET'])
@login_required
def api_cache_stats():
    """החזרת סטטיסטיקות Redis/Cache למטרות ניטור (מאובטח למשתמש מחובר)."""
    try:
        stats = cache.get_stats()
        return jsonify(stats)
    except Exception:
        return jsonify({"enabled": False, "error": "unavailable"}), 200


@app.route('/api/cache/warm', methods=['POST'])
@login_required
def api_cache_warm():
    """חימום קאש בסיסי למשתמש הנוכחי: סטטיסטיקות + הצעות חיפוש.

    קלט אופציונלי (JSON):
      {
        "suggestions": ["def", "class", ...],
        "limit": 10
      }
    """
    try:
        user_id = session['user_id']
        payload = request.get_json(silent=True) or {}
        seeds = payload.get('suggestions') or ["def", "class", "import", "todo", "fix", "bug"]
        limit = int(payload.get('limit') or 10)

        # 1) Warm stats (reuse logic from /api/stats, but simplified)
        try:
            db = get_db()
            active_query = {
                'user_id': user_id,
                'is_active': True
            }
            stats = {
                'total_files': db.code_snippets.count_documents(active_query),
                'languages': list(db.code_snippets.distinct('programming_language', active_query)),
                'recent_activity': []
            }
            recent = db.code_snippets.find(active_query, {'file_name': 1, 'created_at': 1}).sort('created_at', DESCENDING).limit(10)
            for item in recent:
                stats['recent_activity'].append({
                    'file_name': item.get('file_name', ''),
                    'created_at': (item.get('created_at') or datetime.now()).isoformat()
                })
            # cache key same as /api/stats
            _raw = json.dumps({}, sort_keys=True, ensure_ascii=False)
            _hash = hashlib.sha256(_raw.encode('utf-8')).hexdigest()[:16]
            stats_cache_key = f"api:stats:user:{user_id}:{_hash}"
            try:
                cache.set_dynamic(
                    stats_cache_key,
                    stats,
                    "user_stats",
                    {
                        "user_id": user_id,
                        "user_tier": session.get("user_tier", "regular"),
                        "endpoint": "api_stats",
                        "access_frequency": "high",
                    },
                )
            except Exception:
                pass
        except Exception:
            pass

        # 2) Warm search suggestions for short seeds
        try:
            if search_engine and isinstance(seeds, list):
                for q in seeds:
                    try:
                        q_str = str(q or '').strip()
                        if len(q_str) < 2:
                            continue
                        sugg = search_engine.suggest_completions(user_id, q_str, limit=min(20, max(1, int(limit))))
                        payload = json.dumps({'q': q_str}, sort_keys=True, ensure_ascii=False)
                        h = hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]
                        key = f"api:search_suggest:{user_id}:{h}"
                        cache.set_dynamic(key, {'suggestions': sugg}, 'search_results', {'user_id': user_id, 'endpoint': 'api_search_suggestions'})
                    except Exception:
                        continue
        except Exception:
            pass

        return jsonify({"ok": True})
    except Exception:
        return jsonify({"ok": False}), 500

# API: הפעלת/ביטול חיבור קבוע
@app.route('/api/persistent_login', methods=['POST'])
@login_required
def api_persistent_login():
    try:
        db = get_db()
        user_id = session['user_id']
        payload = request.get_json(silent=True) or {}
        enable = bool(payload.get('enable'))

        resp = jsonify({'ok': True, 'enabled': enable})

        if enable:
            # צור טוקן ושמור ב-DB
            token = secrets.token_urlsafe(32)
            now = datetime.now(timezone.utc)
            expires_at = now + timedelta(days=PERSISTENT_LOGIN_DAYS)
            try:
                db.remember_tokens.create_index('token', unique=True)
                db.remember_tokens.create_index('expires_at', expireAfterSeconds=0)
            except Exception:
                pass
            db.remember_tokens.update_one(
                {'user_id': user_id},
                {'$set': {'user_id': user_id, 'token': token, 'updated_at': now, 'expires_at': expires_at}, '$setOnInsert': {'created_at': now}},
                upsert=True
            )
            resp.set_cookie(
                REMEMBER_COOKIE_NAME,
                token,
                max_age=PERSISTENT_LOGIN_DAYS * 24 * 3600,
                secure=True,
                httponly=True,
                samesite='Lax'
            )
        else:
            # נטרל: מחיקת טוקן וקוקי
            try:
                token = request.cookies.get(REMEMBER_COOKIE_NAME)
                if token:
                    db.remember_tokens.delete_one({'user_id': user_id, 'token': token})
            except Exception:
                pass
            resp.delete_cookie(REMEMBER_COOKIE_NAME)

        return resp
    except Exception:
        return jsonify({'ok': False, 'error': 'שגיאה לא צפויה'}), 500

@app.route('/api/ui_prefs/md_doc_theme', methods=['GET'])
@login_required
def api_md_doc_theme_state():
    """ערכת המסמך של הבקשה הזו: ``{ok, md_doc_theme, scope, name, found}`` — למסכים שמציגים את הבחירה ומשנים אותה.

    מודאל הערכות שבסרגל הניווט ותיבת "ערכת המסמך" בגלריית הערכות קוראים מכאן (``static/js/utils/md-doc-theme.js``),
    ולא מה-HTML של העמוד: המודאל נמצא בכל עמוד, ומצב שמרונדר לתוך ה-HTML היה צריך להיכנס למפתח הקאש ול-ETag של כל
    עמוד ששומר HTML (למשל ``files_cache_key`` ב-``files``) — אחרת אחרי שינוי הוא היה מוצג מעותק ישן. ההכרעה היא
    ``_resolve_md_doc_theme_token`` — זו ש-``/md/<id>`` עושה — ולכן התשובה היא מה שהמסמך יקבל במכשיר הזה.

    ``md_doc_theme`` — הטוקן, או ``null`` כשאין ערכת מסמך. ``scope`` — התחולה שהבחירה הבאה נשמרת בה (``global`` /
    ``device``, מה-cookie של התחולה). ``found`` — האם הערכה שהטוקן מצביע עליה קיימת: מצביע שנשאר אחרי שהערכה נמחקה
    (ב-cookie של מכשיר אחר, או ערכה ציבורית שכובתה) הוא ``false``, וכך המסך יכול לומר "כבר לא קיימת" ולא להציג אותה
    כפעילה. מסד שלא ענה ← ``503 database_unavailable``, ולא "אין ערכת מסמך": "לא ידוע" ו"ללא" לא נראים אותו דבר.
    """
    user_id = session['user_id']
    try:
        token, scope, user_doc = _resolve_md_doc_theme_token(user_id, strict=True)
        theme = _load_md_doc_theme(user_id, token, user_doc) if token else None
    except MdDocThemeUnavailable:
        return jsonify({'ok': False, 'error': 'database_unavailable'}), 503
    return jsonify({
        'ok': True,
        MD_DOC_THEME_PREF: token or None,
        'scope': scope,
        'name': theme['name'] if theme else None,
        'found': theme is not None,
    })


@app.route('/api/ui_prefs', methods=['POST'])
@_limiter_exempt()
@login_required
def api_ui_prefs():
    """שמירת העדפות UI: תומך בעדכונים חלקיים (font_scale/theme/editor ועוד).

    קלט JSON נתמך:
    - font_scale: float בין 0.85 ל-1.6 (אופציונלי)
    - theme: אחד מ-{"classic","ocean","high-contrast","dark","dim","rose-pine-dawn","nebula","custom"} (אופציונלי)
    - editor: "simple" | "codemirror" (אופציונלי)
    - files_compact_view: bool — תצוגה מצומצמת בעמוד הקבצים (אופציונלי)
    - md_doc_theme: ``custom:<id>`` / ``shared:<slug>`` / ``null`` — ערכת המסמך של ``/md/<id>``, עם
      ``md_doc_theme_scope`` ("global" / "device") כמו בגודל הטקסט בפתק. ערכה שלא קיימת ← 404, ומסד שלא ענה ← 503.
      במצב "global" התשובה מחזירה את מה שנקרא מהמסד אחרי הכתיבה (אופציונלי)
    - first_steps_hidden: bool — נשמר כמו שנשלח. ``True`` מסתיר את הצ'קליסט "צעדים ראשונים"
      בדשבורד; ``False`` הוא "הצג שוב": הוא מוחק גם את הנעילה, והכרטיס מוצג עד שמסתירים אותו
      שוב, גם כשכל הצעדים בוצעו (``asked_to_see_again`` ב-``webapp/first_steps.py``) (אופציונלי)

    **מפתח שאינו מטופל כאן במפורש מוחזר 200 ואינו נשמר.** זה אינו רעיוני:
    ``smooth_scroll`` נשלח מהלקוח עד היום ומעולם לא הגיע למסד, כמתועד ב-
    ``docs/webapp/smooth-scrolling.rst``. מפתח חדש דורש בלוק משלו כאן.
    """
    try:
        payload = request.get_json(silent=True) or {}

        db = get_db()
        user_id = session['user_id']
        now_utc = datetime.now(timezone.utc)

        update_fields: Dict[str, Any] = {'updated_at': now_utc}
        # שדות למחיקה (``$unset``). היום רק הנעילה של הצ'קליסט "צעדים ראשונים", ש"הצג שוב" מוחק.
        unset_fields: Dict[str, str] = {}
        resp_payload: Dict[str, Any] = {'ok': True}
        # ערכה שהוחלה במצב ``device``: נרשמת במסמך המשתמש רק אחרי שכל הקלט עבר (למטה).
        device_theme_applied = False
        # נשמור ערכים בטוחים בלבד עבור קובצי cookie
        font_scale_cookie_value: Optional[str] = None
        theme_cookie_value: Optional[str] = None
        theme_scope_cookie_value: Optional[str] = None
        theme_scope: Optional[str] = None
        note_fonts_cookie_value: Optional[str] = None
        note_fonts_scope_cookie_value: Optional[str] = None
        note_fonts_scope: Optional[str] = None
        note_font_size_cookie_value: Optional[str] = None
        note_font_size_scope_cookie_value: Optional[str] = None
        note_font_size_scope: Optional[str] = None
        md_doc_theme_cookie_value: Optional[str] = None
        md_doc_theme_scope_cookie_value: Optional[str] = None
        md_doc_theme_scope: Optional[str] = None
        # ערכת מסמך שנכתבה למסד — נקראת בחזרה אחרי הכתיבה (למטה), והתשובה מדווחת את מה שנשמר.
        md_doc_theme_written_to_db = False

        # עדכון גודל גופן במידת הצורך
        if 'font_scale' in payload:
            try:
                font_scale = float(payload.get('font_scale'))
                if font_scale < 0.85:
                    font_scale = 0.85
                if font_scale > 1.6:
                    font_scale = 1.6
                update_fields['ui_prefs.font_scale'] = font_scale
                resp_payload['font_scale'] = font_scale
                font_scale_cookie_value = f"{font_scale:.2f}"
            except Exception:
                return jsonify({'ok': False, 'error': 'font_scale must be a number'}), 400

        # עדכון ערכת צבעים במידת הצורך
        if 'theme_scope' in payload:
            theme_scope = _normalize_theme_scope(payload.get('theme_scope'))
            theme_scope_cookie_value = (
                THEME_SCOPE_DEVICE if theme_scope == THEME_SCOPE_DEVICE else THEME_SCOPE_GLOBAL
            )

        if 'theme' in payload:
            theme = (payload.get('theme') or '').strip().lower()
            # 'custom' זמין לכל משתמש מחובר, רק אם קיימת ערכה פעילה ב-DB.
            if theme == 'custom':
                try:
                    ct = get_custom_theme(user_id)
                    if not (isinstance(ct, dict) and ct.get('is_active')):
                        return jsonify({'ok': False, 'error': 'custom_theme_not_active'}), 400
                except Exception:
                    return jsonify({'ok': False, 'error': 'custom_theme_not_active'}), 400

            if theme in ALLOWED_UI_THEMES:
                resolved_scope = (
                    THEME_SCOPE_DEVICE if theme_scope == THEME_SCOPE_DEVICE else THEME_SCOPE_GLOBAL
                )
                if resolved_scope != THEME_SCOPE_DEVICE:
                    update_fields['ui_prefs.theme'] = theme
                else:
                    device_theme_applied = True
                resp_payload['theme'] = theme
                theme_cookie_value = theme
                theme_scope_cookie_value = resolved_scope

        # ─── גופן הפתקים ───────────────────────────────────────────────
        # אותה סמנטיקה בדיוק כמו הערכה: התחולה נקראת **לפני** הערך, כי
        # היא זו שמכריעה אם הערך נכתב ל-DB או נשאר על המכשיר.
        if 'note_fonts_scope' in payload:
            note_fonts_scope = _normalize_theme_scope(payload.get('note_fonts_scope'))
            note_fonts_scope_cookie_value = note_fonts_scope

        if 'note_fonts' in payload:
            incoming = payload.get('note_fonts')
            if not isinstance(incoming, dict):
                return jsonify({'ok': False, 'error': 'note_fonts must be an object'}), 400

            # **קלט לא תקין נדחה, לא מומר.** ``bool("false")`` הוא ``True``,
            # ומפתח עם טעות הקלדה היה נבלע ומחזיר 200 בלי שדבר ישתנה —
            # שתי דרכים שונות לומר למשתמש שנשמר משהו שלא נשמר.
            for key in incoming:
                if key not in NOTE_FONT_SURFACES:
                    return jsonify({
                        'ok': False,
                        'error': f'note_fonts: unknown surface {key!r}',
                    }), 400
            for key, value in incoming.items():
                # ``isinstance(value, bool)`` ולא ``int``: ב-Python ``True``
                # **הוא** ``int``, ולכן בדיקת ``int`` הייתה מקבלת ``1``.
                if not isinstance(value, bool):
                    return jsonify({
                        'ok': False,
                        'error': f'note_fonts.{key} must be a boolean',
                    }), 400

            # **כתיבה לכל שדה בנפרד, ולא של תת-המסמך כולו.** לפי תיעוד
            # MongoDB, ``$set`` על ``ui_prefs.note_fonts`` **מחליף את כל
            # המסמך המקונן** ומוחק את השדות השכנים — ולכן שתי בקשות חופפות
            # על שני משטחים שונים היו מבטלות זו את זו. נתיב מנוקד נוגע
            # בשדה אחד בלבד, ו-``$set`` יוצר את הנתיב אם אינו קיים.
            resolved_scope = (
                THEME_SCOPE_DEVICE
                if note_fonts_scope == THEME_SCOPE_DEVICE
                else THEME_SCOPE_GLOBAL
            )
            try:
                base_doc = db.users.find_one(
                    {'user_id': user_id}, {'ui_prefs.note_fonts': 1}
                ) or {}
            except Exception:
                base_doc = {}
            # ההבחנה בין "השדה חסר" ל"השדה קיים ושווה ``null``" חיונית:
            # שניהם נראים כמו ``None`` ב-Python, אבל מונגו מתייחס אליהם
            # הפוך — נתיב חסר נבנה, ו-``null`` נדחה.
            _prefs = base_doc.get('ui_prefs')
            _has_key = isinstance(_prefs, dict) and 'note_fonts' in _prefs
            stored_is_malformed = _has_key and not isinstance(_prefs['note_fonts'], dict)
            current, _ = _resolve_note_fonts(user_id, base_doc)

            merged = {
                name: (incoming[name] if name in incoming else current[name])
                for name in NOTE_FONT_SURFACES
            }

            if resolved_scope != THEME_SCOPE_DEVICE:
                # **``$set`` מנוקד דורש שההורה יהיה אובייקט.** נמדד מול
                # mongod 7.0.14: מחרוזת, מספר, רשימה, ``null`` או בוליאני
                # במקום ``ui_prefs.note_fonts`` מחזירים ``WriteError`` 28
                # (``Cannot create field 'md' in element ...``), הראוט
                # מחזיר 500, והמשתמש נתקע בלי יכולת לשנות גופן לעולם.
                # שדה חסר לגמרי דווקא **כן** עובד — ``$set`` בונה את הנתיב.
                #
                # כשההורה פגום אין שדות שכנים לשמר, ולכן כתיבת האובייקט
                # השלם היא הסמנטיקה הנכונה — לא ויתור על האטומיות. בכל
                # מקרה אחר נשארת הכתיבה לכל שדה בנפרד, שהיא זו שמונעת
                # דריסה בין שתי בקשות חופפות על משטחים שונים.
                if stored_is_malformed:
                    update_fields['ui_prefs.note_fonts'] = merged
                else:
                    for name, value in incoming.items():
                        update_fields[f'ui_prefs.note_fonts.{name}'] = value
            resp_payload['note_fonts'] = merged
            note_fonts_cookie_value = _encode_note_fonts(merged)
            note_fonts_scope_cookie_value = resolved_scope

        # ─── גודל הטקסט בפתק ───────────────────────────────────────────
        # אותה סמנטיקה, ובורר תחולה **נפרד**: המשתמש ביקש להחזיק גודל
        # שונה בטאבלט בלי לגעת בבחירת כתב היד.
        if 'note_font_size_scope' in payload:
            note_font_size_scope = _normalize_theme_scope(payload.get('note_font_size_scope'))
            note_font_size_scope_cookie_value = note_font_size_scope

        if 'note_font_size' in payload:
            # **הערך נדחה ולא מומר.** טוקן לא מוכר שהיה נשמר כמות שהוא
            # אינו מוחל בדפדפן (ההחלה מאמתת מול המפה), ולכן המשתמש היה
            # מקבל 200 ורואה שהגודל לא השתנה — 'נשמר' על משהו שלא נשמר.
            # ``_decode_note_font_size`` בודקת קודם טיפוס: הערך מגיע מגוף
            # JSON, ויכול להיות מספר, רשימה או ``null``.
            size_value = _decode_note_font_size(payload.get('note_font_size'))
            if size_value is None:
                return jsonify({
                    'ok': False,
                    'error': 'note_font_size must be one of %s' % (
                        ', '.join(NOTE_FONT_SIZE_VALUES),
                    ),
                }), 400

            resolved_size_scope = (
                THEME_SCOPE_DEVICE
                if note_font_size_scope == THEME_SCOPE_DEVICE
                else THEME_SCOPE_GLOBAL
            )
            # שדה יחיד ולא תת-מסמך, ולכן אין כאן את סיבוך המיזוג שיש
            # אצל השכן: אין שדות שכנים שכתיבה מלאה הייתה מוחקת.
            if resolved_size_scope != THEME_SCOPE_DEVICE:
                update_fields['ui_prefs.note_font_size'] = size_value
            resp_payload['note_font_size'] = size_value
            note_font_size_cookie_value = size_value
            note_font_size_scope_cookie_value = resolved_size_scope

        # ─── ערכת המסמך ────────────────────────────────────────────────
        # אותה סמנטיקה ואותו בורר תחולה נפרד. הערך: ``custom:<id>``, ``shared:<slug>``, או ``null`` לכיבוי.
        # ערכה שלא קיימת נדחית ולא נשמרת: מצביע לערכה שאין היה נשמר ב-200, והמסמך היה ממשיך בערכת הממשק בלי הסבר.
        if 'md_doc_theme_scope' in payload:
            md_doc_theme_scope = _normalize_theme_scope(payload.get('md_doc_theme_scope'))
            md_doc_theme_scope_cookie_value = md_doc_theme_scope

        if MD_DOC_THEME_PREF in payload:
            raw_doc_theme = payload.get(MD_DOC_THEME_PREF)
            if raw_doc_theme is None:
                doc_theme_token = ""
            else:
                # ``MD_DOC_THEME_DEVICE_OFF`` הוא ערך פנימי של ה-cookie ולא קלט: כיבוי נשלח כ-``null``.
                doc_theme_token = _decode_md_doc_theme(raw_doc_theme)
                if not doc_theme_token:
                    return jsonify({
                        'ok': False,
                        'error': f'{MD_DOC_THEME_PREF} must be custom:<id>, shared:<slug> or null',
                    }), 400
                try:
                    doc_theme_found = _load_md_doc_theme(user_id, doc_theme_token, None) is not None
                except MdDocThemeUnavailable:
                    return jsonify({'ok': False, 'error': 'database_unavailable'}), 503
                if not doc_theme_found:
                    return jsonify({'ok': False, 'error': 'md_doc_theme_not_found'}), 404

            resolved_doc_scope = (
                THEME_SCOPE_DEVICE if md_doc_theme_scope == THEME_SCOPE_DEVICE else THEME_SCOPE_GLOBAL
            )
            if resolved_doc_scope != THEME_SCOPE_DEVICE:
                # שדה יחיד בנתיב מנוקד, כמו גודל הטקסט. כיבוי מוחק את השדה, כי "חסר" הוא "אין ערכת מסמך".
                if doc_theme_token:
                    update_fields[f'ui_prefs.{MD_DOC_THEME_PREF}'] = doc_theme_token
                else:
                    unset_fields[f'ui_prefs.{MD_DOC_THEME_PREF}'] = ''
                md_doc_theme_written_to_db = True
            resp_payload[MD_DOC_THEME_PREF] = doc_theme_token or None
            md_doc_theme_cookie_value = doc_theme_token or MD_DOC_THEME_DEVICE_OFF
            md_doc_theme_scope_cookie_value = resolved_doc_scope

        # עדכון סוג העורך במידת הצורך (שיקוף גם ל-session)
        if 'editor' in payload:
            editor_type = (payload.get('editor') or '').strip().lower()
            if editor_type in {'simple', 'codemirror'}:
                update_fields['ui_prefs.editor'] = editor_type
                session['preferred_editor'] = editor_type
                resp_payload['editor'] = editor_type

        # התצוגה המצומצמת בעמוד הקבצים.
        #
        # **מפתח שאינו מטופל כאן במפורש מקבל 200 ואינו נשמר.** זה כבר קרה:
        # ``docs/webapp/smooth-scrolling.rst`` מתעד ש-``smooth_scroll`` נשלח
        # מהלקוח עד היום, האנדפוינט הזה מתעלם ממנו, והשרת מעולם לא שמר אותו.
        # לכן הבלוק הזה קיים, ולכן ערך פגום נדחה ולא מומר.
        if FILES_COMPACT_VIEW_PREF in payload:
            compact_value = payload.get(FILES_COMPACT_VIEW_PREF)
            # ``isinstance(..., bool)`` ולא ``int``: ב-Python ``True`` **הוא**
            # ``int``, ולכן בדיקת ``int`` הייתה מקבלת ``1``. וגם לא המרה
            # שקטה — ``bool("false")`` הוא ``True``, כלומר הערך היה מדליק את
            # המצב דווקא כשהוא אומר את ההפך.
            if not isinstance(compact_value, bool):
                return jsonify({
                    'ok': False,
                    'error': f'{FILES_COMPACT_VIEW_PREF} must be a boolean',
                }), 400
            # ``$set`` בנתיב מנוקד ולא על ``ui_prefs`` כולו, כדי לא לדרוס
            # העדפות שכנות שנכתבו בבקשה חופפת.
            update_fields[f'ui_prefs.{FILES_COMPACT_VIEW_PREF}'] = compact_value
            resp_payload[FILES_COMPACT_VIEW_PREF] = compact_value

        # הצ'קליסט "צעדים ראשונים" בדשבורד: "הבנתי, להסתיר" שולח ``True``, ו"הצג שוב" בהגדרות
        # שולח ``False``. הערך נשמר כמו שנשלח, כי ``False`` הוא הבקשה עצמה: המשתמש ביקש לראות את
        # הכרטיס, ולכן הוא מוצג עד שמסתירים אותו שוב, גם כשכל הצעדים בוצעו
        # (``first_steps.asked_to_see_again``). "הצג שוב" מוחק גם את הנעילה, ולכן הבדיקות רצות שוב
        # בטעינה הבאה של הדשבורד. ערך שאינו בוליאני נדחה, מאותה סיבה כמו התצוגה המצומצמת.
        if first_steps.HIDDEN_PREF in payload:
            hidden_value = payload.get(first_steps.HIDDEN_PREF)
            if not isinstance(hidden_value, bool):
                return jsonify({
                    'ok': False,
                    'error': f'{first_steps.HIDDEN_PREF} must be a boolean',
                }), 400
            update_fields[f'ui_prefs.{first_steps.HIDDEN_PREF}'] = hidden_value
            if not hidden_value:
                unset_fields[f'ui_prefs.{first_steps.DONE_PREF}'] = ''
            resp_payload[first_steps.HIDDEN_PREF] = hidden_value

        needs_db_update = len(update_fields) > 1 or bool(unset_fields)  # יותר מ-updated_at, או מחיקה
        # **כל ערך cookie חדש חייב להיכנס לרשימה הזו.** היא השומר שמחליט
        # אם בכלל נבנית תגובה עם קוקיז; ערך שנשכח כאן נכתב, עובר ולידציה,
        # ואז נזרק בשקט בחזרה המוקדמת שלמטה — התגובה 200 והקוקי לא נשלח.
        # זה בדיוק מה שקרה ל-``ui_note_fonts`` במצב ``device``, שאינו
        # כותב ל-DB ולכן ``needs_db_update`` לא כיסה אותו.
        needs_cookie_update = any(
            v is not None
            for v in (
                font_scale_cookie_value,
                theme_cookie_value,
                theme_scope_cookie_value,
                note_fonts_cookie_value,
                note_fonts_scope_cookie_value,
                note_font_size_cookie_value,
                note_font_size_scope_cookie_value,
                md_doc_theme_cookie_value,
                md_doc_theme_scope_cookie_value,
            )
        )

        # אם לא התקבל אף שדה עדכני ואין צורך בקוקיז – אין מה לעדכן
        if not needs_db_update and not needs_cookie_update:
            return jsonify({'ok': True})

        if needs_db_update:
            update_doc: Dict[str, Any] = {
                '$set': update_fields,
                '$setOnInsert': {'created_at': datetime.now(timezone.utc)},
            }
            if unset_fields:
                update_doc['$unset'] = unset_fields
            db.users.update_one({'user_id': user_id}, update_doc, upsert=True)

        if md_doc_theme_written_to_db:
            # קוראים את מה שנשמר ולא מהדהדים את הבקשה: התשובה היא מה שהמסמך יקבל בטעינה הבאה.
            saved_doc = db.users.find_one({'user_id': user_id}, {f'ui_prefs.{MD_DOC_THEME_PREF}': 1}) or {}
            saved_prefs = saved_doc.get('ui_prefs')
            saved_token = _decode_md_doc_theme(
                saved_prefs.get(MD_DOC_THEME_PREF) if isinstance(saved_prefs, dict) else None
            ) or None
            if saved_token != resp_payload.get(MD_DOC_THEME_PREF):
                logger.warning("api_ui_prefs: md_doc_theme was not saved (stored %r)", saved_token)
                return jsonify({'ok': False, 'error': 'md_doc_theme_not_saved'}), 500
            resp_payload[MD_DOC_THEME_PREF] = saved_token

        if device_theme_applied:
            # בחירה "רק במכשיר הזה" לא נכתבת למסד, אבל לצ'קליסט היא בחירה לכל המכשירים.
            first_steps.record_device_theme_choice(db, user_id)

        # עדכון קוקיז רק עבור שדות שסופקו
        resp = jsonify(resp_payload)
        try:
            # CodeQL hardening: לא מאפשרים ערכי Cookie עם תווי שליטה/תווים אסורים
            if font_scale_cookie_value is not None:
                # ערך צפוי אחרי format: "0.85".."1.60"
                if not re.fullmatch(r"[0-9]\.[0-9]{2}", str(font_scale_cookie_value)):
                    font_scale_cookie_value = None
            if theme_cookie_value is not None:
                # ערכים מתוך ALLOWED_UI_THEMES בלבד, אבל נחזק גם כאן כדי ש-CodeQL יזהה ולידציה
                if not re.fullmatch(r"[a-z0-9-]{1,32}", str(theme_cookie_value)):
                    theme_cookie_value = None
            if theme_scope_cookie_value is not None:
                if theme_scope_cookie_value not in _THEME_SCOPE_VALUES:
                    theme_scope_cookie_value = None
            if note_fonts_cookie_value is not None:
                # ערך צפוי: מחרוזת ביטים באורך מספר המשטחים
                if not _NOTE_FONTS_COOKIE_RE.fullmatch(str(note_fonts_cookie_value)):
                    note_fonts_cookie_value = None
            if note_fonts_scope_cookie_value is not None:
                if note_fonts_scope_cookie_value not in _THEME_SCOPE_VALUES:
                    note_fonts_scope_cookie_value = None
            if note_font_size_cookie_value is not None:
                # ``[a-z]`` ולא בדיקת חברות בלבד, כדי ש-CodeQL יראה ולידציה
                # על הערך שנכנס ל-cookie — בדיוק כמו ``theme`` שמעל.
                if not re.fullmatch(r"[a-z]{1,16}", str(note_font_size_cookie_value)):
                    note_font_size_cookie_value = None
                elif note_font_size_cookie_value not in NOTE_FONT_SIZE_VALUES:
                    note_font_size_cookie_value = None
            if note_font_size_scope_cookie_value is not None:
                if note_font_size_scope_cookie_value not in _THEME_SCOPE_VALUES:
                    note_font_size_scope_cookie_value = None
            if md_doc_theme_cookie_value is not None:
                # אותה צורה כמו ``_decode_md_doc_theme``, כדי ש-CodeQL יראה ולידציה על הערך שנכנס ל-cookie.
                if not re.fullmatch(r"(?:custom|shared):[a-z0-9][a-z0-9_-]{1,63}|none", str(md_doc_theme_cookie_value)):
                    md_doc_theme_cookie_value = None
            if md_doc_theme_scope_cookie_value is not None:
                if md_doc_theme_scope_cookie_value not in _THEME_SCOPE_VALUES:
                    md_doc_theme_scope_cookie_value = None

            if font_scale_cookie_value is not None:
                resp.set_cookie(
                    'ui_font_scale',
                    font_scale_cookie_value,
                    max_age=365*24*3600,
                    samesite='Lax',
                    secure=True,
                    httponly=True,
                )
            if theme_cookie_value is not None:
                resp.set_cookie(
                    'ui_theme',
                    theme_cookie_value,
                    max_age=365*24*3600,
                    samesite='Lax',
                    secure=True,
                    httponly=True,
                )
            if theme_scope_cookie_value is not None:
                scope_value = THEME_SCOPE_DEVICE if theme_scope_cookie_value == THEME_SCOPE_DEVICE else THEME_SCOPE_GLOBAL
                resp.set_cookie(
                    'ui_theme_scope',
                    scope_value,
                    max_age=365*24*3600,
                    samesite='Lax',
                    secure=True,
                    httponly=True,
                )
            if note_fonts_cookie_value is not None:
                resp.set_cookie(
                    'ui_note_fonts',
                    note_fonts_cookie_value,
                    max_age=365*24*3600,
                    samesite='Lax',
                    secure=True,
                    httponly=True,
                )
            if note_fonts_scope_cookie_value is not None:
                nf_scope_value = (
                    THEME_SCOPE_DEVICE
                    if note_fonts_scope_cookie_value == THEME_SCOPE_DEVICE
                    else THEME_SCOPE_GLOBAL
                )
                resp.set_cookie(
                    'ui_note_fonts_scope',
                    nf_scope_value,
                    max_age=365*24*3600,
                    samesite='Lax',
                    secure=True,
                    httponly=True,
                )
            if note_font_size_cookie_value is not None:
                resp.set_cookie(
                    'ui_note_font_size',
                    note_font_size_cookie_value,
                    max_age=365*24*3600,
                    samesite='Lax',
                    secure=True,
                    httponly=True,
                )
            if note_font_size_scope_cookie_value is not None:
                nfs_scope_value = (
                    THEME_SCOPE_DEVICE
                    if note_font_size_scope_cookie_value == THEME_SCOPE_DEVICE
                    else THEME_SCOPE_GLOBAL
                )
                resp.set_cookie(
                    'ui_note_font_size_scope',
                    nfs_scope_value,
                    max_age=365*24*3600,
                    samesite='Lax',
                    secure=True,
                    httponly=True,
                )
            if md_doc_theme_cookie_value is not None:
                resp.set_cookie(
                    MD_DOC_THEME_COOKIE,
                    md_doc_theme_cookie_value,
                    max_age=365*24*3600,
                    samesite='Lax',
                    secure=True,
                    httponly=True,
                )
            if md_doc_theme_scope_cookie_value is not None:
                dt_scope_value = (
                    THEME_SCOPE_DEVICE
                    if md_doc_theme_scope_cookie_value == THEME_SCOPE_DEVICE
                    else THEME_SCOPE_GLOBAL
                )
                resp.set_cookie(
                    MD_DOC_THEME_SCOPE_COOKIE,
                    dt_scope_value,
                    max_age=365*24*3600,
                    samesite='Lax',
                    secure=True,
                    httponly=True,
                )
        except Exception:
            pass
        return resp
    except Exception:
        return jsonify({'ok': False, 'error': 'שגיאה לא צפויה'}), 500


#
# NOTE:
# ה-API של Themes הועבר במלואו ל-`webapp/themes_api.py` (Blueprint),
# כדי לא להשאיר לוגיקה מפוצלת בתוך `app.py`.
#


@app.route('/api/config/radar', methods=['GET'])
@login_required
def api_config_radar():
    """מאחד את קבצי הקונפיגורציה הקריטיים למסך Config Radar."""
    user_id = session.get('user_id')
    try:
        user_id_int = int(user_id) if user_id is not None else None
    except Exception:
        user_id_int = None
    if not user_id_int or not is_admin(user_id_int):
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    try:
        snapshot = build_config_radar_snapshot()
        return jsonify(snapshot)
    except Exception:
        logger.exception("config_radar_snapshot_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


def _require_admin_user() -> Optional[int]:
    user_id = session.get('user_id')
    try:
        user_id_int = int(user_id) if user_id is not None else None
    except Exception:
        user_id_int = None
    if not user_id_int or not is_admin(user_id_int):
        return None
    return user_id_int


@app.route('/api/observability/drills/scenarios', methods=['GET'])
@login_required
def api_observability_drills_scenarios():
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    try:
        from services import drill_service  # type: ignore

        return jsonify({'ok': True, 'scenarios': drill_service.list_scenarios()})
    except Exception:
        logger.exception("drills_list_scenarios_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


@app.route('/api/observability/drills/run', methods=['POST'])
@login_required
def api_observability_drills_run():
    user_id = _require_admin_user()
    if not user_id:
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    payload = request.get_json(silent=True) or {}
    scenario_id = str(payload.get('scenario_id') or '').strip()
    if not scenario_id:
        return jsonify({'ok': False, 'error': 'missing_scenario_id'}), 400
    try:
        from services import drill_service  # type: ignore

        result = drill_service.run_drill_scenario(scenario_id, requested_by=str(user_id))
        return jsonify(
            {
                'ok': True,
                'drill_id': result.drill_id,
                'scenario_id': result.scenario_id,
                'alert': result.alert,
                'pipeline': result.pipeline,
                'telegram_sent': bool(result.telegram_sent),
            }
        )
    except Exception as exc:
        # Map known errors to clearer codes
        try:
            from services.drill_service import DrillDisabledError, DrillScenarioNotFoundError  # type: ignore

            if isinstance(exc, DrillDisabledError):
                return jsonify({'ok': False, 'error': 'drill_disabled'}), 503
            if isinstance(exc, DrillScenarioNotFoundError):
                return jsonify({'ok': False, 'error': 'unknown_scenario'}), 400
        except Exception:
            pass
        logger.exception("drills_run_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


@app.route('/api/observability/drills/history', methods=['GET'])
@login_required
def api_observability_drills_history():
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    try:
        try:
            limit = int(request.args.get('limit', 25))
        except Exception:
            limit = 25
        limit = max(1, min(200, limit))
        from monitoring.drills_storage import list_drills  # type: ignore

        drills = list_drills(limit=limit) or []
        return jsonify({'ok': True, 'drills': drills, 'total': len(drills)})
    except Exception:
        logger.exception("drills_history_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


@app.route('/api/observability/drills/history/<drill_id>', methods=['GET'])
@login_required
def api_observability_drills_history_details(drill_id: str):
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    key = str(drill_id or '').strip()
    if not key:
        return jsonify({'ok': False, 'error': 'missing_drill_id'}), 400
    try:
        from monitoring.drills_storage import get_drill  # type: ignore

        doc = get_drill(key)
        if not doc:
            return jsonify({'ok': False, 'error': 'not_found'}), 404
        return jsonify({'ok': True, 'drill': doc})
    except Exception:
        logger.exception("drills_history_details_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


@app.route('/api/observability/alerts', methods=['GET'])
@login_required
def api_observability_alerts():
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    try:
        # Support no_cache parameter to force fresh data (bypass cache)
        no_cache_param = (request.args.get('no_cache') or request.args.get('nc') or '').strip().lower()
        if no_cache_param in ('1', 'true', 'yes'):
            # Invalidate alerts cache before fetching
            observability_service._invalidate_alert_cache()

        start_dt, end_dt = _resolve_time_window(default_hours=24)
        page, per_page = _parse_pagination()
        severity = request.args.get('severity') or None
        if severity and severity.lower() in {'all', 'any'}:
            severity = None
        alert_type = request.args.get('alert_type') or None
        if alert_type and alert_type.lower() in {'all', 'any'}:
            alert_type = None
        endpoint = request.args.get('endpoint') or None
        search = request.args.get('search') or request.args.get('q') or None
        data = _run_observability_blocking(
            observability_service.fetch_alerts,
            start_dt=start_dt,
            end_dt=end_dt,
            severity=severity,
            alert_type=alert_type,
            endpoint=endpoint,
            search=search,
            page=page,
            per_page=per_page,
        )
        data['ok'] = True
        return jsonify(data)
    except ValueError as exc:
        logger.warning("observability_alerts_bad_request: %s", exc)
        return jsonify({'ok': False, 'error': 'bad_request'}), 400
    except Exception:
        logger.exception("observability_alerts_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


# ==========================================
# Alert Tags Routes
# ==========================================


@app.route('/api/observability/alerts/<alert_uid>/tags', methods=['GET'])
@login_required
def api_get_alert_tags(alert_uid: str):
    """שליפת תגיות להתראה."""
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    result = observability_service.get_alert_tags(alert_uid)
    status = 200 if result.get("ok") else 400
    return jsonify(result), status


@app.route('/api/observability/alerts/<alert_uid>/tags', methods=['POST'])
@login_required
def api_set_alert_tags(alert_uid: str):
    """עדכון כל התגיות להתראה."""
    user_id = _require_admin_user()
    if not user_id:
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    data = request.get_json(silent=True) or {}
    result = observability_service.set_alert_tags(
        alert_uid=alert_uid,
        alert_timestamp=data.get("alert_timestamp", ""),
        tags=data.get("tags"),
        user_id=user_id,
    )
    status = 200 if result.get("ok") else 400
    return jsonify(result), status


@app.route('/api/observability/alerts/<alert_uid>/tags/add', methods=['POST'])
@login_required
def api_add_alert_tag(alert_uid: str):
    """הוספת תגית בודדת."""
    user_id = _require_admin_user()
    if not user_id:
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    data = request.get_json(silent=True) or {}
    result = observability_service.add_alert_tag(
        alert_uid=alert_uid,
        alert_timestamp=data.get("alert_timestamp", ""),
        tag=data.get("tag", ""),
        user_id=user_id,
    )
    status = 200 if result.get("ok") else 400
    return jsonify(result), status


@app.route('/api/observability/alerts/<alert_uid>/tags/<tag>', methods=['DELETE'])
@login_required
def api_remove_alert_tag(alert_uid: str, tag: str):
    """הסרת תגית."""
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    result = observability_service.remove_alert_tag(alert_uid=alert_uid, tag=tag)
    status = 200 if result.get("ok") else 400
    return jsonify(result), status


@app.route('/api/observability/tags/suggest', methods=['GET'])
@login_required
def api_suggest_tags():
    """הצעות תגיות (Autocomplete)."""
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    prefix = request.args.get("q", "")
    try:
        limit = int(request.args.get("limit", 20))
    except Exception:
        limit = 20
    limit = max(1, min(50, limit))
    result = observability_service.suggest_tags(prefix, limit)
    return jsonify(result)


@app.route('/api/observability/tags/popular', methods=['GET'])
@login_required
def api_popular_tags():
    """תגיות פופולריות."""
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    try:
        limit = int(request.args.get("limit", 50))
    except Exception:
        limit = 50
    limit = max(1, min(100, limit))
    result = observability_service.get_popular_tags(limit)
    return jsonify(result)


@app.route('/api/observability/alerts/global-tags', methods=['POST'])
@login_required
def api_set_global_alert_tags():
    """שמירת תגיות גלובליות לסוג התראה."""
    user_id = _require_admin_user()
    if not user_id:
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    data = request.get_json(silent=True) or {}
    # DEBUG: Log incoming request data
    logger.info(
        "🔍 api_set_global_alert_tags - data=%r, alert_name=%r, tags=%r (type=%s)",
        data, data.get("alert_name"), data.get("tags"), type(data.get("tags")).__name__
    )
    result = observability_service.set_global_alert_tags(
        alert_name=data.get("alert_name", ""),
        tags=data.get("tags"),
        user_id=user_id,
    )
    logger.info("🔍 api_set_global_alert_tags - result=%r", result)
    status = 200 if result.get("ok") else 400
    return jsonify(result), status


@app.route('/api/observability/alerts/signature-tags', methods=['POST'])
@login_required
def api_set_signature_alert_tags():
    """שמירת תגיות לפי חתימת שגיאה (לתיוג שגיאה ספציפית שחוזרת)."""
    user_id = _require_admin_user()
    if not user_id:
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    data = request.get_json(silent=True) or {}
    logger.info(
        "🔍 api_set_signature_alert_tags - data=%r, error_signature=%r, tags=%r (type=%s)",
        data, data.get("error_signature"), data.get("tags"), type(data.get("tags")).__name__
    )
    result = observability_service.set_signature_alert_tags(
        error_signature=data.get("error_signature", ""),
        tags=data.get("tags"),
        user_id=user_id,
    )
    logger.info("🔍 api_set_signature_alert_tags - result=%r", result)
    status = 200 if result.get("ok") else 400
    return jsonify(result), status


@app.route('/api/observability/tags/debug', methods=['GET'])
@login_required
def api_debug_tags():
    """Debug endpoint to see stored global tags, signature tags, and alert names."""
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    try:
        from monitoring import alert_tags_storage
        coll = alert_tags_storage._get_collection()
        if coll is None:
            return jsonify({'ok': False, 'error': 'db_not_available'})

        # Get all global tags (documents with alert_type_name)
        global_tags = list(coll.find(
            {"alert_type_name": {"$exists": True}},
            {"_id": 0, "alert_type_name": 1, "tags": 1}
        ).limit(50))

        # Get all signature tags (documents with error_signature)
        signature_tags = list(coll.find(
            {"error_signature": {"$exists": True}},
            {"_id": 0, "error_signature": 1, "tags": 1}
        ).limit(50))

        # Get all instance tags (documents with alert_uid)
        instance_tags = list(coll.find(
            {"alert_uid": {"$exists": True}},
            {"_id": 0, "alert_uid": 1, "tags": 1}
        ).limit(50))

        # Get sample alert_types from recent alerts
        # fetch_alerts requires start_dt and end_dt, doesn't support limit
        from monitoring import alerts_storage
        end_time = datetime.now(timezone.utc)
        start_time = end_time - timedelta(days=1)
        all_recent_alerts, _ = alerts_storage.fetch_alerts(
            start_dt=start_time,
            end_dt=end_time,
        )
        recent_alerts = all_recent_alerts[:20]
        alert_types_in_alerts = list(set(
            a.get("alert_type") or a.get("name") or "unknown"
            for a in recent_alerts
        ))

        return jsonify({
            'ok': True,
            'global_tags': global_tags,
            'signature_tags': signature_tags,
            'instance_tags': instance_tags,
            'alert_types_in_alerts': alert_types_in_alerts[:10],
        })
    except Exception as e:
        logger.exception("debug_tags_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


@app.route('/api/observability/alerts-by-type', methods=['GET'])
@login_required
def api_observability_alerts_by_type():
    """Return specific alerts for a given alert_type (e.g., sentry_issue)."""
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403

    alert_type = request.args.get('alert_type', '').strip().lower()
    if not alert_type:
        return jsonify({'ok': False, 'error': 'missing_alert_type'}), 400

    try:
        limit = int(request.args.get('limit') or 100)
    except Exception:
        limit = 100
    limit = max(1, min(500, limit))

    try:
        from monitoring import alerts_storage

        rows = alerts_storage.fetch_alerts_by_type(
            alert_type=alert_type,
            limit=limit,
            include_details=True,
        )

        # Build Sentry links for alerts without permalink
        from alert_forwarder import _build_sentry_link

        for row in rows:
            if not row.get('sentry_permalink'):
                row['sentry_link'] = _build_sentry_link(
                    direct_url=None,
                    request_id=None,
                    error_signature=row.get('error_signature'),
                )
            else:
                row['sentry_link'] = row.get('sentry_permalink')

            # Format timestamp
            ts_dt = row.get('ts_dt')
            if ts_dt:
                try:
                    row['ts_iso'] = ts_dt.isoformat()
                except Exception:
                    pass
            # Ensure JSON-safe payload
            row.pop('ts_dt', None)

        return jsonify(
            {
                'ok': True,
                'alert_type': alert_type,
                'count': len(rows),
                'alerts': rows,
            }
        )
    except Exception:
        logger.exception("alerts_by_type_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


@app.route('/api/observability/coverage', methods=['GET'])
@login_required
def api_observability_coverage():
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    try:
        start_dt, end_dt = _resolve_time_window(default_hours=24)
        try:
            min_count = int(request.args.get('min_count') or 1)
        except Exception:
            min_count = 1
        min_count = max(1, min(10_000, min_count))
        payload = _run_observability_blocking(
            observability_service.build_coverage_report,
            start_dt=start_dt,
            end_dt=end_dt,
            min_count=min_count,
        )
        payload['ok'] = True
        return jsonify(payload)
    except ValueError as exc:
        logger.warning("observability_coverage_bad_request: %s", exc)
        return jsonify({'ok': False, 'error': 'bad_request'}), 400
    except Exception:
        logger.exception("observability_coverage_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


@app.route('/api/observability/aggregations', methods=['GET'])
@login_required
def api_observability_aggregations():
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    try:
        start_dt, end_dt = _resolve_time_window(default_hours=24)
        try:
            limit = int(request.args.get('limit', 5))
        except Exception:
            limit = 5
        limit = max(1, min(20, limit))
        payload = _run_observability_blocking(
            observability_service.fetch_aggregations,
            start_dt=start_dt,
            end_dt=end_dt,
            slow_endpoints_limit=limit,
        )
        payload['ok'] = True
        return jsonify(payload)
    except ValueError:
        logger.exception("observability_aggregations_bad_request")
        return jsonify({'ok': False, 'error': 'bad_request'}), 400
    except Exception:
        logger.exception("observability_aggregations_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


@app.route('/api/observability/timeseries', methods=['GET'])
@login_required
def api_observability_timeseries():
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    try:
        start_dt, end_dt = _resolve_time_window(default_hours=7 * 24)
        granularity_arg = request.args.get('granularity') or '1h'
        granularity_seconds = _parse_duration_to_seconds(granularity_arg, default_seconds=3600)
        metric = request.args.get('metric') or 'alerts_count'
        payload = _run_observability_blocking(
            observability_service.fetch_timeseries,
            start_dt=start_dt,
            end_dt=end_dt,
            granularity_seconds=granularity_seconds,
            metric=metric,
        )
        payload['ok'] = True
        payload['granularity_seconds'] = granularity_seconds
        return jsonify(payload)
    except ValueError as exc:
        logger.warning("observability_timeseries_bad_request: %s", exc)
        return jsonify({'ok': False, 'error': 'invalid_request'}), 400
    except Exception:
        logger.exception("observability_timeseries_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


@app.route('/api/observability/export', methods=['GET'])
@login_required
def api_observability_export():
    user_id = _require_admin_user()
    if not user_id:
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    try:
        start_dt, end_dt = _resolve_time_window(default_hours=24)
        timerange = request.args.get('timerange') or request.args.get('range') or '24h'
        try:
            alerts_limit = int(request.args.get('alerts_limit') or request.args.get('per_page', 120))
        except Exception:
            alerts_limit = 120
        snapshot = _run_observability_blocking(
            observability_service.build_dashboard_snapshot,
            start_dt=start_dt,
            end_dt=end_dt,
            timerange_label=timerange,
            alerts_limit=alerts_limit,
        )
        snapshot['ok'] = True
        return jsonify(snapshot)
    except ValueError as exc:
        logger.warning("observability_export_bad_request: %s", exc)
        return jsonify({'ok': False, 'error': 'bad_request'}), 400
    except Exception:
        logger.exception("observability_export_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


@app.route('/api/observability/replay', methods=['GET'])
@login_required
def api_observability_replay():
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    try:
        start_dt, end_dt = _resolve_time_window(default_hours=6)
        try:
            limit = int(request.args.get('limit', 200))
        except Exception:
            limit = 200
        payload = _run_observability_blocking(
            observability_service.fetch_incident_replay,
            start_dt=start_dt,
            end_dt=end_dt,
            limit=limit,
        )
        payload['ok'] = True
        return jsonify(payload)
    except ValueError as exc:
        logger.warning("observability_replay_bad_request: %s", exc)
        return jsonify({'ok': False, 'error': 'bad_request'}), 400
    except Exception:
        logger.exception("observability_replay_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


@app.route('/api/observability/runbook/<event_id>', methods=['GET'])
@login_required
def api_observability_runbook(event_id: str):
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    ui_context = request.args.get('ui') or request.args.get('context')
    fallback = {
        'alert_type': request.args.get('alert_type'),
        'type': request.args.get('type'),
        'severity': request.args.get('severity'),
        'summary': request.args.get('summary'),
        'title': request.args.get('title'),
        'timestamp': request.args.get('timestamp'),
        'endpoint': request.args.get('endpoint'),
        'source': request.args.get('source'),
        'link': request.args.get('link'),
    }
    metadata = {key: value for key, value in fallback.items() if value}
    if metadata:
        metadata['metadata'] = {
            'alert_type': metadata.get('alert_type'),
            'endpoint': metadata.get('endpoint'),
            'source': metadata.get('source'),
        }
    try:
        payload = _run_observability_blocking(
            observability_service.fetch_runbook_for_event,
            event_id=event_id,
            fallback_metadata=metadata or None,
            ui_context=ui_context,
        )
    except ValueError as exc:
        logger.info("observability_runbook_invalid_request: event_id=%s error=%s", event_id, exc)
        return jsonify({'ok': False, 'error': 'bad_request', 'message': 'Invalid request'}), 400
    except Exception:
        logger.exception("observability_runbook_fetch_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500
    if payload is None:
        return jsonify({'ok': True, 'event': None, 'runbook': None, 'actions': [], 'status': {}})
    payload['ok'] = True
    return jsonify(payload)


@app.route('/api/observability/runbook/<event_id>/status', methods=['POST'])
@login_required
def api_observability_runbook_status(event_id: str):
    user_id = _require_admin_user()
    if not user_id:
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    payload = request.get_json(silent=True) or {}
    ui_context = payload.get('ui') or payload.get('context')
    step_id = str(payload.get('step_id') or '').strip()
    if not step_id:
        return jsonify({'ok': False, 'error': 'missing_step_id'}), 400
    completed = bool(payload.get('completed'))
    fallback_event = payload.get('event')
    fallback_metadata = fallback_event if isinstance(fallback_event, dict) else None
    try:
        snapshot = _run_observability_blocking(
            observability_service.update_runbook_step_status,
            event_id=event_id,
            step_id=step_id,
            completed=completed,
            user_id=user_id,
            fallback_metadata=fallback_metadata,
            ui_context=ui_context,
        )
    except ValueError as exc:
        logger.warning("observability_runbook_status_invalid_request: event_id=%s error=%s", event_id, exc)
        return jsonify({'ok': False, 'error': 'bad_request', 'message': 'Invalid request'}), 400
    except Exception:
        logger.exception("observability_runbook_status_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500
    snapshot['ok'] = True
    return jsonify(snapshot)


@app.route('/api/observability/quickfix/track', methods=['POST'])
@login_required
def api_observability_quickfix_track():
    user_id = _require_admin_user()
    if not user_id:
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    payload = request.get_json(silent=True) or {}
    action_id = str(payload.get('action_id') or '').strip()
    action_label = str(payload.get('action_label') or '').strip()
    alert_snapshot = payload.get('alert') or {}
    if not action_id or not isinstance(alert_snapshot, dict):
        return jsonify({'ok': False, 'error': 'missing_fields'}), 400
    try:
        observability_service.record_quick_fix_action(
            action_id=action_id,
            action_label=action_label or action_id,
            alert_snapshot=alert_snapshot,
            user_id=user_id,
        )
    except Exception:
        logger.exception("observability_quickfix_track_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500
    return jsonify({'ok': True})


@app.route('/api/observability/alerts/ai_explain', methods=['POST'])
@login_required
def api_observability_alert_ai_explain():
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    payload = request.get_json(silent=True) or {}
    alert_snapshot = payload.get('alert')
    force_refresh = bool(payload.get('force') or payload.get('refresh'))
    if not isinstance(alert_snapshot, dict):
        return jsonify({'ok': False, 'error': 'missing_alert'}), 400
    try:
        explanation = _run_observability_blocking(
            observability_service.explain_alert_with_ai,
            alert_snapshot,
            force_refresh=force_refresh,
        )
        return jsonify({'ok': True, 'explanation': explanation})
    except ValueError as exc:
        logger.warning("observability_ai_explain_bad_request", extra={'error': str(exc)})
        return jsonify({
            'ok': False,
            'error': 'bad_request',
            'message': 'Invalid request data',
        }), 400
    except Exception:
        logger.exception("observability_ai_explain_failed")
        return jsonify({
            'ok': False,
            'error': 'internal_error',
            'message': 'הפקת הסבר נכשלה, נסה שוב מאוחר יותר',
        }), 500


@app.route('/api/observability/story/template', methods=['POST'])
@login_required
def api_observability_story_template():
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    payload = request.get_json(silent=True) or {}
    alert_snapshot = payload.get('alert')
    if not isinstance(alert_snapshot, dict):
        return jsonify({'ok': False, 'error': 'missing_alert'}), 400
    timerange = payload.get('timerange')
    try:
        template = _run_observability_blocking(
            observability_service.build_story_template,
            alert_snapshot=alert_snapshot,
            timerange_label=timerange,
        )
        return jsonify({'ok': True, 'story': template})
    except ValueError:
        return jsonify({'ok': False, 'error': 'bad_request'}), 400
    except Exception:
        logger.exception("observability_story_template_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


@app.route('/api/observability/stories', methods=['POST'])
@login_required
def api_observability_story_save():
    user_id = _require_admin_user()
    if not user_id:
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    payload = request.get_json(silent=True) or {}
    story_payload = payload.get('story') if isinstance(payload.get('story'), dict) else payload
    if not isinstance(story_payload, dict):
        return jsonify({'ok': False, 'error': 'missing_story'}), 400
    try:
        stored = _run_observability_blocking(observability_service.save_incident_story, story_payload, user_id=user_id)
        return jsonify({'ok': True, 'story': stored})
    except ValueError as exc:
        logger.exception("observability_story_save_bad_request: %s", exc)
        return jsonify({'ok': False, 'error': 'bad_request'}), 400
    except Exception:
        logger.exception("observability_story_save_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


@app.route('/api/observability/stories/<story_id>', methods=['GET'])
@login_required
def api_observability_story_get(story_id: str):
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    story = _run_observability_blocking(observability_service.fetch_story, story_id)
    if not story:
        return jsonify({'ok': False, 'error': 'not_found'}), 404
    return jsonify({'ok': True, 'story': story})


@app.route('/api/observability/stories/<story_id>/export', methods=['GET'])
@login_required
def api_observability_story_export(story_id: str):
    if not _require_admin_user():
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    export_format = (request.args.get('format') or 'markdown').lower()
    if export_format not in {'md', 'markdown'}:
        return jsonify({'ok': False, 'error': 'unsupported_format'}), 400
    try:
        markdown = _run_observability_blocking(observability_service.export_story_markdown, story_id)
    except Exception:
        logger.exception("observability_story_export_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500
    if markdown is None:
        return jsonify({'ok': False, 'error': 'not_found'}), 404
    safe_story_id = "".join(ch for ch in story_id if ch.isalnum() or ch in {'-', '_', '.'})
    if not safe_story_id:
        safe_story_id = "story"
    filename = f"incident_story_{safe_story_id}.md"
    resp = Response(markdown, mimetype='text/markdown')
    resp.headers['Content-Disposition'] = f'attachment; filename=\"{filename}\"'
    return resp


def _persist_story_markdown_file(
    *,
    user_id: int,
    file_name: str,
    markdown: str,
    alert_name: Optional[str] = None,
    alert_uid: Optional[str] = None,
    story_id: Optional[str] = None,
    extra_tags: Optional[List[str]] = None,
) -> Dict[str, Any]:
    if not isinstance(user_id, int) or user_id <= 0:
        raise ValueError("invalid_user")
    safe_name = (file_name or "").strip()
    if not safe_name:
        raise ValueError("missing_file_name")
    if len(safe_name) > 255:
        raise ValueError("file_name_too_long")
    if any(ch in safe_name for ch in {'/', '\\', '\n', '\r'}):
        raise ValueError("invalid_file_name")
    if not safe_name.lower().endswith('.md'):
        safe_name = f"{safe_name}.md"
    story_markdown = markdown or ""
    if not story_markdown.strip():
        raise ValueError("empty_markdown")
    db_ref = get_db()
    if db_ref is None:
        raise RuntimeError("db_unavailable")
    try:
        prev = db_ref.code_snippets.find_one(
            {
                'user_id': user_id,
                'file_name': safe_name,
'is_active': True,
            },
            sort=[('version', -1)],
        )
    except Exception:
        prev = None
    version = int((prev or {}).get('version', 0) or 0) + 1
    now = datetime.now(timezone.utc)
    description = (alert_name or '').strip() or 'Incident Story'
    tag_sources: List[str] = ['incident-story']
    if extra_tags:
        tag_sources.extend(extra_tags)
    dedup_tags: List[str] = []
    seen_tags: set[str] = set()
    for tag in tag_sources:
        if not tag:
            continue
        text = str(tag).strip()
        if not text:
            continue
        key = text.lower()
        if key in seen_tags:
            continue
        seen_tags.add(key)
        dedup_tags.append(text)
    doc: Dict[str, Any] = {
        'user_id': user_id,
        'file_name': safe_name,
        'code': story_markdown,
        'programming_language': 'markdown',
        'description': description[:400],
        'tags': dedup_tags,
        'version': version,
        'created_at': inherited_created_at(now, prev),
        'updated_at': now,
        VERSION_CREATED_AT_FIELD: now,
        'is_active': True,
        **favorite_fields_for_new_version(db_ref.code_snippets, user_id, safe_name),
    }
    _attach_file_size_and_lines(doc, story_markdown)
    _attach_description_stamp(doc, prev)
    story_context: Dict[str, Any] = {}
    if alert_uid:
        story_context['alert_uid'] = alert_uid
    if story_id:
        story_context['story_id'] = story_id
    if story_context:
        doc['story_context'] = story_context
    try:
        res = db_ref.code_snippets.insert_one(doc)
    except Exception as exc:
        logger.exception(
            "story_markdown_file_insert_failed",
            extra={'user_id': user_id, 'file_name': safe_name, 'error': str(exc)},
        )
        raise
    inserted_id = getattr(res, 'inserted_id', None)
    if not inserted_id:
        raise RuntimeError("file_insert_failed")
    _clear_superseded_chunks(doc, inserted_id)
    try:
        cache.invalidate_user_cache(user_id)
    except Exception:
        pass
    try:
        cache.invalidate_file_related(file_id=safe_name, user_id=user_id)
    except Exception:
        pass
    return {
        'file_id': str(inserted_id),
        'file_name': safe_name,
        'version': version,
    }


@app.route('/api/observability/stories/save_markdown', methods=['POST'])
@login_required
def api_observability_story_save_markdown_file():
    user_id = _require_admin_user()
    if not user_id:
        return jsonify({'ok': False, 'error': 'admin_only'}), 403
    payload = request.get_json(silent=True) or {}
    story_payload = payload.get('story') if isinstance(payload.get('story'), dict) else payload.get('story_payload')
    file_name = (payload.get('file_name') or '').strip()
    if not file_name or not isinstance(story_payload, dict):
        return jsonify({'ok': False, 'error': 'missing_fields'}), 400
    try:
        markdown = _run_observability_blocking(observability_service.render_story_markdown_inline, story_payload)
        tags = []
        severity = (story_payload.get('severity') or '').strip()
        if severity:
            tags.append(f"severity:{severity}")
        alert_uid = story_payload.get('alert_uid')
        if alert_uid:
            tags.append(f"alert:{alert_uid}")
        result = _run_observability_blocking(
            _persist_story_markdown_file,
            user_id=user_id,
            file_name=file_name,
            markdown=markdown,
            alert_name=story_payload.get('alert_name') or story_payload.get('alert_uid'),
            alert_uid=alert_uid,
            story_id=story_payload.get('story_id'),
            extra_tags=tags,
        )
        file_id = result.get('file_id')
        view_url = url_for('view_file', file_id=file_id) if file_id else None
        md_preview_url = url_for('md_preview', file_id=file_id) if file_id else None
        payload = {'ok': True, **result}
        if view_url:
            payload['view_url'] = view_url
        if md_preview_url:
            payload['md_preview_url'] = md_preview_url
        return jsonify(payload)
    except ValueError as exc:
        logger.warning("story_markdown_save_bad_request", extra={'error': str(exc)})
        return jsonify({'ok': False, 'error': 'bad_request'}), 400
    except Exception:
        logger.exception("story_markdown_save_failed")
        return jsonify({'ok': False, 'error': 'internal_error'}), 500


# --- User preferences (generic) ---
@app.route('/api/user/preferences', methods=['POST'])
@login_required
def update_user_preferences():
    """עדכון העדפות משתמש כלליות (כעת: סוג עורך).

    מבנה קלט צפוי (JSON): { "editor_type": "simple" | "codemirror" }
    """
    try:
        payload = request.get_json(silent=True) or {}
        editor_type = (payload.get('editor_type') or '').strip().lower()
        if editor_type not in {'simple', 'codemirror'}:
            return jsonify({'ok': False, 'error': 'Invalid editor type'}), 400

        # עדכון session כדי להשפיע מיידית ב-render
        session['preferred_editor'] = editor_type

        # שמירה ב-DB תחת ui_prefs.editor לשימור חוצה דיפלוימנטים
        try:
            from datetime import datetime, timezone
            db = get_db()
            user_id = session['user_id']
            db.users.update_one(
                {'user_id': user_id},
                {
                    '$set': {'ui_prefs.editor': editor_type, 'updated_at': datetime.now(timezone.utc)},
                    '$setOnInsert': {'created_at': datetime.now(timezone.utc)},
                },
                upsert=True,
            )
        except Exception:
            # לא מפילים את הבקשה במקרה של DB בעייתי – נשמור לפחות בסשן
            pass

        return jsonify({'ok': True, 'editor_type': editor_type})
    except Exception:
        return jsonify({'ok': False, 'error': 'שגיאה לא צפויה'}), 500


# NOTE: Route migrated to settings_bp (webapp/routes/settings_routes.py)
# @app.route('/api/settings/attention', methods=['PUT'])
# @login_required
def _legacy_api_update_attention_settings():
    """עדכון הגדרות ווידג'ט 'קבצים שדורשים טיפול'"""
    user_id = session['user_id']
    data = request.get_json() or {}
    
    allowed_fields = {
        'enabled', 'max_items_per_group',
        'show_missing_description', 'show_missing_tags'
    }
    
    updates = {}
    for field in allowed_fields:
        if field in data:
            value = data[field]
            if field == 'max_items_per_group':
                value = min(max(int(value), 3), 50)
            elif field in ('enabled', 'show_missing_description', 'show_missing_tags'):
                value = bool(value)
            updates[f'attention_settings.{field}'] = value
    
    if updates:
        db = get_db()
        db.user_preferences.update_one(
            {'user_id': user_id},
            {'$set': updates},
            upsert=True
        )
    
    return jsonify({'ok': True})

# --- Public statistics for landing/mini web app ---
@app.route('/api/public_stats')
@_limiter_exempt()
def api_public_stats():
    """סטטיסטיקות גלובליות להצגה בעמוד הבית/מיני-ווב ללא התחברות.

    מחזיר:
    - total_users: סה"כ משתמשים שנוצרו אי פעם
    - active_users_24h: משתמשים שהיו פעילים ב-24 השעות האחרונות (updated_at)
    - total_snippets: סה"כ קטעי קוד ייחודיים שנשמרו אי פעם (distinct לפי user_id+file_name) כאשר התוכן לא ריק — כולל כאלה שנמחקו (is_active=false)
    """
    try:
        # קאש ל-5–10 דקות (באמצעות cache_manager; Redis אם זמין, אחרת פולבק בזיכרון).
        # זה endpoint ציבורי שמרונדר הרבה ואין סיבה להפעיל aggregation כבד בכל ריענון.
        cache_key = "api:public_stats:v1"
        try:
            cached = cache.get(cache_key)
            if isinstance(cached, dict) and cached.get("ok") is True:
                payload = dict(cached)
                payload["cached"] = True
                return jsonify(payload)
        except Exception:
            pass

        db = get_db()
        now_utc = datetime.now(timezone.utc)
        last_24h = now_utc - timedelta(hours=24)

        # Users
        try:
            total_users = int(db.users.count_documents({}))
        except Exception:
            total_users = 0
        try:
            active_users_24h = int(db.users.count_documents({"updated_at": {"$gte": last_24h}}))
        except Exception:
            active_users_24h = 0

        # Total distinct snippets (user_id+file_name), with non-empty code, including deleted (soft-deleted)
        try:
            pipeline = [
                {"$match": {"code": {"$type": "string"}}},
                {"$addFields": {
                    "code_size": {
                        "$cond": {
                            "if": {"$eq": [{"$type": "$code"}, "string"]},
                            "then": {"$strLenBytes": "$code"},
                            "else": 0,
                        }
                    }
                }},
                {"$match": {"code_size": {"$gt": 0}}},
                {"$group": {"_id": {"user_id": "$user_id", "file_name": "$file_name"}}},
                {"$count": "count"},
            ]
            res = list(db.code_snippets.aggregate(pipeline, allowDiskUse=True))
            total_snippets = int(res[0]["count"]) if res else 0
        except Exception:
            total_snippets = 0

        payload = {
            "ok": True,
            "total_users": total_users,
            "active_users_24h": active_users_24h,
            "total_snippets": total_snippets,
            "timestamp": now_utc.isoformat(),
            "cached": False,
        }
        try:
            # Dynamic TTL: public_stats ברירת מחדל 10 דקות (עם התאמות פעילות)
            cache.set_dynamic(cache_key, payload, "public_stats", {"endpoint": "api_public_stats"})
        except Exception:
            pass
        return jsonify(payload)
    except Exception as e:
        return jsonify({
            "ok": False,
            "total_users": 0,
            "active_users_24h": 0,
            "total_snippets": 0,
        }), 200

# --- Auth status & user info ---

# Cache עבור העדפות משתמש
_user_prefs_cache = {}


def _get_user_prefs_cached(user_id) -> dict:
    """מחזיר העדפות UI עם cache של 60 שניות"""
    import time

    now = time.time()
    try:
        uid_int = int(user_id)
    except Exception:
        return {}

    cache_key = f"prefs_{uid_int}"

    # בדיקת cache
    if cache_key in _user_prefs_cache:
        cached_prefs, expires_at = _user_prefs_cache[cache_key]
        if expires_at > now:
            return cached_prefs

    # Cache miss - טען מDB
    prefs = {}
    try:
        _db = get_db()
        # Mongo הוא type-strict: user_id נשמר כאינט, לכן חייבים לשאול עם int
        u = _db.users.find_one({'user_id': uid_int}) or {}
        prefs = u.get('ui_prefs') or {}
    except Exception:
        prefs = {}

    # שמור בcache
    _user_prefs_cache[cache_key] = (prefs, now + 60)

    # ניקוי cache ישן
    if len(_user_prefs_cache) > 1000:
        keys_to_remove = [k for k, v in _user_prefs_cache.items() if v[1] < now]
        for k in keys_to_remove:
            _user_prefs_cache.pop(k, None)

    return prefs


@app.route('/api/me')
def api_me():
    """סטטוס התחברות ופרטי משתמש בסיסיים לצורך סוכנים/קליינט.

    לא זורק 401 כדי לאפשר בדיקה פשוטה; מחזיר ok=false אם לא מחובר.
    """
    try:
        is_auth = 'user_id' in session
        if not is_auth:
            return jsonify({
                'ok': False,
                'authenticated': False
            })
        raw_user_data = session.get('user_data')
        user_data = raw_user_data if isinstance(raw_user_data, dict) else {}
        # אם ה-session לא הכיל dict, נוודא שמעתה הוא כן (כדי שהכתיבה תתמיד)
        if raw_user_data is None or not isinstance(raw_user_data, dict):
            user_data = {}
            session['user_data'] = user_data

        uid = session['user_id']
        try:
            uid_int = int(uid)
        except Exception:
            uid_int = None

        # ✅ Cache ל-ui_prefs (60 שניות)
        prefs = _get_user_prefs_cached(uid_int) if uid_int is not None else {}

        # ✅ roles מתוך session עם fallback (תומך sessions ישנים)
        user_is_admin = user_data.get('is_admin')
        if user_is_admin is None:
            user_is_admin = bool(is_admin(uid_int)) if uid_int is not None else False
            user_data['is_admin'] = user_is_admin
            session.modified = True

        user_is_premium = user_data.get('is_premium')
        if user_is_premium is None:
            user_is_premium = bool(is_premium(uid_int)) if uid_int is not None else False
            user_data['is_premium'] = user_is_premium
            session.modified = True

        actual_is_admin = bool(user_is_admin)
        actual_is_premium = bool(user_is_premium)
        if is_impersonating_safe():
            effective_is_admin = False
            effective_is_premium = False
        else:
            effective_is_admin = actual_is_admin
            effective_is_premium = actual_is_premium

        role_flags = {
            'is_admin': bool(effective_is_admin),
            'is_premium': bool(effective_is_premium),
        }
        # קביעת תפקיד עיקרי ותווית ידידותית
        if role_flags['is_admin']:
            role = 'admin'
            role_label = 'משתמש אדמין'
        elif role_flags['is_premium']:
            role = 'premium'
            role_label = 'משתמש פרימיום 💎'
        else:
            role = 'regular'
            role_label = 'משתמש רגיל'

        return jsonify({
            'ok': True,
            'authenticated': True,
            'user': {
                'user_id': uid,
                'username': user_data.get('username'),
                'first_name': user_data.get('first_name'),
                'last_name': user_data.get('last_name'),
            },
            'role': role,
            'role_label': role_label,
            'roles': role_flags,
            'ui_prefs': {
                'font_scale': prefs.get('font_scale'),
                'theme': prefs.get('theme'),
                'editor': prefs.get('editor'),
            }
        })
    except Exception:
        return jsonify({'ok': False, 'error': 'שגיאה לא צפויה'}), 500

# --- External uptime public endpoint ---
@app.route('/api/uptime')
def api_uptime():
    """נתוני זמינות חיצוניים (ללא סודות)."""
    try:
        summary = fetch_external_uptime()
        if not summary:
            return jsonify({'ok': False, 'error': 'uptime_unavailable'}), 503
        safe = {
            'ok': True,
            'provider': summary.get('provider') or UPTIME_PROVIDER or None,
            'uptime_percentage': summary.get('uptime_percentage'),
            'status_url': summary.get('status_url') or (UPTIME_STATUS_URL or None),
        }
        return jsonify(safe)
    except Exception:
        return jsonify({'ok': False, 'error': 'שגיאה לא צפויה'}), 500

# --- Public share route ---
@app.route('/share/<share_id>')
def public_share(share_id):
    """הצגת שיתוף פנימי בצורה ציבורית ללא התחברות.

    תומך בפרמטר view=md כדי להציג קבצי Markdown בעמוד התצוגה הייעודי (עם כפתורי שיתוף), וב-``view=html`` כדי להציג
    קובץ HTML בתצוגת דפדפן (``html_preview.html``, והמסגרת נטענת מ-:func:`public_share_raw_html`). ``view`` שאינו
    מתאים לקובץ מוביל לתצוגת הקוד, כמו ``view=md`` על קובץ שאינו Markdown.
    """
    doc = get_internal_share(share_id)
    if not doc:
        return render_template('404.html'), 404

    code = _shared_code_or_none(doc)
    if code is None:
        return render_template('404.html'), 404
    file_name = doc.get('file_name', 'snippet.txt')
    language = resolve_file_language(doc.get('language'), file_name)
    description = doc.get('description', '')

    can_save_shared = bool(session.get('user_id'))
    user_context = session.get('user_data', {}) if can_save_shared else {}

    # אם view=md והמסמך Markdown – נרנדר את עמוד md_preview עם דגל is_public
    try:
        view = (request.args.get('view') or '').strip().lower()
    except Exception:
        view = ''
    is_markdown = _is_markdown_file(language, file_name)
    if view == 'md' and is_markdown:
        file_data = {
            'id': share_id,
            'file_name': file_name or 'README.md',
            'language': 'markdown',
        }
        return render_template(
            'md_preview.html',
            user=user_context,
            file=file_data,
            md_code=code,
            bot_username=BOT_USERNAME_CLEAN,
            is_public=True,
            can_save_shared=can_save_shared,
            # "שאל את המסמך" ו"סכם את המסמך" אינם בשיתוף ציבורי: התבנית קוראת את הדגלים, ולכן הם נמסרים במפורש ולא
            # נשענים על משתנה חסר.
            file_ask_shown=False,
            file_summary_shown=False,
        )

    # ``is_html_file`` — הכלל האחד ל"יש לקובץ תצוגת דפדפן" (``webapp/html_preview_frame.py``), גם לכפתור 🌐 בתצוגת הקוד.
    is_html = _is_html_file(language, file_name)
    if view == 'html' and is_html:
        raw_src = url_for('public_share_raw_html', share_id=share_id)
        return render_template(
            'html_preview.html',
            user=user_context,
            # ``file_name`` מגיע מהמסד: שם שאינו מחרוזת, או ריק, מוצג כמו בתצוגה של הבעלים (``html_preview``).
            file={
                'id': share_id,
                'file_name': file_name if isinstance(file_name, str) and file_name.strip() else 'index.html',
                'language': language or 'html',
            },
            # בלי מדווח הגלילה: בשיתוף אין פתקים, ולכן גם "חלון חדש" וגם המסגרת טוענים את אותה כתובת.
            frame={'src': raw_src, 'new_window_src': raw_src},
            bot_username=BOT_USERNAME_CLEAN,
            is_public=True,
        )

    # ברירת מחדל: תצוגת קוד (כמו קודם)
    try:
        lexer = get_lexer_by_name(language, stripall=True)
    except Exception:
        try:
            lexer = guess_lexer(code)
        except Exception:
            from pygments.lexers import TextLexer
            lexer = TextLexer()
    _theme = get_current_theme()
    formatter = HtmlFormatter(style=get_pygments_style(_theme), linenos=True, cssclass='source', lineanchors='line', anchorlinenos=True)
    highlighted_code = highlight(code, lexer, formatter)
    css = formatter.get_style_defs('.source')

    # מטא-דאטה: נעדיף את מה שנשמר בשיתוף, ואחרת (שיתוף מהבוט) נחשב מהתוכן
    try:
        size_bytes = int(doc.get('file_size') or 0)
    except Exception:
        size_bytes = 0
    try:
        lines_count = int(doc.get('lines_count') or 0)
    except Exception:
        lines_count = 0
    if size_bytes <= 0:
        try:
            size_bytes = len(str(code).encode('utf-8', errors='ignore'))
        except Exception:
            size_bytes = 0
    if lines_count <= 0:
        try:
            code_str = "" if code is None else str(code)
            lines_count = len(code_str.split('\n')) if code_str else 0
        except Exception:
            lines_count = 0
    created_at_str = format_datetime_display(doc.get('created_at'))

    file_data = {
        'id': share_id,
        'file_name': file_name,
        'language': language,
        'icon': get_language_icon(language),
        'description': description,
        'tags': [],
        'size': format_file_size(size_bytes),
        'lines': lines_count,
        'created_at': created_at_str,
        'updated_at': created_at_str,
        # מסמך internal_shares נושא רק את זמן יצירת *השיתוף* ואין בו
        # updated_at, ולכן אין ממה לגזור עריכה. שתי השורות ממילא זהות כאן.
        'was_edited': False,
        'version': 1,
        'can_pin': False,
    }
    # ``view_file.html`` היא תבנית עמוד הקובץ של הבעלים, ו-``file.id`` כאן הוא
    # מזהה השיתוף. ``is_public`` משאיר בה רק פעולות שיש להן נתיב ציבורי — העתקה
    # (מ-``raw_code``, כמו בעמוד הבעלים), תצוגת Markdown, מצב קריאה והורדה. עד
    # התיקון הזה הכפתורים הובילו ל-``/edit/<share_id>``, ``/md/<share_id>`` ו-
    # ``/download/<share_id>``: אורח הופנה להתחברות, ומשתמש מחובר קיבל 404.
    return render_template(
        'view_file.html',
        file=file_data,
        highlighted_code=highlighted_code,
        syntax_css=css,
        bidi_warning=_bidi_warning_for_highlighted_code(code, lexer),
        raw_code=code,
        is_public=True,
        share_is_markdown=is_markdown,
        share_is_html=is_html,
    )


@app.route('/read/share/<share_id>')
def public_reader_mode(share_id):
    """Reader mode for public shared markdown files."""
    doc = get_internal_share(share_id)
    if not doc:
        return render_template('404.html'), 404

    code = _shared_code_or_none(doc)
    if code is None:
        return render_template('404.html'), 404
    file_name = str(doc.get('file_name') or 'snippet.md').strip() or 'snippet.md'
    language = resolve_file_language(doc.get('language'), file_name)
    if not _is_markdown_file(language, file_name):
        return redirect(url_for('public_share', share_id=share_id))

    rendered_html, pygments_css = _render_markdown_preview(code)
    back_url = url_for('public_share', share_id=share_id, view='md')
    subtitle = doc.get('description') or None

    html = render_template(
        'reader_mode.html',
        title=file_name or 'README.md',
        subtitle=subtitle,
        content=rendered_html,
        pygments_css=pygments_css,
        back_url=back_url,
    )
    resp = Response(html, mimetype='text/html; charset=utf-8')
    resp.headers['Cache-Control'] = 'no-store'
    return resp


@app.route('/share/<share_id>/raw_html')
def public_share_raw_html(share_id: str):
    """ה-HTML של שיתוף ציבורי, למסגרת של ``/share/<id>?view=html`` ול"חלון חדש" שלה — המקבילה הציבורית של
    :func:`raw_html`.

    **אותה מדיניות כמו אצל הבעלים** (:func:`webapp.html_preview_frame.raw_html_csp`): ``sandbox`` בלי
    ``allow-same-origin``, בלי טפסים, בלי חיבורים החוצה. בלי מדווח הגלילה — בשיתוף אין פתקים. **הסקריפטים של הקובץ רצים
    רק בתוך המסגרת**, כשהמבקר סימן "אפשר JS" (:func:`webapp.html_preview_frame.public_share_scripts_enabled`).

    רק שיתוף של קובץ HTML (``is_html_file``): טקסט אחר היה מוגש כ-``text/html`` ומרונדר כדף, בכתובת של האתר. הכניסה
    אינה נספרת (``count_view=False``) — העמוד שמסביב כבר ספר אותה. ``noindex``: הכתובת הזו אינה עמוד שאמור להופיע
    בחיפוש, וזה מה שמונע ממנה להיראות כמו עמוד של האתר בתוצאות.
    """
    doc = get_internal_share(share_id, count_view=False)
    if not doc:
        return render_template('404.html'), 404
    code = _shared_code_or_none(doc)
    if code is None:
        return render_template('404.html'), 404
    file_name = doc.get('file_name')
    language = resolve_file_language(doc.get('language'), file_name)
    if not _is_html_file(language, file_name):
        return render_template('404.html'), 404

    scripts_enabled = html_preview_frame.public_share_scripts_enabled(
        requested=html_preview_frame.scripts_requested(request.args),
        fetch_dest=request.headers.get('Sec-Fetch-Dest'),
    )
    resp = Response(code, mimetype='text/html; charset=utf-8')
    resp.headers['Content-Security-Policy'] = html_preview_frame.raw_html_csp(
        scripts_enabled=scripts_enabled, reporter_nonce=None)
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    resp.headers['Referrer-Policy'] = 'no-referrer'
    # ``no-store`` כמו ``raw_html``: התשובה תלויה ב-``Sec-Fetch-Dest``, ושום מטמון לא ישמור גרסה עם סקריפטים
    # ויגיש אותה לניווט ישיר.
    resp.headers['Cache-Control'] = 'no-store'
    resp.headers['X-Robots-Tag'] = 'noindex, nofollow'
    return resp


@app.route('/share/<share_id>/download')
def public_share_download(share_id: str):
    """הורדה ציבורית של שיתוף פנימי — לכל שיתוף שיש בו תוכן.

    עד התיקון הזה ההורדה נפתחה רק לשיתוף ששדה ה-``mode`` שלו ``download``, כי
    שיתוף "תצוגה מקדימה" שמר מאז #2235 רק את תחילת הקובץ. מאז שכל שיתוף שומר
    את התוכן המלא, ההורדה מגישה בדיוק את מה שהעמוד מציג וכפתור "העתק קוד"
    מעתיק. קובץ ריק יורד כקובץ ריק, כמו שהעמוד מציג אותו.
    """
    doc = get_internal_share(share_id)
    if not doc:
        return render_template('404.html'), 404
    code = _shared_code_or_none(doc)
    if code is None:
        return render_template('404.html'), 404
    file_name = str(doc.get('file_name') or 'shared.txt').strip() or 'shared.txt'
    safe = file_name.replace('..', '_').replace('/', '_').replace('\\', '_')
    from io import BytesIO
    buf = BytesIO(code.encode('utf-8', errors='ignore'))
    buf.seek(0)
    resp = send_file(buf, mimetype='text/plain; charset=utf-8', as_attachment=True, download_name=safe)
    resp.headers['Cache-Control'] = 'no-store'
    return resp

# --- Public styled HTML share route (tokens created via /api/export/styled/<file_id>/share) ---
@app.route('/shared/styled/<token>')
def public_shared_styled(token: str):
    """עמוד שיתוף ציבורי ל-HTML מעוצב לפי token מ-collection styled_shares.

    מחזיר את ה-HTML המעוצב ישירות. אם פג תוקף, מחזיר 404.
    """
    try:
        db = get_db()
        doc = db[STYLED_SHARES_COLLECTION].find_one({'token': token})
    except Exception:
        doc = None

    if not doc:
        return render_template('404.html'), 404

    # בדיקת תוקף - קישורים קבועים לא פגים
    is_permanent = doc.get('is_permanent', False)
    exp = doc.get('expires_at')
    expired = False

    if not is_permanent:
        try:
            now = datetime.now(timezone.utc)
            if exp is None:
                expired = True
            elif isinstance(exp, datetime):
                expired = exp <= now
            else:
                expired = True
        except Exception:
            expired = True

    if expired:
        return render_template('404.html'), 404

    # עדכון מונה צפיות
    try:
        db[STYLED_SHARES_COLLECTION].update_one(
            {'token': token},
            {'$inc': {'view_count': 1}}
        )
    except Exception:
        pass  # לא קריטי

    # שתי הצורות של מסמך (``styled_shares.py``). המסמך הגיע מהמסד, ולכן הצורה נבדקת לפני שימוש: מסמך שאינו אף
    # אחת מהשתיים מקבל 404, ונרשם — אין ממנו עמוד להציג.
    styled_html = doc.get('styled_html')
    markdown_text = doc.get('markdown')
    share_theme = doc.get('theme')
    is_markdown_share = (
        doc.get('format') == STYLED_SHARE_FORMAT_MARKDOWN
        and isinstance(markdown_text, str)
        and isinstance(share_theme, dict)
    )
    # נוסחה מתחילה תמיד ב-``$`` (``md-math-plugin.js``), ולכן בלי ``$`` אין נוסחה, וה-CSS של KaTeX לא נשלח
    katex_css = markdown_editor_katex_css() if is_markdown_share and '$' in markdown_text else ""
    if doc.get(STYLED_SHARE_ORIGIN_FIELD) == STYLED_SHARE_ORIGIN_PUBLIC_EDITOR:
        # קישור שגולש יצר בעורך הציבורי: תמיד מהצורה השנייה. בלי באנר של שם קובץ, ובלי אינדקס — גם בכותרת, שחלה גם על
        # סורק שלא קורא את התגית (``render_public_editor_share_page``)
        if not is_markdown_share:
            logger.warning("public editor share document has no renderable shape", extra={"format": doc.get('format')})
            return render_template('404.html'), 404
        response = make_response(render_public_editor_share_page(
            share_theme,
            markdown=markdown_text,
            katex_css=katex_css,
            hljs_fallback_css=markdown_editor_hljs_fallback_css(),
        ))
        response.headers['Content-Security-Policy'] = styled_share_page_csp()
        response.headers['X-Robots-Tag'] = 'noindex, nofollow'
    elif isinstance(styled_html, str) and styled_html:
        response = make_response(styled_html)
        # CSP מחמיר: מתירים אך ורק את סקריפט כפתור ההעתקה המהימן (לפי hash),
        # וחוסמים כל סקריפט אחר. תוכן המשתמש כבר עובר sanitization (bleach + הסרת
        # <script>) בעת יצירת ה-HTML, כך שהסקריפט היחיד שמותר הוא שלנו. כך כפתור
        # ההעתקה בבלוקי הקוד עובד גם בקישור הזמני/הקבוע, בלי לפתוח פרצת XSS.
        # ה-HTML נשמר כמו שנוצר, עם הסקריפט של אז — ולכן גם ה-hash של גרסאות קודמות שלו.
        response.headers['Content-Security-Policy'] = styled_share_csp()
    elif is_markdown_share:
        response = make_response(render_styled_share_page(
            share_theme,
            styled_export_title(doc.get('file_name') if isinstance(doc.get('file_name'), str) else None),
            markdown=markdown_text,
            katex_css=katex_css,
            hljs_fallback_css=markdown_editor_hljs_fallback_css(),
        ))
        response.headers['Content-Security-Policy'] = styled_share_page_csp()
    else:
        logger.warning("styled share document has no renderable shape", extra={"format": doc.get('format')})
        return render_template('404.html'), 404

    response.headers['Content-Type'] = 'text/html; charset=utf-8'
    # בלי ``max-age``: קישור שבוטל או שפג מפסיק להיפתח מיד, ולא שעה אחרי מעותק שמור. ``no-cache`` ולא ``no-store`` —
    # מותר לשמור, ובכל פתיחה בודקים מול השרת.
    response.headers['Cache-Control'] = 'no-cache'
    return response


# --- Public multiple-files share route (tokens created via /api/files/create-share-link) ---
@app.route('/shared/<token>')
def public_shared_files(token: str):
    """עמוד שיתוף ציבורי לקבצים מרובים לפי token מ-collection share_links.

    תומך בהצגת רשימה עם קישורי הורדה/צפייה לכל קובץ. אם פג תוקף, מחזיר 404.
    """
    try:
        db = get_db()
        doc = db.share_links.find_one({'token': token})
    except Exception:
        doc = None
    if not doc:
        return render_template('404.html'), 404

    # תוקף
    exp = doc.get('expires_at')
    try:
        now = datetime.now(timezone.utc)
        if isinstance(exp, datetime):
            expired = exp <= now
        else:
            expired = True
    except Exception:
        expired = True
    if expired:
        return render_template('404.html'), 404

    # שליפת קבצים
    file_ids = [oid for oid in (doc.get('file_ids') or []) if isinstance(oid, ObjectId)]
    if not file_ids:
        return render_template('404.html'), 404
    # תצוגת רשימה: לא צריך להחזיר code מלא (כבד מאוד)
    try:
        cursor = db.code_snippets.find(
            {'_id': {'$in': file_ids}},
            {
                'file_name': 1,
                'programming_language': 1,
                'file_size': 1,
                'lines_count': 1,
            },
        )
        files = list(cursor)
    except Exception:
        # fallback למימושים ללא projection=
        try:
            cursor = db.code_snippets.find({'_id': {'$in': file_ids}})
            files = list(cursor)
        except Exception:
            files = []
    if not files:
        return render_template('404.html'), 404

    # בניית רשימת פריטים לתצוגה
    view_items = []
    for f in files:
        file_name = (f.get('file_name') or 'snippet.txt')
        language = resolve_file_language(f.get('programming_language'), file_name)
        try:
            size_bytes = int(f.get('file_size') or 0)
        except Exception:
            size_bytes = 0
        try:
            lines = int(f.get('lines_count') or 0)
        except Exception:
            lines = 0
        # fallback למסמכים ישנים בלבד (עדיף על משיכת קוד יזומה)
        if size_bytes <= 0:
            size_bytes = 0
        view_items.append({
            'id': str(f.get('_id')),
            'file_name': file_name,
            'language': language,
            'icon': get_language_icon(language),
            'size': format_file_size(size_bytes),
            'lines': lines,
        })

    # תבנית בסיסית של רשימת קבצים ששותפו
    # שימוש ב-template קיים אם יש – אחרת נציג רשימה פשוטה דרך view_file עבור פריט בודד אינו מתאים כאן
    # לכן נשתמש ב-html פשוט בתוך אותו טמפלט בסיס
    # רנדר טמפלט ייעודי כדי למנוע עמוד ריק ולתת פריסה אחידה
    return render_template('shared_files.html', items=view_items)

# Error handlers
def _render_error_page(template: str, status: int):
    """עמוד שגיאה מעוצב, עם כל המשתנים של :func:`inject_globals`. כל handler שמציג עמוד שיורש מ-``base.html`` עובר כאן.

    ה-handler רץ בתוך הבקשה שנכשלה, ולכן ``request.endpoint`` הוא עדיין של מה שהתבקש. ב-:data:`VISITOR_INDEPENDENT_ENDPOINTS` זה היה משאיר לתבנית רק את ``static_version``, ו-``base.html`` היה קורס — ב-404, ואז שוב ב-500 שאמור היה להציג את הקריסה, כך שהמבקר קיבל תשובה ריקה (CODEKEEPER-3V בסנטרי).
    """
    setattr(g, _ERROR_PAGE_ATTR, True)
    return render_template(template), status


@app.errorhandler(404)
def not_found(e):
    if request.endpoint in STATIC_FILE_ENDPOINTS:
        # מי שביקש סקריפט, עיצוב או תמונה לא מציג את העמוד המעוצב, והרינדור שלו פונה למסד כשהמבקר מחובר.
        # ``no-cache``: בלי הכותרת מותר למטמון לשמור 404 (RFC 9110, סעיף 15.5.5), וקובץ שעלה בינתיים היה נשאר "חסר".
        return Response('404 - הקובץ לא נמצא\n', status=404, mimetype='text/plain', headers={'Cache-Control': 'no-cache'})
    return _render_error_page('404.html', 404)

@app.errorhandler(500)
def server_error(e):
    logger.exception("Server error")
    return _render_error_page('500.html', 500)

@app.errorhandler(Exception)
def handle_exception(e):
    """טיפול בכל שגיאה אחרת"""
    if isinstance(e, HTTPException):
        return e
    logger.exception("Unhandled exception")
    import traceback
    traceback.print_exc()
    return _render_error_page('500.html', 500)

# --- OpenAPI/Swagger/Redoc documentation endpoints ---
OPENAPI_SPEC_PATH = Path(ROOT_DIR) / 'docs' / 'openapi.yaml'

@app.route('/openapi.yaml')
def openapi_yaml():
    try:
        return send_file(OPENAPI_SPEC_PATH, mimetype='application/yaml')
    except Exception:
        return jsonify({'ok': False, 'error': 'unavailable'}), 500

@app.route('/docs')
def swagger_docs():
    html = """
<!doctype html>
<html>
  <head>
    <meta charset="utf-8"/>
    <title>API Docs</title>
    <link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5/swagger-ui.css">
    <style>body { margin:0; } #swagger-ui { max-width: 100%; }</style>
  </head>
  <body>
    <div id="swagger-ui"></div>
    <script src="https://unpkg.com/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
    <script>
      window.onload = () => {
        window.ui = SwaggerUIBundle({ url: '/openapi.yaml', dom_id: '#swagger-ui' });
      };
    </script>
  </body>
  <script>/* Avoid CSP issues in simple dev setup */</script>
  </html>
"""
    return Response(html, mimetype='text/html')

@app.route('/redoc')
def redoc_docs():
    html = """
<!doctype html>
<html>
  <head>
    <meta charset="utf-8"/>
    <title>ReDoc</title>
    <style>body { margin:0; padding: 0; }</style>
    <script src="https://cdn.jsdelivr.net/npm/redoc@next/bundles/redoc.standalone.js"></script>
  </head>
  <body>
    <redoc spec-url='/openapi.yaml'></redoc>
    <script>
      try { Redoc.init('/openapi.yaml'); } catch (e) {}
    </script>
  </body>
</html>
"""
    return Response(html, mimetype='text/html')

# בדיקת קונפיגורציה בהפעלה
def check_configuration():
    """בדיקת משתני סביבה נדרשים"""
    required_vars = {
        'MONGODB_URL': MONGODB_URL,
        'BOT_TOKEN': BOT_TOKEN,
        'BOT_USERNAME': BOT_USERNAME
    }
    
    missing = []
    for var_name, var_value in required_vars.items():
        if not var_value:
            missing.append(var_name)
            logger.warning("Environment variable is not configured: %s", var_name, extra={"var_name": var_name})
    
    if missing:
        logger.warning("Missing required environment variables: %s", ", ".join(missing), extra={"missing": missing})
        logger.warning("Please configure them in Render Dashboard or .env file")
    
    # בדיקת חיבור ל-MongoDB
    if MONGODB_URL:
        try:
            test_client = MongoClient(MONGODB_URL, serverSelectionTimeoutMS=5000)
            test_client.server_info()
            logger.info("MongoDB connection successful")
            test_client.close()
        except Exception as e:
            logger.warning("MongoDB connection failed", exc_info=e)
    
    return len(missing) == 0


def run_dev_server() -> None:
    """שרת הפיתוח של Flask, להרצה ישירה של הקובץ (``python app.py``).

    בלוק השם שבראש הקובץ קורא לפונקציה הזו מתוך ``webapp.app``, אחרי שהקובץ נטען פעם אחת בשמו.
    השרת מאזין ל-``127.0.0.1``: עם ``DEBUG=true`` הוא מגיש גם את הדיבאגר של Werkzeug, ולכן פתיחה
    לרשת דורשת ``WEBAPP_DEV_HOST`` מפורש. בגוניקורן הפונקציה לא נקראת — כתובת ההאזנה שם נקבעת
    ב-``scripts/start_webapp.sh``.
    """
    logger.info("Starting Code Keeper Web App...")
    logger.info("BOT_USERNAME: %s", BOT_USERNAME)
    logger.info("DATABASE_NAME: %s", DATABASE_NAME)
    log_webapp_url_status(logger, service="webapp")
    log_legacy_redirect_status(logger)

    if check_configuration():
        logger.info("Configuration check passed")
    else:
        logger.warning("Configuration issues detected")

    host = (os.getenv("WEBAPP_DEV_HOST") or "").strip() or "127.0.0.1"
    port = int(os.getenv('PORT', 5000))
    app.run(host=host, port=port, debug=os.getenv('DEBUG', 'false').lower() == 'true')
