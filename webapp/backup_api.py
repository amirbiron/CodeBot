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
from typing import Any

from bson.errors import InvalidDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from flask import Blueprint, jsonify, request, send_file, session

from services.personal_backup_service import MAX_RESTORE_ZIP_SIZE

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


#: שני האינדקסים ש-``_claim_restore`` נשען עליהם — השם והמפרט, פעם אחת: גם ``create_index`` וגם האימות בקריאה החוזרת.
_RESTORE_TTL_INDEX = "restore_jobs_ttl"
_RESTORE_ONE_RUNNING_INDEX = "restore_jobs_one_running_per_user"
_RESTORE_RUNNING_FILTER = {"status": "running"}

#: האינדקסים אומתו במסד בתהליך הזה. מוצב ``True`` רק אחרי אימות, ולעולם אינו חוזר ל-``False`` — ובכשל אינו מוצב
#: בכלל, כך שהשחזור הבא מנסה שוב (``lazy-init-guard-publish-order``: השומר הוא הערך עצמו, וכשל אינו מרעיל אותו).
_restore_indexes_ready = False


def _ensure_restore_indexes() -> bool:
    """יוצר TTL index + unique partial index על restore_jobs (idempotent). ``True`` רק אחרי שקריאה חוזרת מהמסד אישרה
    את שניהם, במפרט הנכון — ערך ההחזרה של ``create_index`` אינו אימות.

    **שניהם התנהגות, לא ביצועים.** האינדקס הייחודי הוא מה שמתיר שחזור רץ אחד למשתמש (``_claim_restore``) — ובלעדיו
    שני שחזורים מקבילים עוברים יחד את בדיקות "כבר קיים" של השירות וכותבים פעמיים. ה-TTL הוא מה שמשחרר תביעה של
    שחזור שהתהליך שלו מת באמצע — ובלעדיו המשתמש לא יוכל לשחזר שוב לעולם. ``create_index`` על אינדקס זהה שכבר קיים
    אינו זורק, ולכן חריגה כאן היא כשל אמיתי (התנגשות במפרט, או מסד שאינו זמין), ונרשמת כשגיאה. רק ``PyMongoError``
    נתפס — הסיכון שהמצב "לא מוכן" הוצהר בשבילו; חריגה אחרת היא באג, ועולה.

    נקרא בעליית הוובאפ (``webapp/app.py``), ושוב לפני כל תביעה עד שהצליח (``_claim_restore``) — כך מסד שלא היה זמין
    בעלייה אינו משאיר את התהליך בלי האינדקסים עד הפריסה הבאה.
    """
    global _restore_indexes_ready
    dbm = _get_db()
    if not dbm.has_real_database:
        # מצב NoOp: ``create_index`` מחזיר ``None`` בלי לעשות דבר, ואין ``index_information``. לא "מוכן" — הקריאה הראשונה
        # אחרי שהחיבור חוזר מאמתת מחדש.
        logger.warning("restore_jobs: no real database yet; the indexes are not verified")
        return False
    coll = dbm.db.restore_jobs
    try:
        coll.create_index("created_at", expireAfterSeconds=_RESTORE_TTL_SECONDS, name=_RESTORE_TTL_INDEX)
    except PyMongoError:
        logger.error("restore_jobs: creating the TTL index failed; a stuck restore claim will not expire", exc_info=True)
        return False
    try:
        # Unique partial index — מונע שני restore-ים במקביל לאותו משתמש
        coll.create_index(
            "user_id", unique=True, partialFilterExpression=_RESTORE_RUNNING_FILTER, name=_RESTORE_ONE_RUNNING_INDEX,
        )
    except PyMongoError:
        logger.error(
            "restore_jobs: creating the one-running-restore-per-user index failed; "
            "two restores of the same user can run at once",
            exc_info=True,
        )
        return False
    try:
        info = coll.index_information()
    except PyMongoError:
        logger.error("restore_jobs: reading the indexes back failed", exc_info=True)
        return False
    ttl = info.get(_RESTORE_TTL_INDEX) or {}
    one = info.get(_RESTORE_ONE_RUNNING_INDEX) or {}
    ready = (
        ttl.get("expireAfterSeconds") == _RESTORE_TTL_SECONDS
        and one.get("unique") is True
        and dict(one.get("partialFilterExpression") or {}) == _RESTORE_RUNNING_FILTER
    )
    if not ready:
        logger.error("restore_jobs: the indexes read back do not match their spec; restores stay refused")
        return False
    _restore_indexes_ready = True
    return True


#: התשובה כששחזור אחר של אותו משתמש עדיין רץ — אותה בשני הראוטים.
_RESTORE_RUNNING_ERROR = "שחזור כבר רץ — המתן לסיומו"
#: התשובה כשאי אפשר לתבוע — המסד אינו זמין, או שהאינדקסים של ``restore_jobs`` אינם קיימים (הכרעת המשתמש, דצמבר
#: 2026: שחזור בלי ההגנה הוא שחזור שיכול לכתוב פעמיים, או להיתקע על "שחזור כבר רץ" בלי שאיש ישחרר אותו).
_RESTORE_UNAVAILABLE_ERROR = "השחזור לא זמין כרגע — נסו שוב בעוד כמה דקות"


def _claim_restore(user_id) -> tuple[str | None, Any]:
    """תובע את השחזור של המשתמש — ``(מזהה_job, None)``, או ``(None, תשובה)`` לראוט להחזיר כמו שהיא.

    **כל ראוט שקורא ל-``restore_user_data`` עובר כאן קודם**, הסינכרוני והאסינכרוני. האכיפה במסד: ``insert_one`` של
    job ב-``status: running`` נדחה ב-``DuplicateKeyError`` כשכבר יש כזה למשתמש (``restore_jobs_one_running_per_user``)
    ← ``409``. התביעה משתחררת ב-``_finish_restore_job``, או ב-TTL כשהתהליך מת באמצע (שעה אחרי התחילה: שחזור שרץ
    יותר משעה מאבד את התביעה). עד דצמבר 2026 רק הראוט האסינכרוני תבע, ושחזור דרך ``/api/backup/restore`` יכול היה
    לרוץ במקביל לשחזור אחר של אותו משתמש — ולכתוב פעמיים כל מה שהשירות בודק לפני שהוא כותב.

    **בלי האינדקסים אין תביעה** (``_ensure_restore_indexes``, שנקרא כאן עד שהצליח) — ``503``. כך גם בלי מסד אמיתי
    (מצב NoOp, ``has_real_database``) וכשל מסד בתביעה עצמה: ``503`` עם JSON, ולא דף השגיאה של הוובאפ, שהממשק אינו
    יודע לקרוא. רק ``PyMongoError`` נתפס.
    """
    # במצב NoOp ``insert_one`` "מצליח" בלי לכתוב (``inserted_id`` הוא ``None``) — תביעה כזו אינה תביעה, ושחזור מעליה
    # אינו כותב דבר. נבדק בכל תביעה, כי המנהל יכול לעבור למסד אמיתי (או לעלות בלעדיו) אחרי שהאינדקסים כבר אומתו.
    if not _get_db().has_real_database or (not _restore_indexes_ready and not _ensure_restore_indexes()):
        return None, (jsonify({"ok": False, "error": _RESTORE_UNAVAILABLE_ERROR}), 503)
    restore_id = uuid.uuid4().hex[:12]
    try:
        _create_restore_job(restore_id, user_id)
    except DuplicateKeyError:
        return None, (jsonify({"ok": False, "error": _RESTORE_RUNNING_ERROR}), 409)
    except PyMongoError:
        logger.error("restore_jobs: claiming a restore failed (user_id=%s)", user_id, exc_info=True)
        return None, (jsonify({"ok": False, "error": _RESTORE_UNAVAILABLE_ERROR}), 503)
    return restore_id, None


def _finish_restore_job(restore_id: str, result) -> None:
    """משחרר את התביעה: ``done`` כשהשירות החזיר סיכום שאינו ``ok: False``, ואחרת ``error``.

    **תביעה שלא שוחררה חוסמת את המשתמש** — עד ה-TTL, שעה. ולכן כשהכתיבה המלאה נכשלת (למשל סיכום שעובר את תקרת
    המסמך במונגו, ``DocumentTooLarge``) נכתב עדכון קטן: אותו סטטוס, המונים, ובמקום רשימת ההודעות — הודעה אחת שאומרת
    שהסיכום המלא לא נשמר, וכמה הודעות היו בו. לא קיצוץ שקט של הרשימה (``silent-truncation-at-sink``). נכשל גם הוא —
    הכשל בלוג, והתביעה משתחררת ב-TTL.
    """
    ok = isinstance(result, dict) and result.get("ok") is not False
    status, step = ("done", "השחזור הושלם") if ok else ("error", "שגיאה בשחזור")
    if _complete_restore_job(restore_id, status, result, step):
        return
    errors = result.get("errors") if isinstance(result, dict) else None
    small = {
        "ok": ok,
        "restored": result.get("restored") if isinstance(result, dict) else None,
        "errors": [
            f"הסיכום המלא של השחזור לא נשמר ({len(errors) if isinstance(errors, list) else 0} הודעות). "
            "מה ששוחזר נמצא בחשבון."
        ],
    }
    if not ok and isinstance(result, dict) and isinstance(result.get("error"), str):
        # ייתכן שבגלל הטקסט הזה בדיוק הכתיבה המלאה נכשלה (surrogate בודד) — ולכן הוא נכתב רק בצורה שאפשר לקודד.
        small["error"] = result["error"].encode("utf-8", "replace").decode("utf-8")
    if not _complete_restore_job(restore_id, status, small, step):
        logger.error("restore_jobs: releasing restore %s failed twice; it stays claimed until the TTL", restore_id)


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


def _complete_restore_job(restore_id: str, status: str, result, step: str) -> bool:
    """כותב את סוף ה-job. ``False`` כשהכתיבה נכשלה — ``_finish_restore_job`` בודק ומנסה עדכון קטן (K11)."""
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
    except (PyMongoError, InvalidDocument, UnicodeEncodeError):
        # שני כשלים של קידוד המסמך שאינם ``PyMongoError``: ``DocumentTooLarge`` יורש מ-``bson.errors.InvalidDocument``,
        # ומחרוזת עם surrogate בודד — ``json.loads`` מייצר כזו מ-``"\ud800"`` בגיבוי ערוך, והיא נכנסת להודעות דרך שם
        # של פתק או קובץ — זורקת ``UnicodeEncodeError`` מהקידוד של bson (נבדק ב-pymongo 4.15.3).
        logger.exception("Failed to update restore job %s to status %s", restore_id, status)
        return False
    return True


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
            request.max_content_length = _RESTORE_BODY_CAP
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


# גודל מקסימלי לקובץ ZIP — המספר שהשירות מקבל, והייצוא בודק מולו (``MAX_RESTORE_ZIP_SIZE``). עותק נפרד כאן היה
# יכול לסטות ממנו בשקט, ואז גיבוי שהייצוא אישר היה נדחה בהעלאה.
MAX_UPLOAD_SIZE = MAX_RESTORE_ZIP_SIZE

#: מעטפת ה-multipart סביב הקובץ: הגבולות, הכותרות של כל חלק, שם הקובץ והשדה ``overwrite``. נמדד ב-Chromium ב-13.12.2026
#: על אותו ``FormData`` ש-``settings.html`` שולח: 285 בתים עם שם קצר, 535 עם שם של 255 בתים, ו-564 עם מרכאות שהדפדפן
#: מקודד ל-``%22`` — כלומר בערך 280 ועוד שם הקובץ אחרי הקידוד; שם של 255 מרכאות היה מגיע ל-1,045. 4KB הם פי ארבעה מזה.
_MULTIPART_ENVELOPE_MARGIN = 4 * 1024
#: תקרת **גוף הבקשה** — לא תקרת הקובץ. עד דצמבר 2026 גוף הבקשה נבדק מול תקרת הקובץ עצמה, ולכן ZIP שקרוב ל-100MB
#: עבר את בדיקת הייצוא (``MAX_RESTORE_ZIP_SIZE``) ונדחה בהעלאה בגלל המעטפת.
_RESTORE_BODY_CAP = MAX_UPLOAD_SIZE + _MULTIPART_ENVELOPE_MARGIN


def _too_large_response():
    return jsonify({"ok": False, "error": f"הקובץ גדול מדי (מקסימום {MAX_UPLOAD_SIZE // (1024 * 1024)}MB)"}), 413


def _uploaded_restore_zip() -> tuple[bytes | None, Any]:
    """קובץ ה-ZIP מבקשת שחזור — ``(bytes, None)``, או ``(None, תשובה)`` לראוט להחזיר כמו שהיא. משותף לשני הראוטים.

    **שתי תקרות:** גוף הבקשה מול ``_RESTORE_BODY_CAP`` (הקובץ ועוד המעטפת), והקובץ עצמו מול ``MAX_UPLOAD_SIZE`` —
    בקריאה מוגבלת לבתים שאחרי התקרה, כדי לזהות חריגה בלי לטעון קובץ ענק לזיכרון. השירות בודק שוב מול
    ``MAX_RESTORE_ZIP_SIZE``.
    """
    if "file" not in request.files:
        return None, (jsonify({"ok": False, "error": "לא נבחר קובץ"}), 400)
    uploaded = request.files["file"]
    if not uploaded.filename:
        return None, (jsonify({"ok": False, "error": "לא נבחר קובץ"}), 400)
    if not uploaded.filename.lower().endswith(".zip"):
        return None, (jsonify({"ok": False, "error": "יש להעלות קובץ ZIP בלבד"}), 400)
    try:
        content_len = int(request.content_length or 0)
    except Exception:
        content_len = 0
    if content_len and content_len > _RESTORE_BODY_CAP:
        return None, _too_large_response()
    try:
        zip_bytes = uploaded.stream.read(MAX_UPLOAD_SIZE + 1)
    except Exception:
        # fallback
        zip_bytes = uploaded.read(MAX_UPLOAD_SIZE + 1)
    if len(zip_bytes) > MAX_UPLOAD_SIZE:
        return None, _too_large_response()
    return zip_bytes, None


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

    zip_bytes, refusal = _uploaded_restore_zip()
    if refusal is not None:
        return refusal

    # פרמטרים
    overwrite = request.form.get("overwrite", "false").lower() in ("true", "1", "yes")

    # אותה תביעה של ``restore_backup_async`` — שחזור רץ אחד למשתמש, בשני הראוטים (``_claim_restore``).
    restore_id, refusal = _claim_restore(user_id)
    if refusal is not None:
        return refusal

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
    zip_bytes, refusal = _uploaded_restore_zip()
    if refusal is not None:
        return refusal

    overwrite = request.form.get("overwrite", "false").lower() in ("true", "1", "yes")

    # יצירת restore job ב-MongoDB — atomic claim דרך unique partial index (``_claim_restore``)
    restore_id, refusal = _claim_restore(user_id)
    if refusal is not None:
        return refusal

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

