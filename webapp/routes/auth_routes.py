"""
Auth Routes - Authentication endpoints for WebApp.

This module implements auth endpoints migrated to the new layered architecture:
Route -> Facade/Container -> Service/Domain -> Repository -> DB

Issue: #2871 (Step 3 - The Great Split)

Endpoints:
- GET /login - Login page
- GET/POST /auth/telegram - Telegram widget authentication
- GET /auth/token - Token-based authentication from bot
- GET /logout - Logout
"""

from __future__ import annotations

import hashlib
import hmac
import html
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, Mapping, Optional
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for

logger = logging.getLogger(__name__)

auth_bp = Blueprint("auth", __name__)


def _get_files_facade():
    """
    Lazy import of FilesFacade to avoid circular imports at module load time.
    """
    from src.infrastructure.composition.webapp_container import get_files_facade

    return get_files_facade()


def _get_bot_token() -> str:
    """Get BOT_TOKEN from environment."""
    return os.getenv("BOT_TOKEN", "")


def _get_bot_username_clean() -> str:
    """Get clean BOT_USERNAME (without @)."""
    return (os.getenv("BOT_USERNAME", "my_code_keeper_bot") or "").lstrip("@")


def _get_remember_cookie_name() -> str:
    """Get remember me cookie name."""
    return "remember_me"


#: השדות שטלגרם שולח מהווידג'ט וחותם עליהם (https://core.telegram.org/widgets/login-legacy, "Receiving authorization data").
TELEGRAM_FIELDS = frozenset({"id", "first_name", "last_name", "username", "photo_url", "auth_date", "hash"})


def _telegram_fields(params: Mapping[str, Any]) -> Dict[str, Any]:
    """מה שטלגרם חתם עליו מתוך ``params``. פרמטר שלנו באותה כתובת (``next``, ‏``txn``, ‏``return``) אינו חתום, ואם הוא נכנס
    לחישוב החתימה היא אף פעם לא תתאים."""
    return {key: value for key, value in params.items() if key in TELEGRAM_FIELDS}


def _internal_path(value: Optional[str]) -> Optional[str]:
    """``value`` כשהוא נתיב בתוך האתר, או ``None`` — לכל ערך אחר, כדי ש-``next`` לא יוביל גולש שהתחבר לאתר אחר.

    נתיב פנימי מתחיל בלוכסן אחד. ``//host`` הוא כתובת של שרת אחר; דפדפן קורא לוכסן הפוך כלוכסן רגיל, ומוחק טאב ושורה חדשה
    מתוך כתובת (https://url.spec.whatwg.org/#concept-basic-url-parser), ולכן ``/\\host`` ו-``/<טאב>/host`` הם גם ``//host``.
    """
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return None
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        return None
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    return value if not parts.scheme and not parts.netloc else None


def _verify_telegram_auth(auth_data: Dict[str, Any]) -> bool:
    """Verify data from Telegram Login Widget."""
    check_hash = auth_data.get("hash")
    if not check_hash:
        return False

    # Build data-check-string
    data_items = []
    for key, value in sorted(auth_data.items()):
        if key != "hash":
            data_items.append(f"{key}={value}")

    data_check_string = "\n".join(data_items)

    # Calculate hash
    bot_token = _get_bot_token()
    if not bot_token:
        # Refuse verification if server is misconfigured.
        # Otherwise we'd verify against a constant secret derived from an empty token.
        logger.error("BOT_TOKEN is not set; refusing Telegram auth verification")
        return False
    secret_key = hashlib.sha256(bot_token.encode()).digest()
    calculated_hash = hmac.new(
        secret_key, data_check_string.encode(), hashlib.sha256
    ).hexdigest()

    # Verify hash
    if calculated_hash != check_hash:
        return False

    # Verify time (up to 1 hour from signature)
    auth_date = int(auth_data.get("auth_date", 0))
    if (time.time() - auth_date) > 3600:
        return False

    return True


def _get_app_helpers():
    """Lazy import of helper functions from app.py to avoid duplication."""
    from webapp.app import is_admin, is_premium
    from types import SimpleNamespace

    return SimpleNamespace(
        is_admin=is_admin,
        is_premium=is_premium,
    )


def _get_db_for_auth():
    """
    Get database connection for auth operations.
    Uses FilesFacade's internal db access for consistency.
    """
    facade = _get_files_facade()
    return facade.get_mongo_db()


@auth_bp.route("/login")
def login():
    """עמוד ההתחברות. ``next`` — הנתיב שחוזרים אליו אחרי ההתחברות בווידג'ט של טלגרם (:func:`_internal_path`); הוא עובר לכתובת
    שטלגרם מפנה אליה, ו-:func:`telegram_auth` קורא אותו משם. ההתחברות דרך הבוט לא נושאת אותו, ומגיעה לדשבורד."""
    return render_template(
        "login.html",
        bot_username=_get_bot_username_clean(),
        next_path=_internal_path(request.args.get("next")),
    )


@auth_bp.route("/auth/telegram", methods=["GET", "POST"])
def telegram_auth():
    """Handle Telegram widget authentication.

    אחרי ההתחברות מפנה ל-``next`` שבכתובת, כשהוא נתיב פנימי (:func:`_internal_path`), ובלעדיו לדשבורד.
    """
    if request.method == "GET":
        payload: Any = request.args
    else:
        payload = request.get_json(silent=True) or {}

    if not isinstance(payload, Mapping):
        return jsonify({"error": "Invalid payload"}), 400
    auth_data = _telegram_fields(payload)

    if not _verify_telegram_auth(auth_data):
        return jsonify({"error": "Invalid authentication"}), 401

    # Save user data to session
    try:
        user_id = int(auth_data.get("id"))  # type: ignore[arg-type]
    except Exception:
        return jsonify({"error": "Invalid authentication"}), 401

    try:
        db = _get_db_for_auth()
    except Exception:
        db = None

    now_utc = datetime.now(timezone.utc)
    if db is not None:
        try:
            users_coll = db.users if hasattr(db, "users") else db["users"]
            users_coll.update_one(
                {"user_id": user_id},
                {
                    "$set": {
                        "user_id": user_id,
                        "first_name": auth_data.get("first_name", ""),
                        "last_name": auth_data.get("last_name", ""),
                        "username": auth_data.get("username", ""),
                        "photo_url": auth_data.get("photo_url", ""),
                        "updated_at": now_utc,
                    },
                    "$setOnInsert": {
                        "created_at": now_utc,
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

    helpers = _get_app_helpers()
    session["user_id"] = user_id
    session["user_data"] = {
        "id": user_id,
        "first_name": auth_data.get("first_name", ""),
        "last_name": auth_data.get("last_name", ""),
        "username": auth_data.get("username", ""),
        "photo_url": auth_data.get("photo_url", ""),
        "is_admin": helpers.is_admin(user_id),
        "is_premium": helpers.is_premium(user_id),
    }

    # Make session permanent (30 days)
    session.permanent = True

    return redirect(_internal_path(request.args.get("next")) or url_for("dashboard.dashboard"))


@auth_bp.route("/auth/token")
def token_auth():
    """Handle token-based authentication from bot."""
    token = request.args.get("token")
    user_id = request.args.get("user_id")
    bot_username = _get_bot_username_clean()

    if not token or not user_id:
        return render_template("404.html"), 404

    try:
        db = _get_db_for_auth()
        if db is None:
            return render_template(
                "login.html",
                bot_username=bot_username,
                error="שגיאה בהתחברות. אנא נסה שנית.",
            )

        # Find token in database
        tokens_coll = db.webapp_tokens if hasattr(db, "webapp_tokens") else db["webapp_tokens"]
        token_doc = tokens_coll.find_one({"token": token, "user_id": int(user_id)})

        if not token_doc:
            return render_template(
                "login.html",
                bot_username=bot_username,
                error="קישור ההתחברות לא תקף או פג תוקפו",
            )

        # Check expiration
        if token_doc["expires_at"] < datetime.now(timezone.utc):
            # Delete expired token
            tokens_coll.delete_one({"_id": token_doc["_id"]})
            return render_template(
                "login.html",
                bot_username=bot_username,
                error="קישור ההתחברות פג תוקף. אנא בקש קישור חדש מהבוט.",
            )

        # Delete token after use (one-time use)
        tokens_coll.delete_one({"_id": token_doc["_id"]})

        # Fetch user details
        now_utc = datetime.now(timezone.utc)
        users_coll = db.users if hasattr(db, "users") else db["users"]
        user = users_coll.find_one({"user_id": int(user_id)}) or {}

        try:
            users_coll.update_one(
                {"user_id": int(user_id)},
                {
                    "$set": {
                        "user_id": int(user_id),
                        "first_name": user.get("first_name") or token_doc.get("first_name", ""),
                        "last_name": user.get("last_name") or token_doc.get("last_name", ""),
                        "username": token_doc.get("username", user.get("username", "")),
                        "photo_url": user.get("photo_url", ""),
                        "updated_at": now_utc,
                    },
                    "$setOnInsert": {
                        "created_at": now_utc,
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

        # Save user data to session
        helpers = _get_app_helpers()
        user_id_int = int(user_id)
        session["user_id"] = user_id_int
        session["user_data"] = {
            "id": user_id_int,
            "first_name": user.get("first_name", token_doc.get("first_name", "")),
            "last_name": user.get("last_name", token_doc.get("last_name", "")),
            "username": token_doc.get("username", user.get("username", "")),
            "photo_url": user.get("photo_url", ""),
            "is_admin": helpers.is_admin(user_id_int),
            "is_premium": helpers.is_premium(user_id_int),
        }

        # Make session permanent (30 days)
        session.permanent = True

        return redirect("/dashboard")

    except Exception:
        logger.exception("Error in token auth")
        return render_template(
            "login.html",
            bot_username=bot_username,
            error="שגיאה בהתחברות. אנא נסה שנית.",
        )


@auth_bp.route("/logout")
def logout():
    """Logout."""
    cookie_name = _get_remember_cookie_name()
    try:
        token = request.cookies.get(cookie_name)
        if token:
            try:
                db = _get_db_for_auth()
                if db is not None:
                    tokens_coll = db.remember_tokens if hasattr(db, "remember_tokens") else db["remember_tokens"]
                    tokens_coll.delete_one({"token": token})
            except Exception:
                pass
    except Exception:
        pass

    resp = redirect(url_for("index"))
    try:
        resp.delete_cookie(cookie_name)
    except Exception:
        pass
    session.clear()
    return resp


def _oauth_login_html(txn: str, return_url: str) -> str:
    """Minimal page hosting the Telegram Login Widget for the MCP OAuth flow.

    The widget's ``data-auth-url`` points back here (preserving txn/return), so
    Telegram redirects the browser back with the signed auth params.
    """
    from urllib.parse import quote

    # HTML-escape everything interpolated into the markup. quote() only makes the
    # query safe for a URL; it does not neutralize an attribute breakout, so the
    # final string still has to be html.escape'd before landing in an attribute.
    bot = html.escape(_get_bot_username_clean())
    auth_url = html.escape(f"{request.base_url}?txn={quote(txn)}&return={quote(return_url)}")
    return f"""<!doctype html>
<html lang="he" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CodeKeeper — התחברות לחיבור Claude</title>
<style>
  body {{ font-family: system-ui, sans-serif; background:#0f1115; color:#e6e6e6;
         display:flex; min-height:100vh; align-items:center; justify-content:center; margin:0; }}
  .card {{ background:#1a1d24; border:1px solid #2a2f3a; border-radius:14px; padding:28px;
          max-width:420px; width:90%; text-align:center; }}
  h1 {{ font-size:20px; }} p {{ color:#a9b1bd; line-height:1.6; }}
</style></head><body>
  <div class="card">
    <h1>🔌 חיבור ל‑Claude</h1>
    <p>התחבר עם טלגרם כדי לאשר גישת קריאה לקבצים שלך ב‑CodeKeeper.</p>
    <script async src="https://telegram.org/js/telegram-widget.js?22"
      data-telegram-login="{bot}" data-size="large"
      data-auth-url="{auth_url}" data-request-access="write"></script>
  </div>
</body></html>"""


def _oauth_consent_post_html(action_url: str, fields: Dict[str, str]) -> str:
    """Auto-submitting POST form that hands the signed identity assertion to the
    MCP consent endpoint in the request *body* (not the URL).

    Keeps txn/user_id/exp/sig out of access logs, browser history, and Referer
    headers. ``action_url`` is already validated against MCP_SERVER_URL by the
    open-redirect guard. A no-JS submit button is the fallback.
    """
    esc = html.escape
    inputs = "".join(
        f'<input type="hidden" name="{esc(k)}" value="{esc(v)}">' for k, v in fields.items()
    )
    return f"""<!doctype html>
<html lang="he" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CodeKeeper — ממשיך…</title></head><body>
  <form id="handoff" method="post" action="{esc(action_url)}">
    {inputs}
    <noscript><button type="submit">המשך לאישור החיבור</button></noscript>
  </form>
  <script>document.getElementById("handoff").submit();</script>
</body></html>"""


@auth_bp.route("/oauth/identify", methods=["GET"])
def oauth_identify():
    """Identity bridge for the MCP OAuth flow.

    Authenticates the user (Telegram widget or existing session) and redirects
    back to the MCP ``return`` URL with an HMAC-signed ``user_id`` assertion.
    """
    from urllib.parse import urlparse

    from mcp_server.oauth_identity import assert_strong_secret, sign_identity

    txn = request.args.get("txn", "")
    return_url = request.args.get("return", "")
    if not txn or not return_url:
        return jsonify({"error": "missing_txn_or_return"}), 400

    # Open-redirect guard: the return URL must share scheme+host with our
    # configured MCP service. Compare parsed components rather than a startswith
    # on the raw string — the latter can be fooled by lookalike hosts
    # ("https://mcp.example.com.evil.com/…") or userinfo tricks.
    mcp = urlparse((os.getenv("MCP_SERVER_URL", "") or "").strip())
    ret = urlparse(return_url)
    if not mcp.scheme or not mcp.netloc or ret.scheme != mcp.scheme or ret.netloc != mcp.netloc:
        return jsonify({"error": "invalid_return_url"}), 400

    user_id = None
    tg_data: Any = _telegram_fields(request.args)
    if tg_data.get("hash"):  # Telegram widget redirected back with auth params
        if not _verify_telegram_auth(tg_data):
            return jsonify({"error": "invalid_telegram_auth"}), 401
        try:
            user_id = int(tg_data.get("id"))
        except Exception:
            return jsonify({"error": "invalid_telegram_id"}), 401
        session["user_id"] = user_id  # convenience for subsequent visits
    if user_id is None and session.get("user_id"):
        try:
            user_id = int(session["user_id"])
        except Exception:
            user_id = None
    if user_id is None:
        return _oauth_login_html(txn, return_url)  # Flask serves str as text/html

    # The signing key must be strong and identical to the MCP service's. Refuse to
    # sign with a missing/default key (which would be forgeable) — fail cleanly.
    secret = os.getenv("SECRET_KEY", "")
    try:
        assert_strong_secret(secret)
    except RuntimeError:
        logger.error("SECRET_KEY missing/default; cannot sign OAuth identity assertion")
        return jsonify({"error": "server_misconfigured"}), 500
    exp, sig = sign_identity(secret, user_id, txn)
    # Hand the signed assertion to the MCP consent endpoint via an auto-submitting
    # POST form — never in the URL query string (which leaks to access logs,
    # browser history, and the Referer header on the next redirect to the client).
    return _oauth_consent_post_html(
        return_url,
        {"txn": txn, "user_id": str(user_id), "exp": str(exp), "sig": sig},
    )
