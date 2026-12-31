"""מה לא יוצא מהוובאפ ל-Sentry: הפרטים של הגולש, והטקסט שלו.

``sentry_sdk.init`` ב-``webapp/app.py`` משתמש בשלוש הפונקציות הראשונות לכל האתר, ובנתיב שמקבל טקסט פרטי נוספת הרביעית:

- **פרטי הבקשה** — :func:`without_visitor_details`, על כל אירוע.
- **הודעות של ספק המודל, והמעקב אחרי פקודות של Redis** — :func:`unwanted_integrations`.
- **גוף הבקשה וערכי המשתנים של ה-stack** — ``max_request_body_size`` ו-``include_local_variables`` ב-``init`` עצמו.
- **הודעת השגיאה, בנתיב אחד** — :func:`hide_request_text`.

מה נמדד לפני שזה נכתב, וההסבר — ``docs/security.rst`` (:ref:`security-sentry-request-body`).
"""

from __future__ import annotations

from typing import Any, Dict, Iterator, List, Optional

#: הכותרות שנשארות באירוע. רשימה של מה שמותר ולא של מה שאסור: Sentry מסיר בעצמו את ``Cookie``, ‏``Authorization``
#: ו-``X-Forwarded-For`` (``SENSITIVE_ENV_KEYS`` ב-``integrations/_wsgi_common.py``, sentry-sdk 2.42.1), ולא את
#: ``CF-Connecting-IP``, שבה הכתובת של הגולש, או את ``Referer``.
KEPT_HEADERS = frozenset({"host", "user-agent", "content-type", "content-length"})


def without_visitor_details(event: Dict[str, Any]) -> Dict[str, Any]:
    """האירוע, כשמהבקשה נשארו רק הכתובת בלי מה שאחרי ``?``, השיטה ו-:data:`KEPT_HEADERS`.

    אחרי ``?`` נמצאים מה שהגולש חיפש, והפרמטרים של ההתחברות בטלגרם, עם חתימה שתקפה לשעה (``/auth/telegram``). כשל כאן עולה,
    וה-``before_send`` שקורא לפונקציה מפיל אז את האירוע.
    """
    request = event.get("request")
    if not request:
        return event
    kept = {key: request[key] for key in ("url", "method") if key in request}
    kept["headers"] = {name: value for name, value in (request.get("headers") or {}).items() if name.lower() in KEPT_HEADERS}
    return {**event, "request": kept}


def unwanted_integrations() -> List[type]:
    """האינטגרציות ש-sentry-sdk מדליק לבד, ושאנחנו מכבים: מה שכבוי גם בבוט, ו-OpenAI.

    - **מה שכבוי גם בבוט** — ``sentry_integrations_off_everywhere`` ב-``observability.py``, ושם ההסבר.
    - **OpenAI** שולחת כל שגיאה של הספק כמו שהיא, לפני ש-``services/llm_call.py`` מטפל בה, וההודעה של הספק יכולה לצטט את מה
      שנשלח אליו: מסמך, שאלה או הטקסט של "תעשה סדר". הכשל עצמו לא הולך לאיבוד — ``llm_call`` רושם אותו בלוג, וכל כלי שולח
      אירוע.
    """
    from sentry_sdk.integrations import DidNotEnable

    from observability import sentry_integrations_off_everywhere

    off = sentry_integrations_off_everywhere()
    try:
        from sentry_sdk.integrations.openai import OpenAIIntegration
    except DidNotEnable:  # הספרייה של OpenAI לא מותקנת, ולכן אין מה לכבות
        return off
    return [*off, OpenAIIntegration]


def _values(event: Dict[str, Any], section: str) -> Iterator[Dict[str, Any]]:
    container = event.get(section)
    for value in (container.get("values") if isinstance(container, dict) else container) or []:
        if isinstance(value, dict):
            yield value


def without_request_text(event: Dict[str, Any], _hint: Any) -> Optional[Dict[str, Any]]:
    """האירוע בלי ההודעה של אף חריגה ובלי ``vars`` באף מסגרת. סוג החריגה והשורות בקוד נשארים.

    ההודעה יכולה לצטט את הטקסט, כשבאג נופל עליו. את ``vars`` מוריד כבר ``include_local_variables`` לכל האתר, והם יורדים גם
    כאן כדי שמי שידליק אותם כדי להבין תקלה לא ישלח את הטקסט של הנתיב הזה.

    **נכשל סגור:** אירוע שלא הצלחנו לעבור עליו לא נשלח (``None``). חריגה שעולה מכאן הייתה נבלעת ב-Sentry, והאירוע היה יוצא
    כמו שהוא (``Scope.run_event_processors`` ב-sentry-sdk 2.42.1).
    """
    try:
        exceptions = list(_values(event, "exception"))
        for exception in exceptions:
            exception.pop("value", None)
        traces = [event.get("stacktrace")]
        traces += [value.get("stacktrace") for value in (*exceptions, *_values(event, "threads"))]
        for trace in traces:
            for frame in (trace or {}).get("frames") or []:
                frame.pop("vars", None)
    except Exception:  # noqa: BLE001 — כל כשל כאן אומר "לא ידוע אם הטקסט ירד", ואז לא שולחים
        return None
    return event


def hide_request_text() -> None:
    """מהרגע הזה ועד סוף הבקשה, אירועי Sentry עוברים ב-:func:`without_request_text`.

    הרישום הוא על ה-isolation scope, ש-``FlaskIntegration`` פותח חדש לכל בקשה (``SentryWsgiMiddleware``), ולכן הוא נעלם איתה.
    כש-Sentry כבוי אין scope כזה, והרישום היה מצטבר על scope אחד של כל התהליך — ולכן אז לא נרשם דבר.
    """
    try:
        import sentry_sdk
    except ImportError:  # בלי הספרייה אין מה שישלח
        return
    if sentry_sdk.is_initialized():
        sentry_sdk.get_isolation_scope().add_event_processor(without_request_text)
