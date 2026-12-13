"""
Personal Backup API — ייצוא ושחזור גיבוי אישי.

Endpoints:
- GET  /api/backup/export           — הורדת ZIP עם כל נתוני המשתמש
- POST /api/backup/restore          — שחזור נתונים מקובץ ZIP (סינכרוני)
- POST /api/backup/restore-async    — שחזור ברקע עם דיווח התקדמות
- GET  /api/backup/restore-progress/<id> — מצב התקדמות שחזור
"""
from __future__ import annotations

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import wraps

from pymongo.errors import DuplicateKeyError

from flask import Blueprint, jsonify, request, send_file, session

logger = logging.getLogger(__name__)

try:
    from observability import emit_event
except Exception:

    def emit_event(event: str, severity: str = "info", **fields):
        return None


try:
    from observability_instrumentation import traced
except Exception:

    def traced(*_a, **_k):
        def _inner(f):
            return f

        return _inner


backup_bp = Blueprint("backup", __name__)

# --- Async restore state (MongoDB-backed, multi-worker safe) ---
_restore_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="restore")
_RESTORE_TTL_SECONDS = 3600  # MongoDB TTL — ניקוי אוטומטי אחרי שעה


def _ensure_restore_indexes():
    """יוצר TTL index + unique partial index על restore_jobs (idempotent).

    **שניהם התנהגות, לא ביצועים.** האינדקס הייחודי הוא מה שמתיר שחזור רץ אחד למשתמש (``_claim_restore``) — ובלעדיו
    שני שחזורים מקבילים עוברים יחד את בדיקות "כבר קיים" של השירות וכותבים פעמיים. ה-TTL הוא מה שמשחרר תביעה של
    שחזור שהתהליך שלו מת באמצע — ובלעדיו המשתמש לא יוכל לשחזר שוב לעולם. ``create_index`` על אינדקס זהה שכבר קיים
    אינו זורק, ולכן חריגה כאן היא כשל אמיתי (התנגשות במפרט, או מסד שאינו זמין), ונרשמת כשגיאה.
    """
    db = _get_db()
    try:
        db.db.restore_jobs.create_index(
            "created_at", expireAfterSeconds=_RESTORE_TTL_SECONDS,
            name="restore_jobs_ttl",
        )
    except Exception:
        logger.error("restore_jobs: creating the TTL index failed; a stuck restore claim will not expire", exc_info=True)

    try:
        # Unique partial index — מונע שני restore-ים במקביל לאותו משתמש
        db.db.restore_jobs.create_index(
            "user_id",
            unique=True,
            partialFilterExpression={"status": "running"},
            name="restore_jobs_one_running_per_user",
        )
    except Exception:
        logger.error(
            "restore_jobs: creating the one-running-restore-per-user index failed; "
            "two restores of the same user can run at once",
            exc_info=True,
        )


#: התשובה כששחזור אחר של אותו משתמש עדיין רץ — אותה בשני הראוטים.
_RESTORE_RUNNING_ERROR = "שחזור כבר רץ — המתן לסיומו"


def _claim_restore(user_id) -> str | None:
    """תובע את השחזור של המשתמש: מחזיר מזהה של job חדש, או ``None`` כששחזור אחר שלו עדיין רץ.

    **כל ראוט שקורא ל-``restore_user_data`` עובר כאן קודם**, הסינכרוני והאסינכרוני. האכיפה במסד: ``insert_one`` של
    job ב-``status: running`` נדחה ב-``DuplicateKeyError`` כשכבר יש כזה למשתמש (``restore_jobs_one_running_per_user``).
    התביעה משתחררת ב-``_finish_restore_job``, או ב-TTL כשהתהליך מת באמצע. עד דצמבר 2026 רק הראוט האסינכרוני תבע,
    ושחזור דרך ``/api/backup/restore`` יכול היה לרוץ במקביל לשחזור אחר של אותו משתמש — ולכתוב פעמיים כל מה
    שהשירות בודק לפני שהוא כותב.
    """
    restore_id = uuid.uuid4().hex[:12]
    try:
        _create_restore_job(restore_id, user_id)
    except DuplicateKeyError:
        return None
    return restore_id


def _finish_restore_job(restore_id: str, result) -> None:
    """משחרר את התביעה: ``done`` כשהשירות החזיר סיכום שאינו ``ok: False``, ואחרת ``error``."""
    if isinstance(result, dict) and result.get("ok") is not False:
        _complete_restore_job(restore_id, "done", result, "השחזור הושלם")
    else:
        _complete_restore_job(restore_id, "error", result, "שגיאה בשחזור")


def _create_restore_job(restore_id: str, user_id) -> None:
    db = _get_db()
    db.db.restore_jobs.insert_one({
        "_id": restore_id,
        "user_id": int(user_id),
        "status": "running",
        "progress": 0,
        "step": "מתחיל שחזור...",
        "result": None,
        "created_at": datetime.now(timezone.utc),
    })


def _update_restore_progress(restore_id: str, progress: int, step: str) -> None:
    try:
        db = _get_db()
        db.db.restore_jobs.update_one(
            {"_id": restore_id},
            {"$set": {"progress": progress, "step": step}},
        )
    except Exception:
        pass  # best-effort — אל תשבור את ה-restore בגלל עדכון progress


def _complete_restore_job(restore_id: str, status: str, result, step: str) -> None:
    try:
        db = _get_db()
        update_fields = {
            "status": status,
            "result": result,
            "step": step,
            "completed_at": datetime.now(timezone.utc),
        }
        # בהצלחה: progress = 100. בשגיאה: לא משנים — שומרים על ה-progress שהגיע אליו
        if status == "done":
            update_fields["progress"] = 100
        db.db.restore_jobs.update_one(
            {"_id": restore_id},
            {"$set": update_fields},
        )
    except Exception:
        logger.exception("Failed to update restore job %s to status %s", restore_id, status)


def _get_restore_job(restore_id: str, user_id):
    db = _get_db()
    return db.db.restore_jobs.find_one(
        {"_id": restore_id, "user_id": int(user_id)},
    )

# Per-route upload limit (avoid global MAX_CONTENT_LENGTH side effects)
@backup_bp.before_request
def _limit_restore_upload_size():
    try:
        # Limit restore endpoints (both sync and async); export is GET anyway.
        if request.endpoint in ("backup.restore_backup", "backup.restore_backup_async"):
            request.max_content_length = MAX_UPLOAD_SIZE
    except Exception:
        pass


def _require_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return jsonify({"ok": False, "error": "נדרש להתחבר"}), 401
        return f(*args, **kwargs)

    return decorated


def _get_db():
    # חשוב: PersonalBackupService מצפה ל-DatabaseManager (database/manager.py),
    # ולא ל-pymongo Database שמוחזר מ-webapp.app.get_db().
    from database import db as _db

    return _db


def _get_backup_service():
    from services.personal_backup_service import PersonalBackupService

    return PersonalBackupService(_get_db())


# גודל מקסימלי לקובץ ZIP (100MB)
MAX_UPLOAD_SIZE = 100 * 1024 * 1024


@backup_bp.route("/api/backup/export", methods=["GET"])
@_require_auth
@traced("backup.export")
def export_backup():
    """ייצוא גיבוי אישי כ-ZIP."""
    user_id = session["user_id"]

    try:
        service = _get_backup_service()
        buffer = service.export_user_data(int(user_id))

        # שם קובץ עם תאריך
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        filename = f"codebot_backup_{user_id}_{ts}.zip"

        response = send_file(
            buffer,
            mimetype="application/zip",
            as_attachment=True,
            download_name=filename,
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    except Exception as e:
        logger.error(f"שגיאה בייצוא גיבוי: {e}")
        emit_event(
            "personal_backup_export_error",
            severity="error",
            user_id=int(user_id),
            error=str(e),
        )
        return jsonify({"ok": False, "error": "שגיאה ביצירת הגיבוי"}), 500


@backup_bp.route("/api/backup/restore", methods=["POST"])
@_require_auth
@traced("backup.restore")
def restore_backup():
    """שחזור מגיבוי ZIP."""
    user_id = session["user_id"]

    # בדיקת קובץ
    if "file" not in request.files:
        return jsonify({"ok": False, "error": "לא נבחר קובץ"}), 400

    uploaded = request.files["file"]
    if not uploaded.filename:
        return jsonify({"ok": False, "error": "לא נבחר קובץ"}), 400

    if not uploaded.filename.lower().endswith(".zip"):
        return jsonify({"ok": False, "error": "יש להעלות קובץ ZIP בלבד"}), 400

    # הגנה: אל תקרא קובץ ענק לזיכרון לפני בדיקת גודל
    try:
        content_len = int(request.content_length or 0)
    except Exception:
        content_len = 0
    if content_len and content_len > MAX_UPLOAD_SIZE:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": f"הקובץ גדול מדי (מקסימום {MAX_UPLOAD_SIZE // (1024*1024)}MB)",
                }
            ),
            413,
        )

    # קריאת התוכן עד MAX_UPLOAD_SIZE+1 כדי לזהות חריגה בלי OOM
    try:
        zip_bytes = uploaded.stream.read(MAX_UPLOAD_SIZE + 1)
    except Exception:
        # fallback
        zip_bytes = uploaded.read(MAX_UPLOAD_SIZE + 1)
    if len(zip_bytes) > MAX_UPLOAD_SIZE:
        return (
            jsonify(
                {
                    "ok": False,
                    "error": f"הקובץ גדול מדי (מקסימום {MAX_UPLOAD_SIZE // (1024*1024)}MB)",
                }
            ),
            413,
        )

    # פרמטרים
    overwrite = request.form.get("overwrite", "false").lower() in ("true", "1", "yes")

    # אותה תביעה של ``restore_backup_async`` — שחזור רץ אחד למשתמש, בשני הראוטים (``_claim_restore``).
    restore_id = _claim_restore(user_id)
    if restore_id is None:
        return jsonify({"ok": False, "error": _RESTORE_RUNNING_ERROR}), 409

    result = None
    try:
        service = _get_backup_service()
        result = service.restore_user_data(int(user_id), zip_bytes, overwrite=overwrite)
        return jsonify(result)

    except Exception as e:
        logger.error(f"שגיאה בשחזור גיבוי: {e}")
        emit_event(
            "personal_backup_restore_error",
            severity="error",
            user_id=int(user_id),
            error=str(e),
        )
        return jsonify({"ok": False, "error": "שגיאה בשחזור הגיבוי"}), 500

    finally:
        _finish_restore_job(restore_id, result)


# --- Async restore ---

def _run_restore_in_background(restore_id: str, user_id: int, zip_bytes: bytes, overwrite: bool):
    """רץ ב-thread — מבצע שחזור ומעדכן progress ב-MongoDB."""
    def _progress(pct: int, step: str):
        _update_restore_progress(restore_id, pct, step)

    result = None
    try:
        service = _get_backup_service()
        result = service.restore_user_data(
            int(user_id), zip_bytes, overwrite=overwrite, progress_cb=_progress,
        )
    except Exception as e:
        logger.error(f"שגיאה בשחזור אסינכרוני: {e}")
        result = {"ok": False, "error": str(e)}

    _finish_restore_job(restore_id, result)


@backup_bp.route("/api/backup/restore-async", methods=["POST"])
@_require_auth
@traced("backup.restore_async")
def restore_backup_async():
    """שחזור מגיבוי ZIP — רץ ברקע עם דיווח התקדמות."""
    user_id = session["user_id"]

    # בדיקת קובץ (אותה לוגיקה כמו restore רגיל)
    if "file" not in request.files:
        return jsonify({"ok": False, "error": "לא נבחר קובץ"}), 400

    uploaded = request.files["file"]
    if not uploaded.filename:
        return jsonify({"ok": False, "error": "לא נבחר קובץ"}), 400

    if not uploaded.filename.lower().endswith(".zip"):
        return jsonify({"ok": False, "error": "יש להעלות קובץ ZIP בלבד"}), 400

    try:
        content_len = int(request.content_length or 0)
    except Exception:
        content_len = 0
    if content_len and content_len > MAX_UPLOAD_SIZE:
        return (
            jsonify({"ok": False, "error": f"הקובץ גדול מדי (מקסימום {MAX_UPLOAD_SIZE // (1024*1024)}MB)"}),
            413,
        )

    try:
        zip_bytes = uploaded.stream.read(MAX_UPLOAD_SIZE + 1)
    except Exception:
        zip_bytes = uploaded.read(MAX_UPLOAD_SIZE + 1)
    if len(zip_bytes) > MAX_UPLOAD_SIZE:
        return (
            jsonify({"ok": False, "error": f"הקובץ גדול מדי (מקסימום {MAX_UPLOAD_SIZE // (1024*1024)}MB)"}),
            413,
        )

    overwrite = request.form.get("overwrite", "false").lower() in ("true", "1", "yes")

    # יצירת restore job ב-MongoDB — atomic claim דרך unique partial index (``_claim_restore``)
    restore_id = _claim_restore(user_id)
    if restore_id is None:
        return jsonify({"ok": False, "error": _RESTORE_RUNNING_ERROR}), 409

    _restore_executor.submit(_run_restore_in_background, restore_id, int(user_id), zip_bytes, overwrite)

    return jsonify({"ok": True, "restore_id": restore_id})


@backup_bp.route("/api/backup/restore-progress/<restore_id>", methods=["GET"])
@_require_auth
@traced("backup.restore_progress")
def restore_progress(restore_id):
    """מחזיר מצב התקדמות שחזור (מ-MongoDB — multi-worker safe)."""
    user_id = session["user_id"]

    entry = _get_restore_job(restore_id, user_id)
    if not entry:
        return jsonify({"ok": False, "error": "שחזור לא נמצא"}), 404

    resp = {
        "ok": True,
        "status": entry["status"],
        "progress": entry["progress"],
        "step": entry["step"],
    }
    if entry["status"] in ("done", "error"):
        resp["result"] = entry.get("result")

    return jsonify(resp)

