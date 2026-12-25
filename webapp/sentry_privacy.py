"""מה לא יוצא ל-Sentry מבקשה שנושאת טקסט פרטי של גולש.

גוף הבקשה לא יוצא מאף נתיב: ``max_request_body_size="never"`` ב-``sentry_sdk.init``, בוובאפ ובבוט. מה שנשאר הוא אירוע של
שגיאה, שנושא את הערכים של המשתנים בכל פונקציה ב-stack — והטקסט הוא אחד מהם. :func:`hide_stack_variables` מוריד אותם
מהאירועים של בקשה אחת, ולא מכל האתר: בשאר הנתיבים הערכים האלה הם מה שמאפשר להבין תקלה. ההסבר ב-``docs/security.rst``
(:ref:`security-sentry-request-body`).
"""

from __future__ import annotations

from typing import Any, Dict, Iterator, Optional


def _stack_traces(event: Dict[str, Any]) -> Iterator[Any]:
    """כל ה-stacktraces שבאירוע: של כל חריגה בשרשרת, של כל thread, ושל האירוע עצמו."""
    yield event.get("stacktrace")
    for section in ("exception", "threads"):
        container = event.get(section)
        values = container.get("values") if isinstance(container, dict) else container
        for value in values or []:
            if isinstance(value, dict):
                yield value.get("stacktrace")


def without_stack_variables(event: Dict[str, Any], _hint: Any) -> Optional[Dict[str, Any]]:
    """האירוע בלי ``vars`` באף מסגרת. סוג החריגה, ההודעה והשורות בקוד נשארים.

    **נכשל סגור:** אירוע שלא הצלחנו לעבור עליו לא נשלח (``None``). חריגה שעולה מכאן הייתה נבלעת ב-Sentry, והאירוע היה יוצא
    כמו שהוא (``Scope.run_event_processors`` ב-sentry-sdk 2.42.1).
    """
    try:
        for trace in _stack_traces(event):
            for frame in (trace or {}).get("frames") or []:
                frame.pop("vars", None)
    except Exception:  # noqa: BLE001 — כל כשל כאן אומר "לא ידוע אם הטקסט ירד", ואז לא שולחים
        return None
    return event


def hide_stack_variables() -> None:
    """מהרגע הזה ועד סוף הבקשה, אירועי Sentry יוצאים בלי ערכי המשתנים של ה-stack.

    הרישום הוא על ה-isolation scope, ש-``FlaskIntegration`` פותח חדש לכל בקשה (``SentryWsgiMiddleware``), ולכן הוא נעלם איתה.
    כש-Sentry כבוי אין scope כזה, והרישום היה מצטבר על scope אחד של כל התהליך — ולכן אז לא נרשם דבר.
    """
    try:
        import sentry_sdk
    except ImportError:  # בלי הספרייה אין מה שישלח
        return
    if sentry_sdk.is_initialized():
        sentry_sdk.get_isolation_scope().add_event_processor(without_stack_variables)
