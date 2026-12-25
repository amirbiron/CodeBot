"""כלי ה-AI בעורך הציבורי — האוסף של המכסות היומיות ומפרט האינדקס שלו, שהמסד והשירות חולקים.

``DatabaseManager._create_indexes`` מצהיר על האינדקס בכל עלייה, ו-``services/editor_ai_quota.py`` הוא הכותב והקורא היחיד
של האוסף. המכסות משותפות לכל כלי ה-AI בעורך, ולכן השם הוא של הכלים ולא של "תעשה סדר".

**טהור** — בלי pymongo ובלי מסד, ומאותה סיבה כמו ``advisor_collections.py``: ``database/manager.py`` מייבא אותו ברמת
המודול, וחייב לעלות גם כשהייבוא של pymongo נכשל.
"""

from __future__ import annotations

from typing import Any, Dict, List

USAGE_COLLECTION = "editor_ai_daily_usage"

#: מונה של יום נמחק יומיים אחרי שנוצר, אחרי שהיום שלו הסתיים בוודאות. הספירה עצמה אינה נשענת על המחיקה — התאריך במפתח —
#: אבל מדיניות הפרטיות מבטיחה אותה: המונה של כתובת נשמר כ-HMAC ונמחק אחרי יומיים (``webapp/templates/privacy.html``,
#: ו-``tests/test_privacy_page.py`` משווה).
USAGE_RETENTION_DAYS = 2


def editor_ai_indexes() -> List[Dict[str, Any]]:
    """הגדרת האינדקס, בצורה ש-``safe_create_index`` מקבלת, עם שם האוסף — כמו ``advisor_indexes``.

    ``required`` — אינדקס של **התנהגות**: כשל שלו יוצא כאירוע ברמת error (``DatabaseManager._create_editor_ai_indexes``).
    """
    return [
        {
            "collection": USAGE_COLLECTION,
            "keys": [("created_at", 1)],
            "name": "editor_ai_daily_usage_ttl",
            "expire_after_seconds": USAGE_RETENTION_DAYS * 24 * 60 * 60,
            # אינדקס קיים בשם הזה באורך חלון אחר מתעדכן, ולא נשאר כמו שהוא
            "enforce": True,
            "required": True,
        },
    ]
