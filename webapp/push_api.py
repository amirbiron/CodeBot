from __future__ import annotations

from flask import Blueprint, jsonify, request, session
from dataclasses import dataclass, field
from functools import wraps
from typing import Any, Callable, Dict, NamedTuple, Optional, Tuple
from datetime import datetime, timezone, timedelta
import os
import hashlib
import logging
import re
import unicodedata

# מה נחשב תזכורת פעילה — הגדרה אחת לשלושת הצרכנים. השולח כבר סינן
# ``ack_at`` נכון; הייבוא כאן הוא כדי שלא יהיה עותק שיסטה בפעם הבאה.
from note_reminder_state import active_reminder_filter
# שרשורי תגובות: סוג האירוע, שם הכותב והקריאה של התגובות — מהמודול המשותף.
import note_threads as nt
# רשימת דפוסי הסודות האחת (``mcp_server/redaction.py``, מודול טהור). גוף התראה
# מוצג גם במסך הנעילה, ותגובה של סוכן היא טקסט חופשי.
from mcp_server.redaction import redact_secrets
from sticky_notes_target import NOTE_LABEL_FIELDS, note_label
# המארח של הכתובת הקנונית — לכלל הכפילות של מנויים מכתובת ישנה (``_retire_legacy_duplicates``).
from webapp_url import normalize_host, webapp_host

# כשל מסד בהכנת בונה של סוג אירוע — הסיכון היחיד שמסלול "נשאר לסבב הבא" הוצהר בשבילו.
# ייבוא עמיד, כמו ב-``sticky_notes_api``: בסביבות stub אין pymongo, ומחלקה מקומית שלא
# תיזרק לעולם עדיפה על ייבוא שמפיל את המודול.
try:  # type: ignore
    from pymongo.errors import PyMongoError  # type: ignore
except Exception:  # pragma: no cover
    class PyMongoError(Exception):  # type: ignore
        pass

logger = logging.getLogger(__name__)


def get_db():
    from webapp.app import get_db as _get_db  # lazy import to avoid circulars
    return _get_db()


push_bp = Blueprint("push_api", __name__, url_prefix="/api/push")

_INDEX_READY = False

# --- Lightweight in-memory SW report buffer (debug aid) ---
# We intentionally keep this small and lossy: it's only for quick debugging
# when users don't have access to DevTools or server logs.
_SW_REPORTS_MAX = 80
_SW_REPORTS: list[dict[str, Any]] = []

def _append_sw_report(item: dict[str, Any]) -> None:
    try:
        _SW_REPORTS.append(item)
        # Keep only last N
        if len(_SW_REPORTS) > _SW_REPORTS_MAX:
            del _SW_REPORTS[: max(0, len(_SW_REPORTS) - _SW_REPORTS_MAX)]
    except Exception:
        pass

def _persist_sw_report_to_db(doc: dict[str, Any]) -> None:
    """Best-effort persistence for SW reports (for multi-worker setups)."""
    try:
        db = get_db()
    except Exception:
        return
    try:
        coll = db.sw_push_reports
    except Exception:
        return
    try:
        coll.insert_one(doc)
    except Exception:
        return


def _env_positive_int(name: str, default: int) -> int:
    try:
        raw = os.getenv(name)
        if raw is None:
            return default
        raw = raw.strip()
        if not raw:
            return default
        value = int(raw)
        return value if value > 0 else default
    except Exception:
        return default


_PUSH_DELIVERY_TTL_SECONDS = _env_positive_int("PUSH_DELIVERY_TTL_SECONDS", 900)

#: תקרת זמן לקריאת ``pywebpush`` אחת, בשניות.
#:
#: ‏``pywebpush`` **אינו** מגן מעצמו. חתימת ``webpush()`` מגדירה
#: ``timeout: Union[None, float] = None``, והערך מועבר הלאה תמיד — גם כשהוא
#: ``None``. לכן ברירת המחדל ``10000`` שב-``send()`` (``kwargs.pop("timeout",
#: 10000)``) אינה חלה לעולם, ומה שמגיע ל-``requests.post`` הוא ``timeout=None``:
#: המתנה בלי גבול. (מקור: ``pywebpush/__init__.py`` גרסה 2.2.0, שורות 366,
#: 379, 425 ו-533.)
#:
#: הנזק אינו התראה אחת שמתעכבת: ``push-sender`` הוא **חוט יחיד**, ולכן מנוי
#: אחד שנתקע עוצר את כל התזכורות של כל המשתמשים. המסלול המרוחק חסום ממילא
#: ב-``PUSH_DELIVERY_TIMEOUT_SECONDS``; זה הערך המקביל למסלול המקומי.
#:
#: עשר שניות נדיבות בהרבה ממסירה תקינה (שירותי פוש עונים במאות מילישניות),
#: וקצרות מספיק כדי שסבב שלם יישאר מתחת ל-``PUSH_CLAIM_TTL_SECONDS``.
#: פסילה בטעות אינה מאבדת התראה: כשל משאיר את הדגל דלוק, והסבב הבא מנסה שוב.
_PUSH_LOCAL_TIMEOUT_SECONDS = _env_positive_int("PUSH_LOCAL_TIMEOUT_SECONDS", 10)
_PUSH_TEST_TTL_SECONDS = _env_positive_int("PUSH_TEST_TTL_SECONDS", 120)
_PUSH_DELIVERY_URGENCY = (os.getenv("PUSH_DELIVERY_URGENCY") or "high").strip().lower()
if _PUSH_DELIVERY_URGENCY not in {"very-low", "low", "normal", "high"}:
    _PUSH_DELIVERY_URGENCY = "high"


def _ensure_indexes() -> None:
    global _INDEX_READY
    if _INDEX_READY:
        return
    try:
        db = get_db()
        coll = db.push_subscriptions
        try:
            from pymongo import ASCENDING, IndexModel  # type: ignore

            models = [
                IndexModel([("user_id", ASCENDING), ("endpoint", ASCENDING)], name="user_endpoint_unique", unique=True),
                IndexModel([("user_id", ASCENDING), ("created_at", ASCENDING)], name="user_created_idx"),
            ]
            coll.create_indexes(models)
        except Exception:
            try:
                coll.create_index([("user_id", 1), ("endpoint", 1)], name="user_endpoint_unique", unique=True)
            except Exception:
                pass
            try:
                coll.create_index([("user_id", 1), ("created_at", 1)], name="user_created_idx")
            except Exception:
                pass
        _INDEX_READY = True
    except Exception:
        # Never fail request due to index creation
        pass


def _session_user_id():
    """Return current session user id as int when possible, else string."""
    try:
        uid = session.get("user_id")
        try:
            return int(uid)  # type: ignore[arg-type]
        except Exception:
            return str(uid or "")
    except Exception:
        return ""


def _user_id_variants(uid):
    """Return list of possible representations for DB queries (int/str)."""
    variants: set = set()
    try:
        variants.add(uid)
    except Exception:
        pass
    try:
        variants.add(int(uid))
    except Exception:
        pass
    try:
        variants.add(str(uid))
    except Exception:
        pass
    return list(variants)


def require_auth(f):
    @wraps(f)
    def _inner(*args, **kwargs):
        if "user_id" not in session:
            return jsonify({"ok": False, "error": "Unauthorized"}), 401
        return f(*args, **kwargs)

    return _inner


def _coerce_vapid_pair() -> tuple[str, str]:
    """Return (public, private) VAPID keys from ENV.

    Supports either raw base64url strings or a JSON blob pasted into the env
    by mistake (e.g. output of `web-push generate-vapid-keys`).
    """
    # IMPORTANT: keep public/private from the same keypair source (avoid mismatches).
    # - If both WORKER_* keys exist, use them.
    # - Else use VAPID_* keys.
    worker_pub = (os.getenv("WORKER_VAPID_PUBLIC_KEY") or "").strip()
    worker_prv = (os.getenv("WORKER_VAPID_PRIVATE_KEY") or "").strip()
    server_pub = (os.getenv("VAPID_PUBLIC_KEY") or "").strip()
    server_prv = (os.getenv("VAPID_PRIVATE_KEY") or "").strip()

    if worker_pub and worker_prv:
        pub, prv = worker_pub, worker_prv
    else:
        # Prefer server pair for local pywebpush; if only public is needed (client),
        # other parts of the code can still safely use pub even when prv is empty.
        pub, prv = server_pub, server_prv
        # In remote-worker mode it's still valid to expose WORKER_VAPID_PUBLIC_KEY
        # as the subscription key even if server_prv is missing.
        if worker_pub and not pub:
            pub = worker_pub
    try:
        import json as _json  # defer import
        blob = None
        if pub.startswith("{") and '"publicKey"' in pub:
            blob = pub
        elif prv.startswith("{") and '"privateKey"' in prv:
            blob = prv
        if blob:
            data = _json.loads(blob)
            pub = str(data.get("publicKey", pub) or pub).strip()
            prv = str(data.get("privateKey", prv) or prv).strip()
    except Exception:
        pass
    # strip wrapping quotes if any
    try:
        if pub.startswith('"') and pub.endswith('"') and len(pub) > 2:
            pub = pub[1:-1]
    except Exception:
        pass
    try:
        if prv.startswith('"') and prv.endswith('"') and len(prv) > 2:
            prv = prv[1:-1]
    except Exception:
        pass
    return pub, prv


def _remote_delivery_cfg() -> dict[str, object]:
    """Read remote delivery configuration from environment.

    Returns dict with keys: enabled (bool), url (str), token (str), timeout (float).
    """
    try:
        enabled = (os.getenv("PUSH_REMOTE_DELIVERY_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"})
        url = (os.getenv("PUSH_DELIVERY_URL") or "").strip()
        token = (os.getenv("PUSH_DELIVERY_TOKEN") or "").strip()
        timeout_s = float(os.getenv("PUSH_DELIVERY_TIMEOUT_SECONDS", "3") or "3")
        if enabled and (not url or not token):
            # Missing essentials disables remote path safely
            enabled = False
        return {"enabled": enabled, "url": url, "token": token, "timeout": timeout_s}
    except Exception:
        return {"enabled": False, "url": "", "token": "", "timeout": 3.0}


def _hash_endpoint(ep: str) -> str:
    try:
        return hashlib.sha256((ep or "").encode("utf-8")).hexdigest()[:12]
    except Exception:
        return ""


# docs:push-legacy-origin:start — הקטע מוטמע בתיעוד (docs/deployment/workers.rst); אל תסיר את הסימון
# מנוי push שייך לכתובת שבה הוא נרשם: כל כתובת מקבלת מהדפדפן Service Worker משלה ומנוי משלו, עם endpoint אחר. משתמש
# שהפעיל התראות בכתובת הישנה של ה-WebApp, ואחרי המעבר ל-``codekeeper.dev`` מפעיל אותן שוב באותו מכשיר, מחזיק שני
# מנויים — ומקבל כל התראה פעמיים. השרת לא יכול לדעת ששני endpoints הם אותו מכשיר, ולכן כל מנוי שומר מאיזו כתובת נרשם
# (``origin_host``) ומאיזה דפדפן (``user_agent``), ו-:func:`_retire_legacy_duplicates` מוחק מנוי מכתובת אחרת שה-user
# agent שלו זהה למנוי בכתובת הקנונית: כנראה אותו דפדפן באותו מכשיר. מכשיר אחר, עם user agent אחר, ממשיך לקבל התראות
# דרך הכתובת הישנה. user agent שהשתנה בינתיים (עדכון דפדפן) משאיר כפילות — זה המחיר של כלל שלא מוחק מכשיר שלא עבר.
#
# מנוי שנרשם לפני שהשדות האלה נוספו לא נושא אותם. מה שמשלים אותם הוא הדיווח של ה-Service Worker (``sw_report``): הוא
# יוצא מהכתובת שבה המנוי נרשם, עם ה-user agent של הדפדפן ועם ``endpoint_hash`` של המנוי —
# ו-:func:`_record_reporting_device` כותב לפיהם את השדות, ומריץ את אותו כלל. גם כשה-session של הכתובת הישנה כבר פג
# (מכשיר שלא קיבל התראה חודש): אז רק שדות חסרים נכתבים, ורק למנוי שנרשם לפני השינוי. כך כפילות נפתרת בכל צד שמגיע
# ראשון: בהפעלה בכתובת החדשה, או בהתראה הבאה שהמנוי הישן מקבל.
_LEGACY_RETIRED_EVENT = "push_legacy_subscriptions_retired"
# docs:push-legacy-origin:end


def _request_origin_host() -> str:
    """המארח שהבקשה הגיעה אליו — הכתובת שבה הדפדפן מחזיק את המנוי — מנורמל כמו ``webapp_host()``
    (``normalize_host``: אותיות קטנות, ובלי ``:443``), כדי שההשוואה ביניהם לא תיכשל על צורת הכתיבה."""
    return normalize_host(str(request.host or ""))


def _request_user_agent() -> str:
    return str(request.headers.get("User-Agent") or "")


def _retire_legacy_duplicates(db, user_id: Any, *, user_agent: str, canonical_host: str, keep_endpoint: Optional[str] = None) -> int:
    """מוחק את המנויים של המשתמש שידוע שנרשמו בכתובת אחרת מ-``canonical_host``, וה-user agent שלהם הוא ``user_agent``. מחזיר כמה נמחקו.

    מנוי בלי ``origin_host`` לא נמחק: לא ידוע מאיפה הוא, ו-:func:`_record_reporting_device` ישלים את השדה כשה-Service
    Worker שלו ידווח. ``keep_endpoint`` — המנוי שזה עתה נשמר — לא נמחק גם אם נשאר בו ``origin_host`` אחר.
    הכלל המלא, וההנמקה, בהערה שמעל ``_LEGACY_RETIRED_EVENT``.
    """
    if not user_agent or not canonical_host:
        return 0
    filt: Dict[str, Any] = {
        "user_id": {"$in": _user_id_variants(user_id)},
        "user_agent": user_agent,
        "origin_host": {"$exists": True, "$ne": canonical_host},
    }
    if keep_endpoint:
        filt["endpoint"] = {"$ne": keep_endpoint}
    result = db.push_subscriptions.delete_many(filt)
    return int(getattr(result, "deleted_count", 0) or 0)


def _emit_legacy_retired(user_id: Any, retired: int, *, trigger: str) -> None:
    if retired <= 0:
        return
    try:
        from observability import emit_event  # type: ignore

        emit_event(_LEGACY_RETIRED_EVENT, severity="info", user_id=str(user_id), retired=retired, trigger=trigger)
    except Exception:
        # כמו שאר האירועים בקובץ: כשל במערכת האירועים לא מכשיל את הבקשה. הלוג נשאר, כדי שמחיקה לא תעבור בלי עקבה.
        logger.warning(
            "push: could not emit %s (retired=%s, trigger=%s)", _LEGACY_RETIRED_EVENT, retired, trigger, exc_info=True
        )


def _record_reporting_device(db, user_id: Any, endpoint_hash: str, *, user_agent: str, origin_host: str) -> int:
    """משלים ``user_agent`` ו-``origin_host`` למנוי שה-Service Worker שלו דיווח, ומריץ עליו את כלל הכפילות. מחזיר כמה מנויים נמחקו.

    המנוי מזוהה לפי ``endpoint_hash`` — הדיווח לא נושא את ה-endpoint עצמו — ובלי התאמה יחידה לא נכתב כלום.
    ``origin_host`` נכתב רק כשהוא חסר: המנוי שייך לכתובת שבה נרשם, וה-Service Worker מדווח ממנה.

    **עם session** (``user_id``): המנוי נבחר מתוך המנויים של המשתמש, ו-``user_agent`` מתעדכן גם כשהוא שונה, כדי שעדכון
    דפדפן לא ישאיר את ההשוואה על ערך ישן.

    **בלי session** (``user_id`` הוא ``None``): ה-session של הכתובת הישנה קבוע ל-30 יום ומתחדש רק בבקשה, וההתחברות
    הקבועה (``remember_me``) היא בחירה של המשתמש. מכשיר שלא קיבל התראה חודש מדווח בלי משתמש — ובלי המסלול הזה, מנוי
    שנרשם לפני שהשדות נוספו היה נשאר כפילות לתמיד, גם אחרי שאותו דפדפן נרשם בכתובת הקנונית. לכן המנוי נבחר מתוך
    המנויים שאין להם ``user_agent`` בלבד — אלה שנרשמו לפני השינוי — ורק כשהדיווח הגיע מכתובת שאינה הקנונית, כי מנוי
    כזה נרשם בהכרח בכתובת קודמת. נכתבים רק שדות חסרים, ושום ערך קיים לא נדרס; הבעלים נלקח מהמנוי עצמו. השער הוא
    ה-``endpoint_hash``: 48 ביט מ-SHA-256 של ה-endpoint, שנרשמים בלוגים ובאוסף הדיווחים ואינם מוצגים למשתמש אחר
    (``list_sw_reports`` מחזיר למשתמש את הדיווחים שלו, או לפי hash שהוא כבר מחזיק). דיווח מזויף, גם עם hash נכון, יכול
    לכל היותר לקבוע פעם אחת user agent למנוי ישן — כלומר להשאיר כפילות, או למחוק אותו אם הערך זהה ל-user agent של
    מנוי של אותו משתמש בכתובת הקנונית. הסריקה בלי session עוברת רק על המנויים שעוד חסר להם ``user_agent``, וקבוצה
    זו רק קטנה: מנוי שנרשם מעכשיו נושא את השדה.
    """
    canonical = webapp_host()
    projection = {"endpoint": 1, "user_agent": 1, "origin_host": 1, "user_id": 1}
    if user_id is not None:
        candidates = db.push_subscriptions.find({"user_id": {"$in": _user_id_variants(user_id)}}, projection)
    elif canonical and origin_host and origin_host != canonical:
        candidates = db.push_subscriptions.find({"user_agent": {"$exists": False}}, projection)
    else:
        return 0
    matches = [s for s in candidates if _hash_endpoint(str(s.get("endpoint") or "")) == endpoint_hash]
    if len(matches) != 1:
        return 0
    sub = matches[0]
    owner = user_id if user_id is not None else sub.get("user_id")
    variants = _user_id_variants(owner)
    updates: Dict[str, Any] = {}
    if user_agent and sub.get("user_agent") != user_agent:
        updates["user_agent"] = user_agent
    if origin_host and not sub.get("origin_host"):
        updates["origin_host"] = origin_host
    if updates:
        db.push_subscriptions.update_one({"_id": sub["_id"]}, {"$set": updates})
    sub_origin = updates.get("origin_host") or sub.get("origin_host")
    sub_agent = updates.get("user_agent") or sub.get("user_agent")
    if not canonical or not sub_origin or sub_origin == canonical or not sub_agent:
        return 0
    # המנוי שדיווח הוא מכתובת ישנה. אם לאותו משתמש יש מנוי בכתובת הקנונית מאותו דפדפן, המנוי הזה הוא הכפילות.
    has_canonical_twin = db.push_subscriptions.count_documents(
        {"user_id": {"$in": variants}, "origin_host": canonical, "user_agent": sub_agent}, limit=1
    )
    if not has_canonical_twin:
        return 0
    result = db.push_subscriptions.delete_one({"_id": sub["_id"]})
    retired = int(getattr(result, "deleted_count", 0) or 0)
    # האירוע נרשם כאן ולא אצל הקורא: בלי session רק המנוי עצמו יודע מי הבעלים
    _emit_legacy_retired(owner, retired, trigger="sw_report")
    return retired


_URL_IN_ERROR_RE = re.compile(r"https?://\S+")


def _redact_error(msg: object) -> str:
    """מנקה URLs מהודעת שגיאה לפני רישום ללוג.

    חריגות רשת (למשל requests.ConnectionError) נושאות לעיתים את ה-URL המלא
    של הבקשה, שהוא ה-endpoint של המנוי — כלומר מזהה מכשיר. ה-endpoint_hash
    שנרשם בנפרד מספק את יכולת המתאם בלי לחשוף אותו.
    """
    try:
        return _URL_IN_ERROR_RE.sub("<redacted-url>", str(msg or ""))
    except Exception:
        return ""


def _post_to_worker(
    subscription: dict,
    payload: dict,
    *,
    content_encoding: str = "aes128gcm",
    idempotency_key: str = "",
    ttl: Optional[int] = None,
    urgency: Optional[str] = None,
) -> tuple[bool, int, str]:
    """POST to external push worker. Returns (ok, status, error)."""
    try:
        import requests  # type: ignore
        import json as _json
    except Exception:
        return False, 0, "requests_not_available"
    cfg = _remote_delivery_cfg()
    if not bool(cfg.get("enabled")):
        return False, 0, "remote_disabled"
    url = str(cfg.get("url") or "").rstrip("/") + "/send"
    timeout_s = float(cfg.get("timeout") or 3.0)
    token = str(cfg.get("token") or "")
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    if idempotency_key:
        headers["X-Idempotency-Key"] = idempotency_key
    options: dict[str, object] = {"contentEncoding": content_encoding}
    if ttl and ttl > 0:
        options["ttl"] = int(ttl)
    if urgency:
        options["urgency"] = urgency
    body = {"subscription": subscription, "payload": payload, "options": options}
    try:
        r = requests.post(url, data=_json.dumps(body, ensure_ascii=False), headers=headers, timeout=timeout_s)
        # Worker returns 200 with ok:true/false for known cases; 5xx on internal errors
        status = int(getattr(r, "status_code", 0) or 0)
        try:
            j = r.json() if hasattr(r, "json") else {}
        except Exception:
            j = {}
        if status >= 500 or status == 0:
            return False, status or 0, "worker_5xx"
        if isinstance(j, dict) and j.get("ok") is True:
            return True, 200, ""
        if isinstance(j, dict) and j.get("ok") is False:
            code = int(j.get("status") or 0)
            return False, code or status or 200, str(j.get("error") or "worker_error")
        # Fallback: treat non-JSON 2xx as failure
        return False, status or 200, "invalid_worker_response"
    except Exception as e:
        # Timeout / TLS / network
        try:
            _ = str(e)
        except Exception:
            _ = ""
        return False, 0, "worker_timeout"


@push_bp.route("/public-key", methods=["GET"])
def get_public_key():
    key, _ = _coerce_vapid_pair()
    if not key:
        # Return ok with empty key to allow client to show CTA but fail gracefully
        return jsonify({"ok": True, "vapidPublicKey": ""}), 200
    return jsonify({"ok": True, "vapidPublicKey": key}), 200


def _b64url_decode(s: str) -> bytes:
    try:
        import base64 as _b64
        s = (s or "").strip()
        pad = "=" * (-len(s) % 4)
        return _b64.urlsafe_b64decode(s + pad)
    except Exception:
        return b""


def _vapid_private_to_pem(vapid_private_key: str) -> str | None:
    """Convert base64url raw P-256 private key (32B) to PEM for compatibility.

    Prefer TraditionalOpenSSL (EC PRIVATE KEY) and fall back to PKCS8 if needed.
    """
    try:
        raw = _b64url_decode(vapid_private_key)
        if not raw or len(raw) != 32:
            return None
        from cryptography.hazmat.primitives.asymmetric import ec  # type: ignore
        from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat  # type: ignore

        num = int.from_bytes(raw, "big")
        key = ec.derive_private_key(num, ec.SECP256R1())
        # Prefer TraditionalOpenSSL (EC PRIVATE KEY) as some libs expect this format
        try:
            pem = key.private_bytes(Encoding.PEM, PrivateFormat.TraditionalOpenSSL, NoEncryption())
        except Exception:
            pem = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
        try:
            return pem.decode("utf-8")
        except Exception:
            return pem.decode(errors="ignore")
    except Exception:
        return None


def _vapid_key_candidates(vapid_private_key: str) -> list[str]:
    """Return candidate key encodings to try with pywebpush.

    Prefer PEM (EC PRIVATE KEY) when derivable; fall back to raw base64url.
    """
    out: list[str] = []
    try:
        pem = _vapid_private_to_pem(vapid_private_key)
        if pem:
            out.append(pem)
    except Exception:
        pass
    out.append(vapid_private_key)
    # de-dup while preserving order
    seen = set()
    uniq: list[str] = []
    for k in out:
        if k not in seen:
            seen.add(k)
            uniq.append(k)
    return uniq
@push_bp.route("/diagnose", methods=["GET"])
def diagnose_connectivity():
    """Quick connectivity diagnostics to common Web Push endpoints.

    Returns HTTP status codes or error strings to help identify egress/TLS issues
    (for example on hosting platforms that block outbound traffic or miss CAs).
    """
    try:
        import requests  # type: ignore
    except Exception:
        return jsonify({
            "ok": False,
            "error": "requests_not_available"
        }), 500

    targets = [
        {"name": "google_fcm_root", "url": "https://fcm.googleapis.com"},
        {"name": "google_fcm_send", "url": "https://fcm.googleapis.com/fcm/send"},
        {"name": "mozilla_updates_root", "url": "https://updates.push.services.mozilla.com"},
        {"name": "mozilla_wpush_v2", "url": "https://updates.push.services.mozilla.com/wpush/v2"},
    ]
    results: list[dict[str, object]] = []
    for t in targets:
        name = str(t.get("name"))
        url = str(t.get("url"))
        rec: dict[str, object] = {"name": name, "url": url, "ok": False, "status": 0, "error": ""}
        try:
            # HEAD may be rejected by some providers; try GET with no redirects
            r = None
            try:
                r = requests.head(url, timeout=5, allow_redirects=False)
            except Exception:
                r = None
            if r is None:
                r = requests.get(url, timeout=7, allow_redirects=False)
            rec["status"] = int(getattr(r, "status_code", 0) or 0)
            # Consider any HTTP response as connectivity OK (even 404/405)
            rec["ok"] = bool(getattr(r, "status_code", 0))
        except Exception as e:
            try:
                rec["error"] = str(e)
            except Exception:
                rec["error"] = "unknown_error"
        results.append(rec)
    any_ok = any(bool(x.get("ok")) for x in results)
    return jsonify({"ok": any_ok, "results": results}), 200 if any_ok else 502


@push_bp.route("/subscribe", methods=["POST"])
@require_auth
def subscribe():
    try:
        _ensure_indexes()
        user_id = _session_user_id()
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Invalid subscription"}), 400
        # Normalize minimal fields we care about
        endpoint = str((payload or {}).get("endpoint") or "").strip()
        raw_keys = (payload or {}).get("keys")
        keys = raw_keys if isinstance(raw_keys, dict) else None
        if not endpoint or keys is None:
            return jsonify({"ok": False, "error": "Invalid subscription"}), 400

        now_utc = datetime.now(timezone.utc)
        # Optional content encoding hint ("aesgcm" / "aes128gcm"). Many browsers won't send it.
        _raw_enc = (payload.get("contentEncoding") or payload.get("content_encoding") or "")
        try:
            _raw_enc = str(_raw_enc).strip().lower()
        except Exception:
            _raw_enc = ""

        origin_host = _request_origin_host()
        user_agent = _request_user_agent()
        set_fields = {
            "user_id": user_id,
            "endpoint": endpoint,
            "keys": {"p256dh": keys.get("p256dh", ""), "auth": keys.get("auth", "")},
            "subscription": payload,  # store full object for sending
            "updated_at": now_utc,
            # מאיזו כתובת ומאיזה דפדפן — לכלל הכפילות אחרי מעבר כתובת (ההערה שמעל ``_LEGACY_RETIRED_EVENT``)
            "origin_host": origin_host,
            "user_agent": user_agent,
        }
        if _raw_enc in ("aesgcm", "aes128gcm"):
            set_fields["content_encoding"] = _raw_enc
        db = get_db()
        # Upsert per (user, endpoint), normalizing user_id across int/str using variants.
        #
        # IMPORTANT: do not set the same field in $set and $setOnInsert (Mongo raises a conflict).
        try:
            db.push_subscriptions.update_one(
                {"user_id": {"$in": _user_id_variants(user_id)}, "endpoint": endpoint},
                {"$set": set_fields, "$setOnInsert": {"created_at": now_utc}},
                upsert=True,
            )
        except Exception:
            # Do not leak endpoint itself (PII-ish). Log a stable hash + metadata.
            try:
                logging.exception(
                    "push_api.subscribe failed to persist subscription",
                    extra={
                        "user_id": str(user_id),
                        "user_id_type": type(user_id).__name__,
                        "endpoint_hash": _hash_endpoint(endpoint),
                        "endpoint_len": len(endpoint or ""),
                        "has_p256dh": bool(keys.get("p256dh")),
                        "has_auth": bool(keys.get("auth")),
                        "content_encoding": (set_fields.get("content_encoding") or ""),
                    },
                )
            except Exception:
                pass
            return jsonify({"ok": False, "error": "Failed to save subscription"}), 500
        try:
            from observability import emit_event  # type: ignore

            emit_event("push_subscribed", severity="info", user_id=str(user_id))
        except Exception:
            pass
        response: Dict[str, Any] = {"ok": True}
        canonical_host = webapp_host()
        if canonical_host and origin_host == canonical_host:
            # הפעלה בכתובת הקנונית: מנויים מכתובת ישנה מאותו דפדפן הם כפילות. ``legacy_remaining`` — כמה מנויים מכתובת
            # אחרת נשארו למשתמש (כולל מנויים שעוד לא ידוע מאיפה הם), והעמוד מציע לו להפעיל מחדש גם במכשירים האחרים.
            # המנוי עצמו כבר נשמר, ולכן כשל כאן לא מחזיר שגיאה — הוא נרשם ללוג, והכפילות תיפתר בדיווח הבא של ה-SW.
            try:
                retired = _retire_legacy_duplicates(
                    db, user_id, user_agent=user_agent, canonical_host=canonical_host, keep_endpoint=endpoint
                )
                remaining = db.push_subscriptions.count_documents(
                    {"user_id": {"$in": _user_id_variants(user_id)}, "origin_host": {"$ne": canonical_host}}
                )
            except PyMongoError:
                logger.exception(
                    "push_api.subscribe: retiring legacy-origin duplicates failed",
                    extra={"user_id": str(user_id), "endpoint_hash": _hash_endpoint(endpoint)},
                )
            else:
                _emit_legacy_retired(user_id, retired, trigger="subscribe")
                response["legacy_retired"] = retired
                response["legacy_remaining"] = int(remaining)
        return jsonify(response), 201
    except Exception:
        return jsonify({"ok": False, "error": "Failed to save subscription"}), 500


@push_bp.route("/subscribe", methods=["DELETE"])
@require_auth
def unsubscribe():
    try:
        user_id = _session_user_id()
        payload = request.get_json(silent=True) or {}
        endpoint = str((payload or {}).get("endpoint") or request.args.get("endpoint") or "").strip()
        if not endpoint:
            return jsonify({"ok": False, "error": "endpoint required"}), 400
        db = get_db()
        db.push_subscriptions.delete_many({"user_id": {"$in": _user_id_variants(user_id)}, "endpoint": endpoint})
        try:
            from observability import emit_event  # type: ignore

            emit_event("push_unsubscribed", severity="info", user_id=str(user_id))
        except Exception:
            pass
        return jsonify({"ok": True}), 200
    except Exception:
        return jsonify({"ok": False, "error": "Failed to unsubscribe"}), 500


# --- Background sender (opt-in via env) ---
_sender_started = False
_sender_lock_fh = None  # type: ignore

# Legacy scan (documents without needs_push) is only required during migration windows.
# After backfilling needs_push for all documents, continuing to run the legacy branch
# can cause a COLLSCAN and produce 2 slow-query alerts per loop.
_legacy_scan_cached_has_missing: Optional[bool] = None
_legacy_scan_cached_at_ts: float = 0.0


def start_sender_if_enabled() -> None:
    """מרים את ``push-sender`` — thread אחד לתהליך, ורק לתהליך שהשיג את נעילת השולח.

    **כשל בהרמת ה-thread עולה לקורא** (``webapp/app.py``, שרושם אותו). עד התיקון
    הזה הוא נבלע כאן ב-``except: pass``, והאזהרה בקורא לא רצה לעולם: שולח שלא קם
    נראה בדיוק כמו עלייה תקינה. מאותה סיבה גם סוף הלולאה נרשם — ``_runner`` תופס
    כל חריגה כדי לא להפיל את התהליך, אבל אחריה לא יוצאת אף תזכורת עד ריסטארט.
    עלייה מוצלחת נרשמת ב-``Push sender thread started``, כדי שאפשר יהיה לראות בלוג
    איזה תהליך שולח.
    """
    global _sender_started
    if _sender_started:
        return
    enabled = (os.getenv("PUSH_NOTIFICATIONS_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"})
    if not enabled:
        return
    # Ensure only one sender loop runs across multiple Gunicorn workers/processes.
    # Using an OS-level flock means the lock is released automatically on process exit/crash.
    global _sender_lock_fh
    try:
        import fcntl
        lock_path = os.getenv("PUSH_SENDER_LOCK_FILE") or "/tmp/codebot-push-sender.lock"
        _sender_lock_fh = open(lock_path, "a+")
        try:
            fcntl.flock(_sender_lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except Exception:
            # Another process owns the sender lock; do not start a duplicate loop.
            return
    except Exception:
        # Fail-open: if locking isn't available, fall back to per-process behavior.
        pass
    import threading

    def _runner():
        try:
            _loop_send_due_reminders()
        except Exception:
            # לא מפילים את התהליך בגלל ה-thread — אבל מכאן אין שולח, ולכן זה נרשם.
            logger.exception("push sender loop stopped; no reminders are sent until restart")

    t = threading.Thread(target=_runner, name="push-sender", daemon=True)
    t.start()
    _sender_started = True
    logger.info("Push sender thread started (pid=%s)", os.getpid())


def _loop_send_due_reminders() -> None:
    import time
    SLEEP_SECONDS = max(20, int(os.getenv("PUSH_SEND_INTERVAL_SECONDS", "60") or "60"))
    while True:
        try:
            _send_due_once()
        except Exception:
            pass
        # מקור ההתראות השני: אירועים שנרשמו על ידי שירות ה-MCP.
        # סבב נפרד ולא הרחבה של _send_due_once, ובכוונה: שני המקורות
        # שולפים מאוספים שונים ובתנאים שונים, וכשל באחד אינו מונע את השני.
        try:
            _send_due_events_once()
        except Exception:
            pass
        try:
            time.sleep(SLEEP_SECONDS)
        except Exception:
            # if interrupted, just continue
            continue


def _send_due_once(max_users: int = 100, max_per_user: int = 10) -> None:
    """Scan due sticky-note reminders and send web push per user subscriptions.

    Idempotency: send once per reminder schedule using the needs_push field.
    When a push succeeds, needs_push is set to False.
    When a reminder is rescheduled (snooze), needs_push is reset to True.

    Backward compatibility: documents without needs_push field use the old
    last_push_success_at logic to avoid duplicate sends on deployment.
    """
    db = get_db()
    now = datetime.now(timezone.utc)
    # IMPORTANT: do NOT use a single $or query here.
    # A partial index (ack_at=None, needs_push=True) is only usable when the query
    # *guarantees* needs_push=True. With a top-level $or (legacy branch), MongoDB
    # tends to fall back to COLLSCAN under load.
    #
    # Strategy:
    # 1) Query "new" documents (needs_push=True) — hits the partial index.
    # 2) If we still need items, query legacy documents without needs_push.
    base_filter = dict(active_reminder_filter(), remind_at={"$lte": now})
    total_needed = max_users * max_per_user
    # We still oversample to compensate for claim collisions / missing subscriptions, etc.
    raw_limit = max(10, int(total_needed * 3))
    # Keep projection minimal to reduce memory/network usage.
    projection = {
        "_id": 1,
        "user_id": 1,
        "note_id": 1,
        "file_id": 1,
        "board_id": 1,
        "remind_at": 1,
        "last_push_success_at": 1,
    }

    raw_due: list = []
    # 1) New documents (fast path, uses partial index)
    try:
        new_filter = dict(base_filter)
        new_filter["needs_push"] = True
        raw_due = list(db.note_reminders.find(new_filter, projection).sort("remind_at", 1).limit(raw_limit))
    except Exception:
        raw_due = []

    due: list[dict] = [r for r in raw_due if isinstance(r, dict)]

    # 2) Legacy documents (best-effort, limited)
    if len(due) < raw_limit:
        # Auto-disable legacy scan once the collection is migrated (no documents missing needs_push).
        # Cache the presence check so we don't add another frequent query.
        legacy_scan_enabled = True
        try:
            raw = (os.getenv("PUSH_LEGACY_SCAN_ENABLED") or "").strip().lower()
            if raw in {"0", "false", "no", "off"}:
                legacy_scan_enabled = False
        except Exception:
            pass

        if legacy_scan_enabled:
            global _legacy_scan_cached_has_missing, _legacy_scan_cached_at_ts
            try:
                import time
                ttl = max(30, int(os.getenv("PUSH_LEGACY_SCAN_CHECK_TTL_SECONDS", "600") or "600"))
                now_ts = float(time.time())
                if _legacy_scan_cached_has_missing is None or (now_ts - float(_legacy_scan_cached_at_ts or 0.0)) > float(ttl):
                    # Use find_one to minimize work; if no doc exists, migration is done.
                    missing = db.note_reminders.find_one({"needs_push": {"$exists": False}}, {"_id": 1})
                    _legacy_scan_cached_has_missing = bool(missing)
                    _legacy_scan_cached_at_ts = now_ts
                if _legacy_scan_cached_has_missing is False:
                    legacy_scan_enabled = False
            except Exception:
                # Fail-open: if we can't check, keep legacy scan enabled for safety.
                legacy_scan_enabled = True

        if not legacy_scan_enabled:
            # No legacy docs -> skip legacy query to avoid COLLSCAN and duplicate alerts.
            pass
        else:
            try:
                legacy_limit = max(1, raw_limit - len(due))
                legacy_filter = dict(base_filter)
                legacy_filter["needs_push"] = {"$exists": False}
                legacy_filter["$or"] = [
                    {"last_push_success_at": {"$exists": False}},
                    {"last_push_success_at": None},
                    {
                        "$and": [
                            {"last_push_success_at": {"$type": "date"}},
                            {"$expr": {"$gt": ["$remind_at", "$last_push_success_at"]}},
                        ]
                    },
                ]
                legacy_raw = list(
                    db.note_reminders.find(legacy_filter, projection).sort("remind_at", 1).limit(legacy_limit)
                )
                # Merge & de-dup by _id
                seen = {str(d.get("_id")) for d in due if d.get("_id") is not None}
                for r in legacy_raw:
                    if not isinstance(r, dict):
                        continue
                    rid = r.get("_id")
                    if rid is None:
                        continue
                    s = str(rid)
                    if s in seen:
                        continue
                    seen.add(s)
                    due.append(r)
            except Exception:
                pass

    # Keep global order by remind_at after merging new+legacy lists.
    # Otherwise, early legacy reminders can be pushed after later "new" reminders.
    def _due_sort_key(d: dict):
        ra = d.get("remind_at")
        if isinstance(ra, datetime):
            try:
                if ra.tzinfo is None:
                    ra = ra.replace(tzinfo=timezone.utc)
            except Exception:
                pass
        else:
            try:
                ra = datetime.max.replace(tzinfo=timezone.utc)
            except Exception:
                ra = datetime.max
        return (ra, str(d.get("_id") or ""))

    try:
        due.sort(key=_due_sort_key)
    except Exception:
        pass

    due = due[:total_needed]
    if not due:
        return
    # Group by user (support string/int user_id transparently)
    by_user: Dict[str, list] = {}
    for r in due:
        uid = r.get("user_id")
        if uid is None:
            continue
        key = str(uid)
        by_user.setdefault(key, []).append(r)
    for uid, items in list(by_user.items())[:max_users]:
        _send_for_user(uid, items[:max_per_user])


def _claim_reminder(db, reminder_doc: dict, ttl_seconds: int | None = None) -> bool:
    """Try to claim a reminder for sending to avoid duplicate pushes across workers.

    Returns True if this process owns the claim; False otherwise.
    """
    try:
        now = datetime.now(timezone.utc)
        ttl = max(10, int(os.getenv("PUSH_CLAIM_TTL_SECONDS", str(ttl_seconds or 60))))
        until = now + timedelta(seconds=ttl)
        try:
            import threading

            ident = threading.get_ident()
        except Exception:
            ident = 0
        owner = f"{os.getenv('HOSTNAME','')}-{os.getpid()}-{ident}"
        r_id = reminder_doc.get("_id")
        if not r_id:
            return False
        filt = active_reminder_filter()
        filt["_id"] = r_id
        # not currently claimed or claim expired
        filt["$or"] = [
            {"push_claimed_until": {"$exists": False}},
            {"push_claimed_until": {"$lte": now}},
        ]
        upd = {
            "$set": {
                "push_claimed_by": owner,
                "push_claimed_at": now,
                "push_claimed_until": until,
            }
        }
        res = db.note_reminders.update_one(filt, upd)
        return bool(getattr(res, "matched_count", 0))
    except Exception:
        return False


@dataclass
class _DeliveryContext:
    """מצב המסירה למשתמש אחד — נבנה פעם אחת ומשרת כמה שליחות.

    נוצר רק דרך :func:`_open_delivery`, ולכן עצם קיומו מעיד שיש למי
    לשלוח ושמסלול המסירה זמין.

    ``webpush`` ו-``json_mod`` נשמרים כאן במכוון ולא מיובאים מחדש בכל
    שליחה: כך נשמרת ההתנהגות שהייתה כאן מאז ומתמיד — היעדר
    ``pywebpush`` נתפס **פעם אחת, לפני** שנשלח משהו, ולא באמצע מסירה.
    """

    user_id: int | str
    db: Any
    subs: list[dict]
    use_remote: bool
    vapid_private: str = ""
    vapid_email: str = ""
    webpush: Any = None
    json_mod: Any = None
    # endpoints שהתגלו כמתים (404/410) במהלך המסירה. נאספים לאורך כל
    # השליחות של אותו משתמש ונמחקים פעם אחת ב-_close_delivery.
    endpoints_to_delete: set[str] = field(default_factory=set)


def _open_delivery(user_id: int | str) -> _DeliveryContext | None:
    """שולף את מנויי המשתמש ומכין את מסלול המסירה.

    מחזיר ``None`` בדיוק במקרים שבהם אין מה לעשות: אין מנויים, חסר
    מפתח VAPID פרטי במסלול המקומי, או ש-``pywebpush`` אינו מותקן.
    """
    db = get_db()
    subs = list(db.push_subscriptions.find({"user_id": {"$in": _user_id_variants(user_id)}}))
    if not subs:
        # Telemetry: no subscriptions for user
        try:
            from observability import emit_event  # type: ignore

            emit_event("push_send_no_subscriptions", severity="info", user_id=str(user_id))
        except Exception:
            pass
        return None
    # Decide delivery path
    remote_cfg = _remote_delivery_cfg()
    use_remote = bool(remote_cfg.get("enabled"))
    if use_remote:
        return _DeliveryContext(user_id=user_id, db=db, subs=subs, use_remote=True)

    # Local pywebpush path requires private key
    _, vapid_private = _coerce_vapid_pair()
    vapid_email = (os.getenv("VAPID_SUB_EMAIL") or os.getenv("SUPPORT_EMAIL") or "").strip()
    if not vapid_private or not subs:
        try:
            from observability import emit_event  # type: ignore

            emit_event("push_send_missing_vapid_private", severity="warning", user_id=int(user_id))
        except Exception:
            pass
        return None
    try:
        from pywebpush import webpush, WebPushException  # type: ignore # noqa: F401
        import json
    except Exception:
        return None
    return _DeliveryContext(
        user_id=user_id,
        db=db,
        subs=subs,
        use_remote=False,
        vapid_private=vapid_private,
        vapid_email=vapid_email,
        webpush=webpush,
        json_mod=json,
    )


def _deliver_payload(ctx: _DeliveryContext, payload: dict, *, idempotency_key: str = "") -> bool:
    """שולח גוף התראה אחד לכל מנויי המשתמש.

    מחזיר ``True`` אם **לפחות מנוי אחד** קיבל אותו. הקורא הוא שמחליט מה
    לעשות עם זה — כאן אין שום ידיעה על תזכורות, פתקים או כל מקור אחר.
    """
    success_any = False
    for sub in ctx.subs:
        ep = str(sub.get("endpoint") or "")
        if ep and ep in ctx.endpoints_to_delete:
            continue
        info = sub.get("subscription") or {"endpoint": ep, "keys": sub.get("keys")}
        content_enc = (
            sub.get("content_encoding")
            or sub.get("contentEncoding")
            or (info.get("contentEncoding") if isinstance(info, dict) else None)
        )
        try:
            ce = str(content_enc).strip().lower() if content_enc is not None else ""
        except Exception:
            ce = ""
        if ce not in ("aesgcm", "aes128gcm"):
            ce = "aes128gcm"

        if ctx.use_remote:
            ok, status_code, _err = _post_to_worker(
                info if isinstance(info, dict) else {},
                payload,
                content_encoding=ce,
                idempotency_key=idempotency_key,
                ttl=_PUSH_DELIVERY_TTL_SECONDS,
                urgency=_PUSH_DELIVERY_URGENCY,
            )
            if ok:
                success_any = True
            else:
                if status_code in (404, 410) and ep:
                    ctx.endpoints_to_delete.add(ep)
                try:
                    from observability import emit_event  # type: ignore

                    emit_event(
                        "push_send_error",
                        severity="warning",
                        user_id=str(ctx.user_id),
                        # אותה סכמה כמו במסלול המקומי: hash בלבד, ועם
                        # פירוט השגיאה. קודם נרשם כאן ה-endpoint המלא.
                        endpoint_hash=_hash_endpoint(ep),
                        status_code=int(status_code or 0),
                        error=_redact_error(_err)[:300],
                    )
                except Exception:
                    pass
            continue

        # Local pywebpush path
        try:
            delivered = False
            last_err: Exception | None = None
            urgency_headers = {"Urgency": _PUSH_DELIVERY_URGENCY} if _PUSH_DELIVERY_URGENCY else None
            for key_variant in _vapid_key_candidates(ctx.vapid_private):
                try:
                    ctx.webpush(
                        subscription_info=info,
                        data=ctx.json_mod.dumps(payload, ensure_ascii=False),
                        vapid_private_key=key_variant,
                        vapid_claims={"sub": (f"mailto:{ctx.vapid_email}" if ctx.vapid_email and not ctx.vapid_email.startswith("mailto:") else ctx.vapid_email) or "mailto:support@example.com"},
                        content_encoding=ce,
                        ttl=_PUSH_DELIVERY_TTL_SECONDS,
                        headers=urgency_headers,
                        # בלי זה ``pywebpush`` מעביר ``timeout=None`` ל-requests
                        # וממתין בלי גבול — ראו _PUSH_LOCAL_TIMEOUT_SECONDS.
                        timeout=_PUSH_LOCAL_TIMEOUT_SECONDS,
                    )
                    delivered = True
                    last_err = None
                    break
                except Exception as inner_ex:
                    last_err = inner_ex
                    continue
            if not delivered and last_err is not None:
                raise last_err
            if delivered:
                success_any = True
        except Exception as ex:
            # רושמים כל חריגה, לא רק WebPushException. בעבר שגיאות אחרות
            # (מפתחות/הצפנה/תלויות) נבלעו כאן בשקט, והלוג הראה רק
            # "sent: 0" בלי סיבה — מה שהפך כל אבחון לניחוש.
            status = 0
            try:
                err_str = f"{type(ex).__name__}: {ex}"
            except Exception:
                err_str = "unknown_error"
            try:
                from pywebpush import WebPushException  # type: ignore

                if isinstance(ex, WebPushException):
                    status = int(getattr(getattr(ex, "response", None), "status_code", 0) or 0)
                    if status in (404, 410) and ep:
                        ctx.endpoints_to_delete.add(ep)
            except Exception:
                pass
            try:
                from observability import emit_event  # type: ignore

                emit_event(
                    "push_send_error",
                    severity="warning",
                    user_id=str(ctx.user_id),
                    # hash בלבד — ה-endpoint המלא הוא מזהה מכשיר ולא נרשם ללוג
                    endpoint_hash=_hash_endpoint(ep),
                    status_code=int(status or 0),
                    error=_redact_error(err_str)[:300],
                )
            except Exception:
                pass
            continue
    return success_any


def _close_delivery(ctx: _DeliveryContext) -> None:
    """מוחק פעם אחת את ה-endpoints שהתגלו כמתים במהלך המסירה."""
    if not ctx.endpoints_to_delete:
        return
    try:
        ctx.db.push_subscriptions.delete_many({"user_id": {"$in": _user_id_variants(ctx.user_id)}, "endpoint": {"$in": list(ctx.endpoints_to_delete)}})
        # Telemetry: cleaned dead endpoints
        try:
            from observability import emit_event  # type: ignore

            emit_event(
                "push_deleted_dead_endpoints",
                severity="info",
                user_id=str(ctx.user_id),
                deleted_count=int(len(ctx.endpoints_to_delete)),
            )
        except Exception:
            pass
    except Exception:
        pass


def _build_reminder_payload(db, reminder_doc: dict) -> dict:
    """בונה את גוף ההתראה של תזכורת פתק.

    Payload format: notification object at top level (FCM standard),
    ‏``data`` object for custom handling in SW.
    """
    title_text = _notification_text("🔔 יש פתק ממתין")
    body_text = _notification_text("{label}", label=_reminder_label(db, reminder_doc))
    note_id_str = str(reminder_doc.get("note_id") or "")
    file_id_str = str(reminder_doc.get("file_id") or "")
    board_id_str = str(reminder_doc.get("board_id") or "")
    # המועד שההתראה נורתה עליו. ה-SW מחזיר אותו ב-``ack`` כדי שהאישור ייקשר
    # למועד הזה: התראה ישנה במגש לא תסגור תזכורת שנקבעה מחדש מאז. הערך נקרא
    # מהמסד (מודע-אזור עם ``tz_aware``), ו-``isoformat`` שומר את ה-offset.
    remind_at = reminder_doc.get("remind_at")
    remind_at_str = remind_at.isoformat() if isinstance(remind_at, datetime) else ""
    return {
        "notification": {
            "title": title_text,
            "body": body_text,
            "icon": "/static/icons/app-icon-512.png",
            "badge": "/static/icons/app-icon-512.png",
            "tag": f"reminder-{note_id_str}" if note_id_str else "reminder",
            "silent": False,
            "requireInteraction": False,
            "actions": [
                {"action": "open_note", "title": "פתח פתק"},
                {"action": "snooze_10", "title": "דחה 10 דק׳"},
                {"action": "snooze_60", "title": "דחה שעה"},
                {"action": "snooze_1440", "title": "דחה 24 שעות"},
            ],
        },
        "data": {
            "type": "reminder",
            "note_id": note_id_str,
            "file_id": file_id_str,
            "board_id": board_id_str,
            "remind_at": remind_at_str,
            "title": title_text,
            "body": body_text,
        },
    }


def _send_for_user(user_id: int | str, reminders: list[dict]) -> None:
    ctx = _open_delivery(user_id)
    if ctx is None:
        return
    db = ctx.db

    for r in reminders:
        # Try to claim this reminder to avoid duplicate push across workers
        try:
            if not _claim_reminder(db, r):
                continue
        except Exception:
            # If claiming fails unexpectedly, fall back to best-effort send
            pass
        payload = _build_reminder_payload(db, r)
        # Telemetry: attempt send for this reminder batch
        try:
            from observability import emit_event  # type: ignore

            emit_event(
                "push_send_attempt",
                severity="info",
                user_id=str(user_id),
                reminder_id=str(r.get("_id") or ""),
                subs=len(ctx.subs),
            )
        except Exception:
            pass

        if _deliver_payload(ctx, payload, idempotency_key=str(r.get("_id") or "")):
            try:
                # Race condition protection: only mark as sent if remind_at hasn't changed
                # (i.e., user didn't snooze during the push). If snoozed, the new remind_at
                # means we should NOT clear needs_push - the snoozed reminder needs its push.
                original_remind_at = r.get("remind_at")
                db.note_reminders.update_one(
                    {"_id": r.get("_id"), "remind_at": original_remind_at},
                    {"$set": {
                        "last_push_success_at": datetime.now(timezone.utc),
                        "updated_at": datetime.now(timezone.utc),
                        "needs_push": False,
                    }},
                )
            except Exception:
                pass

    # After processing all reminders for this user, remove dead endpoints once
    _close_delivery(ctx)


# ---------------------------------------------------------------------------
# מקור ההתראות השני: אירועי כתיבה שנרשמו על ידי שירות ה-MCP
# ---------------------------------------------------------------------------
#
# שירות ה-MCP רץ בתהליך נפרד ואינו שולח פוש בעצמו — הוא היה עוקף את נעילת
# ה-flock שמבטיחה שולח יחיד, ומשכפל את מפתחות ה-VAPID לתהליך נוסף. במקום זה
# הוא רושם שורה ב-``push_events``, והסבב כאן אוסף אותה בסבב הבא.
#
# המחיר הוא עיכוב של עד PUSH_SEND_INTERVAL_SECONDS. אין לקצר אותו בשביל
# המקור הזה: הוא מכתיב את הקצב של **כל** התזכורות.

#: קיצור התצוגה של שם הקובץ בגוף ההתראה, ב**תווים**.
#:
#: שני נימוקים, ושניהם חיצוניים לקוד הזה:
#:
#: 1. אין היום שום תקרת אורך על ``file_name`` בכלי הכתיבה של ה-MCP — יש על
#:    גוף הקובץ (``max_code_size``) ועל תוכן פתק, לא על השם. כלומר האורך
#:    מגיע מחוץ לתהליך ואין עליו הגבלה.
#: 2. גוף ההתראה נשלח בבקשת Web Push, ושם התקרה היא של הפרוטוקול:
#:    *"Push services MUST NOT return a 413 status code in responses to an
#:    entity body that is 4096 bytes or less in size"* (RFC 8030 §7.2) —
#:    כלומר 4096 הם המינימום המובטח, ומעבר לו השירות **רשאי** לדחות. התקרה
#:    היא על הגוף המוצפן: ל-``aes128gcm`` יש כותרת של ``salt(16) + rs(4) +
#:    idlen(1) + keyid`` ועוד 17 אוקטטים לרשומה — delimiter ו-auth tag
#:    (RFC 8188 §2). ‏``pywebpush`` עצמו אינו בודק גודל ואינו מגן.
#:
#: החיתוך הוא בתווים ולא בבייטים, ובכוונה: בעברית אות היא שני בייטים
#: ואימוג'י עד ארבעה, וחיתוך לפי בייטים נוחת באמצע תו (דפוס H6 ב-
#: amir-bug-patterns). ‏120 תווים הם לכל היותר כ-480 בייטים, והגוף כולו
#: נשאר בסדר גודל אחד מתחת לתקרה.
_PUSH_EVENT_NAME_MAX_CHARS = 120

#: קיצור התצוגה של **תגובה** בגוף התראת ``note_comment``, בתווים. מספר נפרד מ-
#: :data:`_PUSH_EVENT_NAME_MAX_CHARS` אף שהוא שווה לו היום: זה שם קובץ וזה משפט
#: מתוך תגובה, ומספר משותף לשניהם היה משתנה בשביל האחד ושובר את השני. אותו
#: נימוק של גודל: 120 תווים הם לכל היותר כ-480 בייטים מול תקרת 4096 של RFC 8030.
_PUSH_COMMENT_PREVIEW_MAX_CHARS = 120

#: קיצור שם הפתק בכותרת התראת ``note_comment``, בתווים. שם פתק כבר חסום
#: (``sticky_notes_target.MAX_NOTE_TITLE``), אבל כותרת התראה היא שורה אחת שמתחילה
#: בשם הסוכן, ולכן היא מקצרת עוד.
_PUSH_NOTE_TITLE_MAX_CHARS = 60

#: כמה ניסיונות מסירה כושלים לפני שאירוע נפסל.
#:
#: בלי תקרה, אירוע שמסירתו נכשלת שוב ושוב נשאר ``needs_push=True`` לנצח.
#: ‏404/410 מוחקים מנוי מת ופותרים את עצמם, אבל כשל אחר — מנוי עם מפתחות
#: פגומים, או ``5xx`` משירות הפוש — אינו מוחק דבר: המנוי נשאר, ולכן
#: ``_open_delivery`` ממשיך להצליח ומסלול ה"אין מנוי" אינו נדלק. האירוע
#: תופס מקום במכסת המשתמש בכל סבב, ובכמות מספקת ממלא את חלון השליפה כולו
#: וחונק גם משתמשים אחרים.
#:
#: זהו דפוס ``cron-terminal-state``: ה-filter set תופס שורות שלא יהיו
#: ניתנות לעיבוד לעולם. ומשם גם צורת התיקון — הפסילה מעבירה את האירוע
#: ל**מצב סופי** (``needs_push=False``) ואינה מסתפקת בסינון
#: ``attempts < MAX`` בשאילתה: שורה שמוצתה הייתה יוצאת מהשאילתה אבל נשארת
#: דלוקה במסד לנצח — אותה תקלה בדיוק, רק מוסווית.
#:
#: חמישה ניסיונות הם כחמש דקות בקצב ברירת המחדל: מספיק כדי לגשר על תקלה
#: חולפת בשירות הפוש, ולא מספיק כדי שקונפיג שבור יחנוק את התור. התראה על
#: שמירת קובץ שלא הגיעה תוך חמש דקות ממילא איבדה את ערכה.
_PUSH_EVENT_MAX_ATTEMPTS = 5


def _claim_push_event(db, event_doc: dict, ttl_seconds: int | None = None) -> str | None:
    """תופס אירוע לשליחה כדי שלא יישלח פעמיים משני תהליכים.

    מעתיק את התבנית של :func:`_claim_reminder`: ``update_one`` עם תנאי ה-claim
    **בתוך הפילטר**, ובדיקת ``matched_count`` — ולא ``find_one_and_update``.
    הפילטר כולל גם ``needs_push: True``, כלומר את הערך שעל בסיסו האירוע
    נשלף: CAS שאינו בודק את מה שקרא אינו CAS.

    הרזרבציה נלקחת **לפני** השליחה, שהיא הפעולה החיצונית הבלתי הפיכה.

    מחזיר את **מזהה הבעלות** כשהתפיסה הצליחה, ו-``None`` אחרת. המזהה אינו
    קישוט: :func:`_resolve_push_event` מתנה בו את הכיבוי, כדי שמסירה ארוכה
    שה-claim שלה פג לא תכבה אירוע שבינתיים נתפס על ידי שולח אחר.
    """
    try:
        now = datetime.now(timezone.utc)
        ttl = max(10, int(os.getenv("PUSH_CLAIM_TTL_SECONDS", str(ttl_seconds or 60))))
        until = now + timedelta(seconds=ttl)
        try:
            import threading

            ident = threading.get_ident()
        except Exception:
            ident = 0
        owner = f"{os.getenv('HOSTNAME','')}-{os.getpid()}-{ident}"
        ev_id = event_doc.get("_id")
        if not ev_id:
            return None
        filt = {
            "_id": ev_id,
            "needs_push": True,
            # not currently claimed or claim expired
            "$or": [
                {"push_claimed_until": {"$exists": False}},
                {"push_claimed_until": {"$lte": now}},
            ],
        }
        upd = {
            "$set": {
                "push_claimed_by": owner,
                "push_claimed_at": now,
                "push_claimed_until": until,
            }
        }
        res = db.push_events.update_one(filt, upd)
        return owner if getattr(res, "matched_count", 0) else None
    except Exception:
        return None


def _cut_for_display(text: str, max_chars: int) -> str:
    """קיצור לתצוגה בהתראה — **בתווים ולא בבייטים** (H6), עם "…" כשנחתך.

    קיטום מוצהר לתצוגה בלבד: המקור נשמר במלואו, וההתראה מובילה אליו. סימני הכיוון של
    :func:`_notification_text` נוספים **אחרי** הקיצור, ולכן אינם נספרים בתקרה.
    """
    return text if len(text) <= max_chars else text[:max_chars] + "…"


# -- כיוון הטקסט בהתראה ---------------------------------------------------------
#
# התווים כתובים כרצף escape ולא כתו עצמו: bandit ו-ruff מסמנים תו כיווניות בקוד המקור
# כ-Trojan Source.

#: RIGHT-TO-LEFT MARK — תו בלתי נראה מסוג R: "אות" מימין לשמאל שאינה מוצגת.
_RLM = "\u200f"
#: RIGHT-TO-LEFT ISOLATE: פותח קטע מבודד שבתוכו הכיוון מימין לשמאל.
_RLI = "\u2067"
#: FIRST STRONG ISOLATE: פותח קטע מבודד שהכיוון שבתוכו נקבע לפי האות החזקה הראשונה בו.
_FSI = "\u2068"
#: POP DIRECTIONAL ISOLATE: סוגר את הבידוד האחרון שנפתח.
_PDI = "\u2069"
#: כל מה שפותח בידוד ונסגר ב-:data:`_PDI` — LRI (U+2066), :data:`_RLI` ו-:data:`_FSI`.
_ISOLATE_OPENERS = frozenset({"\u2066", _RLI, _FSI})
#: מחלקות ה-bidi של אות מימין לשמאל (עברית, ערבית) לפי ``unicodedata.bidirectional`` — אותה
#: הגדרה של ``handlers/advisor_text.py`` ו-``.github/pr-poem/pr_poem.py``.
_RTL_BIDI_CLASSES = frozenset({"R", "AL"})


def _has_rtl_letter(text: str) -> bool:
    return any(unicodedata.bidirectional(ch) in _RTL_BIDI_CLASSES for ch in text)


def _closed_isolates(text: str) -> str:
    """``text``, כשכל בידוד שנפתח בו נסגר בתוכו, ובלי PDI שאין לו פותח.

    שם שמגיע מהמשתמש יכול לשאת תווי בידוד משלו, וקיצור לתצוגה יכול לחתוך אחרי הפותח ולפני
    הסוגר. בידוד פתוח היה בולע את מה שבא אחרי השם — המרכאה הסוגרת והמשך הכותרת — ו-PDI
    יתום היה סוגר מוקדם מדי את הבידוד ש-:func:`_isolated_name` פתח סביב השם. בטקסט שעומד
    לבד PDI יתום ממילא אינו עושה דבר (UAX #9, X6a), ולכן הסרתו אינה משנה את תצוגת השם.
    embedding או override (RLE, RLO ודומיהם) שנפתחו בשם ולא נסגרו אינם צריכים טיפול: ה-PDI
    שסוגר את השם סוגר גם אותם (שם, X6a).
    """
    kept = []
    depth = 0
    for ch in text:
        if ch in _ISOLATE_OPENERS:
            depth += 1
        elif ch == _PDI:
            if not depth:
                continue
            depth -= 1
        kept.append(ch)
    return "".join(kept) + _PDI * depth


def _isolated_name(name: str) -> str:
    """שם (כותב, פתק, קובץ) כקטע מבודד: מה שבתוכו אינו מזיז את מה שסביבו, וההפך.

    **שם שיש בו אות מימין לשמאל נפתח ב-RLI, ולא ב-FSI.** FSI קובע את הכיוון שבתוכו לפי
    האות החזקה הראשונה, ולכן ``Handoff: שרשורי תגובות על פתקים — סשן 2.md`` היה נשאר בתוכו
    משמאל לימין — ``Handoff:`` בקצה השמאלי ו-``.md`` צמוד ל"שרשורי", בדיוק התקלה שהבידוד
    נועד לפתור. שם בלי אות כזו (``CC``, ``morass-Tech-theme.json``) נפתח ב-FSI ונקרא משמאל
    לימין, בלי לגרור איתו את המרכאות שסביבו.
    """
    if not name:
        return name
    opener = _RLI if _has_rtl_letter(name) else _FSI
    return opener + _closed_isolates(name) + _PDI


def _notification_text(template: str, **names: str) -> str:
    """כותרת או גוף של התראת פוש, מוכנים לתצוגה מימין לשמאל. **כל בוני ההתראות עוברים כאן.**

    ``template`` הוא מחרוזת קבועה מהקוד, ובה ``{שם}`` לכל ערך שמגיע מהמשתמש או מהמסד; הערכים
    עצמם אינם מפוענחים כתבנית. גוף שכולו ערך אחד נכתב ``"{body}"``.

    **למה זה נחוץ.** אנדרואיד קובע את כיוון השורה לפי האות החזקה הראשונה בטקסט — אות שיש
    לה כיוון; אימוג'י, רווח, ספרה ומרכאה אינם נחשבים — ומדלג על מה שבתוך בידוד (AOSP,
    ``TextDirectionHeuristics.FirstStrong`` ב-``frameworks/base``, קומיט ``1cdfff5`` מ-13.11.2026).
    ``💬 CC הגיב על "…"`` מתחילה באימוג'י ואחריו ``C``, ולכן כל השורה הוצגה משמאל לימין:
    ``CC`` בקצה השמאלי, וקטעי העברית והאנגלית בשורה שאחרי הגלישה בסדר הפוך. אותו דבר בגוף
    תזכורת שמתחיל ב-``# `is_latest` …`` ובשם קובץ שמתחיל באנגלית.

    **מה נוסף:** כשיש בטקסט אות מימין לשמאל — :data:`_RLM` בתחילתו, כך שהשורה מימין לשמאל
    בלי קשר למה שבא אחריו, וכל ערך מ-``names`` מבודד (:func:`_isolated_name`). טקסט בלי אות
    כזו חוזר כמו שהוא, בלי שום תו נוסף.

    **ה-RLM נחוץ גם כשהשם מבודד.** בכותרת הבידוד לבדו כבר מעביר את ההכרעה לעברית שאחרי השם,
    כי הכלל מדלג על מה שבתוך בידוד. אבל גוף שכולו ערך אחד הוא כולו קטע מבודד, ובלי ה-RLM אין
    בו אף אות שהכלל רואה — והשורה נופלת לברירת המחדל של המכשיר. נמדד בדפדפן, עם ריצת בקרה:
    ``tests/test_push_text_direction_browser.py``.

    **רק כאן.** הסימנים נוספים בבניית ה-payload ולא בשום מקום שבו הטקסט נשמר, נרשם ללוג או
    מוצג במקום אחר — :func:`_reminder_label` למשל מחזיר את השם בלעדיהם. הם נוספים אחרי
    :func:`_cut_for_display`, ולכן אינם נספרים בתקרות התווים, ובידוד שנפתח בתוך ערך שנחתך
    נסגר בתוכו (:func:`_closed_isolates`).

    **למה לא ``dir`` של ``showNotification``:** Chrome אינו מעביר אותו הלאה. Blink שומר אותו
    ב-``NotificationData.direction``, אבל ``CreateNotificationFromData`` ב-
    ``chrome/browser/notifications/platform_notification_service_impl.cc`` בונה את ההתראה
    רק מ-``title`` ו-``body``, ובאנדרואיד ``NotificationPlatformBridge`` מעביר אותם ל-
    ``setContentTitle`` / ``setContentText`` כמו שהם (Chromium, קומיט ``d6d5611`` מ-13.11.2026). וגם
    דפדפן שכן מכבד אותו קובע כיוון לכל ההתראה, ואינו מבודד שם באנגלית בתוך משפט.
    """
    raw = template.format(**names)
    if not _has_rtl_letter(raw):
        return raw
    return _RLM + template.format(**{key: _isolated_name(value) for key, value in names.items()})


def _build_file_saved_payload(event_doc: dict) -> dict | None:
    """בונה גוף התראה לאירוע ``file_saved``.

    מחזיר ``None`` כשחסר המידע שההתראה עומדת עליו — שם קובץ — כדי שלא תישלח
    התראה ריקה שאין בה מה לפתוח.
    """
    raw_name = event_doc.get("file_name")
    # הערך הגיע מחוץ לתהליך (ארגומנט של כלי MCP) ונשמר כפי שהוא; אין הבטחה
    # שהוא מחרוזת. בלי הבדיקה, החיתוך שמיד אחריה זורק על טיפוס אחר.
    name = raw_name.strip() if isinstance(raw_name, str) else ""
    if not name:
        return None
    # השם המלא, לפני הקיצור לתצוגה, הוא מה שמזהה את הקובץ לצורך ה-tag.
    full_name = name
    name = _cut_for_display(name, _PUSH_EVENT_NAME_MAX_CHARS)

    file_id_str = str(event_doc.get("file_id") or "")
    created = bool(event_doc.get("created"))
    title_text = _notification_text("📄 קובץ חדש נשמר" if created else "✏️ קובץ עודכן")
    body_text = _notification_text("{name}", name=name)

    return {
        "notification": {
            "title": title_text,
            "body": body_text,
            "icon": "/static/icons/app-icon-512.png",
            "badge": "/static/icons/app-icon-512.png",
            # ה-tag מזהה את **הקובץ**, לא את הגרסה. כל שמירה ב-CodeKeeper
            # היא מסמך חדש עם ``_id`` חדש (גרסאות append-only), ולכן tag
            # שנגזר מ-``file_id`` היה שונה בכל עדכון — ושתי שמירות רצופות
            # היו מגיעות כשתי התראות נערמות במקום שהשנייה תחליף את הראשונה,
            # שזו כל מטרתו של ``tag``.
            #
            # מה שמזהה קובץ כאן הוא שמו (יחד עם המשתמש, שממילא מקבל רק את
            # ההתראות שלו), וה-hash שומר על אורך קבוע במקום להכניס שם
            # באורך שרירותי לתוך גוף ההתראה.
            "tag": "mcp-file-" + hashlib.sha256(full_name.encode("utf-8")).hexdigest()[:16],
            "silent": False,
            "requireInteraction": False,
            # רשימה ריקה במכוון, ולא כפתור משלנו. ה-Service Worker פותח רק
            # על open_note או על לחיצה בלי action (``shouldOpen`` ב-sw.js),
            # ולכן התראה שנושאת כפתור בשם חדש לא תיפתח כלל אצל מי שה-SW שלו
            # עדיין ישן — וה-SW מתעדכן באיחור. בלי כפתורים, לחיצה על גוף ההתראה מגיעה ל-SW
            # בלי action, נופלת למסלול הפתיחה, ומנותבת ל-/md/<file_id>.
            # ‏JS מתייחס למערך ריק כ-truthy, ולכן הוא גובר על ברירת המחדל
            # של הפתקים במקום ליפול אליה.
            "actions": [],
        },
        "data": {
            "type": "mcp_file_saved",
            # ה-SW מנתב לפי note_id ואז file_id. אין כאן פתק, ולכן note_id
            # ריק ו-file_id הוא שמוביל לעמוד הקובץ.
            "note_id": "",
            "file_id": file_id_str,
            "board_id": "",
            "title": title_text,
            "body": body_text,
        },
    }


def _build_note_comment_payload(
    event_doc: dict,
    *,
    note_titles: Dict[str, str],
    comments: Dict[Tuple[str, str], dict],
) -> dict | None:
    """בונה גוף התראה לאירוע ``note_comment`` — תגובה של סוכן על פתק.

    האירוע אינו נושא את הטקסט — רק מזהים, את היעד של הפתק ואת הכותב (``nt.note_comment_push_event``);
    שם הפתק והתגובה עצמה נקראו **טריים**, למנה כולה, ב-:func:`_note_comment_builder`, ומגיעים
    לכאן כמילונים.

    ``None`` — ואז האירוע נסגר כ-``incomplete_event`` ולא נשלח — כשאין מה לפתוח: מזהה פגום,
    פתק שנמחק (או שאינו של המשתמש), תגובה שאינה בשרשור או ששייכת לפתק אחר, תגובה שנמחקה
    ובמקומה "התגובה נמחקה" (``nt.is_deleted_comment``), או תגובה שאינה של סוכן (רק תגובת
    סוכן מתריעה; ה-MCP אוכף את זה ברישום, וכאן זה נבדק שוב מול מה שבמסד).

    **הטקסט עובר ניקוי סודות לפני הקיצור** (K13): ההתראה מוצגת גם במסך הנעילה, וה-Service
    Worker מדווח את תחילת הגוף הגולמי ל-``/api/push/sw-report``. ניקוי אחרי קיצור היה מפספס
    טוקן שנחתך באמצע, כי הדפוסים דורשים אורך מינימלי. סימני הכיוון (:func:`_notification_text`)
    נוספים אחרון, אחרי הקיצור.
    """
    note_id = event_doc.get("note_id")
    thread_id = nt.parse_thread_id(event_doc.get("thread_id"))
    comment_id = event_doc.get("comment_id")
    if not nt.is_canonical_note_id(note_id) or thread_id is None or not isinstance(comment_id, str):
        return None
    if note_id not in note_titles:
        return None
    comment = comments.get((thread_id, comment_id))
    if not isinstance(comment, dict) or comment.get("note_id") != note_id:
        return None
    # **תגובה שנמחקה אחרי שהאירוע נרשם אינה מתריעה.** תגובה שירדה מהשרשור כבר אינה ב-``comments``
    # (למעלה). אבל כשהיא הייתה היחידה בשרשור, במקומה עומדת "התגובה נמחקה" — עם **אותו מזהה**, בלי
    # גוף ובלי כותב (``nt.delete_comment``) — ולכן היא נמצאת לפי המזהה, ונבדקת כאן במפורש, ולא רק
    # דרך הכותב או הגוף החסרים.
    if nt.is_deleted_comment(comment):
        return None
    author = comment.get("author")
    if not isinstance(author, dict) or author.get("kind") != nt.AUTHOR_AGENT:
        return None
    body = comment.get("body")
    if not isinstance(body, str):
        return None
    # גם השם של הכותב עובר ניקוי: לקוח שאינו ב-``nt.AGENT_CLIENT_LABELS`` מוצג בשם שהלקוח עצמו
    # מסר בחיבור (``nt.author_label``), והוא חלק מהכותרת שבמסך הנעילה בדיוק כמו שם הפתק.
    label = " ".join(redact_secrets(nt.author_label(author, user_name="")).split())
    note_title = _cut_for_display(" ".join(redact_secrets(note_titles[note_id]).split()), _PUSH_NOTE_TITLE_MAX_CHARS)
    # **תגובה מסומנת "עצר ומחכה לך"** (``nt.BLOCKS_ON_USER_FIELD``) — "עצר ומחכה לך" בא במקום "הגיב על", כך שכבר
    # מההתראה רואים שהעבודה נעצרה. הסימון נקרא מהתגובה הטרייה (``comments``), ולא מהאירוע.
    if comment.get(nt.BLOCKS_ON_USER_FIELD) is True:
        if note_title:
            title_text = _notification_text(
                '💬 {label} עצר ומחכה לך ב"{note_title}"', label=label, note_title=note_title
            )
        else:
            title_text = _notification_text("💬 {label} עצר ומחכה לך בפתק", label=label)
    elif note_title:
        title_text = _notification_text(
            '💬 {label} הגיב על "{note_title}"', label=label, note_title=note_title
        )
    else:
        title_text = _notification_text("💬 {label} הגיב על פתק", label=label)
    preview = _cut_for_display(" ".join(redact_secrets(body).split()), _PUSH_COMMENT_PREVIEW_MAX_CHARS)
    body_text = _notification_text("{body}", body=preview)
    return {
        "notification": {
            "title": title_text,
            "body": body_text,
            "icon": "/static/icons/app-icon-512.png",
            "badge": "/static/icons/app-icon-512.png",
            # התראה אחת לכל שרשור: תגובה חדשה באותו שרשור מחליפה את הקודמת במגש, ולא
            # נערמת לידה — אותו היגיון של ה-tag של ``file_saved``.
            "tag": "note-thread-" + thread_id,
            "silent": False,
            "requireInteraction": False,
            # בלי כפתורים, מאותו נימוק של ``file_saved``: ברירת המחדל של ה-SW היא כפתורי
            # תזכורת ("דחה 10 דק׳"), ותגובה אינה תזכורת שאפשר לדחות.
            "actions": [],
        },
        "data": {
            # ה-SW מבדיל לפי ``type``: לחיצה על התראת תגובה **אינה** מאשרת תזכורת של הפתק,
            # ופותחת את השרשור (``/note/<id>?thread=<id>``).
            "type": nt.NOTE_COMMENT_PUSH_KIND,
            "note_id": note_id,
            "thread_id": thread_id,
            "file_id": "",
            "board_id": "",
            "title": title_text,
            "body": body_text,
        },
    }


def _note_comment_builder(db, user_id: Any, events: list[dict]) -> Callable[[dict], Optional[dict]]:
    """מכין את מה שבוני ``note_comment`` של המנה צריכים — **שתי שאילתות למנה כולה**, ולא
    קריאה לכל אירוע (N+1): שמות הפתקים (``sticky_notes``, רק ``title``) והתגובות עצמן
    (``nt.comments_by_ref``, שמסנן במסד ומחזיר רק את התגובות שנשאלו). שתיהן תחומות ל-
    ``user_id`` של המנה. כשל של המסד עולה ל-:func:`_send_events_for_user`, שמשאיר את
    האירועים לסבב הבא.
    """
    from bson import ObjectId  # type: ignore

    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        # אירועי ``note_comment`` נרשמים עם ``int(user_id)`` (``nt.note_comment_push_event``);
        # מזהה אחר אינו יכול להיות של אירוע כזה, ואין לו פתקים לקרוא.
        return lambda _ev: None
    note_oids = []
    refs = []
    for ev in events:
        note_id = ev.get("note_id")
        if nt.is_canonical_note_id(note_id):
            note_oids.append(ObjectId(note_id))
        refs.append((ev.get("thread_id"), ev.get("comment_id")))
    note_titles: Dict[str, str] = {}
    if note_oids:
        for doc in db.sticky_notes.find({"_id": {"$in": note_oids}, "user_id": uid}, {"title": 1}):
            title = doc.get("title")
            note_titles[str(doc["_id"])] = title if isinstance(title, str) else ""
    comments = nt.comments_by_ref(db[nt.NOTE_THREADS_COLLECTION], user_id=uid, refs=refs)
    return lambda ev: _build_note_comment_payload(ev, note_titles=note_titles, comments=comments)


class _EventKind(NamedTuple):
    """סוג אירוע ש-``push_events`` יודע לשלוח."""

    #: שדות האירוע שהבונה קורא. **ההיטלה של :func:`_send_due_events_once` נגזרת מהם**
    #: (:func:`_event_projection`), ולכן סוג חדש אינו יכול "לשכוח" להוסיף את שדותיו להיטלה.
    fields: Tuple[str, ...]
    #: ``(db, user_id, events) -> build``: קורא פעם אחת לכל מנה של משתמש את מה שהבונה צריך
    #: מהמסד, ומחזיר את הבונה של אירוע בודד. ``build`` מחזיר גוף התראה, או ``None`` כשאין מה
    #: לשלוח.
    make_builder: Callable[[Any, Any, list], Callable[[dict], Optional[dict]]]


def _static_builder(build: Callable[[dict], Optional[dict]]):
    """``make_builder`` לסוג שאינו קורא מהמסד: אותו בונה לכל מנה."""
    return lambda _db, _user_id, _events: build


#: בורר לפי ``kind``. אירוע שסוגו אינו כאן אינו נשלח — ראו
#: :func:`_send_events_for_user` לטיפול בו. הבורר קיים כדי שגרסת WebApp
#: שרצה לצד שירות MCP חדש יותר לא תשלח התראה שאינה יודעת לבנות.
_EVENT_KINDS: Dict[str, _EventKind] = {
    "file_saved": _EventKind(
        fields=("file_name", "file_id", "created"),
        make_builder=_static_builder(_build_file_saved_payload),
    ),
    nt.NOTE_COMMENT_PUSH_KIND: _EventKind(
        fields=("note_id", "thread_id", "comment_id"),
        make_builder=_note_comment_builder,
    ),
}

#: השדות שהשולח עצמו קורא בכל אירוע, בלי קשר לסוג.
_EVENT_BASE_FIELDS = (
    "_id",
    "user_id",
    "kind",
    "created_at",
    # בלי זה ``_record_delivery_failure`` קורא ``None`` בכל סבב, מתחיל לספור מאחת,
    # ולעולם אינו מגיע לתקרה — כלומר התקרה קיימת בקוד ואינה קיימת בפועל.
    "attempts",
)


def _event_projection() -> Dict[str, int]:
    """ההיטלה של שליפת האירועים: :data:`_EVENT_BASE_FIELDS` ועוד השדות שכל סוג הצהיר עליהם.

    **נגזרת ולא מוקלדת — זה תיקון השורש של מלכודת ההיטלה הקבועה.** עד ``note_comment``
    ההיטלה הייתה רשימה מוקלדת של שדות ``file_saved``, וסוג חדש היה מגיע לבונה שלו בלי
    המזהים שלו: הבונה מחזיר ``None``, והאירוע נסגר כ-``incomplete_event`` — בשקט.
    """
    fields = set(_EVENT_BASE_FIELDS)
    for spec in _EVENT_KINDS.values():
        fields.update(spec.fields)
    return {name: 1 for name in sorted(fields)}


def _resolve_push_event(
    db, event_doc: dict, *, sent: bool, reason: str = "", owner: str | None = None
) -> None:
    """מסמן אירוע כמטופל, כדי שלא ייבחר שוב בסבב הבא.

    ``sent_at`` ו-``skipped_reason`` הם **עקבות בלבד** — שום קוד אינו מסתעף
    עליהם. מה שמכבה את האירוע הוא ``needs_push``, וזה השדה שהשאילתה קוראת.

    כש-``owner`` נמסר, הכיבוי מותנה בכך שה-claim **עדיין שלנו**: מסירה
    שנמשכה מעבר ל-``PUSH_CLAIM_TTL_SECONDS`` משחררת את האירוע, שולח אחר
    יכול לתפוס אותו, ובלי התנאי היינו מכבים אירוע שכבר אינו בבעלותנו —
    ודורסים את הסימון שלו. זו אותה זהירות שבה מסלול התזכורות מתנה את
    הכיבוי שלו ב-``remind_at`` שלא השתנה.

    בלי ``owner`` (אירוע שנפסל לפני שנתפס) הכיבוי מתבצע לפי המזהה בלבד.
    """
    try:
        filt: dict[str, Any] = {"_id": event_doc.get("_id")}
        if owner is not None:
            filt["push_claimed_by"] = owner
        fields: dict[str, Any] = {
            "needs_push": False,
            "updated_at": datetime.now(timezone.utc),
        }
        if sent:
            fields["sent_at"] = datetime.now(timezone.utc)
        elif reason:
            fields["skipped_reason"] = reason
        db.push_events.update_one(filt, {"$set": fields})
    except Exception:
        pass


def _user_has_subscriptions(db, user_id: int | str) -> bool | None:
    """האם למשתמש יש מנוי פוש. ``None`` כשלא הצלחנו לברר.

    ההבחנה בין ``False`` ל-``None`` היא כל תכלית הפונקציה: "אין מנוי" הוא מצב
    יציב שלא ישתנה מעצמו, ואילו כשל בירור הוא תקלה חולפת. אירוע אינו נפסל על
    סמך בירור שנכשל.
    """
    try:
        return bool(
            db.push_subscriptions.find_one(
                {"user_id": {"$in": _user_id_variants(user_id)}}, {"_id": 1}
            )
        )
    except Exception:
        return None


def _record_delivery_failure(db, event_doc: dict, *, owner: str | None = None) -> None:
    """סופר ניסיון מסירה שנכשל, ופוסל את האירוע כשנגמרו הניסיונות.

    המונה עולה ב-``$inc`` ולא בכתיבת ערך מחושב, וההחלטה לפסול נגזרת מהערך
    שנקרא ועוד אחד. ההפרש היחיד שיכול להיווצר בין השניים הוא ניסיון אחד,
    והוא נסבל — מה שאסור היה להיסבל הוא אירוע שאינו מגיע למצב סופי לעולם.
    """
    try:
        attempts = int(event_doc.get("attempts") or 0) + 1
    except Exception:
        attempts = 1
    exhausted = attempts >= _PUSH_EVENT_MAX_ATTEMPTS
    try:
        filt: dict[str, Any] = {"_id": event_doc.get("_id")}
        if owner is not None:
            filt["push_claimed_by"] = owner
        now = datetime.now(timezone.utc)
        fields: dict[str, Any] = {
            "updated_at": now,
            # משחררים את ה-claim: המסירה כבר הסתיימה, ואין סיבה להחזיק את
            # האירוע עד שה-TTL יפוג. בלי זה הניסיון החוזר תלוי בכך שהסבב
            # הבא יאחר — ``PUSH_CLAIM_TTL_SECONDS`` ו-``PUSH_SEND_INTERVAL_SECONDS``
            # שווים בברירת המחדל, כך שאירוע שנכשל היה עלול להידלג בסבב
            # הבא ולחכות סבב נוסף על כל ניסיון.
            "push_claimed_until": now,
        }
        if exhausted:
            fields["needs_push"] = False
            fields["skipped_reason"] = "delivery_failed"
        db.push_events.update_one(filt, {"$set": fields, "$inc": {"attempts": 1}})
    except Exception:
        return
    if exhausted:
        try:
            from observability import emit_event  # type: ignore

            emit_event(
                "push_event_delivery_exhausted",
                severity="warning",
                user_id=str(event_doc.get("user_id") or ""),
                attempts=int(attempts),
            )
        except Exception:
            pass


def _send_events_for_user(user_id: int | str, events: list[dict]) -> None:
    """שולח את אירועי ה-MCP של משתמש אחד, דרך אותה ליבת מסירה של התזכורות."""
    ctx = _open_delivery(user_id)
    if ctx is None:
        # ``_open_delivery`` מחזיר None בשני מצבים שונים לחלוטין, וההבחנה
        # ביניהם קריטית:
        #
        # * **אין מנוי פוש** — מצב יציב. האירוע לא יישלח לעולם, וכל עוד
        #   ``needs_push`` שלו דלוק הוא נשלף בכל סבב ותופס מקום במכסה. מי
        #   שעובד מול ה-MCP בלי להירשם לפוש בדפדפן צובר כך תור שחונק את
        #   המשתמשים שכן נרשמו. לכן הוא נפסל כאן.
        # * **תקלת קונפיג** — חסר מפתח VAPID פרטי, או ש-``pywebpush`` אינו
        #   מותקן. זה חולף, ופסילה בגללו הייתה הופכת תקלה זמנית לאובדן
        #   התראות קבוע.
        db = get_db()
        if _user_has_subscriptions(db, user_id) is False:
            # פוסלים את **כל** הממתינים של המשתמש ולא רק את המנה שהגיעה
            # לכאן. ``max_per_user`` מגביל שליחות, ופסילה אינה שליחה אלא
            # ``update`` יחיד; טפטוף שלה לפי אותה מכסה היה מותיר תור חוסם
            # למשך שעות, שזו בדיוק התקלה שהפסילה נועדה למנוע.
            try:
                db.push_events.update_many(
                    {"user_id": {"$in": _user_id_variants(user_id)}, "needs_push": True},
                    {"$set": {
                        "needs_push": False,
                        "skipped_reason": "no_subscriptions",
                        "updated_at": datetime.now(timezone.utc),
                    }},
                )
            except Exception:
                pass
        return
    db = ctx.db

    # הבונה של כל סוג מוכן פעם אחת למנה, בפעם הראשונה שהסוג מופיע בה — עם כל אירועי
    # הסוג במנה, כדי שהקריאות מהמסד יהיו לפי סוג ולא לפי אירוע. סוג שההכנה שלו נכשלה
    # בשגיאת מסד נשאר כאן ``None``: האירועים שלו נשארים דלוקים לסבב הבא, כי כשל קריאה
    # חולף אינו סיבה לסגור אותם (``_resolve_push_event`` הוא מצב סופי).
    builders: Dict[str, Optional[Callable[[dict], Optional[dict]]]] = {}
    for ev in events:
        kind = str(ev.get("kind") or "")
        spec = _EVENT_KINDS.get(kind)
        if spec is None:
            # סוג שאינו מוכר לגרסה הזו. מכבים אותו במקום להשאירו דלוק,
            # אחרת הוא ייבחר בכל סבב מכאן והלאה בלי שיישלח לעולם.
            _resolve_push_event(db, ev, sent=False, reason="unknown_kind")
            try:
                from observability import emit_event  # type: ignore

                emit_event(
                    "push_event_unknown_kind",
                    severity="warning",
                    user_id=str(user_id),
                    kind=kind[:64],
                )
            except Exception:
                pass
            continue
        if kind not in builders:
            try:
                builders[kind] = spec.make_builder(
                    db, user_id, [e for e in events if str(e.get("kind") or "") == kind]
                )
            except PyMongoError:
                logger.warning("push: preparing %s events failed; they stay pending", kind, exc_info=True)
                builders[kind] = None
        builder = builders[kind]
        if builder is None:
            continue
        payload = builder(ev)
        if payload is None:
            _resolve_push_event(db, ev, sent=False, reason="incomplete_event")
            continue
        # תפיסה לפני השליחה, לא אחריה.
        #
        # ‏fail-closed, בשונה ממסלול התזכורות שנופל שם ל"שליחה best-effort"
        # כשה-claim זורק: ‏_claim_push_event בולע חריגות ומחזיר None, וכשל
        # שלו משמעו שייתכן ששולח אחר מחזיק את האירוע. כפילות גרועה כאן
        # מהחמצה — הסבב הבא ייקח אותו ממילא.
        owner = _claim_push_event(db, ev)
        if not owner:
            continue
        try:
            from observability import emit_event  # type: ignore

            emit_event(
                "push_event_send_attempt",
                severity="info",
                user_id=str(user_id),
                kind=kind,
                subs=len(ctx.subs),
            )
        except Exception:
            pass
        if _deliver_payload(ctx, payload, idempotency_key=str(ev.get("_id") or "")):
            _resolve_push_event(db, ev, sent=True, owner=owner)
        else:
            # בלי הענף הזה האירוע נשאר דלוק בלי שנכתב עליו דבר, וחוזר
            # לסבב הבא לנצח.
            _record_delivery_failure(db, ev, owner=owner)

    _close_delivery(ctx)


def _send_due_events_once(max_users: int = 100, max_per_user: int = 10) -> None:
    """סורק אירועי כתיבה ממתינים ושולח אותם, מקובצים לפי משתמש.

    שאילתה אחת ולא שתיים: לאוסף הזה אין מסמכים היסטוריים בלי ``needs_push``,
    ולכן אין מסלול legacy כמו ב-:func:`_send_due_once`. הפילטר מתחיל ב-
    ``needs_push: True`` כדי שהאינדקס החלקי ייסע.
    """
    db = get_db()
    total_needed = max_users * max_per_user
    try:
        raw = list(
            db.push_events
            .find({"needs_push": True}, _event_projection())
            .sort("created_at", 1)
            .limit(total_needed)
        )
    except Exception:
        return

    by_user: Dict[str, list] = {}
    for ev in raw:
        if not isinstance(ev, dict):
            continue
        uid = ev.get("user_id")
        if uid is None:
            continue
        by_user.setdefault(str(uid), []).append(ev)
    for uid, items in list(by_user.items())[:max_users]:
        _send_events_for_user(uid, items[:max_per_user])


def _reminder_label(db, reminder_doc: dict) -> str:
    """השורה שמתחת לכותרת בהתראת תזכורת: :func:`sticky_notes_target.note_label` — שם
    הפתק, ובלעדיו השורה הראשונה שלו. אותה פונקציה מזינה את חלונית הפעמון
    (``sticky_notes_api.reminders_list``) ואת הדשבורד, כך שכולם מציגים את הפתק באותו שם.

    מחרוזת ריקה כשהפתק לא נמצא: ההתראה עדיין נשלחת, עם הכותרת בלבד.

    **הפתק נשלף רק מבין הפתקים של בעל התזכורת** (K12), כמו ב-``reminders_list``: תזכורת
    פגומה שמצביעה על פתק של משתמש אחר הייתה מציגה את שמו או את השורה הראשונה שלו לנמען. תזכורת בלי
    ``user_id`` אינה מציגה כלום — fail-closed, ולא "כל פתק עם המזהה הזה". הצורות של המזהה
    (מספר ומחרוזת) מ-:func:`_user_id_variants`, כמו בשאר המודול.
    """
    note_id = str(reminder_doc.get("note_id") or "")
    owner = reminder_doc.get("user_id")
    if not note_id or owner is None:
        return ""
    try:
        from bson import ObjectId  # type: ignore
        from bson.errors import InvalidId  # type: ignore

        # מזהה שאינו ObjectId נשמר בתזכורות ישנות כמחרוזת; מחפשים אותו גם כך, כמו
        # ``reminders_list``. ‏``InvalidId`` הוא התשובה של ``bson`` למחרוזת שאינה
        # ObjectId (נבדק ב-pymongo 4.15.3) — לא כשל, אלא "חפש כמחרוזת".
        ids: list = []
        try:
            ids.append(ObjectId(note_id))
        except InvalidId:
            pass
        ids.append(note_id)
        owner_ids = _user_id_variants(owner)
        for candidate in ids:
            note = db.sticky_notes.find_one({"_id": candidate, "user_id": {"$in": owner_ids}}, NOTE_LABEL_FIELDS)
            if isinstance(note, dict):
                return note_label(note)
    except Exception:
        # גבול של לולאת השליחה, ולא "הפתק לא נמצא": התזכורת כבר נתפסה
        # (``_claim_reminder``), וחריגה שעולה מכאן עוצרת את כל הסבב: ``_send_for_user``
        # ו-``_send_due_once`` אינם עוטפים משתמש בודד, ולכן כל משתמש שאחריו לא מקבל
        # פוש — ושוב בכל סבב שבו התזכורת הזו נתפסת מחדש. לכן ההתראה יוצאת בלי השורה
        # הזו, והחריגה נרשמת במלואה.
        logger.exception("push_reminder_label_failed")
        return ""
    return ""


@push_bp.route("/test", methods=["POST"])
@require_auth
def test_push():
    """Send a quick test push to current user's subscriptions.

    Returns JSON with send results to help debugging in environments.
    """
    try:
        user_id = _session_user_id()
        db = get_db()
        subs = list(db.push_subscriptions.find({"user_id": {"$in": _user_id_variants(user_id)}}))
        if not subs:
            return jsonify({"ok": False, "error": "no_subscriptions"}), 400

        runtime_versions: dict[str, str] = {}
        try:
            import sys

            runtime_versions["python"] = str(sys.version.split()[0])
        except Exception:
            pass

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

        runtime_versions["cryptography"] = _dist_version("cryptography")
        runtime_versions["py_vapid"] = _dist_version("py-vapid", "py_vapid")
        runtime_versions["pywebpush"] = _dist_version("pywebpush")

        remote_cfg = _remote_delivery_cfg()
        use_remote = bool(remote_cfg.get("enabled"))
        if not use_remote:
            _, vapid_private = _coerce_vapid_pair()
            vapid_email = (os.getenv("VAPID_SUB_EMAIL") or os.getenv("SUPPORT_EMAIL") or "").strip()
            if not vapid_private:
                return jsonify({"ok": False, "error": "missing_vapid_private_key"}), 500
            try:
                from pywebpush import webpush, WebPushException  # type: ignore
                import json
            except Exception:
                return jsonify({"ok": False, "error": "pywebpush_not_available"}), 500

        title_text = _notification_text("🔔 בדיקת פוש")
        body_text = _notification_text("זוהי הודעת בדיקה")
        
        # Payload format: notification object at top level (FCM standard)
        # data object for custom handling in SW
        payload = {
            "notification": {
                "title": title_text,
                "body": body_text,
                "icon": "/static/icons/app-icon-512.png",
                "badge": "/static/icons/app-icon-512.png",
                "tag": "push-test",
                "silent": False,
                "requireInteraction": False,
            },
            "data": {
                "type": "test",
                "title": title_text,
                "body": body_text,
            },
        }
        sent = 0
        errors: list[dict[str, Any]] = []
        for sub in subs:
            ep = str(sub.get("endpoint") or "")
            info = sub.get("subscription") or {"endpoint": ep, "keys": sub.get("keys")}
            content_enc = (
                sub.get("content_encoding")
                or sub.get("contentEncoding")
                or (info.get("contentEncoding") if isinstance(info, dict) else None)
            )
            try:
                ce = str(content_enc).strip().lower() if content_enc is not None else ""
            except Exception:
                ce = ""
            if ce not in ("aesgcm", "aes128gcm"):
                ce = "aes128gcm"

            if use_remote:
                ok, status_code, err = _post_to_worker(
                    info if isinstance(info, dict) else {},
                    payload,
                    content_encoding=ce,
                    ttl=_PUSH_TEST_TTL_SECONDS,
                    urgency=_PUSH_DELIVERY_URGENCY,
                )
                if ok:
                    sent += 1
                else:
                    # Worker returned ok: false - log the exact error for debugging
                    errors.append({"endpoint": ep, "status": int(status_code or 0), "error": str(err or "")})
                    try:
                        from observability import emit_event  # type: ignore
                        emit_event(
                            "push_test_worker_error",
                            severity="warning",
                            user_id=str(user_id),
                            endpoint_hash=_hash_endpoint(ep),
                            status_code=int(status_code or 0),
                            error=str(err or ""),
                        )
                    except Exception:
                        pass
                continue

            # Local pywebpush path
            try:
                delivered = False
                last_err: Exception | None = None
                urgency_headers = {"Urgency": _PUSH_DELIVERY_URGENCY} if _PUSH_DELIVERY_URGENCY else None
                for key_variant in _vapid_key_candidates(vapid_private):
                    try:
                        webpush(
                            subscription_info=info,
                            data=json.dumps(payload, ensure_ascii=False),
                            vapid_private_key=key_variant,
                            vapid_claims={"sub": (f"mailto:{vapid_email}" if vapid_email and not vapid_email.startswith("mailto:") else vapid_email) or "mailto:support@example.com"},
                            content_encoding=ce,
                            ttl=_PUSH_TEST_TTL_SECONDS,
                            headers=urgency_headers,
                        )
                        delivered = True
                        last_err = None
                        break
                    except Exception as inner_ex:
                        last_err = inner_ex
                        continue
                if not delivered and last_err is not None:
                    raise last_err
                if delivered:
                    sent += 1
            except Exception as ex:
                status = 0
                try:
                    from pywebpush import WebPushException  # type: ignore

                    if isinstance(ex, WebPushException):
                        status = getattr(getattr(ex, "response", None), "status_code", 0) or 0
                except Exception:
                    pass
                err_str = ""
                try:
                    err_str = f"{type(ex).__name__}: {ex}"
                except Exception:
                    err_str = ""
                errors.append({"endpoint": ep, "status": int(status or 0), "error": err_str})
                # מקביל ל-push_test_worker_error במסלול המרוחק: בלי זה השגיאה
                # חוזרת ללקוח ב-JSON אבל לא מגיעה ללוגים, ואי אפשר לאבחן בדיעבד.
                try:
                    from observability import emit_event  # type: ignore

                    emit_event(
                        "push_test_local_error",
                        severity="warning",
                        user_id=str(user_id),
                        endpoint_hash=_hash_endpoint(ep),
                        status_code=int(status or 0),
                        error=_redact_error(err_str)[:300],
                    )
                except Exception:
                    pass
        try:
            from observability import emit_event  # type: ignore

            emit_event(
                "push_test_result",
                severity=("info" if sent else "warning"),
                user_id=str(user_id),
                sent=int(sent),
                errors=len(errors),
            )
        except Exception:
            pass
        # Aggregate error codes for easier client display
        code_counts: dict[int, int] = {}
        for e in errors:
            c = int(e.get("status") or 0)
            code_counts[c] = code_counts.get(c, 0) + 1
        return jsonify({"ok": True, "sent": sent, "errors": errors, "codes": code_counts, "runtime": runtime_versions}), 200
    except Exception as ex:
        # Log full exception server-side; do not leak details to client
        try:
            import logging

            logging.exception("Unhandled exception in push_api.test_push")
        except Exception:
            pass
        return jsonify({"ok": False, "error": "internal_error"}), 500


@push_bp.route("/subscriptions", methods=["GET"])
@require_auth
def list_subscriptions():
    """List all push subscriptions for the current user.
    
    Helps debug stale subscription issues by showing all registered endpoints.
    """
    try:
        user_id = _session_user_id()
        db = get_db()
        subs = list(db.push_subscriptions.find({"user_id": {"$in": _user_id_variants(user_id)}}))
        
        # Build safe response without exposing full keys
        result = []
        for s in subs:
            ep = str(s.get("endpoint") or "")
            created = s.get("created_at")
            updated = s.get("updated_at")
            
            # Identify push service provider from endpoint URL
            provider = "unknown"
            if "fcm.googleapis.com" in ep:
                provider = "fcm_chrome"
            elif "updates.push.services.mozilla.com" in ep:
                provider = "mozilla_firefox"
            elif "wns.windows.com" in ep or "notify.windows.com" in ep:
                provider = "wns_edge"
            elif "push.apple.com" in ep:
                provider = "apns_safari"
            
            result.append({
                "endpoint_hash": _hash_endpoint(ep),
                "endpoint_preview": ep[:60] + "..." if len(ep) > 60 else ep,
                "provider": provider,
                "created_at": created.isoformat() if created else None,
                "updated_at": updated.isoformat() if updated else None,
                "content_encoding": s.get("content_encoding") or "aes128gcm",
            })
        
        return jsonify({
            "ok": True,
            "count": len(result),
            "subscriptions": result,
        }), 200
    except Exception:
        return jsonify({"ok": False, "error": "Failed to list subscriptions"}), 500


@push_bp.route("/subscriptions/cleanup", methods=["POST"])
@require_auth
def cleanup_subscriptions():
    """Remove all subscriptions for current user older than specified days.
    
    Body: { "older_than_days": 30 } (default: 30)
    This helps clean up stale subscriptions from old devices/browsers.
    """
    try:
        user_id = _session_user_id()
        db = get_db()
        payload = request.get_json(silent=True) or {}
        raw_days = payload.get("older_than_days")
        # Handle explicit 0 correctly - don't treat it as missing
        days = int(raw_days) if raw_days is not None else 30
        if days < 1:
            days = 1
        
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        
        # Find subscriptions to delete
        filt = {
            "user_id": {"$in": _user_id_variants(user_id)},
            "$or": [
                {"updated_at": {"$lt": cutoff}},
                {"updated_at": {"$exists": False}, "created_at": {"$lt": cutoff}},
            ]
        }
        count_before = db.push_subscriptions.count_documents({"user_id": {"$in": _user_id_variants(user_id)}})
        result = db.push_subscriptions.delete_many(filt)
        deleted = result.deleted_count if hasattr(result, "deleted_count") else 0
        count_after = db.push_subscriptions.count_documents({"user_id": {"$in": _user_id_variants(user_id)}})
        
        try:
            from observability import emit_event
            emit_event(
                "push_subscriptions_cleanup",
                severity="info",
                user_id=str(user_id),
                deleted=deleted,
                remaining=count_after,
            )
        except Exception:
            pass
        
        return jsonify({
            "ok": True,
            "deleted": deleted,
            "remaining": count_after,
            "cutoff_date": cutoff.isoformat(),
        }), 200
    except Exception:
        return jsonify({"ok": False, "error": "Cleanup failed"}), 500


@push_bp.route("/subscriptions/delete-all", methods=["DELETE"])
@require_auth
def delete_all_subscriptions():
    """Delete ALL push subscriptions for current user.
    
    Use this to completely reset and re-register fresh.
    """
    try:
        user_id = _session_user_id()
        db = get_db()
        
        result = db.push_subscriptions.delete_many({"user_id": {"$in": _user_id_variants(user_id)}})
        deleted = result.deleted_count if hasattr(result, "deleted_count") else 0
        
        try:
            from observability import emit_event
            emit_event(
                "push_subscriptions_delete_all",
                severity="info",
                user_id=str(user_id),
                deleted=deleted,
            )
        except Exception:
            pass
        
        return jsonify({
            "ok": True,
            "deleted": deleted,
            "message": "All subscriptions deleted. Please re-enable push notifications to create a fresh subscription.",
        }), 200
    except Exception:
        return jsonify({"ok": False, "error": "Delete failed"}), 500


@push_bp.route("/sw-report", methods=["POST"])
def sw_report():
    """Receive diagnostic reports from Service Worker.
    
    This endpoint allows the SW to "phone home" when it receives a push,
    so we can see in server logs whether the SW is getting the messages.
    No auth required - we want this to work even if session expired.
    """
    try:
        payload = request.get_json(silent=True) or {}
        event_type = str(payload.get("event") or "unknown")
        status = str(payload.get("status") or "unknown")
        error_msg = str(payload.get("error") or "")
        raw_data = str(payload.get("raw_data") or "")[:500]  # Truncate for safety
        timestamp = str(payload.get("timestamp") or "")
        endpoint_hash = str(payload.get("endpoint_hash") or "").strip().lower()
        if endpoint_hash and (len(endpoint_hash) != 12 or any(c not in "0123456789abcdef" for c in endpoint_hash)):
            endpoint_hash = ""

        now_iso = datetime.now(timezone.utc).isoformat()
        record: dict[str, Any] = {
            "ts": now_iso,
            "client_timestamp": timestamp,
            "event": event_type,
            "status": status,
            "error": (error_msg[:240] if error_msg else ""),
            "raw_data_preview": (raw_data[:160] if raw_data else ""),
        }
        if endpoint_hash:
            record["endpoint_hash"] = endpoint_hash

        # Try to attach user_id if session cookie exists (SW fetch is same-origin).
        try:
            uid = session.get("user_id")
        except Exception:
            uid = None
        try:
            if uid is not None and uid != "":
                record["user_id"] = uid
        except Exception:
            pass

        # Store in-memory (per worker) + persist to DB (cross-worker).
        try:
            _append_sw_report(record)
        except Exception:
            pass
        try:
            _persist_sw_report_to_db(
                {
                    "ts": datetime.now(timezone.utc),
                    "client_timestamp": timestamp,
                    "event": event_type,
                    "status": status,
                    "error": (error_msg[:240] if error_msg else ""),
                    "raw_data_preview": (raw_data[:160] if raw_data else ""),
                    "user_id": uid,
                    "endpoint_hash": endpoint_hash or None,
                }
            )
        except Exception:
            pass

        # הדיווח יוצא מהכתובת שבה המנוי נרשם, עם ה-user agent של הדפדפן: משלים את השדות למנוי שנרשם לפני שהם נוספו,
        # ופותר כפילות מכתובת ישנה (ההערה שמעל ``_LEGACY_RETIRED_EVENT``). בלי hash אין מנוי לשייך; בלי session —
        # רק מנוי שנרשם לפני שהשדות נוספו, ורק מכתובת קודמת (המסלול השני ב-docstring של ``_record_reporting_device``).
        if endpoint_hash:
            try:
                _record_reporting_device(
                    get_db(),
                    uid if uid not in (None, "") else None,
                    endpoint_hash,
                    user_agent=_request_user_agent(),
                    origin_host=_request_origin_host(),
                )
            except PyMongoError:
                # ``logger`` של המודול ולא ``logging``: בסוף הפונקציה יש ``import logging`` מקומי, ולכן ``logging`` כאן
                # הוא משתנה מקומי שעוד לא הוגדר — ``UnboundLocalError`` שה-``except`` החיצוני היה בולע.
                logger.exception(
                    "push_api.sw_report: recording the reporting device failed",
                    extra={"endpoint_hash": endpoint_hash},
                )

        # Log with structlog if available, else standard logging
        try:
            from observability import emit_event
            emit_event(
                "sw_push_report",
                severity="info",
                event=event_type,
                status=status,
                error=error_msg,
                raw_data_preview=raw_data[:100] if raw_data else "",
                client_timestamp=timestamp,
            )
        except Exception:
            try:
                import structlog
                log = structlog.get_logger()
                log.info(
                    "sw_push_report",
                    event=event_type,
                    status=status,
                    error=error_msg,
                    raw_data_preview=raw_data[:100] if raw_data else "",
                    client_timestamp=timestamp,
                )
            except Exception:
                import logging
                logging.info(f"[SW-REPORT] event={event_type} status={status} error={error_msg}")
        
        return jsonify({"ok": True}), 200
    except Exception:
        return jsonify({"ok": True}), 200  # Always return OK to not break SW


@push_bp.route("/sw-reports", methods=["GET"])
@require_auth
def list_sw_reports():
    """Return last SW diagnostic reports for the current session (debug aid)."""
    try:
        user_id = _session_user_id()
        req_hash = str(request.args.get("endpoint_hash") or "").strip().lower()
        if req_hash and (len(req_hash) != 12 or any(c not in "0123456789abcdef" for c in req_hash)):
            req_hash = ""
        # Prefer DB (works across multiple Gunicorn workers/processes)
        try:
            db = get_db()
            coll = db.sw_push_reports
            variants = _user_id_variants(user_id)
            filt: dict[str, Any]
            if req_hash:
                filt = {"$or": [{"endpoint_hash": req_hash}, {"user_id": {"$in": variants}}]}
            else:
                filt = {"user_id": {"$in": variants}}
            docs = list(coll.find(filt).sort("ts", -1).limit(50))
            out: list[dict[str, Any]] = []
            for d in docs:
                if not isinstance(d, dict):
                    continue
                ts = d.get("ts")
                try:
                    ts_s = ts.isoformat() if isinstance(ts, datetime) else str(ts or "")
                except Exception:
                    ts_s = ""
                out.append(
                    {
                        "ts": ts_s,
                        "client_timestamp": str(d.get("client_timestamp") or ""),
                        "event": str(d.get("event") or ""),
                        "status": str(d.get("status") or ""),
                        "error": str(d.get("error") or ""),
                        "raw_data_preview": str(d.get("raw_data_preview") or ""),
                        "endpoint_hash": str(d.get("endpoint_hash") or ""),
                    }
                )
            return jsonify({"ok": True, "count": len(out), "reports": out}), 200
        except Exception:
            # Fallback to in-memory (single-worker environments)
            data = list(_SW_REPORTS)[-50:]
            variants = _user_id_variants(user_id)
            out_mem: list[dict[str, Any]] = []
            for r in data:
                if not isinstance(r, dict):
                    continue
                r_uid = r.get("user_id")
                r_hash = str(r.get("endpoint_hash") or "")
                # Match DB behavior:
                # - no req_hash: user_id only
                # - req_hash: endpoint_hash OR user_id
                try:
                    uid_match = r_uid in variants
                except Exception:
                    uid_match = False
                hash_match = bool(req_hash and r_hash == req_hash)
                if req_hash:
                    if not (hash_match or uid_match):
                        continue
                else:
                    if not uid_match:
                        continue
                out_mem.append(r)
            data = out_mem
            return jsonify({"ok": True, "count": len(data), "reports": data}), 200
    except Exception:
        return jsonify({"ok": False, "error": "Failed to load sw reports"}), 500
