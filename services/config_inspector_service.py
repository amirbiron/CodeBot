"""
Config Inspector Service
========================
שירות לסקירת קונפיגורציית האפליקציה.
מספק תמונת מצב של כל משתני הסביבה הפעילים
תוך הסתרת ערכים רגישים.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from runtime_settings import resolve_redis_timeouts, safe_mode_enabled

# כתובת URL עם credentials מוטמעים: scheme://user:pass@host — סוד גם אם שם המשתנה אינו רגיש
_CREDENTIAL_URL_RE = re.compile(r"://[^/\s:@]+:[^/\s:@]+@")


class ConfigStatus(str, Enum):
    """סטטוס של משתנה קונפיגורציה."""

    DEFAULT = "Default"  # משתמש בערך ברירת המחדל
    MODIFIED = "Modified"  # ערך שונה מברירת מחדל שקיימת בקוד
    SET = "Set"  # הוגדר בסביבה (למשל ברנדר) כשאין ברירת מחדל בקוד — לא "שונה"
    MISSING = "Missing"  # משתנה לא מוגדר וגם אין דיפולט


class ConfigSource(str, Enum):
    """מקור הערך של הקונפיגורציה."""

    ENVIRONMENT = "Environment"  # נלקח ממשתנה סביבה
    DEFAULT = "Default"  # נלקח מברירת המחדל


def _redis_timeout_default(index: int) -> str:
    """ברירת המחדל שתקפה **עכשיו** לאחד משני ה-Timeouts של Redis.

    ``index`` הוא 0 ל-connect ו-1 ל-socket. המספר אינו קבוע: ב-``SAFE_MODE``
    שניהם יורדים ל-1. מחרוזת קבועה בטבלה הייתה מציגה למנהל ערך שהתהליך אינו
    משתמש בו, ולכן הערך נגזר מאותה פונקציה שמכריעה אותו בקוד.
    """
    value = resolve_redis_timeouts(None, None, safe_mode_enabled())[index]
    return str(int(value)) if float(value).is_integer() else str(value)


@dataclass
class ConfigDefinition:
    """הגדרת משתנה קונפיגורציה יחיד."""

    key: str
    default: Any = None
    description: str = ""
    category: str = "general"
    sensitive: bool = False  # האם להסתיר את הערך
    required: bool = False  # האם המשתנה הכרחי
    # לאילו שירותי Render המשתנה שייך (משתנה יכול להיות מוגדר בכמה שירותים במקביל).
    # "webapp" ⇒ מוצג בעמוד הראשי עם Status/Active Value (ה-inspector רץ בתהליך ה-webapp).
    # כל שירות אחר ("bot"/"mcp"/"webserver"/"scripts") ⇒ השורה מופיעה גם בעמוד
    # "שירותים אחרים" עם ציון השירותים — בלי Status/Active Value, כי הערכים שם חיים
    # בתהליכים נפרדים. הערה: ה-webserver הוא שירות Render נפרד (לא חלק מתהליך הבוט).
    services: tuple[str, ...] = ("webapp",)

    def effective_default(self) -> Any:
        """ברירת המחדל, אחרי הרצה אם היא תלוית-ריצה.

        רוב המשתנים מחזיקים ערך קבוע. למעטים ברירת המחדל נגזרת ממצב הריצה,
        ואז ``default`` הוא פונקציה חסרת ארגומנטים שמחושבת ברגע שבונים את
        השורה — ולא בזמן import, כדי לא לקבע מצב סביבה בזמן טעינת המודול.
        """
        value = self.default
        return value() if callable(value) else value


@dataclass
class ConfigEntry:
    """ערך קונפיגורציה בודד עם מטא-דאטה."""

    key: str
    active_value: str
    default_value: str
    source: ConfigSource
    status: ConfigStatus
    description: str = ""
    category: str = "general"
    is_sensitive: bool = False


@dataclass
class ConfigOverview:
    """סקירת קונפיגורציה מלאה."""

    entries: List[ConfigEntry] = field(default_factory=list)
    generated_at: str = ""
    total_count: int = 0
    modified_count: int = 0
    set_count: int = 0
    missing_count: int = 0
    default_count: int = 0
    categories: List[str] = field(default_factory=list)


class ConfigService:
    """
    שירות לניהול וסקירת קונפיגורציית האפליקציה.

    שימוש:
        service = ConfigService()
        overview = service.get_config_overview()
    """

    # מילים רגישות בשמות משתנים - ערכים אלו יוסתרו
    # הערה: "URL" הוסר בכוונה — כתובת ציבורית (MCP_SERVER_URL, WEBAPP_URL, PROMETHEUS_URL...)
    # אינה סוד ומיסוכה מטעה. URL שמכיל credentials (כמו MONGODB_URL) מסומן sensitive=True
    # מפורשות בהגדרתו. "URI" נשאר כי URI-חיבור בדרך כלל מגלם סיסמה.
    SENSITIVE_PATTERNS: tuple[str, ...] = (
        "TOKEN",
        "KEY",
        "PASSWORD",
        "SECRET",
        "URI",
        "CREDENTIALS",
        "API_KEY",
        "AUTH",
        "PRIVATE",
        "CERT",
        "DSN",
        "CONNECTION_STRING",
    )

    # ערך ההסתרה לערכים רגישים
    MASKED_VALUE: str = "********"

    # הגדרות כל משתני הקונפיגורציה באפליקציה
    # NOTE: מסונן לפי docs/environment-variables.rst (עמודת "רכיב" כוללת WebApp)
    CONFIG_DEFINITIONS: Dict[str, ConfigDefinition] = {
        "MONGODB_URL": ConfigDefinition(
            key="MONGODB_URL",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="כתובת חיבור ל-MongoDB (חובה)",
            category="database",
            sensitive=True,
            required=True,
        ),
        "DATABASE_NAME": ConfigDefinition(
            key="DATABASE_NAME",
            services=("webapp", "bot", "mcp", "webserver"),
            default="code_keeper_bot",
            description="שם מסד הנתונים ב-MongoDB",
            category="database",
        ),
        "MONGODB_MAX_POOL_SIZE": ConfigDefinition(
            key="MONGODB_MAX_POOL_SIZE",
            services=("webapp", "bot", "mcp", "webserver"),
            default="50",
            description="מספר חיבורים מקסימלי לפול MongoDB",
            category="database",
        ),
        "MONGODB_MIN_POOL_SIZE": ConfigDefinition(
            key="MONGODB_MIN_POOL_SIZE",
            services=("webapp", "bot", "mcp", "webserver"),
            default="5",
            description="מספר חיבורים מינימלי לפול MongoDB",
            category="database",
        ),
        "MONGODB_MAX_IDLE_TIME_MS": ConfigDefinition(
            key="MONGODB_MAX_IDLE_TIME_MS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="30000",
            description="זמן סרק מקסימלי לחיבור MongoDB (מילישניות)",
            category="database",
        ),
        "MONGODB_WAIT_QUEUE_TIMEOUT_MS": ConfigDefinition(
            key="MONGODB_WAIT_QUEUE_TIMEOUT_MS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="8000",
            description="זמן המתנה בתור לחיבור MongoDB (מילישניות)",
            category="database",
        ),
        "MONGODB_SERVER_SELECTION_TIMEOUT_MS": ConfigDefinition(
            key="MONGODB_SERVER_SELECTION_TIMEOUT_MS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="5000",
            description="זמן בחירת שרת MongoDB (מילישניות)",
            category="database",
        ),
        "MONGODB_SOCKET_TIMEOUT_MS": ConfigDefinition(
            key="MONGODB_SOCKET_TIMEOUT_MS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="45000",
            description="טיימאאוט סוקט MongoDB (מילישניות)",
            category="database",
        ),
        "MONGODB_CONNECT_TIMEOUT_MS": ConfigDefinition(
            key="MONGODB_CONNECT_TIMEOUT_MS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="5000",
            description="טיימאאוט התחברות ל-MongoDB (מילישניות)",
            category="database",
        ),
        "MONGODB_CONNECT_RETRY_COOLDOWN_SECONDS": ConfigDefinition(
            key="MONGODB_CONNECT_RETRY_COOLDOWN_SECONDS",
            services=("webapp", "bot", "scripts"),
            default="30",
            description="צינון לפני ניסיון התחברות חוזר ל-MongoDB אחרי כשל (שניות); 0 מכבה",
            category="database",
        ),
        "MONGODB_RETRY_WRITES": ConfigDefinition(
            key="MONGODB_RETRY_WRITES",
            services=("webapp", "bot", "mcp", "webserver"),
            default="true",
            description="הפעלת ניסיונות כתיבה חוזרים ב-MongoDB",
            category="database",
        ),
        "MONGODB_RETRY_READS": ConfigDefinition(
            key="MONGODB_RETRY_READS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="true",
            description="הפעלת ניסיונות קריאה חוזרים ב-MongoDB",
            category="database",
        ),
        "MONGODB_APPNAME": ConfigDefinition(
            key="MONGODB_APPNAME",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="שם האפליקציה למטא-דאטה MongoDB",
            category="database",
        ),
        "MONGODB_COMPRESSORS": ConfigDefinition(
            key="MONGODB_COMPRESSORS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="דחיסנים נתמכים (zstd,snappy,zlib)",
            category="database",
        ),
        "DB_HEALTH_TOKEN": ConfigDefinition(
            key="DB_HEALTH_TOKEN",
            services=("webapp", "bot", "webserver"),
            default="",
            description="טוקן Bearer לנתיבים הפנימיים בשרת ה-aiohttp: /api/db/*, /api/jobs/*, /api/debug/*, ו-/alerts ו-/incidents",
            category="database",
            sensitive=True,
        ),
        "DB_RECONNECT_WAIT_BEFORE_POLL": ConfigDefinition(
            key="DB_RECONNECT_WAIT_BEFORE_POLL",
            services=("bot",),
            default="120",
            description="זמן המתנה ראשוני (שניות) להתחברות מחדש ל-DB בעלייה לפני מעבר ל-poll פסיבי",
            category="database",
        ),
        "DB_RECONNECT_POLL_INTERVAL": ConfigDefinition(
            key="DB_RECONNECT_POLL_INTERVAL",
            services=("bot",),
            default="30",
            description="מרווח (שניות) בין בדיקות חיבור ב-poll פסיבי לאחר שחלון ההמתנה הראשוני פג",
            category="database",
        ),
        "DB_HEALTH_SLOW_THRESHOLD_MS": ConfigDefinition(
            key="DB_HEALTH_SLOW_THRESHOLD_MS",
            services=("webapp", "bot", "webserver"),
            default="1000",
            description="סף לזיהוי שאילתות איטיות (מילישניות)",
            category="database",
        ),
        "DB_HEALTH_COLLECTIONS_COOLDOWN_SEC": ConfigDefinition(
            key="DB_HEALTH_COLLECTIONS_COOLDOWN_SEC",
            services=("webapp", "bot"),
            default="30",
            description="זמן קירור בין בדיקות בריאות (שניות)",
            category="database",
        ),
        "BOT_TOKEN": ConfigDefinition(
            key="BOT_TOKEN",
            services=("webapp", "bot"),
            default="",
            description="טוקן הבוט מ-BotFather. נדרש גם בשירות ה-webapp (אימות Telegram Login ב-auth_routes).",
            category="telegram",
            sensitive=True,
            required=True,
        ),
        "BOT_USERNAME": ConfigDefinition(
            key="BOT_USERNAME",
            services=("webapp", "bot"),
            default="my_code_keeper_bot",
            description="שם המשתמש של הבוט בטלגרם",
            category="telegram",
        ),
        # --- Telegram Polling / Network timeouts (stability against getUpdates conflicts) ---
        "TELEGRAM_CONNECT_TIMEOUT_SECS": ConfigDefinition(
            key="TELEGRAM_CONNECT_TIMEOUT_SECS",
            services=("bot",),
            default="10.0",
            description="טיימאאוט התחברות ל-Telegram Bot API (שניות).",
            category="telegram",
        ),
        "TELEGRAM_POOL_TIMEOUT_SECS": ConfigDefinition(
            key="TELEGRAM_POOL_TIMEOUT_SECS",
            services=("bot",),
            default="10.0",
            description="טיימאאוט המתנה ל-connection מה-pool (שניות) בעת קריאה ל-Telegram Bot API.",
            category="telegram",
        ),
        "TELEGRAM_READ_TIMEOUT_SECS": ConfigDefinition(
            key="TELEGRAM_READ_TIMEOUT_SECS",
            services=("bot",),
            default="30.0",
            description="טיימאאוט קריאה ל-Telegram Bot API (שניות). מומלץ להיות גבוה מ-TELEGRAM_LONG_POLL_TIMEOUT_SECS.",
            category="telegram",
        ),
        "TELEGRAM_WRITE_TIMEOUT_SECS": ConfigDefinition(
            key="TELEGRAM_WRITE_TIMEOUT_SECS",
            services=("bot",),
            default="30.0",
            description="טיימאאוט כתיבה ל-Telegram Bot API (שניות).",
            category="telegram",
        ),
        "TELEGRAM_LONG_POLL_TIMEOUT_SECS": ConfigDefinition(
            key="TELEGRAM_LONG_POLL_TIMEOUT_SECS",
            services=("bot",),
            default="20",
            description="timeout של long-polling עבור getUpdates (שניות).",
            category="telegram",
        ),
        "TELEGRAM_POLL_INTERVAL_SECS": ConfigDefinition(
            key="TELEGRAM_POLL_INTERVAL_SECS",
            services=("bot",),
            default="0.0",
            description="poll_interval בין סבבי polling (שניות). 0 = ברירת מחדל של PTB.",
            category="telegram",
        ),
        "TELEGRAM_CONFLICT_BACKOFF_SECS": ConfigDefinition(
            key="TELEGRAM_CONFLICT_BACKOFF_SECS",
            services=("bot",),
            default="30",
            description="זמן המתנה (שניות) לפני retry כאשר מתקבלת שגיאת 409 Conflict ב-getUpdates.",
            category="telegram",
        ),
        "TELEGRAM_CONFLICT_MAX_RETRIES": ConfigDefinition(
            key="TELEGRAM_CONFLICT_MAX_RETRIES",
            services=("bot",),
            default="5",
            description="כמה פעמים לנסות שוב (retry) אחרי 409 Conflict ב-getUpdates לפני יציאה מהתהליך כדי לשחרר lock ולאפשר recovery. 0/שלילי = ללא הגבלה (לא מומלץ).",
            category="telegram",
        ),
        "TELEGRAM_CONFLICT_MAX_SECONDS": ConfigDefinition(
            key="TELEGRAM_CONFLICT_MAX_SECONDS",
            services=("bot",),
            default="300",
            description="חלון זמן מקסימלי (שניות) לרצף conflicts לפני יציאה מהתהליך כדי לשחרר lock ולאפשר recovery. 0/שלילי = ללא הגבלה (לא מומלץ).",
            category="telegram",
        ),
        # ברירת המחדל היא DEFAULT_STALL_ALERT_SECS ב-services/telegram_polling_health.py; טסט משווה בין השניים.
        "TELEGRAM_POLLING_STALL_ALERT_SECS": ConfigDefinition(
            key="TELEGRAM_POLLING_STALL_ALERT_SECS",
            services=("bot",),
            default="120",
            description="כמה שניות בלי getUpdates מוצלח לפני שיוצאת ההתראה telegram_polling_stalled. כשל רשת קצר יותר נרשם בלוג ב-warning בלבד, ואינו נפתח ב-Sentry. חייב להיות גבוה בהרבה מ-TELEGRAM_LONG_POLL_TIMEOUT_SECS, אחרת polling שקט יתריע. מספר שלם, 1 ומעלה",
            category="telegram",
        ),
        # --- Distributed Lock (Mongo Lease + Heartbeat) ---
        "SERVICE_ID": ConfigDefinition(
            key="SERVICE_ID",
            services=("bot",),
            default="",
            description="מזהה ייחודי לשירות/סביבה עבור נעילה מבוזרת (key של מסמך הלוק). אם ריק, נופל ל-LOCK_ID המובנה.",
            category="locking",
        ),
        "RENDER_INSTANCE_ID": ConfigDefinition(
            key="RENDER_INSTANCE_ID",
            services=("bot",),
            default="",
            description="מזהה אינסטנס ב-Render (נשמר במסמך הלוק לצורכי תחקור). ה-owner בפועל הוא מזהה תהליך ייחודי (RENDER_INSTANCE_ID:pid). אם ריק, owner נופל ל-hostname:pid.",
            category="locking",
        ),
        "RENDER_SERVICE_NAME": ConfigDefinition(
            key="RENDER_SERVICE_NAME",
            services=("bot",),
            default="",
            description="שם השירות (label) לצורכי תחקור בלוק (host). אם ריק, נופל ל-HOSTNAME/hostname.",
            category="locking",
        ),
        "LOCK_LEASE_SECONDS": ConfigDefinition(
            key="LOCK_LEASE_SECONDS",
            services=("bot",),
            default="10",
            description="משך ה-lease של הלוק (שניות).",
            category="locking",
        ),
        "LOCK_HEARTBEAT_INTERVAL": ConfigDefinition(
            key="LOCK_HEARTBEAT_INTERVAL",
            services=("bot",),
            default="3",
            description="תדירות heartbeat (שניות) לרענון ה-lease. ברירת מחדל: 3 (מינימום 3).",
            category="locking",
        ),
        "LOCK_WAIT_FOR_ACQUIRE": ConfigDefinition(
            key="LOCK_WAIT_FOR_ACQUIRE",
            services=("bot",),
            default="false",
            description="אם true: המתנה אקטיבית ללוק עם retries קצרים. אם false: המתנה פסיבית עם jitter (ברירת מחדל).",
            category="locking",
        ),
        "LOCK_ACQUIRE_MAX_WAIT": ConfigDefinition(
            key="LOCK_ACQUIRE_MAX_WAIT",
            services=("bot",),
            default="0",
            description="מגבלת זמן (שניות) במצב המתנה אקטיבית. 0 = ללא מגבלה. (אליאס תאימות: LOCK_MAX_WAIT_SECONDS).",
            category="locking",
        ),
        "LOCK_WAIT_MIN_SECONDS": ConfigDefinition(
            key="LOCK_WAIT_MIN_SECONDS",
            services=("bot",),
            default="15",
            description="מינימום זמן המתנה פסיבית עם jitter (שניות).",
            category="locking",
        ),
        "LOCK_WAIT_MAX_SECONDS": ConfigDefinition(
            key="LOCK_WAIT_MAX_SECONDS",
            services=("bot",),
            default="45",
            description="מקסימום זמן המתנה פסיבית עם jitter (שניות).",
            category="locking",
        ),
        "LOCK_RETRY_INTERVAL_SECONDS": ConfigDefinition(
            key="LOCK_RETRY_INTERVAL_SECONDS",
            services=("bot",),
            default="1",
            description="זמן המתנה בין ניסיונות במצב המתנה אקטיבית. (Legacy/תאימות לאחור: שימש גם קודם).",
            category="locking",
        ),
        "LOCK_FAIL_OPEN": ConfigDefinition(
            key="LOCK_FAIL_OPEN",
            services=("bot",),
            default="false",
            description="אם true: במקרה חריגות ברכישת לוק, מאפשר עלייה 'ללא לוק' (לא מומלץ). ברירת מחדל false (fail-closed).",
            category="locking",
        ),
        "LOCK_WAIT_HEALTH_SERVER_ENABLED": ConfigDefinition(
            key="LOCK_WAIT_HEALTH_SERVER_ENABLED",
            services=("bot",),
            default="true",
            description="אם true: בעת המתנה ללוק ותוך קיום PORT, מפעיל שרת HTTP מינימלי ל-/health כדי לעבור health checks.",
            category="locking",
        ),
        "LOCK_PORT_GUARD_ENABLED": ConfigDefinition(
            key="LOCK_PORT_GUARD_ENABLED",
            services=("bot",),
            default="false",
            description="אם true: תופס פורט לוקאלי כדי למנוע שני תהליכים באותו worker. אם הפורט תפוס → יציאה.",
            category="locking",
        ),
        "LOCK_PORT_GUARD_PORT": ConfigDefinition(
            key="LOCK_PORT_GUARD_PORT",
            services=("bot",),
            default="9999",
            description="פורט לוקאלי לשמירה על בלעדיות תהליך (נדרש רק אם LOCK_PORT_GUARD_ENABLED=true).",
            category="locking",
        ),
        "LOCK_COLLECTION": ConfigDefinition(
            key="LOCK_COLLECTION",
            services=("bot",),
            default="locks",
            description="שם קולקציית הלוקים ב-MongoDB (ברירת מחדל legacy: locks).",
            category="locking",
        ),
        "ADMIN_USER_IDS": ConfigDefinition(
            key="ADMIN_USER_IDS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="רשימת מזהי אדמינים (מופרדים בפסיקים)",
            category="telegram",
            sensitive=True,
        ),
        "BLOCKED_USER_IDS": ConfigDefinition(
            key="BLOCKED_USER_IDS",
            services=("bot",),
            default="",
            description=(
                "רשימת מזהי משתמשים חסומים (מופרדים בפסיקים). "
                "רשת ביטחון שלא ניתן לשחרר ממנה דרך /unban"
            ),
            category="telegram",
            sensitive=True,
        ),
        "PREMIUM_USER_IDS": ConfigDefinition(
            key="PREMIUM_USER_IDS",
            services=("webapp", "bot"),
            default="",
            description="רשימת מזהי משתמשי פרימיום",
            category="telegram",
        ),
        "ALERT_TELEGRAM_BOT_TOKEN": ConfigDefinition(
            key="ALERT_TELEGRAM_BOT_TOKEN",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="טוקן בוט התראות טלגרם",
            category="alerts",
            sensitive=True,
        ),
        "ALERT_TELEGRAM_CHAT_ID": ConfigDefinition(
            key="ALERT_TELEGRAM_CHAT_ID",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="מזהה צ'אט להתראות טלגרם",
            category="alerts",
            sensitive=True,
        ),
        "ALERT_TELEGRAM_MIN_SEVERITY": ConfigDefinition(
            key="ALERT_TELEGRAM_MIN_SEVERITY",
            services=("webapp", "bot", "mcp", "webserver"),
            default="info",
            description="רמת חומרה מינימלית להתראות טלגרם",
            category="alerts",
        ),
        "ALERT_TELEGRAM_SUPPRESS_ALERTS": ConfigDefinition(
            key="ALERT_TELEGRAM_SUPPRESS_ALERTS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="AppLatencyEWMARegression",
            description=(
                "שמות alerts (מופרדים בפסיקים) שלא יישלחו לטלגרם. "
                "השאר ריק כדי לאפשר את כולם."
            ),
            category="alerts",
        ),
        "ALERT_STARTUP_GRACE_PERIOD_SECONDS": ConfigDefinition(
            key="ALERT_STARTUP_GRACE_PERIOD_SECONDS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="1200",
            description="חלון חסד (שניות) לאחר אתחול שבו מושתקים רק alerts רועשים מתוך allowlist (Mongo/Latency/EWMA)",
            category="alerts",
        ),
        "ALERTS_TEXT_INCLUDE_DASHBOARD_LINK_TELEGRAM": ConfigDefinition(
            key="ALERTS_TEXT_INCLUDE_DASHBOARD_LINK_TELEGRAM",
            services=("webapp", "bot"),
            default="false",
            description="אם true מוסיף שורת 📊 Dashboard לגוף ההודעה בטלגרם (ברירת מחדל כבוי כי יש כפתור Inline)",
            category="alerts",
        ),
        "ALERTS_TEXT_INCLUDE_DASHBOARD_LINK_SLACK": ConfigDefinition(
            key="ALERTS_TEXT_INCLUDE_DASHBOARD_LINK_SLACK",
            services=("webapp", "bot"),
            default="true",
            description="אם true מוסיף שורת 📊 Dashboard לגוף ההודעה ב-Slack (ברירת מחדל פעיל)",
            category="alerts",
        ),
        # --- שמירת התראות במונגו: monitoring/alerts_storage.py, silences.py, drills_storage.py.
        # נקראים גם בבוט וב-webserver דרך internal_alerts.record_alert בזמן ריצה, ולא רק בוובאפ. ---
        "ALERTS_DB_ENABLED": ConfigDefinition(
            key="ALERTS_DB_ENABLED",
            services=("webapp", "bot", "webserver"),
            default="",
            description="1/true מפעיל שמירה וקריאה במונגו של לוג ההתראות, הסיילנסים, הדרילים וסיפורי האירוע (ריק = כבוי)",
            category="alerts",
        ),
        "ALERTS_COLLECTION": ConfigDefinition(
            key="ALERTS_COLLECTION",
            services=("webapp", "bot", "webserver"),
            default="alerts_log",
            description="שם האוסף שבו נשמרות ההתראות המנורמלות",
            category="alerts",
        ),
        "ALERTS_TTL_DAYS": ConfigDefinition(
            key="ALERTS_TTL_DAYS",
            services=("webapp", "bot", "webserver"),
            default="30",
            description="כמה ימים נשמרת התראה לפני מחיקה אוטומטית (אינדקס TTL על אוסף ההתראות)",
            category="alerts",
        ),
        "ALERTS_SILENCES_COLLECTION": ConfigDefinition(
            key="ALERTS_SILENCES_COLLECTION",
            services=("webapp", "bot", "webserver"),
            default="alerts_silences",
            description="שם האוסף של השתקות ההתראות (תבנית + TTL)",
            category="alerts",
        ),
        "ALERT_TYPES_CATALOG_COLLECTION": ConfigDefinition(
            key="ALERT_TYPES_CATALOG_COLLECTION",
            services=("webapp", "bot", "webserver"),
            default="alert_types_catalog",
            description="שם האוסף שמרכז כל alert_type שנצפה אי פעם; ממנו נבנה דוח הכיסוי של Runbooks ו-Quick Fix",
            category="alerts",
        ),
        # --- ספי ההתראות של metrics.py ---
        "ALERT_AVG_RESPONSE_TIME": ConfigDefinition(
            key="ALERT_AVG_RESPONSE_TIME",
            services=("webapp", "bot", "webserver"),
            default="3.0",
            description="רף זמן התגובה הממוצע (שניות) שמעליו נורית התראת latency; 0 מנטרל",
            category="alerts",
        ),
        "ALERT_AVG_RESPONSE_TIME_DEPLOY": ConfigDefinition(
            key="ALERT_AVG_RESPONSE_TIME_DEPLOY",
            services=("webapp", "bot", "webserver"),
            default="10.0",
            description="רף חלופי לאותה התראה בחלון החסד שאחרי דיפלוי",
            category="alerts",
        ),
        "ALERT_ERRORS_PER_MINUTE": ConfigDefinition(
            key="ALERT_ERRORS_PER_MINUTE",
            services=("webapp", "bot", "webserver"),
            default="20",
            description="סף שגיאות לדקה שמעליו metrics.py מפיק anomaly_detected",
            category="alerts",
        ),
        "ALERT_COOLDOWN_SECONDS": ConfigDefinition(
            key="ALERT_COOLDOWN_SECONDS",
            services=("webapp", "bot", "webserver"),
            default="300",
            description="קירור מינימלי (שניות) בין שתי התראות מאותו סוג",
            category="alerts",
        ),
        # --- fallback של התראה לכל שגיאה: observability.py ---
        "ALERT_EACH_ERROR": ConfigDefinition(
            key="ALERT_EACH_ERROR",
            services=("webapp", "bot", "webserver"),
            default="",
            description="1/true מפעיל fallback שמוציא התראה נפרדת לכל שגיאה, עם קירור קשיח (ריק = כבוי)",
            category="alerts",
        ),
        "ALERT_EACH_ERROR_COOLDOWN_SECONDS": ConfigDefinition(
            key="ALERT_EACH_ERROR_COOLDOWN_SECONDS",
            services=("webapp", "bot", "webserver"),
            default="120",
            description="קירור (שניות) בין התראות fallback מאותה חתימת שגיאה",
            category="alerts",
        ),
        "ALERT_EACH_ERROR_MAX_KEYS": ConfigDefinition(
            key="ALERT_EACH_ERROR_MAX_KEYS",
            services=("webapp", "bot", "webserver"),
            default="1000",
            description="כמה חתימות שגיאה נשמרות במקביל לדה-דופליקציה לפני שהוותיקות מפונות",
            category="alerts",
        ),
        "ALERT_EACH_ERROR_TTL_SECONDS": ConfigDefinition(
            key="ALERT_EACH_ERROR_TTL_SECONDS",
            services=("webapp", "bot", "webserver"),
            default="",
            description="TTL (שניות) לחתימות הדה-דופליקציה. ריק = מחושב בזמן ריצה כ-max(3600, קירור × 10) ולכן אין דיפולט קבוע",
            category="alerts",
        ),
        # --- קונפיג ההתראות מקובץ: observability.py ---
        "ALERTS_CONFIG_PATH": ConfigDefinition(
            key="ALERTS_CONFIG_PATH",
            services=("webapp", "bot", "webserver"),
            default="",
            description="נתיב ל-YAML של חוקי ההתראות מבוססות אירוע. ריק = config/alerts.yml יחסית לשורש הריפו",
            category="alerts",
        ),
        "ALERTS_GROUPING_CONFIG": ConfigDefinition(
            key="ALERTS_GROUPING_CONFIG",
            services=("webapp", "bot", "webserver", "scripts"),
            default="config/alerts.yml",
            description="נתיב ל-YAML שמגדיר איך מאגדים אירועים לקטגוריות התראה (log aggregator)",
            category="alerts",
        ),
        # --- שליחת ההתראות: alert_forwarder.py, alert_manager.py ---
        "ALERTS_USE_POOLED_HTTP": ConfigDefinition(
            key="ALERTS_USE_POOLED_HTTP",
            services=("webapp", "bot"),
            default="",
            description="1/true שולח התראות Slack/Telegram דרך http_sync המאוחד במקום requests ישיר (ריק = כבוי)",
            category="alerts",
        ),
        "ALERT_ANOMALY_BATCH_WINDOW_SECONDS": ConfigDefinition(
            key="ALERT_ANOMALY_BATCH_WINDOW_SECONDS",
            services=("webapp", "bot"),
            default="180",
            description="חלון זמן (שניות) לאיגוד התראות anomaly דומות להודעה מרוכזת אחת",
            category="alerts",
        ),
        "ALERT_DISPATCH_LOG_MAX": ConfigDefinition(
            key="ALERT_DISPATCH_LOG_MAX",
            services=("webapp", "bot", "webserver"),
            default="500",
            description="כמה רשומות שליחת התראות נשמרות בזיכרון למעקב (מינימום אפקטיבי 50)",
            category="alerts",
        ),
        "ALERT_GRAPH_SOURCES_PATH": ConfigDefinition(
            key="ALERT_GRAPH_SOURCES_PATH",
            services=("webapp",),
            default="config/alert_graph_sources.json",
            description="נתיב ל-JSON שממפה סוג התראה לגרף שיוצג לצידה בדשבורד ה-Observability",
            category="alerts",
        ),
        # --- מדדים: שדות BotConfig ב-config.py + monitoring/metrics_storage.py + metrics.py ---
        "METRICS_DB_ENABLED": ConfigDefinition(
            key="METRICS_DB_ENABLED",
            services=("webapp", "bot", "webserver"),
            default="false",
            description=(
                "הפעלת כתיבת מדדי בקשות למונגו (monitoring/metrics_storage.py) בכל שירות שמגדיר אותו — "
                "מסמך מסכם לכל נתיב בכל חלון של METRICS_ROLLUP_SECONDS. DISABLE_METRICS_WRITES ו-DISABLE_DB גוברים עליו"
            ),
            category="metrics",
        ),
        "METRICS_COLLECTION": ConfigDefinition(
            key="METRICS_COLLECTION",
            services=("webapp", "bot", "webserver"),
            default="service_metrics",
            description="שם האוסף לכתיבת מדדים כשהכתיבה למונגו מופעלת",
            category="metrics",
        ),
        "METRICS_TTL_DAYS": ConfigDefinition(
            key="METRICS_TTL_DAYS",
            services=("webapp", "bot", "webserver"),
            default="30",
            description="כמה ימים נשמר מדד באוסף service_metrics לפני מחיקה אוטומטית (אינדקס TTL על ts). הערך הזה חייב לכסות את הטווח הארוך ביותר שהדשבורד מציע (30d) ואת OBSERVABILITY_WARMUP_RANGES, אחרת התצוגות האלה יתרוקנו בלי שגיאה.",
            category="metrics",
        ),
        "METRICS_BATCH_SIZE": ConfigDefinition(
            key="METRICS_BATCH_SIZE",
            services=("webapp", "bot", "webserver"),
            default="50",
            description="כמה דגימות נשלחות בכל flush של באפר המדדים",
            category="metrics",
        ),
        "METRICS_FLUSH_INTERVAL_SEC": ConfigDefinition(
            key="METRICS_FLUSH_INTERVAL_SEC",
            services=("webapp", "bot", "webserver"),
            default="5",
            description="כל כמה שניות מתרוקן באפר המדדים, וגם כמה זמן מחכים אחרי כתיבה שנכשלה לפני הניסיון הבא",
            category="metrics",
        ),
        "METRICS_MAX_BUFFER": ConfigDefinition(
            key="METRICS_MAX_BUFFER",
            services=("webapp", "bot", "webserver"),
            default="5000",
            description="מספר הדגימות המקסימלי שנשמר בזיכרון לפני שדגימות חדשות נזרקות",
            category="metrics",
        ),
        "METRICS_ROLLUP_SECONDS": ConfigDefinition(
            key="METRICS_ROLLUP_SECONDS",
            services=("webapp", "bot", "webserver"),
            default="60",
            description="גודל חלון הצבירה (שניות) שלפיו דגימות מאוחדות לפני כתיבה למונגו",
            category="metrics",
        ),
        "METRICS_EWMA_ALPHA": ConfigDefinition(
            key="METRICS_EWMA_ALPHA",
            services=("webapp", "bot", "webserver"),
            default="0.2",
            description="מקדם ה-EWMA (בין 0 ל-1) לחישוב אנומליות של זמן תגובה ושיעור שגיאות",
            category="metrics",
        ),
        # --- מנוע החיזוי: predictive_engine.py, נטען בזמן ריצה גם בוובאפ דרך
        # metrics.record_request_outcome, ולא רק בבוט ---
        "PREDICTIVE_MODEL": ConfigDefinition(
            key="PREDICTIVE_MODEL",
            services=("webapp", "bot", "webserver"),
            default="exp_smoothing",
            description="מודל החיזוי: exp_smoothing או linear",
            category="predictive",
        ),
        "PREDICTIVE_HORIZON_SECONDS": ConfigDefinition(
            key="PREDICTIVE_HORIZON_SECONDS",
            services=("webapp", "bot", "webserver"),
            default="900",
            description="כמה שניות קדימה מסתכל החיזוי לפני שהוא מכריז על סכנה מתקרבת",
            category="predictive",
        ),
        "PREDICTIVE_HALFLIFE_MINUTES": ConfigDefinition(
            key="PREDICTIVE_HALFLIFE_MINUTES",
            services=("webapp", "bot", "webserver"),
            default="30",
            description="זמן מחצית החיים (דקות) למשקל הדגימות ברגרסיה — כמה מהר דגימות ישנות מאבדות השפעה",
            category="predictive",
        ),
        "PREDICTIVE_FEEDBACK_INTERVAL_SEC": ConfigDefinition(
            key="PREDICTIVE_FEEDBACK_INTERVAL_SEC",
            services=("webapp", "bot", "webserver"),
            default="300",
            description="כל כמה שניות נמדד דיוק החיזוי מול מה שקרה בפועל (לולאת המשוב)",
            category="predictive",
        ),
        "PREDICTIVE_CLEANUP_INTERVAL_SEC": ConfigDefinition(
            key="PREDICTIVE_CLEANUP_INTERVAL_SEC",
            services=("webapp", "bot", "webserver"),
            default="3600",
            description="כל כמה שניות מנוקים חיזויים ואירועים ישנים מהזיכרון",
            category="predictive",
        ),
        # --- הסמפלר של החיזוי: ג'וב predictive_sampler ב-main.py, בבוט בלבד ---
        "PREDICTIVE_SAMPLER_ENABLED": ConfigDefinition(
            key="PREDICTIVE_SAMPLER_ENABLED",
            services=("bot",),
            default="true",
            description="הפעלת הסמפלר שאוסף מדידות ברקע עבור מנוע החיזוי",
            category="predictive",
        ),
        "PREDICTIVE_SAMPLER_INTERVAL_SECS": ConfigDefinition(
            key="PREDICTIVE_SAMPLER_INTERVAL_SECS",
            services=("bot",),
            default="60",
            description="תדירות ריצת הסמפלר (שניות)",
            category="predictive",
        ),
        "PREDICTIVE_SAMPLER_FIRST_SECS": ConfigDefinition(
            key="PREDICTIVE_SAMPLER_FIRST_SECS",
            services=("bot",),
            default="10",
            description="דיליי לפני ריצת הסמפלר הראשונה אחרי עליית הבוט (שניות)",
            category="predictive",
        ),
        "PREDICTIVE_SAMPLER_METRICS_URL": ConfigDefinition(
            key="PREDICTIVE_SAMPLER_METRICS_URL",
            services=("bot",),
            default="",
            description="בסיס ה-URL שממנו הסמפלר מושך סטטיסטיקות — עקיפה מפורשת, שיכולה להיות כתובת פנימית. ריק = WEBAPP_URL (webapp_url.py); בלי כתובת תקינה ההרצה מדולגת",
            category="predictive",
        ),
        # ברירת המחדל היא DEFAULT_OUTAGE_ALERT_SECS ב-services/webapp_metrics_outage.py; טסט משווה בין השניים.
        "PREDICTIVE_SAMPLER_OUTAGE_ALERT_SECS": ConfigDefinition(
            key="PREDICTIVE_SAMPLER_OUTAGE_ALERT_SECS",
            services=("bot",),
            default="120",
            description="כמה שניות ברצף הסמפלר לא מצליח לקרוא את /metrics של הוובאפ לפני שיוצאת התראה (webapp_metrics_unreachable). כישלון קצר יותר, כמו בדיפלוי של הוובאפ, נרשם בלוג בלבד. 0 = התראה כבר בכישלון הראשון",
            category="predictive",
        ),
        "PREDICTIVE_SAMPLER_RUN_IN_TESTS": ConfigDefinition(
            key="PREDICTIVE_SAMPLER_RUN_IN_TESTS",
            services=("bot",),
            default="false",
            description="1/true מריץ את הסמפלר גם תחת pytest (כבוי כדי לא להאריך טסטים)",
            category="predictive",
        ),
        # --- מתגי כיבוי נקודתיים ---
        "DISABLE_ACTIVITY_REPORTER": ConfigDefinition(
            key="DISABLE_ACTIVITY_REPORTER",
            services=("bot",),
            default="0",
            description="1/true מכבה את דיווחי הפעילות של הבוט (שימושי בלוקאל ובטסטים)",
            category="features",
        ),
        "DISABLE_WEEKLY_REPORTS": ConfigDefinition(
            key="DISABLE_WEEKLY_REPORTS",
            services=("bot",),
            default="",
            description="1/true מכבה את שליחת הדוחות השבועיים לאדמינים (ריק = פעיל)",
            category="features",
        ),
        "DISABLE_BACKGROUND_CLEANUP": ConfigDefinition(
            key="DISABLE_BACKGROUND_CLEANUP",
            services=("bot",),
            default="",
            description="1/true מדלג על כל עבודות הניקוי ברקע (גיבויים וקאש) — מתג חירום (ריק = פעיל)",
            category="maintenance",
        ),
        "DISABLE_STARTUP_WARMUP": ConfigDefinition(
            key="DISABLE_STARTUP_WARMUP",
            services=("webapp",),
            default="true",
            description="מכבה בעליית הוובאפ את חימום ה-Observability וגם את חימום אינדקסי הפתקים הדביקים. שימו לב: דלוק כברירת מחדל, כלומר החימומים כבויים; false מפעיל אותם",
            category="warmup",
        ),
        "DISABLE_ALERTS_READS": ConfigDefinition(
            key="DISABLE_ALERTS_READS",
            services=("webapp", "bot", "webserver"),
            default="",
            description="1/true עוצר גם קריאת התראות מהמונגו. בלעדיו הקריאה נשארת פעילה גם כשהכתיבה מושבתת, כדי שהדשבורד יציג היסטוריה",
            category="alerts",
        ),
        "DISABLE_METRICS_WRITES": ConfigDefinition(
            key="DISABLE_METRICS_WRITES",
            services=("webapp", "bot", "webserver"),
            default="",
            description="1/true עוצר מיידית כתיבת מדדים למונגו, גם כש-METRICS_DB_ENABLED דלוק",
            category="metrics",
        ),
        "DISABLE_METRICS_READS": ConfigDefinition(
            key="DISABLE_METRICS_READS",
            services=("webapp", "bot", "webserver"),
            default="",
            description="1/true עוצר קריאת מדדים מהמונגו",
            category="metrics",
        ),
        # --- חיפוש סמנטי ו-embeddings: config.py, services/embedding_service.py,
        # services/semantic_embedding_settings.py, services/semantic_embedding_health.py.
        # נטענים גם בבוט (services/embedding_worker.py נרשם מ-main.py) ולא רק בוובאפ. ---
        # --- מצב היועץ בבוט: services/advisor_service.py. שלושת הראשונים יחד מפעילים
        # אותו, וחסר באחד מהם מכבה את היועץ בלבד (load_settings). ---
        "ADVISOR_API_KEY": ConfigDefinition(
            key="ADVISOR_API_KEY",
            services=("bot",),
            default="",
            description="מפתח ה-API של מודל השפה של היועץ (/advisor), למשל מפתח Gemini. בלעדיו היועץ כבוי",
            category="ai",
            sensitive=True,
        ),
        "ADVISOR_BASE_URL": ConfigDefinition(
            key="ADVISOR_BASE_URL",
            services=("bot",),
            default="",
            description="כתובת ה-API התואם OpenAI של מודל השפה של היועץ, כולל https://",
            category="ai",
        ),
        "ADVISOR_MODEL": ConfigDefinition(
            key="ADVISOR_MODEL",
            services=("bot",),
            default="",
            description="שם המודל שהיועץ פונה אליו",
            category="ai",
        ),
        "ADVISOR_CONTACT_URL": ConfigDefinition(
            key="ADVISOR_CONTACT_URL",
            services=("bot",),
            default="",
            description="קישור (https:// או tg://) לכפתור \"לדבר עם המפתח\" בתשובות היועץ. ריק = בלי הכפתור",
            category="ai",
        ),
        # הדיפולט הוא עותק של DEFAULT_CONTEXT_EXCHANGES ב-services/advisor_service.py, וטסט
        # (test_config_inspector_shows_the_real_context_exchanges_default) מצמיד את השניים.
        "ADVISOR_CONTEXT_EXCHANGES": ConfigDefinition(
            key="ADVISOR_CONTEXT_EXCHANGES",
            services=("bot",),
            default="5",
            description=(
                "כמה זוגות אחרונים של שאלה ותשובה מזיכרון השיחה נכנסים לכל שאלה ליועץ. מספר שלם, "
                "עד MAX_CONTEXT_EXCHANGES (services/advisor_service.py). ערך לא תקין מכבה את היועץ, והסיבה נרשמת בלוג"
            ),
            category="ai",
        ),
        # --- "חלץ" בחיפוש בתיעוד בוובאפ: services/docs_extract_service.py. אותם כללים כמו של היועץ
        # (services/llm_endpoint_settings.py), בהגדרות נפרדות. כשאף אחד מהשלושה לא מוגדר הכפתור לא מוצג. ---
        "DOCS_EXTRACT_API_KEY": ConfigDefinition(
            key="DOCS_EXTRACT_API_KEY",
            services=("webapp",),
            default="",
            description="מפתח ה-API של מודל השפה של \"חלץ\" בחיפוש בתיעוד (אדמין), למשל מפתח Gemini",
            category="ai",
            sensitive=True,
        ),
        "DOCS_EXTRACT_BASE_URL": ConfigDefinition(
            key="DOCS_EXTRACT_BASE_URL",
            services=("webapp",),
            default="",
            description="כתובת ה-API התואם OpenAI של מודל השפה של \"חלץ\", כולל https://",
            category="ai",
        ),
        "DOCS_EXTRACT_MODEL": ConfigDefinition(
            key="DOCS_EXTRACT_MODEL",
            services=("webapp",),
            default="",
            description="שם המודל ש-\"חלץ\" בחיפוש בתיעוד פונה אליו",
            category="ai",
        ),
        "FILE_ASK_API_KEY": ConfigDefinition(
            key="FILE_ASK_API_KEY",
            services=("webapp",),
            default="",
            description="מפתח ה-API של מודל השפה של \"שאל את המסמך\" בתצוגת ה-Markdown (פרימיום ואדמין), למשל מפתח Gemini",
            category="ai",
            sensitive=True,
        ),
        "FILE_ASK_BASE_URL": ConfigDefinition(
            key="FILE_ASK_BASE_URL",
            services=("webapp",),
            default="",
            description="כתובת ה-API התואם OpenAI של מודל השפה של \"שאל את המסמך\", כולל https://",
            category="ai",
        ),
        "FILE_ASK_MODEL": ConfigDefinition(
            key="FILE_ASK_MODEL",
            services=("webapp",),
            default="",
            description="שם המודל ש-\"שאל את המסמך\" בתצוגת ה-Markdown פונה אליו",
            category="ai",
        ),
        "FILE_ASK_REASONING_EFFORT": ConfigDefinition(
            key="FILE_ASK_REASONING_EFFORT",
            services=("webapp",),
            default="",
            description="רמת החשיבה של המודל של \"שאל את המסמך\", נשלחת כ-reasoning_effort (ב-Gemini ממופה ל-thinking_level). ריק — לא נשלח, והמודל בברירת המחדל שלו",
            category="ai",
        ),
        "FILE_SUMMARY_API_KEY": ConfigDefinition(
            key="FILE_SUMMARY_API_KEY",
            services=("webapp",),
            default="",
            description="מפתח ה-API של מודל השפה של \"סכם את המסמך\" בתצוגת ה-Markdown (פרימיום ואדמין), למשל מפתח Gemini",
            category="ai",
            sensitive=True,
        ),
        "FILE_SUMMARY_BASE_URL": ConfigDefinition(
            key="FILE_SUMMARY_BASE_URL",
            services=("webapp",),
            default="",
            description="כתובת ה-API התואם OpenAI של מודל השפה של \"סכם את המסמך\", כולל https://",
            category="ai",
        ),
        "FILE_SUMMARY_MODEL": ConfigDefinition(
            key="FILE_SUMMARY_MODEL",
            services=("webapp",),
            default="",
            description="שם המודל ש-\"סכם את המסמך\" בתצוגת ה-Markdown פונה אליו",
            category="ai",
        ),
        "FILE_SUMMARY_REASONING_EFFORT": ConfigDefinition(
            key="FILE_SUMMARY_REASONING_EFFORT",
            services=("webapp",),
            default="",
            description="רמת החשיבה של המודל של \"סכם את המסמך\", נשלחת כ-reasoning_effort (ב-Gemini ממופה ל-thinking_level). ריק — לא נשלח, והמודל בברירת המחדל שלו",
            category="ai",
        ),
        "EDITOR_TIDY_API_KEY": ConfigDefinition(
            key="EDITOR_TIDY_API_KEY",
            services=("webapp",),
            default="",
            description="מפתח ה-API של מודל השפה של \"תעשה סדר\" בעורך הציבורי (גם לאורחים), מפתח OpenAI",
            category="ai",
            sensitive=True,
        ),
        "EDITOR_TIDY_BASE_URL": ConfigDefinition(
            key="EDITOR_TIDY_BASE_URL",
            services=("webapp",),
            default="",
            description="כתובת ה-API של מודל השפה של \"תעשה סדר\", כולל https://",
            category="ai",
        ),
        "EDITOR_TIDY_MODEL": ConfigDefinition(
            key="EDITOR_TIDY_MODEL",
            services=("webapp",),
            default="",
            description="שם המודל ש-\"תעשה סדר\" בעורך הציבורי פונה אליו",
            category="ai",
        ),
        "EDITOR_TIDY_REASONING_EFFORT": ConfigDefinition(
            key="EDITOR_TIDY_REASONING_EFFORT",
            services=("webapp",),
            default="",
            description="רמת החשיבה של המודל של \"תעשה סדר\", נשלחת כ-reasoning_effort. הולכת יחד עם EDITOR_TIDY_TEMPERATURE: ברמה שאינה none צריך להסיר את EDITOR_TIDY_TEMPERATURE. ריק — לא נשלח, והמודל בברירת המחדל שלו",
            category="ai",
        ),
        "EDITOR_TIDY_TEMPERATURE": ConfigDefinition(
            key="EDITOR_TIDY_TEMPERATURE",
            services=("webapp",),
            default="",
            description="ה-temperature של המודל של \"תעשה סדר\", מספר בין 0 ל-2. מוגדר רק יחד עם EDITOR_TIDY_REASONING_EFFORT=none: ברמת חשיבה אחרת צריך להסיר אותו. ריק — לא נשלח",
            category="ai",
        ),
        "SEMANTIC_SEARCH_ENABLED": ConfigDefinition(
            key="SEMANTIC_SEARCH_ENABLED",
            services=("webapp", "bot"),
            default="true",
            description="הפעלת החיפוש הסמנטי (embeddings). כבוי = חיפוש טקסטואלי בלבד",
            category="ai",
        ),
        "GEMINI_API_KEY": ConfigDefinition(
            key="GEMINI_API_KEY",
            services=("webapp", "bot"),
            default="",
            description="מפתח Gemini ליצירת embeddings. בלעדיו החיפוש הסמנטי ובדיקת התקינות שלו אינם רצים",
            category="ai",
            sensitive=True,
        ),
        "GEMINI_EMBEDDING_MODEL": ConfigDefinition(
            key="GEMINI_EMBEDDING_MODEL",
            services=("webapp", "bot"),
            default="text-embedding-004",
            description="מודל ה-embedding בשימוש. המודל הפעיל נשמר במונגו (system_config), וה-ENV הוא ברירת המחדל שממנה מתחילים",
            category="ai",
        ),
        "GEMINI_MODEL_EMBEDDING": ConfigDefinition(
            key="GEMINI_MODEL_EMBEDDING",
            services=("webapp", "bot"),
            default="",
            description="שם חלופי ל-GEMINI_EMBEDDING_MODEL; נקרא רק כשהראשון אינו מוגדר",
            category="ai",
        ),
        "GEMINI_API_VERSION": ConfigDefinition(
            key="GEMINI_API_VERSION",
            services=("webapp", "bot"),
            default="v1beta",
            description="גרסת ה-API של Gemini לקריאות ה-embedding",
            category="ai",
        ),
        "GEMINI_EMBEDDING_API_VERSION": ConfigDefinition(
            key="GEMINI_EMBEDDING_API_VERSION",
            services=("webapp", "bot"),
            default="",
            description="שם חלופי ל-GEMINI_API_VERSION; נקרא רק כשהראשון אינו מוגדר",
            category="ai",
        ),
        "GEMINI_EMBEDDING_MODEL_ALLOWLIST": ConfigDefinition(
            key="GEMINI_EMBEDDING_MODEL_ALLOWLIST",
            services=("webapp", "bot"),
            default="",
            description="רשימת מודלים מותרים למעבר אוטומטי, מופרדת בפסיקים. ריק = text-embedding-006,005,004",
            category="ai",
        ),
        "SEMANTIC_EMBEDDING_MODEL_ALLOWLIST": ConfigDefinition(
            key="SEMANTIC_EMBEDDING_MODEL_ALLOWLIST",
            services=("webapp", "bot"),
            default="",
            description="שם חלופי ל-GEMINI_EMBEDDING_MODEL_ALLOWLIST; נקרא רק כשהראשון אינו מוגדר",
            category="ai",
        ),
        "EMBEDDING_DIMENSIONS": ConfigDefinition(
            key="EMBEDDING_DIMENSIONS",
            services=("webapp", "bot"),
            default="768",
            description="מספר המימדים של וקטור ה-embedding. שינוי פוסל את כל הווקטורים הקיימים, ולכן הוא נעשה דרך שדרוג מבוקר",
            category="ai",
        ),
        "EMBEDDING_AUTO_DIMENSION_UPGRADE": ConfigDefinition(
            key="EMBEDDING_AUTO_DIMENSION_UPGRADE",
            services=("webapp", "bot"),
            default="",
            description="1/true מתיר מעבר אוטומטי למודל שמחזיר מספר מימדים אחר. ריק = המעבר מדולג ונרשמת אזהרה",
            category="ai",
        ),
        "EMBEDDING_MODEL_UPGRADE_LOCK_LEASE_SECONDS": ConfigDefinition(
            key="EMBEDDING_MODEL_UPGRADE_LOCK_LEASE_SECONDS",
            services=("webapp", "bot"),
            default="90",
            description="תוקף הנעילה (שניות) שמונעת משני תהליכים לשדרג את מודל ה-embedding במקביל",
            category="ai",
        ),
        "EMBEDDING_SELF_HEAL_COOLDOWN_SECONDS": ConfigDefinition(
            key="EMBEDDING_SELF_HEAL_COOLDOWN_SECONDS",
            services=("webapp", "bot"),
            default="60",
            description="קירור (שניות) בין ניסיונות התאוששות אוטומטית אחרי כשל מול Gemini",
            category="ai",
        ),
        "EMBEDDING_SETTINGS_CACHE_TTL_SECONDS": ConfigDefinition(
            key="EMBEDDING_SETTINGS_CACHE_TTL_SECONDS",
            services=("webapp", "bot"),
            default="30",
            description="כמה שניות נשמרות הגדרות ה-embedding בזיכרון לפני קריאה מחודשת מהמונגו",
            category="ai",
        ),
        # --- הסבר AI להתראות: services/ai_explain_service.py (רץ בשירות ה-webserver) ---
        "ANTHROPIC_API_KEY": ConfigDefinition(
            key="ANTHROPIC_API_KEY",
            services=("webserver",),
            default="",
            description="מפתח Anthropic לשירות \"הסבר AI\" של ההתראות. בלעדיו הבקשה נכשלת ב-anthropic_api_key_missing. שם חלופי: CLAUDE_API_KEY",
            category="observability",
            sensitive=True,
        ),
        "CLAUDE_API_KEY": ConfigDefinition(
            key="CLAUDE_API_KEY",
            services=("webserver",),
            default="",
            description="שם חלופי ל-ANTHROPIC_API_KEY; נקרא רק כשהראשון אינו מוגדר",
            category="observability",
            sensitive=True,
        ),
        "ANTHROPIC_API_URL": ConfigDefinition(
            key="ANTHROPIC_API_URL",
            services=("webserver",),
            default="https://api.anthropic.com/v1/messages",
            description="כתובת ה-API שאליה נשלחת בקשת ההסבר",
            category="observability",
        ),
        "OBS_AI_EXPLAIN_MODEL": ConfigDefinition(
            key="OBS_AI_EXPLAIN_MODEL",
            services=("webserver",),
            default="",
            description="מזהה המודל להסבר ההתראות. ריק = CLAUDE_MODEL, ואם גם הוא ריק — הדיפולט שבקוד",
            category="observability",
        ),
        "CLAUDE_MODEL": ConfigDefinition(
            key="CLAUDE_MODEL",
            services=("webserver",),
            default="",
            description="שם חלופי ל-OBS_AI_EXPLAIN_MODEL; נקרא רק כשהראשון אינו מוגדר",
            category="observability",
        ),
        "OBS_AI_EXPLAIN_MODEL_FALLBACKS": ConfigDefinition(
            key="OBS_AI_EXPLAIN_MODEL_FALLBACKS",
            services=("webserver",),
            default="",
            description="רשימת מודלים חלופיים מופרדת בפסיקים, לניסיון לפי הסדר כשהמודל הראשי נכשל. ריק = הרשימה שבקוד",
            category="observability",
        ),
        "OBS_AI_EXPLAIN_MAX_TOKENS": ConfigDefinition(
            key="OBS_AI_EXPLAIN_MAX_TOKENS",
            services=("webserver",),
            default="800",
            description="תקרת הטוקנים לתשובת ההסבר",
            category="observability",
        ),
        "OBS_AI_EXPLAIN_TEMPERATURE": ConfigDefinition(
            key="OBS_AI_EXPLAIN_TEMPERATURE",
            services=("webserver",),
            default="0.2",
            description="טמפרטורת הדגימה של ההסבר; נמוך = תשובות עקביות יותר",
            category="observability",
        ),
        "OBS_AI_PROVIDER_LABEL": ConfigDefinition(
            key="OBS_AI_PROVIDER_LABEL",
            services=("webserver",),
            default="claude-sonnet-4.5",
            description="התווית שמוצגת בדשבורד כמקור ההסבר",
            category="observability",
        ),
        "AI_EXPLAIN_URL": ConfigDefinition(
            key="AI_EXPLAIN_URL",
            services=("webapp",),
            default="",
            description="שם חלופי ל-OBS_AI_EXPLAIN_URL; נקרא רק כשהראשון אינו מוגדר",
            category="observability",
        ),
        "AI_EXPLAIN_TOKEN": ConfigDefinition(
            key="AI_EXPLAIN_TOKEN",
            services=("webapp", "webserver"),
            default="",
            description="שם חלופי ל-OBS_AI_EXPLAIN_TOKEN; נקרא רק כשהראשון אינו מוגדר",
            category="observability",
            sensitive=True,
        ),
        # --- סיפורי אירוע: monitoring/incident_story_storage.py ---
        "INCIDENT_STORY_DB_ENABLED": ConfigDefinition(
            key="INCIDENT_STORY_DB_ENABLED",
            services=("webapp",),
            default="",
            description="1/true שומר סיפורי אירוע במונגו. ריק = יורש מ-ALERTS_DB_ENABLED, ואם גם הוא כבוי — נשמר לקובץ",
            category="observability",
        ),
        "INCIDENT_STORIES_COLLECTION": ConfigDefinition(
            key="INCIDENT_STORIES_COLLECTION",
            services=("webapp",),
            default="incident_stories",
            description="שם האוסף שבו נשמרים סיפורי האירוע",
            category="observability",
        ),
        "INCIDENT_STORY_FILE": ConfigDefinition(
            key="INCIDENT_STORY_FILE",
            services=("webapp",),
            default="tmp/incident_stories.json",
            description="קובץ הגיבוי לסיפורי אירוע כשהשמירה למונגו כבויה",
            category="observability",
        ),
        # --- שונות ב-observability ---
        "OBSERVABILITY_THREADPOOL_WORKERS": ConfigDefinition(
            key="OBSERVABILITY_THREADPOOL_WORKERS",
            services=("webapp",),
            default="6",
            description="מספר הת'רדים להרצת שאילתות Observability כבדות מחוץ ל-request. נאכף לטווח 2–16",
            category="observability",
        ),
        "INTERNAL_ALERTS_BUFFER": ConfigDefinition(
            key="INTERNAL_ALERTS_BUFFER",
            services=("webapp", "bot"),
            default="200",
            description="כמה התראות פנימיות נשמרות בזיכרון לצורך בקרה",
            category="observability",
        ),
        "ERROR_HISTORY_SECONDS": ConfigDefinition(
            key="ERROR_HISTORY_SECONDS",
            services=("webapp", "bot", "webserver"),
            default="600",
            description="חלון הזמן (שניות) שבו נשמרות שגיאות לצורך תרשימי החום",
            category="observability",
        ),
        "ERROR_HISTORY_MAX_SAMPLES": ConfigDefinition(
            key="ERROR_HISTORY_MAX_SAMPLES",
            services=("webapp", "bot", "webserver"),
            default="2000",
            description="מספר רשומות השגיאה המקסימלי שנשמר בחלון",
            category="observability",
        ),
        "ERROR_SIGNATURES_PATH": ConfigDefinition(
            key="ERROR_SIGNATURES_PATH",
            services=("webapp", "bot", "webserver", "scripts"),
            default="config/error_signatures.yml",
            description="נתיב ל-YAML של חתימות השגיאות שמשמש את ה-log aggregator לסיווג",
            category="observability",
        ),
        "LOG_ALERTS_CONFIG_PATH": ConfigDefinition(
            key="LOG_ALERTS_CONFIG_PATH",
            services=("webapp", "bot", "webserver"),
            default="",
            description="שם חלופי ל-ALERTS_CONFIG_PATH; נקרא רק כשהראשון אינו מוגדר",
            category="alerts",
        ),
        "LOG_AGG_ECHO": ConfigDefinition(
            key="LOG_AGG_ECHO",
            services=("scripts",),
            default="0",
            description="1/true גורם לסקריפט run_log_aggregator להדפיס ל-stderr כל שורה שנתפסה (דיבוג)",
            category="logging",
        ),
        "LOG_AGG_RELOAD_SECONDS": ConfigDefinition(
            key="LOG_AGG_RELOAD_SECONDS",
            services=("scripts",),
            default="60",
            description="כל כמה שניות סקריפט ה-log aggregator טוען מחדש את קובצי החתימות והחוקים",
            category="logging",
        ),
        # --- אינטגרציית Google Drive: config.py + webapp/drive_auth.py + הג'וב drive_reschedule ---
        "GOOGLE_CLIENT_ID": ConfigDefinition(
            key="GOOGLE_CLIENT_ID",
            services=("webapp", "bot", "webserver"),
            default="",
            description="OAuth Client ID של Google לחיבור Drive",
            category="external",
            sensitive=True,
        ),
        "GOOGLE_CLIENT_SECRET": ConfigDefinition(
            key="GOOGLE_CLIENT_SECRET",
            services=("webapp", "bot", "webserver"),
            default="",
            description="OAuth Client Secret של Google לחיבור Drive",
            category="external",
            sensitive=True,
        ),
        "GOOGLE_OAUTH_SCOPES": ConfigDefinition(
            key="GOOGLE_OAUTH_SCOPES",
            services=("webapp", "bot", "webserver"),
            default="https://www.googleapis.com/auth/drive.file",
            description="מרחבי ההרשאה שמבוקשים ב-OAuth של Drive",
            category="external",
        ),
        "DRIVE_ADD_HASH": ConfigDefinition(
            key="DRIVE_ADD_HASH",
            services=("webapp", "bot", "webserver"),
            default="false",
            description="הוספת hash לשם הקובץ בהעלאה ל-Drive כדי למנוע התנגשות שמות",
            category="external",
        ),
        "DRIVE_RESCHEDULE_INTERVAL": ConfigDefinition(
            key="DRIVE_RESCHEDULE_INTERVAL",
            services=("bot",),
            default="900",
            description="מרווח (שניות) בין ריצות הג'וב ששומר על תזמוני גיבוי ה-Drive",
            category="external",
        ),
        "DRIVE_RESCHEDULE_FIRST_DELAY": ConfigDefinition(
            key="DRIVE_RESCHEDULE_FIRST_DELAY",
            services=("bot",),
            default="60",
            description="דיליי (שניות) לפני הריצה הראשונה של כל משימת שמירה/Keepalive של Drive",
            category="external",
        ),
        "DRIVE_RESCHEDULE_BOOTSTRAP_DELAY": ConfigDefinition(
            key="DRIVE_RESCHEDULE_BOOTSTRAP_DELAY",
            services=("bot",),
            default="5",
            description="כמה שניות ממתינים אחרי עליית הבוט לפני שמתחילים את משימות ה-Drive",
            category="external",
        ),
        # --- GitHub ---
        "GITHUB_API_BASE_DELAY": ConfigDefinition(
            key="GITHUB_API_BASE_DELAY",
            services=("bot",),
            default="2.0",
            description="דיליי בסיסי (שניות) בין קריאות ל-GitHub, כדי להישאר מתחת ל-rate limit",
            category="external",
        ),
        "GITHUB_BACKOFF_DELAY": ConfigDefinition(
            key="GITHUB_BACKOFF_DELAY",
            services=("bot",),
            default="5.0",
            description="תוספת backoff (שניות) בכל ניסיון חוזר אחרי כישלון קריאה ל-GitHub",
            category="external",
        ),
        "GITHUB_NOTIFICATIONS_PR_MIN_COOLDOWN": ConfigDefinition(
            key="GITHUB_NOTIFICATIONS_PR_MIN_COOLDOWN",
            services=("bot",),
            default="30",
            description="קירור (דקות) בין התראות PR באותו ערוץ, למניעת הצפה",
            category="external",
        ),
        "GITHUB_REPO": ConfigDefinition(
            key="GITHUB_REPO",
            services=("webapp", "bot"),
            default="owner/repo",
            description="הריפו שבו נפתחים Issues אוטומטית ממנוע החוקים, בפורמט owner/repo. הדיפולט הוא מציין מיקום ולא ריפו אמיתי",
            category="external",
        ),
        "GIT_CHECKPOINT_PREFIX": ConfigDefinition(
            key="GIT_CHECKPOINT_PREFIX",
            services=("webapp", "bot", "webserver"),
            default="checkpoint",
            description="קידומת לשמות נקודות השמירה (checkpoints) ב-git",
            category="external",
        ),
        # --- מונגו: database/manager.py, config.py, alert_manager.py ---
        "MONGODB_CONNECT_MAX_RETRIES": ConfigDefinition(
            key="MONGODB_CONNECT_MAX_RETRIES",
            services=("webapp", "bot", "mcp", "webserver"),
            default="4",
            description="מספר ניסיונות ההתחברות למונגו לפני ויתור (מינימום אפקטיבי 1)",
            category="database",
        ),
        "MONGODB_CONNECT_RETRY_BASE_DELAY": ConfigDefinition(
            key="MONGODB_CONNECT_RETRY_BASE_DELAY",
            services=("webapp", "bot", "mcp", "webserver"),
            default="2",
            description="השהיה בסיסית (שניות) בין ניסיונות ההתחברות; גדלה אקספוננציאלית",
            category="database",
        ),
        "MONGODB_HEARTBEAT_FREQUENCY_MS": ConfigDefinition(
            key="MONGODB_HEARTBEAT_FREQUENCY_MS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="10000",
            description="תדירות בדיקת החיים של הדרייבר מול שרתי מונגו (heartbeatFrequencyMS)",
            category="database",
        ),
        "MONGO_SERVERSTATUS_REFRESH_SEC": ConfigDefinition(
            key="MONGO_SERVERSTATUS_REFRESH_SEC",
            services=("webapp", "bot", "webserver"),
            default="5",
            description="כל כמה שניות נדגם serverStatus של מונגו לצורך ספי ההתראות (מינימום אפקטיבי 1)",
            category="database",
        ),
        # --- ChatOps והבוט ---
        "ALLOWED_CHAT_IDS": ConfigDefinition(
            key="ALLOWED_CHAT_IDS",
            services=("bot",),
            default="",
            description="רשימת מזהי צ'אטים (מופרדת בפסיקים) שמורשים ליכולות אדמין. ריק = אין הגבלה לפי צ'אט",
            category="security",
        ),
        "CHATOPS_ALLOW_ALL_IF_NO_ADMINS": ConfigDefinition(
            key="CHATOPS_ALLOW_ALL_IF_NO_ADMINS",
            services=("bot",),
            default="",
            description="1/true הופך כל משתמש לאדמין כאשר ADMIN_USER_IDS ריק. לסביבות פיתוח בלבד",
            category="security",
        ),
        "SENSITIVE_COMMAND_COOLDOWN_SEC": ConfigDefinition(
            key="SENSITIVE_COMMAND_COOLDOWN_SEC",
            services=("bot",),
            default="5",
            description="קירור (שניות) בין פקודות אדמין רגישות בצ'אט",
            category="rate_limit",
        ),
        "SENTRY_TEST_NOTIFICATIONS_JOB": ConfigDefinition(
            key="SENTRY_TEST_NOTIFICATIONS_JOB",
            services=("bot",),
            default="",
            description="1/true מפעיל ג'וב שמייצר אירוע בדיקה ל-Sentry, לאימות שרשרת ההתראות",
            category="testing",
        ),
        "USE_NEW_SAVE_FLOW": ConfigDefinition(
            key="USE_NEW_SAVE_FLOW",
            services=("bot",),
            default="",
            description="1/true מפעיל את מסלול השמירה המחודש בהנדלרים (ניסיוני)",
            category="features",
        ),
        "REFACTOR_LAYERED_MODE": ConfigDefinition(
            key="REFACTOR_LAYERED_MODE",
            services=("bot",),
            default="",
            description="1/true מחייב את מנוע הרה-פקטור לרוץ במצב IA Layered (בדיקות ו-POC)",
            category="features",
        ),
        "WEEKLY_REPORT_DELAY_SECS": ConfigDefinition(
            key="WEEKLY_REPORT_DELAY_SECS",
            services=("bot",),
            default="3600",
            description="דיליי (שניות) מעליית הבוט ועד הדוח השבועי הראשון",
            category="monitoring",
        ),
        "TELEGRAM_BOT_TOKEN": ConfigDefinition(
            key="TELEGRAM_BOT_TOKEN",
            services=("bot",),
            default="",
            description="שם חלופי ל-BOT_TOKEN; נקרא רק כשהראשון אינו מוגדר",
            category="telegram",
            sensitive=True,
        ),
        "REPORTER_MONGODB_URL": ConfigDefinition(
            key="REPORTER_MONGODB_URL",
            services=("bot",),
            default="",
            description="חיבור מונגו ייעודי ל-Activity Reporter; גובר על MONGODB_URL",
            category="database",
            sensitive=True,
        ),
        "REPORTER_MONGODB_URI": ConfigDefinition(
            key="REPORTER_MONGODB_URI",
            services=("bot",),
            default="",
            description="שם חלופי ל-REPORTER_MONGODB_URL; נקרא רק כשהראשון אינו מוגדר",
            category="database",
            sensitive=True,
        ),
        "REPORTER_SERVICE_ID": ConfigDefinition(
            key="REPORTER_SERVICE_ID",
            services=("bot",),
            default="",
            description="מזהה השירות שנשלח ב-Activity Reporter. ריק = נופל ל-BOT_LABEL, ובהיעדרו ל-CodeBot",
            category="monitoring",
        ),
        # --- מגבלות ודגלי פיצ'רים מ-config.py ---
        "MAX_CODE_SIZE": ConfigDefinition(
            key="MAX_CODE_SIZE",
            services=("webapp", "bot", "webserver"),
            default="100000",
            description="גודל מקסימלי (בתווים) לקוד שנשמר",
            category="limits",
        ),
        "MAX_FILES_PER_USER": ConfigDefinition(
            key="MAX_FILES_PER_USER",
            services=("webapp", "bot", "webserver"),
            default="1000",
            description="מספר הקבצים המקסימלי למשתמש",
            category="limits",
        ),
        "CHUNK_SIZE_LINES": ConfigDefinition(
            key="CHUNK_SIZE_LINES",
            services=("webapp", "bot", "webserver"),
            default="220",
            description="מספר השורות בכל צ'אנק קוד לחיפוש הסמנטי",
            category="ai",
        ),
        "SUPPORTED_LANGUAGES": ConfigDefinition(
            key="SUPPORTED_LANGUAGES",
            services=("webapp", "bot", "webserver"),
            default="",
            description="רשימת שפות התכנות הנתמכות. ריק = הרשימה שבקוד (python, javascript, html ועוד)",
            category="display",
        ),
        "FEATURE_MY_COLLECTIONS": ConfigDefinition(
            key="FEATURE_MY_COLLECTIONS",
            services=("webapp", "bot", "webserver"),
            default="true",
            description="הפעלת פיצ'ר האוספים (My Collections)",
            category="features",
        ),
        "COMMUNITY_LIBRARY_ENABLED": ConfigDefinition(
            key="COMMUNITY_LIBRARY_ENABLED",
            services=("webapp", "bot", "webserver"),
            default="true",
            description="הפעלת ספריית הקהילה (סניפטים משותפים)",
            category="features",
        ),
        "RATE_LIMIT_ENABLED": ConfigDefinition(
            key="RATE_LIMIT_ENABLED",
            services=("webapp", "bot", "webserver"),
            default="true",
            description="הפעלת הגבלת קצב גלובלית",
            category="rate_limit",
        ),
        "RATE_LIMIT_STRATEGY": ConfigDefinition(
            key="RATE_LIMIT_STRATEGY",
            services=("webapp", "bot", "webserver"),
            default="moving-window",
            description="אסטרטגיית הגבלת הקצב (למשל moving-window)",
            category="rate_limit",
        ),
        "SENTRY_TEST_BUTTON_ENABLED": ConfigDefinition(
            key="SENTRY_TEST_BUTTON_ENABLED",
            services=("webapp", "bot", "webserver"),
            default="false",
            description="הצגת כפתור האדמין ששולח אירוע בדיקה ל-Sentry",
            category="testing",
        ),
        # --- ספים ומאגרים ב-observability ---
        "DEPLOY_GRACE_PERIOD_SECONDS": ConfigDefinition(
            key="DEPLOY_GRACE_PERIOD_SECONDS",
            services=("webapp", "bot", "webserver"),
            default="120",
            description="אורך חלון החסד (שניות) שאחרי דיפלוי, שבו נעשה שימוש ברף ה-latency המקל",
            category="observability",
        ),
        "MEMORY_USAGE_THRESHOLD_PERCENT": ConfigDefinition(
            key="MEMORY_USAGE_THRESHOLD_PERCENT",
            services=("webapp", "bot", "webserver"),
            default="85",
            description="אחוז ניצול הזיכרון שמעליו מנוע החיזוי מתריע",
            category="predictive",
        ),
        "PREDICTION_MAX_AGE_SECONDS": ConfigDefinition(
            key="PREDICTION_MAX_AGE_SECONDS",
            services=("webapp", "bot", "webserver"),
            default="86400",
            description="כמה זמן נשמרים חיזויים ואירועים לפני ניקוי (ברירת מחדל 24 שעות)",
            category="predictive",
        ),
        "RECENT_ERRORS_BUFFER": ConfigDefinition(
            key="RECENT_ERRORS_BUFFER",
            services=("webapp", "bot", "webserver"),
            default="200",
            description="כמה שגיאות אחרונות נשמרות בזיכרון להצגה ב-ChatOps",
            category="observability",
        ),
        "REQUEST_CONTEXT_WINDOW_SECONDS": ConfigDefinition(
            key="REQUEST_CONTEXT_WINDOW_SECONDS",
            services=("webapp", "bot", "webserver"),
            default="900",
            description="חלון הזמן (שניות) שממנו נאסף הקשר הבקשות שמצורף להתראה (מינימום אפקטיבי 60)",
            category="observability",
        ),
        "SILENCES_MAX_ACTIVE": ConfigDefinition(
            key="SILENCES_MAX_ACTIVE",
            services=("webapp", "bot", "webserver"),
            default="50",
            description="מספר ההשתקות הפעילות המקסימלי לפני שיצירת חדשות נחסמת",
            category="alerts",
        ),
        "SILENCE_MAX_DAYS": ConfigDefinition(
            key="SILENCE_MAX_DAYS",
            services=("webapp", "bot", "webserver"),
            default="7",
            description="מגבלת הימים להשתקה בודדת שנוצרת דרך ChatOps",
            category="alerts",
        ),
        "SLACK_WEBHOOK_URL": ConfigDefinition(
            key="SLACK_WEBHOOK_URL",
            services=("webapp", "bot"),
            default="",
            description="כתובת Incoming Webhook של Slack לשליחת התראות. ריק = לא נשלחות התראות ל-Slack",
            category="alerts",
            sensitive=True,
        ),
        "GRAFANA_URL": ConfigDefinition(
            key="GRAFANA_URL",
            services=("webapp", "bot", "webserver"),
            default="",
            description="בסיס ה-URL של Grafana לכתיבת annotations ולקישורי חקירה. ריק = הפיצ'ר כבוי",
            category="observability",
        ),
        "GRAFANA_API_TOKEN": ConfigDefinition(
            key="GRAFANA_API_TOKEN",
            services=("webapp", "bot", "webserver"),
            default="",
            description="אסימון Bearer ל-Grafana להוספת annotations דרך ה-API",
            category="observability",
            sensitive=True,
        ),
        "PROM_RATE_WINDOW": ConfigDefinition(
            key="PROM_RATE_WINDOW",
            services=("webapp",),
            default="",
            description="שם חלופי ל-PROMETHEUS_RATE_WINDOW; נקרא רק כשהראשון אינו מוגדר",
            category="observability",
        ),
        "RULES_VERBOSE_LOGGING": ConfigDefinition(
            key="RULES_VERBOSE_LOGGING",
            services=("webapp",),
            default="",
            description="1/true מרחיב את הלוגים של מנוע החוקים (כל התאמה וכל דילוג)",
            category="logging",
        ),
        # --- זהות השירות והגרסה (חלקם מוזרקים אוטומטית ע\"י Render) ---
        "OTEL_SERVICE_NAME": ConfigDefinition(
            key="OTEL_SERVICE_NAME",
            services=("webapp", "bot", "webserver"),
            default="",
            description="שם השירות ב-OpenTelemetry. ריק = שם קבוע לכל שירות (למשל codebot-webapp)",
            category="observability",
        ),
        "SERVICE_VERSION": ConfigDefinition(
            key="SERVICE_VERSION",
            services=("webapp", "bot", "webserver"),
            default="",
            description="גרסת השירות לטלמטריה. ריק = RENDER_GIT_COMMIT",
            category="observability",
        ),
        "RENDER_GIT_COMMIT": ConfigDefinition(
            key="RENDER_GIT_COMMIT",
            services=("webapp", "bot", "webserver"),
            default="",
            description="ה-SHA של הקומיט שנפרס. מוזרק אוטומטית על ידי Render ואין להגדיר אותו ידנית",
            category="environment",
        ),
        "SOURCE_VERSION": ConfigDefinition(
            key="SOURCE_VERSION",
            services=("webapp",),
            default="",
            description="מקור גיבוי לזיהוי הגרסה כשאין RENDER_GIT_COMMIT",
            category="environment",
        ),
        "HEROKU_SLUG_COMMIT": ConfigDefinition(
            key="HEROKU_SLUG_COMMIT",
            services=("webapp",),
            default="",
            description="מקור גיבוי נוסף לזיהוי הגרסה (תאימות לפריסות Heroku)",
            category="environment",
        ),
        # --- הוובאפ: מצב הרצה, Push ומטמון מקומי ---
        "FLASK_DEBUG": ConfigDefinition(
            key="FLASK_DEBUG",
            services=("webapp",),
            default="",
            description="1/true מדליק מצב דיבוג של Flask. אין להפעיל בפרודקשן",
            category="dev",
        ),
        "FLASK_ENV": ConfigDefinition(
            key="FLASK_ENV",
            services=("webapp",),
            default="",
            description="סביבת Flask (development/production). משפיע יחד עם FLASK_DEBUG על התנהגות הפיתוח",
            category="dev",
        ),
        "WEBAPP_DEV_HOST": ConfigDefinition(
            key="WEBAPP_DEV_HOST",
            services=("webapp",),
            default="",
            description=(
                "כתובת ההאזנה של שרת הפיתוח בהרצה ישירה של webapp/app.py (python app.py). ריק = 127.0.0.1; "
                "0.0.0.0 פותח אותו לרשת, כולל הדיבאגר של Werkzeug כש-DEBUG=true. בגוניקורן אינו נקרא"
            ),
            category="dev",
        ),
        "PUSH_LEGACY_SCAN_ENABLED": ConfigDefinition(
            key="PUSH_LEGACY_SCAN_ENABLED",
            services=("webapp",),
            default="",
            description="1/true מחזיר את סריקת המנויים הישנים ב-Web Push (יקר; כבוי כברירת מחדל)",
            category="push",
        ),
        "PUSH_LEGACY_SCAN_CHECK_TTL_SECONDS": ConfigDefinition(
            key="PUSH_LEGACY_SCAN_CHECK_TTL_SECONDS",
            services=("webapp",),
            default="600",
            description="כמה שניות נשמרת תוצאת בדיקת הסריקה הישנה לפני בדיקה חוזרת",
            category="push",
        ),
        "PUSH_SENDER_LOCK_FILE": ConfigDefinition(
            key="PUSH_SENDER_LOCK_FILE",
            services=("webapp",),
            default="/tmp/codebot-push-sender.lock",
            description="קובץ הנעילה שמונע משני תהליכים לשלוח את אותה התראת Push",
            category="push",
        ),
        "WORKER_VAPID_PUBLIC_KEY": ConfigDefinition(
            key="WORKER_VAPID_PUBLIC_KEY",
            services=("webapp",),
            default="",
            description="מפתח VAPID ציבורי של ה-Worker (Sidecar) לשליחת Push; הוובאפ קורא אותו כדי לחשוף אותו ללקוח",
            category="push",
        ),
        "WORKER_VAPID_PRIVATE_KEY": ConfigDefinition(
            key="WORKER_VAPID_PRIVATE_KEY",
            services=("webapp",),
            default="",
            description="מפתח VAPID פרטי של ה-Worker (Sidecar) לשליחת Push; משמש רק כששני מפתחות ה-WORKER מוגדרים",
            category="push",
            sensitive=True,
        ),
        "LOCAL_CACHE_MAX_ENTRIES": ConfigDefinition(
            key="LOCAL_CACHE_MAX_ENTRIES",
            services=("webapp", "bot"),
            default="2000",
            description="מספר הרשומות המקסימלי במטמון המקומי שבתוך התהליך (לא Redis)",
            category="cache",
        ),
        "COLLECTIONS_GET_ITEMS_SLOW_MS": ConfigDefinition(
            key="COLLECTIONS_GET_ITEMS_SLOW_MS",
            services=("webapp", "bot"),
            default="",
            description="סף (מילישניות) שמעליו שליפת פריטי אוסף נרשמת כשאילתה איטית. ריק = אין רישום",
            category="performance",
        ),
        "TOKEN_ENC_KEY": ConfigDefinition(
            key="TOKEN_ENC_KEY",
            services=("webapp", "bot", "webserver"),
            default="",
            description="מפתח Fernet (Base64) להצפנת טוקנים רגישים במסד",
            category="security",
            sensitive=True,
        ),
        "CODEBOT_DISABLE_GEVENT_PATCH": ConfigDefinition(
            key="CODEBOT_DISABLE_GEVENT_PATCH",
            services=("bot",),
            default="",
            description="1/true מכבה את ה-monkey patch של gevent בעליית הבוט. נקרא לפני כל ייבוא אחר ב-main.py; לבדיקות בלבד",
            category="dev",
        ),
        "SPHINX_MOCK_IMPORTS": ConfigDefinition(
            key="SPHINX_MOCK_IMPORTS",
            services=("webapp",),
            default="",
            description="1/true מדלג על חיבור למונגו, לשימוש בבניית התיעוד. אין להגדיר בפרודקשן",
            category="dev",
        ),
        # --- שירות ה-webserver ---
        "WEBHOOK_SECRET": ConfigDefinition(
            key="WEBHOOK_SECRET",
            services=("webserver",),
            default="",
            description="שם חלופי ל-SENTRY_WEBHOOK_SECRET; נקרא רק כשהראשון אינו מוגדר",
            category="webserver",
            sensitive=True,
        ),
        "WEB_HOST": ConfigDefinition(
            key="WEB_HOST",
            services=("webserver",),
            default="",
            description="כתובת ההאזנה בהרצה ישירה של services/webserver.py. ריק = HOST ואז 0.0.0.0. אינו נקרא בייבוא רגיל",
            category="webserver",
        ),
        "HOST": ConfigDefinition(
            key="HOST",
            services=("webserver",),
            default="",
            description="שם חלופי ל-WEB_HOST; נקרא רק כשהראשון אינו מוגדר",
            category="webserver",
        ),
        "WEB_PORT": ConfigDefinition(
            key="WEB_PORT",
            services=("webserver",),
            default="",
            description="פורט ההאזנה בהרצה ישירה של services/webserver.py. נקרא רק אם PORT אינו מוגדר; בהיעדר שניהם 10000",
            category="webserver",
        ),
        # --- סקריפטים ידניים ---
        "MONGO_URI": ConfigDefinition(
            key="MONGO_URI",
            services=("scripts",),
            default="",
            description="חיבור מונגו לסקריפט ההתקנה של הסימניות (setup_bookmarks.py) בלבד",
            category="database",
            sensitive=True,
        ),
        "MONGO_DB_NAME": ConfigDefinition(
            key="MONGO_DB_NAME",
            services=("scripts",),
            default="",
            description="שם מסד הנתונים לסקריפט ההתקנה של הסימניות (setup_bookmarks.py) בלבד",
            category="database",
        ),
        "ALLOW_SEED_NON_LOCAL": ConfigDefinition(
            key="ALLOW_SEED_NON_LOCAL",
            services=("scripts",),
            default="",
            description="1/true מתיר ל-scripts/dev_seed.py לרוץ מול מונגו שאינו לוקאלי. מסוכן: הסקריפט כותב נתוני דמה",
            category="dev",
        ),
        "REDIS_URL": ConfigDefinition(
            key="REDIS_URL",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description=(
                "כתובת Redis. **שני צרכנים נפרדים, משתנה אחד.** (1) הקאש: "
                "בלעדיה הוא מושבת לגמרי בשירות, ושאר הגדרות ה-Redis "
                "וה-Cache לא משפיעות על כלום. (2) ב-WebApp בלבד — גם "
                "אחסון ה-rate limiter; בלעדיה הוא נופל ל-memory://, "
                "כלומר המונים נספרים לכל gunicorn worker בנפרד "
                "ומתאפסים בכל דיפלוי"
            ),
            category="cache",
            sensitive=True,
        ),
        "REDIS_MAX_CONNECTIONS": ConfigDefinition(
            key="REDIS_MAX_CONNECTIONS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="50",
            description="מספר חיבורים מקסימלי ל-Redis",
            category="cache",
        ),
        "REDIS_CONNECT_TIMEOUT": ConfigDefinition(
            key="REDIS_CONNECT_TIMEOUT",
            services=("webapp", "bot", "mcp", "webserver"),
            default=lambda: _redis_timeout_default(0),
            description="טיימאאוט התחברות ל-Redis (שניות). לא מוגדר ו-SAFE_MODE דולק ⇒ 1",
            category="cache",
        ),
        "REDIS_SOCKET_TIMEOUT": ConfigDefinition(
            key="REDIS_SOCKET_TIMEOUT",
            services=("webapp", "bot", "mcp", "webserver"),
            default=lambda: _redis_timeout_default(1),
            description="טיימאאוט סוקט Redis (שניות). לא מוגדר ו-SAFE_MODE דולק ⇒ 1",
            category="cache",
        ),
        "CACHE_ENABLED": ConfigDefinition(
            key="CACHE_ENABLED",
            services=("webapp", "bot", "mcp", "webserver"),
            default="true",
            description=(
                "הפעלת קאשינג גלובלי. דורש REDIS_URL; false מכבה את הקאש "
                "בלי למחוק את הכתובת"
            ),
            category="cache",
        ),
        "CACHE_CLEAR_BUDGET_SECONDS": ConfigDefinition(
            key="CACHE_CLEAR_BUDGET_SECONDS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="5",
            description="תקציב זמן לניקוי קאש (שניות)",
            category="cache",
        ),
        "CACHE_DELETE_PATTERN_BUDGET_SECONDS": ConfigDefinition(
            key="CACHE_DELETE_PATTERN_BUDGET_SECONDS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="5",
            description="תקציב זמן למחיקת תבנית מפתחות בקאש (שניות) – SCAN+DEL, למניעת תקיעה ב-Redis גדול",
            category="cache",
        ),
        # --- תחזוקת קאש וחימום קאש: הג'ובים cache_maintenance ו-cache_warming ב-main.py ---
        "CACHE_MAINT_INTERVAL_SECS": ConfigDefinition(
            key="CACHE_MAINT_INTERVAL_SECS",
            services=("bot",),
            default="600",
            description="מרווח בין ריצות תחזוקת הקאש (שניות); נאכף מינימום של 60",
            category="cache",
        ),
        "CACHE_MAINT_FIRST_SECS": ConfigDefinition(
            key="CACHE_MAINT_FIRST_SECS",
            services=("bot",),
            default="30",
            description="דיליי לפני ריצת תחזוקת הקאש הראשונה אחרי עליית הבוט (שניות)",
            category="cache",
        ),
        "CACHE_MAINT_MAX_SCAN": ConfigDefinition(
            key="CACHE_MAINT_MAX_SCAN",
            services=("bot",),
            default="1000",
            description="מספר מפתחות מקסימלי לסריקה בניקוי מפתחות שפג תוקפם (clear_stale)",
            category="cache",
        ),
        "CACHE_MAINT_TTL_THRESHOLD": ConfigDefinition(
            key="CACHE_MAINT_TTL_THRESHOLD",
            services=("bot",),
            default="60",
            description="TTL (בשניות) שמתחתיו מפתח נחשב \"על סף פקיעה\" ומנוקה בתחזוקה העדינה",
            category="cache",
        ),
        "CACHE_WARMING_ENABLED": ConfigDefinition(
            key="CACHE_WARMING_ENABLED",
            services=("bot",),
            default="true",
            description="הפעלת חימום הקאש המתוזמן (טעינה מראש של נתונים נפוצים)",
            category="cache",
        ),
        "CACHE_WARMING_INTERVAL_SECS": ConfigDefinition(
            key="CACHE_WARMING_INTERVAL_SECS",
            services=("bot",),
            default="900",
            description="מרווח בין ריצות חימום הקאש (שניות)",
            category="cache",
        ),
        "CACHE_WARMING_FIRST_SECS": ConfigDefinition(
            key="CACHE_WARMING_FIRST_SECS",
            services=("bot",),
            default="45",
            description="דיליי לפני ריצת חימום הקאש הראשונה אחרי עליית הבוט (שניות)",
            category="cache",
        ),
        "CACHE_WARMING_BUDGET_SECONDS": ConfigDefinition(
            key="CACHE_WARMING_BUDGET_SECONDS",
            services=("bot",),
            default="5.0",
            description="תקציב הזמן המרבי ללולאת חימום הקאש (שניות), כדי שלא תעכב את שאר הג'ובים",
            category="cache",
        ),
        "DISABLE_CACHE_MAINTENANCE": ConfigDefinition(
            key="DISABLE_CACHE_MAINTENANCE",
            services=("webapp", "bot", "mcp", "webserver"),
            default="false",
            description="השבתת תחזוקת קאש אוטומטית",
            category="cache",
        ),
        "PORT": ConfigDefinition(
            key="PORT",
            services=("webapp", "bot", "mcp", "webserver"),
            default="5000",
            description="פורט השרת (Render/Heroku)",
            category="webserver",
        ),
        "SECRET_KEY": ConfigDefinition(
            key="SECRET_KEY",
            services=("webapp", "bot", "mcp", "webserver"),
            default="dev-secret-key-change-in-production",
            description=(
                "מפתח סודי לסשנים ו-CSRF. במצב OAuth של ה-MCP: חותם את זהות המשתמש בין "
                "הוובאפ ל-MCP — חייב ערך אקראי חזק וזהה בשני השירותים (לא ברירת המחדל)."
            ),
            category="webserver",
            sensitive=True,
            required=True,
        ),
        "WEBAPP_LOGIN_SECRET": ConfigDefinition(
            key="WEBAPP_LOGIN_SECRET",
            services=("webapp", "bot", "webserver"),
            default="",
            description="מפתח סודי נוסף ל-login",
            category="webserver",
            sensitive=True,
        ),
        "DEBUG": ConfigDefinition(
            key="DEBUG",
            services=("webapp", "bot", "mcp", "webserver"),
            default="false",
            description="מצב דיבאג (true/false)",
            category="webserver",
        ),
        "WEBAPP_URL": ConfigDefinition(
            key="WEBAPP_URL",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description=(
                "הכתובת הציבורית של ה-WebApp — המקור היחיד לכל קישור אליו (הקורא היחיד: webapp_url.py). "
                "בלי ברירת מחדל: חסרה או פגומה — אין קישורים ל-WebApp, שורת ERROR בעלייה, וסימון ב-/health "
                "(בשירות ה-MCP: מצב PAT בלבד, וסימון ב-/healthz). הפורמט: https://<host> בלי נתיב ובלי / בסוף. "
                "בוובאפ, בלעדיה, קישורים נבנים מהכתובת שהבקשה הגיעה אליה."
            ),
            category="webserver",
            required=True,
        ),
        "WEBAPP_LEGACY_HOSTS": ConfigDefinition(
            key="WEBAPP_LEGACY_HOSTS",
            default="",
            description=(
                "כתובות קודמות של ה-WebApp (מארח בלבד, מופרדות בפסיקים). דף שנפתח בהן ב-GET או HEAD מופנה לאותו נתיב "
                "ב-WEBAPP_URL; נתיבי /api/, ‏/sw.js ובדיקות התקינות לא מופנים (webapp/legacy_host_redirect.py). ריק = אין "
                "הפניה; פגום = אין הפניה, ERROR בעלייה וסימון ב-/health."
            ),
            category="webserver",
        ),
        "WEBAPP_LEGACY_REDIRECT_PERMANENT": ConfigDefinition(
            key="WEBAPP_LEGACY_REDIRECT_PERMANENT",
            default="false",
            description=(
                "קוד ההפניה מ-WEBAPP_LEGACY_HOSTS: true מחזיר 301, ריק או false מחזיר 302. ערך אחר מכבה את ההפניה. "
                "מתחילים ב-302 ועוברים ל-301 אחרי שהמעבר אומת."
            ),
            category="webserver",
        ),

        # --- MCP Server (Claude integration) ---
        "MCP_SERVER_URL": ConfigDefinition(
            key="MCP_SERVER_URL",
            services=("webapp", "bot", "mcp"),
            default="",
            description=(
                "ה-URL הציבורי (https) של שירות ה-MCP. בבוט: בניית פקודת /connect_claude. "
                "בשירות ה-MCP: issuer של OAuth (מדליק מצב OAuth יחד עם WEBAPP_URL), "
                "וה-host בפקודת ההעלאה שתיאורי הכלים מציגים (PUT /api/agent/upload; "
                "בלעדיו, או כשאינו כתובת http/https נקייה — <mcp-host>, והמקרה השני עם WARNING בעלייה). "
                "בוובאפ: שער open-redirect ב-/oauth/identify, והכתובת שמוצגת בהגדרות בסעיף "
                "\"חיבור סוכן AI\" (הערך ואחריו MCP_ENDPOINT_PATH; בלעדיו, או כשאינו כתובת http/https נקייה — "
                "הסעיף מוצג בלי שורת הכתובת, והמקרה השני עם WARNING)."
            ),
            category="mcp",
        ),
        "MCP_SERVER_NAME": ConfigDefinition(
            key="MCP_SERVER_NAME",
            services=("mcp",),
            default="CodeKeeper",
            description="שם התצוגה של שרת ה-MCP (שם ה-Connector שמוצג ללקוח).",
            category="mcp",
        ),
        "MCP_DOCS_REPO": ConfigDefinition(
            key="MCP_DOCS_REPO",
            default="CodeBot",
            description=(
                "רשימת הריפואים המותרים (CSV allowlist) שכלי codekeeper_docs_get_section הציבורי "
                "רשאי לקרוא מהם קובצי תיעוד — RST או Markdown, לפי מדיניות הנתיבים של כל ריפו "
                "ב-mcp_server/docs_handlers.py. גבול אבטחה — repo שאינו ברשימה נדחה, וריפו שברשימה "
                "ואין לו מדיניות נדחה ב-repo_not_configured. הכניסה הראשונה היא ברירת המחדל ולכן "
                "קובעת גם את הפורמט. ברירת מחדל: CodeBot."
            ),
            category="mcp",
            services=("mcp",),
        ),
        "MCP_ALLOWED_HOSTS": ConfigDefinition(
            key="MCP_ALLOWED_HOSTS",
            services=("mcp",),
            default="",
            description="Host מותרים לשרת ה-MCP (CSV, תומך wildcard). ריק = הגנת DNS-rebinding כבויה (מתאים לשרת ציבורי מוגן-טוקן).",
            category="mcp",
        ),
        "MCP_ALLOWED_ORIGINS": ConfigDefinition(
            key="MCP_ALLOWED_ORIGINS",
            services=("mcp",),
            default="",
            description="Origin מותרים לשרת ה-MCP (CSV). רלוונטי רק כשמפעילים הגנה דרך MCP_ALLOWED_HOSTS.",
            category="mcp",
        ),
        "MCP_REPO_DENYLIST_EXTRA": ConfigDefinition(
            key="MCP_REPO_DENYLIST_EXTRA",
            services=("mcp",),
            default="",
            description=(
                "תבניות glob נוספות (CSV) ל-denylist הסודות של כלי דפדפן הריפו ב-MCP, "
                "מעל רשימת הבסיס המובנית (.env*, *.pem, id_rsa* וכו')."
            ),
            category="mcp",
        ),
        "MCP_REPO_AUTOSYNC": ConfigDefinition(
            key="MCP_REPO_AUTOSYNC",
            services=("mcp",),
            default="1",
            description=(
                "רענון אוטומטי של ה-mirrors המקומיים בשירות ה-MCP (thread רקע): "
                "שכפול ריפו חסר מ-repo_metadata.repo_url ו-fetch כשה-SHA ב-Mongo שונה מהמקומי. 0 מכבה."
            ),
            category="mcp",
        ),
        "MCP_REPO_AUTOSYNC_INTERVAL": ConfigDefinition(
            key="MCP_REPO_AUTOSYNC_INTERVAL",
            services=("mcp",),
            default="300",
            description="מרווח בשניות בין מעברי ה-autosync של דפדפן הריפו ב-MCP (מינימום 30).",
            category="mcp",
        ),
        "MCP_MAX_REQUEST_BYTES": ConfigDefinition(
            key="MCP_MAX_REQUEST_BYTES",
            services=("mcp",),
            default="1048576",
            description=(
                "תקרת גודל (בתים) לגוף בקשה לשרת ה-MCP, לכל הכלים; גוף גדול יותר נדחה ב-413 "
                "body_too_large לפני שמפוענח. מינימום 65536; ערך פגום — ברירת המחדל."
            ),
            category="mcp",
        ),
        "MCP_RATE_LIMIT_PER_MINUTE": ConfigDefinition(
            key="MCP_RATE_LIMIT_PER_MINUTE",
            services=("mcp",),
            default="40",
            description=(
                "קריאות כלים לזהות אחת בדקה בשרת ה-MCP; קריאה מעבר לזה מחזירה rate_limited עם "
                "retry_after_seconds. 0 מכבה במפורש (נרשם WARNING בעלייה); /healthz אינו נספר."
            ),
            category="mcp",
        ),
        "POSTHOG_PROJECT_TOKEN": ConfigDefinition(
            key="POSTHOG_PROJECT_TOKEN",
            services=("mcp",),
            default="",
            description=(
                "טוקן הפרויקט ב-PostHog (phc_...) למדידת השימוש בשרת ה-MCP. ריק — "
                "המדידה כבויה והשרת עולה רגיל (בסביבת פיתוח העלייה נכשלת ברעש)."
            ),
            category="mcp",
            sensitive=True,
        ),
        "POSTHOG_HOST": ConfigDefinition(
            key="POSTHOG_HOST",
            services=("mcp", "webapp"),
            default="",
            description=(
                "כתובת PostHog. הערך שונה בין השירותים ואינו ניתן להעתקה ביניהם: "
                "ב-MCP זו כתובת שליחת האירועים (https://us.i.posthog.com ל-US Cloud, "
                "https://eu.i.posthog.com ל-EU), ובוובאפ זו כתובת קריאת הנתונים "
                "(https://us.posthog.com) עבור /admin/mcp. הערך המוצג כאן הוא של "
                "הוובאפ בלבד. חסר בוובאפ — העמוד מציג שגיאת קונפיגורציה ואינו נופל "
                "לברירת מחדל."
            ),
            category="mcp",
        ),
        "POSTHOG_PERSONAL_API_KEY": ConfigDefinition(
            key="POSTHOG_PERSONAL_API_KEY",
            services=("webapp",),
            default="",
            description=(
                "מפתח אישי של PostHog (phx_...) לקריאת נתוני ה-MCP analytics במסך "
                "/admin/mcp. דורש את ה-scope endpoint:read. ריק — העמוד מציג הודעה "
                "שהמדידה אינה מוגדרת. אינו מחליף את POSTHOG_PROJECT_TOKEN, שהוא "
                "מפתח כתיבה של שירות אחר."
            ),
            category="mcp",
            sensitive=True,
        ),
        "POSTHOG_PROJECT_ID": ConfigDefinition(
            key="POSTHOG_PROJECT_ID",
            services=("webapp",),
            default="",
            description=(
                "מזהה הפרויקט המספרי ב-PostHog, לבניית נתיב ה-API של /admin/mcp. "
                "מופיע בכתובת של הפרויקט בממשק PostHog. ספרות בלבד — ערך אחר "
                "נדחה לפני שנשלחת בקשה, כי הוא נכנס לנתיב הכתובת שנרשמת ל-span."
            ),
            category="mcp",
        ),

        # --- Repo Sync Engine (Git Mirror) ---
        "REPO_NAME": ConfigDefinition(
            key="REPO_NAME",
            services=("webapp", "bot"),
            default="CodeBot",
            description="שם ריפו לוגי לשימוש ב-Repo Sync (מפתח ל-mirror בדיסק ול-metadata ב-DB).",
            category="repo_sync",
        ),
        "REPO_MIRROR_PATH": ConfigDefinition(
            key="REPO_MIRROR_PATH",
            services=("webapp", "bot", "mcp", "webserver"),
            default="/var/data/repos",
            description="נתיב בסיסי בדיסק לשמירת Bare Mirror של הריפו (Repo Sync Engine).",
            category="repo_sync",
        ),
        "WEBAPP_REPO_AUTOFILL": ConfigDefinition(
            key="WEBAPP_REPO_AUTOFILL",
            services=("webapp",),
            default="1",
            description=(
                "מילוי ה-mirrors החסרים בדיסק של הוובאפ בעלייה: משכפל כל ריפו שיש לו רשומה ב-repo_metadata ואין לו "
                "mirror, בלי לכתוב למסד, וה-worker של הסנכרון מחכה לו לפני שהוא תופס ג'ובים. 0 מכבה."
            ),
            category="repo_sync",
        ),
        "WEBAPP_SYNC_WORKER": ConfigDefinition(
            key="WEBAPP_SYNC_WORKER",
            services=("webapp",),
            default="1",
            description=(
                "ה-worker שתופס ומריץ את ג'ובי הסנכרון של הריפואים בשירות הזה, ועולה עם הוובאפ. 0 מכבה: "
                "הג'ובים נשארים pending עד ששירות אחר על אותו מסד תופס אותם. לזמן מעבר בין שני שירותים, בשירות שיוצא."
            ),
            category="repo_sync",
        ),
        "GITHUB_WEBHOOK_SECRET": ConfigDefinition(
            key="GITHUB_WEBHOOK_SECRET",
            services=("webapp", "bot"),
            default="",
            description="סוד לאימות GitHub Webhook (HMAC SHA256) עבור POST /api/webhooks/github (Repo Sync).",
            category="repo_sync",
            sensitive=True,
        ),
        "GITHUB_TOKEN": ConfigDefinition(
            key="GITHUB_TOKEN",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="טוקן GitHub לשימוש בפעולות API וגם לאימות clone/fetch של Repo Sync בריפו פרטי (אם רלוונטי).",
            category="repo_sync",
            sensitive=True,
        ),
        "GITHUB_TOKENS": ConfigDefinition(
            key="GITHUB_TOKENS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description=(
                "מיפוי בעלים(owner/org)→טוקן לסנכרון ריפואים ממספר ארגונים, כשטוקן יחיד לא מכסה את כולם. "
                "פורמט JSON: {\"Org\": \"ghp_...\"} או פשוט: Org1=ghp_...,Org2=github_pat_.... "
                "נבחר לפי הבעלים של הריפו; אם אין התאמה נופלים ל-GITHUB_TOKEN."
            ),
            category="repo_sync",
            sensitive=True,
        ),
        "BOT_JOBS_API_BASE_URL": ConfigDefinition(
            key="BOT_JOBS_API_BASE_URL",
            services=("webapp", "bot"),
            default="",
            description="בסיס URL ל-API הפנימי של הבוט עבור Trigger של Jobs ממסך המוניטור (WebApp -> Bot).",
            category="jobs_monitor",
        ),
        "BOT_API_BASE_URL": ConfigDefinition(
            key="BOT_API_BASE_URL",
            services=("webapp", "bot"),
            default="",
            description="Alias/תאימות לאחור ל-BOT_JOBS_API_BASE_URL (נבדק רק אם BOT_JOBS_API_BASE_URL ריק).",
            category="jobs_monitor",
        ),
        "WEBAPP_ENABLE_WARMUP": ConfigDefinition(
            key="WEBAPP_ENABLE_WARMUP",
            default="1",
            description="הפעלת שלב warmup אוטומטי אחרי עליית Gunicorn (1/0)",
            category="warmup",
        ),
        "WEBAPP_WARMUP_URL": ConfigDefinition(
            key="WEBAPP_WARMUP_URL",
            default="http://127.0.0.1:$PORT/healthz",
            description="יעד curl לבדיקת הבריאות הראשונית",
            category="warmup",
        ),
        "WEBAPP_WARMUP_MAX_ATTEMPTS": ConfigDefinition(
            key="WEBAPP_WARMUP_MAX_ATTEMPTS",
            default="15",
            description="מספר ניסיונות curl עבור בדיקת הבריאות",
            category="warmup",
        ),
        "WEBAPP_WARMUP_DELAY_SECONDS": ConfigDefinition(
            key="WEBAPP_WARMUP_DELAY_SECONDS",
            default="2",
            description="השהיה בין ניסיונות ה-warmup הראשיים (שניות)",
            category="warmup",
        ),
        "WEBAPP_WSGI_APP": ConfigDefinition(
            key="WEBAPP_WSGI_APP",
            default="webapp.app:app",
            description=(
                "היעד ש-Gunicorn טוען ב-scripts/start_webapp.sh, מתוך webapp/ ועם --pythonpath לשורש הריפו. "
                "חייב לטעון את webapp/app.py בשם webapp.app — app:app נעצר בעלייה בשגיאה"
            ),
            category="warmup",
        ),
        "WEB_CONCURRENCY": ConfigDefinition(
            key="WEB_CONCURRENCY",
            services=("webapp", "bot"),
            default="1",
            description="מספר ה-workers של Gunicorn ב-WebApp; אם מוגדר, גובר על ברירת המחדל ומקטין queue_delay תחת עומס",
            category="gunicorn",
        ),
        "WEBAPP_GUNICORN_WORKERS": ConfigDefinition(
            key="WEBAPP_GUNICORN_WORKERS",
            default="1",
            description="מספר ה-workers של Gunicorn (חלופה ל-WEB_CONCURRENCY)",
            category="gunicorn",
        ),
        "WEBAPP_GUNICORN_THREADS": ConfigDefinition(
            key="WEBAPP_GUNICORN_THREADS",
            default="4",
            description="מספר Threads לכל worker כאשר משתמשים ב-gthread (לא רלוונטי ל-gevent)",
            category="gunicorn",
        ),
        "WEBAPP_GUNICORN_WORKER_CLASS": ConfigDefinition(
            key="WEBAPP_GUNICORN_WORKER_CLASS",
            default="gevent",
            description="Worker class של Gunicorn",
            category="gunicorn",
        ),
        "WEBAPP_GUNICORN_WORKER_CONNECTIONS": ConfigDefinition(
            key="WEBAPP_GUNICORN_WORKER_CONNECTIONS",
            default="100",
            description="מספר חיבורים מקסימלי ל-worker כאשר משתמשים ב-gevent",
            category="gunicorn",
        ),
        "WEBAPP_GUNICORN_TIMEOUT": ConfigDefinition(
            key="WEBAPP_GUNICORN_TIMEOUT",
            default="180",
            description="Timeout (שניות) לבקשה ב-Gunicorn",
            category="gunicorn",
        ),
        "WEBAPP_GUNICORN_GRACEFUL_TIMEOUT": ConfigDefinition(
            key="WEBAPP_GUNICORN_GRACEFUL_TIMEOUT",
            default="180",
            description="graceful-timeout (שניות) לסגירה נקייה של worker ב-Gunicorn",
            category="gunicorn",
        ),
        "WEBAPP_GUNICORN_KEEPALIVE": ConfigDefinition(
            key="WEBAPP_GUNICORN_KEEPALIVE",
            default="2",
            description="keep-alive (שניות) לחיבורים ב-Gunicorn",
            category="gunicorn",
        ),
        "AIOHTTP_POOL_LIMIT": ConfigDefinition(
            key="AIOHTTP_POOL_LIMIT",
            services=("webapp", "bot", "mcp", "webserver"),
            default="50",
            description="מגבלת חיבורים ב-TCPConnector של aiohttp",
            category="http",
        ),
        "AIOHTTP_TIMEOUT_TOTAL": ConfigDefinition(
            key="AIOHTTP_TIMEOUT_TOTAL",
            services=("webapp", "bot", "mcp", "webserver"),
            default="10",
            description="טיימאאוט כולל ל-aiohttp (שניות)",
            category="http",
        ),
        "AIOHTTP_LIMIT_PER_HOST": ConfigDefinition(
            key="AIOHTTP_LIMIT_PER_HOST",
            services=("webapp", "bot", "mcp", "webserver"),
            default="25",
            description="מגבלת חיבורים לכל host",
            category="http",
        ),
        "REQUESTS_POOL_CONNECTIONS": ConfigDefinition(
            key="REQUESTS_POOL_CONNECTIONS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="20",
            description="חיבורי פול עבור requests",
            category="http",
        ),
        "REQUESTS_POOL_MAXSIZE": ConfigDefinition(
            key="REQUESTS_POOL_MAXSIZE",
            services=("webapp", "bot", "mcp", "webserver"),
            default="100",
            description="גודל מקסימלי לפול requests",
            category="http",
        ),
        "REQUESTS_TIMEOUT": ConfigDefinition(
            key="REQUESTS_TIMEOUT",
            services=("webapp", "bot", "mcp", "webserver"),
            default="8.0",
            description="טיימאאוט ברירת מחדל ל-requests (שניות)",
            category="http",
        ),
        "REQUESTS_RETRIES": ConfigDefinition(
            key="REQUESTS_RETRIES",
            services=("webapp", "bot", "mcp", "webserver"),
            default="2",
            description="מספר ניסיונות חוזרים ב-requests",
            category="http",
        ),
        "REQUESTS_RETRY_BACKOFF": ConfigDefinition(
            key="REQUESTS_RETRY_BACKOFF",
            services=("webapp", "bot", "mcp", "webserver"),
            default="0.2",
            description="פקטור backoff בין ניסיונות",
            category="http",
        ),
        "PUSH_NOTIFICATIONS_ENABLED": ConfigDefinition(
            key="PUSH_NOTIFICATIONS_ENABLED",
            services=("webapp", "bot"),
            default="true",
            description="הפעלת התראות Push",
            category="push",
        ),
        "PUSH_LOCAL_TIMEOUT_SECONDS": ConfigDefinition(
            key="PUSH_LOCAL_TIMEOUT_SECONDS",
            services=("webapp",),
            default="10",
            description=(
                "תקרת זמן לקריאת pywebpush אחת (שניות). בלעדיה pywebpush ממתין "
                "בלי גבול, ושולח הפוש הוא חוט יחיד"
            ),
            category="push",
        ),
        "MCP_PUSH_NOTIFICATIONS_ENABLED": ConfigDefinition(
            key="MCP_PUSH_NOTIFICATIONS_ENABLED",
            services=("mcp",),
            default="true",
            description=(
                "רישום התראה על קובץ שנשמר דרך ה-MCP. נקרא בצד הכותב, ולכן כיבוי "
                "עוצר את הרישום ואינו מותיר תור שאיש אינו קורא"
            ),
            category="push",
        ),
        "VAPID_PUBLIC_KEY": ConfigDefinition(
            key="VAPID_PUBLIC_KEY",
            services=("webapp", "bot"),
            default="",
            description="מפתח VAPID ציבורי ל-Push",
            category="push",
            sensitive=True,
        ),
        "VAPID_PRIVATE_KEY": ConfigDefinition(
            key="VAPID_PRIVATE_KEY",
            services=("webapp", "bot"),
            default="",
            description="מפתח VAPID פרטי ל-Push",
            category="push",
            sensitive=True,
        ),
        "VAPID_SUB_EMAIL": ConfigDefinition(
            key="VAPID_SUB_EMAIL",
            services=("webapp", "bot"),
            default="",
            description="כתובת אימייל ל-VAPID",
            category="push",
        ),
        "SUPPORT_EMAIL": ConfigDefinition(
            key="SUPPORT_EMAIL",
            services=("webapp", "bot"),
            default="",
            description="כתובת אימייל תמיכה",
            category="push",
        ),
        "PUSH_REMOTE_DELIVERY_ENABLED": ConfigDefinition(
            key="PUSH_REMOTE_DELIVERY_ENABLED",
            services=("webapp", "bot"),
            default="false",
            description="הפעלת משלוח Push מרוחק",
            category="push",
        ),
        "PUSH_DELIVERY_URL": ConfigDefinition(
            key="PUSH_DELIVERY_URL",
            services=("webapp", "bot"),
            default="",
            description="כתובת URL למשלוח Push",
            category="push",
            sensitive=True,
        ),
        "PUSH_DELIVERY_TOKEN": ConfigDefinition(
            key="PUSH_DELIVERY_TOKEN",
            services=("webapp", "bot"),
            default="",
            description="טוקן אימות למשלוח Push",
            category="push",
            sensitive=True,
        ),
        "PUSH_DELIVERY_TIMEOUT_SECONDS": ConfigDefinition(
            key="PUSH_DELIVERY_TIMEOUT_SECONDS",
            services=("webapp", "bot"),
            default="3",
            description="טיימאאוט למשלוח Push (שניות)",
            category="push",
        ),
        "PUSH_DELIVERY_URGENCY": ConfigDefinition(
            key="PUSH_DELIVERY_URGENCY",
            services=("webapp", "bot"),
            default="high",
            description="רמת דחיפות ברירת מחדל ל-Push",
            category="push",
        ),
        "PUSH_SEND_INTERVAL_SECONDS": ConfigDefinition(
            key="PUSH_SEND_INTERVAL_SECONDS",
            services=("webapp", "bot"),
            default="60",
            description="מרווח שליחת Push (שניות)",
            category="push",
        ),
        "PUSH_CLAIM_TTL_SECONDS": ConfigDefinition(
            key="PUSH_CLAIM_TTL_SECONDS",
            services=("webapp", "bot"),
            default="60",
            description="TTL להחזקת Push (שניות)",
            category="push",
        ),
        "PASTEBIN_API_KEY": ConfigDefinition(
            key="PASTEBIN_API_KEY",
            services=("webapp", "bot", "webserver"),
            default="",
            description="מפתח API ל-Pastebin",
            category="external",
            sensitive=True,
        ),
        "SENTRY_DSN": ConfigDefinition(
            key="SENTRY_DSN",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="DSN ל-Sentry לניטור שגיאות",
            category="monitoring",
            sensitive=True,
        ),
        "SENTRY_DASHBOARD_URL": ConfigDefinition(
            key="SENTRY_DASHBOARD_URL",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="כתובת לוח הבקרה של Sentry",
            category="monitoring",
        ),
        "SENTRY_TRACES_SAMPLE_RATE": ConfigDefinition(
            key="SENTRY_TRACES_SAMPLE_RATE",
            services=("bot", "webserver"),
            default="0.1",
            description="שיעור דגימת Traces ב-Sentry",
            category="monitoring",
        ),
        "SENTRY_PROFILES_SAMPLE_RATE": ConfigDefinition(
            key="SENTRY_PROFILES_SAMPLE_RATE",
            services=("bot", "webserver"),
            default="0.1",
            description="שיעור דגימת Profiles ב-Sentry",
            category="monitoring",
        ),
        "SENTRY_WEBHOOK_SECRET": ConfigDefinition(
            key="SENTRY_WEBHOOK_SECRET",
            services=("webserver",),
            default="",
            description="סוד ל-Sentry Webhook",
            category="monitoring",
            sensitive=True,
        ),
        "SENTRY_WEBHOOK_DEDUP_WINDOW_SECONDS": ConfigDefinition(
            key="SENTRY_WEBHOOK_DEDUP_WINDOW_SECONDS",
            services=("webserver",),
            default="300",
            description="חלון dedup ל-Sentry Webhooks (שניות)",
            category="monitoring",
        ),
        # ── Sentry API + Polling ──
        # התיאורים מועתקים מ-docs/environment-variables.rst, שבו כולם כבר
        # מתועדים; ה-services נגזרו מסגור ה-import של כל נקודת כניסה.
        "SENTRY_AUTH_TOKEN": ConfigDefinition(
            key="SENTRY_AUTH_TOKEN",
            services=("bot",),
            default="",
            description="אסימון Bearer לקריאות API של Sentry (נדרש ל-ChatOps ולאינטגרציות)",
            category="monitoring",
        ),
        "SENTRY_API_URL": ConfigDefinition(
            key="SENTRY_API_URL",
            services=("bot",),
            default="https://sentry.io/api/0",
            description="בסיס ה-API של Sentry (רלוונטי ל-self-hosted)",
            category="monitoring",
        ),
        "SENTRY_ORG": ConfigDefinition(
            key="SENTRY_ORG",
            services=("webapp", "bot"),
            default="",
            description="ה-slug של הארגון ב-Sentry; משמש לבניית URLs ולקריאות API",
            category="monitoring",
        ),
        "SENTRY_ORG_SLUG": ConfigDefinition(
            key="SENTRY_ORG_SLUG",
            services=("webapp", "bot"),
            default="",
            description="חלופה ל-SENTRY_ORG — נקרא רק אם SENTRY_ORG ריק",
            category="monitoring",
        ),
        "SENTRY_PROJECT": ConfigDefinition(
            key="SENTRY_PROJECT",
            services=("bot",),
            default="",
            description="פרויקט ברירת מחדל לסינון Issues/Events",
            category="monitoring",
        ),
        "SENTRY_PROJECT_SLUG": ConfigDefinition(
            key="SENTRY_PROJECT_SLUG",
            services=("bot",),
            default="",
            description="חלופה ל-SENTRY_PROJECT — נקרא רק אם SENTRY_PROJECT ריק",
            category="monitoring",
        ),
        "SENTRY_PROJECT_URL": ConfigDefinition(
            key="SENTRY_PROJECT_URL",
            services=("webapp", "bot"),
            default="",
            description=(
                "URL ישיר לפרויקט ב-Sentry, כשאין Dashboard ארגוני. נקרא רק אם "
                "SENTRY_DASHBOARD_URL ריק"
            ),
            category="monitoring",
        ),
        "SENTRY_POLL_ENABLED": ConfigDefinition(
            key="SENTRY_POLL_ENABLED",
            services=("bot",),
            default="false",
            description=(
                "מפעיל Polling תקופתי ל-Sentry, כחלופה כשאין Webhook. הבוט מושך "
                "Issues אחרונים ומייצר internal_alerts מסוג sentry_issue"
            ),
            category="monitoring",
        ),
        "SENTRY_POLL_INTERVAL_SECS": ConfigDefinition(
            key="SENTRY_POLL_INTERVAL_SECS",
            services=("bot",),
            default="300",
            description="כל כמה שניות לבצע Polling ל-Sentry (מינימום 30)",
            category="monitoring",
        ),
        "SENTRY_POLL_FIRST_SECS": ConfigDefinition(
            key="SENTRY_POLL_FIRST_SECS",
            services=("bot",),
            default="20",
            description="השהיה בשניות לפני ריצת ה-Poll הראשונה אחרי עליית הבוט",
            category="monitoring",
        ),
        "SENTRY_POLL_LIMIT": ConfigDefinition(
            key="SENTRY_POLL_LIMIT",
            services=("bot",),
            default="10",
            description="כמה Issues למשוך בכל Poll (מינימום 1, מקסימום 100)",
            category="monitoring",
        ),
        "SENTRY_POLL_SEVERITY": ConfigDefinition(
            key="SENTRY_POLL_SEVERITY",
            services=("bot",),
            default="error",
            description=(
                "דרגת החומרה שתישלח כ-internal_alerts עבור Sentry Poll "
                "(info/warning/error/critical)"
            ),
            category="monitoring",
        ),
        "SENTRY_POLL_SEED_SILENT": ConfigDefinition(
            key="SENTRY_POLL_SEED_SILENT",
            services=("bot",),
            default="true",
            description=(
                "אם true — ההרצה הראשונה רק זורעת מצב ואינה שולחת התראות על Issues "
                "קיימים; רק פעילות חדשה בהמשך תייצר התראה"
            ),
            category="monitoring",
        ),
        "SENTRY_POLL_DEDUP_SECONDS": ConfigDefinition(
            key="SENTRY_POLL_DEDUP_SECONDS",
            services=("bot",),
            default="900",
            description="חלון דה-דופליקציה בשניות לכל Issue, כדי למנוע הצפה (0 מנטרל)",
            category="monitoring",
        ),
        "OTEL_EXPORTER_OTLP_ENDPOINT": ConfigDefinition(
            key="OTEL_EXPORTER_OTLP_ENDPOINT",
            services=("webapp", "bot", "webserver"),
            default="",
            description="Endpoint ל-OTLP Exporter",
            category="monitoring",
        ),
        "OTEL_EXPORTER_INSECURE": ConfigDefinition(
            key="OTEL_EXPORTER_INSECURE",
            services=("webapp", "bot", "webserver"),
            default="false",
            description="שימוש בחיבור לא מאובטח ל-OTLP",
            category="monitoring",
        ),
        "OBS_AI_EXPLAIN_TIMEOUT": ConfigDefinition(
            key="OBS_AI_EXPLAIN_TIMEOUT",
            services=("webapp", "bot", "mcp", "webserver"),
            default="10",
            description="טיימאאוט לבקשות AI (שניות)",
            category="ai",
        ),
        "OBS_AI_EXPLAIN_CACHE_TTL": ConfigDefinition(
            key="OBS_AI_EXPLAIN_CACHE_TTL",
            services=("webapp", "bot", "mcp", "webserver"),
            default="600",
            description="TTL לקאש הסברי AI (שניות)",
            category="ai",
        ),
        "LOG_LEVEL": ConfigDefinition(
            key="LOG_LEVEL",
            services=("webapp", "bot", "mcp", "webserver"),
            default="INFO",
            description="רמת הלוגים (DEBUG/INFO/WARNING/ERROR/CRITICAL או ערך מספרי כמו 10/20/30)",
            category="logging",
        ),
        "LOG_FORMAT": ConfigDefinition(
            key="LOG_FORMAT",
            services=("webapp", "bot", "mcp", "webserver"),
            default="json",
            description="פורמט הלוגים (json/console)",
            category="logging",
        ),
        "LOG_INFO_SAMPLE_RATE": ConfigDefinition(
            key="LOG_INFO_SAMPLE_RATE",
            services=("webapp", "bot", "mcp", "webserver"),
            default="1.0",
            description=(
                "שיעור דגימת לוגים ברמת INFO (0–1). אירוע שאף שורה שלו לא נשמרה ב-INFO_SAMPLE_WINDOW_SECONDS "
                "האחרונות נשמר בלי הגרלה, ו-0 מכבה את כל ה-INFO שאינו ב-allowlist"
            ),
            category="logging",
        ),
        "LOG_INFO_SAMPLE_ALLOWLIST": ConfigDefinition(
            key="LOG_INFO_SAMPLE_ALLOWLIST",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description=(
                "אירועים נוספים שלא יידגמו (מופרדים בפסיקים), בנוסף ל-INFO_SAMPLE_BUILTIN_ALLOWLIST "
                "שב-observability.py — המשתנה מוסיף עליה ואינו מחליף אותה"
            ),
            category="logging",
        ),
        "ALERT_QUICK_FIX_PATH": ConfigDefinition(
            key="ALERT_QUICK_FIX_PATH",
            services=("webapp", "bot", "mcp", "webserver"),
            default="config/alert_quick_fixes.json",
            description="נתיב לקובץ תיקונים מהירים",
            category="alerts",
        ),
        "ALERTMANAGER_WEBHOOK_SECRET": ConfigDefinition(
            key="ALERTMANAGER_WEBHOOK_SECRET",
            services=("webapp", "bot"),
            default="",
            description="סוד Webhook ל-Alertmanager",
            category="alerts",
            sensitive=True,
        ),
        "ALERTMANAGER_IP_ALLOWLIST": ConfigDefinition(
            key="ALERTMANAGER_IP_ALLOWLIST",
            services=("webapp", "bot"),
            default="",
            description="רשימת IP מותרים ל-Alertmanager",
            category="alerts",
        ),
        "ALLOWED_WEBHOOK_HOSTS": ConfigDefinition(
            key="ALLOWED_WEBHOOK_HOSTS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="Allowlist אופציונלי ליעדי webhook (Visual Rule Engine) לפי hostnames (CSV)",
            category="alerts",
        ),
        "ALLOWED_WEBHOOK_SUFFIXES": ConfigDefinition(
            key="ALLOWED_WEBHOOK_SUFFIXES",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="Allowlist אופציונלי ליעדי webhook (Visual Rule Engine) לפי סיומות דומיין (CSV, למשל .example.com)",
            category="alerts",
        ),
        "OBSERVABILITY_RUNBOOK_PATH": ConfigDefinition(
            key="OBSERVABILITY_RUNBOOK_PATH",
            services=("webapp", "bot", "mcp", "webserver"),
            default="config/observability_runbooks.yml",
            description="נתיב לקובץ Runbooks",
            category="observability",
        ),
        "ALERT_TAGS_COLLECTION": ConfigDefinition(
            key="ALERT_TAGS_COLLECTION",
            services=("webapp", "bot", "mcp", "webserver"),
            default="alert_tags",
            description="שם ה-Collection לתגיות התראות (Manual Alert Tagging) ב-Observability",
            category="observability",
        ),
        "ALERT_TAGS_DB_DISABLED": ConfigDefinition(
            key="ALERT_TAGS_DB_DISABLED",
            services=("webapp", "bot", "mcp", "webserver"),
            default="false",
            description="אם true מכבה שמירה/שליפה של תגיות להתראות (Manual Alert Tagging) מה-DB",
            category="observability",
        ),
        "OBS_RUNBOOK_STATE_TTL": ConfigDefinition(
            key="OBS_RUNBOOK_STATE_TTL",
            services=("webapp", "bot", "mcp", "webserver"),
            default="14400",
            description="TTL למצב Runbook (שניות)",
            category="observability",
        ),
        "OBS_RUNBOOK_EVENT_TTL": ConfigDefinition(
            key="OBS_RUNBOOK_EVENT_TTL",
            services=("webapp", "bot", "mcp", "webserver"),
            default="900",
            description="TTL לאירועי Runbook (שניות)",
            category="observability",
        ),
        "OBSERVABILITY_WARMUP_RANGES": ConfigDefinition(
            key="OBSERVABILITY_WARMUP_RANGES",
            services=("webapp", "bot"),
            default="24h,7d,30d",
            description="רשימת טווחי זמן (CSV) לחימום /api/observability/aggregations",
            category="observability",
        ),
        "OBSERVABILITY_WARMUP_ENABLED": ConfigDefinition(
            key="OBSERVABILITY_WARMUP_ENABLED",
            services=("webapp", "bot"),
            default="true",
            description="הפעלה/כיבוי של Warmup כבד לדוחות Observability ברקע אחרי עליית התהליך",
            category="observability",
        ),
        "OBSERVABILITY_WARMUP_DELAY_SECONDS": ConfigDefinition(
            key="OBSERVABILITY_WARMUP_DELAY_SECONDS",
            services=("webapp", "bot"),
            default="5",
            description="השהייה (שניות) לפני תחילת Warmup הדוחות כדי לא להעמיס בזמן העלייה",
            category="observability",
        ),
        "OBSERVABILITY_WARMUP_BUDGET_SECONDS": ConfigDefinition(
            key="OBSERVABILITY_WARMUP_BUDGET_SECONDS",
            services=("webapp", "bot"),
            default="20",
            description="תקציב זמן מקסימלי (שניות) ל-Warmup הדוחות ברקע; מעבר לתקציב נעצור מוקדם",
            category="observability",
        ),
        "OBSERVABILITY_WARMUP_SLOW_LIMIT": ConfigDefinition(
            key="OBSERVABILITY_WARMUP_SLOW_LIMIT",
            services=("webapp", "bot"),
            default="5",
            description="ערך slow_endpoints_limit עבור החימום (ברירת מחדל כמו ב-API)",
            category="observability",
        ),
        "SAFE_MODE": ConfigDefinition(
            key="SAFE_MODE",
            services=("webapp", "bot", "mcp", "webserver"),
            default="false",
            description="מצב בטוח - משבית פעולות מסוכנות ומוריד את ברירות המחדל של ה-Timeouts ל-Redis ל-1",
            category="predictive",
        ),
        "DISABLE_PREEMPTIVE_ACTIONS": ConfigDefinition(
            key="DISABLE_PREEMPTIVE_ACTIONS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="false",
            description="השבתת פעולות מנע אוטומטיות",
            category="predictive",
        ),
        "RATE_LIMIT_SHADOW_MODE": ConfigDefinition(
            key="RATE_LIMIT_SHADOW_MODE",
            services=("webapp", "bot"),
            default="false",
            description="מצב צל - ספירה בלבד ללא חסימה",
            category="rate_limit",
        ),
        "RATE_LIMIT_PER_MINUTE": ConfigDefinition(
            key="RATE_LIMIT_PER_MINUTE",
            services=("webapp", "bot"),
            default="30",
            description="מגבלת בקשות לדקה",
            category="rate_limit",
        ),
        "ENABLE_METRICS": ConfigDefinition(
            key="ENABLE_METRICS",
            services=("webapp", "bot", "webserver"),
            default="false",
            description="הפעלת יצוא Metrics דרך OTLP (OpenTelemetry Metrics). כדי לפעול בפועל צריך גם OTEL_EXPORTER_OTLP_ENDPOINT.",
            category="metrics",
        ),
        "ENABLE_PROMETHEUS_METRICS": ConfigDefinition(
            key="ENABLE_PROMETHEUS_METRICS",
            services=("webapp", "bot", "webserver"),
            default="false",
            description="הפעלת OpenTelemetry Prometheus exporter (scrape דרך /metrics).",
            category="metrics",
        ),
        "ENABLE_PROMETHEUS_OTEL_METRICS": ConfigDefinition(
            key="ENABLE_PROMETHEUS_OTEL_METRICS",
            services=("webapp", "bot", "webserver"),
            default="false",
            description="Alias ל-ENABLE_PROMETHEUS_METRICS (תאימות לאחור).",
            category="metrics",
        ),
        "PROMETHEUS_URL": ConfigDefinition(
            key="PROMETHEUS_URL",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="בסיס URL ל-Prometheus HTTP API. כשמוגדר, דשבורד Observability יקרא timeseries מ-Prometheus במקום מה-DB.",
            category="observability",
        ),
        "PROMETHEUS_RATE_WINDOW": ConfigDefinition(
            key="PROMETHEUS_RATE_WINDOW",
            services=("webapp", "bot", "mcp", "webserver"),
            default="5m",
            description="חלון ברירת מחדל ל-rate()/histogram_quantile() ב-PromQL (למשל 5m).",
            category="observability",
        ),
        "HTTP_SAMPLE_BUFFER": ConfigDefinition(
            key="HTTP_SAMPLE_BUFFER",
            services=("webapp", "bot", "mcp", "webserver"),
            default="2000",
            description="גודל באפר דגימות HTTP",
            category="metrics",
        ),
        "QUEUE_DELAY_WARN_MS": ConfigDefinition(
            key="QUEUE_DELAY_WARN_MS",
            services=("webapp", "bot", "webserver"),
            default="500",
            description="סף אזהרת עיכוב תור (מילישניות)",
            category="performance",
        ),
        "SLOW_MS": ConfigDefinition(
            key="SLOW_MS",
            services=("webapp", "bot"),
            default="0",
            description="סף לוגינג בקשות איטיות (מילישניות)",
            category="performance",
        ),
        "COLLECTIONS_API_ITEMS_SLOW_MS": ConfigDefinition(
            key="COLLECTIONS_API_ITEMS_SLOW_MS",
            services=("webapp", "bot"),
            default="",
            description="סף איטיות ל-Collections API",
            category="performance",
        ),
        "ANOMALY_IGNORE_ENDPOINTS": ConfigDefinition(
            key="ANOMALY_IGNORE_ENDPOINTS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="נקודות קצה להתעלמות בזיהוי אנומליות",
            category="performance",
        ),
        "DRIVE_MENU_V2": ConfigDefinition(
            key="DRIVE_MENU_V2",
            services=("bot",),
            default="true",
            description="הפעלת תפריט ה-Drive של הבוט (V2)",
            category="features",
        ),
        "RECYCLE_TTL_DAYS": ConfigDefinition(
            key="RECYCLE_TTL_DAYS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="30",
            description="ימים לשמירת פריטים בסל המיחזור",
            category="limits",
        ),
        "PUBLIC_SHARE_TTL_DAYS": ConfigDefinition(
            key="PUBLIC_SHARE_TTL_DAYS",
            services=("webapp", "bot"),
            default="7",
            description="ימים לתוקף שיתוף ציבורי",
            category="limits",
        ),
        "PERSISTENT_LOGIN_DAYS": ConfigDefinition(
            key="PERSISTENT_LOGIN_DAYS",
            services=("webapp", "bot"),
            default="180",
            description="ימים לשמירת התחברות קבועה",
            category="limits",
        ),
        "SEARCH_MEMORY_INDEX_ENABLED": ConfigDefinition(
            key="SEARCH_MEMORY_INDEX_ENABLED",
            services=("webapp",),
            default="true",
            description=(
                "אינדקס החיפוש בזיכרון (SearchIndex). כבוי = חיפושי 'טקסט' ו'פונקציות' "
                "עונים שהם לא זמינים בשרת, ואין בניית אינדקס בבקשה"
            ),
            category="features",
        ),
        "SEARCH_MEMORY_INDEX_EAGER_BUILD": ConfigDefinition(
            key="SEARCH_MEMORY_INDEX_EAGER_BUILD",
            services=("webapp",),
            default="false",
            description=(
                "בניית אינדקס החיפוש בזיכרון גם בחיפושים שאינם קוראים ממנו "
                "(תוכן/Regex/מטושטש). דלוק = ההתנהגות שלפני PR #3351, ששמרה את "
                "האינדקס חם עבור ההשלמה האוטומטית במחיר סריקה מלאה בכל חיפוש"
            ),
            category="features",
        ),
        "SEARCH_PAGE_SIZE": ConfigDefinition(
            key="SEARCH_PAGE_SIZE",
            services=("webapp", "bot", "webserver"),
            default="200",
            description="גודל עמוד חיפוש",
            category="limits",
        ),
        "UI_PAGE_SIZE": ConfigDefinition(
            key="UI_PAGE_SIZE",
            services=("webapp", "bot"),
            default="10",
            description="גודל עמוד בממשק משתמש",
            category="limits",
        ),
        "UPTIME_PROVIDER": ConfigDefinition(
            key="UPTIME_PROVIDER",
            services=("webapp", "bot"),
            default="",
            description="ספק Uptime (betteruptime וכו')",
            category="uptime",
        ),
        "UPTIME_API_KEY": ConfigDefinition(
            key="UPTIME_API_KEY",
            services=("webapp", "bot"),
            default="",
            description="מפתח API ל-Uptime",
            category="uptime",
            sensitive=True,
        ),
        "UPTIME_MONITOR_ID": ConfigDefinition(
            key="UPTIME_MONITOR_ID",
            services=("webapp", "bot"),
            default="",
            description="מזהה Monitor ב-Uptime",
            category="uptime",
        ),
        "UPTIME_STATUS_URL": ConfigDefinition(
            key="UPTIME_STATUS_URL",
            services=("webapp", "bot"),
            default="",
            description="כתובת דף סטטוס Uptime",
            category="uptime",
        ),
        "UPTIME_WIDGET_SCRIPT_URL": ConfigDefinition(
            key="UPTIME_WIDGET_SCRIPT_URL",
            services=("webapp", "bot"),
            default="https://uptime.betterstack.com/widgets/announcement.js",
            description="כתובת סקריפט Widget",
            category="uptime",
        ),
        "UPTIME_WIDGET_ID": ConfigDefinition(
            key="UPTIME_WIDGET_ID",
            services=("webapp", "bot"),
            default="",
            description="מזהה Widget ב-Uptime",
            category="uptime",
        ),
        "UPTIME_CACHE_TTL_SECONDS": ConfigDefinition(
            key="UPTIME_CACHE_TTL_SECONDS",
            services=("webapp", "bot"),
            default="120",
            description="TTL לקאש Uptime (שניות)",
            category="uptime",
        ),
        "ENVIRONMENT": ConfigDefinition(
            key="ENVIRONMENT",
            services=("webapp", "bot", "mcp", "webserver"),
            default="production",
            description="שם הסביבה (production/staging/dev)",
            category="environment",
        ),
        "ENV": ConfigDefinition(
            key="ENV",
            services=("webapp", "bot", "mcp", "webserver"),
            default="production",
            description="שם סביבה מקוצר",
            category="environment",
        ),
        "DEPLOYMENT_TYPE": ConfigDefinition(
            key="DEPLOYMENT_TYPE",
            services=("webapp", "bot", "webserver"),
            default="render",
            description="סוג הפריסה (render/heroku/k8s)",
            category="environment",
        ),
        "HOSTNAME": ConfigDefinition(
            key="HOSTNAME",
            services=("webapp", "bot"),
            default="",
            description="שם ה-Host הנוכחי",
            category="environment",
        ),
        "APP_VERSION": ConfigDefinition(
            key="APP_VERSION",
            services=("webapp", "bot"),
            default="",
            description="גרסת האפליקציה",
            category="versioning",
        ),
        "ASSET_VERSION": ConfigDefinition(
            key="ASSET_VERSION",
            services=("webapp", "bot"),
            default="",
            description="גרסת הנכסים הסטטיים",
            category="versioning",
        ),
        "GIT_COMMIT": ConfigDefinition(
            key="GIT_COMMIT",
            services=("webapp", "bot"),
            default="",
            description="Git Commit Hash",
            category="versioning",
        ),
        "FA_SRI_HASH": ConfigDefinition(
            key="FA_SRI_HASH",
            services=("webapp", "bot"),
            default="",
            description="Hash SRI של FontAwesome",
            category="versioning",
        ),
        "MAINTENANCE_MODE": ConfigDefinition(
            key="MAINTENANCE_MODE",
            services=("webapp", "bot"),
            default="false",
            description="מצב תחזוקה פעיל",
            category="maintenance",
        ),
        "MAINTENANCE_MESSAGE": ConfigDefinition(
            key="MAINTENANCE_MESSAGE",
            services=("webapp", "bot"),
            default="🚀 אנחנו מעלים עדכון חדש!\nהבוט יחזור לפעול ממש בקרוב",
            description="הודעת תחזוקה למשתמשים",
            category="maintenance",
        ),
        "MAINTENANCE_AUTO_WARMUP_SECS": ConfigDefinition(
            key="MAINTENANCE_AUTO_WARMUP_SECS",
            services=("webapp", "bot"),
            default="30",
            description="שניות חימום אחרי תחזוקה",
            category="maintenance",
        ),
        "MAINTENANCE_WARMUP_GRACE_SECS": ConfigDefinition(
            key="MAINTENANCE_WARMUP_GRACE_SECS",
            services=("webapp", "bot"),
            default="0.75",
            description="שניות גרייס נוספות לחימום",
            category="maintenance",
        ),
        # --- ניקוי גיבויי ה-ZIP של הבוט: file_manager.py + הג'וב backups_cleanup ב-main.py ---
        "BACKUPS_CLEANUP_ENABLED": ConfigDefinition(
            key="BACKUPS_CLEANUP_ENABLED",
            services=("bot",),
            default="false",
            description="הפעלת ניקוי גיבויי ZIP ברקע (הג'וב backups_cleanup)",
            category="backups",
        ),
        "BACKUPS_CLEANUP_INTERVAL_SECS": ConfigDefinition(
            key="BACKUPS_CLEANUP_INTERVAL_SECS",
            services=("bot",),
            default="86400",
            description="מרווח בין ריצות ניקוי גיבויים (שניות)",
            category="backups",
        ),
        "BACKUPS_CLEANUP_FIRST_SECS": ConfigDefinition(
            key="BACKUPS_CLEANUP_FIRST_SECS",
            services=("bot",),
            default="180",
            description="דיליי לפני ריצת ניקוי הגיבויים הראשונה אחרי עליית הבוט (שניות)",
            category="backups",
        ),
        "BACKUPS_RETENTION_DAYS": ConfigDefinition(
            key="BACKUPS_RETENTION_DAYS",
            services=("bot",),
            default="30",
            description="ימי שמירת ארכיבי גיבוי בדיסק/GridFS לפני מחיקה",
            category="backups",
        ),
        "BACKUPS_MAX_PER_USER": ConfigDefinition(
            key="BACKUPS_MAX_PER_USER",
            services=("bot",),
            default="",
            description="מספר גיבויים מקסימלי לשמירה לכל משתמש (ריק = בלי מגבלה); מעבר לזה נמחקים הוותיקים",
            category="backups",
        ),
        "BACKUPS_CLEANUP_BUDGET_SECONDS": ConfigDefinition(
            key="BACKUPS_CLEANUP_BUDGET_SECONDS",
            services=("bot",),
            default="3",
            description="תקציב זמן לריצת ניקוי גיבויים, כדי לא לחסום את ה-worker (שניות)",
            category="backups",
        ),
        "BACKUPS_DISK_MIN_FREE_BYTES": ConfigDefinition(
            key="BACKUPS_DISK_MIN_FREE_BYTES",
            services=("bot",),
            default="209715200",
            description="סף (בבייטים) להתראת \"דיסק כמעט מלא\" לפני שמירת ZIP; ערך ריק חוזר לברירת המחדל של 200MB",
            category="backups",
        ),
        "BACKUPS_SHOW_ALL_IF_EMPTY": ConfigDefinition(
            key="BACKUPS_SHOW_ALL_IF_EMPTY",
            services=("bot",),
            default="",
            description="1/true מאפשר להציג את כל גיבויי ה-ZIP כשאין התאמה לפי user_id (תאימות לאחור; ריק = כבוי)",
            category="backups",
        ),
        "BACKUPS_STORAGE": ConfigDefinition(
            key="BACKUPS_STORAGE",
            services=("bot",),
            default="mongo",
            description="בחירת מנגנון גיבוי: mongo (GridFS) או fs (מערכת קבצים מקומית)",
            category="backups",
        ),
        "BACKUPS_DIR": ConfigDefinition(
            key="BACKUPS_DIR",
            services=("bot",),
            default="/app/backups",
            description="נתיב גיבויים בלוקאל (אם BACKUPS_STORAGE=fs)",
            category="backups",
        ),
        # --- גיבויי הוובאפ (Drive + דיסק): webapp/backup_scheduler.py, נצרכים רק בתהליך הוובאפ ---
        "WEBAPP_BACKUPS_DIR": ConfigDefinition(
            key="WEBAPP_BACKUPS_DIR",
            services=("webapp",),
            default="/var/data/repos/backups",
            description="תיקיית גיבויי הדיסק של הוובאפ (Persistent Disk); ממנה נבנית גם רשימת ההורדה בהגדרות",
            category="backups",
        ),
        "DISK_BACKUP_RETENTION_DAYS": ConfigDefinition(
            key="DISK_BACKUP_RETENTION_DAYS",
            services=("webapp",),
            default="30",
            description="גיל (בימים) שממנו גיבוי דיסק נחשב ישן. נמחק רק אם הוא גם מעבר ל-DISK_BACKUP_MAX_PER_USER",
            category="backups",
        ),
        "DISK_BACKUP_MAX_PER_USER": ConfigDefinition(
            key="DISK_BACKUP_MAX_PER_USER",
            services=("webapp",),
            default="10",
            description="כמה גיבויי דיסק אחרונים נשמרים תמיד לכל משתמש; מעבר לזה נמחקים רק אלו שעברו את DISK_BACKUP_RETENTION_DAYS",
            category="backups",
        ),
        "DRIVE_BACKUP_RETENTION_DAYS": ConfigDefinition(
            key="DRIVE_BACKUP_RETENTION_DAYS",
            services=("webapp",),
            default="30",
            description="גיל (בימים) שממנו גיבוי של הוובאפ ב-Google Drive נחשב ישן. עובר לפח של Drive רק אם הוא גם מעבר למינימום שהמשתמש בחר לשמור",
            category="backups",
        ),
        "DRIVE_BACKUP_MAX_PER_USER": ConfigDefinition(
            key="DRIVE_BACKUP_MAX_PER_USER",
            services=("webapp",),
            default="10",
            description="ברירת המחדל של 'לשמור לפחות' בכרטיס של גיבוי Drive בהגדרות, למי שלא בחר מספר. ערך מחוץ לטווח 3 עד 30 נחתך אליו",
            category="backups",
        ),
        "BACKUP_SCAN_INTERVAL": ConfigDefinition(
            key="BACKUP_SCAN_INTERVAL",
            services=("webapp",),
            default="300",
            description="כל כמה שניות סורק ה-scheduler של הוובאפ משתמשים שהגיע זמן הגיבוי שלהם",
            category="backups",
        ),
        "MAX_BACKUPS_PER_SCAN": ConfigDefinition(
            key="MAX_BACKUPS_PER_SCAN",
            services=("webapp",),
            default="10",
            description="מקסימום גיבויים לכל סוג (Drive, דיסק) בסריקה אחת — מונע מגיבויי Drive תקועים להרעיב את גיבויי הדיסק",
            category="backups",
        ),
        "BACKUP_SENTINEL_TTL": ConfigDefinition(
            key="BACKUP_SENTINEL_TTL",
            services=("webapp",),
            default="1800",
            description="תוקף (בשניות) של תפיסת גיבוי מתוזמן; אחריו הגיבוי נתפס מחדש גם אם התהליך שתפס אותו קרס",
            category="backups",
        ),
        "DISABLE_BACKUP_SCHEDULER": ConfigDefinition(
            key="DISABLE_BACKUP_SCHEDULER",
            services=("webapp",),
            default="",
            description="1/true מכבה את ה-scheduler של גיבויי הוובאפ (Drive ודיסק). נקרא בעליית webapp/app.py",
            category="backups",
        ),
        "FORCE_BACKUP_SCHEDULER": ConfigDefinition(
            key="FORCE_BACKUP_SCHEDULER",
            services=("webapp",),
            default="",
            description="1/true מפעיל את ה-scheduler גם כשזיהוי תהליך הוובאפ נכשל (סביבות לא סטנדרטיות). נקרא בעליית webapp/app.py",
            category="backups",
        ),
        "SKILLS_MAX_PER_USER": ConfigDefinition(
            key="SKILLS_MAX_PER_USER",
            services=("bot",),
            default="100",
            description="מכסת מספר סקילים מרבי למשתמש (0 = בלי מגבלה); לסקילים אין retention",
            category="limits",
        ),
        "SKILLS_MAX_TOTAL_BYTES": ConfigDefinition(
            key="SKILLS_MAX_TOTAL_BYTES",
            services=("bot",),
            default="1073741824",
            description="מכסת נפח סקילים כוללת למשתמש בבייטים (0 = בלי מגבלה); ברירת מחדל 1GB",
            category="limits",
        ),
        "ENCRYPTION_KEY": ConfigDefinition(
            key="ENCRYPTION_KEY",
            services=("webapp", "bot"),
            default="",
            description="מפתח הצפנה לנתונים רגישים (32 בתים)",
            category="security",
            sensitive=True,
        ),
        "PYTEST": ConfigDefinition(
            key="PYTEST",
            services=("webapp", "bot"),
            default="",
            description="דגל pytest פעיל",
            category="testing",
        ),
        "DISABLE_DB": ConfigDefinition(
            key="DISABLE_DB",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="השבתת DB בטסטים",
            category="testing",
        ),
        "HIGHLIGHT_THEME": ConfigDefinition(
            key="HIGHLIGHT_THEME",
            services=("webapp", "bot", "mcp", "webserver"),
            default="github-dark",
            description="ערכת נושא להדגשת תחביר",
            category="display",
        ),
        "DEFAULT_UI_THEME": ConfigDefinition(
            key="DEFAULT_UI_THEME",
            services=("webapp", "bot"),
            default="classic",
            description="ערכת ברירת מחדל ל-UI ב-WebApp. תומך בערכת builtin או בערכה ציבורית בפורמט shared:<slug> (ללא רווחים).",
            category="display",
        ),
        "DOCUMENTATION_URL": ConfigDefinition(
            key="DOCUMENTATION_URL",
            services=("webapp", "bot"),
            default="https://amirbiron.github.io/CodeBot/",
            description="כתובת אתר התיעוד",
            category="display",
        ),
        "BOT_LABEL": ConfigDefinition(
            key="BOT_LABEL",
            services=("webapp", "bot", "webserver"),
            default="CodeBot",
            description="תווית הבוט בממשק",
            category="display",
        ),
        "CUSTOM_EMOJI_ZIP_ID": ConfigDefinition(
            key="CUSTOM_EMOJI_ZIP_ID",
            services=("bot",),
            default="",
            description="Custom emoji ID לאייקון ZIP בהודעות הבוט (טלגרם פרימיום); ריק = אימוג'י רגיל",
            category="display",
        ),
        "ALERT_EXTERNAL_SERVICES": ConfigDefinition(
            key="ALERT_EXTERNAL_SERVICES",
            services=("webapp", "bot", "mcp", "webserver"),
            default="uptime,uptimerobot,uptime_robot,betteruptime,statuscake,pingdom,external_monitor,github api,github_api",
            description="רשימת מחרוזות (CSV) של שירותים חיצוניים שיזוהו כ-``external`` במדד High Error Rate (למשל ``uptimerobot``/``github api``); שגיאות מהמקורות האלה ייצרו רק התרעת Warning ולא יריצו Auto-Remediation.",
            category="alerts",
        ),
        "DB_HEALTH_OPS_REFRESH_SEC": ConfigDefinition(
            key="DB_HEALTH_OPS_REFRESH_SEC",
            default="10",
            description="תדירות רענון מומלצת (שניות) לרשימת slow queries בדשבורד. (משתנה תיעודי/קונפיגורציה כללית)",
            category="database",
        ),
        "DB_HEALTH_POOL_REFRESH_SEC": ConfigDefinition(
            key="DB_HEALTH_POOL_REFRESH_SEC",
            default="5",
            description="תדירות רענון מומלצת (שניות) לסטטוס ה-pool בדשבורד. (משתנה תיעודי/קונפיגורציה כללית)",
            category="database",
        ),
        "DB_SLOW_MS": ConfigDefinition(
            key="DB_SLOW_MS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="0",
            description="סף מילישניות ללוג \"slow_mongo\" (MongoDB CommandListener)",
            category="database",
        ),
        # --- Query Performance Profiler ---
        "PROFILER_ENABLED": ConfigDefinition(
            key="PROFILER_ENABLED",
            services=("webapp", "bot", "mcp", "webserver"),
            default="true",
            description="הפעלת Query Performance Profiler (true/false). ניתן לנטרול קשיח בקוד דרך DatabaseManager.ENABLE_PROFILING, שערכו כיום True — כלומר ה-ENV הוא שקובע.",
            category="profiler",
        ),
        "PROFILER_SLOW_THRESHOLD_MS": ConfigDefinition(
            key="PROFILER_SLOW_THRESHOLD_MS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="1000",
            description="סף זמן לשאילתה איטית בפרופיילר (מילישניות)",
            category="profiler",
        ),
        "PROFILER_EXPLAIN_MAX_TIME_MS": ConfigDefinition(
            key="PROFILER_EXPLAIN_MAX_TIME_MS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="5000",
            description=(
                "תקרת זמן ל-explain בפרופיילר (מילישניות). רלוונטי בעיקר ל-executionStats "
                "ו-allPlansExecution, שמריצים את השאילתה בפועל"
            ),
            category="profiler",
        ),
        "PROFILER_MAX_BUFFER_SIZE": ConfigDefinition(
            key="PROFILER_MAX_BUFFER_SIZE",
            services=("webapp", "bot", "mcp", "webserver"),
            default="1000",
            description="מספר מקסימלי של רשומות slow queries שנשמרות בזיכרון",
            category="profiler",
        ),
        "PROFILER_UNREDACTED_USER_IDS": ConfigDefinition(
            key="PROFILER_UNREDACTED_USER_IDS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description=(
                "מזהי משתמשים (CSV) שהשאילתות האיטיות שלהם נשמרות ב-slow_queries_log גם עם "
                "הערכים האמיתיים (query_raw), לצד השלד המנורמל. ריק = כבוי. חל רק על שאילתה "
                "שמצהירה על user_id יחיד מהרשימה ומכילה שדות מוכרים בלבד; כל דחייה נרשמת "
                "ב-raw_withheld_reason"
            ),
            category="profiler",
        ),
        "PROFILER_UNREDACTED_MAX_BYTES": ConfigDefinition(
            key="PROFILER_UNREDACTED_MAX_BYTES",
            services=("webapp", "bot", "mcp", "webserver"),
            default="8192",
            description="תקרת גודל (בייטים, JSON) לשאילתה שנשמרת עם ערכים אמיתיים; מעבר לה נשמר רק השלד",
            category="profiler",
        ),
        "PROFILER_AUTH_TOKEN": ConfigDefinition(
            key="PROFILER_AUTH_TOKEN",
            services=("webapp", "bot", "webserver"),
            default="",
            description="טוקן גישה ל-API של הפרופיילר (X-Profiler-Token)",
            category="profiler",
            sensitive=True,
        ),
        "PROFILER_ALLOWED_IPS": ConfigDefinition(
            key="PROFILER_ALLOWED_IPS",
            services=("webapp", "bot", "webserver"),
            default="",
            description="Allowlist של כתובות IP מורשות ל-API של הפרופיילר (CSV)",
            category="profiler",
        ),
        "PROFILER_RATE_LIMIT": ConfigDefinition(
            key="PROFILER_RATE_LIMIT",
            services=("webapp", "bot", "webserver"),
            default="60",
            description="מגבלת בקשות לדקה ל-endpoints של הפרופיילר (Rate Limiting)",
            category="profiler",
        ),
        "PROFILER_METRICS_ENABLED": ConfigDefinition(
            key="PROFILER_METRICS_ENABLED",
            services=("webapp", "bot", "mcp", "webserver"),
            default="true",
            description="הפעלת מטריקות Prometheus לפרופיילר",
            category="profiler",
        ),
        # --- Diagnostics / sanity checks ---
        "SANITY_USER_ID": ConfigDefinition(
            key="SANITY_USER_ID",
            services=("scripts",),
            default="123",
            description="משתנה עזר לסקריפט scripts/db_manager_sanity_check.py (לא משפיע על ריצה רגילה)",
            category="dev",
        ),
        "DRILLS_COLLECTION": ConfigDefinition(
            key="DRILLS_COLLECTION",
            services=("webapp", "bot", "webserver"),
            default="drill_history",
            description="שם הקולקשן שבו נשמרת היסטוריית Drill Mode (תרגולים).",
            category="drills",
        ),
        "DRILLS_DB_ENABLED": ConfigDefinition(
            key="DRILLS_DB_ENABLED",
            services=("webapp", "bot", "webserver"),
            default="",
            description="מפעיל שמירת היסטוריית Drill ב-MongoDB (ברירת מחדל נסמכת על ``ALERTS_DB_ENABLED``/``METRICS_DB_ENABLED``).",
            category="drills",
        ),
        "DRILLS_TTL_DAYS": ConfigDefinition(
            key="DRILLS_TTL_DAYS",
            services=("webapp", "bot", "webserver"),
            default="90",
            description="כמה ימים נשמרת היסטוריית Drill לפני מחיקה אוטומטית (TTL index).",
            category="drills",
        ),
        "DRILL_MODE_ENABLED": ConfigDefinition(
            key="DRILL_MODE_ENABLED",
            services=("webapp", "bot", "webserver"),
            default="false",
            description="מפעיל Drill Mode (תרגולים) ב-WebApp/API. כאשר כבוי, ``/api/observability/drills/run`` יחזיר ``drill_disabled``.",
            category="drills",
        ),
        "DUMMY_BOT_TOKEN": ConfigDefinition(
            key="DUMMY_BOT_TOKEN",
            services=("bot",),
            default="dummy_token",
            description="טוקן בדיקה שמשמש סביבות שבהן אין צורך להתחבר לטלגרם (למשל docs build).",
            category="general",
            sensitive=True,
        ),
        "ENABLE_INTERNAL_SHARE_WEB": ConfigDefinition(
            key="ENABLE_INTERNAL_SHARE_WEB",
            services=("bot",),
            default="false",
            description="שרת הווב הפנימי בתוך תהליך הבוט (services/webserver.py, מאזין ל-0.0.0.0). הדגל הוא המתג היחיד; /alerts ו-/incidents בו דורשים DB_HEALTH_TOKEN",
            category="features",
        ),
        "ENABLE_INTERNAL_SHARE_LINKS": ConfigDefinition(
            key="ENABLE_INTERNAL_SHARE_LINKS",
            services=("bot",),
            default="false",
            description="הכפתור \"📱 קישור פנימי\" ב-/share: קישור ל-/share/<id> ב-WebApp. דורש גם WEBAPP_URL תקין",
            category="features",
        ),
        "HTTP_SAMPLE_RETENTION_SECONDS": ConfigDefinition(
            key="HTTP_SAMPLE_RETENTION_SECONDS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="600",
            description="זמן שמירת הדגימות (שניות) לפני שמנקים אותן.",
            category="http",
        ),
        "HTTP_SLOW_MS": ConfigDefinition(
            key="HTTP_SLOW_MS",
            services=("webapp", "bot", "mcp", "webserver"),
            default="0",
            description="סף מילישניות ללוג \"slow_http\" ב‑http_sync (requests)",
            category="http",
        ),
        "OBS_AI_EXPLAIN_TOKEN": ConfigDefinition(
            key="OBS_AI_EXPLAIN_TOKEN",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="אסימון Bearer שנשלח ב-Header ``Authorization`` כאשר השירות מוגן (אופציונלי).",
            category="observability",
            sensitive=True,
        ),
        "OBS_AI_EXPLAIN_URL": ConfigDefinition(
            key="OBS_AI_EXPLAIN_URL",
            services=("webapp", "bot", "mcp", "webserver"),
            default="",
            description="Endpoint לשירות ההסבר החכם של הדשבורד (מקבל ``POST`` עם ``context`` ומחזיר ``root_cause``/``actions``/``signals``). בפריסה מאוחדת (WebApp + AI Explain באותו קונטיינר) זה לרוב ``http://127.0.0.1:11000/api/ai/explain``.",
            category="observability",
            sensitive=True,
        ),
        "OBS_AI_EXPLAIN_INTERNAL_PORT": ConfigDefinition(
            key="OBS_AI_EXPLAIN_INTERNAL_PORT",
            default="11000",
            description="פורט פנימי לשירות ה-AI Explain כאשר הוא רץ באותו קונטיינר עם ה-WebApp (למשל דרך ``scripts/run_all.sh``).",
            category="observability",
        ),
        "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT": ConfigDefinition(
            key="OTEL_EXPORTER_OTLP_METRICS_ENDPOINT",
            services=("webapp", "bot"),
            default="",
            description="כתובת ייעודית למטריקות OTLP (אם שונה מה-endpoint הראשי).",
            category="monitoring",
        ),
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT": ConfigDefinition(
            key="OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
            services=("webapp", "bot"),
            default="",
            description="כתובת ייעודית ל-traces OTLP.",
            category="monitoring",
        ),
        "JOBS_STUCK_THRESHOLD_MINUTES": ConfigDefinition(
            key="JOBS_STUCK_THRESHOLD_MINUTES",
            services=("bot",),
            default="20",
            description="סף (בדקות) לזיהוי הרצות Jobs תקועות והפקת אירוע job_stuck.",
            category="jobs_monitor",
        ),
        "JOBS_STUCK_MONITOR_INTERVAL_SECS": ConfigDefinition(
            key="JOBS_STUCK_MONITOR_INTERVAL_SECS",
            services=("webapp", "bot", "webserver"),
            default="60",
            description="תדירות (שניות) של מוניטור Jobs תקועות (job_stuck).",
            category="jobs_monitor",
        ),
        "JOB_RUNS_TTL_DAYS": ConfigDefinition(
            key="JOB_RUNS_TTL_DAYS",
            services=("webapp", "bot", "webserver"),
            default="30",
            description="כמה ימים נשמרת הרצת Job באוסף job_runs לפני מחיקה אוטומטית (אינדקס TTL על started_at). מעבר לחלון הזה קישורי /jobs/monitor?run_id=... מפסיקים לעבוד וההיסטוריה בדשבורד מתרוקנת.",
            category="jobs_monitor",
        ),
        "JOBS_ORPHAN_RECONCILE_ENABLED": ConfigDefinition(
            key="JOBS_ORPHAN_RECONCILE_ENABLED",
            services=("bot",),
            default="true",
            description="האם לסגור בעלייה הרצות שנשארו running ממחזיק מנעול קודם. כיבוי משאיר אותן פתוחות עד מחיקת ה-TTL, והן ימשיכו להופיע כהרצות חיות בדשבורד.",
            category="jobs_monitor",
        ),
        "JOBS_ORPHAN_RECONCILE_DELAY_SECS": ConfigDefinition(
            key="JOBS_ORPHAN_RECONCILE_DELAY_SECS",
            services=("bot",),
            default="180",
            description="כמה שניות להמתין מעליית התהליך עד פיוס ההרצות היתומות. ההשהיה מכסה את חלון הסגירה של Render, שבו התהליך הישן עדיין יכול לסיים הרצה. מי שמעלה את ה-shutdown delay ב-Render חייב להעלות גם את זה. ערך נמוך מ-90 נחסם מלמטה.",
            category="jobs_monitor",
        ),
        "JOB_TRIGGERS_POLL_INTERVAL_SECS": ConfigDefinition(
            key="JOB_TRIGGERS_POLL_INTERVAL_SECS",
            services=("webapp", "bot", "webserver"),
            default="60",
            description="תדירות polling (שניות) של processor בבוט שמטפל בבקשות trigger שנוצרו מה-WebApp (job_trigger_requests). מינימום 60.",
            category="jobs_monitor",
        ),
        "PUSH_WORKER_PORT": ConfigDefinition(
            key="PUSH_WORKER_PORT",
            default="18080",
            description="פורט פנימי ל‑Sidecar Worker (localhost בלבד)",
            category="push",
        ),
        "WEEKLY_TIP_ENABLED": ConfigDefinition(
            key="WEEKLY_TIP_ENABLED",
            services=("webapp", "bot"),
            default="true",
            description="מתג כללי להצגת רכיב ההכרזות (on/off)",
            category="features",
        ),
        "STYLED_EXPORT_BROWSER_RENDER": ConfigDefinition(
            key="STYLED_EXPORT_BROWSER_RENDER",
            services=("webapp",),
            default="true",
            description="ייצוא HTML מעוצב מעמוד הקובץ נבנה בדפדפן (true) או בשרת, כמו לפני (false) — דרך חזרה בלי דיפלוי של קוד",
            category="features",
        ),
        "FEATURE_CODE_EXECUTION": ConfigDefinition(
            key="FEATURE_CODE_EXECUTION",
            services=("webapp", "bot"),
            default="false",
            description="הפעלת הרצת קוד (Playground) ב-WebApp: /api/code/run",
            category="features",
        ),
        "FEATURE_COLLECTIONS_TAGS": ConfigDefinition(
            key="FEATURE_COLLECTIONS_TAGS",
            services=("webapp", "bot"),
            default="true",
            description="הפעלת תגיות לפריטים ב'אוספים שלי' (API/UI)",
            category="features",
        ),
        "CODE_EXEC_USE_DOCKER": ConfigDefinition(
            key="CODE_EXEC_USE_DOCKER",
            services=("webapp", "bot", "webserver"),
            default="true",
            description="האם להריץ קוד בתוך Docker sandbox (מומלץ/חובה בפרודקשן)",
            category="code_execution",
        ),
        "CODE_EXEC_ALLOW_FALLBACK": ConfigDefinition(
            key="CODE_EXEC_ALLOW_FALLBACK",
            services=("webapp", "bot", "webserver"),
            default="false",
            description="אם true מאפשר fallback ל-subprocess (לפיתוח בלבד; בפרודקשן מומלץ false=fail-closed)",
            category="code_execution",
        ),
        "CODE_EXEC_MAX_TIMEOUT": ConfigDefinition(
            key="CODE_EXEC_MAX_TIMEOUT",
            services=("webapp", "bot", "webserver"),
            default="30",
            description="timeout מקסימלי להרצת קוד (שניות)",
            category="code_execution",
        ),
        "CODE_EXEC_MAX_MEMORY_MB": ConfigDefinition(
            key="CODE_EXEC_MAX_MEMORY_MB",
            services=("webapp", "bot", "webserver"),
            default="128",
            description="זיכרון מקסימלי להרצת קוד (MB)",
            category="code_execution",
        ),
        "CODE_EXEC_MAX_OUTPUT_BYTES": ConfigDefinition(
            key="CODE_EXEC_MAX_OUTPUT_BYTES",
            services=("webapp", "bot", "webserver"),
            default="102400",
            description="כמות מקסימלית של stdout/stderr (bytes) לפני עצירה/קיצוץ",
            category="code_execution",
        ),
        "CODE_EXEC_MAX_CODE_LENGTH": ConfigDefinition(
            key="CODE_EXEC_MAX_CODE_LENGTH",
            services=("webapp", "bot", "webserver"),
            default="51200",
            description="אורך קוד מקסימלי (bytes) שמותר לשלוח להרצה",
            category="code_execution",
        ),
        "CODE_EXEC_DOCKER_IMAGE": ConfigDefinition(
            key="CODE_EXEC_DOCKER_IMAGE",
            services=("webapp", "bot", "webserver"),
            default="python:3.11-slim",
            description="Docker image להרצת קוד (למשל python:3.11-slim)",
            category="code_execution",
        ),
        "EMBEDDING_MIN_INTERVAL_SECONDS": ConfigDefinition(
            key="EMBEDDING_MIN_INTERVAL_SECONDS",
            services=("webapp", "bot", "webserver"),
            default="1.2",
            description=(
                "מרווח מינימלי (שניות) בשער הגלובלי של Gemini Embeddings: בקשה תופסת מרווח, "
                "ואצווה של ה-embedding worker מרווח לכל צ'אנק. קובע גם את גודל האצווה (paced_batch_size)"
            ),
            category="ai",
        ),
        "EMBEDDING_RATE_LIMIT_COOLDOWN_SECONDS": ConfigDefinition(
            key="EMBEDDING_RATE_LIMIT_COOLDOWN_SECONDS",
            services=("webapp", "bot", "webserver"),
            default="30",
            description="Cooldown גלובלי (שניות) שמוחל על כל הקוראים לאחר HTTP 429",
            category="ai",
        ),
        "EMBEDDING_WORKER_BATCH_SIZE": ConfigDefinition(
            key="EMBEDDING_WORKER_BATCH_SIZE",
            services=("bot",),
            default="5",
            description="כמות snippets שה-embedding worker מעבד בכל סבב",
            category="ai",
        ),
        "EMBEDDING_WORKER_POLL_INTERVAL": ConfigDefinition(
            key="EMBEDDING_WORKER_POLL_INTERVAL",
            services=("bot",),
            default="300",
            description="זמן המתנה (שניות) בין סריקות של ה-embedding worker כשהתור ריק",
            category="ai",
        ),
        "EMBEDDING_WORKER_BATCH_COOLDOWN": ConfigDefinition(
            key="EMBEDDING_WORKER_BATCH_COOLDOWN",
            services=("bot",),
            default="30",
            description="זמן המתנה (שניות) בין באצ'ים שעובדו בהצלחה",
            category="ai",
        ),
        "EMBEDDING_QUOTA_PAUSE_SECONDS": ConfigDefinition(
            key="EMBEDDING_QUOTA_PAUSE_SECONDS",
            services=("bot",),
            default="900",
            description=(
                "השהיית ה-worker אחרי 429 מ-Gemini שמוצו עליו ה-retries, "
                "או אחרי ש-Gemini דחה גם בקשת ביקורת (הבקשה עצמה פסולה)"
            ),
            category="ai",
        ),
        "EMBEDDING_AUTO_TRUNCATE": ConfigDefinition(
            key="EMBEDDING_AUTO_TRUNCATE",
            services=("webapp", "bot", "webserver"),
            default="true",
            description="false = Gemini יחזיר שגיאה במקום לחתוך קלט ארוך בשקט",
            category="ai",
        ),
        "EMBEDDING_MAX_INPUT_BYTES": ConfigDefinition(
            key="EMBEDDING_MAX_INPUT_BYTES",
            services=("webapp", "bot", "webserver"),
            default="30000",
            description="תקרת בטיחות על גודל טקסט להטמעה; חריגה היא כשל ולא חיתוך",
            category="ai",
        ),
        "CHUNK_MAX_BYTES": ConfigDefinition(
            key="CHUNK_MAX_BYTES",
            services=("bot",),
            default="2000",
            description="תקציב בייטים (UTF-8) לכל צ'אנק קוד בחיפוש הסמנטי",
            category="ai",
        ),
        "CHUNK_OVERLAP_LINES": ConfigDefinition(
            key="CHUNK_OVERLAP_LINES",
            services=("bot",),
            default="40",
            description="תקרה משנית על החפיפה בין צ'אנקים, בשורות; 0 = בלי חפיפה",
            category="ai",
        ),
        "SEMANTIC_MIN_VECTOR_SCORE": ConfigDefinition(
            key="SEMANTIC_MIN_VECTOR_SCORE",
            services=("webapp",),
            default="0.0",
            description="רף על ציון $vectorSearch הגולמי (0..1); 0 = כבוי",
            category="ai",
        ),
        "SEMANTIC_NUM_CANDIDATES": ConfigDefinition(
            key="SEMANTIC_NUM_CANDIDATES",
            services=("webapp",),
            default="1000",
            description="רצפה למספר המועמדים שה-ANN בוחן בחיפוש הווקטורי",
            category="ai",
        ),
        "SEMANTIC_NUM_CANDIDATES_MAX": ConfigDefinition(
            key="SEMANTIC_NUM_CANDIDATES_MAX",
            services=("webapp",),
            default="10000",
            description="תקרה למספר המועמדים שה-ANN בוחן בחיפוש הווקטורי",
            category="ai",
        ),
        "SNIPPET_CHUNKS_CLEANUP_ENABLED": ConfigDefinition(
            key="SNIPPET_CHUNKS_CLEANUP_ENABLED",
            services=("bot",),
            default="true",
            description="הפעלת ג'וב ניקוי הצ'אנקים הסמנטיים היתומים",
            category="ai",
        ),
        "SNIPPET_CHUNKS_CLEANUP_INTERVAL_SECS": ConfigDefinition(
            key="SNIPPET_CHUNKS_CLEANUP_INTERVAL_SECS",
            services=("bot",),
            default="86400",
            description="תדירות ג'וב ניקוי הצ'אנקים (מינימום נאכף: 3600)",
            category="ai",
        ),
        "SNIPPET_CHUNKS_CLEANUP_FIRST_SECS": ConfigDefinition(
            key="SNIPPET_CHUNKS_CLEANUP_FIRST_SECS",
            services=("bot",),
            default="600",
            description="השהיה מעליית הבוט ועד הריצה הראשונה של ג'וב הניקוי",
            category="ai",
        ),
    }

    def __init__(self) -> None:
        """אתחול השירות."""

        self._sensitive_regex = self._compile_sensitive_pattern()

    def _compile_sensitive_pattern(self) -> re.Pattern:
        """יצירת Regex לזיהוי משתנים רגישים."""

        patterns = "|".join(re.escape(p) for p in self.SENSITIVE_PATTERNS)
        return re.compile(patterns, re.IGNORECASE)

    def is_sensitive_key(self, key: str) -> bool:
        """
        בדיקה האם מפתח מכיל מידע רגיש.

        Args:
            key: שם המפתח לבדיקה

        Returns:
            True אם המפתח רגיש
        """

        # בדיקת ההגדרה הראשית
        definition = self.CONFIG_DEFINITIONS.get(key)
        if definition and definition.sensitive:
            return True

        # בדיקה לפי תבניות
        return bool(self._sensitive_regex.search(key))

    def mask_value(self, value: str, key: str) -> str:
        """
        הסתרת ערך רגיש.

        Args:
            value: הערך להסתרה
            key: שם המפתח (לבדיקת רגישות)

        Returns:
            ערך מוסתר או המקורי
        """

        if not value:
            return value

        if self.is_sensitive_key(key):
            return self.MASKED_VALUE

        # מיסוך מבוסס-ערך: URL עם credentials מוטמעים (user:pass@) הוא סוד גם אם השם אינו רגיש
        if _CREDENTIAL_URL_RE.search(value):
            return self.MASKED_VALUE

        return value

    def get_env_value(self, key: str, default: Any = None) -> Optional[str]:
        """
        שליפת ערך ממשתנה סביבה.

        Args:
            key: שם המשתנה
            default: ערך ברירת מחדל

        Returns:
            הערך מהסביבה או ברירת המחדל
        """

        return os.getenv(key, default)

    def _is_empty_value(self, value: Optional[str]) -> bool:
        """
        בדיקה האם ערך נחשב ריק.
        None או מחרוזת ריקה/רווחים בלבד = ריק.

        Args:
            value: הערך לבדיקה

        Returns:
            True אם הערך ריק
        """

        return value is None or not str(value).strip()

    def _normalize_value(self, value: Any) -> str:
        """המרת ערך "ריק לכל דבר" למחרוזת ריקה, לקראת תצוגה.

        קיים כדי שהכלל "מה נחשב ריק" יחיה במקום אחד. determine_status כבר
        מתייחס לרווחים בלבד כאל ריק דרך _is_empty_value, ובלי הנרמול הזה
        התצוגה סותרת את הסטטוס: שדה שסומן כריק נראה כאילו יש בו ערך —
        ובמשתנה רגיש, כאילו יש בו סוד.

        Args:
            value: הערך לנרמול

        Returns:
            הערך כמחרוזת, או "" אם הוא ריק
        """

        return "" if self._is_empty_value(value) else str(value)

    def determine_status(
        self,
        env_value: Optional[str],
        default_value: Any,
        is_required: bool = False,
    ) -> ConfigStatus:
        """
        קביעת סטטוס הקונפיגורציה.

        Args:
            env_value: ערך מהסביבה
            default_value: ערך ברירת המחדל
            is_required: האם המשתנה הכרחי

        Returns:
            סטטוס המשתנה
        """

        env_is_empty = self._is_empty_value(env_value)
        default_is_empty = self._is_empty_value(str(default_value) if default_value is not None else None)

        # אם אין ערך בסביבה (None או מחרוזת ריקה)
        if env_is_empty:
            # אם גם אין דיפולט והמשתנה הכרחי - Missing
            if default_is_empty and is_required:
                return ConfigStatus.MISSING
            # אם יש דיפולט - משתמשים בו
            if not default_is_empty:
                return ConfigStatus.DEFAULT
            # אין דיפולט אבל לא הכרחי - נחשב Default (ריק)
            return ConfigStatus.DEFAULT

        # יש ערך בסביבה כשאין ברירת מחדל בקוד — המשתנה "הוגדר" (למשל ברנדר),
        # לא "שונה": אין דיפולט שממנו אפשר לסטות (למשל GITHUB_TOKENS, MCP_SERVER_URL)
        if default_is_empty:
            return ConfigStatus.SET

        # יש ערך בסביבה - השוואה לדיפולט
        default_str = str(default_value) if default_value is not None else ""
        if env_value == default_str:
            return ConfigStatus.DEFAULT

        return ConfigStatus.MODIFIED

    def determine_source(self, env_value: Optional[str]) -> ConfigSource:
        """
        קביעת מקור הערך.

        Args:
            env_value: ערך מהסביבה

        Returns:
            מקור הערך
        """

        if env_value is not None:
            return ConfigSource.ENVIRONMENT
        return ConfigSource.DEFAULT

    def get_config_entry(self, definition: ConfigDefinition) -> ConfigEntry:
        """
        יצירת רשומת קונפיגורציה יחידה.

        Args:
            definition: הגדרת המשתנה

        Returns:
            רשומת הקונפיגורציה
        """

        key = definition.key
        default = definition.effective_default()

        # שליפת הערך מהסביבה
        env_value = self.get_env_value(key)

        # קביעת מקור וסטטוס
        source = self.determine_source(env_value)
        status = self.determine_status(env_value, default, definition.required)

        # הערך הפעיל (מהסביבה או דיפולט)
        # חשוב: לא להשתמש ב-`default or ""` כי זה שובר דיפולטים "Falsy" (0/False)
        active_value = self._normalize_value(
            env_value if env_value is not None else default
        )

        # הסתרת ערכים רגישים - גם active וגם default!
        is_sensitive = self.is_sensitive_key(key) or definition.sensitive
        display_value = self.mask_value(active_value, key) if is_sensitive else active_value

        # הסתרת ערך ברירת מחדל אם רגיש (למניעת חשיפת credentials בדיפולטים)
        default_str = self._normalize_value(default)
        display_default = self.mask_value(default_str, key) if is_sensitive else default_str

        return ConfigEntry(
            key=key,
            active_value=display_value,
            default_value=display_default,
            source=source,
            status=status,
            description=definition.description,
            category=definition.category,
            is_sensitive=is_sensitive,
        )

    def get_config_overview(
        self,
        category_filter: Optional[str] = None,
        status_filter: Optional[ConfigStatus] = None,
    ) -> ConfigOverview:
        """
        קבלת סקירת קונפיגורציה מלאה.

        Args:
            category_filter: סינון לפי קטגוריה
            status_filter: סינון לפי סטטוס

        Returns:
            סקירה מלאה של כל הקונפיגורציות
        """

        entries: List[ConfigEntry] = []
        categories_set: set[str] = set()

        for definition in self.CONFIG_DEFINITIONS.values():
            # עמוד ראשי: רק משתנים ששייכים (גם) לשירות ה-webapp — ה-inspector רץ
            # בתהליך ה-webapp ולכן Status/Active Value של שירותים אחרים יהיו מטעים
            if "webapp" not in definition.services:
                continue
            entry = self.get_config_entry(definition)
            categories_set.add(entry.category)

            # סינון
            if category_filter and entry.category != category_filter:
                continue
            if status_filter and entry.status != status_filter:
                continue

            entries.append(entry)

        # מיון לפי קטגוריה ואז לפי שם
        entries.sort(key=lambda e: (e.category, e.key))

        # חישוב סטטיסטיקות
        modified_count = sum(1 for e in entries if e.status == ConfigStatus.MODIFIED)
        set_count = sum(1 for e in entries if e.status == ConfigStatus.SET)
        missing_count = sum(1 for e in entries if e.status == ConfigStatus.MISSING)
        default_count = sum(1 for e in entries if e.status == ConfigStatus.DEFAULT)

        return ConfigOverview(
            entries=entries,
            generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            total_count=len(entries),
            modified_count=modified_count,
            set_count=set_count,
            missing_count=missing_count,
            default_count=default_count,
            categories=sorted(categories_set),
        )

    def get_other_services_entries(self) -> List[Dict[str, Any]]:
        """משתנים ששייכים לשירותים שאינם webapp (bot/mcp/webserver/scripts) — עמוד 2.

        כולל גם משתנים משותפים (שמופיעים בנוסף בעמוד ה-webapp) — כל שורה מציינת
        לאילו שירותים היא מתייחסת. בלי Status ובלי Active Value: הערכים חיים
        בתהליכים אחרים (שירותי Render נפרדים) ואינם נגישים מכאן.
        """
        rows: List[Dict[str, Any]] = []
        for definition in self.CONFIG_DEFINITIONS.values():
            other = [s for s in definition.services if s != "webapp"]
            if not other:
                continue
            default_str = self._normalize_value(definition.effective_default())
            is_sensitive = self.is_sensitive_key(definition.key) or definition.sensitive
            rows.append({
                "key": definition.key,
                "service": " + ".join(other),
                "also_webapp": "webapp" in definition.services,
                "category": definition.category,
                "default_value": self.mask_value(default_str, definition.key) if is_sensitive else default_str,
                "description": definition.description,
                "is_sensitive": is_sensitive,
            })
        rows.sort(key=lambda r: (r["service"], r["category"], r["key"]))
        return rows

    def get_category_summary(self) -> Dict[str, Dict[str, int]]:
        """
        קבלת סיכום לפי קטגוריות.

        Returns:
            מילון עם ספירה לכל קטגוריה
        """

        overview = self.get_config_overview()
        summary: Dict[str, Dict[str, int]] = {}

        for entry in overview.entries:
            cat = entry.category
            if cat not in summary:
                summary[cat] = {"total": 0, "modified": 0, "set": 0, "missing": 0, "default": 0}

            summary[cat]["total"] += 1
            if entry.status == ConfigStatus.MODIFIED:
                summary[cat]["modified"] += 1
            elif entry.status == ConfigStatus.SET:
                summary[cat]["set"] += 1
            elif entry.status == ConfigStatus.MISSING:
                summary[cat]["missing"] += 1
            else:
                summary[cat]["default"] += 1

        return summary

    def validate_required(self) -> List[str]:
        """
        בדיקת משתנים הכרחיים חסרים.

        Returns:
            רשימת שמות משתנים חסרים
        """

        missing = []
        for definition in self.CONFIG_DEFINITIONS.values():
            if not definition.required:
                continue
            # משתנה שלא שייך ל-webapp לא נבדק כאן — הערך שלו לא בסביבת ה-webapp
            if "webapp" not in definition.services:
                continue

            env_value = self.get_env_value(definition.key)
            _default = definition.effective_default()
            default_str = str(_default) if _default is not None else None

            # שימוש באותה לוגיקה כמו determine_status
            env_is_empty = self._is_empty_value(env_value)
            default_is_empty = self._is_empty_value(default_str)

            # חסר = אין ערך בסביבה וגם אין דיפולט תקף
            if env_is_empty and default_is_empty:
                missing.append(definition.key)

        return missing


# Singleton instance
_config_service: Optional[ConfigService] = None


def get_config_service() -> ConfigService:
    """קבלת instance יחיד של השירות."""

    global _config_service
    if _config_service is None:
        _config_service = ConfigService()
    return _config_service

