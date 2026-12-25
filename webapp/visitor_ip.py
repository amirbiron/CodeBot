"""כתובת ה-IP של הגולש, ממקור שהגולש לא יכול לזייף: הכותרת ``CF-Connecting-IP``.

הבקשות לשירות ב-Render מגיעות דרך Cloudflare, שכותב בכותרת הזו את הכתובת שהתחברה אליו, ודוחה בעצמו בקשה שבה הגולש כתב
אותה. ל-``X-Forwarded-For``, לעומת זאת, הוא רק מוסיף כתובת בסוף, ולכן השמאלית שבה היא מה שהגולש כתב — הבאג שבפתק "K2:
מגבלת הקצב לפי IP עקיפה" בלוח issues ב-CodeKeeper. המדידה מול האתר החי והמקורות — ב-``docs/security.rst``
(:ref:`security-visitor-ip`).

הצרכן היום הוא התקרה לכתובת של כלי ה-AI בעורך הציבורי (``services/editor_ai_quota.py``). המפתח של Flask-Limiter
(``_client_rate_key`` ב-``webapp/app.py``) עוד קורא את ``X-Forwarded-For``, והתיקון שלו יכול להשתמש במודול הזה.
"""

from __future__ import annotations

import ipaddress
from typing import Mapping, Optional

HEADER = "CF-Connecting-IP"

#: ספק נותן לחיבור ביתי אחד רשת IPv6 שלמה, ולמכשיר בתוכה יש אינסוף כתובות. 64 הסיביות הראשונות הן הרשת (RFC 4291,
#: סעיף 2.5.4), ולכן לפיהן סופרים.
IPV6_NETWORK_BITS = 64


def visitor_network(headers: Mapping[str, str]) -> Optional[str]:
    """מה שמזהה את הגולש לספירה: כתובת IPv4 כמו שהיא, או רשת ה-``/64`` של כתובת IPv6. ``None`` — הכותרת חסרה או שאינה
    כתובת אחת תקינה, ואז אין לפי מה לספור.

    כתובת IPv4 שכתובה כ-IPv6 (``::ffff:192.0.2.1``) היא כתובת IPv4: לפי ``/64`` כל הכתובות האלה היו רשת אחת.
    """
    raw = headers.get(HEADER)
    if not isinstance(raw, str):
        return None
    try:
        address = ipaddress.ip_address(raw.strip())
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is None:
            return str(ipaddress.IPv6Network((int(address), IPV6_NETWORK_BITS), strict=False))
        address = address.ipv4_mapped
    return str(address)
